"""누가 무엇을 맡나. 역할마다 될 수 있는 조건, 유닛끼리 겹치면 안 되는 것, 구역 종류마다 있어야 하는 칸.

쓸 수 있는 유닛은 목록이 아니라 조건으로 가른다. 게임이 막는 것과 놀이가 안 되는 것만 거절한다(why_not). GOOD 은 처음 떠올릴 만한 것일 뿐이다.
여기 표에 없는 유닛의 속도와 탄, 챙길 것은 공용 표(scripts/unit_facts.py)에서 읽는다.
"""
from __future__ import annotations

import math

import form
import rules
import unit_facts

HUMANS = ("Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)", "Terran Ghost", "Terran Medic")
GOOD = {
    "hero": (*HUMANS, "Protoss Zealot", "Fenix (Zealot)", "Protoss Dragoon", "Zerg Hydralisk", "Terran Vulture", "Terran Goliath"),
    "soldier": ("Terran Marine", "Terran Firebat", "Gui Montag (Firebat)", "Terran Ghost", "Protoss Zealot"),
    "commander": ("Alan Schezar (Goliath)", "Edmund Duke (Tank Mode)", "Terran Goliath", "Jim Raynor (Vulture)", "Fenix (Dragoon)", "Gui Montag (Firebat)"),
    "risen": ("Devouring One (Zergling)", "Fenix (Zealot)", "Torrasque (Ultralisk)", "Zerg Zergling", "Infested Kerrigan (Infested Terran)"),
    "vehicle": ("Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)", "Terran Goliath", "Terran Vulture", "Protoss Dragoon", "Terran Wraith"),
    "foes": ("Infested Kerrigan (Infested Terran)", "Zerg Zergling", "Devouring One (Zergling)", "Zerg Hydralisk", "Hunter Killer (Hydralisk)", "Zerg Ultralisk",
             "Torrasque (Ultralisk)", "Zerg Mutalisk", "Zerg Guardian", "Protoss Zealot", "Protoss Archon", "Infested Duran", "Terran Marine", "Terran Firebat", "Terran Goliath",
             "Terran Vulture", "Terran Wraith"),
    "cargo": ("Terran SCV", "Terran Civilian", "Protoss Reaver", "Terran Siege Tank (Tank Mode)", "Terran Goliath", "Protoss Dragoon", "Terran Vulture"),
}
ITEMS = ("Data Disc", "Khaydarin Crystal", "Psi Emitter", "Flag", "Uraj Crystal", "Khalis Crystal", "Young Chrysalis")
TANKS = ("Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2", "Protoss Vespene Gas Orb Type 1", "Protoss Vespene Gas Orb Type 2",
         "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2")
PLACED = {"barrel", "find", "kit", "wall", "guard", "target", "commander", "cargo", "vehicle", "civilian", "army"}      # 만들지 않고 처음부터 놓는 역할
ROLES = {
    "soldier": "부대의 병사. muster 와 ally 로 채워지고, 좀비가 된 사람이 문다", "commander": "부대를 이끄는 대장", "risen": "죽은 사람이 되는 좀비. 붙어서 때리는 유닛",
    "vehicle": "올라타는 차. 작은 적을 밟는다", "barrel": "터지는 연료통", "civilian": "숨어 있는 시민", "find": "seek 와 item 의 물건", "kit": "구급상자", "wall": "길을 막는 바리케이드",
}
LIFE = {"Zerg Broodling": "75초쯤 뒤에 저절로 죽을 수 있습니다"}
# 총은 없고 마법으로 싸우는 사람에게 열어 줄 기술. 기운을 쓰는 만큼만 나간다
SPELLS = {"Protoss High Templar": (19,), "Protoss Dark Archon": (29, 31), "Zerg Defiler": (14, 15), "Unclean One (Defiler)": (14, 15), "Zerg Queen": (13, 17), "Matriarch (Queen)": (13, 17),
          "Terran Science Vessel": (6, 7), "Magellan (Science Vessel)": (6, 7)}
# 달리는 속도(픽셀/프레임). units.dat 에 없는 걷는 유닛은 널리 알려진 값이다. 게임에서 재지는 않았다
SPEED = {**dict.fromkeys((*HUMANS, "Terran Civilian", "Infested Kerrigan (Infested Terran)", "Infested Duran", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)",
                          "Sarah Kerrigan (Ghost)", "Protoss Zealot", "Fenix (Zealot)", "Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)"), 4),
         "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57, "Zerg Zergling": 5.49, "Devouring One (Zergling)": 5.49, "Zerg Hydralisk": 3.66,
         "Hunter Killer (Hydralisk)": 3.66, "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 5.12, "Protoss Dragoon": 5, "Fenix (Dragoon)": 5, "Protoss Reaver": 1.78,
         "Warbringer (Reaver)": 1.78, "Zerg Defiler": 4, "Unclean One (Defiler)": 4}
