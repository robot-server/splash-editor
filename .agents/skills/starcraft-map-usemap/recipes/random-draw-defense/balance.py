#!/usr/bin/env python3
"""설계를 끝까지 깰 수 있는지, 너무 쉽지 않은지, 고를 것마다 쓸모가 있는지 모의로 잰다.

게임을 돌리는 것이 아니라 **셈**이다. 무기 피해·주기·사거리·크기는 설치본의 units.dat·weapons.dat 에서
읽고, 걷는 속도는 SPEED 표를 쓴다(units.dat 는 걷는 유닛의 속도를 애니메이션에 맡겨 1 로 적는다).
길과 서는 자리는 실제로 그린 맵에서 잰 것을 쓴다. 유닛끼리 밀리는 것, 고개 돌리는 시간, 사람이 자리를
옮기는 시간은 넣지 않아서 화력에 효율(eff)을 곱해 깎는다. 스팀팩과 범위 피해도 셈에 없다.

    python3 balance.py --design 설계.json           # recipe.py 가 거르는 기준 그대로
    python3 balance.py --design 설계.json --table   # 라운드별 표까지
"""
from __future__ import annotations

import argparse
import collections
import copy
import math
import os
import random
import statistics
import tempfile

import _design
import _terrain

FPS = 1000 / 42                        # Fastest
TIMER = 0.672 * FPS                    # Countdown 1단위의 프레임
CYCLE = 2                              # 하이퍼 트리거 한 바퀴
STEP = 6                               # 모의 한 걸음 (프레임)
TRAVEL = 14 * FPS                      # 보스에게 보내고 부르는 데 쓰는 시간
RADII = 12                             # 사거리는 가장자리끼리 잰다. 작게 잡는다

# 픽셀/프레임. 표에 없는 걷는 유닛은 4.0 으로 둔다.
SPEED = {
    "Terran SCV": 4.92, "Zerg Drone": 4.92, "Protoss Probe": 4.92, "Zerg Zergling": 5.49,
    "Devouring One (Zergling)": 5.49, "Terran Firebat": 4.0, "Protoss Zealot": 4.0, "Zerg Ultralisk": 5.12,
    "Torrasque (Ultralisk)": 5.12, "Protoss High Templar": 3.2, "Zerg Defiler": 4.0, "Protoss Archon": 4.92,
    "Protoss Dragoon": 5.24, "Terran Marine": 4.0, "Zerg Hydralisk": 3.66, "Protoss Reaver": 1.78,
    "Warbringer (Reaver)": 1.78, "Terran Goliath": 4.57, "Zerg Lurker": 5.82, "Protoss Dark Archon": 4.92,
}
POLICIES = {
    "think": "다음 적을 보고 고름", "auto": "뽑고, 되는 조합은 무조건", "nomerge": "조합 안 함",
    "pickone": "한 종류만 고름", "oneline": "한 가지 피해만 모음", "noboss": "보스를 안 잡으러 감", "idle": "아무것도 안 함",
}


def speed_of(st):
    return SPEED.get(st["name"], st["speed"] / 256 if st["speed"] > 1 else 4.0)


class Field:
    """설계와 잰 자리에서 모의가 되풀이해 쓰는 표."""

    def __init__(self, d, spots):
        self.d, self.spots = d, spots
        self.guns = {r: d.weapon(r) for r in d.defenders}
        self.lanes = [_terrain.lane_points(d, p) for p in d.humans]
        self.table = {}
        self.lap = _design.path_length(d.zone["path"]) * 32
        self.recipe = {m["result"]: m["needs"] for m in d.merges}
        self.recipes = [(list(m["needs"].items()), m["result"]) for m in d.merges]
        self.extra = [k for k in d.owned() if k not in d.defenders]
        self.miners = set(d.miners())
        self.worths = {}

    def seen(self, p, slot, reach):
        """그 칸에서 사거리 안에 드는 길의 토막."""
        spots = self.spots[p]
        key = p, min(slot, len(spots) - 1), reach
        if key not in self.table:
            s = spots[key[1]]
            self.table[key] = bytes(math.dist(s, q) * 32 <= reach + RADII for q in self.lanes[p])
        return self.table[key]

    def shot(self, role, size, armor):
        g = self.guns[role]
        return max(.5, g["damage"] * _design.DAMAGE_FACTOR.get(g["type"], {}).get(size, 1.0) - armor) * g["hits"]

    def cover(self, role):
        reach = self.guns[role]["range"]
        cells = [self.seen(0, i, reach) for i in range(12)]
        return sum(map(sum, cells)) / len(cells) / len(cells[0])

    def near(self, n):
        """n 라운드부터 세 라운드 동안 역할 하나가 내는 화력 × 길을 덮는 몫."""
        rows, out = self.d.rounds[n - 1:n + 2], {}
        mass = sum(r["count"] * r["hp"] for r in rows)
        for role, g in self.guns.items():
            total = sum(min(self.shot(role, self.d.stats[r["unit"]]["size"], r.get("armor", 0)), r["hp"])
                        * r["count"] * r["hp"] for r in rows)
            out[role] = total / mass / g["cooldown"] * self.cover(role)
        return out

    def worth(self, n):
        """역할 하나가 앞으로 내는 화력 × 길을 덮는 몫. 다음 세 라운드와 그 뒤 열 라운드를 반반으로 본다."""
        if n not in self.worths:
            out = dict.fromkeys(self.extra, 0.0)
            for rows in (self.d.rounds[n - 1:n + 2], self.d.rounds[n - 1:n + 12]):
                mass = sum(r["count"] * r["hp"] for r in rows)
                for role, g in self.guns.items():
                    total = sum(min(self.shot(role, self.d.stats[r["unit"]]["size"], r.get("armor", 0)), r["hp"])
                                * r["count"] * r["hp"] for r in rows)
                    out[role] = out.get(role, 0.0) + total / mass / g["cooldown"] * self.cover(role) / 2
            self.worths[n] = out
        return self.worths[n]


