"""한 레인을 숫자로 돌려 본다: python3 balance.py [--style 섞기] [--level 보통]

적은 정해진 길을 걷고, 언덕의 유닛은 사거리 안에서 가장 가까운 적을 쏜다. 적끼리 밀거나 길에서 엉키는 것은
들어 있지 않다. 하는 방식(style)은 무엇을 어떤 차례로 사는지, 솜씨(level)는 번 돈을 얼마나 제때 쓰고
유닛을 얼마나 좋은 자리에 모으는지다.
"""
import argparse
import math
import random

from recipe import SIZE_FACTOR

STEP = .2                     # 초
TILES = 23.81 / 32            # 픽셀/프레임 → 타일/초
REACH = .6                    # 사거리는 몸 가장자리끼리 잰다. 두 유닛의 반지름을 더한 타일
LEVELS = {                    # 쓰는 돈의 비율, 다시 사기까지 쉬는 초, 좋은 자리에 두는 비율, 스톰을 쓰는 비율
    "서툶": (.75, 8, .55, .4),
    "보통": (.9, 4, .8, .7),
    "능숙": (1, 2, 1, .95),
}
# 어떤 차례로 사는가. 숫자는 골짜기를 여는 때(그때까지 쓴 유닛 값), 글자는 유닛을 섞는 비율
STYLES = {
    "섞기": {"loops": (350, 900, 1700), "army": "ggcgcs"},
    "유닛만": {"loops": (), "army": "ggcgcs"},
    "길 먼저": {"loops": (0, 0, 0), "army": "ggcgcs"},
    "길 하나 먼저": {"loops": (0, 900, 1700), "army": "ggcgcs"},
    "길 늦게": {"loops": (1500, 2600, 3700), "army": "ggcgcs"},
    "길 둘만": {"loops": (350, 900), "army": "ggcgcs"},
    "마린만": {"loops": (350, 900, 1700), "army": "g"},
    "골리앗만": {"loops": (350, 900, 1700), "army": "c"},
    "템플러만": {"loops": (350, 900, 1700), "army": "gs"},
    "가만히": {"loops": (), "army": ""},
}
ROLE = {"g": "gunner", "c": "cannon", "s": "caster"}


class Road:
    """레인 안에서 적이 걷는 길. 골짜기를 열었는지에 따라 갈래에서 다음 토막이 달라진다."""

    def __init__(self, plan):
        self.next, self.at = {}, {}
        for name, point, _zone in plan.nodes():
            self.at[name] = point
        self.plan = plan
        self.near = {}
        self._land = None

    def land(self, spots):
        if self._land is None:
            self._land = blocks(spots)
        return self._land

    def onward(self, name, opened):
        return self.plan.onward(name, opened)

    def length(self, opened):
        name, total = "spawn", 0
        while name != "exit":
            after = self.onward(name, opened)
            total, name = total + math.dist(self.at[name], self.at[after]), after
        return total

    def samples(self, opened):
        name, out = "spawn", []
        while name != "exit":
            after = self.onward(name, opened)
            a, b = self.at[name], self.at[after]
            n = max(1, round(math.dist(a, b) * 2))
            out += [(a[0] + (b[0] - a[0]) * (i + .5) / n, a[1] + (b[1] - a[1]) * (i + .5) / n) for i in range(n)]
            name = after
        return out


