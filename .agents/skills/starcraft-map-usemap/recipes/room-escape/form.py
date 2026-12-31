"""설계 파일의 꼴. 칸마다 꼴, 필요한지, 뜻을 적어 두고 틀린 칸을 한 번에 모두 알려 준다. NOTES.md 의 표는 여기서 뽑는다."""
from __future__ import annotations

import json

from kinds import KINDS

num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
spot = lambda v: isinstance(v, list) and len(v) == 2 and all(map(num, v))


def shape(v) -> bool:
    if not isinstance(v, list) or not v:
        return False
    if v[0] == "-":
        return len(v) == 2 and shape(v[1]) and v[1][0] != "-"
    size = {"o": 5, "b": 5}.get(v[0])
    return all(map(num, v[1:])) and (len(v) == size if size else v[0] == "r" and len(v) >= 6 and len(v) % 2 == 0)


TYPES = {
    "text": (lambda v: isinstance(v, str) and v.strip() != "", "글"),
    "texts": (lambda v: isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v), "글 목록"),
    "int": (whole, "정수"), "ints": (lambda v: isinstance(v, list) and all(map(whole, v)), "정수 목록"),
    "both": (lambda v: whole(v) or isinstance(v, list) and len(v) == 2 and all(map(whole, v)), "정수, 또는 [혼자일 때, 모두일 때]"),
    "spot": (spot, "[x, y] 타일"), "origin": (lambda v: spot(v) and all(map(whole, v)), "[x, y] 타일(정수)"), "size": (lambda v: spot(v) and all(map(whole, v)), "[너비, 높이] 타일"),
    "spots": (lambda v: isinstance(v, list) and all(map(spot, v)), "[x, y] 목록"),
    "origins": (lambda v: isinstance(v, list) and all(isinstance(p, list) and len(p) in (2, 3) and spot(p[:2]) and all(map(whole, p[:2])) and (len(p) == 2 or p[2] in ("x", "y", "xy")) for p in v),
                '맵 좌표 [x, y] 목록. [x, y, "x"] 는 좌우, "y" 는 위아래, "xy" 는 둘 다 뒤집어 놓는다'),
    "rects": (lambda v: isinstance(v, list) and all(isinstance(z, list) and len(z) == 4 and all(map(num, z)) for z in v), "[x, y, 너비, 높이] 목록"),
    "land": (lambda v: isinstance(v, list) and v and all(map(shape, v)), "도형 목록"),
    "ground": (lambda v: isinstance(v, list) and all(isinstance(g, list) and len(g) == 2 and isinstance(g[0], str) and num(g[1]) and -.9 <= g[1] <= .9 for g in v), "[바닥 이름, 문턱 -0.9~0.9] 목록"),
    "table": (lambda v: isinstance(v, dict), "이름 → 값"), "rooms": (lambda v: isinstance(v, list) and all(isinstance(m, dict) for m in v), "방 목록"),
}
AREA = {"at": ("origin", 1, "맵에서 상자의 왼쪽 위"), "size": ("size", 1, "상자 크기"), "land": ("land", 1, "땅"), "ground": ("ground", 0, "여기만 다르게 깔 바닥")}
TOP = {
    "title": ("text", 1, "맵 이름"), "description": ("text", 1, "로비에서 보이는 설명"), "concept": ("text", 1, "컨셉 한 문장. 맵에는 안 나온다"),
    "choices": ("texts", 1, "플레이어가 계속 하는 고민 2~3개. 맵에는 안 나온다"), "players": ("int", 1, "사람 수 1~7. 원본은 7"), "map": ("table", 1, "크기와 타일셋"),
    "runner": ("text", 1, "문까지 걸어가는 말. 일꾼과 크리터가 아닌 지상 유닛"), "gate": ("text", 1, "방 사이 문을 막는 건물. NOTES.md 의 유닛 절에 있는 7종"), "mark": ("text", 1, "서야 할 곳에 뜨는 표시. NOTES.md 의 유닛 절에 있는 5종"),
    "lives": ("both", 1, "목숨제의 목숨 3~20"), "clock": ("both", 1, "제한 시간. 화면 시계의 숫자(1200 이면 20:00)다. 시계는 실제보다 1.5배 빨리 준다"),
    "lobby": ("table", 1, "방식을 고르는 곳"), "goal": ("table", 1, "마지막 방을 깨면 가는 곳"), "store": ("table", 0, "order 방이 있을 때 요구 건물과 인구 건물을 두는 곳"),
    "rooms": ("rooms", 1, "방 5~9개. 적은 차례가 깨는 차례"), "stats": ("table", 1, "유닛 → {hp, shields, armor}. 종류마다 맵 전체에 하나뿐이다"),
    "names": ("table", 1, "유닛 → 화면에 보이는 이름. 맵에 나오는 유닛을 모두 적는다(NOTES.md 의 유닛 절)"), "text": ("table", 1, "방과 상관없는 글"), "sounds": ("table", 1, "때마다 부를 소리"),
}
MAP = {"size": ("size", 1, "64 96 128 192 256 가운데"), "tileset": ("int", 1, "--tilesets"), "seed": ("int", 1, "해안과 얼룩, 장식만 바꾼다"), "ground": ("ground", 1, "땅에 얹을 얼룩")}
LOBBY = {**AREA, "start": ("spot", 1, "말이 나오는 곳"), "lives": ("spot", 1, "목숨제 발판"), "one": ("spot", 1, "한 명만 살아 있으면 되는 방식의 발판"), "coin": ("spot", 1, "아무도 안 죽어야 하는 방식의 발판")}
GOAL = {**AREA, "spot": ("spot", 1, "도착하는 곳")}
STORE = {**AREA, "build": ("spots", 1, "건물의 왼쪽 위 칸. 배럭스는 서플라이(3x2), 파이어뱃이나 메딕이 있으면 아카데미(3x2), 고스트면 아카데미와 코버트 옵스(2x2). 게이트웨이는 파일런(2x2), 드라군이면 사이버네틱스 코어(3x2), 하이템플러면 템플러 아카이브(3x2). 이 차례로 하나씩. 사람마다 같은 자리에 겹쳐 놓는다")}
ROOM = {
    "id": ("text", 1, "영문 이름"), "kind": ("text", 1, " ".join(KINDS)), **AREA, "back": ("spot", 1, "되살아나고 되돌아오는 곳"),
    "entry": ("spot", 0, "앞 방을 깬 사람이 오는 곳. 첫 방만 뺀다"), "gate": ("spot", 0, "entry 와 back 사이 문. 첫 방만 뺀다"),
    "arena": ("table", 0, "칸마다 똑같이 놓이는 시험장. bays 만 없다"), "units": ("table", 1, "역할 → 유닛"), "text": ("table", 1, "title, goal, tip, fail")}
