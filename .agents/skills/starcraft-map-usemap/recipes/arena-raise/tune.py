"""설계의 상대, 갈래, 보스의 세기를 맞춰 준다.

    python3 tune.py 설계.json                               표만 본다
    python3 tune.py 설계.json --fit 새설계.json               상대 → 갈래 → 보스 → 인원 보정 차례로 모두 맞춘다
    python3 tune.py 설계.json --fit 새설계.json --only boss,scale    상대와 갈래는 그대로 두고 보스와 인원 보정만 맞춘다. 손으로 고친 뒤에 쓴다
    python3 tune.py 설계.json --fit 새설계.json --curve .9,.6,.3,.5   싸움을 이기고 남길 체력. 처음부터 끝까지를 고르게 나눈 점들이다

적힌 생김새(빠른가, 작은가, 방어가 높은가, 값)는 두고 체력과 피해의 크기만 바꾼다. armor, count, gap, 값, 돈은 안 건드린다. foes 와 classes 는 가운데 인원(party)으로 잰다.
  foes     첫 병사로 첫 상대를 버티고, 그 뒤로는 그때쯤의 병사가 이기되 남는 체력이 --curve 를 따르게. 상대의 left 를 적으면 그 상대만 그만큼 남긴다.
           fixed 를 true 로 적은 상대는 안 건드린다. 갈래가 둘 이상이면 갈래에 따라 쉬운 쪽이 뒤바뀌는 짝도 만든다
  classes  한 갈래로만 키웠을 때의 성적이 서로 비슷하게. 단계마다 같은 배수로 바꾼다
  boss     혼자 잘 키웠을 때 difficulty 의 띠 가운데만큼 이기게(--win 으로 바꾼다). 보스가 없으면 뒤쪽 상대를 그렇게 맞춘다
  scale    둘, 가운데 인원(party), 가득 찬 인원도 그만큼 이기게, 사람이 늘 때 나오는 수(rules.scale)를 맞춘다. 체력과 피해는 안 건드린다
맞춘 뒤에도 recipe.py 의 검사는 따로 통과해야 한다.
"""
import argparse
import copy
import itertools
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap                                                # noqa: E402
import quality                                              # noqa: E402
import recipe                                               # noqa: E402
from balance import PREP_SECONDS, Balance                                 # noqa: E402
from design import ENDLESS, LEVELS, Design, RecipeError, read_json   # noqa: E402

CURVE = {"쉬움": (.85, .6), "보통": (.75, .4), "어려움": (.65, .3), "아주 어려움": (.55, .22)}      # --curve 를 안 적으면 첫 상대와 마지막 상대에게 남길 체력
BOSS_HEALTH, BOSS_TIME = .4, .45     # 어림할 때 보스에게 이기고 남길 체력, 시계의 얼마쯤에 잡게 할지


SLACK = .88                  # 보스 시계의 이만큼 안에 잡아야 이긴 것으로 친다
PARTS = ("foes", "classes", "boss", "scale")
KEEP = .8                    # 번 돈 가운데 죽은 병사로 잃지 않고 남는 몫(가정)


def budget(b, n, repeats=0):
    """적힌 차례로 n 개를 이겼을 때까지 한 사람이 번 돈. repeats 는 뒤에서부터 다시 싸운 수(상대 수를 넘으면 맨 뒤의 셋을 돌아가며)."""
    d, share = b.d, b.party
    gold = lambda k, turn: .9 * sum(times * c * kind.gold for _at, _gap, times, c, kind in b.waves[k]) * b.gold[k][turn] / share
    return sum(gold(k, 0) + d.foes[k]["bonus"] for k in range(n)) + sum(gold(n - 1 - i % min(3, n), 1) for i in range(repeats if n else 0)) + (d.rules.get("boss_bonus", 0) if n >= d.needs() else 0)