def blocks(spots):
    """언덕을 2x2칸 덩이로 묶는다: (가운데, 설 수 있는 칸 수). 골리앗은 한 칸, 마린은 반 칸을 쓴다."""
    out = {}
    for x, y in spots:
        out.setdefault((x // 2, y // 2), []).append((x + .5, y + .5))
    return [((sum(x for x, _y in c) / len(c), sum(y for _x, y in c) / len(c)), len(c)) for c in out.values()]


def ranked(road, land, opened, reach):
    """사거리 안에 드는 길이가 긴 덩이부터 (길이, 가운데, 칸 수)."""
    key = (tuple(sorted(opened)), round(reach, 2))
    if key not in road.near:
        line = road.samples(opened)
        road.near[key] = sorted(((sum(math.dist(at, p) <= reach for p in line) / 2, at, room) for at, room in land),
                                reverse=True)
    return road.near[key]


ROOM = {"gunner": .5, "cannon": 1}


def deploy(road, land, opened, guns, army, focus):
    """유닛을 자리에 나눈다. focus 만큼은 좋은 자리부터 채우고 나머지는 어중간한 자리에 둔다."""
    left = {at: room for at, room in land}
    posts = []
    for role in ("cannon", "gunner"):
        table = ranked(road, land, opened, guns[role]["range"] + REACH)
        table = [row for row in table if row[0] > 0]
        for share, start in ((focus, 0), (1 - focus, int(len(table) * .3))):
            n = army[role] * share
            for _far, at, _room in table[start:]:
                if n <= 0:
                    break
                fits = min(n, left[at] / ROOM[role])
                if fits > 0:
                    posts.append((role, at, fits))
                    left[at] -= fits * ROOM[role]
                    n -= fits
    return posts


def play(plan, spots, style="섞기", level="보통", seed=1, road=None):
    """한 판. 남은 라이프와 웨이브마다 새어 나간 수를 돌려준다."""
    rng, road, rules = random.Random(seed), road or Road(plan), plan.rules
    spend, pause, focus, cast = LEVELS[level]
    how = STYLES[style]
    guns = {r: plan.gun(r) for r in ("gunner", "cannon")}
    army = {"gunner": 0, "cannon": 0, "caster": 0}
    charge, opened, spent = [], set(), 0
    ore, lives, now = rules["start_minerals"], rules["lives"], 0.0
    leaks, peak, foes, queue = [0] * len(plan.waves), 0, [], []
    clock, wave, shop_at, turn, cool = rules["first_wait"], 0, 3.0, 0, {}
    loops = [lp["id"] for lp in plan.layout["loops"]]
    order = sorted(loops, key=lambda i: (i != "middle", rng.random()))
    land, posts = road.land(spots), []
    while lives > 0:
        now += STEP
        clock -= STEP
        if clock <= 0 and wave < len(plan.waves):
            row = plan.waves[wave]
            for kind, count, hp, gap in row["groups"]:
                queue += [(now + i * gap, kind, hp, wave) for i in range(count)]
            queue.sort()
            clock, wave = row["wait"], wave + 1
            ore += rules["wave_grant"] if wave > 1 else 0
        while queue and queue[0][0] <= now:
            _t, kind, hp, number = queue.pop(0)
            e = plan.enemies[kind]
            foes.append([road.at["spawn"][0], road.at["spawn"][1], "spawn", e["hp"] * hp / 100, kind, number, 0.0])
        # 사기
        if now >= shop_at and how["army"]:
            shop_at = now + pause
            while True:
                want = len(opened) < len(how["loops"]) and spent >= how["loops"][len(opened)]
                price = rules["loop_cost"] if want else rules["roles"][ROLE[how["army"][turn % len(how["army"])]]]["cost"]
                if ore * spend < price:
                    break
                ore -= price
                if want:
                    opened.add(order[len(opened)])
                else:
                    role = ROLE[how["army"][turn % len(how["army"])]]
                    army[role] += 1
                    spent += price
                    turn += 1
                    if role == "caster":
                        charge.append(50.0)
                posts = deploy(road, land, opened, guns, army, focus)
        # 걷기
        for f in foes:
            left = plan.enemies[f[4]]["speed"] * TILES * STEP
            while left > 0:
                after = road.onward(f[2], opened) if f[6] == 0 else f[7]
                if f[6] == 0:
                    f[7:] = [after]
                a, b = road.at[f[2]], road.at[after]
                span = math.dist(a, b)
                if f[6] + left < span:
                    f[6] += left
                    left = 0
                    k = f[6] / span
                    f[0], f[1] = a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k
                else:
                    left -= span - f[6]
                    f[2], f[6] = after, 0
                    f[0], f[1] = b
                    if after == "exit":
                        break
        gone = [f for f in foes if f[2] == "exit"]
        for f in gone:
            lives -= plan.enemies[f[4]]["lives"]
            leaks[f[5]] += 1
        foes = [f for f in foes if f[2] != "exit"]
        peak = max(peak, len(foes))
        # 쏘기
        for role, spot, n in posts:
            gun = guns[role]
            reach = gun["range"] + REACH
            shots = cool.get((role, spot), 0) + n * STEP / gun["cooldown"]
            near = sorted((math.dist(spot, f[:2]), i) for i, f in enumerate(foes)
                          if abs(f[0] - spot[0]) <= reach and abs(f[1] - spot[1]) <= reach and f[3] > 0)
            for d, i in near:
                if d > reach or shots < 1:
                    break
                e = plan.enemies[foes[i][4]]
                hit = max(.5, (gun["damage"] - e["armor"]) * SIZE_FACTOR[gun["type"]][e["size"] - 1])
                use = min(int(shots), math.ceil(foes[i][3] / hit))
                foes[i][3] -= use * hit
                shots -= use
            cool[role, spot] = min(shots, max(1, n))
        # 스톰: 가장 좋은 자리에서 9타일 안, 셋 이상 뭉친 곳에 쓴다
        cost = rules["roles"]["caster"]["energy"]
        for i in range(len(charge)):
            charge[i] = min(200, charge[i] + .744 * STEP)
            if charge[i] >= cost and foes and posts and rng.random() < cast * STEP:
                spot = posts[0][1]
                close = [f for f in foes if math.dist(spot, f[:2]) <= 10]
                if close:
                    aim = max(rng.sample(close, min(6, len(close))),
                              key=lambda f: sum(math.dist(f[:2], g[:2]) <= 1.5 for g in close))
                    hit = [f for f in close if math.dist(f[:2], aim[:2]) <= 1.5]
                    if len(hit) >= 3 or any(plan.enemies[f[4]]["lives"] > 1 for f in hit):
                        charge[i] -= cost
                        for f in hit:
                            f[3] -= rules["roles"]["caster"]["damage"] * 8 * .6    # 움직이는 적은 다 맞지 않는다
        for f in foes:
            if f[3] <= 0:
                ore += plan.enemies[f[4]]["bounty"]
        foes = [f for f in foes if f[3] > 0]
        if wave == len(plan.waves) and not foes and not queue:
            break
    return {"win": lives > 0, "lives": max(0, lives), "leaks": leaks, "time": now, "wave": wave, "peak": peak,
            "army": army, "loops": len(opened), "ore": ore}


def party(plan, levels, style="섞기", seed=3, road=None):
    """여럿이 할 때 남는 라이프. 라이프는 사람 수만큼 더해 함께 쓰고, 레인마다 오는 적은 같다."""
    road, each, lost = road or Road(plan), plan.rules["lives"], 0
    plan.rules["lives"] = 10 ** 6
    try:
        for i, level in enumerate(levels):
            lost += 10 ** 6 - play(plan, plan.layout["hill"], style, level, seed + i, road)["lives"]
    finally:
        plan.rules["lives"] = each
    return each * len(levels) - lost


def main():
    import recipe
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--style", choices=STYLES)
    p.add_argument("--level", choices=LEVELS)
    p.add_argument("--tries", type=int, default=2)
    p.add_argument("--party", help="함께 하는 사람들의 솜씨. 예: 보통,보통,서툶")
    args = p.parse_args()
    plan = recipe.Plan(recipe.unit_table())
    spots, road = plan.layout["hill"], Road(plan)
    if args.party:
        levels = args.party.split(",")
        print(f"{args.party}: 라이프 {plan.rules['lives'] * len(levels)} 중 {party(plan, levels, args.style or '섞기', road=road)} 남음")
        return
    print(f"길이: 처음 {road.length(set()):.0f}타일, 모두 열면 "
          f"{road.length({lp['id'] for lp in plan.layout['loops']}):.0f}타일")
    for level in [args.level] if args.level else LEVELS:
        for style in [args.style] if args.style else STYLES:
            rows = [play(plan, spots, style, level, s, road) for s in range(args.tries)]
            r = rows[0]
            print(f"{level} {style:6} 이김 {sum(x['win'] for x in rows)}/{len(rows)} 라이프 {r['lives']:2} "
                  f"웨이브 {r['wave']:2} 시간 {r['time'] / 60:.1f}분 최대 {r['peak']}마리 {r['army']} 골짜기 {r['loops']} "
                  f"새어 나감 {r['leaks']}")


if __name__ == "__main__":
    main()
