"""최소 품질 검사. 설계로 만든 땅과 싸움을 재서 어긋난 점과 고칠 방향을 돌려준다. 기준의 근거는 NOTES.md 에 있다."""
import collections
import math
import statistics

import scmap
from design import RecipeError
from simulate import Game

PATH = (28, 130)             # 적이 나오는 곳에서 진지까지(타일)
SAME = 60                    # 한 가지 지형이 차지해도 되는 비율(%)
KINDS = 5                    # 써야 하는 지형 종류
SPREAD = 4.0                 # 가장 센 부대가 가운데 부대의 몇 배까지인지
LIMITS = {"smart": .45, "spam": .4, "none": .3, "skip": .45, "only": .4}      # 생각하고 놀 때 이기는 비율의 바닥, 막 놀 때와 마법을 안 쓸 때의 천장. skip 과 only 는 eud_slow 를 켰을 때
GAMES = (12, 8)              # 혼자일 때와 가득 찬 방에서 노는 판 수
ROUND = (15, 110)            # 한 라운드의 평균 시간(초). 뽑는 시간까지 친다
WALL = .5                    # 진 판이 한 라운드에 몰려도 되는 비율
MINUTES = (15, 60)           # 이기는 판의 길이
IDLE = 15                    # 뽑지도 싸우지도 않는 가장 긴 시간(초)


def flood(grid, start):
    """미니타일 격자에서 start 와 걸어서 이어지는 칸."""
    if not grid[start[1]][start[0]]:
        return set()
    seen, todo = {start}, [start]
    for x, y in todo:
        for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= near[0] < len(grid[0]) and 0 <= near[1] < len(grid) and grid[near[1]][near[0]] and near not in seen:
                seen.add(near)
                todo.append(near)
    return seen


def look_at_ground(cli, d, grid):
    """땅을 잰다. 어긋난 점의 목록을 돌려준다."""
    bad, p = [], d.places

    def region(x, y):
        return flood(grid, (int(x * 4) + 1, int(y * 4) + 1))

    def share(area, box):
        x0, y0, x1, y1 = (int(v / 8) for v in d.box(box))
        return sum((x, y) in area for y in range(y0, y1) for x in range(x0, x1)) / ((x1 - x0) * (y1 - y0))
    field, hall = region(*p["camp"][:2]), region(*p["hall"])
    if share(field, p["camp"]) < .9:
        bad.append("진지(camp)에 못 서는 칸이 많습니다. 나온 부대가 끼지 않게 땅을 넓히거나 자리를 옮기세요.")
    for n, gate in enumerate(p["gates"], 1):
        if share(field, gate) < .85:
            bad.append(f"places.gates {n}번째: 적이 나오는 곳에서 진지까지 길이 이어지지 않거나 자리가 좁습니다. 지형 파일에서 그 사이를 걷는 땅으로 이으세요.")
    if share(hall, p["portal"]) < .8 or share(hall, [*p["hall"], 6, 4]) < .9:
        bad.append("모이는 곳(hall)에서 포탈까지 걸어갈 수 없거나 자리가 좁습니다.")
    if hall & field:
        bad.append("모이는 곳에서 싸움터로 걸어 나갈 수 있습니다. 뽑지 않고 나가지 못하게 절벽이나 물로 막으세요.")
    rooms = []
    for n, room in enumerate(p["rooms"], 1):
        area = region(*room["enter"])
        rooms.append(area)
        if area & field or area & hall:
            bad.append(f"places.rooms {n}번째 방에서 밖으로 걸어 나갈 수 있습니다. 방 둘레를 막으세요.")
        for pen in room["pens"]:
            if share(area, pen["at"]) < .7:
                bad.append(f"places.rooms {n}번째 방에서 우리 '{pen['name']}' 까지 걸어갈 수 없습니다. 방 안의 길을 이으세요.")
    if any(a & b for i, a in enumerate(rooms) for b in rooms[:i]):
        bad.append("방과 방이 걸어서 이어집니다. 랜덤 방의 뜻이 없어지니 사이를 막으세요.")
    # 놓는 유닛이 설 자리
    tiles, cells, taken = scmap.tileset_tiles(cli, d.map["tileset"]), cli.tiles(0, 0, d.width, d.height), {}
    for unit, x, y, owner, _safe in d.units():
        s = d.stats[str(unit)]
        if unit in (101, 214) or s["flyer"]:
            continue
        w, h, house = s["place_w"], s["place_h"], bool(s["staredit_group"] & 16) and unit not in (194, 195, 196)
        left, top = (x - w * 16) // 32, (y - h * 16) // 32
        for a in range(left, left + w):
            for b in range(top, top + h):
                if not (0 <= a < d.width and 0 <= b < d.height):
                    bad.append(f"{s['name']} 이 맵 밖에 있습니다.")
                    continue
                _level, can_walk, can_build = tiles[cells[b][a]][:3]
                if not can_walk or house and not can_build:
                    bad.append(f"{where_is(d, x / 32, y / 32)}: {s['name']} 을 놓을 수 없는 땅입니다: ({a}, {b}). 자리를 옮기거나 그곳을 평지로 그리세요.")
                if house and taken.setdefault((a, b), (unit, x, y)) != (unit, x, y):
                    bad.append(f"{where_is(d, x / 32, y / 32)}: 건물이 겹칩니다: {s['name']} ({a}, {b}). 마법 건물 자리는 가로 10, 세로 7칸이 필요합니다.")
    kinds = scmap.group_terrain_name(d.map["tileset"])
    count = collections.Counter(kinds[v >> 4] for row in cells for v in row if v >> 4 in kinds)      # 절벽과 경계 타일은 빼고 센다
    top, most = count.most_common(1)[0]
    whole = sum(count.values())
    if most * 100 > SAME * whole or sum(n > d.width * d.height / 200 for n in count.values()) < KINDS or whole > .85 * d.width * d.height:
        bad.append(f"지형이 밋밋합니다({top} 이 {most * 100 // whole}%, 종류 {len(count)}가지, 경계 타일 {100 - whole * 100 // (d.width * d.height)}%). "
                   f"지형을 {KINDS}가지 이상 섞고 한 가지가 {SAME}% 를 넘지 않게 하세요.")
    return list(dict.fromkeys(bad))


