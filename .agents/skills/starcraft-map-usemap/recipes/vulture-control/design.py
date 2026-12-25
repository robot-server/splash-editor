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
CYCLE_SECONDS = balance.CYCLE / balance.FPS
RESEARCH_SECONDS = 4
TEXTS = ("title", "description", "objectives", "intro", "cleared", "retry", "failed",
         "victory", "stage_line")
LENGTH = {"title": 30, "intro": 80, "cleared": 80, "late": 80, "retry": 80, "failed": 80,
          "victory": 80, "description": 160, "objectives": 400}
COLORS = set("\x02\x03\x04\x05\x06\x07\x0e\x11\n")
PLACEHOLDERS = {"stages", "players", "retries", "reward"}


class Rejected(ValueError):
    """품질 기준에 못 미치는 설계. 까닭을 한 줄에 하나씩 담는다."""

    def __init__(self, why: list[str]):
        super().__init__("이 설계로는 맵을 만들지 않습니다.\n" + "\n".join("- " + w for w in why))
        self.why = why


# --- 읽기 ---

def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        design = json.load(f)
    design["_path"] = os.path.realpath(path)
    return prepare(design)


def prepare(design: dict) -> dict:
    """빠진 칸을 알려 주고, 초를 트리거 바퀴로, 강화 끝을 살 수 있는 만큼으로 바꾼다."""
    d = copy.deepcopy(design)
    need = ["concept", "dilemmas", "size", "tileset", "players", "retries", "prep_seconds",
            "reward", "upgrades", "roles", "places", "shops", "terrain", "stages", "text"]
    missing = [k for k in need if k not in d]
    if missing:
        raise Rejected([f"설계에 {', '.join(missing)} 칸이 없습니다. NOTES 의 '새 맵을 설계하는 순서'를 보세요"])
    d["prep_cycles"] = round(d["prep_seconds"] / CYCLE_SECONDS)
    for stage in d["stages"]:
        stage.setdefault("start", "start")
        stage.setdefault("reward", d["reward"])
        if stage.get("late"):
            stage["late"]["every"] = max(1, round(stage["late"]["every_seconds"] / CYCLE_SECONDS))
    purse = sum(s["reward"] for s in d["stages"][:-1])      # 마지막 단계 보상은 쓸 데가 없다
    d["shop"] = {}
    for kind, row in d["upgrades"].items():
        price, step, top, spent = row["price"], row.get("step", 0), 0, 0
        limit = 1 if kind == "speed" else row["max"]
        while top < limit and spent + price + step * top <= purse:
            spent += price + step * top
            top += 1
        d["shop"][kind] = {"price": price, "step": step, "max": top}
    return d


def rewards(d: dict) -> list[int]:
    return [s["reward"] for s in d["stages"]]


def foes_of(stage: dict) -> list[dict]:
    return stage["foes"] + (stage["late"]["foes"] if stage.get("late") else [])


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
    raise Rejected([f"terrain: 모르는 그림입니다: {kind} (rect, oval, poly, line)"])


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
            raise Rejected([f"terrain: 모르는 바닥입니다: {op['with']} (wall, {', '.join(WALK)})"])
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


def wide(walk) -> set:
    """두 칸 너비로 지나갈 수 있는 자리. (x, y) 는 2x2 의 왼쪽 위 칸이다."""
    return {(x, y) for y in range(len(walk) - 1) for x in range(len(walk[0]) - 1)
            if walk[y][x] and walk[y][x + 1] and walk[y + 1][x] and walk[y + 1][x + 1]}


def flood(cells: set, start) -> dict:
    far, queue = {start: 0}, deque([start])
    while queue:
        x, y = queue.popleft()
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if c in cells and c not in far:
                far[c] = far[x, y] + 1
                queue.append(c)
    return far


