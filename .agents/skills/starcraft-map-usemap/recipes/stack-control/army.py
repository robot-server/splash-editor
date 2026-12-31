"""유닛의 사실과 한 사람 몫의 싸움 모의. 게임 엔진이 아니다: 설계끼리, 사는 방식끼리 견주는 데만 쓴다.

능력치는 설치본(units.dat·weapons.dat)과 설계에서 온다. 여기 적은 것은 CLI 가 알려 주지 않는 것뿐이다.
넣지 않은 것: 장애물과 길막(근접이 한 유닛에 붙는 수만 센다), 시야, 투사체 비행, 유닛이 서로 끼이는 것.
"""
from __future__ import annotations

import functools
import json
import math
import random
import subprocess

import scmap

FPS, DT = 23.8, 6                    # 가장 빠름의 초당 프레임, 모의의 한 걸음(프레임)
REST = 75                            # 라운드 사이에 쉬는 초. 실제로는 얼마든지 쉴 수 있어 어려운 쪽으로 잡는다
FACTOR = {1: (1, .5, .75, 1), 2: (1, 1, .5, .25), 3: (1, 1, 1, 1), 0: (1, 1, 1, 1)}   # 폭발·진동·일반, 크기마다

# 파는 유닛. maker: 나오는 건물, needs: 더 있어야 하는 건물, tech/upgrade: 처음부터 끝나 있는 것,
# fast: 그 업그레이드가 끝난 걷는 속도(픽셀/프레임), reach: 사거리 업그레이드로 는 픽셀, armor: 방어 업그레이드 몫
GOODS = {
    "Terran Marine": {"race": "terran", "maker": "Terran Barracks", "needs": [], "tech": [0], "upgrade": [16], "fast": 4, "reach": 32},
    "Terran Firebat": {"race": "terran", "maker": "Terran Barracks", "needs": ["Terran Academy"], "tech": [0], "upgrade": [], "fast": 4},
    "Terran Medic": {"race": "terran", "maker": "Terran Barracks", "needs": ["Terran Academy"], "tech": [34], "upgrade": [], "fast": 4},
    "Terran Ghost": {"race": "terran", "maker": "Terran Barracks", "tech": [], "upgrade": [], "fast": 4,
                     "needs": ["Terran Academy", "Terran Science Facility", "Terran Covert Ops"]},
    "Terran Vulture": {"race": "terran", "maker": "Terran Factory", "needs": [], "tech": [], "upgrade": [17], "fast": 10},
    "Terran Goliath": {"race": "terran", "maker": "Terran Factory", "needs": ["Terran Armory"], "tech": [], "upgrade": [54], "fast": 4.6, "air_reach": 96},
    "Terran Siege Tank (Tank Mode)": {"race": "terran", "maker": "Terran Factory", "needs": ["Terran Machine Shop"], "tech": [5], "upgrade": [], "fast": 4},
    "Zerg Zergling": {"race": "zerg", "maker": "Zerg Hive", "needs": ["Zerg Spawning Pool"], "tech": [], "upgrade": [27, 28], "fast": 8.2, "pair": 2, "cooldown": 6},
    "Zerg Hydralisk": {"race": "zerg", "maker": "Zerg Hive", "needs": ["Zerg Hydralisk Den"], "tech": [], "upgrade": [29, 30], "fast": 5.5, "reach": 32},
    "Zerg Ultralisk": {"race": "zerg", "maker": "Zerg Hive", "needs": ["Zerg Ultralisk Cavern"], "tech": [], "upgrade": [52, 53], "fast": 7.7, "armor": 2},
    "Protoss Zealot": {"race": "protoss", "maker": "Protoss Gateway", "needs": [], "tech": [], "upgrade": [34], "fast": 6},
    "Protoss Dragoon": {"race": "protoss", "maker": "Protoss Gateway", "needs": ["Protoss Cybernetics Core"], "tech": [], "upgrade": [33], "fast": 5, "reach": 64},
}
RACES = {"terran": "테란", "zerg": "저그", "protoss": "프로토스"}
# 유닛 강화: 번호 -> (연구 건물, 2단계부터 있어야 하는 건물)
LINES = {7: ("Terran Engineering Bay", "Terran Science Facility"), 0: ("Terran Engineering Bay", "Terran Science Facility"),
         8: ("Terran Armory", "Terran Science Facility"), 1: ("Terran Armory", "Terran Science Facility"),
         10: ("Zerg Evolution Chamber", None), 11: ("Zerg Evolution Chamber", None), 3: ("Zerg Evolution Chamber", None),
         13: ("Protoss Forge", "Protoss Templar Archives"), 5: ("Protoss Forge", "Protoss Templar Archives")}
