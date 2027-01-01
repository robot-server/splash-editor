"""맵에 들어간 트리거를 그대로 돌리는 작은 엔진. 게임이 아니라 어림이다.

트리거 글을 읽어 조건과 동작을 순서대로 실행하고, 그 위에서 유닛이 실제 지형을 걷고 싸운다. 규칙을 따로 흉내 내지 않아
트리거를 잘못 적으면 여기서도 잘못 돈다. 모르는 조건이나 동작을 만나면 멈춘다.
게임이 무시하는 것은 여기서도 무시한다: 빈자리, 나간 사람, P9~P12 의 `Set Deaths` 와 `Create Unit`, 위치 없는 P12 의 `Kill Unit`·`Remove Unit`.
나는 유닛은 벽을 넘어 곧장 가고, 공중을 때릴 무기가 있는 유닛만 맞힌다. 포탈은 그 편의 길에 넣는다.
빼놓은 것: 유닛끼리 부딪힘, 언덕에서 빗나감, 건물이 길을 막는 것(길막은 막는다), 저그 체력 회복, 마법, 인터셉터와 스캐럽."""
from __future__ import annotations

import collections
import math
import re

from design import CYCLE, UPGRADES

FRAMES = 31                            # 트리거 한 바퀴의 프레임. 반으로 나눠 걷고 싸운다
STEP = FRAMES / 2
FACTOR = {1: (0.5, 0.75, 1.0), 2: (1.0, 0.5, 0.25), 3: (1.0, 1.0, 1.0)}     # 폭발형, 진동형, 일반형 x 소형, 중형, 대형
BIG = 9999


class Unit:
    __slots__ = ("kind", "own", "x", "y", "hp", "sh", "max", "smax", "armor", "size", "dmg", "bonus", "hits", "cool", "range", "dtype", "speed", "ready", "goal", "fight",
                 "target", "inside", "load", "building", "done", "safe", "born", "grows", "plate", "fly", "gnd", "air")

    def tile(self):
        return int(self.x) // 32, int(self.y) // 32


class Ground:
    """걸을 수 있는 타일과 길. 판마다 다시 쓰므로 길 표를 쌓아 둔다."""

    def __init__(self, w, h, walk, barriers):
        """walk: 걸을 수 있는 타일 집합, barriers: 길막마다 덮는 타일 집합"""
        self.w, self.h, self.walk, self.bars = w, h, walk, barriers
        self.near = {}
        for x, y in walk:
            row = [(x + a, y + b) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)) if (x + a, y + b) in walk]
            row += [(x + a, y + b) for a in (-1, 1) for b in (-1, 1) if (x + a, y + b) in walk and (x + a, y) in walk and (x, y + b) in walk]
            self.near[x, y] = row
        self.fields, self.gates, self.doors = collections.OrderedDict(), {}, {}

    def portal(self, who, mouth, out, bars):
        """who 편의 포탈. 입구 타일에 들어가면 out 으로 나온다. bars: 이것을 막고 있는 길막 번호들"""
        out = self.snap(out)
        for t in mouth:
            if t in self.near:
                self.doors.setdefault(who, {})[t] = (out, tuple(bars))
                self.gates.setdefault(who, {}).setdefault(out, []).append((t, tuple(bars)))

    def snap(self, at):
        if at in self.near:
            return at
        for r in range(1, 12):
            ring = [(at[0] + a, at[1] + b) for a in range(-r, r + 1) for b in range(-r, r + 1) if max(abs(a), abs(b)) == r and (at[0] + a, at[1] + b) in self.near]
            if ring:
                return min(ring, key=lambda t: (t[0] - at[0]) ** 2 + (t[1] - at[1]) ** 2)
        return at

    def field(self, goal, shut, who=""):
        """goal 까지의 걸음 수. shut 은 서 있는 길막 번호 묶음이고 그 타일은 못 지난다."""
        gates, doors = self.gates.get(who), self.doors.get(who, {})
        key = (goal, shut, who if gates else "")
        got = self.fields.get(key)
        if got is None:
            block = set().union(*(self.bars[k] for k in shut)) if shut else set()
            got, edge, d, near = {goal: 0}, [goal], 0, self.near
            got.update(dict.fromkeys(block, -1))     # 막힌 타일은 들른 것으로 쳐 두었다가 지운다
            got[goal] = 0
            while edge:
                d += 1
                fresh = {n for c in edge for n in near.get(c, ()) if n not in got}
                if gates:                            # 입구로 걸어 들어가면 나오는 곳에서 이어진다
                    fresh = {n for n in fresh if n not in doors or any(b in shut for b in doors[n][1])}
                    fresh |= {t for c in edge for t, bars in gates.get(c, ()) if t not in got and not any(b in shut for b in bars)}
                got.update(dict.fromkeys(fresh, d))
                edge = fresh
            for t in block:
                if t != goal:
                    del got[t]
            self.fields[key] = got
            if len(self.fields) > 5000:
                self.fields.popitem(last=False)
        else:
            self.fields.move_to_end(key)
        return got


