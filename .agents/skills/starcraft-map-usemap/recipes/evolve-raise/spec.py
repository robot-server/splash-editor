"""설계 파일의 형식. NOTES.md 의 '설계 파일 형식' 표는 여기서 뽑는다: python3 spec.py

칸 이름은 거절 메시지가 가리키는 이름과 같다. [] 는 목록의 한 칸이다.
"""
from __future__ import annotations

import re


class Faults(ValueError):
    """고칠 것 모음. 하나 찾았다고 멈추지 않고 종류별로 묶어 한꺼번에 알려 준다."""

    def __init__(self):
        super().__init__()
        self.found: dict[str, list[str]] = {}

    def add(self, kind: str, where: str, why: str) -> None:
        line = f"{where}: {why}"
        if line not in self.found.setdefault(kind, []):
            self.found[kind].append(line)

    def stop(self) -> None:
        if any(self.found.values()):
            raise self

    def __str__(self) -> str:
        out = [f"고칠 것이 {sum(map(len, self.found.values()))}가지 있습니다. 앞에 적힌 것이 설계에서 고칠 칸입니다"]
        for kind, lines in self.found.items():
            out += [f"[{kind}]", *(f"  - {line}" for line in lines)]
        return "\n".join(out)


def gather(*checks) -> None:
    """검사를 모두 돌리고 나온 것을 모아 한 번에 거절한다."""
    every = Faults()
    for check in checks:
        try:
            check()
        except Faults as e:
            for kind, lines in e.found.items():
                every.found.setdefault(kind, []).extend(lines)
    every.stop()


# 칸: (종류, 꼭 있어야 하나, 가장 작은 값, 가장 큰 값, 뜻과 단위). "고름" 은 작은 값 자리에 고를 것을 적는다
YES, NO = True, False
SEATS = 7                                     # 여덟 자리에서 야생이 쓰는 8번만 뺀 것
BODY = {"unit": ("글", YES, None, None, "유닛 이름. NOTES 의 유닛 표에서 고른다"),
        "hp": ("정수", YES, 1, 60000, "체력. 보호막은 늘 0"),
        "armor": ("정수", NO, 0, 255, "방어. 안 적으면 0"),
        "damage": ("정수", YES, 1, 60000, "한 번 때리는 피해 (초당 피해가 아니다). 무기가 없는 유닛이면 뺀다")}
NAME = ("글", YES, None, None, "영문 소문자 이름. theme.names 와 글의 {칸} 에서 이 이름을 쓴다")
FORM = {"id": NAME, **BODY,
        "bonus": ("정수", YES, 0, 60000, "공격 업그레이드 한 번에 오르는 피해"),
        "food": ("정수", YES, 1, 60000, "잡으면 주는 먹이")}
