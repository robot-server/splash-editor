"""설계를 트리거 글로 바꾼다.

한 바퀴는 1번 자리부터 8번 자리까지, 자리마다 위에서 아래로 돈다. 박자는 자리마다 스스로 센다. 모든 시간은 박자로 센다.
값은 뛰고 있는 자리의 죽음 수에만 적는다. 판 전체의 일은 스위치에 적어, 누가 나가도 남은 자리가 이어 간다.
컴퓨터가 싸우는 맵: 사람은 박자마다 같은 팀 컴퓨터의 칸을 채워 '여기 있다' 를 알린다. 칸이 비면 컴퓨터가 그 자리 몫의 부대를 짠다.
컴퓨터가 없는 맵: 건물을 중립에 두고 살아 있는 팀원이 받는다. 주인이 나가면 중립이 되었다가 다른 팀원에게 간다 (원본 tbDrz3HY).
"""
from __future__ import annotations

import math

import land
from design import BEAT, CASTS, CYCLE, HUES, WALKER_FIX, WORKERS, Seats, battles, eye, fights, foe, lab_users, labs, mixes, respawn, scmap, stats, used_units

ME = "Current Player"
SLOTS = ["Terran Command Center", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Supply Depot", "Terran Refinery", "Terran Barracks", "Terran Academy", "Terran Factory",
         "Terran Starport", "Terran Control Tower", "Terran Science Facility", "Terran Covert Ops", "Terran Physics Lab", "Terran Machine Shop", "Terran Bunker", "Zerg Hatchery",
         "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den", "Zerg Defiler Mound", "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Ultralisk Cavern",
         "Zerg Spawning Pool", "Zerg Creep Colony", "Zerg Extractor", "Protoss Robotics Facility", "Protoss Assimilator", "Protoss Observatory", "Protoss Gateway",
         "Protoss Citadel of Adun", "Protoss Templar Archives", "Protoss Stargate", "Protoss Fleet Beacon", "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay",
         "Protoss Shield Battery", "Zerg Overmind", "Zerg Cerebrate", "Ion Cannon", "Psi Disrupter", "Terran Missile Turret", "Zerg Spore Colony", "Protoss Nexus", "Zerg Sunken Colony"]
B3, B2, BEAT_SW, OUT, WIN, CAME, GONE = (1, 2, 3), (4, 5), 9, 11, 15, 21, 30        # 스위치: 랜덤 셋, 랜덤 둘, 박자, 진 팀, 이긴 팀, 사람이 있던 팀, 부서진 앞 건물
NEUTRAL = "Player 12"
IDLE, GATHER, MARCH, HIT, GUARD, HOLD, DRAFT, DEAD = range(8)    # 컴퓨터가 하는 일
ENERGY, HANGAR, SCARAB = 1, 2, 3                                 # 유닛 프리셋 번호 (트리거에 적는 번호, 1부터)
PRESETS = {ENERGY: ["--energy", "100"], HANGAR: ["--hangar", "8"], SCARAB: ["--hangar", "10"]}


def esc(text):
    """설계의 글을 트리거 글 안에 넣을 꼴로 바꾼다."""
    swap = {"\n": "\\r\\n", '"': '\\"', "\\": "\\\\"}
    return "".join(swap.get(c) or (f"\\x{ord(c):02X}" if ord(c) < 32 else c) for c in text)


def beats(seconds):
    return max(1, round(seconds / BEAT))


