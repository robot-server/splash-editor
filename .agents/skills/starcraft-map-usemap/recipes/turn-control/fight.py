#!/usr/bin/env python3
"""판마다의 난이도 어림: 받은 부대로 손을 쓸 때와 어택땅만 할 때 적을 얼마나 이기고 몇 초가 걸리는지 잰다.

    python3 fight.py 설계.json [--games 12] [--stage 3] [--tune]

게임 엔진이 아니다. 길막·장애물·탐지는 넣지 않았고 마법은 아주 거칠다. 판끼리 견주는 데만 쓴다.
흉내 내지 못하는 판(unmeasured)은 막지 않고 못 쟀다고만 알린다.
능력치와 피해 종류·크기 배율은 설치본의 표를, 이동 속도와 사거리는 units.json 의 값을 쓴다.
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import random
import subprocess

import plan
from layout import scmap
import unit_facts

DT = 4                                          # 한 걸음의 프레임 수 (가장 빠름에서 1초 = 23.8프레임)
FPS = 23.8
MECH = {"Terran Vulture", "Terran Goliath", "Terran Siege Tank (Tank Mode)", "Protoss Dragoon",
        "Terran Wraith", "Terran Battlecruiser", "Terran Valkyrie", "Protoss Scout", "Protoss Corsair"}
SPLASH = {"Terran Firebat": 28, "Protoss Archon": 24, "Terran Siege Tank (Tank Mode)": 40, "Zerg Lurker": 40,
          "Terran Valkyrie": 40, "Protoss Corsair": 40, "Zerg Mutalisk": 20, "Infested Terran": 50, "Protoss Reaver": 40}
AIR_COOLDOWN = {"Terran Goliath": 22, "Terran Wraith": 22, "Terran Valkyrie": 64, "Protoss Scout": 22,
                "Protoss Corsair": 8, "Zerg Devourer": 100, "Zerg Scourge": 1}                 # CLI 의 표에 없다. 나머지는 지상과 같다
DUG = {"Terran Siege Tank (Tank Mode)": (70, 384, 75), "Zerg Lurker": (20, 192, 37)}   # 자리를 잡고 쏠 때: 피해, 사거리, 쿨
COST = {"Protoss High Templar": 75, "Zerg Defiler": 100, "Terran Ghost": 100}            # 스톰, 스웜, 락다운에 드는 마나
HIDDEN = {3: "마인", 9: "클로킹", 10: "클로킹"}                                          # 열 수는 있지만 흉내 내지 못하는 기술
LEVELS = (0, .2, .35, .5, .65, .8, 1)       # 손놀림. 0 은 어택땅만, 1 은 반 초마다 모든 유닛에 빈틈없이 손이 가는 것
WATCH = 260                              # 자리를 지키는 적이 알아채는 거리(픽셀)
FACTOR = {1: (0, .5, .75, 1), 2: (0, 1, .5, .25), 3: (0, 1, 1, 1), 0: (0, 1, 1, 1)}  # 폭발, 진동, 일반


@functools.lru_cache(maxsize=1)
def raw_table() -> dict:
    return json.loads(subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                                     capture_output=True, check=True).stdout)


def row_of(name: str) -> dict:
    return next(r for r in raw_table().values() if r["name"] == name)


def is_building(name: str) -> bool:
    return any(r["name"] == name and r["staredit_group"] & 16 for r in raw_table().values())


def gun_of(name: str, kind: str) -> dict | None:
    """그 유닛의 무기가 적힌 줄. 탱크와 골리앗은 포탑에 달려 있다."""
    row = row_of(name)
    return next((g for g in (row, raw_table().get(str(row["subunit1"]), row)) if g[f"{kind}_weapon"] < 130 and g[f"{kind}_damage"]), None)


def table(d: dict, units: dict, foe: bool = False) -> dict:
    """맵에 나오는 유닛마다 체력과, 땅·하늘을 쏘는 무기 (피해, 횟수, 피해 종류, 쿨, 사거리). 못 쏘면 None.

    설계의 stats(맵 전체에 하나)와 levels(편마다)를 읽는다. 속도와 사거리 업그레이드가 없으면 업그레이드하지 않은 값이다.
    """
    levels, out = d["levels"]["foes" if foe else "mine"], {}
    fast, more, thick = levels.get("speed", False), levels.get("weapon", 0), levels.get("armor", 0)
    kinds = {u for s in d["stages"] for u in (plan.foes(s) if foe else s["mine"])}
    for name in kinds:
        facts, row, own = units["fighters"].get(name, {}), row_of(name), d["stats"].get(name, {})
        guns = []
        for kind in ("ground", "air"):
            gun = gun_of(name, kind)
            if gun:
                rise = own.get("bonus", gun[f"{kind}_bonus"]) if gun[f"{kind}_dmg_upgrade"] < 60 else 0
                guns.append((own.get("damage", gun[f"{kind}_damage"]) + more * rise, max(1, gun[f"{kind}_hits"] or 1), gun[f"{kind}_dmg_type"],
                             ((AIR_COOLDOWN.get(name) or unit_facts.AIR_COOLDOWN.get(name)) if kind == "air" else None) or gun["ground_cooldown"] or 1,
                             gun[f"{kind}_range"] + (facts.get("reach", 0) if fast else 0)))
            else:
                guns.append(None)
        speed = facts.get("speed", 0)
        out[name] = {"hp": own.get("hp", row["hp"]), "sh": own.get("shields", row["shields"]),
                     "armor": own.get("armor", row["armor"]) + (thick if row["armor_upgrade"] < 60 else 0), "size": row["size"], "guns": guns,
                     "speed": speed if fast else facts.get("foe_speed", speed), "radius": facts.get("body", max(row["body"])),
                     "flyer": facts.get("flyer", False), "once": facts.get("once", False), "splash": SPLASH.get(name, facts.get("splash", 0)),
                     "casts": int(facts.get("energy", 25) / 100 * (250 if fast else 200) / COST[name]) if name in COST else 0}
        if name == "Protoss Reaver":
            out[name]["guns"] = [(100, 1, 0, 60, 256), None]                    # 스캐럽. 표에는 스캐럽 쪽에 적혀 있다
        if name == "Zerg Zergling" and fast:
            out[name]["guns"][0] = (*out[name]["guns"][0][:3], 6, out[name]["guns"][0][4])     # 아드레날린
    return out


def tables(d: dict, units: dict) -> tuple[dict, dict]:
    """(사람, 컴퓨터) 의 능력치."""
    d = plan.norm(d)
    return table(d, units), table(d, units, True)


class One:
    """유닛 하나."""

    def __init__(self, name: str, row: dict, at: tuple, skilled: bool, rng, hold: bool = False):
        self.__dict__.update(row)
        self.name, self.kin = name, None
        loose = 90 if row["speed"] else 0
        self.x, self.y, self.hold = at[0] + rng.uniform(-loose, loose), at[1] + rng.uniform(-loose, loose), hold
        self.full, self.ready, self.stim, self.locked = self.hp + self.sh, 0, 0, False
        self.think, self.held, self.nursed = 0, False, False
        self.cast, self.juice = row["casts"], 400             # 남은 마법 횟수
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
        near[0].locked, me.cast = True, me.cast - 1
        return
    groups = [[f for f in near if gap(f, c) < 48] for c in near]
    best = max(groups, key=len)
    if me.name == "Zerg Defiler":
        mid = near[groups.index(best)]
        swarms.append((mid.x, mid.y))
        me.cast = 0                                       # 어림에서는 스웜이 걷히지 않으므로 한 번이면 된다
    elif len(best) >= 3 or len(near) == len(foes):
        for f in best:
            hurt(f, 65, FACTOR[0])     # 112 를 다 맞지는 않는다. 걸어서 지나가거나 늦게 들어온다
        me.cast -= 1


def turn(mine: list, foes: list, swarms: list, hand: float, room: tuple, rng, goal: tuple | None = None) -> None:
    """hand 는 손놀림(0~1). 유닛마다 반 초에 한 번씩 그만큼의 확률로 손이 가고, 안 가면 어택땅처럼 군다.

    다친 유닛을 하나씩 빼는 일은 손이 많이 가므로 부대가 크면 덜 한다. goal 은 (x, y, 닿아야 하는 유닛들)이다.
    닿을 유닛은 손이 가면 멈추지 않고 달리거나, 혼자면 부대 뒤에 숨어서 간다.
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
            if goal and not (skilled and army and any(gap(me, f) < 330 for f in foes)):
                go(me, *goal[:2], 1, 24)
            elif army:
                go(me, sum(u.x for u in army) / len(army), sum(u.y for u in army) / len(army), 1, 40)
            continue
        dist = {id(f): gap(me, f) for f in foes}
        if goal and me.name in goal[2] and skilled and min(dist.values()) < 330 and len(goal[2]) == 1 and len(army) > 1:
            go(me, sum(u.x for u in army) / len(army) - 90, sum(u.y for u in army) / len(army), 1, 40)      # 모시는 유닛은 부대 뒤에 숨긴다
            continue
        can = [f for f in foes if me.guns[f.flyer]]
        near = min(can or foes, key=lambda f: dist[id(f)])
        aims = [f for f in can if dist[id(f)] - me.radius - f.radius <= me.guns[f.flyer][4]
                and not (me.dug and me.speed == 0 and dist[id(f)] < 64)
                and not (me.long and not f.flyer and any(math.hypot(f.x - x, f.y - y) < 100 for x, y in swarms))]
        aim = None
        if me.hold:
            if dist[id(near)] > WATCH and me.hp + me.sh >= me.full:
                continue
            me.hold = False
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
            if (kite and not goal) or weak:
                dodge(me, foes, room)
                continue
        if goal and skilled and me.name in goal[2] and len(goal[2]) > 1:         # 멈추지 않고 쏘면서 달린다
            go(me, *goal[:2], 1)
        elif not aim:
            chase = goal and dist[id(near)] > 330
            go(me, *(goal[:2] if chase else (near.x, near.y)), 1)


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


