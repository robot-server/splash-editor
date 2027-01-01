"""맵에 들어간 트리거를 그대로 돌리는 작은 엔진. 게임이 아니라 어림이다.

트리거 글을 읽어 조건과 동작을 순서대로 실행하고, 그 위에서 유닛이 걷고 싸운다. 트리거를 잘못 적으면 여기서도 잘못 돈다.
모르는 조건이나 동작을 만나면 멈춘다. 게임이 무시하는 것은 여기서도 무시한다: 빈자리, 나간 사람, P9~P12 의 `Set Deaths` 와 `Create Unit`.
빼놓은 것: 유닛끼리 길을 막는 것, 언덕에서 빗나감, 저그 체력 회복, 건물이 길을 막는 것."""
from __future__ import annotations

import collections
import math
import re

import unit_facts as facts
from design import BEACONS, CREEP_HELP, CREEPERS, CYCLE, SPEED, TIMER_UNIT, UPGRADES, flies, needs_creep, speed
from design import plain as design_plain

FRAMES = 31
FACTOR = {1: (0.5, 0.75, 1.0), 2: (1.0, 0.5, 0.25), 3: (1.0, 1.0, 1.0)}     # 폭발형, 진동형, 일반형 x 소형, 중형, 대형
BUCKET, SEE = 224, 224                 # 적을 찾는 묶음의 크기와 스스로 덤비는 거리(픽셀)
SPLASH = {"Terran Siege Tank (Tank Mode)": 1.0, "Terran Firebat": 1.6, "Gui Montag (Firebat)": 1.6, "Protoss Archon": 1.8, "Tassadar/Zeratul (Archon)": 1.8, "Zerg Mutalisk": 1.3, "Kukulza (Mutalisk)": 1.3,
          "Terran Valkyrie": 2.0, "Protoss Corsair": 1.6}


class Unit:
    __slots__ = ("kind", "own", "x", "y", "hp", "sh", "max", "armor", "size", "dmg", "cool", "range", "dtype", "speed", "ready", "goal", "target", "building", "flyer", "hits_air", "hits_ground",
                 "places", "crowd", "dead", "splash", "worth", "idle", "ups", "bonus")


def split_args(text):
    return [a.strip().strip('"') for a in re.findall(r'\s*(?:"(?:[^"\\]|\\.)*"|[^,"]+)', text)]


def parse(text):
    """트리거 글 → [(플레이어들, 조건들, 동작들, 되풀이하는가)]. 조건과 동작은 (이름, 인자들) 이다."""
    out = []
    for block in re.split(r"//-+//", text):
        head = re.search(r"Trigger\((.*?)\)\{", block)
        if not head:
            continue
        conds, acts = re.search(r"Conditions:(.*?)Actions:(.*)\}", block, re.S).groups()
        call = lambda part: [(m[1].strip(), split_args(m[2])) for line in part.split("Flags:")[0].splitlines() if (m := re.match(r"\s*([^(;]+)\((.*)\);\s*$", line))]
        a = call(acts)
        out.append((split_args(head[1]), call(conds), [x for x in a if x[0] not in ("Preserve Trigger", "Comment")], any(x[0] == "Preserve Trigger" for x in a)))
    return out


COMPARE = {"At least": lambda a, n: a >= n, "At most": lambda a, n: a <= n, "Exactly": lambda a, n: a == n}
SILENT = {"Play WAV", "Center View", "Minimap Ping", "Set Mission Objectives", "Mission Objectives", "Leader Board Control At Location", "Leader Board Points", "Leaderboard Computer Players", "Set Alliance Status", "No Actions"}


