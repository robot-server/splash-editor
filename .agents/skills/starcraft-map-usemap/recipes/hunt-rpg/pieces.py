"""맵마다 고르는 규칙 조각: 끝맺음, 목숨, 진화 갈래, 습격, 떠돌이 적, 들고 나르기, 회복.

rules.py 는 뼈대(고르고, 나가고, 크고, 모은다)만 돌리고 갈리는 곳은 여기서 받는다. 조각마다 하는 일은 넷이다.
칸이 맞는지(shape, clash), 어떤 글이 필요한지(words), 어디에 무엇을 놓는지(home, field), 트리거(함수 하나씩).
트리거 함수의 b 는 rules.Book 이다. 모두의 값은 Player 8 칸에 두고, 있는 사람이 바퀴마다 다시 채우는 표시(b.mark)로 나간 사람을 뺀다.
"""
from __future__ import annotations

import math

import town as T

BEACONS = ("Zerg Beacon", "Terran Beacon", "Protoss Beacon")
FINALES = {"instant": set(), "return": set(), "boss": {"unit", "hp", "armor", "damage", "at"}, "hold": {"seconds", "every", "gates", "waves"}}
SPARE = {"boss": {"name", "shields", "with", "comes"}}
HERD = 60                     # 습격과 끝판의 적 한 종류가 이보다 많으면 더 안 낸다. 맵의 유닛 한도에 안 걸리게


def raiders(design: dict) -> list[dict]:
    return [b for b in design["bases"] if b.get("raid") is not None]


def gates(design: dict) -> list[dict]:
    return design.get("raid", {}).get("gates", [])


def roams(design: dict) -> list[dict]:
    return design.get("roam", [])


def lives(design: dict) -> dict:
    return design.get("lives", {})


def forks(design: dict) -> list[list[int]]:
    """진화할 몸을 고르는 비콘들. 갈래가 없으면 비었다."""
    return design["growth"].get("fork", {}).get("at", [])


def signs(design: dict) -> list[tuple[str, dict]]:
    """늘 서 있는 비콘: (칸 이름, {beacon, sign})."""
    out = [("growth.fork", design["growth"]["fork"])] if forks(design) else []
    return out + ([("lives.rescue", lives(design)["rescue"])] if "rescue" in lives(design) else [])


def words(design: dict) -> list[str]:
    """켠 조각이 쓰는 글."""
    kind = design["finale"]["kind"]
    return (["raid"] * ("raid" in design) + ["fork"] * bool(forks(design)) + ["down", "back"] * (lives(design).get("count", 1) > 1)
            + ["waiting", "back"] * ("rescue" in lives(design)) + ["taken", "dropped"] * bool(design["disk"].get("carry"))
            + ["final"] * (kind != "instant") + ["final_left"] * (kind == "hold")
            + ["helper"] * any("support" in c or any(s.get("xp") for row in c["stages"] for s in (row if isinstance(row, list) else [row])) for c in design["classes"]))


def units(design: dict) -> set[str]:
    f = design["finale"]
    return {row["beacon"] for _, row in signs(design)} | ({f["unit"]} if f["kind"] == "boss" else set())


def slots(design: dict) -> tuple[list[str], list[str]]:
    """(사람마다의 값, 모두의 값) 이름."""
    kind, mine, ours = design["finale"]["kind"], [], []
    if lives(design):
        mine += ["lives", "rise"]
    if design["disk"].get("carry"):
        mine += ["bag"]
        ours += [f"held {i}" for i in range(1, len(design["disks"]) + 1)]
    if design["ship"].get("heal", {}).get("every"):
        mine += ["rest"]
    if "rescue" in lives(design):
        ours += ["call"]
    if kind != "instant":
        ours += ["final", "clock"]
    ours += {"return": ["outside"], "hold": ["inside", "wave"]}.get(kind, [])
    if design.get("raid", {}).get("turn"):
        ours += ["turn"]
    for r in range(1, len(roams(design)) + 1):
        ours += [f"roam {r}", f"leg {r}"]
    return mine, ours


