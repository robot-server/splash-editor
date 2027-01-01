"""최소 품질 검사. 설계로 만든 땅과 싸움을 재서 어긋난 점과 고칠 방향을 돌려준다. 기준의 근거는 NOTES.md 에 있다."""
import collections
import statistics

import scmap
from design import KNOW, LEVELS, RecipeError
from simulate import Game

PATH = (28, 130)             # 적이 나오는 곳에서 적이 가는 곳까지(타일). 벗어나면 알려 주고, FAR 를 벗어나면 거절한다
FAR = (12, 220)
SAME = 60                    # 한 가지 지형이 이보다 많으면(%) 밋밋하다고 알린다
KINDS = 4                    # 지형이 이보다 적으면 알린다
SPREAD = 4.0                 # 가장 센 부대가 가운데 부대의 몇 배를 넘으면 알리는지
LIMITS = {"skip": .8, "only": 1.1}       # eud_slow 를 켰을 때: 효과가 없다고 쳐도, 그것만 되풀이해도 smart 가 이기는 비율의 몇 배 안팎이어야 하는지
GAMES = {"smart": 8, "full": 4, "spam": 6, "skip": 6, "only": 6}
ROUND = (12, 240)            # 한 라운드의 평균 시간(초). 뽑는 시간까지 친다
WALL = .5                    # 진 판이 한 라운드에 이보다 많이 몰리면 알린다
IDLE = (15, 40)              # 뽑지도 싸우지도 않는 가장 긴 시간(초). 넘으면 알리고, 뒤의 것을 넘으면 거절한다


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


def look_at_ground(cli, d, grid, tell=print):
    """땅을 잰다. 어긋난 점의 목록을 돌려준다."""
    bad, p = [], d.places

    def region(x, y):
        return flood(grid, (int(x * 4) + 1, int(y * 4) + 1))

    def share(area, box):
        x0, y0, x1, y1 = (int(v / 8) for v in d.box(box))
        return sum((x, y) in area for y in range(y0, y1) for x in range(x0, x1)) / ((x1 - x0) * (y1 - y0))
    field, hall = region(*p["camp"][:2]), region(*p["hall"]) if not d.auto else set()
    if share(field, p["camp"]) < .9:
        bad.append("진지(camp)에 못 서는 칸이 많습니다. 나온 부대가 끼지 않게 땅을 넓히거나 자리를 옮기세요.")
    for n, gate in enumerate(p["gates"], 1):
        if share(field, gate) < .85:
            bad.append(f"places.gates {n}번째: 적이 나오는 곳에서 진지까지 길이 이어지지 않거나 자리가 좁습니다. 지형 파일에서 그 사이를 걷는 땅으로 이으세요.")
    if d.aim == "goal" and share(field, p["goal"]) < .8:
        bad.append("적이 가는 곳(goal)이 진지와 이어지지 않거나 자리가 좁습니다.")
    for n, (x, y) in enumerate(p.get("shop", []), 1):
        if share(hall, [x, y, 3, 2]) < .8:
            bad.append(f"places.shop {n}번째에 모이는 곳에서 걸어갈 수 없습니다.")
    if d.rules["draw"] == "rooms" and share(hall, p["portal"]) < .8 or not d.auto and share(hall, [*p["hall"], 6, 4]) < .9:
        bad.append("모이는 곳(hall)에서 포탈까지 걸어갈 수 없거나 자리가 좁습니다.")
    if hall & field:
        bad.append("모이는 곳에서 싸움터로 걸어 나갈 수 있습니다. 뽑지 않고 나가지 못하게 절벽이나 물로 막으세요.")
    if d.rules["draw"] == "pens":
        bad += [f"우리 '{pen['name']}' 까지 모이는 곳(hall)에서 걸어갈 수 없습니다. 길을 이으세요." for _r, _k, pen in d.pens if share(hall, pen["at"]) < .7]
    rooms = []
    for n, room in enumerate(p["rooms"], 1) if d.rules["draw"] == "rooms" else ():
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
    about = f"{top} 이 {most * 100 // whole}%, 종류 {len(count)}가지, 벽과 경계 {100 - whole * 100 // (d.width * d.height)}%"
    if most > .7 * whole and whole > .93 * d.width * d.height:
        bad.append(f"맵이 텅 빈 벌판입니다({about}). 길, 방, 벽이나 물로 싸울 자리를 나누세요.")
    elif most * 100 > SAME * whole or sum(n > d.width * d.height / 200 for n in count.values()) < KINDS:
        tell(f"참고: 지형이 단조로울 수 있습니다({about}). 그림을 보고 정하세요.")
    return list(dict.fromkeys(bad))


