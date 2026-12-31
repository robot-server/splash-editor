"""설계를 받아 트리거 글을 만든다. 자리와 값은 모두 인자로 온다."""
from __future__ import annotations

import _design
import _options
import scmap
from _design import (ENEMY, MINE, SPIDER, STIM, SYSTEM, V_ALIVE, V_BOSS, V_BUSY, V_DUEL, V_GAPS, V_MIX, V_MODE, V_NEW, V_OUT,
                     V_OVER, V_QUEUES, V_ROUND, V_SEEN, V_SELL, CliError)

ME = "Current Player"


def LOCATED(key):
    """구역 안의 자리 가운데 로케이션이 필요한 것."""
    return key in ("arena", "hold", "out") or key.startswith("do ") or key[0] == "c" and key[1:].isdigit()


def trig(owners, conds, acts, once=False):
    owners = [owners] if isinstance(owners, str) else owners
    acts = [a for a in acts if a] + ([] if once else ["Preserve Trigger()"])
    if len(acts) > 64 or len(conds) > 16:
        raise CliError("트리거 하나에 조건 16개, 동작 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def loc(p, key):
    return f"P{p} {key}"


def bring(who, unit, where, how, n):
    return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'


def var(who, name, how, n):
    return f'Deaths("{who}", "{name}", {how}, {n})'


def put(who, name, how, n):
    return f'Set Deaths("{who}", "{name}", {how}, {n})'


def move(unit, at, to, n="All", who=ME):
    return f'Move Unit("{who}", "{unit}", {n}, "{at}", "{to}")'


def remove(who, unit, n, at):
    return f'Remove Unit At Location("{who}", "{unit}", {n}, "{at}")'


def ore(how, n, who=ME):
    return f'Set Resources("{who}", {how}, {n}, ore)'


class Rules:
    """설계 하나의 트리거. 차례가 뜻이다. 사람 1~6, 적 7, 골격 8 의 차례로 돌고, 한 사람 안에서는 적힌 차례로 돈다."""

    def __init__(self, d):
        self.d, self.r, self.unit, self.out = d, d.rules, d.owned(), []
        self.humans = [f"Player {p}" for p in d.humans]
        self.playing = var(ME, V_OUT, "Exactly", 0)

    def add(self, *a, **kw):
        self.out.append(trig(*a, **kw))

    def tell(self, key, **kw):
        """글 한 줄. 설계가 그 글에 소리를 붙였으면 소리도 낸다."""
        text, sound = f'Display Text Message(Always Display, "{self.d.say(key, **kw)}")', self.d.text.get("sounds", {}).get(key)
        path = (sound or "").replace("\\", "\\\\")
        return text + (f';\n\tPlay WAV("{path}", 0)' if sound else "")

    def here(self, n, how="Exactly"):
        """지금 n 라운드인가."""
        return var(SYSTEM, V_ROUND, how, n + 1)

    def give(self, p, prize):
        """보상을 주는 동작. 조종 유닛은 고르기 방이 있으면 거기로 간다."""
        return [ore("Add", n) if k == "ore" else
                f'Create Unit("{ME}", "{self.unit[k]}", {n}, "{"spare" if k == "commander" and self.d.picks else loc(p, "out")}")'
                for k, n in prize.items()]

    def switches(self, i, slots):
        """slots 칸 가운데 i 번째가 뽑히는 조건. 스위치는 바퀴마다 새로 섞인다."""
        return [f'Switch("Switch{b + 1}", {"set" if i >> b & 1 else "not set"})' for b in range(slots.bit_length() - 1)]

    def mixing(self, p):
        """조합하는 자리: (로케이션, 더 볼 조건, 끝나고 할 동작). 조합 방, 구역의 비콘, 버튼을 누른 제자리 가운데 하나다."""
        if "mix" in self.d.common:
            return "mix", [], []
        if self.d.how("mix") == "pad":
            return loc(p, "do mix"), [], []
        return loc(p, "hold"), [var(ME, V_MIX, "At least", 1)], [put(ME, V_MIX, "Set To", 0)]

    def all(self):
        self.opening()
        self.expire()
        self.rounds()
        for p in self.d.humans:
            self.draw_room(p)
            self.jobs(p)
            if self.d.mixes:
                self.mix(p)
            self.zone(p)
        self.buildings()
        self.gifts()
        self.ending()
        return self.out

    # 1. 시작과 난이도
    def opening(self):
        d, r, say = self.d, self.r, self.tell
        choose = len(d.modes) > 1
        # 카운트다운을 먼저 걸어야 0 으로 읽혀 바로 넘어가지 않는다.
        self.add(ENEMY, ["Always()"], [f"Set Countdown Timer(Set To, {r['choose_time'] if choose else r['prep_time']})"], once=True)
        self.out += scmap.hyper_triggers(SYSTEM)
        self.out += scmap.part_ally_humans(self.humans)
        self.add(self.humans, ["Always()"], [
            f'Set Mission Objectives("{objectives(d)}")',
            "Leaderboard Computer Players(disabled)",
            f'Leader Board Points("{d.say("leaderboard")}", Custom)',
            *(f'Display Text Message(Always Display, "{d.fill(s)}")' for s in d.text["messages"]["start"]),
            *([say("stim", names=d.join(x for x in d.defenders if d.stims(x)))] if STIM in d.open_techs() else []),
            *([say("mine", names=d.join(d.miners()))] if SPIDER in d.open_techs() else []),
            *(f'Display Text Message(Always Display, "{s}")' for s in _options.start_lines(d)),
            *([say("choose", names=d.text["list_join"].join(m["name"] for m in d.modes))] if choose else []), 'Center View("desk")',
        ], once=True)
        bits = max([len(d.draw["slots"]), *(len(_design.outcomes(m)) for m in d.merges)]).bit_length() - 1
        self.add(self.humans, ["Always()"], [f'Set Switch("Switch{i + 1}", randomize)' for i in range(bits)]
                 + [f'Set Invincibility("{ME}", "Any unit", "Anywhere", enabled)'])
        # 살아 있는 사람은 바퀴마다 다시 센다. 빈 자리와 나간 사람은 트리거가 돌지 않아 저절로 빠진다.
        self.add(self.humans, [bring(ME, d.unit_of("core"), "Anywhere", "At least", 1)], [put(SYSTEM, V_ALIVE, "Add", 1)])
        # 난이도. 먼저 올라간 사람의 것으로 정하고, 아무도 안 고르면 가운데 것으로 간다. 하나뿐이면 묻지 않는다.
        begin = [put(SYSTEM, V_ROUND, "Set To", 1)]
        if choose:
            for i, m in enumerate(d.modes, 1):
                self.add(self.humans, [var(SYSTEM, V_MODE, "Exactly", 0), bring(ME, d.commander, f"mode{i}", "At least", 1)],
                         [put(SYSTEM, V_MODE, "Set To", i)], once=True)
            self.add(ENEMY, [var(SYSTEM, V_MODE, "Exactly", 0), "Countdown Timer(At most, 0)"],
                     [put(SYSTEM, V_MODE, "Set To", (len(d.modes) + 1) // 2)], once=True)
            self.add(ENEMY, [var(SYSTEM, V_MODE, "At least", 1)], [f"Set Countdown Timer(Set To, {r['prep_time']})", *begin], once=True)
            for i in range(1, len(d.modes) + 1):
                self.add(SYSTEM, [var(SYSTEM, V_MODE, "At least", 1)], [remove(SYSTEM, d.pads["mode"], "All", f"mode{i}")], once=True)
        else:
            self.add(ENEMY, ["Always()"], [put(SYSTEM, V_MODE, "Set To", 1), *begin], once=True)
        for i, m in enumerate(d.modes, 1):
            self.add(self.humans, [var(SYSTEM, V_MODE, "Exactly", i)],
                     [ore("Set To", m["ore"]), say("mode", name=m["name"], ore=m["ore"]) if choose else "", say("home")], once=True)
        if r["start"]:
            for p in d.humans:
                self.add(f"Player {p}", [var(SYSTEM, V_MODE, "At least", 1)], self.give(p, r["start"]), once=True)

    def expire(self):
        """기한이 지난 보스 건물을 치운다(fail 이 lose 가 아닐 때). 라운드 시계보다 앞에 두어야 한 바퀴 뒤에 돌아서, 사람들이 먼저 보고 받는다."""
        for k, b in enumerate(self.d.buildings, 1):
            if b.get("fail", "lose") != "lose":
                self.add(ENEMY, [self.here(b["until"]), var(SYSTEM, V_BOSS, "Exactly", k)],
                         [*(remove(ENEMY, x["unit"], "All", at) for x, at in ((b, "boss"), (b.get("guard"), "guard")) if x), put(SYSTEM, V_BOSS, "Set To", 0)], once=True)

    # 2. 라운드 시계와, 라운드가 열릴 때 받는 것
    def rounds(self):
        d, r, say, last = self.d, self.r, self.tell, len(self.d.rounds)
        zero = "Countdown Timer(At most, 0)"
        for n in range(1, last + 1):
            self.add(ENEMY, [self.here(n - 1), zero], [put(SYSTEM, V_ROUND, "Set To", n + 1), f"Set Countdown Timer(Set To, {d.time(n)})"], once=True)
        self.add(ENEMY, [self.here(last), zero], [put(SYSTEM, V_ROUND, "Set To", last + 2)], once=True)
        # 적은 모퉁이마다 다음 모퉁이로 가라는 명령을 다시 받는다.
        corners = len(d.zone["path"])
        orders = [f'Order("{ENEMY}", "Men", "{loc(p, f"c{i}")}", "{loc(p, f"c{(i + 1) % corners}")}", move)' for p in d.humans for i in range(corners)]
        for i in range(0, len(orders), 60):
            self.add(ENEMY, ["Always()"], orders[i:i + 60])

        def show(x):
            g = d.groups(x)
            words = lambda y: {"name": d.name(y["id"]), "count": y["count"], "size": d.size(y["id"])}
            return {**words(g[0]), "what": d.text["list_join"].join(d.fill(d.text.get("foe", "{name}"), **words(y)) for y in g)}
        for n, x in enumerate(d.rounds, 1):
            # 난이도마다 적의 수나 받는 돈이 다르면 난이도마다 하나씩 둔다.
            same = len({(m.get("count", 100), m.get("pay", 100)) for m in d.modes}) == 1
            for i, m in enumerate(d.modes[:1] if same else d.modes, 1):
                pay = round(x["ore"] * m.get("pay", 100) / 100)
                acts = []
                for k, g in enumerate(d.groups(x)):
                    acts += [put(ME, V_QUEUES[k], "Set To", -(-g["count"] * m.get("count", 100) // (100 * g["burst"]))), put(ME, V_GAPS[k], "Set To", g["start"])]
                acts += [ore("Add", pay) if pay else "", say("last_round" if n == last else "first_round" if n == 1 else "round", n=n, income=pay, **show(x)),
                         say("next", **show(d.rounds[n])) if n < last else ""]
                self.add(self.humans, [self.here(n), self.playing, *([] if same else [var(SYSTEM, V_MODE, "Exactly", i)])], acts, once=True)
        for k in r["kill_rewards"]:
            for p in d.humans:
                self.add(f"Player {p}", [f'Kill("{ME}", "Men", At least, {k["kills"]})', self.playing],
                         [*self.give(p, k["give"]), say("reward", kills=k["kills"], reward=d.reward(k["give"]))], once=True)

    # 3. 뽑기 방과 고르기 방. 뽑은 것과 고른 것이 자기 구역으로 가야 해서 사람마다 따로 둔다.
    def draw_room(self, p):
        d, say, who = self.d, self.tell, f"Player {p}"
        on = lambda pad: bring(ME, d.commander, pad, "At least", 1)
        back = lambda pad: move(d.commander, pad, "desk")
        rich = lambda n: f'Accumulate("{ME}", At least, {n}, ore)'
        poor = lambda n: f'Accumulate("{ME}", At most, {n - 1}, ore)'
        make = lambda role: f'Create Unit("{ME}", "{self.unit[role]}", 1, "{loc(p, "out")}")'
        # 방의 조종 유닛은 비콘을 밟고 제자리로 돌아온다. 한 번 밟으면 한 번만 값이 나간다.
        # 뽑은 것은 조종 유닛까지 모두 구역으로 간다. 거기서는 조합 재료다.
        c = d.draw["cost"]
        for i, role in enumerate(d.draw["slots"]):
            self.add(who, [on("draw"), rich(c), *self.switches(i, len(d.draw["slots"]))],
                     [back("draw"), ore("Subtract", c), make(role), say("drawn", name=d.name(role))])
        self.add(who, [on("draw"), poor(c)], [back("draw"), say("broke", cost=c)])
        # 사 온 조종 유닛은 고르기 방으로 간다. 거기서 원하는 유닛으로 바꾸거나 재료로 구역에 보낸다.
        for i, s in enumerate(d.shops):
            pad, c = f"shop{i}", s["cost"]
            self.add(who, [on(pad), rich(c)], [back(pad), ore("Subtract", c), *self.give(p, s["give"]),
                                               say("bought", what=d.text["list_join"].join(f"{d.name(k)} {n}" for k, n in s["give"].items()))])
            self.add(who, [on(pad), poor(c)], [back(pad), say("broke", cost=c)])
        for i, x in enumerate(d.picks):
            self.add(who, [on(f"pick{i}")], [remove(ME, d.commander, 1, f"pick{i}"), make(x["role"]), say("picked", name=d.name(x["role"]))])

    # 4. 구역에서 하는 일: 팔기, 조합 보내기, 선물 보내기, 보스에게 보내기. 버튼이면 유닛이 나오는 순간 없애고 일을 한다.
    def jobs(self, p):
        d, say, who = self.d, self.tell, f"Player {p}"
        to = {"mix": "mix" if "mix" in d.common else None, "trade": "trade", "boss": "arrive"}
        for k in d.actions():
            spot = loc(p, "hold") if d.how(k) == "button" else loc(p, f"do {k}")
            pushed = [bring(ME, d.button(k), "Anywhere", "At least", 1)] if d.how(k) == "button" else [bring(ME, "Men", spot, "At least", 1)]
            clear = [f'Remove Unit("{ME}", "{d.button(k)}")'] if d.how(k) == "button" else []
            if k == "sell":
                if clear:
                    self.add(who, pushed, [*clear, put(ME, V_SELL, "Set To", 1)])
                flag = [var(ME, V_SELL, "At least", 1)] if clear else []
                # 한 번에 하나, 약한 것부터 판다. 섞어 올려도 조합한 유닛이 먼저 팔리지 않는다.
                goods = [("commander", d.roles["commander"]), *d.materials.items(), *sorted(d.defenders.items(), key=lambda x: x[1]["power"])]
                for role, spec in goods:
                    self.add(who, [*flag, bring(ME, self.unit[role], spot, "At least", 1)],
                             [put(ME, V_SELL, "Set To", 0) if clear else "", remove(ME, self.unit[role], 1, spot), ore("Add", spec["refund"]),
                              say("sold", name=d.name(role), refund=spec["refund"])])
                if clear:
                    self.add(who, flag, [put(ME, V_SELL, "Set To", 0)])
            elif to[k]:
                self.add(who, pushed, [*clear, move("Men", spot, to[k])])
            elif clear:                                   # 제자리 조합. 이 바퀴에 맞는 조합식이 있으면 합친다
                self.add(who, pushed, [*clear, put(ME, V_MIX, "Set To", 1)])
        # 뜨는 건물이 자리를 벗어나면 데려온다. 길에 내려앉으면 적이 막힌다.
        for i, u in enumerate(d.floats()):
            self.add(who, [bring(ME, u, loc(p, f"lift{i}"), "Exactly", 0), bring(ME, u, "Anywhere", "At least", 1)], [move(u, "Anywhere", loc(p, f"lift{i}"))])

    # 5. 조합. 재료마다 정확한 수와 자리 안의 전체 수를 함께 봐서 엉뚱한 유닛을 먹지 않는다.
    def mix(self, p):
        d, say, who = self.d, self.tell, f"Player {p}"
        at, also, done = self.mixing(p)
        exact = lambda needs: [bring(ME, self.unit[x], at, "Exactly", v) for x, v in needs.items()] + [bring(ME, "Men", at, "Exactly", sum(needs.values()))]
        clear = [remove(ME, "Men", "All", at), *(done or [put(ME, V_MIX, "Set To", 0)])]
        for m in d.merges:
            got = _design.outcomes(m)
            for i, x in enumerate(got):
                self.add(who, [*exact(m["needs"]), *also, *(self.switches(i, len(got)) if len(got) > 1 else [])],
                         [*clear, f'Create Unit("{ME}", "{self.unit[x]}", 1, "{loc(p, "out")}")' if x else "",
                          say("merged", name=d.name(x)) if x else say("merge_failed")])
        # 선택 항목: 유닛을 모으면 보상을 한 번 받는다. Preserve 를 안 붙여 사람마다 한 번만 돈다.
        # 유닛을 남기는 것은 내 구역에 모이기만 하면 된다. 없애는 것은 조합 자리에 딱 그만큼 올렸을 때만 받는다.
        for m in _options.missions(d):
            conds, acts = (([*exact(m["needs"]), *also], clear) if m["take"] else
                           ([bring(ME, self.unit[x], loc(p, "arena"), "At least", v) for x, v in m["needs"].items()], []))
            if "until" in m:
                conds = [*conds, self.here(m["until"], "At most")]
            text = d.fill(d.options["missions"]["text"]["done"], needs=_options.needs_text(d, m["needs"]), reward=d.reward(m["give"]))
            self.add(who, conds, [*acts, *self.give(p, m["give"]), f'Display Text Message(Always Display, "{text}")'], once=True)
        if also:
            self.add(who, also, [*done, say("not_merged")])
        else:
            self.add(who, [bring(ME, "Men", at, "At least", 1)], [put(ME, V_MIX, "Add", 1)])
            self.add(who, [var(ME, V_MIX, "At least", self.r["mix_wait"])],
                     [put(ME, V_MIX, "Set To", 0), move("Men", at, loc(p, "out")), say("not_merged")])

    # 6. 한 사람의 길: 적 내보내기, 길을 도는 보스, 쌓인 수와 탈락
    def zone(self, p):
        d, r, say, core = self.d, self.r, self.tell, self.d.unit_of("core")
        who, L = f"Player {p}", lambda key: loc(p, key)
        foes = lambda how, n: bring(ENEMY, "Men", L("arena"), how, n)
        # 무리마다 간격을 두고 내보낸다. 난이도는 체력 비율(프리셋)로 준다.
        for n, x in enumerate(d.rounds, 1):
            for k, g in enumerate(d.groups(x)):
                for i, _ in enumerate(d.modes, 1):
                    self.add(who, [self.here(n), self.playing, var(SYSTEM, V_MODE, "Exactly", i),
                                   var(ME, V_QUEUES[k], "At least", 1), var(ME, V_GAPS[k], "Exactly", 0)],
                             [f'Create Unit with Properties("{ENEMY}", "{g["unit"]}", {g["burst"]}, "{L("c%d" % g["at"])}", {i})',
                              put(ME, V_QUEUES[k], "Subtract", 1), put(ME, V_GAPS[k], "Set To", g["gap"])])
        for k in range(max(len(d.groups(x)) for x in d.rounds)):
            self.add(who, [var(ME, V_GAPS[k], "At least", 1)], [put(ME, V_GAPS[k], "Subtract", 1)])
        # 마인은 터뜨리지 않는다. 심으면 없어지면서 길의 적을 그만큼 데려간다.
        if SPIDER in d.open_techs():
            self.add(who, [bring(ME, MINE, L("arena"), "At least", 1)], [remove(ME, MINE, 1, L("arena")), remove(ENEMY, "Men", r["mine_kills"], L("arena"))])
        lose = lambda text: [put(ME, V_OUT, "Set To", 1), put(ME, V_DUEL, "Set To", 0), *(put(ME, q, "Set To", 0) for q in V_QUEUES),
                             remove(ENEMY, "Men", "All", L("arena")), f'Kill Unit("{ME}", "{core}")', f'Remove Unit("{ME}", "Men")', text]
        # 길을 도는 보스. 사람마다 자기 길에 하나씩 나온다.
        for k, b in enumerate(d.walkers, 1):
            name, there = d.name(b["id"]), lambda how, n: bring(ENEMY, b["unit"], L("arena"), how, n)
            fail = b.get("fail", "lose")
            for i, _ in enumerate(d.modes, 1):
                self.add(who, [self.here(b["from"]), self.playing, var(SYSTEM, V_MODE, "Exactly", i)],
                         [f'Create Unit with Properties("{ENEMY}", "{b["unit"]}", 1, "{L("c0")}", {i})', put(ME, V_DUEL, "Set To", 2 * k - 1),
                          say("boss_walker", name=name, until=b["until"])], once=True)
            self.add(who, [var(ME, V_DUEL, "Exactly", 2 * k), there("Exactly", 0)],
                     [put(ME, V_DUEL, "Set To", 0), ore("Add", b["ore"]), say("boss_dead", name=name, ore=b["ore"])], once=True)
            self.add(who, [var(ME, V_DUEL, "Exactly", 2 * k - 1), there("At least", 1)], [put(ME, V_DUEL, "Set To", 2 * k)])
            self.add(who, [self.here(b["until"] - 1), var(ME, V_DUEL, "Exactly", 2 * k)], [say("boss_warn", name=name)], once=True)
            self.add(who, [self.here(b["until"], "At least"), var(ME, V_DUEL, "Exactly", 2 * k)],
                     lose(say("boss_fail", name=name)) if fail == "lose" else
                     [put(ME, V_DUEL, "Set To", 0), remove(ENEMY, b["unit"], "All", L("arena")), *([ore("Subtract", fail["ore"])] if fail != "leave" else []),
                      say("boss_left", name=name, ore=0 if fail == "leave" else fail["ore"])], once=True)
        # 쌓인 수: 점수판, 경고, 탈락. 본진이 부서지면 그 사람 유닛이 모두 사라지고 남은 사람은 계속한다.
        step = r["board_step"]
        for lo in range(0, r["lane_limit"], step):
            self.add(who, [foes("At least", lo), foes("At most", lo + step - 1)], [f'Set Score("{ME}", Set To, {lo}, Custom)'])
        for n in r["warn_at"]:
            self.add(who, [foes("At least", n), self.playing], [say("warn", n=n)], once=True)
        self.add(who, [foes("At least", r["lane_limit"]), self.playing], lose(say("lost")), once=True)
        if r["end"] != "time":
            self.busy(who, foes)

    def busy(self, who, foes):
        """끝맺음이 clear 나 boss 면, 마지막 라운드를 본 사람마다 할 일이 남았는지 바퀴마다 센다."""
        d, last = self.d, len(self.d.rounds)
        if self.r["end"] == "clear":
            since, left = last, [*(var(ME, q, "At least", 1) for q in V_QUEUES[:len(d.groups(d.rounds[-1]))]), foes("At least", 1)]
        elif d.bosses[-1] in d.walkers:
            since, left = d.bosses[-1]["from"], [var(ME, V_DUEL, "At least", 2 * len(d.walkers) - 1)]
        else:
            return                                        # 보스 건물이 부서졌는지는 골격이 본다
        since = self.here(since, "At least")
        self.add(who, [since, self.playing], [put(SYSTEM, V_SEEN, "Add", 1)])
        for x in left:
            self.add(who, [since, self.playing, x], [put(SYSTEM, V_BUSY, "Add", 1)])

    # 7. 보스 건물. 함께 쓰는 방에 하나 나온다.
    def buildings(self):
        d, r, say = self.d, self.r, self.tell
        for k, b in enumerate(d.buildings, 1):
            guard, name, fail = b.get("guard"), d.name(b["id"]), b.get("fail", "lose")
            spots = ["boss", *(["guard"] if guard else [])]
            clear = [move("Men", spot, "arrive", who=h) for h in self.humans for spot in spots]
            make = [f'Create Unit("{ENEMY}", "{x["unit"]}", 1, "{at}")' for x, at in ((b, "boss"), (guard, "guard")) if x]
            # 보스 자리에 서 있던 유닛을 먼저 치운다. 그대로 두면 건물이 안 놓일 수 있다.
            self.add(ENEMY, [self.here(b["from"])], [*clear, *make, put(SYSTEM, V_NEW, "Set To", 3)], once=True)
            self.add(self.humans, [self.here(b["from"])],
                     [f'Create Unit("{ME}", "Map Revealer", 1, "boss")' if k == 1 and "boss" not in d.map.get("reveal", []) else "",
                      say("boss", name=name, until=b["until"]), say("guard", name=d.name(guard["id"]), boss=name) if guard else "", 'Minimap Ping("boss")'], once=True)
            now, alive = var(SYSTEM, V_BOSS, "Exactly", k), bring(ENEMY, b["unit"], "Anywhere", "At least", 1)
            self.add(self.humans, [now, bring(ENEMY, b["unit"], "Anywhere", "Exactly", 0)],
                     [ore("Add", b["ore"]), say("boss_dead", name=name, ore=b["ore"])], once=True)
            self.add(self.humans, [self.here(b["until"] - 1), now, alive], [say("boss_warn", name=name)], once=True)
            self.add(self.humans, [self.here(b["until"]), now, alive],
                     [say("boss_fail", name=name), "Defeat()"] if fail == "lose" else
                     [*([ore("Subtract", fail["ore"])] if fail != "leave" else []), say("boss_left", name=name, ore=0 if fail == "leave" else fail["ore"])], once=True)
            # 부서지면 V_BOSS 를 비운다. 사람들이 이 바퀴에 먼저 보고 받은 뒤다.
            self.add(SYSTEM, [now, bring(ENEMY, b["unit"], "Anywhere", "Exactly", 0)],
                     [put(SYSTEM, V_BOSS, "Set To", 0), put(SYSTEM, V_OVER, "Set To", 2) if r["end"] == "boss" and b is d.bosses[-1] else ""], once=True)
            if guard:
                for how, n, on in (("At least", 1, "enabled"), ("Exactly", 0, "disabled")):
                    self.add(ENEMY, [now, bring(ENEMY, guard["unit"], "Anywhere", how, n)], [f'Set Invincibility("{ENEMY}", "{b["unit"]}", "Anywhere", {on})'])
            # 체력은 난이도를 따른다. 사람 수에 맞추는 것은 rules.scale_by_people 을 켰을 때만이다.
            for i, m in enumerate(d.modes, 1):
                for n in d.humans if r["scale_by_people"] else (0,):
                    pct = max(1, round(m["hp"] * (n / d.players if n else 1)))
                    self.add(SYSTEM, [var(SYSTEM, V_NEW, "Exactly", 1), self.here(b["from"]), var(SYSTEM, V_MODE, "Exactly", i),
                                      *([var(SYSTEM, V_ALIVE, "Exactly", n)] if n else [])],
                             [f'Modify Unit Hit Points("{ENEMY}", "{x["unit"]}", {pct}, 0, "Anywhere")' for x in (b, guard) if x], once=True)
            self.add(SYSTEM, [var(SYSTEM, V_NEW, "Exactly", 1), self.here(b["from"])], [put(SYSTEM, V_BOSS, "Set To", k)], once=True)
        if d.buildings:
            self.add(SYSTEM, [var(SYSTEM, V_NEW, "At least", 1)], [put(SYSTEM, V_NEW, "Subtract", 1)])
            for p in d.humans:
                self.add(f"Player {p}", [bring(ME, "Men", "exit", "At least", 1)], [move("Men", "exit", loc(p, "out"))])

    # 8. 남 돕기. 뽑기 방의 비콘은 돈을 보내고, 선물 방의 비콘은 유닛을 넘긴다.
    def gifts(self):
        d, say, n = self.d, self.tell, self.r["gift_ore"]
        for p in d.humans:
            who, pad, purse = f"Player {p}", f"gift{p}", f"send{p}"
            others = [h for h in self.humans if h != who]
            there = bring(who, d.unit_of("core"), "Anywhere", "At least", 1)
            if d.gifts:
                # 자기 비콘에 있는 것은 자기 구역으로 간다. 남이 준 것도 주인이 바뀐 다음 바퀴에 이렇게 온다.
                self.add(who, [bring(who, "Men", pad, "At least", 1)], [move("Men", pad, loc(p, "out"))])
                if others:
                    self.add(others, [bring(ME, "Men", pad, "At least", 1), there], [f'Give Units to Player("{ME}", "{who}", "Men", All, "{pad}")', say("gift_got", to=p)])
            if d.sends:
                on = bring(ME, d.commander, purse, "At least", 1)
                self.add(who, [on], [move(d.commander, purse, "desk")])
                if others:
                    self.add(others, [on, there, f'Accumulate("{ME}", At least, {n}, ore)'],
                             [move(d.commander, purse, "desk"), ore("Subtract", n), ore("Add", n, who), say("gift_sent", to=p, ore=n)])
                    self.add(others, [on, there, f'Accumulate("{ME}", At most, {n - 1}, ore)'], [move(d.commander, purse, "desk"), say("broke", cost=n)])

    # 9. 끝. 이기는 것은 rules.end 를 따르고, 모두 탈락하면 진다.
    def ending(self):
        d, say, last, end = self.d, self.tell, len(self.d.rounds), self.r["end"]
        # 사람들이 먼저 돌고 골격이 나중에 돈다. 골격이 이 바퀴에 정한 것을 사람들은 다음 바퀴에 함께 본다.
        self.add(self.humans, [var(SYSTEM, V_OVER, "Exactly", 2)], [say("won"), "Victory()"], once=True)
        self.add(self.humans, [var(SYSTEM, V_OVER, "Exactly", 1)], [say("all_lost"), "Defeat()"], once=True)
        if end != "time":
            # 시간이 다 됐다. 자기 길에서 할 일을 다 한 사람은 이기고 나머지는 진다.
            late = var(SYSTEM, V_OVER, "Exactly", 3)
            for p in d.humans if end == "clear" or d.bosses[-1] in d.walkers else ():
                left = ([var(ME, q, "Exactly", 0) for q in V_QUEUES] + [bring(ENEMY, "Men", loc(p, "arena"), "Exactly", 0)] if end == "clear" else
                        [var(ME, V_DUEL, "Exactly", 0)])
                self.add(f"Player {p}", [late, self.playing, *left], [say("won"), "Victory()"], once=True)
            self.add(self.humans, [late], [say("time_up"), "Defeat()"], once=True)
        out_of_time = self.here(last + 1)
        self.add(SYSTEM, [var(SYSTEM, V_ALIVE, "Exactly", 0), var(SYSTEM, V_OVER, "Exactly", 0)], [put(SYSTEM, V_OVER, "Set To", 1)], once=True)
        if end != "time" and (end == "clear" or d.bosses[-1] in d.walkers):
            self.add(SYSTEM, [var(SYSTEM, V_SEEN, "At least", 1), var(SYSTEM, V_BUSY, "Exactly", 0), var(SYSTEM, V_OVER, "Exactly", 0)],
                     [put(SYSTEM, V_OVER, "Set To", 2)], once=True)
        self.add(SYSTEM, [out_of_time, var(SYSTEM, V_OVER, "Exactly", 0)], [put(SYSTEM, V_OVER, "Set To", 2 if end == "time" else 3)], once=True)
        self.add(SYSTEM, ["Always()"], [put(SYSTEM, x, "Set To", 0) for x in (V_ALIVE, V_BUSY, V_SEEN)])


def triggers(d) -> list[str]:
    return Rules(d).all()


def objectives(d):
    t = d.text
    lines = [d.fill(x, strong_small=d.strong(2), strong_large=d.strong(1)) for x in t["objectives"]]
    for m in d.merges:
        if not m.get("hidden"):
            needs = t["recipe_join"].join(t["recipe_need"].format(name=d.name(k), n=v) for k, v in m["needs"].items())
            got = dict.fromkeys(d.name(x) for x in _design.outcomes(m) if x)
            lines.append(t["recipe_line"].format(needs=needs, result=t["list_join"].join(got)))
    if STIM in d.open_techs():
        lines += ["", d.fill(t["objective_stim"], names=d.join(x for x in d.defenders if d.stims(x)))]
    if SPIDER in d.open_techs():
        lines += ["", d.fill(t["objective_mine"], names=d.join(d.miners()))]
    return "\r\n".join([*lines, *_options.objective_lines(d)])
