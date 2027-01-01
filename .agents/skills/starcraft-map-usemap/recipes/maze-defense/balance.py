"""설계가 놀이가 되는지 숫자로 본다.

    python3 balance.py 내설계/design.json              모의 결과를 방법과 솜씨마다 보여 준다
    python3 balance.py 내설계/design.json --tune 300   300초 동안 수치를 조금씩 흔들어 기준에 맞는 값을 찾아 design.tuned.json 에 적는다

레인 하나를 처음부터 끝까지 돌린다. 적은 설계가 정한 줄기대로 나와 실제 지형에서 잰 가장 짧은 길을 걷고, 터의 유닛은 사거리 안에서
가장 가까운 적을 쏜다. 적끼리 밀거나 엉키는 것, 뽑기, 라이프를 사는 것은 들어 있지 않다. 탱크는 늘 시즈 모드라고 본다.
"""
import argparse
import copy
import json
import math
import os
import random
import tempfile
import time

from recipe import Design, RecipeError, draw, load, optioned, real, unit_table

STEP = .25                    # 초
TILES = 23.81 / 32            # 픽셀/프레임 → 타일/초
REACH = .6                    # 사거리는 몸 가장자리끼리 잰다. 두 유닛의 반지름을 더한 타일
REGEN = .744                  # 마나가 1초에 차는 양
GAMES = 4                     # 방법마다 돌려 보는 판. 뜻한 방법은 다 이기고, 섞은 것은 한 판까지 져도 되고, 한 가지만 쓴 것은 한 판까지 이겨도 된다
FIRST = 8                     # 처음 이만큼의 코인은 유닛부터 산다
LEVELS = {                    # 모은 코인 가운데 바로 쓰는 몫, 다시 사기까지 쉬는 초, 좋은 자리에 세우는 몫, 스톰을 제때 쓰는 몫
    "서툶": (.7, 14, .5, .35),
    "보통": (.9, 7, .8, .7),
    "능숙": (1, 3, 1, .95),
}
# 최소 품질의 기준. 까닭은 NOTES.md 의 '최소 품질' 표에 있다
LIMIT = {"length": 60, "wind": 2.5, "turns": 8, "cover": .2, "even": .08, "idle": 45}
TASTE = {"cover": .35, "groups": 5, "most": .6, "black": .01, "prize": (.6, 1.4), "press": .15, "stuck": .85}      # 넘어도 거절하지 않고 알리기만 한다
# 설계가 고른 난이도마다: 방법을 견줄 솜씨, 뜻한 방법이 이겨야 하는 판 수(GAMES 가운데)와 남는 라이프의 몫, 보통과 서툰 솜씨가 이겨도 되는 판 수의 폭,
# 서툰 솜씨가 적어도 가야 하는 단계의 몫, 쓸 만한 방법들의 가운데 라이프가 넘으면 안 되는 몫
GRADE = {
    "쉬움": {"hand": "보통", "wins": (4, 4), "lives": (.5, 1), "mid": (4, 4), "weak": (3, 4), "far": 1, "ease": 1},
    "보통": {"hand": "보통", "wins": (4, 4), "lives": (.2, 1), "mid": (4, 4), "weak": (0, 4), "far": .7, "ease": .95},
    "어려움": {"hand": "능숙", "wins": (4, 4), "lives": (.1, 1), "mid": (0, 3), "weak": (0, 1), "far": .4, "ease": .9},
    "아주 어려움": {"hand": "능숙", "wins": (2, 4), "lives": (0, .8), "mid": (0, 2), "weak": (0, 1), "far": .25, "ease": .6},
}


