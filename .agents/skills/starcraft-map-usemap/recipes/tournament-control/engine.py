"""대진과 승부를 돌리는 트리거. 규칙·수치·조합·글·자리는 모두 설계에서 받는다.

한 바퀴에서 P1~P7 의 트리거가 먼저, P8(진행을 맡은 컴퓨터)의 트리거가 나중에 돈다.
경기마다 상태(st)가 따로 있고, 옮길 상태는 go 에 적어 두었다가 P8 목록 맨 끝에서만 옮긴다.
그래서 '한 바퀴짜리' 상태에서는 사람 쪽 트리거가 꼭 한 번씩만 돈다.

사람마다 지금 서 있는 자리(at)를 하나 든다. 자리 번호와 이기거나 지면 갈 곳은 layout.Bracket 이 대진표에서 뽑는다.
승자 진출이든 돌려 붙기든 패자부활이든 여기서는 "이 자리에서 이기면 저 자리로" 일 뿐이다.
"""
from __future__ import annotations

import math
import random

from layout import SIDES, Bracket, cpu_army, field, mid, pad, rings, room, scmap, seat, zones

ME, HOST = "Current Player", "Player 8"

# 맵 전체의 단계. (한) 은 한 바퀴만 머문다.
START_UP, CUP, RUN, REST, COUNT, TALLY, FAILED, ENDING = range(8)       # CUP COUNT TALLY FAILED (한)
# 경기 하나의 상태
IDLE, OPEN, PREP, READY, ENTER, FIGHT, LEFT, RIGHT, DRAW, VOID, BYE, SETL, SETR, WRAP, DONE = range(15)
ONE_PASS = (OPEN, PREP, ENTER, LEFT, RIGHT, DRAW, VOID, BYE, SETL, SETR)

BEAT = 12                    # 이만큼의 바퀴 동안 소식이 없으면 나간 사람으로 본다
MARCH = 4                    # 컴퓨터에게 공격 명령을 다시 내리는 간격 (게임 시간)
GAUGE = 4                    # 처음에 이만큼의 게임 시간 동안 바퀴 수를 재서 시계를 맞춘다
MOST_PERIOD = 32
MIXES, DECKS = 5, 4          # 자리 섞기 32가지, 조합 차례 16가지. 스위치 몇 개를 던져 고른다

