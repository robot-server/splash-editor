"""선택 항목. 설계의 options 에 적은 것만 켜진다. 적지 않으면 맵이 바이트까지 그대로다.

upgrades  돈을 뽑기에 쓸지 공격 강화에 쓸지 고른다.
missions  정해진 유닛을 모으면 보상을 한 번 받는다. 지금 합칠지, 모아서 받을지 고른다.
가격, 횟수, 시간, 유닛, 자리, 글은 모두 설계에서 온다. 이 파일에는 게임이 정한 번호와 건물만 있다.
"""
from __future__ import annotations

import collections
import math

import _design
from _design import CliError, PYLON

# 공격 업그레이드의 이름 → (번호, 하는 건물). 근접 공격은 뺐다. 사거리 3칸이 안 되는 유닛은 방어 유닛으로 못 쓴다.
LINES = {
    "infantry": (7, "Terran Engineering Bay"), "vehicle": (8, "Terran Armory"), "ship": (9, "Terran Armory"),
    "missile": (11, "Zerg Evolution Chamber"), "flyer": (12, "Zerg Spire"),
    "ground": (13, "Protoss Forge"), "air": (14, "Protoss Cybernetics Core"),
}
# 2단계부터 더 있어야 하는 건물. 없으면 버튼이 안 눌린다. 하이브는 레어 노릇도 한다.
MORE = {"infantry": "Terran Science Facility", "vehicle": "Terran Science Facility", "ship": "Terran Science Facility",
        "missile": "Zerg Hive", "flyer": "Zerg Hive", "ground": "Protoss Templar Archives", "air": "Protoss Fleet Beacon"}
FRAMES = 16                                                  # 카운트다운 1 = 16프레임
NEED = object()

SPEC = {
    "upgrades": {"houses": (NEED, dict), "needs": (None, dict), "lines": (NEED, list), "text": (NEED, dict)},
    "upgrades.houses": {"box": (NEED, list), "name": (NEED, str)},
    "upgrades.lines": {"line": (NEED, str), "cost": (NEED, int), "step": (NEED, int), "percent": (NEED, (int, float)),
                       "levels": (NEED, int), "time": (NEED, int)},
    "upgrades.text": {"start": (NEED, str), "head": (NEED, str), "line": (NEED, str)},
    "missions": {"list": (NEED, list), "text": (NEED, dict)},
    "missions.list": {"id": (NEED, str), "needs": (NEED, dict), "give": (NEED, dict), "take": (NEED, bool), "until": (None, int)},
    "missions.text": {"start": (NEED, str), "head": (NEED, str), "done": (NEED, str), "keep": (None, str), "take": (None, str),
                      "by": (None, str)},
}


