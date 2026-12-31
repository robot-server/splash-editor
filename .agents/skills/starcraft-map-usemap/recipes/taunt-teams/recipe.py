#!/usr/bin/env python3
"""약올리기의 골격. 설계 파일을 받아 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check                 # 맵을 내보내지 않고 검사만
    python3 recipe.py --design 설계.json out.scx --keep-refused  # 거절돼도 눈으로 볼 맵을 남긴다
    python3 recipe.py --design 설계.json --fit 새설계.json        # 인원 보너스와 컴퓨터의 세기를 재서 맞춰 준다

골격에 있는 것: 두 편의 다른 할 일, 돈줄, 상점, 서로 막는 물건, 함정, 빈 편을 맡는 컴퓨터, 검사.
설계에서 오는 것: 지형, 자리, 유닛, 값, 시간, 글. 정하는 차례는 NOTES.md 에 있다. EUD 는 쓰지 않는다."""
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
from design import (BARRIERS, BUNKER, CITIZENS, CIVILIAN, KINDS, NEEDS, PAD_BEACONS, PICKER, PLACES, SHOP_BEACON, TAGGERS, UPGRADES, Design, Refused,  # noqa: E402
                    copy_problems, plain, plan_problems, read, rich)
from scmap import Cli, CliError  # noqa: E402

