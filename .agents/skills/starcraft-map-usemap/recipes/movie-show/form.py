"""설계 파일의 꼴을 본다. 빠진 칸, 모르는 칸, 엉뚱한 값을 한 번에 모두 알려 준다."""
from __future__ import annotations

import os
import re

import ground
import script

MAP = {"size": "[가로, 세로]. 64·96·128·192·256", "tileset": "0 Badlands, 1 Space, 2 Installation, 3 Ashworld, 4 Jungle, 5 Desert, 6 Ice, 7 Twilight", "seed": "바닥 무늬를 섞는 수", "base": "맨 처음 까는 바닥, 또는 없음(검은 칸)",
       "paint": '차례로 덧칠하는 줄 [{"how": brush·tile·wall, "terrain", "shape": [도형…], "stage": 무대(적으면 그 무대 왼쪽 위에서 잰다)}]',
       "decor": '{"small": 0~1, "big": 0~1} 밟고 지나가는 작은 장식과, 연기하는 데를 피해 놓는 큰 장식(나무·바위)', "props": "처음부터 놓인 소품 [{unit, at, side(편 이름이나 중립), stage, id(부술 것만)}]",
       "black": "검은 화면으로 쓸 자리. 모든 무대에서 가로 24칸, 세로 18칸 넘게 떨어진 데"}
CARD = {"unit": 1, "side": 1, "name": 1, "color": 0, "count": 0, "hp": 0, "armor": 0}
HOST = {"how": 1, "stage": 1, "unit": 1, "at": 1, "button": 1, "button_unit": 1, "text": 1, "seats": 0}
SHAPES = {"o": 5, "b": 5}                      # ["o", 가운데x, 가운데y, 반지름x, 반지름y], ["b", x, y, 너비, 높이], ["/", 반폭, x1, y1, x2, y2, …], ["-", 도형] 은 뺀다


def table() -> str:
    out = ["맨 위 칸 (* 는 꼭 적는다)"] + [f"  {'*' if v[0] else ' '} {k:12s} {v[1]}" for k, v in script.TOP.items()]
    out += ["", "map"] + [f"  * {k:12s} {v}" for k, v in MAP.items()]
    out += ["", "scenes[]"] + [f"  {'*' if v[0] else ' '} {k:12s} {v[1]}" for k, v in script.SCENE.items()]
    out += ["", "steps[] (한 줄에 하나)"] + [f"    {k:8s} {v[0]}" + (f"   곁들이는 칸: {v[1]}" if v[1] else "") for k, v in script.STEPS.items()]
    return "\n".join(out)


def shape_ok(s) -> bool:
    if not isinstance(s, list) or not s:
        return False
    if s[0] == "-":
        return len(s) == 2 and shape_ok(s[1])
    nums = all(isinstance(v, (int, float)) for v in s[1:])
    return nums and (s[0] in SHAPES and len(s) == SHAPES[s[0]] and s[3] > 0 and s[4] > 0 or s[0] == "/" and len(s) >= 6 and len(s) % 2 == 0)


