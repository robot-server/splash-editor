"""사람을 흉내 낸 봇으로 판을 돌린다. 게임이 아니라 어림이다.

    python3 play.py 설계.json [--games 6] [--jobs 2] [--people 1 2] [--style 보통] [--log]

규칙은 world.py 가 맵의 트리거로 돌린다. 여기 있는 것은 손뿐이다: 어디를 칠지, 무엇을 살지, 언제 물러설지."""
from __future__ import annotations

import argparse
import collections
import json
import math
import multiprocessing
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import unit_facts as facts  # noqa: E402
from design import CYCLE, PICKER, UPGRADES, Design, read  # noqa: E402
import rules  # noqa: E402
from world import Land, World, parse  # noqa: E402

STYLES = ("보통", "서툼", "가만히", "지키기만", "돌격만")     # 보통: 웬만큼 하는 사람. 뒤의 셋은 이기면 안 되는 버릇이다


def load_stats():
    import scmap
    raw = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout
    return by_name(json.loads(raw))


def by_name(raw):
    """번호 → 능력치 표를 이름 → 능력치로. 골리앗과 탱크는 포탑(subunit1)의 무기를 옮겨 적는다."""
    out = {}
    for v in raw.values():
        gun = raw.get(str(v["subunit1"]), {}) if v["ground_weapon"] >= 130 and v["air_weapon"] >= 130 else {}
        out[v["name"]] = {**v, **{k: x for k, x in gun.items() if k.startswith(("ground_", "air_"))}}
    return out


def flat(D):
    """지형을 만들지 않고 어림잡은 걷는 땅: 칸과 네모로 칠한 자리."""
    d, void = D.d, {D.d["ground"]["wall"]}
    out = set()
    for r, ok in [*[(a["rect"], a["terrain"] not in void) for a in d["ground"].get("areas", [])], *[(c["rect"], True) for c in D.cells.values()],
                  *[(a["rect"], a["terrain"] not in void) for a in d["ground"].get("patches", [])], *[(w, False) for w in d["ground"].get("walls", [])]]:
        box = {(r[0] + i, r[1] + j) for i in range(r[2]) for j in range(r[3])}
        out = out | box if ok else out - box
    for key in ("shop", "panel"):
        if key in d:
            x, y, w, h = d[key]["rect"]
            out |= {(x + i, y + j) for i in range(w) for j in range(h)}
    return out


def preplaced(D):
    """처음부터 놓이는 유닛: (유닛, 주인, 픽셀 x, y). 맵을 만들 때도 이 목록을 쓴다."""
    out = []
    def ring(n):
        """건물을 둘러싼 고리. 한 고리에 서른 픽셀 넘게 띄워 놓아 몸이 겹치지 않는다."""
        rows, far = [], 80
        while len(rows) < n:
            fit = min(n - len(rows), int(6.283 * far / 34))
            rows += [(math.cos(i * 6.283 / fit + .4) * far, math.sin(i * 6.283 / fit + .4) * far) for i in range(fit)]
            far += 36
        return rows
    for s in D.d["seats"]:
        for i, c in enumerate(s["home"]):
            x, y = D.middle(c)
            kind = D.kinds[D.kind_of(s["seat"], c)]["building"]
            a, b, w, h = D.foot(c, kind)
            out.append((kind, s["seat"], a * 32 + w * 16, b * 32 + h * 16))
            guard = D.cells[c].get("guard") if s["who"] != "사람" else None
            row = guard or (s.get("troops") if i == 0 and s["who"] != "야생" else None)
            for a, b in ring(row["n"]) if row else ():
                out.append((row["unit"], s["seat"], x + int(a), y + int(b)))
    if D.needs_pylon():
        x, y = D.up_corner()
        out += [("Protoss Pylon", n, (x + 2 + 4 * i) * 32, (y + p + 1) * 32) for p in D.up_rows()[1] for i, n in enumerate(D.humans)]
    for n in D.humans if "panel" in D.d else ():          # 작은 지도의 병사는 저마다 자기 본진 발판에 선 채로 시작한다
        x, y = D.pads()[D.seats[n]["home"][0]]
        out.append((D.picker, n, x * 32 + 32, y * 32 + 32))
    for k in ("상점 자리",):
        if k in D.places():
            x, y, w, h = D.places()[k]
            gap = 20 if D.picker == PICKER else max(20, sum(facts.table()[D.picker]["body"][::2]) + 4)      # 몸이 큰 유닛은 그만큼 떼어 세운다
            out += [(D.picker, n, x * 32 + w * 16 + round((i - (len(D.humans) - 1) / 2) * gap), y * 32 + h * 16) for i, n in enumerate(D.humans)]
    return out


