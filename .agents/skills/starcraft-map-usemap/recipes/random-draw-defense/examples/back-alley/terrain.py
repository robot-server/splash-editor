"""폐도시 골목. 타일을 네모로 깔아 건물 벽 사이로 골목이 돈다. 절벽은 하나도 없다."""
from _terrain import VOID


def paint(kit):
    d = kit.d
    path = d.zone["path"]
    in_lane = lambda x, y: any(min(ax, bx) - 1.5 <= x <= max(ax, bx) + 1.5 and min(ay, by) - 1.5 <= y <= max(ay, by) + 1.5
                               for (ax, ay), (bx, by) in zip(path, path[1:] + path[:1]))
    kit.flat(VOID, lambda x, y: True)
    # 골목 안쪽 마당이 유닛이 서는 곳이다. 골목과 마당 사이 한 칸은 비워 두어 걸어 넘지 못한다
    kit.flat("Structure", lambda x, y: 12 <= x < 24 and 2 <= y < 19, zone=True)
    kit.flat("Rocky Ground", lambda x, y: 14 <= x < 22 and 7 <= y < 12, zone=True)
    kit.flat("Mud", lambda x, y: 14 <= x < 22 and 2 <= y < 7, zone=True)         # 돌바닥에는 건물을 못 짓는다
    kit.flat("Asphalt", in_lane, zone=True)
    # 적이 나오는 두 문 앞은 풀밭이라 눈에 띈다
    kit.flat("Grass", lambda x, y: y < 5 and in_lane(x, y) and (x < 5 or x > 31), zone=True)
    # 골목을 둘러싼 건물
    kit.walls([[0, 0, 36, 2], [0, 2, 2, 28], [34, 2, 36, 28], [0, 28, 36, 30], [6, 6, 8, 25], [28, 6, 30, 25], [8, 23, 28, 25]], zone=True)
    # 뽑기 방
    x0, y0, x1, y1 = map(int, d.common["rooms"]["draw"])
    kit.walls([[x0 - 2, y0 - 2, x1 + 2, y0], [x0 - 2, y1, x1 + 2, y1 + 2], [x0 - 2, y0, x0, y1], [x1, y0, x1 + 2, y1]])
    kit.flat("Dirt", lambda x, y: x0 <= x < x1 and y0 <= y < y1)
    kit.flat("Grass", lambda x, y: x0 + 6 <= x < x1 - 6 and y0 + 6 <= y < y1 - 6)
    kit.pads("Asphalt", "Asphalt", "Asphalt")
    kit.decorate(.03)
