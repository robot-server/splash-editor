"""설계만 읽고 거르는 최소 품질: 짜임, 수치의 폭, 글, 다른 설계와 닮은 정도. 땅은 land.py, 난이도는 balance.py 가 본다."""
from __future__ import annotations

import math
import re

import cast
import form
import land


def between(bad, where, v, low, high, why=""):
    if not low <= v <= high:
        bad.append(f"{where}: {v}. {low}~{high} 로 하세요{'. ' + why if why else ''}")


def design(d, stats) -> list[str]:
    bad, w = [], d["map"]["size"]
    between(bad, "players", d["players"], 1, 5)
    if len(d["dilemmas"]) < 2:
        bad.append("dilemmas: 플레이어가 계속 할 고민을 두 가지 이상 먼저 적으세요. 놓는 것마다 여기에 비춰 봅니다")
    ts = d["map"]["tileset"]
    if ts not in land.SETS or any(v not in land.SIZES for v in w):
        return bad + [f"map: 타일셋은 {sorted(land.SETS)}, 가로세로는 {land.SIZES} 중에서 고르세요"]
    _name, floors, walls, soft = land.SETS[ts]
    if d["map"]["floor"] not in floors:
        bad.append(f"map.floor: {d['map']['floor']}. 이 타일셋에서는 {', '.join(floors)}")
    bad += [f"land.walls: {n}. 이 타일셋에서는 {', '.join(walls)}. 다른 지형은 걸어 올라갈 수 있거나 경계가 깨집니다" for n, _s in d["land"]["walls"] if n not in walls]
    if d["land"]["walls"][-1][1] is not None:
        bad.append("land.walls: 맨 뒤 줄의 도형은 null 이어야 합니다. 나머지 자리를 모두 채웁니다")
    for key in ("marks", "paint"):
        bad += [f"land.{key}: {row[0]}. 이 타일셋에서는 {', '.join(soft)}" for row in d["land"].get(key, []) if row[0] not in soft]
    bad += [f"land.marks: {n} 의 문턱 {v}. -0.6~0.8 로 하세요" for n, v in d["land"].get("marks", []) if not -.6 <= v <= .8]
    between(bad, "land.decor", d["land"].get("decor", .06), 0, .15)
    if len(d["land"]["rooms"]) < 4:
        bad.append("land.rooms: 광장과 방을 4곳 이상 두세요")
    thin = [s for s in d["land"]["streets"] if s[0] == "r" and s[1] < 3.5]
    if thin:
        bad.append(f"land.streets: 반폭 {thin[0][1]} 인 길이 있습니다. 3.5 넘게 하세요. 부대가 한 줄로 늘어서다 끼입니다")
    whole = [(f"land.rooms.{k}", s) for k, s in d["land"]["rooms"].items()]
    for where, s in whole:
        x, y = s[1:3]
        if not (0 <= x <= w[0] and 0 <= y <= w[1]):
            bad.append(f"{where}: ({x}, {y}) 가 맵 {w[0]}x{w[1]} 밖입니다")

    # 구역의 짜임
    secs = d["sections"]
    kinds = [s["kind"] for s in secs]
    between(bad, "sections 의 수", len(secs), 5, 10)
    if len({s["id"] for s in secs}) != len(secs):
        bad.append("sections 의 id: 서로 달라야 합니다")
    if len(set(kinds)) < 3:
        bad.append(f"sections 의 kind: {len(set(kinds))}가지뿐입니다. 3가지 이상 섞으세요. 구역마다 하는 일이 같아집니다")
    bad += [f"sections 의 kind: {need} 가 없습니다. {why}" for need, why in
            (("march", "부대와 함께 뚫고 가는 것이 이 놀이의 바탕입니다"), ("seek", "부대 곁을 떠날지 고민하는 구역입니다"), ("hold", "버티면서 긴장이 가장 오르는 구역입니다")) if need not in kinds]
    if any(a == b == c for a, b, c in zip(kinds, kinds[1:], kinds[2:])) or any(a == b != "march" for a, b in zip(kinds, kinds[1:])):
        bad.append("sections 의 kind: march 말고는 같은 종류를 잇달아 두지 말고, march 도 세 번 잇지 마세요")
    if kinds and kinds[-1] not in ("hold", "boss"):
        bad.append("sections: 마지막 구역은 hold 나 boss 로 끝내세요")
    count = {k: sum(len(s.get(k, [])) for s in secs) for k in ("vehicles", "barrels", "kits", "people")}
    for key, low, high, what in (("vehicles", 1, 5, "버려진 차"), ("barrels", 3, 20, "연료통"), ("kits", 2, 9, "구급상자"), ("people", 1, 8, "숨은 시민")):
        if not low <= count[key] <= high:
            bad.append(f"sections.{key}: {what} 놓은 곳이 모두 {count[key]}곳입니다. {low}~{high}곳으로 하세요")
    used = {w_[1] for s in secs for w_ in s["waves"]} | {x[0] for s in secs for x in s.get("sleepers", [])} | {s["boss"]["foe"] for s in secs if "boss" in s}
    bad += [f"foes.{f}: 어느 구역에도 안 나옵니다" for f in d["foes"] if f not in used]
    first, late = set(), 0
    for i, s in enumerate(secs):
        new = {w_[1] for w_ in s["waves"]} - first
        first |= new
        late += bool(new) and i > 0
    if late < 2:
        bad.append("sections.waves: 새 적이 나중에 나오는 구역이 둘은 있어야 합니다. 처음부터 다 나오면 뒤로 갈수록 볼 것이 없습니다")
    for s in secs:
        most = sum(w_[2][0] + w_[2][1] * d["players"] for w_ in s["waves"])
        if most > 560:
            bad.append(f"sections[{s['id']}].waves: 모두 {most}마리입니다. 560 아래로 줄이세요. 화면이 느려지고 안 나오는 적이 생깁니다")
        if d["text"].get("board") and s["kind"] == "march" and "trip" in s and math.dist(s["trip"], s["stop"]) > 45:
            bad.append(f"sections[{s['id']}].trip: stop 에서 45타일 안에 두세요")
    air = {f for f, n in d["foes"].items() if n in stats and stats[n]["flyer"]}
    if air and all(cast.barrel_gun(stats, n)["air_weapon"] >= 130 for n in (d["units"]["hero"], d["units"]["soldier"]) if n in stats):
        bad.append(f"foes.{sorted(air)[0]}: 나는 적인데 hero 도 soldier 도 공중을 못 때립니다")

    # 수치의 폭
    inf = d["infection"]
    between(bad, "infection.seconds", inf["seconds"], 25, 120)
    between(bad, "infection.bites", inf["bites"], 2, 6)
    between(bad, "infection.returns", inf["returns"], 1, 4)
    between(bad, "vehicle.crush", d["vehicle"]["crush"], .5, 4, "더 빠르면 차에 탄 동안 근접 적이 아무것도 못 합니다")
    bx, by = d["barrel"]["blast"]
    if not (6 <= bx <= 14 and 4 <= by <= 12):
        bad.append(f"barrel.blast: [{bx}, {by}]. 너비 6~14, 높이 4~12 로 하세요")
    between(bad, "skills 의 수", len(d["skills"]), 2, 4)
    if [s["kills"] for s in d["skills"]] != sorted({s["kills"] for s in d["skills"]}):
        bad.append("skills.kills: 앞에서부터 커져야 합니다")
    for i, s in enumerate(d["skills"]):
        where = f"skills[{i}]"
        if s["kind"] not in ("guard", "heal", "sweep"):
            bad.append(f"{where}.kind: guard, heal, sweep 중에서 고르세요")
            continue
        between(bad, where + ".every", s["every"], 6, 90)
        if s["kind"] != "heal":
            if "power" not in s:
                bad.append(f"{where}.power: 빠졌습니다. {form.SKILL['power'][3]}")
            else:
                between(bad, where + ".power", s["power"], 1, 5 if s["kind"] == "guard" else 6)
                if s["kind"] == "guard" and s["power"] * 3 > s["every"]:
                    bad.append(f"{where}: 무적이 전체의 {s['power'] / s['every']:.0%} 입니다. 3분의 1 아래로 하세요")
        elif "power" in s:
            bad.append(f"{where}.power: heal 에는 안 적습니다")
        elif s["every"] < 25:
            bad.append(f"{where}.every: heal 이 {s['every']}초마다입니다. 25 넘게 하세요. 거의 안 죽습니다")
        if len(s["name"]) > 14:
            bad.append(f"{where}.name: 14자를 넘습니다")
    u = d["units"]
    if not bad and set(cast.fighters(d)) <= set(d["stats"]):
        hero = u["hero"]
        for f in d["small"]:
            name = d["foes"][f]
            shots = math.ceil(d["stats"][name]["hp"] / cast.hit(d, stats, hero, name))
            if shots > 5:
                bad.append(f"stats.{hero}.damage: 작은 적 {f} 를 잡는 데 {shots}발이 듭니다. 5발 아래로 하세요. 떼를 쓸어 담는 맛이 없습니다")
            blows = d["stats"][hero]["hp"] / cast.hit(d, stats, name, hero)
            if blows < 25:
                bad.append(f"stats.{hero}.hp: 작은 적 {f} 에게 {blows:.0f}대 맞으면 죽습니다. 25대 넘게 버티게 하세요. 떼에 한 번 싸이면 끝입니다")
        for s in secs:
            if "boss" in s:
                boss = d["foes"][s["boss"]["foe"]]
                feel = [cast.FACTOR[cast.barrel_gun(stats, x)["ground_dmg_type"]][cast.size(stats, boss)] for x in (hero, u["soldier"])]
                if max(feel) < .5:
                    bad.append(f"sections[{s['id']}].boss.foe: 사람과 병사의 피해가 {boss}({cast.size(stats, boss)}) 에게 {max(feel):.0%} 만 들어갑니다. 크기가 다른 보스를 고르거나 유닛을 바꾸세요(--units)")
        if d["stats"][u["barrel"]]["hp"] > 4 * cast.hit(d, stats, hero, u["barrel"]):
            bad.append(f"stats.{u['barrel']}.hp: 연료통을 터뜨리는 데 {math.ceil(d['stats'][u['barrel']]['hp'] / cast.hit(d, stats, hero, u['barrel']))}발이 듭니다. 가스통은 무엇으로 때려도 한 발에 0.5 만 깎이니 1(두 발)이나 2(네 발)로 하세요")
        if d["stats"][u["commander"]]["hp"] < 3 * d["stats"][u["soldier"]]["hp"]:
            bad.append(f"stats.{u['commander']}.hp: 대장이 병사 체력의 3배는 되어야 합니다. 떼가 대장을 노려서 한순간에 집니다")
    return bad