class Arena:
    """설계 하나로 여러 판을 돌릴 준비. walk 를 주면 실제로 만든 지형의 걷는 타일을 쓰고, text 를 주면 저장한 맵의 트리거를 쓴다."""

    def __init__(self, D, stats, walk=None, text=None):
        self.D, self.stats = D, stats
        self.land = Land(*D.size, walk or flat(D))
        self.rows = parse(text or rules.Script(D).build())
        self.first = preplaced(D)


class Hand:
    """사람 하나. 몇 초마다 판을 훑어보고 병력을 보내고 물건을 산다."""

    def __init__(self, W, me, style, rng):
        self.W, self.D, self.me, self.style, self.rng = W, W.D, me, style, rng
        self.next, self.goal, self.crown = rng.uniform(1, 4), None, set(W.D.win.get("crown", {}).get("cells", []))
        self.sent = {}

    def power(self, units):
        """싸움의 크기. 수가 많을수록 제곱으로 세진다."""
        row = [(max(1, u.hp + u.sh), u.dmg / u.cool) for u in units if u.dmg]
        return math.sqrt(sum(h for h, _d in row) * sum(d for _h, d in row)) if row else 0.0

    def look(self):
        W, D = self.W, self.D
        if W.time < self.next or self.me not in W.here or self.me in W.result:
            return
        self.next = W.time + (self.rng.uniform(4, 7) if self.style != "서툼" else self.rng.uniform(9, 16))
        team = W.side[self.me]
        men, foes, owner = collections.defaultdict(list), collections.defaultdict(list), {}
        for u in W.units:
            c = next((p[2:] for p in u.places if p.startswith("땅 ")), None)
            if u.own > 8 or c is None and u.own != self.me:
                continue
            if W.side[u.own] != team:
                foes[c].append(u)
            elif u.own == self.me and not u.building and u.kind != D.picker:
                men[c].append(u)
            if u.building and c:
                owner[c] = u.own
        mine = {c for c, o in owner.items() if o == self.me}
        ours = {c for c, o in owner.items() if W.side[o] == team}
        carriers = [u for row in men.values() for u in row if u.kind in {c["unit"] for c in [*D.carriers, *([D.courier] if D.courier else [])]}]
        army = [u for row in men.values() for u in row if u.dmg and u.speed and u not in carriers]
        self.trade(mine, owner, army, carriers, foes)
        if self.style == "가만히" or not army:
            return
        strong = self.power(army)
        shaken = [(self.power(foes[c]), c) for c in mine if any(u.dmg for u in foes[c])]
        if shaken and self.style != "돌격만":           # 내 땅이 맞고 있으면 이길 만한 곳부터 구한다
            shaken.sort()
            if shaken[0][0] < strong * 1.1:
                return self.march(army, shaken[0][1])
        if self.style == "지키기만":
            return
        near = {n for c in mine or D.order for n in D.roads[c]} - ours if mine else set(D.order) - ours
        if not near:
            return
        price, rich = D.claim["price"], W.ore[self.me] >= D.claim["price"]

        def worth(c):
            v = 1.0 + sum(.5 for _k in D.cells[c].get("perk", {})) + (1.5 if c in self.crown else 0) + .15 * sum(n in mine for n in D.roads[c]) + (.4 if c == self.goal else 0)
            if c not in owner:
                v += -.2 if "일꾼" in D.how and "밀어내기" not in D.how else 1.2 if rich else -.6
            elif D.seats[owner[c]]["who"] == "컴퓨터":
                v += .5
            return v
        if self.style == "돌격만":
            pick = self.rng.choice(sorted(near))
            return self.march(army, pick)
        can = [(worth(c) - self.power(foes[c]) / max(1, strong), c) for c in sorted(near) if self.power(foes[c]) < strong * (.75 if self.style == "보통" else 1.0)]
        if can:
            self.goal = max(can)[1]
            return self.march(army, self.goal)
        if mine:                                         # 칠 만한 곳이 없으면 앞 칸에 모은다
            self.march(army, max(sorted(mine), key=lambda c: sum(self.power(foes[n]) for n in D.roads[c])))

    def march(self, army, c):
        """병력을 모두 그 칸으로. 작은 지도가 있으면 병사도 그 칸에 세운다. 안 옮기면 서 있던 칸으로 도로 끌려간다."""
        self.W.send(army, *self.mid(c))
        for u in self.W.units if "panel" in self.D.d else ():
            if u.own == self.me and u.kind == self.D.picker and "지도" in u.places:
                self.W.shift(u, *self.W.middle(f"발판 {c}"))

    def mid(self, c):
        x, y = self.D.mid(c)
        return x * 32, y * 32

    def trade(self, mine, owner, army, carriers, foes):
        """상점에서 사고, 일꾼을 터에 보낸다."""
        W, D, me = self.W, self.D, self.me
        if self.style == "가만히":
            return
        growable = [c for c in sorted(mine) if D.claim.get("grow") == "일꾼" and not foes[c] and next((k for k in D.kinds.values() if k.get("next") and any(u.kind == k["building"] and u.own == me and f"땅 {c}" in u.places for u in W.units)), None)]
        empty = [c for c in D.order if c not in owner and not any(u.dmg for u in foes[c]) and (not mine or any(n in mine for n in D.roads[c]))]
        for i, u in enumerate(carriers):
            spots = empty if {"일꾼", "배달"} & set(D.how) and empty else growable
            if spots:
                goal = min(spots, key=lambda c: math.hypot(self.mid(c)[0] - u.x, self.mid(c)[1] - u.y) + 300 * (list(self.sent.values()).count(c)))
                self.sent = {**{k: v for k, v in self.sent.items() if k in carriers}, u: goal}
                W.send([u], *self.mid(goal))
        # 땅값은 남기고 업그레이드를 산다. 얻을 빈 칸이 없으면 다 쓴다
        for row in sorted(D.ups, key=lambda u: W.level[me, UPGRADES[u["what"]][0]]):      # 덜 올린 것부터. 앞의 것만 보면 한 건물의 공업만 오른다
            level = W.level[me, UPGRADES[row["what"]][0]]
            if W.ore[me] >= row["price"] + row["step"] * level + (D.claim["price"] if empty else 0):
                W.study(me, row)
        money, buy = W.ore[me], None
        for i, g in enumerate(D.goods):
            if g["price"] > money:
                continue
            if g["kind"] == "일꾼" and len(carriers) < 2 and (("일꾼" in D.how and len(empty) > len(carriers)) or len(growable) > len(carriers)):
                buy = (3, self.rng.random(), i) if buy is None or buy < (3, 0, 0) else max(buy, (3, self.rng.random(), i))
            elif g["kind"] == "병력" and (money >= g["price"] + (D.claim["price"] if {"밀어내기", "배달"} & set(D.how) else 0) or not empty):
                buy = max(buy or (0, 0, 0), (1, g["price"], i))
            elif g["kind"] == "회복" and army and sum(u.hp / u.max for u in army) / len(army) < .5 and len(army) > 12:
                buy = max(buy or (0, 0, 0), (2, 0, i))
        if buy:
            for u in W.units:
                if u.own == me and u.kind == D.picker and "상점" in u.places:
                    x, y = W.middle(f"물건 {buy[2]}")
                    W.shift(u, x, y)