def shape(options):
    """칸의 이름과 꼴만 본다. 여기서 걸리면 뜻을 볼 수 없어 바로 멈춘다."""
    bad = []

    def look(x, path, kind):
        spec = SPEC[kind]
        if not isinstance(x, dict):
            bad.append(f"{path}: {{ }} 로 묶은 칸이어야 합니다")
            return
        bad.extend(f"{path}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(spec)}" for k in x if k not in spec)
        for k, (need, kinds) in spec.items():
            if k not in x:
                if need is NEED:
                    bad.append(f"{path}.{k} 가 없습니다")
            elif not isinstance(x[k], kinds) or isinstance(x[k], bool) != (kinds is bool):
                bad.append(f"{path}.{k}: 값의 꼴이 틀렸습니다 ({x[k]!r})")
            elif kinds is str and not x[k].strip():
                bad.append(f"{path}.{k} 가 비었습니다")
    if not isinstance(options, dict):
        raise CliError("options 는 { } 로 묶은 칸이어야 합니다")
    known = [k for k in SPEC if "." not in k]
    for k in options:
        if k not in known:
            bad.append(f"options.{k}: 모르는 선택 항목입니다. 쓸 수 있는 것: {', '.join(known)}")
            continue
        look(options[k], f"options.{k}", k)
    if not bad:
        for k, x in options.items():
            look(x["text"], f"options.{k}.text", f"{k}.text")
        up, mi = options.get("upgrades"), options.get("missions")
        for i, x in enumerate(up["lines"] if up else ()):
            look(x, f"options.upgrades.lines[{i}]", "upgrades.lines")
        for part, name, x in ((p, n, x) for p in ("houses", "needs") for n, x in (up or {}).get(p, {}).items()):
            look(x, f"options.upgrades.{part}.{name}", "upgrades.houses")
            if isinstance(x, dict) and isinstance(x.get("box"), list) and (
                    len(x["box"]) != 4 or any(type(v) not in (int, float) for v in x["box"])):
                bad.append(f"options.upgrades.{part}.{name}.box: [왼쪽, 위, 오른쪽, 아래] 로 적습니다")
        for i, x in enumerate(mi["list"] if mi else ()):
            path = f"options.missions.list[{i}]"
            look(x, path, "missions.list")
            for k in ("needs", "give"):
                if isinstance(x, dict) and isinstance(x.get(k), dict) and (
                        not x[k] or any(type(n) is not int or n < 1 for n in x[k].values())):
                    bad.append(f"{path}.{k}: 역할마다 1 이상의 정수를 하나 이상 적습니다")
    if bad:
        raise CliError("선택 항목을 고쳐야 합니다.\n" + "\n".join(f"- {b}" for b in bad))


# --- 설계에서 뽑아 쓰는 것 ---

def upgrades(d):
    """여는 업그레이드. 번호 → 설계의 줄."""
    return {LINES[x["line"]][0]: x for x in d.options.get("upgrades", {}).get("lines", ()) if x["line"] in LINES}


def houses(d):
    """구역마다 놓는 강화 건물과, 2단계부터 있어야 하는 건물."""
    up = d.options.get("upgrades", {})
    return {**up.get("houses", {}), **up.get("needs", {})}


def missions(d):
    return d.options.get("missions", {}).get("list", [])


def gain(d, w):
    """무기 하나가 강화 한 번에 더 주는 피해. 안 여는 계열이면 0."""
    x = upgrades(d).get(w["line"])
    return max(1, round(w["damage"] * x["percent"] / 100)) if x else 0


def bonus(d, role):
    return gain(d, d.weapon(role) or d.weapon(role, True))


def users(d, number):
    return [r for r in d.defenders if (d.weapon(r) or d.weapon(r, True))["line"] == number]


def price(d, role):
    """그 역할 하나를 얻는 데 드는 돈의 어림. 합친 것은 재료 값의 합이다."""
    if role == "ore":
        return 1
    if role == "commander":
        return min((s["cost"] / s["give"]["commander"] for s in d.shops if s["give"].get("commander")), default=d.draw["cost"])
    m = next((m for m in d.merges if role in _design.outcomes(m) and role not in m["needs"]), None) if role not in d.draw["slots"] else None
    return sum(price(d, k) * n for k, n in m["needs"].items()) if m else d.draw["cost"]


# --- 뜻이 맞는지 ---

def check(d):
    return (_upgrades(d) if "upgrades" in d.options else []) + (_missions(d) if "missions" in d.options else [])


