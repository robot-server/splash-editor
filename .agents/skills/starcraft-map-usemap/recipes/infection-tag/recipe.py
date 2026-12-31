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
from scmap import Cli, CliError  # noqa: E402

TIMER_UNIT = scmap.GAME_TIME_UNIT      # Countdown·Elapsed 한 단위의 실제 초
CYCLES = 12                            # 하이퍼 트리거에서 1초에 도는 횟수
HUMANS = [f"Player {n}" for n in range(1, 7)]
PROPS, FOE, ME = "Player 7", "Player 8", "Current Player"
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "회색": 5, "빨강": 6, "초록": 7}     # 게임 안에서 보이는 색
SEP = "\n\n//" + "-" * 65 + "//\n\n"
SIDE = {"N": (0, -1), "S": (0, 1), "W": (-1, 0), "E": (1, 0)}     # 문이 붙은 벽의 방향
PREP, PLAY, CREW_WON, INFECTED_WON, NO_ZOMBIE, ESCAPED = range(6)     # 끝은 선택 항목 vaccine 을 켰을 때만
FORMS = 3                              # 진화 단계 수의 한계. 컴퓨터 술래도 단계마다 하나씩이다

# 죽음 수를 변수로 쓰는 칸. 모두 맵에 나오지 않는 유닛이다. 앞은 사람마다, 뒤는 P8.
VAR = {
    "here": "Disruption Web", "role": "Dark Swarm", "form": "Protoss Scarab", "safe": "Mutalisk Cocoon",
    "tell": "Overmind Cocoon", "seen": "Terran Valkyrie", "fresh": "Zerg Egg",
    "born": "Protoss Reaver",                               # 감염자로 다시 나올 차례. BORN_* 와 WAIT
    "news": "Protoss Arbiter",                              # 선택 항목 vaccine: 새로 알릴 일
    "phase": "Dark Swarm", "people": "Disruption Web", "crew": "Terran Valkyrie", "foes": "Zerg Egg",
    "beat": "Scanner Sweep", "prey": "Protoss Scarab", "draw": "Mutalisk Cocoon", "waves": "Overmind Cocoon",
    "coming": "Protoss Reaver",                             # 감염자로 다시 나올 사람이 있는 동안 남는 바퀴 수
    "holder": "Protoss Arbiter",                            # 선택 항목 vaccine: 든 사람의 번호. 0 이면 없다
}
BORN_HERE, BORN_WAIT, BORN_START = 1, 2, 3                # 잡힌 자리에 / 한 바퀴 더 기다렸다 그 자리에 / 시작 자리에
# 컴퓨터 술래 하나마다: 갈 곳, 쫓는 시간, 다시 정할 때까지, 단서까지, 막힌 문을 부수는 시간
HUNTER = ["goal", "mem", "think", "clue", "jam"]
for _h, _row in enumerate((("Protoss Interceptor", "Nuclear Missile", "Lurker Egg", "Spider Mine", "Zerg Scourge"),
                           ("Zerg Queen", "Zerg Devourer", "Zerg Guardian", "Zerg Overlord", "Zerg Mutalisk"),
                           ("Protoss Scout", "Protoss Shuttle", "Protoss Observer", "Protoss Corsair", "Protoss Carrier"))):
    VAR.update({f"{k}{_h}": u for k, u in zip(HUNTER, _row)})

# 고를 수 있는 유닛. 이동 속도(픽셀/프레임)는 널리 알려진 값이고 맵이 바꿀 수 없다. 대원은 (속도, 한 발 프레임, 사거리 타일).
RUNNERS = {"Terran Marine": (4.0, 15, 4), "Jim Raynor (Marine)": (4.0, 15, 5), "Terran Ghost": (4.0, 22, 7)}
ZOMBIES = {"Protoss Zealot": 4.0, "Infested Kerrigan (Infested Terran)": 4.0, "Zerg Zergling": 5.49, "Fenix (Zealot)": 6.0}
BLOCKERS = {"Terran Siege Tank (Tank Mode)": 4.0, "Terran Goliath": 4.57, "Terran Vulture": 6.4, "Protoss Dragoon": 5.0,
            "Zerg Ultralisk": 5.12}
# 선택 항목 vaccine 의 물건과 출구. 줍는 물건은 Men 이 아니라 빌리기와 닿음에 안 걸리고, 비콘은 길을 막지 않는다.
ITEMS = ("Khalis Crystal", "Uraj Crystal", "Khaydarin Crystal", "Young Chrysalis", "Psi Emitter", "Data Disc",
         "Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2")
EXITS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon")
# 선택 항목 eud_rush: 감염자마다 flingy.dat 번호와, 타고난 속도 업그레이드가 속도에 곱하는 배수. 표는 번호마다 하나라 번호가 같은 유닛은 함께 바뀐다
FLINGY = {"Protoss Zealot": (49, 1.0), "Infested Kerrigan (Infested Terran)": (9, 1.0), "Zerg Zergling": (15, 1.0), "Fenix (Zealot)": (49, 1.5)}
FLINGY_DAT = {"movementControl": (0x006C9858, 1), "haltDistance": (0x006C9930, 4), "acceleration": (0x006C9C78, 2), "topSpeed": (0x006C9EF8, 4)}
PAD = (3, 2)                           # 비콘이 차지하는 타일
WHY = {
    "runner": "총을 쏘고, 술래의 첫 단계와 속도가 같아야 쫓고 쫓기는 놀이가 된다",
    "forms": "붙어서 때리고 한 칸짜리 문을 지나는 유닛이어야 한다. 사거리가 있으면 닿기 전에 멈춰 선다",
    "blockers": "한 칸짜리 문 앞을 몸으로 막을 만큼 커야 한다",
}
SIZES = (64, 96, 128, 192, 256)        # docs/limits.md 의 표준 크기
PLACES = 254                           # 새 로케이션을 만들 수 있는 수. Anywhere 는 뺀다

# 설계 파일의 모양. 이름 뒤 ? 는 빼도 되는 칸이다. NOTES.md '설계 파일 형식' 표와 같아야 한다(테스트가 본다).
DOOR = {"at": "자리", "wall": "방향", "say?": "글"}
MESSAGES = ["start", "hide", "go", "picked", "caught", "got", "borrow", "left", "last_one", "minute", "zombie_dead",
            "more", "win_time", "win_kill", "win_infected", "lose_time", "lose_alone", "lose_dead"]
