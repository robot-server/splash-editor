"""적의 본진: 게임에 든 캠페인 AI 로 일꾼이 캐고, 스스로 짓고 늘리며, 모이면 쳐들어온다. 적지 않으면 이것이 켜진다.

원본(scmscx id BtfxfRpT)이 이렇게 한다: 저그 컴퓨터가 확장팩 저그 AI 가운데 가장 센 것(ZSUx)을 한 번 켜고, 둥지 넷이 따로
한 마리씩 내보내 맵을 돌아다니게 한다(JYDg). 정한 수만 채우고 정한 때에만 보내려면 설계에 "ai": false 를 적는다.

아래 표는 설치본의 scripts/aiscript.bin 과 bwscript.bin 을 풀어 읽은 것이다.
- "아주 어려움" 은 1500프레임마다 자원을 그냥 받고, 스무 마리쯤 모이면 온다. 끝에서 처음으로 돌아가 멈추지 않는다.
- 나머지는 캔 자원만 쓰고 서너 마리부터 시작한다.
- 어느 것도 사람이 몇인지, 무엇을 가졌는지 묻지 않는다. 그래서 혼자여도, 누가 나가도 스크립트는 멈추지 않는다.
"""
from __future__ import annotations

import math

LEVELS = {"쉬움": "LOx", "보통": "MEx", "어려움": "HIx", "아주 어려움": "SUx"}
# 종족 -> (본진 건물, 일꾼, 인구를 주는 것, AI 가 만드는 유닛, AI 가 짓는 건물)
RACES = {
    "zerg": ("Zerg Hatchery", "Zerg Drone", "Zerg Overlord",
             {"Zerg Zergling", "Zerg Hydralisk", "Zerg Lurker", "Zerg Mutalisk", "Zerg Scourge", "Zerg Guardian", "Zerg Devourer", "Zerg Queen",
              "Zerg Defiler", "Zerg Ultralisk", "Zerg Drone", "Zerg Overlord", "Zerg Broodling", "Infested Terran"},
             {"Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Spawning Pool", "Zerg Hydralisk Den", "Zerg Evolution Chamber", "Zerg Spire",
              "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Defiler Mound", "Zerg Ultralisk Cavern", "Zerg Nydus Canal", "Zerg Extractor",
              "Zerg Creep Colony", "Zerg Sunken Colony", "Zerg Spore Colony", "Infested Command Center"}),
    "protoss": ("Protoss Nexus", "Protoss Probe", "Protoss Pylon",
                {"Protoss Zealot", "Protoss Dragoon", "Protoss High Templar", "Protoss Dark Templar", "Protoss Archon", "Protoss Reaver",
                 "Protoss Shuttle", "Protoss Observer", "Protoss Scout", "Protoss Corsair", "Protoss Carrier", "Protoss Arbiter", "Protoss Probe",
                 "Protoss Dark Archon", "Protoss Scarab", "Protoss Interceptor"},
                {"Protoss Nexus", "Protoss Pylon", "Protoss Assimilator", "Protoss Gateway", "Protoss Forge", "Protoss Photon Cannon",
                 "Protoss Cybernetics Core", "Protoss Shield Battery", "Protoss Citadel of Adun", "Protoss Templar Archives",
                 "Protoss Robotics Facility", "Protoss Robotics Support Bay", "Protoss Observatory", "Protoss Stargate", "Protoss Fleet Beacon",
                 "Protoss Arbiter Tribunal"}),
    "terran": ("Terran Command Center", "Terran SCV", "Terran Supply Depot",
               {"Terran Marine", "Terran Firebat", "Terran Medic", "Terran Ghost", "Terran Vulture", "Terran Goliath", "Terran Siege Tank (Tank Mode)",
                "Terran Siege Tank (Siege Mode)", "Terran Wraith", "Terran Dropship", "Terran Science Vessel", "Terran Battlecruiser",
                "Terran Valkyrie", "Terran SCV", "Terran Nuclear Missile"},
               {"Terran Command Center", "Terran Supply Depot", "Terran Refinery", "Terran Barracks", "Terran Engineering Bay", "Terran Academy",
                "Terran Missile Turret", "Terran Bunker", "Terran Factory", "Terran Armory", "Terran Starport", "Terran Science Facility",
                "Terran Machine Shop", "Terran Control Tower", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Physics Lab",
                "Terran Covert Ops"})}