class Player:
    def __init__(self, f, seat, rng, policy, ore, single=None):
        d = f.d
        self.f, self.seat, self.rng, self.policy, self.single = f, seat, rng, policy, single
        # 구역에 있는 것. 고르기 방에서 기다리는 조종 유닛은 spare 로 따로 센다.
        self.have, self.spare, self.mines = collections.Counter(), 0, 0
        self.ore, self.kills, self.paid, self.alive = ore, 0, 0, True
        self.enemies, self.merged, self.picked = [], collections.Counter(), collections.Counter()
        self.spent, self.earned, self.log = 0, ore, []

    # -- 돈 쓰기 --
    def spend(self, n):
        if self.policy == "idle":
            return
        d, cost = self.f.d, self.f.d.draw["cost"]
        shop = min((s for s in d.common["shops"] if s["give"].get("commander")),
                   key=lambda s: s["cost"] / s["give"]["commander"])
        if self.policy == "pickone":
            while True:
                if self.spare:
                    self._pick(self.single)
                elif self.ore >= shop["cost"]:
                    self._buy(shop)
                else:
                    return
        if self.policy in ("auto", "nomerge"):
            picks = [x["role"] for x in d.common["picks"] if x["role"] in d.defenders]
            while True:
                able = [m for m in self.f.recipes if self._able(m)] if self.policy == "auto" else []
                if able:
                    self._merge(self.rng.choice(able))
                elif self.ore >= cost:
                    self._draw()
                elif self.spare:
                    self._pick(self.rng.choice(picks))
                else:
                    return
        self._think(n, cost, shop)

    def _able(self, m):
        return all(self.have[k] >= v for k, v in m[0])

    def _gain(self, role, n=1):
        self.have[role] += n
        if role in self.f.miners:
            self.mines += n * _design.MINES

    def _merge(self, m):
        self.have.subtract(dict(m[0])); self._gain(m[1]); self.merged[m[1]] += 1

    def _draw(self):
        self.ore -= self.f.d.draw["cost"]; self.spent += self.f.d.draw["cost"]
        self._gain(self.rng.choice(self.f.d.draw["slots"]))

    def _pick(self, role):
        self.spare -= 1; self._gain(role); self.picked[role] += 1

    def _buy(self, s):
        self.ore -= s["cost"]; self.spent += s["cost"]
        self._receive(s["give"])

    def _receive(self, give):
        for k, n in give.items():
            if k == "ore":
                self.ore += n; self.earned += n
            elif k == "commander":
                self.spare += n
            else:
                self._gain(k, n)

    def _plan(self, role, left, need, new=False):
        """role 하나를 만드는 데 이미 있는 것은 left 에서 덜고, 모자란 뽑기 거리를 need 에 적는다."""
        if left[role] > 0 and not new:
            left[role] -= 1
            return
        if role not in self.f.recipe:
            need[role] += 1
            return
        for k, v in self.f.recipe[role].items():
            for _ in range(v):
                self._plan(k, left, need)

    def _think(self, n, cost, shop):
        """몇 라운드 앞까지 보고 가장 이득인 조합을 목표로 정해, 모자란 것을 뽑거나 골라서 채운다."""
        f, slots = self.f, self.f.d.draw["slots"]
        w = f.worth(n)
        if self.policy == "oneline":
            w = {k: v if k not in f.guns or f.guns[k]["type"] == self.single else 0.0 for k, v in w.items()}
        picks = {x["role"] for x in f.d.common["picks"]}
        for _ in range(300):
            goals = []
            for role in f.recipe:
                left, need = +self.have, collections.Counter()
                before = sum(w[k] * v for k, v in left.items())
                self._plan(role, left, need, new=True)
                gain = w[role] - before + sum(w[k] * v for k, v in left.items() if v > 0)
                goals.append((gain / (sum(need.values()) + 1), role, need))
            gain, role, need = max(goals, key=lambda g: g[0])
            if not need and gain > 0:
                self._make(role)
                continue
            # 목표에 드는 중간 조합은 재료가 되는 대로 해 둔다. 그편이 당장도 세다.
            step = self._step(role)
            if step:
                self._merge(step)
                continue
            lucky = sum(s in need for s in slots) / len(slots)
            exact = [k for k in need if k in picks]
            if exact and self.spare:
                self._pick(max(exact, key=lambda k: need[k]))
            elif lucky < .3 and exact and self.ore >= shop["cost"]:
                self._buy(shop)
            elif self.spare > 3 and not exact:
                # 뽑기로만 나오는 것을 기다리는 동안 남는 조종 유닛은 지금 가장 센 것으로 바꾼다
                self._pick(max(picks & set(f.guns), key=w.get))
            elif self.ore >= cost:
                self._draw()
            else:
                return

    def _make(self, role):
        """재료가 다 있는 조합을 밑에서부터 한다."""
        for k, v in self.f.recipe[role].items():
            while self.have[k] < v:
                self._make(k)
        self._merge((list(self.f.recipe[role].items()), role))

    def _step(self, role):
        """role 로 가는 길에 지금 바로 되는 조합."""
        for k, v in self.f.recipe[role].items():
            if k in self.f.recipe and self.have[k] < v:
                m = (list(self.f.recipe[k].items()), k)
                if self._able(m):
                    return m
                deeper = self._step(k)
                if deeper:
                    return deeper
        return None

    # -- 한 라운드 --
    def squad(self, n, need, size, armor):
        """보스에게 보낼 유닛. 길에서 덜 아쉬운 것부터, 필요한 화력만큼. 많아도 화력의 7할까지."""
        out = collections.Counter()
        if self.policy in ("noboss", "idle") or need <= 0:
            return out, 0.0
        w, g = self.f.worth(n), self.f.guns
        rate = lambda k: self.f.shot(k, size, armor) / g[k]["cooldown"]
        pool = [k for k in g for _ in range(self.have[k])]
        keep, got = sum(w[k] for k in pool) * .3, 0.0
        left = sum(w[k] for k in pool)
        for k in sorted(pool, key=lambda k: w[k] / rate(k)):
            if got >= need:
                break
            if left - w[k] < keep:      # 가장 센 하나가 화력의 7할을 넘으면 그것은 길에 두고 나머지를 보낸다
                continue
            out[k] += 1; got += rate(k); left -= w[k]
        return out, got

    def round(self, n, start, length, eff, hp, away):
        """적이 도는 한 라운드. 쌓여서 졌으면 False."""
        f, d = self.f, self.f.d
        r, st, rules = d.rounds[n - 1], None, d.rules
        st = d.stats[r["unit"]]
        spd, size, armor = speed_of(st) / 16, st["size"], r.get("armor", 0)
        guns, slot = [], 0
        for role in sorted((k for k in f.guns if self.have[k] > 0), key=lambda k: f.guns[k]["range"]):
            for _ in range(self.have[role] - away[role]):
                g = f.guns[role]
                guns.append([start, f.seen(self.seat, slot, g["range"]), g["cooldown"] / eff, role]); slot += 1
        shots, laps = {}, len(f.lanes[self.seat])
        queue, spawn, now, end = r["count"], start, start, start + length
        peak, empty, foes = len(self.enemies), 0.0, self.enemies
        while now < end:
            while queue and now >= spawn:
                foes.append([hp, now, spd, size, armor])
                queue -= 1; spawn += rules["spawn_gap_cycles"] * CYCLE
            # 쌓이기 시작하면 마인으로 덜어 낸다
            if self.mines and len(foes) >= rules["lane_limit"] * .6:
                self.mines -= 1
                del foes[:rules["mine_kills"]]
            peak = max(peak, len(foes))
            if len(foes) >= rules["lane_limit"]:
                self.alive = False
                break
            if not foes and not queue:
                empty = end - now
                break
            at = [int((now - e[1]) * e[2]) % laps for e in foes]
            dead = False
            for g in guns:
                if g[0] > now:
                    continue
                seen = g[1]
                for i, e in enumerate(foes):
                    if e[0] > 0 and seen[at[i]]:
                        key = g[3], e[3], e[4]
                        if key not in shots:
                            shots[key] = f.shot(*key)
                        e[0] -= shots[key]; g[0] = now + g[2]
                        dead = dead or e[0] <= 0
                        break
            if dead:
                self.kills += sum(e[0] <= 0 for e in foes)
                foes[:] = [e for e in foes if e[0] > 0]
            now += STEP
        while self.paid < len(rules["kill_rewards"]) and self.kills >= rules["kill_rewards"][self.paid]["kills"]:
            self._receive(rules["kill_rewards"][self.paid]["give"])
            self.paid += 1
        self.log.append((peak, len(foes), empty / FPS, +self.have))
        return self.alive


