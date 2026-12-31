"""선택 항목. 설계의 options 에 적은 것만 켜진다. 적지 않으면 맵이 그대로다.

cut   미네랄을 내고 길 위 적의 체력을 한꺼번에 깎는다. 업그레이드에 쓸지 위기에 쓸지 고른다.
sell  유닛을 미네랄로 되판다. 약한 유닛을 그냥 둘지, 팔아서 업그레이드에 보탤지 고른다.
eud_haste  EUD 를 쓴다. 한 사람이 미네랄을 내면 모두의 공격 간격이 짧아진다. 내 업그레이드에 쓸지 모두에게 쓸지 고른다.
값·횟수·유닛·자리·글은 모두 설계에서 온다. 트리거는 rules.py, 쓸모를 재는 것은 balance_options.py 에 있다.
"""
from __future__ import annotations

import json
import math
import os

import design

SPOT = (5, 4)                        # 표시 유닛 둘레의 상자(타일). 이 안에 서면 고른 것으로 본다
FROM_HOME, FROM_DROP = 4.5, 6        # 새로 나온 유닛이 저절로 밟지 않게 떼는 거리
COOLDOWNS = 0x00656FB8               # weapons.dat 의 공격 간격. 무기마다 한 바이트라 한 주소에 넷이 들어 있다
DEATHS = 0x0058A364                  # 죽음 수 표. EPD 는 여기서 4바이트씩 센 거리다
SHORTEST = 5                         # 게임이 공격 간격을 5~250 으로 자른다
RESALE = .5                          # 복권을 긁어 되판 돈은 미네랄 복권의 이 몫을 넘지 못한다

# (빼도 되는가, 꼴). NOTES.md 의 "선택 항목" 표와 같아야 한다(테스트가 본다)
FIELDS = {
    "cut": {"cost": (0, list), "percent": (0, int), "uses": (0, int), "rest": (0, int), "unit": (0, str), "at": (0, list), "text": (0, dict)},
    "eud_haste": {"cost": (0, list), "cooldown": (0, list), "rest": (0, int), "unit": (0, str), "at": (0, list), "text": (0, dict)},
    "sell": {"prices": (0, dict), "keep": (0, int), "stay": (0, int), "unit": (0, str), "at": (0, list), "text": (0, dict)}}
# 글 → 쓸 수 있는 칸
TEXTS = {
    "cut": {"name": ("costs",), "start": ("cost", "percent", "uses"), "heal": ("percent",), "goal": ("percent", "uses"), "done": ("percent", "left"),
            "poor": ("cost",), "wait": (), "empty": ("uses",)},
    "eud_haste": {"name": ("costs",), "about": (), "start": ("cost", "levels", "faster"), "goal": ("levels", "faster"), "paid": ("cost",),
                  "done": ("level", "levels", "faster"), "next": ("cost",), "poor": ("cost",), "wait": (), "top": ("levels",)},
    "sell": {"name": ("range",), "start": ("keep",), "goal": ("prices", "keep"), "item": ("name", "price"), "done": ("name", "price"),
             "last": ("keep",), "no": ()}}
MUST = {"cut": {"name": "costs", "start": "cost", "heal": "percent", "goal": "percent", "done": "left", "poor": "cost"},
        "eud_haste": {"name": "costs", "start": "cost", "goal": "levels", "paid": "cost", "done": "level", "next": "cost", "poor": "cost"},
        "sell": {"name": "range", "goal": "prices", "item": "price", "done": "price", "last": "keep"}}
