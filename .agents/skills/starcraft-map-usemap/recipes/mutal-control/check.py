"""설계가 원본의 핵심과 최소 품질을 지키는지 본다. 어긋나면 맵을 만들지 않는다.

모든 함수는 (무엇이 문제인가, 어떻게 고치나) 의 목록을 돌려준다. 비었으면 통과다.
"""
from __future__ import annotations

import math

import balance
import rules
import simulate

NUMBERS = {                                  # 이름: (가장 작게, 가장 크게, 까닭)
    "players": (1, 6, "Player 7 과 8 은 소품과 적이 씁니다"),
    "goal": (6, 40, "너무 짧으면 보스만 보다 끝나고, 너무 길면 한 판이 한 시간을 넘습니다"),
    "lives": (1, 5, "원본은 2 입니다"),
    "lives_cap": (2, 9, "목숨을 이만큼 쌓으면 맨 위 번호만 나옵니다"),
    "boss_from": (3, 39, "이 단계부터 맨 위 번호만 나옵니다"),
    "squad": (6, 11, "한 부대는 12칸입니다. 한 칸은 뭉치는 데 쓸 애벌레 몫입니다"),
    "stars": (5, 60, "나온 번호를 이만큼 더하면 미네랄을 하나 받습니다"),
    "upgrade_max": (1, 9, "업그레이드 단계 수"),
    "intro_time": (3, 60, "시작하고 첫 추첨까지의 초"),
    "boss_weight": (1, 100, "추첨에서 맨 위 번호가 나올 몫"),
}


