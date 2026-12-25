#!/usr/bin/env python3
"""골라 키우기: 부대 하나를 골라 키우면서 적 진영을 모두 무너뜨리는 1~4인 맵.

    python3 recipe.py out.scx
    python3 recipe.py out.scx --theme my-theme.json --unit foot.base="Terran SCV"

글은 data/theme.json, 지형·수치·배치는 data/design.json 에 있다. 유닛은 모두
역할(`foot.base`, `swarm` 같은 이름)로 부르므로 역할의 유닛을 바꾸면 배치,
트리거, 능력치, 이름이 함께 바뀐다. 자세한 것은 NOTES.md.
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
import scmap     # noqa: E402
import terrain   # noqa: E402
from scmap import CliError  # noqa: E402

TILE = 32
NEUTRAL = 12
NO_WEAPON = 130
TIERS = ("base", "veteran", "hero")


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


# 테마에서 이름을 마음대로 늘릴 수 있는 칸. 나머지는 정해진 칸만 받아 오타를 잡는다.
OPEN = {"units", "unit_names", "lineages", "enemies", "camps", "cores", "shop"}


def merge(base, over, path=""):
    """테마 덮어쓰기. 적지 않은 칸은 기본 테마를 그대로 쓴다."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            if k not in base and path.split(".")[0] not in OPEN and k not in OPEN:
                raise CliError(f"테마에 없는 칸입니다: {k}")
            out[k] = merge(base[k], v, path + k + ".") if k in base and k != "units" else v
        return out
    if type(base) is not type(over):
        raise CliError(f"테마 값의 꼴이 다릅니다: {over!r}")
    if isinstance(base, list) and len(base) != len(over) and base and isinstance(base[0], str) \
            and len(over) == 0:
        raise CliError("빈 목록은 쓸 수 없습니다.")
    return over


# ---------------------------------------------------------------- 더 얹기

_KEYS = {"camps": "spot", "shop": "id", "roads": "between"}


def grow(base, over, key=""):
    """설계에 더 얹는다. 사전은 합치고, 진영·상점·길 목록은 같은 것이면 바꾸고 아니면 덧붙인다."""
    if isinstance(base, dict) and isinstance(over, dict):
        return {**base, **{k: grow(base[k], v, k) if k in base else v for k, v in over.items()}}
    if isinstance(base, list) and isinstance(over, list) and key in _KEYS:
        by = _KEYS[key]
        if any(by not in x for x in over):
            raise CliError(f"{key} 에 더하는 줄마다 {by} 가 있어야 합니다.")
        fresh = {str(x[by]): x for x in over}
        return [fresh.pop(str(x[by]), x) for x in base] + list(fresh.values())
    return over


def add_extra(design, theme, extra: dict):
    """`--extra` 파일 하나를 설계와 테마에 합친다."""
    unknown = set(extra) - {"design", "theme", "locations", "units", "triggers"}
    if unknown:
        raise CliError(f"--extra 에 쓸 수 없는 칸입니다: {', '.join(sorted(unknown))}")
    known = {c["spot"] for c in design["camps"]} - set(design.get("added", ()))
    more = design.setdefault("extra", {"locations": {}, "units": [], "triggers": []})
    design = grow(design, extra.get("design", {}))
    design["added"] = [c["spot"] for c in design["camps"] if c["spot"] not in known]
    design["extra"] = {"locations": {**more["locations"], **extra.get("locations", {})},
                       "units": more["units"] + extra.get("units", []),
                       "triggers": more["triggers"] + extra.get("triggers", [])}
    return design, merge(theme, extra.get("theme", {}))


def check_lists(design, theme):
    """설계의 목록과 테마의 이름이 서로 맞는지 본다. 하나만 더하고 잊는 실수를 여기서 잡는다."""
    spots = design["terrain"]["clearings"]
    for what, have, words in (("부대", design["lineages"], theme["lineages"]),
                              ("진영", [c["spot"] for c in design["camps"]], theme["camps"]),
                              ("상점", [s["id"] for s in design["shop"]], theme["shop"])):
        for k in have:
            if k not in words:
                raise CliError(f"{what} '{k}' 의 이름이 테마에 없습니다. theme 에도 한 줄 더해 주세요.")
        for k in words:
            if k not in have:
                raise CliError(f"테마에만 있는 {what}입니다: {k}")
    for role in theme["enemies"]:
        if role not in design["enemies"]:
            raise CliError(f"테마에만 있는 적입니다: {role}")
    joined = {s for r in design["terrain"]["roads"] for s in r["between"]}
    for c in design["camps"]:
        if c["spot"] not in spots or c["spot"] not in joined:
            raise CliError(f"진영 '{c['spot']}' 의 자리(terrain.clearings)나 길(terrain.roads)이 없습니다.")
        for role in c["garrison"]:
            if role not in design["enemies"]:
                raise CliError(f"진영 '{c['spot']}' 의 적 '{role}' 이 enemies 에 없습니다.")
        bad = set(c["reward"]) - {"ore", "medals", "units"} | set(c["reward"].get("units", {})) - set(TIERS)
        if bad:
            raise CliError(f"진영 '{c['spot']}' 보상에 쓸 수 없는 칸입니다: {', '.join(sorted(bad))}")
    if len(design["camps"]) > 14:
        raise CliError("진영은 14곳까지입니다. 승리 트리거 하나에 조건이 16개까지 들어갑니다.")
    for s in design["shop"]:
        if ("tier" in s) == bool(s.get("heal")) or s.get("tier", "base") not in TIERS:
            raise CliError(f"상점 '{s['id']}' 에는 tier(base, veteran, hero)나 heal 가운데 하나를 적어 주세요.")


# ---------------------------------------------------------------- 유닛 역할

SELF_MADE = {83: "스캐럽을 채워야 쏜다", 81: "스캐럽을 채워야 쏜다", 82: "인터셉터를 채워야 싸운다",
             72: "인터셉터를 채워야 싸운다", 40: "태어나서 얼마 뒤 저절로 죽는다",
             35: "싸우지 않는다", 13: "한 번 터지고 사라진다", 50: "한 번 터지고 사라진다",
             103: "땅에 숨어야만 쏘는데 이 맵은 버로우를 막는다",
             30: "모드를 바꾸면 다른 종류가 되어 능력치가 풀린다",
             25: "모드를 바꾸면 다른 종류가 되어 능력치가 풀린다"}


