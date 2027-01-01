"""설계 파일의 꼴. 칸마다 꼴, 꼭 필요한지, 뜻을 적어 두고 틀린 칸을 한 번에 모두 알려 준다. NOTES.md 의 표는 여기서 뽑는다(recipe.py --fields)."""
from __future__ import annotations

import json

num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
word = lambda v: isinstance(v, str) and v.strip() != ""
spot = lambda v: isinstance(v, list) and len(v) == 2 and all(map(num, v))
box = lambda v: isinstance(v, list) and len(v) == 4 and all(map(num, v)) and v[2] > 0 and v[3] > 0


def shape(v) -> bool:
    if not isinstance(v, list) or not v:
        return False
    if v[0] == "-":
        return len(v) == 2 and shape(v[1]) and v[1][0] != "-"
    return all(map(num, v[1:])) and (len(v) == 5 if v[0] in ("b", "o") else v[0] == "r" and len(v) >= 6 and len(v) % 2 == 0)


def side(v) -> bool:
    """proof 의 한쪽: 수, [유닛, 능력치], {"shown": 유닛}(보여 준 수), {"remain": 유닛}(만든 수에서 죽인 수를 뺀 것)."""
    return num(v) or isinstance(v, list) and len(v) == 2 and all(map(word, v)) or isinstance(v, dict) and len(v) == 1 and set(v) <= {"shown", "remain"} and word(*v.values())


TYPES = {
    "text": (word, "글"), "texts": (lambda v: isinstance(v, list) and v and all(map(word, v)), "글 목록"),
    "words": (lambda v: isinstance(v, str), "글(비워도 됨)"),
    "int": (whole, "정수"), "num": (lambda v: num(v) and v >= 0, "0 이상의 수"), "ints": (lambda v: isinstance(v, list) and v and all(map(whole, v)), "정수 목록"),
    "both": (lambda v: whole(v) and v > 0 or isinstance(v, list) and len(v) == 2 and all(whole(x) and x > 0 for x in v), "정수, 또는 [혼자일 때, 모두일 때]"),
    "yes": (lambda v: isinstance(v, bool), "true/false"),
    "spot": (spot, "[x, y] 타일"), "box": (box, "[x, y, 너비, 높이] 타일"), "size": (lambda v: spot(v) and all(map(whole, v)), "[너비, 높이] 타일"),
    "spots": (lambda v: isinstance(v, list) and v and all(spot(p) and all(map(whole, p)) for p in v), "[x, y] 목록(정수)"),
    "shapes": (lambda v: isinstance(v, list) and v and all(map(shape, v)), "도형 목록"),
    "boxes": (lambda v: isinstance(v, dict) and all(map(box, v.values())), "이름 → [x, y, 너비, 높이]"),
    "names": (lambda v: isinstance(v, dict) and all(map(word, v.values())), "이름 → 글"),
    "odds": (lambda v: isinstance(v, dict) and set(v) <= set("1234") and all(num(x) and 0 <= x <= 1 for x in v.values()), "문제 어려움(1~4) → 0~1"),
    "draw": (lambda v: word(v) or isinstance(v, list) and v and all(map(word, v)), "묶음 이름이나 이름 목록"),
    "acts": (lambda v: isinstance(v, list) and all(isinstance(a, dict) and num(a.get("at")) for a in v), "할 일 목록"),
    "proof": (lambda v: isinstance(v, dict) and set(v) == {"left", "op", "right", "then"} and side(v["left"]) and side(v["right"]) and v["op"] in ("=", "<", ">") and word(v["then"]),
              '{"left", "op", "right", "then"}'),
    "edge": (lambda v: num(v) and v >= 0 or isinstance(v, list) and len(v) == 4 and all(num(x) and x >= 0 for x in v), "0 이상의 수나 [왼, 위, 오른, 아래]"),
    "need": (lambda v: whole(v) and v > 0 or v in ("half", "most", "all"), "사람 수, half, most, all"),
}
STATS = {"hp": "체력", "shields": "방패", "armor": "방어력", "minerals": "미네랄", "gas": "가스", "build_time": "생산 시간(프레임)"}

