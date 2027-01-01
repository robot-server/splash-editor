"""돌아가며 판을 만들고 다 같이 깨는 트리거. 목표, 적의 행동, 셈, 끝맺음, 돈은 모두 설계에서 고른 것만 들어간다.

한 바퀴에서 사람(P1~P7)의 트리거가 먼저, P8(진행을 맡은 컴퓨터)의 트리거가 나중에 돈다. 맵의 상태(main)는
P8 목록 맨 끝에서만 바뀌므로 '한 바퀴짜리' 상태에서는 사람 쪽 트리거가 꼭 한 번씩만 돈다.
사람마다 다른 트리거는 그 사람이 있을 때만 돈다. 그래서 빈자리에는 유닛이 아예 생기지 않는다.
"""
from __future__ import annotations

import re

from ground import KINDS, SIDES, arena, ring_names, scmap, start

ME, HOST = "Current Player", "Player 8"
# 공방과 견본은 중립 P12 가 맡는다. 그래야 사람이 P1~P7 을 다 쓴다. 나간 사람의 유닛도 P12 로 간다.
# P12 에는 넘겨주고 넘겨받기만 먹힌다. 만들기, 지우기, 죽이기, 옮기기는 게임이 무시할 수 있어 P8 을 거친다(sample, sweep)
KEEPER = LEFT = "Player 12"
# 비콘에 올려 고르는 유닛(hall.picker)과 시작 자리 비콘(hall.signs.start_spot)의 기본값, 저그 인구
CIV, MARK, FEEDER = "Terran Civilian", "Terran Beacon", "Yggdrasill (Overlord)"
SUPPLY = {"Terran": "Terran Supply Depot", "Protoss": "Protoss Pylon", "Zerg": FEEDER}

# 맵의 상태. (한) 은 한 바퀴만 머문다.
(BOOT, PICK, OPEN, MAKE, LATE, SHUT, DEAL, READY, FIGHT, TIMEUP, COUNT, TALLY, REST, CLEAN, CHECK, JUDGE,
 ENDING) = range(17)                                          # OPEN LATE SHUT TIMEUP COUNT TALLY CLEAN CHECK JUDGE (한)
STATES = ("BOOT PICK OPEN MAKE LATE SHUT DEAL READY FIGHT TIMEUP COUNT TALLY REST CLEAN CHECK JUDGE ENDING").split()
BEAT = 12                    # 이만큼의 바퀴 동안 소식이 없으면 나간 사람으로 본다
MARCH = 5                    # 적에게 공격 명령을 다시 내리는 간격 (시계 숫자)
FOLK = 50000                 # 마음껏 뽑는 판에서 주는 미네랄
CLEARED, FAILED, GONE = 1, 2, 3                               # done 의 값
WON, LOST, TIED = 1, 2, 3                                     # won 의 값
GOALS = ("kill", "hold", "reach", "raze")                     # 다 잡기, 버티기, 도착, 건물 부수기
ORDERS = ("rush", "guard", "pour", "flank")                   # 달려들기, 제자리 지키기, 나누어 계속 오기, 앞뒤로 나뉘어 오기
DICE = 3                                                      # 랜덤 차례에 쓰는 스위치 수

# 값을 적어 두는 죽음 수. 모두 컴퓨터(P8) 칸에 둔다. P9~P12 와 사람이 없거나 나간 자리에 적는 것은 게임이 무시한다.
# Unused Zerg Building 2(153)는 CLI 가 145번으로 적어 Unused Zerg Building 1 과 섞이므로 넣지 않는다. 저장본의 번호는 recipe.swapped 가 본다.
# P8 이 가질 수 없는 건물과 장식만 쓴다. P8 은 적 유닛과 부술 건물(raze), 잠깐 거쳐 가는 견본만 가지므로 죽어서 값이 저절로 오르는 일이 없다.
POOL = """Starbase (Unused)|Repair Bay (Unused)|Norad II (Crashed)|Ion Cannon|Unused Zerg Building 1|Zerg Overmind (With Shell)|Zerg Overmind
Mature Crysalis|Zerg Cerebrate|Zerg Cerebrate Daggoth|Unused Protoss Building 1|Unused Protoss Building 2|Stasis Cell/Prison
Khaydarin Crystal Formation|Protoss Temple|Xel'Naga Temple|Cave (Unused)|Cave-in (Unused)|Cantina (Unused)|Mining Platform (Unused)
Independent Command Center (Unused)|Independent Starport (Unused)|Independent Jump Gate (Unused)|Ruins (Unused)|Khadarin Crystal Formation (Unused)
Warp Gate|Psi Disrupter|Zerg Marker|Terran Marker|Protoss Marker|Power Generator|Overmind Cocoon|Floor Missile Trap|Floor Hatch (Unused)
Left Upper Level Door|Right Upper Level Door|Left Pit Door|Right Pit Door|Floor Gun Trap|Left Wall Missile Trap|Left Wall Flame Trap
Right Wall Missile Trap|Right Wall Flame Trap|Mineral Cluster Type 1|Mineral Cluster Type 2|Protoss Vespene Gas Orb Type 1
Protoss Vespene Gas Orb Type 2|Zerg Vespene Gas Sac Type 1|Zerg Vespene Gas Sac Type 2|Terran Vespene Gas Tank Type 1|Terran Vespene Gas Tank Type 2
Terran Refinery|Zerg Extractor|Protoss Assimilator|Terran Bunker|Terran Missile Turret|Terran Nuclear Silo|Terran Comsat Station|Zerg Nydus Canal
Zerg Evolution Chamber|Zerg Spore Colony|Zerg Sunken Colony|Zerg Creep Colony|Protoss Photon Cannon|Protoss Shield Battery|Protoss Nexus
Terran Command Center|Infested Command Center|Terran Engineering Bay|Zerg Hatchery|Zerg Lair|Protoss Forge|Protoss Citadel of Adun|Zerg Greater Spire
Protoss Observatory|Protoss Arbiter Tribunal|Mineral Field (Type 2)|Mineral Field (Type 3)|Vespene Geyser|Zerg Queen's Nest|Protoss Fleet Beacon|Terran Physics Lab|Terran Covert Ops|Terran Control Tower
Terran Machine Shop|Terran Armory|Terran Academy|Terran Science Facility|Terran Starport|Terran Factory|Terran Barracks|Protoss Robotics Support Bay
Protoss Templar Archives|Protoss Cybernetics Core|Protoss Stargate|Protoss Robotics Facility|Protoss Gateway|Zerg Defiler Mound|Zerg Ultralisk Cavern
Zerg Spire|Zerg Spawning Pool|Zerg Hydralisk Den|Zerg Hive""".replace("\n", "|").split("|")
MAIN_VARS = ("main", "goto", "maker", "turns", "lone", "fixed", "board", "ground", "flip", "goal", "order", "mine", "foes", "vmine", "vfoes",
             "left", "play", "someone", "fails", "alive", "here", "top", "tops", "march", "pour", "more", "side", "steps")