def home(design: dict) -> dict[str, list[int]]:
    """본거지 안에서 사람이 밟는 자리."""
    out = {f"fork {k}": at for k, at in enumerate(forks(design), 1)}
    if "rescue" in lives(design):
        out["rescue"] = lives(design)["rescue"]["at"]
    if "at" in design["ship"].get("heal", {}):
        out["heal"] = design["ship"]["heal"]["at"]
    return out


def field(design: dict) -> dict[str, tuple[list[int], int]]:
    """밖에서 적이 나오거나 지나는 자리: 이름 -> (타일, 네모 크기). 걸어서 닿는 땅이어야 한다."""
    f = design["finale"]
    out = {f"gate {k}": (g["at"], 4) for k, g in enumerate(gates(design), 1)}
    if "to" in design.get("raid", {}):
        out["raid to"] = design["raid"]["to"], 6
    for r, row in enumerate(roams(design), 1):
        out.update({f"way {r} {k}": (at, 6) for k, at in enumerate(row["path"], 1)})
    if f["kind"] == "boss":
        out["final"] = f["at"], 6
    if f["kind"] == "hold":
        out.update({f"last {k}": (at, 4) for k, at in enumerate(f["gates"], 1)})
    return out


# --- 거르기 ---

def shape(design: dict) -> list[str]:
    bad = []

    def fields(where, row, need, spare=()):
        if not isinstance(row, dict):
            bad.append(f"{where}: {{이름: 값}} 꼴로 적으세요")
            return False
        bad.extend(f"{where}: {k} 가 없습니다" for k in sorted(set(need) - set(row)))
        more = sorted(set(row) - set(need) - set(spare))
        if more:
            bad.append(f"{where}: 모르는 칸입니다: {', '.join(more)}. 쓸 수 있는 것: {', '.join(sorted({*need, *spare}))}")
        return not more and set(need) <= set(row)

    def number(where, v, low, high):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
            bad.append(f"{where}: {low}~{high} 의 수로 적으세요(지금 {v})")

    def spot(where, v):
        if not (isinstance(v, list) and len(v) == 2 and all(isinstance(n, (int, float)) for n in v)
                and 0 <= v[0] < design["size"][0] and 0 <= v[1] < design["size"][1]):
            bad.append(f"{where}: 맵 안의 타일 [x, y] 로 적으세요")

    def herd(where, row):
        if not row or not isinstance(row, dict) or set(row) - set(design["foes"]):
            bad.append(f"{where}: {{적 이름: 수}} 로 적으세요. 적 이름은 foes 에 있는 {', '.join(design['foes'])} 입니다")
        else:
            for k, n in row.items():
                number(f"{where}.{k}", n, 1, 30)

    f = design["finale"]
    if not isinstance(f, dict) or f.get("kind") not in FINALES:
        return [f"finale.kind 는 {', '.join(FINALES)} 가운데 하나입니다. 다 모은 뒤 바로 이기나, 돌아가야 하나, 보스를 잡나, 버티나"]
    if fields("finale", f, {"kind"} | FINALES[f["kind"]], SPARE.get(f["kind"], ())):
        if f["kind"] == "boss":
            spot("finale.at", f["at"])
            if "with" in f:
                herd("finale.with", f["with"])
            if "comes" in f:
                number("finale.comes", f["comes"], 5, 300)
        if f["kind"] == "hold":
            number("finale.seconds", f["seconds"], 30, 600)
            number("finale.every", f["every"], 5, 120)
            herd("finale.waves", f["waves"])
            for k, at in enumerate(f["gates"]):
                spot(f"finale.gates[{k}]", at)
            if not f["gates"]:
                bad.append("finale.gates 가 비었습니다. 적이 나올 자리를 적으세요")
    raid = design.get("raid")
    if raids := raiders(design):
        if raid is None:
            bad.append(f"bases {raids[0]['id']}.raid 를 적었는데 raid(첫 습격과 간격)가 없습니다")
    if raid is not None and fields("raid", raid, {"first", "every"}, {"gates", "turn", "to"}):
        number("raid.first", raid["first"], 0, 3600)
        number("raid.every", raid["every"], 30, 900)
        if "to" in raid:
            spot("raid.to", raid["to"])
        for k, g in enumerate(raid.get("gates", [])):
            if fields(f"raid.gates[{k}]", g, {"at", "foes"}, {"from"}):
                spot(f"raid.gates[{k}].at", g["at"])
                herd(f"raid.gates[{k}].foes", g["foes"])
        if not raids and not raid.get("gates"):
            bad.append("raid 를 적었는데 올 적이 없습니다. bases[].raid(그 기지의 적이 온다)나 raid.gates(정한 자리에서 새로 나온다)를 적으세요. 습격 없는 맵이면 raid 를 칸째 빼세요")
        if raid.get("turn") and len(raid.get("gates", [])) < 2:
            bad.append("raid.turn 은 gates 가 둘 이상일 때 번갈아 나오게 합니다")
    for k, row in enumerate(roams(design)):
        where = f"roam[{k}]"
        if fields(where, row, {"foe", "cap", "every", "leg", "path"}, {"until"}):
            number(f"{where}.cap", row["cap"], 1, 20)
            number(f"{where}.every", row["every"], 2, 600)
            number(f"{where}.leg", row["leg"], 5, 300)
            for j, at in enumerate(row["path"]):
                spot(f"{where}.path[{j}]", at)
            if len(row["path"]) < 2:
                bad.append(f"{where}.path 는 돌아다닐 자리 둘 이상입니다")
            if row["foe"] not in design["foes"]:
                bad.append(f"{where}.foe {row['foe']} 가 foes 에 없습니다")
            if "until" in row and row["until"] not in {b["id"] for b in design["bases"]}:
                bad.append(f"{where}.until 은 기지 id 입니다. 그 기지의 건물을 부수면 더 안 나옵니다")
    life = lives(design)
    if "lives" in design and fields("lives", life, set(), {"count", "seconds", "rescue"}):
        number("lives.count", life.get("count", 1), 1, 9)
        if life.get("count", 1) > 1 and "seconds" not in life:
            bad.append("lives.seconds(되살아나기까지의 초)가 없습니다")
        number("lives.seconds", life.get("seconds", 10), 1, 120)
        if "rescue" in life and fields("lives.rescue", life["rescue"], {"at", "seconds", "beacon", "sign"}):
            spot("lives.rescue.at", life["rescue"]["at"])
            number("lives.rescue.seconds", life["rescue"]["seconds"], 1, 60)
        if not life or life == {"count": 1}:
            bad.append("lives 에 count 를 2 이상으로 적거나 rescue(동료가 살리는 자리)를 적으세요. 목숨 하나면 칸째 빼세요")
    ways = max((len(s) for c in design["classes"] for s in c["stages"] if isinstance(s, list)), default=1)
    fork = design["growth"].get("fork")
    if ways > 1 and not fork:
        bad.append(f"진화 갈래가 있는데 growth.fork(고르는 비콘)가 없습니다. {{at: [[x, y] x {ways}], beacon, sign}} 를 적으세요")
    if fork is not None and fields("growth.fork", fork, {"at", "beacon", "sign"}):
        for k, at in enumerate(fork["at"]):
            spot(f"growth.fork.at[{k}]", at)
        if ways < 2 or len(fork["at"]) != ways:
            bad.append(f"growth.fork.at 의 비콘은 갈래 수({ways})와 같아야 합니다. 갈래가 없으면 칸째 빼세요")
    heal = design["ship"].get("heal")
    if heal is not None and fields("ship.heal", heal, set(), {"every", "at"}):
        number("ship.heal.every", heal.get("every", 1), .1, 120)
        if "at" in heal:
            spot("ship.heal.at", heal["at"])
    if ("flying" in design["ship"]) != ("from" in design["ship"]):
        bad.append("ship.flying(날아오는 배)과 ship.from(오는 자리)은 함께 적거나 함께 빼세요. 빼면 처음부터 본거지가 서 있습니다")
    if f["kind"] == "hold" and not (heal or {}).get("every", 0) >= 5:
        bad.append("finale.hold: 본거지에 서 있으면 바로 낫기 때문에 버티는 것이 고비가 안 됩니다. ship.heal.every 를 5초 이상으로 적으세요")
    if sum(isinstance(b.get("first"), bool) and b["first"] for b in design["bases"]) > 3:
        bad.append("bases[].first(처음 갈 곳)는 셋까지입니다")
    return bad


