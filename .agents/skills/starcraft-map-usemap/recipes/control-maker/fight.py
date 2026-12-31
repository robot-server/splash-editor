#!/usr/bin/env python3
"""혼자 하는 판의 난이도 어림: 예산으로 짤 수 있는 부대를 두루 붙여 보고 몇 가지가 이기는지 센다.

    python3 fight.py 설계.json [--board 3]

게임 엔진이 아니다. 길막·장애물·탐지는 넣지 않았고 마법은 아주 거칠다. 판끼리 견주는 데만 쓴다.
능력치는 설치본의 표를, 이동 속도와 사거리는 units.json 의 값을 쓴다. 피해는 방어를 뺀 뒤
폭발형·진동형과 상대 크기의 배율을 곱한다.
"""
from __future__ import annotations

import functools
import json
import math
import os
import random
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

from ground import scmap

DT, FPS = 6, 23.8            # 한 걸음의 프레임 수, 가장 빠름의 1초
UNIT_TIME = scmap.GAME_TIME_UNIT
MECH = {"Terran Vulture", "Terran Goliath", "Terran Siege Tank (Tank Mode)", "Protoss Dragoon", "Protoss Reaver",
        "Terran Wraith", "Terran Battlecruiser", "Terran Valkyrie", "Protoss Scout", "Protoss Corsair"}
SPLASH = {"Terran Firebat": 28, "Protoss Archon": 24, "Terran Siege Tank (Tank Mode)": 40, "Zerg Lurker": 40,
          "Terran Valkyrie": 40, "Protoss Corsair": 40, "Zerg Mutalisk": 20, "Protoss Reaver": 40}
AIR_COOLDOWN = {"Terran Goliath": 22, "Terran Wraith": 22, "Terran Valkyrie": 64, "Protoss Scout": 22, "Protoss Corsair": 8}
DUG = {"Terran Siege Tank (Tank Mode)": (70, 384, 75), "Zerg Lurker": (20, 192, 37)}   # 자리 잡고 쏠 때: 피해, 사거리, 쿨
FACTOR = {1: (0, .5, .75, 1), 2: (0, 1, .5, .25), 3: (0, 1, 1, 1), 0: (0, 1, 1, 1)}  # 폭발, 진동, 일반


@functools.lru_cache(maxsize=1)
def raw_table() -> dict:
    return json.loads(subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                                     capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout)


@functools.lru_cache(maxsize=1)
def by_name() -> dict:
    return {row["name"]: row | {"id": int(n)} for n, row in raw_table().items()}


def table(facts: dict) -> dict:
    """유닛마다 체력과, 땅·하늘을 쏘는 무기 (피해, 횟수, 피해 종류, 쿨, 사거리). 못 쏘면 None."""
    raw, out = raw_table(), {}
    for name, f in facts.items():
        row = by_name()[name]
        turret, guns = raw.get(str(row["subunit1"]), row), []
        for kind in ("ground", "air"):
            gun = next((g for g in (row, turret) if g[f"{kind}_weapon"] < 130 and g[f"{kind}_damage"]), None)
            guns.append(gun and (gun[f"{kind}_damage"], max(1, gun[f"{kind}_hits"] or 1), gun[f"{kind}_dmg_type"],
                                 (AIR_COOLDOWN.get(name) if kind == "air" else None) or gun["ground_cooldown"] or 1,
                                 gun[f"{kind}_range"] + f["reach"]))
        if name == "Protoss Reaver":
            guns = [(100, 1, 3, 60, 256), None]
        if name == "Zerg Zergling":
            guns[0] = (*guns[0][:3], 6, guns[0][4])      # 아드레날린
        out[name] = {"hp": row["hp"], "sh": row["shields"], "armor": row["armor"], "size": row["size"], "guns": guns,
                     "speed": f["speed"], "radius": f["body"], "flyer": f.get("flyer", False)}
    return out


