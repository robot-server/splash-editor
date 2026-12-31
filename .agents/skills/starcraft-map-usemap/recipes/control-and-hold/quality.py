"""라운드마다 싸움을 모의로 돌려 난이도를 재고, 적의 수를 사람 수에 맞춘다. 기준값의 근거는 NOTES.md 에 있다."""
import math
import multiprocessing
import zlib

from fight import TIMER, Battle
from plan import MOST

FPS = 23.8
GAMES = 14                               # 라운드·인원·방식마다 돌리는 판
CORES = 2
CLEAR = (.35, .99)                       # 컨트롤하는 사람이 끝까지 깨는 비율
PLAIN = .05                              # 어택땅만 해서 끝까지 깨는 비율
ROUND = .75                              # 한 라운드를 넘기는 비율의 바닥
TELL = .35                               # 이만큼의 라운드에서는 어택땅이 절반도 못 넘긴다
BUSY = 100                               # 한 라운드의 싸움이 이보다 길면 늘어진다(실제 초)
BRIEF = 4                                # 이보다 짧으면 싸움이 아니다(실제 초)
HOLD = 12                                # 디펜스 판 싸움의 평균이 이보다 짧으면 막는 맛이 없다(실제 초)
BOSS = 18                                # 마지막 라운드가 이보다 짧으면 싱겁다(실제 초)
LENGTH = (8, 45)                         # 한 판(분)
WORK = {}


def fights(plan, lands, i, heads, style, games, share=None, seed=0):
    """(이긴 비율, 평균 점수, 이긴 판의 평균 초, 시간 초과 수)."""
    r = plan.rounds[i]
    mine = [(who, plan.specs[u], n) for who, kit in plan.kits(r, heads) for u, n in kit.items()]
    foes = [(plan.specs[u], n, hp / 100) for u, n, hp in plan.crowd(r, heads, share)]
    base = zlib.crc32(f"{i}/{heads}".encode()) % 100000 + seed
    out = [Battle(lands[r["kind"]], mine, foes, plan.limit(r), r["kind"] == "hold", style, base + g).run() for g in range(games)]
    won = [o for o in out if o[0] > 0]
    return (len(won) / games, sum(o[0] for o in out) / games, sum(o[1] for o in won or out) / len(won or out) / FPS, sum(o[2] == "시간" for o in out))


def _one(job):
    return job, fights(WORK["plan"], WORK["lands"], *job)


def spread(plan, lands, work, jobs):
    """프로세스 둘에 나눠 돌린다."""
    WORK.update(plan=plan, lands=lands)
    with multiprocessing.get_context("fork").Pool(CORES) as pool:
        yield from pool.imap_unordered(work, jobs, chunksize=1)


