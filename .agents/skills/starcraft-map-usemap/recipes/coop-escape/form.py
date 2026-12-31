"""설계 파일의 형식. 칸마다 이름, 꼴, 쓸 수 있는 값, 뜻을 한 표에 적고, 그 표로 읽고 검사하고 안내한다.

같은 칸을 두 번 적은 것, 모르는 칸, 꼴이 틀린 값은 말없이 넘기지 않고 어느 칸인지 짚어 거절한다.
"""
from __future__ import annotations

import json

from missions import SPEC

# 꼴: (맞는지 보는 함수, 사람에게 보이는 말)
def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _xy(v):
    return isinstance(v, list) and len(v) == 2 and all(isinstance(n, (int, float)) for n in v)


def _point(v):
    return isinstance(v, list) and len(v) in (2, 3) and all(isinstance(n, (int, float)) for n in v)


def _shape(v):
    if not isinstance(v, list) or not v:
        return False
    if v[0] == "-":
        return len(v) == 2 and _shape(v[1])
    nums = all(isinstance(n, (int, float)) for n in v[1:])
    return nums and (v[0] in ("o", "b") and len(v) == 5 or v[0] == "r" and len(v) >= 6 and len(v) % 2 == 0)


TYPES = {
    "수": (_int, "정수"),
    "글": (lambda v: isinstance(v, str), "글"),
    "글들": (lambda v: isinstance(v, list) and v and all(isinstance(x, str) for x in v), "글 목록"),
    "인원수": (lambda v: _int(v) or isinstance(v, list) and len(v) == 2 and all(map(_int, v)), "정수 하나, 또는 [혼자일 때, 모두일 때]"),
    "자리": (_xy, "[x, y] 타일"),
    "크기": (lambda v: _xy(v) and all(map(_int, v)), "[너비, 높이] 타일"),
    "상자": (lambda v: isinstance(v, list) and len(v) == 4 and all(map(_int, v)), "[x, y, 너비, 높이] 타일"),
    "자리들": (lambda v: isinstance(v, list) and v and all(map(_point, v)), "[x, y] 목록. [x, y, 3] 은 3명부터 나온다"),
    "도형들": (lambda v: isinstance(v, list) and v and all(map(_shape, v)), '도형 목록: ["o",x,y,rx,ry] ["r",반폭,x1,y1,x2,y2…] ["b",x,y,w,h] ["-",도형]'),
    "바닥들": (lambda v: isinstance(v, list) and all(isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and isinstance(x[1], (int, float)) for x in v),
            "[바닥 이름, 문턱 -0.9~0.9] 목록. 문턱이 낮을수록 넓게 깔린다"),
    "유닛들": (lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v), "유닛 이름 목록"),
    "점수": (lambda v: isinstance(v, list) and len(v) == 2 and all(map(_int, v)), "[킬 점수, 받을 점수]"),
    "실수": (lambda v: isinstance(v, (int, float)) and not isinstance(v, bool), "수. 소수도 됨"),
    "표": (lambda v: isinstance(v, dict), "이름 → 값"),
    "표들": (lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v), "표 목록"),
}
# 칸 → (꼴, 꼭 있어야 하나, 쓸 수 있는 값, 뜻). 섬 좌표는 모두 그 섬의 왼쪽 위가 (0, 0) 이다.
TOP = {
    "title": ("글", 1, "", "맵 이름"),
    "description": ("글", 1, "", "로비에서 보이는 설명"),
    "concept": ("글", 1, "", "컨셉 한 문장. 맵에는 안 나온다"),
    "choices": ("글들", 1, "2~3개", "플레이어가 계속 하는 고민. 맵에는 안 나온다"),
    "players": ("수", 1, "1~6", "사람 수. 원본은 6"),
    "map": ("표", 1, "", "맵 크기와 타일셋"),
    "map.size": ("크기", 1, "64 96 128 192 256", "맵 크기"),
    "map.tileset": ("수", 1, "0 1 3 4 5 6 7", "타일셋. 바닥 이름은 --tilesets"),
    "map.seed": ("수", 1, "아무 정수", "해안과 바닥 얼룩, 장식만 바꾼다. 구도는 안 바뀐다"),
    "map.ground": ("바닥들", 1, "--tilesets", "섬 바닥에 얹을 얼룩. 앞에 적은 것부터 깔린다"),
    "room": ("표", 1, "", "기술 방. 점수로 받은 유닛과 건물이 있다"),
    "room.at": ("자리", 1, "", "맵에서 방 상자의 왼쪽 위"),
    "room.size": ("크기", 1, "", "방 상자 크기"),
    "room.land": ("도형들", 1, "", "방의 땅"),
    "room.ground": ("바닥들", 0, "--tilesets", "이 방만 다르게 깔 바닥"),
    "room.tokens": ("자리", 1, "", "점수로 받은 유닛이 나오는 곳"),
    "room.shield": ("자리", 1, "", "무적 발판"),
    "room.heal": ("자리", 1, "", "회복 발판"),
    "room.signal": ("자리", 1, "", "신호 발판"),
    "room.caller": ("자리", 1, "", "맨 앞자리 사람의 신호 유닛이 나오는 곳"),
    "room.build": ("자리들", 0, "towers·raid 가 있으면 사람 수만큼씩", "요구 건물 자리(왼쪽 위). 엔지니어링 베이 4x3, 그레이터 스파이어 2x2"),
    "room.units": ("표", 1, "", "방에서 쓰는 유닛"),
    "room.units.token": ("글", 1, "공격 못 하는 지상 유닛", "점수로 받는 유닛"),
    "room.units.signal": ("글", 1, "지상 유닛", "신호를 보내는 유닛"),
    "skills": ("표", 1, "", "활약 점수로 쓰는 기술"),
    "skills.points": ("수", 1, "300~1500 점", "이만큼 모으면 유닛 하나를 받는다. 원본은 500"),
    "skills.shield_ticks": ("수", 1, "6~36 바퀴", "무적 시간. 12바퀴가 1초"),
    "stats": ("표", 1, "", "유닛 이름 → {hp, shields, armor, minerals, gas, build_time(프레임)}. 종류마다 맵 전체에 하나뿐이다"),
    "names": ("표", 1, "", "유닛 이름 → 화면에 보이는 이름. 맵에 나오는 유닛은 모두 적는다"),
    "missions": ("표들", 1, "8~16개", "섬 목록. 적은 차례가 푸는 차례"),
    "text": ("표", 1, "", "섬과 상관없는 글"),
    "sounds": ("표", 1, "", "때마다 부를 소리"),
    "keep_closed": ("표", 1, "", "일부러 막는 기술 번호 → 까닭. 없으면 {}"),
    "intro_ticks": ("수", 1, "24~400 바퀴", "첫 섬까지 기다리는 시간"),
    "hold_ticks": ("수", 1, "24~80 바퀴", "섬에 들어가 무적으로 묶인 채 할 일을 읽는 시간. 원본은 40"),
    "options": ("표", 0, "eud_islands", "선택 항목. 적은 것만 켜진다. 안 적으면 맵이 전과 바이트까지 같다"),
    "options.eud_islands": ("표", 0, "", "섬마다 적의 사거리와 공격 간격을 바꾼다. EUD 를 쓰므로 사용자가 원할 때만 켠다"),
    "options.eud_islands.islands": ("표", 1, "두 곳 이상", "섬 id → 그 섬의 값(아래 표)"),
    "options.eud_islands.description": ("글", 1, "EUD 라는 말이 있어야 한다", "맵 설명 끝에 붙는 글"),
    "options.eud_islands.objectives": ("글", 1, "", "목표창 끝에 붙는 글. 섬마다 적이 다르게 쏜다는 것"),
}
# options.eud_islands.islands 의 한 줄. 폭은 tune.py 가 유닛마다 셈해 알려 준다
TUNE = {
    "range": ("실수", 1, "원래의 3타일 안팎, 2 이상, 시야까지", "이 섬에서 적의 사거리(타일)"),
    "cooldown": ("수", 1, "사거리를 늘렸으면 원래의 1.3~2.5배, 줄였으면 0.6~0.8배", "이 섬에서 적의 공격 간격(프레임)"),
    "tip": ("글", 1, "90자까지", "`text.tip` 대신 나온다. 달라진 요령"),
    "lost": ("글", 0, "60자까지", "`text.lost` 대신 나온다"),
}
MISSION = {
    "id": ("글", 1, "영문 이름", "설계와 얹는 트리거에서 부르는 이름"),
    "kind": ("글", 1, " ".join(SPEC), "과제 종류. --kinds"),
    "at": ("자리", 1, "", "맵에서 섬 상자의 왼쪽 위"),
    "size": ("크기", 1, "20x18~50x44 쯤", "섬 상자 크기. 다른 섬과 겹치면 안 된다"),
    "land": ("도형들", 1, "", "섬의 땅"),
    "ground": ("바닥들", 0, "--tilesets", "이 섬만 다르게 깔 바닥"),
    "start": ("자리", 1, "적 자리에서 8타일 넘게", "사람이 나오는 곳"),
    "units": ("표", 1, "", "역할 → 유닛 이름. 역할은 과제마다 다르다(--kinds)"),
    "limit": ("수", 1, "90~630, 30 단위", "제한 시간. 화면 시계의 숫자다(450 이면 7:30). 시계는 실제보다 1.5배 빨리 줄어 450 이 실제 5분쯤이다. 숨어 버티는 것만 막으니 넉넉히"),
    "score": ("표", 1, "", "활약 점수"),
    "score.kill": ("점수", 1, "", "킬 점수가 앞 숫자만큼 쌓일 때마다 뒤 숫자를 받는다. 앞은 적의 destroy_score 에 맞춘다"),
    "score.risk": ("수", 0, "0~3 점", "danger 안에서 버티는 동안 바퀴마다 받는 점수"),
    "danger": ("상자", 0, "", "risk 를 주는 곳. chase·bomber·towers 는 적을 따라다녀 안 적는다"),
    "squad": ("인원수", 0, "1~4", "한 사람이 받는 유닛 수. 하나로 못 푸는 과제에서 [2, 1] 처럼 혼자일 때만 늘린다"),
    "target_hp": ("인원수", 0, "10~100 퍼센트", "barrage·chase·raid·recall 에서 목표의 체력. 빼면 100"),
    "text": ("표", 1, "", "섬에 들어갈 때와 졌을 때의 글"),
    "text.title": ("글", 1, "14자까지", "섬 이름"),
    "text.goal": ("글", 1, "34자까지", "할 일 한 줄"),
    "text.tip": ("글", 1, "90자까지", "요령 한두 줄"),
    "text.lost": ("글", 1, "60자까지", "졌을 때, 왜 졌고 다음에 뭘 할지"),
}
# 종류에만 있는 칸
EXTRA = {
    "raid": {"relief": ("표들", 1, "1~4개", "{left: 남은 건물 수, unit: 공중 지원군, count: 수}"),
             "morph": ("유닛들", 0, "Zerg Guardian, Zerg Devourer", "뮤탈리스크가 변태할 수 있는 것")},
    "towers": {"cost": ("수", 1, "", "터렛 값. 미네랄을 바퀴마다 이만큼으로 채운다")},
}
STATS = ("hp", "shields", "armor", "minerals", "gas", "build_time")
TARGET_HP = ("barrage", "chase", "raid", "recall")


