"""트리거. 위에서 아래로 돌고 P1 → P8 차례다. 순서에 뜻이 있다(NOTES.md '핵심 트리거').

물건이 하는 일은 `do_<kind>`, 도중에 일어나는 일은 `on_<kind>` 하나씩이다. 새 일을 더하려면 design.KINDS / EVENTS 에 이름과 칸을 적고 여기에 같은 이름의 함수를 둔다."""
from __future__ import annotations

import re

from design import SIDES, cycles, plain, rich, ticks

ME, PC, NEUTRAL = "Current Player", "Player 8", "Player 12"
SEP = "\n\n//" + "-" * 65 + "//\n\n"
WAITING, PLAY, KILL, TIME, CATCH, GOAL_C, GOAL_T = range(7)     # phase: 술래를 다 잡음 / 시계가 끝남 / 시민을 다 잡음 / 시민이나 술래가 다른 목표를 이룸
EMPTY, SITS, GONE = range(3)                         # seat: 빈자리 / 놀이 중 / 빠졌거나 나감
BOTH, PC_TAGS, PC_HIDES = 1, 2, 3                    # mode: 두 편 다 사람 / 컴퓨터가 술래 / 컴퓨터가 시민

# 죽음 수를 변수로 쓰는 칸. 맵에 나오는 유닛은 빼고 앞에서부터 쓴다. 빈자리, 나간 사람, P9~P12 의 칸에는 게임이 적지 않으므로
# 판 전체의 값과 자리마다의 값(seat)은 모두 P8 에 둔다. 사람 칸에는 본인이 도는 동안만 쓰는 값만 둔다
FREE = ["Disruption Field", "Dark Swarm", "Protoss Scarab", "Cocoon", "Overmind Cocoon", "Zerg Egg", "Scanner Sweep", "Protoss Interceptor",
        "Nuclear Missile", "Zerg Lurker Egg", "Vulture Spider Mine", "Zerg Scourge", "Zerg Queen", "Zerg Devourer", "Zerg Guardian", "Zerg Overlord", "Zerg Mutalisk",
        "Protoss Scout", "Protoss Shuttle", "Protoss Observer", "Protoss Corsair", "Protoss Carrier", "Protoss Arbiter", "Zerg Broodling", "Zerg Defiler",
        "Zerg Larva", "Terran Dropship", "Terran Wraith", "Terran Battlecruiser", "Terran Science Vessel", "Terran Valkyrie", "Raszagal (Dark Templar)",
        "Artanis (Scout)", "Mojo (Scout)", "Gantrithor (Carrier)", "Matriarch (Queen)", "Kukulza (Mutalisk)", "Kukulza (Guardian)", "Yggdrasill (Overlord)",
        "Unclean One (Defiler)", "Danimoth (Arbiter)", "Norad II (Battlecruiser)", "Tom Kazansky (Wraith)", "Magellan (Science Vessel)", "Hyperion (Battlecruiser)",
        "Arcturus Mengsk (Battlecruiser)", "Aldaris (Templar)", "Tassadar (Templar)", "Protoss Reaver", "Warbringer (Reaver)", "Zeratul (Dark Templar)", "Protoss Dark Templar"]
ON_PC = ["phase", "mode", "cits", "tags", "think", "pick", "breaks", "guard", "jam", "hold", "born", "curtain", "rush", "frozen", "away", "fallen", "siege",
         *[f"seat{i}" for i in range(1, 8)], *[f"trap{i}" for i in range(1, 7)], *[f"lock{i}" for i in range(3)]]
ON_ME = ["mend", "lives", "wait", "cover", "spy", "bet"]


