"""선택 항목 '들고 있다가 쓰는 물건'. 설계의 options.items 를 적었을 때만 쓴다.

물건 상자(token)는 상점의 bag 에 서 있다. 급할 때 골라 둔 비콘(pad)에 올리면 상자가 사라지고 내 구역에 효과가 난다.
상자는 라운드에 섞여 나오는 적(carrier)을 잡거나 사서(buy) 얻는다. 하나 쓰면 rest 초 동안 다음 것을 못 쓴다.
"""
from __future__ import annotations

from design import BOX, FPS, NEVER, PASS, CliError, listed, scmap

USE, BUY = "Zerg Flag Beacon", "Protoss Flag Beacon"       # 뼈대가 안 쓰는 비콘
EFFECTS = {"gather": "모으기", "weaken": "체력 깎기", "clear": "없애기", "storm": "스톰"}
NEEDS = {"gather": ("at",), "weaken": ("at", "radius"), "clear": ("at", "radius", "count"), "storm": ("caster", "damage")}
STORM, STORM_TECH, STORM_HITS, STORM_ENERGY, FULL = 84, 19, 8, 75, 200      # 무기·기술 번호, 한 번에 때리는 횟수, 드는 에너지, 가득 찬 에너지
HEAP = 4.5                         # Move Unit 은 둘레 128픽셀 안에서, 걸어서 닿는 빈자리만 찾는다(OpenBW). 그만큼을 모인 자리로 본다
CASTERS = ("Protoss High Templar", "Tassadar (Templar)")   # 스톰을 쓰는 유닛


def kinds(des):
    return des.items["kinds"] if des.items else []


def units(des):
    """이 항목이 맵에 더하는 유닛: 설계의 칸 → 유닛."""
    if not des.items:
        return {}
    out = {"options.items.token": des.items["token"]["unit"]}
    for k in kinds(des):
        if "caster" in k:
            out[f"options.items.kinds.{k['id']}.caster"] = k["caster"]["unit"]
    return out


def signs(des):
    return {f"options.items.kinds.{k['id']}.sign": k["sign"] for k in kinds(des)}


def area(des, k):
    """효과가 미치는 네모(구역 안 좌표). 남의 적까지 닿지 않게 zone 안으로 자른다."""
    (x, y), r, z = des.land["arena"]["way"][k["at"]], k.get("radius", HEAP), des.land["arena"]["zone"]
    return max(z[0], x - r), max(z[1], y - r), min(z[2], x + r), min(z[3], y + r)


def places(des):
    import land
    out, o = {}, des.items
    if not o:
        return out
    for c in range(1, len(des.land["shops"]) + 1):
        xy = lambda x, y, c=c: land.shop_xy(des, c, x, y)
        pad = lambda x, y: land.boxed(xy, (x - 1.5, y - 1, x + 1.5, y + 1))
        out[f"S{c}-bag"] = land.boxed(xy, land.around(*o["bag"], 1.5))
        if "buy" in o:
            out[f"S{c}-buy"] = pad(*o["buy"]["pad"])
        for i, k in enumerate(o["kinds"], 1):
            out[f"S{c}-use{i}"] = pad(*k["pad"])
    for p in range(1, des.people + 1):
        for i, k in enumerate(o["kinds"], 1):
            if "at" in k:
                out[f"{p}-item{i}"] = land.boxed(lambda x, y: land.arena_xy(des, p, x, y), area(des, k))
    return out


def sign_box(des, c, k):
    """표시가 차지하는 칸. 건물은 비콘 바로 위 칸에 맞춰 서고, 유닛은 두 칸 위에 선다."""
    import land
    x, y = land.shop_xy(des, c, *k["pad"])
    st = des.stats[k["sign"]]
    if st["id"] < 106:
        return x - .5, y - 2.5, x + .5, y - 1.5
    w, h = st["place_w"], st["place_h"]
    l, b = round(x - w / 2), int(y - 1)
    return l, b - h, l + w, b


