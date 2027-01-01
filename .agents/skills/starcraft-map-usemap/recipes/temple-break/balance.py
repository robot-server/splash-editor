#!/usr/bin/env python3
"""부대 표의 균형과 한 판을 모의로 잰다. recipe.py 가 맵을 내보내기 전에 부른다.

    python3 balance.py 설계.json --squads            # 부대끼리 붙인 표
    python3 balance.py 설계.json --games 8           # 한 판을 여러 번

게임이 아니라 어림이다. 절대값보다 값을 바꿨을 때 어느 쪽으로 움직이는지를 본다.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import json
import math
import os
import random
import statistics
import sys
import tempfile

import land
import world
from design import BEAT, LEVELS, Bad, Seats, battles, fights, foe, gun, hits_ground, load, mixes, stats, ups
from rules import WIN, Rules

WORKERS = 3                      # 한꺼번에 돌리는 모의 수. 다른 일도 함께 도는 컴퓨터라 적게 쓴다
EDGE = 1.0                       # 사람이 컴퓨터보다 잘 때리는 몫. 1 이면 똑같이 붙여 놓기만 한다. 시즈와 마법은 따로 친다
BLIND = {"Zerg Defiler", "Zerg Queen", "Terran Science Vessel", "Protoss Dark Archon", "Protoss Arbiter", "Terran Ghost"}     # 기술이 모의에 없어 힘을 못 재는 유닛


# ------------------------------------------------------------------ 부대 표

def tiers(d):
    """단계마다 나올 수 있는 부대들."""
    return [list(dict.fromkeys(q for x in d["styles"] for q in d["rooms"][x["rooms"][t]])) for t in range(len(d["styles"][0]["rooms"]))]


def army(d, q, n=3, seed=0):
    """같은 부대를 n 번 고른 것."""
    rng, rows = random.Random(seed), mixes(d["squads"][q])
    return [rng.choices([u for _, u in rows], [w for w, _ in rows])[0] for _ in range(n)]


def _duel(job):
    one, two, hand, over = job
    return sum(world.duel(one, two, s, over=over, hand=hand) for s in (1, 2)) / 2


_DONE = {}


def _shelf():
    """붙여 본 짝을 임시 폴더에 적어 둔다. 엔진이 바뀌면 이름이 달라져 새로 잰다."""
    code = b"".join(open(os.path.join(os.path.dirname(os.path.realpath(__file__)), f), "rb").read() for f in ("world.py",))
    return os.path.join(tempfile.gettempdir(), f"temple-break-duels-{hashlib.sha1(code).hexdigest()[:16]}.json")


def matrix(d, pool, hand=(True, True)):
    """{(앞, 뒤): 앞이 이기는 정도}. .5 를 넘으면 앞이 이긴다. 한 번 붙여 본 짝은 다시 재지 않는다."""
    over = d.get("stats") or {}
    note = json.dumps([over, hand], sort_keys=True)
    face = {q: json.dumps([army(d, q, 3, 1), army(d, q, 3, 2)]) for q in pool}
    size = {q: max(sum(u.values()) for _, u in mixes(d["squads"][q])) for q in pool}
    times = lambda a, b: 2 if max(size[a], size[b]) >= 10 else 3                # 유닛이 많으면 두 번씩만 골라 붙인다
    pairs = [(a, b) for i, a in enumerate(pool) for b in (pool[i:] if hand[0] == hand[1] else pool)]
    if not _DONE and os.path.exists(_shelf()):
        with open(_shelf(), encoding="utf-8") as f:
            _DONE.update({tuple(k): v for k, v in json.load(f)})
    todo = [(a, b) for a, b in pairs if (note, face[a], face[b]) not in _DONE]
    if todo:
        with concurrent.futures.ProcessPoolExecutor(WORKERS) as ex:
            jobs = [(army(d, a, times(a, b), 1), army(d, b, times(a, b), 2), hand, over) for a, b in todo]
            for (a, b), v in zip(todo, ex.map(_duel, jobs, chunksize=8)):
                _DONE[note, face[a], face[b]] = v
                if hand[0] == hand[1]:
                    _DONE.setdefault((note, face[b], face[a]), 1 - v)
        mine = f"{_shelf()}.{os.getpid()}"
        with open(mine, "w", encoding="utf-8") as f:
            json.dump([[list(k), v] for k, v in _DONE.items()], f)
        os.replace(mine, _shelf())
    out = {}
    for a, b in pairs:
        v = _DONE[note, face[a], face[b]]
        out[a, b] = v
        if hand[0] == hand[1]:
            out[b, a] = 1 - v if a != b else .5
    return out


def fit(d, rounds=8):
    """너무 센 부대는 가장 많은 유닛을 줄이고 약한 부대는 늘린다. 고친 부대 이름들을 돌려준다.

    바라는 이기는 몫은 20~75%. 가스가 있는 맵이면 공짜는 10~50%, 가스를 내는 것은 50~85% 다. 값을 내면 그만큼 세야 한다."""
    before, still = json.dumps(d["squads"], sort_keys=True), {}
    first_units = {q: dict(x.get("units", {})) for q, x in d["squads"].items()}
    for turn in range(rounds):
        moved = 0
        for pool in tiers(d):
            sure = [q for q in pool if "units" in d["squads"][q] and not any(u in BLIND for u in d["squads"][q]["units"])]
            got = matrix(d, sure)
            for q in sure:
                foes = [f for f in sure if f != q]
                share = sum(got[q, f] > .5 for f in foes) / max(1, len(foes))
                units, paid = d["squads"][q]["units"], d["squads"][q]["gas"]
                lo, hi = (.2, .75) if not d.get("gas") else (.5, .85) if paid else (.1, .5)
                u = max((x for x in units if fights(x)), key=lambda x: units[x] / (4 if units[x] == 1 else 1))
                step = max(1, round(units[u] * .12))
                first = first_units[q].get(u, units[u])                      # 부대의 모습이 바뀔 만큼은 깎지 않는다
                if share > hi and units[u] - step >= max(1, first * .6) and still.get(q) != 1:
                    units[u] -= step
                    still[q] = -1
                elif share < lo and still.get(q) != -1:
                    units[u] = min(24, units[u] + step)
                    still[q] = 1
                else:
                    continue
                moved += 1
        if not moved:
            break
    old = json.loads(before)
    return [q for q in d["squads"] if d["squads"][q] != old[q]]


def kind_of(d, q):
    """상대 꼴: 1 공중, 2 작은 떼, 3 큰 유닛, 0 섞임."""
    s, box = stats(), collections.Counter()
    for w, units in mixes(d["squads"][q]):
        for u, n in units.items():
            v = s[u]
            box[1 if v["flyer"] else 2 if v["size"] == 1 else 3 if v["size"] == 3 else 0] += w * n * max(.5, v["supply"] / 2)
    top, n = box.most_common(1)[0]
    return top if n >= .55 * sum(box.values()) else 0


def tables(d, seed=0):
    """컴퓨터가 고르는 표: [단계][상대 꼴] = 부대 여덟. smart 몫만큼은 그 꼴에 강한 것, 나머지는 골고루."""
    out, smart = [], foe(d)["smart"]
    for pool in tiers(d) if battles(d) else ():
        mine = [q for q in pool if d["squads"][q]["computer"]]
        got = matrix(d, pool, (False, True))
        rows = []
        for cat in range(4):
            foes = [q for q in pool if kind_of(d, q) == cat] if cat else pool
            foes = foes or pool
            rank = sorted(mine, key=lambda q: -statistics.mean(got[q, f] for f in foes))
            n = round(8 * smart) if cat else 0
            best = [rank[i % min(3, len(rank))] for i in range(n)]
            rest = [rank[(i * 2 + cat) % len(rank)] if len(rank) > 8 else rank[i % len(rank)] for i in range(8 - n)]
            if not any(d["squads"][q]["gas"] == 0 for q in best + rest):            # 가스가 없을 때 멈추지 않게 공짜 하나는 둔다
                rest = (rest or best)[:-1] + [next(q for q in rank if d["squads"][q]["gas"] == 0)] if rest else best[:-1] + [next(q for q in rank if d["squads"][q]["gas"] == 0)]
            rows.append((best + rest)[:8])
        out.append(rows)
    return out


def squads(d, bad, look):
    """하나만 고르면 늘 이기는 부대나 쓸 데 없는 부대가 있는지."""
    lines = []
    for t, pool in enumerate(tiers(d), 1):
        got = matrix(d, pool)
        sure = [q for q in pool if not any(u in BLIND for _, m in mixes(d["squads"][q]) for u in m)]
        for q in sure:
            foes = [f for f in sure if f != q]
            if len(foes) < 2:
                continue
            wins = [f for f in foes if got[q, f] > .5]
            share = len(wins) / len(foes)
            name = d["squads"][q]["name"]
            lines.append((t, q, share))
            if len(foes) >= 4 and "squads" not in (d.get("allow") or {}):
                bad.need(share < .9, f"squads.{q}", f"{t}단계에서 '{name}' 하나만 골라도 {len(foes)}가지 가운데 {len(wins)}가지를 이깁니다. 수를 줄이거나 가스를 매기고, 잡는 부대를 넣으세요")
                ground = any(hits_ground(u) for _, m in mixes(d["squads"][q]) for u in m)
                bad.need(share > 0 or not ground, f"squads.{q}", f"{t}단계에서 '{name}' 는 아무도 못 이깁니다. 수를 늘리거나 빼세요")
        paid, free = ([v for t2, q, v in lines if t2 == t and bool(d["squads"][q]["gas"]) == on] for on in (True, False))
        if paid and free and statistics.mean(paid) < statistics.mean(free) + .1:
            look.append(f"{t}단계: 가스를 내는 부대가 공짜 부대보다 별로 안 셉니다 ({statistics.mean(paid):.0%} 와 {statistics.mean(free):.0%}). 가스를 모을 까닭이 없습니다")
        for x in d["styles"]:
            room = [q for q in d["rooms"][x["rooms"][t - 1]]]
            hard = [d["squads"][f]["name"] for f in sure if f not in room and max(got[q, f] for q in room) < .45]
            if len(hard) * 4 > len(sure):
                look.append(f"{x['name']} {t}단계 방에는 {'; '.join(hard[:4])} 등 {len(hard)}가지에 맞설 부대가 없습니다. 팀원이 도와야 합니다")
    return lines


# -------------------------------------------------------------------- 한 판

class Hand:
    """사람 노릇을 하는 봇. 비콘에 시민을 올리고 부대를 몰고 간다. smart 만큼은 상대를 보고 고른다."""

    def __init__(self, w, rules, n, got, plan, seed):
        self.w, self.r, self.d, self.n, self.got = w, rules, rules.d, n, got
        self.team = rules.s.team[n]
        self.rng, self.plan = random.Random(seed * 97 + n), plan
        self.wait, self.order, self.aim, self.ore, self.keep = 3.0, 0.0, None, 0, False
        self.picked, self.aided = collections.Counter(), collections.Counter()

    def value(self, name):
        return self.w.deaths.get((self.n, self.r.slot.get(name, "")), 0)

    def on(self, u, place):
        l, t, r, b = self.w.box[place]
        u.x, u.y, u.goal = (l + r) / 2, (t + b) / 2, None

    def act(self):
        w, d, r = self.w, self.d, self.r
        self.wait -= BEAT
        if self.n not in w.active or self.wait > 0:
            return
        crew = d["crew"]
        men = w.pick(crew["drafter"], self.n)
        if men:
            style = self.value("style")
            if not style:
                i = self.plan.get("style", self.rng.randrange(len(d["styles"])))
                self.on(men[0], f"style {i + 1}")
            else:
                u = men[0]
                room = next((name for name, box in r.lobby.rooms.items() if box.box[0] * 32 <= u.x <= (box.box[0] + box.box[2]) * 32 and box.box[1] * 32 <= u.y <= (box.box[1] + box.box[3]) * 32), None)
                rows = d["rooms"][room]
                can = [i for i, q in enumerate(rows) if d["squads"][q]["gas"] <= w.gas[self.n]]
                i = self.choose(rows, can)
                self.picked[rows[i]] += 1
                self.on(u, f"room {room} {i + 1}")
            self.wait = 1.0
        for h, hall in d["halls"].items():
            here = w.pick(crew["token"], self.n, [v * 32 for v in (lambda b: (b[0], b[1], b[0] + b[2], b[1] + b[3]))(r.lobby.halls[h].box)])
            if here:
                pads, free = hall["pads"], []
                for i, p in enumerate(pads):
                    if all(self.value(name) <= top for name, top in r.give(p["gives"], self.team)[0]):
                        free.append(i)
                want = self.plan.get("grow")
                free = [i for i in free if want in pads[i]["gives"]] or free or [0]
                i = self.rng.choice(free)
                self.ore += pads[i]["gives"].get("ore", 0)
                w.perk[self.n] = self.level()
                self.on(here[0], f"hall {h} {i + 1}")
                self.wait = 1.0
        self.aid()
        self.lead(men)

    def aid(self):
        """싸우는 중에 가스가 넉넉하면 이따금 지원 유닛을 부른다."""
        w, r, h = self.w, self.r, None
        if r.helps and self.value("style") and self.value("alive") and self.rng.random() < .01:
            h = self.d["styles"][self.value("style") - 1].get("help")
        men = w.pick(self.d["crew"]["helper"], self.n) if h else ()
        can = [i for i, one in enumerate(r.helps[h], 1) if one["gas"] <= w.gas[self.n]] if men else ()
        if can:
            i = self.rng.choice(can)
            self.aided[i] += 1
            self.on(men[0], f"help {h} {i}")

    def level(self):
        up, left, n = ups(self.d), self.ore / 4, 0                     # 공격과 방어, 그리고 두어 갈래 공방에 나눠 쓴다고 친다
        while n < up["levels"] - up["start"] and left >= up["ore"] + up["step"] * n:
            left -= up["ore"] + up["step"] * n
            n += 1
        return n

    def choose(self, rows, can):
        plan = self.plan
        if "only" in plan:                                                    # 늘 같은 것만
            return can[plan["only"] % len(can)] if can else 0
        foes = collections.Counter()
        if self.rng.random() < plan.get("smart", .5):
            s = stats()
            for u in self.w.f.units:
                if u.alive and not u.building and u.own in self.r.s.team and self.r.s.team[u.own] != self.team and u.armed:
                    foes[1 if u.fly else 2 if u.size == 1 else 3 if u.size == 3 else 0] += u.value
        if foes and can:
            tier = self.got[min(self.value("room"), len(self.got) - 1)]
            top = foes.most_common(1)[0][0]
            return max(can, key=lambda i: tier.get((rows[i], top), .5) + self.rng.random() * .15)
        return self.rng.choice(can or [0])

    def lead(self, men):
        """부대를 몬다. 다 나올 때까지 모았다가, 우리 건물이 맞으면 막고 아니면 친다."""
        w, r = self.w, self.r
        self.order -= BEAT
        if self.order > 0:
            return
        self.order = 2.0
        x0, y0, x1, y1 = w.box["field"]
        mine = [u for u in w.pick("Men", self.n) if u.armed or u.heal]
        mine = [u for u in mine if x0 <= u.x <= x1 and y0 <= u.y <= y1]
        if not mine or men:
            self.keep = self.rng.random() < .5                                   # 부대마다 막으러 갈지 밀지 하나로 정한다. 그때그때 돌아서면 오가다 만다
            return
        for k, (t, f, _, _) in enumerate(r.goals, 1):
            if self.keep and t == self.team and len(w.pick_foes(self.n, f"zone {k}")) >= 4:
                return self.go(mine, k)
        if self.aim is None or not self.stands(self.aim):
            self.aim = self.target()
        if self.aim:
            self.go(mine, self.aim)

    def stands(self, k):
        return self.w.standing(self.r, k)

    def target(self):
        r, can = self.r, []
        for k, (t, f, _, _) in enumerate(r.goals, 1):
            if t == self.team or not self.stands(k):
                continue
            broken = self.value(f"broken{t}")
            if f or broken >= r.need:
                can.append((k, f))
        cores = [k for k, f in can if not f]
        together = random.Random(f"{self.team}:{int(self.w.time // 60)}")           # 팀은 1분마다 한 곳을 정해 함께 민다
        return together.choice(cores or [k for k, _ in can]) if can else None

    def go(self, mine, k):
        l, t, r, b = self.w.box[f"aim {k}"]
        for u in mine:
            u.goal, u.mode = ((l + r) / 2, (t + b) / 2), world.ATTACK


def setup(d, ground, lobby, got, table, people, seed, edge=1.0):
    """모의할 판 하나. 놓인 건물과 트리거는 맵에 들어가는 것과 같다."""
    r = Rules(d, lobby, table, tick=world.TICK)
    text = r.text()
    places = {k: land.edges(d, v) for k, v in land.spots(d, lobby).items()}
    over = {u: dict(v) for u, v in (d.get("stats") or {}).items()}
    fronts, core, rows = d["break"].get("fronts") or {}, d["break"]["core"], []
    for t, f, _, (x, y) in r.goals:
        spec = fronts[f] if f else core
        over[spec["unit"]] = {k: spec[k] for k in ("hp", "shields", "armor", "damage") if k in spec}
        rows.append((spec["unit"], r.s.owner[t], x, y, not f and bool(r.need)))
    rows += [(u, r.s.owner[t], *at, safe) for t, _, u, at, safe in land.gear(d)]
    w = World(text, places, ground, r.s.team, people, rows, seed, over, r.s.bots)
    w.edge = edge
    return r, w


class World(world.World):
    """사람 자리의 업그레이드와 손놀림을 얹은 판."""

    def __init__(self, *a, **k):
        self.perk, self.edge = collections.Counter(), 1.0
        super().__init__(*a, **k)

    def make(self, unit, own, x, y, safe=False):
        u = super().make(unit, own, x, y, safe)
        n = self.perk[own]
        if own in self.people and (n or self.edge != 1) and u.armed:
            for k, air in (("gun", False), ("flak", True)):
                g, arm = gun(unit, air), getattr(u, k)
                if arm:
                    setattr(u, k, ((arm[0] + (g[1] if g else 1) * n) * self.edge, *arm[1:]))
            u.armor += n
        return u

    def standing(self, r, k):
        """k 번째로 부술 건물. 누가 가지고 있든 찾는다."""
        return [u for o in {*r.s.owner, *r.s.of(r.goals[k - 1][0]), 12} for u in self.pick(r.what(k), o, self.box[f"aim {k}"])]

    def pick_foes(self, n, place):
        l, t, r, b = self.box[place]
        mine = self.team[n]
        return [u for u in self.f.units if u.alive and not u.building and u.armed and self.team.get(u.own, mine) != mine and l <= u.x <= r and t <= u.y <= b]


def play(job):
    """한 판. winner 는 이긴 팀(0부터), 사람이 모두 탈락했으면 -1, 안 끝났으면 None"""
    d, ground, lobby, got, table, people, seed, edge, plan, limit, quits = job
    r, w = setup(d, ground, lobby, got, table, people, seed, edge)
    # 사람끼리 하는 맵에서 '하나만' 을 재면 첫 팀만 그렇게 한다. 모두 그러면 잴 것이 없다
    hands = [Hand(w, r, n, got, plan if r.bots or r.s.team[n] == r.s.team[people[0]] else {"smart": .5}, seed) for n in people]
    fell, seen, over = {}, 0, 0
    while w.time < limit * 60:
        w.turn()
        for h in hands:
            h.act()
        if quits and w.time >= quits[1] and quits[0] in w.active:
            w.leave(quits[0])
        for k in range(1, len(r.goals) + 1):
            if k not in fell and w.time > 8 and not w.standing(r, k):
                fell[k] = w.time / 60
        seen = max(seen, len(w.f.units))
        won = next((t + 1 for t in range(len(d["teams"])) if w.switch[f"Switch {WIN + t}"]), 0)
        over += bool(won)
        if over >= 20 or all(n not in w.active or n in w.result for n in people) and w.result:
            break
    out = bool(people) and all(w.result.get(n, ("", 0))[0] == "Defeat" or n not in w.active for n in people)
    return dict(winner=won - 1 if won else -1 if out else None, minutes=w.time / 60, levels={n: w.custom[n] for n in r.s.team}, fell=fell, most=seen, result={n: v[0] for n, v in w.result.items()},
                when={n: v[1] for n, v in w.result.items()}, picks=sum((h.picked for h in hands), collections.Counter()), aided=sum(sum(h.aided.values()) for h in hands), said={k[1] for k in w.said}, seat=people)


def counters(d):
    """단계마다 {(부대, 상대 꼴): 이기는 정도}. 사람 봇이 고를 때 쓴다."""
    out = []
    for pool in tiers(d):
        got, one = matrix(d, pool), {}
        for q in pool:
            for cat in range(4):
                foes = [f for f in pool if kind_of(d, f) == cat]
                one[q, cat] = statistics.mean(got[q, f] for f in foes) if foes else .5
        out.append(one)
    return out


def games(d, maze, lobby, table, got, n=8):
    """설계가 정한 인원이 첫 팀에 다 앉고 나머지는 컴퓨터인 판들과, 혼자 앉은 판, 도중에 나가는 판."""
    s, limit = Seats(d), d["minutes"][1] * 1.6
    full = s.of(0, "people") if battles(d) else s.people                       # 컴퓨터가 안 싸우면 두 팀 모두 사람이 앉아야 싸움이 된다
    jobs = [("팀", (d, maze, lobby, got, table, full, i, EDGE, {"smart": .5}, limit, None)) for i in range(n)]
    alone = [s.people[0], s.people[-1]] if len(s.people) > 1 else s.people
    jobs += [("혼자", (d, maze, lobby, got, table, [p], 50 + p, EDGE, {"smart": .5}, limit if battles(d) else 3, None)) for p in alone]       # 사람끼리 하는 맵은 혼자면 상대가 없다. 바로 안 끝나는지만 본다
    if not battles(d):
        pair = [s.of(t, "people")[-1] for t in range(len(d["teams"]))]
        jobs.append(("한 명씩", (d, maze, lobby, got, table, pair, 60, EDGE, {"smart": .5}, limit, None)))
    if len(s.people) > 1:
        jobs.append(("나감", (d, maze, lobby, got, table, s.people, 90, EDGE, {"smart": .5}, limit, (s.people[1], 100))))
    jobs += [("하나만", (d, maze, lobby, got, table, full, 70 + i, EDGE, {"only": i, "smart": 0}, limit, None)) for i in range(2)]
    order = sorted(range(len(jobs)), key=lambda i: ("혼자", "한 명씩", "나감", "하나만", "팀").index(jobs[i][0]))       # 오래 걸리는 판부터 돌린다
    with concurrent.futures.ProcessPoolExecutor(WORKERS) as ex:
        done = dict(zip(order, ex.map(play, [jobs[i][1] for i in order])))
    return [(jobs[i][0], done[i]) for i in range(len(jobs))]


def judge(d, maze, lobby, bad, look, n=8):
    allow = d.get("allow") or {}
    lines = [f"{t}단계 부대가 이기는 몫: " + " / ".join(f"{d['squads'][q]['name']} {v:.0%}" for t2, q, v in rows if t2 == t) for rows in [squads(d, bad, look)] for t in sorted({r[0] for r in rows})]
    if bad:
        return lines, None
    table, got = tables(d), counters(d)
    rows = games(d, maze, lobby, table, got, n)
    team = [r for k, r in rows if k == "팀"]
    wins, fight = sum(r["winner"] == 0 for r in team) / len(team), battles(d)
    times = sorted(r["minutes"] for r in team)
    mid = statistics.median(times)
    lines.append(f"{len(team)}판: {'사람' if fight else '첫'} 팀이 {wins:.0%} 이김, {times[0]:.0f}~{times[-1]:.0f}분 (가운데 {mid:.0f}분), 한꺼번에 가장 많은 유닛 {max(r['most'] for r in team)}기")
    lines.append(f"레벨: 사람 {statistics.mean(r['levels'][p] for r in team for p in r['seat']):.1f}" + (f", 컴퓨터 {statistics.mean(r['levels'][b] for r in team for b in Seats(d).bots):.1f}" if fight else ""))
    if d.get("helps"):
        lines.append(f"싸우는 중에 부른 지원 유닛: 판마다 {statistics.mean(r['aided'] for r in team):.0f}번")
    if not fight:
        look.append("컴퓨터가 안 싸우는 맵입니다. 난이도는 잴 것이 없고, 혼자 들어가면 상대 없이 건물만 부숩니다")
    for k, r in rows:
        who = f"{k}({','.join(map(str, r['seat']))}번)"
        if k == "혼자" and not fight:
            bad.need(r["winner"] is None or r["minutes"] > 2, "teams", f"{who} 판이 들어가자마자 끝났습니다")
            lines.append(f"{who}: 상대 없이 {r['minutes']:.0f}분 지나도 판이 이어집니다")
            continue
        bad.need(r["winner"] is not None, "minutes", f"{who} 판이 {r['minutes']:.0f}분이 지나도 안 끝났습니다. 건물 체력을 낮추거나 late 로 후반에 다시 짜는 시간을 늘리세요. 상대 본진까지 걷는 시간과 비슷해야 이긴 쪽이 건물을 칩니다")
        if k != "팀":
            lines.append(f"{who}: {r['minutes']:.0f}분, {'사람 팀 승리' if r['winner'] == Seats(d).team[r['seat'][0]] else '패배' if r['winner'] is not None else '안 끝남'}")
        if r["winner"] is not None:
            here = [p for p in r["seat"] if Seats(d).team[p] == r["winner"] and r["result"].get(p) == "Victory"]
            left = [p for p in r["seat"] if Seats(d).team[p] == r["winner"]]
            gone = {r["seat"][1]} if k == "나감" else set()
            bad.need(set(here) >= set(left) - gone and len({r["when"][p] for p in here}) <= 1, "teams", f"{who} 판에서 이긴 사람 모두가 한 바퀴에 승리를 못 받았습니다")
    lo, hi = LEVELS[d["computer"]["level"]] if fight else (0, 1)
    slack = .5 / math.sqrt(len(team)) * .7
    n_team = len(d["teams"])
    if n_team > 2:                                                             # 팀이 많으면 고르게 겨뤄도 이기는 몫이 준다
        lo, hi = lo * 2 / n_team, min(1, hi * 2.4 / n_team)
    if fight and "level" not in allow:
        bad.need(lo - slack <= wins <= hi + slack, "computer", f"난이도는 {d['computer']['level']} 인데 사람 팀이 {wins:.0%} 이깁니다 ({lo:.0%}~{hi:.0%}). smart, delay, extra, gather 를 고치세요")
    a, b = d["minutes"]
    if "length" not in allow:
        bad.need(a * .75 <= mid <= b * 1.2, "minutes", f"가운데 판이 {mid:.0f}분입니다. {a}~{b}분을 바라면 건물 체력, 물량, 점수를 고치세요")
    dull = [r for k, r in rows if k == "하나만"]
    if dull and all(r["winner"] == 0 for r in dull) and wins < .6:
        look.append("늘 같은 비콘만 골라도 이깁니다. 부대 표를 다시 보세요")
    return lines, table


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--squads", action="store_true", help="부대끼리 붙인 표")
    ap.add_argument("--fit", metavar="JSON", help="너무 세거나 약한 부대의 수를 맞춰 새 설계로 적는다. 이름에 든 수도 함께 고친다")
    ap.add_argument("--games", type=int, default=0)
    a = ap.parse_args()
    d = load(a.design)
    if a.fit:
        old = json.loads(json.dumps(d["squads"]))
        for q in fit(d):
            for u, n in d["squads"][q]["units"].items():
                was = old[q]["units"][u]
                if was != n:                                                  # '저글링 8' 처럼 이름 뒤에 붙은 수
                    d["squads"][q]["name"] = d["squads"][q]["name"].replace(f"{d['names'][u]} {was}", f"{d['names'][u]} {n}")
            print(f"{q}: {old[q]['name']} → {d['squads'][q]['name']}")
        with open(a.fit, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    if a.squads:
        for t, pool in enumerate(tiers(d), 1):
            got = matrix(d, pool)
            print(f"== {t}단계 (행이 열을 이기면 .5 넘음)")
            wide = max(len(q) for q in pool) + 1
            print(" " * wide + " ".join(f"{i:>3}" for i in range(1, len(pool) + 1)))
            for i, q in enumerate(pool, 1):
                print(f"{q:<{wide}}" + " ".join(f"{int(got[q, f] * 100):>3}" for f in pool) + f"  {i} {statistics.mean(got[q, f] > .5 for f in pool if f != q):.0%} {d['squads'][q]['name']}")
    if a.games:
        import recipe
        maze, lobby = recipe.sketch(d)
        bad, look = Bad(), []
        lines, _ = judge(d, maze, lobby, bad, look, a.games)
        print("\n".join(lines + ["볼 것: " + x for x in look] + ([bad.tell()] if bad else [])))


if __name__ == "__main__":
    main()
