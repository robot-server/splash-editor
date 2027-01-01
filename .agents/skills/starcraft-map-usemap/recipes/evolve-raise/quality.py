"""최소 품질 검사. 놀 수 없으면 무엇이 왜 안 되는지와 고칠 방향을 알려 주고 멈춘다. 취향은 알려 주기만 한다.

기준값과 근거는 NOTES.md 의 '최소 품질' 에 있다.
"""
from __future__ import annotations

import math

import checks
import recipe
import scmap
import simulate
import spec
import terrain

EMPTY = .85                                   # 걷는 땅이 맵의 이만큼을 넘으면 텅 빈 벌판이다
STRAIGHT = 14                                 # 지형 붓으로 칠한 가장자리가 이보다 길게 곧으면 알려 준다 (타일)
OPEN = 11                                     # 가장 가까운 벽이 이보다 먼 곳이 있으면 알려 준다 (타일)
WIDE = 3                                      # 가장 큰 유닛이 지나갈 길의 반지름을 포함한 폭 (타일)
# 상식대로 할 때의 승률 띠와, 갈래마다 적어도 이만큼은 이겨야 하는 승률. 1명, 절반, 가득에서 모두 잰다
BANDS = {"쉬움": (.85, 1, .6), "보통": (.55, .95, .3), "어려움": (.25, .7, .1), "아주 어려움": (.05, .4, .02)}
LAZY = .34                                    # 한 가지만 되풀이하는 사람은 상식대로 하는 사람의 이만큼을 넘게 이기면 안 된다
GAP = 150                                     # 먹을 것 없이 지내는 가장 긴 시간 (초)
STEP = 12                                     # 한 단계에 이보다 오래 걸리면 알려 준다 (분)
ALONE = .2                                    # 혼자는 띠의 아래쪽보다 이만큼까지 더 어려워도 된다. 여럿일 때보다 쉬우면 안 된다
GAMES = 12
RECOUNT = 100


def fat(land) -> set[tuple[int, int]]:
    """큰 유닛이 서 있을 수 있는 칸: 둘레까지 모두 땅인 곳."""
    (w, h), r = land.SIZE, WIDE // 2
    ok = [[bool(land.land(x, y)) for x in range(w)] for y in range(h)]
    return {(x, y) for y in range(r, h - r) for x in range(r, w - r)
            if all(ok[y + j][x + i] for i in range(-r, r + 1) for j in range(-r, r + 1))}


def parts(cells: set) -> dict[tuple[int, int], int]:
    """이어진 땅마다 번호를 매긴다."""
    mark, n = {}, 0
    for start in sorted(cells):
        if start in mark:
            continue
        n, stack = n + 1, [start]
        mark[start] = n
        while stack:
            x, y = stack.pop()
            for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if c in cells and c not in mark:
                    mark[c] = n
                    stack.append(c)
    return mark


def spots(design: dict) -> dict[str, dict[str, tuple]]:
    """서로 이어져야 하는 자리들을 땅덩이별로 나눈 것."""
    field = {f"springs[{i}]": s for i, s in enumerate(design.get("springs", []))}
    if design.get("healer"):                   # 날아다니더라도 걸어갈 수 있는 곳에서 시작해야 한다. 안 움직여도 찾아갈 수 있다
        field["healer.at"] = design["healer"]["at"]
    for k, z in enumerate(design["zones"]):
        for key in ("dens", "births"):
            field |= {f"zones[{k}].{key}[{i}]": s for i, s in enumerate(z.get(key, []))}
    for k, p in enumerate(design["prey"]):
        field |= {f"prey[{k}].spots[{i}]": s for i, s in enumerate(p["spots"])}
    field |= {f"grow.spots ({name})": spot for name, spot, _unit, _price in recipe.altar_spots(design)}
    boss = {f"bosses[{i}].at": b["at"] for i, b in enumerate(design.get("bosses", []))}
    back, out = {"backstage.start": design["backstage"]["start"]}, {"놀이터": field}
    if gate := design.get("gate"):
        field |= {"gate.in": gate["in"], "gate.back": gate["back"]}
        out["섬"] = {**boss, "gate.arrive": gate["arrive"], "gate.out": gate["out"]}
    else:
        field |= boss
    for key in ("choices", "messengers", "revives"):
        back |= {f"backstage.{key}[{i}]": s for i, s in enumerate(design["backstage"].get(key, []))}
    return {**out, "대기실": back}


