"""설계가 최소 품질에 닿는지 잰다. 어긋나면 무엇이 왜 안 되는지와 고칠 방향을 돌려준다.

기준값의 근거는 NOTES.md 의 '최소 품질' 절에 있다.
"""
from __future__ import annotations

import re
import string
from collections import Counter, deque

import scmap
import bracket
import engine
import fight
import layout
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
SECONDS = {"ready": (3, 15), "fight": (40, 180), "overtime": (.6, 4), "result": (2, 8), "rest": (2, 12), "ending": (4, 15)}
LONGEST_LINE = 45
EVEN, HAND = (.10, .90), .60                    # 한쪽 부대의 승률, 손 쓰는 쪽의 승률
SOLO_SKILLED, SOLO_HALF, SOLO_PLAIN = .75, (.25, .90), .20    # 혼자 목표를 채우는 비율: 손을 쓸 때, 반쯤 쓸 때, 어택땅만
MINUTES = (6, 50)
FIELD = (20, 14)                                # 경기장 네모의 최소 가로와 세로
APART = (14, 40)                                # 두 자리의 거리
MOST_ONE_FLOOR = .72                            # 한 경기장에서 민바닥 한 지형이 차지할 수 있는 가장 큰 몫
FULL_BOX = .72                                  # 땅이 네모의 이만큼을 넘으면 장애물도 모양도 없는 것이다
ROOM_AREA, PAD_AREA = 40, 24                    # 대기실의 최소 넓이, 표시 칸의 최대 넓이 (타일)


# --- 맵을 만들기 전에 보는 것 ---

def shape(d: dict) -> list[str]:
    """빠진 항목과 원본의 핵심에서 벗어난 항목."""
    bad = [f"설계에 {k} 이(가) 없습니다. NOTES.md 의 '새 맵을 설계하는 순서' 를 보세요" for k in sorted(KEYS - OPTIONAL - set(d))]
    bad += [f"모르는 항목 {k}: 이 놀이의 규칙에 없는 것입니다. 규칙을 더하려면 --extra-triggers 로 얹으세요"
            for k in sorted(set(d) - KEYS)]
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
    if set(d["seconds"]) != set(SECONDS):
        bad.append(f"seconds 에는 {', '.join(SECONDS)} 을 적어 주세요")
    else:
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
            for line in v.split("\n"):
                if len(re.sub(r"[\x00-\x1f]", "", line)) > LONGEST_LINE and not path.startswith(("description", "briefing")):
                    bad.append(f"theme.{path}: 한 줄이 {LONGEST_LINE}자를 넘습니다. 줄을 나누세요")
    walk("", theme)
    return bad


