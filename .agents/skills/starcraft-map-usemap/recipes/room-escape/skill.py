"""솜씨 셋으로 방마다 시험을 여러 번 쳐 보고, 한 판이 끝까지 가는지 셈한다. 게임을 돌린 값이 아니라 손의 빠르기로 어림한 값이다.

손은 세 수로 나타낸다: 보고 알아차리는 초, 키나 클릭 하나에 드는 초, 하나마다 틀릴 확률.
"""
from __future__ import annotations

import json
import math
import os
import random
import statistics

import terrain
from kinds import KINDS
from rules import CLOCK, TICK, scale

HANDS = {"서툰": (.50, .38, .055), "보통": (.34, .25, .022), "잘하는": (.25, .16, .008)}
FPS = 23.81
SIEGE = 60                                   # 시즈로 바꾸거나 푸는 프레임. 재지 못한 값이라 test_recipe.py 가 40~90 에서도 깨지는지 본다
TURN = 10                                    # 시즈를 누르고 시즈 상태로 세어질 때까지. 포탑을 돌리면 바로 바뀐다(OpenBW)
WALK = 3.0                                   # 되살아난 곳에서 칸까지 가는 초
with open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "data", "units.json"), encoding="utf-8") as f:
    UNITS = json.load(f)
FACTOR = {1: {1: .5, 2: .75, 3: 1}, 2: {1: 1, 2: .5, 3: .25}}


class Hand:
    def __init__(self, name, rng):
        (self.see_, self.act_, self.err), self.rng = HANDS[name], rng

    def see(self):
        return self.see_ * self.rng.lognormvariate(0, .22)

    def act(self, n=1):
        return sum(self.act_ * self.rng.lognormvariate(0, .25) for _ in range(n))

    def slip(self, times=1.0):
        return self.rng.random() < self.err * times


def pace(name, stats):
    return UNITS["speed"].get(name, stats[name]["speed"] / 256)


def gun(name, stats, air=False):
    """(피해, 사거리 픽셀, 간격 프레임, 피해 종류). 포탑이 따로인 유닛은 포탑의 것."""
    row, by = stats[name], {v["id"]: v for v in stats.values()}
    row = by.get(row["subunit1"], row) if row["subunit1"] in by else row
    k = "air" if air else "ground"
    return row[k + "_damage"] * max(1, row[k + "_hits"]), row[k + "_range"], row["ground_cooldown"] or 22, row[k + "_dmg_type"]


def hits(hero, foe, d, stats, air=False):
    """몇 대 맞으면 죽나."""
    dmg, _r, _c, sort = gun(hero, stats, air)
    s = {**stats[foe], **d["stats"].get(foe, {})}
    if not dmg:
        return 99
    left, n = s["shields"], 0
    hp = s["hp"]
    while hp > 0 and n < 99:
        n += 1
        over = max(0, dmg - left)
        left = max(0, left - dmg)
        hp -= max(.5, (over - s["armor"]) * FACTOR.get(sort, {}).get(stats[foe]["size"], 1)) if over else 0
    return n


def length(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) * 32


# --- 방마다 한 번 해 보기: (깼나, 초) ---

def do_order(m, d, stats, h):
    rng, a, u = h.rng, m["arena"], m["units"]
    left = {t: 0 for t in u["types"]}
    for _ in range(m["count"]):
        left[rng.choice(u["types"])] += 1
    fill = m["count"] * TICK
    limit = length(a["walk"]) / pace(u["walker"], stats) / FPS
    t = h.see() + h.act() + .15 * len(left)   # 무엇이 몇인지 보고 건물을 고른다
    for kind in [k for k in left if left[k]]:
        t += .18 + h.see() * .5               # 다음 종류로 옮겨 간다
        for _ in range(left[kind]):
            t += h.act() * .62
            if h.slip(.5) and rng.random() < .5:
                return False, fill + t        # 이미 다 뽑은 종류를 눌렀다
        if h.slip(1.6):
            return False, fill + t            # 하나 더 눌렀다
    return t <= limit, fill + min(t, limit)


