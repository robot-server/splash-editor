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
from kinds import several, squad, unit_facts
from rules import CLOCK, TICK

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
    if name in UNITS["speed"]:
        return UNITS["speed"][name]
    if stats[name]["move_control"] == 2 or name in unit_facts.BORN_FAST or unit_facts.building(name):
        return unit_facts.pace(name) or 0
    return stats[name]["speed"] / 256


def gait(d, stats):
    """말의 속도."""
    return max(pace(d["runner"], stats) * 1.5, 3.33) if d.get("swift") else pace(d["runner"], stats)


def gun(name, stats, air=False):
    """(피해, 사거리 픽셀, 간격 프레임, 피해 종류). 포탑이 따로인 유닛은 포탑의 것."""
    row, by = stats[name], {v["id"]: v for v in stats.values()}
    row = by.get(row["subunit1"], row) if row["subunit1"] in by else row
    k = "air" if air else "ground"
    if not row[k + "_damage"]:               # 리버와 캐리어의 무기는 스캐럽과 인터셉터에 있다
        g = unit_facts.gun(name, k)
        return (g["damage"] * g["hits"], g["range"], g["cooldown"], g["type"]) if g else (0, 0, 22, 0)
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
    left = dict(m["mix"]) if isinstance(m["mix"], dict) else {t: 0 for t in several(u["types"])}
    for _ in range(m["count"] if m["mix"] == "random" else 0):
        left[rng.choice(list(left))] += 1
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
    shots = hits(u["hero"], u["target"], d, stats, stats[u["target"]]["flyer"])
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
    x, f, busy, plan, turn = 0.0, 0, 0, None, 0
    while f * 2 < m["limit"] * TICK * FPS * 2:
        beat = f // 2 % m["period"]
        if beat == 1 and f % 2 == 0:
            bad = m["waves"][turn % len(m["waves"])] if m["pick"] == "order" else h.rng.choice(m["waves"])
            turn += 1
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


def field(a):
    """몸이 들어갈 만한 땅인지 반 타일마다. 네모끼리 맞닿은 곳도 이어진 땅으로 본다."""
    w, h = a["size"][0] * 2 + 1, a["size"][1] * 2 + 1
    raw = [[terrain.inside(a["land"], x / 2, y / 2) >= 0 for x in range(w)] for y in range(h)]
    return [[all(0 <= y + q < h and 0 <= x + p < w and raw[y + q][x + p] for p, q in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))) for x in range(w)] for y in range(h)]


