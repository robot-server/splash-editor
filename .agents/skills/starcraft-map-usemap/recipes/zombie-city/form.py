"""설계 파일의 칸을 한 표에 적고, 그 표로 읽고 검사하고 안내한다. 모르는 칸, 두 번 적은 칸, 틀린 꼴은 어느 칸인지 짚어 거절한다.

expand 는 짧게 적은 것(떼의 묶음, 갈림길, 빼도 되는 칸)을 풀어 나머지 파일이 한 가지 꼴만 보게 한다. 말없이 채운 값은 notes 에 남긴다.
"""
from __future__ import annotations

import json
import re

import rules

GROW = .3                                    # 한 사람 늘 때마다 혼자일 때 수의 몇 배를 더 보내나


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


def _count(v):
    """적의 수. 혼자일 때의 수 하나나, [혼자, 가득 찼을 때]."""
    return _int(v) and 0 <= v <= 250 or isinstance(v, list) and len(v) == 2 and all(_int(x) and 0 <= x <= 250 for x in v) and v[0] <= v[1]


def _from(v):
    return isinstance(v, str) or isinstance(v, list) and v and all(isinstance(x, str) for x in v)


def _wave(x):
    if isinstance(x, list):
        return len(x) == 4 and _num(x[0]) and x[0] >= 0 and isinstance(x[1], str) and _count(x[2]) and _from(x[3])
    return (isinstance(x, dict) and {"at", "foes", "from"} <= set(x) <= {"at", "foes", "from", "every", "times"} and _num(x["at"]) and x["at"] >= 0
            and isinstance(x["foes"], dict) and x["foes"] and all(map(_count, x["foes"].values())) and _from(x["from"])
            and _num(x.get("every", 1)) and x.get("every", 1) > 0 and _int(x.get("times", 1)) and 1 <= x.get("times", 1) <= 40)


def _all(test, n=None):
    return lambda v: isinstance(v, list) and all(test(x) for x in v) and (n is None or len(v) >= n)


def _by(v):
    if not isinstance(v, dict):
        return False
    key = set(v)
    return (key == {"kills"} and _int(v["kills"]) and v["kills"] > 0 or key == {"section"} and isinstance(v["section"], str)
            or key == {"item"} and _xy(v["item"]) or key == {"offer", "at"} and isinstance(v["offer"], str) and _xy(v["at"]))


_pairs = lambda kind: lambda v: isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and kind(v[1])
TYPES = {
    "정수": (_int, "정수"),
    "수": (_num, "수"),
    "글": (lambda v: isinstance(v, str) and bool(v.strip()), "비지 않은 글"),
    "글들": (lambda v: isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v), "글 목록"),
    "자리": (_xy, "[x, y] 타일"),
    "두 수": (_xy, "[작은 수, 큰 수]"),
    "자리들": (_all(_xy), "[x, y] 목록"),
    "표": (lambda v: isinstance(v, dict), "이름 → 값"),
    "표들": (_all(lambda x: isinstance(x, dict)), "표 목록"),
    "도형표": (lambda v: isinstance(v, dict) and all(map(_shape, v.values())), "이름 → 도형"),
    "도형 하나": (_shape, "도형"),
    "도형들": (_all(_shape), "도형 목록"),
    "벽들": (_all(_pairs(lambda x: x is None or _shape(x)), 1), "[지형, 도형 또는 null] 목록"),
    "무늬들": (_all(_pairs(_num)), "[지형, 문턱] 목록"),
    "칠들": (_all(_pairs(_shape)), "[지형, 도형] 목록"),
    "수표": (lambda v: isinstance(v, dict) and all(_int(x) and x > 0 for x in v.values()), "이름 → 1 이상의 정수"),
    "글표": (lambda v: isinstance(v, dict) and all(isinstance(x, str) and x.strip() for x in v.values()), "이름 → 글"),
    "선": (lambda v: isinstance(v, list) and len(v) == 2 and all(map(_xy, v)), "[[x, y], [x, y]] 양 끝"),
    "잠든것": (_all(lambda x: isinstance(x, list) and len(x) == 3 and isinstance(x[0], str) and _count(x[1]) and _xy(x[2])), "[적 이름, 몇 마리, [x, y]] 목록"),
    "사람들": (_all(lambda x: isinstance(x, list) and len(x) in (3, 4) and all(map(_num, x[:2])) and _int(x[2]) and x[2] > 0 and (len(x) == 3 or isinstance(x[3], str))),
             "[x, y, 몇 명] 이나 [x, y, 몇 명, 합류할 유닛] 목록"),
    "건물들": (_all(lambda x: isinstance(x, list) and len(x) == 3 and isinstance(x[0], str) and all(map(_num, x[1:]))), "[건물, x, y] 목록"),
    "장식들": (_all(lambda x: isinstance(x, list) and len(x) == 3 and all(map(_int, x))), "[두대드 번호, x, y] 목록"),
    "떼": (_all(_wave), "[몇 초, 적 이름, 몇 마리, 나오는 곳] 이나 {at, foes, from, every, times} 목록"),
    "언제": (_by, '{"kills": 수} {"section": 구역} {"item": [x, y]} {"offer": 구역, "at": [x, y]} 가운데 하나'),
    "느는 폭": (lambda v: _num(v) and 0 <= v <= 3 or isinstance(v, list) and v and all(map(_num, v)) and v[0] == 1 and v == sorted(v) and v[-1] <= 20,
             "0~3 의 수 하나나, 1 로 시작해 줄지 않는 배수 목록(20까지)"),
    "예아니오": (lambda v: isinstance(v, bool), "true/false"),
}


