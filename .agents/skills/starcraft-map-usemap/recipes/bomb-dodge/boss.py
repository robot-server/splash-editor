"""선택 항목 boss: 폭탄이 터지는 길 옆에 선 보스를 잡아야 다음으로 간다. 쓰는 법과 근거는 NOTES.md "선택 항목" 에 있다.

보스도 싸운다(원본대로). 그래서 재는 것은 둘이다: 폭탄 사이에 몇 대를 때리고 나올 수 있나, 그동안 보스에게 몇 대를 맞나.
한 번 들어갔다 나오는 길을 길이마다 가장 많이 때리도록 찾고, 그 길을 박자가 밀린 채 걸었을 때 살 확률을 낸다.
fights 를 false 로 적은 보스만 맞아도 가만히 있는다.

시간의 가정은 course.py 와 같다. 때리는 셈은 박하게 잡는다: 멈춘 뒤 AIM 틱이 지나야 한 대가 들어가고, 공격 간격은
틱 단위로 올린다. 서서 때리기만 하는 사람은 거꾸로 후하게 잡아(간격을 내리고, 멈추는 시간 없음) 못 이기는지 본다.
맞는 셈은 나쁘게 잡는다: 보스는 사거리에 든 사람을 바로 쏘고 한 발도 놓치지 않는다. 여럿이면 한 번에 한 명만 때린다.
저그 보스는 체력이 저절로 차는 만큼 덜 깎이는 것으로 친다.
"""
from __future__ import annotations

import math

import course
import kinds
import unit_facts

# 아래 네 표는 오래 써 온 유닛의 값이다. 여기 없는 유닛은 공용 표에서 읽는다(arms, body, gun, tough).
# 조종 유닛이 작은 유닛을 때릴 때: 한 번에 들어가는 피해, 공격 간격(프레임), 사거리(픽셀), 먼저 다가가는 거리(타일),
# 몸집(가운데에서 왼쪽, 위, 오른쪽, 아래로 몇 픽셀).
# 설치본의 units.dat, weapons.dat 값이다. 히드라는 폭발형이라 작은 유닛에게 반만 들어간다. 저글링은 사거리보다 먼 3타일까지
# 스스로 달려든다.
ARMS = {"Zerg Zergling": (5, 8, 15, 3, (8, 4, 7, 11)), "Terran Marine": (6, 15, 128, 4, (8, 9, 8, 10)),
        "Protoss Zealot": (16, 22, 15, 3, (11, 5, 11, 13)), "Zerg Hydralisk": (5, 15, 128, 4, (10, 10, 10, 12))}
# 보스의 몸집(units.dat)
GHOST = (7, 10, 7, 11)
BODIES = {"Tassadar (Templar)": (12, 10, 11, 13), "Fenix (Zealot)": (11, 5, 11, 13), "Gui Montag (Firebat)": (11, 13, 11, 14),
          "Jim Raynor (Marine)": (8, 9, 8, 10), "Sarah Kerrigan (Ghost)": GHOST, "Samir Duran (Ghost)": GHOST,
          "Alexei Stukov (Ghost)": GHOST, "Protoss Zealot": (11, 5, 11, 13)}
# 보스의 무기(weapons.dat): 번호, 한 번에 몇 발, 공격 간격(프레임), 사거리(픽셀), 피해 종류(weapons.dat).
# 파이어뱃의 불은 거리마다 피해가 달라서 세 발을 다 맞는 것으로 친다.
GUNS = {"Tassadar (Templar)": (69, 1, 22, 96, 3), "Fenix (Zealot)": (65, 2, 22, 15, 3), "Gui Montag (Firebat)": (26, 3, 22, 32, 2),
        "Jim Raynor (Marine)": (1, 1, 15, 160, 3), "Sarah Kerrigan (Ghost)": (3, 1, 22, 192, 2), "Samir Duran (Ghost)": (112, 1, 22, 192, 2),
        "Alexei Stukov (Ghost)": (116, 1, 22, 192, 2), "Protoss Zealot": (64, 2, 22, 15, 3)}
