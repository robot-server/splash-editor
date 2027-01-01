"""설계가 최소 품질에 닿는지 잰다. 어긋나면 무엇이 왜 안 되는지와 고칠 방향을 돌려준다.

기준값의 근거는 NOTES.md 의 '최소 품질' 절에 있다.
"""
from __future__ import annotations

import json
import os
import re
import string
from collections import Counter, deque

import scmap
import bracket
import engine
import fight
import kinds
import layout
import unit_facts
import spawn_spots
from layout import SIDES, Bracket

KEYS = {"concept", "choices", "aim", "seats", "rules", "map", "terrain", "decor", "arenas", "rooms", "board", "markers", "cards",
        "win_points", "goal", "max_cups", "solo_cups", "solo_goal", "draw_limit", "cpu_size", "seconds", "theme", "units", "bend"}
OPTIONAL = {"decor", "units", "solo_goal", "bend"}
# 규칙마다 고를 수 있는 것과 뜻. 안 적으면 원본 방식(layout.ORIGINAL)이다
RULES = {
    "bracket": "대진: knockout(지면 끝) league(모두 한 번씩) ladder(이긴 사람이 남기) double(한 번 져도 다시) 또는 [[1, 2], [\"W1\", 3], …] 표",
    "seeding": "자리: fixed(늘 같은 상대) shuffle(대회마다 섞기)",
    "order": "조합 차례: listed(적은 차례) random(랜덤) 또는 숫자 n(앞 n개는 차례로, 뒤는 랜덤)",
    "swap": "같은 조합을 다음 대회에 좌우를 바꿔 한 번 더 할지: true false",
    "after_last": "조합이 다 나온 뒤: last(마지막 것을 되풀이) loop(처음부터 다시, 랜덤이면 새로 섞기)",
    "fill": "빈자리에 컴퓨터를 넣을지: true false(부전승). 혼자일 때는 늘 컴퓨터가 상대한다",
    "win": "이기는 법: wipe(다 잡기) leader(cards 의 leader 잡기) 또는 {\"hold\": 초, \"size\": [너비, 높이], \"marker\": 유닛}(가운데 차지하기. 다 잡아도 이긴다)",
    "overtime": "시간이 다 되면: none(시간 제한 없음, 끝까지 싸우기) drain(하나씩 죽기) shrink(바깥부터 못 쓰게 되기) count(그 자리에서 많이 남은 쪽이 승리)",
    "best_of": "한 경기를 몇 판으로: 1, 3, 5, 7. 단계마다 다르면 [1, 1, 3]",
    "host": "진행: computer(컴퓨터 P8. 사람 7명까지, 혼자서도 됨) player(사람 가운데 맨 앞 번호. 8명까지, 누가 나가도 이어지고 혼자서는 안 됨)",
    "watch": "처음부터 밝힐 곳: arenas(모든 경기장, 구경용) own(자기 경기만) all(맵 전체, bend.watch_all 에 까닭)"}
CHOICE = {"seeding": ("fixed", "shuffle"), "after_last": ("last", "loop"), "overtime": ("none", "drain", "shrink", "count"), "host": ("computer", "player"),
          "watch": ("arenas", "own", "all"), "swap": (True, False), "fill": (True, False)}
BEND = {"one_sided": "한쪽이 늘 이기는 조합", "hand": "손을 써도 나을 것이 없는 조합", "watch_all": "맵 전체 밝히기",
        "fewer": "사람 자리를 다 안 쓰기"}
COMMON = {"goal", "win", "last_win", "solo_cups", "solo_goal", "max_cups", "draws", "hold"}
MARKERS = ("wait", "fight", "won", "lost")
STANDS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon", "Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon",
          "Terran Supply Depot", "Protoss Pylon", "Power Generator", "Psi Disrupter", "Khaydarin Crystal Formation")
SECONDS = {"ready": (0, 30), "fight": (15, 600), "overtime": (.3, 10), "shrink": (2, 60), "result": (1, 15), "rest": (1, 30), "ending": (3, 20)}
LONGEST_LINE = 45
# 게임 안 글의 색: 기본, 노랑(제목·알림), 흰색(숫자·이름), 빨강(지는 것), 초록(이기는 것). 화면이 다른 글은 뺀다
COLORS, PLAIN = "\x02\x03\x04\x06\x07\n", ("title", "description", "briefing", "forces")
MUST_COLOR = {"objectives": "\x03\x06\x07"} | {f"messages.{k}": "\x07" for k in ("win", "champion", "victory")} | {
    f"messages.{k}": "\x06" for k in ("lose", "draw_out", "defeat", "solo_fail")}
COLOR_NAMES = {"\x03": "노랑 \\u0003(제목)", "\x06": "빨강 \\u0006(지는 것)", "\x07": "초록 \\u0007(이기는 것)"}
# 칸마다 꼭 있어야 하는 것과 있어도 되는 것. 뜻과 단위는 NOTES.md 의 '설계 파일 형식' 에 있다
FORMS = {
    "aim": ("people minutes difficulty", ""),
    "rules": (" ".join(RULES), ""),
    "map": ("size tileset paint", ""),
    "terrain": ("base path pad", "pad_size order under shapes links"),
    "terrain.shapes[]": ("type outline box", ""),
    "arenas[]": ("box left right look", "games"),
    "arenas[].look": ("shape floor", "rim rim_width marks"),
    "arenas[].look.marks[]": ("type at size", "shape"),
    "rooms[]": ("box spot", "shape floor"),
    "board[]": ("left right", ""),
    "markers": ("wait fight won lost", ""),
    "cards[]": ("left right", "cpu leader"),
    "cards[].cpu": ("", "left right"),
    "cards[].leader": ("left right", ""),
    "seconds": ("ready result rest ending", "fight overtime shrink"),
    "units": ("", "fighters stats levels"),
    "units.fighters{}": ("", "tech upgrade speed reach body energy support spell stealth detector flyer cpu hangar becomes"),
    "units.stats{}": ("", "hp shields armor damage"),
    "units.levels": ("", "attack armor"),
    "bend": ("", " ".join(BEND)),
}
STATS = {"hp", "shields", "armor", "damage", "weapon", "cooldown", "range"}
# 혼자 컴퓨터를 상대할 때 목표를 채우는 비율: 손을 쓸 때, 반쯤 쓸 때. 고른 난이도와 안 맞으면 알려 주기만 한다
LEVELS = {"easy": ((.9, 1), (.6, 1)), "normal": ((.7, 1), (.2, .9)), "hard": ((.35, .95), (0, .4)), "brutal": ((.02, .6), (0, .12))}
EVEN, HAND = (.10, .90), .60                    # 한쪽 부대의 승률, 손 쓰는 쪽의 승률. 벗어나면 알려 준다
LONGEST_WAIT = 200                              # 떨어진 사람이 다시 싸울 때까지 기다리는 시간(초). 넘으면 알려 준다
FIELD, SNUG = (12, 10), (20, 14)                # 경기장 네모의 최소 가로와 세로, 좁다고 알려 줄 크기
APART = (8, 60)                                 # 두 자리의 거리
MOST_ONE_FLOOR = .72                            # 한 경기장에서 민바닥 한 지형이 이보다 많으면 알려 준다
FULL_BOX = .90                                  # 땅이 네모의 이만큼을 넘으면 장애물도 모양도 없는 것이다
ROOM_AREA, PAD_AREA = 24, 24                    # 대기실의 최소 넓이, 표시 칸의 최대 넓이 (타일)
PACKED = .6                                     # 부대의 몸이 설 땅의 이만큼을 넘으면 다 못 선다
NOTE = "알림: "