STIM = ("Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)")
CRITTERS = range(89, 97)
KINDS = {
    "march": ("부대와 함께 stop 까지 간다", "떼가 다 나온 뒤 stop 에 도착하고 남은 적이 3마리 이하(end=clear), 또는 도착하면 바로(end=arrive)", ()),
    "seek": ("흩어져서 물건을 찾거나 정한 자리에 심는다", "finds 가운데 need 곳을 채움", ("finds",)),
    "hold": ("화면 시계가 0 이 될 때까지 버틴다. guard 가 있으면 그 건물을 지킨다", "시계 0", ("seconds",)),
    "boss": ("정해진 센 적을 잡는다. 여럿이면 모두", "bosses 가 다 죽음", ("bosses",)),
    "escort": ("느린 것을 stop 까지 데려간다. push 면 사람이 곁에 있을 때만 움직인다", "cargo 가 stop 에 닿음. 부서지면 진다", ("cargo",)),
    "raze": ("적 건물을 부순다. 떼가 건물(#0)에서 나오게 하면 부술 때마다 그 떼가 끊긴다", "targets 가 다 부서짐", ("targets",)),
    "run": ("시계가 0 이 되기 전에 stop 으로 달린다", "쓰러지지 않은 사람이 모두 stop 에 들어옴. 늦으면 late 대로", ("seconds",)),
}
SIZES = {1: "small", 2: "medium", 3: "large", 0: "none"}         # none 은 독립형. 가스통 같은 물건이고 무엇으로 때려도 0.5 만 깎인다
# 피해 종류(1 폭발형, 2 진동형, 3 일반형)와 상대 크기의 배율
PLAIN = dict.fromkeys(("small", "medium", "large"), 1)
FACTOR = {1: {"small": .5, "medium": .75, "large": 1}, 2: {"small": 1, "medium": .5, "large": .25}, 3: PLAIN, 4: PLAIN, 0: PLAIN}


def pace(stats, name) -> float:
    row = stats[name]
    return SPEED.get(name) or unit_facts.pace(name) or 0


def gun_of(stats, name) -> dict:
    """쏘는 몸. 골리앗과 탱크는 포탑이, 캐리어와 리버는 탄이 쏜다."""
    row = stats[name]
    if name in unit_facts.AMMO:
        own = stats[unit_facts.AMMO[name]]
        every = unit_facts.gun(name)["cooldown"]
        # 캐리어는 여러 기가 함께 쏜다. 간격을 그만큼 줄여 어림한다
        return {**own, "ground_cooldown": every / (rules.AMMO.get(name, 5) if "Carrier" in name else 1), "ground_range": row["target_range"] * 32, "air_range": row["target_range"] * 32}
    return stats["#"][row["subunit1"]] if row["ground_weapon"] >= 130 and row["subunit1"] != 228 else row


def bodies(stats, name) -> list[int]:
    row = stats[name]
    return [row["id"]] + ([row["subunit1"]] if row["subunit1"] != 228 else [])


def guns(stats, name) -> list[int]:
    row = gun_of(stats, name)
    return [g for g in dict.fromkeys((row["ground_weapon"], row["air_weapon"])) if g is not None and g < 130]


def size(stats, name) -> str:
    return SIZES[stats[name]["size"]]


def hits_air(stats, name) -> bool:
    return gun_of(stats, name)["air_weapon"] < 130


def hits_ground(stats, name) -> bool:
    return gun_of(stats, name)["ground_weapon"] < 130


def hit(d, stats, a, b) -> float:
    """a 가 b 를 한 번 때릴 때 깎는 체력. 방어를 뺀 뒤 피해 종류와 크기의 배율을 곱한다. 적어도 0.5 는 깎인다."""
    row = gun_of(stats, a)
    raw, armor = d["stats"][a].get("damage", row["ground_damage"]), d["stats"].get(b, {}).get("armor", stats[b]["armor"])
    times = min(2, max(1, row["ground_hits"]))            # 화염은 3번 나가지만 다 맞는지 확인하지 못해 2번으로 센다
    kind = size(stats, b)
    return max(.5, (raw - armor) * (0 if kind == "none" else FACTOR[row["ground_dmg_type"]][kind])) * times


