"""지형: 거점 방과 길을 거점 목록에서 그린다. 좌표는 타일이다.

거점의 자리(at)와 크기(r), 이어지는 거점(from)만 있으면 방과 길이 생기므로, 거점을 더하면
지형도 따라 늘어난다. 바닥은 붉은 흙, 본진은 모래, 벽은 바위 언덕이고 사이사이에 타르 구덩이가 있다.
"""
import math
import random

SIZE = 96
TILESET = 5                       # Desert
BASE = "High Dirt"
HOME = (23, 80)                   # 본진 한가운데
HOME_HALF = (20, 12.5)            # 본진의 가로·세로 반지름
PATH = 4.8                        # 길 폭의 절반


def rooms(sites):
    return {s["id"]: tuple(s["at"]) for s in sites}


def links(sites):
    """(출발, 도착, 휘는 정도). 앞선 거점이 없는 거점은 본진과 이어진다. 거점에 bow 를 적으면 그만큼 휜다."""
    at, out = rooms(sites), []
    for i, s in enumerate(sites):
        for j, before in enumerate(s["from"] or [None]):
            out.append((at[before] if before else HOME, at[s["id"]], s.get("bow", 4.5 if (i + j) % 2 else -4.5)))
    return out


def bend(a, b, amount):
    """두 점을 잇는 살짝 휜 길. 가운데를 옆으로 민다."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy) or 1
    m = ((a[0] + b[0]) / 2 - dy / n * amount, (a[1] + b[1]) / 2 + dx / n * amount)
    return [tuple((1 - t) ** 2 * p + 2 * t * (1 - t) * q + t * t * r for p, q, r in zip(a, m, b))
            for t in (i / 10 for i in range(11))]


def near(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def ripple(seed):
    rng = random.Random(seed)
    waves = [(rng.uniform(.12, .5), rng.uniform(.12, .5), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


def layers(sites, seed=3):
    """그릴 차례대로 (지형 이름, 칸 집합)."""
    edge, patch, ridge = ripple(seed), ripple(seed + 1), ripple(seed + 2)
    lines = [bend(*link) for link in links(sites)]
    out = {k: set() for k in ("floor", "sand", "mud", "rough", "crag", "tar_rim", "tar")}
    for y in range(SIZE + 1):
        for x in range(SIZE + 1):
            w = edge(x, y)
            # 벽까지 남은 거리. 양수면 걷는 땅이다. 본진은 모서리가 둥근 네모다
            qx, qy = abs(x - HOME[0]) - HOME_HALF[0] + 4, abs(y - HOME[1]) - HOME_HALF[1] + 4
            home = 4 - math.hypot(max(qx, 0), max(qy, 0)) - min(max(qx, qy), 0)
            gaps = [(s["r"] + 1.6 * w - math.hypot(x - s["at"][0], y - s["at"][1]), s) for s in sites]
            gap, site = max(gaps, key=lambda g: g[0])
            path = min(near(x, y, line) for line in lines)
            room = max(home + .8 * w, gap, PATH + .6 * w - path)
            border = min(x, y, SIZE - x, SIZE - y)
            if room > 0:
                out["floor"].add((x, y))
                if home > 2.5:
                    out["sand"].add((x, y))
                elif gap > 3.5:
                    out["mud"].add((x, y))
                elif room > 1.6 and patch(x, y) > .3 and home < -1 and gap < -1:
                    out["rough"].add((x, y))
            elif room < -7 and ridge(x, y) > .1:
                out["tar_rim"].add((x, y))
                if room < -9:
                    out["tar"].add((x, y))
            elif room < -3 and ridge(x, y) < -.05 and border >= 0:
                out["crag"].add((x, y))
    # 벽 위 무늬를 먼저 그린다. 나중에 그리면 이음매를 맞추느라 옆의 길을 덮어 막는다
    return [("High Sand Dunes", out["crag"]), ("High Crags", {c for c in out["crag"] if ridge(*c) < -.25}),
            ("Dirt", out["tar_rim"]), ("Tar", out["tar"]), ("Dirt", out["floor"]),
            ("Sand Dunes", out["sand"]), ("Dried Mud", out["mud"]), ("Rocky Ground", out["rough"])]


def draw(cli, sites, seed=3):
    types, strokes = cli.terrain_types(), []
    for name, cells in layers(sites, seed):
        # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
        strokes += [(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                    if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < SIZE and y < SIZE]
    cli.isom_batch(strokes)       # 한 번에 보낸다. 나눠 보내면 그때마다 맵을 열고 저장한다
