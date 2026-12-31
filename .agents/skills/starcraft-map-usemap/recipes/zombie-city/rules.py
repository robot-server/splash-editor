"""한 판의 규칙을 트리거 글로 옮긴다.

흐름: 구역마다 부대가 stop 으로 간다(MOVE) → trip 을 밟으면 떼가 나온다(FIGHT) → 할 일을 끝내면 정리하고(DONE) 다음 구역.
사람은 죽으면 좀비가 되어 적이 된다. 아군 병사를 정한 수만큼 물면 돌아오고, 못 돌아와도 구역이 끝나면 다시 산다.

한 바퀴(약 0.084초, 2프레임)는 P1 → P8 차례로 돈다. 단계는 P8 의 맨 끝에서만 넘어가므로 어느 트리거든 단계 값을
꼭 한 바퀴씩 본다. 기다림(Wait)은 P6 의 하이퍼 트리거에만 있고, 나머지는 모두 바퀴 수를 센다.
"""
from __future__ import annotations

SEP = "\n\n//-----------------------------------------------------------------//\n\n"
ME, PROPS, ARMY, HORDE = "Current Player", "Player 6", "Player 7", "Player 8"
CLOCK = 8                                    # 화면 시계 1초는 8바퀴
TICK = 2 / 23.81                             # 한 바퀴의 실제 초
INTRO, MOVE, FIGHT, DONE, WON, LOST = range(1, 7)
INTRO_T, DONE_T, END_T, PULSE = 90, 56, 70, 96
HUMAN, RISEN, OUT = 0, 1, 2

# 값을 담는 칸. 이 맵에 나올 수 없는 건물의 죽은 수라 저절로 바뀌지 않는다.
VARS = {"phase": "Protoss Temple", "stage": "Psi Disrupter", "beat": "Power Generator", "go": "Overmind Cocoon", "alive": "Stasis Cell/Prison",
        "pulse": "Zerg Overmind", "crush": "Zerg Defiler Mound", "tripped": "Zerg Queen's Nest", "found": "Zerg Evolution Chamber",
        "why": "Warp Gate", "way": "Protoss Observatory", "past": "Protoss Gateway", "party": "Protoss Fleet Beacon", "news": "Protoss Forge", "prey": "Protoss Stargate", "aimed": "Protoss Arbiter Tribunal"}
MINE = {"state": "Protoss Temple", "turns": "Psi Disrupter", "rot": "Power Generator", "lost": "Overmind Cocoon",
        "skill0": "Stasis Cell/Prison", "skill1": "Zerg Overmind", "skill2": "Zerg Defiler Mound", "skill3": "Zerg Queen's Nest"}
MARKS = {"find": "Terran Beacon", "fork": "Zerg Beacon"}     # 이름은 종류마다 하나라 쓰임마다 다른 비콘을 쓴다
BLAST = "Terran Science Vessel"              # 만들자마자 죽여 폭발만 보여 준다
SOUNDS = {"start": "Transmission", "ambush": "ZRescue", "done": "TRescue", "turned": "ZOvTra01", "returned": "PRescue", "found": "Button",
          "lose": "YouLose", "win": "YouWin"}


