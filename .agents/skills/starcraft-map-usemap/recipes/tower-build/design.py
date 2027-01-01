"""설계 파일을 읽고 꼴과 뼈대, 글을 본다. 땅과 난이도는 land.py 와 balance.py 가 잰다.

이 놀이의 뼈대는 셋뿐이다: 일꾼으로 자리를 골라 못 옮기는 포탑을 짓는다 / 적은 길을 따라 걷는다 / 받은 것을 무엇에 쓸지 고른다.
나머지는 모두 설계의 칸이고, 안 적으면 무엇을 정해야 하는지 알려 준다.
"""
import copy
import json
import math
import os
import re

import kit
from kit import RecipeError

TOUGH = 1000                       # 포탑의 체력
PLANTED = (146, 144, 162)          # 성큰, 스포어, 포토
LEVELS = {"아주 쉬움": (.0, .25), "쉬움": (.2, .45), "보통": (.4, .65), "어려움": (.6, .85), "아주 어려움": (.8, 1.01)}
PEOPLE = 7                         # 컴퓨터 한 자리(Player 8)는 늘 있어야 한다
BAG = "ore 미네랄, gas 가스, token 표, worker 일꾼, lives 목숨, 또는 arms 의 이름표"

# (칸, 빼도 되나, 종류, 폭, 뜻). [] 는 목록의 한 줄, * 는 설계가 짓는 이름표
FORM = [
    ("concept", 0, "word", None, "한 문장. 어디에서 무엇을 어떻게 막는가. 맵에는 안 들어간다"),
    ("worries", 0, "list", (2, 4), "플레이어가 계속 할 고민 2~4개. 맵에는 안 들어간다"),
    ("difficulty", 0, "word", list(LEVELS), "난이도. 모의가 이 난이도에 맞는지 본다"),
    ("like", 1, "word", None, "사용자가 다른 맵과 비슷하게 해 달라고 했을 때만 그 말을 적는다. 닮은 맵을 거절하지 않는다"),
    ("people", 1, "int", (1, PEOPLE), f"사람 자리 수. 빼면 최대인 {PEOPLE}명이다. 혼자 앉아도 끝까지 된다"),
    ("fewer", 1, "word", None, f"사람을 {PEOPLE}명보다 적게 할 때만 그 까닭(사용자가 바람, 컨셉에 꼭 필요). 까닭 없이 자리를 남기면 거절한다"),
    ("aim", 0, "int", (1, PEOPLE), "난이도를 맞출 인원. 자리의 절반에서 3분의 2쯤(7자리면 4). 혼자일 때와 가득 찼을 때도 같은 난이도인지 함께 잰다"),
    ("land", 0, "dict", None, "땅"),
    ("land.size", 0, "list", (2, 2), "[가로, 세로] 타일. 64·96·128·192·256"),
    ("land.tileset", 0, "word", kit.TILESETS, "타일셋. Installation 에는 지을 수 있는 땅이 없어 거절한다"),
    ("land.base", 0, "word", None, "맨 처음 온통 까는 지형"),
    ("land.seed", 0, "int", (0, 10 ** 6), "무늬를 고르는 수"),
    ("land.paint", 0, "list", (1, 400), "차례로 칠할 것. 아래 '땅 칠하기' 표"),
    ("land.doodads", 0, "int", (0, 400), "빈 땅에 흩을 나무와 바위 수. 0 이면 없음"),
    ("land.creep", 1, "list", (1, 200), "저그만: 처음부터 크립을 깔아 주는 콜로니의 자리 [x, y](2x2 건물의 가운데, 정수)"),
    ("land.pylons", 1, "list", (1, 120), "프로토스만: 처음부터 있는 파일런 [x, y, 자리 번호]"),
    ("land.shed", 1, "list", (4, 4), "버튼을 열어 주는 건물을 늘어놓을 곳 [왼, 위, 오른, 아래]. 필요한 건물이 있을 때만"),
    ("land.see", 1, "list", (1, 60), "처음부터 밝힐 곳 [x, y]. 빼면 자기 길과 상점만 밝힌다"),
    ("land.share", 1, "bool", None, "true 면 같은 편이 보는 곳도 함께 보인다. 길을 함께 막는 맵에서 켠다. 빼면 자기가 보는 곳만"),
    ("land.edge", 1, "num", (1, 5), "길 양옆에 남기는 못 짓는 띠의 너비(타일). 있으면 길을 꽉 막을 수 없어, 지은 것은 무적이고 적은 걷기만 한다(랜덤 탑 원본). 빼면 길 전체에 짓고, 막힌 적은 포탑을 부순다(성큰, 포토 원본)"),
    ("land.apart", 1, "bool", None, "true 면 적이 걷는 길과 짓는 땅을 아예 나눈다. 사용자가 바랄 때만. 성큰, 스포어, 포토는 안 된다"),
    ("land.decor", 1, "list", (0, 200), "무적으로 세워 두는 장식 [유닛, x, y]"),
    ("seats", 0, "list", (1, PEOPLE), "자리마다 한 줄"),
    ("seats[].at", 0, "spot", None, "일꾼이 나오고 시작하는 자리"),
    ("seats[].labs", 1, "spot", None, "강화 건물 줄의 왼쪽 위. upgrades 가 있을 때만"),
    ("lanes", 0, "list", (1, 8), "적이 걷는 길"),
    ("lanes[].path", 0, "list", (2, 24), "꺾이는 곳 [x, y] 을 나오는 곳부터 차례로"),
    ("lanes[].wide", 1, "num", (8, 40), "길의 너비(타일). 8~13 이 알맞다. land.edge 를 뺀 너비가 모두 짓는 땅이다. land.apart 가 아니면 꼭 적는다"),
    ("lanes[].loop", 0, "bool", None, "true 면 끝에서 첫 자리로 돌아가 계속 돈다"),
    ("lanes[].seat", 1, "int", (1, PEOPLE), "이 길이 한 사람의 몫일 때 그 자리 번호"),
    ("lanes[].zone", 1, "list", (4, 4), "이 길의 적을 세는 네모 [왼, 위, 오른, 아래]. 빼면 길을 감싸는 네모"),
    ("builder", 0, "dict", None, "일꾼"),
    ("builder.race", 0, "word", list(kit.RACES), "종족. 저그는 일꾼 하나가 포탑 하나로 바뀌고, 테란과 프로토스는 돈으로 짓는다"),
    ("builder.name", 0, "word", None, "일꾼 이름"),
    ("builder.start", 0, "int", (1, 40), "처음 받는 일꾼 수"),
    ("builder.pylon", 1, "dict", None, "프로토스만: 파일런의 name, ore, gas, seconds"),
    ("towers", 0, "list", (1, 6), "일꾼이 짓는 것"),
    ("towers[].build", 0, "word", None, "짓는 건물. 그 종족의 일꾼이 빈 땅에 지을 수 있는 것이면 된다"),
    ("towers[].name", 0, "word", None, "짓는 건물의 이름"),
    ("towers[].ore", 0, "int", (0, 5000), "미네랄"),
    ("towers[].gas", 0, "int", (0, 5000), "가스"),
    ("towers[].seconds", 0, "num", (.1, 60), "짓는 데 걸리는 초"),
    ("towers[].becomes", 1, "word", None, "다 지으면 되는 포탑(arms 의 이름표)"),
    ("towers[].roll", 1, "list", (2, 16), "다 지으면 랜덤으로 하나: {weight, 그리고 arm 과 n | bag | nothing: true}. weight 를 더해 2·4·8·16·32·64"),
    ("towers[].grow", 1, "list", (1, 2), "크립 콜로니만: 눌러서 키우는 것 {arm, ore, gas, seconds}"),
    ("towers[].crew", 1, "dict", None, "벙커만: 다 지으면 옆에 나오는 {arm, n}"),
    ("arms", 0, "dict", None, "쏘는 것 모두. 포탑, 영웅, 벙커에 들어갈 유닛"),
    ("arms.*.unit", 0, "word", None, "유닛 이름. --list-units"),
    ("arms.*.name", 0, "word", None, "화면에 나올 이름"),
    ("arms.*.damage", 0, "int", (1, 60000), "한 발의 피해"),
    ("arms.*.air", 1, "int", (1, 60000), "하늘 무기의 피해가 다를 때"),
    ("arms.*.plus", 1, "int", (0, 5000), "공격 업그레이드 한 단계마다 느는 피해. upgrades 에 넣은 것만"),
    ("upgrades", 1, "list", (1, 5), "공격 업그레이드"),
    ("upgrades[].lab", 0, "word", [v[0] for v in kit.LABS.values()], "계열. 성큰과 포토, 터렛에는 업그레이드가 없다"),
    ("upgrades[].name", 0, "word", None, "건물 이름"),
    ("upgrades[].ore", 0, "int", (0, 5000), "첫 값(미네랄)"),
    ("upgrades[].gas", 0, "int", (0, 5000), "첫 값(가스)"),
    ("upgrades[].more", 0, "int", (0, 2000), "단계마다 더 드는 값"),
    ("upgrades[].levels", 1, "int", (1, 255), "마지막 단계. 0단계에서 시작한다. 빼면 255. 막지 말고 값(more)이 오르게 해서 맞춘다"),
    ("upgrades[].start", 1, "int", (0, 254), "시작 단계. 빼면 0"),
    ("upgrades[].why", 1, "word", None, "0이 아닌 단계에서 시작하거나 255보다 낮게 막을 때만 그 까닭(사용자의 말, 낮아야 놀이가 되는 까닭). 원본이 막았다는 것만으로는 안 된다"),
    ("pay", 0, "dict", None, "받는 것"),
    ("pay.start", 0, "bag", None, "처음 받는 것"),
    ("pay.kills", 1, "dict", None, "잡은 만큼 받는 것"),
    ("pay.kills.every", 0, "int", (1, 200), "몇 마리마다"),
    ("pay.kills.who", 0, "word", ["잡은 사람", "다 함께"], "다 함께면 모두의 수를 합쳐 모두가 받는다"),
    ("pay.kills.gives", 0, "bag", None, "받는 것"),
    ("pay.milestones", 1, "list", (1, 8), "한 사람이 그만큼 잡으면 한 번씩 받는 것 [{kills: 마릿수, gives: {영웅 이름표: 수}}]. 고전 터렛 디펜스의 킬 영웅"),
    ("pay.wave", 1, "bag", None, "웨이브가 시작될 때마다 받는 것"),
    ("pay.time", 1, "dict", None, "시간마다 받는 것 {every 초, gives}"),
    ("shop", 0, "shop", None, "받은 것을 바꾸는 곳. 없으면 null 이라고 적는다"),
    ("foes", 0, "dict", None, "적의 종류. 능력치는 유닛 종류마다 하나뿐이다"),
    ("foes.*.unit", 0, "word", None, "유닛 이름. --list-units"),
    ("foes.*.name", 0, "word", None, "화면에 나올 이름"),
    ("foes.*.hp", 0, "int", (1, 5000000), "체력"),
    ("foes.*.armor", 0, "int", (0, 255), "방어력"),
    ("foes.*.boss", 1, "bool", None, "보스로 다룬다. 잡으면 알린다"),
    ("foes.*.costs", 1, "int", (1, 100), "놓치면 줄어드는 목숨. 빼면 1"),
    ("foes.*.gives", 1, "bag", None, "잡으면 모두가 받는 것. boss 만"),
    ("waves", 0, "list", (1, 60), "웨이브"),
    ("waves[].foes", 0, "list", (1, 4), "{foe, count 길마다 마릿수(모두가 함께 막는 길이면 혼자일 때의 수), batch 한 번에 나오는 수, gap 나오는 간격(초), after 시작하고 몇 초 뒤, hp 체력 %(빼면 100), lanes 나올 길 번호(빼면 모두), same: true 면 사람이 늘어도 수가 그대로(보스)}"),
    ("waves[].seconds", 1, "num", (5, 600), "이 웨이브만 다음 웨이브까지의 시간을 다르게 할 때"),
    ("waves[].say", 1, "word", None, "시작할 때 덧붙이는 글"),
    ("rules", 0, "dict", None, "이기고 지는 법, 흐름"),
    ("rules.ready", 0, "num", (5, 300), "첫 웨이브까지의 초"),
    ("rules.next", 0, "dict", None, "다음 웨이브: {by: 시계|다 잡으면|먼저 되는 것, seconds, rest}"),
    ("rules.open", 0, "word", ["모두", "자기 길"], "적이 나오는 길. '모두' 면 몇 명이든 모든 길, '자기 길' 이면 lanes[].seat 의 사람이 앉은 길에만"),
    ("rules.lose", 0, "dict", None, "지는 법: {by: 닿으면|목숨|쌓이면|시간 안에, who: 다 함께|저마다, count 목숨이나 한도, back 놓친 적이 처음으로 돌아가나, last 쌓이면 지는 맵에서 마지막 웨이브를 다 잡아야 하는 초}"),
    ("rules.win", 0, "dict", None, "이기는 법: {by: 웨이브|시간|수|보스, seconds, count, foe}"),
    ("rules.smash", 1, "num", (2, 120), "길이 막혀 멈춘 적 하나가 쉬지 않고 때리면 포탑 하나를 부수는 초. 빼면 10. 적의 무기 피해가 여기서 나온다"),
    ("rules.hearts", 1, "dict", None, "목숨을 건물로 보여 준다: {unit: 건물이나 움직이지 않는 것(세레브레이트, 수정, 넥서스 등), name: 이름, at: [[x, y], ...]}. 수가 rules.lose.count 와 같다. 하나 놓칠 때마다 하나 터진다"),
    ("rules.assault", 1, "int", (2, 60), "이 웨이브부터 지은 것의 무적이 풀리고 적이 걷기 대신 공격하며 온다. 적이 모두 날아오거나 길이 안 막히는 맵에서만"),
    ("rules.board", 0, "word", ["목숨", "잡은 수", "없음"], "오른쪽 위 순위판"),
    ("options", 1, "dict", None, "선택 항목. stack 말고는 사용자가 원할 때만"),
    ("options.stack", 1, "dict|false", None, "시야를 껐다 켜며 포탑을 겹쳐 짓는다(EUD 없음). **포토나 터렛을 짓는 맵은 안 적어도 저절로 들어간다.** 사용자가 빼 달라고 하면 false. 자리를 직접 정하려면 {unit: 비콘을 밟을 유닛, name: 그 이름, places: [{seats: 쓰는 자리들, wait: 유닛이 서는 곳, off: 시야 끄는 비콘 [x, y], on: 켜는 비콘 [x, y]}]}. 비콘 둘은 서는 곳 바로 옆(5칸 안)에 둔다. 시야를 꺼도 비콘 둘레 8칸은 보이니 짓는 땅에서 9칸 넘게 뗀다"),
    ("options.headcount", 1, "bool", None, "사람 수에 맞춰 적의 수를 늘린다. 빼면 켜진다. false 면 몇 명이 하든 가득 찬 인원의 수가 나온다. 모두가 함께 막는 길(rules.open 이 모두)에서만 쓴다. 자기 길인 맵은 앉은 사람의 길에서만 나오는 것이 보정이다"),
    ("options.all_lanes", 1, "bool", None, "true 면 사람마다 길이 있어도 빈자리의 길까지 적을 보낸다(성큰 원본의 방식). 빼면 꺼져 있다. rules.open 을 모두 로 함께 적는다"),
    ("options.by_people", 1, "list", (1, PEOPLE), "사람 수마다 한 번에 나오는 적 수의 배수 [1명일 때 1, 2명일 때, ...]. 빼면 사람 수 그대로. --tune 이 채운다. 적의 체력, 목숨, 돈은 사람 수로 바꾸지 않는다"),
    ("options.eud_stack", 1, "bool", None, "EUD 로 포토나 터렛을 같은 자리에 몇 개든 그대로 겹쳐 짓는다. 파일런도 필요 없다. 짓는 건물을 그대로 포탑으로 쓴다(포토 캐논 → 포토 캐논). 맵 소개에 EUD 를 쓴다고 적는다"),
    ("sounds", 1, "dict", None, "소리: wave, paid, leak, bought, win, lose → 스타에 원래 있는 wav 경로"),
    ("extra", 1, "dict", None, "더 얹을 것: {triggers: 파일, locations: {이름: 네모}, units: [[유닛, x, y, 주인]]}"),
    ("text", 0, "dict", None, "글. 아래 글 표"),
]

