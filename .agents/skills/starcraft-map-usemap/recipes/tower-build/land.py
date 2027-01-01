"""땅을 칠하고, 다 칠한 타일에서 길과 짓는 자리를 다시 잰다.

칠하기(land.paint)는 두 가지를 섞어 쓴다. isom 은 절벽과 물가가 비스듬히 이어지는 자연스러운 땅, tile 은 네모로 딱 떨어지는 바닥과 얇은 벽이다.
isom 을 모두 칠한 다음 tile 을 차례로 덮는다. 좌표는 모두 타일이다.
"""
import collections
import heapq
import math
import random
import tempfile

import kit
from kit import RecipeError, scmap

SHAPES = "box [왼, 위, 오른, 아래] | line [[x, y], ...] 과 wide | oval [가운데 x, y, 반쪽 가로, 반쪽 세로]"
PAINT = """| 칸 | 뜻 |
|---|---|
| `isom` | 지형 이름. 경계가 저절로 이어진다. 너비 4타일보다 좁은 것은 뭉개진다 |
| `tile` | 지형 이름, 또는 `벽`(건물 앞면으로 된 얇은 벽. Badlands, Jungle, Desert, Ice, Twilight 만), 또는 `없음`(검은 칸) |
| `box` | [왼, 위, 오른, 아래]. 오른쪽과 아래 끝은 안 들어간다 |
| `line`, `wide` | 꺾은 선과 너비. tile 은 가로세로 선만 |
| `oval` | [가운데 x, 가운데 y, 반쪽 가로, 반쪽 세로] |
| `rim` | box 의 테두리만 이 두께로 |"""


