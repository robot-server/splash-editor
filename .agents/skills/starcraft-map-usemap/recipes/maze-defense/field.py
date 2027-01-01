"""지형을 재는 곳. 설계가 그린 실제 타일을 읽어 길, 유닛이 서는 터, 코인을 놓는 뜰을 찾는다.

좌표를 설계에서 받아 적지 않고 타일에서 다시 재므로, 그림만 그럴듯하고 길이 막힌 맵은 여기서 걸린다.
칸은 타일(32픽셀)이고, 미니는 타일을 가로세로 넷으로 나눈 것이다.
"""
import heapq
import math
import random
import tempfile
from collections import Counter, deque

import scmap

NEAR = 2                      # 자리에서 이만큼(미니) 안에 닿으면 된다


def clearance(grid):
    """미니타일마다 가장 가까운 막힌 곳까지의 거리(체비쇼프). 0 이면 못 걷는다."""
    high, wide = len(grid), len(grid[0])
    out = [[0] * (wide + 2) for _ in range(high + 2)]
    for y in range(1, high + 1):
        up, row, src = out[y - 1], out[y], grid[y - 1]
        for x in range(1, wide + 1):
            if src[x - 1]:
                row[x] = 1 + min(up[x - 1], up[x], up[x + 1], row[x - 1])
    for y in range(high, 0, -1):
        down, row = out[y + 1], out[y]
        for x in range(wide, 0, -1):
            if row[x]:
                row[x] = min(row[x], 1 + min(down[x - 1], down[x], down[x + 1], row[x + 1]))
    return [row[1:-1] for row in out[1:-1]]


def flood(room, start, width):
    """몸 반쪽이 width 인 유닛이 갈 수 있는 미니타일."""
    x, y = start
    if not (0 <= y < len(room) and 0 <= x < len(room[0])) or room[y][x] <= width:
        return set()
    seen, todo = {start}, deque([start])
    while todo:
        x, y = todo.popleft()
        for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if (a, b) not in seen and 0 <= b < len(room) and 0 <= a < len(room[0]) and room[b][a] > width:
                seen.add((a, b))
                todo.append((a, b))
    return seen


def walk(area, start, goal):
    """area 안에서 가장 짧은 길을 미니타일 목록으로. 없으면 빈 목록과 목적지에 가장 가까이 간 곳."""
    far, back, todo = {start: 0.0}, {}, [(0.0, start)]
    while todo:
        d, at = heapq.heappop(todo)
        if at == goal:
            break
        if d > far[at]:
            continue
        x, y = at
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                to = (x + a, y + b)
                if (a or b) and to in area and (x + a, y) in area and (x, y + b) in area:
                    n = d + (1.4142 if a and b else 1)
                    if n < far.get(to, 1e9):
                        far[to], back[to] = n, at
                        heapq.heappush(todo, (n, to))
    if goal not in far:
        return []
    line = [goal]
    while line[-1] != start:
        line.append(back[line[-1]])
    return line[::-1]


def turns(line):
    """크게 꺾이는 곳의 수. 3타일 앞뒤의 방향이 45도 넘게 달라지면 한 번으로 센다."""
    step, count, wait = 12, 0, 0
    for i in range(step, len(line) - step):
        wait -= 1
        (ax, ay), (bx, by), (cx, cy) = line[i - step], line[i], line[i + step]
        a, b = math.atan2(by - ay, bx - ax), math.atan2(cy - by, cx - bx)
        if wait <= 0 and abs((b - a + math.pi) % (2 * math.pi) - math.pi) > math.pi / 4:
            count, wait = count + 1, step
    return count


