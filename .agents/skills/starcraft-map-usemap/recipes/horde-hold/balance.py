"""길 하나를 모의로 굴려 난이도를 숫자로 낸다: python3 balance.py [--hordes N] [--unit 이름]

게임이 아니라 어림이다. 유닛은 점이고 서로 밀지 않으며, 길은 곧은 띠로 편다. 가정은 NOTES.md 에 있다.
"""
import argparse
import math
import random
from concurrent.futures import ProcessPoolExecutor

import waves

STEP = 8                      # 한 번에 굴리는 프레임
SECOND = waves.FRAMES
LANE = 150                    # 싸움터 폭의 절반(픽셀)
CORE_X = -620                 # 두 갈래가 만나는 곳을 0 으로 볼 때 신전의 자리
ORDER = ["Protoss Zealot", "Protoss Dragoon", "Protoss Dragoon", "Protoss Reaver",
         "Protoss Photon Cannon"]
AIR_ORDER = ["Protoss Dragoon", "Protoss Dragoon", "Protoss Photon Cannon"]
# 노는 법. 이름이 "만"으로 끝나는 것은 한 가지만 되풀이하는 경우다
WAYS = {"섞기": {}, "강화 없이": {"upgrade": False}, "리버 없이": {"skip": "Protoss Reaver"},
        "드라군 없이": {"skip": "Protoss Dragoon"},
        "질럿만": {"only": "Protoss Zealot"}, "드라군만": {"only": "Protoss Dragoon"},
        "리버만": {"only": "Protoss Reaver"}, "캐논만": {"only": "Protoss Photon Cannon"},
        "계속 더 부르기": {"call": True}, "상점 안 쓰기": {"shop": False}}
POST = {"Protoss Zealot": 60, "Protoss Dragoon": -40, "Protoss Photon Cannon": -20,
        "Protoss Reaver": -110}
FIGHT = {                     # 사거리, 쿨다운, 타격 수, 보급, 속도(픽셀/프레임)
    "Protoss Zealot": (15, 22, 2, 2, 4.0), "Protoss Dragoon": (128, 30, 1, 2, 5.0),
    "Protoss Reaver": (256, 60, 1, 4, 1.8), "Protoss Photon Cannon": (224, 22, 1, 0, 0)}
# 솜씨: 번 돈 가운데 병력으로 바꾸는 몫, 새로 사기까지 쉬는 초, 스캐럽을 채워 두는 비율
SKILL = {"서툶": (.60, 6.0, .5), "보통": (.85, 2.5, .8), "능숙": (1.0, 1.0, 1.0)}


class Body:
    __slots__ = ("kind", "x", "y", "hp", "sh", "max_sh", "dmg", "reach", "cool", "hits", "speed",
                 "ready", "target", "splash", "small", "post", "armor", "crowd", "air")


def _enemy(rng, stats, unit, spec, speed, boss):
    b = Body()
    _w, reach, cool, hits, _k, splash = waves.weapon_of(stats, unit)
    b.kind, b.x, b.y = boss, 0.0, rng.uniform(-LANE, LANE)
    b.hp, b.sh, b.max_sh, b.dmg = spec["hp"], 0, 0, spec["damage"]
    b.reach, b.cool, b.hits, b.speed = max(reach, 20), cool, hits, speed
    b.ready, b.target, b.splash = 0, None, splash
    b.small = {1: .5, 2: .75, 3: 1.0}[stats[str(unit)]["size"]]
    b.post, b.armor, b.crowd, b.air = 0, spec["armor"], 0, stats[str(unit)]["flyer"]
    return b


def _defender(rng, rules, name, up):
    d, (reach, cool, hits, _s, speed) = rules["defence"][name], FIGHT[name]
    b = Body()
    b.kind, b.post, b.y = name, POST[name] + rng.uniform(-25, 25), rng.uniform(-LANE, LANE)
    b.x = b.post
    b.hp, b.sh, b.max_sh = d["hp"], d["shields"], d["shields"]
    gun = rules["defence"]["Protoss Scarab"] if name == "Protoss Reaver" else d
    b.dmg = gun["damage"] + (gun["bonus"] if "13" in up or name == "Protoss Reaver" and "13" in up else 0)
    b.reach, b.cool, b.hits, b.speed = reach, cool, hits, speed
    b.ready, b.target, b.splash, b.small = rng.randrange(cool), None, 60 if name == "Protoss Reaver" else 0, 1.0
    b.armor, b.crowd, b.air = d["armor"] + ("5" in up), 0, False
    return b


