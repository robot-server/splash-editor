"""한 판의 규칙을 트리거 글로 옮긴다.

흐름: 구역마다 부대가 stop 으로 간다(MOVE) → trip 을 밟으면 떼가 나온다(FIGHT) → 할 일을 끝내면 정리하고(DONE) 다음 구역.
구역의 할 일은 KIND 마다 함수 하나(march seek hold boss escort raze run)이고, 끝나면 go 를 DONE 으로 적는다.

한 바퀴(약 0.084초, 2프레임)는 P1 → P8 차례로 돈다. 단계는 P8 의 맨 끝에서만 넘어가므로 어느 트리거든 단계 값을
꼭 한 바퀴씩 본다. 기다림(Wait)은 P8 의 하이퍼 트리거에만 있고, 나머지는 모두 바퀴 수를 센다.
판 전체의 값은 P8 칸에, 사람의 값은 그 사람이 제 칸에만 적는다. 게임은 빈 자리나 나간 사람 칸에 적는 것을 무시한다.
"""
from __future__ import annotations

import functools
import os
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import unit_facts  # noqa: E402

SEP = "\n\n//-----------------------------------------------------------------//\n\n"
ME, ARMY, HORDE, NEUTRAL = "Current Player", "Player 7", "Player 8", "Player 12"     # 중립은 트리거를 못 돌리고 값도 못 담는다. Bring 과 Give 로만 다룬다
CLOCK = 8                                    # 화면 시계 1초는 8바퀴
TICK = 2 / 23.81                             # 한 바퀴의 실제 초
INTRO, MOVE, FIGHT, DONE, WON, LOST = range(1, 7)
INTRO_T, DONE_T, END_T, PULSE, STEP = 90, 56, 70, 96, 16
HUMAN, RISEN, OUT = 0, 1, 2                  # wait 에서 RISEN 은 목숨을 쓰고 기다리는 중이다
GONE_T = 36                                  # 끝난 사람에게 글을 보여 주고 지게 하기까지. 실제 3초
BY_LEAD, BY_GUARD, BY_ALL, BY_LATE, BY_FEW = range(1, 6)

# 값을 담는 칸. 이 맵에 나올 수 없는 건물의 죽은 수라 저절로 바뀌지 않는다.
VARS = {"phase": "Protoss Temple", "stage": "Psi Disrupter", "beat": "Power Generator", "go": "Overmind Cocoon", "alive": "Stasis Cell/Prison",
        "pulse": "Protoss Nexus", "crush": "Protoss Pylon", "tripped": "Protoss Assimilator", "found": "Protoss Photon Cannon", "why": "Warp Gate",
        "way": "Protoss Observatory", "past": "Protoss Gateway", "party": "Protoss Fleet Beacon", "heads": "Ion Cannon", "news": "Protoss Forge", "prey": "Protoss Stargate",
        "seen": "Protoss Arbiter Tribunal", "here": "Protoss Citadel of Adun", "push": "Protoss Cybernetics Core", "step": "Protoss Templar Archives",
        "away": "Protoss Robotics Support Bay", "late": "Protoss Shield Battery", "choosing": "Protoss Robotics Facility",
        "inside": "Protoss Marker",
        "open0": "Xel'Naga Temple", "open1": "Khaydarin Crystal Formation", "open2": "Zerg Marker", "open3": "Terran Marker"}
MINE = {"state": "Protoss Temple", "turns": "Psi Disrupter", "rot": "Power Generator", "lost": "Overmind Cocoon", "class": "Stasis Cell/Prison", "birth": "Protoss Nexus",
        "swap": "Protoss Pylon", "joined": "Protoss Assimilator", "bit": "Xel'Naga Temple", "lives": "Khaydarin Crystal Formation", **{f"offer{i}": n for i, n in enumerate(("Warp Gate", "Protoss Observatory", "Protoss Gateway", "Protoss Fleet Beacon"))},
        **{f"skill{i}": n for i, n in enumerate(("Protoss Forge", "Protoss Stargate", "Protoss Arbiter Tribunal", "Protoss Citadel of Adun", "Protoss Cybernetics Core",
                                                 "Protoss Templar Archives", "Protoss Robotics Support Bay", "Protoss Shield Battery"))}}
MARKS = {"find": "Terran Beacon", "fork": "Zerg Beacon", "pick": "Protoss Beacon", "offer": "Terran Flag Beacon"}     # 이름은 종류마다 하나라 쓰임마다 다른 비콘
CHOOSER = "Terran Civilian"                  # 군인을 고르기 전까지 움직이는 유닛. pick.unit 으로 바꾼다
BLASTS = ("Terran Science Vessel", "Terran Battlecruiser", "Terran Wraith", "Terran Dropship", "Terran Goliath", "Protoss Arbiter", "Protoss Shuttle")     # 만들자마자 죽여 폭발만 보여 준다. 설계에 안 나오는 첫 번째를 쓴다
SPARE = ("Zerg Flag Beacon", "Protoss Flag Beacon", "Floor Gun Trap", "Floor Missile Trap", "Left Pit Door", "Right Pit Door", "Left Upper Level Door", "Right Upper Level Door",
         "Left Wall Missile Trap", "Right Wall Missile Trap", "Left Wall Flame Trap", "Right Wall Flame Trap")     # 설계가 VARS 의 건물을 쓰면 대신 셈에 쓰는 것
AMMO = {"Protoss Carrier": 8, "Gantrithor (Carrier)": 8}      # 채워 두는 탄. 나머지(리버)는 5
LARVA = {"Zerg Hatchery", "Zerg Lair", "Zerg Hive"}
LOOSE = {"Flag", "Young Chrysalis", "Psi Emitter", "Data Disc", "Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal"}        # 바닥에 놓는 물건
SOUNDS = {k: f"sound\\Misc\\{v}.wav" for k, v in {"start": "Transmission", "ambush": "ZRescue", "done": "TRescue", "turned": "ZOvTra01", "returned": "PRescue",
                                                  "found": "Button", "lose": "YouLose", "win": "YouWin"}.items()}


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


def helper(d) -> bool:
    """아군 컴퓨터(P7)가 있어야 하나. 부대, 지킬 것, 짐, 합류하는 병사가 하나도 없으면 그 자리도 사람이 앉는다."""
    return bool(d["army"] or "commander" in d["units"] or any(s["kind"] == "ally" for s in d["skills"]) or any(s.get(k) for s in d["sections"] for k in ("guard", "cargo", "people", "muster"))
                or any("gift" in w for f in d.get("options", {}).get("forks", []) for w in f["ways"].values()))


def seats(d) -> int:
    """사람이 앉을 수 있는 가장 많은 자리."""
    return 6 if helper(d) else 7


def props(d) -> str:
    """물건의 주인. 부대가 있으면 부대의 자리, 없으면 적의 자리를 같이 쓴다. 모두 무적이라 누구도 안 때린다. 맞거나 쏠 수 있는 것(연료통, 빈 차, 견본, 숨은 시민)은 중립이다."""
    return ARMY if helper(d) else HORDE


@functools.cache
def armed(unit) -> bool:
    return bool(unit_facts.gun(unit) or unit_facts.gun(unit, "air"))


