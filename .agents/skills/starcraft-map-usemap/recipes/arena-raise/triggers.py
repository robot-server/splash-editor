"""설계 → 트리거 글. 장치를 만드는 기술만 있고 수치, 자리, 문장은 모두 설계에서 온다."""
import math
import re

import scmap
from design import FLAG, RecipeError, bare

FOE, NEUTRAL, ME = "Player 8", "Player 12", "Current Player"      # 상대(판을 돌리는 컴퓨터), 표시 유닛의 주인, 지금 도는 사람
CYCLE = 2 / 23.81                 # 하이퍼 트리거가 도는 간격(초). 두 프레임에 한 번
SETUP, PREP, GO, FIGHT, AFTER = 1, 2, 3, 4, 5       # 판의 단계
# 게임은 아무도 없는 자리(빈자리, 나간 사람, P9~P12)의 Set Deaths 를 무시한다. 판 전체의 값과 누가 있는지는 늘 P8 칸에 두고,
# 사람 칸에는 그 사람이 없으면 안 읽는 값만 둔다.
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다. 죽음 수는 플레이어마다 따로라 P8 과 사람이 같은 칸을 나눠 쓴다
SPARE = [203, 205, 206, 207, 208, 209, 210, 211, 212, 213, 190, 200, 201, 126, 127, 128, 129, 216, 217, 218, 219, 220, 221, 222, 223,
         224, 225, 226, 227, 189, 150, 148, 147, 175, 202, 105]
MINE = ("life", "wait", "told", "news", "lead", "back")     # 사람 칸. 나머지는 P8 칸
NEWS = {"prep": 1, "fight": 2, "clear": 3, "clear_again": 4}
BATCH = (64, 16, 4, 1)            # 킬 점수를 돈으로 바꿀 때 한꺼번에 세는 마릿수