def real(army: dict, units: dict, keep: str | None = None) -> dict:
    """어림에 넣을 유닛. 옵저버처럼 싸우지 않는 것은 빼되, 지켜야 하는 유닛은 넣는다."""
    return {u: n for u, n in army.items() if u in ("Terran Medic", "Zerg Defiler", keep) or not units["fighters"].get(u, {}).get("support")}


def scene(d: dict, units: dict, s: dict) -> dict:
    """한 판을 모의할 꼴로. 좌표는 경기장 가운데에서 잰 픽셀, 때는 초."""
    a = d["arenas"][s["arena"] - 1]
    l, t, r, b = a["box"]
    at = lambda spot: ((spot[0] - (l + r) / 2) * 32, (spot[1] - (t + b) / 2) * 32)
    waves = [{"units": real(w["units"], units), "at": [at(a["foes"][k]) for k in w["at"]], "hold": w["how"] == "hold",
              "seconds": (w["after"] or {}).get("seconds", 0) * scmap.GAME_TIME_UNIT if "left" not in (w["after"] or {}) else None,
              "left": (w["after"] or {}).get("left")} for w in s["waves"]]
    goal = s["goal"]
    wide = [v / 2 * 32 for v in (a.get("goal_size") or [5, 5])]
    return {"mine": real(s["mine"], units, s["keep"] or goal.get("unit")), "start": at(a["mine"]), "waves": waves, "kind": goal["kind"], "keep": s["keep"],
            "unit": goal.get("unit"), "need": goal.get("need", 1), "goal": at(a["goal"]) if goal["kind"] == "reach" else None, "wide": wide,
            "limit": s["fight"] * scmap.GAME_TIME_UNIT if s["fight"] else 240., "room": ((r - l) * 16 - 48, (b - t) * 16 - 48)}


