"""설계를 맵에 들어갈 것으로 바꾼다: 유닛과 값, 생산 구역의 건물, 이름과 글, 로케이션, 놓을 유닛."""
import itertools
import math

import bw
import design
import land
from common import CYCLE, FOE, FRAMES, NEUTRAL, SIDE, SPEED, TILESETS, RecipeError, scmap, unit_facts, unit_table

# 설계의 staff 에 안 적은 자리에 세우는 유닛. 다른 데서 쓰는 것은 건너뛴다
KEEPERS = {"exchange": ("Terran Ghost", "Samir Duran (Ghost)", "Terran Firebat"), "heal": ("Terran Medic", "Protoss High Templar", "Terran SCV"),
           "hero": ("Alexei Stukov (Ghost)", "Infested Duran", "Sarah Kerrigan (Ghost)"), "draw": ("Tassadar (Templar)", "Protoss High Templar", "Zeratul (Dark Templar)"),
           "merge": ("Protoss High Templar", "Infested Kerrigan (Infested Terran)", "Protoss Dark Templar"),
           "jump": ("Protoss Dark Templar", "Zeratul (Dark Templar)", "Infested Duran", "Protoss High Templar")}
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
HALLS = {"terran": "Terran Command Center", "protoss": "Protoss Nexus", "zerg": "Zerg Hatchery"}
WORKERS = {"terran": "Terran SCV", "protoss": "Protoss Probe", "zerg": "Zerg Drone"}
SCRIPTS = {"terran": "TSUP", "protoss": "PSUP", "zerg": "ZSUP"}       # 캠페인 Insane. 원본이 쓰는 것
SCORE = 128                       # 주사위의 눈 수


def item(what):
    """주머니에 적은 것 한 줄: (이름, 수). "ticket*2" 는 둘이다."""
    name, _, n = what.partition("*")
    return name, int(n or 1)


