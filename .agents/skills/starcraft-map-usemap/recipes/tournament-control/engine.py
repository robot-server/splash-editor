"""대진과 승부를 돌리는 트리거. 수치·조합·글·자리는 모두 설계에서 받는다.

한 바퀴에서 P1~P7 의 트리거가 먼저, P8(진행을 맡은 컴퓨터)의 트리거가 나중에 돈다.
경기마다 상태(st)가 따로 있고, 옮길 상태는 go 에 적어 두었다가 P8 목록 맨 끝에서만 옮긴다.
그래서 '한 바퀴짜리' 상태에서는 사람 쪽 트리거가 꼭 한 번씩만 돈다.
"""
from __future__ import annotations

from layout import MOST_PEOPLE, SIDES, Bracket, cpu_army, field, pad, rings, room, scmap, seat

ME, HOST = "Current Player", "Player 8"

# 맵 전체의 단계. (한) 은 한 바퀴만 머문다.
START_UP, CUP, RUN, REST, COUNT, TALLY, FAILED, ENDING = range(8)       # CUP COUNT TALLY FAILED (한)
# 경기 하나의 상태
IDLE, OPEN, PREP, READY, ENTER, FIGHT, LEFT, RIGHT, DRAW, VOID, BYE, WRAP, DONE = range(13)
ONE_PASS = (OPEN, PREP, ENTER, LEFT, RIGHT, DRAW, VOID, BYE)

BEAT = 12                    # 이만큼의 바퀴 동안 소식이 없으면 나간 사람으로 본다
MARCH = 4                    # 컴퓨터에게 공격 명령을 다시 내리는 간격 (게임 시간)
GAUGE = 4                    # 처음에 이만큼의 게임 시간 동안 바퀴 수를 재서 시계를 맞춘다
MOST_PERIOD = 32

# 값을 적어 두는 죽음 수. 게임은 P9~P12 의 죽음 수를 바꾸는 액션을 말없이 무시하므로 P1~P8 칸만 쓴다.
# 나간 사람의 칸도 믿지 않는다. 사람 칸은 그 사람의 트리거만 고치고, 남이 볼 값은 늘 있는 컴퓨터(P8) 칸에 둔다.
# 이 맵에서 P8 이나 사람이 가질 일이 없는 것만 골랐으니 정말 죽어서 값이 오르는 일도 없다(다크스웜은 디파일러가 만들어 뺐다).
MINE_VARS = dict(zip(
    ("stage", "half", "make", "army", "in", "fell", "won"),
    ("Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den",
     "Zerg Defiler Mound", "Zerg Greater Spire", "Zerg Queen's Nest")))
VAR_UNITS = (
    "Terran Command Center", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Supply Depot",
    "Terran Refinery", "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport",
    "Terran Control Tower", "Terran Science Facility", "Terran Covert Ops", "Terran Physics Lab",
    "Terran Machine Shop", "Terran Engineering Bay", "Terran Armory", "Terran Missile Turret", "Terran Bunker",
    "Protoss Nexus", "Protoss Robotics Facility", "Protoss Pylon", "Protoss Assimilator", "Protoss Observatory",
    "Protoss Gateway", "Protoss Photon Cannon", "Protoss Citadel of Adun", "Protoss Cybernetics Core",
    "Protoss Templar Archives", "Protoss Forge", "Protoss Stargate", "Protoss Fleet Beacon",
    "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Protoss Shield Battery",
    "Zerg Hatchery", "Zerg Evolution Chamber", "Zerg Ultralisk Cavern", "Zerg Spire", "Zerg Spawning Pool",
    "Zerg Creep Colony", "Zerg Spore Colony", "Zerg Sunken Colony", "Zerg Extractor", *MINE_VARS.values(),
    "Infested Command Center", "Ion Cannon", "Zerg Overmind (With Shell)", "Zerg Overmind",
    "Mature Crysalis", "Zerg Cerebrate", "Zerg Cerebrate Daggoth", "Stasis Cell/Prison", "Khaydarin Crystal Formation",
    "Protoss Temple", "Xel'Naga Temple", "Warp Gate", "Psi Disrupter", "Power Generator", "Overmind Cocoon",
    "Zerg Marker", "Terran Marker", "Protoss Marker", "Zerg Beacon", "Terran Beacon", "Protoss Beacon",
    "Zerg Flag Beacon", "Terran Flag Beacon", "Protoss Flag Beacon", "Floor Missile Trap", "Floor Gun Trap",
    "Left Wall Missile Trap", "Left Wall Flame Trap", "Right Wall Missile Trap", "Right Wall Flame Trap",
    "Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door",
    "Mineral Field (Type 1)", "Mineral Field (Type 2)", "Mineral Field (Type 3)", "Vespene Geyser",
    "Flag", "Young Chrysalis", "Psi Emitter", "Data Disc", "Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal",
    "Mineral Chunk (Type 1)", "Mineral Chunk (Type 2)", "Vespene Orb (Protoss Type 1)", "Vespene Orb (Protoss Type 2)",
    "Vespene Sac (Zerg Type 1)", "Vespene Sac (Zerg Type 2)", "Vespene Tank (Terran Type 1)", "Vespene Tank (Terran Type 2)")
