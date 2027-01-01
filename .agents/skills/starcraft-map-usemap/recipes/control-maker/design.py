"""설계를 읽는다: 꼴이 맞는지 보고, 줄여 적은 것을 펴고, 안 적은 칸을 무엇으로 채웠는지 알린다.

settle 을 거친 설계만 다른 파일이 읽는다. 채운 것은 notes 에 남아 화면에 나온다.
"""
from __future__ import annotations

import copy

import fight
import ground
import rules
from ground import scmap  # noqa: F401  (공통 스크립트 폴더를 길에 올린다)
import unit_facts

BEND = {"similar": "예시와 비슷해도 만든다", "eud": "얹는 트리거에 EUD 를 받는다"}
LEVELS = {"easy": (.45, .95), "normal": (.25, .6), "hard": (.1, .35), "brutal": (.01, .15)}      # 짤 수 있는 부대 가운데 이기는 비율
PAY = {"clear": "깬 사람", "fail": "남은 깼는데 못 깬 사람", "nobody": "아무도 못 깼을 때 만든 사람", "nobody_rest": "아무도 못 깼을 때 나머지",
       "all_clear": "모두 깼을 때 만든 사람", "per_fail": "만든 사람이 깼을 때 못 깬 사람 하나마다", "late": "시간 안에 못 만든 사람"}
SOUNDS = ("your_turn", "ready", "clear", "fail", "win", "lose", "tie")
LABELS = ("civilian", "start_spot", "button", "to_mine", "to_foe")          # 비콘 이름표는 쓰는 것만 더 있어야 한다
STATS = ("hp", "shields", "armor", "damage", "name")
FACTS = {"from", "needs", "price", "foe", "tech", "upgrade", "speed", "reach", "body", "flyer", "support", "energy", "hangar", "brood", "egg", "becomes", "like"}

COMMON = {"lives", "goal", "max_turns", "make", "fight", "ready", "cap", "foe_cap", "boards", "solo_lives", "purse_mine", "purse_foe", "purse_total",
          *(f"score_{k}" for k in PAY)}

TOP = {"concept", "choices", "people", "map", "terrain", "decor", "grounds", "hall", "roster", "units", "goals", "orders", "turn", "watch", "rules", "solo", "sounds",
       "text", "bend", "people_why"}
NEED = ("concept", "choices", "map", "terrain", "grounds", "hall", "roster", "goals", "orders", "rules", "text")


class Bad(ValueError):
    def __init__(self, rows: list[str]):
        super().__init__("\n".join(rows))
        self.rows = rows


def unfit(u: str) -> list[str]:
    """명단에 넣으면 놀이가 안 되는 까닭. 비어 있으면 어떤 유닛이든 된다."""
    if not unit_facts.table()[u]["staredit_group"] & 8:
        return ["건물이나 물건이라 마당에서 칸으로 보낼 수 없습니다"]
    return unit_facts.limits(u) or ([] if unit_facts.pace(u) else ["스스로 못 움직여 마당에서 칸으로 보낼 수 없습니다"])


def borrowed(u: str) -> dict:
    """유닛 표(units.json)에 없는 유닛의 사실. 공용 표와 버튼 검사의 기술 표에서 가져온다."""
    import check_buttons as buttons
    row, armed = unit_facts.table()[u], unit_facts.gun(u) or unit_facts.gun(u, "air")
    holds = lambda *tables: sorted({i for t in tables for i, who in t.items() if row["id"] in who})
    return {"speed": unit_facts.pace(u, True), "body": round(sum(row["body"]) / 4), "foe": bool(armed), "flyer": row["flyer"], "support": not armed,
            "tech": holds(buttons.TUSE, buttons.TFREE), "upgrade": holds(buttons.UUSE), "from": "shelf",
            **({"energy": 60} if row["spellcaster"] else {}), **({"hangar": 5} if u in unit_facts.AMMO else {})}