def _hit(b, damage, factor=1.0):
    if b.sh >= damage:
        b.sh -= damage
        return
    damage -= b.sh
    b.sh = 0
    b.hp -= max(.5, (damage - b.armor) * factor)


def track(rules, stats, horde, speeds, hordes, skill, seed, way="섞기"):
    """길 하나를 1초쯤마다 끊어 굴린다. 지금까지 샌 수를 내주고, 참을 받으면 적을 쓸어 낸다."""
    rng = random.Random(seed)
    mixed = AIR_ORDER if stats[str(horde)]["flyer"] else ORDER
    way = WAYS[way]
    order = [way["only"]] if "only" in way else [n for n in mixed if n != way.get("skip")]
    goods = {item["do"]: dict(item) for item in rules["shop"] if isinstance(item["do"], str)}
    if not way.get("shop", True):
        goods = {}
    spend, pause, scarabs = SKILL[skill]
    sizes = waves.wave_sizes(hordes, rules)
    spec_h = waves.enemy_stats(stats, horde, rules["horde"])
    pay = rules["bounty"]
    worth = stats[str(horde)]["destroy_score"]
    money, bank, up = rules["start_minerals"] * 1.0, 0.0, set()
    ours = [_defender(rng, rules, n, up) for n, c in rules["start_units"].items() if n in FIGHT for _ in range(c)]
    ours += [_defender(rng, rules, "Protoss Photon Cannon", up) for _ in range(2)]
    supply_have, building, turn = 9 + 8 * 3, [], 0
    foes, coming = [], []
    leaked = steps = 0
    travel = 1500            # 적이 나오는 곳에서 싸움터까지(픽셀)
    clock, number, next_wave, next_buy = 0.0, 0, rules["first_wait"], 0.0
    dt = STEP / SECOND
    while True:
        clock += dt
        if clock >= next_wave and number < len(sizes):
            size = sizes[number]
            number += 1
            crest = waves.is_crest(number, len(sizes), rules)
            if number > 1:
                money += rules["wave_grant"] * spend
                bank += rules["wave_grant"] * (1 - spend)
            for i in range(size):
                coming.append([clock + i * 1.3, waves.HORDE_SIZE, None])
            coming += [[clock, b["count"], b] for b in rules["boss_list"] if b["wave"] == number]
            coming.sort(key=lambda c: c[0])
            next_wave = clock + rules["crest_wait" if crest else "wave_wait"]
        while coming and coming[0][0] <= clock:
            _t, n, boss = coming.pop(0)
            for _ in range(n):
                kind = boss["unit"] if boss else horde
                b = _enemy(rng, stats, kind, boss or spec_h, speeds[str(kind)], boss)
                b.x = travel + rng.uniform(-90, 90)
                foes.append(b)
        # 사들이기
        if clock >= next_buy:
            for uid in ("13", "5"):
                if way.get("upgrade", True) and number >= 5 and uid not in up and money >= rules["upgrades"][uid]["minerals"]:
                    money -= rules["upgrades"][uid]["minerals"]
                    building.append((clock + rules["upgrades"][uid]["seconds"], uid))
                    up.add(uid + "?")
                    up.add(uid)
                    break
            else:
                name = order[turn % len(order)]
                d = rules["defence"][name]
                need = FIGHT[name][3]
                used = sum(FIGHT[b.kind][3] for b in ours) + sum(FIGHT[n][3] for _t, n in building if n in FIGHT)
                if used + need > 196:
                    name, need = "Protoss Photon Cannon", 0
                    d = rules["defence"][name]
                if used + need > supply_have:
                    if money >= rules["defence"]["Protoss Pylon"]["minerals"]:
                        money -= rules["defence"]["Protoss Pylon"]["minerals"]
                        supply_have += 8
                        next_buy = clock + pause / 2
                elif money >= d["minerals"] and len(building) < 3:
                    money -= d["minerals"]
                    building.append((clock + d["seconds"], name))
                    turn += 1
                    next_buy = clock + pause
        for item in [i for i in building if i[0] <= clock]:
            building.remove(item)
            if item[1] in FIGHT:
                ours.append(_defender(rng, rules, item[1], up))
            else:
                for b in ours:
                    if item[1] == "13":
                        gun = "Protoss Scarab" if b.kind == "Protoss Reaver" else b.kind
                        b.dmg += rules["defence"][gun]["bonus"] if b.dmg == rules["defence"][gun]["damage"] else 0
                    elif item[1] == "5":
                        b.armor = rules["defence"][b.kind]["armor"] + 1
        # 상점: 뚫리면 싹쓸이, 라이프가 줄면 라이프, 밀리지 않으면 더 부르기
        item = goods.get("sweep")
        if item and item["limit"] and money >= item["price"] and sum(f.x < -200 for f in foes) >= 10:
            money, item["limit"] = money - item["price"], item["limit"] - 1
            foes = []
        item = goods.get("life")
        if item and item["limit"] and leaked >= 15 and money >= item["price"] * 2:
            money, item["limit"] = money - item["price"], item["limit"] - 1
            leaked -= item["amount"]
        item = goods.get("call")
        if item and item["limit"] and (way.get("call") and number or number > 3 and not foes and not coming
                                       and skill == "능숙"):
            money, item["limit"] = money + item["pay"] * spend, item["limit"] - 1
            bank += item["pay"] * (1 - spend)
            coming += [[clock + i * 1.3, waves.HORDE_SIZE, None] for i in range(item["hordes"])]
            coming.sort(key=lambda c: c[0])
        # 우리 편
        front = [f for f in foes if f.x < 500]
        for b in ours:
            b.sh = min(b.max_sh, b.sh + 7 / 256 * STEP)
            b.ready -= STEP
            t = b.target
            if t is None or t.hp <= 0:
                b.target = t = None
                seek = max(b.reach, 150 if b.speed and b.reach < 50 else b.reach)
                best = seek + 40
                for f in front:
                    if f.air and b.kind in ("Protoss Zealot", "Protoss Reaver"):
                        continue
                    dist = abs(f.x - b.x) + abs(f.y - b.y) * .5
                    if dist < best:
                        best, b.target = dist, f
                t = b.target
            if t is None:
                if b.speed and b.x != b.post:
                    step = max(-b.speed * STEP, min(b.speed * STEP, b.post - b.x))
                    b.x += step
                continue
            dist = math.hypot(t.x - b.x, t.y - b.y)
            if dist > b.reach + 20:
                if b.speed:
                    k = min(1, b.speed * STEP / dist)
                    b.x += (t.x - b.x) * k
                    b.y += (t.y - b.y) * k
                if dist > 330:
                    b.target = None
            elif b.ready <= 0:
                if b.kind == "Protoss Reaver":
                    b.ready = b.cool / scarabs
                    room = [4, 7, 9]
                    for f in front:
                        away = math.hypot(f.x - t.x, f.y - t.y)
                        for ring, (radius, part) in enumerate(((20, 1), (40, .5), (60, .25))):
                            if away <= radius:
                                if room[ring] and not f.air:
                                    room[ring] -= 1
                                    _hit(f, b.dmg * part)
                                break
                else:
                    b.ready = b.cool
                    factor = t.small if b.kind == "Protoss Dragoon" else 1.0
                    for _ in range(b.hits):
                        _hit(t, b.dmg, factor)
        # 적
        for f in foes:
            if f.hp <= 0:
                gain = pay * stats[str(f.kind["unit"])]["destroy_score"] / worth if f.kind else pay
                money += gain * spend
                bank += gain * (1 - spend)
                continue
            f.ready -= STEP
            t = f.target
            if t is not None and t.hp <= 0:
                t = f.target = None
            if t is None and f.x < 500:
                best = max(f.reach + 60, 170)
                for b in ours:
                    if b.crowd >= 7 and f.reach < 50:
                        continue
                    dist = abs(f.x - b.x) + abs(f.y - b.y) * .5
                    if dist < best:
                        best, t = dist, b
                if t is not None:
                    f.target = t
                    t.crowd += f.reach < 50
            if t is None:
                f.x -= f.speed * STEP
                if f.x <= CORE_X:
                    f.hp = -1e9
                    leaked += f.kind["life"] if f.kind else 1
                continue
            dist = math.hypot(t.x - f.x, t.y - f.y)
            if dist > f.reach + 16:
                k = min(1, f.speed * STEP / dist)
                f.x += (t.x - f.x) * k
                f.y += (t.y - f.y) * k
            elif f.ready <= 0:
                f.ready = f.cool
                for _ in range(f.hits):
                    _hit(t, f.dmg)
        foes = [f for f in foes if f.hp > 0]
        if any(b.hp <= 0 for b in ours):
            ours = [b for b in ours if b.hp > 0]
        for b in ours:
            b.crowd = 0
        for f in foes:
            if f.target is not None and f.reach < 50:
                f.target.crowd += 1
        done = number == len(sizes) and not foes and not coming
        if done or clock > 9000:
            return
        steps += 1
        if steps % 3 == 0 and (yield leaked, number, len(ours), clock):
            foes = []
            money += rules["rescue_grant"] * spend
            bank += rules["rescue_grant"] * (1 - spend)


