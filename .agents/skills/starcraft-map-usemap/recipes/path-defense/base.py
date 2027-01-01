"""기지를 지어 병력을 뽑는 조각: 무엇을 지으면 무엇이 나오나, 본건물과 자원의 자리, 모의 속 살림.

설계에 build 가 있을 때만 쓴다. 적과 길, 이기고 지는 법은 다른 맵과 똑같다.
"""
import functools

from common import FPS, SPELLS, unit_facts

WORKER = {"terran": "Terran SCV", "zerg": "Zerg Drone", "protoss": "Protoss Probe"}
HALL = {"terran": "Terran Command Center", "zerg": "Zerg Hatchery", "protoss": "Protoss Nexus"}
SUPPLY = {"terran": "Terran Supply Depot", "zerg": "Zerg Overlord", "protoss": "Protoss Pylon"}
GAS = {"terran": "Terran Refinery", "zerg": "Zerg Extractor", "protoss": "Protoss Assimilator"}
# 뽑는 유닛: (종족, 뽑는 곳과 있어야 하는 건물, 땅 사거리, 하늘 사거리(업그레이드가 된 값), 더). base 는 바뀌기 전의 유닛, chase 는 길 위에서 적을 쫓으며 때리는 길이(어림)
ARMS = {
    "Terran Marine": ("terran", ["Terran Barracks"], 5, 5, {}), "Terran Firebat": ("terran", ["Terran Barracks", "Terran Academy"], 1, 0, {"chase": 5}),
    "Terran Ghost": ("terran", ["Terran Barracks", "Terran Academy", "Terran Covert Ops"], 7, 7, {}), "Terran Vulture": ("terran", ["Terran Factory"], 5, 0, {}),
    "Terran Goliath": ("terran", ["Terran Factory", "Terran Armory"], 6, 8, {}), "Terran Siege Tank (Tank Mode)": ("terran", ["Terran Factory", "Terran Machine Shop"], 7, 0, {}),
    "Terran Wraith": ("terran", ["Terran Starport"], 5, 5, {}), "Terran Valkyrie": ("terran", ["Terran Starport", "Terran Control Tower", "Terran Armory"], 0, 6, {}),
    "Terran Battlecruiser": ("terran", ["Terran Starport", "Terran Control Tower", "Terran Physics Lab"], 6, 6, {}),
    "Zerg Zergling": ("zerg", ["Zerg Spawning Pool"], 1, 0, {"chase": 12, "twin": 2}), "Zerg Hydralisk": ("zerg", ["Zerg Hydralisk Den"], 5, 5, {}),
    "Zerg Lurker": ("zerg", ["Zerg Hydralisk Den"], 6, 0, {"base": "Zerg Hydralisk"}), "Zerg Mutalisk": ("zerg", ["Zerg Spire"], 3, 3, {"chase": 12}),
    "Zerg Guardian": ("zerg", ["Zerg Greater Spire"], 8, 0, {"base": "Zerg Mutalisk"}), "Zerg Devourer": ("zerg", ["Zerg Greater Spire"], 0, 6, {"base": "Zerg Mutalisk"}),
    "Zerg Ultralisk": ("zerg", ["Zerg Ultralisk Cavern"], 1, 0, {"chase": 12}),
    "Protoss Zealot": ("protoss", ["Protoss Gateway"], 1, 0, {"chase": 10}), "Protoss Dragoon": ("protoss", ["Protoss Gateway", "Protoss Cybernetics Core"], 6, 6, {}),
    "Protoss Dark Templar": ("protoss", ["Protoss Gateway", "Protoss Templar Archives"], 1, 0, {"chase": 9}),
    "Protoss Reaver": ("protoss", ["Protoss Robotics Facility", "Protoss Robotics Support Bay"], 8, 0, {}), "Protoss Scout": ("protoss", ["Protoss Stargate"], 4, 4, {}),
    "Protoss Corsair": ("protoss", ["Protoss Stargate"], 0, 5, {}), "Protoss Carrier": ("protoss", ["Protoss Stargate", "Protoss Fleet Beacon"], 8, 8, {}),
    "Protoss Arbiter": ("protoss", ["Protoss Stargate", "Protoss Arbiter Tribunal"], 5, 5, {}), "Zerg Scourge": ("zerg", ["Zerg Spire"], 0, 1, {"twin": 2}),
    "Protoss Archon": ("protoss", ["Protoss Gateway", "Protoss Templar Archives"], 2, 2, {"base": "Protoss High Templar", "pair": 2}),
}
AFTER = {
    "Terran Refinery": [], "Terran Supply Depot": [], "Terran Barracks": [], "Terran Engineering Bay": [], "Terran Academy": ["Terran Barracks"], "Terran Factory": ["Terran Barracks"],
    "Terran Machine Shop": ["Terran Factory"], "Terran Armory": ["Terran Factory"], "Terran Starport": ["Terran Factory"], "Terran Control Tower": ["Terran Starport"],
    "Terran Science Facility": ["Terran Starport"], "Terran Physics Lab": ["Terran Science Facility"], "Terran Covert Ops": ["Terran Science Facility"],
    "Zerg Extractor": [], "Zerg Spawning Pool": [], "Zerg Evolution Chamber": [], "Zerg Hydralisk Den": ["Zerg Spawning Pool"], "Zerg Lair": ["Zerg Spawning Pool"], "Zerg Spire": ["Zerg Lair"],
    "Zerg Queen's Nest": ["Zerg Lair"], "Zerg Hive": ["Zerg Queen's Nest"], "Zerg Greater Spire": ["Zerg Spire", "Zerg Hive"], "Zerg Ultralisk Cavern": ["Zerg Hive"],
    "Terran Bunker": ["Terran Barracks"], "Terran Missile Turret": ["Terran Engineering Bay"], "Zerg Defiler Mound": ["Zerg Hive"],
    "Zerg Creep Colony": ["Zerg Spawning Pool"], "Zerg Sunken Colony": ["Zerg Creep Colony"], "Zerg Spore Colony": ["Zerg Creep Colony", "Zerg Evolution Chamber"],
    "Protoss Photon Cannon": ["Protoss Forge"], "Protoss Shield Battery": ["Protoss Gateway"],
    "Protoss Assimilator": [], "Protoss Pylon": [], "Protoss Gateway": ["Protoss Pylon"], "Protoss Forge": ["Protoss Pylon"], "Protoss Cybernetics Core": ["Protoss Gateway"],
    "Protoss Citadel of Adun": ["Protoss Cybernetics Core"], "Protoss Templar Archives": ["Protoss Citadel of Adun"], "Protoss Robotics Facility": ["Protoss Cybernetics Core"],
    "Protoss Robotics Support Bay": ["Protoss Robotics Facility"], "Protoss Stargate": ["Protoss Cybernetics Core"], "Protoss Fleet Beacon": ["Protoss Stargate"],
    "Protoss Arbiter Tribunal": ["Protoss Stargate", "Protoss Templar Archives"], "Protoss Observatory": ["Protoss Robotics Facility"],
    "Terran Comsat Station": ["Terran Academy"], "Terran Nuclear Silo": ["Terran Covert Ops"], "Zerg Nydus Canal": ["Zerg Hive"],
}
# 처음부터 돼 있는 사거리·속도 업그레이드와 기술. 버튼이 남지 않는다
READY = {"Zerg Zergling": [27, 28], "Terran Marine": [16], "Terran Vulture": [17], "Terran Goliath": [54], "Zerg Hydralisk": [29, 30], "Zerg Ultralisk": [53], "Protoss Zealot": [34], "Protoss Dragoon": [33]}
TECHS = {"Zerg Lurker": [32, 11]}
# 직접 쓰는 기술: (종족, 연구하는 건물). 건물이 None 이면 게임에서 연구 없이 처음부터 쓴다
STUDY = {"Stim Packs": ("terran", "Terran Academy"), "Lockdown": ("terran", "Terran Covert Ops"), "EMP Shockwave": ("terran", "Terran Science Facility"), "Spider Mines": ("terran", "Terran Machine Shop"),
         "Tank Siege Mode": ("terran", "Terran Machine Shop"), "Irradiate": ("terran", "Terran Science Facility"), "Yamato Gun": ("terran", "Terran Physics Lab"),
         "Plague": ("zerg", "Zerg Defiler Mound"), "Ensnare": ("zerg", "Zerg Queen's Nest"), "Psionic Storm": ("protoss", "Protoss Templar Archives"),
         "Cloaking Field": ("terran", "Terran Control Tower"), "Personnel Cloaking": ("terran", "Terran Covert Ops"), "Restoration": ("terran", "Terran Academy"), "Optical Flare": ("terran", "Terran Academy"),
         "Burrowing": ("zerg", "Zerg Hatchery"), "Spawn Broodlings": ("zerg", "Zerg Queen's Nest"), "Consume": ("zerg", "Zerg Defiler Mound"),
         "Hallucination": ("protoss", "Protoss Templar Archives"), "Mind Control": ("protoss", "Protoss Templar Archives"), "Maelstrom": ("protoss", "Protoss Templar Archives"),
         "Recall": ("protoss", "Protoss Arbiter Tribunal"), "Stasis Field": ("protoss", "Protoss Arbiter Tribunal"), "Disruption Web": ("protoss", "Protoss Fleet Beacon"),
         "Scanner Sweep": ("terran", None), "Defensive Matrix": ("terran", None), "Healing": ("terran", None), "Dark Swarm": ("zerg", None), "Parasite": ("zerg", None), "Feedback": ("protoss", None)}
