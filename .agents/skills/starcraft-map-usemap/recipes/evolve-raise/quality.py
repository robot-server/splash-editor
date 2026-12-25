"""최소 품질 검사. 설계가 기준에 못 미치면 무엇이 왜 안 되는지와 고칠 방향을 알려 주고 멈춘다.

기준값과 근거는 NOTES.md 의 '최소 품질' 에 있다.
"""
from __future__ import annotations

import math

import recipe
import simulate

LAND_SHARE = (.30, .80)                       # 맵에서 걷는 땅의 비율
STRAIGHT = 14                                 # 가장자리가 이보다 길게 곧으면 네모 칸처럼 보인다 (타일)
WIDE = 3                                      # 가장 큰 유닛이 지나갈 길의 반지름을 포함한 폭 (타일)
SOLO_WIN, LAZY_WIN, RASH_WIN = .6, .15, .5    # 상식대로 하면 이만큼은 이기고, 게으르면 이만큼 넘게 못 이긴다
NEW_WIN = (.1, .8)                            # 조심성이 모자란 사람이 혼자 할 때
MINUTES = (12, 45)
GAP = 150                                     # 먹을 것 없이 지내는 가장 긴 시간 (초)
GAMES = 10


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
    field = {"spring": design["spring"], "gate.in": design["gate"]["in"], "gate.back": design["gate"]["back"]}
    for z in design["zones"]:
        for key in ("dens", "births"):
            field |= {f"{z['id']}.{key}[{i}]": s for i, s in enumerate(z.get(key, []))}
    field |= {f"plankton.spots[{i}]": s for i, s in enumerate(design["plankton"]["spots"])}
    boss = design["boss"]
    island = {"boss.at": boss["at"], "gate.arrive": design["gate"]["arrive"], "gate.out": design["gate"]["out"]}
    back = {"backstage.start": design["backstage"]["start"]}
    for key in ("choices", "messengers", "revives"):
        back |= {f"backstage.{key}[{i}]": s for i, s in enumerate(design["backstage"][key])}
    return {"놀이터": field, "섬": island, "대기실": back}


def check_ground(design: dict, land) -> None:
    """지형: 크기, 이어짐과 끊김, 자리마다 같은 조건, 밋밋하지 않은지."""
    w, h = land.SIZE
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        raise ValueError(f"맵 크기 {w}x{h} 는 게임이 받지 않습니다. 64, 96, 128, 192, 256 가운데서 고르세요")
    cells = fat(land)
    mark = parts(cells)
    for place, group in spots(design).items():
        if bad := [f"{n} {tuple(s)} -> {min(cells, key=lambda c: math.dist(c, s))} 쯤으로" for n, s in group.items()
                   if tuple(map(int, s)) not in cells]:
            raise ValueError(f"큰 유닛이 설 수 없는 자리입니다: {', '.join(bad)}")
        numbers = {mark[tuple(map(int, s))] for s in group.values()}
        if len(numbers) > 1:
            first = mark[tuple(map(int, next(iter(group.values()))))]
            lost = [n for n, s in group.items() if mark[tuple(map(int, s))] != first]
            raise ValueError(f"{place}의 길이 끊겼습니다: {', '.join(lost[:6])}. 지형 파일의 길을 {WIDE + 2}타일보다 넓히세요")
    # 칠하면 물가가 넓어지므로 땅을 두 타일씩 부풀려도 떨어져 있어야 한다
    grown = {(x + i, y + j) for y in range(h) for x in range(w) if land.land(x, y)
             for i, j in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2), (1, 1), (-1, 1), (1, -1), (-1, -1))}
    swollen = parts(grown)
    if len({swollen[tuple(map(int, next(iter(g.values()))))] for g in spots(design).values()}) < 3:
        raise ValueError("놀이터, 섬, 대기실은 서로 끊긴 땅이어야 합니다. 사이에 못 걷는 바닥을 6타일 넘게 두세요")
    for i, (x, y) in enumerate(design["backstage"]["labs"]):
        if not all(land.land(x + a, y + b) for a in range(recipe.LAB[0]) for b in range(recipe.LAB[1])):
            raise ValueError(f"backstage.labs[{i}]: 건물 터 {recipe.LAB[0]}x{recipe.LAB[1]} 타일이 모두 땅이어야 합니다")
    ground = simulate.Map(land)
    near = {}
    for z in recipe.births(design):
        for i, b in enumerate(z["births"]):
            near[f"{z['id']}.births[{i}]"] = sum(ground.dist(b, s) < 30 for s in design["plankton"]["spots"])
    if min(near.values()) < 2 or max(near.values()) > 3 * min(near.values()):
        raise ValueError(f"태어나는 곳마다 가까운 첫 먹이 자리 수가 너무 다르거나 모자랍니다: {near}. "
                         "적은 쪽 30타일 안에 plankton.spots 를 더 두세요")
    area = [(x, y) for y in range(h) for x in range(w) if land.land(x, y)]
    share = len(area) / (w * h)
    if not LAND_SHARE[0] <= share <= LAND_SHARE[1]:
        raise ValueError(f"걷는 땅이 맵의 {share:.0%} 입니다. {LAND_SHARE[0]:.0%}~{LAND_SHARE[1]:.0%} 로 하세요. "
                         "너무 많으면 벌판이고 너무 적으면 비좁습니다")
    floors = {}
    for x, y in area:
        floors[land.floor(x, y)] = floors.get(land.floor(x, y), 0) + 1
    if len([f for f, n in floors.items() if n > .06 * len(area)]) < 3:
        raise ValueError(f"바닥이 밋밋합니다: {floors}. 구역마다 바닥을 다르게 해 세 가지 넘게 쓰세요")
    run, where = straight(land)
    if run > STRAIGHT:
        raise ValueError(f"가장자리가 {run}타일이나 곧습니다 ({where}). 네모 칸처럼 보이니 wave 로 흔드세요")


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