def crews(plan):
    """재 볼 인원. 1명, 2명, 가운데, 가득."""
    n = plan.people
    return sorted({1, min(2, n), (n + 2) // 2, n})


def measure(plan, lands, games=GAMES, heads=None, only=None):
    """{(라운드, 인원, 방식): 결과}."""
    jobs = [(i, h, style, games) for i in (only or range(len(plan.rounds))) for h in heads or crews(plan) for style in ("good", "plain")]
    return {job[:3]: result for job, result in spread(plan, lands, _one, jobs)}


def tally(plan, found):
    """인원마다 끝까지 깨는 비율과 걸리는 분. 한 라운드의 비율은 판 수가 적어 0 과 1 로 튀니 조금 눌러 쓴다."""
    out = {}
    for h in sorted({k[1] for k in found}):
        rows = {s: [found[i, h, s] for i in range(len(plan.rounds))] for s in ("good", "plain")}
        chance = {s: math.prod((r[0] * GAMES + .1) / (GAMES + .2) for r in rows[s]) for s in rows}
        waits = plan.clock["first"] + (len(plan.rounds) - 1) * plan.clock["gap"] + len(plan.rounds) * plan.clock["ready"]
        out[h] = {**chance, "minutes": (sum(r[2] for r in rows["good"]) + waits * TIMER / FPS) / 60}
    return out


def judge(plan, found):
    """모자란 것들."""
    bad, last = [], len(plan.rounds) - 1
    label = lambda i: "final" if i == last else f"rounds {i + 1}번째"
    for h, row in tally(plan, found).items():
        weak = sorted(range(last + 1), key=lambda i: found[i, h, "good"][:2])[:3]
        if row["good"] < CLEAR[0]:
            bad.append(f"{h}명: 컨트롤을 잘해도 끝까지 깨는 비율이 {row['good']:.0%} 입니다({CLEAR[0]:.0%} 넘어야 합니다). "
                       f"{', '.join(label(i) for i in weak)} 이(가) 가장 어렵습니다. share 를 줄이거나 --tune 을 돌리세요".replace("이(가)", "쪽이"))
        if row["plain"] > PLAIN:
            bad.append(f"{h}명: 어택땅만 해도 {row['plain']:.0%} 가 끝까지 깹니다({PLAIN:.0%} 까지입니다). 너무 쉽습니다. share 를 올리세요")
        if not LENGTH[0] <= row["minutes"] <= LENGTH[1]:
            bad.append(f"{h}명: 한 판이 {row['minutes']:.0f}분입니다. {LENGTH[0]}~{LENGTH[1]}분이어야 합니다. rounds 의 수와 clock.gap 을 고치세요")
        held = [found[i, h, "good"][2] for i, r in enumerate(plan.rounds) if r["kind"] == "hold"]
        if sum(held) / len(held) < HOLD:
            bad.append(f"{h}명: 디펜스 판의 싸움이 평균 {sum(held) / len(held):.0f}초입니다. {HOLD}초 넘게 늘리세요. 두 종류가 섞인 적이나 단단한 적을 넣고, foe 를 길목에서 더 멀리 두세요")
        told = sum(found[i, h, "plain"][0] <= .5 for i in range(last + 1)) / (last + 1)
        if told < TELL:
            bad.append(f"{h}명: 어택땅으로 못 넘기는 라운드가 {told:.0%} 뿐입니다({TELL:.0%} 넘어야 합니다). 거리나 자리로 이득을 보는 대진을 늘리세요")
    for (i, h, style), (won, _score, seconds, late) in sorted(found.items()):
        if style != "good":
            continue
        if won < ROUND:
            bad.append(f"{label(i)} {h}명: 컨트롤을 잘해도 {won:.0%} 만 넘깁니다({ROUND:.0%} 넘어야 합니다)" + (f". 시간 초과가 {late}판입니다" if late else "") + ". share 를 줄이세요")
        if seconds > BUSY:
            bad.append(f"{label(i)} {h}명: 싸움이 평균 {seconds:.0f}초입니다. {BUSY}초 안으로 줄이세요. 적을 줄이거나 때리는 힘이 센 유닛을 주세요")
        if seconds < BRIEF:
            bad.append(f"{label(i)} {h}명: 싸움이 {seconds:.0f}초 만에 끝납니다. {BRIEF}초 넘게 늘리세요")
        if i == last and seconds < BOSS:
            fast = max(plan.specs[u]["speed"] for u in plan.rounds[i]["foes"])
            slow = min(plan.specs[u]["speed"] for _w, kit in plan.kits(plan.rounds[i], h) for u in kit)
            bad.append(f"final {h}명: 마지막 싸움이 {seconds:.0f}초 만에 끝납니다. {BOSS}초 넘게 버텨야 합니다. 체력만 올리면 --tune 이 비율을 도로 내립니다. "
                       + (f"보스(속도 {fast})가 우리({slow})보다 빠르니 더 빠른 유닛을 주거나 느린 보스로 바꾸세요" if fast > slow else "보스의 피해를 낮추거나, 우리보다 사거리가 짧은 보스로 바꾸고 다시 --tune 하세요"))
    return bad


# --- 적의 수 맞추기 ---

def target(plan, i):
    """그 라운드가 끝났을 때 남아 있어야 할 우리 체력. 처음은 넉넉하고 뒤로 갈수록 빠듯하다."""
    last = len(plan.rounds) - 1
    return .6 - .28 * i / last


def _fit(job):
    i, heads = job
    plan, lands = WORK["plan"], WORK["lands"]
    even, low, high = heads / plan.people, .12, 6.

    def ok(k):
        if sum(n for _u, n, _hp in plan.crowd(plan.rounds[i], heads, even * k)) > MOST:
            return False
        won, score, seconds, _late = fights(plan, lands, i, heads, "good", 8, even * k, 7000)
        return won == 1 and score >= target(plan, i) and seconds <= BUSY * .7
    if ok(1.):
        low = 1.
    else:
        high = 1.
    for _ in range(6):
        k = math.sqrt(low * high)
        low, high = (k, high) if ok(k) else (low, k)
    for _ in range(4):                       # 다른 씨앗으로 다시 재서 아슬아슬하면 조금 줄인다
        if fights(plan, lands, i, heads, "good", 18, even * low, 9000)[0] >= .97:
            break
        low *= .92
    return job, round(even * low, 3)


def tune(plan, lands, tell=print, only=None):
    """라운드마다, 사람 수마다 알맞은 share 를 찾는다."""
    rounds = only or range(len(plan.rounds))
    found, jobs = {}, [(i, h) for i in rounds for h in range(1, plan.people + 1)]
    for n, (job, share) in enumerate(spread(plan, lands, _fit, jobs), 1):
        found[job] = share
        if n % 20 == 0 or n == len(jobs):
            tell(f"  {n}/{len(jobs)}")
    return {i: [found[i, h] for h in range(1, plan.people + 1)] for i in rounds}


def settle(row, shares):
    """맞춘 결과를 라운드에 적는다. 적이 한 종류면 foes 를 사람이 가득 찼을 때의 수로 고쳐 읽기 쉽게 한다."""
    if len(row["foes"]) == 1:
        (unit, n), = row["foes"].items()
        full = max(1, min(90, round(n * shares[-1])))
        row["foes"], shares = {unit: full}, [round(max(.01, s * n / full), 3) for s in shares]
    row["share"] = shares


def table(plan, found):
    lines = ["라운드  인원  컨트롤(승률 점수 초)   어택땅(승률)   적"]
    for i, r in enumerate(plan.rounds):
        for h in sorted({k[1] for k in found if k[0] == i}):
            g, p = found[i, h, "good"], found[i, h, "plain"]
            foes = " ".join(f"{u}{n}" + (f"({hp}%)" if hp < 100 else "") for u, n, hp in plan.crowd(r, h))
            mine = " ".join(f"{u}{n}" for u, n in plan.ours(r, h).items())
            lines.append(f"{i + 1:4}{'컨' if r['kind'] == 'field' else '디'} {h:4}명  {g[0]:4.0%} {g[1]:+.2f} {g[2]:4.0f}초   {p[0]:4.0%}   {mine} / {foes}")
    return "\n".join(lines)
