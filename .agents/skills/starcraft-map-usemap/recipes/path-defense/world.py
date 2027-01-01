"""저장된 트리거를 읽어 끝까지 돌려 본다. 게임은 아니지만, 만든 글이 아니라 맵에서 다시 읽은 것을 쓴다.

유닛은 자리(픽셀)를 가지고 명령받은 로케이션까지 곧장 걷는다. 죽이는 것은 유닛이 아니라 시험이 시킨다(hand). 그래서 이기고 지는 판정만 또렷이 본다.
게임처럼 빈자리, 나간 사람, 끝난 사람, P9~P12 의 죽음 수·돈·점수에 쓰는 것은 버리고 lost 에 적는다.
"""
import collections
import math
import random
import re

from common import CREEP, CYCLE, FPS, MINE, PSI, TICK, pace, unit_table

COMPARE = {"At least": lambda a, n: a >= n, "At most": lambda a, n: a <= n, "Exactly": lambda a, n: a == n}
CHANGE = {"Set To": lambda a, n: n, "Add": lambda a, n: a + n, "Subtract": lambda a, n: max(0, a - n)}
QUIET = {"Set Mission Objectives", "Leaderboard Computer Players", "Leader Board Points", "Leader Board Kills", "Leader Board Control At Location", "Wait", "Preserve Trigger",
         "Center View", "Minimap Ping", "Play WAV", "Set Alliance Status", "Run AI Script", "Comment", "Set Memory Masked", "Modify Unit Hanger Count", "Modify Unit Hit Points", "Modify Unit Energy", "Set Invincibility"}


class Unit:
    __slots__ = ("owner", "name", "x", "y", "goal", "speed", "men", "building", "born")

    def __init__(self, owner, name, x, y, table):
        s = table[name]
        self.owner, self.name, self.x, self.y, self.goal = owner, name, x, y, None
        self.building, self.born = bool(s["flags"] & 1), 0.0
        # 물건, 비콘, 리빌러는 Men 이 아니다
        self.men = not self.building and s["id"] < 106 and name not in ("Map Revealer", "Zerg Larva", "Scanner Sweep")
        self.speed = pace(name) * CYCLE * FPS


def parse(text):
    """트리거 글 → [(주인들, 조건들, 동작들, 되풀이하나)]."""
    out, call = [], re.compile(r"^\s*([A-Z][\w ]+?)\((.*)\);\s*$", re.M)
    for part in re.split(r"^//-+//\s*$", text, flags=re.M):
        m = re.search(r"Trigger\((.*?)\)\{\s*Conditions:(.*?)\nActions:(.*)\}", part, re.S)
        if not m:
            continue
        args = lambda s: [a.strip().strip('"') for a in re.findall(r'\s*"(?:[^"\\]|\\.)*"|[^,]+', s)]
        conds, acts = ([(a, args(b)) for a, b in call.findall(x)] for x in m.groups()[1:])
        out.append((re.findall(r'"([^"]+)"', m[1]), conds, acts, any(a == "Preserve Trigger" for a, _b in acts)))
    return out


