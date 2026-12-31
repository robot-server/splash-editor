"""최소 품질 검사. 설계로 만든 땅과 싸움을 재서 어긋난 점과 고칠 방향을 돌려준다. 기준의 근거는 NOTES.md 에 있다."""
import collections
import itertools
import math
import statistics

import scmap
from balance import Balance
from design import BEACON, FLAG, GATE, ORE, RecipeError

SCOUT, GAMES, FULL, MIDDLE = 10, 24, 10, 6     # 갈래 조합마다 놀아 보는 판, 가장 나은 조합으로 다시 재는 판, 가득 찬 방에서 재는 판
GOOD = .6                            # 잘 맞는 조합으로 생각하고 놀 때 이기는 비율의 바닥
EASY = .8                            # 갈래 조합을 통틀어 혼자 이기는 비율의 천장
WALL = .4                            # 그 사이 사람 수에서 이기는 비율의 바닥
OTHER, ROADS = .3, 3                 # 이 비율만큼 이기는 조합이 이 수만큼은 있어야 한 가지 답만 있는 맵이 아니다
CEILING = {"blind": .1, "bare": .05, "never": .5}      # 이렇게 놀면 이 비율을 넘어 이기면 안 된다
WAYS = {"blind": "상대를 아무나 골라도", "bare": "첫 병사만 사 모아도", "never": "한 번도 합치지 않아도"}
FARM = .25                           # 쉬운 절반과 그 재도전으로 번 돈만으로 보스를 이기는 비율의 천장
TWISTS, TURN = 2, .05                # 갈래에 따라 어느 쪽이 쉬운지 뒤바뀌는 상대 짝의 수, 뒤바뀌었다고 볼 차이
BOSS_SECONDS = 40                    # 보스 싸움이 이보다 빨리 끝나면 싱겁다(실제 초)
MINUTES = (12, 45)                   # 이긴 판의 길이
CROWD = 900                          # 한꺼번에 살아 있는 상대의 수
FIRST = (.35, 1.0)                   # 첫 상대를 이겼을 때 남는 체력
PATH = (12, 60)                      # 문에서 병사들이 서는 곳까지(타일)
SAME, KINDS = 60, 5                  # 한 가지 지형이 차지해도 되는 비율(%), 써야 하는 지형 종류


# --- 싸움 ---