class Land:
    """걸을 수 있는 타일과 길. 판마다 다시 쓰므로 길 표를 쌓아 둔다."""

    def __init__(self, w, h, walk):
        self.w, self.h, self.walk, self.near, self.fields = w, h, walk, {}, {}
        for x, y in walk:
            row = [(x + a, y + b) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)) if (x + a, y + b) in walk]
            row += [(x + a, y + b) for a in (-1, 1) for b in (-1, 1) if (x + a, y + b) in walk and (x + a, y) in walk and (x, y + b) in walk]
            self.near[x, y] = row
        self.snaps = {}

    def snap(self, at):
        if at in self.near:
            return at
        if at not in self.snaps:
            got = at
            for r in range(1, 12):
                ring = [(at[0] + a, at[1] + b) for a in range(-r, r + 1) for b in range(-r, r + 1) if max(abs(a), abs(b)) == r and (at[0] + a, at[1] + b) in self.near]
                if ring:
                    got = min(ring, key=lambda t: (t[0] - at[0]) ** 2 + (t[1] - at[1]) ** 2)
                    break
            self.snaps[at] = got
        return self.snaps[at]

    def way(self, goal):
        """타일마다 goal 로 가는 다음 타일."""
        got = self.fields.get(goal)
        if got is None:
            dist, edge, d, got = {goal: 0}, [goal], 0, {goal: goal}
            while edge:
                d, fresh = d + 1, []
                for c in edge:
                    for n in self.near.get(c, ()):
                        if n not in dist:
                            dist[n], got[n] = d, c
                            fresh.append(n)
                edge = fresh
            if len(self.fields) > 3000:
                self.fields.clear()
            self.fields[goal] = got
        return got