# (꼴, 필요한지, 뜻) 이 잎이고, ("obj"|"list"|"dict", 필요한지, 뜻, 안의 칸들) 이 가지다.
MARK = {"glyph": ("text", 0, "O X 1~8 A~H 가운데 하나. 칸에 맞춰 바닥에 크게 그린다"), "draw": ("texts", 0, "손수 그린 그림. # 이 칠할 점. glyph 대신"),
        "terrain": ("text", 1, "글자를 그릴 바닥. 땅의 바닥과 색이 뚜렷이 달라야 한다")}
ACT = {
    "at": "땅에 갈 수 있게 된 때부터 몇 초 뒤", "make": "유닛을 만든다 {unit, n, in}", "order": "만든 유닛을 보낸다 {unit, from, to, how: move|patrol|attack}",
    "move": "만든 유닛을 순식간에 옮긴다 {unit, from, to}", "remove": "만든 유닛을 치운다 {unit, in(없으면 어디서나), n(없으면 모두)}",
    "kill": "만든 유닛을 죽인다 {unit, in, n}", "sound": "설치본의 소리 경로(sound\\\\...)", "say": "글을 띄운다",
    "boom": "그 자리의 사람을 떨어뜨린다 {in, burst(터지는 유닛, 빼도 됨), n}", "gift": "그 자리에 선 사람에게 준다 {in, points, lives, text}"}
QUESTION = {
    "id": ("text", 1, "문제마다 다른 짧은 이름. 맵에는 안 나온다"), "pool": ("text", 1, "어느 묶음에서 뽑히나. course 의 draw 가 이 이름을 부른다"),
    "board": ("text", 1, "어느 무대에서 푸나"), "level": ("int", 1, "어려움 1(거의 다 안다) 2(보통) 3(헷갈린다) 4(거의 모른다)"),
    "ask": ("text", 1, "문제 글"), "picks": ("names", 0, "땅 이름 → 보기 글. 땅에 뜻이 정해져 있으면(O/X) 뺀다"),
    "answer": ("text", 1, '맞는 땅의 이름. "?" 면 그때그때 랜덤으로 정한다(찍기)'), "why": ("text", 1, "답과 함께 보여 줄 풀이"),
    "source": ("text", 1, "어떤 자료로 답을 확인했나. 자료 이름과 거기서 본 내용. 확인하지 않은 문제가 하나라도 있으면 맵을 안 만든다. 맵에는 안 나온다"),
    "proof": ("proof", 0, "코드가 설치본이나 show 를 보고 답을 다시 확인한다"), "as_of": ("text", 0, "때를 타는 낱말이 있을 때 언제 기준인지. ask 에도 그 때가 적혀 있어야 한다"),
    "show": ("acts", 0, "문제와 함께 보여 줄 것. 할 일 목록"), "seconds": ("num", 0, "푸는 시간을 직접 정한다. 안 적으면 글 길이, think, 걷는 거리로 잰다"),
    "points": ("int", 0, "이 문제만 다른 점수")}
STEP = {
    "draw": ("draw", 0, '문제 하나를 뽑을 묶음. 여럿이면 합쳐서 뽑는다. "vote" 는 투표로 정한 묶음'), "ask": ("text", 0, "정해진 문제 하나의 id. 늘 같은 문제가 나온다"),
    "vote": ("names", 0, "땅 이름 → 묶음. 가장 많이 선 땅의 묶음이 뒤의 draw: vote 가 된다"), "break": ("yes", 0, "문제가 아니라 쉬거나 피하는 시간"),
    "board": ("text", 0, "vote 와 break 의 무대"), "text": ("text", 0, "vote 와 break 의 글"), "seconds": ("num", 0, "vote 와 break 의 길이"),
    "show": ("acts", 0, "break 에서 할 일 목록. boom 과 gift 도 된다"), "title": ("text", 0, "문제가 나오기 전에 띄울 글. 안 적으면 text.ready"),
    "worth": ("int", 0, "점수를 몇 배로 할지 2~5"), "safe": ("yes", 0, "틀려도 잃지 않는다"), "revive": ("int", 0, "떨어진 사람도 풀고, 맞히면 이 목숨으로 돌아온다")}
