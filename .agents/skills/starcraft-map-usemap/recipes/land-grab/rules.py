"""트리거. 위에서 아래로, P1 → P8 차례로 돈다. 순서에 뜻이 있다(NOTES.md '핵심 트리거').

변수는 죽음 수에 둔다. 판 전체의 값은 P8(늘 컴퓨터) 칸에, 자리마다의 값은 그 자리의 트리거만 읽고 쓰는 제 칸에 둔다.
빈자리와 나간 사람의 칸은 게임이 적지 않지만, 그 자리의 트리거도 함께 멈추므로 어긋나지 않는다. 남의 칸은 읽지 않는다."""
from __future__ import annotations

import re

import unit_facts as facts
from design import BEACONS, CREEP_HELP, CYCLE, HATCHES, LEFTOVERS, LIFTS, SOUNDS, cycles, needs_creep, rich, ticks

ME, PC, LEFT = "Current Player", "Player 8", "Player 12"
SEP = "\n\n//" + "-" * 65 + "//\n\n"
FREE, PAID = 50, 51                    # CARR: 0 이면 값을 내고 세우는 중, 1부터 일꾼, 50 이면 저절로 커지는 중, 51 이면 컴퓨터가 돈으로 키우는 중

# 변수로 쓰는 유닛. 이 가운데 맵에 나오는 것은 빼고 쓴다.
POOL = ["Disruption Web", "Dark Swarm", "Protoss Scarab", "Mutalisk Cocoon", "Overmind Cocoon", "Zerg Egg", "Scanner Sweep", "Protoss Interceptor", "Nuclear Missile", "Lurker Egg", "Spider Mine",
        "Zerg Scourge", "Zerg Queen", "Zerg Broodling", "Zerg Defiler", "Matriarch (Queen)", "Unclean One (Defiler)", "Yggdrasill (Overlord)", "Kukulza (Guardian)", "Magellan (Science Vessel)",
        "Tom Kazansky (Wraith)", "Edmund Duke (Tank Mode)", "Edmund Duke (Siege Mode)", "Terran Siege Tank (Siege Mode)", "Hyperion (Battlecruiser)", "Norad II (Battlecruiser)", "Samir Duran (Ghost)",
        "Alexei Stukov (Ghost)", "Infested Duran", "Infested Kerrigan (Infested Terran)", "Protoss High Templar", "Protoss Dark Archon", "Protoss Reaver", "Protoss Carrier", "Protoss Arbiter",
        "Protoss Dark Templar (Hero)", "Tassadar (Templar)", "Aldaris (Templar)", "Mojo (Scout)", "Artanis (Scout)", "Warbringer (Reaver)", "Gantrithor (Carrier)", "Danimoth (Arbiter)", "Raszagal (Corsair)",
        "Gerard DuGalle (BattleCruiser)", "Arcturus Mengsk (Battlecruiser)", "Zerg Lurker", "Rhynadon (Badlands Critter)", "Bengalaas (Jungle Critter)", "Scantid (Desert Critter)",
        "Kakaru (Twilight Critter)", "Ragnasaur (Ashworld Critter)", "Ursadon (Ice World Critter)", "Uraj Crystal", "Khalis Crystal", "Young Chrysalis", "Psi Emitter", "Data Disc", "Khaydarin Crystal", "Flag",
        "Mineral Cluster Type 1", "Mineral Cluster Type 2", "Protoss Vespene Gas Orb Type 1", "Protoss Vespene Gas Orb Type 2", "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2",
        "Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2", "Floor Missile Trap", "Floor Gun Trap", "Left Wall Missile Trap", "Left Wall Flame Trap", "Right Wall Missile Trap", "Right Wall Flame Trap",
        "Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door", "Zerg Marker", "Terran Marker", "Protoss Marker",
        "Terran Comsat Station", "Terran Nuclear Silo", "Terran Refinery", "Terran Control Tower", "Terran Covert Ops", "Terran Physics Lab", "Terran Machine Shop", "Terran Science Facility", "Terran Barracks",
        "Terran Factory", "Terran Starport", "Infested Command Center", "Terran Command Center", "Zerg Nydus Canal", "Zerg Extractor", "Protoss Assimilator", "Protoss Shield Battery", "Zerg Cerebrate Daggoth",
        "Zerg Overmind (With Shell)", "Zerg Overmind", "Terran Medic", "Infested Terran", "Terran Science Vessel", "Protoss Observer", "Zerg Devourer", "Terran Valkyrie", "Protoss Corsair", "Zerg Guardian",
        "Terran Battlecruiser", "Terran Bunker", "Psi Disrupter", "Power Generator", "Stasis Cell/Prison", "Protoss Temple", "Xel'Naga Temple", "Khaydarin Crystal Formation"]
AGAIN = 3                            # 병사가 서 있는 동안 몇 바퀴마다 다시 보내나(4초쯤)
HOVER, COURIER, TOLD = 3, 52, 3      # 나르는 유닛이 터에 머물러야 하는 바퀴 수(3초쯤), 값을 어떻게 치르는지 적는 번호, 나왔다고 글로 알리는 횟수
SIEGED = "Terran Siege Tank (Siege Mode)"      # 시즈 모드를 연 맵에서 이 칸은 시계로만 쓴다. 시계는 P8 의 칸이라 사람의 탱크가 죽어도 안 어긋난다
OWN = ["site", "kind", "carr", "later", "done", "grew", "roll", "land", "last", "room", "full", "nag", "out", "spot", "think", "look", "start", "target", "stay"]