def clash(design: dict, stats: dict) -> list[str]:
    """다른 칸과 부딪치는 것."""
    bad, ship = [], design["ship"]
    mine = {c.get("beacon", "Terran Beacon") for c in design["classes"]}
    names = {}
    for where, row in signs(design) + [(f"options.{k}", o) for k, o in design.get("options", {}).items()]:
        if row["beacon"] not in BEACONS:
            bad.append(f"{where}.beacon: {', '.join(BEACONS)} 가운데 하나로 적으세요")
        if row["beacon"] in mine:
            bad.append(f"{where}.beacon: 직업 비콘과 같은 {row['beacon']} 입니다. 출발할 때 직업 비콘을 모두 치우니 다른 것으로 바꾸세요")
        if names.setdefault(row["beacon"], row["sign"]) != row["sign"]:
            bad.append(f"{where}: 같은 비콘에 이름(sign)이 둘입니다({names[row['beacon']]}, {row['sign']}). 이름은 유닛 종류마다 하나뿐이니 맞추거나 비콘을 바꾸세요")
    used = {s["foe"] for b in design["bases"] for s in b["spawn"]}
    for k, row in enumerate(roams(design)):
        if row["foe"] in used:
            bad.append(f"roam[{k}]: {row['foe']} 는 다른 데서도 나옵니다. 떠돌이는 종류로 가려 움직이니 떠돌이만 쓰는 적을 foes 에 따로 두세요")
        used.add(row["foe"])
    old = {f"ship.{k}": ship[k] for k in ("start", "evolve", "upgrade", "store")}
    old.update({f"classes {c['id']}.pad": c["pad"] for c in design["classes"]})
    new = home(design)
    for a, at in new.items():
        if math.dist(at, ship["at"]) > ship["radius"] * 1.3:
            bad.append(f"{a} 자리 {at} 가 본거지에서 너무 멉니다({ship['radius'] * 1.3:.0f}칸 안)")
        for b, other in {**old, **{k: v for k, v in new.items() if k > a}}.items():
            if math.dist(at, other) < 4 and a != "heal":
                bad.append(f"{a} 자리와 {b} 자리가 {math.dist(at, other):.0f}칸 거리입니다. 4칸 넘게 띄우세요")
    for name, (at, _) in field(design).items():
        if name.startswith(("gate", "way", "final", "last")) and math.dist(at, ship["at"]) < ship["radius"] * 1.3 + 3:
            bad.append(f"{name} 자리 {at} 가 본거지 안입니다. 적이 본거지 안에서 솟지 않게 밖으로 옮기세요")
    return bad