GOOD = {"name": "보이는 이름", "sign": "진열품", "cost": "값"}
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}
TAG = re.compile(r"(?<!\$)\{(" + "|".join(COLORS) + r")\}")
PLAIN = ("title", "description", "forces", "briefing")
# 글: (언제 보이나, 한 줄 글자, 줄 수, 필요한 때)
TEXT = {
    "title": ("맵 제목", 24, 1, None), "description": ("방을 고를 때 보이는 소개", 32, 4, None),
    "forces": ("대기실의 두 편 이름 [사람, 적]", 14, 1, None), "briefing": ("시작 전에 한 장씩 넘어가는 설명 2~6장", 40, 4, None),
    "objectives": ("임무 목표. 이기는 법, 지는 법, 포탑과 값(${prices})", 52, 24, None),
    "start": ("열리자마자. 무엇을 어디에 짓는지", 46, 4, None), "tip": ("준비 시간 중간. 받은 것을 어디에 쓰는지", 46, 4, None),
    "wave": ("웨이브가 시작될 때 ${wave} ${waves} ${foes}", 46, 2, None), "last": ("마지막 웨이브", 46, 2, "last"),
    "paid": ("잡은 만큼 받았을 때", 46, 2, "paid"), "boss_dead": ("보스를 잡았을 때 ${foe}", 46, 2, "boss"),
    "hero": ("킬을 채워 영웅을 받았을 때 ${name} ${kills}", 46, 2, "hero"), "worker_back": ("일꾼이 다 죽어 하나를 다시 줄 때", 46, 2, "worker"), "leak": ("적을 놓쳤을 때", 46, 2, "leak"), "eyes_off": ("시야를 껐을 때. 부대 지정한 일꾼으로 짓는 법", 46, 3, "eyes"), "eyes_on": ("시야를 켰을 때", 46, 2, "eyes"),
    "off_pad": ("시야 끄는 비콘의 이름", 14, 1, "eyes"), "on_pad": ("시야 켜는 비콘의 이름", 14, 1, "eyes"), "low": ("목숨이 ${left} 남았을 때", 46, 2, "low"), "piling": ("적이 많이 쌓였을 때 ${left} 는 한도", 46, 2, "stack"),
    "poor": ("값이 모자랄 때 ${name} ${price}", 46, 2, "shop"), "bought": ("샀을 때 ${name}", 46, 2, "shop"), "sold_out": ("다 팔렸을 때", 46, 2, "stock"),
    "crowded": ("나올 자리가 꽉 찼을 때", 46, 2, "shop"), "got": ("랜덤으로 나왔을 때 ${name}", 46, 2, "roll"), "nothing": ("꽝", 46, 2, "nothing"),
    "out": ("나만 졌을 때", 46, 2, "own"), "victory": ("이겼을 때", 46, 2, None), "defeat": ("졌을 때 ${wave}", 46, 2, None),
    "price_line": ("값 목록의 한 줄 ${name} ${price}", 46, 1, None), "board": ("순위판 제목", 14, 1, "board"),
    "price_tag": ("값을 보여 주는 미네랄의 이름. 누르면 남은 양이 값이다", 14, 1, "shop"),
    "token": ("표로 받는 유닛의 이름, 또는 비콘에 올릴 유닛의 이름", 14, 1, "shop"), "pad": ("비콘의 이름", 14, 1, "shop"),
}

# 포토와 터렛 맵에 저절로 들어가는 시야 끄기·켜기. 설계가 같은 칸을 적으면 그것을 쓴다
EYES = {"name": "시야 스위치", "off_pad": "시야 끄기", "on_pad": "시야 켜기", "eyes_off": "{노랑}시야를 껐습니다\n{기본}부대 지정한 {흰색}일꾼{기본}으로 같은 자리에 겹쳐 지으세요", "eyes_on": "{초록}시야를 켰습니다",
        "how": "\n\n{노랑}{tower} 겹치기\n{기본}1. 일꾼과 시야 스위치를 부대로 지정\n2. 스위치를 시야 끄기 비콘으로\n3. 부대 지정한 일꾼으로 {tower} 위에 또 {tower}\n4. 스위치를 시야 켜기 비콘으로"}
FLOOR = {"Badlands": "Rocky Ground", "Space": "Rusty Pit", "Ashworld": "Shale", "Jungle": "Rocky Ground", "Desert": "Crags", "Ice": "Ice", "Twilight": "Crevices"}      # 비콘 터. 걷지만 못 짓는 땅


