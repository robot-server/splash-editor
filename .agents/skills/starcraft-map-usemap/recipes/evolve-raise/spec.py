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


# 칸: (종류, 꼭 있어야 하나, 가장 작은 값, 가장 큰 값, 뜻과 단위)
YES, NO = True, False
BODY = {"unit": ("글", YES, None, None, "유닛 이름. NOTES 의 유닛 표에서 고른다"),
        "hp": ("정수", YES, 1, 60000, "체력. 보호막은 늘 0"),
        "armor": ("정수", NO, 0, 255, "방어. 안 적으면 0"),
        "damage": ("정수", YES, 1, 60000, "한 번 때리는 피해 (초당 피해가 아니다)")}
FORM = {"id": ("글", YES, None, None, "영문 소문자 이름. theme.names 와 글의 {칸} 에서 이 이름을 쓴다"), **BODY,
        "bonus": ("정수", YES, 0, 60000, "공격 업그레이드 한 번에 오르는 피해"),
        "food": ("정수", YES, 1, 60000, "야생일 때 잡으면 주는 먹이")}
FORMAT = {
    "concept": ("글", YES, None, None, "컨셉 한 문장. 맵에는 안 나온다"),
    "terrain": ("글", YES, None, None, "지형 파일 이름. 설계 파일과 같은 폴더"),
    "seats": ("정수", YES, 1, 6, "사람 수. 7번과 8번 자리는 건물과 야생이 쓴다"),
    "zones": ("목록", YES, None, None, "구역 3~6곳"),
    "zones[].id": ("글", YES, None, None, "영문 소문자 이름. theme.zone_names 에서 이 이름을 쓴다"),
    "zones[].box": ("상자", YES, None, None, "동물이 돌아다닐 상자"),
    "zones[].dens": ("자리들", YES, 2, 2, "굴 2곳. 한쪽에 사람이 있으면 다른 쪽에서 나온다"),
    "zones[].births": ("자리들", NO, 1, 6, "태어나는 자리. 적은 구역만 시작할 때 고를 수 있다. 사람 수만큼이면 좋다"),
    "zones[].line": ("정수", NO, 1, 12, "births 가 있으면 꼭. 아무 동물도 못 먹으면 될 갈래의 번호 (1부터)"),
    "cell": ("묶음", YES, None, None, "세포. 유닛은 히드라리스크로 정해져 있다"),
    "cell.hp": ("정수", YES, 1, 60000, "체력"),
    "cell.armor": ("정수", YES, 0, 255, "방어"),
    "cell.damage": ("정수", YES, 1, 60000, "한 번 때리는 피해"),
    "cell.bonus": ("정수", YES, 0, 60000, "업그레이드 한 번에 오르는 피해. 저그 갈래가 있으면 3번 오른 채 시작한다"),
    "cell.start_food": ("정수", YES, 0, 60000, "시작할 때 먹이"),
    "cell.clone_food": ("정수", YES, 1, 60000, "한 번 복제하는 값 (먹이)"),
    "cell.clone_seconds": ("수", YES, 1, 120, "복제에 걸리는 시간 (초)"),
    "cell.clones": ("정수", YES, 1, 50, "첫 진화까지 복제할 횟수"),
    "plankton": ("묶음", YES, None, None, "첫 먹이"),
    "plankton.unit": BODY["unit"], "plankton.hp": BODY["hp"], "plankton.armor": BODY["armor"],
    "plankton.damage": ("정수", NO, 1, 60000, "무기가 있는 유닛이면 꼭. 크리터는 무기가 없어 적지 않는다"),
    "plankton.food": ("정수", YES, 1, 60000, "잡으면 주는 먹이"),
    "plankton.count": ("정수들", YES, 1, 200, "1명일 때부터 seats 명일 때까지의 마릿수"),
    "plankton.every": ("수", YES, .1, 600, "1명일 때 다시 나오는 간격 (초). 사람이 많으면 마릿수에 맞춰 빨라진다"),
    "plankton.spots": ("자리들", YES, 1, 60, "나오는 자리. 태어나는 자리마다 30타일 안에 2곳 넘게"),
    "lines": ("목록", YES, None, None, "진화 갈래 4~12개"),
    "lines[].stages": ("목록", YES, None, None, "단계 2개나 3개. 새끼부터. 모든 갈래가 같은 수"),
    **{f"lines[].stages[].{k}": v for k, v in FORM.items()},
    "lines[].fuse": ("묶음", NO, None, None, "여러 마리를 합친 우두머리. 모든 갈래에 넣거나 모두 뺀다"),
    **{f"lines[].fuse.{k}": v for k, v in FORM.items()},
    "lines[].fuse.needs": ("정수들", YES, 0, 12, "단계마다 몇 마리를 합치나. 단계 수만큼 적는다"),
    "prices": ("묶음", YES, None, None, "먹이로 내는 값"),
    "prices.breed": ("정수", YES, 1, 60000, "새끼 한 마리"),
    "prices.evolve": ("정수들", YES, 1, 60000, "다음 단계로 진화. 단계 수보다 하나 적게"),
    "prices.fuse": ("정수", NO, 1, 60000, "합치기. fuse 가 있으면 꼭"),
    "prices.revive": ("정수", YES, 1, 60000, "동료 되살리기"),
    "prices.upgrade": ("정수", YES, 1, 60000, "공격이나 방어 업그레이드 첫 번째"),
    "prices.upgrade_step": ("정수", YES, 0, 60000, "업그레이드할 때마다 더 비싸지는 값"),
    "prices.upgrade_levels": ("정수", YES, 1, 200, "살 수 있는 횟수"),
    "wild": ("목록", YES, None, None, "야생. 한 줄이 한 구역의 한 동물"),
    "wild[].form": ("글", YES, None, None, "갈래에 있는 동물의 id. 능력치는 갈래에 적은 것을 그대로 쓴다"),
    "wild[].zone": ("글", YES, None, None, "구역의 id"),
    "wild[].count": ("정수들", YES, 0, 40, "1명일 때부터 seats 명일 때까지의 마릿수"),
    "wild[].every": ("수", YES, .1, 600, "한 마리씩 다시 나오는 간격 (초)"),
    "wild[].yields": ("참거짓", NO, None, None, "true 면 누가 그 동물이 된 동안 안 나온다. 안 적으면 false"),
    "wild[].from": ("때", NO, None, None, '언제부터. "start"(안 적으면 이것), {"stage": 누가 이 단계가 된 뒤}, {"seconds": 초}'),
    "wild[].say": ("글", NO, None, None, "나올 때 띄울 글의 이름. theme.events 에 적는다"),
    "boss": ("묶음", YES, None, None, "섬의 주인"),
    "boss.unit": BODY["unit"], "boss.hp": BODY["hp"],
    "boss.armor": ("정수", YES, 0, 255, "방어. 업그레이드를 다 한 새끼의 피해보다 높게"), "boss.damage": BODY["damage"],
    "boss.at": ("자리", YES, None, None, "서 있는 자리"),
    "boss.percent": ("정수들", YES, 1, 100, "1명일 때부터 seats 명일 때까지의 체력 비율 (%)"),
    "boss.guards": ("묶음", NO, None, None, "주인을 지키는 것. 못 움직이는 공격 건물도 된다"),
    **{f"boss.guards.{k}": v for k, v in BODY.items()},
    "boss.guards.at": ("자리들", YES, 1, 12, "하나씩 서 있는 자리"),
    "gate": ("묶음", YES, None, None, "섬으로 드나드는 발판"),
    "gate.in": ("자리", YES, None, None, "놀이터에서 들어가는 발판"),
    "gate.arrive": ("자리", YES, None, None, "섬에 닿는 자리"),
    "gate.out": ("자리", YES, None, None, "섬에서 나오는 발판"),
    "gate.back": ("자리", YES, None, None, "놀이터에 돌아오는 자리. 들어가는 발판과 4타일 넘게 떨어뜨린다"),
    "spring": ("자리", YES, None, None, "체력이 다 차는 샘"),
    "backstage": ("묶음", YES, None, None, "대기실"),
    "backstage.labs": ("자리들", YES, 1, 6, "건물 터 18x9타일의 왼쪽 위. 사람마다 하나"),
    "backstage.start": ("자리", YES, None, None, "시작 위치. 옆에 심부름꾼이 선다"),
    "backstage.nest": ("자리", YES, None, None, "오버로드가 모여 있는 자리"),
    "backstage.choices": ("자리들", YES, 2, 6, "태어날 곳을 고르는 발판. births 가 있는 구역 차례대로. 위로 3타일에 동물을 세워 둔다"),
    "backstage.messengers": ("자리들", YES, 1, 6, "고른 뒤 심부름꾼이 서는 자리. 사람마다 하나"),
    "backstage.revives": ("자리들", YES, 1, 6, "부활 발판. 사람마다 하나. 위로 3타일에 값 미네랄을 놓는다"),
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
    elif kind == "참거짓" and not isinstance(v, bool):
        return "true 나 false 입니다"
    elif kind == "목록" and not (isinstance(v, list) and v and all(isinstance(x, dict) for x in v)):
        return "{...} 를 하나 넘게 늘어놓은 목록이어야 합니다"
    elif kind == "묶음" and not isinstance(v, dict):
        return "{...} 여야 합니다"
    return None


def check_format(design: dict) -> None:
    """빠진 칸, 모르는 칸, 값의 종류와 범위. 모르는 칸을 그냥 두면 적은 값이 맵에 안 들어가도 모른다."""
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
                if must:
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
            ids += [("lines", s["id"], f"lines[{i}].stages[{k}].id") for k, s in enumerate(line["stages"])]
            ids += [("lines", line["fuse"]["id"], f"lines[{i}].fuse.id")] if "fuse" in line else []
        seen = set()
        for group, name, path in ids:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                bad.add("형식", path, f"영문 소문자, 숫자, 밑줄만 씁니다 (지금 {name!r})")
            if (group, name) in seen:
                bad.add("형식", path, f"id 가 겹칩니다: {name}")
            seen.add((group, name))
    bad.stop()


def table() -> str:
    """NOTES.md 에 넣는 표. 갈래의 단계와 우두머리처럼 칸이 같은 것은 한 줄로 묶는다."""
    rows = ["| 칸 | 종류와 범위 | 꼭 | 뜻과 단위 |", "|---|---|---|---|"]
    for path, (kind, must, low, high, meaning) in FORMAT.items():
        if path.startswith("lines[].fuse.") and not path.endswith("needs"):
            continue
        size = "" if low is None else f" {low}~{high}" + ("개" if kind == "자리들" else "")
        name = path if "stages[]." not in path else path + "` `lines[].fuse." + path.split(".")[-1]
        rows.append(f"| `{name}` | {kind}{size} | {'예' if must else '아니오'} | {meaning} |")
    return "\n".join(rows)


if __name__ == "__main__":
    print(table())
