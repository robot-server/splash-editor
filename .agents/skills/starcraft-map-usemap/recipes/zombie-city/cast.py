"""누가 무엇을 맡나. 역할마다 쓸 수 있는 유닛, 유닛끼리 겹치면 안 되는 것, 구역 종류마다 있어야 하는 칸."""
from __future__ import annotations

import math

import rules

SOUND_NAMES = ("Buzz", "Button", "PError", "PRescue", "TRescue", "ZRescue", "Transmission", "YouWin", "YouLose", "ZOvTra01", "PPwrDown")
FOOT = ("Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)", "Protoss Zealot", "Fenix (Zealot)",
        "Protoss Dragoon", "Fenix (Dragoon)", "Zerg Hydralisk", "Hunter Killer (Hydralisk)")
CARS = ("Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)", "Terran Goliath", "Alan Schezar (Goliath)", "Terran Vulture", "Jim Raynor (Vulture)",
        "Protoss Dragoon", "Fenix (Dragoon)")
ITEMS = ("Data Disc", "Khaydarin Crystal", "Psi Emitter", "Flag", "Uraj Crystal", "Khalis Crystal", "Young Chrysalis")
# 역할 → (처음 값, 쓸 수 있는 유닛, 하는 일)
ROLES = {
    "hero": ("Jim Raynor (Marine)", FOOT, "사람이 조종하는 군인"),
    "soldier": ("Terran Marine", (*FOOT, "Terran Ghost"), "부대의 병사. 좀비가 된 사람이 무는 대상이다. hero 와 달라야 한다"),
    "commander": ("Alan Schezar (Goliath)", tuple(dict.fromkeys((*CARS, *FOOT))), "부대를 이끄는 대장. 죽으면 진다"),
    "risen": ("Devouring One (Zergling)", ("Devouring One (Zergling)", "Fenix (Zealot)", "Protoss Zealot", "Zerg Zergling", "Torrasque (Ultralisk)", "Zerg Ultralisk"),
              "죽은 사람이 되는 좀비. 붙어서 때리는 유닛"),
    "vehicle": ("Terran Siege Tank (Tank Mode)", CARS, "올라타는 차. 작은 적을 밟는다"),
    "barrel": ("Terran Vespene Gas Tank Type 1", ("Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2", "Protoss Vespene Gas Orb Type 1",
               "Protoss Vespene Gas Orb Type 2", "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2"), "터지는 연료통"),
    "civilian": ("Terran Civilian", ("Terran Civilian", "Terran SCV", "Zerg Drone", "Protoss Probe"), "숨어 있는 시민"),
    "find": ("Data Disc", ITEMS, "seek 에서 찾는 물건"),
    "kit": ("Khaydarin Crystal", ITEMS, "구급상자"),
    "wall": ("Terran Supply Depot", ("Terran Supply Depot", "Terran Academy", "Terran Armory"), "길을 막는 바리케이드"),
}
FOES = ("Infested Kerrigan (Infested Terran)", "Infested Duran", "Zerg Zergling", "Devouring One (Zergling)", "Zerg Hydralisk", "Hunter Killer (Hydralisk)",
        "Zerg Ultralisk", "Torrasque (Ultralisk)", "Zerg Mutalisk", "Kukulza (Mutalisk)", "Zerg Guardian", "Kukulza (Guardian)", "Protoss Zealot",
        "Fenix (Zealot)", "Protoss Archon", "Protoss Dragoon", "Fenix (Dragoon)")
ARMY = (*FOOT, "Terran Ghost", "Terran Medic", "Terran Goliath", "Terran Siege Tank (Tank Mode)", "Terran Vulture")
GUARDS = ("Terran Science Facility", "Terran Comsat Station", "Terran Engineering Bay", "Terran Factory", "Terran Starport", "Terran Command Center",
          "Terran Refinery", "Terran Missile Turret", "Terran Covert Ops", "Terran Physics Lab", "Norad II (Crashed)", "Ion Cannon", "Protoss Robotics Facility")
