"""설계만 읽고 거르는 최소 품질: 수치의 폭, 글, 다른 설계와 닮은 정도. 땅은 land.py, 난이도는 balance.py 가 본다.

못 노는 것만 거절한다. 취향일 수 있는 것은 d["notes"] 에 적어 알려 주기만 한다.
"""
from __future__ import annotations

import copy
import math
import re

import cast
import form
import land


def between(bad, where, v, low, high, why=""):
    if not low <= v <= high:
        bad.append(f"{where}: {v}. {low}~{high} 로 하세요{'. ' + why if why else ''}")


def design(d, stats, cast_ok=True) -> list[str]:
    bad, note, size, secs = [], d["notes"], d["map"]["size"], d["sections"]
    low, high = d["minutes"]
    if not 1 <= low < high <= 120:
        bad.append("minutes: [가장 짧게, 가장 길게] 를 1~120 분 안에서 적으세요")
    if len(d["dilemmas"]) < 2:
        bad.append("dilemmas: 플레이어가 계속 할 고민을 두 가지 이상 먼저 적으세요. 놓는 것마다 여기에 비춰 봅니다")
    ts = d["map"]["tileset"]
    if ts not in land.SETS or any(v not in land.SIZES for v in size):
        return bad + [f"map: 타일셋은 {sorted(land.SETS)}, 가로세로는 {land.SIZES} 중에서 고르세요"]
    _name, floors, walls, soft = land.SETS[ts]
    if d["map"]["floor"] not in floors:
        bad.append(f"map.floor: {d['map']['floor']}. 이 타일셋에서는 {', '.join(floors)}")
    ground = d["land"]
    if not land.shapes(d):
        bad.append("land: rooms, streets(붓) 나 halls, corridors(타일) 로 걸을 땅을 그리세요")
    if land.brushed(d) and (not ground["walls"] or ground["walls"][-1][1] is not None):
        bad.append("land.walls: 붓으로 그릴 때는 벽이나 물을 적고, 맨 뒤 줄의 도형은 null 로 두세요. 나머지 자리를 모두 채웁니다")
    bad += [f"land.walls: {n}. 이 타일셋에서는 {', '.join(walls)}. 다른 지형은 걸어 올라갈 수 있거나 경계가 깨집니다" for n, _s in ground["walls"] if n not in walls]
    for key in ("marks", "paint"):
        bad += [f"land.{key}: {row[0]}. 이 타일셋에서는 {', '.join(soft)}" for row in ground[key] if row[0] not in soft]
    bad += [f"land.floors.{k}: {v}. 이 타일셋에서는 {', '.join({*floors, *soft})}. halls 에 있는 방이어야 합니다" for k, v in ground["floors"].items() if v not in {*floors, *soft} or k not in ground["halls"]]
    bad += [f"land.marks: {n} 의 문턱 {v}. -0.6~0.8 로 하세요" for n, v in ground["marks"] if not -.6 <= v <= .8]
    between(bad, "land.decor", ground["decor"], 0, .15)
    bad += [f"land.halls.{k}: 타일로 까는 방은 b(네모)만 됩니다" for k, s in ground["halls"].items() if s[0] != "b"]
    for s in ground["corridors"]:
        pts = list(zip(s[2::2], s[3::2])) if s[0] == "r" else []
        if s[0] not in ("b", "r") or any(a != c and b != e for (a, b), (c, e) in zip(pts, pts[1:])):
            bad.append(f"land.corridors: {s} 는 b 이거나, 가로세로로만 꺾이는 r 이어야 합니다")
    thin = [s for s in ground["streets"] + ground["corridors"] if s[0] == "r" and s[1] < 2]
    if thin:
        bad.append(f"land: 반폭 {thin[0][1]} 인 길이 있습니다. 2 넘게 하세요. 유닛이 끼입니다")

    # 구역의 짜임. 무엇을 몇 개 넣고 어떤 차례로 할지는 설계가 정한다
    between(bad, "sections 의 수", len(secs), 1, 12)
    if len({s["id"] for s in secs}) != len(secs) or not all(re.fullmatch(r"[a-z][a-z0-9_]*", s["id"]) for s in secs):
        bad.append("sections 의 id: 영문 소문자로, 서로 다르게 적으세요")
    kinds = [s["kind"] for s in secs]
    if any(a == b == c for a, b, c in zip(kinds, kinds[1:], kinds[2:])):
        note.append("같은 종류의 구역이 세 번 잇달아 나옵니다. 구역마다 다른 일이 하나씩 있는지 보세요")
    if len(set(kinds)) == 1 and len(kinds) > 2:
        note.append(f"구역이 모두 {kinds[0]} 입니다")
    foes = {w[1] for s in secs for w in s["waves"]} | {x[0] for s in secs for x in s["sleepers"]} | {b["foe"] for s in secs for b in s["bosses"]}
    bad += [f"foes.{f}: 어느 구역에도 안 나옵니다" for f in d["foes"] if f not in foes]
    if not foes:
        bad.append("sections: 적이 하나도 안 나옵니다")
    for s in secs:
        most = sum(w[2][1] for w in s["waves"])
        if any(w[2][1] > 250 for w in s["waves"]):
            bad.append(f"sections[{s['id']}].waves: 가득 찼을 때 한 무리가 250마리를 넘습니다. 나오는 곳이나 때를 나누거나 headcount.grow 를 줄이세요")
        if s["waves"] and not any(w[2][0] for w in s["waves"]):
            bad.append(f"sections[{s['id']}].waves: 혼자일 때 떼가 하나도 안 나옵니다. 적어도 하나는 1 이상으로 하세요")
        if most > 700:
            bad.append(f"sections[{s['id']}].waves: 한 번에 도는 떼가 모두 {most}마리입니다. 700 아래로 줄이세요. 화면이 느려지고 안 나오는 적이 생깁니다")
        if s["kind"] == "march" and s["end"] == "clear" and not s["waves"] and not s["sleepers"]:
            note.append(f"{s['id']}: 떼가 없어 걷기만 합니다")
        if s["kind"] in ("seek", "boss", "escort", "raze") and s["waves"] and not s["loop"]:
            note.append(f"{s['id']}: loop 가 없어 떼가 한 번만 나옵니다. 그 뒤로는 조용합니다")
        if d["death"]["as"] == "stay" and d["death"]["revive"] == "every" and not s["nests"]:
            note.append(f"{s['id']}: nests 가 없어 좀비가 된 사람이 이 구역에서 다시 안 나옵니다")
    if not cast_ok or bad:
        return bad
    note += cast.remarks(d, stats)
    air = [f for f, n in d["foes"].items() if stats[n]["flyer"]]
    ours = [h["unit"] for h in d["heroes"]] + cast.troop(d) + [d["units"][r] for r in ("commander", "vehicle") if r in d["units"]]
    if air and not any(cast.hits_air(stats, n) for n in ours):
        bad.append(f"foes.{air[0]}: 나는 적인데 우리 쪽에 하늘을 때리는 유닛이 하나도 없습니다")
    if air and any(b["foe"] in air for s in secs for b in s["bosses"]) and not any(cast.hits_air(stats, h["unit"]) for h in d["heroes"]):
        note.append("나는 보스를 사람이 못 때립니다. 부대나 차만 때릴 수 있습니다")
    for i, s in enumerate(d["skills"]):
        if s["kind"] != "unit":
            between(bad, f"skills[{i}].power", s["power"], 0, {"guard": 20, "sweep": 20, "ally": 12}.get(s["kind"], 0))
    if any(s["vehicles"] for s in secs):
        between(bad, "vehicle.crush", d["vehicle"]["crush"], 0, 8)
    if any(s["barrels"] for s in secs):
        bx, by = d["barrel"]["blast"]
        if not (4 <= bx <= 20 and 3 <= by <= 16):
            bad.append(f"barrel.blast: [{bx}, {by}]. 너비 4~20, 높이 3~16 으로 하세요")
        barrel = d["units"]["barrel"]
        shots = math.ceil(d["stats"][barrel]["hp"] / max([cast.hit(d, stats, h["unit"], barrel) for h in d["heroes"] if cast.hits_ground(stats, h["unit"])], default=.5))
        if shots > 6:
            bad.append(f"stats.{d['units']['barrel']}.hp: 연료통을 터뜨리는 데 {shots}발이 듭니다. 여섯 발 안에 터지게 낮추세요. 가스통은 무엇으로 때려도 한 발에 0.5 만 깎이니 1(두 발)이나 2(네 발)로 하세요")
    import recipe
    # 체감은 설계가 정한다. 여기서는 숫자를 말로 바꿔 알려 준다
    for h in d["heroes"]:
        name = h["unit"]
        if not cast.guns(stats, name) or not d["small"]:
            continue
        foe = d["foes"][d["small"][0]]
        shots = math.ceil(d["stats"][foe]["hp"] / cast.hit(d, stats, name, foe))
        blows = d["stats"][name]["hp"] / cast.hit(d, stats, foe, name)
        note.append(f"{d['names'][name]}: {d['names'][foe]}{recipe.josa(d['names'][foe], '을')} {shots}발에 잡고, {blows:.0f}대 맞으면 죽습니다")
    for s in secs:
        for b in s["bosses"]:
            boss = d["foes"][b["foe"]]
            feel = max(cast.FACTOR[cast.gun_of(stats, x)["ground_dmg_type"]][cast.size(stats, boss)] for x in ours if cast.guns(stats, x))
            if feel < .5:
                note.append(f"{s['id']}: 우리 쪽 피해가 {d['names'][boss]} 에게 {feel:.0%} 만 들어갑니다. 크기가 다른 보스나 다른 피해 종류를 생각해 보세요(--units)")
    return bad