# 걷는 속도(픽셀/프레임). units.dat 에 값이 없는 몸(flingy)만 적는다
SPEED = {78: 4, 73: 4, 74: 4, 77: 4, 9: 4, 75: 4.6, 82: 4, 15: 5.5, 8: 3.7, 14: 5.1, 1: 6, 49: 4, 40: 5, 188: 4.9}
SPLASH = {"Terran Firebat": 28, "Gui Montag (Firebat)": 28, "Protoss Archon": 26, "Tassadar/Zeratul (Archon)": 26}
FLESH = {"Terran Marine", "Terran Firebat", "Terran Medic", "Terran Ghost"}
SIEGE = 30                           # 시즈 모드의 유닛 번호


@functools.lru_cache(maxsize=1)
def stats() -> dict:
    """설치본의 유닛 능력치. 이름 -> 값(번호는 id)."""
    raw = json.loads(subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                                    capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout)
    return {row["name"]: dict(row, id=int(n)) for n, row in raw.items()}


@functools.lru_cache(maxsize=None)
def by_id(n: int) -> dict:
    return next(r for r in stats().values() if r["id"] == n)


def guns(name: str) -> dict:
    """그 유닛이 땅과 하늘에 쏘는 무기가 든 줄. 무기가 포탑에 있으면 포탑을 준다."""
    row, out = stats()[name], {}
    for kind in ("ground", "air"):
        for r in (row, by_id(row["subunit1"]) if row["subunit1"] not in (None, 228) else row):
            if r[f"{kind}_weapon"] < 130 and r[f"{kind}_damage"]:
                out[kind] = r
                break
    return out


def foe_fault(name: str) -> str | None:
    """적으로 쓸 수 없는 까닭."""
    row = stats().get(name)
    if row is None:
        return "모르는 유닛입니다(splash-cli unit types 의 영어 이름)"
    if name in scmap.CRASHING_UNITS or "Turret" in name or row["invincible"] or "Unused" in name or not row["size"]:
        return "더미 유닛입니다"
    if row["id"] > 104:
        return "움직이지 않습니다. 적은 스스로 걸어와야 합니다"
    if row["permanent_cloak"] or name in ("Zerg Lurker", "Protoss Dark Templar (Hero)"):
        return "숨은 유닛은 쓰지 않습니다. 찾을 방법을 사지 않은 사람은 그 자리에서 막힙니다"
    if not guns(name).get("ground"):
        return "땅에 있는 유닛을 때리지 못합니다. 라운드가 안 끝나거나 공짜 라운드가 됩니다"
    if name.endswith("(Siege Mode)") or name in ("Spider Mine", "Protoss Scarab", "Protoss Interceptor", "Infested Terran"):
        return "걸어와서 계속 싸우는 유닛이 아닙니다"
    if row["flingy"] not in SPEED and row["speed"] <= 1:
        return "걷는 속도를 몰라 난이도를 잴 수 없습니다"
    return None


def spec(name: str, own: dict, mine: bool, weapon_up=0, armor_up=0) -> dict:
    """싸움에 쓰는 값. mine 이면 처음부터 끝나 있는 업그레이드를 붙인다."""
    row, fact = stats()[name], GOODS.get(name, {}) if mine else {}
    out = {"name": name, "hp": own["hp"], "sh": own["shields"], "size": row["size"], "fly": row["flyer"],
           "armor": own["armor"] + fact.get("armor", 0) + armor_up,
           "speed": fact.get("fast") or (row["speed"] / 256 if row["speed"] > 1 else SPEED.get(row["flingy"], 4)),
           "r": 7 + 4 * row["size"], "splash": SPLASH.get(name, 0), "heal": name == "Terran Medic", "guns": [None, None],
           "zerg": row["regenerates_hp"], "flesh": name in FLESH, "drug": mine and name in ("Terran Marine", "Terran Firebat"),
           "siege": None}
    for k, kind in enumerate(("ground", "air")):
        g = guns(name).get(kind)
        if g:
            damage, bonus = own[f"{kind}_damage"]
            reach = g[f"{kind}_range"] + fact.get("reach", 0) + (fact.get("air_reach", 0) if kind == "air" else 0)
            out["guns"][k] = (damage + bonus * weapon_up, max(1, g[f"{kind}_hits"] or 1), FACTOR[g[f"{kind}_dmg_type"]],
                              fact.get("cooldown") or g["ground_cooldown"] or 22, reach)
    if mine and name.endswith("(Tank Mode)"):
        damage, bonus = own["siege"]
        out["siege"] = (damage + bonus * weapon_up, 1, FACTOR[1], 75, 384)
    out["reach"] = max((g[4] for g in out["guns"] if g), default=0)
    return out


