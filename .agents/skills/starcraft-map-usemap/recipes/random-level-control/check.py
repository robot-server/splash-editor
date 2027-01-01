"""설계가 놀 수 있는 맵이 되는지 본다.

거절하는 것은 못 노는 것뿐이다: 끝이 안 남, 고른 난이도와 다름, 갈 수 없는 자리, 게임이 못 하는 것. 취향은 알려 주기만 한다.
함수마다 (거절할 것, 알릴 것) 을 돌려준다. 저마다 (무엇이 문제인가, 어떻게 고치나) 의 목록이다.
"""
from __future__ import annotations

import json
import math
import os
import re

import balance
import kit
import rules
import simulate

# 보통 손이 끝까지 깨는 비율의 폭
DIFFICULTY = {"아주 쉬움": (.85, 1), "쉬움": (.6, 1), "보통": (.35, .8), "어려움": (.12, .45), "아주 어려움": (.02, .2), "극악": (0, .06)}
BEND = {"stand": "어택땅만 찍어도 이긴다", "similar": "예시나 앞서 만든 맵과 닮았다", "players": "사람 자리를 남긴다", "upgrades": "공·방업을 0~255단계보다 좁게 연다"}
NUMBERS = {                                  # 이름: (가장 작게, 가장 크게, 까닭)
    "players": (1, rules.SEATS, "Player 8 은 적이 씁니다"),
    "goal": (1, 60, "깨야 하는 단계 수입니다"),
    "lives": (1, 20, "전멸할 때마다 하나씩 줄어듭니다"),
}
RULES = {                                    # rules 의 칸: 쓸 수 있는 값이나 (작게, 크게), 뜻
    "order": (None, 'once(추첨, 번호마다 한 번씩만), no_repeat(추첨, 바로 앞과 다른 번호), random(추첨, 되풀이됨), 또는 단계마다 나올 id 목록 ["a", "b", ...]'),
    "finish": (("first", "all", "team"), "first 먼저 깬 사람만 이김, all 저마다 깨고 다 깬 사람이 함께 이김, team 단계와 목숨을 함께 씀"),
    "last_one": (("win", "play"), "first 에서 혼자 남았을 때 바로 이길지, 끝까지 할지"),
    "refill": (("new", "keep", "heal"), "단계마다 편대를 새로 줄지(new), 살아남은 편대로 이어 갈지(keep), 이어 가되 체력을 채울지(heal)"),
    "view": (("own", "watch"), "내 싸움터만 보이게 할지, 남의 싸움터도 구경하게 할지"),
    "spin": (tuple(rules.SPINS), "숫자가 도는 연출. long 5초쯤, short 1초쯤, none 바로 나옴"),
    "energy": (("full", "spend"), "적의 마나. full 늘 가득 채운다, spend 쓰면 준다"),
    "notice": ((.5, 10), "무엇이 나올지 알리고 싸움이 시작될 때까지의 초"),
    "intro": ((1, 60), "맵이 시작하고 첫 단계까지의 초"),
    "give_up": ((True, False), "포기 버튼을 둘지"),
    "board": (None, "순위표에 번갈아 보일 것. stage, lives, minerals 가운데서. 없으면 []"),
    "boss_from": ((1, 60), "이 단계부터 보스만 나온다. 없으면 null. order 가 추첨일 때만"),
    "lives_cap": ((2, 30), "목숨을 이만큼 쌓으면 보스만 나온다. 없으면 null. order 가 추첨일 때만"),
}
KEYS = {"concept", "worries", "difficulty", "rules", "squad", "stars", "upgrades", "roles", "gift", "levels", "bosses", "boss_weight",
        "sounds", *NUMBERS}
WHY = {"concept": "컨셉 한 문장", "worries": "계속 하게 될 고민 목록", "difficulty": f"{', '.join(DIFFICULTY)} 가운데 하나나 보통 손이 깨는 비율 [0.1, 0.3]",
       "rules": "한 판의 규칙", "squad": '받는 편대 [["wing", 11]]', "stars": "나온 번호를 이만큼 더하면 미네랄 1. 안 쓰면 0",
       "upgrades": f"{rules.SHOP}. 안 적은 칸은 이 값이다. 업그레이드가 없으면 null", "roles": "유닛 역할",
       "gift": '싸우지 않고 하나 받는 0번 {"weight", "rewards"}. 없으면 null', "levels": "번호마다의 적", "bosses": "보스 목록. 없으면 []",
       "boss_weight": "추첨에서 보스가 나올 몫. 보스가 없으면 0", "sounds": '{"tick", "stop", "good"} 가운데 쓸 것. 조용하게 하려면 {}'}