def load(path: str):
    """JSON 을 읽는다. 같은 칸을 두 번 적으면 뒤엣것만 남으므로 거절한다."""
    twice = []

    def pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                twice.append(f"{k} 을 두 번 적었습니다({json.dumps(out[k], ensure_ascii=False)[:40]} / {json.dumps(v, ensure_ascii=False)[:40]}). "
                             f"뒤엣것만 남으니 하나를 지우세요. 같은 묶음의 칸: {', '.join(dict.fromkeys(x for x, _ in items))[:90]}")
            out[k] = v
        return out
    with open(path, encoding="utf-8") as f:
        data = json.load(f, object_pairs_hook=pairs)
    if twice:
        raise ValueError("설계 파일의 형식이 틀렸습니다:\n  - " + "\n  - ".join(twice))
    return data


def _table(data: dict, fields: dict, where: str) -> list[str]:
    """표 하나를 칸 목록과 견준다. 안쪽 칸은 a.b 로 적혀 있다."""
    bad, inner = [], {k.split(".")[0] for k in fields if "." in k}
    known = {k for k in fields if "." not in k}
    for k in data:
        if k not in known:
            near = [x for x in known if x.lower() in k.lower() or k.lower() in x.lower()]
            bad.append(f"{where}{k}: 모르는 칸입니다. 적어도 쓰이지 않습니다" + (f". {near[0]} 을 쓰려던 것인가요?" if near else f". 쓸 수 있는 칸: {', '.join(sorted(known))}"))
    for k in sorted(known, key=list(fields).index):
        kind, need, allowed, why = fields[k]
        if k not in data:
            if need:
                bad.append(f"{where}{k}: 빠졌습니다. {why} ({TYPES[kind][1]}{', ' + allowed if allowed else ''})")
        elif not TYPES[kind][0](data[k]):
            bad.append(f"{where}{k}: {json.dumps(data[k], ensure_ascii=False)[:50]} 은 꼴이 틀립니다. {TYPES[kind][1]} 로 적으세요")
        elif k in inner:
            sub = {f[len(k) + 1:]: v for f, v in fields.items() if f.startswith(k + ".")}
            bad += _table(data[k], sub, f"{where}{k}.")
    return bad


