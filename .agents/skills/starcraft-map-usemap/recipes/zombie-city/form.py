"""설계 파일의 칸을 한 표에 적고, 그 표로 읽고 검사하고 안내한다. 모르는 칸, 두 번 적은 칸, 틀린 꼴은 어느 칸인지 짚어 거절한다."""
from __future__ import annotations

import json
import re


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _xy(v):
    return isinstance(v, list) and len(v) == 2 and all(map(_num, v))


def _shape(v):
    if not isinstance(v, list) or not v or not all(map(_num, v[1:])):
        return False
    return v[0] in ("b", "o", "i") and len(v) == 5 or v[0] == "r" and len(v) >= 6 and len(v) % 2 == 0


def _pair(v):
    return isinstance(v, list) and len(v) == 2 and all(_int(x) and 0 <= x <= 200 for x in v)


TYPES = {
    "정수": (_int, "정수"),
    "수": (_num, "수"),
    "글": (lambda v: isinstance(v, str) and bool(v.strip()), "비지 않은 글"),
    "글들": (lambda v: isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v), "글 목록"),
    "자리": (_xy, "[x, y] 타일"),
    "자리들": (lambda v: isinstance(v, list) and all(map(_xy, v)), "[x, y] 목록"),
    "인원수": (_pair, "[바탕 수, 사람 하나마다 더하는 수]"),
    "표": (lambda v: isinstance(v, dict), "이름 → 값"),
    "표들": (lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v), "표 목록"),
    "도형표": (lambda v: isinstance(v, dict) and v and all(map(_shape, v.values())), "이름 → 도형"),
    "도형들": (lambda v: isinstance(v, list) and all(map(_shape, v)), "도형 목록"),
    "벽들": (lambda v: isinstance(v, list) and v and all(isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and (x[1] is None or _shape(x[1])) for x in v),
            "[지형, 도형 또는 null] 목록"),
    "무늬들": (lambda v: isinstance(v, list) and all(isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and _num(x[1]) for x in v), "[지형, 문턱] 목록"),
    "칠들": (lambda v: isinstance(v, list) and all(isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and _shape(x[1]) for x in v), "[지형, 도형] 목록"),
    "수표": (lambda v: isinstance(v, dict) and all(_int(x) and x > 0 for x in v.values()), "이름 → 1 이상의 정수"),
    "글표": (lambda v: isinstance(v, dict) and all(isinstance(x, str) and x.strip() for x in v.values()), "이름 → 글"),
    "선": (lambda v: isinstance(v, list) and len(v) == 2 and all(map(_xy, v)), "[[x, y], [x, y]] 양 끝"),
    "잠든것": (lambda v: isinstance(v, list) and all(isinstance(x, list) and len(x) == 3 and isinstance(x[0], str) and _pair(x[1]) and _xy(x[2]) for x in v),
             "[적 이름, [바탕, 사람마다], [x, y]] 목록"),
    "사람들": (lambda v: isinstance(v, list) and all(isinstance(x, list) and len(x) == 3 and all(map(_num, x)) and _int(x[2]) for x in v), "[x, y, 몇 명] 목록"),
    "떼": (lambda v: isinstance(v, list) and all(map(_wave, v)), "[몇 초, 적 이름, [바탕, 사람마다], 나오는 곳] 목록"),
    "예아니오": (lambda v: isinstance(v, bool), "true/false"),
}


def _wave(x):
    return isinstance(x, list) and len(x) in (4, 5) and _num(x[0]) and x[0] >= 0 and isinstance(x[1], str) and _pair(x[2]) and all(isinstance(s, str) for s in x[3:])


