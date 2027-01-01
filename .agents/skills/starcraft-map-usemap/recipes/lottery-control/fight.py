"""싸움 어림: 복권에서 나온 유닛 하나가 단계마다 적의 몇 몫을 감당하는지 잰다.

게임을 돌리는 것이 아니라 근사다. 내 부대를 가운데에, 적을 나오는 자리에 놓고 6프레임마다 한 번씩 움직인다. 길막·시야·
투사체가 나는 시간·저그 체력 회복은 넣지 않았고 마법은 거칠다. 능력치는 설치본(units.dat·weapons.dat)에서 읽는다.
"""
from __future__ import annotations

import functools
import json
import math
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402
import unit_facts  # noqa: E402

DT, FPS = 6, 23.8                               # 한 걸음의 프레임 수. 가장 빠름에서 1초 = 23.8프레임
LIMIT = 420 * FPS                               # 이보다 길어지면 거기서 끊고 남은 것으로 센다
# 피해 종류(1 폭발형, 2 진동형, 3 일반형)와 상대 크기(1 작음, 2 중간, 3 큼)의 배율
FACTOR = {0: (1, 1, 1, 1), 1: (1, .5, .75, 1), 2: (1, 1, .5, .25), 3: (1, 1, 1, 1), 4: (1, 1, 1, 1)}
NOTICE = 288                                    # 순찰하던 적이 사람을 무는 거리(픽셀)
CLOCK = 15.5                                    # 화면 시계의 숫자 1 이 줄어드는 프레임
MOST = 64                                       # 한 유닛을 몇 기까지 모아 재나. 네 명에 맞춘 적은 16기로는 못 재는 유닛이 많다


@functools.lru_cache(maxsize=1)
def facts() -> dict:
    """모든 유닛의 사실. 표에 적은 유닛은 적은 값 그대로, 없는 유닛은 공용 표(unit_facts)에서 가져온다."""
    with open(os.path.join(HERE, "data", "units.json"), encoding="utf-8") as f:
        got = json.load(f)
    return {**got["units"], **{u: derive(u, got["more"].get(u, {})) for u in dat() if u not in got["units"]}}


def derive(name: str, more: dict) -> dict:
    """표에 없는 유닛 하나. pull 이나 foe 가 False 면 why 가 그 까닭이다."""
    row, walk, arms = dat()[name], unit_facts.pace(name), [unit_facts.gun(name, k) for k in ("ground", "air")]
    out = {"ko": re.sub(r"^(Terran|Zerg|Protoss) ", "", name), "speed": [walk or 0, unit_facts.pace(name, True) or 0], "loaned": True, **more}
    why = unit_facts.limits(name)
    if unit_facts.building(name):
        out["building"] = True
        why.append("트리거로 만든 건물은 그 자리에 유닛이 있거나 크립이나 힘이 없으면 안 나옵니다. 일꾼이 짓게 하세요(build)")
    elif walk is None:
        why.append("움직이거나 싸우는 유닛이 아닙니다")
    if why:
        return {**out, "pull": False, "foe": False, "why": ". ".join(why)}
    if not walk:
        out.update(pull=False, why="제자리에서 못 움직입니다")
    if name in unit_facts.FASTER:
        out["up"] = [unit_facts.FASTER[name]]
    if arms[1]:
        out["air_cd"] = arms[1]["cooldown"]
    if name in unit_facts.AMMO:                 # 탄은 트리거가 채운다. 인터셉터는 여덟 대가 함께 쏘는 것으로 본다
        g, child = arms[0], unit_facts.AMMO[name]
        flock = child == "Protoss Interceptor"
        out.update(child=child, hangar=8 if flock else 5, air=flock, gun=[g["damage"], 8 if flock else 1, g["type"], g["cooldown"], g["range"], 0 if flock else 40])
    if name in unit_facts.DIES:
        out["burst"] = True
    if row["spellcaster"]:
        out["energy"] = 80
    if not any(arms) and "spell" not in out and not out.get("builder"):
        out["support"] = True                   # 혼자서는 적을 못 잡는다
    if row["permanent_cloak"]:
        out["hidden"] = True
    if "foe" not in out and (told := "탐지기가 있어야 보입니다" if row["permanent_cloak"] else "마법이 어림에 없습니다" if row["spellcaster"] and not any(arms)
                             else unit_facts.rough(name) if name in unit_facts.DIES else None):
        out["foe"] = told
    return out


