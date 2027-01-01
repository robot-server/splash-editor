"""설계 파일의 형식. 칸마다 (자리, 이름, 꼴, 꼭 적나, 뜻). 거절 메시지와 --form 이 함께 쓴다.

꼴: 수, 정수, 글, 자리([x, y] 타일), 둘([a, b]), 무리({적 이름: 수}), 목록, 표, 참고(다른 곳의 id)
"""
N, I, S, P, G, L, O = "수", "정수", "글", "자리", "무리", "목록", "표"
FIELDS = [
    ("", "concept", S, 1, "어떤 상황인지 한 문장"),
    ("", "players", I, 1, "사람 수 1~5"),
    ("", "unit", S, 0, "키우는 유닛. 기본 마린"),
    ("", "size", P, 1, "[가로, 세로] 타일. 64·96·128·192·256"),
    ("", "start_ore", N, 1, "시작 미네랄. 0부터, 한 기 값보다 적게"),
    ("", "exchange", L, 1, "[[점수, 미네랄], …] 작은 점수부터"),
    ("", "final", S, 1, "마지막 건물의 id"),
    ("", "foe_limit", I, 0, "적이 이만큼 있으면 stream 과 raids 가 쉰다. 빼면 깔린 떼의 수에 맞춰 정한다(700~1300)"),
    ("", "party", I, 0, "적의 수를 맞춘 사람 수. 몇 명이 앉든 적은 이 사람 수만큼 나온다. 혼자면 어렵고 다 모이면 쉽다. 기본 3"),
    ("", "scale", I, 0, "1 이면 앉은 사람 수에 따라 적이 늘어난다. 사용자가 원할 때만 켠다. 기본 0"),
    ("", "difficulty", O, 0, "{\"minutes\": [짧게, 길게]} 한 판 길이 기준을 바꿀 때만"),
    ("land", "tileset", S, 1, "타일셋 이름"),
    ("land", "wall", S, 1, "벽이 되는 지형. 맵 전체를 이것으로 채우고 시작한다"),
    ("land", "floor", S, 1, "길과 방의 바닥"),
    ("land", "seed", I, 0, "길가 물결과 얼룩을 바꾸는 번호"),
    ("land", "doodads", I, 0, "바위와 풀 수. 기본은 90칸에 하나"),
    ("land", "wall_marks", L, 0, "[[지형, 길에서 떨어진 칸, 드문 정도 -1~1], …] 벽 위 무늬"),
    ("land", "road_marks", L, 0, "[[지형, 드문 정도 -1~1], …] 길 위 얼룩"),
    ("land", "blots", L, 0, "[[지형, 드문 정도 -1~1, 벼랑에서 떨어진 칸, 언덕이면 1], …] 땅 전체에 섞는 바닥 얼룩. 세 가지 넘게 섞어야 단조롭지 않다"),
    ("land", "paint", L, 0, "[[지형, {\"at\", \"r\"} 나 {\"points\"}], …] 정한 자리에 칠한다. 맨 나중에 그린다"),
    ("rooms[]", "id", S, 1, "방 이름. 첫 방은 home"),
    ("rooms[]", "at", P, 0, "가운데 자리. r 과 함께"),
    ("rooms[]", "r", P, 0, "[가로, 세로] 반지름"),
    ("rooms[]", "corner", N, 0, "모서리. 2 는 타원, 클수록 네모. 기본 2.6"),
    ("rooms[]", "points", L, 0, "at·r 대신 쓰는 꼭짓점 목록"),
    ("rooms[]", "from", S, 0, "길로 이을 앞 방. home 말고는 꼭 적는다"),
    ("rooms[]", "via", L, 0, "길이 지나갈 자리들"),
    ("rooms[]", "width", N, 0, "길 폭(타일). 기본 6"),
    ("rooms[]", "lock", L, 0, "이 건물들을 다 부숴야 방으로 가는 길이 열린다"),
    ("rooms[]", "floor", S, 0, "방 바닥 지형"),
    ("rooms[]", "high", I, 0, "1 이면 언덕 위의 방. 파내지 않고 벽이 되는 높은 땅을 그대로 쓴다"),
    ("rooms[]", "ramp", O, 0, "언덕과 앞 방을 잇는 램프. at 은 벼랑 자리, down 은 내려가는 쪽(left 는 왼쪽 아래, right 는 오른쪽 아래)"),
    ("rooms[].ramp", "at", P, 1, "벼랑 가장자리 자리"),
    ("rooms[].ramp", "down", S, 1, "내려가는 쪽"),
    ("home", "yards", L, 1, "사람마다 10×7 마당의 왼쪽 위"),
    ("home", "start", P, 1, "시작 부대 자리"),
    ("home", "heal", P, 1, "회복 자리"),
    ("home", "exchange", P, 1, "점수를 돈으로 바꾸는 비콘"),
    ("home", "elite", P, 0, "영웅 만드는 비콘. elite.after 를 쓰면 적지 않는다"),
    ("home", "raid_spots", L, 0, "raids 의 적이 나타날 자리들"),
    ("base", "at", P, 1, "뽑고 업글하는 구역의 가운데. 본진과 벽으로 떨어뜨린다. home.yards 가 이 안에 들어간다. 뽑은 유닛은 home.start 로 옮겨진다"),
    ("base", "r", P, 1, "반지름"),
    ("base", "corner", N, 0, "모서리"),
    ("base", "floor", S, 0, "바닥 지형"),
    ("base", "high", I, 0, "1 이면 언덕 위. 램프를 놓지 않으니 저절로 떨어진다"),
    ("hordes[]", "at", P, 1, "처음부터 깔려 있는 떼의 가운데"),
    ("hordes[]", "foes", G, 1, "그 떼. 혼자일 때의 수. 사람이 늘면 한 명마다 반씩 는다"),
    ("", "clutter", L, 0, "[[영문 건물 이름, x, y], …] 벽 따라 채우는 적 건물. 능력치는 원래 것이고, 부수면 원래 점수를 준다"),
    ("", "aid", L, 0, "[[x, y], …] 밖에 서 있는 메딕. 점수 100점을 받고 곁의 부대를 고친다"),
    ("mail", "at", P, 1, "돈 보내는 방의 가운데. 본진과 벽으로 떨어뜨린다"),
    ("mail", "r", P, 1, "반지름. 가로는 사람 수×2+2 넘게, 세로는 6 넘게"),
    ("mail", "corner", N, 0, "모서리"),
    ("mail", "floor", S, 0, "바닥 지형"),
    ("mail", "amount", N, 1, "한 번에 보내는 미네랄"),
    ("warp", "at", P, 1, "지름길 들어가는 자리(본진 안)"),
    ("warp", "to", P, 1, "나오는 자리"),
    ("warp", "after", S, 1, "이 건물을 부수면 열린다"),
    ("hero", "start", I, 1, "시작할 때 몇 기. 1~6"),
    ("hero", "hp", N, 1, "마린 기준 체력"),
    ("hero", "armor", N, 0, "시작 방어. 기본 0"),
    ("hero", "hit", N, 1, "시작할 때(0단계) 한 방 피해"),
    ("hero", "bonus", N, 1, "공업 한 단계에 느는 피해"),
    ("hero", "price", N, 1, "한 기 값"),
    ("hero", "seconds", N, 1, "뽑는 초"),
    ("hero", "cap", I, 1, "부대를 적어도 몇 기까지 뽑게 할지. 인구 건물은 8씩 늘려 주어 실제로는 더 뽑힐 수 있고, 모의는 실제 수로 잰다"),
    ("healer", "price", N, 1, "치료 유닛 값"),
    ("healer", "seconds", N, 1, "치료 유닛 뽑는 초"),
    ("elite", "price", N, 1, "영웅으로 바꾸는 값. after 를 쓰면 0"),
    ("elite", "after", L, 0, "이 건물들을 다 부수면 환전 비콘에 올라간 유닛이 그냥 영웅이 된다"),
    ("elite", "hp", N, 1, "키우는 유닛 체력의 몇 배(배수)"),
    ("elite", "hit", N, 1, "키우는 유닛 초당 피해의 몇 배(배수)"),
    ("elite", "armor", N, 0, "시작 방어"),
    ("upgrade", "first", N, 1, "첫 단계 값"),
    ("upgrade", "step", N, 1, "단계마다 오르는 값"),
    ("upgrade", "seconds", N, 0, "공·방업에 걸리는 초. 기본 0(누르자마자 끝난다)"),
    ("upgrade", "why", S, 0, "연구가 1초 넘게 걸려야 하는 까닭. 기다리는 것이 이 맵의 컨셉일 때만 적는다"),
    ("special", "price", N, 1, "사거리 업, 스팀팩 같은 한 번짜리 연구 값. 기본 0"),
    ("special", "seconds", N, 0, "그 연구 초. 기본 0(누르자마자 끝난다)"),
    ("foes{}", "unit", S, 1, "영문 유닛 이름. 적마다 다른 유닛"),
    ("foes{}", "name", S, 1, "맵에 보이는 이름"),
    ("foes{}", "hp", N, 1, "체력"),
    ("foes{}", "armor", N, 1, "방어"),
    ("foes{}", "hit", N, 1, "한 방 피해. 0단계 방업일 때"),
    ("nests[]", "id", S, 1, "건물 이름표"),
    ("nests[]", "room", S, 1, "있는 방"),
    ("nests[]", "unit", S, 1, "영문 건물 이름. 값이 다르면 종류도 달라야 한다"),
    ("nests[]", "at", P, 1, "가운데 자리"),
    ("nests[]", "hp", N, 1, "체력"),
    ("nests[]", "armor", N, 1, "방어"),
    ("nests[]", "score", N, 1, "부수면 모두가 받는 점수"),
    ("nests[]", "bursts", L, 0, "부순 자리에서 차례로 쏟아지는 무리들. 한 명 몫. party 를 곱해 나온다"),
    ("nests[]", "gap", N, 0, "그 무리들 사이 초. 기본 9. 늘리면 진행이 느려진다"),
    ("nests[]", "stream", O, 0, "본진으로 계속 보내는 적"),
    ("nests[].stream", "foes", G, 1, "한 번에 보내는 무리. 한 명 몫. party 를 곱해 나온다"),
    ("nests[].stream", "every", N, 1, "몇 초마다"),
    ("nests[].stream", "first", N, 0, "시작하고 몇 초 뒤부터. 첫 건물에만 쓴다"),
    ("nests[].stream", "after", S, 0, "이 건물이 부서지면 시작. 첫 건물 말고는 꼭 적는다"),
    ("posts[]", "", L, 0, "[적 이름, x, y] 차례. 처음부터 서 있는 적 한 기씩"),
    ("raids[]", "seconds", N, 1, "시작하고 몇 초 뒤"),
    ("raids[]", "foes", G, 1, "본진에 나타나는 무리. 한 명 몫. party 를 곱해 나온다"),
    ("traps[]", "at", P, 1, "밟으면 적이 나오는 자리"),
    ("traps[]", "size", N, 0, "그 자리의 한 변(타일). 기본 6"),
    ("traps[]", "foes", G, 1, "나오는 무리. 한 명 몫. party 를 곱해 나온다"),
    ("boss", "foe", S, 1, "보스로 쓸 적 이름. 다른 곳에는 쓰지 않는다"),
    ("boss", "at", P, 1, "나오는 자리. 마지막 방 안"),
    ("boss", "count", I, 0, "몇 기. 사람 수와 상관없다. 기본 1"),
    ("boss", "shield", N, 0, "보호막. 프로토스 유닛만"),
    ("boss", "stream", O, 0, "보스가 살아 있는 동안 나오는 무리. foes 와 every"),
    ("boss.stream", "foes", G, 1, "한 번에 나오는 무리. 한 명 몫. party 를 곱해 나온다"),
    ("boss.stream", "every", N, 1, "몇 초마다"),
    ("", "options", O, 0, "선택 항목. 적은 것만 켜진다"),
    ("options", "second", O, 0, "둘째 병종. 함께 뽑고, 저마다 영웅으로 바꾼다"),
    ("options", "ranks", O, 0, "영웅 단계. 시작 구역에 서 있는 사람에게 영웅을 데려가면 돈을 내고 더 센 영웅이 된다"),
    ("options", "crowd", O, 0, "사람 수에 따라 달라지는 환전 비율"),
    ("options", "levels", O, 0, "시작할 때 난이도 고르기"),
    ("options", "gift", O, 0, "돈 주기. 심부름꾼을 받을 사람 마당에 보낸다"),
    ("options", "courier", S, 0, "levels 나 gift 를 켤 때 심부름꾼의 이름(${courier})"),
    ("options.ranks", "at", P, 1, "서 있는 자리. 시작 구역 안, 메딕과 고스트에게서 떨어진 곳"),
    ("options.ranks", "keeper", S, 1, "서 있는 사람의 이름(${rank_pad})"),
    ("options.ranks", "first", N, 0, "키우는 유닛 한 기를 영웅으로 바꾸는 값. 빼면 영웅은 설계의 방법으로만 얻는다"),
    ("options.ranks", "price", N, 1, "영웅 한 기를 더 센 영웅으로 바꾸는 값"),
    ("options.ranks", "name", S, 0, "더 센 영웅의 이름(${apex}). 빼면 원래 이름"),
    ("options.ranks", "hp", N, 1, "키우는 유닛 체력의 몇 배(배수)"),
    ("options.ranks", "hit", N, 1, "키우는 유닛 초당 피해의 몇 배(배수)"),
    ("options.ranks", "armor", N, 0, "시작 방어"),
    ("options.ranks", "texts", O, 1, "글"),
    ("options.ranks.texts", "guide", S, 1, "임무 창 맨 아래에 붙는 글"),
    ("options.ranks.texts", "made", S, 1, "더 센 영웅이 되었을 때"),
    ("options.ranks.texts", "both", S, 1, "키우는 유닛과 영웅이 함께 서 있어 안 바뀔 때"),
    ("options.crowd", "percent", L, 1, "[혼자, 둘, 셋, …] 환전 비율(%). 사람 수만큼"),
    ("options.crowd", "texts", O, 1, "글"),
    ("options.crowd.texts", "guide", S, 0, "임무 창 맨 아래에 붙는 글"),
    ("options.crowd.texts", "now", S, 1, "시작하고 나오는 글. ${count} 명, ${points} 점에 ${ore}"),
    ("options.levels", "rows", L, 1, "[{\"name\", \"unit\", \"at\", \"percent\", \"hordes\"}, …] 난이도마다 이름, 서 있을 유닛, 자리, 환전 비율(%), 더 까는 떼(%)"),
    ("options.levels", "start", P, 1, "심부름꾼들이 처음 서 있는 자리"),
    ("options.levels", "usual", S, 1, "아무도 안 고르면 되는 난이도 이름"),
    ("options.levels", "wait", N, 1, "기다리는 초"),
    ("options.levels", "texts", O, 1, "글"),
    ("options.levels.texts", "guide", S, 0, "임무 창 맨 아래에 붙는 글"),
    ("options.levels.texts", "ask", S, 1, "고르라고 알리는 글"),
    ("options.levels.texts", "set", S, 1, "정해졌을 때. ${level} 이 이름이다"),
    ("options.levels.rows[]", "name", S, 1, "난이도 이름"),
    ("options.levels.rows[]", "unit", S, 1, "그 앞에 서 있는 유닛의 영문 이름. 다른 데 안 쓰는 것"),
    ("options.levels.rows[]", "at", P, 1, "서 있는 자리. 생산 구역 안"),
    ("options.levels.rows[]", "percent", N, 1, "환전 비율(%)"),
    ("options.levels.rows[]", "hordes", N, 0, "깔린 떼 가운데 몇 %를 한 번 더 까는지. 기본 0"),
    ("options.gift", "amount", N, 1, "한 번에 보내는 미네랄"),
    ("options.gift", "texts", O, 1, "글"),
    ("options.gift.texts", "guide", S, 1, "임무 창 맨 아래에 붙는 글"),
    ("options.gift.texts", "sent", S, 1, "보냈을 때. ${to} 가 받은 사람 번호다"),
    ("options.gift.texts", "poor", S, 1, "돈이 모자라거나 받을 사람이 없을 때"),
    ("options.second", "unit", S, 1, "어떤 유닛인지. 키우는 유닛과 같은 건물에서 나오고 하는 일이 달라야 한다"),
    ("options.second", "name", S, 0, "맵에 보이는 이름. 빼면 원래 이름"),
    ("options.second", "role", S, 0, "하는 일 한 줄(${second_role}). 빼면 유닛마다 적힌 글"),
    ("options.second", "price", N, 1, "한 기 값"),
    ("options.second", "hp", N, 1, "마린 기준 체력. 붙어 싸우는 유닛은 여기에 1.9배가 들어간다"),
    ("options.second", "armor", N, 0, "시작 방어. 기본 0"),
    ("options.second", "hit", N, 1, "마린 기준 0단계의 한 방 피해"),
    ("options.second", "bonus", N, 1, "공업 한 단계에 느는 피해. 마린 기준"),
    ("options.second", "seconds", N, 1, "뽑는 초"),
    ("options.second", "elite", O, 1, "이 병종의 영웅"),
    ("options.second", "texts", O, 1, "이 병종을 알려 주는 글"),
    ("options.second.elite", "name", S, 0, "영웅 이름. 빼면 원래 이름"),
    ("options.second.elite", "price", N, 1, "한 기를 영웅으로 바꾸는 값"),
    ("options.second.elite", "hp", N, 1, "둘째 병종 체력의 몇 배(배수)"),
    ("options.second.elite", "hit", N, 1, "둘째 병종 초당 피해의 몇 배(배수)"),
    ("options.second.elite", "armor", N, 0, "시작 방어"),
    ("options.second.texts", "guide", S, 1, "임무 창 맨 아래에 붙는 글"),
    ("options.second.texts", "tip", O, 1, "정한 초에 한 번 나오는 글. seconds 와 text"),
    ("options.second.texts", "made", S, 1, "영웅으로 바꿨을 때"),
    ("options.second.texts", "both", S, 1, "두 병종이 영웅 비콘에 함께 올라갔을 때. 섞여 있으면 아무도 안 바뀐다"),
    ("options.second.texts.tip", "seconds", N, 1, "시작하고 몇 초 뒤"),
    ("options.second.texts.tip", "text", S, 1, "나오는 글"),
]
SHAPES = {
    N: ("수", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)),
    I: ("정수", lambda v: isinstance(v, int) and not isinstance(v, bool)),
    S: ("글", lambda v: isinstance(v, str) and v),
    P: ("[수, 수]", lambda v: isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(a, (int, float)) for a in v)),
    G: ("{\"적 이름\": 수}", lambda v: isinstance(v, dict) and v and all(isinstance(a, (int, float)) and a > 0 for a in v.values())),
    L: ("목록 [ ]", lambda v: isinstance(v, (list, tuple))),
    O: ("표 { }", lambda v: isinstance(v, dict)),
}