def bite(gun, to: dict) -> float:
    """체력에 드는 한 번의 피해. (피해 - 방어력) x 크기 배율, 바닥은 0.5."""
    return max(.5, (gun[0] - to["armor"]) * gun[2][to["size"]]) * gun[1]


class One:
    __slots__ = ("s", "hp", "sh", "x", "y", "ready", "aim", "look", "stim", "juice", "crowd", "dug", "full")

    def __init__(self, s: dict, hp=None, sh=None, juice=100):
        self.s, self.hp, self.sh, self.juice = s, s["hp"] if hp is None else hp, s["sh"] if sh is None else sh, juice
        self.full = s["hp"]
        self.x = self.y = self.ready = self.stim = self.crowd = 0.
        self.aim, self.look, self.dug = None, 0, False


def hurt(to: One, gun, share=1.) -> None:
    s, raw = to.s, gun[0] * share
    for _ in range(gun[1]):
        if to.sh >= raw:
            to.sh -= raw
            continue
        rest, to.sh = raw - to.sh, 0.
        to.hp -= max(.5, (rest - s["armor"]) * gun[2][s["size"]])


# 손놀림: 쏘고 빠지기·약한 유닛 빼기·집중 공격을 그때그때 해내는 비율
HANDS = {"어택땅": 0., "보통": .5, "잘함": .85}