def rate(stats, a) -> float:
    """실제 1초에 몇 번 때리나."""
    row = gun_of(stats, a)
    return 23.81 / max(1, row["ground_cooldown"] or row.get("air_cooldown") or 30)


def touches(stats, a, b) -> bool:
    """a 가 b 를 때릴 수 있나. 나는 것은 하늘을 때리는 유닛만 잡는다."""
    return hits_air(stats, a) if stats[b]["flyer"] else hits_ground(stats, a)


def reach(stats, a) -> int:
    return gun_of(stats, a)["ground_range"]


def techs(d) -> set[int]:
    """열어 둘 기술. 스팀팩과 치료는 원래 쓰는 것이라 연구된 채로 준다. 시즈 모드, 마인, 버로우, 클로킹, 락다운은 이 놀이에 쓸모가 없어 닫는다."""
    mine = {h["unit"] for h in d["heroes"]}
    return ({0} if mine & set(STIM) else set()) | ({34} if "Terran Medic" in mine | set(d["army"]) | gifts(d) else set()) | {t for n in mine for t in SPELLS.get(n, ())}


def gifts(d) -> set[str]:
    """길에서 부대에 합류하는 유닛."""
    out = {p[3] for s in d["sections"] for p in s["people"] if p[3]}
    return out | {way["gift"][0] for f in d["options"]["forks"] for way in f["ways"].values() if "gift" in way}


def troop(d) -> list[str]:
    """부대에 있을 수 있는 유닛. 대장은 빼고."""
    u = d["units"]
    more = [u["soldier"]] if "soldier" in u and (any("muster" in s for s in d["sections"]) or any(s["kind"] == "ally" for s in d["skills"])) else []
    return list(dict.fromkeys([*d["army"], *more, *sorted(gifts(d))]))


def fighters(d) -> set[str]:
    u = d["units"]
    out = {h["unit"] for h in d["heroes"]} | set(d["foes"].values()) | set(troop(d)) | {u[r] for r in ("soldier", "commander", "risen", "vehicle", "barrel") if r in u}
    for s in d["sections"]:
        out |= {s[k]["unit"] for k in ("guard", "cargo") if k in s} | {t[0] for t in s["targets"]}
    return out


def marks(d) -> set[str]:
    """바닥 표시로 쓰는 비콘. 이름은 종류마다 하나라 쓰임마다 다른 종류를 쓴다."""
    out = {rules.MARKS["find"]} if any(s["finds"] for s in d["sections"]) or any("item" in s["by"] for s in d["skills"]) else set()
    out |= {rules.MARKS["fork"]} if d["options"]["forks"] else set()
    out |= {rules.MARKS["pick"]} if d["crew"] == "pick" else set()
    return out | ({rules.MARKS["offer"]} if any("offer" in s["by"] for s in d["skills"]) else set())


def seen(d) -> set[str]:
    out = fighters(d) | {d["units"][r] for r in ("civilian", "find", "kit", "wall") if r in d["units"]} | marks(d)
    return out | ({rules.chooser(d)} if d["crew"] == "pick" else set())


def why_not(stats, role, name) -> str:
    """그 역할을 못 맡는 까닭. 맡을 수 있으면 빈 글. 게임이 막는 것과 놀이가 안 되는 것만 막고, 나머지는 remarks 가 알린다."""
    row = stats.get(name)
    if row is None or name == "#":
        return "없는 유닛입니다. 이름은 splash-cli unit types 로 보세요"
    stop = unit_facts.limits(name, "placed" if role in PLACED else "create")
    if stop:
        return stop[0]
    house = 106 <= row["id"] <= 175 and row["hp"] >= 1 and "nused" not in name
    if role == "wall":
        return "" if house else "건물이어야 길을 막습니다"
    if role == "target":
        return "" if house else "건물이어야 합니다. 움직이는 적은 bosses 로 하세요"
    if role == "barrel":
        return "" if house or name in TANKS else "건물이나 가스통이어야 합니다. 그 자리에 서 있다가 부서져야 터집니다"
    if role in ("find", "kit", "guard") and (house or name in ITEMS and role != "guard"):
        return ""
    if row["id"] > 105 or row["invincible"]:
        return "움직이는 유닛이어야 합니다" if role not in ("find", "kit", "guard") else "건물이나 유닛, 바닥에 놓는 물건이어야 합니다"
    if row["id"] in CRITTERS and role in ("hero", "civilian", "chooser", "find", "kit", "guard"):
        return "저 혼자 돌아다녀 정한 자리를 벗어납니다"
    if role in ("find", "kit", "guard", "civilian"):
        return ""
    if role != "foes" and not pace(stats, name):
        return "안 움직입니다"
    if name in unit_facts.DIES and role != "foes":
        return "한 번 때리면 죽습니다. 적(foes)으로만 쓸 수 있습니다"
    if role in ("foes", "risen", "soldier") and not hits_ground(stats, name):
        return "땅을 못 때립니다"
    if role == "hero" and not hits_ground(stats, name) and name != "Terran Medic" and name not in SPELLS:
        return "땅을 못 때리고 쓸 마법도 없습니다"
    return ""


