"""설계 파일의 형식. 이 표 하나로 설계를 검사하고, --format 과 NOTES.md 의 표도 여기서 나온다.

칸의 길에서 [] 는 목록의 한 줄, * 는 이름표(설계가 짓는 이름)다.
"""
import json
import os

SIZES = (64, 96, 128, 192, 256)            # docs/limits.md 의 표준 크기
TILESETS = ["Badlands", "Space", "Installation", "Ashworld", "Jungle", "Desert", "Ice", "Twilight"]
GIVES = {"unit": ("unit",), "minerals": ("coins",), "lives": ("coins", "amount", "stock"), "energy": ("coins",), "draw": ("coins", "prizes")}

# (칸, 빼도 되나, 종류, 폭, 단위와 뜻). 종류: int, num, word, spot(자리 [x, y]), dict, list, any
FORM = [
    ("map", False, "dict", None, "땅"),
    ("map.size", False, "list", None, f"맵 크기 [가로, 세로] 타일. {', '.join(map(str, SIZES))} 가운데서. 렌더는 128까지만 된다"),
    ("map.tileset", False, "word", TILESETS, "타일셋"),
    ("map.base", False, "word", None, "처음에 맵 전체에 까는 바닥. 아래 바닥 표의 이름"),
    ("map.draw", False, "word", None, "지형을 그리는 파이썬 파일. draw(cli, design) 이 있어야 한다"),
    ("map.doodads", True, "int", (0, 400), "빈 땅에 흩을 나무와 바위 수. 기본 100"),
    ("map.seed", True, "int", (0, 10 ** 9), "지형 무늬를 고르는 수. 기본 1"),
    ("lanes", False, "list", (1, 4), "레인. 한 줄이 한 사람의 자리다"),
    ("lanes[].spawn", False, "spot", None, "적이 나오는 자리(타일). 소수도 된다"),
    ("lanes[].exit", False, "spot", None, "적이 닿으면 라이프가 주는 자리(타일)"),
    ("lanes[].court", False, "spot", None, "산 유닛이 나오는 자리(타일). 터의 가운데"),
    ("lanes[].yard", False, "spot", None, "업그레이드 건물 줄의 왼쪽 위(타일, 정수). 계열마다 오른쪽으로 4~5칸, 프로토스는 파일런까지 7칸"),
    ("hall", False, "dict", None, "모두가 쓰는 뜰"),
    ("hall.coins", False, "spot", None, "코인이 나오는 자리(타일)"),
    ("hall.start", False, "spot", None, "시작 발판의 가운데(타일)"),
    ("hall.sign", True, "spot", None, "발판에서 견본을 세우는 방향(타일). 기본 [0, -2]"),
    ("hall.pads", False, "list", (4, 16), "발판. 한 줄을 더하면 발판이 하나 는다"),
    ("hall.pads[].at", False, "spot", None, "발판의 가운데(타일). 옆 발판과 가로 5칸, 세로 5칸 넘게 띄운다"),
    ("hall.pads[].gives", False, "word", list(GIVES), "파는 것. unit 유닛, minerals 미네랄, lives 라이프, energy 마나 채우기, draw 뽑기"),
    ("hall.pads[].sign", True, "spot", None, "이 발판만 견본을 다른 쪽에 세울 때"),
    ("hall.pads[].unit", True, "word", None, "gives 가 unit 일 때: units 의 이름표, 또는 caster. 값은 units 에 적는다"),
    ("hall.pads[].coins", True, "int", (1, 12), "gives 가 unit 이 아닐 때: 값(코인 개수)"),
    ("hall.pads[].amount", True, "int", (1, 20), "gives 가 lives 일 때: 한 번에 느는 라이프"),
    ("hall.pads[].stock", True, "int", (1, 200), "gives 가 lives 일 때: 한 판에 팔 수 있는 라이프를 모두 더한 수"),
    ("hall.pads[].prizes", True, "list", (2, 16), "gives 가 draw 일 때: 상품 2·4·8·16칸. [이름표, 수], [\"minerals\", 수], [\"lives\", 수], 꽝은 []"),
    ("coin", False, "word", None, "코인으로 쓸 유닛"),
    ("units", False, "dict", None, "사는 유닛. 이름표(영문)마다 한 줄"),
    ("units.*.unit", False, "word", None, "유닛 이름. --list-units 의 '사는 유닛'"),
    ("units.*.coins", False, "int", (1, 12), "값(코인 개수)"),
    ("units.*.damage", False, "int", (1, 2000), "한 발의 피해. 업그레이드 0단계일 때"),
    ("units.*.plus", False, "int", (1, 255), "업그레이드 한 단계마다 느는 피해"),
    ("caster", True, "dict", None, "스톰을 쓰는 유닛. 빼면 energy 발판도 뺀다"),
    ("caster.unit", False, "word", None, "유닛 이름. --list-units 의 '스톰 유닛'"),
    ("caster.coins", False, "int", (1, 12), "값(코인 개수)"),
    ("caster.storm", False, "int", (1, 2000), "스톰 피해. 게임이 이 값을 여덟 번 나눠 넣으므로 다 맞으면 8배가 들어간다"),
    ("caster.energy", False, "int", (25, 200), "스톰 한 번에 드는 마나. 가득은 200, 1초에 0.74 찬다"),
    ("upgrade", False, "dict", None, "공격 업그레이드. 모든 계열이 같은 값을 쓴다"),
    ("upgrade.minerals", False, "int", (1, 1000), "기본 값(미네랄). n단계에서 다음 단계의 값은 minerals + more x n"),
    ("upgrade.more", False, "int", (0, 200), "단계마다 더 오르는 값(미네랄)"),
    ("upgrade.start", False, "int", (3, 50), "시작 단계. 3보다 낮으면 다른 건물이 필요해 막힌다"),
    ("upgrade.top", False, "int", (13, 255), "최대 단계"),
    ("economy", False, "dict", None, "돈과 라이프"),
    ("economy.start_coins", False, "int", (3, 30), "처음 받는 코인"),
    ("economy.kills_per_coin", False, "int", (5, 30), "코인 하나가 나오는 잡은 수(마리)"),
    ("economy.minerals_per_coin", False, "int", (1, 500), "코인 하나를 바꾼 미네랄"),
    ("economy.lives", False, "int", (10, 200), "한 사람당 라이프. 모두 더해 함께 쓴다"),
    ("economy.ready_clock", False, "int", (40, 270), "준비 시간. **화면 시계의 숫자**이고 10의 배수. 실제로는 이 값 x 0.672초 걸린다(90이면 60초). 글의 ${ready} 가 이 숫자다"),
    ("stages", False, "list", (3, 8), "적. 나오는 차례대로 한 종류에 한 줄"),
    ("stages[].id", False, "word", None, "이름표(영문)"),
    ("stages[].foe", False, "word", None, "유닛 이름. --list-units 의 '적'"),
    ("stages[].hp", False, "int", (1, 65000), "100%일 때 체력"),
    ("stages[].armor", False, "int", (0, 255), "방어력. 한 발마다 이만큼 덜 맞는다"),
    ("stages[].steps", False, "list", (1, 8), "단계마다의 체력(%). 하나가 한 단계다. 작은 것부터"),
    ("stages[].clock", False, "int", (10, 130), "한 단계의 시간. **화면 시계의 숫자**이고 10의 배수. 실제로는 이 값 x 0.672초(40이면 27초, 50이면 34초)"),
    ("stages[].gap", False, "num", (.25, 5), "나오는 간격(초). 0.08초 단위로 맞춰진다"),
    ("stages[].news", False, "word", None, "그 적이 처음 나올 때 뜨는 글. 48자씩 2줄까지"),
    ("plan", False, "dict", None, "설계가 뜻한 방법. 맵에는 안 들어가고 난이도를 잴 때만 쓴다"),
    ("plan.guns", False, "dict", None, "유닛에 쓰는 코인을 나누는 비율 {이름표: 몫}"),
    ("plan.guns.*", False, "num", (.01, 100), "몫"),
    ("plan.upgrade", False, "num", (0, .9), "번 코인 가운데 업그레이드에 쓰는 몫(0~0.9)"),
    ("plan.caster", True, "int", (1, 200), "다른 유닛에 코인을 이만큼 쓸 때마다 스톰 유닛을 하나 산다고 볼 때의 코인. 기본 60"),
    ("options", True, "dict", None, "선택 항목. 사용자가 원할 때만 적는다. 빼면 예전과 똑같은 맵이 나온다. 쓰는 법은 '선택 항목' 절"),
    ("options.eud_roles", True, "dict", None, "산 유닛의 공격 간격과 사거리를 바꿔 역할을 가른다. **EUD 를 쓴다**"),
    ("options.eud_roles.units", False, "dict", None, "바꿀 유닛. units 의 이름표마다 한 줄. 2개 넘게. 안 적은 유닛은 그대로다"),
    ("options.eud_roles.units.*.cooldown", False, "int", (5, 250), "공격 간격(프레임). 24가 약 1초. 원래보다 짧게는 못 한다"),
    ("options.eud_roles.units.*.range", False, "int", (2, 9), "사거리(타일). 사거리 업그레이드까지 더한 값"),
    ("options.eud_roles.units.*.damage", True, "int", (1, 2000), "이 항목을 켰을 때 한 발의 피해. 안 적으면 units 의 값"),
    ("options.eud_roles.units.*.plus", True, "int", (1, 255), "이 항목을 켰을 때 업그레이드 한 단계마다 느는 피해. 안 적으면 units 의 값"),
    ("options.eud_roles.stages", True, "dict", None, "이 항목을 켰을 때 적의 체력과 방어력. stages 의 이름표마다 한 줄. 안 적은 적은 그대로다"),
    ("options.eud_roles.stages.*.hp", True, "int", (1, 65000), "100%일 때 체력"),
    ("options.eud_roles.stages.*.armor", True, "int", (0, 255), "방어력"),
    ("options.eud_roles.text", False, "dict", None, "이 항목을 켰을 때 text 대신 쓰는 글. description(EUD 를 쓴다고 적는다)과 objectives(바꾼 유닛을 모두 설명한다)는 꼭 적는다. 다른 글 칸도 적을 수 있다"),
    ("text", False, "any", None, "글. 파일 이름이나 {칸: 글}. 칸은 아래 글 표"),
    ("extra", True, "dict", None, "더할 로케이션과 유닛"),
    ("extra.locations", True, "dict", None, "{이름: [왼쪽, 위, 오른쪽, 아래]} 타일"),
    ("extra.locations.*", True, "list", (4, 4), "네 변(타일)"),
    ("extra.units", True, "list", None, "[[유닛 영문 이름이나 번호, x, y, 주인 번호]] 타일"),
]
ROWS = {row[0]: row for row in FORM}