# 짓거나 뽑을 수 있지만 모의가 못 재는 것: (종족, 있어야 하는 건물). 벙커와 포탑은 그 자체가 건물이다. 아콘은 하이 템플러 둘을 합친다
EXTRA = {"Terran Medic": ("terran", ["Terran Barracks", "Terran Academy"]), "Terran Bunker": ("terran", ["Terran Bunker"]), "Terran Science Vessel": ("terran", ["Terran Starport", "Terran Control Tower", "Terran Science Facility"]),
         "Protoss High Templar": ("protoss", ["Protoss Gateway", "Protoss Templar Archives"]), "Zerg Defiler": ("zerg", ["Zerg Defiler Mound"]), "Zerg Queen": ("zerg", ["Zerg Queen's Nest"]),
         "Protoss Archon": ("protoss", ["Protoss Templar Archives"]), "Protoss Dark Archon": ("protoss", ["Protoss Templar Archives"]),
         "Terran Dropship": ("terran", ["Terran Starport", "Terran Control Tower"]), "Protoss Shuttle": ("protoss", ["Protoss Robotics Facility"]), "Protoss Observer": ("protoss", ["Protoss Robotics Facility", "Protoss Observatory"]),
         **{n: (n.split()[0].lower(), [n]) for n in ("Terran Missile Turret", "Zerg Creep Colony", "Zerg Sunken Colony", "Zerg Spore Colony", "Protoss Photon Cannon", "Protoss Shield Battery")}}