def inspect(design: dict, where: str, stats: dict, play: bool = True, land=None) -> tuple:
    """설계를 모두 검사한다. 고칠 것은 종류별로 묶어 한 번에 알려 준다. (지형, 모의 결과 줄, 알릴 말) 을 돌려준다."""
    spec.check_format(design)
    land = land or recipe.load_land(design, where)
    notes: list[str] = []
    spec.gather(lambda: checks.check_design(design, stats), lambda: notes.extend(check_ground(design, land)), lambda: checks.check_copy(design, where, land.SIZE))
    lines, more = check_play(design, land, stats) if play else ([], [])
    return land, lines, checks.remarks(design) + [f"알림: {t}" for t in notes + more]


def check_ground(design: dict, land) -> list[str]:
    """지형: 크기, 바닥 이름, 이어짐과 끊김, 먹이까지의 거리. 알릴 말을 돌려준다."""
    (w, h), bad, notes = land.SIZE, spec.Faults(), []
    no, file = lambda where, why: bad.add("지형", where, why), design["terrain"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        no(f"{file} SIZE", f"{w}x{h} 는 게임이 받지 않습니다. 64, 96, 128, 192, 256 가운데서 고르세요")
        bad.stop()
    area = {(x, y) for y in range(h) for x in range(w) if land.land(x, y)}
    tiled = {(x, y) for y in range(h) for x in range(w) if terrain.is_rect(land, x, y)}
    floors = {}
    for x, y in area:
        key = ((x, y) in tiled, land.floor(x, y))
        floors[key] = floors.get(key, 0) + 1
    if len(tiled) < w * h:                     # 지형 붓으로 칠하는 곳이 있다
        if land.TILESET not in terrain.FLOORS:
            no(f"{file} TILESET", f"{land.TILESET}번은 지형 붓으로 못 칠합니다. {', '.join(map(str, terrain.FLOORS))} 가운데서 고르거나 모두 네모로 까세요(rect)")
        else:
            void, rims, build, walk = terrain.FLOORS[land.TILESET]
            if land.VOID != void:
                no(f"{file} VOID", f"이 타일셋의 못 걷는 바닥은 {void} 입니다 (지금 {land.VOID})")
            if land.RIM not in rims:
                no(f"{file} RIM", f"물가에 닿는 땅은 {', '.join(rims)} 입니다 (지금 {land.RIM})")
            if wrong := [f for r, f in floors if not r and f not in build + walk]:
                no(f"{file} floor()", f"쓸 수 없는 바닥: {', '.join(map(str, wrong))}. 쓸 수 있는 것: {', '.join(build + walk)}")
    names = set(scmap.group_terrain_name(land.TILESET).values())
    if wrong := [f for r, f in floors if r and f not in names]:
        no(f"{file} floor()", f"타일셋 {land.TILESET}번에 없는 바닥: {', '.join(map(str, wrong))}. 있는 것: {', '.join(sorted(names))}")
    if walls := [c for c in tiled if terrain.is_wall(land, *c)]:
        if land.TILESET not in terrain.WALLS:
            no(f"{file} wall()", f"벽 그림은 타일셋 {', '.join(map(str, terrain.WALLS))} 에만 있습니다. 벽 없이 검은 칸으로 끊거나 타일셋을 바꾸세요")
        if area & set(walls):
            no(f"{file} land()", f"벽(wall)인 칸에서는 거짓이어야 합니다: {sorted(area & set(walls))[:3]}")
    cells = fat(land)
    mark, groups = parts(cells), spots(design)
    homeless = set()
    for place, group in groups.items():
        for name, s in group.items():
            if tuple(map(int, s)) not in cells:
                homeless.add(name)
                near = f" {min(cells, key=lambda c: math.dist(c, s))} 쯤으로 옮기세요" if cells else ""
                no(name, f"큰 유닛이 설 수 없는 자리입니다 {tuple(s)}.{near}")
        ground = {n: mark[tuple(map(int, s))] for n, s in group.items() if n not in homeless}
        if len(set(ground.values())) > 1:
            first = max(set(ground.values()), key=list(ground.values()).count)
            lost = [n for n, m in ground.items() if m != first]
            no(f"{file} land()", f"{place}의 길이 끊겼습니다: {', '.join(lost[:6])} 에 갈 수 없습니다. 길을 {WIDE + 2}타일보다 넓히세요")
    # 지형 붓으로 칠하면 물가가 넓어지므로 땅을 두 타일씩 부풀려도 떨어져 있어야 한다
    grown = {(x + i, y + j) for x, y in area for i, j in (((0, 0),) if (x, y) in tiled else
             ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2), (1, 1), (-1, 1), (1, -1), (-1, -1)))}
    swollen, isles = parts(grown), {}
    for place, group in groups.items():
        for name, s in group.items():
            if name not in homeless:
                isles.setdefault(swollen[tuple(map(int, s))], {}).setdefault(place, name)
    for joined in isles.values():
        if len(joined) > 1:
            no(f"{file} land()", f"{', '.join(joined)} 이 붙어 있습니다 ({', '.join(joined.values())}). 서로 끊긴 땅이어야 합니다. "
                                 "사이에 못 걷는 바닥을 지형 붓이면 6타일, 네모로 깔면 2타일 넘게 두세요")
    for i, (x, y) in enumerate(design["backstage"].get("labs", [])):
        if not all((x + a, y + b) in area for a in range(recipe.LAB[0]) for b in range(recipe.LAB[1])):
            no(f"backstage.labs[{i}]", f"건물 터 {recipe.LAB[0]}x{recipe.LAB[1]} 타일이 모두 땅이어야 합니다")
    ground, near = simulate.Map(land), {}
    prey = [s for p in design["prey"] for s in p["spots"]]
    for i, z in enumerate(design["zones"]):
        for k, b in enumerate(z.get("births", [])):
            near[f"zones[{i}].births[{k}]"] = sum(ground.dist(b, s) < 30 for s in prey)
    if near and not homeless:
        if far := [n for n, c in near.items() if c < 1]:
            no("prey[].spots", f"30타일 안에 작은 먹이가 없어 시작하자마자 굶는 자리: {', '.join(far[:6])}")
        elif max(near.values()) > 3 * min(near.values()):
            notes.append(f"태어나는 자리마다 가까운 작은 먹이 자리가 {min(near.values())}~{max(near.values())}곳으로 고르지 않습니다")
    if len(area) > EMPTY * w * h:
        no(f"{file} land()", f"걷는 땅이 맵의 {len(area) / (w * h):.0%} 라 텅 빈 벌판입니다. 벽이나 못 걷는 곳으로 길과 방을 나누세요")
    if len([f for f, n in floors.items() if n > .06 * len(area)]) < 3:
        notes.append(f"바닥이 {len({f for _r, f in floors})}가지뿐이라 밋밋할 수 있습니다. 구역마다 바닥을 다르게 해 보세요")
    run, where = straight(land)
    if run > STRAIGHT and len(tiled) < w * h:
        notes.append(f"지형 붓으로 칠한 가장자리가 {run}타일이나 곧습니다 ({where}). 자연스러운 땅이면 wave 로 흔드세요")
    home = mark.get(tuple(map(int, design["zones"][0]["dens"][0])))
    field = {c for c in area if mark.get(c, home) == home and not any(math.dist(c, s) < 22 for s in design["backstage"].get("labs", []) + [design["backstage"]["start"]])}
    deep = {c: 0 for c in field if any((c[0] + i, c[1] + j) not in area for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1)))}
    edge = list(deep)
    for x, y in edge:
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if c in field and c not in deep:
                deep[c] = deep[(x, y)] + 1
                edge.append(c)
    if deep and max(deep.values()) > OPEN:
        x, y = max(deep, key=deep.get)
        notes.append(f"({x}, {y}) 둘레는 벽까지 {deep[(x, y)]}타일이라 휑할 수 있습니다. 못 걷는 곳을 섞어 보세요")
    bad.stop()
    return notes