GOOD_CODES = {2, 3, 4, 6, 7}


def colors(d) -> list[str]:
    """색이 빠진 글과 알록달록한 글을 찾는다."""
    bad, goal = [], d["text"]["objectives"]
    for code, what in (("\x03", "제목에 노랑(\\u0003)"), ("\x07", "이기는 법에 초록(\\u0007)"), ("\x06", "지는 법에 빨강(\\u0006)"), ("\x04", "이름과 숫자에 흰색(\\u0004)")):
        if code not in goal:
            bad.append(f"text.objectives: {what}을 넣으세요")
    texts = [(f"text.{k}", v) for k, v in d["text"].items() if k not in ("objectives", "briefing", "forces", "board")]
    texts += [(f"sections[{s['id']}].text.{k}", v) for s in d["sections"] for k, v in s["text"].items() if k != "title"]
    texts += [(f"skills[{i}].text", s["text"]) for i, s in enumerate(d["skills"])]
    fork = d.get("options", {}).get("fork")
    texts += [("options.fork.ask", fork["ask"])] + [(f"options.fork.ways.{k}.text", w["text"]) for k, w in fork["ways"].items()] if fork else []
    for where, t in texts:
        used = {c for c in t if c in "\x03\x04\x06\x07"}
        if not used:
            bad.append(f"{where}: 색이 없습니다. 가야 할 곳은 노랑, 이름과 숫자는 흰색, 위험은 빨강, 잘된 일은 초록으로 그 낱말만 칠하세요")
        if len(used) > 3:
            bad.append(f"{where}: 색이 네 가지입니다. 세 가지까지만 쓰세요")
    for where, t in [("title", d["title"]), ("description", d["description"])] + [("text.briefing", t) for t in d["text"]["briefing"]]:
        if any(ord(c) < 32 and c != "\n" for c in t):
            bad.append(f"{where}: 대기실, 브리핑, 맵 제목에는 색을 넣지 않습니다. 게임 안과 색이 다르게 나옵니다")
    return bad