def brawl(m, d, stats, h, names, wipe=None, cap=400):
    """싸움 한 번. names 는 사람마다의 유닛. wipe 가 없으면 한 번 죽으면 끝(kite), 있으면 되살아나 다시 들어온다(raid). (깼나, 초, 사람마다 죽은 수)."""
    a, rng, foes_of = m["arena"], h.rng, several(m["units"]["foe"])
    land = field(a)
    mid = lambda p: [p[0] * 32 + 16, p[1] * 32 + 16]
    dry = lambda x, y, up=False: 0 <= x <= a["size"][0] * 32 and 0 <= y <= a["size"][1] * 32 if up else 0 <= int(y / 16) < len(land) and 0 <= int(x / 16) < len(land[0]) and land[int(y / 16)][int(x / 16)]
    kit = {}
    flies = {u: stats[u]["flyer"] for u in {*names, *foes_of}}
    for u in {*names, *foes_of}:
        _dmg, reach, cool, _k = gun(u, stats)
        if not _dmg or all(flies[v] for v in (foes_of if u in names else names)):
            _dmg, reach, cool, _k = gun(u, stats, True)
        kit[u] = pace(u, stats), reach, cool, 8 + max(stats[u]["body"][:2]) / 2
    blow = lambda p, q: 1 / hits(p, q, d, stats, flies[q]) if gun(p, stats, flies[q])[0] else 0
    hit = {(p, q): blow(p, q) for p in names for q in foes_of} | {(q, p): blow(q, p) for p in names for q in foes_of}
    fresh = lambda name, at: {"u": name, "x": mid(a["post"])[0] + rng.uniform(-40, 40) * (len(names) > 1), "y": mid(a["post"])[1] + rng.uniform(-40, 40) * (len(names) > 1),
                              "life": 1.0, "ready": at, "busy": at + int(h.see() * FPS), "think": 0, "way": (0, 0)}
    men, away, dead, foes, wave, f, t0 = [fresh(n, 0) for n in names], {}, [0] * len(names), [], 0, 0, 0
    while f < cap * FPS:
        beat = (f - t0) // 2
        if m["limit"] and beat >= m["limit"]:
            if m["win"] == "hold":
                return True, f / FPS, dead
            if wipe is None:
                return False, f / FPS, dead
            dead, wave, foes, t0 = [x + (i not in away) for i, x in enumerate(dead)], 0, [], f
            men, away = [fresh(n, f) for n in names], {}
        if wave < len(m["waves"]) and (not foes if m["waves"][wave]["at"] == "clear" else beat >= m["waves"][wave]["at"]):
            for k, den, n in m["waves"][wave]["foes"]:
                x, y = mid(a["dens"][den - 1])
                foes += [{"u": foes_of[k - 1], "x": x + rng.uniform(-24, 24) * (n > 1), "y": y + rng.uniform(-24, 24) * (n > 1), "life": 1.0, "ready": 0, "wind": 0} for _ in range(n)]
            wave += 1
        if not foes and wave == len(m["waves"]) and m["win"] == "kill":
            return True, f / FPS, dead
        for i in [i for i, at in away.items() if f >= at]:
            men[i] = fresh(names[i], f)
            del away[i]
        up = [e for i, e in enumerate(men) if i not in away]
        for me in up if foes else []:
            hv, reach, cool, body = kit[me["u"]]
            far = lambda e: math.hypot(e["x"] - me["x"], e["y"] - me["y"])
            if f >= me["busy"] and f >= me["think"]:
                near = min([e for e in foes if hit[me["u"], e["u"]]] or foes, key=far)
                fv, bite = kit[near["u"]][0], kit[near["u"]][1] + kit[near["u"]][3] + body
                gap, runs = far(near), hv > fv and reach > kit[near["u"]][1] + 16
                me["think"] = f + (8 if not h.slip(4) else 8 + int(h.see() * FPS))      # 딴 데를 보면 늦게 움직인다
                # 멈춰도 될 만큼 떨어져 있나. 서툴수록 거리를 잘못 본다. 튼튼하거나 도망쳐도 못 떼어 놓으면 서서 쏜다
                rest = min((far(e) for e in foes if e is not near or e["life"] > hit[me["u"], near["u"]] + .001), default=999)
                calm = rest + rng.gauss(0, h.err * 700) > bite + fv * 7 or not runs or me["life"] > .5 and hit[near["u"], me["u"]] < .1
                if gap <= reach + body + kit[near["u"]][3] + 6 and f >= me["ready"] and (calm or gap < bite + 8):
                    me["busy"], me["ready"] = f + 7, f + cool
                    if not h.slip(2.5):
                        near["life"] -= hit[me["u"], near["u"]]
                        me["life"] = 0 if me["u"] in unit_facts.DIES else me["life"]
                        if near["life"] <= .001:
                            foes.remove(near)
                            if not foes:
                                break
                elif not runs or calm and gap > reach + body:
                    me["way"] = ((near["x"] - me["x"]) / (gap or 1), (near["y"] - me["y"]) / (gap or 1)) if gap > reach + body else (0, 0)
                else:
                    # 열여섯 쪽 가운데, 쫓아오는 것들과의 틈이 가장 오래 남는 쪽으로 간다
                    best, close = -1e9, sorted(foes, key=far)[:8]
                    for j in range(16):
                        c, s = math.cos(j * math.tau / 16), math.sin(j * math.tau / 16)
                        score = 0.0
                        for t in (9, 20, 34):
                            x, y = me["x"] + c * hv * t, me["y"] + s * hv * t
                            if not dry(x, y, flies[me["u"]]):
                                score -= 150 / t * 9
                                break
                            left = min(math.hypot(e["x"] - x, e["y"] - y) for e in close) - fv * t * .6
                            score += min(left, 170) - (max(0, left - reach) * .8 if f >= me["ready"] - 8 else 0)
                        if score > best:
                            best, me["way"] = score, (c, s)
            if f >= me["busy"]:
                x, y = me["x"] + me["way"][0] * hv, me["y"] + me["way"][1] * hv
                if dry(x, y, flies[me["u"]]):
                    me["x"], me["y"] = x, y
        for i, e in enumerate(foes if up else []):
            fv, reach, cool, body = kit[e["u"]]
            prey = min([p for p in up if hit[e["u"], p["u"]]] or up, key=lambda p: (p["x"] - e["x"]) ** 2 + (p["y"] - e["y"]) ** 2)
            gap = math.hypot(e["x"] - prey["x"], e["y"] - prey["y"])
            if gap <= reach + body + kit[prey["u"]][3]:
                e["wind"] += 1
                if e["wind"] >= 5 and f >= e["ready"]:
                    e["ready"], e["wind"] = f + cool, 0
                    prey["life"] -= hit[e["u"], prey["u"]]
                    e["life"] = 0 if e["u"] in unit_facts.DIES else e["life"]
                    if prey["life"] <= .001:
                        who = next(k for k, p in enumerate(men) if p is prey)
                        if wipe is None:
                            return False, f / FPS, dead
                        dead[who] += 1
                        away[who] = f + int((WALK + h.see()) * FPS)
                        up = [p for p in up if p is not prey]
                        if not up:
                            if wipe == "reset":          # 모두 다시 들어와야 시작한다
                                foes, wave = [], 0
                                f = t0 = max(away.values())
                                men, away = [fresh(n, f) for n in names], {}
                            break
            elif fv:
                e["wind"] = 0
                e["x"] += (prey["x"] - e["x"]) / gap * fv + rng.uniform(-.4, .4)
                e["y"] += (prey["y"] - e["y"]) / gap * fv + rng.uniform(-.4, .4)
                for o in foes[max(0, i - 6):i]:          # 서로 겹치지 않는다
                    q = math.hypot(o["x"] - e["x"], o["y"] - e["y"])
                    if 0 < q < body * 1.6:
                        e["x"] += (e["x"] - o["x"]) / q * 2
                        e["y"] += (e["y"] - o["y"]) / q * 2
        if any(e["life"] <= 0 for e in foes):        # 터져서 같이 죽은 것
            foes = [e for e in foes if e["life"] > 0]
        for who, p in enumerate(men):
            if p["u"] in unit_facts.DIES and p["life"] <= 0 and who not in away:
                if wipe is None:
                    return not foes and wave == len(m["waves"]) and m["win"] == "kill", f / FPS, dead
                dead[who] += 1
                away[who] = f + int((WALK + h.see()) * FPS)
        f += 1
    return False, f / FPS, dead