MEN_VARS = ("beat", "my", "done", "won", "used")              # 사람마다 하나씩. 그 사람이 나가도 진행이 읽고 고칠 수 있다
MINE = "@"                   # 트리거 주인 자신의 값. add 가 주인마다 따로 적는다


def slots(design: dict) -> dict[str, tuple[str, str]]:
    """값의 이름 → (주인, 유닛). 설계마다 필요한 만큼만 쓴다. 부술 건물은 죽으면 값이 오르므로 뺀다."""
    target = design["goals"].get("raze", {}).get("unit")
    names = [*MAIN_VARS, *(f"{v}{n}" for v in ("m", "f") for n in range(len(design["roster"]))),
             *(f"{v} {p}" for v in MEN_VARS for p in range(1, design["people"] + 1)),
             *(f"seen{n}" for n in range(1, len(design.get("solo", {}).get("boards", [])) + 1))]
    pool = [u for u in POOL if u != target]
    if len(names) > len(pool):
        raise ValueError(f"값을 적을 칸이 모자랍니다({len(names)}/{len(pool)}). 명단이나 혼자 하는 판을 줄이세요")
    return {n: (HOST, u) for n, u in zip(names, pool)}


def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def has(who: str, unit: str, at: str, how: str, n: int) -> str:
    return f'Bring("{who}", "{unit}", "{at}", {how}, {n})'


def score(how: str, n: int, who: str = ME) -> str:
    return f'Score("{who}", Custom, {how}, {n})'


def gain(n: int) -> str:
    return f'Set Score("{ME}", {"Add" if n > 0 else "Subtract"}, {abs(n)}, Custom)'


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


def sample(unit: str, n: int, at: str) -> list[str]:
    """견본을 세운다. P12 로는 못 만드니 P8 로 만들어 그 자리에서 넘긴다."""
    return [make(HOST, unit, n, at), give(HOST, KEEPER, unit, at)]


def sweep(unit: str, at: str, how=drop) -> list[str]:
    """P12 의 유닛을 치운다. P12 것은 못 지우니 P8 로 넘겨받아 그 자리에서 지운다."""
    return [give(KEEPER, HOST, unit, at), how(HOST, unit, at)]


def money(how: str, n: int) -> str:
    return f'Set Resources("{ME}", {how}, {n}, ore)'


CLOCK_OUT = "Countdown Timer(At most, 0)"
AT_LEAST, AT_MOST = "At least", "At most"