RUINS = ("Terran Barracks", "Terran Factory", "Terran Refinery", "Terran Armory", "Terran Academy", "Terran Engineering Bay", "Terran Science Facility",
         "Terran Supply Depot", "Terran Missile Turret", "Terran Bunker", "Terran Physics Lab", "Terran Machine Shop", "Terran Covert Ops", "Terran Control Tower",
         "Terran Comsat Station", "Terran Command Center", "Terran Starport", "Infested Command Center")
NEVER = {"Zerg Broodling": "저절로 죽는다", "Infested Terran": "한 번 터지고 끝나 수를 잴 수 없다", "Zerg Lurker": "땅에 묻혀야 쏜다", "Protoss Dark Templar": "안 보여서 못 막는다",
         "Zerg Scourge": "땅의 사람을 못 때린다", "Zerg Defiler": "트리거로 나온 것은 마법을 안 쓴다", "Sarah Kerrigan (Ghost)": "클로킹으로 숨어 다닐 수 있다"}
# 실제로 달리는 속도(픽셀/프레임). units.dat 에 없는 걷는 유닛은 널리 알려진 값이다. 게임에서 재지는 않았다
SPEED = {"Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57, "Zerg Zergling": 5.49, "Devouring One (Zergling)": 5.49, "Zerg Hydralisk": 3.66,
         "Hunter Killer (Hydralisk)": 3.66, "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 5.12, "Protoss Dragoon": 5, "Fenix (Dragoon)": 5,
         "Terran Siege Tank (Tank Mode)": 4, "Edmund Duke (Tank Mode)": 4}
STIM = ("Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)")
KINDS = {
    "march": ("부대와 함께 떼를 뚫고 stop 까지 간다", "마지막 떼가 나온 뒤, 대장이 stop 에 있고 남은 적이 3마리 이하", ["waves 3개 이상"]),
    "seek": ("부대는 stop 에서 버티고, 사람이 흩어져 물건을 찾아온다", "need 만큼 찾음", ["finds", "need", "loop", "gate"]),
    "hold": ("화면 시계가 0 이 될 때까지 stop 을 지킨다. guard 가 있으면 그 건물도", "시계 0", ["seconds"]),
    "boss": ("den 에 있는 보스를 잡는다", "보스가 죽음", ["boss", "loop"]),
}
SIZES = {1: "small", 2: "medium", 3: "large", 0: "none"}         # none 은 독립형. 가스통 같은 물건이고 무엇으로 때려도 0.5 만 깎인다
# 피해 종류(1 폭발형, 2 진동형, 3 일반형)와 상대 크기의 배율
FACTOR = {1: {"small": .5, "medium": .75, "large": 1}, 2: {"small": 1, "medium": .5, "large": .25}, 3: dict.fromkeys(("small", "medium", "large"), 1),
          4: dict.fromkeys(("small", "medium", "large"), 1), 0: dict.fromkeys(("small", "medium", "large"), 1)}


def pace(stats, name) -> float:
    row = stats[name]
    return SPEED.get(name, row["speed"] / 256 if row["speed"] > 10 else 4)


def barrel_gun(stats, name) -> dict:
    """쏘는 몸. 골리앗과 탱크는 포탑이 쏜다."""
    row = stats[name]
    return stats["#"][row["subunit1"]] if row["ground_weapon"] >= 130 and row["subunit1"] != 228 else row


def bodies(stats, name) -> list[int]:
    row = stats[name]
    return [row["id"]] + ([row["subunit1"]] if row["subunit1"] != 228 else [])


def guns(stats, name) -> list[int]:
    row = barrel_gun(stats, name)
    return [g for g in dict.fromkeys((row["ground_weapon"], row["air_weapon"])) if g is not None and g < 130]


def size(stats, name) -> str:
    return SIZES[stats[name]["size"]]