def do_kite(m, d, stats, h):
    return brawl(m, d, stats, h, [m["units"]["hero"]])[:2]


def do_raid(m, d, stats, h, n, players):
    heroes = several(m["units"]["hero"])
    m = {**m, "waves": [{**w, "foes": squad(d, m, w, n)} for w in m["waves"]]}
    ok, sec, dead = brawl(m, d, stats, h, [heroes[i % len(heroes)] for i in sorted(h.rng.sample(range(players), n))], m["wipe"])
    return (sec if ok else 999) + WALK, dead


def do_gun(m, d, stats, h):
    a, u, foes = m["arena"], m["units"], several(m["units"]["foe"])
    _dmg, reach, cool, _k = gun(u["hero"], stats, True)
    post, ways = [a["post"][0] * 32, a["post"][1] * 32], []
    for path in a["paths"]:
        line = [[x * 32, y * 32] for x, y in path] + [post]
        legs = [math.dist(p, q) for p, q in zip(line, line[1:])]
        seen, s = [], 0
        while s < sum(legs) + 32:                # 길을 16픽셀마다 짚어 사거리 안인지 적어 둔다
            i, rest = 0, s
            while i < len(legs) - 1 and rest > legs[i]:
                rest, i = rest - legs[i], i + 1
            p, q, k = line[i], line[i + 1], rest / (legs[i] or 1)
            seen.append(math.dist([p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k], post) <= reach + 34)
            s += 16
        ways.append((sum(legs) - 60, seen))
    row = {f: (pace(f, stats), hits(u["hero"], f, d, stats, True), stats[f]["mechanical"]) for f in foes}
    flock, born, f, free, mana = [], 0, 0, int(h.see() * FPS), 200 if "Ghost)" not in u["hero"] else 250
    cost = m.get("energy", 999) if "Ghost" in u["hero"] else 999
    gap = m["gap"] * 2
    last = length(a["walk"]) / pace(u["walker"], stats) if "walker" in u else 1e9      # 시계가 다 걸어오는 프레임
    while True:
        if f >= last:
            return False, f / FPS
        if born < m["count"] and f >= min(gap, 36) + born * gap:
            k, way = m["line"][born % len(m["line"])] if m["pick"] == "order" else h.rng.choice(m["line"])
            v, shots, mech = row[foes[k - 1]]
            flock.append({"s": 0.0, "v": v, "left": shots, "all": shots, "mech": mech, "end": ways[way - 1][0], "seen": ways[way - 1][1], "held": False})
            born += 1
        for e in flock:
            e["s"] += 0 if e["held"] else e["v"]
            if e["s"] >= e["end"]:
                return False, f / FPS
        if f >= free:
            inr = [e for e in flock if e["seen"][int(e["s"] / 16)]]
            if inr:
                eta = lambda e: (e["end"] - e["s"]) / e["v"]
                e = min(inr, key=lambda e: (e["held"], eta(e)))
                if mana >= cost and e["mech"] and not e["held"] and eta(e) < FPS * 1.6 and len(inr) > 1:
                    e["held"], mana, free = True, mana - cost, f + int((h.act(2) * .8 + .3) * FPS)
                else:
                    first = e["left"] == e["all"]
                    if not h.slip(1 if e["held"] else 5 if first else 2):
                        e["left"] -= 1
                    aim = h.act(2) * .75 + .1 if e["left"] <= 0 or first else 0
                    free = f + max(cool, int(aim * FPS))
                    if e["left"] <= 0:
                        flock.remove(e)
        if born >= m["count"] and not flock:
            return True, f / FPS
        f += 1


