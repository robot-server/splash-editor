"""돌아가며 판을 만들고 다 같이 깨는 트리거. 수치·글·자리는 모두 설계에서 받는다.

한 바퀴에서 사람(P1~P6)의 트리거가 먼저, P8(진행을 맡은 컴퓨터)의 트리거가 나중에 돈다. 맵의 상태(main)는
P8 목록 맨 끝에서만 바뀌므로 '한 바퀴짜리' 상태에서는 사람 쪽 트리거가 꼭 한 번씩만 돈다.
사람마다 다른 트리거는 그 사람이 있을 때만 돈다. 그래서 빈자리에는 유닛이 아예 생기지 않는다.
"""
from __future__ import annotations

import re

from ground import KINDS, SIDES, arena, ring_names, scmap, start

ME, HOST = "Current Player", "Player 8"
KEEPER, LEFT = "Player 7", "Player 12"       # 공방과 견본을 맡는 중립 자리, 나간 사람의 유닛이 가는 자리(여기에는 유닛을 만들 수 없다)
CIV, MARK, FEEDER = "Terran Civilian", "Terran Beacon", "Yggdrasill (Overlord)"

SUPPLY = {"Terran": "Terran Supply Depot", "Protoss": "Protoss Pylon", "Zerg": FEEDER}

# 맵의 상태. (한) 은 한 바퀴만 머문다.
(BOOT, PICK, OPEN, MAKE, LATE, SHUT, DEAL, READY, FIGHT, TIMEUP, COUNT, TALLY, REST, CLEAN, CHECK, JUDGE,
 ENDING) = range(17)                                          # OPEN LATE SHUT TIMEUP COUNT TALLY CLEAN CHECK JUDGE (한)
STATES = ("BOOT PICK OPEN MAKE LATE SHUT DEAL READY FIGHT TIMEUP COUNT TALLY REST CLEAN CHECK JUDGE ENDING").split()
BEAT = 12                    # 이만큼의 바퀴 동안 소식이 없으면 나간 사람으로 본다
MARCH = 5                    # 적에게 공격 명령을 다시 내리는 간격 (시계 숫자)
FOLK = 50000                 # 예산이 없는 판에서 만드는 사람에게 주는 미네랄
CLEARED, FAILED, GONE = 1, 2, 3                               # done 의 값
WON, LOST, TIED = 1, 2, 3                                     # won 의 값

# 값을 적어 두는 죽음 수. 모두 컴퓨터(P8) 칸에 둔다. P9~P12 와 사람이 없거나 나간 자리에 적는 것은 게임이 무시한다.
# P8 이 가질 수 없는 영웅과 건물만 쓴다. P8 은 명단의 적 유닛만 가지므로 죽어서 값이 저절로 오르는 일이 없다.
HEROES = ("Sarah Kerrigan (Ghost)", "Alan Schezar (Goliath)", "Jim Raynor (Vulture)", "Jim Raynor (Marine)",
          "Tom Kazansky (Wraith)", "Magellan (Science Vessel)", "Edmund Duke (Tank Mode)", "Edmund Duke (Siege Mode)",
          "Arcturus Mengsk (Battlecruiser)", "Hyperion (Battlecruiser)", "Norad II (Battlecruiser)", "Gui Montag (Firebat)",
          "Infested Kerrigan (Infested Terran)", "Unclean One (Defiler)", "Hunter Killer (Hydralisk)",
          "Devouring One (Zergling)", "Kukulza (Mutalisk)", "Kukulza (Guardian)", "Torrasque (Ultralisk)",
          "Zeratul (Dark Templar)", "Fenix (Zealot)", "Fenix (Dragoon)", "Tassadar (Templar)", "Mojo (Scout)",
          "Warbringer (Reaver)", "Gantrithor (Carrier)", "Danimoth (Arbiter)", "Aldaris (Templar)", "Artanis (Scout)",
          "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Matriarch (Queen)", "Infested Duran",
          "Tassadar/Zeratul (Archon)", "Zerg Extractor", "Zerg Creep Colony")