def hit(d, stats, a, b) -> float:
    """a 가 b 를 한 번 때릴 때 깎는 체력. 방어를 뺀 뒤 피해 종류와 크기의 배율을 곱한다. 적어도 0.5 는 깎인다."""
    row = barrel_gun(stats, a)
    raw, armor = d["stats"][a].get("damage", row["ground_damage"]), d["stats"].get(b, {}).get("armor", stats[b]["armor"])
    times = min(2, max(1, row["ground_hits"]))            # 화염은 3번 나가지만 다 맞는지 확인하지 못해 2번으로 센다
    kind = size(stats, b)
    return max(.5, (raw - armor) * (0 if kind == "none" else FACTOR[row["ground_dmg_type"]][kind])) * times


def rate(stats, a) -> float:
    """실제 1초에 몇 번 때리나."""
    return 23.81 / max(1, barrel_gun(stats, a)["ground_cooldown"])


def reach(stats, a) -> int:
    return barrel_gun(stats, a)["ground_range"]


def techs(d) -> set[int]:
    """열어 둘 기술. 스팀팩은 군인이 원래 쓰는 것이라 연구된 채로 준다. 시즈 모드, 마인, 버로우는 이 놀이에 쓸모가 없어 닫는다."""
    mine = {d["units"]["hero"]}
    return ({0} if mine & set(STIM) else set()) | ({34} if "Terran Medic" in d["army"] else set())


def fighters(d) -> set[str]:
    out = {d["units"][r] for r in ("hero", "soldier", "commander", "risen", "vehicle", "barrel")} | set(d["foes"].values()) | set(d["army"])
    return out | {s["guard"]["unit"] for s in d["sections"] if "guard" in s}


def seen(d) -> set[str]:
    out = fighters(d) | {d["units"][r] for r in ("civilian", "find", "kit", "wall")} | {rules.MARKS["find"]}
    return out | ({rules.MARKS["fork"]} if "fork" in d.get("options", {}) else set())


def _dist(a, b):
    return math.dist(a[:2], b[:2])


