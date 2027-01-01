"""용암 위로 곧게 난 긴 다리. 방은 다리 양옆의 바위섬에 있다."""


def draw(g):
    bridge = g.join(g.road(g.lanes[0]["line"], g.width - 2, .4), g.blob([g.lanes[0]["gate"][0] + 6, g.lanes[0]["gate"][1] + 4], 9, 6), g.blob(g.cores[0], 9, 6.5))
    halls = [g.room([3, 28, 28, 54]), g.room([68, 66, 93, 92])]
    host, camp = g.room([70, 14, 93, 27]), g.room([5, 78, 25, 90])
    run = g.road([[6, 99], [28, 99], [28, 110], [6, 110]], 2.5, .2)     # ㄷ자로 도는 폭탄 길
    silos = g.room([68, 98, 93, 110])
    rooms = g.join(*halls, host, camp, run, silos)
    far = g.both(g.outside(bridge, 9), g.outside(rooms, 5))
    g.paint("Dirt", g.join(bridge, rooms))
    # 구석마다 솟은 바위산
    hills = g.join(g.blob([12, 10], 17, 10), g.blob([8, 117], 14, 12), g.blob([86, 115], 13, 11), g.blob([82, 46], 13, 11), g.blob([14, 66], 13, 6))
    g.paint("Dirt", g.both(g.grow(hills, 2), far))
    g.paint("High Dirt", g.both(hills, far))
    g.paint("High Shale", g.patches(g.both(hills, far), .6, 1.5))
    g.paint("Shale", g.patches(bridge, .5, 1.5))
    for seat in g.seats:
        g.paint("Broken Rock", g.blob(seat["at"], 4, 3.6, .4))
    g.paint("Broken Rock", g.blob(g.cores[0], 5, 4, .4))
    g.paint("Dirt", g.blob(g.cores[0], 3, 2.5))
    g.paint("Lava", g.blob([g.lanes[0]["gate"][0] + 6, g.lanes[0]["gate"][1] + 4], 5, 3.5))
    g.paint("Shale", g.grow(halls[0], -2.5))
    g.paint("Broken Rock", g.grow(halls[1], -2.5))
    g.paint("Shale", g.grow(host, -2))
    g.decorate(110)
