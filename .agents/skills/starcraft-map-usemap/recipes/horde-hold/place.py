"""그려진 땅을 보고 건물, 상점, 병력 자리를 찾는다. 자리마다 같은 자리표에서 가장 가까운 곳을 쓴다."""
import math
from collections import deque

import scmap
from terrain import CORE, SIZE

UNPOWERED = {"Protoss Nexus", "Protoss Pylon"}


class NoRoom(Exception):
    """이 지형에는 놓을 수 없다. 다른 지형을 뽑아야 한다."""


def mix(a, b, t):
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _anchors(ground):
    """자리 1 의 자리표: (건물, 가운데 타일). 파일런을 먼저 놓아야 다른 건물에 전력이 닿는다."""
    main, side = ground.yards
    meet = ground.meet
    away = lambda yard: math.atan2(yard[1] - meet[1], yard[0] - meet[0])
    a, b = away(main), away(side)

    def at(yard, angle, out, right):
        return (yard[0] + math.cos(angle) * out - math.sin(angle) * right,
                yard[1] + math.sin(angle) * out + math.cos(angle) * right)
    return [("Protoss Pylon", at(main, a, 0, 3)), ("Protoss Pylon", at(side, b, 0, 0)),
            ("Protoss Pylon", at(main, a, -2, -3)),
            ("Protoss Nexus", at(main, a, 4, 0)), ("Protoss Gateway", at(main, a, -1, 0)),
            ("Protoss Robotics Facility", at(side, b, -1, 3)), ("Protoss Cybernetics Core", at(side, b, -1, -3)),
            ("Protoss Robotics Support Bay", at(side, b, 3, 2)), ("Protoss Forge", at(side, b, 3, -2)),
            ("Protoss Photon Cannon", mix(meet, main, .5)), ("Protoss Photon Cannon", mix(meet, side, .5))]


def open_ground(cli, ground):
    """신전에서 걸어서 갈 수 있는 타일. 언덕 위나 갇힌 땅은 빠진다."""
    walk = scmap.walk_grid(cli, ground.tileset, 0, 0, SIZE, SIZE)
    solid = [[all(walk[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4)) for x in range(SIZE)]
             for y in range(SIZE)]
    out, todo = {CORE}, deque([CORE])
    while todo:
        x, y = todo.popleft()
        for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= near[0] < SIZE and 0 <= near[1] < SIZE and near not in out and solid[near[1]][near[0]]:
                out.add(near)
                todo.append(near)
    return out