def furnish(des, put, define):
    """비콘과 표시를 놓고 이름과 능력치를 적는다."""
    import land
    o = des.items
    if not o:
        return
    for c in range(1, len(des.land["shops"]) + 1):
        for p in des.land["shops"][c - 1]["people"]:            # 안 가 본 곳은 검게 가려지므로 처음부터 비콘이 보이게 밝힌다
            put("Map Revealer", land.shop_xy(des, c, *o["bag"]), p)
        if "buy" in o:
            put(BUY, land.shop_xy(des, c, *o["buy"]["pad"]), 12)
        for k in o["kinds"]:
            put(USE, land.shop_xy(des, c, *k["pad"]), 12)
            l, t, r, b = sign_box(des, c, k)
            put(k["sign"], ((l + r) / 2, (t + b) / 2), 12)
    define(o["token"]["unit"], des.say("tag_price", name=o["token"]["name"], price=o["buy"]["price"]) if "buy" in o else o["token"]["name"])
    for k in o["kinds"]:
        define(k["sign"], k["name"])
        if "caster" in k:
            define(k["caster"]["unit"], k["caster"]["name"])
    define(USE, o["signs"]["use"])
    if "buy" in o:
        define(BUY, o["signs"]["buy"])


def weapons(des):
    """스톰 한 번이 다 맞았을 때의 피해를 여덟 번으로 나눈다."""
    return {STORM: (round(k["damage"] / STORM_HITS), 0) for k in kinds(des) if "damage" in k}


def techs(des):
    return {STORM_TECH} if any(k["effect"] == "storm" for k in kinds(des)) else set()


def lines(des):
    """임무 목표에 더할 줄."""
    o = des.items
    if not o:
        return []
    say = lambda key, **kw: des.option_say("items", key, token=o["token"]["name"], **kw)
    return [say("goal")] + [say("line", name=k["name"], need=k.get("need", 1), what=k["what"]) for k in o["kinds"]]


# --- 트리거 --------------------------------------------------------------

def common_foes(des):
    """체력 깎기와 없애기가 듣는 적. 보스와 상자를 든 적은 뺀다."""
    bosses = {b for r in des.rounds for b in listed(r)}
    return [f["unit"] for role, f in des.foes.items() if role not in bosses and role != BOX]


def spawns(des, V, n):
    """n 라운드가 열릴 때 상자를 든 적이 사람마다 한 마리 나온다."""
    from core import FOE, at, playing, trig
    out = []
    for row in des.items["carrier"]["rounds"] if des.items and "carrier" in des.items else []:
        if row["round"] != n:
            continue
        unit, mouth = des.items["carrier"]["unit"], des.land["arena"]["mouths"][-1]
        for p in range(1, des.people + 1):
            spot = at(p, f"way{mouth}")
            weak = [f'Modify Unit Hit Points("{FOE}", "{unit}", {row["percent"]}, 0, "{spot}")'] * (row["percent"] < 100)
            out.append(trig(FOE, [f'Deaths("{FOE}", "{V["round"]}", Exactly, {n})', playing(V, p),
                                  f'Deaths("{FOE}", "{V["left"]}", At least, {des.ticks(n)})'],
                            [f'Create Unit("{FOE}", "{unit}", 1, "{spot}")', *weak], once=True))
    return out


def sweep(des, who):
    """진 사람의 상자와 부른 유닛을 치우는 동작. 나간 사람의 것은 중립이 되어 못 치우지만, 중립이라 비콘도 안 듣고 스톰도 못 쓴다."""
    return [f'Remove Unit("{who}", "{u}")' for u in units(des).values()]


