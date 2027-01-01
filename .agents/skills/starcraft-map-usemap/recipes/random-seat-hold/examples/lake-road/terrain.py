"""호수를 끼고 ㄷ자로 돌아가는 길. 고르는 방은 위쪽 물 위에 섬으로 떨어져 있다."""


def draw(g):
    lane = g.join(g.road(g.lanes[0]["line"], g.width - .6, .6), g.blob([72, 40], 7.5, 6.5), g.blob(g.cores[0], 8, 7))
    halls = [g.room([2, 2, 30, 26]), g.room([43.5, 1, 66, 29])]
    host, camp = g.room([73, 2, 95, 14]), g.room([71, 17.5, 91, 28])
    run = g.room([38, 53, 65, 62])                                    # 호수 가운데 섬. 폭탄 길이다
    rooms = g.join(*halls, host, camp, run)
    lake = g.join(lambda x, y: 33 - y, g.blob([52, 57.5], 26, 13))
    g.paint("Dirt", g.join(lane, rooms, lake))
    g.paint("Water", g.both(lake, g.outside(rooms, .8), g.outside(lane, 1.6)))
    g.paint("Crushed Rock", g.patches(lane, .45))
    g.paint("Mud", g.blob([72, 40], 5.5, 4.5))
    for seat in g.seats:
        g.paint("Flagstones", g.blob(seat["at"], seat["size"][0] * .42, seat["size"][1] * .42, .5))
    g.paint("Flagstones", g.blob(g.cores[0], 5, 4.5, .4))
    g.paint("Flagstones", g.grow(halls[0], -2.5))
    g.paint("Mud", g.grow(halls[1], -2.5))
    g.paint("Crushed Rock", g.grow(host, -2))
    g.paint("Mud", g.grow(run, -1))
    g.paint("High Crushed Rock", g.patches(g.both(g.outside(lane, 5), lambda x, y: y - 38, g.outside(lake, 4)), .6, 0))
    g.decorate(130)