SPEC = {
    "title": ("text", 1, "맵 이름"), "description": ("text", 1, "대기실에서 보이는 설명"), "concept": ("text", 1, "컨셉 한 문장. 맵에는 안 나온다"),
    "choices": ("texts", 1, "플레이어가 계속 하는 고민 2~3개. 맵에는 안 나온다"), "players": ("int", 0, "사람 수. 안 적으면 7(8번 자리는 컴퓨터가 쓴다). 적게 하려면 asked.players 에 까닭을 적는다"),
    "difficulty": ("text", 1, "쉬움, 보통, 어려움, 아주 어려움. tuned_for 명이 했을 때의 결과가 이것과 맞는지 본다"),
    "tuned_for": ("int", 1, "몇 명이 하는 것으로 난이도를 맞추나. 사람이 이보다 적어도 봐주지 않고, 많아도 더 어렵게 하지 않는다"),
    "asked": ("names", 0, "풀 검사 → 까닭(사용자가 한 말). similar 닮음, odds 난이도와 이길 확률, repeat 묶음이 작음, isom 자연스러운 지형(brush), players 7명보다 적게"),
    "map": ("obj", 1, "맵", {
        "size": ("size", 1, "64 96 128 192 256 가운데"), "tileset": ("int", 1, "0~7. recipe.py --tilesets"), "seed": ("int", 1, "바닥 무늬와 장식만 바꾼다"),
        "base": ("text", 1, "맨 처음 온통 까는 지형. 대개 못 걷는 것. 없음 은 검은 칸"),
        "paint": ("list", 1, "차례로 칠한다. brush 를 먼저 다 칠하고 tile, wall 을 얹는다", {
            "how": ("text", 1, "tile 네모 타일 그대로(기본), wall 건물 벽(못 걷는다), brush 자연스러운 경계(ISOM, asked.isom 이 있을 때만)"), "terrain": ("text", 0, "지형 이름이나 없음. wall 은 안 적는다"),
            "shape": ("shapes", 1, '["b",x,y,w,h] 네모, ["o",x,y,rx,ry] 타원, ["r",반폭,x1,y1,x2,y2..] 길, ["-",도형] 파내기'),
            "board": ("text", 0, "적으면 그 무대의 좌표로, 무대가 놓인 자리마다 칠한다")}),
        "decor": ("num", 1, "장식을 얼마나 흩을지 0(없음)~1. 걷기를 막는 것은 안 놓는다"),
        "props": ("list", 0, "미리 놓는 구경거리(무적, 중립)", {"unit": ("text", 1, "유닛"), "at": ("spot", 1, "가운데"), "board": ("text", 0, "그 무대의 좌표로 자리마다 놓는다")})}),
    "boards": ("dict", 1, "문제를 푸는 무대. 이름 → 무대", {
        "at": ("spots", 1, "무대의 왼쪽 위. 하나면 다 같이 쓰고, 사람 수만큼 적으면 저마다 따로 쓴다(남이 고른 답이 안 보인다)"),
        "start": ("spot", 1, "문제마다 모이는 곳과 되살아나는 곳. 무대 좌표"),
        "view": ("spot", 0, "화면을 맞출 곳. 안 적으면 start. 보여 주는 자리와 start 가 한 화면에 들어오게 잡는다"),
        "lands": ("list", 1, "답이 되는 땅 2~8개", {
            "id": ("text", 1, "answer 와 picks 가 부르는 이름"), "name": ("text", 1, "화면에 나오는 이름"), "box": ("box", 1, "무대 좌표"),
            "edge": ("edge", 0, "둘레 테두리의 두께(타일). 한쪽만 다르면 [왼, 위, 오른, 아래]. 테두리 위에 서 있어도 이 땅을 고른 것으로 친다. 테두리를 둘렀으면 꼭"),
            "inner": ("box", 0, "rules.bet 이 있을 때 거는 자리"), "mark": ("obj", 0, "바닥에 그리는 글자", MARK),
            "sign": ("obj", 0, "이름표 노릇을 하는 유닛", {"unit": ("text", 1, "유닛. 이름은 names 에 적는다"), "at": ("spot", 1, "무대 좌표")})}),
        "places": ("boxes", 1, "show 와 break 가 쓰는 자리. 없으면 {}")}),
    "runner": ("text", 1, "플레이어가 움직이는 유닛"),
    "start": ("obj", 1, "시작", {"board": ("text", 1, "처음 서는 무대"), "seconds": ("num", 1, "첫 문제까지. 안내를 읽을 시간")}),
    "stands": ("box", 0, "떨어진 사람이 가서 구경하는 자리. 맵 좌표. 안 적으면 유닛 없이 구경한다"),
    "rules": ("obj", 1, "규칙", {
        "win": ("obj", 1, "이기는 법", {
            "by": ("text", 1, "alive 끝까지 남은 사람, score 점수 1등, team 팀 점수 1등, clear 다 함께 정한 수만큼 넘기기"),
            "last_one": ("yes", 0, "alive: 여럿이 하다 한 명만 남으면 바로 끝낸다. 꼭 적는다"),
            "wipe": ("text", 0, "남은 사람이 한꺼번에 다 떨어질 때(여럿일 때만). lose 모두 진다, undo 그 문제를 없던 일로. lives 가 있으면 꼭"),
            "reach": ("int", 0, "score, team: 이 점수에 먼저 닿으면 바로 끝난다"), "alone": ("int", 0, "score, team: 상대가 없을 때 이 점수를 넘겨야 이긴다. rival 이 없으면 꼭"),
            "overtime": ("obj", 0, "동점이면 더 푼다", {"draw": ("draw", 1, "뽑을 묶음"), "max": ("int", 1, "많아야 몇 문제 1~5")}),
            "need": ("need", 0, "clear: 몇 명이 맞혀야 넘어가나. 꼭"), "goal": ("int", 0, "clear: 몇 문제를 넘겨야 이기나. 꼭"),
            "misses": ("int", 0, "clear: 몇 번까지 놓쳐도 되나. 꼭")}),
        "lives": ("both", 0, "목숨. 안 적으면 틀려도 안 떨어진다. 정수 하나로 적으면 몇 명이 하든 같다. 한 번에 탈락이면 1. [혼자, 모두] 꼴은 사용자가 사람 수에 맞춘 보정을 바란다고 말했을 때만 쓴다"),
        "points": ("obj", 0, "점수. score 와 team 이면 꼭", {"right": ("int", 1, "맞히면"), "wrong": ("int", 1, "틀리면 깎을 점수. 안 깎으면 0")}),
        "teams": ("list", 0, "team 이면 꼭. 2~4팀", {"name": ("text", 1, "팀 이름"), "people": ("ints", 1, "사람 번호")}),
        "team_count": ("text", 0, "team 이면 꼭. each 맞힌 사람마다, any 한 명이라도, most 절반 넘게, all 모두 맞혀야"),
        "same": ("int", 1, "같은 땅이 답인 문제가 잇달아 몇 번까지 나오나. 0 이면 안 막는다. 뽑을 문제가 모자라면 더 이어질 수 있다"),
        "gather": ("text", 1, "each 문제마다 가운데로 모은다, stay 서 있던 데서 이어서 한다"),
        "fall": ("text", 1, "kill 틀리면 쓰러진다, stay 그대로 서 있다"),
        "early": ("obj", 0, "일찍 정하면 덤", {"left": ("num", 1, "끝나기 몇 초 전에 이미 그 땅에 서 있어야 하나"), "points": ("int", 1, "덤 점수")}),
        "streak": ("obj", 0, "잇달아 맞히면 덤", {"every": ("int", 1, "몇 번 잇달아"), "points": ("int", 0, "덤 점수"), "lives": ("int", 0, "덤 목숨")}),
        "bet": ("obj", 0, "땅 안쪽 자리(inner)에 서면 더 크게 건다", {"right": ("int", 0, "맞히면 더 받는 점수"), "wrong": ("int", 0, "틀리면 더 잃는 점수"), "lives": ("int", 0, "틀리면 더 잃는 목숨"), "gain": ("int", 0, "맞히면 얻는 목숨")}),
        "rival": ("obj", 0, "함께 겨루는 컴퓨터. score, team 에서만", {
            "unit": ("text", 1, "유닛. 다른 데 안 쓰는 것"), "when": ("text", 1, "alone 상대가 없을 때만, always 늘"),
            "odds": ("odds", 1, "문제 어려움마다 맞힐 확률"), "early": ("num", 1, "끝나기 몇 초 전에 답으로 떠나나")})}),
    "pace": ("obj", 1, "빠르기", {
        "read": ("num", 1, "1초에 읽는 글자 수 4~10. 어린이나 느긋한 판이면 작게"), "think": ("odds2", 1, "문제 어려움(1~4)마다 생각할 시간(초)"),
        "ready": ("num", 1, "다음 문제를 알리고 기다리는 시간 1~8초"), "after": ("num", 1, "풀이를 다 읽고 나서 더 쉬는 시간 0~8초")}),
    "hud": ("obj", 1, "화면 오른쪽 위와 점수판에 무엇을 보이나", {
        "ore": ("text", 1, "미네랄 자리: lives right streak left(남은 문제) none"), "gas": ("text", 1, "가스 자리: 위와 같다"),
        "board": ("text", 1, "점수판: points(점수. alive 와 clear 에서는 맞힌 수나 넘긴 수), ore, gas")}),
    "course": ("list", 1, "차례. 한 줄이 문제 하나나 투표, 쉬는 시간", STEP),
    "questions": ("list", 1, "문제 은행", QUESTION),
    "look": ("obj", 1, "화면 연출", {"burst": ("text", 0, "답을 밝힐 때 틀린 땅에서 터지는 유닛"), "burst_n": ("int", 0, "몇 마리")}),
    "sounds": ("names", 1, "언제 → 소리 경로. ready ask tick right wrong out back win lose. 필요한 것만"),
    "names": ("names", 1, "유닛 → 화면에 보이는 이름"), "stats": ("dict", 0, "유닛 → 바꿀 능력치. proof 는 원래 값으로 잰다", {k: ("int", 0, v) for k, v in STATS.items()}),
    "grades": ("list", 1, "끝날 때 맞힌 수에 따라 보여 줄 말. 없으면 []", {"right": ("int", 1, "이만큼 넘게 맞혔으면"), "text": ("text", 1, "보여 줄 글")}),
    "text": ("names", 1, "글. 아래 표"),
}
TYPES["odds2"] = (lambda v: isinstance(v, dict) and set(v) <= set("1234") and v and all(num(x) and x >= 0 for x in v.values()), "문제 어려움(1~4) → 초")