def remarks(d, stats) -> list[str]:
    """쓸 수는 있지만 알아 둘 것. 맵이 챙긴 것과 모의가 잘 못 재는 것."""
    out, who = [], rules.cast_of(d)
    ours, foes = who[rules.ME] + who[rules.ARMY], who[rules.HORDE]
    call = lambda n: f"{d['names'].get(n, n)}({n})"
    for n in dict.fromkeys(ours + foes):
        if n in unit_facts.AMMO:
            out.append(f"{call(n)}: 탄은 맵이 계속 채워 줍니다. 모의가 힘을 잘 못 재니 게임에서 확인하세요")
        elif unit_facts.rough(n) and n != "Terran Medic":
            out.append(f"{call(n)}: {unit_facts.rough(n)}. 모의가 힘을 잘 못 재니 게임에서 확인하세요")
        if n in LIFE:
            out.append(f"{call(n)}: {LIFE[n]}. 게임에서 확인하세요")
        if rules.hidden(n):
            out.append(f"{call(n)}: 숨어 있는 유닛입니다. 서로 시야를 나눠 보이게 했습니다" + (". 대신 좀비 둘레가 사람에게 밝게 보입니다" if n in foes else ""))
    if "Zerg Lurker" in foes + who[rules.ARMY]:
        out.append("Zerg Lurker: 땅에 묻혀야 때립니다. 컴퓨터가 스스로 묻는지 게임에서 확인하세요")
    out += [f"{call(n)}: 날아다녀 벽과 바리케이드가 안 막습니다" for n in dict.fromkeys(ours) if stats[n]["flyer"] and n != d["units"].get("vehicle")]
    if "risen" in d["units"] and reach(stats, d["units"]["risen"]) > 64:
        out.append(f"{call(d['units']['risen'])}: 멀리서 쏘는 좀비입니다. 물러 다가가는 긴장이 줄어듭니다")
    out += [f"{call(n)}: 저 혼자 조금씩 돌아다닙니다" for n in [*who[rules.ARMY], *(s["cargo"]["unit"] for s in d["sections"] if "cargo" in s)] if stats[n]["id"] in CRITTERS]
    out += [f"{call(n)}: 크립 위가 아니어도 서는지 게임에서 확인하세요" for n in dict.fromkeys(d["units"][r] for r in ("wall", "barrel", "find", "kit") if r in d["units"]) if stats[n]["flags"] & 0x20000]
    moved = [f"{a} 대신 {b}" for a, b in ((v, rules.slots(d)[k]) for k, v in rules.VARS.items()) if a != b]
    if moved:
        out.append(f"맵에 나오는 건물과 겹쳐 셈하는 칸을 옮겼습니다({', '.join(moved)}). 얹는 트리거에서 이 칸을 쓰면 바꾼 이름으로 적으세요")
    return out