# 조종 유닛의 체력, 방패, 방어력, 크기(units.dat. 1 소형, 2 중형, 3 대형)
TOUGH = {"Zerg Zergling": (35, 0, 0, 1), "Terran Marine": (40, 0, 0, 1), "Protoss Zealot": (100, 60, 1, 1), "Zerg Hydralisk": (80, 0, 0, 2)}
SHARE = {1: (.5, .75, 1), 2: (1, .5, .25)}     # 폭발형(1)과 진동형(2)이 소형, 중형, 대형에게 들어가는 몫. 나머지는 다 들어간다
QUICK = ("Devouring One (Zergling)",)          # 공격 간격이 절반인 영웅(OpenBW update_unit_speed_upgrades)
HEAL = 4 / 256 / course.FRAME_MS               # 저그의 체력은 프레임마다 4/256 씩 찬다. 1ms 에 차는 체력
BLOWS = 8                       # blows 를 안 적었을 때 한 마리가 버티는 대수. 원본에서는 체력 15, 방어력 3 인 저글링이 피해 5 를 여덟 대 맞으면 죽는다
STEP = 16                       # 보스가 제자리로 돌려보내지기 전에 다가설 수 있는 거리(픽셀). 어림이다
TEXT = {"name": (12, "", ""), "appear": (100, "", "name"), "blocked": (50, "", "name"), "down": (50, "", "name"),
        "briefing": (60, "", "name")}
AIM = 2                         # 멈춰서 한 대가 들어갈 때까지(틱)
CARE = (1, 2, 3, 4)             # 폭발을 앞뒤로 이만큼(틱) 피해 다니는 길. 클수록 덜 때리고 덜 죽는다
LAPS = 4                        # 한 번 들어가 가장 오래 있는 시간(폭탄 바퀴)
# 기준. 근거는 NOTES.md "선택 항목" 에 있다. stand: 서서 때리기만 하다 다 죽었을 때 깎은 체력의 몫. gain: 치고 빠질 때 한 목숨으로
# 때리는 수가 서서 때릴 때의 몇 배. greed: 가장 오래 있으며 가장 많이 때리는 길에서 200ms 틀리는 사람이 죽을 확률. one: 100ms 틀리는 사람이 한 마리로 잡을 확률.
LIMITS = {"hp": (50, 9999), "sides": 2, "stand": .8, "gain": 2, "greed": .1, "one": .5, "solo_ms": 90000, "ms": (8000, 90000), "blows": (1, 60)}


def share(kind: int, size: int) -> float:
    return SHARE.get(kind, (1, 1, 1))[size - 1] if size else 1


def body(unit: str) -> tuple:
    return BODIES[unit] if unit in BODIES else tuple(kinds.row(unit)["body"])


def gun(unit: str) -> tuple:
    """보스의 무기. 그냥 세워 두면 못 때리는 보스는 사거리가 0 보다 작다."""
    if unit in GUNS:
        return GUNS[unit]
    if not kinds.fighter(unit):
        return None, 0, 22, -2 * STEP, 3
    found = unit_facts.gun(unit)
    return found["weapon"], found["hits"], found["cooldown"], found["range"], found["type"]


def tough(runner: str) -> tuple:
    if runner in TOUGH:
        return TOUGH[runner]
    row = kinds.row(runner)
    return row["hp"], row["shields"], row["armor"], row["size"]


def arms(runner: str, unit: str) -> tuple:
    """조종 유닛이 이 보스를 때릴 때. ARMS 의 값에, 서서 때릴 때 후하게 잡은 피해를 더한 것."""
    if runner in ARMS and unit in BODIES:
        return *ARMS[runner], ARMS[runner][0]
    it = kinds.row(unit)
    found = unit_facts.gun(runner, "air" if it["flyer"] else "ground")
    one = found["damage"] * share(found["type"], it["size"])
    most = max(1, math.floor(one * found["hits"]))
    least = max(1, math.floor(one)) if found["splash"] and found["hits"] > 1 else most       # 불은 멀면 한 번만 닿는다
    cool = found["cooldown"] // 2 if runner in QUICK else found["cooldown"]
    return least, cool, found["range"], kinds.near(runner, found), tuple(kinds.row(runner)["body"]), most


def distance(x: float, y: float, runner: str, unit: str) -> float:
    """몸과 몸 사이의 거리(픽셀). x, y 는 보스 가운데에서 본 조종 유닛 가운데의 자리다. 게임이 쓰는 어림식이다."""
    me, it = ARMS[runner][4] if runner in ARMS else body(runner), body(unit)
    gap = [max(0, v - me[k] - it[k + 2]) if v > 0 else max(0, -v - me[k + 2] - it[k]) for k, v in enumerate((x, y))]
    x, y = sorted(gap, reverse=True)
    return x if y <= x / 4 else x - x / 16 + y * 3 / 8 - x / 64 + y * 3 / 256