def note(text: str) -> str:
    """거절하지 않고 알려 주기만 하는 말."""
    return NOTE + text


def messages(d: dict) -> dict[str, set]:
    """이 규칙에서 나오는 글과 채워 넣을 수 있는 값."""
    b, rules = Bracket(d), d["rules"]
    out = {"cup": {"cup"}, "solo": set(), "versus": {"color"}, "armies": {"mine", "foe"}, "go": set(), "win": set(), "lose": set(),
           "bye": set(), "draw": set(), "victory": set(), "defeat": set(), "solo_fail": set()}
    out |= {"versus_computer": set(), "my_army": {"mine"}} if b.computer else {}
    out |= {"overtime": set()} if rules["overtime"] != "none" else {}
    out |= {"draw_out": set()} if d["draw_limit"] else {}
    out |= {"champion": set(), "champion_other": {"color"}} if b.final else {}
    out |= {"lose_next": set()} if any(b.down.values()) else {}
    out |= {"set_win": set(), "set_lose": set()} if "w0" in engine.node_vars(d) else {}
    out |= {"hold_mine": set(), "hold_foe": set()} if engine.hold(d) else {}
    return out


# --- 맵을 만들기 전에 보는 것 ---

def cells(v, path: str):
    """FORMS 의 자리 하나에 드는 (이름, 값) 들. arenas[].look 은 경기장마다 하나씩 나온다."""
    head, _, rest = path.partition(".")
    name = head.rstrip("[]{}")
    if name not in v:
        return
    v = v[name]
    items = ([(f"{name}[{i}]", x) for i, x in enumerate(v, 1)] if head.endswith("[]")
             else [(f"{name}.{k}", x) for k, x in v.items()] if head.endswith("{}") else [(name, v)])
    for label, x in items:
        if rest:
            yield from ((f"{label}.{a}", b) for a, b in cells(x, rest))
        else:
            yield label, x


def forms(d: dict) -> list[str]:
    """칸 이름이 맞는지. 번호는 1부터 센다."""
    bad = []
    for path, (need, may) in FORMS.items():
        for label, v in cells(d, path):
            if not isinstance(v, dict):
                bad.append(f"{label}: {{…}} 꼴이어야 합니다")
                continue
            bad += [f"{label}.{k} 이(가) 없습니다" for k in need.split() if k not in v]
            for k in set(v) - set(need.split()) - set(may.split()):
                bad.append(f"{label}.{k}: " + (
                    "능력치는 맵 전체에서 유닛 종류마다 하나뿐이라 조합마다 다르게 할 수 없습니다. units.stats.유닛 에 한 번만 적으세요" if k in STATS else "모르는 칸입니다. 철자를 보세요"))
    return bad


def shape(d: dict) -> list[str]:
    """빠진 칸, 값이 안 맞는 칸, 이어지지 않는 대진."""
    bad = [f"설계에 {k} 이(가) 없습니다. NOTES.md 의 '설계 파일 형식' 을 보세요" for k in sorted(KEYS - OPTIONAL - set(d))]
    bad += [f"모르는 항목 {k}: 이 골격에 없는 규칙이면 --extra-triggers 로 얹으세요" for k in sorted(set(d) - KEYS)]
    bad = bad or forms(d)
    if bad:
        return [f"{x} {RULES[k]}" if (k := x.split(" ")[0].removeprefix("rules.")) in RULES and x.startswith("rules.") else x for x in bad]
    rules, count = d["rules"], lambda v: len(v) if isinstance(v, list) else None
    bad += [f"rules.{k}: {rules[k]!r} 는 없습니다. {RULES[k]}" for k, ok in CHOICE.items() if rules[k] not in ok or type(rules[k]) is not type(ok[0])]
    order, win = rules["order"], rules["win"]
    if order not in ("listed", "random") and not (type(order) is int and 1 <= order <= len(d["cards"])):
        bad.append(f"rules.order: {order!r} 는 없습니다. {RULES['order']}")
    if not (win in ("wipe", "leader") or isinstance(win, dict) and {"hold", "size"} <= set(win) <= {"hold", "size", "marker"} and 3 <= win["hold"] <= 120):
        bad.append(f"rules.win: {win!r} 는 안 됩니다. {RULES['win']}")
    if type(d["seats"]) is not int or not 2 <= d["seats"] <= 8:
        return bad + ["seats 는 2~8 이어야 합니다. rules.host 가 computer 면 사람은 7명까지라 8이면 마지막 자리는 비어 있습니다"]
    full = 7 if rules["host"] == "computer" else 8
    if d["seats"] < full and "fewer" not in d.get("bend", {}):
        bad.append(f"사람이 {d['seats']}명까지입니다. {full}명까지 됩니다. seats 를 {full} 이상으로 늘리거나, 정말 적게 할 맵이면 bend.fewer 에 까닭(사용자가 한 말)을 적으세요")
    bad += tree(d)
    if bad:
        return bad
    b = Bracket(d)
    try:
        engine.variables(d, b)
    except engine.NoRoom as e:
        bad.append(str(e))
    if len(d["rooms"]) != b.people:
        bad.append(f"rooms 는 사람 수만큼 {b.people}개여야 합니다. 지금 {len(d['rooms'])}개")
    if len(d["board"]) not in (0, b.count):
        bad.append(f"board 는 경기 수만큼 {b.count}개이거나 비워야 합니다([] 면 대진표를 안 세웁니다). 지금 {len(d['board'])}개")
    for key, v in (("cpu_size", d["cpu_size"]), ("win_points", d["win_points"]), ("rules.best_of", rules["best_of"])):
        if count(v) not in (None, b.rounds):
            bad.append(f"{key} 는 숫자 하나이거나 단계 수만큼 {b.rounds}개여야 합니다. 지금 {count(v)}개")
        elif any(x <= 0 for x in engine.per_round(v, 1)) or key != "cpu_size" and any(type(x) is not int for x in engine.per_round(v, 1)):
            bad.append(f"{key} 는 1 이상의 정수여야 합니다" if key != "cpu_size" else "cpu_size 는 0보다 커야 합니다")
    if any(x not in (1, 3, 5, 7) for x in engine.per_round(rules["best_of"], 1)):
        bad.append(f"rules.best_of: {RULES['best_of']}")
    if len(d["choices"]) < 2:
        bad.append("choices 에 플레이어가 계속 하는 고민을 두 가지 이상 적어 주세요")
    if rules["host"] == "player" and rules["fill"]:
        bad.append("rules.host 가 player 면 컴퓨터가 없어 rules.fill 을 켤 수 없습니다")
    need = {"none": set(), "count": {"fight"}, "drain": {"fight", "overtime"}, "shrink": {"fight", "overtime", "shrink"}}[rules["overtime"]]
    bad += [f"seconds.{k} 를 적으세요. rules.overtime 이 {rules['overtime']} 이면 씁니다" for k in sorted(need - set(d["seconds"]))]
    bad += [f"seconds.{k} 는 {lo}~{hi}초 안이어야 합니다. 지금 {d['seconds'][k]}"
            for k, (lo, hi) in SECONDS.items() if k in d["seconds"] and not lo <= d["seconds"][k] <= hi]
    if d["draw_limit"] is not None and not 2 <= d["draw_limit"] <= 5:
        bad.append("draw_limit 는 2~5 이거나 안 적어야 합니다(안 적으면 이길 때까지 다시 붙습니다)")
    if not 1 <= d["solo_cups"] <= (d["max_cups"] or 60) <= 60:
        bad.append("solo_cups 는 1 이상 max_cups 이하, max_cups 는 60 이하이거나 안 적어야 합니다(안 적으면 goal 을 채울 때까지 계속합니다)")
    if not d["goal"] and not d["max_cups"]:
        bad.append("goal 과 max_cups 가 둘 다 없으면 끝나지 않습니다. 하나는 적으세요")
    if not d["goal"] and not d.get("solo_goal"):
        bad.append("goal 이 null 이면(대회를 다 치르고 1등이 승리) 혼자일 때의 목표 solo_goal 을 적으세요")
    if bad:
        return bad
    goal, most = d.get("solo_goal") or d["goal"], b.most(engine.per_round(d["win_points"], b.rounds), None, d["solo_cups"])
    if goal > most and b.computer:
        bad.append(f"혼자서는 대회 {d['solo_cups']}번을 다 이겨도 {most}점이라 {goal}점을 못 채웁니다. solo_cups 를 늘리거나 solo_goal 을 낮추세요")
    aim = d["aim"]
    if not 1 <= aim["people"] <= b.people or aim["difficulty"] not in LEVELS or not (len(aim["minutes"]) == 2 and 1 <= aim["minutes"][0] <= aim["minutes"][1] <= 180):
        bad.append(f"aim 은 {{\"people\": 1~{b.people}, \"minutes\": [짧게, 길게], \"difficulty\": {' '.join(LEVELS)}}} 꼴입니다")
    if rules["watch"] == "all" and "watch_all" not in d.get("bend", {}):
        bad.append("rules.watch 가 all 이면 맵이 처음부터 다 보입니다. 정말 필요하면 bend.watch_all 에 까닭(사용자가 한 말)을 적으세요")
    bad += [f"bend.{k} 에는 까닭을 적으세요" for k, v in d.get("bend", {}).items() if not str(v).strip()]
    return bad