def judge(d, stats) -> list[str]:
    bad, u, on = [], d["units"], form.used(d)
    need = {"commander": "commander" in on, "risen": bool(on & {"turn", "stay"}), "vehicle": "vehicles" in on, "barrel": "barrels" in on, "civilian": "people" in on, "kit": "kits" in on,
            "find": "seek" in on or any("item" in s["by"] for s in d["skills"]), "wall": any("gate" in s for s in d["sections"]),
            "soldier": "turn" in on or any("muster" in s for s in d["sections"]) or any(s["kind"] == "ally" for s in d["skills"])}
    bad += [f"units.{r}: 빠졌습니다. {ROLES[r]}" for r, want in need.items() if want and r not in u]
    for role, name in u.items():
        if role not in ROLES:
            bad.append(f"units.{role}: 모르는 역할입니다. 쓸 수 있는 역할: {', '.join(ROLES)}")
        elif not need[role] and role != "commander":
            bad.append(f"units.{role}: 이 설계에는 쓰이지 않습니다. 지우거나, 구역에 놓으세요")
        elif why_not(stats, role, name):
            bad.append(f"units.{role}: {name} 을 쓸 수 없습니다. {why_not(stats, role, name)}")
    jobs = [(f"heroes[{i}]", "hero", h["unit"]) for i, h in enumerate(d["heroes"])] + [(f"foes.{f}", "foes", n) for f, n in d["foes"].items()]
    jobs += [(f"army.{n}", "army", n) for n in d["army"]] + [("합류하는 유닛(people, gift)", "troop", n) for n in gifts(d)]
    for s in d["sections"]:
        jobs += [(f"sections[{s['id']}].{k}", k, s[k]["unit"]) for k in ("guard", "cargo") if k in s] + [(f"sections[{s['id']}].targets", "target", t[0]) for t in s["targets"]]
    jobs += [("pick.unit", "chooser", rules.chooser(d))] if d["crew"] == "pick" else []
    bad += [f"{where}: {name} 을 쓸 수 없습니다. {why_not(stats, role, name)}" for where, role, name in jobs if why_not(stats, role, name)]
    ruins = {*d["land"]["ruins"]["units"], *(r[0] for r in d["land"]["ruins"]["at"])}
    bad += [f"land.ruins: {n} 은 건물이 아니거나 없는 유닛입니다" for n in ruins if n not in stats or not (106 <= stats[n]["id"] <= 187)]
    if bad:
        return bad
    # 이름과 능력치는 종류마다 하나라 하는 일이 다르면 유닛도 달라야 한다
    used: dict[str, str] = {}
    mine = [(w, n) for w, r, n in jobs if r in ("hero", "foes")] + [(f"units.{r}", n) for r, n in u.items() if r != "soldier"] + [("부대", n) for n in dict.fromkeys([*troop(d), *([u["soldier"]] if "soldier" in u else [])])]
    mine += list(dict.fromkeys((r, n) for _w, r, n in jobs if r in ("guard", "cargo", "target")))
    if d["crew"] == "pick" and rules.chooser(d) in {*rules.cast_of(d)[rules.ME], *d["foes"].values()}:
        mine.append(("pick.unit", rules.chooser(d)))
    for where, name in mine + [(f"{m} 표시", m) for m in marks(d)]:
        if name in used:
            bad.append(f"{where}: {name} 은 {used[name]} 에서도 씁니다. 능력치와 이름은 유닛 종류마다 하나뿐이니 다른 유닛으로 바꾸세요")
        used.setdefault(name, where)
    bad += [f"land.ruins: {n} 은 {used[n]} 에서도 씁니다. 폐건물이 {d['names'].get(n, n)} 으로 보입니다" for n in ruins if n in used and used[n] != "units.wall"]
    bad += [f"small: {f} 은 foes 에 없습니다" for f in d["small"] if f not in d["foes"]]
    truck = {s["cargo"]["unit"] for s in d["sections"] if "cargo" in s}
    for name in sorted(fighters(d)):
        if name not in d["stats"]:
            bad.append(f"stats.{name}: 빠졌습니다. 맵에 나와 싸우거나 맞는 유닛입니다")
        elif guns(stats, name) and "damage" not in d["stats"][name] and not (name in unit_facts.AMMO and name in truck):      # 짐으로 가는 리버는 탄이 없어 안 쏜다
            bad.append(f"stats.{name}.damage: 빠졌습니다. 원래 피해는 {gun_of(stats, name)['ground_damage'] or gun_of(stats, name)['air_damage']} 입니다")
    bad += [f"stats.{n}: 맵에 안 나오는 유닛입니다. 지우거나 이름을 확인하세요" for n in d["stats"] if n not in fighters(d)]
    bad += [f"names.{n}: 빠졌습니다. 맵에 나오는 유닛입니다" for n in sorted(seen(d)) if n not in d["names"]]
    bad += [f"names.{n}: 맵에 안 나오는 유닛입니다. 지우거나 이름을 확인하세요" for n in d["names"] if n not in seen(d)]
    owner: dict[int, str] = {}
    for name in sorted(fighters(d) & set(d["stats"])):
        for g in guns(stats, name):
            other = owner.setdefault(g, name)
            if d["stats"][other].get("damage") != d["stats"][name].get("damage"):
                bad.append(f"stats.{name}.damage: {other} 과 무기가 같습니다. 피해를 같게 적거나 유닛을 바꾸세요")
    bad += [f"sounds.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(rules.SOUNDS)}" for k in d["sounds"] if k not in rules.SOUNDS]
    bad += people(d, stats)
    for i, s in enumerate(d["sections"]):
        bad += section(d, s, i, stats)
    return bad + links(d)