def meek(unit) -> bool:
    """어택땅 대신 그냥 걷게 할 유닛. 의무병은 어택땅으로 가며 치료한다."""
    return not armed(unit) and unit != "Terran Medic"


def hidden(unit) -> bool:
    """탐지가 없으면 못 때리는 유닛."""
    return unit == "Zerg Lurker" or unit_facts.table()[unit]["permanent_cloak"]


def keeper(d, unit) -> str:
    """놓아두는 것의 주인. 쏘거나 돌아다니거나 라바를 낳는 것은 중립이 갖고, 나머지는 물건의 주인이 갖는다."""
    return props(d) if unit in LOOSE or unit_facts.building(unit) and not armed(unit) and unit not in LARVA else NEUTRAL


def chooser(d) -> str:
    return d.get("pick", {}).get("unit", CHOOSER)


def cast_of(d) -> dict[str, list[str]]:
    """주인 → 그 주인이 움직이는 유닛. ME 는 사람."""
    u = d["units"]
    return {ME: [*(h["unit"] for h in d["heroes"]), *(u[r] for r in ("vehicle", "risen") if r in u)], ARMY: troop(d) + ([u["commander"]] if "commander" in u else []), HORDE: list(d["foes"].values())}


def blast(d) -> str:
    return next(b for b in BLASTS if b not in {x for v in cast_of(d).values() for x in v} | {s["cargo"]["unit"] for s in d["sections"] if "cargo" in s})


def slots(d) -> dict[str, str]:
    """값을 담는 칸. 설계가 P8 에서 부수는 건물과 겹치면 남는 칸으로 옮긴다."""
    taken = {t[0] for s in d["sections"] for t in s["targets"]} | ({d["units"]["wall"]} if "wall" in d["units"] else set())
    spare = iter(x for x in SPARE if x not in taken)
    return {k: next(spare) if v in taken else v for k, v in VARS.items()}


def count(d, pair, people) -> int:
    """people 명이 게임에 있을 때 나오는 적의 수. pair 는 [혼자, 가득]. 보정을 끄면 언제나 가득 찬 수다."""
    low, high = pair
    if not d["headcount"]["on"] or d["players"] < 2:
        return high
    top = d["players"]
    return round(low + (high - low) * ((grown(d, people) - 1) / (grown(d, top) - 1) if grown(d, top) > 1 else (people - 1) / (top - 1)))


def grown(d, people) -> float:
    """people 명일 때 적이 혼자일 때의 몇 배인가."""
    grow = d["headcount"]["grow"]
    return grow[people - 1] if isinstance(grow, list) else 1 + grow * (people - 1)


def last_wave(section) -> int:
    return max((ticks(w[0]) for w in section["waves"]), default=0)


def limit(section) -> int:
    """march 에서 못 찾은 적이 남아도 넘어가는 때. 마지막 떼가 나온 뒤 시계 100초."""
    return last_wave(section) + ticks(100)


def troop(d) -> list[str]:
    import cast
    return cast.troop(d)


def lead(d) -> str | None:
    """부대가 어디 있는지 볼 유닛. 죽으면 지는 대장이 있으면 대장, 아니면 가장 많은 병사. 부대가 없으면 None(사람이 이끈다)."""
    if "commander" in d["units"] and (d["lose"]["commander"] or not d["army"]):
        return d["units"]["commander"]
    if d["lose"]["below"]:
        return d["lose"]["below"][0]
    return max(d["army"], key=d["army"].get) if d["army"] else None