def places(design, spot):
    """spot 에 맞는 실제 자리들 [(이름, 값)]."""
    if not spot:
        return [("", design)]
    out = [("", design)]
    for part in spot.split("."):
        key, step = part.rstrip("[]{}"), []
        for name, value in out:
            inner = value.get(key) if isinstance(value, dict) else None
            here = f"{name}.{key}" if name else key
            if inner is None:
                continue
            if part.endswith("[]") and isinstance(inner, (list, tuple)):
                step += [(f"{here}[{i}]" + (f"({v['id']})" if isinstance(v, dict) and v.get("id") else ""), v) for i, v in enumerate(inner)]
            elif part.endswith("{}") and isinstance(inner, dict):
                step += [(f"{here}.{k}", v) for k, v in inner.items()]
            else:
                step.append((here, inner))
        out = step
    return out


def wrong(design):
    """형식이 어긋난 칸을 모두 글로 돌려준다."""
    out = []
    for spot in dict.fromkeys(f[0] for f in FIELDS):
        fields = {name: (shape, must, what) for s, name, shape, must, what in FIELDS if s == spot}
        for where, value in places(design, spot):
            if spot == "posts[]":
                if not (isinstance(value, (list, tuple)) and len(value) == 3 and isinstance(value[0], str) and SHAPES[P][1](value[1:])):
                    out.append(f"{where} 은 [\"적 이름\", x, y] 차례로 적습니다. 지금 {value}")
                continue
            if not isinstance(value, dict):
                out.append(f"{where} 은 표 {{ }} 로 적습니다")
                continue
            for name, (shape, must, what) in fields.items():
                here = f"{where}.{name}" if where else name
                if value.get(name) is None:
                    if must and (spot or name not in ("concept", "players", "size", "start_ore", "exchange", "final")):
                        out.append(f"{here} 이 없습니다({what})")
                elif not SHAPES[shape][1](value[name]):
                    out.append(f"{here} 은 {SHAPES[shape][0]} 꼴입니다({what}). 지금 {str(value[name])[:40]}")
            extra = [k for k in value if k not in fields and not k.startswith("_")] if spot else []
            out += [f"{where}.{k} 은 모르는 칸입니다(쓸 수 있는 칸: {', '.join(fields)})" for k in extra]
    for where, room in places(design, "rooms[]"):
        if isinstance(room, dict) and not room.get("points") and not (room.get("at") and room.get("r")):
            out.append(f"{where} 에 at 과 r, 또는 points 가 있어야 합니다")
    return out


def table():
    return [f"{spot + '.' if spot and name else spot}{name}\t{shape}\t{'꼭' if must else ''}\t{what}" for spot, name, shape, must, what in FIELDS]
