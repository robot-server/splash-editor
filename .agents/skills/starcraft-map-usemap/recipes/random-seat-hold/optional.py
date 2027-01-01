"""설계의 `options` 에 적었을 때만 켜지는 요소: 일꾼과 개수가 정해진 건물(`build`), 상점(`shop`).

적지 않으면 여기 있는 것은 하나도 쓰이지 않고 맵은 예전과 같다. 칸의 뜻과 켤 때는 NOTES.md 의 "선택 항목" 에 있다.
유닛, 값, 글은 모두 설계에서 오고, 어떤 일꾼이 무엇을 지을 수 있는지는 data/units.json 의 build 에 있다.
"""
import collections
import heapq
import math

import plan as P
import roles

KEYS = ("worker", "work", "frame")     # 설계의 units 에 끼워 넣는 이름: 일꾼, 건물, 짓는 동안의 건물
READ, PICK, WALK = 15, 4, 4            # 안내를 읽고, 세트를 하나 고르고, 일꾼이 한 자리로 걸어가는 데 드는 초(어림)
BODY = {1: (24, 24), 2: (38, 32)}      # 덩치마다 지나가는 데 드는 [가로, 세로] 픽셀. 저글링 16x16, 히드라 21x23, 드라군·아콘 32x32, 울트라 38x32
SPOTS = 6                              # 자리마다 건물 놓을 데가 한도의 이만큼은 있어야 어디에 지을지 고를 수 있다
PAID, SWAP = "Zerg Spire", "Zerg Ultralisk Cavern"      # 사람마다 쓰는 죽음 수: 돈을 받았나, 건물을 바꾸는 중인가