def play(job):
    """사람 여럿이 서로 돕지 않고 길을 하나씩 막는다. 신전의 라이프는 함께 쓴다."""
    rules, stats, horde, speeds, hordes, skills, seed, *way = job
    lanes = [track(rules, stats, horde, speeds, hordes, skill, seed * 10 + i, *way)
             for i, skill in enumerate(skills)]
    life = rules["life"] * len(skills)
    last, running, sweep, rescued = [(0, 0, 0, 0.0)] * len(lanes), set(range(len(lanes))), False, None
    while running:
        for i in list(running):
            try:
                last[i] = lanes[i].send(sweep if last[i][3] else None)
            except StopIteration:
                running.discard(i)
        lost, wave = sum(r[0] for r in last), max(r[1] for r in last)
        sweep = False
        if lost >= life:
            return {"won": False, "life": 0, "wave": wave, "rescued": rescued, "clock": last[0][3]}
        if rescued is None and lost >= life * (1 - rules["rescue_at"]):
            rescued, sweep = wave, True
    return {"won": True, "life": 1 - lost / life, "wave": wave, "rescued": rescued,
            "clock": max(r[3] for r in last), "army": [r[2] for r in last]}


def jobs_for(plan, skills, tries, way="섞기"):
    speeds = {str(r.get("twin", r["id"])): r["speed"] for r in plan.roster["enemies"]}
    speeds.update({str(r["id"]): r["speed"] for r in plan.roster["enemies"]})
    return [({**plan.rules, "shop": plan.shop}, plan.stats, plan.unit, speeds, plan.hordes, skills, s, way)
            for s in range(tries)]


