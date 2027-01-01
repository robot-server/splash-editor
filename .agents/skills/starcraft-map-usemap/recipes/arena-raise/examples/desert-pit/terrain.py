"""사막의 둥근 모래판: 가운데 큰 모래판을 관중석이 두르고, 서쪽에 준비실, 동쪽에 상대가 줄지어 선 방이 있다."""
from land import block, disc, eight, join, patches, ring, rough, where


def layers(w, h):
    pools = join(disc(68, 29, 5.5, 6.5), disc(71, 67, 5.5, 6.5))                # 모래판을 어긋나게 가르는 타르 못 둘
    pit = disc(69.5, 48, 21, 39)
    prep, picks = eight(21, 49, 33, 66, 9), eight(112, 48, 25, 64, 8)
    walk = join(pit, prep, picks)
    outer = rough(lambda x, y: -walk(x, y) - 3, 9, .8)
    seats = lambda x, y: min(-pit(x, y) - 5, 13 + pit(x, y), -prep(x, y) - 5, -picks(x, y) - 5)      # 모래판을 두른 관중석
    rest = disc(21, 48, 9, 7)
    signs = join(*(block(x, y, 13, 6) for x, y in ((11, 21.5), (10, 37.5), (32, 37.5), (10, 53.5), (32, 53.5))))       # 값을 보이는 미네랄이 서는 곳. 바위 바닥에는 못 놓는다
    return [("High Dirt", where(w, h, outer)), ("High Sand Dunes", patches(w, h, outer, 2, 17)), ("High Crags", patches(w, h, outer, 3, 5, -.12)),
            ("High Compound", where(w, h, seats)),
            ("Dirt", where(w, h, walk)),
            ("Sand Dunes", where(w, h, lambda x, y: pit(x, y) > 3 or rest(x, y) > 0 or disc(112, 42, 7, 24)(x, y) > 0)),
            ("Dried Mud", ring(w, h, pit, 9, 12) | ring(w, h, rest, 2.5, 9)),
            ("Rocky Ground", (patches(w, h, prep, 3, 21, -.05) - where(w, h, signs) | patches(w, h, picks, 2, 8, -.05)) - where(w, h, lambda x, y: join(rest, disc(112, 42, 7, 24))(x, y) > -2)),
            ("Tar", where(w, h, pools))]