# 칸 → (꼴, 꼭 있어야 하나, 쓸 수 있는 값, 뜻)
TOP = {
    "title": ("글", 1, "", "맵 이름"),
    "description": ("글", 1, "", "대기실에서 보이는 짧은 설명"),
    "concept": ("글", 1, "", "컨셉 한 문장. 맵에는 안 나온다"),
    "dilemmas": ("글들", 1, "2개 이상", "플레이어가 계속 하는 고민. 맵에는 안 나온다"),
    "players": ("정수", 1, "1~5", "사람 자리 수. 6번은 도시 물건, 7번은 아군 부대, 8번은 좀비가 쓴다"),
    "map.tileset": ("정수", 1, "0 1 3 4 5 6 7", "타일셋. --tilesets 로 바닥과 벽을 본다"),
    "map.size": ("자리", 1, "64 96 128 192 256", "맵 크기 [너비, 높이]"),
    "map.floor": ("글", 1, "--tilesets", "도시 바닥"),
    "map.seed": ("정수", 1, "", "무늬, 장식, 폐건물 자리를 정하는 씨앗. 구도는 안 바뀐다"),
    "land.rooms": ("도형표", 1, "4곳 이상", "광장과 방. 도형은 --shapes"),
    "land.streets": ("도형들", 1, "", "방을 잇는 거리. 반폭 3.5 넘게"),
    "land.walls": ("벽들", 1, "--tilesets", "걷지 못하는 곳에 세울 벽. 앞에서부터 도형 안이면 그 벽, null 이면 나머지 모두"),
    "land.marks": ("무늬들", 0, "문턱 -0.6~0.8", "바닥에 흩는 무늬. 문턱이 낮을수록 넓다"),
    "land.paint": ("칠들", 0, "", "정한 자리에 까는 바닥(광장, 주차장 같은 곳)"),
    "land.decor": ("수", 0, "0~0.15", "장식의 비율. 안 적으면 0.06"),
    "land.ruins": ("표", 0, "", "폐건물. {units: [건물], count: 길가에 몇 채, roofs: 지붕 위에 몇 채(빼도 됨)}. 주인은 중립이고 부서지지 않는다"),
    "camp": ("표", 1, "", "출발점. start 사람들이 나오는 곳, army 부대가 서는 곳"),
    "camp.start": ("자리", 1, "", "사람들이 나오는 곳"),
    "camp.army": ("자리", 1, "", "대장과 부대가 서는 곳. 둘레 5타일이 비어야 한다"),
    "units": ("글표", 1, "--units", "역할 → 유닛. hero soldier commander risen vehicle barrel civilian find kit wall"),
    "army": ("수표", 1, "", "출발할 때 부대. 유닛 → 몇 기. soldier 가 4기 이상 들어야 한다"),
    "foes": ("글표", 1, "3종 이상", "적 이름 → 유닛. 이름은 떼를 적을 때 쓴다"),
    "small": ("글들", 1, "foes 의 이름", "차에 밟히고 '휩쓸기' 기술에 죽는 작은 적"),
    "stats": ("표", 1, "", "유닛 → {hp, armor, damage}. 맵에 나와 싸우는 유닛은 모두 적는다"),
    "names": ("글표", 1, "", "유닛 → 게임에 나올 이름. 맵에 나오는 유닛은 모두 적는다"),
    "infection.seconds": ("정수", 1, "25~120", "좀비가 된 사람이 버티는 시간(시계 초)"),
    "infection.bites": ("정수", 1, "2~6", "아군 병사를 몇 명 물어야 사람으로 돌아오나"),
    "infection.returns": ("정수", 1, "1~4", "한 판에 물어서 돌아올 수 있는 횟수"),
    "vehicle.crush": ("수", 1, "0.5~4", "차에 탄 동안 붙은 작은 적을 1초에 몇 마리 밟나(시계 초)"),
    "barrel.blast": ("자리", 1, "6~14, 4~12", "연료통이 터질 때 휩쓰는 넓이 [너비, 높이]"),
    "skills": ("표들", 1, "2~4개", "킬 수로 배우는 기술. 저절로 나간다"),
    "sections": ("표들", 1, "5~10개", "구역. 부대가 이 차례로 나아간다"),
    "text": ("표", 1, "", "게임에 나오는 글"),
    "sounds": ("글표", 0, "", "때 → 소리. 안 적으면 기본 소리"),
    "options": ("표", 0, "", "선택 항목. 안 적으면 꺼진다"),
}
SKILL = {
    "kills": ("정수", 1, "", "몇 킬에 배우나"),
    "kind": ("글", 1, "guard heal sweep", "guard 잠깐 무적, heal 체력 가득, sweep 둘레의 작은 적을 몇 마리 없앰"),
    "every": ("정수", 1, "6~90", "몇 초마다 나가나(시계 초)"),
    "power": ("정수", 0, "", "guard 는 무적 시간(시계 초 1~5), sweep 은 마릿수(1~6). heal 은 안 적는다"),
    "name": ("글", 1, "14자 이하", "기술 이름"),
    "text": ("글", 1, "", "배울 때 나오는 글"),
}
SECTION = {
    "id": ("글", 1, "영문", "구역 이름표"),
    "kind": ("글", 1, "march seek hold boss", "하는 일. --kinds"),
    "stop": ("자리", 1, "", "부대가 가서 설 곳"),
    "trip": ("자리", 0, "", "대장이나 사람이 닿으면 떼가 나오기 시작하는 곳. 안 적으면 stop"),
    "nests": ("표", 1, "1~5곳", "떼가 나오는 곳 이름 → [x, y]. stop 에서 9타일 넘게"),
    "waves": ("떼", 1, "", "나오는 떼. 시간은 trip 을 밟은 뒤 시계 초"),
    "loop": ("정수", 0, "20~120", "seek 와 boss 에서 떼를 되풀이하는 시간(시계 초). 목표를 이룰 때까지 돈다"),
    "sleepers": ("잠든것", 0, "", "구역에 들어설 때부터 그 자리에 서 있는 적"),
    "kits": ("자리들", 0, "", "구급상자. 사람마다 한 번씩 쓴다"),
    "barrels": ("자리들", 0, "", "연료통. 때려서 터뜨리면 둘레의 적이 죽는다"),
    "vehicles": ("자리들", 0, "", "버려진 차. 다가가면 올라탄다"),
    "people": ("사람들", 0, "", "숨은 시민. 다가가면 그 수만큼 병사가 되어 부대에 낀다"),
    "finds": ("자리들", 0, "", "seek: 찾을 물건"),
    "need": ("자리", 0, "", "seek: [혼자일 때, 여럿일 때] 모을 수"),
    "seconds": ("정수", 0, "60~300, 30 단위", "hold: 버틸 시간(화면 시계 초)"),
    "guard": ("표", 0, "", "hold: 지킬 건물 {unit, at}. 안 적으면 대장만 지킨다"),
    "boss": ("표", 0, "", "boss: 잡을 보스 {foe, at, alone}. alone 은 혼자일 때 체력의 퍼센트(10~100), 모두 있을 때 100"),
    "gate": ("선", 0, "", "구역이 끝날 때까지 길을 막는 바리케이드의 양 끝"),
    "muster": ("인원수", 0, "다섯이서 24명까지", "구역을 끝내면 병사가 이 수가 될 때까지 채워진다. 이미 많으면 안 온다"),
    "mend": ("예아니오", 0, "", "구역을 끝내면 부대가 다 낫나"),
    "text": ("표", 1, "", "title 구역 이름, goal 들어설 때 할 일, begin 떼가 시작될 때, done 끝났을 때"),
}
TEXTS = {
    "objectives": "목표창(F2). 이기는 법, 지는 법, 구역마다 할 일의 요령", "briefing": "브리핑. 줄마다 한 번에 나온다", "intro": "시작하자마자",
    "board": "점수판 제목", "forces": "세력 이름 둘(사람과 부대, 좀비)",
    "turned": "죽어서 좀비가 된 사람에게", "ally_turned": "누가 좀비가 됐을 때 모두에게", "returned": "물어서 사람으로 돌아왔을 때 그 사람에게",
    "rotten": "좀비로도 죽었을 때 그 사람에게", "revived": "구역이 끝나 다시 살아났을 때 그 사람에게",
    "board_on": "차에 탔을 때", "board_off": "차가 부서졌을 때", "kit": "구급상자를 썼을 때", "rescued": "시민을 구했을 때 {n}",
    "found": "물건을 하나 찾을 때마다 {found} {need}", "lost_commander": "대장이 죽어서 졌을 때", "lost_guard": "지킬 건물이 부서져서 졌을 때",
    "lost_all": "사람이 모두 쓰러져서 졌을 때", "won": "이겼을 때",
}
SECTION_TEXT = {"title": 16, "goal": 90, "begin": 70, "done": 90}
FORK = {"section": ("글", 1, "sections 의 id", "이 구역으로 가는 길이 갈린다"),
        "ways": ("표", 1, "a, b", "길마다 {sign: 고르는 비콘 자리, via: 거쳐 갈 곳, name: 길 이름, text: 고르면 나오는 글, waves: 그 길에서만 더 나오는 떼, gift: 거쳐 갈 곳에서 합류하는 병사 수(빼도 됨), street: 새로 낼 거리 도형(빼도 됨)}"),
        "sign": ("글", 1, "", "길을 고르는 비콘의 이름"),
        "ask": ("글", 1, "", "갈림길에서 나오는 글. {a} {b} 는 길 이름"),
        "wait": ("정수", 1, "15~60", "아무도 안 고르면 이 시간(시계 초) 뒤 둘째 길로 간다")}