ARENA = {k: AREA[k] for k in ("size", "land", "ground")}
STAT = {"hp": "체력", "shields": "방패", "armor": "방어력", "minerals": "미네랄", "gas": "가스", "build_time": "생산 시간(프레임)"}
TEXTS = {
    "intro": "시작하자마자. 발판 셋이 무엇인지", "objectives": "목표창(F2). 노랑 제목, 초록 이기는 법, 빨강 지는 법, 세 방식", "stage": "방에 들어설 때. {number} {rooms} {title} {goal} {tip} 을 쓴다",
    "start": "칸에 들어갔을 때. {tip}", "fail": "칸에서 실패했을 때. {fail}", "pass": "자기 칸을 깼을 때", "busy": "남이 하는 칸에 들어가려 할 때", "clear": "모두 깨서 문이 열릴 때",
    "life": "목숨이 하나 줄었을 때", "out": "목숨이 다 떨어졌을 때", "timeout": "시간이 다 됐을 때", "wiped": "한 명도 안 남았을 때", "fell": "아무도 안 죽기에서 누가 죽었을 때",
    "won": "모두 탈출했을 때", "board_lives": "목숨제 점수판 제목", "board_one": "죽은 횟수 점수판 제목", "board_coin": "아무도 안 죽기 점수판 제목"}
TEXT = {k: ("text", 1, v) for k, v in TEXTS.items()} | {"forces": ("texts", 1, "세력 이름 둘: 사람, 컴퓨터"), "briefing": ("texts", 1, "시작 전에 한 줄씩 나오는 글 3~5줄")}
SOUNDS = {"enter": "방이나 칸에 들어감", "go": "뽑기 시작", "hit": "하나 맞힘", "warn": "폭탄이 뜨거나 표시가 옮겨 감", "pass": "내 칸을 깸", "clear": "문이 열림", "fail": "죽음", "lose": "짐", "win": "탈출"}
ROOM_TEXT = {"title": 14, "goal": 40, "tip": 90, "fail": 60}
COLORS = {"\3": "\\u0003(노랑) 제목", "\7": "\\u0007(초록) 이기는 법", "\6": "\\u0006(빨강) 지는 법"}      # 목표창에 꼭 있어야 하는 색
HUB = ("doors", "booths", "bays", "nest")          # 방 좌표에 적는 자리. 나머지 자리는 시험장 좌표다


def own(kind: str):
    """(방에 적는 칸, 시험장에 적는 칸). 값은 (꼴, 필요한지, 뜻, 최소, 최대)."""
    k = KINDS[kind]
    out = {n: (t, n not in getattr(k, "OPTIONAL", ()), why, lo, hi) for n, (t, why, lo, hi) in k.FIELDS.items()}
    inner = {n: v for n, v in out.items() if n not in HUB and v[0] in ("spot", "spots", "rects")}
    return {n: v for n, v in out.items() if n not in inner}, inner


def shown(text: str) -> int:
    """화면에 보이는 글자 수. 색 코드는 안 센다."""
    return sum(c == "\n" or c >= " " for c in text)


