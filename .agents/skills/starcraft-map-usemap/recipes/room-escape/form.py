"""설계 파일의 꼴. 칸마다 꼴, 필요한지, 뜻을 적어 두고 틀린 칸을 한 번에 모두 알려 준다. NOTES.md 의 표는 여기서 뽑는다."""
from __future__ import annotations

import json

from kinds import KINDS
from rules import COUNTED, FALLS

SIGHTS = {"room": "지금 하는 방과 그 시험장을 모두가 본다. 남이 하는 것을 구경한다", "self": "자기 말과 유닛 둘레만 본다. 남이 하는 것도 안 보인다", "all": "처음부터 맵을 다 본다. bend.sight 에 까닭을 적는다"}
LEVELS = ("easy", "normal", "hard", "brutal")
MANY = ("types", "fighters", "flyers", "heroes")          # 유닛을 여럿 적을 수 있는 역할

num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
some = lambda v: whole(v) and v > 0 or isinstance(v, list) and len(v) == 2 and all(map(whole, v)) and 0 <= v[0] <= v[1] > 0      # 적의 수. 사람이 늘면 늘기만 한다
spot = lambda v: isinstance(v, list) and len(v) == 2 and all(map(num, v))


def shape(v) -> bool:
    if not isinstance(v, list) or not v:
        return False
    if v[0] == "-":
        return len(v) == 2 and shape(v[1]) and v[1][0] != "-"
    if v[0] == "#":                          # 다섯째 뒤에 바닥 이름을 붙일 수 있다
        return len(v) in (5, 6) and all(map(whole, v[1:5])) and all(isinstance(x, str) for x in v[5:])
    size = {"o": 5, "b": 5}.get(v[0])
    return all(map(num, v[1:])) and (len(v) == size if size else v[0] == "r" and len(v) >= 6 and len(v) % 2 == 0)