class Plan:
    def __init__(self, source, piece=None, triggers=""):
        d = self.d = design.load(source, piece)
        bad, self.filled = design.fill(d)
        if bad:
            raise RecipeError(f"설계에 고칠 칸이 {len(bad)}개 있습니다. 칸의 뜻은 --form 으로 봅니다.\n  " + "\n  ".join(bad[:15]))
        if d["land"]["tileset"] not in TILESETS:
            raise RecipeError(f"land.tileset 은 {', '.join(TILESETS)} 가운데서 고르세요.")
        # 컴퓨터가 꼭 쓰는 자리: 적(P8), 쏟아진 적을 따로 세는 편, 스스로 움직이는 적 기지마다 하나. 나머지는 모두 사람이 앉는다
        self.most = 7 - any(s.get("pay") == "cleared" for s in d["sites"]) - len(d["towns"])
        d["players"] = d["players"] or max(1, self.most)
        self.stats, self.more = unit_table(), triggers
        self.ids = {s["name"]: n for n, s in self.stats.items()}
        self.seats, self.size = range(1, d["players"] + 1), d["size"]
        self.half, self.scale = math.ceil(d["players"] / 2), bool(d["scale"])
        self.train, self.draw, self.merge = (d["recruit"][k] for k in ("train", "draw", "merge"))
        self.levels, self.gift = (d["options"].get(k) for k in ("levels", "gift"))
        self.jump, self.towns = d["jump"], [dict(t) for t in d["towns"]]
        self.healer, self.field, self.boss = d["heal"]["healer"], d["heal"]["field"], d["end"]["boss"]
        self.ours = {k: self.fighter(k, u) for k, u in d["units"].items() if not k.startswith("_")}
        self.foes = {k: self.fighter(k, u) for k, u in d["foes"].items() if not k.startswith("_")}
        self.sites, self.rooms = [dict(s) for s in d["sites"]], {r["id"]: r for r in d["rooms"]}
        self.order = {s["id"]: i for i, s in enumerate(self.sites, 1)}
        self.walls = [k for k in d["names"]["clutter"]] or ["Zerg Creep Colony"]
        self.hordes, self.posts, self.clutter = [], [], []
        self.heroes = {h["unit"] for h in d["heroes"]}
        self.helpers = self.summoned()
        self.build = d["build"]
        self.worker = self.build["worker"]["unit"] if self.build else None
        self.runner = d["staff"].get("runner") or RUNNER
        self.pools = self.lots()
        import rules
        bad = rules.structure(self)
        if bad:
            raise RecipeError("설계를 이렇게 고치세요.\n- " + "\n- ".join(bad))
        free = [s for s in (SIDE, SIDE - 1) if s > d["players"] and not (s == SIDE and self.trapped())]
        for t, seat in zip(self.towns, free):        # 기지마다 컴퓨터 자리 하나
            t.update(seat=seat, placed=[(HALLS[t["race"]], *t["at"])])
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
        return [s] + ([self.stats[s["subunit1"]]] if s["subunit1"] != 228 else []) + ([self.stat(unit_facts.AMMO[s["name"]])] if s["name"] in unit_facts.AMMO else [])

    def loads(self):
        """탄을 채워 주어야 때리는 유닛들 {영문 이름: 탄 수}. 우리 것이든 적의 것이든 트리거가 채운다."""
        used = [u["unit"] for u in [*self.ours.values(), *self.foes.values()]] + list(self.helpers)
        return {u: 4 if "Interceptor" in unit_facts.AMMO[u] else 5 for u in dict.fromkeys(used) if u in unit_facts.AMMO}

    def guns(self, n):
        return {p[k + "_weapon"] for p in self.parts(n) for k in ("ground", "air")} - {130}

    def fighter(self, key, u):
        """설계의 유닛 한 줄에 게임의 값을 붙인다. 모의와 표가 함께 쓴다."""
        n, s = self.number(u["unit"]), self.stat(u["unit"])
        ground = next((p for p in self.parts(n) if p["ground_weapon"] < 130), None)
        air = next((p for p in self.parts(n) if p["air_weapon"] < 130), None)
        gun, load = ground or air, unit_facts.gun(u["unit"]) if s["name"] in unit_facts.AMMO else None
        shot = {"hits": 2 if "Carrier" in s["name"] else 1, "gap": load["cooldown"] / FRAMES, "far": True} if load else {}
        return {**u, "key": key, "id": n, "size": s["size"] - 1, "flyer": s["flyer"], "body": s["place_w"] * s["place_h"], "score": s["destroy_score"],
                "ground": bool(ground), "air": bool(air), "type": gun["ground_dmg_type" if ground else "air_dmg_type"] if gun else 0,
                "hits": min(2, max(1, gun["ground_hits" if ground else "air_hits"])) if gun else 1,
                "gap": gun["ground_cooldown" if ground else "air_cooldown" if "air_cooldown" in gun else "ground_cooldown"] / (1000 / 42) if gun else 1,
                "far": gun["ground_range" if ground else "air_range"] >= 64 if gun else False, "wide": bool(gun and gun["splash_outer"]),
                "speed": SPEED.get(n) or round((unit_facts.pace(s["name"]) or 4) * FRAMES / 32, 1), "supply": s["supply"], **shot}

    def summoned(self):
        """능력으로 나오는 유닛들 {영문 이름: 줄}."""
        out = {}
        for u in self.ours.values():
            s = u["skill"] or {}
            for one in s.get("chain") or ([s] if s.get("unit") else []):
                out[one["unit"]] = one
        return out

    def computers(self):
        """적 편 컴퓨터 자리. 맨 앞이 건물과 떼의 주인이다."""
        return [FOE] + ([SIDE] if self.trapped() else []) + [t["seat"] for t in self.towns]

    def once(self, pool, what):
        """팀이 이미 가졌으면 다시 굴리는 결과인가."""
        most, rule = max((u["stars"] for u in self.ours.values()), default=0), self.d["recruit"]
        big = pool == "rare" or pool.startswith("sum") and int(pool[3:]) >= (rule["unique_sum"] or 2 * most - 1)
        return bool(rule["unique"]) and big and self.ours.get(item(what)[0], {"stars": 0})["stars"] >= rule["unique"]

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
            maker = next((b for table in (bw.MADE_AT, bw.WORKERS_AT) for b, units in table.items() if base in units), None)
            if maker is None or n == 5:
                raise RecipeError(f"{self.stats[n]['name']} 은 건물에서 뽑을 수 없습니다. 뽑기권이나 영웅으로 쓰거나 다른 유닛을 적으세요.")
            add(maker)
            for alt in (*bw.UNIT_NEEDS.get(base, []), *bw.UNIT_NEEDS.get(n, [])):
                add(next((b for b in alt if b in need), alt[0]))
        if self.build:
            home, rows = self.number(self.worker), [self.number(x["unit"]) for x in self.build["list"]]
            add(next(b for b, units in bw.WORKERS_AT.items() if home in units))
            for n in rows:                               # 지을 것이 요구하는 건물도 처음부터 놓는다
                for alt in bw.BUILDS[home][n]:
                    add(next((b for b in alt if b in need), alt[0]))
        lines = sorted({s[k] for u in self.ours.values() for s in self.parts(u["id"]) for k in ("armor_upgrade", "ground_dmg_upgrade", "air_dmg_upgrade")} & set(range(16)) - {15})
        for i in lines:
            add(next((b for b in need if i in bw.UPGRADES_AT.get(b, ())), None) or next(b for b, ups in bw.UPGRADES_AT.items() if i in ups))
            if d["upgrade"]["max"] > 1 and i in bw.LEVEL2_NEEDS:
                add(bw.LEVEL2_NEEDS[i])
            elif d["upgrade"]["max"] > 1 and i in (3, 4, 10, 11, 12):
                add(133)
        if 166 in need and d["upgrade"]["max"] > 1 and any(u["shield"] for u in self.ours.values()):
            add(bw.LEVEL2_NEEDS[15])                     # 보호막 업그레이드도 2단계부터 요구 건물이 있다
        if any(n in bw.POWERED for n in need):
            add(bw.PYLON)
        return need

    def sheds(self):
        """인구 건물 {번호: 수}. 종족마다 인구가 따로다."""
        out = {}
        races = {self.race(self.ours[k]["id"]) for k in (self.train or {}).get("units", [])}
        for race in races | ({self.race(self.number(self.worker))} if self.build else set()):
            given = sum(self.stats[b]["supply_provided"] for b in self.kit if self.race(b) == race and b != bw.PYLON)
            each = self.stats[SUPPLY[race]]["supply_provided"]
            out[SUPPLY[race]] = max(0, math.ceil(((self.d["supply"] if race in races else 4) * 2 - given) / each))
        return out

    def room_for(self, race="terran"):
        """실제로 뽑히는 인구. 인구 건물이 8씩 늘려 주어 적은 것보다 많을 때가 있다."""
        given = sum(self.stats[b]["supply_provided"] for b in self.kit if b != bw.PYLON) + sum(n * self.stats[b]["supply_provided"] for b, n in self.sheds().items())
        return max(self.d["supply"], given / 2)

    def lay_yards(self):
        """마당 하나의 건물 자리들과, 사람마다의 마당 자리."""
        shed = [b for b, n in self.sheds().items() if n and b not in self.kit and not self.stats[b]["flyer"]]
        sizes = sorted(((self.stats[b]["place_h"], self.stats[b]["place_w"], b) for b in [*self.kit, *shed]), reverse=True)
        rx, ry = self.d["base"]["r"]
        powered = any(b in bw.POWERED for b in self.kit)
        best, dim = self.pack([sizes], sizes) if not powered else (None, False)
        for many in (1, 2, 3) if powered else ():        # 파일런을 끝에 두면 힘이 안 닿는 건물이 생긴다. 모두 켜지는 차례를 찾고, 하나로 모자라면 더 놓는다
            pylon, rest = next(s for s in sizes if s[2] == bw.PYLON), [s for s in sizes if s[2] != bw.PYLON]
            orders = []
            for at in itertools.combinations_with_replacement(range(len(rest), -1, -1), many):
                order = list(rest)
                for i in at:                             # 뒤에서부터 끼워 앞자리가 안 밀린다
                    order.insert(i, pylon)
                orders.append(order)
            best, blind = self.pack(orders, sizes)
            dim |= blind
            if best:
                break
        if dim and not best:
            raise RecipeError(f"생산 구역(base)이 너무 길쭉해 파일런의 힘이 안 닿는 건물이 생깁니다. 꺼진 건물은 버튼이 안 눌립니다. 파일런에서 가로 6칸, 세로 2칸 안에 들게 base.r 을 네모에 가깝게 바꾸거나 키우세요(지금 {rx * 2:.0f}×{ry * 2:.0f}).")
        if not best:
            area = sum((h_ + 1) * (w_ + 1) for h_, w_, _b in sizes) * len(self.seats)
            raise RecipeError(f"생산 구역(base)이 좁아 건물이 안 들어갑니다. 한 사람에 건물 {len(sizes)}채, 모두 {area}칸쯤 듭니다. base.r 을 키우세요(지금 {rx * 2:.0f}×{ry * 2:.0f}).")
        (bx, by), (_a, rows, w, h, across, down, gap) = self.d["base"]["at"], best
        left, top = bx - (across * (w + gap) - gap) / 2, by - (down * (h + 1) - 1) / 2
        self.yard_size = (w, h)
        self.plot = rows
        return {p: (round(left + (i % across) * (w + gap)), round(top + (i // across) * (h + 1))) for i, p in enumerate(self.seats)}

    def pack(self, orders, sizes):
        """건물 차례들 가운데 가장 작게 들어가고 모두 켜지는 것. (그것, 자리는 나는데 꺼지는 것이 있었나)"""
        (rx, ry), best, dim, count = self.d["base"]["r"], None, False, len(self.seats)
        for gap, width, order in ((g, w, o) for g in (2, 1) for w in range(4, int(rx * 2) + 1) for o in orders):
            if best and gap != best[6]:                  # 마당 사이는 두 칸. 모자랄 때만 한 칸으로 붙인다
                break
            rows, x, y, tall, w = [], 0, 0, 0, 0
            for h_, w_, b in order:
                if x and x + w_ > width:
                    x, y, tall = 0, y + tall + 1, 0
                rows.append((b, x, y))
                x, tall, w = x + w_ + 1, max(tall, h_), max(w, x + w_)
            h = y + tall
            across = min(count, max(1, int((rx * 2 - 2 + gap) // (w + gap))))
            down = math.ceil(count / across)
            if w <= rx * 2 - 2 and down * (h + 1) <= ry * 2 - 1 and (best is None or w * h < best[0]):
                mid = [(b, ((x + self.stats[b]["place_w"] / 2) * 32, (y + self.stats[b]["place_h"] / 2) * 32)) for b, x, y in rows]
                pylons = [at for b, at in mid if b == bw.PYLON]
                if all(bw.lit(at, pylons) for b, at in mid if b in bw.POWERED):
                    best = (w * h, rows, w, h, across, down, gap)
                else:
                    dim = True
        return best, dim

    def staff(self):
        """서 있는 사람들의 유닛. 설계의 staff 에 적은 것을 세우고, 안 적은 자리는 우리 유닛이나 적과 안 겹치는 것을 고른다."""
        picked = {k: v for k, v in self.d["staff"].items() if v}
        used = {u["id"] for u in [*self.ours.values(), *self.foes.values()]} | {self.number(s["unit"]) for s in self.sites}
        used |= {self.number(u) for u in (self.worker, *(b["unit"] for b in self.build["list"]))} if self.build else set()
        used |= {self.number(u) for u in picked.values()}
        used |= {self.number(r["unit"]) for r in (self.levels or {}).get("rows", [])} | {self.number(u) for u in self.helpers}
        out = {}
        want = ["exchange", "heal"] + [k for k, on in (("hero", any(h["by"] == "ore" for h in self.d["heroes"])), ("draw", self.draw), ("merge", self.merge), ("jump", self.jump)) if on]
        for key in want:
            if picked.get(key):
                out[key] = picked[key]
                continue
            same = KEEPERS[key]
            unit = next((u for u in same if u in self.ids and self.ids[u] not in used and self.stat(u)["place_w"] == 1 and not self.stat(u)["permanent_cloak"]), None)      # 늘 숨은 유닛은 사람들 눈에 안 보인다
            if not unit:
                raise RecipeError(f"{key} 자리에 세울 유닛이 남지 않았습니다. {', '.join(same)} 가 모두 다른 데 쓰입니다. staff.{key} 에 세울 유닛을 적으세요.")
            out[key] = unit
            used.add(self.ids[unit])
        free = [u for u in TICKETS if self.ids[u] not in used and u != (self.healer or {}).get("unit")]
        for key in ("ticket", "rare"):
            setattr(self, key, picked.get(key) or (free.pop(0) if free else None))
        return out

    # --- 뽑기 ---

    def lots(self):
        """주사위로 정하는 것들 {이름: [(나오는 것, 첫 눈, 끝 눈)]}. 뽑기와 합치기가 같은 주사위를 쓴다."""
        raw = {}
        if self.draw:
            raw["draw"] = self.draw["pool"]
            raw.update({"rare": self.draw["rare"]} if self.draw["rare"] else {})
        raw.update({f"sum{n}": pool for n, pool in ((self.merge or {}).get("sums") or {}).items()})
        if self.jump:                                # 어디로 떨어질지도 같은 주사위로 정한다
            raw["jump"] = {f"@{i}": 1 for i in range(1, len(self.jump["to"]) + 1)}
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
        if self.build:
            out.update(worker=self.build["worker"]["name"], worker_price=self.build["worker"]["price"])
        if self.field:
            out["field_score"] = self.field["score"]
        if self.draw:
            out["draw_price"] = self.draw["price"]
        if self.merge:
            out["merge_price"] = self.merge["price"]
        if self.jump:
            out["jump_price"] = self.jump["price"]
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
        out += [f"{self.d['names']['rare']} {r['rare']}장"] if r.get("rare") else []
        return ", ".join(out + [f"{self.ours[k]['name']} {n}기" for k, n in (r.get("units") or {}).items()])

    def price_of(self, key):
        """서 있는 사람의 이름 뒤에 붙는 값. 숫자는 모두 설계에서 읽는다."""
        d = self.d
        if key == "exchange":
            return "{}점에 {}원".format(*d["exchange"][0])
        if key == "heal":
            return ("본진 " if self.field else "") + ("공짜" if d["heal"]["home"] else "안 됨") + (f", 밖 {self.field['score']}점" if self.field else "")
        if key == "hero":
            rows = [h for h in d["heroes"] if h["by"] == "ore"]
            return ", ".join(f"{self.ours[h['unit']]['name'] + ' ' if len(rows) > 1 else ''}{h['price']}원" for h in rows)
        if key == "draw":
            return f"{self.draw['price']}원" if self.draw["price"] else f"{d['names']['ticket']} 1장"
        if key == "jump":
            return f"{self.jump['price']}원"
        return f"{self.merge['price']}원" if self.merge["price"] else "공짜"

    def names(self):
        """맵에 보이는 유닛 이름. 짓지 않은 것은 원래 이름이다."""
        d, out = self.d, {}
        for u in [*self.ours.values(), *self.foes.values(), *self.sites, *((self.levels or {}).get("rows", []))]:
            out[u["unit"]] = u["name"]
        if self.healer:
            out[self.healer["unit"]] = self.healer["name"]
        if self.build:
            out.update({self.worker: self.build["worker"]["name"], **{b["unit"]: b["name"] for b in self.build["list"]}})
        for key, unit in self.keeper.items():
            out[unit] = f"{d['names'][key]} ({self.price_of(key)})"
        out.update({k: v for k, v in d["names"]["clutter"].items() if any(k == c[0] for c in self.clutter)})
        if self.uses_ticket():
            out[self.ticket] = d["names"]["ticket"]
        if self.uses_ticket("rare"):
            out[self.rare] = d["names"]["rare"]
        out.update({unit: one["name"] for unit, one in self.helpers.items() if one.get("name")})
        if self.runners():
            out[self.runner] = d["names"]["runner"] + (f" ({self.gift['amount']}원 보내기)" if self.gift else "")
        for i, w in enumerate(d["warps"]):
            out[("Warp Gate", "Protoss Temple")[i % 2]] = w["name"]
        return out

    def uses_ticket(self, kind="ticket"):
        gives, at = [self.d["start"], *(s["reward"] or {} for s in self.sites), *(f["reward"] for f in self.d["feats"])], {"ticket": "tickets"}.get(kind, kind)
        return bool(self.draw and (any(item(w)[0] == kind for p in self.pools.values() for w, *_ in p) or any(g.get(at) for g in gives)))

    def lasting(self):
        """싸울 유닛이 없어도 지지 않게 하는 것들. 지는 조건(triggers)과 임무 글 검사(rules)가 같이 본다.

        돈은 건물에서 뽑을 수 있을 때만 친다. 뽑기는 유닛을 데려가야 하니 돈만 남아서는 아무것도 못 한다.
        """
        return {k for k, on in (("ore", self.train), ("ticket", self.uses_ticket()), ("rare", self.uses_ticket("rare"))) if on}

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

    def line(self, wide):
        """시작할 때 한 사람 몫(가로 wide 타일)이 서는 자리 {사람: (옆, 아래)}. 다섯이 넘고 한 사람 몫이 좁으면 두 줄로 선다."""
        n, cols = len(self.seats), 2 if len(self.seats) > 5 and wide < 3 else 1
        rows = math.ceil(n / cols)
        return {p: ((((p - 1) % cols) - (cols - 1) / 2) * (wide + .6), ((p - 1) // cols - (rows - 1) / 2) * (1.3 if rows < 6 else 1.15)) for p in self.seats}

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
            stand = self.line(len(each) * 1.3)
            for p in self.seats:
                for i, k in enumerate(each):
                    out.append((self.ours[k]["id"], round((sx + stand[p][0] + (i - (len(each) - 1) / 2) * 1.3) * 32), round((sy + stand[p][1]) * 32), p, False))
        if d["start"]["how"] == "pick":
            stands, seats = self.picks()
            for k, _n, at in stands:
                put(self.ours[k]["unit"], *at, NEUTRAL, True)
            for p, at in zip(self.seats, seats):
                put(self.runner, *at, p, True)
        cards = [self.ticket] * d["start"]["tickets"] + [self.rare] * d["start"]["rare"]
        stand = self.line(len(cards) * 1.3)
        for i, card in enumerate(cards):
            for p in self.seats:
                    out.append((self.ids[card], round((sx + stand[p][0] + (i - (len(cards) - 1) / 2) * 1.3) * 32), round((sy + stand[p][1]) * 32), p, True))
        if d["desk"]:
            for p, at in zip(self.seats, self.desk_seats()):
                put(self.runner, *at, p, True)
            for r in (self.levels or {}).get("rows", []):
                put(r["unit"], *r["at"], NEUTRAL, True)
            for p, at in zip(self.seats, (self.gift or {}).get("at", [])):
                put("Terran Beacon", *at, p, True)
        spot = self.spots()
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
        for t in self.towns:
            for unit, x, y in t["placed"]:
                put(unit, x, y, NEUTRAL if self.stat(unit)["name"].startswith(("Mineral", "Vespene")) else t["seat"])
            out.append((214, round(t["at"][0] * 32), round(t["at"][1] * 32), t["seat"], False))
        return out

    def goals(self):
        """부숴야 이기는 건물들의 id."""
        return self.d["end"]["sites"] or [s["id"] for s in self.sites if s["need"]]

    def trapped(self):
        """쏟아진 적을 다 잡아야 받는 건물들."""
        return [s for s in self.sites if s["pay"] == "cleared"]

    def spots(self):
        """서 있는 사람들의 자리."""
        d = self.d
        return {**{k: d["home"][k] for k in ("exchange", "heal", "hero")}, **{k: d["recruit"][k]["at"] for k in ("draw", "merge") if d["recruit"][k]}, "jump": (self.jump or {}).get("at")}

    def places(self):
        """로케이션 이름 → 픽셀 상자."""
        d, (w, h) = self.d, self.size

        def near(at, a, b=None):
            (x, y), b = at, b or a
            return tuple(max(0, min(m * 32, round(v * 32))) for v, m in ((x - a / 2, w), (y - b / 2, h), (x + a / 2, w), (y + b / 2, h)))

        def over(shape):
            x0, y0, x1, y1 = land.box(shape)
            return tuple(round(max(0, min(m, v)) * 32) for v, m in ((x0, w), (y0, h), (x1, w), (y1, h)))

        def stall(key, at, a, b):                        # 선 것이 건물이면 그 둘레까지 넓힌다
            s = self.stat(self.keeper[key])
            return near(at, max(a, s["place_w"] + 3) if s["place_w"] > 1 else a, max(b, s["place_h"] + 3) if s["place_h"] > 1 else b)
        home, out = d["home"], {"home": over(self.rooms["home"]), "base": over(d["base"])}
        out.update(heal=stall("heal", home["heal"], 9, 6), exchange=stall("exchange", home["exchange"], 3, 2.4), arrive=near(home["start"], 5, 4))
        if "hero" in self.keeper:
            out["hero"] = stall("hero", home["hero"], 3, 2.4)
        for k in ("draw", "merge"):
            if d["recruit"][k]:
                out[k] = stall(k, d["recruit"][k]["at"], 4, 3)
        if self.jump:
            out["jump"] = stall("jump", self.jump["at"], 3, 2.4)
            out.update({f"jump{i}": near(t["at"], 3) for i, t in enumerate(self.jump["to"], 1)})
        out.update({f"town{i}": near(t["at"], 22, 18) for i, t in enumerate(self.towns, 1)})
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
        reach = {"summon": 96, "heal": 96, "grow": 96, "mine": 96, "strike": 192, "erase": 192}
        out.update({f"near-{k}": (0, 0, *[reach[u["skill"]["type"]]] * 2) for k, u in self.ours.items() if (u["skill"] or {}).get("type") in reach})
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
        most = max((r.get("laid", 0) for r in self.levels["rows"]), default=0) if self.levels else 0
        return round(sum(self.laid(n, self.d["players"]) for r in self.d["rooms"] for g in r["laid"] for n in g["foes"].values() for _ in range(int(g["groups"]))) * (1 + most / 100))

    def many(self, n, people, grow=None):
        """혼자일 때 n 기인 적이 people 명일 때 나오는 수. 보정을 끄면 언제나 가득 찼을 때의 수다."""
        people = people if self.scale else self.d["players"]
        return int(n * (1 + (people - 1) * (self.d["grow"] if grow is None else grow)) + .5)

    def laid(self, n, people):
        return self.many(n, people, self.d["grow_laid"])

    def limit(self):
        """적이 이만큼이면 건물이 더 보내지 않는다."""
        return max(700, min(1300, self.crowded() + 400))
