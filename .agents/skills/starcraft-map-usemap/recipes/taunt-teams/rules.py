"""트리거. 위에서 아래로 돌고 P1 → P8 차례다. 순서에 뜻이 있다(NOTES.md '핵심 트리거').

물건이 하는 일은 `do_<kind>`, 도중에 일어나는 일은 `on_<kind>` 하나씩이다. 새 일을 더하려면 design.KINDS / EVENTS 에 이름과 칸을 적고 여기에 같은 이름의 함수를 둔다."""
from __future__ import annotations

import re

from design import HT, INSIDES, SIDES, bulk, cycles, plain, rich, shots, ticks

class Host(str):
    """판의 값을 맡고 모두를 대신해 도는 자리. 사람이 앉은 P8 과 글자는 같아도 다른 것이라 `is` 로 가린다."""


ME, PC, NEUTRAL = "Current Player", Host("Player 8"), "Player 12"
SEP = "\n\n//" + "-" * 65 + "//\n\n"
WAITING, PLAY, KILL, TIME, CATCH, GOAL_C, GOAL_T = range(7)     # phase: 술래를 다 잡음 / 시계가 끝남 / 시민을 다 잡음 / 시민이나 술래가 다른 목표를 이룸
ALONE = 7                                            # 사람 여덟 판에서 한 편이 처음부터 비었다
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
        "Arcturus Mengsk (Battlecruiser)", "Aldaris (Templar)", "Tassadar (Templar)", "Protoss Reaver", "Warbringer (Reaver)", "Zeratul (Dark Templar)", "Protoss Dark Templar",
        # 이 레시피가 놓지 않는 건물과 장치. 나는 유닛을 많이 팔아 위의 칸이 모자랄 때 쓴다
        "Terran Refinery", "Terran Physics Lab", "Terran Nuclear Silo", "Zerg Defiler Mound", "Zerg Queen's Nest", "Zerg Ultralisk Cavern", "Zerg Extractor", "Protoss Robotics Facility",
        "Protoss Assimilator", "Protoss Observatory", "Protoss Citadel of Adun", "Protoss Shield Battery", "Left Pit Door", "Right Pit Door", "Left Upper Level Door", "Right Upper Level Door",
        "Left Wall Flame Trap", "Left Wall Missile Trap", "Right Wall Flame Trap", "Right Wall Missile Trap", "Floor Gun Trap", "Floor Missile Trap"]
ON_PC = ["phase", "mode", "cits", "tags", "think", "pick", "breaks", "guard", "jam", "hold", "born", "curtain", "rush", "frozen", "away", "fallen", "siege", "locks", *[f"{k}{i}" for k in ("hurt", "flee", "left") for i in range(3)],
         *[f"seat{i}" for i in range(1, 9)], *[f"trap{i}" for i in range(1, 7)], *[f"lock{i}" for i in range(3)]]
ON_ME = ["mend", "lives", "wait", "cover", "spy", "bet"]
NO_PC = {"mode", "cits", "tags", "think", "pick", "breaks", "born", "siege"}      # 컴퓨터가 없으면 안 쓰는 칸


class Shared(str):
    """사람 여덟 판의 공용 값. 맡길 컴퓨터가 없어 모두가 제 칸에 같은 값을 들고 있다. 글자 그대로는 제 칸에만 적고, all 은 모두의 칸에 적는다."""

    def __new__(cls, text):
        self = super().__new__(cls, text.replace(PC, ME))
        self.all = [text.replace(PC, f"Player {n}") for n in range(1, 9)]
        return self


def trig(who, conds, acts, keep=True, own=False):
    """own: 모두가 저마다 돌리는 트리거. 공용 값을 제 칸에만 적는다."""
    who = [who] if isinstance(who, str) else who
    acts = [x for a in acts for x in (a.all if isinstance(a, Shared) and not own else [a])] + (["Preserve Trigger()"] if keep else [])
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


def after(D, seconds):
    """시작하고 그만큼 지났다. 시계가 있으면 시계로, 없거나 시계가 끝난 뒤면 지난 시간으로 본다."""
    return clock(D.limit - seconds) if D.limit is not None and seconds <= D.limit else f"Elapsed Time(At least, {seconds})"


def money(who, how, n):
    return f'Set Resources("{who}", {how}, {n}, ore)'


