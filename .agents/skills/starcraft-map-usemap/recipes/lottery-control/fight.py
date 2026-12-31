"""싸움 어림: 복권에서 나온 유닛 하나가 단계마다 적의 몇 몫을 감당하는지 잰다.

게임을 돌리는 것이 아니라 근사다. 두 부대를 빈 싸움터의 양 끝에 놓고 6프레임마다 한 번씩 움직인다. 길막·시야·
투사체가 나는 시간·저그 체력 회복은 넣지 않았고 마법은 거칠다. 능력치는 설치본(units.dat·weapons.dat)에서 읽는다.
"""
from __future__ import annotations

import functools
import json
import math
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402

DT, FPS = 6, 23.8                               # 한 걸음의 프레임 수. 가장 빠름에서 1초 = 23.8프레임
LIMIT = 420 * FPS                               # 이보다 길어지면 거기서 끊고 남은 것으로 센다
# 피해 종류(1 폭발형, 2 진동형, 3 일반형)와 상대 크기(1 작음, 2 중간, 3 큼)의 배율
FACTOR = {0: (1, 1, 1, 1), 1: (1, .5, .75, 1), 2: (1, 1, .5, .25), 3: (1, 1, 1, 1), 4: (1, 1, 1, 1)}
NOTICE = 288                                    # 순찰하던 적이 사람을 무는 거리(픽셀)
MOST = 14                                       # 한 종류를 이만큼 모아도 못 이기면 쓸모없는 것으로 본다


@functools.lru_cache(maxsize=1)
def facts() -> dict:
    with open(os.path.join(HERE, "data", "units.json"), encoding="utf-8") as f:
        return json.load(f)["units"]


@functools.lru_cache(maxsize=1)
def dat() -> dict:
    """유닛 이름 → units.dat 한 줄. 번호는 "id" 에 넣는다."""
    got = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True,
                         stdin=subprocess.DEVNULL)
    if got.returncode:
        raise scmap.CliError(got.stderr.decode("utf-8", "replace").strip())
    rows = json.loads(got.stdout)
    return {row["name"]: dict(row, id=int(n), turret=rows.get(str(row["subunit1"]))) for n, row in rows.items()}


def weapon(row: dict, kind: str) -> dict | None:
    """땅(ground)이나 하늘(air)을 쏘는 무기가 적힌 줄. 탱크와 골리앗은 포탑에 있다."""
    for r in (row, row["turret"]):
        if r and r[f"{kind}_weapon"] < 130 and r[f"{kind}_damage"]:
            return r
    return None


def upgrades_of(name: str) -> tuple[set, int]:
    """(공격 업그레이드 번호들, 방어 업그레이드 번호)."""
    row = dat()[name]
    child = facts().get(name, {}).get("child")
    guns = [weapon(row, "ground"), weapon(row, "air")] + ([dat()[child]] if child else [])
    out = {g[f"{k}_dmg_upgrade"] for g in guns if g for k in ("ground", "air") if g[f"{k}_weapon"] < 130}
    return {u for u in out if u < 16}, row["armor_upgrade"]


