"""설계의 상대, 갈래, 보스의 세기를 맞춰 준다.

    python3 tune.py 설계.json                               표만 본다
    python3 tune.py 설계.json --fit 새설계.json               상대 → 갈래 → 보스 차례로 모두 맞춘다
    python3 tune.py 설계.json --fit 새설계.json --only boss    상대와 갈래는 그대로 두고 보스만 맞춘다. 손으로 고친 뒤에 쓴다

적힌 생김새(빠른가, 작은가, 방어가 높은가, 값)는 두고 체력과 피해의 크기만 바꾼다. armor, count, gap, 값, 돈은 안 건드린다.
  foes     첫 병사로 첫 상대를 버티고, 그 뒤로는 그때쯤의 병사가 이기되 점점 빠듯하게. 갈래에 따라 쉬운 쪽이 뒤바뀌는 짝도 만든다. foe_hp 는 모두 100 이 된다
  classes  한 갈래로만 키웠을 때의 성적이 서로 비슷하게. 단계마다 같은 배수로 바꾼다
  boss     잘 키운 사람이 --boss 의 비율만큼 이기게. boss_hp 를 새로 적는다. boss_sets 는 안 건드린다
맞춘 뒤에도 recipe.py 의 검사는 따로 통과해야 한다.
"""
import argparse
import copy
import itertools
import json
import math
import os
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap                                                # noqa: E402
import quality                                              # noqa: E402
from balance import Balance                                 # noqa: E402
from design import Design, RecipeError, read_json           # noqa: E402

HEALTH = (.7, .35)          # 첫 상대와 마지막 상대에게 남길 체력의 비율
BOSS_HEALTH, BOSS_TIME = .4, .45     # 어림할 때 보스에게 이기고 남길 체력, 시계의 얼마쯤에 잡게 할지
WIN = .7                     # 잘 키운 사람이 보스를 이기는 비율. --boss 로 바꾼다


def stats():
    out = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL, check=True)
    return json.loads(out.stdout)


SLACK = .88                  # 보스 시계의 이만큼 안에 잡아야 이긴 것으로 친다
PARTS = ("foes", "classes", "boss")
KEEP = .8                    # 번 돈 가운데 죽은 병사로 잃지 않고 남는 몫(가정)


def budget(d, n, repeats=0):
    """적힌 차례로 n 명을 이겼을 때까지 한 사람이 번 돈. repeats 는 뒤에서부터 다시 한 수."""
    waves = lambda f: math.ceil((d.rules["time"] * scmap.GAME_TIME_UNIT - d.rules["ready"]) / f["gap"])
    first = sum(.9 * f["count"] * waves(f) * f["reward"] + f["bonus"] for f in d.foes[:n])
    more = sum(.9 * f["count"] * waves(f) * d.pay(f, 2) for f in d.foes[max(0, n - repeats):n])
    return d.rules["start_minerals"] + first + more + (d.rules["boss_bonus"] if n == len(d.foes) else 0)


def ready_armies(b, n, repeats=0):
    """그만큼 벌었을 때 가질 만한 병사들. 첫 줄은 모든 갈래를 섞은 것이고 그다음은 한 갈래씩이다."""
    money, k = b.d.rules["start_minerals"] + (budget(b.d, n, repeats) - b.d.rules["start_minerals"]) * KEEP, range(len(b.line))
    return [b.spend([b.base] * b.d.rules["start_soldiers"], money, b.goals(n), build)[0] for build in [tuple(k), *((c,) for c in k)]]


