"""한 라운드의 싸움을 흉내 낸다. 게임이 아니라 어림이라 설계끼리, 노는 방식끼리 견주는 데만 쓴다.

노는 방식은 둘이다.
  good   쏘고 빠지고, 약한 적부터 잡고, 다친 유닛을 빼고, 길목 뒤에 자리를 잡는다. 사람이라 반응이 늦고, 맡은 유닛이 많을수록 더 늦다
  plain  다 같이 어택땅만 한다. 시즈를 안 하고, 마법은 처음 보이는 적에게 쓴다
언덕 아래에서 위로 쏘면 절반쯤 빗나간다. 시야는 넣지 않았다. 사람은 리빌러로, 적은 사람의 시야를 받아서 양쪽 다 보기 때문이다.
넣지 않은 것: 투사체가 나는 시간, 유닛이 도는 시간, 실드 회복, 스톰과 힐 말고 다른 마법, 수송, 적의 마법.
"""
import math
import random

DT = 4                                  # 한 걸음의 프레임
TIMER = 16                              # 화면 시계의 1 은 16프레임(실제 0.672초)
PATIENCE = 450                          # 시간 제한이 없는 판을 여기까지만 돌려 본다(실제 5분)
SEE = 288                               # 적이 가까운 사람을 무는 거리(픽셀)
UPHILL = .53                            # 낮은 데서 높은 데로 쏠 때 맞을 확률
FACTOR = {1: (1, .5, .75, 1), 2: (1, 1, .5, .25), 3: (1, 1, 1, 1), 4: (1, 1, 1, 1)}     # 폭발형, 진동형, 일반형 × 크기
TURNS = [(math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)) for k in range(16)]
STORM = (112 / 16, 48, 16)              # 한 걸음 피해, 반지름, 걸음 수(약 2.7초)
RING = {"corsair": ((40, 1), (70, .5), (100, .25)), "siege": ((10, 1), (25, .5), (40, .25)), "near": ((26, .7),),
        "reaver": ((20, 1), (40, .5), (60, .25))}


