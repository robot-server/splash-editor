"""트리거. 위에서 아래로 돌고 P1 → P8 차례다. 순서에 뜻이 있다(NOTES.md '핵심 트리거')."""
from __future__ import annotations

import re

from design import (BUNKER, CITIZENS, CIVILIAN, PICKER, TAGGERS, cycles, plain, rich, ticks)

ME, PC, NEUTRAL = "Current Player", "Player 8", "Player 12"
CIT = [f"Player {n}" for n in range(1, CITIZENS + 1)]
TAG = [f"Player {n}" for n in range(CITIZENS + 1, CITIZENS + TAGGERS + 1)]
HUMANS = CIT + TAG
SEP = "\n\n//" + "-" * 65 + "//\n\n"
WAITING, PLAY, KILL, TIME, CATCH = range(5)          # phase: 시민이 술래를 잡음 / 시간까지 버팀 / 술래가 시민을 다 잡음
EMPTY, SITS, GONE = range(3)                         # seat: 빈자리 / 놀이 중 / 잡혔거나 나감
BOTH, PC_TAGS, PC_HIDES = 1, 2, 3                    # mode: 두 편 다 사람 / 컴퓨터가 술래 / 컴퓨터가 시민

# 죽음 수를 변수로 쓰는 칸. 모두 맵에 나오지 않는 유닛이다. 빈자리, 나간 사람, P9~P12 의 칸에는 게임이 적지 않으므로
# 판 전체의 값과 자리마다의 값(seat)은 모두 P8 에 둔다. 사람 칸에는 본인이 도는 동안만 쓰는 값(mend, 읽은 알림)만 둔다
FREE = ["Disruption Field", "Dark Swarm", "Protoss Scarab", "Cocoon", "Overmind Cocoon", "Zerg Egg", "Scanner Sweep", "Protoss Interceptor",
        "Nuclear Missile", "Zerg Lurker Egg", "Vulture Spider Mine", "Zerg Scourge", "Zerg Queen", "Zerg Devourer", "Zerg Guardian", "Zerg Overlord", "Zerg Mutalisk",
        "Protoss Scout", "Protoss Shuttle", "Protoss Observer", "Protoss Corsair", "Protoss Carrier", "Protoss Arbiter", "Zerg Broodling", "Zerg Defiler",
        "Zerg Larva", "Terran Dropship", "Terran Wraith", "Terran Battlecruiser", "Terran Science Vessel", "Terran Valkyrie", "Raszagal (Dark Templar)",
        "Artanis (Scout)", "Mojo (Scout)", "Gantrithor (Carrier)", "Matriarch (Queen)", "Kukulza (Mutalisk)", "Kukulza (Guardian)", "Yggdrasill (Overlord)",
        "Infested Terran", "Unclean One (Defiler)", "Danimoth (Arbiter)", "Norad II (Battlecruiser)"]
VARS = ["phase", "mode", "cits", "tags", "think", "pick", "breaks", "guard", "jam", "hold", "trap1", "trap2", "mend", "born",
        *[f"seat{i}" for i in range(1, CITIZENS + TAGGERS + 1)], *[f"lock{i}" for i in range(3)]]
VAR = dict(zip(VARS, FREE))
NEWS = FREE[len(VARS):]                              # 모두에게 알릴 일. P8 의 칸이 1 이상이면 사람마다 한 번씩 읽는다