def tree(d: dict) -> list[str]:
    """대진표가 이어지는지: 앞 경기의 결과만 쓰고, 한 자리에 한 사람만 오고, 모두가 한 번은 뛴다."""
    kind, seats = d["rules"]["bracket"], d["seats"]
    if not isinstance(kind, list) and kind not in layout.KINDS:
        return [f"rules.bracket: {kind!r} 는 없습니다. {RULES['bracket']}"]
    if kind == "double" and seats != 4 or kind == "league" and seats < 3:
        return ["rules.bracket: double 은 4자리만, league 는 3자리부터입니다. 다른 수면 표로 적으세요"]
    table, bad, used = layout.schedule(kind, seats), [], []
    if len(table) > layout.MOST_GAMES:
        return [f"rules.bracket: 한 대회가 {len(table)}경기입니다. {layout.MOST_GAMES}경기까지만 됩니다. 표로 적어 경기 수를 줄이세요"]
    for n, sides in enumerate(table, 1):
        for who in sides if len(sides) == 2 else ():
            ok = type(who) is int and 1 <= who <= seats or isinstance(who, str) and re.fullmatch(r"[WL]\d+", who) and 1 <= int(who[1:]) < n
            if not ok:
                bad.append(f"rules.bracket 의 {n}번째 경기: {who!r} 는 안 됩니다. 자리 번호 1~{seats} 나 앞 경기의 W번호, L번호를 적으세요")
            elif isinstance(who, str) and who in used:
                bad.append(f"rules.bracket 의 {n}번째 경기: {who} 를 두 번 썼습니다. 한 사람이 두 경기에 갈 수 없습니다")
            used.append(who)
        if len(sides) != 2 or sides[0] == sides[1]:
            bad.append(f"rules.bracket 의 {n}번째 경기: 서로 다른 두 사람을 적으세요")
    bad += [f"rules.bracket: {s}번 자리가 한 번도 안 뜁니다" for s in range(1, seats + 1) if s not in used]
    many = {w for w in used if type(w) is int and used.count(w) > 1}
    bad += [f"rules.bracket: 자리 {w}번이 여러 번 나오는데 W·L 도 씁니다. 돌려 붙는 대진은 자리 번호로만 적으세요" for w in sorted(many) if any(isinstance(x, str) for x in used)]
    games = [n for i, a in enumerate(d["arenas"], 1) for n in a.get("games", [i])]
    if sorted(games) != list(range(1, len(table) + 1)):
        bad.append(f"arenas: 이 대진은 {len(table)}경기입니다. 경기장마다 한 경기씩 {len(table)}개를 적거나, arenas[].games 에 그 경기장에서 "
                   f"할 경기 번호들을 적어 1~{len(table)} 이 한 번씩 나오게 하세요. 지금 {sorted(games)}")
    return bad