def judge(d, stats) -> list[str]:
    bad, u = [], d["units"]
    if set(u) != set(ROLES):
        return [f"units: 역할은 {', '.join(ROLES)} 입니다. 빠진 것 {sorted(set(ROLES) - set(u)) or '없음'}, 모르는 것 {sorted(set(u) - set(ROLES)) or '없음'}"]
    for role, name in u.items():
        if name not in ROLES[role][1]:
            bad.append(f"units.{role}: {name} 을 쓸 수 없습니다. {ROLES[role][2]}. 고를 것: {', '.join(ROLES[role][1])}")
    for f, name in d["foes"].items():
        if name not in FOES:
            bad.append(f"foes.{f}: {name} 을 쓸 수 없습니다({NEVER.get(name, '표에 없는 유닛')}). 고를 것은 --units")
    for name in d["army"]:
        if name not in ARMY:
            bad.append(f"army.{name}: 부대에 쓸 수 없는 유닛입니다. 고를 것: {', '.join(ARMY)}")
    if len(d["foes"]) < 3:
        bad.append("foes: 3종 이상으로 하세요. 한 가지 떼만 나오면 구역마다 하는 일이 같아집니다")
    if d["army"].get(u["soldier"], 0) < 4:
        bad.append(f"army: {u['soldier']}(soldier) 이 4기 이상 있어야 합니다. 부대가 앞줄을 서고, 좀비가 된 사람이 물어 돌아올 상대입니다")
    if sum(d["army"].values()) > 30:
        bad.append(f"army: {sum(d['army'].values())}기입니다. 30기까지입니다. 부대가 크면 사람이 할 일이 없습니다")
    # 이름과 능력치는 종류마다 하나라 하는 일이 다르면 유닛도 달라야 한다
    used: dict[str, str] = {}
    jobs = [(f"units.{r}", n) for r, n in u.items()] + [(f"foes.{f}", n) for f, n in d["foes"].items()] + [(f"army.{n}", n) for n in d["army"] if n != u["soldier"]]
    jobs += list(dict.fromkeys(("guard", s["guard"]["unit"]) for s in d["sections"] if "guard" in s))
    for where, name in jobs:
        if name in used:
            bad.append(f"{where}: {name} 은 {used[name]} 에서도 씁니다. 능력치와 이름은 유닛 종류마다 하나뿐이니 다른 유닛으로 바꾸세요")
        used.setdefault(name, where)
    ruins = d["land"].get("ruins", {"units": []})["units"]
    bad += [f"land.ruins.units: {n} 은 쓸 수 없습니다. 고를 것: {', '.join(RUINS)}" for n in ruins if n not in RUINS]
    bad += [f"land.ruins.units: {n} 은 {used[n]} 에서도 씁니다. 폐건물이 {d['names'].get(n, n)} 으로 보입니다" for n in ruins if n in used and used[n] != "units.wall"]
    known = set(d["foes"])
    bad += [f"small: {f} 은 foes 에 없습니다" for f in d["small"] if f not in known]
    if bad:
        return bad
    for f in d["small"]:
        if d["stats"].get(d["foes"][f], {}).get("hp", 0) > 260:
            bad.append(f"small.{f}: 체력이 260 을 넘는 적은 작은 적이 아닙니다. 차에 밟혀 바로 죽습니다")
    for name in sorted(fighters(d)):
        if name not in d["stats"]:
            bad.append(f"stats.{name}: 빠졌습니다. 맵에 나와 싸우는 유닛입니다")
        elif guns(stats, name) and "damage" not in d["stats"][name]:
            bad.append(f"stats.{name}.damage: 빠졌습니다. 원래 피해는 {barrel_gun(stats, name)['ground_damage']} 입니다")
    bad += [f"stats.{n}: 맵에 안 나오는 유닛입니다. 지우거나 이름을 확인하세요" for n in d["stats"] if n not in fighters(d)]
    bad += [f"names.{n}: 빠졌습니다. 맵에 나오는 유닛입니다" for n in sorted(seen(d)) if n not in d["names"]]
    bad += [f"names.{n}: 맵에 안 나오는 유닛입니다. 지우거나 이름을 확인하세요" for n in d["names"] if n not in seen(d)]
    owner: dict[int, str] = {}
    for name in sorted(fighters(d) & set(d["stats"])):
        for g in guns(stats, name):
            other = owner.setdefault(g, name)
            if d["stats"][other].get("damage") != d["stats"][name].get("damage"):
                bad.append(f"stats.{name}.damage: {other} 과 무기가 같습니다. 피해를 같게 적거나 유닛을 바꾸세요")
    sounds = d.get("sounds", {})
    bad += [f"sounds.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(rules.SOUNDS)}" for k in sounds if k not in rules.SOUNDS]
    bad += [f"sounds.{k}: {v} 는 스타에 없습니다. 고를 것: {', '.join(SOUND_NAMES)}" for k, v in sounds.items() if v not in SOUND_NAMES]
    for s in d["sections"]:
        bad += section(d, s)
    fork = d.get("options", {}).get("fork")
    if fork:
        ids = {s["id"]: s for s in d["sections"]}
        s = ids.get(fork["section"])
        if s is None or s is d["sections"][0]:
            bad.append("options.fork.section: 둘째 구역부터의 id 를 적으세요. 앞 구역이 끝난 자리에서 고릅니다")
        elif set(fork["ways"]) != {"a", "b"}:
            bad.append("options.fork.ways: 길 이름은 a 와 b 입니다")
        elif sorted(w[:4] for w in s["waves"] if w[4:] == ["a"]) == sorted(w[:4] for w in s["waves"] if w[4:] == ["b"]) or not all(w["waves"] for w in fork["ways"].values()):
            bad.append("options.fork.ways: 길마다 다른 떼(waves)가 있어야 합니다. 같으면 고를 까닭이 없습니다")
        elif not any(w.get("gift") for w in fork["ways"].values()):
            bad.append("options.fork.ways: 한쪽 길에는 gift(합류하는 병사)를 두세요. 힘든 길을 고를 까닭이 됩니다")
        elif any(not 0 <= w.get("gift", 0) <= 8 for w in fork["ways"].values()):
            bad.append("options.fork.ways.gift: 0~8 입니다")
    bad += [f"sections[{s['id']}].waves: 떼는 [몇 초, 적 이름, [바탕, 사람마다], 나오는 곳] 넷만 적습니다" for s in d["sections"]
            if any(len(w) == 5 for w in s["waves"]) and not (fork and fork["section"] == s["id"])]
    return bad