def people(d, stats) -> list[str]:
    """사람이 조종하는 군인, 힘이 느는 길, 죽음, 지는 때."""
    bad, mine, u = [], [h["unit"] for h in d["heroes"]], d["units"]
    first = [h["unit"] for h in d["heroes"] if h["start"]]
    ids = [s["id"] for s in d["sections"]]
    if len(d["heroes"]) > 6 or not first:
        bad.append("heroes: 6종까지이고, 처음부터 쓰는 군인(start)이 하나는 있어야 합니다")
    if d["crew"] == "pick":
        pads = d["pick"]["pads"]
        if len(pads) != len(first) or len(first) < 2:
            bad.append(f"pick.pads: 처음부터 고를 수 있는 군인이 {len(first)}종인데 비콘이 {len(pads)}개입니다. 둘 이상을 같은 수로 맞추세요")
        if not 8 <= d["pick"]["seconds"] <= 90:
            bad.append("pick.seconds: 8~90 입니다")
        if any(math.dist(p, d["camp"]["start"]) > 9 for p in pads) or any(math.dist(a, b) < 4 for i, a in enumerate(pads) for b in pads[:i]):
            bad.append("pick.pads: camp.start 에서 9타일 안에, 서로 4타일 넘게 떼어 놓으세요. 안 가 본 곳은 검어서 멀면 안 보입니다")
    made = {s["to"] for s in d["skills"] if s["kind"] == "unit" and "to" in s}
    bad += [f"heroes: {n} 은 처음에도 못 고르고 바뀌지도 않아 안 나옵니다" for n in mine if n not in first and n not in made]
    if len(d["skills"]) > 8:
        bad.append("skills: 8개까지입니다")
    for i, s in enumerate(d["skills"]):
        where = f"skills[{i}]"
        by = s["by"]
        bad += [f"{where}.for: {n} 은 heroes 에 없습니다" for n in s["for"] if n not in mine]
        for key in ("section", "offer"):
            if key in by and by[key] not in ids:
                bad.append(f"{where}.by.{key}: {by[key]} 라는 구역이 없습니다")
        if "offer" in by and by["offer"] not in d["offers"]:
            bad.append(f"offers.{by['offer']}: 빠졌습니다. 그 구역이 끝난 뒤 무엇을 고르는지 알리는 글입니다")
        if by.get("section", by.get("offer")) == ids[-1]:
            bad.append(f"{where}.by: 마지막 구역에서 얻으면 쓸 데가 없습니다")
        if s["kind"] == "unit":
            if s.get("to") not in mine:
                bad.append(f"{where}.to: heroes 에 적은 유닛이어야 합니다")
            if s["every"]:
                bad.append(f"{where}.every: unit 은 한 번만 바뀝니다. 0 으로 두세요")
        elif s["kind"] in ("guard", "sweep", "ally") and not s["power"]:
            bad.append(f"{where}.power: 빠졌습니다. {form.SKILL['power'][3]}")
        if s["kind"] in ("guard", "sweep") and s["every"] < 4:
            bad.append(f"{where}.every: {s['kind']} 는 4초 넘게 적으세요. 되풀이해서 나가는 기술입니다")
        if s["kind"] == "guard" and s["every"] and s["power"] * 2 > s["every"]:
            bad.append(f"{where}: 무적이 전체의 {s['power'] / s['every']:.0%} 입니다. 절반 아래로 하세요. 안 죽으면 승패가 안 납니다")
        if s["kind"] == "heal" and 0 < s["every"] < 10:
            bad.append(f"{where}.every: 체력이 {s['every']}초마다 가득 차면 안 죽습니다. 10 넘게 하세요")
        if s["kind"] == "sweep" and not d["small"]:
            bad.append(f"{where}: sweep 이 죽일 작은 적(small)이 없습니다")
        if len(s["name"]) > 14:
            bad.append(f"{where}.name: 14자를 넘습니다")
    offers = {s["by"]["offer"] for s in d["skills"] if "offer" in s["by"]}
    bad += [f"offers.{k}: 이 구역에서 고르는 기술이 skills 에 {sum(s['by'].get('offer') == k for s in d['skills'])}개입니다. 둘 이상 두세요" for k in {*offers, *d["offers"]}
            if sum(s["by"].get("offer") == k for s in d["skills"]) < 2]
    if len(offers) > 4:
        bad.append("offers: 네 구역까지입니다")
    death, below = d["death"], d["lose"]["below"]
    if death["as"] != "stay":
        for k, low, high in (("seconds", 25, 180), ("bites", 1, 8), ("returns", 1, 5)) if death["as"] == "turn" else (("seconds", 5, 60), ("lives", 0, 9)):
            if k == "seconds" and death["as"] == "turn" and death[k] == 0:
                continue
            if not low <= death[k] <= high:
                bad.append(f"death.{k}: {low}~{high} 입니다")
        if death["as"] == "turn" and u.get("soldier") not in troop(d):
            bad.append("death.as: turn(기본) 은 물 병사가 있어야 합니다. army 에 soldier 를 넣거나 wait, stay 로 바꾸세요")
    if d["lose"]["commander"] and "commander" not in u:
        bad.append("units.commander: lose.commander 를 켰으니 대장이 있어야 합니다")
    if below and (below[0] not in d["army"] or d["army"].get(below[0], 0) < below[1]):
        bad.append(f"lose.below: {below[0]} 이 army 에 {below[1]}기 넘게 있어야 합니다. 시작하자마자 집니다")
    if sum(d["army"].values()) > 60:
        bad.append(f"army: {sum(d['army'].values())}기입니다. 60기까지입니다. 좁은 길에서 엉켜 못 나아갑니다")
    return bad