def read(path):
    """JSON 을 읽는다. 두 번 적은 칸은 앞의 값이 조용히 사라지므로 거절한다."""
    twice = []

    def pairs(rows):
        seen = {}
        for k, v in rows:
            if k in seen:
                twice.append(k)
            seen[k] = v
        return seen
    try:
        with open(path, encoding="utf-8") as f:
            out = json.load(f, object_pairs_hook=pairs)
    except OSError as e:
        raise RecipeError(f"파일을 열 수 없습니다: {e.filename}")
    except ValueError as e:
        raise RecipeError(f"{os.path.basename(path)}: JSON 이 틀렸습니다. {e}")
    if twice:
        raise RecipeError(groups={"형식": [f"'{k}' 를 같은 묶음에 두 번 적었습니다. 하나만 남기세요" for k in twice]})
    return out


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def bag_wrong(at, v, arms):
    if not isinstance(v, dict):
        return [f"{at}: {{종류: 수}} 로 적습니다. {BAG}"]
    return [f"{at}.{k}: 모르는 종류이거나 수가 틀렸습니다. {BAG}" for k, n in v.items()
            if k not in ("ore", "gas", "token", "worker", "lives") and k not in arms or not isinstance(n, int) or isinstance(n, bool) or not 0 < n <= 50000]


def form_wrong(data):
    """형식이 틀린 곳."""
    if not isinstance(data, dict):
        return ["설계는 {칸: 값} 이어야 합니다"]
    out = []
    arms = data.get("arms") if isinstance(data.get("arms"), dict) else {}
    known = {}
    for path, *_ in FORM:
        up, _, last = path.rpartition(".")
        known.setdefault(up, set()).add(last.replace("[]", ""))
        if up.endswith(".*"):
            known.setdefault(up[:-2], set())

    def good(at, kind, rule, v):
        if kind == "word":
            if not isinstance(v, str) or not v.strip():
                return "글을 적습니다"
            return f"{', '.join(rule)} 가운데 하나입니다. 지금: {v}" if rule and v not in rule else None
        if kind in ("int", "num"):
            if not number(v) or kind == "int" and not isinstance(v, int):
                return "수를 적습니다"
            return None if rule[0] <= v <= rule[1] else f"{rule[0]}~{rule[1]} 이어야 합니다. 지금: {v}"
        if kind == "bool":
            return None if isinstance(v, bool) else "true 나 false 입니다"
        if kind == "spot":
            return None if isinstance(v, list) and len(v) == 2 and all(map(number, v)) else "[x, y] 로 적습니다"
        if kind == "list":
            if not isinstance(v, list):
                return "목록입니다"
            return None if rule is None or rule[0] <= len(v) <= rule[1] else f"{rule[0]}~{rule[1]}개여야 합니다. 지금 {len(v)}개"
        if kind == "dict|false":
            return None if v is False or isinstance(v, dict) else "{칸: 값} 이나 false 입니다"
        if kind == "dict":
            return None if isinstance(v, dict) else "{칸: 값} 입니다"
        if kind == "bag":
            out.extend(bag_wrong(at, v, arms))
        return None

    def go(node, up, at):
        if up not in known or not isinstance(node, dict):
            return
        rows = {p.rpartition(".")[2].replace("[]", ""): (p, *r) for p, *r in FORM if p.rpartition(".")[0] == up}
        if "*" in rows or any(p.startswith(up + ".*") for p, *_ in FORM):
            for key, child in node.items():
                if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
                    out.append(f"{at}.{key}: 이름표는 영문 소문자로 짓습니다")
                if isinstance(child, dict):
                    go(child, up + ".*", f"{at}.{key}")
                else:
                    out.append(f"{at}.{key}: {{칸: 값}} 입니다")
            return
        for key in node:
            if key not in rows and not key.startswith("_") and up not in ("text",):
                out.append(f"{at + '.' if at else ''}{key}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(rows)}")
        for key, (path, free, kind, rule, why) in rows.items():
            here = f"{at + '.' if at else ''}{key}"
            if key not in node:
                if not free:
                    out.append(f"{here}: 정하지 않았습니다. {why}")
                continue
            v = node[key]
            bad = good(here, kind, rule, v)
            if bad:
                out.append(f"{here}: {bad}. {why}")
            elif isinstance(v, dict):
                go(v, path, here)
            elif isinstance(v, list) and path + "[]" in known:
                for i, row in enumerate(v, 1):
                    if isinstance(row, dict):
                        go(row, path + "[]", f"{here}[{i}]")
                    else:
                        out.append(f"{here}[{i}]: {{칸: 값}} 입니다")
    go(data, "", "")
    return out