def design(game: dict, spots) -> tuple[list, list]:
    """칸과 값의 꼴."""
    bad, notes = [], []

    def need(ok, what, how):
        if not ok:
            bad.append((what, how))
        return ok
    for key in sorted(KEYS - set(game)):
        need(False, f"{key} 를 안 정했습니다", WHY.get(key) or "{}~{}. {}".format(*NUMBERS[key]))
    for key in sorted(set(game) - KEYS - {"ground", "text", "bend"}):
        need(False, f"모르는 값 {key}", "이름을 고치거나 지우세요. 골격에 없는 규칙은 --extra-triggers 로 얹습니다")
    for key, why in game.get("bend", {}).items():
        need(key in BEND and str(why).strip(), f"bend.{key}", f"풀 수 있는 것과 까닭만 적습니다: {', '.join(f'{k}({v})' for k, v in BEND.items())}")
    if bad:
        return bad, notes
    for key, (low, high, why) in NUMBERS.items():
        need(isinstance(game[key], int) and low <= game[key] <= high, f"{key} = {game[key]}", f"{low}~{high} 로 적으세요. {why}")
    need(game["players"] >= rules.SEATS or "players" in game.get("bend", {}), f"사람 자리를 {rules.SEATS - game['players']}개 남겼습니다",
         f"players 를 지우면 {rules.SEATS}명입니다. 사용자가 적은 인원을 바랐거나 컨셉에 꼭 필요하면 bend.players 에 까닭을 적으세요")
    rule, roles = game["rules"], game["roles"]
    for key, (fine, why) in RULES.items():
        if not need(key in rule, f"rules.{key} 를 안 정했습니다", why) or fine is None or rule[key] is None and key in ("boss_from", "lives_cap"):
            continue
        ok = rule[key] in fine if isinstance(fine[0], (str, bool)) else isinstance(rule[key], (int, float)) and fine[0] <= rule[key] <= fine[1]
        need(ok, f"rules.{key} = {rule[key]}", f"{why}. 쓸 수 있는 값: {', '.join(map(str, fine)) if isinstance(fine[0], (str, bool)) else f'{fine[0]}~{fine[1]}'}")
    for key in sorted(set(rule) - set(RULES) - {"cloak"}):
        need(False, f"rules: 모르는 칸 {key}", f"쓸 수 있는 칸: {', '.join(RULES)}, cloak")
    hard = game["difficulty"]
    need(hard in DIFFICULTY if isinstance(hard, str) else isinstance(hard, list) and len(hard) == 2 and 0 <= hard[0] < hard[1] <= 1, f"difficulty = {hard}", WHY["difficulty"])
    need(str(game["concept"]).strip() and game["worries"], "concept 나 worries 가 비었습니다", "무엇이 재미인지 먼저 정해야 적과 지형을 고를 수 있습니다")
    if bad:
        return bad, notes

    def whole(value, low, high):
        return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
    ids = [x.get("id") for x in [*game["levels"], *game["bosses"]]]
    need(ids and None not in ids and len(set(ids)) == len(ids), "levels 와 bosses 의 id 가 비었거나 겹칩니다", "번호와 보스마다 다른 id 를 하나씩 적으세요")
    listed = isinstance(rule["order"], list)
    if listed:
        lost = [x for x in rule["order"] if x not in ids]
        need(rule["order"] and not lost, f"rules.order 에 모르는 id {lost}", f"쓸 수 있는 것: {', '.join(map(str, ids))}")
        need(rule["spin"] == "none", "rules.spin 은 none 이어야 합니다", "차례가 정해진 맵에는 돌릴 숫자가 없습니다")
        if 0 < len(rule["order"]) < game["goal"]:
            notes.append((f"rules.order 는 {len(rule['order'])}개인데 {game['goal']}단계입니다", "모자란 단계는 처음부터 되풀이합니다"))
        idle = [x for x in ids if x not in rule["order"]]
        if idle or game["gift"]:
            notes.append(("차례가 정해진 맵이라 안 나오는 것이 있습니다: " + ", ".join(idle + ["gift"] * bool(game["gift"])), "order 에 넣거나 지우세요"))
    else:
        need(rule["order"] in ("once", "random", "no_repeat"), f"rules.order = {rule['order']}", RULES["order"][1])
        need(rule["order"] != "once" or game["bosses"], "보스가 없는데 번호가 한 번씩만 나옵니다", "다 나온 뒤에 나올 것이 없습니다. rules.order 를 no_repeat 이나 random 으로 하거나 bosses 를 적으세요")
        need(rule["order"] != "no_repeat" or len(game["levels"]) >= 2, "no_repeat 인데 번호가 하나입니다", "levels 를 둘 넘게 적거나 random 으로 하세요")
    need(len(game["levels"]) <= 30 and len(game["bosses"]) <= 8, "levels 는 30개, bosses 는 8개까지입니다", "스위치로 고르는 폭입니다")
    need(not (rule["boss_from"] or rule["lives_cap"]) or game["bosses"], "보스가 없는데 boss_from 이나 lives_cap 이 있습니다", "null 로 바꾸거나 bosses 를 적으세요")
    need(not rule["lives_cap"] or rule["lives_cap"] > game["lives"], "rules.lives_cap 이 lives 보다 크지 않습니다", "처음부터 보스만 나옵니다")
    need(not game["bosses"] or listed or whole(game["boss_weight"], 1, 1000), "boss_weight", "1 이상의 정수로 적으세요")
    need(isinstance(rule["board"], list) and set(rule["board"]) <= {"stage", "lives", "minerals"}, f"rules.board = {rule['board']}", RULES["board"][1])
    need(whole(game["stars"], 0, 200), f"stars = {game['stars']}", WHY["stars"])
    if rule["finish"] != "first" and rule["last_one"] == "win":
        notes.append(("rules.last_one 은 finish 가 first 일 때만 씁니다", "지금은 아무 일도 하지 않습니다"))
    shop = game["upgrades"]
    if shop is not None:
        ok = set(shop) == set(rules.SHOP) and all(whole(shop[k], 0, 255) for k in ("attack", "armor", "start")) and shop["attack"] + shop["armor"] \
            and all(not shop[k] or shop["start"] <= shop[k] for k in ("attack", "armor")) and whole(shop["cost"], 1, 1000) and whole(shop["step"], 0, 250)
        if need(ok, f"upgrades = {shop}", "attack 과 armor 는 끝 단계 0~255(0 이면 안 판다), start 는 시작 단계, cost 는 첫 값 1~1000, step 은 단계마다 오르는 값 0~250 입니다"):
            need("upgrades" in game.get("bend", {}) or all(shop[k] == rules.SHOP[k] for k in ("attack", "armor", "start")),
                 f"공·방업을 {shop['start']}단계에서 시작해 공업 {shop['attack']}, 방업 {shop['armor']}단계까지만 엽니다",
                 "attack, armor, start 를 지우면 0~255 단계입니다. 사용자가 바랐거나 낮게 막아야 놀이가 되면 bend.upgrades 에 까닭을 적으세요. 너무 쉬워서 막는 것이면 뒤에 나올 적을 더 세게 하세요")
            if shop["step"]:
                notes.append((f"업그레이드 값이 단계마다 {shop['step']}씩 오릅니다", "배운 맵은 오르지 않습니다. 쉬워서 올린 것이면 되돌리고 뒤에 나올 적을 더 세게 하세요"))

    # 역할
    ours = [x[0] for x in game["squad"] if isinstance(x, list) and len(x) == 2]
    need(ours and len(ours) == len(game["squad"]) and all(r in roles and whole(n, 1, 40) for r, n in game["squad"]) and len(set(ours)) == len(ours),
         f"squad = {game['squad']}", f"[[역할, 수], ...] 로 적으세요. 역할: {', '.join(roles)}")
    for r, s in roles.items():
        fine = {"unit", "stats"} | ({"move", "path"} if r not in ours else set())
        for key in sorted(set(s) - fine):
            need(False, f"roles.{r}: 모르는 칸 {key}", f"쓸 수 있는 칸: {', '.join(sorted(fine))}")
        for key, value in s.get("stats", {}).items():
            low, high = {"hp": (1, 9999), "shields": (0, 9999), "armor": (0, 255), "damage": (1, 9999)}.get(key, (1, 0))
            need(whole(value, low, high), f"roles.{r}.stats.{key} = {value}",
                 "hp 1~9999, shields 0~9999, armor 0~255, damage 1~9999 만 적습니다. 번호마다 다르게 줄 수 없으니 다른 유닛으로 역할을 하나 더 만드세요")
        if r not in ours:
            need(s.get("move") in ("guard", "roam", "hold", "chase"), f"roles.{r}.move = {s.get('move')}", "guard(가운데에 뭉쳐 지킨다), roam(자리 사이를 돈다), hold(나온 자리를 지킨다), chase(쫓아온다) 가운데 하나")
            need(all(x in spots for x in s.get("path", [])), f"roles.{r}.path 에 모르는 자리가 있습니다", f"쓸 수 있는 것: {', '.join(spots)}")
    foes = [r for r in roles if r not in ours]

    def group(where, items):
        for item in items:
            f = dict(zip(("role", "count", "at"), item)) if isinstance(item, list) and len(item) in (2, 3) else item
            if not need(isinstance(f, dict) and {"role", "count"} <= set(f) <= {"role", "count", "at", "after"}, f"{where}: {item}", "[역할, 수] 나 [역할, 수, 자리] 나 {role, count, at, after} 로 적으세요. 자리를 안 적으면 가운데입니다"):
                continue
            f = {"at": rules.CENTER, **f}
            need(f["role"] in foes, f"{where}: 모르는 역할 {f['role']}", f"쓸 수 있는 것: {', '.join(foes)}")
            need(whole(f["count"], 1, 60), f"{where}: {f['role']} {f['count']}기", "1~60기로 적으세요")
            at = [f["at"]] if isinstance(f["at"], str) else f["at"]
            need(at and all(x in ("spread", rules.CENTER) or x in spots for x in at), f"{where}: 모르는 자리 {f['at']}", f"쓸 수 있는 것: center, spread, {', '.join(spots)}, 또는 이름 목록")
            after = f.get("after")
            need(after is None or isinstance(after, dict) and len(after) == 1 and (whole(after.get("seconds"), 1, 600) or whole(after.get("left"), 0, 60)),
                 f"{where}: after {after}", '{"seconds": 싸움이 시작되고 몇 초 뒤} 나 {"left": 적이 몇 기 남았을 때} 로 적으세요')
    for kind in ("levels", "bosses"):
        for x in game[kind]:
            where = f"{kind}.{x.get('id')}"
            fine = {"id", "weight", "win", "limit", "reward"} | ({"foes"} if kind == "levels" else {"role", "at", "gimmicks", "guards", "reward_again"})
            for key in sorted(set(x) - fine):
                need(False, f"{where}: 모르는 칸 {key}", f"쓸 수 있는 칸: {', '.join(sorted(fine))}. 능력치는 roles 의 stats 에만 적습니다")
            need(listed or whole(x.get("weight"), 1, 1000), f"{where}.weight", "1 이상의 정수로 적으세요. 클수록 자주 나옵니다")
            group(where, x.get("foes" if kind == "levels" else "guards", []))
            names = {f[0] if isinstance(f, list) else f.get("role") for f in x.get("foes", x.get("guards", [])) if f}
            need(kind == "bosses" or names, f"{where} 에 적이 없습니다", "foes 에 [역할, 수, 자리] 를 적으세요")
            win = x.get("win", {"kind": "kill"})
            need(win.get("kind") == "kill" or win.get("kind") == "target" and win.get("role") in names | {x.get("role")} or win.get("kind") == "survive" and whole(win.get("seconds"), 5, 600),
                 f"{where}.win = {win}", '{"kind": "kill"} 다 잡기, {"kind": "target", "role": 이 단계에 나오는 역할} 그것만 잡기, {"kind": "survive", "seconds": 5~600} 버티기')
            need(x.get("limit") is None or whole(x["limit"], 10, 900) and win.get("kind") != "survive", f"{where}.limit = {x.get('limit')}", "10~900초. 버티기에는 못 씁니다")
            _gains(need, f"{where}.reward", x.get("reward", {}))
    for b in game["bosses"]:
        where = f"bosses.{b.get('id')}"
        need(b.get("role") in foes, f"{where}: 모르는 역할 {b.get('role')}", f"쓸 수 있는 것: {', '.join(foes)}")
        need(b.get("at") == rules.CENTER or b.get("at") in spots, f"{where}: 모르는 자리 {b.get('at')}", f"at 에 자리 하나를 적으세요: center, {', '.join(spots)}")
        kinds = [k.get("kind") for k in b.get("gimmicks", [])]
        need("gimmicks" in b and len(kinds) <= 2 and len(set(kinds)) == len(kinds), f"{where}.gimmicks", "버릇 목록입니다. 둘까지 겹칠 수 있고, 없으면 []")
        for k in b.get("gimmicks", []):
            want = rules.GIMMICKS.get(k.get("kind"))
            if not need(want is not None and want <= set(k) - {"kind"} <= want | ({"mark", "blast"} if k.get("kind") == "strike" else set()), f"{where}: 버릇 {k}", "쓸 수 있는 것: " + ", ".join(f"{n}({', '.join(sorted(v))})" for n, v in rules.GIMMICKS.items())):
                continue
            need("every" not in k or 3 <= k["every"] <= 60, f"{where}: every {k.get('every')}초", "3~60초로 적으세요")
            need("size" not in k or 2 <= k["size"] <= 10, f"{where}: size {k.get('size')}타일", "2~10 타일로 적으세요. 사거리보다 크면 때릴 수 없습니다")
            need("most" not in k or whole(k["most"], 1, 40), f"{where}: most {k.get('most')}", "한 번에 죽는 수입니다")
            need("seconds" not in k or 0 < k["seconds"] < k["every"] - 1, f"{where}: seconds {k.get('seconds')}", "안 맞는 시간은 every 보다 1초 넘게 짧아야 때릴 틈이 있습니다")
            need("percents" not in k or 2 <= len(k["percents"]) <= 12 and all(whole(p, 1, 100) for p in k["percents"]), f"{where}: percents", "1~100 을 2~12개 적으세요")
            if "foe" in k:
                group(where + " foe", [[*k["foe"], "spread"]])
                need(whole(k["max"], 1, 40), f"{where}: max {k['max']}", "1~40 으로 적으세요")
    gift = game["gift"]
    if gift is not None and need(set(gift) == {"weight", "rewards"} and whole(gift["weight"], 1, 1000) and 1 <= len(gift["rewards"]) <= 6, f"gift = {gift}", WHY["gift"]):
        for g in gift["rewards"]:
            need(set(g) == {"give", "count", "weight"} and whole(g["weight"], 1, 1000), f"gift.rewards 의 {g}", '{"give": ore, life, squad 가운데 하나, "count": 수, "weight": 몫}')
            _gains(need, "gift.rewards", {g.get("give"): g.get("count")})
    for key in game["sounds"]:
        need(key in ("tick", "stop", "good"), f"sounds: 모르는 칸 {key}", "tick 숫자가 돌 때, stop 적이 정해지거나 졌을 때, good 받거나 깼을 때")
    total = sum(n for _r, n in game["squad"])
    if total > 11:
        notes.append((f"편대가 {total}기입니다", "한 부대는 12칸이라 라바로 뭉치려면 11기까지입니다. 두 부대로 나눠 몰게 됩니다"))
    if not game["bosses"]:
        notes.append(("보스가 없습니다", "끝까지 번호의 적만 나옵니다"))
    return bad, notes