def section(d, s) -> list[str]:
    who, kind, bad = f"sections[{s['id']}]", s["kind"], []
    if kind not in KINDS:
        return [f"{who}.kind: {kind}. 고를 것: {', '.join(KINDS)}"]
    for key in {"seek": ("finds", "need", "loop", "gate"), "hold": ("seconds",), "boss": ("boss", "loop"), "march": ()}[kind]:
        if key not in s:
            bad.append(f"{who}.{key}: {kind} 에 꼭 있어야 합니다. {KINDS[kind][0]}")
    for key, only in (("finds", "seek"), ("need", "seek"), ("seconds", "hold"), ("guard", "hold"), ("boss", "boss")):
        if key in s and kind != only:
            bad.append(f"{who}.{key}: {only} 에서만 씁니다")
    if "loop" in s and kind in ("march", "hold"):
        bad.append(f"{who}.loop: seek 와 boss 에서만 씁니다")
    if bad:
        return bad
    names, foes = set(s["nests"]), d["foes"]
    if not 1 <= len(names) <= 5:
        bad.append(f"{who}.nests: 1~5곳입니다")
    for w in s["waves"]:
        if w[1] not in foes:
            bad.append(f"{who}.waves: {w[1]} 은 foes 에 없습니다")
        if w[3] not in names:
            bad.append(f"{who}.waves: 나오는 곳 {w[3]} 이 nests 에 없습니다")
        if w[2][0] + w[2][1] < 1 or w[2][0] + w[2][1] * 5 > 90:
            bad.append(f"{who}.waves: {w} 의 수는 다섯이서 1~90마리여야 합니다")
        end = s.get("loop") if kind in ("seek", "boss") else s.get("seconds")
        if end and w[0] >= end:
            bad.append(f"{who}.waves: {w[0]}초의 떼가 {'loop' if 'loop' in s else 'seconds'} {end} 보다 늦어 안 나옵니다")
    times = [(rules.ticks(w[0]), w[3], w[1], w[4:]) for w in s["waves"]]
    if len({(t, tuple(k)) for t, _n, _f, k in times}) < 2:
        bad.append(f"{who}.waves: 떼가 한 번뿐입니다. 때를 나눠 두 번 이상 나오게 하세요")
    bad += [f"{who}.sleepers: {f} 은 foes 에 없습니다" for f, _n, _p in s.get("sleepers", []) if f not in foes]
    for name, p in s["nests"].items():
        if _dist(p, s["stop"]) < 9:
            bad.append(f"{who}.nests.{name}: 부대가 서는 stop 에서 {_dist(p, s['stop']):.0f}타일입니다. 9타일 넘게 떼세요. 눈앞에서 나타납니다")
    if "muster" in s and s["muster"][0] + s["muster"][1] * d["players"] > 24:
        bad.append(f"{who}.muster: 모두 있을 때 24명까지입니다. 부대가 너무 크면 사람이 할 일이 없습니다")
    if kind == "march" and len(s["waves"]) < 3:
        bad.append(f"{who}.waves: march 는 떼를 3번 이상 적으세요")
    if kind == "seek":
        if not 2 <= s["need"][0] <= s["need"][1] <= len(s["finds"]) <= 6:
            bad.append(f"{who}.need: 2 이상이고 [혼자, 여럿] 차례로 커지며 finds 의 수({len(s['finds'])}, 6까지)를 넘지 않아야 합니다")
        far = [p for p in s["finds"] if _dist(p, s["stop"]) < 12]
        if far:
            bad.append(f"{who}.finds: {far[0]} 이 부대에서 12타일도 안 됩니다. 부대 곁을 떠날지 고민하지 않게 됩니다")
        if min((_dist(a, b) for i, a in enumerate(s["finds"]) for b in s["finds"][:i]), default=99) < 8:
            bad.append(f"{who}.finds: 물건끼리 8타일 넘게 떼세요. 한 번에 다 줍습니다")
    if kind == "hold":
        if not 60 <= s["seconds"] <= 300 or s["seconds"] % 30:
            bad.append(f"{who}.seconds: 60~300, 30 단위입니다. 1:30 처럼 시계에 떨어지는 값이 읽기 쉽습니다")
        if "guard" in s and s["guard"]["unit"] not in GUARDS:
            bad.append(f"{who}.guard.unit: 고를 것: {', '.join(GUARDS)}")
        if "guard" in s and not 3 <= _dist(s["guard"]["at"], s["stop"]) <= 9:
            bad.append(f"{who}.guard.at: stop 에서 3~9타일이어야 부대가 함께 지킵니다")
    if kind == "boss":
        f = s["boss"]["foe"]
        if f not in foes or f in d["small"]:
            bad.append(f"{who}.boss.foe: foes 에 있고 small 이 아닌 적이어야 합니다")
        elif any(w[1] == f for q in d["sections"] for w in q["waves"]) or any(x[0] == f for q in d["sections"] for x in q.get("sleepers", [])):
            bad.append(f"{who}.boss.foe: {f} 가 떼로도 나옵니다. 보스는 따로 쓰는 유닛이어야 합니다")
    for key, most, title in form_limits():
        if len(s["text"][key]) > most:
            bad.append(f"{who}.text.{key}: {most}자를 넘습니다({len(s['text'][key])}자). 싸우면서 읽을 글이라 짧아야 합니다")
    return bad