def report(plan, tries=10, parties=None, ways=("섞기",)):
    """인원·솜씨·노는 법마다 이긴 판 수, 진 웨이브, 남은 라이프."""
    parties = parties or [(name,) * n for n in (1, 2, 4) for name in SKILL] + [("보통", "보통", "보통", "서툶")]
    cases = [(p, w) for p in parties for w in ways]
    jobs = [j for p, w in cases for j in jobs_for(plan, p, tries, w)]
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(play, jobs))
    out = []
    for i, (party, way) in enumerate(cases):
        rows = results[i * tries:(i + 1) * tries]
        lost = [r["wave"] for r in rows if not r["won"]]
        out.append({"party": party, "way": way, "wins": tries - len(lost), "tries": tries,
                    "fail": sum(lost) / len(lost) if lost else None,
                    "life": sum(r["life"] for r in rows) / tries,
                    "rescued": sum(r["rescued"] is not None for r in rows)})
    return out


def main():
    import recipe
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--unit", default="저글링")
    p.add_argument("--leader")
    p.add_argument("--hordes", type=int)
    p.add_argument("--level", default="보통")
    p.add_argument("--add", action="append", default=[])
    p.add_argument("--tries", type=int, default=20)
    args = p.parse_args()
    plan = recipe.Plan(recipe.unit_table(), args.unit, args.leader, args.hordes, add=args.add, level=args.level)
    print(f"{plan.labels['unit']} {plan.hordes}부대, 웨이브 {len(plan.sizes)}번 {plan.sizes}")
    fits = {"쉬움": "서툶", "보통": "보통", "어려움": "능숙"}[args.level]
    rows = report(plan, args.tries) + report(plan, args.tries, [(fits,)], [w for w in WAYS if w != "섞기"])
    for row in rows:
        fail = f", 질 때는 평균 {row['fail']:.0f}/{len(plan.sizes)}번째 웨이브" if row["fail"] else ""
        print(f"{len(row['party'])}인 {'·'.join(row['party'])} [{row['way']}]: {row['wins']}/{row['tries']}판 승리, "
              f"남은 라이프 {row['life']:.0%}, 신전 도움 {row['rescued']}판{fail}")


if __name__ == "__main__":
    main()
