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
import layout
import spawn_spots
from layout import SIDES, Bracket

KEYS = {"concept", "choices", "seats", "map", "terrain", "decor", "arenas", "rooms", "board", "markers", "cards",
        "win_points", "goal", "max_cups", "solo_cups", "draw_limit", "cpu_size", "seconds", "theme", "units"}
OPTIONAL = {"decor", "units"}
MESSAGES = {                                    # 글 칸과 채워 넣을 수 있는 값
    "cup": {"cup"}, "solo": set(), "versus": {"color"}, "versus_computer": set(), "armies": {"mine", "foe"},
    "my_army": {"mine"}, "go": set(), "overtime": set(), "win": set(), "lose": set(), "bye": set(), "draw": set(),
    "draw_out": set(), "champion": set(), "champion_other": {"color"}, "victory": set(), "defeat": set(),
    "solo_fail": set()}
COMMON = {"goal", "win", "solo_cups", "max_cups", "draws"}
MARKERS = ("wait", "fight", "won", "lost")
STAY = 2                                        # unit-stats 의 ai_human_idle: 시키지 않으면 제자리에 서 있다 (크리터는 166)
MARKER_PICKS = "Terran Civilian, Fenix (Zealot), Torrasque (Ultralisk), Gui Montag (Firebat)"
NOT_MARKERS = {"Zerg Broodling": "조금 지나면 저절로 죽습니다", "Zerg Egg": "부화하려는 알입니다", "Lurker Egg": "부화하려는 알입니다",
               "Infested Terran": "터집니다",
               **dict.fromkeys(("Zerg Zergling", "Devouring One (Zergling)"), "버로우가 열린 맵에서는 땅에 숨어 표시가 안 보입니다"),
               **dict.fromkeys(("Terran SCV", "Zerg Drone", "Protoss Probe"), "못 쓰는 건설 버튼이 뜹니다")}
SECONDS = {"ready": (3, 15), "fight": (40, 180), "overtime": (.6, 4), "result": (2, 8), "rest": (2, 12), "ending": (4, 15)}
LONGEST_LINE = 45
# 게임 안 글의 색: 기본, 노랑(제목·알림), 흰색(숫자·이름), 빨강(지는 것), 초록(이기는 것). 화면이 다른 글은 뺀다
COLORS, PLAIN = "\x02\x03\x04\x06\x07\n", ("title", "description", "briefing", "forces")
MUST_COLOR = {"objectives": "\x03\x06\x07"} | {f"messages.{k}": "\x07" for k in ("win", "champion", "victory")} | {
    f"messages.{k}": "\x06" for k in ("lose", "draw_out", "defeat", "solo_fail")}