def level(b, armies, n, heads=1, tries=3):
    """잘 맞는 쪽 절반의 평균(처음 두 상대는 모두의 평균): (남는 체력, 걸린 시간). 한 가지 병사에 맞추면 돈을 어디에 쓰느냐에 따라 값이 널뛴다."""
    runs = sorted((result(b, [a] * heads, n, tries)[:2] for a in armies), key=lambda r: (-r[0], r[1]))[:len(armies) if n < 2 else (len(armies) + 1) // 2]
    return statistics.mean(r[0] for r in runs), statistics.mean(r[1] for r in runs)


def first_try(b):
    """시작할 때 살 수 있는 만큼 첫 병사만 사서 첫 상대와 싸웠을 때 남는 체력."""
    r = b.d.rules
    army = [b.base] * max(1, min(r["cap"], r["start_soldiers"] + r["start_minerals"] // b.d.soldier["price"]))
    runs = [b.fight([army], 0, s, heads=1) for s in range(4)]
    return statistics.mean(x["health"] if x["won"] else 0 for x in runs)


def result(b, armies, n, tries=5):
    runs = [b.fight(armies, n, s) for s in range(tries)]
    return statistics.mean(r["health"] * r["share"] if r["won"] else 0 for r in runs), statistics.mean(r["time"] for r in runs), sum(r["won"] for r in runs) / tries


def search(change, good, low, high, steps=9):
    """good(배수) 가 참인 가장 큰 배수. change 는 배수를 설계에 적는다."""
    for _ in range(steps):
        mid = (low * high) ** .5
        change(mid)
        low, high = (mid, high) if good() else (low, mid)
    change(low)
    return low


def climb(change, rate, want, low, high):
    """비율이 want 를 넘는 가장 큰 배수. 판마다 운이 있어 한 점씩 보면 헛짚으므로, 고르게 훑고 이웃과 평균을 낸 뒤 그 둘레를 다시 훑는다."""
    for count in (9, 7):
        step = (high / low) ** (1 / (count - 1))
        spots, got = [low * step ** i for i in range(count)], []
        for s in spots:
            change(s)
            got.append(rate())
        smooth = [statistics.mean(got[max(0, i - 1):i + 2]) for i in range(count)]
        best = max([i for i, v in enumerate(smooth) if v >= want], default=0)
        low, high = spots[max(0, best - 1)], spots[min(count - 1, best + 1)]
    change(spots[best])
    return spots[best]


def fit(data, table, win=WIN, parts=PARTS):
    """parts 에 든 것만 맞춘다: 상대, 갈래, 보스. 적힌 생김새는 두고 크기만 바꾼다."""
    data = copy.deepcopy(data)
    new = lambda: Balance(Design(data, table, folder=HERE))
    total, seats, again, k = len(data["foes"]), data["seats"], data["rules"]["repeats"], range(len(data["classes"]))
    bosses, tried = data["bosses"], set()

    def fit_foes():
        data["rules"]["foe_hp"] = [100] * seats
        for n, f in enumerate(data["foes"]):
            hp, damage = f["hp"], f["damage"]
            want = HEALTH[0] + (HEALTH[1] - HEALTH[0]) * n / (total - 1)

            floor = round(1.3 * max(1, data["soldier"]["damage"] - f["armor"]))      # 첫 병사에게도 두 방은 걸리게 한다

            def change(s):
                f["hp"], f["damage"] = max(floor, round(hp * s)), max(1, round(damage * s ** .6))

            def fine():
                b = new()
                if n == 0 and first_try(b) < .6:       # 첫 상대는 갈래를 안 고르고 첫 병사만 산 사람도 버텨야 한다
                    return False
                return level(b, ready_armies(b, n), n)[0] >= want
            search(change, fine, .1, 8, 10)

    def fit_order():
        """갈래마다 쉽고 어려움이 벌어진 짝을 골라, 어려운 쪽을 조금 낮춰 어느 갈래에게는 앞이, 다른 갈래에게는 뒤가 쉽게 만든다."""
        for _ in range(4):
            pairs = quality.order_pairs(new())[1]
            if sum(turn > quality.TURN + .02 for turn, *_r in pairs) >= quality.TWISTS:
                return
            some = [(max(g) - min(g), i, j, g) for turn, i, j, g in pairs if turn <= quality.TURN + .02 and (i, j) not in tried]
            if not some:
                return
            _spread, i, j, gaps = max(some)
            tried.add((i, j))
            f = data["foes"][j if sum(gaps) > 0 else i]          # 대체로 더 어려운 쪽
            hp, damage, best = f["hp"], f["damage"], (0, 1.0)

            def change(s):
                f["hp"], f["damage"] = max(5, round(hp * s)), max(1, round(damage * s ** .6))
            for s in (1.0, .92, .84, .76, .68, .6, .52):
                change(s)
                best = max(best, (next(t for t, a, z, _g in quality.order_pairs(new())[1] if (a, z) == (i, j)), s))
            change(best[1] if best[0] > quality.TURN else 1.0)

    def set_boss(shape, tough, fierce):
        for b, (hp, shield, dmg) in zip(bosses, shape):
            b["hp"], b["damage"] = min(80000, max(100, int(round(hp * tough, -2)))), max(5, round(dmg * fierce))
            if shield:
                b["shields"] = min(20000, int(round(shield * tough, -2)))

    def rough_boss():
        """혼자일 때의 보스를 어림한다. 사람 수에 따른 비율은 모두 100 으로 두고 시작한다."""
        solo = data["rules"]["boss_hp"][0] / 100
        shape = [(b["hp"] * solo, b.get("shields", 0) * solo, b["damage"]) for b in bosses]
        data["rules"]["boss_hp"] = [100] * seats
        armies, seconds, fierce = ready_armies(new(), total, again), data["rules"]["boss_time"] * scmap.GAME_TIME_UNIT, 1.0
        for _ in range(3):
            tough = search(lambda s: set_boss(shape, s, .02), lambda: level(new(), armies, total)[1] <= seconds * BOSS_TIME, .02, 12)
            fierce = search(lambda s: set_boss(shape, tough, s), lambda: level(new(), armies, total)[0] >= BOSS_HEALTH, .02, 6)
        return [(b["hp"], b.get("shields", 0), b["damage"]) for b in bosses]

    def fit_classes():
        """한 갈래로만 끝까지 갔을 때의 성적을 가운데 갈래에 맞춘다. 단계마다 체력과 피해를 같은 배수로 바꾼다."""
        def grade(c):
            b, points = new(), []
            for s in range(8):
                g = b.play(1, (c,), seed=900 + s)
                points.append(g["cleared"] / total + (g["won"] + g["boss"]["health"] - g["boss"]["rest"] if g["boss"] else -1))
            return statistics.mean(points)
        middle = statistics.median(grade(c) for c in k)
        for c in k:
            rows = [*data["classes"][c]["tiers"], data["classes"][c]["fuse"]]
            shape = [(r["hp"], r["damage"]) for r in rows]

            def change(s):
                for r, (hp, damage) in zip(rows, shape):
                    r["hp"], r["damage"] = min(60000, max(1, round(hp * s))), max(1, round(damage * s ** .5))
            if grade(c) < middle - .15:
                climb(change, lambda: -grade(c), -(middle + .05), 1.0, 2.5)      # 가운데를 넘지 않는 만큼만 올린다
            elif grade(c) > middle + .25:
                climb(change, lambda: grade(c) <= middle + .1, .5, .5, 1.0)

    # 갈래 조합마다 실제로 놀려서 보스 앞에 선 군대를 모으고, 그 군대로 보스를 이기는 비율을 맞춘다
    def teams(heads, builds, games):
        b, out = new(), {}
        for build in builds:
            out[build] = [g["armies"] for g in (b.play(heads, build, seed=500 + s) for s in range(games)) if g["boss"]]
        return out

    def share(groups, heads, fights=2):
        b = new()
        clock = data["rules"]["boss_time"] * scmap.GAME_TIME_UNIT * SLACK       # 시계가 다 되어 겨우 이기는 것은 이긴 것으로 치지 않는다
        runs = [r["won"] and r["time"] < clock for r in (b.fight(a, total, s, heads) for group in groups for a in group for s in range(fights))]
        return sum(runs) / max(1, len(runs))

    def fit_boss():
        shape, tough, fierce = rough_boss(), 1.0, 1.0
        solo = teams(1, [(c,) for c in k] + list(itertools.combinations(k, 2)), 8)
        for _ in range(2):                       # 가장 나은 셋이 바뀔 수 있어 두 번 맞춘다
            best = sorted(solo, key=lambda x: -share([solo[x]], 1, 4))[:3]
            s = climb(lambda s: set_boss(shape, tough * s, fierce * s ** .5), lambda: share([solo[x] for x in best], 1), win, .4, 2.5)
            tough, fierce = tough * s, fierce * s ** .5
        whole, ratio = [(b, b["hp"], b.get("shields", 0)) for b in bosses], [1.0]

        def scale(s):
            for b, hp, shield in whole:
                b["hp"] = min(80000, max(1, round(hp * s)))
                if shield:
                    b["shields"] = min(20000, round(shield * s))
        for heads in range(2, seats + 1):
            groups = teams(heads, best[:2], 4).values()
            ratio.append(climb(scale, lambda: share(groups, heads), win, .5, 5))
            scale(1.0)
        # 처음부터 끝까지 놀려서 되짚는다. 모자라면 그 사람 수의 체력만 조금 내리고, 남으면 조금 올린다
        for heads in range(1, seats + 1):
            games, step = 24 if heads == 1 else 10, .1
            for _ in range(6):
                scale(ratio[heads - 1])
                b = new()
                wins = lambda x, seed, n: sum(b.play(heads, x, seed=seed + s)["won"] for s in range(n)) / n
                top_build = max(best, key=lambda x: wins(x, 2000, games // 2))       # 고르는 판과 재는 판을 나눈다. 같은 판으로 재면 운 좋은 것을 고른다
                rate = wins(top_build, 3000, games)
                if win - .04 <= rate <= win + .16:
                    break
                ratio[heads - 1] *= 1 - step if rate < win else 1 + step
                step *= .75
        top = min(max(ratio), min(80000 / max(1, hp) for _b, hp, _s in whole))      # 체력의 한도. 넘는 사람 수는 boss_sets 를 늘려야 한다
        scale(top)
        data["rules"]["boss_hp"] = [min(100, max(5, round(100 * p / top))) for p in ratio]
        if max(ratio) > 1.2 * top:
            print("보스의 체력이 한도에 닿았습니다. 여럿일 때 쉬우면 rules.boss_sets 를 늘리거나 병사의 damage 를 모두 낮추세요.")

    if "foes" in parts:
        fit_foes()
    if "classes" in parts:
        rough_boss()
        fit_classes()
        if "foes" in parts:                      # 병사가 달라졌으니 상대도 다시 맞춘다
            fit_foes()
    if "foes" in parts:
        fit_order()
    if "boss" in parts:
        fit_boss()
    data["rules"]["boss_hp"] = [round(p * 100 / max(data["rules"]["boss_hp"])) for p in data["rules"]["boss_hp"]]
    return data


def show(data, table, folder):
    d = Design(data, table, folder=folder)
    b = Balance(d)
    print("같은 돈으로 섞어 키웠을 때와 한 갈래로만 키웠을 때, 싸운 뒤 남는 체력(%)\n" + f"{'상대':<14}{'hp':>6}{'피해':>5}  {'그때쯤의 병사':<34}{'남는 체력':>6}  " + "  ".join(c["name"] for c in d.classes))
    for n in range(len(b.foes) + 1):
        armies = ready_armies(b, n, d.rules["repeats"] if n == len(b.foes) else 0)
        army = armies[0]
        cells = []
        for one in armies[1:]:
            cells.append(result(b, [one], n, 3)[0])
        names = {}
        for k in army:
            names[k.name] = names.get(k.name, 0) + 1
        name, hp, dmg = ("보스", sum(x.hp for x in b.bosses), max(x.damage for x in b.bosses)) if n == len(b.foes) else (d.foes[n]["name"], d.foes[n]["hp"], d.foes[n]["damage"])
        print(f"{name:<14}{hp:>6}{dmg:>5}  {', '.join(f'{k} {v}' for k, v in names.items()):<34}{result(b, [army], n)[0] * 100:>6.0f}  " + "  ".join(f"{c * 100:>4.0f}" for c in cells))
    print("foe_hp", d.rules["foe_hp"], "boss_hp", d.rules["boss_hp"])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("design", help="설계 JSON")
    p.add_argument("--fit", metavar="새설계.json", help="맞춘 설계를 적을 곳. 없으면 표만 본다")
    p.add_argument("--only", metavar="foes,classes,boss", default=",".join(PARTS), help="이것만 맞춘다. 손으로 고친 뒤에는 보통 --only boss")
    p.add_argument("--boss", type=float, default=WIN, help=f"잘 키운 사람이 보스를 이기는 비율(기본 {WIN})")
    a = p.parse_args()
    parts = a.only.split(",")
    if set(parts) - set(PARTS):
        p.error(f"--only 에는 {', '.join(PARTS)} 만 적습니다: {a.only}")
    table, data, folder = stats(), read_json(a.design), os.path.dirname(os.path.realpath(a.design))
    if a.fit:
        Design(data, table, folder=folder)
        data = fit(data, table, a.boss, parts)
        with open(a.fit, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    show(data, table, folder)


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