def simulate(f, seed, policy="think", mode=1, eff=.6, players=1, single=None):
    """players 명이 함께 한 판. 보스 체력은 살아 있는 사람 수에 맞춰 줄고, 피해는 합친다."""
    d, rules = f.d, f.d.rules
    level = d.modes[mode]
    rng = random.Random(seed)
    team = [Player(f, i, random.Random(rng.random()), policy, level["ore"], single) for i in range(players)]
    boss, bosses = None, iter(d.bosses)
    coming, now, why = next(bosses, None), 0.0, None
    for p in team:
        p.spend(1)
    for n, r in enumerate(d.rounds, 1):
        length = rules["final_time" if n == len(d.rounds) else "round_time"] * TIMER
        alive = [p for p in team if p.alive]
        if boss and n >= boss["b"]["until"]:
            return result(False, n, "boss", team)
        if coming and n == coming["from"]:
            boss = {"b": coming, "hp": d.boss_hp(coming) * level["hp"] / 100 * len(alive) / d.players}
            coming = next(bosses, None)
        hit = 0.0
        for p in alive:
            p.ore += r["ore"]; p.earned += r["ore"]
            p.spend(n)
            away = collections.Counter()
            if boss:
                st, armor = d.stats[boss["b"]["unit"]], boss["b"].get("armor", 0)
                rounds_left = boss["b"]["until"] - n
                need = boss["hp"] / len(alive) / (rounds_left * (length - TRAVEL)) / eff * 1.25
                away, rate = p.squad(n, need, st["size"], armor)
                hit += rate * eff * (length - TRAVEL)
            p.round(n, now, length, eff, r["hp"] * level["hp"] / 100, away)
        if boss:
            boss["hp"] -= hit
            if boss["hp"] <= 0:
                for p in alive:
                    p.ore += boss["b"]["ore"]; p.earned += boss["b"]["ore"]
                boss = None
        now += length
        if not any(p.alive for p in team):
            return result(False, n, "pile", team)
    return result(True, len(d.rounds), None, team)