def fight(mine: list, foes: list, wide: float, far: float, hand: float, rng, limit=150) -> tuple[bool, float]:
    """(다 잡았는가, 걸린 초). mine 의 체력은 싸운 뒤의 값으로 남는다. 자리는 우리가 x=0 근처, 적이 x=far 다."""
    half, frame = wide / 2, 0
    rank = sorted(mine, key=lambda u: u.s["reach"] if not u.s["heal"] else 150)
    for k, u in enumerate(rank):                    # 근접이 앞, 총이 뒤에 줄을 선다
        per = max(4, int(wide / 40))
        u.x, u.y = -(k // per) * 26., (k % per - per / 2) * 34 + rng.uniform(-8, 8)
        u.ready = u.stim = u.look = 0
        u.aim, u.dug = None, bool(u.s["siege"]) and rng.random() < hand + .3
    for u in foes:
        u.x, u.y = far + rng.uniform(0, 40 + 5 * len(foes)), rng.uniform(-.7, .7) * half
        u.ready, u.look, u.aim = rng.uniform(0, 10), rng.randrange(3), None
    back = -far * .45                                # 뒤로 빠질 수 있는 끝. 싸움터를 크게 돌며 빠지는 것까지 친다
    met = not hand                                   # 어택땅은 기다리지 않고 하나씩 달려 나간다
    while mine and foes and frame < limit * FPS:
        frame += DT
        for side, others, ours in ((mine, foes, True), (foes, mine, False)):
            for u in others:
                u.crowd = 0
            ground = [o for o in others if not o.s["fly"]]
            dead = False
            for u in side:
                s = u.s
                u.ready -= DT * 2 if u.stim > 0 else DT
                u.stim -= DT
                if s["heal"]:
                    _nurse(u, side)
                    continue
                aim = u.aim
                u.look -= 1
                if aim is None or aim.hp <= 0 or u.look <= 0:
                    pool = others if s["guns"][1] and s["guns"][0] else ground if s["guns"][0] else [o for o in others if o.s["fly"]]
                    if not pool:
                        if ours and s["reach"]:      # 때릴 수 없는 적만 남으면 손이 있는 만큼 물러선다
                            u.x = max(back * 1.4, u.x - s["speed"] * DT * hand)
                        continue
                    ux, uy = u.x, u.y
                    most, weak = 1e9, 1e9
                    # 집중 공격: 손이 있으면 닿는 것 가운데 곧 죽을 것을 고른다
                    pick = s["reach"] * 1.2 if ours and hand and s["reach"] > 60 and rng.random() < hand else 0
                    for o in pool:
                        far_ = abs(o.x - ux) + abs(o.y - uy)
                        if far_ < pick:
                            if o.hp + o.sh < weak:
                                weak, aim = o.hp + o.sh, o
                        elif weak == 1e9 and far_ + o.crowd * 14 < most:
                            most, aim = far_ + o.crowd * 14, o
                    u.aim, u.look = aim, 5
                a = aim.s
                dx, dy = aim.x - u.x, aim.y - u.y
                d = math.hypot(dx, dy) or 1.
                gap = d - s["r"] - a["r"]
                gun = s["siege"] if u.dug and not a["fly"] and gap > 40 else s["guns"][a["fly"]]
                if gun is None:
                    u.aim = None
                    continue
                if gap <= gun[4] + 6:
                    met = True
                    if gun[4] < 40:
                        aim.crowd += 1
                        if aim.crowd > 4 + a["r"] // 5:  # 붙을 자리가 없으면 다른 것을 찾는다
                            u.look = 0
                            continue
                    if u.ready <= 0 and aim.hp > 0:
                        if s["drug"] and hand and u.stim <= 0 and u.hp > .6 * u.full and u.hp > 15 and rng.random() < hand:
                            u.hp -= 10
                            u.stim = 220
                        hurt(aim, gun)
                        u.ready = max(u.ready, -DT) + gun[3]
                        area = 40 if gun is s["siege"] else s["splash"]
                        if area:
                            hits = 0
                            for o in others:
                                if o is not aim and hits < 6 and o.s["fly"] == a["fly"] and abs(o.x - aim.x) < area and abs(o.y - aim.y) < area:
                                    hurt(o, gun, .5)
                                    hits += 1
                                    dead |= o.hp <= 0
                        dead |= aim.hp <= 0
                    elif ours and hand and not u.dug and u.ready > DT and u.x > back and rng.random() < hand:
                        bad = a["guns"][s["fly"]]
                        low = u.hp + u.sh < .35 * (u.full + s["sh"])
                        threat = bad[4] if bad else 0
                        if low or s["reach"] > threat + 30 and gap < threat + 90:
                            step = min(s["speed"] * DT, 60) * (1.5 if u.stim > 0 else 1)     # 쏘고 빠지기, 약한 유닛 빼기
                            u.x -= step
                            u.y = max(-half, min(half, u.y - dy / d * step * .5))
                elif not u.dug:
                    # 손이 있으면 적이 다가올 때까지 줄을 지키다 한꺼번에 나간다
                    if ours and not met and gap > 240 and frame < 40 * FPS:
                        continue
                    met = True
                    step = s["speed"] * DT * (1.5 if u.stim > 0 else 1)
                    step = min(step, max(0., gap - gun[4] + 6))
                    u.x += dx / d * step
                    u.y += dy / d * step
            if dead:
                others[:] = [o for o in others if o.hp > 0]
                if not others:
                    break
        if not any(u.s["reach"] for u in mine):
            return False, frame / FPS
    return not foes, frame / FPS


def _nurse(me: One, side: list) -> None:
    """메딕: 가까이 다친 보병을 고치고, 없으면 부대를 따라간다."""
    if me.juice > 0:
        best = None
        for u in side:
            if u.s["flesh"] and u is not me and u.hp < u.full and abs(u.x - me.x) < 110 and abs(u.y - me.y) < 110:
                if best is None or u.full - u.hp > best.full - best.hp:
                    best = u
        if best is not None:
            gain = min(best.full - best.hp, 14 / FPS * DT)
            best.hp += gain
            me.juice -= gain
            return
    if side[0] is not me:
        me.x += max(-24., min(24., side[0].x - 30 - me.x))
        me.y += max(-24., min(24., side[0].y - me.y)) * .3