def farms(d):
    """보스 앞에 서기까지 다시 싸울 만한 수. 막지 않았으면 바란 길이(minutes)에서 남는 시간만큼이다."""
    if d.tries() is not None:
        return d.rules["repeats"] if d.rules["repeats"] is not None else d.rules["repeat_each"] * len(d.foes)
    one = statistics.mean(d.clock(n) for n in range(len(d.foes))) * scmap.GAME_TIME_UNIT + PREP_SECONDS
    return max(0, round(statistics.mean(d.rules["minutes"]) * 60 / one) - len(d.foes))


def ready_armies(b, n, repeats=0):
    """그만큼 벌었을 때 가질 만한 병사들. 첫 줄은 모든 갈래를 섞은 것이고 그다음은 한 갈래씩이다."""
    money, k = b.d.rules["start_minerals"] + budget(b, n, repeats) * KEEP, range(len(b.line))
    return [b.spend([b.base] * b.d.rules["start_soldiers"], money, b.goals(n), build)[0] for build in dict.fromkeys([tuple(k), *((c,) for c in k)])]


def level(b, armies, n, tries=3):
    """잘 맞는 쪽 절반의 평균(처음 두 상대는 모두의 평균): (남는 체력, 걸린 시간). 한 가지 병사에 맞추면 돈을 어디에 쓰느냐에 따라 값이 널뛴다."""
    runs = sorted((result(b, b.team(a), n, tries)[:2] for a in armies), key=lambda r: (-r[0], r[1]))[:len(armies) if n < 2 else (len(armies) + 1) // 2]
    return statistics.mean(r[0] for r in runs), statistics.mean(r[1] for r in runs)


def first_try(b):
    """시작할 때 살 수 있는 만큼 첫 병사만 사서 첫 상대와 싸웠을 때 남는 체력."""
    r = b.d.rules
    army = [b.base] * max(1, min(r["cap"], r["start_soldiers"] + r["start_minerals"] // b.d.soldier["price"]))
    runs = [b.fight(b.team(army), 0, s) for s in range(4)]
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


def fit(data, table, win=None, parts=PARTS, curve=None, path=None):
    """parts 에 든 것만 맞춘다: 상대, 갈래, 보스. 적힌 생김새는 두고 크기만 바꾼다."""
    data = copy.deepcopy(data)
    new = lambda heads=None: Balance(Design(data, table, folder=HERE), path, heads)
    d, k, bosses, tried = Design(data, table, folder=HERE), range(len(data["classes"])), data["bosses"], set()
    total, party, again, clock = len(data["foes"]), d.rules["party"], farms(d), (d.rules["boss_time"] or ENDLESS) * scmap.GAME_TIME_UNIT
    win, curve = win or statistics.mean(LEVELS[d.rules["difficulty"]]), curve or CURVE[d.rules["difficulty"]]

    def rows_of(n):
        """n 번째 상대에서 처음 나오는 유닛 줄. 앞의 상대나 보스에도 나오는 유닛은 능력치가 하나뿐이라 뺀다."""
        names = lambda m: [w.get("who", data["foes"][m]["name"]) for w in data["foes"][m].get("waves", [data["foes"][m]])]
        old, all_ = {x for m in range(n) for x in names(m)} | {b["name"] for b in bosses}, [*data["foes"], *data.get("minions", [])]
        return [r for r in all_ if r["name"] in set(names(n)) - old and "unit" in r]

    def scaler(rows, floor=False):
        shape = [(r, r["hp"], r["damage"]) for r in rows]

        def change(s):
            for r, hp, damage in shape:          # 첫 병사에게도 두 방은 걸리게 한다
                low = round(1.3 * max(1, data["soldier"]["damage"] - r["armor"])) if floor else 1
                r["hp"], r["damage"] = min(80000, max(low, round(hp * s))), max(1, round(damage * s ** .6))
        return change

    def fit_foes():
        for n, f in enumerate(data["foes"]):
            rows = rows_of(n)
            if f.get("fixed") or not rows:
                print(f"{f['name']}: " + ("fixed 라 그대로 둡니다" if f.get("fixed") else "새로 나오는 유닛이 없어 능력치를 못 맞춥니다. count 와 gap 으로 고치세요"))
                continue
            at = n / max(1, total - 1) * (len(curve) - 1)
            i = min(int(at), len(curve) - 2) if len(curve) > 1 else 0
            want = f.get("left") or (curve[i] + (curve[i + 1] - curve[i]) * (at - i) if len(curve) > 1 else curve[0])

            def fine():
                b = new()
                if n == 0 and first_try(b) < min(.6, want):       # 첫 상대는 갈래를 안 고르고 첫 병사만 산 사람도 버텨야 한다
                    return False
                return level(b, ready_armies(b, n), n)[0] >= want
            search(scaler(rows, True), fine, .05, 12, 9)

    def fit_order():
        """갈래마다 쉽고 어려움이 벌어진 짝을 골라, 어려운 쪽을 조금 낮춰 어느 갈래에게는 앞이, 다른 갈래에게는 뒤가 쉽게 만든다."""
        for _ in range(3):
            pairs = quality.order_pairs(new())[1]
            if sum(turn > quality.TURN + .02 for turn, *_r in pairs) >= quality.TWISTS:
                return
            free = lambda n: not data["foes"][n].get("fixed") and "left" not in data["foes"][n] and rows_of(n)
            some = [(max(g) - min(g), i, j, g) for turn, i, j, g in pairs if turn <= quality.TURN + .02 and (i, j) not in tried and free(j if sum(g) > 0 else i)]
            if not some:
                return
            _spread, i, j, gaps = max(some)
            tried.add((i, j))
            change, best = scaler(rows_of(j if sum(gaps) > 0 else i)), (0, 1.0)          # 대체로 더 어려운 쪽
            for s in (1.0, .9, .8, .7, .6, .5):
                change(s)
                best = max(best, (next(t for t, a, z, _g in quality.order_pairs(new())[1] if (a, z) == (i, j)), s))
            change(best[1] if best[0] > quality.TURN else 1.0)

    def set_boss(shape, tough, fierce):
        for b, (hp, shield, dmg) in zip(bosses, shape):
            b["hp"], b["damage"] = min(80000, max(100, int(round(hp * tough, -2)))), min(5000, max(5, round(dmg * fierce)))
            if shield:
                b["shields"] = min(20000, int(round(shield * tough, -2)))

    def rough_boss():
        """혼자 다 키운 군대로 싸울 때 정해진 시간의 절반쯤에 잡히는 체력과 피해를 어림한다."""
        shape = [(b["hp"], b.get("shields", 0), b["damage"]) for b in bosses]
        armies, seconds, fierce = ready_armies(new(1), total, again), clock, 1.0
        for _ in range(3):
            tough = search(lambda s: set_boss(shape, s, .02), lambda: level(new(1), armies, total)[1] <= seconds * BOSS_TIME, .02, 12)
            fierce = search(lambda s: set_boss(shape, tough, s), lambda: level(new(1), armies, total)[0] >= BOSS_HEALTH, .02, 6)
        return [(b["hp"], b.get("shields", 0), b["damage"]) for b in bosses]

    def fit_classes():
        """한 갈래로만 끝까지 갔을 때의 성적을 가운데 갈래에 맞춘다. 단계마다 체력과 피해를 같은 배수로 바꾼다."""
        def grade(c):
            b, points = new(), []
            for s in range(5):
                g = b.play(None, (c,), seed=900 + s)
                points.append(g["cleared"] / total + (g["won"] + g["boss"]["health"] - g["boss"]["rest"] if g["boss"] else g["won"] - 1))
            return statistics.mean(points)
        if len(k) < 2:
            return
        middle = statistics.median(grade(c) for c in k)
        for c in k:
            rows = [*data["classes"][c]["tiers"], *(d.fuses(data["classes"][c]))]
            shape = [(r["hp"], r["damage"]) for r in rows]

            def change(s):
                for r, (hp, damage) in zip(rows, shape):
                    r["hp"], r["damage"] = min(60000, max(1, round(hp * s))), max(1, round(damage * s ** .5))
            if grade(c) < middle - .15:
                climb(change, lambda: -grade(c), -(middle + .05), 1.0, 2.5)      # 가운데를 넘지 않는 만큼만 올린다
            elif grade(c) > middle + .25:
                climb(change, lambda: grade(c) <= middle + .1, .5, .5, 1.0)

    def finish(change, heads=None, builds=None, top=99.0):
        """처음부터 끝까지 놀려서 이기는 비율을 win 에 맞춘다. 넘으면 올리고 모자라면 내리며, 방향이 바뀔 때마다 폭을 반으로 줄인다."""
        tough, step, before, tried = 1.0, .35, 0, {}
        for _ in range(9):
            change(tough)
            scout, _order, best, good = quality.best_way(new(heads), builds)       # recipe.py 가 재는 것과 같은 판으로 잰다
            more = [new(heads).play(None, best, seed=700 + s) for s in range(40)] if heads in (1, 2) else []      # 적은 인원은 금방 돌므로 더 놀아 본다
            tried[tough] = rate = quality.rate(good + scout[best] + more)
            if abs(rate - win) <= .08:
                break
            way = 1 if rate > win else -1
            step *= .5 if before == -way else 1
            before, tough = way, min(top, tough * (1 + step) ** way)
            if tough in tried:
                break
        keep = min(tried, key=lambda t: abs(tried[t] - win))
        change(keep)
        print(f"{heads or party}명이 잘 키웠을 때 이기는 비율: 바란 것 {win * 100:.0f}%, 맞춘 것 {tried[keep] * 100:.0f}%", flush=True)
        return keep

    def fit_scale():
        """둘, 가운데 인원, 가득 찬 인원에서 이기는 비율이 혼자일 때와 같아지게, 사람이 늘 때 나오는 수를 맞춘다.
        보스가 있으면 함께 나오는 부하(guards)를, 없으면 상대(foes)를 바꾼다. 사이의 인원은 고르게 잇는다."""
        if data["rules"].get("scale") is False or not (data.get("boss_waves") or not bosses):
            print("사람이 늘 때 나오는 수는 그대로 둡니다" + ("" if data["rules"].get("scale") is False else ". boss_waves 에 부하를 적으면 그 수로 맞춥니다"))
            return
        kind, full = "guards" if bosses else "foes", len(d.seats)
        scale = data["rules"].setdefault("scale", {})
        base = [d.scaled(kind, h) for h in d.seats]
        points = {1: base[0]}
        for h in sorted({min(2, full), party, full} - {1}):
            def change(t):
                points[h] = max(points[1], round(base[h - 1] * t))
                known = sorted(points)
                line = []
                for k in d.seats:                # 아는 인원 사이는 곧게 잇고, 그 너머는 같은 기울기로 늘린다
                    a, z = next(((a, z) for a, z in zip(known, known[1:]) if a <= k <= z), (known[-2], known[-1]))
                    line.append(max(points[1], round(points[a] + (points[z] - points[a]) * (k - a) / (z - a))))
                scale[kind] = [max(line[:k + 1]) for k in range(len(line))]
            finish(change, h, None if h <= party else quality.best_way(new(party))[1][:3])       # recipe.py 가 고르는 갈래와 같게, 앞 인원을 맞춘 뒤에 고른다

    # 갈래 조합마다 실제로 놀려서 보스 앞에 선 군대를 모으고, 그 군대로 보스를 이기는 비율을 맞춘다
    def fit_boss():
        builds = [(c,) for c in k] + list(itertools.combinations(k, 2))
        if not bosses:                           # 보스가 없으면 뒤쪽 절반의 상대를 함께 올리고 내린다
            late = [r for n in range(total // 2, total) if not data["foes"][n].get("fixed") for r in rows_of(n)]
            finish(scaler(late), 1)
            return
        shape, tough, fierce = rough_boss(), 1.0, 1.0
        b = new(1)
        teams = {x: [g["armies"] for g in (b.play(None, x, seed=500 + s) for s in range(6)) if g["boss"]] for x in builds}
        limit = clock * SLACK                    # 시계가 다 되어 겨우 이기는 것은 이긴 것으로 치지 않는다

        def share(groups, fights=2):
            b = new(1)
            runs = [r["won"] and r["time"] < limit for r in (b.fight(a, total, s) for group in groups for a in group for s in range(fights))]
            return sum(runs) / max(1, len(runs))
        best = sorted(teams, key=lambda x: -share([teams[x]], 3))[:3]
        s = climb(lambda s: set_boss(shape, tough * s, fierce * s ** .5), lambda: share([teams[x] for x in best]), win, .4, 2.5)
        finish(lambda t: set_boss(shape, s * t, s ** .5 * t ** .5), 1)
        if max(b["hp"] for b in bosses) >= 80000:
            print("보스의 체력이 한도에 닿았습니다. 쉬우면 병사의 damage 를 모두 낮추거나 보스의 armor 를 올리세요.")

    if "foes" in parts:
        fit_foes()
    if "classes" in parts:
        if bosses and "boss" in parts:
            rough_boss()
        fit_classes()
        if "foes" in parts and len(k) > 1:       # 병사가 달라졌으니 상대도 다시 맞춘다
            fit_foes()
    if "foes" in parts and len(k) > 1:
        fit_order()
    if "boss" in parts:
        fit_boss()
    if "scale" in parts:
        fit_scale()
    return data


def show(data, table, folder, path=None):
    d = Design(data, table, folder=folder)
    b = Balance(d, path)
    print("같은 돈으로 섞어 키웠을 때와 한 갈래로만 키웠을 때, 싸운 뒤 남는 체력(%)\n" + f"{'상대':<14}{'hp':>6}{'피해':>5}  {'그때쯤의 병사':<34}{'남는 체력':>6}  " + "  ".join(c["name"] for c in d.classes))
    for n in range(b.last + bool(b.bosses)):
        armies = ready_armies(b, n, farms(d) if n == b.last else 0)
        cells = [result(b, b.team(one), n, 3)[0] for one in armies[1:]]
        names = {}
        for k in armies[0]:
            names[k.name] = names.get(k.name, 0) + 1
        name, hp, dmg = ("보스", sum(x.hp for x in b.bosses), max(x.damage for x in b.bosses)) if n == b.last else (d.foes[n]["name"], b.lead[n].hp, b.lead[n].damage)
        print(f"{name:<14}{hp:>6}{dmg:>5}  {', '.join(f'{k} {v}' for k, v in names.items()):<34}{result(b, b.team(armies[0]), n)[0] * 100:>6.0f}  " + "  ".join(f"{c * 100:>4.0f}" for c in cells))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("design", help="설계 JSON")
    p.add_argument("--fit", metavar="새설계.json", help="맞춘 설계를 적을 곳. 없으면 표만 본다")
    p.add_argument("--only", metavar="foes,classes,boss,scale", default=",".join(PARTS), help="이것만 맞춘다. 손으로 고친 뒤에는 보통 --only boss,scale")
    p.add_argument("--win", type=float, help="잘 키운 사람이 이기는 비율(안 적으면 difficulty 의 띠 가운데)")
    p.add_argument("--curve", type=lambda v: [float(x) for x in v.split(",")], help="상대마다 이기고 남길 체력의 흐름(안 적으면 difficulty 에 따른다)")
    a = p.parse_args()
    parts = a.only.split(",")
    if set(parts) - set(PARTS):
        p.error(f"--only 에는 {', '.join(PARTS)} 만 적습니다: {a.only}")
    table, data, folder = recipe.unit_table(), read_json(a.design), os.path.dirname(os.path.realpath(a.design))
    path = recipe.path_of(Design(data, table, folder=folder))
    if a.fit:
        data = fit(data, table, a.win, parts, a.curve, path)
        with open(a.fit, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    show(data, table, folder, path)


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