class Design:
    """설계 한 벌. 이름을 게임 번호로 바꾸고, 뼈대에서 벗어난 까닭을 problems 에 모은다."""

    def __init__(self, source, home=None):
        self.home = home or kit.HERE
        if isinstance(source, str):
            self.home, source = os.path.dirname(os.path.abspath(source)), read(source)
        wrong = form_wrong(source)
        if wrong:
            raise RecipeError(groups={"형식": wrong})
        self.source, self.d = source, copy.deepcopy(source)
        d = self.d
        self.people, self.wide, self.high = d.setdefault("people", PEOPLE), *d["land"]["size"]
        self.tileset = kit.TILESETS.index(d["land"]["tileset"])
        self.lanes, self.seats, self.waves, self.rules, self.text, self.shop = d["lanes"], d["seats"], d["waves"], d["rules"], d["text"], d["shop"]
        self.race, self.worker = d["builder"]["race"], kit.RACES[d["builder"]["race"]][0]
        self.notes, bad = [], []
        self.arms, self.foes, self.towers = {}, {}, []
        self._cast(bad)
        if not bad:
            self._bones(bad)
        if bad:
            raise RecipeError(groups={"뼈대": bad})
        letters = self._letters()
        if letters:
            raise RecipeError(groups={"글": letters})

    # --- 유닛 ---

    def _cast(self, bad):
        d, used = self.d, {}

        def take(at, number, why):
            first = used.setdefault(number, (at, why))
            if first[0] != at:
                bad.append(f"{at}: {kit.name(number)} 은 {first[0]} 에서 이미 씁니다. 이름과 능력치는 유닛 종류마다 하나뿐이니 다른 유닛으로 바꾸세요")
        take("builder", self.worker, "일꾼")
        for key, a in d["arms"].items():
            try:
                n = kit.find(a["unit"], kit.ARMS, "쏘는 유닛")
                if n not in kit.ARMS.values():
                    kit.blocked(n, "쏘는 유닛")
                g = kit.arm_guns(n)
                if not g:
                    raise RecipeError(f"'{a['unit']}' 은 공격하지 못합니다. 이 맵은 기술을 모두 막으므로 마법으로도 못 싸웁니다")
                rough = kit.unit_facts.rough(kit.name(n)) or ("스스로 시즈 모드를 풀고 걸 수 있습니다" if n in (23, 25) else None)
                if rough:
                    self.notes.append(f"{a['name']}({a['unit']}): {rough}. 모의가 힘을 잘 못 잽니다. 게임에서 확인하세요")
                take(f"arms.{key}", n, "")
                self.arms[key] = {**a, "id": n, "guns": g, "fixed": n in kit.FIXED or n == kit.SIEGE, **({"once": True} if kit.name(n) in kit.unit_facts.DIES else {}), **({"ammo": 8 if n in (72, 82) else 5} if kit.name(n) in kit.unit_facts.AMMO else {})}
            except RecipeError as e:
                bad.append(f"arms.{key}: {e}")
        for key, f in d["foes"].items():
            try:
                n = kit.find(f["unit"], kit.FOES, "길을 걷는 적")
                pace = kit.walker(n)
                s = kit.stats()[n]
                take(f"foes.{key}", n, "")
                self.foes[key] = {**f, "id": n, "speed": pace[1] * kit.FPS / 32, "body": pace[2], "size": s["size"], "flies": s["flyer"], "costs": f.get("costs", 1),
                                  "boss": f.get("boss", False)}
                if f.get("gives") and not f.get("boss"):
                    bad.append(f"foes.{key}.gives: 잡으면 모두가 받는 것은 boss: true 인 적만 쓸 수 있습니다")
                if any("lives" == k for k in f.get("gives") or {}) and self.rules["lose"].get("who") == "저마다":
                    pass
            except RecipeError as e:
                bad.append(f"foes.{key}: {e}")
        for i, t in enumerate(d["towers"], 1):
            at = f"towers[{i}]"
            try:
                b = kit.build(t["build"])
            except RecipeError as e:
                bad.append(f"{at}.build: {e}")
                continue
            if b["race"] != self.race:
                bad.append(f"{at}.build: {t['build']} 은 {b['race']} 일꾼이 짓습니다. builder.race 는 {self.race} 입니다")
            if any(o["id"] == b["id"] for o in self.towers):
                bad.append(f"{at}.build: {t['build']} 을 두 번 적었습니다. 건물 하나는 한 가지로만 바뀝니다")
            ways = [k for k in ("becomes", "roll", "grow", "crew") if k in t]
            if len(ways) != 1:
                bad.append(f"{at}: becomes(정해진 포탑), roll(랜덤), grow(콜로니에서 키우기), crew(벙커에 넣을 유닛) 가운데 하나만 적습니다. 지금: {ways or '없음'}")
                continue
            t = {**t, "id": b["id"], "way": ways[0], "need": list(b["need"])}
            self.towers.append(t)
            if t["way"] == "becomes":
                self._tower_arm(at + ".becomes", t["becomes"], b["id"], bad)
            elif t["way"] == "roll":
                total = 0
                for j, r in enumerate(t["roll"], 1):
                    here = f"{at}.roll[{j}]"
                    if not isinstance(r, dict) or not isinstance(r.get("weight"), int) or r["weight"] < 1 or sum(k in r for k in ("arm", "bag", "nothing")) != 1 \
                            or set(r) - {"weight", "arm", "n", "bag", "nothing", "name"}:
                        bad.append(f"{here}: {{weight, arm 과 n}} 이나 {{weight, bag}} 이나 {{weight, nothing: true}} 로 적습니다")
                        continue
                    total += r["weight"]
                    if "arm" in r:
                        self._tower_arm(here + ".arm", r["arm"], b["id"], bad, True)
                        if self.arms.get(r["arm"], {}).get("id") in kit.FIXED and r.get("n", 1) != 1:
                            bad.append(f"{here}.n: 건물 포탑은 한 자리에 하나만 섭니다")
                    elif "bag" in r:
                        bad += bag_wrong(here + ".bag", r["bag"], d["arms"])
                if total not in (2, 4, 8, 16, 32, 64):
                    bad.append(f"{at}.roll: weight 를 모두 더해 2, 4, 8, 16, 32, 64 가운데 하나여야 합니다. 지금 {total}")
                count = {}
                for r in t["roll"]:
                    if isinstance(r, dict) and r.get("arm") in self.arms:
                        count[r["arm"]] = count.get(r["arm"], 0) + r.get("weight", 0)
                        if not self.arms[r["arm"]]["fixed"]:      # 걸어 다니는 유닛도 지은 자리에 묶는다
                            self.arms[r["arm"]].update(fixed=True, pinned=True)
                most = max(count, key=count.get, default=None)
                if len(count) < 5 or count[most] > total * .3:
                    bad.append(f"{at}.roll: 랜덤인데 늘 비슷한 것만 나옵니다. 나올 수 있는 유닛이 {len(count)}가지" + (f"이고 {self.arms[most]['name']} 이 {count[most] / max(1, total):.0%} 입니다" if most else "입니다") + ". 다섯 가지 넘게 두고 하나가 30% 를 넘지 않게 하세요")
            elif t["way"] == "grow":
                if b["id"] != kit.COLONY:
                    bad.append(f"{at}.grow: 크립 콜로니만 키울 수 있습니다")
                for j, g in enumerate(t["grow"], 1):
                    n = self.arms.get(g.get("arm"), {}).get("id") if isinstance(g, dict) else None
                    if n not in kit.GROW or not all(number(g.get(k)) for k in ("ore", "gas", "seconds")):
                        bad.append(f"{at}.grow[{j}]: arm(성큰이나 스포어인 arms), ore, gas, seconds 를 적습니다")
                    else:
                        t["need"].append(kit.GROW[n])
            elif b["id"] != kit.BUNKER or not isinstance(t["crew"], dict) or t["crew"].get("arm") not in self.arms or not isinstance(t["crew"].get("n"), int) \
                    or not 1 <= t["crew"]["n"] <= 4:
                bad.append(f"{at}.crew: 벙커만 쓸 수 있고 {{arm: arms 의 이름표, n: 1~4}} 로 적습니다")
            elif self.arms[t["crew"]["arm"]]["id"] not in (0, 1, 32, 20, 10, 16, 99, 100):
                bad.append(f"{at}.crew.arm: 벙커에는 테란 보병만 들어갑니다")
        for i, t in enumerate(self.towers, 1):
            if t["way"] == "crew" and isinstance(t["crew"], dict) and self.arms.get(t["crew"].get("arm"), {}).get("pinned"):
                bad.append(f"towers[{i}].crew.arm: {self.arms[t['crew']['arm']]['name']} 은 다른 탑에서 제자리에 묶여 벙커에 못 들어갑니다. 벙커에는 다른 유닛을 넣으세요")
        if self.race == "프로토스":
            p = d["builder"].get("pylon")
            if not p and not d["land"].get("pylons") and not (d.get("options") or {}).get("eud_stack"):
                bad.append("builder.pylon: 포토는 파일런 힘이 있어야 돌아갑니다. 파일런의 name, ore, gas, seconds 를 적거나 land.pylons 로 미리 놓으세요")
            if p and not (isinstance(p.get("name"), str) and all(number(p.get(k)) for k in ("ore", "gas", "seconds"))):
                bad.append("builder.pylon: name, ore, gas, seconds 를 모두 적습니다")
        elif d["builder"].get("pylon") or d["land"].get("pylons"):
            bad.append("builder.pylon, land.pylons: 프로토스만 씁니다")
        if self.race == "저그" and not d["land"].get("creep"):
            bad.append("land.creep: 콜로니는 크립 위에만 지을 수 있습니다. 처음 크립을 깔아 줄 자리를 적으세요")
        if self.race != "저그" and d["land"].get("creep"):
            bad.append("land.creep: 크립 위에는 저그 건물만 섭니다. 빼세요")
        for i, m in enumerate(d["pay"].get("milestones", []), 1):
            if not isinstance(m, dict) or set(m) != {"kills", "gives"} or not isinstance(m["kills"], int) or m["kills"] < 1 or bag_wrong("", m["gives"], d["arms"]):
                bad.append(f"pay.milestones[{i}]: {{kills: 마릿수, gives: {{종류: 수}}}} 로 적습니다. {BAG}")
                return
        h = self.rules.get("hearts")
        self.hearts = None
        if h:
            if set(h) != {"unit", "name", "at"} or not isinstance(h["at"], list) or self.rules["lose"].get("by") != "목숨" or self.rules["lose"].get("who") != "다 함께" \
                    or len(h["at"]) != self.rules["lose"].get("count") or self.rules["lose"].get("back"):
                bad.append(f"rules.hearts: {{unit, name, at: 자리들}}. 다 함께 쓰는 목숨(back 없이)에서, 자리 수를 rules.lose.count 와 같게 적습니다")
            else:
                try:
                    n = kit.find(h["unit"], kit.HEARTS, "목숨을 보여 줄 것")
                    if n not in kit.HEARTS.values():
                        kit.blocked(n, "목숨 표시", "placed")
                    if kit.unit_facts.pace(kit.name(n)):
                        raise RecipeError(f"{h['unit']} 은 움직입니다. 제자리에 서 있는 건물이나 물건으로 바꾸세요")
                    self.hearts = {**h, "id": n}
                    take("rules.hearts", n, "")
                except RecipeError as e:
                    bad.append(f"rules.hearts.unit: {e}")
        self._shop_cast(bad, take)
        self.used = used

    def _tower_arm(self, at, key, build, bad, free=False):
        """지은 건물이 이 포탑으로 바뀔 수 있는가. 건물은 게임이 크립과 힘을 다시 보므로 같은 종족만 선다."""
        a = self.arms.get(key)
        if not a:
            bad.append(f"{at}: arms 에 없는 이름표입니다: {key}")
        elif a["id"] in kit.FIXED:
            if kit.FIXED[a["id"]] != self.race:
                bad.append(f"{at}: {a['unit']} 은 {kit.FIXED[a['id']]} 땅(크립이나 파일런 힘)에만 섭니다. {self.race} 일꾼의 맵에서는 트리거로도 안 나옵니다")
            elif build != a["id"] and kit.stats()[build]["place_w"] != 2:
                bad.append(f"{at}: 3x2 건물 자리에는 2x2 포탑이 어긋나 섭니다. 2x2 건물에서 바꾸세요")
        elif not a["fixed"] and not free:                # 걷는 유닛은 지은 자리에 묶어 포탑으로 쓴다. 랜덤 탑과 같은 방법이다
            a.update(fixed=True, pinned=True)

    def _shop_cast(self, bad, take):
        d, shop = self.d, self.shop
        bags = [d["pay"]["start"], d["pay"].get("wave"), (d["pay"].get("kills") or {}).get("gives"), (d["pay"].get("time") or {}).get("gives")]
        if d["pay"].get("time") and (not number(d["pay"]["time"].get("every")) or bag_wrong("", d["pay"]["time"].get("gives"), d["arms"])):
            bad.append(f"pay.time: {{every: 초, gives: {{종류: 수}}}} 로 적습니다. {BAG}")
        self.goods, self.rooms, self.clerk = [], [], None
        if shop is None:
            if any(b and "token" in b for b in bags):
                bad.append("shop: 표(token)를 받는데 바꿀 곳이 없습니다. shop 을 적거나 다른 것을 주세요")
            return
        if not isinstance(shop, dict) or set(shop) - {"money", "clerk", "goods", "rooms"} or shop.get("money") not in ("token", "ore", "gas") \
                or not isinstance(shop.get("goods"), list) or not shop["goods"] or not isinstance(shop.get("rooms"), list) or not shop["rooms"]:
            bad.append("shop: {money: token|ore|gas, clerk: 비콘에 올릴 유닛, goods: [...], rooms: [...]} 로 적습니다. 상점이 없으면 null")
            return
        try:
            self.clerk = kit.errand(shop.get("clerk"), "비콘에 올릴 유닛")
            take("shop.clerk", self.clerk, "")
        except RecipeError as e:
            bad.append(f"shop.clerk: {e}")
        for i, g in enumerate(shop["goods"], 1):
            at = f"shop.goods[{i}]"
            ways = [k for k in ("gives", "draw", "promote", "call") if k in g]
            if not isinstance(g.get("name"), str) or not isinstance(g.get("cost"), int) or not 0 <= g["cost"] <= 50000 or len(ways) != 1 \
                    or set(g) - {"name", "cost", "sign", "stock", "gives", "draw", "promote", "call"}:
                bad.append(f"{at}: {{name, cost, sign, 그리고 gives | draw | promote | call 가운데 하나, stock(빼도 됨)}} 로 적습니다")
                continue
            g = {**g, "way": ways[0]}
            sign = g.get("sign")
            try:
                g["show"] = kit.find(sign or "", {**kit.ARMS, **kit.SIGNS}, "진열품")
                if any(o.get("show") == g["show"] for o in self.goods):
                    bad.append(f"{at}.sign: {sign} 을 다른 물건이 이미 씁니다. 이름은 종류마다 하나뿐이니 다른 것을 세우세요")
            except RecipeError as e:
                bad.append(f"{at}.sign: {e}")
            if g["way"] == "gives":
                bad += bag_wrong(at + ".gives", g["gives"], d["arms"])
            elif g["way"] == "draw":
                rows = g["draw"] if isinstance(g["draw"], list) else []
                if not rows or any(not isinstance(r, dict) or not isinstance(r.get("weight"), int) or r["weight"] < 1 or not (r.get("nothing") or not bag_wrong("", r.get("bag"), d["arms"])) for r in rows):
                    bad.append(f"{at}.draw: [{{weight, bag, name}} 또는 {{weight, nothing: true}}] 로 적습니다")
                elif sum(r["weight"] for r in rows) not in (2, 4, 8, 16, 32, 64):
                    bad.append(f"{at}.draw: weight 를 모두 더해 2, 4, 8, 16, 32, 64 가운데 하나여야 합니다. 지금 {sum(r['weight'] for r in rows)}")
            elif g["way"] == "promote":
                a, b = g["promote"] if isinstance(g["promote"], list) and len(g["promote"]) == 2 else ("", "")
                if a not in self.arms or b not in self.arms or not self.arms[a]["fixed"] or not self.arms[b]["fixed"]:
                    bad.append(f"{at}.promote: [바꿀 포탑, 될 포탑] 이고 둘 다 못 옮기는 포탑이어야 합니다")
                elif self.arms[b]["id"] in kit.FIXED:
                    self._tower_arm(at + ".promote", b, self.arms[a]["id"], bad)
            self.goods.append(g)
        for i, r in enumerate(shop["rooms"], 1):
            if not isinstance(r, dict) or set(r) != {"seats", "wait", "pads", "sign", "price"} or len(r["pads"]) != len(shop["goods"]) or not all(isinstance(p, int) for p in r["seats"]):
                bad.append(f"shop.rooms[{i}]: {{seats: 쓰는 자리들, wait: 표나 사는 유닛이 서는 곳, pads: 물건마다 비콘 [x, y], sign: 비콘에서 진열품까지 [dx, dy], price: 비콘에서 값을 보여 줄 미네랄까지 [dx, dy]}} 로 적습니다. pads 는 goods 와 수가 같아야 합니다")
            else:
                self.rooms.append(r)
        for p in range(1, self.people + 1):
            if sum(p in r["seats"] for r in self.rooms) != 1:
                bad.append(f"shop.rooms: {p}번 자리가 쓸 상점이 하나여야 합니다")
        if shop["money"] == "token" and not any(b and "token" in b for b in bags) and not any("token" in (r.get("bag") or {}) for g in self.goods for r in g.get("draw", [])):
            bad.append("shop.money: 표로 사는데 pay 어디에서도 표(token)를 주지 않습니다")
        if shop["money"] != "token" and any(b and "token" in b for b in bags):
            bad.append("pay: 표(token)를 주는데 shop.money 가 표가 아닙니다. 쓸 곳이 없습니다")

    # --- 뼈대 ---

    def table(self, v):
        """사람 수마다의 값. 수 하나면 모두 같다."""
        return v if isinstance(v, list) else [v] * self.people

    def per(self, at, v, bad, low=0, whole=True):
        rows = self.table(v)
        if len(rows) != self.people or any(not number(x) or x < low or whole and not isinstance(x, int) for x in rows):
            bad.append(f"{at}: 수 하나나, 1명부터 {self.people}명까지 사람 수마다의 수 {self.people}개를 적습니다. {low} 이상이어야 합니다")
            return [low] * self.people
        return rows

    def _bones(self, bad):
        d, r = self.d, self.rules
        if self.d["land"]["tileset"] == "Installation":
            bad.append("land.tileset: Installation 에는 건물을 지을 수 있는 땅이 없습니다. 다른 타일셋을 고르세요")
        if self.wide not in kit.SIZES or self.high not in kit.SIZES:
            bad.append(f"land.size: {kit.SIZES} 가운데서 고르세요")
        if len(self.seats) != self.people:
            bad.append(f"seats: 자리가 people({self.people})만큼 있어야 합니다. 지금 {len(self.seats)}")
        need = {n for t in self.towers for n in t["need"]} | ({156} if any(166 in t["need"] or 160 in t["need"] for t in self.towers) else set())
        self.need = sorted(need)
        placed = {**{n: "짓는 버튼을 열려고 미리 놓는 건물" for n in need}, **{n: "강화 건물" for u in d.get("upgrades", []) for k, v in kit.LABS.items() if v[0] == u.get("lab") for n in (v[1], kit.REQUIRED[k])}}
        if d["builder"].get("pylon") or d["land"].get("pylons"):
            placed[kit.PYLON] = "파일런"
        for i, t in enumerate(self.towers, 1):
            if t["id"] in placed and t["way"] != "crew" and not (t["way"] == "becomes" and self.arms.get(t["becomes"], {}).get("id") == t["id"]):
                bad.append(f"towers[{i}].build: {t['build']} 은 이 맵에서 {placed[t['id']]}이기도 합니다. 지은 것과 구별이 안 되니 다른 건물로 바꾸세요")
        if self.hearts and self.hearts["id"] in {*placed, *(t["id"] for t in self.towers)}:
            bad.append("rules.hearts.unit: 이 맵에서 짓거나 미리 놓는 건물입니다. 이름과 체력이 종류마다 하나뿐이니 다른 것으로 바꾸세요")
        self.hidden = [f["name"] for f in self.foes.values() if kit.stats()[f["id"]]["permanent_cloak"]]
        if self.hidden:
            self.notes.append(f"{', '.join(self.hidden)}: 늘 숨어 있는 적입니다. 컴퓨터의 시야를 받게 해서 보이고 맞게 했습니다. 게임에서 확인하세요")
        if need and not d["land"].get("shed"):
            bad.append(f"land.shed: 짓는 버튼을 열려면 {', '.join(kit.name(n) for n in self.need)} 이 있어야 합니다. 늘어놓을 네모를 적으세요")
        for i, u in enumerate(d.get("upgrades", []), 1):
            lab = next(k for k, v in kit.LABS.items() if v[0] == u["lab"])
            u["id"] = lab
            if u.setdefault("levels", 255) < 255 and not u.get("why"):
                bad.append(f"upgrades[{i}].levels: 255단계까지 열 수 있는데 {u['levels']}단계에서 막았습니다. 빼거나 why 에 까닭을 적으세요")
            if u.setdefault("start", 0) and not u.get("why"):
                bad.append(f"upgrades[{i}].start: 0단계가 아닌 {u['start']}단계에서 시작합니다. 빼거나 why 에 까닭을 적으세요. 2단계부터 찾는 건물은 저절로 놓이니 까닭이 안 됩니다")
            if u["start"] >= u["levels"]:
                bad.append(f"upgrades[{i}].start: 마지막 단계({u['levels']})보다 낮아야 합니다")
            if max(u["ore"], u["gas"]) + 255 * u["more"] > 65535:
                bad.append(f"upgrades[{i}].more: 255단계의 값이 65535 를 넘습니다. 첫 값이나 오르는 폭을 줄이세요")
            who = [k for k, a in self.arms.items() if any(g["lab"] == lab for g in a["guns"].values())]
            if not any(self.arms[k].get("plus") for k in who):
                bad.append(f"upgrades[{i}]: {u['lab']} 업그레이드를 받는 arms 가 없거나 plus 가 없습니다. 눌러도 소용없는 버튼이 됩니다")
        if d.get("upgrades") and not all("labs" in s for s in self.seats):
            bad.append("seats[].labs: 강화 건물을 세울 자리를 자리마다 적으세요")
        own = {l["seat"] for l in self.lanes if "seat" in l}
        self.apart, self.edge = bool(d["land"].get("apart")), d["land"].get("edge", 0)
        self.airy = all(f["flies"] for f in self.foes.values())
        self.sealed = self.apart or self.edge > 0 or self.airy      # 어떻게 지어도 길이 안 막히는가. 모두 날아오면 막을 길이 없다
        self.assault = r.get("assault", 0)
        if self.assault and (not self.sealed or self.assault > len(self.waves)):
            bad.append("rules.assault: 적이 모두 날아오거나 land.edge, land.apart 로 길이 안 막히는 맵에서, 웨이브 수 안에서 적습니다. 다른 맵은 처음부터 무적이 아닙니다")
        if self.apart and self.edge:
            bad.append("land.edge: land.apart 와 함께 쓰지 않습니다. 길과 짓는 땅을 나누면 띠가 필요 없습니다")
        planted = sorted({a["name"] for a in self.arms.values() if a["id"] in PLANTED})
        if self.apart and planted:
            bad.append(f"land.apart: {', '.join(planted)} 은 적이 지나가는 길 위에 짓습니다. 길과 짓는 땅을 나누면 구역 둘레를 도는 사각 디펜스가 됩니다. apart 를 빼고 길을 짓는 땅으로 까세요")
        if not self.apart and not all("wide" in l for l in self.lanes):
            bad.append("lanes[].wide: 길 위에 짓는 맵은 길의 너비를 적습니다(8~13 쯤). 길과 짓는 땅을 나누는 맵이면 land.apart 를 true 로")
        for i, l in enumerate(self.lanes, 1):
            if any(not (isinstance(p, list) and len(p) == 2 and all(map(number, p)) and 0 < p[0] < self.wide and 0 < p[1] < self.high) for p in l["path"]):
                bad.append(f"lanes[{i}].path: 맵 안의 [x, y] 를 적습니다")
            if l["loop"] and len(l["path"]) < 3:
                bad.append(f"lanes[{i}].path: 도는 길은 세 곳 넘게 적습니다")
        # 인원 보정은 적의 수만 바꾼다. 저마다 자기 길이면 앉은 사람의 길에서만 나오므로 더할 것이 없다
        o, self.together = d.get("options") or {}, r["open"] == "모두"
        curve = o.get("by_people") or list(range(1, self.people + 1))
        if len(curve) != self.people or not all(map(number, curve)) or curve[0] != 1 or curve != sorted(curve):
            bad.append(f"options.by_people: 1명부터 {self.people}명까지 {self.people}개를, 1 에서 시작해 줄어들지 않게 적습니다")
            curve = [1] * self.people
        if self.together and self.people > 1 and len(self.lanes) >= self.people and not o.get("all_lanes"):
            bad.append("rules.open: 사람마다 길이 하나씩 있으면 '자기 길' 로 하고 lanes[].seat 를 적으세요. 앉은 사람의 길에서만 적이 나옵니다. 빈 길에도 보내려면 options.all_lanes 를 true 로")
        if not self.together and "by_people" in o:
            bad.append("options.by_people: 저마다 자기 길인 맵에는 쓰지 않습니다. 앉은 사람의 길에서만 적이 나오는 것이 보정입니다")
        self.scaled = self.together and not o.get("all_lanes") and o.get("headcount", True) and self.people > 1
        self.crowd = curve if self.scaled else [curve[-1]] * self.people if self.together and not o.get("all_lanes") else [1] * self.people
        if self.people < PEOPLE and not d.get("fewer"):
            bad.append(f"people: {PEOPLE}명까지 앉을 수 있는데 {self.people}명입니다. 자리를 남기지 마세요. 길이나 방, 자리를 {PEOPLE}개로 늘리고, 꼭 적어야 하면 fewer 에 까닭을 적으세요")
        if d["aim"] > self.people:
            bad.append(f"aim: 자리 수 people({self.people}) 보다 클 수 없습니다")
        if r["open"] == "자기 길" and own != set(range(1, self.people + 1)):
            bad.append("rules.open: '자기 길' 이면 자리마다 lanes[].seat 로 자기 길이 있어야 합니다. 그래야 어느 자리에 혼자 앉아도 적이 나옵니다")
        nx = r["next"]
        if nx.get("by") not in ("시계", "다 잡으면", "먼저 되는 것") or nx["by"] != "다 잡으면" and not number(nx.get("seconds")) or nx["by"] != "시계" and not number(nx.get("rest")):
            bad.append("rules.next: {by: 시계, seconds} | {by: 다 잡으면, rest: 쉬는 초} | {by: 먼저 되는 것, seconds, rest}")
            return
        for k, f in self.foes.items():
            if not self.sealed and not f["flies"] and (not kit.guns(f["id"]).get("땅") or f["id"] in (81, 83, 103)):
                bad.append(f"foes.{k}: {f['unit']} 은 때리지 못해 길이 막히면 영영 멈춥니다. 때릴 수 있는 땅 유닛이나 나는 유닛으로 바꾸거나 land.edge 로 못 짓는 띠를 남기세요")
        self._ends(bad, own)
        self._waves(bad)
        self._options(bad)
        ways = len(self.towers) + len(self.goods) + sum(len(t.get("grow", [])) - 1 for t in self.towers if t["way"] == "grow") + len(d.get("upgrades", [])) + bool(d["pay"].get("milestones"))
        if ways < 2:
            bad.append("towers, shop, upgrades: 받은 것을 쓸 데가 하나뿐입니다. 무엇에 쓸지 고르는 것이 이 놀이의 뼈대입니다. 포탑이나 물건을 하나 더 넣으세요")
        if not any(d["pay"].get(k) for k in ("kills", "wave", "time")):
            bad.append("pay: 시작한 뒤에 받는 것이 없습니다. kills, wave, time 가운데 하나는 있어야 합니다")
        flies = any(f["flies"] for f in self.foes.values())
        grounds = any(not f["flies"] for f in self.foes.values())
        can = {side for a in self.reachable_arms() for side in self.arms[a]["guns"]}
        if flies and "하늘" not in can:
            bad.append("foes: 날아오는 적이 있는데 하늘을 쏠 수 있는 것을 얻을 길이 없습니다")
        if grounds and "땅" not in can:
            bad.append("foes: 땅으로 오는 적이 있는데 땅을 쏠 수 있는 것을 얻을 길이 없습니다")
        for key in self.arms:
            if key not in self.reachable_arms():
                bad.append(f"arms.{key}: 얻을 길이 없습니다. towers 나 shop 에 넣거나 빼세요")
        for key in self.foes:
            if not any(g["foe"] == key for w in self.waves for g in w["foes"] if isinstance(g, dict)):
                bad.append(f"foes.{key}: 어느 웨이브에도 안 나옵니다")
        lifeless = r["lose"]["by"] in ("닿으면", "쌓이면")
        for at, b in self.bags():
            if self.hearts and "lives" in b:
                bad.append(f"{at}: 목숨을 건물로 보여 주는 맵(rules.hearts)에서는 목숨을 더 줄 수 없습니다. 다른 것을 주세요")
            if lifeless and "lives" in b:
                bad.append(f"{at}: 이 맵에는 목숨이 없습니다(rules.lose.by 가 {r['lose']['by']}). 다른 것을 주세요")

    def _options(self, bad):
        """겹쳐 짓기. 건물끼리만 겹친다. 유닛인 시즈 탱크와 콜로니에서 키우는 것은 안 된다."""
        o = self.d.get("options") or {}
        self.stack, self.eud = o.get("stack"), bool(o.get("eud_stack"))
        self.share = bool(self.d["land"].get("share"))
        on = [t for t in self.towers if t["way"] == "becomes" and self.arms[t["becomes"]]["id"] in kit.FIXED]
        if self.stack is None and not self.eud and any(t["id"] in (162, 124) for t in on):
            self._eyes(bad)
        if self.stack:
            s, spot = self.stack, lambda v: isinstance(v, list) and len(v) == 2 and all(map(number, v))
            rooms = s.get("places")
            if set(s) != {"unit", "name", "places"} or not isinstance(s["name"], str) or not isinstance(rooms, list) or not rooms \
                    or any(not isinstance(r, dict) or set(r) != {"seats", "wait", "off", "on"} or not isinstance(r["seats"], list) or not all(spot(r[k]) for k in ("wait", "off", "on")) for r in rooms):
                bad.append("options.stack: {unit, name, places: [{seats, wait, off, on}]} 으로 적습니다. 시야를 끄고 켜는 비콘과 그것을 밟을 유닛입니다")
                self.stack = None
            else:
                try:
                    self.switch = kit.errand(s["unit"], "비콘을 밟을 유닛")
                except RecipeError as e:
                    bad.append(f"options.stack.unit: {e}")
                    self.switch = None
                if self.switch in {self.worker, self.clerk, *(a["id"] for a in self.arms.values()), *(f["id"] for f in self.foes.values())}:
                    bad.append(f"options.stack.unit: {s['unit']} 은 이 맵에서 이미 씁니다. 비콘만 밟는 유닛을 따로 고르세요")
                if sorted(p for r in rooms for p in r["seats"]) != list(range(1, self.people + 1)):
                    bad.append("options.stack.places[].seats: 자리마다 한 곳씩 정하세요")
                if not on or self.race == "저그":
                    bad.append("options.stack: 시야를 끄고 겹쳐 짓는 것은 건물이 그대로 서는 포토나 터렛만 됩니다. 드론은 안 보여도 찬 칸에는 못 짓습니다")
        self.lamps = [n for n in (194, 195, 196) if not self.shop or n != {"저그": 194, "테란": 195, "프로토스": 196}[self.race]][:2]      # 시야 끄는 비콘, 켜는 비콘
        if self.eud:
            if not on or self.race == "저그" or any(t["id"] != self.arms[t["becomes"]]["id"] for t in on):
                bad.append("options.eud_stack: 포토나 터렛을 바로 지어야 합니다. towers[].build 와 becomes 를 같은 건물로 적으세요. 다른 건물을 지어 바꾸면 바뀐 포탑이 안 섭니다")
            if "EUD" not in str(self.text.get("description")):
                bad.append("options.eud_stack: text.description 에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다")
            self.flat = sorted({self.arms[t["becomes"]]["id"] for t in on})
            self.free = sorted({n for n in [*self.flat, *self.need] if kit.stats()[n]["flags"] & kit.PSI})

    def _eyes(self, bad):
        """포토나 터렛을 짓는 맵인데 겹치기에 대해 아무 말이 없으면 시야 비콘을 넣는다. 원본 포토 맵과 터렛 맵에는 처음부터 있다. 저마다 자기 길에서 가까운 빈 땅에 터를 깐다."""
        import land
        taken = {self.worker, self.clerk, *(a["id"] for a in self.arms.values()), *(f["id"] for f in self.foes.values())}
        ground, full = self.d["land"], set()
        for op in ground["paint"]:
            if "box" in op and not op.get("rim"):
                l, t, r, b = (int(v) for v in op["box"])
                full |= {(x, y) for x in range(l, r) for y in range(t, b)}
            else:
                on = land.picks(op, "tile" in op)
                full |= {(x, y) for x in range(self.wide) for y in range(self.high) if on(x, y)}
        far = lambda x, y: min(land.away(x, y, l["path"]) - l.get("wide", 3) / 2 for l in self.lanes)
        free = [(x, y) for y in range(4, self.high - 5, 2) for x in range(8, self.wide - 8, 2)
                if min(far(x - 4, y), far(x + 4, y)) > 10 and not any((i, j) in full for j in range(y - 3, y + 3) for i in range(x - 8, x + 8))]
        places = []
        for p in range(1, self.people + 1):
            home = next((l["path"] for l in self.lanes if l.get("seat") == p), None)
            near = lambda s: land.away(*s, home) if home else math.dist(s, self.seats[p - 1]["at"])
            rest = [s for s in free if all(abs(s[0] - r["wait"][0]) >= 16 or abs(s[1] - r["wait"][1]) >= 6 for r in places)]
            if rest:
                x, y = min(rest, key=lambda s: (round(near(s)), math.dist(s, self.seats[p - 1]["at"])))
                places.append({"seats": [p], "wait": [x, y], "off": [x - 4, y], "on": [x + 4, y]})
                ground["paint"].append({"tile": FLOOR[ground["tileset"]], "box": [x - 7, y - 2, x + 7, y + 2], "note": "시야 스위치"})
            elif places:                   # 따로 둘 땅이 없으면 가까운 것을 함께 쓴다
                min(places, key=lambda r: near(r["wait"]))["seats"].append(p)
        unit = next((k for k, n in kit.CLERKS.items() if n not in taken), None)
        if not places or not unit:
            bad.append("options.stack: 포토와 터렛 맵에는 시야 끄기와 켜기 비콘이 들어갑니다. 둘 빈 땅(가로 16칸, 세로 6칸, 길에서 10칸 밖)이 없습니다. 땅을 비우거나 자리를 직접 적으세요")
            return
        self.stack = {"unit": unit, "name": EYES["name"], "places": places}
        for k in ("off_pad", "on_pad", "eyes_off", "eyes_on"):
            self.text.setdefault(k, EYES[k])
        if "시야" not in self.text.get("objectives", "시야") and self.text["objectives"].count("\n") + 1 + EYES["how"].count("\n") <= TEXT["objectives"][2]:
            self.text["objectives"] += EYES["how"].replace("{tower}", next(t["name"] for t in self.towers if t["id"] in (162, 124)))
        self.notes.append(f"시야 끄기와 켜기 비콘을 저절로 넣었습니다(쓸 유닛 {unit}). 자리와 글을 직접 정하려면 options.stack 과 text.eyes_off 등을 적으세요")

    def bags(self):
        d, out = self.d, []
        out += [("pay.start", d["pay"]["start"]), ("pay.wave", d["pay"].get("wave") or {}), ("pay.kills.gives", (d["pay"].get("kills") or {}).get("gives", {})),
                ("pay.time.gives", (d["pay"].get("time") or {}).get("gives", {}))]
        out += [(f"pay.milestones[{i}]", m["gives"]) for i, m in enumerate(d["pay"].get("milestones", []), 1)]
        out += [(f"foes.{k}.gives", f.get("gives") or {}) for k, f in self.foes.items()]
        for i, g in enumerate(self.goods, 1):
            out += [(f"shop.goods[{i}]", b) for b in ([g["gives"]] if g["way"] == "gives" else [r.get("bag") or {} for r in g["draw"]] if g["way"] == "draw" else [])]
        out += [(f"towers[{i}].roll", r.get("bag") or {}) for i, t in enumerate(self.towers, 1) for r in t.get("roll", [])]
        return out

    def reachable_arms(self):
        out = {k for _at, b in self.bags() for k in b if k in self.arms}
        for t in self.towers:
            out |= {t["becomes"]} if t["way"] == "becomes" else {r["arm"] for r in t["roll"] if "arm" in r} if t["way"] == "roll" else {g["arm"] for g in t["grow"]} if t["way"] == "grow" else {t["crew"]["arm"]}
        return out | {g["promote"][1] for g in self.goods if g["way"] == "promote"}

    def _ends(self, bad, own):
        lose, win = self.rules["lose"], self.rules["win"]
        by, who = lose.get("by"), lose.get("who")
        if by not in ("닿으면", "목숨", "쌓이면", "시간 안에") or who not in ("다 함께", "저마다") or set(lose) - {"by", "who", "count", "back", "last"}:
            bad.append("rules.lose: {by: 닿으면|목숨|쌓이면|시간 안에, who: 다 함께|저마다, count, back, last} 으로 적습니다")
            return
        loops = {l["loop"] for l in self.lanes}
        if by in ("닿으면", "목숨") and True in loops:
            bad.append(f"rules.lose.by: '{by}' 이면 길에 끝이 있어야 합니다. 도는 길은 '쌓이면' 이나 '시간 안에' 로 지게 하세요")
        if by == "쌓이면" and False in loops:
            bad.append("rules.lose.by: '쌓이면' 은 도는 길(loop: true)에서만 됩니다. 끝이 있는 길은 적이 끝에 뭉쳐 섭니다")
        if who == "저마다" and (own != set(range(1, self.people + 1)) or self.rules["open"] != "자기 길"):
            bad.append("rules.lose.who: '저마다' 지려면 자리마다 자기 길(lanes[].seat)이 있고 rules.open 이 '자기 길' 이어야 합니다")
        if by == "시간 안에" and self.rules["next"]["by"] != "시계":
            bad.append("rules.lose.by: '시간 안에' 는 rules.next.by 가 '시계' 일 때만 됩니다. 시계가 끝날 때 남은 적이 목숨을 깎습니다")
        self.late = lose.get("last") if by == "쌓이면" and win.get("by") in ("웨이브", "보스") else None
        if by == "쌓이면" and win.get("by") in ("웨이브", "보스") and not (number(self.late) and self.late >= 30):
            bad.append("rules.lose.last: 마지막 웨이브를 몇 초 안에 다 잡아야 하는지 적으세요(30 넘게). 도는 길에서 마지막 한 마리만 남으면 한도까지 안 쌓여 승패가 안 날 수 있습니다")
        part = lambda n: [max(1, round(n * c / self.crowd[-1])) for c in self.crowd] if isinstance(n, int) else [1] * self.people      # 적의 수로 세는 조건은 적이 느는 만큼 함께 는다
        self.limit = [1] * self.people if by == "닿으면" else part(lose.get("count")) if by == "쌓이면" else [lose.get("count")] * self.people
        if by != "닿으면" and not (isinstance(lose.get("count"), int) and lose["count"] >= 1):
            bad.append("rules.lose.count: 목숨이나 한도를 수 하나로 적으세요. 목숨은 몇 명이 하든 같고, 쌓이는 한도는 가득 찼을 때의 수입니다")
            self.limit = [1] * self.people
        if by == "목숨" and lose.get("back") and any(l["loop"] for l in self.lanes):
            bad.append("rules.lose.back: 끝이 있는 길에서만 씁니다")
        w = win.get("by")
        if w not in ("웨이브", "시간", "수", "보스") or set(win) - {"by", "seconds", "count", "foe"}:
            bad.append("rules.win: {by: 웨이브} | {by: 시간, seconds} | {by: 수, count} | {by: 보스, foe} 로 적습니다")
            return
        if w == "시간" and not number(win.get("seconds")):
            bad.append("rules.win.seconds: 몇 초를 버티면 이기는지 적으세요")
        self.goal = None
        if w == "수":
            self.goal = part(win.get("count"))
            if not isinstance(win.get("count"), int) or win["count"] < 1:
                bad.append("rules.win.count: 가득 찼을 때 잡아야 할 수를 적으세요")
        if w == "보스" and (win.get("foe") not in self.foes or not self.foes[win["foe"]]["boss"]):
            bad.append("rules.win.foe: boss: true 인 적의 이름표를 적으세요")
        if self.rules["board"] == "목숨" and by in ("닿으면", "쌓이면"):
            bad.append("rules.board: 이 맵에는 목숨이 없습니다. '잡은 수' 나 '없음' 으로 하세요")

    def _waves(self, bad):
        nx = self.rules["next"]
        for i, w in enumerate(self.waves, 1):
            longest = 0
            for j, g in enumerate(w["foes"], 1):
                at = f"waves[{i}].foes[{j}]"
                if not isinstance(g, dict) or g.get("foe") not in self.foes or set(g) - {"foe", "count", "batch", "gap", "after", "hp", "lanes", "same"} \
                        or any(not isinstance(g.get(k), int) or g[k] < 1 for k in ("count", "batch")) or any(not number(g.get(k)) or g[k] < 0 for k in ("gap", "after")):
                    bad.append(f"{at}: foe(foes 의 이름표), count, batch, gap, after 를 적습니다. hp(%)와 lanes 는 빼도 됩니다")
                    continue
                if g["batch"] > 12:
                    bad.append(f"{at}.batch: 한 번에 12마리까지입니다. 좁은 곳에 한꺼번에 나오면 나머지는 안 나옵니다")
                if not isinstance(g.get("hp", 100), int) or not 1 <= g.get("hp", 100) <= 100:
                    bad.append(f"{at}.hp: 1~100(%) 입니다")
                if any(n not in range(1, len(self.lanes) + 1) for n in g.get("lanes", [1])):
                    bad.append(f"{at}.lanes: 길 번호는 1~{len(self.lanes)} 입니다")
                if g["gap"] < .25 and g["count"] > g["batch"]:
                    bad.append(f"{at}.gap: 0.25초보다 짧으면 앞의 적이 비키기 전에 나옵니다")
                longest = max(longest, g["after"] + math.ceil(g["count"] / g["batch"]) * g["gap"])
            if nx["by"] != "다 잡으면" and longest > self.gap(i):
                bad.append(f"waves[{i}]: 적이 다 나오는 데 {longest:.0f}초가 걸리는데 다음 웨이브까지는 {self.gap(i):.0f}초입니다. gap 을 줄이거나 seconds 를 늘리세요")
        rates = {g.get("hp", 100) for w in self.waves for g in w["foes"] if isinstance(g, dict)}
        self.slots = {hp: n for n, hp in enumerate(sorted(r for r in rates if isinstance(r, int)), 1)}
        for i, w in enumerate(self.waves, 1):              # 사람 수만큼 불어난 보스는 보상도 그만큼 불어나고, 하나만 잡아도 이긴다
            for j, g in enumerate(w["foes"], 1):
                if isinstance(g, dict) and g.get("foe") in self.foes and self.foes[g["foe"]]["boss"] and max(self.crowd) >= 1.5 and not g.get("same") and (self.foes[g["foe"]].get("gives") or self.rules["win"].get("foe") == g["foe"]):
                    bad.append(f"waves[{i}].foes[{j}]: 사람이 늘면 보스가 {max(self.crowd):g}마리까지 나옵니다. 보상이 있거나 잡으면 이기는 보스는 same: true 로 하나만 나오게 하고, 함께 나오는 부하로 맞추세요")
                if isinstance(g, dict) and not g.get("same") and g["batch"] * max(self.crowd) > 20:
                    bad.append(f"waves[{i}].foes[{j}].batch: 가득 차면 한 번에 {g['batch'] * max(self.crowd):g}마리가 나옵니다. 20마리까지만 되니 batch 를 줄이고 count 나 gap 으로 맞추세요")
        if len(self.slots) > 60:
            bad.append("waves[].foes[].hp: 서로 다른 체력(%)은 60가지까지입니다. 숫자를 몇 가지로 모으세요")
        win = self.rules["win"]
        if win.get("by") == "보스" and win.get("foe") in self.foes and not any(isinstance(g, dict) and g.get("foe") == win["foe"] for g in self.waves[-1]["foes"]):
            bad.append("rules.win: 이기는 보스는 마지막 웨이브에 나와야 합니다. 그 뒤로도 웨이브가 남으면 언제 끝나는지 헷갈립니다")

    def gap(self, wave):
        """이 웨이브에서 다음 웨이브까지의 초."""
        return self.waves[wave - 1].get("seconds", self.rules["next"].get("seconds", 0))

    def smash(self, f):
        """이 적이 포탑을 때리는 한 발의 피해. 길이 안 막히는 맵과 날아가는 적은 1 이다(때릴 일이 없다)."""
        gun = kit.guns(f["id"]).get("땅")
        fights = self.assault and any(self.foes.get(g["foe"]) is f for w in self.waves[self.assault - 1:] for g in w["foes"])
        if (self.sealed or f["flies"]) and not fights or not gun:
            return 1
        seconds = self.rules.get("smash", 10)
        return max(1, math.ceil(TOUGH * gun["every"] / seconds / gun["hits"] / kit.SIZE_FACTOR.get(gun["type"], (1, 1, 1))[2]))

    def pulse(self, g, heads, beat, crowd=None):
        """이 무리가 heads 명일 때 beat 번째(0~3 이 되풀이된다)에 나오는 수. 배수의 끝수는 네 번에 나눠 맞춘다."""
        x = g["batch"] if g.get("same") else round(g["batch"] * (crowd or self.crowd)[heads - 1] * 4) / 4
        return max(1, int((beat + 1) * x) - int(beat * x))

    def horde(self, g, heads, crowd=None):
        """이 무리가 길 하나에 나오는 모두."""
        return sum(self.pulse(g, heads, k % 4, crowd) for k in range(math.ceil(g["count"] / g["batch"])))

    @property
    def revives(self):
        """일꾼이 다 죽으면 하나를 다시 주나. 드론은 포탑으로 바뀌어 없어지는 것이 규칙이라 안 준다. 모두 무적인 맵은 죽을 일이 없다."""
        return self.race != "저그" and (not self.sealed or bool(self.assault))

    def slot_groups(self):
        return max(len(w["foes"]) for w in self.waves)

    def repeats(self):
        """웨이브가 다 나와도 끝이 아닌 이기는 법이면 마지막 웨이브가 되풀이된다."""
        return self.rules["win"]["by"] in ("시간", "수")

    # --- 글 ---

    def wants(self):
        """이 설계에서 쓰이는 글의 때."""
        d, r = self.d, self.rules
        lives = r["lose"]["by"] in ("목숨", "시간 안에")
        nothing = any(x.get("nothing") for g in self.goods for x in g.get("draw", [])) or any(x.get("nothing") for t in self.towers for x in t.get("roll", []))
        return {None, *(["last"] if not self.repeats() and len(self.waves) > 1 else []), *(["paid"] if d["pay"].get("kills") else []), *(["boss"] if any(f["boss"] for f in self.foes.values()) else []),
                *(["leak"] if lives else []), *(["eyes"] if self.stack else []), *(["worker"] if self.revives else []), *(["hero"] if d["pay"].get("milestones") else []), *(["low"] if lives and max(self.limit) > 3 else []), *(["stack"] if r["lose"]["by"] == "쌓이면" else []),
                *(["shop"] if self.shop else []), *(["stock"] if any(g.get("stock") for g in self.goods) else []), *(["roll"] if any(g["way"] == "draw" for g in self.goods) or any(t["way"] == "roll" for t in self.towers) else []),
                *(["nothing"] if nothing else []), *(["own"] if r["lose"]["who"] == "저마다" else []), *(["board"] if r["board"] != "없음" else [])}

    def _letters(self):
        bad, t, need = [], self.text, self.wants()
        for key in t:
            if key not in TEXT and not key.startswith("_"):
                bad.append(f"text.{key}: 모르는 칸입니다")
        rows = []
        for key, (when, width, lines, need_when) in TEXT.items():
            v = t.get(key)
            if not v:
                if need_when in need:
                    bad.append(f"text.{key} 가 비었습니다: {when}")
                continue
            for part in v if isinstance(v, list) else [v]:
                rows.append((f"text.{key}", key, part, width, lines))
        rows += [(f"waves[{i}].say", "say", w["say"], 46, 2) for i, w in enumerate(self.waves, 1) if w.get("say")]
        for at, key, part, width, lines in rows:
            if not isinstance(part, str) or not part.strip():
                bad.append(f"{at}: 글이 비었습니다")
                continue
            plain = re.sub(r"\$\{prices\}", "", TAG.sub("", part)).split("\n")
            if len(plain) > lines or any(len(x) > width for x in plain):
                bad.append(f"{at} 가 너무 깁니다. {width}자씩 {lines}줄까지입니다: {max(plain, key=len)[:30]}")
            tags = re.findall(r"(?<!\$)\{([^}]*)\}", part)
            if any(x not in COLORS for x in tags):
                bad.append(f"{at}: 모르는 색입니다. {', '.join('{' + c + '}' for c in COLORS)} 만 씁니다")
            if re.search(r"[\x01-\x09\x0b-\x1f]", part):
                bad.append(f"{at}: 색 코드를 직접 넣지 말고 {{노랑}} 처럼 적으세요")
            if key in PLAIN and tags:
                bad.append(f"{at}: 이 화면에서는 색이 다르게 나옵니다. 색을 빼세요")
            if key == "objectives" and not {"노랑", "초록", "빨강"} <= set(tags):
                bad.append(f"{at}: 제목은 {{노랑}}, 이기는 조건은 {{초록}}, 지는 조건은 {{빨강}} 으로 띄우세요")
            if len(set(tags) - {"기본"}) > (4 if key == "objectives" else 3):
                bad.append(f"{at}: 한 글에 색은 세 가지까지입니다")
            if key not in PLAIN and key in ("wave", "last", "leak", "low", "piling", "poor", "victory", "defeat", "out", "boss_dead", "paid", "got", "nothing", "worker_back", "hero") and not set(tags) - {"기본"}:
                bad.append(f"{at}: 알리는 글인데 색이 없습니다. 노랑(할 일), 빨강(경고, 패배), 초록(획득, 승리) 가운데 하나를 쓰세요")
            if re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로", part):
                bad.append(f"{at}: '을(를)' 같은 말을 화면에 내지 마세요. 조사가 없어도 되게 고쳐 쓰세요")
            if '"' in part:
                bad.append(f"{at}: 큰따옴표는 쓸 수 없습니다")
        if self.shop and "${prices}" not in t.get("objectives", ""):
            bad.append("text.objectives: ${prices} 를 넣으세요. 사기 전에 값을 볼 곳이 있어야 합니다")
        if not (isinstance(t.get("forces"), list) and len(t["forces"]) == 2 and len(set(t["forces"])) == 2):
            bad.append("text.forces: 서로 다른 이름 두 개를 적습니다")
        for at, n in [("builder.name", self.d["builder"]["name"])] + [(f"towers[{i}].name", x["name"]) for i, x in enumerate(self.towers, 1)] \
                + [(f"arms.{k}.name", a["name"]) for k, a in self.arms.items()] + [(f"foes.{k}.name", f["name"]) for k, f in self.foes.items()] + [(f"shop.goods[{i}].name", g["name"]) for i, g in enumerate(self.goods, 1)]:
            if not n.strip() or len(n) > 16 or '"' in n or TAG.search(n):
                bad.append(f"{at}: 이름은 색 없이 16자까지입니다")
        try:
            for at, _k, part, *_ in rows:
                if isinstance(part, str):
                    self.fill(part, wave=1, foes="", foe="", left=1, name="", price="")
        except RecipeError as e:
            bad.append(f"{at}: {e}")
        return bad

    def price(self, cost):
        if not self.shop:
            return str(cost)
        kind = {"token": self.text.get("token", ""), "ore": "미네랄", "gas": "가스"}[self.shop["money"]]
        return "공짜" if not cost else f"{kind} {cost}"

    def fill(self, text, **more):
        """${...} 를 채우고 {노랑} 을 색 코드로 바꾼다."""
        r = self.rules
        every = (self.d["pay"].get("kills") or {}).get("every", "")
        values = {"waves": len(self.waves), "worker": self.d["builder"]["name"], "every": every, "ready": round(r["ready"] / kit.CLOCK), "kills": "", "limit": self.limit[0] if len(set(self.limit)) == 1 else f"{self.limit[0]}~{self.limit[-1]}", "people": self.people, "levels": max((u["levels"] for u in self.d.get("upgrades", [])), default=255), **more}

        def swap(m):
            if m[1] == "prices":
                line = self.text["price_line"]
                return "\n".join(self.fill(line, name=g["name"], price=self.price(g["cost"])) for g in self.goods)
            if m[1] not in values:
                raise RecipeError(f"모르는 자리표시입니다: ${{{m[1]}}}. 쓸 수 있는 것: {', '.join(values)}")
            return str(values[m[1]])
        text = re.sub(r"\$\{([^}]+)\}", swap, text)
        return TAG.sub(lambda m: chr(COLORS[m[1]]), text)

    def line(self, text, **more):
        """트리거에 넣을 글."""
        return re.sub(r"[\x01-\x09\x0b-\x1f]", lambda m: f"\\x{ord(m[0]):02X}", self.fill(text, **more)).replace("\n", "\\r\\n")