class One:
    """유닛 하나."""

    def __init__(self, name: str, row: dict, x: float, hand: bool, rng):
        self.__dict__.update(row)
        self.name, self.hand = name, hand
        self.x, self.y = x + rng.uniform(-90, 90), rng.uniform(-110, 110)
        self.full, self.ready, self.stim, self.locked = self.hp + self.sh, 0, 0, False
        self.splash = SPLASH.get(name, 0)
        self.cast, self.juice = name in ("Protoss High Templar", "Zerg Defiler", "Terran Ghost"), 400
        self.drug = name in ("Terran Marine", "Terran Firebat")
        self.flesh = self.drug or name in ("Terran Medic", "Terran Ghost")
        self.dug = hand and name in DUG
        if self.dug:
            hit, reach, cool = DUG[name]
            self.guns = [(hit, 1, self.guns[0][2], cool, reach), None]
            self.speed = 0 if name != "Zerg Lurker" else self.speed
        elif name == "Zerg Lurker":
            self.guns = [None, None]                     # 땅에 들어가지 않은 러커는 쏘지 못한다
        self.reach = max((g[4] for g in self.guns if g), default=0)
        self.long = self.reach > 60


def gap(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def hurt(foe: One, amount: float, factor) -> None:
    took = min(foe.sh, amount)
    foe.sh -= took
    if amount > took:
        foe.hp -= max(.5, (amount - took - foe.armor) * factor[foe.size])


def cast(me: One, foes: list, swarms: list) -> None:
    """마법은 사거리 9칸 안에 적이 모였을 때 한 번 쓴다."""
    near = [f for f in foes if gap(me, f) < 288 and not f.locked]
    if me.name == "Terran Ghost":
        near = [f for f in near if f.name in MECH]
    if not near:
        return
    if me.name == "Terran Ghost":
        near[0].locked, me.cast = True, False
        return
    groups = [[f for f in near if gap(f, c) < 56] for c in near]
    best = max(groups, key=len)
    if me.name == "Zerg Defiler":
        mid = near[groups.index(best)]
        swarms.append((mid.x, mid.y))
        me.cast = False
    elif len(best) >= 3 or len(near) == len(foes):
        for f in best:
            hurt(f, 112, FACTOR[0])
        me.cast = False


def turn(mine: list, foes: list, swarms: list) -> None:
    army = [u for u in mine if u.reach]
    for me in mine:
        me.stim -= DT
        me.ready -= DT * (2 if me.stim > 0 else 1)
        foes = [f for f in foes if f.hp > 0]
        if not foes:
            return
        if me.locked or me.hp <= 0:
            continue
        if me.hand and me.cast:
            cast(me, foes, swarms)
        if not me.reach:                                  # 메딕과 마법 유닛은 부대 가운데를 따라간다
            if me.name == "Terran Medic" and me.juice > 0:
                sick = [u for u in mine if u.flesh and u is not me and 0 < u.hp < u.full and gap(u, me) < 110]
                if sick:
                    worst = min(sick, key=lambda u: u.hp - u.full)
                    gain = min(worst.full - worst.hp, 14 / FPS * DT)
                    worst.hp += gain
                    me.juice -= gain
            if army:
                go(me, sum(u.x for u in army) / len(army), sum(u.y for u in army) / len(army), 1, 40)
            continue
        dist = {id(f): gap(me, f) for f in foes}
        can = [f for f in foes if me.guns[f.flyer]]
        near = min(can or foes, key=lambda f: dist[id(f)])
        aims = [f for f in can if dist[id(f)] - me.radius - f.radius <= me.guns[f.flyer][4]
                and not (me.dug and me.speed == 0 and dist[id(f)] < 64)
                and not (me.long and not f.flyer and any(math.hypot(f.x - x, f.y - y) < 100 for x, y in swarms))]
        aim = None
        if aims:
            aim = min(aims, key=(lambda f: f.hp + f.sh + 1000 * f.locked) if me.hand else (lambda f: dist[id(f)]))
        if me.hand and me.drug and aims and me.stim <= 0 and me.hp > 25:
            me.hp, me.stim = me.hp - 10, 220
        if aim and me.ready <= 0:
            damage, hits, kind, me.ready, _ = me.guns[aim.flyer]
            for _ in range(hits):
                hurt(aim, damage, FACTOR[kind])
            if me.splash:
                for f in foes:
                    if f is not aim and f.flyer == aim.flyer and gap(f, aim) < me.splash:
                        hurt(f, damage * .5, FACTOR[kind])
        if me.hand:
            threat = near.guns[me.flyer][4] if near.guns[me.flyer] else 0
            close, reach = dist[id(near)], threat + near.radius + me.radius
            kite = me.long and not me.dug and me.reach > threat + 24 and me.ready > DT and close < me.reach * .8 + 20
            weak = not me.dug and me.hp + me.sh < .3 * me.full and close < reach + 30 and me.ready > DT and len(mine) > 2
            if kite or weak:
                go(me, near.x, near.y, -1)
                continue
        if not aim:
            go(me, near.x, near.y, 1)
    for i, a in enumerate(mine):                        # 서로 겹치지 않게 민다
        for b in mine[i + 1:]:
            if a.flyer == b.flyer and abs(a.x - b.x) < 52 and abs(a.y - b.y) < 52:
                d = max(1, gap(a, b))
                lap = a.radius + b.radius - d
                if lap > 0:
                    dx, dy = (a.x - b.x) / d * lap * .35, (a.y - b.y) / d * lap * .35
                    if a.speed:
                        a.x, a.y = a.x + dx, a.y + dy
                    if b.speed:
                        b.x, b.y = b.x - dx, b.y - dy
    for u in mine:
        u.x, u.y = min(640, max(-640, u.x)), min(300, max(-300, u.y))


def go(me: One, x: float, y: float, sign: int, stop: float = 0) -> None:
    d = math.hypot(x - me.x, y - me.y)
    if d > stop:
        step = sign * me.speed * (1.5 if me.stim > 0 else 1) * DT / max(1, d)
        me.x, me.y = me.x + (x - me.x) * step, me.y + (y - me.y) * step


def fight(mine: dict, foe: dict, stats: dict, seed: int, hand: bool, limit: float, apart: float) -> tuple[bool, float]:
    """이 부대로 적을 다 잡았는지와 걸린 초. 시간이 다 되면 못 깬 것이다. apart 는 두 자리의 거리(타일)."""
    rng, swarms, t = random.Random(seed), [], 0
    x = min(apart, 34) * 16
    us = [One(u, stats[u], -x, hand, rng) for u, n in mine.items() for _ in range(n)]
    them = [One(u, stats[u], x, False, rng) for u, n in foe.items() for _ in range(n)]
    able = lambda a, b: any(u.guns[f.flyer] for u in a for f in b) or any(u.cast for u in a)
    while t / FPS < limit and us and them and able(us, them):
        for a, b in rng.sample([(us, them), (them, us)], 2):
            turn(a, b, swarms)
        us, them = [u for u in us if u.hp > 0], [u for u in them if u.hp > 0]
        t += DT
    return not them, t / FPS


# --- 예산으로 짤 수 있는 부대 ---

def cost(design: dict, facts: dict, army: dict) -> float:
    """부대의 값. 두 마리씩 나오는 유닛은 두 마리에 그 값이다. 러커는 히드라 값이 더 든다."""
    price = design["roster"]
    one = lambda u: price[u] / facts[u].get("brood", 1) + (one(facts[u]["from"]) if facts[u]["from"] in facts else 0)
    return sum(math.ceil(n / facts[u].get("brood", 1)) * facts[u].get("brood", 1) * one(u) for u, n in army.items())


def buy(design: dict, facts: dict, parts: dict, purse: float) -> dict:
    """예산을 비율(parts)대로 나눠 산다. 정원(cap)을 넘지 않는다."""
    cap, out = design["rules"]["cap"], {}
    for u, share in parts.items():
        lot = facts[u].get("brood", 1)
        n = int(purse * share // cost(design, facts, {u: lot})) * lot
        out[u] = n
    while sum(out.values()) > cap:
        big = max(out, key=out.get)
        out[big] -= 1
    return {u: n for u, n in out.items() if n}


def candidates(design: dict, facts: dict, purse: float, seed: int, most: int = 40) -> list[dict]:
    """한 종류로만, 두 종류로, 세 종류로 짠 부대."""
    fighters = [u for u in design["roster"] if not facts[u].get("support")]
    helpers = [u for u in design["roster"] if facts[u].get("support")]
    rng, out = random.Random(seed), [{u: 1.} for u in fighters]
    pairs = [{a: .6, b: .4} for a in fighters for b in fighters if a != b] + [{a: .8, b: .2} for a in fighters for b in helpers]
    out += rng.sample(pairs, min(len(pairs), most * 2 // 3))
    for _ in range(most // 3):
        if len(design["roster"]) >= 3:
            a, b = rng.sample(fighters, 2)
            c = rng.choice([u for u in design["roster"] if u not in (a, b)])
            out.append({a: .5, b: .3, c: .2})
    armies = []
    for parts in out:
        army = buy(design, facts, parts, purse)
        if army and army not in armies and any(not facts[u].get("support") for u in army):
            armies.append(army)
    return armies


def study(job: tuple) -> dict:
    """판 하나를 잰다. best 가장 나은 부대들의 승률, share 이기는 부대의 비율, blind 아무 부대나 뽑아 어택땅한 승률,
    single[유닛] 한 종류로만 했을 때 승률, seconds 이긴 싸움의 평균 초."""
    design, facts, n = job
    board, stats = design["solo"]["boards"][n - 1], table(facts)
    ground = design["grounds"][board["ground"] - 1]
    limit = design["rules"]["fight"] * UNIT_TIME
    apart = math.dist(ground["a"], ground["b"])
    run = lambda army, seeds, hand: [fight(army, board["foe"], stats, s, hand, limit, apart) for s in seeds]
    rate = lambda got: sum(w for w, _ in got) / len(got)
    armies = candidates(design, facts, board["purse"], n)
    first = [(rate(run(a, (0, 1), True)), a) for a in armies]
    ranked = sorted(first, key=lambda x: -x[0])
    top = sorted(((rate(got := run(a, range(2, 8), True)), a, got) for _, a in ranked[:6]), key=lambda x: -x[0])[:3]
    blind = [rate(run(a, (9,), False)) for a in armies]
    single = {next(iter(a)): r for r, a in first if len(a) == 1}
    times = [s for _, _, got in top for w, s in got if w]
    return {"board": n, "best": sum(r for r, _, _ in top) / len(top), "army": top[0][1], "share": sum(r >= .5 for r, _ in first) / len(first),
            "blind": sum(blind) / len(blind), "single": single, "winners": [a for r, a in first if r >= .5],
            "seconds": sum(times) / len(times) if times else limit}


def measure(design: dict, units: dict, only=None) -> list[dict]:
    facts = {u: units["units"][u] for u in design["roster"]}
    jobs = [(design, facts, n) for n in range(1, len(design["solo"]["boards"]) + 1) if not only or n in only]
    raw_table()
    if len(jobs) == 1:
        return [study(jobs[0])]
    with ProcessPoolExecutor(2) as pool:                 # 다른 일과 함께 도는 컴퓨터라 둘까지만
        return list(pool.map(study, jobs))


def tune(job: tuple) -> list[str]:
    """판 하나의 예산을 바꿔 가며 잰다."""
    design, facts, n = job
    foe, out = design["solo"]["boards"][n - 1]["foe"], []
    for k in (.6, .7, .8, .95, 1.1):
        purse = round(cost(design, facts, foe) * k / 25) * 25
        boards = [b | {"purse": purse} if i == n else b for i, b in enumerate(design["solo"]["boards"], 1)]
        r = study((design | {"solo": {"boards": boards}}, facts, n))
        out.append(f"    예산 {purse}: 잘하면 {100 * r['best']:.0f}%, 이기는 부대 {100 * r['share']:.0f}%, 아무거나 어택땅 {100 * r['blind']:.0f}%")
    return out


def clear_chance(rates: list[float], lives: int) -> float:
    """판마다의 승률이 이럴 때 목숨 안에 모든 판을 깨는 확률. 못 깨면 목숨을 잃고 같은 판을 다시 한다."""
    left = {lives: 1.}
    for p in rates:
        nxt: dict = {}
        for n, q in left.items():
            for k in range(n):                           # k 번 지고 깬다
                nxt[n - k] = nxt.get(n - k, 0) + q * (1 - p) ** k * p
        left = nxt
    return sum(left.values())


def party(design: dict, people: int, games: int = 400) -> tuple[float, float, float]:
    """여럿이 할 때의 어림: (가운데 차례 수, 분, 차례를 다 써서 끝난 비율). 만든 사람은 80%, 남은 45~75% 로 깬다고 본다."""
    r, turns, long = design["rules"], [], 0
    for seed in range(games):
        rng, lives, turn_no, maker = random.Random(seed), [design["rules"]["lives"]] * people, 0, -1
        while sum(n > 0 for n in lives) > 1 and turn_no < r["max_turns"]:
            maker = next(k % people for k in range(maker + 1, maker + 1 + people) if lives[k % people])
            turn_no += 1
            hard = rng.uniform(.45, .75)
            ok = [rng.random() < (.8 if k == maker else hard) for k in range(people)]
            if any(o and n for o, n in zip(ok, lives)):
                lives = [n if o else max(0, n - 1) for o, n in zip(ok, lives)]
            else:
                lives[maker] -= 1
        long += sum(n > 0 for n in lives) > 1
        turns.append(turn_no)
    mid = sorted(turns)[len(turns) // 2]
    return mid, mid * turn_minutes(design), long / games


def turn_minutes(design: dict) -> float:
    """한 차례에 걸리는 분. 만드는 시간은 다 쓰지 않는다고 보고 4분의 3, 싸움은 3분의 2로 센다."""
    r = design["rules"]
    return (r["make"] * .75 + r["ready"] + r["fight"] * .67 + r["rest"]) * UNIT_TIME / 60


def main() -> None:
    import argparse
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--board", type=int, action="append", help="이 번호의 판만")
    ap.add_argument("--tune", action="store_true", help="판마다 예산을 바꿔 가며 잰다")
    args = ap.parse_args()
    design, units = recipe.load(args.design)
    names = design["text"]["names"]
    if args.tune:
        facts, boards = {u: units["units"][u] for u in design["roster"]}, design["solo"]["boards"]
        picks = args.board or range(1, len(boards) + 1)
        raw_table()
        with ProcessPoolExecutor(2) as pool:
            for n, lines in zip(picks, pool.map(tune, [(design, facts, n) for n in picks])):
                print(f"{n}번 {boards[n - 1]['name']} (지금 {boards[n - 1]['purse']})", *lines, sep="\n", flush=True)
        return
    say = lambda army: " + ".join(f"{names[u]} {n}" for u, n in army.items())
    for r in measure(design, units, args.board):
        b = design["solo"]["boards"][r["board"] - 1]
        print(f"{r['board']}번 {b['name']} (적 {say(b['foe'])}, 예산 {b['purse']}): 잘하면 {100 * r['best']:.0f}%, 이기는 부대 {100 * r['share']:.0f}%, "
              f"아무거나 어택땅 {100 * r['blind']:.0f}%, {r['seconds']:.0f}초")
        print("    가장 나은 부대:", say(r["army"]), "| 한 종류로 이기는 것:", ", ".join(names[u] for u, v in r["single"].items() if v >= .5) or "없음")


if __name__ == "__main__":
    main()