NO_COLOR, GOALS = ("name", "about"), ("goal", "item")          # 유닛 이름과 맵 설명에는 색을 안 넣는다. 임무 목표는 따로 본다
KINDS = {str: "글", int: "정수", list: "목록", dict: "묶음"}


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def shape(options):
    """칸의 이름과 꼴. 여기서 걸리면 뜻을 볼 수 없다."""
    if not isinstance(options, dict):
        yield "options: 이름과 값의 묶음({…})이어야 합니다"
        return
    for name, x in options.items():
        here = f"options.{name}"
        if name not in FIELDS:
            yield f"{here}: 모르는 선택 항목입니다. 쓸 수 있는 것: {', '.join(FIELDS)}"
            continue
        if not isinstance(x, dict):
            yield f"{here}: 이름과 값의 묶음({{…}})이어야 합니다"
            continue
        for k, (spare, kind) in FIELDS[name].items():
            if k not in x:
                if not spare:
                    yield f"{here}.{k}: 빠졌습니다"
            elif not isinstance(x[k], kind) or isinstance(x[k], bool):
                yield f"{here}.{k}: {KINDS[kind]} 이어야 하는데 {str(x[k])[:40]!r} 입니다"
        for k in x.keys() - FIELDS[name].keys():
            yield f"{here}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(FIELDS[name])}"
        if isinstance(x.get("at"), list) and not (len(x["at"]) == 2 and all(map(number, x["at"]))):
            yield f"{here}.at: [x, y] 로 적습니다"
        for k in ("cost", "cooldown"):
            if isinstance(x.get(k), list) and any(type(v) is not int for v in x[k]):
                yield f"{here}.{k}: 정수의 목록이어야 합니다"
        if isinstance(x.get("prices"), dict) and any(type(v) is not int for v in x["prices"].values()):
            yield f"{here}.prices: 역할마다 값(정수)을 적습니다"
        if isinstance(x.get("text"), dict):
            may = TEXTS[name]
            for k in may:
                if k in x["text"]:
                    if not isinstance(x["text"][k], str):
                        yield f"{here}.text.{k}: 글이어야 합니다"
                elif k != "no":
                    yield f"{here}.text.{k}: 빠졌습니다"
            for k in x["text"].keys() - may.keys():
                yield f"{here}.text.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(may)}"


# --- 설계에서 뽑아 쓰는 것 ---

def box(x):
    (a, b), (w, h) = x["at"], SPOT
    return a - w / 2, b - h / 2, a + w / 2, b + h / 2


def say(c, name, key, /, **kw):
    x = c.options[name]
    costs = lambda: "·".join(map(str, x["cost"]))                # 사람 수마다의 값. 중립 미네랄의 양은 트리거로 못 바꿔서 이름에 모두 적는다
    base = {"cut": lambda: {"costs": costs(), "percent": x["percent"], "uses": x["uses"]},
            "sell": lambda: {"keep": x["keep"], "range": "~".join(map(str, sorted({min(x["prices"].values()), max(x["prices"].values())})))},
            "eud_haste": lambda: {"costs": costs(), "levels": len(x["cooldown"]), "faster": faster(x["cooldown"][-1])}}[name]()
    return c.text(x["text"][key], **{**base, **kw})


def start_lines(c, seats):
    """시작하자마자 더 알릴 글. 깎기 값은 사람 수마다 다르다."""
    if "cut" in c.options:
        yield say(c, "cut", "start", cost=c.options["cut"]["cost"][seats - 1])
        yield say(c, "cut", "heal")
    if "eud_haste" in c.options:
        yield say(c, "eud_haste", "start", cost=price(c, seats, 0))
    if "sell" in c.options:
        yield say(c, "sell", "start")


def goal_lines(c):
    """임무 목표에 더할 글."""
    if "cut" in c.options:
        yield say(c, "cut", "goal")
        yield say(c, "cut", "heal")
    if "eud_haste" in c.options:
        yield say(c, "eud_haste", "goal")
    if "sell" in c.options:
        items = [say(c, "sell", "item", name=c.name(r), price=p) for r, p in by_price(c)]
        yield say(c, "sell", "goal", prices=c.theme["join"].join(items))


def about(c):
    """맵 설명 끝에 붙는 글. EUD 를 쓰면 받는 사람이 알아야 한다."""
    return "".join(" " + say(c, name, "about") for name in c.options if "about" in TEXTS[name])


# --- eud_haste ---

def faster(percent):
    """공격 간격이 percent % 면 공격이 몇 % 빨라지는가."""
    return round(10000 / percent - 100)


def price(c, seats, level):
    """level 단계에서 다음 단계를 살 때의 미네랄. n번째는 첫 값의 n배다."""
    return c.options["eud_haste"]["cost"][seats - 1] * (level + 1)


