#!/usr/bin/env python3
"""약올리기의 골격. 설계 파일을 받아 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check                 # 맵을 내보내지 않고 검사만
    python3 recipe.py --design 설계.json out.scx --keep-refused  # 재지 않고 눈으로 볼 맵만 만든다

골격에 있는 것: 두 편의 다른 할 일, 돈줄, 상점, 서로 방해하기, 빈 편을 맡는 컴퓨터, 검사.
설계에서 오는 것: 인원, 지형, 유닛, 물건, 도중에 일어나는 일, 끝맺음, 난이도, 글. 정하는 차례는 NOTES.md 에 있다. EUD 는 쓰지 않는다."""
from __future__ import annotations

import argparse
import collections
import json
import os
import random
import re
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import play  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import spawn_spots  # noqa: E402
import tiles as squares  # noqa: E402
from design import (INSIDES, LEVELS, PAD_BEACONS, PLACES, SHOP_BEACON, SIDES, SPELLS, TIMER_UNIT, UPGRADES, Design, Refused, foot,  # noqa: E402
                    copy_problems, plain, plan_problems, read, rich)
from scmap import Cli, CliError  # noqa: E402

MAKERS = [0, 1, 2, 3, 5, 7, 8, 9, 11, 12, 14, 32, 34, 37, 38, 39, 41, 42, 43, 44, 45, 46, 47, 50, 58, 60, 61, 62, *range(64, 73), 83, 84, 103, *range(106, 126), *range(130, 150), *range(154, 173)]     # 버튼으로 만들 수 있는 것들
FRAMES = 1 / 0.042