def where_is(d, x, y):
    """그 자리가 설계의 어느 칸에서 왔는지."""
    p = d.places
    spots = [(f"places.towers {n}번째", a + 5, b + 3.5) for n, (a, b) in enumerate(p["towers"], 1)] + [("places.portal", *p["portal"][:2])] \
        + [(f"places.gates {n}번째", *g[:2]) for n, g in enumerate(p["gates"], 1)] \
        + [(f"places.rooms {r}번째 방의 우리 '{pen['name']}'(at, show)", *pen["at"][:2]) for r, _k, pen in d.pens]
    return min(spots, key=lambda s: (s[1] - x) ** 2 + (s[2] - y) ** 2)[0]


def look_at_path(d, ground):
    bad = []
    for n, gate in enumerate(d.places["gates"], 1):
        far = ground.far[ground.snap(gate[0], gate[1])]
        if not PATH[0] <= far <= PATH[1]:
            bad.append(f"places.gates {n}번째: 길이 {far:.0f}타일입니다. {PATH[0]}~{PATH[1]}타일이어야 준비할 틈이 있고 기다림이 길지 않습니다.")
    power = {s: d.power(r["units"]) for s, r in d.squads.items()}
    middle = statistics.median(power.values())
    for s, v in power.items():
        if v > middle * SPREAD or v < middle / SPREAD:
            bad.append(f"squads.{s} '{d.squads[s]['name']}' 의 힘이 가운데 부대의 {v / middle:.1f}배입니다. 한 번의 뽑기로 라운드가 정해지지 않게 수를 고치세요.")
    return bad


def play(d, ground, heads, style, games):
    """games 판을 놀았을 때 기준을 넘는지. 남은 판이 결론을 못 바꾸면 거기서 멈추므로 판정은 끝까지 논 것과 같다."""
    need = math.ceil(LIMITS[style] * games) if style in ("smart", "skip") else math.floor(LIMITS[style] * games) + 1       # 이만큼 이기면 판정이 난다
    played, wins = [], 0
    while len(played) < games and wins < need and wins + games - len(played) >= need:
        played.append(Game(d, ground, heads, style, len(played)).run())
        wins += played[-1].won
    return played, wins, wins >= need


