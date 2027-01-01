"""조각마다 함수 하나. 설계에 적힌 조각만 트리거가 된다.

차례가 뜻이다. 한 바퀴에 사람이 먼저, 적이 다음, 골격(8번)이 마지막에 돈다. 적과 골격이 8번 한 자리를 함께 써도 적의 트리거를 앞에 모아 차례를 지킨다. 8번이 정한 것은 모두가 다음 바퀴에 함께 본다.
사람 칸의 변수는 그 사람의 트리거만 바꾼다. 빈자리와 나간 사람의 칸에 쓰는 것은 게임이 무시하기 때문이다. 판 전체의 값은 컴퓨터의 칸에만 둔다.
터가 저마다면 그 사람의 트리거가 자기 길에 적을 내보내고, 함께면 적의 자리가 내보낸다. 그래서 빈자리에는 적이 안 나온다.
"""
from common import FOE, ME, NEUTRAL, SYS, RecipeError, cycles, scmap, ticks
from plan import CARRY, CROWD, outcomes

ZERO, HURRY = "Countdown Timer(At most, 0)", 2       # 다 잡으면 시계를 HURRY 로 줄여 다음 라운드를 부른다
CHOOSE, SWEEP = 25, 2.5                              # 난이도를 고르는 초, 멈춘 적에게 다시 길을 일러 주는 간격(초)
NOBODY = f"Player {NEUTRAL}"                          # 견본, 비콘, 아직 안 켠 포탑의 주인
WON, LOST, LATE = 2, 1, 3                            # over 의 값


