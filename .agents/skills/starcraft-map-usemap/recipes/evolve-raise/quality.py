"""최소 품질 검사. 설계가 기준에 못 미치면 무엇이 왜 안 되는지와 고칠 방향을 알려 주고 멈춘다.

기준값과 근거는 NOTES.md 의 '최소 품질' 에 있다.
"""
from __future__ import annotations

import math

import recipe
import simulate
import spec
import terrain

LAND_SHARE = (.30, .80)                       # 맵에서 걷는 땅의 비율
STRAIGHT = 14                                 # 가장자리가 이보다 길게 곧으면 네모 칸처럼 보인다 (타일)
WIDE = 3                                      # 가장 큰 유닛이 지나갈 길의 반지름을 포함한 폭 (타일)
SOLO_WIN, LAZY_WIN, RASH_WIN = .6, .15, .5    # 상식대로 하면 이만큼은 이기고, 게으르면 이만큼 넘게 못 이긴다
NEW_WIN = (.1, .8)                            # 조심성이 모자란 사람이 혼자 할 때
MINUTES = (12, 45)
STEP = (1, 12)                                # 새끼 되기, 단계마다, 주인 잡기까지 하나하나에 걸리는 시간 (분)
LONGEST = .6                                  # 한 단계가 한 판에서 차지해도 되는 가장 큰 몫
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
    for k, z in enumerate(design["zones"]):
        for key in ("dens", "births"):
            field |= {f"zones[{k}].{key}[{i}]": s for i, s in enumerate(z.get(key, []))}
    field |= {f"plankton.spots[{i}]": s for i, s in enumerate(design["plankton"]["spots"])}
    boss = design["boss"]
    island = {"boss.at": boss["at"], "gate.arrive": design["gate"]["arrive"], "gate.out": design["gate"]["out"]}
    back = {"backstage.start": design["backstage"]["start"]}
    for key in ("choices", "messengers", "revives"):
        back |= {f"backstage.{key}[{i}]": s for i, s in enumerate(design["backstage"][key])}
    return {"놀이터": field, "섬": island, "대기실": back}


def inspect(design: dict, where: str, stats: dict, play: bool = True, land=None) -> tuple:
    """설계를 모두 검사한다. 고칠 것은 종류별로 묶어 한 번에 알려 준다. (지형, 모의 결과 줄) 을 돌려준다."""
    spec.check_format(design)
    land = land or recipe.load_land(design, where)
    spec.gather(lambda: recipe.check_design(design, stats), lambda: check_ground(design, land))
    return land, check_play(design, land, stats) if play else []


