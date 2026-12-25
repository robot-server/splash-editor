"""설계가 놀이가 되는지 숫자로 본다.

    python3 balance.py 내설계/design.json              모의 결과를 방법과 솜씨마다 보여 준다
    python3 balance.py 내설계/design.json --suggest    단계마다 알맞은 적 체력을 찾아 준다

레인 하나를 처음부터 끝까지 돌린다. 적은 실제 지형에서 잰 가장 짧은 길을 걷고, 터의 유닛은 사거리 안에서 가장 가까운
적을 쏜다. 적끼리 밀거나 엉키는 것, 뽑기, 라이프를 사는 것은 들어 있지 않다.
"""
import argparse
import math
import os
import random
import tempfile

from recipe import CROWD, Design, RecipeError, draw, unit_table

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
         "lives": (.2, .95), "beginner": .7, "prize": (.6, 1.4)}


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
    now, shop, step, left, wait = 0.0, 4.0, -1, float(d.eco["ready"]), 0.0
    walkers, posts, cool, leaks, peak, crowded = [], [], {}, [0] * len(d.steps), 0, 0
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
                posts = deploy(d, lane, army, focus)
                crowded = max(crowded, sum(army.values()) - sum(p[2] for p in posts))
        # 걷기
        for w in walkers:
            w[0] += w[2]["speed"] * TILES * STEP
        out = [w for w in walkers if w[0] >= end]
        for w in out:
            leaks[w[3]] += 1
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
            coins += dead / d.eco["kills_per_coin"]
            walkers = [w for w in walkers if w[1] > 0]
    return {"win": lives > 0, "lives": max(0, lives), "step": min(step + 1, len(d.steps)), "time": now, "leaks": leaks, "army": army,
            "levels": levels, "casters": casters, "peak": peak, "crowded": crowded, "kills": kills, "coins": coins}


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
    """미로와 땅의 꼴이 기준에 맞는지."""
    wrong, lines = [], []
    lanes = [Lane(line, court) for line, court in zip(land.lines, land.courts)]
    import field
    for i, (lane, raw) in enumerate(zip(lanes, land.lines), 1):
        straight = math.dist(raw[0], raw[-1])
        bends = field.turns(raw)
        reach = min(g["range"] for g in d.guns.values() if g["range"] >= 4) + REACH
        cover, best = lane.cover(reach), lane.seen(reach)
        slow = lane.length / (min(f["speed"] for f in d.foes.values()) * TILES)
        lines.append(f"{i}번 레인: 길 {lane.length:.0f}타일, 모퉁이 {bends}번, 터 {len(land.courts[i - 1])}칸, 터에서 닿는 길 {cover:.0%}, 가장 느린 적 {slow:.0f}초")
        if lane.length < LIMIT["length"]:
            wrong.append(f"{i}번 레인: 길이 {lane.length:.0f}타일뿐입니다. {LIMIT['length']}타일은 넘게 감아 돌리세요")
        if bends < LIMIT["turns"] or lane.length < LIMIT["wind"] * straight:
            wrong.append(f"{i}번 레인: 길이 미로가 아닙니다(모퉁이 {bends}번, 곧은 거리의 {lane.length / max(1, straight):.1f}배). "
                         f"터를 감고 돌게 해 모퉁이를 {LIMIT['turns']}번 넘게 만드세요")
        if cover < LIMIT["cover"]:
            wrong.append(f"{i}번 레인: 터에서 닿는 길이 {cover:.0%}뿐입니다. 길을 터 쪽으로 붙이거나 터를 길 사이로 뻗게 하세요")
        if best and best[0][0] < 1.25 * best[len(best) // 2][0]:
            wrong.append(f"{i}번 레인: 터 어디에 서도 닿는 길이가 비슷합니다. 어디에 세울지 고를 까닭이 없으니 길 여러 줄이 겹쳐 닿는 자리를 만드세요")
        if slow > 100:
            wrong.append(f"{i}번 레인: 가장 느린 적이 출구까지 {slow:.0f}초 걸립니다. 100초를 넘으면 마지막에 기다리기만 합니다")
    lengths, rooms = [ln.length for ln in lanes], [len(c) for c in land.courts]
    if max(lengths) > min(lengths) * (1 + LIMIT["even"]) or max(rooms) > min(rooms) * 1.15:
        wrong.append(f"레인마다 조건이 다릅니다(길 {[round(x) for x in lengths]}타일, 터 {rooms}칸). 같은 모양을 옮기거나 뒤집어 쓰세요")
    look = land.look()
    lines.append(f"땅: 지형 묶음 {look['groups']}가지, 가장 넓은 지형 {look['most']:.0%}, 검은 칸 {look['black']:.1%}")
    if look["groups"] < LIMIT["groups"] or look["most"] > LIMIT["most"]:
        wrong.append(f"땅이 단조롭습니다(지형 묶음 {look['groups']}가지, 한 지형이 {look['most']:.0%}). 바깥 땅에 다른 지형을 섞으세요")
    if look["black"] > LIMIT["black"]:
        wrong.append(f"검은 칸이 {look['black']:.1%} 있습니다. 벽은 보이는 타일로 칠하세요")
    return wrong, lines, lanes


def judge(d, land):
    """최소 품질. (보고할 줄들, 못 미치는 까닭들)을 돌려준다.

    방법마다 레인과 난수를 바꿔 GAMES 판을 한다. 한 판만 보면 타일 몇 개 차이로 이기고 지는 것이 바뀐다.
    """
    wrong, lines, lanes = ground(d, land)
    if wrong:
        return {"lines": lines}, wrong
    each, steps = d.eco["lives"], len(d.steps)
    good, bad = ways(d)
    results = {}

    def run(name, way, level):
        games = [play(d, lanes[i % len(lanes)], way, level, i + 1) for i in range(GAMES)]
        r = results[name, level] = {
            "wins": sum(g["win"] for g in games), "lives": sorted(g["lives"] for g in games)[(GAMES - 1) // 2],
            "step": sorted(g["step"] for g in games)[(GAMES - 1) // 2], "crowded": max(g["crowded"] for g in games)}
        g = games[0]
        lines.append(f"{level} {name:10} {r['wins']}/{GAMES}판 이김, 라이프 {r['lives']:3}/{each} {r['step']:2}/{steps}단계 "
                     f"{g['time'] / 60:.1f}분 유닛 {dict((d.guns[k]['label'], n) for k, n in g['army'].items())} 업 {list(g['levels'].values())}")
        return r
    main = run("설계대로", good["설계대로"], "보통")
    low, high = LIMIT["lives"]
    if main["wins"] < GAMES:
        wrong.append(f"뜻한 방법(plan)으로도 보통 솜씨가 {GAMES}판 중 {GAMES - main['wins']}판을 {main['step']}단계쯤에서 집니다. 그 앞 단계의 적 체력·방어력을 낮추거나 "
                     "코인을 더 주세요. --suggest 가 알맞은 체력을 찾아 줍니다")
    elif main["lives"] < low * each:
        wrong.append(f"보통 솜씨가 뜻한 방법으로도 라이프 {main['lives']}/{each} 만 남깁니다. 너무 어렵습니다. 적 체력을 낮추세요(남는 몫 {low:.0%} 넘게)")
    skilled, clumsy = run("설계대로", good["설계대로"], "능숙"), run("설계대로", good["설계대로"], "서툶")
    if main["wins"] == GAMES and skilled["wins"] < GAMES:
        wrong.append("능숙한 솜씨가 집니다. 적 체력을 낮추세요")
    if clumsy["step"] < LIMIT["beginner"] * steps:
        wrong.append(f"서툰 솜씨가 {clumsy['step']}단계에서 집니다. 처음 하는 사람도 {LIMIT['beginner']:.0%}는 가야 하니 앞쪽 단계를 쉽게 하세요")
    if clumsy["wins"] == GAMES and clumsy["lives"] > .9 * each:
        wrong.append("서툰 솜씨로도 거의 놓치지 않습니다. 너무 쉬우니 적 체력을 올리세요")
    if main["crowded"] > .5 or skilled["crowded"] > .5:
        wrong.append(f"터가 좁아 유닛 {max(main['crowded'], skilled['crowded']):.0f}기가 설 자리가 없습니다. 터를 넓히거나 유닛 값을 올리세요")
    for name, way in bad.items():
        r = run(name, way, "보통")
        if r["wins"] > GAMES // 4:
            wrong.append(f"'{name}' 으로도 이깁니다({GAMES}판 중 {r['wins']}판). 한 가지로 다 되면 고를 까닭이 없습니다. 그 방법에 강한 적(많고 빠른 적이나 방어력 높은 적)을 넣거나 체력을 올리세요")
    for name, way in good.items():
        if name != "설계대로" and run(name, way, "보통")["wins"] < GAMES - GAMES // 4:
            r = results[name, "보통"]
            wrong.append(f"'{name}' 은 {GAMES}판 중 {GAMES - r['wins']}판을 집니다({r['step']}단계쯤). 사면 손해인 유닛이 없게 피해·값을 올리거나 그 유닛이 잘 잡는 적을 넣으세요")
    typical = sorted(results[name, "보통"]["lives"] for name in good)[(len(good) - 1) // 2]
    lines.append(f"쓸 만한 방법들의 가운데 라이프 {typical}/{each}")
    if typical > high * each:
        wrong.append(f"쓸 만한 방법의 절반 넘게가 하나도 안 놓치고 끝납니다(가운데 {typical}/{each}). 너무 쉽습니다. 적 체력을 올리세요({high:.0%} 아래로)")
    # 여럿이 할 때: 라이프를 더해 함께 쓴다. 한 사람이 서툴러도 남이 메워야 한다
    if len(lanes) > 1:
        team = ["보통"] * (len(lanes) - 1) + ["서툶"]
        lost = sum(1000 - play(d, lanes[i], good["설계대로"], lv, 5 + i, lives=1000)["lives"] for i, lv in enumerate(team))
        lines.append(f"{len(team)}명({', '.join(team)}): 라이프 {max(0, each * len(team) - lost)}/{each * len(team)}")
        if lost >= each * len(team):
            wrong.append("한 사람이 서툴면 여럿이 해도 집니다. 라이프를 늘리거나 적을 약하게 하세요")
    for i, pad in enumerate(d.pads, 1):
        if pad["gives"] == "draw":
            back = sum(value(d, p) for p in pad["prizes"]) / len(pad["prizes"]) / pad["coins"]
            lines.append(f"{i}번 발판 뽑기: 코인 하나에 평균 {back:.2f} 만큼 돌아온다")
            if not LIMIT["prize"][0] <= back <= LIMIT["prize"][1]:
                wrong.append(f"{i}번 발판 뽑기는 코인 하나에 평균 {back:.2f} 만큼 돌아옵니다. {LIMIT['prize'][0]}~{LIMIT['prize'][1]} 사이로 상품을 고치세요")
    costs = [d.price(p) for p in d.pads]
    if max(costs) > CROWD:
        wrong.append(f"값이 코인 {max(costs)}개인 발판이 있습니다. 코인은 한 번에 {CROWD}개까지만 나와 있으니 그 아래로 정하세요")
    return {"lines": lines, "results": results}, wrong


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


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("design")
    p.add_argument("--suggest", action="store_true")
    p.add_argument("--ease", default="0.5,0.95", help="첫 단계와 마지막 단계에서 버틸 수 있는 체력의 몇 배로 할지")
    args = p.parse_args()
    d = Design(unit_table(), args.design)
    with tempfile.TemporaryDirectory() as folder:
        _cli, land = draw(d, os.path.join(folder, "t.scx"))
    if not args.suggest:
        report, wrong = judge(d, land)
        print("\n".join(report["lines"] + ["- " + w for w in wrong]))
        return
    lane = Lane(land.lines[0], land.courts[0])
    for (key, hp, seconds, _g), want in zip(d.steps, suggest(d, lane, [float(x) for x in args.ease.split(",")])):
        print(f"{key:10} {hp:3}% {seconds}초  지금 {d.foes[key]['hp'] * hp / 100:7.0f}  알맞은 체력 {want:7.0f}")


if __name__ == "__main__":
    try:
        main()
    except RecipeError as e:
        raise SystemExit(f"오류: {e}")