# 건물 없이 유닛이 바로 쓰는 기술과 쓰는 유닛. open_tech 에 적은 것만 연구된 채로 열린다.
# 0 스팀팩, 1 락다운, 3 마인, 10 클로킹, 15 컨슘, 17 인스네어, 19 스톰
TECH_USERS = {0: {0, 10, 20, 32}, 1: {1, 16, 99, 100, 104}, 3: {2, 19},
              10: {1, 16, 51, 99, 100, 104}, 15: {51, 104}, 17: {51}, 19: {51, 79}}


def role_table(design: dict) -> dict:
    """역할 이름 → 수치 칸. 여기 있는 `unit` 을 바꾸면 맵 전체가 따라온다."""
    out = {}
    for k, line in design["lineages"].items():
        for t in TIERS:
            out[f"{k}.{t}"] = line["tiers"][t]
    out.update(design["enemies"])
    return out


def unit_word(design, theme, stats, role) -> str:
    """화면에 보일 유닛 이름. 역할에 붙인 이름이 있으면 그것, 없으면 유닛 이름표에서 찾는다."""
    line, _, tier = role.partition(".")
    own = theme["lineages"][line].get(tier) if tier else theme["enemies"].get(role)
    raw = stats[str(role_table(design)[role]["unit"])]["name"]
    if not own and raw not in theme["unit_names"]:
        raise CliError(f"{raw} 의 이름이 테마의 unit_names 에 없습니다. 화면에 보일 이름을 적어 주세요.")
    return own or theme["unit_names"][raw]


def cast_units(design: dict, stats: dict, wanted: dict[str, str]) -> list[str]:
    """역할의 유닛을 바꾸고, 바뀐 유닛에 맞춰 수치를 다시 맞춘다.

    사거리와 공격 간격은 맵이 못 바꾼다. 그래서 새 유닛이 느리게 때리면 한 방을
    올리고 빠르게 때리면 내려, 초당 피해가 원래 역할과 같게 한다. 방패가 없는
    유닛이면 방패 몫을 체력에 더한다.
    """
    roles = role_table(design)
    by_name = {}
    for k, row in stats.items():
        by_name.setdefault(row["name"].lower(), int(k))
    notes = []
    for role, want in wanted.items():
        if role not in roles:
            raise CliError(f"'{role}' 이라는 역할은 없습니다. 쓸 수 있는 역할: {', '.join(roles)}")
        num = int(want) if str(want).isdigit() else by_name.get(str(want).lower())
        if num is None or str(num) not in stats:
            raise CliError(f"'{want}' 이라는 유닛을 찾지 못했습니다. `splash-cli unit types` 로 이름을 확인하세요.")
        row, spec = stats[str(num)], roles[role]
        why = None
        gun = balance.facts(stats, num)
        building = bool(row["staredit_group"] & 0x10) or row["speed"] == 0
        if num in SELF_MADE:
            why = SELF_MADE[num]
        elif row["name"] in scmap.CRASHING_UNITS or not (row["staredit_avail"] & 1) or row["invincible"]:
            why = "맵에 놓을 수 없거나 게임이 튕기는 유닛이다"
        elif gun["weapon"] == NO_WEAPON:
            why = "땅에 있는 적을 때리지 못한다"
        elif row["flyer"]:
            why = "절벽과 용암을 날아 넘어 진영 순서를 건너뛰고, 근접 유닛이 때리지 못한다"
        elif row["permanent_cloak"]:
            why = "늘 은폐해 있어 탐지기가 없는 이 맵에서는 아무도 때리지 못한다"
        elif role == "tower" and not building:
            why = "이 역할은 건물이어야 한다"
        elif role != "tower" and building:
            why = "이 역할은 움직이는 유닛이어야 한다"
        elif num == 162:
            why = "동력이 없어 쏘지 못한다"
        if why:
            raise CliError(f"{role} 에 {row['name']} 은 쓸 수 없습니다: {why}.")
        old = balance.facts(stats, spec["unit"])
        if num == spec["unit"]:
            continue
        rate = (old["hits"] / old["cooldown"]) / (gun["hits"] / gun["cooldown"])
        spec["damage"] = max(1, round(spec["damage"] * rate))
        if not row["shields"] and spec["shields"]:
            spec["hp"] += spec["shields"]
            spec["shields"] = 0
        notes.append(f"{role}: {stats[str(spec['unit'])]['name']} → {row['name']} "
                     f"(한 방 {spec['damage']}, 체력 {spec['hp']}, 방패 {spec['shields']})")
        spec["unit"] = num
    seen, guns = {}, {}
    fixed = {**{f"core:{k}": v for k, v in design["cores"].items()}}
    for role, spec in [*roles.items(), *fixed.items()]:
        u = spec["unit"]
        if u in seen:
            raise CliError(f"{role} 과 {seen[u]} 이 같은 유닛({stats[str(u)]['name']})입니다. "
                           f"능력치와 이름은 유닛 종류마다 하나뿐이라 역할마다 다른 유닛이어야 합니다.")
        seen[u] = role
        gun = balance.facts(stats, u)["weapon"]
        if gun != NO_WEAPON:
            if gun in guns:
                raise CliError(f"{role} 과 {guns[gun]} 은 무기를 함께 씁니다. 피해를 따로 정할 수 없습니다.")
            guns[gun] = role
    return notes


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