class Field:
    """맵 한 장의 땅. faults 에는 고쳐야 할 것이 말로 들어 있다."""

    def __init__(self, cli, design):
        self.wide, self.high, self.tileset = design.wide, design.high, design.tileset
        self.tiles = cli.tiles(0, 0, self.wide, self.high)
        self.grid = scmap.walk_grid(cli, self.tileset, 0, 0, self.wide, self.high)
        self.room = clearance(self.grid)
        self.props = scmap.tileset_tiles(cli, self.tileset)
        self.kinds = scmap.group_terrain_name(self.tileset)
        self.faults, self.notes, self.lines, self.courts, self.roads = [], [], [], [], []      # lines 는 레인마다 입구 수만큼의 길
        self.body = max(f["wide"] for f in design.foes.values())
        self._lanes(design)
        self._hall(design)

    def snap(self, point, width):
        """자리에 가장 가까운, 그 몸이 설 수 있는 미니타일. 가까이에 없으면 None."""
        x, y = int(point[0] * 4), int(point[1] * 4)
        best = None
        for b in range(max(0, y - NEAR), min(self.high * 4, y + NEAR + 1)):
            for a in range(max(0, x - NEAR), min(self.wide * 4, x + NEAR + 1)):
                if self.room[b][a] > width and (best is None or math.dist((a, b), (x, y)) < math.dist(best, (x, y))):
                    best = (a, b)
        return best

    def tight(self, start, goal, road):
        """길이 끊긴 자리. 몸이 더 작다면 지나갈 길을 찾아, 갈 수 있던 땅에서 처음으로 한 칸 넘게 벗어나는 곳을 돌려준다."""
        for width in range(self.body - 1, -1, -1):
            for at in walk(flood(self.room, start, width), start, goal):
                if not any((at[0] + a, at[1] + b) in road for a in range(-4, 5) for b in range(-4, 5)):
                    return at
        far = flood(self.room, goal, 0)              # 아예 이어지지 않으면 두 땅이 가장 가까운 곳
        edge = [c for c in flood(self.room, start, 0) if self.room[c[1]][c[0]] == 1]
        return min(edge, key=lambda c: min((abs(c[0] - a) + abs(c[1] - b) for a, b in far), default=0))

    def level(self, cells):
        """밟는 칸들의 높이 가운데 가장 많은 것."""
        return Counter(self.props.get(self.tiles[y][x], (0,))[0] for x, y in cells).most_common(1)[0][0]

    def _lanes(self, design):
        grounds, open_courts = [], []
        for i, lane in enumerate(design.lanes, 1):
            who, gates = f"{i}번 레인", design.gates(lane)
            starts = [self.snap(at, self.body) for at in gates]
            start, goal, home = starts[0], self.snap(lane["exit"], self.body), self.snap(lane["court"], 1)
            for spot, at, what in [*zip(starts, gates, ["적이 나오는 자리"] * len(gates)), (goal, lane["exit"], "출구"), (home, lane["court"], "유닛이 나오는 자리")]:
                if spot is None:
                    self.faults.append(f"{who}: {what} {at} 에 설 수 없습니다. 걷는 땅의 가운데로 옮기거나 길을 넓히세요")
            if None in (*starts, goal, home):
                self.lines.append([])
                self.courts.append(set())
                self.roads.append(set())
                grounds.append(set())
                open_courts.append(set())
                continue
            road = flood(self.room, start, self.body)
            routes = [walk(road, at, goal) if at in road else [] for at in starts]
            for at, one in zip(starts, routes):
                if not one:
                    x, y = self.tight(at, goal, flood(self.room, at, self.body))
                    self.faults.append(f"{who}: 길이 끊겼습니다. 가장 큰 적이 ({x / 4:.0f}, {y / 4:.0f}) 를 지나지 못합니다. 그 자리를 "
                                       f"{(2 * self.body + 1) / 4:.2f}타일보다 넓게 트세요")
            line = [c for one in routes for c in one] if all(routes) else []
            ground, court = flood(self.room, start, 0), flood(self.room, home, 0)
            if ground & court:
                self.faults.append(f"{who}: 유닛이 서는 터와 적의 길이 걸어서 이어집니다. 사이를 못 걷는 땅으로 막으세요")
            stand = Counter((x // 4, y // 4) for x, y in flood(self.room, home, 1))
            cells = {c for c, n in stand.items() if n >= 8}
            if line and cells and self.level(cells) < self.level({(x // 4, y // 4) for x, y in line}):
                self.notes.append(f"{who}: 터가 길보다 낮습니다. 올려 쏘면 절반 가까이 빗나가니 터를 같은 높이나 더 높은 땅에 두세요")
            self.lines.append([[(x / 4 + .125, y / 4 + .125) for x, y in one] for one in routes] if line else [])
            self.courts.append(cells)
            self.roads.append({(x // 4, y // 4) for x, y in ground})
            grounds.append(ground)
            open_courts.append(court)
        for i in range(len(design.lanes)):
            for j in range(i + 1, len(design.lanes)):
                if grounds[i] & (grounds[j] | open_courts[j]) or open_courts[i] & (grounds[j] | open_courts[j]):
                    self.faults.append(f"{i + 1}번 레인과 {j + 1}번 레인이 이어집니다. 사이를 못 걷는 땅으로 막으세요")
        self.blocked = set().union(*grounds, *open_courts) if grounds else set()

    def _hall(self, design):
        start = self.snap(design.hall["coins"], 1)
        self.hall = set()
        if start is None:
            self.faults.append(f"코인이 나오는 자리 {design.hall['coins']} 에 설 수 없습니다")
            return
        hall = flood(self.room, start, 1)
        self.hall = {(x // 4, y // 4) for x, y in hall}
        if flood(self.room, start, 0) & self.blocked:
            self.faults.append("코인을 놓는 뜰이 길이나 터와 걸어서 이어집니다. 사이를 막으세요")
        for what, at in [("시작 발판", design.hall["start"])] + [(f"{i}번 발판", p["at"]) for i, p in enumerate(design.pads, 1)]:
            if self.snap(at, 1) not in hall:
                self.faults.append(f"{what} {at} 에 코인이 걸어갈 수 없습니다. 뜰 안으로 옮기세요")
        for number, x, y, wide, high in design.buildings():
            for cy in range(math.floor(y), math.ceil(y + high)):
                for cx in range(math.floor(x), math.ceil(x + wide)):
                    if not (0 <= cx < self.wide and 0 <= cy < self.high) or not self.grid[cy * 4 + 1][cx * 4 + 1]:
                        self.faults.append(f"업그레이드 건물({number})이 ({cx}, {cy}) 의 못 걷는 땅에 걸립니다. "
                                           f"lanes[].yard 나 lanes[].needs 를 옮기거나 자리를 넓히세요. 지금 유닛은 업그레이드 계열이 {len(design.labs)}가지라 레인마다 건물이 그만큼 늘어섭니다")
                        return

    def look(self):
        """땅의 생김새를 숫자로: 1% 넘게 쓴 지형 묶음 수, 가장 넓은 묶음의 몫, 검은 칸의 몫."""
        count = Counter(t >> 4 for row in self.tiles for t in row)
        area = self.wide * self.high
        names = Counter()
        for group, n in count.items():
            names[self.kinds.get(group) or group] += n
        return {"groups": sum(n > area / 100 for n in count.values()), "most": max(names.values()) / area,
                "black": sum(n for g, n in count.items() if g == 0) / area}


def scatter(cli, field, want, keep, seed=4, biggest=16):
    """아무도 쓰지 않는 땅에 그 땅에 맞는 나무와 바위를 놓는다. 길·터·뜰·건물 자리는 비워 둔다."""
    rng, pool = random.Random(seed), {}
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= biggest:
            pool.setdefault(d["kind"], []).append(d)
    used, rows = set(keep), []
    for _ in range(want * 80):
        if len(rows) >= want:
            break
        x, y = rng.randrange(0, field.wide - 1), rng.randrange(0, field.high - 1)
        kind = field.kinds.get(field.tiles[y][x] >> 4)
        if kind not in pool:
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & used or any(b >= field.high or a >= field.wide or field.kinds.get(field.tiles[b][a] >> 4) != kind
                               for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= cells
    if not rows:
        return 0
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{field.wide} {field.high}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None
    return len(rows)
