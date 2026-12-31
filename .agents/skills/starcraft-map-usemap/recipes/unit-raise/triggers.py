"""트리거. 놀이의 조각마다 함수 하나씩이고, 설계에 적힌 조각만 부른다.

모두가 보는 변수는 늘 있는 적(Player 8) 칸의 죽음 수에, 저마다 쓰는 변수는 자기 칸에 둔다. 게임은 빈 자리와
나간 사람 자리의 Set Deaths 를 조용히 무시한다. 한 바퀴에 P1 부터 차례로 돌고 Player 8 이 맨 나중이다.
"""
import math

import design
import plan as P
from common import CYCLE, FOE, SIDE, RecipeError, scmap

ME, ENEMY, AIDE = '"Current Player"', f'"Player {FOE}"', f'"Player {SIDE}"'
DING = r"sound\\Misc\\PRescue.wav"
DICE = range(249, 256)            # 주사위로 굴리는 스위치 일곱


class Script:
    def __init__(self, plan):
        self.p, self.d, self.out = plan, plan.d, []
        self.people = ", ".join(f'"Player {p}"' for p in plan.seats)
        self.at = plan.places()
        self.vars = self.counters()

    # --- 쓰는 말 ---

    def counters(self):
        """변수 이름 → 죽음 수를 빌리는 유닛. 앞의 것은 저마다의 칸, 뒤의 것은 적의 칸을 쓴다."""
        p = self.p
        used = {p.stats[n]["name"] for n, *_ in p.units()} | {u["unit"] for u in [*p.foes.values(), *p.ours.values()]}
        free = [u for u in P.COUNTERS if u not in used and f'"{u}"' not in p.more]
        keys = ["idle"] + (["req", "roll", "cool"] if p.pools else []) + (["take", "pair"] if any(r.get("stars") for r in (p.merge or {}).get("rules", [])) else [])
        keys += (["heroes"] if self.d["hero_limit"] else []) + (["dwell"] if p.gift else []) + (["lives"] if self.d["start"]["revive"] else [])
        keys += [f"here{s}" for s in p.seats] + ["alive", "done", "boss"] + (["level"] if p.levels else []) + (["count"] if p.crowd else [])
        keys += [f"fall-{s['id']}" for s in p.sites] + [f"spawn-{s['id']}-{i}" for s in p.sites for i in range(len(s["spawn"]))]
        keys += [f"paid-{s['id']}" for s in p.trapped()] + [f"skill-{k}" for k, u in p.ours.items() if u["skill"]]
        if len(free) < len(keys):
            raise RecipeError(f"변수로 쓸 유닛이 {len(keys) - len(free)}개 모자랍니다. sites 나 그 spawn 을 줄이거나, 장식 건물에서 Unused 가 붙은 것을 빼세요.")
        return dict(zip(keys, free))

    def add(self, who, when, do, keep=False):
        rows = [*do, *(["Preserve Trigger()"] if keep else [])]
        if len(when) > 16 or len(rows) > 64:
            raise RecipeError(f"트리거 한 개에 들어갈 수 있는 줄을 넘었습니다(조건 {len(when)}, 동작 {len(rows)}).")
        self.out.append(f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in when or ["Always()"]) + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def ask(self, name, how, n, who=ENEMY):
        return f'Deaths({who}, "{self.vars[name]}", {how}, {n})'

    def let(self, name, how, n, who=ENEMY):
        return f'Set Deaths({who}, "{self.vars[name]}", {how}, {n})'

    def mine(self, name, how, n):
        return self.ask(name, how, n, ME)

    def put(self, name, how, n):
        return self.let(name, how, n, ME)

    def show(self, key, **more):
        return f'Display Text Message(Always Display, "{self.p.say(key, **more)}")'

    def bring(self, unit, place, how="At least", n=1, who=ME):
        return f'Bring({who}, "{unit}", "{place}", {how}, {n})'

    def fell(self, site, yes=True):
        return f'Switch("Switch {self.p.order[site]}", {"set" if yes else "not set"})'

    def rich(self, n):
        return f"Accumulate({ME}, At least, {n}, ore)"

    def pay(self, n):
        return [f"Set Resources({ME}, Subtract, {n}, ore)"] if n else []

    def make(self, unit, n=1, place="arrive", who=ME):
        return f'Create Unit({who}, "{unit}", {n}, "{place}")'

    def drop(self, unit, n, place):
        return f'Remove Unit At Location({ME}, "{unit}", {n}, "{place}")'

    def seat(self, p):
        return self.ask(f"here{p}", "At least", 1)

    def shares(self):
        """[(몇 명 몫, 걸 조건)]. 적은 몇 명이 앉든 같은 수가 나온다. scale 을 켠 설계만 앉은 사람마다 는다."""
        return [(1, [self.seat(s)]) for s in self.p.seats] if self.p.scale else [(self.p.party, [])]

    def spawn(self, group, place, times=1, who=ENEMY):
        return [self.make(self.p.foes[k]["unit"], int(n * times), place, who) for k, n in group.items()]

    def march(self, place, who=ENEMY):
        return f'Order({who}, "Men", "{place}", "heal", patrol)'

    def unit(self, key):
        return self.p.ours[key]["unit"]

    # --- 모으기 ---

    def text(self):
        p, d = self.p, self.d
        self.opening()
        self.healing()
        self.recruits()
        self.exchange()
        if d["start"]["how"] == "pick":
            self.pick()
        if p.pools:
            self.lottery()
        if d["heroes"]:
            self.champions()
        self.ways()
        self.rewards()
        self.choices()
        self.abilities()
        self.outcome()
        self.enemy()
        self.siege()
        self.finale()
        return scmap.TRIGGER_SEP.join(self.out + ([p.more.strip()] if p.more.strip() else []))

    # --- 사람: 시작 ---

    def opening(self):
        p, d = self.p, self.d
        look = "desk" if p.levels else "hall" if d["start"]["how"] == "pick" else "arrive"
        for s in p.seats:
            who, friends = f'"Player {s}"', [q for q in p.seats if q != s]
            self.add(who, [], [self.let(f"here{s}", "Set To", 4)], True)
            self.add(who, [], [f'Set Alliance Status("Player {q}", Allied Victory)' for q in friends] + [f"Set Alliance Status({ENEMY}, Enemy)"]
                     + ([f"Set Alliance Status({AIDE}, Enemy)"] if p.trapped() else []) + [f'Run AI Script("+Vi{q - 1}")' for q in friends]
                     + [f'Center View("{look}")', f'Set Resources({ME}, Set To, {d["start"]["ore"]}, ore)', f'Set Mission Objectives("{p.say("objectives")}")',
                        "Leaderboard Computer Players(disabled)", f'Leader Board Points("{p.say("board")}", Kills)', self.show("start")])
        for tip in d["texts"].get("tips", []):
            self.add(self.people, [f"Elapsed Time(At least, {scmap.game_ticks(tip['seconds'])})"], [self.show(tip["text"])])

    # --- 사람: 회복 ---

    def healing(self):
        p, d = self.p, self.d
        mend = lambda place: [f'Modify Unit {what} Points({ME}, "Men", 100, 0, "{place}")' for what in ("Hit", "Shield")]
        if d["heal"]["home"]:
            self.add(self.people, [self.bring("Men", "heal")], mend("heal"), True)
        if p.healer:                                 # 뽑으면 사라지면서 부대 전체가 낫는다
            self.add(self.people, [self.bring(p.healer["unit"], "base")], [f'Remove Unit({ME}, "{p.healer["unit"]}")'] + mend("Anywhere"), True)
        for i in range(1, len((p.field or {}).get("at", [])) + 1):
            self.add(self.people, [self.bring("Men", f"field{i}"), f"Score({ME}, Kills, At least, {p.field['score']})"],
                     [f"Set Score({ME}, Subtract, {p.field['score']}, Kills)"] + mend(f"field{i}"), True)

    # --- 사람: 유닛 늘리기 ---

    def recruits(self):
        """따로 떨어진 생산 구역에서 뽑은 유닛은 시작 구역으로 나온다."""
        for k in (self.p.train or {}).get("units", []):
            self.add(self.people, [self.bring(self.unit(k), "base")], [f'Move Unit({ME}, "{self.unit(k)}", All, "base", "arrive")', self.show("arrived"), f'Play WAV("{DING}", 0)'], True)

    def pick(self):
        for i, (k, n, _at) in enumerate(self.p.picks()[0], 1):
            self.add(self.people, [self.bring(P.RUNNER, f"pick{i}")], [self.drop(P.RUNNER, "All", "hall"), self.make(self.unit(k), n), 'Center View("arrive")',
                                                                         self.show("picked", unit=self.p.ours[k]["name"]), f'Play WAV("{DING}", 0)'], bool(self.d["start"]["revive"]))

    def lottery(self):
        """뽑기와 합치기. 신청(req)을 받아 주사위를 굴리고, 눈에 맞는 것을 준다. 꽝도 여기서 나온다."""
        p, idle = self.p, [self.mine("req", "Exactly", 0), self.mine("cool", "Exactly", 0)]
        ids = {name: i for i, name in enumerate(p.pools, 1)}
        self.add(self.people, [self.mine("cool", "At least", 1)], [self.put("cool", "Subtract", 1)], True)
        if p.draw:
            if p.uses_ticket():
                self.add(self.people, [self.bring(p.ticket, "draw"), *idle], [self.drop(p.ticket, 1, "draw"), self.put("req", "Set To", ids["draw"])], True)
            if p.draw["price"]:                      # 서 있는 동안 5초에 한 번씩 뽑는다
                fighters = [self.unit(k) for k in p.ours]
                for unit in fighters:
                    self.add(self.people, [self.bring(unit, "draw"), *idle, self.rich(p.draw["price"])],
                             [*self.pay(p.draw["price"]), self.put("req", "Set To", ids["draw"]), self.put("cool", "Set To", 4)], True)
        for i, r in enumerate((p.merge or {}).get("rules", []), 1):
            self.fuse(i, r, ids[f"merge{i}"], idle, p.merge["price"])
        asked = self.mine("req", "At least", 1)
        self.add(self.people, [asked], [self.put("roll", "Set To", 0)] + [f'Set Switch("Switch {n}", randomize)' for n in DICE], True)
        for bit, n in enumerate(DICE):
            self.add(self.people, [asked, f'Switch("Switch {n}", set)'], [self.put("roll", "Add", 1 << bit)], True)
        for name, rows in p.pools.items():
            for what, lo, hi in rows:
                hit = [self.mine("req", "Exactly", ids[name]), self.mine("roll", "At least", lo), self.mine("roll", "At most", hi)]
                self.add(self.people, hit, [*self.outcome_of(what), self.put("req", "Set To", 0)], True)

    def outcome_of(self, what):
        p = self.p
        if what == "none":
            return [self.show("blank")]
        if what == "ticket":
            return [self.make(p.ticket), self.show("ticket"), 'Center View("arrive")']
        u = p.ours[what]
        return [self.make(u["unit"]), self.show("got", unit=u["name"], stars="★" * u["stars"], note=u["note"] or ""), 'Center View("arrive")', f'Play WAV("{DING}", 0)']

    def fuse(self, i, rule, pool, idle, price):
        """합치기 한 줄. 정한 유닛들이거나(of), 같은 별 아무나 몇 기(stars, count)."""
        p, pay = self.p, ([self.rich(price)] if price else [])
        done = [self.put("cool", "Set To", 3), self.put("req", "Set To", pool), *self.pay(price)]
        if rule.get("of"):
            self.add(self.people, [self.bring(self.unit(k), "merge", "At least", n) for k, n in rule["of"].items()] + idle + pay,
                     [self.drop(self.unit(k), n, "merge") for k, n in rule["of"].items()] + done, True)
            return
        same, n = [k for k, u in p.ours.items() if u["stars"] == rule["stars"] and k not in p.heroes], rule["count"]
        self.add(self.people, [], [self.put("pair", "Set To", 0)], True)
        for k in same:                               # 종류가 달라도 별이 같으면 함께 센다
            for c in range(1, n + 1):
                self.add(self.people, [self.bring(self.unit(k), "merge", "At least" if c == n else "Exactly", c)], [self.put("pair", "Add", c)], True)
        self.add(self.people, [self.mine("pair", "At least", n), self.mine("take", "Exactly", 0), *idle, *pay], [self.put("take", "Set To", n)], True)
        for k in same * n:
            self.add(self.people, [self.mine("take", "At least", 1), self.mine("pair", "At least", n), self.bring(self.unit(k), "merge")],
                     [self.drop(self.unit(k), 1, "merge"), self.put("take", "Subtract", 1), *self.when_last()], True)
        self.add(self.people, [self.mine("pair", "At least", n), self.mine("take", "Exactly", 0), *idle, self.mine("roll", "At least", 200)], [self.put("roll", "Set To", 0), *done], True)

    def when_last(self):
        """합칠 유닛을 거두고 있다는 표시. 다 거둔 바퀴에 주사위를 신청한다."""
        return [self.put("roll", "Set To", 200)]

    # --- 사람: 영웅 ---

    def champions(self):
        p, d = self.p, self.d
        most, room = d["hero_limit"], []
        if most:
            self.add(self.people, [], [self.put("heroes", "Set To", 0)], True)
            for k in p.heroes:
                for n in range(1, most + 1):
                    self.add(self.people, [f'Command({ME}, "{self.unit(k)}", At least, {n})'], [self.put("heroes", "Add", 1)], True)
            room = [self.mine("heroes", "At most", most - 1)]
        bought = [h for h in d["heroes"] if h["by"] == "ore"]
        for h in d["heroes"]:
            base, hero = self.unit(h["from"]), self.unit(h["unit"])
            free = [] if h["from"] in p.heroes else room      # 영웅을 바쳐 더 센 영웅으로 가는 것은 수가 안 는다
            done = [self.make(hero), self.show("hero", unit=p.ours[h["unit"]]["name"]), f'Play WAV("{DING}", 0)']
            if h["by"] == "goal":
                self.add(self.people, [self.bring(base, "exchange"), *map(self.fell, h["after"]), *free], [self.drop(base, 1, "exchange"), *done], True)
                continue
            others = sorted({self.unit(o["from"]) for o in bought} - {base})
            self.add(self.people, [self.bring(base, "hero"), *(self.bring(o, "hero", "At most", 0) for o in others), self.rich(h["price"]), *free],
                     [self.drop(base, 1, "hero"), *self.pay(h["price"]), *done], True)
        kinds = sorted({h["from"] for h in bought})
        for i, a in enumerate(kinds):                # 섞여 서 있으면 누구를 바꿀지 몰라 아무도 안 바꾼다
            for b in kinds[:i]:
                self.add(self.people, [self.bring(self.unit(a), "hero"), self.bring(self.unit(b), "hero"), self.rich(min(h["price"] for h in bought))], [self.show("mixed")], True)

    # --- 사람: 환전과 길 ---

    def rates(self):
        """[({변수: 값}, 환전 %)]. 난이도와 사람 수를 안 쓰면 한 줄이다."""
        rows = [({}, 100)]
        if self.p.levels:
            rows = [({"level": i}, r["percent"]) for i, r in enumerate(self.p.levels["rows"], 1)]
        if self.p.crowd:
            rows = [({**when, "count": i}, rate * c / 100) for when, rate in rows for i, c in enumerate(self.p.crowd["percent"], 1)]
        return rows

    def exchange(self):
        for points, ore in self.d["exchange"]:
            for when, rate in self.rates():
                self.add(self.people, [f"Score({ME}, Kills, At least, {points})", self.bring("Men", "exchange"), *(self.ask(k, "Exactly", v) for k, v in when.items())],
                         [f"Set Score({ME}, Subtract, {points}, Kills)", f"Set Resources({ME}, Add, {max(1, round(ore * rate / 100))}, ore)"], True)

    def ways(self):
        p = self.p
        for r in self.d["rooms"]:
            names = ", ".join(s["name"] for s in p.sites if s["id"] in r["lock"])
            for site in r["lock"]:
                self.add(self.people, [self.fell(site, False), self.bring("Men", f"lock-{r['id']}")],
                         [f'Move Unit({ME}, "Men", All, "lock-{r["id"]}", "back-{r["id"]}")', self.show("locked", sites=names)], True)
        for i, one in enumerate(self.d["warps"], 1):
            open_ = [self.fell(one["after"])] if one["after"] else []
            self.add(self.people, [*open_, self.bring("Men", f"warp{i}")], [f'Move Unit({ME}, "Men", All, "warp{i}", "exit{i}")', f'Center View("exit{i}")'], True)
            if open_:
                self.add(self.people, open_, [self.show("opened", warp=one["name"]), f'Minimap Ping("warp{i}")'])

    # --- 사람: 건물을 부순 보상 ---

    def give(self, reward):
        r = reward or {}
        return ([f"Set Score({ME}, Add, {r['score']}, Kills)"] if r.get("score") else []) + ([f"Set Resources({ME}, Add, {r['ore']}, ore)"] if r.get("ore") else []) \
            + ([self.make(self.p.ticket, r["tickets"])] if r.get("tickets") else []) + [self.make(self.unit(k), n) for k, n in (r.get("units") or {}).items()]

    def rewards(self):
        p = self.p
        for s in p.sites:
            prize = p.prize(s["reward"])
            later = s["pay"] == "cleared"
            self.add(self.people, [self.fell(s["id"])], [*([] if later else self.give(s["reward"])), f'Minimap Ping("site-{s["id"]}")', f'Play WAV("{DING}", 0)',
                                                          self.show("broken", site=s["name"], prize=prize)])
            if later:                                # 함정: 들어서면 알려 주고, 쏟아진 적을 다 잡아야 준다
                self.add(self.people, [self.ask(f"paid-{s['id']}", "At least", 1)], [*self.give(s["reward"]), self.show("cleared", site=s["name"], prize=prize), f'Play WAV("{DING}", 0)'])
            if not s["need"]:
                self.add(self.people, [self.fell(s["id"], False), 'Bring("Force 1", "Men", "room-%s", At least, 1)' % s["room"]], [self.show("trap", site=s["name"], prize=prize), f'Minimap Ping("site-{s["id"]}")'])
        for f in self.d["feats"]:
            foe = p.foes[f["foe"]]
            self.add(self.people, [f'Kill({ME}, "{foe["unit"]}", At least, {f["kills"]})'], [*self.give(f["reward"]), self.show("feat", foe=foe["name"], kills=f["kills"], prize=p.prize(f["reward"])), f'Play WAV("{DING}", 0)'])
        for i in range(1, len(self.d["traps"]) + 1):
            self.add(self.people, [f'Bring("Force 1", "Men", "trap{i}", At least, 1)'], [self.show("ambush"), f'Minimap Ping("trap{i}")'])
        for r in self.d["raids"]:
            if r["say"]:
                self.add(self.people, [f"Elapsed Time(At least, {scmap.game_ticks(max(1, r['seconds'] - 8))})"], [self.show(r["say"])])

    # --- 선택 항목 ---

    def choices(self):
        p, points, ore = self.p, *self.d["exchange"][0]
        if p.crowd:
            for when, rate in self.rates():
                self.add(self.people, ["Elapsed Time(At least, 12)", *(self.ask(k, "Exactly", v) for k, v in when.items())], [self.show("crowd", count=when["count"], ore=max(1, round(ore * rate / 100)))])
        if p.levels:
            rows = p.levels["rows"]
            after = "hall" if self.d["start"]["how"] == "pick" else "arrive"
            self.add(self.people, [], [self.show("choose"), 'Minimap Ping("desk")'])
            for i, r in enumerate(rows, 1):
                self.add(self.people, [self.ask("level", "Exactly", 0), self.bring(P.RUNNER, f"level{i}")], [self.let("level", "Set To", i)])
                self.add(self.people, [self.ask("level", "Exactly", i)], [self.show("chosen", level=r["name"]), f'Center View("{after}")'] + ([] if p.gift else [self.drop(P.RUNNER, "All", "desk")]))
        if p.gift:                                   # 받을 사람의 비콘에 세 바퀴 서 있어야 보낸다
            n, spots = p.gift["amount"], [f"gift{s}" for s in p.seats]
            self.add(self.people, [self.bring(P.RUNNER, at, "At most", 0) for at in spots], [self.put("dwell", "Set To", 0)], True)
            for s, at in zip(p.seats, spots):
                others = ", ".join(f'"Player {q}"' for q in p.seats if q != s)
                self.add(others, [self.bring(P.RUNNER, at)], [self.put("dwell", "Add", 1)], True)
                self.add(others, [self.bring(P.RUNNER, at), self.mine("dwell", "At least", 3), self.seat(s), self.rich(n)],
                         [self.put("dwell", "Set To", 0), *self.pay(n), f'Set Resources("Player {s}", Add, {n}, ore)', self.show("sent", to=s), f'Move Unit({ME}, "{P.RUNNER}", All, "{at}", "desk")'], True)

    def abilities(self):
        """캐릭터마다 저절로 도는 능력. 시작 구역 안에서는 쉰다."""
        for k, u in self.p.ours.items():
            s = u["skill"]
            if not s:
                continue
            ready = [self.ask(f"skill-{k}", "Exactly", 1), f'Command({ME}, "{u["unit"]}", At least, 1)']
            away, here = [self.bring(u["unit"], "home", "Exactly", 0)], f'Move Location({ME}, "{u["unit"]}", "Anywhere", "near-{k}")'
            if s["type"] == "shield":
                self.add(self.people, ready, [f'Modify Unit Shield Points({ME}, "{u["unit"]}", 100, 0, "Anywhere")'], True)
            elif s["type"] == "energy":
                self.add(self.people, ready, [f'Modify Unit Energy({ME}, "{u["unit"]}", 100, 0, "Anywhere")'], True)
            elif s["type"] == "heal":
                self.add(self.people, ready + away, [here, f'Modify Unit Hit Points({ME}, "Men", 100, 0, "near-{k}")'], True)
            else:
                self.add(self.people, ready + away + [f'Command({ME}, "{s["unit"]}", At most, {s["cap"] - s["count"]})'], [here, self.make(s["unit"], s["count"], f"near-{k}")], True)
            self.add(ENEMY, [], [self.let(f"skill-{k}", "Add", 1)], True)
            self.add(ENEMY, [self.ask(f"skill-{k}", "At least", round(s["every"] / CYCLE) + 2)], [self.let(f"skill-{k}", "Set To", 1)], True)

    # --- 이기고 지기 ---

    def outcome(self):
        """싸울 유닛도, 뽑을 돈도, 뽑기권도 없는 채로 생산 한 번이 끝날 만큼 지나면 쓰러진 것이다. 모두 쓰러지면 진다."""
        p, d = self.p, self.d
        wait = math.ceil((max([p.ours[k]["seconds"] for k in (p.train or {}).get("units", [])] or [0]) + 12) / CYCLE)
        alive = [f'Command({ME}, "{u["unit"]}", At least, 1)' for u in p.ours.values()]
        prices = [p.ours[k]["price"] for k in (p.train or {}).get("units", [])]
        alive += [self.rich(min(prices))] if prices else []
        alive += [f'Command({ME}, "{p.ticket}", At least, 1)'] if p.uses_ticket() else []
        alive += [self.mine("req", "At least", 1)] if p.pools else []
        alive += [self.bring(P.RUNNER, "hall")] if d["start"]["how"] == "pick" else []
        for one in alive:
            self.add(self.people, [one], [self.put("idle", "Set To", 0)], True)
        if d["start"]["revive"]:                     # 다시 일으켜 주면 쓰러진 것으로 세지 않는다
            again = {"given": lambda: [self.make(self.unit(k), n) for k, n in d["start"]["give"].items()], "draw": lambda: [self.make(p.ticket)], "pick": lambda: [self.make(P.RUNNER, 1, "hall"), 'Center View("hall")']}
            self.add(self.people, [self.mine("idle", "At least", 5), self.mine("lives", "At most", d["start"]["revive"] - 1), "Elapsed Time(At least, 15)"],
                     [self.put("lives", "Add", 1), self.put("idle", "Set To", 0), *again[d["start"]["how"]](), self.show("revive")], True)
        self.add(self.people, [self.mine("idle", "At most", wait)], [self.let("alive", "Set To", 4), self.put("idle", "Add", 1)], True)
        self.add(self.people, ["Elapsed Time(At least, 20)", self.ask("alive", "Exactly", 0), self.ask("done", "Exactly", 0)], [self.show("defeat"), "Defeat()"])
        self.add(self.people, [self.ask("done", "At least", 1)], [self.show("victory"), "Victory()"])

    # --- 적 ---

    def enemy(self):
        p, d = self.p, self.d
        trapped = p.trapped()
        self.add(ENEMY, [], [f'Set Alliance Status("Player {s}", Enemy)' for s in p.seats] + ([f"Set Alliance Status({AIDE}, Ally)"] if trapped else []) + [self.let("alive", "Set To", 8)])
        if trapped:
            self.add(AIDE, [], [f'Set Alliance Status("Player {s}", Enemy)' for s in p.seats] + [f"Set Alliance Status({ENEMY}, Ally)"])
        if any(p.stats[u["id"]]["cloakable"] or p.stats[u["id"]]["permanent_cloak"] for u in p.ours.values()):
            self.add(ENEMY, [], [f'Run AI Script("+Vi{s - 1}")' for s in p.seats])      # 적이 사람의 시야를 받으면 숨은 유닛도 보고 쏜다
        # 처음부터 깔려 있는 떼
        whole = [(lambda n: n - n // 2, [])] + [(lambda n: n // 2, [self.seat(s)]) for s in p.seats] if p.scale else [(lambda n: p.laid(n, p.party), [])]

        def lay(which, when):
            for part, more in whole:
                rows = [a for i in which for a in self.spawn({k: part(n) for k, n in p.hordes[i - 1]["foes"].items() if part(n)}, f"horde{i}")]
                for at in range(0, len(rows), 60):
                    self.add(ENEMY, when + more, rows[at:at + 60])
        lay(range(1, len(p.hordes) + 1), ["Elapsed Time(At least, 3)"])
        for i, r in enumerate((p.levels or {}).get("rows", []), 1):
            share = r.get("laid", 0)
            lay([k for k in range(1, len(p.hordes) + 1) if k * share // 100 > (k - 1) * share // 100], [self.ask("level", "Exactly", i)])
        for i, t in enumerate(d["traps"], 1):
            for times, more in self.shares():
                self.add(ENEMY, [f'Bring("Force 1", "Men", "trap{i}", At least, 1)', *more], self.spawn(t["foes"], f"trap{i}", times) + [self.march(f"trap{i}")])
        for i, r in enumerate(d["raids"], 1):
            for times, more in self.shares():
                self.add(ENEMY, [f"Elapsed Time(At least, {scmap.game_ticks(r['seconds'])})", *more], self.spawn(r["foes"], f"raid{i}", times) + [self.march(f"raid{i}")])
        if p.crowd:
            for s in p.seats:
                self.add(ENEMY, ["Elapsed Time(At least, 8)", self.seat(s)], [self.let("count", "Add", 1)])
        if p.levels:
            usual = next(i for i, r in enumerate(p.levels["rows"], 1) if r["name"] == p.levels["usual"])
            self.add(ENEMY, [self.ask("level", "Exactly", 0), f"Elapsed Time(At least, {scmap.game_ticks(p.levels['wait'])})"], [self.let("level", "Set To", usual)])

    def siege(self):
        """건물마다: 부서졌는지, 내보내는 적, 부순 뒤 쏟아지는 적."""
        p, room = self.p, f'Command({ENEMY}, "Men", At most, {self.p.limit()})'
        for s in p.sites:
            here, up, down = f"site-{s['id']}", self.fell(s["id"], False), self.fell(s["id"])
            self.add(ENEMY, ["Elapsed Time(At least, 5)", self.bring(s["unit"], here, "At most", 0, ENEMY)], [f'Set Switch("Switch {p.order[s["id"]]}", set)', self.let(f"fall-{s['id']}", "Set To", 1)])
            for i, w in enumerate(s["spawn"]):
                clock, when = f"spawn-{s['id']}-{i}", [up] + ([self.fell(w["after"])] if w["after"] else [])
                when += [f"Elapsed Time(At least, {scmap.game_ticks(w['first'])})"] if w["first"] else []
                if w["how"] == "inside":             # 우리가 방에 있는 동안만 나온다. 나가면 시계도 멈춘다
                    when += ['Bring("Force 1", "Men", "room-%s", At least, 1)' % s["room"], self.bring("Men", f"room-{s['room']}", "At most", w["limit"], ENEMY)]
                for times, more in self.shares():
                    self.add(ENEMY, when + [self.ask(clock, "Exactly", 0), *more, room], self.spawn(w["foes"], here, times) + [self.march(here)], True)
                self.add(ENEMY, when + [self.ask(clock, "Exactly", 0)], [self.let(clock, "Set To", max(1, round(w["every"] / CYCLE)))], True)
                self.add(ENEMY, [self.ask(clock, "At least", 1)], [self.let(clock, "Subtract", 1)], True)
            clock, end, who = f"fall-{s['id']}", self.tick(s, len(s["burst"])), AIDE if s["pay"] == "cleared" else ENEMY
            for b, group in enumerate(s["burst"]):
                for times, more in self.shares():
                    self.add(ENEMY, [down, self.ask(clock, "Exactly", self.tick(s, b)), *more], self.spawn(group, here, times, who) + [self.march(f"round-{s['id']}", who)])
            if who == AIDE:
                self.add(ENEMY, [down, self.ask(clock, "At least", end + 1), f'Command({AIDE}, "Men", At most, 0)'], [self.let(f"paid-{s['id']}", "Set To", 1)])
            self.add(ENEMY, [down, self.ask(clock, "At least", 1), self.ask(clock, "At most", end + 2)], [self.let(clock, "Add", 1)], True)

    @staticmethod
    def tick(s, b):
        return 1 + round(b * s["gap"] / CYCLE)

    def finale(self):
        p, d, end = self.p, self.d, self.d["end"]
        if end["win"] == "boss":
            b = p.boss
            unit, site = p.foes[b["foe"]]["unit"], p.sites[p.order[b["after"]] - 1]
            clock, when = f"fall-{site['id']}", self.tick(site, len(site["burst"]))
            alive = f'Command({ENEMY}, "{unit}", At least, 1)'
            self.add(ENEMY, [self.fell(site["id"]), self.ask(clock, "At least", when)], [self.make(unit, b["count"], "boss", ENEMY)])
            self.add(self.people, [alive], [self.show("boss"), 'Minimap Ping("boss")'])
            self.add(ENEMY, [self.fell(site["id"]), self.ask(clock, "At least", when + 2), f'Command({ENEMY}, "{unit}", At most, 0)'], [self.let("done", "Set To", 1)])
            if b["spawn"]:
                for times, more in self.shares():
                    self.add(ENEMY, [alive, self.ask("boss", "Exactly", 0), *more], self.spawn(b["spawn"]["foes"], "boss", times) + [self.march("boss")], True)
                self.add(ENEMY, [alive, self.ask("boss", "Exactly", 0)], [self.let("boss", "Set To", max(1, round(b["spawn"]["every"] / CYCLE)))], True)
                self.add(ENEMY, [self.ask("boss", "At least", 1)], [self.let("boss", "Subtract", 1)], True)
        elif end["win"] == "sites":
            goals = p.goals()
            for at in range(0, len(goals), 14):      # 조건이 많으면 나눠 센다
                self.add(ENEMY, list(map(self.fell, goals[at:at + 14])), [self.let("boss", "Add", 1)])
            self.add(ENEMY, [self.ask("boss", "At least", math.ceil(len(goals) / 14))], [self.let("done", "Set To", 1)])
        else:
            self.add(ENEMY, ["Elapsed Time(At least, 15)", f'Command({ENEMY}, "Any unit", At most, 0)'] + ([f'Command({AIDE}, "Any unit", At most, 0)'] if p.trapped() else []), [self.let("done", "Set To", 1)])
        for s in p.seats:
            self.add(ENEMY, [self.seat(s)], [self.let(f"here{s}", "Subtract", 1)], True)
            # 처음부터 빈 자리의 부대와 건물은 치운다. 나중에 나간 사람의 것은 그대로 둔다
            self.add(ENEMY, ["Elapsed Time(At least, 12)", "Elapsed Time(At most, 40)", self.ask(f"here{s}", "Exactly", 0)], [f'Remove Unit("Player {s}", "Any unit")'])
        self.add(ENEMY, [self.ask("alive", "At least", 1)], [self.let("alive", "Subtract", 1)], True)


def briefing(plan):
    """브리핑 화면에는 색을 넣지 않는다."""
    import re
    plain = lambda t: re.sub(r"\\x[0-9A-Fa-f]{2}|[\x01-\x08\x0b-\x1f]", "", t)
    first = next(iter(plan.ours.values()))["id"]
    return scmap.briefing_text([plan.say(t) for t in plan.d["texts"]["briefing"]], plain(plan.say("objectives")), 7000, [(plan.stats[first]["name"], 0)])