COLOR_NAMES = {"\x03": "노랑 \\u0003(제목)", "\x06": "빨강 \\u0006(지는 것)", "\x07": "초록 \\u0007(이기는 것)"}
# 칸마다 꼭 있어야 하는 것과 있어도 되는 것. 뜻과 단위는 NOTES.md 의 '설계 파일 형식' 에 있다
FORMS = {
    "map": ("size tileset", ""),
    "terrain": ("base path pad", "pad_size order under shapes links"),
    "terrain.shapes[]": ("type outline box", ""),
    "arenas[]": ("box left right look", ""),
    "arenas[].look": ("shape floor", "rim rim_width marks"),
    "arenas[].look.marks[]": ("type at size", "shape"),
    "rooms[]": ("box spot", "shape floor"),
    "board[]": ("left right", ""),
    "markers": ("wait fight won lost", ""),
    "cards[]": ("left right", "cpu"),
    "cards[].cpu": ("", "left right"),
    "seconds": (" ".join(SECONDS), ""),
    "units": ("fighters", ""),
    "units.fighters{}": ("", "tech upgrade speed reach body energy support stealth detector flyer cpu becomes"),
}
STATS = {"hp", "shields", "armor", "damage", "weapon", "cooldown", "range"}
EVEN, HAND = (.10, .90), .60                    # 한쪽 부대의 승률, 손 쓰는 쪽의 승률
SOLO_SKILLED, SOLO_HALF, SOLO_PLAIN = .75, (.25, .90), .20    # 혼자 목표를 채우는 비율: 손을 쓸 때, 반쯤 쓸 때, 어택땅만
MINUTES = (6, 50)
LONGEST_WAIT = 200                              # 떨어진 사람이 다시 싸울 때까지 기다리는 가장 긴 시간(초)
SOLO_CARD = .25                                 # 조합마다 혼자서 손을 쓰면 첫 단계를 이길 확률
FIELD = (20, 14)                                # 경기장 네모의 최소 가로와 세로
APART = (14, 40)                                # 두 자리의 거리
MOST_ONE_FLOOR = .72                            # 한 경기장에서 민바닥 한 지형이 차지할 수 있는 가장 큰 몫
FULL_BOX = .91                                  # 가장자리 2칸을 뺀 네모를 땅이 이만큼 채우면 장애물도 모양도 없는 것이다. 민 네모는 .94~1.04, 예시는 .67~.88
ROOM_AREA, PAD_AREA = 40, 24                    # 대기실의 최소 넓이, 표시 칸의 최대 넓이 (타일)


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
                    "이 골격은 유닛 능력치를 바꾸지 않습니다. 능력치는 맵 전체에서 유닛 종류마다 하나뿐이라 조합마다 다르게 할 수 없습니다. "
                    "세기는 cards 의 수로 맞추세요" if k in STATS else "모르는 칸입니다. 철자를 보세요"))
    return bad


def shape(d: dict) -> list[str]:
    """빠진 항목과 원본의 핵심에서 벗어난 항목."""
    bad = [f"설계에 {k} 이(가) 없습니다. NOTES.md 의 '새 맵을 설계하는 순서' 를 보세요" for k in sorted(KEYS - OPTIONAL - set(d))]
    bad += [f"모르는 항목 {k}: 이 놀이의 규칙에 없는 것입니다. 규칙을 더하려면 --extra-triggers 로 얹으세요"
            for k in sorted(set(d) - KEYS)]
    bad = bad or forms(d)
    if bad:
        return bad
    if d["seats"] not in (4, 8):
        return ["seats 는 4 나 8 이어야 합니다. 둘씩 붙어 한 명이 남는 대진이라 그 밖의 수는 빈자리가 생깁니다"]
    b = Bracket(d["seats"])
    for key, count, what in (("arenas", b.final, "경기장(첫 단계 왼쪽부터 결승까지)"), ("rooms", b.people, "대기실"),
                             ("board", b.final, "대진표 칸(경기장과 같은 차례)"), ("cpu_size", b.rounds, "단계별 컴퓨터 배수")):
        if len(d[key]) != count:
            bad.append(f"{key} 는 {count}개여야 합니다({d['seats']}자리 대진의 {what}). 지금 {len(d[key])}개")
    if len(d["choices"]) < 2:
        bad.append("choices 에 플레이어가 계속 하는 고민을 두 가지 이상 적어 주세요")
    bad += [f"seconds.{k} 는 {lo}~{hi}초 안이어야 합니다. 지금 {d['seconds'][k]}"
            for k, (lo, hi) in SECONDS.items() if not lo <= d["seconds"][k] <= hi]
    if d["win_points"] < 1 or d["goal"] % d["win_points"]:
        bad.append("goal 은 win_points 로 나누어떨어져야 합니다")
    if not 2 <= d["draw_limit"] <= 5:
        bad.append("draw_limit 는 2~5 여야 합니다. 1이면 재경기가 없고, 너무 크면 비기기만 하는 둘 때문에 모두가 기다립니다")
    if not 5 <= d["solo_cups"] <= d["max_cups"] <= 60:
        bad.append("solo_cups 는 5 이상 max_cups 이하, max_cups 는 60 이하여야 합니다")
    if d["cpu_size"] != sorted(d["cpu_size"]):
        bad.append("cpu_size 는 뒤 단계로 갈수록 작아지면 안 됩니다")
    return bad