def cards(d: dict, units: dict) -> list[str]:
    fighters, names, bad, weak = units["fighters"], d["theme"].get("names", {}), [], []
    if not d["cards"]:
        return ["cards 에 조합을 하나 이상 적으세요"]
    if len(d["cards"]) < 6:
        bad.append(note(f"조합이 {len(d['cards'])}개뿐이라 같은 싸움이 자주 되풀이됩니다. 한 가지만 파는 맵이면 그대로 두세요"))
    if len({repr(sorted(c["left"].items()) + sorted(c["right"].items())) for c in d["cards"]}) < len(d["cards"]):
        bad.append(note("똑같은 조합이 두 번 있습니다"))
    bad += [f"units.stats.{u}: 조합에 안 나오는 유닛입니다" for u in d.get("units", {}).get("stats", {}) if not any(u in c[s] for c in d["cards"] for s in SIDES)]
    for i, card in enumerate(d["cards"], 1):
        armies = [(s, card.get(s) or {}) for s in SIDES]
        cpu = card.get("cpu", {})
        known = True
        for side, army in armies + [(f"cpu.{s}", a) for s, a in cpu.items()]:
            if not army:
                bad.append(f"{i}번 조합에 {side} 부대가 없습니다")
                known = False
            for u, n in army.items():
                if u not in fighters:
                    known = False
                    bad.append(f"{i}번 조합의 {u}: {kinds.trouble(u)}")
                elif u not in names:
                    bad.append(f"theme.names 에 {u} 의 이름을 적어 주세요")
                if not isinstance(n, int) or n < 1:
                    bad.append(f"{i}번 조합의 {u}: 수는 1 이상의 정수여야 합니다")
            if sum(army.values()) > 24:
                bad.append(note(f"{i}번 조합의 {side}: {sum(army.values())}마리입니다. 땅은 재서 막지만, 한 번에 다 나오는지는 게임에서 보세요"))
        if not known:
            continue
        for (side, army), (other, foes) in (armies, armies[::-1]):
            fact = lambda u: fighters[u]
            killers = [u for u in army if not fact(u).get("support")]
            if side == "left" and d["rules"]["overtime"] == "none":      # 둘만 남으면 서로 못 때려 안 끝나는 짝
                stats = fight.table(units)
                hits = lambda u, v: fact(u).get("spell") and (u != "Zerg Lurker" or not fact(v).get("flyer")) or stats[u]["guns"][bool(fact(v).get("flyer"))]
                for u, v in [(u, v) for u in killers for v in foes if not fact(v).get("support") and not hits(u, v) and not hits(v, u)][:1]:
                    bad.append(note(f"{i}번 조합: {u} 와 {v} 만 남으면 서로 못 때려 경기가 안 끝납니다. 유닛을 바꾸거나 rules.overtime 을 고르세요"))
            if not killers:
                bad.append(f"{i}번 조합의 {side}: 상대를 잡을 수 있는 유닛이 없습니다")
                continue
            if any(fact(u).get("stealth") for u in foes) and not any(fact(u).get("detector") for u in army):
                bad.append(f"{i}번 조합: {other} 에 숨는 유닛이 있는데 {side} 에 볼 유닛이 없습니다. "
                           f"숨은 유닛을 보는 유닛({', '.join(u for u, f in fighters.items() if f.get('detector'))} 따위)을 하나 넣으세요")
            stats = fight.table(units)
            for air in {bool(fact(u).get("flyer")) for u in foes if not fact(u).get("support")}:
                if not any(stats[u]["guns"][air] or fact(u).get("spell") and not (air and u == "Zerg Lurker") for u in killers):
                    bad.append(f"{i}번 조합의 {side}: 상대의 {'공중' if air else '지상'} 유닛을 때릴 수 없습니다")
        for side in SIDES if d["rules"]["win"] == "leader" else ():
            if card[side].get(chief := card.get("leader", {}).get(side)) != 1:
                bad.append(f"cards[{i}].leader.{side}: 대장 {chief} 은 그 부대에 꼭 1기 있어야 합니다")
        for side in SIDES if d["rules"]["host"] == "computer" else ():
            theirs = layout.cpu_army(card, side, units)
            gone = sorted(set(card[side]) - set(theirs)) if side not in cpu else []
            if gone and not set(theirs) <= set(card[side]):
                bad.append(note(f"{i}번 조합의 {side}: 컴퓨터가 쓸 유닛이 없어 상대편 부대로 대신합니다. 다르게 하려면 cards[{i}].cpu.{side} 에 적으세요"))
                gone = []
            if gone:
                weak.append(f"cards[{i}].cpu.{side}({', '.join(gone)})")
            chief = card.get("leader", {}).get(side)
            if d["rules"]["win"] == "leader" and card[side].get(chief) == 1 != theirs.get(chief):
                bad.append(f"cards[{i}].leader.{side}: 대장 {chief} 은 컴퓨터 부대에도 1기 있어야 합니다")
            if not any(not fighters[u].get("support") for u in theirs):
                bad.append(f"{i}번 조합의 {side}: 컴퓨터가 쓸 수 있는 유닛이 하나도 없습니다. "
                           f"카드에 cpu.{side} 로 혼자 할 때 컴퓨터가 대신 쓸 부대를 적어 주세요")
            if any(fighters[u].get("cpu") is False and not fighters[u].get("detector") for u in cpu.get(side, {})):
                bad.append(f"{i}번 조합의 cpu.{side}: 컴퓨터가 못 쓰는 유닛이 있습니다. units.json 의 cpu 를 보세요")
    used = dict.fromkeys(u for c in d["cards"] for s in SIDES for u in c[s] if u in fighters)
    bad += [note(f"{u}: {'. '.join(says)}") for u in used if (says := kinds.remarks(u))]
    if weak:
        bad.append(note(f"컴퓨터가 상대할 때는 못 쓰는 유닛이 빠져 부대가 작아집니다. 대신 쓸 부대를 적을 수 있는 곳: {', '.join(weak)}"))
    return bad


def texts(d: dict) -> list[str]:
    bad, theme = [], d["theme"]
    need = {"title", "description", "forces", "objectives", "briefing", "board", "colors", "names", "markers", "messages"}
    bad += [f"theme.{k} 이(가) 없습니다" for k in sorted(need - set(theme))]
    if bad:
        return bad
    known = messages(d)
    bad += [f"theme.messages.{k} 이(가) 없습니다" for k in sorted(set(known) - set(theme["messages"]))]
    bad += [note(f"theme.messages.{k}: 이 규칙에서는 안 나오는 글입니다") for k in sorted(set(theme["messages"]) - set(known))]
    bad += [f"theme.markers.{k} 이(가) 없습니다" for k in MARKERS if d["markers"][k] and k not in theme["markers"]]
    bad += [f"theme.sounds.{k}: {v} — 그런 글이 없거나 스타에 원래 있는 소리(sound\\…)가 아닙니다" for k, v in theme.get("sounds", {}).items()
            if k not in known or not v.lower().startswith("sound\\")]
    if len(theme["colors"]) < Bracket(d).people:
        bad.append("theme.colors 에 사람 수만큼 색 이름을 적어 주세요")
    allowed = {f"messages.{k}": COMMON | v for k, v in known.items()}

    def walk(path, v):
        if path in ("sounds", "portrait") or path.startswith("markers.") and not d["markers"].get(path[8:]) or path.startswith("messages.") and path[9:] not in known:
            return
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{path}.{k}" if path else k, x)
        elif isinstance(v, list):
            for k, x in enumerate(v):
                walk(f"{path}[{k}]", x)
        else:
            if not v.strip():
                bad.append(f"theme.{path}: 빈 글입니다")
            if re.search(r"[을이은와과으]\([를가는과와로]\)", v):
                bad.append(f"theme.{path}: '을(를)' 같은 표기가 있습니다. 조사가 필요 없게 고쳐 쓰세요")
            fields = {f for _, f, _, _ in string.Formatter().parse(v) if f is not None}
            for f, key in (("goal", "goal"), ("max_cups", "max_cups"), ("draws", "draw_limit")):
                if f in fields and not d[key]:
                    bad.append(f"theme.{path}: {key} 을(를) 안 정했는데 {{{f}}} 을 씁니다. 그 값을 적거나 글에서 빼세요".replace("을(를)", "를"))
            for f in fields - allowed.get(path, COMMON):
                bad.append(f"theme.{path}: {{{f}}} 는 이 칸에 채워 넣을 수 없는 값입니다")
            if not path.startswith(PLAIN) and set(re.findall(r"[\x00-\x1f]", v)) - set(COLORS):
                bad.append(f"theme.{path}: 색 코드는 \\u0002(기본) \\u0003(노랑) \\u0004(흰색) \\u0006(빨강) \\u0007(초록) 만 씁니다")
            for c in MUST_COLOR.get(path, ""):
                if c not in v:
                    bad.append(note(f"theme.{path}: {COLOR_NAMES[c]} 이 없습니다. 승패가 색만 봐도 갈리는지 보세요"))
            for line in re.sub(r"\{(goal|solo_goal|win|last_win|solo_cups|max_cups|draws|cup|hold)\}", "000", v).split("\n"):    # 숫자가 들어간 길이로 잰다
                if len(re.sub(r"[\x00-\x1f]", "", line)) > LONGEST_LINE and not path.startswith(("description", "briefing")):
                    bad.append(f"theme.{path}: 한 줄이 {LONGEST_LINE}자를 넘습니다. 줄을 나누세요")
    walk("", theme)
    lit = sum(any(c in v for c in "\x03\x06\x07") for v in theme["messages"].values())
    if lit * 2 < len(theme["messages"]):
        bad.append(note(f"theme.messages: {len(theme['messages'])}개 가운데 색으로 강조한 글이 {lit}개뿐입니다. 시작·상대·결과는 노랑, 초록, 빨강으로 띄우면 눈에 들어옵니다"))
    return bad