def messages(d: dict) -> dict[str, set]:
    """이 설계에서 나오는 알림마다 그 칸에서만 쓸 수 있는 값."""
    win, pay, places = d["rules"]["win"], d["rules"]["score"], d["hall"]["buttons"]
    out = {"your_turn": set(), "their_turn": {"color"}, "full": {"room"}, "not_ready": set(), "cleared_mine": set(), "cleared_foe": set(), "late": set(),
           "late_other": {"color"}, "ready": {"task", "act"}, "clear": set(), "wiped": set(), "time_up": set(), "kept": set(), "lost": set(), "own_trap": set(),
           "nobody": set(), "win": set(), "lose": set(), "tie": set()}
    sides = {e["side"] for e in d["roster"].values()}
    extra = {"not_foe": ({"mine"} <= sides, set()), "not_mine": ({"foe"} <= sides, set()), "ground": ("ground" in places, {"name"}),
             "flip0": ("flip" in places, set()), "flip1": ("flip" in places, set()), "goal": ("goal" in places, {"task"}), "order": ("order" in places, {"act"}),
             "gave_up": ("give_up" in d["hall"], set()), "out": (win["by"] == "lives", set()), "trapped": (pay["per_fail"], {"n"}),
             "too_easy": (pay["all_clear"], set()), "over": (bool({"mine", "foe"} & set(d["rules"]["purse"] or {})), {"budget"}),
             "cleared_all": (d["rules"]["purse"], set()), "bad_mix": ("hold" in d["goals"] and "guard" in d["orders"], set()), "alone": ("solo" not in d, set())}
    if d["rules"]["purse"]:
        del out["cleared_foe"]
        if "solo" not in d:
            del out["cleared_mine"]
    out |= {k: v for k, (on, v) in extra.items() if on}
    if "solo" in d:
        out |= {"solo_rule": set(), "solo_board": {"n", "name", "foe", "purse", "task", "act"}, "foe_fixed": set(), "late_solo": set(), "solo_fail": set(),
                "solo_clear": set(), "solo_win": set(), "solo_lose": set()}
    return out


