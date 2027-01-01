"""트리거 글을 읽어 진행만 흉내 낸다. 싸움의 결과는 밖에서 정해 준다.

게임이 아니다. 유닛은 "누구의 무엇이 어느 로케이션에 있다" 로만 세고, 한 바퀴에 사람과
Player 8 의 트리거를 차례로 한 번씩 돈다. 로케이션 이름의 끝 숫자가 그 싸움터의 번호다.
모르는 조건이나 동작을 만나면 멈춘다.

게임처럼 무시하는 것: P9~P12, 안 쓰는 자리, 아무도 안 들어온 사람 자리, 끝났거나 나간 사람 자리의
Set Deaths 와 Create Unit. 무시한 것은 `ignored` 에 남는다. 읽으면 0 이거나 옛 값이다.
yards(rules.yards)를 주면 컴퓨터의 건물이 게임에서 설 자리인지도 가린다. 안 서는 것은 안 만들고 `unbuilt` 에 남긴다.
"""
from __future__ import annotations

import math
import random
import re

import rules

CALL = re.compile(r'^\t([A-Z][A-Za-z ]*)\((.*)\);$')
ARG = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^,"]+))')


def parse(text: str) -> list[dict]:
    out = []
    for block in re.findall(r'Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*?)\n?\}', text, re.S):
        calls = []
        for part in block[1:]:
            got = []
            for line in filter(str.strip, part.split("\n")):
                m = CALL.match(line.rstrip())
                if not m:
                    raise ValueError(f"읽지 못한 줄: {line!r}")
                got.append((m[1], [a if a or not b else b.strip() for a, b in ARG.findall(m[2])]))
            calls.append(got)
        out.append({"owners": re.findall(r'"([^"]+)"', block[0]), "if": calls[0], "do": calls[1], "spent": set(),
                    "again": any(c[0] == "Preserve Trigger" for c in calls[1])})
        # 대부분 "내 어떤 칸이 꼭 이 값" 으로 걸린다. 그것부터 보면 나머지를 셈하지 않아도 된다.
        out[-1]["key"] = next(((a[1], int(a[3])) for n, a in calls[0]
                               if n == "Deaths" and a[0] == "Current Player" and a[2] == "Exactly"), None)
    return [t for t in out if any(c[0] not in ("Wait", "Preserve Trigger") for c in t["do"])]


