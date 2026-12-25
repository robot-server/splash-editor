#!/usr/bin/env python3
"""대강 적은 설계의 수치를 모의로 맞춘다. 구도, 유닛, 구역의 차례, 글은 건드리지 않는다.

    python3 tune.py 초안.json 맞춘것.json --seconds 60

값, 체력, 피해, 물결 간격과 마릿수를 정해진 폭 안에서 조금씩 바꿔 가며 "고른 유닛마다 깨는 시간이
고르고, 구역마다 걸리는 시간이 뒤로 갈수록 길어지고, 유닛마다 쓸모가 있는" 쪽으로 간다. 이미
맞춘 파일을 다시 넣으면 이어서 한다. 끝나면 recipe.py --check 로 통과하는지 본다.
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import sys
import time

import balance
import quality
import recipe

near = lambda v, step: max(step, round(v / step) * step)


def knobs(d) -> dict:
    """손잡이 → (가장 작게, 가장 크게). 1 이 초안 그대로다."""
    out = {"start": (.4, 2), "up": (.4, 2), "step": (.3, 2.2), "hero_price": (.5, 1.8), "hero_hp": (.7, 1.6),
           "hp_first": (.5, 1.6), "hp_last": (.4, 2.2), "hit_first": (.5, 1.5), "hit_last": (.4, 2), "reward": (.4, 2),
           "gate_first": (.4, 1.8), "gate_last": (.4, 1.6), "wall_first": (.5, 2), "wall_last": (.5, 3)}
    for k, s in d["roster"].items():
        out.update({f"price:{k}": (.5, 1.8), f"hp:{k}": (.6, 1.7), f"hit:{k}": (.7, 1.5)})
    for i in range(len(d["zones"])):
        out.update({f"every:{i}": (.7, 1.6), f"wave:{i}": (.5, 2), f"guards:{i}": (.5, 1.8)})
    return out


def turn(draft, x) -> dict:
    """초안에 손잡이를 돌린 설계"""
    d, last = copy.deepcopy(draft), max(1, len(draft["zones"]) - 1)
    v = lambda k: x.get(k, 1)
    d["start"]["ore"] = near(d["start"]["ore"] * v("start"), 50)
    for k, s in d["roster"].items():
        if s.get("price"):
            s["price"] = near(s["price"] * v("price:" + k), 50)
        for part in ("hp", "shields"):
            if s.get(part):
                s[part] = near(s[part] * v("hp:" + k), 10)
        if s.get("damage"):
            s["damage"] = near(s["damage"] * v("hit:" + k), 1)
    for h in d["heroes"].values():
        h["price"], h["hp"] = near(h["price"] * v("hero_price"), 100), min(9999, near(h["hp"] * v("hero_hp"), 50))
    for k in ("attack", "armor"):
        d["upgrades"][k].update(price=near(d["upgrades"][k]["price"] * v("up"), 10),
                                step=near(d["upgrades"][k]["step"] * v("step"), 5))
    first = {}
    for i, z in enumerate(d["zones"]):
        for r in (*z["wave"], *z["guards"]):
            first.setdefault(r, i)
        first.setdefault("gate." + z["gate"], i)
        z["every"] = min(20, max(4, round(z["every"] * v(f"every:{i}"))))
        z["reward"] = near(z["reward"] * v("reward"), 500) if z["reward"] else 0
        for part in ("wave", "guards"):
            z[part] = {r: near(n * v(f"{part}:{i}"), 1) for r, n in z[part].items()}
    mix = lambda a, b, i: v(a) + (v(b) - v(a)) * i / last
    for r, i in first.items():
        if r.startswith("gate."):
            g = d["gates"][r[5:]]
            g["hp"] = min(9999, near(g["hp"] * mix("gate_first", "gate_last", i), 100))
            g["armor"] = min(120, near(g["armor"] * mix("wall_first", "wall_last", i), 1))
            continue
        s = d["enemies"][r]
        for part in ("hp", "shields"):
            if s.get(part):
                s[part] = min(9999, near(s[part] * mix("hp_first", "hp_last", i), 10))
        if s.get("damage"):
            s["damage"] = near(s["damage"] * mix("hit_first", "hit_last", i), 1)
    return d


def score(d, stats) -> float:
    """낮을수록 좋다. 0 에 가까우면 바라던 흐름대로다."""
    lo, hi = d["rules"].get("minutes", [25, 75])
    goal, n = (lo * 1.2 + hi) / 2, len(d["zones"])
    want = [1 + .8 * i / max(1, n - 1) for i in range(n)]
    want = [goal * w / sum(want) for w in want]
    rows, out = balance.survey(d, stats, (1,), ("think",)), 0.0
    for r in rows:
        at = [0, *r["marks"]]
        gaps = [b - a for a, b in zip(at, at[1:])]
        out += abs(r["min"] - goal) / 10 if r["won"] else 14 + (n - len(gaps)) * 3
        out += sum(min(6, abs(g - w) / 2) for g, w in zip(gaps, want))
        got = r["crew"][0].bought
        out += 2 * (not any(k[0] == "hero" for k in got)) + 1.5 * max(0, 3 - len({k for k in got if k[0] == "unit"}))
    won = [r["min"] for r in rows if r["won"]]
    if len(won) == len(rows):
        out += 5 * max(0, max(won) / min(won) - 1.5)
    return out + 12 * sum(max(0, .65 - v) for v in quality.usefulness(d, stats).values())


def crowd(d, stats):
    """여럿이 해도 너무 빨리 끝나지 않는 가장 작은 인원 배율을 고른다."""
    lo, hi = d["rules"].get("minutes", [25, 75])
    full = d["players"]["humans"]
    for k in (.3, .4, .5, .6, .7, .8, .9, 1.0):
        d["rules"]["per_extra_player"] = k
        rows = balance.survey(d, stats, sorted({(full + 2) // 2, full} - {1}), ("think",))
        if all(r["won"] and lo * 1.05 <= r["min"] <= hi * .85 for r in rows):
            return k
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("draft")
    ap.add_argument("out")
    ap.add_argument("--seconds", type=float, default=50)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    try:
        raw, stats = recipe.read_json(a.draft), recipe.load_stats()
        ready = recipe.prepare(raw, stats)
        faults = quality.design_faults(ready, stats)
    except recipe.CliError as e:
        sys.exit(f"오류: {e}")
    if faults:
        sys.exit("수치를 맞추기 전에 고칠 것:\n  - " + "\n  - ".join(faults))
    rng, span, x = random.Random(a.seed), knobs(raw), {}
    best, end, n = score(ready, stats), time.time() + a.seconds, 0
    print(f"처음 점수 {best:.1f} (낮을수록 좋다)")
    while time.time() < end:
        y = dict(x)
        for k in rng.sample(list(span), rng.choice((1, 2, 3, 6))):
            lo, hi = span[k]
            y[k] = min(hi, max(lo, y.get(k, 1) + rng.gauss(0, (hi - lo) * .18)))
        got = score(turn(ready, y), stats)
        n += 1
        if got < best:
            best, x = got, y
    out = turn(raw, x)
    k = crowd(turn(ready, x), stats)
    if k is not None:
        out["rules"]["per_extra_player"] = k
    recipe.save_design(out, a.out)
    print(f"{n}번 바꿔 보고 점수 {best:.1f}. 인원 배율 {k if k is not None else '못 찾음(뒤 구역을 더 세게)'} → {a.out}")
    for r in balance.survey(recipe.prepare(out, stats), stats, (1,), ("think",)):
        print(f"  {r['team']:8} {'깸' if r['won'] else '못 깸'} {r['min']:.0f}분, 구역을 깬 때 {r['marks']}")


if __name__ == "__main__":
    main()