def design(game: dict, spots) -> list[tuple[str, str]]:
    """수치와 목록의 꼴, 그리고 원본의 핵심(번호 추첨, 번호마다 다른 적, 기믹 보스)이 있는가."""
    out = []

    def need(ok, what, how):
        if not ok:
            out.append((what, how))
    for key, (low, high, why) in NUMBERS.items():
        need(isinstance(game.get(key), int) and low <= game[key] <= high, f"{key} = {game.get(key)}", f"{low}~{high} 로 적으세요. {why}")
    for key in ("roles", "gift", "levels", "bosses"):
        need(game.get(key), f"{key} 가 없습니다", "NOTES.md 의 '새 맵을 설계하는 순서' 를 보세요")
    known = set(NUMBERS) | {"roles", "gift", "levels", "bosses", "concept", "worries", "ground", "text"}
    for key in sorted(set(game) - known):
        need(False, f"모르는 값 {key}", "이름을 고치거나 지우세요. 골격에 없는 규칙은 --extra-triggers 로 얹습니다")
    need(str(game.get("concept", "")).strip() and len(game.get("worries", [])) >= 2,
         "concept 한 문장이나 worries 두 가지가 없습니다", "무엇이 재미인지 먼저 정해야 적과 지형을 고를 수 있습니다")
    if out:
        return out
    roles = game["roles"]
    # 모르는 칸을 조용히 넘기면 적은 대로 되지 않은 맵이 나온다. 능력치는 맵 전체에서 유닛마다 하나뿐이다.
    for where, item, fine in [("gift", game["gift"], {"weight"})] + [(f"roles.{r}", s, {"unit", "stats", "chase"}) for r, s in roles.items()] + [
            (f"roles.{r}.stats", s.get("stats", {}), {"hp", "shields", "armor"}) for r, s in roles.items()] + [
            (f"levels.{x['id']}", x, {"id", "weight", "foes"}) for x in game["levels"]] + [
            (f"bosses.{x['id']}", x, {"id", "role", "at", "weight", "gimmick", "guards"}) for x in game["bosses"]]:
        for key in sorted(set(item) - fine):
            need(False, f"{where}: 모르는 칸 {key}", f"쓸 수 있는 칸: {', '.join(sorted(fine))}. 체력·방패·방어력은 roles 의 stats 에만 적습니다. "
                 "번호마다 다르게 줄 수 없으니 다른 유닛으로 역할을 하나 더 만드세요")
    for r, s in roles.items():
        for key, value in s.get("stats", {}).items():
            need(isinstance(value, int) and (key != "hp" or value >= 1) and 0 <= value <= (255 if key == "armor" else 9999),
                 f"roles.{r}.stats.{key} = {value}", "정수로 적으세요. hp 는 1~9999, shields 는 0~9999, armor 는 0~255")
    need("wing" in roles, "roles 에 wing 이 없습니다", "조종할 유닛을 wing 역할로 적으세요")
    need(game["boss_from"] < game["goal"], "boss_from 이 goal 보다 작지 않습니다", "끝의 몇 단계는 보스만 나와야 고비가 생깁니다")
    need(game["lives_cap"] > game["lives"], "lives_cap 이 lives 보다 크지 않습니다", "처음부터 보스만 나오게 됩니다")
    need(5 <= len(game["levels"]) <= 20, f"levels 가 {len(game['levels'])}개입니다", "번호는 5~20개입니다. 뽑을 때마다 다른 적이 나와야 합니다")
    need(2 <= len(game["bosses"]) <= 8, f"bosses 가 {len(game['bosses'])}개입니다", "보스는 2~8개입니다. 스위치 셋으로 고릅니다")
    for kind in ("levels", "bosses"):
        ids = [x["id"] for x in game[kind]]
        need(len(set(ids)) == len(ids), f"{kind} 에 같은 id 가 있습니다", "id 를 다르게 적으세요")
    for x in [game["gift"], *game["levels"], *game["bosses"]]:
        need(isinstance(x.get("weight"), int) and x["weight"] >= 1, f"{x.get('id', 'gift')} 의 weight", "1 이상의 정수로 적으세요. 클수록 자주 나옵니다")
    foes = [r for r in roles if r != "wing"]

    def group(where, items):
        for item in items:
            ok = isinstance(item, list) and len(item) == 3
            need(ok, f"{where}: {item}", "[역할, 수, 자리] 로 적으세요")
            if ok:
                role, count, spot = item
                need(role in foes, f"{where}: 모르는 역할 {role}", f"쓸 수 있는 것: {', '.join(foes)}")
                need(isinstance(count, int) and 1 <= count <= 40, f"{where}: {role} {count}기", "1~40기로 적으세요")
                need(spot == "spread" or spot in spots, f"{where}: 모르는 자리 {spot}", f"쓸 수 있는 것: spread, {', '.join(spots)}")
    for x in game["levels"]:
        need(x.get("foes"), f"번호 {x['id']} 에 적이 없습니다", "foes 에 [역할, 수, 자리] 를 적으세요")
        group(f"번호 {x['id']}", x.get("foes", []))
    looks = {tuple(sorted({f[0] for f in x.get("foes", [])})) for x in game["levels"]}
    need(len(looks) >= min(5, len(game["levels"])), f"적의 조합이 {len(looks)}가지뿐입니다",
         "번호마다 다른 적이 나오는 것이 이 맵의 핵심입니다. 수만 늘리지 말고 종류를 바꾸세요")
    for b in game["bosses"]:
        where = f"보스 {b['id']}"
        need(b.get("role") in foes, f"{where}: 모르는 역할 {b.get('role')}", f"쓸 수 있는 것: {', '.join(foes)}")
        need(b.get("at") in spots, f"{where}: 모르는 자리 {b.get('at')}", f"at 에 자리 하나를 적으세요: {', '.join(spots)}")
        group(where, b.setdefault("guards", []))
        trick = b.get("gimmick", {})
        want = rules.GIMMICKS.get(trick.get("kind"))
        need(want is not None, f"{where}: 모르는 기믹 {trick.get('kind')}", f"쓸 수 있는 것: {', '.join(rules.GIMMICKS)}")
        if want is None:
            continue
        need(set(trick) - {"kind"} == want, f"{where}: 기믹 값이 맞지 않습니다", f"{trick['kind']} 에는 {', '.join(sorted(want)) or '더 적을 값이 없'}{'' if want else '습니다'}{'가 필요합니다' if want else ''}")
        if set(trick) - {"kind"} != want:
            continue
        if "every" in trick:
            need(3 <= trick["every"] <= 40, f"{where}: every {trick['every']}초", "3~40초로 적으세요")
        if "size" in trick:
            need(2 <= trick["size"] <= 8, f"{where}: size {trick['size']}타일", "2~8 타일로 적으세요. 사거리보다 크면 때릴 수 없습니다")
        if "foe" in trick:
            group(where + " foe", [[*trick["foe"], "spread"]])
            need(1 <= trick["max"] <= 20, f"{where}: max {trick['max']}", "1~20 으로 적으세요")
        if "percents" in trick:
            need(2 <= len(trick["percents"]) <= 12 and all(1 <= p <= 100 for p in trick["percents"]), f"{where}: percents", "1~100 을 2~12개 적으세요")
        if "most" in trick:
            need(1 <= trick["most"] <= game["squad"], f"{where}: most {trick['most']}", "한 번에 죽는 수입니다. 편대 수를 넘지 않게 적으세요")
    kinds = {b.get("gimmick", {}).get("kind") for b in game["bosses"]} - {"none"}
    need(len(kinds) >= 2, "보스 기믹이 한 가지뿐입니다", "보스마다 푸는 법이 달라야 합니다. 기믹을 두 가지 이상 쓰세요")
    return out