FORMAT = {
    "concept": ("글", YES, None, None, "컨셉 한 문장. 맵에는 안 나온다"),
    "terrain": ("글", YES, None, None, "지형 파일 이름. 설계 파일과 같은 폴더"),
    "seats": ("정수", NO, 1, 7, "사람 수. 안 적으면 7. 8번 자리만 야생이 쓴다. 줄이려면 bend.seats 에 까닭을 적는다"),
    "headcount": ("고름", NO, ("on", "off"), None, "인원 보정. 안 적으면 on: 지금 있는 사람이 많을수록 야생의 수만 는다. off 면 몇 명이 하든 가득 찼을 때의 수가 나온다"),
    "scale": ("정수들", NO, 100, 1000, "1명일 때부터 가득 찼을 때까지 야생의 수(%). 첫 값은 100. 안 적으면 한 명에 30%씩 는다"),
    "sides": ("고름", YES, ("rivals", "together", "versus"), None, "rivals(원본)는 서로 싸우지 않지만 목표를 이룬 그 사람만 이긴다. together 는 모두 함께 이긴다. "
              "versus 는 서로 적이라 남의 동물도 먹는다"),
    "choose_seconds": ("정수", NO, 10, 600, "태어날 곳을 이만큼 안 고르면 첫 곳으로 정한다(초). 안 적으면 원본처럼 모두 고를 때까지 기다린다"),
    "difficulty": ("고름", YES, ("쉬움", "보통", "어려움", "아주 어려움"), None, "상식대로 할 때 얼마나 이기나. 1명, 절반, 가득에서 모두 맞춘다"),
    "minutes": ("정수들", YES, 3, 90, "바라는 한 판 길이 [짧아도, 길어도] (분)"),
    "goal": ("묶음", YES, None, None, "이기는 길"),
    "goal.kind": ("고름", YES, ("boss", "food", "apex", "survive"), None,
                  "boss 는 bosses 를 모두 잡기, food 는 먹이 모으기, apex 는 한 사람이 끝까지 자란 동물을 정한 수만큼 갖추기, survive 는 끝까지 버티기"),
    "goal.food": ("정수", NO, 1, 60000, "food 면 꼭. together 면 모두가 먹은 양의 합, 아니면 저마다"),
    "goal.apex": ("정수", NO, 1, 12, "apex 면 꼭. 갈래의 마지막 모습(합치기가 있으면 우두머리)을 한꺼번에 몇 마리"),
    "goal.seconds": ("정수", NO, 60, 5400, "survive 면 꼭. 버틸 시간(초)"),
    "limit": ("정수", NO, 60, 5400, "이 시간(초) 안에 못 이기면 진다. 안 적으면 시간 제한이 없다"),
    "zones": ("목록", YES, None, None, "구역. 동물이 사는 곳을 나눈다"),
    "zones[].id": ("글", YES, None, None, "영문 소문자 이름. theme.zone_names 에서 이 이름을 쓴다"),
    "zones[].box": ("상자", YES, None, None, "동물이 돌아다닐 상자"),
    "zones[].dens": ("자리들", YES, 1, 4, "굴. 앞의 굴에 사람이 있으면 다음 굴에서 나온다"),
    "zones[].births": ("자리들", NO, 1, 7, "태어나는 자리. 적은 구역이 둘이 넘으면 시작할 때 고른다. 하나면 바로 거기서 시작한다"),
    "zones[].line": ("정수", NO, 1, 12, "births 가 있으면 꼭. 아무 동물도 못 먹으면 될 갈래의 번호 (1부터)"),
    "cell": ("묶음", YES, None, None, "처음 모습"),
    "cell.unit": ("글", YES, None, None, "처음 모습의 유닛"),
    "cell.hp": ("정수", YES, 1, 60000, "체력"),
    "cell.armor": ("정수", YES, 0, 255, "방어"),
    "cell.damage": ("정수", YES, 1, 60000, "한 번 때리는 피해"),
    "cell.start_food": ("정수", YES, 0, 60000, "시작할 때 먹이"),
    "cell.clone_how": ("고름", YES, ("morph", "auto", "beacon"), None,
                       "늘리는 법. morph 는 러커 버튼(히드라리스크만), auto 는 먹이가 차면 저절로, beacon 은 grow.spots.clone 발판에서"),
    "cell.clone_food": ("정수", YES, 1, 60000, "한 번 늘리는 값 (먹이)"),
    "cell.clone_seconds": ("수", YES, 1, 120, "한 번 늘리는 데 걸리는 시간. auto 와 beacon 은 다음까지 쉬는 시간 (초)"),
    "cell.clones": ("정수", YES, 1, 50, "첫 진화까지 늘릴 횟수"),
    "prey": ("목록", YES, None, None, "작은 먹이. 여러 가지여도 된다. 먹어도 갈래가 안 바뀐다"),
    "prey[].id": NAME, "prey[].unit": BODY["unit"], "prey[].hp": BODY["hp"], "prey[].armor": BODY["armor"],
    "prey[].damage": ("정수", NO, 1, 60000, "무기가 있는 유닛이면 꼭. 크리터는 무기가 없어 적지 않는다"),
    "prey[].food": ("정수", YES, 1, 60000, "잡으면 주는 먹이"),
    "prey[].count": ("정수", YES, 1, 200, "혼자일 때 맵에 두는 마릿수"),
    "prey[].every": ("수", YES, .1, 600, "다시 나오는 간격 (초)"),
    "prey[].spots": ("자리들", YES, 1, 60, "나오는 자리. 태어나는 자리 가까이에도 둔다"),
    "lines": ("목록", YES, None, None, "진화 갈래. 12개까지"),
    "lines[].stages": ("목록", YES, None, None, "단계 1~5개. 새끼부터. 갈래마다 달라도 된다"),
    **{f"lines[].stages[].{k}": v for k, v in FORM.items()},
    "lines[].fuse": ("묶음", NO, None, None, "여러 마리를 합친 우두머리. 없는 갈래가 있어도 된다"),
    **{f"lines[].fuse.{k}": v for k, v in FORM.items()},
    "lines[].fuse.needs": ("정수들", YES, 0, 12, "단계마다 몇 마리를 합치나. 단계 수만큼 적는다"),
    "beasts": ("목록", NO, None, None, "사람이 될 수 없는 동물. 먹어도 갈래가 안 바뀐다. 못 이기는 포식자나 지나가는 떼"),
    **{f"beasts[].{k}": v for k, v in FORM.items() if k != "bonus"},
    "grow": ("묶음", YES, None, None, "새끼 치기, 진화, 합치기를 하는 법"),
    "grow.how": ("고름", YES, ("button", "beacon"), None, "button 은 스타게이트의 버튼, beacon 은 놀이터에 있는 발판에 올라가기"),
    "grow.spots": ("묶음", NO, None, None, "발판 자리. beacon 이거나 cell.clone_how 가 beacon 이면"),
    "grow.spots.clone": ("자리", NO, None, None, "cell.clone_how 가 beacon 이면 꼭"),
    "grow.spots.breed": ("자리", NO, None, None, "beacon 이면 꼭. 새끼 치는 발판"),
    "grow.spots.evolve": ("자리들", NO, 1, 4, "beacon 이면 꼭. 진화 단계마다 발판 하나"),
    "grow.spots.fuse": ("자리", NO, None, None, "beacon 이고 합치기가 있으면 꼭"),
    "prices": ("묶음", YES, None, None, "먹이로 내는 값"),
    "prices.breed": ("정수", YES, 1, 60000, "새끼 한 마리"),
    "prices.evolve": ("정수들", NO, 1, 60000, "다음 단계로 진화하는 값을 단계마다. 하나만 적으면 모든 단계가 같은 값이고 버튼도 하나로 묶인다"),
    "prices.fuse": ("정수", NO, 1, 60000, "합치기. fuse 가 있으면 꼭"),
    "upgrades": ("묶음", NO, None, None, "공격과 방어 업그레이드. 누르면 바로 끝난다. 안 적으면 업그레이드가 없다"),
    "upgrades.price": ("정수", YES, 1, 60000, "첫 번째 값"),
    "upgrades.step": ("정수", YES, 0, 60000, "할 때마다 더 비싸지는 값"),
    "upgrades.levels": ("정수", NO, 1, 255, "최대 단계. 안 적으면 255. 낮추려면 bend.upgrades 에 까닭을 적는다"),
    "upgrades.start": ("정수", NO, 0, 255, "시작 단계. 안 적으면 0. 올리려면 bend.upgrades 에 까닭을 적는다"),
    "revive": ("묶음", NO, None, None, "전멸한 사람을 되살리는 법. 안 적으면 못 살아난다"),
    "revive.price": ("정수", NO, 1, 60000, "동료가 먹이를 내고 살리는 값. 처음 모습이면 바로 태어나고, 버튼으로 자라는 판에서 다 자란 사람에게는 이 먹이를 건네준다(원본)"),
    "revive.lives": ("정수", NO, 1, 20, "저마다 저절로 되살아나는 횟수. 안 적으면 0"),
    "revive.where": ("고름", YES, ("home", "first", "spring"), None, "home 은 태어난 구역, first 는 첫 구역, spring 은 첫 샘"),
    "wild": ("목록", YES, None, None, "야생. 한 줄이 한 구역의 한 동물"),
    "wild[].form": ("글", YES, None, None, "갈래나 beasts 에 있는 동물의 id. 능력치는 거기 적은 것을 그대로 쓴다"),
    "wild[].zone": ("글", YES, None, None, "구역의 id"),
    "wild[].count": ("정수", YES, 1, 60, "혼자일 때 이 구역에 두는 마릿수. 사람이 늘면 scale 만큼 는다"),
    "wild[].more": ("정수", NO, 1, 10, "사람이 한 명 늘 때마다 더 나오는 마릿수. 적으면 이 줄은 scale 대신 이것을 쓴다. 위험한 동물만 더 늘릴 때"),
    "wild[].every": ("수", YES, .1, 600, "다시 나오는 간격 (초)"),
    "wild[].pack": ("정수", NO, 1, 20, "한 번에 몇 마리씩 나오나. 안 적으면 1"),
    "wild[].all_dens": ("참거짓", NO, None, None, "true 면 그 구역의 모든 굴에서 함께 나온다. 안 적으면 한 굴에서"),
    "wild[].yields": ("참거짓", NO, None, None, "true 면 누가 그 동물이 된 동안 안 나온다. 안 적으면 false"),
    "wild[].from": ("때", NO, None, None, '언제부터. "start"(안 적으면 이것), {"stage": 누가 이 단계가 된 뒤}, {"seconds": 초}'),
    "wild[].say": ("글", NO, None, None, "나올 때 띄울 글의 이름. theme.events 에 적는다"),
    "bosses": ("목록", NO, None, None, "주인. 여럿이어도, 없어도 된다"),
    "bosses[].id": NAME, "bosses[].unit": BODY["unit"], "bosses[].hp": BODY["hp"],
    "bosses[].armor": ("정수", YES, 0, 255, "방어. 업그레이드를 다 한 새끼의 피해보다 높으면 큰 것만 상처를 낸다"), "bosses[].damage": BODY["damage"],
    "bosses[].at": ("자리", YES, None, None, "서 있는 자리"),
    "bosses[].stays": ("참거짓", NO, None, None, "true 면 제자리를 지킨다. 안 적으면 원본처럼 둘레를 돌아다닌다"),
    "bosses[].guards": ("묶음", NO, None, None, "주인을 지키는 것. 못 움직이는 공격 건물도 된다"),
    "bosses[].guards.id": NAME, **{f"bosses[].guards.{k}": v for k, v in BODY.items()},
    "bosses[].guards.at": ("자리들", YES, 1, 16, "하나씩 서 있는 자리. 가득 찼을 때까지 나올 만큼 적고, 앞에서부터 쓴다"),
    "bosses[].guards.solo": ("정수", NO, 0, 16, "혼자일 때 몇이 지키나. 사람이 늘면 scale 만큼 는다(0 이면 한 명 늘 때마다 하나씩). 안 적으면 늘 모두 있다"),
    "bosses[].wakes": ("묶음", NO, None, None, "주인이 일어나 쳐들어온다. 안 적으면 제자리에 있다"),
    "bosses[].wakes.from": ("때", YES, None, None, "일어나는 때. wild[].from 과 같은 꼴"),
    "bosses[].wakes.route": ("글들", YES, None, None, "차례로 돌며 치는 구역의 id"),
    "bosses[].wakes.every": ("정수", YES, 5, 600, "다음 구역으로 옮기는 간격 (초)"),
    "bosses[].wakes.say": ("글", YES, None, None, "일어날 때 띄울 글의 이름. theme.events 에 적는다"),
    "gate": ("묶음", NO, None, None, "끊긴 섬으로 드나드는 발판. 안 적으면 주인은 걸어서 갈 수 있는 곳에 있어야 한다"),
    "gate.in": ("자리", YES, None, None, "놀이터에서 들어가는 발판"),
    "gate.arrive": ("자리", YES, None, None, "섬에 닿는 자리"),
    "gate.out": ("자리", YES, None, None, "섬에서 나오는 발판"),
    "gate.back": ("자리", YES, None, None, "놀이터에 돌아오는 자리. 들어가는 발판과 4타일 넘게 떨어뜨린다"),
    "healer": ("묶음", NO, None, None, "곁에 있으면 체력이 다 차는, 날아다니는 것(원본). 회복하는 자리가 이것을 따라다닌다"),
    "healer.id": NAME,
    "healer.unit": ("글", YES, None, None, "무기가 없는 움직이는 유닛. 원본은 Zerg Queen"),
    "healer.at": ("자리", YES, None, None, "처음 있는 자리. 걸어갈 수 있는 곳. 여기서부터 돌아다닌다"),
    "springs": ("자리들", NO, 1, 6, "체력이 다 차는, 움직이지 않는 샘"),
    "spring_price": ("정수", NO, 1, 60000, "샘에서 한 번 회복하는 값. 안 적으면 공짜"),
    "backstage": ("묶음", YES, None, None, "대기실"),
    "backstage.labs": ("자리들", NO, 1, 7, "버튼으로 자라거나 upgrades 가 있으면 꼭. 건물 터 18x9타일의 왼쪽 위. 사람마다 하나"),
    "backstage.start": ("자리", YES, None, None, "시작 위치. 옆에 심부름꾼이 선다"),
    "backstage.nest": ("자리", YES, None, None, "오버로드가 모여 있는 자리"),
    "backstage.yard": ("자리", NO, None, None, "upgrades 가 있으면 꼭. 2단계부터 필요한 건물을 겹쳐 세워 두는 6x4타일의 가운데"),
    "backstage.choices": ("자리들", NO, 2, 6, "태어날 구역이 둘이 넘으면 꼭. 고르는 발판. births 가 있는 구역 차례대로. 위로 3타일에 동물을 세워 둔다"),
    "backstage.messenger": ("글", NO, None, None, "태어날 곳을 고르고 동료를 살릴 때 발판에 올리는 유닛. 안 적으면 Terran Civilian"),
    "backstage.messengers": ("자리들", YES, 1, 7, "고른 뒤 심부름꾼이 서는 자리. 사람마다 하나"),
    "backstage.revives": ("자리들", NO, 1, 7, "revive.price 가 있으면 꼭. 부활 발판. 사람마다 하나. 위로 3타일에 값 미네랄을 놓는다"),
    "board": ("고름", YES, ("eaten", "food", "none"), None, "오른쪽 위 순위표. eaten 은 먹은 양, food 는 지금 가진 먹이, none 은 없음"),
    "bend": ("풀기", NO, None, None, "검사 가운데 풀 것과 까닭(사용자가 한 말). 아래 '풀 수 있는 검사'"),
    "theme": ("묶음", YES, None, None, "화면에 나오는 글 전부. 아래 '글 칸' 표"),
    "options": ("묶음", NO, None, None, "선택 항목. 안 적으면 모두 꺼진다. 아래 '선택 항목'"),
    "options.eud_forms": ("묶음", NO, None, None, "모습마다 이동 속도와 사거리. EUD 를 쓰므로 사용자가 원할 때만 적는다"),
    "options.eud_forms.description": ("글", YES, None, None, "맵 설명 끝에 붙는다. EUD 를 쓴다고 적는다"),
    "options.eud_forms.how": ("글", YES, None, None, "태어나고 46초 뒤. 동물마다 빠르기와 사거리가 다르다는 것"),
    "options.eud_forms.forms": ("목록", YES, None, None, "바꿀 모습. 적은 것만 바뀐다. 3개, 갈래 2개는 넘게"),
    "options.eud_forms.forms[].id": ("글", YES, None, None, "갈래에 있는 동물의 id"),
    "options.eud_forms.forms[].speed": ("수", NO, 2, 6.5, "이동 속도 (1초에 타일). 원래 속도는 유닛 표의 '이동'"),
    "options.eud_forms.forms[].range": ("수", NO, 2, 11, "게임에서 닿는 사거리 (타일). 붙어 때리는 유닛은 못 적는다"),
    "options.eud_forms.forms[].say": ("글", YES, None, None, "그 모습이 됐다는 글 밑에 붙는 한마디. 무엇이 좋고 나쁜지"),
}
BEND = {"seats": "사람 자리를 7보다 적게", "upgrades": "업그레이드를 0~255단계가 아니게", "copy": "예시와 닮은 설계", "one_line": "갈래가 하나", "lazy": "한 가지만 되풀이해도 이김", "quiet": "먹을 것 없이 오래 기다림"}