def has(d, *path):
    for p in path:
        if not isinstance(d, dict) or d.get(p) in (None, False, [], {}):
            return False
        d = d[p]
    return True


def steps(d, key):
    return any(s.get(key) for s in d.get("course", []) if isinstance(s, dict))


R = lambda *p: lambda d: has(d, "rules", *p)
by = lambda *k: lambda d: d["rules"]["win"].get("by") in k
# 글 칸 → (언제 필요한가, 뜻, 쓸 수 있는 자리표)
TEXTS = {
    "intro": (None, "시작하자마자. 무엇을 하는 맵인지, 어디로 걸어가는지, 어떻게 이기는지", "total"),
    "objectives": (None, "목표창. 노랑 제목, 초록 이기는 법, 빨강 지는 법", "total"),
    "ready": (None, "문제가 나오기 직전", "number total worth"),
    "question": (None, "문제 화면. 빈 줄로 자리를 잡는다. 11줄까지", "ask picks"),
    "pick": (lambda d: any(q.get("picks") for q in d["questions"]), "보기 한 줄", "land text"),
    "reveal": (None, "답과 풀이", "answer why"),
    "right": (None, "맞힌 사람에게", "points"), "wrong": (None, "틀렸지만 떨어지지 않은 사람에게", "points"),
    "safe": (lambda d: steps(d, "safe") or steps(d, "revive"), "틀려도 잃지 않는 문제에서 틀린 사람에게", ""),
    "out": (R("lives"), "목숨이 다 떨어진 사람에게", ""), "undo": (lambda d: d["rules"]["win"].get("wipe") == "undo", "모두 틀려서 없던 일이 될 때", ""),
    "hit": (lambda d: any("boom" in a for x in d["course"] + d["questions"] for a in x.get("show", [])), "boom 에 맞은 사람에게", ""),
    "back": (lambda d: steps(d, "revive"), "되살아난 사람에게", ""), "early": (R("early"), "일찍 정해 덤을 받을 때", "points"),
    "streak": (R("streak"), "잇달아 맞혀 덤을 받을 때", "every points lives"),
    "bet_right": (R("bet"), "걸고 맞혔을 때", "points lives"), "bet_wrong": (R("bet"), "걸고 틀렸을 때", "points lives"),
    "voted": (lambda d: steps(d, "vote"), "투표 결과. 땅마다 한 번씩", "land pick"),
    "pass": (by("clear"), "다 함께 넘겼을 때", "goal misses"), "fail": (by("clear"), "다 함께 놓쳤을 때", "goal misses"),
    "overtime": (R("win", "overtime"), "동점이라 더 풀 때", ""), "win": (None, "이겼을 때", ""), "lose": (None, "졌을 때", ""),
    "board": (None, "점수판 제목. 짧게", ""), "people": (None, "세력 이름: 사람", ""), "computer": (None, "세력 이름: 컴퓨터", ""),
    "briefing": (None, "시작 전에 나오는 글. 줄바꿈마다 한 번씩 끊어 보여 준다", "total"),
}
ACT_FIELDS = {"make": {"unit", "n", "in"}, "order": {"unit", "from", "to", "how"}, "move": {"unit", "from", "to"}, "remove": {"unit", "in", "n"}, "kill": {"unit", "in", "n"},
              "boom": {"in", "burst", "n"}, "gift": {"in", "points", "lives", "text"}}