def write_stats(sections, design, stats):
    """UNIx 의 체력·방패·방어·피해와 PTEx(기술)를 적는다."""
    box = dict((bytes(n), b) for n, b in sections)
    ux = box[b"UNIx"]
    hp, sh, ar = 228, 228 + 228 * 4, 228 + 228 * 6
    dmg = 228 + 228 * 4 + 228 * 2 + 228 + 228 * 2 * 4
    bonus = dmg + 130 * 2
    for row in stats.values():              # 아무도 안 쓰는 무기도 원래 값으로
        for gun, d, b in ((row["ground_weapon"], row["ground_damage"], row["ground_bonus"]),
                          (row["air_weapon"], row["air_damage"], row["air_bonus"])):
            if gun < 130:
                struct.pack_into("<H", ux, dmg + gun * 2, d)
                struct.pack_into("<H", ux, bonus + gun * 2, b)
    ar_end = ar + 228                       # 뒤로 생산 시간, 미네랄, 가스가 이어진다
    for k, row in stats.items():
        for i, v in enumerate((row["build_time"], row["minerals"], row["gas"])):
            struct.pack_into("<H", ux, ar_end + 228 * 2 * i + int(k) * 2, min(v, 65535))
    everything = [*role_table(design).values(), *design["cores"].values()]
    scale = design["rules"]["enemy_hp_percent"] / 100
    foes = {id(s) for s in design["enemies"].values()}
    for s in everything:
        u, k = s["unit"], scale if id(s) in foes else 1
        ux[u] = 0
        struct.pack_into("<I", ux, hp + u * 4, max(1, round(s["hp"] * k)) * 256)
        struct.pack_into("<H", ux, sh + u * 2, round(s["shields"] * k))
        ux[ar + u] = s["armor"]
        gun = balance.facts(stats, u)["weapon"]
        if gun != NO_WEAPON:
            struct.pack_into("<H", ux, dmg + gun * 2, s["damage"])
    # 버튼은 모두 막고 open_tech 에 적은 것만 연다. 시즈 모드, 지뢰, 은폐, 버로우가
    # 있으면 정한 능력치와 다른 유닛이 나오거나 적이 때릴 수 없게 된다. 생산을 막아도
    # Create Unit 은 된다(그렇게 만든 실제 맵 13장을 확인했다).
    for name in (b"PTEx", b"PUPx", b"PUNI"):
        box[name][:] = bytes(len(box[name]))
    px = box[b"PTEx"]
    mine = {s["unit"] for line in design["lineages"].values() for s in line["tiers"].values()}
    for tech in design["open_tech"]:
        if tech not in TECH_USERS:
            raise CliError(f"open_tech 에 쓸 수 있는 번호: {', '.join(map(str, TECH_USERS))} (지금 {tech})")
        if not mine & TECH_USERS[tech]:         # 쓸 유닛이 없으면 버튼도 없다
            continue
        for p in range(design["players"]["humans"]):
            px[p * 44 + tech] = px[528 + p * 44 + tech] = 1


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