def do_pick(m, d, stats, h):
    a, u, t = m["arena"], m["units"], h.see()
    twin, k = stats[u["target"]]["flingy"] == stats[u["decoy"]]["flingy"], len(a["marks"])
    shots = hits(u["hero"], u["target"], d, stats)
    cool = gun(u["hero"], stats)[2] / FPS
    for _ in range(m["rounds"]):
        look = h.rng.randint(1, k)
        t += .1 + (min(look, k - 1) * (h.act() * .7 + .1) if twin else h.see() * .7 + .05 * k)
        t += h.act(2) * .7 + .35 + (shots - 1) * cool
        if h.slip(1.2 if twin else 1.6):
            return False, t
    limit = m["limit"] * TICK
    return t <= limit, min(t, limit)


def do_siege(m, d, stats, h, siege=None):
    siege = siege or SIEGE
    a, v = m["arena"], pace(m["units"]["hero"], stats)
    line = [a["post"]] + [[z[0] + z[2] / 2, z[1] + z[3] / 2] for z in a["zones"]] + [a["finish"]]
    whole, marks = length(line), [length(line[:i + 1]) for i in range(len(line))]
    edge = [0] + [(marks[i] + marks[i + 1]) / 2 for i in range(1, len(marks) - 2)] + [whole - 96]
    zone = lambda x: next((i for i in range(1, len(edge)) if edge[i - 1] <= x < edge[i]), 0) if x > 64 else 0
    x, f, busy, plan = 0.0, 0, 0, None
    while f * 2 < m["limit"] * TICK * FPS * 2:
        beat = f // 2 % m["period"]
        if beat == 1 and f % 2 == 0:
            group = h.rng.choice((1, 2, 3, 3))
            bad = [i for i in range(1, len(a["zones"]) + 1) if group == 3 or i % 2 == group % 2]
            plan, boom = f + int((h.see() + h.act()) * FPS) + TURN, f + m["warn"] * 2
            lapse, held = h.slip(2), False
        if beat == 0:
            plan = None
        if plan:
            near = zone(x) in bad or zone(x + v * max(0, boom - f)) in bad
            if f >= plan and near and not lapse and not held and f < boom:
                held = True                  # 위험한 칸이면 시즈, 아니면 그 앞에 선다
                busy = boom + int(h.see() * FPS) + siege + max(0, plan + siege - boom) if zone(x) in bad else boom + int(h.see() * FPS)
            if f == boom:
                if zone(x) in bad and not held:
                    return False, f / FPS
                plan = None
        if f >= busy:
            x += v
        f += 1
        if x >= whole - 32:
            return True, (f + siege) / FPS
    return False, m["limit"] * TICK


def do_kite(m, d, stats, h):
    a, u, rng = m["arena"], m["units"], h.rng
    hv, fv = pace(u["hero"], stats), pace(u["foe"], stats)
    _dmg, reach, cool, _k = gun(u["hero"], stats)
    shots, body = hits(u["hero"], u["foe"], d, stats), 11 + max(stats[u["foe"]]["body"][:2])
    bite, life = gun(u["foe"], stats)[1] + body, hits(u["foe"], u["hero"], d, stats)
    land = [[terrain.inside(a["land"], x / 2, y / 2) for x in range(a["size"][0] * 2 + 1)] for y in range(a["size"][1] * 2 + 1)]

    def dry(x, y):
        i, j = int(x / 16), int(y / 16)
        return land[j][i] if 0 <= j < len(land) and 0 <= i < len(land[0]) else -9
    me = [a["post"][0] * 32 + 16, a["post"][1] * 32 + 16]
    foes = [[p[0] * 32 + 16, p[1] * 32 + 16, shots, 0] for p in a["dens"]]
    f, ready, stuck, think, way = 0, 0, int(h.see() * FPS), 0, (0, 0)
    while f < m["limit"] * 2:
        near = min(foes, key=lambda e: math.hypot(e[0] - me[0], e[1] - me[1]))
        gap = math.hypot(near[0] - me[0], near[1] - me[1])
        if f >= stuck and f >= think:
            think = f + (8 if not h.slip(4) else 8 + int(h.see() * FPS))      # 딴 데를 보면 늦게 움직인다
            # 멈춰도 될 만큼 떨어져 있나. 서툴수록 거리를 잘못 본다
            # 한 대에 죽는 놈은 쏘면 없어지므로 그다음 놈까지의 거리로 본다
            rest = min((math.hypot(e[0] - me[0], e[1] - me[1]) for e in foes if e is not near or e[2] > 1), default=999)
            calm = rest + rng.gauss(0, h.err * 700) > bite + fv * 7
            if f >= ready and gap <= reach + body + 6 and (calm or gap < bite + 8):
                stuck, ready = f + 7, f + cool
                if not h.slip(2.5):
                    near[2] -= 1
                    if near[2] <= 0:
                        foes.remove(near)
                        if not foes:
                            return True, (f + 7) / FPS
            else:
                # 열여섯 쪽 가운데, 쫓아오는 것들과의 틈이 가장 오래 남는 쪽으로 간다
                best = -1e9
                for i in range(16):
                    c, s = math.cos(i * math.tau / 16), math.sin(i * math.tau / 16)
                    score = 0.0
                    for t in (9, 20, 34):
                        x, y = me[0] + c * hv * t, me[1] + s * hv * t
                        if dry(x, y) < .5:
                            score -= 150 / t * 9
                            break
                        left = min(math.hypot(e[0] - x, e[1] - y) for e in foes) - fv * t * .6
                        score += min(left, 170) - (max(0, left - reach) * .8 if f >= ready - 8 else 0)
                    if score > best:
                        best, way = score, (c, s)
        if f >= stuck:
            x, y = me[0] + way[0] * hv, me[1] + way[1] * hv
            if dry(x, y) > .3:
                me = [x, y]
        for i, e in enumerate(foes):
            gap = math.hypot(e[0] - me[0], e[1] - me[1])
            if gap <= bite:
                e[3] += 1
                if e[3] >= 5:
                    e[3] = -20
                    life -= 1
                    if life <= 0:
                        return False, f / FPS
            else:
                e[3] = min(e[3], 0)
                e[0] += (me[0] - e[0]) / gap * fv + rng.uniform(-.4, .4)
                e[1] += (me[1] - e[1]) / gap * fv + rng.uniform(-.4, .4)
                for o in foes[:i]:           # 서로 겹치지 않는다
                    q = math.hypot(o[0] - e[0], o[1] - e[1])
                    if 0 < q < body * 1.4:
                        e[0] += (e[0] - o[0]) / q * 2
                        e[1] += (e[1] - o[1]) / q * 2
        f += 1
    return False, m["limit"] * TICK