class One:
    """유닛 하나. mine 이면 사람 것이라 속업·사업이 끝나 있다."""
    __slots__ = ("name", "hp", "sh", "full", "armor", "size", "r", "flyer", "speed", "ground", "air", "melee", "x", "y",
                 "cd", "aim", "busy", "hot", "spell", "drug", "stim", "dig", "burst", "bounce", "locked", "worth", "reach", "mine")

    def __init__(self, name: str, mine: bool, stats: dict, ups: dict):
        row, f, side = dat()[name], facts()[name], int(mine)
        own, ups = stats.get(name, {}), ups if mine else {}
        self.name, self.mine = name, mine
        self.hp, self.sh = own.get("hp", row["hp"]), own.get("shields", row["shields"])
        self.full = self.hp + self.sh
        self.armor = own.get("armor", row["armor"]) + (f.get("plate", 0) if mine else 0) + ups.get(row["armor_upgrade"], 0)
        self.size, self.flyer = row["size"] or 1, row["flyer"]
        self.r = sum(row["body"]) / 4
        self.speed = f["speed"][side]
        self.ground, self.air = self.guns(row, f, mine, ups)
        self.reach = max((g[4] for g in (self.ground, self.air) if g), default=0)
        self.melee = self.reach <= 40
        self.cd, self.aim, self.busy, self.hot, self.locked = 0, None, 0, False, False
        self.spell = f.get("spell") if mine else None
        self.drug, self.stim = mine and f.get("drug", False), 0
        self.dig = f.get("dig") if mine else None
        self.burst, self.bounce = f.get("burst", False), f.get("bounce", False)
        self.worth = max(row["destroy_score"], 25)

    @staticmethod
    def guns(row, f, mine, ups):
        """땅과 하늘을 쏘는 무기: (피해, 횟수, 종류, 간격, 사거리, 번지는 반지름). 못 쏘면 None."""
        if "gun" in f:
            return tuple(f["gun"]), tuple(f["gun"]) if f.get("air") else None
        out = []
        for kind in ("ground", "air"):
            g = weapon(row, kind)
            if not g:
                out.append(None)
                continue
            cd = g["ground_cooldown"] if kind == "ground" else f.get("air_cd", g["ground_cooldown"])
            hits = f.get("air_hits", 1) if kind == "air" and "air_hits" in f else max(1, g[f"{kind}_hits"])
            reach = g[f"{kind}_range"] + (f.get("reach", 0) + (f.get("air_reach", 0) if kind == "air" else 0) if mine else 0)
            if mine and "fast" in f:
                cd = f["fast"]
            more = ups.get(g[f"{kind}_dmg_upgrade"], 0) * g[f"{kind}_bonus"]
            out.append((g[f"{kind}_damage"] + more, hits, g[f"{kind}_dmg_type"], max(cd, 1), reach, g["splash_medium"]))
        return out


def hurt(foe: One, damage: float, kind: int, times: int = 1) -> None:
    for _ in range(times):
        soak = min(foe.sh, damage)
        foe.sh -= soak
        if damage > soak:
            foe.hp -= max(.5, (damage - soak - foe.armor) * FACTOR[kind][foe.size])
    foe.hot = True


def magic(me: One, foes: list, mates: list) -> bool:
    """마법 한 번. 썼으면 참."""
    near = [f for f in foes if math.hypot(f.x - me.x, f.y - me.y) < 288 and not f.locked]
    if me.spell == "lock":
        near = [f for f in near if dat()[f.name]["mechanical"]]
        if near:
            max(near, key=lambda f: f.worth).locked = True
    elif near and me.spell == "mind":
        prey = max(near, key=lambda f: f.worth)
        foes.remove(prey)
        prey.hp, prey.sh, prey.mine, prey.aim = max(prey.hp, 1), prey.sh, True, None
        mates.append(prey)
    elif near and me.spell == "storm":
        groups = [[f for f in near if abs(f.x - c.x) < 48 and abs(f.y - c.y) < 48] for c in near]
        best = max(groups, key=len)
        if len(best) < 3 and len(near) < len(foes):
            return False
        for f in best:
            hurt(f, 80, 0)                      # 112 가운데 적이 비켜서 덜 맞는 몫을 뺀다
    return bool(near)