def where_is(d, x, y):
    """그 자리가 설계의 어느 칸에서 왔는지."""
    p = d.places
    spots = [(f"places.towers {n}번째", a + 5, b + 3.5) for n, (a, b) in enumerate(p["towers"], 1)] + ([("places.portal", *p["portal"][:2])] if "portal" in p else []) \
        + [(f"places.gates {n}번째", *g[:2]) for n, g in enumerate(p["gates"], 1)] \
        + [(f"places.rooms {r}번째 방의 우리 '{pen['name']}'(at, show)", *pen["at"][:2]) for r, _k, pen in (d.pens if not d.auto else [])] \
        + [(f"places.shop {n}번째", x, y - 1) for n, (x, y) in enumerate(p.get("shop", []), 1)] + ([("places.core", *p["core"])] if "core" in p else []) + [("places.creep", *d.creep())]
    return min(spots, key=lambda s: (s[1] - x) ** 2 + (s[2] - y) ** 2)[0]


def look_at_path(d, ground, tell=print):
    bad = []
    for n, gate in enumerate(d.places["gates"], 1):
        far = ground.far[ground.snap(gate[0], gate[1])]
        if not FAR[0] <= far <= FAR[1]:
            bad.append(f"places.gates {n}번째: 길이 {far:.0f}타일입니다. {FAR[0]}~{FAR[1]}타일이어야 나오자마자 부딪치거나 한참 기다리지 않습니다.")
        elif not PATH[0] <= far <= PATH[1]:
            tell(f"참고: places.gates {n}번째의 길이 {far:.0f}타일입니다. {PATH[0]}보다 짧으면 준비할 틈이 없고 {PATH[1]}보다 길면 기다리는 때가 깁니다.")
    power = {s: d.power(r["units"]) for s, r in d.squads.items()}
    middle = statistics.median(power.values())
    odd = [f"{d.squads[s]['name']} {v / middle:.1f}배" for s, v in power.items() if v > middle * SPREAD or v < middle / SPREAD]
    if odd:
        tell(f"참고: 힘이 가운데 부대와 많이 다른 부대: {', '.join(odd)}. 대박이나 꽝이면 weight 를 낮게 두세요.")
    return bad


