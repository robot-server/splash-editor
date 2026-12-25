"""밀림 강에 뜬 유적 섬. 섬마다 돌벽이 소용돌이로 서 있고, 길이 바깥에서 안으로 두 바퀴 감아 들어간다.

64x64칸 레인을 왼쪽 위, 오른쪽 위, 왼쪽 아래에 똑같이 놓고, 오른쪽 아래 큰 섬을 코인을 놓는 뜰로 쓴다.
섬과 강은 ISOM 으로 그리고 벽만 타일로 찍는다. 벽이 한 칸이라 가운데 방에서 길 두 줄이 모두 가깝다.
"""
LANE = 64
CORNERS = [(0, 0), (64, 0), (0, 64)]
PLATE = (32, 31, 24, 20)               # 벽을 세우는 유적 바닥: 가운데 x, y 와 반쪽 가로·세로
BANK = [(96, 86, 25, 10), (98, 108, 23, 10), (96, 98, 22, 14)]       # 뜰을 이루는 타원들
FAR = [(4, 60, 6, 3), (61, 5, 4, 3), (60, 61, 6, 4), (124, 68, 4, 3), (66, 122, 4, 4), (124, 122, 4, 4)]
RUINS = [(82, 98, 5, 5), (112, 98, 5, 5), (97, 98, 6, 3)]
WALLS = [19296, 19297, 19298, 19299]   # 못 걷는 돌벽 타일
# 소용돌이. 레인 왼쪽 위를 (0, 0) 으로 한 벽의 줄: (x0, y0, x1, y1)
MAZE = [(13, 16, 51, 16), (51, 16, 51, 46), (13, 46, 51, 46), (13, 16, 13, 42),                # 바깥 벽. 왼쪽 아래가 들어오는 문
        (17, 20, 47, 20), (47, 20, 47, 42), (17, 20, 17, 46), (24, 42, 47, 42),                # 두 바퀴를 나누는 벽
        (21, 24, 43, 24), (43, 24, 43, 38), (21, 24, 21, 38), (21, 38, 43, 38), (24, 38, 24, 42)]   # 가운데 방


def within(x, y, shapes, less=0):
    return any(((x - a) / max(.1, rx - less)) ** 2 + ((y - b) / max(.1, ry - less * .6)) ** 2 <= 1 for a, b, rx, ry in shapes)


def draw(cli, design):
    wide, high = design.wide, design.high
    spots = [(x, y) for y in range(high + 1) for x in range(0, wide + 1, 2) if (x // 2 + y) % 2 == 0]
    lanes = [(x, y, x % LANE, y % LANE) for x, y in spots if (x // LANE * LANE, y // LANE * LANE) in CORNERS]
    cx, cy, rx, ry = PLATE

    def plate(u, v, less):
        a, b = abs(u - cx), abs(v - cy)
        return a <= rx - less and b <= ry - less / 2 and a / 2 + b <= rx / 2 + ry - 8 - less * .7
    layers = [
        ("Dirt", [(x, y) for x, y in spots if within(x, y, BANK) or within(x, y, FAR)]),
        ("Jungle", [(x, y) for x, y in spots if within(x, y, BANK, 5) or within(x, y, FAR, 3)]),
        ("Dirt", [(x, y) for x, y, u, v in lanes if plate(u, v, 0)]),
        ("Jungle", [(x, y) for x, y, u, v in lanes if plate(u, v, 3)]),
        ("Ruins", [(x, y) for x, y, u, v in lanes if 15 <= u <= 49 and 18 <= v <= 44]),
        ("Jungle", [(x, y) for x, y, u, v in lanes if abs(u - 32) <= 4 and abs(v - 31) <= 2]),      # 유닛이 나오는 가운데 방
        ("Ruins", [(x, y) for x, y in spots if within(x, y, RUINS)]),
    ]
    kinds = cli.terrain_types()
    cli.isom_batch([(x, y, kinds[name], 1) for name, cells in layers for x, y in cells])
    grid = [list(row) for row in cli.tiles(0, 0, wide, high)]
    for ox, oy in CORNERS:
        for x0, y0, x1, y1 in MAZE:
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    grid[oy + y][ox + x] = WALLS[(x + y * 2) % len(WALLS)]
    cli.paste_tiles(0, 0, grid)