class Build:
    def __init__(self, design):
        """일꾼과 건물을 설계의 유닛과 세트에 끼워 넣는다."""
        self.d, f = design, design.faults
        data = design.data
        self.o = o = data["options"]["build"]
        crew, works = P.CATALOG["build"]["workers"], P.CATALOG["build"]["works"]
        self.kind, self.limit, self.price, self.repair = crew.get(str(o["worker"]["id"])), o["limit"], o["price"], o.get("repair", 0)
        self.money, self.sets = self.limit * self.price, list(o["sets"])
        where = "options.build."
        if not self.kind:
            f.add("선택 항목", where + "worker.id", "일꾼으로 쓸 수 있는 것: " + ", ".join(f"{i} {w['name']}" for i, w in crew.items()))
        else:
            for text in self.cannot(o["work"]["id"]):
                f.add("선택 항목", where + "work.id", f"{self.kind['name']} 로 {P.with_particle(design.stats[str(o['work']['id'])]['name'], '을')} 지을 수 없습니다. {text}. 재 본 것: " + ", ".join(f"{i} {w['name']}" for i, w in works.items()))
            if self.kind.get("once") and o["limit"] > 1:
                f.add("선택 항목", where + "limit", f"{self.kind['name']}은 건물로 변합니다. 세트에 하나뿐이라 한 채만 짓습니다. 1 로 적으세요")
        if self.repair and self.kind and not self.kind.get("repairs"):
            f.add("선택 항목", where + "repair", f"{self.kind['name']} 는 수리를 못 합니다. 이 칸을 지우세요")
        if self.repair >= self.price:
            f.add("선택 항목", where + "repair", f"건물 값({self.price})보다 적어야 합니다. 같거나 많으면 싸움 중에도 건물을 짓습니다")
        for key in KEYS:
            if key in data["units"]:
                f.add("선택 항목", f"units.{key}", "선택 항목이 쓰는 이름입니다. 다른 이름으로 바꾸세요")
        for sid, spec in o["sets"].items():
            if sid not in data["sets"] or "random" in data["sets"][sid]:
                f.add("선택 항목", where + f"sets.{sid}", "sets 에 없거나 랜덤 상자입니다. 유닛이 적힌 세트의 이름을 적으세요")
            for key in spec["units"]:
                if key not in data["units"]:
                    f.add("선택 항목", where + f"sets.{sid}.units.{key}", "units 에 없는 이름입니다. 일꾼은 적지 않아도 하나 붙습니다")
        for i, hall in enumerate(data["halls"], 1):
            plain = [s for s in hall["sets"] if "units" in data["sets"].get(s, {})]
            if data["rules"].get("start") == "timer" and hall["sets"] and hall["sets"][0] in self.sets:
                f.add("선택 항목", where + f"sets.{hall['sets'][0]}", f"{i}번 방의 첫 세트입니다. 시간이 다 됐을 때 나가는 세트라 지을 틈이 없습니다. 다른 세트에 일꾼을 넣으세요")
            if plain and set(plain) <= set(self.sets):
                f.add("선택 항목", where + "sets", f"{i}번 방의 세트에 모두 일꾼이 있습니다. 일꾼을 고를지 말지 정할 것이 없어집니다")
        f.stop()
        first, base = works.get(str(o["work"]["id"]), {}), self.kind["base"]
        self.holds, self.room, self.swaps = set(first.get("holds", [])), first.get("room", 0), base != o["work"]["id"]
        work = {k: v for k, v in o["work"].items() if k != "seconds"}
        self.added = {"worker": o["worker"], "work": work, **({"frame": {**{k: v for k, v in work.items() if k not in ("hit", "hit_air")}, "id": base}} if self.swaps else {})}
        self.made = "frame" if self.swaps else "work"          # 일꾼이 버튼을 눌러 짓는 것
        data["units"].update(self.added)
        used = lambda: {k for s in data["sets"].values() for k in s.get("units", {})}
        before = used()
        for sid, spec in o["sets"].items():
            data["sets"][sid].update(units={**spec["units"], "worker": 1}, note=spec["note"])
        for key in before - used() - {k for st in data["stages"] for k, _n, _t in st["waves"]}:
            del data["units"][key]                             # 바뀐 세트에만 있던 유닛
        data["theme"]["objectives"] += "\n" + o["text"]["objective"]
        sizes = [design.stats[str(i)] for i in (base, o["work"]["id"])]
        self.w, self.h = max(x["place_w"] for x in sizes), max(x["place_h"] for x in sizes)

    def cannot(self, unit):
        """이 건물을 못 짓는 까닭."""
        who, base = self.d.roles, self.kind["base"]
        if unit == base:
            return []
        if not who.has(unit, roles.BUILDING) or unit == roles.START or who.has(unit, roles.HARD):
            return ["플레이어가 지을 건물이 아닙니다"]
        out = roles.facts().limits(who.name(unit))
        if who.has(unit, roles.PSI):
            out.append("파일런 힘이 있어야 켜지는데, 지은 파일런이 이 건물로 바뀌면서 힘이 끊깁니다")
        if who.has(unit, roles.GAS) or who.has(unit, roles.ADDON):
            out.append("가스나 다른 건물 옆에만 섭니다")
        return out

    def check_units(self, used, guns):
        """일꾼과 건물이 다른 유닛과 종류나 무기가 겹치지 않는지, 쏘는 건물에 피해를 적었는지."""
        d, f = self.d, self.d.faults
        for key, spec in self.added.items():
            where, body = f"options.build.{'worker' if key == 'worker' else 'work'}", d.body(spec["id"])
            if spec["id"] in used:
                f.add("선택 항목", where + ".id", f"units.{used[spec['id']]} 와 같은 유닛입니다. 능력치는 종류마다 하나뿐이라 다른 것으로 바꾸세요")
            if body["ground_weapon"] != P.NONE and body["ground_weapon"] in guns:
                f.add("선택 항목", where + ".id", f"units.{guns[body['ground_weapon']]} 와 같은 무기를 씁니다. 다른 것으로 바꾸세요")
            if key != "work":
                continue
            for field, gun, what in (("hit", body["ground_weapon"], "땅"), ("hit_air", P.NONE if body["air_weapon"] == body["ground_weapon"] else body["air_weapon"], "공중")):
                if (gun != P.NONE) != (field in spec):
                    f.add("선택 항목", f"{where}.{field}", f"{what}을 쏘는 건물이라 피해를 적어야 합니다" if gun != P.NONE else f"{what}을 쏘지 않는 건물입니다. 이 칸을 지우세요")
            if str(spec["id"]) not in P.CATALOG["build"]["works"]:
                f.tell(where + ".id", "재 보지 않은 건물입니다. 지은 뒤 제대로 바뀌어 서는지 게임에서 확인하세요" + (". 크립이 있어야 서는 건물입니다" if d.roles.has(spec["id"], roles.CREEP) else ""))

    def values(self):
        """글에 쓸 수 있는 값. 유닛 이름은 ${worker} 와 ${work} 로 나온다."""
        return {"money": self.money, "price": self.price, "limit": self.limit, "repair": self.repair}

    def texts(self):
        o = self.o
        return [(f"options.build.text.{k}", v) for k, v in o["text"].items()] + [(f"options.build.sets.{k}.note", s["note"]) for k, s in o["sets"].items()]

    def halls(self):
        """일꾼이 나올 수 있는 방 번호. 랜덤 상자에서 나오는 것도 센다."""
        d = self.d
        return {i for i, hall in enumerate(d.halls, 1) if any(set(d.outcomes(s)) & set(self.sets) for s in hall["sets"] if s in d.sets)}

    def check(self):
        """유닛을 바꾼 뒤에도 맞는지, 준비 시간 안에 다 지을 수 있는지."""
        d, f, o = self.d, self.d.faults, self.o
        if self.holds:
            for sid in self.sets:
                n = sum(n for k, n in d.group(sid).items() if d.units[k]["id"] in self.holds)
                if n < self.room:
                    names = ", ".join(P.CATALOG["units"][str(i)]["name"] for i in sorted(self.holds))
                    f.add("선택 항목", f"options.build.sets.{sid}.units", f"{o['work']['name']} 에 들어갈 유닛이 {n}기뿐입니다. {self.room}기는 넣으세요 ({names})")
        seconds = o["work"]["seconds"]
        build = self.limit * WALK + seconds if self.kind.get("together") else self.limit * (WALK + seconds)
        for i, st in enumerate(d.stages if "prep" in d.rules else [], 1):
            have, need = d.rules["prep_first" if i == 1 else "prep"], READ + PICK * d.picks + build
            if st["hall"] in self.halls() and need > have:
                f.add("선택 항목", "options.build.work.seconds", f"{d.picks}번 고르고 {self.limit}채를 지으려면 {need}초쯤 드는데 {i}단계 준비 시간은 {have}초입니다. seconds 나 limit 를 줄이거나 rules.prep 을 늘리세요")
                break

    def body(self):
        """가장 큰 적이 지나가는 데 드는 가로와 세로(픽셀)."""
        from balance import WIDE
        return max(BODY[2 if self.d.units[k]["id"] in WIDE else 1] for st in self.d.stages for k in self.d.foes(st) if not self.d.flies(k))

    def locations(self, out):
        """사람마다 하나씩: 다 지은 건물을 따라가는 작은 네모와, 그 건물이 차지하는 네모."""
        if self.swaps:
            for p in range(1, self.d.people + 1):
                x, y = self.d.seats[(p - 1) % self.d.n]["at"]                # 처음 자리일 뿐이다. 쓰기 바로 전에 옮긴다
                out[f"site{p}"] = [x - .5, y - .5, x + .5, y + .5]
                out[f"pad{p}"] = [x - self.w / 2, y - self.h / 2, x + self.w / 2, y + self.h / 2]

    # --- 트리거 ---

    def clean(self):
        """건물을 치우는 액션. 벙커에 든 유닛이 밖으로 나와야 부대를 거둘 수 있어서 부대보다 먼저 치운다."""
        return [f'Remove Unit("Current Player", "{self.d.name(k)}")' for k in ("work", "frame") if k in self.added]

    def triggers(self, maker):
        from recipe import FOE, FIGHT, PHASE, PICK as CHOSE, PREP, REST, isd, setd
        d, add, me = self.d, maker.add, "Current Player"
        ore = lambda n: f'Set Resources("{me}", Set To, {n}, ore)'
        bring = lambda what, place, how, n: f'Bring("{me}", "{what}", "{place}", {how}, {n})'
        worker = d.name("worker")
        add(maker.all, [isd(FOE, PHASE, PREP), isd(me, PAID, 0), bring(worker, "Anywhere", "At least", 1)],
            [ore(self.money), setd(me, PAID, 1), maker.show(self.o["text"]["start"])])
        # 싸움이 시작되면 건물 값보다 적은 돈만 남아 더 못 짓는다
        add(maker.all, [isd(FOE, PHASE, FIGHT), isd(me, PAID, 1)], [ore(self.repair), setd(me, PAID, 2), maker.show(self.o["text"]["fight"])])
        add(maker.all, [isd(FOE, PHASE, REST)], self.clean() + [setd(me, SWAP, 0)])
        if not self.swaps:
            return
        frame, work = d.name("frame"), d.name("work")
        for p in maker.people:
            who, site, pad = f"Player {p}", f"site{p}", f"pad{p}"
            put = f'Create Unit("{me}", "{work}", 1, "{site}")'
            # 자리를 비우고 바꾼 뒤, 비켜 둔 유닛을 그 둘레로 돌려놓는다. 대기실에 새 부대가 있을 때는 섞이지 않게 기다린다
            add(who, [bring(frame, "Anywhere", "At least", 1), isd(me, SWAP, 0), isd(me, CHOSE, 0), bring("Men", "camp", "At most", 0)],
                [f'Move Location("{me}", "{frame}", "Anywhere", "{site}")', f'Move Location("{me}", "{frame}", "Anywhere", "{pad}")',
                 f'Remove Unit At Location("{me}", "{frame}", All, "{site}")', f'Move Unit("{me}", "Men", All, "{pad}", "camp")', put,
                 f'Move Unit("{me}", "Men", All, "camp", "{pad}")', setd(me, SWAP, 1)])
            add(who, [isd(me, SWAP, 1), bring(work, site, "At least", 1)], [setd(me, SWAP, 0)])
            # 적이 그 자리에 있어 못 놓았으면 놓일 때까지 다시 놓는다
            add(who, [isd(me, SWAP, 1)], [put])

    def reset(self):
        """새 단계: 남은 돈과 표시를 지운다. 돈은 다음 단계로 넘어가지 않는다."""
        from recipe import setd
        me = "Current Player"
        return self.clean() + [f'Set Resources("{me}", Set To, 0, ore)', setd(me, PAID, 0), setd(me, SWAP, 0)]

    # --- 지형 ---

    def ground(self, cli, grid, each, faults):
        """건물을 놓을 수 있는 데를 모두 찾고, 한도만큼 지어도 길이 막히지 않는지 본다."""
        import ground
        d, w, h, body = self.d, self.w, self.h, self.body()
        rows, zones, eggs = cli.tiles(0, 0, d.w, d.h), d.zones(), [(x, y) for wall in d.place["walls"] for x, y in wall["at"]]
        firm = [[bool(each.get(v, (0,) * 5)[2]) for v in row] for row in rows]
        self.spots, region = [], []
        for k in range(1, d.n + 1):
            shut = [zones[f"front{k}"], zones[f"back{k}"]]
            inside = ground.flood(grid, d.seats[k - 1]["at"], lambda a, b, shut=shut: any(z[0] * 4 <= a < z[2] * 4 and z[1] * 4 <= b < z[3] * 4 for z in shut))
            region.append(inside)
            found = []
            for y in range(d.h - h + 1):
                for x in range(d.w - w + 1):
                    if (int((x + w / 2) * 4), int((y + h / 2) * 4)) in inside and all(firm[y + b][x + a] for a in range(w) for b in range(h)) \
                            and not any(x - 1 < ex < x + w + 1 and y - 1 < ey < y + h + 1 for ex, ey in eggs):
                        found.append((x, y))
            self.spots.append(found)
            where = f"places.seats.{k}"
            if len(found) < self.limit * SPOTS:
                faults.add("선택 항목", where, f"{self.o['work']['name']} 을 놓을 데가 {len(found)}곳뿐입니다({self.limit * SPOTS}곳 넘게). 이 자리의 길을 건물을 지을 수 있는 바닥으로 칠하세요 (--list-floors)")
                continue
            need = self.blocks(found, inside, grid, eggs, body, d.lane_of(k))
            if need <= self.limit:
                faults.add("선택 항목", "options.build.limit", f"{k}번 자리는 {need}채로 길이 막힙니다(가장 큰 적의 몸 {body[0]}x{body[1]}픽셀). limit 를 줄이거나 길을 넓히세요")
        for lane in range(1, len(d.lanes) + 1):
            for j, k in zip(d.in_line(lane), d.in_line(lane)[1:]):
                a, b = self.spots[j - 1], self.spots[k - 1]
                if not any(max(abs(x - u) - w, 0) * 32 < body[0] and max(abs(y - v) - h, 0) * 32 < body[1] for x, y in a for u, v in b):
                    continue
                faults.add("선택 항목", f"places.seats.{k}.at", f"{j}번 자리와 건물이 맞닿아 둘이 함께 길을 막을 수 있습니다. 자리 사이를 벌리세요")

    def blocks(self, spots, inside, grid, eggs, body, lane):
        """길의 한쪽 가에서 다른 쪽 가까지 틈 없이 이으려면 몇 채가 드나. 틈은 적이 못 지나가는 간격이다. 바리케이드는 이미 있는 것으로 친다."""
        banks = {(x + a, y + b) for x, y in inside for a in (-1, 0, 1) for b in (-1, 0, 1) if 0 <= y + b < len(grid) and 0 <= x + a < len(grid[0]) and not grid[y + b][x + a]}
        near = lambda p, q: max(p[0] - q[2], q[0] - p[2], 0) < body[0] and max(p[1] - q[3], q[1] - p[3], 0) < body[1]
        groups, left = [], set(banks)
        while left:
            todo = collections.deque([left.pop()])
            group = [todo[0]]
            while todo:
                x, y = todo.popleft()
                for a in (-1, 0, 1):
                    for b in (-1, 0, 1):
                        if (x + a, y + b) in left:
                            left.discard((x + a, y + b))
                            todo.append((x + a, y + b))
                            group.append((x + a, y + b))
            groups.append(group)
        # 길의 왼쪽 가와 오른쪽 가. 길 안의 바위 같은 작은 덩어리는 이미 놓인 장애물로 친다
        def side(g):
            total = 0
            for x, y in g[::4]:
                (px, py), (dx, dy) = self.d.lane_point(self.d.arc(x / 4, y / 4, lane)[0], lane)
                total += (x / 4 - px) * dy - (y / 4 - py) * dx
            return total
        sides = [max((g for g in groups if side(g) * sign > 0), key=len, default=None) for sign in (1, -1)]
        if None in sides:
            return math.inf
        groups = sides + [g for g in groups if g is not sides[0] and g is not sides[1]]
        cells = lambda g: [(x * 8, y * 8, x * 8 + 8, y * 8 + 8) for x, y in g]
        nodes = [(0, cells(g)) for g in groups] + [(0, [(int(x * 32) - 16, int(y * 32) - 16, int(x * 32) + 16, int(y * 32) + 16)]) for x, y in eggs]
        nodes += [(1, [(x * 32, y * 32, (x + self.w) * 32, (y + self.h) * 32)]) for x, y in spots]
        best, todo = {0: 0}, [(0, 0)]
        while todo:
            n, i = heapq.heappop(todo)
            if i == 1:
                return n
            if n > best[i]:
                continue
            for j, (cost, rects) in enumerate(nodes):
                if n + cost < best.get(j, math.inf) and any(near(p, q) for p in nodes[i][1] for q in rects):
                    best[j] = n + cost
                    heapq.heappush(todo, (n + cost, j))
        return math.inf