def result(won, n, why, team):
    return {"won": won, "round": n, "why": why, "team": team}


# 기준값. 근거는 NOTES.md 의 "검사 기준값" 에 있다.
RUNS = 12
EASY, NORMAL, HARD_MAX = .9, .7, .6     # 쉬움·보통에서 이겨야 하는 몫, 어려움에서 서투르면 넘지 말아야 하는 몫
HARD_MIN = .3                           # 잘하면 어려움도 이만큼은 깬다
DUMB, GAP = .1, .25                     # 한 가지 방법만 되풀이할 때의 천장, 생각한 쪽과의 차이
MERGE_GAIN = 1.25                       # 합친 유닛은 재료를 그냥 세워 둘 때보다 이만큼은 세야 한다
USEFUL, TURNS = .7, 3                   # 유닛마다 한 번은 으뜸의 이만큼은 되어야 하고, 으뜸이 이만큼은 바뀌어야 한다
DAMAGE = {0: "고정형", 1: "폭발형", 2: "진동형", 3: "일반형", 4: "무시형"}
MAX_QUIET = 32                          # 적이 없는 시간 (초, 라운드 평균)
MAX_EMPTY = .5                          # 어느 한 라운드도 이보다 오래 비지 않는다 (라운드 길이의 몫)
MAX_WALL = .6                           # 진 판이 한 라운드에 이보다 몰리면 거기만 벽이다
MAX_STEP, TOP = .45, (.25, .8)          # 새 단계 유닛을 처음 얻기까지의 간격, 맨 위 단계를 얻는 때 (전체 라운드의 몫)


