#!/usr/bin/env python3
"""무리와 보스의 세기를 레벨에 맞춰 찾아 준다. 설계 파일은 고치지 않고 적을 값을 알려 준다.

    python3 tune.py 설계.json            # 무리마다 그 지역 level 에서의 승률과 남는 체력, 보스마다 알맞은 hp·damage
    python3 tune.py 설계.json --write 새설계.json   # 적·보스의 hp·damage 와 crowd, swarm 을 찾은 값으로 바꾼 파일을 따로 쓴다
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import statistics
import sys

import balance as B
import design as D

GOAL, LAST = .82, .97         # 안내한 레벨에서 바라는 승률: 다시 할 수 있는 보스, 한 번뿐인 마지막 싸움


def pack_result(design, stats, zone, pack, level, tries=14):
    """그 레벨로 다 나은 채 싸웠을 때의 (승률, 남는 체력의 몫, 초, 얻는 경험치)."""
    wins, left, times, exp = 0, [], [], 0
    for n in range(tries):
        run = B.Run(design, stats, B.picks(design, 1, n), seed=n)
        p = run.team[0]
        p.set_level(level)
        up, chain = design["promote"], D.order(design)
        if p.exp >= up["exp"] and design["villages"] and zone["level"] > next(v["level"] for v in design["villages"] if v["id"] == up["village"]):
            p.stage = [1, 1]
        before = p.exp
        won, secs, fell = run.battle([p], run.foes(pack["group"]), design["arena"]["size"])
        wins += won
        times.append(secs)
        left.append(statistics.mean(0 if (0, k) in fell else p.left[k] for k in (0, 1)))
        exp = max(exp, p.exp - before)
    return wins / tries, statistics.mean(left), statistics.median(times), exp


def fit_foes(design, stats, rounds=14):
    """적마다 그 적이 앞장선 무리에서 체력이 55~65% 남게 hp 와 damage 를 함께 맞춘다."""
    for _ in range(rounds):
        moved = False
        for key, foe in design["foes"].items():
            got = [pack_result(design, stats, z, p, z["level"], 14) for z in design["zones"] for p in z["packs"] if p["mark"] == key]
            if not got:
                continue
            left = statistics.mean(g[1] for g in got)
            if .54 <= left <= .66:
                continue
            by = 1.09 if left > .66 else .93
            foe["hp"], foe["damage"], moved = round(foe["hp"] * by), max(foe["damage"] + (1 if by > 1 else -1), 4) if foe["damage"] < 14 else round(foe["damage"] * by), True
        if not moved:
            break


def scaled(boss, life, bite):
    return {**boss, "hp": max(1, min(9999, round(boss["hp"] * life))), "damage": max(1, round(boss["damage"] * bite)),
            **({"shields": min(9999, round(boss["shields"] * life))} if boss.get("shields") else {})}


def rate(design, stats, v, life, bite, tries=28):
    """(이기는 몫, 이길 때 걸린 초). 약하게 물려도 지는 짝이 있으면 초는 이긴 판만 센다."""
    d = copy.deepcopy(design)
    if v is None:
        d["final"]["bosses"] = [scaled(b, life, bite) for b in d["final"]["bosses"]]
        return B.trial(d, stats, None, d["final"]["level"], 1, tries)
    w = next(x for x in d["villages"] if x["id"] == v["id"])
    w["boss"] = scaled(w["boss"], life, bite)
    return B.trial(d, stats, w, w["level"], 1, tries)


def half(low, high, good, rounds=8):
    """good(값) 이 참인 가장 큰 값. 값이 클수록 어렵다고 본다."""
    for _ in range(rounds):
        mid = (low * high) ** .5
        low, high = (mid, high) if good(mid) else (low, mid)
    return low


def find(design, stats, v):
    """먼저 체력으로 싸움 길이를, 이어 피해로 승률을 맞춘다. 첫 보스는 짧게 끝낸다."""
    want = 45 if not v else 26 if v["id"] == D.order(design)[0] else 34
    life = half(.05, 20, lambda x: rate(design, stats, v, x, .05)[1] <= want)
    if v:
        return life, half(.05, 12, lambda x: rate(design, stats, v, life, x)[0] >= GOAL)

    def fair(x):                                    # 한 번뿐이라 승률에 더해, 늘 지는 짝도 없어야 한다
        d = copy.deepcopy(design)
        d["final"]["bosses"] = [scaled(b, life, x) for b in d["final"]["bosses"]]
        return rate(design, stats, v, life, x)[0] >= LAST and not B.doomed(d, stats)
    return life, half(.05, 12, fair) * .95


def crowd(design, stats):
    """사람 수마다 (보스 체력의 %, 부하의 배수). 싸움 길이는 1인과 비슷하게, 승률은 9할쯤이 되게 맞춘다."""
    n, d = design["players"], copy.deepcopy(design)
    spots = [*design["villages"], None]
    base = [B.trial(d, stats, v, (v or d["final"])["level"], 1, 14)[1] for v in spots]
    life, swarm = [1.0], [1.0]
    most = max([sum(m for _, m in v.get("escort", [])) for v in [*design["villages"], design["final"]]] + [1])
    room = max(1, int((D.HORDE // n) / most * 10) / 10)       # 꽉 찬 인원에서도 다 합쳐 HORDE 마리를 안 넘게
    for heads in range(2, n + 1):
        by, more = float(heads) * .85, 1.0 + .4 * (heads - 1)
        for _ in range(8):
            d["swarm"] = [1] + [more] * (n - 1)
            d["crowd"] = [100] * n
            for old, new in zip([v["boss"] for v in design["villages"]] + design["final"]["bosses"], [v["boss"] for v in d["villages"]] + d["final"]["bosses"]):
                new["hp"], new["shields"] = old["hp"] * design["crowd"][0] / 100 * by, old.get("shields", 0) * design["crowd"][0] / 100 * by
            got = [B.trial(d, stats, v, (v or d["final"])["level"], heads, 8) for v in [*d["villages"], None]]
            wins = min(w for w, _ in got)           # 가장 어려운 곳에 맞춘다
            slow = statistics.mean(t / b for (w, t), b in zip(got, base) if w and b) if any(w for w, _ in got) else 2
            by = max(1, by * (1 / slow) ** .6)
            more = min(room, max(1, more * (1.15 if wins > .93 else .87 if wins < .8 else 1)))
        life.append(max(life[-1], by))
        swarm.append(max(swarm[-1], int(more * 10) / 10))
    return [round(x * 100 / life[-1]) for x in life[:-1]] + [100], swarm


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--write", help="보스 값을 바꾼 설계를 쓸 새 파일")
    a = ap.parse_args()
    design, stats = D.load(a.design), D.unit_stats()
    design["swarm"] = [1] * design["players"]       # 새로 찾을 값이다
    bad = D.core(design) + D.parts(design, stats) if design.get("text") else []
    if bad:
        raise D.Rejected(bad)
    new = copy.deepcopy(design)
    if a.write:
        fit_foes(new, stats)
        for k, s in new["foes"].items():
            print(f"  foes {k}: hp {design['foes'][k]['hp']} -> {s['hp']}, damage {design['foes'][k]['damage']} -> {s['damage']}")
        design = copy.deepcopy(new)
    print("무리 (그 지역의 level 에서, 다 나은 채로 한 번)")
    for z in design["zones"]:
        for p in z["packs"]:
            win, left, secs, exp = pack_result(design, stats, z, p, z["level"])
            note = "" if win >= B.PASS["pack"][0] and B.PASS["pack"][1] <= left <= B.PASS["pack"][2] else \
                "  <- 너무 셉니다. 수나 damage 를 줄이세요" if win < B.PASS["pack"][0] or left < B.PASS["pack"][1] else "  <- 너무 약합니다. 수나 damage 를 늘리세요"
            print(f"  {z['id']:<10} {p['mark']:<10} 레벨 {z['level']:>2}: 이김 {win:.0%}, 남는 체력 {left:.0%}, {secs:.0f}초, 경험치 {exp}{note}")
    print("보스 (안내한 level 에서 혼자 8할쯤 이기고, 35초쯤 걸리는 값)")
    share = design["crowd"][0] / 100
    for k, v in enumerate(design["villages"]):
        life, bite = find(design, stats, v)
        b = new["villages"][k]["boss"] = scaled(v["boss"], life, bite)
        print(f"  {v['id']:<10} 레벨 {v['level']:>2}: 1인 체력 {b['hp'] * share:.0f}, damage {b['damage']}")
    life, bite = find(design, stats, None)
    new["final"]["bosses"] = [scaled(b, life, bite) for b in design["final"]["bosses"]]
    print(f"  마지막     레벨 {design['final']['level']:>2}: " + ", ".join(f"1인 체력 {b['hp'] * share:.0f} damage {b['damage']}" for b in new["final"]["bosses"]))
    if design["players"] > 1:
        new["crowd"], new["swarm"] = crowd(new, stats)
        bosses = [v["boss"] for v in new["villages"]] + new["final"]["bosses"]
        # 1인의 체력은 그대로 두고 여럿의 몫만 늘린다. 9999 를 넘으면 여럿의 몫을 줄인다
        least = math.ceil(max(max(b["hp"], b.get("shields", 0)) for b in bosses) * share / 9999 * 100)
        new["crowd"] = [max(least, c) for c in new["crowd"]]
        for b in bosses:
            b.update(scaled(b, 100 / new["crowd"][0] * share, 1))
        print(f"  crowd {new['crowd']}, swarm {new['swarm']}, 그때의 hp " + ", ".join(str(b["hp"]) for b in bosses))
    if a.write:
        with open(a.write, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=1)
        print(f"{a.write} 에 썼습니다. 통과를 보장하지는 않으니 recipe.py --check 로 잽니다")
    for line in D.parts(new, stats):
        print("고칠 것: " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