def apart(pad: tuple, at: tuple, runner: str, unit: str) -> float:
    """안전지대 pad(타일 x, y, 너비, 높이) 안에 선 사람과 보스 사이의 가장 가까운 거리(타일)."""
    half, near = course.RUNNERS[runner][1] / 2, []
    for spot, low, size in zip(at, pad[:2], pad[2:]):
        middle = (spot + .5) * course.TILE
        near.append(min(max(middle, low * course.TILE + half), (low + size) * course.TILE - half) - middle)
    return distance(*near, runner, unit) / course.TILE


def endures(damage: int, runner: str, unit: str) -> int:
    """무기 피해가 damage 일 때 조종 유닛 한 마리가 몇 번째 공격에 죽나. 저그의 체력이 저절로 차는 것은 셈하지 않는다."""
    (hp, shields, armor, size), (_, shots, _, _, kind) = tough(runner), gun(unit)
    blows, part = 0, share(kind, size)
    while hp > 0:
        blows += 1
        for _ in range(shots):
            taken, shields = min(shields, damage), max(0, shields - damage)
            if taken < damage:
                hp -= max(.5, (damage - taken - armor) * part)
    return blows


def strength(spec: dict, runner: str) -> tuple[int, int]:
    """(맵에 적을 무기 피해, 그때 한 마리가 버티는 대수). 적어도 blows 대는 버티게 하는 피해를 고른다. 안 싸우는 보스는 (0, 0)."""
    if not spec.get("fights", True) or not gun(spec["unit"])[1]:
        return 0, 0
    lasts = {v: endures(v, runner, spec["unit"]) for v in range(1, 256)}
    last = min((b for b in lasts.values() if b >= spec.get("blows", BLOWS)), default=lasts[1])
    return min(v for v, b in lasts.items() if b == last), last