class World:
    def __init__(self, triggers, locations, units, seats=(1,), seed=0, computers=("Player 7", "Player 8"), names=None, fog=None):
        """triggers: parse 의 결과, locations: {이름: 픽셀 네모}, units: [(유닛, x, y, 주인)], names: 트리거 글의 이름 → units.dat 의 이름, fog: (가로 칸 수, MASK). 없으면 모두 가 본 땅으로 친다."""
        self.fog, self.computers, self.failed = fog, set(computers), collections.Counter()
        self.made = collections.Counter()
        self.table, self.rng, self.seats = unit_table(), random.Random(seed), list(seats)
        self.places, self.names = {k: list(v) for k, v in locations.items()}, names or {}
        self.units, self.deaths, self.ore, self.gas = [], collections.Counter(), collections.Counter(), collections.Counter()
        self.kills, self.score, self.switch = collections.defaultdict(collections.Counter), collections.Counter(), {}
        self.timer, self.now, self.said, self.ended, self.left, self.lost = 0.0, 0.0, collections.defaultdict(list), {}, set(), []
        self.crew = [f"Player {p}" for p in self.seats]
        self.players = self.crew + list(computers)
        for name, x, y, owner in units:
            if owner > 8 or f"Player {owner}" in self.players:
                self.units.append(Unit(f"Player {owner}", name, x, y, self.table))
        self.fired, self.code, self.always = set(), {}, {}
        self.wavekey = None
        self.seen = {}
        for who in self.players:
            mine = [(i, t) for i, t in enumerate(triggers) if who in t[0]]
            self.code[who] = [(i, [self.fix(c, who) for c in t[1]], [self.fix(a, who) for a in t[2]], t[3]) for i, t in mine]
        self.index()

    def fix(self, call, who):
        name, a = call
        a = [who if x == "Current Player" else self.names.get(x, x) for x in a]
        return name, a

    def index(self):
        """같은 칸이 Exactly n 일 때만 도는 트리거가 많다. 가장 많이 쓰는 칸(라운드)으로 묶어 두고 지금 값의 것만 본다."""
        count = collections.Counter((a[0], a[1]) for rows in self.code.values() for _i, conds, _a, _p in rows for n, a in conds if n == "Deaths" and a[2] == "Exactly" and a[3] not in "01")
        self.wavekey = count.most_common(1)[0][0] if count else ("", "")
        self.bucket = {}
        for who, rows in self.code.items():
            book = collections.defaultdict(list)
            for k, row in enumerate(rows):
                want = [int(a[3]) for n, a in row[1] if n == "Deaths" and (a[0], a[1]) == self.wavekey and a[2] == "Exactly"]
                book[want[0] if want else None].append((k, row))
            self.bucket[who] = book

    def rows(self, who):
        now, book = self.deaths[self.wavekey], self.bucket[who]
        return sorted(book[None] + book.get(now, []), key=lambda x: x[0]) if now in book else book[None]

    # --- 보기 ---

    def kind(self, u, what):
        return what == "Any unit" or u.name == what or what == "Men" and u.men or what == "Buildings" and u.building

    def who(self, name):
        if name == "All players":
            return [f"Player {n}" for n in range(1, 13)]
        return self.crew if name not in self.players and name != "Player 12" and not name.startswith("Player ") else [name]

    def pick(self, who, what, where="Anywhere"):
        owners = self.who(who)
        b = self.places.get(where)
        return [u for u in self.units if u.owner in owners and self.kind(u, what) and (b is None or b[0] <= u.x < b[2] and b[1] <= u.y < b[3])]

    def cond(self, name, a):
        if name in ("Always", "Never"):
            return name == "Always"
        if name == "Deaths":
            return COMPARE[a[2]](self.deaths[a[0], a[1]], int(a[3]))
        if name == "Bring":
            return COMPARE[a[3]](len(self.pick(a[0], a[1], a[2])), int(a[4]))
        if name == "Command":
            return COMPARE[a[2]](len(self.pick(a[0], a[1])), int(a[3]))
        if name == "Accumulate":
            return COMPARE[a[1]](self.ore[a[0]], int(a[2]))
        if name == "Kill":
            n = sum(v for w in self.who(a[0]) for k, v in self.kills[w].items() if a[1] == "Men" or k == a[1])
            return COMPARE[a[2]](n, int(a[3]))
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if name == "Countdown Timer":
            return COMPARE[a[0]](int(self.timer), int(a[1]))
        if name == "Elapsed Time":
            return COMPARE[a[0]](int(self.now / TICK), int(a[1]))
        raise AssertionError(f"모르는 조건 {name}")

    # --- 하기 ---

    def alive(self, who):
        """값을 적을 수 있는 자리인가. 컴퓨터와, 앉아서 아직 안 끝난 사람뿐이다."""
        return who in self.players and who not in self.left and who not in self.ended

    def add(self, owner, name, n, where):
        b = self.places[where]
        for _ in range(n):
            self.units.append(Unit(owner, name, (b[0] + b[2]) / 2 + self.rng.uniform(-8, 8), (b[1] + b[3]) / 2 + self.rng.uniform(-8, 8), self.table))
            self.units[-1].born = self.now

    def stands(self, owner, name, where):
        """컴퓨터가 트리거로 놓는 건물이 게임에서 서는가(OpenBW can_place_building). 사람 것은 자리를 밟아 본 때를 알 수 없어 보지 않는다.

        가 본 땅이어야 하고, 전력이 있어야 하는 것은 제 파일런이 가까워야 한다. 지금 보고 있는 땅이면 크립과 겹친 건물까지 본다."""
        s, b = self.table[name], self.places[where]
        if owner not in self.computers or not s["flags"] & 1:
            return True
        w, h, bit = max(1, s["place_w"]), max(1, s["place_h"]), int(owner[7:]) - 1
        x, y = int((b[0] + b[2]) / 2 - w * 16) // 32, int((b[1] + b[3]) / 2 - h * 16) // 32
        cells = [(i, j) for i in range(x, x + w) for j in range(y, y + h)]
        own = [(u.x / 32, u.y / 32, u) for u in self.units if u.owner == owner]
        sees = lambda i, j: any(math.hypot(ux - i - .5, uy - j - .5) <= self.table[u.name]["sight"] for ux, uy, u in own)
        if self.fog and any(self.fog[1][j * self.fog[0] + i] >> bit & 1 and not sees(i, j) for i, j in cells):
            return False
        if s["flags"] & PSI and not any(u.name == "Protoss Pylon" and abs(ux - x - w / 2) < 7 and abs(uy - y - h / 2) < 3 for ux, uy, u in own):
            return False
        halls = [u for u in self.units if u.building and (self.table[u.name]["flags"] & CREEP or u.name in ("Zerg Hatchery", "Zerg Lair", "Zerg Hive")) and u.name != "Zerg Extractor"]
        for i, j in cells:
            if sees(i, j):
                creep = any(abs(u.x / 32 - i - .5) <= 10 and abs(u.y / 32 - j - .5) <= 6 for u in halls)
                if bool(s["flags"] & CREEP) != creep and (s["flags"] & CREEP or not name.startswith("Zerg")):
                    return False
                if any(abs(u.x / 32 - i - .5) < (self.table[u.name]["place_w"] + 1) / 2 and abs(u.y / 32 - j - .5) < (self.table[u.name]["place_h"] + 1) / 2 for u in self.units if u.building and self.table[u.name]["id"] < 194):
                    return False
        return True

    def act(self, me, name, a):
        some = lambda rows, n: rows if n == "All" else rows[:int(n)]
        if name in ("Set Deaths", "Set Resources", "Set Score"):
            if not self.alive(a[0]):
                self.lost.append((me, name, *a))
                return
            book, key, how, n = (self.deaths, (a[0], a[1]), a[2], a[3]) if name == "Set Deaths" else (self.ore if a[3] == "ore" else self.gas, a[0], a[1], a[2]) if name == "Set Resources" else (self.score, a[0], a[1], a[2])
            book[key] = CHANGE[how](book[key], int(n))
        elif name in ("Create Unit", "Create Unit with Properties"):
            if a[0] in self.players and not self.stands(a[0], a[1], a[3]):
                self.failed[a[0], a[1], a[3]] += 1
            elif a[0] in self.players:
                self.add(a[0], a[1], int(a[2]), a[3])
                self.made[a[0], a[1]] += int(a[2])
        elif name == "Give Units to Player":
            for u in some(self.pick(a[0], a[2], a[4]), a[3]):
                if self.alive(a[1]):
                    u.owner = a[1]
        elif name == "Move Unit":
            b = self.places[a[4]]
            for u in some(self.pick(a[0], a[1], a[3]), a[2]):
                u.x, u.y, u.goal = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, None
        elif name in ("Remove Unit", "Kill Unit"):
            gone = {id(u) for u in self.pick(a[0], a[1])}
            self.units = [u for u in self.units if id(u) not in gone]
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            gone = {id(u) for u in some(self.pick(a[0], a[1], a[3]), a[2])}
            self.units = [u for u in self.units if id(u) not in gone]
        elif name == "Order":
            for u in self.pick(a[0], a[1], a[2]):
                u.goal = a[3]
        elif name == "Move Location":
            got = self.pick(a[0], a[1], a[2])
            if got:
                b = self.places[a[3]]
                w, h = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
                self.places[a[3]] = [got[0].x - w, got[0].y - h, got[0].x + w, got[0].y + h]
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5 if a[1] == "randomize" else a[1] == "set"
        elif name == "Set Countdown Timer":
            self.timer = float(CHANGE[a[0]](self.timer, int(a[1]))) + .99
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ended[me] = (name, round(self.now, 1))
        elif name not in QUIET:
            raise AssertionError(f"모르는 동작 {name}")

    def cycle(self):
        self.now += CYCLE
        self.timer = max(0.0, self.timer - CYCLE / TICK)
        for u in self.units:
            if u.goal:
                b = self.places[u.goal]
                dx, dy = (b[0] + b[2]) / 2 - u.x, (b[1] + b[3]) / 2 - u.y
                far = (dx * dx + dy * dy) ** .5
                if far <= u.speed:
                    u.x, u.y, u.goal = u.x + dx, u.y + dy, None
                else:
                    u.x, u.y = u.x + dx / far * u.speed, u.y + dy / far * u.speed
        for who in self.players:
            if who in self.left or who in self.ended:
                continue
            for _k, (i, conds, acts, keep) in self.rows(who):
                if (who, i) in self.fired or not all(self.cond(n, a) for n, a in conds):
                    continue
                if not keep:
                    self.fired.add((who, i))
                for n, a in acts:
                    self.act(who, n, a)
                if who in self.ended:
                    break
        # 한 사람이라도 이기면 그때까지 승패가 없는 사람은 모두 진다
        if any(v[0] == "Victory" for v in self.ended.values()):
            for who in self.crew:
                if who not in self.ended and who not in self.left:
                    self.ended[who] = ("Defeat", round(self.now, 1))

    def hand(self, who, rows):
        """시험이 시켜 사람 who 가 이 적들을 잡는다."""
        gone = {id(u) for u in rows}
        for u in rows:
            self.kills[who][u.name] += 1
            self.deaths[u.owner, u.name] += 1
        self.units = [u for u in self.units if id(u) not in gone]

    def leave(self, p):
        """사람이 도중에 나간다. 트리거가 멈추고 칸의 값은 그대로 굳고 유닛은 주인을 잃는다."""
        self.left.add(f"Player {p}")
        for u in self.units:
            if u.owner == f"Player {p}":
                u.owner = "Player 12"

    def over(self):
        return all(w in self.ended or w in self.left for w in self.crew)

    def run(self, seconds, every=None):
        """seconds 동안 돌린다. every(세상) 을 바퀴마다 부른다. 모두 끝나면 멈춘다."""
        for _ in range(int(seconds / CYCLE)):
            self.cycle()
            if every:
                every(self)
            if self.over():
                return True
        return False