def hits(name: str, flyer: int, mine: bool = False) -> bool:
    """이 유닛이 땅(0)이나 하늘(1)에 있는 것을 때릴 수 있나. 피해를 주거나 뺏는 마법(7 이레디에잇, 13 브루들링, 15 플레이그, 19 스톰, 27 마인드 컨트롤)도 친다."""
    if {7, 13, 15, 19, 27}.intersection(facts()[name].get("tech", ())):
        return True
    return not (mine and facts()[name].get("builder")) and unit_facts.gun(name, "air" if flyer else "ground") is not None


def touch(mine: str, foe: str) -> bool:
    """둘 가운데 하나라도 상대를 때릴 수 있나. 아니면 둘만 남았을 때 싸움이 안 끝난다."""
    air = lambda u: bool(dat()[u]["flyer"])
    return hits(mine, air(foe), True) or hits(foe, air(mine))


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


def shots(name: str, stats: dict) -> dict[int, tuple[int, int]]:
    """그 유닛이 쓰는 무기 번호 → 맵에 적힐 (피해, 업그레이드마다 느는 피해)."""
    own, out = stats.get(name, {}), {}
    first, second = (weapon(dat()[name], k) for k in ("ground", "air"))
    if first:
        out[first["ground_weapon"]] = own.get("damage", first["ground_damage"]), own.get("bonus", first["ground_bonus"])
    if second and second["air_weapon"] not in out:
        pre = "air_" if first else ""
        out[second["air_weapon"]] = own.get(pre + "damage", second["air_damage"]), own.get(pre + "bonus", second["air_bonus"])
    return out


class One:
    """유닛 하나. mine 이면 사람 것이라, 잠그지 않은(off) 속업·사업·기술이 끝나 있다."""
    __slots__ = ("name", "hp", "sh", "full", "armor", "size", "r", "flyer", "speed", "ground", "air", "melee", "x", "y",
                 "cd", "aim", "busy", "hot", "spell", "drug", "stim", "dig", "burst", "bounce", "locked", "worth", "reach", "mine", "built")

    def __init__(self, name: str, mine: bool, stats: dict, ups: dict, off: tuple = ((), ()), left: float = 1.):
        row, f = dat()[name], facts()[name]
        slow, dumb = not set(off[0]).isdisjoint(f.get("up", ())), not set(off[1]).isdisjoint(f.get("tech", ()))
        side = int(mine and not slow)
        own, ups = stats.get(name, {}), ups if mine else {}
        self.name, self.mine = name, mine
        self.hp, self.sh = own.get("hp", row["hp"]), own.get("shields", row["shields"])
        self.full = self.hp + self.sh
        self.hp, self.sh = self.hp * left, self.sh * left
        self.armor = own.get("armor", row["armor"]) + (f.get("plate", 0) if mine else 0) + ups.get(row["armor_upgrade"], 0)
        self.size, self.flyer = row["size"] or 1, row["flyer"]
        self.r = sum(row["body"]) / 4
        self.speed = f["speed"][side]
        self.ground, self.air = self.guns(row, f, mine and not slow, ups, shots(name, stats))
        self.built = f.get("building", False)   # 지은 건물. 이것만 남으면 진 것이다
        if f.get("builder") and mine:                    # 일꾼은 싸우지 않고 뒤에 있는 것으로 본다
            self.ground = self.air = None
        self.reach = max((g[4] for g in (self.ground, self.air) if g), default=0)
        self.melee = self.reach <= 40
        self.cd, self.aim, self.busy, self.hot, self.locked = 0, None, 0, False, 0
        self.spell = f.get("spell") if mine and not dumb else None
        self.drug, self.stim = mine and not dumb and f.get("drug", False), 0
        self.dig = f.get("dig") if mine and not dumb else None
        self.burst, self.bounce = f.get("burst", False), f.get("bounce", False)
        self.worth = max(row["destroy_score"], 25)

    @staticmethod
    def guns(row, f, quick, ups, hits_for):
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
            reach = g[f"{kind}_range"] + (f.get("reach", 0) + (f.get("air_reach", 0) if kind == "air" else 0) if quick else 0)
            if quick and "fast" in f:
                cd = f["fast"]
            damage, bonus = hits_for[g[f"{kind}_weapon"]]
            out.append((damage + ups.get(g[f"{kind}_dmg_upgrade"], 0) * bonus, hits, g[f"{kind}_dmg_type"], max(cd, 1), reach, g["splash_medium"]))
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
    near = [f for f in foes if math.hypot(f.x - me.x, f.y - me.y) < 288 and f.locked <= 0]
    if me.spell == "lock":
        near = [f for f in near if dat()[f.name]["mechanical"]]
        if near:
            max(near, key=lambda f: f.worth).locked = 1048     # 프레임. 44초쯤 뒤에 풀린다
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