class World:
    def __init__(self, text: str, present, seed=0, late_count=False, placed=(), yards=None, black=False):
        self.triggers, self.present = parse(text), [f"Player {p}" for p in present]
        self.rng, self.late = random.Random(seed), late_count
        self.deaths, self.switches, self.stock, self.score = {}, {}, {}, {}
        self.units: dict[tuple[str, str], list[str]] = {}
        self.counted: dict[tuple[str, str], int] = {}
        for owner, unit, at in placed:
            self.units.setdefault((owner, unit), []).append(at)
        self.mine = {me: [t for t in self.triggers if me in t["owners"]]
                     for me in self.present + ["Player 8"]}
        self.texts, self.ended, self.now = [], {}, 0
        self.won_now = False
        self.yards, self.black = yards, black           # black 은 컴퓨터의 가리개를 안 걷은 맵
        self.eyes: dict[str, int] = {}                  # 컴퓨터가 마지막으로 본 바퀴. 보던 것이 사라져도 100프레임쯤은 보이는 채다
        self.raised: dict[str, int] = {}                # 건물이 선 바퀴
        self.unbuilt: list[tuple[str, str, str]] = []   # (건물, 로케이션, 까닭)
        self.gone: set[str] = set()                     # 도중에 나간 사람
        self.ignored: list[tuple[str, str, str]] = []   # (트리거 주인, 동작, 무시된 자리)

    def active(self, who: str) -> bool:
        """이 자리에 지금 누가 있는가. 맵의 컴퓨터는 Player 8 뿐이다."""
        if not re.fullmatch(r"Player ([1-9]|1[0-2])", who):
            raise ValueError(f"흉내 낼 수 없는 플레이어: {who}")
        return who == "Player 8" or who in self.present and who not in self.ended and who not in self.gone

    def refuses(self, unit: str, spot: str) -> str | None:
        """컴퓨터의 이 건물이 거기 안 서는 까닭. 서면 None."""
        kind, (name, _, room) = self.yards["kind"][unit], spot.rpartition(" ")
        at, built = self.yards["at"], {s for (who, u), v in self.units.items() if who == "Player 8" and u in self.yards["kind"] for s in v}

        def gap(s):                                     # 자리를 모르는 것(보스 둘레 등)은 바로 곁으로 친다
            a, b = at.get(s.rpartition(" ")[0]), at.get(name)
            return (abs(a[0] - b[0]), abs(a[1] - b[1])) if a and b else (0, 0)
        near = lambda s: s.rpartition(" ")[2] == room
        if self.black:
            return "컴퓨터에게 검은 땅입니다"
        if spot in built:
            return "먼저 선 건물과 겹칩니다"
        if kind == "creep" and any(near(s) and self.now - t <= rules.STALE // 2 and math.hypot(*gap(s)) < rules.SIGHT for s, t in self.eyes.items()):
            return "컴퓨터가 보고 있는 땅이라 크립이 있어야 합니다"
        if kind == "power" and not any(near(s) and self.raised.get(s, self.now) < self.now and gap(s)[0] <= 6 and gap(s)[1] <= 3
                                       for s in self.units.get(("Player 8", "Protoss Pylon"), ())):
            return "먼저 선 파일런의 힘이 안 닿습니다"
        return None

    def leave(self, p: int) -> None:
        """사람이 나간다. 유닛은 주인을 잃고 트리거는 멈춘다."""
        me = f"Player {p}"
        self.gone.add(me)
        for key in self.units:
            if key[0] == me:
                self.units[key] = []

    @staticmethod
    def within(at: str | None, spot: str) -> bool:
        return at in (None, "Anywhere", spot) or at.startswith("arena ") and at[6:] == spot.split()[-1]

    def count(self, who: str, unit: str, at: str | None = None) -> int:
        total = 0
        for (o, u), spots in self.units.items():
            if o == who and unit in ("Any unit", u):
                n = sum(1 for s in spots if self.within(at, s))
                total += min(n, self.counted.get((o, u), 0)) if self.late and at is None else n
        return total

    @staticmethod
    def compare(have: int, how: str, want: str) -> bool:
        return {"At least": have >= int(want), "At most": have <= int(want), "Exactly": have == int(want)}[how]

    def holds(self, me: str, name: str, a: list[str]) -> bool:
        a = [me if x == "Current Player" else x for x in a]
        if name == "Always":
            return True
        if name == "Deaths":
            return self.compare(self.deaths.get((a[0], a[1]), 0), a[2], a[3])
        if name == "Command":
            return self.compare(self.count(a[0], a[1]), a[2], a[3])
        if name == "Bring":
            return self.compare(self.count(a[0], a[1], a[2]), a[3], a[4])
        if name == "Accumulate":
            return self.compare(self.stock.get((a[0], a[3]), 0), a[1], a[2])
        if name == "Score":
            return self.compare(self.score.get(a[0], 0), a[2], a[3])
        if name == "Switch":
            return self.switches.get(a[0], False) == (a[1] == "set")
        if name == "Elapsed Time":
            return self.compare(int(self.now * .084 / .672), a[0], a[1])
        raise ValueError(f"모르는 조건: {name}")

    def act(self, me: str, name: str, a: list[str]) -> None:
        a = [me if x == "Current Player" else x for x in a]
        if name in ("Set Deaths", "Create Unit") and not self.active(a[0]):
            self.ignored.append((me, name, a[0]))
            return
        if name in ("Set Deaths", "Set Resources"):
            table, key = (self.deaths, (a[0], a[1])) if name == "Set Deaths" else (self.stock, (a[0], a[3]))
            how, n = (a[2], int(a[3])) if name == "Set Deaths" else (a[1], int(a[2]))
            old = table.get(key, 0)
            table[key] = {"Set To": n, "Add": old + n, "Subtract": max(0, old - n)}[how]
        elif name == "Set Switch":
            self.switches[a[0]] = {"set": True, "clear": False,
                                   "randomize": self.rng.random() < .5 if a[1] == "randomize" else None}[a[1]]
        elif name == "Create Unit":
            if self.yards and a[0] == "Player 8":
                if a[1] in self.yards["kind"]:
                    for _ in range(int(a[2])):
                        why = self.refuses(a[1], a[3])
                        if why:
                            self.unbuilt.append((a[1], a[3], why))
                            continue
                        self.units.setdefault((a[0], a[1]), []).append(a[3])
                        self.raised[a[3]] = self.eyes[a[3]] = self.now
                    return
                self.eyes[a[3]] = self.now
            self.units.setdefault((a[0], a[1]), []).extend([a[3]] * int(a[2]))
        elif name == "Move Unit":
            for key, spots in self.units.items():
                if key[0] == a[0] and a[1] in ("Any unit", key[1]):
                    self.units[key] = [a[4] if self.within(a[3], s) else s for s in spots]
        elif name in ("Remove Unit", "Kill Unit"):
            for key in self.units:
                if key[0] == a[0] and a[1] in ("Any unit", key[1]):
                    self.units[key] = []
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            left = 10 ** 6 if a[2] == "All" else int(a[2])
            for key, spots in self.units.items():
                if key[0] == a[0] and a[1] in ("Any unit", key[1]):
                    gone = [s for s in spots if self.within(a[3], s)][:left]
                    for s in gone:
                        spots.remove(s)
        elif name == "Set Score":
            old, n = self.score.get(a[0], 0), int(a[2])
            self.score[a[0]] = {"Set To": n, "Add": old + n, "Subtract": max(0, old - n)}[a[1]]
        elif name == "Display Text Message":
            self.texts.append((self.now, me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
            self.won_now |= name == "Victory"
        elif name not in ("Preserve Trigger", "Wait", "Play WAV", "Minimap Ping", "Center View", "Order",
                          "Move Location", "Set Invincibility", "Set Alliance Status", "Set Mission Objectives",
                          "Modify Unit Hit Points", "Modify Unit Shield Points", "Modify Unit Energy", "Modify Unit Hanger Count",
                          "Run AI Script", "Leader Board Points", "Leader Board Resources", "Leaderboard Computer Players"):
            raise ValueError(f"모르는 동작: {name}")

    def step(self) -> None:
        self.counted = {k: len(v) for k, v in self.units.items()}
        if self.yards:
            self.eyes.update({s: self.now for (who, _u), v in self.units.items() if who == "Player 8" for s in v})
        for me in self.present + ["Player 8"]:
            for t in self.mine[me]:
                key = t["key"]
                if key and self.deaths.get((me, key[0]), 0) != key[1] or me in t["spent"] or me in self.ended or me in self.gone:
                    continue
                if all(self.holds(me, *c) for c in t["if"]):
                    for c in t["do"]:
                        self.act(me, *c)
                    if not t["again"]:
                        t["spent"].add(me)
        if self.won_now:                    # 한 사람이라도 이기면 게임이 승패가 안 난 사람을 모두 패배로 친다
            self.ended |= {q: "Defeat" for q in self.present if q not in self.ended and q not in self.gone}
        self.now += 1


def play(text: str, wing: list[str], nest: str, counters: dict, fight: int, present, seed=0, win=.7, late=False,
         limit=60000, watch=None, hold=40, leave=None, yards=None, black=False) -> World:
    """승산 win 으로 싸움을 가르며 모두 끝날 때까지 돈다. 싸움은 hold 바퀴 걸린다. watch(world) 는 바퀴마다 불린다.

    win 은 수 하나이거나 {사람 번호: 승산} 이다. leave 는 {사람 번호: 나가는 바퀴} 다."""
    w = World(text, present, seed, late, [(f"Player {p}", nest, f"start {p}") for p in present], yards, black)
    dice, since, fate = random.Random(seed + 1), dict.fromkeys(present, 0), {}
    leave = leave or {}
    while len(set(w.ended) | w.gone) < len(w.present) and w.now < limit:
        for p, when in leave.items():
            if w.now == when and f"Player {p}" not in w.ended:
                w.leave(p)
        w.step()
        if watch:
            watch(w)
        for p in present:
            me = f"Player {p}"
            if me in w.ended or me in w.gone:
                continue
            since[p] = since[p] + 1 if w.deaths.get((me, counters["phase"]), 0) == fight else 0
            if since[p] < hold:
                continue                     # 아직 싸우는 중으로 친다
            if since[p] == hold:
                fate[p] = dice.random() <= (win[p] if isinstance(win, dict) else win)
            if not fate[p]:
                for u in wing:
                    w.units[(me, u)] = []
            else:                            # 뒤에 또 오는 떼도 오는 대로 잡는다
                for key in w.units:
                    if key[0] == "Player 8":
                        w.units[key] = [s for s in w.units[key] if s.split()[-1] != str(p)]
    return w