def game(A, here, seed, style="보통", minutes=None, log=None, leave=None):
    """한 판. here: 사람이 앉은 자리, leave: (초, 자리) 이면 그때 나간다."""
    D, rng = A.D, random.Random(seed)
    W = World(D, A.rows, A.land, A.stats, here, rng, A.first, log)
    hands = [Hand(W, p, style, rng) for p in here]
    limit, curve = (minutes or D.d["length"][1] * 1.5) * 60, []
    while W.time < limit:
        W.advance()
        if leave and W.time >= leave[0] and leave[1] in W.here:
            W.leave(leave[1])
        for h in hands:
            h.look()
        if int(W.time / 60) > len(curve) - 1:
            curve.append({p: W.count["판", p, "Buildings"] for p in D.seats})
        if W.here and all(p in W.result for p in W.here):
            break
    won = [p for p in W.here if W.result.get(p) == "Victory"]
    return {"minutes": W.time / 60, "won": won, "over": bool(W.result) and all(p in W.result for p in W.here), "peak": W.peak, "curve": curve, "said": dict(W.said), "here": list(here)}


def seated(humans, n, i):
    """i 번째 판에 앉는 n 명. 자리를 돌려 가며 앉힌다."""
    return sorted((humans[i % len(humans):] + humans[:i % len(humans)])[:n])


