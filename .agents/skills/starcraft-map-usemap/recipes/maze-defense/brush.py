"""설계의 map.py 가 가져다 쓰는 지형 붓. 타일을 하나하나 지어내지 않고 이 함수들을 골라 섞는다.

    from brush import Land
    def draw(cli, design):
        land = Land(cli, design)
        land.paint("High Dirt", land.near(ROAD, 9))       # 언덕을 넓게 깔고
        land.paint("Snow", land.near(ROAD, 1.3))          # 길을 마지막에 판다
        land.done()

좌표의 단위는 모두 타일이다. paint 는 차례대로 덮어쓴다. ISOM 은 마름모 하나가 가로 4칸, 세로 2칸쯤이라 가장자리가 비스듬해진다.
"""
import math


def away(x, y, line):
    """꺾은 선까지의 거리."""
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


class Land:
    def __init__(self, cli, design):
        self.cli, self.wide, self.high = cli, design.wide, design.high
        # ISOM 마름모의 중심. x 는 짝수이고 x/2+y 도 짝수다
        self.spots = [(x, y) for y in range(self.high + 1) for x in range(0, self.wide + 1, 2) if (x // 2 + y) % 2 == 0]
        self.kinds, self.cells = cli.terrain_types(), []

    # --- 고르기: 마름모 중심의 목록을 돌려준다. 여러 개를 + 로 더해도 된다 ---

    def near(self, line, width, fold=None):
        """꺾은 선에서 width 타일 안. 길·언덕·도랑에 쓴다. 걷는 폭은 1.3 이면 4~6칸이다.

        fold 는 맵의 자리를 레인 안의 자리로 접는 함수다. 레인 하나만 정하고 뒤집거나 옮겨 쓸 때 준다."""
        return [c for c in self.spots if away(*(fold(*c) if fold else c), line) <= width]

    def beyond(self, line, width, fold=None):
        """꺾은 선에서 width 타일보다 먼 곳. 길을 뺀 나머지 언덕에 쓴다."""
        return [c for c in self.spots if away(*(fold(*c) if fold else c), line) >= width]

    def box(self, x0, y0, x1, y1):
        """네모. 뜰이나 방에 쓴다."""
        return [(x, y) for x, y in self.spots if x0 <= x <= x1 and y0 <= y <= y1]

    def ovals(self, shapes, less=0):
        """타원들 [(가운데 x, y, 반쪽 가로, 반쪽 세로)]. less 만큼 줄여 한 겹 안쪽을 칠한다. 물가·섬·웅덩이에 쓴다."""
        return [(x, y) for x, y in self.spots if any(
            ((x - a) / max(.1, rx - less)) ** 2 + ((y - b) / max(.1, ry - less * .6)) ** 2 <= 1 for a, b, rx, ry in shapes)]

    # --- 칠하기 ---

    def paint(self, kind, cells):
        """바닥 이름(NOTES.md 의 바닥 표)으로 칠한다. 뒤에 칠한 것이 위로 온다."""
        if kind not in self.kinds:
            raise ValueError(f"이 타일셋에 없는 바닥입니다: {kind}. {', '.join(sorted(self.kinds))}")
        self.cells += [(x, y, self.kinds[kind], 1) for x, y in cells if 0 <= x <= self.wide and 0 <= y <= self.high]

    def done(self):
        """칠한 것을 맵에 한꺼번에 넣는다. 벽은 이 뒤에 세운다."""
        self.cli.isom_batch(self.cells)
        self.cells = []

    def walls(self, tiles, lines, corners=((0, 0),)):
        """한 칸짜리 벽을 세운다. tiles 는 못 걷는 타일 번호들, lines 는 [(x0, y0, x1, y1)], corners 는 똑같이 되풀이할 왼쪽 위 자리들.

        벽은 비스듬히 두지 않는다. 가로세로로만 이어야 모서리로 새지 않는다."""
        self.done()
        grid = [list(row) for row in self.cli.tiles(0, 0, self.wide, self.high)]
        for ox, oy in corners:
            for x0, y0, x1, y1 in lines:
                for y in range(y0, y1 + 1):
                    for x in range(x0, x1 + 1):
                        grid[oy + y][ox + x] = tiles[(x + y * 2) % len(tiles)]
        self.cli.paste_tiles(0, 0, grid)


def mirror(wide, lane_high=None):
    """왼쪽 레인을 좌우로 뒤집고(lane_high 를 주면 아래로도 되풀이해) 쓰는 접기 함수."""
    return lambda x, y: (min(x, wide - x), y % lane_high if lane_high else y)


def repeat(lane_wide, lane_high):
    """같은 레인을 바둑판으로 옮겨 쓰는 접기 함수."""
    return lambda x, y: (x % lane_wide, y % lane_high)