# 본건물 가운데에서 잰 미네랄(2x1)과 가스(4x2)의 자리 (옆, 뒤)
ROWS = [(s, 6.5) for s in (-1, 1, -3, 3, -5, 5)] + [(s * 7, b + .5) for b in (4, 3) for s in (1, -1)] + [(-7, 6.5), (7, 6.5)] + [(s * 7, b + .5) for b in (2, 1) for s in (1, -1)]
WELLS = [(9, -3), (-9, -3)]


# 다른 유닛이 바뀌거나 합쳐져야 나오는 것. 바탕이 되는 유닛도 뽑을 수 있어야 한다
FROM = {**{n: a[4]["base"] for n, a in ARMS.items() if "base" in a[4]}, "Protoss Dark Archon": "Protoss Dark Templar"}


def made(unit):
    """뽑거나 짓는 길 (종족, 있어야 하는 건물). 게임에 만드는 버튼이 없으면 None."""
    if unit in EXTRA or unit in ARMS:
        return (EXTRA.get(unit) or ARMS[unit])[:2]
    return (unit.split()[0].lower(), [unit]) if unit in AFTER else None


def arm(unit):
    """ARMS 의 줄. 무기가 없어 거기 없는 유닛은 사거리 0 으로 채운다."""
    return ARMS.get(unit) or (*(made(unit) or (None, [])), 0, 0, {})


def barred(plan, unit):
    """건물에서 못 뽑는 까닭. 뽑을 수 있으면 None."""
    if unit in WORKER.values() or unit in SUPPLY.values() or unit in HALL.values():
        return f"{unit} 은 기지를 지으면 저절로 열립니다. 여기서 빼세요"
    if made(unit) is None:
        return f"{unit} 은 게임에 뽑거나 짓는 버튼이 없습니다(영웅과 특별한 유닛이 그렇습니다). 비콘(pads), 라운드 상(waves[].give), income 으로 나눠 주거나, 뽑을 수 있는 유닛으로 바꾸세요"
    if made(unit)[0] not in plan.races:
        return f"{unit} 을 뽑을 종족({made(unit)[0]})이 build.race 에 없습니다"
    if unit in FROM and FROM[unit] not in {plan.units[k]["unit"] for k in plan.build["arms"]} | set(plan.build["extra"]):
        return f"{unit} 은 {FROM[unit]} 에서 바뀝니다. 그것도 build.arms 나 build.extra 에 적으세요"
    return None