# --- 닮았는지 ---

def shape(path, loop):
    """길의 모양만 남긴다: 같은 간격 24점, 가운데를 맞추고 크기를 1 로."""
    pts = [*path, path[0]] if loop else path
    legs = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    total, out = sum(legs) or 1, []
    for k in range(24):
        at = total * k / 23
        for (a, b), leg in zip(zip(pts, pts[1:]), legs):
            if at <= leg or (a, b) == (pts[-2], pts[-1]):
                f = min(1, at / leg) if leg else 0
                out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
                break
            at -= leg
    cx, cy = (sum(p[i] for p in out) / len(out) for i in (0, 1))
    size = max(max(abs(x - cx), abs(y - cy)) for x, y in out) or 1
    return [((x - cx) / size, (y - cy) / size) for x, y in out]


def turned(line):
    for f in (lambda x, y: (x, y), lambda x, y: (-x, y), lambda x, y: (x, -y), lambda x, y: (-x, -y), lambda x, y: (y, x), lambda x, y: (-y, x), lambda x, y: (y, -x), lambda x, y: (-y, -x)):
        got = [f(*p) for p in line]
        yield got
        yield got[::-1]


def kin(a, b):
    """두 설계가 닮은 곳: {무엇: 까닭}. 뒤집거나 돌린 길도 같은 것으로 본다."""
    out = {}
    rule = lambda d: (d["rules"]["lose"].get("by"), d["rules"]["lose"].get("who"), d["rules"]["win"].get("by"), d["rules"]["next"].get("by"), d["rules"]["open"] == "자기 길", any(f.get("boss") for f in d["foes"].values()))
    same = sum(x == y for x, y in zip(rule(a), rule(b)))
    if same >= 5:
        out["진행"] = "이기고 지는 법과 흐름이 거의 같습니다"
    ls = [[shape(l["path"], l["loop"]) for l in d["lanes"]] for d in (a, b)]
    near = lambda p, q: min(sum(math.dist(u, v) for u, v in zip(p, t)) / 24 for t in turned(q)) < .18
    if len(ls[0]) == len(ls[1]) and sum(any(near(p, q) for q in ls[1]) for p in ls[0]) * 2 > len(ls[0]):
        out["길"] = "길의 수와 모양이 거의 같습니다"
    tw = lambda d: {(t["build"], next((k for k in ("becomes", "roll", "grow", "crew") if k in t), "")) for t in d["towers"]}
    good = lambda d: {(tuple(sorted(g.get("gives", {}))), "draw" in g, "promote" in g, g.get("cost")) for g in (d["shop"] or {}).get("goods", [])}
    if tw(a) == tw(b) and (good(a) == good(b) or len(good(a) & good(b)) * 2 >= max(1, len(good(a) | good(b)))):
        out["살림"] = "짓는 것과 파는 것이 거의 같습니다"
    seq = lambda d: [tuple((d["foes"][g["foe"]]["unit"], g["count"]) for g in w["foes"]) for w in d["waves"]]
    x, y = seq(a), seq(b)
    if sum(p == q for p, q in zip(x, y)) * 2 >= max(len(x), len(y)):
        out["웨이브"] = "절반이 넘는 웨이브가 같은 적, 같은 수입니다"
    words = lambda d: {s for v in d["text"].values() for s in (v if isinstance(v, list) else [v]) if isinstance(s, str) and len(s) > 12}
    if len(words(a) & words(b)) * 3 >= max(1, len(words(a))):
        out["글"] = "글이 셋에 하나 넘게 똑같습니다"
    return out