def looks(d: dict) -> list[str]:
    """그릴 수 있는 설계인지: 맵 크기, 지형 이름, 모양 이름."""
    bad, (w, h) = [], d["map"]["size"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        bad.append("맵 크기는 64, 96, 128, 192, 256 가운데서 고르세요")
    shapes = [(f"arenas[{n}].look.shape", a["look"]["shape"]) for n, a in enumerate(d["arenas"], 1)]
    shapes += [(f"arenas[{n}].look.marks[{i}].shape", m.get("shape", "oval")) for n, a in enumerate(d["arenas"], 1)
               for i, m in enumerate(a["look"].get("marks", []), 1)]
    shapes += [(f"rooms[{n}].shape", r.get("shape", "round")) for n, r in enumerate(d["rooms"], 1)]
    shapes += [(f"terrain.shapes[{n}].outline", s["outline"]) for n, s in enumerate(d["terrain"].get("shapes", []), 1)]
    bad += [f"{at}: {s} 모양이 없습니다. {', '.join(layout.OUTLINES)} 가운데서 고르세요" for at, s in shapes if s not in layout.OUTLINES]
    if d["map"]["tileset"] not in range(8):
        return bad + ["map.tileset 은 0~7 입니다"]
    if d["map"]["paint"] not in ("isom", "rect"):
        return bad + ["map.paint 는 isom(붓으로 그린 절벽) 이나 rect(타일을 네모로 깔기) 입니다"]
    known = known_terrain(d["map"]["tileset"])
    if known and layout.rect(d):
        known |= {layout.VOID} | ({layout.WALL} if d["map"]["tileset"] in layout.WALLS else set())
    return bad + [f"map.tileset {d['map']['tileset']} 에 {t} 지형이 없습니다. 쓸 수 있는 것: {', '.join(sorted(known))}"
                  for t in layout.used_types(d) if known and t not in known]


def plan(d: dict, units: dict | None = None) -> list[str]:
    """구도: 겹치거나 맵 밖으로 나간 것, 표시 유닛."""
    bad, (w, h) = [], d["map"]["size"]
    boxes, techs = layout.boxes(d), kinds.opened(d, units or kinds.gather(d))
    for m in dict.fromkeys(u for u in d["markers"].values() if u) if d["board"] else ():
        names = {d["theme"].get("markers", {}).get(k) for k in MARKERS if d["markers"][k] == m}
        why, near = None, min(apart(at, boxes[layout.field(n)]) for k, at in boxes.items() if k.startswith("mark ") for n in range(1, len(d["arenas"]) + 1))
        if len(names) > 1:
            bad.append(f"markers: {m} 을 여러 상태에 쓰면 theme.markers 의 이름도 같아야 합니다. 이름은 유닛 종류마다 하나뿐입니다")
        if any(m in c[s] for c in d["cards"] for s in SIDES):
            why = "조합에도 나와 전멸을 셀 때 섞입니다"
        elif m in engine.MINE_VARS.values():
            why = "사람마다 값을 적어 두는 자리입니다"
        elif m in STANDS:
            continue
        else:
            why, tell = kinds.mark_trouble(m, near, layout.pad_size(d), techs)
            bad += [note(f"markers 의 {m}: {tell}")] if tell else []
        if why:
            bad.append(f"markers 의 {m}: {why}. 다른 유닛을 고르거나 \"\" 로 비우세요")
    win = d["rules"]["win"]
    if isinstance(win, dict) and win.get("marker") not in (None, *STANDS[:6]):
        bad.append(f"rules.win.marker: 밟고 설 수 있는 {', '.join(STANDS[:6])} 가운데서 고르세요")
    for name, (l, t, r, b) in boxes.items():
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            bad.append(f"{layout.label(name)} 이 맵 밖으로 나갑니다: {l:g},{t:g} - {r:g},{b:g}")
    solid = {k: v for k, v in boxes.items() if re.fullmatch(r"room \d+|arena \d+|mark \d+ .*", k)}
    names = list(solid)
    for i, a in enumerate(names):
        for c in names[i + 1:]:
            if over(solid[a], solid[c]):
                bad.append(f"{layout.label(a)} 와 {layout.label(c)} 가 겹칩니다")
    for n, a in enumerate(d["arenas"], 1):
        l, t, r, b = a["box"]
        if r - l < FIELD[0] or b - t < FIELD[1]:
            bad.append(f"{layout.label(layout.field(n))} 이 {FIELD[0]}x{FIELD[1]}칸보다 작습니다. 손을 쓸 자리가 없습니다")
        elif r - l < SNUG[0] or b - t < SNUG[1]:
            bad.append(note(f"{layout.label(layout.field(n))} 이 {SNUG[0]}x{SNUG[1]}칸보다 작습니다. 부대가 크면 손을 쓸 자리가 없습니다"))
        far = ((a["left"][0] - a["right"][0]) ** 2 + (a["left"][1] - a["right"][1]) ** 2) ** .5
        if not APART[0] <= far <= APART[1]:
            bad.append(f"{layout.label(layout.field(n))} 의 두 자리가 {far:.0f}칸 떨어져 있습니다. {APART[0]}~{APART[1]}칸으로 맞추세요")
        for name, ring in layout.rings(d, n).items():
            for other, box in solid.items():
                if other != layout.field(n) and over(ring, box):
                    bad.append(f"{layout.label(other)} 가 {layout.label(layout.field(n))} 바로 옆입니다. 밖으로 나간 유닛을 잡는 띠({layout.RING}칸)를 비워 두세요")
    return bad


def known_terrain(tileset: int) -> set[str]:
    return {v for v in scmap.group_terrain_name(tileset).values() if v}


def apart(a, b) -> float:
    """두 네모 사이의 거리(타일)."""
    return max(0, a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])


