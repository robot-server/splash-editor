#!/usr/bin/env python3
"""감염 술래잡기의 골격. 설계 파일을 받아 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx [옵션]
    python3 recipe.py --design 설계.json --check               # 맵을 내보내지 않고 검사만
    python3 recipe.py --design 설계.json out.scx --keep-refused  # 거절돼도 눈으로 볼 맵을 남긴다

골격에 있는 것: 감염·진화·순간이동 문·빌려서 막는 유닛·혼자일 때 컴퓨터 술래를 움직이는 트리거와 검사.
설계에서 오는 것: 지형, 방과 문의 자리, 유닛, 수치, 글. 무엇을 어떤 차례로 정하는지는 NOTES.md 에 있다.
기준에 못 미치는 설계는 까닭을 말하고 맵을 내보내지 않는다. EUD 는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import collections
import difflib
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
import spawn_spots  # noqa: E402
import unit_facts  # noqa: E402
from scmap import Cli, CliError  # noqa: E402

TIMER_UNIT = scmap.GAME_TIME_UNIT      # Countdown·Elapsed 한 단위의 실제 초
CYCLES = 12                            # 하이퍼 트리거에서 1초에 도는 횟수
HUMANS = [f"Player {n}" for n in range(1, 7)]
PROPS, FOE, ME = "Player 7", "Player 8", "Current Player"
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "회색": 5, "빨강": 6, "초록": 7}     # 게임 안에서 보이는 색
SEP = "\n\n//" + "-" * 65 + "//\n\n"
SIDE = {"N": (0, -1), "S": (0, 1), "W": (-1, 0), "E": (1, 0)}     # 문이 붙은 벽의 방향
PREP, PLAY, CREW_WON, INFECTED_WON, NO_ZOMBIE, ESCAPED = range(6)     # 끝은 나가는 곳이 있을 때(goal.exits)나 선택 항목 vaccine 을 켰을 때만
CREW, INFECTED, DEAD, OUT, DOWN = 1, 2, 3, 4, 5                                  # 사람마다의 role. 빠져나간 대원은 OUT, 잡히면 빠지는 놀이에서 총에 맞아 죽은 술래는 DOWN
PER = 3                                # 사용자가 정한 비율: 대원 셋에 술래 하나
FORMS = 3                              # 진화 단계 수의 한계. 컴퓨터 술래도 단계마다 하나씩이라 변수 칸이 셋이다

# 죽음 수를 변수로 쓰는 칸. 모두 맵에 나오지 않는 유닛이다. 앞은 사람마다, 뒤는 P8.
VAR = {
    "here": "Disruption Web", "role": "Dark Swarm", "form": "Protoss Scarab", "safe": "Mutalisk Cocoon",
    "tell": "Overmind Cocoon", "seen": "Terran Valkyrie", "fresh": "Zerg Egg",
    "born": "Protoss Reaver",                               # 감염자로 다시 나올 차례. BORN_*
    "wait": "Zerg Defiler",                                 # rules.respawn: 되살아날 때까지 남은 바퀴
    "news": "Protoss Arbiter",                              # 선택 항목 vaccine: 새로 알릴 일
    "phase": "Dark Swarm", "people": "Disruption Web", "crew": "Terran Valkyrie", "foes": "Zerg Egg",
    "beat": "Scanner Sweep", "prey": "Protoss Scarab", "draw": "Mutalisk Cocoon", "waves": "Overmind Cocoon",
    "now": "Zerg Larva",                                    # 인원 보정: 지금 게임에 남아 있는 사람 수. 바퀴마다 다시 센다
    "coming": "Protoss Reaver",                             # 감염자로 다시 나올 사람이 있는 동안 남는 바퀴 수
    "holder": "Protoss Arbiter",                            # 선택 항목 vaccine: 든 사람의 번호. 0 이면 없다
    "gate": "Zerg Defiler", "out": "Terran Wraith",         # goal: 나가는 곳이 열렸는가, 빠져나간 대원 수
    "fixed": "Terran Dropship",                             # goal: 고친 곳의 수
    "stage": "Terran Science Vessel", "sight": "Terran Battlecruiser",      # events: 문이 여닫힌 차례, 지금 시야 규칙
    **{f"fix{k}": u for k, u in enumerate(("Tom Kazansky (Wraith)", "Magellan (Science Vessel)", "Hyperion (Battlecruiser)",
                                           "Artanis (Scout)", "Mojo (Scout)", "Danimoth (Arbiter)"))},     # goal.sites 마다 고친 바퀴
}
BORN_HERE, BORN_WAIT, BORN_START, BORN_NEST = 1, 2, 3, 4  # 잡힌 자리에 / 한 바퀴 더 기다렸다 그 자리에 / 시작 자리에 / 둥지에
# 컴퓨터 술래 하나마다: 갈 곳, 쫓는 시간, 다시 정할 때까지, 단서까지, 막힌 문을 부수는 시간, 지금 보이는가, 지금 있는 방
HUNTER = ["goal", "mem", "think", "clue", "jam", "see", "here"]
for _h, _row in enumerate((("Protoss Interceptor", "Nuclear Missile", "Lurker Egg", "Spider Mine", "Zerg Scourge", "Gantrithor (Carrier)", "Matriarch (Queen)"),
                           ("Zerg Queen", "Zerg Devourer", "Zerg Guardian", "Zerg Overlord", "Zerg Mutalisk", "Kukulza (Mutalisk)", "Yggdrasill (Overlord)"),
                           ("Protoss Scout", "Protoss Shuttle", "Protoss Observer", "Protoss Corsair", "Protoss Carrier", "Kukulza (Guardian)", "Norad II (Battlecruiser)"))):
    VAR.update({f"{k}{_h}": u for k, u in zip(HUNTER, _row)})

# 설계에 나온 유닛이 위의 변수 칸과 겹치면 대신 쓰는 것. 이 맵에 나올 일이 없는 건물이다
SPARE = ("Terran Nuclear Silo", "Terran Physics Lab", "Terran Covert Ops", "Zerg Hive", "Zerg Lair", "Zerg Greater Spire", "Zerg Defiler Mound", "Zerg Nydus Canal",
         "Protoss Fleet Beacon", "Protoss Observatory", "Protoss Templar Archives", "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Terran Science Facility")

# 먼저 권하는 유닛: (이동 속도 픽셀/프레임, 한 대에 걸리는 프레임, 사거리 픽셀, 몸이 한 칸에 들어가는가).
# 속도는 널리 알려진 값이고 나머지는 설치본에서 읽었다(test_recipe.py 가 설치본과 견준다).
# 여기 없는 유닛도 된다. 값은 fact() 가 공용 표(scripts/unit_facts.py)에서 가져오고, 그 역할을 할 수 있는지는 unfit() 이 잰다.
FACTS = {
    "Terran Marine": (4.0, 15, 128, True), "Jim Raynor (Marine)": (4.0, 15, 160, True), "Terran Ghost": (4.0, 22, 224, True),
    "Sarah Kerrigan (Ghost)": (4.0, 22, 192, True), "Samir Duran (Ghost)": (4.0, 22, 192, True), "Alexei Stukov (Ghost)": (4.0, 22, 192, True),
    "Infested Duran": (4.0, 22, 192, True), "Zerg Hydralisk": (3.66, 15, 128, True), "Hunter Killer (Hydralisk)": (5.49, 15, 160, True),
    "Terran Civilian": (4.0, 0, 0, True),
    "Protoss Zealot": (4.0, 11, 15, True), "Fenix (Zealot)": (6.0, 11, 15, True), "Infested Kerrigan (Infested Terran)": (4.0, 15, 15, True),
    "Zerg Zergling": (5.49, 8, 15, True), "Devouring One (Zergling)": (5.49, 4, 15, True),
    "Terran Firebat": (4.0, 7, 32, True), "Gui Montag (Firebat)": (4.0, 7, 32, True),
    "Zerg Ultralisk": (5.12, 15, 25, False), "Torrasque (Ultralisk)": (5.12, 15, 25, False),
    "Terran Siege Tank (Tank Mode)": (4.0, 0, 0, True), "Edmund Duke (Tank Mode)": (4.0, 0, 0, True), "Terran Goliath": (4.57, 0, 0, True),
    "Alan Schezar (Goliath)": (4.57, 0, 0, True), "Terran Vulture": (6.4, 30, 160, True), "Jim Raynor (Vulture)": (6.4, 22, 160, True),
    "Protoss Dragoon": (5.0, 30, 128, True), "Fenix (Dragoon)": (5.0, 22, 128, True), "Protoss Archon": (4.94, 20, 64, True),
}
BLOCKERS = {u: FACTS[u][0] for u in ("Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)", "Terran Goliath", "Alan Schezar (Goliath)", "Terran Vulture",
                                     "Jim Raynor (Vulture)", "Protoss Dragoon", "Fenix (Dragoon)", "Protoss Archon", "Zerg Ultralisk", "Torrasque (Ultralisk)")}
RUNNERS = {u: (v[0], v[1], v[2] // 32) for u, v in FACTS.items() if u == "Terran Civilian" or v[2] > 64 and u not in BLOCKERS}
ZOMBIES = {u: v[0] for u, v in FACTS.items() if 0 < v[2] <= 32}
# 선택 항목 vaccine 의 물건과 출구. 줍는 물건은 Men 이 아니라 빌리기와 닿음에 안 걸리고, 비콘은 길을 막지 않는다.
# 가스통과 미네랄 조각은 Create Unit 으로 안 나온다(units.dat 의 staredit_avail 에 2 가 없다)
ITEMS = ("Khalis Crystal", "Uraj Crystal", "Khaydarin Crystal", "Young Chrysalis", "Psi Emitter", "Data Disc")
EXITS = tuple(f"{race} {kind}Beacon" for kind in ("", "Flag ") for race in ("Terran", "Zerg", "Protoss"))
# 선택 항목 eud_rush: 감염자마다 flingy.dat 번호와, 타고난 속도 업그레이드가 속도에 곱하는 배수. 표는 번호마다 하나라 번호가 같은 유닛은 함께 바뀐다
FLINGY = {"Zerg Ultralisk": (14, 1.0), "Torrasque (Ultralisk)": (14, 1.0), "Devouring One (Zergling)": (15, 1.0), "Terran Firebat": (73, 1.0),
          "Gui Montag (Firebat)": (73, 1.0), "Protoss Zealot": (49, 1.0), "Infested Kerrigan (Infested Terran)": (9, 1.0), "Zerg Zergling": (15, 1.0), "Fenix (Zealot)": (49, 1.5)}
FLINGY_DAT = {"movementControl": (0x006C9858, 1), "haltDistance": (0x006C9930, 4), "acceleration": (0x006C9C78, 2), "topSpeed": (0x006C9EF8, 4)}
PAD = (3, 2)                           # 비콘이 차지하는 타일
# 타일로 까는 방의 벽 그림: 타일셋마다 (앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽) 타일 그룹. zombie-survival/rooms.py 와 같다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
SIZES = (64, 96, 128, 192, 256)        # docs/limits.md 의 표준 크기
PLACES = 254                           # 새 로케이션을 만들 수 있는 수. Anywhere 는 뺀다

# 고르는 칸. 왼쪽이 설계에 적는 말이다
DIFFICULTY = {"쉬움": (0.55, 0.88), "보통": (0.35, 0.68), "어려움": (0.15, 0.48), "아주 어려움": (0.03, 0.28)}      # 정한 인원일 때 대원이 이길 비율
SIGHT = ["none", "crew", "infected", "both"]
DOES = {"say": (), "props": ("props",), "close": ("doors",), "open": ("doors",), "reveal": (), "vision": ("vision",), "hunter": ("form",)}
# 설계 파일의 모양. 이름 뒤 ? 는 빼도 되는 칸이다. NOTES.md '설계 파일 형식' 표와 같아야 한다(테스트가 본다).
DOOR = {"at": "자리", "wall": "방향", "say?": "글"}
MESSAGES = ["start", "hide", "go", "picked", "caught", "got", "borrow", "left", "last_one", "minute", "zombie_dead",
            "more", "win_time", "win_kill", "win_infected", "lose_time", "lose_alone", "lose_dead"]
GOAL_TEXT = ["fixing", "fixed", "open", "hunt", "out", "win", "late", "lose"]
VACCINE_TEXT = ["objectives", "briefing", "appear", "hunt", "mine", "taken", "lost", "win_escape", "lose_escape"]
SOUNDS = ["door", "caught", "got", "evolve", "go", "win", "lose"]
PADS = {"unit": "글", "name": "글", "at": ["자리"]}
SHAPE = {
    "options?": {"vaccine?": {"unit": "글", "name": "글", "spots": ["자리"], "exit": {**PADS, "back?": "자리", "open?": "참거짓"},
                              "appear?": "시계", "lost?": "잃으면", "time?": "시간끝", "text": {**{k: "글" for k in VACCINE_TEXT}, "inside?": "글"}},
                 "eud_rush?": {"speeds": ["정수"], "clue?": "정수", "text": {"description": "글", "objectives": "글", "evolve": ["글"]}}},
    "bend?": {"copy?": "글", "seats?": "글"},
    "concept": "글", "size": "자리", "players": "정수", "difficulty": "난이도",
    "goal": {"kind": "목표", "sites?": PADS, "need?": "정수", "hold?": "수", "exits?": PADS, "last?": "시계", "enough?": "정수",
             "text?": {k + "?": "글" for k in GOAL_TEXT}},
    "rules": {"first": "첫술래", "per?": "정수", "caught": "잡히면", "respawn": "수", "vision": "시야", "board": "순위", "borrow?": "빌리기", "gap?": "수"},
    "events": [{"at": "시계", "do": "사건", "every?": "시계", "to?": "듣는편", "say?": "글", "props?": [{"unit": "글", "at": "자리"}],
                "doors?": ["정수"], "vision?": "시야", "form?": "정수", "people?": "정수", "instead?": "정수"}],
    "ground": {"how": "까는법", "tileset": "정수", "wall": "정수", "floor": "정수", "mat": "정수", "block?": "글",
               "patches?": [{"rect": "네모", "terrain": "정수"}]},
    "rooms": [{"name": "글", "rects": ["네모"], "cut?": "정수", "floor?": "정수", "how?": "까는법"}],
    "doors": [{"a": DOOR, "b": DOOR, "walk?": "정수", "for?": "편", "oneway?": "참거짓"}],
    "starts": ["자리"], "nest": "자리",
    "scenery?": [{"unit": "글", "at": "자리", "name": "글"}],
    "runner": {"unit": "글", "name": "글", "hp": "수", "damage": "수", "armor?": "수"},
    "forms": [{"unit": "글", "name": "글", "catches": "정수", "hp": "수", "damage": "수", "armor?": "수", "say?": "글"}],
    "blockers": [{"unit": "글", "name": "글", "hp": "수", "armor": "수", "damage?": "수"}],
    "props": [{"unit": "글", "at": "자리"}],
    "numbers": {"scatter": "시계", "survive": "시계"},
    "computer": {"when": "나오는때", "waves": [{"at": "수", "form": "정수", "people?": "정수"}], "scale?": "참거짓"},
    "hunter": {"remember": "수", "wander": "수", "clue": "정수"},
    "text": {"title": "글", "description": "글", "crew": "글", "infected": "글", "leaderboard": "글", "objectives": "글",
             "briefing": ["글"], "messages": {k: "끌수있는글" for k in MESSAGES}},
    "sounds": {k: "소리" for k in SOUNDS},
}
EMPTY_OK = ("patches", "scenery", "events", "blockers", "props")


class Refused(Exception):
    """설계가 기준에 못 미친다. 문제는 (종류, 설계의 칸, 까닭과 고칠 방향) 이고 종류별로 묶어 한꺼번에 알려 준다."""

    def __init__(self, bad):
        self.bad = [("설계", "", bad)] if isinstance(bad, str) else list(bad)
        super().__init__(bad if isinstance(bad, str) else grouped(self.bad))


def grouped(bad):
    kinds, out = list(dict.fromkeys(kind for kind, _w, _m in bad)), []
    for kind in kinds:
        rows = [(where, why) for k, where, why in bad if k == kind]
        out.append(f"[{kind}] {len(rows)}가지")
        out += [f"  {where}: {why}" if where else f"  {why}" for where, why in rows]
    return "\n".join(out)


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def one_of(*names):
    return " / ".join(f'"{n}"' for n in names) + " 가운데 하나", lambda v: v in names


KINDS = {
    "난이도": one_of(*DIFFICULTY), "목표": one_of("survive", "escape", "fix"), "잡히면": one_of("infected", "out"), "시야": one_of(*SIGHT),
    "첫술래": ('"ratio"(대원 셋에 하나) 나 정수', lambda v: v == "ratio" or whole(v)),
    "빌리기": one_of("near", "room"), "잃으면": one_of("here", "spots"), "시간끝": one_of("none", "win"),
    "순위": one_of("crew", "caught"), "사건": one_of(*DOES), "듣는편": one_of("all", "crew", "infected"), "편": one_of("crew", "infected"),
    "까는법": one_of("isom", "rect", "mix"), "나오는때": one_of("alone", "always"), "참거짓": ("true / false", lambda v: isinstance(v, bool)),
    "끌수있는글": ("글이나 null(이 알림을 끔)", lambda v: v is None or isinstance(v, str)),
    "글": ("글", lambda v: isinstance(v, str)), "정수": ("정수", whole), "수": ("숫자", number),
    "자리": ("[정수, 정수]", lambda v: isinstance(v, list) and len(v) == 2 and all(map(whole, v))),
    "네모": ("[왼쪽, 위, 너비, 높이]", lambda v: isinstance(v, list) and len(v) == 4 and all(map(whole, v)) and min(v[2:]) > 0),
    "방향": ('"N", "S", "W", "E" 중 하나', lambda v: v in ("N", "S", "W", "E")),
    "시계": ('화면 시계 그대로 "분:초" (예: "7:30")', lambda v: isinstance(v, str) and bool(re.fullmatch(r"\d{1,2}:[0-5]\d", v))),
    "소리": ('["소리 경로", 밀리초]', lambda v: isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and whole(v[1])),
}


def ticks(clock):
    """화면 시계 "7:30" 을 타이머 숫자 450 으로. 타이머 한 단위는 실제 0.672초라 시계는 실제보다 빨리 준다."""
    m, s = clock.split(":")
    return int(m) * 60 + int(s)


def shown(n):
    """타이머 숫자를 글에 적는 꼴로. 시계와 같은 숫자라야 플레이어가 헷갈리지 않는다."""
    m, s = divmod(n, 60)
    return " ".join([f"{m}분"] * (m > 0) + [f"{s}초"] * (s > 0 or not m))


def told_times(text):
    """글에 적힌 시간을 모두 타이머 숫자로."""
    text = re.sub(r"\\x[0-9A-Fa-f]{2}|<[0-9A-Fa-f]{2}>", " ", text)
    out = [ticks(v) for v in re.findall(r"\d{1,2}:[0-5]\d", text)]
    for m, s, only in re.findall(r"(\d+)\s*분(?:\s*(\d+)\s*초)?|(\d+)\s*초", text):
        out.append(int(only) if only else int(m) * 60 + int(s or 0))
    return out


def shape_problems(data, shape=SHAPE, path=""):
    """빠진 칸, 모르는 칸, 꼴이 다른 값. 모르는 칸을 말없이 버리면 고친 줄 알고 넘어간다."""
    bad, name = [], path.lstrip(".") or "설계"
    if isinstance(shape, str):
        want, ok = KINDS[shape]
        return [] if ok(data) else [("형식", name, f"{want} 이어야 합니다(지금 {json.dumps(data, ensure_ascii=False)[:40]}).")]
    if isinstance(shape, list):
        if not isinstance(data, list) or (not data and not name.endswith(EMPTY_OK)):
            return [("형식", name, "한 줄 이상 있는 목록이어야 합니다.")]
        return [x for i, row in enumerate(data) for x in shape_problems(row, shape[0], f"{path}[{i}]")]
    if not isinstance(data, dict):
        return [("형식", name, "{칸: 값} 꼴이어야 합니다.")]
    known = {k.rstrip("?"): k for k in shape}
    for key in data:
        if key not in known:
            near = difflib.get_close_matches(key, known, 1)
            bad.append(("형식", f"{path}.{key}".lstrip("."), "모르는 칸입니다. " + (f"'{near[0]}' 을 잘못 적었나요?" if near else f"쓸 수 있는 칸: {', '.join(known)}")))
    for key, raw in known.items():
        if key in data:
            bad += shape_problems(data[key], shape[raw], f"{path}.{key}")
        elif not raw.endswith("?"):
            bad.append(("형식", f"{path}.{key}".lstrip("."), "빠졌습니다. NOTES.md '설계 파일 형식' 을 보세요."))
    return bad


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
        raise Refused(f"채우지 못한 자리가 있습니다: {left.group()}")
    return "\\x02" + text


# ------------------------------------------------------------------ 설계

class Design:
    """설계 파일을 읽어 방·문·길 표로 펴 놓는다. 셈만 하고 맵은 건드리지 않는다."""

    def __init__(self, data):
        self.rush = data.get("options", {}).get("eud_rush")              # 선택 항목. EUD 를 쓴다
        if self.rush and "clue" in self.rush:                            # 컴퓨터 술래도 빨라지므로 덜 자주 찾아오게 할 수 있다
            data = {**data, "hunter": {**data["hunter"], "clue": self.rush["clue"]}}
        self.d = data
        self.size = data["size"]
        self.clock = {k: ticks(v) for k, v in data["numbers"].items()}   # 화면 시계의 숫자
        self.n = {k: v * TIMER_UNIT for k, v in self.clock.items()}      # 실제로 걸리는 초
        self.runner, self.forms, self.blockers = data["runner"], data["forms"], data["blockers"]
        self.vaccine = data.get("options", {}).get("vaccine")            # 선택 항목. 없으면 None
        self.appear = ticks(self.vaccine["appear"]) if self.vaccine and "appear" in self.vaccine else None     # 화면 시계가 이 숫자일 때 물건이 놓인다. None 이면 처음부터
        self.timed = not self.vaccine or self.vaccine.get("time") == "win"        # 끝까지 버티면 이기는가. 아니면 시계가 없다
        self.cells, self.room_of = [], []            # 칸(로케이션 하나)과 그 칸이 속한 방
        for r, room in enumerate(data["rooms"]):
            for rect in room["rects"]:
                self.cells.append(rect)
                self.room_of.append(r)
        self.humans = HUMANS[:len(data["starts"])]
        self.rules, self.goal, self.computer = {"borrow": "near", "gap": 0, "per": PER, **data["rules"]}, data["goal"], data["computer"]
        way = self.vaccine and not self.vaccine["exit"].get("open") and self.cell_at(self.vaccine["exit"]["at"][0])
        self.outside = self.room_of[way] if type(way) is int else None             # vaccine: 감염자가 못 들어가는 방(출구가 있는 바깥). 없으면 None
        self.gates = self.goal.get("exits") if self.goal["kind"] != "survive" else None      # 나가는 곳. 없으면 None
        self.sites = self.goal.get("sites") if self.goal["kind"] == "fix" else None          # 고칠 곳
        self.last = ticks(self.goal["last"]) if self.gates and "last" in self.goal else None # 나가는 곳이 열려 있는 시간
        self.events = sorted(data["events"], key=lambda e: -ticks(e["at"]))                  # 일어나는 차례
        self.shut = [frozenset()]                    # 문이 여닫힐 때마다 닫혀 있는 문들
        for e in self.events:
            if e["do"] in ("close", "open"):
                now = set(e.get("doors", []))
                self.shut.append(frozenset(self.shut[-1] | now if e["do"] == "close" else self.shut[-1] - now))
        self.hunters = list(dict.fromkeys([w["form"] for w in self.computer["waves"]] + [e["form"] for e in self.events if e["do"] == "hunter" and "form" in e]))
        # 컴퓨터 술래마다 사람이 몇 명부터 나오는지. 안 적으면 대원 셋에 하나(1, 4, 7명부터). 인원 보정을 끄면 몇 명이든 다 나온다
        self.scaled = self.computer.get("scale", True)
        rows = [*self.computer["waves"], *[e for e in self.events if e["do"] == "hunter" and "instead" not in e]]
        self.from_ = {id(row): row.get("people", 1 + self.rules["per"] * k) if self.scaled else 1 for k, row in enumerate(rows)}
        self.sides, self.necks = [], {}              # 문의 한쪽: 들어가는 칸, 나오는 칸, 막는 자리. 걷는 길의 목
        for k, door in enumerate(data["doors"]):
            for e in "ab":
                x, y = door[e]["at"]
                dx, dy = SIDE[door[e]["wall"]]
                self.sides.append({"door": k, "end": e, "in": (x, y), "out": (x - dx, y - dy), "mouth": (x - 2 * dx, y - 2 * dy),
                                   "wall": (dx, dy), "say": door[e].get("say"), "walk": door.get("walk", 0)})
            if door.get("walk"):
                self.necks[k] = self.neck(k)
        for s in self.sides:
            s["cell"] = self.cell_at(s["mouth"])
        ways = [{who: self.graph(who, shut) for who in ("crew", "infected")} for shut in self.shut]
        self.links = [w["infected"] for w in ways]   # 차례마다, 칸 -> {이웃 칸: 문의 한쪽 번호, 또는 None(트인 길)}
        self.hop = [[self.routes(t, w) for t in range(len(self.cells))] for w in self.links]
        self.crew_hop = [[self.routes(t, w["crew"]) for t in range(len(self.cells))] for w in ways]

    def usable(self, i, who, shut=frozenset()):
        """그 편이 문의 이쪽으로 들어갈 수 있는가."""
        s, door = self.sides[i], self.d["doors"][self.sides[i]["door"]]
        return s["door"] not in shut and door.get("for", who) == who and not (door.get("oneway") and s["end"] == "b")

    def graph(self, who, shut):
        out = collections.defaultdict(dict)
        for i, s in enumerate(self.sides):
            other = self.sides[i ^ 1]
            if s["cell"] is not None and other["cell"] is not None and self.usable(i, who, shut) and not (who == "infected" and self.room_of[other["cell"]] == self.outside):
                out[s["cell"]].setdefault(other["cell"], i)
        for a in range(len(self.cells)):
            for b in range(len(self.cells)):
                if a != b and self.room_of[a] == self.room_of[b] and self.touch(a, b):
                    out[a][b] = None
        return out

    def neck(self, k):
        """걷는 문의 길 [왼쪽, 위, 너비, 높이]. 두 끝이 마주 보지 않으면 None."""
        a, b = self.sides[-2:]
        (dx, dy), (x, y), (u, v) = a["wall"], a["out"], b["out"]
        far = (u - x) * dx + (v - y) * dy
        if b["wall"] != (-dx, -dy) or far < 3 or (x != u if dy else y != v):
            return None
        wide = self.d["doors"][k]["walk"]
        half = (wide - 1) // 2
        return [x - half, min(y, v), wide, far + 1] if dy else [min(x, u), y - half, far + 1, wide]

    def pads(self):
        """밟는 자리: (설계의 칸, 유닛, 이름, 자리들, 로케이션 이름)."""
        out = [("options.vaccine.exit", v["unit"], v["name"], v["at"], "escape") for v in [self.vaccine and self.vaccine["exit"]] if v]
        return out + [(f"goal.{key}", v["unit"], v["name"], v["at"], where) for key, v, where in (("exits", self.gates, "gate"), ("sites", self.sites, "site")) if v]

    def later(self):
        """사건으로 나중에 오는 막는 유닛: (사건 번호, 순서, 유닛)."""
        return [(n, i, p) for n, e in enumerate(self.events) if e["do"] == "props" for i, p in enumerate(e.get("props", []))]

    def picked(self, people):
        """사람이 이만큼일 때 처음 술래가 되는 사람 수. "ratio" 면 남는 대원과 per 대 1 에 가장 가깝게 뽑는다. 적어도 한 명은 대원으로 남긴다."""
        first = self.rules["first"]
        return min(max(1, int(people / (self.rules["per"] + 1) + .5)) if first == "ratio" else first, people - 1)

    def foes(self, people):
        """사람이 이만큼일 때 나오는 컴퓨터 술래의 수."""
        waves = {id(w) for w in self.computer["waves"]} if self.computer["when"] == "alone" and people > 1 else set()      # 혼자가 아니면 안 나온다
        return sum(n <= people for row, n in self.from_.items() if row not in waves)

    def moments(self, e):
        """사건이 일어나는 시계의 숫자들."""
        at, step = ticks(e["at"]), ticks(e["every"]) if "every" in e else 0
        return list(range(at, 4, -step)) if step else [at]

    def reality(self, clock):
        """화면 시계가 이 숫자일 때는 감염이 시작되고 실제로 몇 초 뒤인가."""
        return self.n["survive"] - clock * TIMER_UNIT

    def cell_at(self, at):
        for i, (x, y, w, h) in enumerate(self.cells):
            if x <= at[0] < x + w and y <= at[1] < y + h:
                return i
        return None

    def touch(self, a, b):
        (x, y, w, h), (u, v, p, q) = self.cells[a], self.cells[b]
        wide, high = min(x + w, u + p) - max(x, u), min(y + h, v + q) - max(y, v)
        return wide >= 0 and high >= 0 and max(wide, high) >= 3

    def routes(self, goal, links):
        """goal 칸까지 가려면 칸마다 다음에 어느 칸으로 가야 하는지."""
        dist, queue = {goal: 0}, collections.deque([goal])
        nxt = {goal: goal}
        while queue:
            c = queue.popleft()
            for b in range(len(self.cells)):
                if c in links[b] and b not in dist:
                    dist[b], nxt[b] = dist[c] + 1, c
                    queue.append(b)
        return nxt

    def painted(self, room):
        """그 방을 타일로 까는가(rect). 아니면 지형 붓(isom)으로 칠한다."""
        how = self.d["ground"]["how"]
        return how == "rect" or how == "mix" and self.d["rooms"][room].get("how", "isom") == "rect"

    def inner(self):
        """감염자가 다니는 칸. vaccine 의 바깥만 빠진다."""
        return [c for c in range(len(self.cells)) if self.room_of[c] != self.outside]

    def exits(self, room):
        """대원이 그 방에서 나갈 수 있는 문들."""
        return {s["door"] for i, s in enumerate(self.sides) if s["cell"] is not None and self.room_of[s["cell"]] == room and self.usable(i, "crew")}

    def middle(self, cell):
        x, y, w, h = self.cells[cell]
        return x + w // 2, y + h // 2


    def places(self):
        """이 설계가 쓰는 로케이션 수. Builder.locations 와 같아야 한다."""
        more = len(self.vaccine["spots"]) + 1 + (self.outside is not None) if self.vaccine else 0
        more += sum(len(rows) for _w, _u, _n, rows, _l in self.pads()) + len(self.necks) + len(self.later()) + len(self.hunters) + sum("instead" in e for e in self.events)
        return 2 * len(self.d["starts"]) + 2 + 2 * len(self.cells) + sum(2 if s["walk"] else 4 for s in self.sides) + more

    def speed(self, k):
        """k 단계 감염자의 속도(한 프레임에 몇 픽셀). eud_rush 를 켜면 둘째 단계부터 설계가 정한다."""
        if self.rush and 0 < k <= len(self.rush["speeds"]):
            return pace(self.runner["unit"]) * self.rush["speeds"][k - 1] / 100
        return pace(self.forms[k]["unit"])

    def values(self):
        """글에 채워 넣을 수 있는 자리."""
        return {"준비시간": shown(self.clock["scatter"]), **({"버틸시간": shown(self.clock["survive"])} if self.timed else {}),
                **{f"진화{i}": f["catches"] for i, f in enumerate(self.forms) if i},
                **({"등장시간": shown(self.appear)} if self.appear else {}), **({"탈출시간": shown(self.last)} if self.last else {}),
                **({"고칠수": self.goal["need"]} if self.sites and "need" in self.goal else {})}

    def extras(self):
        """설계가 이름을 지어 놓는 물건과 비콘: (설계의 칸, 유닛 종류, 이름)."""
        v = self.vaccine
        return ([("options.vaccine", v["unit"], v["name"])] if v else []) + [(where, unit, name) for where, unit, name, _at, _loc in self.pads()]

    def armed(self):
        """대원이 감염자를 죽일 수 있는가. 붙어야 때리는 유닛은 때리기 전에 닿으니 총이 없는 것으로 친다."""
        _pace, swing, far, _small = fact(self.runner["unit"])
        return swing > 0 and far > 64 and self.runner["damage"] > 0

    def roles(self):
        """(설계의 칸, 역할, 유닛 줄)."""
        return [("runner", "runner", self.runner), *[(f"forms[{i}]", "forms", f) for i, f in enumerate(self.forms)], *[(f"blockers[{i}]", "blockers", b) for i, b in enumerate(self.blockers)]]

    def swap(self):
        """설계에 나온 유닛이 변수 칸과 겹칠 때 그 칸을 옮길 유닛: {겹친 유닛: 대신 쓸 건물}."""
        named = [row["unit"] for _w, _r, row in self.roles()] + [s["unit"] for s in self.d.get("scenery", [])] + [unit for _w, unit, _n in self.extras()]
        named += [unit_facts.AMMO[u] for u in named if u in unit_facts.AMMO]
        spare = iter(u for u in SPARE if u not in named)
        return {u: next(spare) for u in dict.fromkeys(VAR.values()) if u in named}

    def needed(self):
        """이 설계에서 꼭 나와야 하는 알림. 나머지는 null 로 끌 수 있다."""
        r, turned = self.rules, self.rules["caught"] == "infected"
        out = {"start", "go", "caught"} | ({"picked"} if r["first"] else set()) | ({"win_infected"} if r["first"] or turned else set())
        out |= {"win_time"} if self.goal["kind"] == "survive" and self.timed else set()
        out |= {"lose_time"} if self.goal["kind"] == "survive" and self.timed and out & {"win_infected"} else set()
        return out | ({"win_kill"} if self.armed() else set()) | ({"lose_alone"} if turned else {"lose_dead"}) | ({"lose_dead"} if self.armed() and not r["respawn"] else set())

    def goal_words(self):
        """goal.text 에 꼭 있어야 하는 글."""
        kind = self.goal["kind"]
        return [] if kind == "survive" else ["win", "late", "lose"] + ["fixing", "fixed"] * (kind == "fix") + ["open", "hunt", "out"] * bool(self.gates)


def text_problems(D):
    """빈 글, 못 채운 자리, 화면에 내면 안 되는 말투."""
    bad, t = [], D.d["text"]
    rows = [(f"text.{k}", v) for k, v in t.items() if isinstance(v, str)]
    rows += [(f"text.briefing[{i}]", v) for i, v in enumerate(t["briefing"])]
    rows += [(f"text.messages.{k}", v) for k, v in t["messages"].items() if v is not None]
    bad += [("글", f"text.messages.{k}", "이 설계에서는 꼭 나와야 하는 알림이라 null 로 끌 수 없습니다.") for k in sorted(D.needed()) if t["messages"][k] is None]
    said = D.goal.get("text", {})
    rows += [(f"goal.text.{k}", v) for k, v in said.items()]
    bad += [("글", f"goal.text.{k}", "빠졌습니다. goal.kind 에 맞춰 적어야 하는 글입니다. NOTES.md '목표' 를 보세요.") for k in D.goal_words() if k not in said]
    bad += [("글", f"goal.text.{k}", "이 목표에서는 나오지 않는 글입니다. 지우세요.") for k in said if k not in D.goal_words()]
    rows += [(f"events[{D.d['events'].index(e)}].say", e["say"]) for e in D.events if "say" in e]
    rows += [(f"forms[{i}].say", f.get("say", "")) for i, f in enumerate(D.forms) if i]
    rows += [("runner.name", D.runner["name"])]
    for key in ("forms", "blockers", "scenery", "rooms"):
        rows += [(f"{key}[{i}].name", x["name"]) for i, x in enumerate(D.d.get(key, []))]
    rows += [(f"doors[{s['door']}].{s['end']}.say", s["say"]) for s in D.sides if s["say"] is not None]
    rows += [(f"{where}.name", name) for where, _unit, name in D.extras()]
    rows += [(f"options.vaccine.text.{k}", v) for k, v in (D.vaccine["text"] if D.vaccine else {}).items()]
    if D.rush:
        w = D.rush["text"]
        rows += [(f"options.eud_rush.text.{k}", w[k]) for k in ("description", "objectives")]
        rows += [(f"options.eud_rush.text.evolve[{i}]", v) for i, v in enumerate(w["evolve"])]
        if "EUD" not in w["description"]:
            bad.append(("글", "options.eud_rush.text.description", "맵 설명에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다."))
    for where, text in rows:
        if not plain(text).strip():
            bad.append(("글", where, "비었습니다. 언제 나오는 글인지 NOTES.md '글 칸' 을 보고 채우세요."))
            continue
        try:
            rich(text, **D.values(), **({"수": 1} if where in ("text.messages.left", "goal.text.fixed") else {"번호": 1} if where == "options.vaccine.text.taken" else {}))
        except Refused as e:
            bad.append(("글", where, f"{e} 쓸 수 있는 자리는 {{{'}, {'.join(D.values())}}} 이고 {{수}} 는 text.messages.left 와 goal.text.fixed 에만 씁니다."
                        + (" {번호} 는 options.vaccine.text.taken 에만 씁니다." if D.vaccine else "")))
        allow = {"text.messages.start": {D.clock["scatter"]}, "text.messages.go": {D.clock["survive"]} if D.timed else set(),
                 "text.messages.minute": {60}, "goal.text.open": {D.last}, "options.vaccine.text.appear": {D.appear}, "options.vaccine.text.hunt": {D.appear}
                 }.get(where, ({*D.clock.values(), 60, D.last} if D.timed else {D.clock["scatter"]}) | ({D.appear} if where.startswith("options.vaccine.") else set())
                         | {ticks(e["at"]) for e in D.events})
        allow = allow - {None}
        allow = allow - {None}
        for told in told_times(plain(text, **D.values())):
            if told not in allow:
                bad.append(("시계", where, f"글에는 {shown(told)} 인데 화면 시계는 {', '.join(map(shown, sorted(allow)))} 입니다. "
                            "숫자를 직접 적지 말고 {준비시간}, {버틸시간} 을 쓰세요."))
        if re.search(r"\{(준비시간|버틸시간|등장시간)\}(이|가|을|를|은|는|과|와|으로|로)", text):
            bad.append(("글", where, "시간은 '분' 이나 '초' 로 끝나 조사가 달라집니다. '{버틸시간} 동안', '{준비시간} 뒤' 처럼 쓰세요."))
        if re.search(r"[을를이가은는와과으로]\([을를이가은는와과으로]\)", text):
            bad.append(("글", where, "조사를 괄호로 적었습니다. 받침에 맞게 고르거나 조사가 필요 없게 쓰세요."))
    for where, text in [("text.objectives", t["objectives"]), *[(f"options.{k}.text.objectives", v["text"]["objectives"])
                                                                for k, v in (("vaccine", D.vaccine), ("eud_rush", D.rush)) if v]]:
        if not re.search(r"\{(%s)\}" % "|".join(c for c in COLORS if c != "기본"), text):
            bad.append(("글", where, "임무 목표에 색이 없습니다. 제목은 {노랑}, 이기는 조건은 {초록}, 지는 조건은 {빨강}, 이름과 숫자는 {흰색} 으로 적고 {기본} 으로 돌아오세요."))
    for i, e in enumerate(D.d["events"]):
        wrong = [t for t in told_times(plain(e.get("say", ""), **D.values())) if t != ticks(e["at"]) or "every" in e]
        if wrong:
            bad.append(("시계", f"events[{i}].say", f"글에는 {shown(wrong[0])} 인데 이 일은 화면 시계 {shown(ticks(e['at']))} 에 일어납니다" + (" (되풀이되면 시간을 적지 마세요)." if "every" in e else ".")))
    if D.sites and "{수}" not in said.get("fixed", "{수}"):
        bad.append(("글", "goal.text.fixed", "몇 곳이 남았는지 {수} 가 없습니다."))
    if t["messages"]["left"] is not None and "{수}" not in t["messages"]["left"]:
        bad.append(("글", "text.messages.left", "남은 대원 수 {수} 가 없습니다."))
    if D.vaccine and "{번호}" not in D.vaccine["text"]["taken"]:
        bad.append(("글", "options.vaccine.text.taken", "누가 들었는지 {번호} 가 없습니다. 모르면 도울 수도 쫓을 수도 없습니다."))
    return bad


def unit_problems(D):
    bad = []
    say = lambda where, why, kind="유닛": bad.append((kind, where, why))
    unknown = False
    for where, role, spec in D.roles():
        if spec["unit"] not in {"runner": RUNNERS, "forms": ZOMBIES, "blockers": BLOCKERS}[role]:      # 권하는 유닛은 이미 재 본 것이다
            why = unfit(D, role, spec["unit"])
            unknown |= bool(why)
            for line in why:
                say(where + ".unit", f"{spec['unit']}: {line}")
            for line in [] if why else unsure(D, role, spec):
                say(where + ".unit", f"{spec['unit']}: {line}", "알림")
        if not 1 <= spec["hp"] <= 60000 or not 0 <= spec.get("armor", 0) <= 255 or not 0 <= spec.get("damage", 1) <= 60000:
            say(where, "hp 는 1~60000, armor 는 0~255, damage 는 0~60000 이어야 맵에 그대로 저장됩니다.")
    # 능력치와 이름은 맵 전체에서 유닛 종류마다 하나뿐이다. 두 번 적으면 마지막 값만 남아 모의와 달라진다.
    seen = {}
    for where, unit, row in [("runner", D.runner["unit"], None), *[(f"forms[{i}]", f["unit"], None) for i, f in enumerate(D.forms)],
                             *[(f"blockers[{i}]", b["unit"], None) for i, b in enumerate(D.blockers)],
                             *[(f"scenery[{i}]", s["unit"], s["name"]) for i, s in enumerate(D.d.get("scenery", []))], *D.extras()]:
        if unit in seen and (row is None or seen[unit][1] != row):
            say(where + ".unit", f"{unit} 은 {seen[unit][0]} 에도 있습니다. 체력·피해·이름은 유닛 종류마다 하나뿐이라 마지막 값만 남습니다. 다른 유닛을 쓰세요.")
        seen.setdefault(unit, (where, row))
    catches = [f["catches"] for f in D.forms]
    if len(D.forms) > FORMS:
        say("forms", f"진화는 {FORMS}단계까지입니다(지금 {len(D.forms)}단계). 단계마다 컴퓨터 술래의 변수 칸을 씁니다.")
    if catches[0] != 0 or any(a >= b for a, b in zip(catches, catches[1:])) or catches[-1] > max(1, len(D.humans) - 1):
        say("forms[].catches", f"잡은 수는 0에서 시작해 점점 커지고 {max(1, len(D.humans) - 1)}을 넘지 않아야 합니다(지금 {catches}). 잡을 대원이 그만큼뿐입니다.")
    if unknown:
        return bad
    guns = {}                                      # 무기 피해는 무기마다 하나다. 같은 무기를 쓰는 유닛에 다른 피해를 적으면 마지막 것만 남는다
    fresh = [spec["unit"] for _w, role, spec in D.roles() if spec["unit"] not in {"runner": RUNNERS, "forms": ZOMBIES, "blockers": BLOCKERS}[role]]
    for where, role, spec in D.roles() if fresh else ():
        weapon, damage = weapon_of(spec["unit"]), spec.get("damage", 0)
        if weapon is not None and guns.setdefault(weapon, (where, damage))[1] != damage:
            say(where + ".damage", f"{guns[weapon][0]} 과 같은 무기를 쓰는데 피해가 다릅니다({guns[weapon][1]}, {damage}). 같게 적거나 다른 유닛을 쓰세요.")
    wide = D.runner["unit"] if not fact(D.runner["unit"])[3] else None
    narrow = [k for k, door in enumerate(D.d["doors"]) if door.get("walk", 1) == 1 and door.get("for") != "infected"]
    if wide and narrow:
        say("runner.unit", f"{wide} 은 몸이 한 칸보다 커서 doors {narrow} 를 못 지납니다. 문을 모두 walk 2 이상으로 하거나 다른 유닛을 쓰세요.")
    big = [f["unit"] for f in D.forms if not fact(f["unit"])[3]]
    tight = [k for k, door in enumerate(D.d["doors"]) if door.get("walk", 1) == 1 and door.get("for") != "crew"]
    if big and tight:
        say("forms[].unit", f"{big[0]} 은 몸이 한 칸보다 커서 doors {tight} 를 못 지납니다. 문을 모두 walk 2 이상(걸어서 지나는 넓은 길)으로 하거나 다른 유닛을 쓰세요.")
    ratio = [D.speed(i) / pace(D.runner["unit"]) for i in range(len(D.forms))]
    if not 0.8 <= ratio[0] <= 1.15:
        say("forms[0].unit", f"첫 단계가 대원보다 {ratio[0]:.2f}배 빠르기입니다. 빠르면 달아날 수 없고 느리면 못 잡습니다. 아래 난이도를 보세요.", "알림")
    for i, (a, b) in enumerate(zip(D.forms, D.forms[1:]), 1):
        better = [ratio[i] / ratio[i - 1], b["hp"] / a["hp"], *[hold_seconds(a, x) / max(.01, hold_seconds(b, x)) for x in D.blockers[:1]]]
        if max(better) < 1.15:
            say(f"forms[{i}]", "앞 단계보다 빠르지도, 단단하지도, 막은 것을 빨리 부수지도 않습니다. 진화한 줄 모릅니다.", "알림")
    for where, _role, spec in D.roles()[:1 + len(D.forms)]:
        if spec["damage"] and not fact(spec["unit"])[1]:
            say(where + ".damage", f"{spec['unit']} 은 무기가 없습니다. 0 으로 적으세요.")
    for i, f in enumerate(D.forms):
        if D.armed():
            alone = f["hp"] / max(1, D.runner["damage"] - f.get("armor", 0)) * shot_seconds(D.runner["unit"])
            if not 15 <= alone <= 90:
                say(f"forms[{i}].hp", f"혼자 쏴서 잡는 데 {alone:.0f}초 걸립니다. 짧으면 쫓기지 않고 길면 쏠 까닭이 없습니다(예시는 25~50초).", "알림")
        for j, b in enumerate(D.blockers):
            hold = hold_seconds(f, b)
            if not 1.5 <= hold <= 20:
                say(f"blockers[{j}].hp", f"forms[{i}] '{f['name']}' 상대로 {hold:.1f}초 버팁니다. 짧으면 막을 까닭이 없고 길면 뚫리지 않습니다.", "알림" if .3 <= hold <= 90 else "유닛")
    if any(b.get("damage") for b in D.blockers):
        say("blockers[].damage", "빌린 유닛이 감염자를 때립니다. 모의에는 안 들어가니 실제로는 대원에게 더 쉽습니다.", "알림")
    return bad


def number_problems(D):
    bad, n, waves, rules = [], D.n, D.computer["waves"], D.rules
    say = lambda where, why, kind="수치": bad.append((kind, where, why))
    for key, low, high, near, why in (
            ("survive", 60, 1200, (180, 480), "짧으면 감염이 퍼지기 전에 끝나고, 길면 늘어집니다"),
            ("scatter", 8, 90, (15, 45), "짧으면 흩어지기 전에 잡히고, 길면 할 일 없이 기다립니다")):
        if not low <= n[key] <= high:
            say(f"numbers.{key}", f"실제 {low}~{high}초, 시계로 {shown(timer(low))}~{shown(timer(high))} 여야 합니다(지금 실제 {n[key]:.0f}초). {why}.")
        elif not near[0] <= n[key] <= near[1]:
            say(f"numbers.{key}", f"실제 {n[key]:.0f}초입니다. 흔한 폭({near[0]}~{near[1]}초) 밖입니다. {why}.", "알림")
    for key, step in (("scatter", 5), ("survive", 10)):
        if D.clock[key] % step:
            bad.append(("시계", f"numbers.{key}", f"시계는 {step}초 단위로 딱 떨어지게 시작합니다(지금 {shown(D.clock[key])}). 예: "
                        + ('"0:40"' if key == "scatter" else '"7:30"')))
    for key, low, high in (("remember", 0, 10), ("wander", 2, 40), ("clue", 1, 30)):
        if not low <= D.d["hunter"][key] <= high:
            say(f"hunter.{key}", f"{low}~{high} 이어야 합니다(지금 {D.d['hunter'][key]}).")
    order = D.hunters
    if waves[0]["at"] < 0 or any(a["at"] >= b["at"] for a, b in zip(waves, waves[1:])) or waves[-1]["at"] >= n["survive"]:
        say("computer.waves", "나오는 때는 0초부터 뒤로 갈수록 늦어지고 버티는 시간 안이어야 합니다.")
    elif waves[0]["at"]:
        say("computer.waves", f"혼자 하면 처음 {waves[0]['at']}초 동안 쫓는 것이 없습니다.", "알림")
    if len({w["form"] for w in waves}) != len(waves) or not all(0 <= f < len(D.forms) for f in order):
        say("computer.waves[].form", f"0~{len(D.forms) - 1} 이고 단계마다 하나씩만 나올 수 있습니다. 유닛 종류가 같으면 따로 시킬 수 없습니다.")
    crowd = len(D.humans)
    rows = [*waves, *[e for e in D.events if e["do"] == "hunter" and "instead" not in e]]
    if not 1 <= rules["per"] <= 5:
        say("rules.per", "대원 몇 명에 술래 하나인지입니다. 1~5 입니다. 안 적으면 3 입니다.")
    if not D.scaled and any("people" in row for row in rows):
        say("computer.scale", "보정을 껐으니 people 을 지우세요. 몇 명이 하든 모두 나옵니다.")
    elif D.from_[id(waves[0])] != 1 or any("people" in row and not 1 <= row["people"] <= crowd for row in rows):
        say("computer.waves[].people", f"사람이 몇 명부터 나오는지입니다. 첫째는 1, 나머지는 1~{crowd} 입니다.")
    else:
        for row in rows:
            most = 1 if D.computer["when"] == "alone" and row in waves else crowd
            if D.from_[id(row)] > most:
                say("computer.waves[].people" if row in waves else "events[].people",
                    f"{D.from_[id(row)]}명부터 나오는 컴퓨터 술래인데 여기서는 {most}명까지라 끝내 안 나옵니다. 지우거나 people 을 {most} 이하로 적으세요.")
        say("rules.first", "술래의 수(사람+컴퓨터): " + ", ".join(f"{n}명이면 {D.picked(n)}+{D.foes(n)}" for n in range(1, crowd + 1))
            + ("." if D.scaled else ". 인원 보정을 껐습니다."), "알림")
    if not 1 <= D.d["players"] <= crowd:
        say("players", f"난이도를 맞출 인원입니다. 1~{crowd}(starts 의 수) 이어야 합니다.")
    if rules["first"] != "ratio" and not 0 <= rules["first"] <= max(0, crowd - 1):
        say("rules.first", f'처음 술래가 되는 사람 수는 "ratio"(대원 셋에 하나)나 0~{max(0, crowd - 1)} 입니다. 한 명은 대원으로 남아야 합니다.')
    if not rules["first"] and D.computer["when"] != "always" and crowd > 1:
        say("rules.first", '아무도 감염되지 않고 시작하면 쫓을 것이 없습니다. computer.when 을 "always" 로 하거나 1 이상으로 하세요.')
    if not 0 <= rules["respawn"] <= 120:
        say("rules.respawn", "0(되살아나지 않음)~120초입니다.")
    if not 0 <= rules["gap"] <= 5:
        say("rules.gap", "한 명이 감염된 뒤 다음 사람이 안 옮는 틈입니다. 0(원본처럼 겹쳐 있으면 한꺼번에)~5초입니다.")
    if rules["caught"] == "out" and D.rules["first"] and len(D.forms) > 1 and crowd > 1 and D.forms[1]["catches"] >= crowd - 1:
        say("forms[1].catches", "잡힌 대원이 편을 옮기지 않아 다 잡아야 진화합니다. 볼 일이 없습니다.", "알림")
    return bad


def goal_problems(D):
    """목표와 사건."""
    bad, g, crowd = [], D.goal, len(D.humans)
    say = lambda where, why, kind="목표": bad.append((kind, where, why))
    want = {"survive": set(), "escape": {"exits", "last", "enough"}, "fix": {"sites", "need", "hold"} | ({"exits", "last", "enough"} if "exits" in g else set())}[g["kind"]]
    for key in sorted(want - set(g)):
        say(f"goal.{key}", f'goal.kind 가 "{g["kind"]}" 이면 있어야 합니다. NOTES.md \'목표\' 를 보세요.')
    for key in sorted(set(g) - want - {"kind", "text"}):
        say(f"goal.{key}", f'goal.kind 가 "{g["kind"]}" 일 때는 쓰지 않습니다. 지우세요.')
    if want - set(g):
        return bad
    if D.vaccine and g["kind"] != "survive":
        say("options.vaccine", 'goal.kind 가 "survive" 일 때만 켤 수 있습니다. 나가는 곳이 두 가지면 어디로 갈지 모릅니다.')
    if D.last and not 15 <= D.last <= 300:
        say("goal.last", f"시계로 {shown(15)}~{shown(300)} 입니다. 나가는 곳까지 뛸 시간은 있어야 합니다.")
    if D.gates and not 1 <= g["enough"] <= max(1, crowd - bool(D.rules["first"])):
        say("goal.enough", f"대원이 이기려면 빠져나가야 하는 수입니다. 1~{max(1, crowd - bool(D.rules['first']))}. 혼자 할 수도 있으면 1 로 두세요.")
    elif D.gates and g["enough"] > 1:
        say("goal.enough", f"{g['enough']}명이 나가야 감염자가 집니다. 사람이 그보다 적으면 나간 사람만 이깁니다.", "알림")
    if D.sites and not (1 <= g["need"] <= len(D.sites["at"]) <= 6 and 1 <= g["hold"] <= 60):
        say("goal.need", "sites.at 은 6곳까지, need 는 1~sites 수, hold 는 1~60초입니다.")
    if D.gates and len(D.gates["at"]) > 4:
        say("goal.exits.at", "나가는 곳은 4곳까지입니다.")
    if D.gates and len(D.gates["at"]) == 1:
        say("goal.exits.at", "나가는 곳이 하나면 감염자가 거기만 지킬 수 있습니다.", "알림")
    rooms = [D.room_of[c] if (c := D.cell_at(at)) is not None else None for _w, _u, _n, rows, _l in D.pads() for at in rows]
    for where, unit, _name, rows, _loc in D.pads():
        if where.startswith("goal"):
            if unit not in EXITS:
                say(where + ".unit", f"{unit} 은 쓸 수 없습니다. 밟고 설 수 있는 비콘이어야 합니다: {', '.join(EXITS)}")
            for i, at in enumerate(rows):
                if D.cell_at(at) is None:
                    say(f"{where}.at[{i}]", f"{at} 이 방 밖에 있습니다.")
                elif any(max(abs(at[0] - s["mouth"][0]), abs(at[1] - s["mouth"][1])) < 3 for s in D.sides):
                    say(f"{where}.at[{i}]", f"{at} 이 문 앞에 붙어 있습니다. 세 칸 이상 떼세요. 막는 유닛에 깔립니다.")
    if len(set(rooms)) < len(rooms):
        say("goal", "한 방에 밟는 자리가 둘 이상 있습니다. 한 번에 끝나기 쉽습니다.", "알림")
    said = lambda e: "say" in e
    waves = {w["form"] for w in D.computer["waves"]}
    seen = set()
    for i, e in enumerate(D.d["events"]):
        here, need = f"events[{i}]", DOES[e["do"]]
        for key in need:
            if key not in e:
                say(f"{here}.{key}", f'do 가 "{e["do"]}" 이면 있어야 합니다.')
        for key in {"props", "doors", "vision", "form", "people", "instead"} & set(e) - set(need) - ({"people", "instead"} if e["do"] == "hunter" else set()):
            say(f"{here}.{key}", f'do 가 "{e["do"]}" 일 때는 쓰지 않습니다. 지우세요.')
        if not 5 <= ticks(e["at"]) < D.clock["survive"]:
            say(f"{here}.at", f"남은 시간을 화면 시계로 적습니다. {shown(5)}보다 많고 {shown(D.clock['survive'])}보다 적어야 합니다.")
        if "every" in e and (e["do"] not in ("reveal", "say") or not 15 <= ticks(e["every"]) or len(D.moments(e)) > 12):
            say(f"{here}.every", 'do 가 "reveal" 이나 "say" 일 때만 되풀이할 수 있고, 15초 넘는 간격으로 12번까지입니다.')
        if e["do"] == "say" and not said(e):
            say(f"{here}.say", "할 말이 없습니다.")
        elif not said(e):
            say(f"{here}.say", "말없이 일어납니다. 플레이어가 왜 달라졌는지 모를 수 있습니다.", "알림")
        for k in e.get("doors", []):
            if not 0 <= k < len(D.d["doors"]) or D.d["doors"][k].get("walk"):
                say(f"{here}.doors", f"{k} 는 여닫을 수 없습니다. doors 의 번호(0부터)이고 walk 가 아닌 문이어야 합니다.")
        for p in e.get("props", []):
            if p["unit"] not in {b["unit"] for b in D.blockers}:
                say(f"{here}.props", f"{p['unit']} 이 blockers 에 없습니다.")
            if D.cell_at(p["at"]) is None:
                say(f"{here}.props", f"{p['at']} 이 방 밖에 있습니다.")
        if "instead" in e and (e["instead"] not in waves or "people" in e):
            say(f"{here}.instead", "컴퓨터 술래 하나가 이 단계로 바뀝니다. computer.waves 에 나오는 단계를 적고, people 은 안 씁니다.")
        if "form" in e:
            if not 0 <= e["form"] < len(D.forms) or e["form"] in waves | seen:
                say(f"{here}.form", f"0~{len(D.forms) - 1} 이고 computer.waves 나 앞의 사건에 안 쓴 단계여야 합니다. 유닛 종류가 같으면 따로 시킬 수 없습니다.")
            seen.add(e["form"])
    if len({ticks(e["at"]) for e in D.events if e["do"] in ("close", "open")}) < len(D.shut) - 1:
        say("events[].at", "문을 여닫는 일 둘이 같은 때에 있습니다. 하나로 합치거나 때를 나누세요.")
    return bad


def layout_problems(D):
    d, bad, names = D.d, [], [r["name"] for r in D.d["rooms"]]
    say = lambda where, why, kind="방과 문": bad.append((kind, where, why))
    if any(v not in SIZES for v in D.size):
        say("size", f"가로와 세로는 {', '.join(map(str, SIZES))} 중에서 고릅니다(지금 {D.size}). 다른 크기는 안 열리는 곳이 있습니다.")
    if not 1 <= len(d["starts"]) <= len(HUMANS):
        say("starts", f"사람 수만큼, 1~{len(HUMANS)}곳입니다(지금 {len(d['starts'])}곳).")
    if 1 <= len(d["starts"]) < len(HUMANS):        # 빈자리를 남기지 않는다
        why = d.get("bend", {}).get("seats")
        say("starts", f"사람 자리가 {len(d['starts'])}곳이라 {len(HUMANS) - len(d['starts'])}자리가 빕니다. "
            + (f"까닭: {why}" if why else f"{len(HUMANS)}곳을 모두 쓰세요. 사용자가 적게 바라면 bend.seats 에 까닭을 적습니다."), "알림" if why else "방과 문")
    if not 2 <= len(names) or len(D.cells) > 32:
        say("rooms", f"방은 2곳부터, 방을 이루는 네모는 모두 32개까지입니다(지금 {len(names)}곳, {len(D.cells)}개).")
    if D.places() > PLACES:
        say("doors", f"로케이션이 {D.places()}개라 {PLACES}개를 넘습니다. 순간이동 문 한 쌍에 여덟 개, 걷는 길 하나에 다섯 개를 씁니다. 문을 줄이세요.")
    if d["ground"]["how"] != "mix" and any("how" in r for r in d["rooms"]):
        say("rooms[].how", 'ground.how 가 "mix" 일 때만 방마다 고릅니다.')
    w, h = D.size
    for r, room in enumerate(d["rooms"]):
        small = (4, 4) if D.painted(r) else (8, 5)
        for i, (x, y, p, q) in enumerate(room["rects"]):
            if x < 3 or y < 3 or x + p > w - 3 or y + q > h - 3:
                say(f"rooms[{r}].rects[{i}]", f"'{room['name']}' 이 맵 가장자리에 너무 붙었습니다. 문이 들어갈 세 칸을 비우세요.")
            if p < small[0] or q < small[1]:
                say(f"rooms[{r}].rects[{i}]", f"'{room['name']}' 의 네모가 {p}x{q} 입니다. {small[0]}x{small[1]} 이상으로 하세요" + ("." if D.painted(r) else ". 벽 조각에 먹힙니다."))
        if not 0 <= room.get("cut", 0) <= 4 or room.get("cut") and D.painted(r):
            say(f"rooms[{r}].cut", "모서리를 깎는 크기는 0~4 이고, 타일로 까는(rect) 방에는 안 씁니다.")
    for a in range(len(D.cells)):
        for b in range(a):
            (x, y, p, q), (u, v, m, n) = D.cells[a], D.cells[b]
            if D.room_of[a] != D.room_of[b] and x < u + m + 2 and u < x + p + 2 and y < v + n + 2 and v < y + q + 2:
                say(f"rooms[{D.room_of[a]}]", f"'{names[D.room_of[a]]}' 과 '{names[D.room_of[b]]}' 이 붙어 있습니다. 사이를 떼고 doors 로 이으세요. 트인 한 방이면 rects 로 합치세요.")
    for i, s in enumerate(D.sides):
        where, wide = f"doors[{s['door']}].{s['end']}", s["walk"]
        if s["cell"] is None:
            say(where, f"문 앞 {list(s['mouth'])} 이 어느 방에도 들지 않습니다. at 은 벽 쪽으로 방 네모에서 두 칸 떨어진 칸입니다. wall 방향도 확인하세요.")
        elif D.cell_at(s["in"]) is not None or D.cell_at(s["out"]) is not None:
            say(where, "문이 방 안에 있습니다. at 을 벽 쪽으로 옮겨 방 네모에서 두 칸 떨어지게 하세요.")
        for j, o in enumerate(D.sides[:i]):
            if max(abs(s["in"][0] - o["in"][0]), abs(s["in"][1] - o["in"][1])) < 4 and not (wide and o["door"] == s["door"]):
                say(where, f"doors[{o['door']}].{o['end']} 과 너무 가깝습니다. 네 칸 이상 떼세요. 벽 조각이 서로 문을 덮습니다.")
    for k, neck in D.necks.items():
        door = d["doors"][k]
        if neck is None:
            say(f"doors[{k}].walk", "걷는 길은 두 끝이 같은 줄에서 마주 보고(E 와 W, S 와 N) 두 at 이 서로 다른 칸이어야 합니다. 꺾이는 길은 좁은 방으로 만드세요.")
        elif not 1 <= door["walk"] <= 4 or max(neck[2:]) > 16:
            say(f"doors[{k}].walk", "길의 폭은 1~4, 길이는 16칸까지입니다. 더 길면 좁은 방으로 만드세요.")
        elif any(D.cell_at((x, y)) is not None for x in range(neck[0], neck[0] + neck[2]) for y in range(neck[1], neck[1] + neck[3])):
            say(f"doors[{k}].walk", "걷는 길이 다른 방을 지나갑니다.")
        if door.get("oneway") or "for" in door:
            say(f"doors[{k}]", "걷는 길은 누구나 양쪽으로 지납니다. for 와 oneway 는 순간이동 문에만 씁니다.")
    if D.cell_at(d["nest"]) is None:
        say("nest", "컴퓨터 술래가 나오는 곳이 방 밖에 있습니다.")
    for i, at in enumerate(d["starts"]):
        if D.cell_at(at) is None:
            say(f"starts[{i}]", "방 밖에 있습니다.")
    mine = {b["unit"] for b in D.blockers}
    for i, p in enumerate(d["props"]):
        if p["unit"] not in mine:
            say(f"props[{i}].unit", f"{p['unit']} 이 blockers 에 없습니다.")
        if D.cell_at(p["at"]) is None:
            say(f"props[{i}].at", f"{p['at']} 이 방 밖에 있습니다.")
    if any(s["cell"] is None for s in D.sides) or None in D.necks.values():
        return bad                                 # 길을 따질 수 없다
    for r, name in enumerate(names):
        if len(D.exits(r)) < 2:
            say(f"rooms[{r}]", f"'{name}' 은 나가는 문이 {len(D.exits(r))}개뿐입니다. 막다른 방이라 쫓기면 잡힙니다.", "알림")
    for who, tables in (("대원", D.crew_hop), ("감염자", D.hop)):
        for n, hop in enumerate(tables):
            need = D.inner() if who == "감염자" else range(len(D.cells))
            lost = sorted({names[D.room_of[c]] for c in need if not set(need) <= set(hop[c])})
            if lost:
                say("doors", f"{who}가 다닐 수 없게 끊긴 방: {', '.join(lost)}" + (f" ({n}번째로 문을 여닫은 뒤)" if n else ""))
    armed = {D.room_of[c] for b in d["props"] if (c := D.cell_at(b["at"])) is not None}
    if len(armed) * 2 < len(names):
        say("props", f"막을 유닛이 있는 방이 {len(armed)}곳입니다. 절반이 안 되면 쫓기다 막을 일이 드뭅니다.", "알림")
    plainly = [r for r, room in enumerate(d["rooms"]) if len(room["rects"]) == 1 and not room.get("cut")]
    if len(plainly) * 2 > len(names):
        say("rooms", f"그냥 네모난 방이 {len(plainly)}곳입니다. 방이 비슷해 보이는지 그림으로 보세요.", "알림")
    dressed = {D.room_of[c] for s in d.get("scenery", []) if (c := D.cell_at(s["at"])) is not None}
    for p in d["ground"].get("patches", []):
        x, y, a, b = p["rect"]
        dressed |= {D.room_of[c] for c in range(len(D.cells)) if D.cell_at((x + a // 2, y + b // 2)) == c}
    bare = [name for r, name in enumerate(names) if r not in dressed and "floor" not in d["rooms"][r]]
    if len(bare) * 3 > len(names):
        say("ground.patches", f"바닥 무늬도 건물도 없는 방이 {len(bare)}곳입니다({', '.join(bare)}). 어느 방인지 알아보게 patches 나 scenery, rooms[].floor 를 쓰세요.", "알림")
    return bad


def vaccine_problems(D):
    """선택 항목 vaccine 의 값. 기준의 근거는 NOTES.md '선택 항목' 에 있다."""
    bad, v = [], D.vaccine
    if not v:
        return bad
    say = lambda where, why, kind="선택 항목": bad.append((kind, f"options.vaccine.{where}", why))
    way, open_ = v["exit"], bool(v["exit"].get("open"))
    for where, unit, table, why in (("unit", v["unit"], ITEMS, "바닥에 놓아 두고 밟아서 줍는 물건이어야 한다. 움직이는 유닛은 빌리기와 닿음에 걸린다"),
                                    ("exit.unit", v["exit"]["unit"], EXITS, "밟고 설 수 있는 비콘이어야 한다")):
        if unit not in table:
            say(where, f"{unit} 은 쓸 수 없습니다. {why}. 쓸 수 있는 유닛: {', '.join(table)}")
    spots, exits = v["spots"], v["exit"]["at"]
    room = lambda at: None if (c := D.cell_at(at)) is None else D.room_of[c]
    for key, rows, low, high, why in (("spots", spots, 4, 8, "적으면 어디 있는지 뻔하고, 많으면 찾다가 끝납니다"),
                                      ("exit.at", exits, *((2, 4, "하나면 감염자 한 명이 지키고 서서 못 나갑니다") if open_ else
                                                       (1, 1, "감염자가 못 들어가는 바깥은 한 방입니다. 여러 곳이면 exit.open 을 true 로 하세요")))):
        if not low <= len(rows) <= high:
            say(key, f"{low}~{high}곳이어야 합니다(지금 {len(rows)}곳). {why}.")
        for i, at in enumerate(rows):
            if room(at) is None:
                say(f"{key}[{i}]", f"{at} 이 방 밖에 있습니다.")
            elif any(room(at) == room(b) for b in rows[:i]):
                say(f"{key}[{i}]", f"{at} 이 앞의 자리와 같은 방입니다. 방마다 하나씩만 두세요.")
        if any(max(abs(at[0] - s["mouth"][0]), abs(at[1] - s["mouth"][1])) < 3 for at in rows for s in D.sides):
            say(key, "문 앞에 붙은 자리가 있습니다. 문에서 세 칸 이상 떼세요. 막는 유닛에 깔리거나 문을 나오자마자 닿습니다.")
    for i, at in enumerate(spots):
        if room(at) is not None and room(at) in {room(b) for b in exits}:
            say(f"spots[{i}]", f"{at} 이 출구와 같은 방입니다. 줍자마자 나가 버리니 다른 방에 두세요.")
    if open_ and ("back" in way or "inside" in v["text"]):
        say("exit.back", "exit.open 이 true 면 감염자를 돌려보내지 않습니다. exit.back 과 text.inside 를 지우세요.")
    if not open_ and not ("back" in way and "inside" in v["text"]):
        say("exit.back", "감염자가 출구 방에 들어가면 돌려보낼 자리(exit.back)와 그때 나오는 글(text.inside)을 적으세요. 감염자도 출구에 가게 하려면 exit.open 을 true 로 하세요.")
    if not open_ and "back" in way and room(way["back"]) in (None, D.outside):
        say("exit.back", f"{way['back']} 은 감염자가 다니는 방 안이어야 합니다.")
    if D.outside is not None and room(D.d["nest"]) == D.outside:
        say("exit.at", "nest 가 출구와 같은 방입니다. 컴퓨터 술래가 나오자마자 돌려보내집니다.")
    if D.timed and D.outside is not None:
        say("time", "감염자가 못 들어가는 출구 방에 서 있기만 해도 시간이 끝나 이깁니다. time 을 지우면 백신을 가지고 나가야만 이깁니다.", "알림")
    if not D.timed and D.d["events"]:
        say("time", '시계가 없어 events 가 일어나지 않습니다. events 를 비우거나 time 을 "win" 으로 하세요.')
    if "appear" in v and not D.timed:
        say("appear", '시계가 없어 그때를 알 수 없습니다. 지우면 처음부터 놓이고, time 을 "win" 으로 하면 쓸 수 있습니다.')
    elif "appear" in v:
        if not 60 < D.appear < D.clock["survive"]:
            say("appear", f"화면 시계로 {shown(60)}보다 많고 {shown(D.clock['survive'])}보다 적어야 합니다(지금 {shown(D.appear)}).")
        if D.appear % 10:
            say("appear", f"시계는 10초 단위로 적습니다(지금 {shown(D.appear)}).")
    return bad


def rush_problems(D):
    """선택 항목 eud_rush 의 값. 기준의 근거는 NOTES.md '선택 항목' 에 있다."""
    bad, v = [], D.rush
    if not v:
        return bad
    say = lambda where, why: bad.append(("선택 항목", f"options.eud_rush.{where}", why))
    later = D.forms[1:]
    for where, rows in (("speeds", v["speeds"]), ("text.evolve", v["text"]["evolve"])):
        if len(rows) != len(later):
            say(where, f"둘째 단계부터 하나씩, {len(later)}개여야 합니다(지금 {len(rows)}개). 첫 단계는 언제나 대원과 같은 속도입니다.")
    steps = [100, *v["speeds"]]
    if any(b - a < 8 for a, b in zip(steps, steps[1:])) or steps[-1] > 150:
        say("speeds", f"대원을 100 으로 본 빠르기입니다. 단계마다 8 이상 오르고 150 을 넘지 않아야 합니다(지금 {v['speeds']}). 덜 오르면 알아채지 못하고, 더 빠르면 피할 수 없습니다.")
    seen = {}
    for i, f in enumerate(D.forms):
        number = flingy(f["unit"])[0]
        if number in seen:
            say("speeds", f"forms[{i}] {f['unit']} 과 forms[{seen[number]}] {D.forms[seen[number]]['unit']} 은 속도를 적는 자리가 같아 함께 빨라집니다. 한쪽을 다른 유닛으로 바꾸세요.")
        seen.setdefault(number, i)
    return bad


def rush_memory(D):
    """eud_rush 가 바꿀 자리: [(EPD, 값, 마스크)]. 한 주소에 여러 유닛의 값이 들어 있으면 그 유닛 것만 고른다.
    걷는 유닛은 iscript 가 움직여서(movementControl 2) 최고 속도를 적어도 달라지지 않는다. 0 으로 바꿔야 flingy.dat 를 따른다.
    가속도를 최고 속도만큼 주면 바로 그 속도가 되고, 멈추는 거리는 속도 x 속도 / 가속도 / 2 다."""
    out = []
    for k, f in enumerate(D.forms):
        if k and D.rush:
            number, factor = flingy(f["unit"])
            top = round(D.speed(k) / factor * 256)
            for key, value in (("topSpeed", top), ("acceleration", top), ("haltDistance", top // 2), ("movementControl", 0)):
                base, size = FLINGY_DAT[key]
                at = base + size * number
                shift = at % 4 * 8
                out.append(((at - at % 4 - 0x0058A364) // 4, value << shift, (2 ** (8 * size) - 1) << shift))
    return out


def plan_problems(D):
    """맵을 만들기 전에 알 수 있는 문제. 기준값의 근거는 NOTES.md '최소 품질' 에 있다."""
    return [x for x in plan_talk(D) if x[0] != "알림"]


def plan_talk(D):
    """거절할 문제와, 거절하지 않고 알려만 줄 것(종류 "알림")."""
    return (layout_problems(D) + unit_problems(D) + number_problems(D) + goal_problems(D) + text_problems(D) + vaccine_problems(D) + rush_problems(D)
            + [("알림", key, f"안 적어서 {what}") for key, what in unset(D)])


def unset(D):
    """빼도 되는 칸 가운데 안 적은 것과, 그러면 어떻게 되는지. 말없이 정해진 값이 없게 한다."""
    d = D.d
    if not d.get("options"):
        yield "options", "선택 항목(vaccine, eud_rush)은 모두 꺼졌습니다."
    if not d["events"]:
        yield "events", "처음부터 끝까지 중간에 일어나는 일이 없습니다."
    if "block" not in d["ground"]:
        yield "ground.block", "문을 두르는 조각은 벽 지형입니다."
    if not any(x.get("armor") for x in (D.runner, *D.forms)):
        yield "armor", "대원과 감염자의 방어력은 0 입니다."
    if not any("floor" in r for r in d["rooms"]):
        yield "rooms[].floor", "모든 방의 바닥이 같습니다."


def copy_problems(D, path):
    """예시를 조금 고친 설계를 거른다. 뒤집거나 돌리거나 옮긴 방도 같은 것으로 센다. 사용자가 일부러 비슷하게 해 달라면 bend.copy 에 까닭을 적어 푼다."""
    bad, here = [], os.path.join(HERE, "examples")
    kind = "알림" if D.d.get("bend", {}).get("copy") else "베낌"
    for name in sorted(os.listdir(here)):
        if not name.endswith(".json") or os.path.realpath(path) == os.path.realpath(os.path.join(here, name)):
            continue
        E = Design(read(os.path.join(here, name)))
        w, h = E.size
        best = 0
        for turn in range(8):
            votes = collections.Counter()
            for x, y, p, q in E.cells:
                if turn & 1:
                    x = w - x - p
                if turn & 2:
                    y = h - y - q
                if turn & 4:
                    x, y, p, q = y, x, q, p
                near = {(a - x + i, b - y + j) for a, b, c, d in D.cells if abs(c - p) <= 1 and abs(d - q) <= 1 for i in (-1, 0, 1) for j in (-1, 0, 1)}
                votes.update(near)
            best = max(best, max(votes.values(), default=0))
        if best * 3 > len(D.cells):
            bad.append((kind, "rooms", f"방 네모 {len(D.cells)}개 중 {best}개가 examples/{name} 과 같은 자리 모양입니다(뒤집은 것 포함). 3분의 1 이하가 되게 구도를 새로 짜세요."))
        mine, theirs = lines(D.d["text"]), set(lines(E.d["text"]))
        same = sum(t in theirs for t in mine)
        if same * 5 > len(mine):
            bad.append((kind, "text", f"글 {len(mine)}줄 중 {same}줄이 examples/{name} 과 같습니다. 5분의 1 이하가 되게 컨셉에 맞춰 새로 쓰세요."))
        spec = lambda X: {(x["unit"], x["hp"], x.get("damage")) for x in [X.runner, *X.forms, *X.blockers]}
        if len(spec(D) & spec(E)) * 2 > len(spec(D)):
            bad.append((kind, "forms, blockers", f"유닛 {len(spec(D))}종 중 {len(spec(D) & spec(E))}종의 수치가 examples/{name} 과 같습니다. 절반 이하가 되게 이 맵에 맞춰 정하세요."))
        # 진행과 흐름은 같아도 되지만, 생각 없이 따라온 것일 수 있어 알려만 준다
        look = {"목표": lambda X: X.goal["kind"], "규칙": lambda X: X.rules, "진화": lambda X: [(f["unit"], f["catches"]) for f in X.forms],
                "컴퓨터 술래": lambda X: (X.computer, X.d["hunter"]), "시간": lambda X: X.clock, "막는 유닛": lambda X: [b["unit"] for b in X.blockers],
                "사건": lambda X: [e["do"] for e in X.events], "까는 방법": lambda X: X.d["ground"]["how"], "소리": lambda X: X.d["sounds"]}
        alike = [name for name, get in look.items() if get(D) == get(E)]
        if len(alike) > 4:
            bad.append(("알림", "", f"examples/{name} 과 {', '.join(alike)} 이(가) 같습니다. 이 맵에 맞춰 고른 것인지 다시 보세요."))
    return bad


def lines(text):
    return [v for v in text.values() if isinstance(v, str)] + text["briefing"] + [v for v in text["messages"].values() if v]


FPS = 1 / 0.042


def fact(unit):
    """(속도, 한 대에 걸리는 프레임, 사거리, 몸이 한 칸에 들어가는가). 권하는 유닛은 FACTS 의 값이고 나머지는 공용 표에서 읽는다. 0 프레임이면 못 때린다."""
    row = FACTS.get(unit)
    if row and (row[1] or unit == "Terran Civilian"):
        return row
    gun = None if unit == "Zerg Lurker" else unit_facts.gun(unit)                  # 묻기를 막아 두니 러커는 못 때린다
    body = unit_facts.table()[unit]["body"]
    return (row[0] if row else unit_facts.pace(unit) or 0, max(1, gun["cooldown"] // gun["hits"]) if gun else 0, gun["range"] if gun else 0,
            max(body[0] + body[2], body[1] + body[3]) < 32)


def pace(unit):
    return FACTS[unit][0] if unit in FACTS else fact(unit)[0]


def weapon_of(unit):
    """땅을 때리는 무기 번호. 포탑이나 스캐럽에 든 것도 찾는다. 없으면 None."""
    gun = unit_facts.gun(unit) if unit not in RUNNERS and unit not in ZOMBIES else None
    return gun["weapon"] if gun else None


def flingy(unit):
    """(flingy 번호, 타고난 속업이 곱하는 배수)."""
    return FLINGY.get(unit) or (unit_facts.table()[unit]["flingy"], 1.5 if unit in unit_facts.BORN_FAST else 1.0)


def short_lived(unit):
    """나온 지 얼마 뒤에 저절로 죽는가(브루들링)."""
    return any("저절로 죽" in line for line in unit_facts.needs(unit))


def unfit(D, role, unit):
    """이 유닛이 그 역할을 못 하는 까닭. 게임이 막는 것과 놀이가 안 되는 것만 센다. 비어 있으면 써도 된다."""
    made = role == "forms" or any(p["unit"] == unit for _n, _i, p in D.later())
    out = unit_facts.limits(unit, "create" if made else "placed")
    if out:
        return out
    row = unit_facts.table()[unit]
    if unit_facts.building(unit) or not unit_facts.pace(unit):
        return ["스스로 못 움직입니다. " + {"runner": "달아날 수 없습니다", "forms": "쫓을 수 없습니다", "blockers": "길목까지 끌고 갈 수 없습니다"}[role] + ". 걸어 다니는 유닛을 쓰세요."]
    if row["flyer"]:
        return [{"runner": "날아서 벽을 넘습니다. 땅으로 쫓는 술래가 못 잡으니 질 수가 없습니다.", "forms": "날아서 벽과 막은 길을 넘습니다. 막을 수도 달아날 수도 없습니다.",
                 "blockers": "나는 유닛은 땅의 길을 못 막습니다."}[role] + " 땅 유닛을 쓰세요."]
    if not row["staredit_group"] & 8:
        return ["트리거가 사람 유닛(Men)으로 세지 않아 문, 닿음, 빌리기가 모두 안 됩니다."]
    if role == "runner" and short_lived(unit):
        out.append("가만히 있어도 1분 남짓이면 저절로 죽어 버틸 수가 없습니다.")
    size = lambda u: min((b := unit_facts.table()[u]["body"])[0] + b[2], b[1] + b[3]) + 1
    if role == "forms" and D.blockers and not fact(unit)[1]:
        out.append("때릴 수 없어서 막은 길을 영영 못 뚫습니다. 때리는 유닛을 쓰거나 blockers 와 props 를 비우세요.")
    if role == "blockers":
        if any(w in unit for w in unit_facts.STRAY):
            out.append("저 혼자 돌아다녀 막은 자리를 떠납니다.")
        if row["permanent_cloak"]:
            out.append("늘 숨어 있어 술래가 못 부숩니다. 막으면 영영 안 뚫립니다.")
        thin = [f["unit"] for f in D.forms if f["unit"] in unit_facts.table() and 32 - size(unit) >= size(f["unit"])]
        if thin:
            out.append(f"몸이 {size(unit)}픽셀이라 한 칸 길에 {32 - size(unit)}픽셀이 남고, {thin[0]}({size(thin[0])}픽셀)이 그 옆으로 샙니다. 더 큰 유닛을 쓰세요.")
    return out


def unsure(D, role, spec):
    """막지는 않지만 알고 써야 하는 것. 맵이 챙긴 것과 모의가 잘 못 재는 것."""
    unit, out = spec["unit"], []
    _pace, swing, far, _small = fact(unit)
    if unit in unit_facts.AMMO and role != "blockers":
        out.append("탄은 트리거가 채웁니다. 탄이 날아가는 시간은 모의가 모릅니다. 게임에서 확인하세요.")
    if unit_facts.table()[unit]["permanent_cloak"]:
        out.append("늘 숨어 있어서 상대편에게 시야를 나눠 줍니다. 그래서 " + ("술래가 대원을" if role == "runner" else "대원이 술래를") + " 맵 어디서든 봅니다. 게임에서 확인하세요.")
    if role == "runner" and swing and far <= 64 and spec["damage"]:
        out.append("붙어야 때려서 때리기 전에 닿습니다. 총이 없는 것으로 쟀습니다.")
    if role == "forms" and far > 32:
        out.append("멀리서 쏩니다. 쏘아 죽인 대원은 시작한 곳에서 술래가 되거나 빠지고, 잡은 수에는 안 들어갑니다. 모의는 어림입니다. 게임에서 확인하세요.")
    if role == "forms" and unit in unit_facts.DIES:
        out.append("때리면 죽습니다. 길을 막은 유닛에 부딪혀 터지면 rules.respawn 이 있어야 돌아옵니다. 모의에는 안 들어갑니다.")
    if short_lived(unit):
        out.append("나온 지 1분 남짓이면 저절로 죽습니다. 모의에는 안 들어갑니다." + (" 술래가 그만큼만 쫓으니 rules.respawn 과 함께 쓰세요." if role == "forms" else ""))
    if role != "blockers" and any(w in unit for w in unit_facts.STRAY):
        out.append("시키지 않아도 저 혼자 돌아다닙니다.")
    if "Lurker" in unit:
        out.append("묻기를 막아 두어 못 때립니다.")
    return out


def shot_seconds(unit):
    """대원이 한 발 쏘는 데 걸리는 시간."""
    return fact(unit)[1] / FPS


def hold_seconds(form, blocker):
    """막아 둔 유닛이 이 술래에게 버티는 시간."""
    return blocker["hp"] / max(1, form["damage"] - blocker["armor"]) * fact(form["unit"])[1] / FPS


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
    """더 얹는 트리거 속 이름표를 바꾼다: {unit:runner} {unit:form0} {unit:blocker0} 유닛, {var:phase} 변수 칸,
    {cycles:5} 5초의 바퀴 수, {clock:1:00} 화면 시계가 1:00 일 때의 타이머 숫자."""
    units = {"runner": D.runner["unit"], **{f"form{i}": f["unit"] for i, f in enumerate(D.forms)},
             **{f"blocker{i}": b["unit"] for i, b in enumerate(D.blockers)}}

    def one(m):
        kind, key = m.groups()
        if kind == "cycles":
            return str(cycles(float(key)))
        if kind == "clock":
            return str(ticks(key))
        table = units if kind == "unit" else VAR
        if key not in table:
            raise SystemExit(f"더 얹는 트리거에 모르는 이름표가 있습니다: {m.group()}")
        return table[key] if kind == "unit" else D.swap().get(table[key], table[key])
    return re.sub(r"\{(unit|var|cycles|clock):([^}]*)\}", one, text)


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
        self.D, self.t, self.H = D, D.d["text"], D.humans
        self.run, self.forms = D.runner["unit"], [f["unit"] for f in D.forms]
        self.values = D.values()
        self.words = {**self.t["messages"], **{f"goal_{k}": v for k, v in D.goal.get("text", {}).items()}}
        self.goals = self.t["objectives"]
        if D.vaccine:
            self.words = {**self.words, **D.vaccine["text"]}
            self.goals += "||" + D.vaccine["text"]["objectives"]
        self.evolve = [f.get("say", "") for f in D.forms]
        if D.rush:                                 # 첫 유닛이 생기기 전에 한 번 적는다. 속도는 그 뒤에 생긴 유닛에만 먹는다
            self.goals += "||" + D.rush["text"]["objectives"]
            self.evolve[1:] = D.rush["text"]["evolve"]
        self.out = []

    def text(self, words, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(words, **self.values, **more)

    def say(self, key, sound=None, **more):
        """알림 글과 소리. 설계가 null 로 끈 알림이면 아무것도 없다."""
        if self.words.get(key) is None:
            return []
        return [self.text(self.words[key], **more), *([self.play(sound)] if sound else [])]

    def play(self, key):
        path, ms = self.D.d["sounds"][key]
        return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)

    def add(self, who, conds, acts, keep=True):
        if acts and who:                           # 끈 알림이나 혼자 하는 맵이면 할 일이나 할 사람이 없다
            self.out.append(trig(who, conds, acts, keep))

    def phase(self, n):
        return is_(FOE, "phase", "Exactly", n)

    def role(self, n, who=ME):
        return is_(who, "role", "Exactly", n)

    def has(self, who, unit, how="At least", n=1):
        return f'Command("{who}", "{unit}", {how}, {n})'

    def give_back(self, who):
        return [f'Give Units to Player("{who}", "{PROPS}", "{b["unit"]}", All, "Anywhere")' for b in self.D.blockers]

    def see_all(self):
        return [f'Run AI Script("+Vi{i}")' for i in range(len(self.H))]

    def infect(self, who, born):
        """감염자로 바꾼다. 새 유닛을 만들고 대원을 치우는 것은 births 가 한다. 여기서 바로 만들면 아직 적인 곁의 감염자와 서로 때리기
        시작하고, 때리던 유닛은 나중에 동맹이 되어도 멈추지 않는다."""
        return [put(who, "role", "Set To", INFECTED), put(who, "form", "Set To", 0), put(who, "fresh", "Set To", cycles(3)),
                *self.give_back(who), put(who, "born", "Set To", born),
                put(FOE, "coming", "Set To", 3), f'Set Resources("{who}", Set To, 0, gas)']

    def fall(self, who, born):
        """대원이 잡히거나 죽었다. rules.caught 에 따라 감염자가 되거나 그만 빠진다."""
        if self.D.rules["caught"] == "infected":
            return self.infect(who, born)
        return [put(who, "role", "Set To", DEAD), *self.give_back(who), f'Remove Unit("{who}", "{self.run}")', *self.see_all()]

    def births(self):
        """모두가 sides 로 동맹을 맺은 뒤에 감염자를 만든다. 트리거는 P1 부터 P8 까지 차례로 도니, 자기 차례에 바뀌면 다음 바퀴에,
        P8 이 바꾸면(첫 술래) 그다음 바퀴에 모두 끝나 있다.
        대원은 감염자가 나온 것을 보고 치운다. Create Unit 은 그 자리에 다른 유닛이 있으면 옆의 빈자리를 찾지만, 비어 있는데 몸이 벽에
        닿으면 아무것도 안 만든다. 대원보다 몸이 큰 감염자는 대원을 먼저 치우면 벽 곁에서 안 나온다."""
        first = self.forms[0]
        for i, h in enumerate(self.H, 1):
            wait = lambda born: [is_(h, "born", "Exactly", born), self.has(h, first, "Exactly", 0)]
            for born, where in ((BORN_START, "start"), (BORN_HERE, f"body {i}"), *([(BORN_NEST, "nest")] if self.D.rules["respawn"] else [])):
                # 되살아난 사람은 같은 바퀴에 진화한 몸으로 바뀐다. body 가 죽은 자리에 남아 있으면 거기서 나온다
                self.add(h, wait(born), [f'Create Unit("{h}", "{first}", 1, "{where}")', *([f'Move Location("{h}", "{first}", "Anywhere", "body {i}")'] if born != BORN_HERE else [])])
            # 그새 대원이 죽어 자리가 비었는데 벽 곁이면 못 나온다. 시작 자리에서 나온다
            self.add(h, [*wait(BORN_HERE), self.has(h, self.run, "Exactly", 0)], [put(h, "born", "Set To", BORN_START)])
            self.add(h, [is_(h, "born", "At least", 1), self.has(h, first)],
                     [put(h, "born", "Set To", 0), f'Remove Unit("{h}", "{self.run}")'])
        self.add(self.H, [is_(ME, "born", "Exactly", BORN_WAIT)], [put(ME, "born", "Set To", BORN_HERE)])

    def build(self):
        D = self.D
        for step in (*([self.rush] if D.rush else []), self.setup, self.bodies, self.doors, self.borrow, self.sides, self.births, self.contact, self.zombies,
                     self.sight, self.care, self.notices, *([self.fixing] if D.sites else []), *([self.leaving] if D.gates else []), self.ending,
                     *([self.vaccine] if D.vaccine else []), self.happen, self.clock, self.hunt):
            step()
        self.out += scmap.hyper_triggers(FOE)
        text, swap = SEP.join(self.out), D.swap()     # 여기서 쓰는 죽음 수는 모두 변수다. 설계에 나온 유닛이면 다른 칸으로 옮긴다
        return re.sub(r'(Deaths\("[^"]+", ")([^"]+)', lambda m: m[1] + swap.get(m[2], m[2]), text) if swap else text

    # -- 처음 --------------------------------------------------------
    def setup(self):
        D, title = self.D, plain(self.t["leaderboard"])
        self.add(self.H, [], [
            put(ME, "here", "Set To", 1), put(FOE, "people", "Add", 1), put(ME, "role", "Set To", CREW),
            put(ME, "seen", "Set To", 99), *[f'Set Alliance Status("{h}", Ally)' for h in [*self.H, PROPS]],
            f'Set Alliance Status("{FOE}", Enemy)', f'Set Resources("{ME}", Set To, 0, ore)',
            f'Set Resources("{ME}", Set To, 0, gas)', f'Set Countdown Timer(Set To, {D.clock["scatter"]})',
            f'Set Mission Objectives("{rich(self.goals, **self.values)}")',
            f'Leader Board Control("{title}", "{self.run}")' if D.rules["board"] == "crew" else f'Leader Board Resources("{title}", gas)',
            "Leaderboard Computer Players(disabled)", *self.say("start")], keep=False)
        self.add(self.H, ["Elapsed Time(At least, 9)"], self.say("hide"), keep=False)
        self.add(FOE, [], [f'Set Alliance Status("{h}", Enemy)' for h in [*self.H, PROPS]], keep=False)
        for h in self.H:
            self.add(FOE, ["Elapsed Time(At least, 4)", is_(h, "here", "Exactly", 0)],
                     [f'Remove Unit("{h}", "Any unit")'], keep=False)
        # 나간 사람의 유닛은 P12 로 넘어간다. 빌린 유닛은 돌려놓고 나머지는 치운다.
        self.add(FOE, [self.has("Player 12", "Any unit")], [*self.give_back("Player 12"),
                 *[f'Remove Unit("Player 12", "{u}")' for u in [self.run, *self.forms]]])

    # -- 몸을 따라다니는 로케이션 --------------------------------------
    def bodies(self):
        for i, h in enumerate(self.H, 1):
            self.add(h, [self.has(h, self.run)],
                     [f'Move Location("{h}", "{self.run}", "Anywhere", "{w} {i}")' for w in ("body", "reach")])
            for f in self.forms:
                self.add(h, [self.has(h, f)], [f'Move Location("{h}", "{f}", "Anywhere", "body {i}")'])

    # -- 순간이동 문. 컴퓨터 술래도 같은 문을 쓴다. 걷는 길(walk)에는 트리거가 없다 -----------
    def doors(self):
        D = self.D
        closing = {k for shut in D.shut for k in shut}
        for i, s in enumerate(D.sides):
            crew, infected = D.usable(i, "crew"), D.usable(i, "infected")
            if s["walk"] or not (crew or infected):
                continue
            there = [self.play("door")]
            go = f'Move Unit("{ME}", "Men", All, "door {i}", "exit {i ^ 1}")'
            here = [f'Bring("{ME}", "Men", "door {i}", At least, 1)', *([sw(f"shut {s['door']}", False)] if s["door"] in closing else [])]
            far = D.sides[i ^ 1]["say"]              # 구역을 건너는 문은 화면을 옮기고 어디인지 알려 준다
            if far:
                there += [f'Center View("exit {i ^ 1}")', self.text(far)]
            only = [] if crew and infected else [self.role(CREW if crew else INFECTED)]
            self.add(self.H, [*here, *only], [go, *there])
            if infected:
                self.add(FOE, here, [go])

        for c in range(len(D.cells)) if D.outside is not None else ():             # vaccine: 감염자는 출구가 있는 방에 못 들어간다
            if D.room_of[c] == D.outside:
                in_ = lambda who: f'Bring("{who}", "Men", "cell {c}", At least, 1)'
                back = f'Move Unit("{ME}", "Men", All, "cell {c}", "back")'
                self.add(self.H, [self.role(INFECTED), in_(ME)], [back, *self.say("inside")])
                self.add(FOE, [in_(FOE)], [back])

    # -- 빌려서 막기: 대원 곁(reach)에 있는 동안만 내 유닛이다. 떨어지면 그 자리에서 풀린다. 종류마다 하나라도 곁에 있으면 그 종류는 내 것으로 남는다
    #    rules.borrow 가 "room" 이면 떨어져 있어도 그 방을 나갈 때까지 내 것이다 ----
    def borrow(self):
        if not self.D.blockers:
            return
        for i, h in enumerate(self.H, 1):
            near = [self.role(CREW, h), self.has(h, self.run), f'Bring("{PROPS}", "Men", "reach {i}", At least, 1)']
            self.add(h, near, self.say("borrow"), keep=False)
            self.add(h, near, [f'Give Units to Player("{PROPS}", "{h}", "Men", All, "reach {i}")'])
            if self.D.rules["borrow"] == "near":
                for b in self.D.blockers:
                    self.add(h, [self.has(h, self.run), self.has(h, b["unit"]), f'Bring("{h}", "{b["unit"]}", "reach {i}", Exactly, 0)'],
                             [f'Give Units to Player("{h}", "{PROPS}", "{b["unit"]}", All, "Anywhere")'])
                continue
            for r in range(len(self.D.d["rooms"])):
                cells = [f"cell {c}" for c, room in enumerate(self.D.room_of) if room == r]
                left = [*[f'Bring("{h}", "{self.run}", "{c}", Exactly, 0)' for c in cells], self.has(h, self.run)]
                for c in cells:
                    self.add(h, [*left, f'Bring("{h}", "Men", "{c}", At least, 1)'],
                             [f'Give Units to Player("{h}", "{PROPS}", "{b["unit"]}", All, "{c}")' for b in self.D.blockers])

    # -- 편 --------------------------------------------------------
    def sides(self):
        for h in self.H:
            others = [x for x in self.H if x != h]
            for mine, theirs in ((CREW, INFECTED), (INFECTED, CREW), (INFECTED, INFECTED)) if others else ():
                self.add(others, [self.role(mine), self.role(theirs, h)],
                         [f'Set Alliance Status("{h}", {"Ally" if mine == theirs else "Enemy"})'], keep=False)
            # 컴퓨터 술래도 같은 편이다
            self.add(FOE, [self.role(INFECTED, h)], [f'Set Alliance Status("{h}", Ally)'], keep=False)
        self.add(self.H, [self.role(INFECTED)],
                 [f'Set Alliance Status("{PROPS}", Enemy)', f'Set Alliance Status("{FOE}", Ally)'], keep=False)

    # -- 시야: 편끼리 나눌지. 감염되면 대원의 시야를 끊는다. events 가 도중에 바꿀 수 있다 -------------
    def sight(self):
        used = [self.D.rules["vision"], *[e["vision"] for e in self.D.events if e["do"] == "vision"]]
        if set(used) == {"none"}:
            return
        for n, mode in enumerate(used):
            now = is_(FOE, "sight", "Exactly", n)
            for i, h in enumerate(self.H):
                others = [x for x in self.H if x != h]
                for r, name in ((CREW, "crew"), (INFECTED, "infected")) if others else ():
                    self.add(others, [now, self.role(r), self.role(r, h)], [f'Run AI Script("{"+" if mode in (name, "both") else "-"}Vi{i}")'], keep=False)
        for i, h in enumerate(self.H):
            others = [x for x in self.H if x != h]
            if others:
                self.add(others, [self.role(INFECTED), self.role(CREW, h)], [f'Run AI Script("-Vi{i}")'], keep=False)

    # -- 유닛이 바라는 것 챙기기: 탄을 채우고, 늘 숨은 유닛은 시야를 나눠 상대가 보게 한다 --------
    def care(self):
        for unit in [self.run, *self.forms]:
            if unit in unit_facts.AMMO:
                self.add([*self.H, FOE], [self.has(ME, unit)], [f'Modify Unit Hanger Count("{ME}", "{unit}", 5, 0, "Anywhere")'])
        hidden = lambda unit: unit not in FACTS and unit_facts.table()[unit]["permanent_cloak"]
        for units, seen, by in (([self.run], CREW, INFECTED), (self.forms, INFECTED, CREW)):
            if any(map(hidden, units)):
                for i, h in enumerate(self.H):
                    others = [x for x in self.H if x != h]
                    self.add(others, [self.role(by), self.role(seen, h)], [f'Run AI Script("+Vi{i}")'], keep=False)
                if seen == INFECTED:
                    self.add(self.H, [self.role(by)], ['Run AI Script("+Vi7")'], keep=False)

    # -- 닿으면 그 자리에서 잡힌다 -----------------------------------------
    def contact(self):
        self.add(self.H, [is_(ME, "safe", "At least", 1)], [put(ME, "safe", "Subtract", 1)])
        caught = self.say("caught", "caught")
        for i, h in enumerate(self.H, 1):
            others = [o for o in self.H if o != h]
            runner = [self.phase(PLAY), self.role(CREW, h), self.has(h, self.run), is_(h, "safe", "Exactly", 0)]
            # 틈이 없으면 겹쳐 있던 사람은 한꺼번에 다 넘어간다. rules.gap 을 적으면 그동안은 아무도 안 옮는다
            gap = [put(x, "safe", "Set To", cycles(self.D.rules["gap"])) for x in others] if self.D.rules["gap"] else []
            for o in others:
                self.add(h, [*runner, self.role(INFECTED, o), f'Bring("{o}", "Men", "body {i}", At least, 1)'],
                         [*self.fall(h, BORN_HERE), *gap, f'Set Resources("{o}", Add, 1, gas)', put(o, "tell", "Set To", 1), *caught])
            self.add(h, [*runner, f'Bring("{FOE}", "Men", "body {i}", At least, 1)'], [*self.fall(h, BORN_HERE), *caught])
            # 다른 까닭으로 죽은 대원은 시작 자리에서 감염자로 돌아온다.
            self.add(h, [self.phase(PLAY), self.role(CREW, h), self.has(h, self.run, "Exactly", 0)],
                     [*self.fall(h, BORN_START), 'Center View("start")', *caught[:1]])

    # -- 감염자: 잡은 수가 차면 진화한다. 총에 맞아 죽으면 끝나거나 되살아난다 -----------------
    def zombies(self):
        D, me2 = self.D, self.role(INFECTED)
        self.add(self.H, [is_(ME, "tell", "Exactly", 1)], [put(ME, "tell", "Set To", 0), *self.say("got", "got")])
        for i, h in enumerate(self.H, 1):
            for k, f in enumerate(D.forms[1:], 1):
                self.add(h, [self.role(INFECTED, h), is_(h, "form", "At most", k - 1), self.has(h, "Men"),
                             f'Accumulate("{h}", At least, {f["catches"]}, gas)'],
                         [put(h, "form", "Set To", k), self.text(self.evolve[k]), self.play("evolve")])
                # 새 몸이 나온 것을 보고 옛 몸을 치운다. 벽 곁이라 못 나왔으면 옛 몸으로 다니다가 다음 바퀴에 또 해 본다
                grown = is_(h, "form", "Exactly", k)
                self.add(h, [self.role(INFECTED, h), grown, self.has(h, "Men"), self.has(h, f["unit"], "Exactly", 0)],
                         [f'Create Unit("{h}", "{f["unit"]}", 1, "body {i}")'])
                for old in self.forms[:k]:
                    self.add(h, [self.role(INFECTED, h), grown, self.has(h, f["unit"]), self.has(h, old)], [f'Remove Unit("{h}", "{old}")'])
        down = DOWN if D.rules["caught"] == "out" else DEAD       # 잡혀서 빠진 대원과 편이 다르다
        dead = [me2, self.phase(PLAY), is_(ME, "born", "Exactly", 0), self.has(ME, "Men", "Exactly", 0)]
        if not D.rules["respawn"]:
            self.add(self.H, dead, [put(ME, "role", "Set To", down), *self.see_all(), *self.say("zombie_dead")])
            return
        # 기다리는 동안 P8 에 알려 "감염자가 다 죽었다" 로 끝나지 않게 한다. 나간 사람은 알리지 못하니 세지 않는다. 진화한 단계는 그대로다
        self.add(self.H, dead, [put(ME, "role", "Set To", down), put(ME, "wait", "Set To", cycles(D.rules["respawn"])), *self.say("zombie_dead")])
        back = [self.phase(PLAY), self.role(down), is_(ME, "wait", "At least", 1)]
        self.add(self.H, back, [put(ME, "wait", "Subtract", 1), put(FOE, "coming", "Set To", 3)])
        self.add(self.H, [self.phase(PLAY), self.role(down), is_(ME, "wait", "Exactly", 0)],
                 [put(ME, "role", "Set To", INFECTED), put(ME, "born", "Set To", BORN_NEST), put(FOE, "coming", "Set To", 3), 'Center View("nest")'])

    # -- 알림 --------------------------------------------------------
    def notices(self):
        # 갓 뽑히거나 감염된 사람은 fresh 가 남아 있는 동안 남은 대원 수를 듣지 않는다.
        self.add(self.H, [is_(ME, "fresh", "At least", 1)], [put(ME, "fresh", "Subtract", 1)])
        drawn = is_(FOE, "draw", "Exactly", 0)
        self.add(self.H, [self.phase(PLAY), drawn, self.role(CREW)], self.say("go", "go"), keep=False)
        for n in range(1, len(self.H)):
            key, more = ("last_one", {}) if n == 1 else ("left", {"수": n})
            self.add(self.H, [self.phase(PLAY), is_(FOE, "people", "At least", 2), drawn,
                              is_(FOE, "crew", "Exactly", n), is_(ME, "seen", "At least", n + 1), is_(ME, "fresh", "Exactly", 0)],
                     [put(ME, "seen", "Set To", n), *self.say(key, **more)])
        if self.D.clock["survive"] > 60 and self.D.timed:
            self.add(self.H, [self.phase(PLAY), is_(FOE, "gate", "Exactly", 0), "Countdown Timer(At most, 60)", "Countdown Timer(At least, 1)"],
                     self.say("minute", "go"), keep=False)
        for k, w in enumerate(self.D.computer["waves"][1:], 1):
            self.add(self.H, [self.phase(PLAY), is_(FOE, "waves", "At least", k + 1), self.has(FOE, self.forms[w["form"]])], self.say("more", "go"), keep=False)

    # -- 목표: 고칠 곳에 서 있으면 고쳐진다. 몇 명이 서도 빠르기는 같고, 떠나도 고친 만큼은 남는다 --------
    def fixing(self):
        g, done = self.D.goal, cycles(self.D.goal["hold"])
        for k in range(len(g["sites"]["at"])):
            on, broken = f'Bring("Force 1", "{self.run}", "site {k}", At least, 1)', is_(FOE, f"fix{k}", "At most", done - 1)
            self.add(FOE, [self.phase(PLAY), on, broken], [put(FOE, f"fix{k}", "Add", 1)])
            self.add(FOE, [is_(FOE, f"fix{k}", "At least", done)],
                     [put(FOE, "fixed", "Add", 1), f'Remove Unit At Location("{PROPS}", "{g["sites"]["unit"]}", All, "site {k}")'], keep=False)
            self.add(self.H, [self.phase(PLAY), self.role(CREW), broken, f'Bring("{ME}", "{self.run}", "site {k}", At least, 1)'], self.say("goal_fixing"), keep=False)
        for n in range(1, g["need"]):
            self.add(self.H, [self.phase(PLAY), is_(FOE, "fixed", "At least", n)], self.say("goal_fixed", "got", 수=g["need"] - n), keep=False)

    # -- 목표: 나가는 곳이 열리면 거기 닿은 대원은 빠져나가 이긴 채로 기다린다 ------------------
    def leaving(self):
        spots = range(len(self.D.gates["at"]))
        is_open = [self.phase(PLAY), is_(FOE, "gate", "Exactly", 1)]
        for role, key in ((CREW, "goal_open"), (INFECTED, "goal_hunt")):
            self.add(self.H, [*is_open, self.role(role)], [*self.say(key, "go"), *[f'Minimap Ping("gate {m}")' for m in spots]], keep=False)
        for h in self.H:
            for m in spots:
                self.add(h, [*is_open, self.role(CREW, h), f'Bring("{h}", "{self.run}", "gate {m}", At least, 1)'],
                         [put(h, "role", "Set To", OUT), put(FOE, "out", "Add", 1), *self.give_back(h), f'Remove Unit("{h}", "{self.run}")',
                          *self.see_all(), *self.say("goal_out", "win")])

    # -- 끝 ----------------------------------------------------------
    def ending(self):
        D = self.D

        def end(phase, role, key, win, *more):
            self.add(self.H, [self.phase(phase), self.role(role), *more],
                     [*self.say(key), self.play("win" if win else "lose"), "Wait(4000)", "Victory()" if win else "Defeat()"], keep=False)
        alone, crowd = is_(FOE, "people", "Exactly", 1), is_(FOE, "people", "At least", 2)
        plain_goal = D.goal["kind"] == "survive"
        win, lose, late = ("win_time", "lose_time", None) if plain_goal else ("goal_win", "goal_lose", "goal_late")
        end(CREW_WON, CREW, win, True)
        end(NO_ZOMBIE, CREW, "win_kill", True)
        end(CREW_WON, INFECTED, lose, False)
        end(INFECTED_WON, INFECTED, "win_infected", True, crowd)
        end(INFECTED_WON, INFECTED, "lose_alone", False, alone)
        phases = [CREW_WON, NO_ZOMBIE, INFECTED_WON, *([ESCAPED] if D.vaccine or D.gates else [])]
        if D.vaccine:
            end(ESCAPED, CREW, "win_escape", True)
            end(ESCAPED, INFECTED, "lose_escape", False)
        if late:
            end(INFECTED_WON, CREW, late, False)     # 못 고쳤거나 못 나갔다
        if D.gates:
            end(ESCAPED, CREW, late, False)
            end(ESCAPED, INFECTED, lose, False)
            for p in phases:                       # 빠져나간 사람은 어떻게 끝나든 이긴다
                end(p, OUT, win, True)
        for p in phases:                           # 잡히면 그만 빠지는 놀이에서는 잡힌 사람도 대원 편으로 함께 이긴다
            shared = D.rules["caught"] == "out" and p != INFECTED_WON
            key = {CREW_WON: win, NO_ZOMBIE: "win_kill", ESCAPED: "win_escape" if D.vaccine else win}.get(p) if shared else "lose_dead"
            end(p, DEAD, key, shared)
            if D.rules["caught"] == "out" and D.rules["first"]:                 # 총에 맞아 죽은 술래는 술래 편으로 끝난다
                end(p, DOWN, "win_infected" if p == INFECTED_WON else lose, p == INFECTED_WON)

    # -- 선택 항목 eud_rush: 단계마다 감염자의 속도를 바꾼다 (EUD) ---------------
    def rush(self):
        self.add(FOE, [], [f"Set Memory Masked({epd}, Set To, {value}, {mask})" for epd, value, mask in rush_memory(self.D)], keep=False)

    # -- 선택 항목 vaccine: 물건을 찾아 출구로 나르면 바로 이긴다 --------------
    def vaccine(self):
        """물건은 P7 것이고 맵에 하나뿐이다. 든 사람(holder)이 없고 맵에도 없으면 spots 가운데 아무 데나 놓는다.
        잡혔거나 죽었거나 나갔거나 든 사람의 대원이 사라지는 것은 같으므로 그것 하나만 본다. 그러면 그 자리에 떨어진다.
        lost 가 "spots" 면 떨어뜨리지 않아 다시 아무 데나 놓인다."""
        v = self.D.vaccine
        item, exits = v["unit"], range(len(v["exit"]["at"]))
        LOST = len(self.H) + 1                     # news 의 값. 1~6 은 그 번호가 들었다는 뜻이다
        out = [f"Countdown Timer(At most, {self.D.appear})"] if self.D.appear else []
        running = ["Countdown Timer(At least, 1)"] if self.D.timed else []
        here = v.get("lost", "here") == "here"
        tell = lambda n: [put(h, "news", "Set To", n) for h in self.H]
        shows = [f'Minimap Ping("escape {m}")' for m in exits]
        # 나중에 감염된 사람도 그때 막는 쪽의 글을 듣는다
        for role, key in ((1, "appear"), (2, "hunt")):
            self.add(self.H, [self.phase(PLAY), *out, *running, is_(FOE, "draw", "Exactly", 0), is_(ME, "role", "Exactly", role)],
                     [*self.say(key, "go"), *shows], keep=False)
        for i, h in enumerate(self.H, 1):
            self.add(h, [is_(ME, "news", "Exactly", i)], [put(ME, "news", "Set To", 0), *self.say("mine", "got"), *shows])
            self.add([x for x in self.H if x != h], [is_(ME, "news", "Exactly", i)],
                     [put(ME, "news", "Set To", 0), *self.say("taken", "got", 번호=i)])
        self.add(self.H, [is_(ME, "news", "Exactly", LOST)], [put(ME, "news", "Set To", 0), *self.say("lost", "go")])
        for i, h in enumerate(self.H, 1):
            self.add(h, [self.phase(PLAY), is_(h, "role", "Exactly", 1), is_(FOE, "holder", "Exactly", 0), f'Bring("{h}", "{self.run}", "vaccine", At least, 1)',
                         f'Bring("{PROPS}", "{item}", "vaccine", At least, 1)'],
                     [put(FOE, "holder", "Set To", i), f'Remove Unit("{PROPS}", "{item}")', *tell(i)])
        for i, h in enumerate(self.H, 1):
            held = [self.phase(PLAY), is_(FOE, "holder", "Exactly", i)]
            for lost in (self.has(h, self.run, "Exactly", 0), is_(h, "role", "Exactly", 2)):   # 감염된 사람의 대원은 한두 바퀴 더 남는다
                drop = [f'Create Unit("{PROPS}", "{item}", 1, "body {i}")', f'Move Location("{PROPS}", "{item}", "Anywhere", "vaccine")'] if here else []
                self.add(FOE, [*held, lost], [put(FOE, "holder", "Set To", 0), *tell(LOST), *drop])
            for m in exits:
                self.add(FOE, [*held, f'Bring("{h}", "{self.run}", "escape {m}", At least, 1)'], [put(FOE, "phase", "Set To", ESCAPED), "Pause Timer()"])
        # 스위치 셋으로 자리를 뽑는다. 없는 번호가 나오면 다음 바퀴에 다시 뽑아 자리마다 확률이 같다.
        gone = [self.phase(PLAY), *out, is_(FOE, "draw", "Exactly", 0), is_(FOE, "holder", "Exactly", 0), self.has(PROPS, item, "Exactly", 0)]
        self.add(FOE, gone, [f'Set Switch("vaccine {b}", randomize)' for b in range(3)])
        for k in range(len(v["spots"])):
            self.add(FOE, [*gone, *[sw(f"vaccine {b}", bool(k >> b & 1)) for b in range(3)]],
                     [f'Create Unit("{PROPS}", "{item}", 1, "vaccine {k}")', f'Move Location("{PROPS}", "{item}", "Anywhere", "vaccine")'])

    # -- 사건: 화면 시계가 그 숫자가 되면 한 번씩 일어난다 (P8 이 하고, 글은 저마다 듣는다) -------------
    def happen(self):
        D, stage, sight = self.D, 0, 0
        for n, e in enumerate(D.events):
            kind, to = e["do"], {"crew": [self.role(CREW)], "infected": [self.role(INFECTED)]}.get(e.get("to"), [])
            for at in D.moments(e):
                # 되풀이되는 것은 그 순간의 3초 안에만 본다. 늦게 감염된 사람이 지난 일을 한꺼번에 겪지 않게 한다
                when = [self.phase(PLAY), is_(FOE, "gate", "Exactly", 0), f"Countdown Timer(At most, {at})", f"Countdown Timer(At least, {max(1, at - 3)})"]
                few = D.from_.get(id(e), 2) > 1 if kind == "hunter" else False      # 사람이 적거나 바뀔 술래가 없어서 안 나왔으면 글도 안 나온다
                if "say" in e:
                    self.add(self.H, [*when, *to, *([self.has(FOE, self.forms[e["form"]])] if few else [])], [self.text(e["say"]), self.play("go")], keep=False)
                if kind == "reveal":
                    for i, h in enumerate(self.H, 1):
                        others = [x for x in self.H if x != h]
                        if others:
                            self.add(others, [*when, self.role(INFECTED), self.role(CREW, h), self.has(h, self.run)], [f'Minimap Ping("body {i}")'], keep=False)
                    for f in D.hunters:            # 컴퓨터 술래도 그 자리로 온다
                        for c in range(len(D.cells)):
                            self.add(FOE, [*when, self.has(FOE, self.forms[f]), is_(FOE, "prey", "Exactly", c + 1)],
                                     [put(FOE, f"goal{f}", "Set To", c + 1), put(FOE, f"think{f}", "Set To", 0)], keep=False)
            if kind == "props":
                spots = [i for i, _p in enumerate(e["props"])]
                self.add(FOE, when, [f'Create Unit("{PROPS}", "{p["unit"]}", 1, "drop {n}.{i}")' for i, p in enumerate(e["props"])], keep=False)
                self.add(self.H, when, [f'Minimap Ping("drop {n}.{i}")' for i in spots], keep=False)
            elif kind in ("close", "open"):
                stage += 1
                self.add(FOE, when, [put(FOE, "stage", "Set To", stage), *[f'Set Switch("shut {k}", {"set" if kind == "close" else "clear"})' for k in e["doors"]]], keep=False)
                self.add(self.H, when, [f'Minimap Ping("exit {2 * k + end}")' for k in e["doors"] for end in (0, 1)], keep=False)
            elif kind == "vision":
                sight += 1
                self.add(FOE, when, [put(FOE, "sight", "Set To", sight)], keep=False)
            elif kind == "hunter" and "instead" in e:
                # 옛 몸 자리에 새 몸을 먼저 만들고, 나온 것을 보고 옛 몸을 치운다. 벽 곁이라 못 나왔으면 다음 바퀴에 또 한다
                old, new, turning = self.forms[e["instead"]], self.forms[e["form"]], [self.phase(PLAY), f"Countdown Timer(At most, {ticks(e['at'])})"]
                self.add(FOE, [*turning, self.has(FOE, old), self.has(FOE, new, "Exactly", 0)],
                         [f'Move Location("{FOE}", "{old}", "Anywhere", "turn {n}")', f'Create Unit("{FOE}", "{new}", 1, "turn {n}")', put(FOE, f"think{e['form']}", "Set To", cycles(99))])
                self.add(FOE, [*turning, self.has(FOE, old), self.has(FOE, new)], [f'Remove Unit("{FOE}", "{old}")'])
            elif kind == "hunter":
                self.add(FOE, [*when, *([is_(FOE, "now", "At least", D.from_[id(e)])] if few else [])], self.arrive(e["form"]), keep=False)

    def arrive(self, form):
        """컴퓨터 술래 하나가 둥지에서 나온다. foes 는 아래에서 다시 세기 전에 "다 죽었다" 로 보이지 않게 미리 적는다."""
        return [f'Create Unit("{FOE}", "{self.forms[form]}", 1, "nest")', put(FOE, f"think{form}", "Set To", cycles(99)), put(FOE, "foes", "Set To", 1)]

    # -- 진행 (P8) ----------------------------------------------------
    def clock(self):
        D, H, g = self.D, self.H, self.D.goal
        head, waves = D.clock["scatter"], D.computer["waves"]
        settled = [self.phase(PLAY), f"Elapsed Time(At least, {head + 3})", is_(FOE, "draw", "Exactly", 0)]
        over = lambda conds, phase: self.add(FOE, [*settled, *conds], [put(FOE, "phase", "Set To", phase), "Pause Timer()"], keep=False)
        empty, zero, gate = is_(FOE, "crew", "Exactly", 0), "Countdown Timer(At most, 0)", lambda n: is_(FOE, "gate", "Exactly", n)
        if D.gates:
            for conds in ([empty], [gate(1), zero]):
                over([*conds, is_(FOE, "out", "At least", g["enough"])], ESCAPED)
                over(conds, INFECTED_WON)
        else:
            over([empty], INFECTED_WON)
        ready = {"survive": None, "escape": [gate(0), zero], "fix": [gate(0), is_(FOE, "fixed", "At least", g.get("need", 1))]}[g["kind"]]
        if g["kind"] == "survive":
            if D.timed:
                over([zero], CREW_WON)
        elif D.gates:
            self.add(FOE, [*settled, *ready], [put(FOE, "gate", "Set To", 1), f"Set Countdown Timer(Set To, {D.last})"], keep=False)
        else:
            over(ready, CREW_WON)
        if g["kind"] == "fix":
            over([gate(0), zero], INFECTED_WON)
        over([is_(FOE, "foes", "Exactly", 0), is_(FOE, "waves", "At least", len(waves))], NO_ZOMBIE)
        # 준비하는 동안 나간 사람을 빼고 다시 센다. 나간 사람 칸의 role 은 1 인 채 남으므로 대원이 있는지까지 본다.
        begin = [self.phase(PREP), f"Elapsed Time(At least, {head})"]
        here = lambda h: [self.role(CREW, h), self.has(h, self.run)]
        self.add(FOE, begin, [put(FOE, "people", "Set To", 0)], keep=False)
        for h in H:
            self.add(FOE, [*begin, *here(h)], [put(FOE, "people", "Add", 1)], keep=False)
        for n in range(2, len(H) + 1) if D.rules["first"] else ():      # 적어도 한 명은 대원으로 남긴다
            self.add(FOE, [*begin, is_(FOE, "people", "Exactly", n)], [put(FOE, "draw", "Set To", D.picked(n))], keep=False)
        if D.computer["when"] == "alone":            # 혼자일 때만 컴퓨터가 쫓는다
            self.add(FOE, [*begin, is_(FOE, "people", "At least", 2)], [put(FOE, "waves", "Set To", len(waves))], keep=False)
        if max(D.from_.values()) > 1:                # 잡혀서 구경하는 사람도 제 트리거가 도니 세어진다. 나간 사람은 빠진다. hunt 끝에서 0 으로 되돌린다
            self.add(H, [], [put(FOE, "now", "Add", 1)])
        self.add(FOE, begin, [put(FOE, "phase", "Set To", PLAY), *([f'Set Countdown Timer(Set To, {D.clock["survive"]})'] if D.timed else [])], keep=False)
        # 첫 감염자: 스위치 셋으로 한 명씩 뽑아 서 있던 자리에서 바꾼다. 빈 자리면 다음 바퀴에 다시 뽑는다.
        waiting = [self.phase(PLAY), is_(FOE, "draw", "At least", 1)]
        if D.rules["first"]:
            # 첫 술래 곁에 모두 모여 있으면 둘째를 뽑기 전에 다 넘어간다. 남은 대원이 하나뿐이면 그만 뽑는다. 안 그러면 판이 안 끝난다
            self.add(FOE, [*waiting, is_(FOE, "crew", "At most", 1)], [put(FOE, "draw", "Set To", 0)])
            self.add(FOE, waiting, [f'Set Switch("draw {b}", randomize)' for b in range(3)])
        for j, h in enumerate(H) if D.rules["first"] else ():
            gap = [put(x, "safe", "Set To", cycles(2 * D.rules["gap"])) for x in H if x != h] if D.rules["gap"] else []
            self.add(FOE, [*waiting, *[sw(f"draw {b}", bool(j >> b & 1)) for b in range(3)], *here(h)],
                     [put(FOE, "draw", "Subtract", 1), *self.infect(h, BORN_WAIT), put(h, "tell", "Set To", 2), *gap])
        if D.rules["first"]:
            self.add(H, [is_(ME, "tell", "Exactly", 2)], [put(ME, "tell", "Set To", 0), *self.say("picked", "caught")])
        for k, w in enumerate(waves):
            come = [put(FOE, "waves", "Set To", k + 1), *self.arrive(w["form"])]
            due = [self.phase(PLAY), is_(FOE, "waves", "Exactly", k)]
            times = [f"Elapsed Time(At least, {head + timer(w['at'])})", *([is_(FOE, "foes", "Exactly", 0)] if k else [])]
            for time in times:                    # 앞의 술래를 다 쏴 잡았으면 기다리지 않고 다음 술래가 나온다
                n = D.from_[id(w)]
                self.add(FOE, [*due, time, *([is_(FOE, "now", "At least", n)] if n > 1 else [])], come, keep=False)
                if n > 1:                         # 사람이 모자라면 이 술래는 건너뛴다
                    self.add(FOE, [*due, time, is_(FOE, "now", "At most", n - 1)], come[:1], keep=False)
        # 남은 대원과 감염자를 바퀴마다 다시 센다. 뽑은 뒤에 세야 알림의 수가 맞는다.
        self.add(FOE, [], [put(FOE, "crew", "Set To", 0), put(FOE, "foes", "Set To", 0)])
        for h in H:
            self.add(FOE, here(h), [put(FOE, "crew", "Add", 1)])
            self.add(FOE, [self.role(INFECTED, h), self.has(h, "Men")], [put(FOE, "foes", "Add", 1)])
        # 곧 나올 감염자도 센다. 그 사람 칸의 born 을 보면, 그 순간 나갔을 때 값이 남아 감염자가 영영 있는 셈이 된다.
        self.add(FOE, [is_(FOE, "coming", "At least", 1)], [put(FOE, "coming", "Subtract", 1), put(FOE, "foes", "Add", 1)])
        self.add(FOE, [self.has(FOE, "Men")], [put(FOE, "foes", "Add", 1)])

    # -- 컴퓨터 술래. 유닛 종류가 서로 달라 하나씩 따로 시킬 수 있다 --------------
    def hunt(self):
        D, cells, ai = self.D, self.D.inner(), self.D.d["hunter"]
        crowd = f'"Force 1", "{self.run}"'
        due = is_(FOE, "beat", "At least", cycles(0.5))
        order = lambda f, where, to, how="move": f'Order("{FOE}", "{f}", "{where}", "{to}", {how})'
        # 볼 수 있는 자리: 방의 네모와 걷는 길의 목. (로케이션, 닿아 있는 방들, 어느 네모로 치나)
        zones = [(f"cell {c}", {D.room_of[c]}, c) for c in cells]
        zones += [(f"neck {k}", {D.room_of[D.sides[2 * k + e]["cell"]] for e in (0, 1)}, D.sides[2 * k]["cell"]) for k in D.necks]
        self.add(FOE, [self.phase(PLAY)], [put(FOE, "beat", "Add", 1), put(FOE, "prey", "Set To", 0)])
        for where, _rooms, c in zones:               # prey: 대원이 있는 아무 네모. 단서로 쓴다
            self.add(FOE, [self.phase(PLAY), f'Bring({crowd}, "{where}", At least, 1)'], [put(FOE, "prey", "Set To", c + 1)])
        bits = max(1, (len(cells) - 1).bit_length())
        for h in D.hunters:
            f, v = self.forms[h], (lambda k: f"{k}{h}")
            first = h == D.computer["waves"][0]["form"]
            alive = [self.phase(PLAY), self.has(FOE, f)]
            free, lost, blind = is_(FOE, v("jam"), "Exactly", 0), is_(FOE, v("mem"), "Exactly", 0), is_(FOE, v("see"), "Exactly", 0)
            at = lambda where: f'Bring("{FOE}", "{f}", "{where}", At least, 1)'
            for k in ("mem", "jam"):
                self.add(FOE, [*alive, is_(FOE, v(k), "At least", 1)], [put(FOE, v(k), "Subtract", 1)])
            self.add(FOE, alive, [put(FOE, v("see"), "Set To", 0)])
            self.add(FOE, [*alive, lost], [put(FOE, v("think"), "Add", 1)])
            for c in cells:                       # 갈 방에 다 왔으면 네 배 빨리 다음 방을 고른다. 멍하니 서 있지 않게 한다
                self.add(FOE, [*alive, lost, is_(FOE, v("goal"), "Exactly", c + 1), at(f"spot {c}")], [put(FOE, v("think"), "Add", 3)])
            # 같은 방에 있으면 본 것이다. "prey 단계" 로케이션을 그 대원에게 붙인다. 대원이 여럿이어도 저마다 제 방의 대원을 쫓는다.
            # 처음 술래는 본 뒤 remember 초 동안 옆방으로도 쫓는다. 뒤에 나온 술래는 놓치면 바로 다른 방으로 돈다.
            # 둘이 한 줄로 쫓으면 같은 길만 돌아도 안 잡힌다.
            # 먼저 술래가 있는 방을 적어 두고, 대원 쪽은 그 방만 본다. 자리마다 짝을 지어 보면 길이 많은 맵에서 트리거가 천 개를 넘는다.
            for where, _rooms, c in reversed(zones):  # 길의 목은 방과 겹치니 방이 이기게 앞에 둔다. 목을 지나는 동안에는 쫓던 것을 잊지 않는다
                self.add(FOE, [*alive, at(where)], [put(FOE, v("here"), "Set To", D.room_of[c] + 1), *([put(FOE, v("mem"), "Set To", cycles(1))] if where.startswith("neck") else [])])
            for where, rooms, c in zones:
                for r in sorted(rooms):
                    self.add(FOE, [*alive, is_(FOE, v("here"), "Exactly", r + 1), f'Bring({crowd}, "{where}", At least, 1)'],
                             [put(FOE, v("see"), "Set To", 1), put(FOE, v("goal"), "Set To", c + 1), f'Move Location({crowd}, "{where}", "prey {h}")',
                              put(FOE, v("mem"), "Set To", max(1, cycles(ai["remember"])) if first else 1), put(FOE, v("think"), "Set To", 0 if first else cycles(99))])
            for b in cells:
                for n in sorted({n for links in D.links for n in links[b]} & set(cells)):
                    self.add(FOE, [*alive, blind, is_(FOE, v("mem"), "At least", 1), at(f"cell {b}"), f'Bring({crowd}, "cell {n}", At least, 1)'],
                             [put(FOE, v("goal"), "Set To", n + 1)])
            # 놓쳤으면 wander 초마다 아무 방이나 고른다. clue 번에 한 번은 대원이 있는 방을 고른다.
            pick = [*alive, lost, is_(FOE, v("think"), "At least", cycles(ai["wander"]))]
            self.add(FOE, pick, [put(FOE, v("clue"), "Add", 1), *[f'Set Switch("draw {b}", randomize)' for b in range(bits)]])
            for n in range(1 << bits):
                self.add(FOE, [*pick, *[sw(f"draw {b}", bool(n >> b & 1)) for b in range(bits)]],
                         [put(FOE, v("goal"), "Set To", cells[n % len(cells)] + 1)])
            for c in cells:
                self.add(FOE, [*pick, is_(FOE, v("clue"), "At least", ai["clue"]), is_(FOE, "prey", "Exactly", c + 1)],
                         [put(FOE, v("goal"), "Set To", c + 1), put(FOE, v("clue"), "Set To", 0)])
            self.add(FOE, pick, [put(FOE, v("think"), "Set To", 0)])
            for c in cells:                       # 서 있는 방이 또 뽑혔으면 다음 바퀴에 바로 다시 고른다
                self.add(FOE, [*alive, lost, is_(FOE, v("think"), "Exactly", 0), is_(FOE, v("goal"), "Exactly", c + 1), at(f"spot {c}")],
                         [put(FOE, v("think"), "Set To", cycles(99))])
            # 갈 방이 정해지면 지금 있는 칸마다 다음 문으로 보낸다. 같은 방에서는 대원에게 곧장 간다. 문이 여닫히면(stage) 길이 달라진다.
            for stage, (tables, links) in enumerate(zip(D.hop, D.links)):
                now = [is_(FOE, "stage", "Exactly", stage)] if len(D.hop) > 1 else []
                for t in cells:
                    # 칸이 겹치는 자리에서는 뒤에 적은 명령이 이긴다. 목적지에 가까운 칸을 뒤에 두어야 제자리에 서지 않는다.
                    hops = []
                    for c, nxt in reversed(tables[t].items()):
                        side = links[c].get(nxt) if c != t else None
                        hops.append(order(f, f"cell {c}", f"spot {nxt}" if side is None else f"mouth {side ^ 1}" if D.sides[side]["walk"] else f"door {side}"))
                    self.add(FOE, [*alive, due, free, *now, is_(FOE, v("goal"), "Exactly", t + 1)], hops)
            self.add(FOE, [*alive, due, free, is_(FOE, v("see"), "Exactly", 1)], [order(f, where, f"prey {h}") for where, _r, _c in zones])
            # 문 앞이나 길의 목을 막은 유닛이 있으면 부순다. 대원이 방에 남아 아직 제 것일 때도 부순다(Force 1 은 사람과 P7).
            # 명령을 되풀이하면 때리다 끊기므로 2초에 한 번만 시킨다.
            for b in dict.fromkeys(b["unit"] for b in D.blockers):
                wall = lambda where: f'Bring("Force 1", "{b}", "{where}", At least, 1)'
                for i, s in enumerate(D.sides):
                    for spot in [f"mouth {i}"] + ([f"neck {s['door']}"] if s["walk"] else []):
                        self.add(FOE, [*alive, free, at(f"front {i}"), wall(spot)], [order(f, f"front {i}", spot, "attack"), put(FOE, v("jam"), "Set To", cycles(2))])
        self.add(FOE, [due], [put(FOE, "beat", "Set To", 0)])
        if max(D.from_.values()) > 1:
            self.add(FOE, [], [put(FOE, "now", "Set To", 0)])


# ------------------------------------------------------------------ 맵 조립

class Builder:
    def __init__(self, out, D):
        self.D, self.t = D, D.d["text"]
        self.c = Cli(out)
        self.w, self.h = D.size
        self.ground, self.samples, self.spread, self.flats = D.d["ground"], {}, {}, {}
        self.blank(self.c, self.ground["wall"])
        self.faces = None                          # 타일로 까는 방의 벽: (타일 그룹 넷, 조금도 못 걷는 그림 번호들)
        if self.ground["tileset"] in WALLS:
            tiles, groups = scmap.tileset_tiles(self.c, self.ground["tileset"]), WALLS[self.ground["tileset"]]
            look = [v for v in range(16) if all((t := tiles.get(g << 4 | v)) and (n > 1 or not t[4]) for n, g in enumerate(groups))]
            self.faces = (groups, look[:4]) if look else None
        self.stats = {v["name"]: v for v in json.loads(self.c.run("unit-stats", self.c.install, "--json")).values()}

    def blank(self, c, terrain):
        c.run("new", c.path, str(self.w), str(self.h), str(self.ground["tileset"]), "--install", c.install, "--terrain", str(terrain))

    def terrain(self):
        """벽으로 덮인 맵에 방을 파고, 문마다 한 칸 너비 두 칸 깊이의 홈을, 걷는 길마다 곧은 통로를 만든다.
        방은 지형 붓(isom)이나 타일(rect)로 깐다. 붓은 벽 조각이 자연스럽고, 타일은 네모반듯하고 벽이 얇다."""
        g, D = self.ground, self.D
        floor_of = lambda r: D.d["rooms"][r].get("floor", g["floor"])
        for c, rect in enumerate(D.cells):
            r = D.room_of[c]
            if not D.painted(r):
                self.c.isom_batch(self.strokes(self.fitted(rect, floor_of(r)), floor_of(r), self.corners(c, D.d["rooms"][r].get("cut", 0))))
        flat = lambda p: (c := D.cell_at((p["rect"][0] + p["rect"][2] // 2, p["rect"][1] + p["rect"][3] // 2))) is not None and D.painted(D.room_of[c])
        for p in g.get("patches", []):
            if not flat(p):
                self.c.isom_batch(self.strokes(p["rect"], p["terrain"]))
        rows = lambda rect: [(x, y) for y in range(rect[1], rect[1] + rect[3]) for x in range(rect[0], rect[0] + rect[2])]
        for r in range(len(D.d["rooms"])):
            if D.painted(r):
                floor = {t for c, rect in enumerate(D.cells) if D.room_of[c] == r for t in rows(rect)}
                self.lay({**self.walls(floor), **{t: self.flat(floor_of(r), *t) for t in floor},
                          **{t: self.flat(p["terrain"], *t) for p in g.get("patches", []) if flat(p) for t in rows(p["rect"]) if t in floor}})
        # 벽 조각은 만들 때마다 달라져 문 앞까지 번지기도 한다. 문 앞 세 칸 너비는 걸을 수 있을 때까지 바닥으로 튼다.
        grid = scmap.walk_grid(self.c, g["tileset"], 0, 0, self.w, self.h)
        mine = {t for c in range(len(D.cells)) for t in self.reach(grid, D.middle(c))}
        block = int(g["block"], 16) if g.get("block") else self.sample(g["wall"])
        piece = lambda s, t: self.face(*t) if D.painted(D.room_of[s["cell"]]) and self.faces else block
        new = {}
        for s in D.sides:
            (dx, dy), (x, y) = s["wall"], s["mouth"]
            floor = floor_of(D.room_of[s["cell"]])
            for deep in range(4):
                shut = [t for wide in (-1, 0, 1) if not self.open(grid, t := (x - dx * deep + dy * wide, y - dy * deep + dx * wide))]
                new.update({t: self.flat(floor, *t) for t in shut})
                if deep and not shut:
                    break
        # 튼 바닥 옆이 걸을 수 있는 벽 지형이면 그리로 샌다. 방이 아니던 칸은 막는 조각으로 바꾼다.
        near = {(x + a, y + b) for x, y in new for a in (-1, 0, 1) for b in (-1, 0, 1)} - set(new) - mine
        for x, y in near:
            if 0 <= x < self.w and 0 <= y < self.h and any(any(grid[my][x * 4:x * 4 + 4]) for my in range(y * 4, y * 4 + 4)):
                new[x, y] = block
        # 문: 바닥 두 칸을 못 걷는 벽 조각(block)이 ㄷ자로 두른다. 문은 다른 바닥(mat)이라 눈에 띈다.
        for s in D.sides:
            (dx, dy), (x, y) = s["wall"], s["in"]
            for deep in (-1, 0, 1) if not s["walk"] else ():      # 나오는 칸, 들어가는 칸, 그 뒤 벽
                for wide in (-1, 0, 1):
                    t = x + dx * deep + dy * wide, y + dy * deep + dx * wide
                    new[t] = self.flat(g["mat"], *t) if wide == 0 and deep <= 0 else piece(s, t)
        # 걷는 길: 두 방 사이를 곧게 뚫고 양옆을 막는다
        for k, (x, y, w, h) in D.necks.items():
            a, along = D.sides[2 * k], D.sides[2 * k]["wall"][0] != 0
            for t in rows((x, y - 1, w, h + 2) if along else (x - 1, y, w + 2, h)):
                inside = x <= t[0] < x + w and y <= t[1] < y + h
                new[t] = self.flat(g["mat"], *t) if inside else piece(a, t)
        self.lay(new)

    def lay(self, tiles):
        """타일 여러 칸을 한 번에 놓는다."""
        tiles = {t: v for t, v in tiles.items() if 0 <= t[0] < self.w and 0 <= t[1] < self.h}
        if tiles:
            xs, ys = [x for x, _y in tiles], [y for _x, y in tiles]
            x0, y0 = min(xs), min(ys)
            grid = self.c.tiles(x0, y0, max(xs) - x0 + 1, max(ys) - y0 + 1)
            for (x, y), v in tiles.items():
                grid[y - y0][x - x0] = v
            self.c.paste_tiles(x0, y0, grid)

    def flat(self, terrain, x, y):
        """평평한 바닥의 (x, y) 칸 타일. 그 지형으로 깐 맵의 같은 짝수·홀수 줄에서 떠 온다. 가로 두 칸이 한 짝이라 그래야 그림이 이어진다."""
        if terrain not in self.flats:
            with tempfile.TemporaryDirectory() as tmp:
                c = Cli(os.path.join(tmp, "one.scx"))
                self.blank(c, terrain)
                self.flats[terrain] = c.tiles(8, 8, 48, 48)
        return self.flats[terrain][y % 48][x % 48]

    def walls(self, floor):
        """타일로 깐 방을 두르는 벽: 둘레 한 줄과, 아래쪽 벽 밑의 받침 한 줄. 벽 그림이 없는 타일셋은 block 조각으로 두른다."""
        ring = {(x + a, y + b) for x, y in floor for a in (-1, 0, 1) for b in (-1, 0, 1)} - floor
        g = self.ground
        if not self.faces:
            return dict.fromkeys(ring, int(g["block"], 16) if g.get("block") else self.sample(g["wall"]))
        base = {(x, y + 1) for x, y in ring if (x, y + 1) not in ring | floor}
        return {**{t: self.face(*t) for t in ring}, **{t: self.face(*t, 2) for t in base}}

    def face(self, x, y, base=0):
        look = self.faces[1]
        return self.faces[0][x % 2 + base] << 4 | look[x // 2 * 7 % len(look)]

    def fitted(self, rect, floor):
        """칠한 네모보다 바닥이 번지는 만큼 미리 뺀다. 벽과 바닥 짝마다 다르므로 한 번 칠해 보고 잰다."""
        if floor not in self.spread:
            with tempfile.TemporaryDirectory() as tmp:
                c = Cli(os.path.join(tmp, "one.scx"))
                self.blank(c, self.ground["wall"])
                w, h, spots = 14, 11, [(8, 8), (38, 8), (8, 38), (38, 38)]
                for x, y in spots:                 # 벽 조각이 그때그때 달라 네 번 칠해 가장 많이 번진 것을 쓴다
                    c.isom_batch(self.strokes((x, y, w, h), floor))
                grid = scmap.walk_grid(c, self.ground["tileset"], 0, 0, 64, 64)

            def far(at, step):                     # 가운데에서 그 방향으로 몇 타일까지 걸어가는지
                n = 0
                while n < 20 and 0 <= at[0] < 64 and 0 <= at[1] < 64 and all(grid[my][mx] for my in range(at[1] * 4 + 1, at[1] * 4 + 3) for mx in range(at[0] * 4 + 1, at[0] * 4 + 3)):
                    at, n = (at[0] + step[0], at[1] + step[1]), n + 1
                return n - 1
            mid = lambda v: sorted(v)[len(v) // 2]
            four = [(mid([far((x + 7, y + k), (-1, 0)) for k in range(3, 8)]) - 7, mid([far((x + k, y + 5), (0, -1)) for k in range(4, 10)]) - 5,
                     mid([far((x + 7, y + k), (1, 0)) for k in range(3, 8)]) - (w - 8), mid([far((x + k, y + 5), (0, 1)) for k in range(4, 10)]) - (h - 6))
                    for x, y in spots]
            self.spread[floor] = [max(0, min(3, max(side))) for side in zip(*four)]
        (x, y, w, h), (left, top, right, low) = rect, self.spread[floor]
        return x + left, y + top, max(2, w - left - right), max(2, h - top - low)

    def corners(self, cell, cut):
        """깎을 모서리. 같은 방의 다른 네모와 맞닿은 모서리는 깎지 않는다."""
        if not cut:
            return []
        x, y, w, h = self.D.cells[cell]
        near = [r for c, r in enumerate(self.D.cells) if c != cell and self.D.room_of[c] == self.D.room_of[cell]]
        return [(a, b, cut) for a in (x, x + w - 1) for b in (y, y + h - 1)
                if not any(u - 2 <= a < u + p + 2 and v - 2 <= b < v + q + 2 for u, v, p, q in near)]

    @staticmethod
    def strokes(rect, kind, corners=()):
        a, b, w, h = rect
        return [(x, y, kind, 1) for y in range(b, b + h) for x in range(a - a % 2, a + w, 2)
                if (x // 2 + y) % 2 == 0 and not any(abs(x - u) / 2 + abs(y - v) < cut for u, v, cut in corners)]

    @staticmethod
    def open(grid, t):
        return all(all(grid[my][t[0] * 4:t[0] * 4 + 4]) for my in range(t[1] * 4, t[1] * 4 + 4))

    def sample(self, terrain):
        """그 지형으로 깐 땅의 타일 하나."""
        if terrain not in self.samples:
            with tempfile.TemporaryDirectory() as tmp:
                c = Cli(os.path.join(tmp, "one.scx"))
                self.blank(c, terrain)
                self.samples[terrain] = c.tiles(10, 10, 1, 1)[0][0]
        return self.samples[terrain]

    def middle(self, unit, at):
        """타일 at 에 놓았을 때 몸 가운데의 픽셀. put 이 놓는 자리와 같다."""
        st = self.stats[unit]
        return at[0] * 32 + st["place_w"] % 2 * 16, at[1] * 32 + st["place_h"] % 2 * 16

    def fits(self, grid, unit, at):
        """몸이 벽에 안 닿는가. 칸이 비어 있어도 몸이 옆 칸으로 넘어가면(드라군은 오른쪽과 아래로 16픽셀) 시작할 때
        "유닛을 놓을 수 없다" 는 글이 뜨고 안 나온다. 줍는 물건은 몸이 작아 칸만 본다."""
        return spawn_spots.stands(grid, self.stats[unit]["body"], *self.middle(unit, at))

    def free_tile(self, grid, unit, at):
        """그 유닛이 설 수 있는 가장 가까운 칸을 알려 주는 말."""
        x, y = at
        near = sorted(((x + a, y + b) for a in range(-8, 9) for b in range(-8, 9)), key=lambda t: (t[0] - x) ** 2 + (t[1] - y) ** 2)
        good = next((t for t in near if self.D.cell_at(t) is not None and self.open(grid, t) and self.fits(grid, unit, t)), None) if self.D.cell_at(at) is not None else None
        return f"가까운 빈 자리는 {list(good)} 입니다." if good else "방 가운데 쪽으로 옮기세요."

    def settle(self, grid):
        """움직이는 유닛의 자리가 벽 조각에 걸리면 두 칸 안에서 옮긴다. 벽 조각은 만들 때마다 달라진다."""
        D, taken, moved = self.D, {t for s in self.D.sides for t in (s["in"], s["out"], s["mouth"])}, 0
        for unit, spots in [(D.runner["unit"], [D.d["starts"]]), *[(p["unit"], p) for p in [*D.d["props"], *[p for _n, _i, p in D.later()]]],
                            *([(D.vaccine["unit"], [D.vaccine["spots"]])] if D.vaccine else [])]:
            for box, key in ([(spots[0], i) for i in range(len(spots[0]))] if isinstance(spots, list) else [(spots, "at")]):
                x, y = box[key]
                cell = D.cell_at((x, y))
                inside = self.reach(grid, D.middle(cell)) if cell is not None else {}
                wide = 2 if self.stats[unit]["place_w"] > 1 else 1
                near = sorted(((x + a, y + b) for a in range(-2, 3) for b in range(-2, 3)), key=lambda t: abs(t[0] - x) + abs(t[1] - y))
                good = next((t for t in near if self.fits(grid, unit, t) and all((q := (t[0] - k, t[1])) in inside and q not in taken and self.open(grid, q)
                                                    for k in range(wide))), None)
                if good:
                    moved += list(good) != [x, y]
                    box[key] = list(good)
                    taken |= {(good[0] - k, good[1]) for k in range(wide)}
        for _where, _unit, _name, exits, _loc in D.pads():                # 비콘은 세 칸 너비가 다 걸을 수 있어야 한다
            for i, (x, y) in enumerate(exits):
                cell = D.cell_at((x, y))
                inside = self.reach(grid, D.middle(cell)) if cell is not None else {}
                near = sorted(((x + a, y + b) for a in range(-2, 3) for b in range(-2, 3)), key=lambda t: abs(t[0] - x) + abs(t[1] - y))
                good = next((t for t in near if all(q in inside and q not in taken and self.open(grid, q) for q in scmap.footprint_cells(*t, *PAD))), None)
                if good:
                    moved += list(good) != [x, y]
                    exits[i] = list(good)
        return moved

    def put(self, unit, at, owner):
        spot = self.c.nearest_legal(unit, at[0], at[1], self.w, self.h)
        if spot != tuple(at):
            raise Refused([("지형", f"{unit} {list(at)}", f"놓을 수 없습니다. 가까운 빈 자리는 {spot} 입니다.")])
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
        c.set_map_name(plain(t["title"]), plain(t["description"] + (" " + self.D.rush["text"]["description"] if self.D.rush else "")))
        for n in range(1, 9):
            # 빌릴 유닛의 주인(P7)은 중립이다. 컴퓨터로 두면 동맹 트리거가 돌기 전에 곁의 대원을 때리기 시작한다.
            c.edit("player", "set", c.path, str(n), "--race", "저그" if n == 8 else "테란",
                   "--slot", "열림" if n <= len(self.D.humans) else "사용 안 함" if n < 7 else "중립" if n == 7 else "컴퓨터", "--force", "2" if n == 8 else "1")
        for n, key in ((1, "crew"), (2, "infected")):
            c.edit("force", "set", c.path, str(n), "--name", plain(t[key]), "--allied-victory", "off",
                   "--shared-vision", "off", "--randomize-start", "off",
                   "--random-allies", "on" if n == 1 else "off")     # 이름과 달리 "같은 세력은 동맹으로 시작" 이다

    def abilities(self):
        c, D = self.c, self.D
        base = ["--uses-default", "none", "--buildable", "none"]
        cost = ["--shields", "0", "--minerals", "0", "--gas", "0", "--build-time", "1"]
        for spec, name in [(D.runner, D.runner["name"]), *[(f, f["name"]) for f in D.forms], *[(b, b["name"]) for b in D.blockers]]:
            c.edit("unitdef", "set", c.path, spec["unit"], "--default", "off", "--hp", str(spec["hp"]),
                   "--armor", str(spec.get("armor", 0)), "--name", plain(name), *cost, *base)
        for unit, name in [*[(s["unit"], s["name"]) for s in D.d.get("scenery", [])], *[(unit, name) for _where, unit, name in D.extras()]]:
            # "기본값 사용" 을 켜 두면 게임이 이름까지 건너뛴다. 끄면 능력치도 맵의 것을 쓰므로 원래 값을 함께 적는다
            row = self.stats[unit]
            c.edit("unitdef", "set", c.path, unit, "--default", "off", "--name", plain(name), "--hp", str(row["hp"]),
                   "--shields", str(row["shields"]), "--armor", str(row["armor"]), "--build-time", str(row["build_time"]),
                   "--minerals", str(row["minerals"]), "--gas", str(row["gas"]), *base)
        # 모든 무기 피해를 원래 값으로 덮는다. 바꾼 피해는 이 뒤에 damage() 가 적는다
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
            st, cell = self.stats[s["unit"]], self.D.cell_at(s["at"])
            under = scmap.footprint_cells(*s["at"], st["place_w"], st["place_h"])
            before = {(x, y): self.c.tiles(x, y, 1, 1)[0][0] for x, y in under}
            self.c.stamp_footprint(s["unit"], *s["at"])
            self.put(s["unit"], s["at"], 7)
            if cell is not None and self.D.painted(self.D.room_of[cell]):
                self.lay(before)                   # 놓을 수 있는지 본 뒤 바닥 그림을 되돌린다. 게임은 미리 놓은 건물의 바닥을 따지지 않는다
        for p in d["props"]:
            self.put(p["unit"], p["at"], 7)
        for _where, unit, _name, rows, _loc in self.D.pads():
            for at in rows:
                self.put(unit, at, 7)
        still = {s["unit"] for s in d.get("scenery", [])}
        for unit in self.c.units():
            if unit["type_name"] in still:
                self.c.edit("unit", "set", self.c.path, str(unit["index"]), "--invincible", "on")

    def locations(self):
        D = self.D
        for i, at in enumerate(D.d["starts"], 1):
            self.around(f"body {i}", at, 2)
            self.around(f"reach {i}", at, 2 if D.rules["borrow"] == "near" else 3)
        self.around("start", D.d["starts"][0], 3)
        self.around("nest", D.d["nest"], 3)
        for n, e in enumerate(D.events):
            if "instead" in e:
                self.around(f"turn {n}", D.d["nest"], 1)
        for h in D.hunters:                        # 컴퓨터 술래마다 쫓는 대원에게 붙는다
            self.around(f"prey {h}", D.d["starts"][0], 1)
        for k, neck in D.necks.items():
            self.area(f"neck {k}", *neck)
        for n, i, p in D.later():
            self.area(f"drop {n}.{i}", *p["at"], 1, 1)
        for c, (x, y, w, h) in enumerate(D.cells):
            self.area(f"cell {c}", x - 1, y - 1, w + 2, h + 2)
            self.around(f"spot {c}", D.middle(c), 2)
        for i, s in enumerate(D.sides):
            if not s["walk"]:                      # 걷는 길은 옮기지 않으니 드나드는 칸이 필요 없다
                self.area(f"door {i}", *s["in"], 1, 1)
                self.area(f"exit {i}", *s["out"], 1, 1)
            self.area(f"mouth {i}", *s["mouth"], 1, 1)
            self.around(f"front {i}", s["mouth"], 3)
        if D.vaccine:                              # "vaccine" 은 놓인 물건을 따라간다
            self.around("vaccine", D.vaccine["spots"][0], 2)
            for k, at in enumerate(D.vaccine["spots"]):
                self.around(f"vaccine {k}", at, 1)
            if D.outside is not None:
                self.around("back", D.vaccine["exit"]["back"], 2)
        for _where, _unit, _name, rows, loc in D.pads():
            for m, (x, y) in enumerate(rows):
                self.area(f"{loc} {m}", x - PAD[0] // 2, y - PAD[1] // 2, *PAD)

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
        got = collections.Counter((x // 4, y // 4) for x, y in seen)
        got.fine = seen
        return got

    def islands(self, fine):
        """방 안에 떠 있는 못 걷는 덩어리와 그 크기(타일). 마린이 지날 틈이 없으면 벽에 붙은 것으로 본다."""
        body = {(x, y) for x, y in fine if all((x + a, y + b) in fine for a in (-1, 0, 1) for b in (-1, 0, 1))}
        if not body:
            return []
        x0, x1 = min(x for x, _y in body) - 1, max(x for x, _y in body) + 1
        y0, y1 = min(y for _x, y in body) - 1, max(y for _x, y in body) + 1
        left, out = {(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)} - body, []
        while left:
            queue = [left.pop()]
            box, edge = [*queue[0], *queue[0]], False
            while queue:
                x, y = queue.pop()
                box = [min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)]
                edge = edge or x in (x0, x1) or y in (y0, y1)
                for q in ((x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                    if q in left:
                        left.remove(q)
                        queue.append(q)
            if not edge:                           # 몸 너비만큼 부풀린 것을 도로 뺀다
                out.append(((box[0] + box[2]) // 8, (box[1] + box[3]) // 8, (max(box[2] - box[0], box[3] - box[1]) - 1) / 4))
        return out

    def ground_problems(self, grid):
        """지형을 실제로 만들어 봐야 아는 문제."""
        D, bad = self.D, []
        say = lambda where, why: bad.append(("지형", where, why))
        room = lambda c: f"rooms[{D.room_of[c]}]"
        name = lambda c: D.d["rooms"][D.room_of[c]]["name"]
        lanes = {(x, y) for a, b, w, h in D.necks.values() for x in range(a, a + w) for y in range(b, b + h)}
        inside = [self.reach(grid, D.middle(c), lanes) for c in range(len(D.cells))]      # 걷는 길은 막아 놓고 본다. 그 밖에 이어지면 샌 것이다
        for c, got in enumerate(inside):
            if len(got) < 20:
                say(room(c), f"'{name(c)}' 한가운데 {D.middle(c)} 가 막혔습니다. 네모가 좁거나, 건물(scenery)이나 못 걷는 무늬(patches)가 있습니다.")
        leaks = []
        for a in range(len(D.cells)):
            for b in range(a):
                joined, same = D.middle(b) in inside[a], D.room_of[a] == D.room_of[b]
                if same and not joined:
                    say(room(a), f"'{name(a)}' 의 네모 둘이 이어지지 않습니다. 서로 네 칸 이상 맞닿게 하세요.")
                if joined and not same:
                    leaks.append((D.room_of[b], D.room_of[a]))
        if leaks:                                  # 방이 합쳐졌으면 문과 장애물 검사는 뜻이 없다
            leaks = sorted(set(leaks))
            names = [r["name"] for r in D.d["rooms"]]
            shown = ", ".join(f"rooms[{a}] {names[a]}-rooms[{b}] {names[b]}" for a, b in leaks[:4])
            many = len(leaks) > len(names)
            say("ground.wall" if many else "rooms[].rects", f"벽이 뚫려 이어진 방이 {len(leaks)}쌍입니다({shown}{' 등' if len(leaks) > 4 else ''}). "
                + ("이 벽 지형은 방을 끊지 못합니다. NOTES.md '타일셋별 바닥' 에서 다른 짝을 고르세요." if many else "방 사이를 여섯 칸 이상 떼세요."))
            return bad
        for i, s in enumerate(D.sides):
            here = f"doors[{s['door']}].{s['end']}"
            if s["mouth"] not in inside[s["cell"]]:
                say(here, f"'{name(s['cell'])}' 에서 문 앞 {list(s['mouth'])} 까지 걸어갈 수 없습니다. 깎인 모서리나 건물에서 떨어지게 옮기세요.")
                continue
            if s["walk"]:
                other = D.sides[i ^ 1]
                got = self.reach(grid, s["out"], {(x + a, y + b) for x, y in (s["mouth"], other["mouth"]) for a in range(-3, 4) for b in range(-3, 4)} - lanes)
                if other["out"] not in got:
                    say(here, "걷는 길이 저쪽 방까지 이어지지 않습니다. ground.mat 이 걸을 수 있는 바닥인지 보세요.")
                elif len(set(got) - lanes) > 4:
                    say(here, "걷는 길 옆으로 샙니다. ground.block 이 못 걷는 조각인지 보세요.")
                continue
            nook = self.reach(grid, s["out"], [s["mouth"]])
            if s["in"] not in nook:
                say(here, f"문 안쪽 {list(s['in'])} 까지 걸어갈 수 없습니다. ground.mat 이 걸을 수 있는 바닥인지 보세요.")
            elif len(nook) > 4:
                say(here, "문 앞을 막아도 옆으로 샙니다. ground.block 이 못 걷는 조각인지 보고, 문을 한 칸 옮기세요.")
        seen = set()
        for c, got in enumerate(inside):
            for x, y, size in self.islands(got.fine) if D.room_of[c] not in seen else ():
                if size >= 2:
                    say(room(c), f"'{name(c)}' 의 ({x}, {y}) 에 빙빙 돌 수 있는 {size:.1f}칸짜리 장애물이 있습니다. 속도가 같은 술래는 못 잡으니 벽에 붙이거나 없애세요.")
            seen.add(D.room_of[c])
        walkable = sum(map(sum, grid)) / (self.w * self.h * 16)
        if walkable < 0.34:
            say("ground.wall", f"걸을 수 있는 땅이 {walkable:.0%} 입니다. 34% 아래면 게임이 튕길 수 있습니다. 방을 키우거나 맵을 줄이거나, 걸을 수 있는 벽 지형을 고르세요.")
        floor = sum(w * h for _x, _y, w, h in D.cells) / self.w / self.h
        if floor < 0.2:
            bad.append(("알림", "rooms", f"방이 맵의 {floor:.0%} 입니다. 빈 곳이 많아 보일 수 있습니다."))
        for i, p in enumerate(D.d["props"]):
            if D.cell_at(p["at"]) is not None and tuple(p["at"]) not in inside[D.cell_at(p["at"])]:
                say(f"props[{i}].at", f"{p['unit']} {p['at']} 에 걸어갈 수 없습니다. 벽에서 한 칸 더 떼세요.")
        for where, unit, at in [*[(f"props[{i}].at", p["unit"], p["at"]) for i, p in enumerate(D.d["props"])],
                                *[(f"events[].props[{i}].at", p["unit"], p["at"]) for _n, i, p in D.later()],
                                *[(f"starts[{i}]", D.runner["unit"], at) for i, at in enumerate(D.d["starts"])]]:
            if not self.fits(grid, unit, at):
                say(where, f"{unit} {list(at)} 의 몸이 벽에 닿아 게임에서 안 나옵니다. {self.free_tile(grid, unit, at)}")
        for where, rows, size in [*[(f"{where}.at", rows, PAD) for where, _u, _n, rows, _l in D.pads()],
                                  *([("options.vaccine.spots", D.vaccine["spots"], (1, 1))] if D.vaccine else []),
                                  *([("options.vaccine.exit.back", [D.vaccine["exit"]["back"]], (2, 2))] if D.outside is not None else [])]:
            for i, at in enumerate(rows):
                if D.cell_at(at) is not None and not all(t in inside[D.cell_at(at)] and self.open(grid, t) for t in scmap.footprint_cells(*at, *size)):
                    say(f"{where}[{i}]", f"{at} 에 걸어갈 수 없습니다. 벽이나 건물에서 더 떼세요.")
        return bad

    def sound_problems(self):
        """설치본에 없는 소리는 게임에서 조용히 안 난다."""
        bad = []
        for key, (path, _ms) in self.D.d["sounds"].items():
            if path.lower().startswith("staredit"):
                bad.append(("소리", f"sounds.{key}", "맵에 따로 넣는 소리입니다. 스타에 원래 있는 sound\\... 경로를 쓰세요."))
            else:
                try:
                    self.c.run("has-asset", self.c.install, path)
                except CliError:                   # 없으면 실패로 끝난다
                    bad.append(("소리", f"sounds.{key}", f"설치본에 {path} 가 없습니다. splash-cli has-asset 으로 있는 소리를 찾아 적으세요."))
        return bad

    def keep(self, out):
        """거절된 설계의 지형과 유닛을 볼 수 있게 남긴다. 트리거는 넣지 않는다."""
        path = re.sub(r"(\.sc[mx])?$", "-거절됨.scx", out, count=1)
        self.c.set_map_name("거절된 설계 (하지 마세요)", "지형과 배치를 눈으로 보려고 남긴 맵입니다.")
        for s in self.D.d.get("scenery", []):
            self.c.stamp_footprint(s["unit"], *s["at"])
        for unit, at, owner in [*[(self.D.runner["unit"], a, i + 1) for i, a in enumerate(self.D.d["starts"][:6])],
                                *[(x["unit"], x["at"], 7) for x in [*self.D.d["props"], *self.D.d.get("scenery", [])]],
                                *[(unit, a, 7) for _w, unit, _n, rows, _l in self.D.pads() for a in rows]]:
            try:
                self.c.place(unit, *at, owner)
            except CliError:
                pass
        shutil.copyfile(self.c.path, path)
        return path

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
        acts = [f'Mission Objectives("{rich(script.goals, **script.values)}")', f'Show Portrait("{self.D.runner["unit"]}", 0)']
        for line in [*self.t["briefing"], *([self.D.vaccine["text"]["briefing"]] if self.D.vaccine else [])]:
            acts += [f'Text Message("{rich(line, **script.values)}", 6000)', "Wait(6000)"]
        self.c.apply_briefing('Briefing("All players"){\n' + "".join(f"\t{a};\n" for a in acts) + "}")
        return text

    def damage(self):
        """무기 피해를 적는다. CLI 에 이 명령이 없어 CHK 의 UNIx 를 고쳐 다시 싼다."""
        D, hits = self.D, {}
        for spec in (D.runner, *D.forms):
            weapon = self.stats[spec["unit"]]["ground_weapon"] if spec["unit"] in FACTS and FACTS[spec["unit"]][1] else weapon_of(spec["unit"])
            if weapon is not None:
                hits[weapon] = spec["damage"]
        for b in D.blockers:                          # 막는 유닛은 damage 를 적지 않으면 때리지 못한다. 포탑이 따로인 유닛은 포탑 무기도 본다
            row = self.stats[b["unit"]]
            by_id = json.loads(self.c.run("unit-stats", self.c.install, "--json"))
            for part in (row, by_id.get(str(row["subunit1"]), {})):
                for kind in ("ground_weapon", "air_weapon"):
                    if part.get(kind, 130) < 130:
                        hits.setdefault(part[kind], b.get("damage", 0) if kind == "ground_weapon" else 0)
        with tempfile.TemporaryDirectory() as tmp:
            chk, new = os.path.join(tmp, "a.chk"), os.path.join(tmp, "a.scx")
            self.c.run("chk", self.c.path, chk)
            with open(chk, "rb") as f:
                raw = bytearray(f.read())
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

    def saved_problems(self):
        """저장한 맵을 다시 읽어 설계와 견준다. 수치가 조용히 바뀐 맵을 내보내지 않는다."""
        D, bad = self.D, []
        with tempfile.TemporaryDirectory() as tmp:
            chk = os.path.join(tmp, "a.chk")
            self.c.run("chk", self.c.path, chk)
            with open(chk, "rb") as f:
                raw = f.read()
        part, pos = {}, 0
        while pos + 8 <= len(raw):
            size = struct.unpack_from("<i", raw, pos + 4)[0]
            part[raw[pos:pos + 4]] = raw[pos + 8:pos + 8 + size]
            pos += 8 + size
        same = lambda where, want, got: want == got or bad.append(("저장", where, f"설계는 {want} 인데 맵에는 {got} 입니다."))
        same("size", tuple(D.size), struct.unpack_from("<HH", part[b"DIM "]))
        ids = {v["name"]: int(k) for k, v in json.loads(self.c.run("unit-stats", self.c.install, "--json")).items()}
        # 첫 순간부터 싸우지 않는지. 트리거로 맺는 동맹은 유닛이 이미 때리기 시작한 뒤라 늦다
        # 놓은 유닛과 트리거가 만드는 유닛이 벽에 걸려 안 나오는 자리가 없는지. 더 얹은 것까지 저장한 맵에서 본다
        ground = scmap.walk_grid(self.c, self.ground["tileset"], 0, 0, self.w, self.h)
        for u in self.c.units():
            row = self.stats.get(u["type_name"])
            if row and not row["flags"] & 1 and not row["flyer"] and not spawn_spots.stands(ground, row["body"], u["x"], u["y"]):
                at = (u["x"] // 32, u["y"] // 32)
                bad.append(("지형", f"{u['type_name']} {list(at)}", f"몸이 벽에 닿아 게임에서 안 나옵니다. {self.free_tile(ground, u['type_name'], at)}"))
        for k in spawn_spots.find(self.c.path):
            how = "가로 %+d, 세로 %+d 픽셀 옮기면 됩니다." % k["move"] if k["move"] else "가까이에 설 땅이 없습니다. 방 가운데 쪽으로 옮기세요."
            bad.append(("지형", f"로케이션 {k['name']}", f"여기서 만드는 {', '.join(k['units'])} 이 벽에 걸려 안 나옵니다. {how}"))
        same("P7 자리(중립 7)", 7, part[b"OWNR"][6])
        same("세력 1 이 동맹으로 시작", 2, part[b"FORC"][16] & 2)
        same("P1~P7 의 세력", {0}, set(part[b"FORC"][:7]))
        x = part[b"UNIx"]
        for where, spec in [("runner", D.runner), *[(f"forms[{i}]", f) for i, f in enumerate(D.forms)],
                            *[(f"blockers[{i}]", b) for i, b in enumerate(D.blockers)]]:
            u = ids[spec["unit"]]
            same(where + ".hp", round(spec["hp"] * 256), struct.unpack_from("<I", x, 228 + 4 * u)[0])
            same(where + ".armor", spec.get("armor", 0), x[228 + 912 + 456 + u])
            same(where + " 기본값", 0, x[u])
            weapon = self.stats[spec["unit"]]["ground_weapon"]
            weapon = weapon if weapon < 130 else weapon_of(spec["unit"])
            if "damage" in spec and weapon is not None:
                same(where + ".damage", spec["damage"], struct.unpack_from("<H", x, 3648 + 2 * weapon)[0])
        for where, unit in [*[(f"scenery[{i}]", s["unit"]) for i, s in enumerate(D.d.get("scenery", []))], *[(where, unit) for where, unit, _n in D.extras()]]:
            u, row = ids[unit], self.stats[unit]
            same(f"{where} 체력·방패·방어력", (row["hp"] * 256, row["shields"], row["armor"]),
                 (struct.unpack_from("<I", x, 228 + 4 * u)[0], struct.unpack_from("<H", x, 228 + 912 + 2 * u)[0], x[228 + 912 + 456 + u]))
        named, hidden = named_units(x)
        kinds = {u: name for name, u in ids.items()}
        bad += [("이름", kinds[u], "지은 이름이 게임에 안 나옵니다. unitdef set --default off 와 능력치를 함께 적으세요.") for u in sorted(hidden)]
        for spec in [D.runner, *D.forms, *D.blockers, *D.d.get("scenery", []), *[{"unit": unit} for _w, unit, _n in D.extras()]]:
            same(f"{spec['unit']} 에 지은 이름이 있다", True, ids[spec["unit"]] in named)
        got = collections.Counter()
        for k in range(0, len(part[b"UNIT"]), 36):
            px, py, kind = struct.unpack_from("<HHH", part[b"UNIT"], k + 4)
            got[kind, px // 32, py // 32, part[b"UNIT"][k + 16] + 1] += 1
        for where, unit, at, owner in [*[(f"starts[{i}]", D.runner["unit"], a, i + 1) for i, a in enumerate(D.d["starts"])],
                                       *[(f"props[{i}]", p["unit"], p["at"], 7) for i, p in enumerate(D.d["props"])],
                                       *[(f"scenery[{i}]", s["unit"], s["at"], 7) for i, s in enumerate(D.d.get("scenery", []))],
                                       *[(f"{where}.at[{i}]", unit, a, 7) for where, unit, _n, rows, _l in D.pads() for i, a in enumerate(rows)]]:
            same(where, 1, got[ids[unit], *at, owner])
        boxes = {struct.unpack_from("<4I", part[b"MRGN"], k) for k in range(0, len(part[b"MRGN"]), 20)}
        for s in D.sides:
            for key in ("mouth",) if s["walk"] else ("in", "out", "mouth"):
                a, b = s[key]
                same(f"doors[{s['door']}].{s['end']} 로케이션({key})", True, (a * 32, b * 32, a * 32 + 32, b * 32 + 32) in boxes)
        for where, rows, (w, h) in [*[(f"{where}.at", rows, PAD) for where, _u, _n, rows, _l in D.pads()], ("events[].props", [p["at"] for _n, _i, p in D.later()], (1, 1)),
                                    *([("options.vaccine.spots", D.vaccine["spots"], (1, 1))] if D.vaccine else [])]:
            for i, (a, b) in enumerate(rows):
                a, b = a - w // 2, b - h // 2
                same(f"{where}[{i}] 로케이션", True, (a * 32, b * 32, (a + w) * 32, (b + h) * 32) in boxes)
        text = self.c.trigger_text()
        # EUD 는 eud_rush 가 적기로 한 것만 있고, 그 자리를 함께 쓰는 유닛이 맵에 없어야 한다
        memory = [tuple(int(v, 0) for v in row) for row in re.findall(r"Set Memory Masked\((\w+), Set To, (\w+), (\w+)\)", text)]
        same("eud_rush 의 메모리 자리", (sorted(rush_memory(D)), len(rush_memory(D))), (sorted(memory), len(re.findall(r"\bMemory\b", text))))
        if D.rush:
            for f in D.forms:
                same(f"{f['unit']} 의 flingy 번호", flingy(f["unit"])[0], self.stats[f["unit"]]["flingy"])
            fast = {flingy(f["unit"])[0]: f["unit"] for f in D.forms[1:]}
            made = {kinds[kind] for kind, *_ in got if kind in kinds} | set(re.findall(r'Create Unit\("[^"]+", "([^"]+)"', text))
            for unit in sorted(made):
                if self.stats[unit]["flingy"] in fast and unit != fast[self.stats[unit]["flingy"]]:
                    bad.append(("선택 항목", "options.eud_rush.speeds", f"{unit} 도 {fast[self.stats[unit]['flingy']]} 과 함께 빨라집니다. 다른 유닛을 쓰세요."))
        same("numbers.scatter, survive, goal.last", {*(D.clock.values() if D.timed else [D.clock["scatter"]]), *([D.last] if D.last else [])}, {int(v) for v in re.findall(r"Set Countdown Timer\(Set To, (\d+)\)", text)})
        for block in text.split("Trigger(")[1:]:       # 시계를 보거나 맞추는 트리거가 말하는 시간은 그 시계와 같아야 한다
            clocks = {int(v) for v in re.findall(r"Countdown Timer\((?:Set To|At most), (\d+)\)", block)} - {0}
            for line in re.findall(r"^\s*Display Text Message\((.*)\);", block, re.M) if clocks else ():
                for t in told_times(line):
                    if t not in clocks:
                        bad.append(("시계", "저장한 트리거", f"글에는 {shown(t)} 인데 시계는 {', '.join(map(shown, sorted(clocks)))} 입니다: {line[:80]}"))
        return bad


def named_units(x):
    """UNIx 에서 이름을 지은 유닛 번호와, 그 가운데 "기본값 사용" 이 켜져 게임에 원래 이름이 나오는 번호."""
    named = {u for u in range(228) if struct.unpack_from("<H", x, 228 * 14 + 2 * u)[0]}
    return named, {u for u in named if x[u]}


# ------------------------------------------------------------------ 옵션

def read(path):
    """설계를 읽는다. 같은 칸을 두 번 적으면 JSON 은 말없이 마지막 값만 남기므로 거절한다."""
    twice = []

    def once(pairs):
        count = collections.Counter(k for k, _v in pairs)
        twice.extend(k for k, n in count.items() if n > 1)
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f, object_pairs_hook=once)
        except json.JSONDecodeError as e:
            raise Refused([("형식", os.path.basename(path), f"JSON 이 아닙니다. {e.lineno}번째 줄 {e.colno}번째 글자를 보세요({e.msg}).")]) from e
    if twice:
        raise Refused([("형식", k, "같은 칸을 두 번 적었습니다. 앞의 값은 사라지니 하나만 남기세요.") for k in twice])
    return data


def overlay(data, more, name):
    """--options 조각을 설계에 얹는다. 이기는 법이 달라지면 글이나 방도 달라져야 하니, 바뀌는 칸만 함께 적을 수 있다.
    {칸: 값} 꼴은 적은 칸만 바뀌고, 목록은 통째로 바뀐다."""
    if not isinstance(more, dict) or not isinstance(more.get("options"), dict):
        raise Refused([("형식", name, '{"options": {...}} 를 담은 파일이어야 합니다. 함께 바뀌는 칸이 있으면 그 칸만 나란히 적습니다.')])

    def lay(old, new):
        return {**old, **{k: lay(old.get(k), v) for k, v in new.items()}} if isinstance(old, dict) and isinstance(new, dict) else new
    data.update(lay(data, {k: v for k, v in more.items() if k != "options"}), options=more["options"])


def configure(args):
    data = read(args.design)
    if args.text:
        data["text"] = read(args.text)
    if args.options:
        more = read(args.options)
        overlay(data, more, os.path.basename(args.options))
    for key in ("survive", "scatter"):
        if getattr(args, key) is not None and isinstance(data.get("numbers"), dict):
            data["numbers"][key] = getattr(args, key)
    bad = shape_problems(data)
    if bad:
        raise Refused(bad)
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
    ap.add_argument("--keep-refused", action="store_true", help="거절돼도 눈으로 볼 맵을 '<이름>-거절됨.scx' 로 남긴다")
    ap.add_argument("--survive", metavar="분:초", help="버티는 시간. 화면 시계 그대로 7:30 처럼")
    ap.add_argument("--scatter", metavar="분:초", help="첫 술래가 정해지기 전 흩어지는 시간. 0:40 처럼")
    ap.add_argument("--unit", action="append", metavar="역할=유닛", help="runner, form0.., blocker0.. 의 유닛 바꾸기")
    ap.add_argument("--text", help="설계의 text 대신 쓸 JSON")
    ap.add_argument("--options", metavar="조각.json", help="설계의 options 대신 쓸 JSON. 함께 바뀌는 칸(글, 방)이 있으면 나란히 적는다")
    ap.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일. 여러 번 쓴다")
    ap.add_argument("--extra-objects", action="append", default=[], help="더 놓을 로케이션과 유닛 JSON. 여러 번 쓴다")
    ap.add_argument("--dump-triggers", help="트리거 글을 따로 남길 파일")
    return ap


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 아래를 정해 JSON 으로 적고 --design 으로 주세요.
  1. 컨셉과 난이도       concept, players(맞출 인원), difficulty(쉬움~아주 어려움)
  2. 무엇을 하면 이기나  goal(버티기 / 시간이 되면 빠져나가기 / 고치기), rules(술래는 플레이어인가 컴퓨터인가, 처음 몇 명, 잡히면, 되살아남, 시야, 순위표)
  3. 도중에 생기는 일    events(막을 유닛, 문 닫기·열기, 위치 드러남, 시야, 술래, 알림. 없으면 [])
  4. 크기와 지형         size, ground(how: isom / rect / mix, tileset, wall, floor, mat, patches)
  5. 방과 길의 짜임      rooms, doors(순간이동 문이나 걷는 길), starts(사람 수만큼), nest
  6. 막을 유닛           blockers, props (없으면 []), scenery
  7. 대원과 진화 단계    runner, forms
  8. 시간과 컴퓨터 술래  numbers, computer(혼자일 때만 / 늘. 대원 셋에 하나꼴), hunter
  9. 글과 소리           text, sounds
 10. 더할 것이 있으면    options (선택 항목. 안 적으면 꺼진다)
examples/ 는 보고 배우는 것이지 기본값이 아닙니다. 구도와 수치를 베끼지 말고 새로 정하세요."""