# --- 지형 ---

def _flood(grid, starts) -> set:
    seen, todo = set(starts), list(starts)
    while todo:
        x, y = todo.pop()
        for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= b < len(grid) and 0 <= a < len(grid[0]) and grid[b][a] and (a, b) not in seen:
                seen.add((a, b))
                todo.append((a, b))
    return seen


def land(grid, ground, reach: float) -> list[tuple[str, str]]:
    """싸움터 하나의 걷기 칸(타일당 4x4)으로 잰다. reach 는 가장 먼 적 사거리(타일)."""
    out = []
    h, w = len(grid), len(grid[0])
    edge = sum(map(sum, (grid[0], grid[-1]))) + sum(r[0] + r[-1] for r in grid)
    if edge:
        out.append((f"땅이 싸움터 가장자리에 닿습니다 ({edge}칸)", "모양을 안쪽으로 줄이세요. 붓이 옆으로 4타일쯤 번집니다"))
    boxes = {}
    for name, (x, y) in ground.spots.items():
        boxes[name] = [(a, b) for b in range(max(y - 2, 0) * 4, (y + 3) * 4) for a in range(max(x - 2, 0) * 4, (x + 3) * 4)
                       if b < h and a < w]
        part = sum(grid[b][a] for a, b in boxes[name]) / len(boxes[name])
        if part < .8:
            out.append((f"SPOTS 의 자리 {name} 의 {100 * part:.0f}%만 땅입니다", "땅 유닛이 나올 자리가 모자랍니다. 자리를 안쪽으로 옮기거나 땅을 넓히세요"))
        d = math.hypot(x - ground.start[0], y - ground.start[1])
        if d < reach + 4:
            out.append((f"자리 {name} 이 편대가 나오는 곳에서 {d:.0f}타일입니다", f"나오자마자 맞습니다. {reach + 4:.0f}타일 넘게 떼세요"))
    names = list(boxes)
    seed = [c for c in boxes[names[0]] if grid[c[1]][c[0]]]
    if seed:
        main = _flood(grid, seed[:1])
        for name in names[1:]:
            inside = sum(c in main for c in boxes[name])
            if inside < len(boxes[name]) * .5:
                out.append((f"자리 {names[0]} 에서 {name} 으로 걸어갈 수 없습니다", "적이 자리 사이를 돌아다녀야 합니다. 다리(path)로 잇거나 물길을 줄이세요"))
    part = sum(map(sum, grid)) / (w * h)
    if not .2 <= part <= .7:
        out.append((f"땅이 싸움터의 {100 * part:.0f}%입니다", "20~70% 로 맞추세요. 물이 모자라면 쉴 곳이 없고 땅이 모자라면 적이 한곳에 몰립니다"))
    # 물 위에 사거리 밖 쉴 자리가 있는가: 땅에서 4타일 넘게 떨어진 물
    coast = [(a, b) for b in range(2, h, 4) for a in range(2, w, 4) if grid[b][a]]
    calm = sum(1 for b in range(2, h, 4) for a in range(2, w, 4) if not grid[b][a]
               and all(abs(a - c) > 16 or abs(b - d) > 16 or math.hypot(a - c, b - d) > 16 for c, d in coast))
    if calm < 25:
        out.append((f"땅에서 4타일 넘게 떨어진 물이 {calm}타일뿐입니다", "쏘고 물러나 쉴 물을 한 곳은 넓게 두세요"))
    # 반듯한 네모인가: 땅의 둘레를 같은 넓이 네모의 둘레와 견준다
    rim = sum(1 for b in range(h) for a in range(w) if grid[b][a]
              for c, d in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)) if not (0 <= d < h and 0 <= c < w and grid[d][c]))
    area = sum(map(sum, grid))
    if area and rim / (4 * math.sqrt(area)) < 1.6:
        out.append(("땅이 거의 네모이거나 한 덩어리입니다", "rough 로 가장자리를 흔들고, 웅덩이·다리·골짜기로 모양을 나누세요"))
    if len({n for n, _f in ground.layers}) < 3:
        out.append(("바닥이 두 가지뿐입니다", "layers 에 얼룩(patches)을 두 가지 넘게 넣으세요. 한 가지 흙은 빈 벌판으로 보입니다"))
    return out