def away(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def picks(op, square):
    """이 칠하기가 덮는 자리인가. square 면 네모로 딱 떨어지게 잰다."""
    if "box" in op:
        l, t, r, b = op["box"]
        rim = op.get("rim")
        half = .5 if square else 0
        inside = lambda x, y: l <= x + half and x + half <= r - (0 if square else 0) and t <= y + half <= b
        if not rim:
            return inside
        return lambda x, y: inside(x, y) and not (l + rim <= x + half <= r - rim and t + rim <= y + half <= b - rim)
    if "oval" in op:
        cx, cy, rx, ry = op["oval"]
        return lambda x, y: ((x + .5 * square - cx) / rx) ** 2 + ((y + .5 * square - cy) / ry) ** 2 <= 1
    line, half = op["line"], op["wide"] / 2
    if not square:
        return lambda x, y: away(x, y, line) <= half
    legs = [(min(a[0], b[0]) - half, min(a[1], b[1]) - half, max(a[0], b[0]) + half, max(a[1], b[1]) + half) for a, b in zip(line, line[1:])]
    return lambda x, y: any(l <= x + .5 <= r and t <= y + .5 <= b for l, t, r, b in legs)


def paint_wrong(d):
    """칠하기 전에 알 수 있는 잘못."""
    bad, table = [], scmap.terrain_types_table(d.tileset)
    land = d.d["land"]
    if land["base"] not in table:
        bad.append(f"land.base: {land['tileset']} 에 없는 지형입니다: {land['base']}. {', '.join(sorted(table))}")
    for i, op in enumerate(land["paint"], 1):
        at = f"land.paint[{i}]"
        if not isinstance(op, dict) or sum(k in op for k in ("isom", "tile")) != 1 or sum(k in op for k in ("box", "line", "oval")) != 1 or set(op) - {"isom", "tile", "box", "line", "wide", "oval", "rim", "note"}:
            bad.append(f"{at}: isom 이나 tile 하나, 그리고 {SHAPES} 가운데 하나를 적습니다")
            continue
        kind = op.get("isom") or op["tile"]
        if kind not in table and not ("tile" in op and kind in (kit.WALL, kit.VOID)):
            bad.append(f"{at}: {land['tileset']} 에 없는 지형입니다: {kind}. {', '.join(sorted(table))}")
        if kind == kit.WALL and d.tileset not in kit.WALLS:
            bad.append(f"{at}: {land['tileset']} 에는 얇은 벽 그림이 없습니다. 못 걷는 지형이나 '없음' 으로 막으세요")
        if "line" in op and (not isinstance(op.get("wide"), (int, float)) or len(op["line"]) < 2):
            bad.append(f"{at}: line 은 두 곳 넘게 적고 wide(너비)를 함께 적습니다")
        elif "line" in op and "tile" in op and any(a[0] != b[0] and a[1] != b[1] for a, b in zip(op["line"], op["line"][1:])):
            bad.append(f"{at}: tile 의 line 은 가로세로로만 꺾습니다. 비스듬한 길은 isom 으로 그리세요")
    return bad


def draw(d, path):
    """맵 파일을 만들고 땅을 칠한다."""
    bad = paint_wrong(d)
    if bad:
        raise RecipeError(groups={"땅": bad})
    land = d.d["land"]
    cli = scmap.new_map(path, d.wide, d.high, d.tileset, land["base"], melee=False, install=scmap.find_install())
    kinds, strokes = cli.terrain_types(), []
    spots = [(x, y) for y in range(d.high + 1) for x in range(0, d.wide + 1, 2) if (x // 2 + y) % 2 == 0]
    for op in land["paint"]:
        if "isom" in op:
            on = picks(op, False)
            strokes += [(x, y, kinds[op["isom"]], 1) for x, y in spots if on(x, y)]
    cli.isom_batch(strokes)
    scmap.settle_tile_variants(cli, d.tileset, land["seed"])
    tiles_ops = [op for op in land["paint"] if "tile" in op]
    if tiles_ops:
        lay(cli, d, tiles_ops)
    cli._tile_grid = None
    return cli


def lay(cli, d, ops):
    """네모 바닥과 얇은 벽. 바닥 그림은 가로 두 칸이 한 짝이라 같은 변종 번호를 쓴다."""
    grid, seed = cli.tiles(0, 0, d.wide, d.high), d.d["land"]["seed"]
    facts, table, wall = scmap.tileset_tiles(cli, d.tileset), scmap.terrain_types_table(d.tileset), set()
    pools = {}
    for op in ops:
        on, kind = picks(op, True), op["tile"]
        for y in range(d.high):
            for x in range(d.wide):
                if not on(x, y):
                    continue
                wall.discard((x, y))
                if kind == kit.VOID:
                    grid[y][x] = 0
                elif kind == kit.WALL:
                    wall.add((x, y))
                else:
                    left, right = table[kind]["groups"][:2]
                    pool = pools.setdefault(kind, scmap._pair_variants(facts, left, right))
                    rng = random.Random(f"{seed}:{x // 2}:{y}:{kind}")
                    plain = [v for v in pool if v < 5] or pool
                    grid[y][x] = (right if x % 2 else left) << 4 | rng.choice(plain if rng.random() < .95 else pool)
    if wall:
        faces = kit.WALLS[d.tileset]
        whole = lambda g, v: facts.get(g << 4 | v) and not facts[g << 4 | v][4]
        looks = [v for v in range(16) if whole(faces[0], v) and whole(faces[1], v) and facts.get(faces[2] << 4 | v) and facts.get(faces[3] << 4 | v)][:4]
        for x, y in wall:
            v = random.Random(f"{seed}:벽:{x // 2}").choice(looks)
            foot = (x, y + 1) not in wall and (x, y - 1) in wall
            grid[y][x] = faces[(2 if foot else 0) + x % 2] << 4 | v
    cli.paste_tiles(0, 0, grid)


# --- 재기 ---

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
    seen, todo = {start}, collections.deque([start])
    while todo:
        x, y = todo.popleft()
        for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if (a, b) not in seen and 0 <= b < len(room) and 0 <= a < len(room[0]) and room[b][a] > width:
                seen.add((a, b))
                todo.append((a, b))
    return seen


def far(area, start, goal):
    """area 안에서 start 에서 goal 까지 걷는 거리(타일). 없으면 None."""
    best, todo = {start: 0.0}, [(0.0, start)]
    while todo:
        d, at = heapq.heappop(todo)
        if at == goal:
            return d / 4
        if d > best[at]:
            continue
        x, y = at
        for a, b, c in ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)):
            to = (x + a, y + b)
            if to in area and d + c < best.get(to, 1e9):
                best[to] = d + c
                heapq.heappush(todo, (d + c, to))
    return None


def creep_reach(x, y):
    """(x, y) 를 가운데로 하는 콜로니가 크립을 까는 칸. 가로 10타일, 세로 6타일쯤의 타원이다(OpenBW 의 get_max_creep_bb)."""
    for ty in range(int(y) - 7, int(y) + 7):
        for tx in range(int(x) - 11, int(x) + 11):
            dx, dy = (tx + .5 - x) * 32, (ty + .5 - y) * 32
            if dx * dx * 25 + dy * dy * 64 <= 320 * 320 * 25:
                yield tx, ty


PSI = ((1,) * 8, (1,) * 8, (1,) * 7 + (0,), (1,) * 6 + (0, 0), (1, 1, 1, 0, 0, 0, 0, 0))


def powered(px, py, x, y):
    """(px, py) 의 파일런이 (x, y) 를 가운데로 하는 건물에 힘을 주나(OpenBW 의 psi_field_mask)."""
    dx, dy = int(abs(x - px)), int(abs(y - py))
    return dx < 8 and dy < 5 and bool(PSI[dy][dx])


class Ground:
    """다 칠한 땅. faults 에 고쳐야 할 것, notes 에 알려 줄 것이 말로 들어 있다."""

    def __init__(self, cli, d):
        self.d, self.faults, self.notes = d, [], []
        self.wide, self.high = d.wide, d.high
        self.tiles = cli.tiles(0, 0, d.wide, d.high)
        self.facts, self.kinds = scmap.tileset_tiles(cli, d.tileset), scmap.group_terrain_name(d.tileset)
        blank = (0, 0, 0, 0, 0)
        self.fact = [[self.facts.get(t, blank) for t in row] for row in self.tiles]
        self.grid = scmap.walk_grid(cli, d.tileset, 0, 0, d.wide, d.high)
        self.room = clearance(self.grid)
        self.free = {(x, y) for y in range(d.high) for x in range(d.wide) if self.fact[y][x][2] and self.fact[y][x][4] == 0xFFFF}
        if d.race == "저그":            # 크립은 못 짓는 땅에도, 그 바로 윗줄에도 안 퍼진다
            self.free = {(x, y) for x, y in self.free if y == d.high - 1 or self.fact[y + 1][x][2]}
        self.props = self._props()
        self._lanes()
        self._sites()
        self._shop()
        self._look()

    def snap(self, p, width, room=None, reach=6):
        room, (px, py) = room or self.room, (p[0] * 4, p[1] * 4)
        best = None
        for y in range(max(0, int(py) - reach), min(self.high * 4, int(py) + reach + 1)):
            for x in range(max(0, int(px) - reach), min(self.wide * 4, int(px) + reach + 1)):
                if room[y][x] > width and (best is None or math.dist((x, y), (px, py)) < math.dist(best, (px, py))):
                    best = (x, y)
        return best

    def _props(self):
        """미리 놓는 건물이 차지하는 칸: {칸: 무엇}."""
        out = {}
        for number, x, y, _owner in fixtures(self.d):
            s = kit.stats()[number]
            w, h = max(1, s["place_w"]), max(1, s["place_h"])
            for ty in range(round(y - h / 2), round(y - h / 2) + h):
                for tx in range(round(x - w / 2), round(x - w / 2) + w):
                    if not (0 <= tx < self.wide and 0 <= ty < self.high):
                        self.faults.append(f"{kit.name(number)} ({x}, {y}) 이 맵 밖으로 나갑니다")
                        break
                    if (tx, ty) in out:
                        self.faults.append(f"{kit.name(number)} ({x}, {y}) 이 {out[tx, ty]} 과 겹칩니다. land.shed 나 seats[].labs, land.creep 을 넓히거나 옮기세요")
                        break
                    if not self.fact[ty][tx][4]:
                        self.faults.append(f"{kit.name(number)} ({x}, {y}) 이 못 걷는 땅에 걸립니다")
                        break
                    out[tx, ty] = kit.name(number)
                else:
                    continue
                break
        return out

    def _lanes(self):
        """길 위에 짓는 맵은 길의 너비가 정말 짓는 땅인지, 길과 짓는 땅을 나누는 맵은 짓는 땅을 다 막아도 길이 이어지는지 본다."""
        d = self.d
        walkers = [f["body"] for f in d.foes.values() if not f["flies"]]
        body = max(walkers, default=0)
        shut = [row[:] for row in self.grid]
        for x, y in (self.free if d.sealed else set()) | set(self.props):
            for my in range(4):
                shut[y * 4 + my][x * 4:x * 4 + 4] = [0] * 4
        room = clearance(shut)
        self.lines, self.road = [], set()
        for i, lane in enumerate(d.lanes, 1):
            stops = lane["path"] + ([lane["path"][0]] if lane["loop"] else [])
            self.lines.append(stops)
            if not walkers:
                if not d.apart:
                    self._planted(i, lane, stops)
                continue
            at = [self.snap(p, body, room, int(lane["wide"] * 2 + 4) if d.edge else 6) for p in stops]      # 띠를 남기는 맵은 꺾이는 곳 옆의 띠에서 잰다
            for n, (p, s) in enumerate(zip(stops, at), 1):
                if s is None:
                    x, y = int(p[0]), int(p[1])
                    self.faults.append(f"lanes[{i}].path 의 {n}번째 {p}: 가까이에 {'지을 수 없으면서 ' if d.sealed else ''}가장 큰 적이 설 만한 땅이 없습니다. 여기는 {self.kinds.get(self.tiles[y][x] >> 4, '경계나 벽')} 입니다. "
                                       + ("길은 걷지만 못 짓는 지형으로 너비 3타일 넘게 까세요" if d.apart else "land.edge 만큼 길 양옆을 걷지만 못 짓는 지형으로 까세요" if d.edge else "길을 넓히거나 미리 놓은 건물을 치우세요"))
            if None in at:
                continue
            area = flood(room, at[0], body)
            self.road |= {(x // 4, y // 4) for x, y in area}
            for n, (a, b) in enumerate(zip(at, at[1:]), 1):
                if b not in area:
                    self.faults.append(f"lanes[{i}].path: {n}번째 {stops[n - 1]} 에서 {n + 1}번째 {stops[n]} 까지, " + (f"짓는 땅을 모두 포탑으로 채우면 길이 막힙니다. 못 짓는 땅을 너비 {(2 * body + 1) / 4 + .5:.1f}타일 넘게 이으세요" if d.sealed else "걸어서 이어지지 않습니다"))
                    break
                went, line = far(area, a, b), math.dist(stops[n - 1], stops[n])
                if went > line * 1.3 + 4 and not d.edge:       # 띠만 따라가면 멀리 돈다. 실제로는 길 한가운데로 걷는다
                    self.faults.append(f"lanes[{i}].path: {stops[n - 1]} 에서 {stops[n]} 까지 곧게는 {line:.0f}타일인데 길을 따라 걸으면 {went:.0f}타일입니다. 꺾이는 곳을 빠짐없이 적으세요")
            if not d.apart:
                self._planted(i, lane, stops)
        # 자기 길마다 조건이 비슷해야 한다
        own = [sum(math.dist(a, b) for a, b in zip(s, s[1:])) for s, l in zip(self.lines, d.lanes) if "seat" in l]
        if d.rules["open"] == "자기 길" and own and max(own) > min(own) * 1.25:
            self.faults.append(f"lanes: 자리마다 길 길이가 {min(own):.0f}~{max(own):.0f}타일로 많이 다릅니다. 앉은 자리에 따라 난이도가 갈리니 25% 안으로 맞추세요")

    def _planted(self, i, lane, stops):
        """길 위에 짓는 맵: 적이 걷는 너비가 그대로 짓는 땅인가, 나오는 곳과 지키는 곳은 못 짓는 땅인가."""
        from script import DOOR
        half, on, all_ = lane["wide"] / 2 - self.d.edge, 0, 0
        seen = set()
        for a, b in zip(stops, stops[1:]):
            n = max(1, round(math.dist(a, b)))
            ux, uy = (b[0] - a[0]) / math.dist(a, b), (b[1] - a[1]) / math.dist(a, b)
            for k in range(n + 1):
                for s in range(-int(half), int(half) + 1):
                    x, y = a[0] + (b[0] - a[0]) * k / n - uy * s, a[1] + (b[1] - a[1]) * k / n + ux * s
                    if min(math.dist((x, y), e) for e in (stops[0], stops[-1])) > DOOR + 4:
                        seen.add((int(x), int(y)))
        all_ = [c for c in seen if 0 <= c[0] < self.wide and 0 <= c[1] < self.high]
        on = sum(c in self.free for c in all_) / max(1, len(all_))
        self.planted = min(getattr(self, "planted", 1), on)
        if on < .75:
            self.faults.append(f"lanes[{i}]: 길 너비 {2 * half:g} 가운데 {on:.0%} 에만 지을 수 있습니다. 적이 지나가는 길이 곧 포탑을 짓는 땅이어야 합니다. 길을 짓는 지형으로 너비만큼 까세요(75% 넘게)")
        for p, what in ((stops[0], "적이 나오는 곳"), (stops[-1], "적이 가는 끝")):
            cells = {(int(p[0]) + x, int(p[1]) + y) for x in range(-DOOR, DOOR) for y in range(-DOOR, DOOR)}
            if not lane["loop"] and len(cells & self.free) > len(cells) * .1:
                self.faults.append(f"lanes[{i}].path {p}: {what}에 포탑을 지을 수 있습니다. 둘레 {DOOR}타일은 못 짓는 지형으로 까세요")

    def _sites(self):
        """자리마다 포탑을 지을 수 있는 곳(왼쪽 위 칸)."""
        d, starts = self.d, []
        self.spots, self.first, self.seen_by = [], [], []
        creep = set()
        if d.race == "저그":
            for x, y in d.d["land"]["creep"]:
                h = self.fact[min(self.high - 1, int(y))][min(self.wide - 1, int(x))][0]
                creep |= {c for c in creep_reach(x, y) if c in self.free and self.fact[c[1]][c[0]][0] == h}
        for p, seat in enumerate(d.seats, 1):
            at = self.snap(seat["at"], 2)
            if at is None:
                self.faults.append(f"seats[{p}].at {seat['at']}: 일꾼이 설 수 없습니다")
                self.spots.append([])
                self.first.append(0)
                self.seen_by.append(set())
                continue
            walk = flood(self.room, at, 1)
            near = {(x // 4 + a, y // 4 + b) for x, y in walk for a in (-1, 0, 1) for b in (-1, 0, 1)}
            starts.append(walk)
            self.seen_by.append({(x // 4, y // 4) for x, y in walk})
            first = self._anchors(creep if d.race == "저그" else self.free, near)
            grown = set(creep)
            if d.race == "저그":            # 지은 콜로니와 성큰도 크립을 넓힌다. 끝까지 넓힌 땅을 짓는 자리로 본다
                todo, done = list(first), set()
                while todo:
                    x, y = todo.pop()
                    if (x // 4, y // 3) in done:
                        continue
                    done.add((x // 4, y // 3))
                    h = self.fact[y][x][0]
                    new = {c for c in creep_reach(x + 1, y + 1) if c in self.free and self.fact[c[1]][c[0]][0] == h} - grown
                    grown |= new
                    todo += [c for c in new if c in near]
            spots = self._anchors(grown if d.race == "저그" else self.free, near)
            if d.race == "프로토스" and not d.eud and not d.d["builder"].get("pylon"):      # 미리 놓은 파일런의 힘이 닿는 곳만
                mine = [v[:2] for v in d.d["land"].get("pylons", []) if v[2] == p]
                spots = [(x, y) for x, y in spots if any(powered(*v, x + 1, y + 1) for v in mine)]
            self.first.append(len(self._pack(first)))
            self.spots.append(spots)
            need = 6 if d.race == "저그" else 0
            if len(self._pack(spots)) < 12:
                self.faults.append(f"seats[{p}]: 여기서 걸어가 포탑을 지을 자리가 {len(self._pack(spots))}곳뿐입니다. 짓는 땅을 넓히세요(12곳 넘게)")
            elif self.first[-1] < need:
                self.faults.append(f"seats[{p}]: 처음 크립 위에 지을 자리가 {self.first[-1]}곳뿐입니다. land.creep 을 짓는 땅 가까이에 더 놓으세요(6곳 넘게)")
        self.walk = starts

    def _anchors(self, cells, near):
        return sorted((x, y) for x, y in cells if (x, y) in near and all(c in cells and c not in self.props for c in ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))))

    @staticmethod
    def _pack(spots):
        """서로 안 겹치게 고른 자리."""
        out, used = [], set()
        for x, y in spots:
            foot = {(x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)}
            if not foot & used:
                used |= foot
                out.append((x, y))
        return out

    def _shop(self):
        d = self.d
        self.shop_cells = set()
        room = [row[:] for row in self.grid]           # 값 미네랄은 길을 막는다. 막은 채로도 비콘에 갈 수 있어야 한다
        tags = [kit.tag_spot(r, p) for r in d.rooms for g, p in zip(d.goods, r["pads"]) if g["cost"]]
        for x, y in tags:
            for my in range(int(y - .5) * 4, int(y - .5) * 4 + 4):
                room[my][(x - 1) * 4:(x + 1) * 4] = [0] * 8
        room = clearance(room)
        for i, r in enumerate(d.rooms, 1):
            at = self.snap(r["wait"], 2, room)
            if at is None:
                self.faults.append(f"shop.rooms[{i}].wait {r['wait']}: 설 수 없는 땅입니다")
                continue
            walk = flood(room, at, 1)
            self.shop_cells |= {(x // 4, y // 4) for x, y in walk}
            for j, p in enumerate(r["pads"], 1):
                spot = self.snap(p, 1, room)
                if spot is None or spot not in walk:
                    self.faults.append(f"shop.rooms[{i}].pads[{j}] {p}: wait 에서 걸어갈 수 없습니다")
            for g, p in zip(d.goods, r["pads"]):
                if g["cost"] and (abs(r["price"][0]) < 2.4 and abs(r["price"][1]) < 1.4 or abs(r["price"][0]) > 5 or abs(r["price"][1]) > 5):
                    self.faults.append(f"shop.rooms[{i}].price {r['price']}: 값 미네랄이 비콘을 덮거나 너무 멉니다. 비콘에서 가로 2.5칸이나 세로 1.5칸 넘게, 5칸 안에 두세요")
                    break
            everyone = [r["wait"], *r["pads"]]
            for a in range(len(everyone)):
                for b in range(a + 1, len(everyone)):
                    if abs(everyone[a][0] - everyone[b][0]) < 4 and abs(everyone[a][1] - everyone[b][1]) < 3:
                        self.faults.append(f"shop.rooms[{i}]: {everyone[a]} 와 {everyone[b]} 가 너무 붙었습니다. 가로 4칸이나 세로 3칸 넘게 띄우세요")
            if any(set(walk) & set(s) for s in self.walk):
                self.notes.append(f"shop.rooms[{i}]: 상점과 짓는 땅이 걸어서 이어집니다. 일부러 그런 것이 아니면 사이를 막으세요")

        for i, r in enumerate(d.stack["places"] if d.stack else [], 1):
            at = self.snap(r["wait"], 2)
            walk = flood(self.room, at, 1) if at else set()
            self.shop_cells |= {(x // 4, y // 4) for x, y in walk}
            for k in ("off", "on"):
                if self.snap(r[k], 1) not in walk:
                    self.faults.append(f"options.stack.places[{i}].{k} {r[k]}: wait 에서 걸어갈 수 없습니다")
                if abs(r[k][0] - r["wait"][0]) < 3.1 and abs(r[k][1] - r["wait"][1]) < 2.6:
                    self.faults.append(f"options.stack.places[{i}].{k} {r[k]}: wait 에 선 유닛이 비콘을 밟습니다. 가로 3.1칸이나 세로 2.6칸 넘게 떼세요")
                if math.dist(r[k], r["wait"]) > 5:
                    self.faults.append(f"options.stack.places[{i}].{k} {r[k]}: wait 에서 너무 멉니다. 자주 오가는 곳이니 5칸 안에 두세요")
                near = min((math.dist(r[k], (x + 1, y + 1)) for s in self.spots for x, y in s), default=99)
                if near < kit.stats()[194]["sight"] + 1.5:      # 시야를 꺼도 비콘 둘레는 보인다. 보이는 칸에는 안 겹친다
                    self.faults.append(f"options.stack.places[{i}].{k} {r[k]}: 포토 짓는 땅에서 {near:.0f}칸입니다. 시야를 꺼도 비콘 둘레 8칸은 보여서 거기에는 못 겹칩니다. 더 떼세요")

    def _look(self):
        count = collections.Counter(self.kinds.get(t >> 4) or ("없음" if not t >> 4 else "경계와 두대드") for row in self.tiles for t in row)
        area = self.wide * self.high
        self.look = {k: n / area for k, n in count.most_common()}
        busy = self.road | self.shop_cells | set().union(*(set(s) for s in self.seen_by), set())
        empty = 1 - len(busy) / area
        if self.look and max(self.look.values()) > .7:
            self.notes.append(f"한 지형({max(self.look, key=self.look.get)})이 땅의 {max(self.look.values()):.0%} 입니다. 밋밋하지 않은지 그림으로 보세요")
        if empty > .6:
            self.notes.append(f"쓰지 않는 땅이 {empty:.0%} 입니다. 맵을 줄이거나 길과 자리를 키우는 것을 생각해 보세요")


def fixtures(d):
    """처음부터 놓이는 건물: (번호, 가운데 x, y, 주인). 버튼을 열어 주는 건물, 강화 건물, 콜로니, 파일런."""
    out, land = [], d.d["land"]
    for x, y in land.get("creep", []):
        out.append((kit.COLONY, x, y, 8))
    for x, y, who in land.get("pylons", []):
        out.append((kit.PYLON, x, y, who))
    for x, y in d.hearts["at"] if d.hearts else []:
        out.append((d.hearts["id"], x, y, 12))
    if d.need:
        l, t, r, _b = land["shed"]
        x, y, tall = l, t, 0
        for p in range(1, d.people + 1):
            for n in d.need:
                w, h = kit.stats()[n]["place_w"], kit.stats()[n]["place_h"]
                if x + w > r:
                    x, y, tall = l, y + tall, 0
                out.append((n, x + w / 2, y + h / 2, p))
                x, tall = x + w, max(tall, h)
    for p, seat in enumerate(d.seats, 1):
        if d.d.get("upgrades"):
            x, y = seat["labs"]
            ups, power = [u["id"] for u in d.d["upgrades"]], None
            for house in [*dict.fromkeys(kit.LABS[n][1] for n in ups), *dict.fromkeys(kit.REQUIRED[n] for n in ups)]:      # 강화 건물 옆에 2단계부터 찾는 건물까지 한 줄로
                w, h = kit.stats()[house]["place_w"], kit.stats()[house]["place_h"]
                out.append((house, x + w / 2, y + h / 2, p))
                if house in kit.POWERED and not (power and powered(*power, x + w / 2, y + h / 2)):
                    power = (x + w + 2, y + 1)
                    out.append((kit.PYLON, *power, p))
                    x += 3
                x += w + 1
    return out


def scatter(cli, ground, want, keep):
    """아무도 쓰지 않는 땅에 그 땅에 맞는 나무와 바위를 놓는다."""
    rng, pool, d = random.Random(ground.d.d["land"]["seed"]), {}, ground.d
    for row in cli.doodad_catalogue():
        if row["w"] * row["h"] <= 16:
            pool.setdefault(row["kind"], []).append(row)
    used, rows = set(keep), []
    for _ in range(want * 60):
        if len(rows) >= want:
            break
        x, y = rng.randrange(0, d.wide - 1), rng.randrange(0, d.high - 1)
        kind = ground.kinds.get(ground.tiles[y][x] >> 4)
        if kind not in pool:
            continue
        k = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(k["w"]) for j in range(k["h"])}
        if cells & used or any(b >= d.high or a >= d.wide or ground.kinds.get(ground.tiles[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + k['w'] * 16} {y * 32 + k['h'] * 16} {k['id']} 0 1")
        used |= cells
    if rows:
        with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
            f.write(f"splash-objects 1\n{d.wide} {d.high}\n" + "\n".join(rows) + "\n")
            f.flush()
            cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli._tile_grid = None
    return len(rows)


def build(d, path):
    """땅을 칠하고 재고, 남는 땅에 장식을 놓은 다음 다시 잰다."""
    cli = draw(d, path)
    ground = Ground(cli, d)
    want = d.d["land"]["doodads"]
    if want and not ground.faults:
        busy = ground.road | ground.shop_cells | set(ground.props) | set().union(*(set(s) for s in ground.seen_by), set())
        busy |= {(int(x) + a, int(y) + b) for _u, x, y in d.d["land"].get("decor", []) for a in range(-2, 3) for b in range(-2, 3)}
        keep = {(x + a, y + b) for x, y in busy for a in (-1, 0, 1) for b in (-1, 0, 1)}
        if scatter(cli, ground, want, keep):
            again = Ground(cli, d)
            again.faults = ["land.doodads: 장식을 놓은 뒤 달라졌습니다. " + w for w in again.faults]
            ground = again
    return cli, ground
