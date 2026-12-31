"""눈 덮인 골짜기 둘이 만나 한 길로 내려간다. 붓으로 그린다."""


def draw(g):
    lane = g.join(*(g.road(row["line"], g.width - 2, .5) for row in g.lanes), *(g.blob([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], 9, 7) for b in (row["gate"] for row in g.lanes)), g.blob(g.cores[0], 9, 7))
    hall, host, camp = g.room([66, 65, 94, 92]), g.room([64, 101, 94, 117]), g.room([3, 82, 22, 95])
    rooms = g.join(hall, host, camp)
    far = g.both(g.outside(lane, 6), g.outside(rooms, 4))
    g.paint("Snow", g.join(lane, rooms))
    g.paint("Water", g.both(g.join(g.blob([16, 58], 12, 13), g.blob([18, 112], 14, 9)), g.outside(lane, 3), g.outside(rooms, 3)))
    g.paint("Dirt", g.patches(lane, .4))
    g.paint("Moguls", g.patches(lane, .3, 2))
    for seat in g.seats:
        g.paint("Rocky Snow", g.blob(seat["at"], 3.4, 3.2, .4))
    g.paint("Dirt", g.blob(g.cores[0], 5, 4, .4))
    g.paint("Grass", g.grow(hall, -3))
    g.paint("Dirt", g.grow(host, -2.5))
    g.paint("High Dirt", g.patches(far, .55, 1))
    g.paint("High Grass", g.patches(far, .3, 2.5))
    g.decorate(110)
