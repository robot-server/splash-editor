#!/usr/bin/env python3
"""판마다의 난이도 어림: 받은 부대로 손을 쓸 때와 어택땅만 할 때 적을 얼마나 이기고 몇 초가 걸리는지 잰다.

    python3 fight.py 설계.json [--games 12] [--stage 3] [--tune]

게임 엔진이 아니다. 길막·장애물·탐지·마인은 넣지 않았고 마법은 아주 거칠다. 판끼리 견주는 데만 쓴다.
능력치와 피해 종류·크기 배율은 설치본의 표를, 이동 속도와 사거리는 units.json 의 값을 쓴다.
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import random
import subprocess

from layout import scmap

DT = 4                                          # 한 걸음의 프레임 수 (가장 빠름에서 1초 = 23.8프레임)
FPS = 23.8
MECH = {"Terran Vulture", "Terran Goliath", "Terran Siege Tank (Tank Mode)", "Protoss Dragoon",
        "Terran Wraith", "Terran Battlecruiser", "Terran Valkyrie", "Protoss Scout", "Protoss Corsair"}
SPLASH = {"Terran Firebat": 28, "Protoss Archon": 24, "Terran Siege Tank (Tank Mode)": 40, "Zerg Lurker": 40,
          "Terran Valkyrie": 40, "Protoss Corsair": 40, "Zerg Mutalisk": 20, "Infested Terran": 50, "Protoss Reaver": 40}
AIR_COOLDOWN = {"Terran Goliath": 22, "Terran Wraith": 22, "Terran Valkyrie": 64, "Protoss Scout": 22,
                "Protoss Corsair": 8, "Zerg Devourer": 100, "Zerg Scourge": 1}                 # CLI 의 표에 없다. 나머지는 지상과 같다
DUG = {"Terran Siege Tank (Tank Mode)": (70, 384, 75), "Zerg Lurker": (20, 192, 37)}   # 자리를 잡고 쏠 때: 피해, 사거리, 쿨
LEVELS = (0, .2, .35, .5, .65, .8)       # 손놀림. 0 은 어택땅만, 1 은 반 초마다 모든 유닛에 빈틈없이 손이 가는 것
AIM = (.2, .5)                           # 첫 판과 마지막 판이 바라는 필요한 손놀림
FACTOR = {1: (0, .5, .75, 1), 2: (0, 1, .5, .25), 3: (0, 1, 1, 1), 0: (0, 1, 1, 1)}  # 폭발, 진동, 일반


@functools.lru_cache(maxsize=1)
def raw_table() -> dict:
    return json.loads(subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                                     capture_output=True, check=True).stdout)


def table(units: dict, foe: bool = False) -> dict:
    """유닛마다 체력과, 땅·하늘을 쏘는 무기 (피해, 횟수, 피해 종류, 쿨, 사거리). 못 쏘면 None.

    속도와 사거리 업그레이드는 사람만 끝나 있다. foe 면 업그레이드하지 않은 값이다.
    """
    raw, out = raw_table(), {}
    for name, facts in units["fighters"].items():
        row = next(r for r in raw.values() if r["name"] == name)
        turret = raw.get(str(row["subunit1"]), row)
        guns = []
        for kind in ("ground", "air"):
            gun = next((g for g in (row, turret) if g[f"{kind}_weapon"] < 130 and g[f"{kind}_damage"]), None)
            guns.append(gun and (gun[f"{kind}_damage"], max(1, gun[f"{kind}_hits"] or 1), gun[f"{kind}_dmg_type"],
                                 (AIR_COOLDOWN.get(name) if kind == "air" else None) or gun["ground_cooldown"] or 1, gun[f"{kind}_range"] + (0 if foe else facts["reach"])))
        out[name] = {"hp": row["hp"], "sh": row["shields"], "armor": row["armor"], "size": row["size"], "guns": guns,
                     "speed": facts.get("foe_speed", facts["speed"]) if foe else facts["speed"], "radius": facts["body"], "flyer": facts.get("flyer", False)}
        out[name]["once"] = facts.get("once", False)
    out["Protoss Reaver"]["guns"] = [(100, 1, 0, 60, 256), None]                # 스캐럽. 표에는 스캐럽 쪽에 적혀 있다
    if not foe:
        ling = out["Zerg Zergling"]["guns"]
        ling[0] = (*ling[0][:3], 6, ling[0][4])     # 아드레날린
    return out


def tables(units: dict) -> tuple[dict, dict]:
    """(사람, 컴퓨터) 의 능력치."""
    return table(units), table(units, True)


class One:
    """유닛 하나."""

    def __init__(self, name: str, row: dict, x: float, skilled: bool, rng):
        self.__dict__.update(row)
        self.name, self.kin = name, None
        self.x, self.y = x + rng.uniform(-90, 90), rng.uniform(-110, 110)
        self.full, self.ready, self.stim, self.locked = self.hp + self.sh, 0, 0, False
        self.think, self.held, self.nursed = 0, False, False
        self.splash = SPLASH.get(name, 0)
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


def dodge(me: One, foes: list, room: tuple) -> None:
    """물러난다. 벽으로 몰리지 않게, 여덟 쪽 가운데 가장 가까운 적과 많이 벌어지는 쪽으로 간다."""
    near = sorted(foes, key=lambda f: gap(me, f))[:6]
    step, best = me.speed * (1.5 if me.stim > 0 else 1) * DT, None
    for k in range(8):
        dx, dy = math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)
        x, y = (min(m, max(-m, v + d * 96)) for m, v, d in ((room[0], me.x, dx), (room[1], me.y, dy)))
        far = min(math.hypot(x - f.x, y - f.y) for f in near) + .3 * math.hypot(x - near[0].x, y - near[0].y)
        if best is None or far > best[0]:
            best = far, dx, dy
    me.x, me.y = me.x + best[1] * step, me.y + best[2] * step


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
    groups = [[f for f in near if gap(f, c) < 48] for c in near]
    best = max(groups, key=len)
    if me.name == "Zerg Defiler":
        mid = near[groups.index(best)]
        swarms.append((mid.x, mid.y))
        me.cast = False
    elif len(best) >= 3 or len(near) == len(foes):
        for f in best:
            hurt(f, 65, FACTOR[0])     # 112 를 다 맞지는 않는다. 걸어서 지나가거나 늦게 들어온다
        me.cast = False


def turn(mine: list, foes: list, swarms: list, hand: float, room: tuple, rng) -> None:
    """hand 는 손놀림(0~1). 유닛마다 반 초에 한 번씩 그만큼의 확률로 손이 가고, 안 가면 어택땅처럼 군다.

    다친 유닛을 하나씩 빼는 일은 손이 많이 가므로 부대가 크면 덜 한다.
    """
    army = [u for u in mine if u.reach]
    for me in mine:
        me.stim -= DT
        me.ready -= DT * (2 if me.stim > 0 else 1)
        foes = [f for f in foes if f.hp > 0]
        if not foes:
            return
        if me.locked or me.hp <= 0:
            continue
        me.think -= DT
        if me.think <= 0:
            me.think, me.held, me.nursed = 12, rng.random() < hand, rng.random() < min(1, 6 / len(mine))
        skilled = me.held
        if me.cast and rng.random() < hand * .15:         # 마법은 알맞은 때를 놓치기도 한다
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
            aim = min(aims, key=(lambda f: f.hp + f.sh + 1000 * f.locked) if skilled else (lambda f: dist[id(f)]))
        if skilled and me.drug and aims and me.stim <= 0 and me.hp > 25:
            me.hp, me.stim = me.hp - 10, 220
        if aim and me.ready <= 0:
            damage, hits, kind, me.ready, _ = me.guns[aim.flyer]
            if me.once:
                me.hp = 0
            for _ in range(hits):
                hurt(aim, damage, FACTOR[kind])
            if me.splash:
                for f in foes:
                    if f is not aim and f.flyer == aim.flyer and gap(f, aim) < me.splash:
                        hurt(f, damage * .5, FACTOR[kind])
        if skilled:
            cloud = next(((x, y) for x, y in swarms if me.long and math.hypot(me.x - x, me.y - y) < 170), None)
            threat = near.guns[me.flyer][4] if near.guns[me.flyer] else 0
            close, reach = dist[id(near)], threat + near.radius + me.radius
            kite = me.long and not me.once and not me.dug and me.reach > threat + 24 and me.ready > DT and close < me.reach * .8 + 20
            weak = me.nursed and not me.dug and not me.once and me.hp + me.sh < .3 * me.full and close < reach + 30 and me.ready > DT and len(mine) > 2
            if cloud:
                go(me, *cloud, -1)                      # 스웜이 깔리면 총 든 유닛은 빠진다
                continue
            if kite or weak:
                dodge(me, foes, room)
                continue
        if not aim:
            go(me, near.x, near.y, 1)


def crowd(units: list, room: tuple) -> None:
    """몸이 겹치지 않게 민다. 적과도 겹치지 못하므로 근접 유닛은 둘러설 자리만큼만 때린다. 나는 유닛은 느슨하게 뭉친다."""
    units.sort(key=lambda u: u.x)
    for i, a in enumerate(units):
        for b in units[i + 1:]:
            if b.x - a.x > 48:
                break
            wide = a.radius + b.radius
            if a.flyer != b.flyer or abs(a.y - b.y) >= wide or b.x - a.x >= wide:
                continue
            d = max(1, gap(a, b))
            if d < wide:
                push = (wide - d) * (.2 if a.flyer else .5)
                dx, dy = (a.x - b.x) / d * push, (a.y - b.y) / d * push
                if a.speed:
                    a.x, a.y = a.x + dx, a.y + dy
                if b.speed:
                    b.x, b.y = b.x - dx, b.y - dy
    for u in units:
        u.x, u.y = min(room[0], max(-room[0], u.x)), min(room[1], max(-room[1], u.y))


def go(me: One, x: float, y: float, sign: int, stop: float = 0) -> None:
    d = math.hypot(x - me.x, y - me.y)
    if d > stop:
        step = sign * me.speed * (1.5 if me.stim > 0 else 1) * DT / max(1, d)
        me.x, me.y = me.x + (x - me.x) * step, me.y + (y - me.y) * step


def real(army: dict, units: dict) -> dict:
    """어림에 넣을 유닛. 수송선과 옵저버처럼 싸우지 않는 것은 뺀다."""
    keep = ("Terran Medic", "Zerg Defiler")
    return {u: n for u, n in army.items() if u in keep or not units["fighters"][u].get("support")}


def fight(mine: dict, foes: dict, stats: tuple, seed: int, hand: float, limit: float, apart: float, room: tuple) -> tuple[bool, float]:
    """사람이 다 잡았는지와 걸린 초. limit 는 초, apart 는 두 자리의 거리(타일), room 은 경기장의 반길이와 반너비(픽셀).

    stats 는 tables 의 값. 컴퓨터는 늘 가까운 적에게 달려든다. 시간이 다 되면 진 것이다.
    """
    rng, swarms, t, x = random.Random(seed), [], 0, apart * 16
    sides = [[One(u, stats[at > 0][u], at, hand_on, rng) for u, n in army.items() for _ in range(n)]
             for army, at, hand_on in ((mine, -x, hand > .1), (foes, x, False))]
    for side, human in zip(sides, (True, False)):
        for u in side:
            u.kin = human and rng.random() < hand
    fights = lambda side: any(u.reach or u.once or u.name == "Zerg Lurker" for u in side)
    while t / FPS < limit and all(map(fights, sides)):
        for k in rng.sample((0, 1), 2):
            turn(sides[k], sides[1 - k], swarms, 0 if k else hand, room, rng)
        sides = [[u for u in side if u.hp > 0] for side in sides]
        crowd(sides[0] + sides[1], room)
        t += DT
    return not fights(sides[1]), t / FPS


def ways(design: dict, stage: dict) -> dict:
    a = design["arena"]
    (mx, my), (fx, fy), (l, t, r, b) = a["mine"], a["foe"], a["box"]
    long, short = (r - l, b - t) if abs(mx - fx) >= abs(my - fy) else (b - t, r - l)
    return {"limit": stage.get("fight", design["seconds"]["fight"]) * scmap.GAME_TIME_UNIT, "apart": math.hypot(mx - fx, my - fy),
            "room": (long * 16 - 48, short * 16 - 48)}


def rate(mine: dict, foes: dict, stats: tuple, hand: float, games: int, way: dict) -> tuple[float, float]:
    got = [fight(mine, foes, stats, g, hand, **way) for g in range(games)]
    return sum(g[0] for g in got) / games, sum(g[1] for g in got) / games


def win_at(row: dict, hand: float) -> float:
    """잰 손놀림 사이는 곧게 잇는다."""
    wins = row["wins"]
    for (a, x), (b, y) in zip(wins, wins[1:]):
        if hand <= b:
            return x + (y - x) * (hand - a) / (b - a)
    return wins[-1][1]


def need_of(wins: list) -> float:
    """절반을 깨는 데 필요한 손놀림. 어택땅으로도 절반을 깨면 0, 가장 잘해도 안 되면 1."""
    if wins[0][1] >= .5:
        return 0.
    for (a, x), (b, y) in zip(wins, wins[1:]):
        if y >= .5:
            return a + (b - a) * (.5 - x) / (y - x)
    return 1.


def measure(design: dict, units: dict, games: int = 16, only=None) -> list[dict]:
    """판마다의 어림. wins: (손놀림, 깨는 비율) 들, need: 필요한 손놀림, seconds: 웬만한 손으로 걸리는 평균 초."""
    stats, out = tables(units), []
    for i, s in enumerate(design["stages"], 1):
        if only and i not in only:
            continue
        got = [rate(real(s["mine"], units), real(s["foes"], units), stats, h, games, ways(design, s)) for h in LEVELS]
        wins = [(h, g[0]) for h, g in zip(LEVELS, got)]
        out.append({"stage": i, "wins": wins, "need": need_of(wins), "seconds": got[LEVELS.index(.65)][1]})
    return out


def chance(rows: list[dict], chances: int, hand: float) -> float:
    """기회가 다 떨어지기 전에 마지막 판까지 깨는 비율. hand 는 사람들의 손놀림(0 어택땅만, 1 빈틈없이).

    기회는 모두가 함께 쓰고 부대도 사람 수와 상관없이 같으므로 인원이 달라도 값이 같다.
    """
    left = {chances: 1.}                        # 남은 기회 → 그럴 확률
    for r in rows:
        p, after = win_at(r, hand), {}
        for n, w in left.items():
            for lost in range(n):
                after[n - lost] = after.get(n - lost, 0) + w * (1 - p) ** lost * p
        left = after
    return sum(left.values())


def aim(i: int, n: int) -> float:
    """n 판 가운데 i 번 판이 바라는 필요한 손놀림. 뒤로 갈수록 고르게 오른다."""
    return AIM[0] + (AIM[1] - AIM[0]) * (i - 1) / max(1, n - 1)


def tune(design: dict, units: dict, i: int, games: int = 10) -> list[tuple[float, dict, dict]]:
    """i 번 판의 자리에 맞는 마릿수들. 받는 부대를 조금씩 바꾸고, 그때마다 적의 수를 반씩 좁혀 가며 찾는다."""
    stats, stage, way = tables(units), design["stages"][i - 1], ways(design, design["stages"][i - 1])
    want, found, seen = aim(i, len(design["stages"])), [], {}
    lead = max(real(stage["mine"], units), key=lambda u: stage["mine"][u] * (units["fighters"][u].get("support") is None))
    scale = lambda army, k: {u: max(1, round(n * k)) for u, n in army.items()}
    for more in sorted({0, -1, 1, 2, round(stage["mine"][lead] * .2)}, key=abs):
        if stage["mine"][lead] + more < 1:
            continue
        mine = stage["mine"] | {lead: stage["mine"][lead] + more}
        lo, hi = .15, 3.
        for _ in range(6):
            foes = scale(stage["foes"], k := (lo * hi) ** .5)
            foes |= {u: stage["foes"][u] for u in foes if units["fighters"][u].get("detector")}
            key = repr((mine, foes))
            if key not in seen:
                wins = [(h, rate(real(mine, units), real(foes, units), stats, h, games, way)[0]) for h in (max(0, want - .15), want, want + .15)]
                seen[key] = wins
                if wins[0][1] <= .5 <= wins[2][1] and max(sum(mine.values()), sum(foes.values())) <= 30:
                    found.append((abs(wins[1][1] - .5) + wins[0][1] - wins[2][1], mine, foes))
            if seen[key][1][1] > .5:
                lo = k
            else:
                hi = k
    return sorted(found, key=lambda f: f[0])


def main():
    import quality
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=16)
    ap.add_argument("--stage", type=int, action="append", help="이 번호의 판만")
    ap.add_argument("--tune", action="store_true", help="그 판의 자리에 맞는 유닛 수를 찾는다")
    args = ap.parse_args()
    design, units = recipe.load(args.design)
    if bad := quality.stages(design, units):
        raise SystemExit("판부터 고쳐야 잴 수 있습니다.\n  - " + "\n  - ".join(bad))
    picked = args.stage or range(1, len(design["stages"]) + 1)
    if args.tune:
        for i in picked:
            print(f"{i}번 (바라는 손놀림 {aim(i, len(design['stages'])):.2f})", flush=True)
            for _, mine, foes in tune(design, units, i)[:4]:
                print(f"    {json.dumps(mine)} 대 {json.dumps(foes)}", flush=True)
        return
    print(HEAD)
    rows = []
    for i in picked:
        rows += measure(design, units, args.games, [i])
        print(line(rows[-1], design), flush=True)
    if not args.stage:
        print(f"기회 {design['chances']}번으로 끝까지: " + ", ".join(
            f"{name} {100 * chance(rows, design['chances'], hand):.0f}%" for name, hand in quality.PEOPLE))


HEAD = "판  필요한 손놀림(바라는 값)   깨는 비율: 손놀림 " + " / ".join(f"{h:g}" for h in LEVELS) + "   걸리는 초"


def line(r: dict, design: dict) -> str:
    return (f"{r['stage']:2}   {r['need']:.2f} ({aim(r['stage'], len(design['stages'])):.2f})   "
            + " ".join(f"{100 * w:4.0f}" for _, w in r["wins"]) + f"   {r['seconds']:4.0f}   {design['stages'][r['stage'] - 1]['title']}")


if __name__ == "__main__":
    main()