class Rules:
    def __init__(self, d, say):
        self.d, self.say, self.u = d, say, d["units"]
        self.people = [f"Player {i}" for i in range(1, d["players"] + 1)]
        self.props, self.slots, self.chooser, self.blast = props(d), slots(d), chooser(d), blast(d)
        self.crowd = [self.people, [ARMY], [HORDE]]
        self.out = {id(k): [] for k in self.crowd}
        self.due = {}
        self.sounds = {**SOUNDS, **d["sounds"]}
        self.heroes = [h["unit"] for h in d["heroes"]]
        self.first = [i for i, h in enumerate(d["heroes"]) if h["start"]]
        self.lead = lead(d)
        self.troop = troop(d) + ([self.u["commander"]] if "commander" in self.u else [])
        self.cars = any(s["vehicles"] for s in d["sections"])
        self.offers = list(dict.fromkeys(s["by"]["offer"] for s in d["skills"] if "offer" in s["by"]))

    # --- 짧은 말 ---
    def add(self, who, conds, acts, keep=True):
        self.out[id(who)].append(trig(who, conds, acts, keep))

    def human(self, conds, acts, keep=True):
        self.add(self.crowd[0], conds, acts, keep)

    def each(self, make):
        """사람마다 제 로케이션을 쓰는 트리거. make(번호) 가 (조건, 동작) 을 준다."""
        for i, p in enumerate(self.people, 1):
            self.out[id(self.crowd[0])].append(trig([p], *make(i)))

    def army(self, conds, acts, keep=True):
        self.add(self.crowd[1], conds, acts, keep)

    def horde(self, conds, acts, keep=True):
        self.add(self.crowd[2], conds, acts, keep)

    def var(self, name, how, n):
        return f'Deaths("{HORDE}", "{self.slots[name]}", {how}, {n})'

    def is_(self, name, n):
        return self.var(name, "Exactly", n)

    def put(self, name, how, n):
        return f'Set Deaths("{HORDE}", "{self.slots[name]}", {how}, {n})'

    def set_(self, name, n):
        return self.put(name, "Set To", n)

    @staticmethod
    def my(name, how, n, who=ME):
        return f'Deaths("{who}", "{MINE[name]}", {how}, {n})'

    @staticmethod
    def my_(name, how, n):
        return f'Set Deaths("{ME}", "{MINE[name]}", {how}, {n})'

    def text(self, key, section=None, **kw):
        """설계에 없는 글은 안 나온다."""
        got = self.say(key, section, **kw)
        return [f'Display Text Message(Always Display, "{esc(got)}")'] if got else []

    def wav(self, key):
        return f'Play WAV("{esc(self.sounds[key])}", 0)'

    def at(self, stage, *phases):
        if len(phases) == 1:
            return [self.is_("stage", stage), self.is_("phase", phases[0])]
        return [self.is_("stage", stage), self.var("phase", "At least", phases[0]), self.var("phase", "At most", phases[-1])]

    @staticmethod
    def men(how="At least", n=1, where=None):
        return f'Bring("{ME}", "Men", "{where}", {how}, {n})' if where else f'Command("{ME}", "Men", {how}, {n})'

    def boom(self, where, n=1):
        return [f'Create Unit("{self.props}", "{self.blast}", {n}, "{where}")', f'Kill Unit("{self.props}", "{self.blast}")']

    @staticmethod
    def side(human: bool):
        """사람 편인지 좀비 편인지. 좀비가 된 사람은 다른 사람과 부대를 적으로 본다."""
        return [f'Set Alliance Status("Force 1", {"Ally" if human else "Enemy"})', f'Set Alliance Status("{HORDE}", {"Enemy" if human else "Ally"})']

    def go_to(self, where, types=None):
        """부대를 보낸다. 짐(cargo)까지 끌려가지 않게 유닛 종류마다 따로 시킨다."""
        return [f'Order("{ARMY}", "{t}", "Anywhere", "{where}", {"move" if meek(t) else "attack"})' for t in types or self.troop]

    # --- 전체 ---
    def build(self, extra: str = "") -> str:
        self.start()
        self.follow()
        self.death()
        if self.cars:
            self.vehicle()
        self.skills()
        for n, s in enumerate(self.d["sections"], 1):
            self.section(n, s)
        self.common()
        self.flow()
        out = [t for k in self.crowd for t in self.out[id(k)][:]]
        if extra.strip():                    # 얹은 트리거는 P8 의 단계 넘기기보다 앞에 둔다
            out.append(extra.strip())
        hyper = trig([HORDE], [], ["Wait(0)"] * 63)
        return SEP.join(out + self.end + [hyper] * 3) + "\n"

    def start(self):
        pick = self.d["crew"] == "pick"
        self.human([], [*self.side(True), f'Set Mission Objectives("{esc(self.say("objectives"))}")', *self.text("intro"),
                        "Leaderboard Computer Players(disabled)", f'Leader Board Kills("{esc(self.say("board"))}", "Men")', 'Center View("start")', *(['Run AI Script("+Vi6")'] if helper(self.d) else []),
                        *([f'Create Unit("{ME}", "{self.chooser}", 1, "start")', *self.text("pick")] if pick else [self.my_("birth", "Set To", 1)])], keep=False)
        for i, p in enumerate(self.people):  # 자리 번호대로 돌아가며 맡는다. 고르기에서는 안 고른 사람의 것
            c = self.first[i % len(self.first) if self.d["crew"] != "same" else 0]
            if c:
                self.out[id(self.crowd[0])].append(trig([p], [], [self.my_("class", "Set To", c)], keep=False))
        if pick:
            idle = f'Command("{ME}", "{self.chooser}", At least, 1)'
            take = [f'Remove Unit("{ME}", "{self.chooser}")', self.my_("birth", "Set To", 1), self.wav("found")]
            for k, c in enumerate(self.first):
                self.human([self.is_("phase", INTRO), f'Bring("{ME}", "{self.chooser}", "pad{k}", At least, 1)'], [self.my_("class", "Set To", c), *take])
            self.human([self.is_("phase", INTRO), idle], [self.set_("choosing", 1)])
            self.human([self.var("phase", "At least", MOVE), idle], take)
        self.supply()
        self.births()
        if helper(self.d):
            self.army([], ['Set Alliance Status("Force 1", Ally)', f'Set Alliance Status("{HORDE}", Enemy)']
                      + [f'Run AI Script("+Vi{i}")' for i in range(len(self.people))], keep=False)
        self.horde([], ['Set Alliance Status("Force 1", Enemy)', self.set_("phase", INTRO),
                        self.set_("beat", 0)], keep=False)

    def supply(self):
        """맵이 챙겨야 하는 유닛을 쓸 때만: 탄을 채우고, 숨은 유닛을 볼 수 있게 한다.

        시야를 켜는 쪽이 상대의 시야를 받으면 그 상대의 숨은 유닛도 보인다(OpenBW unit_calculate_detected_flags).
        """
        who = cast_of(self.d)
        for owner, units in who.items():
            crowd = {ME: self.crowd[0], ARMY: self.crowd[1], HORDE: self.crowd[2]}[owner]
            for unit in dict.fromkeys(x for x in units if x in unit_facts.AMMO):
                self.add(crowd, [self.is_("pulse", 2)], [f'Modify Unit Hanger Count("{owner}", "{unit}", {AMMO.get(unit, 5)}, 0, "Anywhere")'])
        people = [f'Run AI Script("+Vi{i}")' for i in range(len(self.people))]
        if any(map(hidden, who[HORDE])):
            self.human([], ['Run AI Script("+Vi7")'], keep=False)
            if helper(self.d):
                self.army([], ['Run AI Script("+Vi7")'], keep=False)
        if any(map(hidden, who[ME] + who[ARMY])):
            self.horde([], people + (['Run AI Script("+Vi6")'] if helper(self.d) else []), keep=False)
        if "risen" in self.u and hidden(self.u["risen"]):
            self.human([], people, keep=False)

    def clear(self, unit, where, how="Remove"):
        """놓아둔 것을 치운다. 중립 것은 받아서 치운다."""
        mine = keeper(self.d, unit)
        take = [] if mine == self.props else [f'Give Units to Player("{mine}", "{self.props}", "{unit}", All, "{where}")']
        return [*take, f'{how} Unit At Location("{self.props}", "{unit}", All, "{where}")']

    def births(self):
        """군인이 나온다. birth 1 은 제자리, 2 는 부대 곁. 무엇이 나올지는 class 가 정한다."""
        for c, unit in enumerate(self.heroes):
            clean = [f'Set Deaths("{ME}", "{unit}", Set To, 0)', self.my_("birth", "Set To", 0), self.my_("swap", "Set To", 0), self.my_("lost", "Set To", 0)]
            self.each(lambda i: ([self.my("birth", "Exactly", 1), self.my("class", "Exactly", c)], [f'Create Unit("{ME}", "{unit}", 1, "me{i}")', *clean]))
            self.human([self.my("birth", "Exactly", 2), self.my("class", "Exactly", c)], [f'Create Unit("{ME}", "{unit}", 1, "hq")', *clean, 'Center View("hq")'])

    def follow(self):
        """사람과 부대를 따라다니는 자리. 유닛이 없을 때는 옮기지 않는다. 옮기면 맵 한가운데로 튄다."""
        self.each(lambda i: ([self.men()], [f'Move Location("{ME}", "Men", "Anywhere", "{k}{i}")' for k in ("me", "near")]))
        # 나올 자리가 막혀 유닛이 안 만들어졌으면 다시 만든다. 죽은 것으로 치면 안 된다
        turns = self.d["death"]["as"] != "wait"
        live = [self.my("state", "At most", RISEN if turns else HUMAN), self.var("phase", "At least", MOVE), self.var("phase", "At most", DONE)]
        self.human([*live, self.men("At most", 0)], [self.my_("lost", "Add", 1)])
        self.human([self.men()], [self.my_("lost", "Set To", 0)])
        self.human([self.my("lost", "At least", 24), self.my("state", "Exactly", HUMAN)], [self.my_("lost", "Set To", 0), self.my_("birth", "Set To", 2)])
        if turns:
            self.human([self.my("lost", "At least", 24), self.my("state", "Exactly", RISEN)], [self.my_("lost", "Set To", 0), f'Create Unit("{ME}", "{self.u["risen"]}", 1, "hq")'])
        self.human([self.my("state", "At most", HUMAN if self.d["death"]["as"] == "stay" else RISEN)], [self.set_("alive", 1)])
        # 떼가 쫓을 사람. 그 자리가 비었거나 쓰러졌으면 P8 이 다음 사람으로 넘긴다
        self.each(lambda i: ([self.is_("prey", i - 1), self.my("state", "Exactly", HUMAN), self.men()], [f'Move Location("{ME}", "Men", "Anywhere", "feet")', self.set_("seen", 1)]))
        if self.lead:
            others = [t for t in self.troop if t != self.lead]
            self.army([f'Command("{ARMY}", "{self.lead}", At least, 1)'], [f'Move Location("{ARMY}", "{self.lead}", "Anywhere", "hq")'])
            for t in others[:1]:
                self.army([f'Command("{ARMY}", "{self.lead}", At most, 0)', f'Command("{ARMY}", "{t}", At least, 1)'], [f'Move Location("{ARMY}", "{t}", "Anywhere", "hq")'])
        else:
            self.human([self.my("state", "Exactly", HUMAN), self.men()], [f'Move Location("{ME}", "Men", "Anywhere", "hq")'])

    def death(self):
        """사람이 죽으면. turn 좀비가 되어 물어서 돌아온다, wait 목숨을 쓰고 기다린다, stay 끝까지 좀비 편.

        turn 의 기본은 배운 맵 그대로다: 좀비가 되는 것은 returns 번까지고, 좀비로 죽거나 그 뒤에 또 죽으면 그 사람은 진다.
        revive 가 every 일 때만 좀비로 죽어도 구역이 끝나면 다시 산다.
        """
        d, rule = self.d, self.d["death"]
        how, every = rule["as"], rule["revive"] == "every"
        risen, soldier = self.u.get("risen"), self.u.get("soldier")
        fall = [self.my_("state", "Set To", OUT), self.my_("rot", "Set To", 0), *self.side(True), 'Center View("hq")']
        down = [*fall, *self.text("down")]
        timer = how == "wait" and rule["revive"] == "timer"
        if timer:
            self.human([], [self.my_("lives", "Set To", rule["lives"])], keep=False)
        for unit in self.heroes:
            dead = [f'Deaths("{ME}", "{unit}", At least, 1)', self.my("state", "Exactly", HUMAN)]
            reset = f'Set Deaths("{ME}", "{unit}", Set To, 0)'
            if timer:
                self.human([*dead, self.my("lives", "At least", 1)], [reset, *fall, self.wav("turned")])
            if how == "wait":
                self.human(dead, [reset, *down, self.wav("turned")])
                continue
            if how == "turn" and not every:
                self.human([*dead, self.my("turns", "At least", rule["returns"])], [reset, *down, self.wav("turned")])
            self.each(lambda i: (dead, [reset, self.my_("state", "Set To", RISEN), self.my_("rot", "Set To", 0), self.my_("joined", "Set To", 1), self.my_("turns", "Add", 1), *self.side(False),
                                        f'Create Unit("{ME}", "{risen}", 1, "me{i}")', *self.text("turned"), self.wav("turned"), self.set_("news", 1)]))
        if how != "wait":
            self.human([f'Deaths("{ME}", "{risen}", At least, 1)', self.my("state", "Exactly", RISEN)], [f'Set Deaths("{ME}", "{risen}", Set To, 0)', *down])
            self.human([self.is_("news", 2)], self.text("ally_turned"))
            self.allies()
        rise = [f'Remove Unit("{ME}", "{risen}")', f'Set Deaths("{ME}", "{risen}", Set To, 0)'] if risen else []
        back = [*rise, self.my_("state", "Set To", HUMAN), self.my_("rot", "Set To", 0), *self.side(True)]
        if how == "turn":
            self.bite(back)
        if timer:
            self.human([self.my("state", "Exactly", OUT), self.my("lives", "At least", 1)],
                       [self.my_("state", "Set To", RISEN), self.my_("rot", "Set To", 0), self.my_("lives", "Subtract", 1), *self.text("waiting")])
            self.human([self.my("state", "Exactly", RISEN)], [self.my_("rot", "Add", 1)])
            self.human([self.my("state", "Exactly", RISEN), self.my("rot", "At least", ticks(rule["seconds"]))],
                       [*back, self.my_("birth", "Set To", 2), *self.text("revived"), self.wav("returned")])
        for n, s in enumerate(d["sections"], 1):
            if timer and s["life"]:
                self.human([*self.at(n, DONE), self.is_("beat", 8)], [self.my_("lives", "Add", s["life"]), *self.text("life", n=s["life"])])
            if every and how == "stay":      # 좀비 편은 다음 구역에서 떼와 함께 다시 나온다
                spot = next((f"s{n} nest {k}" for k in s["nests"]), None)
                if spot:
                    self.human([*self.at(n, MOVE), self.is_("beat", 6), self.my("state", "At least", RISEN), self.men("At most", 0)],
                               [self.my_("state", "Set To", RISEN), *self.side(False), f'Create Unit("{ME}", "{risen}", 1, "{spot}")', f'Center View("{spot}")', *self.text("revived")])
            elif every and s["revive"]:
                self.human([*self.at(n, DONE), self.is_("beat", 8), self.my("state", "At least", RISEN)],
                           [*back, self.my_("birth", "Set To", 2), *self.text("revived"), self.wav("returned")])
            elif rule["revive"] == "chapter" and s["revive"]:       # 아직 안 진 사람은 모두 새 군인을 받는다. 군인이던 사람은 체력이 찬다
                self.human([*self.at(n, DONE), self.is_("beat", 8), self.my("state", "Exactly", HUMAN)], [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")'])
                self.human([*self.at(n, DONE), self.is_("beat", 8), self.my("state", "Exactly", RISEN)],
                           [*back, self.my_("birth", "Set To", 2), *self.text("revived"), self.wav("returned")])
        if rule["out"] == "defeat":
            gone = self.my("state", "Exactly", OUT)
            self.human([gone], [self.my_("rot", "Add", 1)])
            self.human([gone, self.my("rot", "At least", GONE_T)], ["Defeat()"], keep=False)
            for i, p in enumerate(self.people, 1):
                self.human([self.my("state", "Exactly", OUT, p)], self.text("ally_out", who=i), keep=False)

    def bite(self, back):
        """아군을 bites 명 죽이면 군인으로 돌아온다. 부대의 병사도, 다른 사람의 군인도 친다. 죽인 수는 판 내내 쌓인다."""
        rule, risen, soldier = self.d["death"], self.u["risen"], self.u["soldier"]
        live = [self.my("state", "Exactly", RISEN), self.var("phase", "At least", MOVE), self.var("phase", "At most", FIGHT)]
        if rule["seconds"]:
            self.human(live, [self.my_("rot", "Add", 1)])
            self.human([*live, self.my("rot", "At least", ticks(rule["seconds"]))], [self.my_("rot", "Set To", 0), f'Kill Unit("{ME}", "{risen}")'])
        for k in range(rule["returns"]):
            goal = rule["bites"] * (k + 1)
            ways = [[f'Kill("{ME}", "{soldier}", At least, {goal})']]
            ways += [[*([f'Kill("{ME}", "{soldier}", At least, {goal - n})'] if goal > n else []), f'Kill("{ME}", "{h}", At least, {n})'] for h in self.heroes for n in range(1, goal + 1)]
            for way in ways:
                self.human([self.my("state", "Exactly", RISEN), self.my("bit", "Exactly", k), *way, f'Command("{ME}", "{risen}", At least, 1)'],
                           [*back, self.my_("birth", "Set To", 1), self.my_("bit", "Add", 1), *self.text("returned"), self.wav("returned")])

    def allies(self):
        """부대와 떼가 사람마다 적인지 아군인지 바꾼다. 달라진 때에만 바꾼다."""
        for i, p in enumerate(self.people, 1):
            for cond, flag, army, horde, to in ((self.my("state", "Exactly", RISEN, p), "not set", "Enemy", "Ally", "set"),
                                                (self.my("state", "Exactly", HUMAN, p), "set", "Ally", "Enemy", "clear"), (self.my("state", "Exactly", OUT, p), "set", "Ally", "Enemy", "clear")):
                here = [cond, f'Switch("Switch{i}", {flag})']
                self.army(here, [f'Set Alliance Status("{p}", {army})'])
                self.horde(here, [f'Set Alliance Status("{p}", {horde})', f'Set Switch("Switch{i}", {to})'])

    def vehicle(self):
        car = self.u["vehicle"]
        on_foot = [self.my("state", "Exactly", HUMAN), f'Command("{ME}", "{car}", At most, 0)', self.men()]
        self.each(lambda i: ([f'Bring("{NEUTRAL}", "{car}", "me{i}", At least, 1)', *on_foot, self.var("phase", "At least", MOVE)],
                             [f'Give Units to Player("{NEUTRAL}", "{ME}", "{car}", 1, "me{i}")', *(f'Remove Unit("{ME}", "{u}")' for u in self.heroes), *self.text("board_on"), self.wav("found")]))
        self.each(lambda i: ([f'Deaths("{ME}", "{car}", At least, 1)'],
                             [f'Set Deaths("{ME}", "{car}", Set To, 0)', self.my_("birth", "Set To", 1), *self.boom(f"me{i}"), *self.text("board_off")]))
        if self.d["vehicle"]["crush"] and self.d["small"]:
            self.each(lambda i: ([self.is_("crush", 0), f'Command("{ME}", "{car}", At least, 1)'],
                                 [f'Kill Unit At Location("{HORDE}", "{self.d["foes"][f]}", 1, "me{i}")' for f in self.d["small"]]))

    def skills(self):
        d, car = self.d, self.u.get("vehicle")
        ids = {s["id"]: n for n, s in enumerate(d["sections"], 1)}
        for j, sec in enumerate(self.offers):
            pads = [f'Minimap Ping("item{k}")' for k, s in enumerate(d["skills"]) if s["by"].get("offer") == sec]
            self.human([*self.at(ids[sec], DONE), self.is_("beat", 30)], [*self.text(f"offer {sec}"), *pads])
            self.horde([*self.at(ids[sec], DONE), self.is_("beat", 0)], [self.set_(f"open{j}", 1)])
        for k, s in enumerate(d["skills"]):
            slot, by, once = f"skill{k}", s["by"], []
            if "kills" in by:
                when = [f'Kill("{ME}", "Men", At least, {by["kills"]})']
            elif "section" in by:
                when = [*self.at(ids[by["section"]], DONE), self.is_("beat", 12)]
            else:
                when = [self.men(where=f"item{k}"), self.my("state", "Exactly", HUMAN)]
                if "offer" in by:
                    j = self.offers.index(by["offer"])
                    when += [self.var(f"open{j}", "At least", 1), self.my(f"offer{j}", "Exactly", 0)]
                    once = [self.my_(f"offer{j}", "Set To", 1)]
            classes = [self.heroes.index(u) for u in s["for"]]
            to = [self.my_("class", "Set To", self.heroes.index(s["to"])), self.my_("swap", "Set To", 1)] if s["kind"] == "unit" else []
            now = [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")'] if s["kind"] == "heal" and not s["every"] else []
            for c in [None] if len(classes) == len(self.heroes) else classes:
                mine = [self.my("class", "Exactly", c)] if c is not None else []
                self.human([*when, *mine, self.my(slot, "Exactly", 0)], [self.my_(slot, "Set To", 1), *once, *to, *now, *self.text(f"skill {k}"), self.wav("found")])
            if s["kind"] == "ally" and not s["every"]:
                self.each(lambda i: ([self.my(slot, "Exactly", 1)], [self.my_(slot, "Set To", 2), f'Create Unit("{ARMY}", "{self.u["soldier"]}", {s["power"]}, "me{i}")']))
            if s["every"]:
                self.repeat(k, s, slot)
        if any(s["kind"] == "unit" for s in d["skills"]):      # 차에 타고 있으면 내린 뒤에 바뀐다
            self.human([self.my("swap", "Exactly", 1), self.my("state", "Exactly", HUMAN), *([f'Command("{ME}", "{car}", At most, 0)'] if car else []), self.men()],
                       [*(f'Remove Unit("{ME}", "{u}")' for u in self.heroes), self.my_("birth", "Set To", 1), self.my_("swap", "Set To", 0)])

    def repeat(self, k, s, slot):
        """몇 초마다 저절로 나가는 기술."""
        live = [self.my("state", "Exactly", HUMAN), self.var("phase", "At least", MOVE), self.var("phase", "At most", DONE)]
        again = self.my_(slot, "Set To", 1)
        self.human([*live, self.my(slot, "At least", 1)], [self.my_(slot, "Add", 1)])
        full = [*live, self.my(slot, "At least", ticks(s["every"]) + 1)]
        if s["kind"] == "heal":
            self.human(full, [again, f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")'])
        elif s["kind"] == "guard":
            self.human(full, [again, f'Set Invincibility("{ME}", "Men", "Anywhere", enabled)'])
            self.human([self.my(slot, "Exactly", ticks(s["power"]) + 1)], [f'Set Invincibility("{ME}", "Men", "Anywhere", disabled)'])
        elif s["kind"] == "ally":            # 부대가 끝없이 불어나지 않게 40기에서 멈춘다
            self.each(lambda i: ([*full, f'Command("{ARMY}", "{self.u["soldier"]}", At most, {max(0, 40 - s["power"])})'],
                                 [again, f'Create Unit("{ARMY}", "{self.u["soldier"]}", {s["power"]}, "me{i}")']))
        else:                                # 둘레에 있는 작은 적 한 종류를 power 마리까지. 적이 없으면 나가지 않고 기다린다
            for f in self.d["small"]:
                foe = self.d["foes"][f]
                self.each(lambda i: ([*full, f'Bring("{HORDE}", "{foe}", "near{i}", At least, 1)'],
                                     [again, *self.boom(f"near{i}"), f'Kill Unit At Location("{HORDE}", "{foe}", {s["power"]}, "near{i}")']))

    # --- 구역 ---
    def spawn(self, conds, foe, pair, where):
        """떼 한 무리를 적어 둔다. 같은 때 나오는 것은 pour 가 한 트리거로 묶는다."""
        self.due.setdefault(tuple(conds), []).append((self.d["foes"][foe], pair, where))

    def pour(self):
        """P8 이 떼를 만든다. 혼자일 때의 수를 내고, 지금 게임에 남은 사람(party)이 많을수록 더 낸다."""
        top = len(self.people)
        for conds, rows in self.due.items():
            had = [0] * len(rows)
            for k in range(1, top + 1) if self.d["headcount"]["on"] else [top]:
                now = [count(self.d, pair, k) for _u, pair, _w in rows]
                more = [(u, n - h, where) for (u, _p, where), n, h in zip(rows, now, had) if n > h]
                if more:
                    self.horde([*conds, *([self.var("party", "At least", k)] if self.d["headcount"]["on"] and k > 1 else [])],
                               [f'Create Unit("{HORDE}", "{u}", {n}, "{where}")' for u, n, where in more])
                had = now
        self.due = {}

    def section(self, n, s):
        u, name = self.u, lambda k: f"s{n} {k}"
        move, fight, done = (self.at(n, p) for p in (MOVE, FIGHT, DONE))
        first = [self.is_("beat", 0)]
        fork = next((f for f in self.d["options"]["forks"] if f["section"] == s["id"]), None)

        # 들어설 때
        self.human(move + first, [*self.text("goal", s), self.wav("start"), f'Minimap Ping("{name("stop")}")'])
        for i, (foe, count, _at) in enumerate(s["sleepers"]):
            self.spawn(move + first, foe, count, name(f"sleep{i}"))
        go = self.go_to("cargo" if "cargo" in s else name("stop"))
        if fork:
            self.fork(n, s, fork, go, name)
        elif self.troop:
            self.army([*self.at(n, MOVE, FIGHT), self.is_("pulse", 1)], go)
            self.army(move + first, go)
        # trip 을 밟으면. 길을 비껴 trip 을 안 밟고 와도 stop 에 서면 시작한다. 안 그러면 판이 멈춘다
        self.human([*move, self.men(where=name("trip"))], [self.set_("tripped", 1)])
        if self.lead:
            for spot in ("trip", "stop"):
                self.army([*move, f'Bring("{ARMY}", "{self.lead}", "{name(spot)}", At least, 1)'], [self.set_("tripped", 1)])
            self.army([*self.at(n, MOVE, FIGHT), f'Bring("{ARMY}", "{self.lead}", "{name("stop")}", At least, 1)'], [self.set_("here", 1)])
        alone = [f'Command("{ARMY}", "{self.lead}", At most, 0)'] if self.lead else []
        self.human([*self.at(n, MOVE, FIGHT), *alone, self.men(where=name("stop"))], [self.set_("here", 1), self.set_("tripped", 1)])
        at_once = "trip" not in s and (s["kind"] == "run" or "cargo" in s and "at" not in s["cargo"])      # 달리기와 이어 가는 호위는 바로 시작한다
        self.horde([*move, *([] if at_once else [self.is_("tripped", 1)]), self.var("beat", "At least", 2)], [self.set_("go", FIGHT)])
        begin = self.text("begin", s)
        if begin or s["waves"]:
            self.human(fight + first, [*begin, self.wav("ambush")])

        # 떼
        for t, foe, count, spot, way in s["waves"]:
            here = [*fight, self.is_("beat", ticks(t))] + ([self.is_("way", 1 + "ab".index(way))] if way else [])
            where = {"@lead": "hq", "@people": "feet"}.get(spot) or (name(f"target{spot[1:]}") if spot[0] == "#" else name(f"nest {spot}"))
            if spot[0] == "#":
                here.append(f'Bring("{HORDE}", "{s["targets"][int(spot[1:])][0]}", "{where}", At least, 1)')
            self.spawn(here, foe, count, where)
        self.pour()
        if s["loop"]:
            self.horde([*fight, self.var("beat", "At least", ticks(s["loop"]))], [self.set_("beat", 1)])
        self.hunt(s, fight, name)
        self.things(s, name)
        end = self.set_("go", DONE)
        getattr(self, s["kind"])(n, s, name, fight, first, end)

        # 끝났을 때
        self.human(done + first, [*self.text("done", s), self.wav("done")] + (["Set Countdown Timer(Set To, 0)"] if "seconds" in s else []))
        clean = [f'Kill Unit("{HORDE}", "Men")'] if s["clear"] else []
        if "gate" in s:
            clean += self.boom(name("gate"), 2) + self.clear(u["wall"], name("gate"), "Kill")
        if clean:
            self.horde(done + first, clean)
        if "muster" in s:                    # 한 바퀴에 한 명씩, 정한 수가 될 때까지 채운다. 이미 많으면 안 온다
            self.army([*done, self.var("beat", "At least", 10), f'Command("{ARMY}", "{u["soldier"]}", At most, {s["muster"] - 1})'],
                      [f'Create Unit("{ARMY}", "{u["soldier"]}", 1, "{name("stop")}")'])
        if s["mend"]:
            self.army([*done, self.is_("beat", 1)], [f'Modify Unit Hit Points("{ARMY}", "Men", 100, 0, "Anywhere")'])

    def hunt(self, s, fight, name):
        """떼가 누구를 쫓나. 시계 6초마다 다시 시킨다."""
        if s["hunt"] == "stay":
            return
        prize = name("guard") if "guard" in s else "cargo" if "cargo" in s else "hq"
        a, b = {"mix": (prize, "feet"), "lead": ("hq", "hq"), "people": ("feet", "feet"), "guard": (prize, prize)}[s["hunt"]]
        for beat, to in ((1, a), (PULSE // 2, b)):
            if s["kind"] == "seek":          # 물건을 지키는 적은 그대로 두고, 떼가 나오는 곳의 적만 보낸다
                for nest in s["nests"]:
                    spot = name(f"nest {nest}")
                    self.horde([*fight, self.is_("pulse", beat), f'Bring("{HORDE}", "Men", "{spot}", At least, 1)'], [f'Order("{HORDE}", "Men", "{spot}", "{to}", attack)'])
            else:
                self.horde([*fight, self.is_("pulse", beat)], [f'Order("{HORDE}", "Men", "Anywhere", "{to}", attack)'])

    def things(self, s, name):
        """길에 놓인 것."""
        u, mine = self.u, [self.my("state", "Exactly", HUMAN), self.var("phase", "At least", MOVE)]
        for i, _p in enumerate(s["kits"]):
            self.human([self.men(where=name(f"kit{i}")), *mine], [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")', *self.text("kit"), self.wav("found")], keep=False)
        bosses = {b["foe"] for q in self.d["sections"] for b in q["bosses"]}
        for i, _p in enumerate(s["barrels"]):
            spot = name(f"barrel{i}")
            self.horde([f'Bring("{NEUTRAL}", "{u["barrel"]}", "{spot}", Exactly, 0)', self.var("phase", "At least", MOVE)],
                       self.boom(spot, 2) + [f'Kill Unit At Location("{HORDE}", "{f}", All, "{spot}")' for k, f in self.d["foes"].items() if k not in bosses], keep=False)
        for i, (_x, _y, count, unit) in enumerate(s["people"]):
            spot = name(f"people{i}")
            self.human([self.men(where=spot), *mine, f'Bring("{NEUTRAL}", "{u["civilian"]}", "{spot}", At least, 1)'],
                       [f'Give Units to Player("{NEUTRAL}", "{ARMY}", "{u["civilian"]}", All, "{spot}")', f'Remove Unit At Location("{ARMY}", "{u["civilian"]}", All, "{spot}")', f'Create Unit("{ARMY}", "{unit}", {count}, "{spot}")',
                        *(f'Order("{ARMY}", "{unit}", "{spot}", "hq", {"move" if meek(unit) else "attack"})',), *self.text("rescued", n=count), self.wav("found")])

    def march(self, n, s, name, fight, first, end):
        here = [*fight, self.is_("here", 1)]
        if s["end"] == "arrive":
            self.horde([*here, self.var("beat", "At least", 8)], [end])
            return
        self.horde([*here, self.var("beat", "At least", last_wave(s) + 24), f'Command("{HORDE}", "Men", At most, 3)'], [end])
        self.horde([*here, self.var("beat", "At least", limit(s))], [end])

    def seek(self, n, s, name, fight, first, end):
        find = self.u["find"]
        for i, _p in enumerate(s["finds"]):
            spot = name(f"find{i}")
            left = f'Bring("{keeper(self.d, find)}", "{find}", "{spot}", At least, 1)'
            # 안 가 본 곳은 검게 가려져 있다. 남은 자리를 싸움이 시작될 때와 떼가 한 바퀴 돌 때마다 미니맵에 알린다
            self.human([*fight, self.is_("beat", 2), left], [f'Minimap Ping("{spot}")'])
            self.human([*fight, self.men(where=spot), self.my("state", "Exactly", HUMAN), left],
                       [*self.clear(find, spot), f'Remove Unit At Location("{self.props}", "{MARKS["find"]}", All, "{spot}")',
                        self.put("found", "Add", 1), self.set_("news", 3)])
        self.human([*fight, self.is_("news", 4)], [self.wav("found")])
        for f in range(1, s["need"]):
            self.human([*fight, self.is_("news", 4), self.is_("found", f)], self.text("found", s, found=f, need=s["need"]))
        self.horde([*fight, self.var("found", "At least", s["need"])], [end])

    def hold(self, n, s, name, fight, first, end):
        self.human(fight + first, [f'Set Countdown Timer(Set To, {s["seconds"]})'])
        self.horde([*fight, self.var("beat", "At least", 16), "Countdown Timer(At most, 0)"], [end])
        if "guard" in s:
            self.protect(n, s["guard"]["unit"], name("guard"))

    def protect(self, n, unit, where):
        """싸우는 동안에만 부서지고, 부서지면 진다."""
        first = [self.is_("beat", 0)]
        self.army(self.at(n, FIGHT) + first, [f'Set Invincibility("{ARMY}", "{unit}", "{where}", disabled)', f'Set Deaths("{ARMY}", "{unit}", Set To, 0)'])
        self.horde([*self.at(n, FIGHT), f'Deaths("{ARMY}", "{unit}", At least, 1)'], [self.set_("go", LOST), self.set_("why", BY_GUARD)])
        self.army(self.at(n, DONE) + first, [f'Set Invincibility("{ARMY}", "{unit}", "{where}", enabled)'])

    def boss(self, n, s, name, fight, first, end):
        for i, b in enumerate(s["bosses"]):
            unit = self.d["foes"][b["foe"]]
            born = [f'Set Deaths("{HORDE}", "{unit}", Set To, 0)', f'Create Unit("{HORDE}", "{unit}", 1, "{name(f"den{i}")}")']
            few = b["from"] if self.d["headcount"]["on"] else 1
            self.horde([*self.at(n, MOVE), *first, *([self.var("party", "At least", few)] if few > 1 else [])], born)
            if few > 1:                      # 사람이 적어 안 나온 보스는 이미 잡은 것으로 친다
                self.horde([*self.at(n, MOVE), *first, self.var("party", "At most", few - 1)], [f'Set Deaths("{HORDE}", "{unit}", Set To, 1)'])
        self.horde([*fight, *(f'Deaths("{HORDE}", "{self.d["foes"][b["foe"]]}", At least, 1)' for b in s["bosses"])], [end])

    def escort(self, n, s, name, fight, first, end):
        unit, both = s["cargo"]["unit"], self.at(n, MOVE, FIGHT)
        send = lambda to: f'Order("{ARMY}", "{unit}", "Anywhere", "{to}", move)'
        self.army([*both, f'Command("{ARMY}", "{unit}", At least, 1)'], [f'Move Location("{ARMY}", "{unit}", "Anywhere", "cargo")'])
        if s["cargo"]["push"]:               # 사람이 곁에 있던 동안에만 간다. 시계 2초마다 다시 본다
            self.human([*fight, self.men(where="cargo"), self.my("state", "Exactly", HUMAN)], [self.set_("push", 1)])
            self.army([*fight, self.is_("step", 0), self.is_("push", 1)], [send(name("stop"))])
            self.army([*fight, self.is_("step", 0), self.is_("push", 0)], [send("cargo")])
            self.horde([*fight, self.is_("step", 1)], [self.set_("push", 0)])
        else:
            self.army([*fight, self.is_("step", 0)], [send(name("stop"))])
        self.protect(n, unit, "cargo")
        self.horde([*fight, self.var("beat", "At least", 8), f'Bring("{ARMY}", "{unit}", "{name("stop")}", At least, 1)'], [end])

    def raze(self, n, s, name, fight, first, end):
        for i, (unit, _x, _y) in enumerate(s["targets"]):
            spot = name(f"target{i}")
            self.horde([*self.at(n, MOVE), *first], [f'Set Invincibility("{HORDE}", "{unit}", "{spot}", disabled)'])
            self.human([*fight, self.is_("beat", 2), f'Bring("{HORDE}", "{unit}", "{spot}", At least, 1)'], [f'Minimap Ping("{spot}")'])
        self.horde([*fight, *(f'Bring("{HORDE}", "{t[0]}", "{name(f"target{i}")}", Exactly, 0)' for i, t in enumerate(s["targets"]))], [end])

    def run(self, n, s, name, fight, first, end):
        out = [*fight, self.my("state", "Exactly", HUMAN), self.men("Exactly", 0, name("stop"))]
        self.human(fight + first, [f'Set Countdown Timer(Set To, {s["seconds"]})'])
        self.human(out, [self.set_("away", 1)])
        # 들어온 군인이 하나는 있어야 한다. 좀비가 된 사람만 남았으면 끝난 것이 아니다
        self.human([*fight, self.my("state", "Exactly", HUMAN), self.men(where=name("stop"))], [self.set_("inside", 1)])
        self.horde([*fight, self.var("beat", "At least", 16), self.is_("away", 0), self.is_("inside", 1)], [end])
        up = [*fight, self.var("beat", "At least", 16), "Countdown Timer(At most, 0)"]
        if s["late"] == "lose":
            for miss in (self.is_("away", 1), self.is_("inside", 0)):
                self.horde([*up, miss], [self.set_("go", LOST), self.set_("why", BY_LATE)])
            return
        # 못 온 사람만 쓰러진다. 한 바퀴 뒤에 남은 사람이 있으면 넘어간다
        gone = [f'Remove Unit("{ME}", "{x}")' for x in [*self.heroes, *([self.u["vehicle"]] if self.cars else [])]]
        self.human([*out, self.is_("late", 1)], [*gone, self.my_("state", "Set To", OUT), *self.text("down")])
        self.horde([*fight, self.is_("late", 2), self.is_("inside", 1)], [end])
        self.horde([*fight, self.is_("late", 2), self.is_("inside", 0)], [self.set_("go", LOST), self.set_("why", BY_ALL)])
        self.horde([*fight, self.is_("late", 1)], [self.set_("late", 2)])
        self.horde([*up, self.is_("late", 0)], [self.set_("late", 1)])

    def fork(self, n, s, fork, go, name):
        """갈림길. way 는 0 아직, 1·2 고른 길. past 는 거쳐 갈 곳을 지났나. 아무도 안 고르면 둘째 길로 간다."""
        move, live = self.at(n, MOVE), self.at(n, MOVE, FIGHT)
        self.human([*move, self.is_("beat", 12)], [*self.text(f"ask {s['id']}"), *(f'Minimap Ping("{name(f"fork {k}")}")' for k in "ab")])
        for i, key in enumerate("ab", 1):
            via, gift = name(f"via {key}"), fork["ways"][key].get("gift")
            self.human([*move, self.is_("way", 0), self.var("beat", "At least", 12), self.men(where=name(f"fork {key}")), self.my("state", "Exactly", HUMAN)],
                       [self.set_("way", i), self.set_("news", 4 + i)])
            self.human([self.is_("stage", n), self.is_("news", 7 + i)], [*self.text(f"way {s['id']} {key}"), self.wav("found")])
            self.army([*live, self.is_("way", i), self.is_("past", 0), self.is_("pulse", 1)], self.go_to(via))
            self.army([*live, self.is_("way", i), self.is_("past", 0), f'Bring("{ARMY}", "{self.lead}", "{via}", At least, 1)'],
                      [self.set_("past", 1), *([f'Create Unit("{ARMY}", "{gift[0]}", {gift[1]}, "{via}")'] if gift else []), *go])
        self.army([*live, self.is_("past", 1), self.is_("pulse", 1)], go)
        self.horde([*move, self.is_("way", 0), self.var("beat", "At least", ticks(fork["wait"]))], [self.set_("way", 2), self.set_("news", 6)])
        self.horde([*self.at(n, FIGHT), self.is_("way", 0)], [self.set_("way", 2), self.set_("news", 6)])

    # --- 늘 도는 것 ---
    def common(self):
        self.human([], [self.put("heads", "Add", 1)])         # 지금 게임에 있는 사람. 죽어서 기다리거나 구경하는 사람도 센다
        # 함께 이긴 사람은 한 바퀴에 같이 이긴다. 끝까지 좀비 편이 된 사람은 반대로 이기고 진다
        stay = self.d["death"]["as"] == "stay"
        for phase, us, them in ((LOST, "Defeat()", "Victory()"), (WON, "Victory()", "Defeat()")):
            over = [self.is_("phase", phase), self.is_("beat", END_T)]
            self.human(over + ([self.my("joined", "Exactly", 0)] if stay else []), [us], keep=False)
            if stay:
                self.human(over + [self.my("joined", "At least", 1)], [them], keep=False)
        for why, key in ((BY_LEAD, "lost_commander"), (BY_GUARD, "lost_guard"), (BY_ALL, "lost_all"), (BY_LATE, "lost_late"), (BY_FEW, "lost_below")):
            self.human([self.is_("phase", LOST), self.is_("beat", 0), self.is_("why", why)], [*self.text(key), self.wav("lose")], keep=False)
        self.human([self.is_("phase", WON), self.is_("beat", 0)], [*self.text("won"), self.wav("win")], keep=False)

    def flow(self):
        """단계 넘기기. P8 의 맨 끝에서 한 바퀴에 한 번만 돈다."""
        end, last, d = [], len(self.d["sections"]), self.d

        def sys(conds, acts):
            end.append(trig([HORDE], conds, acts))
        live = [self.var("phase", "At least", MOVE), self.var("phase", "At most", DONE)]
        if d["crew"] == "pick":
            sys([self.is_("phase", INTRO), self.var("beat", "At least", 40), self.is_("choosing", 0)], [self.set_("go", MOVE)])
        sys([self.is_("phase", INTRO), self.var("beat", "At least", ticks(d["pick"]["seconds"]) if d["crew"] == "pick" else INTRO_T)], [self.set_("go", MOVE)])
        sys([self.is_("phase", DONE), self.var("beat", "At least", DONE_T), self.var("stage", "At most", last - 1)], [self.set_("go", MOVE)])
        sys([self.is_("phase", DONE), self.var("beat", "At least", DONE_T), self.is_("stage", last)], [self.set_("go", WON)])
        if d["lose"]["commander"]:
            sys([*live, f'Deaths("{ARMY}", "{self.u["commander"]}", At least, 1)'], [self.set_("go", LOST), self.set_("why", BY_LEAD)])
        if d["lose"]["below"]:
            unit, n = d["lose"]["below"]
            sys([*live, f'Command("{ARMY}", "{unit}", At most, {n - 1})'], [self.set_("go", LOST), self.set_("why", BY_FEW)])
        sys([*live, self.var("phase", "At most", FIGHT), self.is_("alive", 0), self.var("beat", "At least", 4), self.is_("go", 0)],
            [self.set_("go", LOST), self.set_("why", BY_ALL)])
        for k in range(1, len(self.people) + 1):
            sys([self.is_("heads", k)], [self.set_("party", k)])
        zero = ["heads", "alive", "here", "away", "inside", "choosing"]
        sys([], [*(self.set_(k, 0) for k in zero), *(self.put(k, "Add", 1) for k in ("beat", "pulse", "crush", "step"))])
        sys([self.var("pulse", "At least", PULSE)], [self.set_("pulse", 0), self.put("prey", "Add", 1)])
        sys([self.is_("seen", 0)], [self.put("prey", "Add", 1)])       # 그 자리가 비었거나 쓰러졌다
        sys([], [self.set_("seen", 0)])
        sys([self.var("prey", "At least", len(self.people))], [self.set_("prey", 0)])
        sys([self.var("step", "At least", STEP)], [self.set_("step", 0)])
        if d["vehicle"]["crush"]:
            sys([self.var("crush", "At least", max(1, round(CLOCK / d["vehicle"]["crush"])))], [self.set_("crush", 0)])
        # 소식: 사람 트리거가 적은 값은 이번 바퀴에 앞사람이 못 보므로 다음 바퀴에 한 번만 알린다
        for k in (2, 4, 8, 9):
            sys([self.is_("news", k)], [self.set_("news", 0)])
        for a, b in ((1, 2), (3, 4), (5, 8), (6, 9)):
            sys([self.is_("news", a)], [self.set_("news", b)])
        for p in (MOVE, FIGHT, DONE, WON, LOST):
            acts = [self.set_("phase", p), self.set_("go", 0), self.set_("beat", 0)]
            if p == MOVE:
                acts += [self.put("stage", "Add", 1), *(self.set_(k, 0) for k in ("tripped", "found", "way", "past", "late", "push"))]
            sys([self.is_("go", p)], acts)
        self.end = end