# --- 트리거 ---

def heal(b):
    """본거지에서 회복. every 를 적으면 그 초마다 한 번, at 을 적으면 그 자리에서만."""
    row = b.g["ship"].get("heal", {})
    spot = "heal" if "at" in row else "home"
    does = [f'Modify Unit {what}("{b.ME}", "Men", 100, 0, "{spot}")' for what in ("Hit Points", "Shield Points", "Energy")]
    if row.get("every", 0) > .2:
        b.add(b.people, [b.playing, b.at(spot), b.my("rest", "Exactly", 0)], does + [b.put("rest", "Set To", b.secs(row["every"]))])
        b.add(b.people, [b.my("rest", "At least", 1)], [b.put("rest", "Subtract", 1)])
    else:
        b.add(b.people, [b.playing, b.at(spot)], does)


def ride(b, spec: dict, off=False) -> list[str]:
    """그 몸이 함께 받는 수송선을 주거나 거둔다."""
    unit = spec.get("ride", {}).get("unit")
    return [] if not unit else [f'Remove Unit("{b.ME}", "{unit}")' if off else f'Create Unit("{b.ME}", "{unit}", 1, "evolve")']


def death(b, dead):
    """영웅이 죽었을 때. dead: (조건, 그 몸의 유닛, 함께 받은 수송선) 들. 남은 목숨이 있으면 되살아나고, 없으면 동료를 기다리거나 끝이다."""
    import design as D        # design 이 이 파일을 먼저 읽으니 쓸 때 가져온다
    life, base = lives(b.g), b.shop.leave() + ([b.put("bag", "Set To", 0)] if b.g["disk"].get("carry") else [])
    again = life.get("count", 1) > 1
    for when, unit, ship in dead:
        fell = [b.playing, *when, *(b.has(body, "Exactly", 0) for body in D.forms(unit))]
        gone = base + ([f'Remove Unit("{b.ME}", "{ship}")'] if ship else [])
        if again:
            b.add(b.people, fell + [b.my("lives", "At least", 1)],
                  [b.put("state", "Set To", b.DOWN), b.put("lives", "Subtract", 1), b.put("rise", "Set To", b.secs(life["seconds"])),
                   b.say("down", seconds=life["seconds"])] + gone)
        last = [b.my("lives", "Exactly", 0)] if again else []
        if "rescue" in life:
            b.add(b.people, fell + last, [b.put("state", "Set To", b.WAITING), b.put("rise", "Set To", b.secs(life["rescue"]["seconds"])),
                                          b.say("waiting", seconds=life["rescue"]["seconds"])] + gone)
        else:
            b.add(b.people, fell + last, [b.put("state", "Set To", b.OUT), b.say("out")] + gone)
    if not life:
        return
    down, waiting = (b.my("state", "Exactly", n) for n in (b.DOWN, b.WAITING))
    if "rescue" in life:
        # 살아 있는 동료가 그 자리에 서 있는 동안만 기다리는 시간이 준다
        b.add(b.people, [b.playing, b.shop.here("rescue")], [b.mark("call")])
        b.add(b.people, [waiting, b.our("call", "At least", 1), b.my("rise", "At least", 1)], [b.put("rise", "Subtract", 1)])
        b.add(b.people, [waiting, b.my("rise", "Exactly", 0)], [b.put("state", "Set To", b.DOWN)])
    b.add(b.people, [down, b.my("rise", "At least", 1)], [b.put("rise", "Subtract", 1)])
    for when, unit, ship in dead:
        up = [b.hunting, down, b.my("rise", "Exactly", 0), *when]
        b.add(b.people, up + [b.has(unit, "Exactly", 0)], [f'Create Unit("{b.ME}", "{unit}", 1, "evolve")'])
        b.add(b.people, up + [b.has(unit)], [b.put("state", "Set To", b.PLAYING), 'Center View("evolve")', b.say("back")]
              + ([f'Create Unit("{b.ME}", "{ship}", 1, "evolve")'] if ship else []))
    b.add(b.people, [down], [b.mark("alive")])


