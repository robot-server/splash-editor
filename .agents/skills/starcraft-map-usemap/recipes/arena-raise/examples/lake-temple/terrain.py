"""정글 호수: 투기장은 호수를 도는 고리 길이다. 병사는 남쪽 둔덕에 서고 상대는 북쪽에서 호수 양옆으로 돌아온다. 서쪽에 비스듬한 두 마당이 있다."""
from land import cut, disc, eight, join, patches, road, rough, where


def layers(w, h):
    shore = disc(94, 47, 28, 41)
    lake = join(disc(95, 41, 17, 24), disc(88, 47, 12, 13))
    ring = cut(shore, lake)
    camp = eight(29, 26, 50, 34, 11)
    altar = eight(29, 74, 48, 33, 10)
    walk = join(ring, camp, altar)
    hills = rough(lambda x, y: min(-shore(x, y) - 3, -camp(x, y) - 3, -altar(x, y) - 3), 6, 1.2)
    trail = join(road([(94, 12), (75, 27), (72, 50), (81, 72), (94, 80)], 2.2), road([(94, 12), (114, 28), (116, 54), (107, 72), (94, 80)], 2.2))
    return [("High Dirt", where(w, h, hills)), ("High Jungle", patches(w, h, hills, 2, 15)),
            ("Dirt", where(w, h, walk)),
            ("Jungle", patches(w, h, ring, 2, 8, .15) | patches(w, h, camp, 3, 27, .1)),
            ("Mud", where(w, h, lambda x, y: min(shore(x, y) - 2, trail(x, y)) > 0)),
            ("Ruins", where(w, h, lambda x, y: join(disc(94, 78, 9, 5), disc(29, 23, 8, 6), eight(29, 74, 11, 24, 4))(x, y) > 0))]
