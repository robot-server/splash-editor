"""설계가 예시나 앞서 만든 설계와 얼마나 같은지 잰다. 뒤집거나 돌린 길도 같은 길로 본다."""
from __future__ import annotations

import glob
import os
import re

import land
from design import HERE, load

# 이보다 많이 겹치면 거절한다. 두 예시끼리는 모두 이 아래다
LIMIT = {"길 모양": .7, "라운드의 적": .34, "상점": .5, "글": .25}


def road(des, n=12):
    """길이 지나는 칸을 n x n 칸으로 줄인 그림."""
    pts = land.track(des)[::8]
    x0, y0, x1, y1 = min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts)
    return {(min(n - 1, int((x - x0) / (x1 - x0 + 1) * n)), min(n - 1, int((y - y0) / (y1 - y0 + 1) * n))) for x, y in pts}


def turned(cells, n=12):
    for _ in range(4):
        cells = {(n - 1 - y, x) for x, y in cells}
        yield cells
        yield {(n - 1 - x, y) for x, y in cells}


def words(x):
    """설계의 문장. 이름과 값만 다른 것은 같은 문장으로 본다."""
    if isinstance(x, str):
        yield re.sub(r"<[a-z]>|\W|\d", "", x)
    elif isinstance(x, (list, dict)):
        for v in x.values() if isinstance(x, dict) else x:
            yield from words(v)


def share(mine, theirs):
    left, hit, mine = list(theirs), 0, list(mine)
    for x in mine:
        if x in left:
            left.remove(x)
            hit += 1
    return hit / max(1, len(mine))


def alike(a, b):
    me, best = road(a), 0
    for other in turned(road(b)):
        best = max(best, len(me & other) / len(me | other))
    foes = lambda d: [(n, d.foes[f]["unit"]) for n, r in enumerate(d.rounds, 1) for f in r["foes"]]
    talk = lambda d: [w for k, v in d.texts.items() if k not in ("names", "words") and not k.startswith(("tag_", "trade_")) for w in words(v) if len(w) > 5]
    return {"길 모양": best, "라운드의 적": share(foes(a), foes(b)), "상점": share([(d["unit"], d["price"]) for d in a.shop.values()], [(d["unit"], d["price"]) for d in b.shop.values()]),
            "글": share(talk(a), talk(b))}


def copied(des, source=None, against=()):
    """기준을 넘게 겹치는 곳. 자기 자신과는 견주지 않는다."""
    if "similar" in des.data.get("bend", {}):
        return
    for path in [*sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))), *against]:
        if source and os.path.realpath(path) == os.path.realpath(source):
            continue
        hit = {k: v for k, v in alike(des, load(path)).items() if v > LIMIT[k]}
        if hit:
            yield (f"bend.similar: {os.path.basename(path)} 와(과) 너무 비슷합니다: " + ", ".join(f"{k} {v:.0%}(기준 {LIMIT[k]:.0%})" for k, v in hit.items())
                   + ". 새로 짜세요. 사용자가 일부러 비슷하게 해 달라고 했으면 그 말을 bend.similar 에 적으세요")
