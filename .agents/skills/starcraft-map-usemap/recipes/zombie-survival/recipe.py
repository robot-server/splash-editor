#!/usr/bin/env python3
"""좀비 생존 — 낮에 도시를 뒤지고 밤에 대피소를 지키다 탈출하는 맵을 만든다.

    python3 recipe.py out.scx [--theme 파일] [--nights 1~3] [--unit 역할=유닛] ...

지형은 data/city.txt, 자리는 data/places.json, 수치는 data/rules.json,
글은 data/theme.json 에서 읽는다. 원본 맵은 열지 않는다. EUD 는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402
from scmap import Cli, CliError  # noqa: E402

SIZE = 96
TIMER_UNIT = 0.672          # Countdown 한 단위의 실제 초 (Fastest)
CYCLES = 12                 # 하이퍼 트리거에서 1초에 도는 트리거 횟수 (약 2프레임)
FRAME = 0.042
HUMANS = ["Player 1", "Player 2", "Player 3", "Player 4"]
ALLY, FOE = "Player 7", "Player 8"
BEACON = "Terran Beacon"
GHOST = "Protoss Arbiter"   # 맵에 없는 유닛. 로케이션을 다른 로케이션 가운데로 옮길 때 쓴다.
TERRAIN = {",": 2, "~": 5, "=": 11, "#": 16}
# 바닥마다 흩을 장식의 수와 가장 큰 넓이(타일)
DECOR = {"Flagstones": (16, 16), "Crushed Rock": (26, 4), "Dirt": (12, 16), "Basilica": (18, 56)}
SEP = "\n\n//" + "-" * 65 + "//\n\n"

COLORS = {"기본": 2, "초록": 3, "연두": 4, "회색": 5, "흰색": 6, "빨강": 7, "노랑": 17}

# 죽음 수를 변수로 쓰는 칸. 모두 이 맵에 나타나지 않는 유닛이다.
# 같은 칸이라도 사람 칸과 P8 칸은 서로 다른 변수다.
VAR = {
    # 사람마다
    "here": "Disruption Web", "search": "Dark Swarm", "on_pad": "Scanner Sweep",
    "bite": "Protoss Scarab", "sick": "Protoss Interceptor", "down": "Spider Mine",
    "loot": "Nuclear Missile", "boarded": "Mutalisk Cocoon", "nag": "Zerg Egg",
    "rest": "Overmind Cocoon", "paid": "Lurker Egg", "ping": "Zerg Larva",
    # P8
    "phase": "Dark Swarm", "wave": "Scanner Sweep", "people": "Protoss Scarab",
    "reserve": "Protoss Interceptor", "alert": "Spider Mine", "herd": "Nuclear Missile",
    "ship": "Mutalisk Cocoon", "dark": "Lurker Egg",
}
# 어느 건물을 뒤졌는지 사람마다 적어 두는 칸. 건물 수만큼 앞에서부터 쓴다.
SPOT_VARS = ["Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den",
             "Zerg Defiler Mound", "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Evolution Chamber",
             "Zerg Ultralisk Cavern", "Zerg Spire", "Zerg Spawning Pool", "Zerg Creep Colony",
             "Zerg Spore Colony", "Zerg Sunken Colony", "Zerg Overmind", "Protoss Citadel of Adun",
             "Protoss Templar Archives", "Protoss Stargate", "Protoss Fleet Beacon",
             "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Protoss Shield Battery",
             "Protoss Observatory"]
LOST_RADIO, LOST_ALL = 198, 199

# 바꿀 수 없는 역할과 까닭
FIXED = {
    "workshop": "사람을 뽑는 버튼이 있는 건물은 배럭뿐이다",
    "ally": "배럭이 뽑는 유닛이어야 한다",
    "repairer": "서플라이와 벙커를 짓고 고치는 유닛은 SCV 뿐이다",
    "barricade": "SCV 가 짓고 인구를 주는 건물은 서플라이 디포뿐이다",
    "bunker": "사람이 들어가 쏘는 건물은 벙커뿐이다",
}
# 플레이어가 실제로 만들 수 있는 역할. 나머지 생산 버튼은 모두 뺀다.
OPEN = ("ally", "barricade", "bunker")


def load(name):
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def load_city():
    with open(os.path.join(HERE, "data", "city.txt"), encoding="utf-8") as f:
        rows = [r.rstrip("\n") for r in f if r.strip() and not r.startswith(";")]
    half = SIZE // 2
    if len(rows) != half or any(len(r) != half for r in rows):
        raise SystemExit(f"city.txt 는 {half}칸 x {half}줄이어야 합니다.")
    bad = {c for r in rows for c in r} - set(TERRAIN) - {"."}
    if bad:
        raise SystemExit(f"city.txt 에 모르는 글자가 있습니다: {sorted(bad)}")
    return rows


# ------------------------------------------------------------------ 글

def plain(text, **values):
    """자리표시를 채우고 색을 뗀 글 (맵 이름·유닛 이름처럼 색이 없는 자리용)."""
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    return re.sub(r"\{(%s)\}" % "|".join(COLORS), "", text)


def rich(text, **values):
    """트리거 글 문법으로 바꾼다. 색은 \\xNN, 줄바꿈은 \\n 이다."""
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("|", "\\n")
    text = re.sub(r"\{(%s)\}" % "|".join(COLORS),
                  lambda m: "\\x%02X" % COLORS[m.group(1)], text)
    left = re.search(r"\{[^}]*\}", text)
    if left:
        raise SystemExit(f"글에 채우지 못한 자리가 있습니다: {left.group()} — {text}")
    return "\\x02" + text


# ------------------------------------------------------------------ 트리거 조립

def names(who):
    who = [who] if isinstance(who, str) else who
    return ",".join(f'"{w}"' for w in who)


def trig(who, conds, acts, keep=True, note=None):
    acts = list(acts)
    if keep:
        acts.append("Preserve Trigger()")
    if note:                    # 맵에 남는 글이라 영문으로만 적는다
        acts.append(f'Comment("{note}")')
    if len(conds) > 16 or len(acts) > 64:
        raise SystemExit(f"트리거가 너무 깁니다: {note} ({len(conds)}/{len(acts)})")
    return (f"Trigger({names(who)}){{\nConditions:\n"
            + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def is_(who, var, how, n):
    return f'Deaths("{who}", "{VAR[var]}", {how}, {n})'


def put(who, var, how, n):
    return f'Set Deaths("{who}", "{VAR[var]}", {how}, {n})'


ME = "Current Player"


def cycles(seconds):
    return max(1, round(seconds * CYCLES))


def units_of_timer(seconds):
    return max(0, round(seconds / TIMER_UNIT))


def timer_at_most(seconds):
    return f"Countdown Timer(At most, {units_of_timer(seconds)})"


def dist_switches(index):
    """0~3 을 스위치 둘의 켜짐으로."""
    return bool(index & 1), bool(index & 2)


def sw(name, on):
    return f'Switch("{name}", {"set" if on else "not set"})'


class Script:
    """규칙과 글을 트리거로 바꾼다."""

    def __init__(self, rules, places, theme, extra=""):
        self.r, self.p, self.t = rules, places, theme
        self.u = rules["units"]
        self.sec = rules["seconds"]
        self.nights = len(rules["nights"])
        self.kinds = list(rules["foes"])
        self.loot_kinds = list(rules["loot"])
        self.spots = spot_vars(rules, places)
        self.extra = extra
        self.out = []

    # -- 도우미 ------------------------------------------------------
    def say(self, key, **values):
        return ('Display Text Message(Always Display, "%s")'
                % rich(self.t["messages"][key], **values))

    def play(self, key):
        path, ms = self.r["sounds"][key]
        return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def phase(self, n, how="Exactly"):
        return is_(FOE, "phase", how, n)

    def hero(self, how, n, who=ME):
        return f'Command("{who}", "{self.u["survivor"]}", {how}, {n})'

    def on(self, loc):
        return f'Bring("{ME}", "{self.u["survivor"]}", "{loc}", At least, 1)'

    def seen(self, i, how, n, who=ME):
        return f'Deaths("{who}", "{self.spots[i]}", {how}, {n})'

    def foe_attack(self, where, target):
        return f'Order("{FOE}", "Men", "{where}", "{target}", attack)'

    # -- 전체 --------------------------------------------------------
    def build(self):
        self.setup()
        self.search()
        self.infection()
        self.fallen()
        self.announce()
        self.fuel()
        self.ending()
        self.clock()
        self.waves()
        if self.extra:
            self.out.append(self.extra)
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    def goals_text(self):
        return rich(self.t["objectives"], 총밤=self.nights, 뒤짐초=self.sec["search"], 쉼초=self.sec["rest"])

    def setup(self):
        st = self.r["start"]
        look = [f'Create Unit("{ME}", "Map Revealer", 1, "pad {i}")' for i in range(len(self.spots))]
        self.add(HUMANS, [], [
            f'Set Alliance Status("{ALLY}", Ally)', f'Set Alliance Status("{FOE}", Enemy)',
            *[f'Set Alliance Status("{h}", Ally)' for h in HUMANS],
            put(ME, "here", "Set To", 1), put(FOE, "people", "Add", 1),
            f'Set Resources("{ME}", Set To, {st["scrap"]}, ore)',
            f'Set Resources("{ME}", Set To, {st["medicine"]}, gas)',
            f'Set Mission Objectives("{self.goals_text()}")',
            f'Leader Board Kills("{plain(self.t["leaderboard"])}", "Any unit")',
            "Leaderboard Computer Players(disabled)",
            self.say("start"), *look], keep=False, note="setup")
        # 뒤질 곳의 지형을 잠깐 밝혀 미니맵에 남긴다.
        self.add(HUMANS, ["Elapsed Time(At least, 4)"],
                 [f'Remove Unit("{ME}", "Map Revealer")'], keep=False, note="hide city")
        self.add(ALLY, [], [*[f'Set Alliance Status("{h}", Ally)' for h in HUMANS],
                            f'Set Alliance Status("{FOE}", Enemy)'], keep=False)
        self.add(FOE, [], [*[f'Set Alliance Status("{h}", Enemy)' for h in HUMANS + [ALLY]],
                           put(FOE, "reserve", "Set To", st["reserve"])], keep=False)
        for h in HUMANS:
            # 빈 자리는 치우고, 그 자리 몫의 건물은 뒤진 것으로 친다.
            self.add(FOE, ["Elapsed Time(At least, 4)", is_(h, "here", "Exactly", 0)],
                     [f'Remove Unit("{h}", "Any unit")',
                      *[f'Set Deaths("{h}", "{v}", Set To, 1)' for v in self.spots]],
                     keep=False, note="empty slot")
        for i in range(len(self.spots)):
            self.add(FOE, [self.seen(i, "At least", 1, h) for h in HUMANS],
                     [f'Remove Unit At Location("{ALLY}", "{BEACON}", All, "pad {i}")'],
                     keep=False, note=f"pad {i} done")

    # -- 뒤지기 ------------------------------------------------------
    def search(self):
        need = cycles(self.sec["search"])
        spots = self.p["search"]
        self.add(HUMANS, [], [put(ME, "on_pad", "Set To", 0)])
        self.add(HUMANS, [is_(ME, "nag", "At least", 1)], [put(ME, "nag", "Subtract", 1)])
        for i in range(len(spots)):
            self.add(HUMANS, [self.on(f"pad {i}"), self.seen(i, "Exactly", 0)],
                     [put(ME, "on_pad", "Set To", 1), put(ME, "search", "Add", 1), put(ME, "nag", "Set To", cycles(6))])
            self.add(HUMANS, [self.on(f"pad {i}"), self.seen(i, "At least", 1), is_(ME, "nag", "Exactly", 0)],
                     [put(ME, "nag", "Set To", cycles(6)), self.say("already")])
        self.add(HUMANS, [is_(ME, "on_pad", "Exactly", 0), is_(ME, "search", "At least", 1)],
                 [put(ME, "search", "Set To", 0)])
        self.add(HUMANS, [is_(ME, "search", "Exactly", 2)],
                 [self.say("searching", 뒤짐초=self.sec["search"])])
        for i, spot in enumerate(spots):
            kind = self.loot_kinds.index(spot["kind"]) + 1
            self.add(HUMANS, [is_(ME, "search", "At least", need), self.on(f"pad {i}"), self.seen(i, "Exactly", 0)],
                     [f'Set Deaths("{ME}", "{self.spots[i]}", Set To, 1)', put(ME, "search", "Set To", 0),
                      put(ME, "loot", "Set To", kind),
                      f'Move Location("{ME}", "{self.u["survivor"]}", "pad {i}", "found")',
                      *[f'Set Switch("luck {n}", randomize)' for n in (1, 2, 3)],
                      self.play("found")], note=f"search {i}")
        # 결과: luck 1 이 켜지면 첫째(4/8), 아니고 luck 2 면 둘째(2/8), 나머지는 1/8 씩.
        luck = [[sw("luck 1", True)], [sw("luck 1", False), sw("luck 2", True)],
                [sw("luck 1", False), sw("luck 2", False), sw("luck 3", True)],
                [sw("luck 1", False), sw("luck 2", False), sw("luck 3", False)]]
        for k, kind in enumerate(self.loot_kinds, 1):
            for cond, gift in zip(luck, self.r["loot"][kind]):
                self.add(HUMANS, [is_(ME, "loot", "Exactly", k), *cond],
                         [put(ME, "loot", "Set To", 0), *self.gift(gift)], note=f"loot {k}")

    def gift(self, gift):
        acts = []
        for role, n in gift.items():
            if role == "scrap":
                acts += [f'Set Resources("{ME}", Add, {n}, ore)', self.say("found_scrap", 수=n)]
            elif role == "medicine":
                acts += [f'Set Resources("{h}", Add, {n}, gas)' for h in HUMANS]
                acts.append(self.say("found_medicine", 수=n))
            elif role in self.r["foes"]:
                acts += [f'Create Unit("{FOE}", "{self.u[role]}", {n}, "found")', self.say("ambush")]
            else:
                acts += [f'Create Unit("{ME}", "{self.u[role]}", {n}, "found")',
                         self.say("found_people", 이름=plain(self.t["units"][role]), 수=n)]
        return acts

    # -- 감염 --------------------------------------------------------
    def infection(self):
        biters = [self.u[k] for k, v in self.r["foes"].items() if v.get("bites")]
        total, limit = cycles(self.sec["infection"]), cycles(self.sec["bite"])
        hurry = 15
        for i, h in enumerate(HUMANS, 1):
            body = f"body {i}"
            near = lambda unit, how, n: f'Bring("{FOE}", "{unit}", "{body}", {how}, {n})'
            alive = self.hero("At least", 1, h)
            self.add(h, [alive], [f'Move Location("{h}", "{self.u["survivor"]}", "Anywhere", "{body}")'])
            for b in biters:
                self.add(h, [alive, is_(h, "sick", "Exactly", 0), near(b, "At least", 1)],
                         [put(h, "bite", "Add", 1)])
            self.add(h, [is_(h, "bite", "At least", 1), *[near(b, "Exactly", 0) for b in biters]],
                     [put(h, "bite", "Subtract", 1)])
            self.add(h, [is_(h, "bite", "At least", limit), alive],
                     [put(h, "bite", "Set To", 0), put(h, "sick", "Set To", total),
                      self.say("bitten", 감염초=self.sec["infection"]), self.play("bitten"),
                      'Minimap Ping("clinic")'], note="bitten")
            # 시간이 다 되면 그 자리에서 좀비로 바뀐다.
            self.add(h, [is_(h, "sick", "Exactly", 1), alive],
                     [put(h, "sick", "Set To", 0),
                      f'Kill Unit("{h}", "{self.u["survivor"]}")',
                      f'Create Unit("{FOE}", "{biters[0]}", 2, "{body}")',
                      self.say("turned")], note="turned")
        self.add(HUMANS, [is_(ME, "sick", "At least", 2)], [put(ME, "sick", "Subtract", 1)])
        self.add(HUMANS, [is_(ME, "sick", "Exactly", cycles(hurry))],
                 [self.say("infection_hurry", 남은초=hurry), self.play("bitten")])
        self.add(HUMANS, [is_(ME, "sick", "At least", 2), self.on("clinic"),
                          f'Accumulate("{ME}", At least, 1, gas)'],
                 [put(ME, "sick", "Set To", 0),
                  *[f'Set Resources("{h}", Subtract, 1, gas)' for h in HUMANS],
                  f'Modify Unit Hit Points("{ME}", "{self.u["survivor"]}", 100, 0, "Anywhere")',
                  self.say("cured"), self.play("cured")], note="cured")
        # 치료소에 잠깐 서 있으면 체력이 찬다. 떠났다 와야 다시 쓸 수 있다.
        long = cycles(self.sec["rest"])
        self.add(HUMANS, [self.on("clinic"), is_(ME, "sick", "Exactly", 0),
                          is_(ME, "rest", "At most", long)], [put(ME, "rest", "Add", 1)])
        self.add(HUMANS, [f'Bring("{ME}", "{self.u["survivor"]}", "clinic", Exactly, 0)'],
                 [put(ME, "rest", "Set To", 0)])
        self.add(HUMANS, [is_(ME, "rest", "Exactly", long)],
                 [put(ME, "rest", "Add", 1), self.say("rested"),
                  f'Modify Unit Hit Points("{ME}", "{self.u["survivor"]}", 100, 0, "Anywhere")'], note="rested")
        self.add(HUMANS, [is_(ME, "sick", "At least", 2), self.on("clinic"),
                          f'Accumulate("{ME}", Exactly, 0, gas)', is_(ME, "nag", "Exactly", 0)],
                 [put(ME, "nag", "Set To", cycles(6)), self.say("no_medicine")])

    # -- 쓰러짐 ------------------------------------------------------
    def fallen(self):
        last = 2 * self.nights
        playing = [self.phase(1, "At least"), self.phase(last, "At most")]
        gone = self.hero("Exactly", 0)
        back = [f'Create Unit("{ME}", "{self.u["survivor"]}", 1, "rally")', put(ME, "down", "Set To", 0),
                'Center View("rally")']
        self.add(HUMANS, [gone], [put(ME, "sick", "Set To", 0), put(ME, "bite", "Set To", 0),
                                  put(ME, "search", "Set To", 0)])
        self.add(HUMANS, [gone, *playing], [put(ME, "down", "Add", 1)])
        self.add(HUMANS, [is_(ME, "down", "Exactly", 1)],
                 [put(ME, "down", "Add", 1), self.say("down")])
        for left in range(self.r["start"]["reserve"]):
            self.add(HUMANS, [gone, *playing, is_(ME, "down", "At least", cycles(self.sec["revive"])),
                              is_(FOE, "reserve", "Exactly", left + 1)],
                     [put(FOE, "reserve", "Subtract", 1), *back, self.say("revive", 수=left)], note="reserve")
        for n in range(2, self.nights + 1):
            self.add(HUMANS, [self.phase(2 * n - 1), gone], [*back, self.say("dawn_revive")],
                     keep=False, note="dawn revive")

    # -- 안내 --------------------------------------------------------
    def announce(self):
        for n in range(1, self.nights + 1):
            cost = self.r["nights"][n - 1].get("fuel", 0)
            day = [self.say("day", 밤=n), *([self.say("fuel_need", 수=cost)] if cost else []),
                   self.play("dawn"), put(ME, "ping", "Set To", 1), put(ME, "paid", "Set To", 0)]
            if n > 1:
                day.append(f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")')
            self.add(HUMANS, [self.phase(2 * n - 1)], day, keep=False, note=f"day {n}")
            self.add(HUMANS, [self.phase(2 * n)], [self.say("night", 밤=n), self.play("night"),
                                                   'Minimap Ping("radio")'], keep=False, note=f"night {n}")
        # 아침마다 아직 안 뒤진 곳만 미니맵에 찍는다.
        for i in range(len(self.spots)):
            self.add(HUMANS, [is_(ME, "ping", "Exactly", 1), self.seen(i, "Exactly", 0)],
                     [f'Minimap Ping("pad {i}")'])
        self.add(HUMANS, [is_(ME, "ping", "Exactly", 1)], [put(ME, "ping", "Set To", 0)])
        for i, d in enumerate(self.p["entries"]):
            a, b = dist_switches(i)
            self.add(HUMANS, [is_(FOE, "alert", "Exactly", 1), sw("road 1", a), sw("road 2", b)],
                     [self.say("wave", 방향=self.t["directions"][d]), self.play("wave"),
                      f'Minimap Ping("road {i}")'], note=f"warn {i}")

    # -- 발전기 ------------------------------------------------------
    def fuel(self):
        """밤이 되면 사람마다 미네랄을 걷는다. 못 낸 사람 수만큼 좀비가 더 온다."""
        for n, night in enumerate(self.r["nights"], 1):
            cost = night.get("fuel", 0)
            if not cost:
                continue
            due = [self.phase(2 * n), is_(ME, "paid", "Exactly", 0)]
            self.add(HUMANS, [*due, f'Accumulate("{ME}", At least, {cost}, ore)'],
                     [put(ME, "paid", "Set To", 1), f'Set Resources("{ME}", Subtract, {cost}, ore)',
                      self.say("fuel_paid", 수=cost)], keep=False, note=f"fuel {n}")
            self.add(HUMANS, due, [put(ME, "paid", "Set To", 1), put(FOE, "dark", "Add", 1),
                                   self.say("fuel_short", 수=cost)], keep=False, note=f"no fuel {n}")

    # -- 끝 ----------------------------------------------------------
    def ending(self):
        out, over = 2 * self.nights + 1, 2 * self.nights + 2
        for i, spot in enumerate(self.p["pickups"]):
            a, b = dist_switches(i)
            self.add(HUMANS, [self.phase(out), is_(FOE, "ship", "Exactly", 1), sw("ship 1", a), sw("ship 2", b)],
                     [self.say("escape", 장소=self.t["pickups"][spot["name"]]), self.play("rescue"),
                      'Minimap Ping("ship")'], keep=False, note=f"ship {i}")
        self.add(HUMANS, [self.phase(out), is_(FOE, "ship", "Exactly", 1), self.on("ship")],
                 [put(ME, "boarded", "Set To", 1), f'Remove Unit("{ME}", "{self.u["survivor"]}")',
                  self.say("boarded")], keep=False, note="boarded")
        self.add(HUMANS, [self.phase(over), is_(ME, "boarded", "Exactly", 1)],
                 [self.say("win"), "Wait(4000)", "Victory()"], keep=False)
        self.add(HUMANS, [self.phase(over), is_(ME, "boarded", "Exactly", 0)],
                 [self.say("left_behind"), "Wait(4000)", "Defeat()"], keep=False)
        for code, key in ((LOST_RADIO, "lose_radio"), (LOST_ALL, "lose_all")):
            self.add(HUMANS, [self.phase(code)], [self.say(key), "Wait(4000)", "Defeat()"], keep=False)

    # -- 낮과 밤 (P8) ------------------------------------------------
    def clock(self):
        last, out, over = 2 * self.nights, 2 * self.nights + 1, 2 * self.nights + 2
        self.add(FOE, [is_(FOE, "alert", "Exactly", 1)], [put(FOE, "alert", "Set To", 0)])
        # 졌는지 먼저 본다.
        playing = [self.phase(1, "At least"), self.phase(last, "At most")]
        self.add(FOE, [*playing, f'Command("{ALLY}", "{self.u["radio"]}", Exactly, 0)'],
                 [put(FOE, "phase", "Set To", LOST_RADIO), "Pause Timer()"], keep=False)
        nobody = [self.hero("Exactly", 0, h) for h in HUMANS]
        self.add(FOE, [*playing, is_(FOE, "reserve", "Exactly", 0), *nobody],
                 [put(FOE, "phase", "Set To", LOST_ALL), "Pause Timer()"], keep=False)
        # 뒤 단계부터 적어 한 번에 두 단계를 넘지 않게 한다.
        self.add(FOE, [self.phase(out), timer_at_most(0), is_(FOE, "ship", "Exactly", 1)],
                 [put(FOE, "phase", "Set To", over)], keep=False)
        self.add(FOE, [self.phase(out), is_(FOE, "ship", "Exactly", 1), *nobody],
                 [put(FOE, "phase", "Set To", over)], keep=False)
        self.add(FOE, [self.phase(last), timer_at_most(0)],
                 [put(FOE, "phase", "Set To", out), put(FOE, "wave", "Set To", 0),
                  put(FOE, "herd", "Set To", 0),
                  f'Set Countdown Timer(Set To, {units_of_timer(self.sec["escape"])})',
                  'Set Switch("ship 1", randomize)', 'Set Switch("ship 2", randomize)'],
                 keep=False, note="escape")
        for i in range(len(self.p["pickups"])):
            a, b = dist_switches(i)
            self.add(FOE, [self.phase(out), is_(FOE, "ship", "Exactly", 0), sw("ship 1", a), sw("ship 2", b)],
                     [f'Move Location("{FOE}", "{GHOST}", "pickup {i}", "ship")',
                      f'Create Unit("{ALLY}", "{BEACON}", 1, "ship")',
                      f'Create Unit("{ALLY}", "{self.u["rescue"]}", 1, "ship")',
                      put(FOE, "ship", "Set To", 1)], keep=False)
        index = {sp["name"]: i for i, sp in enumerate(self.p["search"])}
        for n in range(self.nights, 0, -1):
            self.add(FOE, [self.phase(2 * n - 1), timer_at_most(0)],
                     [put(FOE, "phase", "Set To", 2 * n), put(FOE, "wave", "Set To", 0),
                      put(FOE, "herd", "Set To", 0),
                      f'Set Countdown Timer(Set To, {units_of_timer(self.sec["night"])})',
                      self.foe_attack("Anywhere", "radio")], keep=False, note=f"start night {n}")
            when = ([self.phase(0), f"Elapsed Time(At least, {units_of_timer(self.sec['prologue'])})"]
                    if n == 1 else [self.phase(2 * n - 2), timer_at_most(0)])
            self.add(FOE, when, [
                put(FOE, "phase", "Set To", 2 * n - 1), put(FOE, "dark", "Set To", 0),
                f'Set Countdown Timer(Set To, {units_of_timer(self.sec["day"])})',
                *[f'Create Unit("{FOE}", "{self.u[kind]}", {count}, "nap {index[spot]}")'
                  for spot, kind, count in self.r["nights"][n - 1]["sleepers"]],
            ], keep=False, note=f"start day {n}")
        # 무리가 길에서 멈추지 않게 이따금 다시 부른다.
        for target, phases in (("radio", [2 * n for n in range(1, self.nights + 1)]), ("ship", [out])):
            for ph in phases:
                self.add(FOE, [self.phase(ph)], [put(FOE, "herd", "Add", 1)])
                self.add(FOE, [self.phase(ph), is_(FOE, "herd", "At least", cycles(20))],
                         [put(FOE, "herd", "Set To", 0), self.foe_attack("Anywhere", target)], note="regroup")

    # -- 떼 ----------------------------------------------------------
    def waves(self):
        lots = [(2 * n, self.sec["night"], night["waves"], "radio")
                for n, night in enumerate(self.r["nights"], 1)]
        lots.append((2 * self.nights + 1, self.sec["escape"], self.r["escape_waves"], "ship"))
        for i in range(len(self.p["entries"])):
            a, b = dist_switches(i)
            self.add(FOE, [is_(FOE, "alert", "Exactly", 2), sw("road 1", a), sw("road 2", b)],
                     [f'Move Location("{FOE}", "{GHOST}", "road {i}", "spawn")',
                      put(FOE, "alert", "Set To", 1)])
        for phase, length, waves, target in lots:
            for j, w in enumerate(waves):
                # 예고: 나올 길을 뽑고 alert 를 2 로 둔다. 다음 바퀴에 길목으로
                # 로케이션을 옮기며 1 로 내리고, 그다음 바퀴에 사람들이 1 을 보고 알린다.
                self.add(FOE, [self.phase(phase), is_(FOE, "wave", "Exactly", 2 * j),
                               timer_at_most(length - w["at"] + self.sec["warning"])],
                         [put(FOE, "wave", "Add", 1), put(FOE, "alert", "Set To", 2),
                          'Set Switch("road 1", randomize)', 'Set Switch("road 2", randomize)'],
                         keep=False, note=f"warn {phase}-{j + 1}")
                due = [self.phase(phase), is_(FOE, "wave", "Exactly", 2 * j + 1),
                       timer_at_most(length - w["at"])]
                for extra in range(len(HUMANS) - 1, 0, -1):
                    if self.spawn(w.get("more", {})):
                        self.add(FOE, [*due, is_(FOE, "people", "At least", extra + 1)],
                                 self.spawn(w["more"]), keep=False, note=f"more {extra + 1}")
                dark = self.r["nights"][phase // 2 - 1].get("blackout", {}) if phase <= 2 * self.nights else {}
                if j == 0 and dark:                           # 불이 꺼진 만큼 첫 떼에 붙는다
                    for k in range(1, len(HUMANS) + 1):
                        self.add(FOE, [*due, is_(FOE, "dark", "At least", k)], self.spawn(dark),
                                 keep=False, note=f"dark {k}")
                self.add(FOE, due, [*self.spawn(w), put(FOE, "wave", "Add", 1),
                                    self.foe_attack("spawn", target)],
                         keep=False, note=f"wave {phase}-{j + 1}")

    def spawn(self, counts):
        return [f'Create Unit("{FOE}", "{self.u[k]}", {counts[k]}, "spawn")'
                for k in self.kinds if counts.get(k)]


def spot_vars(rules, places):
    """뒤질 곳마다 죽음 수 칸을 하나씩 준다. 맵에 나오는 유닛은 건너뛴다."""
    free = [v for v in SPOT_VARS if v not in rules["units"].values()]
    if len(places["search"]) > len(free):
        raise SystemExit(f"뒤질 곳은 {len(free)}군데까지 놓을 수 있습니다.")
    return free[:len(places["search"])]


# ------------------------------------------------------------------ 맵 조립

def half(unit_w, unit_h):
    """가로·세로가 홀수 타일인 건물은 칸 가운데(+16)에 놓아야 격자에 맞는다."""
    return (16 if unit_w % 2 else 0), (16 if unit_h % 2 else 0)


class Builder:
    def __init__(self, out, rules, places, theme, extra=""):
        self.rules, self.places, self.theme, self.extra = rules, places, theme, extra
        self.u = rules["units"]
        self.c = Cli(out)
        self.c.run("new", out, str(SIZE), str(SIZE), str(places["tileset"]),
                   "--install", self.c.install, "--terrain", "8")
        self.stats = {v["name"]: v for v in
                      json.loads(self.c.run("unit-stats", self.c.install, "--json")).values()}

    def terrain(self):
        rows = load_city()
        strokes = []
        for ch in ",~=#":           # 뒤에 그린 것이 앞의 것을 덮는다
            for r, row in enumerate(rows):
                for i, c in enumerate(row):
                    if c == ch:
                        strokes += [(2 * i, j, TERRAIN[ch], 1)
                                    for j in (2 * r, 2 * r + 1) if (i + j) % 2 == 0]
        self.c.isom_batch(strokes)

    def put(self, unit, at, owner):
        """적어 둔 자리에 그대로 놓는다. 못 놓는 자리면 옮기지 않고 멈춘다."""
        spot = self.c.nearest_legal(unit, at[0], at[1], SIZE, SIZE)
        if spot != tuple(at):
            raise SystemExit(f"{unit} 을 {tuple(at)} 에 놓을 수 없습니다 (가까운 빈 자리 {spot}).")
        st = self.stats[unit]
        dx, dy = half(st["place_w"], st["place_h"])
        self.c.place(unit, at[0], at[1], owner, dx, dy)

    def area(self, name, at, w, h):
        """at 을 가운데로 하는 w x h 타일 로케이션. 비콘(3x2)은 +16 픽셀 치우친다."""
        cx, cy = at[0] * 32 + (16 if w % 2 else 0), at[1] * 32 + (16 if h % 2 else 0)
        box = [cx - w * 16, cy - h * 16, cx + w * 16, cy + h * 16]
        box = [min(max(v, 0), SIZE * 32) for v in box]
        self.c.edit("location", "add", self.c.path, *map(str, box), "--name", name)

    def settings(self):
        c, t = self.c, self.theme
        c.set_map_name(plain(t["title"]), plain(t["description"], 총밤=len(self.rules["nights"])))
        for n in range(1, 9):
            human = n <= len(HUMANS)
            slot = "열림" if human else "컴퓨터" if n >= 7 else "사용 안 함"
            c.edit("player", "set", c.path, str(n), "--race", "저그" if n == 8 else "테란",
                   "--slot", slot, "--force", "2" if n == 8 else "1")
        for n, key in ((1, "survivors"), (2, "infected")):
            team = "on" if n == 1 else "off"
            c.edit("force", "set", c.path, str(n), "--name", plain(t["forces"][key]),
                   "--allied-victory", "off", "--shared-vision", team,
                   "--random-allies", team, "--randomize-start", "off")

    def buttons(self):
        """생산·업그레이드·기술을 모두 막는다. 쓰는 것은 roles 에서 다시 연다.

        트리거의 Create Unit 은 생산을 막아도 된다. 공개된 유즈맵 41장 가운데 16장이
        자기 플레이어에게 막아 둔 유닛을 트리거로 만든다.
        """
        c = self.c
        for unit in range(228):
            c.edit("unitdef", "set", c.path, str(unit), "--uses-default", "none", "--buildable", "none")
        for n in range(61):
            c.edit("upgrade", "set", c.path, str(n), "--start-level", "0", "--max-level", "0")
        for n in range(44):
            c.edit("tech", "set", c.path, str(n), "--uses-default", "none", "--available", "none",
                   "--researched", "none")

    def roles(self):
        """역할마다 이름과 능력치를 적고, 만들 수 있는 것만 연다."""
        for role, unit in self.u.items():
            self.define(unit, plain(self.theme["units"][role]), self.rules["stats"][role], role in OPEN)
        for extra in self.rules.get("settings", []):
            self.define(extra["unit"], extra["name"], extra, extra.get("open", False))
        self.c.run("unitdef", "sync-weapons", self.c.path, self.c.install, "--in-place")

    def define(self, unit, name, st, open_):
        self.c.edit("unitdef", "set", self.c.path, unit, "--default", "off", "--name", name,
                    "--hp", str(st["hp"]), "--shields", "0", "--armor", str(st.get("armor", 0)),
                    "--minerals", str(st.get("cost", 0)), "--gas", "0",
                    "--build-time", str(round(st.get("build", 1) / FRAME)), "--uses-default", "none",
                    "--buildable", "1,2,3,4" if open_ else "none")

    def objects(self):
        p, u = self.places, self.u
        self.put(u["radio"], p["radio"], 7)
        self.put(u["clinic"], p["clinic"]["building"], 7)
        self.put(BEACON, p["clinic"]["pad"], 7)
        for i in range(len(HUMANS)):
            self.c.place("Start Location", *p["survivors"][i], i + 1)
            for role, key in (("workshop", "workshops"), ("barricade", "barricades"),
                              ("repairer", "repairers"), ("survivor", "survivors")):
                self.put(u[role], p[key][i], i + 1)
        self.c.place("Start Location", *p["radio"], 7)
        self.c.place("Start Location", *p["entries"]["북"], 8)
        for s in p["search"]:
            self.put(u[s["kind"]], s["building"], 12)
            self.put(BEACON, s["pad"], 7)
        for x in p.get("units", []):
            self.put(u.get(x["unit"], x["unit"]), x["at"], x["owner"])
        # 빈 건물은 부술 수 없게 한다.
        for unit in self.c.units():
            if unit["owner"] == 12:
                self.c.edit("unit", "set", self.c.path, str(unit["index"]), "--invincible", "on")

    def locations(self):
        p = self.places
        self.area("radio", p["radio"], 4, 3)
        self.area("rally", p["rally"], 5, 3)
        self.area("clinic", p["clinic"]["pad"], 3, 2)
        for i, s in enumerate(p["search"]):
            self.area(f"pad {i}", s["pad"], 3, 2)
            self.area(f"nap {i}", s["nap"], 3, 3)
        for i, at in enumerate(p["entries"].values()):
            self.area(f"road {i}", at, 4, 4)
        for i, s in enumerate(p["pickups"]):
            self.area(f"pickup {i}", s["at"], 5, 4)
        self.area("spawn", next(iter(p["entries"].values())), 4, 4)
        self.area("ship", p["pickups"][0]["at"], 5, 4)
        self.area("found", p["search"][0]["pad"], 3, 2)
        for i in range(len(HUMANS)):
            self.area(f"body {i + 1}", p["survivors"][i], 2, 2)
        for x in p.get("locations", []):
            self.area(x["name"], x["at"], *x["size"])

    def check_walk(self):
        """대피소에서 뒤질 곳·길목·탈출 지점까지 모두 걸어갈 수 있는지 본다."""
        p = self.places
        grid = scmap.walk_grid(self.c, p["tileset"], 0, 0, SIZE, SIZE)
        goals = [(d, at) for d, at in p["entries"].items()]
        goals += [(s["name"], s["pad"]) for s in p["search"]]
        goals += [("clinic", p["clinic"]["pad"])]
        goals += [(s["name"], s["at"]) for s in p["pickups"]]
        x, y = p["rally"][0] * 4 + 2, p["rally"][1] * 4 + 2
        seen, queue = {(x, y)}, [(x, y)]
        while queue:
            x, y = queue.pop()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= q[0] < SIZE * 4 and 0 <= q[1] < SIZE * 4 and q not in seen and grid[q[1]][q[0]]:
                    seen.add(q)
                    queue.append(q)
        cut = [name for name, at in goals if (at[0] * 4 + 2, at[1] * 4 + 2) not in seen]
        if cut:
            raise SystemExit(f"대피소에서 걸어갈 수 없는 곳이 있습니다: {', '.join(cut)}")
        return seen

    def script(self):
        maker = Script(self.rules, self.places, self.theme, self.extra)
        text = maker.build()
        found = []
        for name in re.findall(r'(?:Set )?Switch\("([^"]+)"', text):
            if name not in found:
                found.append(name)
        for i, name in enumerate(found, 1):
            self.c.edit("switch", "name", self.c.path, str(i), name)
        self.c.apply_triggers(text)
        n = len(self.rules["nights"])
        lines = [rich(x, 총밤=n, 뒤짐초=self.rules["seconds"]["search"]) for x in self.theme["briefing"]]
        goal = maker.goals_text()
        # 글이 차례대로 나오도록 한 덩이에 넣는다. 읽을 시간은 한 줄에 7초다.
        acts = [f'Mission Objectives("{goal}")', f'Show Portrait("{self.u["survivor"]}", 0)']
        for line in lines:
            acts += [f'Text Message("{line}", 7000)', "Wait(7000)"]
        self.c.apply_briefing('Briefing("All players"){\n' + "".join(f"\t{x};\n" for x in acts) + "}")
        return text

    def decorate(self, seed):
        """길을 막지 않는 작은 장식을 흩는다.

        밑이 모두 같은 종류의 바닥인 자리에만 놓는다. 경계에 걸치면 도로
        가장자리나 건물터 벽이 네모나게 잘려 나간다.
        """
        rng = random.Random(seed)
        ts = self.places["tileset"]
        ground = scmap.group_terrain_name(ts)
        kind = [[ground.get(t >> 4) for t in row] for row in self.c.tiles(0, 0, SIZE, SIZE)]
        walk = scmap.doodad_walk_table(ts)
        pool = {}
        for d in self.c.doodad_catalogue():
            if d["kind"] in DECOR and d["w"] * d["h"] <= DECOR[d["kind"]][1]:
                if d["kind"] == "Basilica" or walk.get(d["id"], {}).get("walk"):
                    pool.setdefault(d["kind"], []).append(d)
        busy = [[False] * SIZE for _ in range(SIZE)]
        for x, y in self.solid_spots():
            for yy in range(max(0, y - 3), min(SIZE, y + 3)):
                for xx in range(max(0, x - 4), min(SIZE, x + 4)):
                    busy[yy][xx] = True
        cells = [(x, y) for y in range(1, SIZE - 9) for x in range(1, SIZE - 9)]
        rng.shuffle(cells)
        left = {k: v[0] for k, v in DECOR.items()}
        for x, y in cells:
            k = kind[y][x]
            if not left.get(k) or not pool.get(k):
                continue
            d = rng.choice(pool[k])
            under = [(xx, yy) for yy in range(y - 1, y + d["h"] + 1) for xx in range(x - 1, x + d["w"] + 1)]
            if any(kind[yy][xx] != k or busy[yy][xx] for xx, yy in under):
                continue
            scmap.place_doodad(self.c, d["id"], x, y, d["w"], d["h"])
            left[k] -= 1
            for yy in range(max(0, y - 2), y + d["h"] + 2):
                for xx in range(max(0, x - 2), x + d["w"] + 2):
                    busy[yy][xx] = True

    def solid_spots(self):
        p = self.places
        spots = [p["radio"], p["clinic"]["building"], p["clinic"]["pad"], p["rally"],
                 *p["survivors"], *p["workshops"], *p["repairers"], *p["barricades"],
                 *p["entries"].values(), *(s["at"] for s in p["pickups"])]
        for s in p["search"]:
            spots += [s["building"], s["pad"], s["nap"]]
        return spots


# ------------------------------------------------------------------ 옵션

def check_units(rules, stats):
    """바꾼 유닛으로도 놀이가 도는지 본다."""
    units, foes = rules["units"], rules["foes"]
    buildings = {"workshop", "barricade", "bunker", "radio", "clinic", *rules["loot"]}
    biters = [k for k, v in foes.items() if v.get("bites")]
    for x in rules.get("settings", []):
        if x["unit"] not in stats or x["unit"] in units.values():
            raise SystemExit(f"settings 에 쓸 수 없는 유닛입니다: {x['unit']}")
    base = load("rules.json")["units"]
    for role, unit in units.items():
        if unit not in stats:
            raise SystemExit(f"모르는 유닛입니다: {unit} ({role})")
        if unit == base.get(role):
            continue
        st = stats[unit]
        if role in FIXED:
            raise SystemExit(f"{role} 은(는) 바꿀 수 없습니다: {FIXED[role]}.")
        is_building = bool(st["staredit_group"] & 0x10)
        if role in buildings:
            want = stats[base.get(role, base["warehouse"])]
            if not is_building or st["place_w"] > want["place_w"] or st["place_h"] > want["place_h"]:
                raise SystemExit(f"{role} 은(는) {want['place_w']}x{want['place_h']} 이하의 건물이어야 합니다: {unit}")
            if unit in ("Terran Refinery", "Protoss Assimilator", "Zerg Extractor") or st["ground_damage"]:
                raise SystemExit(f"{role} 에 쓸 수 없는 건물입니다: {unit}")
        elif role == "rescue":
            if not st["flyer"]:
                raise SystemExit(f"rescue 는 땅의 감염자가 때리지 못하는 공중 유닛이어야 합니다: {unit}")
        else:
            if is_building or st["flyer"] or not st["ground_damage"]:
                raise SystemExit(f"{role} 은(는) 땅을 걷고 지상을 때리는 유닛이어야 합니다: {unit}")
            if role in foes and st["permanent_cloak"]:
                raise SystemExit(f"{role} 은(는) 눈에 보이는 유닛이어야 합니다: {unit}")
            if role in biters and st["ground_range"] > 40:
                raise SystemExit(f"{role} 은(는) 붙어서 때리는 유닛이어야 감염이 됩니다: {unit}")
            if role in ("survivor", "officer") and unit in ("Infested Terran", "Terran Siege Tank (Siege Mode)"):
                raise SystemExit(f"{role} 에 쓸 수 없는 유닛입니다: {unit}")
    same = [u for u in units.values() if list(units.values()).count(u) > 1]
    if same:
        raise SystemExit(f"두 역할이 같은 유닛을 쓸 수 없습니다: {sorted(set(same))}")
    clash = set(units.values()) & (set(VAR.values()) | {GHOST, BEACON, "Map Revealer", "Start Location"})
    if clash:
        raise SystemExit(f"맵이 다른 데 쓰는 유닛입니다: {sorted(clash)}")


def scale(waves, by):
    """떼의 수를 배로 늘리거나 줄인다. 있던 종류는 적어도 하나 남긴다."""
    for w in waves:
        for part in (w, w.get("more", {})):
            for k in part:
                if k not in ("at", "more"):
                    part[k] = max(1, math.floor(part[k] * by + 0.5))


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise SystemExit(f"{path} 을 JSON 으로 읽을 수 없습니다: {e}")


def add_on(more, rules, places, theme):
    """--add 파일 하나를 골격에 얹는다. 목록은 뒤에 붙이고 표는 칸을 더한다."""
    lists = {"nights": rules["nights"], "escape_waves": rules["escape_waves"], "search": places["search"],
             "locations": places.setdefault("locations", []), "units": places.setdefault("units", []),
             "settings": rules.setdefault("settings", [])}
    tables = {"roles": rules["units"], "stats": rules["stats"], "foes": rules["foes"], "loot": rules["loot"],
              "names": theme["units"]}
    for key, value in more.items():
        if key.startswith("_"):
            continue
        if key in lists:
            lists[key] += value
        elif key == "sleepers":           # {"2": [["북쪽 편의점", "walker", 2]]}
            for n, rows in value.items():
                rules["nights"][int(n) - 1]["sleepers"] += rows
        elif key in tables:
            clash = set(value) & set(tables[key])
            if clash:
                raise SystemExit(f"--add 의 {key} 에 이미 있는 이름이 있습니다: {sorted(clash)}")
            tables[key].update(value)
        else:
            raise SystemExit(f"--add 에 모르는 칸이 있습니다: {key} (쓸 수 있는 칸: {', '.join([*lists, 'sleepers', *tables])})")


def fill_tokens(text, rules):
    """추가 트리거 속 @role:walker@ @var:phase@ @day:2@ @night:2@ @escape@ 를 실제 값으로 바꾼다."""
    def one(m):
        kind, _, name = m.group(1).partition(":")
        try:
            if kind == "role":
                return rules["units"][name]
            if kind == "var":
                return VAR[name]
            if kind in ("day", "night"):
                if not 1 <= int(name) <= len(rules["nights"]):
                    raise KeyError(name)
                return str(2 * int(name) - (kind == "day"))
            if kind == "escape":
                return str(2 * len(rules["nights"]) + 1)
        except (KeyError, ValueError):
            pass
        raise SystemExit(f"추가 트리거에 모르는 자리표시가 있습니다: {m.group()}")
    text = re.sub(r"@([a-z_]+(?::[^@\n]*)?)@", one, text).strip()
    for block in re.split(r"(?=^Trigger\()", text, flags=re.M):
        owner = block.split("{")[0]
        if "Wait(" in block and any(w in owner for w in (FOE, "All players", "Force 2")):
            raise SystemExit("추가 트리거에서 P8 에 Wait 를 쓰면 하이퍼 트리거가 멈춥니다. 사람 플레이어에게 거세요.")
    return text


def configure(args):
    rules = read(args.rules) if args.rules else load("rules.json")
    places = read(args.places) if args.places else load("places.json")
    theme = read(args.theme) if args.theme else load("theme.json")
    if args.nights:
        if not 1 <= args.nights <= len(rules["nights"]):
            raise SystemExit(f"밤은 1~{len(rules['nights'])} 번까지입니다. 더 늘리려면 --add 로 밤을 더하세요.")
        rules["nights"] = rules["nights"][:args.nights]
    for path in args.add or []:
        add_on(read(path), rules, places, theme)
    for key in ("day", "night", "escape", "infection"):
        value = getattr(args, key + "_seconds")
        if value:
            rules["seconds"][key] = value
    for key in ("reserve", "scrap", "medicine"):
        value = getattr(args, key)
        if value is not None:
            rules["start"][key] = value
    if args.horde != 1:
        for night in rules["nights"]:
            scale(night["waves"], args.horde)
            scale([night.get("blackout", {})], args.horde)
        scale(rules["escape_waves"], args.horde)
    for pair in args.unit or []:
        role, _, unit = pair.partition("=")
        if role not in rules["units"] or not unit:
            raise SystemExit(f"--unit 역할=유닛 으로 적습니다. 역할: {', '.join(rules['units'])}")
        rules["units"][role] = unit
    validate(rules, places, theme)
    return rules, places, theme


def validate(rules, places, theme):
    sec, foes = rules["seconds"], set(rules["foes"])
    if not 1 <= len(rules["nights"]) <= 20:
        raise SystemExit("밤은 1~20 번까지입니다.")
    for length, waves in [(sec["night"], n["waves"]) for n in rules["nights"]] + [(sec["escape"], rules["escape_waves"])]:
        ats = [w["at"] for w in waves]
        if any(b - a < 3 for a, b in zip(ats, ats[1:])):
            raise SystemExit("떼는 3초 넘게 사이를 두고 차례대로 적어야 합니다.")
        if ats and (ats[-1] >= length or ats[0] < sec["warning"]):
            raise SystemExit(f"떼가 나오는 때({ats})는 예고 {sec['warning']}초 뒤부터 {length}초 전까지여야 합니다.")
        for w in [*waves, *[n.get("blackout", {}) for n in rules["nights"]]]:
            unknown = (set(w) | set(w.get("more", {}))) - foes - {"at", "more"}
            if unknown:
                raise SystemExit(f"떼에 모르는 적이 있습니다: {sorted(unknown)}")
            if max([w.get(k, 0) + 3 * w.get("more", {}).get(k, 0) for k in foes]) > 255:
                raise SystemExit("한 번에 만드는 유닛은 255마리까지입니다.")
    if not 0 <= rules["start"]["reserve"] <= 9:
        raise SystemExit("예비 인원은 0~9명입니다.")
    spots = [s["name"] for s in places["search"]]
    if len(set(spots)) != len(spots):
        raise SystemExit("뒤질 곳의 이름이 겹칩니다.")
    for n in rules["nights"]:
        for spot, kind, _count in n["sleepers"]:
            if spot not in spots or kind not in foes:
                raise SystemExit(f"sleepers 에 모르는 곳이나 적이 있습니다: {spot}, {kind}")
    for s in places["search"]:
        if s["kind"] not in rules["loot"]:
            raise SystemExit(f"{s['name']} 의 kind 가 loot 에 없습니다: {s['kind']}")
    for kind, rows in rules["loot"].items():
        unknown = {k for row in rows for k in row} - {"scrap", "medicine"} - set(rules["units"])
        if len(rows) != 4 or unknown or kind not in rules["units"]:
            raise SystemExit(f"loot 의 {kind} 는 결과 네 가지와 유닛 하나가 있어야 합니다. 모르는 것: {sorted(unknown)}")
    for table, what in ((theme["units"], "names(테마의 유닛 이름)"), (rules["stats"], "stats")):
        missing = set(rules["units"]) - set(table)
        if missing:
            raise SystemExit(f"{what} 에 없는 역할이 있습니다: {sorted(missing)}")
    spot_vars(rules, places)


def parser():
    ap = argparse.ArgumentParser(description="좀비 생존 맵을 만든다")
    ap.add_argument("out")
    ap.add_argument("--theme", help="글을 담은 JSON (data/theme.json 꼴)")
    ap.add_argument("--rules", help="수치를 담은 JSON (data/rules.json 꼴)")
    ap.add_argument("--places", help="자리를 담은 JSON (data/places.json 꼴)")
    ap.add_argument("--add", action="append", metavar="파일", help="골격에 더 얹을 밤·건물·적·로케이션·유닛 (examples/ 참고)")
    ap.add_argument("--extra-triggers", action="append", metavar="파일", help="골격 뒤에 붙일 트리거 글")
    ap.add_argument("--nights", type=int, help="밤의 수 (앞에서부터 몇 번까지 쓸지)")
    for key, what in (("day", "낮"), ("night", "밤"), ("escape", "탈출"), ("infection", "감염 뒤 남은")):
        ap.add_argument(f"--{key}-seconds", type=int, help=f"{what} 시간(실제 초)")
    ap.add_argument("--reserve", type=int, help="예비 인원 (모두 함께 쓴다)")
    ap.add_argument("--scrap", type=int, help="처음 물자")
    ap.add_argument("--medicine", type=int, help="처음 치료제")
    ap.add_argument("--horde", type=float, default=1, help="떼의 크기 배수 (0.7 쉬움, 1.3 어려움)")
    ap.add_argument("--unit", action="append", metavar="역할=유닛", help="역할의 유닛 바꾸기. 여러 번 쓴다")
    ap.add_argument("--seed", type=int, default=7, help="바닥 장식 무늬")
    ap.add_argument("--triggers", help="트리거 글을 따로 남길 파일")
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    rules, places, theme = configure(args)
    extra = []
    for path in args.extra_triggers or []:
        with open(path, encoding="utf-8") as f:
            extra.append(fill_tokens(f.read(), rules))
    b = Builder(args.out, rules, places, theme, SEP.join(extra))
    check_units(rules, b.stats)
    b.terrain()
    b.decorate(args.seed)
    b.check_walk()
    b.settings()
    b.buttons()
    b.roles()
    b.objects()
    b.locations()
    text = b.script()
    if args.triggers:
        with open(args.triggers, "w", encoding="utf-8") as f:
            f.write(text)
    if not b.c.roundtrip():
        raise SystemExit("저장본을 다시 열었더니 달라졌습니다.")
    info = b.c.info()
    print(f"{args.out}: {info['width']}x{info['height']}, 밤 {len(rules['nights'])}번, "
          f"트리거 {info['triggers']}개, 유닛 {info['units']}개")


if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        sys.exit(str(e))
