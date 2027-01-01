"""맵에 넣는 트리거 글을 그대로 돌려 보는 작은 기계. 시험이 쓴다. 싸움은 없고, 유닛이 어느 자리에 몇 기 있는지만 안다.

게임처럼 P9~P12, 빈자리, 지거나 나간 사람의 칸에 하는 일은 무시한다(OpenBW 의 player_slot_active). 유닛 수는 0 으로 읽힌다."""
from __future__ import annotations

import collections
import re

import scmap


def parse(text: str) -> list[tuple]:
    """[(주인 번호들, 조건들, 동작들, 되풀이하는가)]"""
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        who = [int(n) for n in re.findall(r"Player (\d)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        rows = []
        for part in (head, body):
            calls = re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)
            rows.append([(name, [a.strip().strip('"') for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,]+', args)]) for name, args in calls])
        keep = any(n == "Preserve Trigger" for n, _ in rows[1])
        out.append((who, [c for c in rows[0] if c[0] != "Always"], [a for a in rows[1] if a[0] != "Preserve Trigger"], keep))
    return out


class Board:
    """units[주인][자리][유닛] = 수. 자리는 서로 떨어진 것(muster, front, shop, wait, go …)만 쓰고 field 는 그 합이다."""
    INSIDE = {"field": ("muster", "front", "foe", "hunt"), "front": ("front", "foe")}
    NOTHING = ("Set Alliance Status", "Run AI Script", "Set Mission Objectives", "Leader Board Resources", "Leader Board Kills", "Leaderboard Computer Players",
               "Center View", "Play WAV", "Move Location", "Order", "Modify Unit Hanger Count", "Modify Unit Hit Points", "Modify Unit Shield Points")

    def __init__(self, text: str, people: list[int], starter: str, lords=("Zerg Overlord", 0), stale=False):
        self.rows, self.done = parse(text), set()
        self.units = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
        self.deaths, self.bank, self.score = collections.Counter(), collections.defaultdict(collections.Counter), collections.Counter()
        self.result, self.said, self.people = {}, collections.defaultdict(list), people
        self.stale = stale                            # 없는 사람의 죽음 수를 옛 값으로 읽는가. 거짓이면 0 이다
        for p in people:
            self.units[p][f"wait{p}"][starter] = 1
            self.units[p][f"nest{p}"][lords[0]] = lords[1]

    def here(self, owner: int) -> bool:
        return owner == 8 or owner in self.people and self.result.get(owner) != "Defeat"

    def spots(self, place: str, owner: int) -> list:
        if place == "Anywhere":
            return list(self.units[owner])
        name, seat = place[:-1], place[-1]
        inner = self.INSIDE.get(name, (name,))
        if name == "field":                           # 앞이 아닌 다른 나오는 자리도 싸움터 안이다
            inner = (*inner, *{n[:-1] for n in self.units[owner] if n.startswith("gate ") and n[-1] == seat})
        if name == "shop":
            inner = ("shop", "wait", "go", "nest", "heal", "hire", "vault")
        return [n + seat for n in inner]

    def find(self, owner: int, unit: str, place="Anywhere") -> list:
        out = []
        for spot in self.spots(place, owner):
            for kind, n in list(self.units[owner][spot].items()):
                house = bool(re.search("Barracks|Factory|Facility|Bay|Bunker|Turret|Cannon|Pylon|Colony|Hatchery", kind))
                men = not house and kind not in ("Data Disc", "Spider Mine", "Lurker Egg", "Zerg Egg") and "Beacon" not in kind
                if n > 0 and (kind == unit or unit == "Any unit" or unit == "Men" and men or unit == "Buildings" and house):
                    out.append((spot, kind, n))
        return out

    def test(self, me, name, a) -> bool:
        who = lambda s: me if s == "Current Player" else int(s[-1]) if s != "Player 12" else 12
        if name == "Elapsed Time":
            return True
        if name in ("Command", "Bring"):
            got = sum(n for *_, n in self.find(who(a[0]), a[1], a[2] if name == "Bring" else "Anywhere"))
        elif name == "Deaths":
            got = self.deaths[who(a[0]), a[1]]
        elif name == "Accumulate":
            got = self.bank[who(a[0])][a[-1]]
            a = a[:-1]
        elif name == "Score":
            got = self.score[who(a[0])]
        else:
            raise AssertionError(f"모르는 조건 {name}")
        if not self.here(who(a[0])) and not (name == "Deaths" and self.stale):
            got = 0
        how, n = a[-2], int(a[-1])
        return got >= n if how == "At least" else got <= n if how == "At most" else got == n

    def act(self, me, name, a) -> None:
        who = lambda s: me if s == "Current Player" else int(s[-1]) if s != "Player 12" else 12
        if a and re.fullmatch(r"Player \d+|Current Player", a[0]) and not self.here(who(a[0])):
            return
        if name == "Set Deaths" or name == "Set Resources":
            book, key = (self.deaths, (who(a[0]), a[1])) if name == "Set Deaths" else (self.bank[who(a[0])], a[-1])
            how, n = (a[2], int(a[3])) if name == "Set Deaths" else (a[1], int(a[2]))
            book[key] = n if how == "Set To" else book[key] + n if how == "Add" else max(0, book[key] - n)
        elif name == "Set Score":
            self.score[who(a[0])] = max(0, self.score[who(a[0])] - int(a[2])) if a[1] == "Subtract" else int(a[2])
        elif name in ("Create Unit", "Create Unit with Properties"):
            self.units[who(a[0])][a[3]][a[1]] += int(a[2])
        elif name == "Move Unit":
            for spot, kind, n in self.find(who(a[0]), a[1], a[3]):
                self.units[who(a[0])][spot][kind] -= n
                self.units[who(a[0])][a[4]][kind] += n
        elif name == "Remove Unit":
            for spot, kind, n in self.find(who(a[0]), a[1]):
                self.units[who(a[0])][spot][kind] = 0
        elif name in ("Kill Unit At Location", "Remove Unit At Location"):
            left = 10 ** 6 if a[2] == "All" else int(a[2])
            for spot, kind, n in self.find(who(a[0]), a[1], a[3]):
                cut = min(n, left)
                self.units[who(a[0])][spot][kind] -= cut
                left -= cut
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ending[me] = name
        elif name not in self.NOTHING:
            raise AssertionError(f"모르는 동작 {name}")

    def cycle(self, times=1) -> None:
        for _ in range(times):
            self.ending: dict = {}
            won = "Victory" in self.result.values()
            for me in (*sorted(self.people), 8):
                if me in self.result:
                    continue
                for k, (who, when, do, keep) in enumerate(self.rows):
                    if me in who and (k, me) not in self.done and all(self.test(me, *c) for c in when):
                        for step in do:
                            self.act(me, *step)
                        if not keep:
                            self.done.add((k, me))
            if won:                                   # 누가 이겼으면 결과가 없는 사람은 모두 진다
                self.ending.update({p: "Defeat" for p in self.people if p not in self.result and p not in self.ending})
            for p, how in self.ending.items():
                self.result[p] = how
                if how == "Defeat":
                    self.neutral(p)

    def neutral(self, p: int) -> None:
        for spot, rows in self.units[p].items():
            self.units[12][spot] += rows
        self.units[p].clear()

    def leave(self, p: int) -> None:
        """나간 사람. 유닛은 중립으로 남는다."""
        self.neutral(p)
        self.people = [q for q in self.people if q != p]