# --- 승산 ---

def verdict(plan: dict, seeds: int) -> list[tuple[str, str]]:
    """승산 판정. 한두 가지만 걸리면 판 수가 적어 튄 것일 수 있으니 세 배로 다시 세어 정한다."""
    out = odds(plan, balance.table(plan, seeds))
    return odds(plan, balance.table(plan, seeds * 3)) if 0 < len(out) <= 2 else out


def odds(plan: dict, rows: dict) -> list[tuple[str, str]]:
    """rows 는 balance.table 의 결과."""
    out = []
    names = [e[0] for e in balance.encounters(plan)]
    field = {x["id"]: f"{kind}.{x['id']}" for kind in ("levels", "bosses") for x in plan[kind]}      # 고칠 칸
    best = lambda hand, name: max(c[0] for c in rows[hand][name])
    for i, name in enumerate(names):
        if best("skilled", name) < .6:
            out.append((f"{field[name]}: 잘하는 손도 {100 * best('skilled', name):.0f}%만 이깁니다", "못 깨는 번호입니다. 적 수를 줄이거나, 뭉쳐 나오지 않게 자리를 나누거나, 기믹을 늦추세요"))
        if i >= len(plan["levels"]) // 3 and rows["standing"][name][0][0] > .7:    # 앞쪽 번호는 쉬워도 된다
            out.append((f"{field[name]}: 어택땅만 찍어도 {100 * rows['standing'][name][0][0]:.0f}% 이깁니다", "조종할 까닭이 없는 번호입니다. 적을 늘리세요"))
    got = {h: balance.summary(plan, rows[h]) for h in rows}
    for hand, low, high, small, big in (
            ("standing", 0, .03, "", "가만히 있어도 깨집니다. 적을 늘리세요"),
            ("clumsy", 0, .5, "", "서툰 손에게도 쉽습니다. 뒤쪽 번호와 보스를 세게 하세요"),
            ("average", .1, .85, "보통 손이 깨기에 너무 어렵습니다. 앞쪽 번호를 줄이거나 목숨을 늘리세요", "보통 손에게 너무 쉽습니다. 뒤쪽 번호와 보스를 세게 하세요"),
            ("skilled", .6, 1, "잘하는 손도 깨기 어렵습니다. 이긴 비율이 낮은 번호부터 줄이세요", "")):
        if not low <= got[hand]["clear"] <= high:
            out.append((f"{hand} 손이 끝까지 깨는 비율이 {100 * got[hand]['clear']:.0f}% 입니다 (바라는 폭 {100 * low:.0f}~{100 * high:.0f}%)",
                        small if got[hand]["clear"] < low else big))
    for habit in balance.HABITS:            # 한 가지 버릇으로는 못 넘는 번호가 적어도 하나 있어야 한다
        stuck = [n for n in names if rows[habit][n][0][0] <= .5 and max(rows[h][n][0][0] for h in ("average", "skilled")) >= .7]
        if not stuck:
            how = {"tight": "뭉치면 한꺼번에 맞는 적(아콘, 커세어, 발키리)이나 strike 보스를 넣으세요",
                   "loose": "흩어지면 한 기씩 녹는 적(마린 떼, 히드라)을 늘리세요",
                   "camper": "쉬는 동안 쫓아오는 적(chase 를 켠 스커지, 레이스)이나 summon 보스를 넣으세요"}[habit]
            out.append((f"{habit} 한 가지만 되풀이해도 막히는 번호가 없습니다", how))
    n = len(plan["levels"])
    third = max(1, n // 3)
    early, late = (sum(rows["average"][x][0][0] for x in part) / third for part in (names[:third], names[n - third:n]))
    if early < late + .05:
        out.append((f"앞 번호({100 * early:.0f}%)가 뒤 번호({100 * late:.0f}%)보다 쉽지 않습니다", "번호가 클수록 어려워야 숫자를 보고 긴장합니다. 적을 옮기거나 차례를 바꾸세요"))
    quick = [x for x in names if rows["skilled"][x][0][1] < 10]
    if quick:
        out.append((f"10초도 안 돼 끝나는 번호: {', '.join(field[x] for x in quick)}", "숫자가 멈추고 싸움까지 기다린 시간보다 짧습니다. foes 의 수를 늘리세요"))
    slow = [x for x in names if rows["skilled"][x][0][1] > 110]
    if slow:
        out.append((f"한 번 싸우는 데 110초가 넘는 번호: {', '.join(field[x] for x in slow)}", "체력이 너무 많거나 쫓아가기 어렵습니다. 적의 체력이나 수를 줄이세요"))
    if not 8 <= got["skilled"]["minutes"] <= 60:
        out.append((f"끝까지 {got['skilled']['minutes']:.0f}분 걸립니다", "8~60분이 되게 goal 이나 적 수를 바꾸세요"))
    return out


def flow(text: str, plan: dict) -> list[tuple[str, str]]:
    """트리거를 그대로 돌려 승리와 패배가 모두 나고 멈추지 않는지 본다."""
    out, wing, last = [], plan["roles"]["wing"]["unit"], plan["players"]
    run = lambda **kw: simulate.play(text, wing, rules.NEST, rules.COUNTERS, rules.FIGHT, limit=30000, **kw)
    for win, want in ((1., "Victory"), (0., "Defeat")):
        w = run(present=[1], win=win)
        if w.ended.get("Player 1") != want:
            out.append((f"늘 {'이기는' if win else '지는'} 판이 {want} 로 끝나지 않습니다", "얹은 트리거가 phase 나 목숨을 건드리는지 보세요"))
        lost = sorted({f"{act}({who})" for _me, act, who in w.ignored})
        if lost:
            out.append((f"게임이 무시하는 자리에 쓰는 동작: {', '.join(lost)}", "빈자리와 Player 9~12 에는 안 먹힙니다. 판 전체의 값은 Player 8 의 죽은 수 칸에 두세요"))
    if run(present=[last], win=1.).ended.get(f"Player {last}") != "Victory":        # 앞자리가 비어도 되는가
        out.append((f"Player {last} 자리에 혼자 앉으면 끝나지 않습니다", "얹은 트리거가 Player 1 이 있다고 보는지 살피세요"))
    return out