def do_gun(m, d, stats, h):
    a, u = m["arena"], m["units"]
    v, line = pace(u["foe"], stats), [[x * 32, y * 32] for x, y in a["path"] + [a["post"]]]
    _dmg, reach, cool, _k = gun(u["hero"], stats, True)
    shots, post = hits(u["hero"], u["foe"], d, stats, True), line[-1]
    legs = [math.dist(p, q) for p, q in zip(line, line[1:])]
    whole = sum(legs) - 60

    def where(s):
        for (p, q), n in zip(zip(line, line[1:]), legs):
            if s <= n or q is line[-1]:
                return [p[0] + (q[0] - p[0]) * s / (n or 1), p[1] + (q[1] - p[1]) * s / (n or 1)]
            s -= n
    seen = [math.dist(where(i * 16), post) <= reach + 34 for i in range(int(whole / 16) + 2)]
    flock, born, f, free, mana = [], 0, 0, int(h.see() * FPS), 200 if "Ghost)" not in u["hero"] else 250
    cost = m.get("energy", 999) if "Ghost" in u["hero"] else 999
    gap = m["gap"] * 2
    while True:
        if born < m["count"] and f >= min(gap, 36) + born * gap:
            flock.append([0.0, shots, False])
            born += 1
        for e in flock:
            e[0] += 0 if e[2] else v
            if e[0] >= whole:
                return False, f / FPS
        if f >= free:
            inr = [e for e in flock if seen[int(e[0] / 16)]]
            if inr:
                e = max(inr, key=lambda e: (not e[2], e[0]))
                if mana >= cost and not e[2] and (whole - e[0]) / v < FPS * 1.6 and len(inr) > 1:
                    e[2], mana, free = True, mana - cost, f + int((h.act(2) * .8 + .3) * FPS)
                else:
                    if not h.slip(5 if not e[2] else 1):
                        e[1] -= 1
                    aim = h.act(2) * .75 + .1 if e[1] <= 0 or e[1] == shots - 1 else 0
                    free = f + max(cool, int(aim * FPS))
                    if e[1] <= 0:
                        flock.remove(e)
        if born >= m["count"] and not flock:
            return True, f / FPS
        f += 1


SOLO = {"order": do_order, "pick": do_pick, "siege": do_siege, "kite": do_kite, "gun": do_gun}