def fight(sc: dict, stats: tuple, seed: int, hand: float) -> tuple[bool, float]:
    """사람이 그 판을 깼는지와 걸린 초. sc 는 scene 의 값, stats 는 tables 의 값."""
    rng, swarms, t, room = random.Random(seed), [], 0, sc["room"]
    spawn = lambda army, at, side, on, hold=False: [One(u, stats[side][u], at, on, rng, hold) for u, n in army.items() for _ in range(n)]
    mine, foes, todo = spawn(sc["mine"], sc["start"], 0, hand > .1), [], list(sc["waves"])
    for u in mine:
        u.kin = rng.random() < hand
    fights = lambda side: any(u.reach or u.once or u.name == "Zerg Lurker" for u in side)
    fought = fights(mine) and sc["kind"] in ("kill", "target")
    runners = [u.name for u in mine if sc["unit"] in (None, u.name)] if sc["goal"] else []
    kept = sum(u.name == sc["keep"] for u in mine)
    while t / FPS < sc["limit"]:
        while todo and (t / FPS >= todo[0]["seconds"] if todo[0]["seconds"] is not None else sum(u.speed > 0 for u in foes) <= todo[0]["left"]):
            w = todo.pop(0)
            for at in w["at"]:
                foes += spawn(w["units"], at, 1, False, w["hold"])
        if sc["kind"] == "kill" and not todo and not foes:
            return True, t / FPS
        if sc["kind"] == "target" and not any(u.name == sc["unit"] for u in foes) and not any(sc["unit"] in w["units"] for w in todo):
            return True, t / FPS
        if sc["kind"] == "reach" and sum((sc["unit"] or u.name) == u.name and abs(u.x - sc["goal"][0]) <= sc["wide"][0]
                                         and abs(u.y - sc["goal"][1]) <= sc["wide"][1] for u in mine) >= sc["need"]:
            return True, t / FPS
        if not (fights(mine) if fought else mine) or kept and not any(u.name == sc["keep"] for u in mine):
            return False, t / FPS
        for k in rng.sample((0, 1), 2):
            if mine and foes:
                turn((mine, foes)[k], (foes, mine)[k], swarms, 0 if k else hand, room, rng, None if k or not sc["goal"] else (*sc["goal"], runners))
            elif not k and sc["goal"]:
                for u in mine:
                    go(u, *sc["goal"], 1, 8)
        mine, foes = [u for u in mine if u.hp > 0], [u for u in foes if u.hp > 0]
        crowd(mine + foes, room)
        t += DT
    return sc["kind"] == "survive", t / FPS