# ------------------------------------------------------------------ 트리거 읽기

def split_args(text):
    return [a.strip().strip('"') for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,]+', text)]


def parse(text):
    """트리거 글 → [(플레이어들, 조건들, 동작들, 되풀이하는가)]. 조건과 동작은 (이름, 인자들) 이다."""
    out = []
    for block in re.split(r"//-+//", text):
        head = re.search(r"Trigger\((.*?)\)\{", block)
        if not head:
            continue
        conds, acts = re.search(r"Conditions:(.*?)Actions:(.*)\}", block, re.S).groups()
        acts = acts.split("Flags:")[0]
        call = lambda part: [(m[1].strip(), split_args(m[2])) for line in part.splitlines() if (m := re.match(r"\s*([^(;]+)\((.*)\);\s*$", line))]
        a = call(acts)
        out.append((split_args(head[1]), call(conds), [x for x in a if x[0] not in ("Preserve Trigger", "Comment")], any(x[0] == "Preserve Trigger" for x in a)))
    return out


COMPARE = {"At least": lambda a, n: a >= n, "At most": lambda a, n: a <= n, "Exactly": lambda a, n: a == n}
SILENT = {"Display Text Message", "Play WAV", "Center View", "Minimap Ping", "Set Mission Objectives", "Leader Board Control", "Leader Board Resources",
          "Leader Board Points", "Set Alliance Status", "Wait", "No Actions", "Talking Portrait", "Transmission"}