MAIN_VARS = ("main", "goto", "clock", "cup", "set", "solo", "lone", "humans", "goal", "top",
             "passes", "period", "count", "tick", "march", "cside", "carmy", "cfell")
MAN_VARS = tuple(f"beat{p}" for p in range(1, MOST_PEOPLE + 1))
NODE_VARS = ("st", "go", "t", "draws", "over", "kill", "cpu", "in0", "in1", "fell0", "fell1")
HOST_VARS = {name: (HOST, unit) for name, unit in zip(
    MAIN_VARS + MAN_VARS + tuple(f"{v}{n}" for n in range(1, MOST_PEOPLE + 1) for v in NODE_VARS), VAR_UNITS)}


# --- 트리거 글 ---

def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def slot(name: str, who: str | None = None) -> tuple[str, str]:
    return (who or ME, MINE_VARS[name]) if name in MINE_VARS else HOST_VARS[name]


def var(name: str, n: int, how: str = "Exactly", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Deaths("{owner}", "{unit}", {how}, {n})'


def put(name: str, n: int, how: str = "Set To", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Set Deaths("{owner}", "{unit}", {how}, {n})'


def here(man: str) -> str:
    """아직 게임에 있는 사람인지. 나간 사람의 stage 는 옛 값이 남으므로 남의 stage 를 볼 때 늘 함께 본다."""
    return var(f"beat{man.split()[1]}", 1, "At least")


def none_left(who: str, kinds) -> list[str]:
    return [f'Command("{who}", "{u}", Exactly, 0)' for u in kinds]


def spans(n: int) -> int:
    """초를 게임 시간으로. 시계(tick)의 한 칸이다."""
    return max(1, scmap.game_ticks(n))


class Script:
    def __init__(self, design: dict, units: dict):
        self.d, self.units, self.theme = design, units, design["theme"]
        self.b = Bracket(design["seats"])
        self.men = [f"Player {p}" for p in range(1, self.b.people + 1)]
        self.t = {k: spans(v) for k, v in design["seconds"].items()}
        self.fill = {"goal": design["goal"], "win": design["win_points"], "solo_cups": design["solo_cups"],
                     "max_cups": design["max_cups"], "draws": design["draw_limit"]}
        self.armies: list[dict] = []                 # 서로 다른 부대. 번호는 1부터
        self.sets = []                               # 대회 차례: (왼쪽 부대, 오른쪽 부대, 컴퓨터가 쓸 부대 둘)
        for card in design["cards"]:
            sides = [self.army(card[s]) for s in SIDES]
            cpu = [self.army(cpu_army(card, s, units)) for s in SIDES]
            self.sets.append((sides, cpu))
            if card["left"] != card["right"]:        # 다음 대회에서 좌우를 바꿔 한 번 더
                self.sets.append((sides[::-1], cpu[::-1]))
        self.out: list[str] = []

    def army(self, units: dict) -> int:
        if units not in self.armies:
            self.armies.append(units)
        return self.armies.index(units) + 1

    # --- 짧은 이름 ---

    def add(self, owners, when, do, keep=True) -> None:
        owners = [owners] if isinstance(owners, str) else owners
        if not owners:
            return
        do = do + (["Preserve Trigger()"] if keep else [])
        if len(when) > 16 or len(do) > 64:
            raise ValueError("트리거 하나에 조건 16개, 액션 64개까지만 들어갑니다")
        self.out.append("Trigger(" + ",".join(f'"{o}"' for o in owners) + "){\nConditions:\n"
                        + "".join(f"\t{c};\n" for c in when) + "\nActions:\n"
                        + "".join(f"\t{a};\n" for a in do) + "}")

    def say(self, key: str, **kw) -> str:
        return f'Display Text Message(Always Display, "{esc(self.theme["messages"][key].format(**self.fill, **kw))}")'

    def army_text(self, a: int) -> str:
        return " + ".join(f"{self.theme['names'][u]} {n}" for u, n in self.armies[a - 1].items())

    def killers(self, a: int) -> list[str]:
        """이 부대에서 상대를 잡을 수 있는 유닛. 이것이 다 없어지면 진 것이다."""
        facts, out = self.units["fighters"], []
        for u in self.armies[a - 1]:
            if not facts[u].get("support"):
                out += [u] + facts[u].get("becomes", [])
        return list(dict.fromkeys(out))

    def create(self, who: str, a: int, place: str, size: float = 1) -> list[str]:
        out = []
        for unit, n in self.armies[a - 1].items():
            out.append(f'Create Unit("{who}", "{unit}", {max(1, round(n * size))}, "{place}")')
            energy = self.units["fighters"][unit].get("energy")
            if energy:
                out.append(f'Modify Unit Energy("{who}", "{unit}", {energy}, 0, "{place}")')   # 0 은 모두
        return out

    def mark(self, kind: str, n: int, side: int) -> list[str]:
        """대진표의 표시 유닛을 바꾼다."""
        at = pad(n, side)
        return [f'Remove Unit At Location("{ME}", "Any unit", All, "{at}")',
                f'Create Unit("{ME}", "{self.d["markers"][kind]}", 1, "{at}")']

    def seats(self):
        """(경기, 단계, 쪽, 그 자리에 올 수 있는 사람들)"""
        for n, (k, _) in enumerate(self.b.nodes, 1):
            for side in (0, 1):
                yield n, k, side, [f"Player {p}" for p in self.b.half(n, side)]

    # --- 사람 쪽 ---

    def people(self) -> None:
        add, b, playing = self.add, self.b, var("main", RUN)
        for p, man in enumerate(self.men, 1):
            path = [b.node(p, k) for k in range(1, b.rounds + 1)]
            add(man, ["Always()"], [f'Set Alliance Status("{q}", Enemy)' for q in self.men + [HOST] if q != man]
                + [f'Set Score("{ME}", Set To, 0, Custom)',
                   f'Set Mission Objectives("{esc(self.theme["objectives"].format(**self.fill))}")'], keep=False)
            add(man, ["Always()"],
                [f'Set Invincibility("{ME}", "Any unit", "{at}", enable)' for at in [room(p)] + [pad(*x) for x in path]]
                + [f'Set Invincibility("{ME}", "Any unit", "{field(n)}", disable)' for n, _ in path])
            add(man, [var("main", CUP)], [put("stage", 1)] + [put(v, 0) for v in ("make", "army", "in", "fell")]
                + [f'Remove Unit At Location("{ME}", "Any unit", All, "{at}")'
                   for at in [room(p)] + [pad(*x) for x in path[1:]]] + self.mark("wait", *path[0]))
        for n in range(1, self.d["max_cups"] + 1):
            add(self.men, [var("main", CUP), var("cup", n)], [self.say("cup", cup=n)])
        add(self.men, [var("main", CUP), var("solo", 1)], [self.say("solo")])
        self.prepare()
        self.enter()
        self.battle()
        for n, k, side, men in self.seats():
            self.result(n, k, side, men, playing)
        self.finish()
        for p, man in enumerate(self.men, 1):
            add(man, ["Always()"], [put(f"beat{p}", BEAT), put("humans", 1, "Add")])    # 늘 맨 끝

    def prepare(self) -> None:
        """대기실에 부대가 나온다. 상대와 두 부대를 알린다."""
        add, b = self.add, self.b
        for n, k, side, men in self.seats():
            now = [var("main", RUN), var("stage", k), var(f"st{n}", PREP)]
            add(men, now, [put("half", side + 1), put("make", 1), put("fell", 0), put("in", 0)] + self.mark("wait", n, side))
            for q in b.half(n, 1 - side):
                add(men, now + [var("stage", k, who=f"Player {q}"), here(f"Player {q}")], [self.say("versus", color=self.theme["colors"][q - 1])])
            add(men, now + [var(f"cpu{n}", 2 - side)], [self.say("versus_computer")])
        made = var("make", 1)
        for q, (sides, _) in enumerate(self.sets, 1):
            for h in (0, 1):
                add(self.men, [made, var("set", q), var("half", h + 1)], [put("army", sides[h])])
                foe = self.army_text(sides[1 - h])
                add(self.men, [made, var("set", q), var("half", h + 1), var("solo", 0)],
                    [self.say("armies", mine=self.army_text(sides[h]), foe=foe)])
                add(self.men, [made, var("set", q), var("half", h + 1), var("solo", 1)],
                    [self.say("my_army", mine=self.army_text(sides[h]))])
        fielded = sorted({a for sides, _ in self.sets for a in sides})
        for p, man in enumerate(self.men, 1):
            for a in fielded:
                add(man, [made, var("army", a)], self.create(ME, a, room(p)))
            add(man, [made], [f'Center View("{room(p)}")', put("make", 0)])

    def enter(self) -> None:
        """대기실의 부대가 통째로 경기장 자리로 옮겨 간다."""
        for p, man in enumerate(self.men, 1):
            for k in range(1, self.b.rounds + 1):
                n, side = self.b.node(p, k)
                self.add(man, [var("main", RUN), var("stage", k), var(f"st{n}", ENTER)],
                         [f'Move Unit("{ME}", "Any unit", All, "{room(p)}", "{seat(n, side)}")',
                          f'Set Invincibility("{ME}", "Any unit", "{field(n)}", disable)',
                          f'Center View("{seat(n, side)}")', put("in", 1), self.say("go")] + self.mark("fight", n, side))

    def battle(self) -> None:
        """전멸을 알리고, 연장전에는 하나씩 죽인다. 전멸을 먼저 보아 양쪽이 같은 바퀴에 판정된다."""
        add = self.add
        for a in range(1, len(self.armies) + 1):
            add(self.men, [var("in", 1), var("army", a)] + none_left(ME, self.killers(a)), [put("fell", 1)])
        for n, k, side, men in self.seats():
            on = [var("stage", k), var(f"st{n}", FIGHT)]
            add(men, on + [var("fell", 1)], [put(f"fell{side}{n}", 1)])
            add(men, on + [var(f"kill{n}", 1)], [f'Kill Unit At Location("{ME}", "Men", 1, "{field(n)}")'])
            add(men, on + [var(f"over{n}", 1)], [self.say("overtime")])
            add(men, on, [f'Kill Unit At Location("{ME}", "Men", All, "{at}")' for at in rings(self.d, n)])

    def result(self, n: int, k: int, side: int, men: list[str], playing: str) -> None:
        add, last = self.add, n == self.b.final
        leave = [put("in", 0), put("fell", 0)]
        won, lost = (LEFT, RIGHT) if side == 0 else (RIGHT, LEFT)
        mine = lambda st: [playing, var("stage", k), var(f"st{n}", st)]
        # 이기면 대진표의 다음 자리에도 표시 유닛이 선다
        up = []
        if not last:
            nxt, nxt_side = self.b.node(next(s for s in range(1, self.b.seats + 1) if self.b.node(s, k) == (n, side)), k + 1)
            up = self.mark("wait", nxt, nxt_side)
        add(men, mine(lost), leave + [put("stage", 0), self.say("lose")] + self.mark("lost", n, side))
        add(men, mine(VOID), leave + [put("stage", 0), self.say("draw_out")] + self.mark("lost", n, side))
        add(men, mine(DRAW), leave + [self.say("draw")])
        if last:                                     # 우승자의 stage 는 이 바퀴에 먼저 올랐을 수도 있다
            for man in men:
                add([m for m in self.men if m != man], [playing, var(f"st{n}", won), var("stage", k, "At least", who=man), here(man)],
                    [self.say("champion_other", color=self.theme["colors"][int(man[-1]) - 1])])
        rise = [put("stage", k + 1)] + self.mark("won", n, side) + up
        add(men, mine(won), leave + [f'Set Score("{ME}", Add, {self.d["win_points"]}, Custom)',
                                     self.say("champion" if last else "win")] + rise)
        add(men, mine(BYE), [self.say("bye")] + rise)

    def finish(self) -> None:
        add = self.add
        add(self.men, [f'Score("{ME}", Custom, At least, {self.d["goal"]})'], [put("goal", 1)])
        step = self.d["win_points"]
        for n in range(step, self.d["goal"] + step, step):
            enough = f'Score("{ME}", Custom, At least, {n})'
            add(self.men, [var("main", COUNT), enough, var("top", n - 1, "At most")], [put("top", n)])
            add(self.men, [var("main", TALLY), enough, var("top", n)], [put("won", 1)])
        add(self.men, [var("main", TALLY), var("won", 1)], [self.say("victory")])
        add(self.men, [var("main", TALLY), var("won", 0)], [self.say("defeat")])
        add(self.men, [var("main", FAILED)], [self.say("solo_fail")])
        over = [var("main", ENDING), var("clock", 0)]
        add(self.men, over + [var("won", 1)], ["Victory()"])
        add(self.men, over + [var("won", 0)], ["Defeat()"])

    # --- 진행(P8) 쪽 ---

    def host(self) -> None:
        add, b, d = self.add, self.b, self.d
        at = lambda *a: add(HOST, *a)
        go = lambda n: put("goto", n)
        add(HOST, ["Always()"], [f'Set Alliance Status("{p}", Enemy)' for p in self.men]
            + ["Leaderboard Computer Players(disable)",
               f'Leader Board Points("{esc(self.theme["board"].format(**self.fill))}", Custom)'], keep=False)

        # 나간 사람: 박자가 끊기면 유닛을 치운다. 대진에서는 here() 가 뺀다.
        at(["Always()"], [put(f"beat{p}", 1, "Subtract") for p in range(1, b.people + 1)])
        for p, man in enumerate(self.men, 1):
            at([var(f"beat{p}", 0)], [f'Kill Unit("{man}", "Any unit")'])
        self.keep_time()
        self.computer_army()
        for n in range(1, b.final + 1):
            self.referee(n)

        # 맵 전체의 흐름
        at([var("main", START_UP), var("period", 1, "At least"), var("humans", 1, "At least")], [go(CUP)])
        at([var("main", CUP)], [go(RUN)])
        for k, n in ((k, i) for i, (k, _) in enumerate(b.nodes, 1)):
            at([var("main", CUP)], [put(f"{v}{n}", 0) for v in NODE_VARS] + ([put(f"st{n}", OPEN)] if k == 1 else []))
        at([var("main", RUN), var(f"st{b.final}", DONE)], [go(REST), put("clock", self.t["rest"])])
        at([var("main", RUN), var("goal", 1)], [go(COUNT)])
        rest = [var("main", REST), var("clock", 0)]
        at(rest, [go(CUP)])
        at(rest + [var("cup", d["max_cups"], "At least")], [go(COUNT)])
        at(rest + [var("lone", 1), var("cup", d["solo_cups"], "At least")], [go(FAILED)])
        at([var("main", COUNT)], [go(TALLY)])
        for n in (TALLY, FAILED):
            at([var("main", n)], [go(ENDING), put("clock", self.t["ending"])])

        # 단계는 바퀴의 맨 끝에서만 바뀐다
        to = var("goto", CUP)
        at([to], [put("cup", 1, "Add"), put("set", 1, "Add"), put("solo", 0)])
        at([to, var("set", len(self.sets), "At least")], [put("set", len(self.sets))])    # 끝나면 마지막 조합
        at([to, var("humans", 1)], [put("solo", 1)])
        at([to, var("humans", 1), var("cup", 1)], [put("lone", 1)])                       # 처음부터 혼자
        for n in range(1, b.final + 1):
            for st in range(OPEN, DONE + 1):
                at([var(f"go{n}", st)], [put(f"st{n}", st), put(f"go{n}", 0)])
        for n in range(1, ENDING + 1):
            at([var("goto", n)], [put("main", n), put("goto", 0)])
        at(["Always()"], [put("humans", 0), put("tick", 0)])

    def keep_time(self) -> None:
        """시계. 하이퍼 트리거의 주기는 게임마다 다를 수 있어 처음에 직접 재서 맞춘다.

        게임 시간 2 부터 GAUGE 만큼 지나는 동안의 바퀴 수를 세고, 그 바퀴 수를 GAUGE 로 나눈 것이
        게임 시간 1(가장 빠름에서 약 0.67초)이다. 그 뒤로 그만큼 바퀴가 돌 때마다 tick 이 한 번 선다.
        """
        at = lambda *a: self.add(HOST, *a)
        at([var("period", 0), "Elapsed Time(At least, 2)"], [put("passes", 1, "Add")])
        for n in range(1, MOST_PERIOD + 1):
            low = [var("passes", GAUGE * n - GAUGE // 2, "At least")] if n > 1 else []
            at([var("period", 0), f"Elapsed Time(At least, {2 + GAUGE})"] + low
               + ([var("passes", GAUGE * n + GAUGE // 2 - 1, "At most")] if n < MOST_PERIOD else []), [put("period", n)])
            at([var("period", n), var("count", n, "At least")], [put("count", 0), put("tick", 1)])
        at([var("period", 1, "At least")], [put("count", 1, "Add")])
        ticking = var("tick", 1)
        at([ticking], [put("clock", 1, "Subtract"), put("march", 1, "Add")]
           + [put(f"t{n}", 1, "Subtract") for n in range(1, self.b.final + 1)])
        at([var("march", 4 * MARCH, "At least")], [put("march", 0)])

    def referee(self, n: int) -> None:
        """경기 하나의 심판."""
        b, t = self.b, self.t
        k = b.round_of(n)
        st = lambda s: var(f"st{n}", s)
        at = lambda when, do: self.add(HOST, [var("main", RUN)] + when, do)
        go = lambda s: put(f"go{n}", s)
        feeders = b.feeders(n)
        if feeders:
            at([st(IDLE)] + [var(f"st{f}", DONE) for f in feeders], [go(OPEN)])
        # 양쪽에 지금 누가 있는지. 시작할 때와 싸우는 동안 바퀴마다 다시 센다.
        for s in (OPEN, FIGHT):
            at([st(s)], [put(f"in0{n}", 0), put(f"in1{n}", 0)])
            for side in (0, 1):
                for p in b.half(n, side):
                    at([st(s), var("stage", k, who=f"Player {p}"), here(f"Player {p}")], [put(f"in{side}{n}", 1)])
        solo, who = var("solo", 1), lambda l, r: [var(f"in0{n}", l), var(f"in1{n}", r)]
        at([st(OPEN)] + who(0, 0), [go(DONE)])
        at([st(OPEN)] + who(1, 1), [go(PREP)])
        for l, r, cpu in ((1, 0, 2), (0, 1, 1)):     # 혼자일 때만 컴퓨터가 상대한다. 아니면 부전승
            at([st(OPEN), solo] + who(l, r), [go(PREP), put(f"cpu{n}", cpu), put("cside", cpu)])
            at([st(OPEN), var("solo", 0)] + who(l, r), [go(BYE)])
        at([st(BYE)], [go(DONE)])
        at([st(PREP)], [go(READY), put(f"t{n}", t["ready"])] + [put(f"{v}{n}", 0) for v in ("fell0", "fell1", "over", "kill")])
        at([st(READY), var(f"t{n}", 0)], [go(ENTER)])
        at([st(ENTER)], [go(FIGHT), put(f"t{n}", t["fight"]), put("march", 0)])
        self.computer(n, k, at, st)

        # 나간 사람의 쪽은 전멸로 친다
        for side in (0, 1):
            for cpu in (0, 2 - side):                # 그쪽이 컴퓨터가 아닐 때
                at([st(FIGHT), var(f"in{side}{n}", 0), var(f"cpu{n}", cpu)], [put(f"fell{side}{n}", 1)])

        # 연장전: 시계가 0 이 될 때마다 양쪽에서 하나씩
        at([var(f"over{n}", 1)], [put(f"over{n}", 2)])
        at([var(f"kill{n}", 1)], [put(f"kill{n}", 0)])
        at([st(FIGHT), var(f"t{n}", 0), var(f"over{n}", 0)], [put(f"over{n}", 1)])
        at([st(FIGHT), var(f"t{n}", 0)], [put(f"kill{n}", 1), put(f"t{n}", t["overtime"])])

        # 승패. 양쪽이 같은 바퀴에 전멸하면 비기고 다시 붙는다. 비기기만 하면 둘 다 탈락이다.
        fell = lambda l, r: [st(FIGHT), var(f"fell0{n}", l), var(f"fell1{n}", r)]
        limit = self.d["draw_limit"]
        at(fell(0, 1), [go(LEFT)])
        at(fell(1, 0), [go(RIGHT)])
        at(fell(1, 1) + [var(f"draws{n}", limit - 1, "At least")], [go(VOID)])
        at(fell(1, 1) + [var(f"draws{n}", limit - 2, "At most")], [go(DRAW), put(f"draws{n}", 1, "Add")])
        clear = [f'Remove Unit At Location("{p}", "Any unit", All, "{field(n)}")' for p in self.men + [HOST, "Player 12"]]
        at([st(DRAW)], clear + [go(PREP)])
        for s in (LEFT, RIGHT, VOID):
            at([st(s)], [go(WRAP), put(f"t{n}", t["result"])])
        at([st(WRAP), var(f"t{n}", 0)], clear + [go(DONE)])

    def computer_army(self) -> None:
        """컴퓨터가 지금 쓰는 부대와, 그 부대가 전멸했는지. 컴퓨터는 한 번에 한 경기만 뛰어 하나로 충분하다."""
        for side in (0, 1):
            for q, (_, cpu) in enumerate(self.sets, 1):
                self.add(HOST, [var("cside", side + 1), var("set", q)], [put("carmy", cpu[side])])
        self.add(HOST, ["Always()"], [put("cfell", 0)])
        for a in sorted({a for _, cpu in self.sets for a in cpu}):
            self.add(HOST, [var("carmy", a)] + none_left(HOST, self.killers(a)), [put("cfell", 1)])

    def computer(self, n: int, k: int, at, st) -> None:
        """혼자 하는 사람의 상대. 단계가 오를수록 부대가 커진다."""
        size = self.d["cpu_size"][k - 1]
        for side in (0, 1):
            mine = var(f"cpu{n}", side + 1)
            for a in sorted({cpu[side] for _, cpu in self.sets}):
                at([st(ENTER), mine, var("carmy", a)], self.create(HOST, a, seat(n, side), size))
            at([st(FIGHT), mine, var("cfell", 1)], [put(f"fell{side}{n}", 1)])
        busy = [st(FIGHT), var(f"cpu{n}", 1, "At least")]
        at(busy + [var(f"kill{n}", 1)], [f'Kill Unit At Location("{HOST}", "Men", 1, "{field(n)}")'])
        at(busy, [f'Kill Unit At Location("{HOST}", "Men", All, "{x}")' for x in rings(self.d, n)])
        for i, side in enumerate((0, 1, 0, 1)):
            at(busy + [var("march", i * MARCH)], [f'Order("{HOST}", "Men", "{field(n)}", "{seat(n, side)}", attack)'])

    def text(self, extra: str = "") -> str:
        self.out = []
        self.people()
        self.host()
        extra = [extra.strip()] if extra.strip() else []
        return scmap.TRIGGER_SEP.join(self.out + extra + scmap.hyper_triggers(HOST))