def check_ground(design: dict, land) -> None:
    """지형: 크기, 바닥 이름, 이어짐과 끊김, 자리마다 같은 조건, 밋밋하지 않은지."""
    (w, h), bad = land.SIZE, spec.Faults()
    no, file = lambda where, why: bad.add("지형", where, why), design["terrain"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        no(f"{file} SIZE", f"{w}x{h} 는 게임이 받지 않습니다. 64, 96, 128, 192, 256 가운데서 고르세요")
        bad.stop()
    area = [(x, y) for y in range(h) for x in range(w) if land.land(x, y)]
    floors = {}
    for x, y in area:
        floors[land.floor(x, y)] = floors.get(land.floor(x, y), 0) + 1
    if land.TILESET not in terrain.FLOORS:
        no(f"{file} TILESET", f"{land.TILESET}번은 쓸 수 없습니다. {', '.join(map(str, terrain.FLOORS))} 가운데서 고르세요")
    else:
        void, rims, build, walk = terrain.FLOORS[land.TILESET]
        if land.VOID != void:
            no(f"{file} VOID", f"이 타일셋의 못 걷는 바닥은 {void} 입니다 (지금 {land.VOID})")
        if land.RIM not in rims:
            no(f"{file} RIM", f"물가에 닿는 땅은 {', '.join(rims)} 입니다 (지금 {land.RIM})")
        if wrong := [f for f in floors if f not in build + walk]:
            no(f"{file} floor()", f"쓸 수 없는 바닥: {', '.join(map(str, wrong))}. 쓸 수 있는 것: {', '.join(build + walk)}")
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
            first = next(iter(ground.values()))
            lost = [n for n, m in ground.items() if m != first]
            no(f"{file} land()", f"{place}의 길이 끊겼습니다: {', '.join(lost[:6])} 에 갈 수 없습니다. 길을 {WIDE + 2}타일보다 넓히세요")
    # 칠하면 물가가 넓어지므로 땅을 두 타일씩 부풀려도 떨어져 있어야 한다
    grown = {(x + i, y + j) for x, y in area
             for i, j in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2), (1, 1), (-1, 1), (1, -1), (-1, -1))}
    swollen, isles = parts(grown), {}
    for place, group in groups.items():
        for name, s in group.items():
            if name not in homeless:
                isles.setdefault(swollen[tuple(map(int, s))], {}).setdefault(place, name)
    for joined in isles.values():
        if len(joined) > 1:
            no(f"{file} land()", f"{', '.join(joined)} 이 붙어 있습니다 ({', '.join(joined.values())}). 놀이터, 섬, 대기실은 서로 "
                                 "끊긴 땅이어야 합니다. 사이에 못 걷는 바닥을 6타일 넘게 두세요")
    for i, (x, y) in enumerate(design["backstage"]["labs"]):
        if not all(land.land(x + a, y + b) for a in range(recipe.LAB[0]) for b in range(recipe.LAB[1])):
            no(f"backstage.labs[{i}]", f"건물 터 {recipe.LAB[0]}x{recipe.LAB[1]} 타일이 모두 땅이어야 합니다")
    ground, near = simulate.Map(land), {}
    for i, z in enumerate(design["zones"]):
        for k, b in enumerate(z.get("births", [])):
            near[f"zones[{i}].births[{k}]"] = sum(ground.dist(b, s) < 30 for s in design["plankton"]["spots"])
    if near and not homeless and (min(near.values()) < 2 or max(near.values()) > 3 * min(near.values())):
        few = [f"{n} {c}곳" for n, c in near.items() if c == min(near.values())]
        no("plankton.spots", f"태어나는 곳마다 30타일 안의 첫 먹이 자리가 {min(near.values())}~{max(near.values())}곳으로 모자라거나 "
                             f"너무 다릅니다. 가까이에 더 둘 곳: {', '.join(few[:6])}")
    share = len(area) / (w * h)
    if not LAND_SHARE[0] <= share <= LAND_SHARE[1]:
        no(f"{file} land()", f"걷는 땅이 맵의 {share:.0%} 입니다. {LAND_SHARE[0]:.0%}~{LAND_SHARE[1]:.0%} 로 하세요. "
                             "너무 많으면 벌판이고 너무 적으면 비좁습니다")
    if len([f for f, n in floors.items() if n > .06 * len(area)]) < 3:
        no(f"{file} floor()", f"바닥이 밋밋합니다: {floors}. 구역마다 바닥을 다르게 해 세 가지 넘게 쓰세요")
    run, where = straight(land)
    if run > STRAIGHT:
        no(f"{file} land()", f"가장자리가 {run}타일이나 곧습니다 ({where}). 네모 칸처럼 보이니 wave 로 흔드세요")
    bad.stop()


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

    bad = spec.Faults()
    no = lambda where, why: bad.add("난이도와 시간", where, why)
    count = recipe.stage_count(design)
    hints = [("cell.clone_food, cell.clones, plankton", "첫 진화까지", "값과 횟수를 {}고 먹이가 나오는 간격을 {}세요", ("내리", "줄이"), ("올리", "늘리")),
             *((f"prices.evolve[{k}]", f"{k + 1}단계에서 {k + 2}단계까지", "값을 {}거나 그때 잡을 동물의 food 나 count 를 {}세요",
                ("내리", "올리"), ("올리", "내리")) for k in range(count - 1))]
    if design["lines"][0].get("fuse"):
        hints.append(("prices.fuse, lines[].fuse.needs", "합칠 때까지", "값과 마릿수를 {}거나 잡을 동물의 food 를 {}세요", ("내리", "올리"), ("올리", "내리")))
    hints.append(("boss.hp, boss.armor", "마지막 단계에서 주인을 잡을 때까지", "체력과 방어를 {}거나 우두머리의 damage 를 {}세요",
                  ("내리", "올리"), ("올리", "내리")))

    def pace(where, name, r):
        """한 판 전체와 단계 하나하나의 시간. 한 곳에서 오래 막히고 다른 곳은 휙 지나가면 안 된다."""
        lines[-1] += ", 단계마다 " + " ".join(f"{s:.1f}" for s in r["steps"]) + "분"
        if not MINUTES[0] <= r["minutes"] <= MINUTES[1]:
            no("prices.evolve, boss.hp", f"{name}: 한 판이 {r['minutes']:.0f}분입니다. {MINUTES[0]}~{MINUTES[1]}분이 되게 "
                                         f"{'올리' if r['minutes'] < MINUTES[0] else '내리'}세요")
        for step, (path, when, how, down, up) in zip(r["steps"], hints):
            if step < STEP[0]:
                no(path, f"{name}: {when} {step:.1f}분입니다. {STEP[0]}분은 넘게 " + how.format(*up))
            elif step > min(STEP[1], LONGEST * r["minutes"]):
                no(path, f"{name}: {when} {step:.1f}분이나 걸립니다 (한 판 {r['minutes']:.0f}분). {STEP[1]}분과 한 판의 {LONGEST:.0%} 아래로 "
                         + how.format(*down))

    for k, line in enumerate(design["lines"], 1):
        name = names[line["stages"][0]["id"]]
        r = note(f"혼자, {name}", run(["상식대로"], [k]))
        if r["win"] < SOLO_WIN:
            no(f"lines[{k - 1}]", f"혼자 {name} 갈래로는 깨기 어렵습니다 (승률 {r['win']:.0%}, 안 끝남 {r['late']:.0%}). 이 갈래의 hp 와 "
                                  "damage 를 올리세요. 모든 갈래가 그러면 boss.hp, boss.armor, prices.evolve 를 내리세요")
        else:
            pace(f"lines[{k - 1}]", name, r)
        if r["gap"] > GAP:
            no("wild[].count, wild[].every", f"{name}: 먹을 것 없이 {r['gap']:.0f}초를 보냅니다. 마릿수를 늘리거나 간격을 줄이세요")
    for plan in ("새끼만 늘리기", "세포로 버티기", "업그레이드만"):
        r = note(f"혼자, {plan}", run([plan]))
        if r["win"] > LAZY_WIN:
            no("boss.armor", f"'{plan}'만 해도 {r['win']:.0%} 이깁니다. 올려서 큰 동물만 상처를 내게 하세요")
    r = note("혼자, 처음 하는 사람", run(["처음 하는 사람"], n=2 * games))
    if not NEW_WIN[0] <= r["win"] <= NEW_WIN[1]:
        no("wild[].count, boss.damage", f"처음 하는 사람이 혼자 {r['win']:.0%} 이깁니다. {NEW_WIN[0]:.0%}~{NEW_WIN[1]:.0%} 가 되도록 "
           f"센 동물의 수와 보스 피해를 {'올리' if r['win'] > NEW_WIN[1] else '내리'}세요")
    r = note("혼자, 막 하기", run(["막 하기"], n=games))
    if r["win"] > RASH_WIN or r["lose"] == 0:
        no("wild[].count, boss.damage", f"너무 쉽습니다. 조심하지 않아도 {r['win']:.0%} 이기고 {r['lose']:.0%} 집니다. "
                                        "센 동물을 일찍, 더 많이 내보내거나 보스 피해를 올리세요")
    for n in sorted({2, design["seats"]} & set(range(2, design["seats"] + 1))):
        r = note(f"{n}명", run(["상식대로"] * n))
        if r["win"] < SOLO_WIN or not MINUTES[0] <= r["minutes"] <= MINUTES[1]:
            no(f"boss.percent[{n - 1}], wild[].count[{n - 1}]", f"{n}명이면 승률 {r['win']:.0%}, {r['minutes']:.0f}분입니다. "
               f"승률 {SOLO_WIN:.0%} 넘게, {MINUTES[0]}~{MINUTES[1]}분이 되게 고치세요")
    bad.stop()
    return lines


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
                no(name, f"{place}와 {other}가 걸어서 이어집니다. {design['terrain']} 에서 사이의 물을 6타일 넘게 벌리세요")
    bad.stop()