def rate(sc: dict, stats: tuple, hand: float, games: int) -> tuple[float, float]:
    got = [fight(sc, stats, g, hand) for g in range(games)]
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


def unmeasured(d: dict, units: dict, s: dict) -> str:
    """이 판을 어림하지 못하는 까닭. 잴 수 있으면 빈 글."""
    fact, names = lambda u: units["fighters"].get(u, {}), d["theme"].get("names", {})
    why = {u: fact(u)["unmeasured"] for u in [*s["mine"], *plan.foes(s)] if fact(u).get("unmeasured")}
    why |= {u: HIDDEN[t] for u in s["mine"] for t in fact(u).get("tech", []) if t in HIDDEN}
    return ", ".join(f"{names.get(u, u)}({w})" for u, w in why.items())


def measure(design: dict, units: dict, games: int = 16, only=None) -> list[dict]:
    """판마다의 어림. wins: (손놀림, 깨는 비율) 들, need: 필요한 손놀림, seconds: 이 맵을 할 사람의 손으로 걸리는 평균 초."""
    d = plan.norm(design)
    stats, out = tables(d, units), []
    want = min(LEVELS, key=lambda h: abs(h - plan.levels(d)[2]))
    for i, s in enumerate(d["stages"], 1):
        if only and i not in only:
            continue
        if unmeasured(d, units, s):              # 바라는 난이도만큼이라고 친다
            aim = plan.aim(d, i)
            out.append({"stage": i, "wins": [(h, min(1., max(0., .5 + 1.5 * (h - aim)))) for h in LEVELS], "need": aim, "seconds": 35., "blind": True})
            continue
        sc = scene(d, units, s)
        got = [rate(sc, stats, h, games) for h in LEVELS]
        wins = [(h, g[0]) for h, g in zip(LEVELS, got)]
        out.append({"stage": i, "wins": wins, "need": need_of(wins), "seconds": got[LEVELS.index(want)][1]})
    return out


def chance(rows: list[dict], chances: int, hand: float, skip: bool = False) -> float:
    """기회가 다 떨어지기 전에 마지막 판까지 가는 비율. hand 는 사람들의 손놀림(0 어택땅만, 1 빈틈없이), skip 은 못 깨도 넘어가는 맵.

    기회는 모두가 함께 쓰고 부대도 사람 수와 상관없이 같으므로 인원이 달라도 값이 같다.
    """
    left = {chances: 1.}                        # 남은 기회 → 그럴 확률
    for r in rows:
        p, after = win_at(r, hand), {}
        for n, w in left.items():
            for lost in range(min(n, 2) if skip else n):
                share = (1 - p if lost else p) if skip else (1 - p) ** lost * p
                after[n - lost] = after.get(n - lost, 0) + w * share
        left = after
    return sum(left.values())


