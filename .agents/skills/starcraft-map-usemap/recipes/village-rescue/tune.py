#!/usr/bin/env python3
"""무리와 보스의 세기를 레벨에 맞춰 찾아 준다. 설계 파일은 고치지 않고 적을 값을 알려 준다.

    python3 tune.py 설계.json            # 무리마다 그 지역 level 에서 남는 체력, 보스마다 알맞은 hp·damage
    python3 tune.py 설계.json --write 새설계.json   # 적·보스의 hp·damage 를 찾은 값으로 바꾼 파일을 따로 쓴다

무엇에 맞출지는 설계가 정한다: 무리는 zones[].feel, 보스의 싸움 길이는 boss.seconds, 승률은 aim.hard 와 aim.players.
그 값들이 다르면 맵마다, 지역마다 다른 세기가 나온다.
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
import sys

import balance as B
import design as D

GOAL = {"쉬움": .94, "보통": .82, "어려움": .6, "아주 어려움": .33}      # 안내한 레벨로 간 보스전에서 바라는 승률


def pack_result(design, stats, zone, pack, tries=14):
    """그 지역의 level 로 혼자, 다 나은 채 싸웠을 때의 (승률, 남는 체력의 몫, 초, 얻는 경험치)."""
    wins, left, times, exp = 0, [], [], 0
    chain, level = D.order(design), {v["id"]: v["level"] for v in design["villages"]}
    for n in range(tries):
        run = B.Run(design, stats, B.picks(design, 1, n), seed=n)
        p = run.team[0]
        p.set_level(zone["level"])
        for v in design["villages"]:                    # 그 앞에서 구했을 마을의 동료
            if v["id"] in chain and level[v["id"]] < zone["level"]:
                for g in D.gives(v, "mate"):
                    p.join(design["mates"][g["id"]])
        for u, up in enumerate(design["promote"]):
            if p.exp >= up["exp"] and zone["level"] > level[up["village"]]:
                p.stage = [min(u + 1, len(c["stages"]) - 1) for c in p.band]
        before = p.exp
        won, secs, fell = run.battle([p], run.foes(pack["group"]), design["arenas"][zone["arena"]])
        wins += won
        times.append(secs)
        left.append(statistics.mean(0 if (0, k) in fell else p.left[k] for k in range(len(p.band))))
        exp = max(exp, p.exp - before)
    return wins / tries, statistics.mean(left), statistics.median(times), exp


def fit_foes(design, stats, rounds=14):
    """적마다 그 적이 앞장선 무리에서 zones[].feel 만큼 체력이 남게 hp 와 damage 를 함께 맞춘다."""
    for _ in range(rounds):
        moved = False
        for key, foe in design["foes"].items():
            got = [pack_result(design, stats, z, p)[1] - D.FEEL[z["feel"]] for z in design["zones"] for p in z["packs"] if p["mark"] == key]
            if not got or abs(statistics.mean(got)) <= .06:
                continue
            by = 1.09 if statistics.mean(got) > 0 else .93
            foe["hp"], moved = max(5, round(foe["hp"] * by)), True
            foe["damage"] = max(foe["damage"] + (1 if by > 1 else -1), 2) if foe["damage"] < 14 else round(foe["damage"] * by)
        if not moved:
            break


def scaled(boss, life, bite):
    return {**boss, "hp": max(1, min(9999, round(boss["hp"] * life))), "damage": max(1, round(boss["damage"] * bite)),
            **({"shields": min(9999, round(boss["shields"] * life))} if boss.get("shields") else {})}


def rate(design, stats, v, life, bite, tries=24):
    """aim.players 명이 갔을 때 (이기는 몫, 이길 때 걸린 초)."""
    d = copy.deepcopy(design)
    if v is None:
        d["final"]["bosses"] = [scaled(b, life, bite) for b in d["final"]["bosses"]]
        return B.trial(d, stats, None, d["final"]["level"], d["aim"]["players"], tries)[:2]
    w = next(x for x in d["villages"] if x["id"] == v["id"])
    w["boss"] = scaled(w["boss"], life, bite)
    return B.trial(d, stats, w, w["level"], d["aim"]["players"], tries)[:2]


def half(low, high, good, rounds=8):
    """good(값) 이 참인 가장 큰 값. 값이 클수록 어렵다고 본다."""
    for _ in range(rounds):
        mid = (low * high) ** .5
        low, high = (mid, high) if good(mid) else (low, mid)
    return low


def find(design, stats, v):
    """먼저 체력으로 싸움 길이를, 이어 피해로 승률을 맞춘다."""
    boss = v["boss"] if v else design["final"]["bosses"][0]
    want, goal = boss.get("seconds", 30 if v else 45), GOAL[design["aim"]["hard"]]
    if v is None and not design["final"].get("retry"):
        goal = min(.96, goal + .1)                      # 한 번뿐이라 조금 너그럽게
    def short(x):                                       # 한 판도 못 이기면 잰 초가 없다. 너무 긴 것으로 본다
        good, secs = rate(design, stats, v, x, .05, 10)
        return bool(good) and secs <= want
    life = half(.02, 20, short)
    return life, half(.05, 12, lambda x: rate(design, stats, v, life, x)[0] >= goal)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--write", help="찾은 값으로 바꾼 설계를 쓸 새 파일")
    ap.add_argument("--only", choices=("foes", "bosses"), help="무리만, 또는 보스만 맞춘다")
    a = ap.parse_args()
    design, stats = D.load(a.design), D.unit_stats()
    bad = D.shape(design) or D.core(design) or D.parts(design, stats)
    if bad:
        raise D.Rejected(bad)
    new = copy.deepcopy(design)
    if a.write and a.only != "bosses":
        fit_foes(new, stats)
        for k, s in new["foes"].items():
            print(f"  foes {k}: hp {design['foes'][k]['hp']} -> {s['hp']}, damage {design['foes'][k]['damage']} -> {s['damage']}")
        design = copy.deepcopy(new)
    print("무리 (그 지역의 level 로 혼자, 다 나은 채로 한 번)")
    for z in design["zones"]:
        for p in z["packs"]:
            win, left, secs, exp = pack_result(design, stats, z, p)
            off = left - D.FEEL[z["feel"]]
            hint = "  <- feel 보다 셉니다. 수를 줄이세요" if off < -.15 else "  <- feel 보다 약합니다. 수를 늘리세요" if off > .15 else ""
            print(f"  {z['id']:<10} {p['mark']:<10} 레벨 {z['level']:>2} {z['feel']}: 이김 {win:.0%}, 남는 체력 {left:.0%}, {secs:.0f}초, 경험치 {exp}{hint}")
    if a.only != "foes":
        print(f"보스 ({design['aim']['players']}인, {design['aim']['hard']}, 길이는 boss.seconds. 안 적었으면 마을 30초, 마지막 45초)")
        for k, v in enumerate(design["villages"]):
            life, bite = find(design, stats, v)
            b = new["villages"][k]["boss"] = scaled(v["boss"], life, bite)
            print(f"  {v['id']:<10} 레벨 {v['level']:>2}: 체력 {b['hp']}{' + 실드 ' + str(b['shields']) if b.get('shields') else ''}, damage {b['damage']}"
                  + ("  <- 체력이 끝까지 찼습니다. 더 길게 하려면 실드가 있는 보스나 rise, guard 를 쓰세요" if b["hp"] == 9999 else "")
                  + ("  <- 부하만으로도 이 난이도보다 셉니다. escort 나 summon 을 줄이세요" if bite < .06 or life < .03 else ""))
        if design.get("final"):
            life, bite = find(design, stats, None)
            new["final"]["bosses"] = [scaled(b, life, bite) for b in design["final"]["bosses"]]
            print(f"  마지막     레벨 {design['final']['level']:>2}: " + ", ".join(f"체력 {b['hp']} damage {b['damage']}" for b in new["final"]["bosses"]))
    if a.write:
        with open(a.write, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=1)
        print(f"{a.write} 에 썼습니다. 통과를 보장하지는 않으니 recipe.py --check 로 잽니다")
    for line in D.parts(new, stats):
        print("고칠 것: " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