VACCINE_TEXT = ["objectives", "briefing", "appear", "hunt", "mine", "taken", "lost", "win_escape", "lose_escape"]
SOUNDS = ["door", "caught", "got", "evolve", "go", "win", "lose"]
SHAPE = {
    "options?": {"vaccine?": {"unit": "글", "name": "글", "spots": ["자리"], "exit": {"unit": "글", "name": "글", "at": ["자리"]},
                              "appear": "시계", "text": {k: "글" for k in VACCINE_TEXT}},
                 "eud_rush?": {"speeds": ["정수"], "clue?": "정수", "text": {"description": "글", "objectives": "글", "evolve": ["글"]}}},
    "concept": "글", "size": "자리",
    "ground": {"tileset": "정수", "wall": "정수", "floor": "정수", "mat": "정수", "block?": "글",
               "patches?": [{"rect": "네모", "terrain": "정수"}]},
    "rooms": [{"name": "글", "rects": ["네모"], "cut?": "정수", "floor?": "정수"}],
    "doors": [{"a": DOOR, "b": DOOR}],
    "starts": ["자리"], "nest": "자리",
    "scenery?": [{"unit": "글", "at": "자리", "name": "글"}],
    "runner": {"unit": "글", "name": "글", "hp": "수", "damage": "수", "armor?": "수"},
    "forms": [{"unit": "글", "name": "글", "catches": "정수", "hp": "수", "damage": "수", "armor?": "수", "say?": "글"}],
    "blockers": [{"unit": "글", "name": "글", "hp": "수", "armor": "수"}],
    "props": [{"unit": "글", "at": "자리"}],
    "numbers": {"scatter": "시계", "survive": "시계"},
    "alone": [{"at": "수", "form": "정수"}], "alone_upto": "정수",
    "hunter": {"remember": "수", "wander": "수", "clue": "정수"},
    "text": {"title": "글", "description": "글", "crew": "글", "infected": "글", "leaderboard": "글", "objectives": "글",
             "briefing": ["글"], "messages": {k: "글" for k in MESSAGES}},
    "sounds": {k: "소리" for k in SOUNDS},
}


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


