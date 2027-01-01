"""설계 둘이 얼마나 닮았는지 잰다. 예시를 베껴 조금 고친 맵이 나오지 않게 한다. 뒤집거나 돌린 모양도 같은 것으로 센다."""
from __future__ import annotations

import form
import terrain

SAME = .88                                   # 겹치는 넓이 ÷ 합친 넓이


def cells(a: dict) -> set:
    w, h = a["size"]
    return {(x, y) for x in range(w) for y in range(h) if terrain.inside(a["land"], x + .5, y + .5) > 0}


def turns(shape: set) -> list[set]:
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
    if len(one) < 90 or not two or min(len(one), len(two)) < SAME * max(len(one), len(two)):
        return False                         # 아주 작은 터는 모양이 비슷할 수밖에 없다
    base = turns(one)[3]
    return any(len(base & t) >= SAME * len(base | t) for t in turns(two))


def lands(d: dict) -> dict:
    out = {"lobby": d["lobby"]} if "lobby" in d else {}
    for m in d["rooms"]:
        out[m["id"]] = m
        if "arena" in m:
            out[m["id"] + ".arena"] = m["arena"]
    return out


def numbers(m: dict) -> tuple:
    return tuple((k, str(m[k])) for k, row in form.own(m["kind"])[0].items() if row[0] in ("int", "ints", "both", "groups", "pairs", "waves", "mix") and k in m)


def judge(d: dict, other: dict, name: str) -> list[str]:
    mine, theirs, bad = d["rooms"], other["rooms"], []
    n, order = len(mine), [m["kind"] for m in theirs]
    pairs = set(zip(order, order[1:]))
    now = [m["kind"] for m in mine]
    texts = {t for m in theirs for t in m["text"].values()} | {t for t in other["text"].values() if isinstance(t, str) and len(t) > 12}
    twin = lambda f: [m["id"] for m in mine if any(m["kind"] == o["kind"] and f(m) and f(m) == f(o) for o in theirs)]
    for what, same, most, fix in (
            ("모양", [k for k, a in lands(d).items() if any(alike(a, b) for b in lands(other).values())], 1, "land 를 새로 그리세요. 뒤집거나 돌린 것도 같은 모양입니다"),
            ("차례", [f"{a}→{b}" for a, b in zip(now, now[1:]) if (a, b) in pairs], n // 2, "rooms 의 차례를 컨셉에 맞게 다시 짜세요"),
            ("유닛", twin(lambda m: m["units"]), n // 3, "units 를 컨셉에 맞게 바꾸세요(--units)"),
            ("수치", twin(numbers), 1, "이 맵의 유닛과 크기에 맞게 수를 다시 잡으세요"),
            ("글", [t[:18] for m in mine for t in m["text"].values() if t in texts] + [k for k, t in d["text"].items() if isinstance(t, str) and t in texts], 2, "이 맵의 상황에 맞게 새로 쓰세요")):
        if len(same) > most:
            bad.append(f"{what}: {name} 와 같은 것이 {len(same)}개입니다({most}개까지). {', '.join(same[:6])}. {fix}")
    return bad