HALLS = {"Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Protoss Nexus", "Terran Command Center"}
FIELDS = {"level", "base", "race", "workers", "mines"}
MINERAL, GEYSER, NEUTRAL = "Mineral Field (Type 1)", "Vespene Geyser", 12
AIR_LEVELS = set(LEVELS)      # 어느 단계든 나는 유닛을 만든다


def on(design: dict) -> bool:
    return design.get("ai") is not False


def race(design: dict) -> str:
    """ai.race 가 없으면 적 건물의 이름에서 안다."""
    names = [n.split()[0].lower() for n in design["buildings"]]
    return of(design).get("race") or max(RACES, key=names.count)


def of(design: dict) -> dict:
    return design.get("ai") or {}


def level(design: dict) -> str:
    return of(design).get("level", "아주 어려움")


def script(design: dict) -> str:
    return race(design)[0].upper() + LEVELS[level(design)]


def main(design: dict) -> dict:
    """AI 가 사는 기지. 안 적으면 배에서 가장 먼 곳."""
    ship = design["ship"]["at"]
    return next((b for b in design["bases"] if b["id"] == of(design).get("base")), None) or max(design["bases"], key=lambda b: math.dist(b["at"], ship))


def workers(design: dict) -> int:
    """혼자일 때의 처음 일꾼 수."""
    return of(design).get("workers", 4)


ROOM = 130                    # 지키는 적과 돌아다니는 적이 쓸 수 있는 인구. 게임의 한도 200 에서 나머지는 AI 가 스스로 만들 몫이다


def eats(design: dict, stats: dict, heads: int) -> float:
    """처음 지키는 적이 먹는 인구. crowd 는 부르는 쪽(design)이 안다."""
    return sum(design_crowd(design, s["cap"], heads) * stats[design["foes"][s["foe"]]["unit"]]["supply"] / 2 for b in design["bases"] for s in b["spawn"])


def spare(design: dict, stats: dict, heads: int) -> dict[str, int]:
    """돌아다니는 적이 처음 수보다 얼마나 더 많아도 되나. 남은 인구를 적의 종류마다 똑같이 나눈다."""
    kinds = sorted({s["foe"] for b in design["bases"] for s in b["spawn"]})
    left = max(0, ROOM - eats(design, stats, heads)) / len(kinds)
    return {k: max(1, int(left / max(.5, stats[design["foes"][k]["unit"]]["supply"] / 2))) for k in kinds}


def design_crowd(design: dict, n: int, heads: int) -> int:
    import design as D        # design 이 이 파일을 먼저 읽으니 쓸 때 가져온다
    return D.crowd(design, n, heads)


def trains(design: dict) -> set[str]:
    return RACES[race(design)][3] if on(design) else set()


def units(design: dict) -> set[str]:
    """AI 가 만들거나 짓는 모두. 죽은 수를 변수로 쓰면 안 되는 것들이다."""
    return RACES[race(design)][3] | RACES[race(design)][4] if on(design) else set()


