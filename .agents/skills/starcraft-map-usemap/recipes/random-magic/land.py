"""설계의 terrain.py 가 쓰는 지형 함수. 좌표와 길이는 모두 타일이다.

모양(shape)은 (x, y) 를 받아 "가장자리에서 몇 타일 안쪽인가" 를 돌려주는 함수다. 안이면 +, 밖이면 - 다.
모양을 만들고(road, yard, block) 합치고(join) 가장자리를 흔든 뒤(rough), where 로 칸을 골라 지형 이름을 붙인다.

    길 = rough(road([(10, 40), (40, 44), (70, 30)], 6), seed=3)
    싸움터 = join(길, yard(70, 30, 14, 9))
    return [("Water", where(w, h, lambda x, y: -4 < 싸움터(x, y) <= 0)), ("Dirt", where(w, h, 싸움터)), ...]

나중에 적은 지형이 앞의 것을 덮는다. 맵의 바탕(map.base)을 못 걷는 곳의 지형으로 두고 걷는 땅을 파내는 것이 쉽다.
"""
import math
import random


def near(x, y, line):
    """점에서 꺾은선까지의 거리."""
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def wobble(seed):
    """-1~1 사이에서 부드럽게 흔들리는 함수."""
    rng = random.Random(seed)
    waves = [(rng.uniform(.15, .45), rng.uniform(.15, .45), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


# --- 모양 ---

def road(line, half):
    """꺾은선을 따라가는 길. half 는 가운데에서 가장자리까지의 너비다."""
    return lambda x, y: half - near(x, y, line)


def yard(cx, cy, rx, ry):
    """타원 마당. 진지, 적이 나오는 곳, 모이는 곳에 쓴다."""
    return lambda x, y: (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def block(cx, cy, w, h):
    """네모 땅. 뽑는 방이나 마법 건물 자리에 쓴다."""
    return lambda x, y: min(w / 2 - abs(x - cx), h / 2 - abs(y - cy))


def join(*shapes):
    return lambda x, y: max(s(x, y) for s in shapes)


def rough(shape, seed, by=1.5):
    """가장자리를 by 타일까지 들쭉날쭉하게 흔든다. 곧은 길이나 네모 칸으로 보이지 않게 한다."""
    wave = wobble(seed)
    return lambda x, y: shape(x, y) + by * wave(x, y)


# --- 칸 고르기 ---

def where(width, height, test):
    """test 가 참이거나 0 보다 큰 칸."""
    out = set()
    for y in range(height + 1):
        for x in range(width + 1):
            v = test(x, y)
            if v is True or v is not False and v > 0:
                out.add((x, y))
    return out


def shore(width, height, shape, start, end, seed):
    """모양 밖 start~end 타일 사이의 띠. 군데군데 끊어진다. 물가, 낭떠러지, 바위 띠에 쓴다."""
    wave = wobble(seed)
    return where(width, height, lambda x, y: start <= -shape(x, y) <= end and wave(x, y) > -.35)


def patches(width, height, shape, deep, seed, more=0.0):
    """모양 안쪽 deep 타일보다 깊은 곳의 얼룩. 넓은 땅이 한 가지 색으로 밋밋하지 않게 한다. more 를 올리면 얼룩이 늘어난다."""
    wave = wobble(seed)
    return where(width, height, lambda x, y: shape(x, y) > deep and wave(x, y) + more > .1)


def paint(cli, layers):
    """[(지형 이름, 칸 집합)] 을 차례대로 그린다."""
    types = cli.terrain_types()
    for name, cells in layers:
        if name not in types:
            raise ValueError(f"이 타일셋에 없는 지형입니다: {name}. 있는 지형: {', '.join(types)}")
        # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
        cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                        if x % 2 == 0 and (x // 2 + y) % 2 == 0])