def section(d, s, i, stats) -> list[str]:
    who, kind, bad = f"sections[{s['id']}]", s["kind"], []
    for key in KINDS[kind][2]:
        if not s.get(key):
            bad.append(f"{who}.{key}: {kind} 에 꼭 있어야 합니다. {KINDS[kind][0]}")
    for key, only in (("finds", ("seek",)), ("seconds", ("hold", "run")), ("guard", ("hold",)), ("bosses", ("boss",)), ("cargo", ("escort",)), ("targets", ("raze",))):
        if s.get(key) and kind not in only:
            bad.append(f"{who}.{key}: {', '.join(only)} 에서만 씁니다")
    if bad:
        return bad
    names, foes = set(s["nests"]), d["foes"]
    if len(names) > 6:
        bad.append(f"{who}.nests: 6곳까지입니다")
    span = s["loop"] or s.get("seconds")
    for t, foe, n, spot, _way in s["waves"]:
        if foe not in foes:
            bad.append(f"{who}.waves: {foe} 은 foes 에 없습니다")
        elif not pace(stats, foes[foe]):
            bad.append(f"{who}.waves: {foe}({foes[foe]}) 는 안 움직여 떼로 못 옵니다. sleepers 나 bosses 에 두세요")
        if spot not in names and spot not in ("@lead", "@people") and not (spot[:1] == "#" and spot[1:].isdigit() and int(spot[1:]) < len(s["targets"])):
            bad.append(f"{who}.waves: 나오는 곳 {spot} 이 nests 에 없습니다. @lead, @people 이나 부술 건물 #0 도 됩니다")
        if span and t >= span:
            bad.append(f"{who}.waves: {t}초의 떼가 {'loop' if s['loop'] else 'seconds'} {span} 보다 늦어 안 나옵니다")
    if s["loop"] and not 15 <= s["loop"] <= 240:
        bad.append(f"{who}.loop: 15~240 입니다")
    if kind == "march" and s["loop"] and s["end"] == "clear":
        bad.append(f"{who}.loop: 떼가 끝없이 나오면 다 잡을 수 없습니다. end 를 arrive 로 하거나 loop 를 지우세요")
    bad += [f"{who}.sleepers: {f} 은 foes 에 없습니다" for f, _n, _p in s["sleepers"] if f not in foes]
    if kind == "seek" and not 1 <= s["need"] <= len(s["finds"]) <= 6:
        bad.append(f"{who}.need: 1 이상이고 finds 의 수({len(s['finds'])}, 6까지)를 넘지 않아야 합니다")
    if "seconds" in s and not 30 <= s["seconds"] <= 600:
        bad.append(f"{who}.seconds: 30~600 입니다")
    for b in s["bosses"]:
        if b["foe"] not in foes:
            bad.append(f"{who}.bosses: {b['foe']} 은 foes 에 없습니다")
        elif any(w[1] == b["foe"] for w in s["waves"]) or any(x[0] == b["foe"] for x in s["sleepers"]):
            bad.append(f"{who}.bosses: {b['foe']} 가 이 구역의 떼로도 나옵니다. 떼로 나온 것이 죽어도 보스를 잡은 것으로 셉니다. 다른 유닛으로 하세요")
    if s["bosses"] and (min(b["from"] for b in s["bosses"]) != 1 or max(b["from"] for b in s["bosses"]) > d["players"]):
        bad.append(f"{who}.bosses.from: 혼자여도 나오는 보스(1)가 하나는 있어야 하고, 1~{d['players']} 안이어야 합니다")
    if len({b["foe"] for b in s["bosses"]}) != len(s["bosses"]):
        bad.append(f"{who}.bosses: 보스끼리 다른 유닛이어야 저마다 죽었는지 셉니다")
    if len(s["targets"]) > 6:
        bad.append(f"{who}.targets: 6채까지입니다")
    if "cargo" in s:
        same = [q["id"] for q in d["sections"][:i] if q.get("cargo", {}).get("unit") == s["cargo"]["unit"]]
        if "at" not in s["cargo"] and not same:
            bad.append(f"{who}.cargo.at: 처음 나오는 짐이니 놓을 자리를 적으세요")
        if "at" in s["cargo"] and same:
            bad.append(f"{who}.cargo.at: {same[-1]} 에서 데려온 것을 이어서 데려갑니다. at 을 지우거나 다른 유닛으로 하세요")
    if s["hunt"] == "guard" and not ("guard" in s or "cargo" in s):
        bad.append(f"{who}.hunt: guard 나 cargo 가 있는 구역에서만 guard 를 고릅니다")
    for key, most in form.SECTION_TEXT.items():
        if len(s["text"].get(key, "")) > most:
            bad.append(f"{who}.text.{key}: {most}자를 넘습니다({len(s['text'][key])}자). 싸우면서 읽을 글이라 짧아야 합니다")
    return bad