def useful(f, note):
    """같은 단계의 유닛끼리 화력 × 덮는 길을 견준다. 언제나 뒤처지는 유닛과, 늘 같은 유닛이 좋은 단계를 잡는다."""
    d, tiers, bad = f.d, collections.defaultdict(list), []
    level = _design.steps(d)
    for role in f.guns:
        tiers[level[role]].append(role)
    turns = {}
    for tier, roles in sorted(tiers.items()):
        if len(roles) < 2:
            continue
        top, best = dict.fromkeys(roles, 0.0), []
        for n in range(1, len(d.rounds) - 1):
            w = f.near(n)
            lead = max(roles, key=w.get)
            best.append(lead)
            for r in roles:
                top[r] = max(top[r], w[r] / w[lead])
        turns[tier] = sum(a != b for a, b in zip(best, best[1:]))
        for r in roles:
            if top[r] < USEFUL:
                bad.append(f"roles.defenders 의 {r}({d.name(r)}): 가장 잘 맞는 때에도 같은 단계의 으뜸 유닛의 {top[r]:.0%} 밖에 안 됩니다 "
                           f"({USEFUL:.0%} 이상 필요). power 를 {math.ceil(USEFUL / top[r] * 10) / 10:.1f}배쯤 올리세요")
    note["으뜸이 바뀐 횟수"] = turns
    # 조합의 이득. 조종 유닛과 재료는 고르기 한 번 값, 곧 뽑기 유닛 하나의 평균으로 친다.
    rows = [f.near(n) for n in range(1, len(d.rounds) - 1)]
    worth = {r: statistics.mean(w[r] for w in rows) for r in f.guns}
    one = statistics.mean(worth[r] for r in tiers[0]) if tiers.get(0) else 0
    for m in d.merges:
        cost = sum(n * worth.get(k, one) for k, n in m["needs"].items())
        gain = worth[m["result"]] / cost
        if gain < MERGE_GAIN:
            bad.append(f"조합 {m['result']}({d.name(m['result'])}): 재료를 그냥 세워 둘 때의 {gain:.2f}배입니다. 합칠 까닭이 없습니다 "
                       f"({MERGE_GAIN}배 이상 필요). power 를 {math.ceil(MERGE_GAIN / gain * 10) / 10:.1f}배쯤 올리세요")
    if turns and max(turns.values()) < TURNS:
        bad.append("어느 단계에서도 가장 좋은 유닛이 거의 안 바뀝니다. 적 크기를 구간마다 다르게 하거나 "
                   "유닛의 피해 형태를 섞으세요")
    return bad


