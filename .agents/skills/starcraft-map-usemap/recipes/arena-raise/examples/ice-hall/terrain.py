"""얼음 요새의 연병장: 위쪽 절반이 옆으로 긴 싸움터고, 아래 왼쪽에 대기실, 아래 오른쪽에 부대를 고르는 방이 있다. 사이는 얼음물이다."""
from land import block, disc, eight, join, patches, rough, where


def layers(w, h):
    hall = eight(48, 25, 84, 37, 14)
    prep, picks = eight(30, 74, 52, 34, 8), eight(82, 74, 21, 36, 5)
    walk = join(hall, prep, picks)
    wall = lambda x, y: -walk(x, y) - 3                                   # 물 너머 언덕
    lane = join(block(48, 28, 70, 5), block(48, 18, 6, 16))                           # 문에서 가운데로 모이는 다져진 길
    return [("High Snow", where(w, h, wall)), ("Snow", where(w, h, walk)),
            ("Moguls", patches(w, h, hall, 2, 12) | patches(w, h, prep, 2, 31, -.1)),
            ("Ice", where(w, h, lambda x, y: min(hall(x, y) - 2, rough(block(27, 14, 14, 6), 3, 1)(x, y)) > 0 or min(hall(x, y) - 2, rough(block(69, 36, 16, 6), 5, 1)(x, y)) > 0)),
            ("Dirt", where(w, h, lambda x, y: min(hall(x, y) - 2, lane(x, y)) > 0 or join(block(82, 73, 5, 24), disc(28, 75, 9, 6), block(46.5, 80, 13, 5))(x, y) > 0)),
            ("Rocky Snow", patches(w, h, prep, 3, 9, -.3) | patches(w, h, picks, 1, 44) - where(w, h, block(82, 73, 7, 26)))]
