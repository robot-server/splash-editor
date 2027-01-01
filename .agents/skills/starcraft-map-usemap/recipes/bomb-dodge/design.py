"""설계 파일을 읽고, 놀이가 되는 설계인지 잰다. 형식과 기준은 NOTES.md 에 있다."""
from __future__ import annotations

import copy
import json
import math
import re
import string
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
import scmap  # noqa: E402

import boss  # noqa: E402
import course  # noqa: E402
import kinds  # noqa: E402
import lane  # noqa: E402
import pace  # noqa: E402
import play  # noqa: E402
from sketch import beach  # noqa: E402

SIZES = (64, 96, 128, 192, 256)
TILESETS = ("badlands", "space", "installation", "ashworld", "jungle", "desert", "ice", "twilight")
LOCATIONS = 254                 # 255자리 가운데 하나는 Anywhere 다
ACTIONS = 64
FLOOR = "."
SIGHT = 9                       # Map Revealer 하나가 밝힌다고 치는 거리(타일). 시야는 10 이다
# 타일셋마다 걸을 수 없어서 길 바깥을 덮을 수 있는 지형
VOIDS = {"badlands": ("Water",), "space": ("Space",), "installation": ("Bottomless Pit",), "ashworld": ("Magma",),
         "jungle": ("Water",), "desert": ("Tar",), "ice": ("Water",), "twilight": ("Water",)}

# 글 칸: (가장 긴 길이, 꼭 들어갈 값, 넣어도 되는 값)
TEXT = {
    "title": (20, "", ""), "description": (90, "", ""), "force_players": (12, "", ""), "force_bombs": (12, "", ""),
    "runner_name": (12, "", ""), "welcome": (140, "", "title"), "objectives": (120, "", ""),
    "lives": (50, "lives", ""), "stage": (30, "n name", ""), "checkpoint": (40, "", "bodies"),
    "respawn": (40, "", ""), "out": (50, "", ""), "win": (40, "", ""), "lose": (40, "", ""),
    "wait": (50, "", ""), "first": (50, "", ""), "timeup": (40, "", ""), "board": (16, "", ""), "swap": (50, "", ""),
}
# 게임 안에 나오는 글과, 거기 쓰는 색 코드(기본색, 노랑, 흰색, 빨강, 초록). 대기실과 브리핑은 색이 다르게 나와서 넣지 않는다.
INGAME = {*(f"text.{k}" for k in ("welcome", "objectives", "lives", "stage", "checkpoint", "respawn", "out", "win", "lose", "wait", "first", "timeup", "swap")),
          *(f"options.boss.text.{k}" for k in ("appear", "blocked", "down")), *(f"options.eud_speed.text.{k}" for k in ("faster", "slower"))}
COLORS = "\x02\x03\x04\x06\x07"
GOAL = {"\x03": "제목 노랑(0x03)", "\x07": "이기는 조건 초록(0x07)", "\x06": "지는 조건 빨강(0x06)"}


def plain(text: str) -> str:
    """색 코드를 뺀 글. 줄바꿈은 남긴다."""
    return re.sub(r"[\x00-\x09\x0b-\x1f]", "", text)


# 못 노는 것만 거절한다. 근거는 NOTES.md "거절하는 것과 알려 주는 것" 절에 있다. usual 은 벗어나면 알려 주기만 하는 폭이다.
LIMITS = {
    "stages": (3, 25), "wait": (30, 6000), "period": 12000, "color": 8, "same": 1 / 4, "minutes": (2, 60),
    "usual": {"stages": (8, 20), "wait": 1500, "period": 4500, "cells": (4, 14), "gap": 4, "spread": .4, "void": .75, "cross": 8000},
}
# 폭탄 길이 못 가는 곳에 묻히지 않을 색 차이. 무늬가 센 void 는 길이 무늬를 끊어 더 잘 보인다.
SINK = dict.fromkeys(TILESETS, 15) | {"installation": 9.5, "ashworld": 9.5}
# 뼈대의 검사 가운데 사용자가 말했을 때만 푸는 것. 설계의 bend 에 이름과 까닭(사용자가 한 말)을 적는다.
BEND = {"similar": "예시나 먼저 만든 맵과 닮아도 된다", "headcount": "사람이 많을수록 목숨을 더 주거나, 사람 수에 따라 보스 체력을 다르게 한다",
        "blind": "순서를 안 외우고 달리기만 해도 깰 수 있다"}
RULES = {"win": "together", "advance": "one", "short": "go", "back": "beacon", "revive": "all", "minutes": 0}
SOUNDS = ("stage", "checkpoint", "respawn", "out", "arrive", "win", "lose")
BOARDS = ("stage", "first", "deaths")   # 점수판: 어디까지 왔나, 먼저 닿은 횟수, 죽은 횟수
MISSES = play.MISSES


class Refused(ValueError):
    """설계가 기준에 못 미친다. 까닭을 종류별로 모두 담는다. 종류 이름에 설계의 어느 칸을 고칠지 적는다."""

    def __init__(self, faults: list[str] | dict[str, list[str]], found: dict | None = None):
        kinds = faults if isinstance(faults, dict) else {"": faults}
        lines = [line for kind, found in kinds.items()
                 for line in (*([f"[{kind}]"] if kind else []), *(f"  - {f}" for f in found))]
        super().__init__("이 설계로는 맵을 만들지 않습니다.\n" + "\n".join(lines))
        self.faults = [f for group in kinds.values() for f in group]
        self.found = found or {}        # 거절했어도 그때까지 잰 숫자


GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 내설계.json out.scx

이 레시피는 정해진 맵을 만들지 않습니다. 맵마다 아래를 새로 정하세요 (순서와 고를 수 있는 폭은 NOTES.md).
  1. concept, dilemmas   플레이어가 처한 상황 한 문장, 계속 하는 고민 두세 가지
  2. rules, level, party 어떻게 넘어가고 이기나(한 명만, 몇 명, 모두, 먼저 온 사람만), 난이도, 기준 인원
  3. tileset, void       타일셋과, 길이 아닌 곳을 덮을 못 걷는 지형
  4. map                 맵 그림. 대문자 = 안전지대(A 출발, 마지막 글자 = 도착), 숫자 = 함께 터지는 칸 무리,
                         . = 길 위의 안 터지는 칸, 소문자 = 장식 지형, 빈칸 = 못 가는 곳
  5. floor, scenery      안전지대(pad)와 폭탄 길(bomb)의 바닥(구간마다 다르게도 된다), 장식 지형. rect 는 네모로 까는 장식
  6. units               조종 유닛과 폭탄, 예고, 돌아다니는 장애물
  7. stages              스테이지마다 이름과 걸음 ("역할 무리들 기다리는ms", "역할 1>5 ms" 는 쓸고 지나가기), warn, movers
  8. beacons, lives      모두 되살아나는 안전지대와 마리 수(유닛을 바꿀 수도 있다), 여분 목숨, players 는 최대 사람 수
  9. text, sounds, board 화면에 나오는 모든 글, 소리, 점수판