BUILDINGS = ("Terran Command Center", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Supply Depot", "Terran Refinery",
             "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Control Tower",
             "Terran Science Facility", "Terran Covert Ops", "Terran Physics Lab", "Terran Machine Shop", "Terran Engineering Bay",
             "Terran Armory", "Terran Missile Turret", "Terran Bunker", "Protoss Nexus", "Protoss Robotics Facility",
             "Protoss Pylon", "Protoss Assimilator", "Protoss Observatory", "Protoss Gateway", "Protoss Photon Cannon",
             "Protoss Citadel of Adun", "Protoss Cybernetics Core", "Protoss Templar Archives", "Protoss Forge", "Protoss Stargate",
             "Protoss Fleet Beacon", "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Protoss Shield Battery",
             "Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den", "Zerg Defiler Mound",
             "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Evolution Chamber", "Zerg Ultralisk Cavern", "Zerg Spire",
             "Zerg Spawning Pool")
MOST_ROSTER, MOST_MEN = 20, 6
MAIN_VARS = ("main", "goto", "maker", "turns", "lone", "board", "ground", "flip", "mine", "foes", "left", "play",
             "someone", "alive", "here", "top", "march", "tops")
MEN_VARS = ("beat", "my", "done", "won")                      # 사람마다 하나씩. 그 사람이 나가도 진행이 읽고 고칠 수 있다
VARS = {name: (HOST, unit) for name, unit in zip(
    MAIN_VARS + tuple(f"{v}{n}" for v in ("m", "f") for n in range(MOST_ROSTER))
    + tuple(f"{v} {p}" for v in MEN_VARS for p in range(1, MOST_MEN + 1)), HEROES + BUILDINGS)}
assert len(VARS) == len(MAIN_VARS) + 2 * MOST_ROSTER + len(MEN_VARS) * MOST_MEN
MINE = "@"                   # 트리거 주인 자신의 값. add 가 주인마다 따로 적는다


def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def slot(name: str, who: str | None = None) -> tuple[str, str]:
    if name not in MEN_VARS:
        return VARS[name]
    return VARS[f"{name} {who[-1]}"] if who else (MINE, name)