SOLO = {"order": do_order, "pick": do_pick, "siege": do_siege, "kite": do_kite, "gun": do_gun}


def do_bays(m, d, stats, h, n, players):
    """모두가 함께. (초, 사람마다 죽은 수)."""
    gap, need = m["period"], m.get("need", 1)
    rng, v = h.rng, gait(d, stats) * FPS
    fly = [math.dist(p, m["nest"]) * 32 / (pace(m["units"]["raider"], stats) * FPS) for p in m["bays"][:n]]
    home = [math.dist(p, m["back"]) * 32 / v for p in m["bays"][:n]]
    off, dead, held, t = [[(0, h.see() + x, True)] for x in home], [0] * n, 0, 0.0      # 사람마다 자리를 비우는 때. True 면 걸어오는 중이다
    down, dash = [[] for _ in home], h.see_ * .6 + 40 / v      # 자리마다 떨어지는 때, 밖에서 자리로 뛰어드는 초
    step = 80 / v                            # 자리 밖으로 비키는 데 드는 초
    while held < need and t < 400:
        t += TICK
        if int(t / TICK) % gap == 0:
            i = rng.randrange(n)
            land = t + fly[i]
            down[i] = [x for x in down[i] if x > t - .2] + [land]
            if any(p[0] <= land <= p[1] for p in off[i]):      # 이미 밖이다. 지나가는 것을 보고 들어간다
                off[i].append((land, land + h.see() * .6 + step, False))
            elif h.slip(3) or h.see() + h.act() + step > fly[i]:
                dead[i] += 1
                off[i].append((land, land + 1.5 + home[i], True))
            else:                            # 닿기 조금 앞까지 서 있다가 비키고, 지나가면 돌아온다
                off[i].append((land - step - h.act() * .5, land + h.see() * .6 + step, False))
        off = [[p for p in row if p[1] > t] for row in off]
        out = [i for i, row in enumerate(off) if any(p[0] <= t for p in row)]
        held += not out
        # 한순간만 서면 되는 방에서는, 마지막 한 사람이 떨어지는 틈에 뛰어들면 끝난다
        if need == 1 and len(out) == 1 and not any(p[2] for p in off[out[0]]) and not any(t - .1 < x < t + dash + .1 for x in down[out[0]]):
            return t + dash, dead
    return t, dead


def chase(h, v, sizes, box, cap=60):
    """마인을 달고 원을 그리며 도는 동안 몇 초를 버티나. 마인은 OpenBW 의 규칙대로 9프레임마다 내 자리(조금 앞)로 뛰고, 그때 30픽셀 안이면 터진다. 게임에서 잰 값이 아니다."""
    w, t_, rng = [max(8, s * 16 - 12) for s in sizes], 2 * math.pi, h.rng
    r, a, want, mine, goal, nxt, tick = [w[0] * .7, 0.0], math.pi / 2, math.pi / 2, [0.0, 0.0], [0.0, 0.0], 0, rng.randrange(9)
    for f in range(int(cap * FPS)):
        if f >= nxt:
            nxt = f + max(2, int(h.act() * .9 * FPS * (2 if h.slip(1) else 1)))
            c = math.atan2(r[1] / w[1], r[0] / w[0]) + t_ / 8
            want = math.atan2(w[1] * .8 * math.sin(c) - r[1], w[0] * .8 * math.cos(c) - r[0])
        d = (want - a + math.pi) % t_ - math.pi
        a += max(-.66, min(.66, d))          # 저글링은 한 프레임에 38도까지 돈다
        if abs(d) < 1.7:
            r = [max(-w[0], min(w[0], r[0] + math.cos(a) * v)), max(-w[1], min(w[1], r[1] + math.sin(a) * v))]
        g = math.dist(mine, goal)
        if g:
            mine = [p + (q - p) / g * min(16, g) for p, q in zip(mine, goal)]
        if f % 9 == tick:
            lead = int(math.dist(r, mine) / 32) * v
            goal = [r[0] + math.cos(a) * lead, r[1] + math.sin(a) * lead]
            dx = r[0] - box[0] - mine[0] - 7 if r[0] > mine[0] else mine[0] - 7 - r[0] - box[2]
            dy = r[1] - box[1] - mine[1] - 7 if r[1] > mine[1] else mine[1] - 7 - r[1] - box[3]
            if f > 24 and math.hypot(max(0, dx), max(0, dy)) <= 30:
                return f / FPS
    return cap


