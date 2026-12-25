"""섬마다 솜씨와 사람 수를 바꿔 가며 깰 수 있는지 셈한다. 게임을 돌리는 것이 아니라 어림이다.

시간은 트리거 한 바퀴(약 0.084초, 게임 2프레임)로 잰다. 유닛 체력과 공격은 stages.json 과
설치본 값을 쓰고, 속도와 행동 규칙은 아래 표와 함수에 적었다. 섬 하나를 푸는 함수는
모두 (이겼나, 상자를 챙겼나, 쓴 보급, 걸린 바퀴) 를 낸다.
"""
from __future__ import annotations

import math
import random

import rules

TICKS_PER_COUNT = 8                          # 화면 시계 1 이 8 바퀴다
# 바퀴마다 가는 타일. 픽셀/프레임 x 2 / 32
SPEED = {"Zerg Zergling": .343, "Terran Civilian": .25, "Terran Vulture": .41, "Terran Ghost": .25,
         "Terran Marine": .25, "Devouring One (Zergling)": .343, "Zerg Hydralisk": .23, "Protoss Shuttle": .277,
         "Protoss Zealot": .25, "Zerg Ultralisk": .32}
DEFAULT_SPEED = .25
# react: 보고 움직이기까지, slip: 한 번 할 때 실수할 확률, forget: 외울 것 하나마다 헷갈릴 확률
SKILLS = {
    "서툼": {"react": 9, "slip": .16, "forget": .07, "aim": 3.4},
    "보통": {"react": 6, "slip": .07, "forget": .03, "aim": 2.2},
    "능숙": {"react": 4, "slip": .02, "forget": .01, "aim": 1.2},
}
REFILL_TRIP = 16                             # 무전병을 눌러 발판에 올리는 데 드는 바퀴


class World:
    """섬 하나를 한 번 푸는 동안의 조건."""

    def __init__(self, game, stats, stage, party, skill, crate, helps, rng, naive=False):
        self.g, self.s, self.party, self.k, self.rng = game, stage, party, SKILLS[skill], rng
        self.crate, self.helps, self.naive = crate, helps, naive
        self.used, self.got = 0, False
        self.by_name = {row["name"]: row for row in stats.values()}
        self.limit = stage["limit"] * TICKS_PER_COUNT

    def unit(self, role):
        spec = self.g["roles"][role]
        return {**self.by_name[spec["unit"]], **spec.get("stats", {})}

    def life(self, role):
        u = self.unit(role)
        return u["hp"] + u["shields"]

    def speed(self, role):
        return SPEED.get(self.g["roles"][role]["unit"], DEFAULT_SPEED)

    def count(self, role):
        return self.s["roster"][role][self.party - 1]

    def slip(self):
        return self.rng.random() < self.k["slip"]

    def help(self):
        """보급을 하나 써서 유닛을 채운다. 쓸 것이 없으면 거짓."""
        if self.used >= self.helps:
            return False
        self.used += 1
        return True

    def end(self, won, t):
        return won and t <= self.limit, self.got, self.used, t