TYPES = {
    "text": (lambda v: isinstance(v, str) and v.strip() != "", "글"),
    "texts": (lambda v: isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v), "글 목록"),
    "int": (whole, "정수"), "ints": (lambda v: isinstance(v, list) and all(map(whole, v)), "정수 목록"),
    "groups": (lambda v: isinstance(v, list) and v and all(isinstance(g, list) and g and all(map(whole, g)) for g in v), "번호 묶음의 목록"),
    "pairs": (lambda v: isinstance(v, list) and v and all(isinstance(g, list) and len(g) == 2 and all(map(whole, g)) for g in v), "[번호, 번호] 의 목록"),
    "paths": (lambda v: isinstance(v, list) and v and all(isinstance(g, list) and 2 <= len(g) <= 7 and all(map(spot, g)) for g in v), "[x, y] 목록의 목록"),
    "waves": (lambda v: isinstance(v, list) and v and all(isinstance(w, dict) and set(w) == {"at", "foes"} and (w["at"] == "clear" or whole(w["at"]) and w["at"] >= 0)
                                                          and isinstance(w["foes"], list) and w["foes"] and all(isinstance(f, list) and len(f) == 3 and all(whole(x) and x > 0 for x in f[:2]) and some(f[2]) for f in w["foes"]) for w in v),
              '{"at": 바퀴 또는 "clear", "foes": [[foe 번호, den 번호, 수]...]} 의 목록'),
    "mix": (lambda v: v == "random" or isinstance(v, dict) and v and all(whole(n) and n > 0 for n in v.values()), '"random" 또는 {유닛: 수}'),
    "pick": (lambda v: v in ("order", "random"), '"order" 또는 "random"'), "win": (lambda v: v in ("kill", "hold"), '"kill" 또는 "hold"'),
    "wipe": (lambda v: v in ("reset", "keep"), '"reset" 또는 "keep"'), "sight": (lambda v: v in SIGHTS, " ".join(SIGHTS)), "units": (lambda v: isinstance(v, str) and v != "" or TYPES["texts"][0](v), "유닛 또는 유닛 목록"),
    "when": (lambda v: v in ("pass", "first") or whole(v) and v > 0, '"pass"(깨면), "first"(한 번에 깨면), 또는 정수(그 바퀴 안에 깨면)'),
    "level": (lambda v: v in LEVELS, " ".join(LEVELS)), "fall": (lambda v: v in FALLS, " ".join(FALLS)), "modes": (lambda v: isinstance(v, list) and 1 <= len(v) <= 4 and all(isinstance(m, dict) for m in v), "방식 1~4개의 목록"),
    "spot": (spot, "[x, y] 타일"), "origin": (lambda v: spot(v) and all(map(whole, v)), "[x, y] 타일(정수)"), "size": (lambda v: spot(v) and all(map(whole, v)), "[너비, 높이] 타일"),
    "spots": (lambda v: isinstance(v, list) and all(map(spot, v)), "[x, y] 목록"),
    "origins": (lambda v: isinstance(v, list) and all(isinstance(p, list) and len(p) in (2, 3) and spot(p[:2]) and all(map(whole, p[:2])) and (len(p) == 2 or p[2] in ("x", "y", "xy")) for p in v),
                '맵 좌표 [x, y] 목록. [x, y, "x"] 는 좌우, "y" 는 위아래, "xy" 는 둘 다 뒤집어 놓는다'),
    "rects": (lambda v: isinstance(v, list) and all(isinstance(z, list) and len(z) == 4 and all(map(num, z)) for z in v), "[x, y, 너비, 높이] 목록"),
    "land": (lambda v: isinstance(v, list) and v and all(map(shape, v)), "도형 목록"),
    "ground": (lambda v: isinstance(v, list) and all(isinstance(g, list) and len(g) == 2 and isinstance(g[0], str) and num(g[1]) and -.9 <= g[1] <= .9 for g in v), "[바닥 이름, 문턱 -0.9~0.9] 목록"),
    "flag": (lambda v: isinstance(v, bool), "true 또는 false"), "table": (lambda v: isinstance(v, dict), "이름 → 값"), "rooms": (lambda v: isinstance(v, list) and all(isinstance(m, dict) for m in v), "방 목록"),
}
AREA = {"at": ("origin", 1, "맵에서 상자의 왼쪽 위"), "size": ("size", 1, "상자 크기"), "land": ("land", 1, "땅"), "ground": ("ground", 0, "여기만 다르게 깔 바닥")}
TOP = {
    "title": ("text", 1, "맵 이름"), "description": ("text", 1, "로비에서 보이는 설명"), "concept": ("text", 1, "컨셉 한 문장. 맵에는 안 나온다"),
    "choices": ("texts", 1, "플레이어가 계속 하는 고민 2~3개. 맵에는 안 나온다"), "players": ("int", 0, "앉을 수 있는 사람 수. 빼면 7(컴퓨터가 쓰는 8번 말고 모두). 더 적게 하려면 까닭을 bend.seats 에 적는다"),
    "headcount": ("flag", 0, "인원 보정. 빼면 켜진다. 다 같이 싸우는 방(raid)에서 사람이 늘면 적의 수만 는다. false 면 몇 명이 하든 가득 찬 때의 수가 나온다"), "map": ("table", 1, "크기와 타일셋"),
    "runner": ("text", 1, "문까지 걸어가는 말. 걷는 유닛이면 된다"), "swift": ("flag", 0, "true 면 말이 이동 속도 업그레이드가 된 채로 시작한다(저글링, 질럿, 히드라, 울트라, 벌처). mine 방이 있으면 저글링으로 하고 켠다"), "gate": ("text", 1, "방 사이 문을 막는 건물. 4x3타일까지"), "mark": ("text", 1, "서야 할 곳에 뜨는 표시. NOTES.md 의 유닛 절에 있는 5종"),
    "modes": ("modes", 1, "하는 방식. 죽으면 어떻게 되나, 목숨, 시계, 난이도. 하나면 고르지 않고 시작한다"), "pads": ("table", 1, "바닥 표시로 쓸 건물"),
    "sight": ("sight", 1, "안 가 본 곳은 검다. 무엇을 밝히나: " + ". ".join(f"{k} 는 {v}" for k, v in SIGHTS.items())),
    "lobby": ("table", 0, "방식을 고르는 곳. 방식이 하나면 뺄 수 있고, 빼면 첫 방에서 바로 시작한다"), "goal": ("table", 1, "마지막 방을 깨면 가는 곳"), "store": ("table", 0, "order 방이 있을 때 요구 건물과 인구 건물을 두는 곳"),
    "rooms": ("rooms", 1, "방 1~12개. 적은 차례가 깨는 차례. 종류는 마음대로"), "stats": ("table", 1, "유닛 → {hp, shields, armor}. 종류마다 맵 전체에 하나뿐이다"),
    "names": ("table", 1, "유닛 → 화면에 보이는 이름. 맵에 나오는 유닛을 모두 적는다(NOTES.md 의 유닛 절)"), "text": ("table", 1, "방과 상관없는 글"), "sounds": ("table", 1, "때마다 부를 소리"),
    "bend": ("table", 0, "사용자가 한 말을 적으면 풀리는 것"),
}
MODE = {"id": ("text", 1, "영문 이름"), "fall": ("fall", 1, "죽으면: " + ". ".join(f"{k} 는 {v}" for k, v in FALLS.items())), "lives": ("int", 0, "lives, alone, pool 에서만. 목숨 1~99"),
        "clock": ("int", 1, "제한 시간. 화면 시계의 숫자(1200 이면 20:00)이고 실제보다 1.5배 빨리 준다. 0 이면 시계가 없다"), "difficulty": ("level", 1, "이 방식이 얼마나 어려워야 하나. 모의가 이것에 맞는지 본다"),
        "board": ("text", 1, "점수판 제목"), "at": ("spot", 0, "로비 안의 발판 자리. 로비가 있으면 꼭"), "pad": ("text", 0, "발판으로 쓸 비콘. 로비가 있으면 꼭")}
