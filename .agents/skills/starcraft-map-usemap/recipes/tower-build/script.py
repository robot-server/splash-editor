"""트리거와 로케이션, 처음 배치. 놀이의 규칙은 모두 여기서 나온다.

변수는 죽음 수로 둔다. 판 전체의 값과 자리마다의 값은 모두 컴퓨터(Player 8) 칸에, 그 사람이 스스로만 쓰는 값은 그 사람 칸에 둔다.
빈자리, 나간 자리, P9~P12 에 하는 Set Deaths 는 게임이 무시한다. 여기서는 그런 자리에 적어도 아무 일이 없게만 쓴다.
"""
import math
import os

import kit
import land
from kit import RecipeError, scmap

HOST, ME = "Player 8", "Current Player"
TURN, SWEEP, GRACE = 4, 28, 30        # 길 명령을 다시 내리는 바퀴, 멈춘 적을 다시 보내고 무적을 거는 바퀴, 나간 것으로 보는 바퀴
CROWD = 24                            # 나오는 자리에 이만큼 서 있으면 더 팔지 않는다


def ticks(seconds):
    return max(1, round(seconds / kit.CLOCK))


def turns(seconds):
    return max(1, round(seconds / kit.CYCLE))


def blocks(low, count):
    """[low, low+count) 를 스위치 몇 개만 보면 되는 덩이로: (첫 수, 안 봐도 되는 아래 비트 수)."""
    while count:
        size = (low & -low) or 64
        while size > count:
            size //= 2
        yield low, size.bit_length() - 1
        low, count = low + size, count - size


