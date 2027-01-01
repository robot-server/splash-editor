"""판마다 싸움을 모의로 돌려 난이도를 재고, 설계가 고른 난이도에 적의 수를 맞춘다.

거절하는 것은 고른 난이도(goal.win)와 길이(goal.minutes)에 어긋날 때와 어택땅만으로 깨질 때뿐이다. 나머지는 알려 주기만 한다.
"""
import math
import multiprocessing
import zlib

from fight import PATIENCE, TIMER, Battle
from plan import HARD, MOST

FPS = 23.8
GAMES = 14                               # 판·인원·방식마다 돌리는 수
CORES = 2
PLAIN = .2                               # 어택땅만 해서 끝까지 깨는 비율. 이보다 크면 컨트롤 맵이 아니다
STEPS = [.3 * 1.24 ** n for n in range(11)]           # --tune 이 훑는 적의 배수. 가득 찬 인원에서 0.3~2.6 이고, 사람이 적으면 그만큼 줄여 훑는다
SLACK = .12                              # 모의가 흔들리는 폭. 혼자가 여럿보다 이보다 더 쉬우면 거절한다
LONG = 80                                # --tune 이 고르는 싸움의 길이(실제 초). 늘어지는 판을 만들지 않는다
UNSEEN = 40                              # 못 잰 판 하나가 걸린다고 치는 시간(실제 초)
WORK = {}


def fights(plan, lands, i, heads, style, games, k=None, seed=0):
    """(이길 확률, 평균 점수, 이긴 판의 평균 초, 시간 초과 수)."""
    r = plan.rounds[i]
    mine = [(who, plan.specs[u], n) for who, kit in plan.kits(r, heads) for u, n in kit.items()]
    waves = [(g["after"], [(plan.specs[u], n, hp / 100, g["from"]) for u, n, hp in row]) for g, row in zip(r["waves"], plan.crowd(r, heads, k))]
    base = zlib.crc32(f"{i}/{heads}".encode()) % 100000 + seed
    guard = plan.building(r["goal"]["guard"]) if "guard" in r["goal"] else None
    hold = r["how"] != "stay" and ("wall" in plan.places[r["where"]] or "hill" in plan.places[r["where"]] or guard is not None)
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
    """{(판, 인원, 방식): 결과}. 혼자, 절반, 가득 찬 인원을 컨트롤할 때와 어택땅만 할 때로 잰다."""
    jobs = [(i, h, style, games) for i in (only if only is not None else range(len(plan.rounds))) if not plan.blind(plan.rounds[i])
            for h in plan.crews for style in ("good", "plain")]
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
    """{(인원, 방식): 잰 판을 다 깰 확률}, {인원: 한 판의 분}. 못 잰 판은 깬다고 치고 하나에 UNSEEN 초를 더한다."""
    kinds, n = sorted({k[1:] for k in found}), len(plan.rounds)
    seen = sorted({k[0] for k in found})
    chance = {k: whole(plan, [found[(i, *k)][0] for i in seen]) for k in kinds}
    waits = plan.clock["first"] + (n - 1) * plan.clock["gap"] + n * plan.clock["ready"]
    return chance, {h: (sum(found[i, h, "good"][2] for i in seen) + (n - len(seen)) * UNSEEN + waits * TIMER / FPS) / 60 for h in sorted({k[0] for k in kinds})}