def judge(d, spots, say=lambda s: None):
    """설계를 모의해 (잘못 목록, 잰 값) 을 돌려준다. 앞에서 걸리면 뒤는 재지 않는다."""
    f, bad, note = Field(d, spots), [], {}
    top, mid = len(d.modes) - 1, (len(d.modes) - 1) // 2 + (len(d.modes) - 1) % 2

    def rate(label, runs=RUNS, **kw):
        rows = [simulate(f, s, **kw) for s in range(runs)]
        won = sum(r["won"] for r in rows) / runs
        fell = collections.Counter((r["round"], r["why"]) for r in rows if not r["won"])
        note[label] = won
        say(f"  {label:34} {won:4.0%}  " + ", ".join(
            f"{n}라운드 {'보스' if w == 'boss' else '쌓임'} {c}" for (n, w), c in sorted(fell.items())))
        return won, rows, fell

    def where(fell):
        n, why = fell.most_common(1)[0][0]
        return (f"{n}라운드의 보스를 기한 안에 못 부숩니다. 그 bosses 의 hp 를 낮추거나 until 을 늘리세요" if why == "boss" else
                f"주로 {n}라운드에서 쌓여 집니다. rounds 의 {', '.join(x['id'] for x in d.rounds[max(0, n - 3):n])} 의 hp 를 "
                "낮추거나 그 앞의 ore 를 늘리세요")

    bad += useful(f, note)
    names = [m["name"] for m in d.modes]
    easy, _, fell = rate(f"혼자, {names[0]}", mode=0, eff=.6)
    if easy < EASY:
        return [*bad, f"가장 쉬운 난이도도 혼자 {easy:.0%} 밖에 못 깹니다 ({EASY:.0%} 이상 필요). {where(fell)}"], note
    normal, rows, fell = rate(f"혼자, {names[mid]}", mode=mid, eff=.6)
    if normal < NORMAL:
        bad.append(f"{names[mid]} 난이도를 혼자 {normal:.0%} 밖에 못 깹니다 ({NORMAL:.0%} 이상 필요). {where(fell)}")
    poor, _, lost = rate(f"혼자, {names[top]}, 서투르게", mode=top, eff=.4)
    if poor > HARD_MAX:
        bad.append(f"서투르게 해도 {names[top]} 난이도를 {poor:.0%} 깹니다 ({HARD_MAX:.0%} 이하여야 함). 질 일이 없습니다. "
                   "뒤쪽 rounds 의 hp 나 bosses 의 hp 를 올리거나 ore 를 줄이세요")
    bad += pace(d, rows, lost, note)
    if bad:
        return bad, note
    hard, _, fell = rate(f"혼자, {names[top]}", mode=top, eff=.8)
    if hard < HARD_MIN:
        bad.append(f"잘해도 {names[top]} 난이도를 {hard:.0%} 밖에 못 깹니다 ({HARD_MIN:.0%} 이상 필요). {where(fell)}")
    if d.players > 1:
        group, _, fell = rate(f"{d.players}명, {names[mid]}", runs=4, mode=mid, eff=.6, players=d.players)
        if group < .75:
            bad.append(f"{d.players}명이 함께 {names[mid]} 난이도를 {group:.0%} 밖에 못 깹니다. {where(fell)}")
    rate(f"되는 조합은 무조건, {names[mid]}", policy="auto", mode=mid, eff=.6)   # 참고로만 잰다
    for kind in sorted({g["type"] for g in f.guns.values()}):
        won, _, _ = rate(f"{POLICIES['oneline']} ({DAMAGE[kind]}), {names[top]}", runs=6,
                         policy="oneline", single=kind, mode=top, eff=.6)
        if won > normal - GAP:
            bad.append(f"{DAMAGE[kind]} 유닛({', '.join(k for k, g in f.guns.items() if g['type'] == kind)})만 모아도 {names[top]} 난이도를 {won:.0%} 깹니다. 적 크기를 보고 고를 까닭이 없습니다. "
                       "적 크기를 구간마다 확 바꾸거나 그 유닛들의 power 를 낮추세요")
    singles = [x["role"] for x in d.common["picks"] if x["role"] in d.defenders]
    for policy, single in [("nomerge", None), ("noboss", None), ("idle", None), *(("pickone", s) for s in singles)]:
        won, _, _ = rate(POLICIES[policy] + (f" ({d.name(single)})" if single else "") + f", {names[0]}",
                         runs=1 if policy == "idle" else 3, policy=policy, single=single, mode=0, eff=.8)
        if won > DUMB:
            bad.append(f"'{POLICIES[policy]}' 만으로 {names[0]} 난이도를 {won:.0%} 깹니다. 한 가지만 되풀이해서는 못 이겨야 합니다. "
                       "뒤쪽 rounds 의 hp 를 올리거나 조합 유닛의 power 를 더 벌리세요")
    # 고를 것마다 쓸모가 있는가
    made = sum((p.merged for r in rows for p in r["team"]), collections.Counter())
    note["조합 횟수"] = dict(made)
    never = [m["result"] for m in d.merges if not made[m["result"]]]
    if never:
        bad.append(f"아무도 안 만드는 조합: {', '.join(d.name(r) for r in never)}. power 를 올리거나 재료를 줄이거나, "
                   "그 유닛이 잘 듣는 크기의 적을 넣으세요")
    quiet = [x[2] for r in rows for p in r["team"] for x in p.log]
    note["적 없는 시간"] = statistics.mean(quiet)
    if note["적 없는 시간"] > MAX_QUIET:
        bad.append(f"라운드마다 적이 없는 시간이 평균 {note['적 없는 시간']:.0f}초입니다 ({MAX_QUIET}초 이하). "
                   "round_time 을 줄이거나 spawn_gap_cycles·count 를 늘리세요")
    note["rows"] = rows
    return bad, note