def shape(design: dict) -> list[str]:
    row = design.get("ai")
    if row is None or row is False:
        return []
    if not isinstance(row, dict) or set(row) - FIELDS:
        return [f"ai 는 false(정한 수만 나온다)나 {{{', '.join(sorted(FIELDS))}}} 입니다. 안 적으면 가장 센 AI 가 켜집니다"]
    bad = []
    if row.get("level", "쉬움") not in LEVELS:
        bad.append(f"ai.level 은 {', '.join(LEVELS)} 가운데 하나입니다")
    if "base" in row and row["base"] not in {b["id"] for b in design["bases"]}:
        bad.append(f"ai.base {row['base']} 는 없는 기지입니다")
    if row.get("race", "zerg") not in RACES:
        bad.append(f"ai.race 는 {', '.join(RACES)} 가운데 하나입니다")
    if not 1 <= row.get("workers", 4) <= 15:
        bad.append("ai.workers(혼자일 때의 처음 일꾼 수)는 1~15 입니다")
    for b in row.get("mines", []):
        if b not in {q["id"] for q in design["bases"]}:
            bad.append(f"ai.mines 의 {b} 는 없는 기지입니다. 자원을 놓을 기지 id 를 적습니다")
    return bad


def clash(design: dict, stats: dict, guns, mine: dict[str, str]) -> list[str]:
    """AI 가 만드는 유닛을 사람 쪽이 쓰면 능력치와 피해를 나눠 갖는다. mine: 사람 쪽 유닛 -> 어디에 적혔나."""
    if not on(design):
        return []
    bad, armed = [], {}
    for name in trains(design):
        for w in guns(stats, name):
            armed[w] = name
    for name, where in mine.items():
        hit = name if name in trains(design) else next((armed[w] for w in guns(stats, name) if w in armed), None)
        if hit:
            bad.append(f"{where}: {name} 은 적 AI 가 만드는 {hit} 와 {'같은 유닛' if hit == name else '같은 무기'}이라 능력치가 섞입니다. "
                       "영웅이나 다른 종족 유닛으로 바꾸거나 ai 를 false 로 하세요")
    return bad


# --- 놓기 ---