def settle(cli, ground, stats, shops):
    """자리마다 {buildings, troops, shops, desk}. 좌표는 가운데 타일이다."""
    tiles, grid = scmap.tileset_tiles(cli, ground.tileset), cli.tiles(0, 0, SIZE, SIZE)
    size = {s["name"]: (s["place_w"], s["place_h"]) for s in stats.values()}
    build = [[bool(tiles[t][1] and tiles[t][2]) for t in row] for row in grid]
    open_ = open_ground(cli, ground)
    taken = {(x, y) for x in range(CORE[0] - 3, CORE[0] + 3) for y in range(CORE[1] - 3, CORE[1] + 3)}
    if not all(build[y][x] for x, y in taken):
        raise NoRoom("신전 밑이 지을 수 없는 땅입니다")
    plan = {}

    def find(what, seat, spot, w, h, gap, road, fits=lambda x, y: True):
        """spot 에서 가까운 차례로 w x h 를 놓을 왼위 타일을 찾아 가운데를 돌려준다."""
        cx, cy = ground.spot(spot, seat)
        near = sorted((math.hypot(x + w / 2 - cx, y + h / 2 - cy), x, y)
                      for x in range(max(1, int(cx) - 11), min(SIZE - w - 1, int(cx) + 11))
                      for y in range(max(1, int(cy) - 11), min(SIZE - h - 1, int(cy) + 11)))
        for far, x, y in near:
            if far > 9:
                break
            cells = [(a, b) for a in range(x, x + w) for b in range(y, y + h)]
            around = [(a, b) for a in range(x - gap, x + w + gap) for b in range(y - gap, y + h + gap)]
            mid = (x + w / 2, y + h / 2)
            if (all(c in open_ and build[c[1]][c[0]] for c in cells) and not taken.intersection(around)
                    and ground.off_road(*ground.back(mid, seat)) > road and fits(*mid)):
                taken.update(cells)
                return mid
        raise NoRoom(f"{seat}번 자리에 {what} 놓을 곳이 없습니다")

    for seat in range(1, 5):
        mine = {"buildings": [], "troops": [], "shops": []}
        pylons = []
        for name, spot in _anchors(ground):
            def fits(x, y, name=name):
                return name in UNPOWERED or any(((x - a) / 8) ** 2 + ((y - b) / 5) ** 2 < .75 for a, b in pylons)
            mid = find(name, seat, spot, *size[name], 1, size[name][0] / 2 + 1.6, fits)
            mine["buildings"].append((name, *mid))
            if name == "Protoss Pylon":
                pylons.append(mid)
        front = mix(ground.meet, ground.way("upper"), .15), mix(ground.meet, ground.way("lower"), .15)
        for name, spot in (("Protoss Zealot", front[0]), ("Protoss Zealot", front[1]), ("Protoss Zealot", ground.meet),
                           ("Protoss Dragoon", mix(ground.meet, CORE, .15)), ("Protoss Dragoon", mix(ground.meet, CORE, .25)),
                           ("Protoss Probe", mix(ground.meet, CORE, .4)), ("Protoss Probe", mix(ground.meet, CORE, .5))):
            mine["troops"].append((name, *find(name, seat, spot, 1, 1, 1, -1)))
        plan[seat] = mine
    for seat in range(1, 5):      # 상점은 건물이 다 놓인 뒤에. 물건을 더해도 다른 자리는 그대로다
        mine, side = plan[seat], ground.yards[1]
        mine["desk"] = find("프로브 자리", seat, mix(ground.meet, CORE, .42), 2, 2, 0, -1)
        for _ in range(shops):
            mine["shops"].append(find("상점", seat, mix(side, CORE, .3), 3, 2, 1, 2.4))
    plan["lengths"] = road_lengths(ground, plan, size, open_)
    return plan


def road_lengths(ground, plan, size, open_):
    """건물을 다 놓은 뒤에도 두 갈래가 모두 세 타일 폭으로 신전까지 이어지는지 보고 길이를 잰다."""
    blocked = set()
    for mine in (plan[seat] for seat in range(1, 5)):
        for name, x, y in mine["buildings"]:
            w, h = size[name]
            left, top = round(x - w / 2), round(y - h / 2)
            blocked |= {(a, b) for a in range(left, left + w) for b in range(top, top + h)}
    free = open_ - blocked
    wide = {(x, y) for x, y in free if all((x + i, y + j) in free for i in (-1, 0, 1) for j in (-1, 0, 1))}
    lengths = {}
    for seat in range(1, 5):
        def flood(point):
            start = min(wide, key=lambda c: math.dist(c, point))
            far, todo = {start: 0}, deque([start])
            while todo:
                x, y = todo.popleft()
                for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if near in wide and near not in far:
                        far[near] = far[x, y] + 1
                        todo.append(near)
            return far
        core, nest = flood(CORE), min(wide, key=lambda c: math.dist(c, ground.spot(ground.nest, seat)))
        legs = []
        for name in ("upper", "lower"):
            way = min(wide, key=lambda c: math.dist(c, ground.spot(ground.way(name), seat)))
            from_nest = flood(nest)
            if way not in core or way not in from_nest:
                raise NoRoom(f"{seat}번 길이 막혔습니다")
            legs.append(core[way] + from_nest[way])
        lengths[seat] = tuple(legs)
    for i in (0, 1):
        legs = [n[i] for n in lengths.values()]
        if max(legs) - min(legs) > 8:
            raise NoRoom("자리마다 길 길이가 너무 다릅니다")
    if any(abs(a - b) > 14 for a, b in lengths.values()):
        raise NoRoom("한 갈래만 멀리 돌아갑니다")
    return lengths
