"""우주 화물 부두: 반듯한 방 셋을 네모 칸으로 깐다. 위쪽 긴 창고가 투기장이고, 뚫린 구덩이 둘이 길을 위아래로 가른다."""
from land import cells, frame

HALL, CREW, DESK = (8, 6, 72, 24), (4, 41, 80, 19), (96, 5, 28, 55)      # 창고, 숙소, 관제실: 왼쪽 위 칸과 가로, 세로
PITS = [(20, 13, 10, 10), (58, 13, 10, 10)]
BOOTHS = [(16, 41, 2, 9), (27, 41, 2, 9), (60, 41, 2, 9)]                      # 숙소를 칸칸이 나누는 틈


def layers(w, h):
    rooms = set().union(*(cells(*r) for r in (HALL, CREW, DESK)))
    edge = set().union(*(frame(*r) for r in (HALL, CREW, DESK)))
    pits = set().union(*(cells(*p) for p in PITS))
    rim = set().union(*(cells(x - 2, y - 2, a + 4, b + 4) for x, y, a, b in PITS))
    stripe = cells(8, 17, 10, 2) | cells(32, 17, 5, 2) | cells(51, 17, 5, 2) | cells(70, 17, 10, 2)
    return [("=Platform", rooms), ("=Plating", rim | cells(37, 12, 14, 12) | cells(37, 45, 14, 13) | cells(108, 8, 4, 48)),
            ("=Dark Platform", edge | stripe), ("=없음", pits.union(*(cells(*b) for b in BOOTHS)))]
