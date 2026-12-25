"""트리거 글을 읽어 진행만 흉내 낸다. 싸움의 결과는 밖에서 정해 준다.

게임이 아니다. 유닛은 "누구의 무엇이 어느 로케이션에 있다" 로만 세고, 한 바퀴에 사람 1~4,
장치 7, 진행 8 의 트리거를 차례로 한 번씩 돈다. 모르는 조건이나 동작을 만나면 멈춘다.
"""
from __future__ import annotations

import random
import re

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
        # 대부분 "어떤 칸이 꼭 이 값" 으로 걸린다. 그것부터 보면 나머지를 셈하지 않아도 된다.
        out[-1]["key"] = next((((a[0], a[1]), int(a[3])) for n, a in calls[0]
                               if n == "Deaths" and a[0] != "Current Player" and a[2] == "Exactly"), None)
    return [t for t in out if any(c[0] not in ("Wait", "Preserve Trigger") for c in t["do"])]


class World:
    def __init__(self, text: str, present, seed=0, late_count=False, placed=()):
        self.triggers, self.present = parse(text), [f"Player {p}" for p in present]
        self.rng, self.late = random.Random(seed), late_count
        self.deaths, self.switches, self.stock = {}, {}, {}
        self.units: dict[tuple[str, str], list[str]] = {}
        self.counted: dict[tuple[str, str], int] = {}
        for owner, unit, at in placed:
            self.units.setdefault((owner, unit), []).append(at)
        self.mine = {me: [t for t in self.triggers if me in t["owners"]]
                     for me in self.present + ["Player 7", "Player 8"]}
        self.texts, self.ended, self.now = [], {}, 0

    def count(self, who: str, unit: str, at: str | None = None) -> int:
        total = 0
        for (o, u), spots in self.units.items():
            if o == who and unit in ("Any unit", u):
                n = sum(1 for s in spots if at in (None, "Anywhere", s))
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
        if name == "Switch":
            return self.switches.get(a[0], False) == (a[1] == "set")
        if name == "Elapsed Time":
            return self.compare(int(self.now * .084 / .672), a[0], a[1])
        raise ValueError(f"모르는 조건: {name}")

    def act(self, me: str, name: str, a: list[str]) -> None:
        a = [me if x == "Current Player" else x for x in a]
        if name in ("Set Deaths", "Set Resources"):
            table, key = (self.deaths, (a[0], a[1])) if name == "Set Deaths" else (self.stock, (a[0], a[3]))
            how, n = (a[2], int(a[3])) if name == "Set Deaths" else (a[1], int(a[2]))
            old = table.get(key, 0)
            table[key] = {"Set To": n, "Add": old + n, "Subtract": max(0, old - n)}[how]
        elif name == "Set Switch":
            self.switches[a[0]] = {"set": True, "clear": False,
                                   "randomize": self.rng.random() < .5 if a[1] == "randomize" else None}[a[1]]
        elif name == "Create Unit":
            self.units.setdefault((a[0], a[1]), []).extend([a[3]] * int(a[2]))
        elif name == "Move Unit":
            for key, spots in self.units.items():
                if key[0] == a[0] and a[1] in ("Any unit", key[1]):
                    self.units[key] = [a[4] if a[3] in ("Anywhere", s) else s for s in spots]
        elif name == "Remove Unit":
            for key in self.units:
                if key[0] == a[0] and a[1] in ("Any unit", key[1]):
                    self.units[key] = []
        elif name == "Display Text Message":
            self.texts.append((self.now, me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
        elif name not in ("Preserve Trigger", "Wait", "Play WAV", "Minimap Ping", "Center View", "Order",
                          "Move Location", "Set Alliance Status", "Set Mission Objectives",
                          "Modify Unit Hit Points", "Modify Unit Shield Points"):
            raise ValueError(f"모르는 동작: {name}")

    def step(self) -> None:
        self.counted = {k: len(v) for k, v in self.units.items()}
        for me in self.present + ["Player 7", "Player 8"]:
            for t in self.mine[me]:
                key = t["key"]
                if key and self.deaths.get(key[0], 0) != key[1] or me in t["spent"] or me in self.ended:
                    continue
                if all(self.holds(me, *c) for c in t["if"]):
                    for c in t["do"]:
                        self.act(me, *c)
                    if not t["again"]:
                        t["spent"].add(me)
        self.now += 1


def play(text: str, wing: str, counters: dict, fight: int, present, seed=0, win=.7, late=False,
         placed=(), limit=60000, watch=None, hold=40) -> World:
    """승산 win 으로 싸움을 가르며 끝까지 돈다. 싸움은 hold 바퀴 걸린다. watch(world) 는 바퀴마다 불린다."""
    w = World(text, present, seed, late, placed)
    dice, since = random.Random(seed + 1), 0
    while len(w.ended) < len(w.present) and w.now < limit:
        w.step()
        if watch:
            watch(w)
        since = since + 1 if w.deaths.get(("Player 8", counters["phase"]), 0) == fight else 0
        if since == hold:                    # 싸움이 끝났다고 친다
            lost = dice.random() > win
            for key in w.units:
                if (key[1] == wing) if lost else (key[0] == "Player 8"):
                    w.units[key] = []
    return w
