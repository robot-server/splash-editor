#!/usr/bin/env python3
"""난이도를 셈과 모의로 잰다. 게임을 돌린 값이 아니다.

적은 layout.WAY 를 따라 돌고, 유닛은 언덕 위 한 자리에 서서 사거리에 든 가장 가까운
적을 쏜다. 능력치는 설치본의 것이고, 걷는 속도만 SPEED 표를 쓴다(설치본의 표는 걷는
유닛의 속도를 1 로 적는다). 유닛이 몸을 돌리는 시간, 포탄이 나는 동안 헛쏘는 것,
길에서 서로 밀리는 것은 넣지 않는 대신 화력에 EFFICIENCY 를 곱한다.

    python3 balance.py [--runs 60] [--unit 역할=유닛] [--set 이름=값]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import functools
import math
import random
import statistics

import _build
import layout

EFFICIENCY = .8
BODY = 14                         # 사거리는 몸 가장자리끼리 잰다. 두 몸의 반지름 합을 작게 잡는다
STEP = 4                          # 한 걸음의 프레임 수
SPEED = {                         # 픽셀/프레임
    "Zerg Zergling": 5.49, "Devouring One (Zergling)": 5.49, "Protoss Zealot": 4.0, "Zerg Hydralisk": 3.66,
    "Protoss Dragoon": 5.0, "Zerg Defiler": 4.0, "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 5.12,
    "Protoss Archon": 5.0, "Infested Kerrigan (Infested Terran)": 4.0, "Terran Marine": 4.0,
    "Terran Vulture": 6.4, "Terran Goliath": 4.57, "Protoss High Templar": 3.2, "Zerg Lurker": 5.82,
}


def speed(st):
    return SPEED.get(st["name"], st["speed"] / 256 if st["speed"] > 1 else 4.0)


@functools.lru_cache(None)
def track():
    """길을 1픽셀마다 찍은 점."""
    pts = [(x * 32, y * 32) for x, y in layout.WAY]
    out = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        n = round(math.dist((x0, y0), (x1, y1)))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n)]
    return out


@functools.lru_cache(None)
def seats():
    """언덕에서 설 수 있는 칸의 가운데."""
    return sorted({(x + .5, y + .5) for l, t, r, b in layout.HILL for x in range(l, r) for y in range(t, b)})


@functools.lru_cache(None)
def cover(seat, reach):
    """이 자리에서 이 사거리로 닿는 길의 비율."""
    x, y = seat[0] * 32, seat[1] * 32
    pts = track()[::16]
    return sum(math.dist((x, y), p) <= reach + BODY for p in pts) / len(pts)


def hit(cfg, gun, foe, level):
    f = cfg.rules["foes"][foe]
    st = cfg.stats[f["unit"]]
    dmg = gun["damage"] + gun["bonus"] * level - f["armor"]
    return max(.5, dmg * _build.FACTOR[gun["type"]][st["size"] - 1]) * gun["hits"]


@functools.lru_cache(None)
def dps(cfg, role, foe, level=0):
    gun = cfg.gun(role, cfg.stats[cfg.rules["foes"][foe]["unit"]]["flyer"])
    return hit(cfg, gun, foe, level) * _build.FPS / gun["cooldown"] if gun else 0


class Player:
    """buy: 'plan' 예고를 보고 고름, 'any' 아무거나, 또는 역할 이름 하나.  place: 'good'·'any'."""

    def __init__(self, cfg, rng, buy="plan", place="good", luck=False, upgrade=True):
        self.cfg, self.rng = cfg, rng
        self.buy, self.place, self.luck, self.upgrade = buy, place, luck, upgrade
        self.ore, self.units, self.level = cfg.rules["start_ore"], [], dict.fromkeys(cfg.lines(), 0)
        self.elite = self.drawn = 0

    def foes_ahead(self, n):
        """이번 라운드와 예고된 다음 라운드의 (적, 체력 합, 한꺼번에 도는 수)."""
        r = self.cfg.rules
        return [(foe, r["foes"][foe]["hp"] * count, min(count, 8)) for k in (n, n + 1)
                if 1 <= k <= len(r["rounds"]) for foe, count in r["rounds"][k - 1]]

    def strain(self, n, units):
        """그 적들을 다 잡는 데 걸리는 시간의 어림. 작을수록 좋다.

        떼로 돌면 닿는 길이 짧아도 늘 쏠 것이 있고, 두목 하나는 지나갈 때만 쏠 수 있다."""
        out = 0
        for foe, hp, many in self.foes_ahead(n):
            out += hp / (5 + sum(dps(self.cfg, u[0], foe, self.level[self.cfg.gun(u[0])["line"]])
                                 * (1 - (1 - cover(u[1], self.cfg.gun(u[0])["range"])) ** many) for u in units))
        return out

    def seat(self, role):
        reach, taken = self.cfg.gun(role)["range"], {u[1] for u in self.units}
        free = [s for s in seats() if s not in taken]
        if self.place == "top":                              # 위쪽 언덕에만 세운다
            free = [s for s in free if s[1] < 15]
        if self.place != "any":                              # 좋은 자리를 알아보지만 꼭 1등 자리는 아니다
            free = sorted(free, key=lambda s: -cover(s, reach))[:10]
        return self.rng.choice(free)

    def add(self, role):
        self.units.append([role, self.seat(role), 0])

    def shop(self, n):
        r, shop, cfg = self.cfg.rules, self.cfg.shop, self.cfg
        if self.luck and self.ore >= r["luck"]["price"] and n > self.drawn:
            self.ore -= r["luck"]["price"]; self.drawn = n
            gift = self.rng.choice(r["luck"]["outcomes"])
            if gift == "elite":
                self.elite += 1
            else:
                self.ore += gift
        while True:
            full = len(self.units) >= r["unit_cap"]
            if self.upgrade and self.units:
                worth = {q: sum(shop[u[0]]["price"] for u in self.units if cfg.gun(u[0])["line"] == q)
                         * r["upgrade"]["percent"] / 100 for q in self.level}
                line = max((q for q in worth if self.level[q] < r["upgrade"]["levels"]), key=worth.get, default=None)
                if line is not None:
                    cost = r["upgrade"]["ore"] + r["upgrade"]["step"] * self.level[line]
                    if worth[line] and (worth[line] >= 1.5 * cost or full):
                        if self.ore < cost:
                            return
                        self.ore -= cost; self.level[line] += 1
                        continue
            if self.buy == "plan":
                base = self.strain(n, self.units)
                trial = {q: [q, max(seats(), key=lambda s: cover(s, cfg.gun(q)["range"]))] for q in shop}
                if full:
                    # 자리가 찼으면 하나를 되팔고 바꾸는 것이 크게 나을 때만 바꾼다.
                    gain, u, q = max(((base - self.strain(n, [v for v in self.units if v is not u] + [trial[q]])) / base, i, q)
                                     for i, u in enumerate(self.units) for q in shop if q != u[0])
                    need = shop[q]["price"] - cfg.refund(self.units[u][0])
                    if gain < .05 or self.ore < need:
                        return
                    self.ore -= need; self.units.pop(u); self.add(q)
                    continue
                pick = max(shop, key=lambda q: (base - self.strain(n, self.units + [trial[q]])) / shop[q]["price"])
            else:
                pick = self.rng.choice(list(shop)) if self.buy == "any" else self.buy
            if full or self.ore < shop[pick]["price"]:
                return
            self.ore -= shop[pick]["price"]; self.add(pick)


def play(cfg, seed, **style):
    """한 사람의 한 판. (깬 라운드 수, 라운드마다 가장 많이 쌓인 수, 끝에 남은 돈)"""
    rng, r, pts = random.Random(seed), cfg.rules, track()
    me, lap = Player(cfg, rng, **style), len(track())
    foes, peaks, last = [], [], len(r["rounds"])
    me.shop(0)
    for n, wave in enumerate(r["rounds"], 1):
        queue = [f for f, c in wave for _ in range(c)]
        it = r["interest"]
        me.ore += r["round_ore"] + min(it["max"], me.ore // it["per"] * it["ore"])
        frames, gap, peak = int(cfg.seconds(n) * _build.FPS), r["spawn_gap_seconds"] * _build.FPS, 0
        nextspawn, nextshop = 0, 0
        for t in range(0, frames, STEP):
            if queue and t >= nextspawn:
                foe = queue.pop(0); st = cfg.stats[r["foes"][foe]["unit"]]
                foes.append([foe, r["foes"][foe]["hp"], 0.0, speed(st) * STEP, st["flyer"]])
                nextspawn += gap
            if t >= nextshop:
                me.shop(n); nextshop += 5 * _build.FPS
            for f in foes:
                f[2] += f[3]
            where = [pts[int(f[2]) % lap] for f in foes]
            shooters = [(u, u[0], u[1]) for u in me.units]
            for u, role, seat in shooters:
                if u[2] > t:
                    continue
                x, y = seat[0] * 32, seat[1] * 32
                best = None
                for f, (fx, fy) in zip(foes, where):
                    if f[1] <= 0:
                        continue
                    gun = cfg_gun(cfg, role, f[4])
                    if gun:
                        d = math.hypot(fx - x, fy - y)
                        if d <= gun["range"] + BODY and (best is None or d < best[0]):
                            best = (d, f, gun)
                if best:
                    _, f, gun = best
                    f[1] -= hit(cfg, gun, f[0], me.level[gun["line"]]) * EFFICIENCY
                    u[2] = t + gun["cooldown"]
            for _ in range(me.elite):                       # 나는 특별 유닛은 늘 적을 따라다닌다고 본다
                live = [f for f in foes if f[1] > 0]
                if live:
                    f = live[0]; f[1] -= dps(cfg, cfg.roles["elite"]["id"], f[0]) * STEP / _build.FPS * EFFICIENCY
            for f in foes:
                if f[1] <= 0:
                    me.ore += r["foes"][f[0]]["ore"]
            foes = [f for f in foes if f[1] > 0]
            peak = max(peak, len(foes))
            if len(foes) >= r["stack_limit"]:
                return n - 1, peaks + [peak], me.ore, "stack"
            if n == last and not queue and not foes:
                return n, peaks + [peak], me.ore, "win"
        for u in me.units:
            u[2] = max(0, u[2] - frames)
        peaks.append(peak)
        if any(cfg.is_boss(f[0]) for f in foes):
            return n - 1, peaks, me.ore, "boss"
    return last, peaks, me.ore, "win"


@functools.lru_cache(None)
def _gun(key, role, air):
    return _CFG[key].gun(role, air)


_CFG = {}


def cfg_gun(cfg, role, air):
    _CFG[id(cfg)] = cfg
    return _gun(id(cfg), role, bool(air))


STYLES = {
    "예고를 보고 고름 + 좋은 자리": {},
    "예고를 보고 고름 + 아무 자리": {"place": "any"},
    "예고를 보고 고름 + 위쪽 언덕만": {"place": "top"},
    "아무 유닛 + 좋은 자리": {"buy": "any"},
    "아무 유닛 + 아무 자리": {"buy": "any", "place": "any"},
    "잘 고름 + 강화 안 함": {"upgrade": False},
    "잘 고름 + 라운드마다 운": {"luck": True},
}


def report(cfg, runs):
    last = len(cfg.rules["rounds"])
    styles = STYLES | {f"{cfg.theme['names'][r]}만 + 좋은 자리": {"buy": r} for r in cfg.shop}
    print(f"길 한 바퀴 {len(track()) / 32:.0f}칸, 설 수 있는 자리 {len(seats())}곳, 강화 계열 {len(cfg.lines())}개")
    print("\n유닛마다 닿는 길 (가장 좋은 자리 / 가운데값 / 가장 나쁜 자리)")
    for role in cfg.shop:
        c = sorted(cover(s, cfg.gun(role)["range"]) for s in seats())
        print(f"  {cfg.theme['names'][role]:<6} {c[-1]:5.0%} {statistics.median(c):5.0%} {c[0]:5.0%}")
    print("\n유닛 하나의 초당 피해, 값 100원당 (적의 크기마다)")
    for role, d in cfg.shop.items():
        print(f"  {cfg.theme['names'][role]:<6}", "  ".join(
            f"{f}:{dps(cfg, role, f) * 100 / d['price']:4.0f}" for f in cfg.rules["foes"]))
    result = {}
    with concurrent.futures.ProcessPoolExecutor(max_workers=3) as pool:
        for name, style in styles.items():
            result[name] = list(pool.map(functools.partial(_run, cfg, style), range(runs), chunksize=8))
    print(f"\n한 사람이 끝까지 깬 비율 ({runs}판)      깬 라운드 가운데값   쌓인 수 최고(라운드별 가운데값)")
    for name, rows in result.items():
        win = sum(x[0] == last for x in rows) / runs
        peak = [round(statistics.median(x[1][i] for x in rows if len(x[1]) > i)) for i in range(last)
                if any(len(x[1]) > i for x in rows)]
        why = {k: sum(x[3] == k for x in rows) for k in ("stack", "boss")}
        print(f"  {name:<22} {win:5.0%}   {statistics.median(x[0] for x in rows):4.1f}   {peak}  쌓여서 {why['stack']} 두목 {why['boss']}")
    # 여럿일 때: 길이 저마다 따로라 한 사람의 난이도는 같다. 넷이 앉았을 때의 결과를 묶어 센다.
    rng = random.Random(3)
    a, b = result["예고를 보고 고름 + 좋은 자리"], result["아무 유닛 + 좋은 자리"]
    print("\n앉은 사람 수마다 (잘하는 사람과 아무거나 사는 사람이 반반으로 섞여 앉을 때, 2000번 뽑기)")
    for seats_n in (1, 2, 3, 4):
        wins = [[rng.choice(rng.choice((a, b)))[0] == last for _ in range(seats_n)] for _ in range(2000)]
        print(f"  {seats_n}명: 모두 깸 {sum(map(all, wins)) / 2000:4.0%}   하나라도 깸 {sum(map(any, wins)) / 2000:4.0%}"
              f"   평균 {sum(map(sum, wins)) / 2000:.1f}명")
    return result


def _run(cfg, style, seed):
    return play(cfg, seed, **style)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=60)
    _build.add_options(ap)
    args = ap.parse_args()
    report(_build.load(args), args.runs)


if __name__ == "__main__":
    main()