def spend(plan, role):
    """한 기를 얻는 데 드는 (미네랄, 가스). 둘을 합쳐 나오는 것은 합칠 둘의 값이다."""
    a, unit = plan.build["arms"][role], plan.units[role]["unit"]
    n = ARMS.get(unit, (0,) * 4 + ({},))[4].get("pair")
    if n:
        b = next((plan.build["arms"][k] for k in plan.build["arms"] if plan.units[k]["unit"] == FROM[unit]), None) or plan.build["extra"][FROM[unit]]
        return b["ore"] * n, b.get("gas", 0) * n
    return a["ore"], a.get("gas", 0)


@functools.lru_cache(4000)
def _closure(names):
    """이 건물들을 지으려면 있어야 하는 것까지 모두."""
    out, todo = set(), list(names)
    while todo:
        n = todo.pop()
        if n in AFTER and n not in out:
            out.add(n)
            todo += AFTER[n]
    return out


def closure(names):
    return _closure(tuple(sorted(names)))


def arms(plan, race=None):
    """이 종족이 뽑는 역할들."""
    return [k for k in plan.build["arms"] if race is None or arm(plan.units[k]["unit"])[0] == race]


def buildings(plan, race):
    """짓게 열어 줄 건물."""
    need = [b for k in arms(plan, race) for b in arm(plan.units[k]["unit"])[1]] + [GAS[race]] * (gas(plan) > 0) + ([SUPPLY[race]] if race != "zerg" else [])
    need += [b for n in plan.build["techs"] if STUDY[n][0] == race for b in [STUDY[n][1]] if b] + [b for n in plan.build["extra"] if made(n)[0] == race for b in made(n)[1]]
    for house, x in plan.lines.items():
        if house.lower().startswith(race):
            need += [house] + ([x["needs"]] if x["levels"] > 1 else [])
    return closure(need) | ({"Zerg Hatchery"} if race == "zerg" else set())


def gas(plan):
    return plan.build["mines"].get("gas", 1) if plan.build["mines"] else 0


def price(plan, unit):
    """건물과 일꾼의 값 (미네랄, 가스)."""
    s, k = plan.stats[unit], 1 if unit in WORKER.values() else plan.build["price"]
    return round(s["minerals"] * k), round(s["gas"] * k)


def opened(plan):
    """사람이 만들 수 있는 것과 능력치: {유닛: (미네랄, 가스, 초)}."""
    out, b = {}, plan.build
    for race in plan.races:
        for n in [WORKER[race]] * bool(b["mines"]) + [SUPPLY[race]] + sorted(buildings(plan, race)):
            out[n] = (*price(plan, n), b["train"] if n in (WORKER[race], "Zerg Overlord") else b["seconds"])
        if not b["mines"]:
            out[WORKER[race]] = (*price(plan, WORKER[race]), b["train"])
    for k, a in b["arms"].items():
        out[plan.units[k]["unit"]] = (round(a["ore"]), round(a.get("gas", 0)), b["train"])
    for n, a in b["extra"].items():
        out[n] = (round(a["ore"]), round(a.get("gas", 0)), b["seconds"] if plan.stats[n]["id"] >= 106 else b["train"])
    if "Terran Nuclear Silo" in b["extra"]:
        out["Nuclear Missile"] = (*price(plan, "Nuclear Missile"), b["train"])
    return out


def spot(base, side, back):
    (x, y), (fx, fy) = base["at"], base["back"]
    return x + side * abs(fy) + back * fx, y + side * abs(fx) + back * fy