class World:
    def __init__(self, D, rows, land, stats, here, rng, preplaced, log=None):
        """rows: parse 한 트리거, here: 사람이 앉은 자리 번호들, preplaced: [(유닛, 주인, 픽셀 x, y)]"""
        self.D, self.land, self.stats, self.rng, self.log = D, land, stats, rng, log
        self.here = set(here)
        self.active = self.here | set(D.rivals) | set(D.wilds)
        self.side = {n: s["team"] if s["who"] != "야생" else f"야생{n}" for n, s in D.seats.items()}
        self.force = D.forces()
        self.force_name = dict(zip(map(design_plain, D.d["text"]["forces"]), sorted(set(self.force.values()))))      # 저장한 맵의 트리거는 세력을 이름으로 부른다
        self.places = {k: [x * 32, y * 32, (x + w) * 32, (y + h) * 32] for k, (x, y, w, h) in D.places().items()}
        self.places["목표"] = [0, 0, 64, 64]
        self.places["Anywhere"] = [0, 0, D.size[0] * 32, D.size[1] * 32]
        self.fixed = collections.defaultdict(list)
        for name, (l, t, r, b) in self.places.items():
            if name not in ("나올 곳", "목표", "Anywhere"):
                for x in range(l // 32, -(-r // 32)):
                    for y in range(t // 32, -(-b // 32)):
                        self.fixed[x, y].append(name)
        self.fixed = {k: tuple(v) for k, v in self.fixed.items()}
        self.units, self.count, self.total = [], collections.Counter(), collections.Counter()
        # 건물이 서는 조건: 크립(타일 → 언제까지), 한가운데를 본 때, 컴퓨터의 가리개를 걷었나, 안 선 횟수
        self.creep, self.seen, self.lifted, self.unbuilt = {}, {}, True, collections.Counter()
        self.hearts = {f"땅 {c}": [v * 32 for v in D.mid(c)] for c in D.order}
        self.eyes = {n: D.team_seats[s["team"]] if s["team"] in D.team_seats and n in D.team_seats[s["team"]] else [n] for n, s in D.seats.items()}
        self.deaths, self.switch = collections.Counter(), collections.defaultdict(bool)
        self.ore, self.score, self.custom, self.razed = [0] * 13, [0] * 13, [0] * 13, [0] * 13
        self.time, self.timer, self.result, self.said = 0.0, 0.0, {}, collections.Counter()
        self.peak, self.moved_order, self.level, self.studying = 0, 0, collections.Counter(), {}
        for row in D.ups:                                 # 시작 단계는 컴퓨터까지 모두에게 걸린다
            self.level.update({(p, UPGRADES[row["what"]][0]): row["start"] for p in range(1, 9)})
        for kind, own, x, y in preplaced:
            if own in self.active:
                self.make(kind, own, x, y)
        self.rows = {p: [] for p in range(1, 9)}
        for who, conds, acts, keep in rows:
            for p in self.who_runs(who):
                if p in self.active:
                    self.rows[p].append([[self.cond(c, p) for c in conds if c[0] != "Always"], [f for a in acts if a[0] not in SILENT for f in [self.act(a, p)] if f], keep])

    def who_runs(self, names):
        out = []
        for n in names:
            m = re.fullmatch(r"Player (\d+)", n)
            if n == "All players":
                out += range(1, 9)
            elif m:
                out.append(int(m[1]))
            else:
                raise ValueError(f"모르는 플레이어: {n}")
        return out

    def who(self, name, me):
        """트리거의 플레이어 이름 → 자리 번호들."""
        if name == "Current Player":
            return [me]
        if name == "All players":
            return list(range(1, 9))
        if name == "Foes":
            return [n for n in self.side if n != me and self.side[n] != self.side[me]]
        if name == "Allies":
            return [n for n in self.side if n != me and self.side[n] == self.side[me]]
        if name in self.force_name:
            return [n for n, f in self.force.items() if f == self.force_name[name]]
        if name.startswith("Force "):
            return [n for n, f in self.force.items() if f == int(name[6:])]
        return [int(name.split()[1])]

    # -- 유닛 --------------------------------------------------------------
    def make(self, kind, own, x, y):
        D, st, u = self.D, self.stats[kind], Unit()
        s = D.units.get(kind) or next((k for k in D.kinds.values() if k["building"] == kind), None) or next((c for c in [*D.carriers, *([D.courier] if D.courier else [])] if c["unit"] == kind), {})
        u.kind, u.own, u.x, u.y = kind, own, float(x), float(y)
        u.max = u.hp = float(s.get("hp", st["hp"]))
        u.sh, u.armor, u.size = float(s.get("shields", 0)), s.get("armor", 0), min(2, max(0, st["size"] - 1))
        # 표에 없던 유닛은 공용 표의 무기를 쓴다. 포탑, 인터셉터, 스캐럽까지 찾아 준다
        guns = None if kind in SPEED or kind in BEACONS or any(k["building"] == kind for k in D.kinds.values()) or kind == "Protoss Pylon" else [g for g in (facts.gun(kind), facts.gun(kind, "air")) if g]
        hits = max(st["ground_hits"], st["air_hits"], 1) if guns is None else max([g["hits"] for g in guns], default=1)
        u.dmg = s.get("damage", 0) * hits
        u.cool = max(1, st["ground_cooldown"] if st["ground_weapon"] < 130 else st["air_cooldown"] if "air_cooldown" in st else 22)
        u.range, u.dtype = max(st["ground_range"], st["air_range"]), st["ground_dmg_type"] or st["air_dmg_type"] or 3
        u.hits_ground, u.hits_air = st["ground_weapon"] < 130, st["air_weapon"] < 130
        if guns is not None:
            u.hits_ground, u.hits_air = facts.gun(kind) is not None, facts.gun(kind, "air") is not None
            if guns:
                u.cool, u.range, u.dtype = guns[0]["cooldown"], max(g["range"] for g in guns), guns[0]["type"] or 3
            else:
                u.dmg = 0
        u.building = kind in {k["building"] for k in D.kinds.values()} or kind in BEACONS or kind in ("Protoss Pylon", CREEP_HELP)
        u.flyer, u.speed = not u.building and flies(kind), 0 if u.building else speed(kind)
        u.ready, u.goal, u.target, u.dead, u.crowd, u.splash, u.worth, u.idle = 0.0, None, None, False, 0, SPLASH.get(kind, 1.0) if guns is None else 1.5 if any(g["splash"] for g in guns) else 1.0, st["destroy_score"], 0
        u.ups = (st["ground_dmg_upgrade"] if u.hits_ground else st["air_dmg_upgrade"] if u.hits_air else None, None if u.building else st["armor_upgrade"])
        u.bonus = s.get("bonus", 0) * hits
        u.places = ()
        if kind in CREEPERS:
            self.creep.update(dict.fromkeys(self.under(kind, x, y), math.inf))
        self.units.append(u)
        self.tally(u, 1)
        return u

    def tally(self, u, n):
        """그 유닛을 세는 표에 넣거나(1) 뺀다(-1)."""
        group = "Buildings" if u.building else "Men"
        if n > 0:
            u.places = self.fixed.get((int(u.x) // 32, int(u.y) // 32), ())
            if u.building and u.kind not in BEACONS:
                u.places = tuple(p for p in u.places if not p.startswith("터 "))
        for p in u.places:
            self.count[p, u.own, u.kind] += n
            self.count[p, u.own, group] += n
        self.total[u.own, u.kind] += n
        self.total[u.own, group] += n

    def drop(self, u, killer=None):
        if u.dead:
            return
        u.dead = True
        if u.kind in CREEPERS:                            # 크립은 서서히 걷힌다. 짧게 잡아 한 바퀴만 남는다고 본다
            self.creep.update(dict.fromkeys(self.under(u.kind, u.x, u.y), self.time + CYCLE))
        self.tally(u, -1)
        self.deaths[u.own, u.kind] += 1
        if killer is not None and killer != 12:
            if u.building:
                self.razed[killer] += u.worth
            else:
                self.score[killer] += u.worth

    def shift(self, u, x, y):
        self.tally(u, -1)
        u.x, u.y = float(x), float(y)
        self.tally(u, 1)

    def inside(self, u, name):
        if name in ("나올 곳", "목표", "Anywhere"):
            l, t, r, b = self.places[name]
            return l <= u.x < r and t <= u.y < b
        return name in u.places

    def those(self, owners, kind, where):
        own = set(owners)
        for u in self.units:
            if not u.dead and u.own in own and (kind == "Any unit" or kind == u.kind or kind == ("Buildings" if u.building else "Men")) and self.inside(u, where):
                yield u

    def leave(self, p):
        """사람이 나간다. 트리거가 멈추고, 유닛은 중립(P12)이 되고, 그 칸에는 더 적을 수 없다."""
        self.active.discard(p)
        self.here.discard(p)
        self.rows[p] = []
        for u in self.units:
            if u.own == p and not u.dead:
                self.tally(u, -1)
                u.own, u.goal, u.target = 12, None, None
                self.tally(u, 1)

    # -- 조건과 동작 ---------------------------------------------------------
    def tally_of(self, owners, kind, where=None):
        keys = [(o, k) if where is None else (where, o, k) for o in owners for k in (("Men", "Buildings") if kind == "Any unit" else (kind,))]
        table = self.total if where is None else self.count
        if len(keys) == 1:
            key = keys[0]
            return lambda: table[key]
        return lambda: sum([table[k] for k in keys])

    def cond(self, c, me):
        name, a = c
        if name == "Deaths":
            key, test, n, D = (self.who(a[0], me)[0], a[1]), COMPARE[a[2]], int(a[3]), self.deaths
            return (lambda: D[key] == n) if a[2] == "Exactly" else (lambda: D[key] >= n) if a[2] == "At least" else (lambda: D[key] <= n)
        if name == "Command":
            f, test, n = self.tally_of(self.who(a[0], me), a[1]), COMPARE[a[2]], int(a[3])
            return lambda: test(f(), n)
        if name == "Bring":
            f, test, n = self.tally_of(self.who(a[0], me), a[1], a[2]), COMPARE[a[3]], int(a[4])
            return lambda: test(f(), n)
        if name == "Commands the Most At":
            rows = [self.tally_of([o], a[0], a[1]) for o in range(1, 9)]
            return lambda: rows[me - 1]() >= max(f() for f in rows)
        if name == "Accumulate":
            test, n = COMPARE[a[1]], int(a[2])
            return lambda: test(self.ore[me], n)
        if name == "Score":
            test, n, table = COMPARE[a[2]], int(a[3]), {"Kills": self.score, "Razings": self.razed, "Custom": self.custom}[a[1]]
            return lambda: test(table[me], n)
        if name == "Switch":
            key, on = a[0], a[1] == "set"
            return lambda: self.switch[key] is on
        if name == "Countdown Timer":
            test, n = COMPARE[a[0]], int(a[1])
            return lambda: test(int(self.timer), n)
        raise ValueError(f"엔진이 모르는 조건: {name}")

    def middle(self, where):
        l, t, r, b = self.places[where]
        return (l + r) / 2, (t + b) / 2

    def under(self, kind, x, y):
        """건물이 덮는 타일."""
        w, h = self.D.place(kind)
        left, top = int(x - w * 16) // 32, int(y - h * 16) // 32
        return [(left + i, top + j) for i in range(w) for j in range(h)]

    def watch(self):
        """누가 어느 칸의 한가운데를 보고 있나. 한편은 시야를 함께 쓴다. 게임은 본 것을 100프레임마다 다시 셈하므로 그만큼 남는다."""
        for u in self.units:
            if u.own > 8 or u.building and u.kind in BEACONS:
                continue
            for p in u.places:
                if p.startswith("땅 "):
                    x, y = self.hearts[p]
                    far = self.stats[u.kind]["sight"] * 32 - 48
                    if (u.x - x) ** 2 + (u.y - y) ** 2 <= far * far:
                        for own in self.eyes[u.own]:
                            self.seen[own, p] = self.time

    def stands(self, own, kind, where, x, y):
        """게임이 그 건물을 세워 주는가(OpenBW can_place_building): 주인이 가 본 땅이고, 지금 보고 있는 칸이면 크립 건물은 크립 위라야 한다."""
        known = self.seen.get((own, where))
        if known is None and not (self.lifted and own not in self.D.humans):
            return False
        if needs_creep(kind) and known is not None and self.time - known <= 4.2:
            return all(self.creep.get(t, -1) >= self.time for t in self.under(kind, x, y))
        return True

    def create(self, own, kind, n, where):
        x, y = self.middle(where)
        D = self.D
        if kind == CREEP_HELP or kind in {k["building"] for k in D.kinds.values()}:
            if not self.stands(own, kind, where, x, y):
                self.unbuilt[own, kind] += 1
                return
            w, h = D.place(kind)
            if any(not u.dead and abs(u.x - x) < w * 16 and abs(u.y - y) < h * 16 and (u.building or not u.flyer) for u in self.units):
                return
            self.make(kind, own, x, y)
            return
        for _ in range(n):
            turn, far = self.rng.random() * 6.283, 0 if where.startswith("옆 ") else self.rng.uniform(70, 110)
            self.make(kind, own, x + math.cos(turn) * far, y + math.sin(turn) * far)

    def act(self, c, me):
        name, a = c
        W = self
        if name == "Set Deaths":
            who = self.who(a[0], me)[0]
            key, how, n, D = (who, a[1]), a[2], int(a[3]), self.deaths

            def run():
                if who in W.active:                      # 게임은 빈자리와 나간 사람, P9~P12 의 칸에 적지 않는다
                    D[key] = n if how == "Set To" else D[key] + n if how == "Add" else max(0, D[key] - n)
        elif name == "Set Resources":
            how, n = a[1], int(a[2])

            def run():
                W.ore[me] = n if how == "Set To" else W.ore[me] + n if how == "Add" else max(0, W.ore[me] - n)
        elif name == "Set Score":
            who, how, n, table = self.who(a[0], me)[0], a[1], int(a[2]), {"Kills": self.score, "Razings": self.razed, "Custom": self.custom}[a[3]]

            def run():
                table[who] = n if how == "Set To" else table[who] + n if how == "Add" else max(0, table[who] - n)
        elif name == "Set Switch":
            key, how = a

            def run():
                W.switch[key] = W.rng.random() < .5 if how == "randomize" else how == "set"
        elif name == "Set Countdown Timer":
            n = int(a[1])

            def run():
                W.timer = float(n)
        elif name == "Display Text Message":
            text = a[1]

            def run():
                W.said[me, text] += 1
                if W.log is not None:
                    W.log.append((round(W.time), me, re.sub(r"\\x..", "", text)))
        elif name == "Create Unit":
            own, kind, n, where = self.who(a[0], me)[0], a[1], int(a[2]), a[3]

            def run():
                if own in W.active:
                    W.create(own, kind, n, where)
        elif name in ("Kill Unit At Location", "Remove Unit At Location", "Remove Unit"):
            own, kind = self.who(a[0], me), a[1]
            n, where = (0, "Anywhere") if name == "Remove Unit" else (0 if a[2] == "All" else int(a[2]), a[3])

            def run():
                if own == [12] and not W.total[12, "Men"] and not W.total[12, "Buildings"]:
                    return
                for i, u in enumerate(list(W.those(own, kind, where))):
                    if n and i >= n:
                        break
                    W.drop(u)
        elif name == "Give Units to Player":
            old, new, kind, where = self.who(a[0], me), self.who(a[1], me)[0], a[2], a[4]

            def run():
                if W.total[old[0], "Men"] or W.total[old[0], "Buildings"]:
                    for u in list(W.those(old, kind, where)):
                        W.tally(u, -1)
                        u.own = new
                        W.tally(u, 1)
        elif name == "Move Unit":
            own, kind, src, dst = self.who(a[0], me), a[1], a[3], a[4]

            def run():
                x, y = W.middle(dst)
                far = 0 if kind == self.D.picker else 80 if dst != "비켜" else 60
                for u in list(W.those(own, kind, src)):
                    turn = W.rng.random() * 6.283
                    W.shift(u, x + math.cos(turn) * far, y + math.sin(turn) * far)
        elif name == "Move Location":
            own, kind, src, dst = self.who(a[0], me), a[1], a[2], a[3]

            def run():
                u = next(W.those(own, kind, src), None)
                x, y = (u.x, u.y) if u else W.middle(src)
                l, t, r, b = W.places[dst]
                W.places[dst] = [x - (r - l) / 2, y - (b - t) / 2, x + (r - l) / 2, y + (b - t) / 2]
        elif name == "Order":
            own, kind, src, dst = self.who(a[0], me), a[1], a[2], a[3]

            def run():
                x, y = W.middle(dst)
                W.send([u for u in W.those(own, kind, src) if u.speed], x, y)
        elif name == "Modify Unit Hit Points":
            own, kind, pct, n, where = self.who(a[0], me), a[1], int(a[2]), 0 if a[3] == "All" else int(a[3]), a[4]

            def run():
                for i, u in enumerate(W.those(own, kind, where)):
                    if n and i >= n:
                        break
                    u.hp = max(1.0, u.max * pct / 100)
        elif name in ("Modify Unit Hanger Count", "Run AI Script"):      # 탄과 시야는 모의에 없다
            def run():
                pass
        elif name in ("Victory", "Defeat"):
            def run():
                W.result.setdefault(me, name)
        else:
            raise ValueError(f"엔진이 모르는 동작: {name}")
        return run

    def study(self, me, row):
        """업그레이드 한 단계를 산다. 건물 하나는 한 번에 하나만 연구한다."""
        what, shop = UPGRADES[row["what"]]
        done = self.level[me, what]
        cost = row["price"] + row["step"] * done
        if done >= row["levels"] or (me, shop) in self.studying or self.ore[me] < cost:
            return False
        self.ore[me] -= cost
        self.studying[me, shop] = (what, self.time + row["seconds"])
        return True

    def send(self, units, x, y):
        goal = self.land.snap((int(x) // 32, int(y) // 32))
        for u in units:
            u.goal, u.target, u.idle = (x, y) if u.flyer else goal, None, 0

    def triggers(self):
        for p in range(1, 9):
            for row in self.rows[p]:
                if row[2] is None:
                    continue
                for c in row[0]:
                    if not c():
                        break
                else:
                    for a in row[1]:
                        a()
                    if not row[2]:
                        row[2] = None
        if self.result:                                  # 한 사람이라도 이기면 나머지는 진 것이 된다
            if "Victory" in self.result.values():
                for p in self.here:
                    self.result.setdefault(p, "Defeat")
            for p in [p for p in self.here if p in self.result]:
                self.rows[p] = []
        if self.time % 120 < CYCLE:
            for p in self.rows:
                self.rows[p] = [r for r in self.rows[p] if r[2] is not None]

    # -- 걷기와 싸움 ----------------------------------------------------------
    def walk(self, u):
        left = u.speed * FRAMES
        if u.flyer:
            gx, gy = u.goal
            gap = math.hypot(gx - u.x, gy - u.y)
            if gap <= max(left, 60):
                u.goal = None
            k = min(1, left / gap) if gap else 0
            x, y = u.x + (gx - u.x) * k, u.y + (gy - u.y) * k
        else:
            x, y, here = u.x, u.y, self.land.snap((int(u.x) // 32, int(u.y) // 32))
            way, near = self.land.way(u.goal), 2 if u.dmg else 0
            if here not in way:
                u.goal = None
                return
            while left > 0:
                if here == u.goal or (abs(here[0] - u.goal[0]) <= near and abs(here[1] - u.goal[1]) <= near):
                    u.goal = None
                    break
                step = way[here]
                tx, ty = step[0] * 32 + 16, step[1] * 32 + 16
                gap = math.hypot(tx - x, ty - y) or 1
                if gap > left:
                    x, y = x + (tx - x) * left / gap, y + (ty - y) * left / gap
                    break
                x, y, here, left = tx, ty, step, left - gap
        u.x, u.y = x, y

    def fight(self):
        packs = collections.defaultdict(list)
        for u in self.units:
            u.crowd = 0
            if u.own <= 8 and u.kind != self.D.picker and u.kind not in BEACONS:
                packs[int(u.x) // BUCKET, int(u.y) // BUCKET].append(u)
        sides, side = {}, self.side
        for key in packs:                                # 둘레 아홉 묶음에 한 편뿐이면 싸움이 없다
            row = [u for a in (-1, 0, 1) for b in (-1, 0, 1) for u in packs.get((key[0] + a, key[1] + b), ())]
            sides[key] = row if len({side[u.own] for u in row}) > 1 else None
        for key, mine in packs.items():
            near = sides[key]
            for u in mine:
                if u.dead:
                    continue
                if near is None or not u.dmg:
                    if u.goal and u.speed:
                        self.walk(u)
                    continue
                me, left = side[u.own], FRAMES + u.ready
                for _ in range(3):
                    t = u.target
                    if t is None or t.dead or side.get(t.own) == me or t.own > 8 or (t.x - u.x) ** 2 + (t.y - u.y) ** 2 > 400 ** 2:
                        best, t = 1e18, None
                        for f in near:
                            if side[f.own] != me and not f.dead and (u.hits_air if f.flyer else u.hits_ground):
                                d = (f.x - u.x) ** 2 + (f.y - u.y) ** 2
                                if d > SEE * SEE and d > u.range * u.range:
                                    continue
                                d += 0 if f.dmg and not f.building else 160000 if not f.building else 90000 if f.dmg else 250000
                                if u.range < 40 and f.crowd >= (14 if f.building else 7):
                                    d += 500000
                                if d < best:
                                    best, t = d, f
                        u.target = t
                    if t is None:
                        break
                    gap = math.hypot(t.x - u.x, t.y - u.y) - (28 if t.building else 12) - 12
                    if gap > u.range:
                        if not u.speed:
                            u.target = None
                            break
                        go = min(u.speed * FRAMES * .8, gap - u.range + 4)
                        nx, ny = u.x + (t.x - u.x) * go / (gap + 24), u.y + (t.y - u.y) * go / (gap + 24)
                        if u.flyer or (int(nx) // 32, int(ny) // 32) in self.land.near:
                            u.x, u.y = nx, ny
                            left -= go / u.speed
                        else:                            # 벽 너머의 적이다. 길을 따라간다
                            old, u.goal = u.goal, self.land.snap((int(t.x) // 32, int(t.y) // 32))
                            self.walk(u)
                            u.goal, u.target = old, None
                            left = 0
                            break
                    t.crowd += 1
                    shots = int(left / u.cool)
                    if shots < 1:
                        break
                    each = (u.dmg + u.bonus * self.level[u.own, u.ups[0]]) * u.splash
                    hit = max(.5, each * FACTOR[u.dtype][t.size] - t.armor - self.level[t.own, t.ups[1]]) if t.sh <= 0 else each
                    need = math.ceil((t.hp + t.sh) / hit)
                    used = min(shots, need)
                    left -= used * u.cool
                    if t.sh > 0:
                        t.sh -= used * hit
                        if t.sh < 0:
                            t.hp, t.sh = t.hp + t.sh, 0
                    else:
                        t.hp -= used * hit
                    if t.hp <= 0:
                        self.drop(t, u.own)
                        u.target = None
                    else:
                        break
                u.ready = min(u.cool, max(0, left))
                if u.target is None and u.goal and u.speed:
                    self.walk(u)

    def advance(self):
        """트리거 한 바퀴만큼(실제 1.3초)."""
        for key, (what, when) in list(self.studying.items()):
            if self.time >= when:
                self.level[key[0], what] += 1
                del self.studying[key]
        self.watch()
        self.triggers()
        self.fight()
        self.units = [u for u in self.units if not u.dead]
        self.count.clear()
        self.total.clear()
        for u in self.units:
            self.tally(u, 1)
        self.time += CYCLE
        self.timer = max(0.0, self.timer - CYCLE / TIMER_UNIT)
        self.peak = max(self.peak, len(self.units))