def expand(d) -> dict:
    """선택 항목이 더하는 것을 설계에 풀어 넣는다. 켜지 않았으면 그대로다."""
    fork = d.get("options", {}).get("fork")
    s = next((s for s in d["sections"] if fork and s["id"] == fork["section"]), None)
    if s:
        d["names"]["Zerg Beacon"] = fork["sign"]
        s["waves"] = s["waves"] + [[*w[:4], key] for key, way in fork["ways"].items() for w in way["waves"]]
        d["land"]["streets"] = d["land"]["streets"] + [way["street"] for way in fork["ways"].values() if "street" in way]
    return d


class Twice(ValueError):
    pass


def load(path):
    def once(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise Twice(f"{path}: 같은 칸을 두 번 적었습니다: {k}")
            out[k] = v
        return out
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f, object_pairs_hook=once)
        except json.JSONDecodeError as e:
            raise ValueError(f"{path}: JSON 이 아닙니다. {e.lineno}줄 {e.colno}칸을 보세요({e.msg})")


def rows(table, value, where) -> list[str]:
    bad = []
    heads = {k.split(".")[0] for k in table}
    if not isinstance(value, dict):
        return [f"{where}: 이름 → 값 꼴이어야 합니다"]
    for k in value:
        if k not in heads:
            bad.append(f"{where}{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(sorted(heads))}")
    for name, (kind, need, _allow, why) in table.items():
        head, _, tail = name.partition(".")
        if head not in value:
            if need and not (tail and head in table):
                bad.append(f"{where}{name}: 빠졌습니다. {why}")
            continue
        v = value[head]
        if tail:
            if not isinstance(v, dict):
                bad.append(f"{where}{head}: 이름 → 값 꼴이어야 합니다")
                continue
            if tail not in v:
                if need:
                    bad.append(f"{where}{name}: 빠졌습니다. {why}")
                continue
            v = v[tail]
        test, say = TYPES[kind]
        if not test(v):
            bad.append(f"{where}{name}: {say} 이어야 합니다. 지금은 {json.dumps(v, ensure_ascii=False)[:60]}")
    for head in heads:
        known = {k.partition(".")[2] for k in table if k.startswith(head + ".")}
        if known and isinstance(value.get(head), dict):
            bad += [f"{where}{head}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(sorted(known))}" for k in value[head] if k not in known]
    return list(dict.fromkeys(bad))


