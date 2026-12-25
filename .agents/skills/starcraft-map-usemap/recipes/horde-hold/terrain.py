"""지형: 네 길이 가운데 신전으로 모인다. 구도, 길, 못, 타일셋을 seed 마다 새로 뽑는다.

한 사람 몫(자리 1)만 정하고 나머지 셋은 뒤집거나 돌려서 만든다. 그래야 네 사람의 조건이 같다.
좌표는 타일이다.
"""
import math
import random

SIZE = 96
CORE = (48, 48)             # 신전
# 타일셋마다 쓰는 지형: 바탕 언덕, 길, 언덕 장식, 못, 적이 나오는 곳, 건물 터(지을 수 있는 땅), 신전 둘레
PALETTES = {
    "badlands": (0, "High Dirt", "Dirt", "High Grass", "Water", "Mud", "Grass", "Asphalt"),
    "jungle": (4, "High Dirt", "Dirt", "High Jungle", "Water", "Mud", "Jungle", "Ruins"),
    "desert": (5, "High Dirt", "Dirt", "High Sand Dunes", "Tar", "Dried Mud", "Sand Dunes", "Rocky Ground"),
    "ice": (6, "High Snow", "Snow", "High Dirt", "Water", "Grass", "Dirt", "Rocky Snow"),
}
CORNER = [(9, 9), (21, 7), (30, 10), (34, 18), (33, 27), (31, 31)]
SHAPES = {
    # 이름: 자리 옮기기, 윗길, 아랫길, 건물 터 둘, 한 사람 구역(x0, y0, x1, y1), 신전 앞 구역, 자리마다 시계 방향
    # 구역은 자리끼리 겹치면 안 된다. 나간 사람 구역의 적을 통째로 없애기 때문이다
    "네귀퉁이": ("mirror", CORNER, [(y, x) for x, y in CORNER], [(40, 27), (27, 40)], (0, 0, 48, 48), (36, 36, 48, 48), (11, 1, 7, 5)),
    "십자": ("turn", [(48, 7), (39, 9), (33, 16), (37, 25), (48, 29)], [(48, 7), (57, 9), (63, 16), (59, 25), (48, 29)],
           [(38, 34), (58, 34)], (28, 0, 68, 28), (40, 28, 56, 40), (12, 3, 6, 9)),
    "바람개비": ("turn", [(8, 8), (22, 7), (38, 8), (50, 13), (48, 27)], [(8, 8), (13, 20), (26, 25), (37, 27), (48, 27)],
             [(57, 27), (39, 35)], (0, 0, 60, 36), (40, 36, 56, 40), (11, 1, 5, 7)),
}