examples/ 의 설계는 보고 배우는 것입니다. 베껴서 조금 고친 설계는 받지 않습니다."""


def lab(rgb) -> tuple[float, float, float]:
    """사람 눈에 보이는 차이로 잴 수 있는 색(CIELAB). 어두운 색끼리는 RGB 거리가 실제보다 작게 나온다."""
    r, g, b = (((v / 255 + .055) / 1.055) ** 2.4 if v > 10 else v / 255 / 12.92 for v in rgb)
    x, y, z = ((.4124 * r + .3576 * g + .1805 * b) / .9505, .2126 * r + .7152 * g + .0722 * b,
               (.0193 * r + .1192 * g + .9505 * b) / 1.089)
    x, y, z = (v ** (1 / 3) if v > .008856 else 7.787 * v + 16 / 116 for v in (x, y, z))
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def lane_notes(cells: set, bombs: int) -> list[str]:
    """원본의 폭탄 길(한 칸 너비, 4~12칸)과 다른 곳. 막지는 않는다."""
    (low, high), out = LIMITS["usual"]["cells"], []
    if wide := [p for p in sorted(cells) if {(p[0] + 1, p[1]), (p[0], p[1] + 1), (p[0] + 1, p[1] + 1)} <= cells]:
        out.append(f"길이 {wide[0]} 에서 두 칸 너비입니다. 넓은 방으로 쓸 때는 옆으로 비켜 지나가지 못하게 쓸고 지나가는 줄이나 돌아다니는 장애물을 넣으세요")
    if bombs and not low <= bombs <= high:
        out.append(f"폭탄 칸이 {bombs}개입니다. 적으면 그냥 지나가고 많으면 외우기 어렵습니다")
    return out


def near4(x: int, y: int):
    return (x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)


class Design:
    def __init__(self, raw: dict, path: str | None = None, loose: bool = False):
        """loose 는 못 읽은 곳이 있어도 넘어간다. 거절된 설계의 지형만 그려 볼 때 쓴다."""
        self.raw, self.path = raw, path
        need = {"concept", "dilemmas", "tileset", "void", "map", "floor", "scenery", "units", "stages",
                "beacons", "lives", "players", "text"}
        faults = [f"'{k}' 를 정하지 않았습니다" for k in sorted(need - set(raw))]
        more = {"rules", "level", "party", "bend", "options", "sounds", "board", "rect", "reveal", "facts"}
        faults += [f"'{k}' 는 모르는 항목입니다. 더 적을 수 있는 것: {', '.join(sorted(more))}" for k in sorted(set(raw) - need - more)]
        if faults:
            raise Refused(faults)
        self.rows = raw["map"]
        self.height, self.width = len(self.rows), max(map(len, self.rows), default=0)
        self.units, self.text, self.players = dict(raw["units"]), raw["text"], raw["players"]
        self.notes: list[str] = []              # 막지는 않고 알려 주는 것
        self.read_choices(loose)
        self.bosses: dict[int, dict] = {}       # 선택 항목 boss. 스테이지 → 설정. 적었을 때만 채워진다
        self.fights: dict[int, dict] = {}
        self.eud_speed = None                   # 선택 항목 eud_speed. 적었을 때만 채워진다
        self.habits: dict[int, float] = {}
        self.against: list[str] = []            # 견줄 설계 파일들
        self.faults: list[str] = []
        self.read_map()
        found = {"맵 그림: map": self.faults} if self.faults else {}
        if not loose:
            self.faults = []
            self.read_stages(bool(found))
            if self.faults:
                found["걸음과 비콘: stages, beacons"] = self.faults
            self.faults = []
            self.read_options(bool(found))
            if self.faults:
                found["선택 항목: options"] = self.faults
            if found:
                raise Refused(found)

    # --- 읽기 ---

    def read_choices(self, loose: bool) -> None:
        """진행 규칙, 난이도, 목숨처럼 그림과 상관없는 것. 안 적은 것은 무엇으로 두었는지 알린다."""
        raw, bad = self.raw, []
        self.bend, given = raw.get("bend", {}), raw.get("rules", {})
        if not isinstance(self.bend, dict) or set(self.bend) - set(BEND) or not all(str(v).strip() for v in self.bend.values()):
            bad.append("bend 에는 풀 검사와 까닭(사용자가 한 말)을 적습니다. 풀 수 있는 것: " + ", ".join(f"{k}({v})" for k, v in BEND.items()))
            self.bend = {}
        if not isinstance(given, dict) or set(given) - set(RULES):
            bad.append(f"rules 에 적을 수 있는 것은 {', '.join(RULES)} 입니다")
            given = {}
        self.rules = {**RULES, **given}
        go, (low, high) = self.rules["advance"], LIMITS["minutes"]
        whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
        if self.rules["win"] not in ("together", "first"):
            bad.append("rules.win 은 together(다 같이 이긴다)나 first(먼저 온 사람만 이긴다)입니다")
        if go not in ("one", "half", "all") and not (whole(go) and 1 <= go <= 6):
            bad.append("rules.advance 는 one(한 명만), half(절반), all(모두)이나 사람 수(1~6)입니다")
        if self.rules["short"] not in ("go", "lose"):
            bad.append("rules.short 는 올 사람이 모자랄 때 go(남은 사람이 다 오면 넘어간다)나 lose(진다)입니다")
        if self.rules["back"] not in ("beacon", "pad"):
            bad.append("rules.back 은 경주에서 죽었을 때 beacon(마지막 비콘부터)이나 pad(방금 떠난 안전지대부터)입니다")
        if self.rules["revive"] not in ("all", "missing"):
            bad.append("rules.revive 는 비콘에 닿았을 때 all(살아 있던 사람까지 모두 죽고 정한 마리 수로 새로 시작)이나 missing(살아 있던 유닛은 그대로 부르고 모자란 만큼만 채운다)입니다")
        if self.rules["minutes"] and not (whole(self.rules["minutes"]) and low <= self.rules["minutes"] <= high):
            bad.append(f"rules.minutes 는 제한 시간(분, {low}~{high})입니다. 없으면 0 입니다")
        self.race = self.rules["win"] == "first"
        if self.race and ({"advance", "short", "minutes"} & set(given)):
            bad.append("경주(rules.win 이 first)는 저마다 따로 달립니다. advance, short, minutes 는 적지 않습니다")
        if not self.race and "back" in given:
            bad.append("rules.back 은 경주에서만 씁니다. 함께 갈 때는 비콘에서 모두 되살아납니다")
        self.level = raw.get("level", "normal")
        if self.level not in play.LEVELS:
            bad.append(f"level 은 {', '.join(play.LEVELS)} 가운데 하나입니다")
            self.level = "normal"
        self.party = raw.get("party", min(4, self.players) if whole(self.players) else 4)
        if not whole(self.party) or whole(self.players) and not 1 <= self.party <= self.players:
            bad.append("party 는 난이도를 맞출 사람 수(1 부터 players 까지)입니다")
            self.party = 1
        for key, text in (("rules", "한 명만 닿으면 다 같이 넘어가고 이깁니다"), ("level", "보통으로 봅니다"), ("party", f"{self.party}명에 맞춥니다")):
            if key not in raw:
                self.notes.append(f"{key} 를 안 적었습니다. {text}")
        lives = raw["lives"]
        self.endless = lives == "endless"
        if isinstance(lives, list):     # 인원 보정: 1명일 때부터 차례로. 사람이 적을수록 많이 준다
            if not all(map(whole, lives)):
                bad.append("lives 목록에는 1명일 때부터 차례로 여분 목숨 수를 적습니다")
                lives = [0]
            elif any(a < b for a, b in zip(lives, lives[1:])) and "headcount" not in self.bend:
                bad.append("사람이 늘었는데 여분 목숨이 더 많습니다. 여분 목숨은 사람이 적을 때를 위한 것입니다. 사용자가 거꾸로 바라면 bend.headcount 에 까닭을 적으세요")
            if self.race and len(set(lives)) > 1:
                bad.append("경주(rules.win 이 first)는 서로 겨루므로 lives 가 몇 명이 하든 같습니다. 수 하나나 endless 를 적으세요")
            self.lives = lives
        else:
            self.lives = [0 if self.endless else lives] * (self.players if whole(self.players) else 1)
            if not self.race and not self.endless and self.players != 1:
                self.notes.append(f"lives 가 수 하나라 인원 보정이 꺼졌습니다. 몇 명이 하든 {lives}개입니다")
        if self.endless and not self.race and not self.rules["minutes"]:
            bad.append("lives 가 endless 면 질 일이 없습니다. rules.minutes 에 제한 시간을 적으세요")
        for unit, fact in raw.get("facts", {}).items():     # 표에 없는 조종 유닛. 재지 않은 값이라 알린다
            if unit in kinds.KNOWN and course.RUNNERS[unit] != tuple(fact):
                bad.append(f"facts.{unit} 은 이미 빠르기를 아는 유닛입니다. 지우세요")
            elif len(fact) != 2 or not 1 <= fact[0] <= 9 or not 8 <= fact[1] <= 31:
                bad.append(f"facts.{unit} 은 [한 프레임에 가는 픽셀(1~9), 몸집(픽셀, 31 까지)] 입니다")
            else:
                course.RUNNERS[unit] = tuple(fact)
                self.notes.append(f"{unit} 의 빠르기 {fact[0]} 는 설계가 적은 값입니다. 다르면 난이도도 다르니 게임에서 한 번 걸어 보세요")
        for unit in {self.units.get("runner"), *(v["runner"] for v in raw["beacons"].values() if isinstance(v, dict) and "runner" in v)} - {None, *raw.get("facts", {})}:
            if not kinds.runner(unit)[0]:
                kinds.learn(unit)
        if bad and not loose:
            raise Refused({"고른 것: rules, level, party, lives, bend, facts": bad})

    def read_map(self) -> None:
        bad = self.faults.append
        if self.height not in SIZES or self.width not in SIZES or any(len(r) != self.width for r in self.rows):
            bad(f"맵 그림이 {self.width}x{self.height} 입니다. 가로세로는 {SIZES} 가운데 하나이고 줄 길이가 모두 같아야 합니다")
            return
        self.at = {(x, y): c for y, row in enumerate(self.rows) for x, c in enumerate(row) if c != " "}
        self.path_tiles = {p for p, c in self.at.items() if not c.islower()}
        unknown = {c for c in self.at.values() if not re.match(r"[A-Z.1-9a-z]", c)}
        if unknown:
            bad(f"맵 그림에 모르는 글자가 있습니다: {''.join(sorted(unknown))}")
        letters = sorted({c for c in self.at.values() if c.isupper()})
        want = list(string.ascii_uppercase[:len(letters)])
        if letters != want or len(letters) < 2:
            bad(f"안전지대 글자가 A 부터 차례로 있어야 합니다. 지금은 {''.join(letters) or '없음'}")
            return
        self.pads = {}
        for c in letters:
            cells = {p for p, v in self.at.items() if v == c}
            xs, ys = [x for x, _ in cells], [y for _, y in cells]
            box = (min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
            if len(cells) != box[2] * box[3] or min(box[2:]) < 3 or len(cells) < 12:
                bad(f"안전지대 {c} 는 빈틈없는 네모이고 3칸 이상, 넓이 12칸 이상이어야 합니다 (여섯이 함께 섭니다). "
                    f"지금은 {box[2]}x{box[3]} 에 {len(cells)}칸")
            self.pads[c] = box
        self.letters = letters
        edge = [p for p in self.path_tiles if not (1 <= p[0] < self.width - 1 and 1 <= p[1] < self.height - 2)]
        if edge:
            bad(f"길이 맵 가장자리에 붙었습니다: {edge[0]}. 한 칸 이상(아래는 두 칸) 띄우세요")
        # 안전지대 사이의 덩이가 곧 스테이지다. 갈림길이면 덩이가 여럿일 수 있다.
        left = {p for p in self.path_tiles if not self.at[p].isupper()}
        self.lanes: dict[int, list[set]] = {}
        while left:
            todo, part, touch = [left.pop()], set(), set()
            while todo:
                p = todo.pop()
                part.add(p)
                for q in near4(*p):
                    if self.at.get(q, " ").isupper():
                        touch.add(self.at[q])
                    elif q in left:
                        left.remove(q)
                        todo.append(q)
            where = min(part)
            order = sorted(letters.index(c) for c in touch)
            if len(order) == 2 and order[1] == order[0] + 1:
                self.lanes.setdefault(order[1], []).append(part)
            elif len(order) < 2:
                bad(f"{where} 의 길이 {'안전지대 ' + letters[order[0]] + ' 한 곳에만' if order else '어디에도'} 닿습니다. "
                    "길이 끊겼으니 다음 안전지대까지 이으세요")
            else:
                bad(f"{where} 의 길이 안전지대 {', '.join(letters[i] for i in order)} 에 함께 닿습니다. "
                    "건너뛰는 길이 되니 사이를 한 칸 이상 띄우세요")
        for p, c in self.at.items():
            other = {self.at.get(q, " ") for q in near4(*p)} if c.isupper() else ()
            if any(o.isupper() and o != c for o in other):
                bad(f"안전지대 {c} 가 다른 안전지대와 {p} 에서 붙었습니다. 폭탄 구간 없이 넘어가게 됩니다")
                break
        for n in range(1, len(letters)):
            if n not in self.lanes and not self.faults:
                bad(f"안전지대 {letters[n - 1]} 에서 {letters[n]} 로 가는 길이 없습니다")

    def read_stages(self, torn: bool) -> None:
        """torn: 맵 그림을 못 읽었다. 그러면 그림과 맞대는 것은 건너뛴다."""
        bad = self.faults.append
        rows = self.raw["stages"]
        if not torn and len(rows) != len(self.letters) - 1:
            bad(f"안전지대가 {len(self.letters)}개면 스테이지는 {len(self.letters) - 1}개여야 하는데 stages 는 {len(rows)}개입니다")
        self.steps: dict[int, list[tuple[str, str, int]]] = {}
        self.names = {n: row.get("name", "") for n, row in enumerate(rows, 1)}
        for n, row in enumerate(rows, 1):
            self.steps[n] = self.read_steps(row.get("steps", []), f"스테이지 {n} 의 걸음")
            if extra := set(row) - {"name", "steps", "warn", "movers"}:
                bad(f"스테이지 {n} 에 모르는 칸이 있습니다: {', '.join(sorted(extra))}. name, steps, warn, movers 만 적습니다")
        self.warn = {n: row["warn"] for n, row in enumerate(rows, 1) if row.get("warn")}
        self.movers = {n: row["movers"] for n, row in enumerate(rows, 1) if row.get("movers")}
        self.clocked = self.race or bool(self.warn or self.movers) or any(">" in s for row in rows for s in row.get("steps", []))
        if any(not isinstance(v, int) or not 84 <= v <= 3000 for v in self.warn.values()):
            bad("warn 은 터지기 몇 ms 앞에서 알릴지(84~3000)입니다")
        if self.warn and "warn" not in self.units:
            bad(f"warn 을 쓰려면 units.warn 에 미리 떠 있을 유닛을 적으세요. 예: {', '.join(kinds.MARKS)}")
        elif self.warn:
            self.cast(f"예고 'warn={self.units['warn']}'", kinds.warning(self.units["warn"]))
        if self.faults or torn:
            return
        for n in self.movers:
            self.read_movers(n)
        for n in self.steps:
            drawn = {c for p, c in self.cells(n)}
            used = {c for _, groups, _ in self.steps[n] for c in groups}
            if drawn != used or not used and n not in self.movers:
                bad(f"스테이지 {n}: 그림의 무리는 {''.join(sorted(drawn)) or '없음'}, 걸음의 무리는 {''.join(sorted(used)) or '없음'} 입니다. 같아야 합니다")
        if extra := set(self.raw["beacons"]) - set(self.letters[1:-1]):
            bad(f"비콘은 출발과 도착이 아닌 안전지대에만 둡니다: {''.join(sorted(extra))}")

    def read_steps(self, lines: list, where: str) -> list[tuple[str, str, int]]:
        """'역할 13 400' 은 1번과 3번을 함께 터뜨리고 400ms 쉰다. '역할 1>5 84' 는 1번부터 5번까지 84ms 마다 쓸고 지나간다."""
        out = []
        for line in lines if isinstance(lines, list) else [lines]:
            m = re.fullmatch(r"(\w+) (?:([1-9]+)|([1-9])>([1-9])) (\d+)", line) if isinstance(line, str) else None
            if not m or m[1] not in self.units or m[1] in ("runner", "beacon", "goal", "warn"):
                self.faults.append(f"{where} '{line}' 을 읽지 못했습니다. '폭탄역할 무리들 ms' 나 '폭탄역할 1>5 ms' 꼴로 적고, 역할은 units 에 있어야 합니다")
            elif m[2]:
                out.append((m[1], "".join(sorted(set(m[2]))), int(m[5])))
            else:
                a, b = int(m[3]), int(m[4])
                out += [(m[1], str(g), int(m[5])) for g in range(a, b + (1 if b >= a else -1), 1 if b >= a else -1)]
        return out

    def read_movers(self, n: int) -> None:
        """돌아다니는 장애물. path 는 꺾이는 칸들이고, 끝까지 가면 되돌아온다. 첫 칸으로 돌아오게 적으면 한 방향으로 돈다."""
        bad, shape = self.faults.append, self.shape(n)
        for i, one in enumerate(self.movers[n], 1):
            who = f"스테이지 {n} 의 movers {i}번째"
            if not isinstance(one, dict) or set(one) != {"unit", "path"} or one["unit"] not in self.units or one["unit"] in ("runner", "beacon", "goal", "warn"):
                bad(f"{who} 에는 unit(units 의 역할)과 path(꺾이는 칸 [x, y] 의 목록)를 적습니다")
                continue
            unit, path = self.units[one["unit"]], [tuple(p) for p in one["path"]]
            if self.cast(f"{who}: 돌아다니는 장애물 {unit}", kinds.walker(unit)) and unit not in self.raw.get("facts", {}):
                kinds.learn(unit)
            if len(path) < 2:
                bad(f"{who}: path 에 두 칸 넘게 적으세요")
            for (x, y), (u, v) in zip(path, path[1:]):
                between = {(a, b) for a in range(min(x, u), max(x, u) + 1) for b in range(min(y, v), max(y, v) + 1)}
                if (x, y) == (u, v) or x != u and y != v or not between <= shape:
                    bad(f"{who}: {[x, y]} 에서 {[u, v]} 로 곧게 갈 수 없습니다. 가로나 세로로, 그 스테이지의 길 안에서만 다닙니다")

    def cast(self, who: str, found: tuple[list[str], list[str]]) -> bool:
        """유닛을 본 결과를 거절과 알림에 나눠 적는다. 쓸 수 있으면 True."""
        faults, notes = found
        if faults:
            self.faults.append(f"{who} 는 쓸 수 없습니다: {'. '.join(faults)}")
        self.notes += [note for note in notes if note not in self.notes]
        return not faults

    def read_options(self, torn: bool) -> None:
        """선택 항목. 적지 않으면 아무것도 하지 않는다. torn 이면 스테이지와 맞대는 것은 건너뛴다."""
        given, known = self.raw.get("options", {}), {"boss", "eud_speed"}
        if not isinstance(given, dict) or set(given) - known:
            self.faults.append("options 에 적을 수 있는 것은 boss, eud_speed 입니다"
                               + (f": {', '.join(sorted(set(given) - known))}" if isinstance(given, dict) else ""))
            return
        for spec in given["boss"] if isinstance(given.get("boss"), list) else [given["boss"]] if "boss" in given else []:
            self.read_boss(spec, torn)
        if "eud_speed" in given:
            self.read_speed(given["eud_speed"], torn)

    def read_speed(self, spec, torn: bool) -> None:
        bad, need, (low, high) = self.faults.append, {"speeds", "text"}, pace.LIMITS["speed"]
        if not isinstance(spec, dict) or set(spec) != need:
            bad(f"options.eud_speed 에는 {', '.join(sorted(need))} 를 모두 적습니다. 지금은 {', '.join(sorted(spec)) if isinstance(spec, dict) else spec}")
            return
        speeds, text, before = spec["speeds"], spec["text"], len(self.faults)
        if not isinstance(speeds, list) or not all(isinstance(v, int) and not isinstance(v, bool) and low <= v <= high for v in speeds):
            bad(f"options.eud_speed.speeds 는 1스테이지부터 차례로 적은 빠르기({low}~{high}, 원래 빠르기가 100)의 목록입니다")
        elif not torn and len(speeds) != len(self.steps):
            bad(f"options.eud_speed.speeds 가 {len(speeds)}개입니다. 스테이지마다 하나씩 {len(self.steps)}개를 적으세요")
        elif speeds[:1] != [100]:
            bad("options.eud_speed.speeds 의 첫 값은 100 이어야 합니다. 원래 빠르기를 먼저 익혀야 달라진 것을 압니다")
        else:
            steps = [abs(b - a) for a, b in zip(speeds, speeds[1:]) if a != b]
            if any(v < pace.LIMITS["step"] for v in steps):
                bad(f"options.eud_speed.speeds 가 바뀔 때는 {pace.LIMITS['step']} 이상 달라야 합니다. 덜 바뀌면 알아채지 못하고 죽습니다. 지금은 {min(steps)} 만 바뀌는 곳이 있습니다")
            if len(steps) < pace.LIMITS["changes"]:
                bad(f"options.eud_speed.speeds 가 {len(steps)}번 바뀝니다. {pace.LIMITS['changes']}번은 바뀌어야 켠 보람이 있습니다")
        if not isinstance(text, dict) or set(text) != set(pace.TEXT):
            bad(f"options.eud_speed.text 에는 {', '.join(pace.TEXT)} 를 모두 적습니다")
        if self.race or self.mixed:
            bad("eud_speed 는 유닛 종류마다 하나뿐인 빠르기를 바꿉니다. 저마다 다른 구간을 달리는 경주와 비콘에서 유닛을 바꾸는 맵에는 못 씁니다")
        if self.units.get("runner") not in course.RUNNERS:      # 까닭은 check_plain 이 적는다
            bad("eud_speed 를 쓰려면 조종 유닛부터 쓸 수 있는 것이어야 합니다")
            return
        for unit in [b["unit"] for b in self.bosses.values() if b["unit"] in pace.walk(self.units["runner"])[2]]:
            bad(f"보스 {unit} 는 조종 유닛 {self.units['runner']} 와 빠르기를 적는 자리(flingy)가 같아 함께 바뀝니다. 한쪽을 다른 유닛으로 바꾸세요")
        if len(self.faults) == before and not torn:
            self.eud_speed = spec

    def read_boss(self, spec, torn: bool) -> None:
        bad, need = self.faults.append, {"stage", "at", "unit", "hp", "text"}
        if not isinstance(spec, dict) or not need <= set(spec) <= need | {"steps", "fights", "blows"}:
            bad(f"options.boss 에는 {', '.join(sorted(need))} 를 모두 적고 steps, fights, blows 를 더 적을 수 있습니다. 지금은 {', '.join(sorted(spec)) if isinstance(spec, dict) else spec}")
            return
        whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
        n, at, hp, (low, high) = spec["stage"], spec["at"], spec["hp"], boss.LIMITS["hp"]
        fights = spec.get("fights", True)
        usable = spec["unit"] in boss.BODIES or self.cast(f"options.boss.unit '{spec['unit']}'", kinds.boss(spec["unit"], fights is True))
        if usable and spec["unit"] in {*self.units.values(), *self.swaps.values(), *(b["unit"] for b in self.bosses.values())}:
            bad(f"options.boss.unit 이 다른 데서도 쓰는 {spec['unit']} 입니다. 이름과 체력은 유닛 종류마다 하나라 폭탄이나 조종 유닛, 다른 보스까지 바뀝니다")
        if self.race:
            bad("경주에는 보스를 못 둡니다. 보스는 모두 함께 한 구간에 있을 때만 잡습니다")
        runner = self.runner(n) if not torn and whole(n) and n in self.steps else self.units.get("runner")
        if usable and not (torn and self.mixed) and not (runner in boss.ARMS and spec["unit"] in boss.BODIES):
            found = kinds.striker(runner, spec["unit"])
            self.cast(f"보스 {spec['unit']} 를 때릴 조종 유닛으로 '{runner}'", found)
        hps = [hp] * self.players if whole(hp) else hp
        if not isinstance(hps, list) or len(hps) != self.players or not all(whole(v) and low <= v <= high for v in hps):
            bad(f"options.boss.hp 는 보스 체력({low}~{high})입니다")
        elif isinstance(hp, list) and "headcount" not in self.bend:
            bad("options.boss.hp 는 몇 명이 하든 같습니다. 사람 수마다 다르게 하는 것은 사용자가 바랄 때만 bend.headcount 에 까닭을 적고 목록으로 적습니다")
        few, many = boss.LIMITS["blows"]
        if not isinstance(fights, bool) or "blows" in spec and not (fights and whole(spec["blows"]) and few <= spec["blows"] <= many):
            bad(f"options.boss.fights 는 보스가 반격하는지(true, false)이고, blows 는 반격할 때 한 마리가 버티는 대수({few}~{many})입니다")
        if not isinstance(spec["text"], dict) or set(spec["text"]) != set(boss.TEXT):
            bad(f"options.boss.text 에는 {', '.join(boss.TEXT)} 를 모두 적습니다")
        if not isinstance(at, (list, tuple)) or len(at) != 2 or not all(map(whole, at)):
            bad("options.boss.at 은 보스가 설 칸 [x, y] 입니다")
        if self.faults or torn:
            return
        if not whole(n) or n not in self.steps or not self.beacon(n):
            bad(f"options.boss.stage 는 입구에 비콘이 있는 스테이지여야 합니다. 죽어 있던 사람도 모두 되살아나 함께 잡습니다. "
                f"고를 수 있는 것: {', '.join(str(k) for k in self.steps if self.beacon(k))}")
            return
        spot, lane = tuple(at), self.shape(n)
        beside = [p for p in near4(*spot) if p in self.path_tiles]
        if not (1 <= spot[0] < self.width - 1 and 1 <= spot[1] < self.height - 2) or spot in self.at:
            bad(f"options.boss.at {spot} 은 길도 장식 지형도 아닌 빈칸이어야 합니다. 폭탄 칸에 두면 보스가 폭탄에 죽습니다")
        elif set(beside) - lane or len(beside) < boss.LIMITS["sides"]:
            bad(f"options.boss.at {spot} 은 스테이지 {n} 의 폭탄 길에만 두 군데 이상 붙어야 합니다. 지금은 {len(set(beside) & lane)}곳"
                + (", 다른 곳에도 붙어 있습니다" if set(beside) - lane else ""))
        if "steps" in spec:
            groups = {c for _, c in self.cells(n)}
            found = self.read_steps(spec["steps"], "options.boss.steps 의 걸음")
            if {c for _, g, _ in found for c in g} != groups:
                bad(f"options.boss.steps 는 stages 의 걸음과 같은 꼴이고, 스테이지 {n} 의 무리 {', '.join(sorted(groups))} 를 모두 써야 합니다")
            else:
                self.steps = {**self.steps, n: found}
        if n in self.bosses:
            bad(f"스테이지 {n} 에 보스가 둘입니다. 한 스테이지에 하나만 둡니다")
        if not self.faults:
            damage, body = boss.strength(spec, runner)
            self.bosses[n] = {**spec, "at": spot, "hp": hps, "runner": runner, "damage": damage, "body": body,
                              "heal": boss.HEAL if spec["unit"] not in boss.BODIES and kinds.row(spec["unit"])["regenerates_hp"] else 0}
            self.at[spot] = FLOOR
            self.path_tiles.add(spot)

    # --- 쓰는 쪽이 묻는 것 ---

    @classmethod
    def load(cls, path: str) -> "Design":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")), path)

    def changed(self, **values) -> "Design":
        return Design({**copy.deepcopy(self.raw), **values}, self.path)

    def pad(self, n: int) -> tuple[int, int, int, int]:
        """n 스테이지의 입구. 마지막 다음 번호는 도착점이다."""
        return self.pads[self.letters[n - 1]]

    def pad_tiles(self, n: int) -> set:
        x, y, w, h = self.pad(n)
        return {(a, b) for a in range(x, x + w) for b in range(y, y + h)}

    def cells(self, n: int) -> list[tuple[tuple[int, int], str]]:
        return sorted(((p, self.at[p]) for part in self.lanes[n] for p in part if self.at[p] != FLOOR),
                      key=lambda v: (v[0][1], v[0][0]))

    def shape(self, n: int) -> set:
        """n 스테이지에서 안전지대 사이의 칸 전부."""
        return set().union(*self.lanes[n])

    def beacon(self, n: int) -> int:
        """n 스테이지 입구의 비콘에서 한 사람이 받는 마리 수. 비콘이 없으면 0."""
        given = self.raw["beacons"].get(self.letters[n - 1], 0)
        return given.get("bodies", 0) if isinstance(given, dict) else given

    @property
    def swaps(self) -> dict[int, str]:
        """비콘에서 바뀌는 조종 유닛. {스테이지: 유닛}"""
        return {self.letters.index(c) + 1: v["runner"] for c, v in sorted(self.raw["beacons"].items())
                if isinstance(v, dict) and "runner" in v and c in self.letters}

    @property
    def mixed(self) -> bool:
        return bool(self.swaps)

    def runner(self, n: int) -> str:
        """n 스테이지의 조종 유닛."""
        return next((unit for k, unit in sorted(self.swaps.items(), reverse=True) if k <= n), self.units.get("runner"))

    def bomb_units(self) -> list[str]:
        """폭탄으로 터지는 유닛들."""
        return sorted({self.units[role] for rows in self.steps.values() for role, _, _ in rows})

    def need(self, people: int) -> int:
        """함께 갈 때 안전지대에 와야 하는 사람 수. 판에 남은 사람보다 많이 바라지 않는다."""
        go = self.rules["advance"]
        return people if go == "all" else (people + 1) // 2 if go == "half" else 1 if go == "one" else min(go, people)

    def rule_line(self) -> str:
        go, short = self.rules["advance"], self.rules["short"]
        if self.race:
            return "먼저 온 사람만 이긴다"
        who = {"one": "한 명만", "half": "절반이", "all": "모두"}.get(go, f"{go}명이")
        return f"{who} 닿으면 다 같이 넘어간다" + ("" if go == "one" else ", 모자라면 진다" if short == "lose" else ", 모자라면 남은 사람이 다 오면 넘어간다") + (
            f", 제한 {self.rules['minutes']}분" if self.rules["minutes"] else "")

    def walks(self, n: int) -> bool:
        """돌아다니는 장애물이 있는 스테이지인가."""
        return n in self.movers

    @property
    def zones(self) -> list[dict]:
        """바닥이 바뀌는 구간 [{from: 안전지대 글자, pad, bomb}]. 하나로 적었으면 A 부터 끝까지다."""
        floor = self.raw["floor"]
        return [{"from": "A", **floor}] if isinstance(floor, dict) else floor

    def zone(self, letter: str) -> dict:
        """이 안전지대와 거기서 나가는 길의 바닥 {pad, bomb}."""
        return next(z for z in reversed(self.zones) if z["from"] <= letter)

    def eyes(self, n: int) -> list[tuple[int, int]]:
        """n 스테이지를 밝힐 자리. 양쪽 안전지대의 가운데와, 거기서 안 보이는 칸이 있으면 길 위의 칸을 더한다."""
        middle = lambda k: (self.pad(k)[0] + self.pad(k)[2] // 2, self.pad(k)[1] + self.pad(k)[3] // 2)
        dark, out = set(self.shape(n)), []
        far = lambda s: {p for p in dark if (p[0] - s[0]) ** 2 + (p[1] - s[1]) ** 2 > SIGHT ** 2}
        for spot in (middle(n + 1), middle(n)):
            out.append(spot)
            dark = far(spot)
        while dark:
            out.append(min(dark, key=lambda s: (len(far(s)), s)))
            dark = far(out[-1])
        return out

    def pace(self, n: int) -> float:
        """n 스테이지에서 조종 유닛이 원래의 몇 배로 걷나. eud_speed 를 안 켜면 언제나 1."""
        return self.eud_speed["speeds"][n - 1] / 100 if self.eud_speed else 1.0

    def shifted(self, n: int) -> int:
        """n 스테이지에 들어설 때 빠르기가 얼마나 바뀌나(%). 안 바뀌면 0."""
        return self.eud_speed["speeds"][n - 1] - self.eud_speed["speeds"][n - 2] if self.eud_speed and n > 1 else 0

    def waves(self, n: int) -> course.Beat:
        cells = self.cells(n)
        beat = course.Beat([([p for p, c in cells if c in groups], wait) for _, groups, wait in self.steps[n]])
        if self.clocked:
            routes = [course.patrol(one["path"], course.RUNNERS[self.units[one["unit"]]][0]) for one in self.movers.get(n, [])]
            longest, period = max((len(where) for where, _ in routes), default=0), beat.period()
            beat.clocked, beat.late = True, course.ticks(self.warn[n]) if n in self.warn else 0
            beat.loop = period * max(1, math.ceil(longest / period)) if period else longest
            beat.orders = [orders for _, orders in routes]
            beat.spots = [[where[min(t, len(where) - 1)] for where, _ in routes] for t in range(beat.loop)] if routes else []
        return beat

    def course(self, n: int, part: set | None = None) -> tuple[set, set, set, list]:
        """course.py 에 넘길 것. part 를 주면 갈림길 가운데 그 길만 본다."""
        start, goal = self.pad_tiles(n), self.pad_tiles(n + 1)
        between = part if part is not None else self.shape(n)
        return start | goal | between, start, goal, self.waves(n)

    # --- 폭탄 로케이션 ---

    def boxes(self, n: int, shapes) -> list[tuple[str, list]]:
        """로케이션 하나가 맡는 칸들. 함께 터지는 이웃 칸을 shapes 크기로 묶는다."""
        left, out = dict(self.cells(n)), []
        while left:
            (x, y), group = next(iter(left.items()))
            for w, h in shapes:
                box = [(a, b) for b in range(y, y + h) for a in range(x, x + w)]
                if all(left.get(p) == group for p in box):
                    break
            for p in box:
                del left[p]
            out.append((group, box))
        return out

    def actions(self, n: int, boxes: list) -> int:
        """트리거 하나에 드는 액션 수. 박자를 세는 방식은 걸음마다 트리거가 따로라 가장 큰 걸음만 본다."""
        if self.clocked:
            return 4 + max((3 * sum(g in groups for g, _ in boxes) for _, groups, _ in self.steps[n]), default=0)
        return 2 + sum(2 + 2 * sum(g in groups for g, _ in boxes) for _, groups, _ in self.steps[n])

    def bombs(self, spare: int = 0) -> dict[int, list[tuple[str, list]]]:
        """스테이지마다 폭탄 로케이션. 자리나 액션이 모자란 스테이지만 두 칸, 네 칸씩 묶는다."""
        ways = [((1, 1),), ((1, 2), (2, 1), (1, 1)), ((2, 2), (1, 2), (2, 1), (1, 1))]
        level = dict.fromkeys(self.steps, 0)
        made = {n: [self.boxes(n, way) for way in ways] for n in self.steps}
        for n in self.steps:
            while self.actions(n, made[n][level[n]]) > ACTIONS:
                level[n] += 1
                if level[n] == len(ways):
                    raise Refused([f"스테이지 {n}: 한 바퀴에 터지는 칸이 너무 많아 트리거 하나(액션 {ACTIONS}개)에 안 들어갑니다. "
                                   "폭탄 칸을 2x2 덩이로 모으거나 걸음 수를 줄이세요"])
        room = LOCATIONS - len(self.letters) - spare - len(self.bosses) - len(self.others())
        while (used := sum(len(made[n][level[n]]) for n in made)) > room:
            gain = {n: len(made[n][level[n]]) - len(made[n][level[n] + 1]) for n in made if level[n] + 1 < len(ways)}
            if not gain or not max(gain.values()):
                raise Refused([f"로케이션이 {used - room}개 모자랍니다. 폭탄 칸을 줄이거나 같은 무리끼리 붙이세요"])
            level[max(gain, key=gain.get)] += 1
        return {n: made[n][level[n]] for n in made}

    def others(self) -> list[tuple[str, int, int, int, int]]:
        """안전지대, 폭탄, 보스 말고 더 드는 로케이션: 불을 밝힐 자리, 돌아다니는 장애물과 그 꺾이는 칸."""
        out, pads = [], {}
        for n in self.steps:
            for k, (x, y) in enumerate(self.eyes(n)[2:], 1):
                out.append((f"eye {n}-{k}", x, y, 1, 1))
            for i, one in enumerate(self.movers.get(n, []), 1):
                out.append((f"mover {n}-{i}", *one["path"][0], 1, 1))
                out += [(f"way {n}-{i}-{k}", x, y, 1, 1) for k, (x, y) in enumerate(one["path"])]
        return out

    # --- 최소 품질 ---

    def check(self) -> dict:
        """기준에 못 미치면 까닭을 모두 모아 Refused 를 낸다. 통과하면 잰 숫자를 준다."""
        wrong, found = {}, {}
        for kind, step in (("고른 것: tileset, void, floor, scenery, units, players, lives, concept, dilemmas", self.check_plain),
                           ("글과 소리: text, stages 의 name, sounds, board", self.check_text),
                           ("예시와 겹침: map, stages 의 steps, text", self.check_copy),
                           ("모양과 박자: map, stages, scenery", self.check_shape),
                           ("유닛이 나오는 칸: units, map, stages 의 movers, options.boss.at", self.check_spots),
                           ("선택 항목: options.boss", self.check_boss),
                           ("선택 항목: options.eud_speed", self.check_speed),
                           ("난이도: level, party, stages 의 steps, lives, beacons", self.check_play)):
            if step in (self.check_shape, self.check_spots, self.check_boss, self.check_speed, self.check_play) and any(k.startswith("고른 것") for k in wrong):
                continue        # 유닛이나 지형을 모르면 잴 수 없다
            self.faults = []
            found = step() or found
            if self.faults:
                wrong[kind] = self.faults
        if wrong:
            raise Refused(wrong, found)
        return found

    def check_plain(self) -> None:
        bad = self.faults.append
        if not str(self.raw["concept"]).strip() or not 2 <= len(self.raw["dilemmas"]) <= 4:
            bad("concept 한 문장과 dilemmas 두세 가지를 먼저 적으세요. 고민할 것이 없으면 재미없는 맵입니다")
        if self.raw["tileset"] not in TILESETS:
            bad(f"tileset 은 {', '.join(TILESETS)} 가운데 하나입니다")
        for c, v in self.raw["beacons"].items():
            given = v if isinstance(v, dict) else {"bodies": v}
            if not {"bodies"} <= set(given) <= {"bodies", "runner"} or given["bodies"] not in (1, 2, 3):
                bad(f"beacons.{c} 는 한 사람이 받는 마리 수(1~3)이거나 {{\"bodies\": 마리 수, \"runner\": 바꿀 유닛}} 입니다")
        if self.players not in range(1, 7):
            bad("players 는 1~6 입니다")
        elif len(self.lives) != self.players or any(v not in range(31) for v in self.lives):
            bad(f"lives 는 1명일 때부터 {self.players}명일 때까지 여분 목숨(0~30)을 차례로 적은 목록입니다. 인원 보정을 끄면 수 하나, 끝없이 주면 endless 입니다")
        for unit in sorted({self.units.get("runner", "(units.runner 가 비었음)"), *self.swaps.values()}):
            self.cast(f"조종 유닛 '{unit}'", kinds.runner(unit, unit in self.raw.get("facts", {})))
        runners = {self.units.get("runner"), *self.swaps.values()}
        walkers = {one["unit"] for rows in self.movers.values() for one in rows}
        bombs = {role for rows in self.steps.values() for role, _, _ in rows}
        for role, unit in self.units.items():
            if role in ("beacon", "goal"):
                if unit not in ("Terran Beacon", "Zerg Beacon", "Protoss Beacon"):
                    bad(f"{role} 은 Terran/Zerg/Protoss Beacon 가운데 하나입니다")
            elif role not in ("runner", "warn"):
                if role not in walkers:
                    self.cast(f"폭탄 '{role}={unit}'", kinds.bomb(unit))
                if unit in runners:
                    bad(f"'{role}' 이 조종 유닛과 같은 {unit} 입니다. 화면에서 가려낼 수 없습니다")
        for role in walkers & set(self.units):       # 폭탄은 종류째로 치우므로 함께 지워진다
            if self.units[role] in {self.units.get(b) for b in bombs | {"warn"}}:
                bad(f"돌아다니는 장애물 '{role}' 이 폭탄이나 예고와 같은 {self.units[role]} 입니다. 폭탄을 치울 때 함께 사라집니다")
        if self.units.get("warn") in {self.units.get(b) for b in bombs}:
            bad("units.warn 은 폭탄과 다른 유닛이어야 합니다. 예고인지 폭탄인지 가려낼 수 없습니다")
        if not {"beacon", "goal"} <= set(self.units):
            bad("units 에 beacon 과 goal 도 적으세요")
        drawn = set(self.at.values())
        if set(self.raw["scenery"]) != {c for c in drawn if c.islower()}:
            bad(f"scenery 에 적을 것은 {', '.join(sorted(c for c in drawn if c.islower())) or '없음'} 인데 {', '.join(sorted(self.raw['scenery'])) or '없음'} 이 있습니다")
        if extra := set(self.raw.get("rect", "")) - set(self.raw["scenery"]):
            bad(f"rect 에는 네모로 깔 장식 지형의 글자를 적습니다: {''.join(sorted(extra))} 는 scenery 에 없습니다")
        zones = self.zones
        if not zones or any(set(z) != {"from", "pad", "bomb"} for z in zones) or [z["from"] for z in zones] != sorted({z["from"] for z in zones} & set(self.letters)) or zones[0]["from"] != "A":
            bad("floor 는 {pad, bomb} 이거나, 구간마다 다르면 [{from: 안전지대 글자, pad, bomb}] 목록입니다. 첫 구간은 A 이고 차례로 적습니다")
            return
        show = self.raw.get("reveal", {"how": "stage"})
        if not isinstance(show, dict) or show.get("how") not in ("stage", "all") or show["how"] == "all" and not str(show.get("why", "")).strip():
            bad("reveal 은 {how: stage}(지금 구간만 보인다)이거나 {how: all, why: 까닭}(처음부터 다 보인다)입니다")
        self.check_floor()

    def check_floor(self) -> None:
        bad, name = self.faults.append, self.raw["tileset"]
        if name not in TILESETS:
            return
        grounds = scmap.terrain_types_table(TILESETS.index(name))
        if self.raw["void"] not in VOIDS[name]:
            bad(f"void '{self.raw['void']}' 는 걸을 수 있거나 없는 지형입니다. {name} 에서는 {', '.join(VOIDS[name])} 를 쓰세요")
        for key, given in (*(("floor", z) for z in self.zones), ("scenery", self.raw["scenery"])):
            usable = [g for g in grounds if g not in VOIDS[name] and not (key == "floor" and g == "High Water")]
            for c, ground in given.items():
                if c != "from" and ground not in usable:
                    bad(f"{key}.{c} 의 '{ground}' 는 쓸 수 없습니다. {name} 에서 쓸 수 있는 것: {', '.join(usable)}")
        if self.faults:
            return
        color = scmap._tile_colors(TILESETS.index(name))
        for z in self.zones:
            names = z["pad"], z["bomb"], self.raw["void"]
            pad, bomb, void = (lab(color[int(grounds[g]["groups"][0])]) for g in names)
            if (far := math.dist(pad, bomb)) < LIMITS["color"]:
                bad(f"floor: 안전지대({names[0]})와 폭탄 길({names[1]})의 바닥 색이 비슷합니다 "
                    f"(차이 {far:.0f}, {LIMITS['color']} 이상). 어디까지 안전한지 안 보이니 다른 지형을 고르세요")
            if (far := math.dist(bomb, void)) < SINK[name]:
                bad(f"floor.bomb: 폭탄 길({names[1]})이 못 가는 곳({names[2]})에 묻힙니다 (색 차이 {far:.0f}, {SINK[name]} 이상). "
                    "길이 어디로 이어지는지 안 보이니 NOTES.md 의 색 표에서 다른 지형을 고르세요")

    def check_text(self) -> None:
        bad = self.faults.append
        for key in sorted(set(self.text) - set(TEXT) - {"briefing"}):
            bad(f"text.{key} 는 모르는 칸입니다")
        waits, endings = self.rules["advance"] != "one", {"win", "lose"}
        used = {k for k, on in (("lives", max(self.lives) > 0), ("respawn", max(self.lives) > 0 or self.endless), ("out", not self.endless),
                                ("checkpoint", self.raw["beacons"]), ("wait", waits), ("first", self.race), ("timeup", self.rules["minutes"]),
                                ("board", "board" in self.raw), ("swap", self.mixed), ("runner_name", "runner_name" in self.text)) if on}
        used |= {"title", "description", "force_players", "force_bombs", "welcome", "objectives", "stage"} | endings
        lines = [(f"text.{k}", self.text.get(k), *TEXT[k]) for k in TEXT if k in used]
        briefing = self.text.get("briefing") or []
        if not 3 <= len(briefing) <= 8:
            bad("text.briefing 은 3~8줄로 적으세요")
        lines += [(f"text.briefing {i}번째 줄", v, 60, "", "") for i, v in enumerate(briefing, 1)]
        lines += [(f"스테이지 {n} 의 name", v, 16, "", "") for n, v in self.names.items()]
        for one in self.bosses.values():
            lines += [(f"options.boss.text.{k}", one["text"][k], *v) for k, v in boss.TEXT.items()]
        sounds, board = self.raw.get("sounds", {}), self.raw.get("board", "stage")
        if set(sounds) - set(SOUNDS) or not all(re.fullmatch(r"sound\\.+\.wav", str(v), re.I) for v in sounds.values()):
            bad(f"sounds 는 때마다 부를 소리입니다. 때: {', '.join(SOUNDS)}. 소리는 sound\\Misc\\Button.wav 처럼 스타에 있는 것을 적습니다")
        if board not in BOARDS:
            bad(f"board 는 점수판에 무엇을 셀지입니다: {', '.join(BOARDS)}")
        if self.eud_speed:
            lines += [(f"options.eud_speed.text.{k}", self.eud_speed["text"][k], *v) for k, v in pace.TEXT.items()]
            if "EUD" not in str(self.eud_speed["text"]["description"]):
                bad("options.eud_speed.text.description 에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다")
        for name, value, size, must, may in lines:
            if not isinstance(value, str) or (not value.strip() and name != "text.runner_name"):
                bad(f"{name} 이 비었습니다")
                continue
            if len(plain(value)) > size:        # 색 코드는 안 보이니 세지 않는다
                bad(f"{name} 이 {len(plain(value))}자입니다. {size}자 안으로 줄이세요")
            fields = set(re.findall(r"\{(\w*)\}", value))
            if not set(must.split()) <= fields <= set((must + " " + may).split()):
                bad(f"{name} 에 넣을 값은 {{{'}, {'.join((must + ' ' + may).split()) or ''}}} 입니다. 지금은 {sorted(fields)}")
            if re.search(r"을\(를\)|를\(을\)|이\(가\)|가\(이\)|은\(는\)|는\(은\)|\(으\)로", value):
                bad(f"{name} 의 조사를 하나로 고르세요: {value}")
            try:
                value.encode("cp949")
            except UnicodeEncodeError as e:
                bad(f"{name} 에 맵에 못 적는 글자가 있습니다: {value[e.start:e.end]}")
            if name in INGAME and (odd := {c for c in value if c < " " and c != "\n"} - set(COLORS)):
                bad(f"{name} 에 안 쓰는 색 코드 {', '.join(f'0x{ord(c):02X}' for c in sorted(odd))} 가 있습니다. 게임 안 글에는 0x02 0x03 0x04 0x06 0x07 만 씁니다")
        if left := [what for code, what in GOAL.items() if code not in str(self.text.get("objectives"))]:
            bad(f"text.objectives 에 색을 넣으세요: {', '.join(left)}. 임무 창에서 이기고 지는 법이 색으로 갈려야 합니다 (NOTES.md \"글자 색\")")
        names = list(self.names.values())
        if len(set(names)) != len(names):
            bad("스테이지 이름이 겹칩니다. 무엇이 다른지 이름으로 알려 주세요")

    def check_copy(self) -> None:
        """예시나 먼저 만든 맵(--against)을 베껴 조금 고친 설계를 막는다. 예시 파일 자체는 그대로 만들 수 있다."""
        if "similar" in self.bend:
            return

        def said(raw):
            values = [*raw["text"].values(), *(s.get("name", "") for s in raw["stages"])]
            return {plain(v) for value in values for v in (value if isinstance(value, list) else [value]) if len(plain(v)) > 5}

        def lanes(raw):
            d = Design(raw, loose=True)
            return {n: d.shape(n) for n in d.lanes}

        pool = {f"흔한 모양 '{name}'": lane.drawn(rows) for name, rows in lane.COMMON.items()}
        for file in [*sorted((HERE / "examples").glob("*.json")), *map(Path, self.against)]:
            if self.path and Path(self.path).resolve() == file.resolve():
                continue
            other = json.loads(file.read_text(encoding="utf-8"))
            if "options" in other and not (self.path and Path(self.path).resolve().parent == file.resolve().parent):
                for name, mine in (*(("boss", one) for one in self.bosses.values()), ("eud_speed", self.eud_speed)):
                    given = other["options"].get(name, {})
                    theirs = [v for one in (given if isinstance(given, list) else [given]) for v in one.get("text", {}).values()]
                    if mine and (shared := {plain(v) for v in theirs if len(plain(v)) > 5} & set(map(plain, mine["text"].values()))):
                        self.faults.append(f"예시 {file.stem} 의 글이 options 에 그대로 있습니다: {sorted(shared)[0]!r}. 새로 쓰세요")
            if "map" not in other:
                continue
            path = {(x, y) for y, row in enumerate(other["map"]) for x, c in enumerate(row) if c != " " and not c.islower()}
            share = len(path & self.path_tiles) / len(path | self.path_tiles)
            if share > .6:
                self.faults.append(f"길이 예시 {file.stem} 와 {share:.0%} 겹칩니다. 구도를 새로 그리세요")
            if (len(other["stages"]), other["beacons"], other["lives"]) == (len(self.steps), self.raw["beacons"], self.raw["lives"]):
                self.notes.append(f"스테이지 수, 비콘 자리와 마리 수, 여분 목숨이 {file.stem} 와 모두 같습니다. 이 맵의 고비가 어디인지 보고 새로 정하세요")
            steps = [s.get("steps") for s in other["stages"]]
            same = [n for n, row in enumerate(self.raw["stages"], 1) if row.get("steps") and row["steps"] in steps]
            if len(same) > len(self.steps) / 3:
                self.faults.append(f"스테이지 {', '.join(map(str, same))} 의 걸음이 예시 {file.stem} 와 똑같습니다. 새로 짜세요")
            pool |= {f"예시 {file.stem} {n}": s for n, s in lanes(other).items()}
            if shared := said(other) & said(self.raw):
                self.faults.append(f"예시 {file.stem} 의 글이 그대로 있습니다: {sorted(shared)[0]!r} 등 {len(shared)}개. 새로 쓰세요")

        mine, top = {n: self.shape(n) for n in self.steps}, int(len(self.steps) * LIMITS["same"])
        same = {n: name for n in mine if (name := lane.alike(mine[n], pool))}
        if len(same) > top:
            self.faults.append(f"폭탄 길 {len(same)}개가 이미 있는 모양입니다({top}개까지). 돌리거나 뒤집은 것, 한 칸만 다른 것도 같은 모양입니다. "
                               "NOTES.md \"폭탄 길 짜기\" 로 새로 그리세요: " + ", ".join(f"스테이지 {n} = {v}" for n, v in same.items()))
        again = {n: m for n in mine if (m := lane.alike(mine[n], {k: v for k, v in mine.items() if k < n}))}
        if len(again) > top:
            self.faults.append(f"한 맵 안에서 폭탄 길 {len(again)}개가 앞에 나온 모양입니다({top}개까지): "
                               + ", ".join(f"스테이지 {n} = 스테이지 {m}" for n, m in again.items()))

    def lag(self, n: int = 1) -> float:
        """n 스테이지에서 저글링보다 몇 배 느린가. 시간 기준은 저글링으로 잰 것이라 느린 유닛에게는 그만큼 늘려 준다."""
        return max(1, course.RUNNERS["Zerg Zergling"][0] / (course.RUNNERS[self.runner(n)][0] * self.pace(n)))

    def check_shape(self) -> None:
        bad = self.faults.append
        seen = {}
        usual, note = LIMITS["usual"], self.notes.append
        low, high = LIMITS["stages"]
        if not low <= len(self.steps) <= high:
            bad(f"스테이지가 {len(self.steps)}개입니다. {low}~{high}개까지 됩니다")
        elif not usual["stages"][0] <= len(self.steps) <= usual["stages"][1]:
            note(f"스테이지가 {len(self.steps)}개입니다. 한 판이 생각한 길이인지 보세요")
        ends = [1, *(n for n in self.steps if self.beacon(n)), len(self.steps) + 1]
        if (gap := max(b - a for a, b in zip(ends, ends[1:]))) > usual["gap"] and not self.race and not self.endless:
            note(f"비콘 없이 {gap}스테이지가 이어집니다. 먼저 죽은 사람이 그동안 구경만 합니다")
        for n in self.steps:
            for text in lane_notes(self.shape(n), len(self.cells(n))):
                note(f"스테이지 {n}: {text}")
            (shortest, longest), turn = LIMITS["wait"], sum(w for _, _, w in self.steps[n])
            if any(not shortest <= wait <= longest for _, _, wait in self.steps[n]):
                bad(f"스테이지 {n}: 기다리는 시간은 {shortest}~{longest}ms 입니다")
            if turn > LIMITS["period"]:
                bad(f"스테이지 {n}: 한 바퀴가 {LIMITS['period']}ms 를 넘습니다. 보고 외울 수 없습니다")
            elif turn > usual["period"] * self.lag(n):
                note(f"스테이지 {n}: 한 바퀴가 {turn / 1000:.1f}초입니다. 외우기에 깁니다")
            when = {}
            for group in {c for _, c in self.cells(n)}:
                when.setdefault(tuple(group in g for _, g, _ in self.steps[n]), []).append(group)
            for groups in when.values():
                if len(groups) > 1:
                    bad(f"스테이지 {n}: 무리 {', '.join(sorted(groups))} 가 늘 함께 터집니다. 같은 숫자로 그리세요")
            x0, y0 = min(x for x, _ in self.shape(n)), min(y for _, y in self.shape(n))
            looks = json.dumps([sorted([x - x0, y - y0, self.at[x, y]] for x, y in self.shape(n)), [s[1:] for s in self.steps[n]],
                                [[[x - x0, y - y0] for x, y in one["path"]] for one in self.movers.get(n, [])]])
            if looks in seen:
                bad(f"스테이지 {n} 이 스테이지 {seen[looks]} 와 똑같습니다")
            seen.setdefault(looks, n)
        xs, ys = [x for x, _ in self.path_tiles], [y for _, y in self.path_tiles]
        if min((max(xs) - min(xs)) / self.width, (max(ys) - min(ys)) / self.height) < usual["spread"]:
            note("길이 맵 한쪽에 몰렸습니다. 맵을 줄이거나 길을 가로세로로 더 펼치세요")
        void = 1 - len(self.at) / (self.width * self.height)
        if void > usual["void"]:
            note(f"맵의 {void:.0%} 가 빈 곳입니다. 맵을 줄이거나 장식 지형(소문자)을 그리세요")
        for c, ground in self.raw["scenery"].items():
            far_x, far_y = (1, 1) if c in self.raw.get("rect", "") else beach(self.raw["tileset"], ground)
            for x, y in (p for p, v in self.at.items() if v == c):
                if any((x + a, y + b) in self.path_tiles
                       for a in range(-far_x, far_x + 1) for b in range(-far_y, far_y + 1)):
                    bad(f"장식 지형 {c} ({ground}) 가 ({x}, {y}) 에서 길에 너무 가깝습니다. 가로 {far_x}칸, 세로 {far_y}칸 "
                        "넘게 띄우세요(sketch.py 의 land 는 알아서 띄웁니다). 기슭이 번져 길과 이어지면 옆으로 빠져나갑니다")
                    break
    def check_spots(self) -> None:
        """트리거가 유닛을 만드는 칸에 몸이 다 들어가나."""
        made = {}
        for n, rows in self.steps.items():
            for role, groups, _ in rows:
                made.setdefault(self.units[role], []).extend(p for p, c in self.cells(n) if c in groups)
        for rows in self.movers.values():
            for one in rows:
                made.setdefault(self.units[one["unit"]], []).append(tuple(one["path"][0]))
        for one in self.bosses.values():
            made.setdefault(one["unit"], []).append(one["at"])
        for unit, spots in made.items():
            stuck = sorted({(x, y) for x, y in spots for a, b in kinds.spills(unit) if (x + a, y + b) not in self.path_tiles})
            if stuck:
                self.faults.append(f"{unit} 는 몸이 한쪽으로 치우쳐 옆 칸까지 나옵니다. 그쪽이 막힌 칸 {len(stuck)}곳(예: {stuck[0]})에서는 벽에 걸려 안 나오니 "
                                   "다른 유닛을 쓰거나 그 칸을 옮기세요")

    def check_boss(self) -> None:
        """보스를 켰을 때만. 치고 빠져야 이기는지 기준 인원으로 잰다."""
        for n, one in self.bosses.items():
            runner, at, unit = self.runner(n), one["at"], one["unit"]
            reach = boss.arms(runner, unit)[3]
            for k in range(1, n + 1):
                if (far := boss.apart(self.pad(k), at, runner, unit)) <= reach:
                    self.faults.append(f"안전지대 {self.letters[k - 1]} 에서 보스까지 {far:.1f}타일입니다. {runner} 는 {reach}타일 안의 적에게 저절로 달려들어 폭탄에 죽습니다. "
                                       "at 을 더 멀리 잡으세요")
            if one["body"] and (far := boss.apart(self.pad(n), at, runner, unit) * course.TILE) <= (need := boss.gun(unit)[3]):
                self.faults.append(f"{unit} 는 {need / course.TILE:.1f}타일까지 때리는데 안전지대 {self.letters[n - 1]} 까지 {far / course.TILE:.1f}타일입니다. 쉬는 사람까지 맞으니 "
                                   "at 을 더 멀리 잡거나 사거리가 짧은 보스를 쓰세요")
            for k in range(1, n):       # 지나온 길은 폭탄이 꺼져 있어 거기서 때리면 피할 일이 없다
                if (far := min(boss.apart((*p, 1, 1), at, runner, unit) for p in self.shape(k))) <= reach:
                    self.faults.append(f"폭탄이 꺼진 스테이지 {k} 의 길에서 보스까지 {far:.1f}타일입니다. {runner} 가 거기 서서 때릴 수 있습니다({reach}타일보다 멀어야 합니다). "
                                       "at 을 더 멀리 잡으세요")
            found = boss.measure(self.course(n), runner, at, unit, MISSES, self.pace(n))
            faults, notes, rest = boss.judge(found, one, [30] * self.players if self.endless else self.lives, self.beacon(n), MISSES, self.party)
            self.faults += faults
            self.notes += notes
            self.fights[n] = {**found, **rest}

    def check_speed(self) -> None:
        """eud_speed 를 켰을 때만. 빠르기가 달라진 것이 실제로 다른 박자가 되는지 잰다. 건널 수 있는지는 check_play 가 그 빠르기로 잰다."""
        if not self.eud_speed:
            return
        self.habits = {n: pace.habit(self.course(n), self.units["runner"], self.pace(n)) for n in self.steps if self.pace(n) != 1}
        mean = sum(self.habits.values()) / max(1, len(self.habits))
        if mean > pace.LIMITS["habit"]:
            self.faults.append(f"빠르기가 달라진 스테이지에서 원래 박자대로 가도 {mean:.0%} 가 삽니다({pace.LIMITS['habit']:.0%} 이하). "
                               "달라진 것이 놀이에 안 드러나니 speeds 를 100 에서 더 멀리 잡으세요")

    def check_play(self) -> dict:
        """스테이지를 굴려 잰다."""
        try:
            self.bombs()
        except Refused as e:
            self.faults += e.faults
        found, bad, notes = play.judge(self)
        self.faults += bad
        self.notes += notes
        return found