class Triggers:
    def __init__(self, design, cycle=CYCLE):
        self.d, self.cycle, self.slots, self.out = design, cycle, {}, []
        used = {u[0] for u in design.extra["units"]}
        pool = [design.stats[str(i)]["name"] for i in SPARE if design.stats[str(i)]["name"] not in used]
        self.pools = {True: pool, False: list(pool)}
        self.players = [f"Player {p}" for p in design.seats]
        self.humans = ", ".join(f'"{p}"' for p in self.players)
        self.pick, self.r, self.t = design.picker["unit"], design.rules, design.texts
        self.last = len(design.foes)            # 보스의 번호는 그다음이다
        self.places = design.locations()

    # --- 낱말 ---

    def slot(self, purpose):
        if purpose not in self.slots:
            pool = self.pools[purpose in MINE or purpose.startswith(("my_", "shop"))]
            if not pool:
                raise RecipeError(f"변수로 쓸 죽음 수 칸 {len(SPARE)}개가 모자랍니다.")
            self.slots[purpose] = pool.pop(0)
        return self.slots[purpose]

    def ticks(self, seconds):
        return max(0, math.ceil(seconds / self.cycle - 1e-6))

    def is_(self, who, purpose, how, value):
        return f'Deaths("{who}", "{self.slot(purpose)}", {how}, {value})'

    def eq(self, who, purpose, value):
        return self.is_(who, purpose, "Exactly", value)

    def set_(self, who, purpose, value, how="Set To"):
        return f'Set Deaths("{who}", "{self.slot(purpose)}", {how}, {value})'

    @staticmethod
    def seat(player):
        """그 자리에 사람이 있는지 적는 P8 칸의 이름(here1 ~ here6)."""
        return "here" + player.split()[1]

    @staticmethod
    def at(who, unit, place, how="At least", n=1):
        return f'Bring("{who}", "{unit}", "{place}", {how}, {n})'

    @staticmethod
    def has(who, unit, how="At least", n=1):
        return f'Command("{who}", "{unit}", {how}, {n})'

    @staticmethod
    def ore(how, n):
        return f'Accumulate("{ME}", {how}, {n}, ore)'

    @staticmethod
    def money(who, how, n):
        return f'Set Resources("{who}", {how}, {n}, ore)'

    @staticmethod
    def shift(who, unit, start, end):
        return f'Move Unit("{who}", "{unit}", All, "{start}", "{end}")'

    def say(self, key, **extra):
        text = self.d.fill(self.t[key], **extra).replace("\n", "\\r\\n")
        return f'Display Text Message(Always Display, "{text}")'

    def add(self, owner, when, do, keep=True):
        rows = list(do) + (["Preserve Trigger()"] if keep else [])
        if len(when) > 16 or len(rows) > 64:
            raise RecipeError("트리거 하나에 들어갈 수 있는 줄(조건 16, 액션 64)을 넘었습니다.")
        self.out.append(f'Trigger({owner if owner.startswith(chr(34)) else chr(34) + owner + chr(34)}){{\nConditions:\n'
                        + "".join(f"\t{c};\n" for c in when or ["Always()"]) + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def text(self):
        self.out = []
        self._start()
        self._pay()
        self._shops()
        self._board()
        self._news()
        self._referee()
        text = scmap.TRIGGER_SEP.join(self.out + scmap.hyper_triggers(FOE))
        more = re.sub(r"@(\w+)@", self.named, self.d.extra_triggers.strip())
        return text + (scmap.TRIGGER_SEP + more if more else "")

    def named(self, m):
        """추가 트리거의 @phase@ 를 그 변수의 유닛 이름으로 바꾼다. @my_이름@ 은 사람 칸을 새로 잡는다."""
        if m[1] not in self.slots and not m[1].startswith("my_"):
            raise RecipeError(f"추가 트리거에 모르는 변수가 있습니다: @{m[1]}@. 있는 것: {', '.join(self.slots)}. 새로 만들려면 @my_이름@ 으로 적으세요.")
        return self.slot(m[1])

    # --- 사람 ---

    def _start(self):
        for me in self.players:                  # 있다는 표시는 P8 칸에 남긴다. 나가면 2초 뒤에 0 이 된다
            self.add(me, [], [self.set_(FOE, self.seat(me), self.ticks(2))])
        for me in self.players:
            others = [q for q in self.players if q != me]
            self.add(me, [], [f'Set Alliance Status("{q}", Allied Victory)' for q in others]
                     + [f'Set Alliance Status("{FOE}", Enemy)'] + [f'Run AI Script("+Vi{int(q[-1]) - 1}")' for q in others]
                     + [self.money(ME, "Set To", self.r["start_minerals"]), self.set_(ME, "life", self.r["revives"] + 1), 'Center View("yard")',
                        f'Set Mission Objectives("{self.d.fill(self.t["objectives"])}")'.replace("\n", "\\r\\n"),
                        f'Leader Board Kills("{self.d.fill(self.t["kills"])}", "Any unit")', "Leaderboard Computer Players(disabled)",
                        self.say("start")], keep=False)
        self.add(self.humans, [self.eq(FOE, "over", 1)], [self.say("victory"), "Victory()"], keep=False)
        self.add(self.humans, [self.eq(FOE, "over", 2)], [self.say("defeat"), "Defeat()"], keep=False)
        self.add(self.humans, [self.eq(FOE, "over", 3)], [self.say("timeout"), "Defeat()"], keep=False)
        self.add(self.humans, [self.is_(ME, "wait", "At least", 1)], [self.set_(ME, "wait", 1, "Subtract")])

    def _pay(self):
        """잡은 만큼 돈을 준다. 킬 점수를 깎으며 세므로 마지막에 때린 사람이 받는다. 재도전은 값이 다르다."""
        d = self.d
        for n, f in enumerate(d.foes, 1):
            for turn in (1, 2) if self.r["repeats"] else (1,):
                for k in BATCH:
                    self.add(self.humans, [self.eq(FOE, "opp", n), self.eq(FOE, "turn", turn), f'Score("{ME}", Kills, At least, {d.score(f["unit"]) * k})'],
                             [f'Set Score("{ME}", Subtract, {d.score(f["unit"]) * k}, Kills)', self.money(ME, "Add", d.pay(f, turn) * k)])

    def make(self, unit, count=1):
        """새 병사를 세운다. 자리를 먼저 비우므로 벽만 없으면 반드시 나온다."""
        return [self.shift(p, "Men", "fresh", "yard") for p in self.players] + [f'Create Unit("{ME}", "{unit}", {count}, "fresh")']

    def _shops(self):
        d, r, free = self.d, self.r, self.eq(ME, "wait", 0)
        pause, back = lambda s: self.set_(ME, "wait", self.ticks(s)), lambda place: self.shift(ME, "Men", place, "yard")

        def talk(shop, place, rows):
            """다가가면 한 번만 알린다. 여러 병사가 함께 서 있어도 글이 되풀이되지 않게 낮은 단계부터 하나씩만 보여 준다."""
            for k, (unit, say) in enumerate(rows, 1):
                self.add(self.humans, [self.at(ME, unit, place), self.is_(ME, shop, "At most", k - 1)], [self.set_(ME, shop, k), say])
            self.add(self.humans, [self.is_(ME, shop, "At least", 1), self.at(ME, "Men", place, "At most", 0)], [self.set_(ME, shop, 0)])

        # 새 병사
        on, price = self.at(ME, "Men", "recruit"), d.soldier["price"]
        talk("shop_recruit", "recruit_talk", [("Men", self.say("recruit_talk", price=price))])
        self.add(self.humans, [on, free, self.at(ME, "Men", "prep", "At least", r["cap"])], [self.say("recruit_full"), back("recruit"), pause(1)])
        self.add(self.humans, [on, free, self.ore("At least", price)],
                 [back("recruit"), self.money(ME, "Subtract", price), *self.make(d.soldier["unit"]), self.say("recruit_done"), pause(1)])
        self.add(self.humans, [on, free], [self.say("poor", price=price), back("recruit"), pause(1)])
        # 회복은 공짜다. 한 명만 밟아도 내 병사가 모두 낫는다
        self.add(self.humans, [self.at(ME, "Men", "heal"), free],
                 [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "prep")', f'Modify Unit Shield points("{ME}", "Men", 100, 0, "prep")',
                  back("heal"), self.say("heal"), pause(1)])
        # 갈래: 비콘에 한 명만 올리면 다음 단계로 바뀐다
        for i, c in enumerate(d.classes, 1):
            up, near, steps = f"up{i}", f"talk{i}", [d.soldier, *c["tiers"]]
            talk(f"shop{i}", near, [(a["unit"], self.say("class_talk", **{"class": c["name"], "from": a["name"], "to": b["name"], "price": b["price"],
                                                                         "tip": c["tip"]})) for a, b in zip(steps, steps[1:])])
            alone = [self.at(ME, "Men", up, "Exactly", 1), free]
            self.add(self.humans, [self.at(ME, "Men", up, "At least", 2), free], [self.say("one_only"), back(up), pause(1)])
            for a, b in zip(steps, steps[1:]):
                mine = [*alone, self.at(ME, a["unit"], up)]
                self.add(self.humans, [*mine, self.ore("At least", b["price"])],
                         [f'Remove Unit At Location("{ME}", "{a["unit"]}", 1, "{up}")', self.money(ME, "Subtract", b["price"]), *self.make(b["unit"]),
                          self.say("class_done", to=b["name"]), pause(1)])
                self.add(self.humans, mine, [self.say("poor", price=b["price"]), back(up), pause(1)])
            self.add(self.humans, [*alone, self.at(ME, steps[-1]["unit"], up)],
                     [self.say("class_top", **{"from": steps[-1]["name"], "fused": c["fuse"]["name"]}), back(up), pause(1)])
            self.add(self.humans, [self.at(ME, "Men", up), free], [self.say("class_other", **{"class": c["name"]}), back(up), pause(1)])
        # 합치기: 두 비콘에 같은 끝 단계 병사를 하나씩
        pairs = "\n".join(f"{c['tiers'][-1]['name']} 둘 → {c['fuse']['name']}" + (f" ({c['fuse']['price']})" if c["fuse"].get("price") else "") for c in d.classes)
        talk("shop_fuse", "fuse_talk", [("Men", self.say("fuse_talk", list=pairs))])
        for c in d.classes:
            top, new = c["tiers"][-1]["unit"], c["fuse"]
            both = [free] + [self.at(ME, u, f"fuse{n}", "Exactly", 1) for n in (1, 2) for u in ("Men", top)]
            price = new.get("price", 0)
            self.add(self.humans, both + [self.ore("At least", price)],
                     [f'Remove Unit At Location("{ME}", "{top}", 1, "fuse{n}")' for n in (1, 2)] + [self.money(ME, "Subtract", price), *self.make(new["unit"]),
                                                                                                    self.say("fuse_done", to=new["name"]), pause(1)])
            if price:
                self.add(self.humans, both, [self.say("poor", price=price), back("fuse1"), back("fuse2"), pause(1)])
        self.add(self.humans, [free, self.at(ME, "Men", "fuse1"), self.at(ME, "Men", "fuse2")], [self.say("fuse_bad"), back("fuse1"), back("fuse2"), pause(1)])

    # --- 상대 고르기 ---

    def _board(self):
        """시민이 앞에 서면 설명, 비콘을 밟으면 시작한다. 깃발은 남은 도전 횟수다."""
        d, r, ready = self.d, self.r, self.eq(FOE, "phase", PREP)
        home = self.shift(ME, self.pick, "pickroom", "pick")

        def look(code, place, when, say):
            for how, n in (("At most", code - 1), ("At least", code + 1)):
                self.add(self.humans, [ready, self.at(ME, self.pick, place), *when, self.is_(ME, "told", how, n)], [self.set_(ME, "told", code), say])

        for n, f in enumerate(d.foes, 1):
            seen, on = f"seen{n}", [ready, self.at(ME, self.pick, f"foe{n}")]
            shut = self.say("foe_closed", foe=f["name"])
            look(n, f"look{n}", [self.eq(FOE, seen, 0)], self.say("foe_new", foe=f["name"], tip=f["tip"], reward=f["reward"], bonus=f["bonus"]))
            for left in range(1, r["repeats"] + 1):
                look(n, f"look{n}", [self.eq(FOE, seen, 1), self.eq(FOE, "again", left)], self.say("foe_again", foe=f["name"], reward=d.pay(f, 2), left=left))
            look(n, f"look{n}", [self.eq(FOE, seen, 1), self.eq(FOE, "again", 0)], shut)
            look(n, f"look{n}", [self.eq(FOE, seen, 2)], shut)
            start = lambda turn: [self.set_(FOE, "opp", n), self.set_(FOE, "turn", turn), self.set_(FOE, "phase", GO)]
            self.add(self.humans, on + [self.eq(FOE, seen, 1), self.is_(FOE, "again", "At least", 1)], start(2) + [self.set_(FOE, "again", 1, "Subtract")])
            self.add(self.humans, on + [self.eq(FOE, seen, 0)], start(1))
            self.add(self.humans, on, [home])
        look(99, "boss_look", [], self.say("boss_look"))
        on = [ready, self.at(ME, self.pick, "boss")]
        self.add(self.humans, on + [self.is_(FOE, "won", "At least", self.last)], [self.set_(FOE, "opp", self.last + 1), self.set_(FOE, "phase", GO)])
        for won in range(self.last):
            self.add(self.humans, on + [self.eq(FOE, "won", won)], [self.say("boss_locked", left=self.last - won), home])
        self.add(self.humans, [self.is_(ME, "told", "At least", 1), self.at(ME, self.pick, "pick")], [self.set_(ME, "told", 0)])

    def _news(self):
        """P8 이 적어 둔 소식을 사람마다 한 번 보여 준다."""
        d, done = self.d, self.set_(ME, "news", 0)
        self.add(self.humans, [self.eq(ME, "news", NEWS["prep"])], [self.say("prep"), 'Center View("yard")', done])
        self.add(self.humans, [self.eq(ME, "lead", 1)], [self.say("leader"), 'Minimap Ping("pick")', self.set_(ME, "lead", 0)])
        for n, f in enumerate(d.foes, 1):
            here = self.eq(FOE, "opp", n)
            self.add(self.humans, [self.eq(ME, "news", NEWS["fight"]), here], [self.say("fight", foe=f["name"]), 'Center View("ring")', done])
            self.add(self.humans, [self.eq(ME, "news", NEWS["clear"]), here], [self.say("clear", foe=f["name"], bonus=f["bonus"]), done])
            self.add(self.humans, [self.eq(ME, "news", NEWS["clear_again"]), here], [self.say("clear_again", foe=f["name"]), done])
        self.add(self.humans, [self.eq(ME, "news", NEWS["fight"])], [self.say("boss_fight"), 'Center View("ring")', done])
        self.add(self.humans, [self.eq(FOE, "won", self.last), self.eq(FOE, "phase", PREP)], [self.say("boss_open")], keep=False)

    # --- 판을 돌리는 P8 ---

    def _referee(self):
        d, r, foe, everyone, last = self.d, self.r, FOE, self.players, self.last
        phase, begun = lambda n: self.eq(foe, "phase", n), "Elapsed Time(At least, 3)"
        here = lambda p: self.is_(foe, self.seat(p), "At least", 1)
        self.add(foe, [], [f'Set Alliance Status("{q}", Enemy)' for q in everyone] + [self.set_(foe, "again", r["repeats"])], keep=False)
        # 지금 있는 사람을 센다. 나간 사람의 것은 치운다(중립으로 남은 병사도)
        self.add(foe, [self.is_(foe, "gap", "At least", 1)], [self.set_(foe, "gap", 1, "Subtract")])
        self.add(foe, [], [self.set_(foe, "heads", 0)])
        for p in everyone:
            self.add(foe, [here(p)], [self.set_(foe, "heads", 1, "Add"), self.set_(foe, self.seat(p), 1, "Subtract")])
            self.add(foe, [begun, self.eq(foe, self.seat(p), 0)], [f'Remove Unit("{p}", "Any unit")'])
        self.add(foe, [], [f'Remove Unit At Location("{NEUTRAL}", "Men", All, "{place}")' for place in ("arena", "yard")])
        self.add(foe, [begun, phase(0), self.is_(foe, "heads", "At least", 1)], [self.set_(foe, "phase", SETUP), self.set_(foe, "first", 1)], keep=False)

        # 1 준비실로 돌아온다. 다 잃은 사람은 정해진 횟수만큼 첫 병사를 다시 받는다
        for p in everyone:
            make = lambda n: [self.shift(q, "Men", "fresh", "yard") for q in everyone] + [f'Create Unit("{p}", "{d.soldier["unit"]}", {n}, "fresh")',
                                                                                         self.set_(p, "life", 1, "Subtract")]
            none = [phase(SETUP), here(p), self.has(p, "Men", "At most", 0)]
            self.add(foe, [phase(SETUP), here(p)], [self.shift(p, "Men", "arena", "yard"), self.set_(p, "news", NEWS["prep"]), self.set_(p, "told", 0)])
            self.add(foe, none + [self.eq(foe, "first", 1)], make(r["start_soldiers"]))
            self.add(foe, none + [self.eq(foe, "first", 0), self.is_(p, "life", "At least", 1), self.has(p, "Men", "At most", 0)],
                     make(1) + [self.set_(p, "back", 1)])
        self.add(foe, [phase(SETUP)], [self.set_(foe, "phase", PREP), self.set_(foe, "opp", 0), self.set_(foe, "first", 0),
                                       f'Set Countdown Timer(Set To, {r["prep_time"]})'])
        for left in range(r["revives"]):
            self.add(self.humans, [self.eq(ME, "back", 1), self.eq(ME, "life", left)], [self.say("revive", left=left), self.set_(ME, "back", 0)])
        self.add(self.humans, [phase(PREP), self.has(ME, "Men", "At most", 0), self.eq(ME, "life", 0)], [self.say("out")], keep=False)
        self.add(foe, [phase(PREP), self.eq(foe, "won", last)], [self.money(p, "Add", r["boss_bonus"]) for p in everyone], keep=False)

        for p in everyone:                       # 자리가 없어 못 돌아온 병사가 있으면 마저 데려온다
            self.add(foe, [phase(PREP), self.at(p, "Men", "arena")], [self.shift(p, "Men", "arena", "yard")])

        # 2 가장 앞자리에 있는 사람이 시민을 받는다. 그 사람이 나가면 다음 사람이 받는다
        for i, p in enumerate(everyone):
            self.add(foe, [phase(PREP), here(p), self.has(p, self.pick, "At most", 0)] + [self.eq(foe, self.seat(q), 0) for q in everyone[:i]],
                     [f'Create Unit("{p}", "{self.pick}", 1, "pick")', self.set_(p, "lead", 1)])
        late = [phase(PREP), "Countdown Timer(At most, 0)"]
        if r["prep_time"]:                       # 시간이 다 되면 안 깬 상대 가운데 맨 앞의 것과 싸운다
            for n in range(1, last + 2):
                self.add(foe, late + [self.is_(foe, f"seen{k}", "At least", 1) for k in range(1, n)] + ([self.eq(foe, f"seen{n}", 0)] if n <= last else []),
                         [self.set_(foe, "opp", n), self.set_(foe, "turn", 1), self.set_(foe, "phase", GO)] + [self.set_(p, "lead", 2) for p in everyone])
            self.add(self.humans, [self.eq(ME, "lead", 2)], [self.say("auto"), self.set_(ME, "lead", 0)])

        # 3 모두 투기장으로 옮긴다
        boss, plain_foe = self.eq(foe, "opp", last + 1), self.is_(foe, "opp", "At most", last)
        go = [f'Remove Unit("{p}", "{self.pick}")' for p in everyone] + [f'Set Score("{p}", Set To, 0, Kills)' for p in everyone] \
            + [self.set_(p, "news", NEWS["fight"]) for p in everyone] + [self.set_(foe, "gap", self.ticks(r["ready"])), self.set_(foe, "nudge", 0)]
        for n in range(1, last + 1):
            self.add(foe, [phase(GO), self.eq(foe, "opp", n)], [f'Remove Unit At Location("{NEUTRAL}", "{FLAG}", 1, "look{n}")'])
        self.add(foe, [phase(GO), plain_foe], go + [f'Set Countdown Timer(Set To, {r["time"]})', self.set_(foe, "phase", FIGHT)])
        self.add(foe, [phase(GO), boss], go + [f'Set Countdown Timer(Set To, {r["boss_time"]})', self.set_(foe, "bosses", 1), self.set_(foe, "phase", FIGHT)])
        for i, p in enumerate(everyone, 1):      # 한 번에 못 옮긴 병사가 있으면 자리가 날 때마다 마저 옮긴다
            self.add(foe, [phase(FIGHT), self.at(p, "Men", "prep")], [self.shift(p, "Men", "prep", f"stand{i}")])

        # 4 상대가 문마다 나눠 계속 나온다. 사람마다 자기 몫만큼 나온다
        gates, wave = range(1, len(d.places["gates"]) + 1), [phase(FIGHT), self.eq(foe, "gap", 0)]
        for n, f in enumerate(d.foes, 1):
            for p in everyone:
                self.add(foe, wave + [self.eq(foe, "opp", n), here(p)],
                         [f'Create Unit("{foe}", "{f["unit"]}", {k}, "gate{g}")' for g, k in zip(gates, self.d.split(f["count"])) if k])
            for heads in d.seats:
                if d.hp_part("foe_hp", heads) < 100:
                    self.add(foe, wave + [self.eq(foe, "opp", n), self.eq(foe, "heads", heads)],
                             [f'Modify Unit Hit Points("{foe}", "{f["unit"]}", {d.hp_part("foe_hp", heads)}, 0, "gate{g}")' for g in gates])
        march = lambda places: [f'Order("{foe}", "Men", "{place}", "ring", attack)' for place in places]
        self.add(foe, wave + [plain_foe], march(f"gate{g}" for g in gates))
        for n, f in enumerate(d.foes, 1):
            self.add(foe, wave + [self.eq(foe, "opp", n)], [self.set_(foe, "gap", self.ticks(f["gap"]))])
        come = wave + [boss, self.eq(foe, "bosses", 1)]
        spots = [(b["unit"], f"bossgate{i}") for i, b in enumerate(d.bosses, 1)]
        for heads in d.seats:
            self.add(foe, come + [self.eq(foe, "heads", heads)], [f'Create Unit("{foe}", "{unit}", {r["boss_sets"][heads - 1]}, "{place}")' for unit, place in spots])
        for heads in d.seats:
            if d.hp_part("boss_hp", heads) < 100:
                self.add(foe, come + [self.eq(foe, "heads", heads)],
                         [f'Modify Unit {what}("{foe}", "{unit}", {d.hp_part("boss_hp", heads)}, 0, "{place}")' for unit, place in spots
                          for what in ("Hit Points", "Shield points")])
        self.add(foe, come, march(place for _u, place in spots) + [self.set_(foe, "bosses", 2)])
        self.add(foe, [phase(FIGHT)], [self.set_(foe, "nudge", 1, "Add")])       # 멈춰 선 상대가 없게 가끔 모두 다시 보낸다
        self.add(foe, [phase(FIGHT), self.is_(foe, "nudge", "At least", self.ticks(6))], [self.set_(foe, "nudge", 0), *march(["arena"])])

        # 5 다 쓰러지면 지고, 시간까지 버티면 이긴다
        fighting = [phase(FIGHT), self.eq(foe, "over", 0)]
        self.add(foe, fighting + [self.is_(foe, "heads", "At least", 1)] + [self.has(p, "Men", "At most", 0) for p in everyone], [self.set_(foe, "over", 2)])
        fighting = fighting + ["Countdown Timer(At most, 0)"]
        for n, f in enumerate(d.foes, 1):
            rest = [self.set_(foe, "phase", AFTER), self.set_(foe, "gap", self.ticks(2))]
            self.add(foe, fighting + [self.eq(foe, "opp", n), self.eq(foe, "turn", 1)],
                     rest + [self.set_(foe, f"seen{n}", 1), self.set_(foe, "won", 1, "Add")] + [self.money(p, "Add", f["bonus"]) for p in everyone]
                     + [self.set_(p, "news", NEWS["clear"]) for p in everyone])
            self.add(foe, fighting + [self.eq(foe, "opp", n), self.eq(foe, "turn", 2)],
                     rest + [self.set_(foe, f"seen{n}", 2)] + [self.set_(p, "news", NEWS["clear_again"]) for p in everyone])
        self.add(foe, [phase(AFTER)], [f'Kill Unit At Location("{foe}", "Any unit", All, "arena")'])
        self.add(foe, [phase(AFTER), self.eq(foe, "gap", 0)], [self.set_(foe, "phase", SETUP)])
        self.add(foe, [phase(FIGHT), self.eq(foe, "over", 0), boss, self.eq(foe, "bosses", 2)] + [self.has(foe, b["unit"], "At most", 0) for b in d.bosses],
                 [self.set_(foe, "over", 1)])
        self.add(foe, fighting + [boss], [self.set_(foe, "over", 3)])

    def briefing(self):
        lines = [bare(self.d.fill(x)).replace("\n", "\\r\\n") for x in self.t["briefing"]]
        return scmap.briefing_text(lines, bare(self.d.fill(self.t["objectives"])).replace("\n", "\\r\\n"), 7000,
                                   [(self.d.soldier["unit"], 0), (self.d.bosses[0]["unit"], 3)])