PADS = {"door": ("text", 1, "칸 문"), "spot": ("text", 1, "서야 하는 자리(bays, sync)"), "goal": ("text", 1, "도착하는 곳")}
REWARD = {"when": ("when", 1, "언제 주나. bays, mine, sync, raid 는 pass 만"), "lives": ("int", 0, "목숨을 몇 개"), "clock": ("int", 0, "시계를 얼마나 늘리나(화면 시계의 숫자)")}
BEND = {"similar": ("text", 0, "앞서 만든 맵과 비슷해도 된다"), "seats": ("text", 0, "사람 자리를 7개보다 적게 한다"),
        "sight": ("text", 0, "처음부터 맵을 다 보여 준다"), "clock": ("text", 0, "시계가 아주 넉넉해도 된다")}
MAP = {"size": ("size", 1, "64 96 128 192 256 가운데"), "tileset": ("int", 1, "--tilesets"), "seed": ("int", 1, "해안과 얼룩, 장식만 바꾼다"), "ground": ("ground", 1, "붓으로 그린 땅에 얹을 얼룩. 네모 땅만 쓰면 [] 로 둔다"),
       "floor": ("text", 0, "네모 땅(#)의 바닥. # 을 쓰면 꼭"), "walls": ("flag", 0, "네모 땅에 건물 벽을 두르나. 타일셋 0 4 5 6 7 만 된다. # 을 쓰면 꼭"),
       "dark": ("flag", 0, "true 면 방 바깥이 아무것도 없는 검은 칸이다. 네모 땅만 쓸 때")}
LOBBY = {**AREA, "start": ("spot", 1, "말이 나오는 곳")}
GOAL = {**AREA, "spot": ("spot", 1, "도착하는 곳")}
STORE = {**AREA, "build": ("spots", 1, "건물의 왼쪽 위 칸. 배럭스는 서플라이(3x2), 파이어뱃이나 메딕이 있으면 아카데미(3x2), 고스트면 아카데미와 코버트 옵스(2x2). 팩토리와 스타포트는 서플라이, 골리앗이 있으면 아머리(3x2). 게이트웨이는 파일런(2x2), 드라군이면 사이버네틱스 코어(3x2), 하이템플러면 템플러 아카이브(3x2). 이 차례로 하나씩. 사람마다 같은 자리에 겹쳐 놓는다")}
ROOM = {
    "id": ("text", 1, "영문 이름"), "kind": ("text", 1, " ".join(KINDS)), **AREA, "back": ("spot", 1, "되살아나고 되돌아오는 곳"),
    "entry": ("spot", 0, "앞 방을 깬 사람이 오는 곳. 첫 방만 뺀다"), "gate": ("spot", 0, "entry 와 back 사이 문. 첫 방만 뺀다"),
    "arena": ("table", 0, "칸마다 똑같이 놓이는 시험장. bays 만 없다"), "units": ("table", 1, "역할 → 유닛"), "text": ("table", 1, "title, goal, tip, fail, story"), "reward": ("table", 0, "깨면 주는 것")}
ARENA = {k: AREA[k] for k in ("size", "land", "ground")}
STAT = {"hp": "체력", "shields": "방패", "armor": "방어력", "minerals": "미네랄", "gas": "가스", "build_time": "생산 시간(프레임)"}
TEXTS = {
    "intro": "시작하자마자. 발판마다 무엇인지. {lives} {clock} 은 첫 방식의 것, {lives:id} {clock:id} 는 그 방식의 것", "objectives": "목표창(F2). 노랑 제목, 초록 이기는 법, 빨강 지는 법", "stage": "방에 들어설 때. {number} {rooms} {title} {goal} {tip} 을 쓴다",
    "start": "칸에 들어갔을 때. {tip}", "fail": "칸에서 실패했을 때. {fail}", "pass": "자기 칸을 깼을 때", "busy": "남이 하는 칸에 들어가려 할 때", "clear": "모두 깨서 문이 열릴 때",
    "life": "목숨이 하나 줄었을 때", "out": "목숨이 다 떨어졌을 때. lives 면 모두에게, alone 이면 그 사람에게", "timeout": "시간이 다 됐을 때", "wiped": "한 명도 안 남았을 때", "fell": "누가 죽어서 끝났을 때(over)",
    "won": "모두 탈출했을 때"}