def form_limits():
    import form
    return [(k, n, k) for k, n in form.SECTION_TEXT.items()]


def kinds() -> str:
    return "\n".join(f"{k}: {what}\n    끝나는 때: {end}\n    꼭 있어야 하는 칸: {', '.join(need)}" for k, (what, end, need) in KINDS.items())


def units(stats) -> str:
    out = []
    for role, (first, names, what) in ROLES.items():
        out.append(f"{role}: {what}\n    처음 값 {first}\n    고를 것 {', '.join(names)}")
    kinds_ = {1: "폭발형(작은 적 50%, 중간 75%)", 2: "진동형(중간 적 50%, 큰 적 25%)", 3: "일반형"}
    out.append("아군으로 쓰는 유닛")
    for n in dict.fromkeys((*FOOT, *CARS, *ARMY)):
        r, g = stats[n], barrel_gun(stats, n)
        if guns(stats, n):
            out.append(f"    {n:32s} 크기 {size(stats, n):6s} {kinds_.get(g['ground_dmg_type'], '')} 사거리 {g['ground_range'] / 32:.0f} 간격 {g['ground_cooldown']} 하늘 {'침' if g['air_weapon'] < 130 else '못 침'}")
    out += [f"army: 대장을 따라가는 부대\n    고를 것 {', '.join(ARMY)}", f"guard: hold 에서 지킬 건물\n    고를 것 {', '.join(GUARDS)}",
            f"ruins: 폐건물\n    고를 것 {', '.join(RUINS)}", "foes: 적 (속도 픽셀/프레임, 사거리 타일, 때리는 간격 프레임은 맵에서 못 바꾼다)"]
    for n in FOES:
        r, g = stats[n], barrel_gun(stats, n)
        out.append(f"    {n:38s} 크기 {size(stats, n):6s} 속도 {pace(stats, n):.1f} 사거리 {g['ground_range'] / 32:.0f} 간격 {g['ground_cooldown']}"
                   f"{' 공중' if r['flyer'] else ''} 원래 체력 {r['hp']} 피해 {g['ground_damage']}x{max(1, g['ground_hits'])}")
    out += ["못 쓰는 것"] + [f"    {k}: {v}" for k, v in NEVER.items()]
    return "\n".join(out)