class World:
    def __init__(self, triggers, places, ground, stats, spec, preplaced, here, limit_unit, rng, log=None, speeds=(), citizens=5, picker="", full=False):
        """places: 이름 → 픽셀 네모, spec: 유닛 → 능력치, preplaced: [(유닛, 주인, x, y)], here: 사람이 앉은 자리 번호들, citizens: 시민 자리 수(P1 부터), full: P8 도 사람이다"""
        self.full = full
        self.speeds, self.citizens, self.picker, self.eyes = dict(speeds), citizens, picker, {}
        self.ground, self.stats, self.spec, self.rng, self.log = ground, stats, spec, rng, log
        self.places = {k: list(v) for k, v in places.items()}
        self.places["Anywhere"] = [0, 0, ground.w * 32, ground.h * 32]
        self.here, self.units, self.by = set(here), [], collections.defaultdict(list)
        self.active = {*here} if full else {*here, 8}                     # 트리거가 값을 적을 수 있는 자리. 나가면 빠진다
        self.deaths, self.switch = collections.Counter(), collections.defaultdict(bool)
        self.ore, self.score, self.level, self.busy = [0] * 13, [0] * 13, [{} for _ in range(13)], [None] * 13
        self.time, self.timer, self.timer_left, self.result, self.said = 0.0, None, 0.0, {}, collections.Counter()
        self.unit_time = limit_unit
        self.bar_units = {}
        self.kills = collections.Counter()
        for kind, own, x, y in preplaced:
            if own in self.here or own > 8:
                self.make(kind, own, x, y)
        self.rows = {p: [] for p in range(1, 9)}
        for who, conds, acts, keep in triggers:
            for p in self.players(who):
                if p in self.here or p == 8 and not full:
                    self.rows[p].append([[self.cond(c, p) for c in conds if c[0] != "Always"], [self.act(a, p) for a in acts if a[0] not in SILENT],
                                         [a for a in acts if a[0] == "Display Text Message"], keep, p, conds, acts])
        self.folded = False

    @staticmethod
    def players(names):
        out = []
        for n in names:
            if n == "All players":
                out += range(1, 9)
            elif (m := re.fullmatch(r"(?:Player |P)(\d+)", n)):
                out.append(int(m[1]))
            else:
                raise ValueError(f"모르는 플레이어: {n}")
        return out

    def who(self, name, me):
        return me if name == "Current Player" else int(name.split()[1])

    # -- 유닛 --------------------------------------------------------------
    def make(self, kind, own, x, y):
        s, st, u = self.spec.get(kind, {}), self.stats[kind], Unit()
        u.kind, u.own, u.x, u.y = kind, own, float(x), float(y)
        u.max = u.hp = float(s.get("hp", st["hp"]))
        u.smax = u.sh = float(s.get("shields", 0))
        u.armor, u.size = s.get("armor", 0), st["size"]
        u.dmg, u.bonus, u.hits = s.get("damage", 0), s.get("bonus", 0), max(1, st["ground_hits"])
        u.cool, u.range, u.dtype = max(1, st["ground_cooldown"]), st["ground_range"], st["ground_dmg_type"] or 3
        u.fly, u.gnd, u.air = bool(st["flyer"]), st["ground_weapon"] < 130, None
        if st["air_weapon"] < 130:                   # 공중을 때리는 무기: 횟수, 간격, 사거리, 피해 꼴
            u.air = max(1, st["air_hits"]), st["ground_cooldown"] or 30, st["air_range"], st["air_dmg_type"] or 3      # 공중 무기의 간격은 표에 없어 지상 무기의 것을 쓴다
        if not u.gnd and not u.air:
            u.dmg = 0
        u.speed, u.ready, u.goal, u.fight, u.target, u.inside, u.load = self.speeds.get(kind, 0), 0.0, None, True, None, None, []
        u.building, u.done, u.safe, u.born = kind not in self.speeds, True, own > 8 or kind == self.picker, self.time
        u.grows, u.plate = st["ground_dmg_upgrade"], st["armor_upgrade"]      # 듣는 업그레이드 번호: 무기, 방어
        self.units.append(u)
        self.by[own, kind].append(u)
        return u

    def drop(self, u, killer=None):
        if u.hp <= -BIG:
            return
        u.hp = -BIG * 2
        self.units.remove(u)
        self.by[u.own, u.kind].remove(u)
        if u.inside:
            u.inside.load.remove(u)
        for n in list(u.load):                       # 벙커가 부서지면 안에 있던 유닛이 나온다
            n.inside, n.x, n.y = None, u.x + self.rng.randint(-24, 24), u.y + 40
        u.load = []
        self.deaths[u.own, u.kind] += 1
        if killer:
            self.score[killer.own] += 1
            self.kills[killer.own, u.kind] += 1

    def mine(self, own, kind):
        """own 의 kind 유닛들. Men 은 건물이 아닌 것 전부다."""
        if kind == "Any unit":
            return [u for u in self.units if u.own == own]
        if kind == "Men":
            return [u for u in self.units if u.own == own and not u.building]
        return self.by.get((own, kind), ())

    def inbox(self, u, name):
        l, t, r, b = self.places[name]
        return l <= u.x < r and t <= u.y < b

    def leave(self, p):
        """사람이 나간다. 트리거가 멈추고, 유닛은 중립이 되고, 그 칸에는 더 적을 수 없다."""
        self.active.discard(p)
        self.here.discard(p)
        self.rows[p] = []
        for u in [u for u in self.units if u.own == p]:
            self.by[p, u.kind].remove(u)
            u.own, u.goal, u.target = 12, None, None
            self.by[12, u.kind].append(u)

    # -- 조건과 동작 ---------------------------------------------------------
    def cond(self, c, me):
        name, a = c
        if name == "Deaths":
            key, test, n = (self.who(a[0], me), a[1]), COMPARE[a[2]], int(a[3])
            D = self.deaths
            return (lambda: D[key] == n) if a[2] == "Exactly" else (lambda: D[key] >= n) if a[2] == "At least" else (lambda: D[key] <= n)
        if name == "Command":
            own, kind, test, n = self.who(a[0], me), a[1], COMPARE[a[2]], int(a[3])
            if kind not in ("Men", "Any unit"):
                row = self.by[own, kind]
                return (lambda: not row and n == 0 or test(sum([u.done for u in row]), n))
            return lambda: test(sum(u.done for u in self.mine(own, kind)), n)
        if name == "Bring" and a[0] == "Foes":       # 컴퓨터의 적은 자리에 앉은 사람 모두다
            kind, where, test, n = a[1], a[2], COMPARE[a[3]], int(a[4])
            return lambda: test(sum(u.done and self.inbox(u, where) for p in self.here for u in self.by.get((p, kind), ())), n)
        if name == "Bring":
            own, kind, where, test, n = self.who(a[0], me), a[1], a[2], COMPARE[a[3]], int(a[4])
            loose = a[3] == "At most"                # At most 는 벙커 안의 유닛을 안 센다
            if kind not in ("Men", "Any unit") and a[3] == "At least":
                row = self.by[own, kind]
                return lambda: bool(row) and sum([u.done and self.inbox(u, where) for u in row]) >= n
            return lambda: test(sum(u.done and self.inbox(u, where) and not (loose and u.inside) for u in self.mine(own, kind)), n)
        if name == "Accumulate":
            own, test, n = self.who(a[0], me), COMPARE[a[1]], int(a[2])
            return lambda: test(self.ore[own], n)
        if name == "Score":
            own, test, n = self.who(a[0], me), COMPARE[a[2]], int(a[3])
            return lambda: test(self.score[own], n)
        if name == "Kill":
            own, kind, test, n = self.who(a[0], me), a[1], COMPARE[a[2]], int(a[3])
            return lambda: test(self.kills[own, kind], n)
        if name == "Elapsed Time":
            test, n = COMPARE[a[0]], int(a[1])
            return lambda: test(int(self.time / self.unit_time), n)
        if name == "Switch":
            key, on = a[0], a[1] == "set"
            return lambda: self.switch[key] is on
        if name == "Countdown Timer":
            test, n = COMPARE[a[0]], int(a[1])
            return lambda: test(int(self.timer_left) if self.timer is not None else 0, n)
        raise ValueError(f"엔진이 모르는 조건: {name}")

    def act(self, c, me):
        name, a = c
        W = self
        if name == "Set Deaths":
            key, how, n = (self.who(a[0], me), a[1]), a[2], int(a[3])

            def run():
                if key[0] not in W.active:
                    return
                W.deaths[key] = n if how == "Set To" else W.deaths[key] + n if how == "Add" else max(0, W.deaths[key] - n)
        elif name == "Set Resources":
            own, how, n = self.who(a[0], me), a[1], int(a[2])

            def run():
                W.ore[own] = n if how == "Set To" else W.ore[own] + n if how == "Add" else max(0, W.ore[own] - n)
        elif name == "Set Score":
            own, kills = self.who(a[0], me), a[3] == "Kills"

            def run():
                if kills:
                    W.score[own] = 0
        elif name == "Run AI Script":                # 켜는 사람이 그 자리의 눈을 빌린다
            on, seat = a[0][:3] == "+Vi", int(a[0][3:]) + 1 if a[0][1:3] == "Vi" else 0

            def run():
                (W.eyes.setdefault(me, set()).add if on else W.eyes.setdefault(me, set()).discard)(seat)
        elif name == "Set Invincibility":
            own, kind, where, on = self.who(a[0], me), a[1], a[2], a[3] == "enabled"

            def run():
                for u in W.mine(own, kind):
                    if W.inbox(u, where):
                        u.safe = on
        elif name == "Set Switch":
            key, how = a

            def run():
                W.switch[key] = W.rng.random() < .5 if how == "randomize" else how == "set"
        elif name == "Set Countdown Timer":
            n = int(a[1])

            def run():
                W.timer, W.timer_left = n, float(n)
        elif name.lower() in ("modify unit energy", "modify unit hanger count"):    # 마나와 탄은 셈하지 않는다
            def run():
                pass
        elif name in ("Create Unit", "Create Unit with Properties"):
            own, kind, n, where = self.who(a[0], me), a[1], int(a[2]), a[3]

            def run():
                if own not in W.active:
                    return
                l, t, r, b = W.places[where]
                for k in range(n):
                    W.make(kind, own, (l + r) / 2 + k % 5 * 12 - 24, (t + b) / 2 + k // 5 * 12)
        elif name in ("Kill Unit", "Remove Unit"):
            own, kind = self.who(a[0], me), a[1]

            def run():
                for u in list(W.mine(own, kind)) if own in W.active else ():
                    W.drop(u)
        elif name in ("Kill Unit At Location", "Remove Unit At Location"):
            own, kind, many, where = self.who(a[0], me), a[1], None if a[2] in ("All", "0") else int(a[2]), a[3]

            def run():
                for u in [u for u in W.mine(own, kind) if W.inbox(u, where)][:many]:
                    W.drop(u)
        elif name == "Move Unit":
            own, kind, src, dst = self.who(a[0], me), a[1], a[3], a[4]

            def run():
                l, t, r, b = W.places[dst]
                for u in W.mine(own, kind):
                    if W.inbox(u, src) and not u.inside:
                        u.x, u.y, u.goal = (l + r) / 2, (t + b) / 2, None
        elif name == "Move Location":
            own, kind, src, dst = self.who(a[0], me), a[1], a[2], a[3]

            def run():
                l, t, r, b = W.places[src]
                x, y = next(((u.x, u.y) for u in W.mine(own, kind) if not u.inside and W.inbox(u, src)), ((l + r) / 2, (t + b) / 2))
                l, t, r, b = W.places[dst]
                hw, hh = (r - l) / 2, (b - t) / 2
                W.places[dst] = [x - hw, y - hh, x + hw, y + hh]
        elif name == "Order":
            own, kind, src, dst, how = self.who(a[0], me), a[1], a[2], a[3], a[4]

            def run():
                l, t, r, b = W.places[dst]
                for u in W.mine(own, kind):
                    if u.speed and not u.inside and W.inbox(u, src):
                        u.goal, u.fight, u.target = W.ground.snap((int((l + r) / 64), int((t + b) / 64))), how == "attack", None
        elif name.lower() in ("modify unit hit points", "modify unit shield points"):
            own, kind, pct, where, hp = self.who(a[0], me), a[1], int(a[2]), a[4], "hit" in name.lower()

            def run():
                for u in W.mine(own, kind):
                    if W.inbox(u, where):
                        if hp:
                            u.hp = max(1.0, u.max * pct / 100)
                        else:
                            u.sh = u.smax * pct / 100
        elif name in ("Victory", "Defeat"):
            def run():
                W.result.setdefault(me, name)
        else:
            raise ValueError(f"엔진이 모르는 동작: {name}")
        return run

    def triggers(self):
        for p in range(1, 9):
            rows, spent = self.rows[p], False
            for row in rows:
                for c in row[0]:
                    if not c():
                        break
                else:
                    for a in row[1]:
                        a()
                    for _n, args in row[2]:
                        self.said[args[1]] += 1
                        if self.log is not None:
                            self.log.append((round(self.time), p, re.sub(r"\\x..", "", args[1])))
                    if not row[3]:
                        row[3], spent = None, True
            if spent:
                self.rows[p] = [r for r in rows if r[3] is not None]
        if not self.folded:
            self.fold()

    def fold(self):
        """첫 바퀴가 지나면 다시는 안 바뀌는 칸(인원, 누가 컴퓨터인가)이 있다. 영영 안 맞을 트리거를 덜어 낸다. 결과는 같다."""
        self.folded = True
        wrote = {(self.who(a[0], r[4]), a[1]) for rows in self.rows.values() for r in rows for n, a in r[6] if n == "Set Deaths"}
        for p, rows in self.rows.items():
            keep = []
            for r in rows:
                still = [(f, c) for f, c in zip(r[0], [c for c in r[5] if c[0] != "Always"]) if c[0] != "Deaths" or (self.who(c[1][0], p), c[1][1]) in wrote]
                fixed = [f for f, c in zip(r[0], [c for c in r[5] if c[0] != "Always"]) if c[0] == "Deaths" and (self.who(c[1][0], p), c[1][1]) not in wrote]
                if all(f() for f in fixed):
                    r[0], r[5] = [f for f, _c in still], [c for _f, c in still]
                    keep.append(r)
            self.rows[p] = keep

    # -- 걷기와 싸움 ----------------------------------------------------------
    def shut(self):
        return tuple(sorted(k for k, u in self.bar_units.items() if u.hp > 0))

    def walk(self, u, frames, shut):
        """한 타일씩 길을 따라 간다. 길막에 막히면 그 앞까지 간다."""
        left = u.speed * frames
        if u.fly:
            tx, ty = u.goal[0] * 32 + 16, u.goal[1] * 32 + 16
            gap = math.hypot(tx - u.x, ty - u.y)
            if gap <= left:
                u.x, u.y = tx, ty
                if not u.target:
                    u.goal = None
            else:
                u.x, u.y = u.x + (tx - u.x) * left / gap, u.y + (ty - u.y) * left / gap
            return
        who = "C" if u.own <= self.citizens else "T" if u.own <= 7 or self.full else ""
        field = self.ground.field(u.goal, shut, who)
        here = self.ground.snap(u.tile())
        if here not in field:                        # 길막 너머다. 길막이 없는 셈 치고 가다가 앞에서 선다
            field = self.ground.field(u.goal, (), who)
            if here not in field:
                u.goal = None
                return
        wall = {t for k in shut for t in self.ground.bars[k]} if shut else ()
        doors = self.ground.doors.get(who, ())
        while left > 0:
            if here in doors and not any(b in shut for b in doors[here][1]):
                return                               # 포탈에 닿았다. 트리거가 옮긴다
            if here == u.goal:
                if not u.target:
                    u.goal = None
                return
            d = field[here]
            step = min((n for n in self.ground.near[here] if field.get(n, BIG) < d), key=lambda n: (field[n], abs(n[0] * 32 + 16 - u.x) + abs(n[1] * 32 + 16 - u.y)), default=None)
            if step is None or step in wall:
                return
            tx, ty = step[0] * 32 + 16, step[1] * 32 + 16
            gap = math.hypot(tx - u.x, ty - u.y)
            if gap > left:
                u.x += (tx - u.x) * left / gap
                u.y += (ty - u.y) * left / gap
                return
            u.x, u.y, here, left = tx, ty, step, left - gap

    def hit(self, a, b, shots):
        level, plate = self.level[a.own].get(a.grows, 0), self.level[b.own].get(b.plate, 0)
        hits, dtype = (a.air[0], a.air[3]) if b.fly else (a.hits, a.dtype)
        for _ in range(hits):
            raw = a.dmg + a.bonus * level
            shield = min(b.sh, raw * shots)
            b.sh -= shield
            rest = shots - shield / raw if raw else 0
            if rest > 0:
                b.hp -= rest * max(.5, (raw - b.armor - plate) * FACTOR[dtype][min(2, max(0, b.size - 1))])
        if b.hp <= 0:
            self.drop(b, a)

    def reach(self, a, b):
        far = a.air[2] if a.air and (b.fly or not a.gnd) else a.range
        return far + (64 if a.inside else 0) + (28 if far < 40 else 16) + (24 if b.building else 0)

    def foes(self, own):
        """own 의 적. 컴퓨터는 빈 편을 맡는다."""
        side = lambda p: "C" if p <= self.citizens else "T" if p <= 7 else self.pc_side
        return [u for u in self.units if u.own <= 8 and u.own != own and side(u.own) != side(own) and not u.safe and not u.inside]

    def fight(self, frames):
        shut = self.shut()
        teams = {}
        for u in list(self.units):
            if u.hp <= 0 or u.own > 8 or u.safe:
                continue
            wait, u.ready = u.ready, max(0.0, u.ready - frames)
            t = u.target
            if t is not None and (t.hp <= 0 or t.inside or not (u.air if t.fly else u.gnd)):
                t = u.target = None
            if not u.dmg:
                if u.goal and not u.inside:
                    self.walk(u, frames, shut)
                continue
            key = 0 if u.own <= self.citizens or (u.own == 8 and self.pc_side == "C") else 1
            if key not in teams:
                teams[key] = self.foes(u.own)
            if t is None and u.fight:                # 가까운 적을 스스로 친다. 싸우는 유닛, 시민과 일꾼, 건물 차례다(OpenBW 의 unit_target_attack_priority)
                best = None
                look = max(self.reach(u, u), 160)
                for f in teams[key]:
                    if f.hp > 0 and (u.air if f.fly else u.gnd):
                        d = abs(f.x - u.x) + abs(f.y - u.y)
                        if d < look * 1.4 and (g := math.hypot(f.x - u.x, f.y - u.y)) < look and (best is None or (g := g + (0 if f.dmg > 2 else 2000 if f.building else 1000)) < best[0]):
                            best = (g if g > 999 or f.dmg > 2 else g + (2000 if f.building else 1000), f)
                t = best[1] if best else None
            if t is not None:
                gap = math.hypot(t.x - u.x, t.y - u.y)
                if gap <= self.reach(u, t):
                    if wait < frames:
                        cool = u.air[1] if t.fly else u.cool
                        shots = 1 + int((frames - wait) / cool)
                        u.ready = wait + shots * cool - frames
                        self.hit(u, t, shots)
                    if u.fight or u.target:
                        continue
                elif not u.inside and (u.target or u.fight):
                    old = u.goal
                    if gap < 96:                     # 바로 옆이면 곧장 다가간다
                        go = min(u.speed * frames, max(0, gap - self.reach(u, t) * .6))
                        nx, ny = u.x + (t.x - u.x) * go / gap, u.y + (t.y - u.y) * go / gap
                        if u.fly or (int(nx) // 32, int(ny) // 32) in self.ground.near and not any((int(nx) // 32, int(ny) // 32) in self.ground.bars[k] for k in shut):
                            u.x, u.y = nx, ny
                            continue
                    u.goal = self.ground.snap((t.tile()[0] & ~1, t.tile()[1] & ~1)) if t.kind not in self.bar_kinds else self.ground.snap(t.tile())
                    if u.goal:
                        self.walk(u, frames, shut)
                    if old:
                        u.goal = old
                    continue
            if u.goal and not u.inside:
                self.walk(u, frames, shut)

    def advance(self):
        """트리거 한 바퀴만큼(실제 1.3초)."""
        self.triggers()
        for _ in range(2):
            self.fight(STEP)
        for u in self.units:
            if u.load:
                for n in u.load:
                    n.x, n.y = u.x, u.y
            if u.smax and u.sh < u.smax:
                u.sh = min(u.smax, u.sh + FRAMES * 7 / 256)
        self.time += CYCLE
        if self.timer is not None:
            self.timer_left = max(0.0, self.timer_left - CYCLE / self.unit_time)
        for p, job in enumerate(self.busy):
            if job and self.time >= job[0]:
                self.level[p][job[1]] = self.level[p].get(job[1], 0) + 1
                self.busy[p] = None

    def attach_barriers(self, rows, kinds):
        """rows: 길막 번호마다 (유닛, x, y, 부술 수 있는가). 유닛을 세우고 번호와 잇는다."""
        self.bar_kinds = set(kinds)
        for k, (kind, x, y, soft) in enumerate(rows):
            self.bar_units[k] = self.make(kind, 12, x, y)
            self.bar_units[k].safe = not soft