def dodge(d, stats) -> float:
    """보통 솜씨가 그 말로 마인을 달고 버티는 초. 어림이다."""
    m = next(m for m in d["rooms"] if m["kind"] == "mine")
    side = [min(s[k] for s in m["arena"]["sides"]) for k in (2, 3)]
    return statistics.median(chase(Hand("보통", random.Random(i)), gait(d, stats), side, stats[d["runner"]]["body"]) for i in range(25))


def do_mine(m, d, stats, h, n, players):
    """마인 달고 버티기. 사람마다 얼마나 버티는지를 chase 로 뽑고, 막대가 나아가고 되돌아가는 것을 센다."""
    a, v, rng, step = m["arena"], gait(d, stats), h.rng, .25
    side = [min(s[k] for s in a["sides"]) for k in (2, 3)]
    life = [chase(h, v, side, stats[d["runner"]]["body"]) for _ in range(30)]
    rate = pace(m["units"]["walker"], stats) * FPS
    far, calm, cross = math.dist(*m["bar"]) * 32, m["calm"] * TICK, (side[0] + 2) * 32 / (v * FPS)
    back = [WALK + calm + h.see() for _ in range(n)]      # 줄에 놓이는 때
    boom, right = [x + .7 + rng.choice(life) for x in back], [x + h.see() + cross * .5 for x in back]
    dead, t, bar, held, beat = [0] * n, 0.0, 0.0, 0.0, back[0] + m["gaps"][0] * TICK
    while t < 400:
        t += step
        if t >= beat:                        # 절반은 그대로 있는 쪽이 나온다
            beat += rng.choice(m["gaps"]) * TICK
            right = [max(x, t + h.see() + h.act() + cross * rng.uniform(.3, 1)) if rng.random() < .5 else x for x in right]
        for i in range(n):
            if t >= boom[i]:
                dead[i] += 1
                back[i] = t + WALK + calm + h.see() + .5
                boom[i], right[i] = back[i] + .7 + rng.choice(life), back[i] + h.see() + cross * .5
        bar = min(far, bar + rate * step) if all(x <= t for x in right) else max(0, bar - rate * step)
        held = held + step if bar >= far - 80 and all(x <= t for x in back) else 0
        if held >= m["count"] * 12 * TICK:
            return t, dead
    return 999, dead


def do_sync(m, d, stats, h, n, players):
    need, rng = m["need"], h.rng
    pads, v = m["arena"]["pads"], gait(d, stats) * FPS
    grace, dead, t = m["grace"] * TICK, [0] * n, 4.0
    at, held = [0] * n, 0
    # 발판이 셋 이상이면 어디로 옮겨 갔는지부터 찾아야 한다
    find = 1 + .25 * (len(pads) - 2) * (m["pick"] == "random")
    while t < 400:
        held, turn = held if m["slip"] == "keep" else 0, [held * (m["slip"] == "keep") + 24 * TICK] * n
        start = held
        lost = None
        while held < need * TICK and lost is None:
            i = min(range(n), key=turn.__getitem__)
            held = turn[i]
            if held >= need * TICK:
                break
            turn[i] += rng.choice(m["gaps"]) * TICK
            to = (at[i] + 1) % len(pads) if m["pick"] == "order" else rng.choice([j for j in range(len(pads)) if j != at[i]])
            walk = max(0, math.dist(pads[at[i]], pads[to]) * 32 - 64) / v
            at[i] = to
            if h.slip(.8) or h.see() * find + h.act() * .8 + walk > grace:
                lost, at[i] = i, 0
                held += grace
        t += min(held, need * TICK) - start
        if lost is None:
            return t, dead
        dead[lost] += 1
        t += WALK + 2
    return t, dead


TEAM = {"bays": do_bays, "mine": do_mine, "sync": do_sync, "raid": do_raid}
UNSURE = ("mine",)                           # 게임에서 재지 못해 난이도로 거절하지 않는 종류. 알려 주기만 한다


# --- 한 판 ---

