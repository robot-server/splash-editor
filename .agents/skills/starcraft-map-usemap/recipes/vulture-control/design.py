"""설계 파일을 읽어 지형을 그리고, 셈하지 않고도 알 수 있는 잘못을 걸러 낸다.

설계의 꼴과 고를 수 있는 폭은 NOTES.md 에 있다. 여기에는 특정 맵의 좌표나 글을 두지 않는다.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import math
import os
import re
from collections import deque

import balance

SIZES = (64, 96, 128, 192, 256)
WALK = ("floor", "path", "pad", "rim")        # 걷는 바닥 네 가지. wall 만 못 걷는다
PLACES = ("start", "foe")                     # 사람이 서는 자리와 적이 나오는 자리. 모든 단계가 함께 쓴다
PRICE = 1                                     # 강화 한 번의 값. 셋 다 같고 올라가지 않는다
TEXTS = ("title", "description", "objectives", "intro", "cleared", "failed", "victory", "stage_line")
LENGTH = {"title": 30, "intro": 80, "cleared": 80, "failed": 80,
          "victory": 80, "description": 160, "objectives": 400}
COLORS = set("\x02\x03\x04\x06\x07\n")
HUES = {"\x03": "노랑(\\u0003)", "\x06": "빨강(\\u0006)", "\x07": "초록(\\u0007)"}
# 색만 봐도 갈려야 하는 글: 칸 -> (색, 그 색으로 띄울 것). 뜻은 ../README.md 의 색 표와 같다.
VIVID = {"objectives": (("\x03", "제목"), ("\x07", "이기는 조건"), ("\x06", "지는 조건")),
         "intro": (("\x03", "적이 오는 곳"),), "stage_line": (("\x03", "몇 단계인지 알리는 말"),), "cleared": (("\x07", "깼다는 말"),),
         "failed": (("\x06", "졌다는 말"),), "victory": (("\x07", "이겼다는 말"),)}
PLACEHOLDERS = {"stages", "players", "reward"}


class Rejected(ValueError):
    """품질 기준에 못 미치는 설계. {고칠 칸: 까닭들} 을 받아 칸별로 묶어 보여 준다."""

    def __init__(self, why: dict[str, list[str]]):
        super().__init__("이 설계로는 맵을 만들지 않습니다." + "".join(
            f"\n[{part}]" + "".join("\n- " + w for w in rows) for part, rows in why.items() if rows))
        self.why = why


# 설계에 적을 수 있는 칸. 모르는 칸을 말없이 버리면 적은 값이 맵에 들어간 줄 안다.
NEED = ("concept", "dilemmas", "size", "tileset", "players", "reward", "roles", "places", "shops",
        "terrain", "stages", "text")
MAY = ("skill", "rim")
LIMITS = {"hp": (1, 9999), "shields": (0, 9999), "armor": (0, 255)}     # 맵이 담을 수 있는 능력치
SHAPES = {"rect": ("box",), "oval": ("at", "size"), "poly": ("points",), "line": ("points", "width"),
          "checker": ("box", "cell")}


# --- 읽기 ---

def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        design = json.load(f)
    design["_path"] = os.path.realpath(path)
    return prepare(design)


def prepare(design: dict) -> dict:
    """빠진 칸과 원본의 핵심을 벗어난 칸을 알려 주고, 강화 끝을 살 수 있는 만큼으로 정한다."""
    d = copy.deepcopy(design)
    why = [f"설계에 {k} 칸이 없습니다. NOTES 의 '설계 파일 형식'을 보세요" for k in NEED if k not in d]
    why += check_shape(d) if not why else []
    why += check_core(d) if not why else []
    if why:
        raise Rejected({"설계 파일의 칸": why})
    # 마지막 단계 보상은 쓸 데가 없다. 살 수 있는 만큼이 곧 강화의 끝이다.
    top = d["reward"] * (len(d["stages"]) - 1) // PRICE
    d["shop"] = {"attack": top, "armor": top}
    if d["roles"].get("player", {}).get("unit") in balance.SPEED_UNITS:
        d["shop"]["speed"] = 1
    return d


def check_shape(d: dict) -> list[str]:
    """빠졌거나 모르는 칸. 단계와 경기장의 칸은 check_core 가 까닭과 함께 본다."""
    out = []

    def keys(where, row, need, may=()):
        for k in need:
            if k not in row:
                out.append(f"{where} 에 {k} 칸이 없습니다")
        for k in row:
            if k not in need and k not in may:
                out.append(f"{where} 의 {k} 는 모르는 칸입니다. 쓸 수 있는 칸: {', '.join((*need, *may))}")

    for role, spec in d["roles"].items():
        keys(f"roles.{role}", spec, ("unit",), ("stats",))
        keys(f"roles.{role}.stats", spec.get("stats", {}), (), tuple(LIMITS))
        for k, v in spec.get("stats", {}).items():
            low, high = LIMITS.get(k, (0, 0))
            if k in LIMITS and (type(v) is not int or not low <= v <= high):
                out.append(f"roles.{role}.stats.{k} 는 {low}~{high} 사이 정수입니다(지금 {v})")
    keys("shops", d["shops"], ("at", "size", "attack", "facility", "speed"))
    if isinstance(d["terrain"], list):
        for i, op in enumerate(d["terrain"], 1):
            if op.get("draw") not in SHAPES:
                out.append(f"terrain {i}번째: draw 는 {', '.join(SHAPES)} 가운데 하나입니다")
            else:
                keys(f"terrain {i}번째({op['draw']})", op, ("draw", *SHAPES[op["draw"]], "with"), ("mirror",))
    for n, stage in enumerate(d["stages"], 1):
        for foe in stage.get("foes") or [{}]:
            out += [f"{n}단계 foes 에 {k} 칸이 없습니다" for k in ("role", "count") if k not in foe]
    return out


def check_core(d: dict) -> list[str]:
    """배운 맵의 핵심을 벗어난 칸. 이 골격에는 그것을 돌리는 트리거가 없다."""
    gone = {"retries": "전멸하면 그 자리에서 집니다. 재도전은 없습니다",
            "prep_seconds": "깨면 바로 다음 적이 나옵니다. 강화는 적이 걸어오는 동안 합니다",
            "upgrades": "강화는 셋 다 미네랄 1이고 값이 오르지 않습니다. 보상(reward)만 정하세요"}
    out = [f"{k} 칸은 쓰지 않습니다. {why}" for k, why in gone.items() if k in d]
    out += [f"{k} 는 모르는 칸입니다. 쓸 수 있는 칸은 NOTES 의 '설계 파일 형식'에 있습니다"
            for k in d if k not in (*NEED, *MAY, *gone) and k not in ("shop", "lab") and k[0] != "_"]
    if set(d["places"]) != set(PLACES):
        out.append("places 는 start 와 foe 둘입니다. 경기장 하나의 양 끝에서 마주 보고 싸웁니다")
    for n, stage in enumerate(d["stages"], 1):
        extra = sorted((set(stage) - {"title", "tip", "foes"})
                       | {k for f in stage["foes"] for k in set(f) - {"role", "count"}})
        if extra:
            out.append(f"{n}단계: {', '.join(extra)} 칸은 쓰지 않습니다. 적은 단계마다 정한 수가 한 번에, 한곳에서 나옵니다")
    return out


# --- 지형 ---

def _inside(op: dict):
    """그림 한 줄을 (칸 가운데가 안에 드는가) 함수로 바꾼다."""
    kind = op["draw"]
    if kind == "rect":
        x, y, w, h = op["box"]
        return lambda px, py: x <= px < x + w and y <= py < y + h
    if kind == "oval":
        (cx, cy), (rx, ry) = op["at"], op["size"]
        return lambda px, py: ((px - cx) / rx) ** 2 + ((py - cy) / ry) ** 2 <= 1
    if kind == "poly":
        pts = op["points"]

        def poly(px, py):
            odd = False
            for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                if (ay > py) != (by > py) and px < (bx - ax) * (py - ay) / (by - ay) + ax:
                    odd = not odd
            return odd
        return poly
    if kind == "line":
        pts, half = op["points"], op["width"] / 2

        def line(px, py):
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                dx, dy = bx - ax, by - ay
                t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / ((dx * dx + dy * dy) or 1)))
                if math.hypot(px - ax - t * dx, py - ay - t * dy) <= half:
                    return True
            return False
        return line
    (x, y, w, h), n = op["box"], op["cell"]     # checker: 경기장 밖을 꾸미는 바둑판 무늬
    return lambda px, py: x <= px < x + w and y <= py < y + h and (px - x) // n % 2 == (py - y) // n % 2


def paint(d: dict) -> list[list[str]]:
    """칸마다 바닥 이름을 적은 격자. 처음은 모두 wall 이고 위에서부터 차례로 덮는다."""
    w, h = d["size"]
    grid = [["wall"] * w for _ in range(h)]
    ops = d["terrain"]
    if isinstance(ops, str):                    # 설계 옆의 짧은 파이썬 파일
        path = os.path.join(os.path.dirname(d.get("_path", "")), ops)
        spec = importlib.util.spec_from_file_location("terrain_" + str(abs(hash(path))), path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.draw(grid, d)
        ops = []
    for op in ops:
        if op["with"] not in WALK + ("wall",):
            raise Rejected({"terrain": [f"모르는 바닥입니다: {op['with']} (wall, {', '.join(WALK)})"]})
        test, flip = _inside(op), op.get("mirror", "")
        for y in range(h):
            for x in range(w):
                px, py = x + .5, y + .5
                spots = [(px, py)]
                if "x" in flip:
                    spots += [(w - a, b) for a, b in spots]
                if "y" in flip:
                    spots += [(a, h - b) for a, b in spots]
                if any(test(a, b) for a, b in spots):
                    grid[y][x] = op["with"]
    if d.get("rim", True):                      # 벽과 닿은 바닥을 테두리로 바꾼다
        edge = [(x, y) for y in range(h) for x in range(w) if grid[y][x] != "wall" and any(
            not (0 <= x + a < w and 0 <= y + b < h) or grid[y + b][x + a] == "wall"
            for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)))]
        for x, y in edge:
            grid[y][x] = "rim"
    return grid


def centre(box) -> tuple[float, float]:
    """칸 네모의 가운데(픽셀). Create Unit 은 로케이션 가운데에 만든다."""
    x, y, w, h = box
    return (x + w / 2) * 32, (y + h / 2) * 32


def wide(walk, n: int = 2) -> set:
    """n 칸 너비로 지나갈 수 있는 자리. (x, y) 는 n x n 의 왼쪽 위 칸이다."""
    h, w = len(walk), len(walk[0])
    run = [[0] * (w + 1) for _ in range(h + 1)]          # 그 칸을 왼쪽 위로 하는 가장 큰 정사각형
    for y in range(h - 1, -1, -1):
        for x in range(w - 1, -1, -1):
            if walk[y][x]:
                run[y][x] = 1 + min(run[y + 1][x], run[y][x + 1], run[y + 1][x + 1])
    return {(x, y) for y in range(h) for x in range(w) if run[y][x] >= n}


def flood(cells: set, start, corners: bool = False) -> dict:
    """start 에서 이어진 칸과 거리. corners 면 모서리로도 이어진 것으로 본다."""
    far, queue = {start: 0}, deque([start])
    steps = [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1) if (a or b) and (corners or not (a and b))]
    while queue:
        x, y = queue.popleft()
        for a, b in steps:
            c = (x + a, y + b)
            if c in cells and c not in far:
                far[c] = far[x, y] + 1
                queue.append(c)
    return far


def cell(box) -> tuple[int, int]:
    x, y = centre(box)
    return int(x // 32), int(y // 32)


def arena(d: dict, grid) -> set:
    """시작 자리에서 걸어갈 수 있는 칸 전부."""
    cells = {(x, y) for y, row in enumerate(grid) for x, r in enumerate(row) if r != "wall"}
    at = cell(d["places"]["start"])
    return set(flood(cells, at)) if at in cells else set()


def bounds(cells: set) -> tuple[int, int, int, int]:
    xs, ys = [c[0] for c in cells], [c[1] for c in cells]
    return min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


# --- 검사 ---

def check_rules(d: dict) -> list[str]:
    """숫자와 이름의 앞뒤가 맞는가."""
    out = []
    if not 1 <= d["players"] <= 6:
        out.append("players 는 1~6 입니다")
    if any(v not in SIZES for v in d["size"]):
        out.append(f"size 는 {SIZES} 가운데서 고릅니다")
    if not 0 <= d["tileset"] <= 7:
        out.append("tileset 은 0~7 입니다")
    if d["reward"] not in (1, 2):
        out.append("reward 는 1 이나 2 입니다. 깰 때마다 하나둘씩 고르는 것이 이 놀이의 재미입니다")
    if d.get("skill", "보통") not in balance.SKILLS:
        out.append(f"skill 은 {', '.join(balance.SKILLS)} 가운데 하나입니다")
    if not 7 <= len(d["stages"]) <= 12:
        out.append(f"단계는 7~12 개입니다(지금 {len(d['stages'])}). 적으면 강화를 고를 일이 없고, "
                   "많으면 처음부터 다시 할 때 너무 깁니다")
    if not str(d["concept"]).strip() or len(d["dilemmas"]) < 2:
        out.append("concept 한 문장과 dilemmas 두 가지 이상을 먼저 적으세요. 고민할 것이 없으면 재미가 없습니다")
    if "player" not in d["roles"]:
        out.append('roles 에 "player"(조종 유닛)가 없습니다')
    crowd = []
    for n, stage in enumerate(d["stages"], 1):
        crowd.append(sum(f["count"] for f in stage["foes"]))
        for foe in stage["foes"]:
            if foe["role"] not in d["roles"] or foe["role"] == "player":
                out.append(f"{n}단계: 모르는 적 역할입니다: {foe['role']}")
        if not 1 <= crowd[-1] <= 30 or any(f["count"] < 1 for f in stage["foes"]):
            out.append(f"{n}단계: 적은 모두 합쳐 1~30 마리입니다. 더 많으면 한곳에 다 나오지 못합니다")
    if crowd[-1:] != [1]:
        out.append("마지막 단계는 강한 적 하나와 1대1입니다. 적을 하나만 두세요")
    if max(crowd[:3], default=0) < 5:
        out.append("앞의 세 단계 가운데 적이 5마리 넘게 몰려오는 단계가 있어야 합니다. 떼를 피하며 쏘는 것부터 배웁니다")
    if len({json.dumps(s["foes"], sort_keys=True) for s in d["stages"]}) < len(d["stages"]) * .8:
        out.append("같은 적 구성이 되풀이됩니다. 단계마다 다르게 하세요")
    return out


def check_text(d: dict) -> list[str]:
    out, text = [], d["text"]
    rows = [(k, text.get(k, "")) for k in TEXTS]
    rows += [(f"forces.{k}", text.get("forces", {}).get(k, "")) for k in ("players", "foes")]
    rows += [(f"briefing[{i}]", v) for i, v in enumerate(text.get("briefing") or [""])]
    rows += [(f"unit_names.{k}", v) for k, v in text.get("unit_names", {}).items()]
    for i, s in enumerate(d["stages"], 1):
        rows += [(f"{i}단계 {k}", s.get(k, "")) for k in ("title", "tip")]
    may = {"stage_line": {"number", "title", "tip"}}
    for key, value in rows:
        plain = "".join(c for c in value if ord(c) >= 32).strip()
        if not plain:
            out.append(f"글: {key} 이 비었습니다")
        if re.search(r"[을를이가은는과와]\([을를이가은는과와]\)", value):
            out.append(f"글: {key} 에 조사를 둘 다 적었습니다. 받침에 맞게 하나만 쓰세요")
        if any(ord(c) < 32 and c not in COLORS for c in value):
            out.append(f"글: {key} 에 화면이 깨질 수 있는 조절 문자가 있습니다")
        left = set(re.findall(r"\{(\w*)\}", value)) - PLACEHOLDERS - may.get(key, set())
        if left:
            out.append(f"글: {key} 에 모르는 자리표가 있습니다: {', '.join(sorted(left))}")
        limit = LENGTH.get(key, 60 if key.endswith(("title", "tip")) else 160)
        if len(plain) > limit:
            out.append(f"글: {key} 이 {len(plain)}자로 깁니다({limit}자까지)")
    need = [(key, text.get(key, ""), *row) for key, rows_ in VIVID.items() for row in rows_]
    need += [(f"{len(d['stages'])}단계 title", d["stages"][-1].get("title", ""), "\x06", "마지막 적")] if d["stages"] else []
    out += [f"글: {key} 에 색이 모자랍니다. {what}을 {HUES[hue]}으로 띄우고 \\u0002 로 돌아오세요"
            for key, value, hue, what in need if hue not in value]
    if sum(any(h in s.get("tip", "") for h in HUES) for s in d["stages"]) * 2 < len(d["stages"]):
        out.append("글: 단계의 tip 이 절반 넘게 한 색입니다. 할 일이나 듣는 강화를 노랑(\\u0003), 조심할 것을 빨강(\\u0006)으로 띄우세요")
    for key in ("title", "tip"):
        if f"{{{key}}}" not in text.get("stage_line", ""):
            out.append(f"글: stage_line 에 {{{key}}} 가 없어 다음 단계에 무엇이 오는지 안 보입니다")
    every = " ".join(v for _, v in rows)
    guide = text.get("objectives", "") + " ".join(text.get("briefing", []))
    if "speed" in d["shop"] and "속업" not in guide:
        out.append("글: 속업을 어디서 하는지 objectives 나 briefing 에 적으세요")
    if "speed" not in d["shop"] and "속업" in every:
        out.append("글: 속업이 없는 맵인데 속업 이야기가 있습니다")
    if not any(w in guide for w in ("강화", "업그레이드", "공업")):
        out.append("글: 미네랄로 무엇을 하는지 objectives 나 briefing 에 적으세요")
    return out


FAR = 28          # 두 자리 사이 칸 수. 벌처가 자리를 잡고, 걸어오는 동안 강화를 고를 틈이다
ROOMY = 12        # 어디나 이만큼은 넓어야 떼를 돌아 피한다


def check_terrain(d: dict, grid, footprint) -> list[str]:
    """footprint(칸 x, 칸 y, 건물 이름) 은 건물이 덮는 칸을 돌려준다."""
    out, (w, h) = [], d["size"]
    walk = [[r != "wall" for r in row] for row in grid]
    for name, (x, y, bw, bh) in d["places"].items():
        if x < 0 or y < 0 or x + bw > w or y + bh > h:
            return [f"자리 {name} 가 맵 밖입니다"]
        if bw < 4 or bh < 4 or not all(walk[b][a] for a in range(x, x + bw) for b in range(y, y + bh)):
            out.append(f"자리 {name} 는 4x4 칸 넘게, 벽이 없는 바닥이어야 합니다. 유닛이 한꺼번에 나옵니다")
    if out:
        return out
    region, a, b = arena(d, grid), cell(d["places"]["start"]), cell(d["places"]["foe"])
    if b not in region:
        out.append("start 와 foe 사이에 길이 없습니다. 적이 못 오면 단계가 안 끝납니다. 경기장을 이으세요")
        return out + _check_shops(d, walk, region, footprint)
    if math.dist(a, b) < FAR:
        out.append(f"start 와 foe 가 {math.dist(a, b):.0f}칸 떨어져 있습니다. {FAR}칸 넘게 띄우세요. "
                   "적이 걸어오는 동안 강화를 고르고 자리를 잡습니다")
    # 배운 맵의 경기장에는 숨을 곳이 없다. 벽에 기대면 쏘고 빠지는 놀이가 아니라 돌기 놀이가 된다.
    solid = {(x, y) for y in range(-1, h + 1) for x in range(-1, w + 1)} - region
    holes = solid - set(flood(solid, (-1, -1), corners=True))
    if holes:
        out.append(f"경기장 안에 벽이 있습니다({min(holes)} 근처). 벽을 끼고 돌면 거리 조절이 필요 없어지니 치우세요")
    blocks = wide(walk, ROOMY)
    side = lambda c: next(((x, y) for x in range(c[0] - ROOMY + 1, c[0] + 1)
                           for y in range(c[1] - ROOMY + 1, c[1] + 1) if (x, y) in blocks), None)
    if not side(a) or not side(b) or side(b) not in flood(blocks, side(a)):
        out.append(f"경기장에 {ROOMY}칸보다 좁은 목이 있어 떼를 돌아 피할 수 없습니다. 넓히세요")
    big = wide(walk)
    loose = region - {(x + i, y + j) for x, y in big for i in (0, 1) for j in (0, 1)}
    while loose:                                # 비스듬한 벽 끝에 한두 칸 남는 것은 괜찮다
        gap = set(flood(loose, next(iter(loose))))
        loose -= gap
        if len(gap) >= 3:
            out.append(f"{min(gap)} 근처에 한 칸짜리 틈이 {len(gap)}칸 이어져 유닛이 낍니다. "
                       "틈을 메우거나 두 칸 넘게 넓히세요")
            break
    if len(region) < 900:
        out.append(f"경기장이 {len(region)}칸으로 좁아 빠질 곳이 없습니다. 900칸 넘게 하세요")
    shut = 1 - sum(map(sum, walk)) / (w * h)
    if shut > .66:
        out.append(f"못 걷는 칸이 {shut:.0%} 입니다. 66% 를 넘으면 게임이 튕길 수 있으니 줄이세요. "
                   "경기장 밖에도 바닥 무늬를 그리면 보기에도 좋습니다")
    out += _check_shops(d, walk, region, footprint)
    # 빈 벌판과 네모 칸만 있는 지형을 거른다
    corners = sum(sum((x + i, y + j) in region for i in (0, 1) for j in (0, 1)) in (1, 3)
                  for x in range(-1, w) for y in range(-1, h))
    if corners < 24:
        out.append(f"경기장 윤곽이 너무 밋밋합니다(꺾인 곳 {corners}, 24 이상). 네모만 쓰지 말고 oval, poly, "
                   "비스듬한 line 으로 모양을 내세요")
    kinds = {r: sum(grid[y][x] == r for x, y in region) / max(1, len(region)) for r in WALK}
    if sum(v >= .03 for v in kinds.values()) < 3 or max(kinds.values()) > .8:
        out.append("바닥이 거의 한 가지라 빈 벌판처럼 보입니다. 길과 발판을 다른 바닥으로 칠하세요 "
                   f"(세 가지가 3% 이상, 한 가지가 80% 이하. 지금 "
                   + ", ".join(f"{k} {v:.0%}" for k, v in kinds.items()) + ")")
    return out


def _check_shops(d: dict, walk, region: set, footprint) -> list[str]:
    out, (w, h), (sw, sh) = [], d["size"], d["shops"]["size"]
    if len(d["shops"]["at"]) < d["players"]:
        return [f"강화 건물 자리가 {len(d['shops']['at'])}개로 사람 수보다 적습니다"]
    used: set = set()
    for i, (x, y) in enumerate(d["shops"]["at"][:d["players"]], 1):
        box = {(a, b) for a in range(x, x + sw) for b in range(y, y + sh)}
        if any(not (0 <= a < w and 0 <= b < h) for a, b in box):
            out.append(f"{i}번 강화 건물 자리가 맵 밖입니다")
            continue
        if box & region:
            out.append(f"{i}번 강화 건물 자리가 경기장과 이어집니다. 벽으로 막으세요")
        if not any(walk[b][a] for a, b in box):
            out.append(f"{i}번 강화 건물 자리가 벽뿐입니다. terrain 에 바닥을 그리세요")
        if box & used:
            out.append(f"{i}번 강화 건물 자리가 다른 사람 자리와 겹칩니다")
        used |= box
        feet: set = set()
        for name, bx, by in buildings(d, i - 1):
            foot = set(footprint(bx, by, name))
            if foot & feet or not foot <= box:
                out.append(f"{i}번 {name} 가 다른 건물과 겹치거나 자리 밖으로 나갑니다")
            feet |= foot
    return out


LABS = {8: "Terran Armory", 7: "Terran Engineering Bay"}     # 공업 번호 -> 연구하는 건물
FACILITY = "Terran Science Facility"      # 공업·방업 둘째 단계부터 필요하다
SHOP = "Terran Machine Shop"              # 속업. 공장 없이 혼자 놓아도 연구한다


def buildings(d: dict, i: int) -> list[tuple[str, int, int]]:
    """i 번째 사람에게 놓을 강화 건물과 자리. 쓰는 강화에 필요한 것만 놓는다."""
    (x, y), s = d["shops"]["at"][i], d["shops"]
    out = [(d.get("lab", LABS[8]), x + s["attack"][0], y + s["attack"][1])]
    out.append((FACILITY, x + s["facility"][0], y + s["facility"][1]))
    if "speed" in d["shop"]:
        out.append((SHOP, x + s["speed"][0], y + s["speed"][1]))
    return out


def check_fresh(d: dict, folder: str) -> list[str]:
    """예시를 베껴 조금 고친 설계를 막는다. 예시 파일 자체는 괜찮다."""
    out, mine = [], d.get("_path", "")
    if os.path.dirname(mine) == os.path.realpath(folder):
        return out
    lines = lambda v: {re.sub(r"\W", "", x) for x in _strings(v) if len(re.sub(r"\W", "", x)) > 5}
    boxes = lambda v: {tuple(b) for b in v["places"].values()} | {tuple(a) for a in v["shops"]["at"]}
    foes = lambda v: {str(sorted((v["roles"][f["role"]]["unit"], f["count"]) for f in s["foes"]
                                 if f["role"] in v["roles"])) for s in v["stages"]}
    ops = lambda v: {json.dumps(o, sort_keys=True) for o in v["terrain"] if isinstance(o, dict)}   # 파이썬 지형은 견주지 않는다
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            other = json.load(f)
        same = [label for label, take in (
            ("글", lambda v: lines([v["text"], [[s["title"], s["tip"]] for s in v["stages"]]])),
            ("자리", boxes), ("단계의 적 구성", foes), ("지형", ops))
            if len(take(d) & take(other)) > .4 * min(len(take(d)), len(take(other)))]
        if same:
            out.append(f"예시 {name} 와 {', '.join(same)}이 40% 넘게 같습니다. 예시는 보고 배우는 것이니 새로 설계하세요")
    return out


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)