def cards(d: dict, units: dict) -> list[str]:
    fighters, names, bad = units["fighters"], d["theme"].get("names", {}), []
    if len(d["cards"]) < 6:
        bad.append(f"조합이 {len(d['cards'])}개뿐입니다. 대회마다 다른 조합이 나오도록 6개 이상 적어 주세요")
    if len({repr(sorted(c["left"].items()) + sorted(c["right"].items())) for c in d["cards"]}) < len(d["cards"]):
        bad.append("똑같은 조합이 두 번 있습니다")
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
                    bad.append(f"{i}번 조합의 {u}: " + units["blocked"].get(
                        u, "units.json 에 없습니다. 쓰려면 설계의 units.fighters 에 그 유닛의 사실을 한 줄 적으세요"))
                elif u not in names:
                    bad.append(f"theme.names 에 {u} 의 이름을 적어 주세요")
                if u in engine.VAR_UNITS:
                    bad.append(f"{i}번 조합의 {u}: 진행에 쓰는 변수 자리라 죽으면 대진이 깨집니다. 다른 유닛을 고르세요")
                if not isinstance(n, int) or n < 1:
                    bad.append(f"{i}번 조합의 {u}: 수는 1 이상의 정수여야 합니다")
            if sum(army.values()) > 24:
                bad.append(f"{i}번 조합의 {side}: 24마리를 넘으면 대기실에 다 서지 못합니다")
        if not known:
            continue
        for (side, army), (other, foes) in (armies, armies[::-1]):
            fact = lambda u: fighters[u]
            killers = [u for u in army if not fact(u).get("support")]
            if not killers:
                bad.append(f"{i}번 조합의 {side}: 상대를 잡을 수 있는 유닛이 없습니다")
                continue
            if any(fact(u).get("stealth") for u in foes) and not any(fact(u).get("detector") for u in army):
                bad.append(f"{i}번 조합: {other} 에 숨는 유닛이 있는데 {side} 에 볼 유닛이 없습니다. "
                           "Protoss Observer 나 Zerg Overlord 를 넣으세요")
            stats = fight.table(units)
            for air in {bool(fact(u).get("flyer")) for u in foes if not fact(u).get("support")}:
                if not any(stats[u]["guns"][air] or u in ("Protoss High Templar", "Zerg Lurker") and not air for u in killers):
                    bad.append(f"{i}번 조합의 {side}: 상대의 {'공중' if air else '지상'} 유닛을 때릴 수 없습니다")
        for side in SIDES:
            theirs = layout.cpu_army(card, side, units)
            if not any(not fighters[u].get("support") for u in theirs):
                bad.append(f"{i}번 조합의 {side}: 컴퓨터가 쓸 수 있는 유닛이 하나도 없습니다. "
                           f"카드에 cpu.{side} 로 혼자 할 때 컴퓨터가 대신 쓸 부대를 적어 주세요")
            if any(fighters[u].get("cpu") is False and not fighters[u].get("detector") for u in cpu.get(side, {})):
                bad.append(f"{i}번 조합의 cpu.{side}: 컴퓨터가 못 쓰는 유닛이 있습니다. units.json 의 cpu 를 보세요")
    return bad


