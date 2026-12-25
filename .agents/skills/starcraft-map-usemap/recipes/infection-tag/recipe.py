#!/usr/bin/env python3
"""감염 술래잡기의 골격. 설계 파일을 받아 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx [옵션]
    python3 recipe.py --design 설계.json --check      # 맵을 내보내지 않고 검사만

골격에 있는 것: 감염·진화·순간이동 문·빌려서 막는 유닛·혼자일 때 컴퓨터 술래를 움직이는 트리거와 검사.
설계에서 오는 것: 지형, 방과 문의 자리, 유닛, 수치, 글. 무엇을 어떤 차례로 정하는지는 NOTES.md 에 있다.
기준에 못 미치는 설계는 까닭을 말하고 맵을 내보내지 않는다. EUD 는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap  # noqa: E402
from scmap import Cli, CliError  # noqa: E402

TIMER_UNIT = scmap.GAME_TIME_UNIT      # Countdown·Elapsed 한 단위의 실제 초
CYCLES = 12                            # 하이퍼 트리거에서 1초에 도는 횟수
HUMANS = [f"Player {n}" for n in range(1, 7)]
PROPS, FOE, ME = "Player 7", "Player 8", "Current Player"
COLORS = {"기본": 2, "초록": 3, "연두": 4, "회색": 5, "흰색": 6, "빨강": 7, "노랑": 17}
SEP = "\n\n//" + "-" * 65 + "//\n\n"
SIDE = {"N": (0, -1), "S": (0, 1), "W": (-1, 0), "E": (1, 0)}     # 문이 붙은 벽의 방향
PREP, PLAY, CREW_WON, INFECTED_WON, NO_ZOMBIE = range(5)
FORMS = 3                              # 진화 단계 수의 한계. 컴퓨터 술래도 단계마다 하나씩이다

# 죽음 수를 변수로 쓰는 칸. 모두 맵에 나오지 않는 유닛이다. 앞은 사람마다, 뒤는 P8.
VAR = {
    "here": "Disruption Web", "role": "Dark Swarm", "form": "Protoss Scarab", "safe": "Mutalisk Cocoon",
    "tell": "Overmind Cocoon", "seen": "Terran Valkyrie", "fresh": "Zerg Egg",
    "phase": "Dark Swarm", "people": "Disruption Web", "crew": "Terran Valkyrie", "foes": "Zerg Egg",
    "beat": "Scanner Sweep", "prey": "Protoss Scarab", "draw": "Mutalisk Cocoon", "waves": "Overmind Cocoon",
}
# 컴퓨터 술래 하나마다: 갈 곳, 쫓는 시간, 다시 정할 때까지, 단서까지, 막힌 문을 부수는 시간
HUNTER = ["goal", "mem", "think", "clue", "jam"]
for _h, _row in enumerate((("Protoss Interceptor", "Nuclear Missile", "Lurker Egg", "Spider Mine", "Zerg Scourge"),
                           ("Zerg Queen", "Zerg Devourer", "Zerg Guardian", "Zerg Overlord", "Zerg Mutalisk"),
                           ("Protoss Scout", "Protoss Shuttle", "Protoss Observer", "Protoss Corsair", "Protoss Carrier"))):
    VAR.update({f"{k}{_h}": u for k, u in zip(HUNTER, _row)})

# 고를 수 있는 유닛. 이동 속도(픽셀/프레임)는 널리 알려진 값이고 맵이 바꿀 수 없다.
RUNNERS = {"Terran Marine": 4.0}
ZOMBIES = {"Protoss Zealot": 4.0, "Infested Kerrigan (Infested Terran)": 4.0, "Zerg Zergling": 5.49, "Fenix (Zealot)": 6.0}
BLOCKERS = {"Terran Siege Tank (Tank Mode)": 4.0, "Terran Goliath": 4.57, "Terran Vulture": 6.4, "Protoss Dragoon": 5.0,
            "Zerg Ultralisk": 5.12}
WHY = {
    "runner": "총을 쏘고, 술래의 첫 단계와 속도가 같아야 쫓고 쫓기는 놀이가 된다",
    "forms": "붙어서 때리고 한 칸짜리 문을 지나는 유닛이어야 한다. 사거리가 있으면 닿기 전에 멈춰 선다",
    "blockers": "한 칸짜리 문 앞을 몸으로 막을 만큼 커야 한다",
}
TEXT = {
    "": ["title", "description", "crew", "infected", "leaderboard", "objectives", "briefing", "messages"],
    "messages": ["start", "hide", "go", "picked", "caught", "got", "borrow", "left", "last_one", "minute", "zombie_dead",
                 "more", "win_time", "win_kill", "win_infected", "lose_time", "lose_alone", "lose_dead"],
}


class Refused(Exception):
    """설계가 기준에 못 미친다. 까닭을 모아 한꺼번에 알려 준다."""


# ------------------------------------------------------------------ 글

def fill(text, values):
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    return text


def plain(text, **values):
    return re.sub(r"\{(%s)\}" % "|".join(COLORS), "", fill(text, values))


def rich(text, **values):
    """트리거 글 문법으로 바꾼다. 색은 \\xNN, 줄바꿈(|)은 \\n 이다."""
    text = fill(text, values).replace("\\", "\\\\").replace('"', '\\"').replace("|", "\\n")
    text = re.sub(r"\{(%s)\}" % "|".join(COLORS), lambda m: "\\x%02X" % COLORS[m.group(1)], text)
    left = re.search(r"\{[^}]*\}", text)
    if left:
        raise Refused(f"글에 채우지 못한 자리가 있습니다: {left.group()} ({text})")
    return "\\x02" + text


# ------------------------------------------------------------------ 설계

class Design:
    """설계 파일을 읽어 방·문·길 표로 펴 놓는다. 셈만 하고 맵은 건드리지 않는다."""

    def __init__(self, data):
        self.d = data
        self.size = data["size"]
        self.n = data["numbers"]
        self.runner, self.forms, self.blockers = data["runner"], data["forms"], data["blockers"]
        self.cells, self.room_of = [], []            # 칸(로케이션 하나)과 그 칸이 속한 방
        for r, room in enumerate(data["rooms"]):
            for rect in room["rects"]:
                self.cells.append(rect)
                self.room_of.append(r)
        self.sides = []                              # 문의 한쪽: 들어가는 칸, 나오는 칸, 막는 자리
        for k, door in enumerate(data["doors"]):
            for e in "ab":
                x, y = door[e]["at"]
                dx, dy = SIDE[door[e]["wall"]]
                self.sides.append({"door": k, "end": e, "in": (x, y), "out": (x - dx, y - dy), "mouth": (x - 2 * dx, y - 2 * dy),
                                   "wall": (dx, dy), "say": door[e].get("say")})
        for s in self.sides:
            s["cell"] = self.cell_at(s["mouth"])
        self.links = collections.defaultdict(dict)   # 칸 -> {이웃 칸: 문의 한쪽 번호, 또는 None(트인 길)}
        for i, s in enumerate(self.sides):
            other = self.sides[i ^ 1]
            if s["cell"] is not None and other["cell"] is not None:
                self.links[s["cell"]].setdefault(other["cell"], i)
        for a in range(len(self.cells)):
            for b in range(len(self.cells)):
                if a != b and self.room_of[a] == self.room_of[b] and self.touch(a, b):
                    self.links[a][b] = None
        self.hop = [self.routes(t) for t in range(len(self.cells))]

    def cell_at(self, at):
        for i, (x, y, w, h) in enumerate(self.cells):
            if x <= at[0] < x + w and y <= at[1] < y + h:
                return i
        return None

    def touch(self, a, b):
        (x, y, w, h), (u, v, p, q) = self.cells[a], self.cells[b]
        wide, high = min(x + w, u + p) - max(x, u), min(y + h, v + q) - max(y, v)
        return wide >= 0 and high >= 0 and max(wide, high) >= 3

    def routes(self, goal):
        """goal 칸까지 가려면 칸마다 다음에 어느 칸으로 가야 하는지."""
        dist, queue = {goal: 0}, collections.deque([goal])
        nxt = {goal: goal}
        while queue:
            c = queue.popleft()
            for b in range(len(self.cells)):
                if c in self.links[b] and b not in dist:
                    dist[b], nxt[b] = dist[c] + 1, c
                    queue.append(b)
        return nxt

    def exits(self, room):
        return {s["door"] for s in self.sides if s["cell"] is not None and self.room_of[s["cell"]] == room}

    def middle(self, cell):
        x, y, w, h = self.cells[cell]
        return x + w // 2, y + h // 2


def plan_problems(D):
    """맵을 만들기 전에 알 수 있는 문제. 기준값의 근거는 NOTES.md '최소 품질' 에 있다."""
    d, n, bad = D.d, D.n, []
    say = bad.append
    for key in TEXT[""]:
        if not d["text"].get(key):
            say(f"글이 비었습니다: text.{key}")
    for key in TEXT["messages"]:
        if not d["text"].get("messages", {}).get(key):
            say(f"글이 비었습니다: text.messages.{key}")
    if len(d["starts"]) != len(HUMANS):
        say(f"시작 자리는 {len(HUMANS)}곳이어야 합니다(지금 {len(d['starts'])}곳).")
    if D.runner["unit"] not in RUNNERS:
        say(f"대원으로 {D.runner['unit']} 은 쓸 수 없습니다. {WHY['runner']}. 쓸 수 있는 유닛: {', '.join(RUNNERS)}")
    for f in D.forms:
        if f["unit"] not in ZOMBIES:
            say(f"술래로 {f['unit']} 은 쓸 수 없습니다. {WHY['forms']}. 쓸 수 있는 유닛: {', '.join(ZOMBIES)}")
    for b in D.blockers:
        if b["unit"] not in BLOCKERS:
            say(f"막는 유닛으로 {b['unit']} 은 쓸 수 없습니다. {WHY['blockers']}. 쓸 수 있는 유닛: {', '.join(BLOCKERS)}")
    if bad:
        return bad
    if not 2 <= len(D.forms) <= FORMS or D.forms[0]["catches"] or any(
            a["catches"] >= b["catches"] for a, b in zip(D.forms, D.forms[1:])):
        say(f"진화는 2~{FORMS}단계이고, 잡은 수가 0에서 시작해 점점 커져야 합니다.")
    if len({f["unit"] for f in D.forms}) != len(D.forms):
        say("단계마다 다른 유닛이어야 커진 것이 눈에 보입니다.")
    speed = [ZOMBIES[f["unit"]] for f in D.forms]
    if speed[0] != RUNNERS[D.runner["unit"]]:
        say("첫 단계 술래는 대원과 속도가 같아야 합니다. 빠르면 도망칠 수 없고, 느리면 잡을 수 없습니다.")
    if any(a > b for a, b in zip(speed, speed[1:])) or speed[-1] <= speed[0]:
        say("진화할수록 느려지면 안 되고, 마지막 단계는 처음보다 빨라야 합니다.")
    for key, low, high, why in (
            ("survive", 180, 480, "짧으면 감염이 퍼지기 전에 끝나고, 길면 늘어집니다"),
            ("scatter", 15, 45, "짧으면 흩어지기 전에 잡히고, 길면 할 일 없이 기다립니다")):
        if not low <= n[key] <= high:
            say(f"numbers.{key} 는 {low}~{high}초여야 합니다(지금 {n[key]}). {why}.")
    for f in D.forms:
        alone = f["hp"] / (D.runner["damage"] / shot_seconds())
        if not 15 <= alone <= 90:
            say(f"{f['unit']} 을 혼자 쏴서 잡는 데 {alone:.0f}초 걸립니다. 15~90초가 되게 체력이나 대원 피해를 고치세요.")
    for b in D.blockers:
        for f in D.forms:
            hold = hold_seconds(f, b)
            if not 1.5 <= hold <= 20:
                say(f"{b['unit']} 이 {f['unit']} 을 {hold:.1f}초 막습니다. 1.5~20초여야 막을 까닭도 있고 뚫리기도 합니다.")
    for k, s in enumerate(D.sides):
        if s["cell"] is None:
            say(f"{s['door']}번 문 {s['end']} 쪽 앞 {s['mouth']} 이 어느 방에도 들지 않습니다. 벽 방향(wall)과 자리를 확인하세요.")
    if bad:
        return bad
    rooms = range(len(d["rooms"]))
    if not 6 <= len(d["rooms"]) <= 16:
        say(f"방은 6~16곳이어야 합니다(지금 {len(d['rooms'])}곳).")
    if len(D.cells) > 16:
        say(f"방을 이루는 네모는 모두 16개까지입니다(지금 {len(D.cells)}개).")
    for r in rooms:
        if len(D.exits(r)) < 2:
            say(f"'{d['rooms'][r]['name']}' 은 나가는 문이 하나뿐입니다. 쫓기면 반드시 잡히니 문을 더하세요.")
    lost = [c for c in range(len(D.cells)) if len(D.hop[c]) < len(D.cells)]
    if lost:
        say("문으로 모든 방이 이어지지 않습니다. 끊긴 방: " + ", ".join(sorted({d["rooms"][D.room_of[c]]["name"] for c in lost})))
    if len(d["doors"]) < len(d["rooms"]) + 1:
        say(f"문이 {len(d['doors'])}개뿐이라 빙 돌아 달아날 길이 모자랍니다. 방 수보다 하나 이상 많게 하세요.")
    armed = {D.room_of[c] for b in d["props"] if (c := D.cell_at(b["at"])) is not None}
    if len(armed) * 2 < len(d["rooms"]):
        say(f"막을 유닛이 있는 방이 {len(armed)}곳뿐입니다. 방의 절반은 되어야 달아나다 막을 수 있습니다.")
    names = {b["unit"] for b in D.blockers}
    for p in d["props"]:
        if p["unit"] not in names:
            say(f"props 의 {p['unit']} 이 blockers 에 없습니다.")
        if D.cell_at(p["at"]) is None:
            say(f"{p['unit']} {p['at']} 이 방 밖에 있습니다.")
    waves = d["alone"]
    if not waves or waves[0]["at"] or sorted(w["form"] for w in waves) != sorted({w["form"] for w in waves}) \
            or max(w["form"] for w in waves) >= len(D.forms):
        say("alone(혼자일 때 컴퓨터 술래)은 0초에 하나로 시작하고, 진화 단계마다 하나씩만 나올 수 있습니다.")
    elif d["alone_upto"] not in (1, 2):
        say("alone_upto 는 1이나 2여야 합니다. 컴퓨터 술래는 대원 하나만 쫓을 수 있습니다.")
    elif waves[-1]["at"] > n["survive"] * 0.8:
        say("마지막 컴퓨터 술래가 너무 늦게 나옵니다. 버티는 시간의 80% 안에 나오게 하세요.")
    room = D.cell_at(d["nest"])
    if room is None:
        say("nest(컴퓨터 술래가 나오는 곳)가 방 밖에 있습니다.")
    return bad


FPS = 1 / 0.042


def shot_seconds():
    """마린이 한 발 쏘는 데 걸리는 시간. 15프레임."""
    return 15 / FPS


# 한 대 때리는 데 걸리는 프레임. 질럿과 페닉스는 22프레임에 두 대를 때린다.
SWING = {"Protoss Zealot": 11, "Infested Kerrigan (Infested Terran)": 15, "Zerg Zergling": 8, "Fenix (Zealot)": 11}


def hold_seconds(form, blocker):
    """막아 둔 유닛이 이 술래에게 버티는 시간."""
    hit = max(1, form["damage"] - blocker["armor"])
    return blocker["hp"] / hit * SWING[form["unit"]] / FPS


# ------------------------------------------------------------------ 트리거 조립

def trig(who, conds, acts, keep=True):
    who = [who] if isinstance(who, str) else who
    acts = list(acts) + (["Preserve Trigger()"] if keep else [])
    if len(conds) > 16 or len(acts) > 64:
        raise SystemExit(f"트리거가 너무 깁니다 (조건 {len(conds)}, 동작 {len(acts)})")
    return ("Trigger(%s){\nConditions:\n" % ",".join(f'"{w}"' for w in who)
            + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def tokens(text, D):
    """더 얹는 트리거 속 이름표를 바꾼다: {unit:runner} {unit:form0} 유닛, {var:phase} 변수 칸, {cycles:5} 5초의 바퀴 수."""
    units = {"runner": D.runner["unit"], **{f"form{i}": f["unit"] for i, f in enumerate(D.forms)}}

    def one(m):
        kind, key = m.groups()
        if kind == "cycles":
            return str(cycles(float(key)))
        table = units if kind == "unit" else VAR
        if key not in table:
            raise SystemExit(f"더 얹는 트리거에 모르는 이름표가 있습니다: {m.group()}")
        return table[key]
    return re.sub(r"\{(unit|var|cycles):([^}]*)\}", one, text)


def is_(who, var, how, n):
    return f'Deaths("{who}", "{VAR[var]}", {how}, {n})'


def put(who, var, how, n):
    return f'Set Deaths("{who}", "{VAR[var]}", {how}, {n})'


def sw(name, on):
    return f'Switch("{name}", {"set" if on else "not set"})'


def cycles(seconds):
    return max(1, round(seconds * CYCLES))


def timer(seconds):
    return max(0, round(seconds / TIMER_UNIT))


class Script:
    """감염 술래잡기의 트리거. 위에서 아래로 돌고 순서에 뜻이 있다 (NOTES.md '핵심 트리거')."""

    def __init__(self, D):
        self.D, self.t = D, D.d["text"]
        self.run, self.forms = D.runner["unit"], [f["unit"] for f in D.forms]
        self.values = {"준비초": D.n["scatter"], "버틸초": D.n["survive"],
                       **{f"진화{i}": f["catches"] for i, f in enumerate(D.forms) if i}}
        self.out = []

    def say(self, key, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(self.t["messages"][key], **self.values, **more)

    def play(self, key):
        path, ms = self.D.d["sounds"][key]
        return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def phase(self, n):
        return is_(FOE, "phase", "Exactly", n)

    def has(self, who, unit, how="At least", n=1):
        return f'Command("{who}", "{unit}", {how}, {n})'

    def give_back(self, who):
        return [f'Give Units to Player("{who}", "{PROPS}", "{b["unit"]}", All, "Anywhere")' for b in self.D.blockers]

    def infect(self, who, where):
        return [put(who, "role", "Set To", 2), put(who, "form", "Set To", 0), put(who, "fresh", "Set To", cycles(3)),
                *self.give_back(who), f'Remove Unit("{who}", "{self.run}")',
                f'Create Unit("{who}", "{self.forms[0]}", 1, "{where}")', f'Set Resources("{who}", Set To, 0, gas)']

    def build(self):
        for step in (self.setup, self.bodies, self.doors, self.borrow, self.sides, self.contact, self.zombies,
                     self.notices, self.ending, self.clock, self.hunt):
            step()
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    # -- 처음 --------------------------------------------------------
    def setup(self):
        self.add(HUMANS, [], [
            put(ME, "here", "Set To", 1), put(FOE, "people", "Add", 1), put(ME, "role", "Set To", 1),
            put(ME, "seen", "Set To", 99), *[f'Set Alliance Status("{h}", Ally)' for h in [*HUMANS, PROPS]],
            f'Set Alliance Status("{FOE}", Enemy)', f'Set Resources("{ME}", Set To, 0, ore)',
            f'Set Resources("{ME}", Set To, 0, gas)', f'Set Countdown Timer(Set To, {timer(self.D.n["scatter"])})',
            f'Set Mission Objectives("{rich(self.t["objectives"], **self.values)}")',
            f'Leader Board Control("{plain(self.t["leaderboard"])}", "{self.run}")',
            "Leaderboard Computer Players(disabled)", self.say("start")], keep=False)
        self.add(HUMANS, ["Elapsed Time(At least, 9)"], [self.say("hide")], keep=False)
        self.add(PROPS, [], [f'Set Alliance Status("{h}", Ally)' for h in [*HUMANS, FOE]], keep=False)
        self.add(FOE, [], [f'Set Alliance Status("{h}", Enemy)' for h in [*HUMANS, PROPS]], keep=False)
        for h in HUMANS:
            self.add(FOE, ["Elapsed Time(At least, 4)", is_(h, "here", "Exactly", 0)],
                     [f'Remove Unit("{h}", "Any unit")'], keep=False)
        # 나간 사람의 유닛은 P12 로 넘어간다. 빌린 유닛은 돌려놓고 나머지는 치운다.
        self.add(FOE, [self.has("Player 12", "Any unit")], [*self.give_back("Player 12"),
                 *[f'Remove Unit("Player 12", "{u}")' for u in [self.run, *self.forms]]])

    # -- 몸을 따라다니는 로케이션 --------------------------------------
    def bodies(self):
        for i, h in enumerate(HUMANS, 1):
            self.add(h, [self.has(h, self.run)],
                     [f'Move Location("{h}", "{self.run}", "Anywhere", "{w} {i}")' for w in ("body", "reach")])
            for f in self.forms:
                self.add(h, [self.has(h, f)], [f'Move Location("{h}", "{f}", "Anywhere", "body {i}")'])

    # -- 순간이동 문: 누구나 지난다. 컴퓨터 술래도 같은 문을 쓴다 -----------
    def doors(self):
        for i, s in enumerate(self.D.sides):
            there = [self.play("door")]
            go = f'Move Unit("{ME}", "Men", All, "door {i}", "exit {i ^ 1}")'
            here = f'Bring("{ME}", "Men", "door {i}", At least, 1)'
            far = self.D.sides[i ^ 1]["say"]          # 구역을 건너는 문은 화면을 옮기고 어디인지 알려 준다
            if far:
                there += [f'Center View("exit {i ^ 1}")', 'Display Text Message(Always Display, "%s")' % rich(far)]
            self.add(HUMANS, [here], [go, *there])
            self.add(FOE, [here], [go])

    # -- 빌려서 막기: 곁에 있는 동안만 내 유닛이고, 떨어지면 그 자리에 남는다 ----
    def borrow(self):
        for i, h in enumerate(HUMANS, 1):
            near = f'Bring("{PROPS}", "Men", "reach {i}", At least, 1)'
            self.add(h, [is_(h, "role", "Exactly", 1), self.has(h, self.run), near], [self.say("borrow")], keep=False)
            self.add(h, [is_(h, "role", "Exactly", 1), self.has(h, self.run), near],
                     [f'Give Units to Player("{PROPS}", "{h}", "Men", All, "reach {i}")'])
            for b in self.D.blockers:
                self.add(h, [self.has(h, b["unit"]), f'Bring("{h}", "{b["unit"]}", "reach {i}", Exactly, 0)'],
                         [f'Give Units to Player("{h}", "{PROPS}", "{b["unit"]}", All, "Anywhere")'])

    # -- 편. 시야는 누구와도 나누지 않는다 ---------------------------------
    def sides(self):
        for h in HUMANS:
            others = [x for x in HUMANS if x != h]
            for mine, theirs in ((1, 2), (2, 1), (2, 2)):
                self.add(others, [is_(ME, "role", "Exactly", mine), is_(h, "role", "Exactly", theirs)],
                         [f'Set Alliance Status("{h}", {"Ally" if mine == theirs else "Enemy"})'], keep=False)
        self.add(HUMANS, [is_(ME, "role", "Exactly", 2)], [f'Set Alliance Status("{PROPS}", Enemy)'], keep=False)
        # 죽은 술래는 구경한다.
        self.add(HUMANS, [is_(ME, "role", "Exactly", 3)],
                 [*[f'Run AI Script("+Vi{i}")' for i in range(len(HUMANS))], self.say("zombie_dead")], keep=False)

    # -- 닿으면 그 자리에서 술래가 된다 -----------------------------------
    def contact(self):
        self.add(HUMANS, [is_(ME, "safe", "At least", 1)], [put(ME, "safe", "Subtract", 1)])
        for i, h in enumerate(HUMANS, 1):
            others = [o for o in HUMANS if o != h]
            runner = [self.phase(PLAY), is_(h, "role", "Exactly", 1), self.has(h, self.run), is_(h, "safe", "Exactly", 0)]
            # 갓 감염된 사람이 곁의 대원까지 같은 순간에 옮기면 모인 채로 놀이가 끝난다. 1초 틈을 준다.
            gap = [put(x, "safe", "Set To", cycles(1)) for x in others]
            for o in others:
                self.add(h, [*runner, is_(o, "role", "Exactly", 2), f'Bring("{o}", "Men", "body {i}", At least, 1)'],
                         [*self.infect(h, f"body {i}"), *gap, f'Set Resources("{o}", Add, 1, gas)',
                          put(o, "tell", "Set To", 1), self.say("caught"), self.play("caught")])
            self.add(h, [*runner, f'Bring("{FOE}", "Men", "body {i}", At least, 1)'],
                     [*self.infect(h, f"body {i}"), self.say("caught"), self.play("caught")])
            # 다른 까닭으로 죽은 대원은 시작 자리에서 술래로 돌아온다.
            self.add(h, [self.phase(PLAY), is_(h, "role", "Exactly", 1), self.has(h, self.run, "Exactly", 0)],
                     [*self.infect(h, "start"), 'Center View("start")', self.say("caught")])

    # -- 술래: 잡은 수가 차면 진화한다. 총에 맞아 죽으면 끝이다 -----------------
    def zombies(self):
        me2 = is_(ME, "role", "Exactly", 2)
        self.add(HUMANS, [is_(ME, "tell", "Exactly", 1)], [put(ME, "tell", "Set To", 0), self.say("got"), self.play("got")])
        for i, h in enumerate(HUMANS, 1):
            for k, f in enumerate(self.D.forms[1:], 1):
                self.add(h, [is_(h, "role", "Exactly", 2), is_(h, "form", "At most", k - 1), self.has(h, "Men"),
                             f'Accumulate("{h}", At least, {f["catches"]}, gas)'],
                         [put(h, "form", "Set To", k), *[f'Remove Unit("{h}", "{u}")' for u in self.forms],
                          f'Create Unit("{h}", "{f["unit"]}", 1, "body {i}")',
                          'Display Text Message(Always Display, "%s")' % rich(f["say"]), self.play("evolve")])
        self.add(HUMANS, [me2, self.phase(PLAY), self.has(ME, "Men", "Exactly", 0)], [put(ME, "role", "Set To", 3)])

    # -- 알림 --------------------------------------------------------
    def notices(self):
        # 갓 뽑히거나 감염된 사람은 fresh 가 남아 있는 동안 남은 대원 수를 듣지 않는다.
        self.add(HUMANS, [is_(ME, "fresh", "At least", 1)], [put(ME, "fresh", "Subtract", 1)])
        self.add(HUMANS, [self.phase(PLAY), is_(ME, "role", "Exactly", 1)], [self.say("go"), self.play("go")], keep=False)
        for n in range(1, len(HUMANS)):
            key, more = ("last_one", {}) if n == 1 else ("left", {"수": n})
            self.add(HUMANS, [self.phase(PLAY), is_(FOE, "people", "At least", 2), is_(FOE, "draw", "Exactly", 0),
                              is_(FOE, "crew", "Exactly", n), is_(ME, "seen", "At least", n + 1), is_(ME, "fresh", "Exactly", 0)],
                     [put(ME, "seen", "Set To", n), self.say(key, **more)])
        self.add(HUMANS, [self.phase(PLAY), f"Countdown Timer(At most, {timer(60)})", "Countdown Timer(At least, 1)"],
                 [self.say("minute"), self.play("go")], keep=False)
        for k in range(1, len(self.D.d["alone"])):
            self.add(HUMANS, [self.phase(PLAY), is_(FOE, "waves", "At least", k + 1)], [self.say("more"), self.play("go")], keep=False)

    # -- 끝 ----------------------------------------------------------
    def ending(self):
        def end(conds, key, win):
            self.add(HUMANS, conds, [self.say(key), self.play("win" if win else "lose"), "Wait(4000)",
                                     "Victory()" if win else "Defeat()"], keep=False)
        role = lambda n: is_(ME, "role", "Exactly", n)
        end([self.phase(CREW_WON), role(1)], "win_time", True)
        end([self.phase(NO_ZOMBIE), role(1)], "win_kill", True)
        end([self.phase(CREW_WON), role(2)], "lose_time", False)
        for won in (CREW_WON, NO_ZOMBIE, INFECTED_WON):
            end([self.phase(won), role(3)], "lose_dead", False)
        end([self.phase(INFECTED_WON), role(2), is_(FOE, "people", "At least", 2)], "win_infected", True)
        end([self.phase(INFECTED_WON), role(2), is_(FOE, "people", "Exactly", 1)], "lose_alone", False)

    # -- 진행 (P8) ----------------------------------------------------
    def clock(self):
        head = timer(self.D.n["scatter"])
        settled = [self.phase(PLAY), f"Elapsed Time(At least, {head + 3})", is_(FOE, "draw", "Exactly", 0)]
        waves = self.D.d["alone"]
        self.add(FOE, [*settled, is_(FOE, "crew", "Exactly", 0)], [put(FOE, "phase", "Set To", INFECTED_WON), "Pause Timer()"], keep=False)
        self.add(FOE, [*settled, "Countdown Timer(At most, 0)"], [put(FOE, "phase", "Set To", CREW_WON)], keep=False)
        for people in (is_(FOE, "people", "At least", 2), is_(FOE, "waves", "At least", len(waves))):
            self.add(FOE, [*settled, is_(FOE, "foes", "Exactly", 0), people],
                     [put(FOE, "phase", "Set To", NO_ZOMBIE), "Pause Timer()"], keep=False)
        self.add(FOE, [self.phase(PREP), f"Elapsed Time(At least, {head})", is_(FOE, "people", "At least", 2)],
                 [put(FOE, "draw", "Set To", 1)], keep=False)
        self.add(FOE, [self.phase(PREP), f"Elapsed Time(At least, {head})"],
                 [put(FOE, "phase", "Set To", PLAY), f'Set Countdown Timer(Set To, {timer(self.D.n["survive"])})'], keep=False)
        # 첫 술래: 스위치 셋으로 한 명을 뽑아 서 있던 자리에서 바꾼다. 빈 자리면 다음 바퀴에 다시 뽑는다.
        waiting = [self.phase(PLAY), is_(FOE, "draw", "At least", 1)]
        self.add(FOE, waiting, [f'Set Switch("draw {b}", randomize)' for b in range(3)])
        for j, h in enumerate(HUMANS):
            gap = [put(x, "safe", "Set To", cycles(2)) for x in HUMANS if x != h]
            self.add(FOE, [*waiting, *[sw(f"draw {b}", bool(j >> b & 1)) for b in range(3)], is_(h, "role", "Exactly", 1)],
                     [put(FOE, "draw", "Set To", 0), *self.infect(h, f"body {j + 1}"), put(h, "tell", "Set To", 2), *gap])
        self.add(HUMANS, [is_(ME, "tell", "Exactly", 2)], [put(ME, "tell", "Set To", 0), self.say("picked"), self.play("caught")])
        # 혼자면 컴퓨터가 술래를 맡는다. 사람이 alone_upto 명까지면 뒤쪽 컴퓨터 술래가 나와 거든다.
        self.add(FOE, [self.phase(PLAY), is_(FOE, "people", "At least", 2)], [put(FOE, "waves", "Set To", 1)], keep=False)
        for k, w in enumerate(waves):
            self.add(FOE, [self.phase(PLAY), is_(FOE, "people", "At most", self.D.d["alone_upto"] if k else 1), is_(FOE, "waves", "Exactly", k), f"Elapsed Time(At least, {head + timer(w['at'])})"],
                     [put(FOE, "waves", "Set To", k + 1), f'Create Unit("{FOE}", "{self.forms[w["form"]]}", 1, "nest")',
                      put(FOE, f"think{w['form']}", "Set To", cycles(99))], keep=False)
        # 남은 대원과 술래를 바퀴마다 다시 센다. 뽑은 뒤에 세야 알림의 수가 맞는다.
        self.add(FOE, [], [put(FOE, "crew", "Set To", 0), put(FOE, "foes", "Set To", 0)])
        for h in HUMANS:
            self.add(FOE, [is_(h, "role", "Exactly", 1), self.has(h, self.run)], [put(FOE, "crew", "Add", 1)])
            self.add(FOE, [is_(h, "role", "Exactly", 2), self.has(h, "Men")], [put(FOE, "foes", "Add", 1)])
        self.add(FOE, [self.has(FOE, "Men")], [put(FOE, "foes", "Add", 1)])

    # -- 컴퓨터 술래. 유닛 종류가 서로 달라 하나씩 따로 시킬 수 있다 --------------
    def hunt(self):
        D, solo = self.D, [self.phase(PLAY), is_(FOE, "people", "At most", self.D.d["alone_upto"])]
        ai, cells = D.d["hunter"], range(len(D.cells))
        due = is_(FOE, "beat", "At least", cycles(0.5))
        order = lambda f, where, to, how="move": f'Order("{FOE}", "{f}", "{where}", "{to}", {how})'
        self.add(FOE, solo, [put(FOE, "beat", "Add", 1), put(FOE, "prey", "Set To", 0),
                             f'Move Location("Force 1", "{self.run}", "Anywhere", "prey")'])
        for c in cells:
            self.add(FOE, [*solo, f'Bring("Force 1", "{self.run}", "cell {c}", At least, 1)'], [put(FOE, "prey", "Set To", c + 1)])
        for h, first in ((w["form"], not k) for k, w in enumerate(D.d["alone"])):
            f, v = self.forms[h], (lambda k: f"{k}{h}")
            alive = [*solo, self.has(FOE, f)]
            free = is_(FOE, v("jam"), "Exactly", 0)
            lost = is_(FOE, v("mem"), "Exactly", 0)
            for k in ("mem", "jam"):
                self.add(FOE, [*alive, is_(FOE, v(k), "At least", 1)], [put(FOE, v(k), "Subtract", 1)])
            self.add(FOE, [*alive, lost], [put(FOE, v("think"), "Add", 1)])
            for c in cells:                       # 갈 방에 다 왔으면 네 배 빨리 다음 방을 고른다. 멍하니 서 있지 않게 한다
                self.add(FOE, [*alive, lost, is_(FOE, v("goal"), "Exactly", c + 1),
                               f'Bring("{FOE}", "{f}", "spot {c}", At least, 1)'], [put(FOE, v("think"), "Add", 3)])
            # 같은 방에 있으면 본 것이다. 처음 술래는 본 뒤 remember 초 동안 문을 넘어가도 쫓는다.
            # 뒤에 나온 술래는 놓치면 바로 다른 방으로 돈다. 둘이 한 줄로 쫓으면 같은 길만 돌아도 안 잡힌다.
            for c in cells:
                prey = is_(FOE, "prey", "Exactly", c + 1)
                for b in cells:
                    if D.room_of[b] == D.room_of[c]:
                        self.add(FOE, [*alive, prey, f'Bring("{FOE}", "{f}", "cell {b}", At least, 1)'],
                                 [put(FOE, v("mem"), "Set To", cycles(ai["remember"]) if first else 1),
                                  put(FOE, v("think"), "Set To", 0 if first else cycles(99))])
                self.add(FOE, [*alive, prey, is_(FOE, v("mem"), "At least", 1)], [put(FOE, v("goal"), "Set To", c + 1)])
            # 놓쳤으면 wander 초마다 아무 방이나 고른다. clue 번에 한 번은 대원이 있는 방을 고른다.
            pick = [*alive, lost, is_(FOE, v("think"), "At least", cycles(ai["wander"]))]
            self.add(FOE, pick, [put(FOE, v("clue"), "Add", 1), *[f'Set Switch("draw {b}", randomize)' for b in range(4)]])
            for n in range(16):
                self.add(FOE, [*pick, *[sw(f"draw {b}", bool(n >> b & 1)) for b in range(4)]],
                         [put(FOE, v("goal"), "Set To", n % len(D.cells) + 1)])
            for c in cells:
                self.add(FOE, [*pick, is_(FOE, v("clue"), "At least", ai["clue"]), is_(FOE, "prey", "Exactly", c + 1)],
                         [put(FOE, v("goal"), "Set To", c + 1), put(FOE, v("clue"), "Set To", 0)])
            self.add(FOE, pick, [put(FOE, v("think"), "Set To", 0)])
            # 갈 방이 정해지면 지금 있는 칸마다 다음 문으로 보낸다. 같은 방에서는 대원에게 곧장 간다.
            for t in cells:
                hops = []
                for c, nxt in D.hop[t].items():
                    side = D.links[c].get(nxt) if c != t else None
                    hops.append(order(f, f"cell {c}", f"spot {nxt}" if side is None else f"door {side}"))
                self.add(FOE, [*alive, due, free, is_(FOE, v("goal"), "Exactly", t + 1)], hops)
            for c in cells:
                near = [b for b in cells if D.room_of[b] == D.room_of[c]]
                self.add(FOE, [*alive, due, free, is_(FOE, "prey", "Exactly", c + 1)],
                         [order(f, f"cell {b}", "prey") for b in near])
            # 문 앞을 막은 유닛이 있으면 부순다. 명령을 되풀이하면 때리다 끊기므로 2초에 한 번만 시킨다.
            for i in range(len(D.sides)):
                self.add(FOE, [*alive, free, f'Bring("{FOE}", "{f}", "front {i}", At least, 1)',
                               f'Bring("{PROPS}", "Men", "mouth {i}", At least, 1)'],
                         [order(f, f"front {i}", f"mouth {i}", "attack"), put(FOE, v("jam"), "Set To", cycles(2))])
        self.add(FOE, [due], [put(FOE, "beat", "Set To", 0)])


# ------------------------------------------------------------------ 맵 조립

class Builder:
    def __init__(self, out, D):
        self.D, self.t = D, D.d["text"]
        self.c = Cli(out)
        self.w, self.h = D.size
        self.ground = D.d["ground"]
        self.blank(self.c, self.ground["wall"])
        self.stats = {v["name"]: v for v in json.loads(self.c.run("unit-stats", self.c.install, "--json")).values()}

    def blank(self, c, terrain):
        c.run("new", c.path, str(self.w), str(self.h), str(self.ground["tileset"]), "--install", c.install, "--terrain", str(terrain))

    def terrain(self):
        """벽으로 덮인 맵에 방을 파고, 문마다 한 칸 너비 두 칸 깊이의 홈을 만든다."""
        g = self.ground
        strokes = lambda rects, kind: [(x, y, kind, 1) for a, b, w, h in rects for y in range(b, b + h)
                                       for x in range(a - a % 2, a + w, 2) if (x // 2 + y) % 2 == 0]
        self.c.isom_batch(strokes(self.D.cells, g["floor"]))
        for p in g.get("patches", []):
            self.c.isom_batch(strokes([p["rect"]], p["terrain"]))
        # 문: 바닥 두 칸을 못 걷는 벽 조각(block)이 ㄷ자로 두른다. 문은 다른 바닥(mat)이라 눈에 띈다.
        mat = self.sample(g["mat"])
        block = int(g["block"], 16) if g.get("block") else self.sample(g["wall"])
        for s in self.D.sides:
            (dx, dy), (x, y) = s["wall"], s["in"]
            for deep in (-1, 0, 1):               # 나오는 칸, 들어가는 칸, 그 뒤 벽
                for wide in (-1, 0, 1):
                    tx, ty = x + dx * deep + dy * wide, y + dy * deep + dx * wide
                    if 0 <= tx < self.w and 0 <= ty < self.h:
                        self.c.paste_tiles(tx, ty, [[mat if wide == 0 and deep <= 0 else block]])

    def sample(self, terrain):
        """그 지형으로 깐 땅의 타일 하나."""
        with tempfile.TemporaryDirectory() as tmp:
            c = Cli(os.path.join(tmp, "one.scx"))
            self.blank(c, terrain)
            return c.tiles(10, 10, 1, 1)[0][0]

    def put(self, unit, at, owner):
        spot = self.c.nearest_legal(unit, at[0], at[1], self.w, self.h)
        if spot != tuple(at):
            raise Refused(f"{unit} 을 {tuple(at)} 에 놓을 수 없습니다. 가까운 빈 자리는 {spot} 입니다.")
        st = self.stats[unit]
        self.c.place(unit, at[0], at[1], owner, 16 if st["place_w"] % 2 else 0, 16 if st["place_h"] % 2 else 0)

    def area(self, name, x, y, w, h):
        """왼쪽 위 (x, y) 에서 w x h 타일. 소수도 된다."""
        box = [x, y, x + w, y + h]
        top = [self.w, self.h] * 2
        self.c.edit("location", "add", self.c.path, *(str(int(min(max(v, 0), m) * 32)) for v, m in zip(box, top)), "--name", name)

    def around(self, name, at, size):
        self.area(name, at[0] + .5 - size / 2, at[1] + .5 - size / 2, size, size)

    def settings(self):
        c, t = self.c, self.t
        c.set_map_name(plain(t["title"]), plain(t["description"]))
        for n in range(1, 9):
            c.edit("player", "set", c.path, str(n), "--race", "저그" if n == 8 else "테란",
                   "--slot", "열림" if n <= len(HUMANS) else "컴퓨터", "--force", "2" if n == 8 else "1")
        for n, key in ((1, "crew"), (2, "infected")):
            c.edit("force", "set", c.path, str(n), "--name", plain(t[key]), "--allied-victory", "off",
                   "--shared-vision", "off", "--random-allies", "off", "--randomize-start", "off")

    def abilities(self):
        c, D = self.c, self.D
        base = ["--uses-default", "none", "--buildable", "none"]
        cost = ["--shields", "0", "--minerals", "0", "--gas", "0", "--build-time", "1"]
        for spec, name in [(D.runner, D.runner["name"]), *[(f, f["name"]) for f in D.forms], *[(b, b["name"]) for b in D.blockers]]:
            c.edit("unitdef", "set", c.path, spec["unit"], "--default", "off", "--hp", str(spec["hp"]),
                   "--armor", str(spec.get("armor", 0)), "--name", plain(name), *cost, *base)
        for s in D.d.get("scenery", []):
            c.edit("unitdef", "set", c.path, s["unit"], "--name", plain(s["name"]), *base)
        c.run("unitdef", "sync-weapons", c.path, c.install, "--in-place")
        for tech in range(44):
            c.edit("tech", "set", c.path, str(tech), "--uses-default", "none", "--available", "none", "--researched", "none")

    def objects(self):
        d = self.D.d
        for i, at in enumerate(d["starts"]):
            self.c.place("Start Location", *at, i + 1)
            self.put(self.D.runner["unit"], at, i + 1)
        self.c.place("Start Location", *d["starts"][0], 7)
        self.c.place("Start Location", *d["nest"], 8)
        for s in d.get("scenery", []):            # 지을 수 없는 바닥이면 건물 밑만 평평한 바닥으로 바꾼다
            self.c.stamp_footprint(s["unit"], *s["at"])
            self.put(s["unit"], s["at"], 7)
        for p in d["props"]:
            self.put(p["unit"], p["at"], 7)
        still = {s["unit"] for s in d.get("scenery", [])}
        for unit in self.c.units():
            if unit["type_name"] in still:
                self.c.edit("unit", "set", self.c.path, str(unit["index"]), "--invincible", "on")

    def locations(self):
        D = self.D
        for i, at in enumerate(D.d["starts"], 1):
            self.around(f"body {i}", at, 2)
            self.around(f"reach {i}", at, 3)
        self.around("start", D.d["starts"][0], 3)
        self.around("nest", D.d["nest"], 3)
        self.around("prey", D.d["starts"][0], 1)
        for c, (x, y, w, h) in enumerate(D.cells):
            self.area(f"cell {c}", x - 1, y - 1, w + 2, h + 2)
            self.around(f"spot {c}", D.middle(c), 2)
        for i, s in enumerate(D.sides):
            self.area(f"door {i}", *s["in"], 1, 1)
            self.area(f"exit {i}", *s["out"], 1, 1)
            self.area(f"mouth {i}", *s["mouth"], 1, 1)
            self.around(f"front {i}", s["mouth"], 3)

    def extra(self, path):
        with open(path, encoding="utf-8") as f:
            more = json.load(f)
        for loc in more.get("locations", []):
            self.area(loc["name"], *loc["rect"])
        for unit in more.get("units", []):
            self.put(unit["type"], unit["at"], unit["owner"])

    # -- 걷기 표 -------------------------------------------------------
    def walk(self):
        grid = scmap.walk_grid(self.c, self.ground["tileset"], 0, 0, self.w, self.h)
        for s in self.D.d.get("scenery", []):
            st = self.stats[s["unit"]]
            for tx, ty in scmap.footprint_cells(*s["at"], st["place_w"], st["place_h"]):
                for my in range(ty * 4, ty * 4 + 4):
                    grid[my][tx * 4:tx * 4 + 4] = [0] * 4
        return grid

    def reach(self, grid, at, shut=()):
        """타일 at 에서 문을 쓰지 않고 걸어 닿는 타일. shut 은 막아 둔 타일이다."""
        w, h, shut = self.w * 4, self.h * 4, set(shut)
        ok = lambda x, y: 0 <= x < w and 0 <= y < h and grid[y][x] and (x // 4, y // 4) not in shut
        first = (at[0] * 4 + 2, at[1] * 4 + 2)
        seen = {first} if ok(*first) else set()
        queue = list(seen)
        while queue:
            x, y = queue.pop()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q not in seen and ok(*q):
                    seen.add(q)
                    queue.append(q)
        return collections.Counter((x // 4, y // 4) for x, y in seen)

    def ground_problems(self, grid):
        """지형을 실제로 만들어 봐야 아는 문제."""
        D, bad = self.D, []
        name = lambda c: D.d["rooms"][D.room_of[c]]["name"]
        inside = []
        for c in range(len(D.cells)):
            got = self.reach(grid, D.middle(c))
            inside.append(got)
            if len(got) < 20:
                bad.append(f"'{name(c)}' 한가운데 {D.middle(c)} 가 막혔습니다. 벽 사이가 좁거나 건물이 있습니다.")
        for a in range(len(D.cells)):
            for b in range(a):
                joined = D.middle(b) in inside[a]
                same = D.room_of[a] == D.room_of[b]
                if same and not joined:
                    bad.append(f"'{name(a)}' 의 네모 둘이 이어지지 않습니다. 서로 세 칸 이상 맞닿게 하세요.")
                if joined and not same:
                    bad.append(f"'{name(a)}' 와 '{name(b)}' 사이 벽이 뚫렸습니다. 네 칸 이상 떼세요.")
        for i, s in enumerate(D.sides):
            here = f"{s['door']}번 문 {s['end']} 쪽('{name(s['cell'])}')"
            if s["mouth"] not in inside[s["cell"]]:
                bad.append(f"{here} 앞 {s['mouth']} 까지 걸어갈 수 없습니다.")
                continue
            nook = self.reach(grid, s["out"], [s["mouth"]])
            if s["in"] not in nook:
                bad.append(f"{here} 안쪽 {s['in']} 까지 걸어갈 수 없습니다.")
            elif len(nook) > 4:
                bad.append(f"{here} 를 막아도 옆으로 샙니다. 방 안쪽이나 바깥쪽으로 한 칸 옮기세요.")
        walkable = sum(map(sum, grid)) / (self.w * self.h * 16)
        if walkable < 0.34:
            bad.append(f"걸을 수 있는 땅이 {walkable:.0%} 입니다. 34% 아래면 게임이 튕길 수 있습니다. 방을 키우거나 맵을 줄이세요.")
        floor = sum(w * h for _x, _y, w, h in D.cells)
        if floor < 0.25 * self.w * self.h:
            bad.append(f"방이 맵의 {floor / self.w / self.h:.0%} 뿐입니다. 25% 이상이 되게 하세요.")
        for p in D.d["props"]:
            if D.cell_at(p["at"]) is not None and tuple(p["at"]) not in inside[D.cell_at(p["at"])]:
                bad.append(f"{p['unit']} {p['at']} 에 걸어갈 수 없습니다.")
        return bad

    # -- 트리거와 마무리 -------------------------------------------------
    def script(self, extra=()):
        script = Script(self.D)
        text = script.build()
        for path in extra:
            with open(path, encoding="utf-8") as f:
                text += SEP + tokens(f.read().strip(), self.D)
        for i, name in enumerate(dict.fromkeys(re.findall(r'(?:Set )?Switch\("([^"]+)"', text)), 1):
            self.c.edit("switch", "name", self.c.path, str(i), name)
        self.c.apply_triggers(text)
        acts = [f'Mission Objectives("{rich(self.t["objectives"], **script.values)}")', f'Show Portrait("{self.D.runner["unit"]}", 0)']
        for line in self.t["briefing"]:
            acts += [f'Text Message("{rich(line, **script.values)}", 6000)', "Wait(6000)"]
        self.c.apply_briefing('Briefing("All players"){\n' + "".join(f"\t{a};\n" for a in acts) + "}")
        return text

    def damage(self):
        """무기 피해를 적는다. CLI 에 이 명령이 없어 CHK 의 UNIx 를 고쳐 다시 싼다."""
        D, hits = self.D, {self.stats[self.D.runner["unit"]]["ground_weapon"]: self.D.runner["damage"]}
        for f in D.forms:
            hits[self.stats[f["unit"]]["ground_weapon"]] = f["damage"]
        for b in D.blockers:                          # 막는 유닛은 때리지 못한다. 포탑이 따로인 유닛은 포탑 무기도 본다
            row = self.stats[b["unit"]]
            by_id = json.loads(self.c.run("unit-stats", self.c.install, "--json"))
            for part in (row, by_id.get(str(row["subunit1"]), {})):
                for kind in ("ground_weapon", "air_weapon"):
                    if part.get(kind, 130) < 130:
                        hits.setdefault(part[kind], 0)
        with tempfile.TemporaryDirectory() as tmp:
            chk, new = os.path.join(tmp, "a.chk"), os.path.join(tmp, "a.scx")
            self.c.run("chk", self.c.path, chk)
            raw = bytearray(open(chk, "rb").read())
            pos = 0
            while pos + 8 <= len(raw):
                size = struct.unpack_from("<i", raw, pos + 4)[0]
                if raw[pos:pos + 4] == b"UNIx":
                    for weapon, amount in hits.items():
                        struct.pack_into("<H", raw, pos + 8 + 3648 + 2 * weapon, amount)
                        struct.pack_into("<H", raw, pos + 8 + 3648 + 260 + 2 * weapon, 0)
                pos += 8 + size
            with open(chk, "wb") as f:
                f.write(raw)
            self.c.run("roundtrip", chk, new)
            shutil.copyfile(new, self.c.path)


# ------------------------------------------------------------------ 옵션

def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def configure(args):
    data = read(args.design)
    for key in ("survive", "scatter"):
        if getattr(args, key) is not None:
            data["numbers"][key] = getattr(args, key)
    if args.text:
        data["text"] = read(args.text)
    for pair in args.unit or []:
        role, _, unit = pair.partition("=")
        spots = {"runner": data["runner"], **{f"form{i}": f for i, f in enumerate(data["forms"])},
                 **{f"blocker{i}": b for i, b in enumerate(data["blockers"])}}
        if role not in spots or not unit:
            raise Refused(f"--unit 역할=유닛 으로 적습니다. 역할: {', '.join(spots)}")
        old = spots[role]["unit"]
        spots[role]["unit"] = unit
        for p in data["props"]:
            if role.startswith("blocker") and p["unit"] == old:
                p["unit"] = unit
    return Design(data)


def parser():
    ap = argparse.ArgumentParser(description="감염 술래잡기 맵을 설계 파일로 만든다")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--design", help="설계 JSON. 쓰는 법은 NOTES.md '새 맵을 설계하는 순서'")
    ap.add_argument("--check", action="store_true", help="맵을 내보내지 않고 검사만 한다")
    ap.add_argument("--survive", type=int, help="버티는 시간(실제 초)")
    ap.add_argument("--scatter", type=int, help="첫 술래가 정해지기 전 흩어지는 시간(초)")
    ap.add_argument("--unit", action="append", metavar="역할=유닛", help="runner, form0.., blocker0.. 의 유닛 바꾸기")
    ap.add_argument("--text", help="설계의 text 대신 쓸 JSON")
    ap.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일. 여러 번 쓴다")
    ap.add_argument("--extra-objects", action="append", default=[], help="더 놓을 로케이션과 유닛 JSON. 여러 번 쓴다")
    ap.add_argument("--dump-triggers", help="트리거 글을 따로 남길 파일")
    return ap


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 아래를 정해 JSON 으로 적고 --design 으로 주세요.
  1. 컨셉 한 문장        concept
  2. 크기와 지형         size, ground(tileset, wall, floor, mat, patches)
  3. 방과 문의 짜임      rooms, doors, starts, nest
  4. 막을 유닛           blockers, props, scenery
  5. 대원과 진화 단계    runner, forms
  6. 시간과 혼자일 때    numbers, alone, hunter
  7. 글과 소리           text, sounds
examples/ 는 보고 배우는 것이지 기본값이 아닙니다. 구도와 수치를 베끼지 말고 새로 정하세요."""