def afford(n):
    return f'Accumulate("{ME}", At least, {n}, ore)'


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
    used = {u for _w, u, *_ in D.specs()} | {g["show"] for r in D.goods.values() for g in r if g["kind"] in ("lock", "guard")} | {D.picker, *([D.shelter["unit"]] if D.shelter else [])}
    used |= {b for s in SIDES for b in (*D.works(s), *D.needs(s), *D.power(s))} | ({"Protoss Pylon"} if D.powered() else set())
    cast = {k for r in (*D.goods.values(), *D.combos.values()) for g in r for k in g.get("spells", [])}      # 마법이 만들고 지우는 것
    used |= {u for k, u in (("다크 스웜", "Dark Swarm"), ("디스럽션 웹", "Disruption Field"), ("브루들링", "Zerg Broodling")) if k in cast}
    if D.full:
        used |= {INSIDES[u] for u in used if u in INSIDES}
    if D.shelter and D.shelter["unit"] == HT or any("Zerg Lair" in D.needs(s) for s in SIDES):        # 업그레이드에 필요한 레어 둘레에 애벌레가 생기고 저절로 죽기도 한다
        used |= {"Zerg Larva", "Zerg Egg", "Zerg Overlord"}
    free = [u for u in FREE if u not in used]
    on = {"seat": D.C + D.T, "trap": D.T if D.traps else 0, "lock": sum(g["kind"] == "lock" and "seconds" in g for g in D.goods["tagger"])}      # 안 쓰는 칸은 알리는 데 쓴다
    bosses = len(D.computer["taggers"]) if D.retreat["times"] else 0
    mine = [v for v in ON_PC if (v[:4] not in ("hurt", "flee", "left") or int(v[4:]) < bosses) and (v != "locks" or D.locks) and (v.rstrip("0123456789") not in on or int(v[4:]) < on[v[:4]] + (v[:4] != "lock") or v == "locks")]
    if D.full:                                       # 공용 값과 제 값이 모두 제 칸에 있으니 유닛이 하나도 안 겹쳐야 한다
        kinds = {g["kind"] for r in D.goods.values() for g in r}
        idle = NO_PC | {v for v, on in (("guard", "guard" in kinds and not D.locks), ("jam", "jam" in kinds), ("hold", "jam" in kinds or any("seconds" in g for g in D.goods["tagger"] if g["kind"] == "lock")), ("rush", any(e["kind"] == "double" for e in D.events)),
            ("frozen", "freeze" in kinds), ("away", D.back), ("fallen", "spy" in kinds)) if not on}
        mine = [v for v in mine if v not in idle] + ["sure"] + ([] if len(D.back) == 2 else [f"late{i}" for i in range(1, 9)])
        mine += [v for v, on in (("mend", D.shelter), ("lives", D.back), ("wait", D.back), ("cover", "shield" in kinds), ("spy", "spy" in kinds), ("bet", "gamble" in kinds)) if on]
        return dict(zip(mine, free)), free[len(mine):]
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
        self.locked = list(dict.fromkeys(g["target"] for g in D.goods["tagger"] if g["kind"] == "lock" and "seconds" in g))      # 막힐 수 있는 시민 물건
        self.kinds = {g["kind"] for r in D.goods.values() for g in r}
        self.full = D.full
        self.bosses = [t["unit"] for t in D.computer["taggers"]]
        self.var, self.spare = names(D)
        self.news, self.out, self.presets = {}, [], D.presets()

    # -- 짧은 말 ----------------------------------------------------------
    def is_(self, who, var, how, n):
        return f'Deaths("{ME if self.full and who is PC else who}", "{self.var[var]}", {how}, {n})'

    def put(self, who, var, how, n):
        text = f'Set Deaths("{who}", "{self.var[var]}", {how}, {n})'
        return Shared(text) if self.full and who is PC else text

    def tell(self, text, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(text, **self.values, **more)

    def say(self, key, **more):
        return self.tell(self.words[key], **more)

    def play(self, key):
        path, ms = self.D.d["sounds"][key]
        return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)

    def add(self, who, *a, **k):
        """컴퓨터가 없으면 컴퓨터가 돌리던 트리거를 모두가 저마다 돌린다. 한 사람이 나가도 나머지가 이어 간다."""
        own = self.full and who is PC
        self.out.append(trig(self.ALL if own else who, *a, own=own, **k))

    def shout(self, text, sound, **more):
        """모두에게 알린다. 같은 말은 같은 칸을 쓴다."""
        said = self.tell(text, **more)
        if said not in self.news:
            if len(self.news) >= len(self.spare):
                raise SystemExit("모두에게 알릴 일이 너무 많습니다. events 나 같은 종류의 물건을 줄이세요.")
            self.news[said] = (self.spare[len(self.news)], self.play(sound))
        text = f'Set Deaths("{PC}", "{self.news[said][0]}", Set To, 2)'
        return Shared(text) if self.full else text

    def after(self, seconds):
        return after(self.D, seconds)

    def birth(self, unit, spec, where):
        """물건으로 산 유닛을 낸다. 처음 마나나 격납고를 정했으면 프리셋을 쓴다."""
        n, key = spec.get("count", 1), (spec.get("energy", 100), spec.get("hangar", 0))
        if "energy" in spec or "hangar" in spec:
            return f'Create Unit with Properties("{ME}", "{unit}", {n}, "{where}", {self.presets.index(key) + 1})'
        return make(ME, unit, n, where)

    def last(self, var, seconds):
        return self.put(PC, var, "Set To", cycles(seconds))

    playing = property(lambda self: self.is_(PC, "phase", "Exactly", PLAY))

    def build(self):
        for step in (self.setup, self.keep, self.income, self.shops, self.tokens, self.portals, self.loot, self.falls, self.traps, self.doors, self.happen, self.effects, self.pc_mind, self.pc_tagger, self.pc_citizens,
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
            self.add(who, [], [*([self.put(PC, n, "Add", 1)] if n in self.var else []), money(ME, "Set To", R["start"][side]), *[f'Set Alliance Status("{p}", Ally)' for p in who],
                               *[f'Set Alliance Status("{p}", Enemy)' for p in [*foes, *([] if self.full else [PC])]], f'Set Mission Objectives("{rich(self.t[goals], **self.values)}")',
                               *([board] if board else []), *([self.put(ME, "lives", "Set To", D.back[side]["times"])] if side in D.back else []), self.say(hello)], keep=False)
        for i, p in enumerate(self.ALL, 1):          # 앉은 사람이 자기 자리를 켠다. 빈자리는 0 으로 남는다
            self.add(p, [], [self.put(PC, f"seat{i}", "Set To", SITS)], keep=False)
        if self.full:                                # 누가 앉았는지는 한 바퀴가 다 돌아야 안다. 놀이는 둘째 바퀴부터다(tick)
            if D.limit is not None:
                self.add(PC, [], [f"Set Countdown Timer(Set To, {D.limit})"], keep=False)
            return
        self.add(PC, [], [*[f'Set Alliance Status("{p}", Enemy)' for p in self.ALL], *([f"Set Countdown Timer(Set To, {D.limit})"] if D.limit is not None else []), self.put(PC, "phase", "Set To", PLAY),
                          self.put(PC, "mode", "Set To", BOTH)], keep=False)
        self.add(PC, [self.is_(PC, "tags", "Exactly", 0)], [self.put(PC, "mode", "Set To", PC_TAGS)], keep=False)
        self.add(PC, [self.is_(PC, "cits", "Exactly", 0)], [self.put(PC, "mode", "Set To", PC_HIDES)], keep=False)
        self.add(self.CIT, [self.is_(PC, "mode", "Exactly", PC_TAGS)], [self.say("computer_tagger")], keep=False)
        self.add(self.TAG, [self.is_(PC, "mode", "Exactly", PC_HIDES)], [self.say("computer_citizen")], keep=False)

    # -- 유닛마다 맵이 챙겨야 하는 것 ------------------------------------------------
    def keep(self):
        """상점을 벗어난 것을 되돌리고, 나는 술래를 풀려날 때까지 방에 두고, 탄을 쏘는 유닛의 탄을 채운다."""
        D = self.D
        for side, units in D.yard().items():
            for u in units:
                who = self.ALL if u != D.picker else self.side[side][0]
                self.add(who, [self.playing, has(ME, u), at(ME, u, f"{side} yard", "Exactly", 0)], [move(ME, u, "Anywhere", f"{side} wait")])
        if D.fliers_hold():
            early = f"Countdown Timer(At least, {D.limit - D.release + 1})" if D.limit is not None else f"Elapsed Time(At most, {D.release - 1})"
            self.add(self.TAG, [self.playing, early, has(ME, self.hero), at(ME, self.hero, "lair", "Exactly", 0)], [move(ME, self.hero, "Anywhere", "den")])
        for _w, u, s, _n in D.specs():
            if u in INSIDES and "hangar" not in s:
                self.add([*self.ALL, *([] if self.full else [PC])], [self.playing, has(ME, u)], [f'Modify Unit Hanger Count("{ME}", "{u}", {8 if "Carrier" in u else 5}, 0, "Anywhere")'])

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

    # -- 상점: 고르는 유닛을 비콘에 올리면 산다. 막힌 물건과 한도를 먼저 거른다. 돈이 모자라면 말없이 그대로 있다가 모이는 순간 산다. 사면 제자리로 보내 하나씩만 산다 ---
    def shops(self):
        for side in SIDES:
            who, _where = self.side[side]
            for i, g in enumerate(self.D.goods[side]):
                spot, unit = f"{side} {i}", self.D.good_unit(side, g)
                here, back = at(ME, self.D.picker, spot), move(ME, self.D.picker, spot, f"{side} wait")
                shut = f"lock{self.locked.index(g['id'])}" if g["id"] in self.locked and side == "citizen" else "jam" if side == "tagger" and "jam" in self.kinds else None
                if shut:
                    self.add(who, [self.playing, here, self.is_(PC, shut, "At least", 1)], [back, self.say("closed"), self.play("poor")])
                if self.D.once:                      # 진열한 것이 없으면 영영 못 산다
                    self.add(who, [self.playing, here, self.sold_out(side, i)], [back, self.say("closed"), self.play("poor")])
                if "rise" in g:                      # 쓸 때마다 값이 오른다. 두 술래가 함께 센다
                    self.rising(side, i, g, here, back)
                    continue
                ready = [self.playing, here, afford(g["price"])]
                for c in self.D.combos[side]:        # 다른 유닛을 가진 채 사면 대신 나온다. 물건의 한도보다 먼저 본다
                    if c["buy"] == g["id"]:
                        self.combo(side, c, g, here, back)
                if g.get("limit"):
                    self.add(who, [self.playing, here, has(ME, unit, "At least", g["limit"])], [back, self.say("full"), self.play("poor")])
                pay, heard = [back, money(ME, "Subtract", g["price"])], [self.tell(g["say"]), self.play("buy")] if "say" in g and g["kind"] != "gamble" else []
                do = getattr(self, "do_" + g["kind"], None)
                acts = do(side, g, ready, pay) if do else [self.birth(unit, g, self.side[side][1])]
                self.add(who, ready, [*pay, *acts, *heard])
                if g["kind"] == "gamble":            # 돈을 낸 다음 동전을 본다
                    luck = [f'Switch("coin {k}", set)' for k in range({2: 1, 4: 2, 8: 3}[g["odds"]])]
                    mine = self.is_(ME, "bet", "Exactly", i + 1)
                    self.add(who, [mine, *luck], [money(ME, "Add", g["win"]), self.put(ME, "bet", "Set To", 0), self.tell(g["say"]), self.play("win")])
                    self.add(who, [mine], [self.put(ME, "bet", "Set To", 0), self.tell(g["miss"]), self.play("poor")])

    def stand(self, side, i):
        return self.D.show(side, self.D.goods[side][i]), f"{side} stand {i}"

    def sold_out(self, side, i):
        return at(NEUTRAL, *self.stand(side, i), "Exactly", 0)

    def clear(self, side, i):
        """진열한 것을 없앤다. 그 물건은 다시 못 산다."""
        unit, where = self.stand(side, i)
        return f'Kill Unit At Location("{NEUTRAL}", "{unit}", All, "{where}")'

    def combo(self, side, c, g, here, back):
        who, where = self.side[side]
        ids = self.D.by_id[side]
        have = [has(ME, self.D.good_unit(side, ids[k])) for k in c["with"]] + [has(ME, self.D.good_unit(side, ids[u["id"]]), "At least", u["count"]) for u in c.get("uses", [])]
        if c.get("limit"):
            self.add(who, [self.playing, here, *have, has(ME, c["unit"], "At least", c["limit"])], [back, self.say("full"), self.play("poor")])
        spent = [f'Kill Unit At Location("{ME}", "{self.D.good_unit(side, ids[u["id"]])}", {u["count"]}, "Anywhere")' for u in c.get("uses", [])]
        self.add(who, [self.playing, here, *have, afford(g["price"])], [back, money(ME, "Subtract", g["price"]), *spent, self.birth(c["unit"], c, where), self.tell(c["say"]), self.play("win")])

    def rising(self, side, i, g, here, back):
        """막는 표: 값이 쓴 수만큼 오른다. 물건 수보다 많이 쓸 일은 없다."""
        who = self.side[side][0]
        for n in range(len(self.D.goods["citizen"]) + 1):
            cost, now = g["price"] + g["rise"] * n, self.is_(PC, "locks", "Exactly" if n < len(self.D.goods["citizen"]) else "At least", n)
            self.add(who, [self.playing, here, now, afford(cost)], [back, money(ME, "Subtract", cost), *self.do_lock(side, g, [], []), self.tell(g["say"]), self.play("buy")])

    def token(self, g):
        """시민 상점에 표를 낸다. 상점은 다른 땅과 떨어져 있어 걸어서는 못 나간다."""
        return [make(ME, g["show"], 1, "citizen wait"), f'Set Invincibility("{ME}", "{g["show"]}", "Anywhere", enabled)', 'Center View("citizen wait")']

    def tokens(self):
        """표를 물건 위로 옮기면: 막는 표는 그 물건을 영영 없애고, 지키는 표는 그 물건을 다시는 안 막히게 한다."""
        D, block = self.D, next(iter(self.D.locks.values()), None)
        save = next((g for g in D.goods["citizen"] if g["kind"] == "guard"), None) if block else None
        for i, g in enumerate(D.goods["citizen"] if block else []):
            unit, where = self.stand("citizen", i)
            name, here = plain(D.good_name(g)), at(NEUTRAL, unit, where)
            used = lambda t: f'Remove Unit At Location("{ME}", "{t["show"]}", 1, "{where}")'
            if save:
                self.add(self.CIT, [self.playing, at(ME, save["show"], where), here, f'Switch("safe {i}", not set)'], [used(save), f'Set Switch("safe {i}", set)', self.say("saved", 물건=name), self.play("win")])
                self.add(self.TAG, [self.playing, at(ME, block["show"], where), f'Switch("safe {i}", set)'], [move(ME, block["show"], where, "citizen wait"), self.say("guarded"), self.play("poor")])
            self.add(self.TAG, [self.playing, at(ME, block["show"], where), here], [used(block), self.clear("citizen", i), self.shout(self.words["lock"], "tease", 물건=name)])

    def portals(self):
        """포탈 건물에 닿은 유닛을 옮긴다. 한쪽으로만 간다. 길막에 묶인 포탈은 그 길막이 없어져야 열린다."""
        for k, p in enumerate(self.D.portals):
            shut = [at(NEUTRAL, self.D.d["barrier_kinds"][self.D.barriers[p["line"]]["kind"]]["unit"], f"bar {p['line']}", "Exactly", 0)] if "line" in p else []
            self.add(self.ALL if p["side"] == "both" else self.side[p["side"]][0], [self.playing, *shut, at(ME, "Men", f"portal {k}")], [move(ME, "Men", f"portal {k}", f"exit {k}"), f'Center View("exit {k}")'])

    def loot(self):
        """한 번뿐인 돈. 줍는 것은 먼저 닿은 사람이, 부수는 것은 부순 사람이 갖는다."""
        broken = {}
        for k, r in enumerate(self.D.loot):
            got = [money(ME, "Add", r["money"]), self.say("loot", 돈=r["money"]), self.play("buy")]
            if r["how"] == "pick":
                self.add(self.ALL, [self.playing, at(ME, "Men", f"loot {k}"), at(NEUTRAL, r["unit"], f"loot {k}")], [*got, f'Remove Unit At Location("{NEUTRAL}", "{r["unit"]}", All, "loot {k}")'])
            else:                                    # 몇 번째로 부순 것인지 세어 한 번씩 준다
                broken[r["unit"]] = broken.get(r["unit"], 0) + 1
                self.add(self.ALL, [self.playing, f'Kill("{ME}", "{r["unit"]}", At least, {broken[r["unit"]]})'], got, keep=False)

    def others(self, side):
        return self.TAG if side == "citizen" else self.CIT

    def do_lock(self, side, g, here, pay):
        if "seconds" not in g:                       # 원본: 표를 받아 막을 물건까지 손으로 옮긴다
            return [*self.token(g), self.put(PC, "locks", "Add", 1)]
        # 막기를 튕겨 낼 것이 있으면 하나 쓰고 헛돈이 된다
        if "guard" in self.kinds:
            self.add(self.TAG, [*here, self.is_(PC, "guard", "At least", 1)], [*pay, self.put(PC, "guard", "Subtract", 1), self.shout(self.words["guarded"], "tease")])
        name = plain(self.D.good_name(self.D.by_id["citizen"][g["target"]]))
        return [self.last(f"lock{self.locked.index(g['target'])}", g["seconds"]), self.last("hold", g["seconds"]), self.shout(self.words["lock"], "tease", 물건=name)]

    def do_jam(self, side, g, here, pay):
        return [self.last("jam", g["seconds"]), self.last("hold", g["seconds"]), self.shout(self.words["jam"], "tease")]

    def do_guard(self, side, g, here, pay):
        if "times" not in g:
            return self.token(g)
        return [self.put(PC, "guard", "Add", g["times"])]

    def do_raze(self, side, g, here, pay):           # 상대의 업그레이드 건물을 모두 부순다. 한 판에 한 번이다
        foe = "tagger" if side == "citizen" else "citizen"
        return [*[f'Kill Unit("{p}", "{w}")' for p in self.others(side) for w in self.D.works(foe)], self.clear(side, self.D.goods[side].index(g)), self.shout(self.words["raze"], "alarm", 편=plain(self.t[foe + "s"]))]

    def do_drain(self, side, g, here, pay):          # 상대의 마나를 영영 없앤다. 조합으로 나온 유닛은 그대로다
        foe = "tagger" if side == "citizen" else "citizen"
        return [f'Set Switch("dry {foe}", set)', self.clear(side, self.D.goods[side].index(g)), self.shout(self.words["drain"], "alarm", 편=plain(self.t[foe + "s"]))]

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
        return [self.put(ME, "spy", "Set To", cycles(g["seconds"])), *[f'Run AI Script("+Vi{n - 1}")' for n in [*self.D.seats("citizen"), *([] if self.full else [8])]]]

    def do_steal(self, side, g, here, pay):          # 상대마다 빼앗고, 한 사람 몫을 갖는다
        for p in self.side[side][0]:
            i = int(p.split()[1])
            self.add(p, here, [self.shout(self.words["steal"], "tease", 색=plain(self.t["colors"][i - 1]))])
        return [*[money(p, "Subtract", g["money"]) for p in [*self.others(side), *([PC] if side == "tagger" and not self.full else [])]], money(ME, "Add", g["money"])]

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
                self.add(p, [self.is_(ME, "wait", "At least", 1)], [self.put(PC, "away", "Set To", 2 if self.full else 1)])
                lost = [*lost, none]
            out = self.put(PC, f"seat{i + 1}", "Set To", GONE)
            self.add(p, lost, [*gone, out, news, self.say(text)], keep=False)
            if side not in self.D.back:              # 나간 사람은 자기 트리거가 안 도니 P8 이 대신 알린다. 되살기를 켠 편은 기다리는 사람과 헷갈려 안 알린다
                if self.full:                        # 먼저 도는 사람이 본인보다 앞서 알아채면 본인이 정리를 못 한다. 한 바퀴를 기다려도 그대로면 나간 것이다
                    self.add(PC, [*lost, self.is_(ME, f"late{i + 1}", "At least", 1)], [out, news], keep=False)
                    self.add(PC, lost, [self.put(ME, f"late{i + 1}", "Set To", 1)], keep=False)
                else:
                    self.add(PC, lost, [out, news], keep=False)
        sells_self = any(g["kind"] == "life" for g in self.D.goods["tagger"])      # 술래를 팔면 진열한 술래가 P12 다. 지우지 않는다
        for u in (*(() if sells_self else (self.hero,)), self.D.picker, *([self.D.shelter["unit"]] if self.D.shelter else [])):        # 나간 사람이 남긴 것
            self.add(PC, [at(NEUTRAL, u, "Anywhere")], [f'Kill Unit At Location("{NEUTRAL}", "{u}", All, "Anywhere")'])

    # -- 술래가 구석 돈줄에 들어간 사이 입구를 은신처로 막으면 갇힌다. 술래마다 한 번 -------------
    def traps(self):
        for k in range(len(self.D.traps)):
            for n, p in enumerate(self.TAG, 1):
                self.add(self.CIT, [self.playing, self.is_(PC, f"trap{n}", "Exactly", 0), at(p, self.hero, f"nook {k}"), at(ME, self.D.shelter["unit"], f"mouth {k}")],
                         [self.put(PC, f"trap{n}", "Set To", 1), money(p, "Set To", 0), *health(p, self.hero, self.R["trap_left"], f"nook {k}", 0), self.shout(self.words["trap"], "tease")])

    def doors(self):
        unit = self.D.d["barrier_kinds"][0]["unit"]
        self.add(PC, [self.playing, self.after(self.D.release)], [f'Remove Unit At Location("{NEUTRAL}", "{unit}", All, "door {k}")' for k in range(len(self.D.d["den_doors"]))], keep=False)
        self.add(self.ALL, [self.playing, self.after(self.D.release)], [self.say("release"), self.play("alarm")], keep=False)

    # -- 도중에 일어나는 일(events) ----------------------------------------------
    def happen(self):
        for e in self.D.events:
            when = [self.playing, self.after(self.D.since(e["at"]))]
            self.add(PC, when, [self.shout(e["say"], "alarm")], keep=False)
            getattr(self, "on_" + e["kind"])(e, when)

    def on_say(self, e, when):                       # 알리기만 한다
        pass

    def on_open(self, e, when):
        self.add(PC, when, [self.wreck(k) for k in e["lines"]], keep=False)

    def on_crumble(self, e, when):                   # 원본에는 없다. 설계가 고를 때만 켜진다. 새로 지어도 무너진다
        self.add(PC, when, [f'Kill Unit("{p}", "{self.D.shelter["unit"]}")' for p in self.CIT])

    def gift(self, side, unit, n, when):
        who, where = self.side[side]
        self.add(who, [*when, has(ME, self.civ if side == "citizen" else self.hero)], [make(ME, unit, n, where)], keep=False)

    def on_horde(self, e, when):
        unit = self.D.by_id["tagger"][e["good"]]["unit"]
        self.gift("tagger", unit, e["count"], when)
        if not self.full:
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
            off = [f'Run AI Script("-Vi{n - 1}")' for n in [*self.D.seats("citizen"), *([] if self.full else [8])]]
            self.add(self.TAG, [self.is_(ME, "spy", "Exactly", 1), self.is_(PC, "fallen", "Exactly", 0)], off)
            self.add(self.TAG, [self.is_(ME, "spy", "At least", 1)], [self.put(ME, "spy", "Subtract", 1)])
            for e in self.D.events:
                if e["kind"] == "reveal":            # 다 드러난 뒤에는 다시 끄지 않는다
                    self.add(PC, [self.after(self.D.since(e["at"]))], [self.put(PC, "fallen", "Set To", 1)], keep=False)
        for side in SIDES:
            units = list(dict.fromkeys(g["unit"] for g in self.D.goods[side] if g.get("spells")))
            if units and any(g["kind"] == "drain" for g in self.D.goods["tagger" if side == "citizen" else "citizen"]):
                self.add(self.side[side][0], [self.playing, f'Switch("dry {side}", set)'], [f'Modify Unit Energy("{ME}", "{u}", 0, 0, "Anywhere")' for u in units])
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
        if self.full:
            return
        self.due = [self.playing, self.is_(PC, "think", "Exactly", 0)]
        self.add(PC, self.due, [self.put(PC, "pick", "Set To", 0), *[f'Set Switch("dice {k}", randomize)' for k in range(7)]])

    def wave(self, rows, side, mode, people, where, more=lambda i: []):
        """때가 되면 내보낸다. 몇 명이 하든 같은 수다(by_people 을 적었을 때만 다르다). 상대가 방해하는 동안(hold)은 밀린다."""
        for i, w in enumerate(rows):
            unit, when = self.D.by_id[side][w["good"]]["unit"], [self.playing, self.is_(PC, "mode", "Exactly", mode), self.after(self.D.since(w["at"])), self.is_(PC, "hold", "Exactly", 0)]
            if side == "citizen" and self.D.locks:   # 영영 막힌 물건은 컴퓨터 시민에게도 안 나온다
                when.append(at(NEUTRAL, *self.stand(side, self.D.goods[side].index(self.D.by_id[side][w["good"]]))))
            for n, many in enumerate(w["by_people"], 1) if "by_people" in w else [(0, w["count"])]:
                if many or more(i):
                    self.add(PC, [*when, *([self.is_(PC, people, "Exactly", n)] if n else [])], [*([make(PC, unit, many, where)] if many else []), *more(i)], keep=False)

    def pc_tagger(self):
        if self.full:
            return
        C, mine, D = self.D.d["computer"], self.is_(PC, "mode", "Exactly", PC_TAGS), self.D
        for t in C["taggers"]:
            self.add(PC, [self.playing, mine, self.after(D.release), self.is_(PC, "cits", "At least", t["from"])], [make(PC, t["unit"], 1, "den")], keep=False)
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
        for n, t in enumerate(C["taggers"] if D.retreat["times"] else []):
            self.retreat(n, t, mine)

    def retreat(self, n, t, mine):
        """다친 컴퓨터 술래가 술래 방으로 물러나 쉬고 다시 나온다. 트리거로는 유닛의 체력을 못 읽는다(EUD 를 써야 한다).
        그래서 둘레 여섯 칸의 시민 유닛이 모두 맞힌다고 치고 맞은 양을 어림한다. 모의에서는 실제 체력이 대개 30~58% 일 때 물러났다(left 35). 다 나은 뒤에는 체력을 정해 주므로 어림도 그때 다시 맞는다."""
        D, R, unit = self.D, self.D.retreat, t["unit"]
        alive, whole = [self.playing, mine, has(PC, unit)], t["hp"] + t.get("shields", 0)
        fled, hurt, left = f"flee{n}", f"hurt{n}", f"left{n}"
        self.add(PC, [mine, self.playing], [self.put(PC, left, "Set To", R["times"])], keep=False)
        self.add(PC, alive, [follow(PC, unit, f"boss {n}")])
        seen = {}
        for _w, u, s, _name in D.specs():
            if s.get("damage") and any(u == g.get("unit") for g in [*D.goods["citizen"], *D.combos["citizen"]]):
                cool, hits, kind = shots(u)
                factor = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1)}[kind][bulk(unit) - 1]
                seen[u] = max(.5, (s["damage"] - t.get("armor", 0)) * factor) * hits * 31 / cool
        for u, each in seen.items():                 # 몇 기인지는 못 세고 몇 기 이상인지만 안다. 칸을 나눠 더한다
            last = 0
            for many in (1, 2, 3, 4, 6, 8, 12, 16, 24):
                self.add(PC, [*alive, at("Foes", u, f"boss {n}", "At least", many)], [self.put(PC, hurt, "Add", max(1, round(each * (many - last))))])
                last = many
        self.add(PC, [*alive, self.is_(PC, fled, "Exactly", 0), self.is_(PC, left, "At least", 1), self.is_(PC, hurt, "At least", round(whole * (100 - R["left"]) / 100))],
                 [self.put(PC, fled, "Set To", cycles(R["rest"]) + 1), self.put(PC, left, "Subtract", 1), self.shout(self.words["flee"], "tease")])
        away = [*alive, self.is_(PC, fled, "At least", 1)]
        self.add(PC, away, [f'Order("{PC}", "{unit}", "Anywhere", "den", move)'])      # 공격 명령 뒤에 와서 그것을 덮는다
        self.add(PC, [*away, at(PC, unit, "lair")], [self.put(PC, fled, "Subtract", 1)])
        self.add(PC, [*alive, self.is_(PC, fled, "Exactly", 1)], [self.put(PC, fled, "Set To", 0), self.put(PC, hurt, "Set To", round(whole * (100 - R["heal"]) / 100)), *health(PC, unit, R["heal"], shield=R["heal"])])

    def hides(self):
        """컴퓨터 시민이 숨는 돈줄. 술래 자리에서 먼 차례다."""
        x, y, w, h = self.D.d["den"]
        far = lambda i: -((self.D.pads[i]["rect"][0] - x - w / 2) ** 2 + (self.D.pads[i]["rect"][1] - y - h / 2) ** 2)
        return sorted((i for i, _p in self.pads["citizen"]), key=far)

    def pc_citizens(self):
        if self.full:
            return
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
            if self.full:                            # 제 칸이 우편함이다. 읽으면 비운다
                self.add(self.ALL, [f'Deaths("{ME}", "{unit}", At least, 1)'], [text, sound, f'Set Deaths("{ME}", "{unit}", Set To, 0)'])
                continue
            self.add(self.ALL, [f'Deaths("{PC}", "{unit}", At least, 1)', f'Deaths("{ME}", "{unit}", Exactly, 0)'], [text, sound, f'Set Deaths("{ME}", "{unit}", Set To, 1)'])
            self.add(self.ALL, [f'Deaths("{PC}", "{unit}", Exactly, 0)', f'Deaths("{ME}", "{unit}", At least, 1)'], [f'Set Deaths("{ME}", "{unit}", Set To, 0)'])
            self.add(PC, [f'Deaths("{PC}", "{unit}", At least, 1)'], [f'Set Deaths("{PC}", "{unit}", Subtract, 1)'])

    # -- 끝. 반드시 하나로 끝난다 ----------------------------------------------
    def ending(self):
        none, over = (lambda who, unit: has(who, unit, "Exactly", 0)), self.over_full if self.full else lambda conds, phase: self.add(PC, [self.playing, *conds], [self.put(PC, "phase", "Set To", phase)], keep=False)
        if self.full:                                # 처음부터 한 편이 비었으면 그렇다고 알리고 남은 사람의 승리로 끝낸다
            for side, who in (("citizen", self.CIT), ("tagger", self.TAG)):
                over([self.is_(PC, f"seat{i}", "Exactly", EMPTY) for i in self.D.seats(side)], ALONE)
        waits = [self.is_(PC, "away", "Exactly", 0)] if self.D.back else []      # 되살아날 사람이 있으면 전멸이 아니다
        over([*waits, *[none(p, self.civ) for p in [*self.CIT, *([] if self.full else [PC])]]], CATCH)
        # 컴퓨터 술래는 풀려나는 때에 생긴다. 그 전에 세면 시작하자마자 끝난다
        over([self.after(self.D.release + 5), *waits, *[none(p, self.hero) for p in self.TAG], *[none(PC, u) for u in self.bosses]], KILL)
        for k, g in enumerate(self.D.goals):
            if g["kind"] == "guard":
                over([at(NEUTRAL, g["unit"], f"guard {k}", "Exactly", 0)], GOAL_T)
            else:
                for p in self.side[g["side"]][0]:
                    over([f'Accumulate("{p}", At least, {g["amount"]}, ore)'], GOAL_C if g["side"] == "citizen" else GOAL_T)
                if g["side"] == "citizen" and not self.full:           # 컴퓨터 시민도 모은다
                    over([self.is_(PC, "mode", "Exactly", PC_HIDES), f'Accumulate("{PC}", At least, {self.D.computer.get("goal", g["amount"])}, ore)'], GOAL_C)
        if self.D.timeout:                           # 원본에는 시계로 끝나는 길이 안 보인다. 설계가 고를 때만 켠다
            over([clock(0)], TIME)
        # 이긴 사람과 진 사람이 모두 같은 바퀴에 끝나야 한다. 한 사람이라도 먼저 이기면 게임이 나머지를 모두 패배로 친다
        if not self.full:
            self.add(PC, [self.is_(PC, "phase", "At least", KILL)], [self.put(PC, "curtain", "Add", 1)])
        drawn = self.is_(PC, "curtain", "Exactly", 1) if self.full else self.is_(PC, "curtain", "At least", cycles(5))
        if self.full:
            self.add(self.ALL, [self.is_(PC, "phase", "Exactly", ALONE)], [self.say("alone"), self.play("lose")], keep=False)
            self.add(self.ALL, [self.is_(PC, "phase", "Exactly", ALONE), drawn], ["Victory()"], keep=False)
        late = self.CIT if self.D.timeout == "citizen" else self.TAG
        for phase, key, good in ((KILL, "kill", self.CIT), *([(TIME, "time", late)] if self.D.timeout else []), (CATCH, "catch", self.TAG), *([(GOAL_C, "goal", self.CIT), (GOAL_T, "goal", self.TAG)] if self.D.goals else [])):
            for who in (self.CIT, self.TAG):
                win, when = who is good, self.is_(PC, "phase", "Exactly", phase)
                self.add(who, [when], [self.say(("win_" if win else "lose_") + key), self.play("win" if win else "lose")], keep=False)
                self.add(who, [when, drawn], ["Victory()" if win else "Defeat()"], keep=False)

    def over_full(self, conds, phase):
        """컴퓨터가 없을 때의 끝. 모두가 같은 것을 보고, 두 바퀴 내리 맞으면 먼저 본 사람이 모두의 칸에 적는다.
        두 바퀴인 까닭: 차례가 앞선 사람은 뒤 사람이 되살아나기를 기다리는지 아직 모른다.
        막이 내리는 바퀴는 모두 같아야 한다. 적은 사람보다 뒤에 도는 사람은 이 바퀴에 한 번 더 세므로 하나 많게 준다."""
        wait = cycles(8 if phase == ALONE else 5)
        for p in self.ALL:
            n, unit = int(p.split()[1]), self.var["curtain"]
            self.add(p, [self.playing, *conds, self.is_(ME, "sure", "Exactly", 1)],
                     [self.put(PC, "phase", "Set To", phase), *[f'Set Deaths("Player {q}", "{unit}", Set To, {wait + (q >= n)})' for q in range(1, 9)]], keep=False)
        self.add(self.ALL, [self.playing, *conds], [self.put(ME, "sure", "Set To", 2)])

    def tick(self):
        lasting = [k for k, on in (("jam", "jam" in self.kinds), ("hold", self.kinds & {"jam", "lock"}), ("rush", True), ("frozen", "freeze" in self.kinds)) if on and (not self.full or k in self.var)]
        if self.full:
            lasting += ["sure", "curtain"]
        for key in (*lasting, *[f"lock{i}" for i in range(len(self.locked))]):
            self.add(PC, [self.is_(PC, key, "At least", 1)], [self.put(PC, key, "Subtract", 1)])
        if self.D.back:                              # 사람 여덟 판에서는 앞사람이 다음 바퀴에 읽으니 한 바퀴를 더 남긴다
            self.add(PC, [], [self.put(PC, "away", "Subtract" if self.full else "Set To", 1 if self.full else 0)])
        if self.full:
            return self.add(PC, [], [self.put(PC, "phase", "Set To", PLAY)], keep=False)
        # 먼저 채우고 나서 뺀다. 거꾸로 하면 0 인 채로 다음 바퀴를 맞지 못해 컴퓨터가 한 번만 생각한다
        self.add(PC, self.due, [self.put(PC, "think", "Set To", cycles(self.D.computer["think"]))])
        self.add(PC, [self.is_(PC, "think", "At least", 1)], [self.put(PC, "think", "Subtract", 1)])
