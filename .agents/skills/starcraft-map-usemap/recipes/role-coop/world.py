"""recipe.py 가 만든 트리거 글을 그대로 읽어 돌리는 작은 세계. 유닛은 걸어 다니고 싸운다.

게임이 아니다. 유닛은 점이고 서로 밀지 않으며, 사거리·공격 간격·피해·방어·크기 배율·걷는 길만 흉내 낸다.
트리거는 게임과 같은 차례(P1 부터 P8, 위에서 아래)로 돈다. 규칙이 막히지 않는지와 세기를 견주는 데 쓴다.
"""
from __future__ import annotations

import math
import random
import re
from collections import deque

import design as D
import unit_facts as F

STEP = 0.5                    # 한 걸음의 초
FPS = 23.81
FACTOR = {0: (1, 1, 1), 1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}      # 폭발형·진동형·일반형 x 작은·중간·큰
# 한 프레임에 가는 픽셀 (BWAPI 의 속도 표). 없는 것은 4.0 이다. FASTER 와 REACH 는 업그레이드가 붙은 값이라 적에게는 없다
SPEED = {"Terran SCV": 4.9, "Protoss Probe": 4.9, "Zerg Drone": 4.9, "Terran Vulture": 6.4, "Jim Raynor (Vulture)": 6.4, "Protoss Zealot": 4.0, "Fenix (Zealot)": 6.0,
         "Protoss Dragoon": 5.0, "Fenix (Dragoon)": 5.0, "Protoss Archon": 4.9, "Tassadar/Zeratul (Archon)": 4.9, "Protoss Reaver": 1.8, "Warbringer (Reaver)": 1.8,
         "Zerg Zergling": 5.5, "Devouring One (Zergling)": 8.2, "Zerg Hydralisk": 3.7, "Hunter Killer (Hydralisk)": 5.5, "Zerg Ultralisk": 5.1, "Torrasque (Ultralisk)": 7.6,
         "Infested Kerrigan (Infested Terran)": 6.0, "Terran Goliath": 4.6, "Alan Schezar (Goliath)": 4.6, "Zerg Mutalisk": 6.7, "Kukulza (Mutalisk)": 6.7, "Zerg Guardian": 2.5,
         "Kukulza (Guardian)": 2.5, "Terran Wraith": 6.7, "Protoss Scout": 5.0, "Terran Battlecruiser": 2.5, "Zerg Overlord": .8}
FASTER = {"Terran Vulture": 9.6, "Jim Raynor (Vulture)": 9.6, "Protoss Zealot": 6.0, "Zerg Zergling": 8.2, "Zerg Hydralisk": 5.5, "Zerg Ultralisk": 7.6}
REACH = {"Terran Marine": 32, "Protoss Dragoon": 64, "Zerg Hydralisk": 32}
LEASH = 14 * 32               # 적이 제자리에서 쫓아 나오는 거리(어림)
MELEE = 40                    # 이 사거리(픽셀) 아래면 달라붙는 유닛이다
P7, P8 = "Player 7", "Player 8"


def args(text):
    return [a[1:-1] if a.startswith('"') else int(a) if a.isdigit() else a
            for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,\s][^,]*', text)]


def parse(text):
    """트리거 글 -> [(주인 집합, 조건, 동작)]."""
    out = []
    for block in re.findall(r"Trigger\((.*?)\)\{\s*Conditions:\n(.*?)\n\s*Actions:\n(.*?)\n\}", text.replace("\r", ""), re.S):
        split = lambda t: [(m[1], args(m[2])) for m in re.finditer(r"\t([A-Z][\w ]*)\((.*)\);", t)]
        out.append((re.findall(r'"([^"]*)"', block[0]), split(block[1]), split(block[2])))
    return out


class Unit:
    __slots__ = ("kind", "owner", "x", "y", "hp", "sh", "wait", "aim", "goal", "mode", "look", "safe", "alive", "s", "biters", "home", "back", "step", "range")