def gap(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def bombs(w: World):
    s, v = w.s, w.speed("runner")
    T, warn, size = s["period"], s["warn"], s["cell"]
    reach, cells = rules.bomb_reach(s), rules.bomb_cells(s)
    vol = ["".join(r) for r in s["volleys"]]

    def at(p):
        return next((i for i, (x, y, a, b) in enumerate(reach) if x <= p[0] < x + a and y <= p[1] < y + b), None)

    def mid(i):
        return cells[i][0] + size / 2, cells[i][1] + size / 2
    squads = []                              # 사람마다 자기 유닛을 한 덩어리로 끈다
    for p in range(w.party):
        squads.append({"p": [s["start"][0], s["start"][1] + p - w.party / 2], "n": w.count("runner"), "go": None,
                       "crate": w.crate and p == w.party - 1, "wait": 0})
    exits = [i for i, c in enumerate(cells) if c[0] == max(x for x, _ in cells)]
    for t in range(1, w.limit):
        phase, v_now = (t - 1) % T, vol[(t - 1) // T % len(vol)]
        shown = phase < warn
        for q in squads:
            if q["n"] <= 0:
                continue
            here = at(q["p"])
            if phase == warn and here is not None and v_now[here] == "x":
                q["n"] = 0 if not w.slip() or w.rng.random() < .8 else q["n"] - 1
                if q["n"] <= 0:
                    if w.help():
                        q |= {"p": list(s["start"]), "n": w.count("runner"), "go": None}
                    continue
            # 터지면 한 칸 나아가고, 표시가 뜨면 react 뒤에 안전한 칸으로 비킨다
            if w.naive:
                q["go"] = (s["goal"][0], q["p"][1])
            elif phase == warn + 1 and here is not None and here not in exits:
                aim = s["crate"] if q["crate"] and not w.got else s["goal"]
                near = [mid(i) for i in range(len(cells)) if gap(mid(i), q["p"]) <= size + .1]
                q["go"] = min(near, key=lambda m: gap(m, aim) + w.rng.random() * w.k["aim"], default=mid(here))
            elif phase == w.k["react"] or q["go"] is None:
                spots = [(i, mid(i)) for i in range(len(cells)) if v_now[i] != "x" or not shown]
                spots = [(i, m) for i, m in spots if gap(m, q["p"]) <= max(3.2, (warn - w.k["react"]) * v + .4)]
                aim = s["crate"] if q["crate"] and not w.got else s["goal"]
                near_exit = here in exits and shown and v_now[here] != "x"
                if q["p"][0] > cells[-1][0] + size or near_exit:
                    q["go"] = tuple(s["goal"])
                elif q["crate"] and not w.got and gap(q["p"], s["crate"]) < 5:
                    q["go"] = tuple(s["crate"])
                elif spots and not (w.slip() and here is not None):
                    q["go"] = min(spots, key=lambda m: gap(m[1], aim) + w.rng.random() * w.k["aim"])[1]
                elif gap(q["p"], s["crate"]) < 5:  # 상자 턱에서 내려온다
                    q["go"] = min((mid(i) for i in range(len(cells)) if v_now[i] != "x"), key=lambda m: gap(m, q["p"]))
                elif here is None:           # 첫 칸 바로 앞까지 붙어서 다음 표시를 기다린다
                    q["go"] = (cells[0][0] - .4, q["p"][1])
            if q["go"]:
                d = gap(q["go"], q["p"])
                if d > .01:
                    f = min(1, v / d)
                    q["p"] = [q["p"][0] + (q["go"][0] - q["p"][0]) * f, q["p"][1] + (q["go"][1] - q["p"][1]) * f]
            if q["crate"] and gap(q["p"], s["crate"]) < 1.2:
                w.got = True
            if gap(q["p"], s["goal"]) < 1.5:
                return w.end(True, t)
        if all(q["n"] <= 0 for q in squads):
            return w.end(False, t)
    return w.end(False, w.limit + 1)


def memory(w: World):
    s, v = w.s, w.speed("crew")
    lives, t = w.count("crew") * w.party, 30
    pads = s["pads"]
    if w.crate:
        t += 0 if w.party > 1 else 2 * gap(s["start"], s["crate"]) / v
        w.got = True
    for size in s["rounds"]:
        order = []
        while len(order) < size:
            c = w.rng.randrange(4)
            if not order or order[-1] != c:
                order.append(c)
        known = 0                            # 틀린 뒤에는 거기까지는 아는 셈이다
        while True:
            t += 10 + size * s["flash"] + 6
            pos, miss = pads[order[0]], None
            for i, pad in enumerate(order):
                # 여럿이면 발판을 나눠 맡아 덜 걷지만 서로 차례를 맞추느라 조금 더 헷갈린다
                walk = gap(pos, pads[pad]) / v if i else gap(s["start"], pads[pad]) / v
                t += walk / (1 + .5 * (w.party - 1)) + w.k["react"] * .7
                pos = pads[pad]
                p = w.k["forget"] * (1 + .5 * i) * (1.25 if w.party > 1 else 1)
                if w.naive:
                    p = 2 / 3 if i else 3 / 4
                if i >= known and w.rng.random() < p:
                    miss = i
                    break
            if miss is None:
                break
            known, lives = miss, lives - 1
            if lives <= 0:
                if not w.help():
                    return w.end(False, t)
                t, lives = t + REFILL_TRIP, w.count("crew")
            if t > w.limit:
                return w.end(False, t)
    return w.end(True, t)


def kite(w: World):
    """가운데 웅덩이를 끼고 도는 쫓고 쫓기기. 사람마다 자기 유닛은 한 덩어리로 움직인다."""
    s = w.s
    me, v = w.unit("kiter"), w.speed("kiter")
    reload, reach = me["ground_cooldown"] / 2, me["ground_range"] / 32
    cx, cy, rx, ry = 21, 16, 13.5, 8.5
    team = [{"a": math.pi + .5 * p, "hp": [w.life("kiter")] * w.count("kiter"), "cool": 0, "stop": 0}
            for p in range(w.party)]
    waves, t, slot = s["waves"], 0, 0

    def spot(a):
        return cx + rx * math.cos(a), cy + ry * math.sin(a)
    for wave in waves:
        t += 24
        foes = []
        for role, counts in wave.items():
            u = w.unit(role)
            for _ in range(counts[w.party - 1]):
                foes.append({"p": [s["den"][0] + w.rng.uniform(-2, 2), s["den"][1] + w.rng.uniform(-2, 2)],
                             "hp": w.life(role), "v": w.speed(role), "cool": 0, "dmg": u["ground_damage"] * u["ground_hits"],
                             "every": u["ground_cooldown"] / 2})
        while foes:
            t += 1
            if t > w.limit:
                return w.end(False, t)
            alive = [q for q in team if q["hp"]]
            if not alive:
                return w.end(False, t)
            slot = t // s["slot"] % len(alive)
            prey = alive[slot]
            for q in alive:
                x, y = spot(q["a"])
                near = q.get("near")         # 가까운 적은 세 바퀴에 한 번만 다시 고른다
                if t % 3 == 0 or near is None or near["hp"] <= 0:
                    near = q["near"] = min(foes, key=lambda f: (f["p"][0] - x) ** 2 + (f["p"][1] - y) ** 2)
                d = gap(near["p"], (x, y))
                q["cool"] -= 1
                q["stop"] -= 1
                if q["stop"] > 0:
                    pass
                elif q["cool"] <= 0 and d <= reach and (w.naive or d > 1.2 + w.k["aim"] * .35):
                    near["hp"] -= me["ground_damage"] * len(q["hp"])
                    q["cool"], q["stop"] = reload, 3 + (w.k["react"] if w.slip() else w.k["react"] * .25)
                elif w.naive:
                    pass
                elif d < reach - .6:         # 먼 쪽으로 웅덩이를 돌아 빠진다
                    turn = v / math.hypot(rx * math.sin(q["a"]), ry * math.cos(q["a"]))
                    q["a"] = max((q["a"] + turn, q["a"] - turn), key=lambda a: gap(spot(a), near["p"]))
                elif d > reach:
                    turn = .8 * v / math.hypot(rx * math.sin(q["a"]), ry * math.cos(q["a"]))
                    q["a"] = min((q["a"] + turn, q["a"] - turn), key=lambda a: gap(spot(a), near["p"]))
            if any(f["hp"] <= 0 for f in foes):
                foes = [f for f in foes if f["hp"] > 0]
            x, y = spot(prey["a"])
            for f in foes:
                f["cool"] -= 1
                d = gap(f["p"], (x, y))
                if d > .7:
                    f["p"] = [f["p"][0] + (x - f["p"][0]) * f["v"] / d, f["p"][1] + (y - f["p"][1]) * f["v"] / d]
                elif f["cool"] <= 0 and prey["hp"]:
                    f["cool"] = f["every"]
                    prey["hp"][0] -= f["dmg"]
                    if prey["hp"][0] <= 0:
                        prey["hp"].pop(0)
            if sum(len(q["hp"]) for q in team) <= (1 if w.party == 1 else w.party // 2) and w.help():
                for q in team:               # 무전은 누른 사람만 채운다
                    if len(q["hp"]) < w.count("kiter") or q is prey:
                        q["hp"] = [w.life("kiter")] * w.count("kiter")
                        break
        t += 16
    if w.crate and t + 70 <= w.limit:        # 적이 없을 때 주워도 된다
        w.got, t = True, t + 70
        t -= 70 if w.party > 1 else 0
    return w.end(True, t)


def stealth(w: World):
    s, v = w.s, w.speed("sneak")
    path = [s["start"], [36, 27], s["chargers"][0], [36, 16]]
    path += [[25, 16], s["crate"], [12, 15]] if w.crate else []
    path += [[7, 16], s["chargers"][1], [7, 5], [15, 5], [22, 5], s["goal"]]
    pts, marks = [], {}
    for a, b in zip(path, path[1:]):
        n = max(1, round(gap(a, b) / v))
        marks[len(pts)] = a
        pts += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    guns = [(x + 1, y + 1) for x, y in s["guards"]]
    gun = w.unit("guard")
    hit = gun["ground_damage"] * .5          # 폭발형이라 작은 유닛에게는 절반
    shots = {i: 0 for i in range(len(guns))}
    squad = [[w.life("sneak")] * w.count("sneak") for _ in range(w.party)]
    full = s["energy"] / 100 * 200
    # 다 같이 움직인다고 본다. 클로킹은 사거리에 들어가기 조금 전에 켠다
    energy, on, t, i, killed, docked = full, False, 0, 0, False, -99
    lead = max(0, w.rng.gauss(3 + w.k["react"] * .35, w.k["aim"] * 1.2))
    while i < len(pts) - 1:
        t += 1
        if t > w.limit:
            return w.end(False, t)
        i += 1
        x, y = pts[i]
        if any(gap((x, y), c) < 1.5 for c in s["chargers"]) and i > docked + 30:
            energy, on, docked = full, False, i
            t += 8
            lead = max(0, w.rng.gauss(3 + w.k["react"] * .35, w.k["aim"] * 1.2))
            squad = [[w.life("sneak")] * len(q) for q in squad]
        ahead = pts[min(len(pts) - 1, i + int(lead / v))]
        want = any(gap(ahead, c) < 7.5 or gap((x, y), c) < 7.5 for c in guns)
        if w.naive == "early":
            want = True
        elif w.naive == "never":
            want = False
        if want and not on and energy >= 25:
            on, energy = True, energy - 25
        elif not want and on and not any(gap(p, c) < 7.5 for p in pts[i:i + 30] for c in guns):
            on = False
        if on:
            energy -= .078                   # 켜 두면 프레임마다 10/256 이 준다
            if energy <= 0:
                on = False
        else:
            energy += .0625                  # 꺼 두면 프레임마다 8/256 이 찬다
        if w.crate and gap((x, y), s["crate"]) < 1.2:
            w.got = True
        if not killed and y < 8 and gap((x, y), s["sensor"]) < 7:
            t, killed = t + (24 if not w.naive else 0), not w.naive
        seen = not killed and gap((x, y), s["sensor"]) < 7
        for g, c in enumerate(guns):
            shots[g] -= 1
            if gap((x, y), c) < 7 and (not on or seen) and shots[g] <= 0:
                shots[g] = gun["ground_cooldown"] / 2
                q = w.rng.choice([q for q in squad if q])
                q[0] -= hit
                if q[0] <= 0:
                    q.pop(0)
                if not any(squad):
                    if not w.help():
                        return w.end(False, t)
                    # 새 유닛은 시작 자리에서 나온다. 마나를 더 주므로 다시 걸어갈 만하다
                    squad[0] = [w.life("sneak")] * w.count("sneak")
                    energy, i, on = s["refill_energy"] / 100 * 200, 0, False
                    t += REFILL_TRIP
                    break
    return w.end(True, t)


def hold(w: World):
    """발판마다 남은 수와 적을 두고 화력을 맞바꾼다. 알림을 보고 다음에 올 곳으로 옮긴다."""
    s, v, m, z = w.s, w.speed("holder"), w.unit("holder"), w.unit("swarm")
    hp, foe = w.life("holder"), w.life("swarm")
    fire = m["ground_damage"] / (m["ground_cooldown"] / 2)
    bite = z["ground_damage"] / (z["ground_cooldown"] / 2) * .75
    pads = s["pads"]
    total = w.count("holder") * w.party
    here = [total // 3 + (i < total % 3) for i in range(3)]
    here = [float(n * hp) for n in here]     # 발판마다 남은 체력 합
    foes, moving, gauge = [0.0] * 3, [], 0
    sent = set()
    walk_in = round(gap(s["gates"][0], pads[0]) / w.speed("swarm")) - 6
    if w.crate:                              # 한 기가 다녀온다
        here[2] -= hp
        moving.append([2 * gap(pads[2], s["crate"]) / v + 100, 2, float(hp)])
    last, lost_at = len(s["plan"]), None
    for t in range(1, w.limit):
        for k in range(max(0, (t - 24) // s["every"] - 1), max(0, (t - 24) // s["every"] + 1)):
            a, kk = 24 + k * s["every"], k if k < last else last - 3 + (k - last) % 3
            gates = [int(c) - 1 for c in s["plan"][kk]]
            if t == a + w.k["react"] and (w.naive or w.slip()):
                sent.add(a)
            # 알림을 봤어도 지금 있는 곳의 적을 다 잡은 뒤에 떠난다
            if a + w.k["react"] <= t < a + s["warn"] + 20 and a not in sent:
                if not any(foes[i] > 0 and here[i] > 0 for i in range(3) if i not in gates):
                    sent.add(a)
                    for i in range(3):
                        if i in gates:
                            continue
                        spare = max(0, int(here[i] // hp) - 1 - (w.party > 1))
                        if spare and foes[i] <= 0:
                            for g in gates:
                                n = spare / len(gates) * hp
                                here[i] -= n
                                moving.append([t + gap(pads[i], pads[g]) / v, g, n])
            if t == a + s["warn"] + walk_in:
                for i, c in zip(s["plan"][kk], rules.hold_wave(s, kk, w.party)):
                    i = int(i) - 1
                    # 달려오는 동안 먼저 쏜다. 사거리 4타일이 열두 바퀴쯤이다
                    foes[i] += max(0, c * foe - here[i] / hp * fire * 10)
        for mv in [mv for mv in moving if mv[0] <= t]:
            here[mv[1]] += mv[2]
            moving.remove(mv)
            if w.crate:
                w.got = True
        for i in range(3):
            if foes[i] > 0 and here[i] > 0:
                a, b = here[i] / hp, foes[i] / foe
                foes[i] -= min(a, 12) * fire
                here[i] -= min(b, 2.5 * a + 1) * bite * .8
            here[i], foes[i] = max(0, here[i]), max(0, foes[i])
            if here[i] <= 0 < foes[i]:       # 비운 발판의 적은 가까운 발판으로 간다
                j = min((j for j in range(3) if j != i), key=lambda j: gap(pads[i], pads[j]))
                if t % 70 == 0:
                    foes[j] += foes[i]
                    foes[i] = 0
        if t > 100 and all(x > 0 for x in here):
            gauge += 1
            if gauge >= s["need"] * 12:
                return w.end(True, t)
        elif t > 110 and not w.naive:        # 빈 발판을 다시 채운다
            for i in range(3):
                if here[i] <= 0 and foes[i] <= 0 and not any(mv[1] == i for mv in moving):
                    j = max(range(3), key=lambda j: here[j])
                    if here[j] > hp:
                        n = max(1, int(here[j] // hp) // 3) * hp
                        here[j] -= n
                        moving.append([t + w.k["react"] + gap(pads[i], pads[j]) / v, i, n])
        left = sum(here) + sum(mv[2] for mv in moving)
        if left <= .4 * total * hp and w.help():
            for i in range(3):
                here[i] += (w.count("holder") * hp) / 3
        if left <= 0:
            lost_at = t
            break
    return w.end(False, lost_at or w.limit + 1)


def lure(w: World):
    s, v, fast = w.s, w.speed("bait"), w.speed("beast")
    need, lives = s["kills"][w.party - 1], w.count("bait") * w.party
    pairs = list(zip(s["levers"], s["traps"]))
    t, done = 40.0, 0
    speed_up = {1: 1, 2: 1.15, 3: 1.6, 4: 1.7}[w.party]
    if w.crate:
        w.got = True
        t += 40 if w.party == 1 else 0
    while done < need:
        lever, trap = w.rng.choice(pairs)
        t += (gap(s["den"], lever) / fast + 30 + w.k["react"]) / speed_up
        run = gap(lever, trap) + 3
        # 괴물과 벌린 거리. 가까우면 맞거나 같이 터지고, 멀면 덫이 먼저 꺼진다
        lead = w.rng.gauss(6.5, w.k["aim"]) if not w.naive else 0
        if lead < 3:
            lives -= 1
            hit = lead > 1 or bool(w.naive)
        else:
            hit = run / v + lead / fast < s["armed"] and not w.slip()
        done += hit
        t += (s["armed"] if hit else s["armed"] + s["rest"] * .4) / speed_up
        if lives <= 0 and done < need:
            if not w.help():
                return w.end(False, t)
            lives, t = w.count("bait"), t + REFILL_TRIP
        if t > w.limit:
            return w.end(False, t)
    return w.end(True, t)


def swarm(w: World):
    s, v, h, gun = w.s, w.speed("gunner"), w.unit("gunner"), w.unit("battery")
    hp, tough = w.life("gunner"), w.life("battery")
    fire = h["ground_damage"] / (h["ground_cooldown"] / 2)
    shot = gun["ground_damage"] / (gun["ground_cooldown"] / 2)
    army = float(w.count("gunner") * w.party * hp)
    mana = [s["energy"] * 2.0] * w.party
    guns = rules.batteries(s)
    x0, y0, a, b = s["core"]
    core = [p for p, least in guns if least <= w.party and x0 <= p[0] < x0 + a and y0 <= p[1] < y0 + b]
    groups = [[p for p in core if p[0] < 27], [p for p in core if p[0] >= 27]]
    t, pos = 0.0, s["start"]

    def march(to):
        nonlocal t, pos
        d = gap(pos, to) / v
        t, pos = t + d, to
        for i in range(len(mana)):
            mana[i] = min(200, mana[i] + d * .062)

    def fight(n, cover):
        """포대 n 기를 하나씩 부순다. 구름 안이면 맞지 않는다."""
        nonlocal army, t
        left, life, open_for = n, float(tough), 14 if not cover else 0
        while left > 0 and army > 0:
            t += 1
            cover -= 1
            if open_for > 0:                 # 사거리까지 다가가는 동안
                open_for -= 1
            else:
                life -= army / hp * fire
            if life <= 0:
                left, life = left - 1, float(tough)
            if cover <= 0:
                army -= left * shot
            if t > w.limit:
                return False
        if army <= 0 and left > 0 and w.help():
            t += REFILL_TRIP + gap(s["start"], pos) / v
            army = w.count("gunner") * hp
            mana[0] = 200
            return fight(left, cast())
        return army > 0

    def cast():
        nonlocal army, t
        if w.naive:
            return 0
        for i in range(len(mana)):
            if mana[i] >= 100:
                break
        else:                                # 모자라면 아군을 먹여 채운다. 하나에 50
            i = max(range(len(mana)), key=lambda i: mana[i])
            while mana[i] < 100 and army > hp:
                army, mana[i], t = army - hp, mana[i] + 50, t + 12
            if mana[i] < 100:
                return 0
        mana[i] -= 100
        t += w.k["react"] + 10
        # 구름을 잘못 깔면 앞부분을 맞는다
        if w.rng.random() < w.k["slip"] * 1.5:
            army -= 2 * shot * 20
        return 450 - w.k["react"] * 4

    def crate():
        march(s["lone"])
        if fight(1, 0):
            w.got = True
        march([9, 20])
    if w.crate and w.party == 1:
        crate()
    elif w.crate:                            # 한 사람이 따로 다녀온다
        army -= 1.5 * hp
        w.got = True
    for grp in groups:
        march(grp[0])
        if not grp or not fight(len(grp), cast()):
            return w.end(False, t)
    return w.end(True, t)


def ferry(w: World):
    """배마다 섬을 돌아 태우고 갑판에 내린다. 남의 생존자는 못 태우므로 사람마다 따로 센다."""
    s, v = w.s, w.speed("ferry")
    order = w.rng.choice(rules.ferry_orders(s))
    sink = {}
    for j, i in enumerate(order):
        sink[i] = s["first_sink"] + j * s["sink_every"]
    per, saved, last = s["people"][w.party - 1], 0, 0.0
    alone = w.party == 1
    for p in range(w.party):
        left = {i: per for i in sink}
        aim, boats = {}, [{"t": 20.0 + w.k["react"], "p": s["deck"], "load": 0} for _ in range(w.count("ferry"))]
        if w.crate and p == 0:               # 상자 바위에 대공 포자가 있어 한 척이 두어 대 맞는다
            boats[0]["t"] += 2 * gap(s["deck"], s["crate"]) / v
            w.got = True
        while boats:
            boats.sort(key=lambda b: b["t"])
            b = boats[0]
            t = b["t"]
            taken = {aim.get(id(o)) for o in boats[1:]}
            live = [i for i, n in left.items() if n and sink[i] > t + gap(b["p"], s["islets"][i]) / v]
            free = [i for i in live if i not in taken] or live
            if not free and not b["load"]:   # 더 태울 사람이 없는 배
                boats.pop(0)
                continue
            if w.naive:
                i = min(free, default=None)
            else:                            # 알려진(곧 가라앉을) 섬 먼저, 아니면 가까운 섬
                soon = [i for i in free if sink[i] - s["sink_warn"] <= t]
                i = (min(soon, key=lambda i: sink[i]) if soon else
                     min(free, key=lambda i: gap(b["p"], s["islets"][i]) + w.rng.uniform(0, 5), default=None))
            if b["load"] and (i is None or b["load"] + per > 8 or (w.naive and b["load"] >= 3)
                              or gap(b["p"], s["deck"]) < .8 * gap(b["p"], s["islets"][i])):
                b["t"] = t + gap(b["p"], s["deck"]) / v + w.k["react"] + 7.5 * b["load"]
                saved, b["load"], b["p"] = saved + b["load"], 0, s["deck"]
                last = max(last, b["t"])
                aim[id(b)] = None
                if saved >= s["need"][w.party - 1] and p == w.party - 1:
                    return w.end(True, last)
                continue
            aim[id(b)] = i
            t += gap(b["p"], s["islets"][i]) / v + w.k["react"] * (2 if alone else 1) + w.rng.uniform(0, 8) + (20 if w.slip() else 0)
            b["p"] = s["islets"][i]
            while left[i] and t + 5 < sink[i]:
                t, left[i], b["load"] = t + 5, left[i] - 1, b["load"] + 1
            if t + 5 >= sink[i]:
                left[i] = 0
            b["t"] = t
    return w.end(saved >= s["need"][w.party - 1], last)


SOLVE = {"bombs": bombs, "memory": memory, "kite": kite, "stealth": stealth,
         "hold": hold, "lure": lure, "swarm": swarm, "ferry": ferry}
# 한 가지 방법만 되풀이하는 것. 이걸로 이기면 과제가 잘못된 것이다
NAIVE = {"bombs": ("표시를 안 보고 직진", True), "memory": ("안 외우고 찍기", True), "kite": ("제자리에서 쏘기", True),
         "stealth": ("클로킹 없이 달리기", "never"), "hold": ("셋으로 나눠 가만히 있기", True),
         "lure": ("덫 위에서 같이 죽기", True), "swarm": ("스웜 없이 정면", True), "ferry": ("미니맵을 안 보고 번호대로 돌기", True)}


def table(game, stats, party, skill, games, seed=1, naive=False, helps=(0, 1), crates=(False, True)):
    """섬마다 {(상자, 쓸 보급): 결과들}"""
    out = []
    for n, s in enumerate(game["stages"]):
        cell = {}
        for crate in crates:
            for h in helps:
                rng = random.Random(f"{seed}{n}{party}{skill}{crate}{h}")
                cell[crate, h] = [SOLVE[s["kind"]](World(game, stats, s, party, skill, crate, h, rng, naive))
                                  for _ in range(games)]
        out.append(cell)
    return out


# 보급을 쓰는 버릇: (상자를 챙기나, 보급이 몇 개 넘게 남았을 때 도움에 쓰나)
POLICY = {"상자 챙기고 아껴 씀": (True, 2), "상자 챙기고 바로바로 씀": (True, 0),
          "상자 챙기고 안 씀": (True, 99), "상자 무시": (False, 2)}


def campaign(game, cells, policy, rng):
    """섬 표에서 하나씩 뽑아 끝까지 가 본다. (탈출했나, 남은 보급, 다시 한 횟수)"""
    crate, keep = POLICY[policy]
    supply, again = game["supplies"], 0
    for cell in cells:
        taken = False
        while True:
            can = 1 if supply > keep and supply >= game["refill_cost"] else 0
            won, got, used, _t = rng.choice(cell[crate and not taken, can])
            supply -= used * game["refill_cost"]
            if got and not taken:
                supply, taken = min(game["supplies_max"], supply + game["crate_gain"]), True
            if won:
                break
            if supply < game["retry_cost"]:
                return False, supply, again
            supply, again = supply - game["retry_cost"], again + 1
    return True, supply, again


def report(game, stats, games=60) -> str:
    out = ["섬마다 한 번에 깨는 비율 (상자까지 챙길 때, 보급을 안 쓰고)",
           "           " + "".join(f"{s['id']:>9}" for s in game["stages"]) + "   전체 탈출률 / 다시 한 횟수"]
    runs = max(200, games * 5)
    for party in range(1, game["players"] + 1):
        for skill in SKILLS:
            cells = table(game, stats, party, skill, games)
            rate = [100 * sum(r[0] for r in c[True, 0]) / games for c in cells]
            line = f"{party}인 {skill}   " + "".join(f"{r:8.0f}%" for r in rate) + "   "
            for name in POLICY:
                rng = random.Random(f"{party}{skill}{name}")
                res = [campaign(game, cells, name, rng) for _ in range(runs)]
                line += f" {name} {100 * sum(r[0] for r in res) / runs:.0f}%/{sum(r[2] for r in res) / runs:.1f}"
            out.append(line)
    out.append("한 가지 방법만 되풀이할 때 깨는 비율 (능숙)")
    for s in game["stages"]:
        name, how = NAIVE[s["kind"]]
        one = {**game, "stages": [s]}
        rate = [table(one, stats, p, "능숙", games, naive=how, helps=(0,), crates=(False,))[0][False, 0]
                for p in range(1, game["players"] + 1)]
        out.append(f"  {s['id']:<8} {name}: " + ", ".join(f"{p}인 {100 * sum(r[0] for r in rs) / games:.0f}%"
                                                         for p, rs in enumerate(rate, 1)))
    return "\n".join(out)
