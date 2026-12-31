"""설계 둘이 얼마나 닮았는지 잰다. 예시를 베껴 조금 고친 맵이 나오지 않게 한다. 기준은 LIMIT 두 개에 있다."""
import glob
import json
import os

from design import HERE, RecipeError, plain, read_json

SHARE, LIMIT = .5, 2                 # 한 갈래에서 절반 넘게 같으면 닮은 것으로 치고, 닮은 갈래가 이만큼이면 거절한다
FIX = {"부대": "squads 를 이 컨셉에 맞는 유닛과 수로 새로 짜세요", "라운드": "rounds 의 차례, 무리, 나오는 곳을 새로 짜세요", "마법": "spells 의 효과와 수치를 새로 잡으세요",
       "적": "foes 를 다른 유닛과 수치로 바꾸세요", "자리": "places 의 구도와 좌표를 새로 그리세요", "글": "texts 를 이 맵의 상황에 맞게 새로 쓰세요"}


def parts(d):
    """갈래마다 견줄 조각. 이름과 표시처럼 겉만 다른 것은 뺀다."""
    dump = lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False)
    unit = {f: r["unit"] for f, r in d["foes"].items()}
    named = lambda row: {unit.get(k, k): v for k, v in row.items()} if isinstance(row, dict) else row
    p = d["places"]
    return {
        "부대": [dump(s["units"]) for s in d["squads"].values()],
        "라운드": [dump([i, named(r.get("foes", {})), unit.get(r.get("boss")), r.get("gate", 0),
                       [[named(w["foes"]), w.get("gate", 0)] for w in r["waves"]] if isinstance(r.get("waves"), list) else r.get("waves", 1)]) for i, r in enumerate(d["rounds"])],
        "마법": [dump({k: v for k, v in s.items() if k not in ("id", "name", "tip", "sign", "sound", "weight", "summon")} | {"summon": s.get("summon", {}).get("count")}) for s in d["spells"]],
        "적": [dump([r["unit"], r.get("hp"), r.get("damage")]) for r in d["foes"].values()],
        "자리": [dump([k, x]) for k in ("camp", "hall", "portal", "goal", "core") if k in p for x in [p[k]]] + [dump(["gate", g]) for g in p["gates"]]
        + [dump(["pen", pen["at"]]) for room in p.get("rooms", []) for pen in room["pens"]] + [dump(["tower", t]) for t in p["towers"]],
        "글": [plain(t).strip() for t in d["texts"].values() if isinstance(t, str) and len(plain(t).strip()) > 9],
    }


def compare(d, other):
    """갈래마다 같은 것의 비율."""
    mine, theirs = parts(d), parts(other)
    return {k: sum(x in theirs[k] for x in v) / max(1, len(v)) for k, v in mine.items()}


def refuse(d, path, against=(), tell=print):
    """예시와 먼저 만든 맵 가운데 하나라도 많이 닮으면 거절한다."""
    bad = []
    for other in [*sorted(glob.glob(os.path.join(HERE, "examples", "*", "design.json"))), *against]:
        name = os.path.basename(os.path.dirname(os.path.abspath(other))) or other
        if os.path.realpath(other) == os.path.realpath(path):
            tell(f"참고: 예시 {name} 을 그대로 만듭니다. 새 맵이 아닙니다.")
            continue
        same = {k: v for k, v in compare(d.data, read_json(other)).items() if v > SHARE}
        if len(same) >= LIMIT:
            bad.append(f"{name} 와 너무 닮았습니다: " + ", ".join(f"{k} {v:.0%}" for k, v in same.items()) + ". " + ". ".join(FIX[k] for k in same))
    if bad and "similar" in d.bend:
        tell(f"참고: 닮았지만 만듭니다({d.bend['similar']}). " + " / ".join(bad))
    elif bad:
        raise RecipeError("다른 맵과 너무 닮아 만들지 않습니다.\n" + "\n".join("  - " + b for b in bad) + "\n사용자가 비슷하게 해 달라고 했으면 bend.similar 에 그 말을 적으세요.")