def fight(mine: list[str], foes: list[str], seed: int, hand: float, apart: float = 1300, wide: float = 480,
          stats: dict | None = None, ups: dict | None = None, more=None) -> tuple[float, float, float]:
    """(적의 남은 몫, 내 것의 남은 몫, 걸린 초).

    hand 는 손을 쓰는 정도다(0 어택땅만, 1 빈틈없이). 손을 쓰면 쏘고 빠지고, 약한 적부터 잡고, 기술을 쓴다.
    more(적의 남은 몫, 살아 있는 내 유닛) 은 트리거 한 바퀴마다 불려, 그때 새로 긁은 유닛 이름들을 돌려준다.
    """
    rng, stats, ups = random.Random(seed), stats or {}, ups or {}
    sides = [[One(n, True, stats, ups) for n in mine], [One(n, False, stats, ups) for n in foes]]
    for side, x0 in zip(sides, (0., apart)):
        spread = 12 * math.sqrt(len(side)) + 12
        for u in side:
            u.x, u.y = x0 + rng.uniform(-spread, spread), rng.uniform(-spread, spread)
            u.cd = rng.randrange(12)
    start = [sum(u.worth * u.full for u in side) or 1 for side in sides]
    left, right, half, t = -160., apart + 160, wide / 2, 0
    while t < LIMIT and sides[1] and (sides[0] or more):
        if t % 300 == 0 and not more and not any(u.reach or u.spell for u in sides[0]):
            break                               # 남은 것이 메딕뿐이다
        t += DT
        if more and t % 30 == 0:
            fresh = more(sum(u.worth * (u.hp + u.sh) for u in sides[1]) / start[1], sides[0])
            for name in fresh or ():
                u = One(name, True, stats, ups)
                u.x, u.y = rng.uniform(-30, 30), rng.uniform(-30, 30)
                sides[0].append(u)
            if fresh is None and not sides[0]:
                break                           # 유닛도 복권도 없다
        for k in (0, 1) if rng.random() < .5 else (1, 0):
            army, others = sides[k], sides[1 - k]
            for u in others:
                u.busy = 0
            for me in tuple(army):
                if me.hp <= 0 or me.locked:
                    continue
                if not others:
                    break
                me.cd -= DT * (2 if me.stim > 0 else 1)
                me.stim -= DT
                skilled = k == 0 and hand > 0 and (hand >= 1 or rng.random() < hand)
                if me.spell and skilled and magic(me, others, army):
                    me.spell = None
                    others[:] = [f for f in others if f.hp > 0]
                    continue
                aim = me.aim
                x, y = me.x, me.y
                if aim is None or aim.hp <= 0 or aim not in others or (t // DT) % 4 == 0:
                    can = [f for f in others if (me.air if f.flyer else me.ground)]
                    if me.name.endswith("(Siege Mode)"):
                        can = [f for f in can if abs(f.x - x) + abs(f.y - y) > 80] or can
                    if not can and me.spell:    # 마법을 쓸 거리까지는 따라간다
                        aim = min(others, key=lambda f: (f.x - x) ** 2 + (f.y - y) ** 2)
                        dx, dy = aim.x - x, aim.y - y
                        d = math.hypot(dx, dy) or 1.
                        if d > 270:
                            me.x, me.y = x + dx / d * me.speed * DT, y + dy / d * me.speed * DT
                        continue
                    if not can:                 # 못 때리는 적뿐이면 자리로 물러난다
                        me.aim, me.x = None, max(0., x - me.speed * DT) if k == 0 else x
                        continue
                    if me.melee:                # 자리가 찬 적은 건너뛴다
                        free = [f for f in can if f.busy < 3.2 * (f.r + me.r) / me.r]
                        can = free or can
                    aim = min(can, key=lambda f: (f.x - x) ** 2 + (f.y - y) ** 2)
                    if skilled and not me.melee:
                        reach = (me.air if aim.flyer else me.ground)[4]
                        close = [f for f in can if math.hypot(f.x - x, f.y - y) - f.r - me.r <= reach]
                        if close:
                            aim = min(close, key=lambda f: f.hp + f.sh + 1000 * f.locked)
                    me.aim = aim
                gun = me.air if aim.flyer else me.ground
                if gun is None:
                    me.aim = None
                    continue
                dx, dy = aim.x - x, aim.y - y
                d = math.hypot(dx, dy) or 1.
                gap = d - me.r - aim.r
                if me.dig and skilled and gap <= me.dig[1]:     # 시즈 모드와 버로우
                    gun = (me.dig[0], 1, gun[2], me.dig[2], me.dig[1], gun[5] or 30)
                elif me.dig and me.name == "Zerg Lurker":
                    if gap <= 192:
                        gun = (20, 1, 3, 37, 192, 30)
                if gun[4] == 384 and d < 64:    # 시즈 모드는 바로 앞을 못 쏜다
                    me.aim = None
                    continue
                if gap <= gun[4]:
                    me.hot = True
                    if me.melee:
                        if aim.busy >= 3.2 * (aim.r + me.r) / me.r:
                            me.aim = None
                            continue
                        aim.busy += 1
                    if me.cd <= 0:
                        if me.drug and skilled and me.stim <= 0 and me.hp > 25:
                            me.hp, me.stim = me.hp - 10, 220
                        hurt(aim, gun[0], gun[2], gun[1])
                        if gun[5]:
                            for f in others:
                                if f is not aim and f.flyer == aim.flyer and abs(f.x - aim.x) + abs(f.y - aim.y) < gun[5] * 1.4:
                                    hurt(f, gun[0] * .5, gun[2])
                        elif me.bounce:
                            two = sorted((f for f in others if f is not aim and abs(f.x - aim.x) + abs(f.y - aim.y) < 96),
                                         key=lambda f: abs(f.x - aim.x))[:2]
                            for f, share in zip(two, (.33, .11)):
                                hurt(f, gun[0] * share, gun[2])
                        me.cd = gun[3]
                        if me.burst:
                            me.hp = 0
                            break
                    elif skilled and not me.melee and not me.dig and me.cd > DT:
                        bite = (aim.air if me.flyer else aim.ground)
                        if bite and bite[4] + 24 < gun[4] and gap < gun[4] * .85 + 8 and me.speed > .7 * aim.speed:
                            me.x = min(right, max(left, x - dx / d * me.speed * DT))    # 쏘고 빠진다
                            me.y = min(half, max(-half, y - dy / d * me.speed * DT + rng.uniform(-6, 6)))
                    continue
                if k == 1 and not me.hot:       # 순찰하다가 가까워지면 문다
                    if gap > NOTICE:
                        dx, dy, d = -1., 0., 1.
                    else:
                        me.hot = True
                step = min(me.speed * DT * (1.4 if me.stim > 0 else 1), max(gap, 4))
                if step > 0 and me.speed:
                    me.x = min(right, max(left, x + dx / d * step))
                    me.y = min(half, max(-half, y + dy / d * step + rng.uniform(-4, 4)))
            sides = [[u for u in side if u.hp > 0] for side in sides]
            if not sides[1] or not (sides[0] or more):
                break
    return (*(sum(u.worth * (u.hp + u.sh) for u in side) / s for side, s in ((sides[1], start[1]), (sides[0], start[0]))), t / FPS)


def share(name: str, foes: list[str], hand: float, seeds=(1, 2, 3), stats: dict | None = None, **field) -> tuple[float, float]:
    """이 유닛 하나가 적 전체의 몇 몫인지와 싸움의 길이(초). 0.25 면 넷이 있어야 비긴다.

    힘은 머릿수의 제곱으로 겨룬다고 보고(란체스터), 남은 몫에서 비기는 수를 되짚는다.
    """
    def battle(n):
        """n 기로 겨뤘을 때 (이겼나, 힘의 비, 초)."""
        runs = [fight([name] * n, foes, s, hand, stats=stats, **field) for s in seeds]
        q, r, t = (sum(x[i] for x in runs) / len(runs) for i in range(3))
        if q < .02:
            return True, 1 / math.sqrt(max(.03, 1 - r * r)), t
        return False, math.sqrt(max(.0004, 1 - q * q if len(foes) > 1 else 1 - q)), t

    low, high, got = 0, None, {}
    for n in (1, 2, 4, 8, MOST):
        got[n] = battle(n)
        if got[n][0]:
            high = n
            break
        low = n
    if high is None:                            # 모아도 못 이긴다. 절반도 못 잡으면 쓸모없는 것으로 본다
        return (got[MOST][1] / MOST if got[MOST][1] > .7 else 0.), got[MOST][2]
    while high - low > 1:
        n = (low + high) // 2
        got[n] = battle(n)
        low, high = (low, n) if got[n][0] else (n, high)
    need = [min(high, high / got[high][1])] if high == 1 else [min(high, max(low, n / got[n][1])) for n in (low, high)]
    return min(4., len(need) / sum(need)), got[high][2]