def trig(who, conds, acts, keep=True):
    who = [who] if isinstance(who, str) else who
    acts = list(acts) + (["Preserve Trigger()"] if keep else [])
    if len(conds) > 16 or len(acts) > 64:
        raise SystemExit(f"트리거가 너무 깁니다 (조건 {len(conds)}, 동작 {len(acts)})")
    return ("Trigger(%s){\nConditions:\n" % ",".join(f'"{w}"' for w in who) + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def has(who, unit, how="At least", n=1):
    return f'Command("{who}", "{unit}", {how}, {n})'


def at(who, unit, where, how="At least", n=1):
    return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'


def clock(n):
    return f"Countdown Timer(At most, {n})"


def money(who, how, n):
    return f'Set Resources("{who}", {how}, {n}, ore)'


def make(who, unit, n, where):
    return f'Create Unit("{who}", "{unit}", {n}, "{where}")'


def move(who, unit, src, dst):
    return f'Move Unit("{who}", "{unit}", All, "{src}", "{dst}")'


def follow(who, unit, dst, src="Anywhere"):
    return f'Move Location("{who}", "{unit}", "{src}", "{dst}")'


def health(who, unit, pct, where="Anywhere", shield=None):
    out = [f'Modify Unit Hit Points("{who}", "{unit}", {pct}, 0, "{where}")']
    return out + ([] if shield is None else [f'Modify Unit Shield points("{who}", "{unit}", {shield}, 0, "{where}")'])


def names(D):
    """변수 이름 → 유닛. 모의와 시험도 이 표로 값을 읽는다."""
    used = {u for _w, u, *_ in D.specs()} | {D.picker, *([D.shelter["unit"]] if D.shelter else [])}
    if any("Zerg Lair" in D.needs(s) for s in SIDES):        # 업그레이드에 필요한 레어 둘레에 애벌레가 생기고 저절로 죽기도 한다
        used |= {"Zerg Larva", "Zerg Egg", "Zerg Overlord"}
    free = [u for u in FREE if u not in used]
    on = {"seat": D.C + D.T, "trap": D.T if D.traps else 0, "lock": sum(g["kind"] == "lock" for g in D.goods["tagger"])}      # 안 쓰는 칸은 알리는 데 쓴다
    mine = [v for v in ON_PC if v.rstrip("0123456789") not in on or int(v[4:]) < on[v[:4]] + (v[:4] != "lock")]
    table = dict(zip(mine, free))
    table.update(zip(ON_ME, free))                   # 주인이 달라서 같은 유닛을 나눠 써도 된다
    return table, free[max(len(mine), len(ON_ME)):]


def tokens(text, D):
    """설계와 더 얹는 트리거 속 이름표를 바꾼다: {var:phase} 변수 칸, {unit:gun} 물건 id 의 유닛, {cycles:5} 5초의 바퀴 수, {clock:3:00} 화면 시계의 숫자."""
    units = {"civilian": D.civilian, "tagger": D.hero, **({"shelter": D.shelter["unit"]} if D.shelter else {}), **{g["id"]: D.show(s, g) for s, rows in D.goods.items() for g in rows}}

    def one(m):
        kind, key = m.groups()
        table = {"var": names(D)[0], "unit": units}.get(kind)
        if table is not None and key not in table:
            raise SystemExit(f"모르는 이름표가 있습니다: {m.group()}. 쓸 수 있는 것: {', '.join(table)}")
        return str(cycles(float(key))) if kind == "cycles" else str(ticks(key)) if kind == "clock" else table[key]
    return re.sub(r"\{(var|unit|cycles|clock):([^}]*)\}", one, text)


class Script:
    def __init__(self, D):
        self.D, self.t, self.words, self.values, self.R, self.hero, self.civ = D, D.d["text"], D.words, D.values(), D.rules, D.hero, D.civilian
        self.CIT, self.TAG = [f"Player {n}" for n in D.seats("citizen")], [f"Player {n}" for n in D.seats("tagger")]
        self.ALL = self.CIT + self.TAG
        self.side = {"citizen": (self.CIT, "gate"), "tagger": (self.TAG, "den")}
        self.pads = {s: [(i, p) for i, p in enumerate(D.pads) if p["side"] == s] for s in SIDES}
        self.locked = list(dict.fromkeys(g["target"] for g in D.goods["tagger"] if g["kind"] == "lock"))      # 막힐 수 있는 시민 물건
        self.kinds = {g["kind"] for r in D.goods.values() for g in r}
        self.bosses = [t["unit"] for t in D.d["computer"]["taggers"]]
        self.var, self.spare = names(D)
        self.news, self.out = {}, []

    # -- 짧은 말 ----------------------------------------------------------
    def is_(self, who, var, how, n):
        return f'Deaths("{who}", "{self.var[var]}", {how}, {n})'

    def put(self, who, var, how, n):
        return f'Set Deaths("{who}", "{self.var[var]}", {how}, {n})'

    def tell(self, text, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(text, **self.values, **more)

    def say(self, key, **more):
        return self.tell(self.words[key], **more)

    def play(self, key):
        path, ms = self.D.d["sounds"][key]
        return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def shout(self, text, sound, **more):
        """모두에게 알린다. 같은 말은 같은 칸을 쓴다."""
        said = self.tell(text, **more)
        if said not in self.news:
            if len(self.news) >= len(self.spare):
                raise SystemExit("모두에게 알릴 일이 너무 많습니다. events 나 같은 종류의 물건을 줄이세요.")
            self.news[said] = (self.spare[len(self.news)], self.play(sound))
        return f'Set Deaths("{PC}", "{self.news[said][0]}", Set To, 2)'

    def last(self, var, seconds):
        return self.put(PC, var, "Set To", cycles(seconds))

    playing = property(lambda self: self.is_(PC, "phase", "Exactly", PLAY))

    def build(self):
        for step in (self.setup, self.handicap, self.income, self.shops, self.falls, self.traps, self.doors, self.happen, self.effects, self.pc_mind, self.pc_tagger, self.pc_citizens,
                     self.reader, self.ending, self.tick):
            step()
        return SEP.join(self.out)

    # -- 처음. P8 은 맨 뒤에 돌아서 첫 바퀴에 벌써 사람 수를 안다 -------------------
    def setup(self):
        D, R = self.D, self.R
        board = {"civilians": f'Leader Board Control("{plain(self.t["board"])}", "{self.civ}")', "money": f'Leader Board Resources("{plain(self.t["board"])}", ore)',
                 "kills": f'Leader Board Points("{plain(self.t["board"])}", Custom)'}.get(R["board"])
        for side, goals, hello, n in (("citizen", "goals_citizen", "start_citizen", "cits"), ("tagger", "goals_tagger", "start_tagger", "tags")):
            who, foes = self.side[side][0], self.side["tagger" if side == "citizen" else "citizen"][0]
            self.add(who, [], [self.put(PC, n, "Add", 1), money(ME, "Set To", R["start"][side]), *[f'Set Alliance Status("{p}", Ally)' for p in who],
                               *[f'Set Alliance Status("{p}", Enemy)' for p in [*foes, PC]], f'Set Mission Objectives("{rich(self.t[goals], **self.values)}")',
                               *([board] if board else []), *([self.put(ME, "lives", "Set To", D.back[side]["times"])] if side in D.back else []), self.say(hello)], keep=False)
        for i, p in enumerate(self.ALL, 1):          # 앉은 사람이 자기 자리를 켠다. 빈자리는 0 으로 남는다
            self.add(p, [], [self.put(PC, f"seat{i}", "Set To", SITS)], keep=False)
        self.add(PC, [], [*[f'Set Alliance Status("{p}", Enemy)' for p in self.ALL], f"Set Countdown Timer(Set To, {D.limit})", self.put(PC, "phase", "Set To", PLAY),
                          self.put(PC, "mode", "Set To", BOTH)], keep=False)
        self.add(PC, [self.is_(PC, "tags", "Exactly", 0)], [self.put(PC, "mode", "Set To", PC_TAGS)], keep=False)
        self.add(PC, [self.is_(PC, "cits", "Exactly", 0)], [self.put(PC, "mode", "Set To", PC_HIDES)], keep=False)
        self.add(self.CIT, [self.is_(PC, "mode", "Exactly", PC_TAGS)], [self.say("computer_tagger")], keep=False)
        self.add(self.TAG, [self.is_(PC, "mode", "Exactly", PC_HIDES)], [self.say("computer_citizen")], keep=False)

    # -- 인원 보정. 설계에 적은 줄만 있다. 안 적으면 몇 명이 하든 똑같다 -------------------
    def handicap(self):
        for r in self.D.d.get("handicap", []):
            when = [self.playing, self.is_(PC, "cits", "Exactly", r["citizens"]), self.is_(PC, "tags", "Exactly", r["taggers"])]
            for side, n in (("citizen", r["citizens"]), ("tagger", r["taggers"])):
                (who, where), once, pay = self.side[side], r.get(side, 0), r.get(side + "_pay", 0)
                goods = [self.D.good_unit(side, self.D.by_id[side][g]) for g in r.get(side + "_goods", [])]
                if n and pay:
                    self.add(who, [*when, has(ME, self.civ if side == "citizen" else self.hero)], [money(ME, "Add", pay)])
                if n and (once or goods or pay):
                    self.add(who, when, [money(ME, "Add", once), *[make(ME, u, 1, where) for u in goods], self.say("bonus", 돈=once), self.play("buy")], keep=False)

    # -- 돈: 살아 있으면 조금, 돈줄에 걸치면 더. 한 돈줄에 여럿이 서도 한 번이다 --------------
    def income(self):
        D, R = self.D, self.R
        for (side, unit) in (("citizen", self.civ), ("tagger", self.hero)):
            if R["base"][side]:
                self.add(self.side[side][0], [self.playing, has(ME, unit)], [money(ME, "Add", R["base"][side])])
        twice = [[], [self.is_(PC, "rush", "At least", 1)]] if any(e["kind"] == "double" for e in D.events) else [[]]      # double 사건 동안은 한 번 더 준다
        worker = D.people.get("worker", {}).get("unit")
        for i, p in self.pads["citizen"]:
            for more in twice:
                self.add(self.CIT, [self.playing, *more, at(ME, self.civ, f"pad {i}")], [money(ME, "Add", D.pad_pay(p))])
            self.add(self.CIT, [self.playing, at(ME, self.civ, f"pad {i}")], [self.say("pad", 돈=D.pad_pay(p)), self.play("pad")], keep=False)
        for i, p in self.pads["tagger"]:
            for more in twice:
                self.add(self.TAG, [self.playing, *more, at(ME, self.hero, f"pad {i}")], [money(ME, "Add", D.pad_pay(p))])
                if worker:
                    self.add(self.TAG, [self.playing, *more, at(ME, self.hero, f"pad {i}", "Exactly", 0), at(ME, worker, f"pad {i}")], [money(ME, "Add", D.pad_pay(p))])
            self.add(self.TAG, [self.playing, at(ME, "Men", f"pad {i}")], [self.say("pad", 돈=D.pad_pay(p)), self.play("pad")], keep=False)
        if D.shelter:                                # 시민이 살아 있으면 은신처가 저절로 낫는다. 조금씩 때려서는 못 부수고 한꺼번에 몰아쳐야 한다
            self.add(self.CIT, [self.playing, has(ME, self.civ), self.is_(ME, "mend", "At most", 0)],
                     [*health(ME, D.shelter["unit"], 100), self.put(ME, "mend", "Set To", cycles(D.shelter["heals"]))])
            self.add(self.CIT, [self.is_(ME, "mend", "At least", 1)], [self.put(ME, "mend", "Subtract", 1)])
        self.add(self.ALL, [f'Score("{ME}", Kills, At least, 1)'], [f'Set Score("{ME}", Set To, 0, Kills)', f'Set Score("{ME}", Add, 1, Custom)', *([money(ME, "Add", R["kill"])] if R["kill"] else [])])

    # -- 상점: 고르는 유닛을 비콘에 올리면 산다. 막힌 물건, 모자란 돈, 한도를 먼저 거른다 ---------
    def shops(self):
        for side in SIDES:
            who, _where = self.side[side]
            for i, g in enumerate(self.D.goods[side]):
                spot, unit = f"{side} {i}", self.D.good_unit(side, g)
                here, back = at(ME, self.D.picker, spot), move(ME, self.D.picker, spot, f"{side} wait")
                shut = f"lock{self.locked.index(g['id'])}" if g["id"] in self.locked and side == "citizen" else "jam" if side == "tagger" and "jam" in self.kinds else None
                if shut:
                    self.add(who, [self.playing, here, self.is_(PC, shut, "At least", 1)], [back, self.say("closed"), self.play("poor")])
                self.add(who, [self.playing, here, f'Accumulate("{ME}", At most, {g["price"] - 1}, ore)'], [back, self.say("poor", 값=g["price"]), self.play("poor")])
                if g.get("limit"):
                    self.add(who, [self.playing, here, has(ME, unit, "At least", g["limit"])], [back, self.say("full"), self.play("poor")])
                pay, heard = [back, money(ME, "Subtract", g["price"])], [self.tell(g["say"]), self.play("buy")] if "say" in g and g["kind"] != "gamble" else []
                do = getattr(self, "do_" + g["kind"], None)
                acts = do(side, g, [self.playing, here], pay) if do else [make(ME, unit, g.get("count", 1), self.side[side][1])]
                self.add(who, [self.playing, here], [*pay, *acts, *heard])
                if g["kind"] == "gamble":            # 돈을 낸 다음 동전을 본다
                    luck = [f'Switch("coin {k}", set)' for k in range({2: 1, 4: 2, 8: 3}[g["odds"]])]
                    mine = self.is_(ME, "bet", "Exactly", i + 1)
                    self.add(who, [mine, *luck], [money(ME, "Add", g["win"]), self.put(ME, "bet", "Set To", 0), self.tell(g["say"]), self.play("win")])
                    self.add(who, [mine], [self.put(ME, "bet", "Set To", 0), self.tell(g["miss"]), self.play("poor")])

    def others(self, side):
        return self.TAG if side == "citizen" else self.CIT

    def do_lock(self, side, g, here, pay):           # 막기를 튕겨 낼 것이 있으면 하나 쓰고 헛돈이 된다
        if "guard" in self.kinds:
            self.add(self.TAG, [*here, self.is_(PC, "guard", "At least", 1)], [*pay, self.put(PC, "guard", "Subtract", 1), self.shout(self.words["guarded"], "tease")])
        name = plain(self.D.good_name(self.D.by_id["citizen"][g["target"]]))
        return [self.last(f"lock{self.locked.index(g['target'])}", g["seconds"]), self.last("hold", g["seconds"]), self.shout(self.words["lock"], "tease", 물건=name)]

    def do_jam(self, side, g, here, pay):
        return [self.last("jam", g["seconds"]), self.last("hold", g["seconds"]), self.shout(self.words["jam"], "tease")]

    def do_guard(self, side, g, here, pay):
        return [self.put(PC, "guard", "Add", g["times"])]

    def do_heal(self, side, g, here, pay):
        return health(ME, self.hero, 100, shield=100)

    def do_warp(self, side, g, here, pay):           # 술래를 모두 술래 방으로 돌려보낸다
        return [*[move(p, self.hero, "Anywhere", "den") for p in self.TAG], *[move(PC, u, "Anywhere", "den") for u in self.bosses], self.shout(self.words["warp"], "tease")]

    def do_freeze(self, side, g, here, pay):         # 선 자리를 적어 두고 바퀴마다 그리로 되돌린다
        who = [*[(p, self.hero) for p in self.TAG], *[(PC, u) for u in self.bosses]]
        return [*[follow(p, u, f"froze {n}") for n, (p, u) in enumerate(who)], self.last("frozen", g["seconds"]), self.shout(self.words["freeze"], "tease")]

    def do_shield(self, side, g, here, pay):
        return [self.put(ME, "cover", "Set To", cycles(g["seconds"]))]

    def do_recall(self, side, g, here, pay):
        return [move(ME, self.civ, "Anywhere", "gate"), 'Center View("gate")']

    def do_spy(self, side, g, here, pay):            # 잠깐 시민들의 눈을 빌린다
        return [self.put(ME, "spy", "Set To", cycles(g["seconds"])), *[f'Run AI Script("+Vi{n - 1}")' for n in [*self.D.seats("citizen"), 8]]]

    def do_steal(self, side, g, here, pay):          # 상대마다 빼앗고, 한 사람 몫을 갖는다
        for p in self.side[side][0]:
            i = int(p.split()[1])
            self.add(p, here, [self.shout(self.words["steal"], "tease", 색=plain(self.t["colors"][i - 1]))])
        return [*[money(p, "Subtract", g["money"]) for p in [*self.others(side), *([PC] if side == "tagger" else [])]], money(ME, "Add", g["money"])]

    def do_gamble(self, side, g, here, pay):
        i = self.D.goods[side].index(g)
        return [*[f'Set Switch("coin {k}", randomize)' for k in range(3)], self.put(ME, "bet", "Set To", i + 1)]

    def do_open(self, side, g, here, pay):
        return [self.wreck(g["line"])]

    def do_custom(self, side, g, here, pay):
        return [tokens(a, self.D) for a in g["acts"]]

    def wreck(self, k):
        """길막 한 줄을 없앤다. P12 는 자리를 정한 동작으로만 다룬다."""
        return f'Kill Unit At Location("{NEUTRAL}", "{self.D.d["barrier_kinds"][self.D.barriers[k]["kind"]]["unit"]}", All, "bar {k}")'

    # -- 다 잡힌 사람은 되살아나거나, 빠져서 구경한다 ------------------------------
    def falls(self):
        see = [f'Run AI Script("+Vi{i}")' for i in range(8)]
        shelter = [f'Kill Unit("{ME}", "{self.D.shelter["unit"]}")'] if self.D.shelter else []
        gone = [f'Kill Unit("{ME}", "Men")', *shelter, money(ME, "Set To", 0), *see]
        for i, p in enumerate(self.ALL):
            side, unit, key, text = ("citizen", self.civ, "caught", "out") if p in self.CIT else ("tagger", self.hero, "tagger_down", "tagger_out")
            news = self.shout(self.words[key], "caught", 색=plain(self.t["colors"][i]))
            lost = [self.playing, self.is_(PC, f"seat{i + 1}", "Exactly", SITS), has(p, unit, "Exactly", 0)]
            if side in self.D.back:                  # 되살아날 몫이 있으면 기다린다. 기다리는 동안은 전멸로 세지 않는다
                rest, none = self.D.back[side]["after"], self.is_(ME, "wait", "Exactly", 0)
                self.add(p, [self.is_(ME, "wait", "Exactly", 1)], [make(ME, unit, 1, self.side[side][1]), f'Center View("{self.side[side][1]}")'])
                self.add(p, [self.is_(ME, "wait", "At least", 1)], [self.put(ME, "wait", "Subtract", 1)])
                self.add(p, [*lost, none, self.is_(ME, "lives", "At least", 1)], [self.put(ME, "lives", "Subtract", 1), self.put(ME, "wait", "Set To", cycles(rest)), self.say("back", 초=rest), self.play("caught")])
                self.add(p, [self.is_(ME, "wait", "At least", 1)], [self.put(PC, "away", "Set To", 1)])
                lost = [*lost, none]
            out = self.put(PC, f"seat{i + 1}", "Set To", GONE)
            self.add(p, lost, [*gone, out, news, self.say(text)], keep=False)
            if side not in self.D.back:              # 나간 사람은 자기 트리거가 안 도니 P8 이 대신 알린다. 되살기를 켠 편은 기다리는 사람과 헷갈려 안 알린다
                self.add(PC, lost, [out, news], keep=False)
        for u in (self.hero, self.D.picker, *([self.D.shelter["unit"]] if self.D.shelter else [])):        # 나간 사람이 남긴 것
            self.add(PC, [at(NEUTRAL, u, "Anywhere")], [f'Kill Unit At Location("{NEUTRAL}", "{u}", All, "Anywhere")'])

    # -- 술래가 구석 돈줄에 들어간 사이 입구를 은신처로 막으면 갇힌다. 술래마다 한 번 -------------
    def traps(self):
        for k in range(len(self.D.traps)):
            for n, p in enumerate(self.TAG, 1):
                self.add(self.CIT, [self.playing, self.is_(PC, f"trap{n}", "Exactly", 0), at(p, self.hero, f"nook {k}"), at(ME, self.D.shelter["unit"], f"mouth {k}")],
                         [self.put(PC, f"trap{n}", "Set To", 1), money(p, "Set To", 0), *health(p, self.hero, self.R["trap_left"], f"nook {k}", 0), self.shout(self.words["trap"], "tease")])

    def doors(self):
        unit = self.D.d["barrier_kinds"][0]["unit"]
        self.add(PC, [self.playing, clock(self.D.release)], [f'Remove Unit At Location("{NEUTRAL}", "{unit}", All, "door {k}")' for k in range(len(self.D.d["den_doors"]))], keep=False)
        self.add(self.ALL, [self.playing, clock(self.D.release)], [self.say("release"), self.play("alarm")], keep=False)

    # -- 도중에 일어나는 일(events) ----------------------------------------------
    def happen(self):
        for e in self.D.events:
            when = [self.playing, clock(ticks(e["at"]))]
            self.add(PC, when, [self.shout(e["say"], "alarm")], keep=False)
            getattr(self, "on_" + e["kind"])(e, when)

    def on_say(self, e, when):                       # 알리기만 한다
        pass

    def on_open(self, e, when):
        self.add(PC, when, [self.wreck(k) for k in e["lines"]], keep=False)

    def on_crumble(self, e, when):                   # 새로 지어도 무너진다. 숨기만 해서는 끝까지 못 버틴다
        self.add(PC, when, [f'Kill Unit("{p}", "{self.D.shelter["unit"]}")' for p in self.CIT])

    def gift(self, side, unit, n, when):
        who, where = self.side[side]
        self.add(who, [*when, has(ME, self.civ if side == "citizen" else self.hero)], [make(ME, unit, n, where)], keep=False)

    def on_horde(self, e, when):
        unit = self.D.by_id["tagger"][e["good"]]["unit"]
        self.gift("tagger", unit, e["count"], when)
        self.add(PC, [*when, self.is_(PC, "mode", "Exactly", PC_TAGS)], [make(PC, unit, e["count"], "den")], keep=False)

    def on_gift(self, e, when):
        self.gift(e["side"], self.D.good_unit(e["side"], self.D.by_id[e["side"]][e["good"]]), e["count"], when)

    def on_cash(self, e, when):
        for side in SIDES if e["side"] == "both" else (e["side"],):
            self.add(self.side[side][0], [*when, has(ME, self.civ if side == "citizen" else self.hero)], [money(ME, "Add", e["money"]), self.play("buy")], keep=False)

    def on_double(self, e, when):
        self.add(PC, when, [self.last("rush", e["seconds"])], keep=False)

    def on_reveal(self, e, when):                    # 숨은 곳이 다 드러난다
        self.add(self.ALL, when, [f'Run AI Script("+Vi{i}")' for i in range(8)], keep=False)

    # -- 얼마 동안 이어지는 효과 -------------------------------------------------
    def effects(self):
        if "freeze" in self.kinds:
            who = [*[(p, self.hero) for p in self.TAG], *[(PC, u) for u in self.bosses]]
            self.add(PC, [self.is_(PC, "frozen", "At least", 1)], [move(p, u, "Anywhere", f"froze {n}") for n, (p, u) in enumerate(who)])
        if "spy" in self.kinds:
            off = [f'Run AI Script("-Vi{n - 1}")' for n in [*self.D.seats("citizen"), 8]]
            self.add(self.TAG, [self.is_(ME, "spy", "Exactly", 1), self.is_(PC, "fallen", "Exactly", 0)], off)
            self.add(self.TAG, [self.is_(ME, "spy", "At least", 1)], [self.put(ME, "spy", "Subtract", 1)])
            for e in self.D.events:
                if e["kind"] == "reveal":            # 다 드러난 뒤에는 다시 끄지 않는다
                    self.add(PC, [clock(ticks(e["at"]))], [self.put(PC, "fallen", "Set To", 1)], keep=False)
        beside = self.D.shelter and not self.D.inside
        if beside or "shield" in self.kinds:         # 맞지 않는 시민: 먼저 모두 풀고, 은신처 곁과 보호막을 다시 켠다
            guard = lambda where, on: f'Set Invincibility("{ME}", "{self.civ}", "{where}", {"enabled" if on else "disabled"})'
            self.add(self.CIT, [self.playing], [guard("Anywhere", False)])
            for where in [*[f"pad {i}" for i, _p in self.pads["citizen"]], *[f"home {i}" for i in range(self.D.C)]] if beside else []:
                self.add(self.CIT, [self.playing, at(ME, self.D.shelter["unit"], where)], [guard(where, True)])
            if "shield" in self.kinds:
                self.add(self.CIT, [self.is_(ME, "cover", "At least", 1)], [guard("Anywhere", True), self.put(ME, "cover", "Subtract", 1)])

    # -- 빈 편을 맡은 컴퓨터. think 초마다 누구를 노릴지 다시 정한다 ----------------------
    def pc_mind(self):
        self.due = [self.playing, self.is_(PC, "think", "Exactly", 0)]
        self.add(PC, self.due, [self.put(PC, "pick", "Set To", 0), *[f'Set Switch("dice {k}", randomize)' for k in range(7)]])

    def wave(self, rows, side, mode, people, where, more=lambda i: []):
        """때가 되면 내보낸다. 몇 명이 하든 같은 수다(by_people 을 적었을 때만 다르다). 상대가 방해하는 동안(hold)은 밀린다."""
        for i, w in enumerate(rows):
            unit, when = self.D.by_id[side][w["good"]]["unit"], [self.playing, self.is_(PC, "mode", "Exactly", mode), clock(ticks(w["at"])), self.is_(PC, "hold", "Exactly", 0)]
            for n, many in enumerate(w["by_people"], 1) if "by_people" in w else [(0, w["count"])]:
                if many or more(i):
                    self.add(PC, [*when, *([self.is_(PC, people, "Exactly", n)] if n else [])], [*([make(PC, unit, many, where)] if many else []), *more(i)], keep=False)

    def pc_tagger(self):
        C, mine, D = self.D.d["computer"], self.is_(PC, "mode", "Exactly", PC_TAGS), self.D
        for t in C["taggers"]:
            self.add(PC, [self.playing, mine, clock(D.release), self.is_(PC, "cits", "At least", t["from"])], [make(PC, t["unit"], 1, "den")], keep=False)
        self.wave(C["waves"], "tagger", PC_TAGS, "cits", "den")
        due = [*self.due, mine]
        for i, p in enumerate(self.CIT):             # 살아 있는 사람 가운데 하나를 고른다
            self.add(PC, [*due, has(p, self.civ), self.is_(PC, "pick", "Exactly", 0)], [self.put(PC, "pick", "Set To", i + 1)])
            self.add(PC, [*due, has(p, self.civ), f'Switch("dice {i}", set)'], [self.put(PC, "pick", "Set To", i + 1)])
        for i, p in enumerate(self.CIT):
            chosen = [*due, self.is_(PC, "pick", "Exactly", i + 1)]
            self.add(PC, chosen, [follow(p, self.civ, "prey")])
            if D.inside:                             # 은신처에 든 시민은 못 찾아서 은신처나 돈줄 한가운데를 겨눈다
                self.add(PC, [*chosen, has(p, D.shelter["unit"]), 'Switch("dice 0", set)'], [follow(p, D.shelter["unit"], "prey")])
            for k, _pad in self.pads["citizen"]:
                self.add(PC, [*chosen, at(p, self.civ, f"pad {k}"), 'Switch("dice 1", set)'], [follow(p, self.civ, "prey", f"pad {k}")])
        self.add(PC, due, [f'Order("{PC}", "Men", "Anywhere", "prey", attack)'])
        walls = [(D.d["barrier_kinds"][b["kind"]]["unit"], f"bar {k}", f"front {k}", self.wreck(k)) for k, b in enumerate(D.barriers)]
        walls += [(g["unit"], f"guard {k}", f"near guard {k}", f'Kill Unit At Location("{NEUTRAL}", "{g["unit"]}", All, "guard {k}")') for k, g in enumerate(D.goals) if g["kind"] == "guard"]
        for unit, where, front, wreck in walls:      # 컴퓨터는 중립 건물을 스스로 안 때린다. 그 앞에서 서성이면 부순 것으로 친다
            stuck = [self.playing, mine, at(PC, "Men", front), at(NEUTRAL, unit, where)]
            if where.startswith("guard"):            # 지킬 건물은 머문 시간이 다 합쳐 holds 초가 되어야 무너진다
                holds = cycles(D.goals[int(where.split()[1])]["holds"])
                self.add(PC, stuck, [self.put(PC, "siege", "Add", 1)])
                self.add(PC, [*stuck, self.is_(PC, "siege", "At least", max(1, holds // 2))], [self.shout(self.words["siege"], "alarm")], keep=False)
                self.add(PC, [*stuck, self.is_(PC, "siege", "At least", holds)], [wreck])
                continue
            self.add(PC, stuck, [self.put(PC, "breaks", "Add", 1)])
            self.add(PC, [*stuck, self.is_(PC, "breaks", "At least", cycles(C["breaks"]))],
                     [self.put(PC, "breaks", "Set To", 0), wreck, self.shout(self.words["open"], "alarm")])
        for k, g in enumerate(D.goals):              # 지킬 건물이 있으면 가끔 그리로 간다
            if g["kind"] == "guard":
                self.add(PC, [*due, 'Switch("dice 5", set)', 'Switch("dice 6", set)'], [f'Order("{PC}", "Men", "Anywhere", "guard {k}", attack)'])

    def hides(self):
        """컴퓨터 시민이 숨는 돈줄. 술래 자리에서 먼 차례다."""
        x, y, w, h = self.D.d["den"]
        far = lambda i: -((self.D.pads[i]["rect"][0] - x - w / 2) ** 2 + (self.D.pads[i]["rect"][1] - y - h / 2) ** 2)
        return sorted((i for i, _p in self.pads["citizen"]), key=far)

    def pc_citizens(self):
        C, mine, hides = self.D.d["computer"], self.is_(PC, "mode", "Exactly", PC_HIDES), self.hides()
        for r in range(4):
            dice = [f'Switch("dice {b}", {"set" if r >> b & 1 else "not set"})' for b in (0, 1)]
            self.add(PC, [self.playing, mine, *dice, self.is_(PC, "born", "Exactly", 0)],
                     [*[make(PC, self.civ, 1, f"pad {hides[(r + j) % len(hides)]}") for j in range(C["lives"])], self.put(PC, "born", "Set To", 1)], keep=False)
        # 사람 시민이 목숨을 사듯, 유닛이 나올 때마다 시민도 하나 는다
        self.wave(C["guards"], "citizen", PC_HIDES, "tags", "gate", lambda i: [make(PC, self.civ, 1, f"pad {hides[3 * i % len(hides)]}")])
        for j, k in enumerate(hides if len(hides) > 1 else []):      # 술래가 가까이 오면 다른 돈줄로 달아난다
            for way in (0, 1):
                to = hides[(j + (1 if way else max(1, len(hides) // 2))) % len(hides)]
                for p in self.TAG:
                    self.add(PC, [self.playing, mine, at(p, self.hero, f"alert {k}"), at(PC, self.civ, f"alert {k}"), f'Switch("dice {j % 5}", {"set" if way else "not set"})'],
                             [f'Order("{PC}", "{self.civ}", "alert {k}", "pad {to}", move)'])
        if any(g["kind"] == "money" and g["side"] == "citizen" for g in self.D.goals):
            for i, p in self.pads["citizen"]:
                self.add(PC, [self.playing, mine, at(PC, self.civ, f"pad {i}")], [money(PC, "Add", self.D.pad_pay(p))])
        due = [*self.due, mine]
        for n, p in enumerate(self.TAG):             # 산 술래 하나를 겨눈다
            self.add(PC, [*due, has(p, self.hero), *([f'Switch("dice {n + 1}", set)'] if n else [])], [follow(p, self.hero, "prey")])
            if n:
                self.add(PC, [*due, has(p, self.hero), *[has(q, self.hero, "Exactly", 0) for q in self.TAG[:n]]], [follow(p, self.hero, "prey")])
        for unit in dict.fromkeys(self.D.by_id["citizen"][w["good"]]["unit"] for w in C["guards"]):
            self.add(PC, due, [f'Order("{PC}", "{unit}", "Anywhere", "prey", attack)'])

    # -- 모두에게 알리기 -----------------------------------------------------
    def reader(self):
        for text, (unit, sound) in self.news.items():
            self.add(self.ALL, [f'Deaths("{PC}", "{unit}", At least, 1)', f'Deaths("{ME}", "{unit}", Exactly, 0)'], [text, sound, f'Set Deaths("{ME}", "{unit}", Set To, 1)'])
            self.add(self.ALL, [f'Deaths("{PC}", "{unit}", Exactly, 0)', f'Deaths("{ME}", "{unit}", At least, 1)'], [f'Set Deaths("{ME}", "{unit}", Set To, 0)'])
            self.add(PC, [f'Deaths("{PC}", "{unit}", At least, 1)'], [f'Set Deaths("{PC}", "{unit}", Subtract, 1)'])

    # -- 끝. 반드시 하나로 끝난다 ----------------------------------------------
    def ending(self):
        none, over = (lambda who, unit: has(who, unit, "Exactly", 0)), lambda conds, phase: self.add(PC, [self.playing, *conds], [self.put(PC, "phase", "Set To", phase)], keep=False)
        waits = [self.is_(PC, "away", "Exactly", 0)] if self.D.back else []      # 되살아날 사람이 있으면 전멸이 아니다
        over([*waits, *[none(p, self.civ) for p in [*self.CIT, PC]]], CATCH)
        # 컴퓨터 술래는 풀려나는 때에 생긴다. 그 전에 세면 시작하자마자 끝난다
        over([clock(self.D.release - 5), *waits, *[none(p, self.hero) for p in self.TAG], *[none(PC, u) for u in self.bosses]], KILL)
        for k, g in enumerate(self.D.goals):
            if g["kind"] == "guard":
                over([at(NEUTRAL, g["unit"], f"guard {k}", "Exactly", 0)], GOAL_T)
            else:
                for p in self.side[g["side"]][0]:
                    over([f'Accumulate("{p}", At least, {g["amount"]}, ore)'], GOAL_C if g["side"] == "citizen" else GOAL_T)
                if g["side"] == "citizen":           # 컴퓨터 시민도 모은다
                    over([self.is_(PC, "mode", "Exactly", PC_HIDES), f'Accumulate("{PC}", At least, {self.D.d["computer"].get("goal", g["amount"])}, ore)'], GOAL_C)
        over([clock(0)], TIME)
        # 이긴 사람과 진 사람이 모두 같은 바퀴에 끝나야 한다. 한 사람이라도 먼저 이기면 게임이 나머지를 모두 패배로 친다
        self.add(PC, [self.is_(PC, "phase", "At least", KILL)], [self.put(PC, "curtain", "Add", 1)])
        late = self.CIT if self.R["timeout"] == "citizen" else self.TAG
        for phase, key, good in ((KILL, "kill", self.CIT), (TIME, "time", late), (CATCH, "catch", self.TAG), *([(GOAL_C, "goal", self.CIT), (GOAL_T, "goal", self.TAG)] if self.D.goals else [])):
            for who in (self.CIT, self.TAG):
                win, when = who is good, self.is_(PC, "phase", "Exactly", phase)
                self.add(who, [when], [self.say(("win_" if win else "lose_") + key), self.play("win" if win else "lose")], keep=False)
                self.add(who, [when, self.is_(PC, "curtain", "At least", cycles(5))], ["Victory()" if win else "Defeat()"], keep=False)

    def tick(self):
        lasting = [k for k, on in (("jam", "jam" in self.kinds), ("hold", self.kinds & {"jam", "lock"}), ("rush", True), ("frozen", "freeze" in self.kinds)) if on]
        for key in (*lasting, *[f"lock{i}" for i in range(len(self.locked))]):
            self.add(PC, [self.is_(PC, key, "At least", 1)], [self.put(PC, key, "Subtract", 1)])
        if self.D.back:
            self.add(PC, [], [self.put(PC, "away", "Set To", 0)])
        # 먼저 채우고 나서 뺀다. 거꾸로 하면 0 인 채로 다음 바퀴를 맞지 못해 컴퓨터가 한 번만 생각한다
        self.add(PC, self.due, [self.put(PC, "think", "Set To", cycles(self.D.d["computer"]["think"]))])
        self.add(PC, [self.is_(PC, "think", "At least", 1)], [self.put(PC, "think", "Subtract", 1)])
