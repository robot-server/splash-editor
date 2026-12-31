"""설계를 맵에 들어갈 것으로 바꾼다: 유닛과 값, 생산 구역의 건물, 이름과 글, 로케이션, 놓을 유닛."""
import math

import bw
import design
import land
from common import CYCLE, FOE, NEUTRAL, SIDE, SPEED, TILESETS, RecipeError, scmap, unit_table

KEEPERS = {"exchange": ("Terran Ghost", "Samir Duran (Ghost)", "Terran Firebat"), "heal": ("Terran Medic", "Protoss High Templar", "Terran SCV"),
           "hero": ("Alexei Stukov (Ghost)", "Infested Duran", "Sarah Kerrigan (Ghost)"), "draw": ("Tassadar (Templar)", "Protoss High Templar", "Zeratul (Dark Templar)"),
           "merge": ("Protoss High Templar", "Infested Kerrigan (Infested Terran)", "Protoss Dark Templar")}
RUNNER, TICKETS = "Terran Civilian", ("Protoss Dark Archon", "Terran SCV", "Protoss High Templar", "Terran Medic")
# 죽음 수를 변수로 쓰는 유닛. 저절로 오르지 않는 것들이고, 맵에 놓은 것은 건너뛴다. 153번은 splash-cli 가 145로 읽어 넣지 않는다
COUNTERS = ("Disruption Web", "Scanner Sweep", "Cantina (Unused)", "Dark Swarm", "Cave-in (Unused)", "Ruins (Unused)", "Cave (Unused)", "Repair Bay (Unused)",
            "Mining Platform (Unused)", "Khadarin Crystal Formation (Unused)", "Starbase (Unused)", "Mercenary Gunship (Unused)", "Cargo Ship (Unused)",
            "Independent Command Center (Unused)", "Independent Starport (Unused)", "Independent Jump Gate (Unused)", "Floor Hatch (Unused)", "Unused Zerg Building 1",
            "Unused Protoss Building 1", "Unused Protoss Building 2", "Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door",
            "Floor Missile Trap", "Floor Gun Trap", "Left Wall Missile Trap", "Left Wall Flame Trap", "Right Wall Missile Trap", "Right Wall Flame Trap", "Zerg Marker",
            "Terran Marker", "Protoss Marker", "Young Chrysalis", "Psi Emitter", "Data Disc", "Khaydarin Crystal", "Mineral Cluster Type 1", "Mineral Cluster Type 2",
            "Protoss Vespene Gas Orb Type 1", "Protoss Vespene Gas Orb Type 2", "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2",
            "Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2")
SUPPLY = {"terran": 109, "protoss": 156, "zerg": 42}
SCORE = 128                       # 주사위의 눈 수


