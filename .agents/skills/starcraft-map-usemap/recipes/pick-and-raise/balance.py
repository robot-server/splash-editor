#!/usr/bin/env python3
"""난이도와 고민거리를 숫자로 본다: 설계 수치로 한 판을 끝까지 싸워 보는 모의기.

    python3 balance.py                          # 혼자, 돈 쓰는 법마다
    python3 balance.py --players 3 --style think --runs 6

게임을 돌리는 것이 아니다. 사거리, 공격 간격, 덩치, 공격 형태는 설치본의
units.dat 에서, 체력, 방어, 피해, 가격은 design.json 에서 읽어 네 프레임
간격으로 평면 위에서 싸운다. 모의 플레이어는 누구나 **어택땅만 한다**. 다른 것은
어느 길로 가고 무엇을 사느냐뿐이다. 다음 적을 보고 고르는 쪽(think)은 이기고,
한 가지만 하거나 아무거나 사는 쪽은 지기 쉬워야 고민할 것이 있는 맵이다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
FRAMES = 4                       # 한 걸음의 프레임 수
FPS = 1000 / 42                  # Fastest 한 프레임은 42ms

# units.dat 의 속도 칸은 걸어 다니는 유닛에게 비어 있다(그림 스크립트가
# 정한다). 널리 알려진 값(픽셀/프레임)을 적는다. 표에 없으면 4.
WALK = {0: 4, 1: 4, 20: 4, 16: 4, 65: 4, 77: 6, 68: 4.9, 76: 4.9, 37: 5.5,
        54: 8.2, 39: 5.1, 48: 7.7, 51: 4, 2: 6.4, 19: 6.4, 5: 4, 23: 4,
        3: 4.6, 17: 4.6, 32: 4, 10: 4, 66: 5, 78: 5, 38: 3.7, 53: 5.5,
        104: 4, 100: 4, 99: 4}
# 한 번 휘두를 때 두 번 때리는 근접 유닛(그림 스크립트).
DOUBLE = {65, 77}
SCALE = {0: (0, 0, 0, 0), 1: (0, .5, .75, 1), 2: (0, 1, .5, .25),
         3: (0, 1, 1, 1), 4: (0, 1, 1, 1)}


def facts(stats: dict, unit: int) -> dict:
    """그 유닛이 땅을 때릴 때 쓰는 값. 포탑이 따로면 포탑의 무기를 읽는다."""
    row = stats[str(unit)]
    gun = row
    if row["ground_weapon"] == 130 and row["subunit1"] not in (0, 228):
        gun = stats[str(row["subunit1"])]
    return {"size": row["size"], "speed": WALK.get(unit, 4) if row["speed"] != 0 else 0,
            "weapon": gun["ground_weapon"], "range": gun["ground_range"],
            "cooldown": gun["ground_cooldown"], "kind": gun["ground_dmg_type"],
            "splash": (gun["splash_inner"], gun["splash_medium"], gun["splash_outer"]),
            "hits": 2 if unit in DOUBLE else max(1, gun["ground_dmg_factor"])}


class Body:
    __slots__ = ("role", "side", "x", "y", "hp", "sh", "hp0", "sh0", "armor", "damage",
                 "f", "wait", "melee", "target", "owner", "value")

    def __init__(self, role, side, spec, f, x, y, owner=0, value=0, hp_scale=1.0):
        self.role, self.side, self.x, self.y = role, side, x, y
        self.hp = self.hp0 = spec["hp"] * hp_scale
        self.sh = self.sh0 = spec["shields"] * hp_scale
        self.armor, self.damage, self.f = spec["armor"], spec.get("damage", 0), f
        self.wait, self.target, self.owner, self.value = 0, None, owner, value
        self.melee = f["range"] < 40


def hurt(b: Body, amount: float, kind: int):
    left = amount
    if b.sh > 0:
        took = min(b.sh, left)
        b.sh -= took
        left -= took
    if left > 0:
        b.hp -= max(.5, (left - b.armor) * SCALE[kind][b.f["size"]])


def fight(ours: list[Body], theirs: list[Body], rng, limit=2400):
    """한쪽이 다 쓰러질 때까지. 걸린 초를 돌려준다. 목록은 산 것만 남는다."""
    step = 0
    while ours and theirs and step < limit:
        step += 1
        crowd: dict[int, int] = {}
        everyone = ours + theirs
        rng.shuffle(everyone)
        for b in everyone:
            if b.hp <= 0:
                continue
            foes = theirs if b.side == 0 else ours
            t = b.target
            if t is None or t.hp <= 0 or (step + id(b) // 64) % 6 == 0:
                best, t = 1e18, None
                for o in foes:
                    if o.hp <= 0:
                        continue
                    d = (o.x - b.x) ** 2 + (o.y - b.y) ** 2
                    if not o.damage:
                        d += 4e6                    # 건물은 맨 나중에
                    if b.melee and crowd.get(id(o), 0) >= (6 if o.f["size"] < 3 else 9):
                        d += 2e5                    # 둘러싸인 적은 자리가 없다
                    if d < best:
                        best, t = d, o
                b.target = t
            if b.wait > 0:
                b.wait -= FRAMES
            if t is None:
                continue
            dx, dy = t.x - b.x, t.y - b.y
            dist = math.hypot(dx, dy)
            reach = b.f["range"] + (24 if t.f["size"] < 3 else 34)
            if not b.damage:
                continue
            if b.melee:
                crowd[id(t)] = crowd.get(id(t), 0) + 1
            if dist <= reach:
                if b.wait <= 0:
                    b.wait += b.f["cooldown"]
                    for _ in range(b.f["hits"]):
                        hurt(t, b.damage, b.f["kind"])
                    inner, mid, outer = b.f["splash"]
                    if outer:
                        for o in foes:
                            if o is t or o.hp <= 0:
                                continue
                            d = math.hypot(o.x - t.x, o.y - t.y) - 10
                            if d <= outer:
                                part = 1 if d <= inner else .5 if d <= mid else .25
                                hurt(o, b.damage * part, b.f["kind"])
            elif b.f["speed"] and dist > 0:
                go = min(b.f["speed"] * FRAMES, dist - reach + 1)
                b.x += dx / dist * go + rng.uniform(-6, 6)
                b.y += dy / dist * go + rng.uniform(-6, 6)
        ours[:] = [b for b in ours if b.hp > 0]
        theirs[:] = [b for b in theirs if b.hp > 0]
    return step * FRAMES / FPS


def garrison(design: dict, camp: dict, players: int) -> dict:
    """인원수에 맞춘 수비대. 1인 수에 한 사람마다 같은 비율을 더한다."""
    more = design["rules"]["per_extra_player"]
    out = {}
    for role, n in camp["garrison"].items():
        extra = 0 if role in ("tower", "boss") else round(n * more * (players - 1))
        out[role] = n + extra
    return out


def bounty(design: dict, role: str, players: int) -> int:
    """한 마리 값. 적이 늘어난 만큼 나눠 한 사람의 벌이를 비슷하게 둔다."""
    grown = 1 + design["rules"]["per_extra_player"] * (players - 1)
    base = design["enemies"][role]["bounty"]
    return max(1, round(base / grown)) if base else 0


def lane_length(design: dict, a: str, b: str) -> float:
    for r in design["terrain"]["roads"]:
        if set(r["between"]) == {a, b}:
            p = r["points"]
            return sum(math.dist(u, v) for u, v in zip(p, p[1:]))
    s = design["terrain"]["clearings"]
    return 1.3 * math.dist((s[a]["x"], s[a]["y"]), (s[b]["x"], s[b]["y"]))


def frontier(design: dict, cleared) -> list[str]:
    """지금 칠 수 있는 진영: 야영지나 이미 깬 진영에서 길 하나로 닿는 곳. 요새는 맨 나중."""
    seen = {"base", *cleared}
    todo = {c["spot"] for c in design["camps"]} - set(cleared)
    near = {b for r in design["terrain"]["roads"] for a, b in (r["between"], r["between"][::-1])
            if a in seen and b in todo}
    return [c["spot"] for c in design["camps"] if c["spot"] in near and c["spot"] != "fort"] or \
        [c["spot"] for c in design["camps"] if c["spot"] in near]


# 모의 플레이어가 돈을 쓰는 법. 앞에 적은 것부터 살 수 있는 만큼 산다.
BUYS = {"base": ("base",), "veteran": ("veteran",), "hero": ("hero",),
        "hero+base": ("hero", "base"), "hero+veteran": ("hero", "veteran"),
        "veteran+base": ("veteran", "base"), "base+veteran": ("base", "veteran")}
STYLES = {
    "think": "다음 진영을 보고 길과 살 것을 고른다",
    "mix": "아무 길이나 가고 돈이 생기는 대로 섞어 산다",
    "base": "기본 병사만 산다", "veteran": "정예만 산다",
    "hero+base": "영웅과 기본만 산다", "hero+veteran": "영웅과 정예만 산다",
}


class Side:
    """한 편의 병력과 지갑."""

    def __init__(self, design, stats, team):
        self.design, self.team = design, team
        self.f = [{t: facts(stats, s["unit"]) for t, s in design["lineages"][k]["tiers"].items()}
                  for k in team]
        self.ore = [design["lineages"][k]["ore"] for k in team]
        self.medals = [0] * len(team)
        self.army: list[tuple[int, str]] = []        # (주인, 단계). 진영마다 체력이 다시 찬다
        for p, k in enumerate(team):
            self.army += [(p, "base")] * design["lineages"][k]["start"]

    def copy(self):
        new = object.__new__(Side)
        new.design, new.team, new.f = self.design, self.team, self.f
        new.ore, new.medals, new.army = self.ore[:], self.medals[:], self.army[:]
        return new

    def tier(self, p, t):
        return self.design["lineages"][self.team[p]]["tiers"][t]

    def value(self):
        return sum(self.tier(p, t)["price"] / self.tier(p, t).get("pack", 1) for p, t in self.army)

    def shop(self, p, buy, rng):
        while True:
            for t in (buy or rng.sample(("base", "veteran", "hero"), 3)):
                s = self.tier(p, t)
                if (self.ore[p] >= s["price"] and self.medals[p] >= s.get("medals", 0)
                        and self.army.count((p, t)) < s["cap"]):
                    self.ore[p] -= s["price"]
                    self.medals[p] -= s.get("medals", 0)
                    self.army += [(p, t)] * s.get("pack", 1)
                    break
            else:
                return

    def reward(self, camp):
        gift = camp["reward"]
        for p in range(len(self.team)):
            self.ore[p] += gift.get("ore", 0)
            self.medals[p] += gift.get("medals", 0)
            for t, n in gift.get("units", {}).items():
                self.army += [(p, t)] * n


def assault(side: Side, foes: list[Body], rng) -> float:
    """진영 하나를 어택땅으로 친다. 산 병력만 남고, 잡은 만큼 돈을 받는다."""
    bodies, turn = [], rng.uniform(0, 6.3)
    for p, t in side.army:
        s = side.tier(p, t)
        b = Body(t, 0, s, side.f[p][t], 0, 0, p)
        lane = rng.uniform(-70, 70)
        back = rng.uniform(420, 470 + 6 * len(side.army)) - min(b.f["range"], 160) * -.4
        b.x = back * math.cos(turn) - lane * math.sin(turn)
        b.y = back * math.sin(turn) + lane * math.cos(turn)
        bodies.append(b)
    before = {}
    for b in foes:
        before[b.role] = before.get(b.role, 0) + 1
    seconds = fight(bodies, foes, rng)
    for b in foes:
        before[b.role] -= 1
        b.sh = b.sh0
    for role, dead in before.items():
        if role != "core":
            for p in range(len(side.team)):
                side.ore[p] += dead * bounty(side.design, role, len(side.team))
    side.army = [(b.owner, b.role) for b in bodies]
    return seconds


def defenders(design, stats, camp, n, rng) -> list[Body]:
    scale, foes = design["rules"]["enemy_hp_percent"] / 100, []
    for role, count in garrison(design, camp, n).items():
        f = facts(stats, design["enemies"][role]["unit"])
        for _ in range(count):
            a, r = rng.uniform(0, 6.3), rng.uniform(60, 190)
            foes.append(Body(role, 1, design["enemies"][role], f,
                             r * math.cos(a), r * math.sin(a), hp_scale=scale))
    foes.append(Body("core", 1, design["cores"]["fort" if camp["spot"] == "fort" else "camp"],
                     {"size": 3, "speed": 0, "weapon": 130, "range": 0, "cooldown": 1, "kind": 3,
                      "splash": (0, 0, 0), "hits": 1}, 0, 0))
    return foes


def plan(side: Side, stats, spots, camps, rng, foes=None):
    """길과 살 것을 머릿속으로 한 번씩 쳐 보고 가장 덜 잃는 쪽을 고른다."""
    best = None
    for spot in spots:
        for name, buy in BUYS.items():
            trial = side.copy()
            for p in range(len(side.team)):
                trial.shop(p, buy, rng)
            worth = trial.value() + sum(trial.ore)
            enemy = [_again(b) for b in foes] if foes else \
                defenders(side.design, stats, camps[spot], len(side.team), rng)
            total = sum(b.hp + b.sh for b in enemy)
            assault(trial, enemy, rng)
            left = trial.value() + sum(trial.ore) - worth
            # 못 깨면 크게 깎는다. 비슷하면 훈장을 주는 곳을 먼저 간다.
            score = left - 3000 * sum(b.hp + b.sh for b in enemy) / total \
                + 60 * camps[spot]["reward"].get("medals", 0)
            if best is None or score > best[0]:
                best = (score, spot, buy)
    return best[1], best[2]


def _again(b: Body) -> Body:
    new = object.__new__(Body)
    for k in Body.__slots__:
        setattr(new, k, getattr(b, k))
    new.wait, new.target = 0, None
    return new


def play(design: dict, stats: dict, team: list[str], seed: int, style: str = "mix") -> dict:
    """처음부터 끝까지 한 판. `style` 은 STYLES 의 이름이다."""
    rng = random.Random(f"{seed}:{style}")
    n, side = len(team), Side(design, stats, team)
    camps = {c["spot"]: c for c in design["camps"]}
    cleared, here, seconds, trace = [], "base", 0.0, []
    while len(cleared) < len(camps):
        spots, foes, tries = frontier(design, cleared), None, 0
        spot = rng.choice(spots)
        while foes is None or foes:
            tries += 1
            buy = BUYS.get(style)
            if style == "think":
                spot, buy = plan(side, stats, [spot] if foes else spots, camps, rng, foes)
            for p in range(n):
                side.shop(p, buy, rng)
            if not side.army:
                return {"won": False, "at": spot, "minutes": seconds / 60, "trace": trace}
            if foes is None:
                foes = defenders(design, stats, camps[spot], n, rng)
            walk = lane_length(design, here, spot) * 32 / 4 / FPS
            seconds += walk * (1 if tries == 1 else 2) + assault(side, foes, rng) + 15
        side.reward(camps[spot])
        cleared.append(spot)
        trace.append((spot, tries, round(side.value())))
        here = spot
    return {"won": True, "at": "", "minutes": seconds / 60, "trace": trace}


def teams(design) -> dict[int, list[list[str]]]:
    """재 볼 구성: 혼자, 같은 부대 둘, 서로 다른 셋과 넷."""
    ks = list(design["lineages"])
    n = len(ks)
    return {1: [[k] for k in ks], 2: [[k] * 2 for k in ks],
            3: [[ks[i], ks[(i + 1) % n], ks[(i + 3) % n]] for i in range(n)],
            4: [[k for k in ks if k != skip][:4] for skip in ks]}


def table(design, stats, team_list, style, runs) -> list[dict]:
    rows = []
    for team in team_list:
        got = [play(design, stats, team, r, style) for r in range(runs)]
        stuck = {}
        for r in got:
            if not r["won"]:
                stuck[r["at"]] = stuck.get(r["at"], 0) + 1
        rows.append({"team": team, "style": style, "win": sum(r["won"] for r in got) / runs,
                     "minutes": sum(r["minutes"] for r in got) / runs, "stuck": stuck})
    return rows


def load_stats():
    import subprocess
    cli = os.environ.get("SPLASH_CLI", "splash-cli")
    install = os.environ.get("SC_INSTALL")
    if not install:
        raise SystemExit("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return json.loads(subprocess.run([cli, "unit-stats", install, "--json"],
                                     capture_output=True, check=True).stdout)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--design", default=os.path.join(HERE, "data", "design.json"))
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--players", type=int, choices=(1, 2, 3, 4), default=1)
    ap.add_argument("--style", action="append", choices=list(STYLES),
                    help="돈 쓰는 법. 여러 번 적을 수 있다. 안 적으면 모두")
    ap.add_argument("--extra", action="append", default=[], help="recipe.py 의 --extra 와 같다")
    ap.add_argument("--only", help="이 부대가 든 구성만 잰다")
    a = ap.parse_args()
    with open(a.design, encoding="utf-8") as fp:
        design = json.load(fp)
    for path in a.extra:
        import recipe
        with open(path, encoding="utf-8") as fp:
            design = recipe.grow(design, json.load(fp).get("design", {}))
    stats = load_stats()
    for style in a.style or STYLES:
        group = [t for t in teams(design)[a.players] if not a.only or a.only in t]
        rows = table(design, stats, group, style, a.runs)
        print(f"{a.players}인 {style:<13}{STYLES[style]}: 평균 {sum(r['win'] for r in rows) / len(rows):.0%}",
              flush=True)
        for r in rows:
            print(f"   {'+'.join(r['team']):<24} {r['win']:>4.0%}  막힌 곳 {r['stuck']}", flush=True)


if __name__ == "__main__":
    main()