def look(v, fields: dict, where: str, bad: list) -> bool:
    """꼴을 본다. 문제가 없으면 참."""
    start = len(bad)
    if not isinstance(v, dict):
        bad.append(f"{where}: 이름 → 값 꼴로 적으세요")
        return False
    bad += [f"{where}.{k}: 모르는 칸입니다. 쓸 수 있는 것: {', '.join(fields)}" for k in v if k not in fields]
    for k, row in fields.items():
        kind, need, why = row[:3]
        if k not in v:
            if need:
                bad.append(f"{where}.{k}: 빠졌습니다. {why} ({TYPES[kind][1]})")
        elif not TYPES[kind][0](v[k]):
            bad.append(f"{where}.{k}: {json.dumps(v[k], ensure_ascii=False)[:60]} 은 꼴이 틀렸습니다. {TYPES[kind][1]} 로 적으세요")
        elif len(row) > 3 and row[3] is not None:
            lo, hi = row[3:5]
            got = [len(v[k])] if kind in ("spots", "origins", "rects", "ints") else v[k] if isinstance(v[k], list) else [v[k]]
            if any(not lo <= x <= hi for x in got):
                bad.append(f"{where}.{k}: {v[k] if kind in ('int', 'both') else str(got[0]) + '개'}. {lo}~{hi} 로 하세요. {why}")
    return len(bad) == start


def check(d: dict) -> list[str]:
    bad: list[str] = []
    if not look(d, TOP, "설계", bad):
        return bad
    look(d["map"], MAP, "map", bad)
    look(d["lobby"], LOBBY, "lobby", bad)
    look(d["goal"], GOAL, "goal", bad)
    if "store" in d:
        look(d["store"], STORE, "store", bad)
    if look(d["text"], TEXT, "text", bad):
        miss = [why for c, why in COLORS.items() if c not in d["text"]["objectives"]]
        if miss:
            bad.append(f"text.objectives: 색이 빠졌습니다. {', '.join(miss)}에 넣으세요. 줄마다 맨 앞에 적습니다")
    look(d["sounds"], {k: ("text", 1, v) for k, v in SOUNDS.items()}, "sounds", bad)
    for u, row in d["stats"].items():
        look(row, {k: ("int", 0, v) for k, v in STAT.items()}, f"stats.{u}", bad)
    for i, m in enumerate(d["rooms"]):
        where = f"rooms[{m.get('id', i)}]"
        if m.get("kind") not in KINDS:
            bad.append(f"{where}.kind: 모르는 종류입니다. {', '.join(KINDS)} 가운데 고르세요")
            continue
        outer, inner = own(m["kind"])
        if look(m, {**ROOM, **outer}, where, bad):
            if inner:
                look(m.get("arena"), {**ARENA, **inner}, where + ".arena", bad)
            elif "arena" in m:
                bad.append(f"{where}.arena: {m['kind']} 에는 시험장이 없습니다. 빼세요")
            look(m["units"], {r: ("texts" if r == "types" else "text", 1, why) for r, (_, why) in KINDS[m["kind"]].ROLES.items()}, where + ".units", bad)
            if look(m["text"], {k: ("text", 1, f"{n}자까지") for k, n in ROOM_TEXT.items()}, where + ".text", bad):
                bad += [f"{where}.text.{k}: {shown(m['text'][k])}자입니다. {n}자까지로 줄이세요" for k, n in ROOM_TEXT.items() if shown(m["text"][k]) > n]
            if "booths" in m and len(m["booths"]) != len(m["doors"]):
                bad.append(f"{where}: doors {len(m['doors'])}개와 booths {len(m['booths'])}개의 수가 다릅니다")
            if i and not ("entry" in m and "gate" in m):
                bad.append(f"{where}: entry 와 gate 가 있어야 합니다. 앞 방을 먼저 깬 사람이 기다리는 곳입니다")
    return bad


def table() -> str:
    """설계 칸을 마크다운 표로."""
    out = []

    def rows(title, fields):
        out.extend([f"**{title}**", "", "| 칸 | 꼴 | 필요 | 값 | 뜻 |", "|---|---|---|---|---|"])
        for k, r in fields.items():
            span = f"{r[3]}~{r[4]}" + ("개" if r[0] in ("spots", "origins", "rects", "ints") else "") if len(r) > 3 and r[3] is not None else "-"
            out.append(f"| `{k}` | {TYPES[r[0]][1]} | {'꼭' if r[1] else '빼도 됨'} | {span} | {r[2]} |")
        out.append("")
    rows("맨 바깥", TOP)
    rows("`map`", MAP)
    rows("`lobby`", LOBBY)
    rows("`goal`", GOAL)
    rows("`store`", STORE)
    rows("방 하나 (`rooms` 의 한 줄). 좌표는 방의 왼쪽 위가 (0, 0) 이다", ROOM)
    rows("`arena`. 좌표는 시험장의 왼쪽 위가 (0, 0) 이다", ARENA)
    for k, K in KINDS.items():
        outer, inner = own(k)
        rows(f"`{k}` 방에 더 적는 칸", outer)
        if inner:
            rows(f"`{k}` 의 `arena` 에 더 적는 칸", inner)
        out.extend([f"역할: " + ("없음" if not K.ROLES else ", ".join(f"`{r}` {why}" for r, (_, why) in K.ROLES.items())), ""])
    rows("`text`", TEXT)
    rows("`sounds`", {k: ("text", 1, v) for k, v in SOUNDS.items()})
    return "\n".join(out)
