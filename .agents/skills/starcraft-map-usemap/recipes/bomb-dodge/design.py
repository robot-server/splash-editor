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
import lane  # noqa: E402
import pace  # noqa: E402
from sketch import beach  # noqa: E402

SIZES = (64, 96, 128, 192, 256)
TILESETS = ("badlands", "space", "installation", "ashworld", "jungle", "desert", "ice", "twilight")
LOCATIONS = 254                 # 255자리 가운데 하나는 Anywhere 다
ACTIONS = 64
FLOOR = "."
# 타일셋마다 걸을 수 없어서 길 바깥을 덮을 수 있는 지형
VOIDS = {"badlands": ("Water",), "space": ("Space",), "installation": ("Bottomless Pit",), "ashworld": ("Magma",),
         "jungle": ("Water",), "desert": ("Tar",), "ice": ("Water",), "twilight": ("Water",)}

# 폭탄은 32x32 칸에 서야 하고 "Men" 으로 죽어야 한다. 건물·대형 유닛은 안 된다.
BOMBS = ("Zerg Scourge", "Terran Firebat", "Protoss Zealot", "Terran Marine", "Terran Medic",
         "Terran SCV", "Protoss Probe", "Zerg Drone", "Zerg Zergling", "Zerg Hydralisk",
         "Zerg Broodling", "Protoss High Templar", "Kakaru (Twilight)")

# 글 칸: (가장 긴 길이, 꼭 들어갈 값, 넣어도 되는 값)
TEXT = {
    "title": (20, "", ""), "description": (90, "", ""), "force_players": (12, "", ""), "force_bombs": (12, "", ""),
    "runner_name": (12, "", ""), "welcome": (140, "", "title"), "objectives": (120, "", ""),
    "lives": (50, "lives", ""), "stage": (30, "n name", ""), "checkpoint": (40, "", "bodies"),
    "respawn": (40, "", ""), "out": (50, "", ""), "win": (40, "", ""), "lose": (40, "", ""),
}
# 게임 안에 나오는 글과, 거기 쓰는 색 코드(기본색, 노랑, 흰색, 빨강, 초록). 대기실과 브리핑은 색이 다르게 나와서 넣지 않는다.
INGAME = {*(f"text.{k}" for k in ("welcome", "objectives", "lives", "stage", "checkpoint", "respawn", "out", "win", "lose")),
          *(f"options.boss.text.{k}" for k in ("appear", "blocked", "down")), *(f"options.eud_speed.text.{k}" for k in ("faster", "slower"))}
COLORS = "\x02\x03\x04\x06\x07"
GOAL = {"\x03": "제목 노랑(0x03)", "\x07": "이기는 조건 초록(0x07)", "\x06": "지는 조건 빨강(0x06)"}


def plain(text: str) -> str:
    """색 코드를 뺀 글. 줄바꿈은 남긴다."""
    return re.sub(r"[\x00-\x09\x0b-\x1f]", "", text)


# 최소 품질. 근거는 NOTES.md "기준값" 절에 있다.
LIMITS = {
    "stages": (15, 20), "wait": (30, 1500), "period": 4500, "gap": 4, "slack": 1, "dash_early": .5, "dash": .45,
    "tight": (.25, 1 / 3), "blind": .01, "solo_100": .8, "low": (.25, .2, .2, .2, .2, .2),
    "high": (.9, .9, .9, .7, .85, .93), "cross_ms": 8000, "spread": .4, "void": .75, "color": 8,
    "cells": (4, 12), "rest": 1, "same": 1 / 4,
}
# 폭탄 길이 못 가는 곳에 묻히지 않을 색 차이. 무늬가 센 void 는 길이 무늬를 끊어 더 잘 보인다.
SINK = dict.fromkeys(TILESETS, 15) | {"installation": 9.5, "ashworld": 9.5}
# 원본의 핵심이라 사용자가 바꿔 달라고 할 때만 푸는 기준. 설계의 asked 에 이름을 적는다.
CORE = ("stages", "lane", "cells", "beacons")
ASKED = CORE + ("easy", "hard")         # easy 는 너무 쉽다는 기준을, hard 는 너무 어렵다는 기준을 푼다
MISSES = (100, 200, 300)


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
  2. tileset, void       타일셋과, 길이 아닌 곳을 덮을 못 걷는 지형
  3. map                 맵 그림. 대문자 = 안전지대(A 출발, 마지막 글자 = 도착), 숫자 = 함께 터지는 칸 무리,
                         . = 폭탄 길 위의 쉼터, 소문자 = 장식 지형, 빈칸 = 못 가는 곳
  4. floor, scenery      안전지대(pad)와 폭탄 길(bomb)의 바닥, 장식 지형
  5. units               조종 유닛과 폭탄 역할
  6. stages              스테이지마다 이름과 걸음 ("역할 무리들 기다리는ms")
  7. beacons             모두 되살아나는 안전지대와 한 사람이 받는 마리 수. lives 는 사람 수마다 여분 목숨, players 는 최대 사람 수
  8. text                화면에 나오는 모든 글