def triggers(des, V):
    from core import ALIVE, FOE, ME, at, pad, trig
    o, out = des.items, []
    if not o:
        return out
    token, name, cap = o["token"]["unit"], o["token"]["name"], o["max"]
    say = lambda key, **kw: f'Display Text Message(Always Display, "{des.option_say("items", key, token=name, **kw)}")'
    has = lambda k, how, n: f'Deaths("{ME}", "{V[k]}", {how}, {n})'
    put = lambda k, how, n: f'Set Deaths("{ME}", "{V[k]}", {how}, {n})'
    alive, passes = has("state", "Exactly", ALIVE), lambda s: max(1, round(s / PASS))
    humans = [f"Player {p}" for p in range(1, des.people + 1)]

    for copy, s in enumerate(des.land["shops"], 1):
        owners, bag = [f"Player {p}" for p in s["people"]], pad(copy, "bag")
        give = f'Create Unit("{ME}", "{token}", 1, "{bag}")'
        if "carrier" in o:
            for i in range(1, len(o["carrier"]["rounds"]) + 1):
                out.append(trig(owners, [f'Kill("{ME}", "{o["carrier"]["unit"]}", At least, {i})', alive], [give, say("got")], once=True))
        if "buy" in o:
            run, cost = des.crew["runner"], o["buy"]["price"]
            on = f'Bring("{ME}", "{run}", "{pad(copy, "buy")}", At least, 1)'
            back = f'Move Unit("{ME}", "{run}", All, "{pad(copy, "buy")}", "{pad(copy, "home")}")'
            out.append(trig(owners, [on, f'Command("{ME}", "{token}", At least, {cap})'], [back, say("full", max=cap)]))
            out.append(trig(owners, [on, f'Accumulate("{ME}", At most, {cost - 1}, ore)'],
                            [back, f'Display Text Message(Always Display, "{des.say("poor", price=cost)}")']))
            out.append(trig(owners, [on, f'Accumulate("{ME}", At least, {cost}, ore)'],
                            [back, f'Set Resources("{ME}", Subtract, {cost}, ore)', give, say("bought", price=cost)]))
        for i, k in enumerate(o["kinds"], 1):
            spot, need = pad(copy, f"use{i}"), k.get("need", 1)
            on = lambda how, n: f'Bring("{ME}", "{token}", "{spot}", {how}, {n})'
            back = f'Move Unit("{ME}", "{token}", All, "{spot}", "{bag}")'
            out.append(trig(owners, [on("At least", 1), has("rest", "At least", 1)], [back, say("rest", seconds=o["rest"])]))
            if need > 1:
                out.append(trig(owners, [on("At least", 1), f'Command("{ME}", "{token}", At most, {need - 1})'], [back, say("short", name=k["name"], need=need)]))
            for p in s["people"]:
                out += use(des, p, i, k, [on("At least", need), has("rest", "Exactly", 0), alive], back,
                           [f'Remove Unit At Location("{ME}", "{token}", {need}, "{spot}")', put("rest", "Set To", passes(o["rest"])),
                            f'Display Text Message(Always Display, "{des.text(k["used"])}")'], say)
    out.append(trig(humans, [has("rest", "At least", 1)], [put("rest", "Subtract", 1)]))
    for k in o["kinds"]:
        if "caster" in k:
            u = k["caster"]
            out.append(trig(humans, [has("cast", "Exactly", 1)], [f'Remove Unit("{ME}", "{u["unit"]}")', say("over", caster=u["name"])]))
            out.append(trig(humans, [has("cast", "At least", 1)], [put("cast", "Subtract", 1)]))
    return out


def use(des, p, i, k, ready, back, spend, say):
    """p 가 i 번째 비콘에서 쓰는 트리거. 효과를 먼저 내고 값은 마지막 트리거에서 치른다."""
    from core import FOE, ME, at, trig
    who, effect = f"Player {p}", k["effect"]
    if effect == "storm":
        u, spot = k["caster"], at(p, "in")
        return [trig(who, ready, [*spend, f'Create Unit("{ME}", "{u["unit"]}", {u["count"]}, "{spot}")',
                                  f'Modify Unit Energy("{ME}", "{u["unit"]}", 100, 0, "{at(p, "in")}")',
                                  f'Set Deaths("{ME}", "{slot(des, "cast")}", Set To, {max(1, round(u["seconds"] / PASS))})'])]
    goal = at(p, f"way{k['at']}")
    where = at(p, "zone") if effect == "gather" else at(p, f"item{i}")
    seen = lambda how, n: f'Bring("{FOE}", "Any unit", "{where}", {how}, {n})'
    out = [trig(who, [*ready, seen("At most", 0)], [back, say("empty", name=k["name"])])]
    if effect == "gather":
        after = at(p, f"way{(k['at'] + 1) % len(des.land['arena']['way'])}")      # 옛 목적지로 흩어지지 않게 다음 모퉁이로 다시 보낸다
        does = [f'Move Unit("{FOE}", "Any unit", All, "{where}", "{goal}")', f'Order("{FOE}", "Any unit", "{at(p, f"item{i}")}", "{after}", move)']
    elif effect == "weaken":
        does = [f'Modify Unit Hit Points("{FOE}", "{u}", 0, 0, "{where}")' for u in common_foes(des)]
    else:
        does = [f'Kill Unit At Location("{FOE}", "{u}", {k["count"]}, "{where}")' for u in common_foes(des)]
    ready = [*ready, seen("At least", 1)]
    out += [trig(who, ready, does[j:j + 60]) for j in range(0, len(does), 60)]
    # 없애기로 구역이 비어도 값은 치러야 하므로 적이 있는지는 다시 묻지 않는다
    return out + [trig(who, ready[:-1], [*spend, f'Minimap Ping("{goal}")'])]