class Kind:
    """유닛 종류마다 하나뿐인 능력치."""

    def __init__(self, stats, name, spec=None):
        row, gun, spec = stats[name], D.guns(stats, name), spec or {}
        self.name, self.id = name, row["id"]
        self.hp, self.sh = spec.get("hp", row["hp"]), spec.get("shields", row["shields"] if not spec else 0)
        self.armor, self.armor_up = spec.get("armor", row["armor"]), row["armor_upgrade"]
        self.men, self.building = bool(row["staredit_group"] & 8), bool(row["staredit_group"] & 16)
        self.size = max(1, row["size"]) - 1
        self.dmg = spec.get("damage", gun["ground_damage"] if gun["ground_weapon"] < 130 else gun["air_damage"] if gun["air_weapon"] < 130 else 0)
        self.bonus, self.dmg_up = spec.get("bonus", 0), gun["ground_dmg_upgrade"]
        self.hits, self.cd = max(1, gun["ground_hits"] or gun["air_hits"]), max(8, gun["ground_cooldown"] or 30) / FPS
        self.type, self.range = gun["ground_dmg_type"] or 3, max(20, max(gun["ground_range"], gun["air_range"]) + (64 if name == "Fenix (Dragoon)" else 0))      # 이 영웅은 연구 없이도 길다
        self.air, self.up, self.down = row["flyer"], gun["air_weapon"] < 130, gun["ground_weapon"] < 130 or name == "Protoss Reaver"
        self.splash = gun["splash_outer"]
        if name == "Protoss Reaver":
            self.dmg, self.cd, self.range, self.type, self.splash = spec.get("damage", 100), 60 / FPS, 256, 3, 60
        if name == "Terran Bunker":              # 마린 넷이 들어 있다고 본다
            self.dmg = 0
        far = not self.building and not self.down and (F.gun(name) or F.gun(name, "air"))
        if far and not self.up:                  # 무기가 인터셉터에 들었다
            self.dmg, self.hits, self.cd = spec.get("damage", far["damage"]), far["hits"] * D.SHELLS.get(D.F.AMMO.get(name), 1), far["cooldown"] / FPS
            self.type, self.range, self.up, self.down, self.splash = far["type"], far["range"], bool(F.gun(name, "air")), bool(F.gun(name)), far["splash"]
        elif far:                                # 하늘만 쏜다
            self.cd = far["cooldown"] / FPS
        if not (self.up or self.down):
            self.dmg = 0
        self.speed = 0 if self.building else (SPEED[name] if name in SPEED else 4.0 if F.pace(name) is None else F.pace(name)) * FPS * STEP
        self.melee = self.range < MELEE
        self.sight = max(self.range + 96, 7 * 32)
        self.score = row["destroy_score"]
        self.slots = 9 if self.size == 2 else 6
        self.radius = 24 * max(row["place_w"], 1) / 2 if self.building else 10