def arena(d: dict, grid) -> set:
    """시작 자리에서 걸어갈 수 있는 칸 전부."""
    cells = {(x, y) for y, row in enumerate(grid) for x, r in enumerate(row) if r != "wall"}
    out: set = set()
    for name in {s["start"] for s in d["stages"]}:
        cx, cy = centre(d["places"][name])
        if (int(cx // 32), int(cy // 32)) in cells:
            out |= set(flood(cells, (int(cx // 32), int(cy // 32))))
    return out


def bounds(cells: set) -> tuple[int, int, int, int]:
    xs, ys = [c[0] for c in cells], [c[1] for c in cells]
    return min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


# --- 검사 ---

def check_rules(d: dict) -> list[str]:
    """숫자와 이름의 앞뒤가 맞는가."""
    out = []
    if not 1 <= d["players"] <= 4:
        out.append("players 는 1~4 입니다. 표적을 나누는 트리거가 네 명까지입니다")
    if any(v not in SIZES for v in d["size"]):
        out.append(f"size 는 {SIZES} 가운데서 고릅니다")
    if not 0 <= d["tileset"] <= 7:
        out.append("tileset 은 0~7 입니다")
    if not 0 <= d["retries"] <= 9:
        out.append("retries 는 0~9 입니다")
    if not 8 <= d["prep_seconds"] <= 30:
        out.append("prep_seconds 는 8~30 입니다. 짧으면 강화를 못 하고 길면 지루합니다")
    if d.get("skill", "보통") not in balance.SKILLS:
        out.append(f"skill 은 {', '.join(balance.SKILLS)} 가운데 하나입니다")
    if not 4 <= len(d["stages"]) <= 15:
        out.append(f"단계는 4~15 개입니다(지금 {len(d['stages'])}). 적으면 강화를 고를 일이 없습니다")
    if not str(d["concept"]).strip() or len(d["dilemmas"]) < 2:
        out.append("concept 한 문장과 dilemmas 두 가지 이상을 먼저 적으세요. 고민할 것이 없으면 재미가 없습니다")
    if "player" not in d["roles"]:
        out.append('roles 에 "player"(조종 유닛)가 없습니다')
    for kind in ("attack", "armor"):
        if kind not in d["upgrades"]:
            out.append(f"upgrades 에 {kind} 가 없습니다. 공업과 방업을 고르는 것이 이 놀이의 뼈대입니다")
    for kind, row in d["shop"].items():
        if kind not in balance.KINDS:
            out.append(f"upgrades: 모르는 강화입니다: {kind}")
        elif row["price"] < 1 or row["step"] < 0:
            out.append(f"upgrades.{kind}: price 는 1 이상, step 은 0 이상입니다")
        elif row["max"] < 1:
            out.append(f"upgrades.{kind}: 받는 미네랄을 다 모아도 한 번도 못 올립니다. 값을 내리세요")
    if d["shop"] and min(r["price"] for r in d["shop"].values()) > 0:
        most = max(r for r in rewards(d)) // min(r["price"] for r in d["shop"].values())
        if most * RESEARCH_SECONDS > d["prep_seconds"]:
            out.append(f"한 단계 보상으로 강화를 {most}번 살 수 있는데 prep_seconds 안에 끝나지 않습니다")
    for stage in d["stages"]:
        who = f"단계 {stage.get('title', '?')}"
        if not stage["foes"]:
            out.append(f"{who}: 적이 없어 싸움이 바로 끝납니다")
        if stage.get("late") and not stage["late"]["foes"]:
            out.append(f"{who}: late 에 foes 가 없습니다")
        for foe in foes_of(stage):
            if foe["role"] not in d["roles"] or foe["role"] == "player":
                out.append(f"{who}: 모르는 적 역할입니다: {foe['role']}")
            if foe["at"] not in d["places"]:
                out.append(f"{who}: 모르는 자리입니다: {foe['at']}")
            if not 1 <= foe["count"] <= 20:
                out.append(f"{who}: 적 수는 한 줄에 1~20 입니다")
        if stage["start"] not in d["places"]:
            out.append(f"{who}: 모르는 시작 자리입니다: {stage['start']}")
    seen = {json.dumps([s["foes"], s.get("late")], sort_keys=True) for s in d["stages"]}
    if len(seen) < len(d["stages"]) * .8:
        out.append("같은 적 구성이 되풀이됩니다. 단계마다 다르게 하세요")
    return out


def check_text(d: dict) -> list[str]:
    out, text, late = [], d["text"], any(s.get("late") for s in d["stages"])
    rows = [(k, text.get(k, "")) for k in TEXTS + (("late",) if late else ())]
    rows += [(f"forces.{k}", text.get("forces", {}).get(k, "")) for k in ("players", "foes")]
    rows += [(f"briefing[{i}]", v) for i, v in enumerate(text.get("briefing") or [""])]
    rows += [(f"unit_names.{k}", v) for k, v in text.get("unit_names", {}).items()]
    for i, s in enumerate(d["stages"], 1):
        rows += [(f"{i}단계 {k}", s.get(k, "")) for k in ("title", "tip")]
    may = {"stage_line": {"number", "title", "tip"}, "retry": {"left"}}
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


def check_terrain(d: dict, grid, footprint) -> list[str]:
    """footprint(칸 x, 칸 y, 건물 이름) 은 건물이 덮는 칸을 돌려준다."""
    out, (w, h) = [], d["size"]
    walk = [[r != "wall" for r in row] for row in grid]
    for name, (x, y, bw, bh) in d["places"].items():
        if x < 0 or y < 0 or bw < 2 or bh < 2 or x + bw > w or y + bh > h:
            return [f"자리 {name} 가 맵 밖이거나 너무 작습니다"]
        cx, cy = (int(v // 32) for v in centre((x, y, bw, bh)))
        if not walk[cy][cx] or (cx, cy) not in wide(walk) | {(a + 1, b + 1) for a, b in wide(walk)}:
            out.append(f"자리 {name} 의 가운데({cx},{cy})가 벽이거나 비좁아 유닛이 못 나옵니다")
    if out:
        return out
    blocks, region = wide(walk), arena(d, grid)

    def block_at(name):
        cx, cy = (int(v // 32) for v in centre(d["places"][name]))
        return next(((cx - a, cy - b) for a in (0, 1) for b in (0, 1) if (cx - a, cy - b) in blocks), None)

    reach = {name: flood(blocks, block_at(name)) for name in {s["start"] for s in d["stages"]}}
    for n, stage in enumerate(d["stages"], 1):
        for at in sorted({f["at"] for f in foes_of(stage)}):
            far = reach[stage["start"]].get(block_at(at))
            if far is None:
                out.append(f"{n}단계: {at} 에서 {stage['start']} 까지 두 칸 너비의 길이 없습니다. 적이 못 오면 "
                           "단계가 안 끝납니다. 길을 잇거나 넓히세요")
            elif far < 10:
                out.append(f"{n}단계: {at} 가 {stage['start']} 에서 {far}칸밖에 안 떨어져 나오자마자 맞습니다. "
                           "10칸 넘게 띄우세요")
    roomy = {(x + a, y + b) for far in reach.values() for x, y in far for a in (0, 1) for b in (0, 1)}
    tight = region - roomy                      # 비스듬한 벽 끝에 한두 칸 남는 것은 괜찮다
    while tight:
        gap = set(flood(tight, next(iter(tight))))
        tight -= gap
        if len(gap) >= 3:
            out.append(f"{min(gap)} 근처에 한 칸짜리 틈이 {len(gap)}칸 이어져 유닛이 낍니다. "
                       "틈을 메우거나 두 칸 넘게 넓히세요")
            break
    if len(region) < 400:
        out.append(f"경기장이 {len(region)}칸으로 좁아 빠질 곳이 없습니다. 400칸 넘게 하세요")
    shut = 1 - sum(map(sum, walk)) / (w * h)
    if shut > .66:
        out.append(f"못 걷는 칸이 {shut:.0%} 입니다. 66% 를 넘으면 게임이 튕길 수 있으니 줄이세요")
    out += _check_shops(d, walk, region, footprint)
    # 빈 벌판과 네모 칸만 있는 지형을 거른다
    corners = sum(sum((x + a, y + b) in region for a in (0, 1) for b in (0, 1)) in (1, 3)
                  for x in range(-1, w) for y in range(-1, h))
    if corners < 40:
        out.append(f"경기장 윤곽이 너무 밋밋합니다(꺾인 곳 {corners}, 40 이상). 네모만 쓰지 말고 oval, poly, "
                   "비스듬한 line 이나 기둥을 넣으세요")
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
FACILITY = "Terran Science Facility"      # 둘째 단계부터 필요하다
SHOP = "Terran Machine Shop"              # 속업. 공장 없이 혼자 놓아도 연구한다


def buildings(d: dict, i: int) -> list[tuple[str, int, int]]:
    """i 번째 사람에게 놓을 강화 건물과 자리. 쓰는 강화에 필요한 것만 놓는다."""
    (x, y), s = d["shops"]["at"][i], d["shops"]
    out = [(d.get("lab", LABS[8]), x + s["attack"][0], y + s["attack"][1])]
    if max(d["shop"][k]["max"] for k in ("attack", "armor")) > 1:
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
    foes = lambda v: {json.dumps(s["foes"], sort_keys=True) for s in v["stages"]}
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