def good(kind: str, v, low, high) -> str | None:
    """값이 틀렸으면 까닭을 돌려준다."""
    number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    whole = lambda x: isinstance(x, int) and not isinstance(x, bool)
    spot = lambda x, n=2: isinstance(x, list) and len(x) == n and all(number(i) and i >= 0 for i in x)
    inside = lambda x: (low is None or x >= low) and (high is None or x <= high)
    if kind in ("정수", "수"):
        if not (whole if kind == "정수" else number)(v) or not inside(v):
            return f"{low}~{high} 사이의 {kind}여야 합니다 (지금 {v!r})"
    elif kind == "정수들":
        if not isinstance(v, list) or not v or not all(whole(x) and inside(x) for x in v):
            return f"{low}~{high} 사이의 정수를 늘어놓은 목록이어야 합니다 (지금 {v!r})"
    elif kind == "자리":
        if not spot(v):
            return f"[x, y] 타일이어야 합니다 (지금 {v!r})"
    elif kind == "상자":
        if not spot(v, 4) or min(v[2:]) < 1:
            return f"[왼쪽, 위, 가로, 세로] 타일이어야 합니다 (지금 {v!r})"
    elif kind == "자리들":
        if not isinstance(v, list) or not all(spot(s) for s in v) or not low <= len(v) <= high:
            return f"[x, y] 를 {low}~{high}개 늘어놓은 목록이어야 합니다" if low != high else f"[x, y] 를 {low}개 적으세요"
    elif kind == "때":
        if v != "start" and not (isinstance(v, dict) and len(v) == 1 and set(v) <= {"stage", "seconds"}
                                 and whole(next(iter(v.values()))) and next(iter(v.values())) > 0):
            return f'"start", {{"stage": 단계}}, {{"seconds": 초}} 가운데 하나입니다 (지금 {v!r})'
    elif kind == "글" and not (isinstance(v, str) and v.strip()):
        return "빈 글이거나 글이 아닙니다"
    elif kind == "글들" and not (isinstance(v, list) and v and all(isinstance(x, str) and x for x in v)):
        return "글을 하나 넘게 늘어놓은 목록이어야 합니다"
    elif kind == "고름" and v not in low:
        return f"{', '.join(low)} 가운데 하나입니다 (지금 {v!r})"
    elif kind == "풀기":
        if not isinstance(v, dict) or set(v) - set(BEND) or not all(isinstance(x, str) and x.strip() for x in v.values()):
            return "풀 수 있는 것은 " + ", ".join(f"{k}({t})" for k, t in BEND.items()) + " 이고 값에 까닭을 적습니다. 놀 수 있는지를 재는 것은 못 풉니다"
    elif kind == "참거짓" and not isinstance(v, bool):
        return "true 나 false 입니다"
    elif kind == "목록" and not (isinstance(v, list) and v and all(isinstance(x, dict) for x in v)):
        return "{...} 를 하나 넘게 늘어놓은 목록이어야 합니다"
    elif kind == "묶음" and not isinstance(v, dict):
        return "{...} 여야 합니다"
    return None


