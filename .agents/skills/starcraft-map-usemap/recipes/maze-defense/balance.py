"""설계가 놀이가 되는지 숫자로 본다.

    python3 balance.py 내설계/design.json              모의 결과를 방법과 솜씨마다 보여 준다
    python3 balance.py 내설계/design.json --suggest    단계마다 알맞은 적 체력을 찾아 준다
    python3 balance.py 내설계/design.json --tune 300   300초 동안 수치를 조금씩 흔들어 기준에 맞는 값을 찾아 design.tuned.json 에 적는다

레인 하나를 처음부터 끝까지 돌린다. 적은 실제 지형에서 잰 가장 짧은 길을 걷고, 터의 유닛은 사거리 안에서 가장 가까운
적을 쏜다. 적끼리 밀거나 엉키는 것, 뽑기, 라이프를 사는 것은 들어 있지 않다.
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
LIMIT = {"length": 60, "wind": 2.5, "turns": 8, "cover": .35, "even": .08, "groups": 5, "most": .6, "black": .01,
         "lives": (.2, .95), "beginner": .7, "prize": (.6, 1.4), "idle": 45, "press": .15, "stuck": .85}


class Lane:
    """레인 하나의 길과 터. 길은 반 타일 토막으로 나눈다."""

    def __init__(self, line, court):
        self.points, far = [line[0]], 0.0
        for a, b in zip(line, line[1:]):
            far += math.dist(a, b)
            if far >= .5 * len(self.points):
                self.points.append(b)
        self.length = far
        spots = {}
        for x, y in court:
            spots.setdefault((x // 2, y // 2), []).append((x + .5, y + .5))
        self.blocks = [((sum(x for x, _y in c) / len(c), sum(y for _x, y in c) / len(c)), len(c)) for c in spots.values()]
        self.near = {}

    def seen(self, reach):
        """좋은 자리부터 [(닿는 길이, 덩이 번호, 가까운 토막부터)]."""
        if reach not in self.near:
            rows = []
            for n, (at, _room) in enumerate(self.blocks):
                bins = sorted((math.dist(at, p), i) for i, p in enumerate(self.points) if math.dist(at, p) <= reach)
                if bins:
                    rows.append((len(bins) / 2, n, [i for _d, i in bins]))
            self.near[reach] = sorted(rows, reverse=True)
        return self.near[reach]

    def cover(self, reach):
        """터 어디에선가 닿는 길의 몫."""
        return len({i for _l, _n, bins in self.seen(reach) for i in bins}) / len(self.points)


def deploy(d, lane, army, focus):
    """유닛을 2x2칸 덩이에 나눠 세운다. focus 만큼은 좋은 자리부터, 나머지는 어중간한 자리부터 채운다."""
    left = {n: room for n, (_at, room) in enumerate(lane.blocks)}
    posts = []
    for key in sorted(army, key=lambda k: d.guns[k]["range"]):          # 짧게 쏘는 유닛이 먼저 앞자리를 잡는다
        gun, table = d.guns[key], lane.seen(d.guns[key]["range"] + REACH)
        for share, start in ((focus, 0), (1 - focus, len(table) // 3)):
            n = army[key] * share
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
    open_labs = [lab for lab in share if levels[lab] < d.up["top"]]
    if not open_labs:
        key = max(guns, key=guns.get)
        return "army", key, d.guns[key]["coins"]
    lab = min(open_labs, key=lambda lab: ((levels[lab] - d.up["start"] + 1) / share[lab], lab))
    return "up", lab, (d.up["minerals"] + d.up["more"] * levels[lab]) / d.eco["minerals_per_coin"]


def play(d, lane, way, level="보통", seed=1, foes_hp=None, lives=None, stop=None):
    """한 레인 한 판. foes_hp 로 단계마다 체력을 바꿔 넣을 수 있다."""
    rng, (spend, pause, focus, cast) = random.Random(seed), LEVELS[level]
    army, levels, spent = {}, dict.fromkeys(d.labs, d.up["start"]), {"up": 0, "army": 0, "caster": 0}
    coins, kills, casters, charge = float(d.eco["start_coins"]), 0, 0, []
    lives = d.eco["lives"] if lives is None else lives
    now, shop, step, left, wait = 0.0, 4.0, -1, float(real(d.eco["ready_clock"])), 0.0
    walkers, posts, cool, leaks, peak, crowded = [], [], {}, [0] * len(d.steps), 0, 0
    deep, bought_at, idle = [0.0] * len(d.steps), 0.0, 0.0         # 단계마다 적이 가장 멀리 간 곳(길의 몫), 아무것도 못 산 가장 긴 시간
    end, ends = len(lane.points) / 2, len(lane.points)
    while lives > 0:
        now += STEP
        left -= STEP
        if left <= 0 and step < len(d.steps):
            step = step + 1 if stop is None or step < stop else len(d.steps)
            left = d.steps[step][2] if step < len(d.steps) else 1e9
        if 0 <= step < len(d.steps):
            wait -= STEP
            while wait <= 0:
                key, hp, _s, gap = d.steps[step]
                foe = d.foes[key]
                walkers.append([0.0, foes_hp[step] if foes_hp else foe["hp"] * hp / 100, foe, step])
                wait += gap
        elif not walkers and step >= len(d.steps):
            break
        if stop is not None and any(leaks):
            break
        # 사기. 코인이 모이는 족족 쓰지는 못한다
        if now >= shop and way["guns"]:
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
        out = [w for w in walkers if w[0] >= end]
        for w in out:
            leaks[w[3]] += 1
            deep[w[3]] = 1.0
        lives -= len(out)
        walkers = [w for w in walkers if w[0] < end]
        peak = max(peak, len(walkers))
        # 쏘기
        where = {}
        for w in walkers:
            where.setdefault(min(ends - 1, int(w[0] * 2)), []).append(w)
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
        dead = sum(w[1] <= 0 for w in walkers)
        if dead:
            kills += dead
            for w in walkers:
                if w[1] <= 0:
                    deep[w[3]] = max(deep[w[3]], w[0] / end)
            coins += dead / d.eco["kills_per_coin"]
            walkers = [w for w in walkers if w[1] > 0]
    return {"win": lives > 0, "lives": max(0, lives), "step": min(step + 1, len(d.steps)), "time": now, "leaks": leaks, "army": army,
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
        pad = next(p for p in d.pads if p["gives"] == "lives")
        return prize[1] * pad["coins"] / pad["amount"]
    return prize[1] * d.guns[prize[0]]["coins"]


def ground(d, land):
    """미로와 땅의 꼴이 기준에 맞는지. 길이 이어진 레인만 돌려준다."""
    wrong, lines, lanes = list(land.faults), [], []
    import field
    for i, (raw, court) in enumerate(zip(land.lines, land.courts), 1):
        if not raw or not court:
            continue                                # 까닭은 land.faults 에 이미 있다
        lane = Lane(raw, court)
        lanes.append(lane)
        straight = math.dist(raw[0], raw[-1])
        bends = field.turns(raw)
        reach = min([g["range"] for g in d.guns.values() if g["range"] >= 4] or [4]) + REACH
        cover, best = lane.cover(reach), lane.seen(reach)
        slow = lane.length / (min(f["speed"] for f in d.foes.values()) * TILES)
        lines.append(f"{i}번 레인: 길 {lane.length:.0f}타일, 모퉁이 {bends}번, 터 {len(court)}칸, 터에서 닿는 길 {cover:.0%}, 가장 느린 적 {slow:.0f}초")
        where = f"map.draw {i}번 레인"
        if lane.length < LIMIT["length"]:
            wrong.append(f"{where}: 길이 {lane.length:.0f}타일뿐입니다. {LIMIT['length']}타일은 넘게 감아 돌리세요")
        if bends < LIMIT["turns"] or lane.length < LIMIT["wind"] * straight:
            wrong.append(f"{where}: 길이 미로가 아닙니다(모퉁이 {bends}번, 곧은 거리의 {lane.length / max(1, straight):.1f}배). "
                         f"터를 감고 돌게 해 모퉁이를 {LIMIT['turns']}번 넘게, 길을 곧은 거리의 {LIMIT['wind']}배 넘게 만드세요")
        if cover < LIMIT["cover"]:
            wrong.append(f"{where}: 터에서 닿는 길이 {cover:.0%}뿐입니다. {LIMIT['cover']:.0%}는 넘어야 합니다. 길을 터 쪽으로 붙이거나 터를 길 사이로 뻗게 하세요")
        if best and best[0][0] < 1.25 * best[len(best) // 2][0]:
            wrong.append(f"{where}: 터 어디에 서도 닿는 길이가 비슷합니다. 어디에 세울지 고를 까닭이 없으니 길 여러 줄이 겹쳐 닿는 자리를 만드세요")
        if slow > 100:
            wrong.append(f"{where}: 가장 느린 적이 출구까지 {slow:.0f}초 걸립니다. 100초를 넘으면 마지막에 기다리기만 합니다. 길을 줄이거나 stages[].foe 를 빠른 적으로 바꾸세요")
    lengths, rooms = [ln.length for ln in lanes], [len(c) for c in land.courts if c]
    if lanes and (max(lengths) > min(lengths) * (1 + LIMIT["even"]) or max(rooms) > min(rooms) * 1.15):
        wrong.append(f"map.draw: 레인마다 조건이 다릅니다(길 {[round(x) for x in lengths]}타일, 터 {rooms}칸). 같은 모양을 옮기거나 뒤집어 쓰세요")
    look = land.look()
    lines.append(f"땅: 지형 묶음 {look['groups']}가지, 가장 넓은 지형 {look['most']:.0%}, 검은 칸 {look['black']:.1%}")
    if look["groups"] < LIMIT["groups"] or look["most"] > LIMIT["most"]:
        wrong.append(f"map.draw: 땅이 단조롭습니다(지형 묶음 {look['groups']}가지, 한 지형이 {look['most']:.0%}). 묶음은 {LIMIT['groups']}가지 넘게, "
                     f"한 지형은 {LIMIT['most']:.0%} 아래여야 합니다. 바깥 땅에 다른 지형을 섞으세요")
    if look["black"] > LIMIT["black"]:
        wrong.append(f"map.draw: 검은 칸이 {look['black']:.1%} 있습니다. 벽은 보이는 타일로 칠하세요")
    return wrong, lines, lanes


def market(d):
    """뜰의 값이 맞는지. 땅과 상관없이 잴 수 있다."""
    wrong, lines = [], []
    for i, pad in enumerate(d.pads, 1):
        if pad["gives"] == "draw":
            back = sum(value(d, p) for p in pad["prizes"]) / len(pad["prizes"]) / pad["coins"]
            lines.append(f"{i}번 발판 뽑기: 코인 하나에 평균 {back:.2f} 만큼 돌아온다")
            if not LIMIT["prize"][0] <= back <= LIMIT["prize"][1]:
                wrong.append(f"hall.pads[{i}].prizes: 뽑기가 코인 하나에 평균 {back:.2f} 만큼 돌아옵니다. {LIMIT['prize'][0]}~{LIMIT['prize'][1]} 사이로 "
                             + ("상품을 늘리거나 coins 를 낮추세요" if back < LIMIT["prize"][0] else "상품을 줄이거나 coins 를 올리세요"))
    return wrong, lines


def pressure(d, lane, deep):
    """적의 종류마다 얼마나 깊이 들어왔나. 유닛이 처음 닿는 곳이 0, 출구가 1 이다."""
    reach = max(g["range"] for g in d.guns.values()) + REACH
    first = min((i for _l, _n, bins in lane.seen(reach) for i in bins), default=0) / len(lane.points)
    out = {}
    for (key, *_rest), far in zip(d.steps, deep):
        out[key] = max(out.get(key, 0), (far - first) / (1 - first))
    return out


def judge(d, land):
    """최소 품질. (보고, {종류: [못 미치는 까닭]})을 돌려준다.

    방법마다 레인과 난수를 바꿔 GAMES 판을 한다. 한 판만 보면 타일 몇 개 차이로 이기고 지는 것이 바뀐다.
    땅이 틀려도 길이 이어진 레인이 하나라도 있으면 난이도까지 재서 한꺼번에 알린다.
    """
    shape, lines, lanes = ground(d, land)
    shop, more = market(d)
    lines += more
    wrong = []
    groups = {"지형": shape, "뜰": shop, "난이도": wrong}
    if not lanes:
        wrong.append("아직 재지 못했습니다. 길이 이어진 레인이 없습니다. 지형부터 고치세요")
        return {"lines": lines}, groups
    each, steps = d.eco["lives"], len(d.steps)
    good, bad = ways(d)
    results, order = {}, [s["id"] for s in d.data["stages"]]

    def cell(step):
        """몇 단계인지를 설계의 칸으로."""
        i = order.index(d.steps[min(max(step, 1), steps) - 1][0]) + 1
        return f"stages[{i}]({d.steps[min(max(step, 1), steps) - 1][0]})"

    def run(name, way, level):
        games = [play(d, lanes[i % len(lanes)], way, level, i + 1) for i in range(GAMES)]
        r = results[name, level] = {
            "wins": sum(g["win"] for g in games), "lives": sorted(g["lives"] for g in games)[(GAMES - 1) // 2],
            "step": sorted(g["step"] for g in games)[(GAMES - 1) // 2], "crowded": max(g["crowded"] for g in games), "games": games}
        g = games[0]
        lines.append(f"{level} {name:10} {r['wins']}/{GAMES}판 이김, 라이프 {r['lives']:3}/{each} {r['step']:2}/{steps}단계 "
                     f"{g['time'] / 60:.1f}분 유닛 {dict((d.guns[k]['label'], n) for k, n in g['army'].items())} 업 {list(g['levels'].values())}")
        return r
    main = run("설계대로", good["설계대로"], "보통")
    low, high = LIMIT["lives"]
    if main["wins"] < GAMES:
        wrong.append(f"{cell(main['step'])}.hp: 뜻한 방법(plan)으로도 보통 솜씨가 {GAMES}판 중 {GAMES - main['wins']}판을 집니다. 보통 {main['step']}단계쯤에서 "
                     "막힙니다. 그 단계까지의 hp·armor 를 낮추거나 economy.kills_per_coin 을 줄여 코인을 더 주세요. balance.py --suggest 가 알맞은 체력을 찾아 줍니다")
    elif main["lives"] < low * each:
        wrong.append(f"stages[].hp: 보통 솜씨가 뜻한 방법으로도 라이프 {main['lives']}/{each} 만 남깁니다. 너무 어렵습니다. 체력을 낮추세요(남는 몫 {low:.0%} 넘게)")
    skilled, clumsy = run("설계대로", good["설계대로"], "능숙"), run("설계대로", good["설계대로"], "서툶")
    if main["wins"] == GAMES and skilled["wins"] < GAMES:
        wrong.append(f"{cell(skilled['step'])}.hp: 능숙한 솜씨가 집니다. 적 체력을 낮추세요")
    if clumsy["step"] < LIMIT["beginner"] * steps:
        wrong.append(f"{cell(clumsy['step'])}.hp: 서툰 솜씨가 {clumsy['step']}단계에서 집니다. 처음 하는 사람도 {LIMIT['beginner']:.0%}는 가야 하니 이 단계까지의 hp 를 낮추세요")
    if clumsy["wins"] == GAMES and clumsy["lives"] > .9 * each:
        wrong.append("stages[].hp: 서툰 솜씨로도 거의 놓치지 않습니다. 너무 쉬우니 적 체력을 올리세요")
    if main["crowded"] > .5 or skilled["crowded"] > .5:
        wrong.append(f"units.*.coins: 터가 좁아 유닛 {max(main['crowded'], skilled['crowded']):.0f}기가 설 자리가 없습니다. 유닛 값을 올리거나 map.draw 에서 터를 넓히세요")
    for name, way in bad.items():
        r = run(name, way, "보통")
        if r["wins"] > GAMES // 4:
            mine = ", ".join(f"units.{k}" for k in way["guns"]) if way["guns"] and way["guns"] != d.data["plan"]["guns"] else "stages[]"
            wrong.append(f"{mine}: '{name}' 으로도 이깁니다({GAMES}판 중 {r['wins']}판). 한 가지로 다 되면 고를 까닭이 없습니다. " + CURE.get(name, CURE["한 유닛"]))
    for name, way in good.items():
        if name != "설계대로" and run(name, way, "보통")["wins"] < GAMES - GAMES // 4 and main["wins"] == GAMES:
            r = results[name, "보통"]
            key = next((k for k in d.guns if name == f"{d.guns[k]['label']} 섞기"), "caster")
            wrong.append(f"{'units.' + key if key in d.guns else key}: '{name}' 방법이 {GAMES}판 중 {GAMES - r['wins']}판을 집니다({r['step']}단계 {cell(r['step'])}쯤). 사면 손해인 유닛이 "
                         + ("없게 storm 을 올리거나 coins 를 낮추세요" if key == "caster" else "없게 damage·plus 를 올리거나 coins 를 낮추거나, 그 단계의 적을 이 유닛이 잡을 수 있는 크기로 바꾸세요"))
    typical = sorted(results[name, "보통"]["lives"] for name in good)[(len(good) - 1) // 2]
    lines.append(f"쓸 만한 방법들의 가운데 라이프 {typical}/{each}")
    if typical > high * each:
        wrong.append(f"stages[].hp: 쓸 만한 방법의 절반 넘게가 하나도 안 놓치고 끝납니다(가운데 {typical}/{each}). 너무 쉽습니다. 적 체력을 올리세요({high:.0%} 아래로)")
    pace(d, lanes, good, results, lines, wrong)
    # 여럿이 할 때: 라이프를 더해 함께 쓴다. 한 사람이 서툴러도 남이 메워야 한다
    if len(lanes) > 1:
        team = ["보통"] * (len(lanes) - 1) + ["서툶"]
        lost = sum(1000 - play(d, lanes[i], good["설계대로"], lv, 5 + i, lives=1000)["lives"] for i, lv in enumerate(team))
        lines.append(f"{len(team)}명({', '.join(team)}): 라이프 {max(0, each * len(team) - lost)}/{each * len(team)}")
        if lost >= each * len(team):
            wrong.append("economy.lives: 한 사람이 서툴면 여럿이 해도 집니다. 라이프를 늘리거나 적 체력을 낮추세요")
    if wrong and shape:
        wrong.append("(지형을 고치면 난이도 숫자도 달라집니다. 지형부터 고치고 다시 재세요)")
    return {"lines": lines, "results": results}, groups


CURE = {                      # 한 가지 방법으로 이길 때 고칠 것
    "가만히": "적 체력을 올리세요",
    "유닛만": "뒤쪽 적의 armor 를 올리세요. 업그레이드 없이는 못 뚫어야 합니다",
    "업그레이드만": "물량으로 오는 적의 gap 을 줄이거나 upgrade.more 를 올리세요",
    "한 유닛": "폭발형이면 작은 적(size 1)을 더 많이(gap 을 짧게), 진동형이면 큰 적을, 한 발이 약한 유닛이면 armor 가 높은 적을 넣거나 그 적의 hp 를 올리세요",
}


def pace(d, lanes, good, results, lines, wrong):
    """단계마다 긴장이 고른가: 살 것 없이 기다리는 시간, 깊이 들어오는 적의 수, 라이프를 뺏는 적이 하나에 몰리는지."""
    games = results["설계대로", "보통"]["games"]
    idle = max(g["idle"] for g in games)
    rows = [pressure(d, lanes[i % len(lanes)], g["deep"]) for i, g in enumerate(games)]
    deep = {k: sorted(r[k] for r in rows)[len(rows) // 2] for k in rows[0]}
    lost = dict.fromkeys(deep, 0)
    for (name, _level), r in results.items():
        if name in good:
            for g in r["games"]:
                for (key, *_rest), n in zip(d.steps, g["leaks"]):
                    lost[key] += n
    total = sum(lost.values())
    lines.append(f"살 것 없이 기다린 가장 긴 시간 {idle:.0f}초, 적이 들어온 깊이 " + ", ".join(f"{k} {v:.0%}" for k, v in deep.items())
                 + ", 놓친 적 " + ", ".join(f"{k} {n}" for k, n in lost.items()))
    if results["설계대로", "보통"]["wins"] < GAMES:
        wrong.append("(유닛을 섞는 방법과 단계마다의 긴장은 뜻한 방법이 이긴 뒤에 판정합니다)")
        return
    if idle > LIMIT["idle"]:
        wrong.append(f"economy.kills_per_coin: 아무것도 못 사고 {idle:.0f}초를 기다립니다. {LIMIT['idle']}초 안이어야 합니다. kills_per_coin 이나 upgrade.minerals 를 낮추거나 stages[].gap 을 줄이세요")
    order = [s["id"] for s in d.data["stages"]]
    calm = [k for k, v in deep.items() if v < LIMIT["press"]]
    if len(calm) > len(deep) / 2:
        wrong.append(", ".join(f"stages[{order.index(k) + 1}].hp" for k in calm) + f": {', '.join(calm)} 가 나오자마자 죽습니다. 절반이 넘는 적이 휙 지나가면 "
                     "긴장이 없습니다. 이 적들의 체력을 올리세요")
    worst = max(lost, key=lost.get)
    if total > d.eco["lives"] and lost[worst] > LIMIT["stuck"] * total:
        wrong.append(f"stages[{order.index(worst) + 1}].hp: 놓친 적의 {lost[worst] / total:.0%} 가 {worst} 입니다. 여기서만 막히고 다른 적은 그냥 지나갑니다. "
                     "이 적의 체력을 낮추고 다른 적의 체력을 올리세요")


def suggest(d, lane, ease):
    """단계마다 '보통'이 하나도 안 놓치는 가장 큰 체력을 찾아 ease 를 곱한다. 앞 단계부터 차례로 정한다."""
    way, hp = ways(d)[0]["설계대로"], [1.0] * len(d.steps)
    for i in range(len(d.steps)):
        low, high = (max(1.0, hp[i - 1] * .15), hp[i - 1] * 8) if i else (1.0, 65000.0)
        while high / low > 1.05:
            mid = math.sqrt(low * high)
            hp[i] = mid
            r = play(d, lane, way, "보통", 3, hp, lives=10 ** 6, stop=i)
            low, high = (low, mid) if any(r["leaks"]) else (mid, high)
        hp[i] = low * (ease[0] + (ease[1] - ease[0]) * i / (len(hp) - 1))
    return hp


def miss(d, lanes, floor=-1e9):
    """난이도 기준에서 얼마나 벗어났나. 0 이면 다 맞고, 작을수록 멀다. floor 밑으로 내려가면 그만 잰다. (점수, [어긋난 방법])"""
    good, bad = ways(d)
    total, notes = 0.0, []

    def games(way, level="보통"):
        """이기면 남은 라이프의 몫, 지면 얼마나 일찍 졌는지(음수)."""
        out = []
        for i in range(GAMES):
            g = play(d, lanes[i % len(lanes)], way, level, i + 1)
            out.append(g["lives"] / d.eco["lives"] if g["win"] else g["step"] / len(d.steps) - 1.02)
        return sorted(out)

    def take(name, loss):
        nonlocal total
        if loss > 1e-9:
            total -= loss
            notes.append((name, round(loss, 2)))
        return total < floor
    main = games(good["설계대로"])
    if take("설계대로", 3 * max(0, .35 - main[0])):
        return total, notes
    for name, way in bad.items():               # 한 가지 방법은 한 판까지만 이겨도 된다. 많이 남기고 이길수록 멀다
        if name not in ("가만히", "업그레이드만"):
            g = games(way)
            if take(name, sum(.25 + q for q in g[1:-1] if q > 0) * 1.5 + max(0, g[-1]) * .1):
                return total, notes
    lives = [main[(GAMES - 1) // 2]]
    for name, way in good.items():
        if name != "설계대로":
            g = games(way)
            lives.append(g[(GAMES - 1) // 2])
            if take(name, sum(.4 - q if q <= 0 else max(0, .1 - q) for q in g)):
                return total, notes
    take("너무 쉬움", 4 * max(0, sorted(lives)[(len(lives) - 1) // 2] - .9))
    rough = games(good["설계대로"], "서툶")
    take("서툶", 3 * max(0, -.3 - rough[(GAMES - 1) // 2]) + 2 * max(0, rough[0] - .85))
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
                nudge(rng.choice(src["stages"]), "gap", .3, 2)
            elif what < .84:
                row = rng.choice(src["stages"])["steps"]
                i = rng.randrange(len(row))
                row[i] = 100 if i == len(row) - 1 else min(97, max(15, round(row[i] * rng.choice((.9, 1.1)))))
                row.sort()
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
        v, notes = miss(Design(d.stats, src, strict=False), lanes, best)
        if v > best:
            best = here = v
            now = top = src
            say(f"체력 모두 x{part}: {best:.2f} {notes}")
    while time.time() < end and best < -.01:
        src = shaken(now)
        try:
            v, notes = miss(Design(d.stats, src, strict=False), lanes, here - .3)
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
    p.add_argument("--suggest", action="store_true")
    p.add_argument("--tune", type=float, metavar="초", help="이 시간 동안 기준에 맞는 수치를 찾는다. 다 맞으면 일찍 끝난다")
    p.add_argument("--options", metavar="조각.json", help="선택 항목을 켜고 잰다. --tune 은 이 조각 안의 값만 맞춰 조각.tuned.json 에 적는다")
    p.add_argument("--swap", action="append", default=[], metavar="이름=유닛", help="유닛을 바꾼 채로 재고 맞춘다. 찾은 설계에는 바꾼 유닛이 적힌다")
    p.add_argument("--seed", type=int, default=1, help="--tune 이 흔드는 차례. 막히면 다른 수로 한 번 더 돌린다")
    p.add_argument("--ease", default="0.5,0.95", help="첫 단계와 마지막 단계에서 버틸 수 있는 체력의 몇 배로 할지")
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
        print(f"가장 나은 값(점수 {best:.2f}, 0이면 이기고 지는 기준이 다 맞음)을 적었습니다 → {path}. 기다리는 시간과 한 적에 몰리는지는 여기서 안 재니 --check 로 다시 보세요")
        return
    if not args.suggest:
        report, wrong = judge(d, land)
        print("\n".join(report["lines"]))
        if any(wrong.values()):
            raise RecipeError(groups=wrong)
        return
    lane = Lane(land.lines[0], land.courts[0])
    for (key, hp, seconds, _g), want in zip(d.steps, suggest(d, lane, [float(x) for x in args.ease.split(",")])):
        print(f"{key:10} {hp:3}% {seconds:.0f}초  지금 {d.foes[key]['hp'] * hp / 100:7.0f}  알맞은 체력 {want:7.0f}")


if __name__ == "__main__":
    try:
        main()
    except RecipeError as e:
        raise SystemExit(f"오류: {e}")