class Lane:
    """레인 하나의 길들과 터. 길은 반 타일 토막으로 나누고, 입구가 여럿이면 뒤에 이어 붙인다."""

    def __init__(self, lines, court):
        self.points, self.paths = [], []           # paths: 입구마다 (첫 토막 번호, 토막 수)
        for line in lines:
            first, far = len(self.points), 0.0
            self.points.append(line[0])
            for a, b in zip(line, line[1:]):
                far += math.dist(a, b)
                if far >= .5 * (len(self.points) - first):
                    self.points.append(b)
            self.paths.append((first, len(self.points) - first))
        self.length = max(n for _f, n in self.paths) / 2
        spots = {}
        for x, y in court:
            spots.setdefault((x // 2, y // 2), []).append((x + .5, y + .5))
        self.blocks = [((sum(x for x, _y in c) / len(c), sum(y for _x, y in c) / len(c)), len(c)) for c in spots.values()]
        self.near = {}

    def seen(self, reach, path=None):
        """좋은 자리부터 [(닿는 길이, 덩이 번호, 가까운 토막부터)]. path 를 주면 그 입구의 길에 잘 닿는 자리부터 늘어놓는다."""
        if (reach, path) not in self.near:
            first, count = self.paths[path] if path is not None else (0, len(self.points))
            rows = []
            for n, (at, _room) in enumerate(self.blocks):
                bins = sorted((math.dist(at, p), i) for i, p in enumerate(self.points) if math.dist(at, p) <= reach)
                mine = sum(first <= i < first + count for _d, i in bins)
                if mine:
                    rows.append((mine / 2, n, [i for _d, i in bins]))
            self.near[reach, path] = sorted(rows, reverse=True)
        return self.near[reach, path]

    def cover(self, reach):
        """터 어디에선가 닿는 길의 몫."""
        return len({i for _l, _n, bins in self.seen(reach) for i in bins}) / len(self.points)


def deploy(d, lane, army, focus):
    """유닛을 2x2칸 덩이에 나눠 세운다. focus 만큼은 좋은 자리부터, 나머지는 어중간한 자리부터 채운다. 입구가 여럿이면 길마다 고르게 나눈다."""
    left = {n: room for n, (_at, room) in enumerate(lane.blocks)}
    posts, paths = [], [None] if len(lane.paths) == 1 else range(len(lane.paths))
    for key in sorted(army, key=lambda k: d.guns[k]["range"]):          # 짧게 쏘는 유닛이 먼저 앞자리를 잡는다
        gun = d.guns[key]
        for path in paths:
            table = lane.seen(gun["range"] + REACH, path)
            for share, start in ((focus, 0), (1 - focus, len(table) // 3)):
                n = army[key] * share / len(paths)
                for _far, block, bins in table[start:]:
                    fits = min(n, left[block] / gun["room"])
                    if fits > 0:
                        posts.append((key, block, fits, bins))
                        left[block] -= fits * gun["room"]
                        n -= fits
                    if n <= 0:
                        break
    return posts


def shopping(d, way, army, levels, spent, casters):
    """다음에 무엇을 살지: (종류, 이름, 코인)."""
    guns, total = way["guns"], sum(way["guns"].values())
    worth = {k: army.get(k, 0) * d.guns[k]["coins"] for k in guns}
    if way.get("caster") and worth and sum(worth.values()) >= way["caster"] * (casters + 1):
        return "caster", None, d.caster["coins"]
    if guns and (spent["army"] < FIRST or spent["up"] >= way["upgrade"] * (spent["up"] + spent["army"])) and way["upgrade"] < 1:
        key = min(guns, key=lambda k: (worth[k] / guns[k], k))
        return "army", key, d.guns[key]["coins"]
    share = {}
    for k in guns:
        share[d.guns[k]["lab"]] = share.get(d.guns[k]["lab"], 0) + guns[k] / total
    open_labs = [lab for lab in share if d.grow and levels[lab] < d.up["top"]]
    if not open_labs:
        key = max(guns, key=guns.get)
        return "army", key, d.guns[key]["coins"]
    lab = min(open_labs, key=lambda lab: ((levels[lab] - d.up["start"] + 1) / share[lab], lab))
    return "up", lab, (d.costs[lab]["minerals"] + d.costs[lab]["more"] * levels[lab]) / d.eco["minerals_per_coin"]


def play(d, lane, way, level="보통", seed=1, lives=None):
    """한 레인 한 판. 적은 d.steps 의 줄기대로 나오고, goal 에 따라 끝난다."""
    rng, (spend, pause, focus, cast) = random.Random(seed), LEVELS[level]
    army, levels, spent = {}, dict.fromkeys(d.labs, d.up["start"]), {"up": 0, "army": 0, "caster": 0}
    coins, kills, casters, charge = float(d.eco["start_coins"]), 0, 0, []
    lives = d.eco["lives"] / (d.party if d.together and not d.eco.get("lives_per_player") else 1) if lives is None else lives
    now, shop, step, left, waits, made = 0.0, 4.0, -1, float(real(d.eco["ready_clock"])), [0.0] * 4, [0] * 4
    walkers, posts, cool, leaks, peak, crowded = [], [], {}, [0] * len(d.steps), 0, 0
    deep, bought_at, idle = {}, 0.0, 0.0         # 적의 종류마다 가장 멀리 간 곳(길의 몫), 아무것도 못 산 가장 긴 시간
    hunted, target, won = 0, d.goal.get("foe"), False
    want = sum(x["count"] for s in d.steps for x in s.streams if x["foe"] == target) if target else 0
    paths, bombs = lane.paths, way.get("bomb")
    while lives > 0 and now < 5400:
        now += STEP
        left -= STEP
        if left <= 0 and step < len(d.steps):
            step += 1
            left = d.steps[step].seconds if step < len(d.steps) else 1e9
            if step < len(d.steps):
                made = [0] * 4
                for k, x in enumerate(d.steps[step].streams):
                    waits[k] = x["after"] or waits[k]
                coins += d.eco.get("step_coins", 0) if step else 0
        if 0 <= step < len(d.steps):
            for k, x in enumerate(d.steps[step].streams):
                waits[k] -= STEP
                foe = d.foes[x["foe"]]
                while waits[k] <= 0 and not (x["count"] and made[k] >= x["count"]):
                    for door in x["door"]:
                        first, n = paths[door - 1]
                        walkers += [[0.0, foe["hp"] * x["hp"] / 100, foe, step, first, n, x["foe"]] for _ in range(x["pack"])]
                        made[k] += x["pack"]
                    waits[k] += x["gap"]
                waits[k] = max(waits[k], -STEP)
        elif step >= len(d.steps) and (d.goal["type"] == "timer" or d.goal["type"] == "clear" and not walkers):
            won = True
            break
        if target and hunted >= want:
            won = True
            break
        # 사기. 코인이 모이는 족족 쓰지는 못한다
        if bombs and now >= shop and coins >= bombs:
            shop = now + pause
            if any(w[0] > .8 * w[5] / 2 for w in walkers):
                coins -= bombs
                walkers = [w for w in walkers if w[2]["leak"] > 1]
        elif now >= shop and way["guns"]:
            shop, bought = now + pause * rng.uniform(.8, 1.2), False
            while True:
                what, key, price = shopping(d, way, army, levels, spent, casters)
                if coins * spend < price:
                    break
                coins -= price
                spent[what] += price
                bought = True
                if what == "army":
                    army[key] = army.get(key, 0) + 1
                elif what == "up":
                    levels[key] += 1
                else:
                    casters += 1
                    charge.append(200.0)
            if bought:
                idle, bought_at = max(idle, now - max(bought_at, real(d.eco["ready_clock"]))), now
                posts = deploy(d, lane, army, focus)
                crowded = max(crowded, sum(army.values()) - sum(p[2] for p in posts))
        # 걷기
        for w in walkers:
            w[0] += w[2]["speed"] * TILES * STEP
        out = [w for w in walkers if w[0] >= w[5] / 2]
        for w in out:
            leaks[w[3]] += w[2]["leak"]
            deep[w[6]] = 1.0
            lives -= w[2]["leak"]
            if w[2]["again"]:                    # 출구에 닿으면 첫 입구로 돌아가 다시 온다
                w[0], (w[4], w[5]) = 0.0, paths[0]
        walkers = [w for w in walkers if w[0] < w[5] / 2]
        peak = max(peak, len(walkers))
        # 쏘기
        where = {}
        for w in walkers:
            where.setdefault(w[4] + min(w[5] - 1, int(w[0] * 2)), []).append(w)
        for key, block, n, bins in posts:
            gun = d.guns[key]
            lvl, spot = levels[gun["lab"]], (key, block)
            shots = min(cool.get(spot, 0) + n * STEP / gun["cooldown"], max(1, n) + n * STEP / gun["cooldown"])
            for i in bins:
                if shots < 1:
                    break
                for w in where.get(i, ()):
                    if shots < 1:
                        break
                    if w[1] <= 0:
                        continue
                    hit = d.hit(gun, lvl, w[2])
                    use = min(int(shots), math.ceil(w[1] / hit))
                    w[1] -= use * hit
                    shots -= use
                    if gun["splash"]:                    # 옆에 붙은 적은 절반을 맞는다
                        for j in (i - 1, i, i + 1):
                            for o in where.get(j, ()):
                                if o is not w:
                                    o[1] -= use * hit * .5
            cool[spot] = shots
        if charge:
            cost = d.caster["energy"]
            best = lane.seen(8 + REACH)[0][2]
            for c in range(len(charge)):
                charge[c] = min(200, charge[c] + REGEN * STEP)
                if charge[c] >= cost and rng.random() < cast * STEP * 2:
                    crowd = [(sum(1 for j in range(i - 3, i + 4) for w in where.get(j, ()) if w[1] > 0), i) for i in best if i in where]
                    if crowd and max(crowd)[0] >= 3:
                        charge[c] -= cost
                        for j in range(max(crowd)[1] - 3, max(crowd)[1] + 4):
                            for w in where.get(j, ()):
                                w[1] -= d.caster["storm"] * 8 * .7            # 걷는 적은 끝까지 맞지 않는다
                elif charge[c] < cost and coins >= 8:                          # 마나 발판: 남는 코인으로 채운다
                    pad = next(d.price(p) for p in d.pads if p["gives"] == "energy")
                    coins -= pad
                    charge = [200.0] * len(charge)
        dead = [w for w in walkers if w[1] <= 0]
        if dead:
            kills += len(dead)
            for w in dead:
                deep[w[6]] = max(deep.get(w[6], 0), w[0] / w[5] * 2)
                hunted += w[6] == target
            coins += len(dead) / d.eco["kills_per_coin"]
            walkers = [w for w in walkers if w[1] > 0]
    return {"win": won and lives > 0, "lives": max(0, lives), "step": min(step + 1, len(d.steps)), "time": now, "leaks": leaks, "army": army,
            "levels": levels, "casters": casters, "peak": peak, "crowded": crowded, "kills": kills, "coins": coins, "deep": deep, "idle": idle}


def ways(d):
    """해 볼 방법들. 설계가 뜻한 방법(plan)과 한 가지만 하는 방법, 저마다 유닛을 하나씩 끼운 방법."""
    plan = {"guns": dict(d.data["plan"]["guns"]), "upgrade": d.data["plan"]["upgrade"]}
    good, bad = {"설계대로": plan}, {"가만히": {"guns": {}, "upgrade": 0}}
    bad["유닛만"] = {**plan, "upgrade": 0}
    bad["업그레이드만"] = {**plan, "upgrade": .92}
    for lab in d.labs:
        mine = {k: 1 for k, g in d.guns.items() if g["lab"] == lab}
        bad["·".join(d.guns[k]["label"] for k in mine) + " 계열만"] = {**plan, "guns": mine}
    for k in d.guns:
        bad.setdefault(f"{d.guns[k]['label']}만", {**plan, "guns": {k: 1}})
        if len([1 for g in d.guns.values() if g["lab"] == d.guns[k]["lab"]]) == 1:
            bad.pop(f"{d.guns[k]['label']}만", None)
        total = sum(v for g, v in plan["guns"].items() if g != k) or 1
        guns = {g: v / total * .65 for g, v in plan["guns"].items() if g != k}
        good[f"{d.guns[k]['label']} 섞기"] = {**plan, "guns": {**guns, k: .35 if guns else 1}}
    bomb = [d.price(p) for p in d.pads if p["gives"] == "bomb"]
    if bomb:
        bad["폭탄만"] = {"guns": {}, "upgrade": 0, "bomb": min(bomb)}
    if d.caster:
        good[f"{d.caster['label']} 섞기"] = {**plan, "caster": d.data["plan"].get("caster", 60)}
    return good, bad


def value(d, prize):
    """상품이 코인 몇 개짜리인가."""
    if not prize:
        return 0
    if prize[0] == "minerals":
        return prize[1] / d.eco["minerals_per_coin"]
    if prize[0] == "lives":
        pad = next((p for p in d.pads if p["gives"] == "lives"), {"coins": 3, "amount": 2})      # 안 파는 맵이면 흔한 값으로 친다
        return prize[1] * pad["coins"] / pad["amount"]
    return prize[1] * d.guns[prize[0]]["coins"]


def ground(d, land):
    """미로와 땅의 꼴이 기준에 맞는지. (까닭, 알릴 것, 보고, 길이 이어진 레인)."""
    wrong, notes, lines, lanes = list(land.faults), list(land.notes), [], []
    import field

    def maze(text):
        if "maze" not in d.bend:
            wrong.append(text + ". 사용자가 바라면 bend.maze 에 까닭을 적으세요")
    for i, (routes, court) in enumerate(zip(land.lines, land.courts), 1):
        if not routes or not court:
            continue                                # 까닭은 land.faults 에 이미 있다
        lane = Lane(routes, court)
        lanes.append(lane)
        reach = min([g["range"] for g in d.guns.values() if g["range"] >= 4] or [4]) + REACH
        cover, best = lane.cover(reach), lane.seen(reach)
        slow = lane.length / (min(f["speed"] for f in d.foes.values()) * TILES)
        where = f"map.draw {i}번 레인"
        for k, raw in enumerate(routes, 1):
            straight, bends, length = math.dist(raw[0], raw[-1]), field.turns(raw), lane.paths[k - 1][1] / 2
            gate = f" {k}번 입구" if len(routes) > 1 else ""
            lines.append(f"{i}번 레인{gate}: 길 {length:.0f}타일, 모퉁이 {bends}번, 터 {len(court)}칸, 터에서 닿는 길 {cover:.0%}, 가장 느린 적 {slow:.0f}초")
            if length < LIMIT["length"]:
                maze(f"{where}{gate}: 길이 {length:.0f}타일뿐입니다. {LIMIT['length']}타일은 넘게 감아 돌리세요")
            if length < LIMIT["wind"] * straight * (1 if bends >= LIMIT["turns"] else 2):          # 덜 꺾여도 두 배로 감아 돌면 소용돌이다
                maze(f"{where}{gate}: 길이 미로가 아닙니다(모퉁이 {bends}번, 곧은 거리의 {length / max(1, straight):.1f}배). "
                     f"터를 감고 돌게 해 모퉁이를 {LIMIT['turns']}번 넘게, 길을 곧은 거리의 {LIMIT['wind']}배 넘게 만드세요")
        if cover < LIMIT["cover"]:
            wrong.append(f"{where}: 터에서 닿는 길이 {cover:.0%}뿐입니다. {LIMIT['cover']:.0%}는 넘어야 합니다. 길을 터 쪽으로 붙이거나 터를 길 사이로 뻗게 하세요")
        elif cover < TASTE["cover"]:
            notes.append(f"{where}: 터에서 닿는 길이 {cover:.0%}입니다. {TASTE['cover']:.0%}가 넘으면 자리를 고르는 재미가 납니다")
        if best and best[0][0] < 1.25 * best[len(best) // 2][0]:
            notes.append(f"{where}: 터 어디에 서도 닿는 길이가 비슷합니다. 길 여러 줄이 겹쳐 닿는 자리를 만들면 어디에 세울지 고를 까닭이 생깁니다")
        if slow > 100:
            notes.append(f"{where}: 가장 느린 적이 출구까지 {slow:.0f}초 걸립니다. 마지막에 기다리는 시간이 길어집니다")
    lengths, rooms = [ln.length for ln in lanes], [len(c) for c in land.courts if c]
    if lanes and (max(lengths) > min(lengths) * (1 + LIMIT["even"]) or max(rooms) > min(rooms) * 1.15):
        wrong.append(f"map.draw: 레인마다 조건이 다릅니다(길 {[round(x) for x in lengths]}타일, 터 {rooms}칸). 같은 모양을 옮기거나 뒤집어 쓰세요")
    look = land.look()
    lines.append(f"땅: 지형 묶음 {look['groups']}가지, 가장 넓은 지형 {look['most']:.0%}, 검은 칸 {look['black']:.1%}")
    if look["groups"] < TASTE["groups"] or look["most"] > TASTE["most"]:
        notes.append(f"map.draw: 땅이 단조로울 수 있습니다(지형 묶음 {look['groups']}가지, 한 지형이 {look['most']:.0%}). 그림으로 보고, 텅 빈 벌판이면 다른 지형을 섞으세요")
    if look["black"] > TASTE["black"]:
        notes.append(f"map.draw: 검은 칸이 {look['black']:.1%} 있습니다. 일부러 비운 것이 아니면 보이는 타일로 칠하세요")
    return wrong, notes, lines, lanes


def market(d):
    """뽑기에서 돌아오는 값. 취향이라 알리기만 한다."""
    notes, lines = [], []
    for i, pad in enumerate(d.pads, 1):
        if pad["gives"] == "draw":
            back = sum(value(d, p) for p in pad["prizes"]) / len(pad["prizes"]) / pad["coins"]
            lines.append(f"{i}번 발판 뽑기: 코인 하나에 평균 {back:.2f} 만큼 돌아온다")
            if not TASTE["prize"][0] <= back <= TASTE["prize"][1]:
                notes.append(f"hall.pads[{i}].prizes: 뽑기가 코인 하나에 평균 {back:.2f} 만큼 돌아옵니다. "
                             + ("거의 손해라 아무도 안 할 수 있습니다" if back < TASTE["prize"][0] else "늘 이득이라 뽑기만 할 수 있습니다"))
    return notes, lines


def pressure(d, lane, deep):
    """적의 종류마다 얼마나 깊이 들어왔나. 유닛이 처음 닿는 곳이 0, 출구가 1 이다."""
    reach = max(g["range"] for g in d.guns.values()) + REACH
    first = min((i for _l, _n, bins in lane.seen(reach) for i in bins if i < lane.paths[0][1]), default=0) / lane.paths[0][1]
    return {key: max(0, (deep.get(key, 0) - first) / (1 - first)) for key in d.foes if key in deep}


def judge(d, land):
    """최소 품질. (보고, {종류: [못 미치는 까닭]})을 돌려준다. 거절할 일이 아닌 것은 보고의 notes 에 담는다.

    방법마다 레인과 난수를 바꿔 GAMES 판을 한다. 한 판만 보면 타일 몇 개 차이로 이기고 지는 것이 바뀐다.
    땅이 틀려도 길이 이어진 레인이 하나라도 있으면 난이도까지 재서 한꺼번에 알린다. 기준은 설계가 고른 난이도(difficulty)를 따른다.
    """
    shape, notes, lines, lanes = ground(d, land)
    more, told = market(d)
    notes, lines, wrong = d.notes + notes + more, lines + told, []
    groups = {"지형": shape, "난이도": wrong}
    if not lanes:
        wrong.append("아직 재지 못했습니다. 길이 이어진 레인이 없습니다. 지형부터 고치세요")
        return {"lines": lines, "notes": notes}, groups
    grade, steps = GRADE[d.level], len(d.steps)
    each = d.eco["lives"] / (d.party if d.together and not d.eco.get("lives_per_player") else 1)
    good, bad = ways(d)
    results, hand = {}, grade["hand"]

    def cell(step):
        """몇 단계인지를 설계의 칸으로."""
        step = min(max(step, 1), steps)
        return f"waves[{step}]" if "waves" in d.data else f"stages[{[s['id'] for s in d.data['stages']].index(d.steps[step - 1].streams[0]['foe']) + 1}]({step}단계)"

    def run(name, way, level):
        games = [play(d, lanes[i % len(lanes)], way, level, i + 1) for i in range(GAMES)]
        r = results[name, level] = {
            "wins": sum(g["win"] for g in games), "lives": sorted(g["lives"] for g in games)[(GAMES - 1) // 2],
            "step": sorted(g["step"] for g in games)[(GAMES - 1) // 2], "crowded": max(g["crowded"] for g in games), "games": games}
        g = games[0]
        lines.append(f"{level} {name:10} {r['wins']}/{GAMES}판 이김, 라이프 {r['lives']:3.0f}/{each:.0f} {r['step']:2}/{steps}단계 "
                     f"{g['time'] / 60:.1f}분 유닛 {dict((d.guns[k]['label'], n) for k, n in g['army'].items())} 업 {list(g['levels'].values())}")
        return r
    runs = {level: run("설계대로", good["설계대로"], level) for level in ("보통", "능숙", "서툶")}
    main, mid, weak = runs[hand], runs["보통"], runs["서툶"]
    low, high = grade["wins"]
    if main["wins"] < low:
        wrong.append(f"{cell(main['step'])}: 뜻한 방법(plan)으로도 {hand} 솜씨가 {GAMES}판 중 {GAMES - main['wins']}판을 집니다. {main['step']}단계쯤에서 막힙니다. '{d.level}' 이면 "
                     f"{low}판은 이겨야 합니다. 그 단계까지의 hp·armor 를 낮추거나 economy.kills_per_coin 을 줄여 코인을 더 주세요")
    elif main["lives"] < grade["lives"][0] * each:
        wrong.append(f"stages[].hp: {hand} 솜씨가 뜻한 방법으로도 라이프 {main['lives']:.0f}/{each:.0f} 만 남깁니다. '{d.level}' 에는 너무 어렵습니다. 체력을 낮추세요(남는 몫 {grade['lives'][0]:.0%} 넘게)")
    elif main["lives"] > grade["lives"][1] * each:
        wrong.append(f"stages[].hp: {hand} 솜씨가 라이프 {main['lives']:.0f}/{each:.0f} 를 남깁니다. '{d.level}' 에는 너무 쉽습니다. 체력을 올리세요")
    if main["wins"] >= low and runs["능숙"]["wins"] < main["wins"]:
        wrong.append(f"{cell(runs['능숙']['step'])}: 능숙한 솜씨가 {hand} 솜씨보다 못합니다. 이 단계의 적 체력을 낮추세요")
    if not grade["mid"][0] <= mid["wins"] <= grade["mid"][1] and hand != "보통":
        wrong.append(f"stages[].hp: 보통 솜씨가 {GAMES}판 중 {mid['wins']}판을 이깁니다. '{d.level}' 이면 {grade['mid'][1]}판까지여야 합니다. 체력을 올리세요")
    if weak["wins"] > grade["weak"][1]:
        wrong.append(f"stages[].hp: 서툰 솜씨가 {GAMES}판 중 {weak['wins']}판을 이깁니다. '{d.level}' 에는 너무 쉽습니다. 체력을 올리세요")
    elif weak["wins"] < grade["weak"][0] or weak["step"] < grade["far"] * steps:
        wrong.append(f"{cell(weak['step'])}: 서툰 솜씨가 {weak['step']}단계에서 집니다. '{d.level}' 이면 처음 하는 사람도 {grade['far']:.0%}는 가야 합니다. 이 단계까지의 hp 를 낮추세요")
    if d.level == "보통" and weak["wins"] == GAMES and weak["lives"] > .9 * each:
        wrong.append("stages[].hp: 서툰 솜씨로도 거의 놓치지 않습니다. 너무 쉬우니 적 체력을 올리세요")
    if max(main["crowded"], runs["능숙"]["crowded"]) > .5:
        wrong.append(f"units.*.coins: 터가 좁아 유닛 {max(main['crowded'], runs['능숙']['crowded']):.0f}기가 설 자리가 없습니다. 유닛 값을 올리거나 map.draw 에서 터를 넓히세요")
    for name, way in bad.items():
        r = run(name, way, hand)
        if r["wins"] > GAMES // 4:
            mine = ", ".join(f"units.{k}" for k in way["guns"]) if way["guns"] and way["guns"] != d.data["plan"]["guns"] else "stages[]"
            text = f"{mine}: '{name}' 으로도 이깁니다({GAMES}판 중 {r['wins']}판). 한 가지로 다 되면 고를 까닭이 없습니다. " + CURE.get(name, CURE["한 유닛"])
            (notes if d.level == "쉬움" and name not in ("가만히", "폭탄만") else wrong).append(text)
    for name, way in good.items():
        if name == "설계대로":
            continue
        r = run(name, way, hand)
        # 아주 어려운 판은 한 마리 차이로 뒤집힌다. 이기는지 대신 마지막 고비까지 가는지를 본다
        if main["wins"] >= low and (r["step"] < .9 * steps if d.level == "아주 어려움" else r["wins"] < GAMES - GAMES // 4):
            key = next((k for k in d.guns if name == f"{d.guns[k]['label']} 섞기"), "caster")
            wrong.append(f"{'units.' + key if key in d.guns else key}: '{name}' 방법이 {GAMES}판 중 {GAMES - r['wins']}판을 집니다({cell(r['step'])}쯤). 사면 손해인 유닛이 "
                         + ("없게 storm 을 올리거나 coins 를 낮추세요" if key == "caster" else "없게 damage·plus 를 올리거나 coins 를 낮추거나, 그 단계의 적을 이 유닛이 잡을 수 있는 크기로 바꾸세요"))
    typical = sorted(results[name, hand]["lives"] for name in good)[(len(good) - 1) // 2]
    lines.append(f"쓸 만한 방법들의 가운데 라이프 {typical:.0f}/{each:.0f}")
    if typical > grade["ease"] * each:
        wrong.append(f"stages[].hp: 쓸 만한 방법의 절반 넘게가 라이프 {typical:.0f}/{each:.0f} 넘게 남깁니다. '{d.level}' 에는 너무 쉽습니다. 적 체력을 올리세요({grade['ease']:.0%} 아래로)")
    pace(d, lanes, good, results, hand, lines, wrong, notes)
    if d.together and d.party > 1:            # 라이프를 함께 쓰면 한 사람이 서툴러도 남이 메워야 한다. 몇 명이 하든 라이프는 같다
        pool = d.eco["lives"] * (d.party if d.eco.get("lives_per_player") else 1)
        team = [hand] * (d.party - 1) + ["서툶"]
        lost = sum(9999 - play(d, lanes[i % len(lanes)], good["설계대로"], lv, 5 + i, lives=9999)["lives"] for i, lv in enumerate(team))
        lines.append(f"{len(team)}명({', '.join(team)}): 라이프 {max(0, pool - lost):.0f}/{pool}")
        if lost >= pool and d.level in ("쉬움", "보통"):
            wrong.append("economy.lives: 한 사람이 서툴면 여럿이 해도 집니다. 라이프를 늘리거나 적 체력을 낮추세요")
    if wrong and shape:
        wrong.append("(지형을 고치면 난이도 숫자도 달라집니다. 지형부터 고치고 다시 재세요)")
    return {"lines": lines, "notes": notes, "results": results}, groups


CURE = {                      # 한 가지 방법으로 이길 때 고칠 것
    "가만히": "적 체력을 올리세요",
    "유닛만": "뒤쪽 적의 armor 를 올리세요. 업그레이드 없이는 못 뚫어야 합니다",
    "폭탄만": "폭탄 발판의 coins 를 올리세요",
    "업그레이드만": "물량으로 오는 적의 gap 을 줄이거나 upgrade.more 를 올리세요",
    "한 유닛": "폭발형이면 작은 적(size 1)을 더 많이(gap 을 짧게), 진동형이면 큰 적을, 한 발이 약한 유닛이면 armor 가 높은 적을 넣거나 그 적의 hp 를 올리세요",
}


def pace(d, lanes, good, results, hand, lines, wrong, notes):
    """단계마다 긴장이 고른가: 살 것 없이 기다리는 시간, 깊이 들어오는 적의 수, 라이프를 뺏는 적이 하나에 몰리는지."""
    games = results["설계대로", hand]["games"]
    idle = max(g["idle"] for g in games)
    rows = [pressure(d, lanes[i % len(lanes)], g["deep"]) for i, g in enumerate(games)]
    deep = {k: sorted(r.get(k, 0) for r in rows)[len(rows) // 2] for k in d.foes}
    lost = dict.fromkeys(d.foes, 0)
    for (name, _level), r in results.items():
        if name in good:
            for g in r["games"]:
                for step, n in zip(d.steps, g["leaks"]):
                    if step.streams:
                        lost[step.streams[0]["foe"]] += n
    total = sum(lost.values())
    lines.append(f"살 것 없이 기다린 가장 긴 시간 {idle:.0f}초, 적이 들어온 깊이 " + ", ".join(f"{k} {v:.0%}" for k, v in deep.items())
                 + ", 잃은 라이프 " + ", ".join(f"{k} {n}" for k, n in lost.items()))
    if results["설계대로", hand]["wins"] < GRADE[d.level]["wins"][0]:
        wrong.append("(유닛을 섞는 방법과 단계마다의 긴장은 뜻한 방법이 이긴 뒤에 판정합니다)")
        return
    if idle > LIMIT["idle"]:
        (notes if "pace" in d.bend else wrong).append(f"economy.kills_per_coin: 아무것도 못 사고 {idle:.0f}초를 기다립니다. {LIMIT['idle']}초 안이어야 합니다. kills_per_coin 이나 "
                                                      "upgrade.minerals 를 낮추거나 gap 을 줄이세요")
    calm = [k for k, v in deep.items() if v < TASTE["press"]]
    if len(calm) > len(deep) / 2:
        notes.append(f"stages[].hp: {', '.join(calm)} 가 나오자마자 죽습니다. 절반이 넘는 적이 휙 지나가면 긴장이 없습니다")
    worst = max(lost, key=lost.get)
    if total > d.eco["lives"] and lost[worst] > TASTE["stuck"] * total:
        notes.append(f"stages[].hp: 잃은 라이프의 {lost[worst] / total:.0%} 가 {worst} 때입니다. 여기서만 막히고 다른 적은 그냥 지나갑니다")


def miss(d, lanes, floor=-1e9):
    """난이도 기준에서 얼마나 벗어났나. 0 이면 다 맞고, 작을수록 멀다. floor 밑으로 내려가면 그만 잰다. (점수, [어긋난 방법])"""
    good, bad = ways(d)
    grade, total, notes, idle = GRADE[d.level], 0.0, [], 0
    hand, share = grade["hand"], d.eco["lives"] / (d.party if d.together and not d.eco.get("lives_per_player") else 1)

    def games(way, level=hand):
        """이기면 남은 라이프의 몫, 지면 얼마나 일찍 졌는지(음수)."""
        nonlocal idle
        out, idle = [], 0
        for i in range(GAMES):
            g = play(d, lanes[i % len(lanes)], way, level, i + 1)
            idle = max(idle, g["idle"])
            out.append(g["lives"] / share if g["win"] else g["step"] / len(d.steps) - 1.02)
        return sorted(out)

    def take(name, loss):
        nonlocal total
        if loss > 1e-9:
            total -= loss
            notes.append((name, round(loss, 2)))
        return total < floor
    main, lost = games(good["설계대로"]), GAMES - grade["wins"][0]          # 져도 되는 판
    take("기다림", max(0, idle - LIMIT["idle"]) / 15 if "pace" not in d.bend else 0)
    if take("설계대로", 3 * max(0, grade["lives"][0] + (.15 if d.level == "보통" else .02) - main[lost]) + 3 * max(0, main[(GAMES - 1) // 2] - grade["lives"][1])):
        return total, notes
    for name, way in bad.items():               # 한 가지 방법은 한 판까지만 이겨도 된다. 많이 남기고 이길수록 멀다
        if name not in ("가만히", "업그레이드만", "폭탄만") and d.level != "쉬움":
            g = games(way)
            if take(name, sum(.25 + q for q in g[1:-1] if q > 0) * 1.5 + max(0, g[-1]) * .1):
                return total, notes
    lives = [main[(GAMES - 1) // 2]]
    for name, way in good.items():
        if name != "설계대로":
            g = games(way)
            lives.append(g[(GAMES - 1) // 2])
            if take(name, 4 * max(0, -.1 - g[(GAMES - 1) // 2]) if d.level == "아주 어려움" else sum(.4 - q if q <= 0 else max(0, .1 - q) for q in g[lost:])):
                return total, notes
    take("너무 쉬움", 4 * max(0, sorted(lives)[(len(lives) - 1) // 2] - grade["ease"] + .05) if grade["ease"] < 1 else 0)
    rough = games(good["설계대로"], "서툶")
    if grade["weak"][1] < GAMES:
        take("서툶", sum(.3 + q for q in rough[:GAMES - grade["weak"][1]] if q > 0) + 3 * max(0, grade["far"] - 1 - rough[(GAMES - 1) // 2]))
    else:
        take("서툶", 3 * max(0, grade["far"] - 1 - rough[(GAMES - 1) // 2]) + (2 * max(0, rough[0] - .85) if d.level == "보통" else 0) + sum(.3 - q for q in rough[GAMES - grade["weak"][0]:] if q <= 0))
    if hand != "보통":
        take("보통", sum(.3 + q for q in games(good["설계대로"], "보통")[:GAMES - grade["mid"][1]] if q > 0))
    else:
        take("능숙", sum(q <= 0 for q in games(good["설계대로"], "능숙")))
    return total, notes


def tune(d, lanes, seconds, seed=1, say=print):
    """수치를 조금씩 흔들어 나아지는 쪽으로 간다. 유닛·적의 종류와 차례, 값(코인), 땅은 그대로 둔다. (설계, 점수)"""
    rng, end = random.Random(seed), time.time() + seconds

    def nudge(row, key, low, high, by=None):
        old = row[key]
        new = old + by if by else old * rng.choice((.8, .88, .94, .97, 1.03, 1.06, 1.12, 1.25))
        new = round(new, 2) if key == "gap" else round(new)
        if new == old:
            new += rng.choice((-1, 1))
        row[key] = min(high, max(low, new))

    def parts(src):
        """흔들 줄들: (유닛, 적). 선택 항목을 켰으면 그 안의 값만 흔들고, 껐을 때의 설계는 그대로 둔다."""
        on = src.get("options", {}).get("eud_roles")
        return (list(on["units"].values()), list(on["stages"].values())) if on else (list(src["units"].values()), src["stages"])

    def shaken(src):
        src = copy.deepcopy(src)
        guns, foes = parts(src)
        if d.roles:
            for _ in range(rng.choice((1, 1, 2, 3))):
                what = rng.random()
                if what < .5:
                    nudge(rng.choice(guns), rng.choice(("damage", "plus")), 1, 255)
                elif what < .8:
                    nudge(rng.choice(foes), "hp", 1, 65000)
                elif what < .9:
                    nudge(rng.choice(foes), "armor", 0, 200, rng.choice((-4, -2, -1, 1, 2, 4)))
                else:
                    part = rng.choice((.97, .99, 1.01, 1.03))
                    for row in foes:
                        row["hp"] = max(1, round(row["hp"] * part))
            return src
        for _ in range(rng.choice((1, 1, 2, 3))):
            what = rng.random()
            if what < .4:
                nudge(rng.choice(list(src["units"].values())), rng.choice(("damage", "plus")), 1, 255)
            elif what < .62:
                nudge(rng.choice(src["stages"]), "hp", 1, 65000)
            elif what < .7:
                nudge(rng.choice(src["stages"]), "armor", 0, 200, rng.choice((-4, -2, -1, 1, 2, 4)))
            elif what < .76:
                rows = [w for w in src.get("waves", src["stages"]) if "gap" in w and "count" not in w]
                if rows:
                    nudge(rng.choice(rows), "gap", .2, 3)
            elif what < .84 and "waves" not in src:
                row = rng.choice(src["stages"])["steps"]
                i = rng.randrange(len(row))
                row[i] = 100 if i == len(row) - 1 else min(97, max(15, round(row[i] * rng.choice((.9, 1.1)))))
                row.sort()
            elif what < .86:
                nudge(src["upgrade"], "minerals", 1, 1000, rng.choice((-1, 1)))
            elif what < .92 and "caster" in src:
                nudge(src["caster"], "storm", 1, 2000)
            else:
                part = rng.choice((.97, .99, 1.01, 1.03))
                for row in src["stages"]:
                    row["hp"] = max(1, round(row["hp"] * part))
        return src
    now = top = d.baked()
    here, notes = miss(d, lanes)
    best = here
    say(f"처음 {best:.2f} {notes}")
    for part in (.85, .92, .96, 1.04, 1.1, 1.2):         # 먼저 모든 적의 체력을 함께 올리고 내려 본다. 여기서 크게 좁혀진다
        src = d.baked()
        for row in parts(src)[1]:
            row["hp"] = max(1, round(row["hp"] * part))
        v, notes = miss(Design(d.stats, src, strict=False, home=d.home), lanes, best)
        if v > best:
            best = here = v
            now = top = src
            say(f"체력 모두 x{part}: {best:.2f} {notes}")
    while time.time() < end and best < -.01:
        src = shaken(now)
        try:
            v, notes = miss(Design(d.stats, src, strict=False, home=d.home), lanes, here - .3)
        except RecipeError:
            continue
        if v >= here - .15 * rng.random() ** 2:
            here, now = v, src
        if v > best:
            best, top = v, src
            say(f"{seconds - (end - time.time()):4.0f}초 {best:.2f} {notes}")
    return top, best


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("design")
    p.add_argument("--tune", type=float, metavar="초", help="이 시간 동안 기준에 맞는 수치를 찾는다. 다 맞으면 일찍 끝난다")
    p.add_argument("--options", metavar="조각.json", help="선택 항목을 켜고 잰다. --tune 은 이 조각 안의 값만 맞춰 조각.tuned.json 에 적는다")
    p.add_argument("--swap", action="append", default=[], metavar="이름=유닛", help="유닛을 바꾼 채로 재고 맞춘다. 찾은 설계에는 바꾼 유닛이 적힌다")
    p.add_argument("--seed", type=int, default=1, help="--tune 이 흔드는 차례. 막히면 다른 수로 한 번 더 돌린다")
    args = p.parse_args()
    if any("=" not in s for s in args.swap):
        raise RecipeError("--swap 은 이름=유닛 으로 적어 주세요. 예: --swap rifle=히드라")
    d = Design(unit_table(), optioned(args.design, args.options), dict(s.split("=", 1) for s in args.swap), strict=False,
               home=os.path.dirname(os.path.abspath(args.design)))
    with tempfile.TemporaryDirectory() as folder:
        _cli, land = draw(d, os.path.join(folder, "t.scx"))
    if args.tune:
        lanes = [Lane(line, court) for line, court in zip(land.lines, land.courts) if line and court]
        if not lanes:
            raise RecipeError(groups={"지형": land.faults})
        top, best = tune(d, lanes, args.tune, args.seed, lambda x: print(x, flush=True))
        path = os.path.splitext(args.options or args.design)[0] + ".tuned.json"
        was = load(args.options or args.design)
        for key, value in top.items():
            if key != "text" and (key == "options" or not args.options):
                was[key] = value
        with open(path, "w", encoding="utf-8") as f:
            json.dump(was, f, ensure_ascii=False, indent=1)
        print(f"가장 나은 값(점수 {best:.2f}, 0이면 이기고 지는 기준이 다 맞음)을 적었습니다 → {path}. 한 적에 몰리는지 같은 것은 여기서 안 재니 --check 로 다시 보세요")
        return
    report, wrong = judge(d, land)
    print("\n".join(report["lines"] + [f"알아 두세요: {n}" for n in report["notes"]]))
    if any(wrong.values()):
        raise RecipeError(groups=wrong)


if __name__ == "__main__":
    try:
        main()
    except RecipeError as e:
        raise SystemExit(f"오류: {e}")
