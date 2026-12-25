#!/usr/bin/env python3
"""좀비 생존 — 낮에 도시를 뒤지고 밤에 대피소를 지키다 탈출하는 맵을 만든다.

    python3 recipe.py out.scx [--theme 파일] [--nights 1~3] [--unit 역할=유닛] ...

지형은 data/city.txt, 자리는 data/places.json, 수치는 data/rules.json,
글은 data/theme.json 에서 읽는다. 원본 맵은 열지 않는다. EUD 는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import copy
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
KINDS = ("walker", "spitter", "runner", "giant")
SEP = "\n\n//" + "-" * 65 + "//\n\n"

COLORS = {"기본": 2, "초록": 3, "연두": 4, "회색": 5, "흰색": 6, "빨강": 7, "노랑": 17}

# 죽음 수를 변수로 쓰는 칸. 모두 이 맵에 나타나지 않는 유닛이다.
# 같은 칸이라도 사람 칸과 P8 칸은 서로 다른 변수다.
VAR = {
    # 사람마다
    "here": "Disruption Web", "search": "Dark Swarm", "on_pad": "Scanner Sweep",
    "bite": "Protoss Scarab", "sick": "Protoss Interceptor", "down": "Spider Mine",
    "loot": "Nuclear Missile", "boarded": "Mutalisk Cocoon", "nag": "Zerg Egg",
    "rest": "Overmind Cocoon",
    # P8
    "phase": "Dark Swarm", "wave": "Scanner Sweep", "people": "Protoss Scarab",
    "reserve": "Protoss Interceptor", "alert": "Spider Mine", "herd": "Nuclear Missile",
    "ship": "Mutalisk Cocoon",
}
LOST_RADIO, LOST_ALL = 98, 99
LOOT_KINDS = ("store", "pharmacy", "warehouse", "police", "house")

# 역할마다 바꿔 끼울 수 있는 조건. (설명, 검사)
BUILDINGS = {"workshop", "barricade", "bunker", "radio", "clinic", *LOOT_KINDS}
FIXED = {
    "workshop": "사람을 뽑는 버튼이 있는 건물은 배럭뿐이다",
    "ally": "배럭이 뽑는 유닛이어야 한다",
    "repairer": "바리케이드와 초소를 짓고 고치는 유닛은 SCV 뿐이다",
    "barricade": "SCV 가 짓고 보급을 주는 건물은 서플라이 디포뿐이다",
    "bunker": "사람이 들어가 쏘는 건물은 벙커뿐이다",
}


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
    if note:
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

    def __init__(self, rules, places, theme):
        self.r, self.p, self.t = rules, places, theme
        self.u = rules["units"]
        self.sec = rules["seconds"]
        self.nights = len(rules["nights"])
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

    def foe_attack(self, where, target):
        return f'Order("{FOE}", "Men", "{where}", "{target}", attack)'

    # -- 전체 --------------------------------------------------------
    def build(self):
        self.setup()
        self.search()
        self.infection()
        self.fallen()
        self.announce()
        self.ending()
        self.clock()
        self.waves()
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    def setup(self):
        st = self.r["start"]
        pads = [f"뒤짐 {i}" for i in range(len(self.p["search"]))]
        look = [f'Create Unit("{ME}", "Map Revealer", 1, "{p}")' for p in pads]
        self.add(HUMANS, [], [
            f'Set Alliance Status("{ALLY}", Ally)', f'Set Alliance Status("{FOE}", Enemy)',
            *[f'Set Alliance Status("{h}", Ally)' for h in HUMANS],
            put(ME, "here", "Set To", 1), put(FOE, "people", "Add", 1),
            f'Set Resources("{ME}", Set To, {st["scrap"]}, ore)',
            f'Set Resources("{ME}", Set To, {st["medicine"]}, gas)',
            f'Set Mission Objectives("{rich(self.t["objectives"], 총밤=self.nights, 뒤짐초=self.sec["search"], 쉼초=self.sec["rest"])}")',
            f'Leader Board Kills("{plain(self.t["leaderboard"])}", "Any unit")',
            "Leaderboard Computer Players(disabled)",
            self.say("start"), *look], keep=False, note="처음 한 번")
        # 뒤질 곳의 지형을 잠깐 밝혀 미니맵에 남긴다.
        self.add(HUMANS, ["Elapsed Time(At least, 4)"],
                 [f'Remove Unit("{ME}", "Map Revealer")'], keep=False, note="잠깐 밝힌 곳 끄기")
        self.add(ALLY, [], [*[f'Set Alliance Status("{h}", Ally)' for h in HUMANS],
                            f'Set Alliance Status("{FOE}", Enemy)'], keep=False)
        self.add(FOE, [], [*[f'Set Alliance Status("{h}", Enemy)' for h in HUMANS + [ALLY]],
                           put(FOE, "reserve", "Set To", st["reserve"])], keep=False)
        for h in HUMANS:
            self.add(FOE, ["Elapsed Time(At least, 4)", is_(h, "here", "Exactly", 0)],
                     [f'Remove Unit("{h}", "Any unit")'], keep=False, note="빈 자리 치우기")

    # -- 뒤지기 ------------------------------------------------------
    def search(self):
        need = cycles(self.sec["search"])
        spots = self.p["search"]
        self.add(HUMANS, [], [put(ME, "on_pad", "Set To", 0)])
        for i, _spot in enumerate(spots):
            self.add(HUMANS, [self.on(f"뒤짐 {i}"), sw(f"비었음 {i}", False)],
                     [put(ME, "on_pad", "Set To", 1), put(ME, "search", "Add", 1)])
        self.add(HUMANS, [is_(ME, "on_pad", "Exactly", 0), is_(ME, "search", "At least", 1)],
                 [put(ME, "search", "Set To", 0)])
        self.add(HUMANS, [is_(ME, "search", "Exactly", 2)],
                 [self.say("searching", 뒤짐초=self.sec["search"])])
        for i, spot in enumerate(spots):
            kind = LOOT_KINDS.index(spot["kind"]) + 1
            self.add(HUMANS, [is_(ME, "search", "At least", need), self.on(f"뒤짐 {i}"),
                              sw(f"비었음 {i}", False)],
                     [f'Set Switch("비었음 {i}", set)', put(ME, "search", "Set To", 0),
                      put(ME, "loot", "Set To", kind),
                      f'Move Location("{ME}", "{self.u["survivor"]}", "뒤짐 {i}", "뒤진 자리")',
                      f'Remove Unit At Location("{ALLY}", "{BEACON}", All, "뒤짐 {i}")',
                      *[f'Set Switch("운 {n}", randomize)' for n in (1, 2, 3)],
                      self.play("found")], note=f"{spot['kind']} 뒤짐")
        # 결과: 운 1 이 켜지면 첫째(4/8), 아니고 운 2 면 둘째(2/8), 나머지는 1/8 씩.
        luck = [[sw("운 1", True)], [sw("운 1", False), sw("운 2", True)],
                [sw("운 1", False), sw("운 2", False), sw("운 3", True)],
                [sw("운 1", False), sw("운 2", False), sw("운 3", False)]]
        for k, kind in enumerate(LOOT_KINDS, 1):
            for cond, gift in zip(luck, self.r["loot"][kind]):
                self.add(HUMANS, [is_(ME, "loot", "Exactly", k), *cond],
                         [put(ME, "loot", "Set To", 0), *self.gift(gift)], note=f"{kind} 결과")

    def gift(self, gift):
        acts = []
        if gift.get("scrap"):
            acts += [f'Set Resources("{ME}", Add, {gift["scrap"]}, ore)',
                     self.say("found_scrap", 수=gift["scrap"])]
        if gift.get("medicine"):
            acts += [f'Set Resources("{h}", Add, {gift["medicine"]}, gas)' for h in HUMANS]
            acts.append(self.say("found_medicine", 수=gift["medicine"]))
        for role in ("ally", "officer"):
            if gift.get(role):
                acts += [f'Create Unit("{ME}", "{self.u[role]}", {gift[role]}, "뒤진 자리")',
                         self.say("found_" + role, 수=gift[role])]
        if gift.get("ambush"):
            acts += [f'Create Unit("{FOE}", "{self.u["walker"]}", {gift["ambush"]}, "뒤진 자리")',
                     self.say("ambush")]
        return acts

    # -- 감염 --------------------------------------------------------
    def infection(self):
        biters = [self.u["walker"], self.u["giant"]]
        total, limit = cycles(self.sec["infection"]), cycles(self.sec["bite"])
        hurry = 15
        for i, h in enumerate(HUMANS, 1):
            body = f"몸 {i}"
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
                      'Minimap Ping("치료 자리")'], note="감염")
            # 시간이 다 되면 그 자리에서 감염자로 바뀐다.
            self.add(h, [is_(h, "sick", "Exactly", 1), alive],
                     [put(h, "sick", "Set To", 0),
                      f'Kill Unit("{h}", "{self.u["survivor"]}")',
                      f'Create Unit("{FOE}", "{self.u["walker"]}", 2, "{body}")',
                      self.say("turned")], note="감염자가 됨")
        self.add(HUMANS, [is_(ME, "sick", "At least", 2)], [put(ME, "sick", "Subtract", 1)])
        self.add(HUMANS, [is_(ME, "sick", "Exactly", cycles(hurry))],
                 [self.say("infection_hurry", 남은초=hurry), self.play("bitten")])
        self.add(HUMANS, [is_(ME, "sick", "At least", 2), self.on("치료 자리"),
                          f'Accumulate("{ME}", At least, 1, gas)'],
                 [put(ME, "sick", "Set To", 0),
                  *[f'Set Resources("{h}", Subtract, 1, gas)' for h in HUMANS],
                  f'Modify Unit Hit Points("{ME}", "{self.u["survivor"]}", 100, 0, "Anywhere")',
                  self.say("cured"), self.play("cured")], note="치료")
        # 응급 천막에 잠깐 서 있으면 상처가 낫는다. 떠났다 와야 다시 쓸 수 있다.
        long = cycles(self.sec["rest"])
        self.add(HUMANS, [self.on("치료 자리"), is_(ME, "sick", "Exactly", 0),
                          is_(ME, "rest", "At most", long)], [put(ME, "rest", "Add", 1)])
        self.add(HUMANS, [f'Bring("{ME}", "{self.u["survivor"]}", "치료 자리", Exactly, 0)'],
                 [put(ME, "rest", "Set To", 0)])
        self.add(HUMANS, [is_(ME, "rest", "Exactly", long)],
                 [put(ME, "rest", "Add", 1), self.say("rested"),
                  f'Modify Unit Hit Points("{ME}", "{self.u["survivor"]}", 100, 0, "Anywhere")'], note="상처 회복")
        self.add(HUMANS, [is_(ME, "nag", "At least", 1)], [put(ME, "nag", "Subtract", 1)])
        self.add(HUMANS, [is_(ME, "sick", "At least", 2), self.on("치료 자리"),
                          f'Accumulate("{ME}", Exactly, 0, gas)', is_(ME, "nag", "Exactly", 0)],
                 [put(ME, "nag", "Set To", cycles(6)), self.say("no_medicine")])

    # -- 쓰러짐 ------------------------------------------------------
    def fallen(self):
        last = 2 * self.nights
        playing = [self.phase(1, "At least"), self.phase(last, "At most")]
        gone = self.hero("Exactly", 0)
        s = self.u["survivor"]
        back = [f'Create Unit("{ME}", "{s}", 1, "쉼터")', put(ME, "down", "Set To", 0),
                'Center View("쉼터")']
        self.add(HUMANS, [gone], [put(ME, "sick", "Set To", 0), put(ME, "bite", "Set To", 0),
                                  put(ME, "search", "Set To", 0)])
        self.add(HUMANS, [gone, *playing], [put(ME, "down", "Add", 1)])
        self.add(HUMANS, [is_(ME, "down", "Exactly", 1)],
                 [put(ME, "down", "Add", 1), self.say("down", 부활초=self.sec["revive"])])
        for left in range(self.r["start"]["reserve"]):
            self.add(HUMANS, [gone, *playing, is_(ME, "down", "At least", cycles(self.sec["revive"])),
                              is_(FOE, "reserve", "Exactly", left + 1)],
                     [put(FOE, "reserve", "Subtract", 1), *back, self.say("revive", 수=left)],
                     note="예비 인원")
        for n in range(2, self.nights + 1):
            self.add(HUMANS, [self.phase(2 * n - 1), gone], [*back, self.say("dawn_revive")],
                     keep=False, note="새벽에 돌아옴")

    # -- 안내 --------------------------------------------------------
    def announce(self):
        for n in range(1, self.nights + 1):
            day = [self.say("day", 밤=n), self.play("dawn"),
                   *[f'Minimap Ping("뒤짐 {i}")' for i in range(len(self.p["search"]))]]
            if n > 1:
                day[1:1] = [self.say("day_rest"),
                            f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")']
            self.add(HUMANS, [self.phase(2 * n - 1)], day, keep=False, note=f"낮 {n}")
            self.add(HUMANS, [self.phase(2 * n)], [self.say("night", 밤=n), self.play("night"),
                                                   'Minimap Ping("지킬 곳")'], keep=False, note=f"밤 {n}")
        for i, d in enumerate(self.p["entries"]):
            a, b = dist_switches(i)
            self.add(HUMANS, [is_(FOE, "alert", "Exactly", 1), sw("길 1", a), sw("길 2", b)],
                     [self.say("wave", 방향=self.t["directions"][d]), self.play("wave"),
                      f'Minimap Ping("길목 {d}")'], note=f"{d}쪽 예고")

    # -- 끝 ----------------------------------------------------------
    def ending(self):
        out, over = 2 * self.nights + 1, 2 * self.nights + 2
        for i, spot in enumerate(self.p["pickups"]):
            a, b = dist_switches(i)
            self.add(HUMANS, [self.phase(out), is_(FOE, "ship", "Exactly", 1),
                              sw("구조 1", a), sw("구조 2", b)],
                     [self.say("escape", 장소=self.t["pickups"][spot["name"]]), self.play("rescue"),
                      'Minimap Ping("탈출 지점")'], keep=False, note=f"구조 {i} 알림")
        self.add(HUMANS, [self.phase(out), is_(FOE, "ship", "Exactly", 1), self.on("탈출 지점")],
                 [put(ME, "boarded", "Set To", 1), f'Remove Unit("{ME}", "{self.u["survivor"]}")',
                  self.say("boarded")], keep=False, note="탑승")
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
                  'Set Switch("구조 1", randomize)', 'Set Switch("구조 2", randomize)'],
                 keep=False, note="탈출 시작")
        for i in range(len(self.p["pickups"])):
            a, b = dist_switches(i)
            self.add(FOE, [self.phase(out), is_(FOE, "ship", "Exactly", 0),
                           sw("구조 1", a), sw("구조 2", b)],
                     [f'Move Location("{FOE}", "{GHOST}", "구조 {i}", "탈출 지점")',
                      f'Create Unit("{ALLY}", "{BEACON}", 1, "탈출 지점")',
                      f'Create Unit("{ALLY}", "{self.u["rescue"]}", 1, "탈출 지점")',
                      put(FOE, "ship", "Set To", 1)], keep=False)
        for n in range(self.nights, 0, -1):
            self.add(FOE, [self.phase(2 * n - 1), timer_at_most(0)],
                     [put(FOE, "phase", "Set To", 2 * n), put(FOE, "wave", "Set To", 0),
                      put(FOE, "herd", "Set To", 0),
                      f'Set Countdown Timer(Set To, {units_of_timer(self.sec["night"])})',
                      self.foe_attack("Anywhere", "지킬 곳")], keep=False, note=f"밤 {n} 시작")
            when = ([self.phase(0), f"Elapsed Time(At least, {units_of_timer(self.sec['prologue'])})"]
                    if n == 1 else [self.phase(2 * n - 2), timer_at_most(0)])
            pads = range(len(self.p["search"]))
            self.add(FOE, when, [
                put(FOE, "phase", "Set To", 2 * n - 1),
                f'Set Countdown Timer(Set To, {units_of_timer(self.sec["day"])})',
                *[f'Set Switch("비었음 {i}", clear)' for i in pads],
                f'Remove Unit("{ALLY}", "{BEACON}")',
                f'Create Unit("{ALLY}", "{BEACON}", 1, "치료 자리")',
                *[f'Create Unit("{ALLY}", "{BEACON}", 1, "뒤짐 {i}")' for i in pads],
            ], keep=False, note=f"낮 {n} 시작")
            index = {sp["name"]: i for i, sp in enumerate(self.p["search"])}
            self.add(FOE, [self.phase(2 * n - 1)],
                     [f'Create Unit("{FOE}", "{self.u[kind]}", {count}, "잠든 곳 {index[spot]}")'
                      for spot, kind, count in self.r["nights"][n - 1]["sleepers"]],
                     keep=False, note=f"낮 {n} 건물 앞 감염자")
        # 무리가 길에서 멈추지 않게 이따금 다시 부른다.
        for how, target, conds in (
                ("밤", "지킬 곳", [self.phase(2 * n) for n in range(1, self.nights + 1)]),
                ("탈출", "탈출 지점", [self.phase(out)])):
            for c in conds:
                self.add(FOE, [c], [put(FOE, "herd", "Add", 1)])
                self.add(FOE, [c, is_(FOE, "herd", "At least", cycles(20))],
                         [put(FOE, "herd", "Set To", 0), self.foe_attack("Anywhere", target)],
                         note=f"{how} 무리 다시 부르기")

    # -- 떼 ----------------------------------------------------------
    def waves(self):
        lots = [(2 * n, self.sec["night"], night["waves"], "지킬 곳")
                for n, night in enumerate(self.r["nights"], 1)]
        lots.append((2 * self.nights + 1, self.sec["escape"], self.r["escape_waves"], "탈출 지점"))
        for i, d in enumerate(self.p["entries"]):
            a, b = dist_switches(i)
            self.add(FOE, [is_(FOE, "alert", "Exactly", 2), sw("길 1", a), sw("길 2", b)],
                     [f'Move Location("{FOE}", "{GHOST}", "길목 {d}", "나오는 곳")',
                      put(FOE, "alert", "Set To", 1)])
        for phase, length, waves, target in lots:
            for j, w in enumerate(waves):
                # 예고: 나올 길을 뽑고 alert 를 2 로 둔다. 다음 바퀴에 길목으로
                # 로케이션을 옮기며 1 로 내리고, 그다음 바퀴에 사람들이 1 을 보고 알린다.
                self.add(FOE, [self.phase(phase), is_(FOE, "wave", "Exactly", 2 * j),
                               timer_at_most(length - w["at"] + self.sec["warning"])],
                         [put(FOE, "wave", "Add", 1), put(FOE, "alert", "Set To", 2),
                          'Set Switch("길 1", randomize)', 'Set Switch("길 2", randomize)'],
                         keep=False, note=f"떼 {phase}-{j + 1} 예고")
                due = [self.phase(phase), is_(FOE, "wave", "Exactly", 2 * j + 1),
                       timer_at_most(length - w["at"])]
                for extra in range(len(HUMANS) - 1, 0, -1):
                    self.add(FOE, [*due, is_(FOE, "people", "At least", extra + 1)],
                             self.spawn(w.get("more", {})), keep=False, note=f"{extra + 1}명째 몫")
                self.add(FOE, due, [*self.spawn(w), put(FOE, "wave", "Add", 1),
                                    self.foe_attack("나오는 곳", target)],
                         keep=False, note=f"떼 {phase}-{j + 1}")

    def spawn(self, counts):
        return [f'Create Unit("{FOE}", "{self.u[k]}", {counts[k]}, "나오는 곳")'
                for k in KINDS if counts.get(k)]


# ------------------------------------------------------------------ 맵 조립

def half(unit_w, unit_h):
    """가로·세로가 홀수 타일인 건물은 칸 가운데(+16)에 놓아야 격자에 맞는다."""
    return (16 if unit_w % 2 else 0), (16 if unit_h % 2 else 0)


class Builder:
    def __init__(self, out, rules, places, theme):
        self.rules, self.places, self.theme = rules, places, theme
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
        c.set_map_name(plain(t["title"]), plain(t["description"]))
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

    def roles(self):
        """역할마다 이름과 능력치를 적는다."""
        c, r = self.c, self.rules
        for role, unit in self.u.items():
            st = r["stats"][role]
            args = ["--default", "off", "--name", plain(self.theme["units"][role]),
                    "--hp", str(st["hp"]), "--shields", "0", "--armor", str(st["armor"]),
                    "--minerals", str(st.get("cost", 0)), "--gas", "0",
                    "--build-time", str(round(st.get("build", 1) / FRAME)),
                    "--uses-default", "none",
                    "--buildable", "1,2,3,4" if role in ("ally", "barricade", "bunker") else "none"]
            c.edit("unitdef", "set", c.path, unit, *args)
        # 수리공과 무장 창고의 나머지 버튼을 끈다.
        for unit in ("Terran Command Center", "Terran Refinery", "Terran Barracks", "Terran Engineering Bay",
                     "Terran Academy", "Terran Missile Turret", "Terran Marine", "Terran Firebat", "Terran Ghost",
                     "Terran Medic"):
            if unit not in self.u.values():
                c.edit("unitdef", "set", c.path, unit, "--uses-default", "none", "--buildable", "none")
        c.run("unitdef", "sync-weapons", c.path, c.install, "--in-place")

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
        # 빈 건물은 부술 수 없게 한다.
        for unit in self.c.units():
            if unit["owner"] == 12:
                self.c.edit("unit", "set", self.c.path, str(unit["index"]), "--invincible", "on")

    def locations(self):
        p = self.places
        self.area("지킬 곳", p["radio"], 4, 3)
        self.area("쉼터", p["rally"], 5, 3)
        self.area("치료 자리", p["clinic"]["pad"], 3, 2)
        for i, s in enumerate(p["search"]):
            self.area(f"뒤짐 {i}", s["pad"], 3, 2)
        for i, s in enumerate(p["search"]):
            self.area(f"잠든 곳 {i}", s["nap"], 3, 3)
        for d, at in p["entries"].items():
            self.area(f"길목 {d}", at, 4, 4)
        for i, s in enumerate(p["pickups"]):
            self.area(f"구조 {i}", s["at"], 5, 4)
        self.area("나오는 곳", p["entries"]["북"], 4, 4)
        self.area("탈출 지점", p["pickups"][0]["at"], 5, 4)
        self.area("뒤진 자리", p["search"][0]["pad"], 3, 2)
        for i in range(len(HUMANS)):
            self.area(f"몸 {i + 1}", p["survivors"][i], 2, 2)

    def check_walk(self):
        """대피소에서 뒤질 곳·길목·탈출 지점까지 모두 걸어갈 수 있는지 본다."""
        p = self.places
        grid = scmap.walk_grid(self.c, p["tileset"], 0, 0, SIZE, SIZE)
        goals = [("길목 " + d, at) for d, at in p["entries"].items()]
        goals += [(s["name"], s["pad"]) for s in p["search"] + [{"name": "치료 자리", **p["clinic"]}]]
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
        text = Script(self.rules, self.places, self.theme).build()
        found = []
        for name in re.findall(r'(?:Set )?Switch\("([^"]+)"', text):
            if name not in found:
                found.append(name)
        for i, name in enumerate(found, 1):
            self.c.edit("switch", "name", self.c.path, str(i), name)
        self.c.apply_triggers(text)
        n = len(self.rules["nights"])
        lines = [rich(x, 총밤=n) for x in self.theme["briefing"]]
        goal = rich(self.theme["objectives"], 총밤=n, 뒤짐초=self.rules["seconds"]["search"],
                    쉼초=self.rules["seconds"]["rest"])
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

def check_units(units, stats):
    """바꾼 유닛으로도 놀이가 도는지 본다."""
    base = load("rules.json")["units"]
    for role, unit in units.items():
        if unit not in stats:
            raise SystemExit(f"모르는 유닛입니다: {unit} ({role})")
        if unit == base[role]:
            continue
        st = stats[unit]
        if role in FIXED:
            raise SystemExit(f"{role} 은(는) 바꿀 수 없습니다: {FIXED[role]}.")
        is_building = bool(st["staredit_group"] & 0x10)
        if role in BUILDINGS:
            want = stats[base[role]]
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
            if role in KINDS and st["permanent_cloak"]:
                raise SystemExit(f"{role} 은(는) 눈에 보이는 유닛이어야 합니다: {unit}")
            if role in ("walker", "giant") and st["ground_range"] > 40:
                raise SystemExit(f"{role} 은(는) 붙어서 때리는 유닛이어야 감염이 됩니다: {unit}")
            if role in ("survivor", "officer") and unit in ("Infested Terran", "Terran Siege Tank (Siege Mode)"):
                raise SystemExit(f"{role} 에 쓸 수 없는 유닛입니다: {unit}")
    same = [u for u in units.values() if list(units.values()).count(u) > 1]
    if same:
        raise SystemExit(f"두 역할이 같은 유닛을 쓸 수 없습니다: {sorted(set(same))}")
    clash = set(units.values()) & (set(VAR.values()) | {GHOST, BEACON, "Map Revealer"})
    if clash:
        raise SystemExit(f"맵이 다른 데 쓰는 유닛입니다: {sorted(clash)}")


def scale(waves, by):
    """떼의 수를 배로 늘리거나 줄인다. 있던 종류는 적어도 하나 남긴다."""
    for w in waves:
        for part in (w, w.get("more", {})):
            for k in KINDS:
                if part.get(k):
                    part[k] = max(1, math.floor(part[k] * by + 0.5))


def configure(args):
    rules, places = load("rules.json"), load("places.json")
    if args.rules:
        with open(args.rules, encoding="utf-8") as f:
            rules = json.load(f)
    if args.theme:
        with open(args.theme, encoding="utf-8") as f:
            theme = json.load(f)
    else:
        theme = load("theme.json")
    rules = copy.deepcopy(rules)
    if args.nights:
        if not 1 <= args.nights <= len(rules["nights"]):
            raise SystemExit(f"밤은 1~{len(rules['nights'])} 번까지입니다.")
        rules["nights"] = rules["nights"][:args.nights]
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
        scale(rules["escape_waves"], args.horde)
    for pair in args.unit or []:
        role, _, unit = pair.partition("=")
        if role not in rules["units"] or not unit:
            raise SystemExit(f"--unit 역할=유닛 으로 적습니다. 역할: {', '.join(rules['units'])}")
        rules["units"][role] = unit
    validate(rules, places, theme)
    return rules, places, theme


def validate(rules, places, theme):
    sec = rules["seconds"]
    for length, waves in [(sec["night"], n["waves"]) for n in rules["nights"]] + [(sec["escape"], rules["escape_waves"])]:
        ats = [w["at"] for w in waves]
        if ats != sorted(ats) or any(b - a < 3 for a, b in zip(ats, ats[1:])):
            raise SystemExit("떼는 3초 넘게 사이를 두고 차례대로 적어야 합니다.")
        if ats and (ats[-1] >= length or ats[0] < sec["warning"]):
            raise SystemExit(f"떼가 나오는 때({ats})는 예고 {sec['warning']}초 뒤부터 {length}초 전까지여야 합니다.")
        for w in waves:
            if max(w.get(k, 0) + 3 * w.get("more", {}).get(k, 0) for k in KINDS) > 255:
                raise SystemExit("한 번에 만드는 유닛은 255마리까지입니다.")
    if not 0 <= rules["start"]["reserve"] <= 9:
        raise SystemExit("예비 인원은 0~9명입니다.")
    kinds = {s["kind"] for s in places["search"]}
    if kinds - set(LOOT_KINDS) or any(len(rules["loot"][k]) != 4 for k in LOOT_KINDS):
        raise SystemExit("loot 는 곳마다 결과가 네 가지여야 합니다.")
    missing = set(rules["units"]) - set(theme["units"])
    if missing:
        raise SystemExit(f"테마에 유닛 이름이 없습니다: {sorted(missing)}")


def parser():
    ap = argparse.ArgumentParser(description="좀비 생존 맵을 만든다")
    ap.add_argument("out")
    ap.add_argument("--theme", help="글을 담은 JSON (data/theme.json 꼴)")
    ap.add_argument("--rules", help="수치를 담은 JSON (data/rules.json 꼴)")
    ap.add_argument("--nights", type=int, help="밤의 수 (앞에서부터 1~3)")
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
    b = Builder(args.out, rules, places, theme)
    check_units(rules["units"], b.stats)
    b.terrain()
    b.decorate(args.seed)
    b.check_walk()
    b.settings()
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