def unarmed(name) -> bool:
    """무기가 하나도 없는 유닛인가."""
    import recipe
    try:
        row = recipe.find_unit(recipe.unit_facts.table(), name)
    except ValueError:
        return False
    return not any(recipe.unit_facts.gun(row["name"], kind) for kind in ("ground", "air"))


def check_format(design: dict) -> None:
    """빠진 칸, 모르는 칸, 값의 종류와 범위. 모르는 칸을 그냥 두면 적은 값이 맵에 안 들어가도 모른다. 사람 수는 안 적으면 가장 많은 수로 채운다."""
    design.setdefault("seats", SEATS)
    bad = Faults()

    def walk(value: dict, rule: str, path: str) -> None:
        known = {k[len(rule):]: v for k, v in FORMAT.items() if k.startswith(rule) and k != rule
                 and not re.search(r"[.\[]", k[len(rule):])}
        for key in value:
            if key not in known:
                why = "모르는 칸입니다. 적어도 맵에 안 들어갑니다"
                if rule == "wild[]." and key in FORM:
                    why = ("야생에는 능력치를 따로 적을 수 없습니다. 능력치는 유닛 종류마다 맵에 하나뿐이라 사람이 진화한 "
                           "동물과 야생이 같은 값을 씁니다. lines 의 그 동물을 고치세요")
                bad.add("형식", path + key, why)
        for key, (kind, must, low, high, meaning) in known.items():
            if key not in value:
                if must and not (key == "damage" and unarmed(value.get("unit"))):
                    bad.add("형식", path + key, f"빠졌습니다. {meaning}")
                continue
            if why := good(kind, value[key], low, high):
                bad.add("형식", path + key, why)
            elif kind == "묶음" and key != "theme":
                walk(value[key], f"{rule}{key}.", f"{path}{key}.")
            elif kind == "목록":
                for i, item in enumerate(value[key]):
                    walk(item, f"{rule}{key}[].", f"{path}{key}[{i}].")

    walk(design, "", "")
    if not bad.found:
        ids = [("zones", z["id"], f"zones[{i}].id") for i, z in enumerate(design["zones"])]
        for i, line in enumerate(design["lines"]):
            ids += [("동물", s["id"], f"lines[{i}].stages[{k}].id") for k, s in enumerate(line["stages"])]
            ids += [("동물", line["fuse"]["id"], f"lines[{i}].fuse.id")] if "fuse" in line else []
        for key in ("prey", "beasts", "bosses"):
            ids += [("동물", b["id"], f"{key}[{i}].id") for i, b in enumerate(design.get(key, []))]
        ids += [("동물", b["guards"]["id"], f"bosses[{i}].guards.id") for i, b in enumerate(design.get("bosses", [])) if "guards" in b]
        seen = set()
        for group, name, path in ids:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                bad.add("형식", path, f"영문 소문자, 숫자, 밑줄만 씁니다 (지금 {name!r})")
            if (group, name) in seen:
                bad.add("형식", path, f"id 가 겹칩니다: {name}")
            seen.add((group, name))
    bad.stop()


