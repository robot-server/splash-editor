"""최소 품질 검사. 설계로 만든 땅과 싸움을 재서 어긋난 점과 고칠 방향을 돌려준다. 기준의 근거는 NOTES.md 에 있다."""
import collections
import glob
import itertools
import math
import os
import re
import statistics

import scmap
from balance import Balance
from design import FLAG, HERE, LEVELS, ORE, Design, RecipeError, plain

ALONE = .15                          # 혼자는 여럿보다 이만큼 더 어려워도 된다. 이보다 더 쉬우면 안 된다
SCOUT, GAMES = 6, 20                 # 갈래 조합마다 놀아 보는 판, 가장 나은 조합으로 다시 재는 판
CEILING = {"blind": .15, "bare": .05}      # 이렇게 아무 생각 없이 놀아서 이 비율을 넘어 이기면 안 된다("쉬움" 은 빼고)
WAYS = {"blind": "상대를 아무나 골라도", "bare": "첫 병사만 사 모아도", "never": "한 번도 합치지 않아도"}
FARM = .25                           # 쉬운 절반과 그 재도전으로 번 돈만으로 보스를 이기는 비율의 천장
TWISTS, TURN = 2, .05                # 갈래에 따라 어느 쪽이 쉬운지 뒤바뀌는 상대 짝의 수, 뒤바뀌었다고 볼 차이
BOSS_SECONDS = 30                    # 보스 싸움이 이보다 빨리 끝나면 싱겁다(실제 초)
EMPTY = 1800                         # 투기장이 이보다 넓으면 휑하다고 알린다(칸)
CROWD = 900                          # 한꺼번에 살아 있는 상대의 수
PATH = (6, 90)                       # 문에서 병사들이 서는 곳까지(타일)
SAME, KINDS = 60, 4                  # 한 가지 지형이 이 비율(%)을 넘거나 지형 종류가 이보다 적으면 밋밋하다고 알린다
ALIKE = {"자리": .7, "유닛": .7, "글": .25}      # 예시나 앞서 만든 설계와 이보다 많이 겹치면 거절한다


# --- 예시와 닮았는지 ---

def alike(a, b):
    """두 설계가 겹치는 비율. 자리는 뒤집고 돌린 것까지 견준다."""
    def spots(d):
        rows = [(name.rstrip("0123456789"), (x0 + x1) / 2 / 32 / d.width, (y0 + y1) / 2 / 32 / d.height) for name, (x0, y0, x1, y1) in d.locations().items()
                if re.match(r"(up|foe|gate|recruit|heal$|fuse|boss$|arena|pickroom|yard)", name) and "talk" not in name]
        return rows
    def turned(rows):
        for _ in range(4):
            rows = [(k, 1 - y, x) for k, x, y in rows]
            yield rows
            yield [(k, 1 - x, y) for k, x, y in rows]
    def near(mine, theirs):
        return sum(any(k == j and abs(x - u) < .06 and abs(y - v) < .06 for j, u, v in theirs) for k, x, y in mine) / len(mine)
    def share(mine, theirs):
        left, hit = list(theirs), 0
        for x in mine:
            if x in left:
                left.remove(x)
                hit += 1
        return hit / max(1, len(mine))
    units = lambda d: [("나", r["unit"]) for r in d.ours()] + [("적", r["unit"]) for r in d.theirs()]
    def words(d):
        rows = [v for k, v in d.texts.items() for v in (v if isinstance(v, list) else [v])] + [r["tip"] for r in [*d.foes, *d.classes]]
        return [w for w in (re.sub(r"\\\\x..|\W|\d", "", plain(t)) for t in rows) if len(w) > 5]
    return {"자리": max(near(spots(a), t) for t in turned(spots(b))), "유닛": share(units(a), units(b)), "글": share(words(a), words(b))}