def disks(b):
    """디스크를 집는다. carry 면 들고 본거지의 보관소까지 와야 하고, 도중에 죽거나 나가면 제자리로 돌아간다."""
    unit, carry = b.g["disk"]["unit"], b.g["disk"].get("carry")
    for i, _ in enumerate(b.g["disks"], 1):
        free = b.our(f"disk {i}", "Exactly", 0)
        for spot, need in ((f"disk {i}", []), (f"air {i}", [b.our("wings", "Exactly", 1)])):
            when = [b.hunting, b.playing, free, b.shop.here(spot)] + need
            if carry:
                b.add(b.people, when + [b.my("bag", "Exactly", 0)],
                      [b.ours(f"disk {i}", "Set To", 2), b.put("bag", "Set To", i), b.mark(f"held {i}"),
                       f'Remove Unit At Location("{b.HOLD}", "{unit}", All, "air {i}")', b.say("taken")])
            else:
                b.add(b.people, when, [b.ours(f"disk {i}", "Set To", 1), b.ours("done", "Add", 1),
                                       f'Move Unit("{b.HOLD}", "{unit}", All, "air {i}", "store")'])
        if carry:
            mine = [b.hunting, b.playing, b.my("bag", "Exactly", i)]
            b.add(b.people, mine, [b.mark(f"held {i}")])
            b.add(b.people, mine + [b.shop.here("store")],
                  [b.put("bag", "Set To", 0), b.ours(f"disk {i}", "Set To", 1), b.ours("done", "Add", 1), *b.keep(unit, "store")])
            lost = [b.our(f"disk {i}", "Exactly", 2), b.our(f"held {i}", "Exactly", 0)]
            b.add(b.people, lost, [b.say("dropped"), f'Minimap Ping("air {i}")'])
            b.add([b.SYS], lost, [b.ours(f"disk {i}", "Set To", 0), *b.keep(unit, f"air {i}")])


