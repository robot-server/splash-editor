#!/usr/bin/env python3
"""골라 키우기의 골격: 설계 파일을 받아 맵을 만든다. 정해진 맵은 들어 있지 않다.

    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check          # 맵은 안 만들고 설계만 잰다

여기에 있는 것은 규칙과 그것을 만드는 트리거, 그리고 품질 검사(quality.py)뿐이다. 구도,
좌표, 유닛, 구역, 수치, 글은 모두 설계에서 온다. 설계하는 순서는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import random
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def _repo_root() -> str:
    d = HERE
    while not os.path.isdir(os.path.join(d, "tools", "mapgen")):
        up = os.path.dirname(d)
        if up == d:
            raise SystemExit("tools/mapgen 을 찾지 못했습니다. 저장소 안에서 돌려 주세요.")
        d = up
    return d


sys.path.insert(0, os.path.join(_repo_root(), "tools", "mapgen"))
sys.path.insert(0, HERE)
import balance   # noqa: E402
import bw        # noqa: E402
import optional  # noqa: E402
import scmap     # noqa: E402
import terrain   # noqa: E402
from scmap import CliError  # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import spawn_spots  # noqa: E402

TILE = 32
NEUTRAL = 12
REVEALER = 101          # Map Revealer. 둘레 10타일을 보여 준다
FIELDS = (176, 177, 178)       # 미네랄 셋. 남은 양을 값과 같게 두면 눌렀을 때 값이 보인다
SHOP_NEAR = 6           # 돈을 쓰는 비콘에서 이 안(타일)에 값이 모두 보여야 한다. check_map.py 의 기준과 같다
TRIES = 14              # 지형이 샐 때 고쳐 그려 보는 횟수
BEATS = 12              # 하이퍼 트리거가 1초에 도는 횟수(어림값, 게임에서 재 보지 못했다)
LOST = 40               # 패배 스위치. 1~20 은 구역이 쓴다
# 죽음 수를 숫자 칸으로 빌려 쓰는 유닛. 맵에 놓이지 않은 것만 골라 쓴다.
SPARE = [89, 90, 93, 94, 95, 96, 107, 108, 115, 117, 118, 120, 134, 143, 136, 159, 172, 157, 149, 110, 125, 146,
         163, 171, 158, 161]        # 145 와 153 은 CLI 가 되읽을 때 섞여 안 쓴다

TODO = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

이 레시피는 골격만 갖고 있습니다. 맵마다 아래를 새로 정해 JSON 하나로 적어 주세요.
  1. concept, dilemmas    컨셉 한 문장과 플레이어가 계속 할 고민 2~3가지
  2. map, terrain         크기, 타일셋, 구역 자리(clearings)와 길(roads)
  3. players              사람 수와 종족, 적 1~2편
  4. yard, places         사람마다 갖는 생산 건물, 비콘과 건물 자리
  5. roster, heroes       뽑는 유닛(3가지 이상은 처음에 고를 수 있게)과 영웅
  6. enemies, gates, zones  적, 게이트, 구역 6~12곳
  7. start, exchange, upgrades, tech, rules  돈과 값
  8. text                 맵에 보일 모든 글
  (options)               켜고 싶을 때만: 합체 영웅(merge), 돈 내고 회복(heal), 함정 건물(trap)
NOTES.md 의 "새 맵을 설계하는 순서" 에 고를 수 있는 폭, 치수, 맞물리는 식이 있습니다.
examples/ 는 칸을 어떻게 적는지 보는 용도입니다. 베껴서 조금 고치지 말고 새로 설계하세요."""


# ------------------------------------------------------------------ 글

_JOSA = {"은": "는", "을": "를", "이": "가", "과": "와"}


def fill(text: str, **kw) -> str:
    """`{이름}` 과 `{이름|을}` 을 채운다. 조사는 받침을 보고 고른다."""
    def put(m):
        word = str(kw[m.group(1)])
        josa = m.group(2)
        if not josa:
            return word
        last = ord(word[-1])
        closed = 0xAC00 <= last <= 0xD7A3 and (last - 0xAC00) % 28
        return word + (josa if closed else _JOSA[josa])
    return re.sub(r"\{(\w+)(?:\|(\S))?\}", put, text)


def lit(text: str) -> str:
    """트리거 글 안에 넣을 문자열. `<3>` 은 색 코드 0x03 이다."""
    if '"' in text or "\\" in text:
        raise CliError(f"글에 큰따옴표나 역슬래시는 쓸 수 없습니다: {text}")
    text = re.sub(r"<([0-9A-Fa-f]{1,2})>", lambda m: f"\\x{int(m.group(1), 16):02X}", text)
    return text.replace("\n", "\\n")



# ---------------------------------------------------------------- 설계 읽기

_KEYS = {"zones": "spot", "roads": "between", "yard": "dx"}
UNIT_FIELDS = {"unit", "hp", "shields", "armor", "damage", "air_damage", "bonus", "price", "time", "pick", "from",
               "caster", "owner"}


def load_stats(install=None) -> dict:
    """설치본의 units.dat. 맵 파일 없이 읽는다."""
    import subprocess
    got = subprocess.run([scmap.find_cli(), "unit-stats", install or scmap.find_install(), "--json"],
                         capture_output=True, stdin=subprocess.DEVNULL)
    if got.returncode:
        raise CliError("유닛 자료를 읽지 못했습니다: " + got.stderr.decode("utf-8", "replace").strip())
    return json.loads(got.stdout)


def grow(base, over, key=""):
    """설계에 더 얹는다. 사전은 합치고, 구역·길·생산 건물은 같은 것이면 바꾸고 아니면 덧붙인다."""
    if isinstance(base, dict) and isinstance(over, dict):
        return {**base, **{k: grow(base[k], v, k) if k in base else v for k, v in over.items()}}
    if isinstance(base, list) and isinstance(over, list) and key in _KEYS:
        by = _KEYS[key]
        if any(by not in x for x in over):
            raise CliError(f"{key} 에 더하는 줄마다 {by} 가 있어야 합니다.")
        fresh = {str(x[by]): x for x in over}
        return [fresh.pop(str(x[by]), x) for x in base] + list(fresh.values())
    return over


def add_extra(design, extra: dict):
    unknown = set(extra) - {"design", "text", "locations", "units", "triggers"}
    if unknown:
        raise CliError(f"--extra 에 쓸 수 없는 칸입니다: {', '.join(sorted(unknown))}")
    known = {z["spot"] for z in design["zones"]} - set(design.get("added", ()))
    more = design.setdefault("extra", {"locations": {}, "units": [], "triggers": []})
    design = grow(design, extra.get("design", {}))
    design["text"] = grow(design["text"], extra.get("text", {}))
    design["added"] = [z["spot"] for z in design["zones"] if z["spot"] not in known]
    design["extra"] = {"locations": {**more["locations"], **extra.get("locations", {})},
                       "units": more["units"] + extra.get("units", []),
                       "triggers": more["triggers"] + extra.get("triggers", [])}
    return design


def read_json(path):
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            raise CliError(f"{path} 를 읽지 못했습니다: {e}")


def save_design(design, path):
    """설계를 읽기 좋게 적는다. 짧은 칸은 한 줄로 둔다."""
    def lay(x, depth=0):
        flat = json.dumps(x, ensure_ascii=False)
        if not isinstance(x, (dict, list)) or not x or depth and len(flat) + depth <= 118:
            return flat
        pad, end = " " * (depth + 1), "\n" + " " * depth
        if isinstance(x, dict):
            return "{\n" + ",\n".join(f"{pad}{json.dumps(k, ensure_ascii=False)}: {lay(v, depth + 1)}"
                                     for k, v in x.items()) + end + "}"
        return "[\n" + ",\n".join(pad + lay(v, depth + 1) for v in x) + end + "]"
    with open(path, "w", encoding="utf-8") as f:
        f.write(lay(design) + "\n")


def prepare(path, stats, extras=(), trigger_files=(), units=(), seed=None, players=None) -> dict:
    """설계 파일(또는 사전)을 읽어 유닛 이름을 번호로 바꾼다."""
    design = copy.deepcopy(path) if isinstance(path, dict) else read_json(path)
    need = {"concept", "dilemmas", "map", "players", "terrain", "yard", "places", "roster", "heroes", "upgrades",
            "tech", "start", "exchange", "enemies", "gates", "zones", "rules", "text"}
    lack = need - set(design)
    if lack:
        raise CliError("설계에 빠진 칸이 있습니다: " + ", ".join(sorted(lack)) + "\n\n" + TODO)
    for e in extras:
        design = add_extra(design, e if isinstance(e, dict) else read_json(e))
    for t in trigger_files:
        with open(t, encoding="utf-8") as f:
            design = add_extra(design, {"triggers": [f.read()]})
    if seed is not None:
        design["terrain"]["seed"] = seed
    if players is not None:
        design["players"]["humans"] = players
    number = {}
    for k, row in stats.items():
        number.setdefault(row["name"], int(k))
    design["_no"] = number

    def no(name, where):
        if isinstance(name, int) and str(name) in stats:
            return name
        if name not in number:
            raise CliError(f"{where}: '{name}' 이라는 유닛을 모릅니다. `splash-cli unit types` 로 이름을 확인하세요.")
        return number[name]
    for part in ("roster", "heroes", "enemies", "gates"):
        for k, s in design[part].items():
            odd = set(s) - UNIT_FIELDS
            if odd:
                raise CliError(f"{part}.{k} 에 모르는 칸이 있습니다: {', '.join(sorted(odd))}")
            s["unit"] = no(s["unit"], f"{part}.{k}")
            s.setdefault("shields", 0)
            s.setdefault("damage", 0)
    for s in design["yard"]:
        s["unit"] = no(s["unit"], "yard")
    design["walker"] = no(design.get("walker", "Terran Civilian"), "walker")
    design["markers"] = {k: no(v, f"markers.{k}") for k, v in design["markers"].items()}
    for z in design["zones"]:
        for b in z.get("buildings", []):
            no(b, f"zones.{z['spot']}")
    optional.read(design, stats, no)
    given = sum(stats[str(s["unit"])]["supply_provided"] * s.get("count", 1) for s in design["yard"])
    design["rules"]["supply"] = given // 2
    notes = []
    for pair in units:
        role, _, unit = pair.partition("=")
        unit, _, shown = unit.partition("=")
        if not unit:
            raise CliError("--unit 은 역할=유닛=보일이름 꼴로 적습니다. 예: --unit marine=\"Terran Ghost\"=고스트")
        got = no(unit.strip(), role)
        if shown:
            design["text"]["units"][stats[str(got)]["name"]] = shown.strip()
        notes.append(recast(design, stats, role.strip(), got))
    design["_notes"] = notes
    return design