NEEDED = {"life": COUNTED, "out": ("lives", "alone"), "wiped": ("pool", "crew"), "fell": ("over",)}      # 그 방식이 있을 때만 쓰는 글
TEXT = {k: ("text", k not in NEEDED and k != "timeout", v) for k, v in TEXTS.items()} | {"reward": ("text", 0, "reward 를 받았을 때. 방에 reward 가 있으면 꼭"),"forces": ("texts", 1, "세력 이름 둘: 사람, 컴퓨터"), "briefing": ("texts", 1, "시작 전에 한 줄씩 나오는 글 3~5줄")}
SOUNDS = {"enter": "방이나 칸에 들어감", "go": "뽑기 시작", "hit": "하나 맞힘", "warn": "폭탄이 뜨거나 표시가 옮겨 감", "pass": "내 칸을 깸", "clear": "문이 열림", "fail": "죽음", "lose": "짐", "win": "탈출"}
COUNT = ("text", 0, "mine 에서 끝나기 전에 1초마다. 빼면 hit 과 같다")
ROOM_TEXT = {"title": 14, "goal": 40, "tip": 90, "fail": 60, "story": 160}
COLORS = {"\3": "\\u0003(노랑) 제목", "\7": "\\u0007(초록) 이기는 법", "\6": "\\u0006(빨강) 지는 법"}      # 목표창에 꼭 있어야 하는 색
HUB = ("doors", "booths", "bays", "nest", "bar")          # 방 좌표에 적는 자리. 나머지 자리는 시험장 좌표다


LISTS = ("spots", "origins", "rects", "ints", "groups", "pairs", "paths", "waves")


def own(kind: str):
    """(방에 적는 칸, 시험장에 적는 칸). 값은 (꼴, 필요한지, 뜻, 최소, 최대)."""
    k = KINDS[kind]
    out = {n: (t, n not in getattr(k, "OPTIONAL", ()), why, lo, hi) for n, (t, why, lo, hi) in k.FIELDS.items()}
    inner = {n: v for n, v in out.items() if n not in HUB and v[0] in ("spot", "spots", "rects", "paths")}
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
            got = [len(v[k])] if kind in LISTS else v[k] if isinstance(v[k], list) else [v[k]]
            if any(not lo <= x <= hi for x in got):
                bad.append(f"{where}.{k}: {v[k] if kind == 'int' else str(got[0]) + '개'}. {lo}~{hi} 로 하세요. {why}")
    return len(bad) == start


