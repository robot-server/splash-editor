"""저장된 맵의 트리거 글을 그대로 읽어 프레임마다 돌려 본다. 장면 차례와 시간, 몇 명이 보든, 누가 나가든 끝나는지를 본다.

엔진이 하는 대로 한다(OpenBW 의 process_triggers): Wait 는 42씩 줄고, 누구의 Wait 든 끝나면 그 프레임에 모두의 트리거가 P1 부터 차례로 돈다.
한 사람은 Wait 를 한 번에 하나만 한다. 나간 사람과 빈자리, P9~P12 의 Set Deaths 와 Create Unit 은 무시한다. 나간 사람의 유닛은 중립이 된다.
"""
from __future__ import annotations

import collections
import math
import re

TEST = {"Exactly": lambda a, b: a == b, "At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b}
CALL = re.compile(r"^\t;?\t?([A-Z][A-Za-z ]+?)\((.*)\);$", re.M)


def split(args: str) -> list[str]:
    return [p.strip().strip('"') for p in re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,"]*', args)]


def parse(text: str, crowd: str) -> list[dict]:
    out = []
    for block in re.findall(r"^Trigger\(.*?^\}", text, re.M | re.S):
        if "\nActions:\n" not in block:
            continue
        conds, acts = block.split("\nActions:\n")
        acts = [(k, split(a)) for k, a in CALL.findall(acts)]
        if acts:
            out.append({"who": re.findall(r'"([^"]+)"', block[:block.index("{")]), "if": [(k, split(a)) for k, a in CALL.findall(conds)], "do": acts, "keep": any(k == "Preserve Trigger" for k, _ in acts)})
    return out


def plain(shown: str) -> str:
    t = re.sub(r"\\x[0-9a-fA-F]{2}", "", shown).replace("\\r\\n", "\n").replace('\\"', '"')
    return re.sub(r"\n\s*\n+", "\n", t).strip()


class World:
    def __init__(self, text, boxes, people, sides, crowd, speed, present=None):
        """boxes: 로케이션 → (x0, y0, x1, y1) 픽셀. speed(unit) → 픽셀/프레임."""
        rules = parse(text, crowd)
        self.people, self.sides, self.crowd, self.speed = people, sides, crowd, speed
        self.present = list(present or people)
        self.boxes = {k: list(v) for k, v in boxes.items()}
        self.rows = {p: [{"t": t, "at": None, "done": False} for t in rules if p in t["who"] or crowd in t["who"] and p in people or "All players" in t["who"]] for p in self.present + sides}
        self.timer, self.left, self.frame = {}, {}, 0
        self.pulse = 1
        self.deaths, self.switch, self.units, self.ended = collections.Counter(), {}, [], {}
        self.said, self.scenes, self.cams, self.stuck, self.ignored, self.ally, self.clash = [], [], [], [], [], {}, 0
        self.eye = {}

    def alive(self, p):
        return p in self.sides or p in self.present and p not in self.ended

    def add(self, who, unit, x, y):
        self.units.append([who, unit, x, y, None])

    def group(self, me, name):
        return [me] if name == "Current Player" else self.people if name == self.crowd else self.people + self.sides + ["Player 12"] if name == "All players" else [name]

    def find(self, who, unit, loc):
        x0, y0, x1, y1 = (-1, -1, 1e9, 1e9) if loc == "Anywhere" else self.boxes[loc]
        return [u for u in self.units if u[0] in who and unit in (u[1], "Any unit", "Men") and x0 <= u[2] <= x1 and y0 <= u[3] <= y1]

    def mid(self, loc):
        x0, y0, x1, y1 = self.boxes[loc]
        return (x0 + x1) / 2, (y0 + y1) / 2

    def leave(self, who):
        self.ended[who] = "나감"
        self.rows[who], _ = [], self.timer.pop(who, None)
        for u in self.units:
            if u[0] == who:
                u[0] = "Player 12"

    def test(self, me, k, a):
        if k == "Always":
            return True
        if k == "Deaths":
            return TEST[a[2]](sum(self.deaths[p, a[1]] for p in self.group(me, a[0])), int(a[3]))
        if k == "Bring":
            return TEST[a[3]](len(self.find(self.group(me, a[0]), a[1], a[2])), int(a[4]))
        if k == "Command":
            return TEST[a[2]](len(self.find(self.group(me, a[0]), a[1], "Anywhere")), int(a[3]))
        raise ValueError(f"모르는 조건 {k}")

    def act(self, me, k, a):
        if k == "Display Text Message":
            self.said.append((self.frame, me, plain(a[1]), a[1]))
        elif k == "Comment":
            self.scenes.append((self.frame, me, a[0]))
        elif k == "Center View":
            self.eye[me] = self.mid(a[0])
            self.cams.append((self.frame, me, a[0], self.mid(a[0])))
        elif k == "Set Deaths":
            for p in self.group(me, a[0]):
                if self.alive(p):
                    self.deaths[p, a[1]] = int(a[3]) if a[2] == "Set To" else self.deaths[p, a[1]] + int(a[3])
                else:
                    self.ignored.append((self.frame, p, a[1]))
        elif k == "Create Unit":
            for p in self.group(me, a[0]):
                if self.alive(p):
                    for _ in range(int(a[2])):
                        self.add(p, a[1], *self.mid(a[3]))
        elif k in ("Kill Unit", "Remove Unit"):
            who = self.group(me, a[0])
            self.units = [u for u in self.units if not (u[0] in who and u[1] == a[1])]
        elif k in ("Kill Unit At Location", "Remove Unit At Location"):
            hit = self.find(self.group(me, a[0]), a[1], a[3])[:None if a[2] == "All" else int(a[2])]
            if not hit:
                self.stuck.append((self.frame, k, a))
            for u in hit:
                self.units.remove(u)
        elif k == "Order":
            hit = self.find(self.group(me, a[0]), a[1], a[2])
            if not hit:
                self.stuck.append((self.frame, k, a))
            for u in hit:
                u[4] = self.mid(a[3])
        elif k == "Move Unit":
            for u in self.find(self.group(me, a[0]), a[1], a[3]):
                u[2], u[3], u[4] = *self.mid(a[4]), None
        elif k == "Give Units to Player":
            for u in self.find(self.group(me, a[0]), a[2], a[4]):
                u[0] = a[1]
        elif k == "Move Location":
            hit = self.find(self.group(me, a[0]), a[1], a[2])
            if hit:
                (x0, y0, x1, y1), (x, y) = self.boxes[a[3]], hit[0][2:4]
                self.boxes[a[3]] = [x - (x1 - x0) / 2, y - (y1 - y0) / 2, x + (x1 - x0) / 2, y + (y1 - y0) / 2]
        elif k == "Set Alliance Status":
            self.ally[me, a[0]] = a[1]
        elif k in ("Victory", "Defeat"):
            self.judged[me] = k
        elif k not in ("Play WAV", "Preserve Trigger", "Set Mission Objectives", "Run AI Script", "Set Invincibility", "Modify Unit Hit Points", "Minimap Ping"):
            raise ValueError(f"모르는 동작 {k}")

    def step(self):
        self.frame += 1
        for u in self.units:
            if u[4]:
                v, gap = self.speed(u[1]), math.dist(u[2:4], u[4])
                u[2:] = [*u[4], None] if gap <= v else [u[2] + (u[4][0] - u[2]) / gap * v, u[3] + (u[4][1] - u[3]) / gap * v, u[4]]
        for p in list(self.timer):
            if self.timer[p] < 42:
                del self.timer[p]
                self.pulse = 0
            else:
                self.timer[p] -= 42
        if self.pulse:
            self.pulse -= 1
            return
        self.pulse, self.judged = 30, {}
        for p in self.people + self.sides:
            for r in self.rows.get(p, []):
                if r["done"]:
                    continue
                if r["at"] is None:
                    if not all(self.test(p, k, a) for k, a in r["t"]["if"]):
                        continue
                    r["at"] = 0
                self.run(p, r)
        for p, how in self.judged.items():
            self.ended[p] = how
        if "Victory" in self.judged.values():                                # 하나라도 이기면 그때까지 안 끝난 사람은 모두 진다
            for p in self.present:
                self.ended.setdefault(p, "Defeat")
        for p in self.ended:
            self.rows[p], _ = [], self.timer.pop(p, None)

    def run(self, p, r):
        acts = r["t"]["do"]
        while r["at"] < len(acts):
            k, a = acts[r["at"]]
            if k == "Wait":
                if p in self.timer:
                    self.clash += r.get("wait") is None and p in self.people                     # 다른 트리거가 기다리는 중이라 밀렸다
                    return
                if not r.get("wait"):
                    r["wait"], self.timer[p] = True, int(a[0])
                    return
                r["wait"] = None
            else:
                self.act(p, k, a)
            r["at"] += 1
        r["at"], r["done"] = (None, False) if r["t"]["keep"] else (0, True)

    def play(self, limit=45000, each=None):
        while self.frame < limit and any(p not in self.ended for p in self.present):
            if each:
                each(self)
            self.step()
        return self