def do_bays(m, d, stats, h, n, players):
    """모두가 함께. (초, 사람마다 죽은 수)."""
    gap, need = scale(m["period"], players)[n - 1], scale(m["need"], players)[n - 1]
    rng, v = h.rng, pace(d["runner"], stats) * FPS
    fly = [math.dist(p, m["nest"]) * 32 / (pace(m["units"]["raider"], stats) * FPS) for p in m["bays"][:n]]
    home = [math.dist(p, m["back"]) * 32 / v for p in m["bays"][:n]]
    away, dead, held, t = [h.see() + x for x in home], [0] * n, 0, 0.0
    step = 80 / v                            # 자리 밖으로 비키는 데 드는 초
    while held < need and t < 400:
        t += TICK
        if int(t / TICK) % gap == 0:
            i = rng.randrange(n)
            if away[i] <= t:
                leave = h.see() + h.act() + step
                if h.slip(3) or leave > fly[i]:
                    dead[i] += 1
                    away[i] = t + fly[i] + 1.5 + home[i]
                else:
                    rng_out = t + fly[i] + h.see() * .6 + step
                    away[i] = max(away[i], rng_out)
        held += all(x <= t for x in away)
    return t, dead


def do_sync(m, d, stats, h, n, players):
    need, rng = scale(m["need"], players)[n - 1], h.rng
    (ax, ay), (bx, by) = m["arena"]["pads"]
    walk = max(0, math.hypot(ax - bx, ay - by) * 32 - 64) / (pace(d["runner"], stats) * FPS)
    grace, dead, t = m["grace"] * TICK, [0] * n, 4.0
    while t < 400:
        held, turn = 0, [24 * TICK] * n
        lost = None
        while held < need * TICK and lost is None:
            i = min(range(n), key=turn.__getitem__)
            held = turn[i]
            if held >= need * TICK:
                break
            turn[i] += rng.choice(m["gaps"]) * TICK
            if h.slip(.8) or h.see() + h.act() * .8 + walk > grace:
                lost = i
                held += grace
        t += min(held, need * TICK)
        if lost is None:
            return t, dead
        dead[lost] += 1
        t += WALK + 2
    return t, dead


TEAM = {"bays": do_bays, "sync": do_sync}


# --- 한 판 ---

def pools(d, stats, level, tries, seed=1):
    """칸 하나를 여러 번 해 본 결과. 한 판을 셈할 때 여기서 뽑는다."""
    out = {}
    for m in d["rooms"]:
        if m["kind"] in SOLO:
            h = Hand(level, random.Random(f"{seed}:{level}:{m['id']}"))
            out[m["id"]] = [SOLO[m["kind"]](m, d, stats, h) for _ in range(tries)]
    return out


def play(d, stats, level, n, pool, rng, mode="lives"):
    """한 판. (어디까지 갔나, 탈출한 사람의 비율, 초, 한 사람이 가장 오래 기다린 초). 목숨제에서는 몇 명이 떨어져도 나머지가 나간다."""
    players, h = d["players"], Hand(level, rng)
    lives = [scale(d["lives"], players)[n - 1] if mode == "lives" else 1 if mode == "coin" else 10 ** 6] * n
    end, t, wait = scale(d["clock"], players)[n - 1] * CLOCK * TICK, 6.0, 0.0
    for k, m in enumerate(d["rooms"], 1):
        t += 5.0
        alive = [i for i in range(n) if lives[i] > 0]
        if m["kind"] in TEAM:
            used, dead = TEAM[m["kind"]](m, d, stats, h, len(alive), players)
            t += used
            for i, x in zip(alive, dead):
                lives[i] -= x
        else:
            free, line = [t] * len(m["doors"]), [(t, i) for i in alive]
            while line:
                line.sort()
                came, i = line.pop(0)
                b = min(range(len(free)), key=free.__getitem__)
                begin = max(free[b], came) + WALK * .5
                wait = max(wait, begin - came)
                if begin > end:              # 아무도 못 깨는 방에서 영영 돌지 않게
                    return k, 0, end, wait
                ok, used = rng.choice(pool[m["id"]])
                free[b] = begin + used + 1
                if not ok:
                    lives[i] -= 1
                    if mode == "coin":
                        return k, 0, free[b], wait
                    if lives[i] > 0:
                        line.append((free[b] + WALK, i))
            t = max(free)
        if t > end or not any(x > 0 for x in lives) or mode == "coin" and min(lives) < 1:
            return k, 0, min(t, end), wait
    return len(d["rooms"]) + 1, sum(x > 0 for x in lives) / n, t, wait