def copied(d, against=()):
    """예시나 앞서 만든 설계를 베낀 곳."""
    if "similar" in d.bend:
        return []
    bad = []
    for path in [*sorted(glob.glob(os.path.join(HERE, "examples", "*", "design.json"))), *against]:
        if os.path.realpath(path) == d.source:
            continue
        hit = {k: v for k, v in alike(d, Design(path, d.stats)).items() if v > ALIKE[k]}
        if hit:
            bad.append(f"{os.path.basename(os.path.dirname(os.path.realpath(path)))} 설계와 너무 비슷합니다: " + ", ".join(f"{k} {v:.0%}(기준 {ALIKE[k]:.0%})" for k, v in hit.items())
                       + ". 이 컨셉에 맞게 새로 짜세요. 사용자가 비슷하게 해 달라고 했으면 그 말을 bend.similar 에 적으세요.")
    return bad


# --- 싸움 ---

def look_at_pairs(b):
    """합치는 고민: 합치면 보스에게 강해지고, 떼로 오는 상대에게는 둘이 나을 때도 있어야 한다. 취향이라 알려 주기만 한다."""
    said, rows, last = [], [], b.last
    def score(army, n):
        runs = [b.fight(b.team(army), n, s) for s in range(3)]
        if n == last:
            return statistics.mean(r["won"] + r["health"] - r["rest"] for r in runs)
        return statistics.mean(r["health"] * r["share"] for r in runs)
    for c, line, fused in zip(b.d.classes, b.line, b.fused):
        if not fused:
            continue
        two, one = [line[-1]] * 6, [fused] * 3
        goal = last if b.bosses else last - 1
        at_boss = score(one, goal) - score(two, goal)
        # 끝 단계 둘과 합친 하나, 넷과 둘을 견주어 둘이 나은 만큼(가장 크게 벌어진 쪽)
        lead = {n: max(score(two[:2 * k], n) - score(one[:k], n) for k in (1, 2)) for n in range(last // 2, last)}
        split = [n for n, v in lead.items() if v > .02]
        near = max(lead, key=lead.get)
        rows.append((c["name"], at_boss, [b.d.foes[n]["name"] for n in split]))
        if at_boss <= .03 and not split or at_boss <= -.03:
            said.append(f"갈래 '{c['name']}': 합쳐도 마지막 싸움에서 나아지지 않습니다({at_boss * 100:+.0f}). 합칠 까닭이 있게 하려면 fuse 의 능력치나 보스의 방어(armor)를 올리세요.")
        elif not split:
            said.append(f"갈래 '{c['name']}': 합치는 것이 언제나 낫습니다. 고민이 되게 하려면 둘이 나은 상대를 뒤쪽에 하나 두세요. 가장 가까운 것이 {b.d.foes[near]['name']}(둘이 {lead[near] * 100:+.0f})입니다.")
    return said, rows


def look_at_classes(b):
    """갈래마다 쓸모: 같은 값의 병사로 견주어 어느 상대에게든 가장 낫거나 거의 비슷한 데가 있는지."""
    best, last, closest = collections.defaultdict(list), b.last, {}
    if len(b.line) < 2:
        return [], best
    for n in range(1, last + bool(b.bosses)):
        rows, name = [], b.d.foes[n]["name"] if n < last else "보스"
        for line, fused in zip(b.line, b.fused):
            army = [line[0]] * 4 if n < last // 2 else [line[-1]] * 3 if n < last else [fused or line[-1]] * 3
            runs = [b.fight(b.team(army), n, s) for s in range(2)]
            rows.append(statistics.mean(r["health"] * r["share"] + (r["won"] - r["rest"] if n == last else 0) for r in runs))
        for c, v in enumerate(rows):
            if v >= max(rows) - .05:
                best[c].append(name)
            closest[c] = min(closest.get(c, (9, "")), (max(rows) - v, name))
    said = [f"갈래 '{c['name']}': 가장 나은 상대가 없습니다. 제일 가까운 것이 {closest[i][1]}인데 {closest[i][0] * 100:.0f} 뒤집니다. 튼튼하기만 하고 못 잡으면 damage 를, 잡지만 죽으면 hp 를 올리세요."
            for i, c in enumerate(b.d.classes) if not best[i]]
    return said, best


def look_at_farm(b):
    """되풀이 횟수를 막은 맵에서, 쉬운 상대만 되풀이해서 끝까지 갈 수 있는가: 쉬운 절반을 이기고 재도전까지 모두 거기에 써서 번 돈을 하나도 안 잃고 다 써도 보스를 못 이겨야 한다."""
    d, half = b.d, b.last // 2
    if d.tries() is None:                        # 원본처럼 막지 않았다. 쉬운 상대로만 버는 것도 한 방법이고, 시간이 그 값이다
        return [], None, 0
    share = b.party
    earn = lambda n, turn: sum(times * c * k.gold for _at, _gap, times, c, k in b.waves[n]) * b.gold[n][turn - 1] / share + (d.foes[n]["bonus"] if turn == 1 else 0)
    def total(some):
        more = sorted((earn(n, t) for n in some for t in range(2, d.turns() + 1)), reverse=True)[:d.rules["repeats"]]
        return d.rules["start_minerals"] + sum(earn(n, 1) for n in some) + sum(more)
    money, whole = total(range(half)), total(range(b.last)) + d.rules.get("boss_bonus", 0)
    if not b.bosses:
        return [], money / whole, 0
    wins = [b.fight(b.team(b.spend([b.base] * d.rules["start_soldiers"], money, b.goals(b.last), (c,))[0]), b.last, s)["won"] for c in range(len(b.line)) for s in range(3)]
    rate = sum(wins) / len(wins)
    bad = [] if rate <= FARM else [f"쉬운 절반과 재도전으로 번 돈만으로도 보스를 {rate * 100:.0f}% 이깁니다. rules.repeats 를 줄이거나 앞쪽 상대의 reward, bonus 를 내리고 보스를 세게 하세요. 사용자가 바란 것이면 bend.mindless 에 적으세요."]
    return bad, money / whole, rate


def order_pairs(b):
    """갈래마다 상대가 얼마나 쉬운가. 첫 상대를 빼고, 앞쪽 상대끼리(1단계 넷으로)와 뒤쪽 상대끼리(끝 단계 셋으로) 견준다.
    돌려주는 것은 (갈래마다의 점수 줄, [(뒤바뀐 정도, 앞 상대, 뒤 상대, 갈래마다의 차이)])."""
    last, half = b.last, b.last // 2
    rows = [[statistics.mean(r["health"] * r["share"] for r in (b.fight(b.team([line[0]] * 4 if n < half else [line[-1]] * 3), n, s) for s in range(3)))
             for n in range(1, last)] for line in b.line]
    pairs = []
    for i, j in itertools.combinations(range(1, last), 2):
        if (i < half) == (j < half):
            gaps = [row[i - 1] - row[j - 1] for row in rows]
            pairs.append((min(max(gaps), -min(gaps)), i, j, gaps))       # 두 쪽으로 다 이만큼 벌어진다
    return rows, pairs


def look_at_order(b):
    """누구를 고르나: 어느 상대가 쉬운지가 갈래마다 뒤바뀌는 짝을 센다. 갈래가 하나면 볼 것이 없다."""
    if len(b.line) < 2:
        return [], [], []
    names, (rows, pairs) = [f["name"] for f in b.d.foes], order_pairs(b)
    twists = [f"{names[i]}/{names[j]}" for turn, i, j, _g in pairs if turn > TURN]
    table = ["  갈래마다 상대가 얼마나 쉬운가(남는 체력 × 잡은 비율, %): " + ", ".join(names[1:])]
    table += [f"    {c['name']}: " + " ".join(f"{v * 100:.0f}" for v in row) for c, row in zip(b.d.classes, rows)]
    if len(twists) >= TWISTS or not pairs:
        return [], twists, table
    hint = []
    for _t, i, j, gaps in sorted((p for p in pairs if p[0] <= TURN), reverse=True)[:2]:
        a, z = gaps.index(max(gaps)), gaps.index(min(gaps))
        hint.append(f"{names[i]}/{names[j]}: {b.d.classes[a]['name']}에게는 앞이 {gaps[a] * 100:+.0f}, {b.d.classes[z]['name']}에게는 {gaps[z] * 100:+.0f}")
    return [f"어느 갈래로 키워도 상대의 쉽고 어려운 순서가 거의 같습니다(뒤바뀌는 짝 {len(twists)}개). 고르는 재미를 키우려면 크기와 마릿수를 더 벌리세요. 가장 가까운 짝: {'; '.join(hint)}."], twists, table


def best_way(b, builds=None):
    """갈래를 하나나 둘씩 섞어 놀려 보고 가장 나은 조합을 찾는다. (조합 → 놀아 본 판, 나은 차례, 가장 나은 조합, 그 조합으로 다시 놀아 본 판).
    builds 를 주면 그 조합만 본다. 고르는 판과 재는 판을 나눈다. 같은 판으로 재면 운 좋은 것을 고른다. tune.py 도 이것으로 맞춘다."""
    k = range(len(b.line))
    builds = builds or [(c,) for c in k] + list(itertools.combinations(k, 2))
    scout = {x: [b.play(None, x, seed=s) for s in range(SCOUT)] for x in builds}
    order = sorted(builds, key=lambda x: (-rate(scout[x]), -statistics.mean(g["cleared"] for g in scout[x])))
    for x in order[:3]:                          # 앞의 셋은 더 놀아 보고 고른다
        scout[x] += [b.play(None, x, seed=300 + s) for s in range(SCOUT)]
    best = max(order[:3], key=lambda x: rate(scout[x]))
    return scout, order, best, [b.play(None, best, seed=100 + s) for s in range(GAMES)]


def rate(played):
    return sum(g["won"] for g in played) / len(played)


def look_at_games(d, path=None, tell=print):
    """여러 방식으로 놀려 보고 어긋난 점을 돌려준다. 못 노는 것만 거절하고 취향은 d.notes 에 쌓는다."""
    b, bad, notes = Balance(d, path), [], d.notes
    r, easy = d.rules, d.rules["difficulty"] == "쉬움" or "mindless" in d.bend
    first = [b.base] * max(1, min(r["cap"], r["start_soldiers"] + r["start_minerals"] // max(1, d.soldier["price"])))
    open_ = [n for n in range(b.last) if sum(b.fight(b.team(first), n, s)["won"] for s in range(4)) >= 3]
    if not open_:
        bad.append(f"시작할 때 살 수 있는 첫 병사로는 {b.party}명이 어느 상대도 못 이깁니다. 첫 상대의 damage 나 count 를 줄이거나 soldier 의 hp 를 올리세요.")
    tell(f"  첫 병사 {len(first)}명씩으로 이길 수 있는 상대: {', '.join(d.foes[n]['name'] for n in open_) or '없음'}")
    said, rows = look_at_pairs(b)
    notes += said
    for name, gain, split in rows:
        tell(f"  합치기 {name}: 마지막 싸움에서 {gain:+.2f}, 둘이 나은 상대 {', '.join(split) or '없음'}")
    said, best = look_at_classes(b)
    notes += said
    for i, c in enumerate(d.classes if len(d.classes) > 1 else []):
        tell(f"  갈래 {c['name']} 이 잘 듣는 상대: {', '.join(best[i]) or '없음'}")
    more, part, farmed = look_at_farm(b)
    (notes if easy else bad).extend(more)
    if part is None:
        fast = [sum(times * c * k.gold for _at, _gap, times, c, k in b.waves[n]) * b.gold[n][-1] / b.party for n in range(b.last)]
        tell(f"  이긴 상대와 몇 번이고 다시 싸운다. 한 판에 한 사람이 버는 돈: {', '.join(f["name"] + f" {v:.0f}" for f, v in zip(d.foes, fast))}")
    else:
        tell(f"  쉬운 절반과 재도전으로 버는 돈은 전체의 {part * 100:.0f}%" + (f". 그 돈만으로 보스를 이기는 비율 {farmed * 100:.0f}%" if b.bosses else ""))
    said, twists, table = look_at_order(b)
    notes += said
    for line in table:
        tell(line)
    if len(d.classes) > 1:
        tell(f"  갈래에 따라 쉬운 쪽이 바뀌는 상대: {', '.join(twists) or '없음'}")
    k = range(len(d.classes))
    called = lambda build: " + ".join(d.classes[c]["name"] for c in build)
    low, high = LEVELS[r["difficulty"]]
    scout, order, best, good = best_way(b)
    for build in order:
        tell(f"  {b.party}명, {called(build):<16} {len(scout[build])}판 중 {sum(g['won'] for g in scout[build])}승, 이긴 상대 {statistics.mean(g['cleared'] for g in scout[build]):.1f}")
    idle = [d.classes[c]["name"] for c in k if len(d.classes) > 1 and not any(c in x and rate(scout[x]) >= low / 2 for x in scout)]
    if len(scout) > 1 and sum(rate(p) >= low / 2 for p in scout.values()) < 2:
        notes.append("이길 만한 갈래 조합이 하나뿐입니다. 정답 하나짜리 맵이 되지 않게 다른 갈래를 올리거나 보스를 섞으세요.")
    if idle:
        notes.append(f"어떻게 섞어도 이기기 어려운 갈래가 있습니다: {', '.join(idle)}. 능력치를 올리거나 이 갈래가 잘 듣는 상대나 보스를 넣으세요.")
    some = order[:3]
    ways = {"good": (best, "good", "good"), **({"never": (best, "never", "good")} if d.fusing() else {}), "low": (best, "good", "low"), "blind": (best, "good", "blind"), "bare": ((), "good", "good")}
    for way, how in ways.items():
        m = GAMES if way == "good" else 8
        turns = [(x, *how[1:]) for x in some] if way == "never" else [how]
        played = list(good) if way == "good" else [b.play(None, *turns[s % len(turns)], seed=100 + s) for s in range(m)]
        edge = min(abs(rate(played) - low), abs(rate(played) - high)) if way == "good" else 0 if rate(played) > CEILING.get(way, 9) else 1
        if edge < .1:                            # 기준 가까이면 판을 늘려 운을 줄인다
            m = 2 * GAMES if way == "good" else GAMES
            played += [b.play(None, *turns[s % len(turns)], seed=100 + s) for s in range(len(played), m)]
        done, won = [g for g in played if g["won"]], rate(played)
        tell(f"  {b.party}명 {way:<6} {m}판 중 {len(done)}승, 이긴 상대 {statistics.mean(g['cleared'] for g in played):.1f}, {statistics.mean(g['minutes'] for g in played):.0f}분"
             + (f", 보스 {statistics.mean(g['boss_time'] for g in done):.0f}초" if done and b.bosses else ""))
        if way != "good":
            if won > CEILING.get(way, 9):
                (notes if easy else bad).append(f"{WAYS[way]} {m}판 중 {len(done)}판을 이깁니다. 뒤쪽 상대와 보스를 세게 하세요. 사용자가 바란 것이면 bend.mindless 에 적으세요.")
            elif way == "never" and won > high * .8:
                notes.append(f"{WAYS[way]} {m}판 중 {len(done)}판을 이깁니다. 합칠 까닭이 있게 하려면 보스의 armor 를 올리세요.")
            continue
        if not done:
            bad.append(f"{b.party}명이 가장 나은 갈래({called(best)})로 잘 키워도 {m}판 모두 집니다. tune.py --fit 새설계.json --only boss,scale 로 다시 맞추거나 상대를 약하게 하세요.")
        elif not low <= won <= high:
            bad.append(f"난이도를 '{r['difficulty']}'으로 적었는데 {b.party}명이 잘 키우면 {m}판 중 {len(done)}판을 이깁니다({low * 100:.0f}~{high * 100:.0f}% 여야 합니다). "
                       + ("tune.py --fit 새설계.json --only boss,scale 로 보스와 인원 보정을 다시 맞추거나" if b.bosses else "tune.py 로 상대를 다시 맞추거나 needs 를 고치거나") + " difficulty 를 고치세요.")
        if any(g["log"] and max(row[4] for row in g["log"]) > CROWD for g in played):
            bad.append(f"상대가 한꺼번에 {CROWD}마리 넘게 쌓입니다. count 를 줄이고 hp 를 올리세요.")
        if done:
            long = statistics.mean(g["minutes"] for g in done)
            if not r["minutes"][0] * .8 <= long <= r["minutes"][1] * 1.2:
                bad.append(f"이긴 판이 {long:.0f}분입니다. rules.minutes 에 적은 {r['minutes'][0]}~{r['minutes'][1]}분과 다릅니다. 상대 수, time, needs 를 고치거나 minutes 를 고치세요.")
            quick = statistics.mean(g["boss_time"] for g in done) - r["ready"] if b.bosses else 99
            if quick < BOSS_SECONDS and "quick" not in d.bend:
                bad.append(f"보스를 {quick:.0f}초 만에 잡습니다. 싱겁지 않게 보스의 hp 를 올리세요({BOSS_SECONDS}초 이상). 사용자가 바란 것이면 bend.quick 에 적으세요.")
    if d.tries() is None:                        # 얼마나 벌고 갈지는 사람이 정한다. 서두르거나 더 벌면 어떻게 되는지 보여 준다
        for name, times in (("절반만", .5), ("두 배로", 2)):
            some = [b.play(None, best, seed=500 + s, patience=times) for s in range(8)]
            tell(f"  {b.party}명이 {name} 벌고 가면 8판 중 {sum(g['won'] for g in some)}승, {statistics.mean(g['minutes'] for g in some):.0f}분")
    rates = {b.party: None}                      # 같은 난이도가 혼자, 둘, 가득 찬 인원에서도 맞는지 본다
    for h in dict.fromkeys((1, min(2, len(d.seats)), len(d.seats))):
        if h == b.party:
            continue
        _scout, _order, way, played = best_way(Balance(d, path, h), order[:3] if h > 2 else None)      # 적은 인원에게 좋은 갈래는 다를 수 있어 모두 본다
        if min(abs(rate(played) - low), abs(rate(played) - high)) < .1:
            played += [Balance(d, path, h).play(None, way, seed=150 + s) for s in range(GAMES)]
        won, most = rate(played), max((row[4] for g in played for row in g["log"]), default=0)
        rates[h] = won
        who = "혼자" if h == 1 else f"{h}명"
        tell(f"  {who} good   {len(played)}판 중 {sum(g['won'] for g in played)}승({called(way)}), 이긴 상대 {statistics.mean(g['cleared'] for g in played):.1f}, {statistics.mean(g['minutes'] for g in played):.0f}분, 한꺼번에 산 적 {most}")
        if not low - (ALONE if h == 1 else 0) <= won <= high:
            bad.append(f"난이도를 '{r['difficulty']}'으로 적었는데 {who}면 {won * 100:.0f}%를 이깁니다({low * 100:.0f}~{high * 100:.0f}% 여야 합니다). "
                       + "tune.py --fit 새설계.json --only " + ("scale 로 사람이 늘 때 나오는 수를" if h > 1 else "boss,scale 로 보스와 사람이 늘 때 나오는 수를") + " 다시 맞추세요.")
        if most > CROWD:
            bad.append(f"{who}이면 상대가 한꺼번에 {CROWD}마리 넘게 쌓입니다. count 나 rules.scale.foes 를 줄이세요.")
    rates[b.party] = rate(good)
    if b.party > 1 and rates.get(1) is not None and rates[1] > max(v for h, v in rates.items() if h > 1) + ALONE:
        bad.append("혼자 하는 것이 여럿이 하는 것보다 쉽습니다. tune.py --fit 새설계.json --only scale 로 사람이 늘 때 나오는 수를 줄이세요.")
    return list(dict.fromkeys(bad))


# --- 땅 ---

def flood(grid, start):
    """미니타일 격자에서 start 와 걸어서 이어지는 칸."""
    if not grid[start[1]][start[0]]:
        return set()
    seen, todo = {start}, [start]
    for x, y in todo:
        for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= near[0] < len(grid[0]) and 0 <= near[1] < len(grid) and grid[near[1]][near[0]] and near not in seen:
                seen.add(near)
                todo.append(near)
    return seen


def walk_lengths(grid, start):
    """start(타일)에서 타일마다의 걷는 거리."""
    h, w = len(grid) // 4, len(grid[0]) // 4
    clear = [[all(grid[y * 4 + b][x * 4 + a] for a in range(4) for b in range(4)) for x in range(w)] for y in range(h)]
    far, todo = {start: 0.0}, [start]
    for x, y in todo:
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            n = (x + a, y + b)
            if 0 <= n[0] < w and 0 <= n[1] < h and n not in far and clear[n[1]][n[0]] and clear[y][n[0]] and clear[n[1]][x]:
                far[n] = far[x, y] + math.hypot(a, b)
                todo.append(n)
    return far


def leak(grid, box, start, goal):
    """start(미니타일)에서 goal 의 땅으로 가는 가장 짧은 길이 상자를 벗어나는 타일. 어디를 막을지 알려 주려고 쓴다."""
    came, todo = {start: None}, [start]
    for x, y in todo:
        if (x, y) in goal:
            path = [(x, y)]
            while came[path[-1]]:
                path.append(came[path[-1]])
            x0, y0, x1, y1 = (v // 8 for v in box)
            out = [c for c in reversed(path) if not (x0 <= c[0] < x1 and y0 <= c[1] < y1)]
            x, y = out[len(out) // 2] if out else (x, y)
            return x // 4, y // 4
        for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= near[0] < len(grid[0]) and 0 <= near[1] < len(grid) and grid[near[1]][near[0]] and near not in came:
                came[near] = (x, y)
                todo.append(near)
    return None


def look_at_ground(cli, d, grid):
    """땅을 잰다. (어긋난 점, 문에서 병사들까지의 평균 거리, 알려 줄 것)."""
    bad, notes, p, boxes = [], [], d.places, d.locations()
    at = lambda x, y: flood(grid, (int(x * 4) + 1, int(y * 4) + 1))
    prep, picks, pit = at(*p["yard"][:2]), at(*p["pick"]), at(*p["ring"][:2])

    def share(area, name):
        x0, y0, x1, y1 = (v // 8 for v in boxes[name])
        return sum((x, y) in area for y in range(y0, y1) for x in range(x0, x1)) / ((x1 - x0) * (y1 - y0))
    joined, spot = False, lambda at: (int(at[0] * 4) + 1, int(at[1] * 4) + 1)
    for a, b, names, box, start, goal in ((prep, pit, "준비실과 투기장", "prep", p["yard"], "arena"), (prep, picks, "준비실과 상대 고르는 방", "prep", p["yard"], "pickroom"),
                                          (picks, pit, "상대 고르는 방과 투기장", "pickroom", p["pick"], "arena")):
        if a & b:
            joined = True
            x0, y0, x1, y1 = (v // 8 for v in boxes[goal])
            where_ = leak(grid, boxes[box], spot(start), {(x, y) for x, y in b if x0 <= x < x1 and y0 <= y < y1})
            bad.append(f"{names}이 걸어서 이어집니다(타일 {where_} 근처). 그 둘레를 절벽으로 막거나 사이를 더 띄우세요. 물이나 용암의 둘레에도 걸을 수 있는 땅이 생깁니다.")
    shops = ["yard", "fresh"] + [name for name, _talk, _at in d.stalls()] + (["fuse1", "fuse2"] if d.fusing() else [])
    boards = ["pick"] + (["boss"] if d.bosses else []) + [f"foe{i}" for i in range(1, len(d.foes) + 1)]
    field = ["ring"] + [f"stand{i}" for i in d.seats] + [f"gate{i}" for i in range(1, len(p["gates"]) + 1)] + [f"bossgate{i}" for i in range(1, len(d.bosses) + 1)]
    for area, names, room in ((prep, shops, "준비실"), (picks, boards, "상대 고르는 방"), (pit, field, "투기장")):
        for name in names:
            if share(area, name) < .85:
                bad.append(f"{room}의 {name} 자리에 걸어갈 수 없거나 좁습니다. 지형 파일에서 그 둘레를 걷는 땅으로 넓히세요.")
    for area, name, room in ((prep, "prep", "준비실"), (picks, "pickroom", "상대 고르는 방"), (pit, "arena", "투기장")):
        x0, y0, x1, y1 = (v // 8 for v in boxes[name])
        out = sum(not (x0 <= x < x1 and y0 <= y < y1) for x, y in area)
        if out > 40 and not joined:              # 방이 이어졌으면 그것부터 고친다. 상자는 그다음 문제다
            xs, ys = [x for x, _y in area], [y for _x, y in area]
            l, t, r, b = min(xs) // 4, min(ys) // 4, max(xs) // 4 + 1, max(ys) // 4 + 1
            bad.append(f"{room}의 걷는 땅이 places.{name} 상자 밖으로 {out // 16}타일 나갑니다. 그 위에 선 유닛은 트리거가 못 봅니다. 땅을 다 덮으려면 [{(l + r) / 2:g}, {(t + b) / 2:g}, {r - l}, {b - t}] 입니다.")
    far = walk_lengths(grid, (int(p["ring"][0]), int(p["ring"][1])))
    lengths = [far.get((int(g[0]), int(g[1]))) for g in [*p["gates"], *p.get("boss_gates", [])]]
    if any(v is None or not PATH[0] <= v <= PATH[1] for v in lengths):
        bad.append(f"문에서 병사들이 서는 곳(ring)까지의 길이 {PATH[0]}~{PATH[1]}타일이 아닙니다: {[v and round(v) for v in lengths]}")
    gates = [v for v in lengths[:len(p["gates"])] if v]
    if gates and max(gates) > 2.5 * min(gates):
        notes.append(f"문마다 거리가 너무 다릅니다: {[round(v) for v in gates]}. 먼 문의 상대가 뒤늦게 몰리지 않게 2.5배 안으로 맞추세요.")
    # 놓는 유닛이 설 자리
    tiles, cells = scmap.tileset_tiles(cli, d.map["tileset"]), cli.tiles(0, 0, d.width, d.height)
    skip = {d.ids[n] for n in ("Map Revealer", "Start Location", FLAG)}
    for unit, x, y, *_ in d.units():
        s = d.stats[str(unit)]
        if unit in skip or s["flyer"]:
            continue
        l, t, r, b = (24, 16, 24, 16) if s["name"] in d.style.values() else s["body"]
        if not all(0 <= a < len(grid[0]) and 0 <= c < len(grid) and grid[c][a] for a in range((x - l) // 8, (x + r) // 8 + 1) for c in range((y - t) // 8, (y + b) // 8 + 1)):
            bad.append(f"{s['name']} 을 놓을 수 없는 땅입니다: 타일 ({x / 32:.1f}, {y / 32:.1f}). 자리를 옮기거나 그곳을 평지로 그리세요.")
        if s["name"] == ORE and not all(tiles.get(cells[b][a], (0, 0, 0))[2] for a in ((x - 16) // 32, (x + 16) // 32) for b in (y // 32,)):
            bad.append(f"값을 보이는 미네랄이 건물을 못 짓는 바닥에 있습니다: 타일 ({x / 32:.1f}, {y / 32:.1f}). 가게 비콘의 위쪽에는 바위나 진흙처럼 못 짓는 지형을 그리지 마세요.")
    kinds = scmap.group_terrain_name(d.map["tileset"])
    count = collections.Counter(kinds[v >> 4] for row in cells for v in row if v >> 4 in kinds)
    top, most = count.most_common(1)[0]
    if most * 100 > SAME * sum(count.values()) or sum(n > d.width * d.height / 200 for n in count.values()) < KINDS:
        notes.append(f"지형이 밋밋해 보일 수 있습니다({top} 이 {most * 100 // sum(count.values())}%, 종류 {len(count)}가지). 그림으로 보고 텅 비어 보이면 바닥을 섞거나 장식을 놓으세요.")
    if len(pit) / 16 > EMPTY:
        notes.append(f"투기장의 걷는 땅이 {len(pit) // 16}칸으로 넓습니다. 싸움이 가운데에서만 벌어지면 휑하니 기둥이나 웅덩이를 두거나 줄이세요.")
    return list(dict.fromkeys(bad)), statistics.mean(gates) if gates else 16.0, notes


def refuse(bad):
    if bad:
        raise RecipeError("이 설계로는 맵을 내보내지 않습니다.\n" + "\n".join(f"  - {b}" for b in bad))