def mission_fields(kind: str) -> dict:
    """그 종류의 섬에 적는 칸 전부"""
    spec, out = SPEC[kind], dict(MISSION)
    for k, (least, why) in spec["spots"].items():
        many = k in ("eggs", "runs", "gates", "guns", "nests", "mouths", "route")
        out[k] = ("자리들" if many else "자리", 1, f"{least}개 이상" if many else "", why)
    for k, (low, high, why) in spec["numbers"].items():
        out[k] = ("인원수" if k in PARTY else "수", 1, f"{low}~{high}", why)
    out.update(EXTRA.get(kind, {}))
    if kind not in TARGET_HP:
        out.pop("target_hp")
    return out


# 사람 수마다 다르게 줄 수 있는 수
PARTY = ("guns", "spikes", "flee", "count", "foe_hp", "boss_hp", "guards", "shield", "total", "alive")


def check(d: dict) -> list[str]:
    bad = _table(d, TOP, "")
    rows = d
    for key in ("options", "eud_islands", "islands"):
        rows = rows.get(key) if isinstance(rows, dict) else None
    for name, row in rows.items() if isinstance(rows, dict) else []:
        where = f"options.eud_islands.islands.{name}"
        bad += _table(row, TUNE, where + ".") if isinstance(row, dict) else [f"{where}: {{range: 6, cooldown: 60, tip: 글}} 처럼 표로 적으세요"]
    for i, m in enumerate(d.get("missions") or [] if isinstance(d.get("missions"), list) else []):
        if not isinstance(m, dict):
            continue
        where = f"missions[{m.get('id', i)}]."
        if m.get("kind") not in SPEC:
            bad.append(f"{where}kind: 모르는 과제 {m.get('kind')}. 쓸 수 있는 것: {', '.join(SPEC)}")
            continue
        bad += _table(m, mission_fields(m["kind"]), where)
        for r in m.get("relief", []) if isinstance(m.get("relief"), list) else []:
            if isinstance(r, dict):
                bad += _table(r, {"left": ("수", 1, "", "남은 건물 수"), "unit": ("글", 1, "", "공중 지원군"), "count": ("인원수", 1, "", "수")}, f"{where}relief.")
    for u, s in (d.get("stats") or {}).items() if isinstance(d.get("stats"), dict) else []:
        if not isinstance(s, dict):
            bad.append(f"stats.{u}: {{hp: 100}} 처럼 표로 적으세요")
            continue
        bad += [f"stats.{u}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(STATS)}" for k in s if k not in STATS]
        bad += [f"stats.{u}.{k}: {v} 는 0 이상의 정수여야 합니다" for k, v in s.items() if k in STATS and not (_int(v) and v >= 0)]
    return bad


def table(fields: dict) -> list[str]:
    """NOTES 와 --fields 에 싣는 표"""
    return [f"| `{k}` | {TYPES[t][1].split(':')[0]} | {allowed or '-'} | {'꼭' if need else '빼도 됨'} | {why} |".replace("|mission|", "")
            for k, (t, need, allowed, why) in fields.items()]