def check_play(design: dict, land, stats: dict, games: int = GAMES) -> list[str]:
    """모의로 재는 것: 이길 수 있나, 질 수 있나, 한 가지만 해서는 안 되나, 길이, 기다림."""
    ground, names, lines = simulate.Map(land), design["theme"]["names"], []
    run = lambda plans, only=None, n=games: simulate.play(design, ground, stats, plans, n, only)

    def note(label, r):
        lines.append(f"{label}: 승 {r['win']:.0%}, 패 {r['lose']:.0%}, {r['minutes']:.0f}분, 먹이 공백 {r['gap']:.0f}초")
        return r

    for k, line in enumerate(design["lines"], 1):
        name = names[line["stages"][0]["id"]]
        r = note(f"혼자, {name}", run(["상식대로"], [k]))
        if r["win"] < SOLO_WIN:
            raise ValueError(f"혼자 {name} 갈래로는 깨기 어렵습니다 (승률 {r['win']:.0%}, 안 끝남 {r['late']:.0%}). "
                             "그 갈래의 체력과 피해를 올리거나, 보스 체력과 방어, 진화 값을 내리세요")
        if not MINUTES[0] <= r["minutes"] <= MINUTES[1]:
            raise ValueError(f"{name} 갈래의 한 판이 {r['minutes']:.0f}분입니다. {MINUTES[0]}~{MINUTES[1]}분이 되도록 "
                             "진화 값과 보스 체력을 고치세요")
        if r["gap"] > GAP:
            raise ValueError(f"{name}: 먹을 것 없이 {r['gap']:.0f}초를 보냅니다. 먹이 수를 늘리거나 every 를 줄이세요")
    for plan in ("새끼만 늘리기", "세포로 버티기", "업그레이드만"):
        r = note(f"혼자, {plan}", run([plan]))
        if r["win"] > LAZY_WIN:
            raise ValueError(f"'{plan}'만 해도 {r['win']:.0%} 이깁니다. 보스 방어(armor)를 올려 큰 동물만 상처를 내게 하세요")
    r = note("혼자, 처음 하는 사람", run(["처음 하는 사람"], n=2 * games))
    if not NEW_WIN[0] <= r["win"] <= NEW_WIN[1]:
        raise ValueError(f"처음 하는 사람이 혼자 {r['win']:.0%} 이깁니다. {NEW_WIN[0]:.0%}~{NEW_WIN[1]:.0%} 가 되도록 "
                         f"센 동물의 수와 보스 피해를 {'올리' if r['win'] > NEW_WIN[1] else '내리'}세요")
    r = note("혼자, 막 하기", run(["막 하기"], n=games))
    if r["win"] > RASH_WIN or r["lose"] == 0:
        raise ValueError(f"너무 쉽습니다. 조심하지 않아도 {r['win']:.0%} 이기고 {r['lose']:.0%} 집니다. "
                         "센 동물을 일찍, 더 많이 내보내거나 보스 피해를 올리세요")
    for n in sorted({2, design["seats"]} & set(range(2, design["seats"] + 1))):
        r = note(f"{n}명", run(["상식대로"] * n))
        if r["win"] < SOLO_WIN or not MINUTES[0] <= r["minutes"] <= MINUTES[1]:
            raise ValueError(f"{n}명이면 승률 {r['win']:.0%}, {r['minutes']:.0f}분입니다. boss.percent 와 "
                             f"wild 의 count 에서 {n}번째 값을 고치세요")
    return lines


def check_walk(cli, design: dict, land) -> None:
    """칠한 뒤의 실제 타일로 다시 잰다. 물가는 지형 파일의 모양보다 두세 타일 넓어지기도 해서 끊긴 땅이 붙을 수 있다."""
    (w, h), r = land.SIZE, WIDE // 2
    cli.nearest_legal("Zerg Zergling", 1, 1, w, h)              # 타일 자료를 읽어 두게 한다
    ok = [[bool((p := cli._prop_at(x, y)) and p[1]) for x in range(w)] for y in range(h)]
    wide = {(x, y) for y in range(r, h - r) for x in range(r, w - r)
            if ok[y][x] and sum(ok[y + j][x + i] for i in range(-r, r + 1) for j in range(-r, r + 1)) >= 7}
    big, small = parts(wide), parts({(x, y) for y in range(h) for x in range(w) if ok[y][x]})
    seen = {}
    for place, group in spots(design).items():
        home = None
        for name, (x, y) in group.items():     # 바닥 무늬 한 칸은 못 걷는 것도 있어 바로 옆까지 본다
            near = [(int(x) + i, int(y) + j) for i in (0, -1, 1) for j in (0, -1, 1)]
            spot = next((c for c in near if c in big), None)
            if spot is None:
                raise ValueError(f"{name} ({x}, {y}): 칠하고 나니 큰 유닛이 설 수 없습니다. 물가에서 더 떨어뜨리세요")
            home = home or big[spot]
            if big[spot] != home:
                raise ValueError(f"{name} {spot}: 칠하고 나니 길이 끊겼습니다. 지형 파일의 길을 더 넓히세요")
            other = seen.setdefault(small[spot], place)
            if other != place:
                raise ValueError(f"{place}와 {other}가 걸어서 이어집니다 ({name}). 사이의 물을 6타일 넘게 벌리세요")
