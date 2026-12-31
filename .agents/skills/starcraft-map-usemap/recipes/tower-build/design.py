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

LEVELS = {"아주 쉬움": (.0, .25), "쉬움": (.2, .45), "보통": (.4, .65), "어려움": (.6, .85), "아주 어려움": (.8, 1.01)}
PEOPLE = 7                         # 컴퓨터 한 자리(Player 8)는 늘 있어야 한다
BAG = "ore 미네랄, gas 가스, token 표, worker 일꾼, lives 목숨, 또는 arms 의 이름표"

# (칸, 빼도 되나, 종류, 폭, 뜻). [] 는 목록의 한 줄, * 는 설계가 짓는 이름표
FORM = [
    ("concept", 0, "word", None, "한 문장. 어디에서 무엇을 어떻게 막는가. 맵에는 안 들어간다"),
    ("worries", 0, "list", (2, 4), "플레이어가 계속 할 고민 2~4개. 맵에는 안 들어간다"),
    ("difficulty", 0, "word", list(LEVELS), "난이도. 모의가 이 난이도에 맞는지 본다"),
    ("like", 1, "word", None, "사용자가 다른 맵과 비슷하게 해 달라고 했을 때만 그 말을 적는다. 닮은 맵을 거절하지 않는다"),
    ("people", 0, "int", (1, PEOPLE), "사람 자리 수. 혼자 앉아도 끝까지 된다"),
    ("aim", 0, "int", (1, PEOPLE), "난이도를 맞출 인원. 적의 수, 시작 일꾼, 목숨은 몇 명이 하든 같다. 이보다 적으면 그만큼 어렵고 많으면 쉽다"),
    ("land", 0, "dict", None, "땅"),
    ("land.size", 0, "list", (2, 2), "[가로, 세로] 타일. 64·96·128·192·256"),
    ("land.tileset", 0, "word", kit.TILESETS, "타일셋. Installation 에는 지을 수 있는 땅이 없어 거절한다"),
    ("land.base", 0, "word", None, "맨 처음 온통 까는 지형"),
    ("land.seed", 0, "int", (0, 10 ** 6), "무늬를 고르는 수"),
    ("land.paint", 0, "list", (1, 400), "차례로 칠할 것. 아래 '땅 칠하기' 표"),
    ("land.doodads", 0, "int", (0, 400), "빈 땅에 흩을 나무와 바위 수. 0 이면 없음"),
    ("land.creep", 1, "list", (1, 200), "저그만: 처음부터 크립을 깔아 주는 콜로니의 자리 [x, y](2x2 건물의 가운데, 정수)"),
    ("land.pylons", 1, "list", (1, 60), "프로토스만: 처음부터 있는 파일런 [x, y, 자리 번호]"),
    ("land.shed", 1, "list", (4, 4), "버튼을 열어 주는 건물을 늘어놓을 곳 [왼, 위, 오른, 아래]. 필요한 건물이 있을 때만"),
    ("land.see", 1, "list", (1, 60), "처음부터 밝힐 곳 [x, y]. 빼면 자기 길과 상점만 밝힌다"),
    ("land.share", 1, "bool", None, "true 면 같은 편이 보는 곳도 함께 보인다. 길을 함께 막는 맵에서 켠다. 빼면 자기가 보는 곳만"),
    ("land.decor", 1, "list", (0, 200), "무적으로 세워 두는 장식 [유닛, x, y]"),
    ("seats", 0, "list", (1, PEOPLE), "자리마다 한 줄"),
    ("seats[].at", 0, "spot", None, "일꾼이 나오고 시작하는 자리"),
    ("seats[].labs", 1, "spot", None, "강화 건물 줄의 왼쪽 위. upgrades 가 있을 때만"),
    ("lanes", 0, "list", (1, 8), "적이 걷는 길"),
    ("lanes[].path", 0, "list", (2, 24), "꺾이는 곳 [x, y] 을 나오는 곳부터 차례로"),
    ("lanes[].loop", 0, "bool", None, "true 면 끝에서 첫 자리로 돌아가 계속 돈다"),
    ("lanes[].seat", 1, "int", (1, PEOPLE), "이 길이 한 사람의 몫일 때 그 자리 번호"),
    ("lanes[].zone", 1, "list", (4, 4), "이 길의 적을 세는 네모 [왼, 위, 오른, 아래]. 빼면 길을 감싸는 네모"),
    ("builder", 0, "dict", None, "일꾼"),
    ("builder.race", 0, "word", list(kit.RACES), "종족. 저그는 일꾼 하나가 포탑 하나로 바뀌고, 테란과 프로토스는 돈으로 짓는다"),
    ("builder.name", 0, "word", None, "일꾼 이름"),
    ("builder.start", 0, "int", (1, 40), "처음 받는 일꾼 수"),
    ("builder.pylon", 1, "dict", None, "프로토스만: 파일런의 name, ore, gas, seconds"),
    ("towers", 0, "list", (1, 6), "일꾼이 짓는 것"),
    ("towers[].build", 0, "word", list(kit.BUILDS), "짓는 건물"),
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
    ("upgrades[].levels", 0, "int", (1, 252), "단계 수"),
    ("pay", 0, "dict", None, "받는 것"),
    ("pay.start", 0, "bag", None, "처음 받는 것"),
    ("pay.kills", 1, "dict", None, "잡은 만큼 받는 것"),
    ("pay.kills.every", 0, "int", (1, 200), "몇 마리마다"),
    ("pay.kills.who", 0, "word", ["잡은 사람", "다 함께"], "다 함께면 모두의 수를 합쳐 모두가 받는다"),
    ("pay.kills.gives", 0, "bag", None, "받는 것"),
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
    ("waves[].foes", 0, "list", (1, 4), "{foe, count 길마다 마릿수, batch 한 번에 나오는 수, gap 나오는 간격(초), after 시작하고 몇 초 뒤, hp 체력 %(빼면 100), lanes 나올 길 번호(빼면 모두), same: true 면 by_people.crowd 를 켜도 수가 그대로}"),
    ("waves[].seconds", 1, "num", (5, 600), "이 웨이브만 다음 웨이브까지의 시간을 다르게 할 때"),
    ("waves[].say", 1, "word", None, "시작할 때 덧붙이는 글"),
    ("rules", 0, "dict", None, "이기고 지는 법, 흐름"),
    ("rules.ready", 0, "num", (5, 300), "첫 웨이브까지의 초"),
    ("rules.next", 0, "dict", None, "다음 웨이브: {by: 시계|다 잡으면|먼저 되는 것, seconds, rest}"),
    ("rules.open", 0, "word", ["모두", "자기 길"], "적이 나오는 길. '모두' 면 몇 명이든 모든 길, '자기 길' 이면 lanes[].seat 의 사람이 앉은 길에만"),
    ("rules.lose", 0, "dict", None, "지는 법: {by: 닿으면|목숨|쌓이면|시간 안에, who: 다 함께|저마다, count 목숨이나 한도, back 놓친 적이 처음으로 돌아가나, last 쌓이면 지는 맵에서 마지막 웨이브를 다 잡아야 하는 초}"),
    ("rules.win", 0, "dict", None, "이기는 법: {by: 웨이브|시간|수|보스, seconds, count, foe}"),
    ("rules.board", 0, "word", ["목숨", "잡은 수", "없음"], "오른쪽 위 순위판"),
    ("options", 1, "dict", None, "선택 항목. 사용자가 원할 때만"),
    ("options.stack", 1, "dict", None, "겹쳐 짓는 자리(EUD 없음): {spots: 2x2 건물의 가운데 [x, y] 들, layers: 한 자리에 겹칠 수 2~8, name: 표시 건물의 이름}"),
    ("options.by_people", 1, "dict", None, "인원 보정. 사용자가 분명히 바랄 때만 켠다. 사람 수마다의 값 [1명일 때, ...] 을 적은 것만 걸린다: open 여는 길의 수, crowd 한 번에 나오는 수의 배수, tough 적 체력 %, boss same 인 무리의 체력 %, count 목숨이나 한도, goal 이기는 수"),
    ("options.eud_stack", 1, "bool", None, "EUD 로 건물 자리를 한 칸으로 줄여 아무 데나 겹쳐 짓는다. 맵 소개에 EUD 를 쓴다고 적는다"),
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
    "leak": ("적을 놓쳤을 때", 46, 2, "leak"), "low": ("목숨이 ${left} 남았을 때", 46, 2, "low"), "piling": ("적이 많이 쌓였을 때 ${left} 는 한도", 46, 2, "stack"),
    "poor": ("값이 모자랄 때 ${name} ${price}", 46, 2, "shop"), "bought": ("샀을 때 ${name}", 46, 2, "shop"), "sold_out": ("다 팔렸을 때", 46, 2, "stock"),
    "crowded": ("나올 자리가 꽉 찼을 때", 46, 2, "shop"), "got": ("랜덤으로 나왔을 때 ${name}", 46, 2, "roll"), "nothing": ("꽝", 46, 2, "nothing"),
    "out": ("나만 졌을 때", 46, 2, "own"), "victory": ("이겼을 때", 46, 2, None), "defeat": ("졌을 때 ${wave}", 46, 2, None),
    "price_line": ("값 목록의 한 줄 ${name} ${price}", 46, 1, None), "board": ("순위판 제목", 14, 1, "board"),
    "price_tag": ("값을 보여 주는 미네랄의 이름. 누르면 남은 양이 값이다", 14, 1, "shop"),
    "token": ("표로 받는 유닛의 이름, 또는 비콘에 올릴 유닛의 이름", 14, 1, "shop"), "pad": ("비콘의 이름", 14, 1, "shop"),
}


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
        self.people, self.wide, self.high = d["people"], *d["land"]["size"]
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
                n = kit.find(a["unit"], kit.ARMS, "쏘는 유닛", kit.NO_ARMS)
                if n in kit.NO_ARMS:
                    raise RecipeError(f"'{a['unit']}' 은 쓸 수 없습니다. {kit.NO_ARMS[n]}")
                g = kit.guns(n)
                if not g:
                    raise RecipeError(f"'{a['unit']}' 은 공격하지 못합니다")
                take(f"arms.{key}", n, "")
                self.arms[key] = {**a, "id": n, "guns": g, "fixed": n in kit.FIXED or n == kit.SIEGE}
            except RecipeError as e:
                bad.append(f"arms.{key}: {e}")
        for key, f in d["foes"].items():
            try:
                n = kit.find(f["unit"], kit.FOES, "길을 걷는 적", kit.NO_FOES)
                pace = next((v for v in kit.FOES.values() if v[0] == n), None)
                if not pace:
                    raise RecipeError(f"'{f['unit']}' 은 길을 걷는 적 목록에 없습니다. --list-units 로 보세요")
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
            at, b = f"towers[{i}]", kit.BUILDS[t["build"]]
            if b["race"] != self.race:
                bad.append(f"{at}.build: {t['build']} 은 {b['race']} 일꾼이 짓습니다. builder.race 는 {self.race} 입니다")
            if any(o["build"] == t["build"] for o in d["towers"][:i - 1]):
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
                if not any(self.arms.get(r.get("arm"), {}).get("fixed") for r in t["roll"] if isinstance(r, dict)):
                    bad.append(f"{at}.roll: 못 옮기는 포탑이 하나도 없습니다. 자리를 고르는 까닭이 사라집니다")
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
        if self.race == "프로토스":
            p = d["builder"].get("pylon")
            if not p and not d["land"].get("pylons"):
                bad.append("builder.pylon: 포토는 파일런 힘이 있어야 돌아갑니다. 파일런의 name, ore, gas, seconds 를 적거나 land.pylons 로 미리 놓으세요")
            if p and not (isinstance(p.get("name"), str) and all(number(p.get(k)) for k in ("ore", "gas", "seconds"))):
                bad.append("builder.pylon: name, ore, gas, seconds 를 모두 적습니다")
        elif d["builder"].get("pylon") or d["land"].get("pylons"):
            bad.append("builder.pylon, land.pylons: 프로토스만 씁니다")
        if self.race == "저그" and not d["land"].get("creep"):
            bad.append("land.creep: 콜로니는 크립 위에만 지을 수 있습니다. 처음 크립을 깔아 줄 자리를 적으세요")
        if self.race != "저그" and d["land"].get("creep"):
            bad.append("land.creep: 크립 위에는 저그 건물만 섭니다. 빼세요")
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
        elif not a["fixed"] and not free:
            bad.append(f"{at}: {a['unit']} 은 걸어 다닙니다. 포탑은 못 옮겨야 하니 성큰, 스포어, 포토 캐논, 미사일 터렛, 시즈 탱크 가운데서 고르세요")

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
            if shop.get("clerk") not in kit.CLERKS:
                raise RecipeError(f"{shop.get('clerk')}: {', '.join(kit.CLERKS)} 가운데서 고르세요. 크리터는 저 혼자 돌아다니며 비콘을 밟아 못 씁니다")
            self.clerk = kit.CLERKS[shop["clerk"]]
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
        if need and not d["land"].get("shed"):
            bad.append(f"land.shed: 짓는 버튼을 열려면 {', '.join(kit.name(n) for n in self.need)} 이 있어야 합니다. 늘어놓을 네모를 적으세요")
        for i, u in enumerate(d.get("upgrades", []), 1):
            lab = next(k for k, v in kit.LABS.items() if v[0] == u["lab"])
            u["id"] = lab
            who = [k for k, a in self.arms.items() if any(g["lab"] == lab for g in a["guns"].values())]
            if not any(self.arms[k].get("plus") for k in who):
                bad.append(f"upgrades[{i}]: {u['lab']} 업그레이드를 받는 arms 가 없거나 plus 가 없습니다. 눌러도 소용없는 버튼이 됩니다")
        if d.get("upgrades") and not all("labs" in s for s in self.seats):
            bad.append("seats[].labs: 강화 건물을 세울 자리를 자리마다 적으세요")
        own = {l["seat"] for l in self.lanes if "seat" in l}
        for i, l in enumerate(self.lanes, 1):
            if any(not (isinstance(p, list) and len(p) == 2 and all(map(number, p)) and 0 < p[0] < self.wide and 0 < p[1] < self.high) for p in l["path"]):
                bad.append(f"lanes[{i}].path: 맵 안의 [x, y] 를 적습니다")
            if l["loop"] and len(l["path"]) < 3:
                bad.append(f"lanes[{i}].path: 도는 길은 세 곳 넘게 적습니다")
        # 적이 나오는 길과 인원 보정. 보정은 적은 것만 걸리고, 안 적으면 몇 명이 하든 같다
        self.by_people = bp = (d.get("options") or {}).get("by_people") or {}
        if not isinstance(bp, dict) or set(bp) - {"open", "crowd", "tough", "boss", "count", "goal"}:
            bad.append("options.by_people: open, crowd, tough, boss, count, goal 가운데 쓸 것만 적습니다")
            self.by_people = bp = {}
        if d["aim"] > self.people:
            bad.append(f"aim: 자리 수 people({self.people}) 보다 클 수 없습니다")
        if r["open"] == "자기 길" and own != set(range(1, self.people + 1)):
            bad.append("rules.open: '자기 길' 이면 자리마다 lanes[].seat 로 자기 길이 있어야 합니다. 그래야 어느 자리에 혼자 앉아도 적이 나옵니다")
        at = "options.by_people."
        self.opens = self.per(at + "open", bp.get("open", len(self.lanes)), bad, 1)
        if max(self.opens) > len(self.lanes) or self.opens != sorted(self.opens) or "open" in bp and r["open"] == "자기 길":
            bad.append(f"{at}open: 길은 {len(self.lanes)}줄입니다. 사람이 늘 때 줄어들지 않는 수를 적고, rules.open 이 '모두' 일 때만 씁니다")
        self.crowd = self.per(at + "crowd", bp.get("crowd", 1), bad, .1, False)
        self.tough, self.boss = (self.per(at + k, bp.get(k, 100), bad, 1) for k in ("tough", "boss"))
        if max(self.tough + self.boss) > 100:
            bad.append(f"{at}tough, boss: 1~100(%) 입니다. 가장 단단한 때를 100 으로 두고 foes 의 hp 를 올리세요")
        nx = r["next"]
        if nx.get("by") not in ("시계", "다 잡으면", "먼저 되는 것") or nx["by"] != "다 잡으면" and not number(nx.get("seconds")) or nx["by"] != "시계" and not number(nx.get("rest")):
            bad.append("rules.next: {by: 시계, seconds} | {by: 다 잡으면, rest: 쉬는 초} | {by: 먼저 되는 것, seconds, rest}")
            return
        self._ends(bad, own)
        self._waves(bad)
        self._options(bad)
        ways = len(self.towers) + len(self.goods) + sum(len(t.get("grow", [])) - 1 for t in self.towers if t["way"] == "grow") + len(d.get("upgrades", []))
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
            if lifeless and "lives" in b:
                bad.append(f"{at}: 이 맵에는 목숨이 없습니다(rules.lose.by 가 {r['lose']['by']}). 다른 것을 주세요")

    def _options(self, bad):
        """겹쳐 짓기. 건물끼리만 겹친다. 유닛인 시즈 탱크와 콜로니에서 키우는 것은 안 된다."""
        o = self.d.get("options") or {}
        self.stack, self.eud = o.get("stack"), bool(o.get("eud_stack"))
        self.share = bool(self.d["land"].get("share"))
        on = [t for t in self.towers if t["way"] == "crew" or t["way"] == "becomes" and self.arms[t["becomes"]]["id"] in kit.FIXED]
        if self.stack:
            s = self.stack
            if set(s) != {"spots", "layers", "name"} or not isinstance(s["layers"], int) or not 2 <= s["layers"] <= 8 or not isinstance(s["name"], str) or not s["spots"] \
                    or any(not (isinstance(p, list) and len(p) == 2 and all(isinstance(v, int) for v in p)) for p in s["spots"]):
                bad.append("options.stack: spots(정수 [x, y] 들), layers(2~8), name 을 적습니다")
                self.stack = None
            elif not any(t["way"] == "becomes" for t in on):
                bad.append("options.stack: becomes 로 건물 포탑이 되는 towers 가 있어야 합니다. 랜덤, 키우기, 벙커, 시즈 탱크는 이 자리에 못 겹칩니다")
        if self.eud:
            if not on:
                bad.append("options.eud_stack: 겹쳐 지을 건물 포탑이 towers 에 없습니다")
            if "EUD" not in str(self.text.get("description")):
                bad.append("options.eud_stack: text.description 에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다")
            self.shrunk = sorted({t["id"] for t in on if t["way"] == "becomes"} | {self.arms[t["becomes"]]["id"] for t in on if t["way"] == "becomes"})
        if self.stack and self.eud:
            bad.append("options: stack 과 eud_stack 은 하나만 켭니다. 아무 데나 겹칠 수 있으면 정한 자리가 필요 없습니다")

    def dummy(self):
        """겹치는 자리에 미리 쌓아 두는 건물: (번호, 주인). 저그는 크립이 끊기지 않게 콜로니를 쓴다."""
        return {"저그": (kit.COLONY, 8), "프로토스": (124, 12), "테란": (kit.PYLON, 12)}[self.race]

    def bags(self):
        d, out = self.d, []
        out += [("pay.start", d["pay"]["start"]), ("pay.wave", d["pay"].get("wave") or {}), ("pay.kills.gives", (d["pay"].get("kills") or {}).get("gives", {})),
                ("pay.time.gives", (d["pay"].get("time") or {}).get("gives", {}))]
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
        self.limit = [1] * self.people if by == "닿으면" else self.per("options.by_people.count", self.by_people["count"], bad, 1) if "count" in self.by_people else [lose.get("count")] * self.people
        if by != "닿으면" and not (isinstance(lose.get("count"), int) and lose["count"] >= 1):
            bad.append("rules.lose.count: 목숨이나 한도를 수 하나로 적으세요. 몇 명이 하든 같습니다")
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
            self.goal = self.per("options.by_people.goal 이나 rules.win.count", self.by_people.get("goal", win.get("count")), bad, 1)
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
            if self.rules["open"] != "자기 길":
                first = self.opens[0]
                if w["foes"] and all(isinstance(g, dict) and g.get("lanes") and min(g["lanes"]) > first for g in w["foes"]):
                    bad.append(f"waves[{i}]: 혼자일 때 여는 길({first}줄)에는 적이 하나도 안 나옵니다")
        rates = {self.rate(g, h) for w in self.waves for g in w["foes"] if isinstance(g, dict) for h in range(1, self.people + 1)}
        self.slots = {hp: n for n, hp in enumerate(sorted(r for r in rates if isinstance(r, int)), 1)}
        for i, w in enumerate(self.waves, 1):              # 사람 수만큼 불어난 보스는 보상도 그만큼 불어나고, 하나만 잡아도 이긴다
            for j, g in enumerate(w["foes"], 1):
                if isinstance(g, dict) and g.get("foe") in self.foes and self.foes[g["foe"]]["boss"] and max(self.crowd) >= 1.5 and not g.get("same") and (self.foes[g["foe"]].get("gives") or self.rules["win"].get("foe") == g["foe"]):
                    bad.append(f"waves[{i}].foes[{j}]: options.by_people.crowd 때문에 보스가 {max(self.crowd):g}배로 나옵니다. 보상이 있거나 잡으면 이기는 보스는 same: true 로 수를 묶고 by_people.boss 로 세기를 맞추세요")
        if len(self.slots) > 60:
            bad.append("waves[].foes[].hp, options.by_people 의 tough 와 boss: 셋을 곱한 체력(%)이 서로 다른 것은 60가지까지입니다. 숫자를 몇 가지로 모으세요")
        win = self.rules["win"]
        if win.get("by") == "보스" and win.get("foe") in self.foes and not any(isinstance(g, dict) and g.get("foe") == win["foe"] for g in self.waves[-1]["foes"]):
            bad.append("rules.win: 이기는 보스는 마지막 웨이브에 나와야 합니다. 그 뒤로도 웨이브가 남으면 언제 끝나는지 헷갈립니다")

    def gap(self, wave):
        """이 웨이브에서 다음 웨이브까지의 초."""
        return self.waves[wave - 1].get("seconds", self.rules["next"].get("seconds", 0))

    def rate(self, g, heads):
        """이 무리가 heads 명일 때 나오는 체력(%)."""
        return max(1, round(g.get("hp", 100) * self.tough[heads - 1] * (self.boss[heads - 1] if g.get("same") else 100) / 10000))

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
                *(["leak"] if lives else []), *(["low"] if lives and max(self.limit) > 3 else []), *(["stack"] if r["lose"]["by"] == "쌓이면" else []),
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
            if key not in PLAIN and key in ("wave", "last", "leak", "low", "piling", "poor", "victory", "defeat", "out", "boss_dead", "paid", "got", "nothing") and not set(tags) - {"기본"}:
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
        values = {"waves": len(self.waves), "worker": self.d["builder"]["name"], "every": every, "ready": round(r["ready"] / kit.CLOCK), "limit": self.limit[0], "people": self.people, **more}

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