def one_of(*names):
    key = " ".join(names)
    TYPES[key] = (lambda v: v in names, " ".join(names) + " 가운데 하나")
    return key


LEVELS = {"easy": "쉬움", "normal": "보통", "hard": "어려움", "brutal": "아주 어려움"}
# 칸 → (꼴, 꼭 있어야 하나, 쓸 수 있는 값, 뜻)
TOP = {
    "title": ("글", 1, "28자까지", "맵 이름"),
    "description": ("글", 1, "", "대기실에서 보이는 짧은 설명"),
    "concept": ("글", 1, "", "컨셉 한 문장. 맵에는 안 나온다"),
    "dilemmas": ("글들", 1, "2개 이상", "플레이어가 계속 하는 고민. 맵에는 안 나온다"),
    "players": ("정수", 0, "1~6, 부대가 없으면 1~7", "사람 자리 수. 안 적으면 가장 많은 수. 8번은 적, 7번은 부대가 쓰고, 부대가 없는 맵은 7번에도 사람이 앉는다. 줄이려면 bend.players 에 까닭을 적는다"),
    "headcount": ("표", 0, "", "인원 보정. {on: 켜나(기본 true), grow: 얼마나 느나}. grow 는 한 사람 늘 때마다 혼자일 때 수의 몇 배를 더하는지(기본 0.3) 이거나, 1명, 2명, … 일 때의 배수 목록 [1, 1.4, 1.7, …]. 적의 수만 바뀐다. 끄면 몇 명이 하든 가득 찼을 때의 수가 나온다"),
    "level": (one_of(*LEVELS), 1, "", "바라는 난이도. 혼자, 절반, 가득 찼을 때 모두 이 폭에 들어야 한다"),
    "minutes": ("두 수", 1, "", "바라는 한 판의 길이 [가장 짧게, 가장 길게]. 실제 분"),
    "map.tileset": ("정수", 1, "0 1 3 4 5 6 7", "타일셋. --tilesets 로 바닥과 벽을 본다"),
    "map.size": ("자리", 1, "64 96 128 192 256", "맵 크기 [너비, 높이]"),
    "map.floor": ("글", 1, "--tilesets", "도시 바닥"),
    "map.seed": ("정수", 1, "", "무늬, 장식, 흩어 놓는 폐건물의 자리를 정하는 씨앗. 구도는 안 바뀐다"),
    "land.rooms": ("도형표", 0, "", "붓(isom)으로 그리는 광장과 방. 도형은 --shapes"),
    "land.streets": ("도형들", 0, "", "붓으로 그리는 거리. 반폭 3 넘게"),
    "land.halls": ("도형표", 0, "", "타일(rect)로 까는 반듯한 방. b 만 된다. 둘레에 얇은 벽이 선다"),
    "land.corridors": ("도형들", 0, "", "타일로 까는 반듯한 복도. b, 또는 가로세로로만 꺾이는 r"),
    "land.floors": ("글표", 0, "", "halls 의 방마다 다른 바닥. 방 이름 → 지형"),
    "land.walls": ("벽들", 0, "--tilesets", "붓으로 그릴 때 걷지 못하는 곳에 세울 벽이나 물. 앞에서부터 도형 안이면 그것, null 이면 나머지 모두"),
    "land.marks": ("무늬들", 0, "문턱 -0.6~0.8", "바닥에 흩는 무늬. 문턱이 낮을수록 넓다"),
    "land.paint": ("칠들", 0, "", "정한 자리에 까는 바닥(광장, 주차장 같은 곳)"),
    "land.decor": ("수", 0, "0~0.15", "흩어 놓는 장식의 비율. 0 이면 없다"),
    "land.ruins": ("표", 0, "", "폐건물. {units: [건물], count: 길가에 몇 채, roofs: 지붕 위에 몇 채, at: [[건물, x, y]] 정한 자리}. 주인은 중립이고 부서지지 않는다"),
    "land.doodads": ("장식들", 0, "", "정한 자리에 놓는 두대드 [번호, x, y]"),
    "camp.start": ("자리", 1, "", "사람들이 나오는 곳"),
    "camp.army": ("자리", 0, "army", "부대가 서는 곳. 둘레 5타일이 비어야 한다"),
    "heroes": ("표들", 1, "1~6종", "사람이 조종하는 군인. {unit, start}. start 가 false 면 처음에는 못 고르고 기술로 바뀔 때만 나온다"),
    "crew": (one_of("same", "seat", "pick"), 1, "", "군인을 정하는 법. same 모두 첫째, seat 자리 번호대로 돌아가며, pick 시작할 때 비콘으로 고르기"),
    "pick": ("표", 0, "crew=pick", "{seconds: 고르는 시간(시계 초), pads: [[x, y]] 고르는 비콘. start 인 군인의 차례대로, unit: 비콘까지 움직이는 유닛(안 적으면 Terran Civilian)}"),
    "units": ("글표", 1, "--units", "역할 → 유닛. 쓰는 것만 적는다: soldier commander risen vehicle barrel civilian find kit wall"),
    "army": ("수표", 1, "비어도 됨", "출발할 때 부대. 유닛 → 몇 기. 스스로 움직인다. {} 면 사람끼리만 간다"),
    "lose": ("표", 1, "", "지는 때. {commander: 대장이 죽으면, below: [유닛, 몇 기]: 부대의 그 유닛이 이 수 아래가 되면}. 사람이 모두 쓰러지면 언제나 진다"),
    "foes": ("글표", 1, "", "적 이름 → 유닛. 이름은 떼를 적을 때 쓴다"),
    "small": ("글들", 0, "foes 의 이름", "차에 밟히고 sweep 기술에 죽는 작은 적"),
    "stats": ("표", 1, "", "유닛 → {hp, armor, damage}. 맵에 나와 싸우거나 맞는 유닛은 모두 적는다"),
    "names": ("글표", 1, "", "유닛 → 게임에 나올 이름. 맵에 나오는 유닛은 모두 적는다"),
    "death": ("표", 0, "", "사람이 죽으면 어떻게 되나. 안 적으면 배운 맵과 같다: 좀비가 되어 다섯을 물면 한 번 돌아오고, 좀비로 죽거나 또 죽으면 그 사람은 진다"),
    "death.as": (one_of("turn", "wait", "stay"), 0, "", "turn(기본) 좀비가 되고 아군을 물면 돌아온다, wait 목숨 하나를 쓰고 부대 곁에서 다시 나온다, stay 끝까지 좀비 편이 되어 사람을 막는다"),
    "death.revive": (one_of("chapter", "timer", "every", "never"), 0, "", "다시 사는 때. chapter(turn 의 기본) revive 를 켠 구역이 끝날 때 아직 안 진 사람만 새 군인을 받는다, "
                     "timer(wait 의 기본) 목숨이 있으면 seconds 뒤, every(stay 의 기본) 구역이 끝날 때마다 쓰러진 사람까지 모두, never 못 산다"),
    "death.out": (one_of("defeat", "watch"), 0, "", "더 살 길이 없는 사람. defeat(turn 의 기본) 그 사람만 진다, watch(wait, stay 의 기본) 구경한다"),
    "death.seconds": ("정수", 0, "turn: 0 이나 25~180, wait: 5~60", "turn 은 좀비로 버티는 시간(시계 초). 0(기본)이면 끝이 없다. wait 는 다시 나올 때까지(기본 30, 실제 20초)"),
    "death.bites": ("정수", 0, "turn: 1~8", "아군을 몇 명 물어야 돌아오나(기본 5). 부대의 병사와 다른 사람의 군인을 친다"),
    "death.returns": ("정수", 0, "turn: 1~5", "한 판에 몇 번까지 좀비가 되나(기본 1). revive 가 every 면 물어서 돌아올 수 있는 횟수"),
    "death.lives": ("정수", 0, "wait: 0~9", "timer 에서 처음에 가진 목숨(기본 2)"),
    "vehicle": ("표", 0, "차를 놓을 때", "{crush: 차에 탄 동안 붙은 작은 적을 시계 1초에 몇 마리 밟나}. 0 이면 안 밟는다"),
    "barrel": ("표", 0, "연료통을 놓을 때", "{blast: [너비, 높이] 터질 때 휩쓰는 넓이}"),
    "skills": ("표들", 1, "0~8개", "힘이 느는 길. 비어도 된다"),
    "offers": ("글표", 0, "", "구역 → 그 구역이 끝난 뒤 비콘에서 하나를 고르라고 알리는 글. skills 의 by 가 offer 일 때"),
    "sections": ("표들", 1, "1~12개", "구역. 이 차례로 나아간다"),
    "text": ("표", 1, "", "게임에 나오는 글"),
    "sounds": ("글표", 0, "", "때 → 소리 파일 경로. 안 적은 것은 기본 소리"),
    "options": ("표", 0, "", "선택 항목. 안 적으면 꺼진다"),
    "bend": ("글표", 0, "players similar level", "뼈대나 검사를 일부러 벗어날 때, 사용자가 한 말을 까닭으로 적는다"),
}
SKILL = {
    "by": ("언제", 1, "", "언제 얻나: 킬 수, 구역을 깼을 때, 길에 놓인 물건을 주웠을 때, 구역이 끝난 뒤 비콘에서 하나 고르기"),
    "kind": (one_of("guard", "heal", "sweep", "ally", "unit"), 1, "",
             "guard 잠깐 무적, heal 체력 가득, sweep 둘레의 작은 적을 없앰, ally 병사가 합류, unit 다른 군인으로 바뀜(무기 바꾸기, 승급)"),
    "every": ("정수", 0, "0~120", "몇 초마다 저절로 나가나(시계 초). 0 이면 얻을 때 한 번"),
    "power": ("정수", 0, "", "guard 는 무적 시간(시계 초), sweep 은 마릿수, ally 는 병사 수"),
    "to": ("글", 0, "heroes 의 유닛", "unit: 무엇으로 바뀌나"),
    "for": ("글들", 0, "heroes 의 유닛", "이 군인만 얻는다. 안 적으면 모두"),
    "name": ("글", 1, "14자 이하", "이름"),
    "text": ("글", 1, "", "얻을 때 나오는 글"),
}
SECTION = {
    "id": ("글", 1, "영문", "구역 이름표"),
    "kind": (one_of("march", "seek", "hold", "boss", "escort", "raze", "run"), 1, "", "하는 일. --kinds"),
    "stop": ("자리", 1, "", "부대가 가서 설 곳. 구역의 목적지"),
    "trip": ("자리", 0, "", "부대나 사람이 닿으면 떼가 나오기 시작하는 곳. 안 적으면 stop"),
    "nests": ("표", 0, "0~6곳", "떼가 나오는 곳 이름 → [x, y]"),
    "waves": ("떼", 1, "비어도 됨", "나오는 떼. 시간은 trip 을 밟은 뒤 시계 초. 나오는 곳은 nests 의 이름, 여럿이면 목록, 수는 혼자일 때의 수나 [혼자, 가득]. @lead 부대 한가운데, @people 사람 발밑, #0 부술 건물"),
    "loop": ("정수", 0, "15~240", "떼를 이 시간마다 되풀이한다(시계 초). 구역이 끝날 때까지 돈다"),
    "hunt": (one_of("mix", "lead", "people", "guard", "stay"), 0, "", "떼가 누구를 쫓나. mix 번갈아, lead 부대, people 사람, guard 지킬 것, stay 안 쫓고 그 자리를 지킨다"),
    "sleepers": ("잠든것", 0, "", "구역에 들어설 때부터 그 자리에 서 있는 적"),
    "kits": ("자리들", 0, "", "구급상자. 사람마다 한 번씩 쓴다"),
    "barrels": ("자리들", 0, "", "연료통. 때려서 터뜨리면 둘레의 적이 죽는다"),
    "vehicles": ("자리들", 0, "", "버려진 차. 다가가면 올라탄다"),
    "people": ("사람들", 0, "", "숨은 시민. 다가가면 그 수만큼 부대에 낀다"),
    "end": (one_of("clear", "arrive"), 0, "march", "clear 떼를 다 잡고 도착해야, arrive 도착하면 바로. 안 적으면 clear"),
    "finds": ("자리들", 0, "seek", "찾거나 심을 자리. 1~6곳"),
    "need": ("정수", 0, "seek", "몇 곳을 채우면 끝나나"),
    "seconds": ("정수", 0, "hold run: 30~600", "버틸 시간이나 도착해야 할 시간(화면 시계 초)"),
    "late": (one_of("lose", "die"), 0, "run", "시간이 다 되면. lose 모두 진다, die 못 온 사람만 쓰러진다"),
    "guard": ("표", 0, "hold", "지킬 건물 {unit, at}. 안 적으면 부대와 사람만 지킨다"),
    "cargo": ("표", 0, "escort", "stop 까지 데려갈 것 {unit, at, push}. push 가 true 면 사람이 곁에 있을 때만 움직인다"),
    "targets": ("건물들", 0, "raze", "부술 건물 [건물, x, y]"),
    "bosses": ("표들", 0, "boss", "잡을 것 {foe, at, from}. 여럿이면 모두 잡아야 끝난다. from 은 몇 명부터 나오나(안 적으면 혼자여도). 체력은 사람 수와 상관없이 같으니, 혼자서도 잡을 만큼으로 두고 여럿일 때는 떼나 보스를 더한다"),
    "gate": ("선", 0, "", "구역이 끝날 때까지 길을 막는 바리케이드의 양 끝"),
    "muster": ("정수", 0, "", "구역을 끝내면 병사가 이 수가 될 때까지 채워진다. 이미 많으면 안 온다"),
    "mend": ("예아니오", 0, "", "구역을 끝내면 부대가 다 낫나"),
    "clear": ("예아니오", 0, "", "구역이 끝나면 남은 적이 죽나. false 면 다음 구역까지 따라온다. 안 적으면 true"),
    "revive": ("예아니오", 0, "", "이 구역이 끝날 때 다시 살리나. chapter 는 켠 곳에서만, every 는 false 로 끈 곳만 뺀다"),
    "life": ("정수", 0, "0~5", "death.revive 가 timer 일 때 이 구역을 끝내면 모두가 받는 목숨"),
    "text": ("표", 1, "", "title 구역 이름, goal 들어설 때 할 일. begin 떼가 시작될 때, done 끝났을 때는 빼도 된다"),
}
# 글: 칸 → (언제, 이럴 때 꼭 있어야 한다)
TEXTS = {
    "objectives": ("목표창(F2). 이기는 법, 지는 법, 요령", "always"), "briefing": ("브리핑. 줄마다 한 번에 나온다", "always"), "intro": ("시작하자마자", "always"),
    "board": ("점수판 제목", "always"), "forces": ("세력 이름 둘(사람과 부대, 적)", "always"), "won": ("이겼을 때", "always"), "lost_all": ("사람이 모두 쓰러져서 졌을 때", "always"),
    "down": ("죽어서 더 살 길이 없거나 구역이 끝나기를 기다릴 때 그 사람에게", "always"), "revived": ("다시 살아났을 때 그 사람에게", "revive"),
    "ally_out": ("누가 져서 판을 떠날 때 모두에게. {who} 는 자리 번호", "defeat"), "waiting": ("목숨을 쓰고 기다리는 사람에게", "timer"), "life": ("목숨을 더 받았을 때 {n}", "life"),
    "turned": ("죽어서 좀비가 된 사람에게", "turn stay"), "ally_turned": ("누가 좀비가 됐을 때 모두에게", "turn stay"), "returned": ("물어서 돌아왔을 때", "turn"),
    "board_on": ("차에 탔을 때", "vehicles"), "board_off": ("차가 부서졌을 때", "vehicles"), "kit": ("구급상자를 썼을 때", "kits"), "rescued": ("시민을 구했을 때 {n}", "people"),
    "found": ("찾을 때마다 {found} {need}", "seek"), "lost_commander": ("대장이 죽어서 졌을 때", "commander"), "lost_below": ("부대가 너무 줄어서 졌을 때", "below"),
    "lost_guard": ("지킬 것이 부서져서 졌을 때", "guard"), "lost_late": ("시간 안에 못 가서 졌을 때", "run"), "pick": ("군인을 고르라고 알릴 때", "pick"),
}
SECTION_TEXT = {"title": 16, "goal": 100, "begin": 90, "done": 100}
FORK = {
    "section": ("글", 1, "sections 의 id", "이 구역으로 가는 길이 갈린다. 앞 구역이 끝난 자리에서 고른다"),
    "sign": ("글", 1, "", "길을 고르는 비콘의 이름"),
    "ask": ("글", 1, "", "갈림길에서 나오는 글. {a} {b} 는 길 이름"),
    "wait": ("정수", 1, "10~90", "아무도 안 고르면 이 시간(시계 초) 뒤 둘째 길로 간다"),
    "ways": ("표", 1, "a, b", "길마다 {sign: 고르는 비콘 자리, via: 거쳐 갈 곳, name: 길 이름, text: 고르면 나오는 글, waves: 그 길에서만 더 나오는 떼(빼도 됨), "
             "gift: [유닛, 몇] 거쳐 갈 곳에서 합류(빼도 됨), street: 새로 낼 거리 도형(빼도 됨)}"),
}
BENDS = {"players": "사람 자리를 가장 많은 수보다 적게 둔다",
         "similar": "예시나 앞서 만든 맵과 비슷해도 만든다", "level": "이기는 비율이 level 의 폭을 벗어나도 만든다"}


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
    for name, (kind, need, allow, why) in table.items():
        head, _, tail = name.partition(".")
        if head not in value:
            if need:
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