def links(d) -> list[str]:
    bad, ids = [], [s["id"] for s in d["sections"]]
    for i, f in enumerate(d["options"]["forks"]):
        where = f"options.forks[{i}]"
        if f["section"] not in ids[1:]:
            bad.append(f"{where}.section: 둘째 구역부터의 id 를 적으세요. 앞 구역이 끝난 자리에서 고릅니다")
        elif not d["army"]:
            bad.append(f"{where}: 부대의 길을 고르는 것이라 army 가 있어야 합니다")
    if len({f["section"] for f in d["options"]["forks"]}) != len(d["options"]["forks"]):
        bad.append("options.forks: 한 구역에 갈림길은 하나입니다")
    return bad


def kinds() -> str:
    return "\n".join(f"{k}: {what}\n    끝나는 때: {end}\n    꼭 있어야 하는 칸: {', '.join(need) or '없음'}" for k, (what, end, need) in KINDS.items())


def units(stats) -> str:
    out = ["조건만 맞으면 표에 없는 유닛도 된다. 아래는 처음 떠올릴 만한 것이다."]
    out += [f"{r}: {', '.join(v)}" for r, v in GOOD.items()] + ["barrel: 가스통 " + ", ".join(TANKS) + " 이나 아무 건물", "find, kit: " + ", ".join(ITEMS) + " 이나 건물, 저 혼자 안 돌아다니는 유닛", "wall: 아무 건물. 3칸 너비(Terran Supply Depot, Terran Academy, Terran Armory)가 무난하다"]
    kind = {1: "폭발형(작은 적 50%, 중간 75%)", 2: "진동형(중간 적 50%, 큰 적 25%)", 3: "일반형"}
    out += ["", "유닛마다 (속도 픽셀/프레임, 사거리 타일, 때리는 간격 프레임. 셋은 맵에서 못 바꾼다)"]
    for n in sorted({x for v in GOOD.values() for x in v}):
        r, g = stats[n], gun_of(stats, n)
        fire = f"{kind.get(g['ground_dmg_type'], '')} 사거리 {g['ground_range'] / 32:.0f} 간격 {g['ground_cooldown']} 피해 {g['ground_damage']}" if hits_ground(stats, n) else "땅을 못 때림"
        out.append(f"    {n:38s} 크기 {size(stats, n):6s} 속도 {pace(stats, n):.1f}{' 날아다님' if r['flyer'] else ''} 하늘 {'침' if hits_air(stats, n) else '못 침'}  {fire}")
    out += ["", "어느 역할이든 표에 없는 유닛도 된다. 못 쓰는 것은 게임이 막는 것과 그 일을 못 하는 것뿐이다"]
    out += [f"    {n}: {unit_facts.limits(n)[0]}" for n in unit_facts.table() if unit_facts.limits(n) and stats[n]["id"] < 176]
    return "\n".join(out)