def faults(d: dict, stats: dict) -> list[str]:
    bad = []

    def keys(x, form, where):
        if not isinstance(x, dict):
            bad.append(f"{where}: 묶음({{…}})이어야 합니다")
            return False
        for k in x:
            if k not in form and not k.startswith("_"):
                bad.append(f"{where}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(form)}")
        miss = [k for k, v in form.items() if (v[0] if isinstance(v, tuple) else v) and k not in x]
        for k in miss:
            why = form[k][1] if isinstance(form[k], tuple) else MAP.get(k, "")
            bad.append(f"{where}.{k}: 정하지 않았습니다. {why}")
        return not miss

    if not keys(d, script.TOP, "설계") or not keys(d["map"], {k: 1 for k in MAP}, "map"):
        return bad
    m, pair = d["map"], lambda v: isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v)
    if not pair(m["size"]) or any(v not in ground.SIZES for v in m["size"]) or m["tileset"] not in range(8):
        return bad + ["map.size 는 64·96·128·192·256 가운데 둘, tileset 은 0~7 입니다"]
    W, H = m["size"]
    lands = ground.names(m["tileset"]) + [ground.VOID]
    if m["base"] not in lands:
        bad.append(f"map.base: 타일셋 {m['tileset']} 에 {m['base']} 가 없습니다. 쓸 수 있는 것: {', '.join(lands)}")
    if not isinstance(d["stages"], dict) or not d["stages"]:
        return bad + ["stages: 무대가 하나는 있어야 합니다"]
    for name, s in d["stages"].items():
        if "/" in name or not keys(s, {"box": 1, "marks": 1}, f"stages.{name}"):
            bad.append(f"stages.{name}: 이름에 / 를 쓰지 말고 box 와 marks 를 적으세요")
            return bad
        x, y, w, h = s["box"]
        if x < 0 or y < 0 or x + w > W or y + h > H:
            bad.append(f"stages.{name}.box: 맵을 벗어납니다")
        for k, v in s["marks"].items():
            if not pair(v) or not (0 <= v[0] <= w and 0 <= v[1] <= h) or not (1 <= x + v[0] <= W - 1 and 1 <= y + v[1] <= H - 1) or "/" in k:
                bad.append(f"stages.{name}.marks.{k}: [x, y] 를 무대 안(0~{w}, 0~{h})에 적으세요")
        if pair(m["black"]):
            bx, by = m["black"]
            gap = max(x - bx, bx - x - w), max(y - by, by - y - h)
            if gap[0] < 24 and gap[1] < 18:
                bad.append(f"map.black: 무대 {name} 에 너무 가까워 검은 화면에 무대가 비칩니다. 가로 24칸이나 세로 18칸 넘게 떼세요")
    for i, r in enumerate(m["paint"], 1):
        who = f"map.paint[{i}번째]"
        if not isinstance(r, dict) or r.get("how") not in ("brush", "tile", "wall") or not isinstance(r.get("shape"), list) or not r["shape"] or not all(map(shape_ok, r["shape"])):
            bad.append(f'{who}: how(brush·tile·wall)와 shape 를 적으세요. 도형은 ["o", 가운데x, 가운데y, 반지름x, 반지름y], ["b", x, y, 너비, 높이], ["/", 반폭, x1, y1, x2, y2, …], 빼는 것은 ["-", 도형]')
            continue
        if r["how"] != "wall" and r.get("terrain") not in lands[:None if r["how"] == "tile" else -1]:
            bad.append(f"{who}.terrain: {r.get('terrain')} 는 이 타일셋에 없습니다. 쓸 수 있는 것: {', '.join(lands)}")
        if r["how"] == "wall" and m["tileset"] not in ground.WALLS:
            bad.append(f"{who}: 타일셋 {m['tileset']} 에는 건물 벽이 없습니다. {', '.join(map(str, ground.WALLS))} 가운데서 고르거나 tile 로 못 걷는 바닥을 까세요")
        if r["how"] == "brush" and m["tileset"] == 2:
            bad.append(f"{who}: Installation 에는 brush 를 못 씁니다. tile 로 까세요")
        if r.get("stage") and r["stage"] not in d["stages"]:
            bad.append(f"{who}.stage: {r['stage']} 라는 무대가 없습니다")
    if not isinstance(m["decor"], dict) or set(m["decor"]) != {"small", "big"}:
        bad.append("map.decor: small 과 big 을 0~1 로 적으세요")
    sides = d["sides"]
    if not isinstance(sides, list) or not 1 <= len(sides) <= 3 or any(not isinstance(s, dict) or "name" not in s or s.get("color") not in script.TINTS for s in sides):
        return bad + [f"sides: 편을 1~3개 적고 name 과 color({', '.join(script.TINTS)})를 적으세요"]
    own = [s["name"] for s in sides]
    if len(set(own)) < len(own) or "중립" in own:
        bad.append("sides: 이름이 겹치거나 '중립' 입니다. 중립은 소품에만 쓰는 이름입니다")
    for i, p in enumerate(m["props"], 1):
        who = f"map.props[{i}번째 {p.get('unit')}]"
        if p.get("unit") not in stats or not pair(p.get("at")) or p.get("side", "중립") not in own + ["중립"] or p.get("stage") and p["stage"] not in d["stages"] or set(p) - {"unit", "at", "side", "stage", "id"}:
            bad.append(f"{who}: unit 과 at [x, y] 를 적고, side 는 편 이름이나 중립, stage 는 있는 무대로 적으세요")
    for name, c in d["cast"].items():
        who = f"cast.{name}"
        if not keys(c, CARD, who):
            continue
        if c["unit"] not in stats:
            near = [u for u in stats if c["unit"].lower() in u.lower()][:5]
            bad.append(f"{who}.unit: {c['unit']} 이라는 유닛이 없습니다" + (f". 혹시 {', '.join(near)}" if near else ""))
        elif not stats[c["unit"]]["staredit_avail"] & 2:
            bad.append(f"{who}.unit: {c['unit']} 은 트리거로 만들 수 없는 유닛입니다")
        if c["side"] not in own:
            bad.append(f"{who}.side: {c['side']} 라는 편이 없습니다")
        if c.get("color", "노랑") not in script.COLORS:
            bad.append(f"{who}.color: {', '.join(script.COLORS)} 가운데 고르세요")
        if not isinstance(c.get("count", 1), int) or not 1 <= c.get("count", 1) <= 60:
            bad.append(f"{who}.count: 1~60")
        if script.wide(c["name"]) > 30:
            bad.append(f"{who}.name: 한글 15자 안으로 줄이세요")
    busy = {c["side"] for c in d["cast"].values() if isinstance(c, dict) and "side" in c}
    idle = [s for s in own if s not in busy]
    if idle:
        bad.append(f"sides: 배역이 없는 편 {', '.join(idle)} 이 사람 자리를 차지합니다. 지우세요")
    fights = any("fight" in s or "give" in s for sc in d["scenes"] if isinstance(sc, dict) for s in sc.get("steps", []))
    RACE = {1: "저그", 2: "테란", 4: "프로토스"}
    race = {s["name"]: {RACE[g] for c in d["cast"].values() if c.get("side") == s["name"] and c.get("unit") in stats for g in RACE if stats[c["unit"]]["staredit_group"] & g} for s in sides}
    for s in sides:
        if len(race[s["name"]]) > 1 and not s.get("why"):
            bad.append(f"sides: {s['name']} 에 {'·'.join(sorted(race[s['name']]))} 이 섞여 색이 같습니다. 세력이 다르면 편과 색을 나누세요. 정말 한편인 이야기면 그 편에 why 를 적으세요")
    if len({s["color"] for s in sides}) < len(sides):
        bad.append("sides: 편마다 color 를 다르게 하세요")
    if len(sides) > 1 and not fights and len({tuple(sorted(r)) for r in race.values()}) < len(sides) and not any(s.get("why") for s in sides[1:]):
        bad.append("sides: 편이 하나 늘 때마다 구경꾼 자리가 하나 줄어듭니다. 싸우거나 편을 바꾸는 장면이 없으면 한 편으로 줄이고, 색을 갈라야 하면 둘째 편에 why 를 적으세요")
    if len(sides) == 3 and not sides[2].get("why"):
        bad.append("sides[3번째].why: 세 번째 편이 꼭 있어야 하는 까닭을 적으세요")
    for k, v in d["sounds"].items():
        if not re.fullmatch(r"(sound|music|glue)\\.+\.wav", str(v), re.I):
            bad.append(f"sounds.{k}: sound\\Misc\\Button.wav 처럼 스타에 있는 소리를 적으세요. 내 소리 파일은 own_sounds 에 적습니다")
    for k, v in d.get("own_sounds", {}).items():
        if not str(v).lower().endswith(".wav") or not os.path.isfile(os.path.expanduser(str(v))):
            bad.append(f"own_sounds.{k}: {v} 파일이 없거나 .wav 가 아닙니다")
    if not isinstance(d["scenes"], list) or not d["scenes"]:
        return bad + ["scenes: 장면이 하나는 있어야 합니다"]
    for i, s in enumerate(d["scenes"], 1):
        who = f"scenes[{s.get('id', i) if isinstance(s, dict) else i}]"
        if not keys(s, script.SCENE, who):
            continue
        if s["stage"] not in d["stages"]:
            bad.append(f"{who}.stage: {s['stage']} 라는 무대가 없습니다")
        if s["light"] not in ("stage", "actors"):
            bad.append(f"{who}.light: stage 나 actors")
        if s["follow"] not in ("cut", "frame", "still"):
            bad.append(f"{who}.follow: cut, frame, still 가운데 하나")
        if not isinstance(s["steps"], list) or not s["steps"] or not all(isinstance(x, dict) for x in s["steps"]):
            bad.append(f"{who}.steps: 일어나는 일을 차례로 적으세요")
    b = d.get("start", {"how": "now"})
    if b.get("how") not in ("now", "host"):
        bad.append("start.how: now(바로 시작)나 host(방장이 시작) 가운데 고르세요")
    elif b["how"] == "host" and keys(b, HOST, "start"):
        marks = d["stages"].get(b["stage"], {}).get("marks", {})
        bad += [f"start.{k}: stages.{b['stage']}.marks 에 {b[k]} 가 없습니다" for k in ("at", "button") if b[k] not in marks]
        if b["unit"] not in stats or stats[b["unit"]]["ai_human_idle"] != 2:
            bad.append("start.unit: 가만히 서 있는 유닛을 쓰세요. 크리터는 저 혼자 돌아다니다 비콘을 밟습니다")
        seats, n = b.get("seats"), 8 - len(sides)
        if seats and (set(seats) != {"unit", "at", "text"} or len(seats["at"]) != n or any(k not in marks for k in seats["at"])):
            bad.append(f"start.seats: unit(사람마다 하나씩 놓을 건물), at(자리 {n}개), text(내보낼 때 글)를 적으세요")
        if seats and b["unit"] in stats and not stats[b["unit"]]["can_attack"]:
            bad.append("start.unit: 건물을 부숴 내보내려면 때릴 수 있는 유닛이어야 합니다")
    if set(d["ending"]) - {"title", "hold", "how", "voice"} or "title" not in d["ending"]:
        bad.append("ending: title 과, 원하면 hold·how·voice 를 적으세요")
    b = d["briefing"]
    if not isinstance(b, dict) or set(b) != {"face", "lines"} or b["face"] not in stats or not isinstance(b["lines"], list) or not 2 <= len(b["lines"]) <= 10:
        bad.append("briefing: face(유닛)와 lines(글 2~10개)를 적으세요")
    else:
        bad += [f'briefing: "{x[:14]}…" 은 한 줄 {script.WIDE}칸(한글 31자), 세 줄 안으로 줄이세요' for x in b["lines"] if x.count("\n") > 2 or any(script.wide(y) > script.WIDE for y in x.split("\n"))]
    dull = [k for k, v in (("description", d["description"]), ("objectives", d["objectives"]), ("briefing", str(b))) if re.search(r"구경(만 )?하|영상맵입니다|분쯤|분짜리|누르지 않", v)]
    if dull:
        bad.append(f"{', '.join(dull)}: 몇 분짜리, 구경하면 된다 같은 안내는 지루합니다. 장르, 출연, 궁금하게 끊는 줄거리만 쓰세요")
    goal = d["objectives"]
    if not any(c in goal for c in "\3\4\6\7"):
        bad.append("objectives: 글에 색을 넣으세요(노랑 \\u0003, 흰색 \\u0004, 빨강 \\u0006, 초록 \\u0007)")
    if len(d["title"]) > 40:
        bad.append("title: 40자 안으로 줄이세요")
    if not isinstance(d["minutes"], (int, float)) or not .5 <= d["minutes"] <= 30:
        bad.append("minutes: 0.5~30")
    return bad
