"""설계가 예시나 앞서 만든 설계와 얼마나 같은지 잰다. 뒤집거나 돌린 구도도 같은 것으로 본다."""
from __future__ import annotations

import glob
import os
import re

import design as D

# 이보다 많이 겹치면 거절한다. 들어 있는 예시끼리는 모두 이 아래다
LIMIT = {"구도": .7, "유닛": .55, "구역의 무리": .4, "글": .3}


def spots(d) -> dict:
    """방의 자리를 0~1 로 줄인 것. 거점, 구역, 틈의 차례를 함께 본다."""
    wide, high = d["size"]
    rows = [("base", b["at"]) for b in D.bases(d)] + [("zone", z["at"]) for z in d["zones"]] + [("rift", r["at"]) for r in D.raids(d)["rifts"]]
    return [(kind, x / wide, y / high) for kind, (x, y) in rows]


def turned(rows):
    for _ in range(4):
        rows = [(k, 1 - y, x) for k, x, y in rows]
        yield rows
        yield [(k, 1 - x, y) for k, x, y in rows]


def near(a, b) -> float:
    """종류가 같고 가까운(맵의 1/8 안) 방의 비율."""
    left, hit = list(b), 0
    for k, x, y in a:
        best = min((r for r in left if r[0] == k), key=lambda r: abs(r[1] - x) + abs(r[2] - y), default=None)
        if best and abs(best[1] - x) + abs(best[2] - y) < .125:
            left.remove(best)
            hit += 1
    return hit / max(1, max(len(a), len(b)))


def share(a, b) -> float:
    left, hit, a = list(b), 0, list(a)
    for x in a:
        if x in left:
            left.remove(x)
            hit += 1
    return hit / max(1, len(a))


def words(x):
    if isinstance(x, str):
        yield re.sub(r"\{[^{}]*\}|\W|\d", "", x)
    elif isinstance(x, (list, dict)):
        for v in x.values() if isinstance(x, dict) else x:
            yield from words(v)


def alike(a, b) -> dict:
    cast = lambda d: [(w.split()[0].split(".")[0], u) for w, u, _ in D.fighters(d)]
    packs = lambda d: [(k, tuple(sorted((d["foes"][f]["unit"], n) for f, n in p["foes"].items()))) for k, z in enumerate(d["zones"]) for p in z["packs"]]
    talk = lambda d: [w for w in words(d["text"]) if len(w) > 8]
    return {"구도": max(near(spots(a), t) for t in turned(spots(b))), "유닛": share(cast(a), cast(b)), "구역의 무리": share(packs(a), packs(b)), "글": share(talk(a), talk(b))}


def copied(design, source=None, against=()) -> list:
    """기준을 넘게 겹치는 곳. 자기 자신과는 견주지 않는다."""
    if "similar" in design.get("bend", {}):
        return []
    bad = []
    for path in [*sorted(glob.glob(os.path.join(D.HERE, "examples", "*.json"))), *against]:
        if source and os.path.realpath(path) == os.path.realpath(source):
            continue
        hit = {k: v for k, v in alike(design, D.load(path)).items() if v > LIMIT[k]}
        if hit:
            bad.append(f"{os.path.basename(path)} 와(과) 너무 비슷합니다: " + ", ".join(f"{k} {v:.0%}(기준 {LIMIT[k]:.0%})" for k, v in hit.items())
                       + ". 새로 짜세요. 사용자가 일부러 비슷하게 해 달라고 했으면 그 말을 bend.similar 에 적으세요")
    return bad