def fight(mine: list, waves: list[dict], seed: int, hand: float, place: dict | None = None, aim: dict | None = None,
          stats: dict | None = None, ups: dict | None = None, off: tuple = ((), ()), more=None) -> tuple[float, list, float]:
    """(적의 남은 몫. 0 이면 이겼다, 살아남은 내 유닛 [(이름, 남은 체력의 몫)], 걸린 초).

    mine 은 이름이나 (이름, 남은 체력의 몫). waves 는 {"foes": {유닛: 수}, "from": [자리], "order", "after"}, place 는 {"spots": {자리: (x, y)}, "wide"}
    로 내 자리를 (0, 0) 으로 본 픽셀이다. aim 은 {"hold": 시계 숫자} 나 {"leader": 유닛}, 없으면 다 잡아야 이긴다.
    hand 는 손을 쓰는 정도다(0 어택땅만, 1 빈틈없이). 손을 쓰면 쏘고 빠지고, 약한 적부터 잡고, 기술을 쓴다.
    more(적의 남은 몫, 살아 있는 내 유닛) 은 트리거 한 바퀴마다 불려, 그때 새로 긁은 유닛 이름들을 돌려준다.
    """
    rng, stats, ups, aim = random.Random(seed), stats or {}, ups or {}, aim or {}
    place = place or {"spots": {}, "wide": 480}
    spots, half = place["spots"], place["wide"] / 2
    left, right = min([0, *(x for x, _ in spots.values())]) - 160., max([0, *(x for x, _ in spots.values())] or [1300]) + 160.
    top, bottom = min([0, *(y for _, y in spots.values())]) - half, max([0, *(y for _, y in spots.values())]) + half

    def enter(names, x0, y0, own):
        out, room = [], 12 * math.sqrt(len(names)) + 12
        for n in names:
            n, part = (n, 1.) if isinstance(n, str) else n
            u = One(n, own, stats, ups, off, part)
            u.x, u.y, u.cd = x0 + rng.uniform(-room, room), y0 + rng.uniform(-room, room), rng.randrange(12)
            out.append(u)
        return out
    todo, whole = [], 0.
    for w in waves:
        band = [(n, spots.get(w["from"][i % len(w["from"])], (1300., 0.))) for i, n in enumerate(u for u, k in w["foes"].items() for _ in range(k))]
        todo.append((w["after"], band, w["order"]))
        whole += sum(max(dat()[n]["destroy_score"], 25) * (stats.get(n, {}).get("hp", dat()[n]["hp"]) + stats.get(n, {}).get("shields", dat()[n]["shields"])) for n, _ in band)
    sides, t, due, stay = [enter(mine, 0., 0., True), []], 0, 0., set()
    chief, until = aim.get("leader"), aim.get("hold", 0) * CLOCK

    def remains():
        if until:
            return max(0., 1 - t / until)
        wait = sum(max(dat()[n]["destroy_score"], 25) * (dat()[n]["hp"] + dat()[n]["shields"]) for _, band, _ in todo for n, _ in band)
        return min(1., (sum(u.worth * (u.hp + u.sh) for u in sides[1]) + wait) / (whole or 1))
    while t < max(LIMIT, until):
        if todo and (not sides[1] or todo[0][0] != "clear" and t >= todo[0][0] * CLOCK):
            _, band, order = todo.pop(0)
            for at in dict.fromkeys(p for _, p in band):
                fresh = enter([n for n, p in band if p == at], *at, False)
                sides[1] += fresh
                stay.update(id(u) for u in fresh if order == "hold")
        won = until and t >= until or not sides[1] and not todo or chief and not any(u.name == chief for u in sides[1]) and not any(n == chief for _, band, _ in todo for n, _ in band)
        if won:
            return 0., [(u.name, (u.hp + u.sh) / u.full) for u in sides[0]], t / FPS
        if not (sides[0] or more):
            break
        if t % 300 == 0 and not more and not any(u.reach or u.spell for u in sides[0]):
            break                               # 남은 것이 메딕뿐이다
        if not more and sides[1] and not todo and all(u.built for u in sides[0]) and all(id(u) in stay or not u.speed for u in sides[1]) and t > 300 \
                and not any(u.hot for u in sides[1]):
            break                               # 포토 캐논뿐인데 적이 다가오지 않는다
        t += DT
        if more and t % 30 == 0:
            fresh = more(remains(), sides[0])
            sides[0] += enter(fresh or (), 0., 0., True)
            if fresh is None and all(u.built or not todo and not u.spell and not any((u.air if f.flyer else u.ground) or (f.air if u.flyer else f.ground) for f in sides[1]) for u in sides[0]):
                break                           # 유닛도 복권도 없다. 건물이나, 적과 서로 못 때리는 유닛만 남아도 진다
        for k in (0, 1) if rng.random() < .5 else (1, 0):
            army, others = sides[k], sides[1 - k]
            for u in others:
                u.busy = 0
            for me in tuple(army):
                if me.hp <= 0:
                    continue
                if me.locked > 0:
                    me.locked -= DT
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
                    can = [f for f in others if f.hp > 0 and (me.air if f.flyer else me.ground)]    # 방금 죽은 적은 이 순간이 끝나야 빠진다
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
                        me.aim = None
                        if k == 0:
                            far = math.hypot(x, y) or 1.
                            me.x, me.y = x - x / far * min(far, me.speed * DT), y - y / far * min(far, me.speed * DT)
                        continue
                    if me.melee:                # 자리가 찬 적은 건너뛴다
                        free = [f for f in can if f.busy < 3.2 * (f.r + me.r) / me.r]
                        can = free or can
                    aim = min(can, key=lambda f: (f.x - x) ** 2 + (f.y - y) ** 2)
                    if skilled and not me.melee:
                        reach = (me.air if aim.flyer else me.ground)[4]
                        close = [f for f in can if math.hypot(f.x - x, f.y - y) - f.r - me.r <= reach]
                        if close:
                            aim = min(close, key=lambda f: f.hp + f.sh + 1000 * (f.locked > 0))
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
                            me.y = min(bottom, max(top, y - dy / d * me.speed * DT + rng.uniform(-6, 6)))
                    continue
                if k == 1 and not me.hot:       # 순찰하다가 가까워지면 문다
                    if gap > NOTICE:
                        dx, dy, d = -x, -y, math.hypot(x, y) or 1.
                        if d < 60 or id(me) in stay:
                            continue
                    else:
                        me.hot = True
                step = min(me.speed * DT * (1.4 if me.stim > 0 else 1), max(gap, 4))
                if step > 0 and me.speed:
                    me.x = min(right, max(left, x + dx / d * step))
                    me.y = min(bottom, max(top, y + dy / d * step + rng.uniform(-4, 4)))
            sides = [[u for u in side if u.hp > 0] for side in sides]
            if not sides[1] or not sides[0]:
                break
    return max(remains(), .001), [], t / FPS


def share(name: str, waves: list[dict], hand: float, seeds=(1, 2, 3), **kw) -> tuple[float, float]:
    """이 유닛 하나가 적 전체의 몇 몫인지와 싸움의 길이(초). 0.25 면 넷이 있어야 비긴다.

    힘은 머릿수의 제곱으로 겨룬다고 보고(란체스터), 남은 몫에서 비기는 수를 되짚는다.
    """
    many = sum(sum(w["foes"].values()) for w in waves) > 1

    def battle(n):
        """n 기로 겨뤘을 때 (이겼나, 힘의 비, 초)."""
        runs = [fight([name] * n, waves, s, hand, **kw) for s in seeds]
        q, r, t = (sum(v) / len(runs) for v in ([x[0] for x in runs], [sum(k for _, k in x[1]) / n for x in runs], [x[2] for x in runs]))
        if q < .02:
            return True, 1 / math.sqrt(max(.03, 1 - r * r)), t
        return False, math.sqrt(max(.0004, 1 - q * q if many else 1 - q)), t

    low, high, got = 0, None, {}
    for n in (1, 2, 4, 8, 16, 32, MOST):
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