# 값을 적어 두는 죽음 수. 게임은 P9~P12 의 죽음 수를 바꾸는 액션을 말없이 무시하므로 P1~P8 칸만 쓴다.
# 나간 사람의 칸도 믿지 않는다. 사람 칸은 그 사람의 트리거만 고치고, 남이 볼 값은 늘 있는 컴퓨터(P8) 칸에 둔다.
# 이 맵에서 P8 이나 사람이 가질 일이 없는 것만 골랐으니 정말 죽어서 값이 오르는 일도 없다(다크스웜은 디파일러가 만들어 뺐다).
MINE_VARS = dict(zip(
    ("at", "half", "make", "army", "in", "fell", "won"),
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
# 위의 것으로 모자라면 설계에 안 나오는 영웅의 칸을 쓴다
SPARE_UNITS = (
    "Cave", "Cave-in", "Cantina", "Mining Platform", "Independent Command Center", "Independent Starport", "Jump Gate", "Ruins",
    "Kyadarin Crystal Formation", "Edmund Duke (Siege Tank)", "Raszagal (Dark Templar)", "Gerard DuGalle (Ghost)",
    "Sarah Kerrigan (Ghost)", "Alan Schezar (Goliath)", "Jim Raynor (Vulture)", "Jim Raynor (Marine)", "Tom Kazansky (Wraith)",
    "Magellan (Science Vessel)", "Edmund Duke (Siege Mode)", "Arcturus Mengsk (Battlecruiser)", "Hyperion (Battlecruiser)",
    "Norad II (Battlecruiser)", "Matriarch (Queen)", "Infested Kerrigan (Infested Terran)", "Unclean One (Defiler)",
    "Hunter Killer (Hydralisk)", "Devouring One (Zergling)", "Kukulza (Mutalisk)", "Kukulza (Guardian)", "Yggdrasill (Overlord)",
    "Zeratul (Dark Templar)", "Tassadar/Zeratul (Archon)", "Fenix (Zealot)", "Fenix (Dragoon)", "Tassadar (Templar)", "Mojo (Scout)",
    "Warbringer (Reaver)", "Gantrithor (Carrier)", "Danimoth (Arbiter)", "Aldaris (Templar)", "Artanis (Scout)",
    "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran", "Gui Montag (Firebat)", "Torrasque (Ultralisk)")
MAIN_VARS = ("main", "goto", "clock", "cup", "set", "card", "deck", "mix", "solo", "lone", "humans", "goal", "top",
             "passes", "period", "count", "tick", "march", "carmy0", "carmy1", "champ", "cheer")
NODE_VARS = ("st", "go", "t", "draws", "over", "kill", "cpu", "in0", "in1", "fell0", "fell1")


class NoRoom(ValueError):
    """변수로 쓸 죽음 수가 모자란다."""


def node_vars(design: dict) -> list[str]:
    """경기마다 하나씩 있어야 하는 변수. 안 쓰는 규칙의 것은 뺀다."""
    rules, best = design["rules"], design["rules"]["best_of"]
    return [*NODE_VARS, *(("w0", "w1") if best != 1 and best != [1] * len(best if isinstance(best, list) else []) else ()),
            *(("near0", "near1", "hold0", "hold1", "tell") if hold(design) else ()), *(("zone", "zt") if rules["overtime"] == "shrink" else ())]


def variables(design: dict, b: Bracket) -> dict[str, tuple[str, str]]:
    """이 설계가 쓰는 P8 의 변수 이름 → (플레이어, 유닛). main 은 늘 맨 앞의 유닛이다."""
    each = node_vars(design)
    names = [*MAIN_VARS, *(f"beat{p}" for p in range(1, b.people + 1)), *(f"{v}{n}" for n in b.games for v in each)]
    seen = {u for c in design["cards"] for side in (c["left"], c["right"], *c.get("cpu", {}).values()) for u in side} | set(design["markers"].values())
    seen |= {design["rules"]["win"].get("marker")} if hold(design) else set()
    pool = [u for u in (*VAR_UNITS, *SPARE_UNITS) if u not in seen]
    if len(names) > len(pool):
        raise NoRoom(f"경기 {b.count}개를 돌릴 변수 {len(names)}개를 둘 자리가 {len(pool)}개뿐입니다. rules.bracket 의 경기 수를 줄이세요")
    return {name: (HOST, unit) for name, unit in zip(names, pool)}


def hold(design: dict) -> int:
    """자리를 이만큼(초) 차지하면 이긴다. 그런 규칙이 아니면 0."""
    win = design["rules"]["win"]
    return win["hold"] if isinstance(win, dict) else 0


def per_round(v, rounds: int) -> list:
    """단계마다의 값. 하나만 적으면 모든 단계에 같다."""
    return list(v) if isinstance(v, list) else [v] * rounds


# --- 트리거 글 ---

def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def none_left(who: str, kinds, place: str | None = None) -> list[str]:
    return [f'Bring("{who}", "{u}", "{place}", At most, 0)' if place else f'Command("{who}", "{u}", At most, 0)' for u in kinds]


def spans(n: float) -> int:
    """초를 게임 시간으로. 시계(tick)의 한 칸이다."""
    return max(1, scmap.game_ticks(n))


class Script:
    def __init__(self, design: dict, units: dict):
        self.d, self.units, self.theme, self.rules = design, units, design["theme"], design["rules"]
        self.b = Bracket(design)
        self.vars = variables(design, self.b)
        self.men = [f"Player {p}" for p in range(1, self.b.people + 1)]
        self.t = {k: spans(v) for k, v in design["seconds"].items()}
        self.points = per_round(design["win_points"], self.b.rounds)
        self.best = per_round(self.rules["best_of"], self.b.rounds)
        self.size = per_round(design["cpu_size"], self.b.rounds)
        self.hold = spans(hold(design)) if hold(design) else 0
        self.solo_goal = design.get("solo_goal") or design["goal"]
        self.fill = {"goal": design["goal"], "solo_goal": self.solo_goal, "win": self.points[0], "last_win": self.points[-1],
                     "solo_cups": design["solo_cups"], "max_cups": design["max_cups"], "draws": design["draw_limit"], "hold": hold(design)}
        self.armies: list[tuple] = []                # 서로 다른 부대 (유닛, 대장). 번호는 1부터
        self.sets, blocks = [], []                   # 나올 수 있는 것: (왼쪽 부대, 오른쪽 부대), 컴퓨터가 쓸 부대 둘
        for card in design["cards"]:
            chief = card.get("leader", {})
            sides = [self.army(card[s], chief.get(s)) for s in SIDES]
            cpu = [self.army(cpu_army(card, s, units), chief.get(s)) for s in SIDES]
            block = [(sides, cpu)]
            if self.rules["swap"] and card["left"] != card["right"]:        # 다음 대회에서 좌우를 바꿔 한 번 더
                block.append((sides[::-1], cpu[::-1]))
            blocks.append(list(range(len(self.sets) + 1, len(self.sets) + len(block) + 1)))
            self.sets += block
        self.decks = self.shuffled(blocks)
        self.out: list[str] = []

    def shuffled(self, blocks: list[list[int]]) -> list[list[int]]:
        """조합이 나오는 차례들. 랜덤이면 여러 벌을 만들어 두고 게임이 한 벌을 뽑는다."""
        order, last = self.rules["order"], self.rules["after_last"] == "last"
        if order == "listed":
            return [[i for x in blocks for i in x]]
        front = order if isinstance(order, int) else 0
        tail = blocks[-1:] if last else []           # 끝없이 되풀이될 마지막 조합은 자리를 지킨다
        middle = blocks[front:len(blocks) - len(tail)]
        rng, out = random.Random(len(blocks) * 97 + front), []
        for _ in range(1 << DECKS):
            rng.shuffle(middle)
            out.append([i for x in blocks[:front] + middle + tail for i in x])
        return out

    def army(self, units: dict, chief: str | None = None) -> int:
        if (units, chief) not in self.armies:
            self.armies.append((units, chief))
        return self.armies.index((units, chief)) + 1

    # --- 짧은 이름 ---

    def slot(self, name: str, who: str | None = None) -> tuple[str, str]:
        return (who or ME, MINE_VARS[name]) if name in MINE_VARS else self.vars[name]

    def var(self, name: str, n: int, how: str = "Exactly", who: str | None = None) -> str:
        owner, unit = self.slot(name, who)
        return f'Deaths("{owner}", "{unit}", {how}, {n})'

    def put(self, name: str, n: int, how: str = "Set To") -> str:
        owner, unit = self.slot(name)
        return f'Set Deaths("{owner}", "{unit}", {how}, {n})'

    def here(self, p: int) -> str:
        """아직 게임에 있는 사람인지. 나간 사람의 at 은 옛 값이 남으므로 남의 at 을 볼 때 늘 함께 본다."""
        return self.var(f"beat{p}", 1, "At least")

    def add(self, owners, when, do, keep=True) -> None:
        owners = [owners] if isinstance(owners, str) else owners
        if not owners or not do:
            return
        do = do + (["Preserve Trigger()"] if keep else [])
        if len(when) > 16 or len(do) > 64:
            raise ValueError("트리거 하나에 조건 16개, 액션 64개까지만 들어갑니다")
        self.out.append("Trigger(" + ",".join(f'"{o}"' for o in owners) + "){\nConditions:\n"
                        + "".join(f"\t{c};\n" for c in when) + "\nActions:\n"
                        + "".join(f"\t{a};\n" for a in do) + "}")

    def say(self, key: str, **kw) -> list[str]:
        """글과, 설계에 있으면 소리."""
        out = [f'Display Text Message(Always Display, "{esc(self.theme["messages"][key].format(**self.fill | kw))}")']
        sound = self.theme.get("sounds", {}).get(key)
        return out + ([f'Play WAV("{scmap.wav_trigger_literal(sound)}", 0)'] if sound else [])

    def army_text(self, a: int) -> str:
        return " + ".join(f"{self.theme['names'][u]} {n}" for u, n in self.armies[a - 1][0].items())

    def killers(self, a: int) -> list[str]:
        """이 부대에서 다 없어지면 지는 유닛. 대장이 있으면 대장, 아니면 상대를 잡을 수 있는 유닛 모두."""
        facts, (army, chief), out = self.units["fighters"], self.armies[a - 1], []
        for u in [chief] if chief else army:
            if chief or not facts[u].get("support"):
                out += [u] + facts[u].get("becomes", [])
        return list(dict.fromkeys(out))

    def create(self, who: str, a: int, place: str, size: float = 1) -> list[str]:
        out, (army, chief) = [], self.armies[a - 1]
        for unit, n in army.items():
            out.append(f'Create Unit("{who}", "{unit}", {n if unit == chief else max(1, round(n * size))}, "{place}")')
            energy = self.units["fighters"][unit].get("energy")
            if energy:
                out.append(f'Modify Unit Energy("{who}", "{unit}", {energy}, 0, "{place}")')   # 0 은 모두
        return out

    def mark(self, kind: str, n: int, side: int) -> list[str]:
        """대진표의 표시를 바꾼다. 표시를 비워 두기로 한 상태면 치우기만 한다."""
        if not self.d["board"]:
            return []
        at, unit = pad(n, side), self.d["markers"][kind]
        return [f'Remove Unit At Location("{ME}", "Any unit", All, "{at}")'] + (
            [f'Create Unit("{ME}", "{unit}", 1, "{at}")'] if unit else [])

    def arrive(self, code: int) -> list[str]:
        """다음에 설 자리로 간다. 0 이면 이번 대회가 끝난 것이다."""
        return [self.put("at", code)] + (self.mark("wait", *self.b.place(code)) if code else [])

    def seats(self):
        """(경기, 단계, 쪽, 자리 번호, 그 자리에 올 수 있는 사람들)"""
        for n in self.b.games:
            for side in (0, 1):
                code = self.b.code(n, side)
                yield n, self.b.round_of(n), side, code, [f"Player {p}" for p in self.b.who(code)]

    # --- 사람 쪽 ---

    def people(self) -> None:
        add, b, var, put = self.add, self.b, self.var, self.put
        for p, man in enumerate(self.men, 1):
            mine = [code for *_, code, men in self.seats() if man in men]
            pads = [pad(*b.place(c)) for c in mine] if self.d["board"] else []
            fields = [field(a) for a in dict.fromkeys(b.arena(b.place(c)[0]) for c in mine)]
            add(man, ["Always()"], [f'Set Alliance Status("{q}", Enemy)' for q in self.men + [HOST] if q != man]
                + [f'Set Score("{ME}", Set To, 0, Custom)',
                   f'Set Mission Objectives("{esc(self.theme["objectives"].format(**self.fill))}")'], keep=False)
            add(man, ["Always()"],
                [f'Set Invincibility("{ME}", "Any unit", "{at}", enable)' for at in [room(p)] + pads]
                + [f'Set Invincibility("{ME}", "Any unit", "{at}", disable)' for at in fields])
            add(man, [var("main", CUP)], [put(v, 0) for v in ("make", "army", "in", "fell")]
                + [f'Remove Unit At Location("{ME}", "Any unit", All, "{at}")' for at in [room(p)] + pads])
            for i, start in enumerate(b.starts(MIXES), 1):
                when = [var("main", CUP)] + ([var("mix", i)] if b.shuffle else [])
                add(man, when, self.arrive(start[p - 1]))
        for n in range(1, self.d["max_cups"] + 1):
            add(self.men, [var("main", CUP), var("cup", n)], self.say("cup", cup=n))
        add(self.men, [var("main", CUP), var("solo", 1)], self.say("solo"))
        self.prepare()
        self.enter()
        self.battle()
        for x in self.seats():
            self.result(*x)
        self.finish()
        for p, man in enumerate(self.men, 1):
            add(man, ["Always()"], [put(f"beat{p}", BEAT), put("humans", 1, "Add")])    # 늘 맨 끝

    def prepare(self) -> None:
        """대기실에 부대가 나온다. 상대와 두 부대를 알린다."""
        add, b, var, put = self.add, self.b, self.var, self.put
        for n, k, side, code, men in self.seats():
            now = [var("main", RUN), var("at", code), var(f"st{n}", PREP)]
            add(men, now, [put("half", side + 1), put("make", 1), put("fell", 0), put("in", 0)] + self.mark("wait", n, side))
            foe = b.code(n, 1 - side)
            for q in b.who(foe):
                add([m for m in men if m != f"Player {q}"], now + [var("at", foe, who=f"Player {q}"), self.here(q)],
                    self.say("versus", color=self.theme["colors"][q - 1]))
            add(men, now + [var(f"cpu{n}", 2 - side)], self.say("versus_computer"))
        made = var("make", 1)
        for q, (sides, _) in enumerate(self.sets, 1):
            for h in (0, 1):
                mine, foe = (self.army_text(a) for a in (sides[h], sides[1 - h]))
                add(self.men, [made, var("card", q), var("half", h + 1)], [put("army", sides[h])])
                add(self.men, [made, var("card", q), var("half", h + 1), var("solo", 0)], self.say("armies", mine=mine, foe=foe))
                add(self.men, [made, var("card", q), var("half", h + 1), var("solo", 1)], self.say("my_army", mine=mine))
        fielded = sorted({a for sides, _ in self.sets for a in sides})
        for p, man in enumerate(self.men, 1):
            for a in fielded:
                add(man, [made, var("army", a)], self.create(ME, a, room(p)))
            add(man, [made], [f'Center View("{room(p)}")', put("make", 0)])

    def enter(self) -> None:
        """대기실의 부대가 통째로 경기장 자리로 옮겨 간다."""
        for n, k, side, code, men in self.seats():
            to = seat(self.b.arena(n), side)
            for man in men:
                self.add(man, [self.var("main", RUN), self.var("at", code), self.var(f"st{n}", ENTER)],
                         [f'Move Unit("{ME}", "Any unit", All, "{room(int(man[-1]))}", "{to}")',
                          f'Set Invincibility("{ME}", "Any unit", "{field(self.b.arena(n))}", disable)',
                          f'Center View("{to}")', self.put("in", 1)] + self.say("go") + self.mark("fight", n, side))

    def battle(self) -> None:
        """전멸을 알리고, 연장전에는 하나씩 죽인다. 전멸을 먼저 보아 양쪽이 같은 바퀴에 판정된다."""
        add, var, put = self.add, self.var, self.put
        for a in sorted({a for sides, _ in self.sets for a in sides}):
            add(self.men, [var("in", 1), var("army", a)] + none_left(ME, self.killers(a)), [put("fell", 1)])
        for n, k, side, code, men in self.seats():
            on, a = [var("at", code), var(f"st{n}", FIGHT)], self.b.arena(n)
            add(men, on + [var("fell", 1)], [put(f"fell{side}{n}", 1)])
            self.squeeze(men, ME, on, n, a)
            add(men, on + [var(f"over{n}", 1)], self.say("overtime"))
            add(men, on, [f'Kill Unit At Location("{ME}", "Men", All, "{at}")' for at in rings(self.d, a)])
            if self.hold:
                add(men, on + [f'Bring("{ME}", "Men", "{mid(a)}", At least, 1)'], [put(f"near{side}{n}", 1)])
                for who, key in ((side, "hold_mine"), (1 - side, "hold_foe")):
                    add(men, on + [var(f"tell{n}", who + 1)], self.say(key))

    def squeeze(self, owners, who: str, on: list[str], n: int, a: int) -> None:
        """연장전. drain 과 count 는 아무 데서나 하나씩, shrink 는 바깥 띠에서부터 죽는다."""
        kill = lambda at: f'Kill Unit At Location("{who}", "Men", 1, "{at}")'
        beat = on + [self.var(f"kill{n}", 1)]
        if self.rules["overtime"] != "shrink":
            self.add(owners, beat, [kill(field(a))])
            return
        strips = zones(self.d, a)
        for z, names in enumerate(strips, 1):
            self.add(owners, beat + [self.var(f"zone{n}", z, "At least")], [kill(at) for at in names])
        self.add(owners, beat + [self.var(f"zone{n}", len(strips) + 1, "At least")], [kill(field(a))])

    def result(self, n: int, k: int, side: int, code: int, men: list[str]) -> None:
        add, var, put, last = self.add, self.var, self.put, n == self.b.final
        leave = [put("in", 0), put("fell", 0)]
        won, lost = (LEFT, RIGHT) if side == 0 else (RIGHT, LEFT)
        mine = lambda st: [var("main", RUN), var("at", code), var(f"st{n}", st)]
        up, down = self.arrive(self.b.up[code]), self.arrive(self.b.down[code])
        points = self.points[k - 1]
        if self.best[k - 1] > 1:
            for st, key in ((SETL if side == 0 else SETR, "set_win"), (SETR if side == 0 else SETL, "set_lose")):
                add(men, mine(st), leave + self.say(key))
        add(men, mine(DRAW), leave + self.say("draw"))
        for man in men if last else []:              # 진 사람과 구경하던 사람에게 다음 바퀴에 우승자를 알린다
            add(man, mine(won), [put("champ", int(man[-1]))])
        # at 을 바꾸는 것은 맨 뒤. 한 바퀴에 둘이 잇달아 걸리지 않게 이긴 쪽과 진 쪽은 상태로 갈린다
        add(men, mine(won), leave + [f'Set Score("{ME}", Add, {points}, Custom)'] + self.say("champion" if last else "win", win=points)
            + self.mark("won", n, side) + up)
        add(men, mine(BYE), self.say("bye") + self.mark("won", n, side) + up)
        add(men, mine(lost), leave + self.say("lose" if not self.b.down[code] else "lose_next") + self.mark("lost", n, side) + down)
        # 둘 다 떨어지면 패자 자리 하나에 둘이 가게 되므로 거기서 끝낸다. 돌려 붙는 대진은 저마다 자기 다음 경기로 간다
        out = down if self.b.down[code] != self.b.down[self.b.code(n, 1 - side)] else self.arrive(0)
        add(men, mine(VOID), leave + self.say("draw_out") + self.mark("lost", n, side) + out)

    def finish(self) -> None:
        add, var, put, goal = self.add, self.var, self.put, self.d["goal"]
        score = lambda n: f'Score("{ME}", Custom, At least, {n})'
        for p, man in enumerate(self.men, 1):
            if self.b.final:
                add([m for m in self.men if m != man], [var("champ", p)], self.say("champion_other", color=self.theme["colors"][p - 1]))
        if goal:
            add(self.men, [score(goal)], [put("goal", 1)])
        if self.solo_goal != goal:
            add(self.men, [var("lone", 1), score(self.solo_goal)], [put("goal", 1)])
        step = math.gcd(*self.points)
        for n in range(step, self.b.most(self.points, goal, self.d["max_cups"]) + step, step):
            add(self.men, [var("main", COUNT), score(n), var("top", n - 1, "At most")], [put("top", n)])
            add(self.men, [var("main", TALLY), score(n), var("top", n)], [put("won", 1)])
        add(self.men, [var("main", TALLY), var("won", 1)], self.say("victory"))
        add(self.men, [var("main", TALLY), var("won", 0)], self.say("defeat"))
        add(self.men, [var("main", FAILED)], self.say("solo_fail"))
        over = [var("main", ENDING), var("clock", 0)]
        add(self.men, over + [var("won", 1)], ["Victory()"])
        add(self.men, over + [var("won", 0)], ["Defeat()"])

    # --- 진행(P8) 쪽 ---

    def host(self) -> None:
        add, b, d, var, put = self.add, self.b, self.d, self.var, self.put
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
        for q, (_, cpu) in enumerate(self.sets, 1):
            at([var("card", q)], [put(f"carmy{i}", cpu[i]) for i in (0, 1)])
        for n in b.games:
            self.referee(n)
        at([var("cheer", 1)], [put("champ", 0), put("cheer", 0)])              # 우승 알림은 한 바퀴만
        at([var("champ", 1, "At least")], [put("cheer", 1)])

        # 맵 전체의 흐름
        at([var("main", START_UP), var("period", 1, "At least"), var("humans", 1, "At least")], [go(CUP)])
        at([var("main", CUP)], [go(RUN)])
        for n in b.games:
            at([var("main", CUP)], [put(f"{v}{n}", 0) for v in node_vars(d)] + ([] if b.feeders(n) else [put(f"st{n}", OPEN)]))
        at([var("main", RUN)] + [var(f"st{n}", DONE) for n in b.ends], [go(REST), put("clock", self.t["rest"])])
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
        self.deal(at, to)
        at([to, var("humans", 1)], [put("solo", 1)])
        at([to, var("humans", 1), var("cup", 1)], [put("lone", 1)])                       # 처음부터 혼자
        for n in b.games:
            for st in range(OPEN, DONE + 1):
                at([var(f"go{n}", st)], [put(f"st{n}", st), put(f"go{n}", 0)])
        for n in range(1, ENDING + 1):
            at([var("goto", n)], [put("main", n), put("goto", 0)])
        at(["Always()"], [put("humans", 0), put("tick", 0)])

    def deal(self, at, to: str) -> None:
        """이번 대회의 조합과 자리를 정한다."""
        var, put, many = self.var, self.put, len(self.sets)

        def toss(when, name, bits, first):
            """스위치를 던져 name 을 1 ~ 2^bits 로 만든다."""
            at(when, [put(name, 1)] + [f'Set Switch("Switch{first + i}", randomize)' for i in range(bits)])
            for i in range(bits):
                at(when + [f'Switch("Switch{first + i}", set)'], [put(name, 1 << i, "Add")])

        at([to, var("set", many + 1, "At least")], [put("set", many if self.rules["after_last"] == "last" else 1)])
        if len(self.decks) > 1:
            toss([to, var("set", 1)], "deck", DECKS, 1)
        for k, deck in enumerate(self.decks, 1):
            for i, card in enumerate(deck, 1):
                at([to, var("set", i)] + ([var("deck", k)] if len(self.decks) > 1 else []), [put("card", card)])
        if self.b.shuffle:
            toss([to], "mix", MIXES, 1 + DECKS)

    def keep_time(self) -> None:
        """시계. 하이퍼 트리거의 주기는 게임마다 다를 수 있어 처음에 직접 재서 맞춘다.

        게임 시간 2 부터 GAUGE 만큼 지나는 동안의 바퀴 수를 세고, 그 바퀴 수를 GAUGE 로 나눈 것이
        게임 시간 1(가장 빠름에서 약 0.67초)이다. 그 뒤로 그만큼 바퀴가 돌 때마다 tick 이 한 번 선다.
        """
        at, var, put = lambda *a: self.add(HOST, *a), self.var, self.put
        at([var("period", 0), "Elapsed Time(At least, 2)"], [put("passes", 1, "Add")])
        for n in range(1, MOST_PERIOD + 1):
            low = [var("passes", GAUGE * n - GAUGE // 2, "At least")] if n > 1 else []
            at([var("period", 0), f"Elapsed Time(At least, {2 + GAUGE})"] + low
               + ([var("passes", GAUGE * n + GAUGE // 2 - 1, "At most")] if n < MOST_PERIOD else []), [put("period", n)])
            at([var("period", n), var("count", n, "At least")], [put("count", 0), put("tick", 1)])
        at([var("period", 1, "At least")], [put("count", 1, "Add")])
        ticking = var("tick", 1)
        at([ticking], [put("clock", 1, "Subtract"), put("march", 1, "Add")]
           + [put(f"{v}{n}", 1, "Subtract") for n in self.b.games for v in ("t", "zt") if f"{v}{n}" in self.vars])
        at([var("march", 4 * MARCH, "At least")], [put("march", 0)])

    def referee(self, n: int) -> None:
        """경기 하나의 심판."""
        b, t, var, put = self.b, self.t, self.var, self.put
        k, a = b.round_of(n), b.arena(n)
        st = lambda s: var(f"st{n}", s)
        at = lambda when, do: self.add(HOST, [var("main", RUN)] + when, do)
        go = lambda s: put(f"go{n}", s)
        if b.feeders(n):
            at([st(IDLE)] + [var(f"st{f}", DONE) for f in b.feeders(n)], [go(OPEN)])
        # 양쪽에 지금 누가 있는지. 시작할 때와 싸우는 동안 바퀴마다 다시 센다.
        for s in (OPEN, FIGHT):
            at([st(s)], [put(f"in0{n}", 0), put(f"in1{n}", 0)])
            for side in (0, 1):
                for p in b.who(b.code(n, side)):
                    at([st(s), var("at", b.code(n, side), who=f"Player {p}"), self.here(p)], [put(f"in{side}{n}", 1)])
        who = lambda l, r: [var(f"in0{n}", l), var(f"in1{n}", r)]
        fill = [] if self.rules["fill"] else [var("solo", 1)]
        at([st(OPEN)] + who(0, 0), [go(DONE)])
        at([st(OPEN)] + who(1, 1), [go(PREP)])
        for l, r, cpu in ((1, 0, 2), (0, 1, 1)):     # 상대가 없으면 부전승. 혼자이거나 빈자리를 채우는 맵이면 컴퓨터가 상대한다
            at([st(OPEN)] + who(l, r), [go(BYE)])
            at([st(OPEN)] + fill + who(l, r), [go(PREP), put(f"cpu{n}", cpu)])
        at([st(BYE)], [go(DONE)])
        zone = ("zone",) if f"zone{n}" in self.vars else ()
        near = tuple(f"hold{i}" for i in (0, 1)) if self.hold else ()
        at([st(PREP)], [go(READY), put(f"t{n}", t["ready"])] + [put(f"{v}{n}", 0) for v in ("fell0", "fell1", "over", "kill", *zone, *near)])
        at([st(READY), var(f"t{n}", 0)], [go(ENTER)])
        at([st(ENTER)], [go(FIGHT), put(f"t{n}", t["fight"]), put("march", 0)])
        self.computer(n, k, a, at, st)

        # 나간 사람의 쪽은 전멸로 친다
        for side in (0, 1):
            for cpu in (0, 2 - side):                # 그쪽이 컴퓨터가 아닐 때
                at([st(FIGHT), var(f"in{side}{n}", 0), var(f"cpu{n}", cpu)], [put(f"fell{side}{n}", 1)])
        if self.hold:
            self.keep_ground(n, at, st)

        # 연장전: 시계가 0 이 될 때마다 양쪽에서 하나씩. count 는 쉬지 않고 죽여 많이 남은 쪽이 이긴다
        slow = 0 if self.rules["overtime"] == "count" else t["overtime"]
        at([var(f"over{n}", 1)], [put(f"over{n}", 2)])
        at([var(f"kill{n}", 1)], [put(f"kill{n}", 0)])
        if zone:
            at([st(FIGHT), var(f"over{n}", 2), var(f"zt{n}", 0)], [put(f"zone{n}", 1, "Add"), put(f"zt{n}", t["shrink"])])
        at([st(FIGHT), var(f"t{n}", 0), var(f"over{n}", 0)], [put(f"over{n}", 1)] + [put(f"{v}{n}", x) for v, x in (("zone", 1), ("zt", t.get("shrink"))) if zone])
        at([st(FIGHT), var(f"t{n}", 0)], [put(f"kill{n}", 1), put(f"t{n}", slow)])

        # 승패. 양쪽이 같은 바퀴에 전멸하면 비기고 다시 붙는다. 비기기만 하면 둘 다 탈락이다.
        fell = lambda l, r: [st(FIGHT), var(f"fell0{n}", l), var(f"fell1{n}", r)]
        limit, need = self.d["draw_limit"], self.best[k - 1] // 2 + 1
        for i, l, r, win, part in ((0, 0, 1, LEFT, SETL), (1, 1, 0, RIGHT, SETR)):
            if need > 1:
                at(fell(l, r) + [var(f"w{i}{n}", need - 2, "At most")], [go(part), put(f"draws{n}", 0)])
                at(fell(l, r) + [var(f"w{i}{n}", need - 1, "At least")], [go(win)])
                at([st(part)], [put(f"w{i}{n}", 1, "Add")])
            else:
                at(fell(l, r), [go(win)])
        at(fell(1, 1) + [var(f"draws{n}", limit - 1, "At least")], [go(VOID)])
        at(fell(1, 1) + [var(f"draws{n}", limit - 2, "At most")], [go(DRAW), put(f"draws{n}", 1, "Add")])
        # 시야를 밝히는 유닛까지 지우지 않게 Men 만 치운다
        clear = [f'Remove Unit At Location("{p}", "Men", All, "{field(a)}")' for p in self.men + [HOST, "Player 12"]]
        for s in (DRAW, SETL, SETR) if need > 1 else (DRAW,):
            at([st(s)], clear + [go(PREP)])
        for s in (LEFT, RIGHT, VOID):
            at([st(s)], [go(WRAP), put(f"t{n}", t["result"])])
        at([st(WRAP), var(f"t{n}", 0)], clear + [go(DONE)])

    def keep_ground(self, n: int, at, st) -> None:
        """가운데 자리를 혼자 차지한 시간을 센다. 둘 다 있으면 아무도 안 오른다."""
        var, put = self.var, self.put
        at([var(f"tell{n}", 1, "At least")], [put(f"tell{n}", 0)])
        for i in (0, 1):
            alone = [st(FIGHT), var("tick", 1), var(f"near{i}{n}", 1), var(f"near{1 - i}{n}", 0)]
            at(alone, [put(f"hold{i}{n}", 1, "Add")])
            at(alone + [var(f"hold{i}{n}", self.hold // 2)], [put(f"tell{n}", i + 1)])
        for i in (0, 1):
            at([st(FIGHT), var(f"hold{i}{n}", self.hold, "At least")], [put(f"fell{1 - i}{n}", 1)])
        at([st(FIGHT)], [put(f"near{i}{n}", 0) for i in (0, 1)])

    def computer(self, n: int, k: int, a: int, at, st) -> None:
        """빈자리를 채우는 상대. 크기는 단계마다 설계가 정한다. 경기장마다 따로 세므로 여러 경기를 함께 뛴다."""
        var, put, size = self.var, self.put, self.size[k - 1]
        for side in (0, 1):
            mine = var(f"cpu{n}", side + 1)
            for army in sorted({cpu[side] for _, cpu in self.sets}):
                here = [mine, var(f"carmy{side}", army)]
                at([st(ENTER)] + here, self.create(HOST, army, seat(a, side), size))
                at([st(FIGHT)] + here + none_left(HOST, self.killers(army), field(a)), [put(f"fell{side}{n}", 1)])
            if self.hold:
                at([st(FIGHT), mine, f'Bring("{HOST}", "Men", "{mid(a)}", At least, 1)'], [put(f"near{side}{n}", 1)])
        busy = [st(FIGHT), var(f"cpu{n}", 1, "At least")]
        self.squeeze(HOST, HOST, [var("main", RUN)] + busy, n, a)
        at(busy, [f'Kill Unit At Location("{HOST}", "Men", All, "{x}")' for x in rings(self.d, a)])
        for i, side in enumerate((0, 1, 0, 1)):
            to = mid(a) if self.hold and i % 2 else seat(a, side)
            at(busy + [var("march", i * MARCH)], [f'Order("{HOST}", "Men", "{field(a)}", "{to}", attack)'])

    def text(self, extra: str = "") -> str:
        self.out = []
        self.people()
        self.host()
        extra = [extra.strip()] if extra.strip() else []
        return scmap.TRIGGER_SEP.join(self.out + extra + scmap.hyper_triggers(HOST))