def part(value, where, need, extra=()) -> list[str]:
    """작은 표 하나. need 는 이름 → 꼴, extra 는 빼도 되는 이름 → 꼴."""
    extra = dict(extra)
    if not isinstance(value, dict):
        return [f"{where}: 이름 → 값 꼴이어야 합니다"]
    bad = [f"{where}.{k}: 빠졌습니다({TYPES[t][1]})" for k, t in need.items() if k not in value]
    for k, v in value.items():
        kind = need.get(k) or extra.get(k)
        if kind is None:
            bad.append(f"{where}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join([*need, *extra])}")
        elif not TYPES[kind][0](v):
            bad.append(f"{where}.{k}: {TYPES[kind][1]} 이어야 합니다. 지금은 {json.dumps(v, ensure_ascii=False)[:60]}")
    return bad


DEATH = {"turn": {"revive": "chapter", "out": "defeat", "seconds": 0, "bites": 5, "returns": 1}, "wait": {"revive": "timer", "out": "watch", "seconds": 30, "lives": 2},
         "stay": {"revive": "every", "out": "watch"}}
AGAIN = {"turn": ("chapter", "every", "never"), "wait": ("timer", "every", "never"), "stay": ("every", "never")}


def death(d) -> dict:
    """안 적은 칸을 채운 죽음 규칙. 아무것도 안 적으면 배운 맵과 같다."""
    got = d.get("death", {})
    out = {"as": "turn", **got}
    out = {**DEATH[out["as"]], **out}
    if out["revive"] == "every" and "out" not in got:
        out["out"] = "watch"
    return out