def trig(who, conds, acts, keep=True):
    who = [who] if isinstance(who, str) else who
    acts = list(acts) + (["Preserve Trigger()"] if keep else [])
    if len(conds) > 16 or len(acts) > 64:
        raise SystemExit(f"트리거가 너무 깁니다 (조건 {len(conds)}, 동작 {len(acts)}): {conds[:2]}")
    return ("Trigger(%s){\nConditions:\n" % ",".join(f'"{w}"' for w in who) + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def at(who, unit, where, how="At least", n=1):
    return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'


def ore(who, how, n):
    return f'Set Resources("{who}", {how}, {n}, ore)'


def rich_at_least(n):
    return f'Accumulate("{ME}", At least, {n}, ore)'


def switch(name, on=True):
    return f'Switch("{name}", {"set" if on else "not set"})'


def flip(name, how="set"):
    return f'Set Switch("{name}", {how})'


def order(who, unit, src, dst):
    return f'Order("{who}", "{unit}", "{src}", "{dst}", attack)'


LOAD = 5                              # 한 번에 채우는 탄의 수. 게임이 정한 한도(캐리어 4, 리버 5)를 넘지 않는다


def loaded(D):
    return [u for u in D.troops() if u in facts.AMMO]


class Script:
    def __init__(self, D):
        self.D, self.d, self.out = D, D.d, []
        self.seats = [f"Player {n}" for n in sorted(D.seats)]
        self.humans = [f"Player {n}" for n in D.humans]
        self.sides = [f"Player {n}" for n in sorted(D.seats) if n not in D.wilds]
        self.values = D.values()
        self.no = {c: i for i, c in enumerate(D.order, 1)}
        self.kno = {k: i for i, k in enumerate(D.kinds, 1)}
        taken = {*D.troops(), *(k["building"] for k in D.kinds.values()), *(c["unit"] for c in D.carriers), *([D.courier["unit"]] if D.courier else []), D.picker, *BEACONS, *(s["unit"] for s in self.d.get("scenery", [])), *D.up_buildings(), "Protoss Pylon"}
        taken |= {facts.AMMO[u] for u in D.troops() if u in facts.AMMO} | {LEFTOVERS[t] for t in self.d.get("techs", []) if t in LEFTOVERS}
        if "시즈 모드" in self.d.get("techs", []) and "Edmund Duke (Tank Mode)" in D.troops():
            taken.add("Edmund Duke (Siege Mode)")
        self.sieges = "시즈 모드" in self.d.get("techs", []) and "Terran Siege Tank (Tank Mode)" in D.troops()
        self.free = [u for u in POOL if u not in taken]
        self.var, self.clocks = {}, {}
        for v in OWN:
            self.slot(v)

    # -- 조각 ------------------------------------------------------------
    def slot(self, name):
        if name not in self.var:
            if not self.free:
                raise SystemExit("변수로 쓸 유닛 종류가 모자랍니다. kinds 의 after 를 빼거나 칸을 줄이세요.")
            skip = self.sieges and self.free[0] == SIEGED and not name.startswith("clock") and len(self.free) > 1
            self.var[name] = self.free.pop(int(skip))
        return self.var[name]

    def is_(self, var, how, n, who=ME):
        return f'Deaths("{who}", "{self.slot(var)}", {how}, {n})'

    def put(self, var, how, n, who=ME):
        return f'Set Deaths("{who}", "{self.slot(var)}", {how}, {n})'

    def tick(self, seconds):
        """seconds 마다 한 바퀴 동안만 참. 같은 간격은 시계 하나를 함께 쓴다."""
        n = cycles(seconds)
        self.clocks.setdefault(n, f"clock{n}")
        return self.is_(self.clocks[n], "Exactly", 0, PC)

    def add(self, who, conds, acts, keep=True):
        self.out.append(trig(who, conds, acts, keep))

    def text(self, raw, **more):
        return 'Display Text Message(Always Display, "%s")' % rich(raw, {**self.values, **more})

    def say(self, key, **more):
        return self.text(self.d["text"]["say"][key], **more)

    def play(self, key):
        row = self.d.get("sounds", {}).get(key)
        return ['Play WAV("%s", %d)' % (row[0].replace("\\", "\\\\"), row[1])] if row else []

    def team(self, seat):
        return self.D.seats[seat]["team"]

    # -- 이어 붙이기 --------------------------------------------------------
    def build(self):
        for part in (self.ending, self.opening, self.count, self.sites, self.produce, self.income, self.comeback, self.shop, self.panel, self.flags, self.rivals, self.referee, self.tick_all):
            part()
        return SEP.join(self.out)

    def ending(self):
        """이긴 편 모두에게 한 바퀴에 Victory 를 준다. 한 사람이라도 이기면 게임이 나머지를 진 것으로 치기 때문이다."""
        for team, seats in self.D.team_seats.items():
            people = [f"Player {s}" for s in seats if s in self.D.humans]
            if people:
                self.add(people, [switch(f"이김 {team}")], [self.say("win"), *self.play("win"), "Victory()"], False)
                self.add(people, [switch("끝"), switch(f"이김 {team}", False)], [self.say("lose"), *self.play("lose"), "Defeat()"], False)

    def opening(self):
        D, d = self.D, self.d
        self.add(self.seats, [], [ore(ME, "Set To", d["money"]["start"]), f'Set Score("{ME}", Set To, 0, Kills)', f'Set Score("{ME}", Set To, 0, Razings)'], False)
        for team, seats in D.team_seats.items():         # 세력 설정으로도 맺지만 다시 못박는다
            for s in seats:
                foes = [f"Player {n}" for n in D.seats if n not in seats]
                acts = [f'Set Alliance Status("{p}", Enemy)' for p in foes] + [f'Set Alliance Status("Player {n}", Allied Victory)' for n in seats if n != s]
                self.add(f"Player {s}", [], acts, False)
        for s in D.wilds:
            self.add(f"Player {s}", [], [f'Set Alliance Status("Player {n}", Enemy)' for n in D.seats if n != s], False)
        board = f'Leader Board Control At Location("{rich(d["text"]["board"], self.values)}", "Buildings", "판")'
        if D.win.get("crown", {}).get("how") == "더해서":
            board = f'Leader Board Points("{rich(d["text"]["board"], self.values)}", Custom)'
        self.add(self.humans, [], ["Leaderboard Computer Players(enabled)", board, self.say("start"), f'Set Mission Objectives("{rich(d["text"]["goals"], self.values)}")'], False)
        if D.hidden():                                   # 컴퓨터가 사람의 시야를 받으면 숨은 유닛도 보고 쏜다
            for r in D.rivals:
                self.add(f"Player {r}", [], [f'Run AI Script("+Vi{h - 1}")' for h in D.humans], False)
        for r in D.rivals:
            self.add(f"Player {r}", [], [self.put("think", "Set To", cycles(d["rivals"][D.seats[r]["rival"]]["wait"]) if d["rivals"][D.seats[r]["rival"]]["wait"] else 0)], False)
        for tip in d["text"]["tips"]:
            self.add(self.humans, [self.is_("time", "At least", cycles(tip["at"]), PC)], [self.text(tip["say"])], False)
        self.add(self.humans, [self.is_("gone", "At least", 1, PC)], [self.say("gone")])

    def count(self):
        """내 땅의 수(land), 지난 바퀴보다 준 수(last), 병력이 상한에 찼는가(full)."""
        D, d = self.D, self.d
        for u in D.up_buildings():
            if u in LIFTS:                                # 띄운 건물로 땅 수를 늘리지 못하게 한다
                self.add(self.humans, [at(ME, u, "판")], [f'Kill Unit At Location("{ME}", "{u}", All, "판")'])
        self.add(self.seats, [], [self.put("land", "Set To", 0), self.put("room", "Set To", 0), self.put("full", "Set To", 0), self.put("spot", "Set To", 0)])
        extra = {}
        for c in D.order:
            more = round(D.cells[c].get("perk", {}).get("cap", 0) / d["cap"]["land"])
            extra[c] = more
            self.add(self.seats, [at(ME, "Buildings", f"땅 {c}")], [self.put("land", "Add", 1), self.put("last", "Subtract", 1), self.put("room", "Add", 1 + more)])
        self.add(self.seats, [self.is_("later", "At least", 1)], [self.put("last", "Set To", 0)])          # 다음 단계로 바꾸느라 잠깐 빈 것은 잃은 것이 아니다
        back = [ore(ME, "Add", D.claim["price"] * D.back["refund"] // 100)] if "refund" in D.back else []
        self.add(self.seats, [self.is_("last", "At least", 1)], [self.say("lose_land"), *self.play("lose_land"), *back])
        for n in range(2, 5):
            if back:
                self.add(self.seats, [self.is_("last", "At least", n)], back)
        for n in range(len(D.order) + 1):
            self.add(self.seats, [self.is_("land", "Exactly", n)], [self.put("last", "Set To", n)])
        pickers = ("shop" in d) + ("panel" in d) + bool(D.courier)
        rooms = range(len(D.order) + sum(extra.values()) + 1)
        limit = lambda n: d["cap"]["base"] + n * d["cap"]["land"]
        for n in rooms:
            self.add(self.humans, [self.is_("room", "Exactly", n), f'Command("{ME}", "Men", At least, {limit(n) + pickers})'], [self.put("full", "Set To", 1)])
        for name, r in d["rivals"].items():
            who = [f"Player {n}" for n in D.rivals if D.seats[n]["rival"] == name]
            by = D.crowd(r, "army")                          # 사람이 늘면 컴퓨터의 병력 상한이 는다
            for extra_cond, part in ([([self.is_("people", "Exactly", k, PC)], v) for k, v in enumerate(by, 1)] if by else [([], r.get("army", 100))]) if who else ():
                for n in rooms:
                    self.add(who, [*extra_cond, self.is_("room", "Exactly", n), f'Command("{ME}", "Men", At least, {max(1, limit(n) * part // 100)})'], [self.put("full", "Set To", 1)])
        self.add(self.humans, [self.is_("nag", "At least", 1)], [self.put("nag", "Subtract", 1)])
        self.add(self.humans, [self.is_("full", "Exactly", 1), self.is_("nag", "Exactly", 0), self.is_("time", "At least", cycles(60), PC)], [self.say("full"), self.put("nag", "Set To", cycles(120))])

    def sites(self):
        """땅에 건물을 세운다. 누가 어디에 무엇을 세울지 적고(site, kind, carr) → 터를 비우고 → 세우고 → 선 것을 보고 값을 치른다."""
        D, d, C = self.D, self.d, self.D.claim
        idle = [self.is_("site", "Exactly", 0), self.is_("later", "Exactly", 0)]
        pcs = [f"Player {n}" for n in D.rivals]
        growers = {k: v for k, v in D.kinds.items() if v.get("next")}
        if D.carriers:
            self.add(self.humans, [], [self.put("roll", "Set To", 0), *[flip(f"주사위{i}", "randomize") for i in range(7)]])
            for i in range(7):
                self.add(self.humans, [switch(f"주사위{i}")], [self.put("roll", "Add", 2 ** i)])
        for c in D.order:
            self.add(self.seats, [self.is_("later", "Exactly", self.no[c])], [self.put("site", "Set To", self.no[c]), self.put("later", "Set To", 0), self.put("grew", "Set To", 1)])
        # 어느 방법이든 그 칸에 적이 하나라도 있으면 안 선다. 같은 편은 괜찮다
        clear = lambda c: at("Foes", "Men", f"땅 {c}", "At most", 0)
        empty = lambda c: at("All players", "Buildings", f"땅 {c}", "At most", 0)
        # 밀어내기: 빈 칸을 병력으로 차지하고 값을 낸다. 컴퓨터는 늘 이 방법이다
        who = (self.humans if "밀어내기" in D.how else []) + pcs
        for c in D.order:
            kind = D.held_kind(c)
            if who:
                self.add(who, [at(ME, "Men", f"땅 {c}", "At least", C["need"]), empty(c), clear(c), *idle, rich_at_least(C["price"])],
                         [self.put("site", "Set To", self.no[c]), self.put("kind", "Set To", self.kno[kind]), self.put("carr", "Set To", 0)])
        if D.courier:                                    # 배달: 나르는 유닛이 빈 칸의 터에 머물러야 선다. 지나가기만 해서는 안 선다
            self.watch("배달", D.courier["unit"], [f"터 {c}" for c in D.order])
            for c in D.order:
                self.add(self.humans, [self.is_("배달 지금", "Exactly", self.no[c]), self.is_("배달 머묾", "At least", HOVER), empty(c), clear(c), *idle, rich_at_least(C["price"])],
                         [self.put("site", "Set To", self.no[c]), self.put("kind", "Set To", self.kno[D.held_kind(c)]), self.put("carr", "Set To", COURIER)])
        # 적이 남아 못 세우면 왜 안 서는지 한 번 알린다. 숨은 유닛이 막을 때는 이 글이 없으면 모른다
        movers = [D.courier["unit"]] if D.courier else [w["unit"] for w in D.carriers] if "일꾼" in D.how else []
        if movers:
            self.add(self.humans, [], [self.put("막힘 지금", "Set To", 0)])
            for c in D.order:
                for u in movers:
                    self.add(self.humans, [at(ME, u, f"터 {c}"), empty(c), at("Foes", "Men", f"땅 {c}", "At least", 1)], [self.put("막힘 지금", "Set To", 1)])
            self.add(self.humans, [self.is_("막힘 지금", "Exactly", 0)], [self.put("막힘", "Set To", 0)])
            self.add(self.humans, [self.is_("막힘 지금", "Exactly", 1)], [self.put("막힘", "Add", 1)])
            self.add(self.humans, [self.is_("막힘", "Exactly", HOVER)], [self.say("foes")])
        # 일꾼: 빈 칸의 터에 데려가면 세우고, 내 땅의 터에 데려가면 키운다
        for i, w in enumerate(D.carriers, 1):
            for c in D.order:
                if "일꾼" in D.how:
                    self.add(self.humans, [at(ME, w["unit"], f"터 {c}"), empty(c), clear(c), *idle],
                             [self.put("site", "Set To", self.no[c]), self.put("kind", "Set To", 0), self.put("carr", "Set To", i)])
                if C.get("grow") == "일꾼":
                    for k, v in growers.items():
                        self.add(self.humans, [at(ME, w["unit"], f"터 {c}"), at(ME, v["building"], f"땅 {c}"), at("Foes", "Men", f"땅 {c}", "At most", 0), *idle],
                                 [f'Remove Unit At Location("{ME}", "Buildings", All, "땅 {c}")', self.put("later", "Set To", self.no[c]), self.put("kind", "Set To", self.kno[v["next"]]), self.put("carr", "Set To", i)])
            low = 0
            for n, (k, odds) in enumerate(w["gives"].items()):
                high = 128 if n == len(w["gives"]) - 1 else low + max(1, round(odds * 1.28))
                self.add(self.humans, [self.is_("site", "At least", 1), self.is_("carr", "Exactly", i), self.is_("kind", "Exactly", 0), self.is_("roll", "At least", low), self.is_("roll", "At most", high - 1)],
                         [self.put("kind", "Set To", self.kno[k])])
                low = high
        # 저절로 커지기: 오래 지킨 땅. 나이는 판의 값이라 P8 에 둔다
        old = {k: v for k, v in growers.items() if v.get("after")}
        for c in D.order if old else ():
            for k, v in old.items():
                self.add(self.seats, [self.is_(f"age {c}", "At least", cycles(v["after"]), PC), at(ME, v["building"], f"땅 {c}"), at("Foes", "Men", f"땅 {c}", "At most", 0), *idle],
                         [f'Remove Unit At Location("{ME}", "Buildings", All, "땅 {c}")', self.put("later", "Set To", self.no[c]), self.put("kind", "Set To", self.kno[v["next"]]), self.put("carr", "Set To", FREE),
                          self.put(f"age {c}", "Set To", 0, PC)])
        # 컴퓨터는 일꾼이 없다. rivals 의 grow 에 적은 값이 남으면 제 땅을 키운다
        for name, r in d["rivals"].items():
            who = [f"Player {n}" for n in D.rivals if D.seats[n]["rival"] == name]
            for c in D.order if r.get("grow") and who else ():
                for k, v in growers.items():
                    self.add(who, [rich_at_least(r["grow"] + C["price"]), at(ME, v["building"], f"땅 {c}"), at("Foes", "Men", f"땅 {c}", "At most", 0), *idle],
                             [f'Remove Unit At Location("{ME}", "Buildings", All, "땅 {c}")', self.put("later", "Set To", self.no[c]), self.put("kind", "Set To", self.kno[v["next"]]), self.put("carr", "Set To", PAID)])
        # 세우기
        busy = self.is_("site", "At least", 1)
        for c in D.order:
            self.add(self.seats, [self.is_("site", "Exactly", self.no[c])], [f'Move Unit("All players", "Men", All, "터 {c}", "비켜")'])
        for c in D.order:
            for k, v in D.kinds.items():
                self.add(self.seats, [self.is_("site", "Exactly", self.no[c]), self.is_("kind", "Exactly", self.kno[k])], [f'Create Unit("{ME}", "{v["building"]}", 1, "땅 {c}")'])
        # 저그 건물은 주인이 보고 있는 칸이면 크립이 있어야 선다. 그냥 세워서 안 섰을 때만 해처리를 세웠다 바로 치워 발밑에 크립을 남기고 다시 세운다
        for c in D.order:
            for k, v in D.kinds.items():
                if needs_creep(v["building"]):
                    self.add(self.seats, [self.is_("site", "Exactly", self.no[c]), self.is_("kind", "Exactly", self.kno[k]), at(ME, "Buildings", f"땅 {c}", "At most", 0)],
                             [f'Create Unit("{ME}", "{CREEP_HELP}", 1, "땅 {c}")', f'Remove Unit At Location("{ME}", "{CREEP_HELP}", All, "땅 {c}")', f'Create Unit("{ME}", "{v["building"]}", 1, "땅 {c}")'])
        for c in D.order:
            self.add(self.seats, [self.is_("site", "Exactly", self.no[c]), at(ME, "Buildings", f"땅 {c}")],
                     [self.put("done", "Set To", 1), *([self.put("배달 집", "Set To", self.no[c])] if D.courier else []), f'Minimap Ping("땅 {c}")', *([self.put(f"age {c}", "Set To", 0, PC)] if old else [])])
        did = self.is_("done", "Exactly", 1)
        self.add(self.seats, [did, self.is_("carr", "Exactly", 0)], [ore(ME, "Subtract", C["price"])])
        for name, r in d["rivals"].items():
            who = [f"Player {n}" for n in D.rivals if D.seats[n]["rival"] == name]
            if r.get("grow") and who:
                self.add(who, [did, self.is_("carr", "Exactly", PAID)], [ore(ME, "Subtract", r["grow"])])
        if D.courier:
            self.add(self.humans, [did, self.is_("carr", "Exactly", COURIER)], [ore(ME, "Subtract", C["price"]), f'Remove Unit("{ME}", "{D.courier["unit"]}")'])
        for i, w in enumerate(D.carriers, 1):
            self.add(self.humans, [did, self.is_("carr", "Exactly", i)], [f'Remove Unit At Location("{ME}", "{w["unit"]}", 1, "비켜")'])
        self.add(self.humans, [did, self.is_("grew", "Exactly", 0)], [self.say("take"), *self.play("take")])
        if growers:
            self.add(self.humans, [did, self.is_("grew", "Exactly", 1)], [self.say("grow"), *self.play("take")])
        self.add(self.seats, [busy, self.is_("done", "Exactly", 0), self.is_("carr", "Exactly", 0)], [f'Remove Unit At Location("{ME}", "Men", 3, "비켜")'])       # 못 비켜난 몸이 막는다. 조금 덜어 내고 다음 바퀴에 다시 한다
        if "failed" in d["text"]["say"]:
            self.add(self.humans, [busy, self.is_("done", "Exactly", 0), self.is_("carr", "At least", 1)], [self.say("failed")])
        for c in D.order:
            self.add(self.seats, [self.is_("site", "Exactly", self.no[c])], [f'Move Unit("All players", "Men", All, "비켜", "땅 {c}")'])
        self.add(self.seats, [busy], [self.put(v, "Set To", 0) for v in ("site", "kind", "carr", "done", "grew")])
        if D.courier:
            self.hand_out()
        if any(b in HATCHES for b in [*(k["building"] for k in D.kinds.values()), *D.up_buildings()]):
            self.add(self.seats, [f'Command("{ME}", "Zerg Larva", At least, 1)'], [f'Remove Unit("{ME}", "Zerg Larva")'])

    def watch(self, key, unit, spots):
        """고르는 유닛이 어느 자리에 있는지(지금), 거기 몇 바퀴째 있는지(머묾) 센다. 자리를 옮기면 1 부터 다시 센다."""
        now, was, held = f"{key} 지금", f"{key} 앞", f"{key} 머묾"
        self.add(self.humans, [], [self.put(now, "Set To", 0)])
        for n, where in enumerate(spots, 1):
            self.add(self.humans, [at(ME, unit, where)], [self.put(now, "Set To", n)])
        self.add(self.humans, [self.is_(now, "Exactly", 0)], [self.put(was, "Set To", 0), self.put(held, "Set To", 0)])
        for n in range(1, len(spots) + 1):
            for other in (self.is_(was, "At most", n - 1), self.is_(was, "At least", n + 1)):
                self.add(self.humans, [self.is_(now, "Exactly", n), other], [self.put(was, "Set To", n), self.put(held, "Set To", 0)])
        self.add(self.humans, [self.is_(now, "At least", 1)], [self.put(held, "Add", 1)])

    def hand_out(self):
        """땅값이 모인 사람에게 나르는 유닛을 하나 준다. 가장 나중에 얻은 땅, 다른 내 땅, 땅이 없으면 내 병력이 있는 칸 차례로 나온다. 돈이 모자라지면 거둔다."""
        D, unit, price = self.D, self.D.courier["unit"], self.D.claim["price"]
        none = f'Command("{ME}", "{unit}", At most, 0)'
        self.add(self.humans, [f'Accumulate("{ME}", At most, {price - 1}, ore)', f'Command("{ME}", "{unit}", At least, 1)'], [f'Remove Unit("{ME}", "{unit}")'])
        rows = [(c, [at(ME, "Buildings", f"땅 {c}"), self.is_("배달 집", "Exactly", self.no[c])]) for c in D.order] + [(c, [at(ME, "Buildings", f"땅 {c}")]) for c in D.order]
        rows += [(c, [at(ME, "Men", f"땅 {c}"), self.is_("land", "Exactly", 0)]) for c in D.order]
        for c, near in rows:
            self.add(self.humans, [rich_at_least(price), none, *near], [f'Create Unit("{ME}", "{unit}", 1, "옆 {c}")', f'Minimap Ping("옆 {c}")', self.put("배달 알림", "Add", 1)])
        # 처음 몇 번만 글로 알린다. 뒤에는 미니맵 표시만 남긴다
        for n in range(1, TOLD + 1):
            self.add(self.humans, [self.is_("배달 알림", "Exactly", n)], [self.say("courier")], False)

    def produce(self):
        """땅의 건물이 병력을 낸다. later 를 적은 컴퓨터는 몇 분이 지나면 같은 건물에서 더 센 유닛이 나온다. 방업을 올린 사람에게 약한 유닛은 피해를 못 준다."""
        room, turns = self.is_("full", "Exactly", 0), {n: sorted(self.d["rivals"][self.D.seats[n]["rival"]].get("later", []), key=lambda x: x["after"]) for n in self.D.rivals}
        plain_sides = [s for s in self.sides if not any(s == f"Player {n}" for n, row in turns.items() if row)]
        waves = [(plain_sides, [], None)] if plain_sides else []
        for n, row in turns.items():
            edges = [0, *[cycles(x["after"] * 60) for x in row], None]
            for i, what in enumerate([None, *[x["unit"] for x in row]] if row else []):
                waves.append((f"Player {n}", [self.is_("time", "At least", edges[i], PC)] * bool(edges[i]) + ([self.is_("time", "At most", edges[i + 1] - 1, PC)] if edges[i + 1] else []), what))
        for c in self.D.order:
            cell, rows = self.D.cells[c], [(v["every"], v["building"], v["unit"], v["n"]) for v in self.D.kinds.values()]
            more = cell.get("perk", {}).get("extra")
            for every, building, unit, n in rows + ([(more["every"], "Buildings", more["unit"], more["n"])] if more else []):
                for who, when, what in waves:
                    self.add(who, [self.tick(every), room, *when, at(ME, building, f"땅 {c}")], [f'Create Unit("{ME}", "{what or unit}", {n}, "땅 {c}")'])
                    if what and what != unit:            # 상한이 찼으면 그 땅에 있는 약한 병력을 센 것으로 바꾼다. 안 그러면 약한 병력이 자리를 다 차지해 센 것이 안 나온다
                        self.add(who, [self.tick(every), self.is_("full", "Exactly", 1), *when, at(ME, building, f"땅 {c}"), at(ME, unit, f"땅 {c}", "At least", n)],
                                 [f'Remove Unit At Location("{ME}", "{unit}", {n}, "땅 {c}")', f'Create Unit("{ME}", "{what}", {n}, "땅 {c}")'])
        # 인터셉터와 스캐럽은 채워 주어야 때린다
        for u in loaded(self.D):
            self.add(self.seats, [self.tick(5)], [f'Modify Unit Hanger Count("{ME}", "{u}", {LOAD}, 0, "판")'])
        # 야생은 칸마다 처음 지키던 수까지만 다시 채운다. 쌓이면 아무도 못 뚫는 벽이 된다
        for w in [*self.D.wilds, *self.D.rivals]:
            for c in self.D.seats[w]["home"]:
                g = self.D.cells[c].get("guard")
                if g:
                    self.add(f"Player {w}", [self.tick(20), at(ME, "Buildings", f"땅 {c}"), at(ME, "Men", f"땅 {c}", "At most", g["n"] - 1)], [f'Create Unit("{ME}", "{g["unit"]}", 1, "땅 {c}")'])

    def income(self):
        D, m = self.D, self.d["money"]
        for c in D.order:
            gain = m["ore"] + D.cells[c].get("perk", {}).get("ore", 0)
            if gain:
                self.add(self.seats, [self.tick(m["every"]), at(ME, "Buildings", f"땅 {c}")], [ore(ME, "Add", gain)])
        for n in D.rivals:
            more = self.d["rivals"][D.seats[n]["rival"]]["income"]
            if more:
                self.add(f"Player {n}", [self.tick(m["every"]), self.is_("land", "At least", 1)], [ore(ME, "Add", more)])
        for i in range(7, -1, -1) if m["kill"] else ():
            self.add(self.seats, [f'Score("{ME}", Kills, At least, {100 * 2 ** i})'], [f'Set Score("{ME}", Subtract, {100 * 2 ** i}, Kills)', ore(ME, "Add", m["kill"] * 2 ** i)])
        if m["raze"]:
            self.add(self.seats, [f'Score("{ME}", Razings, At least, 1)'], [f'Set Score("{ME}", Set To, 0, Razings)', ore(ME, "Add", m["raze"])])

    def comeback(self):
        D, d, B = self.D, self.d, self.D.back
        none, some = self.is_("land", "Exactly", 0), self.is_("land", "At least", 1)
        if "aid" in B:
            self.add(self.seats, [self.tick(B["aid"]["every"]), none], [ore(ME, "Add", B["aid"]["ore"])])
        if "under" in B:
            self.add(self.seats, [self.tick(B["under"]["every"]), some, self.is_("land", "At most", B["under"]["lands"])], [ore(ME, "Add", B["under"]["ore"])])
        if "upkeep" in B:
            self.add(self.seats, [self.tick(B["upkeep"]["every"]), self.is_("land", "At least", B["upkeep"]["lands"])], [ore(ME, "Subtract", B["upkeep"]["ore"])])
        for c in D.order:
            if "mend" in B:
                self.add(self.seats, [self.tick(B["mend"]["every"]), at(ME, "Buildings", f"땅 {c}")], [f'Modify Unit Hit Points("{ME}", "Men", 100, {B["mend"]["n"]}, "땅 {c}")'])
            if D.cells[c].get("perk", {}).get("heal"):
                self.add(self.seats, [self.tick(D.cells[c]["perk"]["heal"]), at(ME, "Buildings", f"땅 {c}")], [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "땅 {c}")'])
        if "reborn" in B:
            for team, seats in D.team_seats.items():
                if len(seats) > 1:
                    # 나르는 유닛만 남은 것도 병력이 없는 것이다. Men 으로 세면 그 하나 때문에 되살아나지 못한다
                    alone = [at(ME, u, "판", "At most", 0) for u in D.troops()] if D.courier else [at(ME, "Men", "판", "At most", 0)]
                    when = [self.tick(B["reborn"]["every"]), none, *alone, at(D.group(team), "Buildings", "판")]
                    people = [f"Player {s}" for s in seats if s in D.humans]
                    if people:
                        self.add(people, when, [self.say("reborn")], False)
                    self.add([f"Player {s}" for s in seats], when,
                             [f'Move Location("{D.group(team)}", "Buildings", "판", "나올 곳")', f'Create Unit("{ME}", "{B["reborn"]["unit"]}", {B["reborn"]["n"]}, "나올 곳")'])
        # 땅이 하나도 없는 채로 오래 있으면 끝난다. 숨어 다니는 한 기 때문에 판이 안 끝나는 일을 막는다
        late = cycles(d["landless"])
        self.add(self.seats, [some], [self.put("out", "Set To", 0)])
        self.add(self.seats, [none, self.is_("out", "At most", late)], [self.put("out", "Add", 1)])
        self.add(self.humans, [self.is_("out", "Exactly", 2)], [self.say("landless"), *([self.say("aid")] if "aid" in B else []), *self.play("alarm")])
        for team, seats in D.team_seats.items():
            for s in seats:
                gone = [self.is_("out", "At least", late), at(D.group(team), "Buildings", "판", "At most", 0)]
                over = [self.say("out" if len(seats) == 1 else "lose"), *self.play("lose"), "Defeat()"] if s in D.humans else []
                self.add(f"Player {s}", gone, [f'Kill Unit At Location("{ME}", "Men", All, "판")', *over], not over)

    def shop(self):
        """한 번 올리면 하나 사고 제자리로 돌아온다. 돈이 모자라면 아무 글 없이 그대로 두고, 모이는 순간 사진다."""
        D, d = self.D, self.d
        if not D.goods:
            return
        here, back = at(ME, D.picker, "상점"), f'Move Unit("{ME}", "{D.picker}", All, "상점", "상점 자리")'
        self.add(self.humans, [here, self.is_("land", "At least", 1)], [f'Move Location("{ME}", "Buildings", "판", "나올 곳")', self.put("spot", "Set To", 1)])
        self.add(self.humans, [here, self.is_("land", "Exactly", 0), at(ME, "Men", "판")], [f'Move Location("{ME}", "Men", "판", "나올 곳")', self.put("spot", "Set To", 1)])
        for i, g in enumerate(D.goods):
            on = at(ME, D.picker, f"물건 {i}")
            pay = [ore(ME, "Subtract", g["price"]), self.text(g["say"]), *self.play("buy"), back]
            if g["kind"] == "회복":
                self.add(self.humans, [on, rich_at_least(g["price"])], [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "판")', *pay])
                continue
            self.add(self.humans, [on, self.is_("spot", "Exactly", 0)], [self.say("nospot"), back])
            room = [self.is_("full", "Exactly", 0)] if g["kind"] == "병력" else []
            if room:
                self.add(self.humans, [on, self.is_("full", "Exactly", 1)], [self.say("full"), back])
            unit, n = (g["unit"], g["n"]) if g["kind"] == "병력" else (next(c["unit"] for c in D.carriers if c["id"] == g["carrier"]), 1)
            self.add(self.humans, [on, rich_at_least(g["price"]), self.is_("spot", "Exactly", 1), *room], [f'Create Unit("{ME}", "{unit}", {n}, "나올 곳")', 'Minimap Ping("나올 곳")', *pay])

    def panel(self):
        """고른 병사는 올라선 자리에 그대로 둔다. 서 있는 동안 그 칸으로 계속 보내므로 새로 나온 병력도 따라간다. 내려오면 멈춘다.
        이미 그 칸에 있는 병력에는 다시 명령하지 않는다. 싸우는 유닛에 거듭 명령하면 쏘다 말고 움찔거리고, 도착한 병력을 손으로 움직일 수도 없다."""
        pads, troops = list(self.D.pads()), self.D.troops()
        if not pads:
            return
        self.watch("지도", self.D.picker, [f"발판 {c}" for c in pads])
        for n, c in enumerate(pads, 1):
            here = self.is_("지도 지금", "Exactly", n)
            self.add(self.humans, [here, self.is_("지도 머묾", "Exactly", 1)], [*[order(ME, u, "판", f"땅 {c}") for u in troops], f'Minimap Ping("땅 {c}")'])
            rows = [order(ME, u, f"땅 {o}", f"땅 {c}") for o in self.D.order if o != c for u in troops]
            for i in range(0, len(rows), 60):
                self.add(self.humans, [here, self.is_("지도 머묾", "At least", 1 + AGAIN)], rows[i:i + 60])
        self.add(self.humans, [self.is_("지도 머묾", "At least", 1 + AGAIN)], [self.put("지도 머묾", "Set To", 1)])

    def flags(self):
        """컴퓨터가 고를 때 보는 표시. 사람의 땅과 땅이 가장 많은 편의 땅."""
        want = {w for r in self.d["rivals"].values() for w in r["wants"]}
        for c in self.D.order:
            if "사람" in want:
                self.add(self.humans, [at(ME, "Buildings", f"땅 {c}")], [flip(f"사람땅 {c}")])
            if "앞선 편" in want:
                self.add([f"Player {n}" for n in [*self.D.humans, *self.D.rivals]], [at(ME, "Buildings", f"땅 {c}"), 'Commands the Most At("Buildings", "판")', self.is_("land", "At least", 3)], [flip(f"앞선땅 {c}")])

    # -- 컴퓨터 상대 -------------------------------------------------------
    def rivals(self):
        """생각할 때가 되면 내 땅에 붙은 칸을 모두 표시하고, 바라는 차례대로 랜덤 자리부터 훑어 하나를 골라 친다."""
        for name, r in self.d["rivals"].items():
            who = [f"Player {n}" for n in self.D.rivals if self.D.seats[n]["rival"] == name]
            if who:
                self.rival(who, r)

    def rival(self, who, r):
        D, C = self.D, self.D.claim
        N, bits = len(D.order), max(1, (len(D.order) - 1).bit_length())
        look, miss, stick = self.is_("look", "Exactly", 1), r.get("miss", 0), r.get("stick", 0)
        self.add(who, [self.is_("think", "At least", 1)], [self.put("think", "Subtract", 1)])
        go = [self.put("think", "Set To", cycles(r["think"])), self.put("look", "Set To", 1), self.put("start", "Set To", 1), flip("앞에서", "randomize"), *[flip(f"주사위{i}", "randomize") for i in range(max(bits, 3 if miss else 0))]]
        self.add(who, [self.is_("think", "Exactly", 0), self.is_("look", "Exactly", 0), at(ME, "Men", "판", "At least", r["troops"])], go)
        self.add(who, [self.is_("think", "Exactly", 0), self.is_("look", "Exactly", 0), self.is_("land", "Exactly", 0), at(ME, "Men", "판")], go)
        for v in range(miss):
            self.add(who, [look, *[switch(f"주사위{i}", bool(v >> i & 1)) for i in range(3)]], [self.put("look", "Set To", 0)])
        for i in range(bits):
            self.add(who, [look, switch(f"주사위{i}")], [self.put("start", "Add", 2 ** i)])
        self.add(who, [look], [flip(f"이웃 {c}", "clear") for c in D.order])
        for c in D.order:
            self.add(who, [look, at(ME, "Buildings", f"땅 {c}")], [flip(f"이웃 {n}") for n in D.roads[c]])
        self.add(who, [look, self.is_("land", "Exactly", 0)], [flip(f"이웃 {c}") for c in D.order])
        for c in D.order:
            self.add(who, [look, at(ME, "Buildings", f"땅 {c}")], [flip(f"이웃 {c}", "clear")])
            if any(len(D.team_seats[D.seats[int(p.split()[1])]["team"]]) > 1 for p in who):
                self.add(who, [look, at("Allies", "Buildings", f"땅 {c}")], [flip(f"이웃 {c}", "clear")])

        def send(c):
            """c 를 친다. 목표 로케이션도 그 칸으로 옮겨 뒤에 남은 병력을 부르는 데 쓴다."""
            near = [c, *D.roads[c]]
            if r["send"] == "두 칸":
                near += [n for m in D.roads[c] for n in D.roads[m]]
            src = ["판"] if r["send"] == "모두" else [f"땅 {n}" for n in dict.fromkeys(near)][:50]
            return [self.put("look", "Set To", 2), *[order(ME, "Men", s, f"땅 {c}") for s in src], f'Move Location("{ME}", "Buildings", "땅 {c}", "목표")']
        if r.get("guard"):
            for c in D.order:
                self.add(who, [look, at(ME, "Buildings", f"땅 {c}"), at("Foes", "Men", f"땅 {c}", "At least", r["guard"])], send(c))
        if stick:
            for c in D.order:
                self.add(who, [look, self.is_("target", "Exactly", self.no[c]), self.is_("stay", "At least", 1), switch(f"이웃 {c}")], [self.put("stay", "Subtract", 1), *send(c)])
        for w in r["wants"]:
            # 랜덤 자리부터 끝까지 훑고, 없으면 반은 앞에서부터 반은 뒤에서부터 훑는다. 늘 앞에서부터면 앞 번호 칸의 사람만 자주 맞는다
            for part in (0, 1, 2):
                for c in (reversed(D.order) if part == 2 else D.order):
                    extra = {"빈 땅": [at("All players", "Buildings", f"땅 {c}", "At most", 0), rich_at_least(C["price"])],
                             "약한 땅": [at("Foes", "Buildings", f"땅 {c}"), at("Foes", "Men", f"땅 {c}", "At most", r.get("weak", 0))],
                             "앞선 편": [switch(f"앞선땅 {c}")], "사람": [switch(f"사람땅 {c}")], "특별한 땅": [], "아무 데나": []}[w]
                    if w == "특별한 땅" and c not in D.win["crown"]["cells"]:
                        continue
                    self.add(who, [look, *[[self.is_("start", "At most", self.no[c])], [switch("앞에서")], []][part], switch(f"이웃 {c}"), *extra], [self.put("target", "Set To", self.no[c]), self.put("stay", "Set To", stick), *send(c)])
        picked = self.is_("look", "Exactly", 2)
        if r["send"] != "모두":                           # 둘레가 모두 내 땅인 칸의 병력은 싸울 일이 없다. 앞으로 보낸다
            for c in D.order:
                if len(D.roads[c]) <= 12:
                    self.add(who, [picked, at(ME, "Buildings", f"땅 {c}"), *[at(ME, "Buildings", f"땅 {n}") for n in D.roads[c]]], [order(ME, "Men", f"땅 {c}", "목표")])
        self.add(who, [self.is_("look", "At least", 1)], [self.put("look", "Set To", 0)])
        # 남는 돈으로 병력을 산다. after(분)가 지나면 더 센 것으로 바꾼다. 컴퓨터는 업그레이드를 못 하므로 이것으로 사람을 따라간다
        rows, by = sorted(r.get("buys", []), key=lambda b: b.get("after", 0)), D.crowd(r, "buys")
        for i, b in enumerate(rows):
            when = ([self.is_("time", "At least", cycles(b["after"] * 60), PC)] if b.get("after") else []) + ([self.is_("time", "At most", cycles(rows[i + 1]["after"] * 60) - 1, PC)] if i + 1 < len(rows) else [])
            for cond, times in [([self.is_("people", "Exactly", k, PC)], v) for k, v in enumerate(by, 1)] if by else [([], 1)]:
                self.add(who, [*when, *cond, rich_at_least(b["price"] + C["price"]), self.is_("full", "Exactly", 0), self.is_("land", "At least", 1)],
                         [f'Move Location("{ME}", "Buildings", "판", "나올 곳")', f'Create Unit("{ME}", "{b["unit"]}", {b["n"] * times}, "나올 곳")', ore(ME, "Subtract", b["price"])])

    # -- 심판(P8) ---------------------------------------------------------
    def referee(self):
        D, W = self.D, self.D.win
        self.add(PC, [self.is_("gone", "At least", 1, PC)], [self.put("gone", "Set To", 0, PC)])
        self.add(PC, [at(LEFT, "Buildings", "판")], [self.put("gone", "Set To", 1, PC)])
        fill = {s: D.filler(s) for s in D.humans}
        for s, n in fill.items():                         # 안 들어온 자리는 컴퓨터가 맡는다. 그 사람이 시작할 때 가질 것을 그대로 준다
            seat = D.seats[s]
            if n:
                make = [f'Create Unit("Player {n}", "{D.kinds[D.kind_of(s, c)]["building"]}", 1, "땅 {c}")' for c in seat["home"]]
                make += [f'Create Unit("Player {n}", "{seat["troops"]["unit"]}", {seat["troops"]["n"]}, "땅 {seat["home"][0]}")'] if seat.get("troops") else []
                self.add(PC, [self.is_("time", "Exactly", 0, PC), f'Command("Player {s}", "Any unit", At most, 0)'], make, False)
        if self.d["left"] == "컴퓨터":
            heirs = {s: n or D.rivals[0] for s, n in fill.items()}
            if len(set(heirs.values())) == 1:
                self.add(PC, [], [f'Give Units to Player("{LEFT}", "Player {next(iter(heirs.values()))}", "Any unit", All, "판")'])
            else:                                         # 편마다 맡는 컴퓨터가 다르다. 방금 나간 자리를 찾아 그 편 컴퓨터에게 준다
                for s, n in heirs.items():
                    beat = f"beat {s}"                    # 살아 있는 동안 바퀴마다 P8 의 칸에 1 을 적는다
                    self.add(f"Player {s}", [], [self.put(beat, "Set To", 1, PC)])
                    self.add(PC, [self.is_(beat, "Exactly", 0, PC), self.is_(f"here {s}", "Exactly", 1, PC)], [self.put("heir", "Set To", n, PC), self.put(f"here {s}", "Set To", 0, PC)])
                    self.add(PC, [self.is_(beat, "Exactly", 1, PC)], [self.put(f"here {s}", "Set To", 1, PC), self.put(beat, "Set To", 0, PC)])
                for n in sorted(set(heirs.values())):
                    self.add(PC, [self.is_("heir", "Exactly", n, PC)], [f'Give Units to Player("{LEFT}", "Player {n}", "Any unit", All, "판")'])
        else:
            self.add(PC, [], [f'Kill Unit At Location("{LEFT}", "Any unit", All, "판")'])
        counted = any(r.get("by_people") for r in self.d["rivals"].values())
        if counted:
            self.add(PC, [], [self.put("people", "Set To", 0, PC)])
        for h in self.humans if counted else ():
            self.add(PC, [f'Command("{h}", "Any unit", At least, 1)'], [self.put("people", "Add", 1, PC)])
        for n in D.rivals:                                # 사람이 여럿이면 시작할 때 컴퓨터의 병력을 더 놓는다
            s = D.seats[n]
            for k, v in enumerate(D.crowd(self.d["rivals"][s["rival"]], "troops") or [], 1):
                if v:
                    self.add(PC, [self.is_("people", "Exactly", k, PC)], [f'Create Unit("Player {n}", "{s["troops"]["unit"]}", {v}, "땅 {s["home"][0]}")'], False)
        teams, begun = list(D.team_seats), self.is_("time", "At least", 4, PC)
        alone = {t: next((f"Player {s}" for s in D.team_seats[t] if s in D.humans), None) for t in teams}
        won = lambda t: [flip(f"이김 {t}"), flip("끝")]
        fresh = switch("끝", False)
        for t in teams:                                   # 마지막까지 남은 편
            others = [x for o in teams if o != t for x in (at(D.group(o), "Buildings", "판", "At most", 0), at(D.group(o), "Men", "판", "At most", 0))]
            self.add(PC, [begun, fresh, *others], won(t))
        if "lands" in W:
            for t in D.may_win("lands"):
                v, need = f"hold {t}", W["lands"]["count"]
                self.add(PC, [begun, at(D.group(t), "Buildings", "판", "At most", need - 1)], [self.put(v, "Set To", 0, PC)])
                self.add(PC, [begun, at(D.group(t), "Buildings", "판", "At least", need)], [self.put(v, "Add", 1, PC)])
                self.add(PC, [fresh, self.is_(v, "At least", cycles(W["lands"]["hold"]), PC)], won(t))
        if "crown" in W:
            row = W["crown"]
            for t in D.may_win("crown"):
                v = f"crown {t}"
                every = [at(D.group(t), "Buildings", f"땅 {c}") for c in row["cells"]]
                score = [f'Set Score("Player {s}", Add, 1, Custom)' for s in D.team_seats[t]] if row["how"] == "더해서" else []
                if row["how"] == "이어서":
                    for c in row["cells"]:
                        self.add(PC, [at(D.group(t), "Buildings", f"땅 {c}", "At most", 0)], [self.put(v, "Set To", 0, PC)])
                self.add(PC, [begun, *every], [self.put(v, "Add", 1, PC), *score])
                self.add(PC, [fresh, self.is_(v, "At least", cycles(row["seconds"]), PC)], won(t))
        if "time" in W:
            total = ticks(W["time"]["minutes"] * 60)
            self.add(PC, [], [f"Set Countdown Timer(Set To, {total})"], False)
            due = [begun, fresh, "Countdown Timer(At most, 0)"]
            self.add(PC, [], [self.put("tied", "Set To", 0, PC), *[flip(f"비김 {t}", "clear") for t in teams]])
            for n in range(len(D.order), 0, -1):
                for t in teams:
                    self.add(PC, [*due, self.is_("tied", "At most", 9, PC), at(D.group(t), "Buildings", "판", "At least", n)], [flip(f"비김 {t}"), self.put("tied", "Add", 1, PC)])
                self.add(PC, [*due, self.is_("tied", "At least", 1, PC), self.is_("tied", "At most", 9, PC)], [self.put("tied", "Add", 10, PC)])
            for t in teams:
                self.add(PC, [*due, *([self.is_("tied", "Exactly", 11, PC)] if W["time"]["tie"] == "연장" else [self.is_("tied", "At least", 11, PC)]), switch(f"비김 {t}")], [flip(f"이김 {t}")])
            if W["time"]["tie"] == "연장":
                self.add(PC, [*due, self.is_("tied", "At least", 12, PC)], [f"Set Countdown Timer(Set To, {ticks(60)})", self.put("more", "Set To", 2, PC)])
                self.add(PC, [*due, self.is_("tied", "Exactly", 0, PC)], [flip("끝")])
            for t in teams:
                self.add(PC, [switch(f"이김 {t}")], [flip("끝")])
            self.add(PC, [self.is_("more", "At least", 1, PC)], [self.put("more", "Subtract", 1, PC)])
        self.news(teams)
        want = {w for r in self.d["rivals"].values() for w in r["wants"]}
        stale = [flip(f"{k} {c}", "clear") for c in D.order for k, w in (("사람땅", "사람"), ("앞선땅", "앞선 편")) if w in want]
        for i in range(0, len(stale), 60):
            self.add(PC, [self.tick(15)], stale[i:i + 60])

    def news(self, teams):
        """모두에게 알리는 일. P8 의 값이 바뀐 것을 다음 바퀴에 사람마다 한 번씩 읽는다."""
        D, W = self.D, self.D.win
        for t in teams:
            name = self.d["teams"][t]["name"]
            if "lands" in W and t in D.may_win("lands"):
                self.add(self.humans, [self.is_(f"hold {t}", "Exactly", 1, PC)], [self.say("near_lands", 편=name), *self.play("alarm")])
            if "crown" in W and t in D.may_win("crown"):
                go = W["crown"]["how"] == "이어서"        # 더해서 세면 값이 한자리에 멈춰 있을 수 있어 한 번만 알린다
                self.add(self.humans, [self.is_(f"crown {t}", "Exactly", 1, PC)], [self.say("near_crown", 편=name), *self.play("alarm")], go)
                self.add(self.humans, [self.is_(f"crown {t}", "Exactly", max(2, cycles(W["crown"]["seconds"]) // 2), PC)], [self.say("crown_half", 편=name), *self.play("alarm")], go)
        if "time" in W:
            self.add(self.humans, [self.is_("time", "At least", 4, PC), f"Countdown Timer(At most, {ticks(60)})"], [self.say("time_left"), *self.play("alarm")], False)
            if W["time"]["tie"] == "연장":
                self.add(self.humans, [self.is_("more", "Exactly", 1, PC)], [self.say("tie")])

    def tick_all(self):
        D = self.D
        if any(k.get("after") for k in D.kinds.values()):
            for c in D.order:
                self.add(PC, [at("All players", "Buildings", f"땅 {c}", "At most", 0)], [self.put(f"age {c}", "Set To", 0, PC)])
                self.add(PC, [at("All players", "Buildings", f"땅 {c}")], [self.put(f"age {c}", "Add", 1, PC)])
        self.add(PC, [], [self.put("time", "Add", 1, PC)])
        for n, v in self.clocks.items():
            self.add(PC, [], [self.put(v, "Add", 1, PC)])
            self.add(PC, [self.is_(v, "At least", n, PC)], [self.put(v, "Set To", 0, PC)])


def tokens(text, S):
    """더 얹는 트리거 속 이름표를 바꾼다: {변수:time} 변수 칸, {바퀴:5} 5초의 바퀴 수, {시계:180} 180초의 화면 시계 숫자."""
    def one(m):
        kind, key = m.groups()
        if kind == "변수" and key not in S.var:
            raise SystemExit(f"더 얹는 트리거에 모르는 변수 {key} 가 있습니다. 쓸 수 있는 것: {', '.join(S.var)}")
        return S.var[key] if kind == "변수" else str(cycles(float(key)) if kind == "바퀴" else ticks(float(key)))
    return re.sub(r"\{(변수|바퀴|시계):([^}]*)\}", one, text)