def straight(land) -> tuple[int, str]:
    """땅과 물의 경계가 가로나 세로로 가장 길게 곧은 길이와 그 자리."""
    (w, h), best = land.SIZE, (0, "")
    for a, b, at in ((w, h, land.land), (h, w, lambda y, x: land.land(x, y))):
        for v in range(b - 1):
            run = 0
            for u in range(a):
                run = run + 1 if bool(at(u, v)) != bool(at(u, v + 1)) else 0
                if run > best[0]:
                    best = (run, ("가로 y=", "세로 x=")[a != w or at is not land.land] + f"{v}, {u} 근처")
    return best


def check_play(design: dict, land, stats: dict, games: int = GAMES) -> tuple[list[str], list[str]]:
    """모의로 재는 것: 설계가 고른 어려움과 길이에 맞나, 어느 갈래로도 되나, 한 가지만 해서는 안 되나, 혼자 시작이 되나."""
    ground, names, lines, notes = simulate.Map(land), recipe.names_of(design), [], []
    seats, bend, bad = design["seats"], design.get("bend", {}), spec.Faults()
    team = (seats + 1) // 2
    run = lambda plan, n=team, only=None, k=games: simulate.play(design, ground, stats, [plan] * n, k, only)
    no = lambda where, why: bad.add("난이도와 시간", where, why)

    def note(label, r):
        lines.append(f"{label}: 승 {r['win']:.0%}, 패 {r['lose']:.0%}, {r['minutes']:.0f}분, 단계 {' '.join(f'{s:.1f}' for s in r['steps'])}분, 먹이 공백 {r['gap']:.0f}초")
        return r

    low, high, floor = BANDS[design["difficulty"]]
    knobs = {"boss": "bosses[].hp, bosses[].damage", "food": "goal.food, limit", "apex": "goal.apex, prices", "survive": "wild[].count, bosses[].wakes"}[design["goal"]["kind"]]
    each = []
    for k, line in enumerate(design["lines"], 1):
        name = names[line["stages"][0]["id"]]
        r = note(f"{team}명, 모두 {name}", run("상식대로", only=[k] * team))
        each.append(r)
        if r["win"] < floor:
            no(f"lines[{k - 1}]", f"{team}명이 모두 {name} 갈래면 승률이 {r['win']:.0%} 입니다 ({design['difficulty']} 은 {floor:.0%} 넘게). 이 갈래의 hp 와 damage 를 올리세요")
        if r["gap"] > GAP and "quiet" not in bend:
            no("prey[].count, wild[].count", f"{name}: 먹을 것 없이 {r['gap']:.0f}초를 보냅니다. 마릿수를 늘리거나 간격을 줄이세요")
        marks = [0, *r["steps"], r["minutes"]]
        for s, (a, b) in enumerate(zip(marks, marks[1:])):
            if b - a > STEP:
                notes.append(f"{name}: {s}단계에서 다음까지 {b - a:.0f}분 걸립니다. 값이나 먹이를 고쳐 보세요")
    win, minutes = sum(r["win"] for r in each) / len(each), sorted(r["minutes"] for r in each)[len(each) // 2]
    if not low <= win <= high:
        no(knobs, f"{team}명이 상식대로 하면 {win:.0%} 이깁니다. {design['difficulty']} 은 {low:.0%}~{high:.0%} 입니다. {'올' if win > high else '내'}려서 맞추거나 difficulty 를 바꾸세요")
    if not design["minutes"][0] <= minutes <= design["minutes"][1]:
        no("minutes, prices, " + knobs, f"한 판이 {minutes:.0f}분입니다. 바란 길이는 {design['minutes'][0]}~{design['minutes'][1]}분입니다")
    if (stuck := sum(r["late"] for r in each) / len(each)) > .15:
        notes.append(f"못 이긴 판 가운데 지지도 않고 한 시간을 넘기는 것이 {stuck:.0%} 입니다. 시간 제한(limit)을 두면 끝이 납니다")
    for plan in ("새끼만 늘리기", "처음 모습으로 버티기", "업그레이드만"):
        if plan == "새끼만 늘리기" and not recipe.steps(design) or plan == "업그레이드만" and not design.get("upgrades"):
            continue
        r = note(f"{team}명, {plan}", run(plan))
        if r["win"] > max(.15, LAZY * win) and "lazy" not in bend:
            no(knobs, f"'{plan}'만 해도 {r['win']:.0%} 이깁니다. 자라야만 되게 하세요. 일부러 그런 것이면 bend.lazy 에 까닭을 적으세요")
    note(f"{team}명, 처음 하는 사람", run("처음 하는 사람"))
    r = note(f"{team}명, 막 하기", run("막 하기"))
    if r["lose"] == 0 and design["difficulty"] != "쉬움":
        no("wild[].count, " + knobs, "막 해도 한 번도 안 집니다. 조심할 까닭이 있게 센 동물을 일찍 내보내세요")
    sizes = {n: note(f"{n}명, 갈래는 저마다", run("상식대로", n, k=2 * games)) for n in sorted({1, team, seats})}
    for n, r in sizes.items():
        least = max(0, low - ALONE) if n == 1 else low
        if not least <= r["win"] <= high:
            no("wild[].count, " + knobs if n == 1 else "scale, " + knobs, f"{n}명이면 {r['win']:.0%} 이깁니다. {design['difficulty']} 은 {least:.0%}~{high:.0%} 입니다. "
               f"{'wild[].count 나 주인을' if n == 1 else 'scale 의 비율이나 주인을'} {'올' if r['win'] > high else '내'}리세요")
    for n in sorted(set(sizes) - {1}):         # 혼자가 절반보다도, 가득보다도 쉬우면 안 된다. 적은 판은 흔들리므로 의심되면 다른 씨앗으로 많이 잰다
        if sizes[1]["win"] > sizes[n]["win"] + .1:
            few, more = (simulate.play(design, ground, stats, ["상식대로"] * k, RECOUNT, seed=1000)["win"] for k in (1, n))
            lines.append(f"{RECOUNT}판씩 다시 잼: 1명 {few:.0%}, {n}명 {more:.0%}")
            if few > more + .05:
                no("scale, wild[].more", f"혼자({few:.0%})가 {n}명({more:.0%})보다 쉽습니다. 적이 느는 폭을 줄이거나 혼자일 때의 count 를 올리세요")
    if not sizes[1]["steps"] or sizes[1]["first"] > 15:
        no("cell, prey", "혼자 하면 첫 진화도 못 합니다. 시작이 막힙니다")
    bad.stop()
    return lines, notes


def check_walk(cli, design: dict, land) -> None:
    """칠한 뒤의 실제 타일로 다시 잰다. 물가는 지형 파일의 모양보다 두세 타일 넓어지기도 해서 끊긴 땅이 붙을 수 있다."""
    (w, h), r = land.SIZE, WIDE // 2
    cli.nearest_legal("Zerg Zergling", 1, 1, w, h)              # 타일 자료를 읽어 두게 한다
    ok = [[bool((p := cli._prop_at(x, y)) and p[1]) for x in range(w)] for y in range(h)]
    wide = {(x, y) for y in range(r, h - r) for x in range(r, w - r)
            if ok[y][x] and sum(ok[y + j][x + i] for i in range(-r, r + 1) for j in range(-r, r + 1)) >= 7}
    big, small = parts(wide), parts({(x, y) for y in range(h) for x in range(w) if ok[y][x]})
    seen, bad = {}, spec.Faults()
    no = lambda where, why: bad.add("칠한 뒤의 지형", where, why)
    for place, group in spots(design).items():
        home = None
        for name, (x, y) in group.items():     # 바닥 무늬 한 칸은 못 걷는 것도 있어 바로 옆까지 본다
            near = [(int(x) + i, int(y) + j) for i in (0, -1, 1) for j in (0, -1, 1)]
            spot = next((c for c in near if c in big), None)
            if spot is None:
                no(name, f"({x}, {y}) 에 큰 유닛이 설 수 없습니다. 물가에서 더 떨어뜨리세요")
                continue
            home = home or big[spot]
            if big[spot] != home:
                no(name, f"{spot} 까지 길이 끊겼습니다. {design['terrain']} 의 길을 더 넓히세요")
            other = seen.setdefault(small[spot], place)
            if other != place:
                no(name, f"{place}{recipe.josa(place, '과')} {other}{recipe.josa(other, '이')} 걸어서 이어집니다. {design['terrain']} 에서 사이의 물을 6타일 넘게 벌리세요")
    for i, (x, y) in enumerate(design["backstage"].get("labs", [])):      # 야생이 걸어 들어오면 안 된다
        over = {seen[small[c]] for c in ((x + a, y + b) for a in range(recipe.LAB[0]) for b in range(recipe.LAB[1])) if c in small and small[c] in seen}
        if over - {"대기실"}:
            no(f"backstage.labs[{i}]", f"건물 터가 {', '.join(over - {'대기실'})}와 걸어서 이어집니다. {design['terrain']} 에서 사이를 더 벌리세요")
    leaks = [(x, y) for (x, y) in small if terrain.is_rect(land, x, y) and not land.land(x, y) and not terrain.is_wall(land, x, y)]
    if leaks:
        no(f"{design['terrain']} rect()", f"막힌 칸인데 걸어 다닐 수 있습니다: {leaks[:4]}")
    bad.stop()