def raids(b):
    """습격. 때가 된 기지의 적이 몰려오거나(bases[].raid), 정한 자리에서 새로 나와 온다(gates). turn 이면 자리를 번갈아 쓴다."""
    raid = b.g.get("raid")
    if not raid:
        return
    never, target = b.secs(raid["every"]), "raid to" if "to" in raid else "home"
    b.add([b.SYS], [b.hunting], [b.ours("raid", "Add", 1)])
    lead = max(0, never - b.secs(raid["first"]))
    if lead:
        b.add([b.SYS], [b.hunting], [b.ours("raid", "Add", lead)], keep=False)
    b.add([b.SYS], [b.hunting, b.our("raid", "At least", never)], [b.ours("raid", "Set To", 0)])
    now = [b.hunting, b.our("raid", "Exactly", 0)]
    for base in raiders(b.g):
        for foe in dict.fromkeys(s["foe"] for s in base["spawn"]):
            b.add([b.SYS], now + [f"Elapsed Time(At least, {b.clock(base['raid'])})"],
                  [b.ours("raided", "Set To", 1), b.order(foe, f"base {base['id']}", target)])
    turn = raid.get("turn")
    for k, g in enumerate(gates(b.g), 1):
        when = now + [f"Elapsed Time(At least, {b.clock(max(g.get('from', 0), raid['first']))})"] + ([b.our("turn", "Exactly", k - 1)] if turn else [])
        for foe, n in g["foes"].items():
            for who, h in b.sizes():
                b.add([b.SYS], when + who + [b.has(b.foe(foe), "At most", HERD, b.SYS)],
                      [b.ours("raided", "Set To", 1), f'Create Unit("{b.SYS}", "{b.foe(foe)}", {b.crowd(n, h)}, "gate {k}")', b.order(foe, f"gate {k}", target)])
    if turn:
        b.add([b.SYS], now, [b.ours("turn", "Add", 1)])
        b.add([b.SYS], [b.our("turn", "At least", len(gates(b.g)))], [b.ours("turn", "Set To", 0)])


def begin(b, heads: int) -> list[str]:
    """출발할 때 나와 있는 떠돌이 무리."""
    return [f'Create Unit("{b.SYS}", "{b.foe(row["foe"])}", {b.crowd(row["cap"], heads)}, "way {r} 1")' for r, row in enumerate(roams(b.g), 1)]


def roaming(b):
    """떠돌이 적. 한 무리가 정한 자리를 돌며 만나는 것을 친다. 죽으면 처음 자리에서 다시 나온다."""
    for r, row in enumerate(roams(b.g), 1):
        unit, base = b.foe(row["foe"]), next((q for q in b.g["bases"] if q["id"] == row.get("until")), None)
        stands = [T.stands(b, base)] if base else []
        for who, h in b.sizes():
            few = [b.hunting, *who, *stands, b.has(unit, "At most", b.crowd(row["cap"], h) - 1, b.SYS)]
            b.add([b.SYS], few + [b.our(f"roam {r}", "At least", b.secs(row["every"] / b.swell(h)))],
                  [f'Create Unit("{b.SYS}", "{unit}", 1, "way {r} 1")', b.ours(f"roam {r}", "Set To", 0)])
            b.add([b.SYS], few, [b.ours(f"roam {r}", "Add", 1)])
        leg, n = b.secs(row["leg"]), len(row["path"])
        for k in range(n):
            b.add([b.SYS], [b.hunting, b.our(f"leg {r}", "Exactly", k * leg)], [b.order(row["foe"], "Anywhere", f"way {r} {(k + 1) % n + 1}")])
        b.add([b.SYS], [b.hunting], [b.ours(f"leg {r}", "Add", 1)])
        b.add([b.SYS], [b.our(f"leg {r}", "At least", n * leg)], [b.ours(f"leg {r}", "Set To", 0)])


