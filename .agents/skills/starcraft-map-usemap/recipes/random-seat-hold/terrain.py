"""지형: 큰길과 샛길이 본부 앞 마당에서 만나는 골짜기, 그리고 위쪽 호수에 뜬 막사 네 칸.

좌표는 타일이다. 걸을 수 있는 땅을 식으로 정해 두고 그리기와 모의가 함께 쓴다.
"""
import math
import random

W, H = 96, 96
TILESET = 7                       # Twilight
CORE = (8, 62)                    # 본부. 적이 여기 닿으면 라이프가 깎인다
NESTS = {"main": (88, 42), "side": (88, 88)}
ROADS = {                         # 적이 걷는 길
    "main": [(88, 42), (77, 41), (67, 47), (57, 56), (46, 60), (34, 62), (22, 62), (8, 62)],
    "side": [(88, 88), (76, 84), (64, 88), (52, 85), (41, 86), (31, 80), (26, 71), (20, 64), (8, 62)],
}
POSTS = [(47, 60), (31, 62), (39, 61), (38, 85)]          # 앞줄, 포대, 치료, 샛길
YARD = (25, 63)
ROOMS = [(12, 14), (36, 14), (60, 14), (84, 14)]
ROOM_FLOOR = ["Flagstones", "Crushed Rock", "Mud", "Flagstones"]


def near(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def wobble(seed):
    """가장자리를 흔드는 잔물결."""
    rng = random.Random(seed)
    waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


WAVE = wobble(23)


def room_of(x, y):
    """막사 안쪽까지 남은 거리. 양수면 막사 안이다."""
    return max(1 - ((abs(x - a) / 5.6) ** 3 + (abs(y - b) / 9) ** 3) for a, b in ROOMS) * 5


def field(x, y):
    """길과 마당의 가장자리까지 남은 거리. 양수면 걷는 땅이다."""
    w = WAVE(x, y)
    fx, fy = POSTS[0]
    return max(5.4 + w - near(x, y, ROADS["main"]),
               4.4 + w - near(x, y, ROADS["side"]),
               10.5 + w - math.hypot((x - YARD[0]) * .75, y - YARD[1]),
               8.5 + w - math.hypot(x - CORE[0], y - CORE[1]),
               6.4 + w - math.hypot(x - fx, y - fy),
               6.2 + w - math.hypot(x - POSTS[3][0], y - POSTS[3][1]),
               *(7.0 + w - math.hypot(x - a, y - b) for a, b in NESTS.values()))


def layers(seed=5):
    """그릴 차례대로 (지형 이름, 칸 집합)."""
    patch = wobble(seed)
    sets = {n: set() for n in ("floor", "pit", "rock", "stone", "yard", "nest", "lake", "crest")}
    rooms = [set() for _ in ROOMS]
    for y in range(H + 1):
        for x in range(W + 1):
            here, room = field(x, y), room_of(x, y)
            if room > 0:
                sets["floor"].add((x, y))
                if room > 3.9:
                    k = min(range(4), key=lambda i: abs(x - ROOMS[i][0]))
                    rooms[k].add((x, y))
                continue
            if here > 0:
                sets["floor"].add((x, y))
                if min(math.hypot(x - a, y - b) for a, b in NESTS.values()) < 4.6 + WAVE(x, y):
                    sets["nest"].add((x, y))
                elif math.hypot(x - CORE[0], y - CORE[1]) < 6:
                    sets["stone"].add((x, y))
                elif min(math.hypot(x - a, y - b) for a, b in POSTS) < 3.4:
                    sets["yard"].add((x, y))
                elif here > 1.6 and patch(x, y) > .3:
                    sets["rock"].add((x, y))
                continue
            # 막사는 호수 위의 섬이다. 물로 갈라 놓아야 서로 건너가지 못한다
            if y < 29:
                sets["floor"].add((x, y))
                if room < -.8 and y < 27:
                    sets["lake"].add((x, y))
                continue
            # 두 길 사이는 호수, 바깥은 높은 땅
            if 46 < x < 90 and 58 < y < 82 and here < -2.5:
                sets["floor"].add((x, y))
                if here < -3.6:
                    sets["lake"].add((x, y))
            elif here < -4.5 and room < -6 and patch(y, x) > .25:
                sets["crest"].add((x, y))
    out = [("Dirt", sets["floor"]), ("Water", sets["lake"]), ("Crushed Rock", sets["rock"]),
           ("Mud", sets["nest"]), ("Flagstones", sets["stone"]), ("Flagstones", sets["yard"]),
           ("High Crushed Rock", sets["crest"])]
    return out + [(ROOM_FLOOR[k], cells) for k, cells in enumerate(rooms)]


def draw(cli):
    """붓질을 한 파일에 모아 한 번에 놓는다. 뒤에 적은 지형이 앞의 것을 덮는다."""
    types = cli.terrain_types()
    # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
    cli.isom_batch([(x, y, types[name], 1) for name, cells in layers()
                    for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                    if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < W and y < H])