def words(d) -> list[str]:
    import recipe
    try:
        texts = recipe.every_text(d)
    except (ValueError, KeyError) as e:
        return [str(e).strip("'\"")]
    bad = []
    for where, t in texts:
        for c in t:
            if ord(c) < 32 and c not in "\n" and ord(c) not in GOOD_CODES:
                bad.append(f"{where}: 색 코드 0x{ord(c):02X} 는 쓰지 않습니다. 2 기본, 3 노랑, 4 흰색, 6 빨강, 7 초록만 씁니다")
        if re.search(r"[을를이가은는과와]\((?:를|을|가|이|는|은|와|과)\)", t):
            bad.append(f"{where}: '을(를)' 꼴을 화면에 내지 마세요. {{commander|이}} 처럼 적으면 맞는 조사가 붙습니다")
        if form.CLOCK.search(t):
            bad.append(f"{where}: '{form.CLOCK.search(t)[0]}' 라고 적으면 실제 시간과 어긋납니다. 화면 시계는 실제보다 1.5배 빠릅니다. hold 의 시간은 {{clock}} 으로 적으세요")
        if re.search(r"좀비 시티|scmscx", t, re.I):
            bad.append(f"{where}: 배운 맵의 제목을 쓰지 마세요")
    bad += colors(d)
    names = {}
    for unit, name in d["names"].items():
        if name in names:
            bad.append(f"names.{unit}: {names[name]} 과 이름이 같습니다({name}). 화면에서 구별이 안 됩니다")
        names[name] = unit
    say = [t for _w, t in texts if re.search("[가-힣]", t)]
    joined = "\n".join(say)
    hints = {"연료통을 터뜨리는 법(A 를 누르고 찍기)": (r"\bA\b", "text.objectives 나 처음 연료통이 나오는 구역의 goal"),
             "죽으면 좀비가 되는 것": (d["names"].get(d["units"]["soldier"], "\0"), "text.turned 에 {soldier} 와 {bites}")}
    for what, (pattern, where) in hints.items():
        if not re.search(pattern if pattern.startswith("\\b") else re.escape(pattern), joined if "A" in pattern[:4] else recipe.Say(d)("turned")):
            bad.append(f"{where}: {what} 을 알려 주지 않습니다. 모르면 못 하는 조작입니다")
    if len(d["title"]) > 28:
        bad.append("title: 28자를 넘습니다")
    if len(d["text"]["briefing"]) < 3:
        bad.append("text.briefing: 세 줄 이상으로 나눠 적으세요")
    return bad


