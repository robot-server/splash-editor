"""놀이의 규칙을 트리거로 바꾼다. 규칙마다 함수 하나이고, 설계에 없는 규칙은 트리거를 하나도 내지 않는다.

값은 두 곳에 적는다: 사람마다의 값은 그 사람 칸에, 판 전체의 값은 야생(P8) 칸에. 칸이 다르므로 같은 유닛 번호를 함께 써도 된다.
빈자리, 나간 사람, P9~P12 의 죽음 수는 게임이 바꿔 주지 않는다. 남의 칸에 적을 때는 그 사람이 있는지 먼저 본다(here).
"""
from __future__ import annotations

import moves
import recipe
import scmap
from recipe import (BEAT, ENDING, FAMILIES, LARVA, LOOPS, ME, SPLIT, SPLITTING, WILD,
                    body, esc, family, fill, find_unit, forms, trig)


class Rules:
    def __init__(self, design: dict, stats: dict, slots):
        self.d, self.stats, self.slots, self.out = design, stats, slots, []
        self.theme, self.names, self.fixed = design["theme"], recipe.names_of(design), recipe.text_values(design)
        self.seats, self.lines, self.cell = design["seats"], design["lines"], design["cell"]
        self.people, self.folk = [f"Player {i}" for i in range(1, self.seats + 1)], self.theme["forces"]["people"]
        self.known = forms(design)
        self.unit = {k: body(stats, f) for k, f in recipe.creatures(design).items()}
        self.first = body(stats, self.cell)
        slots.avoid |= recipe.spoken(design)
        self.messenger, self.keys = recipe.messenger(design), recipe.button_units(design)
        self.homes, self.button = recipe.births(design), design["grow"]["how"] == "button"
        self.versus, self.goal = design["sides"] == "versus", design["goal"]
        self.alone = design["sides"] != "together"     # 목표를 이룬 그 사람만 이긴다
        self.bosses = design.get("bosses", [])

    # --- 글을 짧게 쓰는 도구 ---
    def add(self, who, ask, do, keep=True):
        self.out.append(trig(who, ask, do, keep))

    def var(self, name, how, n, who=ME):
        return f'Deaths("{who}", "{self.slots.at(who, name)}", {how}, {n})'

    def put(self, name, how, n, who=ME):
        return f'Set Deaths("{who}", "{self.slots.at(who, name)}", {how}, {n})'

    def world(self, name, how, n):
        return self.var(name, how, n, WILD)

    def mark(self, name, how, n):
        return self.put(name, how, n, WILD)

    def say(self, text, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(text, **{**self.fixed, **kw}))}")'

    @staticmethod
    def have(what, how="At least", n=1, who=ME):
        return f'Command("{who}", "{what}", {how}, {n})'

    @staticmethod
    def bring(what, where, how="At least", n=1, who=ME):
        return f'Bring("{who}", "{what}", "{where}", {how}, {n})'

    @staticmethod
    def food(n):
        return f'Accumulate("{ME}", At least, {n}, ore)'

    @staticmethod
    def ore(how, n):
        return f'Set Resources("{ME}", {how}, {n}, ore)'

    @staticmethod
    def make(what, n, where, who=ME):
        return f'Create Unit("{who}", "{what}", {n}, "{where}")'

    @staticmethod
    def gone(what, n="All", where="Anywhere"):
        return f'Remove Unit At Location("{ME}", "{what}", {n}, "{where}")'

    @staticmethod
    def follow(what, spot="birth"):
        return f'Move Location("{ME}", "{what}", "Anywhere", "{spot}")'

    def here(self, j):
        return self.world(f"here {j}", "At least", 1)

    def when(self, at):
        """wild[].from 같은 때를 P8 이 보는 조건으로."""
        if at == "start":
            return []
        return [self.world(f"stage {at['stage']}", "At least", 1)] if "stage" in at else \
            [f"Elapsed Time(At least, {scmap.game_ticks(at['seconds'])})"]

    def by_count(self, *rows_):
        """(지금 있는 사람 수의 조건, 그때의 수들) 목록. 수가 같은 사람 수끼리는 묶는다. 죽어서 기다리는 사람도 세고, 나간 사람은 안 센다."""
        rows = [[recipe.row_count(self.d, r, k) for r in rows_] for k in range(1, self.seats + 1)]
        out, first = [], 1
        for k in range(1, self.seats + 1):
            if k == self.seats or rows[k] != rows[k - 1]:
                ask = [self.world("present", "At least", first)] * (first > 1) + [self.world("present", "At most", k)] * (k < self.seats)
                out.append((ask, rows[k - 1]))
                first = k + 1
        return out

    # --- 전체 ---
    def text(self) -> str:
        self.seating()
        self.choosing()
        self.hinting()
        self.eating()
        self.cloning()
        self.first_growth()
        (self.buttons if self.button else self.altars)()
        self.places()
        self.dying()
        self.people_end()
        # 여기부터 P8. 사람 차례가 모두 돈 다음에 돈다
        self.out += moves.triggers(self.d, self.stats)         # 야생을 만드는 트리거보다 먼저 돌아야 한다
        self.clockwork()
        for p in self.d["prey"]:
            self.prey(p)
        self.wild()
        for b in self.bosses:
            self.guarding(b)
            self.waking(b)
        self.judging()
        return scmap.TRIGGER_SEP.join(self.out + scmap.hyper_triggers(WILD))

    # --- 사람 ---
    def seating(self):
        for i, p in enumerate(self.people, 1):
            goal = f'Set Mission Objectives("{esc(fill(self.theme["objectives"], **self.fixed))}")'
            start = ['Center View("choose 1")', self.say(self.theme["choose"], zones=", ".join(
                self.theme["zone_names"][z["id"]] for z in self.homes))] if len(self.homes) > 1 else []
            stand = {"rivals": "Ally", "together": "Allied Victory", "versus": "Enemy"}[self.d["sides"]]
            self.add(p, ["Always()"], [f'Set Alliance Status("{q}", {stand})' for q in self.people if q != p]
                     + [f'Set Alliance Status("{WILD}", Enemy)', self.mark("humans", "Add", 1), self.ore("Set To", 0), goal, *start], keep=False)
            self.add(p, ["Always()"], [self.mark(f"here {i}", "Set To", 2), self.mark("present", "Add", 1)])      # P8 이 바퀴마다 줄인다. 나가면 0 이 된다
        self.add(self.people, ["Always()"], [self.put("served", "Set To", 0), self.put("wait", "Subtract", 1), self.gone(LARVA),
                                             *([f'Order("{ME}", "{recipe.EYE}", "Anywhere", "nest", move)'] if recipe.eye(self.d) else [])])

    def choosing(self):
        """태어날 곳. 모두 고를 때까지 기다렸다가 함께 태어난다. 한 곳뿐이면 바로 태어난다."""
        many, limit = len(self.homes) > 1, self.d.get("choose_seconds")
        if many:
            if limit:
                self.add(self.people, [f"Elapsed Time(At least, {scmap.game_ticks(limit)})", self.var("home", "Exactly", 0)],
                         [f'Move Unit("{ME}", "{self.messenger}", All, "Anywhere", "choose 1")'])
            for i, p in enumerate(self.people, 1):
                for k in range(1, len(self.homes) + 1):
                    self.add(p, [self.bring(self.messenger, f"choose {k}"), self.var("home", "Exactly", 0)],
                             [self.put("home", "Set To", k), f'Move Unit("{ME}", "{self.messenger}", All, "Anywhere", "messenger {i}")'])
            self.add(self.people, [self.var("home", "Exactly", 0)], [self.mark("waiting", "Set To", 3)])      # P8 이 바퀴마다 줄인다
        for i, p in enumerate(self.people, 1):
            for k, z in enumerate(self.homes, 1):
                spot = f"{z['id']} birth {(i - 1) % len(z['births']) + 1}"
                self.add(p, ([self.var("home", "Exactly", k), self.world("waiting", "Exactly", 0), "Elapsed Time(At least, 1)"] if many else [])
                         + [self.var("line", "Exactly", 0)],
                         [self.put("line", "Set To", z["line"]), self.put("home", "Set To", k), self.put("age", "Set To", 0),
                          self.make(self.first, 1, spot), self.ore("Set To", self.cell["start_food"]), f'Center View("{spot}")',
                          f'Move Unit("{ME}", "{self.messenger}", All, "Anywhere", "messenger {i}")',
                          self.say(self.theme["picked"], zone=self.theme["zone_names"][z["id"]],
                                   line=self.names[self.lines[z["line"] - 1]["stages"][0]["id"]])], keep=False)
        self.add(self.people, [self.var("line", "At least", 1)], [self.put("age", "Add", 1)])

    def hinting(self):
        hints = list(self.theme["hints"])
        if opt := moves.option(self.d):
            hints.append({"when": "born", "at": 46, "text": opt["how"]})
        for h in hints:
            born = h["when"] == "born"
            ping = [f'Minimap Ping("{h["ping"]}")'] if h.get("ping") else []
            self.add(self.people, [self.var("line", "At least", 1), self.var("age", "At least", h["at"] * LOOPS),
                                   self.var("grown", "Exactly", 0 if born else 1)], [self.say(h["text"]), *ping], keep=False)

    def eating(self):
        """상대의 죽음 수와 내 킬 점수를 함께 보고 누가 무엇을 잡았는지 안다. 점수가 큰 것부터 본다."""
        foe = "Foes" if self.versus else WILD          # 서로 적이면 남의 동물도 먹이다
        meals = {body(self.stats, p): (p["food"], None) for p in self.d["prey"]}
        for k, f in recipe.creatures(self.d).items():
            if self.versus and k in self.known or any(r["form"] == k for r in self.d["wild"]):
                meals[self.unit[k]] = (f["food"], k if k in self.known else None)
        self.meals = meals
        score = lambda u: find_unit(self.stats, u)["destroy_score"]
        for u, (food, form) in sorted(meals.items(), key=lambda kv: -score(kv[0])):
            ate = [f'Deaths("{foe}", "{u}", At least, 1)', f'Score("{ME}", Kills, At least, {score(u)})']
            took = [f'Set Deaths("{foe}", "{u}", Subtract, 1)', f'Set Score("{ME}", Subtract, {score(u)}, Kills)',
                    self.ore("Add", food), f'Set Score("{ME}", Add, {food}, Custom)', self.mark("eaten", "Add", food)]
            if form and not self.known[form]["stage"]:  # 처음 모습일 때 마지막으로 먹은 새끼가 갈래를 정한다. 다 자란 것은 갈래를 안 바꾼다
                k = self.known[form]["line"]
                self.add(self.people, ate + [self.var("grown", "Exactly", 0)],
                         took + [self.put("line", "Set To", k),
                                 self.say(self.theme["last_meal"], name=self.names[self.lines[k - 1]["stages"][0]["id"]], food=food)])
            self.add(self.people, ate, took)
        # 임자를 못 찾은 점수와 죽음 수는 함께 비운다. 남으면 나중에 남의 먹이를 가로챈다
        self.add(self.people, [self.world("beat", "Exactly", 1)], [f'Set Score("{ME}", Set To, 0, Kills)'])

    def cloning(self):
        c = self.cell
        if c["clone_how"] == "morph":                  # 러커로 다 변하면 지우고 처음 모습 둘을 놓는다
            self.add(self.people, [self.have(SPLIT)],
                     [self.follow(SPLIT), self.gone(SPLIT, 1, "birth"), self.make(self.first, 2, "birth"), self.put("births", "Add", 1)])
            return
        spot = "grow clone" if c["clone_how"] == "beacon" else "birth"
        self.add(self.people, [self.bring(self.first, spot) if spot != "birth" else self.have(self.first), self.food(c["clone_food"]),
                               self.var("grown", "Exactly", 0), self.var("births", "At most", c["clones"] - 1), self.var("wait", "Exactly", 0)],
                 [self.ore("Subtract", c["clone_food"]), *([self.follow(self.first)] if spot == "birth" else []),
                  self.make(self.first, 1, spot), self.put("births", "Add", 1), self.put("wait", "Set To", round(c["clone_seconds"] * LOOPS))])

    def gifts(self, line):
        out = ["Protoss Pylon"]
        if self.button:
            out += ["Protoss Stargate", "Protoss Fleet Beacon", "Protoss Arbiter Tribunal"]
        if self.d.get("upgrades"):
            out.append(FAMILIES[family(self.stats, line["stages"][0])])
        placed = {u for u, *_ in recipe.lab_units(self.d, self.stats)}
        return [u for u in out if u in placed]

    def first_growth(self):
        """정한 만큼 늘리면 모두 합쳐져 마지막으로 먹은 동물의 새끼가 되고, 건물을 받는다."""
        for i, p in enumerate(self.people, 1):
            for k, line in enumerate(self.lines, 1):
                pup = line["stages"][0]["id"]
                old = [self.first] + ([SPLITTING, SPLIT] if self.cell["clone_how"] == "morph" else [])
                self.add(p, [self.var("births", "At least", self.cell["clones"]), self.var("grown", "Exactly", 0),
                             self.var("line", "Exactly", k), self.have(self.first)],
                         [self.follow(self.first), *map(self.gone, old), self.make(self.unit[pup], 1, "birth"), self.put("grown", "Set To", 1),
                          self.mark("stage 1", "Set To", 1), self.put("age", "Set To", 0), self.put("wait", "Set To", LOOPS)]
                         + [f'Give Units to Player("{WILD}", "{ME}", "{g}", All, "lab {i}")' for g in self.gifts(line)]
                         + ['Center View("birth")', self.say(self.theme["evolved_first"] + moves.said(self.d, pup), name=self.names[pup])], keep=False)

    def next_forms(self):
        """(지금 단계, 다음 단계의 갈래, 지금 모습, 다음 모습)"""
        for s in range(recipe.steps(self.d)):
            for line in self.lines:
                if s + 1 < len(line["stages"]):
                    yield s, line, line["stages"][s]["id"], line["stages"][s + 1]["id"]

    def buttons(self):
        """버튼으로 나온 유닛이 신호다. 할 일을 찾으면 지우고 하고, 못 찾으면 값을 돌려준다."""
        free, done = self.var("served", "Exactly", 0), self.put("served", "Set To", 1)
        for s, _line, a, b in self.next_forms():
            button = recipe.evolve_button(self.d, s)
            self.add(self.people, [free, self.have(button), self.have(self.unit[a])],
                     [self.follow(self.unit[a]), self.gone(self.unit[a], 1, "birth"), self.gone(button, 1), self.make(self.unit[b], 1, "birth"),
                      done, self.mark(f"stage {s + 2}", "Set To", 1),
                      self.say(self.theme["evolved"] + moves.said(self.d, b), name=self.names[b])])
        for button, price in dict((recipe.evolve_button(self.d, s), recipe.evolve_price(self.d, s)) for s in range(recipe.steps(self.d))).items():
            self.add(self.people, [free, self.have(button)],
                     [self.gone(button, 1), self.ore("Add", price), done, self.say(self.theme["no_evolve"])])
        breed = self.keys["breed"]
        for f in self.known.values():
            pup = self.lines[f["line"] - 1]["stages"][0]["id"]
            self.add(self.people, [free, self.have(breed), self.var("line", "Exactly", f["line"]), self.have(self.unit[f["id"]])],
                     [self.follow(self.unit[f["id"]]), self.gone(breed, 1), self.make(self.unit[pup], 1, "birth"), done,
                      self.say(self.theme["bred"], name=self.names[pup])])
        for k, line in enumerate(self.lines, 1):       # 동물이 하나도 없어도 새끼는 칠 수 있다. 먹이만 있으면 혼자서도 다시 일어선다
            pup = line["stages"][0]["id"]
            for ask, spot in self.homeward():
                self.add(self.people, [free, self.have(breed), self.var("line", "Exactly", k), *ask],
                         [self.gone(breed, 1), self.make(self.unit[pup], 1, spot), done, f'Center View("{spot}")',
                          self.say(self.theme["bred"], name=self.names[pup])])
        if not recipe.fused(self.d):
            return
        fuse = self.keys["fuse"]
        for k, line in enumerate(self.lines, 1):
            back = [self.gone(fuse, 1), self.ore("Add", self.d["prices"]["fuse"]), done]
            if not line.get("fuse"):
                self.add(self.people, [free, self.have(fuse), self.var("line", "Exactly", k)], back + [self.say(self.theme["cannot_fuse"])])
                continue
            steps, hero = self.parts(line), line["fuse"]["id"]
            self.add(self.people, [free, self.have(fuse)] + [self.have(u, "At least", n) for u, n in steps],
                     [self.follow(steps[-1][0])] + [self.gone(u, n) for u, n in steps]
                     + [self.gone(fuse, 1), self.make(self.unit[hero], 1, "birth"), done,
                        self.say(self.theme["fused"] + moves.said(self.d, hero), name=self.names[hero])])
            self.add(self.people, [free, self.have(fuse), self.var("line", "Exactly", k)],
                     back + [self.say(self.theme["no_fuse"], needs=recipe.needs_text(self.d, line))])

    def homeward(self):
        """되살아나는 자리마다 (그 사람을 가리는 조건, 로케이션)."""
        where = self.d.get("revive", {}).get("where", "home")
        if where == "spring":
            return [([], "spring 1")]
        homes = self.homes if where == "home" else self.homes[:1]
        return [([self.var("home", "Exactly", k)] if where == "home" else [], f"{z['id']} birth 1") for k, z in enumerate(homes, 1)]

    def parts(self, line):
        return [(self.unit[s["id"]], n) for s, n in zip(line["stages"], line["fuse"]["needs"]) if n]

    def altars(self):
        """발판에 올라간 동물이 그 자리에서 바뀐다. 한 번 하고 나면 잠깐 쉰다(wait)."""
        prices, rest = self.d["prices"], self.put("wait", "Set To", 2 * LOOPS)
        ready = [self.var("wait", "Exactly", 0), self.var("grown", "Exactly", 1)]
        for s, _line, a, b in self.next_forms():
            at, price = f"grow evolve {s + 1}", recipe.evolve_price(self.d, s)
            self.add(self.people, [self.bring(self.unit[a], at), self.food(price), *ready],
                     [self.ore("Subtract", price), self.gone(self.unit[a], 1, at), self.make(self.unit[b], 1, at), rest,
                      self.mark(f"stage {s + 2}", "Set To", 1), self.say(self.theme["evolved"] + moves.said(self.d, b), name=self.names[b])])
        for f in self.known.values():
            pup = self.lines[f["line"] - 1]["stages"][0]["id"]
            self.add(self.people, [self.bring(self.unit[f["id"]], "grow breed"), self.food(prices["breed"]), self.var("line", "Exactly", f["line"]), *ready],
                     [self.ore("Subtract", prices["breed"]), self.make(self.unit[pup], 1, "grow breed"), rest,
                      self.say(self.theme["bred"], name=self.names[pup])])
        for k, line in enumerate(self.lines, 1) if recipe.fused(self.d) else ():
            long = self.put("wait", "Set To", 6 * LOOPS)
            asked = [self.bring("Men", "grow fuse"), self.var("line", "Exactly", k), *ready]
            if not line.get("fuse"):
                self.add(self.people, asked, [long, self.say(self.theme["cannot_fuse"])])
                continue
            steps, hero = self.parts(line), line["fuse"]["id"]
            self.add(self.people, [self.bring(steps[-1][0], "grow fuse"), self.food(prices["fuse"]), *ready]
                     + [self.have(u, "At least", n) for u, n in steps],
                     [self.ore("Subtract", prices["fuse"]), self.gone(steps[-1][0], steps[-1][1])] + [self.gone(u, n) for u, n in steps[:-1]]
                     + [self.make(self.unit[hero], 1, "grow fuse"), rest, self.say(self.theme["fused"] + moves.said(self.d, hero), name=self.names[hero])])
            self.add(self.people, asked, [long, self.say(self.theme["no_fuse"], needs=recipe.needs_text(self.d, line))])

    def places(self):
        if self.d.get("gate"):
            for a, b, note, key in (("gate in", "island", "island", "gate_in"), ("gate out", "gate back", "gate back", "gate_out")):
                self.add(self.people, [self.bring("Men", a)], [f'Move Unit("{ME}", "Men", All, "{a}", "{b}")', f'Center View("{b}")'])
                self.add(self.people, [self.bring("Men", note)], [self.say(self.theme[key])], keep=False)
        if self.d.get("healer"):                       # 날아다니는 것을 따라다니는 자리에서 늘 회복한다
            self.add(self.people, ["Always()"], [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "healer")'])
            self.add(self.people, [self.bring("Men", "healer")], [self.say(self.theme["spring"])], keep=False)
        ours = {self.unit[k] for k in self.known}
        for who, units in ((self.people, ours), (WILD, {recipe.body(self.stats, f) for p, f in recipe.roles(self.d) if p != "cell"})):
            for u in sorted(units & set(recipe.unit_facts.AMMO)):      # 스캐럽과 인터셉터는 늘 채워 준다
                self.add(who, ["Always()"], [f'Modify Unit Hanger Count("{ME}", "{u}", 8, 0, "Anywhere")'])
        if hidden := recipe.cloaked(self.d, self.stats):      # 숨은 동물이 있으면 서로 시야를 나눠 때릴 수 있게 한다
            self.add(self.people, ["Always()"], ['Run AI Script("+Vi7")'])
            for i, p in enumerate(self.people):
                for u in hidden:
                    self.out.append(trig(WILD, [self.bring(u, "Anywhere", who=p)], [f'Run AI Script("+Vi{i}")']))
        cost = self.d.get("spring_price")
        for k in range(1, len(self.d.get("springs", [])) + 1):
            self.add(self.people, [self.bring("Men", f"spring {k}"), self.var("sprung", "Exactly", 0)],
                     [self.say(self.theme["spring"]), self.put("sprung", "Set To", 1)])
            if cost:
                self.add(self.people, [self.bring("Men", f"spring {k}"), self.food(cost), self.var("wait", "Exactly", 0)],
                         [self.ore("Subtract", cost), self.put("wait", "Set To", 10 * LOOPS),
                          f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "spring {k}")'])

    def dying(self):
        """전멸과 부활. Command 의 At least 는 다 만들어진 유닛만 센다. 나뉘는 중인 알은 At most 0 이 아닌 것으로만 알 수 있어서,
        살아 있다고 먼저 적고 알도 러커도 없을 때 지운다."""
        people, var, put = self.people, self.var, self.put
        # 아직 안 나온 것이 있으면 죽은 것이 아니다: 나뉘는 알, 만드는 중인 새끼
        eggs = (SPLITTING, SPLIT) * (self.cell["clone_how"] == "morph") + ((self.keys["breed"],) if self.button else ())
        self.add(people, ["Always()"], [put("alive", "Set To", 1 if eggs else 0)])
        if eggs:
            self.add(people, [self.have(u, "At most", 0) for u in eggs], [put("alive", "Set To", 0)])
            self.add(people, [var("alive", "Exactly", 1)], [put("empty", "Set To", 0)])
        for u in [self.first, *(self.unit[k] for k in self.known)]:
            self.add(people, [self.have(u)], [put("alive", "Set To", 1), put("empty", "Set To", 0)])
        if self.button:                                # 새끼 칠 먹이가 있으면 아직 진 것이 아니다
            self.add(people, [var("grown", "Exactly", 1), self.food(self.d["prices"]["breed"])], [put("alive", "Set To", 1), put("empty", "Set To", 0)])
        self.add(people, [var("line", "At least", 1), var("alive", "Exactly", 0)], [put("empty", "Add", 1)])
        self.add(people, [var("empty", "At least", LOOPS)], [put("dead", "Set To", 1)])
        self.add(people, [var("dead", "Exactly", 0)], [self.mark("living", "Set To", 3), self.mark("crowd", "Add", 1)])
        how = self.d.get("revive")
        if not how:
            return
        price, lives = how.get("price"), how.get("lives", 0)
        if lives:                                      # 되살아날 횟수가 남았으면 아직 진 것이 아니다
            self.add(people, [var("dead", "Exactly", 1), var("used", "At most", lives - 1)], [self.mark("living", "Set To", 3), self.mark("crowd", "Add", 1)])
            self.add(people, [var("dead", "Exactly", 1), var("used", "At most", lives - 1), var("empty", "At least", 5 * LOOPS), var("back", "Exactly", 0)],
                     [put("used", "Add", 1), put("back", "Set To", 1)])
        spent = [var("used", "At least", lives)] if lives else []
        if price:
            self.add(people, [var("empty", "Exactly", 2 * LOOPS), var("dead", "Exactly", 1), self.world("humans", "At least", 2), *spent],
                     [self.say(self.theme["dead"])])
            for j, q in enumerate(people, 1):
                others = [p for p in people if p != q]
                gone = [self.here(j), var("dead", "Exactly", 1, q)] + ([var("used", "At least", lives, q)] if lives else [])
                if others:
                    self.add(others, gone + [var("empty", "Exactly", 2 * LOOPS, q), var("dead", "Exactly", 0)],
                             [self.say(self.theme["dead_ask"], seat=j), f'Minimap Ping("revive {j}")'])
                for p in others:                       # 값을 내면 심부름꾼은 제자리로 돌아간다. 서 있으면 다음에 저절로 내게 된다
                    self.add(p, [self.bring(self.messenger, f"revive {j}"), *gone, var("back", "Exactly", 0, q), self.food(price)],
                             [self.ore("Subtract", price), put("back", "Set To", 1, q),
                              f'Move Unit("{ME}", "{self.messenger}", All, "revive {j}", "messenger {people.index(p) + 1}")'])
        for ask, spot in self.homeward():
            back, fresh = [var("back", "Exactly", 1), *ask], [put("back", "Set To", 0), put("dead", "Set To", 0), put("empty", "Set To", 0)]
            seen = [f'Center View("{spot}")', self.say(self.theme["revived"])]
            self.add(people, back + [var("grown", "Exactly", 0)], [self.make(self.first, 1, spot), self.ore("Add", self.cell["start_food"])] + fresh + seen)
            if self.button and price:                  # 다 자란 사람에게는 먹이를 건네준다. 새끼 치기를 누르면 다시 시작한다
                self.add(people, back + [var("grown", "Exactly", 1)], [self.ore("Add", price), *fresh, self.say(self.theme["gift"])])
                continue
            for k, line in enumerate(self.lines, 1):
                self.add(people, back + [var("grown", "Exactly", 1), var("line", "Exactly", k)],
                         [self.make(self.unit[line["stages"][0]["id"]], 1, spot)] + fresh + seen)

    def people_end(self):
        """이기면 함께 이길 사람 모두에게 한 바퀴에 준다."""
        over = self.world("ending", "At least", ENDING)
        ends = lambda who, ask, text, end: (self.add(who, ask, [self.say(text)], keep=False), self.add(who, ask + [over], [end], keep=False))
        ends(self.people, [self.world("state", "Exactly", 1)], self.theme["win"], "Victory()")
        ends(self.people, [self.world("state", "Exactly", 2)], self.theme["lost"], "Defeat()")
        if not self.alone:
            if self.goal["kind"] == "apex":
                self.apexes(self.people, 1)
            return
        kind = self.goal["kind"]                       # 이룬 그 사람만 이긴다. 10 + 자리 번호가 이긴 사람이다
        done = {"food": lambda: [f'Score("{ME}", Custom, At least, {self.goal["food"]})'],
                "boss": lambda: self.all_bosses(),
                "apex": lambda: None}[kind]()
        for i, p in enumerate(self.people, 1):
            if kind == "boss":                         # 마지막 주인을 잡은 사람. 방금 죽은 주인은 P8 이 아직 "gone" 을 안 적었다
                for b in self.bosses:
                    self.add(p, [self.world("state", "Exactly", 0), *done, self.world(f"{b['id']} gone", "Exactly", 0),
                                 f'Kill("{ME}", "{body(self.stats, b)}", At least, 1)'], [self.mark("state", "Set To", 10 + i)], keep=False)
            elif done:
                self.add(p, [self.world("state", "Exactly", 0), *done], [self.mark("state", "Set To", 10 + i)], keep=False)
            else:
                self.apexes(p, 10 + i)
        for i, p in enumerate(self.people, 1):
            mine = [self.world("state", "Exactly", 10 + i)]
            ends(p, mine, self.theme["win"], "Victory()")
            if others := [q for q in self.people if q != p]:
                ends(others, mine, fill(self.theme["beaten"], **self.fixed, seat=i), "Defeat()")
        if not self.versus:
            return
        alone = [self.world("state", "Exactly", 3)]    # 혼자 살아남았다
        ends(self.people, alone + [self.var("dead", "Exactly", 0)], self.theme["win"], "Victory()")
        ends(self.people, alone + [self.var("dead", "Exactly", 1)], self.theme["lost"], "Defeat()")

    def apexes(self, who, state):
        """갈래의 마지막 모습을 정한 수만큼 갖췄다."""
        for line in self.lines:
            top = line.get("fuse") or line["stages"][-1]
            self.add(who, [self.world("state", "Exactly", 0), self.have(self.unit[top["id"]], "At least", self.goal["apex"])],
                     [self.mark("state", "Set To", state)])

    def all_bosses(self):
        return [f'Deaths("{WILD}", "{body(self.stats, b)}", At least, 1)' for b in self.bosses]

    # --- P8 ---
    def clockwork(self):
        board = {"eaten": 'Leader Board Points("{}", Custom)', "food": 'Leader Board Resources("{}", ore)'}.get(self.d["board"])
        clock = self.goal["seconds"] if self.goal["kind"] == "survive" else self.d.get("limit")
        once = [f"Set Countdown Timer(Set To, {scmap.game_ticks(clock)})"] if clock else []
        once += ["Leaderboard Computer Players(disable)", board.format(esc(self.theme["board"]))] if board else []
        if once:
            self.add(WILD, ["Always()"], once, keep=False)
        self.add(WILD, ["Always()"], [self.mark(f"here {i}", "Subtract", 1) for i in range(1, self.seats + 1)])
        self.add(WILD, ["Always()"], [self.mark("beat", "Add", 1), self.mark("roam", "Add", 1), self.mark("waiting", "Subtract", 1)])
        self.add(WILD, [self.world("beat", "At least", BEAT)], [self.mark("beat", "Set To", 0)])
        if self.d.get("springs") and not self.d.get("spring_price"):
            self.add(WILD, [self.world("beat", "Exactly", 0)], [f'Modify Unit Hit Points("{self.folk}", "Men", 100, 0, "spring {k}")'
                                                                 for k in range(1, len(self.d["springs"]) + 1)])
        for who in [WILD] + ([self.folk] if self.versus else []):
            self.add(WILD, [self.world("beat", "Exactly", 1)], [f'Set Deaths("{who}", "{u}", Set To, 0)' for u in self.meals])
        for k, z in enumerate(self.d["zones"], 1):     # 가끔 다시 돌아다니게 한다
            self.add(WILD, [self.world("roam", "Exactly", k * LOOPS)], [f'Run AI Script At Location("JYDg", "{z["id"]}")'])
        walkers = [(f"{b['id']} spot", body(self.stats, b), [self.world(f"{b['id']} awake", "Exactly", 0)] if b.get("wakes") else [])
                   for b in self.bosses if not b.get("stays")]
        walkers += [("healer", recipe.trigger_name(self.d["healer"]["unit"]), [])] if self.d.get("healer") else []
        for spot, u, ask in walkers:                   # 회복하는 것과 주인도 돌아다닌다. 자리는 바퀴마다 따라 옮긴다
            self.add(WILD, ["Always()"], [f'Move Location("{WILD}", "{u}", "Anywhere", "{spot}")'])
            self.add(WILD, [self.world("roam", "Exactly", 29 * LOOPS), *ask], [f'Run AI Script At Location("JYDg", "{spot}")'])
        self.add(WILD, [self.world("roam", "At least", 30 * LOOPS)], [self.mark("roam", "Set To", 0)])

    def prey(self, p):
        """정한 수까지 자리를 돌아가며 하나씩 채운다."""
        gid, u, spots = p["id"], body(self.stats, p), p["spots"]
        self.add(WILD, ["Always()"], [self.mark(f"{gid} clock", "Add", 1)])
        self.add(WILD, ["Elapsed Time(At most, 6)"], [self.mark(f"{gid} clock", "Set To", round(p["every"] * LOOPS))])
        for ask, (most,) in self.by_count(p):
            self.add(WILD, ask + [self.world(f"{gid} clock", "At least", max(1, round(p["every"] * LOOPS * p["count"] / most))),
                                  self.have(u, "At most", most - 1, WILD)], [self.mark(f"{gid} clock", "Set To", 0), self.mark(f"{gid} go", "Set To", 1)])
        for k in range(len(spots)):
            self.add(WILD, [self.world(f"{gid} go", "Exactly", 1), self.world(f"{gid} spot", "Exactly", k)],
                     [self.make(u, 1, f"{gid} {k + 1}", WILD), self.mark(f"{gid} go", "Set To", 0), self.mark(f"{gid} spot", "Set To", (k + 1) % len(spots))])

    def tell(self, ask, key, where):
        """때가 되면 모두에게 한 번 알린다."""
        self.add(self.people, ask, [self.say(self.theme["events"][key]), f'Minimap Ping("{where}")'], keep=False)

    def wild(self):
        """굴 한쪽에 사람이 있으면 다음 굴에서 나온다. 모든 굴에서 함께 나오게 할 수도 있다."""
        zones = {z["id"]: z for z in self.d["zones"]}
        for row in self.d["wild"]:
            rid, u, zone, pack = recipe.wild_id(row), self.unit[row["form"]], row["zone"], row.get("pack", 1)
            when = row.get("from", "start")
            gate, dens = self.when(when), [f"{zone} den {k}" for k in range(1, len(zones[zone]["dens"]) + 1)]
            if row.get("say"):
                self.tell(gate, row["say"], dens[0])
            if row.get("yields"):                      # 누가 그 동물이 되면 야생에서는 더 안 나온다
                gate = gate + [self.bring(u, "Anywhere", "Exactly", 0, self.folk)]
            at_once = pack * (len(dens) if row.get("all_dens") else 1)
            kin = [r for r in self.d["wild"] if r["form"] == row["form"]]
            for ask, (most, *all_) in self.by_count(row, *kin):
                total = sum(all_)
                room = max(1, min(at_once, most))
                here = ask + gate + [self.bring(u, zone, "At most", most - room, WILD), self.have(u, "At most", total - room, WILD),   # 구역 밖으로 끌려 나간 것도 센다
                                     self.world(f"{rid} clock", "At least", max(1, round(row["every"] * LOOPS)))]
                done = [self.mark(f"{rid} clock", "Set To", 0), f'Run AI Script At Location("JYDg", "{zone}")']
                if row.get("all_dens"):
                    self.add(WILD, here, [self.make(u, pack, den, WILD) for den in dens] + done)
                    continue
                for k, den in enumerate(dens):
                    busy = [self.bring("Men", x, who=self.folk) for x in dens[:k]]
                    clear = [self.bring("Men", den, "Exactly", 0, self.folk)] if k + 1 < len(dens) else []
                    self.add(WILD, here + busy + clear, [self.make(u, min(pack, most), den, WILD)] + done)
            self.add(WILD, ["Always()"], [self.mark(f"{rid} clock", "Add", 1)])
            if when == "start":                        # 시작할 때는 기다리지 않고 채운다
                self.add(WILD, ["Elapsed Time(At most, 12)"], [self.mark(f"{rid} clock", "Set To", round(row["every"] * LOOPS))])

    def guarding(self, b):
        """가득 찼을 때의 부하를 미리 놓아 두고, 시작할 때 사람이 적으면 그만큼 없앤다."""
        g, last = b.get("guards", {}), None
        for n in range(self.seats, 0, -1) if "solo" in g else ():
            keep = recipe.guard_count(self.d, g, n)
            if last is not None and keep < last:
                self.add(WILD, [self.world("present", "At most", n), "Elapsed Time(At least, 2)", "Elapsed Time(At most, 8)"],
                         [f'Remove Unit At Location("{WILD}", "{body(self.stats, g)}", All, "{g["id"]} {k}")' for k in range(keep + 1, last + 1)], keep=False)
            last = keep

    def waking(self, b):
        """주인이 일어나 정한 구역을 차례로 친다."""
        if not (w := b.get("wakes")):
            return
        u, name, every = body(self.stats, b), b["id"], w["every"] * LOOPS
        self.tell(self.when(w["from"]), w["say"], w["route"][0])
        self.add(WILD, self.when(w["from"]), [self.mark(f"{name} awake", "Set To", 1), self.mark(f"{name} clock", "Set To", every)]
                 + ([f'Move Unit("{WILD}", "{u}", All, "Anywhere", "gate back")'] if self.d.get("gate") else []), keep=False)
        self.add(WILD, [self.world(f"{name} awake", "Exactly", 1)], [self.mark(f"{name} clock", "Add", 1)])
        for k, zone in enumerate(w["route"]):
            self.add(WILD, [self.world(f"{name} clock", "At least", every), self.world(f"{name} turn", "Exactly", k)],
                     [f'Order("{WILD}", "{x}", "Anywhere", "{zone}", attack)' for x in [u] + [body(self.stats, b["guards"])] * ("guards" in b)]
                     + [self.mark(f"{name} clock", "Set To", 0),
                      self.mark(f"{name} turn", "Set To", (k + 1) % len(w["route"]))])

    def judging(self):
        on, kind = self.world("state", "Exactly", 0), self.goal["kind"]
        half, clock = None, None
        if not self.alone and kind in ("boss", "food"):
            won = self.all_bosses() if kind == "boss" else [self.world("eaten", "At least", self.goal["food"])]
            self.add(WILD, [on, *won], [self.mark("state", "Set To", 1)])
        if self.alone and kind == "boss":
            for b in self.bosses:
                self.add(WILD, [f'Deaths("{WILD}", "{body(self.stats, b)}", At least, 1)'], [self.mark(f"{b['id']} gone", "Set To", 1)], keep=False)
            self.add(WILD, [on, *self.all_bosses()], [self.mark("ownerless", "Add", 1)])      # 잡은 사람이 바로 나가 임자가 없으면 모두 이긴다
            self.add(WILD, [on, self.world("ownerless", "At least", 2 * LOOPS)], [self.mark("state", "Set To", 1)])
        if kind == "food":
            half = [self.world("eaten", "At least", self.goal["food"] // 2)] if not self.alone else [f'Score("{ME}", Custom, At least, {self.goal["food"] // 2})']
        if kind == "survive" or self.d.get("limit"):
            clock = scmap.game_ticks(self.goal["seconds"] if kind == "survive" else self.d["limit"])
            self.add(WILD, [on, "Countdown Timer(At most, 0)", "Elapsed Time(At least, 5)"], [self.mark("state", "Set To", 1 if kind == "survive" else 2)])
            half = half or ["Elapsed Time(At least, 5)", f"Countdown Timer(At most, {clock // 2})"]
        if half:
            self.add(self.people, half, [self.say(self.theme["half"])], keep=False)
        self.add(WILD, [on, self.world("living", "Exactly", 0), "Elapsed Time(At least, 5)"], [self.mark("state", "Set To", 2)])
        if self.versus:                                # 둘 넘게 시작해 하나만 남으면 그 사람이 이긴다
            self.add(WILD, [on, self.world("humans", "At least", 2), self.world("crowd", "Exactly", 1), "Elapsed Time(At least, 5)"], [self.mark("state", "Set To", 3)])
        self.add(WILD, ["Always()"], [self.mark("living", "Subtract", 1), self.mark("crowd", "Set To", 0), self.mark("present", "Set To", 0)])
        self.add(WILD, [self.world("state", "At least", 1)], [self.mark("ending", "Add", 1)])


def triggers(design: dict, stats: dict, slots) -> str:
    return Rules(design, stats, slots).text()