def plan(d: dict) -> list[str]:
    """구도: 겹치거나 맵 밖으로 나간 것, 좌우 조건이 다른 것."""
    bad, (w, h) = [], d["map"]["size"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        bad.append("맵 크기는 64, 96, 128, 192, 256 가운데서 고르세요")
    if len(d["markers"]) != 4 or set(d["markers"]) != set(MARKERS) or len(set(d["markers"].values())) != 4:
        bad.append(f"markers 에는 서로 다른 유닛 넷({', '.join(MARKERS)})을 적어 주세요")
    land = d["terrain"]
    bad += [f"terrain.{k} 이(가) 없습니다. 지형 이름을 적어 주세요" for k in ("base", "path", "pad") if k not in land]
    for n, a in enumerate(d["arenas"], 1):
        look = a.get("look", {})
        if "floor" not in look or look.get("shape") not in layout.OUTLINES:
            bad.append(f"경기장 {n} 의 look 에 floor(바닥 지형)와 shape({', '.join(layout.OUTLINES)} 가운데 하나)을 적어 주세요")
    if bad:
        return bad
    known = known_terrain(d["map"]["tileset"])
    bad += [f"이 타일셋에 {t} 지형이 없습니다. 쓸 수 있는 것: {', '.join(sorted(known))}" for t in layout.used_types(d) if known and t not in known]
    for m in set(d["markers"].values()):
        if any(m in c[s] for c in d["cards"] for s in SIDES):
            bad.append(f"표시 유닛 {m} 이 조합에도 나옵니다. 전멸을 셀 때 섞이므로 다른 유닛을 고르세요")
        row = next((r for r in fight.raw_table().values() if r["name"] == m), None)
        if row is None:
            bad.append(f"표시 유닛 {m}: 그런 유닛이 없습니다")
        elif row["flyer"] or row["spellcaster"] or row["permanent_cloak"] or row["ground_weapon"] < 130 and row["ground_range"] > 32:
            bad.append(f"표시 유닛 {m}: 날거나, 마법을 쓰거나, 안 보이거나, 멀리 쏘는 유닛은 경기에 끼어듭니다. "
                       "Terran Civilian 이나 크리쳐, 근접 영웅으로 고르세요")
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
            bad.append(f"경기장 {n} 이 {FIELD[0]}x{FIELD[1]}칸보다 작습니다. 손을 쓸 자리가 없습니다")
        far = ((a["left"][0] - a["right"][0]) ** 2 + (a["left"][1] - a["right"][1]) ** 2) ** .5
        if not APART[0] <= far <= APART[1]:
            bad.append(f"경기장 {n} 의 두 자리가 {far:.0f}칸 떨어져 있습니다. {APART[0]}~{APART[1]}칸으로 맞추세요")
        for name, ring in layout.rings(d, n).items():
            for other, box in solid.items():
                if other != layout.field(n) and over(ring, box):
                    bad.append(f"{layout.label(other)} 가 경기장 {n} 바로 옆입니다. 밖으로 나간 유닛을 잡는 띠({layout.RING}칸)를 비워 두세요")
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
    rules, bad, times = bracket.Rules(d, units, extra), [], {}
    people = rules.b.people
    runs = [("보통", p) for p in range(1, people + 1)] + [("이탈", people), ("혼자 남음", 3), ("동시 전멸", 2), ("컴퓨터 압승", 1)]
    for case, p in runs:
        g = bracket.play(rules, case, p, 1)
        if not g.present <= set(g.result) or g.problems:
            bad.append(f"{p}명 '{case}' 에서 진행이 멈추거나 상대가 없는 경기가 생깁니다. {g.problems[:1]}")
        if case == "보통":
            times[p] = g.minutes
            if not MINUTES[0] <= g.minutes <= MINUTES[1]:
                bad.append(f"{p}명이면 한 판이 약 {g.minutes:.0f}분입니다. goal 이나 max_cups 를 고쳐 {MINUTES[0]}~{MINUTES[1]}분으로 맞추세요")
    return bad, {"minutes": times}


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
                       + (". terrain.pad_size 를 [5, 2] 로 키워 보세요" if name.startswith("대진표") else ""))
        for other in {owner[c] for c in land if c in owner} - {name}:
            bad.append(f"{name} 이 {other} 와 걸어서 이어집니다. 사이에 못 걷는 지형을 두세요")
        owner.update(dict.fromkeys(land, name))
        return land

    full, name_of = 0, scmap.group_terrain_name(d["map"]["tileset"])
    tiles = cli.tiles(0, 0, w, h)
    for n, a in enumerate(d["arenas"], 1):
        l, t, r, b = a["box"]
        left = claim(layout.field(n), a["left"])
        right = flood(grid, cell(a["right"]))
        if not left or cell(a["right"]) not in left:
            bad.append(f"경기장 {n}: 왼쪽 자리에서 오른쪽 자리로 걸어갈 수 없습니다")
            continue
        # 같은 거리에서 만나는지, 양쪽 절반의 넓이가 같은지
        near = [sum(1 for c, v in one.items() if v < two.get(c, 1 << 30)) for one, two in ((left, right), (right, left))]
        if abs(near[0] - near[1]) > .06 * sum(near):
            bad.append(f"경기장 {n}: 왼쪽 자리가 먼저 닿는 땅이 {near[0] / 16:.0f}칸, 오른쪽이 {near[1] / 16:.0f}칸입니다. 좌우를 똑같이 그리세요")
        if any(not (l - .5 <= x / 4 <= r + .5 and t - .5 <= y / 4 <= b + .5) for x, y in left):
            bad.append(f"경기장 {n}: 걸을 수 있는 땅이 box 밖으로 나갑니다. box 를 키우거나 땅을 줄이세요")
        if len(left) / 16 < .45 * (r - l) * (b - t):
            bad.append(f"경기장 {n}: 걸을 수 있는 땅이 네모의 {100 * len(left) / 16 / ((r - l) * (b - t)):.0f}% 뿐입니다. 장애물을 줄이세요")
        for side in SIDES:
            x, y = cell(a[side])
            open_ = sum((x + i, y + j) in left for i in range(-14, 14) for j in range(-14, 14))
            if open_ < 28 * 28 * .85:
                bad.append(f"경기장 {n} 의 {side} 자리 둘레가 막혀 있어 부대가 다 못 섭니다. 7x7칸을 비우세요")
        walked = Counter(name_of.get(tiles[y][x] >> 4) for x, y in {(x // 4, y // 4) for x, y in left})
        plain = max((k for k in walked if k), key=walked.get, default=None)      # 이름 없는 것은 지형 사이를 잇는 조각
        if plain and walked[plain] > MOST_ONE_FLOOR * walked.total():
            bad.append(f"경기장 {n}: 바닥이 거의 {plain} 한 가지입니다. look 의 rim 이나 marks 로 다른 지형을 섞으세요")
        full += len(left) / 16 > FULL_BOX * (r - l) * (b - t)
    for p, r in enumerate(d["rooms"], 1):
        land = claim(layout.room(p), r["spot"])
        if land and len(land) / 16 < ROOM_AREA:
            bad.append(f"방 {p}: {len(land) / 16:.0f}칸뿐이라 부대가 다 못 섭니다. {ROOM_AREA}칸 이상으로 넓히세요")
        l, t, rr, b = r["box"]
        if any(not (l - .5 <= x / 4 <= rr + .5 and t - .5 <= y / 4 <= b + .5) for x, y in land):
            bad.append(f"방 {p}: 걸을 수 있는 땅이 box 밖으로 나갑니다. 밖에 선 유닛은 경기장으로 못 옮겨집니다")
    for n, slot in enumerate(d["board"], 1):
        for i, side in enumerate(SIDES):
            land = claim(layout.pad(n, i), layout.snap(slot[side]))
            l, t, r, b = layout.boxes(d)[layout.pad(n, i)]
            if land and any(not (l <= x / 4 < r and t <= y / 4 < b) for x, y in land):
                bad.append(f"{layout.label(layout.pad(n, i))}: 땅이 로케이션 밖까지 나가 표시 유닛이 안 지워집니다. 옆 칸과 더 띄우거나 pad_size 를 줄이세요")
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
