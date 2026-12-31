"""판마다 싸움을 모의로 돌려 난이도를 재고, 설계가 고른 난이도에 적의 수를 맞춘다.

거절하는 것은 고른 난이도(goal.win)와 길이(goal.minutes)에 어긋날 때와 어택땅만으로 깨질 때뿐이다. 나머지는 알려 주기만 한다.
"""
import math
import multiprocessing
import zlib

from fight import TIMER, Battle
from plan import HARD, MOST

FPS = 23.8
GAMES = 14                               # 판·인원·방식마다 돌리는 수
CORES = 2
PLAIN = .2                               # 어택땅만 해서 끝까지 깨는 비율. 이보다 크면 컨트롤 맵이 아니다
STEPS = [.3 * 1.17 ** n for n in range(14)]           # --tune 이 훑는 적의 배수(0.3~2.3). 설계가 적은 수에서 너무 멀어지지 않게 한다
LONG = 80                                # --tune 이 고르는 싸움의 길이(실제 초). 늘어지는 판을 만들지 않는다
WORK = {}


def fights(plan, lands, i, heads, style, games, k=1., seed=0):
    """(이길 확률, 평균 점수, 이긴 판의 평균 초, 시간 초과 수)."""
    r = plan.rounds[i]
    mine = [(who, plan.specs[u], n) for who, kit in plan.kits(r, heads) for u, n in kit.items()]
    waves = [(g["after"], [(plan.specs[u], n, hp / 100, g["from"]) for u, n, hp in row]) for g, row in zip(r["waves"], plan.crowd(r, heads, k))]
    base = zlib.crc32(f"{i}/{heads}".encode()) % 100000 + seed
    guard = plan.building(r["goal"]["guard"]) if "guard" in r["goal"] else None
    hold = r["how"] != "stay" and ("wall" in plan.places[r["where"]] or guard is not None)
    out = [Battle(lands[r["where"]], mine, waves, plan.limit(r), style, base + g, hold, r["how"], r["goal"], guard).run() for g in range(games)]
    won, scores = [o for o in out if o[0] > 0], [o[0] for o in out]
    # 판 수가 적으면 비율이 0 과 1 로 튄다. 점수가 0 에서 얼마나 떨어졌는지로 두 판어치를 더 쳐서 누른다
    mean = sum(scores) / games
    wide = max(.1, math.sqrt(sum((s - mean) ** 2 for s in scores) / games))
    chance = (len(won) + 2 * (.5 + .5 * math.erf(mean / wide / math.sqrt(2)))) / (games + 2)
    return chance, mean, sum(o[1] for o in won or out) / len(won or out) / FPS, sum(o[2] == "시간" for o in out)


def _one(job):
    return job, fights(WORK["plan"], WORK["lands"], *job)


def spread(plan, lands, work, jobs):
    """프로세스 둘에 나눠 돌린다."""
    WORK.update(plan=plan, lands=lands)
    with multiprocessing.get_context("fork").Pool(CORES) as pool:
        yield from pool.imap_unordered(work, jobs, chunksize=1)


def measure(plan, lands, games=GAMES, only=None):
    """{(판, 인원, 방식): 결과}. 맞출 인원(goal.people)은 두 방식으로, 혼자는 알려 주려고 컨트롤만 잰다."""
    jobs = [(i, h, style, games) for i in (only if only is not None else range(len(plan.rounds)))
            for h, style in dict.fromkeys([(plan.crew, "good"), (plan.crew, "plain"), (1, "good")])]
    return {job[:3]: result for job, result in spread(plan, lands, _one, jobs)}


def whole(plan, chances):
    """판마다의 확률로 끝까지 깰 확률을 낸다. 목숨만큼 지면 그 판을 다시 하거나(retry) 다음 판으로 간다(next)."""
    after = [1.] * (plan.lives + 1)                      # after[남은 목숨]
    for p in reversed(chances):
        now = []
        for left in range(plan.lives + 1):
            lose = 0 if left == 0 else now[left - 1] if plan.retry else after[left - 1]
            now.append(p * after[left] + (1 - p) * lose)
        after = now
    return after[plan.lives]


def tally(plan, found):
    """{(인원, 방식): 끝까지 깰 확률}, 한 판의 분."""
    kinds = sorted({k[1:] for k in found})
    chance = {k: whole(plan, [found[(i, *k)][0] for i in range(len(plan.rounds))]) for k in kinds}
    n = len(plan.rounds)
    waits = plan.clock["first"] + (n - 1) * plan.clock["gap"] + n * plan.clock["ready"]
    return chance, (sum(found[i, plan.crew, "good"][2] for i in range(n)) + waits * TIMER / FPS) / 60