class Shop:
    """상점: 단계를 막을 때마다 받는 돈으로 부대를 더 받거나, 자리를 다시 뽑거나, 지킬 곳을 회복한다.

    산 부대는 대기실에 나와 다음에 뽑힐 자리로, 이미 다 뽑았으면 마지막 자리로 간다(recipe.draw 의 늦게 나온 유닛 트리거).
    """
    KINDS = {"units": "units", "heal": "amount", "reroll": None}

    def __init__(self, design):
        self.d, f = design, design.faults
        self.o, self.items = design.data["options"]["shop"], design.data["options"]["shop"]["items"]
        if design.build:
            f.add("선택 항목", "options.shop", "build 와 함께 못 씁니다. 둘 다 미네랄을 써서 건물 값과 상점 돈이 섞입니다")
        for i, it in enumerate(self.items, 1):
            where = f"options.shop.items.{i}"
            if it["kind"] not in self.KINDS:
                f.add("선택 항목", where + ".kind", "units, reroll, heal 가운데 하나입니다")
                continue
            for key in ("units", "amount"):
                if (key in it) != (self.KINDS[it["kind"]] == key):
                    f.add("선택 항목", f"{where}.{key}", "kind 가 units 면 units, heal 이면 amount 를 적고 다른 것은 지우세요")
            if it["hall"] > len(design.halls):
                f.add("선택 항목", where + ".hall", f"방은 {len(design.halls)}개뿐입니다")
            for key in it.get("units", {}):
                if key not in design.units:
                    f.add("선택 항목", where + ".units", f"'{key}' 가 units 에 없습니다")
            if math.dist(it["beacon"], it["tag"]) > 5:
                f.add("선택 항목", where + ".tag", "비콘에서 5타일 안에 놓으세요. 멀면 값이 안 보입니다")
        if any(it["kind"] == "reroll" for it in self.items) and "no_seat" not in self.o["text"]:
            f.add("선택 항목", "options.shop.text.no_seat", "자리를 뽑기 전에 다시 뽑기를 밟았을 때의 글을 적으세요")
        if "${item}" not in self.o["text"]["bought"]:
            f.add("선택 항목", "options.shop.text.bought", "${item} 이 빠졌습니다")
        f.stop()
        design.theme["objectives"] += "\n" + self.o["text"]["objective"]

    def sold(self):
        return {k for it in self.items for k in it.get("units", {})}

    def spots(self, hall):
        return [it[k] for it in self.items if self.d.halls[it["hall"] - 1] is hall for k in ("beacon", "show", "tag")]

    def samples(self, hall):
        return [(it["show"], it["units"]) for it in self.items if it["hall"] == hall and it["kind"] == "units"]

    def values(self):
        return {"pay": self.o["pay"], "start": self.o["start"]}

    def texts(self):
        return [(f"options.shop.text.{k}", v) for k, v in self.o["text"].items()] + [(f"options.shop.items.{i}.name", it["name"]) for i, it in enumerate(self.items, 1)]

    def locations(self, out):
        for i, it in enumerate(self.items, 1):
            x, y = it["beacon"]
            out[f"shop{i}"] = [x - 1.5, y - 1, x + 1.5, y + 1]

    def check(self):
        d, least = self.d, min(it["price"] for it in self.items)
        if self.o["start"] + self.o["pay"] * (len(d.stages) - 1) < least:
            d.faults.add("선택 항목", "options.shop.pay", f"끝까지 모아도 가장 싼 것({least})을 못 삽니다")

    def spare(self, i):
        """i 단계(0부터)까지 받은 돈을 가장 싼 부대에 바로바로 쓴다고 칠 때 그 단계에 더 받는 유닛. 모의가 쓴다."""
        goods = [it for it in self.items if it["kind"] == "units" and it["hall"] == self.d.stages[i]["hall"]]
        purse, count = self.o["start"], 0
        if not goods:
            return {}
        it = min(goods, key=lambda x: x["price"])
        for _turn in range(i + 1):
            count = purse // it["price"]
            purse = purse - count * it["price"] + self.o["pay"]
        return {k: n * count for k, n in it["units"].items()}

    def triggers(self, maker):
        from recipe import DRAWN, FOE, LIFE, LIVES, ME, PHASE, PICK as CHOSE, PREP, QUOTA, atl, atm, isd, owner, setd, share
        d, add, man, me = self.d, maker.add, self.d.name("picker"), "Current Player"
        for i, it in enumerate(self.items, 1):
            here, back = f'Bring({ME}, "{man}", "shop{i}", At least, 1)', f'Move Unit({ME}, "{man}", All, "shop{i}", "hall{it["hall"]}")'
            word = dict(item=it["name"], price=it["price"])
            rich = [isd(FOE, PHASE, PREP), here, f'Accumulate({ME}, At least, {it["price"]}, ore)']
            pay = [f'Set Resources({ME}, Subtract, {it["price"]}, ore)', maker.show(self.o["text"]["bought"], **word), back]
            if it["kind"] == "units":
                add(maker.all, rich, pay + maker.create(it["units"]))
            elif it["kind"] == "heal":
                gain = [setd(FOE, LIVES, it["amount"], "Add")] + [f'Set Score("Player {p}", Add, {it["amount"]}, Custom)' for p in maker.people] if d.leaks else \
                    [f'Modify Unit Hit Points("{LIFE}", "{d.name("core")}", {min(100, it["amount"])}, 0, "core{c}")' for c in range(1, len(d.cores) + 1)]
                add(maker.all, rich, pay + gain)
            else:
                add(maker.all, [here, isd(me, DRAWN, 0)], [maker.show(self.o["text"]["no_seat"], **word), back])
                for k in range(1, d.n + 1):              # 그 자리의 부대를 대기실로 되돌리고 한 번 더 뽑는다. 같은 자리가 또 나올 수도 있다
                    for p in maker.people:
                        add(f"Player {p}", rich + [isd(me, DRAWN, k), isd(me, CHOSE, 0), isd(*owner(k), p)],
                            pay + [setd(*owner(k), 0), f'Move Unit({ME}, "Men", All, "seat{k}", "camp")', f'Remove Unit At Location({ME}, "{d.stats[str(d.mark)]["name"]}", All, "board{k}")',
                                   setd(me, DRAWN, 0), setd(me, CHOSE, 1)] + [setd(*x, 1, "Add") for x in ((me, QUOTA), share(p))])
            # 돈이 모자라면 그대로 세워 둔다. 모이면 바로 사진다. 고르는 시간이 아닐 때만 돌려보낸다
            for other in (atm(FOE, PHASE, PREP - 1), atl(FOE, PHASE, PREP + 1)):
                add(maker.all, [here, other], [back])