def settle(raw: dict, units: dict) -> tuple[dict, dict, list[str]]:
    """(편 설계, 명단 유닛의 사실, 알릴 것). 꼴이 틀리면 Bad 를 낸다."""
    d, bad, notes = copy.deepcopy(raw), [], []
    bad += [f"{k}: 빠졌습니다" for k in NEED if k not in d] + [f"{k}: 모르는 칸입니다" for k in d if k not in TOP]
    most = ground.MOST_PEOPLE
    if "people" not in d:
        d["people"] = most
        notes.append(f"people 을 안 적어 가장 많은 {most}명으로 만듭니다")
    if not isinstance(d["people"], int) or isinstance(d["people"], bool) or not 1 <= d["people"] <= most:
        bad.append(f"people: 1~{most} 입니다")
    elif d["people"] < most and not str(d.get("people_why", "")).strip():
        bad.append(f"people: {most}명까지 되는데 {d['people']}명입니다. 빈자리를 남기지 마세요. 사용자가 바랐거나 컨셉에 꼭 필요하면 그 까닭을 people_why 에 적으세요")
    if bad:
        raise Bad(bad)

    def table(at: str, got, need: dict, may: dict = {}) -> bool:
        """got 이 need 의 칸을 다 갖고 모르는 칸이 없는지."""
        n = len(bad)
        if not isinstance(got, dict):
            bad.append(f"{at}: 묶음({{ }})이어야 합니다")
            return False
        for k, kind in need.items():
            if k not in got:
                bad.append(f"{at}.{k}: 빠졌습니다")
        for k, v in got.items():
            kind = need.get(k, may.get(k))
            if kind is None:
                bad.append(f"{at}.{k}: 모르는 칸입니다. 쓸 수 있는 것: {', '.join([*need, *may])}")
            elif not isinstance(v, kind) or isinstance(v, bool) and kind is int:
                bad.append(f"{at}.{k}: {getattr(kind, '__name__', kind)} 이어야 합니다")
        return len(bad) == n

    def look(at: str, got, default: dict) -> dict:
        got = default | ({} if got is None else got)
        table(at, got, {"way": str, "shape": str, "floor": str}, {"marks": list, "wall": bool})
        if got.get("way") not in ("isom", "rect"):
            bad.append(f"{at}.way: isom(붓으로 그린 절벽) 이나 rect(타일을 네모로 바로 깔기) 입니다")
        return got

    def ints(at: str, v, n: int) -> None:
        if not isinstance(v, list) or len(v) != n or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v):
            bad.append(f"{at}: 숫자 {n}개여야 합니다")

    # 땅
    table("map", d["map"], {"size": list, "tileset": int})
    table("terrain", d["terrain"], {"base": str, "way": str}, {"order": list, "under": str, "shapes": list})
    way = d["terrain"].get("way", "isom")
    for n, g in enumerate(d["grounds"], 1):
        at = f"grounds[{n}]"
        if table(at, g, {"name": str, "size": list, "at": list, "a": list, "b": list, "look": dict}, {"back": list, "nest": list}):
            g["look"] = look(f"{at}.look", g["look"], {"way": way})
            for k in ("size", "a", "b"):
                ints(f"{at}.{k}", g[k], 2)
            if "flank" in d["orders"] and (len(g.get("back", [])) != 2):
                bad.append(f"{at}.back: 앞뒤로 나뉘어 오는 판(flank)이 있으니 a 에서 시작할 때와 b 에서 시작할 때 적이 나올 뒤쪽 자리 둘을 적으세요")

            if "raze" in d["goals"] and (len(g.get("nest", [])) != 2 or any(not isinstance(s, list) or len(s) != 2 for s in g["nest"])):
                bad.append(f"{at}.nest: 부술 건물(raze)이 있으니 a 에서 시작할 때와 b 에서 시작할 때 그 건물이 설 가운데 자리 둘을 적으세요. 적의 시작 자리 곁이되 비콘은 피합니다")

    # 고르는 것
    for k, all_ in (("goals", rules.GOALS), ("orders", rules.ORDERS)):
        if isinstance(d[k], list):
            d[k] = {x: {} for x in d[k]}
        if not isinstance(d[k], dict) or not d[k] or set(d[k]) - set(all_):
            bad.append(f"{k}: {', '.join(all_)} 가운데 하나 넘게 고르세요")
            raise Bad(bad)
    for g, v in d["goals"].items():
        table(f"goals.{g}", v, {"unit": str, "hp": int} if g == "raze" else {}, {"time": int})
    for k, values, default in (("turn", ("seat", "random"), "seat"), ("watch", ("all", "own"), "all")):
        if k not in d:
            d[k] = default
            notes.append({"turn": "turn 을 안 적어 자리 차례대로 만듭니다(random 이면 섞는다)",
                          "watch": "watch 를 안 적어 남의 경기장도 처음부터 보입니다(own 이면 자기 것만)"}[k])
        elif d[k] not in values:
            bad.append(f"{k}: {', '.join(values)} 가운데서 고르세요")

    # 명단
    facts, book = {}, units["units"]
    own = d.get("units", {})
    for u, f in own.items():
        if set(f) - FACTS:
            bad.append(f"units.{u}: 모르는 칸 {', '.join(sorted(set(f) - FACTS))}. 쓸 수 있는 것: {', '.join(sorted(FACTS))}")
    def known(u: str) -> dict:
        f = book.get(u, {}) | own.get(u, {})
        return (known(f["like"]) | {"from": "shelf"} | {k: v for k, v in f.items() if k != "like"}) if "like" in f else f
    for u, e in d["roster"].items():
        e = d["roster"][u] = {"price": e} if isinstance(e, int) else e
        f = known(u)
        if u not in fight.by_name():
            bad.append(f"roster.{u}: 그런 유닛이 없습니다. 이름은 units.json 이나 `splash-cli unit types` 의 것을 쓰세요")
            continue
        why = unfit(u)
        if why:
            bad.append(f"roster.{u}: {why[0]}. 다른 유닛으로 바꾸세요")
            continue
        if {"speed", "body", "foe"} - set(f):
            f, rough = borrowed(u) | f | {"shared": True}, unit_facts.rough(u)
            notes.append(f"roster.{u}: 유닛 표에 없어 빠르기, 몸집, 기술을 공용 표에서 읽었습니다"
                         + (f". 전투 어림이 힘을 잘 못 잽니다({rough})" if rough else "") + ". 게임에서 확인하세요")
        table(f"roster.{u}", e, {"price": int}, {"side": str, "from": str, "name": str, "hp": int, "shields": int, "armor": int, "damage": int})
        f = {"needs": [], "tech": [], "upgrade": [], "reach": 0} | f | ({"from": e["from"]} if "from" in e else {})
        if f.get("from") not in book and f.get("from") != "shelf" and f.get("from", "").split("+")[0] not in units["size"]:
            f["from"] = "shelf"
        e.setdefault("side", "both" if f["foe"] else "mine")
        if e["side"] not in ("both", "mine", "foe"):
            bad.append(f"roster.{u}.side: both, mine, foe 가운데서 고르세요")
        facts[u] = f
        if e["side"] != "mine" and not (unit_facts.gun(u) or unit_facts.gun(u, "air")):
            notes.append(f"roster.{u}: 적으로 넣을 수 있는데 스스로 때리는 무기가 없습니다. 게임에서 확인하세요")
        if e["side"] != "mine" and u == "Zerg Lurker":
            notes.append(f"roster.{u}: 땅에 묻혀야 때립니다. 컴퓨터가 스스로 묻는지 게임에서 확인하세요")
    hidden = [u for u in facts if d["roster"][u]["side"] != "mine" and (unit_facts.table()[u]["permanent_cloak"] or u == "Zerg Lurker")]
    if hidden and not any(unit_facts.table()[u]["detector"] for u in facts if d["roster"][u]["side"] != "foe"):
        notes.append(f"roster: {', '.join(hidden)} 를 적으로 넣을 수 있는데 우리 편에 숨은 유닛을 보는 것이 없습니다. Protoss Observer, Terran Science Vessel, Zerg Overlord 같은 유닛을 더하세요")

    # 공방
    hall = d["hall"]
    shelf, made = any(f["from"] == "shelf" for f in facts.values()), any(f["from"] != "shelf" for f in facts.values())
    spots = {b: list for b in ("start", "mine", "foe", *(k for k, v in (("ground", d["grounds"]), ("goal", d["goals"]), ("order", d["orders"])) if len(v) > 1))}
    table("hall", hall, {"box": list, "floor": str, "yard": list, "pen_mine": list, "pen_foe": list, "console": list, "seats": list, "buttons": dict,
                         **({"shop": list, "supply": list} if made else {}), **({"shelf": list} if shelf else {})},
          {"give_up": list, "looks": dict, "mine_floor": str, "foe_floor": str, "pad_width": int, "signs": dict, "picker": str, **({} if made else {"shop": list, "supply": list})})
    if isinstance(hall.get("buttons"), dict):
        table("hall.buttons", hall["buttons"], spots, {"flip": list})
        if "flip" not in hall["buttons"]:
            notes.append("hall.buttons.flip 이 없어 우리 편과 적의 자리를 바꿀 수 없습니다")
    if "give_up" not in hall:
        notes.append("hall.give_up 이 없어 싸우다 포기할 수 없습니다")
    if isinstance(hall.get("looks", {}), dict):
        rough = {k: hall.get("looks", {}).get(k) for k in ground.ZONES}
        bad += [f"hall.looks.{k}: 모르는 자리입니다. {', '.join(ground.ZONES)}" for k in hall.get("looks", {}) if k not in ground.ZONES]
        hall["looks"] = {k: look(f"hall.looks.{k}", v, {"way": way, "shape": "box", "floor": hall.get("floor", "")}) for k, v in rough.items()}
    hall.setdefault("pad_width", 5)
    hall.setdefault("signs", {})
    picker = hall.setdefault("picker", rules.CIV)
    row = unit_facts.table().get(picker)
    if not row:
        bad.append(f"hall.picker.{picker}: 그런 유닛이 없습니다. 이름은 `splash-cli unit types` 의 것을 쓰세요")
    else:
        why = ["저 혼자 돌아다녀 비콘을 밟습니다"] if any(w in picker for w in unit_facts.STRAY) else unfit(picker) or unit_facts.limits(picker, "placed")
        if row["flyer"]:
            why = ["날아서 경기장까지 갈 수 있어 살아 있는 우리 편으로 세어집니다"]
        if picker in d["roster"] or any(picker in (*f.get("becomes", []), f.get("egg")) for f in facts.values()):
            why = ["명단에 있는 유닛이라 판을 치울 때 함께 사라집니다"]
        if why:
            bad.append(f"hall.picker.{picker}: {why[0]}. 걸어 다니고 명단에 없는 유닛으로 바꾸세요")
        l, t, r, b = row["body"]
        hall["gap"] = max(.8, (max(l + r, t + b) + 4) / 32)              # 평소 자리에서 시민끼리의 간격(타일)
    spot = hall["signs"].get("start_spot", rules.MARK)
    if not spot.endswith("Beacon"):
        bad.append(f"hall.signs.start_spot.{spot}: 유닛이 밟고 서는 자리라 비콘이어야 합니다")
    if rules.FEEDER in d["roster"] and any(f["from"] == "Zerg Hive" for f in facts.values()):
        bad.append(f"roster.{rules.FEEDER}: 저그 건물에서 뽑는 맵은 이 유닛을 인구로 씁니다. Zerg Overlord 를 쓰거나 저그를 모두 진열대에서 파세요")
    for k, n in (("box", 4), ("shop", 4), ("yard", 4), ("pen_mine", 4), ("pen_foe", 4), ("supply", 4), ("shelf", 4), ("console", 2), ("seats", 2), ("give_up", 2)):
        if k in hall:
            ints(f"hall.{k}", hall[k], n)

    # 셈과 끝맺음
    r = d["rules"]
    if table("rules", r, {"win": dict, "score": dict, "cap": (int, list), "make": int, "ready": int, "fight": int, "rest": int}, {"purse": (dict, type(None))}):
        r["cap"] = [r["cap"]] * 2 if isinstance(r["cap"], int) else r["cap"]
        ints("rules.cap", r["cap"], 2)
        by = r["win"].get("by")
        if by == "lives":
            table("rules.win", r["win"], {"by": str, "start": int, "turns": int})
        elif by == "points":
            table("rules.win", r["win"], {"by": str, "goal": int, "turns": int}, {"start": int})
            r["win"].setdefault("start", 0)
        else:
            bad.append("rules.win.by: lives(목숨이 남은 마지막 한 사람) 나 points(점수를 먼저 채운 사람) 입니다")
        if table("rules.score", r["score"], {}, {k: int for k in PAY}):
            lost = [f"{k}({PAY[k]})" for k in PAY if k not in r["score"]]
            r["score"] = {k: r["score"].get(k, 0) for k in PAY}
            if lost:
                notes.append("rules.score 에 안 적어 0 으로 둔 것: " + ", ".join(lost))
        if "purse" not in r:
            notes.append("rules.purse 를 안 적어 만드는 사람이 마음껏 뽑습니다. {\"total\": 돈} 이나 {\"mine\": 돈, \"foe\": 돈} 으로 정할 수 있습니다")
        r.setdefault("purse", None)
        if r["purse"] is not None and set(r["purse"]) not in ({"total"}, {"mine", "foe"}):
            bad.append("rules.purse: {\"total\": 돈} 이나 {\"mine\": 돈, \"foe\": 돈} 입니다. 마음껏 뽑게 하려면 null")

    # 혼자 하는 판
    if "solo" in d:
        s = d["solo"]
        if table("solo", s, {"boards": list, "lives": int, "level": str}, {"order": str, "retry": bool}):
            s.setdefault("order", "listed")
            s.setdefault("retry", True)
            if s["order"] not in ("listed", "random"):
                bad.append("solo.order: listed(적은 차례) 나 random 입니다")
            if s["level"] not in LEVELS:
                bad.append(f"solo.level: {', '.join(LEVELS)} 가운데서 고르세요")
            for n, b in enumerate(s["boards"], 1):
                at = f"solo.boards[{n}]"
                if table(at, b, {"name": str, "foe": dict, "purse": int, "ground": int}, {"flip": int, "goal": str, "order": str}):
                    b["flip"] = b.get("flip", 0)
                    for k, one in (("goal", "goals"), ("order", "orders")):
                        b.setdefault(k, next(iter(d[one])))
                        if b[k] not in d[one]:
                            bad.append(f"{at}.{k}: {one} 에 있는 {', '.join(d[one])} 가운데서 고르세요")
    else:
        notes.append("solo 가 없어 혼자 들어오면 자기가 낸 판을 자기가 푸는 연습이 됩니다")
    if set(d.get("bend", {})) - set(BEND):
        bad.append("bend: 쓸 수 있는 이름은 " + ", ".join(f"{k}({v})" for k, v in BEND.items()))
    if set(d.get("sounds", {})) - set(SOUNDS):
        bad.append(f"sounds: 쓸 수 있는 때는 {', '.join(SOUNDS)}")

    # 글
    table("text", d["text"], {"title": str, "description": str, "objectives": str, "briefing": list, "board": str, "colors": list, "forces": dict, "names": dict,
                              "labels": dict, "goals": dict, "orders": dict, "messages": dict})
    if bad:
        raise Bad(bad)
    labels = [*LABELS, *hall["buttons"], *(["give_up"] if "give_up" in hall else []), *(["raze"] if "raze" in d["goals"] else []),
              *(["supply"] if any(f["from"] == "Zerg Hive" for f in facts.values()) else [])]
    for k, need in (("labels", labels), ("messages", messages(d)), ("goals", d["goals"]), ("orders", d["orders"]), ("names", d["roster"]), ("forces", ("people", "computer"))):
        bad += [f"text.{k}.{x}: 빠졌습니다" for x in need if x not in d["text"][k]]
        spare = [x for x in d["text"][k] if x not in need]
        if spare:
            notes.append(f"text.{k} 에서 안 쓰는 글: {', '.join(spare)}")
    if bad:
        raise Bad(bad)
    return d, facts, notes
