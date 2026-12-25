"""지형: 산마루 사이로 난 산길 네 개와 가운데 성소.

왼쪽 위 사분면만 정하고 나머지 셋은 뒤집어 만든다. 네 사람의 조건이 같아야 하기 때문이다.
좌표는 타일이다.
"""
import math
import random

SIZE = 96
TILESET = 4                 # Jungle
CORE = (48, 48)             # 성소
NEST = (9, 9)               # 무리가 나오는 굴
UPPER = [(9, 9), (21, 7), (30, 10), (34, 18), (33, 27), (31, 31)]
LOWER = [(9, 9), (7, 21), (10, 30), (18, 34), (27, 33), (31, 31)]
MEET = (31, 31)             # 두 갈래가 만나는 곳
YARDS = [(38, 26), (26, 38)]   # 건물 터


def mirror(point, seat):
    """왼쪽 위 좌표를 seat(0~3: 왼위, 오른위, 왼아래, 오른아래) 자리로 옮긴다."""
    x, y = point
    return (SIZE - x if seat & 1 else x, SIZE - y if seat & 2 else y)


def _near(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _wobble(seed):
    """가장자리를 자연스럽게 흔드는 잔물결. 자리마다 같은 값이라 공평하다."""
    rng = random.Random(seed)
    waves = [(rng.uniform(.15, .45), rng.uniform(.15, .45), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


def layers(seed=7):
    """그릴 차례대로 (지형 이름, 칸 집합)."""
    wave, patch = _wobble(seed), _wobble(seed + 1)
    sets = {name: set() for name in ("floor", "forest", "court", "grass", "mud", "pond", "altar")}
    for y in range(0, SIZE // 2 + 1):
        for x in range(0, SIZE // 2 + 1):
            w = wave(x, y)
            core = math.hypot(x - CORE[0], y - CORE[1])
            path = min(_near(x, y, UPPER), _near(x, y, LOWER))
            yard = min(math.hypot(x - a, y - b) for a, b in YARDS)
            nest = math.hypot(x - NEST[0], y - NEST[1])
            down = _near(x, y, [MEET, CORE])
            meet = math.hypot(x - MEET[0], y - MEET[1])
            # 가장자리까지 남은 거리. 양수면 걷는 땅이다
            room = max(4.8 + w - path, 7 + w - nest, 6.4 + w - yard, 5.2 + w - down,
                       9.5 - core, 6.5 + w - meet)
            here = {mirror((x, y), seat) for seat in range(4)}
            if room > 0:
                sets["floor"] |= here
                if core < 6.5:
                    sets["court"] |= here
                    if core < 3.7:
                        sets["altar"] |= here
                elif yard < 4.6 + w:
                    sets["grass"] |= here
                elif nest < 4 + w:
                    sets["mud"] |= here
                elif room > 1.5 and path > 1.5 and patch(x, y) > .28 and nest > 9:
                    sets["grass"] |= here
            elif math.hypot(x - 21, y - 21) < 14 and x + y < 62:
                if room < -1.2:
                    sets["pond"] |= here
                sets["floor"] |= here
            elif room < -3:
                sets["forest"] |= here
    return [("Dirt", sets["floor"]), ("High Jungle", sets["forest"]), ("Water", sets["pond"]),
            ("Mud", sets["mud"]), ("Jungle", sets["grass"]), ("Ruins", sets["court"]),
            ("Jungle", sets["altar"])]


def draw(cli, seed=7):
    types = cli.terrain_types()
    for name, cells in layers(seed):
        # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
        strokes = [(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                   if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < SIZE and y < SIZE]
        cli.isom_batch(strokes)
