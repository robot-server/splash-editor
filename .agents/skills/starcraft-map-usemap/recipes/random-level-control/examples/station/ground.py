"""우주에 뜬 네모난 기지. 갑판 셋과 가운데 발판을 좁은 통로로 잇고, 둘레는 빈 우주다. 모두 타일을 네모로 깔았다."""
from kit import box, checker, both, cut, frame, join

TILESET, BASE, BORDER = "Space Platform", "Space", "Solar Array"
ARENA, COLUMNS, GAP = (60, 60), 4, 4
START, HOME = (30, 43), (22, 51)
SPOTS = {"nw": (12, 10), "n": (30, 10), "ne": (47, 10), "w": (11, 31), "e": (48, 31), "hub": (30, 27)}
DECOR = 3


def layers():
    north, west, east, hub, dock = box(6, 6, 48, 9), box(6, 21, 11, 20), box(43, 21, 11, 20), box(23, 22, 14, 11), box(18, 50, 24, 6)
    ways = join(box(9, 15, 4, 6), box(47, 15, 4, 6), box(28, 15, 4, 7))
    decks = join(north, west, east, hub, dock)
    panels = join(box(19, 18, 6, 2), box(35, 18, 6, 2), box(20, 37, 2, 6), box(38, 37, 2, 6))      # 떨어져 떠 있는 태양 전지판
    return [("Platform", join(decks, ways), "flat"),
            ("Plating", both(checker(6, 6, 48, 40, 3), cut(decks, dock)), "flat"),
            ("Dark Platform", join(frame(6, 6, 48, 9), frame(6, 21, 11, 20), frame(43, 21, 11, 20), frame(23, 22, 14, 11), frame(18, 50, 24, 6)), "flat"),
            ("Solar Array", panels, "flat")]