class World:
    def __init__(self, text, design, stats, plan, humans, cycles=2, seed=0):
        self.d, self.stats, self.rng = design, stats, random.Random(seed)
        self.people = [f"Player {i}" for i in range(1, design["players"] + 1)]
        self.humans = [p for p in self.people if int(p[-1]) in humans]
        self.gone, self.leaving = set(), []
        specs = {u: s for _, u, s in D.fighters(design)} | {u: s for _, u, s in D.structures(design)}
        self.specs, self.kinds = specs, {}
        self.boxes = dict(plan["boxes"])
        self.boxes["Anywhere"] = (0, 0, design["size"][0] * 32, design["size"][1] * 32)
        self.walk, self.wide, self.high = plan["walk"], design["size"][0], design["size"][1]
        self.units, self.dead, self.kills, self.score, self.ore, self.gas = [], {}, {}, {}, {}, {}
        self.ignored = {}
        self.said, self.over, self.fields, self.orders, self.log = [], {}, {}, [], []
        self.steps, self.mute, self.peace = 0, False, False
        self.loaded = set()                      # 탄을 채워 준 (주인, 유닛). 안 채우면 못 쏜다
        self.awake = []                          # 켜진 AI. 무엇을 하는지는 흉내 내지 않는다
        opened = {u: D.levels(design)[k][1] for c in D.heroes(design)["classes"] for u, k in zip(D.upgrades_of(stats, c["unit"]), ("attack", "armor")) if u is not None}
        self.level = {p: dict(opened) for p in self.people} | {P7: {}, P8: {}, "Player 12": {}}
        self.shut = set()
        for name, x, y, owner, safe in plan["units"]:
            if name in ("Start Location", "Map Revealer") or (owner <= design["players"] and owner not in humans):
                continue
            self.make(f"Player {owner}", name, x, y, safe)
        self.block()
        self.load(text)
        self.every = max(1, round(cycles * STEP))

    # -- 유닛 -----------------------------------------------------------
    def kind(self, name):
        if name not in self.kinds:
            self.kinds[name] = Kind(self.stats, name, self.specs.get(name))
        return self.kinds[name]

    def make(self, owner, name, x, y, safe=False):
        u = Unit()
        u.kind = u.s = self.kind(name)
        u.owner, u.x, u.y, u.safe, u.alive = owner, float(x), float(y), safe, True
        u.hp, u.sh, u.wait, u.aim, u.goal, u.mode = u.s.hp, u.s.sh, 0.0, None, None, None
        u.step = u.s.speed * (FASTER[name] / SPEED.get(name, 4.0) if name in FASTER and owner != P8 else 1)
        u.range = u.s.range + (REACH.get(name, 0) if owner != P8 else 0)
        u.look, u.biters, u.home, u.back = self.rng.randrange(3), 0, (x, y), None
        self.units.append(u)
        return u

    def count(self, owner, name=None, where=None):
        if where is None:
            return sum(1 for u in self.units if u.owner == owner and self.fits(u, name))
        left, top, right, bottom = self.boxes[where]
        return sum(1 for u in self.units if u.owner == owner and left <= u.x <= right and top <= u.y <= bottom and self.fits(u, name))

    def fits(self, u, name):
        return name is None or name == u.s.name or name == "Any unit" or (name == "Men" and u.s.men) or (name == "Buildings" and u.s.building)

    def inside(self, u, where):
        b = self.boxes[where]
        return b[0] <= u.x <= b[2] and b[1] <= u.y <= b[3]

    def centre(self, where):
        b = self.boxes[where]
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2

    def kill(self, u, by=None):
        if not u.alive:
            return
        u.alive = False
        key = (u.owner, u.s.name)
        self.dead[key] = self.dead.get(key, 0) + 1
        if by:
            self.kills[by] = self.kills.get(by, 0) + 1
            self.score[by] = self.score.get(by, 0) + u.s.score
        self.units = [v for v in self.units if v is not u]
        if u.safe or u.s.name in self.gates():
            self.block()

    def gates(self):
        return {self.d["gate"]["unit"]} if "gate" in self.d else set()

    def block(self):
        """닫힌 문이 막는 칸."""
        self.shut, self.fields, self.nexts = set(), {}, {}
        for u in self.units:
            if u.owner == P8 and u.safe and u.s.name in self.gates():
                left, top, right, low = self.stats[u.s.name]["body"]
                self.shut |= {(i, j) for i in range(int(u.x - left) // 32, int(u.x + right) // 32 + 1) for j in range(int(u.y - top) // 32, int(u.y + low) // 32 + 1)}

    # -- 길 -------------------------------------------------------------
    def open(self, x, y):
        return 0 <= x < self.wide and 0 <= y < self.high and self.walk[y][x] and (x, y) not in self.shut

    def field(self, x, y):
        """(x, y) 까지의 거리표. 자리마다 한 번만 만든다."""
        at = (int(x) // 32, int(y) // 32)
        if at in self.fields:
            return self.fields[at]
        first = min(((i, j) for i in range(at[0] - 5, at[0] + 6) for j in range(at[1] - 5, at[1] + 6) if self.open(i, j)),
                    key=lambda c: math.dist(c, at), default=None)
        far = {}
        if first:
            far, line = {first: 0}, deque([first])
            while line:
                cx, cy = line.popleft()
                n = far[cx, cy] + 1
                for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1)):
                    c = (cx + i, cy + j)
                    if c not in far and self.open(*c):
                        far[c] = n
                        line.append(c)
        self.fields[at] = far
        return far

    def stride(self, u, x, y):
        """목적지로 한 걸음 걷는다. 닿았으면 True."""
        left = u.step
        if u.s.air:                              # 나는 유닛은 곧장 간다
            d = math.hypot(x - u.x, y - u.y)
            u.x, u.y = (float(x), float(y)) if d <= left else (u.x + (x - u.x) / d * left, u.y + (y - u.y) / d * left)
            return d <= left
        far = self.field(x, y)
        while left > 0:
            d = math.hypot(x - u.x, y - u.y)
            at = (int(u.x) // 32, int(u.y) // 32)
            here = far.get(at)
            if here is None:
                # 건물 안이나 벽에 걸렸으면 가장 가까운 걸을 수 있는 칸으로 나온다
                near = min(((i, j) for i in range(at[0] - 7, at[0] + 8) for j in range(at[1] - 7, at[1] + 8) if (i, j) in far),
                           key=lambda c: math.dist(c, at), default=None)
                if not near:
                    return False
                nx, ny = near[0] * 32 + 16, near[1] * 32 + 16
            elif here <= 1 or d < 40:
                if d <= left:
                    u.x, u.y = float(x), float(y)
                    return True
                if here == 0 and not self.open(int(x) // 32, int(y) // 32):
                    return True
                nx, ny = x, y
            else:
                after = self.nexts.setdefault((int(x) // 32, int(y) // 32), {})
                step = after.get(at)
                if step is None:
                    step = after[at] = min(((at[0] + i, at[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1)
                                            if (i or j) and (at[0] + i, at[1] + j) in far
                                            and (not (i and j) or ((at[0] + i, at[1]) in far and (at[0], at[1] + j) in far))),
                                           key=lambda c: far[c], default=at)
                if step == at:
                    return False
                nx, ny = step[0] * 32 + 16, step[1] * 32 + 16
            d = math.hypot(nx - u.x, ny - u.y)
            go = min(left, d)
            if d > 0:
                u.x, u.y = u.x + (nx - u.x) / d * go, u.y + (ny - u.y) / d * go
            left -= max(go, 1)
        return False

    def chase(self, u, v):
        """보이는 적에게는 곧장 간다. 길을 통째로 다시 구하지 않아도 된다."""
        d = math.hypot(v.x - u.x, v.y - u.y)
        go = min(u.step, max(0, d - v.s.radius - 8))
        x, y = u.x + (v.x - u.x) / (d or 1) * go, u.y + (v.y - u.y) / (d or 1) * go
        if u.s.air or self.open(int(x) // 32, int(y) // 32):
            u.x, u.y = x, y
        else:
            self.stride(u, v.x, v.y)

    def seen(self, u, v):
        """가는 길에 벽이 있으면 달라붙는 유닛은 못 친다."""
        n = int(math.hypot(u.x - v.x, u.y - v.y) // 32)
        return all(self.open(int(u.x + (v.x - u.x) * i / n) // 32, int(u.y + (v.y - u.y) * i / n) // 32) for i in range(1, n)) if n > 1 else True

    def order(self, u, mode, x, y):
        if u.s.speed:
            u.mode, u.goal = mode, (x, y)
            u.back = (u.x, u.y) if mode == "patrol" else None
            if u.owner == P8 and mode in ("patrol", "move"):
                u.home = (x, y)                  # 옮겨 간 자리가 새 제자리다

    # -- 싸움 -----------------------------------------------------------
    def armor(self, v):
        return v.s.armor + self.level.get(v.owner, {}).get(v.s.armor_up, 0)

    def power(self, u):
        up = self.level.get(u.owner, {}).get(u.s.dmg_up)
        return u.s.dmg + u.s.bonus * (up or 0)

    def hit(self, u, v, part=1.0):
        armor, factor = self.armor(v), FACTOR[u.s.type][v.s.size]
        for _ in range(u.s.hits):
            left = self.power(u) * part
            took = min(v.sh, left)
            v.sh, left = v.sh - took, left - took
            if left > 0:
                v.hp -= max(.5, (left - armor) * factor)
        if v.hp <= 0:
            self.kill(v, u.owner)

    def fight(self):
        """적을 찾고, 다가가고, 때린다."""
        sides = {0: {}, 1: {}}
        self.near = {}
        for u in self.units:
            u.biters = 0
            if not u.safe and u.owner != "Player 12":
                sides[u.owner == P8].setdefault((int(u.x) >> 8, int(u.y) >> 8), []).append(u)
        order = list(self.units)
        self.rng.shuffle(order)
        for u in order:
            if u.alive and u.aim is not None and u.aim.alive and u.s.melee:
                u.aim.biters += 1
        for u in order:
            if not u.alive or u.owner == "Player 12":
                continue
            s = u.s
            u.wait = max(0.0, u.wait - STEP)
            fighting = False
            # 자리를 지키는 적은 멀리까지 쫓아가지 않고 돌아온다. 습격대(attack)는 끝까지 간다
            if u.owner == P8 and u.mode != "attack" and s.speed and abs(u.x - u.home[0]) + abs(u.y - u.home[1]) > (LEASH if u.goal is None else 2 * LEASH):
                u.aim, u.mode, u.goal = None, "move", u.home
            if s.dmg and u.mode != "move" and (s.name not in D.F.AMMO or (u.owner, s.name) in self.loaded):
                v = u.aim
                if v is not None and (not v.alive or (v.owner == P8) == (u.owner == P8) or math.hypot(v.x - u.x, v.y - u.y) > s.sight + 96 or v.safe):
                    v = u.aim = None
                u.look -= 1
                if v is None or u.look <= 0:
                    u.look = 3
                    v = self.target(u, sides[u.owner != P8]) or v
                    if v is not u.aim:
                        if s.melee and v is not None:
                            v.biters += 1
                        u.aim = v
                if v is not None:
                    d = math.hypot(v.x - u.x, v.y - u.y) - v.s.radius
                    if d <= u.range + 6:
                        fighting = True
                        while u.wait <= 0 and v.alive:
                            u.wait += s.cd
                            self.hit(u, v)
                            if s.splash:
                                near = [w for w in sides[u.owner != P8].get((int(v.x) >> 8, int(v.y) >> 8), ())
                                        if w.alive and w is not v and w.s.air == v.s.air and abs(w.x - v.x) + abs(w.y - v.y) < s.splash + 16][:4]
                                for w in near:
                                    self.hit(u, w, .5)
                    elif s.speed and u.mode != "hold":
                        fighting = True
                        self.chase(u, v)
            if not fighting and u.goal is not None and s.speed:
                if self.stride(u, *u.goal):
                    if u.mode == "patrol":
                        u.goal, u.back = u.back, u.goal
                    else:
                        u.goal = u.mode = None

    def target(self, u, side):
        s, best, bar, x, y = u.s, None, 1e9, u.x, u.y
        cx, cy, r = int(x) >> 8, int(y) >> 8, 1 if s.sight <= 256 else 2
        key = (cx, cy, r, u.owner == P8)
        around = self.near.get(key)
        if around is None:
            around = self.near[key] = [v for i in range(cx - r, cx + r + 1) for j in range(cy - r, cy + r + 1) for v in side.get((i, j), ())]
        sight, melee = s.sight, s.melee
        for v in around:
            if not v.alive or v.safe or not (s.up if v.s.air else s.down):
                continue
            d = math.hypot(v.x - x, v.y - y) - v.s.radius
            if d > sight or d > bar:
                continue
            cost = d if v.s.dmg else d + 260
            if melee and v.biters >= v.s.slots and v is not u.aim:
                cost += 200
            if cost < bar and (d < 64 or s.air or self.seen(u, v)):
                best, bar = v, cost
        return best

    # -- 트리거 ---------------------------------------------------------
    def load(self, text):
        cheap = ("Bring", "Command")
        self.trigs = {}
        for owners, conds, acts in parse(text):
            keep = any(n == "Preserve Trigger" for n, _ in acts)
            acts = [a for a in acts if a[0] not in ("Preserve Trigger", "Wait", "Comment")]
            if not acts:
                continue
            for o in owners:
                asks = [self.ask(n, a, o) for n, a in sorted(conds, key=lambda c: c[0] in cheap) if n != "Always"]
                self.trigs.setdefault(o, []).append([asks, acts, keep, True])

    def ask(self, name, a, me):
        who = me if a and a[0] == "Current Player" else a[0]
        how, n = a[-2], a[-1]
        if name == "Kill" and who == "Foes":     # P8 이 묻는다. 사람과 P7 이 잡은 수를 더한다
            return lambda: sum(self.kills.get(p, 0) for p in [*self.people, P7]) >= n
        if name in ("Deaths", "Accumulate", "Score", "Kill"):
            table, key = {"Deaths": self.dead, "Score": self.score, "Kill": self.kills}.get(name, self.ore), who
            if name == "Deaths":
                key = (who, a[1])
            elif name == "Accumulate":
                how, n, table = a[1], a[2], self.gas if a[3] == "gas" else self.ore
            look = table.get
            if how == "At least":
                return lambda: look(key, 0) >= n
            return (lambda: look(key, 0) <= n) if how == "At most" else (lambda: look(key, 0) == n)
        if name not in ("Command", "Bring"):
            raise AssertionError(f"해석기가 모르는 조건: {name}")
        where = a[2] if name == "Bring" else None
        assert where is None or where in self.boxes, where
        if how == "At least":
            return lambda: self.count(who, a[1], where) >= n
        return (lambda: self.count(who, a[1], where) <= n) if how == "At most" else (lambda: self.count(who, a[1], where) == n)

    def change(self, table, key, how, n):
        table[key] = {"Set To": n, "Add": table.get(key, 0) + n, "Subtract": max(0, table.get(key, 0) - n)}[how]

    def cycle(self):
        for me in [*self.people, P7, P8]:
            if me in self.people and (me not in self.humans or me in self.gone or me in self.over):
                continue
            gone = False
            for t in self.trigs.get(me, ()):
                for ask in t[0]:
                    if not ask():
                        break
                else:
                    for n, a in t[1]:
                        self.act(n, a, me)
                    if not t[2]:                 # 한 번만 도는 트리거는 다시 볼 것이 없다
                        t[3], gone = False, True
            if gone:
                self.trigs[me] = [t for t in self.trigs[me] if t[3]]
            if self.over.get(me) == "Defeat" and me not in self.gone:
                self.leave(me)                   # 진 사람은 나간 것과 같다

    def active(self, who):
        """게임이 받아 주는 자리인가. P9~P12, 빈 사람 자리, 나갔거나 진 사람 자리에 하는 일은 조용히 무시된다."""
        return who in (P7, P8) or who in self.humans and who not in self.gone

    def act(self, name, a, me):
        who = lambda n: me if n == "Current Player" else n
        # 중립(P12) 유닛은 넘겨줄 수만 있다. 만들기, 지우기, 값 바꾸기는 안 먹힌다
        if name in ("Set Deaths", "Set Resources", "Set Score", "Create Unit", "Remove Unit At Location", "Kill Unit At Location") \
                and not self.active(who(a[0])):
            self.ignored[(name, who(a[0]))] = self.ignored.get((name, who(a[0])), 0) + 1
            return
        if name == "Create Unit" and not self.stats[a[1]]["staredit_avail"] & 2:
            self.ignored[(name, a[1])] = self.ignored.get((name, a[1]), 0) + 1      # 게임이 못 만드는 유닛은 조용히 안 나온다
            return
        if name == "Set Deaths":
            self.change(self.dead, (who(a[0]), a[1]), a[2], a[3])
        elif name == "Set Resources":
            for table, word in ((self.ore, "ore"), (self.gas, "gas")):
                if word in a[3]:
                    self.change(table, who(a[0]), a[1], a[2])
        elif name == "Set Score":
            self.change(self.score, who(a[0]), a[1], a[2])
        elif name == "Create Unit":
            x, y = self.centre(a[3])
            for _ in range(a[2]):
                self.make(who(a[0]), a[1], x + self.rng.uniform(-40, 40), y + self.rng.uniform(-40, 40))
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            hit = [u for u in self.units if u.owner == who(a[0]) and self.fits(u, a[1]) and self.inside(u, a[3])]
            for u in hit[:len(hit) if a[2] == "All" else a[2]]:
                if name.startswith("Kill"):
                    self.kill(u)
                else:
                    u.alive = False
                    self.units.remove(u)
        elif name == "Give Units to Player":
            src, dst = who(a[0]), who(a[1])
            for u in [u for u in self.units if u.owner == src and u.s.name == a[2]]:
                if self.inside(u, a[4]):
                    u.owner = dst
        elif name == "Move Unit":
            x, y = self.centre(a[4])
            for u in [u for u in self.units if u.owner == who(a[0]) and self.fits(u, a[1]) and self.inside(u, a[3])]:
                u.x, u.y, u.goal, u.home = x, y, None, (x, y)
        elif name == "Move Location":
            u = next((u for u in self.units if u.owner == who(a[0]) and self.fits(u, a[1]) and self.inside(u, a[2])), None)
            x, y = (u.x, u.y) if u else self.centre(a[2])
            b = self.boxes[a[3]]
            w, h = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
            self.boxes[a[3]] = (x - w, y - h, x + w, y + h)
        elif name == "Order":
            x, y = self.centre(a[3])
            if not self.mute:
                self.orders.append((me, *a))
            for u in self.units:
                if u.owner == who(a[0]) and self.fits(u, a[1]) and self.inside(u, a[2]):
                    self.order(u, a[4], x, y)
        elif name in ("Modify Unit Hit Points", "Modify Unit Shield Points"):
            for u in self.units:
                if u.owner == who(a[0]) and self.fits(u, a[1]) and self.inside(u, a[4]):
                    if "Hit" in name:
                        u.hp = u.s.hp * a[2] / 100
                    else:
                        u.sh = u.s.sh * a[2] / 100
        elif name == "Set Invincibility":
            for u in self.units:
                if u.owner == who(a[0]) and self.fits(u, a[1]) and self.inside(u, a[2]):
                    u.safe = a[3] == "enabled"
            self.block()
        elif name == "Display Text Message":
            self.said.append((round(self.steps * STEP), me, a[1]))
        elif name == "Run AI Script At Location":
            assert a[1] in self.boxes, a[1]
            self.awake.append((me, *a))
        elif name == "Modify Unit Hanger Count":
            self.loaded.add((who(a[0]), a[1]))
        elif name in ("Victory", "Defeat"):
            self.over[me] = name
        elif name not in ("Center View", "Minimap Ping", "Set Alliance Status", "Set Mission Objectives", "Leaderboard Computer Players",
                          "Leader Board Kills", "Modify Unit Energy", "Play WAV", "Run AI Script"):
            raise AssertionError(f"해석기가 모르는 동작: {name}")

    # -- 진행 -----------------------------------------------------------
    @property
    def now(self):
        return self.steps * STEP

    def step(self, times=1):
        for _ in range(times):
            self.steps += 1
            for job in [j for j in self.leaving if self.now >= j[0]]:
                self.leaving.remove(job)
                self.neutral(job[1])
            for _ in range(self.every):
                self.cycle()
            if not self.peace:
                self.fight()

    def leave(self, player, neutral=True, after=0):
        """도중에 나간다. 유닛은 중립(P12)이 된다. after 초 뒤에 바뀌거나, neutral 이 거짓이면 그 자리에 남는다."""
        self.gone.add(player)
        if neutral and after:
            self.leaving.append((self.now + after, player))
        elif neutral:
            self.neutral(player)

    def neutral(self, player):
        for u in self.units:
            if u.owner == player:
                u.owner, u.goal, u.aim = "Player 12", None, None