def twins(data, others):
    """다른 설계와 너무 닮았으면 그 까닭들. others 는 {이름: 설계}."""
    bad = []
    if data.get("like"):
        return bad
    for who, other in others.items():
        if other == data:
            continue
        got = kin(data, other)
        if len(got) >= 3 or "글" in got and len(got) >= 2:
            bad.append(f"{who} 와 닮았습니다({', '.join(got)}). " + " ".join(got.values()) + ". 일부러 비슷하게 하는 것이면 like 칸에 사용자가 한 말을 적으세요")
    return bad


def tables():
    rows = ["| 칸 | 꼭 | 폭 | 뜻 |", "|---|---|---|---|"]
    show = lambda rule: "" if rule is None else ", ".join(rule) if isinstance(rule[0], str) else f"{rule[0]}~{rule[1]}"
    rows += [f"| `{p}` | {'-' if free else '꼭'} | {show(rule)} | {why.replace('|', ' / ')} |" for p, free, _k, rule, why in FORM]
    rows += ["", "| 글 칸 | 길이 | 언제 |", "|---|---|---|"]
    rows += [f"| `text.{k}` | {w}자 x {n}줄 | {when}{' (쓸 때만)' if need else ''} |" for k, (when, w, n, need) in TEXT.items()]
    return "\n".join(rows)