def look_at_pairs(b):
    """합치는 고민: 합치면 보스에게 강해지고, 떼로 오는 상대에게는 둘이 나을 때도 있어야 한다."""
    bad, rows, last = [], [], len(b.foes)
    def score(army, n):
        runs = [b.fight([army], n, s, heads=1) for s in range(4)]
        if n == last:
            return statistics.mean(r["won"] + r["health"] - r["rest"] for r in runs)
        return statistics.mean(r["health"] * r["share"] for r in runs)
    for c, line in zip(b.d.classes, b.line):
        two, one = [line[-2]] * 6, [line[-1]] * 3
        at_boss = score(one, last) - score(two, last)
        # 끝 단계 둘과 합친 하나, 넷과 둘을 견주어 둘이 나은 만큼(가장 크게 벌어진 쪽)
        lead = {n: max(score(two[:2 * k], n) - score(one[:k], n) for k in (1, 2)) for n in range(last // 2, last)}
        split = [n for n, v in lead.items() if v > .02]
        near = max(lead, key=lead.get)
        rows.append((c["name"], at_boss, [b.d.foes[n]["name"] for n in split]))
        if at_boss <= .03:
            bad.append(f"갈래 '{c['name']}': 합쳐도 보스에게 나아지지 않습니다({at_boss * 100:+.0f}, +3 은 넘어야 합니다). fuse 의 체력, 방어, 피해를 올리거나 보스의 방어(armor)를 올리세요.")
        if not split:
            bad.append(f"갈래 '{c['name']}': 합치는 것이 언제나 낫습니다. 둘이 나은 상대가 뒤쪽에 하나는 있어야 합니다. 가장 가까운 것이 {b.d.foes[near]['name']}인데 둘이 {lead[near] * 100:+.0f} 입니다(+2 를 넘어야 합니다). "
                       f"fuse 의 armor({line[-1].armor})가 그 상대의 damage({b.foes[near].damage})를 거의 다 막으면 먼저 armor 를 낮추고, 아니면 hp 나 damage 를 10%쯤 낮추세요.")
    return bad, rows


def look_at_classes(b):
    """갈래마다 쓸모: 같은 값의 병사로 견주어 어느 상대에게든 가장 낫거나 거의 비슷한 데가 있어야 한다."""
    best, last, closest = collections.defaultdict(list), len(b.foes), {}
    for n in range(1, last + 1):
        rows, name = [], b.d.foes[n]["name"] if n < last else "보스"
        for line in b.line:
            army = [line[0]] * 4 if n < last // 2 else [line[-2]] * 3 if n < last else [line[-1]] * 3
            runs = [b.fight([army], n, s, heads=1) for s in range(3)]
            rows.append(statistics.mean(r["health"] * r["share"] + (r["won"] - r["rest"] if n == last else 0) for r in runs))
        for c, v in enumerate(rows):
            if v >= max(rows) - .05:
                best[c].append(name)
            closest[c] = min(closest.get(c, (9, "")), (max(rows) - v, name))
    bad = [f"갈래 '{c['name']}': 가장 나은 상대가 없습니다. 제일 가까운 것이 {closest[i][1]}인데 {closest[i][0] * 100:.0f} 뒤집니다(5 안이어야 합니다). "
           "남는 체력과 잡은 비율을 함께 보므로, 튼튼하기만 하고 못 잡으면 damage 를, 잡지만 죽으면 hp 를 올리세요."
           for i, c in enumerate(b.d.classes) if not best[i]]
    return bad, best


def look_at_farm(b):
    """쉬운 상대만 되풀이해서 끝까지 갈 수 있는가: 쉬운 절반을 이기고 재도전까지 모두 거기에 써서 번 돈을 하나도 안 잃고 다 써도 보스를 못 이겨야 한다."""
    d, half = b.d, len(b.foes) // 2
    waves = lambda f: math.ceil((b.seconds - d.rules["ready"]) / f["gap"])
    earn = lambda f, turn: f["count"] * waves(f) * d.pay(f, turn) + (f["bonus"] if turn == 1 else 0)
    easy = d.foes[:half]
    money = d.rules["start_minerals"] + sum(earn(f, 1) for f in easy) + sum(sorted((earn(f, 2) for f in easy), reverse=True)[:d.rules["repeats"]])
    whole = d.rules["start_minerals"] + sum(earn(f, 1) for f in d.foes) + sum(sorted((earn(f, 2) for f in d.foes), reverse=True)[:d.rules["repeats"]]) + d.rules["boss_bonus"]
    wins = [b.fight([b.spend([b.base] * d.rules["start_soldiers"], money, b.goals(len(b.foes)), (c,))[0]], len(b.foes), s, heads=1)["won"] for c in range(len(b.line)) for s in range(4)]
    rate = sum(wins) / len(wins)
    bad = [] if rate <= FARM else [f"쉬운 절반과 재도전으로 번 돈만으로도 보스를 {rate * 100:.0f}% 이깁니다. rules.repeats 를 줄이거나 앞쪽 상대의 reward, bonus 를 내리고 보스를 세게 하세요."]
    return bad, money / whole, rate


def order_pairs(b):
    """갈래마다 상대가 얼마나 쉬운가. 첫 상대를 빼고, 앞쪽 상대끼리(1단계 넷으로)와 뒤쪽 상대끼리(끝 단계 셋으로) 견준다.
    돌려주는 것은 (갈래마다의 점수 줄, [(뒤바뀐 정도, 앞 상대, 뒤 상대, 갈래마다의 차이)])."""
    last, half = len(b.foes), len(b.foes) // 2
    rows = [[statistics.mean(r["health"] * r["share"] for r in (b.fight([[line[0]] * 4 if n < half else [line[-2]] * 3], n, s, heads=1) for s in range(4)))
             for n in range(1, last)] for line in b.line]
    pairs = []
    for i, j in itertools.combinations(range(1, last), 2):
        if (i < half) == (j < half):
            gaps = [row[i - 1] - row[j - 1] for row in rows]
            pairs.append((min(max(gaps), -min(gaps)), i, j, gaps))       # 두 쪽으로 다 이만큼 벌어진다
    return rows, pairs


def look_at_order(b):
    """누구를 고르나: 같은 상대라도 갈래에 따라 쉽고 어려움이 달라야 한다. 어느 쪽이 쉬운지가 갈래마다 뒤바뀌는 짝을 센다."""
    names, (rows, pairs) = [f["name"] for f in b.d.foes], order_pairs(b)
    twists = [f"{names[i]}/{names[j]}" for turn, i, j, _g in pairs if turn > TURN]
    table = ["  갈래마다 상대가 얼마나 쉬운가(남는 체력 × 잡은 비율, %): " + ", ".join(names[1:])]
    table += [f"    {c['name']}: " + " ".join(f"{v * 100:.0f}" for v in row) for c, row in zip(b.d.classes, rows)]
    if len(twists) >= TWISTS:
        return [], twists, table
    hint = []
    for _t, i, j, gaps in sorted((p for p in pairs if p[0] <= TURN), reverse=True)[:2]:
        a, z = gaps.index(max(gaps)), gaps.index(min(gaps))
        hint.append(f"{names[i]}/{names[j]}: {b.d.classes[a]['name']}에게는 앞이 {gaps[a] * 100:+.0f}, {b.d.classes[z]['name']}에게는 {gaps[z] * 100:+.0f}")
    return [f"어느 갈래로 키워도 상대의 쉽고 어려운 순서가 거의 같습니다(뒤바뀌는 짝 {len(twists)}개, {TWISTS}개는 있어야 합니다). 가장 가까운 짝: {'; '.join(hint)}. "
            f"한쪽은 +{TURN * 100:.0f}, 다른 쪽은 -{TURN * 100:.0f} 를 넘어야 합니다. 한 갈래에게 어려운 쪽의 hp 를 낮추거나, 크기와 마릿수를 더 벌리세요."], twists, table


def look_at_games(d, path=None, tell=print):
    """여러 방식으로 놀려 보고 어긋난 점을 돌려준다."""
    b, bad = Balance(d, path), []
    first = [b.fight([[b.base] * max(1, min(d.rules["cap"], d.rules["start_soldiers"] + d.rules["start_minerals"] // d.soldier["price"]))], 0, s, heads=1)
             for s in range(6)]
    if not all(r["won"] for r in first) or not FIRST[0] <= statistics.mean(r["health"] for r in first) <= FIRST[1]:
        bad.append("시작할 때 살 수 있는 첫 병사로 첫 상대를 버티기 어렵습니다. foes 첫 줄의 damage 나 count 를 줄이거나 soldier 의 hp 를 올리세요.")
    more, rows = look_at_pairs(b)
    bad += more
    for name, gain, split in rows:
        tell(f"  합치기 {name}: 보스에게 {gain:+.2f}, 둘이 나은 상대 {', '.join(split) or '없음'}")
    more, best = look_at_classes(b)
    bad += more
    for i, c in enumerate(d.classes):
        tell(f"  갈래 {c['name']} 이 잘 듣는 상대: {', '.join(best[i]) or '없음'}")
    more, part, rate = look_at_farm(b)
    bad += more
    tell(f"  쉬운 절반과 재도전으로 버는 돈은 전체의 {part * 100:.0f}%. 그 돈만으로 보스를 이기는 비율 {rate * 100:.0f}%")
    more, twists, table = look_at_order(b)
    bad += more
    for line in table:
        tell(line)
    tell(f"  갈래에 따라 쉬운 쪽이 바뀌는 상대: {', '.join(twists) or '없음'}")
    k = range(len(d.classes))
    builds = [(c,) for c in k] + list(itertools.combinations(k, 2))
    called = lambda build: " + ".join(d.classes[c]["name"] for c in build)
    rate = lambda played: sum(g["won"] for g in played) / len(played)
    scout = {build: [b.play(1, build, seed=s) for s in range(SCOUT)] for build in builds}
    order = sorted(builds, key=lambda x: (-rate(scout[x]), -statistics.mean(g["cleared"] for g in scout[x])))
    for build in order:
        tell(f"  혼자, {called(build):<16} {SCOUT}판 중 {sum(g['won'] for g in scout[build])}승, 이긴 상대 {statistics.mean(g['cleared'] for g in scout[build]):.1f}")
    open_ = [x for x in builds if rate(scout[x]) >= OTHER]
    if len(open_) < ROADS:
        bad.append(f"이길 만한 갈래 조합이 {len(open_)}가지뿐입니다({', '.join(map(called, open_)) or '없음'}). {ROADS}가지는 되게 약한 갈래를 올리거나 보스를 낮추세요.")
    mean = statistics.mean(map(rate, scout.values()))
    if mean > EASY:
        bad.append(f"너무 쉽습니다. 갈래를 어떻게 섞어도 평균 {mean * 100:.0f}% 이깁니다({EASY * 100:.0f}% 까지). 보스의 hp, damage 를 올리세요(tune.py --boss 를 낮춘다).")
    unused = [d.classes[c]["name"] for c in k if not any(c in x and rate(scout[x]) >= .2 for x in builds)]
    if unused:
        bad.append(f"어떻게 섞어도 이기기 어려운 갈래가 있습니다: {', '.join(unused)}. 능력치를 올리거나 이 갈래가 잘 듣는 보스를 넣으세요.")
    full = len(d.seats)
    good = {}
    for heads, n in ({1: GAMES, full: FULL} if full > 1 else {1: GAMES}).items():
        # 어느 조합이 가장 나은지 더 놀아 보고 고른다. 여럿일 때 잘 맞는 조합은 혼자일 때와 다를 수 있다
        some, tries = (order[:3], 10) if heads == 1 else (order[:5], 3)
        best = max(some, key=lambda x: (rate(scout[x]) * SCOUT if heads == 1 else 0) + sum(b.play(heads, x, seed=300 + s)["won"] for s in range(tries)))
        good[heads] = best
        ways = {"good": (best, "good", "good"), "never": (best, "never", "good"), "low": (best, "good", "low"), "blind": (best, "good", "blind"), "bare": ((), "good", "good")}
        wins = {}
        for way, how in ways.items():
            m = n if way == "good" else n // 2 if heads == 1 or way in ("blind", "bare") else 8
            # 합치지 않고 이기는 길은 어느 조합에든 있으면 안 되므로 위의 세 조합을 돌아가며 본다
            turns = [(x, *how[1:]) for x in order[:3]] if way == "never" else [how]
            played = [b.play(heads, *turns[s % len(turns)], seed=100 + s) for s in range(m)]
            old, line = m, GOOD if way == "good" else CEILING.get(way, 9)
            if way == "good" and abs(rate(played) - GOOD) < .12:          # 기준 가까이면 판을 늘려 운을 줄인다
                m *= 2
            elif rate(played) > line and way != "good":
                m = 20
            played += [b.play(heads, *turns[s % len(turns)], seed=100 + s) for s in range(old, m)]
            wins[way], done = rate(played), [g for g in played if g["won"]]
            tell(f"  {heads}명 {way:<6} {m}판 중 {len(done)}승, 이긴 상대 {statistics.mean(g['cleared'] for g in played):.1f}, "
                 f"{statistics.mean(g['minutes'] for g in played):.0f}분" + (f", 보스 {statistics.mean(g['boss_time'] for g in done):.0f}초" if done else ""))
            if way == "good":
                if wins[way] < GOOD:
                    bad.append(f"{heads}명이 잘 맞는 갈래({called(best)})로 잘 키워도 {m}판 중 {len(done)}판만 이깁니다. tune.py --fit 새설계.json --only boss 로 보스를 다시 맞추세요(--boss 를 올리면 쉬워집니다)."
                               + ("" if heads == 1 else " 여럿일 때만 어려우면 boss_hp 의 그 번째 값을 내리거나 boss_sets 를 하나 줄이세요."))
                if any(g["log"] and max(r[4] for r in g["log"]) > CROWD for g in played):
                    bad.append(f"상대가 한꺼번에 {CROWD}마리 넘게 쌓입니다. count 를 줄이고 hp 를 올리세요.")
                if done and not MINUTES[0] <= statistics.mean(g["minutes"] for g in done) <= MINUTES[1]:
                    bad.append(f"한 판이 {statistics.mean(g['minutes'] for g in done):.0f}분입니다. 상대 수나 time 을 고쳐 {MINUTES[0]}~{MINUTES[1]}분에 맞추세요.")
                if done and statistics.mean(g["boss_time"] for g in done) - d.rules["ready"] < BOSS_SECONDS:
                    bad.append(f"{heads}명이 보스를 {statistics.mean(g['boss_time'] for g in done):.0f}초 만에 잡습니다. 싱겁지 않게 보스의 hp 나 boss_hp 를 올리세요({BOSS_SECONDS}초 이상).")
            elif wins[way] > CEILING.get(way, 1):
                bad.append(f"{heads}명이 {WAYS[way]} {m}판 중 {len(done)}판을 이깁니다. "
                           + {"never": (f"보스의 armor(지금 {', '.join(str(k.armor) for k in b.bosses)})를 올리거나 cap 을 줄이세요. 끝 단계의 damage 는 {', '.join(str(line[-2].damage) for line in b.line)} 입니다." if heads == 1 else f"혼자일 때는 괜찮은데 여럿일 때만 그러면 boss_hp 의 {heads}번째 값을 15%쯤 올리세요. 혼자일 때도 그러면 보스의 armor 를 올리거나 cap 을 줄이세요.")}.get(way, "뒤쪽 상대와 보스를 세게 하세요."))
    for heads in range(2, full):                 # 그 사이의 사람 수에서도 보스가 벽이 되거나 싱겁지 않은지
        played = [b.play(heads, good[1 if s % 2 else full], seed=700 + s) for s in range(MIDDLE)]
        if rate(played) < .67:
            played += [b.play(heads, good[1 if s % 2 else full], seed=700 + s) for s in range(MIDDLE, 3 * MIDDLE)]
        n, done = len(played), [g for g in played if g["won"]]
        tell(f"  {heads}명 good   {n}판 중 {len(done)}승" + (f", 보스 {statistics.mean(g['boss_time'] for g in done):.0f}초" if done else ""))
        if rate(played) < WALL:
            bad.append(f"{heads}명일 때 잘 키워도 {n}판 중 {len(done)}판만 이깁니다. rules.boss_hp 의 {heads}번째 값을 10~20% 내리세요. 그래도 그대로면 boss_sets 의 {heads}번째 값을 하나 줄이세요.")
        elif statistics.mean(g["boss_time"] for g in done) - d.rules["ready"] < BOSS_SECONDS:
            bad.append(f"{heads}명일 때 보스가 {statistics.mean(g['boss_time'] for g in done):.0f}초 만에 끝납니다. rules.boss_hp 의 {heads}번째 값을 10~20% 올리세요.")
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
    """땅을 잰다. (어긋난 점, 문에서 병사들까지의 평균 거리)."""
    bad, p, boxes = [], d.places, d.locations()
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
    shops = ["yard", "fresh", "recruit", "heal", "fuse1", "fuse2"] + [f"up{i}" for i in range(1, len(d.classes) + 1)]
    boards = ["pick", "boss"] + [f"foe{i}" for i in range(1, len(d.foes) + 1)]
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
    lengths = [far.get((int(g[0]), int(g[1]))) for g in [*p["gates"], *p["boss_gates"]]]
    if any(v is None or not PATH[0] <= v <= PATH[1] for v in lengths):
        bad.append(f"문에서 병사들이 서는 곳(ring)까지의 길이 {PATH[0]}~{PATH[1]}타일이 아닙니다: {[v and round(v) for v in lengths]}")
    gates = [v for v in lengths[:len(p["gates"])] if v]
    if gates and max(gates) > 2.5 * min(gates):
        bad.append(f"문마다 거리가 너무 다릅니다: {[round(v) for v in gates]}. 먼 문의 상대가 뒤늦게 몰리지 않게 2.5배 안으로 맞추세요.")
    # 놓는 유닛이 설 자리
    tiles, cells = scmap.tileset_tiles(cli, d.map["tileset"]), cli.tiles(0, 0, d.width, d.height)
    skip = {d.ids[n] for n in ("Map Revealer", "Start Location", FLAG)}
    for unit, x, y, *_ in d.units():
        s = d.stats[str(unit)]
        if unit in skip or s["flyer"]:
            continue
        l, t, r, b = (24, 16, 24, 16) if s["name"] in (BEACON, GATE) else s["body"]
        if not all(0 <= a < len(grid[0]) and 0 <= c < len(grid) and grid[c][a] for a in range((x - l) // 8, (x + r) // 8 + 1) for c in range((y - t) // 8, (y + b) // 8 + 1)):
            bad.append(f"{s['name']} 을 놓을 수 없는 땅입니다: 타일 ({x / 32:.1f}, {y / 32:.1f}). 자리를 옮기거나 그곳을 평지로 그리세요.")
        if s["name"] == ORE and not all(tiles.get(cells[b][a], (0, 0, 0))[2] for a in ((x - 16) // 32, (x + 16) // 32) for b in (y // 32,)):
            bad.append(f"값을 보이는 미네랄이 건물을 못 짓는 바닥에 있습니다: 타일 ({x / 32:.1f}, {y / 32:.1f}). 가게 비콘의 위쪽에는 바위나 진흙처럼 못 짓는 지형을 그리지 마세요.")
    kinds = scmap.group_terrain_name(d.map["tileset"])
    count = collections.Counter(kinds[v >> 4] for row in cells for v in row if v >> 4 in kinds)
    top, most = count.most_common(1)[0]
    if most * 100 > SAME * sum(count.values()) or sum(n > d.width * d.height / 200 for n in count.values()) < KINDS:
        bad.append(f"지형이 밋밋합니다({top} 이 {most * 100 // sum(count.values())}%, 종류 {len(count)}가지). 지형을 {KINDS}가지 이상 섞고 한 가지가 {SAME}% 를 넘지 않게 하세요.")
    return list(dict.fromkeys(bad)), statistics.mean(gates) if gates else 16.0


def refuse(bad):
    if bad:
        raise RecipeError("이 설계로는 맵을 내보내지 않습니다.\n" + "\n".join(f"  - {b}" for b in bad))