def _gains(need, where, gains) -> None:
    for kind, n in gains.items():
        need(kind in rules.GIVES and isinstance(n, int) and 1 <= n <= 50, f"{where}: {kind} {n}", f"쓸 수 있는 것: {', '.join(f'{k}({v})' for k, v in rules.GIVES.items())}, 1~50")


# --- 지형 ---

ROOM = 80                                    # 땅 편대가 적의 사거리 밖에서 쉴 땅은 적어도 이만큼(타일)이다

def _flood(grid, start) -> set:
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= b < len(grid) and 0 <= a < len(grid[0]) and grid[b][a] and (a, b) not in seen:
                seen.add((a, b))
                todo.append((a, b))
    return seen


def land(grid, ground, plan: dict) -> tuple[list, list]:
    """싸움터 하나의 걷기 칸(타일당 4x4)으로 잰다. 땅 유닛이 쓰는 자리만 땅이어야 한다. 땅 편대면 길과 물러날 땅도 본다."""
    bad, notes = [], []
    h, w = len(grid), len(grid[0])
    edge = sum(map(sum, (grid[0], grid[-1]))) + sum(r[0] + r[-1] for r in grid)
    if edge:
        bad.append((f"땅이 싸움터 가장자리에 닿습니다 ({edge}칸)", "적이 옆 싸움터로 걸어갑니다. 모양을 안쪽으로 줄이세요. 붓은 옆으로 4타일쯤 번집니다"))
    units, roles, spots = plan["units"], plan["roles"], list(ground.spots)
    walk = lambda r: not units[r]["flyer"]
    used, routes = set(), {}                 # 땅 유닛이 나오거나 가는 자리, 역할마다 걸어서 이어져야 하는 자리들
    for f in plan["fights"]:
        for role, _n, at in rules.spread(f["first"] + [g for _a, gs in f["waves"] for g in gs], spots):
            if walk(role):
                at = ground.center if at == rules.CENTER else at
                used.add(at)
                if roles[role]["move"] == "guard" and not roles[role].get("fixed"):
                    used.add(ground.center)
                    routes.setdefault(role, set()).update([at, ground.center])
                if roles[role]["move"] == "roam" and not roles[role].get("fixed"):
                    routes.setdefault(role, set()).update([at, *(roles[role].get("path") or spots)])
    used |= set().union(*routes.values()) if routes else set()
    if any(walk(b["role"]) and any(k["kind"] == "blink" for k in b["gimmicks"]) for b in plan["bosses"]):
        used |= set(spots)                   # 순간이동은 어느 자리로나 간다
    boxes = {}
    for name in sorted(used):
        x, y = ground.spots[name]
        boxes[name] = [(a, b) for b in range(max(y - 2, 0) * 4, (y + 3) * 4) for a in range(max(x - 2, 0) * 4, (x + 3) * 4) if b < h and a < w]
        part = sum(grid[b][a] for a, b in boxes[name]) / len(boxes[name])
        if part < .8:
            bad.append((f"SPOTS 의 자리 {name} 의 {100 * part:.0f}%만 땅입니다", "땅 유닛이 나올 자리가 모자랍니다. 자리를 안쪽으로 옮기거나 땅을 넓히세요"))
    said = set()
    for role, names in sorted(routes.items()):
        first, *rest = sorted(names)
        seed = next((c for c in boxes[first] if grid[c[1]][c[0]]), None)
        main = _flood(grid, seed) if seed else set()
        for name in rest:
            if sum(c in main for c in boxes[name]) < len(boxes[name]) * .5 and (first, name) not in said:
                said.add((first, name))
                bad.append((f"SPOTS 의 자리 {first} 에서 {name} 으로 걸어갈 수 없습니다 ({role})", "다리로 잇거나, roles 의 path 로 갈 수 있는 자리만 돌게 하거나, move 를 hold 로 하세요"))
    team = [units[r] for r, _n in plan["squad"] if not roles[r].get("helper")]
    kinds = {"air" if u["flyer"] else "ground" for u in team}
    if "ground" in kinds and not bad:
        bad += march(grid, ground, plan, team, kinds)
    reach = max([u[k]["range"] for r, u in units.items() if r in roles and "move" in roles[r] for k in kinds if u[k]] or [0]) / 32
    for name, (x, y) in ground.spots.items():
        d = math.hypot(x - ground.start[0], y - ground.start[1])
        if d < reach + 2:
            notes.append((f"자리 {name} 이 편대가 나오는 곳에서 {d:.0f}타일입니다", "나오자마자 맞을 수 있습니다"))
    part = sum(map(sum, grid)) / (w * h)
    if used and "ground" not in kinds and not .15 <= part <= .85:
        notes.append((f"땅이 싸움터의 {100 * part:.0f}%입니다", "거의 다 땅이면 쉴 곳이 없고, 거의 다 물이면 적이 한곳에 몰립니다"))
    names = {x[0] for x in ground.layers}
    if len(names) < 2:
        bad.append(("바닥이 한 가지뿐입니다", "layers 에 다른 바닥을 더해 텅 빈 벌판으로 보이지 않게 하세요"))
    return bad, notes