def unset(design: dict) -> list[str]:
    """안 적어서 기본값으로 들어간 칸. 만든 뒤에 알려 준다. 안 쓰는 규칙이라 빠진 것(자리, 글 이름)은 세지 않는다."""
    out, quiet = [], r"goal\.|backstage\.|grow\.|prices\.|options|.*\.(births|line|damage|fuse|say|guards|yields|stays|solo|more)$|revive\."

    def walk(value, rule):
        for key, (kind, must, *_rest) in FORMAT.items():
            if not key.startswith(rule) or re.search(r"[.\[]", key[len(rule):]) or key == rule or key in ("bend", "options"):
                continue
            name = key[len(rule):]
            if name not in value:
                if not must and key not in out and not re.match(quiet, key):
                    out.append(key)
            elif kind == "묶음" and key != "theme":
                walk(value[name], key + ".")
            elif kind == "목록":
                for item in value[name]:
                    walk(item, key + "[].")

    walk(design, "")
    return out


def table() -> str:
    """NOTES.md 에 넣는 표. 갈래의 단계와 우두머리처럼 칸이 같은 것은 한 줄로 묶는다."""
    rows = ["| 칸 | 종류와 범위 | 꼭 | 뜻과 단위 |", "|---|---|---|---|"]
    for path, (kind, must, low, high, meaning) in FORMAT.items():
        if path.startswith("lines[].fuse.") and not path.endswith("needs"):
            continue
        size = "" if low is None else ": " + ", ".join(low) if kind == "고름" else f" {low}~{high}" + ("개" if kind == "자리들" else "")
        name = path if "stages[]." not in path else path + "` `lines[].fuse." + path.split(".")[-1]
        rows.append(f"| `{name}` | {kind}{size} | {'예' if must else '아니오'} | {meaning} |")
    return "\n".join(rows)


if __name__ == "__main__":
    print(table())
