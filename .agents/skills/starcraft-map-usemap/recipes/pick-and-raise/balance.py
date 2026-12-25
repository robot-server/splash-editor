#!/usr/bin/env python3
"""난이도를 숫자로 본다: 설계 수치로 한 판을 끝까지 싸워 보는 모의기.

    python3 balance.py                  # 계열마다 1인·여럿 표
    python3 balance.py --runs 40 --json

게임을 돌리는 것이 아니다. 사거리·공격 간격·덩치·공격 형태는 설치본의
units.dat 에서, 체력·방어·피해·가격은 design.json 에서 읽어 네 프레임
간격으로 평면 위에서 싸운다. 모의 플레이어는 **어택땅만 한다**: 진영 하나를
고르면 물러서지 않고, 치고 빠지기도 집중 공격도 하지 않는다. 그래서 여기
나온 승률은 사람이 할 때의 바닥에 가깝다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
from concurrent.futures import ProcessPoolExecutor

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


def play(design: dict, stats: dict, team: list[str], seed: int) -> dict:
    rng = random.Random(seed)
    n = len(team)
    f = {r: facts(stats, e["unit"]) for r, e in design["enemies"].items()}
    for k, c in design["cores"].items():
        f["core:" + k] = {"size": 3, "speed": 0, "weapon": 130, "range": 0, "cooldown": 1,
                          "kind": 3, "splash": (0, 0, 0), "hits": 1}
    mine = [{t: facts(stats, s["unit"]) for t, s in design["lineages"][k]["tiers"].items()}
            for k in team]
    ore = [design["lineages"][k]["ore"] for k in team]
    medals = [0] * n
    army: list[Body] = []
    lost = 0

    def recruit(p, tier):
        s = design["lineages"][team[p]]["tiers"][tier]
        army.append(Body(tier, 0, s, mine[p][tier], 0, 0, p, s["price"] / s.get("pack", 1)))

    def have(p, tier):
        return sum(1 for b in army if b.owner == p and b.role == tier)

    def shop(p):
        """영웅이 먼저, 다음은 정예와 기본을 번갈아. 돈은 남기지 않는다."""
        tiers = design["lineages"][team[p]]["tiers"]
        while True:
            for tier in ("hero", *(("veteran", "base") if have(p, "base") >= 6
                                   and rng.random() < .6 else ("base", "veteran"))):
                s = tiers[tier]
                if (ore[p] >= s["price"] and medals[p] >= s.get("medals", 0)
                        and have(p, tier) < s["cap"]):
                    ore[p] -= s["price"]
                    medals[p] -= s.get("medals", 0)
                    for _ in range(s.get("pack", 1)):
                        recruit(p, tier)
                    break
            else:
                return
    for p, k in enumerate(team):
        for _ in range(design["lineages"][k]["start"]):
            recruit(p, "base")
    seconds, trace, here = 0.0, [], "base"
    hp_scale = design["rules"]["enemy_hp_percent"] / 100
    for camp in design["camps"]:
        foes = []
        for role, count in garrison(design, camp, n).items():
            for _ in range(count):
                a, r = rng.uniform(0, 6.3), rng.uniform(60, 190)
                foes.append(Body(role, 1, design["enemies"][role], f[role],
                                 r * math.cos(a), r * math.sin(a), hp_scale=hp_scale))
        kind = "fort" if camp["spot"] == "fort" else "camp"
        foes.append(Body("core", 1, design["cores"][kind], f["core:" + kind], 0, 0))
        tries, before = 0, sum(b.value for b in army)
        walk = lane_length(design, here, camp["spot"]) * 32 / 4 / FPS
        while foes:
            tries += 1
            for p in range(n):
                shop(p)
            if not army:
                return {"won": False, "at": camp["spot"], "minutes": seconds / 60,
                        "lost": lost, "trace": trace}
            side = rng.uniform(0, 6.3)
            for b in army:
                b.hp, b.sh, b.wait, b.target = b.hp0, b.sh0, 0, None
                lane = rng.uniform(-70, 70)
                back = rng.uniform(420, 470 + 6 * len(army)) - min(b.f["range"], 160) * -.4
                b.x = back * math.cos(side) - lane * math.sin(side)
                b.y = back * math.sin(side) + lane * math.cos(side)
            fallen_before = sum(b.value for b in army)
            alive = {}
            for b in foes:
                alive[b.role] = alive.get(b.role, 0) + 1
            seconds += walk * (1 if tries == 1 else 2) + fight(army, foes, rng) + 15
            lost += fallen_before - sum(b.value for b in army)
            for b in foes:
                alive[b.role] -= 1
                b.sh = b.sh0
            for role, dead in alive.items():
                if role != "core":
                    for p in range(n):
                        ore[p] += dead * bounty(design, role, n)
        for p in range(n):
            ore[p] += camp["reward"]
            medals[p] += design["rules"]["medals_per_camp"] if kind == "camp" else 0
        trace.append((camp["spot"], tries, round(sum(b.value for b in army) / max(1, before), 2)))
        here = camp["spot"]
    return {"won": True, "at": "", "minutes": seconds / 60, "lost": lost,
            "left": sum(b.value for b in army), "trace": trace}


def _job(a):
    design, stats, team, seed = a
    return play(design, stats, team, seed)


def table(design, stats, runs=16, workers=None):
    ks = list(design["lineages"])
    teams = [[k] for k in ks]
    teams += [[k] * 2 for k in ks]
    teams += [[ks[i], ks[(i + 1) % len(ks)], ks[(i + 3) % len(ks)]] for i in range(len(ks))]
    teams += [[k for k in ks if k != skip] for skip in ks]
    jobs = [(design, stats, t, 1000 * i + r) for i, t in enumerate(teams) for r in range(runs)]
    with ProcessPoolExecutor(workers or max(1, (os.cpu_count() or 2) - 2)) as ex:
        got = list(ex.map(_job, jobs, chunksize=2))
    rows = []
    for i, t in enumerate(teams):
        rs = got[i * runs:(i + 1) * runs]
        wins = [r for r in rs if r["won"]]
        stuck = {}
        for r in rs:
            if not r["won"]:
                stuck[r["at"]] = stuck.get(r["at"], 0) + 1
        again = {}
        for r in rs:
            for spot, tries, _ in r["trace"]:
                again.setdefault(spot, []).append(tries)
        rows.append({"team": t, "win": len(wins) / runs,
                     "minutes": sum(r["minutes"] for r in wins) / len(wins) if wins else None,
                     "lost": sum(r["lost"] for r in rs) / runs / len(t),
                     "stuck": stuck,
                     "tries": {k: round(sum(v) / len(v), 2) for k, v in again.items()}})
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
    ap.add_argument("--runs", type=int, default=16)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    with open(a.design, encoding="utf-8") as fp:
        design = json.load(fp)
    rows = table(design, load_stats(), a.runs)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    for r in rows:
        m = f"{r['minutes']:.0f}분" if r["minutes"] else "-"
        print(f"{len(r['team'])}인 {'+'.join(r['team']):<24} 승률 {r['win']:>4.0%}  {m:>4}  "
              f"잃은 병력 값 {r['lost']:>5.0f}  막힌 곳 {r['stuck']}  시도 {list(r['tries'].values())}")


if __name__ == "__main__":
    main()