def march(grid, ground, plan: dict, team: list, kinds: set) -> list:
    """땅 편대가 나오는 곳에서 적에게 걸어갈 수 있고, 맞으면 물러날 땅이 있는가."""
    bad, roles, units, spots = [], plan["roles"], plan["units"], ground.spots
    body = max(2, math.ceil(max(u["r"] for u in team if not u["flyer"]) / 8))
    # 몸이 지나갈 만큼 벽에서 떨어진 칸만 길로 친다
    wide = [[int(c and all(0 <= y + b < len(grid) and 0 <= x + a < len(row) and grid[y + b][x + a] for a, b in ((-body, 0), (body, 0), (0, -body), (0, body))))
             for x, c in enumerate(row)] for y, row in enumerate(grid)]
    sx, sy = ground.start
    here = [(a, b) for b in range((sy - 2) * 4, (sy + 3) * 4) for a in range((sx - 2) * 4, (sx + 3) * 4)]
    part = sum(grid[b][a] for a, b in here) / len(here)
    seed = min((c for c in here if wide[c[1]][c[0]]), key=lambda c: math.dist(c, (sx * 4 + 2, sy * 4 + 2)), default=None)
    if part < .8 or not seed:
        return [(f"START 의 {100 * part:.0f}%만 땅입니다", "땅 유닛 편대라 나오는 곳 둘레 5x5 가 땅이어야 합니다. START 를 옮기거나 땅을 넓히세요")]
    main = _flood(wide, seed)
    spot = lambda name: tuple(v * 32 + 16 for v in spots[ground.center if name == rules.CENTER else name])
    where: dict = {}                         # 적이 서는 자리마다 거기 오는 역할
    for f in plan["fights"]:
        for role, _n, at in rules.spread(f["first"] + [g for _a, gs in f["waves"] for g in gs], list(spots)):
            at = ground.center if at == rules.CENTER or roles[role]["move"] == "guard" and not roles[role].get("fixed") else at
            where.setdefault(at, set()).add(role)
    for at, who in sorted(where.items()):
        x, y = spot(at)
        gap = min(math.hypot(a * 8 + 4 - x, b * 8 + 4 - y) for a, b in main)
        far = [r for r in sorted(who) if gap > max([u["air" if units[r]["flyer"] else "ground"]["range"] for u in team if u["air" if units[r]["flyer"] else "ground"]] or [0]) + 32]
        if far:
            bad.append((f"편대가 걸어서 자리 {at} 의 적({', '.join(far)})에게 못 갑니다", "START 가 있는 땅과 이으세요. 길은 세 타일 넘게 넓어야 합니다"))
    shots = [(spot(at), max((units[r][k]["range"] for k in kinds if units[r][k]), default=0) + 64) for at, who in where.items() for r in who
             if roles[r]["move"] in ("guard", "hold") or roles[r].get("fixed")]
    room = sum(all(math.hypot(a * 8 + 4 - x, b * 8 + 4 - y) > far for (x, y), far in shots) for a, b in main) / 16
    for f in plan["fights"] if room < ROOM else ():       # 모든 싸움의 자리를 한꺼번에 보면 모자라도, 싸움마다는 넉넉할 수 있다
        rows = rules.spread(f["first"] + [g for _a, gs in f["waves"] for g in gs], list(spots))
        mine = [(spot(at if roles[r]["move"] != "guard" or roles[r].get("fixed") else rules.CENTER), max((units[r][k]["range"] for k in kinds if units[r][k]), default=0) + 64)
                for r, _n, at in rows if roles[r]["move"] in ("guard", "hold") or roles[r].get("fixed")]
        room = sum(all(math.hypot(a * 8 + 4 - x, b * 8 + 4 - y) > far for (x, y), far in mine) for a, b in main) / 16
        if room < ROOM:
            bad.append((f"{f['kind']}.{f['id']} 에서 물러날 땅이 {room:.0f}타일뿐입니다", f"적의 사거리 밖에 편대가 걸어갈 수 있는 땅이 {ROOM}타일은 있어야 치고 빠집니다. 땅을 넓히거나 적을 한쪽으로 모으세요"))
    return bad