def make(args):
    if not args.design:
        raise Refused(GUIDE)
    if not args.out and not args.check:
        raise Refused("내보낼 맵 경로를 적거나 --check 를 쓰세요.")
    D = configure(args)
    talk = plan_talk(D) + copy_problems(D, args.design)
    bad, talk = [x for x in talk if x[0] != "알림"], [x for x in talk if x[0] == "알림"]
    # 문이 방에 붙지 않았으면 지형을 만들 수 없다. 아니면 지형까지 만들어 문제를 한꺼번에 알려 준다.
    if any(s["cell"] is None for s in D.sides) or None in D.necks.values() or any(v not in SIZES for v in D.size) or {kind for kind, _w, _m in bad} & {"목표"}:
        raise Refused(bad)
    with tempfile.TemporaryDirectory() as tmp:
        b = Builder(os.path.join(tmp, "map.scx"), D)
        b.terrain()
        grid = b.walk()
        moved = b.settle(grid)
        found = b.ground_problems(grid) + b.sound_problems()
        bad += [x for x in found if x[0] != "알림"]
        talk += [x for x in found if x[0] == "알림"]
        if not {kind for kind, _w, _m in bad} & {"지형", "방과 문", "유닛"}:
            import simulate
            report, worse = simulate.judge(D, grid)
            print(report)
            bad += [x for x in worse if x[0] != "알림"]
            talk += [x for x in worse if x[0] == "알림"]
        if talk:                                   # 거절하지 않는다. 알고 고른 것인지 다시 보게 한다
            print(grouped(talk))
        if bad:
            if args.keep_refused and args.out:
                raise Refused([*bad, ("남긴 맵", b.keep(args.out), "눈으로 보기만 하세요. 놀이가 되지 않습니다.")])
            raise Refused(bad)
        if args.check:
            return print("설계가 기준을 모두 넘었습니다.")
        for step in (b.settings, b.abilities, b.objects, b.locations):
            step()
        for path in args.extra_objects:
            b.extra(path)
        text = b.script(args.extra_triggers)
        b.damage()
        bad = b.saved_problems()
        if bad:
            raise Refused(bad)
        if args.dump_triggers:
            with open(args.dump_triggers, "w", encoding="utf-8") as f:
                f.write(text)
        if not b.c.roundtrip():
            raise SystemExit("저장본을 다시 열었더니 달라졌습니다.")
        info = b.c.info()
        shutil.copyfile(b.c.path, args.out)
    if D.rush:
        print(f"이 맵은 EUD 를 씁니다(eud_rush). flingy.dat 의 {len(rush_memory(D))}자리를 한 번 바꿉니다: "
              + ", ".join(f"{f['name']} {D.speed(k) / D.speed(0):.0%}" for k, f in enumerate(D.forms)) + " (대원 100%). 게임 판본을 타니 대상 게임에서 해 보세요.")
    print(f"{args.out}: {info['width']}x{info['height']}, 트리거 {info['triggers']}개, 유닛 {info['units']}개, "
          f"방 {len(D.d['rooms'])}곳, 문 {len(D.d['doors'])}쌍, "
          + (f"시계 {D.d['numbers']['scatter']} 뒤 {D.d['numbers']['survive']} (실제 {D.n['scatter']:.0f}초, {D.n['survive']:.0f}초), " if D.timed
             else f"시계 {D.d['numbers']['scatter']} 뒤로는 시간 제한 없음, ") + f"벽 조각을 피해 옮긴 유닛 {moved}개")


def main(argv=None):
    make(parser().parse_args(argv))


if __name__ == "__main__":
    try:
        main()
    except (Refused, CliError) as e:
        sys.exit(str(e))
