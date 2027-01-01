#!/usr/bin/env python3
"""좀비 생존 — 도시를 돌아다니며 물자를 모아 밤을 넘기고 탈출하는 맵의 골격.

    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check        맵은 만들지 않고 품질만 잰다

정해진 맵은 없다. 지형·자리·수치·글은 모두 설계 파일에서 온다. 설계하는 순서는
NOTES.md 에 있다. 품질 기준에 못 미치면 까닭과 고칠 방향을 알려 주고 맵을 내지 않는다.
원본 맵은 열지 않는다. EUD 는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import engine  # noqa: E402
import quality  # noqa: E402
import rooms  # noqa: E402
from engine import ALLY, BEACON, FOE, FRAMES, GHOST, ITEMS, PRICE, PYLON, plain, rich, scmap, unit_facts, upgrade_time  # noqa: E402

sys.path.append(os.path.join(HERE, "..", "..", "scripts"))
import spawn_spots  # noqa: E402

Cli, CliError = scmap.Cli, scmap.CliError

GUIDE = """이 레시피는 정해진 맵을 만들지 않습니다. 설계 파일을 먼저 쓰세요.

    python3 recipe.py --design 설계.json out.scx

NOTES.md 의 "새 맵을 설계하는 순서" 대로 아래를 정합니다.
  1. concept, dilemmas   어떤 상황이고 플레이어가 무엇을 고민하는가
  2. map                 타일셋, 크기, 지형 밑그림(rows), 거리(street)와 그 바깥의 방
  3. starts, rescue, gates  흩어진 시작 자리, 가운데 구조 자리, 좀비가 나오는 가장자리
  4. areas, boxes, dens  동네마다 놓을 물자와 동료, 부수는 것, 소굴
  5. units, stats, names 조종 유닛·동료·적·물건의 유닛, 체력, 이름
  6. clock, nights       전체 시간, 낮밤 길이, 밤마다 나올 떼
  7. pickups, hunger, infection, stipend, shop, revive  물자가 들고 나는 양
  8. title, briefing, messages …  컨셉에 맞춰 새로 쓴 글