def judge(plan, found):
    """(고칠 것, 알릴 것)."""
    if not found:
        return [], ["모든 판이 마법이나 수송으로 푸는 판이라 난이도를 하나도 못 쟀습니다. 게임에서 해 보고 맞추세요"]
    bad, notes, n = [], [], len(plan.rounds)
    label = lambda rows: ", ".join(f"{i + 1}번째" for i in rows)
    chance, minutes = tally(plan, found)
    low, high = plan.win
    for h in plan.crews:
        good, plain = chance[h, "good"], chance[h, "plain"]
        rows = {i: found[i, h, "good"] for i in range(n) if (i, h, "good") in found}
        weak = sorted(rows, key=lambda i: rows[i][:2])[:3]
        if good < low and plan.scale or good < low and h == plan.people:
            bad.append(f"goal.win: {h}명이 컨트롤을 잘해도 끝까지 깨는 비율이 {good:.0%} 입니다({low:.0%}~{high:.0%} 로 골랐습니다). {label(weak)} 판이 가장 어렵습니다. 적을 줄이거나 --tune 을 돌리세요")
        if good > high:
            bad.append(f"goal.win: {h}명이 끝까지 깨는 비율이 {good:.0%} 입니다({low:.0%}~{high:.0%} 로 골랐습니다). 고른 것보다 쉽습니다. 적을 늘리거나 --tune 을 돌리세요")
        if plain > PLAIN and "amove" not in plan.raw.get("bend", {}):
            bad.append(f"{h}명이 어택땅만 해도 {plain:.0%} 가 끝까지 깹니다. 컨트롤로 푸는 것이 이 놀이의 뼈대입니다. 사거리나 속도, 자리로 이득을 보는 대진을 늘리세요. 사용자가 어택땅으로도 깨지게 해 달라고 했으면 bend.amove 에 그 말을 적으세요")
        for rows_, text in (([i for i in rows if rows[i][0] < .5], "판은 컨트롤을 잘해도 절반을 못 넘깁니다. 일부러 둔 고비가 아니면 적을 줄이세요"),
                            ([i for i in rows if rows[i][3] > GAMES // 3], "판은 승부가 제때 안 날 때가 많습니다. 적을 줄이거나, limit 을 적었으면 늘리세요"),
                            ([i for i in rows if rows[i][2] > 100], "판의 싸움이 100초를 넘습니다. 늘어질 수 있습니다"),
                            ([i for i in rows if rows[i][2] < 4], "판의 싸움이 4초 안에 끝납니다")):
            if rows_:
                notes.append(f"{h}명: {label(rows_)} {text}")
        easy = [i for i in rows if found[i, h, "plain"][0] > .5]
        if len(easy) > len(rows) * .65:
            notes.append(f"{h}명: {n}판 가운데 {len(easy)}판이 어택땅으로도 넘어갑니다. 싱거울 수 있습니다")
        if n - 1 in rows and rows[n - 1][2] < 8:
            notes.append(f"{h}명: 마지막 싸움이 {rows[n - 1][2]:.0f}초입니다. 끝이 싱거울 수 있습니다")
    more = [chance[h, "good"] for h in plan.crews[1:]]
    if plan.scale and more and chance[1, "good"] > max(more) + SLACK:
        bad.append(f"혼자가 여럿보다 쉽습니다(혼자 {chance[1, 'good']:.0%}, 여럿 {max(more):.0%}). 혼자일 때의 적을 늘리거나 --tune 을 돌리세요")
    want = plan.raw["goal"].get("minutes")
    for h, m in minutes.items():
        if want and not want[0] <= m <= want[1]:
            bad.append(f"goal.minutes: {h}명이 하면 한 판이 {m:.0f}분입니다({want[0]}~{want[1]}분으로 골랐습니다). rounds 의 수나 clock 을 고치세요")
    return bad, notes


def report(plan, found):
    if not found:
        return ["잰 판이 없습니다"]
    chance, minutes = tally(plan, found)
    what = "난이도를 잰 판을 모두" if len({k[0] for k in found}) < len(plan.rounds) else "끝까지"
    return [f"{h}명: {what} 깨는 비율 컨트롤 {chance[h, 'good']:.0%}, 어택땅 {chance[h, 'plain']:.1%}. 한 판 {minutes[h]:.0f}분" for h in plan.crews]


# --- 적의 수 맞추기 ---

def _curve(job):
    """한 판을 한 인원으로 훑는다. 적은 수부터 늘리다가 확실히 지면 멈춘다. 많은 쪽은 오래 걸리고 어차피 안 고른다."""
    i, heads, ways, games = job
    plan, r, out = WORK["plan"], WORK["plan"].rounds[job[0]], {}
    for k in ways:
        if plan.total(r, heads, k) > MOST:
            break
        chance, score, seconds, _late = fights(plan, WORK["lands"], i, heads, "good", games, k, 7000)
        brief = r["goal"]["kind"] == "survive" or seconds < min(LONG * (1.5 if heads == 1 else 1), (plan.limit(r) or PATIENCE) * TIMER / FPS * .75)
        out[k] = chance, score if brief else -1
        if chance < .2 and out[k][1] < -.05:
            break
    return job, out


def tune(plan, lands, tell=print, only=None, games=8):
    """{판: {인원: 배수}}. 혼자, 절반, 가득 찬 인원마다 적의 수를 훑어 본 다음, 끝까지 깰 확률이 goal.win 의 가운데쯤 되게 고른다.
    바꾸는 것은 수뿐이다. 혼자는 조금 더 어렵게 둔다. hard 가 고비인 판은 빠듯하게, 쉬움인 판은 넉넉하게 남긴다."""
    rows = [i for i in (only if only is not None else range(len(plan.rounds))) if not plan.blind(plan.rounds[i])]
    crews, ways, same = plan.crews if plan.scale else [plan.people], {}, {}
    for i in rows:
        for h in crews:                                  # 수가 같은 배수는 한 번만 잰다. 혼자면 한두 마리 차이다
            ways[i, h] = []
            for k in STEPS:
                k *= h / plan.people
                crowd = str(plan.crowd(plan.rounds[i], h, k))
                if crowd not in same.setdefault((i, h), {}):
                    same[i, h][crowd] = k
                    ways[i, h].append(k)
    jobs, seen = [(i, h, tuple(ks), games if h < 5 else max(4, games - 4)) for (i, h), ks in ways.items()], {}
    jobs.sort(key=lambda j: -plan.total(plan.rounds[j[0]], j[1]) * j[1])
    for n, (job, got) in enumerate(spread(plan, lands, _curve, jobs), 1):
        seen |= {(*job[:2], k): got.get(k) for k in job[2]}
        if n % 15 == 0 or n == len(jobs):
            tell(f"  {n}/{len(jobs)}")
    for (i, h), ks in ways.items():
        if all(not seen[i, h, k] or seen[i, h, k][1] <= 0 for k in ks):
            tell(f"  {i + 1}번째 판은 {h}명이 적을 가장 적게 줄여도 못 이기거나 너무 오래 걸립니다. 대진을 바꾸거나 하나뿐인 적의 hp 를 낮추세요")
        elif (seen[i, h, ks[-1]] or (0, -1))[1] > .5:
            tell(f"  {i + 1}번째 판은 {h}명이면 적을 두 배로 늘려도 쉽습니다. 더 센 적을 고르거나, 하나뿐인 적이면 units 의 hp 를 올리세요")

    def pick(i, h, margin):
        """남는 체력이 margin 이상인 가장 큰 배수와 그때의 확률."""
        want = margin + HARD[plan.rounds[i].get("hard", "보통")]
        best = ways[i, h][0], (seen[i, h, ways[i, h][0]] or (0, 0))[0]
        for k in ways[i, h]:
            now = seen[i, h, k]
            if now is None or now[1] < want or now[0] < .15:
                break
            best = k, now[0]
        return best

    low, high = plan.win
    out = {i: {} for i in rows}
    for h in reversed(crews):                            # 가득 찬 인원부터 고르고, 사람이 적으면 그보다 적은 수에서만 고른다
        for i in rows:
            cap = min((k for big, k in out[i].items()), default=9)
            ways[i, h] = [k for k in ways[i, h] if k < cap * .95] or ways[i, h][:1]
        part = (.35 if h == 1 else .55) if high - low > .1 else .5
        aim = low + (high - low) * part
        a, b = -.6, .95
        for _ in range(24):
            m = (a + b) / 2
            a, b = (a, m) if whole(plan, [pick(i, h, m)[1] for i in rows]) > aim else (m, b)
        at = {i: pick(i, h, b)[0] for i in rows}
        if only is None:
            at = refine(plan, lands, rows, h, at, ways, aim, tell)
        for i in rows:
            out[i][h] = at[i]
    return out


def refine(plan, lands, rows, h, at, ways, aim, tell):
    """훑은 값은 거칠다. 다시 재서, 거의 못 이기는 판은 줄이고 넉넉한 판은 채운 다음, 끝까지 깰 확률이 aim 에 올 때까지 한 판씩 한 칸 옮긴다.
    모두 같이 옮기면 한두 마리 차이로 크게 튀고, 어려운 판 몇 개 때문에 나머지가 싱거워진다."""
    (low, high), memo, top, full = plan.win, {}, {}, {}
    long = LONG * (1.5 if h == 1 else 1)
    hard = lambda i: HARD[plan.rounds[i].get("hard", "보통")]
    least = lambda i: (.55 if high > .5 else .35) - .2 * (plan.rounds[i].get("hard") == "고비")
    crowd = lambda i, k: str(plan.crowd(plan.rounds[i], h, k))

    def measure(pairs):
        jobs = [(i, h, "good", GAMES, k) for i, k in pairs if (i, k) not in memo]
        for job, r in spread(plan, lands, _one, jobs) if jobs else ():
            memo[job[0], job[4]] = r

    def step(i, way):
        """한 칸 옆의 배수. 위로 갔다가 막힌 적이 있으면 그 사이를 나눈다. 더 갈 곳이 없으면 None."""
        now = at[i]
        if way < 0:
            return max((k for k in [*ways[i, h], *(k for j, k in memo if j == i)] if k < now and crowd(i, k) != crowd(i, now)), default=None)
        roof = top.get(i, 99)
        k = min((k for k in [*ways[i, h], *(k for j, k in memo if j == i)] if k > now and k < roof and crowd(i, k) != crowd(i, now)), default=None)
        if k is None and i in top and full.get(i, 0) < 4:      # 한 칸이 너무 크다
            mid = math.sqrt(now * roof)
            full[i] = full.get(i, 0) + 1
            k = mid if crowd(i, mid) not in (crowd(i, now), crowd(i, roof)) else None
        return k if k and plan.total(plan.rounds[i], h, k) <= MOST else None
    now = lambda i: memo[i, at[i]]
    total = lambda: whole(plan, [now(i)[0] for i in rows])
    measure(at.items())
    first = total()
    for _ in range(8):
        less = [(i, k) for i in rows if now(i)[0] < least(i) and (k := step(i, -1))]
        if not less:
            break
        measure(less)
        at.update(less)
    for _ in range(10):
        more = [(i, k) for i in rows if plan.rounds[i].get("hard") != "쉬움" and now(i)[0] >= .97 and now(i)[1] >= .3 and (k := step(i, 1))]
        if not more:
            break
        measure(more)
        for i, k in more:
            p, score, seconds, _late = memo[i, k]
            if p >= .97 and score >= .25 and seconds < long:
                at[i] = k
            else:
                top[i] = k
    for i in list(top):                                  # 막힌 까닭이 조금 빠듯해서였으면 다음 단계에서 쓴다
        if memo[i, top[i]][0] >= least(i) and memo[i, top[i]][2] < long:
            del top[i]
    for _ in range(60):
        got = total()
        if abs(got - aim) < (high - low) * .15:
            break
        if got < aim:
            able = [(i, k) for i in rows if now(i)[0] < .97 and (k := step(i, -1))]
            if not able:
                break
            i, k = min(able, key=lambda q: now(q[0])[0] + now(q[0])[1] - hard(q[0]))
            measure([(i, k)])
            top[i], at[i] = at[i], k
            continue
        able = [(i, k) for i in rows if (k := step(i, 1))]
        if not able:
            break
        i, k = max(able, key=lambda q: (round(now(q[0])[0], 1), now(q[0])[1] - hard(q[0])))
        measure([(i, k)])
        old, at[i] = at[i], k
        if memo[i, k][0] < least(i) or memo[i, k][2] > long or memo[i, k][3] > GAMES // 3 or total() < low + (high - low) * .1:
            top[i], at[i] = k, old
    while total() > aim + (high - low) * .15:            # 그래도 쉬우면 빠듯한 판을 몇 개 받아들인다. 혼자면 한 마리 차이가 커서 이런 판밖에 안 남는다
        best = None
        for i, k in top.items():
            if k > at[i] and memo[i, k][0] >= .2 and memo[i, k][2] < long and memo[i, k][3] <= GAMES // 3:
                old, at[i] = at[i], k
                got = total()
                at[i] = old
                if low + (high - low) * .1 <= got < total() and (best is None or abs(got - aim) < best[0]):
                    best = abs(got - aim), i, k
        if best is None or best[0] >= abs(total() - aim):
            break
        at[best[1]] = best[2]
    tell(f"  {h}명: 훑은 대로 {first:.0%}, 한 판씩 고쳐서 {total():.0%}")
    return at


def settle(plan, i, got):
    """맞춘 결과를 설계의 그 판에 적는다. 1명일 때부터 가득 찼을 때까지의 수를 목록으로 적으니 설계만 봐도 무엇이 나오는지 안다. 안 잰 인원은 사이를 나눠 읽는다."""
    r, row, known = plan.rounds[i], plan.raw["rounds"][i], sorted(got)

    def at(h):
        if h in got:
            return got[h]
        a, b = max(k for k in known if k < h), min(k for k in known if k > h)
        return got[a] + (got[b] - got[a]) * (h - a) / (b - a)
    crowds = [plan.crowd(r, h, at(h)) for h in (range(1, plan.people + 1) if plan.scale else [plan.people])]
    groups = row["foes"] if isinstance(row["foes"], list) else [{"units": row["foes"]}]
    for w, g in enumerate(groups):
        for u in g["units"]:
            line = [next((n for name, n, _hp in c[w] if name == u), 0) for c in crowds]
            line = [max(line[:k + 1]) for k in range(len(line))]
            g["units"][u] = 1 if set(line) == {1} else line


def table(plan, found):
    lines = ["판  자리·적이 오는 법·목표  인원  컨트롤(확률 점수 초)   어택땅   우리 / 적"]
    for i, r in enumerate(plan.rounds):
        if plan.blind(r) and not any(k[0] == i for k in found):
            lines.append(f"{i + 1:3} {plan.places[r['where']]['name']}·{r['how']}·{r['goal']['kind']}  못 잰 판   " + " ".join(f"{u}{n}" for u, n in plan.ours(r, plan.people).items()) + " / " + " | ".join(" ".join(f"{u}{n}" for u, n, _hp in row) for row in plan.crowd(r, plan.people)))
        for h in sorted({k[1] for k in found if k[0] == i}, reverse=True):
            g, p = found[i, h, "good"], found.get((i, h, "plain"))
            foes = " | ".join(" ".join(f"{u}{n}" + (f"({hp}%)" if hp < 100 else "") for u, n, hp in row) for row in plan.crowd(r, h))
            mine = " ".join(f"{u}{n}" for u, n in plan.ours(r, h).items())
            lines.append(f"{i + 1:3} {plan.places[r['where']]['name']}·{r['how']}·{r['goal']['kind']} {h}명  {g[0]:4.0%} {g[1]:+.2f} {g[2]:4.0f}초   {f'{p[0]:4.0%}' if p else '   -'}   {mine} / {foes}")
    return "\n".join(lines)
