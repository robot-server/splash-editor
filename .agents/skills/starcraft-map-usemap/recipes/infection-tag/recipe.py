#!/usr/bin/env python3
"""감염 술래잡기 맵을 만든다. 닿으면 감염되고, 감염되면 술래가 된다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx [--theme 파일] [--rules 파일] [--unit 역할=유닛] ...

바닥은 data/base.txt, 자리는 data/places.json, 수치는 data/rules.json,
글은 data/theme.json 에서 읽는다. 참고한 맵은 열지 않는다. EUD 는 쓰지 않는다.
설계 까닭과 더 얹는 법은 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402
from scmap import Cli, CliError  # noqa: E402

SIZE, TILESET = 64, 6              # 64x64, Ice World
TIMER_UNIT = scmap.GAME_TIME_UNIT  # Countdown·Elapsed 한 단위의 실제 초
CYCLES = 12                        # 하이퍼 트리거에서 1초에 도는 횟수 (약 2프레임에 한 번)
HUMANS = [f"Player {n}" for n in range(1, 7)]
PROPS, FOE = "Player 7", "Player 8"    # 건물·비콘 주인, 컴퓨터 감염자
ME = "Current Player"
RADIO_PAD, CRATE_PAD, HOLE_PAD = "Terran Beacon", "Protoss Beacon", "Zerg Beacon"
GROUND = {",": 8, "r": 15, "m": 4, "~": 9, "^": 3}   # 바닥 글자 -> ISOM 지형 번호
COLORS = {"기본": 2, "초록": 3, "연두": 4, "회색": 5, "흰색": 6, "빨강": 7, "노랑": 17}
SEP = "\n\n//" + "-" * 65 + "//\n\n"

# 죽음 수를 변수로 쓰는 칸. 모두 이 맵에 나오지 않는 유닛이다.
VAR = {
    # 사람마다
    "here": "Disruption Web",       # 들어와 있으면 1
    "role": "Dark Swarm",           # 1 대원, 2 감염자
    "catches": "Protoss Scarab",    # 잡은 수
    "host": "Protoss Interceptor",  # 첫 감염자면 1
    "work": "Scanner Sweep",        # 비콘 위에 서 있은 바퀴 수
    "on_pad": "Nuclear Missile",
    "safe": "Mutalisk Cocoon",      # 조명탄이 터진 뒤 잠깐 닿지 않는 시간
    "hungry": "Zerg Egg",           # 감염자가 된 뒤 지난 바퀴 수
    "fast": "Lurker Egg",           # 질주 감염자가 됐으면 1
    "tell": "Overmind Cocoon",      # 다른 사람이 남긴 알림 (TELL)
    "noise": "Spider Mine",         # 켜지는 무전기 번호
    "seen": "Terran Valkyrie",      # 마지막으로 알린 남은 대원 수
    "nag": "Protoss Corsair",       # 같은 안내를 되풀이하지 않는 시간
    # P8
    "phase": "Dark Swarm", "people": "Disruption Web", "hosts": "Protoss Interceptor",
    "crew": "Terran Valkyrie", "beat": "Scanner Sweep", "roam": "Nuclear Missile",
    "howl": "Zerg Egg", "rush": "Lurker Egg", "smell": "Overmind Cocoon", "cut": "Protoss Scarab",
    "alarm": "Terran Battlecruiser",   # 컴퓨터 감염자가 들은 무전기 번호
}
# 비콘이 다시 열릴 때까지 남은 시간은 P8 의 이 칸들에 하나씩 둔다.
COOLDOWN = ["Protoss Corsair", "Mutalisk Cocoon", "Spider Mine", "Zerg Scourge", "Zerg Queen",
            "Zerg Devourer", "Protoss Scout", "Protoss Shuttle", "Protoss Observer", "Terran Wraith",
            "Terran Dropship", "Zerg Guardian"]
TELL = {"got": 1, "flare_hit": 2}
PREP, PLAY, CREW_WON, INFECTED_WON = 0, 1, 2, 3
# 컴퓨터 감염자가 돌아다니는 차례: 옆 구역(1), 가운데(None), 반대쪽 옆 구역(3). 3초마다 다시 시킨다.
ROAM, ROAM_STEP = [1, 1, 1, None, None, 3, 3, 3], 3

# 바꿔 끼울 수 있는 유닛. 값은 보통 알려진 이동 속도(픽셀/프레임)다.
# 이동 속도는 맵이 못 바꾸므로 대원과 감염자의 속도 차이가 곧 난이도다.
SPEED = {
    "runner": {"Terran Civilian": 4.0, "Terran Medic": 4.0},
    "zombie": {"Protoss Zealot": 4.0},
    "fast_zombie": {"Zerg Zergling": 5.49, "Zerg Ultralisk": 5.12},
}
WHY = {
    "runner": "총을 못 쏘고 버튼이 이동뿐이며 속도가 감염자와 같아야 한다",
    "zombie": "대원과 속도가 같고 붙어서 때려야 한다. 사거리가 있으면 닿기 전에 멈춰 서서 술래가 안 된다",
    "fast_zombie": "대원보다 조금 빠르고 붙어서 때리는 유닛이어야 한다",
}
# 닿음을 재는 네모의 한 변(타일). 붙어서 때리는 거리보다 조금 넓어야 서 있는 대원도 반드시 닿는다.
BODY, BODY_BIG = 2.5, {"Zerg Ultralisk": 3.25}
BUILDINGS = {"radio", "crate", "hole", "lab", "dorm", "garage", "office"}


def load(name):
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def load_ground():
    with open(os.path.join(HERE, "data", "base.txt"), encoding="utf-8") as f:
        rows = [r.rstrip("\n") for r in f if r.strip() and not r.startswith(";")]
    half = SIZE // 2
    if len(rows) != half or any(len(r) != half for r in rows):
        raise SystemExit(f"base.txt 는 {half}글자 x {half}줄이어야 합니다.")
    bad = {c for r in rows for c in r} - set(GROUND) - {"."}
    if bad:
        raise SystemExit(f"base.txt 에 모르는 글자가 있습니다: {sorted(bad)}")
    return rows


# ------------------------------------------------------------------ 글

def fill(text, values):
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    return text


def plain(text, **values):
    """색을 뗀 글. 유닛·세력 이름처럼 색을 쓰지 않는 자리용이다."""
    return re.sub(r"\{(%s)\}" % "|".join(COLORS), "", fill(text, values))


def rich(text, **values):
    """트리거 글 문법으로 바꾼다. 색은 \\xNN, 줄바꿈(|)은 \\n 이다."""
    text = fill(text, values).replace("\\", "\\\\").replace('"', '\\"').replace("|", "\\n")
    text = re.sub(r"\{(%s)\}" % "|".join(COLORS), lambda m: "\\x%02X" % COLORS[m.group(1)], text)
    left = re.search(r"\{[^}]*\}", text)
    if left:
        raise SystemExit(f"글에 채우지 못한 자리가 있습니다: {left.group()} ({text})")
    return "\\x02" + text


# ------------------------------------------------------------------ 트리거 조립

def trig(who, conds, acts, keep=True):
    who = [who] if isinstance(who, str) else who
    acts = list(acts) + (["Preserve Trigger()"] if keep else [])
    if len(conds) > 16 or len(acts) > 64:
        raise SystemExit(f"트리거가 너무 깁니다 (조건 {len(conds)}, 동작 {len(acts)})")
    return ("Trigger(%s){\nConditions:\n" % ",".join(f'"{w}"' for w in who)
            + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def tokens(text, rules):
    """더 얹는 트리거 속 이름표를 바꾼다: {unit:runner} 유닛, {var:phase} 변수 칸, {cycles:5} 5초의 바퀴 수."""
    def one(m):
        kind, key = m.groups()
        table = rules["units"] if kind == "unit" else VAR
        if kind == "cycles":
            return str(cycles(float(key)))
        if key not in table:
            raise SystemExit(f"더 얹는 트리거에 모르는 이름표가 있습니다: {m.group()}")
        return table[key]
    return re.sub(r"\{(unit|var|cycles):([^}]*)\}", one, text)


def is_(who, var, how, n):
    return f'Deaths("{who}", "{VAR.get(var, var)}", {how}, {n})'


def put(who, var, how, n):
    return f'Set Deaths("{who}", "{VAR.get(var, var)}", {how}, {n})'


def sw(name, on):
    return f'Switch("{name}", {"set" if on else "not set"})'


def cycles(seconds):
    return max(1, round(seconds * CYCLES))


def timer(seconds):
    return max(0, round(seconds / TIMER_UNIT))


def crowd(n):
    return is_(FOE, "people", "Exactly", n)


class Script:
    """규칙·자리·글을 트리거로 바꾼다. 순서에 뜻이 있다 (NOTES.md 의 '핵심 트리거')."""

    def __init__(self, rules, places, theme):
        self.r, self.p, self.t, self.u = rules, places, theme, rules["units"]
        self.values = {
            "준비초": rules["head_start"], "무전초": rules["radio"]["hold"], "단축초": rules["radio"]["cut"],
            "상자초": rules["crate"]["hold"], "최대": rules["flares"]["max"], "구멍초": rules["tunnel_refill"],
            "질주초": rules["howl"]["lasts"],
        }
        self.out = []
        slots = iter(COOLDOWN)
        self.crate_cd = [next(slots) for _ in places["crates"]]
        self.hole_cd = [next(slots) for _ in places["tunnels"]]

    # -- 도우미 ------------------------------------------------------
    def say(self, key, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(self.t["messages"][key], **self.values, **more)

    def play(self, key):
        path, ms = self.r["sounds"][key]
        return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def phase(self, n):
        return is_(FOE, "phase", "Exactly", n)

    def on(self, role, where, who=ME):
        return f'Bring("{who}", "{self.u[role]}", "{where}", At least, 1)'

    def has(self, who, role, how="At least", n=1):
        return f'Command("{who}", "{self.u[role]}", {how}, {n})'

    def infect(self, who, where):
        """대원을 감염자로 바꾼다."""
        return [put(who, "role", "Set To", 2), put(who, "work", "Set To", 0),
                f'Remove Unit("{who}", "{self.u["runner"]}")',
                f'Create Unit("{who}", "{self.u["zombie"]}", 1, "{where}")',
                f'Set Resources("{who}", Set To, 0, ore)']

    def build(self):
        self.setup()
        self.bodies()
        self.sides()
        self.contact()
        self.infected_people()
        self.radios()
        self.crates()
        self.tunnels()
        self.notices()
        self.ending()
        self.clock()
        self.cooldowns()
        self.hunt()
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    # -- 처음 --------------------------------------------------------
    def setup(self):
        n = len(self.p["radios"])
        self.add(HUMANS, [], [
            put(ME, "here", "Set To", 1), put(FOE, "people", "Add", 1), put(ME, "role", "Set To", 1),
            put(ME, "seen", "Set To", 99),
            *[f'Set Alliance Status("{h}", Ally)' for h in [*HUMANS, PROPS]],
            f'Set Alliance Status("{FOE}", Enemy)',
            *[f'Run AI Script("+Vi{i}")' for i in range(len(HUMANS))],
            f'Set Resources("{ME}", Set To, {self.r["flares"]["start"]}, ore)',
            f'Set Resources("{ME}", Set To, {n}, gas)',
            f'Set Countdown Timer(Set To, {timer(self.r["head_start"])})',
            f'Set Mission Objectives("{rich(self.t["objectives"], **self.values)}")',
            f'Leader Board Control("{plain(self.t["leaderboard"])}", "{self.u["runner"]}")',
            "Leaderboard Computer Players(disabled)", self.say("start")], keep=False)
        self.add(PROPS, [], [f'Set Alliance Status("{h}", Ally)' for h in [*HUMANS, FOE]], keep=False)
        self.add(FOE, [], [*[f'Set Alliance Status("{h}", Enemy)' for h in HUMANS],
                           f'Set Alliance Status("{PROPS}", Ally)'], keep=False)
        for h in HUMANS:
            self.add(FOE, ["Elapsed Time(At least, 4)", is_(h, "here", "Exactly", 0)],
                     [f'Remove Unit("{h}", "Any unit")'], keep=False)
        # 나간 사람의 유닛은 P12 로 넘어간다. 남은 대원으로 세지 않게 치운다.
        for role in ("runner", "zombie", "fast_zombie"):
            self.add(FOE, [self.has("Player 12", role)], [f'Remove Unit("Player 12", "{self.u[role]}")'])

    # -- 몸을 따라다니는 로케이션 --------------------------------------
    def bodies(self):
        for i, h in enumerate(HUMANS, 1):
            for role in ("runner", "zombie", "fast_zombie"):
                self.add(h, [self.has(h, role)],
                         [f'Move Location("{h}", "{self.u[role]}", "Anywhere", "{name} {i}")'
                          for name in ("body", "wide", "near")])

    # -- 편 ----------------------------------------------------------
    def sides(self):
        """역할이 바뀔 때마다 동맹과 시야를 맞춘다. 상태마다 한 번씩만 돈다."""
        for j, h in enumerate(HUMANS):
            for mine, theirs in ((1, 2), (2, 1), (2, 2)):
                same = mine == theirs
                self.add([x for x in HUMANS if x != h],
                         [is_(ME, "role", "Exactly", mine), is_(h, "role", "Exactly", theirs)],
                         [f'Set Alliance Status("{h}", {"Ally" if same else "Enemy"})',
                          f'Run AI Script("{"+" if same else "-"}Vi{j}")'], keep=False)
            self.add(FOE, [is_(h, "role", "Exactly", 2)],
                     [f'Set Alliance Status("{h}", Ally)', f'Run AI Script("+Vi{j}")'], keep=False)
        self.add(HUMANS, [is_(ME, "role", "Exactly", 2)],
                 [f'Set Alliance Status("{FOE}", Ally)', 'Run AI Script("+Vi7")'], keep=False)

    # -- 닿음 --------------------------------------------------------
    def contact(self):
        z, f = self.u["zombie"], self.u["fast_zombie"]
        self.add(HUMANS, [is_(ME, "safe", "At least", 1)], [put(ME, "safe", "Subtract", 1)])
        for i, h in enumerate(HUMANS, 1):
            body = f"body {i}"
            runner = [self.phase(PLAY), is_(h, "role", "Exactly", 1), self.has(h, "runner")]
            flare = [*runner, f'Accumulate("{h}", At least, 1, ore)', is_(h, "safe", "Exactly", 0)]
            others = [o for o in HUMANS if o != h]
            # 조명탄이 있으면 닿은 감염자를 둥지로 돌려보낸다.
            for o in others:
                self.add(h, [*flare, is_(o, "role", "Exactly", 2), f'Bring("{o}", "Men", "{body}", At least, 1)'],
                         [put(o, "tell", "Set To", TELL["flare_hit"])])
            for unit in (z, f):
                self.add(h, [*flare, f'Bring("All players", "{unit}", "{body}", At least, 1)'],
                         [f'Set Resources("{h}", Subtract, 1, ore)', put(h, "safe", "Set To", cycles(1)),
                          f'Move Unit("All players", "{z}", All, "{body}", "nest")',
                          f'Move Unit("All players", "{f}", All, "{body}", "nest")',
                          self.say("flare_used"), self.play("flare")])
            # 없으면 그 자리에서 감염된다. 사람이 잡았으면 그 사람의 수를 올린다.
            for o in [*others, FOE]:
                human = o != FOE
                conds = [*runner, is_(h, "safe", "Exactly", 0), f'Bring("{o}", "Men", "{body}", At least, 1)']
                gain = [put(o, "catches", "Add", 1), put(o, "tell", "Set To", TELL["got"])] if human else []
                # 갓 감염된 사람이 곁의 대원까지 한꺼번에 옮기지 않게 잠깐 틈을 준다.
                gap = [put(x, "safe", "Set To", cycles(1)) for x in others]
                self.add(h, conds + ([is_(o, "role", "Exactly", 2)] if human else []),
                         [*self.infect(h, body), *gain, *gap, self.say("caught"), self.play("caught")])
            # 다른 까닭으로 대원이 사라졌어도 멈추지 않게 감염자로 돌린다.
            self.add(h, [self.phase(PLAY), is_(h, "role", "Exactly", 1), self.has(h, "runner", "Exactly", 0)],
                     [put(h, "role", "Set To", 2)])

    # -- 감염된 사람 --------------------------------------------------
    def infected_people(self):
        z, f = self.u["zombie"], self.u["fast_zombie"]
        me2 = is_(ME, "role", "Exactly", 2)
        self.add(HUMANS, [me2, is_(ME, "host", "Exactly", 1)],
                 [put(ME, "host", "Set To", 2), 'Center View("nest")', self.say("host"), self.play("caught")])
        self.add(HUMANS, [me2, self.phase(PLAY), self.has(ME, "zombie", "Exactly", 0),
                          self.has(ME, "fast_zombie", "Exactly", 0)],
                 [f'Create Unit("{ME}", "{z}", 1, "nest")', put(ME, "fast", "Set To", 0), 'Center View("nest")'])
        self.add(HUMANS, [me2, self.phase(PLAY)], [put(ME, "hungry", "Add", 1)])
        # 놀이가 이어질 때만 나온다. 혼자였거나 마지막 대원이었으면 이미 끝나 있다.
        self.add(HUMANS, [me2, self.phase(PLAY), is_(ME, "host", "Exactly", 0), is_(ME, "hungry", "Exactly", cycles(3))],
                 [self.say("new_goal")])
        for i, h in enumerate(HUMANS, 1):
            for why, key in ((is_(h, "catches", "At least", 1), "evolve_catch"),
                             (is_(h, "hungry", "At least", cycles(self.r["hungry"])), "evolve_hungry")):
                self.add(h, [is_(h, "role", "Exactly", 2), is_(h, "fast", "Exactly", 0), self.has(h, "zombie"), why],
                         [put(h, "fast", "Set To", 1), f'Remove Unit("{h}", "{z}")',
                          f'Create Unit("{h}", "{f}", 1, "body {i}")', self.say(key), self.play("evolve")])
        for key, code in TELL.items():
            view = ['Center View("nest")'] if key == "flare_hit" else []
            self.add(HUMANS, [is_(ME, "tell", "Exactly", code)], [put(ME, "tell", "Set To", 0), *view, self.say(key)])
        # 이따금 대원의 자리가 미니맵에 찍힌다.
        for i, h in enumerate(HUMANS, 1):
            self.add(HUMANS, [me2, is_(FOE, "smell", "Exactly", 1), is_(h, "role", "Exactly", 1)],
                     [f'Minimap Ping("body {i}")'])
        self.add(HUMANS, [me2, is_(FOE, "smell", "Exactly", 1)], [self.say("smell")], keep=False)

    # -- 무전기와 상자 -------------------------------------------------
    def stand(self, where, extra):
        """비콘 위에 서 있는 동안 work 를 올린다."""
        self.add(HUMANS, [is_(ME, "role", "Exactly", 1), self.phase(PLAY), self.on("runner", where), *extra],
                 [put(ME, "on_pad", "Set To", 1), put(ME, "work", "Add", 1)])

    def radios(self):
        pads = self.p["radios"]
        need = cycles(self.r["radio"]["hold"])
        self.add(HUMANS, [], [put(ME, "on_pad", "Set To", 0)])
        for k in range(len(pads)):
            self.stand(f"radio {k}", [sw(f"radio on {k}", False)])
        for k in range(len(self.p["crates"])):
            self.stand(f"crate {k}", [sw(f"crate empty {k}", False),
                                   f'Accumulate("{ME}", At most, {self.r["flares"]["max"] - 1}, ore)'])
        self.add(HUMANS, [is_(ME, "on_pad", "Exactly", 0)], [put(ME, "work", "Set To", 0)])
        for k in range(len(pads)):
            here = [self.on("runner", f"radio {k}"), sw(f"radio on {k}", False), is_(ME, "role", "Exactly", 1)]
            self.add(HUMANS, [*here, is_(ME, "work", "Exactly", 2)],
                     [self.say("radio_start"), *[put(h, "noise", "Set To", k + 1) for h in HUMANS],
                      put(FOE, "alarm", "Set To", k + 1)])
            self.add(HUMANS, [*here, is_(ME, "work", "At least", need)],
                     [f'Set Switch("radio on {k}", set)', put(ME, "work", "Set To", 0), put(FOE, "cut", "Add", 1),
                      f'Remove Unit At Location("{PROPS}", "{RADIO_PAD}", All, "radio {k}")',
                      *[f'Set Resources("{h}", Subtract, 1, gas)' for h in HUMANS]])
            self.add(HUMANS, [is_(ME, "role", "Exactly", 2), is_(ME, "noise", "Exactly", k + 1)],
                     [put(ME, "noise", "Set To", 0), f'Minimap Ping("radio {k}")', self.say("radio_heard"),
                      self.play("heard")])
            self.add(HUMANS, [sw(f"radio on {k}", True)], [self.say("radio_done"), self.play("radio")], keep=False)
        self.add(HUMANS, [is_(ME, "role", "Exactly", 1)], [put(ME, "noise", "Set To", 0)])

    def crates(self):
        need = cycles(self.r["crate"]["hold"])
        full = self.r["flares"]["max"]
        self.add(HUMANS, [is_(ME, "nag", "At least", 1)], [put(ME, "nag", "Subtract", 1)])
        for k, cd in enumerate(self.crate_cd):
            here = [self.on("runner", f"crate {k}"), sw(f"crate empty {k}", False), is_(ME, "role", "Exactly", 1)]
            self.add(HUMANS, [*here, is_(ME, "work", "At least", need)],
                     [f'Set Switch("crate empty {k}", set)', put(ME, "work", "Set To", 0),
                      f'Set Resources("{ME}", Add, 1, ore)', put(ME, "nag", "Set To", cycles(6)),
                      put(FOE, cd, "Set To", cycles(self.r["crate"]["refill"])),
                      f'Remove Unit At Location("{PROPS}", "{CRATE_PAD}", All, "crate {k}")',
                      self.say("crate_got"), self.play("crate")])
            self.add(HUMANS, [*here, is_(ME, "nag", "Exactly", 0), f'Accumulate("{ME}", At least, {full}, ore)'],
                     [put(ME, "nag", "Set To", cycles(6)), self.say("crate_full")])

    # -- 개구멍 -------------------------------------------------------
    def tunnels(self):
        for k, cd in enumerate(self.hole_cd):
            for a, b in ("ab", "ba"):
                self.add(HUMANS, [is_(ME, "role", "Exactly", 1), self.on("runner", f"hole {k}{a}"), sw(f"hole shut {k}", False)],
                         [f'Set Switch("hole shut {k}", set)', put(FOE, cd, "Set To", cycles(self.r["tunnel_refill"])),
                          f'Move Unit("{ME}", "{self.u["runner"]}", All, "hole {k}{a}", "exit {k}{b}")',
                          f'Center View("exit {k}{b}")',
                          *[f'Remove Unit At Location("{PROPS}", "{HOLE_PAD}", All, "hole {k}{s}")' for s in "ab"],
                          self.say("hole_used"), self.play("hole")])
                self.add(HUMANS, [is_(ME, "role", "Exactly", 2), f'Bring("{ME}", "Men", "hole {k}{a}", At least, 1)',
                                  is_(ME, "nag", "Exactly", 0)],
                         [put(ME, "nag", "Set To", cycles(20)), self.say("hole_zombie")])

    # -- 알림 --------------------------------------------------------
    def notices(self):
        self.add(HUMANS, [self.phase(PLAY), is_(ME, "role", "Exactly", 1), is_(FOE, "hosts", "Exactly", 0)],
                 [self.say("go"), self.play("howl")], keep=False)
        for n in range(1, len(HUMANS)):
            line = "last_one" if n == 1 else "left"
            more = {} if n == 1 else {"수": n}
            self.add(HUMANS, [self.phase(PLAY), is_(FOE, "people", "At least", 2), is_(FOE, "hosts", "Exactly", 0),
                              is_(FOE, "crew", "Exactly", n), is_(ME, "seen", "At least", n + 1)],
                     [put(ME, "seen", "Set To", n), self.say(line, **more)])
        start = is_(FOE, "rush", "Exactly", cycles(self.r["howl"]["lasts"]))
        for role, key in ((1, "howl_crew"), (2, "howl_infected")):
            self.add(HUMANS, [start, f'Command("{FOE}", "Men", At least, 1)', is_(ME, "role", "Exactly", role)], [self.say(key), self.play("howl")])

    # -- 끝 ----------------------------------------------------------
    def ending(self):
        crew, infected = is_(ME, "role", "Exactly", 1), is_(ME, "role", "Exactly", 2)
        end = lambda conds, key, sound, act: self.add(
            HUMANS, conds, [self.say(key), self.play(sound), "Wait(4000)", act], keep=False)
        end([self.phase(CREW_WON), crew], "win_crew", "win", "Victory()")
        end([self.phase(CREW_WON), infected], "lose_time", "lose", "Defeat()")
        end([self.phase(INFECTED_WON), infected, is_(ME, "host", "At least", 1)], "win_infected", "win", "Victory()")
        end([self.phase(INFECTED_WON), infected, is_(ME, "host", "Exactly", 0), is_(ME, "catches", "At least", 1)],
            "win_infected", "win", "Victory()")
        for how, n, key in (("Exactly", 1, "lose_alone"), ("At least", 2, "lose_caught")):
            end([self.phase(INFECTED_WON), infected, is_(ME, "host", "Exactly", 0), is_(ME, "catches", "Exactly", 0),
                 is_(FOE, "people", how, n)], key, "lose", "Defeat()")

    # -- 진행 (P8) ----------------------------------------------------
    def clock(self):
        head = timer(self.r["head_start"])
        cut = timer(self.r["radio"]["cut"])
        settled = [self.phase(PLAY), f"Elapsed Time(At least, {head + 3})"]
        self.add(FOE, [*settled, is_(FOE, "crew", "Exactly", 0)],
                 [put(FOE, "phase", "Set To", INFECTED_WON), "Pause Timer()"], keep=False)
        self.add(FOE, [*settled, "Countdown Timer(At most, 0)"], [put(FOE, "phase", "Set To", CREW_WON)], keep=False)
        # 무전기가 켜지면 남은 시간을 줄인다. 모자라면 0 으로 만든다.
        self.add(FOE, [is_(FOE, "cut", "At least", 1), f"Countdown Timer(At most, {cut})"],
                 [put(FOE, "cut", "Set To", 0), "Set Countdown Timer(Set To, 0)"])
        self.add(FOE, [is_(FOE, "cut", "At least", 1)],
                 [put(FOE, "cut", "Subtract", 1), f"Set Countdown Timer(Subtract, {cut})"])
        for n, hosts in enumerate(self.r["first_zombies"], 1):
            if hosts:
                self.add(FOE, [self.phase(PREP), f"Elapsed Time(At least, {head})", crowd(n)],
                         [put(FOE, "hosts", "Set To", hosts)], keep=False)
        self.add(FOE, [self.phase(PREP), f"Elapsed Time(At least, {head})"],
                 [put(FOE, "phase", "Set To", PLAY), f'Set Countdown Timer(Set To, {timer(self.r["rescue"])})',
                  *[f'Create Unit("{PROPS}", "{RADIO_PAD}", 1, "radio {k}")' for k in range(len(self.p["radios"]))],
                  *[f'Create Unit("{PROPS}", "{CRATE_PAD}", 1, "crate {k}")' for k in range(len(self.p["crates"]))]],
                 keep=False)
        # 첫 감염자 뽑기: 스위치 셋으로 0~7 을 뽑고, 빈 자리면 다음 바퀴에 다시 뽑는다.
        waiting = [self.phase(PLAY), is_(FOE, "hosts", "At least", 1)]
        self.add(FOE, waiting, [f'Set Switch("draw {b}", randomize)' for b in range(3)])
        for j, h in enumerate(HUMANS):
            self.add(FOE, [*waiting, *[sw(f"draw {b}", bool(j >> b & 1)) for b in range(3)], is_(h, "role", "Exactly", 1)],
                     [put(FOE, "hosts", "Subtract", 1), put(h, "host", "Set To", 1), *self.infect(h, "nest")])
        # 남은 대원을 바퀴마다 다시 센다. 첫 감염자를 뽑은 뒤에 세야 알림의 수가 맞는다.
        self.add(FOE, [], [put(FOE, "crew", "Set To", 0)])
        for h in HUMANS:
            self.add(FOE, [is_(h, "role", "Exactly", 1), self.has(h, "runner")], [put(FOE, "crew", "Add", 1)])
        # 컴퓨터 감염자. 목록에 한 줄을 더하면 한 번 더 나온다.
        for wave in self.r["horde"]:
            for n, count in enumerate(wave["crowd"], 1):
                if count:
                    self.add(FOE, [self.phase(PLAY), f"Elapsed Time(At least, {head + timer(wave['at'])})", crowd(n)],
                             [f'Create Unit("{FOE}", "{self.u["zombie"]}", {count}, "nest")'], keep=False)

    def cooldowns(self):
        jobs = [(cd, f"crate empty {k}", CRATE_PAD, [f"crate {k}"]) for k, cd in enumerate(self.crate_cd)]
        jobs += [(cd, f"hole shut {k}", HOLE_PAD, [f"hole {k}a", f"hole {k}b"]) for k, cd in enumerate(self.hole_cd)]
        for cd, name, pad, where in jobs:
            self.add(FOE, [is_(FOE, cd, "Exactly", 1)],
                     [f'Set Switch("{name}", clear)', *[f'Create Unit("{PROPS}", "{pad}", 1, "{w}")' for w in where]])
            self.add(FOE, [is_(FOE, cd, "At least", 1)], [put(FOE, cd, "Subtract", 1)])

    # -- 컴퓨터 감염자의 움직임 -----------------------------------------
    def hunt(self):
        z, f = self.u["zombie"], self.u["fast_zombie"]
        play, howl = self.phase(PLAY), self.r["howl"]
        order = lambda where, to, how="attack": f'Order("{FOE}", "Men", "{where}", "{to}", {how})'
        # 울음소리: rush 가 남아 있는 동안 감염자를 하나씩 질주 감염자로 바꾸고, 끝나면 되돌린다.
        self.add(FOE, [is_(FOE, "rush", "At least", 1)], [put(FOE, "rush", "Subtract", 1)])
        self.add(FOE, [play], [put(FOE, "howl", "Add", 1), put(FOE, "beat", "Add", 1), put(FOE, "roam", "Add", 1),
                               put(FOE, "smell", "Add", 1)])
        self.add(FOE, [is_(FOE, "smell", "At least", cycles(self.r["smell"]))], [put(FOE, "smell", "Set To", 1)])
        self.add(FOE, [is_(FOE, "howl", "At least", cycles(howl["every"]))],
                 [put(FOE, "howl", "Set To", 0), put(FOE, "rush", "Set To", cycles(howl["lasts"]))])
        swap = lambda a, b: [f'Move Location("{FOE}", "{a}", "Anywhere", "swap")',
                             f'Remove Unit At Location("{FOE}", "{a}", 1, "swap")',
                             f'Create Unit("{FOE}", "{b}", 1, "swap")']
        self.add(FOE, [play, is_(FOE, "rush", "At least", 1), self.has(FOE, "zombie")], swap(z, f))
        self.add(FOE, [play, is_(FOE, "rush", "Exactly", 0), self.has(FOE, "fast_zombie")], swap(f, z))
        # 멀리 있는 감염자는 구역을 돌아다닌다. 시킨 바퀴에 beat 를 채워, 쫓던 감염자는 아래 줄이 곧바로
        # 다시 쫓게 한다. 그러지 않으면 3초마다 최대 1초씩 딴 데로 간다. 울음소리 동안에는 시키지 않는다.
        # 대원을 놓치고 멈춘 감염자도 길어야 ROAM_STEP 초 뒤에는 다시 걷는다.
        stay = cycles(ROAM_STEP)
        for step, turn in enumerate(ROAM):
            self.add(FOE, [play, is_(FOE, "roam", "Exactly", 1 + step * stay), is_(FOE, "rush", "Exactly", 0)],
                     [put(FOE, "beat", "Set To", cycles(1)), *[order(f"zone {q}", f"patrol {4 if turn is None else (q + turn) % 4}") for q in range(4)]])
        self.add(FOE, [is_(FOE, "roam", "At least", len(ROAM) * stay)], [put(FOE, "roam", "Set To", 0)])
        # 무전기 켜는 소리가 나면 모두 그리로 몰려간다. 대원이 가까우면 아래 줄이 다시 대원을 쫓게 한다.
        for k in range(len(self.p["radios"])):
            self.add(FOE, [play, is_(FOE, "alarm", "Exactly", k + 1)],
                     [put(FOE, "alarm", "Set To", 0), put(FOE, "beat", "Set To", cycles(1)), order("Anywhere", f"radio {k}")])
        # 1초마다: 울음소리 때는 모두가, 평소에는 둘레 안의 감염자가 대원에게 달려든다.
        # 넓은 원을 먼저, 좁은 원을 나중에 시켜 가까운 대원을 쫓게 한다.
        due = is_(FOE, "beat", "At least", cycles(1))
        for i, h in enumerate(HUMANS, 1):
            self.add(FOE, [play, due, is_(FOE, "rush", "At least", 1), is_(h, "role", "Exactly", 1)],
                     [order("Anywhere", f"body {i}")])
        for name in ("wide", "near"):
            for i, h in enumerate(HUMANS, 1):
                self.add(FOE, [play, due, is_(h, "role", "Exactly", 1)], [order(f"{name} {i}", f"body {i}")])
        self.add(FOE, [due], [put(FOE, "beat", "Set To", 0)])


# ------------------------------------------------------------------ 맵 조립

class Builder:
    def __init__(self, out, rules, places, theme):
        self.rules, self.places, self.theme, self.u = rules, places, theme, rules["units"]
        self.c = Cli(out)
        self.c.run("new", out, str(SIZE), str(SIZE), str(TILESET), "--install", self.c.install, "--terrain", "2")
        self.stats = {v["name"]: v for v in
                      json.loads(self.c.run("unit-stats", self.c.install, "--json")).values()}

    def terrain(self):
        rows = load_ground()
        rows = [r + r[-1] for r in [*rows, rows[-1]]]
        strokes = []
        for ch in ",rm~^":           # 뒤에 그린 것이 앞의 것을 덮는다. 언덕이 마지막이라야 둘레가 막힌다.
            for r, row in enumerate(rows):
                for i, c in enumerate(row):
                    if c == ch:
                        strokes += [(2 * i, j, GROUND[ch], 1) for j in (2 * r, 2 * r + 1)
                                    if (i + j) % 2 == 0 and j <= SIZE]
        self.c.isom_batch(strokes)
        # 오른쪽 두 줄과 맨 아랫줄은 ISOM 붓이 닿지 않아 절벽 조각이 남는다. 언덕 눈으로 덮는다.
        snow = self.c.tiles(0, 0, 2, 1)[0]
        self.c.paste_tiles(SIZE - 2, 0, [snow] * SIZE)
        self.c.paste_tiles(0, SIZE - 1, [snow * (SIZE // 2)])

    def put(self, unit, at, owner):
        """적어 둔 자리에 그대로 놓는다. 못 놓는 자리면 옮기지 않고 멈춘다."""
        spot = self.c.nearest_legal(unit, at[0], at[1], SIZE, SIZE)
        if spot != tuple(at):
            raise SystemExit(f"{unit} 을 {tuple(at)} 에 놓을 수 없습니다 (가까운 빈 자리 {spot}).")
        st = self.stats[unit]
        self.c.place(unit, at[0], at[1], owner, 16 if st["place_w"] % 2 else 0, 16 if st["place_h"] % 2 else 0)

    def area(self, name, at, w, h):
        """at 을 가운데로 하는 w x h 타일 로케이션."""
        cx, cy = at[0] * 32 + (16 if w % 2 else 0), at[1] * 32 + (16 if h % 2 else 0)
        box = [cx - w * 16, cy - h * 16, cx + w * 16, cy + h * 16]
        self.c.edit("location", "add", self.c.path, *(str(int(min(max(v, 0), SIZE * 32))) for v in box), "--name", name)

    def settings(self):
        c, t = self.c, self.theme
        c.set_map_name(plain(t["title"]), plain(t["description"]))
        for n in range(1, 9):
            c.edit("player", "set", c.path, str(n), "--race", "저그" if n == 8 else "테란",
                   "--slot", "열림" if n <= len(HUMANS) else "컴퓨터", "--force", "2" if n == 8 else "1")
        for n, key in ((1, "crew"), (2, "infected")):
            c.edit("force", "set", c.path, str(n), "--name", plain(t["forces"][key]), "--allied-victory", "off",
                   "--shared-vision", "off", "--random-allies", "off", "--randomize-start", "off")

    def roles(self):
        c, names = self.c, self.theme["units"]
        for role, unit in self.u.items():
            args = ["--name", plain(names[role]), "--uses-default", "none", "--buildable", "none"]
            if role in self.rules["hp"]:
                args = ["--default", "off", "--hp", str(self.rules["hp"][role]), "--shields", "0", "--armor", "0",
                        "--minerals", "0", "--gas", "0", "--build-time", "1", *args]
            c.edit("unitdef", "set", c.path, unit, *args)
        for unit, key in ((RADIO_PAD, "radio_pad"), (CRATE_PAD, "crate_pad"), (HOLE_PAD, "hole_pad")):
            c.edit("unitdef", "set", c.path, unit, "--name", plain(names[key]))
        c.run("unitdef", "sync-weapons", c.path, c.install, "--in-place")
        # 쓸 일이 없는 기술 버튼(버로우, 스팀팩)을 끈다.
        for tech in range(44):
            c.edit("tech", "set", c.path, str(tech), "--uses-default", "none", "--available", "none",
                   "--researched", "none")

    def objects(self):
        p, u = self.places, self.u
        for i, at in enumerate(p["start"]):
            self.c.place("Start Location", *at, i + 1)
            self.put(u["runner"], at, i + 1)
        self.c.place("Start Location", *p["start"][0], 7)
        self.c.place("Start Location", *p["nest"], 8)
        for s in p["scenery"]:
            self.put(u[s["role"]], s["at"], 7)
        for role, spots in (("radio", p["radios"]), ("crate", p["crates"])):
            for s in spots:
                self.put(u[role], s["building"], 7)
        for t in p["tunnels"]:
            for end in "ab":
                self.put(u["hole"], t[end]["hole"], 7)
                self.put(HOLE_PAD, t[end]["pad"], 7)
        buildings = {u[r] for r in BUILDINGS}
        for unit in self.c.units():
            if unit["type_name"] in buildings:
                self.c.edit("unit", "set", self.c.path, str(unit["index"]), "--invincible", "on")

    def locations(self):
        p = self.places
        reach = self.rules["chase_tiles"] * 2
        for i, at in enumerate(p["start"], 1):
            size = BODY_BIG.get(self.u["fast_zombie"], BODY)
            self.area(f"body {i}", at, size, size)
        for name, size in (("wide", reach), ("near", max(4, reach // 3))):
            for i in range(1, len(HUMANS) + 1):
                self.area(f"{name} {i}", (SIZE // 2, SIZE // 2), size, size)
        self.area("nest", p["nest"], 6, 4)
        self.area("swap", p["nest"], 2, 2)
        for k, s in enumerate(p["radios"]):
            self.area(f"radio {k}", s["pad"], 3, 2)
        for k, s in enumerate(p["crates"]):
            self.area(f"crate {k}", s["pad"], 3, 2)
        for k, t in enumerate(p["tunnels"]):
            for end in "ab":
                self.area(f"hole {k}{end}", t[end]["pad"], 3, 2)
                self.area(f"exit {k}{end}", t[end]["out"], 2, 2)
        half = SIZE // 2
        for q, (x, y) in enumerate(((16, 16), (48, 16), (48, 48), (16, 48))):
            self.area(f"zone {q}", (x, y), half, half)
        for q, at in enumerate(p["patrol"]):
            self.area(f"patrol {q}", at, 3, 3)

    def extra(self, path):
        """사용자가 더 얹는 로케이션과 유닛."""
        with open(path, encoding="utf-8") as f:
            more = json.load(f)
        for loc in more.get("locations", []):
            self.area(loc["name"], loc["at"], *loc["size"])
        for unit in more.get("units", []):
            self.put(unit["type"], unit["at"], unit["owner"])

    def spots(self):
        """대원이나 감염자가 걸어서 닿아야 하는 곳."""
        p = self.places
        out = [("nest", p["nest"])] + [(f"시작 {i}", at) for i, at in enumerate(p["start"], 1)]
        out += [(f"{kind} {s['name']}", s["pad"]) for kind, key in (("무전기", "radios"), ("상자", "crates")) for s in p[key]]
        out += [(f"hole {k}{e} {what}", t[e][what]) for k, t in enumerate(p["tunnels"]) for e in "ab" for what in ("pad", "out")]
        return out + [(f"patrol {q}", at) for q, at in enumerate(p["patrol"])]

    def walk(self):
        """건물이 막는 칸까지 뺀 미니타일 걷기 표."""
        grid = scmap.walk_grid(self.c, TILESET, 0, 0, SIZE, SIZE)
        p, solid = self.places, []
        solid += [(s["role"], s["at"]) for s in p["scenery"]]
        solid += [("radio", s["building"]) for s in p["radios"]] + [("crate", s["building"]) for s in p["crates"]]
        solid += [("hole", t[e]["hole"]) for t in p["tunnels"] for e in "ab"]
        for role, (x, y) in solid:
            st = self.stats[self.u[role]]
            for tx, ty in scmap.footprint_cells(x, y, st["place_w"], st["place_h"]):
                for my in range(ty * 4, ty * 4 + 4):
                    grid[my][tx * 4:tx * 4 + 4] = [0] * 4
        return grid

    def check_walk(self):
        """시작 자리에서 모든 곳까지 두 칸 너비로 걸어갈 수 있는지 본다."""
        grid = self.walk()
        n = SIZE * 4
        # 유닛이 한 줄짜리 틈에 끼지 않도록 3x3 미니타일이 모두 비어야 지나간다고 본다.
        room = [[0 < x < n - 1 and 0 < y < n - 1 and all(grid[y + b][x + a] for a in (-1, 0, 1) for b in (-1, 0, 1))
                 for x in range(n)] for y in range(n)]
        x, y = (v * 4 + 2 for v in self.places["start"][0])
        seen, queue = {(x, y)}, [(x, y)]
        while queue:
            x, y = queue.pop()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q not in seen and 0 <= q[0] < n and 0 <= q[1] < n and room[q[1]][q[0]]:
                    seen.add(q)
                    queue.append(q)
        cut = [name for name, at in self.spots() if (at[0] * 4 + 2, at[1] * 4 + 2) not in seen]
        if cut:
            raise SystemExit(f"걸어갈 수 없는 곳이 있습니다: {', '.join(cut)}")
        return seen

    def script(self, extra=()):
        script = Script(self.rules, self.places, self.theme)
        text = script.build()
        for path in extra:
            with open(path, encoding="utf-8") as f:
                text += SEP + tokens(f.read().strip(), self.rules)
        found = list(dict.fromkeys(re.findall(r'(?:Set )?Switch\("([^"]+)"', text)))
        for i, name in enumerate(found, 1):
            self.c.edit("switch", "name", self.c.path, str(i), name)
        self.c.apply_triggers(text)
        goal = rich(self.theme["objectives"], **script.values)
        acts = [f'Mission Objectives("{goal}")', f'Show Portrait("{self.u["runner"]}", 0)']
        for line in self.theme["briefing"]:
            acts += [f'Text Message("{rich(line, **script.values)}", 6000)', "Wait(6000)"]
        self.c.apply_briefing('Briefing("All players"){\n' + "".join(f"\t{a};\n" for a in acts) + "}")
        return text


# ------------------------------------------------------------------ 옵션

def check_units(units, stats):
    base = load("rules.json")["units"]
    for role, unit in units.items():
        if unit not in stats:
            raise SystemExit(f"모르는 유닛입니다: {unit} ({role})")
        if role in SPEED:
            if unit not in SPEED[role]:
                raise SystemExit(f"{role} 에 {unit} 은 쓸 수 없습니다. {WHY[role]}. 쓸 수 있는 유닛: {', '.join(SPEED[role])}")
        elif unit != base[role]:
            st, want = stats[unit], stats[base[role]]
            if not st["staredit_group"] & 0x10 or (st["place_w"], st["place_h"]) != (want["place_w"], want["place_h"]):
                raise SystemExit(f"{role} 은 {want['place_w']}x{want['place_h']} 건물이어야 합니다: {unit}")
            if st["ground_damage"]:
                raise SystemExit(f"{role} 은 땅을 공격하지 않는 건물이어야 합니다: {unit}")
    used = list(units.values())
    same = {u for u in used if used.count(u) > 1}
    if same:
        raise SystemExit(f"두 역할이 같은 유닛을 쓸 수 없습니다: {sorted(same)}")


def validate(rules, places, theme):
    seats = len(HUMANS)
    if len(rules["first_zombies"]) != seats or any(len(w["crowd"]) != seats for w in rules["horde"]):
        raise SystemExit(f"first_zombies 와 crowd 는 1명부터 {seats}명까지 {seats}칸이어야 합니다.")
    for n, hosts in enumerate(rules["first_zombies"], 1):
        if hosts >= n:
            raise SystemExit(f"{n}명일 때 첫 감염자가 {hosts}명이면 도망칠 사람이 없습니다.")
        if not hosts and not any(w["at"] == 0 and w["crowd"][n - 1] for w in rules["horde"]):
            raise SystemExit(f"{n}명일 때 처음에 감염자가 하나도 없습니다.")
    if len(places["crates"]) + len(places["tunnels"]) > len(COOLDOWN):
        raise SystemExit(f"상자와 개구멍은 합쳐서 {len(COOLDOWN)}곳까지입니다.")
    if rules["flares"]["start"] > rules["flares"]["max"] or rules["flares"]["max"] < 1:
        raise SystemExit("조명탄은 처음 개수가 최대보다 많을 수 없고 최대는 1 이상입니다.")
    if rules["howl"]["lasts"] >= rules["howl"]["every"]:
        raise SystemExit("울음소리는 다음 울음소리보다 짧아야 합니다.")
    if rules["rescue"] <= rules["radio"]["cut"]:
        raise SystemExit("구조 시간은 무전기 하나로 줄어드는 시간보다 길어야 합니다.")
    want = load("theme.json")
    for part in ("units", "messages", "forces"):
        missing = set(want[part]) - set(theme.get(part, {}))
        if missing:
            raise SystemExit(f"테마의 {part} 에 빠진 칸이 있습니다: {sorted(missing)}")


def configure(args):
    def pick(path, name):
        if not path:
            return load(name)
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    rules, places, theme = (pick(args.rules, "rules.json"), pick(args.places, "places.json"), pick(args.theme, "theme.json"))
    rules = copy.deepcopy(rules)
    for key, value, spot in (
            ("rescue", args.rescue, rules), ("head_start", args.head_start, rules), ("hungry", args.hungry, rules),
            ("cut", args.radio_cut, rules["radio"]), ("start", args.flares, rules["flares"]),
            ("every", args.howl_every, rules["howl"]), ("lasts", args.howl_lasts, rules["howl"])):
        if value is not None:
            spot[key] = value
    rules["flares"]["max"] = max(rules["flares"]["max"], rules["flares"]["start"])
    if args.computer_zombies is not None:
        for wave in rules["horde"]:
            if wave["at"] == 0:
                wave["crowd"] = [max(1 if not h else 0, c + args.computer_zombies)
                                 for h, c in zip(rules["first_zombies"], wave["crowd"])]
    for pair in args.unit or []:
        role, _, unit = pair.partition("=")
        if role not in rules["units"] or not unit:
            raise SystemExit(f"--unit 역할=유닛 으로 적습니다. 역할: {', '.join(rules['units'])}")
        rules["units"][role] = unit
    validate(rules, places, theme)
    return rules, places, theme


def parser():
    ap = argparse.ArgumentParser(description="감염 술래잡기 맵을 만든다")
    ap.add_argument("out")
    ap.add_argument("--theme", help="글을 담은 JSON (data/theme.json 꼴)")
    ap.add_argument("--rules", help="수치를 담은 JSON (data/rules.json 꼴)")
    ap.add_argument("--places", help="자리를 담은 JSON (data/places.json 꼴)")
    ap.add_argument("--rescue", type=int, help="구조까지 버티는 시간(실제 초)")
    ap.add_argument("--head-start", type=int, help="감염자가 나오기 전 도망칠 시간(초)")
    ap.add_argument("--radio-cut", type=int, help="무전기 하나로 줄어드는 시간(초)")
    ap.add_argument("--flares", type=int, help="처음에 가진 조명탄 수")
    ap.add_argument("--howl-every", type=int, help="울음소리 사이(초)")
    ap.add_argument("--howl-lasts", type=int, help="질주가 이어지는 시간(초)")
    ap.add_argument("--hungry", type=int, help="사람 감염자가 못 잡아도 빨라지는 때(초)")
    ap.add_argument("--computer-zombies", type=int, help="처음 나오는 컴퓨터 감염자를 더하거나 뺀다 (예: 1, -1)")
    ap.add_argument("--unit", action="append", metavar="역할=유닛", help="역할의 유닛 바꾸기. 여러 번 쓴다")
    ap.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일. 여러 번 쓴다")
    ap.add_argument("--extra-objects", action="append", default=[], help="더 놓을 로케이션과 유닛 JSON. 여러 번 쓴다")
    ap.add_argument("--dump-triggers", help="트리거 글을 따로 남길 파일")
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    rules, places, theme = configure(args)
    b = Builder(args.out, rules, places, theme)
    check_units(rules["units"], b.stats)
    b.terrain()
    b.check_walk()
    b.settings()
    b.roles()
    b.objects()
    b.locations()
    for path in args.extra_objects:
        b.extra(path)
    text = b.script(args.extra_triggers)
    if args.dump_triggers:
        with open(args.dump_triggers, "w", encoding="utf-8") as f:
            f.write(text)
    if not b.c.roundtrip():
        raise SystemExit("저장본을 다시 열었더니 달라졌습니다.")
    info = b.c.info()
    print(f"{args.out}: {info['width']}x{info['height']}, 트리거 {info['triggers']}개, 유닛 {info['units']}개, "
          f"무전기 {len(places['radios'])}곳, 상자 {len(places['crates'])}곳, 개구멍 {len(places['tunnels'])}쌍")


if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        sys.exit(str(e))