# --- 판정 확인 ---

def load(plan, cli, things):
    """저장된 맵에서 다시 읽은 트리거와 자리로 만드는 법."""
    from bake import OTHER, sections
    rows, places = parse(cli.trigger_text()), {k: [v * 32 for v in b] for k, b in plan.locations().items()}
    names = {b: a for a, b in OTHER.items()} | {MINE: "Spider Mine"}
    units = [(u, x * 32, y * 32, o) for u, (x, y), o, _ore, _safe in things if u not in ("Map Revealer", "Start Location")]
    fog = cli.info()["width"], dict(sections(cli.path, cli))["MASK"]
    return lambda seats, seed=0: World(rows, places, units, seats, seed, [f"Player {c}" for c in plan.computers], names, fog)


def verify(plan, make, full=False):
    """이기고 지는 것이 반드시 나는지 본다. 까닭들을 돌려준다. full 이면 자리마다, 도중에 나가는 것까지."""
    bad, longest = [], sum(plan.clock(i) for i in range(len(plan.waves))) * TICK + plan.d["ready"] + 60
    everyone, foe = list(plan.humans), plan.foe

    def killer(delay, spare=0):
        """나온 지 delay 초가 된 적을 모두 잡는 손. spare 면 마지막 라운드의 적을 그만큼 남긴다."""
        def step(w):
            if int(w.now / CYCLE) % 6:
                return
            rows = [u for u in w.units if u.owner in (foe, "Player 8") and (u.men or u.building) and not any(not m["hp"] and m["unit"] == u.name for m in plan.mothers)]
            rows = [u for u in rows if w.now - u.born >= delay and u.name != "Protoss Pylon"]      # 보스를 켜는 파일런은 무적이다
            if spare and w.deaths[w.wavekey] >= len(plan.waves):
                rows = rows[:max(0, len([u for u in w.units if u.owner == foe]) - spare)]
            alive = [x for x in w.crew if w.alive(x)]
            for k, u in enumerate(rows):
                if alive:
                    mine = next((x for x in alive if plan.each and w.pick(foe, "Any unit", f"L{x[-1]} zone") and u in w.pick(foe, "Any unit", f"L{x[-1]} zone")), alive[k % len(alive)])
                    w.hand(mine, [u])
        return step
    runs = [("적을 바로바로 잡으면", everyone, killer(2), "Victory"), ("아무것도 안 하면", everyone, None, "Defeat")]
    if full:
        runs += [(f"{p}번 자리에 혼자 앉아 잡으면", [p], killer(2), "Victory") for p in everyone] + [("마지막 적이 셋 남으면", everyone, killer(2, 3), None)]
    for name, seats, every, want in runs:
        w = make(seats)
        if not w.run(longest * 1.1, every):
            bad.append(f"{name} 끝이 안 납니다({w.now:.0f}초까지 봄)")
        elif want and {v[0] for v in w.ended.values()} != {want}:
            bad.append(f"{name} {want} 가 나야 하는데 {w.ended} 입니다")
        elif want == "Victory" and any(w.made[foe, b["unit"]] < plan.bosses_at(len(seats)) for b in plan.arena.get("bosses", [])):
            bad.append(f"{name} 안 서는 보스 건물이 있습니다: {dict(w.failed)}")
        elif want == "Victory" and len({v[1] for v in w.ended.values()}) > 1:
            bad.append(f"{name} 이기는 때가 사람마다 다릅니다: {w.ended}")
    if full and plan.people > 1:
        w = make(everyone)
        w.run(longest * .4, killer(2))
        w.leave(1)
        if not w.run(longest * 1.1, killer(2)):
            bad.append("도중에 1번이 나가면 끝이 안 납니다")
    return bad