def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(body) > 64 or len(conditions) > 16:
        raise ValueError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개입니다. 16개, 64개까지입니다")
    return ("Trigger(" + ",".join(f'"{o}"' for o in owners) + "){\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def ticks(seconds) -> int:
    return round(seconds * CLOCK)


def need(section, people) -> int:
    alone, many = section["need"]
    return int(alone if people < 2 else many)


def last_wave(section) -> int:
    return max((ticks(w[0]) for w in section["waves"]), default=0)


def limit(section) -> int:
    """march 에서 못 찾은 적이 남아도 넘어가는 때. 마지막 떼가 나온 뒤 시계 100초."""
    return last_wave(section) + ticks(100)


class Rules:
    def __init__(self, d, say):
        self.d, self.say, self.u = d, say, d["units"]
        self.people = [f"Player {i}" for i in range(1, d["players"] + 1)]
        self.crowd = [self.people, [PROPS], [ARMY], [HORDE]]
        self.out = {id(k): [] for k in self.crowd}
        self.sounds = {**SOUNDS, **d.get("sounds", {})}

    # --- 짧은 말 ---
    def add(self, who, conds, acts, keep=True):
        self.out[id(who)].append(trig(who, conds, acts, keep))

    def human(self, conds, acts, keep=True):
        self.add(self.crowd[0], conds, acts, keep)

    def each(self, make):
        """사람마다 제 로케이션을 쓰는 트리거. make(번호) 가 (조건, 동작, 되풀이) 를 준다."""
        for i, p in enumerate(self.people, 1):
            conds, acts, keep = make(i)
            self.out[id(self.crowd[0])].append(trig([p], conds, acts, keep))

    def army(self, conds, acts, keep=True):
        self.add(self.crowd[2], conds, acts, keep)

    def horde(self, conds, acts, keep=True):
        self.add(self.crowd[3], conds, acts, keep)

    @staticmethod
    def var(name, how, n):
        return f'Deaths("{HORDE}", "{VARS[name]}", {how}, {n})'

    def is_(self, name, n):
        return self.var(name, "Exactly", n)

    @staticmethod
    def put(name, how, n):
        return f'Set Deaths("{HORDE}", "{VARS[name]}", {how}, {n})'

    def set_(self, name, n):
        return self.put(name, "Set To", n)

    @staticmethod
    def my(name, how, n, who=ME):
        return f'Deaths("{who}", "{MINE[name]}", {how}, {n})'

    @staticmethod
    def my_(name, how, n):
        return f'Set Deaths("{ME}", "{MINE[name]}", {how}, {n})'

    def text(self, key, section=None, **kw):
        return f'Display Text Message(Always Display, "{esc(self.say(key, section, **kw))}")'

    def wav(self, key):
        return f'Play WAV("sound\\\\Misc\\\\{self.sounds[key]}.wav", 0)'

    def at(self, stage, phase):
        return [self.is_("stage", stage), self.is_("phase", phase)]

    @staticmethod
    def boom(where, n=1):
        return [f'Create Unit("{PROPS}", "{BLAST}", {n}, "{where}")', f'Kill Unit("{PROPS}", "{BLAST}")']

    @staticmethod
    def side(human: bool):
        """사람 편인지 좀비 편인지. 좀비가 된 사람은 다른 사람과 부대를 적으로 본다."""
        return [f'Set Alliance Status("Force 1", {"Ally" if human else "Enemy"})', f'Set Alliance Status("{HORDE}", {"Enemy" if human else "Ally"})',
                f'Set Alliance Status("{PROPS}", Ally)']

    # --- 전체 ---
    def build(self, extra: str = "") -> str:
        self.start()
        self.follow()
        self.infection()
        self.vehicle()
        self.skills()
        for n, s in enumerate(self.d["sections"], 1):
            self.section(n, s)
        self.common()
        self.flow()
        out = [t for k in self.crowd for t in self.out[id(k)][:]]
        if extra.strip():                    # 얹은 트리거는 P8 의 단계 넘기기보다 앞에 둔다
            out.append(extra.strip())
        hyper = trig([PROPS], [], ["Wait(0)"] * 63)
        return SEP.join(out + self.end + [hyper] * 3) + "\n"

    def start(self):
        u = self.u
        self.human([], [*self.side(True), f'Set Mission Objectives("{esc(self.say("objectives"))}")', self.text("intro"),
                        "Leaderboard Computer Players(disabled)", f'Leader Board Kills("{esc(self.say("board"))}", "Men")',
                        f'Create Unit("{ME}", "{u["hero"]}", 1, "start")', 'Center View("start")', 'Run AI Script("+Vi6")'], keep=False)
        self.add(self.crowd[1], [], ['Set Alliance Status("Force 1", Ally)', f'Set Alliance Status("{HORDE}", Ally)'], keep=False)
        self.army([], ['Set Alliance Status("Force 1", Ally)', f'Set Alliance Status("{HORDE}", Enemy)']
                  + [f'Run AI Script("+Vi{i}")' for i in range(len(self.people))], keep=False)
        self.horde([], ['Set Alliance Status("Force 1", Enemy)', f'Set Alliance Status("{PROPS}", Ally)', self.set_("phase", INTRO),
                        self.set_("beat", 0)], keep=False)

    def follow(self):
        """사람과 대장을 따라다니는 자리. 유닛이 없을 때는 옮기지 않는다. 옮기면 맵 한가운데로 튄다."""
        self.each(lambda i: ([f'Command("{ME}", "Men", At least, 1)'],
                             [f'Move Location("{ME}", "Men", "Anywhere", "{k}{i}")' for k in ("me", "near")], True))
        # 사람 유닛이 아무 까닭으로든 사라지면 다음 구역에서 다시 살린다. 나올 자리가 막혀 유닛이 안 만들어진 때를 위한 것이다
        alive = [self.my("state", "At most", RISEN), self.var("phase", "At least", MOVE), self.var("phase", "At most", DONE)]
        self.human([*alive, f'Command("{ME}", "Men", At most, 0)'], [self.my_("lost", "Add", 1)])
        self.human([f'Command("{ME}", "Men", At least, 1)'], [self.my_("lost", "Set To", 0)])
        self.human([self.my("lost", "At least", 24)], [self.my_("lost", "Set To", 0), self.my_("state", "Set To", OUT)])
        self.human([self.my("state", "At most", RISEN)], [self.set_("alive", 1)])
        self.army([f'Command("{ARMY}", "{self.u["commander"]}", At least, 1)'], [f'Move Location("{ARMY}", "{self.u["commander"]}", "Anywhere", "hq")'])

    def infection(self):
        u, inf = self.u, self.d["infection"]
        hero, risen, soldier = u["hero"], u["risen"], u["soldier"]
        self.each(lambda i: ([f'Deaths("{ME}", "{hero}", At least, 1)', self.my("state", "Exactly", HUMAN)],
                             [f'Set Deaths("{ME}", "{hero}", Set To, 0)', self.my_("state", "Set To", RISEN), self.my_("rot", "Set To", 0),
                              *self.side(False), f'Create Unit("{ME}", "{risen}", 1, "me{i}")', self.text("turned"), self.wav("turned"),
                              self.set_("news", 1)], True))
        fighting = [self.my("state", "Exactly", RISEN), self.var("phase", "At least", MOVE), self.var("phase", "At most", FIGHT)]
        self.human(fighting, [self.my_("rot", "Add", 1)])
        self.human([*fighting, self.my("rot", "At least", ticks(inf["seconds"]))], [self.my_("rot", "Set To", 0), f'Kill Unit("{ME}", "{risen}")'])

        def back(where):
            return [f'Remove Unit("{ME}", "{risen}")', f'Set Deaths("{ME}", "{risen}", Set To, 0)', f'Create Unit("{ME}", "{hero}", 1, "{where}")',
                    self.my_("state", "Set To", HUMAN), self.my_("rot", "Set To", 0), *self.side(True)]
        for k in range(inf["returns"]):
            self.each(lambda i: ([self.my("state", "Exactly", RISEN), self.my("turns", "Exactly", k), f'Kill("{ME}", "{soldier}", At least, {inf["bites"] * (k + 1)})',
                                  f'Command("{ME}", "{risen}", At least, 1)'],
                                 [*back(f"me{i}"), self.my_("turns", "Add", 1), self.text("returned"), self.wav("returned")], True))
        self.human([f'Deaths("{ME}", "{risen}", At least, 1)', self.my("state", "Exactly", RISEN)],
                   [f'Set Deaths("{ME}", "{risen}", Set To, 0)', self.my_("state", "Set To", OUT), *self.side(True), self.text("rotten"), 'Center View("hq")'])
        self.human([self.is_("phase", DONE), self.is_("beat", 8), self.my("state", "At least", RISEN)],
                   [*back("hq"), 'Center View("hq")', self.text("revived"), self.wav("returned")])
        # 부대와 좀비 떼가 사람마다 적인지 아군인지 바꾼다. 달라진 때에만 바꾼다
        for i, p in enumerate(self.people, 1):
            for state, on, army, horde in (("Exactly", "not set", "Enemy", "Ally"), ("At most", "set", "Ally", "Enemy")):
                cond = [self.my("state", "Exactly", RISEN, p) if on == "not set" else self.my("state", "Exactly", HUMAN, p), f'Switch("Switch{i}", {on})']
                self.army(cond, [f'Set Alliance Status("{p}", {army})'])
                self.horde(cond, [f'Set Alliance Status("{p}", {horde})', f'Set Switch("Switch{i}", {"set" if on == "not set" else "clear"})'])
            self.army([self.my("state", "Exactly", OUT, p), f'Switch("Switch{i}", set)'], [f'Set Alliance Status("{p}", Ally)'])
            self.horde([self.my("state", "Exactly", OUT, p), f'Switch("Switch{i}", set)'], [f'Set Alliance Status("{p}", Enemy)', f'Set Switch("Switch{i}", clear)'])
        self.human([self.is_("news", 2)], [self.text("ally_turned")])

    def vehicle(self):
        u, foes = self.u, self.d["foes"]
        car, hero = u["vehicle"], u["hero"]
        self.each(lambda i: ([f'Bring("{PROPS}", "{car}", "me{i}", At least, 1)', f'Command("{ME}", "{hero}", At least, 1)', self.my("state", "Exactly", HUMAN)],
                             [f'Give Units to Player("{PROPS}", "{ME}", "{car}", 1, "me{i}")', f'Remove Unit("{ME}", "{hero}")', self.text("board_on"),
                              self.wav("found")], True))
        self.each(lambda i: ([f'Deaths("{ME}", "{car}", At least, 1)'],
                             [f'Set Deaths("{ME}", "{car}", Set To, 0)', f'Create Unit("{ME}", "{hero}", 1, "me{i}")', *self.boom(f"me{i}"), self.text("board_off")], True))
        self.each(lambda i: ([self.is_("crush", 0), f'Command("{ME}", "{car}", At least, 1)'],
                             [f'Kill Unit At Location("{HORDE}", "{foes[f]}", 1, "me{i}")' for f in self.d["small"]], True))

    def skills(self):
        live = [self.my("state", "Exactly", HUMAN), self.var("phase", "At least", MOVE), self.var("phase", "At most", DONE)]
        for k, s in enumerate(self.d["skills"]):
            slot = f"skill{k}"
            self.human([f'Kill("{ME}", "Men", At least, {s["kills"]})', self.my(slot, "Exactly", 0)],
                       [self.my_(slot, "Set To", 1), self.text(f"skill {k}"), self.wav("found")])
            self.human([*live, self.my(slot, "At least", 1)], [self.my_(slot, "Add", 1)])
            full = [*live, self.my(slot, "At least", ticks(s["every"]) + 1)]
            if s["kind"] == "heal":
                self.human(full, [self.my_(slot, "Set To", 1), f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")'])
            elif s["kind"] == "guard":
                self.human(full, [self.my_(slot, "Set To", 1), f'Set Invincibility("{ME}", "Men", "Anywhere", enabled)'])
                self.human([self.my(slot, "Exactly", ticks(s["power"]) + 1)], [f'Set Invincibility("{ME}", "Men", "Anywhere", disabled)'])
            else:
                # 둘레에 있는 작은 적 한 종류를 power 마리까지. 적이 없으면 나가지 않고 기다린다
                for f in self.d["small"]:
                    foe = self.d["foes"][f]
                    self.each(lambda i: ([*full, f'Bring("{HORDE}", "{foe}", "near{i}", At least, 1)'],
                                         [self.my_(slot, "Set To", 1), *self.boom(f"near{i}"), f'Kill Unit At Location("{HORDE}", "{foe}", {s["power"]}, "near{i}")'], True))

    def spawn(self, conds, foe, count, where):
        """떼는 P8 이 바탕 수만큼, 게임에 있는 사람마다 더하는 수만큼 만든다. 사람이 나가면 저절로 준다."""
        base, per = count
        unit = self.d["foes"][foe]
        if per:
            self.human(conds, [f'Create Unit("{HORDE}", "{unit}", {per}, "{where}")'])
        if base:
            self.horde(conds, [f'Create Unit("{HORDE}", "{unit}", {base}, "{where}")'])

    def section(self, n, s):
        u, kind, name = self.u, s["kind"], lambda k: f"s{n} {k}"
        move, fight, done = (self.at(n, p) for p in (MOVE, FIGHT, DONE))
        first = [self.is_("beat", 0)]
        fork = self.d.get("options", {}).get("fork")
        fork = fork if fork and fork["section"] == s["id"] else None

        # 들어설 때
        self.human(move + first, [self.text("goal", s), self.wav("start"), f'Minimap Ping("{name("stop")}")'])
        for i, (foe, count, _at) in enumerate(s.get("sleepers", [])):
            self.spawn(move + first, foe, count, name(f"sleep{i}"))
        go = [f'Order("{ARMY}", "Men", "Anywhere", "{name("stop")}", attack)']
        if fork:
            self.fork(n, s, fork, go, name)
        else:
            self.army([*move, self.is_("pulse", 1)], go)
            self.army(move + first, go)
        # trip 을 밟으면
        self.human([*move, f'Bring("{ME}", "Men", "{name("trip")}", At least, 1)'], [self.set_("tripped", 1)])
        for spot in ("trip", "stop"):        # 길을 비껴 trip 을 안 밟고 와도 stop 에 서면 시작한다. 안 그러면 판이 멈춘다
            self.army([*move, f'Bring("{ARMY}", "{u["commander"]}", "{name(spot)}", At least, 1)'], [self.set_("tripped", 1)])
        self.horde([*move, self.is_("tripped", 1), self.var("beat", "At least", 2)], [self.set_("go", FIGHT)])
        self.human(fight + first, [self.text("begin", s), self.wav("ambush")])
        if not fork:
            self.army([*fight, self.is_("pulse", 1)], go)

        # 떼
        for t, foe, count, nest, *way in s["waves"]:
            here = [*fight, self.is_("beat", ticks(t))] + ([self.is_("way", 1 + "ab".index(way[0]))] if way else [])
            self.spawn(here, foe, count, name(f"nest {nest}"))
        if "loop" in s:
            self.horde([*fight, self.var("beat", "At least", ticks(s["loop"]))], [self.set_("beat", 1)])
        prey = [f'Move Location("{ARMY}", "{s["guard"]["unit"]}", "{name("guard")}", "hunt")' if "guard" in s else
                f'Move Location("{ARMY}", "{u["commander"]}", "Anywhere", "hunt")']
        if kind == "seek":                   # 건물을 지키는 적은 그대로 두고, 떼가 나오는 곳의 적만 보낸다
            for nest in s["nests"]:
                self.horde([*fight, self.is_("pulse", 1), f'Bring("{HORDE}", "Men", "{name(f"nest {nest}")}", At least, 1)'],
                           prey + [f'Order("{HORDE}", "Men", "{name(f"nest {nest}")}", "hunt", attack)'])
        else:                                # 한 번은 대장(지킬 건물)을, 한 번은 사람을 쫓는다
            self.horde([*fight, self.is_("pulse", 1)], prey + [f'Order("{HORDE}", "Men", "Anywhere", "hunt", attack)'])
            self.horde([*fight, self.is_("pulse", PULSE // 2)], [f'Order("{HORDE}", "Men", "Anywhere", "hunt", attack)'])

        # 놓인 것
        for i, _p in enumerate(s.get("kits", [])):
            self.human([f'Bring("{ME}", "Men", "{name(f"kit{i}")}", At least, 1)', self.my("state", "Exactly", HUMAN), self.var("phase", "At least", MOVE)],
                       [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")', self.text("kit"), self.wav("found")], keep=False)
        for i, _p in enumerate(s.get("barrels", [])):
            spot = name(f"barrel{i}")
            foes = [f for k, f in self.d["foes"].items() if not any(q.get("boss", {}).get("foe") == k for q in self.d["sections"])]
            self.horde([f'Bring("{PROPS}", "{u["barrel"]}", "{spot}", Exactly, 0)', self.var("phase", "At least", MOVE)],
                       self.boom(spot, 2) + [f'Kill Unit At Location("{HORDE}", "{f}", All, "{spot}")' for f in foes], keep=False)
        for i, (_x, _y, count) in enumerate(s.get("people", [])):
            spot = name(f"people{i}")
            self.human([f'Bring("{ME}", "Men", "{spot}", At least, 1)', self.my("state", "Exactly", HUMAN), f'Bring("{PROPS}", "{u["civilian"]}", "{spot}", At least, 1)',
                        self.var("phase", "At least", MOVE)],
                       [f'Remove Unit At Location("{PROPS}", "{u["civilian"]}", All, "{spot}")', f'Create Unit("{ARMY}", "{u["soldier"]}", {count}, "{spot}")',
                        f'Order("{ARMY}", "{u["soldier"]}", "{spot}", "hq", attack)', self.text("rescued", n=count), self.wav("found")])

        # 끝나는 조건
        here = f'Bring("{ARMY}", "{u["commander"]}", "{name("stop")}", At least, 1)'
        end = self.set_("go", DONE)
        if kind == "march":
            late = [*fight, here]
            self.horde([*late, self.var("beat", "At least", last_wave(s) + 24), f'Command("{HORDE}", "Men", At most, 3)'], [end])
            self.horde([*late, self.var("beat", "At least", limit(s))], [end])
        elif kind == "seek":
            for i, _p in enumerate(s["finds"]):
                spot = name(f"find{i}")
                # 안 가 본 곳은 검게 가려져 있다. 남은 물건을 싸움이 시작될 때와 떼가 한 바퀴 돌 때마다 미니맵에 알린다
                self.human([*fight, self.is_("beat", 2), f'Bring("{PROPS}", "{u["find"]}", "{spot}", At least, 1)'], [f'Minimap Ping("{spot}")'])
                self.human([*fight, f'Bring("{ME}", "Men", "{spot}", At least, 1)', self.my("state", "Exactly", HUMAN), f'Bring("{PROPS}", "{u["find"]}", "{spot}", At least, 1)'],
                           [f'Remove Unit At Location("{PROPS}", "{u["find"]}", All, "{spot}")', f'Remove Unit At Location("{PROPS}", "{MARKS["find"]}", All, "{spot}")',
                            self.put("found", "Add", 1), self.set_("news", 3)])
            self.human([*fight, self.is_("news", 4)], [self.wav("found")])
            for who, cond in ((1, self.is_("party", 1)), (2, self.var("party", "At least", 2))):
                goal = need(s, who)
                for k in range(1, goal):
                    self.human([*fight, self.is_("news", 4), self.is_("found", k), cond], [self.text("found", s, found=k, need=goal)])
                self.horde([*fight, cond, self.var("found", "At least", goal)], [end])
        elif kind == "hold":
            self.human(fight + first, [f'Set Countdown Timer(Set To, {s["seconds"]})'])
            self.horde([*fight, self.var("beat", "At least", 16), "Countdown Timer(At most, 0)"], [end])
            if "guard" in s:
                g = s["guard"]["unit"]
                self.army(fight + first, [f'Set Invincibility("{ARMY}", "{g}", "{name("guard")}", disabled)', f'Set Deaths("{ARMY}", "{g}", Set To, 0)'])
                self.horde([*fight, f'Deaths("{ARMY}", "{g}", At least, 1)'], [self.set_("go", LOST), self.set_("why", 2)])
                self.army(done + first, [f'Set Invincibility("{ARMY}", "{g}", "{name("guard")}", enabled)'])
        else:
            boss = self.d["foes"][s["boss"]["foe"]]
            self.horde(move + first, [f'Set Deaths("{HORDE}", "{boss}", Set To, 0)', f'Create Unit("{HORDE}", "{boss}", 1, "{name("den")}")'])
            alone, top = s["boss"]["alone"], len(self.people)
            for k in range(1, top + 1):      # 체력은 종류마다 하나뿐이라, 사람이 적으면 깎인 채로 나오게 한다
                self.horde([*move, self.is_("beat", 3), self.is_("party", k)],
                           [f'Modify Unit Hit Points("{HORDE}", "{boss}", {round(alone + (100 - alone) * (k - 1) / max(1, top - 1))}, 0, "Anywhere")'])
            self.horde([*fight, f'Deaths("{HORDE}", "{boss}", At least, 1)'], [end])

        # 끝났을 때
        self.human(done + first, [self.text("done", s), self.wav("done")] + (["Set Countdown Timer(Set To, 0)"] if kind == "hold" else []))
        clean = [f'Kill Unit("{HORDE}", "Men")']
        if "gate" in s:
            clean += self.boom(name("gate"), 2) + [f'Kill Unit At Location("{PROPS}", "{u["wall"]}", All, "{name("gate")}")']
        self.horde(done + first, clean)
        if "muster" in s:                    # 한 바퀴에 한 명씩, 정한 수가 될 때까지 채운다. 이미 많으면 안 온다
            base, per = s["muster"]
            for k in range(1, len(self.people) + 1):
                self.army([*done, self.is_("party", k), self.var("beat", "At least", 10), f'Command("{ARMY}", "{u["soldier"]}", At most, {base + per * k - 1})'],
                          [f'Create Unit("{ARMY}", "{u["soldier"]}", 1, "{name("stop")}")'])
        if s.get("mend"):
            self.army([*done, self.is_("beat", 1)], [f'Modify Unit Hit Points("{ARMY}", "Men", 100, 0, "Anywhere")'])

    def fork(self, n, s, fork, go, name):
        """갈림길. way 는 0 아직, 1·2 고른 길. past 는 거쳐 갈 곳을 지났나. 아무도 안 고르면 둘째 길로 간다."""
        move = self.at(n, MOVE)
        live = [self.is_("stage", n), self.var("phase", "At least", MOVE), self.var("phase", "At most", FIGHT)]
        self.human([*move, self.is_("beat", 12)], [self.text("ask"), 'Minimap Ping("fork a")', 'Minimap Ping("fork b")'])
        for i, key in enumerate(("a", "b"), 1):
            self.human([*move, self.is_("way", 0), self.var("beat", "At least", 12), f'Bring("{ME}", "Men", "fork {key}", At least, 1)', self.my("state", "Exactly", HUMAN)],
                       [self.set_("way", i), self.set_("news", 4 + i)])
            self.human([self.is_("news", 7 + i)], [self.text(f"way {key}"), self.wav("found")])
            self.army([*live, self.is_("way", i), self.is_("past", 0), self.is_("pulse", 1)], [f'Order("{ARMY}", "Men", "Anywhere", "via {key}", attack)'])
            self.army([*live, self.is_("way", i), self.is_("past", 0), f'Bring("{ARMY}", "{self.u["commander"]}", "via {key}", At least, 1)'],
                      [self.set_("past", 1), *([f'Create Unit("{ARMY}", "{self.u["soldier"]}", {fork["ways"][key]["gift"]}, "via {key}")'] if fork["ways"][key].get("gift") else []), *go])
        self.army([*live, self.is_("past", 1), self.is_("pulse", 1)], go)
        self.horde([*move, self.is_("way", 0), self.var("beat", "At least", ticks(fork["wait"]))], [self.set_("way", 2), self.set_("news", 6)])
        self.horde([*self.at(n, FIGHT), self.is_("way", 0)], [self.set_("way", 2), self.set_("news", 6)])

    def common(self):
        """늘 도는 셈. 사람 수, 소식, 박자."""
        self.human([self.is_("beat", 0)], [self.put("party", "Add", 1)])
        # 떼가 쫓을 사람. prey 번째 사람을, 그 사람이 없으면 남은 사람 가운데 뒤 번호를 고른다. 8초마다 다음 사람으로 넘어간다
        here = [self.is_("phase", FIGHT), self.is_("pulse", PULSE // 2), self.is_("aimed", 0), self.my("state", "Exactly", HUMAN), f'Command("{ME}", "Men", At least, 1)']
        self.human(here, [f'Move Location("{ME}", "Men", "Anywhere", "hunt")'])
        self.each(lambda i: ([*here, self.is_("prey", i - 1)], [self.set_("aimed", 1)], True))
        self.human([self.is_("phase", LOST), self.is_("beat", END_T)], ["Defeat()"], keep=False)
        self.human([self.is_("phase", WON), self.is_("beat", END_T)], ["Victory()"], keep=False)
        for why, key in ((1, "lost_commander"), (2, "lost_guard"), (3, "lost_all")):
            self.human([self.is_("phase", LOST), self.is_("beat", 0), self.is_("why", why)], [self.text(key), self.wav("lose")], keep=False)
        self.human([self.is_("phase", WON), self.is_("beat", 0)], [self.text("won"), self.wav("win")], keep=False)

    def flow(self):
        """단계 넘기기. P8 의 맨 끝에서 한 바퀴에 한 번만 돈다."""
        end, last = [], len(self.d["sections"])

        def sys(conds, acts):
            end.append(trig([HORDE], conds, acts))
        live = [self.var("phase", "At least", MOVE), self.var("phase", "At most", DONE)]
        sys([self.is_("phase", INTRO), self.var("beat", "At least", INTRO_T)], [self.set_("go", MOVE)])
        sys([self.is_("phase", DONE), self.var("beat", "At least", DONE_T), self.var("stage", "At most", last - 1)], [self.set_("go", MOVE)])
        sys([self.is_("phase", DONE), self.var("beat", "At least", DONE_T), self.is_("stage", last)], [self.set_("go", WON)])
        sys([*live, f'Deaths("{ARMY}", "{self.u["commander"]}", At least, 1)'], [self.set_("go", LOST), self.set_("why", 1)])
        sys([*live, self.var("phase", "At most", FIGHT), self.is_("alive", 0), self.var("beat", "At least", 4), self.is_("go", 0)],
            [self.set_("go", LOST), self.set_("why", 3)])
        sys([], [self.set_("alive", 0), self.put("beat", "Add", 1), self.put("pulse", "Add", 1), self.put("crush", "Add", 1)])
        sys([self.var("pulse", "At least", PULSE)], [self.set_("pulse", 0), self.set_("aimed", 0), self.put("prey", "Add", 1)])
        sys([self.var("prey", "At least", len(self.people))], [self.set_("prey", 0)])
        sys([self.var("crush", "At least", max(1, round(CLOCK / self.d["vehicle"]["crush"])))], [self.set_("crush", 0)])
        # 소식: 사람 트리거가 적은 값은 이번 바퀴에 앞사람이 못 보므로 다음 바퀴에 한 번만 알린다
        sys([self.is_("news", 2)], [self.set_("news", 0)])
        sys([self.is_("news", 4)], [self.set_("news", 0)])
        sys([self.var("news", "At least", 8)], [self.set_("news", 0)])
        for a, b in ((1, 2), (3, 4), (5, 8), (6, 9)):
            sys([self.is_("news", a)], [self.set_("news", b)])
        for p in (MOVE, FIGHT, DONE, WON, LOST):
            acts = [self.set_("phase", p), self.set_("go", 0), self.set_("beat", 0), self.set_("party", 0)]
            if p == MOVE:
                acts += [self.put("stage", "Add", 1), self.set_("tripped", 0), self.set_("found", 0), self.set_("way", 0), self.set_("past", 0)]
            sys([self.is_("go", p)], acts)
        self.end = end