def slot(des, key):
    from core import slots
    return slots(des)[key]


# --- 거르기 --------------------------------------------------------------

def faults(des) -> list[str]:
    o, here, bad, last = des.items, "options.items", [], len(des.rounds)
    if o is None:
        return bad
    if "carrier" not in o and "buy" not in o:
        bad.append(f"{here}: 상자를 얻을 길이 없습니다. carrier(상자를 든 적)나 buy(사는 비콘)를 적으세요")
    if not 1 <= o["max"] <= 6:
        bad.append(f"{here}.max: 들고 있을 수 있는 상자는 1~6개입니다")
    if not 5 <= o["rest"] <= 120:
        bad.append(f"{here}.rest: 하나 쓰고 다음까지는 5~120초입니다")
    if not 2 <= len(o["kinds"]) <= 4 or len({k["effect"] for k in o["kinds"]}) != len(o["kinds"]):
        bad.append(f"{here}.kinds: 효과가 서로 다른 물건을 2~4가지 적으세요. 하나뿐이면 고를 것이 없습니다")
    if len({k["id"] for k in o["kinds"]}) != len(o["kinds"]):
        bad.append(f"{here}.kinds: id 가 겹칩니다")
    if "buy" in o and o["buy"]["price"] < 1:
        bad.append(f"{here}.buy.price: 1 이상이어야 합니다")
    if "carrier" in o:
        rows = [r["round"] for r in o["carrier"]["rounds"]]
        if rows != sorted(set(rows)) or rows[0] < 1 or rows[-1] > last:
            bad.append(f"{here}.carrier.rounds: 1~{last} 라운드를 작은 것부터 한 번씩 적으세요")
        if any(not 1 <= r["percent"] <= 100 for r in o["carrier"]["rounds"]):
            bad.append(f"{here}.carrier.rounds: percent 는 1~100 입니다. hp 의 몇 % 로 나올지입니다")
    for k in o["kinds"]:
        spot, effect = f"{here}.kinds.{k['id']}", k["effect"]
        if effect not in EFFECTS:
            bad.append(f"{spot}.effect: {', '.join(EFFECTS)} 가운데 하나입니다. 시계 멈추기는 모두에게 걸려 넣지 않았습니다")
            continue
        extra = {"at", "radius", "count", "caster", "damage"} & set(k)
        bad += [f"{spot}.{x}: {effect} 에는 꼭 적어야 합니다" for x in NEEDS[effect] if x not in k]
        bad += [f"{spot}.{x}: {effect} 에서는 쓰지 않는 칸입니다. 빼세요" for x in sorted(extra - set(NEEDS[effect]))]
        if any(x not in k for x in NEEDS[effect]):
            continue
        if not 1 <= k.get("need", 1) <= o["max"]:
            bad.append(f"{spot}.need: 1~max({o['max']}) 이어야 합니다. 더 크면 영영 못 씁니다")
        if "at" in k and not 0 <= k["at"] < len(des.land["arena"]["way"]):
            bad.append(f"{spot}.at: land.arena.way 의 몇 번째인지(0~{len(des.land['arena']['way']) - 1})입니다. 길 위라야 적이 끼지 않습니다")
        elif "radius" in k and not 3 <= k["radius"] <= 24:
            bad.append(f"{spot}.radius: 3~24칸입니다")
        if "count" in NEEDS[effect] and not 1 <= k["count"] <= 60:
            bad.append(f"{spot}.count: 적 종류마다 없앨 마리 수입니다. 1~60")
        if effect == "storm":
            u = k["caster"]
            if u["unit"] not in CASTERS:
                bad.append(f"{spot}.caster.unit: 스톰을 쓰는 유닛은 {', '.join(CASTERS)} 입니다")
            if not 1 <= u["count"] <= 6 or not 10 <= u["seconds"] <= 60:
                bad.append(f"{spot}.caster: count 는 1~6기, seconds 는 10~60초입니다")
            if not STORM_HITS <= k["damage"] <= 65535 * STORM_HITS:
                bad.append(f"{spot}.damage: 스톰 한 번이 다 맞았을 때의 피해입니다. {STORM_HITS}~{65535 * STORM_HITS}")
        if '"' in k["used"] + k["what"] + k["name"]:
            bad.append(f"{spot}: 글에 큰따옴표를 쓸 수 없습니다")
    return bad + unit_faults(des) + pad_faults(des)


