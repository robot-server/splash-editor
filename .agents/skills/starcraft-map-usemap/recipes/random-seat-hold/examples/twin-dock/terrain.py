"""우주에 뜬 정거장. 곧은 복도 둘과 가운데의 방들을 타일 네모로 깐다(rect)."""


def draw(g):
    for lane in g.lanes:
        g.strip("Platform", lane["line"], g.width)
        g.strip("Plating", lane["line"], 2)                          # 가운데로 난 철판 줄이 적이 오는 길을 보여 준다
        g.tile("Dark Platform", lane["gate"])
    for x, y in g.cores:
        g.tile("Platform", [x - 7, y - 6, x + 7, y + 6])
        g.tile("Plating", [x - 5, y - 4, x + 5, y + 4])
    for seat in g.seats:
        (x, y), (w, h) = seat["at"], seat["size"]
        g.tile("Dark Platform", [x - w / 2, y - h / 2, x + w / 2, y + h / 2])
    camp = g.place["camp"]
    for floor, box in (("Plating", [48, 5, 80, 27]), ("Dark Platform", [48, 102, 80, 124]), ("Platform", [52, 34, 76, 51]), ("Platform", [camp[0] - 2, camp[1] - 2, camp[2] + 2, camp[3] + 2])):
        g.tile(floor, box)
        g.tile("Low Platform", [box[0] + 3, box[1] + 3, box[2] - 3, box[3] - 3])
    g.decorate(20)