def pace(d, rows, lost, note):
    """한 판 안의 고르기. 어디는 오래 막히고 어디는 휙 지나가지 않는가. rows 는 보통으로 깬 판, lost 는 서투르게 진 판."""
    bad, total, level = [], len(d.rounds), _design.steps(d)
    logs = [p.log for r in rows for p in r["team"]]
    quiet = [statistics.mean(l[i][2] for l in logs if i < len(l)) for i in range(max(map(len, logs)))]
    clock = [d.rules["final_time" if i == total - 1 else "round_time"] * .672 for i in range(total)]
    dull = [d.rounds[i]["id"] for i, q in enumerate(quiet) if q > clock[i] * MAX_EMPTY]
    if dull:
        bad.append(f"rounds 의 {', '.join(dull)} 는 절반 넘게 적이 없습니다. 휙 지나가니 hp 나 count 를 올리세요")
    # 단계마다 처음 얻는 라운드의 가운데값. 못 얻은 판은 맨 끝으로 친다.
    first = [statistics.median(next((i + 1 for i, x in enumerate(l) if any(n > 0 and level[k] >= t for k, n in x[3].items())),
                                    total + 1) for l in logs) for t in range(1, _design.depth(d) + 1)]
    note["단계를 처음 얻는 라운드"] = first
    for t, (a, b) in enumerate(zip([0, *first], first), 1):
        if b - a > total * MAX_STEP:
            bad.append(f"{t}단계 조합을 {b:.0f}라운드에야 얻습니다. 앞 단계에서 {b - a:.0f}라운드나 막힙니다. merges 에서 {t}단계의 "
                       "재료를 줄이거나 그 앞 rounds 의 ore 를 늘리세요")
    if first and not total * TOP[0] <= first[-1] <= total * TOP[1]:
        early = first[-1] < total * TOP[0]
        bad.append(f"맨 위 단계를 {first[-1]:.0f}라운드에 얻습니다. 전체의 {TOP[0]:.0%}~{TOP[1]:.0%} 사이여야 합니다. merges 의 맨 위 재료를 "
                   + ("늘리거나 앞쪽 ore 를 줄이세요" if early else "줄이거나 ore 를 늘리세요"))
    if sum(lost.values()) >= 5:
        (n, why), most = lost.most_common(1)[0]
        if most / sum(lost.values()) > MAX_WALL:
            bad.append(f"진 판의 {most / sum(lost.values()):.0%} 가 {n}라운드에 몰립니다. 거기만 벽입니다. "
                       + ("그 bosses 의 hp 를 낮추세요" if why == "boss" else f"rounds 의 {d.rounds[n - 1]['id']} 의 hp 를 낮추고 앞뒤에 나누세요"))
    return bad


def table(d, rows):
    """생각하며 한 판들의 라운드별 중앙값."""
    out = [f"  {'':4}{'적':14}{'체력':>8}{'총 체력':>9}{'최대 쌓임':>8}{'남음':>5}{'적 없는 초':>8}  유닛"]
    for i, x in enumerate(d.rounds):
        logs = [r["team"][0].log[i] for r in rows if len(r["team"][0].log) > i]
        if not logs:
            break
        med = lambda k: statistics.median(g[k] for g in logs)
        have = collections.Counter()
        for g in logs:
            have.update(g[3])
        tops = ", ".join(f"{d.name(k)} {n/len(logs):.1f}" for k, n in have.most_common(7))
        out.append(f"  {i+1:<4}{d.name(x['id']):14}{x['hp']:8}{x['hp']*x['count']:9}{med(0):8.0f}{med(1):5.0f}{med(2):8.0f}  {tops}")
    return "\n".join(out)