def measure(d, stats, tries=60, games=150):
    """방마다, 인원마다 잰 표."""
    top = d["players"]
    sizes = sorted({1, 2, (top + 1) // 2, top} & set(range(1, top + 1)))
    out = {"rooms": {}, "runs": {}, "sizes": sizes}
    for level in HANDS:
        pool = pools(d, stats, level, tries)
        for m in d["rooms"]:
            if m["kind"] in SOLO:
                got = pool[m["id"]]
                win = [s for ok, s in got if ok]
                out["rooms"][m["id"], level] = {"pass": len(win) / len(got), "sec": statistics.median(win or [s for _, s in got])}
            else:
                h, row = Hand(level, random.Random(f"2:{level}:{m['id']}")), {}
                for n in sizes:
                    got = [TEAM[m["kind"]](m, d, stats, h, n, top) for _ in range(max(8, tries // 4))]
                    row[n] = (statistics.median(t for t, _ in got), statistics.mean(sum(x) / n for _, x in got))
                out["rooms"][m["id"], level] = {"team": row, "sec": row[top][0]}
        for n in sizes:
            for mode in ("lives", "one", "coin") if level != "서툰" else ("lives",):
                rng = random.Random(f"3:{level}:{n}:{mode}")
                got = [play(d, stats, level, n, pool, rng, mode) for _ in range(games)]
                won = [g for g in got if g[1]]
                out["runs"][level, n, mode] = {"win": statistics.mean(g[1] for g in got), "sec": statistics.median(g[2] for g in won or got), "wait": statistics.median(g[3] for g in got)}
    return out


def report(d, t) -> str:
    out = ["방마다 (한 번에 깰 확률, 깰 때 걸리는 초)"]
    for m in d["rooms"]:
        cells = []
        for level in HANDS:
            r = t["rooms"][m["id"], level]
            cells.append(f"{level} {r['pass']:4.0%} {r['sec']:4.0f}초" if "pass" in r else
                         f"{level} " + " ".join(f"{n}명 {s:.0f}초/{x:.1f}죽음" for n, (s, x) in r["team"].items()))
        out.append(f"  {m['id']:10s} {m['kind']:6s} " + " | ".join(cells))
    out.append("한 사람이 끝까지 나갈 확률과 실제 분 (목숨제)")
    for level in HANDS:
        out.append(f"  {level}: " + "  ".join(f"{n}명 {t['runs'][level, n, 'lives']['win']:4.0%} {t['runs'][level, n, 'lives']['sec'] / 60:.1f}분" for n in t["sizes"]))
    top = t["sizes"][-1]
    out.append(f"  가장 오래 기다린 사람 {t['runs']['보통', top, 'lives']['wait']:.0f}초({top}명, 보통). "
               f"잘하는 {top}명: 한 명만 {t['runs']['잘하는', top, 'one']['win']:.0%}, 아무도 안 죽기 {t['runs']['잘하는', top, 'coin']['win']:.1%}")
    return "\n".join(out)


LIMITS = {"보통 칸": (.3, .93), "서툰 칸": (0, .82), "보통 한 판": (.45, .98), "서툰 한 판": (0, .7), "잘하는 한 판": (.8, 1), "기다림": 200, "시계": 2.5, "분": (5, 25)}
KNOB = {"order": ("count 나 walk 의 길이", "count"), "pick": ("limit, rounds, marks 의 수", "limit"), "siege": ("warn, period", "warn"),
        "kite": ("dens 의 수, 시험장 넓이, 유닛 속도 차이", "dens"), "gun": ("gap, count, path 의 길이", "gap"), "bays": ("period, need, nest 의 거리", "period"),
        "sync": ("grace, gaps, need", "need")}


def near(row):
    """화면에 보이는 % 와 견주는 값을 같게 한다."""
    return {**row, "pass": round(row["pass"], 2)} if "pass" in row else row


def judge(d, t) -> list[str]:
    bad, eased = [], []
    for m in d["rooms"]:
        where, easy = f"rooms[{m['id']}]({m['kind']})", KNOB[m["kind"]][0]
        mid = near(t["rooms"][m["id"], "보통"])
        if "pass" in mid:
            lo, hi = LIMITS["보통 칸"]
            weak = near(t["rooms"][m["id"], "서툰"])["pass"]
            eased.append(mid["pass"])
            if mid["pass"] < lo:
                bad.append(f"{where}: 너무 어렵습니다. 보통 솜씨가 한 번에 깰 확률 {mid['pass']:.0%} ({lo:.0%} 이상). 고칠 칸: {easy}")
            elif t["rooms"][m["id"], "잘하는"]["pass"] < min(weak, mid["pass"]) - .06:
                bad.append(f"{where}: 잘하는 사람이 더 못 깹니다. 손이 아니라 운으로 갈리는 자리입니다. 고칠 칸: {easy}. 적을 줄이세요. 멀리 옮기면 더 나빠지기도 합니다")
            elif mid["pass"] > hi or weak > LIMITS["서툰 칸"][1]:
                bad.append(f"{where}: 너무 쉽습니다. 보통 {mid['pass']:.0%} ({hi:.0%} 이하), 서툰 {weak:.0%} ({LIMITS['서툰 칸'][1]:.0%} 이하). 고칠 칸: {easy}")
        else:
            for n, (sec, dead) in mid["team"].items():
                if not 6 <= sec <= 110:
                    bad.append(f"{where}: {n}명일 때 {sec:.0f}초 걸립니다(6~110초). 고칠 칸: {easy}")
                if dead > 2.5:
                    bad.append(f"{where}: {n}명일 때 한 사람이 평균 {dead:.1f}번 죽습니다(2.5번까지). 고칠 칸: {easy}")
            if t["rooms"][m["id"], "서툰"]["team"][1][1] < .05:
                bad.append(f"{where}: 혼자 하면 서툰 사람도 안 죽습니다. 고칠 칸: {easy}")
    half = len(eased) // 2
    if half and statistics.mean(eased[-half:]) > statistics.mean(eased[:half]) + .05:
        bad.append(f"rooms: 뒤쪽 방이 앞쪽보다 쉽습니다(보통이 깰 확률 앞 {statistics.mean(eased[:half]):.0%}, 뒤 {statistics.mean(eased[-half:]):.0%}). 차례를 바꾸거나 뒤쪽을 어렵게 하세요")
    for level, how in (("보통", "lives, clock 을 늘리거나 가장 어려운 방을 쉽게 하세요"), ("서툰", ""), ("잘하는", "clock 이 모자라는지 보세요")):
        lo, hi = LIMITS[level + " 한 판"]
        for n in t["sizes"]:
            win = round(t["runs"][level, n, "lives"]["win"], 2)
            if not lo <= win <= hi:
                bad.append(f"한 판: {level} 솜씨 {n}명일 때 한 사람이 끝까지 나갈 확률 {win:.0%} ({lo:.0%}~{hi:.0%}). {how if win < lo else 'lives 를 줄이거나 방을 어렵게 하세요'}")
    top = t["sizes"][-1]
    for n in (1, top):
        lo, hi = LIMITS["분"]
        got = t["runs"]["보통", n, "lives"]["sec"] / 60
        clock = scale(d["clock"], d["players"])[n - 1] * CLOCK * TICK / 60
        if clock > got * LIMITS["시계"]:
            bad.append(f"clock: {n}명일 때 시계가 실제 {clock:.1f}분인데 보통 {got:.1f}분이면 끝납니다({LIMITS['시계']}배까지). 시계가 있으나 마나입니다. {int(got * 2 * 60 / CLOCK / TICK) // 10 * 10} 쯤으로 줄이세요")
        if not (lo if n > 1 else 2.5) <= got <= hi:
            bad.append(f"한 판: 보통 {n}명이 {got:.1f}분 걸립니다({lo if n > 1 else 2.5}~{hi}분). 방 수나 칸(doors) 수를 바꾸세요")
    if t["runs"]["보통", top, "lives"]["wait"] > LIMITS["기다림"]:
        bad.append(f"한 판: {top}명일 때 한 사람이 {t['runs']['보통', top, 'lives']['wait']:.0f}초를 기다립니다({LIMITS['기다림']}초까지). 오래 걸리는 방의 doors 와 booths 를 늘리세요")
    if t["runs"]["잘하는", top, "coin"]["win"] > .5:
        bad.append(f"한 판: 아무도 안 죽기를 잘하는 {top}명이 절반 넘게 깹니다. 도전이 아닙니다. 방을 어렵게 하세요")
    return bad