def texts(d: dict) -> list[str]:
    bad, theme = [], d["theme"]
    need = {"title", "description", "forces", "objectives", "briefing", "board", "colors", "names", "markers", "messages"}
    bad += [f"theme.{k} 이(가) 없습니다" for k in sorted(need - set(theme))]
    if bad:
        return bad
    bad += [f"theme.messages.{k} 이(가) 없습니다" for k in sorted(set(MESSAGES) - set(theme["messages"]))]
    bad += [f"theme.messages.{k}: 쓰이지 않는 글입니다" for k in sorted(set(theme["messages"]) - set(MESSAGES))]
    bad += [f"theme.markers.{k} 이(가) 없습니다" for k in MARKERS if k not in theme["markers"]]
    if len(theme["colors"]) < Bracket(d["seats"]).people:
        bad.append("theme.colors 에 사람 수만큼 색 이름을 적어 주세요")
    allowed = {f"messages.{k}": COMMON | v for k, v in MESSAGES.items()}

    def walk(path, v):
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
            for f in fields - allowed.get(path, COMMON):
                bad.append(f"theme.{path}: {{{f}}} 는 이 칸에 채워 넣을 수 없는 값입니다")
            if not path.startswith(PLAIN) and set(re.findall(r"[\x00-\x1f]", v)) - set(COLORS):
                bad.append(f"theme.{path}: 색 코드는 \\u0002(기본) \\u0003(노랑) \\u0004(흰색) \\u0006(빨강) \\u0007(초록) 만 씁니다")
            for c in MUST_COLOR.get(path, ""):
                if c not in v:
                    bad.append(f"theme.{path}: {COLOR_NAMES[c]} 이 없습니다. NOTES.md '8. 글' 의 색 표대로 넣으세요")
            for line in re.sub(r"\{(goal|win|solo_cups|max_cups|draws|cup)\}", "000", v).split("\n"):    # 숫자가 들어간 길이로 잰다
                if len(re.sub(r"[\x00-\x1f]", "", line)) > LONGEST_LINE and not path.startswith(("description", "briefing")):
                    bad.append(f"theme.{path}: 한 줄이 {LONGEST_LINE}자를 넘습니다. 줄을 나누세요")
    walk("", theme)
    lit = sum(any(c in v for c in "\x03\x06\x07") for v in theme["messages"].values())
    if lit * 2 < len(theme["messages"]):
        bad.append(f"theme.messages: {len(theme['messages'])}개 가운데 색으로 강조한 글이 {lit}개뿐입니다. 시작·상대·결과는 노랑, 초록, 빨강으로 띄우세요")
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
    known = known_terrain(d["map"]["tileset"])
    return bad + [f"map.tileset {d['map']['tileset']} 에 {t} 지형이 없습니다. 쓸 수 있는 것: {', '.join(sorted(known))}"
                  for t in layout.used_types(d) if known and t not in known]


def plan(d: dict) -> list[str]:
    """구도: 겹치거나 맵 밖으로 나간 것, 표시 유닛."""
    bad, (w, h) = [], d["map"]["size"]
    if len(set(d["markers"].values())) != 4:
        bad.append(f"markers 에는 서로 다른 유닛 넷({', '.join(MARKERS)})을 적어 주세요")
    for m in set(d["markers"].values()):
        if any(m in c[s] for c in d["cards"] for s in SIDES):
            bad.append(f"표시 유닛 {m} 이 조합에도 나옵니다. 전멸을 셀 때 섞이므로 다른 유닛을 고르세요")
        row = next((r for r in fight.raw_table().values() if r["name"] == m), None)
        why = None
        if row is None:
            why = "그런 유닛이 없습니다"
        elif row["ai_human_idle"] != STAY:
            why = ("크리터는 가만히 두면 저 혼자 돌아다녀 대진표가 흐트러집니다" if "Critter" in m
                   else "가만히 두면 제자리에 서 있지 않거나 혼자 다른 일을 합니다")
        elif row["flyer"] or row["spellcaster"] or row["permanent_cloak"] or any(
                g["ground_weapon"] < 130 and g["ground_range"] > 32 for g in (row, fight.raw_table().get(str(row["subunit1"]), row))):
            why = "날거나, 마법을 쓰거나, 안 보이거나, 멀리 쏘는 유닛은 경기에 끼어듭니다"
        elif m in NOT_MARKERS:
            why = NOT_MARKERS[m]
        if why:
            bad.append(f"markers 의 {m}: {why}. {MARKER_PICKS} 가운데서 고르세요")
    boxes = layout.boxes(d)
    for name, (l, t, r, b) in boxes.items():
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            bad.append(f"{layout.label(name)} 이 맵 밖으로 나갑니다: {l:g},{t:g} - {r:g},{b:g}")
    solid = {k: v for k, v in boxes.items() if re.fullmatch(r"room \d|arena \d|mark \d .*", k)}
    names = list(solid)
    for i, a in enumerate(names):
        for c in names[i + 1:]:
            if over(solid[a], solid[c]):
                bad.append(f"{layout.label(a)} 와 {layout.label(c)} 가 겹칩니다")
    for n, a in enumerate(d["arenas"], 1):
        l, t, r, b = a["box"]
        if r - l < FIELD[0] or b - t < FIELD[1]:
            bad.append(f"{layout.label(layout.field(n))} 이 {FIELD[0]}x{FIELD[1]}칸보다 작습니다. 손을 쓸 자리가 없습니다")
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