def _upgrades(d):
    bad, up, seen = [], d.options["upgrades"], set()
    ours = {(d.weapon(r) or d.weapon(r, True))["line"] for r in d.defenders}
    can = [k for k, (n, _) in LINES.items() if n in ours]
    if not up["lines"]:
        bad.append("upgrades.lines 가 비었습니다. 열 업그레이드를 하나 이상 적거나 upgrades 를 지우세요")
    want = set()
    for i, x in enumerate(up["lines"]):
        at = f"upgrades.lines[{i}]({x['line']})"
        if x["line"] not in LINES:
            bad.append(f"{at}: 모르는 업그레이드입니다. 이 설계의 유닛이 쓰는 것: {', '.join(can)}"); continue
        n, house = LINES[x["line"]]
        if n in seen:
            bad.append(f"{at}: 두 번 적었습니다")
        seen.add(n)
        if n not in ours:
            bad.append(f"{at}: 쓰는 유닛이 없어 돈만 버리는 버튼이 됩니다. 이 설계의 유닛이 쓰는 것: {', '.join(can)}")
        if house not in up["houses"]:
            bad.append(f"{at}: {house} 에서 합니다. upgrades.houses 에 그 건물의 box 와 name 을 적으세요")
        if x["levels"] > 1:
            want.add(MORE[x["line"]])
            if MORE[x["line"]] not in up.get("needs", {}):
                bad.append(f"{at}: 2단계부터 {MORE[x['line']]} 가 있어야 눌립니다. upgrades.needs 에 그 건물의 box 와 name 을 적으세요")
        if not 1 <= x["cost"] <= 5000 or x["step"] < 0:
            bad.append(f"{at}: cost 는 1~5000, step 은 0 이상입니다")
        if not 1 <= x["levels"] <= 60:
            bad.append(f"{at}: levels 는 1~60 입니다")
        if not 1 <= x["time"] <= d.rules["round_time"]:
            bad.append(f"{at}: time 은 1~{d.rules['round_time']} 입니다. 라운드마다 한 번은 올릴 수 있어야 합니다")
        if not 2 <= x["percent"] <= 100:
            bad.append(f"{at}: percent 는 2~100 입니다"); continue
        for r in users(d, n):
            w, more = d.weapon(r) or d.weapon(r, True), bonus(d, r)
            if not x["percent"] / 2 <= more / w["damage"] * 100 <= x["percent"] * 1.5:
                bad.append(f"{at}: {r} 의 한 발 피해가 {w['damage']} 뿐이라 한 번에 {more / w['damage']:.0%} 씩 오릅니다. "
                           "percent 나 그 유닛의 power 를 올리세요")
            if w["damage"] + more * x["levels"] > 65535:
                bad.append(f"{at}: {r} 의 피해가 65535 를 넘습니다. levels 나 percent 를 줄이세요")
    taken = {d.unit_of("core"): "본진", **{x["unit"]: f"보스 {b['id']}" for b in d.bosses for x in (b, b.get("guard")) if x},
             **({d.button("house"): "버튼 건물", d.food: "인구 건물", **{u: "버튼에 필요한 건물" for u in d.button_needs()}} if d.presses else {})}
    powered = d.presses and d.food == PYLON
    if powered:
        b = d.zone["boxes"]["pylon"]
        px, py = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    for unit, x in houses(d).items():
        at = f"upgrades.{'houses' if unit in up['houses'] else 'needs'}.{unit}"
        if unit in up["houses"] and unit not in {h for _, h in LINES.values()}:
            bad.append(f"{at}: 공격 업그레이드를 하는 건물이 아닙니다. {', '.join(sorted({h for _, h in LINES.values()}))} 가운데 고르세요"); continue
        if unit in up["houses"] and not any(LINES.get(l["line"], (0, 0))[1] == unit for l in up["lines"]):
            bad.append(f"{at}: 이 건물에서 여는 업그레이드가 없습니다. 지우거나 lines 에 넣으세요")
        if unit not in up["houses"] and unit not in want:
            bad.append(f"{at}: 여는 업그레이드에 필요한 건물이 아닙니다. 지우세요")
        if unit in taken:
            bad.append(f"{at}: {taken[unit]} 에 이미 쓰는 건물이라 이름과 체력이 섞입니다. 그쪽을 다른 건물로 바꾸거나 이 업그레이드를 빼세요")
        b, size = x["box"], (d.stats[unit]["place_w"], d.stats[unit]["place_h"])
        if any(v != int(v) for v in b) or (b[2] - b[0], b[3] - b[1]) != size:
            bad.append(f"{at}.box: 칸에 맞춘 {size[0]}x{size[1]} 상자로 적으세요")
        elif unit.startswith("Protoss") and not powered:
            bad.append(f"{at}: 파일런이 있어야 돌아갑니다. 버튼 건물을 프로토스로 하거나 다른 계열을 여세요")
        elif unit.startswith("Protoss") and math.hypot(((b[0] + b[2]) / 2 - px) / 7, ((b[1] + b[3]) / 2 - py) / 4) > 1:
            bad.append(f"{at}.box: pylon 에서 멉니다. 가로 7칸, 세로 4칸 안에 두어야 전기가 들어옵니다")
    return bad


