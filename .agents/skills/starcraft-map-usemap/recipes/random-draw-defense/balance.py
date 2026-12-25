#!/usr/bin/env python3
"""라운드별 적 체력, 방어 화력, 자원 수지를 셈하고 끝까지 깰 수 있는지 모의한다.

게임을 돌리는 것이 아니라 **셈**이다. 무기 피해·주기·사거리·크기는 설치본의
units.dat·weapons.dat 에서 읽고, 걷는 속도는 SPEED 표를 쓴다(units.dat 는 걷는
유닛의 속도를 애니메이션에 맡겨 1 로 적는다). 유닛끼리 밀리는 것, 고개 돌리는
시간, 사람이 자리를 옮기는 시간은 넣지 않아서 화력에 EFFICIENCY 를 곱해 깎는다.

    python3 balance.py                 # 기본 데이터로 표를 낸다
    python3 balance.py --runs 300
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import math
import random
import statistics

import _build

FRAMES_PER_SECOND = 1000 / 42          # Fastest
FRAMES_PER_TIMER = 0.672 * FRAMES_PER_SECOND   # Countdown 1단위
FRAMES_PER_CYCLE = 2                   # 하이퍼 트리거 한 바퀴
EFFICIENCY = 0.8                       # report 는 0.4~0.8 을 함께 견준다
RADII = 12                             # 사거리는 가장자리끼리 잰다. 작게 잡는다

# 픽셀/프레임. 표에 없는 걷는 유닛은 4.0 으로 두고 결과에 표시한다.
SPEED = {
    "Terran SCV": 4.92, "Zerg Drone": 4.92, "Protoss Probe": 4.92,
    "Zerg Zergling": 5.49, "Terran Firebat": 4.0, "Protoss Zealot": 4.0,
    "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 5.12,
    "Protoss High Templar": 3.2, "Zerg Defiler": 4.0, "Protoss Archon": 4.92,
    "Protoss Dragoon": 5.24, "Terran Marine": 4.0, "Zerg Hydralisk": 3.66,
}


def speed_of(stats):
    if stats["name"] in SPEED:
        return SPEED[stats["name"]], True
    if stats["speed"] > 1:
        return stats["speed"] / 256, True
    return 4.0, False


def hit(defender, enemy, armor):
    base = defender["damage"] * _build.DAMAGE_FACTOR.get(defender["type"], {}).get(enemy["size"], 1.0)
    return max(0.5, base - armor) * defender["hits"]


def lane_xy(d, side):
    """고리 길 위의 거리 → 좌표. 첫 모퉁이가 (0,0)."""
    d %= side * 4
    k, r = divmod(d, side)
    return ((r, 0), (side, r), (side - r, side), (0, side - r))[int(k)]


def slots():
    """길에 붙은 단의 가장자리 칸. 적이 나오는 모퉁이에서 가까운 것부터."""
    c0 = _build.LANE_CENTER
    lo, hi = _build.PLATFORM[0] + .5, _build.PLATFORM[1] + .5
    n = _build.PLATFORM[1] - _build.PLATFORM[0] + 1
    cells = [(lo + i, lo) for i in range(n)] + [(lo, lo + i) for i in range(1, n)]
    cells += [(lo + i, lo + 1) for i in range(1, n)] + [(lo + 1, lo + i) for i in range(2, n)]
    cells.sort(key=lambda p: math.hypot(p[0] - lo, p[1] - lo))
    return [((x - c0) * 32, (y - c0) * 32) for x, y in cells if x <= hi and y <= hi]


POLICIES = {
    "think": "다음 적을 보고 고름",
    "auto": "랜덤 뽑기, 되는 조합은 무조건",
    "nomerge": "랜덤 뽑기만",
    "pickone": "골라 뽑기로 한 종류만",
    "picktree": "골라 뽑기만으로 조합",
    "idle": "아무것도 안 함",
}


class Player:
    """사람 한 명의 판단. think 만 앞으로 나올 적의 크기와 방어력을 본다."""

    def __init__(self, cfg, rng, policy, single=None):
        self.cfg, self.rng, self.policy = cfg, rng, policy
        self.left = collections.defaultdict(list)     # 역할 → 유닛마다 [남은 스팀팩, 끝나는 때]
        self.single = single or cfg.roles["direct_picks"][0]
        self.order = list(cfg.roles["defenders"])
        self.index = {r: i for i, r in enumerate(self.order)}
        self.recipes = [([(self.index[k], v) for k, v in m["needs"].items()], self.index[m["result"]], m["result"])
                        for m in cfg.roles["merges"]]
        self.have = collections.Counter()
        self.ore = cfg.rules["start_ore"]
        self.spent = self.earned = 0
        self.merged = collections.Counter()
        self.round = 1

    def spend(self):
        r = self.cfg.rules
        if self.policy == "idle":
            return
        if self.policy == "think":
            return self._think()
        while True:
            if self.policy in ("auto", "picktree") and self._merge_any():
                continue
            if self.policy in ("pickone", "picktree"):
                if self.ore < r["pick_cost"]:
                    return
                self._pay(r["pick_cost"])
                self.have[self.single if self.policy == "pickone" else self._rarest()] += 1
            elif self.ore >= r["draw_cost"]:
                self._draw()
            else:
                return

    def _pay(self, n):
        self.ore -= n; self.spent += n

    def _draw(self):
        self._pay(self.cfg.rules["draw_cost"])
        self.have[self.rng.choice(self.cfg.roles["draw_slots"])] += 1

    def _merge_any(self):
        for m in reversed(self.cfg.roles["merges"]):
            if all(self.have[k] >= v for k, v in m["needs"].items()):
                self._do(m["needs"], m["result"])
                return True
        return False

    def _do(self, needs, result):
        self.have.subtract(needs); self.have[result] += 1; self.merged[result] += 1

    def bodies(self, role):
        """그 역할의 유닛들. 재료로 쓸 때는 스팀팩을 많이 쓴 것부터 없앤다."""
        rows = self.left[role]
        rows.sort(key=lambda x: -x[0])
        del rows[self.have[role]:]
        rows += [[self.cfg.stims(role), 0.0] for _ in range(self.have[role] - len(rows))]
        return rows

    def _rarest(self):
        return min(self.cfg.roles["direct_picks"], key=lambda k: self.have[k])

    # -- 앞을 보는 판단 --
    def _think(self):
        worth = role_worth(self.cfg, self.round)
        memo = {}

        def best(state):
            """이 유닛들로 만들 수 있는 가장 센 구성과 그 값."""
            if state not in memo:
                top, plan = sum(w * n for w, n in zip(worth, state)), ()
                for needs, result, name in self.recipes:
                    if all(state[k] >= v for k, v in needs):
                        nxt = list(state)
                        for k, v in needs:
                            nxt[k] -= v
                        nxt[result] += 1
                        v, p = best(tuple(nxt))
                        if v > top + 1e-9:
                            top, plan = v, ((needs, name),) + p
                memo[state] = top, plan
            return memo[state]

        r, roles = self.cfg.rules, self.cfg.roles
        while self.ore >= r["draw_cost"]:
            state = tuple(self.have[k] for k in self.order)
            now = best(state)[0]
            gain = lambda k: best(tuple(n + (k == o) for n, o in zip(state, self.order)))[0] - now
            lucky = sum(map(gain, roles["draw_slots"])) / len(roles["draw_slots"]) / r["draw_cost"]
            pick = max(roles["direct_picks"], key=gain)
            if self.ore >= r["pick_cost"] and gain(pick) / r["pick_cost"] > lucky:
                self._pay(r["pick_cost"]); self.have[pick] += 1
            else:
                self._draw()
        for needs, name in best(tuple(self.have[k] for k in self.order))[1]:
            self._do({self.order[k]: v for k, v in needs}, name)


_COVER = {}


def cover(weapon_range):
    """판 가장자리에 선 유닛의 사거리 안에 길이 얼마나 들어오는가 (0~1)."""
    if weapon_range not in _COVER:
        side = (_build.LANE_FAR - _build.LANE_CENTER) * 32
        lane = [lane_xy(d, side) for d in range(0, side * 4, 16)]
        spots = slots()[:16]
        _COVER[weapon_range] = sum(math.hypot(s[0] - x, s[1] - y) <= weapon_range + RADII
                                   for s in spots for x, y in lane) / len(spots) / len(lane)
    return _COVER[weapon_range]


def role_worth(cfg, n):
    """n 라운드와 다음 라운드의 적에게 역할 하나가 내는 화력 x 길을 덮는 몫."""
    rounds = cfg.rules["rounds"][n - 1:n + 1]
    out = []
    for role in cfg.roles["defenders"]:
        w, total, mass = cfg.weapon(role), 0.0, 0
        for r in rounds:
            hp = r["count"] * r["hp"]
            shot = hit(w, cfg.stats[r["unit"]], r.get("armor", 0))
            # 체력보다 큰 한 발은 남는 만큼 버려진다
            total += min(shot, r["hp"]) / w["cooldown"] * hp; mass += hp
        out.append(total / mass * cover(w["range"]))
    return out


def use_stim(how, boss, n):
    """지금 스팀팩을 쓸 때인가. hold 는 보스거나 적이 다섯 넘게 쌓였을 때만 쓴다."""
    return how == "now" or how == "hold" and (boss or n >= 5)


def simulate(cfg, seed, policy, single=None, stim="no"):
    rng = random.Random(seed)
    rules, stats = cfg.rules, cfg.stats
    side = (_build.LANE_FAR - _build.LANE_CENTER) * 32
    p = Player(cfg, rng, policy, single)
    dist = {s: [math.hypot(s[0] - x, s[1] - y) for x, y in
                (lane_xy(d, side) for d in range(0, int(side * 4), 8))] for s in slots()}
    order = slots()
    enemies, guns, log = [], [], []
    kills, paid, stims = 0, 0, 0
    now = 0.0

    def arm():
        old = {g["slot"]: g["ready"] for g in guns}
        guns.clear()
        i = 0
        # 사거리가 짧은 것부터 앞줄에 세운다
        for role in sorted((r for r in p.have if p.have[r] > 0), key=lambda r: cfg.weapon(r)["range"]):
            w = cfg.weapon(role)
            for body in p.bodies(role):
                s = order[min(i, len(order) - 1)]
                guns.append({**w, "body": body, "slot": i, "d": dist[s], "ready": old.get(i, 0.0)})
                i += 1

    p.spend(); arm()
    now += rules["prep_time"] * FRAMES_PER_TIMER
    for n, rd in enumerate(rules["rounds"], 1):
        p.round = n
        if n > 1:
            p.ore += rules["round_income"]; p.earned += rules["round_income"]
        p.spend(); arm()
        last = n == len(rules["rounds"])
        length = rules["final_time" if last else "round_time"] * FRAMES_PER_TIMER
        end = now + length
        st = stats[rd["unit"]]; spd, _ = speed_of(st)
        queue, next_spawn = rd["count"], now
        dealt, peak = 0.0, len(enemies)
        while now < end:
            if queue and now >= next_spawn:
                enemies.append({"at": now, "hp": rd["hp"], "spd": spd, "size": st["size"],
                                "armor": rd.get("armor", 0)})
                queue -= 1; next_spawn += rules["spawn_gap_cycles"] * FRAMES_PER_CYCLE
                peak = max(peak, len(enemies))
                if len(enemies) >= rules["lane_limit"]:
                    log.append((n, peak, dealt, len(enemies), dict(p.have), p.ore))
                    return {"won": False, "round": n, "log": log, "player": p, "kills": kills, "stims": stims}
            if enemies:
                spots = [int(((now - e["at"]) * e["spd"]) % (side * 4)) // 8 for e in enemies]
                for g in guns:
                    if g["ready"] > now:
                        continue
                    best, bd = None, g["range"] + RADII
                    for j, e in enumerate(enemies):
                        if e["hp"] > 0:
                            dd = g["d"][spots[j] % len(g["d"])]
                            if dd <= bd:
                                best, bd = e, dd
                    if best is not None:
                        h = hit(g, best, best["armor"])
                        dealt += min(h, best["hp"]); best["hp"] -= h
                        body, wait = g["body"], g["cooldown"]
                        if body[0] and body[1] <= now and use_stim(stim, rd.get("boss"), len(enemies)):
                            body[0] -= 1; body[1] = now + _build.STIM_FRAMES; stims += 1
                        if body[1] > now:
                            wait = max(5, wait // 2)
                        g["ready"] = now + wait / EFFICIENCY
                alive = [e for e in enemies if e["hp"] > 0]
                if len(alive) != len(enemies):
                    kills += len(enemies) - len(alive); enemies = alive
                    while paid < len(rules["kill_rewards"]) and kills >= rules["kill_rewards"][paid]["kills"]:
                        p.ore += rules["kill_rewards"][paid]["ore"]
                        p.earned += rules["kill_rewards"][paid]["ore"]; paid += 1
                        p.spend(); arm()
            if last and not queue and not enemies:
                break
            now += 2
        log.append((n, peak, dealt, len(enemies), {k: v for k, v in p.have.items() if v}, p.ore))
    return {"won": not enemies, "round": len(rules["rounds"]), "log": log, "player": p, "kills": kills, "stims": stims}


def _one(job):
    global EFFICIENCY
    key, efficiency, *args = job
    EFFICIENCY = efficiency
    return key, simulate(*args)


def run_all(cfg, plans, runs, workers=6):
    """plans: [(이름표, 방법, 한 종류, 화력 효율, 스팀팩)]. 판끼리 독립이라 한꺼번에 나눠 돌린다."""
    jobs = [(key, eff, cfg, seed, policy, single, stim) for key, policy, single, eff, stim in plans
            for seed in range(1 if policy == "idle" else runs)]
    out = collections.defaultdict(list)
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        for key, res in pool.map(_one, jobs, chunksize=4):
            out[key].append(res)
    return out


def report(cfg, runs):
    rules = cfg.rules
    print("역할별 화력 (피해/초, 방어력 0 기준)")
    print(f"  {'역할':5}{'유닛':32}{'작은 적':>8}{'중간 적':>8}{'큰 적':>8}{'가중':>7}{'한 발':>7}{'사거리':>7}{'재료값':>7}")
    cost = cfg.role_cost()
    for r in cfg.roles["defenders"]:
        w = cfg.weapon(r)
        dps = [cfg.dps(r, s) for s in (1, 2, 3)]
        print(f"  {r:5}{w['name']:32}{dps[0]:8.1f}{dps[1]:8.1f}{dps[2]:8.1f}{cfg.power(r):8.1f}{w['damage']:8}{w['range']/32:7.1f}{cost[r]:7}")
    guess = [r["unit"] for r in rules["rounds"] if not speed_of(cfg.stats[r["unit"]])[1]]
    if guess:
        print("  ! 속도를 4.0 으로 어림한 적:", ", ".join(guess))

    plans = []
    for policy in POLICIES:
        for single in cfg.roles["direct_picks"] if policy == "pickone" else (None,):
            plans.append(((policy, single, .8, "hold"), policy, single, .8, "hold"))
    plans += [((p, None, e, "hold"), p, None, e, "hold") for e in (.6, .5, .4) for p in ("think", "auto")]
    if any(map(cfg.stims, cfg.roles["defenders"])):
        plans += [(("think", None, e, "no"), "think", None, e, "no") for e in (.6, .5, .4)]
    res = run_all(cfg, plans, runs)
    out = {"think": res["think", None, .8, "hold"]}
    print("\n방법마다 완주한 판 (진 판은 라운드별)")
    for (policy, single, eff, stim), rows in res.items():
        won = sum(r["won"] for r in rows)
        fell = dict(sorted(collections.Counter(r["round"] for r in rows if not r["won"]).items()))
        label = POLICIES[policy] + (f" ({single})" if single else "") + (", 스팀팩 안 씀" if stim == "no" else "")
        print(f"  화력 {eff:.0%} {label:24} {won:4}/{len(rows)}  {fell}")
    print("\n라운드별 (think, 중앙값)")
    print(f"  {'':4}{'총 체력':>9}{'누적 수입':>9}{'가한 피해':>10}{'최대 수':>7}{'남은 적':>7}")
    income = rules["start_ore"]
    for n, rd in enumerate(rules["rounds"], 1):
        if n > 1:
            income += rules["round_income"]
        rows = [r["log"][n - 1] for r in out["think"] if len(r["log"]) >= n]
        if not rows:
            break
        med = lambda i: statistics.median(x[i] for x in rows)
        print(f"  {rd['id']:4}{rd['count']*rd['hp']:9}{income:9}{med(2):10.0f}{med(1):7.0f}{med(3):7.0f}")
    pl = [r["player"] for r in out["think"]]
    print("  수입 중앙값:", rules["start_ore"] + statistics.median(x.earned for x in pl),
          " 지출 중앙값:", statistics.median(x.spent for x in pl),
          " 마지막 등급 만든 판:", sum(x.merged[cfg.roles['merges'][-1]['result']] > 0 for x in pl), "/", len(pl))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=100)
    _build.add_options(ap)
    a = ap.parse_args()
    report(_build.load(a), a.runs)