MAKERS = [0, 1, 2, 3, 5, 7, 8, 9, 11, 12, 14, 32, 34, 58, 64, *range(106, 126), *range(130, 150), *range(154, 173)]     # 버튼으로 만들 수 있는 것들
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
        g = self.g
        self.c.isom_batch([s for a in g["areas"] for s in self.strokes(self.fitted(a, g["floor"]), g["floor"])])
        rows = [s for p in g.get("patches", []) for s in self.strokes(p["rect"], p["terrain"])]
        rows += [s for p in self.D.pads for s in self.strokes([p["rect"][0] + 1, p["rect"][1] + 1, p["rect"][2] - 2, p["rect"][3] - 2], g["mat"])]
        self.c.isom_batch(rows)
        scmap.settle_tile_variants(self.c, g["tileset"], os.environ.get("SPLASH_SEED", 7))
        # 처음부터 놓이는 건물 밑은 평평하게 한다. 상점 안과 시민 마당이다
        for unit, at, _own in self.buildings():
            if any(self.c._prop_at(*t) is None or not self.c._prop_at(*t)[2] for t in self.feet(unit, at)):
                self.c.stamp_footprint(unit, *self.anchor(unit, at))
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
            if len(rows) >= self.w * self.h // 110:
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
        out = []
        for side, n, first in (("citizen", CITIZENS, 1), ("tagger", TAGGERS, CITIZENS + 1)):
            x, y = self.d["shops"][side][:2]
            unit = UPGRADES[side][1]
            wide = self.stats[unit]["place_w"]
            out += [(unit, (x + 1 + i * wide, y + 1), first + i) for i in range(n)]
            for k, need in enumerate(NEEDS[side]):   # 가지고만 있으면 된다. 사람마다 하나씩, 한자리에 겹쳐 둔다
                out += [(need, (x + 1 + n * wide + k * self.stats[need]["place_w"], y + 1), first + i) for i in range(n)]
        out += [(BUNKER, (at[0] - 1, at[1] - 1), i + 1) for i, at in enumerate(self.d["homes"])]
        return out

    def walk(self):
        """(미니타일 걷기 표, 걸을 수 있는 타일 묶음). 놓인 장식 건물은 막힌 것으로 친다."""
        self.c._tile_grid = None
        grid = scmap.walk_grid(self.c, self.g["tileset"], 0, 0, self.w, self.h)
        for s in self.d.get("scenery", []):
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
            elif p["side"] == "citizen" and not any(all(self.buildable(a + i + k, b + j + m) for k in range(3) for m in range(2)) for i in range(-1, c - 1) for j in range(-1, e)):
                say(f"pads[{i}]", "벙커를 지을 자리(3x2)가 없습니다. 짓기 되는 바닥을 고르거나 넓히세요.")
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
        for k, row in enumerate(d["barriers"]):
            shut = set(self.box(D.cover(row, row["kind"])))
            a, b, c, e = D.cover(row, row["kind"])
            across = [(a + c // 2, b - 2), (a + c // 2, b + e + 1)] if c >= e else [(a - 2, b + e // 2), (a + c + 1, b + e // 2)]
            one, two = map(snap, across)
            if not one or not two:
                say(f"barriers[{k}]", f"{row['at']}~{row['to']} 의 양쪽에 길이 없습니다. 길을 가로질러 그으세요.")
            elif self.spreadout(one, tiles, shut).get(two, 999) < 12:
                say(f"barriers[{k}]", f"{row['at']}~{row['to']} 를 세워도 옆으로 샙니다. at, to 를 벽 안쪽까지 길게 그으세요.")
        for k, t in enumerate(d["traps"]):
            a, b, c, e = t["nook"]
            m = t["mouth"]
            inner, plug = snap((a + c // 2, b + e // 2)), {(m[0] + i, m[1] + j) for i in range(-2, 3) for j in range(-2, 2)}
            if not inner or gate in self.spreadout(inner, tiles, plug):
                say(f"traps[{k}].mouth", "입구에 벙커를 지어도 막히지 않습니다. 입구 길을 네다섯 칸 너비로 좁히세요. 함정 방이 옆 땅과 붙어 다른 길이 생겼는지도 렌더로 보세요.")
            if not any(all(self.buildable(m[0] + i + a_, m[1] + j + b_) for a_ in range(3) for b_ in range(2)) for i in (-2, -1, 0) for j in (-1, 0)):
                say(f"traps[{k}].mouth", "입구에 벙커를 지을 수 없는 바닥입니다.")
        kept = [(f"pads[{i}]", p["rect"]) for i, p in enumerate(D.pads)] + [(f"homes[{i}]", [x - 1, y - 3, 3, 4]) for i, (x, y) in enumerate(d["homes"])]
        kept += [("gate", [d["gate"][0] - 1, d["gate"][1] - 1, 3, 3]), ("den", d["den"]), *[(f"shops.{s}", r) for s, r in d["shops"].items()], *[(f"traps[{k}]", t["nook"]) for k, t in enumerate(d["traps"])]]
        for i, s in enumerate(d.get("scenery", [])):
            feet = set(self.feet(s["unit"], s["at"]))
            over = [where for where, r in kept if feet & set(self.box(r))]
            if over:
                say(f"scenery[{i}].at", f"{', '.join(over)} 을 덮습니다. 옮기세요.")
            elif not all(self.c._prop_at(*t) and self.c._prop_at(*t)[1] for t in feet):
                say(f"scenery[{i}].at", f"{s['at']} 이 벽이나 물에 걸칩니다. at 은 건물의 왼쪽 위 타일입니다.")
        land = len(tiles) / self.w / self.h
        if land < .34:
            say("ground.areas", f"걸을 수 있는 땅이 {land:.0%} 입니다. 34% 아래면 게임이 튕길 수 있다는 옛 보고가 있습니다. 길을 넓히거나 맵을 줄이세요.")
        far = sorted(field.get(snap((p["rect"][0] + p["rect"][2] // 2, p["rect"][1] + p["rect"][3] // 2)), 0) for p in D.pads if p["side"] == "citizen")
        if far and far[-1] < 40:
            say("pads", "시민 돈줄이 모두 마당 가까이에 있습니다. 하나는 40걸음 넘게 멀리 두세요. 가까이서 조금 벌지, 멀리서 많이 벌지 고민이 없습니다.")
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
                put(CIVILIAN, px(at)[0] + 20 * n, px(at)[1] - 64, i + 1)
            u, v = px(D.shop_wait("citizen"))
            put(PICKER, u + (i - 2) * 24, v, i + 1, True)
        x, y, w, h = d["den"]
        middle = px((x + w // 2, y + h // 2))
        for i in range(TAGGERS):
            put("Start Location", *middle, CITIZENS + 1 + i)
            put(D.people["tagger"]["unit"], middle[0] + (i * 2 - 1) * 32, middle[1], CITIZENS + 1 + i)
            u, v = px(D.shop_wait("tagger"))
            put(PICKER, u + (i * 2 - 1) * 24, v, CITIZENS + 1 + i, True)
        put("Start Location", *middle, 8)
        for unit, at, own in self.buildings():
            build(unit, at, own, unit != BUNKER)
        for p in D.pads:                             # 비콘은 돈줄 왼쪽에 붙인다. 오른쪽은 벙커 자리다
            a, b, c, e = p["rect"]
            build(PAD_BEACONS[p["side"]][p["grade"]], (a, b + (e - 2) // 2), 12)
        for side in KINDS:
            for g, (a, b) in zip(D.goods[side], D.shop_rows(side)):
                build(SHOP_BEACON, (a, b + 2), 12)
                put(D.show(side, g), a * 32 + 48, b * 32 + 30, 12, True)
        kinds = d["barrier_kinds"]
        for row, kind, still in [(r, r["kind"], False) for r in d["barriers"]] + [(r, 0, True) for r in d["den_doors"]]:
            bw, bh = BARRIERS[kinds[kind]["unit"]]
            for a, b in D.line(row, kind):
                build(kinds[kind]["unit"], (a - bw // 2, b - bh // 2), 12, still)
        for s in d.get("scenery", []):
            build(s["unit"], s["at"], 12)
        for name, (a, b, c, e) in D.places().items():
            rows.append(f"location {int(a * 32)} {int(b * 32)} {int((a + c) * 32)} {int((b + e) * 32)} 0 {name}")
        if len(D.places()) > PLACES:
            raise Refused(f"로케이션이 {len(D.places())}개라 {PLACES}개를 넘습니다. pads 나 barriers 를 줄이세요.")
        self.paste(rows)
        for p in range(1, 9):                        # 원본처럼 모두 맵 전체를 본다. 숨는 놀이가 아니라 놀리는 놀이다
            if p < 8:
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
        for n in range(1, 9):
            c.edit("player", "set", c.path, str(n), "--race", "테란" if n <= CITIZENS or n == 8 else "프로토스", "--slot", "컴퓨터" if n == 8 else "열림",
                   "--force", "1" if n <= CITIZENS else "3" if n == 8 else "2")
        for n, key in ((1, "citizens"), (2, "taggers"), (3, "computer")):
            c.edit("force", "set", c.path, str(n), "--name", plain(t[key]), "--allied-victory", "on" if n < 3 else "off", "--shared-vision", "on" if n < 3 else "off",
                   "--randomize-start", "off", "--random-allies", "on" if n < 3 else "off")      # 이름과 달리 "같은 세력은 동맹으로 시작" 이다

    def define(self, unit, name, spec, cost=(0, 0), can="none"):
        """능력치와 이름. 기본값을 꺼야 지은 이름이 게임에 나온다."""
        row = self.stats[unit]
        self.c.edit("unitdef", "set", self.c.path, unit, "--default", "off", "--name", plain(name), "--hp", str(spec.get("hp", row["hp"])), "--shields", str(spec.get("shields", 0 if "hp" in spec else row["shields"])),
                    "--armor", str(spec.get("armor", 0 if "hp" in spec else row["armor"])), "--minerals", str(cost[0]), "--gas", "0", "--build-time", str(max(1, round(cost[1] * FRAMES))),
                    "--uses-default", "none", "--buildable", can)

    def abilities(self):
        D, d, c = self.D, self.d, self.c
        P, B, done = D.people, D.people["bunker"], set()
        price = {}
        for side in KINDS:
            for g in D.goods[side]:
                price[D.show(side, g)] = f"{plain(D.good_name(g))} {g['price']}원"
        citizens = ",".join(map(str, range(1, CITIZENS + 1)))
        for _w, unit, spec, name in D.specs():
            self.define(unit, price.pop(unit, name), spec)
            done.add(unit)
        self.define(BUNKER, B["name"], B, (B["price"], B["seconds"]), citizens)
        for k in d["barrier_kinds"]:
            self.define(k["unit"], k["name"], k)
        for unit, name in [*price.items(), (PICKER, P["picker"]), (SHOP_BEACON, P["shop"]), *[(u, P["needed"]) for s in KINDS for u in NEEDS[s]], *[(UPGRADES[s][1], d["upgrades"][s]["name"]) for s in KINDS],
                           *[(u, n) for s in KINDS for u, n in zip(PAD_BEACONS[s], d["pay"]["names"][s])], *[(s["unit"], s["name"]) for s in d.get("scenery", [])]]:
            self.define(unit, name, {})
            done.add(unit)
        done |= {BUNKER, *[k["unit"] for k in d["barrier_kinds"]]}
        for n in MAKERS:                             # 버튼은 건축가의 벙커 하나만 남긴다
            if self.ids[n]["name"] not in done:
                c.edit("unitdef", "set", c.path, str(n), "--uses-default", "none", "--buildable", "none")
        c.run("unitdef", "sync-weapons", c.path, c.install, "--in-place")       # 피해를 적기 전에 돌린다. 뒤에 돌리면 덮인다
        for tech in range(44):
            c.edit("tech", "set", c.path, str(tech), "--uses-default", "none", "--available", "none", "--researched", "none")
        for side in KINDS:
            u = d["upgrades"][side]
            c.edit("upgrade", "set", c.path, str(UPGRADES[side][0]), "--default-costs", "off", "--minerals", str(u["price"]), "--mineral-factor", str(u["step"]), "--gas", "0", "--gas-factor", "0",
                   "--time", str(round(u["seconds"] * FRAMES)), "--time-factor", "0", "--start-level", "0", "--max-level", str(u["levels"]))
        for other in (0, 5, 15, 19, 40, 49):                     # 같은 줄 건물의 다른 업그레이드는 없앤다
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
            for part in (row, turret):
                for key in ("ground_weapon", "air_weapon"):
                    if part.get(key, 130) < 130:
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
        acts = [f'Mission Objectives("{rich(t["goals_citizen"], **v)}\\n\\n{rich(t["goals_tagger"], **v)}")', f'Show Portrait("{CIVILIAN}", 0)', f'Show Portrait("{self.D.people["tagger"]["unit"]}", 1)']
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
        same("자리(시민 5, 술래 2, 컴퓨터 1)", (6,) * 7 + (5,), tuple(part[b"OWNR"][:8]))
        same("세력", (0,) * 5 + (1, 1, 2), tuple(part[b"FORC"][:8]))
        for where, unit, spec, _n in D.specs() + [("people.bunker", BUNKER, D.people["bunker"], "")] + [(f"barrier_kinds[{i}]", k["unit"], k, "") for i, k in enumerate(d["barrier_kinds"])]:
            u = self.number[unit]
            same(where, (0, spec["hp"] * 256, spec.get("shields", 0), spec.get("armor", 0)),
                 (x[u], struct.unpack_from("<I", x, 228 + 4 * u)[0], struct.unpack_from("<H", x, 1140 + 2 * u)[0], x[1596 + u]))
        for weapon, want in self.weapons().items():
            same(f"무기 {weapon} 의 피해", want, (struct.unpack_from("<H", x, 3648 + 2 * weapon)[0], struct.unpack_from("<H", x, 3908 + 2 * weapon)[0]))
        got = collections.Counter(struct.unpack_from("<H", part[b"UNIT"], k + 8)[0] for k in range(0, len(part[b"UNIT"]), 36))
        want = {CIVILIAN: CITIZENS * D.people["civilian"]["start"] + 1, BUNKER: CITIZENS, D.people["tagger"]["unit"]: TAGGERS, PICKER: CITIZENS + TAGGERS, SHOP_BEACON: sum(map(len, D.goods.values()))}
        for unit, n in want.items():
            same(f"놓인 {unit}", n, got[self.number[unit]])
        text = self.c.trigger_text()
        if "Memory" in text:
            bad.append(("저장", "트리거", "EUD 가 들어 있습니다."))
        return bad, text


# ------------------------------------------------------------------ 품질: 봇끼리 돌려 재기

BAND = {"사람끼리": (.25, .75), "컴퓨터 술래": (.3, .85), "컴퓨터 시민": (.15, .7)}     # 시민 편 승률. 근거는 NOTES.md '최소 품질'
ALONE = .2                             # 한 가지만 되풀이하는 버릇의 승률 상한
PAIRS = [(c, t) for t in (2, 1, 0) for c in (5, 4, 3, 2, 1)] + [(0, 1), (0, 2)]
MID = (.65, .65)
HABITS = [("시민이 벙커에 숨기만", 5, 2, ("hide", "normal"), True), ("시민이 돈줄 없이 총만", 5, 2, ("gun", "normal"), True),
          ("술래가 돈줄에만", 5, 2, ("normal", "farm"), False), ("술래가 아무것도 안 사고 돌격", 5, 2, ("normal", "rush"), False)]


def judge(D, stats, walk, workers=2, games=12, pairs=PAIRS, habits=True):
    """(보고 글, 문제). 기준을 벗어나거나 가까우면 판을 세 배 더 돌려 다시 본다."""
    out, bad = [], []
    jobs = [(c, t, s, MID, ("normal", "normal")) for c, t in pairs for s in range(games)]
    if habits:
        jobs += [(c, t, s, MID, style) for _n, c, t, style, _side in HABITS for s in range(games)]
    got = play.measure(D.d, stats, jobs, walk, workers)
    kind = lambda c, t: "컴퓨터 술래" if not t else "컴퓨터 시민" if not c else "사람끼리"
    rate = lambda rows: sum(r["citizens"] for r in rows) / len(rows)

    def wrong(key, slack=0.0):
        """기준을 벗어났는가. slack 을 주면 기준 가까이까지 잡는다."""
        c, t, _s, style = key
        r = rate(got[key])
        if style == ("normal", "normal"):
            low, high = BAND[kind(c, t)]
            return not low + slack <= r <= high - slack
        side = next(x for x in HABITS if x[3] == style)[4]
        return (r if side else 1 - r) > ALONE - slack
    again = [k for k in got if wrong(k, .08)]        # 판이 적으면 크게 흔들린다. 기준 가까이면 늘려서 다시 본다
    more = play.measure(D.d, stats, [(c, t, s, sk, st) for c, t, sk, st in again for s in range(games, games * 4)], walk, workers) if again else {}
    for k, rows in more.items():
        got[k] += rows
    for c, t in pairs:
        key = (c, t, MID, ("normal", "normal"))
        rows = got[key]
        out.append(f"  시민 {c or '컴퓨터'} : 술래 {t or '컴퓨터'}  {play.line(rows)}")
        if wrong(key):
            low, high = BAND[kind(c, t)]
            weak = "시민" if rate(rows) < low else "술래"
            fix = {"사람끼리": f"handicap 의 그 줄에서 {weak} 쪽 도움(돈, _pay, _goods)을 늘리거나 --fit 을 쓰세요", "컴퓨터 술래": "computer.waves 의 counts 그 칸과 at 을 고치거나 --fit 을 쓰세요. 그래도 안 되면 computer.taggers 의 hp 를 모든 인원에 똑같이 고치세요",
                   "컴퓨터 시민": "computer.lives, computer.guards 의 each 와 at 을 고치거나 --fit 을 쓰세요"}[kind(c, t)]
            bad.append(("균형", f"handicap (시민 {c}, 술래 {t})", f"{len(rows)}판에서 시민 승률 {rate(rows):.0%}. {low:.0%}~{high:.0%} 여야 합니다. {fix}."))
    if habits:
        for name, c, t, style, side in HABITS:
            key = (c, t, MID, style)
            r = rate(got[key]) if side else 1 - rate(got[key])
            out.append(f"  {name}: 그 편 승률 {r:.0%} ({len(got[key])}판)")
            if wrong(key):
                bad.append(("한 가지만", name, f"{len(got[key])}판에서 {r:.0%} 이깁니다. {ALONE:.0%} 를 넘으면 고민할 것이 없습니다. NOTES.md '재고 고친다' 를 보세요."))
    normal = [r for (c, t, _s, st), rows in got.items() if st == ("normal", "normal") for r in rows]
    long = sorted(r["time"] / 60 for r in normal)
    mid = long[len(long) // 2]
    out.append(f"  한 판: 가운뎃값 {mid:.1f}분, 열에 여덟이 {long[len(long) // 10]:.1f}~{long[len(long) * 9 // 10]:.1f}분")
    if not 5 <= mid <= 25:
        bad.append(("길이", "people, goods", f"한 판의 가운뎃값이 {mid:.1f}분입니다. 5~25분이어야 합니다. 짧으면 people.tagger.hp 와 people.bunker.hp 를 함께 올리세요."))
    stuck = [r for r in normal if r["end"] == "안 끝남"]
    if stuck:
        bad.append(("끝", "numbers.limit", f"{len(stuck)}판이 끝나지 않았습니다. 더 얹은 트리거가 시계를 건드리는지 보세요."))
    first = sorted(r["falls"][0] for r in normal if r["falls"])
    if first and first[len(first) // 2] < 60:
        bad.append(("길이", "numbers.release", f"첫 시민이 잡히는 때가 {first[len(first) // 2]:.0f}초입니다. 60초는 되어야 준비할 틈이 있습니다."))
    return "\n".join(out), bad


def fit(D, stats, walk, workers=2, games=12, only=()):
    """인원마다 맞는 값을 찾는다. 사람끼리는 약한 편에 줄 도움(힘 1은 1.3초마다 1원, 소수 자리는 처음 돈 0.1에 30원, 음수면 술래에게),
    컴퓨터 술래는 졸개 수(computer.waves 의 그 인원 칸), 컴퓨터 시민은 목숨 수(computer.lives)를 고친다. 빈 편이 있을 때 사람에게 선물을 주지 않고, 체력도 건드리지 않는다."""
    rows, C = {(r["citizens"], r["taggers"]): r for r in D.d["handicap"]}, D.d["computer"]
    herd = {c: [w["counts"][c - 1] for w in C["waves"]] for c in range(1, CITIZENS + 1)}      # 처음 설계의 졸개 수. 여기에 몇 % 를 곱한다
    price = lambda k, side: sum(D.by_id[side][g]["price"] for g in rows[k].get(side + "_goods", []))

    def now(k):
        r = rows[k]
        return (-100 if not k[1] else C["lives"][k[1] - 1] if not k[0]
                else r.get("citizen_pay", 0) + r["citizen"] / 300 - r.get("tagger_pay", 0) - r["tagger"] / 300)

    def give(k, v):                                  # v 가 클수록 시민 편이 유리하다
        if not k[1]:
            for w, many in zip(C["waves"], herd[k[0]]):
                w["counts"][k[0] - 1] = min(40, round(many * -v / 100))
        elif not k[0]:
            C["lives"][k[1] - 1] = v
        else:
            top = 800 if k == (1, 2) else 400
            for side, x in (("citizen", max(0, v)), ("tagger", max(0, -v))):
                rows[k][side + "_pay"] = int(x)
                rows[k][side] = max(0, min(int(round((x - int(x)) * 300, -1)), top - price(k, side)))
    span = lambda k: (-400, 0) if not k[1] else (2, 10) if not k[0] else (-12, 12)
    box = {k: [None, None, max(span(k)[0], min(span(k)[1], now(k)))] for k in rows}
    first = {k: v for k, (_a, _b, v) in box.items()}
    todo, seen = {tuple(map(int, p.split(":"))) for p in only} or set(box), collections.defaultdict(list)
    for turn in range(10):
        for k in todo:
            give(k, box[k][2])
        got = play.measure(D.d, stats, [(c, t, s + turn * 1000, MID, ("normal", "normal")) for c, t in sorted(todo) for s in range(games)], walk, workers)
        text = []
        for k in sorted(todo):
            r = sum(g["citizens"] for g in got[(*k, MID, ("normal", "normal"))]) / games
            low, high, v = box[k]
            text.append(f"{k[0]}:{k[1]} " + (f"졸개 {-v}%" if not k[1] else f"목숨 {v}" if not k[0] else f"{v:+.1f}") + f" {r:.0%}")
            same = [x[2] for x in seen[k] if x[1] == v] + [r]
            r = sum(same) / len(same)                # 같은 값으로 잰 것은 합쳐서 본다
            seen[k] = [x for x in seen[k] if x[1] != v] + [(abs(r - .5) + (.1 if len(same) < 2 else 0), v, r)] * len(same)
            if .38 <= r <= .62 and len(same) < 2:
                continue
            low, high = (v if low is None else max(low, v), high) if r < .5 else (low, v if high is None else min(high, v))
            whole_ = not all(k)
            step = 50 if not k[1] else 2 if not k[0] else max(1, abs(v) * .6)
            new = (low + high) / 2 if low is not None and high is not None else v + step if r < .5 else v - step
            new = max(span(k)[0], min(span(k)[1], round(new) if whole_ else new))
            if .38 <= r <= .62 or new == v or whole_ and new in (low, high) or not whole_ and low is not None and high is not None and high - low < .15:
                todo = todo - {k}
                continue
            box[k] = [low, high, new]
        print("  " + ", ".join(text), flush=True)
        if not todo:
            break
    for k, tried in seen.items():
        _gap, v, r = min(tried)
        lost = abs(r - .5) > .2
        give(k, first[k] if lost else v)
        if lost:
            print(f"  시민 {k[0]}, 술래 {k[1]}: 안 맞아 처음 값으로 되돌렸습니다(시민 승률 {r:.0%}). " + ("그 줄의 citizen_goods, tagger_goods 를 고치세요." if all(k) else
                  ("computer.waves 의 counts 나 computer.taggers 의 hp 를 " if not k[1] else "computer.guards 의 each 를 ") + ("줄이세요." if (r < .5) == (not k[1]) else "늘리세요.")))
    for w in C["waves"]:                             # 시민이 많을수록 줄지 않게 다듬는다
        for i in range(1, CITIZENS):
            w["counts"][i] = max(w["counts"][i], w["counts"][i - 1])
    return D.d


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 아래를 정해 JSON 으로 적고 --design 으로 주세요.
  1. 컨셉 한 문장                concept
  2. 구도와 지형                 size, ground, homes, gate, den, den_doors, shops
  3. 돈줄, 길막, 함정            pads, pay, barrier_kinds, barriers, traps
  4. 두 편의 유닛과 상점          people, goods, upgrades
  5. 시간과 인원 보너스           numbers, handicap (--fit 이 맞춰 준다)
  6. 빈 편을 맡는 컴퓨터          computer
  7. 글과 소리                   text, sounds
examples/ 는 보고 배우는 것이지 기본값이 아닙니다. 구도와 수치를 베끼지 말고 새로 정하세요."""


def make(args):
    if not args.design:
        raise Refused(GUIDE)
    if not (args.out or args.check or args.fit):
        raise Refused("내보낼 맵 경로를 적거나 --check 를 쓰세요.")
    D = Design(read(args.design))
    bad = plan_problems(D) + ([] if args.fit else copy_problems(D, args.design))
    if any(where.startswith("size") for _k, where, _m in bad):
        raise Refused(bad)
    with tempfile.TemporaryDirectory() as tmp:
        b = Builder(os.path.join(tmp, "map.scx"), D)
        b.terrain()
        _grid, walk = b.walk()
        worse = b.ground_problems(walk) + b.sound_problems()
        if args.dump_walk:
            with open(args.dump_walk, "w") as f:
                json.dump(sorted(walk), f)
        if args.fit:
            if bad or worse:
                raise Refused(bad + worse)
            data = fit(D, b.stats, walk, args.jobs, args.games, args.only or ())
            with open(args.fit, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            return print(f"{args.fit}: 인원 보너스와 컴퓨터의 세기를 맞췄습니다. 이 설계로 다시 만드세요.")
        if not bad and not worse and not args.keep_refused:
            report, more = judge(D, b.stats, walk, args.jobs, args.games)
            print(report, flush=True)
            bad += more
        bad += worse
        if (bad and not args.keep_refused) or args.check:
            if bad:
                raise Refused(bad)
            return print("설계가 기준을 모두 넘었습니다.")
        for step in (b.settings, b.abilities, b.objects):
            step()
        if args.extra_objects:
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
            for c, t in ((5, 2), (1, 0), (0, 1)):
                if play.game(arena, c, t, 0)["end"] == "안 끝남":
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
    print(f"{args.out}: {info['width']}x{info['height']}, 트리거 {info['triggers']}개, 유닛 {info['units']}개, 돈줄 {len(D.pads)}곳, 길막 {len(D.d['barriers'])}줄, "
          f"시계 {D.d['numbers']['limit']} (실제 {D.limit * play.TIMER_UNIT / 60:.0f}분), EUD 없음")
    for x in moved:
        print("  유닛이 나올 자리:", x)


def main(argv=None):
    ap = argparse.ArgumentParser(description="약올리기 맵을 설계 파일로 만든다")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--design", help="설계 JSON. 쓰는 법은 NOTES.md '새 맵을 설계하는 순서'")
    ap.add_argument("--check", action="store_true", help="맵을 내보내지 않고 검사만 한다")
    ap.add_argument("--fit", metavar="새설계.json", help="인원 보너스(handicap)와 컴퓨터의 세기를 재서 맞춘 설계를 적는다")
    ap.add_argument("--only", nargs="*", metavar="시민:술래", help="--fit 이 맞출 인원만 고른다. 예: 1:2 2:2 (컴퓨터는 0)")
    ap.add_argument("--keep-refused", action="store_true", help="재지 않고 눈으로 볼 맵만 만든다. 거절될 설계면 '<이름>-거절됨.scx' 가 된다")
    ap.add_argument("--games", type=int, default=12, help="인원마다 돌릴 판 수. 기준을 벗어나면 세 배를 더 돌린다")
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