def var(name: str, n: int, how: str = "Exactly", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Deaths("{owner}", "{unit}", {how}, {n})'


def put(name: str, n: int, how: str = "Set To", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Set Deaths("{owner}", "{unit}", {how}, {n})'


def has(who: str, unit: str, at: str, how: str, n: int) -> str:
    return f'Bring("{who}", "{unit}", "{at}", {how}, {n})'


def life(how: str, n: int, who: str = ME) -> str:
    return f'Score("{who}", Custom, {how}, {n})'


def move(who: str, unit: str, a: str, b: str, n="All") -> str:
    return f'Move Unit("{who}", "{unit}", {n}, "{a}", "{b}")'


def drop(who: str, unit: str, at: str, n="All") -> str:
    return f'Remove Unit At Location("{who}", "{unit}", {n}, "{at}")'


def kill(who: str, unit: str, at: str) -> str:
    return f'Kill Unit At Location("{who}", "{unit}", All, "{at}")'


def make(who: str, unit: str, n: int, at: str) -> str:
    return f'Create Unit("{who}", "{unit}", {n}, "{at}")'


def give(a: str, b: str, unit: str, at: str) -> str:
    return f'Give Units to Player("{a}", "{b}", "{unit}", All, "{at}")'


CLOCK_OUT = "Countdown Timer(At most, 0)"


class Script:
    def __init__(self, design: dict, units: dict, shop: list[dict]):
        self.d, self.shop, self.text_of = design, shop, design["text"]
        self.men = [f"Player {p}" for p in range(1, design["people"] + 1)]
        self.facts = {u: units["units"][u] for u in design["roster"]}
        self.roster, self.r = list(design["roster"]), design["rules"]
        self.boards = design["solo"]["boards"]
        self.fill = {"lives": self.r["lives"], "cap": self.r["cap"], "make": self.r["make"], "fight": self.r["fight"],
                     "ready": self.r["ready"], "max_turns": self.r["max_turns"], "boards": len(self.boards)}
        # 공방의 건물과 인구. 종류마다 따로 넘겨야 버튼 검사가 무엇을 갖게 되는지 안다
        self.goods = list(dict.fromkeys([b["unit"] for b in shop] + [b["addon"] for b in shop if b["addon"]]
                                        + [SUPPLY[b["unit"].split()[0]] for b in shop]))
        self.zerg = any(b["unit"] == "Zerg Hive" for b in shop)
        self.eggs = [f["egg"] for f in self.facts.values() if f.get("egg")]
        self.out: list[str] = []

    def add(self, owners, when, do, keep=True) -> None:
        owners = [owners] if isinstance(owners, str) else owners
        if any(f'"{MINE}"' in x for x in when + do):          # 자기 값을 쓰면 주인마다 한 벌씩
            for man in owners:
                mine = lambda x: re.sub(rf'"{MINE}", "(\w+)"', lambda m: '"{}", "{}"'.format(*slot(m[1], man)), x)
                self.add(man, [mine(x) for x in when], [mine(x) for x in do], keep)
            return
        do = do + (["Preserve Trigger()"] if keep else [])
        if len(when) > 16 or len(do) > 64:
            raise ValueError("트리거 하나에 조건 16개, 액션 64개까지만 들어갑니다")
        self.out.append("Trigger(" + ",".join(f'"{o}"' for o in owners) + "){\nConditions:\n"
                        + "".join(f"\t{c};\n" for c in when) + "\nActions:\n"
                        + "".join(f"\t{a};\n" for a in do) + "}")

    def say(self, key: str, **kw) -> str:
        return f'Display Text Message(Always Display, "{esc(self.text_of["messages"][key].format(**self.fill, **kw))}")'

    def color(self, p: int) -> str:
        return self.text_of["colors"][p - 1]

    # --- 사람 쪽 ---

    def people(self) -> None:
        add = self.add
        add(self.men, ["Always()"], [f'Set Alliance Status("{q}", Ally)' for q in self.men] + [f'Set Alliance Status("{HOST}", Enemy)',
            f'Set Score("{ME}", Set To, {self.r["lives"]}, Custom)',
            f'Set Mission Objectives("{esc(self.text_of["objectives"].format(**self.fill))}")'], keep=False)
        self.open_turn()
        self.workshop()
        self.close_turn()
        self.play()
        self.score()
        add(self.men, ["Always()"], [put("beat", BEAT), put("here", 1, "Add")])                 # 늘 맨 끝

    def open_turn(self) -> None:
        """만들 차례가 된 사람에게 공방을 통째로 넘긴다."""
        add, here = self.add, var("main", OPEN)
        add(self.men, [here], [put("my", 0), put("done", 0), f'Set Resources("{ME}", Set To, 0, ore and gas)',
                          f'Set Alliance Status("{HOST}", Enemy)', 'Center View("yard")'])
        for p, man in enumerate(self.men, 1):
            add(man, [here, var("maker", p)], [
                put("my", 1), kill(KEEPER, "Zerg Larva", "hall"), *(give(KEEPER, ME, u, "hall") for u in self.goods),
                f'Set Resources("{ME}", Set To, {FOLK}, ore)', move(ME, CIV, "seats", "console"), self.say("your_turn")])
            add([m for m in self.men if m != man], [here, var("maker", p)], [self.say("their_turn", color=self.color(p))])
        add(self.men, [here, var("lone", 1), var("board", 1), life("Exactly", self.r["lives"])], [self.say("solo_rule")])
        for n, b in enumerate(self.boards, 1):
            foe = " + ".join(f"{self.text_of['names'][u]} {k}" for u, k in b["foe"].items())
            add(self.men, [here, var("lone", 1), var("board", n)], [
                f'Set Resources("{ME}", Set To, {b["purse"]}, ore)', self.say("solo_board", n=n, name=b["name"], foe=foe, purse=b["purse"])])

    def workshop(self) -> None:
        """공방: 유닛을 뽑고, 마당에서 왼쪽이나 오른쪽 칸으로 걸어가게 해 판을 짠다."""
        on, mine = [var("main", MAKE), var("my", 1)], self.roster
        add = lambda when, do: self.add(self.men, on + when, do)
        add([], [move(ME, u, "shop", "yard") for u in mine] + [move(ME, e, "shop", "yard") for e in self.eggs]
            + [kill(ME, "Buildings", "shop air")]
            + ([move(ME, FEEDER, "hall", "supply")] if self.zerg else []))
        for b in self.shop:                              # 띄운 건물은 죽이고 새로 세운다. 떨어진 애드온도 함께 새로 붙인다
            if b.get("lifts"):
                add([has(ME, b["unit"], b["name"], "Exactly", 0)],
                    ([kill(ME, b["addon"], b["name"] + " addon")] if b.get("addon") else []) + [make(ME, b["unit"], 1, b["name"])])
        cap = self.r["cap"]
        for side, pad, pen, total, letter in (("mine", "pad mine", "pen mine", "mine", "m"), ("foe", "pad foe", "pen foe", "foes", "f")):
            room = [] if side == "mine" else [var("lone", 0)]
            if side == "foe":
                add([var("lone", 1), has(ME, "Men", pad, "At least", 1)], [move(ME, "Men", pad, "yard"), self.say("foe_fixed")])
                for u in mine:
                    if not self.facts[u]["foe"]:
                        add([has(ME, u, pad, "At least", 1)], [move(ME, u, pad, "yard"), self.say("not_foe")])
            add(room + [has(ME, "Men", pad, "At least", 1), var(total, cap, "At least")], [move(ME, "Men", pad, "yard"), self.say("full")])
            for n, u in enumerate(mine):
                if side == "mine" or self.facts[u]["foe"]:
                    add(room + [has(ME, u, pad, "At least", 1), var(total, cap - 1, "At most")],
                        [drop(ME, u, pad, 1), put(f"{letter}{n}", 1, "Add"), put(total, 1, "Add"), make(KEEPER, u, 1, pen)])
        self.buttons(add)

    def wipe(self, letter: str, total: str, pen: str) -> list[str]:
        return [put(total, 0)] + [put(f"{letter}{n}", 0) for n in range(len(self.roster))] + [drop(KEEPER, u, pen) for u in self.roster]

    def buttons(self, add) -> None:
        """시민이 올라가는 비콘. 할 일을 하고 시민을 제자리로 돌려보내므로 한 번만 듣는다."""
        back = lambda b: move(ME, CIV, b, "console")
        at = lambda b: has(ME, CIV, b, "At least", 1)
        b = "button start"
        add([at(b), var("mine", 1, "At least"), var("foes", 1, "At least")], [put("goto", SHUT), put("play", 1), move(ME, CIV, b, "seats")])
        add([at(b)], [back(b), self.say("not_ready")])
        b = "button mine"
        yard = [drop(ME, u, "yard") for u in self.roster] + [drop(ME, e, "yard") for e in self.eggs]
        for n, board in enumerate(self.boards, 1):       # 예산이 있는 판은 마당의 유닛까지 치우고 처음부터
            add([at(b), var("lone", 1), var("board", n)], yard + [f'Set Resources("{ME}", Set To, {board["purse"]}, ore)'])
        add([at(b)], self.wipe("m", "mine", "pen mine") + [back(b), self.say("cleared_mine")])
        b = "button foe"
        for x in ("button foe", "button ground", "button flip"):
            add([at(x), var("lone", 1)], [back(x), self.say("foe_fixed")])
        add([at(b)], self.wipe("f", "foes", "pen foe") + [back(b), self.say("cleared_foe")])
        b, grounds = "button ground", self.d["grounds"]
        for g, _ in enumerate(grounds, 1):
            to = g % len(grounds) + 1
            add([at(b), var("ground", g)], [put("ground", to), back(b), self.say("ground", name=grounds[to - 1]["name"])])
        b = "button flip"
        for f in (0, 1):
            add([at(b), var("flip", f)], [put("flip", 1 - f), back(b), self.say(f"flip{1 - f}")])

    def close_turn(self) -> None:
        add = self.add
        for keep in (var("lone", 0), var("lone", 1)):
            solo = keep == var("lone", 1)
            add(self.men, [var("main", LATE), var("my", 1), keep], [f'Set Score("{ME}", Subtract, 1, Custom)', self.say("late_solo" if solo else "late")])
        for p, man in enumerate(self.men, 1):
            add([m for m in self.men if m != man], [var("main", LATE), var("maker", p)], [self.say("late_other", color=self.color(p))])
        goods = self.roster + self.eggs
        add(self.men, [var("main", SHUT)], [drop(ME, u, "Anywhere") for u in goods] + [
            kill(ME, "Zerg Larva", "hall"), drop(ME, "Zerg Egg", "hall"), *(give(ME, KEEPER, u, "Anywhere") for u in self.goods),
            move(ME, CIV, "hall", "seats"), f'Set Resources("{ME}", Set To, 0, ore and gas)'])

    def play(self) -> None:
        """똑같은 판이 사람마다 하나씩 차려지고, 다 같이 깬다."""
        add, on = self.add, var("main", FIGHT)
        for p, man in enumerate(self.men, 1):
            for side, who, letter in (("mine", ME, "m"), ("foe", HOST, "f")):
                at = f"{side} {p}"
                for n, u in enumerate(self.roster):
                    if side == "foe" and not self.facts[u]["foe"]:
                        continue
                    do = [make(who, u, 1, at)]
                    if self.facts[u].get("energy"):
                        do.append(f'Modify Unit Energy("{who}", "{u}", {self.facts[u]["energy"]}, 0, "{at}")')
                    if self.facts[u].get("hangar"):
                        do.append(f'Modify Unit Hanger Count("{who}", "{u}", {self.facts[u]["hangar"]}, 0, "{at}")')
                    add(man, [var("main", DEAL), var(f"{letter}{n}", 1, "At least")], do)
            add(man, [var("main", DEAL), var("left", 1)], [f'Center View("mine {p}")', self.say("ready")])
            for g in range(1, len(self.d["grounds"]) + 1):
                where, field = var("ground", g), arena(g, p)
                for state in (READY, FIGHT):
                    add(man, [var("main", state), where], [kill(ME, "Men", x) for x in ring_names(self.d, g, p)]
                        # 적은 죽이지 않고 되돌린다. 가장자리로 꾀어 공짜로 잡는 꼼수를 막는다
                        + [move(HOST, "Men", x, f"foe {p}") for x in ring_names(self.d, g, p)])
                    add(man, [var("main", state), where, has(ME, CIV, "give up", "At least", 1)],
                        [kill(ME, "Men", field), move(ME, CIV, "give up", "seats"), self.say("gave_up")])
                add(man, [on, where, var("done", 0), has(HOST, "Men", field, "Exactly", 0)], [put("done", CLEARED), self.say("clear")])
                add(man, [on, where, var("done", 0), has(ME, "Men", field, "Exactly", 0)],
                    [put("done", FAILED), self.say("wiped"), kill(HOST, "Men", field)])
                add(man, [var("main", TIMEUP), where, var("done", 0)],
                    [put("done", FAILED), self.say("time_up"), kill(HOST, "Men", field), kill(ME, "Men", field)])
        add(self.men, [has(ME, CIV, "give up", "At least", 1)], [move(ME, CIV, "give up", "seats")])

    def score(self) -> None:
        """목숨을 셈한다. 아무도 못 깬 판은 만든 사람만 잃는다."""
        add, now = self.add, [var("main", TALLY), life("At least", 1)]
        lose = f'Set Score("{ME}", Subtract, 1, Custom)'
        over = put("done", 9)
        many, solo = var("lone", 0), var("lone", 1)
        add(self.men, now + [solo, var("done", FAILED)], [lose, over, self.say("solo_fail")])
        add(self.men, now + [solo, var("done", CLEARED)], [over, self.say("solo_clear")])
        add(self.men, now + [many, var("done", CLEARED)], [over, self.say("kept")])
        add(self.men, now + [many, var("done", FAILED), var("someone", 1)], [lose, over, self.say("lost_life")])
        add(self.men, now + [many, var("done", FAILED), var("my", 1)], [lose, over, self.say("own_trap")])
        add(self.men, now + [many, var("done", FAILED)], [over, self.say("nobody")])
        add(self.men, [var("main", CLEAN), life("Exactly", 0), var("lone", 0)], [self.say("out")], keep=False)
        for value, key in ((WON, "win"), (LOST, "lose"), (TIED, "tie")):
            add(self.men, [var("main", JUDGE), var("lone", 0), var("won", value)], [self.say(key)])
        add(self.men, [var("main", JUDGE), var("lone", 1), var("won", WON)], [self.say("solo_win")])
        add(self.men, [var("main", JUDGE), var("lone", 1), var("won", LOST)], [self.say("solo_lose")])
        end = [var("main", ENDING), CLOCK_OUT]
        for value, act in ((WON, "Victory()"), (LOST, "Defeat()"), (TIED, "Draw()")):
            add(self.men, end + [var("won", value)], [act])

    # --- 진행(P8) 쪽 ---

    def host(self) -> None:
        add, r = self.add, self.r
        at = lambda when, do: add(HOST, when, do)
        go = lambda n: put("goto", n)
        clock = lambda n: f"Set Countdown Timer(Set To, {n})"
        add(HOST, ["Always()"], ["Leaderboard Computer Players(disable)",
            f'Leader Board Points("{esc(self.text_of["board"].format(**self.fill))}", Custom)']
            + [f'Set Alliance Status("{p}", Enemy)' for p in self.men], keep=False)
        at(["Always()"], [put("beat", 1, "Subtract", who=p) for p in self.men])
        at(["Always()"], [drop(LEFT, CIV, "hall")])                                     # 나간 사람의 시민
        for p in self.men:
            at([var("beat", 0, who=p)], [put("done", GONE, who=p)])

        # 처음: 몇 명인지 센다
        at([var("main", BOOT), "Elapsed Time(At least, 4)", var("here", 1)], [put("lone", 1), put("board", 1)])
        at([var("main", BOOT), "Elapsed Time(At least, 4)", var("here", 1, "At least")], [go(PICK)])

        # 다음에 만들 사람. 한 바퀴에 한 명씩 넘겨 보며 목숨이 남은 사람을 찾는다
        at([var("main", PICK)], [put("maker", 1, "Add")])
        at([var("main", PICK), var("maker", len(self.men) + 1, "At least")], [put("maker", 1)])
        for p, man in enumerate(self.men, 1):
            at([var("main", PICK), var("maker", p), var("beat", 1, "At least", who=man), life("At least", 1, man)], [go(OPEN), put("turns", 1, "Add")])

        # 공방 열기
        opening = [put("ground", 1), put("flip", 0), put("play", 0), clock(r["make"])]
        at([var("main", OPEN)], self.wipe("m", "mine", "pen mine"))
        at([var("main", OPEN)], self.wipe("f", "foes", "pen foe"))
        at([var("main", OPEN)], opening + [go(MAKE)])
        for n, b in enumerate(self.boards, 1):
            at([var("main", OPEN), var("lone", 1), var("board", n)],
               [put("ground", b["ground"]), put("flip", b.get("flip", 0)), put("foes", sum(b["foe"].values()))]
               + [put(f"f{self.roster.index(u)}", k) for u, k in b["foe"].items()]
               + [make(KEEPER, u, k, "pen foe") for u, k in b["foe"].items()])
        at([var("main", MAKE), CLOCK_OUT, var("goto", 0)], [go(LATE)])
        for p, man in enumerate(self.men, 1):                                              # 만들다가 나간 사람
            at([var("main", MAKE), var("maker", p), var("beat", 0, who=man)], [go(SHUT), put("play", 0)])
        at([var("main", LATE)], [go(SHUT), put("play", 0)])
        # 만들다 나간 사람이 남긴 공방은 돌려받고, 유닛은 치운다. 진열대의 견본은 KEEPER 것이라 그대로다
        at([var("main", SHUT)], [give(LEFT, KEEPER, u, "hall") for u in self.goods])
        at([var("main", SHUT)], [drop(LEFT, u, "Anywhere") for u in self.roster + self.eggs])
        at([var("main", SHUT)], [kill(who, "Zerg Larva", "hall") for who in (LEFT, KEEPER)] + [drop(LEFT, "Zerg Egg", "hall"), drop(KEEPER, "Zerg Egg", "hall")]
           + [drop(KEEPER, u, x) for x in ("yard", "shop") for u in self.roster] + ([move(KEEPER, FEEDER, "hall", "supply")] if self.zerg else []))
        for g in range(1, len(self.d["grounds"]) + 1):
            for f in (0, 1):
                at([var("main", SHUT), var("ground", g), var("flip", f)], [
                    f'Move Location("{KEEPER}", "{MARK}", "{start(g, p, SIDES[side ^ f])}", "{KINDS[side]} {p}")'
                    for p in range(1, len(self.men) + 1) for side in (0, 1)])
        at([var("main", SHUT), var("play", 1)], [go(DEAL), put("left", r["cap"] + 1)])
        at([var("main", SHUT), var("play", 0)], [go(CHECK)])

        # 차리기: 한 바퀴에 종류마다 하나씩
        at([var("main", DEAL)], [put(f"{v}{n}", 1, "Subtract") for v in ("m", "f") for n in range(len(self.roster))] + [put("left", 1, "Subtract")])
        at([var("main", DEAL), var("left", 0)], [go(READY), clock(r["ready"])] + [put("done", 0, who=p) for p in self.men])
        at([var("main", READY), CLOCK_OUT], [go(FIGHT), clock(r["fight"])])
        self.march(at)
        ended = [var("main", FIGHT)] + [var("done", 1, "At least", who=p) for p in self.men]
        at([var("main", FIGHT), CLOCK_OUT], [go(TIMEUP)])
        at(ended, [go(COUNT)])
        at([var("main", TIMEUP)], [go(COUNT)])
        at([var("main", COUNT)], [go(TALLY), put("someone", 0)])
        for p in self.men:
            at([var("main", COUNT), var("done", CLEARED, who=p), life("At least", 1, p)], [put("someone", 1)])
        at([var("main", TALLY)], [go(REST), clock(r["rest"])])
        at([var("main", TALLY), var("lone", 1), var("someone", 1)], [put("board", 1, "Add")])
        at([var("main", REST), CLOCK_OUT], [go(CLEAN)])
        litter = ("Men", "Vulture Spider Mine", *self.eggs)
        for g in range(1, len(self.d["grounds"]) + 1):
            for p, man in enumerate(self.men, 1):
                at([var("main", CLEAN), var("ground", g)], [drop(who, u, arena(g, p)) for who in (man, HOST, LEFT) for u in litter])
        at([var("main", CLEAN)], [go(CHECK)])
        self.verdict(at, go, clock)
        for n in range(1, len(STATES)):
            at([var("goto", n)], [put("main", n), put("goto", 0)])
        at(["Always()"], [put("here", 0)])

    def march(self, at) -> None:
        """시계가 MARCH 만큼 줄 때마다 적이 그 자리 사람의 유닛 쪽으로 다시 달려든다."""
        ammo = [(u, f["hangar"]) for u, f in self.facts.items() if f.get("hangar") and f["foe"]]
        ticks = list(range(self.r["fight"], 0, -MARCH))
        for i, t in enumerate(ticks, 1):
            for g in range(1, len(self.d["grounds"]) + 1):
                at([var("main", FIGHT), var("ground", g), var("march", i - 1), f"Countdown Timer(At most, {t})"],
                   [f'Move Location("{man}", "Men", "{arena(g, p)}", "aim {p}")' for p, man in enumerate(self.men, 1)]
                   + [f'Order("{HOST}", "Men", "{arena(g, p)}", "aim {p}", attack)' for p in range(1, len(self.men) + 1)]
                   + [f'Modify Unit Hanger Count("{HOST}", "{u}", {k}, 0, "{arena(g, p)}")' for u, k in ammo for p in range(1, len(self.men) + 1)]
                   + [put("tops", i)])
        at([var("main", FIGHT), var("tops", 1, "At least")], [put("tops", 0), put("march", 1, "Add")])
        at([var("main", READY)], [put("march", 0), put("tops", 0)])

    def verdict(self, at, go, clock) -> None:
        """끝났는지 본다. 한 명만 남거나, 정한 차례를 다 돌면 끝난다."""
        r, here = self.r, var("main", CHECK)
        at([here], [put("alive", 0), go(PICK)] + [put("won", LOST, who=p) for p in self.men])
        for p in self.men:
            at([here, var("beat", 1, "At least", who=p), life("At least", 1, p)], [put("alive", 1, "Add")])
        many, solo = [here, var("lone", 0)], [here, var("lone", 1)]
        at(many + [var("alive", 1, "At most")], [go(JUDGE)])
        at(many + [var("turns", r["max_turns"], "At least")], [go(JUDGE)])
        at(solo + [var("alive", 0)], [go(JUDGE)])
        at(solo + [var("board", len(self.boards) + 1, "At least")], [go(JUDGE)])
        # 목숨이 가장 많은 사람. 혼자 남았으면 목숨이 없어도 이긴다
        for n in range(1, r["lives"] + 1):
            for p in self.men:
                at([here, var("beat", 1, "At least", who=p), life("At least", n, p)], [put("top", n)])
            at([here, var("top", n)], [put("tops", 0)])
            for p in self.men:
                at([here, var("top", n), var("beat", 1, "At least", who=p), life("At least", n, p)], [put("won", WON, who=p), put("tops", 1, "Add")])
            for p in self.men:
                at([here, var("top", n), life("At most", n - 1, p)], [put("won", LOST, who=p)])
        for p in self.men:
            at([here, var("lone", 0), var("tops", 2, "At least"), var("won", WON, who=p)], [put("won", TIED, who=p)])
            at([here, var("lone", 0), var("here", 1), var("beat", 1, "At least", who=p)], [put("won", WON, who=p), go(JUDGE)])
        at([here], [put("tops", 0), put("top", 0)])
        at([var("main", JUDGE)], [go(ENDING), clock(r["rest"] + 5)])

    def text(self, extra: str = "") -> str:
        self.out = []
        self.people()
        self.host()
        extra = [extra.strip()] if extra.strip() else []
        return scmap.TRIGGER_SEP.join(self.out + extra + scmap.hyper_triggers(HOST))