ACT_OPTIONAL = {"in", "n", "burst", "points", "lives", "how"}


def look(v, spec: dict, where: str, bad: list) -> None:
    if not isinstance(v, dict):
        bad.append(f"{where or '설계'}: 이름 → 값 꼴로 적으세요")
        return
    dot = where + "." if where else ""
    bad += [f"{dot}{k}: 모르는 칸입니다. 쓸 수 있는 것: {', '.join(spec)}" for k in v if k not in spec]
    for k, row in spec.items():
        kind, need, why = row[:3]
        if k not in v:
            if need:
                bad.append(f"{dot}{k}: 빠졌습니다. {why}")
            continue
        x, here = v[k], dot + k
        if kind == "obj":
            look(x, row[3], here, bad)
        elif kind == "list":
            if not isinstance(x, list):
                bad.append(f"{here}: 목록으로 적으세요")
                continue
            for i, one in enumerate(x):
                look(one, row[3], f"{here}[{one.get('id', i) if isinstance(one, dict) else i}]", bad)
        elif kind == "dict":
            if not isinstance(x, dict):
                bad.append(f"{here}: 이름 → 값 꼴로 적으세요")
                continue
            for name, one in x.items():
                look(one, row[3], f"{here}.{name}", bad)
        elif not TYPES[kind][0](x):
            bad.append(f"{here}: {json.dumps(x, ensure_ascii=False)[:60]} 은 꼴이 틀렸습니다. {TYPES[kind][1]} 로 적으세요")