def suggest(d, spots, runs=5):
    """생각하며 하는 사람이 라운드마다 갖는 유닛으로 직접 돌려 보며 맞는 체력을 찾는다.

    유닛이 한곳에 몰려 있어 화력이 모자라지 않으면 적이 거의 안 쌓이고, 모자라면 금세 무너진다. 그래서
    "화력의 몇 할까지 버티는가" 로 맞춘다. 가장 어려운 난이도에서 처음에는 4할, 마지막에는 7할의
    효율로 딱 한 라운드를 버티는 체력을 찾는다. 그 뒤 온 판을 돌려 보며 라운드 체력을 통째로 조금씩
    올리거나 내려, 가장 어려운 난이도에서 서투르면 거의 지고, 생각하며 해도 열에 두 번쯤은 지게 맞춘다. 권한 값은 출발점이다. judge 로 다시 재고 고친다.
    """
    f, last, length = Field(d, spots), len(d.rounds), d.rules["round_time"] * TIMER
    team = [Player(f, 0, random.Random(s), "think", d.modes[-1]["ore"]) for s in range(runs)]
    for p in team:
        p.spend(1)
    army, hp = collections.defaultdict(list), 40
    for n, r in enumerate(d.rounds, 1):
        r["hp"] = int(hp)
        out = []
        for p in team:
            p.ore += r["ore"] + sum(b["ore"] for b in d.bosses if b["until"] - 1 == n)
            f.worths.clear()
            p.spend(n)
            away = collections.Counter()
            for b in d.bosses:
                if b["from"] <= n < b["until"]:
                    size, armor = d.stats[b["unit"]]["size"], b.get("armor", 0)
                    whole = sum(f.shot(k, size, armor) / g["cooldown"] * p.have[k] for k, g in f.guns.items())
                    away, got = p.squad(n, whole * .3, size, armor)
                    army[b["id"]].append(got)
            out.append(away)

        eff = .4 + .35 * n / last

        def piled(x):
            most = []
            for p, away in zip(team, out):
                q = copy.copy(p)
                q.enemies, q.log, q.have = [], [], p.have.copy()
                q.round(n, 0.0, length, eff, x, away)
                most.append(q.log[-1][0] + len(q.enemies))
            return statistics.mean(most)
        goal, low, high = d.rules["lane_limit"] * .5, 1.0, max(100.0, hp * 6)
        while piled(high) < goal and high < 1e6:
            high *= 2
        for _ in range(9):
            mid = math.sqrt(low * high)
            low, high = (mid, high) if piled(mid) < goal else (low, mid)
        # 느린 적은 사거리 안까지 오는 데만 오래 걸려 체력과 상관없이 쌓인다. 그렇다고 허수아비로 만들지는 않는다.
        hp = max(low, hp * .5)
        r["hp"] = tidy(hp)
        for p, away in zip(team, out):
            p.round(n, 0.0, length, 2.0, r["hp"], away)
            p.enemies, p.alive = [], True
    for b in d.bosses:
        whole = d.players * statistics.quantiles(army[b["id"]], n=4)[0] * .5 * (b["until"] - b["from"]) * (length - TRAVEL) * .7
        g = b.get("guard")
        if g:
            g["hp"] = tidy(whole * .25)
        b["hp"] = tidy(whole * (.75 if g else 1))
    rounds = [r["hp"] for r in d.rounds]
    parts = [x for b in d.bosses for x in (b, b.get("guard")) if x]
    walls, up, down = [x["hp"] for x in parts], 1.0, 1.0      # 라운드 배율, 보스 배율
    top, mid = len(d.modes) - 1, len(d.modes) // 2

    def play(mode, eff):
        rows = [simulate(f, s, mode=mode, eff=eff) for s in range(8)]
        return sum(r["won"] for r in rows) / 8, sum(r["why"] == "boss" for r in rows) / 8
    for _ in range(12):
        f.worths.clear()
        won, boss = play(mid, .6)
        if won < NORMAL + .1:
            if boss >= (1 - won) / 2:
                down *= .85
            else:
                up *= .94
        elif play(top, .4)[0] > .13 or play(top, .6)[0] > .8:
            up *= 1.1
        else:
            break
        for r, hp in zip(d.rounds, rounds):
            r["hp"] = tidy(hp * up)
        for x, hp in zip(parts, walls):
            x["hp"] = tidy(hp * down)
    return d


def tidy(x):
    """앞 두 자리만 남긴 읽기 쉬운 수."""
    k = 10 ** max(0, len(str(int(x))) - 2)
    return max(1, round(x / k) * k)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _design.add_options(ap)
    ap.add_argument("--table", action="store_true", help="라운드별 표를 낸다")
    ap.add_argument("--suggest", action="store_true", help="라운드와 보스의 체력을 권해 설계 파일에 적는다")
    a = ap.parse_args()
    d = _design.load(a)
    with tempfile.TemporaryDirectory() as tmp:
        cli = _terrain.paint(d, os.path.join(tmp, "t.scx"))
        spots, bad, note = _terrain.measure(d, cli)
    print("지형:", {k: v for k, v in note.items()})
    for b in bad:
        print("-", b)
    if a.suggest:
        if bad:
            raise SystemExit("지형부터 고치세요. 덮는 길이 달라지면 체력도 달라집니다")
        suggest(d, spots)
        with open(a.design, "w", encoding="utf-8") as f:
            f.write(_design.dump(d.data))
        print("체력:", [r["hp"] for r in d.rounds], "보스:", [(b["hp"], b.get("guard", {}).get("hp")) for b in d.bosses])
    bad, note = judge(d, spots, print)
    print("적 없는 시간 평균", round(note.get("적 없는 시간", 0)), "초, 조합", note.get("조합 횟수"))
    if a.table and "rows" in note:
        print(table(d, note["rows"]))
    for b in bad:
        print("-", b)


if __name__ == "__main__":
    try:
        main()
    except _design.CliError as e:
        raise SystemExit(f"실패: {e}")
