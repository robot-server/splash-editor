"""설계 둘이 얼마나 닮았는지 잰다. 예시를 베껴 조금 고친 맵이 나오지 않게 한다.

섬 모양은 뒤집거나 돌린 것도 같은 것으로 센다. 기준은 LIMITS 에 있고 까닭은 NOTES.md 의 "닮음" 에 있다.
"""
from __future__ import annotations

import terrain
from missions import SPEC

LIMITS = {"모양": 2, "차례": .5, "유닛": .34, "수치": 2, "글": 2}
SAME = .9                                    # 겹치는 넓이 ÷ 합친 넓이. 1타일씩 늘린 섬도 같은 것으로 잡힌다


def cells(m: dict) -> set[tuple[int, int]]:
    w, h = m["size"]
    return {(x, y) for x in range(w) for y in range(h) if terrain.inside(m["land"], x + .5, y + .5) > 0}


def turns(shape: set) -> list[set]:
    """뒤집고 돌린 여덟 가지. 왼쪽 위를 (0, 0) 으로 맞춘다."""
    out = []
    for flip in (1, -1):
        now = {(x * flip, y) for x, y in shape}
        for _ in range(4):
            now = {(-y, x) for x, y in now}
            left, top = min(x for x, _ in now), min(y for _, y in now)
            out.append({(x - left, y - top) for x, y in now})
    return out


def alike(a: dict, b: dict) -> bool:
    one, two = cells(a), cells(b)
    if not one or not two or min(len(one), len(two)) < SAME * max(len(one), len(two)):
        return False
    base = turns(one)[3]                     # 네 번 돌리면 제자리다
    return any(len(base & t) >= SAME * len(base | t) for t in turns(two))


def numbers(m: dict) -> tuple:
    return tuple((k, str(m[k])) for k in SPEC[m["kind"]]["numbers"])


def compare(d: dict, other: dict) -> dict[str, list]:
    """갈래마다 같은 것의 목록."""
    mine, theirs = d["missions"], other["missions"]
    order = [m["kind"] for m in theirs]
    pairs = set(zip(order, order[1:]))
    kinds = [m["kind"] for m in mine]
    texts = {t for m in theirs for t in m["text"].values()} | {t for t in other["text"].values() if isinstance(t, str) and len(t) > 9}
    return {
        "모양": [m["id"] for m in mine if any(alike(m, o) for o in theirs)],
        "차례": [f"{a}→{b}" for a, b in zip(kinds, kinds[1:]) if (a, b) in pairs],
        "유닛": [m["id"] for m in mine if any(m["kind"] == o["kind"] and m["units"] == o["units"] for o in theirs)],
        "수치": [m["id"] for m in mine if any(m["kind"] == o["kind"] and numbers(m) and numbers(m) == numbers(o) for o in theirs)],
        "글": [t[:20] for m in mine for t in m["text"].values() if t in texts] + [k for k, t in d["text"].items() if isinstance(t, str) and t in texts],
    }


FIX = {"모양": "land 와 size 를 새로 그리세요. 뒤집거나 돌린 것도 같은 모양입니다", "차례": "missions 의 kind 차례를 컨셉에 맞게 다시 짜세요",
       "유닛": "units 를 컨셉에 맞는 유닛으로 바꾸세요(--units)", "수치": "과제의 수를 이 맵의 유닛에 맞게 다시 잡으세요", "글": "이 맵의 상황에 맞게 새로 쓰세요"}


def judge(d: dict, other: dict, name: str) -> list[str]:
    bad = []
    for part, same in compare(d, other).items():
        limit = LIMITS[part]
        most = limit if limit >= 1 else int(limit * len(d["missions"]))
        if len(same) > most:
            bad.append(f"{part}: {name} 와 같은 것이 {len(same)}개입니다({most}개까지). {', '.join(same[:6])}. {FIX[part]}")
    return bad