KINDS = {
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
        if not isinstance(data, list) or (not data and not name.endswith(("patches", "scenery"))):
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
        self.appear = ticks(self.vaccine["appear"]) if self.vaccine else None     # 화면 시계가 이 숫자일 때 물건이 놓인다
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


    def places(self):
        """이 설계가 쓰는 로케이션 수. Builder.locations 와 같아야 한다."""
        more = len(self.vaccine["spots"]) + 1 + len(self.vaccine["exit"]["at"]) if self.vaccine else 0
        return 2 * len(self.d["starts"]) + 3 + 2 * len(self.cells) + 4 * len(self.sides) + more

    def speed(self, k):
        """k 단계 감염자의 속도(한 프레임에 몇 픽셀). eud_rush 를 켜면 둘째 단계부터 설계가 정한다."""
        if self.rush and 0 < k <= len(self.rush["speeds"]):
            return RUNNERS[self.runner["unit"]][0] * self.rush["speeds"][k - 1] / 100
        return ZOMBIES[self.forms[k]["unit"]]

    def values(self):
        """글에 채워 넣을 수 있는 자리."""
        return {"준비시간": shown(self.clock["scatter"]), "버틸시간": shown(self.clock["survive"]),
                **{f"진화{i}": f["catches"] for i, f in enumerate(self.forms) if i},
                **({"등장시간": shown(self.appear)} if self.vaccine else {})}

    def extras(self):
        """선택 항목이 맵에 놓는 유닛: (설계의 칸, 유닛 종류, 이름)."""
        v = self.vaccine
        return [("options.vaccine", v["unit"], v["name"]), ("options.vaccine.exit", v["exit"]["unit"], v["exit"]["name"])] if v else []


def text_problems(D):
    """빈 글, 못 채운 자리, 화면에 내면 안 되는 말투."""
    bad, t = [], D.d["text"]
    rows = [(f"text.{k}", v) for k, v in t.items() if isinstance(v, str)]
    rows += [(f"text.briefing[{i}]", v) for i, v in enumerate(t["briefing"])]
    rows += [(f"text.messages.{k}", v) for k, v in t["messages"].items()]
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
            rich(text, **D.values(), **({"수": 1} if where.endswith(".left") else {"번호": 1} if where == "options.vaccine.text.taken" else {}))
        except Refused as e:
            bad.append(("글", where, f"{e} 쓸 수 있는 자리는 {{{'}, {'.join(D.values())}}} 이고 {{수}} 는 text.messages.left 에만 씁니다."
                        + (" {번호} 는 options.vaccine.text.taken 에만 씁니다." if D.vaccine else "")))
        allow = {"text.messages.start": {D.clock["scatter"]}, "text.messages.go": {D.clock["survive"]},
                 "text.messages.minute": {60}, "options.vaccine.text.appear": {D.appear}, "options.vaccine.text.hunt": {D.appear}
                 }.get(where, {*D.clock.values(), 60} | ({D.appear} if where.startswith("options.vaccine.") else set()))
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
    if "{수}" not in t["messages"]["left"]:
        bad.append(("글", "text.messages.left", "남은 대원 수 {수} 가 없습니다."))
    if D.vaccine and "{번호}" not in D.vaccine["text"]["taken"]:
        bad.append(("글", "options.vaccine.text.taken", "누가 들었는지 {번호} 가 없습니다. 모르면 도울 수도 쫓을 수도 없습니다."))
    return bad


def unit_problems(D):
    bad = []
    say = lambda where, why: bad.append(("유닛", where, why))
    for where, spec, table, why in [("runner", D.runner, RUNNERS, "runner"),
                                    *[(f"forms[{i}]", f, ZOMBIES, "forms") for i, f in enumerate(D.forms)],
                                    *[(f"blockers[{i}]", b, BLOCKERS, "blockers") for i, b in enumerate(D.blockers)]]:
        if spec["unit"] not in table:
            say(where + ".unit", f"{spec['unit']} 은 쓸 수 없습니다. {WHY[why]}. 쓸 수 있는 유닛: {', '.join(table)}")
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
    if not 2 <= len(D.forms) <= FORMS:
        say("forms", f"진화는 2~{FORMS}단계여야 합니다(지금 {len(D.forms)}단계).")
    if catches[0] != 0 or any(a >= b for a, b in zip(catches, catches[1:])) or catches[-1] > 4:
        say("forms[].catches", f"잡은 수는 0에서 시작해 점점 커지고 4를 넘지 않아야 합니다(지금 {catches}). 대원이 5명이라 더 크면 볼 일이 없습니다.")
    if all(f["unit"] in ZOMBIES for f in D.forms) and D.runner["unit"] in RUNNERS:
        speed = [ZOMBIES[f["unit"]] for f in D.forms]
        if speed[0] != RUNNERS[D.runner["unit"]][0]:
            say("forms[0].unit", "첫 단계 술래는 대원과 속도가 같아야 합니다. 빠르면 도망칠 수 없고, 느리면 잡을 수 없습니다.")
        if any(a > b for a, b in zip(speed, speed[1:])) or speed[-1] <= speed[0]:
            say("forms[].unit", "진화할수록 느려지면 안 되고, 마지막 단계는 처음보다 빨라야 합니다(Zerg Zergling, Fenix (Zealot)).")
        for i, f in enumerate(D.forms):
            alone = f["hp"] / max(1, D.runner["damage"] - f.get("armor", 0)) * shot_seconds(D.runner["unit"])
            if not 15 <= alone <= 90:
                say(f"forms[{i}].hp", f"혼자 쏴서 잡는 데 {alone:.0f}초 걸립니다. 15~90초가 되게 forms[{i}].hp 나 runner.damage 를 고치세요.")
            for j, b in enumerate(D.blockers):
                hold = hold_seconds(f, b)
                if not 1.5 <= hold <= 20:
                    say(f"blockers[{j}].hp", f"forms[{i}] '{f['name']}' 상대로 {hold:.1f}초 버팁니다. 1.5~20초여야 막을 까닭도 있고 뚫리기도 합니다. "
                        f"blockers[{j}].hp·armor 나 forms[{i}].damage 를 고치세요.")
    return bad


def number_problems(D):
    bad, n, waves = [], D.n, D.d["alone"]
    say = lambda where, why: bad.append(("수치", where, why))
    for key, low, high, why in (
            ("survive", 180, 480, "짧으면 감염이 퍼지기 전에 끝나고, 길면 늘어집니다"),
            ("scatter", 15, 45, "짧으면 흩어지기 전에 잡히고, 길면 할 일 없이 기다립니다")):
        if not low <= n[key] <= high:
            say(f"numbers.{key}", f"실제 {low}~{high}초, 시계로 {shown(timer(low))}~{shown(timer(high))} 여야 합니다(지금 실제 {n[key]:.0f}초). {why}.")
    for key, step in (("scatter", 5), ("survive", 30)):
        if D.clock[key] % step:
            bad.append(("시계", f"numbers.{key}", f"시계는 {step}초 단위로 딱 떨어지게 시작합니다(지금 {shown(D.clock[key])}). 예: "
                        + ('"0:40"' if key == "scatter" else '"7:30"')))
    for key, low, high in (("remember", 0, 6), ("wander", 4, 20), ("clue", 1, 12)):
        if not low <= D.d["hunter"][key] <= high:
            say(f"hunter.{key}", f"{low}~{high} 이어야 합니다(지금 {D.d['hunter'][key]}).")
    order = [w["form"] for w in waves]
    if waves[0]["at"] != 0 or any(a["at"] >= b["at"] for a, b in zip(waves, waves[1:])):
        say("alone", "컴퓨터 술래는 0초에 하나로 시작하고 뒤로 갈수록 늦게 나와야 합니다.")
    if len(set(order)) != len(order) or not all(0 <= f < len(D.forms) for f in order):
        say("alone[].form", f"0~{len(D.forms) - 1} 이고 단계마다 하나씩만 나올 수 있습니다. 유닛 종류가 같으면 따로 시킬 수 없습니다.")
    elif D.forms[0]["unit"] in ZOMBIES and ZOMBIES.get(D.forms[order[0]]["unit"]) != ZOMBIES[D.forms[0]["unit"]]:
        say("alone[0].form", "처음 나오는 컴퓨터 술래는 대원과 속도가 같은 단계여야 합니다.")
    if waves[-1]["at"] > n["survive"] * 0.8:
        say(f"alone[{len(waves) - 1}].at", "마지막 컴퓨터 술래가 너무 늦습니다. numbers.survive 의 80% 안에 나오게 하세요.")
    if D.d["alone_upto"] not in (1, 2):
        say("alone_upto", "1이나 2여야 합니다. 컴퓨터 술래는 대원 하나만 쫓을 수 있습니다.")
    return bad


def layout_problems(D):
    d, bad, names = D.d, [], [r["name"] for r in D.d["rooms"]]
    say = lambda where, why: bad.append(("방과 문", where, why))
    if any(v not in SIZES for v in D.size):
        say("size", f"가로와 세로는 {', '.join(map(str, SIZES))} 중에서 고릅니다(지금 {D.size}). 다른 크기는 안 열리는 곳이 있습니다.")
    if len(d["starts"]) != len(HUMANS):
        say("starts", f"{len(HUMANS)}곳이어야 합니다(지금 {len(d['starts'])}곳).")
    if not 6 <= len(names) <= 16 or len(D.cells) > 16:
        say("rooms", f"방은 6~16곳, 방을 이루는 네모는 모두 16개까지입니다(지금 {len(names)}곳, {len(D.cells)}개).")
    if D.places() > PLACES:
        say("doors", f"로케이션이 {D.places()}개라 {PLACES}개를 넘습니다. 문 한 쌍에 여덟 개를 씁니다. 문을 줄이세요.")
    w, h = D.size
    for r, room in enumerate(d["rooms"]):
        for i, (x, y, p, q) in enumerate(room["rects"]):
            if x < 3 or y < 3 or x + p > w - 3 or y + q > h - 3:
                say(f"rooms[{r}].rects[{i}]", f"'{room['name']}' 이 맵 가장자리에 너무 붙었습니다. 문이 들어갈 세 칸을 비우세요.")
            if p < 8 or q < 5:
                say(f"rooms[{r}].rects[{i}]", f"'{room['name']}' 의 네모가 {p}x{q} 입니다. 벽 조각에 먹히지 않게 8x5 이상으로 하세요.")
        if not 0 <= room.get("cut", 0) <= 4:
            say(f"rooms[{r}].cut", "모서리를 깎는 크기는 0~4 입니다.")
    for i, s in enumerate(D.sides):
        where = f"doors[{s['door']}].{s['end']}"
        if s["cell"] is None:
            say(where, f"문 앞 {list(s['mouth'])} 이 어느 방에도 들지 않습니다. at 은 벽 쪽으로 방 네모에서 두 칸 떨어진 칸입니다. wall 방향도 확인하세요.")
        elif D.cell_at(s["in"]) is not None or D.cell_at(s["out"]) is not None:
            say(where, "문이 방 안에 있습니다. at 을 벽 쪽으로 옮겨 방 네모에서 두 칸 떨어지게 하세요.")
        for j, o in enumerate(D.sides[:i]):
            if max(abs(s["in"][0] - o["in"][0]), abs(s["in"][1] - o["in"][1])) < 4:
                say(where, f"doors[{o['door']}].{o['end']} 과 너무 가깝습니다. 네 칸 이상 떼세요. 벽 조각이 서로 문을 덮습니다.")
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
    if any(s["cell"] is None for s in D.sides):
        return bad                                 # 길을 따질 수 없다
    for r, name in enumerate(names):
        if len(D.exits(r)) < 2:
            say(f"rooms[{r}]", f"'{name}' 은 나가는 문이 하나뿐입니다. 쫓기면 반드시 잡히니 doors 에 문을 더하세요.")
    lost = sorted({names[D.room_of[c]] for c in range(len(D.cells)) if len(D.hop[c]) < len(D.cells)})
    if lost:
        say("doors", "문으로 모든 방이 이어지지 않습니다. 서로 끊긴 방: " + ", ".join(lost))
    if len(d["doors"]) < len(names) + 1:
        say("doors", f"문이 {len(d['doors'])}쌍뿐이라 빙 돌아 달아날 길이 모자랍니다. 방 수보다 하나 이상 많게 하세요.")
    armed = {D.room_of[c] for b in d["props"] if (c := D.cell_at(b["at"])) is not None}
    if len(armed) * 2 < len(names):
        say("props", f"막을 유닛이 있는 방이 {len(armed)}곳뿐입니다. 방의 절반은 되어야 달아나다 막을 수 있습니다.")
    # 네모난 빈 방만 늘어놓은 지형을 거른다. 잴 수 있는 것만 재고 나머지는 렌더를 보고 정한다.
    plainly = [r for r, room in enumerate(d["rooms"]) if len(room["rects"]) == 1 and not room.get("cut")]
    if len(plainly) * 2 > len(names):
        say("rooms", f"그냥 네모난 방이 {len(plainly)}곳입니다. 절반 이하가 되게 rects 를 둘 이상 잇거나 cut 으로 모서리를 깎으세요.")
    dressed = {D.room_of[c] for s in d.get("scenery", []) if (c := D.cell_at(s["at"])) is not None}
    for p in d["ground"].get("patches", []):
        x, y, a, b = p["rect"]
        dressed |= {D.room_of[c] for c in range(len(D.cells)) if D.cell_at((x + a // 2, y + b // 2)) == c}
    bare = [name for r, name in enumerate(names) if r not in dressed and "floor" not in d["rooms"][r]]
    if len(bare) * 3 > len(names):
        say("ground.patches", f"바닥 무늬도 건물도 없는 방이 {len(bare)}곳입니다({', '.join(bare)}). 3분의 1 이하가 되게 patches 나 scenery 를 더하거나 rooms[].floor 를 바꾸세요.")
    return bad


def vaccine_problems(D):
    """선택 항목 vaccine 의 값. 기준의 근거는 NOTES.md '선택 항목' 에 있다."""
    bad, v = [], D.vaccine
    if not v:
        return bad
    say = lambda where, why: bad.append(("선택 항목", f"options.vaccine.{where}", why))
    for where, unit, table, why in (("unit", v["unit"], ITEMS, "바닥에 놓아 두고 밟아서 줍는 물건이어야 한다. 움직이는 유닛은 빌리기와 닿음에 걸린다"),
                                    ("exit.unit", v["exit"]["unit"], EXITS, "밟고 설 수 있는 비콘이어야 한다")):
        if unit not in table:
            say(where, f"{unit} 은 쓸 수 없습니다. {why}. 쓸 수 있는 유닛: {', '.join(table)}")
    spots, exits = v["spots"], v["exit"]["at"]
    room = lambda at: None if (c := D.cell_at(at)) is None else D.room_of[c]
    for key, rows, low, high, why in (("spots", spots, 4, 8, "적으면 어디 있는지 뻔하고, 많으면 찾다가 끝납니다"),
                                      ("exit.at", exits, 2, 4, "하나면 감염자 한 명이 지키고 서서 못 나갑니다")):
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
        number = FLINGY.get(f["unit"], (None,))[0]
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
            number, factor = FLINGY[f["unit"]]
            top = round(D.speed(k) / factor * 256)
            for key, value in (("topSpeed", top), ("acceleration", top), ("haltDistance", top // 2), ("movementControl", 0)):
                base, size = FLINGY_DAT[key]
                at = base + size * number
                shift = at % 4 * 8
                out.append(((at - at % 4 - 0x0058A364) // 4, value << shift, (2 ** (8 * size) - 1) << shift))
    return out


def plan_problems(D):
    """맵을 만들기 전에 알 수 있는 문제. 기준값의 근거는 NOTES.md '최소 품질' 에 있다."""
    return layout_problems(D) + unit_problems(D) + number_problems(D) + text_problems(D) + vaccine_problems(D) + rush_problems(D)


def copy_problems(D, path):
    """예시를 조금 고친 설계를 거른다. 뒤집거나 돌리거나 옮긴 방도 같은 것으로 센다."""
    bad, here = [], os.path.join(HERE, "examples")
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
            bad.append(("베낌", "rooms", f"방 네모 {len(D.cells)}개 중 {best}개가 examples/{name} 과 같은 자리 모양입니다(뒤집은 것 포함). 3분의 1 이하가 되게 구도를 새로 짜세요."))
        mine, theirs = lines(D.d["text"]), set(lines(E.d["text"]))
        same = sum(t in theirs for t in mine)
        if same * 5 > len(mine):
            bad.append(("베낌", "text", f"글 {len(mine)}줄 중 {same}줄이 examples/{name} 과 같습니다. 5분의 1 이하가 되게 컨셉에 맞춰 새로 쓰세요."))
        spec = lambda X: {(x["unit"], x["hp"], x.get("damage")) for x in [X.runner, *X.forms, *X.blockers]}
        if len(spec(D) & spec(E)) * 2 > len(spec(D)):
            bad.append(("베낌", "forms, blockers", f"유닛 {len(spec(D))}종 중 {len(spec(D) & spec(E))}종의 수치가 examples/{name} 과 같습니다. 절반 이하가 되게 이 맵에 맞춰 정하세요."))
    return bad


def lines(text):
    return [v for v in text.values() if isinstance(v, str)] + text["briefing"] + list(text["messages"].values())


FPS = 1 / 0.042


def shot_seconds(unit):
    """대원이 한 발 쏘는 데 걸리는 시간."""
    return RUNNERS[unit][1] / FPS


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
        return table[key]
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
        self.D, self.t = D, D.d["text"]
        self.run, self.forms = D.runner["unit"], [f["unit"] for f in D.forms]
        self.values = D.values()
        self.words, self.goals = self.t["messages"], self.t["objectives"]
        if D.vaccine:
            self.words = {**self.words, **D.vaccine["text"]}
            self.goals += "||" + D.vaccine["text"]["objectives"]
        self.evolve = [f.get("say", "") for f in D.forms]
        if D.rush:                                 # 첫 유닛이 생기기 전에 한 번 적는다. 속도는 그 뒤에 생긴 유닛에만 먹는다
            self.goals += "||" + D.rush["text"]["objectives"]
            self.evolve[1:] = D.rush["text"]["evolve"]
        self.out = []

    def say(self, key, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(self.words[key], **self.values, **more)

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

    def infect(self, who, born):
        """감염자로 바꾼다. 새 유닛을 만들고 대원을 치우는 것은 births 가 한다. 여기서 바로 만들면 아직 적인 곁의 감염자와 서로 때리기
        시작하고, 때리던 유닛은 나중에 동맹이 되어도 멈추지 않는다."""
        return [put(who, "role", "Set To", 2), put(who, "form", "Set To", 0), put(who, "fresh", "Set To", cycles(3)),
                *self.give_back(who), put(who, "born", "Set To", born),
                put(FOE, "coming", "Set To", 3), f'Set Resources("{who}", Set To, 0, gas)']

    def births(self):
        """모두가 sides 로 동맹을 맺은 뒤에 감염자를 만든다. 트리거는 P1 부터 P8 까지 차례로 도니, 자기 차례에 바뀌면 다음 바퀴에,
        P8 이 바꾸면(첫 술래) 그다음 바퀴에 모두 끝나 있다.
        대원은 감염자가 나온 것을 보고 치운다. Create Unit 은 그 자리에 다른 유닛이 있으면 옆의 빈자리를 찾지만, 비어 있는데 몸이 벽에
        닿으면 아무것도 안 만든다. 대원보다 몸이 큰 감염자는 대원을 먼저 치우면 벽 곁에서 안 나온다."""
        first = self.forms[0]
        for i, h in enumerate(HUMANS, 1):
            wait = lambda born: [is_(h, "born", "Exactly", born), self.has(h, first, "Exactly", 0)]
            self.add(h, wait(BORN_START), [f'Create Unit("{h}", "{first}", 1, "start")'])
            self.add(h, wait(BORN_HERE), [f'Create Unit("{h}", "{first}", 1, "body {i}")'])
            # 그새 대원이 죽어 자리가 비었는데 벽 곁이면 못 나온다. 시작 자리에서 나온다
            self.add(h, [*wait(BORN_HERE), self.has(h, self.run, "Exactly", 0)], [put(h, "born", "Set To", BORN_START)])
            self.add(h, [is_(h, "born", "At least", 1), self.has(h, first)],
                     [put(h, "born", "Set To", 0), f'Remove Unit("{h}", "{self.run}")'])
        self.add(HUMANS, [is_(ME, "born", "Exactly", BORN_WAIT)], [put(ME, "born", "Set To", BORN_HERE)])

    def build(self):
        for step in (*([self.rush] if self.D.rush else []), self.setup, self.bodies, self.doors, self.borrow, self.sides, self.births, self.contact, self.zombies,
                     self.notices, self.ending, *([self.vaccine] if self.D.vaccine else []), self.clock, self.hunt):
            step()
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    # -- 처음 --------------------------------------------------------
    def setup(self):
        self.add(HUMANS, [], [
            put(ME, "here", "Set To", 1), put(FOE, "people", "Add", 1), put(ME, "role", "Set To", 1),
            put(ME, "seen", "Set To", 99), *[f'Set Alliance Status("{h}", Ally)' for h in [*HUMANS, PROPS]],
            f'Set Alliance Status("{FOE}", Enemy)', f'Set Resources("{ME}", Set To, 0, ore)',
            f'Set Resources("{ME}", Set To, 0, gas)', f'Set Countdown Timer(Set To, {self.D.clock["scatter"]})',
            f'Set Mission Objectives("{rich(self.goals, **self.values)}")',
            f'Leader Board Control("{plain(self.t["leaderboard"])}", "{self.run}")',
            "Leaderboard Computer Players(disabled)", self.say("start")], keep=False)
        self.add(HUMANS, ["Elapsed Time(At least, 9)"], [self.say("hide")], keep=False)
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

    # -- 빌려서 막기: 다가가면 내 유닛이 되고, 내가 그 방을 나가면 그 자리에 남는다 ----
    def borrow(self):
        for i, h in enumerate(HUMANS, 1):
            near = f'Bring("{PROPS}", "Men", "reach {i}", At least, 1)'
            self.add(h, [is_(h, "role", "Exactly", 1), self.has(h, self.run), near], [self.say("borrow")], keep=False)
            self.add(h, [is_(h, "role", "Exactly", 1), self.has(h, self.run), near],
                     [f'Give Units to Player("{PROPS}", "{h}", "Men", All, "reach {i}")'])
            for r in range(len(self.D.d["rooms"])):
                cells = [f"cell {c}" for c, room in enumerate(self.D.room_of) if room == r]
                left = [*[f'Bring("{h}", "{self.run}", "{c}", Exactly, 0)' for c in cells], self.has(h, self.run)]
                for c in cells:
                    self.add(h, [*left, f'Bring("{h}", "Men", "{c}", At least, 1)'],
                             [f'Give Units to Player("{h}", "{PROPS}", "{b["unit"]}", All, "{c}")' for b in self.D.blockers])

    # -- 편. 시야는 누구와도 나누지 않는다 ---------------------------------
    def sides(self):
        for h in HUMANS:
            others = [x for x in HUMANS if x != h]
            for mine, theirs in ((1, 2), (2, 1), (2, 2)):
                self.add(others, [is_(ME, "role", "Exactly", mine), is_(h, "role", "Exactly", theirs)],
                         [f'Set Alliance Status("{h}", {"Ally" if mine == theirs else "Enemy"})'], keep=False)
            # 컴퓨터 술래도 같은 편이다. 둘이 할 때는 감염된 사람과 함께 나온다.
            self.add(FOE, [is_(h, "role", "Exactly", 2)], [f'Set Alliance Status("{h}", Ally)'], keep=False)
        self.add(HUMANS, [is_(ME, "role", "Exactly", 2)],
                 [f'Set Alliance Status("{PROPS}", Enemy)', f'Set Alliance Status("{FOE}", Ally)'], keep=False)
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
                         [*self.infect(h, BORN_HERE), *gap, f'Set Resources("{o}", Add, 1, gas)',
                          put(o, "tell", "Set To", 1), self.say("caught"), self.play("caught")])
            self.add(h, [*runner, f'Bring("{FOE}", "Men", "body {i}", At least, 1)'],
                     [*self.infect(h, BORN_HERE), self.say("caught"), self.play("caught")])
            # 다른 까닭으로 죽은 대원은 시작 자리에서 술래로 돌아온다.
            self.add(h, [self.phase(PLAY), is_(h, "role", "Exactly", 1), self.has(h, self.run, "Exactly", 0)],
                     [*self.infect(h, BORN_START), 'Center View("start")', self.say("caught")])

    # -- 술래: 잡은 수가 차면 진화한다. 총에 맞아 죽으면 끝이다 -----------------
    def zombies(self):
        me2 = is_(ME, "role", "Exactly", 2)
        self.add(HUMANS, [is_(ME, "tell", "Exactly", 1)], [put(ME, "tell", "Set To", 0), self.say("got"), self.play("got")])
        for i, h in enumerate(HUMANS, 1):
            for k, f in enumerate(self.D.forms[1:], 1):
                self.add(h, [is_(h, "role", "Exactly", 2), is_(h, "form", "At most", k - 1), self.has(h, "Men"),
                             f'Accumulate("{h}", At least, {f["catches"]}, gas)'],
                         [put(h, "form", "Set To", k), 'Display Text Message(Always Display, "%s")' % rich(self.evolve[k], **self.values), self.play("evolve")])
                # 새 몸이 나온 것을 보고 옛 몸을 치운다. 벽 곁이라 못 나왔으면 옛 몸으로 다니다가 다음 바퀴에 또 해 본다
                grown = is_(h, "form", "Exactly", k)
                self.add(h, [is_(h, "role", "Exactly", 2), grown, self.has(h, "Men"), self.has(h, f["unit"], "Exactly", 0)],
                         [f'Create Unit("{h}", "{f["unit"]}", 1, "body {i}")'])
                for old in self.forms[:k]:
                    self.add(h, [is_(h, "role", "Exactly", 2), grown, self.has(h, f["unit"]), self.has(h, old)], [f'Remove Unit("{h}", "{old}")'])
        self.add(HUMANS, [me2, self.phase(PLAY), is_(ME, "born", "Exactly", 0), self.has(ME, "Men", "Exactly", 0)], [put(ME, "role", "Set To", 3)])

    # -- 알림 --------------------------------------------------------
    def notices(self):
        # 갓 뽑히거나 감염된 사람은 fresh 가 남아 있는 동안 남은 대원 수를 듣지 않는다.
        self.add(HUMANS, [is_(ME, "fresh", "At least", 1)], [put(ME, "fresh", "Subtract", 1)])
        self.add(HUMANS, [self.phase(PLAY), is_(FOE, "draw", "Exactly", 0), is_(ME, "role", "Exactly", 1)], [self.say("go"), self.play("go")], keep=False)
        for n in range(1, len(HUMANS)):
            key, more = ("last_one", {}) if n == 1 else ("left", {"수": n})
            self.add(HUMANS, [self.phase(PLAY), is_(FOE, "people", "At least", 2), is_(FOE, "draw", "Exactly", 0),
                              is_(FOE, "crew", "Exactly", n), is_(ME, "seen", "At least", n + 1), is_(ME, "fresh", "Exactly", 0)],
                     [put(ME, "seen", "Set To", n), self.say(key, **more)])
        self.add(HUMANS, [self.phase(PLAY), "Countdown Timer(At most, 60)", "Countdown Timer(At least, 1)"],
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
        if self.D.vaccine:
            end([self.phase(ESCAPED), role(1)], "win_escape", True)
            end([self.phase(ESCAPED), role(2)], "lose_escape", False)
        for won in (CREW_WON, NO_ZOMBIE, INFECTED_WON, *([ESCAPED] if self.D.vaccine else [])):
            end([self.phase(won), role(3)], "lose_dead", False)
        end([self.phase(INFECTED_WON), role(2), is_(FOE, "people", "At least", 2)], "win_infected", True)
        end([self.phase(INFECTED_WON), role(2), is_(FOE, "people", "Exactly", 1)], "lose_alone", False)

    # -- 선택 항목 eud_rush: 단계마다 감염자의 속도를 바꾼다 (EUD) ---------------
    def rush(self):
        self.add(FOE, [], [f"Set Memory Masked({epd}, Set To, {value}, {mask})" for epd, value, mask in rush_memory(self.D)], keep=False)

    # -- 선택 항목 vaccine: 물건을 찾아 출구로 나르면 바로 이긴다 --------------
    def vaccine(self):
        """물건은 P7 것이고 맵에 하나뿐이다. 든 사람(holder)이 없고 맵에도 없으면 아무 자리에나 다시 놓는다.
        잡혔거나 죽었거나 나갔거나 든 사람의 대원이 사라지는 것은 같으므로 그것 하나만 본다."""
        v = self.D.vaccine
        item, exits = v["unit"], range(len(v["exit"]["at"]))
        LOST = len(HUMANS) + 1                     # news 의 값. 1~6 은 그 번호가 들었다는 뜻이다
        out = f"Countdown Timer(At most, {self.D.appear})"
        tell = lambda n: [put(h, "news", "Set To", n) for h in HUMANS]
        shows = [f'Minimap Ping("escape {m}")' for m in exits]
        # 나중에 감염된 사람도 그때 막는 쪽의 글을 듣는다
        for role, key in ((1, "appear"), (2, "hunt")):
            self.add(HUMANS, [self.phase(PLAY), out, "Countdown Timer(At least, 1)", is_(FOE, "draw", "Exactly", 0), is_(ME, "role", "Exactly", role)],
                     [self.say(key), self.play("go"), *shows], keep=False)
        for i, h in enumerate(HUMANS, 1):
            self.add(h, [is_(ME, "news", "Exactly", i)], [put(ME, "news", "Set To", 0), self.say("mine"), self.play("got"), *shows])
            self.add([x for x in HUMANS if x != h], [is_(ME, "news", "Exactly", i)],
                     [put(ME, "news", "Set To", 0), self.say("taken", 번호=i), self.play("got")])
        self.add(HUMANS, [is_(ME, "news", "Exactly", LOST)], [put(ME, "news", "Set To", 0), self.say("lost"), self.play("go")])
        for i, h in enumerate(HUMANS, 1):
            self.add(h, [self.phase(PLAY), is_(h, "role", "Exactly", 1), is_(FOE, "holder", "Exactly", 0), f'Bring("{h}", "{self.run}", "vaccine", At least, 1)',
                         f'Bring("{PROPS}", "{item}", "vaccine", At least, 1)'],
                     [put(FOE, "holder", "Set To", i), f'Remove Unit("{PROPS}", "{item}")', *tell(i)])
        for i, h in enumerate(HUMANS, 1):
            held = [self.phase(PLAY), is_(FOE, "holder", "Exactly", i)]
            for lost in (self.has(h, self.run, "Exactly", 0), is_(h, "role", "Exactly", 2)):   # 감염된 사람의 대원은 한두 바퀴 더 남는다
                self.add(FOE, [*held, lost], [put(FOE, "holder", "Set To", 0), *tell(LOST)])
            for m in exits:
                self.add(FOE, [*held, f'Bring("{h}", "{self.run}", "escape {m}", At least, 1)'], [put(FOE, "phase", "Set To", ESCAPED), "Pause Timer()"])
        # 스위치 셋으로 자리를 뽑는다. 없는 번호가 나오면 다음 바퀴에 다시 뽑아 자리마다 확률이 같다.
        gone = [self.phase(PLAY), out, is_(FOE, "draw", "Exactly", 0), is_(FOE, "holder", "Exactly", 0), self.has(PROPS, item, "Exactly", 0)]
        self.add(FOE, gone, [f'Set Switch("vaccine {b}", randomize)' for b in range(3)])
        for k in range(len(v["spots"])):
            self.add(FOE, [*gone, *[sw(f"vaccine {b}", bool(k >> b & 1)) for b in range(3)]],
                     [f'Create Unit("{PROPS}", "{item}", 1, "vaccine {k}")', f'Move Location("{PROPS}", "{item}", "Anywhere", "vaccine")'])

    # -- 진행 (P8) ----------------------------------------------------
    def clock(self):
        head = self.D.clock["scatter"]
        settled = [self.phase(PLAY), f"Elapsed Time(At least, {head + 3})", is_(FOE, "draw", "Exactly", 0)]
        waves = self.D.d["alone"]
        self.add(FOE, [*settled, is_(FOE, "crew", "Exactly", 0)], [put(FOE, "phase", "Set To", INFECTED_WON), "Pause Timer()"], keep=False)
        self.add(FOE, [*settled, "Countdown Timer(At most, 0)"], [put(FOE, "phase", "Set To", CREW_WON)], keep=False)
        for people in (is_(FOE, "people", "At least", 2), is_(FOE, "waves", "At least", len(waves))):
            self.add(FOE, [*settled, is_(FOE, "foes", "Exactly", 0), people],
                     [put(FOE, "phase", "Set To", NO_ZOMBIE), "Pause Timer()"], keep=False)
        # 준비하는 동안 나간 사람을 빼고 다시 센다. 나간 사람 칸의 role 은 1 인 채 남으므로 대원이 있는지까지 본다.
        begin = [self.phase(PREP), f"Elapsed Time(At least, {head})"]
        here = lambda h: [is_(h, "role", "Exactly", 1), self.has(h, self.run)]
        self.add(FOE, begin, [put(FOE, "people", "Set To", 0)], keep=False)
        for h in HUMANS:
            self.add(FOE, [*begin, *here(h)], [put(FOE, "people", "Add", 1)], keep=False)
        self.add(FOE, [*begin, is_(FOE, "people", "At least", 2)],
                 [put(FOE, "draw", "Set To", 1)], keep=False)
        self.add(FOE, begin,
                 [put(FOE, "phase", "Set To", PLAY), f'Set Countdown Timer(Set To, {self.D.clock["survive"]})'], keep=False)
        # 첫 술래: 스위치 셋으로 한 명을 뽑아 서 있던 자리에서 바꾼다. 빈 자리면 다음 바퀴에 다시 뽑는다.
        waiting = [self.phase(PLAY), is_(FOE, "draw", "At least", 1)]
        self.add(FOE, waiting, [f'Set Switch("draw {b}", randomize)' for b in range(3)])
        for j, h in enumerate(HUMANS):
            gap = [put(x, "safe", "Set To", cycles(2)) for x in HUMANS if x != h]
            self.add(FOE, [*waiting, *[sw(f"draw {b}", bool(j >> b & 1)) for b in range(3)], *here(h)],
                     [put(FOE, "draw", "Set To", 0), *self.infect(h, BORN_WAIT), put(h, "tell", "Set To", 2), *gap])
        self.add(HUMANS, [is_(ME, "tell", "Exactly", 2)], [put(ME, "tell", "Set To", 0), self.say("picked"), self.play("caught")])
        # 혼자면 컴퓨터가 술래를 맡는다. 사람이 alone_upto 명까지면 뒤쪽 컴퓨터 술래가 나와 거든다.
        self.add(FOE, [self.phase(PLAY), is_(FOE, "people", "At least", 2)], [put(FOE, "waves", "Set To", 1)], keep=False)
        for k, w in enumerate(waves):
            come = [put(FOE, "waves", "Set To", k + 1), f'Create Unit("{FOE}", "{self.forms[w["form"]]}", 1, "nest")',
                    put(FOE, f"think{w['form']}", "Set To", cycles(99)), put(FOE, "foes", "Set To", 1)]   # 아래에서 다시 세기 전에 또 나오지 않게
            due = [self.phase(PLAY), is_(FOE, "waves", "Exactly", k)]
            self.add(FOE, [*due, is_(FOE, "people", "At most", self.D.d["alone_upto"] if k else 1), f"Elapsed Time(At least, {head + timer(w['at'])})"], come, keep=False)
            if k:                                 # 혼자서 앞의 술래를 쏴 잡았으면 기다리지 않고 다음 술래가 나온다
                self.add(FOE, [*due, is_(FOE, "people", "Exactly", 1), is_(FOE, "foes", "Exactly", 0)], come, keep=False)
        # 남은 대원과 술래를 바퀴마다 다시 센다. 뽑은 뒤에 세야 알림의 수가 맞는다.
        self.add(FOE, [], [put(FOE, "crew", "Set To", 0), put(FOE, "foes", "Set To", 0)])
        for h in HUMANS:
            self.add(FOE, [is_(h, "role", "Exactly", 1), self.has(h, self.run)], [put(FOE, "crew", "Add", 1)])
            self.add(FOE, [is_(h, "role", "Exactly", 2), self.has(h, "Men")], [put(FOE, "foes", "Add", 1)])
        # 곧 나올 감염자도 센다. 그 사람 칸의 born 을 보면, 그 순간 나갔을 때 값이 남아 감염자가 영영 있는 셈이 된다.
        self.add(FOE, [is_(FOE, "coming", "At least", 1)], [put(FOE, "coming", "Subtract", 1), put(FOE, "foes", "Add", 1)])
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
            for c in cells:                       # 서 있는 방이 또 뽑혔으면 다음 바퀴에 바로 다시 고른다
                self.add(FOE, [*alive, lost, is_(FOE, v("think"), "Exactly", 0), is_(FOE, v("goal"), "Exactly", c + 1),
                               f'Bring("{FOE}", "{f}", "spot {c}", At least, 1)'], [put(FOE, v("think"), "Set To", cycles(99))])
            # 갈 방이 정해지면 지금 있는 칸마다 다음 문으로 보낸다. 같은 방에서는 대원에게 곧장 간다.
            for t in cells:
                # 칸이 겹치는 자리에서는 뒤에 적은 명령이 이긴다. 목적지에 가까운 칸을 뒤에 두어야 제자리에 서지 않는다.
                hops = []
                for c, nxt in reversed(D.hop[t].items()):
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
        self.ground, self.samples, self.spread = D.d["ground"], {}, {}
        self.blank(self.c, self.ground["wall"])
        self.stats = {v["name"]: v for v in json.loads(self.c.run("unit-stats", self.c.install, "--json")).values()}

    def blank(self, c, terrain):
        c.run("new", c.path, str(self.w), str(self.h), str(self.ground["tileset"]), "--install", c.install, "--terrain", str(terrain))

    def terrain(self):
        """벽으로 덮인 맵에 방을 파고, 문마다 한 칸 너비 두 칸 깊이의 홈을 만든다."""
        g, D = self.ground, self.D
        for c, rect in enumerate(D.cells):
            room = D.d["rooms"][D.room_of[c]]
            floor = room.get("floor", g["floor"])
            self.c.isom_batch(self.strokes(self.fitted(rect, floor), floor, self.corners(c, room.get("cut", 0))))
        for p in g.get("patches", []):
            self.c.isom_batch(self.strokes(p["rect"], p["terrain"]))
        # 벽 조각은 만들 때마다 달라져 문 앞까지 번지기도 한다. 문 앞 세 칸 너비는 걸을 수 있을 때까지 바닥으로 튼다.
        grid = scmap.walk_grid(self.c, g["tileset"], 0, 0, self.w, self.h)
        mine = {t for c in range(len(D.cells)) for t in self.reach(grid, D.middle(c))}
        mat = self.sample(g["mat"])
        block = int(g["block"], 16) if g.get("block") else self.sample(g["wall"])
        new = {}
        for s in D.sides:
            (dx, dy), (x, y) = s["wall"], s["mouth"]
            floor = self.sample(D.d["rooms"][D.room_of[s["cell"]]].get("floor", g["floor"]))
            for deep in range(4):
                shut = [t for wide in (-1, 0, 1) if not self.open(grid, t := (x - dx * deep + dy * wide, y - dy * deep + dx * wide))]
                new.update(dict.fromkeys(shut, floor))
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
            for deep in (-1, 0, 1):               # 나오는 칸, 들어가는 칸, 그 뒤 벽
                for wide in (-1, 0, 1):
                    new[x + dx * deep + dy * wide, y + dy * deep + dx * wide] = mat if wide == 0 and deep <= 0 else block
        for (x, y), tile in new.items():
            if 0 <= x < self.w and 0 <= y < self.h:
                self.c.paste_tiles(x, y, [[tile]])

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
        for unit, spots in [(D.runner["unit"], [D.d["starts"]]), *[(p["unit"], p) for p in D.d["props"]],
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
        for exits in [D.vaccine["exit"]["at"]] if D.vaccine else ():      # 비콘은 세 칸 너비가 다 걸을 수 있어야 한다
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
                   "--slot", "열림" if n <= len(HUMANS) else "중립" if n == 7 else "컴퓨터", "--force", "2" if n == 8 else "1")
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
            self.c.stamp_footprint(s["unit"], *s["at"])
            self.put(s["unit"], s["at"], 7)
        for p in d["props"]:
            self.put(p["unit"], p["at"], 7)
        for at in self.D.vaccine["exit"]["at"] if self.D.vaccine else ():
            self.put(self.D.vaccine["exit"]["unit"], at, 7)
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
        if D.vaccine:                              # "vaccine" 은 놓인 물건을 따라간다. "escape" 는 비콘과 같은 크기다
            self.around("vaccine", D.vaccine["spots"][0], 2)
            for k, at in enumerate(D.vaccine["spots"]):
                self.around(f"vaccine {k}", at, 1)
            for m, (x, y) in enumerate(D.vaccine["exit"]["at"]):
                self.area(f"escape {m}", x - PAD[0] // 2, y - PAD[1] // 2, *PAD)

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
        inside = [self.reach(grid, D.middle(c)) for c in range(len(D.cells))]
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
        if floor < 0.25:
            say("rooms", f"방이 맵의 {floor:.0%} 뿐입니다. 25% 이상이 되게 방을 키우거나 size 를 줄이세요.")
        for i, p in enumerate(D.d["props"]):
            if D.cell_at(p["at"]) is not None and tuple(p["at"]) not in inside[D.cell_at(p["at"])]:
                say(f"props[{i}].at", f"{p['unit']} {p['at']} 에 걸어갈 수 없습니다. 벽에서 한 칸 더 떼세요.")
        for where, unit, at in [*[(f"props[{i}].at", p["unit"], p["at"]) for i, p in enumerate(D.d["props"])],
                                *[(f"starts[{i}]", D.runner["unit"], at) for i, at in enumerate(D.d["starts"])]]:
            if not self.fits(grid, unit, at):
                say(where, f"{unit} {list(at)} 의 몸이 벽에 닿아 게임에서 안 나옵니다. {self.free_tile(grid, unit, at)}")
        if D.vaccine:
            for key, rows, size in (("spots", D.vaccine["spots"], (1, 1)), ("exit.at", D.vaccine["exit"]["at"], PAD)):
                for i, at in enumerate(rows):
                    if D.cell_at(at) is not None and not all(t in inside[D.cell_at(at)] and self.open(grid, t) for t in scmap.footprint_cells(*at, *size)):
                        say(f"options.vaccine.{key}[{i}]", f"{at} 에 걸어갈 수 없습니다. 벽이나 건물에서 더 떼세요.")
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
                                *[(v["exit"]["unit"], a, 7) for v in [self.D.vaccine] if v for a in v["exit"]["at"]]]:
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
            if "damage" in spec:
                same(where + ".damage", spec["damage"], struct.unpack_from("<H", x, 3648 + 2 * self.stats[spec["unit"]]["ground_weapon"])[0])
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
                                       *[(f"options.vaccine.exit.at[{i}]", v["exit"]["unit"], a, 7) for v in [D.vaccine] if v for i, a in enumerate(v["exit"]["at"])]]:
            same(where, 1, got[ids[unit], *at, owner])
        boxes = {struct.unpack_from("<4I", part[b"MRGN"], k) for k in range(0, len(part[b"MRGN"]), 20)}
        for s in D.sides:
            for key in ("in", "out", "mouth"):
                a, b = s[key]
                same(f"doors[{s['door']}].{s['end']} 로케이션({key})", True, (a * 32, b * 32, a * 32 + 32, b * 32 + 32) in boxes)
        if D.vaccine:
            for key, rows, (w, h) in (("spots", D.vaccine["spots"], (1, 1)), ("exit.at", D.vaccine["exit"]["at"], PAD)):
                for i, (a, b) in enumerate(rows):
                    a, b = a - w // 2, b - h // 2
                    same(f"options.vaccine.{key}[{i}] 로케이션", True, (a * 32, b * 32, (a + w) * 32, (b + h) * 32) in boxes)
        text = self.c.trigger_text()
        # EUD 는 eud_rush 가 적기로 한 것만 있고, 그 자리를 함께 쓰는 유닛이 맵에 없어야 한다
        memory = [tuple(int(v, 0) for v in row) for row in re.findall(r"Set Memory Masked\((\w+), Set To, (\w+), (\w+)\)", text)]
        same("eud_rush 의 메모리 자리", (sorted(rush_memory(D)), len(rush_memory(D))), (sorted(memory), len(re.findall(r"\bMemory\b", text))))
        if D.rush:
            for f in D.forms:
                same(f"{f['unit']} 의 flingy 번호, 이동 방식", (FLINGY[f["unit"]][0], 2), (self.stats[f["unit"]]["flingy"], self.stats[f["unit"]]["move_control"]))
            fast = {FLINGY[f["unit"]][0]: f["unit"] for f in D.forms[1:]}
            made = {kinds[kind] for kind, *_ in got if kind in kinds} | set(re.findall(r'Create Unit\("[^"]+", "([^"]+)"', text))
            for unit in sorted(made):
                if self.stats[unit]["flingy"] in fast and unit != fast[self.stats[unit]["flingy"]]:
                    bad.append(("선택 항목", "options.eud_rush.speeds", f"{unit} 도 {fast[self.stats[unit]['flingy']]} 과 함께 빨라집니다. 다른 유닛을 쓰세요."))
        same("numbers.scatter, survive", set(D.clock.values()), {int(v) for v in re.findall(r"Set Countdown Timer\(Set To, (\d+)\)", text)})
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


def configure(args):
    data = read(args.design)
    if args.text:
        data["text"] = read(args.text)
    if args.options:
        more = read(args.options)
        if not isinstance(more, dict) or set(more) != {"options"}:
            raise Refused([("형식", os.path.basename(args.options), '{"options": {...}} 만 담은 파일이어야 합니다.')])
        data["options"] = more["options"]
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
    ap.add_argument("--options", metavar="조각.json", help='설계의 options 대신 쓸 JSON. {"options": {...}} 만 담는다')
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
  8. 더할 것이 있으면    options (선택 항목. 안 적으면 꺼진다)
examples/ 는 보고 배우는 것이지 기본값이 아닙니다. 구도와 수치를 베끼지 말고 새로 정하세요."""


def make(args):
    if not args.design:
        raise Refused(GUIDE)
    if not args.out and not args.check:
        raise Refused("내보낼 맵 경로를 적거나 --check 를 쓰세요.")
    D = configure(args)
    bad = plan_problems(D) + copy_problems(D, args.design)
    # 문이 방에 붙지 않았으면 지형을 만들 수 없다. 아니면 지형까지 만들어 문제를 한꺼번에 알려 준다.
    if any(s["cell"] is None for s in D.sides) or any(v not in SIZES for v in D.size):
        raise Refused(bad)
    with tempfile.TemporaryDirectory() as tmp:
        b = Builder(os.path.join(tmp, "map.scx"), D)
        b.terrain()
        grid = b.walk()
        moved = b.settle(grid)
        bad += b.ground_problems(grid) + b.sound_problems()
        if not {kind for kind, _w, _m in bad} & {"지형", "방과 문", "유닛"}:
            import simulate
            report, worse = simulate.judge(D, grid)
            print(report)
            bad += worse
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
          f"시계 {D.d['numbers']['scatter']} 뒤 {D.d['numbers']['survive']} (실제 {D.n['scatter']:.0f}초, {D.n['survive']:.0f}초), 벽 조각을 피해 옮긴 유닛 {moved}개")


def main(argv=None):
    make(parser().parse_args(argv))


if __name__ == "__main__":
    try:
        main()
    except (Refused, CliError) as e:
        sys.exit(str(e))