def _missions(d):
    bad, rows, text = [], missions(d), d.options["missions"]["text"]
    kinds = set(d.owned())
    if not 1 <= len(rows) <= 6:
        bad.append("missions.list 는 1~6개입니다. 많으면 무엇을 모을지 읽다가 끝납니다")
    twice = [k for k, n in collections.Counter(m["id"] for m in rows).items() if n > 1]
    if twice:
        bad.append(f"missions.list 의 id 가 겹칩니다: {', '.join(twice)}")
    for i, m in enumerate(rows):
        at, total = f"missions 의 {m['id']}", sum(m["needs"].values())
        lost = (set(m["needs"]) - kinds) | (set(m["give"]) - kinds - {"ore"})
        if lost:
            bad.append(f"{at}: 없는 역할 {', '.join(sorted(lost))}. 쓸 수 있는 역할: {', '.join(d.owned())}"
                       + (" (give 에는 ore 도)" if set(m["give"]) & lost else "")); continue
        if not 2 <= total <= 8:
            bad.append(f"{at}: needs 는 모두 2~8기입니다")
        if any(m["needs"] == o["needs"] for o in rows[:i]):
            bad.append(f"{at}: needs 가 같은 미션이 또 있습니다")
        if not 1 <= m.get("until", 1) <= len(d.rounds):
            bad.append(f"{at}: until 은 1~{len(d.rounds)} 라운드입니다")
        if m["take"]:
            if any(m["needs"] == x["needs"] for x in d.merges):
                bad.append(f"{at}: 조합식과 재료가 똑같아 어느 쪽이 될지 알 수 없습니다. needs 를 바꾸세요")
            worth = sum(price(d, k) * n for k, n in m["give"].items())
            sold = sum((d.roles["commander"] if k == "commander" else d.slot(k)).get("refund", 0) * n for k, n in m["needs"].items()) if d.how("sell") else 0
            if worth <= sold:
                bad.append(f"{at}: 보상이 {worth:.0f}원어치인데 그냥 팔면 {sold}원입니다. give 를 올리세요")
        key = "take" if m["take"] else "keep"
        if key not in text:
            bad.append(f"missions.text.{key} 가 없습니다. 유닛이 {'사라진다고' if m['take'] else '그대로 남는다고'} 알리는 글입니다")
        if "until" in m and "{until}" not in text.get("by", ""):
            bad.append("missions.text.by 가 없거나 {until} 이 빠졌습니다. 언제까지인지 알려야 합니다")
    return bad


# --- 글 ---

def needs_text(d, needs):
    t = d.text
    return t["recipe_join"].join(t["recipe_need"].format(name=d.name(k), n=n) for k, n in needs.items())


def start_lines(d):
    """시작하자마자 보일 글."""
    return [d.fill(d.options[k]["text"]["start"]) for k in ("upgrades", "missions") if k in d.options]


def objective_lines(d):
    """임무 목표 뒤에 붙일 글."""
    out = []
    if "upgrades" in d.options:
        t = d.options["upgrades"]["text"]
        out += ["", d.fill(t["head"])]
        for n, x in upgrades(d).items():
            out.append(d.fill(t["line"], house=houses(d)[LINES[x["line"]][1]]["name"], names=d.join(users(d, n)),
                              **{k: x[k] for k in ("cost", "step", "percent", "levels")}))
    if "missions" in d.options:
        t = d.options["missions"]["text"]
        out += ["", d.fill(t["head"])]
        for m in missions(d):
            out.append(d.fill(t["take" if m["take"] else "keep"], needs=needs_text(d, m["needs"]), reward=d.reward(m["give"]))
                       + (d.fill(t["by"], until=m["until"]) if "until" in m else ""))
    return out