def recast(design, stats, role, unit) -> str:
    """역할의 유닛을 바꾸고 초당 피해가 같게 한 방을 다시 맞춘다. 방패가 없으면 체력에 더한다."""
    table = balance.roles(design)
    if role not in table:
        raise CliError(f"'{role}' 이라는 역할은 없습니다. 쓸 수 있는 역할: {', '.join(table)}")
    s, row = table[role], stats[str(unit)]
    old, new = (balance.gun(stats, u) or balance.gun(stats, u, True) for u in (s["unit"], unit))
    if s["damage"] and old and new:
        rate = (old["hits"] / old["cool"]) / (new["hits"] / new["cool"])
        s["damage"] = max(1, round(s["damage"] * rate))
        if s.get("bonus"):
            s["bonus"] = max(1, round(s["bonus"] * rate))
    if not row["shields"] and s["shields"]:
        s["hp"], s["shields"] = s["hp"] + s["shields"], 0
    was, s["unit"] = stats[str(s["unit"])]["name"], unit
    return f"{role}: {was} → {row['name']} (한 방 {s['damage']}, 체력 {s['hp']}, 방패 {s['shields']})"


def unit_word(design, stats, unit) -> str:
    """화면에 보일 유닛 이름."""
    raw = stats[str(unit)]["name"]
    if raw not in design["text"]["units"]:
        raise CliError(f"{raw} 의 이름이 text.units 에 없습니다. 화면에 보일 이름을 적어 주세요.")
    return design["text"]["units"][raw]


# ------------------------------------------------------------------ CHK

def chk_read(raw: bytes) -> list[list]:
    out, i = [], 0
    while i + 8 <= len(raw):
        size = struct.unpack_from("<i", raw, i + 4)[0]
        out.append([raw[i:i + 4], bytearray(raw[i + 8:i + 8 + size])])
        i += 8 + size
    return out


def chk_write(sections) -> bytes:
    return b"".join(n + struct.pack("<i", len(b)) + bytes(b) for n, b in sections)


def unit_record(serial, x, y, unit, owner, row, invincible=False) -> bytes:
    prop = 3 + (4 if row["shields"] else 0) + (8 if row["spellcaster"] else 0)
    valid = 24 + (1 if row["cloakable"] else 0)
    return struct.pack("<IHHHHHHBBBBIHHII", serial, x, y, unit, 0, valid, prop, owner - 1,
                       100, 100, 100, 0, 0, 16 if invincible else 0, 0, 0)



def openings(design, stats) -> dict:
    m = balance.Model(design, stats)
    out = bw.openings({s["unit"] for s in design["yard"]}, {s["unit"] for s in design["roster"].values()},
                      balance.champions(design), stats, m.gun_ups, {int(k) for k in design["tech"].get("closed", {})})
    if optional.on(design, "heal"):         # 뽑으면 바로 사라지는 유닛이라 생산 단추만 연다
        out["units"] = out["units"] | {optional.on(design, "heal")["unit"]}
    return out


def write_stats(sections, design, stats):
    """능력치와 값을 적고, 눌러서 쓸모가 있는 버튼만 연다."""
    box = dict((bytes(n), b) for n, b in sections)
    ux = box[b"UNIx"]
    hp, sh, ar = 228, 228 + 228 * 4, 228 + 228 * 6
    time = ar + 228
    dmg = time + 228 * 2 * 3 + 228 * 2
    bonus = dmg + 130 * 2
    put = lambda b, at, v: struct.pack_into("<H", b, at, min(65535, int(v)))
    for row in stats.values():              # 아무도 안 바꾼 무기는 원래 값으로
        for g, d, b in ((row["ground_weapon"], row["ground_damage"], row["ground_bonus"]),
                        (row["air_weapon"], row["air_damage"], row["air_bonus"])):
            if g < 130:
                put(ux, dmg + g * 2, d)
                put(ux, bonus + g * 2, b)
    # 기본값을 켜 두면 게임이 지은 이름까지 건너뛴다. 이름만 바꾸는 유닛은 원래 능력치를 적고 끈다.
    heal = optional.on(design, "heal")
    for u in {design["walker"], *design["markers"].values(), *([heal["unit"]] if heal else [])}:
        row = stats[str(u)]
        ux[u] = 0
        struct.pack_into("<I", ux, hp + u * 4, row["hp"] * 256)
        put(ux, sh + u * 2, row["shields"])
        ux[ar + u] = row["armor"]
        for i, k in enumerate(("build_time", "minerals", "gas")):
            put(ux, time + 456 * i + u * 2, row[k])
    if heal:
        for i, v in enumerate((heal["time"] * 15, heal["price"], 0)):
            put(ux, time + 456 * i + heal["unit"] * 2, v)
    for role, s in balance.roles(design).items():
        u = s["unit"]
        ux[u] = 0
        struct.pack_into("<I", ux, hp + u * 4, s["hp"] * 256)
        put(ux, sh + u * 2, s["shields"])
        ux[ar + u] = s["armor"]
        put(ux, time + u * 2, s.get("time", 1) * 15)
        put(ux, time + 456 + u * 2, s.get("price", 0))
        put(ux, time + 912 + u * 2, 0)
        for air in (False, True):
            g = balance.gun(stats, u, air)
            if g:
                d, b = balance.damage(stats, s, air)
                put(ux, dmg + g["id"] * 2, d)
                put(ux, bonus + g["id"] * 2, b)
    open_ = openings(design, stats)
    un, pu, pt, ug, te = (box[k] for k in (b"PUNI", b"PUPx", b"PTEx", b"UPGx", b"TECx"))
    # 맵 전체 설정은 모두 막고, 사람마다 전체 설정을 따르게 한 뒤, 쓰는 것만 연다.
    un[2736:2964] = bytes(228)
    un[2964:] = b"\x01" * (len(un) - 2964)
    pu[1464:1586] = bytes(122)
    pu[1586:] = b"\x01" * (len(pu) - 1586)
    pt[1056:1144] = bytes(88)
    pt[1144:] = b"\x01" * (len(pt) - 1144)
    for u in open_["units"]:
        un[2736 + u] = 1
    up = design["upgrades"]
    for i in [*open_["fight"], *open_["extra"]]:
        s = up["attack"] if 7 <= i <= 14 else up["armor"] if i <= 15 else up["extra"]
        pu[1464 + i] = (s["levels"] if open_["fight"][i] else 1) if i in open_["fight"] else 1
        ug[i] = 0
        for at, v in enumerate((s["price"], s.get("step", 0), 0, 0, s["time"] * 15, 0)):
            put(ug, 62 + at * 122 + i * 2, v)
    for t in open_["learn"] | open_["free"]:
        pt[1056 + t], pt[1100 + t] = 1, 1 if t in open_["free"] else 0
        if t in open_["learn"]:            # 마나 소모는 게임 값 그대로 둔다
            te[t] = 0
            for at, v in enumerate((design["tech"]["price"], 0, design["tech"]["time"] * 15)):
                put(te, 44 + at * 88 + t * 2, v)


# ------------------------------------------------------------------ 배치