def trig(owners, conds, acts, once=False):
    acts = [a for a in acts if a]
    out, room = [], 62
    for i in range(0, len(acts), room):
        body = acts[i:i + room] + ([] if once else ["Preserve Trigger()"])
        if len(conds) > 16:
            raise RecipeError("트리거 하나에 조건이 16개를 넘습니다. 재료나 무리의 종류를 줄이세요")
        out.append("Trigger(" + ",".join(f'"{o}"' for o in ([owners] if isinstance(owners, str) else owners)) + "){\nConditions:\n"
                   + "".join(f"\t{c};\n" for c in conds or ["Always()"]) + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")
    return out


def bring(who, unit, where, how, n):
    return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'


def ore(how, n, who=ME):
    return f'Set Resources("{who}", {how}, {n}, ore)'


def order(who, unit, at, to):
    return f'Order("{who}", "{unit}", "{at}", "{to}", move)'


def move(unit, at, to, n="All", who=ME):
    return f'Move Unit("{who}", "{unit}", {n}, "{at}", "{to}")'


def remove(who, unit, n, at):
    return f'Remove Unit At Location("{who}", "{unit}", {n}, "{at}")' if at != "Anywhere" or n != "All" else f'Remove Unit("{who}", "{unit}")'


def blocks(rows):
    """칸 수가 적힌 결과들을 2의 거듭제곱 덩어리로 쪼개 (결과 번호, 볼 스위치들, 그 값) 으로. 칸이 64개여도 트리거는 결과마다 몇 개면 된다."""
    top = sum(n for n, *_ in rows).bit_length() - 1
    parts = sorted(((1 << b, i) for i, (n, *_x) in enumerate(rows) for b in range(top + 1) if n >> b & 1), key=lambda x: (-x[0], x[1]))
    at = 0
    for n, i in parts:
        yield i, range(n.bit_length() - 1, top), at
        at += n


class Triggers:
    def __init__(self, plan):
        self.p, self.d, self.out = plan, plan.d, []
        self.humans = [f"Player {p}" for p in plan.humans]
        self.us = plan.say("forces")[0]
        self.last = len(plan.waves)

    # --- 줄을 짜는 도구 ---

    def add(self, owners, conds, acts, once=False):
        self.out += trig(owners, conds, acts, once)

    def has(self, owner, key, how, n):
        who, unit = self.p.slot(owner, key)
        return f'Deaths("{ME if who == "me" else who}", "{unit}", {how}, {n})'

    def put(self, owner, key, how, n):
        who, unit = self.p.slot(owner, key)
        return f'Set Deaths("{ME if who == "me" else who}", "{unit}", {how}, {n})'

    def wave(self, n, how="Exactly"):
        return self.has(SYS, "wave", how, n)

    def tell(self, key, **more):
        """글 한두 줄과, 설계가 그 글에 붙인 소리."""
        text, sound = self.p.say(key, **more) if key in self.p.text else None, self.p.text.get("sounds", {}).get(key)
        rows = [text] if isinstance(text, str) else text or []
        return [f'Display Text Message(Always Display, "{x}")' for x in rows] + ([f'Play WAV("{scmap.wav_trigger_literal(sound)}", 0)'] if sound else [])

    def actor(self, lane):
        """그 터의 적을 내보내고 세는 쪽: (트리거의 주인, 변수 칸의 주인)."""
        return (f"Player {lane}", "me") if self.p.each else (FOE, SYS)

    def zone(self, lane):
        return f"L{lane} zone" if self.p.each else "Anywhere"

    def foes(self, lane, how, n, unit="Men"):
        return bring(FOE, unit, self.zone(lane), how, n + self.p.riders * (unit == "Men"))

    @property
    def bank(self):
        """라이프가 든 칸의 주인."""
        return SYS if self.d["lose"]["who"] == "all" else "me"

    def life(self, how, n):
        return [self.put(self.bank, "lives", how, n)] + [f'Set Score("{w}", {how}, {n}, Custom)' for w in (self.humans if self.bank == SYS else [ME])]

    def gift(self, p, give):
        """지금 도는 사람 p 에게 주는 동작들."""
        lane, out = self.p.lane(p), []
        small = [f["unit"] for f in self.p.foes.values() if not f["boss"]]
        for k, n in (give or {}).items():
            if k == "ore":
                out.append(ore("Add", n))
            elif k == "gas":
                out.append(f'Set Resources("{ME}", Add, {n}, gas)')
            elif k == "lives":
                out += self.life("Add", n)
            elif k == "bomb":
                out += [remove(FOE, u, "All", self.zone(lane)) for u in small]
            elif k == "weaken":
                out += [f'Modify Unit Hit Points("{FOE}", "{u}", {n}, 0, "{self.zone(lane)}")' for u in small]
            elif k in self.p.tokens:
                out.append(self.put("me", f"owe {k}", "Add", n))
            elif k.startswith("mana "):
                out.append(f'Modify Unit Energy("{ME}", "{self.p.units[k[5:]]["unit"]}", {n}, 0, "Anywhere")')
            elif self.p.units[k]["posts"]:                 # 미리 서 있는 포탑을 하나씩 켠다
                out.append(f'Give Units to Player("{NOBODY}", "{ME}", "{self.p.units[k]["unit"]}", {n}, "{self.zone(lane)}")')
            else:
                out.append(f'Create Unit("{ME}", "{self.p.units[k]["unit"]}", {n}, "P{p} drop")')
        return out

    def follow(self, p, give):
        """얻은 유닛에게 화면을 옮긴다."""
        return [f'Center View("P{p} drop")'] * bool(self.d["options"].get("follow") and any(k in self.p.units and not self.p.units[k]["posts"] for k in give or {}))

    def switches(self, low, bits):
        return [f'Switch("Switch{b + 1}", {"set" if bits >> b & 1 else "not set"})' for b in low]

    def all(self):
        self.opening()
        self.clock()
        for p in self.p.humans:
            self.tokens(p)
            self.shop(p)
            self.income(p)
            self.works(p)
            self.powers(p)
            self.gifts(p)
        for n in self.p.lanes:
            self.lane(n)
        self.march()
        self.mothers()
        self.arena()
        self.tricks()
        self.extras()
        self.ending()
        # 적의 것을 모두 골격의 것보다 앞에 둔다. 한 자리를 함께 써도 "적이 먼저, 골격이 나중" 이 그대로다
        mine = [t for t in self.out if f'Trigger("{FOE}")' in t]
        self.out = mine + [t for t in self.out if f'Trigger("{FOE}")' not in t]
        return [t.replace(FOE, self.p.foe) for t in self.out]

    # --- 시작 ---

    def opening(self):
        d, p = self.d, self.p
        # 시계를 먼저 걸어야 0 으로 읽혀 첫 라운드가 바로 열리지 않는다
        self.add(FOE, [], [f"Set Countdown Timer(Set To, {ticks(CHOOSE if d['modes'] else d['ready'])})"], once=True)
        self.add(SYS, [], [f'Set Alliance Status("{h}", Enemy)' for h in self.humans] + ([self.put(SYS, "lives", "Set To", d["lose"]["lives"])] if d["lose"]["lives"] and self.bank == SYS else []), once=True)
        self.out += scmap.hyper_triggers(SYS)
        self.out += scmap.part_ally_humans(self.humans)
        # 앞 바퀴의 소식은 사람들이 모두 봤다. 새 소식을 적기 전에 지운다
        kinds = [f"prize {k}" for k, f in p.foes.items() if f["prize"] and not p.each] + [f"prize {m['id']}" for m in p.mothers if m["hp"]]
        kinds += [f"prize boss{k}" for k in range(len(p.arena.get("bosses", [])))] + [f"gone boss{k}" for k in range(len(p.arena.get("bosses", [])))] + (["gone"] if not p.each else []) + ["big"]
        self.news = [self.put(SYS, k, "Set To", 0) for k in kinds]
        self.add(FOE, [], self.news)
        for q in p.humans:
            at = f"P{q} desk" if p.halls else f"P{q} drop"
            lives = self.life("Set To", d["lose"]["lives"]) if d["lose"]["lives"] and self.bank == "me" else [f'Set Score("{ME}", Set To, {d["lose"]["lives"] or 0}, Custom)']
            self.add(f"Player {q}", [], [
                *([] if p.heads else [f'Set Mission Objectives("{self.objectives()}")']), *self.board(), *lives, ore("Set To", 0), *self.gift(q, d["income"]["start"]),
                f'Center View("{at}")', *([f'Minimap Ping("P{q} annex")'] if d["annex"] else []), *([self.put(SYS, "crowd", "Add", 1)] if "last" in d["win"]["by"] or p.heads else []), *self.tell("start")], once=True)
        for n in p.humans if p.heads else ():                  # 사람 수를 센 다음 바퀴에 그 수에 맞는 목표를 적는다
            self.add(self.humans, [self.has(SYS, "crowd", "Exactly", n), self.has(SYS, "now", "At least", 1)], [f'Set Mission Objectives("{self.objectives(**p.told(n))}")'], once=True)
            if n < p.people and not p.fixed:
                self.add(self.humans, [self.has(SYS, "now", "Exactly", n), self.has(SYS, "crowd", "At least", n + 1)], self.tell("fewer", **p.told(n)), once=True)
        sizes = [sum(n for n, *_x in outcomes(x)) for x in [*p.pads, *p.patterns, *p.merge.get("rules", [])]] + [len(g["foes"]) for _w, g in p.groups() if p.each]
        bits = max(sizes, default=1).bit_length() - 1
        for n in {x for x in sizes if x & (x - 1)}:
            raise RecipeError(f"랜덤의 칸을 모두 더하면 {n} 입니다. 2, 4, 8, 16, 32, 64 가운데 하나가 되게 하세요")
        self.add(self.humans, [], [f'Set Switch("Switch{i + 1}", randomize)' for i in range(bits)] + [f'Set Invincibility("{ME}", "Any unit", "Anywhere", enabled)', self.put(SYS, "alive", "Add", 1)])
        if p.hidden:                                           # 켜는 쪽이 시야를 받는다. 주인이 보는 것은 숨어 있어도 보고 쏜다
            self.add(self.humans, [], [f'Run AI Script("+Vi{c - 1}")' for c in p.computers], once=True)
        carry = {u for u in [*(v["unit"] for v in p.units.values()), *(p.build.get("extra") or {})] if u in CARRY}
        if carry:
            self.add(self.humans, [], [f'Modify Unit Hanger Count("{ME}", "{u}", {CARRY[u][4]}, 0, "Anywhere")' for u in carry])
        for x in p.text.get("tips", []):
            self.add(self.humans, [f"Elapsed Time(At least, {ticks(x['seconds'])})"], [f'Display Text Message(Always Display, "{self.line(x["text"])}")'], once=True)
        # 난이도. 먼저 올라간 사람의 것으로 정하고, 아무도 안 고르면 가운데 것으로 간다
        begin = [f"Set Countdown Timer(Set To, {ticks(d['ready'])})", self.put(SYS, "go", "Set To", 1)]
        if not d["modes"]:
            self.add(FOE, [], [self.put(SYS, "mode", "Set To", 1), self.put(SYS, "go", "Set To", 1)], once=True)
            return
        hosts = self.hosts()
        self.add(self.humans, [], self.tell("choose", names=p.text["join"].join(m["name"] for m in d["modes"])), once=True)
        for q in p.humans:
            for i, m in enumerate(d["modes"], 1):
                spot = f"H{p.hall_of(q)} mode{i}"
                if q in hosts:
                    self.add(f"Player {q}", [bring(ME, "Men", spot, "At least", 1), self.has(SYS, "mode", "Exactly", 0)], [self.put(SYS, "mode", "Set To", i)], once=True)
                self.add(f"Player {q}", [bring(ME, "Men", spot, "At least", 1)], [move("Men", spot, f"P{q} desk")])
        for i, m in enumerate(d["modes"], 1):
            self.add(self.humans, [self.has(SYS, "mode", "Exactly", i)], self.tell("mode", name=m["name"]), once=True)
        self.add(FOE, [self.has(SYS, "mode", "Exactly", 0), ZERO], [self.put(SYS, "mode", "Set To", (len(d["modes"]) + 1) // 2)], once=True)
        self.add(FOE, [self.has(SYS, "mode", "At least", 1)], begin + [remove(SYS, p.mode_beacon, "All", f"H{n} mode{i}") for n in range(1, len(p.halls) + 1) for i in range(1, len(d["modes"]) + 1)], once=True)

    def hosts(self):
        """난이도와 다음 라운드를 고를 수 있는 사람들."""
        return [1] if self.d["options"].get("host") else list(self.p.humans)

    def line(self, text):
        from form import say
        return say(text, self.p.common)

    def board(self):
        """점수판: 라이프, 쌓인 적, 잡은 수 가운데 지는 법에 맞는 것."""
        title, lose = self.p.say("board"), self.d["lose"]
        show = self.d["options"].get("board") or ("lives" if lose["lives"] else "pile" if lose["pile"] else "kills")
        if show == "lives" or show == "pile" and self.p.each:
            return ["Leaderboard Computer Players(disabled)", f'Leader Board Points("{title}", Custom)']
        if show == "pile":
            return ["Leaderboard Computer Players(enabled)", f'Leader Board Control At Location("{title}", "Men", "Anywhere")']
        return ["Leaderboard Computer Players(disabled)", f'Leader Board Kills("{title}", "Men")']

    def objectives(self, **more):
        p, rows = self.p, list(self.p.say("objectives", **more))
        for r in p.merge.get("rules", []):
            if not r["hidden"]:
                got = dict.fromkeys(k for _n, g, _b in outcomes(r) for k in g or {})
                rows.append(p.say("merge_rule", needs=p.what(r["needs"]), result=p.text["join"].join(p.name(k) for k in got)))
        return "\\r\\n".join(rows)

    # --- 라운드 시계 ---

    def clock(self):
        d, p = self.d, self.p
        for n, w in enumerate(p.waves, 1):
            hurry, more = [f"Set Countdown Timer(Set To, {HURRY})"], f"Countdown Timer(At least, {HURRY + 1})"
            nxt = w["next"]
            if nxt == "clear" and not p.each:
                self.add(FOE, [self.wave(n), more, *self.emptied(SYS, n), self.foes(1, "At most", 0)], hurry)
            elif nxt == "clear":                         # 저마다 자기 길이면 남은 사람이 모두 비웠는지 8번이 본다
                self.add(SYS, [self.wave(n), more, self.has(SYS, "seen", "At least", 1), self.has(SYS, "dirty", "Exactly", 0)], hurry)
            elif isinstance(nxt, dict) and "kills" in nxt:
                for conds, q in self.seats("now"):
                    self.add(FOE, [self.wave(n), more, *conds, f'Kill("{self.us}", "Men", At least, {p.scaled(nxt["kills"], q)})'], hurry)
            elif isinstance(nxt, dict):
                self.add(FOE, [self.wave(n), more, f"Countdown Timer(At most, {max(HURRY + 1, p.clock(n - 1) - ticks(8))})", self.foes(1, "At most", nxt["left"]) if not p.each else bring(FOE, "Men", "Anywhere", "At most", nxt["left"])], hurry)
        self.arena_due()
        if not p.each:
            self.due(1)
        for n in range(1, self.last + 1):
            fresh = [self.put(SYS, "wave", "Set To", n), f"Set Countdown Timer(Set To, {p.clock(n - 1)})", self.put(SYS, "seen", "Set To", 0)]
            self.add(FOE, [self.has(SYS, "go", "Exactly", 1), self.wave(n - 1), ZERO, self.has(SYS, "over", "Exactly", 0)], fresh, once=True)
        self.add(FOE, [self.wave(self.last), ZERO, self.has(SYS, "over", "Exactly", 0)],
                 [self.put(SYS, "wave", "Set To", self.last + 1), self.put(SYS, "over", "Set To", WON if "time" in d["win"]["by"] else LATE)], once=True)

    def emptied(self, owner, n):
        """이 라운드의 적이 다 나왔다."""
        k = range(len(self.p.waves[n - 1]["groups"]))
        return [self.has(owner, "opened", "Exactly", n)] + [self.has(owner, f"queue{i}", "Exactly", 0) for i in k] + ([self.has(owner, f"due{i}", "At most", 99) for i in k] if self.p.heads else [])

    def seats(self, key):
        """사람 수마다 [(조건들, 사람 수)]. key 는 now 지금 남은 사람, crowd 시작할 때의 사람. 보정이 없으면 하나뿐이다."""
        return [([self.has(SYS, key, "Exactly", q)], q) for q in self.p.humans] if self.p.heads else [([], 1)]

    def cases(self):
        """난이도에 따라 적의 수가 달라지면 갈래마다 (조건들, 곱할 %, 라운드 돈의 %)."""
        rows = []
        for i, m in enumerate(self.p.levels, 1):
            one = [self.has(SYS, "mode", "Exactly", i)] if len(self.p.levels) > 1 else []
            rows.append((one, m["count"], m["pay"]))
        same = len({r[1:] for r in rows}) == 1
        return [([], *rows[0][1:])] if same else rows

    # --- 사람마다: 토큰, 상점, 받는 것 ---

    def tokens(self, p):
        """받은 토큰은 적어 두었다가 자리가 나는 대로 하나씩 세운다. 한꺼번에 만들면 설 자리가 없는 만큼 사라진다."""
        who = f"Player {p}"
        for k, t in self.p.tokens.items():
            self.add(who, [self.has("me", f"owe {k}", "At least", 1), bring(ME, "Men", f"P{p} desk", "At most", 24)],
                     [f'Create Unit("{ME}", "{t["unit"]}", 1, "P{p} desk")', self.put("me", f"owe {k}", "Subtract", 1)])
        idle = self.d["income"]["idle"]
        if idle:
            unit, key = self.p.tokens[idle["token"]]["unit"], f"owe {idle['token']}"
            self.add(who, [f'Command("{ME}", "{unit}", At most, 0)', self.has("me", key, "Exactly", 0), self.wave(1, "At least")], [self.put("me", "poor", "Add", 1)])
            self.add(who, [f'Command("{ME}", "{unit}", At least, 1)'], [self.put("me", "poor", "Set To", 0)])
            self.add(who, [self.has("me", "poor", "At least", cycles(idle["seconds"]))], [self.put("me", "poor", "Set To", 0), self.put("me", key, "Add", 1), *self.tell("idle")])

    def shop(self, p):
        """비콘. 심부름꾼이나 토큰을 올리면 값을 내고 바로 받는다. 사면 돌려보내거나 없애므로 한 번 올리면 하나만 산다.

        돈이나 토큰이 모자라면 아무 일도 안 하고 그대로 둔다. 모이는 순간 사진다. 값은 곁에 선 물건의 이름으로만 보인다."""
        plan, who, hall = self.p, f"Player {p}", self.p.hall_of(p)
        if not plan.pads:
            return
        desk = f"P{p} desk"
        self.patterns(p)
        for i, x in enumerate(plan.guides, 1):
            spot = f"H{hall} guide{i}"
            self.add(who, [bring(ME, "Men", spot, "At least", 1)], [move("Men", spot, desk), f'Display Text Message(Always Display, "{self.line(x["text"])}")'])
        for pad in plan.pads:
            (k, n), spot = next(iter(pad["pay"].items())), f"H{hall} {pad['id']}"
            change = pad["later"]
            rows = outcomes(pad)
            unit = self.d["runner"]["unit"] if k == "ore" else plan.tokens[k]["unit"]
            back = move(unit, spot, desk)
            stock, here = f"stock {pad['id']}", bring(ME, unit, spot, "At least", 1)
            if pad["waves"]:
                lo, hi = pad["waves"]
                if lo > 1:
                    self.add(who, [here, self.wave(lo - 1, "At most")], [back, *self.tell("early", n=lo)])
                    self.add(who, [self.wave(lo, "At least")], [f'Minimap Ping("{spot}")', *self.tell("opened", name=pad["name"])], once=True)
                if hi < self.last:
                    self.add(who, [here, self.wave(hi + 1, "At least")], [back, *self.tell("sold_out")])
            if pad["stock"]:
                self.add(who, [here, self.has("me", stock, "At least", pad["stock"])], [back, *self.tell("sold_out")])
            for u in {u for _n, g, _b in rows for u in g or {} if u in plan.units and plan.units[u]["posts"]}:      # 켤 포탑이 안 남았다
                self.add(who, [here, bring(NOBODY, plan.units[u]["unit"], self.zone(plan.lane(p)), "At most", 0)], [back, *self.tell("sold_out")])
            for key, word in (("own", "need_own"), ("trade", "need_trade")):
                for u, m in (pad[key] or {}).items():
                    self.add(who, [here, f'Command("{ME}", "{plan.units[u]["unit"]}", At most, {m - 1})'], [back, *self.tell(word, what=plan.what(pad[key]))])
            for when, n in ([([self.wave(change["from"] - 1, "At most")], n), ([self.wave(change["from"], "At least")], change["pay"][k])] if change else [([], n)]):
                self.sale(p, pad, k, n, when)

    def sale(self, p, pad, k, n, when):
        """비콘 하나를 한 가지 값으로 파는 트리거. 값이 도중에 바뀌면 when 에 그 라운드의 조건이 온다."""
        plan, who, spot, desk = self.p, f"Player {p}", f"H{self.p.hall_of(p)} {pad['id']}", f"P{p} desk"
        unit, rows, stock = self.d["runner"]["unit"] if k == "ore" else plan.tokens[k]["unit"], outcomes(pad), f"stock {pad['id']}"
        back = move(unit, spot, desk)
        on = bring(ME, unit, spot, "At least", 1 if k == "ore" else n)
        pay = [back, *([ore("Subtract", n)] if n else [])] if k == "ore" else [remove(ME, unit, n, spot)]
        able = [f'Accumulate("{ME}", At least, {n}, ore)'] if k == "ore" and n else []
        if pad["stock"]:
            pay.append(self.put("me", stock, "Add", 1))
        pay += [remove(ME, plan.units[u]["unit"], m, self.zone(plan.lane(p))) for u, m in (pad["trade"] or {}).items()]
        if any(u in plan.units for _n, g, _b in rows for u in g or {}):
            self.add(who, [on, *when, bring(ME, "Men", f"P{p} drop", "At least", CROWD)], [back, *self.tell("crowded")])
        dry = f"dry {pad['id']}"
        for i, low, bits in blocks(rows):
            _n, give, big = rows[i]
            acts = [*pay, *self.gift(p, give), *self.follow(p, give)]
            if give is None:
                acts += [*([self.put("me", dry, "Add", 1)] if pad["pity"] else []), *self.tell("blank")]
            else:
                acts += [*([self.put("me", dry, "Set To", 0)] if pad["pity"] else []), *self.tell("got", what=plan.what(give, pad["name"]))]
            if big:
                acts.append(self.put(SYS, "big next", "Set To", self.bigs().index(plan.what(give)) + 1))
            self.add(who, [on, *when, *able, *self.switches(low, bits)], acts)
        if pad["pity"]:
            self.add(who, [self.has("me", dry, "At least", pad["pity"]["blanks"])], [self.put("me", dry, "Set To", 0), *self.gift(p, pad["pity"]["give"]), *self.tell("pity", what=plan.what(pad["pity"]["give"]))])

    def patterns(self, p):
        """토큰을 여러 비콘에 그림대로 나눠 올리면 나오는 것. 저마다 그 비콘의 값보다 적어 복권은 안 긁힌다."""
        plan, who, hall = self.p, f"Player {p}", self.p.hall_of(p)
        for x in plan.patterns:
            unit, rows = plan.tokens[plan.pay_of(x)]["unit"], outcomes(x)
            exact = [bring(ME, unit, f"H{hall} {k}", "Exactly", n) for k, n in x["put"].items()]
            for i, low, bits in blocks(rows):
                _n, give, big = rows[i]
                acts = [remove(ME, unit, n, f"H{hall} {k}") for k, n in x["put"].items()] + self.gift(p, give) + self.follow(p, give) + (self.tell("got", what=plan.what(give)) if give else self.tell("blank"))
                if big:
                    acts.append(self.put(SYS, "big next", "Set To", self.bigs().index(plan.what(give)) + 1))
                self.add(who, [*exact, *self.switches(low, bits)], acts)

    def bigs(self):
        return list(dict.fromkeys(self.p.what(g) for pad in self.p.offers for _n, g, b in outcomes(pad) if b))

    def income(self, p):
        """잡은 수와 시간으로 받는 것. 저마다 한 번씩 도는 트리거라 세는 칸이 필요 없다."""
        plan, who = self.p, f"Player {p}"
        for n, gives in plan.income_marks().items():
            for g in gives:
                loud = any(k != "ore" and k not in plan.tokens for k in g)      # 자주 오는 돈과 토큰은 조용히 준다
                if not loud and p > 1:                        # 돈과 토큰은 사람마다 같은 글이라 트리거 하나를 모두가 쓴다
                    continue
                self.add(who if loud else self.humans, [f'Kill("{ME}", "Men", At least, {n})'], self.gift(p, g) + (self.tell("income", what=plan.what(g)) if loud else []), once=True)
        mine = ME if plan.each else self.us
        for x in self.d["income"]["packs"]:
            self.add(who, [f'Kill("{mine}", "{plan.foes[f]["unit"]}", At least, {n})' for f, n in x["foes"].items()], self.gift(p, x["give"]) + self.tell("pack", what=plan.what(x["give"])), once=True)
        for x in self.d["income"]["tolls"]:
            lost = {k: x[k] for k in ("ore", "gas") if x.get(k)}
            self.add(who, [f'Kill("{ME}", "Men", At least, {x["kills"]})'], [f'Set Resources("{ME}", Subtract, {n}, {k})' for k, n in lost.items()] + self.tell("toll", what=plan.what(lost)), once=True)
        for x in self.d["income"]["seconds"]:
            key = f"timer {x['every']}"
            self.add(who, [self.has(SYS, "go", "Exactly", 1)], [self.put("me", key, "Add", 1)])
            self.add(who, [self.has("me", key, "At least", cycles(x["every"]))], [self.put("me", key, "Set To", 0), *self.gift(p, x["give"])])
        if plan.each:
            for f in [f for f in plan.foes.values() if f["prize"]]:
                key = next(k for k, v in plan.foes.items() if v is f)
                most = sum(plan.born(i, g) for i, w in enumerate(plan.waves) for g in w["groups"] if key in g["foes"])
                if most > 80:
                    raise RecipeError(f"foes.{key}.prize: 이 적은 {most}마리 나옵니다. 상은 80마리까지의 적에만 주고, 흔한 적은 income.kills 로 주세요")
                for n in range(1, most + 1):
                    self.add(who, [f'Kill("{ME}", "{f["unit"]}", At least, {n})'], self.gift(p, f["prize"]) + self.tell("boss_dead" if f["boss"] else "income", name=f["name"], what=plan.what(f["prize"])), once=True)
        for w, n in ((w, n) for n, w in enumerate(plan.waves, 1)):
            for conds, _count, pay in self.cases():
                give = {k: round(v * pay / 100) if k == "ore" else v for k, v in (w["give"] or {}).items()}
                if give:
                    self.add(who, [self.wave(n), *conds], self.gift(p, give) + self.tell("given", what=plan.what(give)), once=True)
        prizes = [(f"prize {k}", f["prize"], "boss_dead" if f["boss"] else "income", f["name"]) for k, f in plan.foes.items() if f["prize"] and not plan.each]
        prizes += [(f"prize {m['id']}", m["prize"], "mother", m["name"]) for m in plan.mothers if m["hp"]]
        prizes += [(f"prize boss{k}", b.get("prize"), "boss_dead", b["name"]) for k, b in enumerate(plan.arena.get("bosses", []))]
        for key, give, text, name in prizes:
            self.add(who, [self.has(SYS, key, "Exactly", 1)], self.gift(p, give) + self.tell(text, name=name, what=plan.what(give)))

    # --- 사람마다: 합치기, 팔기, 버튼, 강화 건물 ---

    def works(self, p):
        plan, d, who, lane = self.p, self.d, f"Player {p}", self.p.lane(p)
        unit = lambda k: plan.units[k]["unit"]
        pressed, drop, hold = plan.pressed(), f"P{p} drop", f"L{lane} hold"
        if plan.merge:
            button = "mix" in pressed
            at = hold if button else f"L{lane} mix"
            flag = [self.has("me", "mix", "At least", 1)] if button else []
            if button:
                self.add(who, [f'Command("{ME}", "{pressed["mix"]["unit"]}", At least, 1)'], [f'Remove Unit("{ME}", "{pressed["mix"]["unit"]}")', self.put("me", "mix", "Set To", 1)])
            for r in plan.merge["rules"]:
                rows, needs = outcomes(r), r["needs"]
                # 재료마다의 수와 모두의 수를 함께 봐서 엉뚱한 유닛을 먹지 않는다
                exact = [bring(ME, unit(k), at, "Exactly", n) for k, n in needs.items()] + [bring(ME, "Men", at, "Exactly", sum(needs.values()))]
                for i, low, bits in blocks(rows):
                    give = rows[i][1]
                    self.add(who, [*flag, *exact, *self.switches(low, bits)], [*(remove(ME, unit(k), n, at) for k, n in needs.items()), self.put("me", "mix", "Set To", 0), *self.gift(p, give),
                                                                             *(self.tell("merged", what=plan.what(give)) if give else self.tell("blank"))])
            if button:
                self.add(who, flag, [self.put("me", "mix", "Set To", 0), *self.tell("not_merged")])
            else:
                wait = cycles(plan.merge["wait"])
                self.add(who, [bring(ME, "Men", at, "At least", 1)], [self.put("me", "mix", "Add", 1)])
                self.add(who, [bring(ME, "Men", at, "At most", 0)], [self.put("me", "mix", "Set To", 0)])
                self.add(who, [self.has("me", "mix", "At least", wait)], [self.put("me", "mix", "Set To", 0), move("Men", at, drop), *self.tell("not_merged")])
        if plan.sell:
            button = "sell" in pressed
            at, flag = (hold, [self.has("me", "sell", "At least", 1)]) if button else (f"L{lane} sell", [])
            if button:
                self.add(who, [f'Command("{ME}", "{pressed["sell"]["unit"]}", At least, 1)'], [f'Remove Unit("{ME}", "{pressed["sell"]["unit"]}")', self.put("me", "sell", "Set To", 1)])
            # 약한 것부터 하나씩 판다
            for k in sorted(plan.sell["prices"], key=lambda k: plan.units[k]["power"]):
                give = plan.sell["prices"][k]
                self.add(who, [*flag, bring(ME, unit(k), at, "At least", 1)], [self.put("me", "sell", "Set To", 0), remove(ME, unit(k), 1, at), *self.gift(p, give), *self.tell("sold", name=plan.name(k), what=plan.what(give))])
            if button:
                self.add(who, flag, [self.put("me", "sell", "Set To", 0)])
            elif set(plan.units) - set(plan.sell["prices"]):
                self.add(who, [bring(ME, "Men", at, "At least", 1), *(bring(ME, unit(k), at, "At most", 0) for k in plan.sell["prices"])], [move("Men", at, drop)])      # 못 파는 것만 남으면 돌려보낸다
        for k, (u, _at) in enumerate(plan.lifting(p)):    # 떠난 건물을 데려온다. 길에 내려앉으면 적이 막힌다
            self.add(who, [bring(ME, u, f"P{p} lift{k}", "At most", 0), f'Command("{ME}", "{u}", At least, 1)'], [move(u, "Anywhere", f"P{p} lift{k}")])
        if "Zerg Hive" in plan.houses():
            self.add(who, [f'Command("{ME}", "Zerg Larva", At least, 1)'], [f'Remove Unit("{ME}", "Zerg Larva")'])
        if plan.each:                                     # 나는 유닛이 남의 터에 가면 데려온다
            for k in [k for k in plan.fighters if plan.stat(k)["flyer"]]:
                for q in plan.humans:
                    if q != p:
                        self.add(who, [bring(ME, unit(k), f"L{q} zone", "At least", 1)], [move(unit(k), f"L{q} zone", drop)])
        if plan.fence:                                    # 길로 나간 유닛은 터로 걸어 돌아온다
            for r in range(len(plan.roads)):
                for i in range(len(plan.strips(lane, r))):
                    at = f"L{lane} r{r} s{i}"
                    self.add(who, [bring(ME, "Men", at, "At least", 1)], [order(ME, "Men", at, drop)])
        for k, v in plan.units.items():
            if v["until"]:
                self.add(who, [self.wave(v["until"], "At least")], [f'Kill Unit("{ME}", "{v["unit"]}")', *self.tell("fade", name=v["name"])], once=True)
        self.keep(p)

    def powers(self, p):
        """마인을 심거나 다크스웜을 뿌리면 그것이 사라지며 길의 적 몇을 데려간다. 보스는 안 데려간다."""
        plan, who, zone = self.p, f"Player {p}", self.zone(self.p.lane(p))
        small = [f["unit"] for f in plan.foes.values() if not f["boss"]]
        for k, sign, n in plan.zaps:
            owner = "All players" if sign == "Dark Swarm" else ME      # 다크스웜은 뿌린 사람의 것이 아니다
            self.add(who, [bring(owner, sign, zone, "At least", 1)], [remove(owner, sign, 1, zone), self.put("me", "zap", "Add", n), *self.tell("zap", name=plan.name(k), n=n)])
        if plan.zaps:
            for u in small:
                self.add(who, [self.has("me", "zap", "At least", 1), bring(FOE, u, zone, "At least", 1)], [f'Kill Unit At Location("{FOE}", "{u}", 1, "{zone}")', self.put("me", "zap", "Subtract", 1)])
            self.add(who, [self.has("me", "zap", "At least", 1), *(bring(FOE, u, zone, "At most", 0) for u in small)], [self.put("me", "zap", "Set To", 0)])

    def gifts(self, p):
        """선물 방. 남의 비콘을 밟으면 그 사람의 유닛이 되고, 그 사람의 트리거가 자기 터로 데려간다."""
        plan, who, lane, pressed = self.p, f"Player {p}", self.p.lane(p), self.p.pressed()
        if not plan.gift:
            return
        if "gift" in pressed:
            self.add(who, [f'Command("{ME}", "{pressed["gift"]["unit"]}", At least, 1)'], [f'Remove Unit("{ME}", "{pressed["gift"]["unit"]}")', move("Men", f"L{lane} hold", "gift_in")])
        else:
            self.add(who, [bring(ME, "Men", f"L{lane} give", "At least", 1)], [move("Men", f"L{lane} give", "gift_in")])
        for q in plan.humans:
            on = bring(ME, "Men", f"gift{q}", "At least", 1)
            if q == p:
                self.add(who, [on], [move("Men", f"gift{q}", f"P{p} drop")])
            else:
                self.add(who, [on, self.has(SYS, f"here{q}", "At least", 1)], [f'Give Units to Player("{ME}", "Player {q}", "Men", All, "gift{q}")', *self.tell("gift", to=f"{q}P")])
                self.add(who, [on], [move("Men", f"gift{q}", "gift_in")])      # 빈자리에는 못 준다

    def keep(self, p):
        """강화 건물을 keep 채만 남긴다. line 칸은 가진 계열을 비트로 모은 값이다."""
        plan, keep = self.p, self.d["upgrade"].get("keep") if self.d["upgrade"] else 0
        all_ = list(plan.lines)
        if not keep or keep >= len(all_) or plan.build:
            return
        for mask in range(1 << len(all_)):
            if mask.bit_count() >= keep:
                continue
            for i, house in enumerate(all_):
                if mask >> i & 1:
                    continue
                new = mask | 1 << i
                left = [h for k, h in enumerate(all_) if new >> k & 1]
                stay = {x for h in left for x in (h, plan.lines[h]["needs"])} | ({"Protoss Pylon"} if any(h.startswith("Protoss") for h in left) else set())
                done = [f'Remove Unit("{ME}", "{x}")' for x in dict.fromkeys(plan.houses()) if x not in stay] + self.tell("keep", name=plan.text["join"].join(map(plan.house_name, left))) if new.bit_count() == keep else []
                for k in plan.fighters:
                    if any(g["line"] in plan.lines[house]["numbers"] for g in plan.guns(k)):
                        self.add(f"Player {p}", [self.has("me", "line", "Exactly", mask), f'Command("{ME}", "{plan.units[k]["unit"]}", At least, 1)'], [self.put("me", "line", "Set To", new), *done], once=True)

    # --- 터마다: 적 내보내기, 놓친 적, 쌓인 적 ---

    def lane(self, n):
        plan, d = self.p, self.d
        who, mine = self.actor(n)
        most = max(len(w["groups"]) for w in plan.waves)
        for i, w in enumerate(plan.waves, 1):
            texts = self.announce(i)
            if plan.each:
                self.due(n, i)
            for conds, count, _pay in self.cases():
                acts = [self.put(mine, "opened", "Set To", i)]
                for k in range(most):
                    g = w["groups"][k] if k < len(w["groups"]) else None
                    acts += [self.put(mine, f"queue{k}", "Set To", plan.pulses(i - 1, g, count) if g else 0), self.put(mine, f"gap{k}", "Set To", cycles(g["start"]) if g and g["start"] else 0)] + ([self.put(mine, f"due{k}", "Set To", 0)] if plan.heads else [])
                self.add(who, [self.wave(i), *conds], acts + (texts if plan.each else []), once=True)
            if not plan.each:
                self.add(self.humans, [self.wave(i)], texts, once=True)
            for k, g in enumerate(w["groups"]):
                self.spawn(n, i, k, g)
        for k in range(most):
            self.add(who, [self.has(mine, f"gap{k}", "At least", 1)], [self.put(mine, f"gap{k}", "Subtract", 1)])
        if d["lose"]["lives"]:
            self.leaks(n)
        self.pile(n)

    def announce(self, i):
        plan, w = self.p, self.p.waves[i - 1]
        kw = {"n": i, "foes": plan.cast(i - 1), "clock": plan.face(plan.clock(i - 1))}
        out = self.tell("last" if i == self.last else "wave" if w["groups"] else "rest", **kw)
        for f in dict.fromkeys(f for g in w["groups"] for f in g["foes"] if plan.foes[f]["boss"]):
            out += self.tell("boss", name=plan.name(f))
        if w["say"]:
            out.append(f'Display Text Message(Always Display, "{self.line(w["say"])}")')
        if i < self.last and plan.waves[i]["groups"]:
            out += self.tell("next", foes=plan.cast(i))
        return out

    def spawn(self, n, i, k, g):
        """무리 하나. 간격마다 문이나 산란체 자리에서 나온다. 난이도는 체력 비율(프리셋)로 준다."""
        plan, (who, mine) = self.p, self.actor(n)
        mother = plan.mother_of(g)
        spots = [f"nest{mother}"] if mother is not None else [f"L{n} r{r} c{c}" for r, c in plan.doors_of(g)]
        alive = [f'Command("{SYS}", "{plan.mothers[mother]["unit"]}", At least, 1)'] if mother is not None and plan.mothers[mother]["hp"] else []
        if mother is not None:                            # 두 길이 엇갈리는 곳에서는 낳지 않는다. 어느 길로 갈지 일러 줄 수 없다
            alive += [bring(SYS, plan.mothers[mother]["unit"], f"cross{c}", "At most", 0) for c in range(len(plan.crossings(1)))]
        room = [bring(FOE, "Men", spots[0], "At most", g["room"])] if g["room"] else []      # 앞 적이 비켜야 다음 적이 나온다
        ready = [self.has(mine, f"queue{k}", "At least", 1), self.has(mine, f"gap{k}", "Exactly", 0)]
        rest = [self.put(mine, f"queue{k}", "Subtract", 1), self.put(mine, f"gap{k}", "Set To", cycles(g["gap"]))]
        if plan.heads:                                     # 때마다 지금 남은 사람 수만큼의 %를 쌓고, 100 이 찰 때마다 한 번 내보낸다
            for conds, q in self.seats("now"):
                self.add(who, [self.wave(i), *ready, *alive, *room, *conds], [self.put(mine, f"due{k}", "Add", plan.heads[q - 1]), *rest])
            ready, rest = [self.has(mine, f"due{k}", "At least", 100)], [self.put(mine, f"due{k}", "Subtract", 100)]
        for m, level in enumerate(plan.levels, 1):
            mode = [self.has(SYS, "mode", "Exactly", m)] if len(plan.levels) > 1 else []
            for b, f in enumerate(g["foes"]):
                pick = self.switches(range(len(g["foes"]).bit_length() - 1), b)
                # 선택지가 여럿이면 적이 나오는 쪽이 스스로 스위치를 섞는다. 사람 것과 겹치지 않게 뒤 번호를 쓴다
                pick = [x.replace('"Switch', '"Switch3') for x in pick] if not plan.each else pick
                self.add(who, [self.wave(i), *mode, *ready, *alive, *room, *pick],
                         [f'Create Unit with Properties("{FOE}", "{plan.foes[f]["unit"]}", {g["burst"]}, "{s}", {plan.presets.index(plan.percent(g, level)) + 1})' for s in spots]
                         + rest + ([self.put(SYS, "sweep", "Set To", 0)] if mother is not None else []))

    def due(self, n, only=None):
        """시계가 0 이 됐는데 남은 보스. 시계를 다시 거는 트리거보다 먼저 봐야 한다."""
        plan, (who, _mine) = self.p, self.actor(n)
        for i, _k, g, f in plan.boss_groups():
            if g["must"] is None or only not in (None, i + 1):
                continue
            unit, name = plan.foes[f]["unit"], plan.name(f)
            here = [self.wave(i + 1), ZERO, self.foes(n, "At least", 1, unit)]
            if g["must"] == "lose":
                self.add(who, here, self.lost(n), once=True)
                continue
            acts = [remove(FOE, unit, "All", self.zone(n))]
            if plan.each:
                self.add(who, here, acts + ([ore("Subtract", g["must"]["ore"])] if g["must"] != "leave" else []) + self.tell("boss_gone", name=name), once=True)
            else:
                number = list(plan.foes).index(f) + 1 + 100 * (i + 1)
                self.add(who, here, acts + [self.put(SYS, "gone", "Set To", number)], once=True)
                self.add(self.humans, [self.has(SYS, "gone", "Exactly", number)], ([ore("Subtract", g["must"]["ore"])] if g["must"] != "leave" else []) + self.tell("boss_gone", name=name), once=True)

    def lost(self, n):
        """지는 동작. 저마다 지는 맵이면 그 사람만, 아니면 판이 끝난다."""
        if self.d["lose"]["who"] == "all":
            return [self.put(SYS, "over", "Set To", LOST)]
        return [*(self.put("me", f"queue{k}", "Set To", 0) for k in range(4)), remove(FOE, "Men", "All", self.zone(n)), *self.tell("lost"), "Defeat()"]

    def leaks(self, n):
        plan, (who, _m) = self.p, self.actor(n)
        for r, c in plan.exits():
            gate, first = f"L{n} r{r} c{c}", f"L{n} r{r} c{plan.roads[r]['doors'][0]}"
            for f in plan.foes.values():
                gone = [move(f["unit"], gate, first, 1, FOE)] if f["again"] else [remove(FOE, f["unit"], 1, gate)]
                self.add(who, [bring(FOE, f["unit"], gate, "At least", 1)], gone + self.life("Subtract", f["leak"]) + [self.put(self.bank, "leaked", "Set To", 1)])
        people = self.humans if not plan.each else [who]
        ready = "Elapsed Time(At least, 4)"
        self.add(people, [self.has(self.bank, "leaked", "At least", 1)], self.tell("leak"), once=True)
        for x in sorted(self.d["lose"]["warn"], reverse=True) if not self.d["lose"]["pile"] else ():
            self.add(people, [ready, self.has(self.bank, "lives", "At most", x), self.has(self.bank, "lives", "At least", 1)], self.tell("low", left=x), once=True)
        owner = who if self.bank == "me" else SYS
        if n == plan.lanes[0] or self.bank == "me":
            self.add(owner, [ready, self.has(self.bank, "lives", "At most", 0), self.has(SYS, "over", "Exactly", 0)], self.lost(n), once=True)

    def pile(self, n):
        plan, lose, (who, mine) = self.p, self.d["lose"], self.actor(n)
        limit = lose["pile"]
        if not limit:
            return
        people = [who] if plan.each else self.humans
        if plan.heads and not plan.each:                   # 한도는 시작할 때의 사람 수로 정한다. 누가 나갔다고 갑자기 지지 않는다
            for conds, q in self.seats("crowd"):
                self.limits(n, plan.scaled(limit, q), [plan.scaled(x, q) for x in lose["warn"]], conds)
            return
        self.limits(n, limit, lose["warn"], [])

    def limits(self, n, limit, warn, when):
        """한도 하나의 경고와 패배. when 은 그 한도를 쓰는 때의 조건이다."""
        plan, lose, (who, mine) = self.p, self.d["lose"], self.actor(n)
        people = [who] if plan.each else self.humans
        for i, x in enumerate(warn, 1):
            self.add(people, [*when, self.has("me", "warned", "At most", i - 1), self.foes(n, "At least", x)], [self.put("me", "warned", "Set To", i), *self.tell("warn", count=x, limit=limit)])
        if warn:                                           # 넉넉히 줄어야 다시 알린다
            self.add(people, [*when, self.has("me", "warned", "At least", 1), self.foes(n, "At most", warn[0] * 2 // 3)], [self.put("me", "warned", "Set To", 0)])
        if plan.each and not lose["lives"]:
            step = max(1, round(limit / 25))
            for low in range(0, limit, step):
                self.add(who, [self.foes(n, "At least", low), self.foes(n, "At most", low + step - 1)], [f'Set Score("{ME}", Set To, {low}, Custom)'])
        over, full = self.has(SYS, "over", "Exactly", 0), self.foes(n, "At least", limit)
        if lose["grace"]:
            self.add(who, [*when, full], [self.put(mine, "full", "Add", 1)])
            self.add(who, [*when, self.foes(n, "At most", limit - 1)], [self.put(mine, "full", "Set To", 0)])
            self.add(people, [*when, self.has(mine, "full", "Exactly", 1)], self.tell("grace", limit=limit))
            full = self.has(mine, "full", "At least", cycles(lose["grace"]))
        self.add(who, [*when, full, over], self.lost(n), once=True)

    # --- 적과 산란체의 걸음 ---

    def march(self):
        """모퉁이마다 다음 모퉁이로 보낸다. 그리고 이따금 토막 전체에 다시 일러, 부딪쳐 멈췄거나 길 가운데서 태어난 적도 움직이게 한다."""
        plan, wide, sharp = self.p, [], []
        for n in plan.lanes:
            for r in range(len(plan.roads)):
                wide += [order(FOE, "Men", f"L{n} r{r} s{i}", f"L{n} r{r} c{to}") for i, (_b, to) in enumerate(plan.strips(n, r))]
                sharp += [order(FOE, "Men", f"L{n} r{r} c{i}", f"L{n} r{r} c{plan.after(r, i)}") for i in range(plan.corners(r)) if plan.after(r, i) is not None]
        self.add(FOE, [self.has(SYS, "sweep", "Exactly", 0)], wide)
        self.add(FOE, [self.has(SYS, "sweep", "Exactly", 0)], [self.put(SYS, "sweep", "Set To", cycles(SWEEP))])
        self.add(FOE, [self.has(SYS, "sweep", "At least", 1)], [self.put(SYS, "sweep", "Subtract", 1)])
        self.add(FOE, [], sharp)
        most = max(len(g["foes"]) for _w, g in plan.groups()) if plan.groups() else 1
        if most > 1 and not plan.each:
            self.add(FOE, [], [f'Set Switch("Switch3{i + 1}", randomize)' for i in range(most.bit_length() - 1)])

    def mothers(self):
        plan = self.p
        for k, m in enumerate(plan.mothers):
            r, n = m["road"] - 1, plan.corners(m["road"] - 1)
            step = -1 if m["back"] else 1
            self.add(SYS, [], [order(SYS, m["unit"], f"L1 r{r} c{i}", f"L1 r{r} c{(i + step) % n}") for i in range(n)])
            if plan.riders or m["hp"]:                     # 적에게 길을 일러 줄 때 산란체도 함께 듣는다. 바로 뒤에 제 길을 다시 일러 준다. 길 가운데 새로 나온 것도 이때 걷는다
                self.add(SYS, [self.has(SYS, "sweep", "Exactly", cycles(SWEEP) - 1)], [order(SYS, m["unit"], f"L1 r{k} s{i}", f"L1 r{r} c{(to - m['back']) % n}") for k in [r] for i, (_b, to) in enumerate(plan.strips(1, r))])
            if not m["hp"]:
                self.add(SYS, [], [f'Set Invincibility("{SYS}", "{m["unit"]}", "Anywhere", enabled)'], once=True)
            alive = [f'Command("{SYS}", "{m["unit"]}", At least, 1)']
            self.add(SYS, alive, [f'Move Location("{SYS}", "{m["unit"]}", "Anywhere", "nest{k}")'] + ([f'Kill Unit At Location("{self.us}", "Men", All, "nest{k}")'] if m["crush"] else []))
            if m["hp"]:
                for j in range(1, max(plan.downs(q) for q in plan.humans) + 1):
                    self.add(FOE, [f'Deaths("{SYS}", "{m["unit"]}", At least, {j})'], [self.put(SYS, f"prize {m['id']}", "Set To", 1)], once=True)
                for conds, q in self.seats("now"):         # 떨어진 자리에 새것이 나온다
                    if plan.downs(q) > 1:
                        self.add(SYS, [*conds, f'Deaths("{SYS}", "{m["unit"]}", At least, 1)', f'Deaths("{SYS}", "{m["unit"]}", At most, {plan.downs(q) - 1})', f'Command("{SYS}", "{m["unit"]}", At most, 0)'],
                                 [f'Create Unit("{SYS}", "{m["unit"]}", 1, "nest{k}")'])
        for k, f in plan.foes.items():
            if f["prize"] and not plan.each:
                self.add(FOE, [f'Deaths("{FOE}", "{f["unit"]}", At least, 1)'], [f'Set Deaths("{FOE}", "{f["unit"]}", Subtract, 1)', self.put(SYS, f"prize {k}", "Set To", 1)])

    # --- 함께 부수는 보스 건물 ---

    def arena_due(self):
        for k, b in enumerate(self.p.arena.get("bosses", [])):
            fail, here = b.get("fail", "lose"), [self.wave(b["until"]), ZERO, self.has(SYS, "boss", "Exactly", 2 * k + 2)]
            self.add(FOE, here, [self.put(SYS, "over", "Set To", LOST)] if fail == "lose" else [remove(FOE, b["unit"], "All", "Anywhere"), *self.unplug(b), self.put(SYS, "boss", "Set To", 0), self.put(SYS, f"gone boss{k}", "Set To", 1)], once=True)

    def unplug(self, b):
        """보스가 쓰던 파일런을 치운다. 남겨 두면 그 시야 때문에 크립이 있어야 서는 다음 보스가 못 선다."""
        return [remove(FOE, "Protoss Pylon", "All", at) for at in self.p.psi(b)]

    def arena(self):
        """보스 건물은 자리가 비고 파일런이 서야 놓인다. 못 놓이면 설 때까지 바퀴마다 다시 놓고, 다 서야 싸움이 시작된 것으로 친다."""
        plan, a = self.p, self.p.arena
        for k, b in enumerate(a.get("bosses", [])):
            fail = b.get("fail", "lose")
            clear = lambda at: [move("Men", at, "arena_in", who=h) for h in self.humans]        # 그 자리에 선 유닛을 치운다. 그대로 두면 건물이 안 놓인다
            self.add(FOE, [self.wave(b["from"]), self.has(SYS, "boss", "Exactly", 0), self.has(SYS, f"dead boss{k}", "Exactly", 0)], [self.put(SYS, "boss", "Set To", 2 * k + 1)], once=True)
            call = self.has(SYS, "boss", "Exactly", 2 * k + 1)
            for at in plan.psi(b):
                self.add(FOE, [call, bring(FOE, "Protoss Pylon", at, "At most", 0)], [*clear(at), f'Create Unit("{FOE}", "Protoss Pylon", 1, "{at}")', f'Set Invincibility("{FOE}", "Protoss Pylon", "{at}", enabled)'])
            most = plan.bosses_at(plan.people)
            for i, at in enumerate(("arena_boss", "arena_boss2", "arena_boss3")[:most]):      # 체력은 그대로 두고 사람이 많으면 한 채씩 더 나온다
                crowd = [self.has(SYS, "now", "At least", next(q for q in plan.humans if plan.bosses_at(q) > i))] * (i > 0)
                for m, level in enumerate(plan.levels, 1):
                    mode = [self.has(SYS, "mode", "Exactly", m)] if len(plan.levels) > 1 else []
                    self.add(FOE, [call, *crowd, *mode, bring(FOE, b["unit"], at, "At most", 0)],
                             [*clear(at), f'Create Unit with Properties("{FOE}", "{b["unit"]}", 1, "{at}", {plan.presets.index(level["hp"]) + 1})'])
            self.add(self.humans, [self.wave(b["from"])], [*([f'Create Unit("{ME}", "Map Revealer", 1, "arena_boss")'] if k == 0 else []), 'Minimap Ping("arena_boss")', *self.tell("boss", name=b["name"])], once=True)
            self.add(SYS, [self.has(SYS, "boss", "Exactly", 2 * k + 2), bring(FOE, b["unit"], "Anywhere", "At most", 0)], [self.put(SYS, "boss", "Set To", 0), *self.unplug(b), self.put(SYS, f"prize boss{k}", "Set To", 1), self.put(SYS, f"dead boss{k}", "Set To", 1)], once=True)
            for n in range(1, most + 1):
                few = [self.has(SYS, "now", "At most", max(q for q in plan.humans if plan.bosses_at(q) <= n))] * (n < most)
                self.add(SYS, [call, *few, bring(FOE, b["unit"], "Anywhere", "At least", n)], [self.put(SYS, "boss", "Set To", 2 * k + 2)], once=True)
            if fail != "lose":
                self.add(self.humans, [self.has(SYS, f"gone boss{k}", "Exactly", 1)], ([ore("Subtract", fail["ore"])] if fail != "leave" else []) + self.tell("boss_gone", name=b["name"]), once=True)
        for p in plan.humans if a else ():
            who, lane, pressed = f"Player {p}", plan.lane(p), plan.pressed()
            self.add(who, [bring(ME, "Men", "arena_out", "At least", 1)], [move("Men", "arena_out", f"P{p} drop")])
            if "arena" in pressed:
                self.add(who, [f'Command("{ME}", "{pressed["arena"]["unit"]}", At least, 1)'], [f'Remove Unit("{ME}", "{pressed["arena"]["unit"]}")', move("Men", f"L{lane} hold", "arena_in")])
            else:
                self.add(who, [bring(ME, "Men", f"L{lane} send", "At least", 1)], [move("Men", f"L{lane} send", "arena_in")])

    def tricks(self):
        """보스가 살아 있는 동안 정한 때마다 하는 방해. 세는 칸은 방해마다 하나이고 보스가 없으면 0 이다."""
        plan, spots = self.p, [f"arena_far{i}" for i in range(4)]
        if plan.tricks():
            self.add(SYS, [], ['Set Switch("Switch33", randomize)', 'Set Switch("Switch34", randomize)'])
        for j, (k, t) in enumerate(plan.tricks()):
            key, alive, due = f"trick{j}", self.has(SYS, "boss", "Exactly", 2 * k + 2), cycles(t["every"])
            self.add(SYS, [alive], [self.put(SYS, key, "Add", 1)])
            now = [alive, self.has(SYS, key, "Exactly", due)]
            self.add(self.humans, [alive, self.has(SYS, key, "Exactly", due), bring(ME, "Men", "arena_all", "At least", 1)], self.tell(t["do"]))
            boss = plan.arena["bosses"][k]["unit"]
            if t["do"] == "scatter":
                for i, at in enumerate(spots):
                    self.add(SYS, [*now, *(f'Switch("Switch{33 + b}", {"set" if i >> b & 1 else "not set"})' for b in (0, 1))], [move("Men", "arena_all", at, who=h) for h in self.humans])
            elif t["do"] == "pull":
                self.add(SYS, now, [order(h, "Men", "arena_all", "arena_boss") for h in self.humans])
            elif t["do"] == "expel":
                self.add(SYS, now, [move("Men", "arena_all", f"P{p} drop", who=f"Player {p}") for p in plan.humans])
            else:
                self.add(SYS, now, [f'Set Invincibility("{FOE}", "{boss}", "arena_all", enabled)'])
                due += cycles(t.get("for", 5))
                self.add(SYS, [alive, self.has(SYS, key, "Exactly", due)], [f'Set Invincibility("{FOE}", "{boss}", "arena_all", disabled)'])
            self.add(SYS, [self.has(SYS, key, "At least", due + 1)], [self.put(SYS, key, "Set To", 0)])      # 8번이 정한 것을 사람들이 다음 바퀴에 본다

    def call(self, p):
        """다음 라운드 바로 부르기. 나올 적이 다 나왔고, 시계가 0 이 되면 지는 보스가 없을 때만 된다."""
        plan, who, spot, skip = self.p, f"Player {p}", f"H{self.p.hall_of(p)} skip", self.p.skip
        on, back, mine = bring(ME, "Men", f"H{self.p.hall_of(p)} skip", "At least", 1), move("Men", spot, f"P{p} desk"), "me" if plan.each else SYS
        for n in range(1, self.last) if p in self.hosts() else ():
            risky = [plan.foes[f]["unit"] for i, _k, g, f in plan.boss_groups() if i == n - 1 and g["must"] is not None] + [b["unit"] for b in plan.arena.get("bosses", []) if b["until"] == n]
            self.add(who, [on, self.wave(n), self.has(SYS, "rested", "Exactly", 0), f"Countdown Timer(At least, {HURRY + 1})", *self.emptied(mine, n), *(bring(FOE, u, "Anywhere", "At most", 0) for u in dict.fromkeys(risky))],
                     [back, f"Set Countdown Timer(Set To, {HURRY})", self.put(SYS, "rested", "Set To", cycles(skip["wait"])), *self.tell("skip")])
        self.add(who, [on], [back, *self.tell("skip_wait")])

    # --- 나머지 ---

    def extras(self):
        plan, d = self.p, self.d
        for p in plan.humans if plan.skip else ():
            self.call(p)
        if plan.skip:
            self.add(SYS, [self.has(SYS, "rested", "At least", 1)], [self.put(SYS, "rested", "Subtract", 1)])
        for pad in plan.pads:                               # 판매가 끝난 비콘은 견본과 값까지 치운다. 마지막으로 파는 라운드에 미리 알린다
            if pad["waves"] and pad["waves"][1] < self.last:
                hi, show = pad["waves"][1], plan.sample(pad)
                self.add(self.humans, [self.wave(hi, "At least")], self.tell("closing", name=pad["name"]), once=True)
                self.add(SYS, [self.wave(hi + 1, "At least")], [x for n in range(1, len(plan.halls) + 1) for x in ([remove(NOBODY, show, "All", f"H{n} ~{pad['id']}")] if show else []) + [remove(NOBODY, pad["beacon"], "All", f"H{n} {pad['id']}")]] + [remove(NOBODY, plan.signs()[pad["id"]][0], "All", "Anywhere")], once=True)
        for i, what in enumerate(self.bigs(), 1):             # 큰 당첨은 적의 자리가 받아 모두에게 한 바퀴 동안 보인다
            self.add(FOE, [self.has(SYS, "big next", "Exactly", i)], [self.put(SYS, "big", "Set To", i), self.put(SYS, "big next", "Set To", 0)])
            self.add(self.humans, [self.has(SYS, "big", "Exactly", i)], self.tell("big", what=what))
        send = d["options"].get("send")
        for q in plan.humans if send else ():
            for p in plan.humans:
                spot, desk, unit = f"H{plan.hall_of(p)} send{q}", f"P{p} desk", d["runner"]["unit"]
                on, there = bring(ME, unit, spot, "At least", 1), self.has(SYS, f"here{q}", "At least", 1)
                rich = f'Accumulate("{ME}", At least, {send["ore"]}, ore)'
                if p != q:
                    self.add(f"Player {p}", [on, rich, there], [move(unit, spot, desk), ore("Subtract", send["ore"]), ore("Add", send["ore"], f"Player {q}"), *self.tell("sent", n=send["ore"], to=f"{q}P")])
                self.add(f"Player {p}", [on] + ([self.has(SYS, f"here{q}", "Exactly", 0)] if p != q else []), [move(unit, spot, desk)])      # 빈자리와 나에게는 못 보낸다. 돈이 모자라면 모일 때까지 그대로 둔다
        # 사람이 있다는 표시. 나가거나 진 사람의 길을 치운다. 적이 남으면 맵의 유닛 수만 먹는다
        if plan.each or send or plan.gift:
            for p in plan.humans:
                self.add(f"Player {p}", [], [self.put(SYS, f"here{p}", "Set To", 24)])
                self.add(SYS, [self.has(SYS, f"here{p}", "At least", 1)], [self.put(SYS, f"here{p}", "Subtract", 1)])
                if plan.each:
                    self.add(SYS, ["Elapsed Time(At least, 4)", self.has(SYS, f"here{p}", "Exactly", 0), self.foes(p, "At least", 1)], [remove(FOE, "Men", "All", self.zone(p))])
        rows = plan.memory()
        if rows:
            self.add(SYS, [], [f"Set Memory Masked({at}, Set To, {value}, {mask})" for at, value, mask in rows], once=True)

    # --- 끝 ---

    def reached(self, lane=None):
        """이긴 것으로 보는 조건들. 하나라도 차면 된다."""
        plan, by, last = self.p, self.d["win"]["by"], self.last
        mine = "me" if lane else SYS
        n, out = lane or 1, []
        for way in by:
            if way == "clear":
                out.append([self.wave(last, "At least"), *self.emptied(mine, last), self.foes(n, "At most", 0)])
            elif way == "boss" and plan.boss_groups():
                i, k, _g, f = plan.boss_groups()[-1]
                gone = self.foes(n, "At most", 0, plan.foes[f]["unit"])
                out.append([self.wave(i + 1), self.has(mine, "opened", "Exactly", i + 1), self.has(mine, f"queue{k}", "Exactly", 0), gone])
                if i + 1 < last:
                    out.append([self.wave(i + 2, "At least"), gone])
            elif way == "boss":
                out.append([self.has(SYS, f"dead boss{len(plan.arena['bosses']) - 1}", "Exactly", 1)])
            elif way == "kills":
                out += [[*conds, f'Kill("{ME if lane else self.us}", "Men", At least, {plan.scaled(self.d["win"]["kills"], q)})'] for conds, q in self.seats("now")]
            elif way == "mothers":
                out += [[*conds, *(f'Deaths("{SYS}", "{m["unit"]}", At least, {plan.downs(q)})' for m in plan.mothers if m["hp"])] for conds, q in self.seats("now")]
        return out

    def ending(self):
        """이기고 진다. 이길 사람은 모두 같은 바퀴에 이긴다. 한 사람이 먼저 이기면 게임이 나머지를 모두 지게 한다."""
        plan, by, over = self.p, self.d["win"]["by"], self.has(SYS, "over", "Exactly", 0)
        ways = self.reached(1) if plan.each else self.reached()
        if plan.each and (ways or any(w["next"] == "clear" for w in plan.waves)):
            for p in plan.humans:
                who = f"Player {p}"
                if ways:
                    self.add(who, [], [self.put("me", "done", "Set To", 0)])
                    for conds in self.reached(p):
                        self.add(who, conds, [self.put("me", "done", "Set To", 1)])
                    self.add(who, [self.has("me", "done", "Exactly", 0)], [self.put(SYS, "busy", "Add", 1)])
                for n, w in enumerate(plan.waves, 1):
                    if w["next"] == "clear":
                        self.add(who, [self.wave(n), self.has("me", "opened", "Exactly", n)], [self.put(SYS, "seen", "Add", 1), self.put(SYS, "dirty", "Add", 1)])
                        self.add(who, [self.wave(n), *self.emptied("me", n), self.foes(p, "At most", 0)], [self.put(SYS, "dirty", "Subtract", 1)])
        # 사람들이 먼저 돌고 8번이 나중에 돈다. 8번이 정한 것은 다음 바퀴에 모두 함께 본다
        self.add(self.humans, [self.has(SYS, "over", "Exactly", WON)], [*self.tell("won"), "Victory()"], once=True)
        self.add(self.humans, [self.has(SYS, "over", "Exactly", LOST)], [*self.tell("lost"), "Defeat()"], once=True)
        if "time" not in by:
            if plan.each and ways:                          # 시간이 다 됐을 때 제 몫을 다 한 사람은 이긴다
                self.add(self.humans, [self.has(SYS, "over", "Exactly", LATE), self.has("me", "done", "Exactly", 1)], [*self.tell("won"), "Victory()"], once=True)
            self.add(self.humans, [self.has(SYS, "over", "Exactly", LATE)], [*self.tell("late"), "Defeat()"], once=True)
        if plan.each and ways:
            self.add(SYS, [over, self.has(SYS, "alive", "At least", 1), self.has(SYS, "busy", "Exactly", 0), self.has(SYS, "go", "Exactly", 1)], [self.put(SYS, "over", "Set To", WON)], once=True)
        for conds in ways if not plan.each else ():
            self.add(SYS, [over, *conds], [self.put(SYS, "over", "Set To", WON)], once=True)
        if "last" in by:
            self.add(SYS, [over, self.has(SYS, "crowd", "At least", 2), self.has(SYS, "alive", "Exactly", 1)], [self.put(SYS, "over", "Set To", WON)], once=True)
        if plan.heads or plan.arena:                       # 지금 남은 사람. 죽었든 구경하든 나가지 않았으면 센다
            for q in plan.humans:
                self.add(SYS, [self.has(SYS, "alive", "Exactly", q)], [self.put(SYS, "now", "Set To", q)])
        self.add(SYS, [], [self.put(SYS, k, "Set To", 0) for k in ("alive", "busy", "seen", "dirty")])


def triggers(plan):
    return Triggers(plan).all()