# --- 닮은 맵 ---

def fresh(game: dict, ground, text: dict, path: str, others) -> list:
    """예시나 앞서 만든 설계와 닮았는가. 자기 자신은 견주지 않는다."""
    out, me = [], _face(game, ground, text)
    for other in others:
        if os.path.realpath(other) == os.path.realpath(path):
            continue
        here = os.path.dirname(os.path.abspath(other))
        with open(other, encoding="utf-8") as f:
            theirs = json.load(f)
        with open(os.path.join(here, theirs.get("text", "text.json")), encoding="utf-8") as f:
            words = json.load(f)
        them = _face(theirs, kit.Ground(os.path.join(here, theirs.get("ground", "ground.py")), 1), words)
        same = [k for k in me if len(me[k] & them[k]) > (.85 if k == "땅 모양" else .4) * max(1, min(len(me[k]), len(them[k])))
                and (k != "땅 모양" or len(me[k] & them[k]) > .85 * len(me[k] | them[k]))]
        if same:
            out.append((f"{os.path.basename(here)} 와 {', '.join(same)}이 거의 같습니다", "새로 설계하세요. 사용자가 일부러 비슷하게 해 달라고 했으면 bend.similar 에 까닭을 적으세요"))
    return out


def _face(game: dict, ground, text: dict) -> dict[str, set]:
    unit = {r: s["unit"] for r, s in game["roles"].items()}

    def rows(v):
        if isinstance(v, str):
            yield re.sub(r"\W", "", v)
        elif isinstance(v, (dict, list)):
            for x in v.values() if isinstance(v, dict) else v:
                yield from rows(x)
    shape = ground.layers[0][1]
    line = lambda f: (f["role"], f["count"]) if isinstance(f, dict) else (f[0], f[1])
    # 작은 단위로 견주려고 싸움터를 32x32 칸으로 줄이고, 뒤집은 것도 같은 것으로 보게 왼쪽 위로 접은 모양을 쓴다
    cells = {(i, j) for i in range(32) for j in range(32) if shape((i + .5) * ground.w / 32, (j + .5) * ground.h / 32) > 0}
    return {"글": {x for x in rows(text) if len(x) > 6}, "번호마다의 적": {str(sorted((unit[r], n) for r, n in map(line, x["foes"]))) for x in game["levels"]},
            "보스": {f"{unit[b['role']]} {sorted(k['kind'] for k in b['gimmicks'])}" for b in game["bosses"]},
            "자리": {tuple(p) for p in ground.spots.values()}, "땅 모양": min((cells, {(31 - i, j) for i, j in cells}, {(i, 31 - j) for i, j in cells},
                                                                    {(31 - i, 31 - j) for i, j in cells}), key=sorted)}