class Builder:
    def __init__(self, path, D):
        self.c, self.D, self.d, self.samples, self.spread = Cli(path), D, D.d, {}, {}
        self.w, self.h = D.size
        self.g = D.d["ground"]
        self.blank(self.c, self.g["wall"])
        self.ids = {int(k): v for k, v in json.loads(self.c.run("unit-stats", self.c.install, "--json")).items()}
        self.stats = play.by_name({str(k): v for k, v in self.ids.items()})
        self.number = {v["name"]: k for k, v in self.ids.items()}

    def blank(self, c, terrain, size=None):
        w, h = size or (self.w, self.h)
        c.run("new", c.path, str(w), str(h), str(self.g["tileset"]), "--install", c.install, "--terrain", str(terrain))

    # -- 지형 ----------------------------------------------------------
    @staticmethod
    def strokes(rect, kind):
        a, b, w, h = rect
        return [(x, y, kind, 1) for y in range(b, b + h) for x in range(a - a % 2, a + w, 2) if (x // 2 + y) % 2 == 0]

    def fitted(self, rect, floor):
        """칠한 네모보다 바닥이 번지는 만큼 미리 뺀다. 벽과 바닥 짝마다 다르므로 한 번 칠해 보고 잰다."""
        if floor not in self.spread:
            with tempfile.TemporaryDirectory() as tmp:
                c = Cli(os.path.join(tmp, "one.scx"))
                self.blank(c, self.g["wall"], (64, 64))
                w, h, spots = 14, 12, [(8, 8), (38, 8), (8, 38), (38, 38)]
                c.isom_batch([s for x, y in spots for s in self.strokes((x, y, w, h), floor)])
                scmap.settle_tile_variants(c, self.g["tileset"], 1)
                grid = scmap.walk_grid(c, self.g["tileset"], 0, 0, 64, 64)
            solid = lambda x, y: 0 <= x < 64 and 0 <= y < 64 and sum(grid[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4)) >= 12

            def far(x, y, dx, dy):
                n = 0
                while n < 20 and solid(x, y):
                    x, y, n = x + dx, y + dy, n + 1
                return n - 1
            mid = lambda v: sorted(v)[len(v) // 2]
            four = [(mid([far(x + 7, y + k, -1, 0) for k in range(3, 9)]) - 7, mid([far(x + k, y + 6, 0, -1) for k in range(4, 10)]) - 6,
                     mid([far(x + 7, y + k, 1, 0) for k in range(3, 9)]) - (w - 8), mid([far(x + k, y + 6, 0, 1) for k in range(4, 10)]) - (h - 7)) for x, y in spots]
            self.spread[floor] = [max(-1, min(3, mid(list(side)))) for side in zip(*four)]
        (x, y, w, h), (left, top, right, low) = rect, self.spread[floor]
        return x + left, y + top, max(2, w - left - right), max(2, h - top - low)

    def terrain(self):
        g, pads = self.g, [[p["rect"][0] + 1, p["rect"][1] + 1, p["rect"][2] - 2, p["rect"][3] - 2] for p in self.D.pads]
        square = squares.cells(g.get("rect", []))
        flat = lambda r: (r[0] + r[2] // 2, r[1] + r[3] // 2) in square                   # 네모로 깐 땅 위의 무늬는 네모로
        spots = [(p["rect"], p["terrain"]) for p in g.get("patches", [])] + [(r, g["mat"]) for r in pads]
        if g.get("areas"):
            self.c.isom_batch([s for a in g["areas"] for s in self.strokes(self.fitted(a, g["floor"]), g["floor"])])
            brush = [s for r, kind in spots if not flat(r) for s in self.strokes(r, kind)]
            if brush:
                self.c.isom_batch(brush)
        scmap.settle_tile_variants(self.c, g["tileset"], os.environ.get("SPLASH_SEED", 7))
        if square:
            T, grid = squares.Tiles(scmap, self.c, g, self.d["concept"]), self.c.tiles(0, 0, self.w, self.h)
            try:
                mine = T.paint(grid, self.w, self.h, squares.cells(g.get("areas", [])))
                for r, kind in spots:
                    if flat(r):
                        T.fill(grid, r, kind, mine)
            except ValueError as e:
                raise Refused([("지형", "ground", str(e))])
            self.c.paste_tiles(0, 0, grid)
            self.c._tile_grid = None
        # 처음부터 놓이는 건물 밑은 평평하게 한다. 상점 안과 시민 마당이다
        for unit, at, _own in self.buildings():
            if any(self.c._prop_at(*t) is None or not self.c._prop_at(*t)[2] for t in self.feet(unit, at)):
                self.c.stamp_footprint(unit, *self.anchor(unit, at))
        if g["dress"]:
            self.dress()

    def dress(self):
        """바위와 풀을 뿌린다. 땅에는 걸을 수 있는 것만, 벽 지형에는 아무거나 놓는다. 돈줄, 길막, 상점은 비워 둔다."""
        ts, rng, D = self.g["tileset"], random.Random(f"dress-{self.d['concept']}"), self.D
        kinds, walk, wall = scmap.group_terrain_name(ts), scmap.doodad_walk_table(ts), {v: k for k, v in self.c.terrain_types().items()}.get(self.g["wall"])
        grid, pool = self.c.tiles(0, 0, self.w, self.h), collections.defaultdict(list)
        for k in self.c.doodad_catalogue():
            if k["w"] * k["h"] <= 16 and (k["kind"] == wall or walk.get(k["id"], {}).get("walk")):
                pool[k["kind"]].append(k)
        keep = [r for r in D.places().values() if r[2] * r[3] < 200] + list(self.d["shops"].values()) + [self.d["den"]] + [[x - 3, y - 4, 7, 7] for x, y in self.d["homes"]]
        used, rows = {t for r in keep for t in self.box([int(r[0]) - 1, int(r[1]) - 1, int(r[2]) + 2, int(r[3]) + 2])}, []
        for _ in range(4000):
            if len(rows) >= self.g["dress"]:
                break
            x, y = rng.randrange(1, self.w - 5), rng.randrange(1, self.h - 5)
            kind = kinds.get(grid[y][x] >> 4)
            if kind not in pool:
                continue
            k = rng.choice(pool[kind])
            cells = {(x + i, y + j) for i in range(k["w"]) for j in range(k["h"])}
            if cells & used or any(b >= self.h or a >= self.w or kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
                continue
            rows.append(f"doodad {x * 32 + k['w'] * 16} {y * 32 + k['h'] * 16} {k['id']} 0 1")
            used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
        if rows:
            self.paste(rows)

    def feet(self, unit, at):
        """왼쪽 위 타일 at 에 놓인 건물이 덮는 타일."""
        st = self.stats[unit]
        return [(at[0] + i, at[1] + j) for i in range(st["place_w"]) for j in range(st["place_h"])]

    def anchor(self, unit, at):
        st = self.stats[unit]
        return at[0] + st["place_w"] // 2, at[1] + st["place_h"] // 2

    def buildings(self):
        """[(유닛, 왼쪽 위 타일, 주인)] 처음부터 놓이는 건물"""
        D, out = self.D, []
        for side in SIDES:
            x, y = self.d["shops"][side][:2]
            people = list(D.seats(side))
            for k, unit in enumerate(D.works(side)):  # 업그레이드 건물은 종류마다 한 줄, 사람마다 하나
                out += [(unit, (x + 1 + 4 * i, y + 1 + 4 * k), p) for i, p in enumerate(people)]
                if unit.startswith("Protoss"):       # 사람마다 제 건물 바로 아래에 제 파일런
                    out += [("Protoss Pylon", (x + 1 + 4 * i, y + 3 + 4 * k), p) for i, p in enumerate(people)]
            wide = x + 1 + (4 * len(people) if D.works(side) else 0)
            for k, need in enumerate(D.needs(side)): # 가지고만 있으면 된다. 사람마다 하나씩, 한자리에 겹쳐 둔다
                out += [(need, (wide + 4 * k, y + 1), p) for p in people]
        return out + ([(D.shelter["unit"], (at[0] - foot(D.shelter["unit"])[0] // 2, at[1] - foot(D.shelter["unit"])[1] // 2), i + 1) for i, at in enumerate(self.d["homes"])] if D.shelter else [])

    def walk(self):
        """(미니타일 걷기 표, 걸을 수 있는 타일 묶음). 놓인 장식 건물은 막힌 것으로 친다."""
        self.c._tile_grid = None
        grid = scmap.walk_grid(self.c, self.g["tileset"], 0, 0, self.w, self.h)
        for s in [*self.d.get("scenery", []), *self.D.portals]:
            for tx, ty in self.feet(s["unit"], s["at"]):
                for my in range(ty * 4, ty * 4 + 4):
                    grid[my][tx * 4:tx * 4 + 4] = [0] * 4
        tiles = {(x, y) for y in range(self.h) for x in range(self.w) if all(grid[y * 4 + j][x * 4 + i] for i in (1, 2) for j in (1, 2))
                 and sum(grid[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4)) >= 12}
        return grid, tiles

    def buildable(self, x, y):
        p = self.c._prop_at(x, y)
        return bool(p and p[2])

    @staticmethod
    def spreadout(start, tiles, shut=()):
        """start 에서 걸어 닿는 타일마다 걸음 수."""
        got, edge = ({start: 0}, [start]) if start in tiles and start not in shut else ({}, [])
        while edge:
            new = []
            for x, y in edge:
                for t in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if t in tiles and t not in got and t not in shut:
                        got[t] = got[x, y] + 1
                        new.append(t)
            edge = new
        return got

    def ground_problems(self, tiles):
        D, d, bad = self.D, self.d, []
        say = lambda where, why: bad.append(("지형", where, why))
        snap = lambda at: tuple(at) if tuple(at) in tiles else next((t for r in (1, 2) for t in sorted((at[0] + i, at[1] + j) for i in range(-r, r + 1) for j in range(-r, r + 1)) if t in tiles), None)
        x, y, w, h = d["den"]
        den, gate = snap((x + w // 2, y + h // 2)), snap(d["gate"])
        if not den or not gate:
            return [("지형", "den, gate", "한가운데가 막혔습니다. 바닥(ground.areas)을 넓히세요.")]
        wide, tall = D.room()
        doors = {t for row in d["den_doors"] for t in self.box(D.cover(row, 0))}
        field, home = self.spreadout(gate, tiles), self.spreadout(den, tiles, doors)
        if den not in field:
            say("ground.areas", "술래 자리에서 시민 마당까지 길이 없습니다.")
        if gate in home:
            say("den_doors", "문을 닫아도 술래가 샙니다. at, to 를 벽 안쪽까지 길게 그으세요. 술래 방이 다른 방이나 길과 붙어 버렸는지도 렌더로 보세요.")
        for i, p in enumerate(D.pads):
            a, b, c, e = p["rect"]
            mid = snap((a + c // 2, b + e // 2))
            if not mid or mid not in field:
                say(f"pads[{i}]", f"{p['rect']} 에 걸어갈 수 없습니다.")
            elif p["side"] == "citizen" and D.shelter and not any(all(self.buildable(a + i + k, b + j + m) for k in range(wide) for m in range(tall)) for i in range(-1, c - wide + 2) for j in range(-1, e - tall + 2)):
                say(f"pads[{i}]", f"은신처를 지을 자리({wide}x{tall})가 없습니다. 짓기 되는 바닥을 고르거나 넓히세요.")
        shops = {}
        for side, (a, b, c, e) in d["shops"].items():
            got = self.spreadout(snap(D.shop_wait(side)) or (0, 0), tiles)
            shops[side] = got
            if not got:
                say(f"shops.{side}", "고르는 유닛이 설 자리가 막혔습니다.")
            elif gate in got or den in got:
                say(f"shops.{side}", "상점이 싸우는 땅과 이어졌습니다. 네 칸 넘게 떼세요.")
            for i, (u, v) in enumerate(D.shop_rows(side)):
                if not any(t in got for t in self.box([u, v + 2, 3, 2])):
                    say(f"goods.{side}[{i}]", f"비콘 {[u, v + 2]} 에 걸어갈 수 없습니다. 상점을 넓히세요.")
        # 길막은 막아야 하고, 양쪽에 걸을 땅이 있어야 한다
        for k, row in enumerate(D.barriers):
            shut = set(self.box(D.cover(row, row["kind"])))
            a, b, c, e = D.cover(row, row["kind"])
            across = [(a + c // 2, b - 2), (a + c // 2, b + e + 1)] if c >= e else [(a - 2, b + e // 2), (a + c + 1, b + e // 2)]
            one, two = map(snap, across)
            if not one or not two:
                say(f"barriers[{k}]", f"{row['at']}~{row['to']} 의 양쪽에 길이 없습니다. 길을 가로질러 그으세요.")
            elif self.spreadout(one, tiles, shut).get(two, 999) < 12:
                say(f"barriers[{k}]", f"{row['at']}~{row['to']} 를 세워도 옆으로 샙니다. at, to 를 벽 안쪽까지 길게 그으세요.")
        for k, t in enumerate(D.traps):
            a, b, c, e = t["nook"]
            m = t["mouth"]
            inner, plug = snap((a + c // 2, b + e // 2)), {(m[0] + i, m[1] + j) for i in range(-2, 3) for j in range(-2, 2)}
            if not inner or gate in self.spreadout(inner, tiles, plug):
                say(f"traps[{k}].mouth", "입구에 은신처를 지어도 막히지 않습니다. 입구 길을 네다섯 칸 너비로 좁히세요. 함정 방이 옆 땅과 붙어 다른 길이 생겼는지도 렌더로 보세요.")
            if not any(all(self.buildable(m[0] + i + a_, m[1] + j + b_) for a_ in range(3) for b_ in range(2)) for i in (-2, -1, 0) for j in (-1, 0)):
                say(f"traps[{k}].mouth", "입구에 은신처를 지을 수 없는 바닥입니다.")
        kept = [(f"pads[{i}]", p["rect"]) for i, p in enumerate(D.pads)] + [(f"homes[{i}]", [x - 1, y - 3, 3, 4]) for i, (x, y) in enumerate(d["homes"])]
        kept += [("gate", [d["gate"][0] - 1, d["gate"][1] - 1, 3, 3]), ("den", d["den"]), *[(f"shops.{s}", r) for s, r in d["shops"].items()], *[(f"traps[{k}]", t["nook"]) for k, t in enumerate(D.traps)]]
        for i, p in enumerate(D.portals):           # 들어가는 곳은 그 편이 걸어 닿아야 하고, 나오는 곳은 걸을 수 있어야 한다
            mouth, out = [t for t in map(tuple, self.box([int(v) for v in D.places()[f"portal {i}"]])) if t in tiles], snap(p["to"])
            base = self.spreadout(den if p["side"] == "tagger" else gate, tiles)
            if not out or not any(t in base for t in mouth):
                say(f"portals[{i}]", "포탈에 걸어가 닿을 수 없거나 나오는 자리가 막혔습니다.")
        for i, r in enumerate(D.loot):
            if snap(r["at"]) not in field and not any(t in field for t in self.box([r["at"][0] - 2, r["at"][1] - 2, 5, 5])):
                say(f"loot[{i}]", "걸어가 닿을 수 없습니다.")
        for i, s in enumerate([*d.get("scenery", []), *D.portals]):
            feet = set(self.feet(s["unit"], s["at"]))
            over = [name for name, r in kept if feet & set(self.box(r))]
            where = f"scenery[{i}].at" if "side" not in s else f"portals[{D.portals.index(s)}].at"
            if over:
                say(where, f"{', '.join(over)} 을 덮습니다. 옮기세요.")
            elif not all(self.c._prop_at(*t) and self.c._prop_at(*t)[1] for t in feet):
                say(where, f"{s['at']} 이 벽이나 물에 걸칩니다. at 은 건물의 왼쪽 위 타일입니다.")
        for i, g in enumerate(D.goals):
            if g["kind"] == "guard" and not any(t in field for t in self.box([g["at"][0] - 3, g["at"][1] - 3, 7, 7])):
                say(f"rules.goals[{i}].at", "걸어서 닿을 수 없습니다.")
        land = len(tiles) / self.w / self.h
        if land < .34:
            say("ground.areas", f"걸을 수 있는 땅이 {land:.0%} 입니다. 34% 아래면 게임이 튕길 수 있다는 옛 보고가 있습니다. 길을 넓히거나 맵을 줄이세요.")
        far = sorted(field.get(snap((p["rect"][0] + p["rect"][2] // 2, p["rect"][1] + p["rect"][3] // 2)), 0) for p in D.pads if p["side"] == "citizen")
        if far and far[-1] < 40:
            D.note("pads", "pads", "시민 돈줄이 모두 마당 가까이에 있습니다. 가까이서 조금 벌지, 멀리서 많이 벌지 고민이 없습니다.")
        return bad

    @staticmethod
    def box(rect):
        x, y, w, h = rect
        return [(x + i, y + j) for i in range(w) for j in range(h)]

    # -- 놓기 -----------------------------------------------------------
    def objects(self):
        """유닛과 로케이션을 한 번에 붙인다. [유닛, 왼쪽 위 타일(건물) 또는 픽셀(유닛), 주인, 무적]"""
        D, d, rows = self.D, self.d, []

        def put(unit, x, y, own, still=False):
            rows.append(f"unit {int(x)} {int(y)} {self.number[unit]} {own - 1} 100 100 100 0 0 {16 if still else 0} -1 nydus")
        px = lambda t: (t[0] * 32 + 16, t[1] * 32 + 16)

        def build(unit, at, own, still=True):
            st = self.stats[unit]
            put(unit, at[0] * 32 + st["place_w"] * 16, at[1] * 32 + st["place_h"] * 16, own, still)
        for i, at in enumerate(d["homes"]):
            put("Start Location", *px(at), i + 1)
            for n in range(D.people["civilian"]["start"]):
                put(D.civilian, px(at)[0] + 20 * n, px(at)[1] - 64, i + 1)
        x, y, w, h = d["den"]
        middle = px((x + w // 2, y + h // 2))
        for i, p in enumerate(D.seats("tagger")):
            put("Start Location", *middle, p)
            put(D.hero, middle[0] + (i % 3 - min(2, D.T - 1) / 2) * 44, middle[1] + i // 3 * 44, p)
        if not D.full:
            put("Start Location", *middle, 8)
        for side in SIDES:
            u, v = px(D.shop_wait(side))
            for i, p in enumerate(D.seats(side)):
                put(D.picker, u + (i - (len(D.seats(side)) - 1) / 2) * 24, v, p, True)
        for unit, at, own in self.buildings():
            build(unit, at, own, not D.shelter or unit != D.shelter["unit"])
        for p in D.pads:                             # 비콘은 돈줄 왼쪽에 붙인다. 오른쪽은 벙커 자리다
            a, b, c, e = p["rect"]
            build(PAD_BEACONS[p["side"]][p["grade"]], (a, b + (e - 2) // 2), 12)
        for side in SIDES:
            for g, (a, b) in zip(D.goods[side], D.shop_rows(side)):
                build(SHOP_BEACON, (a, b + 2), 12)
                put(D.show(side, g), a * 32 + 48, b * 32 + 30, 12, True)
        kinds = d["barrier_kinds"]
        for row, kind, still in [(r, r["kind"], False) for r in D.barriers] + [(r, 0, True) for r in d["den_doors"]]:
            bw, bh = foot(kinds[kind]["unit"])
            for a, b in D.line(row, kind):
                build(kinds[kind]["unit"], (a - bw // 2, b - bh // 2), 12, still)
        for s in [*d.get("scenery", []), *D.portals]:
            build(s["unit"], s["at"], 12)
        for r in D.loot:
            if r["how"] == "pick":
                put(r["unit"], *px(r["at"]), 12, True)
            else:
                st = self.stats[r["unit"]]
                build(r["unit"], (r["at"][0] - st["place_w"] // 2, r["at"][1] - st["place_h"] // 2), 12, False)
        for g in D.goals:
            if g["kind"] == "guard":
                st = self.stats[g["unit"]]
                build(g["unit"], (g["at"][0] - st["place_w"] // 2, g["at"][1] - st["place_h"] // 2), 12, False)
        for side in SIDES:                           # 처음부터 봐야 하는 곳만 밝힌다. 나머지는 가 봐야 보인다
            on = D.rules["sight"][side]
            spots = [D.shop_wait(side), *[(a + 1, b + 2) for a, b in D.shop_rows(side)[::2]]] if "shop" in on else []
            spots += ([*d["homes"], d["gate"]] if side == "citizen" else [(x + w // 2, y + h // 2)]) if "home" in on else []
            spots += [(p["rect"][0] + p["rect"][2] // 2, p["rect"][1] + p["rect"][3] // 2) for p in D.pads if p["side"] == side] if "pads" in on else []
            spots += [(t["nook"][0] + t["nook"][2] // 2, t["nook"][1] + t["nook"][3] // 2) for t in D.traps] if "traps" in on else []
            spots += [g["at"] for g in D.goals if g["kind"] == "guard"] if "guard" in on else []
            for p in D.seats(side):
                for k, a in enumerate(spots):
                    if not any(abs(a[0] - b[0]) + abs(a[1] - b[1]) < 6 for b in spots[:k]):
                        put("Map Revealer", *px(a), p)
        for name, (a, b, c, e) in D.places().items():
            rows.append(f"location {int(a * 32)} {int(b * 32)} {int((a + c) * 32)} {int((b + e) * 32)} 0 {name}")
        if len(D.places()) > PLACES:
            raise Refused(f"로케이션이 {len(D.places())}개라 {PLACES}개를 넘습니다. pads 나 barriers 를 줄이세요.")
        self.paste(rows)
        for side in SIDES:
            if "all" in D.rules["sight"][side]:
                for p in D.seats(side):
                    self.c.edit("scenario", "revealers", self.c.path, "--owner", str(p), "--spacing", "14")

    def paste(self, rows):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.objects")
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"splash-objects 1\n{self.w} {self.h}\n" + "\n".join(rows) + "\n")
            self.c.edit("object", "paste", self.c.path, "0", "0", path, "--install", self.c.install)

    # -- 설정 -----------------------------------------------------------
    def settings(self):
        c, t = self.c, self.D.d["text"]
        c.set_map_name(plain(t["title"]), plain(t["description"], **self.D.values()))
        D = self.D
        for n in range(1, 9):
            side = "citizen" if n <= D.C else "tagger" if n <= D.C + D.T else None
            c.edit("player", "set", c.path, str(n), "--race", self.race(D.hero) if side == "tagger" else self.race(D.civilian) if side else "테란",
                   "--slot", "열림" if side else "컴퓨터" if n == 8 else "사용 안 함", "--force", "1" if side == "citizen" else "2" if side == "tagger" else "3" if n == 8 else "4")
        for n, key in ((1, "citizens"), (2, "taggers"), *([] if D.full else [(3, "computer")])):
            c.edit("force", "set", c.path, str(n), "--name", plain(t[key]), "--allied-victory", "on" if n < 3 else "off", "--shared-vision", "on" if n < 3 else "off",
                   "--randomize-start", "off", "--random-allies", "on" if n < 3 else "off")      # 이름과 달리 "같은 세력은 동맹으로 시작" 이다

    def race(self, unit):
        return {1: "저그", 2: "테란", 4: "프로토스"}.get(self.stats[unit]["staredit_group"] & 7, "테란")

    def define(self, unit, name, spec, cost=(0, 0), can="none"):
        """능력치와 이름. 기본값을 꺼야 지은 이름이 게임에 나온다."""
        row = self.stats[unit]
        self.c.edit("unitdef", "set", self.c.path, unit, "--default", "off", "--name", plain(name), "--hp", str(spec.get("hp", row["hp"])), "--shields", str(spec.get("shields", 0 if "hp" in spec else row["shields"])),
                    "--armor", str(spec.get("armor", 0 if "hp" in spec else row["armor"])), "--minerals", str(cost[0]), "--gas", "0", "--build-time", str(max(1, round(cost[1] * FRAMES))),
                    "--uses-default", "none", "--buildable", can)

    def abilities(self):
        D, d, c = self.D, self.d, self.c
        P, done, price = D.people, set(), {}
        for side in SIDES:                           # 사기 전에 값이 보이게 이름에 적는다
            for g in D.goods[side]:
                price[D.show(side, g)] = plain(self.d["text"]["price"], 이름=plain(D.good_name(g, side)), 값=f"{g['price']}(쓸 때마다 +{g['rise']})" if "rise" in g else g["price"])
        for _w, unit, spec, name in D.specs():
            self.define(unit, price.pop(unit, name), spec)
            done.add(unit)
        if D.shelter:
            B = D.shelter
            self.define(B["unit"], B["name"], B, (B["price"], B["seconds"]), ",".join(map(str, D.seats("citizen"))) if any(g["kind"] == "builder" for g in D.goods["citizen"]) else "none")
            if D.powered():                          # 파일런 곁에만 지어지는 은신처다. 일꾼이 파일런을 공짜로 짓는다
                self.define("Protoss Pylon", P["needed"], {}, (0, 1), ",".join(map(str, D.seats("citizen"))))
                done.add("Protoss Pylon")
        for k in [*d["barrier_kinds"], *[r for r in D.loot if r["how"] == "break"], *[g for g in D.goals if g["kind"] == "guard"]]:
            self.define(k["unit"], k["name"], k)
        for unit, name in [*price.items(), (D.picker, P["picker"]["name"]), (SHOP_BEACON, P["shop"]), *[(b, P["needed"]) for s in SIDES for b in (*D.needs(s), *D.power(s)) if b != "Protoss Pylon" or not D.powered()], *[w for s in SIDES for w in D.works(s).items()],
                           *[(u, n) for s in SIDES for u, n in zip(PAD_BEACONS[s], d["pay"]["names"][s])], *[(s["unit"], s["name"]) for s in [*d.get("scenery", []), *D.portals, *[r for r in D.loot if r["how"] == "pick"]]]]:
            self.define(unit, name, {})
            done.add(unit)
        done |= {k["unit"] for k in d["barrier_kinds"]} | {r["unit"] for r in D.loot} | ({D.shelter["unit"]} if D.shelter else set())
        for side in SIDES:                           # 안에 든 유닛은 그 편만 공짜로 채운다
            for _w, unit, spec, name in D.specs():
                if unit in INSIDES and any(unit == g.get("unit") for g in [*D.goods[side], *D.combos[side], *([{"unit": D.hero}, *D.computer["taggers"]] if side == "tagger" else [])]):
                    row = self.stats[INSIDES[unit]]
                    self.define(INSIDES[unit], name, {"hp": row["hp"], "shields": row["shields"], "armor": row["armor"]}, (0, 5), ",".join(map(str, D.seats(side))) if spec.get("hangar") else "none")      # hangar 를 안 적으면 트리거가 채운다(rules.keep)
                    done.add(INSIDES[unit])
        for n in MAKERS:                             # 버튼은 은신처 짓기 하나만 남긴다
            if self.ids[n]["name"] not in done:
                c.edit("unitdef", "set", c.path, str(n), "--uses-default", "none", "--buildable", "none")
        c.run("unitdef", "sync-weapons", c.path, c.install, "--in-place")       # 피해를 적기 전에 돌린다. 뒤에 돌리면 덮인다
        cast = {side: {SPELLS[k] for g in [*D.goods[side], *D.combos[side]] for k in g.get("spells", [])} for side in SIDES}
        for side in SIDES:                           # 러커는 땅에 묻혀야 때린다
            if "Zerg Lurker" in [g.get("unit") for g in [*D.goods[side], *D.combos[side]]] + [D.hero if side == "tagger" else D.civilian]:
                cast[side].add(11)
        for tech in range(44):                       # 마법은 적은 것만, 그 편에게 처음부터 연다
            own = ",".join(str(p) for side in SIDES if tech in cast[side] for p in D.seats(side)) or "none"
            c.edit("tech", "set", c.path, str(tech), "--uses-default", "none", "--available", own, "--researched", own)
        for n, (energy, hangar) in enumerate(D.presets()):
            c.edit("preset", "set", c.path, str(n), "--hp", "100", "--shield", "100", "--energy", str(energy), "--hangar", str(hangar))
        open_ = {UPGRADES[u["kind"]][0]: u for s in SIDES for u in d["upgrades"][s]}
        for n, u in open_.items():                   # 적지 않았으면 0단계에서 시작한다. 2단계부터 있어야 하는 건물은 상점 줄에 놓여 있다
            c.edit("upgrade", "set", c.path, str(n), "--default-costs", "off", "--minerals", str(u["price"]), "--mineral-factor", str(u["step"]), "--gas", "0", "--gas-factor", "0",
                   "--time", str(D.wait(u)), "--time-factor", "0", "--start-level", str(u.get("start", 0)), "--max-level", str(D.most(u)))
        for other in range(61):                      # 안 여는 업그레이드는 없앤다
            if other not in open_:
                c.edit("upgrade", "set", c.path, str(other), "--start-level", "0", "--max-level", "0")

    def damage(self):
        """무기 피해와 업그레이드마다 오르는 값을 적는다. CLI 에 이 명령이 없어 CHK 의 UNIx 를 고쳐 다시 싼다."""
        with tempfile.TemporaryDirectory() as tmp:
            chk, new = os.path.join(tmp, "a.chk"), os.path.join(tmp, "a.scx")
            self.c.run("chk", self.c.path, chk)
            with open(chk, "rb") as f:
                raw = bytearray(f.read())
            pos = 0
            while pos + 8 <= len(raw):
                size = struct.unpack_from("<i", raw, pos + 4)[0]
                if raw[pos:pos + 4] == b"UNIx":
                    for weapon, (hit, bonus) in self.weapons().items():
                        struct.pack_into("<H", raw, pos + 8 + 3648 + 2 * weapon, hit)
                        struct.pack_into("<H", raw, pos + 8 + 3648 + 260 + 2 * weapon, bonus)
                pos += 8 + size
            with open(chk, "wb") as f:
                f.write(raw)
            self.c.run("roundtrip", chk, new)
            shutil.copyfile(new, self.c.path)

    def weapons(self):
        out = {}
        for _w, unit, spec, _n in self.D.specs():
            row = self.stats[unit]
            turret = self.ids.get(row["subunit1"], {}) if row["subunit1"] != 228 else {}
            held = self.ids[self.number[INSIDES[unit]]] if unit in INSIDES else {}
            for part in (row, turret, held):
                for key in ("ground_weapon", "air_weapon"):
                    if part.get(key, 130) < 130:
                        if key == "ground_weapon" or part[key] not in out:
                            out[part[key]] = (spec.get("damage", 0), spec.get("bonus", 0))
        return out

    def script(self, extra=()):
        S = rules.Script(self.D)
        text = S.build()
        for path in extra:
            with open(path, encoding="utf-8") as f:
                text += rules.SEP + rules.tokens(f.read().strip(), self.D)
        for i, name in enumerate(dict.fromkeys(re.findall(r'(?:Set )?Switch\("([^"]+)"', text)), 1):
            self.c.edit("switch", "name", self.c.path, str(i), name)
        self.c.apply_triggers(text)
        t, v = self.d["text"], self.D.values()
        acts = [f'Mission Objectives("{rich(t["goals_citizen"], **v)}\\n\\n{rich(t["goals_tagger"], **v)}")', f'Show Portrait("{self.D.civilian}", 0)', f'Show Portrait("{self.D.hero}", 1)']
        for line in t["briefing"]:
            acts += [f'Text Message("{rich(line, **v)}", 5000)', "Wait(5000)"]
        self.c.apply_briefing('Briefing("All players"){\n' + "".join(f"\t{a};\n" for a in acts) + "}")
        return text

    def sound_problems(self):
        bad = []
        for key, (path, _ms) in self.d["sounds"].items():
            try:
                if path.lower().startswith("staredit"):
                    raise CliError("맵에 넣는 소리")
                self.c.run("has-asset", self.c.install, path)
            except CliError:
                bad.append(("소리", f"sounds.{key}", f"설치본에 {path} 가 없습니다. 스타에 원래 있는 소리를 splash-cli has-asset 으로 찾아 적으세요."))
        return bad

    def fact_problems(self):
        """설치본의 값으로 유닛이 그 역할을 할 수 있는지 본다. 유닛을 목록으로 막지 않는다."""
        bad = []
        blind = []
        for side in SIDES:                           # 방어는 바탕 값에 단계를 더한다. OpenBW 의 셈은 안 넘치지만 게임에서는 못 봐서 한 바이트(255) 안에 둔다
            for u in self.d["upgrades"][side]:
                n = UPGRADES[u["kind"]][0]
                for where, unit, spec, _n in self.D.specs():
                    if self.stats.get(unit, {}).get("armor_upgrade") == n and spec.get("armor", 0) + self.D.most(u) > 255:
                        bad.append(("유닛", where + ".armor", f"{u['kind']} {self.D.most(u)}단계를 더하면 255 를 넘습니다. 바탕 방어를 {255 - self.D.most(u)} 이하로 낮추세요."))
        for where, unit, spec, _n in self.D.specs():
            st = self.stats.get(unit)
            if not st:
                bad.append(("유닛", where, f"{unit} 이라는 유닛이 없습니다."))
                continue
            armed = st["ground_weapon"] < 130 or st["air_weapon"] < 130 or unit in INSIDES
            if spec.get("damage") and not armed:
                bad.append(("유닛", where, f"{unit} 은 무기가 없습니다. damage 를 빼세요."))
            if armed and "damage" not in spec and where.startswith(("goods", "combos")):
                bad.append(("유닛", where + ".damage", f"{unit} 은 무기가 있습니다. 피해를 적으세요(안 싸우게 하려면 0)."))
            if spec.get("spells") and not st["spellcaster"]:
                bad.append(("유닛", where + ".spells", f"{unit} 은 마법을 못 씁니다."))
            if st["permanent_cloak"] or unit in INSIDES or not armed and where.startswith(("goods", "combos")):
                blind.append(_n)                     # 막지 않는다. 봇이 못 재는 것만 알린다
        if blind:
            self.D.notes.append(("난이도", f"{', '.join(blind)}의 난이도는 못 쟀습니다. 봇이 다룰 줄 모르는 유닛입니다."))
        return bad

    # -- 저장한 맵을 다시 읽어 설계와 견준다 -------------------------------------
    def saved_problems(self):
        D, d, bad = self.D, self.d, []
        with tempfile.TemporaryDirectory() as tmp:
            self.c.run("chk", self.c.path, os.path.join(tmp, "a.chk"))
            with open(os.path.join(tmp, "a.chk"), "rb") as f:
                raw = f.read()
        part, pos = {}, 0
        while pos + 8 <= len(raw):
            size = struct.unpack_from("<i", raw, pos + 4)[0]
            part[raw[pos:pos + 4]] = raw[pos + 8:pos + 8 + size]
            pos += 8 + size
        same = lambda where, want, got: want == got or bad.append(("저장", where, f"설계는 {want} 인데 맵에는 {got} 입니다."))
        x = part[b"UNIx"]
        used = D.C + D.T
        same("자리", (6,) * 8 if D.full else (6,) * used + (0,) * (7 - used) + (5,), tuple(v if v in (5, 6) else 0 for v in part[b"OWNR"][:8]))
        same("세력", (0,) * D.C + (1,) * D.T, tuple(part[b"FORC"][:used]))
        same("안 가 본 곳을 가림", {255}, set(part[b"MASK"]))
        for where, unit, spec, _n in D.specs() + ([("people.shelter", D.shelter["unit"], D.shelter, "")] if D.shelter else []) + [(f"barrier_kinds[{i}]", k["unit"], k, "") for i, k in enumerate(d["barrier_kinds"])]:
            u = self.number[unit]
            same(where, (0, spec["hp"] * 256, spec.get("shields", 0), spec.get("armor", 0)),
                 (x[u], struct.unpack_from("<I", x, 228 + 4 * u)[0], struct.unpack_from("<H", x, 1140 + 2 * u)[0], x[1596 + u]))
        for weapon, want in self.weapons().items():
            same(f"무기 {weapon} 의 피해", want, (struct.unpack_from("<H", x, 3648 + 2 * weapon)[0], struct.unpack_from("<H", x, 3908 + 2 * weapon)[0]))
        for side in SIDES:                           # 시작과 최대 단계가 적은 대로인가
            for u in d["upgrades"][side]:
                said = " ".join(self.c.run("upgrade", "get", self.c.path, str(UPGRADES[u["kind"]][0])).split())
                same(f"{u['kind']} 의 단계", f"시작 {u.get('start', 0)}, 최대 {D.most(u)}", next(iter(re.findall(r"기본 단계 : (시작 \d+, 최대 \d+)", said)), said))
        got = collections.Counter(struct.unpack_from("<H", part[b"UNIT"], k + 8)[0] for k in range(0, len(part[b"UNIT"]), 36))
        sold = lambda u: sum(D.show(side, g) == u for side in SIDES for g in D.goods[side])      # 진열한 것
        want = {D.hero: D.T + sold(D.hero), D.picker: used + sold(D.picker), SHOP_BEACON: sum(map(len, D.goods.values())), **({D.shelter["unit"]: D.C} if D.shelter else {})}
        for unit, n in want.items():
            same(f"놓인 {unit}", n, got[self.number[unit]])
        text = self.c.trigger_text()
        if "Memory" in text:
            bad.append(("저장", "트리거", "EUD 가 들어 있습니다."))
        return bad, text


# ------------------------------------------------------------------ 품질: 봇끼리 돌려 재기

ALONE = .2                             # 한 가지만 되풀이하는 버릇의 승률 상한
MID, BEST, PLAIN = (.65, .65), (.95, .95), ("normal", "normal")
HABITS = [("시민이 숨기만", ("hide", "normal"), True), ("시민이 돈줄 없이 총만", ("gun", "normal"), True),
          ("술래가 돈줄에만", ("normal", "farm"), False), ("술래가 아무것도 안 사고 돌격", ("normal", "rush"), False)]


def judge(D, stats, walk, workers=2, games=16):
    """(보고 글, 문제). 설계가 정한 인원과 난이도에 맞는지만 본다. 다른 인원은 끝까지 가는지만 본다. 기준에 가까우면 판을 늘려 다시 본다."""
    aim, out, bad = D.d["aim"], [], []
    c1, t1 = aim.get("against_computer", (0, 0))
    full, pc_tags, pc_hides = (D.C, D.T, MID, PLAIN), (c1, 0, MID, PLAIN), (0, t1, MID, PLAIN)
    band = {full: tuple(aim["win"])}                 # 모두 시민 편 승률로 본다
    if not D.full:
        band.update({pc_tags: LEVELS[aim["level"]], pc_hides: tuple(round(1 - v, 2) for v in reversed(LEVELS[aim["level"]]))})
    guns = {side: any(g["kind"] == "unit" and g["damage"] for g in D.goods[side]) for side in SIDES}
    habits = {(D.C, D.T, MID, style): (name, side) for name, style, side in HABITS if style[0] != "gun" or guns["citizen"]}
    jobs = [(k[0], k[1], s, k[2], k[3]) for k in [*band, *habits] for s in range(games)]
    rest = [(c, t) for c in range(D.C + 1) for t in range(D.T + 1) if (c, t) != (0, 0) and (c, t, MID, PLAIN) not in band]
    jobs += [(c, t, s, BEST, PLAIN) for c, t in rest for s in range(8 if c + t == 1 else 2)]
    got = play.measure(D.d, stats, jobs, walk, workers)
    rate = lambda k: sum(r["citizens"] for r in got[k]) / len(got[k])

    def wrong(k, slack=0.0):
        if k in band:
            low, high = band[k]
            return not (low + slack if low > 0 else 0) <= rate(k) <= (high - slack if high < 1 else 1)
        return (rate(k) if habits[k][1] else 1 - rate(k)) > ALONE - slack
    again = [k for k in [*band, *habits] if wrong(k, .08)]
    for k, rows in (play.measure(D.d, stats, [(k[0], k[1], s, k[2], k[3]) for k in again for s in range(games, games * 3)], walk, workers) if again else {}).items():
        got[k] += rows
    names = {pc_tags: f"시민 {c1} : 컴퓨터 술래", pc_hides: f"컴퓨터 시민 : 술래 {t1}", full: f"시민 {D.C} : 술래 {D.T}"}
    for k in band:
        out.append(f"  {names[k]}  {play.line(got[k])}")
        if wrong(k):
            low, high = band[k]
            weak = "시민" if rate(k) < low else "술래"
            fix = {full: f"{weak} 편의 물건 값, people.tagger.hp, rules.base 를 고치세요", pc_tags: "computer.taggers 의 수와 hp, computer.waves 의 count 와 at 을 고치세요", pc_hides: "computer.lives, computer.guards 의 count 와 at 을 고치세요"}[k]
            bad.append(("균형", names[k], f"{len(got[k])}판에서 시민 승률 {rate(k):.0%}. 설계가 바란 것은 {low:.0%}~{high:.0%} 입니다({weak} 편이 약함). {fix}. play.py --set 으로 바꿔 가며 재면 빠릅니다."))
    for k, (name, side) in habits.items():
        r = rate(k) if side else 1 - rate(k)
        out.append(f"  {name}: 그 편 승률 {r:.0%} ({len(got[k])}판)")
        if wrong(k):
            why = f"{len(got[k])}판에서 {r:.0%} 이깁니다. {ALONE:.0%} 를 넘으면 고민할 것이 없습니다."
            bad.append(("한 가지만", name, why + " NOTES.md '재고 고친다' 를 보세요.")) if "habits" not in D.bend else D.notes.append((name, why))
    for (c, t) in rest:
        k = (c, t, BEST, PLAIN)
        if c + t == 1 and not D.full and not any(r["citizens"] is (c == 1) for r in got[k]):
            D.notes.append((f"혼자({'시민' if c else '술래'})", f"아주 잘하는 봇도 {len(got[k])}판을 모두 집니다. 혼자면 어려운 것이 맞지만, 이길 길이 있는지 직접 해 보세요."))
    every = [r for rows in got.values() for r in rows]
    stuck = sum(r["end"] == "안 끝남" for r in every)
    if stuck and D.timeout:
        bad.append(("끝", "rules", f"{stuck}판이 끝나지 않았습니다. 더 얹은 트리거가 시계나 승패를 건드리는지 보세요."))
    elif stuck:                                      # 원본처럼 시계로 안 끝나는 맵은 버릇만 되풀이하면 안 끝날 수 있다. 제대로 하는 판은 끝나야 한다
        slow = sum(r["end"] == "안 끝남" for k in band for r in got[k])
        why = f"{len(every)}판 중 {stuck}판이 실제 {play.LONGEST // 60}분 안에 안 끝났습니다(제대로 하는 판에서는 {slow}판)."
        bad.append(("끝", "rules", why + " 술래가 은신처를 부술 힘이나 시민이 술래를 잡을 힘을 키우세요.")) if slow * 20 > sum(len(got[k]) for k in band) else D.notes.append(("끝", why))
    long = sorted(r["time"] / 60 for k in band for r in got[k])
    mid, (low, high) = long[len(long) // 2], aim["minutes"]
    out.append(f"  한 판: 가운뎃값 {mid:.1f}분, 열에 여덟이 {long[len(long) // 10]:.1f}~{long[len(long) * 9 // 10]:.1f}분. 다른 인원 {len(rest)}가지도 {'모두 끝까지 간다' if not stuck else f'돌렸다(안 끝난 판 {stuck})'}")
    if not low <= mid <= high:
        why = f"한 판의 가운뎃값이 {mid:.1f}분인데 aim.minutes 는 {low}~{high}분입니다."
        bad.append(("길이", "aim.minutes", why + " rules.limit, people.tagger.hp, 은신처의 hp 를 고치거나 바라는 길이를 고치세요.")) if "length" not in D.bend else D.notes.append(("aim.minutes", why))
    first = sorted(r["falls"][0] for r in got[full] if r["falls"])
    if first and first[len(first) // 2] < 45:
        D.notes.append(("rules.release", f"첫 시민이 {first[len(first) // 2]:.0f}초에 잡힙니다. 준비할 틈이 짧습니다."))
    return "\n".join(out), bad


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 아래를 정해 JSON 으로 적고 --design 으로 주세요.
  1. 컨셉과 고민, 바라는 난이도와 길이      concept, sides, aim
  2. 구도와 지형(붓, 네모, 섞기)           size, ground, homes, gate, den, den_doors, shops
  3. 돈줄, 길막, 함정, 포탈, 줍는 돈       pads, pay, barrier_kinds, barriers, traps, portals, loot
  4. 두 편의 유닛, 숨는 법, 상점, 조합, 업그레이드  people, goods, combos, upgrades
  5. 시계, 끝맺음, 처음 보이는 곳, 도중의 일   rules, events
  6. 빈 편을 맡는 컴퓨터                  computer (sides 를 합쳐 8 로 하면 모두 사람이라 없다)
  7. 글과 소리                          text, sounds
examples/ 는 보고 배우는 것이지 기본값이 아닙니다. 구도와 수치를 베끼지 말고 새로 정하세요."""


def make(args):
    if not args.design:
        raise Refused(GUIDE)
    if not (args.out or args.check):
        raise Refused("내보낼 맵 경로를 적거나 --check 를 쓰세요.")
    D = Design(read(args.design))
    bad = plan_problems(D)
    if any(k in ("구도", "유닛") for k, _w, _m in bad):  # 자리나 유닛이 틀리면 지형을 만들어도 뜻이 없다
        raise Refused(bad)
    bad += copy_problems(D, args.design)
    with tempfile.TemporaryDirectory() as tmp:
        b = Builder(os.path.join(tmp, "map.scx"), D)
        bad += b.fact_problems()
        b.terrain()
        _grid, walk = b.walk()
        bad += b.ground_problems(walk) + b.sound_problems()
        if args.dump_walk:
            with open(args.dump_walk, "w") as f:
                json.dump(sorted(walk), f)
        if not bad and not args.keep_refused:
            report, more = judge(D, b.stats, walk, args.jobs, args.games)
            print(report, flush=True)
            bad += more
        if D.notes:
            print("알림(거절하지 않습니다. 일부러 그런 것이면 그대로 두세요)\n" + "\n".join(f"  {w}: {m}" for w, m in dict.fromkeys(D.notes)), flush=True)
        if (bad and not args.keep_refused) or args.check:
            if bad:
                raise Refused(bad)
            return print("설계가 기준을 모두 넘었습니다.")
        for step in (b.settings, b.abilities, b.objects):
            step()
        for path in args.extra_objects:
            with open(path, encoding="utf-8") as f:
                more = json.load(f)
            rows = [f"unit {u['at'][0] * 32 + 16} {u['at'][1] * 32 + 16} {b.number[u['unit']]} {u['owner'] - 1} 100 100 100 0 0 0 -1 nydus" for u in more.get("units", [])]
            rows += [f"location {x * 32} {y * 32} {(x + w) * 32} {(y + h) * 32} 0 {p['name']}" for p in more.get("locations", []) for x, y, w, h in [p["rect"]]]
            b.paste(rows)
        text = b.script(args.extra_triggers)
        b.damage()
        moved = spawn_spots.nudge(b.c.path) if not bad else []
        lost, saved = b.saved_problems()
        if not bad and not lost:                     # 저장한 맵에서 다시 읽은 트리거로 한 판씩 돌려 본다
            arena = play.Arena(D, b.stats, walk, saved)
            for c, t in ((D.C, D.T), (1, 1), (D.C, 0), (0, 1)) if D.full else ((D.C, D.T), (1, 0), (0, 1)):
                if play.game(arena, c, t, 0)["end"] == "안 끝남" and D.timeout:
                    lost.append(("저장", "트리거", f"저장한 맵의 트리거로 돌리면 {c}:{t} 가 끝나지 않습니다."))
        if args.dump_triggers:
            with open(args.dump_triggers, "w", encoding="utf-8") as f:
                f.write(text)
        out = re.sub(r"(\.sc[mx])?$", "-거절됨.scx", args.out, count=1) if bad else args.out
        if bad:
            b.c.set_map_name("거절된 설계 (하지 마세요)", "지형과 배치를 눈으로 보려고 남긴 맵입니다.")
        if lost and not bad:
            raise Refused(lost)
        if not b.c.roundtrip():
            raise SystemExit("저장본을 다시 열었더니 달라졌습니다.")
        info = b.c.info()
        shutil.copyfile(b.c.path, out)
        if bad:
            raise Refused([*bad, ("남긴 맵", out, "눈으로 보기만 하세요.")])
    print(f"{args.out}: {info['width']}x{info['height']}, 트리거 {info['triggers']}개, 유닛 {info['units']}개, 시민 {D.C} : 술래 {D.T}{' (모두 사람, 컴퓨터 없음)' if D.full else ''}, 돈줄 {len(D.pads)}곳, "
          + (f"시계 {D.rules['limit']} (실제 {D.limit * TIMER_UNIT / 60:.0f}분)" if D.limit else "시간 제한 없음") + ", EUD 없음")
    for x in moved:
        print("  유닛이 나올 자리:", x)


def main(argv=None):
    ap = argparse.ArgumentParser(description="약올리기 맵을 설계 파일로 만든다")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--design", help="설계 JSON. 쓰는 법은 NOTES.md '새 맵을 설계하는 순서'")
    ap.add_argument("--check", action="store_true", help="맵을 내보내지 않고 검사만 한다")
    ap.add_argument("--keep-refused", action="store_true", help="재지 않고 눈으로 볼 맵만 만든다. 거절될 설계면 '<이름>-거절됨.scx' 가 된다")
    ap.add_argument("--games", type=int, default=16, help="조건마다 돌릴 판 수. 기준에 가까우면 두 배를 더 돌린다")
    ap.add_argument("--jobs", type=int, default=2, help="동시에 돌릴 계산 수")
    ap.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", action="append", default=[], help="더 놓을 로케이션과 유닛 JSON")
    ap.add_argument("--dump-walk", help="실제로 만든 지형의 걸을 수 있는 타일 목록을 남길 파일. play.py --walk 에 준다")
    ap.add_argument("--dump-triggers", help="트리거 글을 따로 남길 파일")
    make(ap.parse_args(argv))


if __name__ == "__main__":
    try:
        main()
    except (Refused, CliError) as e:
        sys.exit(str(e))