class Plan:
    def __init__(self, source, piece=None, triggers=""):
        d = self.d = design.load(source, piece)
        bad, self.filled = design.fill(d)
        if bad:
            raise RecipeError(f"설계에 고칠 칸이 {len(bad)}개 있습니다. 칸의 뜻은 --form 으로 봅니다.\n  " + "\n  ".join(bad[:15]))
        if d["land"]["tileset"] not in TILESETS:
            raise RecipeError(f"land.tileset 은 {', '.join(TILESETS)} 가운데서 고르세요.")
        self.stats, self.more = unit_table(), triggers
        self.ids = {s["name"]: n for n, s in self.stats.items()}
        self.seats, self.size = range(1, d["players"] + 1), d["size"]
        self.party, self.scale = min(d["party"], d["players"]), bool(d["scale"])
        self.train, self.draw, self.merge = (d["recruit"][k] for k in ("train", "draw", "merge"))
        self.levels, self.crowd, self.gift = (d["options"].get(k) for k in ("levels", "crowd", "gift"))
        self.healer, self.field, self.boss = d["heal"]["healer"], d["heal"]["field"], d["end"]["boss"]
        self.ours = {k: self.fighter(k, u) for k, u in d["units"].items() if not k.startswith("_")}
        self.foes = {k: self.fighter(k, u) for k, u in d["foes"].items() if not k.startswith("_")}
        self.sites, self.rooms = [dict(s) for s in d["sites"]], {r["id"]: r for r in d["rooms"]}
        self.order = {s["id"]: i for i, s in enumerate(self.sites, 1)}
        self.walls = [k for k in d["names"]["clutter"]] or ["Zerg Creep Colony"]
        self.hordes, self.posts, self.clutter = [], [], []
        self.heroes = {h["unit"] for h in d["heroes"]}
        self.pools = self.lots()
        import rules
        bad = rules.structure(self)
        if bad:
            raise RecipeError("설계를 이렇게 고치세요.\n- " + "\n- ".join(bad))
        self.kit = self.buildings()
        self.keeper = self.staff()
        self.yards = self.lay_yards()

    # --- 유닛 ---

    def number(self, unit):
        if unit not in self.ids:
            raise RecipeError(f"없는 유닛입니다: {unit} (영문 이름을 그대로 적으세요)")
        return self.ids[unit]

    def stat(self, unit):
        return self.stats[self.number(unit) if isinstance(unit, str) else unit]

    def parts(self, n):
        s = self.stats[n]
        return [s] + ([self.stats[s["subunit1"]]] if s["subunit1"] != 228 else [])

    def guns(self, n):
        return {p[k + "_weapon"] for p in self.parts(n) for k in ("ground", "air")} - {130}

    def fighter(self, key, u):
        """설계의 유닛 한 줄에 게임의 값을 붙인다. 모의와 표가 함께 쓴다."""
        n, s = self.number(u["unit"]), self.stat(u["unit"])
        ground = next((p for p in self.parts(n) if p["ground_weapon"] < 130), None)
        air = next((p for p in self.parts(n) if p["air_weapon"] < 130), None)
        gun = ground or air
        return {**u, "key": key, "id": n, "size": s["size"] - 1, "flyer": s["flyer"], "body": s["place_w"] * s["place_h"], "score": s["destroy_score"],
                "ground": bool(ground), "air": bool(air), "type": gun["ground_dmg_type" if ground else "air_dmg_type"] if gun else 0,
                "hits": min(2, max(1, gun["ground_hits" if ground else "air_hits"])) if gun else 1,
                "gap": gun["ground_cooldown" if ground else "air_cooldown" if "air_cooldown" in gun else "ground_cooldown"] / (1000 / 42) if gun else 1,
                "far": gun["ground_range" if ground else "air_range"] >= 64 if gun else False, "wide": bool(gun and gun["splash_outer"]),
                "speed": SPEED.get(n, 3), "supply": s["supply"]}

    def race(self, n):
        name = self.stats[n]["name"]
        for key, race in (("Zerg", "zerg"), ("Protoss", "protoss"), ("Terran", "terran")):
            if name.startswith(key):
                return race
        return "terran"

    def buildings(self):
        """사람마다 놓을 건물 번호. 뽑는 유닛과 업그레이드에 필요한 것을 표에서 찾는다."""
        need, d = [], self.d

        def add(n):
            if n not in need:
                need.append(n)
        made = [self.ours[k]["id"] for k in (self.train or {}).get("units", [])] + ([self.number(self.healer["unit"])] if self.healer else [])
        for n in made:
            base = bw.MORPH.get(n, (n,))[0]
            maker = next((b for b, units in bw.MADE_AT.items() if base in units), None)
            if maker is None or n == 5:
                raise RecipeError(f"{self.stats[n]['name']} 은 건물에서 뽑을 수 없습니다. 뽑기권이나 영웅으로 쓰거나 다른 유닛을 적으세요.")
            add(maker)
            for alt in (*bw.UNIT_NEEDS.get(base, []), *bw.UNIT_NEEDS.get(n, [])):
                add(next((b for b in alt if b in need), alt[0]))
        lines = sorted({s[k] for u in self.ours.values() for s in self.parts(u["id"]) for k in ("armor_upgrade", "ground_dmg_upgrade", "air_dmg_upgrade")} & set(range(16)) - {15})
        for i in lines:
            add(next((b for b in need if i in bw.UPGRADES_AT.get(b, ())), None) or next(b for b, ups in bw.UPGRADES_AT.items() if i in ups))
            if d["upgrade"]["max"] > 1 and i in bw.LEVEL2_NEEDS:
                add(bw.LEVEL2_NEEDS[i])
            elif d["upgrade"]["max"] > 1 and i in (3, 4, 10, 11, 12):
                add(133)
        if any(n in bw.POWERED for n in need):
            add(bw.PYLON)
        return need

    def sheds(self):
        """인구 건물 {번호: 수}. 종족마다 인구가 따로다."""
        out = {}
        for race in {self.race(self.ours[k]["id"]) for k in (self.train or {}).get("units", [])}:
            given = sum(self.stats[b]["supply_provided"] for b in self.kit if self.race(b) == race and b != bw.PYLON)
            each = self.stats[SUPPLY[race]]["supply_provided"]
            out[SUPPLY[race]] = max(0, math.ceil((self.d["supply"] * 2 - given) / each))
        return out

    def room_for(self, race="terran"):
        """실제로 뽑히는 인구. 인구 건물이 8씩 늘려 주어 적은 것보다 많을 때가 있다."""
        given = sum(self.stats[b]["supply_provided"] for b in self.kit if b != bw.PYLON) + sum(n * self.stats[b]["supply_provided"] for b, n in self.sheds().items())
        return max(self.d["supply"], given / 2)

    def lay_yards(self):
        """마당 하나의 건물 자리들과, 사람마다의 마당 자리."""
        shed = [b for b in self.sheds() if b not in self.kit and not self.stats[b]["flyer"]]
        sizes = sorted(((self.stats[b]["place_h"], self.stats[b]["place_w"], b) for b in [*self.kit, *shed]), reverse=True)
        bx, by = self.d["base"]["at"]
        rx, ry = self.d["base"]["r"]
        best = None
        for width in range(4, int(rx * 2) + 1):
            rows, x, y, tall, w = [], 0, 0, 0, 0
            for h_, w_, b in sizes:
                if x and x + w_ > width:
                    x, y, tall = 0, y + tall + 1, 0
                rows.append((b, x, y))
                x, tall, w = x + w_ + 1, max(tall, h_), max(w, x + w_)
            h = y + tall
            across = max(1, int((rx * 2 - 2 + 2) // (w + 2)))
            down = math.ceil(len(self.seats) / across)
            if w <= rx * 2 - 2 and down * (h + 1) <= ry * 2 - 1 and (best is None or w * h < best[0]):
                best = (w * h, rows, w, h, across, down)
        if not best:
            area = sum((h_ + 1) * (w_ + 1) for h_, w_, _b in sizes) * len(self.seats)
            raise RecipeError(f"생산 구역(base)이 좁아 건물이 안 들어갑니다. 한 사람에 건물 {len(sizes)}채, 모두 {area}칸쯤 듭니다. base.r 을 키우세요(지금 {rx * 2:.0f}×{ry * 2:.0f}).")
        _a, rows, w, h, across, down = best
        left, top = bx - (across * (w + 2) - 2) / 2, by - (down * (h + 1) - 1) / 2
        self.yard_size = (w, h)
        self.plot = rows
        return {p: (round(left + (i % across) * (w + 2)), round(top + (i // across) * (h + 1))) for i, p in enumerate(self.seats)}

    def staff(self):
        """서 있는 사람들의 유닛. 우리 유닛이나 적과 겹치면 다른 것으로 바꾼다."""
        used = {u["id"] for u in [*self.ours.values(), *self.foes.values()]} | {self.number(s["unit"]) for s in self.sites}
        used |= {self.number(r["unit"]) for r in (self.levels or {}).get("rows", [])}
        out = {}
        want = ["exchange", "heal"] + [k for k, on in (("hero", any(h["by"] == "ore" for h in self.d["heroes"])), ("draw", self.draw), ("merge", self.merge)) if on]
        for key in want:
            same = KEEPERS[key]
            unit = next((u for u in same if u in self.ids and self.ids[u] not in used and self.stat(u)["place_w"] == 1), None)
            if not unit:
                raise RecipeError(f"{key} 자리에 세울 유닛이 남지 않았습니다. {', '.join(same)} 가운데 하나는 units 와 foes 에서 쓰지 마세요.")
            out[key] = unit
            used.add(self.ids[unit])
        self.ticket = next((u for u in TICKETS if self.ids[u] not in used and u != (self.healer or {}).get("unit")), None)
        self.sight = [self.ids[RUNNER]]
        return out

    # --- 뽑기 ---

    def lots(self):
        """주사위로 정하는 것들 {이름: [(나오는 것, 첫 눈, 끝 눈)]}. 뽑기와 합치기가 같은 주사위를 쓴다."""
        raw = {}
        if self.draw:
            raw["draw"] = self.draw["pool"]
        for i, r in enumerate((self.merge or {}).get("rules", []), 1):
            raw[f"merge{i}"] = r.get("give") or {}
        out = {}
        for name, pool in raw.items():
            whole, at, rows = sum(pool.values()) or 1, 0, []
            for i, (what, share) in enumerate(pool.items()):
                end = SCORE if i == len(pool) - 1 else max(at + 1, round(sum(list(pool.values())[:i + 1]) / whole * SCORE))
                rows.append((what, at, end - 1))
                at = end
            out[name] = rows
        return out

    # --- 이름과 글 ---

    def values(self):
        d, (points, ore) = self.d, self.d["exchange"][0]
        out = {**{k: v for k, v in d["names"].items() if isinstance(v, str)}, **{k: u["name"] for k, u in {**self.foes, **self.ours}.items()},
               "points": points, "ore": ore, "start_ore": d["start"]["ore"], "goals": sum(bool(s["need"]) for s in self.sites), "players": d["players"], "upgrade": d["upgrade"]["first"]}
        out.update({s["id"]: s["name"] for s in self.sites})
        out.update({f"{k}_price": u["price"] for k, u in self.ours.items() if u["price"]})
        out.update({f"{h['unit']}_price": h["price"] for h in d["heroes"] if h["by"] == "ore"})
        if self.healer:
            out.update(healer=self.healer["name"], healer_price=self.healer["price"])
        if self.field:
            out["field_score"] = self.field["score"]
        if self.draw:
            out["draw_price"] = self.draw["price"]
        if self.merge:
            out["merge_price"] = self.merge["price"]
        if self.boss:
            out["boss"] = self.foes[self.boss["foe"]]["name"]
        if self.levels:
            out["wait"] = self.levels["wait"]
        if self.gift:
            out["gift"] = self.gift["amount"]
        return out

    def say(self, key, **more):
        """texts 의 글 하나. 트리거에 넣을 꼴로 준다."""
        text = self.d["texts"].get(key, key) if isinstance(key, str) else key
        return design.say(text, {**self.values(), **more}).replace("\n", "\\r\\n")

    def prize(self, reward):
        """받는 것을 글로."""
        r = reward or {}
        out = ([f"점수 {r['score']}점"] if r.get("score") else []) + ([f"미네랄 {r['ore']}"] if r.get("ore") else [])
        out += [f"{self.d['names']['ticket']} {r['tickets']}장"] if r.get("tickets") else []
        return ", ".join(out + [f"{self.ours[k]['name']} {n}기" for k, n in (r.get("units") or {}).items()])

    def price_of(self, key):
        """서 있는 사람의 이름 뒤에 붙는 값. 숫자는 모두 설계에서 읽는다."""
        d = self.d
        if key == "exchange":
            (points, ore), best = d["exchange"][0], self.crowd["percent"][0] if self.crowd else 100
            return f"{points}점에 {'최대 ' if self.crowd else ''}{round(ore * best / 100)}원"
        if key == "heal":
            return ("본진 " if self.field else "") + ("공짜" if d["heal"]["home"] else "안 됨") + (f", 밖 {self.field['score']}점" if self.field else "")
        if key == "hero":
            rows = [h for h in d["heroes"] if h["by"] == "ore"]
            return ", ".join(f"{self.ours[h['unit']]['name'] + ' ' if len(rows) > 1 else ''}{h['price']}원" for h in rows)
        if key == "draw":
            return f"{self.draw['price']}원" if self.draw["price"] else f"{d['names']['ticket']} 1장"
        return f"{self.merge['price']}원" if self.merge["price"] else "공짜"

    def names(self):
        """맵에 보이는 유닛 이름. 짓지 않은 것은 원래 이름이다."""
        d, out = self.d, {}
        for u in [*self.ours.values(), *self.foes.values(), *self.sites, *((self.levels or {}).get("rows", []))]:
            out[u["unit"]] = u["name"]
        if self.healer:
            out[self.healer["unit"]] = self.healer["name"]
        for key, unit in self.keeper.items():
            out[unit] = f"{d['names'][key]} ({self.price_of(key)})"
        out.update({k: v for k, v in d["names"]["clutter"].items() if any(k == c[0] for c in self.clutter)})
        if self.uses_ticket():
            out[self.ticket] = d["names"]["ticket"]
        if self.runners():
            out[RUNNER] = d["names"]["runner"] + (f" ({self.gift['amount']}원 보내기)" if self.gift else "")
        for i, w in enumerate(d["warps"]):
            out[("Warp Gate", "Protoss Temple")[i % 2]] = w["name"]
        return out

    def uses_ticket(self):
        gives = [s["reward"] or {} for s in self.sites] + [f["reward"] for f in self.d["feats"]]
        return bool(self.draw and (self.d["start"]["tickets"] or any(w == "ticket" for p in self.pools.values() for w, *_ in p) or any(g.get("tickets") for g in gives)))

    def runners(self):
        return self.d["start"]["how"] == "pick" or bool(self.levels or self.gift)

    # --- 자리 ---

    def picks(self):
        """고르는 견본과 심부름꾼 자리 [(유닛, 수, 자리)], [자리]."""
        hall, rows = self.d["start"]["hall"], self.d["start"]["picks"]
        (x, y), (rx, ry), n = hall["at"], hall["r"], len(rows)
        step = min(4.5, (rx * 2 - 4) / max(1, n - 1)) if n > 1 else 0
        return ([(r["unit"], r.get("count", 1), (x + (i - (n - 1) / 2) * step, y - ry / 2 + .5)) for i, r in enumerate(rows)],
                [(x + (p - (len(self.seats) + 1) / 2) * 1.4, y + ry / 2 - .5) for p in self.seats])

    def desk_seats(self):
        (x, y), (_rx, ry) = self.d["desk"]["at"], self.d["desk"]["r"]
        return [(x + (p - (len(self.seats) + 1) / 2) * 1.4, y + ry / 2 - .5) for p in self.seats]

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인, 무적)."""
        d, out = self.d, []

        def put(unit, x, y, owner, safe=False, corner=False):
            n = self.number(unit) if isinstance(unit, str) else unit
            w, t = self.stats[n]["place_w"], self.stats[n]["place_h"]
            if w * t > 1:
                x, y = (x, y) if corner else (round(x - w / 2), round(y - t / 2))
                out.append((n, x * 32 + w * 16, y * 32 + t * 16, owner, safe))
            else:
                out.append((n, round(x * 32), round(y * 32), owner, safe))
        (w, h), eyes = self.yard_size, [d["home"]["heal"], *d["land"]["reveal"]]
        for p, (x, y) in self.yards.items():
            for b, a, c in self.plot:
                for _ in range(max(1, self.sheds().get(b, 1))):
                    put(b, x + a, y + c, p, True, True)
            for b, n in self.sheds().items():
                if self.stats[b]["flyer"]:
                    out += [(b, round((x + w / 2) * 32), round((y + h / 2) * 32), p, True)] * n
            out.append((214, round((x + w / 2) * 32), round((y + h / 2) * 32), p, False))
            out += [(101, round(a * 32) + p * 4, round(b * 32), p, False) for a, b in eyes]
        sx, sy = d["home"]["start"]
        if d["start"]["how"] == "given":
            each = [k for k, n in d["start"]["give"].items() for _ in range(int(n))]
            for p in self.seats:
                for i, k in enumerate(each):
                    out.append((self.ours[k]["id"], round((sx + (i - (len(each) - 1) / 2) * 1.3) * 32), round((sy + (p - (len(self.seats) + 1) / 2) * 1.3) * 32), p, False))
        if d["start"]["how"] == "pick":
            stands, seats = self.picks()
            for k, _n, at in stands:
                put(self.ours[k]["unit"], *at, NEUTRAL, True)
            for p, at in zip(self.seats, seats):
                put(RUNNER, *at, p, True)
        if d["start"]["tickets"]:
            for p in self.seats:
                for i in range(d["start"]["tickets"]):
                    out.append((self.ids[self.ticket], round((sx + (i - (d["start"]["tickets"] - 1) / 2) * 1.3) * 32), round((sy + (p - (len(self.seats) + 1) / 2) * 1.2) * 32), p, True))
        if d["desk"]:
            for p, at in zip(self.seats, self.desk_seats()):
                put(RUNNER, *at, p, True)
            for r in (self.levels or {}).get("rows", []):
                put(r["unit"], *r["at"], NEUTRAL, True)
            for p, at in zip(self.seats, (self.gift or {}).get("at", [])):
                put("Terran Beacon", *at, p, True)
        spot = {**{k: d["home"][k] for k in ("exchange", "heal", "hero")}, **{k: d["recruit"][k]["at"] for k in ("draw", "merge") if d["recruit"][k]}}
        for key, unit in self.keeper.items():
            put(unit, *spot[key], NEUTRAL, True)
        for at in (self.field or {}).get("at", []):
            put(self.keeper["heal"], *at, NEUTRAL, True)
        for i, one in enumerate(d["warps"]):
            put(("Warp Gate", "Protoss Temple")[i % 2], *one["at"], NEUTRAL, True)
        for s in self.sites:
            put(s["unit"], *s["at"], FOE)
        for key, x, y in self.posts:
            put(self.foes[key]["unit"], x, y, FOE)
        for unit, x, y in self.clutter:
            put(unit, x, y, FOE)
        far = self.sites[-1]["at"]
        out.append((214, round(far[0] * 32), round(far[1] * 32) + 96, FOE, False))
        if self.trapped():
            out.append((214, round(far[0] * 32), round(far[1] * 32) + 96, SIDE, False))
        return out

    def goals(self):
        """부숴야 이기는 건물들의 id."""
        return self.d["end"]["sites"] or [s["id"] for s in self.sites if s["need"]]

    def trapped(self):
        """쏟아진 적을 다 잡아야 받는 건물들."""
        return [s for s in self.sites if s["pay"] == "cleared"]

    def places(self):
        """로케이션 이름 → 픽셀 상자."""
        d, (w, h) = self.d, self.size

        def near(at, a, b=None):
            (x, y), b = at, b or a
            return tuple(max(0, min(m * 32, round(v * 32))) for v, m in ((x - a / 2, w), (y - b / 2, h), (x + a / 2, w), (y + b / 2, h)))

        def over(shape):
            x0, y0, x1, y1 = land.box(shape)
            return tuple(round(max(0, min(m, v)) * 32) for v, m in ((x0, w), (y0, h), (x1, w), (y1, h)))
        home, out = d["home"], {"home": over(self.rooms["home"]), "base": over(d["base"])}
        out.update(heal=near(home["heal"], 9, 6), exchange=near(home["exchange"], 3, 2.4), arrive=near(home["start"], 5, 4))
        if "hero" in self.keeper:
            out["hero"] = near(home["hero"], 3, 2.4)
        for k in ("draw", "merge"):
            if d["recruit"][k]:
                out[k] = near(d["recruit"][k]["at"], 4, 3)
        if d["start"]["how"] == "pick":
            out["hall"] = over(d["start"]["hall"])
            out.update({f"pick{i}": near(at, 2.6) for i, (_k, _n, at) in enumerate(self.picks()[0], 1)})
        if d["desk"]:
            out["desk"] = over(d["desk"])
            out.update({f"level{i}": near(r["at"], 2.6) for i, r in enumerate((self.levels or {}).get("rows", []), 1)})
            out.update({f"gift{p}": near(at, 3, 2.4) for p, at in zip(self.seats, (self.gift or {}).get("at", []))})
        for s in self.sites:
            out[f"site-{s['id']}"], out[f"round-{s['id']}"] = near(s["at"], 6), near(s["at"], 14)
        for r in d["rooms"]:
            if any(s["room"] == r["id"] and (not s["need"] or any(w["how"] == "inside" for w in s["spawn"])) for s in self.sites):
                out[f"room-{r['id']}"] = over(r)
            if r["lock"]:
                out[f"lock-{r['id']}"], out[f"back-{r['id']}"] = self.gate(r, near)
        out.update({f"trap{i}": near(t["at"], t["size"]) for i, t in enumerate(d["traps"], 1)})
        out.update({f"raid{i}": near(r["at"], 3) for i, r in enumerate(d["raids"], 1)})
        out.update({f"horde{i}": near(g["at"], 2) for i, g in enumerate(self.hordes, 1)})
        out.update({f"field{i}": near(at, 5, 4) for i, at in enumerate((self.field or {}).get("at", []), 1)})
        for i, one in enumerate(d["warps"], 1):
            out[f"warp{i}"], out[f"exit{i}"] = near(one["at"], 6, 4), near(one["to"], 5)
        if self.boss:
            out["boss"] = near(self.boss["at"], 8)
        out.update({f"near-{k}": (0, 0, 96, 96) for k, u in self.ours.items() if (u["skill"] or {}).get("type") in ("summon", "heal")})
        return out

    def gate(self, room, near):
        """막아 둔 길의 (상자, 밀려나는 자리). 트리거 한 바퀴에 지나치지 못할 만큼 길다."""
        if room["ramp"]:
            (x, y), way = room["ramp"]["at"], room["ramp"]["down"]
            side, v = -1 if "left" in way else 1, -1 if way.startswith("up") else 1       # 내려가는 쪽
            return near((x - side * 2, y - v * 2), 9, 8), near((x + side * 7, y + v * 5), 4)
        line = next(r[2] for r in land.roads(self.d["rooms"]) if r[1] == room["id"])
        dots = [(a[0] + (b[0] - a[0]) * i / 40, a[1] + (b[1] - a[1]) * i / 40) for a, b in zip(line, line[1:]) for i in range(40)]
        free = [p for p in dots if land.depth(self.rooms[room["from"]], *p) < -.5 and land.depth(room, *p) < -.5]
        need = math.ceil(max(u["speed"] for u in self.ours.values()) * CYCLE * 1.25)
        if not free or math.dist(free[0], free[-1]) < need:
            raise RecipeError(f"방 {room['id']} 앞 길이 짧아 막을 수 없습니다. 두 방 사이를 {need + 2}타일 넘게 띄우세요.")
        (ax, ay), (bx, by), mid = free[0], free[-1], free[len(free) // 2]
        across, dx, dy = room["width"] + 9, abs(bx - ax), abs(by - ay)
        a, b = (need, across) if dx > 2 * dy else (across, need) if dy > 2 * dx else (across, across)
        half = (a * dx + b * dy) / (dx + dy) / 2 + 3.5
        back = next((p for p in reversed(dots[:dots.index(mid)]) if math.dist(p, mid) >= half), dots[0])
        return near(mid, a, b), near(back, 4)

    def crowded(self):
        """깔린 떼가 가장 많을 때의 수."""
        times, most = self.d["players"] if self.scale else self.party, max((r.get("laid", 0) for r in self.levels["rows"]), default=0) if self.levels else 0
        return round(sum(self.laid(n, times) for r in self.d["rooms"] for g in r["laid"] for n in g["foes"].values() for _ in range(int(g["groups"]))) * (1 + most / 100))

    @staticmethod
    def laid(n, times):
        """설계에 n 기로 적은 떼가 times 명 몫일 때 깔리는 수."""
        return int(n - n // 2 + n // 2 * times)

    def limit(self):
        """적이 이만큼이면 건물이 더 보내지 않는다."""
        return max(700, min(1300, self.crowded() + 400))
