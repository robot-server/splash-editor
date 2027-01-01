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
import _options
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
    "pickone": "한 종류만 고름", "uponly": "강화만 함", "oneline": "한 가지 피해만 모음", "noboss": "보스를 안 잡으러 감",
    "idle": "아무것도 안 함",
}


def speed_of(st):
    return SPEED.get(st["name"], st["speed"] / 256 if st["speed"] > 1 else 4.0)


class Field:
    """설계와 잰 자리에서 모의가 되풀이해 쓰는 표."""

    def __init__(self, d, spots):
        self.d, self.spots = d, spots
        self.air = {r: d.weapon(r, True) if d.flying else None for r in d.defenders}
        self.ground = {r: d.weapon(r) for r in d.defenders}
        self.guns = {r: self.ground[r] or self.air[r] for r in d.defenders}
        self.lanes = [_terrain.lane_points(d, p) for p in d.humans]
        # 모퉁이마다 길의 몇 번째 점인가. 적이 첫 모퉁이가 아닌 곳에서 나올 때 쓴다
        path = d.zone["path"]
        sides = [max(1, round(math.dist(a, b) / .5)) for a, b in zip(path, path[1:] + path[:1])]
        self.corner = [sum(sides[:i]) for i in range(len(path))]
        self.table = {}
        self.yields = {_design.main_result(m): _design.outcomes(m) for m in d.merges}
        self.recipe = {x: m["needs"] for m in reversed(d.merges) for x in filter(None, _design.outcomes(m)) if x not in m["needs"]}
        self.recipes = [(list(m["needs"].items()), _design.main_result(m)) for m in d.merges]
        self.extra = [k for k in d.owned() if k not in d.defenders]
        self.shop = min((x for x in d.shops if x["give"].get("commander")), key=lambda x: x["cost"] / x["give"]["commander"], default=None)
        self.picks = {x["role"] for x in d.picks}
        self.miners = set(d.miners())
        self.worths, self.speeds = {}, {}
        # 선택 항목. 켜지 않으면 모두 비어 있다.
        self.ups, self.bonus = _options.upgrades(d), {r: _options.bonus(d, r) for r in d.defenders}
        self.users = {n: _options.users(d, n) for n in self.ups}
        self.missions = _options.missions(d)
        self.price = {k: _options.price(d, k) for k in (*d.owned(), "ore")} if self.missions else {}

    def seen(self, p, slot, reach):
        """그 칸에서 사거리 안에 드는 길의 토막."""
        spots = self.spots[p]
        key = p, min(slot, len(spots) - 1), reach
        if key not in self.table:
            s = spots[key[1]]
            self.table[key] = bytes(math.dist(s, q) * 32 <= reach + RADII for q in self.lanes[p])
        return self.table[key]

    def flies(self, unit):
        return self.d.stats[unit]["flyer"]

    def gun(self, role, unit):
        """그 적에게 쓰는 무기. 못 치면 None."""
        return (self.air if self.flies(unit) else self.ground)[role]

    def shot(self, role, unit, armor, level=0):
        g = self.gun(role, unit)
        if not g:
            return 0.0
        more = self.bonus[role] * level * g["damage"] / self.guns[role]["damage"]
        return max(.5, (g["damage"] + more) * _design.DAMAGE_FACTOR.get(g["type"], {}).get(self.d.stats[unit]["size"], 1.0) - armor) * g["hits"]

    def cover(self, role, unit=None):
        g = self.gun(role, unit) if unit else self.guns[role]
        cells = [self.seen(0, i, g["range"]) for i in range(12)]
        return sum(map(sum, cells)) / len(cells) / len(cells[0])

    def power(self, role, rows):
        """그 라운드들의 적에게 내는 화력 × 길을 덮는 몫."""
        total = mass = 0.0
        for g in (g for r in rows for g in self.d.groups(r)):
            heavy, gun = g["count"] * g["hp"], self.gun(role, g["unit"])
            mass += heavy
            if gun:
                total += min(self.shot(role, g["unit"], g["armor"]), g["hp"]) * heavy / gun["cooldown"] * self.cover(role, g["unit"])
        return total / mass

    def near(self, n):
        """n 라운드부터 세 라운드 동안 역할마다의 값."""
        return {role: self.power(role, self.d.rounds[n - 1:n + 2]) for role in self.guns}

    def worth(self, n):
        """역할 하나의 값. 다음 세 라운드와 그 뒤 열 라운드를 반반으로 본다."""
        if n not in self.worths:
            soon, late = self.d.rounds[n - 1:n + 2], self.d.rounds[n - 1:n + 12]
            self.worths[n] = {**dict.fromkeys(self.extra, 0.0), **{k: (self.power(k, soon) + self.power(k, late)) / 2 for k in self.guns}}
        return self.worths[n]