class Script:
    def __init__(self, d):
        self.d, self.out, self.vars = d, [], {}
        busy = set(d.used) | {t["id"] for t in d.towers} | {kit.COLONY, kit.PYLON} | {g["show"] for g in d.goods}
        busy |= set(d.need) | {kit.LABS[u["id"]][1] for u in d.d.get("upgrades", [])}        # 맵에 서 있는 건물의 칸은 비워 둔다
        self.cells = [n for n in kit.CELLS if n not in busy]
        self.seats = range(1, d.people + 1)
        self.last = len(d.waves)
        self.slots = d.slot_groups()
        self.own = d.rules["lose"]["who"] == "저마다"
        self.lives = d.rules["lose"]["by"] in ("닿으면", "목숨", "시간 안에")
        self.shown = d.rules["board"] == "목숨"
        self.boxes = self.locations()

    # --- 자리 ---

    def locations(self):
        d, out = self.d, {}

        def box(name, x, y, hx, hy=None):
            hy = hx if hy is None else hy
            out[name] = (max(0, round((x - hx) * 32)), max(0, round((y - hy) * 32)), min(d.wide * 32, round((x + hx) * 32)), min(d.high * 32, round((y + hy) * 32)))
        for p, seat in enumerate(d.seats, 1):
            box(f"seat {p}", *seat["at"], 3)
            box(f"site {p}", *seat["at"], .5)
        for n, (x, y) in enumerate(d.stack["spots"] if d.stack else [], 1):
            box(f"pile {n}", x, y, .5)
        for i, lane in enumerate(d.lanes, 1):
            for k, (x, y) in enumerate(lane["path"]):
                box(f"way {i}-{k}", x, y, 1.5)
        for i, k, (a, b), _to in self.sweeps():
            l, r, t, u = *sorted((a[0], b[0])), *sorted((a[1], b[1]))
            box(f"leg {i}-{k}", (l + r) / 2, (t + u) / 2, (r - l) / 2 + 1.5, (u - t) / 2 + 1.5)
        for i, lane in enumerate(d.lanes, 1):
            if "seat" in lane:
                box_ = lane.get("zone") or self.around(lane)
                out[f"zone {i}"] = tuple(round(max(0, v) * 32) for v in (box_[0], box_[1], min(d.wide, box_[2]), min(d.high, box_[3])))
        for i, room in enumerate(d.rooms, 1):
            box(f"wait {i}", *room["wait"], 2.5)
            for j, p in enumerate(room["pads"], 1):
                box(f"pad {i}-{j}", *p, 1.5, 1)
        for name, v in (d.d.get("extra") or {}).get("locations", {}).items():
            out[name] = tuple(round(x * 32) for x in v)
        if len(out) > 250:
            raise RecipeError(f"로케이션이 {len(out)}개입니다. 250개까지입니다. 길의 꺾이는 곳이나 비콘을 줄이세요")
        return out

    def around(self, lane):
        xs, ys = [p[0] for p in lane["path"]], [p[1] for p in lane["path"]]
        return [min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3]

    def legs(self):
        """모든 길의 토막: (길, 번째, 앞, 뒤)."""
        for i, lane in enumerate(self.d.lanes, 1):
            stops = lane["path"] + ([lane["path"][0]] if lane["loop"] else [])
            for k, pair in enumerate(zip(stops, stops[1:])):
                yield i, k, pair

    def sweeps(self):
        """멈춘 적을 다시 보낼 때 쓰는 토막. 다른 데로 가는 길과 겹치는 토막은 엉뚱한 곳으로 보내므로 뺀다."""
        all_legs, out = list(self.legs()), []
        fat = lambda a, b, by: (min(a[0], b[0]) - by, min(a[1], b[1]) - by, max(a[0], b[0]) + by, max(a[1], b[1]) + by)
        hit = lambda p, q: p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]
        for i, k, (a, b) in all_legs:
            mine = fat(a, b, 1.5)
            near = {(j, m) for j, m, (u, v) in all_legs if (j, m) != (i, k) and hit(mine, fat(u, v, .5)) and v != b}
            loop, n = self.d.lanes[i - 1]["loop"], sum(1 for x in all_legs if x[0] == i)
            beside = {(i, k + 1), (i, k - 1)} | ({(i, (k + 1) % n), (i, (k - 1) % n)} if loop else set())
            if not near - beside and (a[0] == b[0] or a[1] == b[1]):
                out.append((i, k, (a, b), b))
        return out

    def clashes(self):
        """꺾이는 곳의 로케이션을 다른 길이 지나가면, 그 길의 적이 엉뚱한 데로 간다."""
        bad, all_legs = [], list(self.legs())
        for i, k, (a, b) in all_legs:
            for j, m, (u, v) in all_legs:
                if (i, k) == (j, m) or v == a or u == a and v == b or v == b and land.away(*a, [u, v]) < .1:
                    continue
                if u == a and (i, k) != (j, m):
                    bad.append(f"lanes[{i}].path {a}: 여기서 길이 둘로 갈립니다. 적은 한쪽으로만 갑니다. 나오는 곳을 따로 두세요")
                elif land.away(*a, [u, v]) < 2.5:
                    bad.append(f"lanes[{i}].path {a}: {j}번 길의 {u} → {v} 토막이 이 꺾이는 곳을 지나갑니다. 꺾이는 곳을 3타일 넘게 떼세요")
        if self.d.rules["lose"]["who"] == "저마다" or self.d.rules["open"] == "자기 길" and any(l["loop"] for l in self.d.lanes):
            zones = [(i, self.boxes[f"zone {i}"]) for i, l in enumerate(self.d.lanes, 1) if "seat" in l]
            bad += [f"lanes[{i}].zone 과 lanes[{j}].zone 이 겹칩니다. 남의 적까지 세게 되니 zone 을 따로 적거나 길을 떼세요" for n, (i, p) in enumerate(zones) for j, q in zones[n + 1:]
                    if p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]]
        return list(dict.fromkeys(bad))

    # --- 처음 배치 ---

    def units(self):
        """(번호, 가운데 픽셀 x, y, 주인, 무적)."""
        d, out = self.d, []

        def put(number, x, y, owner, still=True):
            out.append((number, round(x * 32), round(y * 32), owner, still))
        for p, seat in enumerate(d.seats, 1):
            put(214, *seat["at"], p, False)
        put(214, *d.lanes[0]["path"][0], 8, False)
        for number, x, y, owner in land.fixtures(d):
            put(number, x, y, owner)
        for x, y in d.stack["spots"] if d.stack else []:
            for _ in range(d.stack["layers"] - 1):
                put(d.dummy()[0], x, y, d.dummy()[1])
        for p in self.seats:
            for x, y in self.lit(p):
                put(101, x, y, p, False)
        beacon = {"저그": 194, "테란": 195, "프로토스": 196}[d.race]
        for room in d.rooms:
            for g, (x, y) in zip(d.goods, room["pads"]):
                put(beacon, x, y, 12)
                put(g["show"], x + room["sign"][0], y + room["sign"][1], 12)
                if g["cost"]:                      # 값은 비콘 옆 미네랄의 남은 양으로 보인다. 설계의 값에서 그대로 가져온다
                    put(kit.TAG, *kit.tag_spot(room, (x, y)), 12)
                    out[-1] += (g["cost"],)
        for unit, x, y in d.d["land"].get("decor", []):
            put(kit.find(unit, {**kit.ARMS, **kit.SIGNS, **kit.FOES}, "장식"), x, y, 12)
        for unit, x, y, owner in (d.d.get("extra") or {}).get("units", []):
            put(kit.find(unit, {**kit.ARMS, **kit.SIGNS, **kit.FOES}, "더할 유닛"), x, y, owner, owner == 12)
        return out

    def lit(self, p):
        """이 자리의 사람이 처음부터 보는 곳. 맵 전체는 밝히지 않는다."""
        d = self.d
        if d.d["land"].get("see"):
            spots = [tuple(s) for s in d.d["land"]["see"]]
        else:
            spots = []
            mine = d.rules["open"] == "자기 길"
            for lane in d.lanes:
                if mine and lane.get("seat") != p:
                    continue
                stops = lane["path"] + ([lane["path"][0]] if lane["loop"] else [])
                for a, b in zip(stops, stops[1:]):
                    n = max(1, round(math.dist(a, b) / 9))
                    spots += [(round(a[0] + (b[0] - a[0]) * k / n), round(a[1] + (b[1] - a[1]) * k / n)) for k in range(n + 1)]
        for room in d.rooms:
            if p in room["seats"]:
                spots += [tuple(room["wait"]), *(tuple(x) for x in room["pads"][::2])]
        keep = []
        for s in spots:
            if all(math.dist(s, k) >= 5 for k in keep):
                keep.append(s)
        return keep

    # --- 트리거 짜는 말 ---

    def cell(self, var):
        if var not in self.vars:
            if len(self.vars) >= len(self.cells):
                raise RecipeError("변수로 쓸 칸이 모자랍니다. 사람 수나 웨이브 안의 무리 수를 줄이세요")
            self.vars[var] = kit.name(self.cells[len(self.vars)])
        return self.vars[var]

    def has(self, var, how, n, who=HOST):
        return f'Deaths("{who}", "{self.cell(var)}", {how}, {n})'

    def put(self, var, how, n, who=HOST):
        return f'Set Deaths("{who}", "{self.cell(var)}", {how}, {n})'

    def add(self, owners, conds, acts, keep=False):
        owners = [f"Player {p}" for p in owners] if not isinstance(owners, str) else [owners]
        rows = list(acts) + (["Preserve Trigger()"] if keep else [])
        if len(conds) > 16 or len(rows) > 64:
            raise RecipeError(f"트리거 하나에 들어갈 줄을 넘었습니다(조건 {len(conds)}, 동작 {len(rows)}). 한꺼번에 주는 것의 가짓수를 줄이세요")
        self.out.append(f"Trigger({', '.join(chr(34) + o + chr(34) for o in owners)}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds or ["Always()"]) + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def show(self, key, **more):
        text = self.d.text.get(key)
        return [f'Display Text Message(Always Display, "{self.d.line(text, **more)}")'] if text else []

    def play(self, key):
        path = (self.d.d.get("sounds") or {}).get(key)
        return [f'Play WAV("{scmap.wav_trigger_literal(path)}", 0)'] if path else []

    def bring(self, who, unit, where, how, n):
        return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'

    def quiet(self, key):
        """알림을 너무 자주 띄우지 않는다: (조건, 동작)."""
        return self.has("quiet " + key, "Exactly", 0, ME), self.put("quiet " + key, "Set To", turns(6), ME)

    def room(self, p):
        return next((i for i, r in enumerate(self.d.rooms, 1) if p in r["seats"]), None)

    def life(self, p):
        return f"life {p}" if self.own else "life"

    def lives_act(self, p, how, n):
        who = [p] if self.own else self.seats
        return [self.put(self.life(p), how, n)] + ([f'Set Score("Player {q}", {how}, {n}, Custom)' for q in who] if self.shown else [])

    def grant(self, bag, p, where=None):
        """p 번 자리에 주는 동작. where 를 주면 유닛이 그 로케이션에 나온다."""
        d, out = self.d, []
        for k, n in bag.items():
            if k in ("ore", "gas"):
                out.append(f'Set Resources("{ME}", Add, {n}, {k})')
            elif k == "lives":
                out += self.lives_act(p, "Add", n)
            elif k == "token":
                out.append(f'Create Unit("{ME}", "{kit.name(d.clerk)}", {n}, "wait {self.room(p)}")')
            else:
                out.append(f'Create Unit("{ME}", "{kit.name(d.worker if k == "worker" else d.arms[k]["id"])}", {n}, "{where or f"seat {p}"}")')
        return out

    # --- 규칙 ---

    def text(self):
        d = self.d
        self.starts()
        self.building()
        self.paying()
        self.selling()
        self.telling()
        self.ending()
        self.clockwork()
        self.piling()
        self.spawning()
        self.walking()
        self.judging()
        more = (d.d.get("extra") or {}).get("triggers")
        if more:
            with open(os.path.join(d.home, more), encoding="utf-8") as f:
                self.out.append(f.read().strip())
        self.out += scmap.hyper_triggers(HOST)
        return scmap.TRIGGER_SEP.join(self.out)

    def starts(self):
        d, r = self.d, self.d.rules
        for p in self.seats:
            self.add([p], [], [self.put(f"here {p}", "Set To", GRACE)], keep=True)
        for p in self.seats:
            others = [q for q in self.seats if q != p]
            acts = [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others] + [f'Set Alliance Status("{HOST}", Enemy)']
            if d.share:
                acts += [f'Run AI Script("+Vi{q - 1}")' for q in others]
            acts.append(f'Center View("seat {p}")')
            start = dict(d.d["pay"]["start"])
            start["worker"] = start.get("worker", 0) + d.d["builder"]["start"]
            if d.shop and d.shop["money"] != "token":
                start["token"] = 1                    # 비콘에 올릴 유닛 하나. 사도 안 없어진다
            acts += self.grant({k: n for k, n in start.items() if k != "lives"}, p)
            acts += [f'Set Mission Objectives("{d.line(d.text["objectives"])}")', "Leaderboard Computer Players(disabled)"]
            if r["board"] != "없음":
                acts.append(f'Leader Board Points("{d.line(d.text["board"])}", Custom)' if r["board"] == "목숨" else f'Leader Board Kills("{d.line(d.text["board"])}", "Men")')
            self.add([p], [], acts + self.show("start"))
        self.add(self.seats, [f"Elapsed Time(At least, {max(6, ticks(r['ready'] / 2))})", self.has("step", "Exactly", 0)], self.show("tip"))
        # 지은 것도 산 것도 무적이다. 적이 때리는 놀이가 아니다
        self.add(self.seats, [self.has("sweep", "Exactly", 0)], [f'Set Invincibility("{ME}", "Any unit", "Anywhere", enabled)'], keep=True)

    def building(self):
        """다 지은 건물을 포탑으로 바꾼다. 로케이션을 건물에 옮기고, 건물을 없애고, 그 자리에 포탑을 세운다."""
        d = self.d
        for n, t in enumerate(d.towers, 1):
            house = kit.name(t["id"])
            for p in self.seats:
                site, built = f"site {p}", f'Command("{ME}", "{house}", At least, 1)'
                lift = [f'Move Location("{ME}", "{house}", "Anywhere", "{site}")', f'Remove Unit At Location("{ME}", "{house}", 1, "{site}")']
                if t["way"] == "becomes" and d.arms[t["becomes"]]["id"] != t["id"]:
                    self.add([p], [built], lift + [f'Create Unit("{ME}", "{kit.name(d.arms[t["becomes"]]["id"])}", 1, "{site}")'], keep=True)
                elif t["way"] == "roll":
                    self.roll([p], [built], lift, t["roll"], n, p, site)
                elif t["way"] == "crew":
                    for k in range(1, 41):         # 벙커가 하나 늘 때마다 한 번. 무적이라 줄지 않는다
                        self.add([p], [f'Command("{ME}", "{house}", At least, {k})'], [f'Create Unit("{ME}", "{kit.name(d.arms[t["crew"]["arm"]]["id"])}", {t["crew"]["n"]}, "seat {p}")'])

    def roll(self, owners, conds, acts, rows, code, p, where=None):
        """랜덤. 스위치를 흩고 바로 뒤 트리거들이 결과를 준다. 한 사람의 트리거가 다 돌고 다음 사람이 돌므로 섞이지 않는다."""
        d, total = self.d, sum(r["weight"] for r in rows)
        bits = total.bit_length() - 1
        self.add(owners, conds + [self.has("roll", "Exactly", 0, ME)], acts + [self.put("roll", "Set To", code, ME)] + [f'Set Switch("Switch {i}", randomize)' for i in range(1, bits + 1)], keep=True)
        low = 0
        for r in rows:
            bag = {} if r.get("nothing") else {r["arm"]: r.get("n", 1)} if "arm" in r else r["bag"]
            label = r.get("name") or ", ".join(self.called(k, n) for k, n in bag.items())
            for first, skip in blocks(low, r["weight"]):
                mine = [self.has("roll", "Exactly", code, ME)] + [f'Switch("Switch {i + 1}", {"set" if first >> i & 1 else "not set"})' for i in range(skip, bits)]
                self.add(owners, mine, self.grant(bag, p, where) + (self.show("nothing") if r.get("nothing") else self.show("got", name=label)) + [self.put("roll", "Set To", 0, ME)], keep=True)
            low += r["weight"]

    def called(self, k, n):
        d = self.d
        if k in d.arms:
            return d.arms[k]["name"] + (f" {n}기" if n > 1 else "")
        return {"ore": "미네랄", "gas": "가스", "token": d.text.get("token", ""), "worker": d.d["builder"]["name"], "lives": "목숨"}[k] + f" {n}"

    def paying(self):
        d, pay = self.d, self.d.d["pay"]
        kills = pay.get("kills")
        if kills:
            if kills["who"] == "잡은 사람":
                most = self.most_kills()
                for k in range(1, min(400, most // kills["every"]) + 1):
                    self.add(self.seats, [f'Kill("{ME}", "Men", At least, {k * kills["every"]})'], [self.put("owed", "Add", 1, ME)])
            for p in self.seats:
                self.add([p], [self.has("owed", "At least", 1, ME)], [self.put("owed", "Subtract", 1, ME)] + self.grant(kills["gives"], p) + self.show("paid") + self.play("paid"), keep=True)
        for var, bag in (("gift", pay.get("wave")), ("hourly", (pay.get("time") or {}).get("gives"))):
            if bag:
                for p in self.seats:
                    self.add([p], [self.has(var, "At least", 1, ME)], [self.put(var, "Subtract", 1, ME)] + self.grant(bag, p), keep=True)
        for key, f in d.foes.items():
            if f["boss"]:
                for p in self.seats:
                    self.add([p], [self.has("boss " + key, "At least", 1, ME)], [self.put("boss " + key, "Subtract", 1, ME)] + self.grant({k: n for k, n in (f.get("gives") or {}).items() if k != "lives" or self.own}, p)
                             + self.show("boss_dead", foe=f["name"]), keep=True)

    def most_kills(self):
        """한 사람이 가장 많이 잡을 수 있는 수. 웨이브가 되풀이되면 넉넉히 잡는다."""
        d, best = self.d, 0
        for h in range(1, d.people + 1):
            open_ = h if d.rules["open"] == "자기 길" else d.opens[h - 1]
            best = max(best, sum(math.ceil(g["count"] / g["batch"]) * self.batch(g, h) * sum(n <= open_ for n in g.get("lanes", range(1, len(d.lanes) + 1))) for w in d.waves for g in w["foes"]))
        return best * (3 if d.repeats() else 1)

    def batch(self, g, heads):
        return g["batch"] if g.get("same") else max(1, min(16, round(g["batch"] * self.d.crowd[heads - 1])))

    def selling(self):
        d = self.d
        if not d.shop:
            return
        money, clerk = d.shop["money"], kit.name(d.clerk)
        hush, hold = self.quiet("shop")
        self.add(self.seats, [self.has("quiet shop", "At least", 1, ME)], [self.put("quiet shop", "Subtract", 1, ME)], keep=True)
        for j, g in enumerate(d.goods, 1):
            for p in self.seats:
                r, seat = self.room(p), f"seat {p}"
                pad, cost, back = f"pad {r}-{j}", g["cost"], f'Move Unit("{ME}", "{clerk}", All, "pad {r}-{j}", "wait {r}")'
                on = self.bring(ME, clerk, pad, "At least", max(1, cost if money == "token" else 1))
                pay = [f'Remove Unit At Location("{ME}", "{clerk}", {cost}, "{pad}")'] if money == "token" and cost else [back]
                more = [] if money == "token" else [f'Accumulate("{ME}", At least, {cost}, {money})']
                if money != "token" and cost:
                    pay.append(f'Set Resources("{ME}", Subtract, {cost}, {money})')
                units = g["way"] == "draw" or any(k == "worker" or k in d.arms for k in g.get("gives", {}))
                stock = [self.has(f"stock {j}", "At least", 1)] if g.get("stock") else []
                sold = [self.put(f"stock {j}", "Subtract", 1)] if g.get("stock") else []
                # 못 사는 까닭을 먼저 알린다. 사고 나서 남은 것을 보고 모자란다고 하지 않게 사는 트리거보다 앞에 둔다
                if money == "token" and cost > 1:
                    self.add([p], [self.bring(ME, clerk, pad, "At least", 1), self.bring(ME, clerk, pad, "At most", cost - 1), hush], self.show("poor", name=g["name"], price=d.price(cost)) + [hold], keep=True)
                if money != "token" and cost:
                    self.add([p], [on, f'Accumulate("{ME}", At most, {cost - 1}, {money})'], self.show("poor", name=g["name"], price=d.price(cost)) + [back], keep=True)
                if g.get("stock"):
                    self.add([p], [on, *more, self.has(f"stock {j}", "Exactly", 0), hush], self.show("sold_out") + [hold] + ([] if money == "token" else [back]), keep=True)
                if units:
                    self.add([p], [on, *more, self.bring(ME, "Men", seat, "At least", CROWD), hush], self.show("crowded") + [hold], keep=True)
                    more = more + [self.bring(ME, "Men", seat, "At most", CROWD - 1)]
                if g["way"] == "gives":
                    self.add([p], [on, *more, *stock], pay + sold + self.grant(g["gives"], p) + self.show("bought", name=g["name"]) + self.play("bought"), keep=True)
                elif g["way"] == "call":
                    self.add([p], [on, *more, *stock], pay + sold + [self.put("call", "Set To", 1)] + self.show("bought", name=g["name"]), keep=True)
                elif g["way"] == "draw":
                    self.roll([p], [on, *more, *stock], pay + sold, g["draw"], 20 + j, p)
                else:
                    was, now = (kit.name(d.arms[k]["id"]) for k in g["promote"])
                    self.add([p], [on, *more, *stock, f'Command("{ME}", "{was}", At least, 1)'], pay + sold + [f'Move Location("{ME}", "{was}", "Anywhere", "site {p}")',
                             f'Remove Unit At Location("{ME}", "{was}", 1, "site {p}")', f'Create Unit("{ME}", "{now}", 1, "site {p}")'] + self.show("bought", name=g["name"]) + self.play("bought"), keep=True)

    def telling(self):
        d = self.d
        gift = [self.put("gift", "Add", 1, ME)] if d.d["pay"].get("wave") else []
        for w, wave in enumerate(d.waves, 1):
            names = ", ".join(dict.fromkeys(d.foes[g["foe"]]["name"] for g in wave["foes"]))
            say = [f'Display Text Message(Always Display, "{d.line(wave["say"])}")'] if wave.get("say") else []
            last = self.show("last") if w == self.last and w > 1 and not d.repeats() else []
            self.add(self.seats, [self.has("step", "Exactly", w)], self.show("wave", wave=w, foes=names) + say + last + gift + self.play("wave"))
        if self.lives and d.rules["lose"]["by"] != "닿으면":
            hush, hold = self.quiet("leak")
            self.add(self.seats, [self.has("quiet leak", "At least", 1, ME)], [self.put("quiet leak", "Subtract", 1, ME)], keep=True)
            for p in self.seats:
                self.add([p], [self.has(f"slip {p}" if self.own else "slip", "At least", 1), hush], self.show("leak") + [hold] + self.play("leak"), keep=True)
                for left in [n for n in (10, 5, 3) if n < min(d.limit)]:
                    self.add([p], [self.has("on", "At least", 1), self.has(self.life(p), "At most", left), self.has(self.life(p), "At least", 1)], self.show("low", left=left))
        if d.rules["lose"]["by"] == "쌓이면":
            hush, hold = self.quiet("pile")
            self.add(self.seats, [self.has("quiet pile", "At least", 1, ME)], [self.put("quiet pile", "Subtract", 1, ME)], keep=True)
            for p in self.seats:
                self.add([p], [self.has(f"pile {p}" if self.own else "pile", "At least", 1), hush], self.show("piling", left=d.limit[0]) + [hold] + self.play("leak"), keep=True)

    def ending(self):
        """이긴 사람은 한 바퀴에 모두 Victory 를 받는다. 한 사람이라도 먼저 이기면 나머지가 지기 때문이다."""
        d = self.d
        for p in self.seats:
            if self.own:
                self.add([p], [self.has("on", "At least", 1), self.has("won", "Exactly", 0), self.has(self.life(p), "Exactly", 0)], self.show("out") + self.play("lose") + ["Defeat()"])
        if not self.own:
            for w in range(0, self.last + 1):
                self.add(self.seats, [self.has("lost", "At least", 1), self.has("step", "Exactly", w)], self.show("defeat", wave=max(1, w)) + self.play("lose") + ["Defeat()"])
        self.add(self.seats, [self.has("won", "At least", 1), self.has("lost", "Exactly", 0)], self.show("victory") + self.play("win") + ["Victory()"])

    # --- 컴퓨터가 도는 것 ---

    def host(self, conds, acts, keep=True):
        self.add(HOST, conds, acts, keep)

    def clockwork(self):
        d, r = self.d, self.d.rules
        by, again = r["next"]["by"], d.repeats()
        spawned = [self.has(f"left {k}", "Exactly", 0) for k in range(self.slots)]
        clear = f'Command("{HOST}", "Men", At most, 0)'
        self.host([], [f'Set Alliance Status("Player {p}", Enemy)' for p in self.seats] + [f"Set Countdown Timer(Set To, {ticks(r['ready'])})"]
                  + [self.put(f"stock {j}", "Set To", g["stock"]) for j, g in enumerate(d.goods, 1) if g.get("stock")], keep=False)
        # 누가 앉아 있나. 사람은 바퀴마다 자기 표시를 채우고 여기서 깎는다. 나가면 곧 0 이 된다
        self.host([], [self.put("heads", "Set To", 0)])
        for p in self.seats:
            self.host([self.has(f"here {p}", "At least", 1)], [self.put(f"here {p}", "Subtract", 1), self.put("heads", "Add", 1)])
        for h in range(1, d.people + 1):
            acts = [self.put("on", "Set To", 1), self.put("crew", "Set To", h)]
            if self.lives:
                extra = d.d["pay"]["start"].get("lives", 0)
                for p in (self.seats if self.own else [1]):
                    acts += self.lives_act(p, "Set To", d.limit[h - 1] + extra)
            elif self.own:
                acts += [self.put(self.life(p), "Set To", 1) for p in self.seats]
            self.host([self.has("on", "Exactly", 0), "Elapsed Time(At least, 2)", self.has("heads", "Exactly", h)], acts, keep=False)
        for var, n in (("turn", TURN), ("sweep", SWEEP)):
            self.host([self.has(var, "Exactly", 0)], [self.put(var, "Set To", n)])
            self.host([self.has(var, "At least", 1)], [self.put(var, "Subtract", 1)])
        time = d.d["pay"].get("time")
        if time:
            self.host([self.has("step", "At least", 1), self.has("tick", "Exactly", 0)], [self.put("tick", "Set To", turns(time["every"]))] + [self.put("hourly", "Add", 1, f"Player {p}") for p in self.seats])
            self.host([self.has("tick", "At least", 1)], [self.put("tick", "Subtract", 1)])
        # 다음 웨이브
        if any(g["way"] == "call" for g in d.goods):
            soon = [] if again else [self.has("step", "At most", self.last - 1)]
            self.host([self.has("call", "At least", 1), *spawned, *soon], ["Set Countdown Timer(Set To, 0)", self.put("rest", "Set To", 1)])
            self.host([self.has("call", "At least", 1)], [self.put("call", "Set To", 0)])
        more = [] if again else [self.has("step", "At most", self.last - 1)]
        if by == "다 잡으면":
            self.host([self.has("step", "At least", 1), *more, self.has("rest", "Exactly", 0), *spawned, clear], [self.put("rest", "Set To", 1), f"Set Countdown Timer(Set To, {ticks(r['next']['rest'])})"])
        elif by == "먼저 되는 것":
            rest = ticks(r["next"]["rest"])
            self.host([self.has("step", "At least", 1), *more, *spawned, clear, f"Countdown Timer(At least, {rest + 1})"], [f"Set Countdown Timer(Set To, {rest})"])
        late = r["lose"]["by"] == "시간 안에"
        for w, wave in enumerate(d.waves, 1):
            clock = 0 if by == "다 잡으면" or w == self.last and not again and not late else ticks(d.gap(w))
            if d.late and w == self.last:
                clock = ticks(d.late)
            acts = [self.put("step", "Set To", w), self.put("rest", "Set To", 0), f"Set Countdown Timer(Set To, {clock})"]
            for k, g in enumerate(wave["foes"]):
                acts += [self.put(f"left {k}", "Set To", math.ceil(g["count"] / g["batch"])), self.put(f"wait {k}", "Set To", max(1, round(g["after"] / kit.CYCLE)))]
            # 바로 앞 웨이브를 연 바퀴에 또 열리지 않게, 뒤 웨이브부터 적는다
            conds = ["Elapsed Time(At least, 4)", self.has("on", "At least", 1), "Countdown Timer(At most, 0)", *spawned, *([clear] if late else [])]
            self.waves_out = getattr(self, "waves_out", [])
            self.waves_out.append(([self.has("step", "Exactly", w - 1), *conds, *([self.has("rest", "At least", 1)] if by == "다 잡으면" and w > 1 else [])], acts, False))
            if again and w == self.last:
                self.waves_out.append(([self.has("step", "Exactly", w), *conds, *([self.has("rest", "At least", 1)] if by == "다 잡으면" else [])],
                                       acts + ([self.put("gift", "Add", 1, f"Player {p}") for p in self.seats] if d.d["pay"].get("wave") else []), True))
        for conds, acts, keep in reversed(self.waves_out):
            self.host(conds, acts, keep)

    def piling(self):
        """겹쳐 짓기. 겹쳐 둔 건물 하나를 없애면 남은 건물은 그대로인데 게임은 그 칸을 빈 땅으로 본다. 포탑이 하나 설 때마다 하나씩 없애 다시 짓게 한다."""
        d = self.d
        if d.stack:
            dummy, owner = kit.name(d.dummy()[0]), d.dummy()[1]
            made = sorted({kit.name(d.arms[t["becomes"]]["id"]) for t in d.towers if t["way"] == "becomes" and d.arms[t["becomes"]]["id"] in kit.FIXED})
            for n in range(1, len(d.stack["spots"]) + 1):
                off = f'Remove Unit At Location("Player {owner}", "{dummy}", 1, "pile {n}")'
                self.host(["Elapsed Time(At least, 1)"], [off], keep=False)
                for unit in made:
                    for k in range(1, d.stack["layers"]):
                        self.host([self.bring("All players", unit, f"pile {n}", "At least", k)], [off], keep=False)
        if d.eud:                  # units.dat 의 건물 자리 크기(가로, 세로 2바이트씩)를 32x32 로
            self.host([], [f"Set Memory({at}, Set To, {value})" for at, value in self.memory()], keep=False)

    def memory(self):
        return [((0x662860 - 0x58A364) // 4 + n, 32 | 32 << 16) for n in self.d.shrunk] if self.d.eud else []

    def opened(self, lane):
        """이 길에서 적이 나오는 조건."""
        d = self.d
        if d.rules["open"] == "자기 길":
            p = d.lanes[lane - 1]["seat"]
            return [self.has(f"here {p}", "At least", 1)] + ([self.has(self.life(p), "At least", 1)] if self.own else [])
        first = next((h for h, n in enumerate(d.opens, 1) if n >= lane), None)
        return None if first is None else [self.has("heads", "At least", first)]

    def spawning(self):
        d = self.d
        for w, wave in enumerate(d.waves, 1):
            for k, g in enumerate(wave["foes"]):
                now = [self.has("step", "Exactly", w), self.has(f"wait {k}", "Exactly", 0), self.has(f"left {k}", "At least", 1)]
                for i in g.get("lanes") or range(1, len(d.lanes) + 1):
                    door = self.opened(i)
                    if door is None:
                        continue
                    runs = []                       # 사람 수마다 마릿수와 체력이 같으면 한 트리거로 묶는다
                    for h in range(1, d.people + 1):
                        n = self.batch(g, h), d.rate(g, h)
                        if runs and runs[-1][2] == n:
                            runs[-1][1] = h
                        else:
                            runs.append([h, h, n])
                    for low, high, (n, hp) in runs:
                        size = ([self.has("heads", "At least", low)] if low > 1 else []) + ([self.has("heads", "At most", high)] if high < d.people else [])
                        self.host(now + door + size, [f'Create Unit with Properties("{HOST}", "{kit.name(d.foes[g["foe"]]["id"])}", {n}, "way {i}-0", {d.slots[hp]})'])
                self.host(now, [self.put(f"left {k}", "Subtract", 1), self.put(f"wait {k}", "Set To", max(1, round(g["gap"] / kit.CYCLE)))])
        for k in range(self.slots):
            self.host([self.has(f"wait {k}", "At least", 1)], [self.put(f"wait {k}", "Subtract", 1)])

    def walking(self):
        order = lambda a, b: f'Order("{HOST}", "Men", "{a}", "{b}", move)'
        name = lambda i, k: f"way {i}-{k % len(self.d.lanes[i - 1]['path'])}"
        rows = [order(f"leg {i}-{k}", name(i, k + 1)) for i, k, _pair, _to in self.sweeps()]
        for at in range(0, len(rows), 60):
            self.host([self.has("sweep", "Exactly", 0)], rows[at:at + 60])
        rows = [order(name(i, k), name(i, k + 1)) for i, k, _pair in self.legs()]
        for at in range(0, len(rows), 60):
            self.host([self.has("turn", "Exactly", 0)], rows[at:at + 60])

    def judging(self):
        d, r = self.d, self.d.rules
        by, win = r["lose"]["by"], r["win"]
        spawned = [self.has(f"left {k}", "Exactly", 0) for k in range(self.slots)]
        clear = f'Command("{HOST}", "Men", At most, 0)'
        count = win["by"] == "수"
        team = (d.d["pay"].get("kills") or {}).get("who") == "다 함께"
        # 죽은 적을 센다. 끝에 닿아 사라진 적은 Remove 라 여기에 안 들어온다
        for key, f in d.foes.items():
            dead = kit.name(f["id"])
            if f["boss"]:
                acts = [self.put("boss " + key, "Add", 1, f"Player {p}") for p in self.seats] + ([self.put("won", "Set To", 1)] if win["by"] == "보스" and win["foe"] == key else [])
                if not self.own and (f.get("gives") or {}).get("lives"):
                    acts += self.lives_act(1, "Add", f["gives"]["lives"])
                self.host([f'Deaths("{HOST}", "{dead}", At least, 1)'], [f'Set Deaths("{HOST}", "{dead}", Subtract, 1)', *([self.put("killed", "Add", 1)] if count else []), *([self.put("pool", "Add", 1)] if team else []), *acts])
            elif count or team:
                for n in (8, 1):
                    self.host([f'Deaths("{HOST}", "{dead}", At least, {n})'], [f'Set Deaths("{HOST}", "{dead}", Subtract, {n})', *([self.put("killed", "Add", n)] if count else []), *([self.put("pool", "Add", n)] if team else [])])
        if team:
            every = d.d["pay"]["kills"]["every"]
            self.host([self.has("pool", "At least", every)], [self.put("pool", "Subtract", every)] + [self.put("owed", "Add", 1, f"Player {p}") for p in self.seats])
        # 놓친 적
        slip = lambda p: [self.put(f"slip {p}" if self.own else "slip", "Set To", 12)]
        for p in (self.seats if self.own else [None]):
            var = f"slip {p}" if self.own else "slip"
            if self.lives:
                self.host([self.has(var, "At least", 1)], [self.put(var, "Subtract", 1)])
        for i, lane in enumerate(d.lanes, 1):
            p = lane.get("seat", 1)
            if by in ("닿으면", "목숨"):
                goal = f"way {i}-{len(lane['path']) - 1}"
                for unit, cost in [(kit.name(f["id"]), f["costs"]) for f in d.foes.values() if f["costs"] > 1] + [("Men", 1)] * 2:
                    gone = f'Move Unit("{HOST}", "{unit}", 1, "{goal}", "way {i}-0")' if r["lose"].get("back") else f'Remove Unit At Location("{HOST}", "{unit}", 1, "{goal}")'
                    self.host([self.bring(HOST, unit, goal, "At least", 1)], [gone, *self.lives_act(p, "Subtract", cost), *slip(p)])
            if by == "시간 안에" and self.own:
                self.host([self.has("step", "At least", 1), "Countdown Timer(At most, 0)", *spawned, self.bring(HOST, "Men", f"zone {i}", "At least", 1)],
                          [f'Remove Unit At Location("{HOST}", "Men", 1, "zone {i}")', *self.lives_act(p, "Subtract", 1), *slip(p)])
            if by == "쌓이면" and self.own:
                for h in range(1, d.people + 1):
                    full = [self.has("crew", "Exactly", h)] if len(set(d.limit)) > 1 else []
                    if h == 1 or full:
                        self.host([self.has("on", "At least", 1), *full, self.bring(HOST, "Men", f"zone {i}", "At least", d.limit[h - 1])], [self.put(self.life(p), "Set To", 0)])
                        self.host([*full, self.bring(HOST, "Men", f"zone {i}", "At least", max(1, d.limit[h - 1] * 3 // 4))], [self.put(f"pile {p}", "Set To", 12)])
                self.host([self.has(f"pile {p}", "At least", 1)], [self.put(f"pile {p}", "Subtract", 1)])
            if d.rules["open"] == "자기 길" and (lane["loop"] or self.own):
                # 사람이 나가거나 진 길은 비운다. 안 비우면 계속 돌아서 다음 웨이브가 막힌다. 끝이 있는 길은 걸어서 빠지므로 두고 본다.
                # 끝이 모이는 구도에서 비우면 남의 적까지 지운다
                self.host([self.has("on", "At least", 1), self.has(f"here {p}", "Exactly", 0)], [f'Remove Unit At Location("{HOST}", "Men", All, "zone {i}")'])
                if self.own:
                    self.host([self.has("on", "At least", 1), self.has(self.life(p), "Exactly", 0)], [f'Remove Unit At Location("{HOST}", "Men", All, "zone {i}")'])
        if by == "시간 안에" and not self.own:
            self.host([self.has("step", "At least", 1), "Countdown Timer(At most, 0)", *spawned, f'Command("{HOST}", "Men", At least, 1)'],
                      [f'Remove Unit At Location("{HOST}", "Men", 1, "Anywhere")', *self.lives_act(1, "Subtract", 1), *slip(1)])
        if d.late:                 # 마지막 웨이브의 제한 시간. 한 마리만 남아 끝없이 도는 판을 막는다
            over = [self.has("step", "Exactly", self.last), self.has("won", "Exactly", 0), *spawned, "Countdown Timer(At most, 0)"]
            if self.own:
                for i, lane in enumerate(d.lanes, 1):
                    self.host([*over, self.bring(HOST, "Men", f"zone {i}", "At least", 1)], [self.put(self.life(lane["seat"]), "Set To", 0)])
            else:
                self.host([*over, f'Command("{HOST}", "Men", At least, 1)'], [self.put("lost", "Set To", 1)])
        if by == "쌓이면" and not self.own:
            for h in range(1, d.people + 1):
                now = [self.has("crew", "Exactly", h)]
                self.host([*now, f'Command("{HOST}", "Men", At least, {d.limit[h - 1]})'], [self.put("lost", "Set To", 1)])
                self.host([*now, f'Command("{HOST}", "Men", At least, {max(1, d.limit[h - 1] * 3 // 4)})'], [self.put("pile", "Set To", 12)])
            self.host([self.has("pile", "At least", 1)], [self.put("pile", "Subtract", 1)])
        if self.lives and not self.own:
            self.host([self.has("on", "At least", 1), self.has("won", "Exactly", 0), self.has("life", "Exactly", 0)], [self.put("lost", "Set To", 1)])
        alive = self.has("lost", "Exactly", 0)
        if win["by"] == "웨이브":
            self.host([self.has("step", "Exactly", self.last), *spawned, clear, alive], [self.put("won", "Set To", 1)])
        elif win["by"] == "시간":
            self.host([f"Elapsed Time(At least, {ticks(win['seconds'])})", alive], [self.put("won", "Set To", 1)])
        elif win["by"] == "수":
            for h in range(1, d.people + 1):
                self.host([self.has("crew", "Exactly", h), self.has("killed", "At least", d.goal[h - 1]), alive], [self.put("won", "Set To", 1)])