def look_acts(acts, where: str, bad: list) -> None:
    for i, a in enumerate(acts):
        kinds = [k for k in a if k != "at"]
        if len(kinds) != 1 or kinds[0] not in ACT:
            bad.append(f"{where}[{i}]: at 과 할 일 하나를 적으세요. 할 일: {', '.join(k for k in ACT if k != 'at')}")
            continue
        k, v = kinds[0], a[kinds[0]]
        if k in ("sound", "say"):
            if not word(v):
                bad.append(f"{where}[{i}].{k}: 글로 적으세요")
        elif not isinstance(v, dict) or set(v) - ACT_FIELDS[k] or ACT_FIELDS[k] - ACT_OPTIONAL - set(v) or k in ("make", "kill", "boom", "gift") and "in" not in v or k == "make" and "n" not in v:
            bad.append(f"{where}[{i}].{k}: {ACT[k]}")


def check(d) -> list[str]:
    bad: list[str] = []
    look(d, SPEC, "", bad)
    if bad:
        return bad
    for where, rows in (("questions", d["questions"]), ("course", d["course"])):
        for i, x in enumerate(rows):
            look_acts(x.get("show", []), f"{where}[{x.get('id', i)}].show", bad)
    if bad:
        return bad
    for k, (when, why, _) in TEXTS.items():
        if k not in d["text"] and (when is None or when(d)):
            bad.append(f"text.{k}: 빠졌습니다. {why}")
    bad += [f"text.{k}: 모르는 칸입니다" for k in d["text"] if k not in TEXTS]
    bad += [f"sounds.{k}: 모르는 칸입니다. ready ask tick right wrong out back win lose 가운데 적으세요" for k in d["sounds"] if k not in "ready ask tick right wrong out back win lose".split()]
    return bad


