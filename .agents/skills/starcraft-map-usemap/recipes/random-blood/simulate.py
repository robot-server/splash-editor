#!/usr/bin/env python3
"""규칙의 균형을 숫자로 가늠하는 모의 대전.

    python3 simulate.py                 # 자리·뽑기 운·따라잡기
    python3 simulate.py --games 400
    python3 simulate.py --squads        # 대열 종류끼리의 힘 비교

게임 엔진이 아니다. 실제 유닛의 피해 유형·덩치·연사·사거리·속도를 쓰지만 길찾기,
유닛끼리의 막힘, 업그레이드, 사람의 조작은 어림이다. 절대값보다 값을 바꿨을 때
어느 쪽으로 움직이는지를 보는 데 쓴다.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import multiprocessing
import os
import random
import statistics

HERE = os.path.dirname(os.path.realpath(__file__))
STEP = 0.5                    # 초
FRAMES = 23.81                # Fastest 의 1초
CYCLE = 2 / FRAMES            # 하이퍼 트리거가 있을 때 트리거 한 바퀴
CLOCK = 0.672                 # Countdown Timer 1 의 실제 초
SIGHT = 256.0
CROWD = 5                     # 한 유닛을 한꺼번에 때릴 수 있는 근접 유닛 수
CAMPS = [(608, 608), (2464, 608), (2464, 2464), (608, 2464)]
CENTER = (1536, 1536)

# 유닛: 피해 유형(1 폭발, 2 진동, 3 일반), 덩치(1 소, 2 중, 3 대), 연사(프레임), 사거리,
# 속도(프레임당 픽셀), 한 번에 때리는 횟수, 곁에 있는 유닛에게 번지는 수
KINDS = {
    "Protoss Zealot": (3, 1, 22, 15, 4.0, 2, 0),
    "Zerg Zergling": (3, 1, 8, 15, 5.5, 1, 0),
    "Terran Marine": (3, 1, 15, 128, 4.0, 1, 0),
    "Zerg Hydralisk": (1, 2, 15, 128, 3.7, 1, 0),
    "Terran Firebat": (2, 1, 22, 32, 4.0, 2, 2),
    "Terran Vulture": (2, 2, 30, 160, 6.4, 1, 0),
    "Devouring One (Zergling)": (3, 1, 8, 15, 8.0, 1, 0),
    "Jim Raynor (Marine)": (3, 1, 15, 160, 4.0, 1, 0),
    "Gui Montag (Firebat)": (2, 1, 22, 32, 4.0, 2, 2),
    "Fenix (Zealot)": (3, 1, 22, 15, 6.0, 2, 0),
    "Hunter Killer (Hydralisk)": (1, 2, 15, 160, 5.5, 1, 0),
    "Protoss Archon": (3, 3, 20, 64, 4.9, 1, 3),
    "Torrasque (Ultralisk)": (3, 3, 15, 25, 7.6, 1, 0),
    "Fenix (Dragoon)": (1, 3, 22, 192, 5.0, 1, 0),
    "Tassadar/Zeratul (Archon)": (3, 3, 20, 64, 4.9, 1, 3),
    "Zerg Sunken Colony": (1, 3, 32, 224, 0.0, 1, 0),
}
FACTOR = {1: (0, .5, .75, 1.0), 2: (0, 1.0, .5, .25), 3: (0, 1.0, 1.0, 1.0)}


class Unit:
    __slots__ = ("team", "x", "y", "hp", "spec", "cool", "target", "crowd", "goal")

    def __init__(self, team, x, y, spec, goal):
        self.team, self.x, self.y, self.spec, self.goal = team, x, y, spec, goal
        self.hp, self.cool, self.target, self.crowd = spec["hp"], 0.0, None, 0


def specs(units: dict) -> dict:
    """역할마다 모의에 쓸 값. 표에 없는 유닛은 어림할 수 없으므로 알린다."""
    out = {}
    for part in ("squads", "heroes"):
        for role, u in units[part].items():
            if u["unit"] not in KINDS:
                raise SystemExit(f"{u['unit']} 의 움직임 값이 simulate.py 의 KINDS 에 없습니다.")
            kind, size, cool, reach, speed, hits, splash = KINDS[u["unit"]]
            out[role] = dict(u, role=role, kind=kind, size=size, cool=cool / FRAMES,
                             reach=reach + 24.0, speed=speed * FRAMES, hits=hits, splash=splash,
                             hero=part == "heroes", melee=reach < 60)
    kind, _, cool, reach, *_ = KINDS["Zerg Sunken Colony"]
    out["tower"] = {"damage": units["tower"]["damage"], "kind": kind, "cool": cool / FRAMES,
                    "reach": reach + 24.0, "speed": 0.0, "hits": 1, "splash": 0, "hero": False,
                    "melee": False, "hp": 1e9, "armor": 0, "size": 3, "role": "tower"}
    return out


class Game:
    def __init__(self, rules, spec, seed, gather=(), force=None, heroes=True, computers=(),
                 limit=2400):
        self.r, self.s, self.rng = rules, spec, random.Random(seed)
        self.computers = set(computers)      # 컴퓨터가 채운 자리
        self.gather, self.force, self.heroes, self.limit = set(gather), force or {}, heroes, limit
        self.squads = [k for k, v in spec.items() if not v["hero"] and k != "tower"]
        names = [k for k, v in spec.items() if v["hero"]]
        self.tiers = [names[0:3], names[3:6], names[6:9]]
        self.units, self.towers = [], []
        self.kills, self.gold = [0] * 4, [rules["gold"]["start"]] * 4
        self.dry, self.steps, self.clock = [0] * 4, [0] * 4, [0.0] * 4
        self.type = [None] * 4
        self.draws = [[] for _ in range(4)]
        self.rolls = [[] for _ in range(4)]
        self.merged, self.half = [0] * 4, None
        for t, (x, y) in enumerate(CAMPS):
            sx, sy = (1 if x < 1536 else -1), (1 if y < 1536 else -1)
            for dx, dy in ((256, -32), (-32, 256)):
                self.towers.append(Unit(t, x + sx * dx, y + sy * dy, spec["tower"], None))

    def spawn(self, team, role):
        x, y = CAMPS[team]
        near = 1 if x < 1536 else -1, 1 if y < 1536 else -1
        goal = CENTER
        if team in self.gather:       # 앞마당에 모았다가 한꺼번에 나간다
            goal = (x + near[0] * 300, y + near[1] * 300)
        self.units.append(Unit(team, x + self.rng.uniform(-60, 60), y + self.rng.uniform(-60, 60),
                               self.s[role], goal))

    def draw(self, team):
        r = self.rng.randrange(16)
        tier = 2 if r == 0 else 1 if r < 4 else 0
        if tier == 0 and self.dry[team] >= self.r["pity_after"]:
            tier = 1
        self.dry[team] = self.dry[team] + 1 if tier == 0 else 0
        self.draws[team].append(tier)
        self.spawn(team, self.rng.choice(self.tiers[tier]))

    def behind(self, team):
        """선두보다 뒤처진 정도. 0 이면 도움이 없고 2 가 끝이다."""
        if team in self.computers and not self.r["computer"]["catch_up"]:
            return 0
        step, gap = self.r["gold"]["kill_step"], self.r["catch_up"]["gap"]
        return min(2, (max(self.kills) // step - self.kills[team] // step) // gap)

    def merge(self, team):
        have = collections.defaultdict(list)
        for u in self.units:
            if u.team == team and u.spec["hero"]:
                have[u.spec["role"]].append(u)
        for tier in (0, 1):
            for line, role in enumerate(self.tiers[tier]):
                group = have[role]
                if len(group) >= self.r["merge"]:
                    gone = set(map(id, group[:self.r["merge"]]))
                    self.units = [u for u in self.units if id(u) not in gone]
                    self.merged[team] += 1
                    self.spawn(team, self.tiers[tier + 1][line])
                    return

    def hurt(self, by, foe, share=1.0):
        a, b = by.spec, foe.spec
        foe.hp -= max(0.5, a["damage"] - b["armor"]) * FACTOR[a["kind"]][b["size"]] * a["hits"] * share
        if foe.hp <= 0 and foe.crowd >= 0:
            foe.crowd = -1
            self.kills[by.team] += 1
            if b["hero"]:
                tier = next(i for i, t in enumerate(self.tiers) if b["role"] in t)
                self.gold[foe.team] += self.r["refund"][tier]

    def run(self):
        r, t = self.r, 0.0
        wave = r["wave_clock"] * CLOCK
        next_wave, tick = 0.0, 0
        goal = r["goal_kills"]
        while t < self.limit:
            if t >= next_wave:
                next_wave += wave
                for p in range(4):
                    self.type[p] = self.force.get(p) or self.rng.choice(
                        [k for k in self.squads if k != self.type[p]])
                    self.rolls[p].append(self.type[p])
                    if t:
                        pay = r["computer" if p in self.computers else "gold"]["wave"]
                        self.gold[p] += pay + r["catch_up"]["gold"][self.behind(p)]
            size = collections.Counter(u.team for u in self.units)
            for p in range(4):
                bonus = r["catch_up"]["speed"][self.behind(p)]
                self.clock[p] += STEP / CYCLE * (2 + bonus) / 2
                if self.clock[p] >= r["squad"]["cycles"] and size[p] < r["squad"]["cap"]:
                    self.clock[p] = 0
                    for _ in range(r["squad"]["size"]):
                        self.spawn(p, self.type[p])
                got = self.kills[p] // r["gold"]["kill_step"]
                self.gold[p] += (got - self.steps[p]) * r["gold"]["per_step"]
                self.steps[p] = got
                if self.heroes:
                    if self.gold[p] >= r["prices"]["hero"]:
                        self.gold[p] -= r["prices"]["hero"]
                        self.draw(p)
                    if tick % 4 == 0:
                        self.merge(p)
            self.move(tick)
            t, tick = t + STEP, tick + 1
            if self.half is None and max(self.kills) * 2 >= goal:
                self.half = list(self.kills)
            if max(self.kills) >= goal:
                break
        best = max(range(4), key=lambda p: (self.kills[p], self.rng.random()))
        value = (1, 3, 9)
        return {"win": best, "time": t, "kills": self.kills, "half": self.half,
                "draws": [len(d) for d in self.draws], "merged": self.merged,
                "luck": [statistics.fmean(value[x] for x in d) if d else 0 for d in self.draws],
                "rolls": self.rolls}

    def move(self, tick):
        units = self.units
        teams = [[u for u in units if u.team == p] for p in range(4)]
        for p in self.gather:
            if len(teams[p]) >= 12:
                for u in teams[p]:
                    u.goal = CENTER
        foes = [[u for q in range(4) if q != p for u in teams[q]] for p in range(4)]
        for u in units:
            u.crowd = max(u.crowd, 0)
        for i, u in enumerate(units + self.towers):
            spec = u.spec
            foe = u.target
            if foe is None or foe.hp <= 0 or (i + tick) % 4 == 0:
                best, foe = SIGHT * SIGHT, None
                ux, uy = u.x, u.y
                for v in foes[u.team]:
                    dx, dy = v.x - ux, v.y - uy
                    d = dx * dx + dy * dy
                    if d < best and v.hp > 0 and not (spec["melee"] and v.crowd >= CROWD):
                        best, foe = d, v
                u.target = foe
            u.cool -= STEP
            reach = STEP * spec["speed"]
            if foe is None:
                if reach:
                    dx, dy = u.goal[0] - u.x, u.goal[1] - u.y
                    d = math.hypot(dx, dy)
                    if d > 90:
                        u.x += dx / d * min(reach, d)
                        u.y += dy / d * min(reach, d)
                u.cool = max(u.cool, 0.0)
                continue
            dx, dy = foe.x - u.x, foe.y - u.y
            d = math.hypot(dx, dy)
            if d > spec["reach"]:
                go = min(reach, d - spec["reach"] * .9)
                u.x += dx / d * go
                u.y += dy / d * go
                u.cool = max(u.cool, 0.0)
                continue
            if spec["melee"]:
                foe.crowd += 1
            while u.cool <= 0 and foe.hp > 0:
                self.hurt(u, foe)
                left = spec["splash"]
                if left:
                    for v in foes[u.team]:
                        if v is not foe and v.hp > 0 and abs(v.x - foe.x) < 28 and abs(v.y - foe.y) < 28:
                            self.hurt(u, v, .5)
                            left -= 1
                            if not left:
                                break
                u.cool += spec["cool"]
            u.cool = max(u.cool, 0.0) if foe.hp <= 0 else u.cool
        self.units = [u for u in self.units if u.hp > 0]


def load(name):
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def _play(job):
    rules, spec, seed, kw = job
    return Game(rules, spec, seed, **kw).run()


def play(rules, units, games, start=0, **kw):
    spec = specs(units)
    jobs = [(rules, spec, start + i, kw) for i in range(games)]
    with multiprocessing.Pool(max(1, (os.cpu_count() or 2) // 2)) as pool:
        return pool.map(_play, jobs, chunksize=max(1, games // 64))


def squad_power(rules, units, games):
    """한 사람만 한 종류로 고정하고 나머지는 무작위일 때, 킬 / 상대 평균 킬."""
    out = {}
    for role in units["squads"]:
        got = play(rules, units, games, force={0: role}, heroes=False)
        out[role] = statistics.fmean(g["kills"][0] for g in got) / statistics.fmean(
            k for g in got for k in g["kills"][1:])
    return out


def report(rules, units, games):
    got = play(rules, units, games)
    n = len(got)
    pct = lambda hit, of: f"{100 * hit / max(1, of):.0f}%"
    times = sorted(g["time"] / 60 for g in got)
    print(f"{n}판  목표 {rules['goal_kills']}킬")
    print(f"걸린 시간(분)  중앙 {times[n // 2]:.1f}  10~90% {times[n // 10]:.1f}~{times[-n // 10]:.1f}")
    print("자리별 승률   ", "  ".join(f"P{p + 1} {pct(sum(g['win'] == p for g in got), n)}"
                                   for p in range(4)))
    rank = [0] * 4
    for g in got:
        order = sorted(range(4), key=lambda p: -g["luck"][p])
        rank[order.index(g["win"])] += 1
    print("영웅 뽑기 운 순위별 승률  ", "  ".join(f"{i + 1}위 {pct(v, n)}" for i, v in enumerate(rank)))
    place = [0] * 4
    for g in got:
        order = sorted(range(4), key=lambda p: -g["half"][p])
        place[order.index(g["win"])] += 1
    print("절반 때 순위별 승률       ", "  ".join(f"{i + 1}위 {pct(v, n)}" for i, v in enumerate(place)))
    last = statistics.fmean(min(g["kills"]) / max(g["kills"]) for g in got)
    print(f"꼴찌 킬 / 1등 킬  평균 {last:.2f}")
    print(f"한 사람이 뽑는 영웅  평균 {statistics.fmean(d for g in got for d in g['draws']):.1f}"
          f"   합체  평균 {statistics.fmean(m for g in got for m in g['merged']):.1f}")
    return got


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--squads", action="store_true", help="대열 종류끼리의 힘을 견준다")
    args = ap.parse_args()
    rules, units = load("rules.json"), load("units.json")
    if args.squads:
        for role, power in squad_power(rules, units, max(8, args.games // 6)).items():
            print(f"{role}  {units['squads'][role]['unit']:<18} {power:.2f}")
        return
    report(rules, units, args.games)
    print("혼자일 때 이기는 비율 (상대 셋은 컴퓨터)")
    for label, gather in (("뽑고 합치기만 하고 손대지 않음", ()), ("모았다가 한꺼번에 나감", (0,))):
        solo = play(rules, units, args.games, start=10 ** 6, gather=gather, computers=(1, 2, 3))
        print(f"  {label:<18} {100 * sum(g['win'] == 0 for g in solo) / len(solo):.0f}%")


if __name__ == "__main__":
    main()