def judge(plan, found):
    """(고칠 것, 알릴 것)."""
    bad, notes, n = [], [], len(plan.rounds)
    label = lambda rows: ", ".join(f"{i + 1}번째" for i in rows)
    chance, minutes = tally(plan, found)
    good, plain, h = chance[plan.crew, "good"], chance[plan.crew, "plain"], plan.crew
    rows = {i: found[i, h, "good"] for i in range(n)}
    weak = sorted(rows, key=lambda i: rows[i][:2])[:3]
    low, high = plan.win
    if good < low:
        bad.append(f"goal.win: {h}명이 컨트롤을 잘해도 끝까지 깨는 비율이 {good:.0%} 입니다({low:.0%}~{high:.0%} 로 골랐습니다). {label(weak)} 판이 가장 어렵습니다. 적을 줄이거나 --tune 을 돌리세요")
    if good > high:
        bad.append(f"goal.win: {h}명이 끝까지 깨는 비율이 {good:.0%} 입니다({low:.0%}~{high:.0%} 로 골랐습니다). 고른 것보다 쉽습니다. 적을 늘리거나 --tune 을 돌리세요")
    if plain > PLAIN and "amove" not in plan.raw.get("bend", {}):
        bad.append(f"어택땅만 해도 {plain:.0%} 가 끝까지 깹니다. 컨트롤로 푸는 것이 이 놀이의 뼈대입니다. 사거리나 속도, 자리로 이득을 보는 대진을 늘리세요. 사용자가 어택땅으로도 깨지게 해 달라고 했으면 bend.amove 에 그 말을 적으세요")
    want = plan.raw["goal"].get("minutes")
    if want and not want[0] <= minutes <= want[1]:
        bad.append(f"goal.minutes: 한 판이 {minutes:.0f}분입니다({want[0]}~{want[1]}분으로 골랐습니다). rounds 의 수나 clock 을 고치세요")
    for rows_, text in (([i for i in rows if rows[i][0] < .5], "판은 컨트롤을 잘해도 절반을 못 넘깁니다. 일부러 둔 고비가 아니면 적을 줄이세요"),
                        ([i for i in rows if rows[i][3] > GAMES // 3], "판은 시간이 모자랄 때가 많습니다. limit 을 늘리거나 적을 줄이세요"),
                        ([i for i in rows if rows[i][2] > 100], "판의 싸움이 100초를 넘습니다. 늘어질 수 있습니다"),
                        ([i for i in rows if rows[i][2] < 4], "판의 싸움이 4초 안에 끝납니다")):
        if rows_:
            notes.append(f"{label(rows_)} {text}")
    easy = [i for i in rows if found[i, h, "plain"][0] > .5]
    if len(easy) > n * .65:
        notes.append(f"{n}판 가운데 {len(easy)}판이 어택땅으로도 넘어갑니다. 싱거울 수 있습니다")
    if rows[n - 1][2] < 12:
        notes.append(f"마지막 싸움이 {rows[n - 1][2]:.0f}초입니다. 끝이 싱거울 수 있습니다")
    return bad, notes


def report(plan, found):
    chance, minutes = tally(plan, found)
    out = [f"{plan.crew}명: 끝까지 깨는 비율 컨트롤 {chance[plan.crew, 'good']:.0%}, 어택땅 {chance[plan.crew, 'plain']:.1%}. 한 판 {minutes:.0f}분"]
    if plan.crew > 1:
        out.append(f"혼자: {chance[1, 'good']:.1%} (알려 주기만 합니다. 적은 몇 명이 하든 같습니다)")
    return out


# --- 적의 수 맞추기 ---

def _curve(job):
    i, heads, k, games = job
    plan = WORK["plan"]
    if plan.total(plan.rounds[i], heads, k) > MOST:
        return job, None
    chance, score, seconds, _late = fights(plan, WORK["lands"], i, heads, "good", games, k, 7000)
    brief = plan.rounds[i]["goal"]["kind"] == "survive" or seconds < min(LONG, plan.limit(plan.rounds[i]) * TIMER / FPS * .75)
    return job, (chance, score if brief else -1)


def tune(plan, lands, tell=print, only=None, games=10):
    """{판: {인원: 배수}}. 판마다 적을 훑어 본 다음, 끝까지 깰 확률이 goal.win 의 가운데가 되게 고른다.
    hard 가 고비인 판은 빠듯하게, 쉬움인 판은 넉넉하게 남긴다."""
    rows = list(only if only is not None else range(len(plan.rounds)))
    for i in rows:
        plan.rounds[i].pop("share", None)                # 사람 수에 비례하는 데서 새로 맞춘다(rules.scale 을 켰을 때)
    crews = range(1, plan.people + 1) if plan.scale else [plan.crew]
    jobs, seen = [(i, h, k, games) for i in rows for h in crews for k in STEPS], {}
    for n, (job, got) in enumerate(spread(plan, lands, _curve, jobs), 1):
        seen[job[:3]] = got
        if n % 100 == 0 or n == len(jobs):
            tell(f"  {n}/{len(jobs)}")
    first = lambda i, h: next((k for k in STEPS if seen[i, h, k] and seen[i, h, k][1] > 0), None)
    for i in rows:
        if first(i, plan.crew) is None:
            tell(f"  {i + 1}번째 판은 적을 30% 로 줄여도 못 이기거나 너무 오래 걸립니다. 대진을 바꾸세요")
        elif (seen[i, plan.crew, STEPS[-1]] or (0, -1))[1] > .5:
            tell(f"  {i + 1}번째 판은 적을 두 배로 늘려도 쉽습니다. 더 센 적을 고르거나, 하나뿐인 적이면 units 의 hp 를 올리세요")

    def pick(i, h, margin):
        """남는 체력이 margin 이상인 가장 큰 배수와 그때의 확률."""
        want = margin + HARD[plan.rounds[i].get("hard", "보통")]
        best = STEPS[0], (seen[i, h, STEPS[0]] or (0, 0))[0]
        for a, b in zip(STEPS, STEPS[1:]):
            now, then = seen[i, h, a], seen[i, h, b]
            if now is None or now[1] < want or now[0] < .15:
                break
            best = a, now[0]
            if then and then[1] < want:                  # 두 점 사이를 나눠 읽는다
                t = (now[1] - want) / (now[1] - then[1])
                best = a * (b / a) ** t, now[0] + (then[0] - now[0]) * t
        return best

    low, high = plan.win
    aim = min(.93, (low + high) / 2 if high - low > .1 else max(.02, high * .6))
    a, b = -.6, .95
    for _ in range(24):
        m = (a + b) / 2
        a, b = (a, m) if whole(plan, [pick(i, plan.crew, m)[1] for i in rows]) > aim else (m, b)
    if only is None:                                     # 훑은 값은 거칠다. 고른 수로 다시 재서 어긋나면 남길 체력을 조금씩 옮긴다
        step = .12
        for _ in range(7):
            jobs = [(i, plan.crew, "good", GAMES, pick(i, plan.crew, m)[0]) for i in rows]
            got = whole(plan, [p for _i, p in sorted((job[0], r[0]) for job, r in spread(plan, lands, _one, jobs))])
            tell(f"  다시 재니 {got:.0%}")
            if low + (high - low) * .15 <= got <= high - (high - low) * .15:
                break
            way = 1 if got < aim else -1
            step = step if way == (1 if step > 0 else -1) else -step / 2
            m = max(-.6, min(.95, m + step))
    return {i: {h: pick(i, h, m)[0] for h in crews} for i in rows}


def settle(plan, i, got):
    """맞춘 결과를 설계의 그 판에 적는다. 수와 체력 % 로 풀어 적으니 설계만 봐도 무엇이 나오는지 안다."""
    r, row = plan.rounds[i], plan.raw["rounds"][i]
    row.pop("share", None)
    full = got[max(got)]
    scale, plan.scale = plan.scale, False
    crowd = plan.crowd(r, plan.people, full)
    plan.scale = scale
    simple = not isinstance(row["foes"], list) and all(hp == 100 for _u, _n, hp in crowd[0])
    if simple:
        row["foes"] = {u: n for u, n, _hp in crowd[0]}
    else:
        old = row["foes"] if isinstance(row["foes"], list) else [{"units": row["foes"]}]
        row["foes"] = []
        for g, units in zip(old, crowd):
            hp = {u: v for u, _n, v in units if v < 100}
            row["foes"].append({**{k: v for k, v in g.items() if k != "hp"}, "units": {u: n for u, n, _hp in units}, **({"hp": hp} if hp else {})})
    if plan.scale:
        row["share"] = [round(max(.01, got[h] * h / plan.people / full), 3) for h in sorted(got)]


def table(plan, found):
    lines = ["판  자리·적이 오는 법·목표  인원  컨트롤(확률 점수 초)   어택땅   우리 / 적"]
    for i, r in enumerate(plan.rounds):
        for h in sorted({k[1] for k in found if k[0] == i}, reverse=True):
            g, p = found[i, h, "good"], found.get((i, h, "plain"))
            foes = " | ".join(" ".join(f"{u}{n}" + (f"({hp}%)" if hp < 100 else "") for u, n, hp in row) for row in plan.crowd(r, h))
            mine = " ".join(f"{u}{n}" for u, n in plan.ours(r, h).items())
            lines.append(f"{i + 1:3} {plan.places[r['where']]['name']}·{r['how']}·{r['goal']['kind']} {h}명  {g[0]:4.0%} {g[1]:+.2f} {g[2]:4.0f}초   {f'{p[0]:4.0%}' if p else '   -'}   {mine} / {foes}")
    return "\n".join(lines)