def look_at_games(d, ground, tell=print, games=None):
    """1인과 가득 찬 방에서 세 방식으로 놀려 보고 어긋난 점을 돌려준다."""
    spent, lost = collections.defaultdict(list), collections.Counter()
    bad, casts, effects, pens = [], collections.Counter(), collections.Counter(), collections.Counter()
    for heads, n in (games or {1: GAMES[0], len(d.seats): GAMES[1]}).items():
        for style in ("smart", "spam", "none") + (("skip", "only") if d.slow else ()):
            played, wins, over = play(d, ground, heads, style, n)
            tell(f"  {heads}인 {style:5} {len(played)}판 중 {wins}승, 간 라운드 " + ", ".join(str(g.value(8, 'round')) for g in played)
                 + f", {statistics.mean(g.time for g in played) / 60:.0f}분")
            for g in played:
                marks = [*g.log, (g.time, 0)]
                for (start, r), (end, _r) in zip(marks, marks[1:]):
                    spent[r].append(end - start)
                if not g.won:
                    lost[g.value(8, "round")] += 1
                if not g.result:
                    bad.append(f"{heads}인 판이 {g.value(8, 'round')}라운드에서 끝나지 않고 멈췄습니다. 적이 진지까지 오는지, 서로 때릴 수 있는지 보세요.")
                if g.longest > IDLE:
                    bad.append(f"할 일 없이 {g.longest:.0f}초를 기다리는 때가 있습니다. warn, rest, wave_gap 을 줄이세요.")
                if g.won and not MINUTES[0] <= g.time / 60 <= MINUTES[1]:
                    bad.append(f"한 판이 {g.time / 60:.0f}분입니다. 라운드 수나 waves 를 고쳐 {MINUTES[0]}~{MINUTES[1]}분에 맞추세요.")
                if style == "smart":
                    casts.update(g.cast)
                    effects.update(g.effect)
                    pens.update(g.pens)
            rate = f"{len(played)}판 중 {wins}승"
            if style == "smart" and not over:
                bad.append(f"{heads}인이 생각하고 놀아도 이기기 어렵습니다({rate}). 뒤쪽 라운드의 적을 줄이거나 부대나 마법을 세게 하세요."
                           + (" 혼자일 때만 어려우면 solo_foes 를 내리거나 solo_squads 를 올리세요." if heads == 1 else ""))
            elif style == "skip" and not over:
                bad.append(f"{heads}인이 {d.slow['name']} 을 안 쓰면 이기기 어렵습니다({rate}). EUD 마법이 없어도 깰 수 있게 다른 마법이나 부대를 세게 하세요.")
            elif style == "only" and over:
                bad.append(f"{heads}인이 {d.slow['name']} 만 되풀이해도 너무 자주 이깁니다({rate}). options.eud_slow 의 times 나 last 를 줄이세요.")
            elif style in ("spam", "none") and over:
                what = "아무 우리나 고르고 마법을 막 써도" if style == "spam" else "마법을 안 써도"
                bad.append(f"{heads}인이 {what} 너무 자주 이깁니다({rate}). 뒤쪽 라운드의 적을 늘리거나 부대를 약하게 하고, 마법의 넓이나 수를 올리세요."
                           + (" 혼자일 때만 쉬우면 solo_foes 를 올리세요." if heads == 1 else ""))
    for r, times in sorted(spent.items()):
        mean = statistics.mean(times)
        if mean > ROUND[1]:
            bad.append(f"rounds 의 {r}번째 줄이 평균 {mean:.0f}초나 걸립니다({ROUND[1]}초까지). waves 나 마릿수, 적의 hp 를 줄이세요.")
        elif mean < ROUND[0]:
            bad.append(f"rounds 의 {r}번째 줄이 평균 {mean:.0f}초 만에 끝납니다({ROUND[0]}초부터). 마릿수나 waves 를 늘리세요.")
    if lost.total() >= 8 and lost.most_common(1)[0][1] > WALL * lost.total():
        r, n = lost.most_common(1)[0]
        bad.append(f"진 {lost.total()}판 가운데 {n}판이 rounds 의 {r}번째 줄에서 졌습니다. 여기만 벽입니다. 그 줄의 적을 줄이고 앞뒤 줄을 조금 올리세요.")
    tell("  라운드마다 걸린 시간(초): " + " ".join(f"{statistics.mean(t):.0f}" for _r, t in sorted(spent.items())))
    for s in d.spells:
        if not casts[s["id"]] or effects[s["id"]] / casts[s["id"]] < 1:
            bad.append(f"spells 의 {s['id']} '{s['name']}' 이 쓸모가 없습니다({casts[s['id']]}번 써서 효과 {effects[s['id']]:.0f}). 넓이(size), 시간, 수를 올리세요.")
    never = [pen["name"] for r, k, pen in d.pens if not pens[f"pen{r}{k}"]]
    if len(never) > len(d.pens) // 2:
        bad.append("아무도 고르지 않는 우리가 절반을 넘습니다: " + ", ".join(never) + ". 부대 힘을 고르게 하거나 오는 적을 다양하게 하세요.")
    tell("  마법마다 쓴 횟수와 한 번의 효과: " + ", ".join(f"{s['name']} {casts[s['id']]}번/{effects[s['id']] / max(1, casts[s['id']]):.1f}" for s in d.spells))
    return list(dict.fromkeys(bad))


def refuse(bad):
    if bad:
        raise RecipeError("이 설계로는 맵을 내보내지 않습니다.\n" + "\n".join(f"  - {b}" for b in bad))