examples/ 의 세 설계는 보고 배우는 것입니다. 베껴서 조금 고치지 마세요."""

# 유닛이 쓰는 기술. FREE 는 연구 없이 쓰는 것이라 "사용 불가" 로 막으면 못 쓴다.
# LEARN 은 연구해야 쓰는 것 가운데 이 놀이에서 쓸모 있는 것만 적었다. 연구된 상태로 준다.
# 일반 고스트의 클로킹은 뺐다. 좀비가 못 보게 되어 밤이 쉬워진다. 락다운은 기계에만 듣는데 좀비는 기계가 아니다.
# 근거는 OpenBW 의 unit_can_use_tech 다 (게임에서 돌려 보지는 않았다).
FREE = {"Jim Raynor (Marine)": [0], "Gui Montag (Firebat)": [0], "Terran Medic": [34], "Sarah Kerrigan (Ghost)": [1, 10],
        "Samir Duran (Ghost)": [1, 10], "Alexei Stukov (Ghost)": [1, 10], "Infested Duran": [1, 10, 16],
        "Jim Raynor (Vulture)": [3], "Edmund Duke (Tank Mode)": [5], "Edmund Duke (Siege Mode)": [5],
        "Terran Science Vessel": [6], "Magellan (Science Vessel)": [2, 6, 7], "Tom Kazansky (Wraith)": [9],
        "Hyperion (Battlecruiser)": [8], "Norad II (Battlecruiser)": [8], "Gerard DuGalle (BattleCruiser)": [8],
        "Zerg Lurker": [11], "Hunter Killer (Hydralisk)": [11], "Devouring One (Zergling)": [11],
        "Unclean One (Defiler)": [11, 14, 15, 16], "Infested Kerrigan (Infested Terran)": [16, 17, 19],
        "Zerg Queen": [12, 18], "Matriarch (Queen)": [12, 13, 17, 18], "Zerg Defiler": [14],
        "Tassadar (Templar)": [19, 20], "Protoss High Templar": [23], "Protoss Dark Templar": [28],
        "Protoss Dark Archon": [29], "Danimoth (Arbiter)": [21, 22], "Raszagal (Corsair)": [25]}
LEARN = {"Terran Marine": [0], "Terran Firebat": [0], "Terran Siege Tank (Tank Mode)": [5],
         "Terran Vulture": [3], "Protoss High Templar": [19]}
BURROWS = {"Zerg Drone", "Zerg Zergling", "Zerg Hydralisk", "Zerg Lurker", "Zerg Defiler", "Infested Terran", *[u for u, t in FREE.items() if 11 in t]}      # 기술 11(버로우)이 열리면 땅에 숨는 유닛
# 엔지니어링 베이의 공격을 받는 걷는 유닛. 설치본을 읽지 않고도 계열을 아는 것들이다. 이 밖의 유닛은 공용 표(unit_facts)에서 찾는다
INFANTRY = {"Terran Marine", "Jim Raynor (Marine)", "Terran Ghost", "Samir Duran (Ghost)", "Infested Duran", "Sarah Kerrigan (Ghost)", "Alexei Stukov (Ghost)",
            "Terran Firebat", "Gui Montag (Firebat)"}
RENAMED = {"bunker": "shelter", "barracks": "unlock"}            # build 의 옛 칸 이름


# ------------------------------------------------------------------ 설계 읽기

def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise SystemExit(f"{path} 을 JSON 으로 읽을 수 없습니다: {e}")


def merge(base, more, path=""):
    """설계 위에 얹는다. 목록은 뒤에 붙고 표는 칸이 더해진다. 있던 값은 새 값으로 바뀐다."""
    for key, value in more.items():
        if key.startswith("_"):
            continue
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value, f"{path}{key}.")
        elif isinstance(value, list) and isinstance(base.get(key), list) and key not in ("street", "size", "rescue", "by"):
            base[key] = base[key] + value
        else:
            base[key] = value
    return base


def renew(d):
    """옛 이름으로 적은 칸(build.bunker, build.barracks, build.text.bunker_full)을 지금 이름으로 옮긴다. 뜻과 값은 그대로다."""
    build = d.get("build")
    if isinstance(build, dict):
        for old, new in RENAMED.items():
            if old in build and new not in build:
                build[new] = build.pop(old)
        text = build.get("text")
        if isinstance(text, dict) and "bunker_full" in text and "shelter_full" not in text:
            text["shelter_full"] = text.pop("bunker_full")
    return d


def follow(d):
    """주인공의 계열과 일꾼의 종족에 맞는 건물이 따라오게 한다. 바꾼 것은 d["_followed"] 에 적어 화면에 알린다.

    장비 건물은 주인공의 무기가 오르는 것이라야 단추가 쓸모 있고, 바리케이드는 일꾼이 지을 수 있는 것이라야 한다.
    """
    units, said = d.get("units"), []
    if not isinstance(units, dict) or not isinstance(units.get("hero"), str):
        return
    d.pop("_weapon", None), d.pop("_hides", None)
    hero, want = units["hero"], "Terran Engineering Bay"
    if hero not in INFANTRY:
        up, table = None, unit_facts.table()
        if hero in table and unit_facts.gun(hero):
            up = table[unit_facts.gun(hero)["owner"]]["ground_dmg_upgrade"]
        want = next((b for b, x in engine.BAYS.items() if up in x["weapon"]), None)
        if want:
            d["_weapon"] = up
            try:
                known = quality.player_units(d)
            except (KeyError, TypeError, AttributeError):        # 칸이 빠진 설계다. 검사가 알려 준다
                known = {hero}
            if table[hero]["permanent_cloak"] or hero in BURROWS and any(11 in FREE.get(u, []) + LEARN.get(u, []) for u in known | {hero}):
                d["_hides"] = True
                said.append(f"주인공 {hero} 은 숨을 수 있어 좀비에게 사람의 시야를 줬습니다. 숨어도 보고 때립니다.")
    old = units.get("upgrader")
    if want and old != want:
        names, was = d.setdefault("prop_names", {}), engine.BAYS.get(old, engine.BAYS["Terran Engineering Bay"])["lab"]
        units["upgrader"] = want
        lab = engine.BAYS[want]["lab"]
        if was in names:
            names.setdefault(lab, names[was])                   # 2단계부터 있어야 하는 건물도 지은 이름을 물려받는다
        said.append(f"장비 건물을 {want} 로 맞췄습니다. {hero} 의 공격은 거기서 오릅니다. 2단계부터 있어야 하는 건물은 {lab} 입니다.")
    walls = {x["wall"]: who for who, x in engine.CRAFT.items()}
    worker = units.get((d.get("build") or {}).get("builder")) if isinstance(d.get("build"), dict) else None
    if worker not in engine.CRAFT:                                # 건설을 뺀 맵에서도 일꾼이 바리케이드를 쌓는다
        worker = next((units[r] for r in units if units[r] in engine.CRAFT and r not in d.get("foes", [])), None)
    if worker and units.get("barricade") in walls and walls[units["barricade"]] != worker:
        units["barricade"] = engine.CRAFT[worker]["wall"]
        said.append(f"바리케이드를 {units['barricade']} 로 맞췄습니다. {worker} 가 조건 없이 짓는 건물입니다.")
    d["_followed"] = said


def load(path, adds=(), units=(), horde=1.0, settings=()):
    d = renew(read(path))
    folder = os.path.dirname(os.path.abspath(path))
    for name in adds:
        merge(d, renew(read(name)))
    for pair in settings:                          # clock.timer=50 처럼 숫자 하나를 바꾼다
        where, _, value = pair.partition("=")
        *up, last = where.split(".")
        if up[:1] == ["build"]:                    # 옛 칸 이름으로 적어도 된다
            up = [RENAMED.get(k, k) for k in up]
        if up == ["scale"]:                        # 인원 보정은 기본이 켜짐이라 설계에 없을 수 있다. 여기서 끄거나 바꾼다
            d.setdefault("scale", {}).setdefault(last, 0)
        spot = d
        for k in up:
            spot = spot[int(k)] if isinstance(spot, list) else spot.get(k, {})
        old = spot[int(last)] if isinstance(spot, list) else spot.get(last)
        if not isinstance(old, (int, float)):
            raise SystemExit(f"--set 은 설계에 있는 숫자만 바꿉니다: {where}")
        spot[int(last) if isinstance(spot, list) else last] = json.loads(value)
    for pair in units:
        role, _, unit = pair.partition("=")
        if role not in d.get("units", {}) or not unit:
            raise SystemExit(f"--unit 역할=유닛 으로 적습니다. 역할: {', '.join(d.get('units', {}))}")
        d["units"][role] = unit
    if horde != 1:
        for n in d["nights"]:
            n["cap"] = max(2, round(n["cap"] * horde))
            for pack in (n["pack"], n.get("special", {})):
                for k in pack:
                    pack[k] = max(1, round(pack[k] * horde))
    d.setdefault("players", engine.SEATS)            # 안 적으면 낼 수 있는 자리를 다 연다
    rows = d.get("map", {}).get("rows")
    if isinstance(rows, str):
        with open(os.path.join(folder, rows), encoding="utf-8") as f:
            d["map"]["rows"] = [r.rstrip("\n") for r in f if r.strip() and not r.startswith(";")]
    if isinstance(d.get("map", {}).get("rooms"), str):         # 방과 점선은 따로 둔 파일에서 읽어도 된다
        d["map"].update(read(os.path.join(folder, d["map"]["rooms"])))
    for key in ("props", "dens", "boxes", "locations", "extra_units", "settings"):
        d.setdefault(key, [])
    d["_path"] = os.path.realpath(path)
    for kind in engine.GEAR:                         # 줍는 장비를 역할로 올린다. 그러면 이름, 유닛, 변수 칸 검사가 다 따라온다
        one = (engine.option(d, "eud_gear") or {}).get(kind)
        if isinstance(one, dict) and "unit" in one and "name" in one:
            d["units"][kind], d["names"][kind] = one["unit"], one["name"]
    for role, one in (("bomb", d.get("bomb")), ("module", (d.get("build") or {}).get("item") if isinstance(d.get("build"), dict) else None)):      # 폭탄과 설계도도 역할이다
        if isinstance(one, dict) and "unit" in one and "name" in one:
            d["units"][role], d["names"][role] = one["unit"], one["name"]
    follow(d)
    if isinstance(d.get("map", {}).get("rooms"), list) and not rooms.faults(d):      # 잘못 그린 방은 검사가 알려 준다
        d["props"] += rooms.furnish(d)
        d["map"].pop("furniture", None)                        # 한 번 놓았으면 끝이다. 읽은 설계를 다시 저장해 읽어도 늘지 않는다
    return d


def fill_tokens(text, d, var):
    """추가 트리거의 @role:walker@ @var:night@ @humans@ 를 실제 이름으로 바꾼다."""
    def one(m):
        kind, _, name = m.group(1).partition(":")
        if kind == "role" and name in d["units"]:
            return d["units"][name]
        if kind == "var" and name in var:
            return var[name]
        if kind == "humans":
            return '","'.join(f"Player {i}" for i in range(1, d["players"] + 1))
        raise SystemExit(f"추가 트리거에 모르는 자리표시가 있습니다: {m.group()}")
    text = re.sub(r"@([a-z_]+(?::[^@\n]*)?)@", one, text).strip()
    for block in re.split(r"(?=^Trigger\()", text, flags=re.M):
        if "Wait(" in block and any(w in block.split("{")[0] for w in (FOE, "All players", "Force 2")):
            raise SystemExit("추가 트리거에서 P8 에 Wait 를 쓰면 하이퍼 트리거가 멈춥니다. 사람 플레이어에게 거세요.")
    return text


# ------------------------------------------------------------------ 맵 조립

class Builder:
    def __init__(self, out, d):
        self.d, self.u, self.m = d, d["units"], d["map"]
        self.w, self.h = self.m["size"]
        self.c = Cli(out)
        self.c.run("new", out, str(self.w), str(self.h), str(self.m["tileset"]),
                   "--install", self.c.install, "--terrain", str(self.m["ground"]))
        self.stats = {v["name"]: {**v, "id": int(k)} for k, v in
                      json.loads(self.c.run("unit-stats", self.c.install, "--json")).items()}
        self.placed = []

    # -- 지형 --------------------------------------------------------
    def terrain(self):
        """밑그림 글자 하나가 2x2 타일이다. order 의 뒤 글자가 앞 글자를 덮는다."""
        strokes = []
        for ch in self.m["order"]:
            for r, row in enumerate(self.m["rows"]):
                for i, c in enumerate(row):
                    if c == ch:
                        strokes += [(2 * i, j, self.m["legend"][ch], 1) for j in (2 * r, 2 * r + 1) if (i + j) % 2 == 0]
        if strokes:
            self.c.isom_batch(strokes)
        self.c._tile_grid = None
        if self.m.get("flat") or self.m.get("rooms"):
            scmap.settle_tile_variants(self.c, self.m["tileset"], self.m["seed"])
            rooms.Painter(self.c, self.d).paint()

    def sign_cells(self):
        """자리를 정해 둔 장식(map.signs)이 덮는 칸."""
        shape = {x["id"]: x for x in self.c.doodad_catalogue()} if self.m.get("signs") else {}
        return {(x + a, y + b) for i, x, y in self.m.get("signs", []) for a in range(-1, shape[i]["w"] + 1) for b in range(-1, shape[i]["h"] + 1)}

    def decorate(self, busy):
        """길을 막지 않는 두대드를 흩는다. 바닥이 모두 같은 자리에만 놓아 경계가 잘리지 않는다."""
        rng, ts = random.Random(self.m["seed"]), self.m["tileset"]
        ground = scmap.group_terrain_name(ts)
        kind = [[ground.get(t >> 4) for t in row] for row in self.c.tiles(0, 0, self.w, self.h)]
        walk = scmap.doodad_walk_table(ts)
        rules, pool = self.m.get("decor", {}), {}
        shape = {x["id"]: x for x in self.c.doodad_catalogue()}
        for i, x, y in self.m.get("signs", []):              # 자리를 정해 둔 장식: 간판, 나무, 돌탑
            scmap.place_doodad(self.c, i, x, y, shape[i]["w"], shape[i]["h"])
        for x in shape.values():
            if x["kind"] in rules and x["w"] * x["h"] <= rules[x["kind"]][1]:
                if walk.get(x["id"], {}).get("walk") or rules[x["kind"]][2:] == ["solid"]:
                    pool.setdefault(x["kind"], []).append(x)
        left = {k: v[0] for k, v in rules.items()}
        cells = [(x, y) for y in range(1, self.h - 9) for x in range(1, self.w - 9)]
        rng.shuffle(cells)
        busy = set(busy) | self.sign_cells()
        for x, y in cells:
            k = kind[y][x]
            if not left.get(k) or not pool.get(k):
                continue
            x_ = rng.choice(pool[k])
            under = [(xx, yy) for yy in range(y - 1, y + x_["h"] + 1) for xx in range(x - 1, x + x_["w"] + 1)]
            if any(kind[yy][xx] != k or (xx, yy) in busy for xx, yy in under):
                continue
            scmap.place_doodad(self.c, x_["id"], x, y, x_["w"], x_["h"])
            left[k] -= 1
            busy |= {(xx, yy) for yy in range(y - 2, y + x_["h"] + 2) for xx in range(x - 2, x + x_["w"] + 2)}
        self.c._tile_grid = None

    # -- 설정 --------------------------------------------------------
    def settings(self):
        c, d = self.c, self.d
        more = [engine.option(d, k)["text"]["description"] for k in ("eud_night", "eud_gear") if engine.option(d, k)]
        c.set_map_name(plain(d["title"]), " ".join(plain(x) for x in [d["description"], *more]))
        for n in range(1, 9):
            slot = "열림" if n <= d["players"] else "컴퓨터" if n >= 7 else "사용 안 함"
            c.edit("player", "set", c.path, str(n), "--race", "저그" if n == 8 else "테란",
                   "--slot", slot, "--force", "2" if n == 8 else "1")
        for n, key in ((1, "survivors"), (2, "infected")):
            c.edit("force", "set", c.path, str(n), "--name", plain(d["forces"][key]), "--allied-victory", "off",
                   "--shared-vision", "on" if n == 1 else "off", "--random-allies", "on" if n == 1 else "off",
                   "--randomize-start", "off")

    def buttons(self):
        """생산·업그레이드·기술을 모두 막고, 이 맵의 유닛이 정말 쓰는 것만 연다.

        트리거의 Create Unit 은 생산을 막아도 된다. OpenBW 의 trigger_create_unit 은 스타에디트에서
        놓을 수 있는 유닛인지만 보고, 플레이어의 생산 금지는 보지 않는다.
        """
        c, d, people = self.c, self.d, ",".join(str(i) for i in range(1, self.d["players"] + 1))
        mine = quality.player_units(d)
        for unit in range(228):
            c.edit("unitdef", "set", c.path, str(unit), "--uses-default", "none", "--buildable", "none")
        up = d["upgrade"]
        for n in range(61):
            c.edit("upgrade", "set", c.path, str(n), "--start-level", "0", "--max-level", "0")
        for key, n in engine.upgrades(d).items():
            c.edit("upgrade", "set", c.path, str(n), "--default-costs", "off", "--start-level", str(engine.levels(d)[0]),
                   "--max-level", str(engine.levels(d)[1]), "--minerals", str(up[key]), "--mineral-factor", "0",
                   "--gas", "0", "--gas-factor", "0", "--time", str(max(1, round(upgrade_time(d) * FRAMES))), "--time-factor", "0")
        techs = {t for u in mine for t in FREE.get(u, []) + LEARN.get(u, [])}
        for n in range(44):
            on = people if n in techs else "none"
            c.edit("tech", "set", c.path, str(n), "--uses-default", "none", "--available", on, "--researched", on)
        for role, unit in self.u.items():
            st = d["stats"].get(role) or self.plain_stats(unit)
            self.define(unit, plain(d["names"][role]), st, people if role == "barricade" else "none")
        for x in d.get("settings", []):
            self.define(x["unit"], plain(x["name"]), x, "none")
        for unit, name in d.get("prop_names", {}).items():
            self.define(unit, plain(name), self.plain_stats(unit), "none")
        for unit, (name, hp, *armor) in d.get("box_names", {}).items():
            self.define(unit, plain(name), {"hp": hp, "armor": (armor or [0])[0]}, "none")
        gate = self.m.get("doors") or {}
        for unit in {gate.get("wide"), gate.get("side")} - {None, self.u.get("barricade")}:
            self.define(unit, plain(gate["name"]), {"hp": gate["hp"]}, "none")
        for unit, name, st, made in engine.option_units(d):
            self.define(unit, plain(name), st or self.plain_stats(unit), people if made else "none")
        c.run("unitdef", "sync-weapons", c.path, c.install, "--in-place")

    def plain_stats(self, unit):
        """이름만 바꾸는 유닛의 원래 체력과 방어력.

        게임은 '기본값 사용' 이 켜진 유닛의 이름을 읽지 않는다(OpenBW 의 UNIx 읽기가 통째로 건너뛴다).
        그래서 이름만 바꿀 때도 기본값을 끄고 원래 값을 그대로 적는다.
        """
        return {"hp": self.stats[unit]["hp"], "armor": self.stats[unit]["armor"]}

    def define(self, unit, name, st, open_):
        self.c.edit("unitdef", "set", self.c.path, unit, "--default", "off", "--name", name, "--hp", str(st["hp"]),
                    "--shields", "0", "--armor", str(st.get("armor", 0)), "--minerals", str(st.get("cost", 0)), "--gas", str(st.get("ammo", 0)),
                    "--build-time", str(max(1, round(st.get("build", 1) * FRAMES))), "--uses-default", "none", "--buildable", open_)

    # -- 배치 --------------------------------------------------------
    def put(self, unit, at, owner):
        """건물은 격자에 맞게, 적어 둔 자리에 그대로 놓는다. 못 놓으면 옮기지 않고 멈춘다."""
        spot = self.c.nearest_legal(unit, at[0], at[1], self.w, self.h)
        if spot != tuple(at):
            raise SystemExit(f"{unit} 을 {tuple(at)} 에 놓을 수 없습니다 (가까운 빈 자리 {spot}).")
        st = self.stats[unit]
        self.raw(unit, at, owner, 16 if st["place_w"] % 2 else 0, 16 if st["place_h"] % 2 else 0)

    def raw(self, unit, at, owner, dx=16, dy=16):
        self.c.edit("unit", "place", self.c.path, unit, str(at[0] * 32 + dx), str(at[1] * 32 + dy), "--owner", str(owner))

    def objects(self, plan):
        d, u = self.d, self.u
        for i, at in enumerate(d["starts"], 1):
            self.raw("Start Location", at, i)
            if (engine.option(d, "eud_gear") or {}).get("bay", True):
                self.put(u["upgrader"], d["shop"]["desks"][i - 1], 7)
                self.steel()
        for at in engine.power(d):                               # 포지를 켜는 파일런
            self.put(PYLON, at, 7)
            self.steel()
        for at in engine.labs(d):
            self.put(engine.bay(d)["lab"], at, 7)
            self.steel()
        self.raw("Start Location", d["shop"]["lobby"], 7)
        self.raw("Start Location", d["gates"][0], 8)
        self.put(BEACON, d["shop"]["revive"], 7)
        self.put(BEACON, d["rescue"], 7)                         # 구조 자리는 처음부터 보이게 둔다. 시야도 늘 밝혀 둔다
        self.raw("Map Revealer", d["rescue"], 7)
        for item in d["shop"]["items"]:
            self.put(BEACON, item["at"], 7)
        self.signs()
        for den in d["dens"]:
            self.put(BEACON, den["door"], 7)
            self.put(BEACON, den["exit"], 7)
        for x in d["boxes"]:
            self.put(x["unit"], x["at"], 12)
        solid = len(self.c.units())
        for x in d["props"]:
            self.put(x["unit"], x["at"], 12)
        for unit in self.c.units()[solid:]:                      # 부술 까닭이 없는 건물
            self.c.edit("unit", "set", self.c.path, str(unit["index"]), "--invincible", "on")
        for unit, at in rooms.doors(d):                         # 부숴야 들어가는 문. 바리케이드와 같은 건물이면 체력을 깎아 세운다
            self.put(unit, at, 12)
            if unit == u.get("barricade"):
                share = round(100 * self.m["doors"]["hp"] / d["stats"]["barricade"]["hp"])
                self.c.edit("unit", "set", self.c.path, str(len(self.c.units()) - 1), "--hp", str(share))
        for role, at in plan:
            grid = 0 if role in (*ITEMS, *engine.GEAR, "module") else 16                    # 물건은 2x2 라 격자 선 위가 가운데다
            self.raw(u[role], at, 8 if role in d["foes"] else 12, grid, grid)
        self.option_objects()
        for x in d["extra_units"]:
            self.put(u.get(x["unit"], x["unit"]), x["at"], x["owner"])
        for role, at in d["_stash"]:                             # 상자에서 나올 것. 한 칸에 하나씩 놓는다
            self.raw(u[role], at, 12)

    def steel(self):
        """방금 놓은 유닛을 무적으로 한다. 좀비가 저마다 노릴 것을 고르니 상점의 건물은 못 부수게 둔다."""
        self.c.edit("unit", "set", self.c.path, str(len(self.c.units()) - 1), "--invincible", "on")

    def option_objects(self):
        """넘겨줄 배럭(일꾼에 따라 포지)과 소굴의 핵을 놓는다."""
        build, core = engine.option(self.d, "build"), engine.option(self.d, "core")
        if engine.unlock(self.d):
            first = len(self.c.units())
            for at in build["unlock"]:
                self.put(engine.unlock(self.d), at, 7)
            for unit in self.c.units()[first:]:
                self.c.edit("unit", "set", self.c.path, str(unit["index"]), "--invincible", "on")
        if core:
            self.put(core["unit"], core["at"], 8)

    def signs(self):
        """무엇을 파는 비콘인지 알아보게 두 칸 위에 견본을 세우고, 바로 아래에 값만큼 든 미네랄을 놓는다."""
        for at, cost in quality.price_spots(self.d):
            self.put(PRICE, at, 12)
            self.c.set_resource(len(self.c.units()) - 1, cost)
        for item in self.d["shop"]["items"]:
            first = len(self.c.units())
            self.raw(engine.sign(self.d, item), (item["at"][0], item["at"][1] - 2), 7, 16, 12)            # 비콘에 안 닿게 조금 올린다
            self.c.edit("unit", "set", self.c.path, str(self.c.units()[first]["index"]), "--invincible", "on")

    def area(self, name, at, w, h):
        """at 을 가운데로 하는 w x h 타일 로케이션. 비콘(3x2)은 +16 픽셀 치우친다."""
        cx, cy = at[0] * 32 + (16 if w % 2 else 0), at[1] * 32 + (16 if h % 2 else 0)
        self.box(name, cx - w * 16, cy - h * 16, cx + w * 16, cy + h * 16)

    def box(self, name, *px):
        lim = (self.w * 32, self.h * 32)
        self.c.edit("location", "add", self.c.path, *[str(min(max(v, 0), lim[i % 2])) for i, v in enumerate(px)], "--name", name)

    def locations(self):
        d = self.d
        for i, at in enumerate(d["starts"], 1):
            self.area(f"home {i}", at, 2, 2)
            self.area(f"body {i}", at, 2, 2)
            if d.get("sight"):
                self.area(f"near {i}", at, d["sight"], d["sight"])
            if d.get("bomb"):
                self.area(f"blast {i}", at, d["bomb"]["size"], d["bomb"]["size"])
            self.area(f"desk {i}", d["shop"]["desks"][i - 1], 4, 3)
        for i, at in enumerate(engine.labs(d), 1):
            self.area(f"lab {i}", at, 4, 3)
        for i, at in enumerate(engine.power(d), 1):
            self.area(f"power {i}", at, 2, 2)
        for g, at in enumerate(d["gates"]):
            self.area(f"gate {g}", at, 4, 4)
        self.area("spawn", d["gates"][0], 4, 4)
        self.area("prey", d["starts"][0], 2, 2)
        self.area("rescue", d["rescue"], 6, 5)
        self.box("outside", *[32 * v for v in self.m["street"]])
        self.area("lobby", d["shop"]["lobby"], 5, 3)
        self.area("clinic", d["shop"]["revive"], 3, 2)
        for k, item in enumerate(d["shop"]["items"]):
            self.area(f"shop {k}", item["at"], 3, 2)
        for k, den in enumerate(d["dens"]):
            self.box(f"den {k}", *[32 * v for v in den["box"]])
            for key in ("door", "exit"):
                self.area(f"den {k} {key}", den[key], 3, 2)
                self.area(f"den {k} {key} area", den[key], 9, 8)
            for key in ("inside", "outside", "nest"):
                self.area(f"den {k} {key}", den[key], 3, 3)
        for k, x in enumerate(d["boxes"]):
            if x.get("drop"):
                self.area(f"box {k}", x["at"], 4, 3)
        for x in d["locations"]:
            self.area(x["name"], x["at"], *x["size"])
        build, core = engine.option(d, "build"), engine.option(d, "core")
        for i, at in enumerate(d["starts"] if build and engine.craft(d)["tower"] and (build.get("tower") or {}).get("limit") else (), 1):
            self.area(f"site {i}", at, 7, 7)
        if core:
            self.box("core area", *[32 * v for v in engine.core_box(d)])
            self.area("core guard", core["guard"]["at"], 3, 3)
        for k, at in enumerate([*[i["at"] for i in d["shop"]["items"]], d["shop"]["revive"]], 1):      # 값을 보여 주는 비콘 둘레. 옆 비콘의 것과 안 겹친다
            cx, cy = at[0] * 32 + 16, at[1] * 32
            self.box(f"look {k}", cx - 60, cy - 56, cx + 60, cy + 56)
        if d.get("_stash"):
            xs, ys = zip(*(at for _role, at in d["_stash"]))
            self.box("stash", 32 * min(xs), 32 * min(ys), 32 * max(xs) + 32, 32 * max(ys) + 32)

    def script(self, extra):
        maker = engine.Script(self.d, self.stats)
        maker.extra = engine.SEP.join(fill_tokens(t, self.d, maker.var) for t in extra)
        text = maker.build()
        quality.check_triggers(self.d, self.stats, text)
        found = list(dict.fromkeys(re.findall(r'(?:Set )?Switch\("([^"]+)"', text)))
        for i, name in enumerate(found, 1):
            self.c.edit("switch", "name", self.c.path, str(i), name)
        self.c.apply_triggers(text)
        # 글이 차례대로 나오도록 한 덩이에 넣는다. 읽을 시간은 한 줄에 7초다.
        acts = [f'Mission Objectives("{maker.goals()}")', f'Show Portrait("{self.u["hero"]}", 0)']
        more = [maker.m[k] for k in ("build_briefing", "core_briefing", "eud_night_briefing", "eud_gear_briefing") if k in maker.m]
        for line in self.d["briefing"] + more:
            acts += [f'Text Message("{rich(line)}", 7000)', "Wait(7000)"]
        self.c.apply_briefing('Briefing("All players"){\n' + "".join(f"\t{x};\n" for x in acts) + "}")
        return text, maker


# ------------------------------------------------------------------ 실행

def parser():
    ap = argparse.ArgumentParser(description="설계 파일로 좀비 생존 맵을 만든다")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--design", metavar="설계.json", help="맵의 설계 (NOTES.md 의 순서대로, FORMAT.md 의 칸으로 쓴다)")
    ap.add_argument("--check", action="store_true", help="맵은 만들지 않고 설계의 품질만 잰다")
    ap.add_argument("--keep-rejected", action="store_true", help="거절돼도 지형을 볼 수 있게 '쓰지마세요' 가 붙은 맵을 남긴다")
    ap.add_argument("--add", action="append", default=[], metavar="파일", help="설계 위에 얹을 JSON (목록은 뒤에 붙는다)")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일", help="골격 뒤에 붙일 트리거 글")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="역할의 유닛 바꾸기")
    ap.add_argument("--set", action="append", default=[], metavar="칸=숫자", help="숫자 하나 바꾸기 (예: clock.timer=50)")
    ap.add_argument("--horde", type=float, default=1, help="떼의 크기 배수 (0.8 쉬움, 1.2 어려움)")
    ap.add_argument("--triggers", metavar="파일", help="트리거 글과 변수 표를 따로 남길 파일")
    return ap


def keep_rejected(b, path):
    """거절된 설계의 지형과 자리를 눈으로 보게 남긴다. 놀 수 있는 맵이 아니다."""
    d = b.d
    b.c.set_map_name("쓰지 마세요 (검사에 떨어진 맵)", "지형을 보려고 남긴 파일입니다. 규칙이 들어 있지 않습니다.")
    for i, at in enumerate(d["starts"], 1):
        b.raw("Start Location", at, i)
    for x in [*d["boxes"], *d["props"]]:
        b.raw(x["unit"], x["at"], 12)
    for at in d["gates"]:
        b.raw(d["units"][d["foes"][0]], at, 8)
    b.raw(BEACON, d["rescue"], 7)
    b.c.run("roundtrip", b.c.path)
    os.replace(b.c.path, path)
    print(f"거절된 지형을 남겼습니다: {path} (자리를 눈으로 보는 용도입니다)")


def main(argv=None):
    args = parser().parse_args(argv)
    if not args.design:
        raise SystemExit(GUIDE)
    if not args.out and not args.check:
        raise SystemExit("만들 맵의 이름을 적으세요. 품질만 재려면 --check 를 붙입니다.")
    d = load(args.design, args.add, args.unit, args.horde, args.set)
    rep = quality.Report()                                         # 어긋난 것을 끝까지 모아 한 번에 알려 준다
    quality.check_form(d, rep)
    out = args.out or os.path.join(os.environ.get("TMPDIR", "/tmp"), f"zombie-check-{os.getpid()}.scx")
    part = os.path.splitext(out)[0] + ".part.scx"                  # 다 통과해야 진짜 이름으로 바꾼다
    try:
        b = Builder(part, d)
        quality.raw_stats(b.c)
        quality.check_units(d, b.stats, rep)
        quality.check_sounds(d, b.c, rep)
        b.terrain()
        try:
            plan, _notes = quality.check_map(d, b, rep)
            quality.check_play(d, b.stats, rep)
            rep.finish()
        except quality.Bad:
            if args.keep_rejected:
                keep_rejected(b, os.path.splitext(out)[0] + ".쓰지마세요.scx")
            raise
        d["_count"] = collections.Counter(role for role, _at in plan)
        for line in rep.notes:
            print("  " + line)
        if args.check:
            return
        b.decorate(quality.keep_clear(d, plan))
        quality.check_paths(d, b)
        d["_stash"] = quality.stash(d, quality.Ground(d, b))       # 장식까지 놓은 땅에서 고른다
        b.settings()
        b.buttons()
        b.objects(plan)
        quality.check_fit(d, b)
        b.locations()
        extra = []
        for path in args.extra_triggers:
            with open(path, encoding="utf-8") as f:
                extra.append(f.read())
        text, maker = b.script(extra)
        if args.triggers:
            with open(args.triggers, "w", encoding="utf-8") as f:
                f.write(text)
            with open(args.triggers + ".vars", "w", encoding="utf-8") as f:
                f.write("".join(f"{k}\t{v}\n" for k, v in maker.var.items()) + "빈 칸\t" + ", ".join(maker.free) + "\n")
        quality.check_saved(d, b.c)
        for line in spawn_spots.nudge(part):                       # 벽 그림이 만들 때마다 달라 주인공 자리가 걸릴 수 있다
            print("  " + line)
        if not b.c.roundtrip():
            raise SystemExit("저장본을 다시 열었더니 달라졌습니다.")
        info = b.c.info()
        os.replace(part, out)
        if maker.dark:
            print(f"이 맵은 EUD 를 씁니다(eud_night). 밤마다 units.dat 의 시야 {len(maker.dark)}자리를 {d['options']['eud_night']['sight']}타일로 줄이고 낮에 되돌립니다. "
                  "게임 판본을 타니 대상 게임에서 해 보세요.")
        if maker.gear:
            print(f"이 맵은 EUD 를 씁니다(eud_gear). 장비를 주우면 업그레이드 단계 {d['players'] * len(maker.gear)}자리에 1을 더합니다. 게임 판본을 타니 대상 게임에서 해 보세요.")
        print(f"{out}: {info['width']}x{info['height']}, 사람 {d['players']}명, 트리거 {info['triggers']}개, 유닛 {info['units']}개")
    finally:
        if os.path.exists(part):
            os.unlink(part)


if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        sys.exit(str(e))