def finale(b):
    """다 모은 뒤. final: 0 아직, 1 시작함, 2 보스가 나옴."""
    f, won = b.g["finale"], [b.ours("phase", "Set To", b.WON)]
    full = [b.hunting, b.our("done", "At least", len(b.g["disks"]))]
    if f["kind"] == "instant":
        return b.add([b.SYS], full, won)
    on = [b.hunting, b.our("final", "At least", 1)]
    for who, h in b.sizes() if f.get("with") else [([], 1)]:        # 보스는 하나뿐이라 함께 나오는 부하의 수로 맞춘다
        b.add([b.SYS], full + who + [b.our("final", "Exactly", 0)],
              [b.ours("final", "Set To", 1)] + [f'Create Unit("{b.SYS}", "{b.foe(foe)}", {b.crowd(n, h)}, "final")' for foe, n in f.get("with", {}).items()])
    ping = {"boss": ["final"], "hold": [f"last {k}" for k in range(1, len(f.get("gates", [])) + 1)], "return": ["home"]}[f["kind"]]
    b.add(b.people, on, [b.say("final", seconds=f.get("seconds", 0))] + [f'Minimap Ping("{p}")' for p in ping], keep=False)
    if f["kind"] == "return":
        # 사람들이 밖에 있다고 알릴 틈을 준 뒤에 센다
        b.add(b.people, on + [b.playing, b.shop.away("home")], [b.mark("outside")])
        b.add([b.SYS], on, [b.ours("clock", "Add", 1)])
        b.add([b.SYS], on + [b.our("clock", "At least", 2 * b.STAY), b.our("outside", "Exactly", 0), b.our("alive", "At least", 1)], won)
    if f["kind"] == "boss":
        here = [b.has(f["unit"], "At least", 1, b.SYS)]
        b.add([b.SYS], on + [b.our("final", "Exactly", 1), b.has(f["unit"], "Exactly", 0, b.SYS)], [f'Create Unit("{b.SYS}", "{f["unit"]}", 1, "final")'])
        b.add([b.SYS], on + [b.our("final", "Exactly", 1), *here], [b.ours("final", "Set To", 2)])
        b.add([b.SYS], on + [b.our("final", "Exactly", 2), b.has(f["unit"], "Exactly", 0, b.SYS)], won)
        if "comes" in f:
            b.add([b.SYS], on + [b.our("clock", "Exactly", 0), *here], [f'Order("{b.SYS}", "{f["unit"]}", "Anywhere", "home", attack)'])
            b.add([b.SYS], on, [b.ours("clock", "Add", 1)])
            b.add([b.SYS], [b.our("clock", "At least", b.secs(f["comes"]))], [b.ours("clock", "Set To", 0)])
    if f["kind"] == "hold":
        # 본거지에 한 사람이라도 있을 때만 시간이 간다
        inside, every, end = b.our("inside", "At least", 1), b.secs(f["every"]), b.secs(f["seconds"])
        b.add(b.people, on + [b.playing, b.shop.here("home")], [b.mark("inside")])
        b.add([b.SYS], on + [inside], [b.ours("clock", "Add", 1)])
        for k in range(1, len(f["gates"]) + 1):
            for foe, n in f["waves"].items():
                for who, h in b.sizes():
                    b.add([b.SYS], on + who + [b.our("wave", "Exactly", 0), b.has(b.foe(foe), "At most", HERD, b.SYS)],
                          [f'Create Unit("{b.SYS}", "{b.foe(foe)}", {b.crowd(n, h)}, "last {k}")', b.order(foe, f"last {k}", "home")])
        b.add([b.SYS], on, [b.ours("wave", "Add", 1)])
        b.add([b.SYS], [b.our("wave", "At least", every)], [b.ours("wave", "Set To", 0)])
        for part in (.5, .75):
            b.add(b.people, on + [b.our("clock", "At least", round(end * part))], [b.say("final_left", left=round(f["seconds"] * (1 - part)))], keep=False)
        b.add([b.SYS], on + [b.our("clock", "At least", end)], won)