def over(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def balance(d: dict, units: dict, games: int = 8) -> tuple[list[str], dict]:
    """조합의 균형, 손을 쓰는 보람, 혼자 할 때의 난이도."""
    rows, bad = fight.measure(d, units, games), []
    for r in rows:
        if not EVEN[0] <= r["even"] <= EVEN[1]:
            strong, weak = SIDES if r["even"] > .5 else SIDES[::-1]
            bad.append(f"{r['card']}번 조합은 {strong} 가 {100 * max(r['even'], 1 - r['even']):.0f}% 이깁니다. "
                       f"{strong} 를 줄이거나 {weak} 를 늘리세요")
        if r["hand"] < HAND:
            bad.append(f"{r['card']}번 조합은 손을 써도 {100 * r['hand']:.0f}% 만 이깁니다. 사거리·속도·마법으로 차이를 낼 유닛을 넣으세요")
        if max(r["solo"][0][0]) < SOLO_CARD:
            bad.append(f"{r['card']}번 조합은 혼자 하면 어느 쪽을 받아도 첫 단계를 거의 못 이깁니다. cpu_size 의 첫 값을 낮추거나 수를 다시 맞추세요")
    skilled, half, plain = (fight.solo_chance(d, rows, x) for x in (1, .5, 0))
    if skilled < SOLO_SKILLED:
        bad.append(f"혼자서 목표를 채우는 비율이 손을 써도 {100 * skilled:.0f}% 입니다. solo_cups 를 늘리거나 cpu_size 나 goal 을 낮추세요")
    if plain > SOLO_PLAIN:
        bad.append(f"혼자서 어택땅만 해도 {100 * plain:.0f}% 가 목표를 채웁니다. solo_cups 를 줄이거나 cpu_size 나 goal 을 올리세요")
    if not SOLO_HALF[0] <= half <= SOLO_HALF[1]:
        bad.append(f"혼자서 반쯤 손을 쓰면 {100 * half:.0f}% 가 목표를 채웁니다. {100 * SOLO_HALF[0]:.0f}~{100 * SOLO_HALF[1]:.0f}% 가 되도록 "
                   "goal 이나 solo_cups 를 고치세요. 질 수도 있어야 하고, 너무 멀어도 안 됩니다")
    return bad, {"cards": rows, "solo": (skilled, half, plain)}


def flow(d: dict, units: dict, extra: str = "") -> tuple[list[str], dict]:
    """1명부터 끝까지 돌려 멈추지 않고 제시간에 끝나는지."""
    rules, bad, times, waits = bracket.Rules(d, units, extra), [], {}, {}
    people = rules.b.people
    runs = [("보통", p) for p in range(1, people + 1)] + [("이탈", people), ("혼자 남음", 3), ("동시 전멸", 2), ("컴퓨터 압승", 1)]
    for case, p in runs:
        g = bracket.play(rules, case, p, 1)
        if not g.present <= set(g.result) or g.problems:
            bad.append(f"{p}명 '{case}' 에서 진행이 멈추거나 상대가 없는 경기가 생깁니다. {g.problems[:1]}")
        if case == "보통":
            times[p], waits[p] = g.minutes, g.longest_idle * bracket.SECOND
            if waits[p] > LONGEST_WAIT:
                bad.append(f"{p}명이면 진 사람이 {waits[p]:.0f}초까지 기다립니다. seconds.fight 나 부대 크기를 줄이거나 seats 를 4로 하세요")
            if not MINUTES[0] <= g.minutes <= MINUTES[1]:
                bad.append(f"{p}명이면 한 판이 약 {g.minutes:.0f}분입니다. goal 이나 max_cups 를 고쳐 {MINUTES[0]}~{MINUTES[1]}분으로 맞추세요")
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


def original(row: dict) -> tuple:
    """UNIx 에 적히는 차례의 원래 값: 체력, 방패, 방어력, 생산 시간, 미네랄, 가스."""
    return row["hp"] * 256, row["shields"], row["armor"], row["build_time"], row["minerals"], row["gas"]


def named(cli, raw: bytes, names: dict[str, str]) -> list[str]:
    """지은 이름이 게임에 나오고 능력치와 무기 피해는 원래 그대로인지. raw 는 UNIx.

    게임은 "기본값 사용" 이 켜진 유닛을 이름까지 통째로 건너뛴다. 끄면 맵에 적힌 능력치와 무기 피해를 쓴다.
    """
    bad, stats, at, columns = [], fight.raw_table(), 228, []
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
        elif tuple(c[i] for c in columns) != original(stats[str(i)]):
            bad.append(f"{unit}: 능력치가 원래 값과 다릅니다")
        shown = re.search(r"표시 이름\s*: (.*) \[맵 이름\]", cli.run("unitdef", "get", cli.path, str(i)))
        if not shown or shown[1] != name:
            bad.append(f"{unit}: 맵에 적힌 이름이 '{name}' 이 아닙니다")
    named_ids = {ids[u] for u in names}
    bad += [f"{stats[str(i)]['name']}: 이름을 안 지었는데 기본값이 꺼져 있습니다" for i in range(228) if raw[i] != 1 and i not in named_ids]
    for r in stats.values():
        for kind in ("ground", "air"):
            w = r[f"{kind}_weapon"]
            if w < 130 and (word(w), word(130 + w)) != (r[f"{kind}_damage"], r[f"{kind}_bonus"]):
                bad.append(f"{r['name']}: 무기 {w} 의 피해가 {word(w)}(+{word(130 + w)}) 로 적혀 있습니다. 원래는 {r[f'{kind}_damage']}(+{r[f'{kind}_bonus']})")
    return bad


def readback(cli, d: dict, units: dict, tables: dict, own: list[str], names: dict[str, str]) -> list[str]:
    """저장된 맵에 설계의 값이 그대로 들어 있는지. 어긋나면 설계가 아니라 골격이나 도구의 잘못이다.

    own 은 골격이 만든 트리거 글들. 사용자가 얹은 트리거는 그 뒤에 있어 여기서 안 본다.
    """
    bad, b = [], Bracket(d["seats"])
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
    for n in range(1, b.final + 1):
        got = armies_of(rows, 8, lambda at: at in (layout.seat(n, 0), layout.seat(n, 1)))
        if got != {army(layout.cpu_army(c, s, units), d["cpu_size"][b.round_of(n) - 1]) for c in d["cards"] for s in SIDES}:
            bad.append(f"맵에서 경기 {n} 의 컴퓨터 부대가 cards 와 cpu_size 로 셈한 것과 다릅니다")
    lost = sum(name == "Set Deaths" and a[0] in ("Player 9", "Player 10", "Player 11", "Player 12") for row in every for name, a in row["do"])
    if lost:
        bad.append(f"P9~P12 의 죽음 수를 바꾸는 액션이 {lost}개 있습니다. 게임이 무시합니다. P8 의 빈 칸을 쓰세요")
    # 표시 유닛, 그리고 사람에게 저 혼자 움직이는 유닛을 주지 않는지 (얹은 트리거까지)
    if {a[1] for row in rows for name, a in row["do"] if name == "Create Unit" and a[3].startswith("mark ")} != set(d["markers"].values()):
        bad.append("맵에서 대진표에 서는 유닛이 markers 와 다릅니다")
    roam = {r["name"].split(" (")[0] for r in fight.raw_table().values() if "Critter" in r["name"]}
    bad += [f"사람에게 {u} 을 줍니다. 크리터는 저 혼자 돌아다닙니다" for u in sorted(
        {a[1] for row in every if min(row["owners"], default=8) <= b.people for name, a in row["do"]
         if name == "Create Unit" and a[1].split(" (")[0] in roam})]
    calls = [(name, a) for row in rows for name, a in row["do"] + row["when"]]
    if {int(a[2]) for name, a in calls if name == "Set Score" and a[1] == "Add"} != {d["win_points"]}:
        bad.append("맵에서 이겼을 때 받는 점수가 win_points 와 다릅니다")
    if max(int(a[3]) for name, a in calls if name == "Score") != d["goal"]:
        bad.append("맵의 목표 점수가 goal 과 다릅니다")
    # 로케이션
    found = {m[5]: tuple(map(int, m.groups()[:4])) for m in re.finditer(
        r"^\s*\d+\s+\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\([^)]*\)\s+(.+?)\s*$", cli.run("location", "list", cli.path), re.M)}
    bad += [f"로케이션 {name} 의 자리가 설계와 다릅니다: {found.get(name)}" for name, box in layout.boxes(d).items()
            if found.get(name) != tuple(round(v * 32) for v in box)]
    # 기술·업그레이드·생산 표, 이름과 능력치
    raw = sections(cli)
    bad += [f"{k.decode()} 표가 설계의 유닛과 다릅니다" for k, v in tables.items() if raw.get(k) != v]
    return bad + named(cli, raw[b"UNIx"], names)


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

    bodies = {v["name"]: v["body"] for v in json.loads(cli.run("unit-stats", cli.install, "--json")).values()}
    full, name_of = 0, scmap.group_terrain_name(d["map"]["tileset"])
    tiles = cli.tiles(0, 0, w, h)
    for n, a in enumerate(d["arenas"], 1):
        l, t, r, b = a["box"]
        left = claim(layout.field(n), a["left"])
        right = flood(grid, cell(a["right"]))
        if not left or cell(a["right"]) not in left:
            bad.append(f"{layout.label(layout.field(n))}: 왼쪽 자리에서 오른쪽 자리로 걸어갈 수 없습니다")
            continue
        # 같은 거리에서 만나는지, 양쪽 절반의 넓이가 같은지
        near = [sum(1 for c, v in one.items() if v < two.get(c, 1 << 30)) for one, two in ((left, right), (right, left))]
        if abs(near[0] - near[1]) > .06 * sum(near):
            bad.append(f"{layout.label(layout.field(n))}: 왼쪽 자리가 먼저 닿는 땅이 {near[0] / 16:.0f}칸, 오른쪽이 {near[1] / 16:.0f}칸입니다. look.marks 를 at 이 작은 쪽으로 옮기거나 size 를 줄이세요")
        if any(not (l - .5 <= x / 4 <= r + .5 and t - .5 <= y / 4 <= b + .5) for x, y in left):
            bad.append(f"{layout.label(layout.field(n))}: 걸을 수 있는 땅이 box 밖으로 나갑니다. box 를 키우거나 땅을 줄이세요")
        if len(left) / 16 < .45 * (r - l) * (b - t):
            bad.append(f"{layout.label(layout.field(n))}: 걸을 수 있는 땅이 네모의 {100 * len(left) / 16 / ((r - l) * (b - t)):.0f}% 뿐입니다. look.marks 의 못 걷는 지형을 줄이세요")
        for side in SIDES:
            x, y = cell(a[side])
            open_ = sum((x + i, y + j) in left for i in range(-14, 14) for j in range(-14, 14))
            if open_ < 28 * 28 * .85:
                bad.append(f"{layout.label(layout.field(n))} 의 {side} 자리 둘레가 막혀 있어 부대가 다 못 섭니다. 7x7칸을 비우세요")
        walked = Counter(name_of.get(tiles[y][x] >> 4) for x, y in {(x // 4, y // 4) for x, y in left})
        plain = max((k for k in walked if k), key=walked.get, default=None)      # 이름 없는 것은 지형 사이를 잇는 조각
        if plain and walked[plain] > MOST_ONE_FLOOR * walked.total():
            bad.append(f"{layout.label(layout.field(n))}: 바닥이 거의 {plain} 한 가지입니다. look 의 rim 이나 marks 로 다른 지형을 섞으세요")
        full += len(left) / 16 > FULL_BOX * (r - l - 4) * (b - t - 4)
    for p, r in enumerate(d["rooms"], 1):
        land = claim(layout.room(p), r["spot"])
        if land and len(land) / 16 < ROOM_AREA:
            bad.append(f"{layout.label(layout.room(p))}: {len(land) / 16:.0f}칸뿐이라 부대가 다 못 섭니다. {ROOM_AREA}칸 이상으로 넓히세요")
        l, t, rr, b = r["box"]
        if any(not (l - .5 <= x / 4 <= rr + .5 and t - .5 <= y / 4 <= b + .5) for x, y in land):
            bad.append(f"{layout.label(layout.room(p))}: 걸을 수 있는 땅이 box 밖으로 나갑니다. 밖에 선 유닛은 경기장으로 못 옮겨집니다")
    for n, slot in enumerate(d["board"], 1):
        for i, side in enumerate(SIDES):
            land = claim(layout.pad(n, i), layout.snap(slot[side]))
            l, t, r, b = layout.boxes(d)[layout.pad(n, i)]
            if land and any(not (l <= x / 4 < r and t <= y / 4 < b) for x, y in land):
                bad.append(f"{layout.label(layout.pad(n, i))}: 땅이 로케이션 밖까지 나가 표시 유닛이 안 지워집니다. 옆 칸과 더 띄우거나 pad_size 를 줄이세요")
            elif land and not any(all(spawn_spots.stands(grid, bodies[u], round(x * 32) + i, round(y * 32) + j) for u in d["markers"].values())
                                  for x, y in [layout.snap(slot[side])] for i in (0, -8, 8, -16, 16) for j in (0, -8, 8, -16, 16)):
                bad.append(f"{layout.label(layout.pad(n, i))}: 땅이 작아 표시 유닛이 벽에 걸리면 게임에 안 나옵니다. terrain.pad_size 를 [4, 2] 로 키우거나 markers 를 작은 유닛으로 바꾸세요")
            elif land and len(land) / 16 > PAD_AREA:
                bad.append(f"{layout.label(layout.pad(n, i))}: 칸이 넓어 표시 유닛이 걸어 나갑니다. {PAD_AREA}칸 아래로 줄이세요")
    if full == len(d["arenas"]):
        bad.append("경기장이 모두 장애물 없는 네모입니다. look 의 shape 을 바꾸거나 못 걷는 지형을 marks 로 두세요")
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