def used(d) -> set[str]:
    """이 설계가 쓰는 것. 글과 역할이 필요한지 가른다."""
    secs = d["sections"]
    rule = death(d)
    out = {"always", rule["as"], rule["out"]} | {k for k in ("kits", "vehicles", "barrels", "people") if any(s.get(k) for s in secs)}
    out |= {"seek"} if any(s["kind"] == "seek" for s in secs) else set()
    out |= {"run"} if any(s["kind"] == "run" and s.get("late", "lose") == "lose" for s in secs) else set()
    out |= {"timer", "revive"} if rule["revive"] == "timer" else {"revive"} if rule["revive"] == "every" or rule["revive"] == "chapter" and any(s.get("revive") for s in secs) else set()
    out |= {"life"} if rule["revive"] == "timer" and any(s.get("life") for s in secs) else set()
    out |= {"guard"} if any("guard" in s or "cargo" in s for s in secs) else set()
    out |= {k for k in ("commander", "below") if d["lose"].get(k)} | ({"pick"} if d["crew"] == "pick" else set())
    return out


def check(d) -> list[str]:
    bad = rows(TOP, d, "")
    if bad:
        return bad
    for i, h in enumerate(d["heroes"]):
        bad += part(h, f"heroes[{i}]", {"unit": "글"}, {"start": "예아니오"})
    for i, s in enumerate(d["skills"]):
        bad += rows(SKILL, s, f"skills[{i}].")
    below = d["lose"].get("below")
    if below is not None and not (isinstance(below, list) and len(below) == 2 and isinstance(below[0], str) and _int(below[1]) and below[1] > 0):
        bad.append("lose.below: [유닛, 몇 기] 꼴이어야 합니다")
    if set(d["lose"]) - {"commander", "below"}:
        bad.append("lose: 쓸 수 있는 칸은 commander, below 입니다")
    if d["crew"] == "pick":
        bad += part(d.get("pick", {}), "pick", {"seconds": "정수", "pads": "자리들"}, {"unit": "글"})
    rule = death(d)
    if rule["revive"] not in AGAIN[rule["as"]]:
        bad.append(f"death.revive: {rule['as']} 에서는 {', '.join(AGAIN[rule['as']])} 가운데 하나입니다")
    bad += [f"death.{k}: {rule['as']} 에서는 안 쓰는 칸입니다" for k in d.get("death", {}) if k not in ("as", *DEATH[rule["as"]])]
    if rule["revive"] == "every" and rule["out"] == "defeat":
        bad.append("death.out: 구역마다 다시 사는데 지게 할 수는 없습니다. out 을 watch 로 하거나 revive 를 바꾸세요")
    if "vehicle" in d:
        bad += part(d["vehicle"], "vehicle", {"crush": "수"})
    if "barrel" in d:
        bad += part(d["barrel"], "barrel", {"blast": "자리"})
    for unit, row in d["stats"].items():
        if not isinstance(row, dict) or set(row) - {"hp", "armor", "damage"} or not all(_int(v) and 0 <= v <= 999999 for v in row.values()) or not row.get("hp"):
            bad.append(f"stats.{unit}: {{hp, armor, damage}} 에 0 이상의 정수를 적습니다. hp 는 꼭 있어야 합니다")
    if "ruins" in d["land"]:
        bad += part(d["land"]["ruins"], "land.ruins", {}, {"units": "글들", "count": "정수", "roofs": "정수", "at": "건물들"})
        if (d["land"]["ruins"].get("count") or d["land"]["ruins"].get("roofs")) and not d["land"]["ruins"].get("units"):
            bad.append("land.ruins.units: 흩어 놓을 건물을 적으세요")
    bad += [f"bend.{k}: 모르는 칸입니다. 쓸 수 있는 것: " + "; ".join(f"{a} {b}" for a, b in BENDS.items()) for k in d.get("bend", {}) if k not in BENDS]
    for i, s in enumerate(d["sections"]):
        where = f"sections[{s.get('id', i)}]"
        got = rows(SECTION, s, where + ".")
        if not got:
            t = s["text"]
            got += [f"{where}.text.{k}: 빠졌습니다. {n}자까지" for k, n in SECTION_TEXT.items() if k in ("title", "goal") and k not in t]
            got += [f"{where}.text.{k}: 모르는 칸이거나 빈 글입니다. 쓸 수 있는 칸: {', '.join(SECTION_TEXT)}" for k, v in t.items() if k not in SECTION_TEXT or not TYPES["글"][0](v)]
            got += [f"{where}.nests.{n}: [x, y] 이어야 합니다" for n, p in s.get("nests", {}).items() if not _xy(p)]
            for key, need, extra in (("guard", {"unit": "글", "at": "자리"}, {}), ("cargo", {"unit": "글", "push": "예아니오"}, {"at": "자리"})):
                if key in s:
                    got += part(s[key], f"{where}.{key}", need, extra)
            for k, b in enumerate(s.get("bosses", [])):
                got += part(b, f"{where}.bosses[{k}]", {"foe": "글", "at": "자리"}, {"from": "정수"})
        bad += got
    more = d.get("options", {})
    bad += [f"options.{k}: 모르는 선택 항목입니다. 있는 것: forks" for k in more if k != "forks"]
    for i, f in enumerate(more.get("forks", [])):
        where = f"options.forks[{i}]"
        got = rows(FORK, f, where + ".")
        if not got and set(f["ways"]) != {"a", "b"}:
            got.append(f"{where}.ways: 길 둘을 a 와 b 로 적습니다")
        if not got:
            for k, way in f["ways"].items():
                got += part({x: v for x, v in way.items() if x != "gift"}, f"{where}.ways.{k}", {"sign": "자리", "via": "자리", "name": "글", "text": "글"}, {"waves": "떼", "street": "도형 하나"})
                if "gift" in way and not (isinstance(way["gift"], list) and len(way["gift"]) == 2 and isinstance(way["gift"][0], str) and _int(way["gift"][1])):
                    got.append(f"{where}.ways.{k}.gift: [유닛, 몇 기] 꼴이어야 합니다")
        bad += got
    if bad:
        return bad
    on, t = used(d), d["text"]
    bad += [f"text.{k}: 빠졌습니다. {why}" for k, (why, when) in TEXTS.items() if k not in t and on & set(when.split())]
    bad += [f"text.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(TEXTS)}" for k in t if k not in TEXTS]
    for k, v in t.items():
        if not (isinstance(v, str) and v.strip() or k in ("briefing", "forces") and TYPES["글들"][0](v) and v):
            bad.append(f"text.{k}: 비었거나 글이 아닙니다")
    if len(t.get("forces", [])) != 2:
        bad.append("text.forces: 이름 둘을 적습니다")
    heads, top = d.get("headcount", {}), rules.seats(d)
    n, grow = d.get("players", top), heads.get("grow", GROW)
    bad += part(heads, "headcount", {}, {"on": "예아니오", "grow": "느는 폭"})
    if isinstance(grow, list) and len(grow) != n:
        bad.append(f"headcount.grow: 배수가 {len(grow)}개입니다. 사람 자리 수({n})만큼 적으세요")
    if not 1 <= n <= top:
        bad.append(f"players: {n}. 이 설계에서는 1~{top} 입니다. " + ("7번은 부대, 8번은 적의 자리입니다" if top == 6 else "8번은 적의 자리입니다"))
    elif n < top and "players" not in d.get("bend", {}):
        bad.append(f"players: {n}명입니다. {top}명까지 앉을 수 있습니다. 칸을 지우면 {top}명이 됩니다. 사용자가 바랐거나 컨셉에 꼭 필요하면 까닭을 bend.players 에 적으세요")
    return bad