def look_at_games(d, ground, tell=print, games=None):
    """혼자, 절반, 가득 찬 인원으로 놀려 보고 셋 다 고른 난이도에 맞는지 본다. 인원 보정을 껐으면 정한 인원으로만 재고 혼자는 끝나는지만 본다.
    games 는 {인원: 판 수}. 적으면 그만큼만 smart 와 spam 으로 논다."""
    level, full = d.difficulty["level"], len(d.seats)
    players = max(1, full // 2) if d.headcount else d.difficulty["players"]           # 막 노는 것과 견주고 라운드 시간을 재는 인원
    players = max(games) if games else players
    low, high = LEVELS[level]
    unknown = d.unmeasured()          # 모의가 못 재는 것이 있으면 난이도는 알려 주기만 한다
    hard = (lambda why: tell("참고(난이도를 다 못 쟀습니다): " + why)) if unknown else (lambda why: bad.append(why))
    spent, lost, bad = collections.defaultdict(list), collections.Counter(), []
    casts, effects, pens = collections.Counter(), collections.Counter(), collections.Counter()
    styles = ("smart", "spam") + (("skip", "only") if d.slow else ())
    plan = [(h, s, n) for h, n in games.items() for s in styles] if games else [(1, "smart", GAMES["smart"] if d.headcount else 1)] * (players > 1) + [(players, s, GAMES[s]) for s in styles] \
        + ([(full, "smart", GAMES["full"])] if d.headcount and full > players else [])
    rate, alone = {}, None
    for heads, style, n in plan:
        played = [Game(d, ground, heads, style, k).run() for k in range(n)]
        wins, minutes = sum(g.won for g in played), statistics.mean(g.time for g in played) / 60
        tell(f"  {heads}인 {style:5} {n}판 중 {wins}승, 간 라운드 " + ", ".join(str(g.value(8, 'round')) for g in played) + f", {minutes:.0f}분")
        for g in played:
            if g.stuck:
                tell(f"참고: {heads}인 {style} 판이 {g.value(8, 'round')}라운드에서 멈춰 모의를 그만뒀습니다. 남은 유닛: {', '.join(KNOW['labels'].get(u, u) for u in g.stuck)}. 모의가 이 유닛의 기술을 못 써서이고, 게임에서도 멈추는지는 모릅니다.")
            elif not g.result:
                bad.append(f"{heads}인 판이 {g.value(8, 'round')}라운드에서 끝나지 않고 멈췄습니다. 적이 가는 곳까지 오는지, 서로 때릴 수 있는지 보세요.")
            if g.longest > IDLE[1]:
                bad.append(f"할 일 없이 {g.longest:.0f}초를 기다리는 때가 있습니다. warn, rest, wave_gap, 무리의 after 를 줄이세요.")
            elif g.longest > IDLE[0]:
                tell(f"참고: 할 일 없이 {g.longest:.0f}초를 기다리는 때가 있습니다.")
            if heads == players:
                marks = [*g.log, (g.time, 0)]
                for (start, r), (end, _r) in zip(marks, marks[1:-1] if g.stuck else marks[1:]):
                    spent[r].append(end - start)
                lost[g.value(8, "round")] += not g.won
            if style == "smart":
                casts.update(g.cast)
                effects.update(g.effect)
                pens.update(g.pens)
        if heads != players:
            some = wins / n
            if d.headcount and heads != players and not games:
                if some < low - 1 / n or some > high + 1 / n:          # 판 수가 적으니 한 판 차이는 봐준다
                    hard(f"difficulty.level 이 {level} 인데 {heads}인이 {n}판 중 {wins}승입니다(이기는 비율 {low:.0%}~{high:.0%}). "
                         + ("rounds 의 마릿수나 적의 수치를 고치세요." if heads == 1 else "rules.headcount 의 foes 나 boss 를 " + ("줄이세요." if some < low else "올리세요.")))
                alone = some if heads == 1 else alone
                if heads == full and alone is not None and alone > some + .3:
                    hard(f"혼자가 {full}인보다 쉽습니다({alone:.0%}, {some:.0%}). rules.headcount 의 foes 를 줄이고 rounds 를 올리세요.")
            continue
        rate[style] = wins / n
        far = statistics.mean(g.value(8, "round") for g in played)
        if style == "smart":
            best, reach = far, max(g.value(8, "round") for g in played)
            if rate[style] < low or level == "brutal" and not wins and d.rules["end"] == "rounds" and reach < .7 * len(d.rounds):
                hard(f"difficulty.level 이 {level} 인데 {heads}인이 생각하고 놀아도 {n}판 중 {wins}승이고 가장 멀리 간 것이 {reach}라운드입니다(이기는 비율 {low:.0%}~{high:.0%}). "
                           "적의 hp 와 damage 를 10% 씩 줄이거나, 부대나 마법을 세게 하거나, 난이도를 올리세요.")
            elif rate[style] > high:
                hard(f"difficulty.level 이 {level} 인데 {heads}인이 {n}판 중 {wins}승입니다(이기는 비율 {low:.0%}~{high:.0%}). 적의 hp 와 damage 를 10% 씩 올리거나 난이도를 낮추세요.")
            some = [g.time / 60 for g in played if g.won] or [g.time / 60 for g in played]
            long, (least, most) = statistics.mean(some), d.difficulty["minutes"]
            if long > most or long < least and wins:
                hard(f"한 판이 {long:.0f}분인데 difficulty.minutes 는 {least}~{most}분입니다. 라운드 수, 무리 수, 뽑는 시간을 고치거나 minutes 를 고치세요.")
        elif style == "spam" and (rate[style] > rate["smart"] + .1 or level in ("hard", "brutal") and far > best * 1.15):
            hard(f"아무 우리나 고르고 마법을 막 써도({wins}/{n}승, {far:.0f}라운드) 생각하고 노는 것({rate['smart']:.0%}, {best:.0f}라운드)보다 낫습니다. 우리마다 상성을 다르게 하고 마법의 때와 자리가 중요하게 하세요.")
        elif style == "skip" and rate[style] < rate["smart"] * LIMITS[style] - .25:
            bad.append(f"{d.slow['name']} 의 효과가 없으면 {n}판 중 {wins}승뿐입니다. EUD 마법이 없어도 깰 수 있게 다른 마법이나 부대를 세게 하세요.")
        elif style == "only" and rate[style] > rate["smart"] * LIMITS[style]:
            bad.append(f"{d.slow['name']} 만 되풀이하면 {n}판 중 {wins}승으로 더 잘 이깁니다. options.eud_slow 의 times 나 last 를 줄이세요.")
    for r, times in sorted(spent.items()):
        mean = statistics.mean(times)
        if not ROUND[0] <= mean <= ROUND[1]:
            bad.append(f"rounds 의 {r}번째 줄이 평균 {mean:.0f}초입니다({ROUND[0]}~{ROUND[1]}초). 짧으면 마릿수나 무리를 늘리고, 길면 줄이세요.")
    if lost.total() >= 6 and lost.most_common(1)[0][1] > WALL * lost.total():
        r, n = lost.most_common(1)[0]
        tell(f"참고: 진 {lost.total()}판 가운데 {n}판이 {r}라운드에서 졌습니다. 일부러 둔 고비가 아니면 그 줄을 줄이고 앞뒤 줄을 올리세요.")
    tell("  라운드마다 걸린 시간(초): " + " ".join(f"{statistics.mean(t):.0f}" for _r, t in sorted(spent.items())))
    for s in d.spells:
        worth = effects[s["id"]] / max(1, casts[s["id"]])
        if casts[s["id"]] >= 5 and worth < .3 and not s.get("mint"):
            bad.append(f"spells 의 {s['id']} '{s['name']}' 이 쓸모가 없습니다({casts[s['id']]}번 써서 효과 {effects[s['id']]:.0f}). 넓이(size), 시간, 수를 올리세요.")
        elif worth < 1 and not s.get("mint"):
            tell(f"참고: 마법 '{s['name']}' 은 모의에서 {casts[s['id']]}번 썼고 한 번의 효과가 {worth:.1f} 로 작습니다.")
    never = [pen["name"] for r, k, pen in d.pens if not pens[f"pen{r}{k}"]] if not d.auto else []
    if len(never) > len(d.pens) // 2:
        tell("참고: 모의에서 아무도 고르지 않은 우리: " + ", ".join(never))
    tell("  마법마다 쓴 횟수와 한 번의 효과: " + ", ".join(f"{s['name']} {casts[s['id']]}번/{effects[s['id']] / max(1, casts[s['id']]):.1f}" for s in d.spells))
    return list(dict.fromkeys(bad))


def refuse(bad):
    if bad:
        raise RecipeError("이 설계로는 맵을 내보내지 않습니다.\n" + "\n".join(f"  - {b}" for b in bad))