def base_cooldowns(c):
    """무기 번호 → 원래 공격 간격. unit-stats 에는 지상 무기 것만 있어 공중만 치는 무기는 data 의 표에서 읽는다."""
    with open(os.path.join(design.HERE, "data", "air-cooldown.json"), encoding="utf-8") as f:
        out = {int(k): v for k, v in json.load(f).items()}
    out.update({st["ground_weapon"]: st["ground_cooldown"] for st in c.stats.values() if st["ground_weapon"] < 130})
    return out


def held(c, unit):
    """유닛과 그 포탑이 든 무기 번호."""
    st = c.stats[unit]
    parts = [st, c.by_id[st["subunit1"]]] if st["subunit1"] < 228 else [st]
    return {x[k] for x in parts for k in ("ground_weapon", "air_weapon") if x[k] < 130}


def swift_weapons(c):
    """빨라지는 무기 번호 → 원래 공격 간격. 당첨 유닛의 것 모두이고, 탱크는 시즈 모드도 넣는다."""
    base, out = base_cooldowns(c), {}
    for role in c.units:
        unit = c.unit(role)
        for w in held(c, unit) | (held(c, design.SIEGE[unit]) if unit in design.SIEGE else set()):
            out[w] = base.get(w, 0)
    return dict(sorted(out.items()))


def cooldown(base, percent):
    return round(base * percent / 100)