def tune(design: dict, units: dict, i: int, games: int = 10) -> list[tuple[float, dict, float]]:
    """i 번 판의 자리에 맞는 마릿수들: (어긋남, 받는 부대, 적의 배수). 받는 부대를 조금씩 바꾸고, 그때마다 적의 배수를 반씩 좁혀 간다."""
    d = plan.norm(design)
    s, stats, found, seen = d["stages"][i - 1], tables(d, units), [], {}
    want = max(0., min(1., plan.aim(d, i) + {"쉬는 판": -.15, "고비": .2}.get(s["role"], 0)))
    lead = max(real(s["mine"], units, s["keep"]), key=lambda u: s["mine"][u] * (units["fighters"][u].get("support") is None))
    still = lambda u: is_building(u) or units["fighters"].get(u, {}).get("detector")
    for more in sorted({0, -1, 1, 2, round(s["mine"][lead] * .2)}, key=abs):
        if s["mine"][lead] + more < 1:
            continue
        mine, lo, hi = s["mine"] | {lead: s["mine"][lead] + more}, .15, 3.
        for _ in range(6):
            k = (lo * hi) ** .5
            waves = [w | {"units": {u: n if still(u) else max(1, round(n * k)) for u, n in w["units"].items()}} for w in s["waves"]]
            key = repr((mine, [w["units"] for w in waves]))
            if key not in seen:
                sc = scene(d, units, s | {"mine": mine, "waves": waves})
                seen[key] = [rate(sc, stats, h, games)[0] for h in (max(0, want - .15), want, min(1, want + .15))]
                if seen[key][0] <= .5 <= seen[key][2]:
                    found.append((abs(seen[key][1] - .5) + seen[key][0] - seen[key][2], mine, [w["units"] for w in waves]))
            lo, hi = (k, hi) if seen[key][1] > .5 else (lo, k)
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
    raw, units = recipe.load(args.design)
    if bad := quality.shape(raw) or quality.stages(plan.norm(raw), units):
        raise SystemExit("판부터 고쳐야 잴 수 있습니다.\n  - " + "\n  - ".join(bad))
    d = plan.norm(raw)
    picked = args.stage or range(1, len(d["stages"]) + 1)
    if args.tune:
        for i in picked:
            why = unmeasured(d, units, d["stages"][i - 1])
            print(f"{i}번 {d['stages'][i - 1]['title']}" + (f": 못 잽니다. {why}" if why else ""), flush=True)
            if why:
                continue
            for _, mine, waves in tune(d, units, i)[:4]:
                print(f"    {json.dumps(mine)} 대 {', '.join(map(json.dumps, waves))}", flush=True)
        return
    print(HEAD)
    rows = []
    for i in picked:
        rows += measure(d, units, args.games, [i])
        print(line(rows[-1], d), flush=True)
    if not args.stage and d["rules"]["chances"]:
        print(f"기회 {d['rules']['chances']}번으로 끝까지: " + ", ".join(f"손놀림 {h:g} 이면 {100 * chance(rows, d['rules']['chances'], h):.0f}%" for h in LEVELS))


HEAD = "판  필요한 손놀림(바라는 값)   깨는 비율: 손놀림 " + " / ".join(f"{h:g}" for h in LEVELS) + "   걸리는 초"


def line(r: dict, d: dict) -> str:
    s = d["stages"][r["stage"] - 1]
    if r.get("blind"):
        return f"{r['stage']:2}   못 쟀음 (바라는 값 {plan.aim(d, r['stage']):.2f})   {s['title']}"
    return (f"{r['stage']:2}   {r['need']:.2f} ({plan.aim(d, r['stage']):.2f})   " + " ".join(f"{100 * w:4.0f}" for _, w in r["wins"])
            + f"   {r['seconds']:4.0f}   {s['title']}" + ("" if s["role"] == "보통" else f" [{s['role']}]"))


if __name__ == "__main__":
    main()
