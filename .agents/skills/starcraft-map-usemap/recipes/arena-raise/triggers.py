"""설계 → 트리거 글. 장치를 만드는 기술만 있고 수치, 자리, 문장은 모두 설계에서 온다."""
import math
import re

import scmap
import unit_facts as facts
from design import FLAG, WORKERS, RecipeError, bare

FOE, NEUTRAL, ME = "Player 8", "Player 12", "Current Player"      # 상대(판을 돌리는 컴퓨터), 표시 유닛의 주인, 지금 도는 사람
CYCLE = 2 / 23.81                 # 하이퍼 트리거가 도는 간격(초). 두 프레임에 한 번
SETUP, PREP, GO, FIGHT, AFTER = 1, 2, 3, 4, 5       # 판의 단계
# 게임은 아무도 없는 자리(빈자리, 나간 사람, P9~P12)의 Set Deaths 를 무시한다. 판 전체의 값과 누가 있는지는 늘 P8 칸에 두고,
# 사람 칸에는 그 사람이 없으면 안 읽는 값만 둔다.
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다. 죽음 수는 플레이어마다 따로라 P8 과 사람이 같은 칸을 나눠 쓴다
SPARE = [203, 205, 206, 207, 208, 209, 210, 211, 212, 213, 190, 200, 201, 126, 127, 128, 129, 216, 217, 218, 219, 220, 221, 222, 223,
         224, 225, 226, 227, 189, 150, 148, 147, 175, 202, 105, *range(106, 126), *range(130, 145), 146, 151, 152, 154, 155, 156, 158, 159, *range(160, 175)]
MINE = ("life", "wait", "told", "news", "lead", "back", "healed", "saving")     # 사람 칸. 나머지는 P8 칸
NEWS = {"prep": 1, "fight": 2, "clear": 3, "clear_again": 4, "retry": 5, "boss_next": 6}
WON, LOST, LATE, LATE_FOE = 1, 2, 3, 4       # over 의 값: 이김, 모두 쓰러짐, 보스 시간이 끝남, 다 잡기 시간이 끝남
BATCH = (64, 16, 4, 1)            # 킬 점수를 돈으로 바꿀 때 한꺼번에 세는 마릿수