class Pool:
    """방마다 미리 해 본 결과. 한 판을 셈할 때 여기서 뽑는다. 함께 푸는 방은 남은 사람 수마다 처음 필요할 때 해 본다."""

    def __init__(self, d, stats, level, tries):
        self.d, self.stats, self.level, self.tries, self.got = d, stats, level, tries, {}

    def solo(self, m):
        if m["id"] not in self.got:
            h = Hand(self.level, random.Random(f"1:{self.level}:{m['id']}"))
            self.got[m["id"]] = [SOLO[m["kind"]](m, self.d, self.stats, h) for _ in range(self.tries)]
        return self.got[m["id"]]

    def team(self, m, n):
        if (m["id"], n) not in self.got:
            h = Hand(self.level, random.Random(f"2:{self.level}:{m['id']}:{n}"))
            self.got[m["id"], n] = [TEAM[m["kind"]](m, self.d, self.stats, h, n, self.d["players"]) for _ in range(max(8, self.tries // (12 if m["kind"] == "raid" and n > 1 else 4)))]
        return self.got[m["id"], n]


def play(d, mode, n, pool, rng, sure=False):
    """한 판. sure 면 재지 못한 방(UNSURE)에서는 아무도 안 죽는 것으로 친다. (어디까지 갔나, 탈출한 사람의 비율, 초, 한 사람이 가장 오래 기다린 초). 저마다 목숨이 있으면 몇 명이 떨어져도 나머지가 나간다."""
    fall, some = mode["fall"], mode.get("lives", 0)
    each = {"lives": some, "alone": some, "over": 1, "crew": 1 if n == 1 else 10 ** 6, "free": 10 ** 6, "pool": 0}[fall]
    lives, bank = [each] * n, some if fall == "pool" else 0
    clock, t, wait = mode["clock"], 6.0, 0.0
    end = clock * CLOCK * TICK if clock else 1e9

    def die(i, k=1):
        """참이면 판이 끝났다."""
        nonlocal bank
        lives[i] -= k if fall != "pool" else 0
        bank -= k if fall == "pool" else 0
        return k and (fall == "over" or fall == "pool" and bank <= 0 or fall == "lives" and lives[i] <= 0 or not any(x > 0 for x in lives) and fall != "pool")
    lives = [1] * n if fall == "pool" else lives
    for k, m in enumerate(d["rooms"], 1):
        t += 5.0
        alive, gift = [i for i in range(n) if lives[i] > 0], m.get("reward", {})

        def give(i):
            nonlocal bank, end
            lives[i] += gift.get("lives", 0) if fall in ("lives", "alone") else 0
            bank += gift.get("lives", 0) if fall == "pool" else 0
            end += gift.get("clock", 0) * CLOCK * TICK if clock else 0
        if m["kind"] in TEAM:
            used, dead = rng.choice(pool.team(m, len(alive)))
            if sure and m["kind"] in UNSURE:
                used, dead = min(used, 60), [0] * len(alive)
            if any(die(i, x) for i, x in zip(alive, rng.sample(dead, len(dead)))):
                return k, 0, min(t + used, end), wait
            t += used
            for i in alive if t <= end else []:
                give(i)
        else:
            lanes = n if m["kind"] == "siege" and not m.get("queue") else len(m["doors"])      # 함께 건너는 방은 줄을 안 선다
            free, line, tried = [t] * lanes, [(t, i) for i in alive], [0] * n
            while line:
                line.sort()
                came, i = line.pop(0)
                b = min(range(len(free)), key=free.__getitem__)
                begin = max(free[b], came) + WALK * .5
                wait, tried[i] = max(wait, begin - came), tried[i] + 1
                if begin > min(end, 14400):  # 아무도 못 깨는 방에서 영영 돌지 않게
                    return k, 0, min(end, 14400), wait
                ok, used = rng.choice(pool.solo(m))
                free[b] = begin + used + 1
                if ok:
                    if gift and (gift["when"] == "pass" or gift["when"] == "first" and tried[i] == 1 or isinstance(gift["when"], int) and used <= gift["when"] * TICK):
                        give(i)
                elif die(i):
                    return k, 0, free[b], wait
                elif lives[i] > 0:
                    line.append((free[b] + WALK, i))
            t = max(free)
        if t > end or not any(x > 0 for x in lives):
            return k, 0, min(t, end), wait
    return len(d["rooms"]) + 1, sum(x > 0 for x in lives) / n, t, wait


def half(d) -> int:
    return (d["players"] + 1) // 2


def measure(d, stats, tries=60, games=150):
    """방마다, 방식과 인원마다 잰 표. 혼자, 절반, 가득 찬 인원을 모두 본다."""
    sizes = sorted({1, half(d), d["players"]})
    out = {"rooms": {}, "runs": {}, "guess": {}, "sizes": sizes}
    for level in HANDS:
        pool = Pool(d, stats, level, tries)
        for m in d["rooms"]:
            if m["kind"] in SOLO:
                win = [s for ok, s in pool.solo(m) if ok]
                out["rooms"][m["id"], level] = {"pass": len(win) / tries, "sec": statistics.median(win or [s for _, s in pool.solo(m)])}
            else:
                row = {n: (statistics.median(t for t, _ in pool.team(m, n)), statistics.mean(sum(x) / n for _, x in pool.team(m, n))) for n in sizes}
                out["rooms"][m["id"], level] = {"team": row, "sec": row[half(d)][0]}
        for n in sizes:
            for mode in d["modes"]:
                for sure in (True, False) if any(m["kind"] in UNSURE for m in d["rooms"]) else (False,):
                    rng = random.Random(f"3:{level}:{n}:{mode['id']}")
                    got = [play(d, mode, n, pool, rng, sure) for _ in range(games)]
                    won = [g for g in got if g[1]]
                    row = {"win": statistics.mean(g[1] for g in got), "sec": statistics.median(g[2] for g in won or got), "wait": statistics.median(g[3] for g in got)}
                    out["guess" if sure is False else "runs"][level, n, mode["id"]] = row
                    out["runs"].setdefault((level, n, mode["id"]), row)
    return out


def report(d, t) -> str:
    out = ["방마다 (한 번에 깰 확률과 깰 때 걸리는 초. 함께 푸는 방은 인원마다 초와 한 사람이 죽는 수)"]
    for m in d["rooms"]:
        cells = []
        for level in HANDS:
            r = t["rooms"][m["id"], level]
            cells.append(f"{level} {r['pass']:4.0%} {r['sec']:4.0f}초" if "pass" in r else
                         f"{level} " + " ".join(f"{n}명 {'못 깸' if s > 900 else f'{s:.0f}초'}/{x:.1f}" for n, (s, x) in r["team"].items()))
        out.append(f"  {m['id']:10s} {m['kind']:6s} " + " | ".join(cells))
    out.append("한 사람이 끝까지 나갈 확률과 실제 분")
    for mode in d["modes"]:
        for level in HANDS:
            out.append(f"  {mode['id']}({mode['difficulty']}) {level}: " + "  ".join(f"{n}명 {t['guess'][level, n, mode['id']]['win']:4.0%} {t['guess'][level, n, mode['id']]['sec'] / 60:.1f}분" for n in t["sizes"]))
    return "\n".join(out)


# 난이도마다 한 사람이 끝까지 나갈 확률의 폭. 방식(modes)마다 고른다
BANDS = {"easy": {"서툰": (.45, 1), "보통": (.8, 1)}, "normal": {"보통": (.4, .95), "잘하는": (.7, 1)},
         "hard": {"보통": (.03, .55), "잘하는": (.3, .97)}, "brutal": {"보통": (0, .15), "잘하는": (.005, .6)}}
KNOB = {"order": ("count 나 walk 의 길이", "count"), "pick": ("limit, rounds, marks 의 수", "limit"), "siege": ("warn, period, waves", "warn"),
        "kite": ("waves 의 수, 시험장 넓이, 유닛 속도 차이, stats", "waves"), "gun": ("gap, count, paths 의 길이", "gap"), "bays": ("period, need, nest 의 거리", "period"),
        "sync": ("grace, gaps, need", "need"), "mine": ("sides 의 크기, gaps, bar 의 길이, count", "sides"), "raid": ("waves, stats, limit", "waves")}


def judge(d, t, notes=None) -> list[str]:
    """아예 못 깨는 것과, 고른 난이도에서 벗어난 것만 돌려준다. 나머지는 notes 에 알리기만 한다."""
    bad, eased, notes, party = [], [], notes if notes is not None else [], half(d)
    for m in d["rooms"]:
        where, easy = f"rooms[{m['id']}]({m['kind']})", KNOB[m["kind"]][0]
        good, mid, weak = (t["rooms"][m["id"], level] for level in ("잘하는", "보통", "서툰"))
        if "pass" in mid:
            eased.append(mid["pass"])
            if good["pass"] < .04:
                bad.append(f"{where}: 잘하는 사람도 못 깹니다({good['pass']:.0%}). 고칠 칸: {easy}")
            elif good["pass"] < min(weak["pass"], mid["pass"]) - .08:
                bad.append(f"{where}: 잘하는 사람이 더 못 깹니다. 손이 아니라 운으로 갈리는 자리입니다. 고칠 칸: {easy}. 적을 줄이세요. 멀리 옮기면 더 나빠지기도 합니다")
            elif weak["pass"] > .97:
                notes.append(f"{where}: 서툰 사람도 {weak['pass']:.0%} 깹니다. 시험이 아니라 지나가는 방입니다. 쉬어 가는 방이 아니면 {easy} 을 고치세요")
            elif mid["pass"] < .25:
                notes.append(f"{where}: 보통 솜씨가 한 번에 깰 확률이 {mid['pass']:.0%} 입니다. 이 방에서 줄이 오래 막힙니다")
        elif m["kind"] in UNSURE:
            sec, dead = mid["team"][party]
            notes.append(f"{where}: 난이도를 못 쟀습니다. 마인은 게임에서 봐야 압니다. OpenBW 의 규칙으로 어림하면 보통 솜씨 {party}명이 " + (f"{sec:.0f}초에 깨고 한 사람이 {dead:.1f}번 죽습니다" if sec < 390 else "6분 안에 못 깹니다") + f". 고칠 칸: {easy}")
        else:
            for n, (sec, _dead) in good["team"].items():
                if sec > 390 and n == 1 and not d.get("headcount", True):
                    notes.append(f"{where}: 혼자면 잘하는 사람도 못 깹니다. 인원 보정을 꺼서 그렇습니다")
                elif sec > 390:
                    bad.append(f"{where}: {n}명일 때 잘하는 사람들도 못 깨거나 6분을 넘깁니다. 고칠 칸: {easy}")
            if mid["team"][party][0] < 8:
                notes.append(f"{where}: {party}명이 {mid['team'][party][0]:.0f}초 만에 끝냅니다. 모인 보람이 없습니다. 고칠 칸: {easy}")
    cut = len(eased) // 2
    if cut and statistics.mean(eased[-cut:]) > statistics.mean(eased[:cut]) + .05:
        notes.append(f"rooms: 뒤쪽 방이 앞쪽보다 쉽습니다(보통이 깰 확률 앞 {statistics.mean(eased[:cut]):.0%}, 뒤 {statistics.mean(eased[-cut:]):.0%}). 뒤로 갈수록 어려워지는 맵이면 차례를 바꾸세요")
    for mode in d["modes"]:
        name, run = f"modes[{mode['id']}]", lambda level, n: t["runs"][level, n, mode["id"]]
        for level, (lo, hi) in BANDS[mode["difficulty"]].items():
            for n in t["sizes"]:
                win = run(level, n)["win"]
                if lo - .005 <= win <= hi + .005:
                    continue
                # 혼자의 몫은 다 같이 싸우는 방의 적의 수로만 맞출 수 있다. 그런 방이 없거나 한 번 죽으면 끝이면 맞출 것이 없다
                fixed = n == 1 and (mode["fall"] in ("crew", "over") or not d.get("headcount", True) or all(m["kind"] != "raid" for m in d["rooms"]))
                (notes if fixed else bad).append(f"{name}: {mode['difficulty']} 인데 {level} 솜씨 {n}명일 때 한 사람이 끝까지 나갈 확률이 {win:.0%} 입니다({lo:.0%}~{hi:.0%}). "
                           + ("혼자의 몫은 적의 수로 맞출 수 없는 자리라 알리기만 합니다" if fixed else ("목숨이나 clock 을 늘리거나 가장 어려운 방을 쉽게" if win < lo else "목숨을 줄이거나 방을 어렵게") + " 하거나 difficulty 를 바꾸세요"))
        if t["guess"][("보통", party, mode["id"])] is not t["runs"][("보통", party, mode["id"])]:
            notes.append(f"{name}: 위의 판정은 마인 방에서 안 죽는 것으로 친 것입니다. 마인 방까지 어림하면 끝까지 나갈 확률이 " + ", ".join(f"{k} {t['guess'][k, party, mode['id']]['win']:.0%}" for k in ("보통", "잘하는")) + " 입니다")
        who = "보통" if run("보통", party)["win"] >= .05 else "잘하는"
        clock, got = mode["clock"] * CLOCK * TICK, run(who, party)["sec"]
        if clock > got * 3.5 and mode["fall"] != "free" and "clock" not in d.get("bend", {}):
            notes.append(f"{name}.clock: 시계는 실제 {clock / 60:.0f}분인데 {who} 사람들이 {got / 60:.1f}분이면 끝납니다. 재촉이 안 됩니다. 넉넉한 것이 뜻이면 그대로 두세요")
        notes.append(f"{name}: {party}명이 하면 {got / 60:.0f}분쯤, 가장 오래 기다리는 사람이 {run(who, party)['wait']:.0f}초쯤입니다")
    for n in t["sizes"] if d.get("headcount", True) else t["sizes"][1:]:
        if max(t["runs"]["잘하는", n, mode["id"]]["win"] for mode in d["modes"]) < .005:
            bad.append(f"한 판: {n}명이면 잘하는 사람도 끝까지 갈 길이 없습니다. clock 과 문의 수(doors), 가장 어려운 방을 보세요")
    return bad