def over(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def balance(d: dict, units: dict, games: int = 8) -> tuple[list[str], dict]:
    """조합의 균형, 손을 쓰는 보람, 컴퓨터를 상대할 때의 난이도. 놀 수 없는 것만 거절하고 나머지는 알려 준다."""
    rows, bad, bend, rules = fight.measure(d, units, games), [], d.get("bend", {}), d["rules"]
    if engine.hold(d):
        bad.append(note("승률은 다 잡는 싸움으로 어림한 값입니다. 가운데 자리를 지키는 것은 못 셉니다"))
    magic = {i: sorted({u for s in SIDES for u in c[s] if units["fighters"][u].get("energy") or units["fighters"][u].get("spell")
                        or u not in kinds.own_table() and unit_facts.rough(u)})
             for i, c in enumerate(d["cards"], 1)}
    if any(magic.values()):
        bad.append(note(("마법은" if all(unit_facts.rough(u) in (None, "마법으로 싸웁니다", "땅에 묻혀 쏩니다") for v in magic.values() for u in v) else "마법과 탄, 자폭은")
                        + " 아주 거칠게만 재거나 못 잽니다. 승률을 믿지 말고 게임에서 볼 조합: "
                        + ", ".join(f"{i}번({', '.join(v)})" for i, v in magic.items() if v)))
    for r in rows:
        who = f"{r['card']}번 조합"
        if not EVEN[0] <= r["even"] <= EVEN[1]:
            strong, weak = SIDES if r["even"] > .5 else SIDES[::-1]
            text = f"{who}은 {strong} 가 {100 * max(r['even'], 1 - r['even']):.0f}% 이깁니다. {strong} 를 줄이거나 {weak} 를 늘리세요"
            dead = r["even"] in (0, 1) and not rules["swap"] and not engine.hold(d) and "one_sided" not in bend and not magic[r["card"]]
            bad.append(text + ". 좌우를 바꾸지도 않아 늘 지는 쪽이 생깁니다. 바라면 bend.one_sided 에 까닭을 적으세요" if dead else note(text))
        if r["hand"] < HAND:
            text = f"{who}은 손을 써도 {100 * r['hand']:.0f}% 만 이깁니다. 사거리·속도·마법으로 차이를 낼 유닛을 넣으세요"
            bad.append(text + ". 바라면 bend.hand 에 까닭을 적으세요" if r["hand"] < .5 and "hand" not in bend and not magic[r["card"]] else note(text))
    if not Bracket(d).computer:                      # 컴퓨터가 없는 맵은 혼자 하는 난이도가 없다
        return bad, {"cards": rows}
    solo = skilled, half, plain = tuple(fight.solo_chance(d, units, rows, x) for x in (1, .5, 0))
    if not skilled:
        bad.append("혼자 하면 손을 아무리 써도 목표를 못 채웁니다. solo_cups 를 늘리거나 cpu_size 나 solo_goal 을 낮추세요")
    want = LEVELS[d["aim"]["difficulty"]]
    for v, (lo, hi), how in zip(solo, want, ("손을 쓰면", "반쯤 손을 쓰면")):
        if skilled and not lo <= v <= hi:
            easier = "줄이거나 cpu_size, solo_goal 을 올리" if v > hi else "늘리거나 cpu_size, solo_goal 을 낮추"
            bad.append(note(f"난이도 {d['aim']['difficulty']} 치고 {'쉽' if v > hi else '어렵'}습니다. 혼자 {how} 목표를 채우는 비율이 {100 * v:.0f}% 입니다"
                            f"({100 * lo:.0f}~{100 * hi:.0f}% 쯤). solo_cups 를 {easier}세요"))
    return bad, {"cards": rows, "solo": solo}


def flow(d: dict, units: dict, extra: str = "") -> tuple[list[str], dict]:
    """1명부터 끝까지 돌려 멈추지 않고 끝나는지. 길이는 설계가 정한 인원(aim)으로만 본다."""
    rules, bad, times, waits = bracket.Rules(d, units, extra), [], {}, {}
    people, aim = rules.b.people, d["aim"]
    runs = [("보통", p) for p in range(1, people + 1)] + [("이탈", people), ("혼자 남음", min(3, people)), ("동시 전멸", 2)]
    runs += [("컴퓨터 압승", 1)] if rules.b.computer else []
    runs += [("모두 숨기", 2)] if bracket.settles(d) else []                 # 아니면 안 싸우는 둘은 원본처럼 안 끝난다
    for case, p in runs:
        g = bracket.play(rules, case, p, 1)
        if not g.present <= set(g.result) or g.problems:
            bad.append(f"{p}명 '{case}' 에서 진행이 멈추거나 상대가 없는 경기가 생깁니다. {g.problems[:1]}")
        if case == "보통":
            times[p], waits[p] = g.minutes, g.longest_idle * bracket.SECOND
            if waits[p] > LONGEST_WAIT:
                bad.append(note(f"{p}명이면 다음 싸움까지 {waits[p]:.0f}초를 기다리는 사람이 있습니다. seconds.fight 나 부대를 줄이거나 한꺼번에 하는 경기를 늘리세요"))
    lo, hi = aim["minutes"]
    if not .7 * lo <= times[aim["people"]] <= 1.4 * hi:      # 모의 한 판의 길이라 어림이다
        bad.append(f"{aim['people']}명이면 한 판이 약 {times[aim['people']]:.0f}분입니다. aim.minutes 는 {lo}~{hi}분인데 많이 다릅니다. goal, max_cups, seconds.fight 를 고치세요")
    return bad, {"minutes": times, "waits": waits}


# --- 만든 맵을 다시 읽어 설계와 견주는 것 ---

def armies_of(rows: list[dict], who: int, place) -> set:
    """맵의 트리거가 그 플레이어에게 만들어 주는 부대들. place 는 로케이션을 고르는 함수."""
    out = set()
    for row in rows:
        made = [(a[1], int(a[2])) for name, a in row["do"] if name == "Create Unit" and place(a[3])]
        if who in row["owners"] and made:
            out.add(frozenset(made))
    return out


def sections(cli) -> dict[bytes, bytes]:
    """맵의 CHK 를 이름 → 바이트로. 같은 이름이 여럿이면 마지막 것."""
    path, out, at = cli.path + ".read.chk", {}, 0
    try:
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            raw = f.read()
    finally:
        if os.path.exists(path):
            os.unlink(path)
    while at + 8 <= len(raw):
        size = int.from_bytes(raw[at + 4:at + 8], "little")
        out[raw[at:at + 4]] = raw[at + 8:at + 8 + size]
        at += 8 + size
    return out


def ability(row: dict, own: dict) -> tuple:
    """UNIx 에 적히는 차례의 값: 체력, 방패, 방어력, 생산 시간, 미네랄, 가스. own 은 설계가 바꾼 것."""
    row = row | own
    return row["hp"] * 256, row["shields"], row["armor"], row["build_time"], row["minerals"], row["gas"]


def damages(stats: dict) -> dict[int, tuple[int, int]]:
    """무기 번호 → (피해, 업그레이드마다 느는 피해). 설계가 유닛의 피해를 바꾸면 그 유닛(포탑이면 포탑)의 무기가 모두 그 값이다."""
    raw = fight.raw_table()
    out = {r[f"{k}_weapon"]: (r[f"{k}_damage"], r[f"{k}_bonus"]) for r in raw.values() for k in ("ground", "air") if r[f"{k}_weapon"] < 130}
    for r in raw.values():
        if "damage" in stats.get(r["name"], {}):
            for gun in (r, raw.get(str(r["subunit1"]), r)):
                for k in ("ground", "air"):
                    if gun[f"{k}_weapon"] < 130:
                        out[gun[f"{k}_weapon"]] = stats[r["name"]]["damage"], gun[f"{k}_bonus"]
    return out


def named(cli, raw: bytes, names: dict[str, str], own: dict | None = None) -> list[str]:
    """지은 이름이 게임에 나오고 능력치와 무기 피해가 설계와 같은지. raw 는 UNIx, own 은 설계의 units.stats.

    게임은 "기본값 사용" 이 켜진 유닛을 이름까지 통째로 건너뛴다. 끄면 맵에 적힌 능력치와 무기 피해를 쓴다.
    """
    bad, stats, at, columns, own = [], fight.raw_table(), 228, [], own or {}
    for size in (4, 2, 1, 2, 2, 2):
        columns.append([int.from_bytes(raw[at + i * size:at + (i + 1) * size], "little") for i in range(228)])
        at += 228 * size
    at += 228 * 2                                # 이름의 문자열 번호
    word = lambda i: int.from_bytes(raw[at + i * 2:at + i * 2 + 2], "little")
    ids = {r["name"]: int(n) for n, r in stats.items()}
    for unit, name in names.items():
        i = ids[unit]
        if raw[i]:
            bad.append(f"{unit}: 기본값 사용이 켜져 있어 게임에 '{name}' 대신 원래 이름이 나옵니다")
        elif tuple(c[i] for c in columns) != ability(stats[str(i)], own.get(unit, {})):
            bad.append(f"{unit}: 능력치가 설계나 원래 값과 다릅니다")
        shown = re.search(r"표시 이름\s*: (.*) \[맵 이름\]", cli.run("unitdef", "get", cli.path, str(i)))
        if not shown or shown[1] != name:
            bad.append(f"{unit}: 맵에 적힌 이름이 '{name}' 이 아닙니다")
    named_ids = {ids[u] for u in names}
    bad += [f"{stats[str(i)]['name']}: 이름을 안 지었는데 기본값이 꺼져 있습니다" for i in range(228) if raw[i] != 1 and i not in named_ids]
    return bad + [f"무기 {w} 의 피해가 {word(w)}(+{word(130 + w)}) 로 적혀 있습니다. {want[0]}(+{want[1]}) 이어야 합니다"
                  for w, want in damages(own).items() if (word(w), word(130 + w)) != want]


def readback(cli, d: dict, units: dict, tables: dict, own: list[str], names: dict[str, str]) -> list[str]:
    """저장된 맵에 설계의 값이 그대로 들어 있는지. 어긋나면 설계가 아니라 골격이나 도구의 잘못이다.

    own 은 골격이 만든 트리거 글들. 사용자가 얹은 트리거는 그 뒤에 있어 여기서 안 본다.
    """
    script = engine.Script(d, units)
    bad, b = [], script.b
    # 트리거: 보낸 글과 맵에서 꺼낸 글
    plain = lambda t: [x.strip() for x in re.sub(r"\b(en|dis)abled\b", r"\1able", t.replace("\r", "")).replace(" Critter)", ")")
                       .replace("(Ashworld)", "(Ash World)").split(scmap.TRIGGER_SEP.strip()) if x.strip()]
    saved = cli.trigger_text()
    mine, theirs = plain(scmap.TRIGGER_SEP.join(own)), plain(saved)
    wrong = sum(x != y for x, y in zip(mine, theirs)) + max(0, len(mine) - len(theirs))
    if wrong:
        bad.append(f"트리거 {wrong}개가 보낸 것과 다르게 저장됐습니다")
    # 부대와 점수: 설계의 숫자와 맵의 숫자를 바로 견준다
    every = bracket.parse(saved)
    rows = every[:len(own)]
    army = lambda a, k=1.: frozenset((u, max(1, round(n * k))) for u, n in a.items())
    want = {army(c[s]) for c in d["cards"] for s in SIDES}
    for p in range(1, b.people + 1):
        if armies_of(rows, p, lambda at: at == layout.room(p)) != want:
            bad.append(f"맵에서 P{p} 가 받는 부대가 cards 와 다릅니다")
    chief = lambda c, s: c.get("leader", {}).get(s)
    for a in range(1, len(d["arenas"]) + 1) if b.computer else ():
        got = armies_of(rows, 8, lambda at: at in (layout.seat(a, 0), layout.seat(a, 1)))
        sizes = {script.size[b.round_of(n) - 1] for n in b.games if b.arena(n) == a}
        if got != {frozenset((u, n if u == chief(c, s) else max(1, round(n * k))) for u, n in layout.cpu_army(c, s, units).items())
                   for c in d["cards"] for s in SIDES for k in sizes}:
            bad.append(f"맵에서 경기장 {a} 의 컴퓨터 부대가 cards 와 cpu_size 로 셈한 것과 다릅니다")
    lost = sum(name == "Set Deaths" and a[0] in ("Player 9", "Player 10", "Player 11", "Player 12") for row in every for name, a in row["do"])
    if lost:
        bad.append(f"P9~P12 의 죽음 수를 바꾸는 액션이 {lost}개 있습니다. 게임이 무시합니다. P8 의 빈 칸을 쓰세요")
    born = sum(name.startswith("Create Unit") and a[0] in ("Player 9", "Player 10", "Player 11", "Player 12") for row in every for name, a in row["do"])
    if born:
        bad.append(f"P9~P12 로 유닛을 만드는 액션이 {born}개 있습니다. 게임에서 안 나옵니다. P8 로 만든 다음 Give Units to Player 로 넘기세요")
    # 표시 유닛, 그리고 사람에게 저 혼자 움직이는 유닛을 주지 않는지 (얹은 트리거까지)
    if {a[1] for row in rows for name, a in row["do"] if name == "Create Unit" and a[3].startswith("mark ")} != ({u for u in d["markers"].values() if u} if d["board"] else set()):
        bad.append("맵에서 대진표에 서는 유닛이 markers 와 다릅니다")
    roam = {r["name"].split(" (")[0] for r in fight.raw_table().values() if "Critter" in r["name"]}
    bad += [f"사람에게 {u} 을 줍니다. 크리터는 저 혼자 돌아다닙니다" for u in sorted(
        {a[1] for row in every if min(row["owners"], default=9) <= b.people for name, a in row["do"]
         if name == "Create Unit" and a[1].split(" (")[0] in roam})]
    calls = [(name, a) for row in rows for name, a in row["do"] + row["when"]]
    if {int(a[2]) for name, a in calls if name == "Set Score" and a[1] == "Add"} != set(script.points):
        bad.append("맵에서 이겼을 때 받는 점수가 win_points 와 다릅니다")
    ends = {int(a[3]) for row in rows for name, a in row["when"] if name == "Score"
            and any(x == "Set Deaths" and v[1] == script.vars["goal"][1] for x, v in row["do"])}
    if ends != {x for x in (d["goal"], script.solo_goal) if x}:
        bad.append("맵의 목표 점수가 goal 이나 solo_goal 과 다릅니다")
    # 로케이션
    found = {m[5]: tuple(map(int, m.groups()[:4])) for m in re.finditer(
        r"^\s*\d+\s+\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\([^)]*\)\s+(.+?)\s*$", cli.run("location", "list", cli.path), re.M)}
    bad += [f"로케이션 {name} 의 자리가 설계와 다릅니다: {found.get(name)}" for name, box in layout.boxes(d).items()
            if found.get(name) != tuple(round(v * 32) for v in box)]
    # 기술·업그레이드·생산 표, 이름과 능력치
    raw = sections(cli)
    bad += [f"{k.decode()} 표가 설계의 유닛과 다릅니다" for k, v in tables.items() if raw.get(k) != v]
    return bad + named(cli, raw[b"UNIx"], names, d.get("units", {}).get("stats"))


# --- 지형을 깔고 나서 보는 것 ---

def flood(grid, start) -> dict:
    """start 에서 걸어서 갈 수 있는 칸과 거리(걸음 수, 미니타일)."""
    if not (0 <= start[1] < len(grid) and 0 <= start[0] < len(grid[0]) and grid[start[1]][start[0]]):
        return {}
    dist, todo = {start: 0}, deque([start])
    while todo:
        x, y = todo.popleft()
        for at in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if at not in dist and 0 <= at[1] < len(grid) and 0 <= at[0] < len(grid[0]) and grid[at[1]][at[0]]:
                dist[at] = dist[x, y] + 1
                todo.append(at)
    return dist


def terrain(cli, d: dict) -> list[str]:
    bad, (w, h) = [], d["map"]["size"]
    grid = scmap.walk_grid(cli, d["map"]["tileset"], 0, 0, w, h)
    cell = lambda spot: (int(spot[0] * 4), int(spot[1] * 4))
    owner = {}

    def claim(name, spot):
        """이 자리와 이어진 땅. 다른 곳과 이어져 있으면 안 된다."""
        name = layout.label(name)
        land = flood(grid, cell(spot))
        if not land:
            bad.append(f"{name}: 가운데가 걸을 수 없는 지형입니다"
                       + (". terrain.pad_size 를 [4, 2] 로 키워 보세요" if name.startswith("대진표") else ""))
        for other in {owner[c] for c in land if c in owner} - {name}:
            bad.append(f"{name} 이 {other} 와 걸어서 이어집니다. 사이에 못 걷는 지형을 두세요")
        owner.update(dict.fromkeys(land, name))
        return land

    bodies = {v["name"]: v["body"] for v in fight.raw_table().values()}
    room_for = [sum((bodies[u][0] + bodies[u][2] + 2) * (bodies[u][1] + bodies[u][3] + 2) * n for u, n in c[s].items()) / 1024 for c in d["cards"] for s in SIDES]
    most = max(room_for)                         # 가장 큰 부대가 빈틈없이 섰을 때의 넓이(타일)
    full, bare, name_of = 0, 0, scmap.group_terrain_name(d["map"]["tileset"])
    tiles = cli.tiles(0, 0, w, h)
    for n, a in enumerate(d["arenas"], 1):
        (l, t, r, b), who = a["box"], layout.label(layout.field(n))
        left = claim(layout.field(n), a["left"])
        right = flood(grid, cell(a["right"]))
        if not left or cell(a["right"]) not in left:
            bad.append(f"{who}: 왼쪽 자리에서 오른쪽 자리로 걸어갈 수 없습니다")
            continue
        # 같은 거리에서 만나는지, 양쪽 절반의 넓이가 같은지
        near = [sum(1 for c, v in one.items() if v < two.get(c, 1 << 30)) for one, two in ((left, right), (right, left))]
        if abs(near[0] - near[1]) > .06 * sum(near):
            bad.append(f"{who}: 왼쪽 자리가 먼저 닿는 땅이 {near[0] / 16:.0f}칸, 오른쪽이 {near[1] / 16:.0f}칸입니다. look.marks 를 at 이 작은 쪽으로 옮기거나 size 를 줄이세요")
        if any(not (l - .5 <= x / 4 <= r + .5 and t - .5 <= y / 4 <= b + .5) for x, y in left):
            bad.append(f"{who}: 걸을 수 있는 땅이 box 밖으로 나갑니다. box 를 키우거나 땅을 줄이세요")
        if len(left) / 16 < .35 * (r - l) * (b - t):
            bad.append(f"{who}: 걸을 수 있는 땅이 네모의 {100 * len(left) / 16 / ((r - l) * (b - t)):.0f}% 뿐입니다. look.marks 의 못 걷는 지형을 줄이세요")
        for side in SIDES:
            x, y = cell(a[side])
            open_ = sum((x + i, y + j) in left for i in range(-14, 14) for j in range(-14, 14)) / 16
            wide = sum((x + i, y + j) in left for i in range(-24, 24) for j in range(-24, 24)) / 16
            if open_ < .85 * min(49, 2 * most + 9) or most > PACKED * wide:
                bad.append(f"{who} 의 {side} 자리 둘레가 좁아 가장 큰 부대({most:.0f}칸)가 다 못 섭니다. 둘레를 비우거나 부대를 줄이세요")
        if engine.hold(d) and cell(((l + r) / 2, (t + b) / 2)) not in left:
            bad.append(f"{who}: 한가운데가 못 걷는 지형이라 자리를 차지할 수 없습니다. look.marks 를 옮기세요")
        walked = Counter(name_of.get(tiles[y][x] >> 4) for x, y in {(x // 4, y // 4) for x, y in left})
        plain = max((k for k in walked if k), key=walked.get, default=None)      # 이름 없는 것은 지형 사이를 잇는 조각
        one = bool(plain) and walked[plain] > MOST_ONE_FLOOR * walked.total()
        edge = 0 if layout.rect(d) else 4
        empty = len(left) / 16 > FULL_BOX * (r - l - edge) * (b - t - edge) * (.8 if edge else 1)
        if one:
            bad.append(note(f"{who}: 바닥이 거의 {plain} 한 가지입니다. look 의 rim 이나 marks 로 다른 지형을 섞으면 덜 휑합니다"))
        full, bare = full + empty, bare + (empty and one)
    for p, r in enumerate(d["rooms"], 1):
        land, who = claim(layout.room(p), r["spot"]), layout.label(layout.room(p))
        if land and len(land) / 16 < max(ROOM_AREA, most / PACKED):
            bad.append(f"{who}: {len(land) / 16:.0f}칸뿐이라 가장 큰 부대가 다 못 섭니다. {max(ROOM_AREA, most / PACKED):.0f}칸 이상으로 넓히세요")
        l, t, rr, b = r["box"]
        if any(not (l - .5 <= x / 4 <= rr + .5 and t - .5 <= y / 4 <= b + .5) for x, y in land):
            bad.append(f"{who}: 걸을 수 있는 땅이 box 밖으로 나갑니다. 밖에 선 유닛은 경기장으로 못 옮겨집니다")
    walkers = [u for u in d["markers"].values() if u and u not in STANDS]
    for n, slot in enumerate(d["board"], 1):
        for i, side in enumerate(SIDES):
            at, who = layout.pad_at(d, slot[side]), layout.label(layout.pad(n, i))
            land = claim(layout.pad(n, i), at)
            l, t, r, b = layout.boxes(d)[layout.pad(n, i)]
            if land and any(not (l <= x / 4 < r and t <= y / 4 < b) for x, y in land):
                bad.append(f"{who}: 땅이 로케이션 밖까지 나가 표시 유닛이 안 지워집니다. 옆 칸과 더 띄우거나 pad_size 를 줄이세요")
            elif land and not any(all(spawn_spots.stands(grid, bodies[u], round(at[0] * 32) + x, round(at[1] * 32) + y) for u in walkers)
                                  for x in (0, -8, 8, -16, 16) for y in (0, -8, 8, -16, 16)):
                bad.append(f"{who}: 땅이 작아 표시 유닛이 벽에 걸리면 게임에 안 나옵니다. terrain.pad_size 를 키우거나 markers 를 작은 유닛으로 바꾸세요")
            elif land and len(land) / 16 > PAD_AREA:
                bad.append(f"{who}: 칸이 넓어 표시 유닛이 걸어 나갑니다. {PAD_AREA}칸 아래로 줄이세요")
    if bare == len(d["arenas"]):
        bad.append("경기장이 모두 장애물도 무늬도 없는 빈 벌판입니다. look.marks 로 못 걷는 지형이나 다른 바닥을 두세요")
    elif full == len(d["arenas"]):
        bad.append(note("경기장이 모두 장애물 없이 트인 네모입니다. 어디서 붙어도 같으니 장애물을 하나쯤 두면 고를 것이 생깁니다"))
    return bad


def copied(d: dict, others: dict) -> list[str]:
    """예시를 조금 고친 설계인지. others 는 {이름: 설계}. 똑같은 설계(예시 그 자체)는 본다고 치지 않는다."""
    bad = []
    texts_of = lambda x: {v for v in leaves(x["theme"]) if len(v) > 12}
    spots = lambda x: {repr(a["box"]) for a in x["arenas"] + x["rooms"]}
    sides = lambda x: {repr(sorted(c[s].items())) for c in x["cards"] for s in SIDES}
    for name, other in others.items():
        if d == other:
            continue
        for what, pick, most in (("글", texts_of, .2), ("경기장과 방 자리", spots, .2), ("부대", sides, .3)):
            mine = pick(d)
            same = len(mine & pick(other)) / max(1, len(mine))
            if same > most:
                bad.append(f"예시 {name} 와 {what}이 {100 * same:.0f}% 같습니다. 예시를 고치지 말고 컨셉에 맞춰 새로 정하세요")
    return bad


def leaves(v):
    return [v] if isinstance(v, str) else [x for y in (v.values() if isinstance(v, dict) else v) for x in leaves(y)]