def read(path):
    """JSON 을 읽는다. 같은 칸을 두 번 적으면 마지막 값만 남으므로 받지 않는다. (내용, 두 번 적은 칸들)"""
    twice = []

    def pairs(rows):
        seen = {}
        for key, value in rows:
            if key in seen:
                twice.append(key)
            seen[key] = value
        return seen
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        out = json.loads(text, object_pairs_hook=pairs)
    except json.JSONDecodeError as e:
        raise ValueError(f"{os.path.basename(path)} {e.lineno}번째 줄: JSON 문법이 틀렸습니다({e.msg}). 쉼표와 따옴표를 보세요")
    return out, twice


def near(word, words):
    """잘못 적은 이름과 가장 비슷한 이름."""
    import difflib
    got = difflib.get_close_matches(str(word), list(words), 1, .6)
    return f" '{got[0]}' 을 뜻했나요?" if got else ""


def check(design, memo=("_",)):
    """형식이 틀린 곳을 모두 [(칸, 까닭)] 으로. _ 로 시작하는 칸은 메모로 보고 넘긴다."""
    wrong = []

    def number(v, whole):
        return isinstance(v, int if whole else (int, float)) and not isinstance(v, bool)

    def value(at, row, v):
        _path, _free, kind, span, _what = row
        if kind in ("int", "num"):
            if not number(v, kind == "int"):
                wrong.append((at, f"{'정수' if kind == 'int' else '수'}를 적어야 합니다. 지금: {json.dumps(v, ensure_ascii=False)}"))
            elif span and not span[0] <= v <= span[1]:
                wrong.append((at, f"{span[0]}~{span[1]} 사이여야 합니다. 지금: {v}"))
        elif kind == "word":
            if not isinstance(v, str) or not v.strip():
                wrong.append((at, "글자를 적어야 합니다"))
            elif span and v not in span:
                wrong.append((at, f"{', '.join(span)} 가운데 하나여야 합니다. 지금: {v}.{near(v, span)}"))
        elif kind == "spot":
            if not (isinstance(v, list) and len(v) == 2 and all(number(n, False) for n in v)):
                wrong.append((at, "자리를 [x, y] 로 적어야 합니다(타일)"))
        elif kind == "list":
            if not isinstance(v, list):
                wrong.append((at, "목록 [ ] 으로 적어야 합니다"))
            elif span and not span[0] <= len(v) <= span[1]:
                wrong.append((at, f"{span[0]}~{span[1]}개여야 합니다. 지금 {len(v)}개"))
            else:
                return True
        elif kind == "dict":
            if not isinstance(v, dict):
                wrong.append((at, "{ } 으로 적어야 합니다"))
            else:
                return True
        return False

    def children(path):
        return {p[len(path) + 1:] if path else p: r for p, r in ROWS.items()
                if (p.startswith(path + ".") if path else True) and "." not in (p[len(path) + 1:] if path else p) and "[" not in (p[len(path) + 1:] if path else p)}

    def walk(path, at, v):
        known = children(path)
        if "*" in known:
            for key, one in v.items():
                here = f"{at}.{key}"
                if value(here, known["*"], one):
                    walk(f"{path}.*", here, one)
            return
        if not known and not path.endswith("*"):
            return
        for key in v:
            if key not in known and not key.startswith(memo):
                wrong.append((f"{at}.{key}" if at else key, f"모르는 칸이라 쓰이지 않습니다.{near(key, known)}"))
        for key, row in known.items():
            here = f"{at}.{key}" if at else key
            if key not in v:
                if not row[1]:
                    wrong.append((here, f"빠졌습니다. {row[4]}"))
                continue
            if value(here, row, v[key]):
                if isinstance(v[key], dict):
                    walk(row[0], here, v[key])
                elif any(p.startswith(row[0] + "[].") for p in ROWS):
                    for i, one in enumerate(v[key], 1):
                        if isinstance(one, dict):
                            walk(row[0] + "[]", f"{here}[{i}]", one)
                        else:
                            wrong.append((f"{here}[{i}]", "{ } 으로 적어야 합니다"))

    # units.* 처럼 이름표 아래에 칸이 있는 것은 * 자리의 줄이 표에 없으므로 만들어 둔다
    for path in ("units.*", "options.eud_roles.units.*", "options.eud_roles.stages.*"):
        ROWS.setdefault(path, (path, False, "dict", None, "유닛 한 줄"))
    if not isinstance(design, dict):
        return [("맨 위", "{ } 으로 시작해야 합니다")]
    walk("", "", design)
    m = design.get("map") if isinstance(design.get("map"), dict) else {}
    size = m.get("size")
    if isinstance(size, list) and (len(size) != 2 or any(n not in SIZES for n in size)):
        wrong.append(("map.size", f"표준 크기가 아닙니다. {', '.join(map(str, SIZES))} 가운데서 [가로, 세로] 로 적으세요. 다른 크기는 게임이나 배포하는 곳에 따라 안 열립니다"))
    # 시계는 10씩 끊는다. 89 나 37 에서 시작하면 어설퍼 보이고 글과도 어긋난다
    clocks = [("economy.ready_clock", design["economy"].get("ready_clock"))] if isinstance(design.get("economy"), dict) else []
    stages = design.get("stages")
    clocks += [(f"stages[{i}].clock", s.get("clock")) for i, s in enumerate(stages if isinstance(stages, list) else [], 1) if isinstance(s, dict)]
    for at, n in clocks:
        if number(n, True) and n % 10:
            wrong.append((at, f"화면 시계가 {n} 에서 시작합니다. {max(10, n // 10 * 10)} 이나 {n // 10 * 10 + 10} 처럼 10의 배수로 적으세요. 실제 초가 아니라 시계의 숫자입니다"))
    hall = design.get("hall")
    for i, pad in enumerate(hall.get("pads", []) if isinstance(hall, dict) and isinstance(hall.get("pads"), list) else [], 1):
        if isinstance(pad, dict) and pad.get("gives") in GIVES:
            must = GIVES[pad["gives"]]
            for key in must:
                if key not in pad:
                    wrong.append((f"hall.pads[{i}].{key}", f"빠졌습니다. {ROWS['hall.pads[].' + key][4]}"))
            for key in {"unit", "coins", "amount", "stock", "prizes"} & set(pad) - set(must):
                wrong.append((f"hall.pads[{i}].{key}", f"gives 가 {pad['gives']} 인 발판에서는 쓰이지 않습니다. 빼세요"
                              + (". 유닛 값은 units 에 적습니다" if key == "coins" else "")))
    return wrong


def table():
    """NOTES.md 에 넣는 형식 표."""
    out = ["| 칸 | 값 | 빼도 되나 | 뜻 |", "|---|---|---|---|"]
    kinds = {"int": "정수", "num": "수", "word": "글자", "spot": "[x, y]", "dict": "{ }", "list": "[ ]", "any": "파일 이름이나 { }"}
    for path, free, kind, span, what in FORM:
        width = "" if not span or kind == "word" else f" {span[0]}~{span[1]}{'개' if kind == 'list' else ''}"
        out.append(f"| `{path}` | {kinds[kind]}{width} | {'예' if free else ''} | {what} |")
    return "\n".join(out)