# --- 난이도 ---

def odds(plan: dict, got: dict) -> tuple[list, list]:
    """got 은 balance.study 의 결과. 고른 난이도와 맞는지만 거절하고 나머지는 알린다."""
    bad, notes = [], []
    hard = plan["difficulty"]
    low, high = DIFFICULTY[hard] if isinstance(hard, str) else hard
    field = [f"{f['kind']}.{f['id']}" for f in plan["fights"]]
    clear = {h: s["clear"] for h, s in got.items()}
    if not low - .05 <= clear["average"] <= high + .05:      # 바닥 그림이 만들 때마다 달라 값이 조금 흔들린다
        easy = clear["average"] > high
        bad.append((f"보통 손이 끝까지 깨는 비율이 {100 * clear['average']:.0f}% 입니다. difficulty '{hard}' 는 {100 * low:.0f}~{100 * high:.0f}% 입니다",
                    ("이긴 비율이 높은 번호의 적을 늘리거나 lives 를 줄이세요" if easy else "이긴 비율이 낮은 번호의 적을 줄이거나 lives, 보상, 업그레이드를 늘리세요") + ". 난이도를 바꿀 수도 있습니다"))
    if clear["skilled"] < .03:
        bad.append((f"잘하는 손도 끝까지 깨는 비율이 {100 * clear['skilled']:.0f}% 입니다", "깰 길이 없습니다. 이긴 비율이 가장 낮은 번호부터 줄이세요"))
    dead = [f for f, x in zip(field, got["skilled"]["rates"]) if x and x[0] <= 0]
    if dead:
        bad.append((f"잘하는 손도 한 번도 못 이긴 싸움: {', '.join(dead)}", "못 깨는 번호입니다. 적의 수를 줄이거나 자리를 나누거나 버릇을 늦추세요"))
    if "stand" not in plan.get("bend", {}) and clear["standing"] > .25:
        bad.append((f"어택땅만 찍어도 {100 * clear['standing']:.0f}% 깹니다", "치고 빠질 까닭이 없습니다. 적을 늘리세요. 사용자가 그렇게 해 달라고 했으면 bend.stand 에 까닭을 적으세요"))
    if "stand" not in plan.get("bend", {}) and clear.get("parked", 0) > .25 >= clear["standing"]:
        bad.append((f"방업만 하고 어택땅만 찍어도 {100 * clear['parked']:.0f}% 깹니다", "방업을 막거나 비싸게 하지 말고, 뒤에 나올 적의 공격력을 올리거나 한 방이 센 적을 섞으세요"))
    if clear.get("shell", 0) > max(high, clear["average"] + .15):
        notes.append((f"보통 손이 방업만 하면 {100 * clear['shell']:.0f}%, 고루 하면 {100 * clear['average']:.0f}% 깹니다", "방업이 너무 좋습니다. 뒤에 나올 적의 공격력을 올리거나 한 방이 센 적을 섞으세요"))
    for f, x in zip(field, got["skilled"]["rates"]):
        if x and x[1] < 8:
            notes.append((f"{f} 는 {x[1]:.0f}초면 끝납니다", "싸움까지 기다린 시간보다 짧습니다. 쉬어 가는 번호면 그대로 두세요"))
        if x and x[1] > 110:
            notes.append((f"{f} 는 {x[1]:.0f}초 걸립니다", "한 싸움이 깁니다. 체력을 줄이거나 수를 줄이세요. 3분을 넘기면 진 것으로 셉니다"))
    s = got["average"]
    notes.append((f"보통 손 기준 한 판 {s['minutes']:.0f}분, 싸움 {s['fights']:.0f}번, 업그레이드 {s['upgrades']:.0f}번. 깨는 비율은 어택땅 {100 * clear['standing']:.0f}%, "
                  f"서툰 손 {100 * clear['clumsy']:.0f}%, 보통 {100 * clear['average']:.0f}%, 잘하는 손 {100 * clear['skilled']:.0f}%", "바라던 길이와 난이도인지 보세요"))
    return bad, notes