def table() -> str:
    """설계 칸을 마크다운 표로."""
    out = []

    def rows(title, spec):
        out.extend([f"**{title}**", "", "| 칸 | 꼴 | 꼭 | 뜻 |", "| --- | --- | --- | --- |"])
        later = []
        for k, r in spec.items():
            kind = {"obj": "묶음(아래)", "list": "목록(아래)", "dict": "이름 → 묶음(아래)"}.get(r[0]) or TYPES[r[0]][1]
            out.append(f"| `{k}` | {kind.replace('|', '/')} | {'꼭' if r[1] else '-'} | {r[2].replace('|', '/')} |")
            if len(r) > 3:
                later.append((f"`{title.strip('`') + '.' if title != '맨 바깥' else ''}{k}`", r[3]))
        out.append("")
        for t, s in later:
            rows(t, s)
    rows("맨 바깥", SPEC)
    out += ["**`show` 의 할 일.** `{\"at\": 초, 할 일: 값}` 하나씩", "", "| 할 일 | 뜻 |", "| --- | --- |"] + [f"| `{k}` | {v.replace('|', '/')} |" for k, v in ACT.items()]
    out += ["", "**`text`**", "", "| 칸 | 언제 | 자리표 |", "| --- | --- | --- |"]
    out += [f"| `{k}` | {why}{'' if when is None else ' (그 규칙을 쓸 때만)'} | {' '.join('`{' + x + '}`' for x in keys.split())} |" for k, (when, why, keys) in TEXTS.items()]
    return "\n".join(out)