GOOD_CODES = {2, 3, 4, 6, 7}


def words(d) -> list[str]:
    import recipe
    try:
        texts = recipe.every_text(d)
    except (ValueError, KeyError) as e:
        return [str(e).strip("'\"")]
    bad, note = [], d["notes"]
    spare = [k for k in d["text"] if not form.used(d) & set(form.TEXTS[k][1].split())]
    if spare:
        note.append(f"text 의 {', '.join(spare)} 는 이 설계에서는 안 나옵니다")
    clocks = {s["seconds"] for s in d["sections"] if "seconds" in s}
    for where, t in texts:
        for c in t:
            if ord(c) < 32 and c not in "\n" and ord(c) not in GOOD_CODES:
                bad.append(f"{where}: 색 코드 0x{ord(c):02X} 는 확인하지 못한 색입니다. 2 기본, 3 노랑, 4 흰색, 6 빨강, 7 초록만 씁니다")
        if re.search(r"[을를이가은는과와]\((?:를|을|가|이|는|은|와|과)\)", t):
            bad.append(f"{where}: '을(를)' 꼴을 화면에 내지 마세요. {{commander|이}} 처럼 적으면 맞는 조사가 붙습니다")
        for n, unit in form.CLOCK.findall(t):
            if int(n) * (60 if unit == "분" else 1) not in clocks:
                note.append(f"{where}: '{n}{unit}' 라고 적었습니다. 화면 시계는 실제보다 1.5배 빠릅니다. 구역의 시계는 {{clock}} 으로 적으면 늘 맞습니다")
    names = {}
    for unit, name in d["names"].items():
        if name in names:
            bad.append(f"names.{unit}: {names[name]} 과 이름이 같습니다({name}). 화면에서 구별이 안 됩니다")
        names[name] = unit
    joined, say = "\n".join(t for _w, t in texts), recipe.Say(d)
    if any(s["barrels"] for s in d["sections"]) and not re.search(r"\bA\b", joined):
        bad.append("text.objectives 나 처음 연료통이 나오는 구역의 goal: 연료통은 A 를 누르고 찍어야 때린다는 것을 알려 주세요. 모르면 못 합니다")
    if d["death"]["as"] == "turn" and d["names"][d["units"]["soldier"]] not in say("turned"):
        bad.append("text.turned: 누구를 몇 명 물어야 돌아오는지 {soldier} 와 {bites} 로 알려 주세요")
    if d["death"]["out"] == "defeat" and not re.search(r"끝|집니다|졌|진다|탈락", say("down")):
        note.append("text.down: 이 사람은 여기서 집니다. 그 말이 글에 있는지 보세요")
    if d["death"]["revive"] == "chapter" and not any(s["revive"] for s in d["sections"]):
        note.append("sections.revive: 켠 구역이 없어 새 군인을 받는 대목이 없습니다. 배운 맵은 큰 대목이 바뀔 때마다 줍니다")
    if len(d["title"]) > 28:
        bad.append("title: 28자를 넘습니다")
    dull = [w for w, t in texts if w.split("[")[0].split(".")[0] in ("sections", "skills", "offers", "options", "text") and not w.endswith((".title", "board")) and "forces" not in w and "briefing" not in w
            and not any(ord(c) in (3, 4, 6, 7) for c in t)]
    if any("objectives" in w for w in dull):
        note.append("text.objectives: 색이 없습니다. 제목 노랑, 이기는 법 초록, 지는 법 빨강, 이름과 숫자 흰색으로 칠하면 한눈에 보입니다")
    if len(dull) * 2 > len(texts) - len(d["names"]):
        note.append(f"글 {len(dull)}개에 색이 없습니다. 갈 곳은 노랑, 이름과 숫자는 흰색, 위험은 빨강, 잘된 일은 초록으로 그 낱말만 칠하세요")
    for where, t in texts:
        if where in ("title", "description") or "briefing" in where:
            if any(ord(c) < 32 and c != "\n" for c in t):
                bad.append(f"{where}: 대기실, 브리핑, 맵 제목에는 색을 넣지 않습니다. 게임 안과 색이 다르게 나옵니다")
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
    other = form.expand(copy.deepcopy(other))
    bad, a, b = [], _path(d), _path(other)
    turns = [lambda x, y: (x, y), lambda x, y: (1 - x, y), lambda x, y: (x, 1 - y), lambda x, y: (1 - x, 1 - y),
             lambda x, y: (y, x), lambda x, y: (1 - y, x), lambda x, y: (y, 1 - x), lambda x, y: (1 - y, 1 - x)]
    if min(sum(math.dist(p, f(*q)) for p, q in zip(a, b)) / len(a) for f in turns) < .11:
        bad.append(f"sections 의 stop: {name} 과 나아가는 길이 거의 같습니다(돌리거나 뒤집은 것도 셉니다). 구도를 새로 잡으세요")
    order, theirs = [s["kind"] for s in d["sections"]], [s["kind"] for s in other["sections"]]
    if order == theirs and len(order) > 2:
        bad.append(f"sections 의 kind: {name} 과 차례가 똑같습니다. 구역의 수나 차례를 바꾸세요")
    elif len(order) >= 5 and order[:5] == theirs[:5]:
        d["notes"].append(f"앞 다섯 구역의 차례가 {name} 과 같습니다")

    def beats(x):
        out = [sorted(str((w[0], w[2])) for w in s["waves"]) for s in x["sections"]]
        return [o for o in out if len(o) > 2]
    yours = beats(other)
    same = sum(w in yours for w in beats(d))
    if same > 1:
        bad.append(f"sections.waves: {name} 과 떼의 때와 수가 똑같은 구역이 {same}곳입니다. 새로 짜세요")

    def lines(x):
        out = {v if isinstance(v, str) else "\n".join(v) for v in x["text"].values()} | {v for s in x["sections"] for v in s["text"].values()} | {s["text"] for s in x["skills"]}
        return {re.sub(r"[\x00-\x1f\s]+", " ", t).strip() for t in out}
    both = lines(d) & lines(other)
    if len(both) > 3:
        bad.append(f"text: {name} 과 똑같은 글이 {len(both)}개입니다. 새로 쓰세요: {', '.join(sorted(both)[:3])}")
    keys = [u for u in d["stats"] if u in other["stats"]]
    if len(keys) > 4 and sum(d["stats"][u] == other["stats"][u] for u in keys) > len(keys) * .6:
        bad.append(f"stats: {name} 과 능력치가 대부분 같습니다. 이 맵의 적과 물량에 맞춰 새로 정하세요")
    if bad:
        bad.append("사용자가 일부러 비슷하게 해 달라고 했으면 그 말을 bend.similar 에 적으세요")
    return bad