def make(args):
    if not args.design:
        raise Refused(GUIDE)
    if not args.out and not args.check:
        raise Refused("내보낼 맵 경로를 적거나 --check 를 쓰세요.")
    try:
        D = configure(args)
    except KeyError as e:
        raise Refused(f"설계에 {e} 칸이 없습니다. NOTES.md '새 맵을 설계하는 순서' 를 보세요.") from e
    bad = plan_problems(D)
    if bad:
        raise Refused("\n".join(bad))
    with tempfile.TemporaryDirectory() as tmp:
        b = Builder(os.path.join(tmp, "map.scx"), D)
        b.terrain()
        grid = b.walk()
        bad = b.ground_problems(grid)
        if bad:
            raise Refused("\n".join(bad))
        for step in (b.settings, b.abilities, b.objects, b.locations):
            step()
        import simulate
        report, bad = simulate.judge(D, grid)
        print(report)
        if bad:
            raise Refused("\n".join(bad))
        if args.check:
            return print("설계가 기준을 모두 넘었습니다.")
        for path in args.extra_objects:
            b.extra(path)
        text = b.script(args.extra_triggers)
        b.damage()
        if args.dump_triggers:
            with open(args.dump_triggers, "w", encoding="utf-8") as f:
                f.write(text)
        if not b.c.roundtrip():
            raise SystemExit("저장본을 다시 열었더니 달라졌습니다.")
        info = b.c.info()
        shutil.copyfile(b.c.path, args.out)
    print(f"{args.out}: {info['width']}x{info['height']}, 트리거 {info['triggers']}개, 유닛 {info['units']}개, "
          f"방 {len(D.d['rooms'])}곳, 문 {len(D.d['doors'])}쌍")


def main(argv=None):
    make(parser().parse_args(argv))


if __name__ == "__main__":
    try:
        main()
    except (Refused, CliError) as e:
        sys.exit(str(e))