def _path(d):
    w, h = d["map"]["size"]
    pts = [(d["camp"]["army"][0] / w, d["camp"]["army"][1] / h)] + [(s["stop"][0] / w, s["stop"][1] / h) for s in d["sections"]]
    return [_along(pts, k / 15) for k in range(16)]


def _along(pts, t):
    total = sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) or 1
    want = t * total
    for a, b in zip(pts, pts[1:]):
        q = math.dist(a, b)
        if want <= q and q:
            return a[0] + (b[0] - a[0]) * want / q, a[1] + (b[1] - a[1]) * want / q
        want -= q
    return pts[-1]


def likeness(d, other, name) -> list[str]:
    """예시나 앞서 만든 설계와 닮았으면 거절한다. 뒤집거나 돌린 것도 같은 것으로 센다."""
    bad, a = [], _path(d)
    b = _path(other)
    turns = [lambda x, y: (x, y), lambda x, y: (1 - x, y), lambda x, y: (x, 1 - y), lambda x, y: (1 - x, 1 - y),
             lambda x, y: (y, x), lambda x, y: (1 - y, x), lambda x, y: (y, 1 - x), lambda x, y: (1 - y, 1 - x)]
    gap = min(sum(math.dist(p, f(*q)) for p, q in zip(a, b)) / len(a) for f in turns)
    if gap < .13:
        bad.append(f"sections 의 stop: {name} 과 나아가는 길이 거의 같습니다(돌리거나 뒤집은 것도 셉니다). 구도를 새로 잡으세요")
    order, theirs = [s["kind"] for s in d["sections"]], [s["kind"] for s in other["sections"]]
    if order == theirs:
        bad.append(f"sections 의 kind: {name} 과 차례가 똑같습니다. 구역의 수나 차례를 바꾸세요")
    waves = [sorted(map(str, ((w[0], w[2]) for w in s["waves"]))) for s in d["sections"]]
    same = sum(w in [sorted(map(str, ((q[0], q[2]) for q in s["waves"]))) for s in other["sections"]] for w in waves)
    if same > 1:
        bad.append(f"sections.waves: {name} 과 떼의 때와 수가 똑같은 구역이 {same}곳입니다. 새로 짜세요")

    def lines(x):
        out = {v if isinstance(v, str) else "\n".join(v) for v in x["text"].values()} | {v for s in x["sections"] for v in s["text"].values()} | {s["text"] for s in x["skills"]}
        return {re.sub(r"[\x00-\x1f\s]+", " ", t).strip() for t in out}
    both = lines(d) & lines(other)
    if len(both) > 2:
        bad.append(f"text: {name} 과 똑같은 글이 {len(both)}개입니다. 새로 쓰세요: {', '.join(sorted(both)[:3])}")
    keys = [u for u in d["stats"] if u in other["stats"]]
    if keys and sum(d["stats"][u] == other["stats"][u] for u in keys) > len(keys) * .6:
        bad.append(f"stats: {name} 과 능력치가 대부분 같습니다. 이 맵의 적과 물량에 맞춰 새로 정하세요")
    return bad