def trig(who, conds, acts, keep=True):
    who = [who] if isinstance(who, str) else who
    acts = list(acts) + (["Preserve Trigger()"] if keep else [])
    if len(conds) > 16 or len(acts) > 64:
        raise SystemExit(f"트리거가 너무 깁니다 (조건 {len(conds)}, 동작 {len(acts)})")
    return ("Trigger(%s){\nConditions:\n" % ",".join(f'"{w}"' for w in who) + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def is_(who, var, how, n):
    return f'Deaths("{who}", "{VAR[var]}", {how}, {n})'


def put(who, var, how, n):
    return f'Set Deaths("{who}", "{VAR[var]}", {how}, {n})'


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


def tokens(text, D):
    """더 얹는 트리거 속 이름표를 바꾼다: {var:phase} 변수 칸, {unit:gun} 물건 id 의 유닛, {cycles:5} 5초의 바퀴 수, {clock:3:00} 화면 시계의 숫자."""
    units = {"civilian": CIVILIAN, "bunker": BUNKER, "tagger": D.people["tagger"]["unit"], **{g["id"]: D.show(s, g) for s, rows in D.goods.items() for g in rows}}

    def one(m):
        kind, key = m.groups()
        table = {"var": VAR, "unit": units}.get(kind)
        if table is not None and key not in table:
            raise SystemExit(f"더 얹는 트리거에 모르는 이름표가 있습니다: {m.group()}. 쓸 수 있는 것: {', '.join(table)}")
        return str(cycles(float(key))) if kind == "cycles" else str(ticks(key)) if kind == "clock" else table[key]
    return re.sub(r"\{(var|unit|cycles|clock):([^}]*)\}", one, text)


class Script:
    def __init__(self, D):
        self.D, self.t, self.words, self.values = D, D.d["text"], D.words, D.values()
        self.hero = D.people["tagger"]["unit"]
        self.pads = {side: [(i, p) for i, p in enumerate(D.pads) if p["side"] == side] for side in ("citizen", "tagger")}
        self.locked = list(dict.fromkeys(g["target"] for g in D.goods["tagger"] if g["kind"] == "lock"))      # 막힐 수 있는 시민 물건
        self.news, self.out = {}, []

    def say(self, key, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(self.words[key], **self.values, **more)

    def tell(self, text):
        return 'Display Text Message(Always Display, "%s")' % rich(text, **self.values)

    def play(self, key):
        path, ms = self.D.d["sounds"][key]
        return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def shout(self, key, sound, **more):
        """모두에게 알린다. 같은 일은 같은 칸을 쓴다."""
        name = (key, *sorted(more.items()))
        if name not in self.news:
            if len(self.news) >= len(NEWS):
                raise SystemExit("모두에게 알릴 일이 너무 많습니다")
            self.news[name] = (NEWS[len(self.news)], self.say(key, **more), self.play(sound))
        return f'Set Deaths("{PC}", "{self.news[name][0]}", Set To, 2)'

    def build(self):
        for step in (self.setup, self.bonus, self.income, self.shops, self.falls, self.traps, self.barriers, self.pc_mind, self.pc_tagger, self.pc_citizens,
                     self.reader, self.ending, self.tick):
            step()
        return SEP.join(self.out)

    playing = property(lambda self: is_(PC, "phase", "Exactly", PLAY))

    # -- 처음. P8 은 맨 뒤에 돌아서 첫 바퀴에 벌써 사람 수를 안다 -------------------
    def setup(self):
        D = self.D
        for side, who, foes, goals, hello, n in (("citizen", CIT, TAG, "goals_citizen", "start_citizen", "cits"), ("tagger", TAG, CIT, "goals_tagger", "start_tagger", "tags")):
            self.add(who, [], [put(PC, n, "Add", 1), money(ME, "Set To", 0), *[f'Set Alliance Status("{p}", Ally)' for p in who],
                               *[f'Set Alliance Status("{p}", Enemy)' for p in [*foes, PC]], f'Set Mission Objectives("{rich(self.t[goals], **self.values)}")',
                               f'Leader Board Control("{plain(D.people["civilian"]["name"])}", "{CIVILIAN}")', self.say(hello)], keep=False)
        for i, p in enumerate(HUMANS, 1):            # 앉은 사람이 자기 자리를 켠다. 빈자리는 0 으로 남는다
            self.add(p, [], [put(PC, f"seat{i}", "Set To", SITS)], keep=False)
        self.add(PC, [], [*[f'Set Alliance Status("{p}", Enemy)' for p in HUMANS], f"Set Countdown Timer(Set To, {D.limit})", put(PC, "phase", "Set To", PLAY),
                          put(PC, "mode", "Set To", BOTH)], keep=False)
        self.add(PC, [is_(PC, "tags", "Exactly", 0)], [put(PC, "mode", "Set To", PC_TAGS)], keep=False)
        self.add(PC, [is_(PC, "cits", "Exactly", 0)], [put(PC, "mode", "Set To", PC_HIDES)], keep=False)
        self.add(CIT, [is_(PC, "mode", "Exactly", PC_TAGS)], [self.say("computer_tagger")], keep=False)
        self.add(TAG, [is_(PC, "mode", "Exactly", PC_HIDES)], [self.say("computer_citizen")], keep=False)

    # -- 인원이 안 맞으면 모자란 편에 돈과 유닛을 주고, 판 내내 조금씩 더 준다 -----------------------------
    def bonus(self):
        for r in self.D.d["handicap"]:
            when = [self.playing, is_(PC, "cits", "Exactly", r["citizens"]), is_(PC, "tags", "Exactly", r["taggers"])]
            for side, who, n, where in (("citizen", CIT, r["citizens"], "gate"), ("tagger", TAG, r["taggers"], "den")):
                goods = [self.D.good_unit(side, self.D.by_id[side][g]) for g in r.get(side + "_goods", [])]
                pay = r.get(side + "_pay", 0)
                if n and pay:
                    self.add(who, [*when, has(ME, CIVILIAN if side == "citizen" else self.hero)], [money(ME, "Add", pay)])
                if n and (r[side] or goods or pay):
                    self.add(who, when, [money(ME, "Add", r[side]), *[make(ME, u, 1, where) for u in goods], self.say("bonus", 돈=r[side]), self.play("buy")], keep=False)

    # -- 돈: 살아 있으면 조금, 돈줄에 걸치면 더. 한 돈줄에 여럿이 서도 한 번이다 --------------
    def income(self):
        n, worker = self.D.d["numbers"], self.D.people["worker"]["unit"]
        self.add(CIT, [self.playing, has(ME, CIVILIAN)], [money(ME, "Add", n["base"]["citizen"])])
        self.add(TAG, [self.playing, has(ME, self.hero)], [money(ME, "Add", n["base"]["tagger"])])
        for i, p in self.pads["citizen"]:
            pay = self.D.pad_pay(p)
            self.add(CIT, [self.playing, at(ME, CIVILIAN, f"pad {i}")], [money(ME, "Add", pay)])
            self.add(CIT, [self.playing, at(ME, CIVILIAN, f"pad {i}")], [self.say("pad", 돈=pay), self.play("pad")], keep=False)
        for i, p in self.pads["tagger"]:
            pay = self.D.pad_pay(p)
            self.add(TAG, [self.playing, at(ME, self.hero, f"pad {i}")], [money(ME, "Add", pay)])
            self.add(TAG, [self.playing, at(ME, self.hero, f"pad {i}", "Exactly", 0), at(ME, worker, f"pad {i}")], [money(ME, "Add", pay)])
            self.add(TAG, [self.playing, at(ME, "Men", f"pad {i}")], [self.say("pad", 돈=pay), self.play("pad")], keep=False)
        # 시민이 살아 있으면 벙커가 저절로 낫는다. 조금씩 때려서는 못 부수고 한꺼번에 몰아쳐야 한다
        full, rest = f'Modify Unit Hit Points("{ME}", "{BUNKER}", 100, 0, "Anywhere")', cycles(self.D.people["bunker"]["heals"])
        self.add(CIT, [self.playing, has(ME, CIVILIAN), is_(ME, "mend", "At most", 0)], [full, put(ME, "mend", "Set To", rest)])
        self.add(CIT, [is_(ME, "mend", "At least", 1)], [put(ME, "mend", "Subtract", 1)])
        self.add(HUMANS, [f'Score("{ME}", Kills, At least, 1)'], [f'Set Score("{ME}", Set To, 0, Kills)', money(ME, "Add", n["kill"])])

    # -- 상점: 고르는 유닛을 비콘에 올리면 산다. 막힌 물건, 모자란 돈, 한도를 먼저 거른다 ---------
    def shops(self):
        for side, who, where in (("citizen", CIT, "gate"), ("tagger", TAG, "den")):
            for i, g in enumerate(self.D.goods[side]):
                spot, unit = f"{side} {i}", self.D.good_unit(side, g)
                here, back = at(ME, PICKER, spot), f'Move Unit("{ME}", "{PICKER}", All, "{spot}", "{side} wait")'
                shut = f"lock{self.locked.index(g['id'])}" if g["id"] in self.locked else "jam" if side == "tagger" else None
                if shut:
                    self.add(who, [self.playing, here, is_(PC, shut, "At least", 1)], [back, self.say("closed"), self.play("poor")])
                self.add(who, [self.playing, here, f'Accumulate("{ME}", At most, {g["price"] - 1}, ore)'], [back, self.say("poor", 값=g["price"]), self.play("poor")])
                if g.get("limit"):
                    self.add(who, [self.playing, here, has(ME, unit, "At least", g["limit"])], [back, self.say("full"), self.play("poor")])
                pay = [back, money(ME, "Subtract", g["price"])]
                if g["kind"] == "lock":              # 막기를 튕겨 낼 것이 있으면 하나 쓰고 헛돈이 된다
                    self.add(who, [self.playing, here, is_(PC, "guard", "At least", 1)], [*pay, put(PC, "guard", "Subtract", 1), self.shout("guarded", "tease")])
                    k = self.locked.index(g["target"])
                    name = plain(self.D.good_name(self.D.by_id["citizen"][g["target"]]))
                    what = [put(PC, f"lock{k}", "Set To", cycles(g["seconds"])), put(PC, "hold", "Set To", cycles(g["seconds"])), self.shout("lock", "tease", 물건=name)]
                elif g["kind"] == "jam":
                    what = [put(PC, "jam", "Set To", cycles(g["seconds"])), put(PC, "hold", "Set To", cycles(g["seconds"])), self.shout("jam", "tease")]
                elif g["kind"] == "guard":
                    what = [put(PC, "guard", "Add", g["times"]), self.tell(g["say"]), self.play("buy")]
                elif g["kind"] == "heal":
                    what = [f'Modify Unit Hit Points("{ME}", "{self.hero}", 100, 0, "Anywhere")', f'Modify Unit Shield points("{ME}", "{self.hero}", 100, 0, "Anywhere")',
                            self.tell(g["say"]), self.play("buy")]
                else:
                    what = [make(ME, unit, g.get("count", 1), where), self.tell(g["say"]), self.play("buy")]
                self.add(who, [self.playing, here], [*pay, *what])

    # -- 시민이 다 잡힌 사람, 술래가 쓰러진 사람은 빠지고 구경한다 ----------------------
    def falls(self):
        see = [f'Run AI Script("+Vi{i}")' for i in range(8)]
        gone = [f'Kill Unit("{ME}", "Men")', f'Kill Unit("{ME}", "{BUNKER}")', money(ME, "Set To", 0), *see]
        for i, p in enumerate(HUMANS):
            unit, key, text = (CIVILIAN, "caught", "out") if p in CIT else (self.hero, "tagger_down", "tagger_out")
            news = self.shout(key, "caught", 색=plain(self.t["colors"][i]))
            lost = [self.playing, is_(PC, f"seat{i + 1}", "Exactly", SITS), has(p, unit, "Exactly", 0)]
            out = put(PC, f"seat{i + 1}", "Set To", GONE)
            self.add(p, lost, [*gone, out, news, self.say(text)], keep=False)
            self.add(PC, lost, [out, news], keep=False)      # 나간 사람. 그 사람의 트리거는 이제 안 도니 P8 이 대신 알린다
        for u in (self.hero, PICKER, BUNKER):        # 나간 사람이 남긴 것
            self.add(PC, [at(NEUTRAL, u, "Anywhere")], [f'Kill Unit At Location("{NEUTRAL}", "{u}", All, "Anywhere")'])

    # -- 술래가 구석 돈줄에 들어간 사이 입구를 벙커로 막으면 갇힌다. 술래마다 한 번 -------------
    def traps(self):
        for k in range(len(self.D.d["traps"])):
            for n, p in enumerate(TAG, 1):
                self.add(CIT, [self.playing, is_(PC, f"trap{n}", "Exactly", 0), at(p, self.hero, f"nook {k}"), at(ME, BUNKER, f"mouth {k}")],
                         [put(PC, f"trap{n}", "Set To", 1), money(p, "Set To", 0), f'Modify Unit Shield points("{p}", "{self.hero}", 0, 0, "nook {k}")',
                          f'Modify Unit Hit Points("{p}", "{self.hero}", {self.D.d["numbers"]["trap_left"]}, 0, "nook {k}")', self.shout("trap", "tease")])

    # -- 술래가 풀려나고, 길막이 하나씩 저절로 열린다 -------------------------------
    def barriers(self):
        kinds, rows = self.D.d["barrier_kinds"], self.D.d["barriers"]
        self.add(PC, [self.playing, clock(self.D.release)], [f'Remove Unit At Location("{NEUTRAL}", "{kinds[0]["unit"]}", All, "door {k}")' for k in range(len(self.D.d["den_doors"]))], keep=False)
        self.add(HUMANS, [self.playing, clock(self.D.release)], [self.say("release"), self.play("alarm")], keep=False)
        for when in sorted({ticks(b["opens"]) for b in rows if "opens" in b}, reverse=True):
            self.add(PC, [self.playing, clock(when)], [*[f'Kill Unit At Location("{NEUTRAL}", "{kinds[b["kind"]]["unit"]}", All, "bar {k}")' for k, b in enumerate(rows)
                                                         if "opens" in b and ticks(b["opens"]) == when], self.shout("open", "alarm")], keep=False)

        # 막판에는 벙커가 다 무너지고 새로 지어도 무너진다. 숨기만 해서는 끝까지 못 버틴다
        end = [self.playing, clock(self.D.crumble)]
        self.add(PC, end, [f'Kill Unit("{p}", "{BUNKER}")' for p in CIT])
        self.add(HUMANS, end, [self.say("crumble"), self.play("alarm")], keep=False)

    # -- 빈 편을 맡은 컴퓨터. think 초마다 누구를 노릴지 다시 정한다 ----------------------
    def pc_mind(self):
        due = [self.playing, is_(PC, "think", "Exactly", 0)]
        self.add(PC, due, [put(PC, "pick", "Set To", 0), *[f'Set Switch("dice {k}", randomize)' for k in range(5)]])
        self.due = due

    def wave(self, rows, side, mode, count, most, where, more=()):
        """때가 되면 내보낸다. 졸개는 시민 수마다 정해 둔 만큼, 컴퓨터 시민의 총은 술래 수를 곱한 만큼이다. 상대가 방해하는 동안(hold)은 밀린다."""
        for i, w in enumerate(rows):
            unit = self.D.by_id[side][w["good"]]["unit"]
            for n in range(1, most + 1):
                many = w["counts"][n - 1] if "counts" in w else w["each"] * n
                if not many:
                    continue
                self.add(PC, [self.playing, is_(PC, "mode", "Exactly", mode), is_(PC, count, "Exactly", n), clock(ticks(w["at"])), is_(PC, "hold", "Exactly", 0)],
                         [make(PC, unit, many, where), *(more(i, n) if more else [])], keep=False)

    def pc_tagger(self):
        C, mine = self.D.d["computer"], is_(PC, "mode", "Exactly", PC_TAGS)
        for t in C["taggers"]:                       # 시민 1~3명이면 하나, 4~5명이면 둘
            self.add(PC, [self.playing, mine, clock(self.D.release), is_(PC, "cits", "At least", t["from"])], [make(PC, t["unit"], 1, "den")], keep=False)
        self.wave(C["waves"], "tagger", PC_TAGS, "cits", CITIZENS, "den")
        due = [*self.due, mine]
        for i, p in enumerate(CIT):                  # 살아 있는 사람 가운데 하나를 고른다
            self.add(PC, [*due, has(p, CIVILIAN), is_(PC, "pick", "Exactly", 0)], [put(PC, "pick", "Set To", i + 1)])
            self.add(PC, [*due, has(p, CIVILIAN), f'Switch("dice {i}", set)'], [put(PC, "pick", "Set To", i + 1)])
        for i, p in enumerate(CIT):
            aim = lambda unit: f'Move Location("{p}", "{unit}", "Anywhere", "prey")'
            self.add(PC, [*due, is_(PC, "pick", "Exactly", i + 1)], [aim(CIVILIAN)])
            self.add(PC, [*due, is_(PC, "pick", "Exactly", i + 1), has(p, BUNKER), 'Switch("dice 0", set)'], [aim(BUNKER)])
            for k, _pad in self.pads["citizen"]:     # 벙커에 든 시민은 못 찾아서 돈줄 한가운데를 겨눈다
                self.add(PC, [*due, is_(PC, "pick", "Exactly", i + 1), at(p, CIVILIAN, f"pad {k}"), 'Switch("dice 1", set)'],
                         [f'Move Location("{p}", "{CIVILIAN}", "pad {k}", "prey")'])
        self.add(PC, due, [f'Order("{PC}", "Men", "Anywhere", "prey", attack)'])
        for k, b in enumerate(self.D.d["barriers"]): # 길막 앞에서 서성이면 부순다
            unit = self.D.d["barrier_kinds"][b["kind"]]["unit"]
            stuck = [self.playing, mine, at(PC, "Men", f"front {k}"), at(NEUTRAL, unit, f"bar {k}")]
            self.add(PC, stuck, [put(PC, "breaks", "Add", 1)])
            self.add(PC, [*stuck, is_(PC, "breaks", "At least", cycles(C["breaks"]))],
                     [put(PC, "breaks", "Set To", 0), f'Kill Unit At Location("{NEUTRAL}", "{unit}", All, "bar {k}")', self.shout("open", "alarm")])

    def hides(self):
        """컴퓨터 시민이 숨는 돈줄. 술래 자리에서 먼 차례다."""
        x, y, w, h = self.D.d["den"]
        far = lambda i: -((self.D.pads[i]["rect"][0] - x - w / 2) ** 2 + (self.D.pads[i]["rect"][1] - y - h / 2) ** 2)
        return sorted((i for i, _p in self.pads["citizen"]), key=far)

    def pc_citizens(self):
        C, mine, hides = self.D.d["computer"], is_(PC, "mode", "Exactly", PC_HIDES), self.hides()
        for n, lives in enumerate(C["lives"], 1):
            for r in range(4):
                dice = [f'Switch("dice {b}", {"set" if r >> b & 1 else "not set"})' for b in (0, 1)]
                self.add(PC, [self.playing, mine, is_(PC, "tags", "Exactly", n), *dice, is_(PC, "born", "Exactly", 0)],
                         [*[make(PC, CIVILIAN, 1, f"pad {hides[(r + j) % len(hides)]}") for j in range(lives)], put(PC, "born", "Set To", 1)], keep=False)
        # 사람 시민이 목숨을 사듯, 유닛이 나올 때마다 시민도 술래 수만큼 는다
        self.wave(C["guards"], "citizen", PC_HIDES, "tags", TAGGERS, "gate", lambda i, n: [make(PC, CIVILIAN, 1, f"pad {hides[(3 * i + j) % len(hides)]}") for j in range(n)])
        for j, k in enumerate(hides):                # 술래가 가까이 오면 다른 돈줄로 달아난다
            for way in (0, 1):
                to = hides[(j + (1 if way else len(hides) // 2)) % len(hides)]
                for p in TAG:
                    self.add(PC, [self.playing, mine, at(p, self.hero, f"alert {k}"), at(PC, CIVILIAN, f"alert {k}"), f'Switch("dice {j % 5}", {"set" if way else "not set"})'],
                             [f'Order("{PC}", "{CIVILIAN}", "alert {k}", "pad {to}", move)'])
        due = [*self.due, mine]
        for n, p in enumerate(TAG):
            self.add(PC, [*due, has(p, self.hero), *(['Switch("dice 2", set)'] if n else [])], [f'Move Location("{p}", "{self.hero}", "Anywhere", "prey")'])
        self.add(PC, [*due, has(TAG[0], self.hero, "Exactly", 0)], [f'Move Location("{TAG[1]}", "{self.hero}", "Anywhere", "prey")'])
        for unit in dict.fromkeys(self.D.by_id["citizen"][w["good"]]["unit"] for w in C["guards"]):
            self.add(PC, due, [f'Order("{PC}", "{unit}", "Anywhere", "prey", attack)'])

    # -- 모두에게 알리기 -----------------------------------------------------
    def reader(self):
        for unit, text, sound in self.news.values():
            self.add(HUMANS, [f'Deaths("{PC}", "{unit}", At least, 1)', f'Deaths("{ME}", "{unit}", Exactly, 0)'], [text, sound, f'Set Deaths("{ME}", "{unit}", Set To, 1)'])
            self.add(HUMANS, [f'Deaths("{PC}", "{unit}", Exactly, 0)', f'Deaths("{ME}", "{unit}", At least, 1)'], [f'Set Deaths("{ME}", "{unit}", Set To, 0)'])
            self.add(PC, [f'Deaths("{PC}", "{unit}", At least, 1)'], [f'Set Deaths("{PC}", "{unit}", Subtract, 1)'])
        self.add(HUMANS, [self.playing, clock(60)], [self.say("minute"), self.play("alarm")], keep=False)

    # -- 끝. 세 갈래뿐이고 반드시 하나로 끝난다 -----------------------------------
    def ending(self):
        none = lambda who, unit: has(who, unit, "Exactly", 0)
        self.add(PC, [self.playing, *[none(p, CIVILIAN) for p in [*CIT, PC]]], [put(PC, "phase", "Set To", CATCH)], keep=False)
        # 컴퓨터 술래는 풀려나는 때에 생긴다. 그 전에 세면 시작하자마자 끝난다
        self.add(PC, [self.playing, clock(self.D.release - 5), *[none(p, self.hero) for p in TAG], *[none(PC, t["unit"]) for t in self.D.d["computer"]["taggers"]]],
                 [put(PC, "phase", "Set To", KILL)], keep=False)
        self.add(PC, [self.playing, clock(0)], [put(PC, "phase", "Set To", TIME)], keep=False)
        for phase, key, good in ((KILL, "kill", CIT), (TIME, "time", CIT), (CATCH, "catch", TAG)):
            for who in (CIT, TAG):
                win = who is good
                self.add(who, [is_(PC, "phase", "Exactly", phase)], [self.say(("win_" if win else "lose_") + key), self.play("win" if win else "lose"), "Wait(5000)",
                                                                     "Victory()" if win else "Defeat()"], keep=False)

    def tick(self):
        for key in ("jam", "hold", *[f"lock{i}" for i in range(len(self.locked))]):
            self.add(PC, [is_(PC, key, "At least", 1)], [put(PC, key, "Subtract", 1)])
        # 먼저 채우고 나서 뺀다. 거꾸로 하면 0 인 채로 다음 바퀴를 맞지 못해 컴퓨터가 한 번만 생각한다
        self.add(PC, [*self.due], [put(PC, "think", "Set To", cycles(self.D.d["computer"]["think"]))])
        self.add(PC, [is_(PC, "think", "At least", 1)], [put(PC, "think", "Subtract", 1)])