_arena = None


def _start(design, stats, walk, text):
    global _arena
    _arena = Arena(Design(design), stats, walk, text)


def _one(job):
    return game(_arena, *job)


def measure(D, stats, jobs, walk=None, text=None, workers=2):
    """jobs: game 의 (here, seed, style, minutes, log, leave) 묶음들."""
    if workers < 2:
        _start(D.d, stats, walk, text)
        return [_one(j) for j in jobs]
    with multiprocessing.get_context("spawn").Pool(workers, _start, (D.d, stats, walk, text)) as pool:
        return pool.map(_one, jobs, chunksize=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=4)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--people", type=int, nargs="*", help="몇 명이 앉는가. 없으면 설계의 players")
    ap.add_argument("--style", default="보통", choices=STYLES)
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--walk", help="recipe.py --keep-refused --dump-walk 로 남긴 파일. 없으면 네모대로 어림한다")
    a = ap.parse_args()
    D, stats = Design(read(a.design)), load_stats()
    a.people = a.people or [D.d["players"]]
    walk = {tuple(t) for t in json.load(open(a.walk))} if a.walk else None
    if a.log:
        log = []
        r = game(Arena(D, stats, walk), D.humans[:a.people[0]], 1, a.style, log=log)
        for t, p, text in log:
            print(f"{t // 60:3}:{t % 60:02} P{p} {text}")
        for m, row in enumerate(r["curve"]):
            print(f"{m:3}분 " + " ".join(f"P{p}:{n}" for p, n in row.items()))
        return print({k: r[k] for k in ("minutes", "won", "over", "peak")})
    for n in a.people:
        rows = measure(D, stats, [(seated(D.humans, n, i), i, a.style) for i in range(a.games)], walk, workers=a.jobs)
        print(f"사람 {n}명 {a.style}: 이김 {sum(bool(r['won']) for r in rows)}/{len(rows)}, " + ", ".join(f"{r['minutes']:.1f}분{'' if r['over'] else '(안 끝남)'}" for r in rows) + f", 유닛 최대 {max(r['peak'] for r in rows)}")


if __name__ == "__main__":
    main()