examples/ 의 설계는 보고 배우는 것입니다. 베껴서 조금 고친 설계는 받지 않습니다."""


def lab(rgb) -> tuple[float, float, float]:
    """사람 눈에 보이는 차이로 잴 수 있는 색(CIELAB). 어두운 색끼리는 RGB 거리가 실제보다 작게 나온다."""
    r, g, b = (((v / 255 + .055) / 1.055) ** 2.4 if v > 10 else v / 255 / 12.92 for v in rgb)
    x, y, z = ((.4124 * r + .3576 * g + .1805 * b) / .9505, .2126 * r + .7152 * g + .0722 * b,
               (.0193 * r + .1192 * g + .9505 * b) / 1.089)
    x, y, z = (v ** (1 / 3) if v > .008856 else 7.787 * v + 16 / 116 for v in (x, y, z))
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def lane_faults(cells: set, bombs: int) -> list[tuple[str, str]]:
    """폭탄 길 하나가 원본의 핵심(한 칸 너비, 칸 수)을 벗어난 곳. (asked 이름, 까닭)"""
    out, (low, high), rest = [], LIMITS["cells"], len(cells) - bombs
    wide = [p for p in sorted(cells) if {(p[0] + 1, p[1]), (p[0], p[1] + 1), (p[0] + 1, p[1] + 1)} <= cells]
    if wide:
        out.append(("lane", f"폭탄 길이 {wide[0]} 에서 두 칸 너비입니다. 한 칸 너비로 꺾거나 주머니를 내세요."))
    if not low <= bombs <= high or rest > LIMITS["rest"]:
        out.append(("cells", f"폭탄 칸 {bombs}개, 쉼터 {rest}개입니다. 폭탄 칸 {low}~{high}개, 쉼터 {LIMITS['rest']}개까지로 하세요."))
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
        faults += [f"'{k}' 는 모르는 항목입니다" for k in sorted(set(raw) - need - {"asked", "options"})]
        if faults:
            raise Refused(faults)
        self.rows = raw["map"]
        self.height, self.width = len(self.rows), max(map(len, self.rows), default=0)
        self.units, self.text, self.players = dict(raw["units"]), raw["text"], raw["players"]
        self.lives = raw["lives"]
        self.asked = set(raw.get("asked", []))
        if wrong := self.asked - set(ASKED):
            raise Refused([f"asked 에 적을 수 있는 것은 {', '.join(ASKED)} 입니다: {', '.join(sorted(wrong))}"])
        self.boss = self.fight = None           # 선택 항목 boss. 적었을 때만 채워진다
        self.eud_speed = None                   # 선택 항목 eud_speed. 적었을 때만 채워진다
        self.habits: dict[int, float] = {}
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
            self.steps[n] = []
            for line in row.get("steps", []):
                m = re.fullmatch(r"(\w+) ([1-9]+) (\d+)", line)
                if not m or m[1] not in self.units or m[1] in ("runner", "beacon", "goal"):
                    bad(f"스테이지 {n} 의 걸음 '{line}' 을 읽지 못했습니다. '폭탄역할 무리들 ms' 꼴로 적고, 역할은 units 에 있어야 합니다")
                else:
                    self.steps[n].append((m[1], "".join(sorted(set(m[2]))), int(m[3])))
        if self.faults or torn:
            return
        for n in self.steps:
            drawn = {c for p, c in self.cells(n)}
            used = {c for _, groups, _ in self.steps[n] for c in groups}
            if drawn != used or not used:
                bad(f"스테이지 {n}: 그림의 무리는 {''.join(sorted(drawn)) or '없음'}, 걸음의 무리는 {''.join(sorted(used)) or '없음'} 입니다. 같아야 합니다")
        if extra := set(self.raw["beacons"]) - set(self.letters[1:-1]):
            bad(f"비콘은 출발과 도착이 아닌 안전지대에만 둡니다: {''.join(sorted(extra))}")

    def read_options(self, torn: bool) -> None:
        """선택 항목. 적지 않으면 아무것도 하지 않는다. torn 이면 스테이지와 맞대는 것은 건너뛴다."""
        given, known = self.raw.get("options", {}), {"boss", "eud_speed"}
        if not isinstance(given, dict) or set(given) - known:
            self.faults.append("options 에 적을 수 있는 것은 boss, eud_speed 입니다"
                               + (f": {', '.join(sorted(set(given) - known))}" if isinstance(given, dict) else ""))
            return
        if "boss" in given:
            self.read_boss(given["boss"], torn)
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
        if self.boss and self.boss["unit"] in pace.WALK.get(self.units.get("runner"), (0, 0, ()))[2]:
            bad(f"보스 {self.boss['unit']} 는 조종 유닛 {self.units['runner']} 와 빠르기를 적는 자리(flingy)가 같아 함께 바뀝니다. 한쪽을 다른 유닛으로 바꾸세요")
        if len(self.faults) == before and not torn:
            self.eud_speed = spec

    def read_boss(self, spec, torn: bool) -> None:
        bad, need = self.faults.append, {"stage", "at", "unit", "hp", "text"}
        if not isinstance(spec, dict) or not need <= set(spec) <= need | {"steps"}:
            bad(f"options.boss 에는 {', '.join(sorted(need))} 를 모두 적고 steps 를 더 적을 수 있습니다. 지금은 {', '.join(sorted(spec)) if isinstance(spec, dict) else spec}")
            return
        whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
        n, at, hp, (low, high) = spec["stage"], spec["at"], spec["hp"], boss.LIMITS["hp"]
        if spec["unit"] not in boss.BODIES:
            bad(f"options.boss.unit '{spec['unit']}' 는 쓸 수 없습니다. 고를 수 있는 것: {', '.join(boss.BODIES)}")
        elif spec["unit"] in self.units.values():
            bad(f"options.boss.unit 이 units 에도 있는 {spec['unit']} 입니다. 이름과 체력은 유닛 종류마다 하나라 폭탄이나 조종 유닛까지 바뀝니다")
        if self.units.get("runner") not in boss.ARMS:
            bad(f"조종 유닛 '{self.units.get('runner')}' 로는 보스를 때릴 수 없거나 셈할 수 없습니다. 고를 수 있는 것: {', '.join(boss.ARMS)}")
        if not isinstance(hp, list) or len(hp) != self.players or not all(whole(v) and low <= v <= high for v in hp):
            bad(f"options.boss.hp 는 1명일 때부터 {self.players}명일 때까지의 체력({low}~{high})을 차례로 적은 목록입니다")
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
            found = [re.fullmatch(r"(\w+) ([1-9]+) (\d+)", s) if isinstance(s, str) else None for s in spec["steps"]] if isinstance(spec["steps"], list) else [None]
            if not found or not all(m and m[1] in self.units and m[1] not in ("runner", "beacon", "goal") for m in found) or {c for m in found if m for c in m[2]} != groups:
                bad(f"options.boss.steps 는 stages 의 걸음과 같은 꼴이고, 스테이지 {n} 의 무리 {', '.join(sorted(groups))} 를 모두 써야 합니다")
            else:
                self.steps = {**self.steps, n: [(m[1], "".join(sorted(set(m[2]))), int(m[3])) for m in found]}
        if not self.faults:
            self.boss = {**spec, "at": spot}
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
        return self.raw["beacons"].get(self.letters[n - 1], 0)

    def pace(self, n: int) -> float:
        """n 스테이지에서 조종 유닛이 원래의 몇 배로 걷나. eud_speed 를 안 켜면 언제나 1."""
        return self.eud_speed["speeds"][n - 1] / 100 if self.eud_speed else 1.0

    def shifted(self, n: int) -> int:
        """n 스테이지에 들어설 때 빠르기가 얼마나 바뀌나(%). 안 바뀌면 0."""
        return self.eud_speed["speeds"][n - 1] - self.eud_speed["speeds"][n - 2] if self.eud_speed and n > 1 else 0

    def waves(self, n: int) -> list[tuple[list, int]]:
        cells = self.cells(n)
        return [([p for p, c in cells if c in groups], wait) for _, groups, wait in self.steps[n]]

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
        room = LOCATIONS - len(self.letters) - spare - bool(self.boss)
        while (used := sum(len(made[n][level[n]]) for n in made)) > room:
            gain = {n: len(made[n][level[n]]) - len(made[n][level[n] + 1]) for n in made if level[n] + 1 < len(ways)}
            if not gain or not max(gain.values()):
                raise Refused([f"로케이션이 {used - room}개 모자랍니다. 폭탄 칸을 줄이거나 같은 무리끼리 붙이세요"])
            level[max(gain, key=gain.get)] += 1
        return {n: made[n][level[n]] for n in made}

    # --- 최소 품질 ---

    def check(self) -> dict:
        """기준에 못 미치면 까닭을 모두 모아 Refused 를 낸다. 통과하면 잰 숫자를 준다."""
        kinds, found = {}, {}
        for kind, step in (("고른 것: tileset, void, floor, scenery, units, players, lives, concept, dilemmas", self.check_plain),
                           ("글: text, stages 의 name", self.check_text),
                           ("예시와 겹침: map, stages 의 steps, text", self.check_copy),
                           ("원본의 핵심: map, stages, beacons", self.check_core),
                           ("모양과 박자: map, stages 의 steps, scenery", self.check_shape),
                           ("선택 항목: options.boss", self.check_boss),
                           ("선택 항목: options.eud_speed", self.check_speed),
                           ("난이도: stages 의 steps, lives, beacons", self.check_play)):
            if step in (self.check_shape, self.check_boss, self.check_speed, self.check_play) and any(k.startswith("고른 것") for k in kinds):
                continue        # 유닛이나 지형을 모르면 잴 수 없다
            self.faults = []
            found = step() or found
            if self.faults:
                kinds[kind] = self.faults
        if kinds:
            raise Refused(kinds, found)
        return found

    def check_plain(self) -> None:
        bad = self.faults.append
        if not str(self.raw["concept"]).strip() or not 2 <= len(self.raw["dilemmas"]) <= 4:
            bad("concept 한 문장과 dilemmas 두세 가지를 먼저 적으세요. 고민할 것이 없으면 재미없는 맵입니다")
        if self.raw["tileset"] not in TILESETS:
            bad(f"tileset 은 {', '.join(TILESETS)} 가운데 하나입니다")
        if any(v not in (1, 2, 3) for v in self.raw["beacons"].values()):
            bad("beacons 의 값은 한 사람이 받는 마리 수(1~3)입니다")
        if self.players not in range(1, 7):
            bad("players 는 1~6 입니다")
        elif len(self.lives) != self.players or any(v not in range(31) for v in self.lives):
            bad(f"lives 는 1명일 때부터 {self.players}명일 때까지 여분 목숨(0~30)을 차례로 적은 목록입니다")
        elif any(a < b for a, b in zip(self.lives, self.lives[1:])):
            bad("사람이 늘었는데 여분 목숨이 더 많습니다. 여분 목숨은 사람이 적을 때를 위한 것입니다")
        runner = self.units.get("runner")
        if runner not in course.RUNNERS:
            bad(f"조종 유닛 '{runner}' 는 쓸 수 없습니다. 고를 수 있는 것: {', '.join(course.RUNNERS)}")
        for role, unit in self.units.items():
            if role in ("beacon", "goal"):
                if unit not in ("Terran Beacon", "Zerg Beacon", "Protoss Beacon"):
                    bad(f"{role} 은 Terran/Zerg/Protoss Beacon 가운데 하나입니다")
            elif role != "runner" and unit not in BOMBS:
                bad(f"폭탄 '{role}={unit}' 는 쓸 수 없습니다. 고를 수 있는 것: {', '.join(BOMBS)}")
            elif role != "runner" and unit == runner:
                bad(f"폭탄 '{role}' 이 조종 유닛과 같은 {unit} 입니다. 화면에서 가려낼 수 없습니다")
        if not {"beacon", "goal"} <= set(self.units):
            bad("units 에 beacon 과 goal 도 적으세요")
        drawn = set(self.at.values())
        for key, chars in (("floor", {"pad", "bomb"}),
                           ("scenery", {c for c in drawn if c.islower()})):
            if set(self.raw[key]) != chars:
                bad(f"{key} 에 적을 것은 {', '.join(sorted(chars)) or '없음'} 인데 {', '.join(sorted(self.raw[key])) or '없음'} 이 있습니다")
        self.check_floor()

    def check_floor(self) -> None:
        bad, name = self.faults.append, self.raw["tileset"]
        if name not in TILESETS:
            return
        grounds = scmap.terrain_types_table(TILESETS.index(name))
        if self.raw["void"] not in VOIDS[name]:
            bad(f"void '{self.raw['void']}' 는 걸을 수 있거나 없는 지형입니다. {name} 에서는 {', '.join(VOIDS[name])} 를 쓰세요")
        for key in ("floor", "scenery"):
            usable = [g for g in grounds if g not in VOIDS[name] and not (key == "floor" and g == "High Water")]
            for c, ground in self.raw[key].items():
                if ground not in usable:
                    bad(f"{key}.{c} 의 '{ground}' 는 쓸 수 없습니다. {name} 에서 쓸 수 있는 것: {', '.join(usable)}")
        if self.faults:
            return
        color = scmap._tile_colors(TILESETS.index(name))
        names = self.raw["floor"]["pad"], self.raw["floor"]["bomb"], self.raw["void"]
        pad, bomb, void = (lab(color[int(grounds[g]["groups"][0])]) for g in names)
        if (far := math.dist(pad, bomb)) < LIMITS["color"]:
            bad(f"floor: 안전지대({names[0]})와 폭탄 길({names[1]})의 바닥 색이 비슷합니다 "
                f"(차이 {far:.0f}, {LIMITS['color']} 이상). 어디까지 안전한지 안 보이니 다른 지형을 고르세요")
        if (far := math.dist(bomb, void)) < SINK[name]:
            bad(f"floor.bomb: 폭탄 길({names[1]})이 못 가는 곳({names[2]})에 묻힙니다 (색 차이 {far:.0f}, {SINK[name]} 이상). "
                "길이 어디로 이어지는지 안 보이니 NOTES.md 4단계의 색 표에서 다른 지형을 고르세요")

    def check_core(self) -> None:
        """원본의 핵심에서 벗어난 설계를 막는다. 근거는 NOTES.md "원본의 핵심" 표에 있다."""
        def bad(name, text):
            if name not in self.asked:
                self.faults.append(text + f" 원본의 핵심이라 막습니다. 사용자가 바꿔 달라고 한 것이면 설계에 \"asked\": [\"{name}\"] 를 적으세요")

        low, high = LIMITS["stages"]
        if not low <= len(self.steps) <= high:
            bad("stages", f"스테이지가 {len(self.steps)}개입니다. {low}~{high}개로 하세요.")
        for n in self.steps:
            for name, text in lane_faults(self.shape(n), len(self.cells(n))):
                bad(name, f"스테이지 {n}: {text}")
        ends = [1, *(n for n in self.steps if self.beacon(n)), len(self.steps) + 1]
        for a, b in zip(ends, ends[1:]):
            if b - a > LIMITS["gap"]:
                bad("beacons", f"스테이지 {a}~{b - 1} 사이에 비콘이 없습니다. 죽은 사람이 {b - a}스테이지를 구경만 합니다. "
                               f"{LIMITS['gap']}스테이지마다 하나는 두세요.")
        given = [self.beacon(n) for n in self.steps if self.beacon(n)]
        if given != sorted(given) or max(given, default=0) < 2:
            bad("beacons", f"비콘이 주는 마리 수가 {given} 입니다. 뒤로 갈수록 늘고, 마지막 쪽은 두 마리 이상이어야 합니다.")

    def check_text(self) -> None:
        bad = self.faults.append
        for key in sorted(set(self.text) - set(TEXT) - {"briefing"}):
            bad(f"text.{key} 는 모르는 칸입니다")
        lines = [(f"text.{k}", self.text.get(k), *TEXT[k]) for k in TEXT]
        briefing = self.text.get("briefing") or []
        if not 3 <= len(briefing) <= 8:
            bad("text.briefing 은 3~8줄로 적으세요")
        lines += [(f"text.briefing {i}번째 줄", v, 60, "", "") for i, v in enumerate(briefing, 1)]
        lines += [(f"스테이지 {n} 의 name", v, 16, "", "") for n, v in self.names.items()]
        if self.boss:
            lines += [(f"options.boss.text.{k}", self.boss["text"][k], *v) for k, v in boss.TEXT.items()]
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
        """예시를 베껴 조금 고친 설계를 막는다. 예시 파일 자체는 그대로 만들 수 있다."""
        def said(raw):
            values = [*raw["text"].values(), *(s.get("name", "") for s in raw["stages"])]
            return {plain(v) for value in values for v in (value if isinstance(value, list) else [value]) if len(plain(v)) > 5}

        def lanes(raw):
            d = Design(raw, loose=True)
            return {n: d.shape(n) for n in d.lanes}

        pool = {f"흔한 모양 '{name}'": lane.drawn(rows) for name, rows in lane.COMMON.items()}
        for file in sorted((HERE / "examples").glob("*.json")):
            if self.path and Path(self.path).resolve() == file.resolve():
                continue
            other = json.loads(file.read_text(encoding="utf-8"))
            if "options" in other and not (self.path and Path(self.path).resolve().parent == file.resolve().parent):
                for name, mine in (("boss", self.boss), ("eud_speed", self.eud_speed)):
                    theirs = other["options"].get(name, {}).get("text", {}).values()
                    if mine and (shared := {plain(v) for v in theirs if len(plain(v)) > 5} & set(map(plain, mine["text"].values()))):
                        self.faults.append(f"예시 {file.stem} 의 글이 options 에 그대로 있습니다: {sorted(shared)[0]!r}. 새로 쓰세요")
            if "map" not in other:
                continue
            path = {(x, y) for y, row in enumerate(other["map"]) for x, c in enumerate(row) if c != " " and not c.islower()}
            share = len(path & self.path_tiles) / len(path | self.path_tiles)
            if share > .6:
                self.faults.append(f"길이 예시 {file.stem} 와 {share:.0%} 겹칩니다. 구도를 새로 그리세요")
            steps = [s["steps"] for s in other["stages"]]
            same = [n for n, row in enumerate(self.raw["stages"], 1) if row["steps"] in steps]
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
        return max(1, course.RUNNERS["Zerg Zergling"][0] / (course.RUNNERS[self.units["runner"]][0] * self.pace(n)))

    def check_shape(self) -> None:
        bad = self.faults.append
        seen = {}
        for n in self.steps:
            shortest, longest, period = LIMITS["wait"][0], round(LIMITS["wait"][1] * self.lag(n)), round(LIMITS["period"] * self.lag(n))
            for _, _, wait in self.steps[n]:
                if not shortest <= wait <= longest:
                    bad(f"스테이지 {n}: 기다리는 시간 {wait}ms 는 {shortest}~{longest}ms 를 벗어납니다")
            if sum(w for _, _, w in self.steps[n]) > period:
                bad(f"스테이지 {n}: 한 바퀴가 {period}ms 를 넘습니다. 보고 외우기에 너무 깁니다")
            when = {}
            for group in {c for _, c in self.cells(n)}:
                when.setdefault(tuple(group in g for _, g, _ in self.steps[n]), []).append(group)
            for groups in when.values():
                if len(groups) > 1:
                    bad(f"스테이지 {n}: 무리 {', '.join(sorted(groups))} 가 늘 함께 터집니다. 같은 숫자로 그리세요")
            x0, y0 = min(x for (x, _), _ in self.cells(n)), min(y for (_, y), _ in self.cells(n))
            looks = json.dumps([[[x - x0, y - y0, c] for (x, y), c in self.cells(n)], [s[1:] for s in self.steps[n]]])
            if looks in seen:
                bad(f"스테이지 {n} 이 스테이지 {seen[looks]} 와 똑같습니다")
            seen.setdefault(looks, n)
        xs, ys = [x for x, _ in self.path_tiles], [y for _, y in self.path_tiles]
        if min((max(xs) - min(xs)) / self.width, (max(ys) - min(ys)) / self.height) < LIMITS["spread"]:
            bad("길이 맵 한쪽에 몰렸습니다. 맵을 줄이거나 길을 가로세로로 더 펼치세요")
        void = 1 - len(self.at) / (self.width * self.height)
        if void > LIMITS["void"]:
            bad(f"맵의 {void:.0%} 가 빈 곳입니다. 맵을 줄이거나 장식 지형(소문자)을 그리세요")
        for c, ground in self.raw["scenery"].items():
            far_x, far_y = beach(self.raw["tileset"], ground)
            for x, y in (p for p, v in self.at.items() if v == c):
                if any((x + a, y + b) in self.path_tiles
                       for a in range(-far_x, far_x + 1) for b in range(-far_y, far_y + 1)):
                    bad(f"장식 지형 {c} ({ground}) 가 ({x}, {y}) 에서 길에 너무 가깝습니다. 가로 {far_x}칸, 세로 {far_y}칸 "
                        "넘게 띄우세요(sketch.py 의 land 는 알아서 띄웁니다). 기슭이 번져 길과 이어지면 옆으로 빠져나갑니다")
                    break
        if len(self.raw["scenery"]) < 2:
            bad("장식 지형이 두 종류는 있어야 합니다. 길 네모만 떠 있는 맵이 됩니다")

    def check_boss(self) -> None:
        """보스를 켰을 때만. 치고 빠져야 이기는지, 혼자서도 되는지 잰다."""
        if not self.boss:
            return
        runner, n, at, unit = self.units["runner"], self.boss["stage"], self.boss["at"], self.boss["unit"]
        reach = boss.ARMS[runner][3]
        for k in range(1, n + 1):
            if (far := boss.apart(self.pad(k), at, runner, unit)) <= reach:
                self.faults.append(f"안전지대 {self.letters[k - 1]} 에서 보스까지 {far:.1f}타일입니다. {runner} 는 {reach}타일 안의 적에게 저절로 달려들어 폭탄에 죽습니다. "
                                   "at 을 더 멀리 잡으세요")
        for k in range(1, n):       # 지나온 길은 폭탄이 꺼져 있어 거기서 때리면 피할 일이 없다
            if (far := min(boss.apart((*p, 1, 1), at, runner, unit) for p in self.shape(k))) <= reach:
                self.faults.append(f"폭탄이 꺼진 스테이지 {k} 의 길에서 보스까지 {far:.1f}타일입니다. {runner} 가 거기 서서 때릴 수 있습니다({reach}타일보다 멀어야 합니다). "
                                   "at 을 더 멀리 잡으세요")
        found = boss.measure(self.course(n), runner, at, unit, MISSES, self.pace(n))
        faults, rest = boss.judge(found, self.boss, self.lives, self.beacon(n), MISSES)
        self.faults += faults
        self.fight = {**found, **rest}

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
        bad, runner = self.faults.append, self.units["runner"]
        try:
            self.bombs()
        except Refused as e:
            self.faults += e.faults
        rows, lived = {}, {miss: [] for miss in MISSES}
        for n in self.steps:
            m = rows[n] = course.measure(*self.course(n), runner, self.pace(n))
            if len(self.lanes[n]) > 1:
                for part in self.lanes[n]:
                    if course.measure(*self.course(n, part), runner, self.pace(n))["slack"] < LIMITS["slack"]:
                        bad(f"스테이지 {n}: 갈림길 가운데 {min(part)} 에서 시작하는 쪽은 여유 있게 건널 수 없습니다. 고르면 손해만 보는 길입니다. 박자를 늦추거나 주머니를 내세요")
            if m["slack"] < LIMITS["slack"]:
                why = "건널 수 없습니다" if m["slack"] < 0 else "건널 수 있지만 한순간도 어긋나면 안 됩니다"
                bad(f"스테이지 {n}: {runner} 로는 {why}. 기다리는 시간을 늘리거나(--beat {n}=x1.3) 주머니, 쉼터(.)를 넣거나 더 빠른 유닛을 쓰세요")
                continue
            top = LIMITS["dash_early" if "easy" in self.asked or n <= max(2, len(self.steps) // 5) else "dash"]
            if m["dash"] > top:
                bad(f"스테이지 {n}: 박자를 안 보고 달려도 {m['dash']:.0%} 가 삽니다 ({top:.0%} 이하). "
                    "주머니나 꺾인 곳을 더하거나 기다리는 시간을 바꾸세요")
            if m["cross_ms"] > LIMITS["cross_ms"] * self.lag(n):
                bad(f"스테이지 {n}: 건너는 데 {m['cross_ms'] / 1000:.0f}초까지 걸립니다. 길을 줄이거나 박자를 당기세요")
            for miss, chance in course.survive(*self.course(n), runner, m["slack"], MISSES, self.pace(n)).items():
                lived[miss].append(chance)
        if len(lived[100]) < len(self.steps) or self.boss and not self.fight.get("people"):
            return {"stages": rows, "odds": {}, "boss": self.fight}
        limit, share = LIMITS["tight"]
        tight = sum(m["dash"] <= limit for m in rows.values())
        if tight < len(rows) * share:
            bad(f"달려서 넷에 셋은 죽는 스테이지가 {len(rows)}개 중 {tight}개뿐입니다. 셋 중 하나는 순서를 외워야 지나가게 하세요")
        beacons = [self.beacon(n) for n in self.steps]
        odds = {}
        for people in range(1, self.players + 1):
            def win(chances, together, miss=None):
                # 보스 스테이지는 건너는 확률 대신, 보스를 잡고 남은 몸의 수로 잇는다. 안 보고 달리기만 하면 보스를 못 잡는다
                after = self.fight and {self.boss["stage"]: self.fight["people"][people]["after"][miss] if miss else {}}
                return course.clear(chances, beacons, self.lives[people - 1], people, together, after)
            odds[people] = {"blind": win([m["dash"] for m in rows.values()], False),
                            "together": {miss: win(lived[miss], True, miss) for miss in MISSES},
                            "in_turn": {miss: win(lived[miss], False, miss) for miss in MISSES}}
            if odds[people]["blind"] > LIMITS["blind"]:
                bad(f"{people}명이 박자를 안 보고 달리기만 해도 {odds[people]['blind']:.0%} 가 깹니다")
            low, high = LIMITS["low"][people - 1], LIMITS["high"][people - 1]
            worst, best = odds[people]["together"][200], odds[people]["in_turn"][200]
            if worst < low and "hard" not in self.asked:
                bad(f"{people}명이 200ms 쯤 틀리며 한꺼번에 뛰어들면 깰 확률이 {worst:.0%} 라 너무 어렵습니다 ({low:.0%} 이상). "
                    "그 사람 수의 lives 나 비콘을 늘리거나, 여유가 84ms 인 스테이지의 박자를 늦추세요")
            if best > high and "easy" not in self.asked:
                bad(f"{people}명이 200ms 쯤 틀리며 한 명씩 나가면 깰 확률이 {best:.0%} 라 너무 쉽습니다 ({high:.0%} 이하). "
                    + ("그 사람 수의 lives 를 줄이거나, " if self.lives[people - 1] else "")
                    + "여유가 큰 스테이지의 박자를 84ms 씩 당기세요")
            if people == 1 and "hard" not in self.asked and odds[1]["together"][100] < LIMITS["solo_100"]:
                bad(f"혼자 100ms 쯤 틀릴 때 깰 확률이 {odds[1]['together'][100]:.0%} 입니다 ({LIMITS['solo_100']:.0%} 이상). "
                    "잘하는 사람은 혼자서도 깨야 하니 lives 의 첫 값을 늘리거나 박자를 늦추세요")
        third = max(1, len(rows) // 3)
        early, late = (sum(lived[200][s]) / third for s in (slice(third), slice(-third, None)))
        if late > early:
            bad("뒤쪽 스테이지가 앞쪽보다 쉽습니다. 순서를 바꾸거나 뒤쪽 박자를 당기세요")
        return {"stages": rows, "odds": odds, "boss": self.fight}