class Triggers:
    def __init__(self, design, cycle=CYCLE):
        self.d, self.cycle, self.slots, self.out = design, cycle, {}, []
        used = {design.stats[str(u[0])]["name"] for u in design.units()}
        pool = [name for name in (design.stats[str(i)]["name"] for i in SPARE) if name not in used and name not in design.extra_triggers]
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
        """그 자리에 사람이 있는지 적는 P8 칸의 이름(here1 ~ here7)."""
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
        if not self.t.get(key, "").strip():
            return None
        text = self.d.fill(self.t[key], **extra).replace("\n", "\\r\\n")
        return f'Display Text Message(Always Display, "{text}")'

    def add(self, owner, when, do, keep=True):
        rows = [a for a in do if a] + (["Preserve Trigger()"] if keep else [])      # 비워 둔 글은 안 띄운다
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
                     + [self.money(ME, "Set To", self.r["start_minerals"]), self.set_(ME, "life", self.r["revives"]), 'Center View("yard")',
                        f'Set Mission Objectives("{self.d.fill(self.t["objectives"])}")'.replace("\n", "\\r\\n"),
                        f'Leader Board Kills("{self.d.fill(self.t["kills"])}", "Any unit")', "Leaderboard Computer Players(disabled)",
                        self.say("start")], keep=False)
        if any(self.d.hidden(r["unit"]) for r in self.d.theirs()):        # 숨은 상대가 보이게 상대의 시야를 받는다
            self.add(self.humans, [], [f'Run AI Script("+Vi{int(FOE[-1]) - 1}")'], keep=False)
        for unit in dict.fromkeys(r["unit"] for r in self.d.ours() if r["unit"] in facts.AMMO):      # 탄을 쏘는 병사는 저절로 채운다
            self.add(self.humans, [self.has(ME, unit)], [f'Modify Unit Hanger Count("{ME}", "{unit}", 8, 0, "{place}")' for place in ("prep", "arena")])
        for code, key in ((WON, "victory"), (LOST, "defeat"), (LATE, "timeout"), (LATE_FOE, "late")):
            if key in ("victory", "defeat") or code == LATE and self.d.bosses and self.r["boss_time"] or code == LATE_FOE and self.t.get("late"):
                self.add(self.humans, [self.eq(FOE, "over", code)], [self.say(key), "Victory()" if code == WON else "Defeat()"], keep=False)
        self.add(self.humans, [self.is_(ME, "wait", "At least", 1)], [self.set_(ME, "wait", 1, "Subtract")])

    def _pay(self):
        """잡은 만큼 돈을 준다. 막타(last_hit)면 킬 점수를 깎으며 세어 때린 사람에게, 똑같이(even)면 죽은 상대를 세어 있는 사람끼리 나눈다."""
        d, even = self.d, self.r["share"] == "even"
        if even:                                 # 잡은 값을 한데 모아 지금 있는 사람 수로 나눈다. 나머지는 다음에 얹힌다
            for heads in d.seats:
                for k in (1024, 256, *BATCH):
                    self.add(FOE, [self.eq(FOE, "heads", heads), self.is_(FOE, "pot", "At least", heads * k)],
                             [self.set_(FOE, "pot", heads * k, "Subtract")] + [self.money(p, "Add", k) for p in self.players])
        for n in range(len(d.foes)):
            for turn in range(1, d.turns() + 1):
                now = [self.eq(FOE, "opp", n + 1), self.eq(FOE, "turn", turn)]
                for k in BATCH:
                    if not even:
                        self.add(self.humans, now + [f'Score("{ME}", Kills, At least, {d.step(n) * k})'],
                                 [f'Set Score("{ME}", Subtract, {d.step(n) * k}, Kills)', self.money(ME, "Add", d.rate(n, turn) * k)])
                        continue
                    for row in {w["row"]["unit"]: w["row"] for w in d.waves(n)}.values():
                        self.add(FOE, now + [f'Deaths("{FOE}", "{row["unit"]}", At least, {k})'],
                                 [f'Set Deaths("{FOE}", "{row["unit"]}", Subtract, {k})', self.set_(FOE, "pot", d.pay(n, turn, row) * k, "Add")])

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

        # 병사 사기
        for place, row, price in d.recruits():
            on = self.at(ME, "Men", place)
            talk("shop_" + place, place + "_talk", [("Men", self.say("recruit_talk", soldier=row["name"]))])
            self.add(self.humans, [on, free, self.at(ME, "Men", "prep", "At least", r["cap"])], [self.say("recruit_full"), back(place), pause(1)])
            if d.winged():                       # 나는 병사를 준비실 밖에 세워 두고 더 사지 못하게 가진 수도 센다(고르는 시민 몫 하나를 뺀다)
                self.add(self.humans, [on, free, self.has(ME, "Men", "At least", r["cap"] + 1)], [self.say("recruit_full"), back(place), pause(1)])
            self.add(self.humans, [on, free, self.ore("At least", price)],
                     [back(place), self.money(ME, "Subtract", price), *self.make(row["unit"]), self.say("recruit_done", soldier=row["name"]), pause(1)])
        # 회복. 원본처럼 비콘에 올린 한 명만 낫는다(heal 이 all 이면 내 병사 모두). 공짜면 기다리지 않아 줄지어 올라가도 하나씩 바로 낫는다
        on, price, where = [self.at(ME, "Men", "heal"), free], r["heal_price"], "heal" if r["heal"] == "one" else "prep"
        mend = [f'Modify Unit {what}("{ME}", "Men", 100, 0, "{where}")' for what in ("Hit Points", "Shield points")]
        self.add(self.humans, [self.is_(ME, "healed", "At least", 1)], [self.set_(ME, "healed", 1, "Subtract")])
        if r["heal"] == "one":
            self.add(self.humans, [self.at(ME, "Men", "heal", "At least", 2), free], [self.say("one_only"), back("heal"), pause(1)])
        if self.t.get("heal", "").strip():       # 글은 3초에 한 번만 띄운다
            self.add(self.humans, on + [self.eq(ME, "healed", 0)] + ([self.ore("At least", price)] if price else []), [self.say("heal"), self.set_(ME, "healed", self.ticks(3))])
        self.add(self.humans, on + ([self.ore("At least", price)] if price else []),
                 ([self.money(ME, "Subtract", price)] if price else []) + mend + [back("heal")] + ([pause(1)] if price or r["heal"] == "all" else []))
        # 갈래: 비콘에 한 명만 올리면 다음 단계로 바뀐다
        for i, c in enumerate(d.classes, 1):
            up, near, steps = f"up{i}", f"talk{i}", [d.soldier, *c["tiers"]]
            talk(f"shop{i}", near, [(a["unit"], self.say("class_talk", **{"class": c["name"], "from": a["name"], "to": b["name"],
                                                                         "tip": c["tip"]})) for a, b in zip(steps, steps[1:])])
            alone = [self.at(ME, "Men", up, "Exactly", 1), free]
            self.add(self.humans, [self.at(ME, "Men", up, "At least", 2), free], [self.say("one_only"), back(up), pause(1)])
            for a, b in zip(steps, steps[1:]):
                mine = [*alone, self.at(ME, a["unit"], up)]
                self.add(self.humans, [*mine, self.ore("At least", b["price"])],
                         [f'Remove Unit At Location("{ME}", "{a["unit"]}", 1, "{up}")', self.money(ME, "Subtract", b["price"]), *self.make(b["unit"]),
                          self.say("class_done", to=b["name"]), pause(1)])
            self.add(self.humans, [*alone, self.at(ME, steps[-1]["unit"], up)],
                     [self.say("class_top", **{"from": steps[-1]["name"], "fused": d.fuses(c)[0]["name"]}) if c.get("fuse") else self.say("class_end", **{"from": steps[-1]["name"]}),
                      back(up), pause(1)])
            self.add(self.humans, [self.at(ME, "Men", up), free] + [self.at(ME, k["unit"], up, "At most", 0) for k in steps], [self.say("class_other", **{"class": c["name"]}), back(up), pause(1)])
        # 합치기: 두 비콘에 같은 병사를 하나씩. 끝 단계 둘이 첫 합친 병사가 되고, 그것 둘이 다음 것이 된다
        if not d.fusing():
            return
        def line(c):
            steps = [c["tiers"][-1], *d.fuses(c)]
            return " → ".join([f"{steps[0]['name']} 둘"] + [b["name"] + (" 둘" if i < len(steps) - 2 else "") for i, b in enumerate(steps[1:])])
        talk("shop_fuse", "fuse_talk", [("Men", self.say("fuse_talk", list="\n".join(map(line, d.fusing()))))])
        both = lambda unit: [free] + [self.at(ME, u, f"fuse{n}", "Exactly", 1) for n in (1, 2) for u in ("Men", unit)]
        gone = lambda unit: [f'Remove Unit At Location("{ME}", "{unit}", 1, "fuse{n}")' for n in (1, 2)]
        saving = any(f.get("price") for c in d.fusing() for f in d.fuses(c))       # 돈이 모자라 기다리는 둘을 "다른 병사" 로 보고 돌려보내지 않게 표시한다
        if saving:
            self.add(self.humans, [], [self.set_(ME, "saving", 0)])
        for c in d.fusing():
            for old, new in zip([c["tiers"][-1], *d.fuses(c)], d.fuses(c)):
                price = new.get("price", 0)
                self.add(self.humans, both(old["unit"]) + ([self.ore("At least", price)] if price else []),
                         gone(old["unit"]) + ([self.money(ME, "Subtract", price)] if price else []) + [*self.make(new["unit"]), self.say("fuse_done", to=new["name"]), pause(1)])
                if price:
                    self.add(self.humans, both(old["unit"]), [self.set_(ME, "saving", 1)])
        for c in d.summits():                    # 세 번 합친 병사 둘: 일꾼 셋과 큰돈. 갈래마다 한 번이다
            last = d.fuses(c)[-1]["unit"]
            self.add(self.humans, both(last), gone(last) + self.make(WORKERS[0]) + [f'Create Unit("{ME}", "{w}", 1, "fresh")' for w in WORKERS[1:]]
                     + [f'Set Resources("{ME}", Add, 9999999, ore and gas)', self.say("summit"), pause(1)], keep=False)
        self.add(self.humans, [free, self.at(ME, "Men", "fuse1"), self.at(ME, "Men", "fuse2")] + ([self.eq(ME, "saving", 0)] if saving else []), [self.say("fuse_bad"), back("fuse1"), back("fuse2"), pause(1)])

    # --- 상대 고르기 ---

    def _board(self):
        """시민이 앞에 서면 설명, 비콘을 밟으면 시작한다. 깃발은 아직 못 이긴 표시다(횟수를 막았으면 남은 횟수다)."""
        d, r, ready = self.d, self.r, self.eq(FOE, "phase", PREP)
        home = self.shift(ME, self.pick, "pickroom", "pick")

        def look(code, place, when, say):
            for how, n in (("At most", code - 1), ("At least", code + 1)):
                self.add(self.humans, [ready, self.at(ME, self.pick, place), *when, self.is_(ME, "told", how, n)], [self.set_(ME, "told", code), say])

        for n, f in enumerate(d.foes, 1):
            seen, on = f"seen{n}", [ready, self.at(ME, self.pick, f"foe{n}")]
            tries, last, total = d.tries(), d.turns() - 1, r["repeats"]        # last 는 다시 싸우는 판의 갈래 수다. 막지 않으면 맨 뒤의 것이 끝없이 이어진다
            shut, clock = self.say("foe_closed", foe=f["name"]), d.clock(n - 1)
            look(n, f"look{n}", [self.eq(FOE, seen, 0)], self.say("foe_new", foe=f["name"], tip=f["tip"], reward=d.pay(n - 1), bonus=f["bonus"], time=clock))

            def won(k):
                """k 번째로 다시 싸울 차례(k 번 이겼다)."""
                return [self.is_(FOE, seen, "At least", k)] if tries is None and k == last else [self.eq(FOE, seen, k)]
            for k in range(1, last + 1):
                for left in range(1, total + 1) if total is not None else (0,):
                    look(n, f"look{n}", won(k) + ([self.eq(FOE, "again", left)] if left else []),
                         self.say("foe_again", foe=f["name"], reward=d.pay(n - 1, k + 1), time=clock, **({} if tries is None else {"left": left or tries - k})))
            if total is not None:
                look(n, f"look{n}", [self.is_(FOE, seen, "At least", 1), self.eq(FOE, "again", 0)], shut)
            if tries is not None:
                look(n, f"look{n}", [self.is_(FOE, seen, "At least", tries)], shut)
            start = lambda turn: [self.set_(FOE, "opp", n), self.set_(FOE, "turn", turn), self.set_(FOE, "phase", GO)]
            for k in range(1, last + 1):
                self.add(self.humans, on + won(k) + ([self.is_(FOE, "again", "At least", 1)] if total is not None else []),
                         start(k + 1) + ([self.set_(FOE, "again", 1, "Subtract")] if total is not None else []))
            self.add(self.humans, on + [self.eq(FOE, seen, 0)], start(1))
            if tries is not None:
                self.add(self.humans, on, [home])
        if d.bosses:
            look(99, "boss_look", [], self.say("boss_look"))
            on = [ready, self.at(ME, self.pick, "boss")]
            self.add(self.humans, on + [self.is_(FOE, "won", "At least", d.needs())], [self.set_(FOE, "opp", self.last + 1), self.set_(FOE, "phase", GO)])
            for won in range(d.needs()):
                self.add(self.humans, on + [self.eq(FOE, "won", won)], [self.say("boss_locked", left=d.needs() - won), home])
        self.add(self.humans, [self.is_(ME, "told", "At least", 1), self.at(ME, self.pick, "pick")], [self.set_(ME, "told", 0)])

    def _news(self):
        """P8 이 적어 둔 소식을 사람마다 한 번 보여 준다."""
        d, done = self.d, self.set_(ME, "news", 0)
        self.add(self.humans, [self.eq(ME, "news", NEWS["prep"])], [self.say("prep"), 'Center View("yard")', done])
        self.add(self.humans, [self.eq(ME, "lead", 1)], [self.say("leader"), 'Minimap Ping("pick")', self.set_(ME, "lead", 0)])
        for n, f in enumerate(d.foes, 1):
            here, key = self.eq(FOE, "opp", n), "fight" if d.goal(n - 1) == "hold" else "fight_clear"
            self.add(self.humans, [self.eq(ME, "news", NEWS["fight"]), here], [self.say(key, foe=f["name"], time=d.clock(n - 1)), 'Center View("ring")', done])
            self.add(self.humans, [self.eq(ME, "news", NEWS["clear"]), here], [self.say("clear", foe=f["name"], bonus=f["bonus"]), done])
            if d.turns() > 1:
                self.add(self.humans, [self.eq(ME, "news", NEWS["clear_again"]), here], [self.say("clear_again", foe=f["name"]), done])
        for left in range(self.r["retries"]):
            self.add(self.humans, [self.eq(ME, "news", NEWS["retry"]), self.eq(FOE, "retry", left)], [self.say("retry", left=left), done])
        if d.bosses:
            self.add(self.humans, [self.eq(ME, "news", NEWS["fight"])], [self.say("boss_fight"), 'Center View("ring")', done])
            self.add(self.humans, [self.is_(FOE, "won", "At least", d.needs()), self.eq(FOE, "phase", PREP)], [self.say("boss_open")], keep=False)
            if self.r["boss_order"] == "in_turn":
                for i, b in enumerate(d.bosses[1:], 1):
                    self.add(self.humans, [self.eq(ME, "news", NEWS["boss_next"]), self.eq(FOE, "bosses", 2 * i + 1)], [self.say("boss_next", boss=b["name"]), done])

    # --- 판을 돌리는 P8 ---

    def _referee(self):
        d, r, foe, everyone, last = self.d, self.r, FOE, self.players, self.last
        phase, begun = lambda n: self.eq(foe, "phase", n), "Elapsed Time(At least, 3)"
        here = lambda p: self.is_(foe, self.seat(p), "At least", 1)
        self.add(foe, [], [f'Set Alliance Status("{q}", Enemy)' for q in everyone] 
                 + ([self.set_(foe, "again", r["repeats"])] if r["repeats"] is not None else []) + [self.set_(foe, "retry", r["retries"])], keep=False)
        if any(d.hidden(r["unit"]) for r in d.ours()):       # 숨은 병사도 맞을 수 있게 사람들의 시야를 받는다
            self.add(foe, [], [f'Run AI Script("+Vi{i - 1}")' for i in d.seats], keep=False)
        for unit in dict.fromkeys(r["unit"] for r in d.theirs() if r["unit"] in facts.AMMO):
            self.add(foe, [self.has(foe, unit)], [f'Modify Unit Hanger Count("{foe}", "{unit}", 8, 0, "arena")'])
        # 지금 있는 사람을 센다. 나간 사람의 것은 치운다(중립으로 남은 병사도)
        self.add(foe, [self.is_(foe, "gap", "At least", 1)], [self.set_(foe, "gap", 1, "Subtract")])
        self.add(foe, [], [self.set_(foe, "heads", 0)])
        for p in everyone:
            self.add(foe, [here(p)], [self.set_(foe, "heads", 1, "Add"), self.set_(foe, self.seat(p), 1, "Subtract")])
            self.add(foe, [begun, self.eq(foe, self.seat(p), 0)], [f'Remove Unit("{p}", "Any unit")'])
        self.add(foe, [], [f'Remove Unit At Location("{NEUTRAL}", "Men", All, "{place}")' for place in ("arena", "yard")])
        self.add(foe, [begun, phase(0), self.is_(foe, "heads", "At least", 1)], [self.set_(foe, "phase", SETUP), self.set_(foe, "first", 1)], keep=False)

        # 1 준비실로 돌아온다. 다 잃은 사람은 정해진 횟수만큼 첫 병사를 다시 받는다. first 는 처음이나 졌다가 다시 할 때다
        for p in everyone:
            make = lambda n: [self.shift(q, "Men", "fresh", "yard") for q in everyone] + [f'Create Unit("{p}", "{d.soldier["unit"]}", {n}, "fresh")']
            none = [phase(SETUP), here(p), self.has(p, "Men", "At most", 0)]
            self.add(foe, [phase(SETUP), here(p)], [self.shift(p, "Men", "arena", "yard"), self.set_(p, "news", NEWS["prep"]), self.set_(p, "told", 0)])
            self.add(foe, none + [self.eq(foe, "first", 1)], make(r["start_soldiers"]))
            self.add(foe, none + [self.eq(foe, "first", 0), self.is_(p, "life", "At least", 1)], make(1) + [self.set_(p, "life", 1, "Subtract"), self.set_(p, "back", 1)])
        self.add(foe, [phase(SETUP)], [self.set_(foe, "phase", PREP), self.set_(foe, "opp", 0), self.set_(foe, "first", 0), self.set_(foe, "picked", 0),
                                       f'Set Countdown Timer(Set To, {r["prep_time"]})'])
        for left in range(r["revives"]):
            self.add(self.humans, [self.eq(ME, "back", 1), self.eq(ME, "life", left)], [self.say("revive", left=left), self.set_(ME, "back", 0)])
        self.add(self.humans, [phase(PREP), self.has(ME, "Men", "At most", 0), self.eq(ME, "life", 0)], [self.say("out")], keep=False)
        if d.bosses:
            self.add(foe, [phase(PREP), self.is_(foe, "won", "At least", d.needs())], [self.money(p, "Add", r["boss_bonus"]) for p in everyone], keep=False)
        for p in everyone:                       # 자리가 없어 못 돌아온 병사가 있으면 마저 데려온다
            self.add(foe, [phase(PREP), self.at(p, "Men", "arena")], [self.shift(p, "Men", "arena", "yard")])

        # 2 고르는 사람이 시민을 받는다. 그 사람이 나가면 다음 사람이 받는다
        give = lambda p: [f'Create Unit("{p}", "{self.pick}", 1, "pick")', self.set_(p, "lead", 1)]
        gone = lambda seats: [self.eq(foe, self.seat(q), 0) for q in seats]
        if r["chooser"] == "first":
            for i, p in enumerate(everyone):
                self.add(foe, [phase(PREP), here(p), self.has(p, self.pick, "At most", 0)] + gone(everyone[:i]), give(p))
        else:                                    # 돌아가며: 지난번에 고른 자리(chose) 다음부터 있는 사람을 찾는다
            for i, p in enumerate(everyone, 1):
                self.add(foe, [phase(PREP), self.eq(foe, "chose", i), self.eq(foe, "picked", 1)] + gone([p]), [self.set_(foe, "picked", 0)])
            for was in range(len(everyone) + 1):
                for k in range(1, len(everyone) + 1):
                    i = (was + k - 1) % len(everyone)
                    between = [everyone[(was + j - 1) % len(everyone)] for j in range(1, k)]
                    self.add(foe, [phase(PREP), self.eq(foe, "picked", 0), self.eq(foe, "chose", was), here(everyone[i])] + gone(between),
                             give(everyone[i]) + [self.set_(foe, "picked", 1), self.set_(foe, "chose", i + 1)])
        if r["prep_time"]:                       # 시간이 다 되면 안 깬 상대 가운데 맨 앞의 것과 싸운다. 다 깼으면 보스다
            late = [phase(PREP), "Countdown Timer(At most, 0)"]
            for n in range(1, last + 1 + bool(d.bosses)):
                self.add(foe, late + ([self.eq(foe, f"seen{n}", 0)] if n <= last else [self.is_(foe, "won", "At least", d.needs())]),
                         [self.set_(foe, "opp", n), self.set_(foe, "turn", 1), self.set_(foe, "phase", GO)] + [self.set_(p, "lead", 2) for p in everyone])
            self.add(self.humans, [self.eq(ME, "lead", 2)], [self.say("auto"), self.set_(ME, "lead", 0)])

        # 3 모두 투기장으로 옮긴다
        fights = [(n + 1, d.waves(n)) for n in range(last + bool(d.bosses))]
        most = max(len(w) for _n, w in fights)
        go = [f'Remove Unit("{p}", "{self.pick}")' for p in everyone] + [f'Set Score("{p}", Set To, 0, Kills)' for p in everyone] \
            + [self.set_(p, "news", NEWS["fight"]) for p in everyone] + [self.set_(foe, "gap", self.ticks(r["ready"])), self.set_(foe, "nudge", 0), self.set_(foe, "phase", FIGHT)]
        for n, waves in fights:
            clean = {w["row"]["unit"] for w in waves} if r["share"] == "even" else ()
            each = [self.set_(foe, f"wait{k}", self.ticks(r["ready"] + w["start"])) for k, w in enumerate(waves, 1)] \
                + [self.set_(foe, f"left{k}", waves[k - 1]["times"] if k <= len(waves) else 0) for k in range(1, most + 1)]
            self.add(foe, [phase(GO), self.eq(foe, "opp", n)], each + [f'Set Deaths("{foe}", "{u}", Set To, 0)' for u in clean]
                     + ([self.set_(foe, "bosses", 1)] if n > last else []) + [f"Set Countdown Timer(Set To, {d.clock(n - 1)})"] + go)
        for i, p in enumerate(everyone, 1):      # 한 번에 못 옮긴 병사가 있으면 자리가 날 때마다 마저 옮긴다
            for place in ["prep", *d.places_out()]:       # 나는 병사가 투기장 밖으로 나가 숨으면 도로 데려온다
                self.add(foe, [phase(FIGHT), self.at(p, "Men", place)], [self.shift(p, "Men", place, f"stand{i}")])

        # 4 상대가 나온다. 한 싸움에 네 갈래(waves)까지 따로 시간을 재며 나온다. 어느 문에서 나오는지도 저마다 정한다
        doors = range(1, len(d.places["gates"]) + 1)
        march = lambda places: [f'Order("{foe}", "Men", "{place}", "ring", attack)' for place in places]
        for k in range(1, most + 1):
            self.add(foe, [phase(FIGHT), self.is_(foe, f"wait{k}", "At least", 1)], [self.set_(foe, f"wait{k}", 1, "Subtract")])
        for n, waves in fights:
            for k, w in enumerate(waves, 1):
                come, unit = [phase(FIGHT), self.eq(foe, "opp", n), self.eq(foe, f"wait{k}", 0), self.is_(foe, f"left{k}", "At least", 1)], w["row"]["unit"]
                turns = w["gates"] == "turns"
                for g in doors if turns else (0,):
                    gates = [g] if turns else list(doors) if w["gates"] == "all" else w["gates"]
                    now = come + ([self.eq(foe, "door", g - 1)] if turns else [])
                    many = {h: d.amount(n - 1, w, h) for h in d.seats}       # 나올 때마다 지금 있는 사람을 세어 그만큼 낸다
                    for heads in d.seats if len(set(many.values())) > 1 else (0,):
                        born = [f'Create Unit("{foe}", "{unit}", {c}, "gate{at}")' for at, c in zip(gates, d.split(many[heads or 1], gates)) if c]
                        if born:
                            self.add(foe, now + ([self.eq(foe, "heads", heads)] if heads else []), born)
                    self.add(foe, now, march(f"gate{at}" for at in gates) + [self.set_(foe, f"wait{k}", self.ticks(w["gap"])), self.set_(foe, f"left{k}", 1, "Subtract")]
                             + ([self.set_(foe, "door", g % len(doors))] if turns else []))
        if d.bosses:
            self._bosses(phase, march)
        self.add(foe, [phase(FIGHT)], [self.set_(foe, "nudge", 1, "Add")])       # 멈춰 선 상대가 없게 가끔 모두 다시 보낸다
        self.add(foe, [phase(FIGHT), self.is_(foe, "nudge", "At least", self.ticks(6))], [self.set_(foe, "nudge", 0), *march(["arena"])])

        # 5 다 쓰러지거나 시간 안에 못 잡으면 진다(retries 가 남았으면 준비실로 돌아간다). 시간까지 버티거나 정한 수를 다 잡으면 이긴다
        fighting, done = [phase(FIGHT), self.eq(foe, "over", 0)], "Countdown Timer(At most, 0)"
        after = [self.set_(foe, "phase", AFTER), self.set_(foe, "gap", self.ticks(2))]
        def lose(when, code):
            if r["retries"]:
                self.add(foe, fighting + when + [self.is_(foe, "retry", "At least", 1)],
                         after + [self.set_(foe, "retry", 1, "Subtract"), self.set_(foe, "first", 1)] + [self.set_(p, "news", NEWS["retry"]) for p in everyone])
            self.add(foe, fighting + when, [self.set_(foe, "over", code)])
        lose([self.is_(foe, "heads", "At least", 1)] + [self.has(p, "Men", "At most", 0) for p in everyone], LOST)
        for n, waves in fights[:last]:
            f, now = d.foes[n - 1], fighting + [self.eq(foe, "opp", n)]
            drop, seen = [f'Remove Unit At Location("{NEUTRAL}", "{FLAG}", 1, "look{n}")'], [self.set_(foe, f"seen{n}", 1, "Add")]
            empty = [self.eq(foe, f"left{k}", 0) for k in range(1, len(waves) + 1)] + [self.has(foe, "Men", "At most", 0)]
            for how in ([done], empty) if d.goal(n - 1) == "hold" else (empty,):      # 버티기도 더 나올 것이 없고 다 잡았으면 기다리지 않는다
                self.add(foe, now + how + [self.eq(foe, "turn", 1)], after + drop + seen + [self.set_(foe, "won", 1, "Add")] + [self.money(p, "Add", f["bonus"]) for p in everyone if f["bonus"]]
                         + [self.set_(p, "news", NEWS["clear"]) for p in everyone])
                if d.turns() > 1:
                    self.add(foe, now + how, after + (drop if d.flags() > 1 else []) + seen + [self.set_(p, "news", NEWS["clear_again"]) for p in everyone])
            if d.goal(n - 1) == "clear":
                lose([self.eq(foe, "opp", n), done], LATE_FOE)
        if d.bosses and r["boss_time"]:          # 원본은 보스전 시계가 끝나도 아무 일이 없다
            lose([self.eq(foe, "opp", last + 1), done], LATE)
        clear = "Remove" if r["share"] == "even" else "Kill"       # 똑같이 나누면 죽은 수로 돈을 주므로 남은 상대는 죽이지 않고 지운다
        self.add(foe, [phase(AFTER)], [f'{clear} Unit At Location("{foe}", "Any unit", All, "arena")'])
        if not d.bosses:
            self.add(foe, [phase(AFTER), self.is_(foe, "won", "At least", d.needs()), self.eq(foe, "over", 0)], [self.set_(foe, "over", WON)])
        self.add(foe, [phase(AFTER), self.eq(foe, "gap", 0)], [self.set_(foe, "phase", SETUP)])

    def _bosses(self, phase, march):
        """보스를 낸다. 한꺼번에(together)나 하나씩(in_turn). bosses 가 홀수면 나올 차례, 짝수면 나와서 싸우는 중이다."""
        d, r, foe = self.d, self.r, FOE
        spots = [(b["unit"], f"bossgate{i}") for i, b in enumerate(d.bosses, 1)]
        steps = [spots] if r["boss_order"] == "together" else [[s] for s in spots]
        fight = [phase(FIGHT), self.eq(foe, "over", 0), self.eq(foe, "opp", self.last + 1), self.eq(foe, "gap", 0)]
        for i, some in enumerate(steps, 1):
            come = fight + [self.eq(foe, "bosses", 2 * i - 1)]
            for heads in d.seats:                # 사람이 늘면 보스가 더 나온다. 체력은 그대로다
                many = dict(zip(spots, d.boss_counts(heads)))
                self.add(foe, come + [self.eq(foe, "heads", heads)], [f'Create Unit("{foe}", "{s[0]}", {many[s]}, "{s[1]}")' for s in some])
            self.add(foe, come, march(place for _u, place in some) + [self.set_(foe, "bosses", 2 * i)])
            gone = fight + [self.eq(foe, "bosses", 2 * i)] + [self.has(foe, unit, "At most", 0) for unit, _place in some]
            if i == len(steps):
                self.add(foe, gone, [self.set_(foe, "over", WON)])
            else:
                self.add(foe, gone, [self.set_(foe, "bosses", 2 * i + 1), self.set_(foe, "gap", self.ticks(r["ready"]))] + [self.set_(p, "news", NEWS["boss_next"]) for p in self.players])

    def briefing(self):
        lines = [bare(self.d.fill(x)).replace("\n", "\\r\\n") for x in self.t["briefing"]]
        return scmap.briefing_text(lines, bare(self.d.fill(self.t["objectives"])).replace("\n", "\\r\\n"), 7000,
                                   [(self.d.soldier["unit"], 0), ((self.d.bosses or [self.d.lead(len(self.d.foes) - 1)])[0]["unit"], 3)])