def furnish(cli, design, stats, unit_no) -> tuple[Board, dict]:
    """발판·표지·전령·적을 모두 놓는다. 돌려주는 것은 로케이션 상자(픽셀)."""
    spots, spec, mark = design["terrain"]["clearings"], design["places"], design["markers"]
    humans, foe = design["players"]["humans"], design["players"]["enemy"]
    board = Board(cli, design, design["terrain"]["seed"] * 101 + 7)
    zones = {"all": (0, 0, board.w * TILE, board.h * TILE)}

    def around(name):
        s = spots[name]
        rx, ry = (s["r"] + 1) * s.get("stretch", 1), s["r"] + 1
        return (max(0, int((s["x"] - rx) * TILE)), max(0, int((s["y"] - ry) * TILE)),
                min(board.w * TILE, int((s["x"] + rx) * TILE)),
                min(board.h * TILE, int((s["y"] + ry) * TILE)))
    for name in spots:
        zones[name] = around(name)
    # 부대 고르는 방: 발판 하나에 세 단계 유닛을 나란히 세워 둔다.
    pad = unit_no[mark["choice_pad"]]
    pw, ph = building_size(stats, pad)
    dx, dy = spec["choice_show"]
    row = terrain.pad_spots(design, "choice_row", len(design["lineages"]))
    side = min(44, (row[1][0] - row[0][0]) * TILE / 3) if len(row) > 1 else 44
    for (x, y), (k, line) in zip(row, design["lineages"].items()):
        px, py = place_building(board, stats, pad, NEUTRAL, x, y, 2)
        zones[f"pick:{k}"] = (px - pw * 16, py - ph * 16, px + pw * 16, py + ph * 16)
        for i, t in enumerate(TIERS):
            u = line["tiers"][t]["unit"]
            half = body_half(stats, u)
            for down in range(0, 40, 4):         # 벽에 걸치면 발판 쪽으로 내린다
                ux, uy = px + (i - 1) * side, py + dy * TILE + down
                if board.clear(ux, uy, half, half) and board.free(ux, uy, half, half, 0):
                    board.put(u, NEUTRAL, ux, uy, half, half, True)
                    break
            else:
                raise CliError(f"{k} 의 {t} 을 전시할 자리가 없습니다.")
    for p, (x, y) in enumerate(spec["messengers"][:humans], 1):
        px, py = x * TILE + 16, y * TILE + 16
        board.put(unit_no["Start Location"], p, px, py, 0, 0, solid=False)
        board.put(unit_no[design["messenger"]], p, px, py, 10, 10)
    # 모집소
    for item, (x, y) in zip(design["shop"], terrain.pad_spots(design, "shop_row", len(design["shop"]))):
        u = unit_no[item.get("pad", "Zerg Flag Beacon")]
        px, py = place_building(board, stats, u, NEUTRAL, x, y, 2)
        tw, th = building_size(stats, u)
        zones["shop:" + item["id"]] = (px - tw * 16, py - th * 16, px + tw * 16, py + th * 16)
        board.put(unit_no[item.get("show", "Uraj Crystal")], NEUTRAL, px, py + spec["shop_show"][1] * TILE,
                  12, 12, True)
    dx, dy = spec["shop_door"]
    zones["door"] = ((dx - 3) * TILE, (dy - 1) * TILE, (dx + 3) * TILE, (dy + 1) * TILE)
    b = spots["base"]
    rw, rh = spec["rally"]
    zones["rally"] = tuple(int(v * TILE) for v in (b["x"] - rw / 2, b["y"] - rh / 2,
                                                   b["x"] + rw / 2, b["y"] + rh / 2))
    # 적 진영: 심장 하나, 그 둘레에 수비대.
    flag = unit_no[mark["rally"]]
    fw, fh = building_size(stats, flag)
    for camp in design["camps"]:
        s = spots[camp["spot"]]
        kind = "fort" if camp["spot"] == "fort" else "camp"
        place_building(board, stats, design["cores"][kind]["unit"], foe, s["x"], s["y"] - 2)
        fx, fy = place_building(board, stats, flag, NEUTRAL, s["x"], s["y"] + 3)
        zones["flag:" + camp["spot"]] = (fx - fw * 16, fy - fh * 16, fx + fw * 16, fy + fh * 16)
        for role, n in camp["garrison"].items():
            u = design["enemies"][role]["unit"]
            for i in range(n):
                if role == "tower":
                    # 지을 수 없는 바닥(돌밭)이면 방향을 바꿔 가며 찾는다.
                    turn = board.rng.uniform(0, 2 * math.pi)
                    for step in range(36):
                        a = turn + step * math.pi / 6
                        far = (.55, .7, .4)[step // 12]
                        try:
                            place_building(board, stats, u, foe,
                                           s["x"] + math.cos(a) * s["r"] * far * s.get("stretch", 1),
                                           s["y"] + math.sin(a) * s["r"] * far, 2)
                            break
                        except CliError:
                            if step == 35:
                                raise
                    continue
                half = body_half(stats, u)
                for attempt in range(600):
                    a = board.rng.uniform(0, 2 * math.pi)
                    far = board.rng.uniform(.25, .72 if attempt < 300 else .95)
                    x = (s["x"] + math.cos(a) * far * s["r"] * s.get("stretch", 1)) * TILE
                    y = (s["y"] + math.sin(a) * far * s["r"]) * TILE
                    if board.clear(x, y, half, half) and board.free(x, y, half, half):
                        board.put(u, foe, x, y, half, half)
                        break
                else:
                    raise CliError(f"{camp['spot']} 에 {role} 을 다 놓지 못했습니다.")
    board.put(unit_no["Start Location"], foe, spots["fort"]["x"] * TILE + 16,
              (spots["fort"]["y"] + 6) * TILE, 0, 0, solid=False)
    furnish_extra(board, zones, design, stats, unit_no)
    return board, zones


def furnish_extra(board, zones, design, stats, unit_no):
    """`--extra` 로 받은 로케이션과 유닛을 놓는다. 자리는 `at` 빈터에서 dx, dy 타일 떨어진 곳이다."""
    spots, extra = design["terrain"]["clearings"], design.get("extra", {})

    def spot(row):
        if "at" in row:
            if row["at"] not in spots:
                raise CliError(f"'{row['at']}' 이라는 자리가 없습니다. 쓸 수 있는 자리: {', '.join(spots)}")
            s = spots[row["at"]]
            return s["x"] + row.get("dx", 0), s["y"] + row.get("dy", 0)
        return row["x"], row["y"]
    for name, row in extra.get("locations", {}).items():
        x, y = spot(row)
        w, h = row.get("size", [4, 4])
        zones["extra:" + name] = (int((x - w / 2) * TILE), int((y - h / 2) * TILE),
                                  int((x + w / 2) * TILE), int((y + h / 2) * TILE))
    owners = {"enemy": design["players"]["enemy"], "neutral": NEUTRAL}
    for row in extra.get("units", []):
        x, y = spot(row)
        u, who = unit_no.get(row["unit"]), owners.get(row.get("owner", "neutral"), row.get("owner"))
        if u is None or not isinstance(who, int):
            raise CliError(f"더할 유닛을 알 수 없습니다: {row}")
        for _ in range(row.get("count", 1)):
            if stats[str(u)]["staredit_group"] & 0x10 or stats[str(u)]["place_w"] > 1:
                place_building(board, stats, u, who, x, y, 6, row.get("invincible", False))
                continue
            half = body_half(stats, u)
            for step in range(400):                   # 가까운 곳부터 나선으로 찾는다
                far, a = step * .5, step * 2.4
                px, py = x * TILE + far * math.cos(a), y * TILE + far * math.sin(a)
                if board.clear(px, py, half, half) and board.free(px, py, half, half):
                    board.put(u, who, px, py, half, half, row.get("invincible", False))
                    break
            else:
                raise CliError(f"{row['unit']} 을 더 놓을 자리가 없습니다: ({x}, {y}) 근처")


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


def zone_names(design, theme) -> dict:
    """로케이션 이름. 트리거는 이 이름으로 자리를 부른다."""
    pl, out = theme["places"], {"all": theme["places"]["all"]}
    for z in ("hall", "shop", "base", "rally"):
        out[z] = pl[z]
    out["door"] = pl["shop_door"]
    for no, k in enumerate(design["lineages"], 1):
        out["pick:" + k] = f"{pl['choice_pad']} {no}"
    for s in design["shop"]:
        out["shop:" + s["id"]] = theme["shop"][s["id"]]
    for c in design["camps"]:
        out[c["spot"]] = theme["camps"][c["spot"]]
        out["flag:" + c["spot"]] = fill(pl["flag"], camp=theme["camps"][c["spot"]])
    for n in design.get("extra", {}).get("locations", {}):
        out["extra:" + n] = n
    if len(set(out.values())) != len(out):
        raise CliError("장소 이름이 겹칩니다. 테마의 camps 와 places 를 서로 다르게 적어 주세요.")
    return out


def threat(design, stats, camp) -> str | None:
    """그 진영에서 가장 조심할 점. 유닛을 바꿔도 맞도록 이름이 아니라 능력치에서 고른다."""
    most, role = max((n * (design["enemies"][r]["hp"] + design["enemies"][r]["shields"]), r)
                     for r, n in camp["garrison"].items())
    s, f = design["enemies"][role], balance.facts(stats, design["enemies"][role]["unit"])
    if camp["garrison"][role] >= 12 and s["hp"] + s["shields"] <= 80:
        return "horde"
    if f["kind"] == 2:
        return "flame"
    if f["kind"] == 1:
        return "shell"
    return "armor" if s["armor"] >= 3 else None


def scout(design, theme, stats, spot) -> list[str]:
    """치기 전에 보여 줄 글: 누가 있고, 무엇을 주고, 무엇을 조심할지."""
    camp = next(c for c in design["camps"] if c["spot"] == spot)
    foes = sorted(camp["garrison"], key=lambda r: -camp["garrison"][r] * (
        design["enemies"][r]["hp"] + design["enemies"][r]["shields"]))
    if "boss" in foes:                             # 보스가 있으면 먼저 알린다
        foes.sort(key=lambda r: r != "boss")
    msg, words = theme["messages"], theme["words"]
    out = [fill(msg["last" if spot == "fort" else "next"], camp=theme["camps"][spot], prize=prize(theme, camp),
                foes=words["join"].join(unit_word(design, theme, stats, r) for r in foes))]
    risk = threat(design, stats, camp)
    return out + ([fill(msg["tip"], tip=theme["tips"][risk])] if risk and spot != "fort" else [])


def prize(theme, camp) -> str:
    words, gift = theme["words"], camp["reward"]
    parts = [fill(words[k], n=gift[k]) for k in ("ore", "medals") if gift.get(k)]
    parts += [fill(words[t], n=n) for t, n in gift.get("units", {}).items()]
    return words["join"].join(parts) or words["none"]


def expand(text, design, theme, stats) -> str:
    """더 얹는 트리거의 `{{갈래:이름}}` 을 채운다. 이름이나 유닛을 바꿔도 트리거가 따라온다."""
    Z, roles = zone_names(design, theme), role_table(design)
    spots = {c["spot"]: i for i, c in enumerate(design["camps"], 1)}
    picks = {k: i for i, k in enumerate(design["lineages"], 1)}
    counter = design["counters"]["choice"]
    raw = lambda role: stats[str(roles[role]["unit"])]["name"]
    table = {
        "zone": {**{k.removeprefix("extra:"): v for k, v in Z.items()}, **Z}.get,
        "unit": lambda k: raw(k) if k in roles else None,
        "name": lambda k: unit_word(design, theme, stats, k) if k in roles else None,
        "cleared": lambda k: f'Switch("Switch {spots[k]}", set)' if k in spots else None,
        "standing": lambda k: f'Switch("Switch {spots[k]}", not set)' if k in spots else None,
        "picked": lambda k: f'Deaths("Current Player", "{counter}", Exactly, {picks[k]})' if k in picks else None,
    }
    words = {"humans": ",".join(f'"Player {p}"' for p in range(1, design["players"]["humans"] + 1)),
             "enemy": f"Player {design['players']['enemy']}", "messenger": design["messenger"]}

    def put(m):
        kind, _, key = m.group(1).strip().partition(":")
        got = words.get(kind) if not key else table.get(kind, lambda _: None)(key)
        if got is None:
            raise CliError(f"더 얹는 트리거에 모르는 말이 있습니다: {m.group(0)}")
        return got
    return re.sub(r"\{\{([^{}]+)\}\}", put, text)


def extra_triggers(design, theme, stats) -> list[str]:
    out = []
    for text in design.get("extra", {}).get("triggers", []):
        body = re.sub(r"(?m)^\s*//.*$", "", expand(text, design, theme, stats))
        blocks = [b.strip() for b in re.split(r"(?m)^(?=\s*Trigger\s*\()", body) if b.strip()]
        if not blocks or any(not b.startswith("Trigger") for b in blocks):
            raise CliError("더 얹는 트리거는 Trigger(...){ ... } 꼴로 적어 주세요.")
        out += blocks
    return out


def build_triggers(design, theme, stats) -> list[str]:
    name = lambda n: stats[str(n)]["name"]
    msg, rules, cnt = theme["messages"], design["rules"], design["counters"]
    humans = [f"Player {p}" for p in range(1, design["players"]["humans"] + 1)]
    foe, me = f"Player {design['players']['enemy']}", "Current Player"
    herald = design["messenger"]
    Z = zone_names(design, theme)
    camps = design["camps"]
    out = []

    def deaths(who, key, cmp, n):
        return f'Deaths("{who}", "{cnt[key]}", {cmp}, {n})'

    def mark(who, key, mod, n):
        return f'Set Deaths("{who}", "{cnt[key]}", {mod}, {n})'

    def bring(who, unit, zone, cmp, n):
        return f'Bring("{who}", "{unit}", "{Z[zone]}", {cmp}, {n})'

    def beep(wav="Button"):
        return f'Play WAV("sound\\\\Misc\\\\{wav}.wav", 300)'
    done = {c["spot"]: f'Switch("Switch {i}", set)' for i, c in enumerate(camps, 1)}
    undone = {c["spot"]: f'Switch("Switch {i}", not set)' for i, c in enumerate(camps, 1)}
    lost = "Switch 20"
    word = lambda role: unit_word(design, theme, stats, role)

    # --- 사람: 시작
    for p, h in enumerate(humans, 1):
        ties = [a for q, o in enumerate(humans, 1) if q != p
                for a in (f'Set Alliance Status("{o}", Allied Victory)',
                          f'Run AI Script("+Vi{q - 1}")')]
        out.append(trig(h, ["Always()"], [
            f'Set Resources("{h}", Set To, 0, ore and gas)', mark(foe, "present", "Add", 1),
            *ties, f'Set Mission Objectives("{lit(fill(theme["objectives"], **rules))}")',
            f'Center View("{Z["hall"]}")', *say(msg["welcome"])]))
    # 들어와 있는 동안 맥박을 찍는다. 끊기면 적 쪽 트리거가 빈 자리로 본다.
    out.append(trig(humans, ["Always()"], [
        mark(me, "pulse", "Set To", 60),
        f'Leader Board Kills("{lit(theme["leaderboard"])}", "Any unit")'], True))

    def switch_pad(on, no, last):
        """다른 발판에서 바로 넘어왔으면 머문 박자를 처음부터 다시 센다."""
        other = ([deaths(me, "pad", "At most", no - 1)],
                 *([[deaths(me, "pad", "At least", no + 1)]] if no < last else []))
        for cond in other:
            out.append(trig(humans, [*on, *cond],
                            [mark(me, "pad", "Set To", no), mark(me, "dwell", "Set To", 0)], True))

    # --- 사람: 부대 고르기. 발판 위에 머문 박자를 세어 충분하면 정한다.
    keys = list(design["lineages"])
    out.append(trig(humans, [deaths(me, "choice", "Exactly", 0),
                             *[bring(me, herald, "pick:" + k, "At most", 0) for k in keys]],
                    [mark(me, "dwell", "Set To", 0)], True))
    for no, k in enumerate(keys, 1):
        line, own = design["lineages"][k], {t: word(f"{k}.{t}") for t in TIERS}
        facts = {**own, "name": fill(theme["lineages"][k]["name"], **own), "start": line["start"],
                 "pitch": fill(theme["lineages"][k]["pitch"], **own),
                 "hero_medals": line["tiers"]["hero"].get("medals", 0)}
        on = [deaths(me, "choice", "Exactly", 0), bring(me, herald, "pick:" + k, "At least", 1)]
        switch_pad(on, no, len(keys))
        out.append(trig(humans, on, [mark(me, "dwell", "Add", 1)], True))
        out.append(trig(humans, [*on, deaths(me, "dwell", "Exactly", 1)],
                        [*say([fill(t, **facts) for t in msg["offer"]]), beep()], True))
        out.append(trig(humans, [*on, deaths(me, "dwell", "At least", rules["choose_beats"])], [
            mark(me, "choice", "Set To", no), mark(me, "dwell", "Set To", 0),
            f'Set Resources("{me}", Set To, {line["ore"]}, ore)',
            f'Move Unit("{me}", "{herald}", All, "{Z["hall"]}", "{Z["door"]}")',
            f'Create Unit("{me}", "{name(line["tiers"]["base"]["unit"])}", {line["start"]}, "{Z["base"]}")',
            f'Center View("{Z["base"]}")', *say([fill(t, **facts) for t in msg["chosen"]]),
            *say(scout(design, theme, stats, camps[0]["spot"])),
            f'Minimap Ping("{Z[camps[0]["spot"]]}")', beep()]))

    # --- 사람: 모집. 발판에 서 있으면 박자마다 하나씩 산다.
    picked = deaths(me, "choice", "At least", 1)
    out.append(trig(humans, [picked, *[bring(me, herald, "shop:" + s["id"], "At most", 0) for s in design["shop"]]],
                    [mark(me, "dwell", "Set To", 0)], True))
    shop = design["shop"]
    for no, item in enumerate(shop, 1):
        # 고를 때 쓴 번호와 겹치지 않게 뒤를 잇는다.
        here = [picked, bring(me, herald, "shop:" + item["id"], "At least", 1)]
        switch_pad(here, len(keys) + no, len(keys) + len(shop))
        out.append(trig(humans, here, [mark(me, "dwell", "Add", 1)], True))
    beat, stop = rules["buy_beats"], 1000
    ready = [deaths(me, "dwell", "At least", beat), deaths(me, "dwell", "At most", stop - 1)]
    for item in shop:
        at = bring(me, herald, "shop:" + item["id"], "At least", 1)
        if item.get("heal"):
            out.append(trig(humans, [picked, at, deaths(me, "dwell", "Exactly", 1)],
                            say(fill(msg["price_heal"], price=item["price"])), True))
            out.append(trig(humans, [picked, at, *ready,
                                     f'Accumulate("{me}", At least, {item["price"]}, ore)'], [
                mark(me, "dwell", "Set To", stop),      # 한 번 오를 때 한 번만
                f'Set Resources("{me}", Subtract, {item["price"]}, ore)',
                f'Modify Unit Hit Points("{me}", "Men", 100, 0, "{Z["all"]}")',
                f'Modify Unit Shield Points("{me}", "Men", 100, 0, "{Z["all"]}")',
                *say(msg["bought_heal"]), beep()], True))
            continue
        t = item["tier"]
        for no, k in enumerate(keys, 1):
            s = design["lineages"][k]["tiers"][t]
            unit, pack = name(s["unit"]), s.get("pack", 1)
            facts = {"unit": word(f"{k}.{t}"), "pack": pack, "price": s["price"],
                     "cap": s["cap"], "medals": s.get("medals", 0)}
            on = [deaths(me, "choice", "Exactly", no), at]
            text = msg["price_medals"] if s.get("medals") else msg["price"]
            out.append(trig(humans, [*on, deaths(me, "dwell", "Exactly", 1)],
                            say(fill(text, **facts)), True))
            full = f'Command("{me}", "{unit}", At least, {s["cap"] - pack + 1})'
            crowd = bring(me, "Men", "rally", "At least", rules["rally_room"])
            out.append(trig(humans, [*on, *ready, full], [mark(me, "dwell", "Set To", stop),
                                                          *say(fill(msg["capped"], **facts))], True))
            out.append(trig(humans, [*on, *ready, crowd], [mark(me, "dwell", "Set To", stop),
                                                           *say(msg["crowded"])], True))
            pay = [f'Accumulate("{me}", At least, {s["price"]}, ore)']
            cost = [f'Set Resources("{me}", Subtract, {s["price"]}, ore)']
            if s.get("medals"):
                pay.append(f'Accumulate("{me}", At least, {s["medals"]}, gas)')
                cost.append(f'Set Resources("{me}", Subtract, {s["medals"]}, gas)')
            out.append(trig(humans, [*on, *ready, *pay], [
                mark(me, "dwell", "Set To", 2), *cost,
                f'Create Unit("{me}", "{unit}", {pack}, "{Z["rally"]}")',
                *(say(fill(msg["bought_hero"], **facts)) if t == "hero" else []), beep()], True))
    out.append(trig(humans, [picked, deaths(me, "dwell", "At least", beat),
                             deaths(me, "dwell", "At most", stop - 1)],
                    [mark(me, "dwell", "Set To", 2)], True))

    # --- 적: 인원수만큼 수비대를 늘린다. 트리거 한 번에 끝난다.
    for n in range(2, len(humans) + 1):
        for c in camps:
            less, more = balance.garrison(design, c, n - 1), balance.garrison(design, c, n)
            add = [f'Create Unit("{foe}", "{name(design["enemies"][r]["unit"])}", {more[r] - less[r]}, '
                   f'"{Z[c["spot"]]}")' for r in more if more[r] > less[r]]
            if add:
                out.append(trig(foe, ["Elapsed Time(At least, 3)",
                                      deaths(foe, "present", "At least", n)], add))
    # --- 적: 쓰러진 적의 값을 모두에게. 여럿이면 한 마리 값을 나눈다.
    for role, s in design["enemies"].items():
        if not s["bounty"]:
            continue
        for n in range(1, len(humans) + 1):
            pay = balance.bounty(design, role, n)
            out.append(trig(foe, [f'Deaths("{foe}", "{name(s["unit"])}", At least, 1)',
                                  deaths(foe, "present", "Exactly", n)],
                            [f'Set Deaths("{foe}", "{name(s["unit"])}", Subtract, 1)',
                             *[f'Set Resources("{h}", Add, {pay}, ore)' for h in humans]], True))
    # --- 적: 진영이 비면 상을 주고 집결지를 옮긴다.
    for i, c in enumerate(camps, 1):
        spot = c["spot"]
        gift = [f'Set Resources("{h}", Add, {v}, {kind})' for h in humans
                for v, kind in ((c["reward"].get("ore"), "ore"), (c["reward"].get("medals"), "gas"))
                if v]
        move = [] if spot == "fort" else [
            f'Move Location("Player {NEUTRAL}", "{design["markers"]["rally"]}", "{Z["flag:" + spot]}", '
            f'"{Z["rally"]}")']
        out.append(trig(foe, ["Elapsed Time(At least, 10)", undone[spot],
                              bring(foe, "Any unit", spot, "At most", 0)],
                        [f'Set Switch("Switch {i}", set)', *gift, *move]))
        near = [b if a == spot else a for a, b in (r["between"] for r in design["terrain"]["roads"])
                if spot in (a, b)]
        order = [x["spot"] for x in camps]
        ahead = [n for n in near if n in order and order.index(n) > i - 1 and spot != "fort"]
        facts = {"camp": theme["camps"][spot], "prize": prize(theme, c)}
        words = [msg["fort_down"]] if spot == "fort" else msg["cleared"]
        out.append(trig(humans, [done[spot]], [
            *say([fill(t, **facts) for t in words]), beep(),
            *[a for n in ahead for a in say(scout(design, theme, stats, n))],
            *[f'Minimap Ping("{Z[a]}")' for a in ahead]]))
        for no, k in enumerate(keys, 1):          # 유닛 보상은 고른 부대에 맞춰 준다
            free = [f'Create Unit("{me}", "{name(design["lineages"][k]["tiers"][t]["unit"])}", {n}, '
                    f'"{Z["rally"]}")' for t, n in c["reward"].get("units", {}).items()]
            if free:
                out.append(trig(humans, [done[spot], deaths(me, "choice", "Exactly", no)], free))
        out.append(trig(foe, [done[spot], bring(foe, "Any unit", spot, "At most", 0)],
                        [a for h in humans for a in (
                            f'Modify Unit Hit Points("{h}", "Men", 100, 0, "{Z[spot]}")',
                            f'Modify Unit Shield Points("{h}", "Men", 100, 0, "{Z[spot]}")')], True))
    out.append(trig(foe, [bring(foe, "Any unit", "base", "At most", 0)],
                    [a for h in humans for a in (
                        f'Modify Unit Hit Points("{h}", "Men", 100, 0, "{Z["base"]}")',
                        f'Modify Unit Shield Points("{h}", "Men", 100, 0, "{Z["base"]}")')], True))

    # --- 승리: 진영 아홉 곳이 비고 적이 하나도 없을 때
    every = list(done.values())
    out.append(trig(foe, [*every, f'Command("{foe}", "Any unit", At least, 1)'],
                    [f'Order("{foe}", "Men", "{Z["all"]}", "{Z["rally"]}", attack)']))
    out.append(trig(humans, [*every, f'Command("{foe}", "Any unit", At least, 1)'],
                    say(msg["stragglers"])))
    out.append(trig(humans, [*every, f'Command("{foe}", "Any unit", At most, 0)'],
                    [*say(msg["victory"]), "Victory()"]))

    # --- 패배: 모두 병력이 없고 기본 병사 한 번 값도 없는 채로 잠시 지났을 때
    for h in humans:
        out.append(trig(foe, [deaths(h, "pulse", "At least", 1)],
                        [mark(h, "pulse", "Subtract", 1), mark(h, "broke", "Set To", 0)], True))
        out.append(trig(foe, ["Elapsed Time(At least, 10)", deaths(h, "pulse", "At most", 0)],
                        [mark(h, "broke", "Set To", 1), f'Remove Unit("{h}", "Any unit")'], True))
        for no, k in enumerate(keys, 1):
            tiers = design["lineages"][k]["tiers"]
            out.append(trig(foe, [deaths(h, "choice", "Exactly", no),
                                  *[f'Command("{h}", "{name(tiers[t]["unit"])}", At most, 0)' for t in TIERS],
                                  f'Accumulate("{h}", At most, {tiers["base"]["price"] - 1}, ore)'],
                            [mark(h, "broke", "Set To", 1)], True))
    out.append(trig(foe, ["Always()"], [mark(foe, "doom", "Add", 1)], True))
    for h in humans:
        out.append(trig(foe, [deaths(h, "broke", "Exactly", 0)],
                        [mark(foe, "doom", "Set To", 0)], True))
    out.append(trig(foe, [deaths(foe, "doom", "At least", 48)], [f'Set Switch("{lost}", set)']))
    out.append(trig(humans, [f'Switch("{lost}", set)'], [*say(msg["defeat"]), "Defeat()"]))
    out += extra_triggers(design, theme, stats)
    # 기다리는 동작이 든 트리거는 적 쪽에만, 맨 뒤에 둔다.
    out += scmap.hyper_triggers(foe)
    return out


# ------------------------------------------------------------------ 조립

def rename_units(cli, design, theme, stats, unit_no):
    pl, mk = theme["places"], design["markers"]
    names = {unit_no[design["messenger"]]: theme["messenger"],
             unit_no[mk["choice_pad"]]: pl["choice_pad"], unit_no[mk["rally"]]: pl["rally_flag"]}
    for s in design["shop"]:
        for u in (s.get("pad", "Zerg Flag Beacon"), s.get("show", "Uraj Crystal")):
            if unit_no[u] in names:
                raise CliError(f"상점 '{s['id']}' 의 발판이나 표지({u})를 다른 곳에서 이미 씁니다.")
            names[unit_no[u]] = theme["shop"][s["id"]]
    names.update({s["unit"]: unit_word(design, theme, stats, r) for r, s in role_table(design).items()})
    names.update({s["unit"]: theme["cores"][r] for r, s in design["cores"].items()})
    for u, n in names.items():
        cli.edit("unitdef", "set", cli.path, str(u), "--name", n)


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


def build(out: str, design: dict, theme: dict, install: str | None = None, quiet=False) -> dict:
    """맵을 만든다. 끝까지 성공했을 때만 `out` 을 바꾼다.

    유닛이나 씨앗을 거절할 때 만들다 만 맵이 남거나 옛 맵이 지워지면 안 된다.
    """
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as box:
        got = _build(os.path.join(box, "map" + (os.path.splitext(out)[1] or ".scx")),
                     design, theme, install, quiet)
        os.replace(got["cli"].path, out)
    got["cli"].path = out
    if not quiet:
        print(f"  → {out}")
    return got


def _build(out: str, design: dict, theme: dict, install: str | None, quiet: bool) -> dict:
    tell = (lambda *a: None) if quiet else print
    w, h = design["map"]["width"], design["map"]["height"]
    players, ts = design["players"], design["map"]["tileset"]
    cli = scmap.new_map(out, w, h, ts, terrain=design["terrain"]["kinds"]["base"],
                        melee=False, install=install)
    stats = json.loads(cli.run("unit-stats", cli.install, "--json"))
    unit_no = {}
    for k, row in stats.items():
        unit_no.setdefault(row["name"], int(k))
    check_lists(design, theme)
    before = {k: line["tiers"]["base"]["unit"] for k, line in design["lineages"].items()}
    for line in cast_units(design, stats, theme.get("units") or {}):
        tell("  유닛 바꿈", line)
    for k, line in design["lineages"].items():
        # 기본 유닛이 바뀌면 예시 설명이 틀린 말이 된다. 새로 써 주지 않았으면 무난한 글로 바꾼다.
        if line["tiers"]["base"]["unit"] != before[k] and k not in design.get("own_pitch", ()):
            theme["lineages"][k]["pitch"] = theme["plain_pitch"]

    terrain.paint(cli, design)
    terrain.settle_variants(cli, design)
    spots = design["terrain"]["clearings"]
    keep = [(s["x"] - 3, s["y"] - 4, 7, 10) for n, s in spots.items() if n not in ("hall", "shop")]
    keep += [(x - 3, y - 5, 6, 7) for x, y in
             terrain.pad_spots(design, "choice_row", len(design["lineages"]))
             + terrain.pad_spots(design, "shop_row", len(design["shop"]))]
    decor = terrain.decorate(cli, design, keep)
    faults = terrain.route_faults(scmap.walk_grid(cli, ts, 0, 0, w, h), design)
    if faults:
        raise CliError("지형의 길이 설계와 다릅니다. terrain.seed 를 바꿔 보세요: " + "; ".join(faults[:4]))
    cli._tile_grid = None
    tell(f"  지형 {w}x{h}, 장식 {decor}개, 길 검사 통과")

    scmap.setup_usemap_players(cli, players["humans"], [players["enemy"]],
                               race=players["human_race"], computer_race=players["enemy_race"])
    for i, n in enumerate(theme["forces"], 1):
        cli.edit("force", "set", out, str(i), "--name", n)
    for i in (3, 4):
        cli.edit("force", "set", out, str(i), "--name", " ")
    cli.set_map_name(theme["title"], theme["description"])

    board, zones = furnish(cli, design, stats, unit_no)
    names = zone_names(design, theme)
    for z, (l, t, r, b) in zones.items():
        cli.edit("location", "add", out, str(l), str(t), str(r), str(b), "--name", names[z])

    def change(sections):
        for sec in sections:
            if bytes(sec[0]) == b"UNIT":
                sec[1] = bytearray(b"".join(
                    unit_record(i, x, y, u, o, stats[str(u)], inv)
                    for i, (u, o, x, y, inv) in enumerate(board.items, 1)))
        write_stats(sections, design, stats)
    repack(cli, change)
    rename_units(cli, design, theme, stats, unit_no)
    blocks = build_triggers(design, theme, stats)
    cli.apply_triggers(scmap.TRIGGER_SEP.join(blocks))
    cli.apply_briefing(scmap.briefing_text(
        [lit(t) for t in theme["briefing"]], lit(fill(theme["objectives"], **design["rules"])),
        hold_ms=8000))
    tell(f"  유닛 {len(board.items)}, 로케이션 {len(zones) + 1}, 트리거 {len(blocks)}")
    return {"cli": cli, "board": board, "zones": zones, "triggers": blocks, "stats": stats}


def load(name: str) -> dict:
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def prepare(theme_path=None, units=(), players=None, seed=None, enemy_hp=None,
            extras=(), trigger_files=()):
    design, theme = load("design.json"), load("theme.json")
    own = {}
    for path in extras:
        with open(path, encoding="utf-8") as f:
            design, theme = add_extra(design, theme, json.load(f))
    if theme_path:
        with open(theme_path, encoding="utf-8") as f:
            own = json.load(f)
        theme = merge(theme, own)
    for path in trigger_files:
        with open(path, encoding="utf-8") as f:
            design, theme = add_extra(design, theme, {"triggers": [f.read()]})
    design["own_pitch"] = [k for k, v in own.get("lineages", {}).items() if "pitch" in v]
    theme["units"] = dict(theme.get("units") or {})
    for pair in units:
        role, _, unit = pair.partition("=")
        if not unit:
            raise CliError("--unit 은 역할=유닛 꼴로 적습니다. 예: --unit foot.base=\"Terran SCV\"")
        theme["units"][role.strip()] = unit.strip()
    if players is not None:
        if not 1 <= players <= 4:
            raise CliError("인원은 1~4명입니다.")
        design["players"]["humans"] = players
    if seed is not None:
        design["terrain"]["seed"] = seed
    if enemy_hp is not None:
        if not 20 <= enemy_hp <= 400:
            raise CliError("적 체력은 20~400% 사이로 적어 주세요.")
        design["rules"]["enemy_hp_percent"] = enemy_hp
    return design, theme


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="부대 하나를 골라 키우는 1~4인 협동 유즈맵")
    ap.add_argument("out")
    ap.add_argument("--theme", help="바꿀 글과 유닛만 적은 JSON. 안 적은 것은 data/theme.json 을 쓴다")
    ap.add_argument("--extra", action="append", default=[], metavar="JSON",
                    help="골격에 더 얹을 것: 부대, 진영, 상점 물건, 로케이션, 유닛, 트리거 (NOTES.md '더 얹을 때')")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일",
                    help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~4, 기본 4)")
    ap.add_argument("--enemy-hp", type=int, help="적 체력 %% (기본 100). 낮추면 쉬워진다")
    ap.add_argument("--seed", type=int, help="지형 씨앗. 길이 끊기는 씨앗은 거절한다")
    ap.add_argument("--install")
    ap.add_argument("--force", action="store_true", help="있는 파일을 덮어쓴다")
    a = ap.parse_args(argv)
    if os.path.exists(a.out) and not a.force:
        ap.error("이미 있는 파일입니다 (--force 로 덮어쓰기)")
    design, theme = prepare(a.theme, a.unit, a.players, a.seed, a.enemy_hp,
                            a.extra, a.extra_triggers)
    if not a.theme:
        print("  알림: 예시 글을 그대로 씁니다. 맵을 새로 만들 때는 --theme 으로 글을 새로 써 주세요.")
    build(a.out, design, theme, a.install)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CliError as e:
        print(f"오류: {e}", file=sys.stderr)
        sys.exit(1)