def memory(c, level):
    """level 단계에서 적을 자리: [(EPD, 값, 마스크)]. 한 주소에 무기 넷이 있어 당첨 유닛의 것만 고른다."""
    percent, out = [100, *c.options["eud_haste"]["cooldown"]][level], {}
    for w, base in swift_weapons(c).items():
        at, shift = (COOLDOWNS - DEATHS + w // 4 * 4) // 4, w % 4 * 8
        value, mask = out.get(at, (0, 0))
        out[at] = value | cooldown(base, percent) << shift, mask | 0xFF << shift
    return [(at, *x) for at, x in sorted(out.items())]


def clash(c, unit):
    """적이 이 유닛이면 함께 빨라지는 무기."""
    return held(c, unit) & set(swift_weapons(c)) if "eud_haste" in c.options else set()


def by_price(c):
    """(역할, 값). 싼 것부터. 표시 유닛 옆에 여럿이 서면 이 차례로 팔린다."""
    return sorted(c.options["sell"]["prices"].items(), key=lambda x: x[1])


def resale(c, t):
    """복권 t 를 긁어 나온 유닛을 모두 되팔 때 시민 한 명당 받는 미네랄."""
    prices = c.options["sell"]["prices"]
    return sum(prices.get(role, 0) * n for what, role, n in map(design.prize, t["slots"]) if what == "unit") / len(t["slots"]) / t["cost"]


def ore(t):
    """복권 t 에서 시민 한 명당 나오는 미네랄."""
    return sum(n for what, _, n in map(design.prize, t["slots"]) if what == "minerals") / len(t["slots"]) / t["cost"]


# --- 값과 글 ---

def problems(c):
    for name in c.options:
        yield from _marker(c, name)
        yield from {"cut": _cut, "sell": _sell, "eud_haste": _haste}[name](c, c.options[name])
        text = c.options[name]["text"]
        for k, s in text.items():
            yield from design.line_faults(f"options.{name}.text.{k}", s, TEXTS[name][k])
            need = MUST[name].get(k)
            if need and f"{{{need}}}" not in s:
                yield f"options.{name}.text.{k}: {{{need}}} 가 있어야 합니다"


def _marker(c, name):
    """옆에 가서 서는 표시 유닛."""
    unit, here = c.options[name]["unit"], f"options.{name}.unit"
    if unit not in c.stats:
        yield f"{here}: 모르는 유닛 {unit}. `splash-cli unit-stats` 의 이름을 씁니다"
        return
    st = c.stats[unit]
    if st["id"] >= 106 or unit in design.NO_WALK or unit in design.scmap.CRASHING_UNITS or "Unused" in unit or "Turret" in unit or st["flyer"]:
        yield f"{here}: {unit} - 땅에 서 있는 유닛이어야 합니다"
    if "Critter" in unit:
        yield f"{here}: {unit} - 크리터는 저 혼자 돌아다녀 자리를 벗어납니다"
    if st["permanent_cloak"] or "Dark Templar" in unit:
        yield f"{here}: {unit} - 숨어 있어 보이지 않습니다"
    used = {c.unit(r): r for r in c.roles()}
    used.update({design.SIEGE[c.unit(r)]: r for r in c.units if c.unit(r) in design.SIEGE})
    used.update({c.show(t): f"복권 {t['id']} 의 견본" for t in c.tickets if c.show(t) not in used})
    used.update({x["unit"]: f"options.{k}" for k, x in c.options.items() if k < name})
    if unit in used:
        yield f"{here}: {unit} 은 {used[unit]} 에 쓰고 있습니다. 이름이 유닛 종류마다 하나라 다른 유닛으로 하세요"


def _cut(c, x):
    cost = x["cost"]
    if len(cost) != c.players or sorted(cost) != cost or not all(1 <= v <= 5000 for v in cost):
        yield f"options.cut.cost: 1명~{c.players}명일 때의 미네랄 {c.players}개입니다 (1~5000, 사람이 늘 때 줄지 않게)"
    if not 20 <= x["percent"] <= 40:
        yield "options.cut.percent: 20~40 입니다. 이 체력으로 맞추는 것이라 높으면 많이 맞은 적이 도리어 회복되고, 낮으면 한 번에 다 잡힙니다"
    if not 1 <= x["uses"] <= 5:
        yield "options.cut.uses: 1~5 입니다. 한 판에 모두 합쳐 쓰는 횟수입니다"
    if not 30 <= x["rest"] <= 300 or x["rest"] % 5:
        yield "options.cut.rest: 30~300 이고 5의 배수입니다. 곧바로 또 쓰면 그 사이에 맞은 적이 회복됩니다"


def _haste(c, x):
    cost, cool = x["cost"], x["cooldown"]
    if len(cost) != c.players or sorted(cost) != cost or not all(1 <= v <= 5000 for v in cost):
        yield f"options.eud_haste.cost: 1명~{c.players}명일 때 첫 단계의 미네랄 {c.players}개입니다 (1~5000, 사람이 늘 때 줄지 않게)"
    if not 5 <= x["rest"] <= 60:
        yield "options.eud_haste.rest: 5~60 입니다. 둘이 한꺼번에 사서 두 번 내는 일을 막고, 모두에게 알릴 틈을 둡니다"
    if "EUD" not in x["text"]["about"]:
        yield "options.eud_haste.text.about: 맵 설명 끝에 붙는 글입니다. EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다"
    steps = [100, *cool]
    if not 1 <= len(cool) <= 5 or not all(60 <= v <= 95 for v in cool) or any(a - b < 5 for a, b in zip(steps, steps[1:])):
        yield ("options.eud_haste.cooldown: 단계마다 공격 간격이 원래의 몇 % 인지 1~5개입니다. 60~95 이고 앞보다 5 이상 작게 적습니다. 더 짧으면 "
               "쏘는 동작이 못 따라올 수 있습니다")
        return
    for role in c.units:
        for w in held(c, c.unit(role)):
            base = swift_weapons(c)[w]
            seen = [cooldown(base, v) for v in steps]
            if not base or seen[-1] < SHORTEST or len(set(seen)) < len(seen):
                yield (f"options.eud_haste.cooldown: {role}({c.unit(role)}) 의 무기 {w} 는 공격 간격이 {' → '.join(map(str, seen))} 입니다. 단계마다 줄고 "
                       f"{SHORTEST} 이상이어야 합니다")
    for w in c.waves:
        if clash(c, w["unit"]):
            who = [r for r in c.units if held(c, c.unit(r)) & clash(c, w["unit"])]
            yield (f"options.eud_haste: 웨이브 {w['id']}({w['unit']}) 가 {', '.join(who) or '시즈 모드'} 와 같은 무기를 씁니다. 공격 간격은 무기마다 "
                   "하나라 적도 함께 빨라집니다. 둘 중 하나의 유닛을 바꾸세요")


def _sell(c, x):
    prices = x["prices"]
    odd = [r for r in prices if r not in c.units]
    if odd or not prices:
        yield f"options.sell.prices: 모르는 역할 {', '.join(odd) or '(비었음)'}. 당첨 유닛의 역할: {', '.join(c.units)}"
        return
    if not all(1 <= v <= 5000 for v in prices.values()):
        yield "options.sell.prices: 값은 1~5000 입니다"
    order = sorted(prices, key=lambda r: c.units[r]["power"])
    for a, b in zip(order, order[1:]):
        if prices[a] > prices[b] and c.units[a]["power"] < c.units[b]["power"]:
            yield f"options.sell.prices: 더 센 {b}({prices[b]}) 이 {a}({prices[a]}) 보다 쌉니다. 센 유닛일수록 비싸게 하세요"
    if len(prices) > 1 and len(set(prices.values())) == 1:
        yield "options.sell.prices: 값이 모두 같습니다. 무엇을 팔지 고민이 없어지니 등급별로 다르게 하세요"
    if len(prices) < len(c.units) and "no" not in x["text"]:
        yield f"options.sell.text.no: 못 파는 유닛({', '.join(r for r in c.units if r not in prices)})이 있으면 알릴 글이 있어야 합니다"
    if len(prices) == len(c.units) and "no" in x["text"]:
        yield "options.sell.text.no: 모두 팔 수 있어 나올 일이 없는 글입니다. 빼세요"
    if not 1 <= x["keep"] <= 20:
        yield "options.sell.keep: 1~20 입니다. 이만큼은 못 팔게 남겨야 다 팔고 아무것도 못 하는 일이 없습니다"
    if not 2 <= x["stay"] <= 10:
        yield "options.sell.stay: 2~10 입니다. 짧으면 지나가던 유닛이 팔리고, 길면 여러 기를 팔 때 답답합니다"
    best = max(map(ore, c.tickets))
    for t in c.tickets:
        got = resale(c, t)
        if got > best * RESALE:
            yield (f"options.sell.prices: 복권 {t['id']} 를 긁어 나온 유닛을 다 팔면 시민 한 명당 미네랄 {got:.1f} 입니다. 미네랄 복권({best:.1f})의 "
                   f"{RESALE:.0%} 를 넘으면 긁고 되파는 것이 돈벌이가 됩니다. 값을 낮추세요")


# --- 자리 ---

def ground(c, land, arena, shop):
    """표시 유닛이 알맞은 땅에 있고, 엉뚱한 유닛이 저절로 밟지 않는가."""
    for name, x in c.options.items():
        part, what = (arena, "유닛 자리") if name == "sell" else (shop, "복권방")
        here, mine = f"options.{name}.at {x['at']}", box(x)
        if land.at(*x["at"]) != part or land.share(mine, part) < .8:
            yield f"{here}: {what} 안의 트인 곳이 아닙니다 (둘레 {SPOT[0]}x{SPOT[1]}칸)"
        spots, far, who = (c.places["drops"], FROM_DROP, "당첨 유닛") if name == "sell" else (c.places["homes"], FROM_HOME, "시민")
        near = min(math.dist(x["at"], at) for at in spots)
        if near < far:
            yield f"{here}: 새로 나온 {who}에서 {near:.1f}칸이라 저절로 밟힙니다 ({far}칸 이상)"
        if name == "sell":
            continue
        for k, other in c.options.items():
            b = box(other)
            if k < name and mine[0] < b[2] and b[0] < mine[2] and mine[1] < b[3] and b[1] < mine[3]:
                yield f"{here}: options.{k} 의 자리와 겹칩니다"
        for t in c.tickets:
            pad = c.boxes()[f"pad {t['id']}"]
            if mine[0] < pad[2] and pad[0] < mine[2] and mine[1] < pad[3] and pad[1] < mine[3]:
                yield f"{here}: 복권 {t['id']} 의 비콘과 겹칩니다"
            if math.dist(x["at"], t["show_at"]) < 2:
                yield f"{here}: 복권 {t['id']} 의 견본과 붙어 있습니다 (2칸 이상)"