def mines(plan, p):
    """p 번 사람의 미네랄과 가스 자리들(타일 가운데). 캐지 않으면 비어 있다."""
    m, base = plan.build["mines"], plan.build["bases"][p - 1]
    if not m:
        return [], []
    place = (lambda q: plan.place(p, *q)) if plan.each else (lambda q: q)
    out, used, (bx, by) = [], set(), base["at"]
    for side, back in ROWS:
        if base["back"][1] == 0:                       # 줄이 세로로 서면 미네랄은 여전히 가로 2칸이라 간격을 좁힌다
            side, back = side / 2, back + 1
        x, y = spot(base, side, back)
        left, top = round(x - 1), round(y - .5)
        cells = {(left, top), (left + 1, top)}
        if not cells & used and all(not (bx - 5 <= cx < bx + 5 and by - 4.5 <= cy < by + 4.5) for cx, cy in cells):
            used |= cells
            out.append(place((left + 1, top + .5)))
        if len(out) >= m.get("patches", 8):
            break
    wells = [place((round(x - 2) + 2, round(y - 1) + 1)) for x, y in (spot(base, *w) for w in WELLS[:gas(plan)])]
    return out, wells


def layout(plan):
    """본건물, 일꾼 넷, 자원: [(유닛, 자리, 주인, 자원)]."""
    out = []
    for p in plan.humans:
        race, at = plan.race[p - 1], plan.place(p, *plan.build["bases"][p - 1]["at"])
        if race != "pick":                                 # 대기실에서 고르는 자리에는 게임이 본건물과 일꾼을 놓는다. 다른 것을 놓으면 안 나온다
            out.append((HALL[race], at, p, 0))
            side = -1 if plan.build["bases"][p - 1]["back"][1] > 0 else 1
            out += [(WORKER[race], (at[0] - 1.8 + 1.2 * i, at[1] + side * 3), p, 0) for i in range(4)]
        if race == "zerg":
            out.append(("Zerg Overlord", (at[0] + 3, at[1] - 3), p, 0))
        ore, wells = mines(plan, p)
        out += [(f"Mineral Field (Type {1 + i % 3})", q, 12, plan.build["mines"].get("ore", 50000)) for i, q in enumerate(ore)] + [("Vespene Geyser", q, 12, 50000) for q in wells]
    return out


def check(plan):
    bad, look, b = [], [], plan.build
    if any(r not in HALL for r in plan.race if r != "pick"):
        return ["build.race: terran, zerg, protoss, pick 가운데 고르세요"], look
    if len(b["bases"]) != plan.people or len(plan.race) != plan.people:
        bad.append(f"build.bases: 사람 수({plan.people})만큼 적으세요. race 를 목록으로 적으면 그것도 사람 수만큼입니다")
    for i, x in enumerate(b["bases"]):
        if set(x) != {"at", "back"} or sorted(map(abs, x["back"])) != [0, 1]:
            bad.append(f"build.bases[{i}]: {{\"at\": [x, y], \"back\": [0, 1]}} 꼴입니다. back 은 자원이 놓일 쪽(위 [0, -1], 아래 [0, 1], 왼쪽 [-1, 0], 오른쪽 [1, 0])")
    for k in b["arms"]:
        unit = plan.units[k]["unit"]
        if barred(plan, unit):
            bad.append(f"build.arms.{k}: {barred(plan, unit)}")
        elif "ore" not in b["arms"][k]:
            bad.append(f"build.arms.{k}.ore: 값을 적으세요")
        elif unit in b["extra"]:
            bad.append(f"build.extra.{unit}: build.arms.{k} 와 같은 유닛입니다. 한쪽만 적으세요")
    for n, x in b["techs"].items():
        if n not in STUDY:
            bad.append(f"build.techs: {n} 은 여기서 못 씁니다. 쓸 수 있는 것: {', '.join(STUDY)}")
        elif STUDY[n][0] not in plan.races:
            bad.append(f"build.techs: {n} 을 연구할 종족({STUDY[n][0]})이 없습니다")
        elif not isinstance(x, dict) or set(x) - {"ore", "gas", "mana", "seconds"} or STUDY[n][1] and "ore" not in x:
            bad.append(f"build.techs.{n}: {{\"ore\": 수, \"gas\": 수, \"mana\": 수}} 꼴입니다")
        elif x.get("seconds", 0) > 1 and "slow" not in plan.d["bend"]:
            bad.append(f"build.techs.{n}.seconds: 연구는 누르면 바로 끝나게 합니다. 일부러 오래 걸리게 하려면 bend.slow 에 까닭을 적으세요")
        elif not ({u["unit"] for u in plan.units.values()} | set(b["extra"])) & set(SPELLS[n][4]):
            bad.append(f"build.techs: {n} 을 쓸 유닛이 없습니다. build.arms 나 build.extra 에 {', '.join(SPELLS[n][4])} 가운데 하나를 넣으세요")
    for n, x in b["extra"].items():
        if n not in plan.stats:
            bad.append(f"build.extra: 모르는 유닛 이름 {n!r}")
        elif barred(plan, n):
            bad.append(f"build.extra: {barred(plan, n)}")
        elif not isinstance(x, dict) or "ore" not in x or set(x) - {"ore", "gas", "damage"}:
            bad.append(f"build.extra.{n}: {{\"ore\": 수, \"gas\": 수, \"damage\": 한 발의 피해}} 꼴입니다")
    if bad:
        return bad, look
    for race in plan.races:
        own = [k for k in arms(plan, race) if k in plan.fighters]
        if not own:
            bad.append(f"build.arms: {race} 가 뽑을 유닛이 없습니다")
        if plan.sky and not any(arm(plan.units[k]["unit"])[3] for k in own):
            bad.append(f"build.arms: {race} 에게 나는 적을 칠 유닛이 없습니다")
        if race != "zerg" and not b["mines"] and gas(plan) == 0 and any(x.get("gas") for x in b["arms"].values()):
            bad.append("build.arms: 가스를 캘 수 없는데 가스가 듭니다. gas 를 0 으로 하세요")
        made = {u for u in opened(plan)}
        clash = made & {f["unit"] for f in plan.foes.values()}
        if clash:
            bad.append(f"foes: {', '.join(clash)} 은 사람이 뽑는 유닛입니다. 능력치와 이름이 종류마다 하나라 다른 유닛을 쓰세요")
    if not b["mines"] and not any("ore" in x["give"] for k in ("kills", "seconds") for x in plan.d["income"][k]) and not any("ore" in (w["give"] or {}) for w in plan.waves):
        bad.append("build.mines: 캐지도 않고 돈이 들어올 길도 없습니다")
    if not plan.open and any(arm(plan.units[k]["unit"])[2] in (1, 3) for k in b["arms"]):
        look.append("build.arms: 길로 나갈 수 없는 맵이라 사거리가 짧은 유닛은 쓸 데가 없습니다. field.open 을 1 로 하거나 빼세요")
    return bad, look


