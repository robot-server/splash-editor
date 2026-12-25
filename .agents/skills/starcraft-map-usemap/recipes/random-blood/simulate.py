#!/usr/bin/env python3
"""규칙의 균형을 숫자로 가늠하는 모의 대전.

    python3 simulate.py                 # 자리·뽑기 운·따라잡기
    python3 simulate.py --plans         # 한 가지 방법만 되풀이할 때와 골라 할 때의 승률
    python3 simulate.py --squads        # 기본 유닛 종류끼리의 힘 비교

게임 엔진이 아니다. 실제 유닛의 피해 유형·덩치·연사·사거리·속도를 쓰지만 길찾기,
유닛끼리의 막힘, 업그레이드, 사람의 조작은 어림이다. 절대값보다 값을 바꿨을 때
어느 쪽으로 움직이는지를 보는 데 쓴다.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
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
PLAZA = 160                   # 광장 로케이션의 반 너비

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
    __slots__ = ("team", "x", "y", "hp", "spec", "cool", "target", "crowd", "goal", "out")

    def __init__(self, team, x, y, spec, goal):
        self.team, self.x, self.y, self.spec, self.goal = team, x, y, spec, goal
        self.hp, self.cool, self.target, self.crowd = spec["hp"], 0.0, None, 0
        self.out = goal == CENTER            # 싸우러 나갔는가


# 한 자리가 되풀이하는 방법.
#   army    0 이면 나오는 대로 내보내고, n 이면 본진에 n 마리 모일 때마다 나간다
#   judge   광장에 있는 적보다 세졌을 때만 나간다
#   draw    영웅을 뽑는다        merge  조합한다
#   keep    조합할 짝이 있을 만한 영웅은 진영에 남긴다
#   mood    시계가 0 이 될 때마다 꽉 채워 나갈지 그냥 보낼지 반반으로 정한다 (컴퓨터)
#   scout   나머지를 모으는 동안 둘은 광장에 보내 미네랄을 번다
#   counter 광장에 많은 적에게 약한 종류면 유닛을 바꾼다
PLANS = {
    "유닛만 보내고 영웅은 안 뽑음": dict(),
    "나오는 대로 보냄": dict(draw=True, merge=True),
    "늘 5마리 모아서 나감": dict(army=5, draw=True, merge=True),
    "늘 꽉 채워서 나감": dict(army=99, draw=True, merge=True),
    "늘 꽉 채우고 조합은 안 함": dict(army=99, draw=True),
    "둘은 벌고 나머지는 때를 봄": dict(judge=True, draw=True, merge=True, scout=True),
    "때를 보되 짝 없는 영웅은 남김": dict(judge=True, draw=True, merge=True, scout=True, keep=True),
    "때를 보고 유닛도 상대에 맞춰 바꿈": dict(judge=True, draw=True, merge=True, scout=True, counter=True),
}
BASIC = dict(mood=True, draw=True, merge=True)      # 컴퓨터가 하는 방법


def specs(units: dict) -> dict:
    """역할마다 모의에 쓸 값. 표에 없는 유닛은 어림할 수 없으므로 알린다."""
    out = {}
    for part in ("squads", "heroes"):
        for role, u in units[part].items():
            if u["unit"] not in KINDS:
                raise SystemExit(f"{u['unit']} 의 움직임 값이 simulate.py 의 KINDS 에 없습니다.")
            kind, size, cool, reach, speed, hits, splash = KINDS[u["unit"]]
            out[role] = dict(u, role=role, power=u["damage"] * hits / cool, kind=kind, size=size, cool=cool / FRAMES,
                             reach=reach + 24.0, speed=speed * FRAMES, hits=hits, splash=splash,
                             hero=part == "heroes", melee=reach < 60)
    kind, _, cool, reach, *_ = KINDS["Zerg Sunken Colony"]
    out["tower"] = {"damage": units["tower"]["damage"], "kind": kind, "cool": cool / FRAMES,
                    "reach": reach + 24.0, "speed": 0.0, "hits": 1, "splash": 0, "hero": False,
                    "melee": False, "hp": 1e9, "armor": 0, "size": 3, "role": "tower"}
    out["merges"] = units["merges"]
    return out


class Game:
    def __init__(self, rules, spec, seed, plans=None, force=None, computers=(), limit=2400):
        self.r, self.s, self.rng = rules, spec, random.Random(seed)
        self.computers = set(computers)      # 컴퓨터가 채운 자리
        self.plan = [{**{"army": 0, "judge": False, "draw": False, "merge": False, "keep": False,
                         "counter": False, "scout": False, "mood": False}, **(plans or {}).get(p, BASIC)} for p in range(4)]
        self.force, self.limit = force or {}, limit
        self.squads = [k for k, v in spec.items()
                       if k not in ("tower", "merges") and not v["hero"]]
        self.price = {s["do"]: s["price"] for s in rules["shop"]}
        self.tiers = [[k for k, v in spec.items() if k != "merges" and v["hero"]
                       and v["tier"] == t + 1 and v.get("draw", True)]
                      for t in range(len(rules["draw"]["weights"]))]
        self.units, self.towers = [], []
        self.kills, self.gold = [0] * 4, [rules["gold"]["start"]] * 4
        self.dry, self.steps, self.clock = [0] * 4, [0] * 4, [0.0] * 4
        self.type = [None] * 4
        self.draws = [[] for _ in range(4)]
        self.rolls = [[] for _ in range(4)]
        self.merged, self.half, self.wait = [0] * 4, None, [False] * 4
        for t, (x, y) in enumerate(CAMPS):
            sx, sy = (1 if x < 1536 else -1), (1 if y < 1536 else -1)
            for dx, dy in ((256, -32), (-32, 256)):
                self.towers.append(Unit(t, x + sx * dx, y + sy * dy, spec["tower"], None))

    def spawn(self, team, role):
        x, y = CAMPS[team]
        near = 1 if x < 1536 else -1, 1 if y < 1536 else -1
        plan, home = self.plan[team], (x + near[0] * 200, y + near[1] * 200)
        spec = self.s[role]
        stay = self.wait[team] or plan["army"] or plan["judge"] or (plan["keep"] and self.partner(role))
        self.units.append(Unit(team, x + self.rng.uniform(-60, 60), y + self.rng.uniform(-60, 60),
                               spec, home if stay else CENTER))

    def partner(self, role):
        return any(role in m["from"] for m in self.s["merges"])

    def draw(self, team):
        weights = self.r["draw"]["weights"]
        tier = self.rng.choices(range(len(weights)), weights)[0]
        if tier == 0 and self.dry[team] >= self.r["draw"]["pity_after"]:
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
        for m in self.s["merges"]:
            if all(len(have[k]) >= n for k, n in m["from"].items()):
                gone = {id(u) for k, n in m["from"].items() for u in have[k][:n]}
                self.units = [u for u in self.units if id(u) not in gone]
                self.merged[team] += 1
                self.spawn(team, m["to"])
                return

    def lead(self, team):
        """모아 둔 유닛을 언제 내보낼지, 유닛 종류를 바꿀지 정한다."""
        plan = self.plan[team]
        mine = [u for u in self.units if u.team == team and not u.out]
        power = lambda group: sum(u.hp * u.spec["power"] for u in group) ** .5
        kept = [u for u in mine if plan["keep"] and u.spec["hero"] and self.partner(u.spec["role"])]
        # 짝을 기다리는 영웅도 둘이 넘으면 함께 나간다
        ready = mine if len(kept) > 2 else [u for u in mine if u not in kept]
        foes = [u for u in self.units if u.team != team
                and abs(u.x - 1536) < 420 and abs(u.y - 1536) < 420]
        if plan["judge"]:
            # 셋이 서로 싸워 약해졌을 때를 노린다
            go = len(ready) >= 4 and power(ready) > power(foes) \
                or len(mine) >= self.r["squad"]["camp_cap"]
        elif plan["mood"]:
            go = not self.wait[team] or len(mine) >= self.r["squad"]["camp_cap"]
        else:
            go = len(mine) >= min(plan["army"], self.r["squad"]["camp_cap"])
        if go:
            for u in ready:
                u.goal, u.out = CENTER, True
        elif plan["scout"] and sum(u.team == team and u.out for u in self.units) < 2:
            for u in [u for u in ready if not u.spec["hero"]][:2]:
                u.goal, u.out = CENTER, True
        if plan["counter"] and foes and self.gold[team] >= self.price["reroll"] + self.price["draw"]:
            kind, small = self.s[self.type[team]]["kind"], sum(u.spec["size"] == 1 for u in foes)
            if kind == 1 and small * 3 > len(foes) * 2 or kind == 2 and small * 3 < len(foes):
                self.gold[team] -= self.price["reroll"]
                self.roll(team)

    def roll(self, team):
        self.type[team] = self.force.get(team) or self.rng.choice(
            [k for k in self.squads if k != self.type[team]])
        self.rolls[team].append(self.type[team])

    def hurt(self, by, foe, share=1.0):
        a, b = by.spec, foe.spec
        foe.hp -= max(0.5, a["damage"] - b["armor"]) * FACTOR[a["kind"]][b["size"]] * a["hits"] * share
        if foe.hp <= 0 and foe.crowd >= 0:
            foe.crowd = -1
            self.kills[by.team] += 1
            if b["hero"]:
                back = self.r["refund"]
                self.gold[foe.team] += back[min(b["tier"], len(back)) - 1]

    def run(self):
        r, t = self.r, 0.0
        wave = r["wave_clock"] * CLOCK
        next_wave, tick = 0.0, 0
        goal = r["goal_kills"]
        plaza = max(1, round(r["plaza"]["cycles"] * CYCLE / STEP))
        while t < self.limit:
            if t >= next_wave:
                next_wave += wave
                for p in range(4):
                    self.roll(p)
                    self.wait[p] = self.plan[p]["mood"] and self.rng.random() < .5
                    if t:
                        pay = r["computer" if p in self.computers else "gold"]["wave"]
                        self.gold[p] += pay + r["catch_up"]["gold"][self.behind(p)]
            size = collections.Counter(u.team for u in self.units)
            home = collections.Counter(u.team for u in self.units if not u.out)
            for p in range(4):
                bonus = r["catch_up"]["speed"][self.behind(p)]
                self.clock[p] += STEP / CYCLE * (2 + bonus) / 2
                if self.clock[p] >= r["squad"]["cycles"] and size[p] < r["squad"]["cap"] \
                        and home[p] < r["squad"]["camp_cap"]:
                    self.clock[p] = 0
                    for _ in range(r["squad"]["size"]):
                        self.spawn(p, self.type[p])
                if tick % plaza == 0 and any(
                        u.team == p and abs(u.x - 1536) < PLAZA and abs(u.y - 1536) < PLAZA
                        for u in self.units):
                    self.gold[p] += r["plaza"]["pay"]
                got = self.kills[p] // r["gold"]["kill_step"]
                self.gold[p] += (got - self.steps[p]) * r["gold"]["per_step"]
                self.steps[p] = got
                if self.plan[p]["draw"] and self.gold[p] >= self.price["draw"]:
                    self.gold[p] -= self.price["draw"]
                    self.draw(p)
                if tick % 4 == 0:
                    if self.plan[p]["merge"]:
                        self.merge(p)
                    if self.plan[p]["army"] or self.plan[p]["judge"] or self.plan[p]["keep"] \
                            or self.plan[p]["mood"]:
                        self.lead(p)
            self.move(tick)
            t, tick = t + STEP, tick + 1
            if self.half is None and max(self.kills) * 2 >= goal:
                self.half = list(self.kills)
            if max(self.kills) >= goal:
                break
        best = max(range(4), key=lambda p: (self.kills[p], self.rng.random()))
        value = (1, 3, 9, 27)
        return {"win": best, "time": t, "kills": self.kills, "half": self.half,
                "draws": [len(d) for d in self.draws], "merged": self.merged,
                "luck": [statistics.fmean(value[x] for x in d) if d else 0 for d in self.draws],
                "rolls": self.rolls}

    def move(self, tick):
        units = self.units
        teams = [[u for u in units if u.team == p] for p in range(4)]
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


def play(rules, units, games, start=0, **kw):
    spec = specs(units)
    return [Game(rules, spec, start + i, **kw).run() for i in range(games)]


def squad_power(rules, units, games):
    """한 사람만 한 종류로 고정하고 나머지는 무작위일 때, 킬 / 상대 평균 킬."""
    out, plain = {}, {p: {} for p in range(4)}
    for role in units["squads"]:
        got = play(rules, units, games, force={0: role}, plans=plain)
        out[role] = statistics.fmean(g["kills"][0] for g in got) / statistics.fmean(
            k for g in got for k in g["kills"][1:])
    return out


def pct(hit, of):
    return f"{100 * hit / max(1, of):.0f}%"


def report(rules, units, games):
    got = play(rules, units, games)
    n = len(got)
    times = sorted(g["time"] / 60 for g in got)
    print(f"{n}판  목표 {rules['goal_kills']}킬")
    print(f"걸린 시간(분)  중앙 {times[n // 2]:.1f}  10~90% {times[n // 10]:.1f}~{times[-n // 10]:.1f}")
    print("자리별 승률   ", "  ".join(f"P{p + 1} {pct(sum(g['win'] == p for g in got), n)}"
                                   for p in range(4)))
    for label, key in (("영웅 뽑기 운 순위별 승률", "luck"), ("절반 때 순위별 승률", "half")):
        rank = [0] * 4
        for g in got:
            rank[sorted(range(4), key=lambda p: -g[key][p]).index(g["win"])] += 1
        print(label, " ", "  ".join(f"{i + 1}위 {pct(v, n)}" for i, v in enumerate(rank)))
    last = statistics.fmean(min(g["kills"]) / max(g["kills"]) for g in got)
    print(f"꼴찌 킬 / 1등 킬  평균 {last:.2f}")
    print(f"한 사람이 뽑는 영웅  평균 {statistics.fmean(d for g in got for d in g['draws']):.1f}"
          f"   조합  평균 {statistics.fmean(m for g in got for m in g['merged']):.1f}")
    return got


def plans(rules, units, games, only=None):
    """P1 만 방법을 바꾸고 나머지 셋은 컴퓨터일 때의 승률."""
    for name, plan in PLANS.items():
        if only and name not in only:
            continue
        got = play(rules, units, games, start=10 ** 6, plans={0: plan}, computers=(1, 2, 3))
        print(f"{pct(sum(g['win'] == 0 for g in got), games):>4}  {name}"
              f"  (조합 {statistics.fmean(g['merged'][0] for g in got):.1f}번)", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--games", type=int, default=100)
    ap.add_argument("--squads", action="store_true", help="기본 유닛 종류끼리의 힘을 견준다")
    ap.add_argument("--plans", action="store_true", help="방법마다의 승률을 견준다")
    args = ap.parse_args()
    rules, units = load("rules.json"), load("units.json")
    if args.squads:
        for role, power in squad_power(rules, units, args.games).items():
            print(f"{role}  {units['squads'][role]['unit']:<18} {power:.2f}")
    elif args.plans:
        plans(rules, units, args.games)
    else:
        report(rules, units, args.games)


if __name__ == "__main__":
    main()