class Land:
    """한 구역의 걷는 칸과 길찾기. 좌표는 픽셀, 칸은 타일이다."""

    def __init__(self, open_tiles, box, mine, gates, guard=None, level=None):
        """gates 는 {이름: [x, y]}. 첫째가 기본으로 보는 곳이다. level 은 {칸: 높이} 이고 평지면 None 이다."""
        self.level = level
        self.tiles, self.box = open_tiles, [v * 32 for v in box]
        self.mine, self.gates = [v * 32 for v in mine], {k: [v * 32 for v in at] for k, at in gates.items()}
        self.foe = next(iter(self.gates.values()))
        self.guard = [v * 32 for v in guard] if guard else None
        self._clear, self._field, self._free, self._near = {}, {}, {}, {}
        self.near = {c: [(c[0] + a, c[1] + b) for a in (-1, 0, 1) for b in (-1, 0, 1)
                         if (a or b) and {(c[0] + a, c[1] + b), (c[0] + a, c[1]), (c[0], c[1] + b)} <= open_tiles] for c in open_tiles}
        self._door = {}
        self.path = self.way(self.foe, self.mine)

    def open(self, x, y):
        return (int(x) >> 5, int(y) >> 5) in self.tiles

    def cell(self, p):
        c = (int(p[0]) >> 5, int(p[1]) >> 5)
        if c in self.tiles:
            return c
        if c not in self._near:
            self._near[c] = min(self.tiles, key=lambda t: (t[0] - c[0]) ** 2 + (t[1] - c[1]) ** 2)
        return self._near[c]

    def field(self, goal):
        """goal 칸까지 남은 거리."""
        if goal not in self._field:
            far, edge = {goal: 0}, [goal]
            for c in edge:
                for n in self.near[c]:
                    if n not in far:
                        far[n] = far[c] + 1
                        edge.append(n)
            self._field[goal] = far
        return self._field[goal]

    def clear(self, a, b):
        key = (a, b) if a < b else (b, a)
        if key not in self._clear:
            n = 2 * max(abs(a[0] - b[0]), abs(a[1] - b[1])) or 1
            self._clear[key] = all((int(a[0] + .5 + (b[0] - a[0]) * k / n), int(a[1] + .5 + (b[1] - a[1]) * k / n)) in self.tiles
                                   for k in range(n + 1))
        return self._clear[key]

    def next(self, a, b):
        """a 칸에서 b 칸으로 갈 때 다음 칸."""
        far = self.field(b)
        return min(self.near.get(a) or [b], key=lambda c: (far.get(c, 9999), (c[0] - b[0]) ** 2 + (c[1] - b[1]) ** 2))

    def way(self, start, goal):
        a, b = self.cell(start), self.cell(goal)
        out = [a]
        while a != b and len(out) < 999:
            if a not in self.field(b):
                return []
            a = self.next(a, b)
            out.append(a)
        return out

    def door(self, x, y):
        """거기서 오는 적이 지날 길에서 사람 쪽 자리가 처음 똑바로 보이는 곳. 길목 뒤에 서는 기준이다."""
        c = self.cell((x, y))
        if c not in self._door:
            me = self.cell(self.mine)
            at = next((p for p in self.way((x, y), self.mine) if self.clear(p, me)), me)
            self._door[c] = at[0] * 32 + 16, at[1] * 32 + 16
        return self._door[c]

    def free(self, x, y, k, fly):
        """그 방향으로 막히기까지의 거리(600까지)."""
        key = (int(x) >> 4, int(y) >> 4, k, fly)
        if key not in self._free:
            # 칸 가운데에서 잰다. 부른 자리에서 재면 먼저 부른 유닛에 따라 값이 달라져 되풀이해도 같은 결과가 안 나온다
            x, y = key[0] * 16 + 8, key[1] * 16 + 8
            (cx, cy), d = TURNS[k], 16
            l, t, r, b = self.box
            ok = (lambda px, py: l < px < r and t < py < b) if fly else self.open
            while d < 600 and ok(x + cx * d, y + cy * d):
                d += 16
            self._free[key] = max(0, d - 24)
        return self._free[key]


class Unit:
    __slots__ = ("s", "x", "y", "hp", "sh", "full", "ready", "busy", "aim", "look", "side", "mate", "stim", "juice", "dug", "turn", "gone", "n")

    def __init__(self, spec, x, y, side, mate, share=1.):
        self.s, self.x, self.y, self.side, self.mate = spec, x, y, side, mate
        self.hp, self.sh, self.full = spec["hp"] * share, spec["shields"] * share, spec["hp"] + spec["shields"]
        self.ready = self.busy = self.stim = self.look = 0
        self.aim, self.juice, self.dug, self.turn, self.gone, self.n = None, 200, 0, None, False, self.hp + self.sh     # n 은 적이면 처음 체력, 우리면 차례