# --- 모의 ---

class Home:
    """한 사람의 살림: 일꾼, 보급, 건물, 생산. 돈은 Player 의 ore 와 gas 를 쓴다."""
    ORE, GASEACH, LARVA = 1.05, 1.5, 342 / FPS      # 일꾼 하나가 1초에 캐는 미네랄과 가스, 라바 하나가 나오는 초

    def __init__(self, player, race):
        self.c, self.p, self.race, self.s = player, player.p, race, player.s
        self.arms = [k for k in arms(self.p, race) if k in self.p.fighters]
        self.men, self.gasmen, self.room, self.built, self.act, self.line, self.larva = 4, 0, 10 if race != "zerg" else 9, {HALL[race]: 1}, 0.0, 0.0, 3.0
        ore, wells = mines(self.p, 1)
        self.patches, self.wells = len(ore), len(wells)
        self.price = {n: v[:2] for n, v in opened(self.p).items()}
        self.food = {k: self.p.stat(k)["supply"] / 2 for k in self.arms}

    def used(self):
        own = self.c.have()
        return self.men + self.gasmen + sum(own[k] * self.food[k] for k in self.arms)

    def pay(self, ore, gas, act):
        slack = 1 + (1 - self.s) * .7                    # 서툴수록 돈을 남기고 늦게 쓴다
        if self.c.ore < ore * slack or self.c.gas < gas or self.act < act:
            return False
        self.c.ore, self.c.gas, self.act = self.c.ore - ore, self.c.gas - gas, self.act - act
        return True

    def raise_(self, name):
        ore, gas_ = self.price[name]
        if not self.pay(ore + (50 if self.race == "zerg" and name not in ("Zerg Lair", "Zerg Hive", "Zerg Greater Spire") else 0), gas_, 2):
            return False
        self.built[name] = self.built.get(name, 0) + 1
        return True

    def lacking(self, names):
        return next((n for n in sorted(closure(names), key=lambda x: len(closure([x]))) if n not in self.built and n != SUPPLY[self.race]), None)

    def step(self, dt, i, danger):
        c, wells = self.c, min(self.wells, self.built.get(GAS[self.race], 0))
        c.ore += min(self.men, self.patches * 2) * self.ORE * dt * (.75 + .25 * self.s)
        c.gas += min(self.gasmen, wells * 3) * self.GASEACH * dt
        while self.gasmen < 3 * wells and self.men > 6 and c.gas < 300:
            self.men, self.gasmen = self.men - 1, self.gasmen + 1
        if c.gas > 700 and self.gasmen:
            self.men, self.gasmen = self.men + self.gasmen, 0
        self.act = min(12, self.act + (8 + 80 * self.s) / 60 * dt)
        self.larva = min(3 * self.built[HALL[self.race]], self.larva + self.built[HALL[self.race]] * dt / self.LARVA)
        slots = max(1, sum(self.built.get(b, 0) for b in {arm(self.p.units[k]["unit"])[1][0] for k in self.arms}))
        self.line = min(slots * 5, self.line + slots * dt / self.p.build["train"])
        for _ in range(8):
            if not self.one(i, danger):
                break

    def one(self, i, danger):
        c, zerg, used = self.c, self.race == "zerg", self.used()
        if zerg and self.larva < 1:
            return self.built["Zerg Hatchery"] < min(10, 1 + (self.men + self.gasmen) // 5) and c.ore > self.price["Zerg Hatchery"][0] + 50 and self.raise_("Zerg Hatchery")
        if self.room < 200 and used + 4 + self.s * 8 > self.room:
            if not self.pay(*self.price[SUPPLY[self.race]], 1):
                return False
            self.room, self.larva = min(200, self.room + 8), self.larva - zerg
            return True
        army = c.have()
        fighting = sum(army[k] for k in self.arms)
        goal = min(50, round(self.patches * 1.8 + 3 * self.wells)) if self.patches else 4
        if self.men + self.gasmen < (12 if danger > .45 else goal if fighting >= 6 or danger < .15 else 16) and used < 200 and self.patches:
            if not self.pay(*self.price[WORKER[self.race]], .3):
                return False
            self.larva -= zerg
            self.men += 1
            return True
        need = lambda k: arm(self.p.units[k]["unit"])[1]
        order = sorted(self.arms, key=lambda k: (len(closure(need(k))), spend(self.p, k)[0]))
        fight = c.values(i)["fight"]
        useful = [k for k in order if fight.get(k, 0) > 0] or order
        ready = [k for k in useful if all(n in self.built for n in closure(need(k)) if n != SUPPLY[self.race])]
        if self.wells and self.built.get(GAS[self.race], 0) < self.wells and self.men >= 9:
            return self.raise_(GAS[self.race])
        if len(ready) < len(useful) and (not ready or fighting >= 6 + 6 * len(ready) and danger < .5):
            b = self.lacking(need(next(k for k in useful if k not in ready)))
            if b and self.raise_(b):
                return True
            if not ready or c.ore < 500:
                return False
        if not ready:
            return False
        def worth(k):
            ore, gas_ = spend(self.p, k)
            return fight[k] / (ore + gas_ * 1.2 + self.food[k] * 12)
        best = max(ready, key=worth)
        for house, num, cost, gain in c.raises(i) if c.ups and fighting >= 10 and danger < .6 else ():
            want = [house] + ([self.p.lines[house]["needs"]] if c.level[num] else [])
            lack = [n for n in closure(want) if n not in self.built and n != SUPPLY[self.race]]
            if gain / (cost + sum(sum(self.price[n]) for n in lack) / 3) < worth(best):      # 지을 건물 값까지 쳐도 병력보다 나을 때만 올린다
                continue
            b = self.lacking(want)
            if self.raise_(b) if b else self.pay(cost, 0, 1):
                if not b:
                    c.level[num] += 1
                return True
        (ore, gas_), extra = spend(self.p, best), arm(self.p.units[best]["unit"])[4]
        if gas_ > c.gas:
            best = next((k for k in sorted(ready, key=worth, reverse=True) if spend(self.p, k)[1] <= c.gas and worth(k) > worth(best) * .25), best)
            (ore, gas_), extra = spend(self.p, best), arm(self.p.units[best]["unit"])[4]
        if fight[best] <= 0 or used + self.food[best] > 200:
            return False
        if not zerg and self.line < 1:
            hut = need(best)[0]
            return c.ore > 350 and self.built.get(hut, 0) < 8 and self.raise_(hut)
        if not self.pay(ore, gas_, .3):
            return False
        self.larva, self.line = self.larva - zerg, self.line - (not zerg)
        c.place(best, extra.get("twin", 1))
        return True