class Rules:
    def __init__(self, d, lobby, tables=None, tick=None):
        """tables[단계][상대 꼴] = squads 이름 8개. tick 은 박자 하나의 바퀴 수. 모의에서는 작게 준다."""
        self.d, self.lobby, self.s = d, lobby, Seats(d)
        self.out, self.t = [], d["text"]
        self.tick = tick or max(1, round(BEAT / CYCLE))
        used = {d["break"]["core"]["unit"], *(f["unit"] for f in (d["break"].get("fronts") or {}).values()), *(u["unit"] for u in d.get("team_units") or []), *labs(d)}
        self.pool, self.slot = [u for u in SLOTS if u not in used], {}
        self.names = d["names"]
        self.goals = land.targets(d)
        self.fronts = d["break"].get("fronts") or {}
        self.need = d["break"].get("need", 0) if self.fronts else 0
        self.posts = land.posts(d)
        self.squads = list(d["squads"])
        self.pool_ai = self.candidates()
        self.tables = tables or [[[p[i % len(p)] for i in range(8)] for _ in range(4)] for p in self.pool_ai]
        self.tiers = len(d["styles"][0]["rooms"])
        self.people = [self.p(n) for n in self.s.people]
        self.foe, self.helps = foe(d), d.get("helps") or {}
        self.bots = [self.p(n) for n in self.s.bots] if battles(d) else []               # 싸우는 컴퓨터
        self.all = [self.p(n) for n in self.s.people + self.s.bots]
        self.base = 1 if d["fill"] == "always" else 0
        self.most = max((len(self.s.cover[b]) for b in self.s.bots), default=0) + self.base if self.bots else 0          # 컴퓨터 하나가 맡는 가장 많은 자리

    # ---------------------------------------------------------------- 글 조각
    @staticmethod
    def p(n):
        return f"Player {n}"

    def var(self, name):
        if name not in self.slot:
            if not self.pool:
                raise ValueError("값을 적을 칸이 모자랍니다")
            self.slot[name] = self.pool.pop(0)
        return self.slot[name]

    def at(self, name, how, n, who=ME):
        return f'Deaths("{who}", "{self.var(name)}", {how}, {n})'

    def put(self, name, how, n, who=ME):
        return f'Set Deaths("{who}", "{self.var(name)}", {how}, {n})'

    def is_(self, name, n, who=ME):
        return self.at(name, "Exactly", n, who)

    def say(self, key, **fill):
        return f'Display Text Message(Always Display, "{esc(self.t[key].format(**fill))}")'

    def menu(self, key, room, rows, **fill):
        """고르기 전에 보여 주는 글. 어느 자리 비콘이 무엇인지 한 줄씩 적는다. rows 는 비콘 차례대로 (이름, 설명)."""
        lines = {}
        for (x, y, _, _), row in zip(room.pads, rows):
            lines.setdefault(round(y), []).append((x, *row))
        out, tall = [], [lines[y] for y in sorted(lines)]
        for i, row in enumerate(tall):
            up = "" if len(tall) == 1 else "위 " if i == 0 else "아래 " if i == len(tall) - 1 else "가운데 " if len(tall) == 3 else f"{i + 1}째 줄 "
            row.sort()
            if len(rows) > 8:                                                   # 화면에 열한 줄까지만 뜬다
                out.append(f"\x04{up}왼쪽부터\x02: " + ", ".join(name for _, name, _ in row))
                continue
            for k, (_, name, note) in enumerate(row):
                side = "" if len(row) == 1 else "왼쪽" if k == 0 else "오른쪽" if k == len(row) - 1 else "가운데" if len(row) == 3 else f"왼쪽에서 {k + 1}번째"
                out.append(f"\x04{(up + side).strip()}\x02: \x07{name}\x02" + (f" - {note}" if note else ""))
        return f'Display Text Message(Always Display, "{esc(chr(10).join([self.t[key].format(**fill), *out]))}")'

    def choices(self, key, h, **fill):
        return self.menu(key, self.lobby.halls[h], [(p["name"], p.get("note")) for p in self.d["halls"][h]["pads"]], **fill)

    @staticmethod
    def bring(unit, where, how, n, who=ME):
        return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'

    def bits(self, switches, v):
        return [f'Switch("Switch {s}", {"set" if v >> i & 1 else "not set"})' for i, s in enumerate(switches)]

    def roll(self, switches):
        return [f'Set Switch("Switch {s}", randomize)' for s in switches]

    def add(self, who, conds, acts, keep=True, beat=False):
        who = [who] if isinstance(who, str) else list(who)
        if not who:
            return
        conds = ([f'Switch("Switch {BEAT_SW}", set)'] if beat else []) + (conds or [])
        conds = conds or ["Always()"]
        acts = acts + (["Preserve Trigger()"] if keep else [])
        if len(conds) > 16 or len(acts) > 64:
            raise ValueError(f"트리거 하나에 조건 {len(conds)}개, 동작 {len(acts)}개는 못 넣습니다: {conds[:3]}")
        self.out.append(f"Trigger({','.join(chr(34) + w + chr(34) for w in who)}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds)
                        + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")

    def make(self, units, where="stage"):
        """부대 하나를 만드는 동작들. 캐리어는 인터셉터를 채우고 마법 유닛은 에너지를 채워 내보낸다."""
        out = []
        for u, n in units.items():
            kind = HANGAR if "Carrier" in u else SCARAB if "Reaver" in u else ENERGY if stats()[u]["spellcaster"] else 0
            out.append(f'Create Unit with Properties("{ME}", "{u}", {n}, "{where}", {kind})' if kind else f'Create Unit("{ME}", "{u}", {n}, "{where}")')
        return out

    def ore(self, how, n, kind="gas"):
        return f'Set Resources("{ME}", {how}, {n}, {kind})'

    # ---------------------------------------------------------------- 자료
    def candidates(self):
        """단계마다 컴퓨터가 고를 수 있는 부대들."""
        d = self.d
        return [list(dict.fromkeys(q for x in d["styles"] for q in d["rooms"][x["rooms"][t]] if d["squads"][q].get("computer", True))) for t in range(len(d["styles"][0]["rooms"]))]

    def fighters(self):
        out = [u for u, at in used_units(self.d).items() if fights(u) and not (u in WORKERS and at.startswith("helps."))]
        return list(dict.fromkeys(out + [WALKER_FIX[u] for u in out if u in WALKER_FIX]))

    def helpers(self):
        """컴퓨터 부대에서 공격 명령을 못 받는 유닛. 이동 명령을 따로 준다."""
        d, out = self.d, []
        for t in self.pool_ai:
            for q in t:
                out += [u for _, m in mixes(d["squads"][q]) for u in m if not fights(u)]
        if self.foe.get("scout"):
            out.append(self.foe["scout"])
        return list(dict.fromkeys(out))

    def owners(self, t):
        """이 팀 건물의 주인이 될 수 있는 자리들. 컴퓨터가 있으면 늘 그 컴퓨터다."""
        return [self.p(self.s.owner[t])] if self.s.bots else [*(self.p(n) for n in self.s.of(t, "people")), NEUTRAL]

    def what(self, n):
        """n 번째로 부술 건물(1부터)의 종류."""
        f = self.goals[n - 1][1]
        return (self.fronts[f] if f else self.d["break"]["core"])["unit"]

    def stands(self, n):
        """n 번째 건물이 서 있다는 조건. 주인이 될 수 있는 자리마다 하나씩이고, 하나라도 맞으면 서 있다."""
        return [self.bring(self.what(n), f"aim {n}", "At least", 1, o) for o in self.owners(self.goals[n - 1][0])]

    def fallen(self, n):
        """n 번째 건물이 없다는 조건들. 모두 맞아야 한다."""
        return [self.bring(self.what(n), f"aim {n}", "At most", 0, o) for o in self.owners(self.goals[n - 1][0])]

    def march(self, to, how="attack", where="field"):
        out = [f'Order("{ME}", "Men", "{where}", "{to}", {how})']
        return out + ([f'Order("{ME}", "{u}", "{where}", "{to}", move)' for u in self.helpers()] if how == "attack" else [])

    # ---------------------------------------------------------------- 조립
    def text(self):
        self.clock()
        self.keeping()
        self.opening()
        self.presence()
        self.alive()
        self.drafting()
        self.pads()
        self.helping()
        self.stage()
        self.halls()
        self.levels()
        self.money()
        if self.bots:
            self.brain()
        self.breaking()
        self.extras()
        self.ending()
        # 여기 트리거에는 Wait 가 없어 사람에게 걸어도 된다. 컴퓨터가 없으면 누가 나가도 돌게 모두에게 건다
        who = self.p(self.s.bots[-1]) if self.s.bots else '", "'.join(self.all)
        return scmap.TRIGGER_SEP.join(self.out + scmap.hyper_triggers(who, 3))

    def clock(self):
        """자리마다 자기 박자를 센다. 모두 처음부터 함께 세니 같은 바퀴에 울린다."""
        self.add(self.all, [], [f'Set Switch("Switch {BEAT_SW}", clear)', self.put("clock", "Add", 1)])
        self.add(self.all, [self.at("clock", "At least", self.tick)], [f'Set Switch("Switch {BEAT_SW}", set)', self.put("clock", "Set To", 0)])

    def keeping(self):
        """컴퓨터가 없는 맵: 중립에 놓인 우리 건물을 받는다. 주인이 나가 중립이 된 것도 다음 사람이 받는다."""
        d, s = self.d, self.s
        if s.bots:
            return
        gear = land.gear(d)
        for t in range(len(d["teams"])):
            mates = [self.p(n) for n in s.of(t, "people")]
            mine = [(self.what(n), f"aim {n}") for n, g in enumerate(self.goals, 1) if g[0] == t] + [(u, name) for k, name, u, *_ in gear if k == t]
            self.add(mates, [], [f'Give Units to Player("{NEUTRAL}", "{ME}", "{u}", All, "{where}")' for u, where in mine] + [f'Set Switch("Switch {CAME + t}", set)'], beat=True)
            for i in range(len(land.eyes(d, self.lobby))):                        # 숨는 견본을 비추는 디텍터. 팀에 하나만 있고, 끌고 나가지 못한다
                none = [self.bring(eye(d), f"eye {i + 1}", "At most", 0, m) for m in mates]
                self.add(mates, none, [f'Give Units to Player("{NEUTRAL}", "{ME}", "{eye(d)}", 1, "eye {i + 1}")'], beat=True)
                self.add(mates, [self.bring(eye(d), f"eye {i + 1}", "At least", 1)], [f'Move Unit("{ME}", "{eye(d)}", All, "eye {i + 1}", "eye {i + 1}")'], beat=True)

    def opening(self):
        d, s = self.d, self.s
        everyone = s.people + s.bots
        for n in everyone:
            t, me = s.team[n], self.p(n)
            mates = [q for q in everyone if q != n and s.team[q] == t]
            self.add(me, [], [f'Set Alliance Status("{self.p(q)}", {"Ally" if s.team[q] == t else "Enemy"})' for q in everyone if q != n]
                     + [f'Run AI Script("+Vi{q - 1}")' for q in mates], keep=False)
            first = [self.put("count", "Set To", d["start"]["count"] + (self.foe["extra"] if n in s.bots else 0)), f'Set Score("{ME}", Set To, 1, Custom)']
            if d.get("gas"):
                first.append(self.ore("Set To", d["gas"]["start"]))
            self.add(me, [], first, keep=False)
            if n in s.people:
                many = len(d["styles"]) > 1
                fill = {"core": self.names[d["break"]["core"]["unit"]], "need": self.need, "fronts": ", ".join(self.names[f["unit"]] for f in self.fronts.values())}
                self.add(me, [], [f'Set Mission Objectives("{esc(self.t["goal"].format(**fill))}")', self.say("start", team=d["teams"][t]["name"])]
                         + ([f'Create Unit("{ME}", "{d["crew"]["drafter"]}", 1, "style home")', 'Center View("style home")', self.menu("pick_style", self.lobby.styles, [(x["name"], x["note"]) for x in d["styles"]])] if many
                            else [self.put("style", "Set To", 1), self.put("dead", "Set To", beats(respawn(d))), *self.helper(d["styles"][0])]), keep=False)
        for i, x in enumerate(d["styles"], 1):
            if len(d["styles"]) > 1:
                self.add(self.people, [self.bring(d["crew"]["drafter"], f"style {i}", "At least", 1)],
                         [f'Remove Unit At Location("{ME}", "{d["crew"]["drafter"]}", All, "style {i}")', self.put("style", "Set To", i),
                          self.put("dead", "Set To", beats(respawn(d))), *self.helper(x), self.say("styled", name=x["name"], note=x["note"])])
        self.add([self.p(n) for n in everyone], [], [f'Leader Board Points("{esc(self.t["board"])}", Custom)', "Leaderboard Computer Players(enabled)"], keep=False)
        if d.get("late"):
            self.add(self.people, [f"Elapsed Time(At least, {round(d['late']['minutes'] * 60 / .672)})"], [self.say("late", seconds=d["late"]["respawn"])], keep=False)
        for i, line in enumerate(self.t["tips"], 1):
            self.add(self.people, [f"Elapsed Time(At least, {i * 75})"], [f'Display Text Message(Always Display, "{esc(line)}")'], keep=False)

    def presence(self):
        """사람마다 '여기 있다' 를 컴퓨터 칸에 적고, 컴퓨터는 맡을 자리를 센다."""
        s = self.s
        if not self.bots:
            return
        for b in s.bots:
            bot = self.p(b)
            for j, n in enumerate(s.cover[b], 1):
                self.add(self.p(n), [], [self.put(f"here{j}", "Set To", 8, bot)], beat=True)
        most = max(len(c) for c in s.cover.values())
        for j in range(1, most + 1):
            self.add([self.p(b) for b in s.bots if len(s.cover[b]) >= j], [self.at(f"here{j}", "At least", 1)], [self.put(f"here{j}", "Subtract", 1)], beat=True)
        self.add(self.bots, [], [self.put("empty", "Set To", self.base)], beat=True)
        for b in s.bots:
            for j, n in enumerate(s.cover[b], 1):
                self.add(self.p(b), [self.is_(f"here{j}", 0), "Elapsed Time(At least, 4)"], [self.put("empty", "Add", 1)], beat=True)
                self.add([self.p(q) for q in s.of(s.team[b], "people") if q != n], [self.is_(f"here{j}", 0, self.p(b)), "Elapsed Time(At least, 8)"], [self.say("seat", seat=n)], keep=False)
        if self.d.get("humans_scale"):
            for n in s.people:
                others = [(b, j) for b in s.bots for j, q in enumerate(s.cover[b], 1) if q != n]
                self.add(self.p(n), [self.is_(f"here{j}", 0, self.p(b)) for b, j in others] + ["Elapsed Time(At least, 5)"], [self.put("count", "Add", 1)], keep=False)

    def alive(self):
        """싸울 수 있는 유닛이 싸움터에 남았나. 보조 유닛만 남았으면 치운다."""
        both = self.people + self.bots
        self.add(both, [], [self.put("alive", "Set To", 0)], beat=True)
        for u in self.fighters():
            self.add(both, [self.bring(u, "field", "At least", 1)], [self.put("alive", "Set To", 1)], beat=True)
        left = [self.is_("alive", 0), self.bring("Men", "field", "At least", 1)]
        swept = [f'Kill Unit At Location("{ME}", "Men", All, "field")']
        self.add(self.bots, left, swept, beat=True)
        # 원본처럼 시민이 남아 있으면 안 치운다. 부대를 짜는 동안 먼저 부른 지원 유닛이 죽지 않는다
        self.add(self.people, [*left, self.is_("owe", 0), f'Command("{ME}", "{self.d["crew"]["drafter"]}", At most, 0)', self.bring("Men", "stage", "At most", 0)], swept, beat=True)

    def phases(self, ready, more):
        """[(조건들, 다시 짜기까지 박자)]. late 를 적었으면 후반이 하나 더 있다. Elapsed Time 의 1 은 0.672초다."""
        late = self.d.get("late")
        if not late:
            return [([], ready)]
        at = round(late["minutes"] * 60 / .672)
        return [([f"Elapsed Time(At most, {at - 1})"], ready), ([f"Elapsed Time(At least, {at})"], beats(late["respawn"] + more))]

    def drafting(self):
        d, drafter = self.d, self.d["crew"]["drafter"]
        ready, top = beats(respawn(d)), d["start"]["max"]                       # 0초면 전멸한 것을 본 그 박자에 바로 시민이 나온다
        self.add(self.people, [self.is_("alive", 1)], [self.put("dead", "Set To", 0)])
        idle = [self.is_("alive", 0), self.is_("owe", 0), self.at("style", "At least", 1), f'Command("{ME}", "{drafter}", At most, 0)', self.bring("Men", "stage", "At most", 0)]
        self.add(self.people, idle, [self.put("dead", "Add", 1)], beat=True)
        for when, ready in self.phases(ready, 0):
            for q in range(1, top + 1):
                self.add(self.people, [*when, self.at("dead", "At least", ready), *idle, self.is_("count", q)],
                         [self.put("dead", "Set To", 0), self.put("owe", "Set To", q), self.put("look", "Set To", 1), self.say("draft", count=q)])
        for h, hall in d["halls"].items():                                      # 싸우느라 못 쓴 표가 있으면 무엇을 고를 수 있는지 다시 알린다
            self.add(self.people, [self.is_("look", 1), self.at("owe", "At least", 1), self.bring(d["crew"]["token"], f"hall {h}", "At least", 1)], [self.choices("left", h, hall=hall["name"]), f'Minimap Ping("hall {h}")'])
        for i, x in enumerate(d["styles"], 1):
            for t, r in enumerate(x["rooms"]):
                here = [self.is_("style", i), self.is_("room", t), self.at("owe", "At least", 1)]
                self.add(self.people, [*here, self.is_("look", 1)], [f'Center View("room {r}")', self.put("look", "Set To", 0)])
                self.add(self.people, here, [f'Create Unit("{ME}", "{drafter}", 1, "room {r}")', self.put("owe", "Subtract", 1)])

    def pads(self):
        """부대 비콘. 시민 하나를 치우고 부대를 만든다. 가스가 모자라면 비콘에 선 채로 두고, 차는 대로 나온다."""
        d, drafter = self.d, self.d["crew"]["drafter"]
        lots = {q: i for i, q in enumerate((q for q in self.squads if "any" in d["squads"][q]), 1)}
        for r, rows in d["rooms"].items():
            for i, q in enumerate(rows, 1):
                sq, pad = d["squads"][q], f"room {r} {i}"
                on, g = self.bring(drafter, pad, "At least", 1), sq["gas"]
                acts = [f'Remove Unit At Location("{ME}", "{drafter}", 1, "{pad}")'] + ([self.ore("Subtract", g)] if g else [])
                acts += [*self.roll(B3), self.put("lot", "Set To", lots[q])] if q in lots else self.make(sq["units"])
                self.add(self.people, [on] + ([f'Accumulate("{ME}", At least, {g}, gas)', self.is_("lot", 0)] if g else [self.is_("lot", 0)]), acts + [self.say("go", name=sq["name"])])
        for q, i in lots.items():
            v = 0
            for w, units in d["squads"][q]["any"]:
                for _ in range(w):
                    self.add(self.people + self.bots, [self.is_("lot", i), *self.bits(B3, v)], [*self.make(units), self.put("lot", "Set To", 0)])
                    v += 1

    def helper(self, style):
        """지원병을 세운다. 부대와 달리 죽지 않고 늘 지원 방에 있다."""
        if not style.get("help"):
            return []
        u = self.d["crew"]["helper"]
        return [f'Create Unit("{ME}", "{u}", 1, "help {style["help"]}")', f'Set Invincibility("{ME}", "{u}", "Anywhere", enabled)']

    def helping(self):
        """지원 방. 싸우는 중에도 지원병을 비콘에 올리면 가스를 내고 유닛이 나온다. 살 때마다 지원병은 제자리로 돌아간다 (원본 zdGd6pTr, jfyrjhRD)."""
        d = self.d
        for h, rows in self.helps.items():
            for i, one in enumerate(rows, 1):
                spot, u, g = f"help {h} {i}", d["crew"]["helper"], one["gas"]
                on = self.bring(u, spot, "At least", 1)
                self.add(self.people, [on, f'Accumulate("{ME}", At least, {g}, gas)'],
                         [f'Move Unit("{ME}", "{u}", 1, "{spot}", "help {h}")', self.ore("Subtract", g), *self.make(one["units"]), self.put("aid", "Set To", 1), self.say("go", name=one["name"])])
        for i, x in enumerate(d["styles"], 1):
            if x.get("help"):
                h = x["help"]
                rows = [(one["name"], one["note"]) for one in self.helps[h]]
                self.add(self.people, [self.is_("style", i), self.is_("alive", 1)], [self.menu("help", self.lobby.helps[h], rows), f'Minimap Ping("help {h}")'], keep=False)

    def stage(self):
        """만든 부대를 싸움터로 옮긴다. 전진기지가 살아 있으면 거기로 나온다."""
        d, s, drafter = self.d, self.s, self.d["crew"]["drafter"]
        ready = self.bring("Men", "stage", "At least", 1)
        move = lambda to: [f'Move Unit("{ME}", "Men", All, "stage", "{to}")', f'Minimap Ping("{to}")']
        goal = {(t, f, i): n for n, (t, f, i, _) in enumerate(self.goals, 1)}
        for n in s.people:
            last = [f'Command("{ME}", "{drafter}", At most, 0)', self.is_("aid", 0)]                # 지원 유닛이 나올 때는 화면을 안 옮긴다
            for stand in self.stands(goal[self.posts[n]]) if n in self.posts else ():
                self.add(self.p(n), [ready, stand, *last], [f'Center View("post {n}")'])
                self.add(self.p(n), [ready, stand], move(f"post {n}"))
            home = f"home {s.team[n] + 1}"
            self.add(self.p(n), [ready, *last], [f'Center View("{home}")'])
            self.add(self.p(n), [ready], move(home))
        if self.helps:
            self.add(self.people, [], [self.put("aid", "Set To", 0)])
        for b in s.bots if self.bots else ():
            for j, n in enumerate(s.cover[b], 1):
                if n in self.posts:
                    self.add(self.p(b), [ready, self.is_(f"here{j}", 0), *self.stands(goal[self.posts[n]])], move(f"post {n}")[:1])
            self.add(self.p(b), [ready], move(f"home {s.team[b] + 1}")[:1])

    # ------------------------------------------------------------- 크기
    def give(self, gives, team, bot=False):
        """받는 것의 ([(값 이름, 이만큼까지면 받는다)], 동작들)."""
        d, when, acts = self.d, [], []
        for k, n in gives.items():
            if k == "count":
                when.append(("count", d["start"]["max"] - n + (self.foe["extra"] if bot else 0)))
                acts.append(self.put("count", "Add", n))
            elif k == "room":
                when.append(("room", self.tiers - 1 - n))
                acts += [self.put("room", "Add", n)] + ([] if bot else [self.say("room")])
            elif k == "gas":
                when.append(("tank", len(d["gas"]["steps"]) - 1 - n))
                acts.append(self.put("tank", "Add", n))
            elif k == "ore" and not bot:
                who = [f"\x04{self.names[u]}\x02: " + ", ".join(dict.fromkeys(self.names[x] for x in users)) for u, users in lab_users(d).items()]                         # 공방은 방과 멀 수 있다. money 가 화면을 옮겨 준다
                acts += [self.ore("Add", n, "ore"), f'Display Text Message(Always Display, "{esc(chr(10).join([self.t["ore"], *who]))}")', self.put("shop", "Set To", 1)]
            elif k == "heal":
                core = next(k for k, g in enumerate(self.goals, 1) if g[0] == team and not g[1])
                acts += [f'Modify Unit Hit Points("{o}", "{d["break"]["core"]["unit"]}", {n}, 0, "aim {core}")' for o in self.owners(team)]
            elif k == "units":
                acts += self.make(n)
        return when, acts

    def halls(self):
        d, token, s = self.d, self.d["crew"]["token"], self.s
        for h, hall in d["halls"].items():
            useful = []
            for i, pad in enumerate(hall["pads"], 1):
                spot, g = f"hall {h} {i}", pad["gives"]
                on = self.bring(token, spot, "At least", 1)
                for name, top in self.give(g, 0)[0]:           # 끝까지 올린 것이면 표를 방 가운데로 돌려준다
                    self.add(self.people, [on, self.at(name, "At least", top + 1)], [f'Move Unit("{ME}", "{token}", All, "{spot}", "hall {h}")', self.say("full", name=pad["name"])])
                for t in range(len(d["teams"])) if "heal" in g else [None]:
                    who = self.people if t is None else [self.p(n) for n in s.of(t, "people")]
                    when, acts = self.give(g, t)
                    self.add(who, [on, *(self.at(name, "At most", top) for name, top in when)], [f'Remove Unit At Location("{ME}", "{token}", 1, "{spot}")', *acts, self.say("got", name=pad["name"])])
                if self.give({k: v for k, v in g.items() if k != "ore"}, 0, True)[1]:
                    useful.append(pad)
            # 컴퓨터는 표 대신 바로 고른다. 업그레이드 건물의 버튼을 못 누르므로 업그레이드 돈은 안 고른다
            if useful and self.bots:
                self.add(self.bots, [self.at(f"gain {h}", "At least", 1), self.is_("lot", 0)], [*self.roll(B3), self.put("lot", "Set To", 99), self.put(f"gain {h}", "Subtract", 1)], beat=True)
                for v in range(8):
                    g = useful[v % len(useful)]["gives"]
                    for t in range(len(d["teams"])) if "heal" in g else [None]:
                        who = self.bots if t is None else [self.p(n) for n in s.of(t, "bots")]
                        when, acts = self.give(g, t, True)
                        self.add(who, [self.is_("lot", 99), *self.bits(B3, v), *(self.at(name, "At most", top) for name, top in when)], [*acts, self.put("lot", "Set To", 0)])
                self.add(self.bots, [self.is_("lot", 99)], [self.put("lot", "Set To", 0)])

    def levels(self):
        d, token, s, first = self.d, self.d["crew"]["token"], self.s, 0
        for lv in d["levels"]:
            here = [self.at("level", "At least", first), self.at("level", "At most", first + lv["times"] - 1)]
            first += lv["times"]
            up = [self.put("level", "Add", 1), f'Set Score("{ME}", Add, 1, Custom)']
            g = lv.get("gives") or {}
            for t in range(len(d["teams"])) if "heal" in g else [None]:
                who = self.people if t is None else [self.p(n) for n in s.of(t, "people")]
                _, acts = self.give(g, t)
                self.add(who, [*here, f'Score("{ME}", Kills and razings, At least, {lv["points"]})'],
                         [f'Set Score("{ME}", Subtract, {lv["points"]}, Kills and razings)', *up, *acts]
                         + [x for h in lv["halls"] for x in (f'Create Unit("{ME}", "{token}", 1, "hall {h}")', f'Minimap Ping("hall {h}")')]
                         + [self.choices("level", h, hall=d["halls"][h]["name"]) for h in lv["halls"]], beat=True)
                bots = self.bots if t is None or not self.bots else [self.p(n) for n in s.of(t, "bots")]
                _, acts = self.give(g, t, True)
                for k in range(1, self.most + 1):          # 자리 k 개 몫을 싸우니 점수도 k 배를 모아야 오른다
                    self.add(bots, [*here, self.is_("empty", k), f'Score("{ME}", Kills and razings, At least, {lv["points"] * k})'],
                             [f'Set Score("{ME}", Subtract, {lv["points"] * k}, Kills and razings)', *up, *acts] + [self.put(f"gain {h}", "Add", 1) for h in lv["halls"]], beat=True)
        top, extra = d["start"]["max"], self.foe["extra"]
        self.add(self.people, [self.at("count", "At least", top + 1)], [self.put("count", "Set To", top)])
        self.add(self.bots, [self.at("count", "At least", top + extra + 1)], [self.put("count", "Set To", top + extra)])
        self.add(self.people + self.bots, [self.at("room", "At least", self.tiers)], [self.put("room", "Set To", self.tiers - 1)])

    def money(self):
        if "Zerg Hive" in labs(self.d):                                          # 요구 건물로 세운 하이브에서 나오는 라바를 치운다
            self.add(self.people, [f'Command("{ME}", "Zerg Larva", At least, 1)'], [f'Remove Unit("{ME}", "Zerg Larva")'])
        if self.lobby.yard:
            for n in self.s.people:
                self.add(self.p(n), [self.is_("shop", 1)], [f'Center View("yard {n}")', f'Minimap Ping("yard {n}")', self.put("shop", "Set To", 0)])
        gas = self.d.get("gas")
        if not gas:
            return
        every = beats(gas["seconds"])
        both = self.people + self.bots
        self.add(both, [], [self.put("drip", "Add", 1)], beat=True)
        for i, (n, cap) in enumerate(gas["steps"]):
            self.add(self.people, [self.at("drip", "At least", every), self.is_("tank", i), f'Accumulate("{ME}", At most, {cap - 1}, gas)'], [self.ore("Add", n)], beat=True)
            for k in range(1, self.most + 1):
                self.add(self.bots, [self.at("drip", "At least", every), self.is_("tank", i), self.is_("empty", k), f'Accumulate("{ME}", At most, {cap * k - 1}, gas)'], [self.ore("Add", n * k)], beat=True)
        self.add(both, [self.at("drip", "At least", every)], [self.put("drip", "Set To", 0)], beat=True)

    # ------------------------------------------------------------- 컴퓨터
    def brain(self):
        d, c, s, bots = self.d, self.foe, self.s, self.bots
        mode = lambda n: self.is_("mode", n)
        go = lambda n: [self.put("mode", "Set To", n), self.put("t", "Set To", 0), self.put("think", "Set To", 99)]
        self.add(bots, [], [self.put("t", "Add", 1), self.put("think", "Add", 1)], beat=True)
        # 부대가 다 죽었다
        self.add(bots, [self.at("mode", "At least", GATHER), self.at("mode", "At most", HOLD), self.is_("alive", 0), self.bring("Men", "stage", "At most", 0)], go(IDLE), beat=True)
        # 여러 자리를 맡으면 몇 기만 남아도 다시 짠다. 사람도 셋이면 먼저 죽은 사람부터 다시 짜기 때문이다
        for k in range(2, self.most + 1) if c["regroup"] else ():
            self.add(bots, [self.at("mode", "At least", MARCH), self.at("mode", "At most", HOLD), self.is_("empty", k), self.bring("Men", "field", "At most", c["regroup"] * k + bool(c.get("scout")))], go(IDLE), beat=True)
        self.add(bots, [mode(IDLE), self.is_("empty", 0)], [self.put("t", "Set To", 0)], beat=True)
        wait = beats(respawn(d) + c["delay"])
        for when, ready in self.phases(wait, c["delay"]):
            for k in range(1, self.most + 1):
                self.add(bots, [*when, mode(IDLE), self.is_("empty", k), self.at("t", "At least", ready)], [*go(DRAFT), self.put("refill", "Set To", k), self.put("held", "Set To", 0),
                         *(self.put(v, "Set To", 0) for v in ("air", "small", "big", "cat"))], beat=True)
        self.scouting(mode)
        # 자리마다 물량만큼 고른다
        for q in range(1, d["start"]["max"] + c["extra"] + 1):
            self.add(bots, [mode(DRAFT), self.is_("owe", 0), self.at("refill", "At least", 1), self.is_("count", q)], [self.put("owe", "Set To", q), self.put("refill", "Subtract", 1)], beat=True)
        for t, pool in enumerate(self.pool_ai):
            free = [q for q in pool if not d["squads"][q]["gas"]]
            for v in range(8) if len(free) < len(pool) else ():
                self.add(bots, [self.is_("lot", 97), self.is_("room", t), *self.bits(B3, v)], [self.put("pick", "Set To", self.squads.index(free[v % len(free)]) + 1), self.put("lot", "Set To", 0)])
        self.add(bots, [mode(DRAFT), self.at("owe", "At least", 1), self.is_("lot", 0)], [*self.roll(B3), self.put("lot", "Set To", 98)])       # 한 바퀴에 부대 하나
        for t, rows in enumerate(self.tables):
            for cat, row in enumerate(rows):
                for v, q in enumerate(row):
                    self.add(bots, [self.is_("lot", 98), self.is_("room", t), self.is_("cat", cat), *self.bits(B3, v)], [self.put("pick", "Set To", self.squads.index(q) + 1), self.put("lot", "Set To", 0)])
        scout = self.make({c["scout"]: 1}) if c.get("scout") else []
        lots = {q: i for i, q in enumerate((q for q in self.squads if "any" in d["squads"][q]), 1)}
        for q in dict.fromkeys(x for t in self.pool_ai for x in t):
            sq = d["squads"][q]
            body = [*self.roll(B3), self.put("lot", "Set To", lots[q])] if q in lots else self.make(sq["units"])
            self.add(bots, [self.is_("pick", self.squads.index(q) + 1)] + ([f'Accumulate("{ME}", At least, {sq["gas"]}, gas)'] if sq["gas"] else []),
                     [self.put("pick", "Set To", 0), self.put("owe", "Subtract", 1), *([self.ore("Subtract", sq["gas"])] if sq["gas"] else []), *body])
        # 가스가 모자라면 공짜 부대로 채운다. 같은 표에서 다시 뽑게 두면 가스가 찰 때까지 온 부대가 본진에 서 있다
        self.add(bots, [self.at("pick", "At least", 1)], [self.put("pick", "Set To", 0), *self.roll(B3), self.put("lot", "Set To", 97)])
        self.add(bots, [mode(DRAFT), self.is_("owe", 0), self.is_("refill", 0), self.is_("lot", 0)], [*go(GATHER), *scout], beat=True)
        for m in d.get("merges") or []:
            self.add(bots, [mode(GATHER), self.bring(m["from"], "field", "At least", m["count"])], [f'Remove Unit At Location("{ME}", "{m["from"]}", {m["count"]}, "field")', *self.make({m["to"]: 1})], beat=True)
        # 어디를 칠지 고른다
        choose = [mode(GATHER), self.at("t", "At least", beats(c["gather"]))]
        self.add(bots, choose, [*self.roll(B3), *self.roll(B2), self.put("aim", "Set To", 0)], beat=True)
        for b in s.bots:
            foes = [t for t in range(len(d["teams"])) if t != s.team[b]]
            for v in range(4 if len(foes) > 1 else 1):
                if v >= len(foes):
                    continue
                t = foes[v]
                pick = [*choose, self.is_("aim", 0), *(self.bits(B2, v) if len(foes) > 1 else []), f'Switch("Switch {OUT + t}", not set)']
                mine = [n for n, g in enumerate(self.goals, 1) if g[0] == t]
                core = mine[-1]
                opened = [self.at(f"broken{t}", "At least", self.need)] if self.need else []
                self.add(self.p(b), [*pick, *opened], [self.put("aim", "Set To", core)], beat=True)
                fronts = mine[:-1]
                for w in range(8 if fronts else 0):
                    n = fronts[w % len(fronts)]
                    self.add(self.p(b), [*pick, *self.bits(B3, w), *self.stands(n)], [self.put("aim", "Set To", n)], beat=True)
        lanes = len(d["land"]["lanes"])
        self.add(bots, [*choose, self.at("aim", "At least", 1)], [*go(MARCH), *self.roll(B2), self.put("lane", "Set To", 0)], beat=True)
        for v in range(4):
            self.add(bots, [mode(MARCH), self.is_("lane", 0), *self.bits(B2, v)], [self.put("lane", "Set To", v % lanes + 1)])
        # 우리 건물이 맞고 있으면 막으러 간다
        for n, (t, _, _, _) in enumerate(self.goals, 1):
            mates = [self.p(b) for b in s.of(t, "bots")]
            for m in (GATHER, MARCH, HIT):                                       # 치는 중에는 두 배가 몰려왔을 때만 돌아온다
                for k in range(1, self.most + 1):                                # 맡은 자리가 많으면 큰 부대라, 몇 기 온 것에 다 돌아가지 않는다
                    self.add(mates, [mode(m), self.is_("empty", k), self.bring("Men", f"zone {n}", "At least", c["defend"] * k * (2 if m == HIT else 1), "Foes"), *self.stands(n),
                                     *([self.is_("held", 0)] if m == HIT else [])], [*go(GUARD), self.put("guard", "Set To", n), *([self.put("held", "Set To", 1)] if m == HIT else [])], beat=True)
            done = [*go(GATHER), self.put("t", "Set To", beats(c["gather"]) // 2)]
            self.add(mates, [mode(GUARD), self.is_("guard", n), self.bring("Men", f"zone {n}", "At most", 0, "Foes")], done, beat=True)
            foes = [self.p(b) for b in s.bots if s.team[b] != t]
            for a, b, k in ((a * k, b * k, k) for a, b in c["retreat"] for k in range(1, self.most + 1)):
                for x in foes:
                    self.add(x, [mode(HIT), self.is_("held", 0), self.is_("aim", n), self.is_("empty", k), self.bring("Men", f"zone {n}", "At least", 1), self.bring("Men", "field", "At most", a),
                                 self.bring("Men", f"zone {n}", "At least", b, "Foes")], [*go(HOLD), self.put("held", "Set To", 1), *self.march(f"home {s.team[int(x.split()[1])] + 1}", "move")], beat=True)
        self.add(bots, [mode(GUARD), self.at("t", "At least", 60)], go(GATHER), beat=True)
        self.add(bots, [mode(HOLD), self.at("t", "At least", beats(c["hold"]))], [*go(GATHER), self.put("t", "Set To", beats(c["gather"]))], beat=True)
        # 갈림길을 지나면 건물로 간다
        for i in range(1, lanes + 1):
            self.add(bots, [mode(MARCH), self.is_("lane", i), self.bring("Men", f"lane {i}", "At least", 1)], go(HIT), beat=True)
        self.add(bots, [mode(MARCH), self.at("t", "At least", 50)], go(HIT), beat=True)
        again = [*go(GATHER), self.put("t", "Set To", beats(c["gather"]))]
        for n in range(1, len(self.goals) + 1):
            self.add(bots, [mode(HIT), self.is_("aim", n), *self.fallen(n)], again, beat=True)
        # 명령
        think = self.at("think", "At least", beats(c["think"]))
        for i in range(1, lanes + 1):
            self.add(bots, [think, mode(MARCH), self.is_("lane", i)], self.march(f"lane {i}"), beat=True)
        for n in range(1, len(self.goals) + 1):
            self.add(bots, [think, mode(HIT), self.is_("aim", n)], self.march(f"aim {n}"), beat=True)
            self.add([self.p(b) for b in s.of(self.goals[n - 1][0], "bots")], [think, mode(GUARD), self.is_("guard", n)], self.march(f"aim {n}"), beat=True)
        for t in range(len(d["teams"])):
            self.add([self.p(b) for b in s.of(t, "bots")], [think, mode(HOLD), self.at("t", "At least", 16)], self.march(f"home {t + 1}"), beat=True)
        self.add(bots, [think], [self.put("think", "Set To", 0)], beat=True)

    def scouting(self, mode):
        """상대가 공중인지, 작은 떼인지, 큰 유닛인지 본다. 인구로 견준다."""
        s, first = stats(), [mode(DRAFT), self.is_("t", 0), self.is_("cat", 0)]
        for u in self.fighters():
            row = s[u]
            size = max(.5, row["supply"] / 2)
            kind = "air" if row["flyer"] else "small" if row["size"] == 1 else "big" if row["size"] == 3 else None
            if kind:
                for want, more in ((4, 4), (10, 6)):
                    self.add(self.bots, [*first, f'Command("Foes", "{u}", At least, {math.ceil(want / size)})'], [self.put(kind, "Add", more)], beat=True)
        for i, (kind, n) in enumerate((("air", 6), ("small", 8), ("big", 8)), 1):
            self.add(self.bots, [*first, self.at(kind, "At least", n)], [self.put("cat", "Set To", i)], beat=True)

    # ------------------------------------------------------------- 부수기
    def breaking(self):
        d, s = self.d, self.s
        core = d["break"]["core"]["unit"]
        for n, (t, f, _, _) in enumerate(self.goals, 1):
            if not f:
                continue
            spec, gone = self.fronts[f], [*self.fallen(n), "Elapsed Time(At least, 6)"]
            self.add(self.people, gone, [self.say("front", team=d["teams"][t]["name"], name=self.names[spec["unit"]]), f'Minimap Ping("aim {n}")'], keep=False)
            foes = [q for q in s.people if s.team[q] != t]
            late = spec["points_to"] == "there"                                  # 부서진 그 바퀴에 거기 있던 사람만. 뒤늦게 온 사람은 못 받는다
            there = [f'Switch("Switch {GONE + n}", not set)' if s.bots else self.is_(f"past{n}", 0), self.bring("Men", f"zone {n}", "At least", 1)] if late else []
            bonus = lambda k: [f'Set Score("{ME}", Add, {spec["points"] * k}, Kills and razings)']
            if spec["points"]:
                self.add([self.p(q) for q in foes], gone + there, bonus(1) + [self.say("points", points=spec["points"])], keep=False)
                for k in range(1, self.most + 1):
                    self.add([self.p(b) for b in s.bots if s.team[b] != t], gone + there + [self.is_("empty", k)], bonus(k), keep=False)
            # 몇 채 부서졌는지는 자리마다 스스로 센다. 누가 나가도 남은 자리의 셈이 그대로다
            self.add(self.all, gone, [self.put(f"broken{t}", "Add", 1), *([self.put(f"past{n}", "Set To", 1)] if late and not s.bots else [])], keep=False)
            if late and s.bots:                                                   # 맨 뒤 컴퓨터가 한 바퀴의 끝에 적는다
                self.add(self.p(s.bots[-1]), gone, [f'Set Switch("Switch {GONE + n}", set)'], keep=False)
        for t in range(len(d["teams"])) if self.need else ():
            open_ = [self.at(f"broken{t}", "At least", self.need)]
            at = next(k for k, g in enumerate(self.goals, 1) if g[0] == t and not g[1])
            self.add(self.all, open_, [f'Set Invincibility("{o}", "{core}", "aim {at}", disabled)' for o in self.owners(t)], keep=False)
            self.add(self.people, open_, [self.say("unlocked", team=d["teams"][t]["name"], core=self.names[core])], keep=False)

    def extras(self):
        d, s = self.d, self.s
        for t in range(len(d["teams"])):
            mates = [self.p(n) for n in s.of(t, "people")]
            self.add(mates, [self.bring("Men", f"scrap {t + 1}", "At least", 1)], [f'Kill Unit At Location("{ME}", "Men", All, "scrap {t + 1}")', self.say("scrapped")])
            for m in d.get("merges") or []:
                self.add(mates, [self.bring(m["from"], f"altar {t + 1}", "At least", m["count"])],
                         [f'Remove Unit At Location("{ME}", "{m["from"]}", {m["count"]}, "altar {t + 1}")', *self.make({m["to"]: 1}, f"altar {t + 1}"), self.say("merged", name=self.names[m["to"]])])
        for b in d.get("bounty") or []:
            self.add(self.people, [f'Kill("{ME}", "{b["unit"]}", At least, 1)'],
                     [f'Set Score("{ME}", Add, {b["points"]}, Kills and razings)', self.say("bounty", name=self.names[b["unit"]], points=b["points"])], keep=False)

    # ------------------------------------------------------------- 끝
    def ending(self):
        """진 팀을 가리고, 마지막에 남은 팀 모두에게 한 바퀴에 Victory 를 준다. 진 팀과 이긴 팀은 스위치라 누가 나가도 남는다."""
        d, s, n = self.d, self.s, len(self.d["teams"])
        flag = lambda base, t, on=True: f'Switch("Switch {base + t}", {"set" if on else "not set"})'
        none = [flag(WIN, t, False) for t in range(n)]
        cores = {g[0]: i for i, g in enumerate(self.goals, 1) if not g[1]}
        if not s.bots:
            for t in range(n):                                                     # 팀이 모두 나가면 건물이 중립으로 남는다. 원본처럼 그 팀이 진다
                mine = self.bring(d["break"]["core"]["unit"], f"aim {cores[t]}", "At least", 1, NEUTRAL)
                self.add(self.all, [flag(CAME, t), mine], [self.put(f"left{t}", "Add", 1)], beat=True)
                self.add(self.all, [mine.replace("At least, 1", "At most, 0")], [self.put(f"left{t}", "Set To", 0)], beat=True)
                self.add(self.all, [*none, flag(OUT, t, False), self.at(f"left{t}", "At least", 6)], [f'Set Switch("Switch {OUT + t}", set)'])
                self.add([self.p(q) for q in s.people if s.team[q] != t], ["Elapsed Time(At least, 8)", flag(CAME, t, False)], [self.say("alone", team=d["teams"][t]["name"])], keep=False)
        if not s.bots and n > 2:                                                   # 두 팀만 왔으면 둘이 겨룬다. 아무도 안 온 팀은 처음부터 없는 것으로 친다
            for t in range(n):
                for a in range(n):
                    for b in range(a + 1, n):
                        if t not in (a, b):
                            self.add(self.all, [*none, flag(OUT, t, False), flag(CAME, t, False), flag(CAME, a), flag(CAME, b), "Elapsed Time(At least, 8)"], [f'Set Switch("Switch {OUT + t}", set)'])
        for t in range(n):
            self.add(self.all, [*none, flag(OUT, t, False), *self.fallen(cores[t]), "Elapsed Time(At least, 6)"], [f'Set Switch("Switch {OUT + t}", set)'])
            for w in range(n):
                self.add(self.all, [*none, flag(OUT, w, False), *(flag(OUT, x) for x in range(n) if x != w)], [f'Set Switch("Switch {WIN + w}", set)'])
        for t in range(n):
            self.add(self.people, [flag(OUT, t)], [self.say("out", team=d["teams"][t]["name"]), f'Minimap Ping("aim {cores[t]}")'], keep=False)
            if self.bots:
                self.add([self.p(b) for b in s.of(t, "bots")], [flag(OUT, t)], [f'Kill Unit("{ME}", "Men")', self.put("mode", "Set To", DEAD), self.put("owe", "Set To", 0)])
            mates = [self.p(q) for q in s.of(t, "people")]
            self.add(mates, [flag(OUT, t)], [self.say("lose"), f'Center View("aim {cores[t]}")'], keep=False)
            self.add(mates, [flag(OUT, t)], [self.put("bye", "Add", 1)], beat=True)
            self.add(mates, [flag(WIN, t)], [self.say("win")], keep=False)
            self.add(mates, [flag(WIN, t)], [self.put("end", "Add", 1)], beat=True)
        self.add(self.people, [self.at("end", "At least", 10)], ["Victory()"], keep=False)
        self.add(self.people, [self.at("bye", "At least", 16)], ["Defeat()"], keep=False)


def briefing(d):
    t, body = d["text"], []
    fronts = d["break"].get("fronts") or {}
    goal = esc(t["goal"].format(core=d["names"][d["break"]["core"]["unit"]], need=d["break"].get("need", 0), fronts=", ".join(d["names"][f["unit"]] for f in fronts.values())))
    face = next(u for sq in d["squads"].values() for _, m in mixes(sq) for u in m if fights(u) and stats()[u]["organic"] or u) if d["squads"] else None
    for i, line in enumerate(t["briefing"]):
        ms = 3000 + 90 * len(line)
        body.append((f'\tShow Portrait("{face}", 0);\n' if i == 0 and face else "") + f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 400});\n')
    return scmap.TRIGGER_SEP.join([f'Briefing("All players"){{\n\tMission Objectives("{goal}");\n}}', 'Briefing("All players"){\n' + "".join(body) + "}"])