def pair(d, v):
    """적의 수를 [혼자, 가득 찼을 때] 로."""
    return list(v) if isinstance(v, list) else [v, round(v * rules.grown(d, d["players"]))]


def spread(d, wave) -> list[list]:
    """떼 한 줄을 [초, 적, [혼자, 가득], 나오는 곳] 여럿으로 푼다."""
    if isinstance(wave, list):
        wave = {"at": wave[0], "foes": {wave[1]: wave[2]}, "from": wave[3]}
    spots = wave["from"] if isinstance(wave["from"], list) else [wave["from"]]
    out = []
    for k in range(wave.get("times", 1)):
        for foe, n in wave["foes"].items():
            out += [[round(wave["at"] + k * wave.get("every", 0), 2), foe, pair(d, n), spot] for spot in spots]
    return out


def expand(d) -> dict:
    """짧게 적은 것을 풀고, 안 적은 칸을 채운다. 채운 것 가운데 놀이에 닿는 것은 d['notes'] 에 적는다."""
    if "notes" in d:
        return d
    notes = d["notes"] = []
    d.setdefault("players", rules.seats(d))
    d["headcount"] = {"on": True, "grow": GROW, **d.get("headcount", {})}
    if d["headcount"]["on"]:
        notes.append("인원 보정이 켜져 있습니다. 적의 수만 바뀝니다. 혼자일 때의 " + ", ".join(f"{k}명 {rules.grown(d, k):.3g}배" for k in range(2, d["players"] + 1)))
    else:
        notes.append(f"인원 보정이 꺼져 있습니다. 몇 명이 하든 {d['players']}명일 때의 적이 나옵니다")
    land = d["land"]
    for k, v in (("rooms", {}), ("streets", []), ("halls", {}), ("corridors", []), ("floors", {}), ("walls", []), ("marks", []), ("paint", []), ("doodads", [])):
        land.setdefault(k, v)
    if "decor" not in land:
        land["decor"] = .06
        notes.append("land.decor 를 안 적어 장식을 0.06 만큼 흩었습니다")
    land["ruins"] = {"units": [], "count": 0, "roofs": 0, "at": [], **land.get("ruins", {})}
    d.setdefault("small", [])
    d.setdefault("offers", {})
    d.setdefault("sounds", {})
    d.setdefault("vehicle", {"crush": 0})
    d.setdefault("barrel", {"blast": [10, 8]})
    d.setdefault("bend", {})
    d["camp"].setdefault("army", d["camp"]["start"])
    if set(DEATH["turn"]) - set(d.get("death", {})) and death(d)["as"] == "turn":
        notes.append("death 에 안 적은 칸은 배운 맵대로입니다: " + "좀비가 된 뒤 시간 제한 {seconds}, {bites}명을 물면 돌아옴, 한 판에 {returns}번까지, 다시 사는 때 {revive}, 그 뒤 {out}".format(**{**death(d), "seconds": death(d)["seconds"] or "없음"}))
    d["death"] = death(d)
    d["lose"] = {"commander": False, "below": None, **d["lose"]}
    for h in d["heroes"]:
        h.setdefault("start", True)
    for s in d["skills"]:
        s.setdefault("every", 0)
        s.setdefault("power", 0)
        s.setdefault("for", [h["unit"] for h in d["heroes"]])
    plain = []
    for s in d["sections"]:
        for k, v in (("nests", {}), ("sleepers", []), ("kits", []), ("barrels", []), ("vehicles", []), ("people", []), ("finds", []), ("targets", []), ("bosses", []),
                     ("mend", False), ("clear", True), ("revive", d["death"]["revive"] != "chapter"), ("life", 0), ("loop", 0), ("end", "clear"), ("late", "lose")):
            s.setdefault(k, v)
        if "hunt" not in s and (s["waves"] or s["bosses"]):
            plain.append(s["id"])
        s.setdefault("hunt", "mix")
        s["waves"] = [w + [None] for x in s["waves"] for w in spread(d, x)]
        s["sleepers"] = [[f, pair(d, n), p] for f, n, p in s["sleepers"]]
        s["people"] = [[*p[:3], p[3] if len(p) > 3 else d["units"].get("soldier")] for p in s["people"]]
        s.setdefault("need", len(s["finds"]))
        for b in s["bosses"]:
            b.setdefault("from", 1)
    if plain:
        notes.append(f"hunt 를 안 적은 구역({', '.join(plain)})의 떼는 부대와 사람을 번갈아 쫓습니다")
    quiet = [k for k in ("start", "ambush", "done", "turned", "returned", "found", "lose", "win") if k not in d["sounds"]]
    if quiet:
        notes.append(f"sounds 를 안 적어 기본 소리를 썼습니다({', '.join(quiet)})")
    forks = d.setdefault("options", {}).setdefault("forks", [])
    for f in forks:
        d["names"]["Zerg Beacon"] = f["sign"]
        s = next((s for s in d["sections"] if s["id"] == f["section"]), None)
        for key, way in f["ways"].items():
            way.setdefault("waves", [])
            if s:
                s["waves"] += [w + [key] for x in way["waves"] for w in spread(d, x)]
            if "street" in way:
                land["streets"].append(way["street"])
    return d


def table(rows_) -> list[str]:
    return [f"| `{k}` | {TYPES[t][1]} | {allow} | {'꼭' if need else '빼도 됨'} | {why} |" for k, (t, need, allow, why) in rows_.items()]


CLOCK = re.compile(r"(\d+) ?(초|분)(?!의|대)")