def words(value, need, where) -> list[str]:
    bad = [f"{where}.{k}: 빠졌습니다. {why}" for k, why in need.items() if k not in value]
    bad += [f"{where}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(need)}" for k in value if k not in need]
    for k, v in value.items():
        if k in need and not (isinstance(v, str) and v.strip() or k in ("briefing", "forces") and TYPES["글들"][0](v)):
            bad.append(f"{where}.{k}: 비었거나 글이 아닙니다")
    return bad


def check(d) -> list[str]:
    bad = rows(TOP, d, "")
    if bad:
        return bad
    bad += words(d["text"], TEXTS, "text")
    for i, s in enumerate(d["skills"]):
        bad += rows(SKILL, s, f"skills[{i}].")
    for i, s in enumerate(d["sections"]):
        where = f"sections[{s.get('id', i)}]."
        got = rows(SECTION, s, where)
        bad += got
        if not got:
            bad += words(s["text"], {k: f"{n}자까지" for k, n in SECTION_TEXT.items()}, where + "text")
            bad += [f"{where}nests.{n}: [x, y] 이어야 합니다" for n, p in s["nests"].items() if not _xy(p)]
            for key, keys in (("guard", {"unit": str, "at": list}), ("boss", {"foe": str, "at": list, "alone": int})):
                v = s.get(key)
                if v is not None and (set(v) != set(keys) or not all(isinstance(v[k], t) for k, t in keys.items()) or not _xy(v["at"])):
                    bad.append(f"{where}{key}: {{{', '.join(keys)}}} 꼴이어야 합니다")
    for unit, row in d["stats"].items():
        if not isinstance(row, dict) or set(row) - {"hp", "armor", "damage"} or not all(_int(v) and 0 <= v <= 65535 for v in row.values()) or "hp" not in row:
            bad.append(f"stats.{unit}: {{hp, armor, damage}} 에 0 이상의 정수를 적습니다. hp 는 꼭 있어야 합니다")
    ruins = d["land"].get("ruins")
    if ruins is not None and (not {"units", "count"} <= set(ruins) <= {"units", "count", "roofs"} or not TYPES["글들"][0](ruins["units"]) or not all(_int(v) for k, v in ruins.items() if k != "units")):
        bad.append("land.ruins: {units: [건물 이름], count: 정수, roofs: 정수} 꼴이어야 합니다")
    more = d.get("options", {})
    bad += [f"options.{k}: 모르는 선택 항목입니다. 있는 것: fork" for k in more if k != "fork"]
    if "fork" in more:
        got = rows(FORK, more["fork"], "options.fork.")
        bad += got
        if not got:
            ways = more["fork"]["ways"]
            if len(ways) != 2 or not all(isinstance(v, dict) and {"sign", "via", "name", "text", "waves"} <= set(v) <= {"sign", "via", "name", "text", "waves", "gift", "street"}
                                          and _xy(v["sign"]) and _xy(v["via"]) and TYPES["떼"][0](v["waves"]) and _int(v.get("gift", 0)) and _shape(v.get("street", ["b", 0, 0, 1, 1]))
                                          for v in ways.values()):
                bad.append("options.fork.ways: 길 둘(a, b)에 저마다 sign, via, name, text, waves 를 적습니다. gift 와 street 는 빼도 됩니다")
    return bad


def table(rows_) -> list[str]:
    return [f"| `{k}` | {TYPES[t][1]} | {allow} | {'꼭' if need else '빼도 됨'} | {why} |" for k, (t, need, allow, why) in rows_.items()]


CLOCK = re.compile(r"\d+ ?(?:초|분)(?!의|대)")