class Player:
    """ups 는 강화를 하는가, aim 은 미션을 노리고 유닛을 모으는가, pays 는 미션 보상이 나오는가(노리지 않아도 모이면 받는다)."""

    def __init__(self, f, seat, rng, policy, ore, single=None, ups=False, aim=False, pays=False):
        d = f.d
        self.f, self.seat, self.rng, self.policy, self.single = f, seat, rng, policy, single
        # 구역에 있는 것. 고르기 방에서 기다리는 조종 유닛은 spare 로 따로 센다.
        self.have, self.spare, self.mines = collections.Counter(), 0, 0
        self.ore, self.kills, self.paid, self.alive = ore, 0, 0, True
        self.enemies, self.merged, self.picked = [], collections.Counter(), collections.Counter()
        self.spent, self.earned, self.log = 0, ore, []
        self.ups, self.aim = ups and bool(f.ups), aim
        self.level, self.busy, self.now = collections.Counter(), collections.Counter(), 0
        self.left, self.did = {m["id"]: m for m in f.missions} if pays or aim else {}, {}
        self._receive(d.rules["start"])

    # -- 돈 쓰기 --
    def spend(self, n):
        if self.policy == "idle":
            return
        self.now = n
        self._collect()
        d, cost = self.f.d, self.f.d.draw["cost"]
        shop = self.f.shop
        if self.policy == "uponly":
            # 스무 기쯤 뽑아 놓고 그 뒤로는 강화만 한다. 다 올리면 다시 뽑는다
            while True:
                if self.ore >= cost and (self.have.total() < 20 or not self._up_choice(self.f.worth(n))):
                    self._draw()
                elif not self._raise(self._up_choice(self.f.worth(n))):
                    return
        if self.policy == "pickone":
            while True:
                if self.have[self.single] >= 8 and self._raise(self._up_choice(self.f.worth(n))):
                    continue
                if self.spare:
                    self._pick(self.single)
                elif shop and self.ore >= shop["cost"]:
                    self._buy(shop)
                else:
                    return
        if self.policy in ("auto", "nomerge"):
            picks = [x["role"] for x in d.picks if x["role"] in d.defenders]
            while True:
                able = [m for m in self.f.recipes if self._able(m)] if self.policy == "auto" else []
                if able:
                    self._merge(self.rng.choice(able))
                elif self.have.total() >= 12 and self._raise(self._up_choice(self.f.worth(n))):
                    continue
                elif self.ore >= cost:
                    self._draw()
                elif self.spare and picks:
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
        self._collect()

    # -- 선택 항목 --
    def _boost(self, role):
        """강화한 만큼 세진 몫."""
        return 1 + self.f.bonus[role] * self.level[self.f.guns[role]["line"]] / self.f.guns[role]["damage"]

    def _up_choice(self, w):
        """지금 미네랄 1 로 가장 많이 세지는 강화. (이득, 번호, 값). w 는 강화하기 전의 값이다."""
        if not self.ups:
            return None
        length, best = self.f.d.rules["round_time"], None
        for n, x in self.f.ups.items():
            house = _options.LINES[x["line"]][1]
            if self.level[n] >= x["levels"] or self.busy[house] >= (self.now + 1) * length:
                continue                                    # 건물 하나는 한 번에 하나만 올린다
            cost = x["cost"] + x["step"] * self.level[n]
            gain = sum(self.have[r] * w[r] * self.f.bonus[r] / self.f.guns[r]["damage"] for r in self.f.users[n]) / cost
            if gain > 0 and (not best or gain > best[0]):
                best = gain, n, cost
        return best

    def _raise(self, choice):
        """강화 하나를 산다. 돈이 모자라면 False."""
        if not choice or self.ore < choice[2]:
            return False
        _, n, cost = choice
        x, length = self.f.ups[n], self.f.d.rules["round_time"]
        house = _options.LINES[x["line"]][1]
        self.ore -= cost; self.spent += cost
        self.busy[house] = max(self.busy[house], self.now * length) + x["time"]
        self.level[n] += 1
        return True

    def _collect(self):
        """남기는 미션은 모이는 순간 트리거가 보상을 준다. 노리지 않았어도 받는다."""
        for m in list(self.left.values()):
            if m["id"] not in self.left:
                continue                                    # 앞 미션의 보상으로 이미 받았다
            if self.now > m.get("until", self.now):
                del self.left[m["id"]]
            elif not m["take"] and all(self.have[k] >= v for k, v in m["needs"].items()):
                self._reward(m)

    def _reward(self, m):
        del self.left[m["id"]]
        self.did[m["id"]] = self.now
        self._receive(m["give"])

    def _target(self):
        """모을 미션과 모자란 뽑기 거리. 길이 급하지 않을 때, 드는 돈에 견줘 보상이 가장 큰 것."""
        if not self.aim or not self.left or self.log and self.log[-1][1] > self.f.d.rules["lane_limit"] * .3:
            return None
        price, rows = self.f.price, []
        for m in self.left.values():
            left, need = +self.have, collections.Counter()
            for k in sorted(m["needs"], key=price.get):     # 싼 것부터 떼어 둔다. 합칠 재료로 써 버리지 않게
                for _ in range(m["needs"][k]):
                    self._plan(k, left, need)
            worth = sum(price[k] * v for k, v in m["give"].items()) / (1 + sum(price[k] * v for k, v in need.items()))
            if worth > .5:
                rows.append((worth, m["id"], m, need))
        return max(rows, key=lambda x: x[:2])[2:] if rows else None

    def _merge(self, m):
        """합친다. 결과가 랜덤이면 칸에서 하나 나오고, 실패면 재료만 사라진다."""
        self.have.subtract(dict(m[0])); self.merged[m[1]] += 1
        got = self.rng.choice(self.f.yields.get(m[1], [m[1]]))
        if got:
            self._gain(got)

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
            elif k == "commander" and self.f.picks:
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
        plain = w
        picks = f.picks
        for _ in range(300):
            if self.ups:
                w = {k: v * self._boost(k) if k in f.guns else v for k, v in plain.items()}
            aim = self._target()
            if aim:
                if self._hoard(aim, w, picks, cost, shop):
                    continue
                return
            goals = []
            for role in f.yields:
                left, need = +self.have, collections.Counter()
                before = sum(w[k] * v for k, v in left.items())
                self._plan(role, left, need, new=True)
                made = sum(w[x] for x in f.yields[role] if x) / len(f.yields[role])
                gain = made - before + sum(w[k] * v for k, v in left.items() if v > 0)
                goals.append((gain / (sum(need.values()) + 1), role, need, left))
            if not goals:                                   # 조합이 없는 맵. 돈이 되는 대로 뽑고 고른다
                best = max(picks & set(f.guns), key=w.get, default=None)
                if self.spare and best:
                    self._pick(best)
                elif self._raise(self._up_choice(plain)):
                    continue
                elif self.ore >= cost:
                    self._draw()
                else:
                    return
                continue
            gain, role, need, spare = max(goals, key=lambda g: g[0])
            if not need and gain > 0:
                self._make(role)
                continue
            # 목표에 안 쓰는 것만으로 되는 이득인 조합은 바로 한다.
            side = [(sum(w[x] for x in f.yields[k] if x) / len(f.yields[k]) - sum(w[x] * v for x, v in m), m, k)
                    for m, k in f.recipes if all(spare[x] >= v for x, v in m)]
            side = max(side, key=lambda x: x[0], default=(0,))
            if side[0] > 0:
                self._merge(side[1:])
                continue
            # 같은 돈으로 강화가 더 이득이면 강화한다. 모자란 재료는 사는 값으로 친다.
            up = self._up_choice(plain)
            if up and up[0] > gain / (shop["cost"] / shop["give"]["commander"] if shop else cost):
                if self._raise(up):
                    continue
                if not self._step(role):
                    return                                  # 다음 라운드까지 모은다
            # 목표에 드는 중간 조합은 재료가 되는 대로 해 둔다. 그편이 당장도 세다.
            step = self._step(role)
            if step:
                self._merge(step)
                continue
            lucky = sum(s in need for s in slots) / len(slots)
            exact = [k for k in need if k in picks]
            if exact and self.spare:
                self._pick(max(exact, key=lambda k: need[k]))
            elif shop and lucky < .3 and exact and self.ore >= shop["cost"]:
                self._buy(shop)
            elif self.spare > 3 and not exact and picks & set(f.guns):
                # 뽑기로만 나오는 것을 기다리는 동안 남는 조종 유닛은 지금 가장 센 것으로 바꾼다
                self._pick(max(picks & set(f.guns), key=w.get))
            elif self.ore >= cost:
                self._draw()
            else:
                return

    def _hoard(self, aim, w, picks, cost, shop):
        """미션 하나를 채운다. 모으는 동안 다른 조합은 하지 않는다. 더 할 것이 없으면 False."""
        m, need = aim
        if not need:
            for k in sorted(m["needs"], key=self.f.price.get, reverse=True):
                for _ in range(9):
                    if m["id"] in self.left and self.have[k] < m["needs"][k] and k in self.f.recipe:
                        self._make(k)
            if m["id"] not in self.left:
                return True                                 # 남기는 미션은 모이는 순간 끝났다
            # 없애는 미션. 보상으로 뽑을 것보다 아까운 유닛이면 그만둔다
            lost = sum(w[k] * v for k, v in m["needs"].items())
            draw = statistics.mean(w[k] for k in self.f.d.draw["slots"])
            if lost > 2 * draw * sum(self.f.price[k] * v for k, v in m["give"].items()) / cost:
                del self.left[m["id"]]
                return True
            self.have.subtract(m["needs"])
            self._reward(m)
            return True
        exact = [k for k in need if k in picks]
        if exact and self.spare:
            self._pick(max(exact, key=need.get))
        elif shop and exact and sum(k in need for k in self.f.d.draw["slots"]) / len(self.f.d.draw["slots"]) < .3 and self.ore >= shop["cost"]:
            self._buy(shop)
        elif self.ore >= cost:
            self._draw()
        else:
            return False
        return True

    def _make(self, role):
        """재료가 다 있는 조합을 밑에서부터 한다."""
        for k, v in self.f.recipe[role].items():
            for _ in range(v):
                if self.have[k] < v and k in self.f.recipe:
                    self._make(k)
        m = list(self.f.recipe[role].items()), next(k for k, got in self.f.yields.items() if role in got)
        if self._able(m):                                   # 랜덤 조합이 실패했으면 재료가 모자라 못 한다
            self._merge(m)

    def _step(self, role):
        """role 로 가는 길에 지금 바로 되는 조합."""
        for k, v in self.f.recipe[role].items():
            if k in self.f.recipe and self.have[k] < v:
                m = (list(self.f.recipe[k].items()), next(x for x, got in self.f.yields.items() if k in got))
                if self._able(m):
                    return m
                deeper = self._step(k)
                if deeper:
                    return deeper
        return None

    # -- 한 라운드 --
    def squad(self, n, need, boss):
        """보스 건물에 보낼 유닛. 길에서 덜 아쉬운 것부터, 필요한 화력만큼. 많아도 화력의 7할까지."""
        out = collections.Counter()
        if self.policy in ("noboss", "idle") or need <= 0:
            return out, 0.0
        w, g = self.f.worth(n), self.f.ground
        rate = lambda k: self.f.shot(k, boss["unit"], boss.get("armor", 0), self.level[g[k]["line"]]) / g[k]["cooldown"]
        pool = [k for k in g if g[k] for _ in range(self.have[k])]
        keep, got = sum(w[k] for k in pool) * .3, 0.0
        left = sum(w[k] for k in pool)
        for k in sorted(pool, key=lambda k: w[k] / rate(k)):
            if got >= need:
                break
            if left - w[k] < keep:      # 가장 센 하나가 화력의 7할을 넘으면 그것은 길에 두고 나머지를 보낸다
                continue
            out[k] += 1; got += rate(k); left -= w[k]
        return out, got

    def meet(self, unit, hp, armor, born, at=0, boss=None):
        """적 하나가 길에 나온다: [체력, 나온 때, 빠르기, (유닛, 방어), 나온 자리, 나는가, 보스 줄]."""
        f = self.f
        if unit not in f.speeds:
            f.speeds[unit] = speed_of(f.d.stats[unit]) / 16
        self.enemies.append([hp, born, f.speeds[unit], (unit, armor), f.corner[at], f.flies(unit), boss])

    def round(self, n, start, length, eff, away, level):
        """적이 도는 한 라운드. 쌓여서 졌으면 False. level 은 난이도 줄이다."""
        f, d = self.f, self.f.d
        rules, foes = d.rules, self.enemies
        guns, slot = [], 0
        for role in sorted((k for k in f.guns if self.have[k] > 0), key=lambda k: f.guns[k]["range"]):
            for _ in range(self.have[role] - away[role]):
                side = [(f.seen(self.seat, slot, g["range"]), g["cooldown"] / eff) if g else None for g in (f.ground[role], f.air[role])]
                guns.append([start, side, role]); slot += 1
        shots, laps = {}, len(f.lanes[self.seat])
        coming = []
        for g in d.groups(d.rounds[n - 1]):
            times = -(-g["count"] * level.get("count", 100) // (100 * g["burst"]))
            coming += [(start + (g["start"] + i * g["gap"]) * CYCLE, g) for i in range(times)]
        coming.sort(key=lambda x: -x[0])
        now, end = start, start + length
        peak, empty = len(foes), 0.0
        while now < end:
            while coming and now >= coming[-1][0]:
                born, g = coming.pop()
                for _ in range(g["burst"]):
                    self.meet(g["unit"], g["hp"] * level["hp"] / 100, g["armor"], now, g["at"])
            # 쌓이기 시작하면 마인으로 덜어 낸다
            if self.mines and len(foes) >= rules["lane_limit"] * .6:
                self.mines -= 1
                del foes[:rules["mine_kills"]]
            peak = max(peak, len(foes))
            if len(foes) >= rules["lane_limit"]:
                self.alive = False
                break
            if not foes and not coming:
                empty = end - now
                break
            at = [(e[4] + int((now - e[1]) * e[2])) % laps for e in foes]
            dead = False
            for g in guns:
                if g[0] > now:
                    continue
                for i, e in enumerate(foes):
                    side = g[1][e[5]]
                    if side and e[0] > 0 and side[0][at[i]]:
                        key = g[2], *e[3]
                        if key not in shots:
                            shots[key] = f.shot(*key, self.level[f.guns[g[2]]["line"]])
                        e[0] -= shots[key]; g[0] = now + side[1]
                        dead = dead or e[0] <= 0
                        break
            if dead:
                for e in foes:
                    if e[0] <= 0:
                        self.kills += 1
                        if e[6]:                            # 길을 돌던 보스를 잡았다
                            self._receive({"ore": e[6]["ore"]})
                foes[:] = [e for e in foes if e[0] > 0]
            now += STEP
        while self.paid < len(rules["kill_rewards"]) and self.kills >= rules["kill_rewards"][self.paid]["kills"]:
            self._receive(rules["kill_rewards"][self.paid]["give"])
            self.paid += 1
        self.log.append((peak, len(foes), empty / FPS, +self.have))
        return self.alive


def simulate(f, seed, policy="think", mode=0, eff=.6, players=1, single=None, **option):
    """players 명이 함께 한 판. 보스 건물의 체력은 rules.scale_by_people 을 켰을 때만 사람 수에 맞춰 준다."""
    d, rules = f.d, f.d.rules
    level = d.modes[mode]
    rng = random.Random(seed)
    team = [Player(f, i, random.Random(rng.random()), policy, level["ore"], single, **option) for i in range(players)]
    boss, buildings = None, iter(d.buildings)
    coming, now, goal = next(buildings, None), 0.0, d.bosses[-1] if rules["end"] == "boss" else None
    for p in team:
        p.spend(1)
    for n, r in enumerate(d.rounds, 1):
        length = d.time(n) * TIMER
        alive = [p for p in team if p.alive]
        if boss and n >= boss["b"]["until"]:
            fail = boss["b"].get("fail", "lose")
            if fail == "lose":
                return result(False, n, "boss", team)
            for p in alive:
                p.ore = max(0, p.ore - (fail["ore"] if fail != "leave" else 0))
            boss = None
        for b in d.walkers:
            fail = b.get("fail", "lose")
            for p in alive:
                if n == b["until"] and any(e[6] is b for e in p.enemies):
                    p.enemies[:] = [e for e in p.enemies if e[6] is not b]
                    p.alive = fail != "lose"
                    p.ore = max(0, p.ore - (fail["ore"] if isinstance(fail, dict) else 0))
                if n == b["from"]:
                    p.meet(b["unit"], b["hp"] * level["hp"] / 100, b.get("armor", 0), now, boss=b)
        alive = [p for p in alive if p.alive]
        if not alive:
            return result(False, n, "boss", team)
        if coming and n == coming["from"]:
            boss = {"b": coming, "hp": d.boss_hp(coming) * level["hp"] / 100 * (len(alive) / d.players if rules["scale_by_people"] else 1)}
            coming = next(buildings, None)
        hit = 0.0
        for p in alive:
            pay = round(r["ore"] * level.get("pay", 100) / 100)
            p.ore += pay; p.earned += pay
            p.spend(n)
            away = collections.Counter()
            if boss:
                rounds_left = boss["b"]["until"] - n
                need = boss["hp"] / len(alive) / (rounds_left * (length - TRAVEL)) / eff * 1.25
                away, rate = p.squad(n, need, boss["b"])
                hit += rate * eff * (length - TRAVEL)
            p.round(n, now, length, eff, away, level)
        if boss:
            boss["hp"] -= hit
            if boss["hp"] <= 0:
                for p in alive:
                    p.ore += boss["b"]["ore"]; p.earned += boss["b"]["ore"]
                if boss["b"] is goal:
                    return result(True, n, None, team)
                boss = None
        now += length
        alive = [p for p in team if p.alive]
        if not alive:
            return result(False, n, "pile", team)
        if goal in d.walkers and n >= goal["from"] and not any(e[6] is goal for p in alive for e in p.enemies):
            return result(True, n, None, team)
    # 시간이 다 됐다. 자기 길에서 할 일을 다 한 사람만 이긴다
    left = {"time": lambda p: False, "clear": lambda p: p.enemies, "boss": lambda p: goal in d.buildings or any(e[6] is goal for e in p.enemies)}[rules["end"]]
    done = [p for p in team if p.alive and not left(p)]
    for p in team:
        p.alive = p in done
    return result(bool(done), len(d.rounds), None if done else "clock", team)


def result(won, n, why, team):
    return {"won": won, "round": n, "why": why, "team": team}


# 기준값. 근거는 NOTES.md 의 "검사 기준" 에 있다.
RUNS = 12                               # 잴 때마다 이만큼의 사람을 본다. 넷이 하는 맵이면 세 판이다
SKILL = {.4: "서투르게", .6: "보통", .8: "잘함", .95: "아주 잘함"}      # 화력의 몇 할이 실제로 적에게 닿는가
# 난이도의 느낌마다 (솜씨, 끝까지 가는 사람이 적어도, 많아도)
BANDS = {"easy": [(.6, .85, 1)], "normal": [(.6, .6, 1), (.4, 0, .95)], "hard": [(.4, 0, .6), (.8, .3, 1)], "brutal": [(.6, 0, .5), (.95, .08, 1)]}
DUMB = .34                              # 한 가지만 되풀이해서 가장 어려운 난이도를 이보다 자주 깨면 고민이 없다
MERGE_GAIN, USEFUL = 1.25, .7           # 합친 유닛이 재료보다, 유닛마다 같은 단계의 으뜸에 견줘. 못 미치면 알려 준다
DAMAGE = {0: "고정형", 1: "폭발형", 2: "진동형", 3: "일반형", 4: "무시형"}
SEEN = .3                               # 여는 강화와 미션마다 이만큼은 쓰인다
MAX_EMPTY = .5                          # 라운드가 이보다 오래 비면 휙 지나간 것이다 (라운드 길이의 몫)
MAX_WALL = .6                           # 진 사람이 한 라운드에 이보다 몰리면 거기만 벽이다


def useful(f, note, tips):
    """같은 단계의 유닛끼리 화력 × 덮는 길을 견준다. 늘 뒤처지는 유닛과, 합칠 까닭이 없는 조합을 알려 준다."""
    d, tiers, bad = f.d, collections.defaultdict(list), []
    level = _design.steps(d)
    for role in f.guns:
        tiers[level[role]].append(role)
    rows, turns = [f.near(n) for n in range(1, max(2, len(d.rounds) - 1))], {}
    for tier, roles in sorted(tiers.items()):
        best = [max(roles, key=w.get) for w in rows]
        turns[tier] = sum(a != b for a, b in zip(best, best[1:]))
        for x in roles:
            top = max(w[x] / (w[b] or 1) for w, b in zip(rows, best))
            if top < USEFUL:
                tips.append(f"{x}({d.name(x)}): 가장 잘 맞는 때에도 같은 단계의 으뜸 유닛의 {top:.0%} 입니다. 뽑아도 안 반가운 유닛입니다. "
                            f"일부러 꽝으로 둔 것이 아니면 power 를 {math.ceil(USEFUL / max(top, .01) * 10) / 10:.1f}배쯤 올리세요")
    note["으뜸이 바뀐 횟수"] = turns
    if max(turns.values(), default=0) < 3:
        tips.append("어느 단계에서도 가장 좋은 유닛이 거의 안 바뀝니다. 다음 적을 보고 고르는 재미를 주려면 적 크기나 피해 형태를 섞으세요")
    # 조합의 이득. 조종 유닛과 재료는 고르기 한 번 값, 곧 뽑기 유닛 하나의 평균으로 친다.
    worth = {x: statistics.mean(w[x] for w in rows) for x in f.guns}
    one = statistics.mean(worth[x] for x in tiers[0]) if tiers.get(0) else 0
    for m in d.merges:
        cost, got = sum(n * worth.get(k, one) for k, n in m["needs"].items()), _design.outcomes(m)
        gain = sum(worth[x] for x in got if x) / len(got) / cost if cost else 9
        name = d.name(_design.main_result(m))
        if gain < 1:
            bad.append(f"조합 {name}: 재료를 그냥 세워 둘 때의 {gain:.2f}배라 합치면 손해입니다. power 를 {math.ceil(MERGE_GAIN / gain * 10) / 10:.1f}배쯤 올리세요")
        elif gain < MERGE_GAIN:
            tips.append(f"조합 {name}: 재료를 그냥 세워 둘 때의 {gain:.2f}배뿐입니다. {MERGE_GAIN}배는 되어야 합칠 맛이 납니다")
    return bad


def judge(d, spots, say=lambda s: None):
    """설계를 모의해 (거절할 까닭, 잰 값) 을 돌려준다. 취향에 달린 것은 거절하지 않고 잰 값의 '알림' 에 적는다."""
    f, note, tips = Field(d, spots), {}, []
    note["알림"] = tips
    bad, names, people = useful(f, note, tips), [m["name"] for m in d.modes], d.people

    def rate(label, players=people, runs=RUNS, **kw):
        """끝까지 살아서 이긴 사람의 몫."""
        games = [simulate(f, s, players=players, **kw) for s in range(math.ceil(runs / players))]
        team = [(g, p) for g in games for p in g["team"]]
        won = sum(g["won"] and p.alive for g, p in team) / len(team)
        fell = collections.Counter((g["round"], g["why"]) if p.alive or g["why"] == "clock" else (len(p.log), "clock" if len(p.log) == len(d.rounds) else "pile")
                                   for g, p in team if not (g["won"] and p.alive))
        note[label] = won
        say(f"  {label:34} {won:4.0%}  " + ", ".join(f"{n}라운드 {WHY[w]} {c}" for (n, w), c in sorted(fell.items(), key=lambda x: x[0][0])))
        return won, games, fell

    WHY = {"boss": "보스", "pile": "쌓임", "clock": "시간"}

    def where(fell):
        (n, why), _ = fell.most_common(1)[0]
        return {"boss": f"{n}라운드의 보스를 기한 안에 못 잡습니다. 그 bosses 의 hp 를 낮추거나 until 을 늘리세요",
                "clock": "마지막 라운드의 시간 안에 못 끝냅니다. final_time 을 늘리거나 마지막 rounds 의 hp 를 낮추세요"}.get(
            why, f"주로 {n}라운드에서 쌓여 집니다. rounds 의 {', '.join(x['id'] for x in d.rounds[max(0, n - 3):n])} 의 hp 를 낮추거나 그 앞의 ore 를 늘리세요")

    # 난이도마다 적어 둔 느낌에 맞는가
    main = None
    for i, m in enumerate(d.modes):
        for eff, low, high in BANDS[m["feel"]]:
            won, games, fell = rate(f"{people}명, {m['name']}({m['feel']}), {SKILL[eff]}", mode=i, eff=eff)
            if eff == .6 and (main is None or m["feel"] in ("normal", "hard")):
                main = i, won, games
            if won < low:
                bad.append(f"{m['name']} 난이도는 {m['feel']} 인데 {SKILL[eff]} 하는 사람이 {won:.0%} 만 끝까지 갑니다 ({low:.0%} 이상이어야 함). {where(fell)}")
            if won > high:
                bad.append(f"{m['name']} 난이도는 {m['feel']} 인데 {SKILL[eff]} 하는 사람도 {won:.0%} 가 끝까지 갑니다 ({high:.0%} 이하여야 함). "
                           "뒤쪽 rounds 의 hp 나 count 를 올리거나 ore 를 줄이세요. feel 을 바꾸는 것도 방법입니다")
    if bad:
        return bad, note
    # 혼자서도 시작되고, 아주 잘하면 깰 길은 있는가. 혼자라고 쉬워지지는 않는다
    if people > 1:
        won, _, fell = rate(f"혼자, {names[0]}, {SKILL[.95]}", players=1, mode=0, eff=.95)
        if not won and "solo" not in d.bend:
            bad.append(f"혼자서는 {names[0]} 난이도를 아주 잘해도 못 깹니다. 깰 길은 있어야 합니다. {where(fell)}. "
                       "사용자가 여럿이서만 하는 맵이라고 했으면 bend.solo 에 까닭을 적으세요")
    # 한 가지만 되풀이해서 이기면 고민할 것이 없다
    top = len(d.modes) - 1
    won, _, _ = rate(f"{POLICIES['idle']}, {names[0]}", players=1, runs=1, policy="idle", mode=0, eff=.8)
    if won:
        bad.append("아무것도 안 해도 이깁니다. 뒤쪽 rounds 의 hp 를 올리세요")
    singles = [x["role"] for x in d.picks if x["role"] in d.defenders] if f.shop else []
    dumb = [*([("nomerge", None)] if d.merges else []), *([("noboss", None)] if any(b.get("fail", "lose") == "lose" for b in d.buildings) else []),
            *(("pickone", x) for x in singles)]
    for policy, single in dumb:
        label = POLICIES[policy] + (f" ({d.name(single)})" if single else "")
        won, _, _ = rate(f"{label}, {names[top]}", runs=4, policy=policy, single=single, mode=top, eff=.6)
        if won > DUMB and "one_way" not in d.bend:
            bad.append(f"'{label}' 만으로 {names[top]} 난이도를 {won:.0%} 깹니다. 고민할 것이 없습니다. 뒤쪽 rounds 의 hp 를 올리거나 "
                       "조합 유닛의 power 를 더 벌리세요" + (f"({single} 의 power 를 낮추는 것도 방법입니다" + (". 마인이 센 것이면 rules.mine_kills 를 줄이세요" if single in f.miners else "") + ")" if single else "") + ". 사용자가 그런 맵을 바라면 bend.one_way 에 까닭을 적으세요")
    # 여기부터는 취향이다. 알려 주기만 한다
    kinds = sorted({g["type"] for g in f.guns.values()})
    for kind in kinds if len(kinds) > 1 else ():
        won, _, _ = rate(f"{POLICIES['oneline']} ({DAMAGE[kind]}), {names[top]}", runs=6, policy="oneline", single=kind, mode=top, eff=.6)
        if won > .7:
            tips.append(f"{DAMAGE[kind]} 유닛만 모아도 {names[top]} 난이도를 {won:.0%} 깹니다. 적 크기를 보고 고르게 하려면 크기를 구간마다 바꾸세요")
    if main is None:
        main = 0, 0, rate(f"{people}명, {names[0]}, {SKILL[.6]}", mode=0, eff=.6)[1]
    pace(d, main[2], note, tips)
    note["rows"] = main[2]
    if d.options:
        bad += judge_options(f, rate, main, note, names, singles, tips)
    return bad, note


def judge_options(f, rate, main, note, names, singles, tips):
    """켠 선택 항목을 잰다. 안 써도 깰 수 있는 것은 앞에서 이미 봤다."""
    d, bad, top = f.d, [], len(names) - 1
    ups, goals = bool(f.ups), bool(f.missions)
    full = {"ups": ups, "aim": goals, "pays": goals}
    for i, m in enumerate(d.modes):
        for eff, _, high in BANDS[m["feel"]]:
            if high < 1:
                won, _, _ = rate(f"선택 항목을 다 씀, {m['name']}, {SKILL[eff]}", mode=i, eff=eff, **full)
                if won > high:
                    bad.append(f"선택 항목을 쓰면 {m['name']} 난이도({m['feel']})를 {SKILL[eff]} 하는 사람도 {won:.0%} 가 깹니다 ({high:.0%} 이하여야 함). "
                               "upgrades 의 cost 를 올리거나 missions 의 give 를 줄이세요")
    alone = []
    if ups:
        alone += [("강화만 함", {"policy": "uponly", "ups": True, "pays": goals})]
        alone += [(f"한 종류만 고르고 강화 ({d.name(x)})", {"policy": "pickone", "single": x, "ups": True, "pays": goals})
                  for x in singles if any(x in v for v in f.users.values())]
    for label, kw in alone:
        won, _, _ = rate(f"{label}, {names[top]}", runs=4, mode=top, eff=.6, **kw)
        if won > DUMB and "one_way" not in d.bend:
            bad.append(f"'{label}' 만으로 {names[top]} 난이도를 {won:.0%} 깹니다. upgrades 의 levels 나 percent 를 줄이세요. 사용자가 바라면 bend.one_way 에 까닭을 적으세요")
    # 켠 것이 쓰이는가. 쓰이지 않으면 알려 준다
    _, games, _ = rate(f"선택 항목을 다 씀, {names[main[0]]}, {SKILL[.6]}", runs=24, mode=main[0], eff=.6, **full)
    team = [p for g in games for p in g["team"]]
    for n, x in f.ups.items():
        share = sum(p.level[n] > 0 for p in team) / len(team)
        own = [p for p in team if any(l[3].get(k) for l in p.log for k in f.users[n])]
        note[f"강화 {x['line']}"] = share
        if share < SEEN:
            tips.append(f"upgrades 의 {x['line']}: 올리는 사람이 {share:.0%} 뿐입니다. " + (
                f"받는 유닛을 얻는 사람이 {len(own) / len(team):.0%} 라서입니다. 그 유닛의 재료를 줄이거나 그 버튼을 빼세요" if len(own) < len(team) / 2 else "cost 를 낮추거나 그 버튼을 빼세요"))
    for m in f.missions:
        share = sum(m["id"] in p.did for p in team) / len(team)
        note[f"미션 {m['id']}"] = share
        if share < SEEN:
            tips.append(f"missions 의 {m['id']}: 노려도 {share:.0%} 만 해냅니다. needs 를 줄이거나 give 나 until 을 늘리세요")
    return bad


def pace(d, games, note, tips):
    """한 판 안의 고르기. 어디는 오래 막히고 어디는 휙 지나가지 않는가."""
    total, level = len(d.rounds), _design.steps(d)
    team = [p for g in games for p in g["team"]]
    logs = [p.log for p in team]
    quiet = [statistics.mean(l[i][2] for l in logs if i < len(l)) for i in range(max(map(len, logs)))]
    note["적 없는 시간"] = statistics.mean(quiet)
    dull = [d.rounds[i]["id"] for i, q in enumerate(quiet) if q > d.time(i + 1) * .672 * MAX_EMPTY]
    if dull:
        tips.append(f"rounds 의 {', '.join(dull)} 는 절반 넘게 적이 없습니다. 쉬어 가는 라운드가 아니면 hp 나 count 를 올리세요")
    first = [statistics.median(next((i + 1 for i, x in enumerate(l) if any(n > 0 and level[k] >= t for k, n in x[3].items())),
                                    total + 1) for l in logs) for t in range(1, _design.depth(d) + 1)]
    note["단계를 처음 얻는 라운드"] = first
    made = sum((p.merged for p in team), collections.Counter())
    note["조합 횟수"] = dict(made)
    never = [d.name(_design.main_result(m)) for m in d.merges if not made[_design.main_result(m)] and not m.get("hidden")]
    if never:
        tips.append(f"모의에서 아무도 안 만드는 조합: {', '.join(never)}. power 를 올리거나 재료를 줄이세요")
    lost = collections.Counter(len(p.log) for p in team if not p.alive)
    if lost.total() >= 5 and lost.most_common(1)[0][1] / lost.total() > MAX_WALL:
        n = lost.most_common(1)[0][0]
        tips.append(f"진 사람이 {n}라운드에 몰립니다. 거기만 벽입니다. {d.rounds[n - 1]['id']} 의 hp 를 앞뒤로 나누세요")


def table(d, games):
    """한 판들의 라운드별 중앙값."""
    out = [f"  {'':4}{'적':14}{'체력':>8}{'총 체력':>9}{'최대 쌓임':>8}{'남음':>5}{'적 없는 초':>8}  유닛"]
    team = [p for g in games for p in g["team"]]
    for i, x in enumerate(d.rounds):
        logs = [p.log[i] for p in team if len(p.log) > i]
        if not logs:
            break
        med = lambda k: statistics.median(g[k] for g in logs)
        have = sum((collections.Counter(g[3]) for g in logs), collections.Counter())
        tops = ", ".join(f"{d.name(k)} {n/len(logs):.1f}" for k, n in have.most_common(7))
        groups = d.groups(x)
        out.append(f"  {i+1:<4}{'+'.join(d.name(g['id']) for g in groups):14}{x['hp']:8}{sum(g['hp']*g['count'] for g in groups):9}{med(0):8.0f}{med(1):5.0f}{med(2):8.0f}  {tops}")
    return "\n".join(out)


def suggest(d, spots, runs=5):
    """생각하며 하는 사람이 라운드마다 갖는 유닛으로 직접 돌려 보며 맞는 체력을 찾는다.

    가장 어려운 난이도에서 처음에는 화력의 4할, 마지막에는 7할이 닿을 때 lane_limit 의 절반까지 쌓이는 체력을 찾는다. 라운드에
    press 를 적으면 그만큼 더 (1 보다 작으면 덜) 쌓이게 잡는다. 숨 돌릴 곳과 고비는 press 로 정한다. 무리가 섞인 라운드는 지금
    적힌 체력의 비를 지킨다. 그 뒤 온 판을 돌려 보며 난이도마다 적어 둔 느낌(feel)에 들 때까지 통째로 올리거나 내린다.
    """
    f, last, top = Field(d, spots), len(d.rounds), d.modes[-1]
    team = [Player(f, 0, random.Random(s), "think", top["ore"]) for s in range(runs)]
    for p in team:
        p.spend(1)
    army, hp = collections.defaultdict(list), 40.0
    shape = [[g["hp"] / x["hp"] for g in d.groups(x)] for x in d.rounds]

    def set_hp(n, value):
        for g, k in zip([d.rounds[n], *d.rounds[n].get("with", [])], shape[n]):
            g["hp"] = tidy(value * k)
    fixed = [m for m in d.modes]
    for n, r in enumerate(d.rounds, 1):
        length = d.time(n) * TIMER
        set_hp(n - 1, hp)
        out = []
        for p in team:
            p.ore += r["ore"] * top.get("pay", 100) // 100 + sum(b["ore"] for b in d.bosses if b["until"] - 1 == n)
            f.worths.clear()
            p.spend(n)
            away = collections.Counter()
            for b in d.buildings:
                if b["from"] <= n < b["until"]:
                    whole = sum(f.shot(k, b["unit"], b.get("armor", 0)) / g["cooldown"] * p.have[k] for k, g in f.ground.items() if g)
                    away, got = p.squad(n, whole * .3, b)
                    army[b["id"]].append(got)
            for b in d.walkers:
                if b["from"] == n:
                    army[b["id"]].append(sum(f.shot(k, b["unit"], b.get("armor", 0)) / g["cooldown"] * f.cover(k, b["unit"]) * p.have[k]
                                             for k, g in f.guns.items() if f.gun(k, b["unit"])))
            out.append(away)
        eff = .4 + .35 * n / last

        def piled(x):
            set_hp(n - 1, x)
            most = []
            for p, away in zip(team, out):
                q = copy.copy(p)
                q.enemies, q.log, q.have, q.alive = [], [], p.have.copy(), True
                q.round(n, 0.0, length, eff, away, {**top, "hp": 100})
                most.append(q.log[-1][0] + len(q.enemies))
            return statistics.mean(most)
        # 적게 나오는 라운드는 아무리 튼튼해도 한도의 절반까지 안 쌓인다. 나온 수보다 조금 더 남는 데까지만 본다
        most_come = sum(g["count"] for g in d.groups(r)) * 1.2
        goal, low, high = min(d.rules["lane_limit"] * .5, most_come) * r.get("press", 1), 1.0, max(100.0, hp * 6)
        while piled(high) < goal and high < hp * 200:
            high *= 2
        for _ in range(9):
            mid = math.sqrt(low * high)
            low, high = (mid, high) if piled(mid) < goal else (low, mid)
        # 느린 적은 사거리 안까지 오는 데만 오래 걸려 체력과 상관없이 쌓인다. 그렇다고 허수아비로 만들지는 않는다.
        hp = max(low, hp * .5)
        set_hp(n - 1, hp)
        for p, away in zip(team, out):
            p.round(n, 0.0, length, 2.0, away, {**top, "hp": 100})
            p.enemies, p.alive = [], True
    for b in d.bosses:
        length = d.time(b["from"]) * TIMER
        weak = min(army[b["id"]]) if len(army[b["id"]]) < 4 else statistics.quantiles(army[b["id"]], n=4)[0]
        if b in d.walkers:
            b["hp"] = tidy(weak * .5 * (b["until"] - b["from"]) * length * .5)
            continue
        # 보스 건물은 정한 인원이 함께 부순다. 혼자서도 아주 잘하면 되게 두 사람 몫을 넘기지 않는다.
        whole = min(d.people, 2) * weak * .5 * (b["until"] - b["from"]) * (length - TRAVEL) * .7
        if "guard" in b:
            b["guard"]["hp"] = tidy(whole * .25)
        b["hp"] = tidy(whole * (.75 if "guard" in b else 1))
    # 같은 유닛이 여러 번 나오면 체력도 하나여야 한다. 처음 나온 때의 값을 쓴다.
    first = {}
    for _, g in d.foes():
        g["hp"] = first.setdefault(g["unit"], g["hp"]) if d.stats[g["unit"]]["id"] < 106 else g["hp"]
    rows = [g for r in d.rounds for g in (r, *r.get("with", []))]
    parts = [x for b in d.bosses for x in (b, b.get("guard")) if x]
    base, walls, up, down = [g["hp"] for g in rows], [x["hp"] for x in parts], 1.0, 1.0
    for _ in range(14):
        for g, x in zip(rows, base):
            g["hp"] = tidy(x * up)
        for g, x in zip(parts, walls):
            g["hp"] = tidy(x * down)
        f.worths.clear()
        hard = soft = boss = 0
        for i, m in enumerate(fixed):
            for eff, least, most in BANDS[m["feel"]]:
                games = [simulate(f, s, mode=i, eff=eff, players=d.people) for s in range(math.ceil(RUNS / d.people))]
                folk = [(g, p) for g in games for p in g["team"]]
                won = sum(g["won"] and p.alive for g, p in folk) / len(folk)
                if won < least:
                    hard += 1
                    boss += sum(g["why"] == "boss" for g in games) * 2 > len(games)
                soft += won > most
        if hard and soft:
            print("난이도끼리 너무 벌어지거나 붙어 있습니다. modes 의 hp 나 ore 를 고친 뒤 다시 재세요")
            break
        if not hard and not soft:
            break
        if boss:
            down *= .8
        else:
            up *= .92 if hard else 1.09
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
    print("지형:", note)
    for b in bad:
        print("-", b)
    if a.suggest:
        if bad:
            raise SystemExit("지형부터 고치세요. 덮는 길이 달라지면 체력도 달라집니다")
        suggest(d, spots)
        with open(a.design, "w", encoding="utf-8") as f:
            f.write(_design.dump(d.data))
        print("체력:", [[g["hp"] for g in d.groups(r)] for r in d.rounds], "보스:", [(b["hp"], b.get("guard", {}).get("hp")) for b in d.bosses])
    bad, note = judge(d, spots, print)
    print({k: v for k, v in note.items() if k in ("적 없는 시간", "조합 횟수", "단계를 처음 얻는 라운드") or k.startswith(("강화", "미션"))})
    if a.table and "rows" in note:
        print(table(d, note["rows"]))
    for b in bad:
        print("- 거절:", b)
    for b in note["알림"]:
        print("- 알림:", b)


if __name__ == "__main__":
    try:
        main()
    except _design.CliError as e:
        raise SystemExit(f"실패: {e}")