def check(d: dict) -> list[str]:
    bad: list[str] = []
    if not look(d, TOP, "설계", bad):
        return bad
    look(d["map"], MAP, "map", bad)
    if "lobby" in d:
        look(d["lobby"], LOBBY, "lobby", bad)
    elif len(d["modes"]) > 1:
        bad.append("설계.lobby: 방식이 둘 이상이면 고르는 곳이 있어야 합니다")
    for i, m in enumerate(d["modes"]):
        where = f"modes[{m.get('id', i)}]"
        if look(m, MODE, where, bad):
            if (m["fall"] in COUNTED) != ("lives" in m):
                bad.append(f"{where}.lives: {' 와 '.join(COUNTED)} 일 때만, 그리고 그때는 꼭 적습니다")
            if m["fall"] == "free" and m["clock"] == 0:
                bad.append(f"{where}: 죽어도 되고 시계도 없으면 질 수가 없습니다. clock 을 두거나 fall 을 바꾸세요")
            bad += [f"{where}.{k}: 로비가 {'있으니 적어야' if 'lobby' in d else '없으니 빼야'} 합니다" for k in ("at", "pad") if (k in m) != ("lobby" in d)]
    look(d["pads"], PADS, "pads", bad)
    look(d["goal"], GOAL, "goal", bad)
    look(d.get("bend", {}), BEND, "bend", bad)
    if "store" in d:
        look(d["store"], STORE, "store", bad)
    if look(d["text"], TEXT, "text", bad):
        falls = {m.get("fall") for m in d["modes"]}
        want = [k for k, fs in NEEDED.items() if falls & set(fs)] + ["timeout"] * any(m.get("clock") for m in d["modes"]) + ["reward"] * any("reward" in m for m in d["rooms"])
        bad += [f"text.{k}: 빠졌습니다. {TEXT[k][2]}" for k in want if k not in d["text"]]
        miss = [why for c, why in COLORS.items() if c not in d["text"]["objectives"]]
        if miss:
            bad.append(f"text.objectives: 색이 빠졌습니다. {', '.join(miss)}에 넣으세요. 줄마다 맨 앞에 적습니다")
    look(d["sounds"], {**{k: ("text", 1, v) for k, v in SOUNDS.items()}, "count": COUNT}, "sounds", bad)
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
            look(m["units"], {r: ("units" if role in MANY else "text", r not in KINDS[m["kind"]].SPARE_ROLES, why) for r, (role, why) in KINDS[m["kind"]].ROLES.items()}, where + ".units", bad)
            if look(m["text"], {k: ("text", k != "story", f"{n}자까지" + (". 방에 들어설 때 stage 앞에 나오는 이야기" if k == "story" else "")) for k, n in ROOM_TEXT.items()}, where + ".text", bad):
                bad += [f"{where}.text.{k}: {shown(m['text'][k])}자입니다. {n}자까지로 줄이세요" for k, n in ROOM_TEXT.items() if shown(m["text"].get(k, "")) > n]
            together = m["kind"] == "siege" and not m.get("queue")
            if together and len(m["booths"]) != 1:
                bad.append(f"{where}.booths: 모두 한 통로를 함께 건너는 방이라 하나만 적습니다. 한 칸에 한 명씩 하려면 queue 를 true 로 하세요")
            if "booths" in m and m["kind"] != "raid" and not together and len(m["booths"]) != len(m["doors"]):
                bad.append(f"{where}: doors {len(m['doors'])}개와 booths {len(m['booths'])}개의 수가 다릅니다")
            if i and not ("entry" in m and "gate" in m):
                bad.append(f"{where}: entry 와 gate 가 있어야 합니다. 앞 방을 먼저 깬 사람이 기다리는 곳입니다")
            if "reward" in m and look(m["reward"], REWARD, where + ".reward", bad):
                gift = m["reward"]
                if not KINDS[m["kind"]].booth and gift["when"] != "pass":
                    bad.append(f"{where}.reward.when: 모두가 함께 푸는 방이라 pass 만 됩니다")
                if not (gift.get("lives", 0) > 0 or gift.get("clock", 0) > 0):
                    bad.append(f"{where}.reward: lives 나 clock 을 적으세요")
    if not 1 <= len(d["rooms"]) <= 12:
        bad.append(f"rooms: 방이 {len(d['rooms'])}개입니다. 1~12개로 하세요")
    return bad


def table() -> str:
    """설계 칸을 마크다운 표로."""
    out = []

    def rows(title, fields):
        out.extend([f"**{title}**", "", "| 칸 | 꼴 | 필요 | 값 | 뜻 |", "|---|---|---|---|---|"])
        for k, r in fields.items():
            span = f"{r[3]}~{r[4]}" + ("개" if r[0] in LISTS else "") if len(r) > 3 and r[3] is not None else "-"
            out.append(f"| `{k}` | {TYPES[r[0]][1]} | {'꼭' if r[1] else '빼도 됨'} | {span} | {r[2]} |")
        out.append("")
    rows("맨 바깥", TOP)
    rows("`map`", MAP)
    rows("`modes` 의 한 줄", MODE)
    rows("`pads`. 쓰임마다 다른 건물이라야 이름이 갈린다", PADS)
    rows("`lobby`", LOBBY)
    rows("`goal`", GOAL)
    rows("`store`", STORE)
    rows("방 하나 (`rooms` 의 한 줄). 좌표는 방의 왼쪽 위가 (0, 0) 이다", ROOM)
    rows("`reward`", REWARD)
    rows("`arena`. 좌표는 시험장의 왼쪽 위가 (0, 0) 이다", ARENA)
    for k, K in KINDS.items():
        outer, inner = own(k)
        rows(f"`{k}` 방에 더 적는 칸", outer)
        if inner:
            rows(f"`{k}` 의 `arena` 에 더 적는 칸", inner)
        out.extend([f"역할: " + ("없음" if not K.ROLES else ", ".join(f"`{r}` {why}" for r, (_, why) in K.ROLES.items())), ""])
    rows("`text`", TEXT)
    rows("`sounds`", {**{k: ("text", 1, v) for k, v in SOUNDS.items()}, "count": COUNT})
    rows("`bend`. 사용자가 한 말을 그대로 적는다. 말하지 않았으면 쓰지 않는다", BEND)
    return "\n".join(out)