def flow(text: str, plan: dict) -> list:
    """트리거를 그대로 돌려 어느 자리에 앉아도 승패가 나고 멈추지 않는지 본다."""
    out, n = [], plan["players"]
    wings = [plan["roles"][r]["unit"] for r, _n in plan["squad"]]
    fight = rules.beats(plan)["FIGHT"]
    yards = rules.yards(plan, {s: (x // 32, y // 32) for s, (x, y) in plan["spots"].items()}) if "spots" in plan else None
    run = lambda **kw: simulate.play(text, wings, rules.NEST, rules.COUNTERS, fight, limit=60000, yards=yards, **kw)
    cases = [([1], 1., "Victory"), ([1], 0., "Defeat"), ([n], 1., "Victory")]
    if n > 1:
        cases.append(([1, n], {1: 1., n: 0. if plan["rules"]["finish"] != "team" else 1.}, "Victory"))
    for seats, win, want in cases:
        w = run(present=seats, win=win)
        if w.ended.get(f"Player {seats[0]}") != want or len(w.ended) < len(seats):
            out.append((f"Player {', '.join(map(str, seats))} 이 앉은 판이 끝나지 않거나 거꾸로 끝납니다 ({w.ended or '승패 없음'})", "얹은 트리거가 phase 나 목숨을 건드리는지, Player 1 이 있다고 보는지 살피세요"))
        down = sorted({f"{unit}({spot}) {why}" for unit, spot, why in w.unbuilt})
        if down:
            out.append((f"게임에서 안 서는 건물: {', '.join(down[:4])}", "NOTES.md 의 '자주 망가지는 모습' 을 보고 자리나 차례를 바꾸세요"))
            break
        lost = sorted({f"{act}({who})" for _me, act, who in w.ignored})
        if lost:
            out.append((f"게임이 무시하는 자리에 쓰는 동작: {', '.join(lost)}", "빈자리와 Player 9~12 에는 안 먹힙니다. 판 전체의 값은 Player 8 의 죽은 수 칸에 두세요"))
            break
    return out