class Battle:
    def __init__(self, land, mine, waves, limit, style, seed, hold=False, how="push", goal=None, guard=None):
        """mine 은 [(사람, spec, 수)], waves 는 [(언제, [(spec, 수, 체력 비율, [나오는 곳])])] 이고 언제는 시계의 숫자나 {"left": 남은 적}.
        hold 면 자리를 잡고 막는 판이다. guard 는 지킬 건물의 {hp, shields, armor}."""
        self.land, self.hold, self.good, self.limit = land, hold, style == "good", (limit or PATIENCE) * TIMER
        self.how, self.goal, self.waves = how, goal or {"kind": "kill"}, list(waves)
        self.targets = set(self.goal.get("units", []))
        self.rng = random.Random(seed)
        self.time, self.clouds = 0, []
        self.mine = [Unit(s, *self.spot(land.mine, s, 26 * math.sqrt(sum(m[2] for m in mine))), 0, who) for who, s, n in mine for _ in range(n)]
        self.foes, self.guard = [], None
        if guard:
            self.guard = Unit({**guard, "fly": False, "size": 3, "body": 40, "label": "건물"}, *land.guard, 0, None)
        whole = sum(n * share * (s["hp"] + s["shields"]) for _when, row in self.waves for s, n, share, _at in row)
        self.come()
        load = {}
        for n, u in enumerate(self.mine):
            u.n = n
            load[u.mate] = load.get(u.mate, 0) + 1
        # 사람이 한 걸음(0.17초)마다 유닛 하나를 다시 다룰 확률. 유닛이 많으면 손이 모자란다
        self.hand = {who: max(.22, .62 - .08 * (n - 1)) for who, n in load.items()}
        self.start = [sum(u.hp + u.sh for u in self.mine), whole]
        self.door = land.guard if guard else land.door(*land.foe)

    def come(self):
        """차례가 된 떼를 내보낸다."""
        while self.waves:
            when, row = self.waves[0]
            if self.time < when * TIMER if not isinstance(when, dict) else len(self.foes) > when["left"]:
                return
            self.waves.pop(0)
            self.fresh = self.time
            for s, n, share, gates in row:
                for i in range(n):
                    self.foes.append(Unit(s, *self.spot(self.land.gates[gates[i % len(gates)]], s, 18 * math.sqrt(sum(r[1] for r in row) / len(gates))), 1, 0, share))

    def over(self):
        """끝난 까닭. 안 끝났으면 None."""
        if not self.mine:
            return "전멸"
        if self.guard and self.guard.gone:
            return "건물"
        clear = not self.foes and not self.waves
        if self.goal["kind"] == "target":
            clear = clear or not any(f.s["label"] in self.targets for f in self.foes) and not any(s["label"] in self.targets for _w, row in self.waves for s, *_ in row)
        if clear or self.goal["kind"] == "survive" and self.time >= self.limit:
            return "승리"
        return "시간" if self.time >= self.limit else None

    def spot(self, at, spec, spread):
        for _ in range(40):
            x, y = at[0] + self.rng.uniform(-spread, spread), at[1] + self.rng.uniform(-spread, spread)
            l, t, r, b = self.land.box
            if (l < x < r and t < y < b) if spec["fly"] else self.land.open(x, y):
                return x, y
        return tuple(at)

    def run(self):
        """(점수, 걸린 프레임, 끝난 까닭). 점수는 이기면 남은 우리 체력의 비율, 지면 남은 적 체력의 비율에 -를 붙인 것."""
        while True:
            why = self.over()
            if why == "승리":
                left = sum(u.hp + u.sh for u in self.mine) / self.start[0]
                return max(.02, min(left, self.guard.hp / self.guard.s["hp"]) if self.guard else left), self.time, why
            if why:
                late = sum(n * share * (s["hp"] + s["shields"]) for _w, row in self.waves for s, n, share, _at in row)
                return -max(.02, min(1, (sum(u.hp + u.sh for u in self.foes) + late) / self.start[1])), self.time, why
            self.step()
            self.come()

    def step(self):
        self.time += DT
        for cloud in self.clouds:
            cloud[2] -= 1
            for u in self.mine + self.foes:
                if (u.x - cloud[0]) ** 2 + (u.y - cloud[1]) ** 2 < STORM[1] ** 2:
                    self.hurt(u, STORM[0], (1, 1, 1, 1), True)
        self.clouds = [c for c in self.clouds if c[2] > 0]
        if self.hold and self.time % 48 == 0 and self.foes:      # 앞장선 적이 어느 길목으로 오는지 보고 옮겨 선다
            lead = min(self.foes, key=lambda f: math.hypot(f.x - self.land.mine[0], f.y - self.land.mine[1]))
            self.door = self.land.guard if self.guard else self.land.mine if lead.s["fly"] else self.land.door(lead.x, lead.y)
        for u in self.mine:
            if not u.gone:
                self.person(u)
        for u in self.foes:
            if not u.gone:
                self.enemy(u)
        self.mine, self.foes = [u for u in self.mine if not u.gone], [u for u in self.foes if not u.gone]
        if self.time // DT % 2:
            self.push(self.foes)
            self.push(self.mine)

    # --- 몸 ---

    def hurt(self, u, amount, factor, raw=False):
        took = min(u.sh, amount)
        u.sh -= took
        if amount > took:
            u.hp -= amount - took if raw else max(.5, (amount - took - u.s["armor"]) * factor[u.s["size"]])
        if u.hp <= 0:
            u.gone = True

    def push(self, side):
        row = sorted(side, key=lambda u: u.x)
        for i, a in enumerate(row):
            ra, fly = a.s["body"], a.s["fly"]
            for b in row[i + 1:]:
                dx = b.x - a.x
                if dx > 40:
                    break
                if fly != b.s["fly"] or fly and not a.side:
                    continue
                room = ra + b.s["body"]
                dy = b.y - a.y
                if abs(dy) < room and dx < room:
                    d = math.hypot(dx, dy) or 1
                    if d < room:
                        k = (room - d) / d / 2
                        if not b.dug:
                            self.shift(b, dx * k, dy * k)
                        if not a.dug:
                            self.shift(a, -dx * k, -dy * k)

    def shift(self, u, dx, dy):
        x, y = u.x + dx, u.y + dy
        if u.s["fly"]:
            l, t, r, b = self.land.box
            u.x, u.y = min(r, max(l, x)), min(b, max(t, y))
        elif self.land.open(x, y):
            u.x, u.y = x, y
        elif self.land.open(x, u.y):
            u.x = x
        elif self.land.open(u.x, y):
            u.y = y

    def go(self, u, x, y):
        step = u.s["speed"] * DT * (1.5 if u.stim > 0 else 1)
        if not u.s["fly"]:
            a, b = (int(u.x) >> 5, int(u.y) >> 5), (int(x) >> 5, int(y) >> 5)
            if b not in self.land.tiles:
                b = self.land.cell((x, y))
            if a != b and a in self.land.tiles and not self.land.clear(a, b):
                c = self.land.next(a, b)
                x, y = c[0] * 32 + 16, c[1] * 32 + 16
        dx, dy = x - u.x, y - u.y
        d = math.hypot(dx, dy)
        if d > 1:
            k = min(1, step / d)
            self.shift(u, dx * k, dy * k)

    @staticmethod
    def gun(u, foe):
        s = u.s["dig"] if u.dug else u.s
        return s["air"] if foe.s["fly"] else s["ground"]

    @staticmethod
    def gap(a, b):
        return math.hypot(a.x - b.x, a.y - b.y) - a.s["body"] - b.s["body"]

    def fire(self, u, foe, gun):
        damage, hits, factor, cool, _reach = gun
        level = self.land.level
        if level and not u.s["fly"] and not foe.s["fly"] and _reach > 40 and level.get((int(u.x) >> 5, int(u.y) >> 5), 0) < level.get((int(foe.x) >> 5, int(foe.y) >> 5), 0) and self.rng.random() > UPHILL:
            u.ready, u.busy = cool // 2 if u.stim > 0 else cool, 5
            return
        for _ in range(hits):
            self.hurt(foe, damage, factor)
        u.ready = cool // 2 if u.stim > 0 else cool
        u.busy = 5 if cool < 26 else 7
        others = self.foes if u.side == 0 else self.mine
        kind = "siege" if u.dug and u.s["splash"] is None else u.s["splash"]
        if kind == "bounce":
            left, at, hit = damage, foe, {id(foe)}
            for _ in range(2):
                left /= 3
                near = [o for o in others if not o.gone and id(o) not in hit and (o.x - at.x) ** 2 + (o.y - at.y) ** 2 < 9216]
                if not near:
                    break
                at = min(near, key=lambda o: (o.x - at.x) ** 2 + (o.y - at.y) ** 2)
                hit.add(id(at))
                self.hurt(at, left, factor)
        elif kind == "line":
            d = math.hypot(foe.x - u.x, foe.y - u.y) or 1
            cx, cy = (foe.x - u.x) / d, (foe.y - u.y) / d
            for o in others:
                if o is not foe and not o.gone and not o.s["fly"]:
                    dx, dy = o.x - u.x, o.y - u.y
                    if 0 < dx * cx + dy * cy < 208 and abs(dx * cy - dy * cx) < 20 + o.s["body"] / 2:
                        self.hurt(o, damage, factor)
        elif kind:
            rings = RING[kind]
            far = rings[-1][0]
            for o in others:
                if o is not foe and not o.gone and o.s["fly"] == foe.s["fly"] and abs(o.x - foe.x) < far + 20:
                    d = math.hypot(o.x - foe.x, o.y - foe.y) - o.s["body"] / 2
                    share = next((k for r, k in rings if d <= r), 0)
                    if share:
                        self.hurt(o, damage * share * hits, factor)
        if u.s["once"]:
            u.gone = True

    # --- 적: 우리 자리나 지킬 건물로 어택땅. stay 면 다가오거나 맞을 때까지 제자리에 있는다 ---

    def nearest(self, u, side):
        best, near, dig = None, 1e9, u.s["dig"]
        for o in side:
            if not o.gone and (self.gun(u, o) or dig and dig["air" if o.s["fly"] else "ground"]):
                d = (o.x - u.x) ** 2 + (o.y - u.y) ** 2
                if d < near:
                    best, near = o, d
        return best, math.sqrt(near)

    def enemy(self, u):
        u.ready -= DT
        u.busy -= DT
        u.look -= 1
        if u.busy > 0:
            return
        if u.look <= 0 or u.aim is None or u.aim.gone:
            u.aim, d = self.nearest(u, self.mine)
            calm = u.hp + u.sh >= u.n * .999
            if d > (SEE * 1.6 if u.turn else SEE) and (self.how != "stay" or calm):
                u.aim = None
            if u.aim is None and self.guard and u.s["ground"] and math.hypot(self.guard.x - u.x, self.guard.y - u.y) < SEE:
                u.aim = self.guard
            u.turn = u.aim is not None
            u.look = 4
        if u.aim is None:
            if self.how == "stay":
                return
            goal = self.land.guard if self.guard else self.land.mine
            if abs(u.x - goal[0]) + abs(u.y - goal[1]) < 200:       # 사람 자리까지 왔는데 아무도 없으면 돌아다니며 찾는다
                far, _d = self.nearest(u, self.mine)
                goal = (far.x, far.y) if far else self.land.foe
            self.go(u, *goal)
            return
        gun = self.gun(u, u.aim)
        if self.gap(u, u.aim) <= gun[4]:
            if u.ready <= 0:
                self.fire(u, u.aim, gun)
        else:
            self.go(u, u.aim.x, u.aim.y)

    # --- 사람 ---

    def person(self, u):
        s = u.s
        u.ready -= DT
        u.busy -= DT
        u.stim -= DT
        if u.busy > 0 or not self.foes:
            return
        if s["heals"]:
            return self.heal(u)
        if s["storms"]:
            return self.cast(u)
        foe, d = self.nearest(u, self.foes)
        if foe is None:                                    # 때릴 수 없는 적만 남았다. 도망 다닌다
            near = min(self.foes, key=lambda f: (f.x - u.x) ** 2 + (f.y - u.y) ** 2)
            return self.run_away(u, [near])
        think = self.rng.random() < self.hand[u.mate]
        if s["dig"] and (s["ground"] is None or self.good):
            return self.dig(u, foe, d)
        gun = self.gun(u, foe)
        if not self.good:
            return self.plain(u, foe, gun)
        self.skilled(u, foe, gun, think)

    def plain(self, u, foe, gun):
        if self.gap(u, foe) <= gun[4]:
            if u.ready <= 0:
                self.fire(u, foe, gun)
        elif self.hold and self.time - self.fresh < 300 and self.gap(u, foe) > SEE:
            return                                         # 처음에는 나온 자리에서 기다린다
        else:
            self.go(u, foe.x, foe.y)

    def post(self, u, reach):
        """길목 뒤에 설 자리."""
        door, base = self.door, self.land.mine
        dx, dy = base[0] - door[0], base[1] - door[1]
        d = math.hypot(dx, dy) or 1
        back = min(d, max(30, reach * .8))
        k = u.n % 7 - 3
        return door[0] + dx / d * back - dy / d * k * 22, door[1] + dy / d * back + dx / d * k * 22

    def dig(self, u, foe, d):
        """시즈와 버로우. 자리를 잡고 적이 오면 박는다."""
        gun = self.gun(u, foe) if u.dug else (u.s["dig"]["air"] if foe.s["fly"] else u.s["dig"]["ground"])
        if gun is None:
            return self.plain(u, foe, self.gun(u, foe)) if self.gun(u, foe) else None
        low = 64 if u.s["ground"] else 0                    # 시즈 모드는 바로 앞을 못 쏜다
        if not u.dug:
            if d < gun[4] + (-10 if self.how == "stay" else 40) or not self.good:
                u.dug, u.busy = 1, 40 if low else 22
            elif self.hold and self.good and self.time - self.fresh < 900:
                self.go(u, *self.post(u, gun[4]))
            else:
                self.go(u, foe.x, foe.y)
            return
        if u.ready <= 0:
            near = [f for f in self.foes if not f.gone and f.s["fly"] == foe.s["fly"] and low <= self.gap(u, f) + u.s["body"] and self.gap(u, f) <= gun[4]]
            if near:
                self.fire(u, min(near, key=lambda f: abs(self.gap(u, f) - 100)), gun)
            elif d > gun[4] + (20 if self.how == "stay" else 150) or not low:
                if self.gap(u, foe) > gun[4] + 20 and self.rng.random() < .1:
                    u.dug, u.busy = 0, 40 if low else 22

    def skilled(self, u, foe, gun, think):
        s, reach = u.s, gun[4]
        threat, inside, worst, tight = [], [], None, 1e9
        x, y, fly, body, sky, flat = u.x, u.y, s["fly"], s["body"], s["air"], s["ground"]
        for f in self.foes:                                # 가장 많이 도는 곳이라 한 번에 센다
            dx, dy = f.x - x, f.y - y
            if f.gone or not (-420 < dx < 420 and -420 < dy < 420):
                continue
            fs = f.s
            far, theirs = math.hypot(dx, dy) - body - fs["body"], ((fs["dig"] if f.dug else fs)["air" if fly else "ground"])
            if theirs:
                threat.append(f)
                if far - theirs[4] < tight:
                    worst, tight = f, far - theirs[4]
            ours = sky if fs["fly"] else flat
            if ours and far <= ours[4]:
                inside.append(f)
        if s["stims"] and inside and u.stim <= 0 and u.hp > s["hp"] * .45 and think:
            u.hp, u.stim = u.hp - 10, 220
        # 더 빠르고 더 멀리 쏘면 한 대 맞을 거리에서는 멈추지 않는다. 4초 넘게 못 쐈으면 그냥 쏜다
        if u.ready <= 0 and u.ready > -96 and threat:
            hit = self.gun(worst, u)[4]
            if reach > hit + 20 and s["speed"] > worst.s["speed"] * 1.05 and self.gap(u, worst) < hit + worst.s["speed"] * 6:
                if think or u.turn is None:
                    u.turn = self.heading(u, threat)
                return self.slide(u)
        if u.ready <= 0 and inside:
            if think or u.turn is None:                    # 다시 공격을 누른다
                u.turn = None
                best = min(inside, key=lambda f: (f.hp + f.sh) + (0 if not s["splash"] else self.gap(u, f)))
                self.fire(u, best, self.gun(u, best))
            elif u.turn is not None:
                self.slide(u)
            return
        if threat:
            hit = self.gun(worst, u)[4]
            close = self.gap(u, worst)
            kite = reach > hit + 20 and s["speed"] > worst.s["speed"] * .8 and u.ready > DT and close < min(reach * .9, hit + 130)
            hurt = u.hp + u.sh < .3 * u.full and close < hit + 40 and len(self.mine) > 1 and worst.aim is u and s["speed"] >= worst.s["speed"] * .9
            if kite or hurt:
                if think or u.turn is None:
                    u.turn = self.heading(u, threat)
                return self.slide(u)
        if u.turn is not None and not think:
            return self.slide(u)
        u.turn = None
        theirs = self.gun(foe, u)
        shot = theirs and theirs[4] > reach and self.gap(u, foe) < theirs[4] + 60      # 저쪽이 더 멀리 쏘면 기다리지 않고 붙는다
        if self.hold and self.time - self.fresh < 800 and not shot and self.gap(u, foe) > reach + (110 if reach > 60 else 60):
            return self.go(u, *self.post(u, reach))
        if not inside:
            self.go(u, foe.x, foe.y)

    def heading(self, u, threat):
        best, turn = None, 0
        danger = sorted(threat, key=lambda f: (f.x - u.x) ** 2 + (f.y - u.y) ** 2)[:7]
        for k, (cx, cy) in enumerate(TURNS):
            free, score = self.land.free(u.x, u.y, k, u.s["fly"]), 0
            for look in (12, 40):
                want = u.s["speed"] * look
                d = min(want, free)
                px, py = u.x + cx * d, u.y + cy * d
                score += min(min(math.hypot(f.x - px, f.y - py) - f.s["speed"] * look * .6 for f in danger), 260) - (want - d) * .9
            if best is None or score > best:
                best, turn = score, k
        return turn

    def slide(self, u):
        cx, cy = TURNS[u.turn]
        step = u.s["speed"] * DT * (1.5 if u.stim > 0 else 1)
        self.shift(u, cx * step, cy * step)

    def run_away(self, u, near):
        if u.dug:
            return
        u.turn = self.heading(u, near)
        self.slide(u)

    def heal(self, u):
        sick = [m for m in self.mine if m is not u and not m.gone and m.s["organic"] and m.hp < m.s["hp"] - 1]
        army = [m for m in self.mine if m is not u and not m.s["heals"]]
        if sick and u.juice > 0:
            m = min(sick, key=lambda m: (m.x - u.x) ** 2 + (m.y - u.y) ** 2 + (0 if m.hp < m.s["hp"] * .6 else 4000))
            if self.gap(u, m) < 32:
                gain = min(m.s["hp"] - m.hp, 2.4)
                m.hp += gain
                u.juice -= gain / 2
            else:
                self.go(u, m.x, m.y)
        elif army:
            m = min(army, key=lambda m: (m.x - u.x) ** 2 + (m.y - u.y) ** 2)
            if self.gap(u, m) > 40:
                self.go(u, m.x, m.y)
        else:
            self.run_away(u, self.foes[:5])

    def cast(self, u):
        near = [f for f in self.foes if not f.gone and (f.x - u.x) ** 2 + (f.y - u.y) ** 2 < 288 ** 2]
        if near and u.juice >= 75 and u.ready <= 0:
            fresh = [f for f in near if all((f.x - c[0]) ** 2 + (f.y - c[1]) ** 2 > 6400 for c in self.clouds)]
            if fresh and not self.good:
                at = min(fresh, key=lambda f: (f.x - u.x) ** 2 + (f.y - u.y) ** 2)
                return self.storm(u, at)
            if fresh:
                worth = lambda c: sum(min(f.hp + f.sh, 112) for f in fresh if (f.x - c.x) ** 2 + (f.y - c.y) ** 2 < 48 ** 2)
                at = max(fresh[:14], key=worth)
                if worth(at) >= min(200, .3 * sum(f.hp + f.sh for f in self.foes)) and self.rng.random() < .5:
                    return self.storm(u, at)
        front = [m for m in self.mine if not m.s["storms"] and not m.gone]
        close = min(self.foes, key=lambda f: (f.x - u.x) ** 2 + (f.y - u.y) ** 2)
        if self.good and self.gap(u, close) < 150:
            self.run_away(u, near or [close])
        elif u.juice >= 75 and not near:
            self.go(u, close.x, close.y) if not self.hold or self.time - self.fresh > 500 else None
        elif front:
            m = front[0]
            if self.gap(u, m) > 90:
                self.go(u, m.x, m.y)

    def storm(self, u, at):
        u.juice, u.ready = u.juice - 75, 24
        self.clouds.append([at.x + self.rng.uniform(-14, 14), at.y + self.rng.uniform(-14, 14), STORM[2]])