def lay(design: dict, stats: dict, yard, rng, walks) -> tuple[list, dict, list[str]]:
    """본진 건물, 자원, 일꾼, 인구. (유닛들, 로케이션 상자, 걸린 것)."""
    if not on(design):
        return [], {}, []
    hall, worker, supply, _, _ = RACES[race(design)]
    home, out, bad = main(design), [], []
    near = lambda at, low, high: sorted(((at[0] + i, at[1] + j) for j in range(-high, high + 1) for i in range(-high, high + 1) if low <= math.hypot(i, j) <= high),
                                        key=lambda c: (round(math.dist(c, at)), math.atan2(c[1] - at[1], c[0] - at[0])))
    core = home["at"]
    if home["nest"] not in HALLS:
        try:
            x, y = yard.near(hall, near(core, 0, home["radius"] + 4))
            out.append((hall, x, y, 8, False))
            core = [x // 32, y // 32]
        except ValueError:
            bad.append(f"ai.base {home['id']}: 본진 건물({hall}) 자리가 없습니다. radius 를 넓히거나 nest 를 {hall} 로 하세요")
    for b in [home] + [b for b in design["bases"] if b is not home and b["id"] in of(design).get("mines", [q["id"] for q in design["bases"]])]:
        at, want = (core, 8) if b is home else (b["at"], 6)
        put = []
        for name in [GEYSER] + [MINERAL] * want:
            spot = next(((x, y) for x, y in near(at, 6, b["radius"] + 5) if yard.fits(name, x, y, 1)), None)
            if spot:
                put.append((name, *yard.put(name, *spot), NEUTRAL, False))
        out += put
        if b is home and sum(p[0] == MINERAL for p in put) < 4:
            bad.append(f"ai.base {b['id']}: 미네랄을 놓을 자리가 {sum(p[0] == MINERAL for p in put)}군데뿐입니다. 기지 둘레에 지을 수 있는 땅을 넓히세요")
    free = [c for c in near(core, 3, 9) if c not in yard.used and walks(c)]
    for x, y in free[:workers(design)]:
        yard.used.add((x, y))
        out.append((worker, x * 32 + 16, y * 32 + 16, 8, False))
    if not free:
        bad.append(f"ai.base {home['id']}: 일꾼이 설 자리가 없습니다")
    # 처음 지키는 적이 인구를 다 먹으면 AI 가 아무것도 못 만든다. 게임의 한도(200)까지 미리 준다
    have = sum(stats[n]["supply_provided"] * k for b in design["bases"] for n, k in [(b["nest"], 1)] + [(r[0], r[1]) for r in b["buildings"]])
    give = stats[supply]["supply_provided"]
    for k in range(max(0, math.ceil((400 - have) / give))):
        b = design["bases"][k % len(design["bases"])]
        if stats[supply]["flyer"]:
            a, r = rng.uniform(0, 6.28), rng.uniform(2, b["radius"])
            x, y = (int(min(max((c + r * f(a)) * 32, 48), size * 32 - 48)) for c, f, size in zip(b["at"], (math.cos, math.sin), design["size"]))
            out.append((supply, x, y, 8, False))
        else:
            try:
                out.append((supply, *yard.near(supply, near(b["at"], 4, b["radius"] + 3)), 8, False))
            except ValueError:
                pass                                    # 모자라면 AI 가 스스로 짓는다
    wide, high = design["size"]
    reach = (home["radius"] + 7) * 32
    x, y = core[0] * 32 + 16, core[1] * 32 + 16
    return out, {"town": (max(0, x - reach), max(0, y - reach), min(wide * 32, x + reach), min(high * 32, y + reach))}, bad


def start_at(design: dict):
    """적의 시작점. AI 는 제 본진 밑에 있는 것이 안전하다."""
    return main(design)["at"] if on(design) else design["ship"]["start"]


# --- 트리거 ---

def stands(b, base: dict, how="At least", n=1) -> str:
    """그 기지의 둥지가 서 있나. AI 는 해처리를 레어로 올리고 부서지면 다시 지으니 그 자리에 건물이 있는지로 본다(원본과 같다)."""
    return b.at(f"nest {base['id']}", how, n, b.SYS, "Buildings") if on(b.g) else b.at(f"base {base['id']}", how, n, b.SYS, base["nest"])


def wake(b):
    """AI 를 한 번 켠다. 사람과 배를 적으로 삼은 뒤라야 한다."""
    if on(b.g):
        b.add([b.SYS], [b.hunting], [f'Run AI Script At Location("{script(b.g)}", "town")'], keep=False)


def strays(b, base: dict, row: dict, key: str, unit: str):
    """둥지가 서 있는 동안 하나씩 나와 맵을 돌아다닌다. 사람이 많으면 그만큼 자주 나온다.
    AI 가 병력을 만들 인구를 남기려고 처음 수보다 spare 넘게 많으면 쉰다(원본에는 없다)."""
    for who, h in b.sizes():
        herd = sum(b.crowd(s["cap"], h) for q in b.g["bases"] for s in q["spawn"] if s["foe"] == row["foe"]) + spare(b.g, b.stats, h)[row["foe"]]
        when = [b.hunting, *who, stands(b, base), b.has(unit, "At most", herd, b.SYS)]
        b.add([b.SYS], when + [b.our(key, "At least", b.secs(row["every"] / b.swell(h)))],
              [f'Create Unit("{b.SYS}", "{unit}", 1, "spawn {base["id"]}")', f'Run AI Script At Location("JYDg", "spawn {base["id"]}")', b.ours(key, "Set To", 0)])
        b.add([b.SYS], when, [b.ours(key, "Add", 1)])


def hands(b, heads: int) -> list[str]:
    """AI 를 켜기 전에 사람 수만큼 더 주는 일꾼. 많이 캐면 그만큼 병력이 는다. 혼자 몫은 맵에 놓여 있다."""
    if not on(b.g):
        return []
    n = workers(b.g)
    more = b.crowd(n, heads) - n
    return [f'Create Unit("{b.SYS}", "{RACES[race(b.g)][1]}", {more}, "town")'] if more else []
