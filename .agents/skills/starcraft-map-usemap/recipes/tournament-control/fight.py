#!/usr/bin/env python3
"""부대 균형 어림: 조합마다 두 부대를 붙여 보고, 손을 쓰는 쪽이 정말 유리한지 잰다.

    python3 fight.py 설계.json [--games 10] [--card 3] [--tune]

게임 엔진이 아니다. 길막·장애물·수송·탐지는 넣지 않았고 마법은 아주 거칠다. 조합끼리
견주는 데만 쓴다. 능력치는 설치본의 표를, 이동 속도와 사거리는 units.json 의 값을 쓴다.
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import random
import subprocess

import engine
import kinds
import layout
import scmap
import unit_facts

DT = 4                                          # 한 걸음의 프레임 수 (가장 빠름에서 1초 = 23.8프레임)
FPS = 23.8
MECH = {"Terran Vulture", "Terran Goliath", "Terran Siege Tank (Tank Mode)", "Protoss Dragoon",
        "Terran Wraith", "Terran Battlecruiser", "Terran Valkyrie", "Protoss Scout", "Protoss Corsair"}
SPLASH = {"Terran Firebat": 28, "Protoss Archon": 24, "Terran Siege Tank (Tank Mode)": 40, "Zerg Lurker": 40,
          "Terran Valkyrie": 40, "Protoss Corsair": 40, "Zerg Mutalisk": 20}
AIR_COOLDOWN = {"Terran Goliath": 22, "Terran Wraith": 22, "Terran Valkyrie": 64, "Protoss Scout": 22,
                "Protoss Corsair": 8}                 # CLI 의 표에 없다. 나머지는 지상과 같다
DUG = {"Terran Siege Tank (Tank Mode)": (70, 384, 75), "Zerg Lurker": (20, 192, 37)}   # 자리를 잡고 쏠 때: 피해, 사거리, 쿨
FACTOR = {1: (0, .5, .75, 1), 2: (0, 1, .5, .25), 3: (0, 1, 1, 1), 0: (0, 1, 1, 1)}  # 폭발, 진동, 일반


@functools.lru_cache(maxsize=1)
def raw_table() -> dict:
    return json.loads(subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                                     capture_output=True, check=True).stdout)


def table(units: dict) -> dict:
    """유닛마다 체력과, 땅·하늘을 쏘는 무기 (피해, 횟수, 피해 종류, 쿨, 사거리). 못 쏘면 None."""
    raw, out, stats = raw_table(), {}, units.get("stats", {})
    attack, armor = (units.get("levels", {}).get(k, 0) for k in ("attack", "armor"))
    for name, facts in units["fighters"].items():
        row = next(r for r in raw.values() if r["name"] == name)
        turret = raw.get(str(row["subunit1"]), row)
        guns = []
        for kind in ("ground", "air"):
            gun = next((g for g in (row, turret) if g[f"{kind}_weapon"] < 130 and g[f"{kind}_damage"]), None)
            guns.append(gun and (stats.get(name, {}).get("damage", gun[f"{kind}_damage"]) + attack * gun[f"{kind}_bonus"], max(1, gun[f"{kind}_hits"] or 1), gun[f"{kind}_dmg_type"],
                                 (AIR_COOLDOWN.get(name) if kind == "air" else None) or gun["ground_cooldown"] or 1, gun[f"{kind}_range"] + facts["reach"]))
        if name not in kinds.own_table():         # 공용 표에서 온 유닛: 탄이 든 무기와 하늘 무기의 간격까지 안다
            far = [unit_facts.gun(name, k) for k in ("ground", "air")]
            guns = [new and (old[0] if old else new["damage"] + attack * new["bonus"], new["hits"] * (facts.get("hangar", 1) if "Carrier" in name else 1),
                             new["type"], new["cooldown"], new["range"] + facts["reach"]) for new, old in zip(far, guns)]
        own = {k: stats.get(name, {}).get(k, row[k]) for k in ("hp", "shields", "armor")}
        out[name] = {"hp": own["hp"], "sh": own["shields"], "armor": own["armor"] + armor, "size": row["size"], "guns": guns,
                     "speed": facts["speed"], "radius": facts["body"], "flyer": facts.get("flyer", False)}
    ling = out["Zerg Zergling"]["guns"]
    ling[0] = (*ling[0][:3], 6, ling[0][4])     # 아드레날린
    return out


class One:
    """유닛 하나."""

    def __init__(self, name: str, row: dict, x: float, skilled: bool, rng):
        self.__dict__.update(row)
        self.name, self.kin = name, None
        self.x, self.y = x + rng.uniform(-90, 90), rng.uniform(-110, 110)
        self.full, self.ready, self.stim, self.locked = self.hp + self.sh, 0, 0, False
        self.splash = SPLASH.get(name, 0) if name in kinds.own_table() else max((g["splash"] for g in map(functools.partial(unit_facts.gun, name), ("ground", "air")) if g), default=0)
        self.once = name in unit_facts.DIES       # 때리면 죽는다
        self.cast, self.juice = name in ("Protoss High Templar", "Zerg Defiler", "Terran Ghost"), 400
        self.drug = name in ("Terran Marine", "Terran Firebat")
        self.flesh = self.drug or name in ("Terran Medic", "Terran Ghost")
        self.dug = skilled and name in DUG
        if self.dug:
            hit, reach, cool = DUG[name]
            self.guns = [(hit, 1, self.guns[0][2], cool, reach), None]
            self.speed = 0 if name != "Zerg Lurker" else self.speed
        elif name == "Zerg Lurker":
            self.guns = [None, None]            # 땅에 들어가지 않은 러커는 쏘지 못한다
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
            hurt(f, 65 if f.kin else 112, FACTOR[0])     # 손을 쓰는 상대는 반쯤 피한다
        me.cast = False


def turn(mine: list, foes: list, swarms: list, skilled: bool) -> None:
    army = [u for u in mine if u.reach]
    for me in mine:
        me.stim -= DT
        me.ready -= DT * (2 if me.stim > 0 else 1)
        foes = [f for f in foes if f.hp > 0]
        if not foes:
            return
        if me.locked or me.hp <= 0:
            continue
        if skilled and me.cast:
            cast(me, foes, swarms)
        if not me.reach:                                  # 메딕과 마법 유닛은 부대 가운데를 따라간다
            if me.name == "Terran Medic" and skilled and me.juice > 0:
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
            aim = min(aims, key=(lambda f: f.hp + f.sh + 1000 * f.locked) if skilled else (lambda f: dist[id(f)]))
        if skilled and me.drug and aims and me.stim <= 0 and me.hp > 25:
            me.hp, me.stim = me.hp - 10, 220
        if aim and me.ready <= 0:
            damage, hits, kind, me.ready, _ = me.guns[aim.flyer]
            for _ in range(hits):
                hurt(aim, damage, FACTOR[kind])
            if me.once:
                me.hp = 0
            if me.splash:
                for f in foes:
                    if f is not aim and f.flyer == aim.flyer and gap(f, aim) < me.splash:
                        hurt(f, damage * .5, FACTOR[kind])
        if skilled:
            cloud = next(((x, y) for x, y in swarms if me.long and math.hypot(me.x - x, me.y - y) < 170), None)
            threat = near.guns[me.flyer][4] if near.guns[me.flyer] else 0
            close, reach = dist[id(near)], threat + near.radius + me.radius
            kite = me.long and not me.dug and me.reach > threat + 24 and me.ready > DT and close < me.reach * .8 + 20
            weak = not me.dug and me.hp + me.sh < .3 * me.full and close < reach + 30 and me.ready > DT and len(mine) > 2
            if cloud:
                go(me, *cloud, -1)                      # 스웜이 깔리면 총 든 유닛은 빠진다
                continue
            if kite or weak:
                go(me, near.x, near.y, -1)
                continue
        if not aim:
            go(me, near.x, near.y, 1)
    for i, a in enumerate(mine):                        # 서로 겹치지 않게 민다
        for b in mine[i + 1:]:
            lap = a.radius + b.radius - gap(a, b)
            if lap > 0 and a.flyer == b.flyer:
                d = max(1, gap(a, b))
                dx, dy = (a.x - b.x) / d * lap * .35, (a.y - b.y) / d * lap * .35
                if a.speed:
                    a.x, a.y = a.x + dx, a.y + dy
                if b.speed:
                    b.x, b.y = b.x - dx, b.y - dy
    for u in mine:
        u.x, u.y = min(640, max(-640, u.x)), min(250, max(-250, u.y))


def go(me: One, x: float, y: float, sign: int, stop: float = 0) -> None:
    d = math.hypot(x - me.x, y - me.y)
    if d > stop:
        step = sign * me.speed * (1.5 if me.stim > 0 else 1) * DT / max(1, d)
        me.x, me.y = me.x + (x - me.x) * step, me.y + (y - me.y) * step


def real(army: dict, units: dict) -> dict:
    """어림에 넣을 유닛. 수송선과 옵저버처럼 싸우지 않는 것은 뺀다."""
    keep = ("Terran Medic", "Zerg Defiler")
    return {u: n for u, n in army.items() if u in keep or not units["fighters"][u].get("support")}


def fight(left, right, stats, seed, skill=(True, True), limit=75., apart=26., chiefs=(None, None)) -> tuple[float, float]:
    """왼쪽이 이기면 1, 지면 0, 비기면 0.5 와 걸린 초. apart 는 두 자리의 거리(타일), chiefs 는 죽으면 지는 대장."""
    rng, swarms, t = random.Random(seed), [], 0
    x = apart * 16
    sides = [[One(u, stats[u], at, hand, rng) for u, n in army.items() for _ in range(n)]
             for army, at, hand in ((left, -x, skill[0]), (right, x, skill[1]))]
    for side, hand in zip(sides, skill):
        for u in side:
            u.kin = hand
    fights = lambda side, chief: any(u.name == chief if chief else u.reach or u.name == "Zerg Lurker" for u in side)
    while t / FPS < limit and all(map(fights, sides, chiefs)):
        for k in rng.sample((0, 1), 2):
            turn(sides[k], sides[1 - k], swarms, skill[k])
        sides = [[u for u in side if u.hp > 0] for side in sides]
        t += DT
    n, m = (len(side) if fights(side, chief) else 0 for side, chief in zip(sides, chiefs))     # 시간이 다 되면 유닛이 많은 쪽이 이긴다
    return (1. if n > m else 0. if n < m else .5), t / FPS


def grown(army: dict, k: float) -> dict:
    return {u: max(1, round(n * k)) for u, n in army.items()}


def limit_of(design: dict) -> float:
    """어림을 멈출 초. 시간 제한이 없는 맵이면 넉넉히 둔다."""
    return 180 if design["rules"]["overtime"] == "none" else design["seconds"]["fight"]


def measure(design: dict, units: dict, games: int = 8, only=None) -> list[dict]:
    """조합마다의 어림. even: 둘 다 손을 쓸 때 왼쪽 승률, hand: 같은 부대끼리 손 쓰는 쪽 승률,
    solo[손을 쓰나][단계][쪽]: 컴퓨터 상대 승률, seconds: 평균 시간."""
    stats, out = table(units), []
    a = design["arenas"][0]
    ways = {"limit": limit_of(design), "apart": abs(a["left"][0] - a["right"][0]) + abs(a["left"][1] - a["right"][1])}

    def rate(l, r, skill, n, chiefs=(None, None)):
        got = [fight(l, r, stats, s, skill, chiefs=chiefs, **ways) for s in range(n)]
        return sum(g[0] for g in got) / n, sum(g[1] for g in got) / n

    for i, card in enumerate(design["cards"], 1):
        if only and i not in only:
            continue
        sides = [real(card[s], units) for s in ("left", "right")]
        cpu = [real(layout.cpu_army(card, s, units), units) for s in ("left", "right")]
        chief = [card.get("leader", {}).get(s) if design["rules"]["win"] == "leader" else None for s in ("left", "right")]
        even, seconds = rate(*sides, (True, True), games, chief)
        few = max(3, games // 2)
        hand = sum(rate(s, s, (True, False), games, (c, c))[0] for s, c in zip(sides, chief)) / 2
        solo = [[[rate(sides[k], grown(cpu[1 - k], size), (skilled, False), few, (chief[k], chief[1 - k]))[0] for k in (0, 1)]
                 for size in dict.fromkeys(engine.per_round(design["cpu_size"], layout.Bracket(design).rounds))] for skilled in (True, False)]
        out.append({"card": i, "even": even, "hand": hand, "solo": solo, "seconds": seconds})
    return out


def solo_chance(design: dict, units: dict, rows: list[dict], hand: float, plays: int = 1200) -> float:
    """혼자서 solo_cups 번 안에 목표 점수를 모으는 비율. hand 는 손을 쓰는 정도(0 어택땅만, 1 빈틈없이)."""
    script, won = engine.Script(design, units), 0
    b, sizes = script.b, list(dict.fromkeys(script.size))
    side_of = [(row, k) for row, (sides, _) in zip([r for r, c in zip(rows, design["cards"])
               for _ in range(1 + (design["rules"]["swap"] and c["left"] != c["right"]))], script.sets) for k in (0, 1)]

    def beat(rng, n, card, side):
        """이 경기를 이겼는지. 여러 판이면 먼저 반을 넘긴 쪽."""
        row = side_of[2 * (card - 1)][0]
        swapped = card > 1 and side_of[2 * (card - 2)][0] is row
        k, size = side ^ swapped, sizes.index(script.size[b.round_of(n) - 1])
        good, plain = (row["solo"][i][size][k] for i in (0, 1))
        need, mine, foe = script.best[b.round_of(n) - 1] // 2 + 1, 0, 0
        while max(mine, foe) < need:
            if rng.random() < hand * good + (1 - hand) * plain:
                mine += 1
            else:
                foe += 1
        return mine > foe

    for g in range(plays):
        rng, score = random.Random(g), 0
        deck, starts = script.decks[g % len(script.decks)], b.starts(engine.MIXES)
        for cup in range(design["solo_cups"]):
            i = cup if cup < len(deck) else len(deck) - 1 if design["rules"]["after_last"] == "last" else cup % len(deck)
            code = rng.choice(starts)[g % b.people] if b.shuffle else b.start[0]
            while code:
                n, side = b.place(code)
                if beat(rng, n, deck[i], side):
                    score += script.points[b.round_of(n) - 1]
                    code = b.up[code]
                else:
                    code = b.down[code]
            if score >= script.solo_goal:
                won += 1
                break
    return won / plays


def tune(design: dict, units: dict, i: int) -> list[str]:
    """i 번 조합에서 유닛 하나의 수만 바꿔 비슷한 싸움(25~75%)이 되는 수를 찾는다."""
    stats, card, out = table(units), design["cards"][i - 1], []
    a = design["arenas"][0]
    apart = abs(a["left"][0] - a["right"][0]) + abs(a["left"][1] - a["right"][1])
    chief = card.get("leader", {}) if design["rules"]["win"] == "leader" else {}
    for side, other in (("left", "right"), ("right", "left")):
        foes = real(card[other], units)
        for unit, n in real(card[side], units).items():
            if unit == chief.get(side):
                continue
            good = []
            for k in range(max(1, n - 4), n + 7):
                win = sum(fight(real(card[side], units) | {unit: k}, foes, stats, s, limit=limit_of(design), apart=apart,
                                chiefs=(chief.get(side), chief.get(other)))[0]
                          for s in range(8)) / 8
                if .25 <= win <= .75:
                    good.append(f"{k}기({100 * win:.0f}%)")
            if good:
                out.append(f"{side} {unit}: " + ", ".join(good))
    return out or ["유닛 하나의 수만 바꿔서는 안 맞는다. 두 가지를 함께 바꾸거나 유닛을 바꾼다"]


def main():
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=10)
    ap.add_argument("--card", type=int, action="append", help="이 번호의 조합만")
    ap.add_argument("--tune", action="store_true", help="비슷한 싸움이 되는 유닛 수를 찾는다")
    args = ap.parse_args()
    design, units = recipe.load(args.design)
    if args.tune:
        for i in args.card or [n for n, c in enumerate(design["cards"], 1) if c["left"] != c["right"]]:
            print(f"{i}번", *tune(design, units, i), sep="\n    ", flush=True)
        return
    rows = measure(design, units, args.games, args.card)
    print("조합  왼쪽 승률(둘 다 손 씀)  같은 부대끼리 손 쓰는 쪽  컴퓨터 상대, 단계별 왼쪽/오른쪽(손 씀 | 어택땅)  평균 초")
    for r in rows:
        solo = " | ".join("  ".join("/".join(f"{100 * v:.0f}" for v in stage) for stage in way) for way in r["solo"])
        print(f"{r['card']:3}   {100 * r['even']:4.0f}%   {100 * r['hand']:4.0f}%   {solo}   {r['seconds']:4.0f}")
    if not args.card and layout.Bracket(design).computer:
        print("혼자 목표 달성: " + ", ".join(
            f"{name} {100 * solo_chance(design, units, rows, hand):.0f}%" for name, hand in (("손 씀", 1), ("반쯤", .5), ("어택땅만", 0))))


if __name__ == "__main__":
    main()