class Board:
    """유닛 놓을 자리를 고른다. 겹치지 않고, 걸을 수 있고, 길에서 닿는 칸만 쓴다."""

    def __init__(self, cli, design, seed):
        self.w, self.h = design["map"]["width"], design["map"]["height"]
        ts = design["map"]["tileset"]
        self.grid = scmap.walk_grid(cli, ts, 0, 0, self.w, self.h)
        self.build = scmap.Terrain(cli, 0, 0, self.w, self.h, ts)
        self.cli, self.rng, self.used, self.items = cli, random.Random(seed), [], []

    def clear(self, x, y, half_w, half_h):
        """픽셀 상자가 모두 걸을 수 있는 미니타일인가."""
        for my in range(int((y - half_h) // 8), int((y + half_h - 1) // 8) + 1):
            for mx in range(int((x - half_w) // 8), int((x + half_w - 1) // 8) + 1):
                if not (0 <= my < len(self.grid) and 0 <= mx < len(self.grid[0])
                        and self.grid[my][mx]):
                    return False
        return True

    def buildable(self, x, y, tw, th):
        left, top = (x - tw * 16) // TILE, (y - th * 16) // TILE
        return all((self.cli._prop_at(left + i, top + j) or (0, 0, 0))[2]
                   for i in range(tw) for j in range(th))

    def free(self, x, y, hw, hh, gap=4):
        return all(abs(x - a) >= hw + c + gap or abs(y - b) >= hh + d + gap
                   for a, b, c, d in self.used)

    def put(self, unit, owner, x, y, hw, hh, invincible=False, solid=True):
        if solid:
            self.used.append((x, y, hw, hh))
        self.items.append((unit, owner, int(x), int(y), invincible))


def building_size(stats, unit):
    row = stats[str(unit)]
    return max(1, row["place_w"]), max(1, row["place_h"])


def snap(tx, ty, tw, th):
    """건물 왼위 타일을 가운데 픽셀로."""
    return tx * TILE + tw * 16, ty * TILE + th * 16


def body_half(stats, unit):
    size = stats[str(unit)]["size"]
    return {1: 11, 2: 15}.get(size, 20)


def place_building(board, stats, unit, owner, x, y, reach=6, invincible=False):
    """(x, y) 타일 가까이에 건물을 놓고 가운데 픽셀을 돌려준다."""
    tw, th = building_size(stats, unit)
    order = sorted(((dx, dy) for dx in range(-reach, reach + 1) for dy in range(-reach, reach + 1)),
                   key=lambda d: (d[0] ** 2 + d[1] ** 2, d))
    for dx, dy in order:
        px, py = snap(math.floor(x - tw / 2 + .5) + dx, math.floor(y - th / 2 + .5) + dy, tw, th)
        if (board.clear(px, py, tw * 16, th * 16) and board.buildable(px, py, tw, th)
                and board.free(px, py, tw * 16, th * 16, 8)):
            board.put(unit, owner, px, py, tw * 16, th * 16, invincible)
            return px, py
    raise CliError(f"({x},{y}) 근처에 {stats[str(unit)]['name']} 을 놓을 자리가 없습니다.")



def box_at(x, y, w, h):
    """타일 가운데와 크기로 픽셀 상자를 만든다."""
    return int((x - w / 2) * TILE), int((y - h / 2) * TILE), int((x + w / 2) * TILE), int((y + h / 2) * TILE)


def shops(design) -> dict:
    """돈을 쓰는 비콘 → 파는 것 [(나오는 유닛, [바치는 유닛], 값)]. 비콘 이름은 게임에서 눌러 볼 수 있는지 몰라 값을 안 맡긴다."""
    table, humans = balance.roles(design), design["players"]["humans"]
    out = {"hero": [(h["unit"], [], h["price"]) for h in design["heroes"].values()]}
    if optional.on(design, "merge"):
        out["merge"] = [(s["unit"], [table[r]["unit"] for r, n in s["of"].items() for _ in range(n)], s["price"])
                        for s in optional.on(design, "merge")["into"].values()]
    if humans > 1:
        out.update({f"trade:{p}": [(None, [], design["rules"]["trade"])] for p in range(1, humans + 1)})
    return out


def show_prices(board, zones, design, stats):
    """비콘마다 곁에 값을 보여 준다: 견본 유닛을 세우고 바로 아래에 남은 양이 값과 같은 미네랄을 놓는다.

    한 칸은 가로 3, 세로 3 타일이다. 위에 견본, 아래에 미네랄이 있고, 바치는 유닛이 있으면 왼쪽에 두 줄로 선다.
    """
    pads, sold = {k: zones[k] for k in shops(design)}, shops(design)
    l, t, r, b = zones["exit"]
    exit_ = (l - TILE, t - TILE, r + TILE, b + TILE)           # 새 유닛이 나오는 자리는 비워 둔다
    side = {k: math.ceil(max(math.ceil(len(p) / 2) for _, p, _ in g) * 1.5) for k, g in sold.items()}
    ok = {}

    def stands(key, x, y, unit, parts):
        """한 칸에 세울 견본과 바칠 유닛의 (유닛, 픽셀 x, y)"""
        return [(u, int((x + .75 + j // 2 * 1.5) * TILE), int((y + .8 + j % 2 * 1.4) * TILE)) for j, u in enumerate(parts)] \
            + ([(unit, int((x + side[key] + 1.5) * TILE), int((y + .9) * TILE))] if unit is not None else [])

    def firm(key, x, y, i):
        """견본이 설 땅과 미네랄 놓을 땅이 단단한가"""
        if (key, x, y, i) not in ok:
            unit, parts, _ = sold[key][i]
            px, py = ore_at(key, x, y, unit)
            ok[key, x, y, i] = board.clear(px, py, 32, 16) and board.buildable(px, py, 2, 1) and all(
                board.clear(a, b, body_half(stats, u), body_half(stats, u)) for u, a, b in stands(key, x, y, unit, parts))
        return ok[key, x, y, i]

    def ore_at(key, x, y, unit):
        return snap(x + side[key], y + (2 if unit is not None else 0), 2, 1)

    def lay(order, gap):
        """비콘마다 칸 자리. 다 못 놓으면 못 놓은 비콘."""
        shut, out, wide = [exit_], {}, int(TILE * gap)
        for key in order:
            goods, lone = sold[key], sold[key][0][0] is None
            w, h = (2, 1) if lone else (3 + side[key], 3)
            near = [pads[key], *((l - wide, t - wide, r + wide, b + wide) for k, (l, t, r, b) in pads.items() if k != key)]
            l, t, r, b = (v / TILE for v in pads[key])
            reach = [(x, y) for x in range(math.ceil(l - SHOP_NEAR), math.floor(r + SHOP_NEAR))
                     for y in range(math.ceil(t - SHOP_NEAR), math.floor(b + SHOP_NEAR) - h + 2)]
            # 한 줄로 못 세우면 두 줄, 세 줄로 나누고, 줄마다 비콘에서 가장 가까운 빈자리를 찾는다.
            for rows in range(1, len(goods) + 1):
                cells, took = [], []
                for g in range(rows):
                    n, first = len(goods) // rows + (g < len(goods) % rows), len(cells)
                    for x, y in sorted(reach, key=lambda c: math.hypot(c[0] + n * w / 2 - (l + r) / 2, c[1] + h / 2 - (t + b) / 2)):
                        cx, cy, hw, hh = x * TILE + n * w * 16, y * TILE + h * 16, n * w * 16, h * 16
                        if (x + n * w - 2) * TILE <= pads[key][2] + SHOP_NEAR * TILE and board.free(cx, cy, hw, hh, 0) and all(
                                abs(cx - (l + r) / 2) >= hw + (r - l) / 2 or abs(cy - (t + b) / 2) >= hh + (b - t) / 2
                                for l, t, r, b in [*shut, *near, *took]) and all(firm(key, x + i * w, y, first + i) for i in range(n)):
                            took.append((x * TILE, y * TILE - lone * TILE, (x + n * w) * TILE, (y + h) * TILE))
                            cells += [(x + i * w, y) for i in range(n)]
                            break
                    else:
                        break
                if len(cells) == len(goods):
                    break
            else:
                return key
            shut += took
            out[key] = cells
        return out

    # 돈 보내기 값부터 제 비콘에 붙인다. 다른 비콘에 붙으면 그 비콘의 값으로 보이니 한 칸 반을 띄우고, 자리가 없을 때만 좁힌다.
    trade, big = [k for k in sold if k.startswith("trade")], [k for k in sold if not k.startswith("trade")]
    for gap in (1.5, 1, .5):
        for rest in (big, big[::-1]):
            got = lay([*trade, *rest], gap)
            if isinstance(got, dict):
                kinds = iter(FIELDS * 40)
                for key, cells in got.items():
                    for (x, y), (unit, parts, price) in zip(cells, sold[key]):
                        for u, px, py in stands(key, x, y, unit, parts):
                            board.put(u, NEUTRAL, px, py, body_half(stats, u), body_half(stats, u), True)
                        board.put(next(kinds), NEUTRAL, *ore_at(key, x, y, unit), 32, 16)
                        board.items[-1] = (*board.items[-1], 100, price)
                return
    raise CliError(f"'{zone_names(design)[got]}' 옆에 값을 보여 줄 자리({len(sold[got])}칸)가 없습니다. home 을 넓히거나 비콘을 "
                   "벽과 다른 비콘에서 떼어 놓으세요. 값이 안 보이는 상점은 만들지 않습니다.")


def hidden_prices(items, zones, design) -> list[str]:
    """값이 안 보이는 상점. 다 놓은 뒤에 다시 잰다."""
    out = []
    for key, goods in shops(design).items():
        l, t, r, b = zones[key]
        near = {i[6] for i in items if i[0] in FIELDS and len(i) > 6 and l - SHOP_NEAR * TILE <= i[2] <= r + SHOP_NEAR * TILE
                and t - SHOP_NEAR * TILE <= i[3] <= b + SHOP_NEAR * TILE}
        lack = sorted({price for *_, price in goods} - near)
        if lack:
            out.append(f"{zone_names(design)[key]}: {', '.join(map(str, lack))}")
    return out


def cut_off(board, zones, design) -> list[str]:
    """새 유닛이 나오는 자리에서 걸어갈 수 없게 된 비콘과 길. 놓은 것이 본진을 막지 않는지 본다."""
    step, body = 16, 14
    ok = lambda x, y: board.clear(x, y, body, body) and all(abs(x - a) >= hw + body or abs(y - b) >= hh + body for a, b, hw, hh in walls)
    pads = [zones[k] for k in shops(design)]
    walls = [u for u in board.used if not any(l <= u[0] <= r and t <= u[1] <= b for l, t, r, b in pads)]
    l, t, r, b = zones["exit"]
    seen, todo = set(), [((l + r) // 2 // step, (t + b) // 2 // step)]
    L, T, R, B = zones["home"]
    while todo:
        c = todo.pop()
        x, y = c[0] * step, c[1] * step
        if c in seen or not (L - 160 <= x <= R + 160 and T - 160 <= y <= B + 160) or not ok(x, y):
            continue
        seen.add(c)
        todo += [(c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)]
    near = lambda x, y, d: any(abs(a * step - x) <= d and abs(c * step - y) <= d for a, c in seen)
    out = [zone_names(design)[k] for k in shops(design) if not near((zones[k][0] + zones[k][2]) / 2, (zones[k][1] + zones[k][3]) / 2, 16)]
    for road in design["terrain"]["roads"]:
        if "home" in road["between"]:
            pts = road["points"] if road["between"][0] == "home" else road["points"][::-1]
            if not near(pts[0][0] * TILE, pts[0][1] * TILE, 48):
                out.append("길 " + "–".join(road["between"]))
    return out


def furnish(cli, design, stats) -> tuple[Board, dict]:
    """건물, 비콘, 적을 모두 놓는다. 돌려주는 것은 로케이션 상자(픽셀)."""
    spots, pl, mark = design["terrain"]["clearings"], design["places"], design["markers"]
    humans, no = design["players"]["humans"], design["_no"]
    board = Board(cli, design, design["terrain"]["seed"] * 101 + 7)
    zones = {"all": (0, 0, board.w * TILE, board.h * TILE)}
    for name, s in spots.items():
        w, h = s["box"] if "box" in s else ((s["r"] + 1) * 2 * s.get("stretch", 1), (s["r"] + 1) * 2)
        l, t, r, b = box_at(s["x"], s["y"], w, h)
        zones[name] = (max(0, l), max(0, t), min(board.w * TILE, r), min(board.h * TILE, b))
    # 맵은 검게 가려진 채 시작한다. 고르는 방과 본진은 처음부터 비콘이 다 보여야 한다. 리빌러는 유닛으로 안 센다.
    for p in range(1, humans + 1):
        for name in ("hall", "home"):
            board.put(REVEALER, p, spots[name]["x"] * TILE, spots[name]["y"] * TILE, 0, 0, True, solid=False)
    # 생산 건물: 무적이고, 걸어서 갈 수 없는 곳에 사람마다 한 줄씩
    for p, (x, y) in enumerate(pl["yards"][:humans], 1):
        for i, s in enumerate(design["yard"]):
            u = s["unit"]
            tw, th = building_size(stats, u)
            px, py = snap(x + s["dx"], y + s["dy"], tw, th)
            if stats[str(u)]["flyer"]:
                for _ in range(s.get("count", 1)):
                    board.put(u, p, px, py, 0, 0, True, solid=False)
                continue
            if not (board.buildable(px, py, tw, th) and board.free(px, py, tw * 16, th * 16, 0)):
                raise CliError(f"{p}번 생산 건물 줄의 {stats[str(u)]['name']} 을 ({x + s['dx']},{y + s['dy']}) 에 지을 수 "
                               "없습니다. yard 빈터를 넓히거나 places.yards, yard 의 dx·dy 를 고쳐 주세요.")
            board.put(u, p, px, py, tw * 16, th * 16, True)
            if i == 0:
                board.put(no["Start Location"], p, px, py, 0, 0, solid=False)

    def pad(kind, x, y, key):
        px, py = place_building(board, stats, mark[kind], NEUTRAL, x, y, 2)
        tw, th = building_size(stats, mark[kind])
        zones[key] = (px - tw * 16, py - th * 16, px + tw * 16, py + th * 16)
        return px, py

    def stand(unit, owner, x, y, invincible=False, why=""):
        half = body_half(stats, unit)
        for step in range(500):                       # 가까운 곳부터 나선으로 찾는다
            far, a = step * .5, step * 2.4
            px, py = x + far * math.cos(a), y + far * math.sin(a)
            if board.clear(px, py, half, half) and board.free(px, py, half, half, 0):
                return board.put(unit, owner, px, py, half, half, invincible)
        raise CliError(f"{stats[str(unit)]['name']} 을 놓을 자리가 없습니다: {why or (int(x / 32), int(y / 32))}")
    # 고르는 방: 비콘 위쪽에 그 유닛을 세워 둔다.
    for k, (x, y) in pl["picks"].items():
        px, py = pad("pick", x, y, "pick:" + k)
        stand(design["roster"][k]["unit"], NEUTRAL, px, py - 2.2 * TILE, True)
    for p, (x, y) in enumerate(pl["walkers"][:humans], 1):
        stand(design["walker"], p, x * TILE + 16, y * TILE + 16)
    # 본진: 영웅 비콘과 돈 보내는 비콘
    pad("hero", *pl["hero"], "hero")
    for p, (x, y) in enumerate(pl["trade"][:humans], 1):
        if humans > 1:
            pad("trade", x, y, f"trade:{p}")
    zones["exit"] = box_at(*pl["yard_exit"], 4, 4)
    if optional.on(design, "trap"):                    # 매복이 달려갈 자리. 깨질 때 우리 유닛 위로 옮겨진다
        zones["hunt"] = box_at(*pl["yard_exit"], 2, 2)
    merge = optional.on(design, "merge")
    if merge:                                          # 비콘보다 조금 넓게 잡아 여러 기가 올라선다
        px, py = pad("merge", *merge["at"], "merge")
        w, h = merge.get("size", optional.SIZE)
        l, t, r, b = zones["merge"] = box_at(px / TILE, py / TILE, w, h)
        for k, (l2, t2, r2, b2) in zones.items():
            if k.startswith(("hero", "exit", "trade")) and l < r2 and l2 < r and t < b2 and t2 < b:
                raise CliError(f"합체 자리가 '{zone_names(design)[k]}' 과 겹칩니다. options.merge.at 을 떼어 놓거나 size 를 줄이세요.")
    show_prices(board, zones, design, stats)
    for what, bad in (("값이 안 보이는 상점이 있습니다", hidden_prices(board.items, zones, design)),
                      ("본진에 놓은 것이 길을 막습니다", cut_off(board, zones, design))):
        if bad:
            raise CliError(f"{what}: {'; '.join(bad)}. home 을 넓히거나 비콘을 서로 떼어 놓으세요.")
    for z in design["zones"]:
        _garrison(board, zones, design, stats, z)
    for e in design["players"]["enemies"]:
        s = spots[[z["spot"] for z in design["zones"] if z["enemy"] == e][-1]]
        board.put(no["Start Location"], e, s["x"] * TILE + 16, (s["y"] + 4) * TILE, 0, 0, solid=False)
    if optional.on(design, "trap"):
        s = spots[next(iter(optional.on(design, "trap")["zones"]))]
        board.put(no["Start Location"], optional.keeper(design), s["x"] * TILE + 16, (s["y"] - 4) * TILE, 0, 0, solid=False)
    # 더 얹은 로케이션과 유닛
    extra = design.get("extra", {})

    def spot(row):
        if "at" not in row:
            return row["x"], row["y"]
        if row["at"] not in spots:
            raise CliError(f"'{row['at']}' 이라는 자리가 없습니다. 쓸 수 있는 자리: {', '.join(spots)}")
        return spots[row["at"]]["x"] + row.get("dx", 0), spots[row["at"]]["y"] + row.get("dy", 0)
    for name, row in extra.get("locations", {}).items():
        zones["extra:" + name] = box_at(*spot(row), *row.get("size", [4, 4]))
    for row in extra.get("units", []):
        who = NEUTRAL if row.get("owner", "neutral") == "neutral" else row["owner"]
        if row["unit"] not in no or not isinstance(who, int):
            raise CliError(f"더할 유닛을 알 수 없습니다: {row}")
        u, (x, y) = no[row["unit"]], spot(row)
        for _ in range(row.get("count", 1)):
            if stats[str(u)]["staredit_group"] & 0x10:
                place_building(board, stats, u, who, x, y, 6, row.get("invincible", False))
            else:
                stand(u, who, x * TILE, y * TILE, row.get("invincible", False))
    return board, zones


def _garrison(board, zones, design, stats, z):
    """구역 하나: 가운데 게이트, 그 옆에 적이 나오는 자리, 둘레에 건물과 수비대."""
    s, owner, spot = design["terrain"]["clearings"][z["spot"]], z["enemy"], z["spot"]
    wide = s.get("stretch", 1)
    gate = design["gates"][z["gate"]]["unit"]
    gx, gy = place_building(board, stats, gate, owner, s["x"], s["y"])
    board.items[-1] = (*board.items[-1][:4], False, z.get("gate_hp", 100))
    for step in range(24):                             # 나오는 자리: 게이트 바로 곁의 빈 상자
        a = math.pi / 2 + (step + 1) // 2 * (-1) ** step * math.pi / 6
        far = 4.5 + step // 12
        px, py = gx + math.cos(a) * far * TILE * 1.15, gy + math.sin(a) * far * TILE
        if board.clear(px, py, 60, 44) and board.free(px, py, 60, 44):
            board.used.append((px, py, 60, 44))
            zones["spawn:" + spot] = (int(px - 64), int(py - 48), int(px + 64), int(py + 48))
            break
    else:
        raise CliError(f"{spot}: 게이트 곁에 적이 나올 자리가 없습니다. 구역의 r 을 키워 주세요.")

    trap = optional.on(design, "trap")
    if trap and spot in trap["zones"]:
        # 함정 건물: 게이트에서 떨어진 곳에 둘레를 비워 둔다. 매복이 거기서 나온다.
        tw, th = building_size(stats, trap["unit"])
        turn = board.rng.uniform(0, 2 * math.pi)
        for step in range(576):                        # 넉넉한 자리부터 찾고, 없으면 둘레를 조금씩 줄인다
            a, far = turn + step * math.pi / 12, (.68, .6, .76, .52, .84, .45, .9, .4)[step // 24 % 8]
            room, away = ((44, 5), (28, 4.6), (16, 4.2))[step // 192]
            hw, hh = tw * 16 + room, th * 16 + room
            px, py = snap(math.floor(s["x"] + math.cos(a) * s["r"] * far * wide - tw / 2 + .5),
                          math.floor(s["y"] + math.sin(a) * s["r"] * far - th / 2 + .5), tw, th)
            if math.dist((px, py), (gx, gy)) > away * TILE and board.buildable(px, py, tw, th) and board.clear(px, py, hw, hh) \
                    and board.free(px, py, hw, hh, 0):
                board.put(trap["unit"], owner, px, py, hw, hh)
                half = optional.ROOM * TILE // 2
                zones["ambush:" + spot] = (max(0, px - half), max(0, py - half), min(board.w * TILE, px + half), min(board.h * TILE, py + half))
                break
        else:
            raise CliError(f"{spot}: 함정 건물을 놓을 자리가 없습니다. 구역의 r 을 키우거나 buildings 를 줄여 주세요.")

    def ring(unit, reach=2):
        turn = board.rng.uniform(0, 2 * math.pi)
        for step in range(144):
            a, far = turn + step * math.pi / 12, (.62, .75, .5, .88, .98, .4)[step // 24]
            try:
                return place_building(board, stats, unit, owner, s["x"] + math.cos(a) * s["r"] * far * wide,
                                      s["y"] + math.sin(a) * s["r"] * far, reach)
            except CliError:
                pass
        raise CliError(f"{spot}: {stats[str(unit)]['name']} 을 놓을 자리가 없습니다. 구역을 넓히거나 건물을 줄여 주세요.")
    fixed = [design["_no"][b] for b in z.get("buildings", [])]
    towers = [u for r, n in z["guards"].items() for u in [design["enemies"][r]["unit"]] * n
              if stats[str(u)]["staredit_group"] & 0x10]
    pylons = []

    def beside(u):
        """파일런이 힘을 주는 자리(가로 6, 세로 4 타일 안)에 놓는다."""
        for x, y in pylons:
            for k in range(16):
                a, near = k * math.pi / 8, 1 if k % 2 else .75
                try:
                    return place_building(board, stats, u, owner, x / 32 + 4.5 * near * math.cos(a),
                                          y / 32 + 3 * near * math.sin(a), 1)
                except CliError:
                    pass
        return None
    # 자리를 많이 먹는 건물부터 놓는다.
    for u in sorted([*fixed, *towers], key=lambda u: -math.prod(building_size(stats, u))):
        if u not in bw.POWERED:
            ring(u)
            continue
        while not beside(u):
            if len(pylons) == 4:
                raise CliError(f"{spot}: {stats[str(u)]['name']} 을 놓을 자리가 없습니다. 구역의 r 을 키우거나 건물을 줄여 주세요.")
            pylons.append(ring(bw.PYLON))
    for role, n in z["guards"].items():
        u = design["enemies"][role]["unit"]
        half = body_half(stats, u)
        for _ in range(0 if stats[str(u)]["staredit_group"] & 0x10 else n):
            for attempt in range(600):
                a = board.rng.uniform(0, 2 * math.pi)
                far = board.rng.uniform(.3, .8 if attempt < 300 else 1)
                x = (s["x"] + math.cos(a) * far * s["r"] * wide) * TILE
                y = (s["y"] + math.sin(a) * far * s["r"]) * TILE
                if board.clear(x, y, half, half) and board.free(x, y, half, half):
                    board.put(u, owner, x, y, half, half)
                    break
            else:
                raise CliError(f"{spot} 에 {role} 을 다 놓지 못했습니다. 구역을 넓히거나 수를 줄여 주세요.")


# ---------------------------------------------------------------- 트리거

def trig(owners, conditions, actions, keep=False) -> str:
    who = ",".join(f'"{o}"' for o in ([owners] if isinstance(owners, str) else owners))
    acts = [*actions, *(["Preserve Trigger()"] if keep else [])]
    if len(conditions) > 16 or len(acts) > 64:
        raise CliError("트리거 하나에 조건은 16개, 동작은 64개까지입니다.")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def say(text) -> list[str]:
    return [f'Display Text Message(Always Display, "{lit(t)}")'
            for t in ([text] if isinstance(text, str) else text)]


def zone_names(design) -> dict:
    """로케이션 이름. 트리거는 이 이름으로 자리를 부른다."""
    tx = design["text"]
    pl = tx["places"]
    out = {k: pl[k] for k in ("all", "yard", "hall", "home", "exit", "hero")}
    for k in design["places"]["picks"]:
        out["pick:" + k] = fill(pl["pick"], unit=tx["units"][design["_raw"][k]])
    for p in range(1, design["players"]["humans"] + 1):
        if design["players"]["humans"] > 1:
            out[f"trade:{p}"] = fill(pl["trade"], n=p)
    if optional.on(design, "merge"):
        out["merge"] = optional.on(design, "merge")["name"]
    trap = optional.on(design, "trap")
    if trap:                                           # 화면에 안 나오는 로케이션 이름
        out["hunt"] = trap["name"] + " >"
        out.update({"ambush:" + k: f"{trap['name']} ({tx['zones'][k]})" for k in trap["zones"]})
    for z in design["zones"]:
        out[z["spot"]] = tx["zones"][z["spot"]]
        out["spawn:" + z["spot"]] = fill(pl["spawn"], zone=tx["zones"][z["spot"]])
    for n in design.get("extra", {}).get("locations", {}):
        out["extra:" + n] = n
    if len(set(out.values())) != len(out):
        raise CliError("장소 이름이 겹칩니다. text.zones 와 text.places(합체를 켰으면 options.merge.name 도)를 서로 다르게 적어 주세요.")
    return out


def counters(design, stats) -> dict:
    """숫자 칸으로 쓸 유닛. 구역 시계는 그 구역의 적 플레이어 것을 쓴다."""
    used = {s["unit"] for s in [*balance.roles(design).values(), *design["yard"]]} | {design["walker"]}
    used |= {design["_no"][b] for z in design["zones"] for b in z.get("buildings", [])}
    used |= {design["_no"].get(r["unit"]) for r in design.get("extra", {}).get("units", [])}
    if optional.on(design, "heal"):
        used.add(optional.on(design, "heal")["unit"])
    free = [stats[str(u)]["name"] for u in SPARE if u not in used]
    out = {k: free.pop(0) for k in ("present", "alive", "step", "rest", "gone")}
    for z in design["zones"]:
        out["clock:" + z["spot"]] = free.pop(0)
    for name, keys in (("merge", ("fuse",)), ("heal", ("mend", "told"))):
        for k in keys if optional.on(design, name) else ():
            if not free:
                raise CliError("숫자 칸으로 쓸 유닛이 모자랍니다. 구역의 buildings 종류나 선택 항목을 줄여 주세요.")
            out[k] = free.pop(0)
    out["spare"] = free
    return out


def living(design) -> list[int]:
    """살아 있다고 칠 유닛. 뽑는 유닛, 영웅, 처음 유닛과, 저그면 알과 고치."""
    line = [s["unit"] for s in [*design["roster"].values(), *design["heroes"].values(), *balance.merged(design).values()]]
    eggs = bw.EGGS if design["players"]["race"] == "zerg" or set(line) & {37, 38, 43} else ()
    return list(dict.fromkeys([*line, design["walker"], *eggs]))


def ahead(design, spot) -> list[str]:
    """그 구역을 깨면 갈 수 있게 되는 구역."""
    order = [z["spot"] for z in design["zones"]]
    near = [b if a == spot else a for a, b in (r["between"] for r in design["terrain"]["roads"]) if spot in (a, b)]
    return [n for n in order if n in near and (spot == "home" or order.index(n) > order.index(spot))]


def foe_words(design, stats, z) -> str:
    seen = dict.fromkeys([*z["wave"], *z["guards"]])
    size = lambda r: design["enemies"][r]["hp"] + design["enemies"][r]["shields"]
    top = sorted(seen, key=lambda r: -size(r))[:4]
    return design["text"]["words"]["join"].join(unit_word(design, stats, design["enemies"][r]["unit"]) for r in top)


def expand(text, design, stats) -> str:
    """더 얹는 트리거의 `{{갈래:이름}}` 을 채운다. 이름이나 유닛을 바꿔도 트리거가 따라온다."""
    Z, table, cnt = zone_names(design), balance.roles(design), counters(design, stats)
    spots = {z["spot"]: i for i, z in enumerate(design["zones"], 1)}
    mine = design.setdefault("_mine", {})

    def spare(key):
        if key not in mine:
            mine[key] = cnt["spare"][len(mine)]
        return mine[key]
    kinds = {
        "zone": {**{k.removeprefix("extra:"): v for k, v in Z.items()}, **Z}.get,
        "unit": lambda k: stats[str(table[k]["unit"])]["name"] if k in table else None,
        "name": lambda k: unit_word(design, stats, table[k]["unit"]) if k in table else None,
        "broken": lambda k: f'Switch("Switch {spots[k]}", set)' if k in spots else None,
        "standing": lambda k: f'Switch("Switch {spots[k]}", not set)' if k in spots else None,
        "counter": spare,
    }
    en = design["players"]["enemies"]
    words = {"humans": ",".join(f'"Player {p}"' for p in range(1, design["players"]["humans"] + 1)),
             "team": design["text"]["forces"][0], "enemy1": f"Player {en[0]}", "enemy2": f"Player {en[-1]}"}

    def put(m):
        kind, _, key = m.group(1).strip().partition(":")
        got = words.get(kind) if not key else kinds.get(kind, lambda _: None)(key)
        if got is None:
            raise CliError(f"더 얹는 트리거에 모르는 말이 있습니다: {m.group(0)}")
        return got
    return re.sub(r"\{\{([^{}]+)\}\}", put, text)


def extra_triggers(design, stats) -> list[str]:
    out = []
    for text in design.get("extra", {}).get("triggers", []):
        body = re.sub(r"(?m)^\s*//.*$", "", expand(text, design, stats))
        blocks = [b.strip() for b in re.split(r"(?m)^(?=\s*Trigger\s*\()", body) if b.strip()]
        if not blocks or any(not b.startswith("Trigger") for b in blocks):
            raise CliError("더 얹는 트리거는 Trigger(...){ ... } 꼴로 적어 주세요.")
        out += blocks
    return out


def objectives(design) -> str:
    base = fill(design["text"]["objectives"], trade=design["rules"]["trade"], zones=len(design["zones"]))
    return "\n".join([base, *(fill(o["text"]["objective"], **option_words(design, k)) for k, o in design.get("options", {}).items())])


def option_words(design, name) -> dict:
    """선택 항목의 글에 넣을 값"""
    o = optional.on(design, name)
    return {"unit": o["name"], "price": o["price"], "every": o["every"]} if name == "heal" else \
        {"unit": o["name"]} if name == "trap" else {}


def option_tips(design) -> list[str]:
    """처음 돈이 됐을 때 함께 띄우는 안내"""
    return [a for k, o in design.get("options", {}).items() for t in ([o["text"]["tip"]] if isinstance(o["text"]["tip"], str)
            else o["text"]["tip"]) for a in say(fill(t, **option_words(design, k)))]


def build_triggers(design, stats) -> list[str]:
    raw = lambda u: stats[str(u)]["name"]
    word = lambda u: unit_word(design, stats, u)
    tx, cnt, Z, zones = design["text"], counters(design, stats), zone_names(design), design["zones"]
    msg, me, team = tx["messages"], "Current Player", tx["forces"][0]
    n_max, enemies = design["players"]["humans"], design["players"]["enemies"]
    humans = [f"Player {p}" for p in range(1, n_max + 1)]
    boss, foes = f"Player {enemies[0]}", [f"Player {e}" for e in enemies]
    out = []
    deaths = lambda who, key, how, n: f'Deaths("{who}", "{cnt[key]}", {how}, {n})'
    mark = lambda who, key, how, n: f'Set Deaths("{who}", "{cnt[key]}", {how}, {n})'
    bring = lambda who, unit, zone, how, n: f'Bring("{who}", "{unit}", "{Z[zone]}", {how}, {n})'
    ore = lambda who, how, n: f'Set Resources("{who}", {how}, {n}, ore)'
    beep = 'Play WAV("sound\\\\Misc\\\\Button.wav", 300)'
    rate = design["exchange"]["ore"] / design["exchange"]["score"]

    # --- 시작
    first = ahead(design, "home")
    for p, h in enumerate(humans, 1):
        ties = [a for q, o in enumerate(humans, 1) if q != p
                for a in (f'Set Alliance Status("{o}", Allied Victory)', f'Run AI Script("+Vi{q - 1}")')]
        out.append(trig(h, ["Always()"], [
            f'Set Resources("{h}", Set To, 0, ore and gas)', ore(h, "Set To", design["start"]["ore"]),
            *ties, f'Set Mission Objectives("{lit(objectives(design))}")',
            f'Center View("{Z["hall"]}")', *say(msg["welcome"])]))
    # 매복은 남는 컴퓨터 자리가 갖는다. 다 잡았는지 따로 셀 수 있고, 게이트 물결의 상한에도 안 걸린다.
    trap = optional.on(design, "trap")
    guard = f"Player {optional.keeper(design)}" if trap else None
    if trap:
        out.append(trig(foes, ["Always()"], [f'Set Alliance Status("{guard}", Ally)']))
        out.append(trig(guard, ["Always()"], [f'Set Alliance Status("{f}", Ally)' for f in foes]))
    for f in foes:
        out.append(trig(f, ["Always()"], [
            *[f'Set Alliance Status("{o}", Ally)' for o in foes if o != f],
            *([mark(boss, "alive", "Set To", 6 * BEATS)] if f == boss else []),
            *[mark(f, "clock:" + z["spot"], "Set To", round(z["every"] * BEATS / 2))
              for z in zones if f"Player {z['enemy']}" == f]]))
    # 지금 있는 사람 수. 사람마다 1 을 더하고, 적이 모두 읽은 뒤 맨 끝에서 0 으로 되돌린다. 나간 사람과 빈자리는
    # 트리거가 안 돌아 저절로 빠진다. 한 박자에 P1 부터 차례로 도니 적은 늘 다 더한 값을 읽는다.
    out.append(trig(humans, ["Always()"], [mark(boss, "present", "Add", 1)], True))
    out.append(trig(humans, ["Always()"], [
        f'Leader Board Points("{lit(fill(tx["leaderboard"], **design["exchange"]))}", Kills)'], True))

    # --- 처음 유닛 고르기: 비콘에 올라가면 그 유닛으로 시작한다
    for k in design["places"]["picks"]:
        s = design["roster"][k]
        out.append(trig(humans, [bring(me, raw(design["walker"]), "pick:" + k, "At least", 1)], [
            f'Create Unit("{me}", "{raw(s["unit"])}", {int(s["pick"])}, "{Z["exit"]}")',
            f'Remove Unit("{me}", "{raw(design["walker"])}")', f'Center View("{Z["exit"]}")',
            *say([fill(t, unit=word(s["unit"]), zone=tx["zones"][first[0]]) for t in msg["chosen"]]),
            *[f'Minimap Ping("{Z[z]}")' for z in first], beep]))

    # --- 본진: 뽑은 유닛을 내보내고, 고치고, 점수를 돈으로 바꾼다
    line = [s["unit"] for s in design["roster"].values()]
    out.append(trig(humans, ["Always()"],
                    [f'Move Unit("{me}", "{raw(u)}", All, "{Z["yard"]}", "{Z["exit"]}")' for u in line], True))
    out.append(trig(humans, ["Always()"], [f'Modify Unit Hit Points("{me}", "Men", 100, 0, "{Z["home"]}")',
                                           f'Modify Unit Shield Points("{me}", "Men", 100, 0, "{Z["home"]}")'], True))
    back = bring(me, "Men", "home", "At least", 1)
    score, coin = design["exchange"]["score"], design["exchange"]["ore"]
    out.append(trig(humans, [back, f'Score("{me}", Kills, At least, {score})'], [*say(msg["cash"]), *option_tips(design)]))
    for k in (100, 20, 4, 1):
        out.append(trig(humans, [back, f'Score("{me}", Kills, At least, {score * k})'],
                        [f'Set Score("{me}", Subtract, {score * k}, Kills)', ore(me, "Add", coin * k)], True))

    # --- 영웅: 비콘에 유닛을 올리고 값을 내면 영웅으로 바뀐다. 한 번에 한 명만 가진다.
    on = bring(me, "Men", "hero", "At least", 1)
    # Exactly 0 이라야 비콘 위에서 변태하는 동안 기다린 시간이 지워진다. At most 0 은 고치를 유닛으로 센다.
    out.append(trig(humans, [bring(me, "Men", "hero", "Exactly", 0)], [mark(me, "step", "Set To", 0)], True))
    out.append(trig(humans, [on], [mark(me, "step", "Add", 1)], True))
    price = [fill(msg["hero_line"], base=word(balance.roles(design)[h["from"]]["unit"]), hero=word(h["unit"]),
                  price=h["price"]) for h in design["heroes"].values()]
    out.append(trig(humans, [on, deaths(me, "step", "Exactly", 1)],
                    say([*msg["hero_head"], *("\n".join(price[i:i + 4]) for i in range(0, len(price), 4))]), True))
    owned = {k: f'Command("{me}", "{raw(h["unit"])}", At most, 0)' for k, h in design["heroes"].items()}
    for k, h in design["heroes"].items():
        base = raw(balance.roles(design)[h["from"]]["unit"])
        out.append(trig(humans, [
            bring(me, base, "hero", "At least", 1), deaths(me, "step", "At least", 2 * BEATS),
            f'Accumulate("{me}", At least, {h["price"]}, ore)',
            *[c for o, c in owned.items() if h["from"] != "hero." + o]], [
            f'Remove Unit At Location("{me}", "{base}", 1, "{Z["hero"]}")', ore(me, "Subtract", h["price"]),
            f'Create Unit("{me}", "{raw(h["unit"])}", 1, "{Z["exit"]}")', mark(me, "step", "Set To", 0),
            *say(fill(msg["hero_made"], hero=word(h["unit"]))), beep], True))

    # --- 선택 항목: 합체 영웅. 정해진 수만큼 올라서고 돈이 있으면 그만큼만 없애고 하나를 만든다.
    merge, heal = optional.on(design, "merge"), optional.on(design, "heal")
    if merge:
        text, wait = merge["text"], round(merge.get("seconds", optional.WAIT) * BEATS)
        there = bring(me, "Men", "merge", "At least", 1)
        out.append(trig(humans, [bring(me, "Men", "merge", "Exactly", 0)], [mark(me, "fuse", "Set To", 0)], True))
        out.append(trig(humans, [there], [mark(me, "fuse", "Add", 1)], True))
        role = lambda r: balance.roles(design)[r]["unit"]
        menu = [fill(text["line"], unit=word(s["unit"]), price=s["price"], parts=text["plus"].join(
            fill(text["part"], unit=word(role(r)), n=n) for r, n in s["of"].items())) for s in merge["into"].values()]
        head = [text["head"]] if isinstance(text["head"], str) else text["head"]
        out.append(trig(humans, [there, deaths(me, "fuse", "Exactly", 1)],
                        say([*head, *("\n".join(menu[i:i + 4]) for i in range(0, len(menu), 4))]), True))
        # Create Unit 은 자리가 없거나 유닛 한도에 닿으면 아무것도 안 만든다. 그래서 먼저 만들고, 하나 늘었을 때만
        # 재료와 돈을 거둔다. 세 트리거가 한 박자 안에서 차례로 돌아 그 사이에 재료가 달아나지 못한다.
        code = optional.TRIED
        for s in merge["into"].values():
            unit = raw(s["unit"])
            for have in range(s.get("limit", 1)):
                out.append(trig(humans, [                # 재료가 더 올라와도 되게 At least 로 본다
                    *[bring(me, raw(role(r)), "merge", "At least", n) for r, n in s["of"].items()],
                    deaths(me, "fuse", "At least", wait), deaths(me, "fuse", "At most", optional.TRIED - 1),
                    f'Accumulate("{me}", At least, {s["price"]}, ore)', f'Command("{me}", "{unit}", Exactly, {have})'], [
                    f'Create Unit("{me}", "{unit}", 1, "{Z["exit"]}")', mark(me, "fuse", "Set To", code)], True))
                out.append(trig(humans, [
                    deaths(me, "fuse", "Exactly", code), f'Command("{me}", "{unit}", At least, {have + 1})'], [
                    *[f'Remove Unit At Location("{me}", "{raw(role(r))}", {n}, "{Z["merge"]}")' for r, n in s["of"].items()],
                    ore(me, "Subtract", s["price"]), mark(me, "fuse", "Set To", 0),
                    *say(fill(text["made"], unit=word(s["unit"]))), beep], True))
                code += 1
        # 못 만들었으면 아무것도 안 거두고 알려 준 뒤, 기다렸다가 다시 해 본다(2 라서 차림표는 또 안 나온다).
        out.append(trig(humans, [deaths(me, "fuse", "At least", optional.TRIED)],
                        [mark(me, "fuse", "Set To", 2), *say(text["full"])], True))

    # --- 선택 항목: 돈 내고 회복. 회복용 유닛이 나오면 지우고 부대를 낫게 한다. 다음 것은 기다린 뒤에 듣는다.
    if heal:
        text, kw = heal["text"], option_words(design, "heal")
        healer = raw(heal["unit"])
        has, none = bring(me, healer, "all", "At least", 1), bring(me, healer, "all", "At most", 0)
        out.append(trig(humans, [has, deaths(me, "mend", "At least", 2), deaths(me, "told", "Exactly", 0)],
                        [mark(me, "told", "Set To", 1), *say(fill(text["wait"], **kw))], True))
        out.append(trig(humans, [none, deaths(me, "mend", "Exactly", 1)],
                        [mark(me, "told", "Set To", 0), *say(fill(text["ready"], **kw))], True))
        out.append(trig(humans, [deaths(me, "mend", "At least", 1)], [mark(me, "mend", "Subtract", 1)], True))
        shield = any(s.get("shields") for s in balance.Model(design, stats).mine.values())
        out.append(trig(humans, [has, deaths(me, "mend", "Exactly", 0)], [
            f'Remove Unit At Location("{me}", "{healer}", 1, "{Z["all"]}")',
            f'Modify Unit Hit Points("{me}", "Men", 100, 0, "{Z["all"]}")',
            *([f'Modify Unit Shield Points("{me}", "Men", 100, 0, "{Z["all"]}")'] if shield else []),
            mark(me, "mend", "Set To", heal["every"] * BEATS), mark(me, "told", "Set To", 0),
            *say(fill(text["done"], **kw)), beep], True))

    # --- 돈 보내기
    out.append(trig(humans, [deaths(me, "rest", "At least", 1)], [mark(me, "rest", "Subtract", 1)], True))
    have = raw(design["yard"][0]["unit"])
    give = design["rules"]["trade"]
    for p, h in enumerate(humans, 1):
        others = [o for o in humans if o != h]
        if others:
            out.append(trig(others, [bring(me, "Men", f"trade:{p}", "At least", 1), deaths(me, "rest", "Exactly", 0),
                                     f'Accumulate("{me}", At least, {give}, ore)', f'Command("{h}", "{have}", At least, 1)'],
                            [ore(me, "Subtract", give), ore(h, "Add", give), mark(me, "rest", "Set To", 4 * BEATS),
                             *say(fill(msg["sent"], n=p, ore=give)), beep], True))

    def lay_trap(i, z) -> list[str]:
        """함정 건물 하나. 여느 적 건물처럼 옆에서 싸우다 저절로 때려 깨지기도 한다.

        깨면 매복이 나와 구역에 있는 우리 유닛에게 달려들고, 그 매복을 다 잡으면 모두가 큰돈을 받는다.

        게이트를 먼저 부수면 건물이 사라진다. 게이트 트리거보다 앞에 두어 함께 부서지면 깬 것으로 친다.
        """
        spot, f = z["spot"], f"Player {z['enemy']}"
        text, lure = trap["text"], trap["zones"][spot]
        what, there = raw(trap["unit"]), Z["ambush:" + spot]
        opened, gone, paid, gate = (f"Switch {k + i}" for k in (optional.OPENED, optional.GONE, optional.PAID, 0))
        kw = {"unit": trap["name"], "ore": lure["ore"], "foes": tx["words"]["join"].join(
            word(design["enemies"][r]["unit"]) for r in lure["ambush"])}
        fits = lambda t: [fill(s, **kw) for s in ([t] if isinstance(t, str) else t)]
        # 나온 박자에 바로 세지 않게 돈 주는 쪽을 앞에 둔다. 함정 둘을 함께 열었으면 매복을 모두 잡아야 둘 다 준다.
        out = [trig(f, [f'Switch("{opened}", set)', f'Command("{guard}", "Men", Exactly, 0)'],
                    [f'Set Switch("{paid}", set)', *[ore(h, "Add", lure["ore"]) for h in humans]])]
        for n in range(1, len(humans) + 1):
            out.append(trig(f, ["Elapsed Time(At least, 10)", f'Switch("{opened}", not set)', f'Switch("{gate}", not set)',
                                bring(f, what, spot, "Exactly", 0), deaths(boss, "present", "Exactly", n)], [
                f'Set Switch("{opened}", set)',
                *[f'Create Unit("{guard}", "{raw(design["enemies"][r]["unit"])}", {c}, "{there}")'
                  for r, c in balance.ambush(design, spot, n).items()],
                f'Move Location("{team}", "Men", "{Z[spot]}", "{Z["hunt"]}")',
                f'Order("{guard}", "Men", "{there}", "{Z["hunt"]}", attack)']))
        out.append(trig(f, [f'Switch("{gate}", set)', f'Switch("{opened}", not set)', bring(f, what, spot, "At least", 1)],
                        [f'Remove Unit At Location("{f}", "{what}", All, "{Z[spot]}")', f'Set Switch("{gone}", set)']))
        out.append(trig(humans, [bring(me, "Men", spot, "At least", 1), f'Switch("{opened}", not set)', f'Switch("{gone}", not set)'],
                        [*say(fits(text["near"])), f'Minimap Ping("{there}")', beep]))
        out.append(trig(humans, [f'Switch("{opened}", set)'], [*say(fits(text["open"])), beep]))
        out.append(trig(humans, [f'Switch("{paid}", set)'], [*say(fits(text["won"])), beep]))
        out.append(trig(humans, [f'Switch("{gone}", set)'], say(fits(text["gone"]))))
        return out

    # --- 구역: 사람이 들어와 있고 게이트가 서 있으면 적이 계속 나와 본진으로 온다
    for i, z in enumerate(zones, 1):
        spot, f, gate = z["spot"], f"Player {z['enemy']}", raw(design["gates"][z["gate"]]["unit"])
        clock, beats = "clock:" + spot, round(z["every"] * BEATS)
        here, up = bring(team, "Men", spot, "At least", 1), bring(f, gate, spot, "At least", 1)
        out.append(trig(f, [here, up, deaths(f, clock, "At most", beats)], [mark(f, clock, "Add", 1)], True))
        if trap and spot in trap["zones"]:
            out += lay_trap(i, z)
        for n in range(1, n_max + 1):
            comes = balance.wave(design, z, n)
            out.append(trig(f, [here, up, deaths(f, clock, "At least", beats), deaths(boss, "present", "Exactly", n),
                                bring(f, "Men", spot, "At most", z["limit"] + sum(z["guards"].values()))], [
                mark(f, clock, "Set To", 0),
                *[f'Create Unit("{f}", "{raw(design["enemies"][r]["unit"])}", {c}, "{Z["spawn:" + spot]}")'
                  for r, c in comes.items()],
                f'Order("{f}", "Men", "{Z["spawn:" + spot]}", "{Z["home"]}", attack)'], True))
        out.append(trig(f, ["Elapsed Time(At least, 10)", f'Switch("Switch {i}", not set)',
                            bring(f, gate, spot, "Exactly", 0)],
                        [f'Set Switch("Switch {i}", set)',
                         *[f'Set Score("{h}", Add, {z["reward"]}, Kills)' for h in humans if z["reward"]]]))
        nxt = ahead(design, spot)
        told = msg["gate_down"] if z["reward"] else msg["gate_down_last"]
        out.append(trig(humans, [f'Switch("Switch {i}", set)'], [
            *say([fill(t, zone=tx["zones"][spot], ore=round(z["reward"] * rate)) for t in told]),
            *[a for s in nxt for a in say(fill(msg["next"], zone=tx["zones"][s], foes=foe_words(
                design, stats, next(x for x in zones if x["spot"] == s))))],
            *[f'Minimap Ping("{Z[s]}")' for s in nxt], beep]))
    out.append(trig(humans, [bring(me, "Men", first[0], "At least", 1)], say(msg["farm"])))

    # --- 승리와 패배
    every = [f'Switch("Switch {i}", set)' for i in range(1, len(zones) + 1)]
    out.append(trig(humans, every, say(msg["sweep"])))
    out.append(trig(humans, ["Elapsed Time(At least, 10)", *[f'Command("{f}", "Any unit", Exactly, 0)' for f in [*foes, *([guard] if trap else [])]]],
                    [*say(msg["victory"]), "Victory()"]))
    # 우리 편 유닛이 하나라도 있으면(깨어나는 중인 알도) 살아 있는 것이다. 6초 동안 없으면 진다.
    # 사람 쪽에서 세므로 빈자리에 남은 시민은 안 센다.
    out.append(trig(boss, [deaths(boss, "alive", "At least", 1)], [mark(boss, "alive", "Subtract", 1)], True))
    # At least 와 Exactly 는 다 만들어진 유닛만 센다. 알과 고치는 그 이름으로 적어도 0 으로 나온다.
    # 만들어지는 중인 것까지 세는 것은 At most 뿐이라, 종류마다 At most 0 인지 보고 하나라도 아니면 산 것이다.
    body = living(design)
    parts = [body[i:i + 15] for i in range(0, len(body), 15)]
    out.append(trig(humans, ["Always()"], [mark(me, "gone", "Set To", 0)], True))
    for part in parts:
        out.append(trig(humans, [f'Command("{me}", "{raw(u)}", At most, 0)' for u in part],
                        [mark(me, "gone", "Add", 1)], True))
    out.append(trig(humans, [deaths(me, "gone", "At most", len(parts) - 1)],
                    [mark(boss, "alive", "Set To", 6 * BEATS)], True))
    out.append(trig(boss, ["Elapsed Time(At least, 10)", deaths(boss, "alive", "Exactly", 0)],
                    [f'Set Switch("Switch {LOST}", set)']))
    out.append(trig(humans, [f'Switch("Switch {LOST}", set)'], [*say(msg["defeat"]), "Defeat()"]))
    out += extra_triggers(design, stats)
    out.append(trig(f"Player {max(enemies)}", ["Always()"], [mark(boss, "present", "Set To", 0)], True))
    # 기다리는 동작이 든 트리거는 적 쪽에만, 맨 뒤에 둔다.
    out += scmap.hyper_triggers(boss)
    return out


# ------------------------------------------------------------------ 조립

def repack(cli, change):
    """CHK 를 꺼내 `change(섹션목록)` 으로 고치고 다시 싼다."""
    raw, packed = cli.path + ".chk", cli.path + ".pack.scx"
    try:
        cli.run("chk", cli.path, raw)
        with open(raw, "rb") as f:
            sections = chk_read(f.read())
        change(sections)
        with open(raw, "wb") as f:
            f.write(chk_write(sections))
        cli.run("roundtrip", raw, packed)
        os.replace(packed, cli.path)
    finally:
        for p in (raw, packed):
            if os.path.exists(p):
                os.unlink(p)


def build(out: str, design: dict, stats: dict, install=None, quiet=False, check=True) -> dict:
    """맵을 만든다. 설계 검사를 통과하고 끝까지 성공했을 때만 `out` 을 바꾼다."""
    import quality
    design["_raw"] = {k: stats[str(s["unit"])]["name"] for k, s in design["roster"].items()}
    faults, fit = quality.design_faults(design, stats), False
    if not faults and check:
        fit = True
        faults = quality.play_faults(design, stats, None if quiet else print)
    if faults:
        raise CliError("설계가 기준에 못 미쳐 맵을 만들지 않았습니다.\n  - " + "\n  - ".join(faults) + (
            "\n\n수치만 어긋났으면 python3 tune.py 설계.json 새설계.json 이 맞춰 줍니다." if fit else ""))
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as box:
        got = _build(os.path.join(box, "map" + (os.path.splitext(out)[1] or ".scx")), design, stats, install, quiet)
        moved = spawn_spots.nudge(got["cli"].path)     # 벽 그림이 만들 때마다 달라 유닛 나오는 자리가 걸릴 수 있다
        os.replace(got["cli"].path, out)
    got["cli"].path = out
    if not quiet:
        print("".join(f"  {line}\n" for line in moved) + f"  → {out}")
    return got


def _build(out, design, stats, install, quiet) -> dict:
    tell = (lambda *a: None) if quiet else print
    w, h, ts = design["map"]["width"], design["map"]["height"], design["map"]["tileset"]
    tx, pl = design["text"], design["players"]
    for line in design["_notes"]:
        tell("  유닛 바꿈", line)
    # 같은 설계라도 가장자리 모양에 따라 샐 수 있다. 새는 자리만 고쳐 다시 그린다.
    faults, decor = [], 0
    for turn in range(TRIES):
        if os.path.exists(out):
            os.unlink(out)
        cli = scmap.new_map(out, w, h, ts, terrain=design["terrain"]["kinds"]["base"], melee=False, install=install)
        terrain.paint(cli, design)
        terrain.settle_variants(cli, design)
        for last in (False, True):
            grid = scmap.walk_grid(cli, ts, 0, 0, w, h)
            faults = terrain.route_faults(grid, design)
            if faults or last:
                break
            decor = terrain.decorate(cli, design, terrain.keep_clear(design))
        if not faults:
            break
        terrain.mend(grid, design, faults)
    else:
        raise CliError(f"지형을 {TRIES}번 고쳐 그려도 길이 설계와 다릅니다. 샛길이면 그 두 자리나 길을 더 떼어 놓고, "
                       "끊겼으면 half 를 키우거나 길을 덜 꺾으세요. terrain.seed 를 바꿔도 됩니다.\n  - "
                       + "\n  - ".join(terrain.fault_words(faults)[:4]))
    cli._tile_grid = None
    tell(f"  지형 {w}x{h}, 장식 {decor}개, 길 검사 통과({turn}번 고침)")

    scmap.setup_usemap_players(cli, pl["humans"], pl["enemies"], race=pl["race"], computer_race=pl["enemy_races"][0])
    for e, race in zip(pl["enemies"], pl["enemy_races"]):
        cli.edit("player", "set", out, str(e), "--race", race, "--slot", "computer", "--force", "2")
    if optional.on(design, "trap"):
        cli.edit("player", "set", out, str(optional.keeper(design)), "--race", pl["enemy_races"][0], "--slot", "computer", "--force", "2")
    for i in range(1, 5):
        cli.edit("force", "set", out, str(i), "--name", tx["forces"][i - 1] if i <= 2 else " ")
    cli.set_map_name(tx["title"], tx["description"])

    board, zones = furnish(cli, design, stats)
    names = zone_names(design)
    for z, (l, t, r, b) in zones.items():
        cli.edit("location", "add", out, str(l), str(t), str(r), str(b), "--name", names[z])

    def change(sections):
        for sec in sections:
            if bytes(sec[0]) == b"UNIT":
                rows = []
                for i, (u, o, x, y, inv, *more) in enumerate(board.items, 1):
                    row = bytearray(unit_record(i, x, y, u, o, stats[str(u)], inv))
                    if more:
                        row[17] = more[0]             # 체력 %
                    if len(more) > 1:                 # 미네랄에 남은 양
                        struct.pack_into("<H", row, 14, 19)
                        struct.pack_into("<I", row, 20, more[1])
                    rows.append(bytes(row))
                sec[1] = bytearray(b"".join(rows))
        write_stats(sections, design, stats)
    repack(cli, change)
    used = {s["unit"] for s in balance.roles(design).values()} | {design["walker"]}
    if optional.on(design, "heal"):
        used.add(optional.on(design, "heal")["unit"])
    for u in sorted(used):
        cli.edit("unitdef", "set", cli.path, str(u), "--name", unit_word(design, stats, u))
    for key, name in (("pick", tx["places"]["pick_pad"]), ("hero", tx["places"]["hero"]),
                      ("trade", tx["places"]["trade_pad"])):
        cli.edit("unitdef", "set", cli.path, str(design["markers"][key]), "--name", name)
    if optional.on(design, "merge"):
        cli.edit("unitdef", "set", cli.path, str(design["markers"]["merge"]), "--name", optional.on(design, "merge")["name"])
    blocks = build_triggers(design, stats)
    cli.apply_triggers(scmap.TRIGGER_SEP.join(blocks))
    cli.apply_briefing(scmap.briefing_text([lit(t) for t in tx["briefing"]], lit(re.sub(r"<[0-9A-Fa-f]{1,2}>", "", objectives(design))),
                                             hold_ms=8000))     # 브리핑 화면은 색이 달라 색을 뺀다
    tell(f"  유닛 {len(board.items)}, 로케이션 {len(zones) + 1}, 트리거 {len(blocks)}")
    return {"cli": cli, "board": board, "zones": zones, "triggers": blocks, "stats": stats}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="골라 키우기의 골격. 설계 파일을 받아 맵을 만든다")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--design", help="맵 하나의 설계(JSON)")
    ap.add_argument("--check", action="store_true", help="맵은 만들지 않고 설계만 잰다")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛=보일이름",
                    help="역할은 roster·enemies 의 이름, 영웅은 hero.이름, 게이트는 gate.이름")
    ap.add_argument("--players", type=int, help="사람 수 1~5")
    ap.add_argument("--seed", type=int, help="지형 가장자리와 장식, 적 자리를 바꾼다. 구도는 설계에서 바꾼다")
    ap.add_argument("--extra", action="append", default=[], metavar="JSON", help="설계 위에 더 얹을 것")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="TXT", help="더 얹을 트리거")
    ap.add_argument("--install", help="StarCraft 폴더. 없으면 SC_INSTALL")
    ap.add_argument("--force", action="store_true", help="이미 있는 파일을 덮어쓴다")
    a = ap.parse_args(argv)
    if not a.design or not (a.out or a.check):
        print(TODO, file=sys.stderr)
        return 2
    if a.out and os.path.exists(a.out) and not a.force and not a.check:
        print(f"이미 있습니다: {a.out}  덮어쓰려면 --force", file=sys.stderr)
        return 1
    try:
        stats = load_stats(a.install)
        design = prepare(a.design, stats, a.extra, a.extra_triggers, a.unit, a.seed, a.players)
        if a.check:
            import quality
            design["_raw"] = {k: stats[str(s["unit"])]["name"] for k, s in design["roster"].items()}
            faults = quality.design_faults(design, stats) or quality.play_faults(design, stats, print)
            print("\n".join(["고칠 것:", *("  - " + f for f in faults),
                             "수치만 어긋났으면 python3 tune.py 설계.json 새설계.json 이 맞춰 줍니다."]) if faults else "설계 검사 통과")
            return 1 if faults else 0
        build(a.out, design, stats, a.install)
    except CliError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