class Fight:
    """보스가 있는 스테이지 하나. 자리는 course.Field 의 비트로 적는다."""

    def __init__(self, floor: set, start: set, goal: set, steps: list, runner: str, at: tuple, unit: str, slip: int = 0, pace: float = 1.0):
        # 보스가 살아 있으면 건너편 안전지대에 닿자마자 돌려보내므로 거기는 갈 수 없는 곳이다
        self.field = f = course.Field(floor - goal, start, start, steps, runner, slip, pace=pace)
        self.damage, self.cool, reach, _, _, self.most = arms(runner, unit)
        bx, by = ((v + .5) * course.TILE for v in at)
        self.near = {}
        for spot in range(f.stand.bit_length()):
            if f.stand >> spot & 1:
                j, i = divmod(spot, f.row)
                x, y = f.where(i, j)
                self.near[spot] = distance(x - bx, y - by, runner, unit)
        self.hits = sum(1 << spot for spot, far in self.near.items() if far <= reach)
        self.hurt = sum(1 << spot for spot, far in self.near.items() if far <= gun(unit)[3] + STEP)
        self.wait = max(0, math.ceil((self.cool + .5) / course.TICK) - AIM)      # 한 대 뒤 다시 겨눌 수 있을 때까지(틱)

    def tile(self, spot: int) -> tuple[int, int]:
        j, i = divmod(spot, self.field.row)
        x, y = self.field.where(i, j)
        return int(x // course.TILE), int(y // course.TILE)

    def quiet(self) -> int:
        """때릴 수 있는 자리 가운데 가장 오래 안 터지는 시간(틱). 영영 안 터지는 자리가 있으면 -1."""
        f, longest = self.field, 0
        table = f.safe(0, 0)
        for spot in self.near:
            if self.hits >> spot & 1:
                boom = [t for t in range(f.ticks) if not table[t] >> spot & 1]
                if not boom:
                    return -1
                longest = max(longest, *(b - a for a, b in zip(boom, [*boom[1:], boom[0] + f.ticks])))
        return longest

    def visit(self, slack: int, phase: int, limit: int) -> list[tuple[int, list | None]]:
        """phase 에 안전지대를 나서 limit 틱 안에 돌아올 때, 돌아온 때마다 가장 많이 때린 수와 그 길을 거꾸로 찾을 표."""
        f, table = self.field, self.field.safe(slack, 2)
        # (때린 수, 상태) → 자리. 상태 0 은 겨눌 수 있음, 1~wait 은 쉬는 틱, -1.. 은 겨누는 중
        now, trail, home = {(0, 0): f.start}, [], []
        trail.append(now)
        for t in range(1, limit + 1):
            safe, new = table[(phase + t) % f.ticks], {}

            def put(key, bits):
                if bits:
                    new[key] = new.get(key, 0) | bits
            for (hit, state), bits in now.items():
                if state >= 0:
                    put((hit, max(0, state - 1)), f.move(bits) & safe)
                    if state == 0:
                        aim = bits & self.hits & safe
                        put((hit, -1) if AIM > 1 else (hit + 1, self.wait), aim)
                else:
                    put((hit + 1, self.wait) if state - 1 <= -AIM else (hit, state - 1), bits & safe)
            # 같은 자리에 더 많이 때리고 더 빨리 준비된 사람이 있으면 볼 것 없다
            now, seen = {}, {}
            for hit, state in sorted(new, key=lambda k: (-k[0], k[1])):
                bits = new[hit, state]
                for other, had in seen.items():
                    if other == state or state >= 0 and 0 <= other <= state:
                        bits &= ~had
                if bits:
                    now[hit, state] = bits
                    seen[state] = seen.get(state, 0) | bits
            trail.append(now)
            home.append(max((hit for (hit, state), bits in now.items() if state >= 0 and bits & f.start), default=0))
        return home, trail

    def path(self, trail: list, hit: int, last: int) -> list[int]:
        """last 틱에 hit 대를 때리고 안전지대에 돌아온 사람의 자리를 틱마다."""
        f = self.field
        state, spot = next((s, (b & f.start).bit_length() - 1) for (h, s), b in sorted(trail[last].items())
                           if h == hit and s >= 0 and b & f.start)
        out = [spot]
        for t in range(last - 1, -1, -1):
            before, found = trail[t], None
            here = 1 << spot
            for (h, s), bits in before.items():
                if s >= 0 and h == hit and max(0, s - 1) == state:
                    found = next((p for p in f.near(spot) if bits >> p & 1), None)
                elif bits & here and (s == 0 and (h, -1) == (hit, state) and self.hits & here
                                      or s < 0 and ((h + 1, self.wait) if s - 1 <= -AIM else (h, s - 1)) == (hit, state)):
                    found = spot
                if found is not None:
                    hit, state, spot = h, s, found
                    break
            else:
                raise AssertionError("길을 되짚지 못했습니다")
            out.append(spot)
        return out[::-1]


def measure(way: tuple, runner: str, at: tuple, unit: str, misses: tuple, pace: float = 1.0) -> dict:
    """보스 스테이지의 숫자. way 는 Design.course 가 주는 것이다."""
    fight = Fight(*way, runner, at, unit, 0, pace)
    f = fight.field
    quiet = max(fight.quiet(), Fight(*way, runner, at, unit, 1, pace).quiet(), key=lambda v: (v < 0, v))
    out = {"damage": fight.damage, "most": fight.most, "period_ms": f.ticks * course.TICK_MS, "endless": quiet < 0, "stand": 1 + quiet * course.TICK // fight.cool if quiet >= 0 else 0, "visits": [],
           "spots": len({fight.tile(s) for s in fight.near if fight.hits >> s & 1 and fight.tile(s) not in way[1]})}
    if not fight.hits or quiet < 0:
        return out
    limit, best, table = f.ticks * LAPS, {}, f.safe(0, 0)
    for slack in CARE:
        for phase in range(f.ticks):
            home, trail = fight.visit(slack, phase, limit)
            for lap in range(1, LAPS + 1):
                top = max(home[:f.ticks * lap])
                if top > best.get((slack, lap), (0,))[0]:
                    last = home.index(top) + 1
                    best[slack, lap] = top, last, phase, trail
    for (slack, lap), (top, last, phase, trail) in best.items():
        path = fight.path(trail, top, last)
        lived = {}
        for miss in misses:
            weight = {late: math.exp(-((late * course.TICK_MS / miss) ** 2) / 2) for late in range(-12, 13)}
            chance = 1.0        # 바퀴마다 새로 밀린다. 오래 있을수록 어긋날 기회가 는다
            for from_ in range(1, last + 1, f.ticks):
                part = range(from_, min(last + 1, from_ + f.ticks))
                chance *= sum(w for late, w in weight.items() if all(
                    table[(phase + t + late) % f.ticks] >> path[t] & 1 for t in part)) / sum(weight.values())
            lived[miss] = chance
        blows = math.ceil(sum(fight.hurt >> spot & 1 for spot in path) * course.TICK / gun(unit)[2])
        out["visits"].append({"slack": slack, "laps": lap, "hits": top, "ms": last * course.TICK_MS, "lived": lived, "blows": blows})
    # 덜 때리면서 더 위험하기까지 한 길은 고를 까닭이 없으니 뺀다
    keep, steady = [], misses[len(misses) // 2]
    for v in sorted(out["visits"], key=lambda v: (-v["hits"], -v["lived"][steady], v["ms"])):
        if not keep or v["lived"][steady] > keep[-1]["lived"][steady] + 1e-9:
            keep.append(v)
    out["visits"] = keep[::-1]
    return out


def worth(visit: dict, miss: int, body: int = 0) -> float:
    """이 길을 죽을 때까지 되풀이할 때 한 목숨으로 때리는 수. 죽는 번에는 반만 때린 것으로 친다. body 는 보스에게 몇 대를 맞으면 죽나(0 이면 안 맞는다)."""
    lived = min(visit["lived"][miss], 1 - 1e-6)
    times = (body - 1) // visit["blows"] if body and visit["blows"] else math.inf         # 맞아 죽기 전에 이만큼 다녀온다
    return visit["hits"] * lived * (1 - lived ** times) / (1 - lived) + visit["hits"] // 2


def net(damage: int, visit: dict, heal: float, both: int = 1) -> float:
    """저그 보스의 체력이 차는 몫을 뺀 한 대의 피해. 들어가 있는 만큼 밖에서 또 기다린다고 친다. heal 은 1ms 에 차는 체력."""
    return damage - heal * 2 * visit["ms"] / both / max(1, visit["hits"])


def finish(hp: int, bodies: int, damage: float, visit: dict, miss: int, body: int = 0) -> tuple[dict[int, float], float]:
    """visit 를 되풀이해 보스를 잡고 남은 몸의 수마다의 확률과, 평균으로 들어간 횟수. 맞은 상처는 다시 안 찬다. damage 는 net 을 지난 값이다."""
    if damage <= 0:             # 때리는 것보다 빨리 찬다
        return {}, 0.0
    lived, left, out, times = visit["lived"][miss], {(math.ceil(hp / damage), bodies, 0): 1.0}, {}, 0.0
    while left:
        after: dict[tuple[int, int, int], float] = {}
        for (more, alive, hurt), p in left.items():
            times += p
            hurt += visit["blows"] if body else 0
            safe = 0 if body and hurt >= body else lived        # 이번에 맞아 죽을 몸이면 피해도 소용없다
            for q, hit, lost in ((safe, visit["hits"], 0), (1 - safe, visit["hits"] // 2, 1)):
                if p * q < 1e-9 or alive == lost:
                    continue
                if more <= hit:
                    out[alive - lost] = out.get(alive - lost, 0) + p * q
                else:
                    key = more - hit, alive - lost, 0 if lost else hurt
                    after[key] = after.get(key, 0) + p * q
        left = after
    return out, times


def shown(hp: list[int], people: int) -> tuple[int, int]:
    """그 사람 수일 때의 체력을 가장 큰 체력의 몇 % 로 맞추나, 그래서 실제로 얼마가 되나. 트리거는 % 로만 바꿀 수 있다."""
    percent = min(100, math.ceil(hp[people - 1] * 100 / max(hp)))
    return percent, max(hp) * percent // 100


def judge(found: dict, spec: dict, lives: list[int], bodies: int, misses: tuple, party: int) -> tuple[list[str], list[str], dict]:
    """기준에 못 미치는 까닭, 알릴 것, 사람 수마다 잰 것. 기준은 party 명일 때만 본다. bodies 는 그 스테이지 비콘이 한 사람에게 주는 마리 수."""
    bad, note, rows, n = [], [], {}, spec["stage"]
    if found["endless"]:
        return [f"폭탄이 한 번도 안 터지는 자리에서 보스를 때릴 수 있습니다. 거기 서서 때리기만 하면 이깁니다. at 을 쉼터와 안전지대에서 띄우세요"], note, rows
    if not found["visits"]:
        return [f"스테이지 {n}: 폭탄 사이에 들어가 한 대도 못 때리고 나옵니다. steps 의 기다리는 시간을 늘리거나 at 을 바꾸세요"], note, rows
    damage, most, body, heal = found["damage"], found["most"], spec["body"], spec.get("heal", 0)
    best = {miss: max(found["visits"], key=lambda v: worth(v, miss, body)) for miss in misses}
    # 서서 때리기만 하면 폭탄에 죽거나, 그 전에 보스에게 맞아 죽는다
    stand = min(found["stand"], 1 + body * gun(spec["unit"])[2] // arms(spec["runner"], spec["unit"])[1]) if body else found["stand"]
    if (gain := worth(best[200], 200, body) / stand) < LIMITS["gain"]:
        # 반격하는 보스는 맞은 상처가 쌓이므로 치고 빠져도 오래 못 간다. 놀 수 없는 것은 아니라 알리기만 한다
        (note if body else bad).append(f"200ms 쯤 틀리는 사람이 치고 빠져도 한 목숨에 서서 때릴 때의 {gain:.1f}배만 때립니다({LIMITS['gain']}배 이상이 좋습니다). "
                                       "빠질 까닭이 적으니 steps 의 기다리는 시간을 늘리" + ("거나 blows 를 늘리세요" if body else "세요"))
    if (risk := 1 - found["visits"][-1]["lived"][200]) < LIMITS["greed"]:
        bad.append(f"욕심껏 때려도 {risk:.0%} 만 죽습니다({LIMITS['greed']:.0%} 이상). 빠질 때를 고민할 일이 없으니 steps 의 기다리는 시간을 줄이세요")
    fast = max(found["visits"], key=lambda v: v["hits"] / v["ms"])
    solo = math.ceil(shown(spec["hp"], 1)[1] / max(1e-3, net(damage, fast, heal))) / fast["hits"] * fast["ms"]
    if solo > LIMITS["solo_ms"]:
        note.append(f"보스: 혼자 한 마리로 하나도 안 틀리고 때려도 {solo / 1000:.0f}초 걸립니다. 혼자 하는 사람에게는 깁니다")
    one = sum(finish(shown(spec["hp"], 1)[1], lives[0] + bodies, net(damage, best[100], heal), best[100], 100, body)[0].values())
    if one < LIMITS["one"]:
        note.append(f"보스: 100ms 쯤 틀리는 사람이 혼자서 잡을 확률이 {one:.0%} 입니다" + (". 보스가 때리는 것을 나눠 맞을 사람이 없어서입니다" if body else ""))
    for people, spare in enumerate(lives, 1):
        hp, team, both = shown(spec["hp"], people)[1], people * (spare + bodies), min(people, found["spots"])
        row = rows[people] = {"hp": hp, "bodies": team, "stand": team * stand * most / hp, "after": {}, "ms": {}}
        for miss in misses:         # 함께 때리면 보스는 한 번에 한 명만 때리므로 그만큼 나눠 맞는다
            row["after"][miss], times = finish(hp, team, net(damage, best[miss], heal, both), best[miss], miss, body * both)
            row["ms"][miss] = times * best[miss]["ms"] / both
        if people != party:
            continue
        if row["stand"] > LIMITS["stand"]:
            bad.append(f"{people}명이 서서 때리기만 하다 다 죽어도 보스 체력의 {row['stand']:.0%} 를 깎습니다({LIMITS['stand']:.0%} 까지). "
                       f"hp 를 {math.ceil(team * stand * most / LIMITS['stand'])} 이상으로 하세요")
        low, high = LIMITS["ms"]
        if not low <= row["ms"][200] <= high:
            bad.append(f"{people}명이면 보스를 잡는 데 {row['ms'][200] / 1000:.0f}초쯤 걸립니다({low // 1000}~{high // 1000}초). hp 를 {'늘리' if row['ms'][200] < low else '줄이'}세요")
    return bad, note, {"people": rows, "solo_ms": solo, "one": one, "best": best, "stand": stand, "body": body}