class Script:
    """설계는 design.settle 을 거친 것이다. facts 는 명단 유닛마다의 사실."""

    def __init__(self, design: dict, facts: dict, shop: list[dict]):
        self.d, self.shop, self.t, self.facts = design, shop, design["text"], facts
        self.slots, self.men = slots(design), [f"Player {p}" for p in range(1, design["people"] + 1)]
        self.roster, self.r = list(design["roster"]), design["rules"]
        self.solo = design.get("solo")
        self.civ, self.mark = design["hall"]["picker"], design["hall"]["signs"].get("start_spot", MARK)
        self.boards = self.solo["boards"] if self.solo else []
        self.goals, self.orders = list(design["goals"]), list(design["orders"])
        self.win, self.pay, self.purse = self.r["win"], self.r["score"], self.r["purse"]
        self.lives = self.win["by"] == "lives"
        self.fill = {"lives": self.win.get("start", 0), "goal": self.win.get("goal", 0), "max_turns": self.win["turns"], "make": self.r["make"],
                     "fight": self.r["fight"], "ready": self.r["ready"], "cap": self.r["cap"][0], "foe_cap": self.r["cap"][1],
                     "boards": len(self.boards), "solo_lives": self.solo["lives"] if self.solo else 0,
                     **{f"score_{k}": abs(v) for k, v in self.pay.items()},
                     **{f"purse_{k}": v for k, v in (self.purse or {}).items()}}
        used = {b["unit"].split()[0] for b in shop}
        self.zerg = "Zerg" in used
        self.eggs = [f["egg"] for f in facts.values() if f.get("egg")]
        self.shelf = [u for u in self.roster if facts[u]["from"] == "shelf"]
        # 공방의 건물과 인구. 종류마다 따로 넘겨야 버튼 검사가 무엇을 갖게 되는지 안다
        self.goods = list(dict.fromkeys([b["unit"] for b in shop] + [b["addon"] for b in shop if b["addon"]] + [SUPPLY[r] for r in sorted(used)]))
        self.out: list[str] = []

    # --- 값과 글 ---

    def slot(self, name: str, who: str | None = None) -> tuple[str, str]:
        if name not in MEN_VARS:
            return self.slots[name]
        return self.slots[f"{name} {who[-1]}"] if who else (MINE, name)

    def var(self, name: str, n: int, how: str = "Exactly", who: str | None = None) -> str:
        owner, unit = self.slot(name, who)
        return f'Deaths("{owner}", "{unit}", {how}, {n})'

    def put(self, name: str, n: int, how: str = "Set To", who: str | None = None) -> str:
        owner, unit = self.slot(name, who)
        return f'Set Deaths("{owner}", "{unit}", {how}, {n})'

    def on(self, state: int) -> str:
        return self.var("main", state)

    def add(self, owners, when, do, keep=True) -> None:
        owners = [owners] if isinstance(owners, str) else owners
        if not owners or not do:
            return
        if any(f'"{MINE}"' in x for x in when + do):          # 자기 값을 쓰면 주인마다 한 벌씩
            for man in owners:
                mine = lambda x: re.sub(rf'"{MINE}", "(\w+)"', lambda m: '"{}", "{}"'.format(*self.slot(m[1], man)), x)
                self.add(man, [mine(x) for x in when], [mine(x) for x in do], keep)
            return
        do = do + (["Preserve Trigger()"] if keep else [])
        if len(when) > 16 or len(do) > 64:
            raise ValueError("트리거 하나에 조건 16개, 액션 64개까지만 들어갑니다")
        self.out.append("Trigger(" + ",".join(f'"{o}"' for o in owners) + "){\nConditions:\n"
                        + "".join(f"\t{c};\n" for c in when) + "\nActions:\n"
                        + "".join(f"\t{a};\n" for a in do) + "}")

    def host(self, when, do, keep=True) -> None:
        self.add(HOST, when, do, keep)

    def say(self, key: str, sound: str | None = None, **kw) -> list[str]:
        """알리는 글과, 설계가 그 때에 정한 소리."""
        wav = self.d.get("sounds", {}).get(sound)
        return ([f'Display Text Message(Always Display, "{esc(self.t["messages"][key].format(**self.fill, **kw))}")']
                + ([f'Play WAV("{scmap.wav_trigger_literal(wav)}", 0)'] if wav else []))

    def name(self, u: str) -> str:
        return self.t["names"][u]

    def lose(self, when: list[str], n: int, say: list[str], do: list[str]) -> None:
        """점수를 n(음수면 깎기) 바꾼다. 0 아래로는 안 내려간다."""
        if n >= 0:
            self.add(self.men, when, ([gain(n)] if n else []) + do + say)
            return
        self.add(self.men, when + [score(AT_MOST, -n - 1)], [f'Set Score("{ME}", Set To, 0, Custom)'] + do + say)
        self.add(self.men, when + [score(AT_LEAST, -n)], [gain(n)] + do + say)

    # --- 사람 쪽 ---

    def people(self) -> None:
        self.add(self.men, ["Always()"], [f'Set Alliance Status("{q}", Ally)' for q in self.men] + [f'Set Alliance Status("{HOST}", Enemy)',
                 f'Set Score("{ME}", Set To, {self.win.get("start", 0)}, Custom)',
                 f'Set Mission Objectives("{esc(self.t["objectives"].format(**self.fill))}")'], keep=False)
        self.open_turn()
        self.workshop()
        self.close_turn()
        self.deal()
        self.play()
        self.tally()
        self.add(self.men, ["Always()"], [self.put("beat", BEAT), self.put("here", 1, "Add")])                 # 늘 맨 끝

    def open_turn(self) -> None:
        """만들 차례가 된 사람에게 공방을 통째로 넘긴다."""
        add, var, here = self.add, self.var, self.on(OPEN)
        add(self.men, [here], [self.put("my", 0), self.put("done", 0), f'Set Resources("{ME}", Set To, 0, ore and gas)',
                               f'Set Alliance Status("{HOST}", Enemy)', 'Center View("yard")'])
        cash = sum((self.purse or {"free": FOLK}).values())
        for p, man in enumerate(self.men, 1):
            add(man, [here, var("maker", p)], [self.put("my", 1), *sweep("Zerg Larva", "hall", kill), *(give(KEEPER, ME, u, "hall") for u in self.goods),
                                               money("Set To", cash), move(ME, self.civ, "seats", "console"), *self.say("your_turn", "your_turn")])
            add([m for m in self.men if m != man], [here, var("maker", p)], self.say("their_turn", color=self.t["colors"][p - 1]))
        if self.solo:
            add(self.men, [here, var("fixed", 1), var("steps", 0)], self.say("solo_rule") + [self.put("steps", 1)])
        else:
            add(self.men, [here, var("lone", 1), var("turns", 1)], self.say("alone"))
        for n, b in enumerate(self.boards, 1):
            foe = " + ".join(f"{self.name(u)} {k}" for u, k in b["foe"].items())
            add(self.men, [here, var("fixed", 1), var("board", n)], [money("Set To", b["purse"]), *self.say(
                "solo_board", n=n, name=b["name"], foe=foe, purse=b["purse"], task=self.t["goals"][b["goal"]], act=self.t["orders"][b["order"]])])

    def workshop(self) -> None:
        """공방: 유닛을 뽑고, 마당에서 왼쪽이나 오른쪽 칸으로 걸어가게 해 판을 짠다."""
        on, var, put = [self.on(MAKE), self.var("my", 1)], self.var, self.put
        add = lambda when, do: self.add(self.men, on + when, do)
        made = [u for u in self.roster if u not in self.shelf]
        if self.shop:
            add([], [move(ME, u, "shop", "yard") for u in made] + [move(ME, e, "shop", "yard") for e in self.eggs]
                + [kill(ME, "Buildings", "shop air")] + ([move(ME, FEEDER, "hall", "supply")] if self.zerg else []))
        for b in self.shop:                              # 띄운 건물은 죽이고 새로 세운다. 떨어진 애드온도 함께 새로 붙인다
            if b.get("lifts"):
                add([has(ME, b["unit"], b["name"], "Exactly", 0)],
                    ([kill(ME, b["addon"], b["name"] + " addon")] if b.get("addon") else []) + [make(ME, b["unit"], 1, b["name"])])
        for n, u in enumerate(self.shelf, 1):            # 진열대: 한 번 사면(저글링과 스커지는 두 마리) 시민이 제자리로 돌아간다. 돈이 모자라면 아무 일도 없고, 모이면 바로 사진다
            price, at = self.d["roster"][u]["price"], f"shelf {n}"
            add([has(ME, self.civ, at, AT_LEAST, 1), f'Accumulate("{ME}", At least, {price}, ore)'],
                [money("Subtract", price), make(ME, u, self.facts[u].get("brood", 1), "yard"), move(ME, self.civ, at, "console")])
        for side, pad, pen, total, letter, value in (("mine", "pad mine", "pen mine", "mine", "m", "vmine"), ("foe", "pad foe", "pen foe", "foes", "f", "vfoes")):
            cap, budget = self.r["cap"][side == "foe"], (self.purse or {}).get(side)
            room = [var("fixed", 0)] if side == "foe" else []
            back = lambda key, u="Men": [move(ME, u, pad, "yard"), *self.say(key, "fail")]
            if side == "foe" and self.solo:
                add([var("fixed", 1), has(ME, "Men", pad, AT_LEAST, 1)], back("foe_fixed"))
            add(room + [has(ME, "Men", pad, AT_LEAST, 1), var(total, cap, AT_LEAST)], [move(ME, "Men", pad, "yard"), *self.say("full", "fail", room=cap)])
            for n, u in enumerate(self.roster):
                here = has(ME, u, pad, AT_LEAST, 1)
                if self.d["roster"][u]["side"] not in ("both", side):
                    add([here], back("not_foe" if side == "foe" else "not_mine", u))
                    continue
                price = self.worth(u)
                if budget:
                    add(room + [here, var(value, budget - price + 1, AT_LEAST)], [move(ME, u, pad, "yard"), *self.say("over", "fail", budget=budget)])
                add(room + [here, var(total, cap - 1, AT_MOST)] + ([var(value, budget - price, AT_MOST)] if budget else []),
                    [drop(ME, u, pad, 1), put(f"{letter}{n}", 1, "Add"), put(total, 1, "Add"), *sample(u, 1, pen)] + ([put(value, price, "Add")] if budget else []))
        self.buttons(add)

    def worth(self, u: str) -> int:
        """한 기의 값. 둘씩 나오는 것은 반값, 변태한 것은 앞 유닛 값까지."""
        f = self.facts[u]
        return self.d["roster"][u]["price"] // f.get("brood", 1) + (self.worth(f["from"]) if f["from"] in self.d["roster"] else 0)

    def wipe(self, letter: str, total: str, pen: str) -> list[str]:
        return [self.put(total, 0), self.put("v" + total, 0)] + [self.put(f"{letter}{n}", 0) for n in range(len(self.roster))] + sweep("Men", pen)

    def buttons(self, add) -> None:
        """시민이 올라가는 비콘. 할 일을 하고 시민을 제자리로 돌려보내므로 한 번만 듣는다."""
        var, put, places = self.var, self.put, self.d["hall"]["buttons"]
        back = lambda b: move(ME, self.civ, b, "console")
        at = lambda b: has(ME, self.civ, b, AT_LEAST, 1)
        b = "button start"
        full = [var("mine", 1, AT_LEAST), var("foes", 1, AT_LEAST)]
        if "hold" in self.goals and "guard" in self.orders:                       # 아무도 안 오는데 버티기만 하는 판
            add([at(b), var("goal", self.goals.index("hold")), var("order", self.orders.index("guard"))], [back(b), *self.say("bad_mix", "fail")])
        add([at(b), *full], [put("goto", SHUT), put("play", 1), move(ME, self.civ, b, "seats")])
        add([at(b)], [back(b), *self.say("not_ready", "fail")])
        b = "button mine"
        yard = [drop(ME, u, "yard") for u in self.roster] + [drop(ME, e, "yard") for e in self.eggs]
        for n, board in enumerate(self.boards, 1):       # 예산이 있는 판은 마당의 유닛까지 치우고 처음부터
            add([at(b), var("fixed", 1), var("board", n)], yard + [money("Set To", board["purse"])])
        for x in ("foe", "ground", "flip", "goal", "order"):
            if x in places and self.solo:
                add([at(f"button {x}"), var("fixed", 1)], [back(f"button {x}"), *self.say("foe_fixed", "fail")])
        if self.purse:                                   # 돈이 정해진 판에서 다시 짜려면 양쪽을 다 비우고 처음 돈으로
            for b in ("button mine", "button foe"):
                add([at(b), var("fixed", 0)], self.wipe("m", "mine", "pen mine"))
                add([at(b), var("fixed", 0)], self.wipe("f", "foes", "pen foe"))
                add([at(b), var("fixed", 0)], yard + [money("Set To", sum(self.purse.values())), back(b), *self.say("cleared_all")])
        if not self.purse or self.solo:
            add([at("button mine")], self.wipe("m", "mine", "pen mine") + [back("button mine"), *self.say("cleared_mine")])
        if not self.purse:
            add([at("button foe")], self.wipe("f", "foes", "pen foe") + [back("button foe"), *self.say("cleared_foe")])
        turns = {"ground": (range(1, len(self.d["grounds"]) + 1), lambda i: self.say("ground", name=self.d["grounds"][i - 1]["name"])),
                 "flip": (range(2), lambda i: self.say(f"flip{i}")),
                 "goal": (range(len(self.goals)), lambda i: self.say("goal", task=self.t["goals"][self.goals[i]])),
                 "order": (range(len(self.orders)), lambda i: self.say("order", act=self.t["orders"][self.orders[i]]))}
        for x, (values, tell) in turns.items():
            if x in places:
                for i in values:
                    to = values[(i - values[0] + 1) % len(values)]
                    add([at(f"button {x}"), var(x, i)], [put(x, to), back(f"button {x}"), *tell(to)])

    def close_turn(self) -> None:
        add, var = self.add, self.var
        late = [self.on(LATE), var("my", 1)]
        self.lose(late + [var("fixed", 0)], self.pay["late"], self.say("late", "fail"), [])
        if self.solo:
            self.lose(late + [var("fixed", 1)], -1, self.say("late_solo", "fail"), [])
        for p, man in enumerate(self.men, 1):
            add([m for m in self.men if m != man], [self.on(LATE), var("maker", p)], self.say("late_other", color=self.t["colors"][p - 1]))
        add(self.men, [self.on(SHUT)], [drop(ME, u, "Anywhere") for u in self.roster + self.eggs] + [
            kill(ME, "Zerg Larva", "hall"), drop(ME, "Zerg Egg", "hall"), *([move(ME, FEEDER, "hall", "supply")] if self.zerg else []),
            *(give(ME, KEEPER, u, "Anywhere") for u in self.goods),
            move(ME, self.civ, "hall", "seats"), f'Set Resources("{ME}", Set To, 0, ore and gas)'])

    def dealt(self, who: str, u: str, at: str) -> list[str]:
        """유닛 하나와 시작 마나, 실어 둘 것."""
        f = self.facts[u]
        return ([make(who, u, 1, at)] + ([f'Modify Unit Energy("{who}", "{u}", {f["energy"]}, 0, "{at}")'] if f.get("energy") else [])
                + ([f'Modify Unit Hanger Count("{who}", "{u}", {f["hangar"]}, 0, "{at}")'] if f.get("hangar") else []))

    def deal(self) -> None:
        """똑같은 판이 사람마다 하나씩 차려진다. 한 바퀴에 종류마다 하나씩."""
        add, var, cap = self.add, self.var, max(self.r["cap"])
        order = lambda o: var("order", self.orders.index(o))
        pour, flank = "pour" in self.orders, "flank" in self.orders
        for p, man in enumerate(self.men, 1):
            if "raze" in self.goals:                     # 부술 건물이 맨 먼저다. 유닛이 서 있는 칸에는 게임이 건물을 안 세운다
                target = make(HOST, self.d["goals"]["raze"]["unit"], 1, f"nest {p}")
                add(man, [self.on(DEAL), var("left", cap + 1), var("goal", self.goals.index("raze"))], [target])
            for n, u in enumerate(self.roster):
                add(man, [self.on(DEAL), var(f"m{n}", 1, AT_LEAST)], self.dealt(ME, u, f"mine {p}"))
                if self.d["roster"][u]["side"] == "mine":
                    continue
                left, foe = var(f"f{n}", 1, AT_LEAST), self.dealt(HOST, u, f"foe {p}")
                calm = [var("pour", 0)] if pour else []              # 나누어 오는 판에서는 싸우는 동안 pour 가 설 때마다 나온다
                if flank:
                    add(man, [self.on(DEAL), left, *calm, var("side", 1)], self.dealt(HOST, u, f"back {p}"))
                    calm = [*calm, var("side", 0)]
                add(man, [self.on(DEAL), left, *calm], foe)
                if pour:
                    add(man, [self.on(FIGHT), left, var("pour", 2)], foe)
            add(man, [self.on(DEAL), var("left", 1)], [f'Center View("mine {p}")'])
        for i, g in enumerate(self.goals):
            for j, o in enumerate(self.orders):
                add(self.men, [self.on(DEAL), var("left", 1), var("goal", i), order(o)], self.say("ready", "ready", task=self.t["goals"][g], act=self.t["orders"][o]))

    def play(self) -> None:
        """다 같이 깬다."""
        add, var, put, on = self.add, self.var, self.put, self.on(FIGHT)
        won, fail = [put("done", CLEARED), *self.say("clear", "clear")], lambda key: [put("done", FAILED), *self.say(key, "fail")]
        goal = lambda g: var("goal", self.goals.index(g))
        quit_ = "give_up" in self.d["hall"]
        for p, man in enumerate(self.men, 1):
            for g in range(1, len(self.d["grounds"]) + 1):
                where, field = var("ground", g), arena(g, p)
                gone = [kill(HOST, "Any unit", field)]
                for state in (READY, FIGHT):
                    add(man, [self.on(state), where], [kill(ME, "Men", x) for x in ring_names(self.d, g, p)]
                        # 적은 죽이지 않고 되돌린다. 가장자리로 꾀어 공짜로 잡는 꼼수를 막는다
                        + [move(HOST, "Men", x, f"foe {p}") for x in ring_names(self.d, g, p)])
                    if quit_:
                        add(man, [self.on(state), where, has(ME, self.civ, "give up", AT_LEAST, 1)], [kill(ME, "Men", field), move(ME, self.civ, "give up", "seats"), *self.say("gave_up")])
                live = [on, where, var("done", 0)]
                empty = [has(HOST, "Men", field, "Exactly", 0)] + ([var("more", 0)] if "pour" in self.orders else [])
                for x in ("kill", "hold"):
                    if x in self.goals:
                        add(man, [*live, goal(x), *empty], won)
                if "raze" in self.goals:
                    add(man, [*live, goal("raze"), has(HOST, self.d["goals"]["raze"]["unit"], field, "Exactly", 0)], won + gone)
                if "reach" in self.goals:                # 걸어서 적의 시작 자리에 닿으면. 하늘로 가는 것은 안 센다
                    for f in (0, 1):
                        add(man, [*live, goal("reach"), var("flip", f), has(ME, "Men", start(g, p, SIDES[1 - f]), AT_LEAST, 1)], won + gone)
                add(man, [*live, has(ME, "Men", field, "Exactly", 0)], fail("wiped") + gone)
                out = [self.on(TIMEUP), where, var("done", 0)]
                if "hold" in self.goals:
                    add(man, [*out, goal("hold")], won + gone)
                add(man, out, fail("time_up") + gone + [kill(ME, "Men", field)])
        if quit_:
            add(self.men, [has(ME, self.civ, "give up", AT_LEAST, 1)], [move(ME, self.civ, "give up", "seats")])

    def tally(self) -> None:
        """설계가 정한 대로 목숨이나 점수를 셈한다."""
        add, var, put, pay = self.add, self.var, self.put, self.pay
        now, over = [self.on(TALLY)] + ([score(AT_LEAST, 1)] if self.lives else []), [put("done", 9)]
        ok, no = var("done", CLEARED), var("done", FAILED)
        if self.solo:
            solo = [self.on(TALLY), var("fixed", 1)]
            self.lose(solo + [no], -1, self.say("solo_fail"), over)
            add(self.men, solo + [ok], over + self.say("solo_clear"))
        now = now + [var("fixed", 0)]
        maker, some, many = var("my", 1), var("someone", 1), var("lone", 0)
        if pay["per_fail"]:                              # 나는 깨고 남이 못 깬 만큼
            for n in range(1, len(self.men)):
                add(self.men, now + [ok, maker, var("fails", n)], [gain(pay["per_fail"] * n), *self.say("trapped", n=n)])
        if pay["all_clear"]:
            self.lose(now + [ok, maker, many, var("fails", 0)], pay["all_clear"], self.say("too_easy"), over)
        self.lose(now + [ok], pay["clear"], self.say("kept"), over)
        self.lose(now + [no, some], pay["fail"], self.say("lost"), over)
        self.lose(now + [no, maker], pay["nobody"], self.say("own_trap"), over)
        self.lose(now + [no], pay["nobody_rest"], self.say("nobody"), over)
        if self.lives:
            add(self.men, [self.on(CLEAN), score("Exactly", 0), var("lone", 0)], self.say("out"), keep=False)
        for value, key, act in ((WON, "win", "Victory()"), (LOST, "lose", "Defeat()"), (TIED, "tie", "Draw()")):
            add(self.men, [self.on(JUDGE), var("fixed", 0), var("won", value)], self.say(key, key))
            if self.solo and value != TIED:
                add(self.men, [self.on(JUDGE), var("fixed", 1), var("won", value)], self.say("solo_" + key, key))
            add(self.men, [self.on(ENDING), CLOCK_OUT, var("won", value)], [act])

    # --- 진행(P8) 쪽 ---

    def referee(self) -> None:
        at, var, put, r = self.host, self.var, self.put, self.r
        go = lambda n: put("goto", n)
        clock = lambda n: f"Set Countdown Timer(Set To, {n})"
        n_ground, n_unit = range(1, len(self.d["grounds"]) + 1), range(len(self.roster))
        at(["Always()"], ["Leaderboard Computer Players(disable)", f'Leader Board Points("{esc(self.t["board"].format(**self.fill))}", Custom)']
           + [f'Set Alliance Status("{p}", Enemy)' for p in self.men]
           # 사람의 시야를 받아 숨은 유닛도 보고 쏜다
           + [f'Run AI Script("+Vi{p}")' for p in range(len(self.men))], keep=False)
        at(["Always()"], [put("beat", 1, "Subtract", who=p) for p in self.men] + sweep(self.civ, "hall"))
        for p in self.men:
            at([var("beat", 0, who=p)], [put("done", GONE, who=p)])

        # 처음: 몇 명인지 센다. 혼자이고 설계에 혼자 하는 판이 있으면 그 판들을 차례로 낸다
        ready = [self.on(BOOT), "Elapsed Time(At least, 4)"]
        at(ready + [var("here", 1)], [put("lone", 1)] + ([put("fixed", 1)] if self.solo else []))
        for p in self.men if self.solo else []:
            at(ready + [var("here", 1), var("beat", 1, AT_LEAST, who=p)], [f'Set Score("{p}", Set To, {self.solo["lives"]}, Custom)'])
        at(ready + [var("here", 1, AT_LEAST)], [go(CHECK)])
        self.next_turn(go)
        self.open(clock, go, n_unit)
        self.shut(go, n_ground)
        self.fight(clock, go, n_ground, n_unit)
        self.verdict(go, clock)
        for n in range(1, len(STATES)):
            at([var("goto", n)], [put("main", n), put("goto", 0)])
        at(["Always()"], [put("here", 0)])

    def next_turn(self, go) -> None:
        """다음에 만들 사람(혼자면 다음 판). 한 바퀴에 한 칸씩 넘겨 보며 찾는다. 랜덤이면 주사위만큼 더 넘기고, 다 돌 때까지 두 번 뽑지 않는다."""
        at, var, put = self.host, self.var, self.put
        dice, solo_dice = self.d["turn"] == "random", bool(self.solo) and self.solo["order"] == "random"
        here = self.on(PICK)
        for i in range(DICE) if dice or solo_dice else []:
            fits = {(True, True): [], (True, False): [var("fixed", 0)], (False, True): [var("fixed", 1)]}[dice, solo_dice]
            at([here, var("march", 0), f'Switch("Switch{i + 1}", set)'] + fits, [put("left", 1 << i, "Add")])
        at([here], [put("march", 1)])
        at([here, var("maker", 0)], [put("maker", len(self.men))])
        people = [here, var("fixed", 0)] if self.solo else [here]
        at(people, [put("maker", 1, "Add"), put("left", 1, "Subtract")])
        at(people + [var("maker", len(self.men) + 1, AT_LEAST)], [put("maker", 1), put("tops", 1, "Add")])
        may = lambda man: [var("beat", 1, AT_LEAST, who=man)] + ([score(AT_LEAST, 1, man)] if self.lives else [])
        for p, man in enumerate(self.men, 1):
            at(people + [var("maker", p), var("left", 0), *may(man)] + ([var("used", 0, who=man)] if dice else []),
               [go(OPEN), put("turns", 1, "Add"), put("tops", 0), put("used", 1, who=man)])
        if dice:                                         # 두 바퀴를 돌아도 없으면 모두 한 번씩 만든 것이다
            at(people + [var("tops", 3, AT_LEAST)], [put("tops", 0)] + [put("used", 0, who=p) for p in self.men])
        if not self.solo:
            return
        solo = [here, var("fixed", 1)]
        for p, man in enumerate(self.men, 1):
            at(solo + [var("beat", 1, AT_LEAST, who=man)], [put("maker", p)])
        if solo_dice:                                    # board 0 이면 새 판을 고른다. 고르는 자리(top)를 주사위만큼 넘긴다
            pick, last = solo + [var("board", 0)], len(self.boards)
            at(pick, [put("top", 1, "Add"), put("left", 1, "Subtract")])
            at(pick + [var("top", last + 1, AT_LEAST)], [put("top", 1)])
            for n in range(1, last + 1):
                at(pick + [var("top", n), var("left", 0), var(f"seen{n}", 0)], [put("board", n), put(f"seen{n}", 1)])
        else:
            at(solo + [var("board", 0)], [put("board", 1)])
        at(solo + [var("board", 1, AT_LEAST)], [go(OPEN), put("turns", 1, "Add")])

    def open(self, clock, go, n_unit) -> None:
        at, var, put, here = self.host, self.var, self.put, self.on(OPEN)
        at([here], self.wipe("m", "mine", "pen mine"))
        at([here], self.wipe("f", "foes", "pen foe"))
        at([here], [put("ground", 1), *(put(v, 0) for v in ("flip", "goal", "order", "play", "left", "march", "tops")), clock(self.r["make"]), go(MAKE)])
        for n, b in enumerate(self.boards, 1):
            at([here, var("fixed", 1), var("board", n)],
               [put("ground", b["ground"]), put("flip", b["flip"]), put("goal", self.goals.index(b["goal"])), put("order", self.orders.index(b["order"])),
                put("foes", sum(b["foe"].values()))] + [put(f"f{self.roster.index(u)}", k) for u, k in b["foe"].items()]
               + [x for u, k in b["foe"].items() for x in sample(u, k, "pen foe")])
        at([self.on(MAKE), CLOCK_OUT, var("goto", 0)], [go(LATE)])
        for p, man in enumerate(self.men, 1):                                         # 만들다가 나간 사람
            at([self.on(MAKE), var("maker", p), var("beat", 0, who=man)], [go(SHUT), put("play", 0)])
        at([self.on(LATE)], [go(SHUT), put("play", 0)])

    def shut(self, go, n_ground) -> None:
        """공방을 거두고, 고른 맵과 자리에 맞춰 시작할 자리를 옮긴다."""
        at, var, put, here = self.host, self.var, self.put, self.on(SHUT)
        # 만들다 나간 사람의 공방은 저절로 P12 것이 된다. 뽑아 둔 유닛만 치운다. 진열대의 견본도 P12 것이라 견본이 없는 자리에서만 치운다
        if self.zerg:
            at([here], [give(KEEPER, HOST, FEEDER, "hall"), move(HOST, FEEDER, "hall", "supply"), give(HOST, KEEPER, FEEDER, "hall")])
        at([here], sweep("Zerg Larva", "hall", kill) + [x for e in dict.fromkeys(["Zerg Egg", *self.eggs]) for x in sweep(e, "hall")]
           + [x for spot in ("yard", "pad mine", "pad foe", *(["shop"] if self.shop else [])) for x in sweep("Men", spot)])
        for g in n_ground:
            at([here], [x for p in range(1, len(self.men) + 1) for x in sweep("Men", arena(g, p))])
        spots = KINDS + (("back",) if "flank" in self.orders else ())
        for g in n_ground:
            for f in (0, 1):
                where = {"mine": SIDES[f], "foe": SIDES[1 - f], "back": "back" + SIDES[f]}
                at([here, var("ground", g), var("flip", f)], [
                    f'Move Location("{KEEPER}", "{self.mark}", "{start(g, p, where[kind])}", "{kind} {p}")' for p in range(1, len(self.men) + 1) for kind in spots]
                    + ([f'Move Location("{KEEPER}", "{self.mark}", "nest {g} {p} {where["foe"]}", "nest {p}")' for p in range(1, len(self.men) + 1)] if "raze" in self.goals else []))
        at([here, var("play", 1)], [go(DEAL), put("left", max(self.r["cap"]) + 1), put("pour", 0), put("side", 0)])
        if "pour" in self.orders:
            at([here, var("play", 1), var("order", self.orders.index("pour"))], [put("pour", 1)])
        at([here, var("play", 0)], [go(CHECK)])

    def fight(self, clock, go, n_ground, n_unit) -> None:
        at, var, put, r, pour = self.host, self.var, self.put, self.r, "pour" in self.orders
        less = lambda v: [put(f"{v}{n}", 1, "Subtract") for n in n_unit]
        at([self.on(DEAL)], less("m") + [put("left", 1, "Subtract")])
        at([self.on(DEAL)] + ([var("pour", 0)] if pour else []), less("f"))
        if "flank" in self.orders:                       # 앞, 뒤, 앞, 뒤로 하나씩
            on = [self.on(DEAL), var("order", self.orders.index("flank"))]
            at(on + [var("side", 1)], [put("side", 2)])
            at(on + [var("side", 0)], [put("side", 1)])
            at(on + [var("side", 2)], [put("side", 0)])
        at([self.on(DEAL), var("left", 0)], [go(READY), clock(r["ready"]), put("march", 0), put("tops", 0)] + [put("done", 0, who=p) for p in self.men])
        times = {g: self.d["goals"][g].get("time", r["fight"]) for g in self.goals}
        for i, g in enumerate(self.goals):
            at([self.on(READY), CLOCK_OUT, var("goal", i)], [go(FIGHT), clock(times[g])])
        if pour:                                         # 아직 안 나온 적이 있는가
            at([self.on(FIGHT), var("pour", 2)], less("f") + [put("pour", 1)])
            at(["Always()"], [put("more", 0)])
            for n in n_unit:
                at([var(f"f{n}", 1, AT_LEAST), var("pour", 1)], [put("more", 1)])
        self.march(at, times)
        men = [var("done", 1, AT_LEAST, who=p) for p in self.men]
        at([self.on(FIGHT), CLOCK_OUT], [go(TIMEUP)])
        at([self.on(FIGHT)] + men, [go(COUNT)])
        at([self.on(TIMEUP)], [go(COUNT)])
        at([self.on(COUNT)], [go(TALLY), put("someone", 0), put("fails", 0)])
        for p in self.men:
            count = [self.on(COUNT)] + ([score(AT_LEAST, 1, p)] if self.lives else [])
            at(count + [var("done", CLEARED, who=p)], [put("someone", 1)])
            at(count + [var("done", FAILED, who=p)], [put("fails", 1, "Add")])
        at([self.on(TALLY)], [go(REST), clock(r["rest"])])
        if self.solo:                                    # 깼으면 다음 판. 못 깨도 넘어가는 설계면 늘 다음 판
            on = [self.on(TALLY), var("fixed", 1)] + ([var("someone", 1)] if self.solo["retry"] else [])
            at(on, [put("steps", 1, "Add"), put("board", 1, "Add") if self.solo["order"] == "listed" else put("board", 0)])
        at([self.on(REST), CLOCK_OUT], [go(CLEAN)])
        litter = ("Men", "Vulture Spider Mine", *self.eggs)
        for g in n_ground:
            for p, man in enumerate(self.men, 1):
                at([self.on(CLEAN), var("ground", g)], [x for u in litter for x in (*sweep(u, arena(g, p)), drop(man, u, arena(g, p)))] + [drop(HOST, "Any unit", arena(g, p))])
        at([self.on(CLEAN)], [go(CHECK)])

    def march(self, at, times: dict) -> None:
        """시계가 MARCH 만큼 줄 때마다: 달려드는 적은 그 자리 사람 쪽으로 다시 가고, 나누어 오는 적은 다음 무리가 나온다."""
        var, put, men = self.var, self.put, range(1, len(self.men) + 1)
        ammo = [(u, f["hangar"]) for u, f in self.facts.items() if f.get("hangar") and self.d["roster"][u]["side"] != "mine"]
        still = [i for i, o in enumerate(self.orders) if o == "guard"]
        for i, g in enumerate(self.goals):
            for k, t in enumerate(range(times[g], 0, -MARCH), 1):
                at([self.on(FIGHT), var("goal", i), var("march", k - 1), f"Countdown Timer(At most, {t})"], [put("tops", 1)])
        beat = [self.on(FIGHT), var("tops", 1)]
        for g in range(1, len(self.d["grounds"]) + 1):
            for i, o in enumerate(self.orders):
                if o != "guard":
                    at(beat + [var("ground", g), var("order", i)], [f'Move Location("{self.men[p - 1]}", "Men", "{arena(g, p)}", "aim {p}")' for p in men]
                       + [f'Order("{HOST}", "Men", "{arena(g, p)}", "aim {p}", attack)' for p in men])
            if ammo:
                at(beat + [var("ground", g)], [f'Modify Unit Hanger Count("{HOST}", "{u}", {k}, 0, "{arena(g, p)}")' for u, k in ammo for p in men])
        if "pour" in self.orders:
            at(beat + [var("order", self.orders.index("pour"))], [put("pour", 2)])
        at(beat, [put("tops", 0), put("march", 1, "Add")])
        assert len(still) <= 1

    def verdict(self, go, clock) -> None:
        """끝났는지 본다. 목숨이면 한 명만 남거나, 점수면 목표에 닿거나, 정한 차례를 다 돌면 끝난다."""
        at, var, put, here = self.host, self.var, self.put, self.on(CHECK)
        at([here], [put("alive", 0), put("march", 0), put("left", 0), put("tops", 0), put("top", 0), go(PICK), *(f'Set Switch("Switch{i + 1}", randomize)' for i in range(DICE))]
           + [put("won", LOST, who=p) for p in self.men])
        seat = lambda p: [here, var("beat", 1, AT_LEAST, who=p)]
        for p in self.men:
            at(seat(p) + ([score(AT_LEAST, 1, p)] if self.lives else []), [put("alive", 1, "Add")])
        many = [here, var("lone", 0)]
        if self.lives:
            at(many + [var("alive", 1, AT_MOST)], [go(JUDGE)])
        else:
            for p in self.men:
                at(seat(p) + [var("fixed", 0), score(AT_LEAST, self.win["goal"], p)], [go(JUDGE)])
        at([here, var("fixed", 0), var("turns", self.win["turns"], AT_LEAST)], [go(JUDGE)])
        at([here, var("lone", 1), var("alive", 0)], [go(JUDGE)])
        if self.solo:                                    # steps 는 1 에서 시작해 지나온 판의 수만큼 는다
            at([here, var("fixed", 1), var("steps", len(self.boards) + 1, AT_LEAST)], [go(JUDGE)])
            if not self.lives:
                for p in self.men:
                    at(seat(p) + [var("fixed", 1), score("Exactly", 0, p)], [go(JUDGE), put("alive", 0)])
        # 가장 높은 사람. 여럿이면 비긴다. 여럿이서 시작해 혼자 남았으면 그 사람이 이긴다
        for n in range(1, self.most() + 1):
            for p in self.men:
                at(seat(p) + [score(AT_LEAST, n, p)], [put("top", n)])
        for n in range(1, self.most() + 1):
            for p in self.men:
                at(seat(p) + [var("top", n), score(AT_LEAST, n, p)], [put("won", WON, who=p), put("tops", 1, "Add")])
        for p in self.men:
            at([here, var("lone", 0), var("tops", 2, AT_LEAST), var("won", WON, who=p)], [put("won", TIED, who=p)])
            at([here, var("lone", 0), var("top", 0)], [put("won", TIED, who=p)])
            at(seat(p) + [var("lone", 0), var("here", 1)], [put("won", WON, who=p), go(JUDGE)])
        at([here], [put("tops", 0), put("top", 0)])
        at([self.on(JUDGE)], [go(ENDING), clock(self.r["rest"] + 5)])

    def most(self) -> int:
        """점수가 오를 수 있는 가장 높은 값. 이 위는 모두 같은 1등으로 본다."""
        solo = self.solo["lives"] if self.solo else 0
        gains = max(self.pay["clear"], 0) + max(self.pay["per_fail"], 0) * (len(self.men) - 1)
        top = self.win["start"] + gains * self.win["turns"] if self.lives else self.win["goal"] + gains
        return min(60, max(1, solo, top))

    def text(self, extra: str = "") -> str:
        self.out = []
        self.people()
        self.referee()
        extra = [extra.strip()] if extra.strip() else []
        return scmap.TRIGGER_SEP.join(self.out + extra + scmap.hyper_triggers(HOST))