def _near(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _inside(x, y, ring):
    hit = False
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            hit = not hit
    return hit


def _spread(cells, by):
    """칸 집합을 by 칸만큼 넓힌다. ISOM 칸은 가로가 세로의 두 배라 가로로 두 배 넓힌다."""
    return {(x + i, y + j) for x, y in cells for i in range(-2 * by, 2 * by + 1) for j in range(-by, by + 1)}


def _drop_slivers(floor):
    """길 위에 남은 얇은 언덕 조각을 땅으로 바꾼다. 절벽만 남아 길을 막는 조각이다."""
    every = {(x, y) for x in range(-6, SIZE + 7) for y in range(-4, SIZE + 5)}
    core = every - _spread(floor, 1)
    return {(x, y) for x, y in every - _spread(core, 2) if 0 <= x <= SIZE and 0 <= y <= SIZE}


def _wobble(rng):
    """가장자리를 자연스럽게 흔드는 잔물결. 자리마다 같은 값이라 공평하다."""
    waves = [(rng.uniform(.15, .45), rng.uniform(.15, .45), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


class Ground:
    """seed 하나로 정해지는 지형. 구도와 타일셋은 이름으로 받는다."""

    def __init__(self, seed, shape, tileset):
        rng = random.Random(f"ground-{seed}")
        self.shape, self.palette = shape, tileset
        self.tileset = PALETTES[self.palette][0]
        self.move, upper, lower, yards, self.zone, self.hall, self.clocks = SHAPES[self.shape]

        def shift(points, by):
            return [(x + rng.uniform(-by, by), y + rng.uniform(-by, by)) for x, y in points]
        start, self.meet = shift(upper[:1], 1)[0], shift(upper[-1:], 1.5)[0]
        self.upper = [start] + shift(upper[1:-1], 2.2) + [self.meet]
        self.lower = [start] + shift(lower[1:-1], 2.2) + [self.meet]
        self.nest, self.yards = start, shift(yards, 1.2)
        self.width = rng.uniform(5, 5.9)            # 길 폭의 절반
        self.island = rng.choice(["못", "언덕", "못"])  # 두 갈래 사이
        self.plaza, self.garden = rng.uniform(5.6, 7.4), rng.uniform(3.6, 4.4)
        if self.palette == "badlands":
            self.garden = 0      # 여기는 아스팔트에도 지을 수 있다. 다른 곳은 신전 밑에 지을 수 있는 땅을 깐다
        self.wave, self.patch = _wobble(rng), _wobble(rng)
        self.forest = rng.uniform(2.6, 4)

    def spot(self, point, seat):
        """자리 1 의 좌표를 seat(1~4) 자리로 옮긴다."""
        x, y = point
        if self.move == "mirror":
            return (SIZE - x if seat - 1 & 1 else x, SIZE - y if seat - 1 & 2 else y)
        for _ in range(seat - 1):
            x, y = SIZE - y, x
        return x, y

    def back(self, point, seat):
        return self.spot(point, seat if self.move == "mirror" else (5 - seat) % 4 + 1 if seat > 1 else 1)

    def area(self, box, seat):
        """자리 1 의 네모를 seat 자리로 옮긴 네모(타일)."""
        a, b = self.spot(box[:2], seat), self.spot(box[2:], seat)
        return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])

    def way(self, name):
        """갈래의 가운데쯤. 적이 여기를 거쳐 간다."""
        line = getattr(self, name)
        return line[len(line) // 2] if len(line) % 2 else tuple(sum(v) / 2 for v in zip(*line[len(line) // 2 - 1:][:2]))

    def off_road(self, x, y):
        """자리 1 좌표에서 적이 지나는 줄까지의 거리."""
        return min(_near(x, y, self.upper), _near(x, y, self.lower), _near(x, y, [self.meet, CORE]))

    def layers(self):
        """그릴 차례대로 (지형 이름, 칸 집합)."""
        _id, _base, floor, forest, pond, mud, grass, court = PALETTES[self.palette]
        sets = {k: set() for k in ("floor", "forest", "pond", "mud", "grass", "court", "garden")}
        ring = self.upper + self.lower[::-1][1:-1]
        for y in range(SIZE + 1):
            for x in range(SIZE + 1):
                core = math.hypot(x - CORE[0], y - CORE[1])
                best = None
                for seat in range(1, 5):
                    a, b = self.back((x, y), seat)
                    w = self.wave(a, b)
                    path = min(_near(a, b, self.upper), _near(a, b, self.lower))
                    yard = min(math.hypot(a - p, b - q) for p, q in self.yards)
                    nest = math.hypot(a - self.nest[0], b - self.nest[1])
                    room = max(self.width + w - path, 7 + w - nest, 6.6 + w - yard,
                               5.4 + w - _near(a, b, [self.meet, CORE]), 9.5 - core,
                               6.5 + w - math.hypot(a - self.meet[0], b - self.meet[1]))
                    if best is None or room > best[0]:
                        best = room, a, b, w, path, yard, nest
                room, a, b, w, path, yard, nest = best
                here = (x, y)
                if room > 0:
                    sets["floor"].add(here)
                    if core < self.plaza:
                        sets["court"].add(here)
                        if core < self.garden:
                            sets["garden"].add(here)
                    elif yard < 4.8 + w:
                        sets["grass"].add(here)
                    elif nest < 4 + w:
                        sets["mud"].add(here)
                    elif room > 1.5 and path > 1.5 and self.patch(a, b) > .28 and nest > 9:
                        sets["grass"].add(here)
                elif self.island == "못" and any(_inside(*self.back((x, y), s), ring) for s in range(1, 5)):
                    sets["floor"].add(here)
                    if room < -1.8:
                        sets["pond"].add(here)
                elif room < -self.forest + self.patch(a, b):
                    sets["forest"].add(here)
        sets["floor"] |= _drop_slivers(sets["floor"])
        sets["forest"] -= _spread(sets["floor"], 1)
        return [(name, sets[key]) for name, key in (
            (floor, "floor"), (forest, "forest"), (pond, "pond"), (mud, "mud"), (grass, "grass"),
            (court, "court"), (grass, "garden")) if name and sets[key]]

    def draw(self, cli):
        types = cli.terrain_types()
        for name, cells in self.layers():
            # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
            cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                            if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < SIZE and y < SIZE])