def unit_faults(des):
    """상자, 부르는 유닛, 표시가 다른 역할과 같은 유닛이면 이름과 능력치가 섞인다."""
    bad, o = [], des.items
    seen = {**{u: r for r, u in des.crew.items()}, **{d["unit"]: r for r, d in (*des.guns.items(), *des.foes.items())},
            **{b: b for b in (*des.buildings(), "Protoss Pylon")}}
    for role, unit in {**units(des), **signs(des)}.items():
        st = des.stats.get(unit)
        if st is None:
            bad.append(f"{role}: 모르는 유닛 {unit}")
            continue
        if unit in seen:
            bad.append(f"{role}: {seen[unit]} 과(와) 같은 유닛입니다. 이름과 능력치가 종류마다 하나라 섞입니다")
        seen[unit] = role
        if role.endswith(".sign"):
            if unit in NEVER or "Critter" in unit or "Beacon" in unit or st["permanent_cloak"] or st["id"] >= 106 and not 1 <= st["place_w"] <= 3:
                bad.append(f"{role}: 표시로 둘 수 없습니다. 안 쓰는 유닛이나 가로 3칸까지의 건물을 고르세요")
        elif unit in NEVER or "Critter" in unit or st["permanent_cloak"] or st["id"] >= 106 or st["speed"] <= 0 or unit in scmap.CRASHING_UNITS:
            bad.append(f"{role}: 플레이어가 옮길 수 있는 유닛이 아닙니다 (크리터는 저 혼자 돌아다녀 비콘을 밟습니다)")
        elif role.endswith(".token") and max([st[a + "_range"] for a in ("ground", "air") if st[a + "_weapon"] < 130], default=0) > 96:
            bad.append(f"{role}: 사거리가 3칸을 넘어 상점에서 길의 적을 쏠 수 있습니다. 무기가 없거나 짧은 유닛을 고르세요")
    return bad


def pad_faults(des):
    """표시가 다른 자리나 건물을 덮는지 본다. 비콘끼리 겹치는 것은 land.survey 가 본다."""
    import land
    bad = []
    if any(k["sign"] not in des.stats for k in kinds(des)) or any("at" in k and not 0 <= k["at"] < len(des.land["arena"]["way"]) for k in kinds(des)):
        return bad
    hit = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
    solid = {k: r for k, r in land.places(des).items() if k.startswith("S") and "-show" not in k and not k.endswith(("-home", "-desk", "-wait_small", "-wait_big"))}
    walls = [(b, r) for p in range(1, des.people + 1) for b, r in land.yard(des, p)]
    for k in kinds(des):
        r = sign_box(des, 1, k)
        over = [n for n, q in solid.items() if n.startswith("S1-") and hit(r, q)] + [b for b, q in walls if hit(r, q)]
        if over:
            bad.append(f"options.items.kinds.{k['id']}.pad: 비콘 위의 표시가 {over[0]} 을(를) 덮습니다. 두세 칸 옮기세요")
    for name in [n for n in solid if n.startswith("S1-") and n.split("-")[1].startswith(("bag", "buy", "use"))]:
        over = [b for b, q in walls if hit(solid[name], q)]
        if over:
            bad.append(f"options.items: {name[3:]} 자리가 {over[0]} 과(와) 겹칩니다. 옮기세요")
    return bad
