#!/usr/bin/env python3
"""무리와 보스의 세기를 레벨에 맞춰 찾아 준다. 설계 파일은 고치지 않고 적을 값을 알려 준다.

    python3 tune.py 설계.json            # 무리마다 그 지역 level 에서 남는 체력, 보스마다 알맞은 hp·damage
    python3 tune.py 설계.json --write 새설계.json   # 적·보스의 hp·damage 를 찾은 값으로 바꾼 파일을 따로 쓴다

무엇에 맞출지는 설계가 정한다: 무리는 zones[].feel, 보스의 싸움 길이는 boss.seconds, 승률은 aim.hard.
보스는 혼자일 때에 맞추고, 사람이 늘면 더 나오는 적(crowd)의 수로 절반과 가득을 맞춘다.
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


def hoped(design, v):
    """바라는 승률. 마지막 싸움이 한 번뿐이면 조금 너그럽게 잡는다."""
    goal = GOAL[design["aim"]["hard"]]
    return min(.96, goal + .1) if v is None and not design["final"].get("retry") else goal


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
    """혼자 갔을 때 (이기는 몫, 이길 때 걸린 초)."""
    d = copy.deepcopy(design)
    if v is None:
        d["final"]["bosses"] = [scaled(b, life, bite) for b in d["final"]["bosses"]]
        return B.trial(d, stats, None, d["final"]["level"], 1, tries)[:2]
    w = next(x for x in d["villages"] if x["id"] == v["id"])
    w["boss"] = scaled(w["boss"], life, bite)
    return B.trial(d, stats, w, w["level"], 1, tries)[:2]


def fit_crowd(design, stats, v):
    """사람이 늘면 더 나오는 적. 무엇을 몇 마리 보태야 3명과 6명의 승률이 저마다 바라는 것에 가까운지 찾는다."""
    goal, spot, best = hoped(design, v), v or design["final"], None
    full = D.limit(design, spot) - sum(n for _, n in spot.get("escort", []))
    kinds = [[[k, 1]] for k in design["foes"] if design["foes"][k]["unit"] not in {D.LURKER, D.BROOD} and not D.hides(design["foes"][k]["unit"]) and D.guns(stats, design["foes"][k]["unit"])["ground_weapon"] < 130]
    kinds += [[[k, n / sum(m for _, m in p["group"])] for k, n in p["group"]] for z in design["zones"] for p in z["packs"] if len(p["group"]) > 1 and "trap" not in p]

    def rate_of(rows, heads, tries=14):
        d = copy.deepcopy(design)
        w = next(x for x in d["villages"] if x["id"] == v["id"]) if v else d["final"]
        w["crowd"] = rows
        return B.trial(d, stats, w if v else None, w["level"], heads, tries)[0]

    def most(base, heads, least):
        """승률이 바라는 것에 가장 가까운 마릿수. 늘릴수록 어렵다고 보고 좁혀 간다."""
        low, high, got = least, full, {}
        rows = lambda n: [[k, round(x * n), round(x * n)] for k, x in base]
        while low <= high:
            mid = (low + high) // 2
            got[mid] = rate_of(rows(mid), heads)
            low, high = (mid + 1, high) if got[mid] >= goal else (low, mid - 1)
        for n in {k + e for k in list(got)[-2:] for e in (-1, 1)} - set(got):
            if least <= n <= full:
                got[n] = rate_of(rows(n), heads)
        n = min(got, key=lambda n: (round(abs(got[n] - goal), 2), -n))
        return n, got[n]
    for base in kinds:
        half, a = most(base, 3, 0)
        whole, b = most(base, 6, half)
        off = abs(a - goal) + abs(b - goal) + .01 * (half == 0) - .0005 * whole
        if best is None or off < best[0]:
            best = (off, [[k, round(x * half), max(round(x * half), round(x * whole))] for k, x in base if round(x * whole)], (a, b))
    return best


def thin(design, stats, v):
    """부하만으로 혼자에게 이미 벅차면 부하를 줄인다. 보스가 보스로 남을 때까지."""
    for share in (1, .7, .5, .35, .2):
        d = copy.deepcopy(design)
        w = next(x for x in d["villages"] if x["id"] == v["id"]) if v else d["final"]
        bosses = w["bosses"] if "bosses" in w else [w["boss"]]
        guard = any(D.trick(b, "guard") for b in bosses)
        if w.get("escort"):
            w["escort"] = [[k, max(int(guard), round(n * share))] for k, n in w["escort"]]
            w["escort"] = [row for row in w["escort"] if row[1]]
        for t in (t for b in bosses for t in b.get("tricks", []) if t.get("group")):
            t["group"] = [[k, max(1, round(n * share))] for k, n in t["group"]]
        life, bite = find(d, stats, w if v else None)
        most = max(d["foes"][k]["damage"] for k, _ in w["escort"]) if w.get("escort") else 0
        if round(bosses[0]["damage"] * bite) >= max(.9 * most, 5, .12 * bosses[0]["damage"]) and life > .03:
            break
    return d, life, bite


def half(low, high, good, rounds=8):
    """good(값) 이 참인 가장 큰 값. 값이 클수록 어렵다고 본다."""
    for _ in range(rounds):
        mid = (low * high) ** .5
        low, high = (mid, high) if good(mid) else (low, mid)
    return low


def find(design, stats, v):
    """먼저 체력으로 싸움 길이를, 이어 피해로 승률을 맞춘다."""
    boss = v["boss"] if v else design["final"]["bosses"][0]
    want, goal = boss.get("seconds", 30 if v else 45), hoped(design, v)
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
        print(f"보스 (혼자, {design['aim']['hard']}, 길이는 boss.seconds. 안 적었으면 마을 30초, 마지막 45초)")
        for k, v in enumerate(design["villages"]):
            design, life, bite = thin(design, stats, v)
            v = design["villages"][k]
            new["villages"][k] = copy.deepcopy(v)
            b = new["villages"][k]["boss"] = scaled(v["boss"], life, bite)
            print(f"  {v['id']:<10} 레벨 {v['level']:>2}: 체력 {b['hp']}{' + 실드 ' + str(b['shields']) if b.get('shields') else ''}, damage {b['damage']}"
                  + ("  <- 체력이 끝까지 찼습니다. 더 길게 하려면 실드가 있는 보스나 rise, guard 를 쓰세요" if b["hp"] == 9999 else "")
                  + ("  <- 부하만으로도 이 난이도보다 셉니다. escort 나 summon 을 줄이세요" if bite < .06 or life < .03 else ""))
            design["villages"][k]["boss"] = b
            _, crowd, got = fit_crowd(design, stats, design["villages"][k])
            design["villages"][k]["crowd"] = new["villages"][k]["crowd"] = crowd
            print(f"             더 나오는 적(3명, 6명) {crowd or '없음'}: " + ", ".join(f"{h}명 {g:.0%}" for h, g in zip((3, 6), got)))
        if design.get("final"):
            design, life, bite = thin(design, stats, None)
            new["final"] = copy.deepcopy(design["final"])
            new["final"]["bosses"] = [scaled(b, life, bite) for b in design["final"]["bosses"]]
            print(f"  마지막     레벨 {design['final']['level']:>2}: " + ", ".join(f"체력 {b['hp']} damage {b['damage']}" for b in new["final"]["bosses"]))
            design["final"]["bosses"] = new["final"]["bosses"]
            _, crowd, got = fit_crowd(design, stats, None)
            new["final"]["crowd"] = crowd
            print(f"             더 나오는 적(3명, 6명) {crowd or '없음'}: " + ", ".join(f"{h}명 {g:.0%}" for h, g in zip((3, 6), got)))
    if a.write:
        with open(a.write, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=1)
        print(f"{a.write} 에 썼습니다. 통과를 보장하지는 않으니 recipe.py --check 로 잽니다")
    for line in D.parts(new, stats):
        print("고칠 것: " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
