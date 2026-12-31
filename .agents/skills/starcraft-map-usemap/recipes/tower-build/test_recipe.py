"""배운 맵 없이 도는 시험. 갈래를 나눠 따로 돌린다(한꺼번에 돌리면 몇 분 걸린다).

    python3 test_recipe.py 형식 | 땅 | 규칙 | 모의 | 말 | 저장      갈래 하나
    python3 test_recipe.py                                      모두 차례로
"""
import copy
import glob
import os
import sys
import tempfile

import kit
from kit import RecipeError
import balance
import design
import land
import recipe
import replay
import script

EXAMPLES = {os.path.basename(p)[:-5]: design.read(p) for p in sorted(glob.glob(os.path.join(kit.HERE, "examples", "*.json")))}
FAILS = []


def ok(name, good, why=""):
    print(("  통과  " if good else "  실패  ") + name + (f": {why}" if why and not good else ""))
    if not good:
        FAILS.append(name)


def refused(name, data, word, step=design.Design):
    """이 설계를 그 말과 함께 거절하는가."""
    try:
        step(data)
    except RecipeError as e:
        ok(name, word in str(e), str(e)[:300])
        return
    ok(name, False, "거절하지 않았습니다")


def but(base, **changes):
    """rules__ready=값 꼴로 칸을 바꾼 설계. ... 을 주면 칸을 뺀다."""
    out = copy.deepcopy(base)
    for path, v in changes.items():
        at, keys = out, [int(k) if k.isdigit() else k for k in path.split("__")]
        for k in keys[:-1]:
            at = at[k]
        if v is ...:
            at.pop(keys[-1], None)
        else:
            at[keys[-1]] = v
    return out


def pick(test):
    return next(d for d in EXAMPLES.values() if test(d))


OWN = pick(lambda d: d["rules"]["open"] == "자기 길")
ZERG = pick(lambda d: d["builder"]["race"] == "저그")
TOSS = pick(lambda d: d["builder"]["race"] == "프로토스")
TERRAN = pick(lambda d: d["builder"]["race"] == "테란")


# --- 형식 ---

def form():
    for name, d in EXAMPLES.items():
        design.Design(d)
        ok(f"예시 {name} 을 읽는다", True)
    try:
        design.Design({})
    except RecipeError as e:
        ok("빈 설계에 정할 것을 모두 알려 준다", all(w in str(e) for w in ("land", "lanes", "towers", "waves", "rules", "text")))
    refused("모르는 칸", but(ZERG, rules__speed=3), "모르는 칸")
    refused("한 번뿐인 종류를 두 번", but(ZERG, foes__ling__unit="히드라"), "이미 씁니다")
    refused("다른 종족의 건물", but(ZERG, towers__0__build="포토 캐논"), "프로토스 일꾼이 짓습니다")
    refused("걸어 다니는 포탑", but(ZERG, arms__sunken__unit="마린"), "못 옮겨야")
    refused("스스로 풀리는 듀크", but(TERRAN, arms__tank__unit="Edmund Duke (Siege Mode)"), "듀크")
    refused("다른 종족 땅에만 서는 포탑", but(TERRAN, arms__tank__unit="성큰"), "저그 땅")
    refused("랜덤의 몫이 2의 거듭제곱이 아님", but(TERRAN, towers__0__roll=[{"weight": 3, "arm": "tank"}]), "weight")
    refused("크리터를 비콘에 올림", but(ZERG, shop__clerk="Kakaru (Twilight)"), "크리터")
    refused("끝이 없는 길에서 놓치면 지는 규칙", but(TOSS, rules__lose={"by": "목숨", "who": "저마다", "count": 10}), "끝이 있어야")
    refused("끝이 있는 길에서 쌓이면 지는 규칙", but(ZERG, rules__lose={"by": "쌓이면", "who": "다 함께", "count": 40}, rules__board="없음"), "도는 길")
    refused("목숨이 없는데 목숨을 판다", but(ZERG, rules__lose={"by": "닿으면", "who": "다 함께"}, rules__board="없음"), "목숨이 없습니다")
    refused("혼자면 적이 안 나오는 자리", but(TOSS, lanes__3__seat=1), "혼자 앉아도")
    refused("하늘을 못 쏘는데 날아온다", but(ZERG, foes__ling__unit="뮤탈", shop__goods=[g for g in ZERG["shop"]["goods"] if g.get("gives", {}).get("worker")], shop__rooms=[{**ZERG["shop"]["rooms"][0], "pads": ZERG["shop"]["rooms"][0]["pads"][:1]}],
                                       arms={"sunken": ZERG["arms"]["sunken"]}), "하늘을 쏠 수")
    refused("쓸 데가 하나뿐", but(ZERG, shop=None, pay__kills={"every": 5, "who": "잡은 사람", "gives": {"worker": 1}}, arms={"sunken": ZERG["arms"]["sunken"]}, foes__boss1__gives=...), "쓸 데가 하나")
    refused("글에 색이 없다", but(ZERG, text__defeat="졌습니다"), "색이 없습니다")
    refused("조사를 괄호로", but(ZERG, text__poor="{빨강}시민이(가) 부족합니다"), "을(를)")
    refused("큰따옴표", but(ZERG, text__start='{노랑}"지으세요"'), "큰따옴표")
    refused("한꺼번에 너무 많이", but(ZERG, waves__0__foes=[dict(ZERG["waves"][0]["foes"][0], batch=20)]), "12마리")
    refused("다 나오기 전에 다음 웨이브", but(ZERG, waves__0__foes=[dict(ZERG["waves"][0]["foes"][0], gap=20)]), "다음 웨이브까지는")
    refused("목숨을 사람 수마다 적으면 보정 칸으로 보낸다", but(ZERG, rules__lose__count=[20, 30, 40, 50]), "몇 명이 하든 같습니다")
    refused("보정 칸은 정해진 것만", but(ZERG, options={"by_people": {"start": [1, 2, 3, 4]}}), "by_people")
    for name, d in EXAMPLES.items():
        one = design.Design(d)
        ok(f"{name}: 보정이 꺼져 있고 몇 명이 하든 적의 수, 체력, 목숨이 같다", not one.by_people and all(len(set(t)) == 1 for t in (one.crowd, one.tough, one.limit, one.opens)))
    refused("겹치기 두 가지를 한꺼번에", but(TOSS, options={"stack": {"spots": [[21, 13]], "layers": 3, "name": "겹치는 자리"}, "eud_stack": True}, text__description="EUD 를 씁니다"), "하나만")
    refused("EUD 를 알리지 않음", but(TOSS, options={"eud_stack": True}), "EUD 를 쓴다고")
    # 글이 코드에 박혀 있지 않은가: 화면에 나오는 한글은 모두 설계에서 온 것이어야 한다
    import re
    for name, d in EXAMPLES.items():
        texts = script.Script(design.Design(d)).text()
        said = {re.sub(r"\\r\\n", " ", re.sub(r"\\x[0-9A-F]{2}", "", s)) for s in re.findall(r'Display Text Message\(Always Display, "((?:[^"\\]|\\.)*)"', texts)}
        words = " ".join(str(v) for v in [*d["text"].values(), *[w.get("say", "") for w in d["waves"]], *[a["name"] for a in d["arms"].values()], *[f["name"] for f in d["foes"].values()], *[g["name"] for g in (d["shop"] or {}).get("goods", [])], d["builder"]["name"]])
        words = design.TAG.sub("", words.replace("\\n", " ").replace("\n", " ")) + " 미네랄 가스 목숨 기"
        loose = {w for s in said for w in re.findall("[가-힣]+", s) if w not in words}
        ok(f"{name}: 설계에 없는 한글이 화면에 안 나온다", not loose, str(sorted(loose)[:8]))


# --- 땅 ---

def ground_of(data):
    d = design.Design(data)
    with tempfile.TemporaryDirectory() as folder:
        return d, land.build(d, os.path.join(folder, "t.scx"))[1]


def grounds():
    d, g = ground_of(ZERG)
    ok("예시 땅에 잘못이 없다", not g.faults, str(g.faults[:2]))
    ok("짓는 칸을 모두 막아도 길이 이어진다", bool(g.road) and not g.road & g.free)
    ok("크립은 길 위와 길 바로 윗줄에 안 퍼진다", all(g.fact[y][x][2] and g.fact[y + 1][x][2] for s in g.spots for x, y in s))
    road = next(o for o in ZERG["land"]["paint"] if o.get("note") == "얼음길")
    cut = [o if o is not road else {**o, "isom": "Snow"} for o in ZERG["land"]["paint"]]
    _d, bad = ground_of(but(ZERG, land__paint=cut))
    ok("길을 짓는 땅으로 깔면 거절한다", any("못 짓는" in f or "막힙니다" in f for f in bad.faults), str(bad.faults[:2]))
    _d, bad = ground_of(but(ZERG, land__creep=[[126, 2]]))
    ok("크립이 터에 안 닿으면 거절한다", any("creep" in f or "지을 자리" in f for f in bad.faults), str(bad.faults[:2]))
    away = copy.deepcopy(ZERG["shop"]["rooms"])
    away[0]["pads"][0] = [36, 16]
    _d, bad = ground_of(but(ZERG, shop__rooms=away))
    ok("걸어갈 수 없는 비콘을 거절한다", any("걸어갈 수 없습니다" in f for f in bad.faults), str(bad.faults[:2]))
    s = script.Script(design.Design(but(ZERG, lanes__1__path=[[121, 5], [7, 17], [64, 38]])))
    ok("남의 꺾이는 곳을 지나는 길을 알린다", bool(s.clashes()))


# --- 규칙(트리거) ---

def follow(data, here, kill=True, leave=None, limit=1500, build=True, seed=0):
    """한 판을 따라간다. kill 이면 적을 다 잡고, 아니면 그냥 둔다."""
    d = design.Design(data)
    s = script.Script(d)
    g, n, built = replay.Play(s, here, seed), 0, 0
    while g.time < limit and any(p not in g.ended for p in g.here):
        g.step(2)
        n += 1
        if leave and g.time > leave[1]:
            g.leave(leave[0])
            leave = None
        if kill and n % 4 == 0:
            for u in g.foes()[:14]:
                mine = [l["seat"] for i, l in enumerate(d.lanes, 1) if "seat" in l and g.inside(u, f"zone {i}") and l["seat"] in g.here]
                g.kill(u, mine[0] if mine else min(g.here))
        if build and n % 60 == 0 and built < 6:
            for p in sorted(g.here):
                x, y = d.seats[p - 1]["at"]
                g.units.append(replay.Unit(p, kit.name(d.towers[built % len(d.towers)]["id"]), (x + built * 2) * 32, y * 32))
            built += 1
        if d.shop and n % 50 == 0:
            for p in sorted(g.here):
                room = next(i for i, r in enumerate(d.rooms, 1) if p in r["seats"])
                for u in g.of(p, kit.name(d.clerk), f"wait {room}"):
                    g.put(u, f"pad {room}-{1 + n // 50 % len(d.goods)}")
    return g


def rules():
    for name, data in EXAMPLES.items():
        n = data["people"]
        for p in {1, n}:
            g = follow(data, [p])
            ok(f"{name}: {p}번 자리에 혼자 앉아도 끝까지 가서 이긴다", g.ended == {p: "Victory"}, f"{g.ended} 웨이브 {g.value('step')}")
        g = follow(data, [n], kill=False)
        ok(f"{name}: 안 막으면 진다", g.ended == {n: "Defeat"}, f"{g.ended} 웨이브 {g.value('step')}")
        if n > 2:
            g = follow(data, [1, 2, n], leave=(1, 90))
            ok(f"{name}: 한 명이 나가도 남은 사람이 함께 이긴다", {k: v for k, v in g.ended.items() if k != 1} == {2: "Victory", n: "Victory"}, f"{g.ended} 웨이브 {g.value('step')}")
    d = design.Design(ZERG)
    g = follow(ZERG, [1], limit=60)
    ok("콜로니가 성큰으로 바뀐다", len(g.of(1, "Zerg Sunken Colony")) >= 3 and not g.of(1, "Zerg Creep Colony"))
    fixed = {kit.name(a["id"]) for a in design.Design(TERRAN).arms.values()} | {kit.name(7)}
    g = follow(TERRAN, [2], limit=60, seed=3)
    ok("디팟이 랜덤 탑으로 바뀐다", not g.of(2, "Terran Supply Depot") and any(u.name in fixed and u.name != kit.name(7) for u in g.of(2)))
    # 겹치기: 탑이 하나 설 때마다 쌓아 둔 건물이 하나씩 없어진다
    spot = stack_spot(TOSS)
    d = design.Design(but(TOSS, options={"stack": {"spots": [spot], "layers": 4, "name": "겹치는 자리"}}))
    g = replay.Play(script.Script(d), [1])
    count, dummy = [], kit.name(d.dummy()[0])
    g.step(30)
    for _ in range(5):
        count.append(len(g.of(d.dummy()[1], dummy, "pile 1")))
        g.units.append(replay.Unit(1, kit.name(162), spot[0] * 32, spot[1] * 32))
        g.step(5)
    ok("겹치는 자리는 탑이 설 때마다 한 겹씩 열린다", count == [3, 2, 1, 0, 0], str(count))
    s = script.Script(design.Design(but(TOSS, options={"eud_stack": True}, text__description="겹쳐 짓기에 EUD 를 씁니다")))
    ok("EUD 항목을 켜면 건물 자리 크기만 바꾼다", s.memory() == [((0x662860 - 0x58A364) // 4 + 162, 0x200020)] and s.text().count("Set Memory") == 1)
    ok("끄면 EUD 가 한 줄도 없다", all("Set Memory" not in script.Script(design.Design(d)).text() for d in EXAMPLES.values()))


def stack_spot(data):
    x, y = data["seats"][0]["at"]
    return [int(x) + 1, int(y) + 1]


# --- 모의 ---

def measure():
    base = but(TOSS, people=1, aim=1, lanes=TOSS["lanes"][:1], seats=TOSS["seats"][:1], shop__rooms=[{**TOSS["shop"]["rooms"][0], "seats": [1]}])
    d, g = ground_of(base)
    lines, bad, _notes = balance.judge(d, g)
    ok("한 사람 맵으로 줄여도 기준을 넘는다", not bad, str(bad[:2]))
    field = balance.Field(d, g)
    rate = lambda **k: balance.wins(field, 1, k.pop("skill", .7), 4, **k)[0]
    ok("좋은 자리가 아무 데나보다 낫다", rate(spot=1.0) > rate(spot=0.0))
    ok("아무것도 안 하면 진다", rate(idle=True) == 0)
    for name, factor, word in (("너무 단단하면 거절한다", 12, "못 깹니다"), ("너무 약하면 거절한다", .02, "쯤입니다")):
        hard = copy.deepcopy(base)
        for f in hard["foes"].values():
            f["hp"] = max(1, round(f["hp"] * factor))
        _l, bad, _n = balance.judge(design.Design(hard), g)
        ok(name, any(word in b for b in bad), str(bad[:2]))
    p = replay.Play(script.Script(design.Design(TOSS)), [1])
    p.act(("Set Deaths", ["Player 3", "Terran Marine", "Set To", "5"]), 8)
    p.act(("Set Deaths", ["Player 9", "Terran Marine", "Set To", "5"]), 8)
    ok("빈자리와 P9 에 적은 값은 게임처럼 사라진다", not p.deaths[3, "Terran Marine"] and not p.deaths[9, "Terran Marine"])


# --- 사용자가 할 법한 말. 코드를 안 고치고 설계만으로 되는가 ---

def sayings():
    noboss = copy.deepcopy(ZERG)
    for k in ("boss1", "boss2"):
        noboss["foes"].pop(k)
    noboss["waves"] = [{**w, "foes": [g for g in w["foes"] if g["foe"] not in ("boss1", "boss2")]} for w in noboss["waves"]]
    space = but(ZERG, people=1, lanes=[{"path": [[8, 8], [8, 40], [56, 40]], "loop": False}], rules__open="모두", aim=1, rules__lose__count=20, land__size=[64, 64], land__tileset="Space", land__base="Space", land__doodads=0, land__shed=[24, 48, 40, 54],
                land__paint=[{"tile": "Platform", "box": [2, 2, 62, 46]}, {"tile": "Rusty Pit", "line": [[8, 8], [8, 40], [56, 40]], "wide": 5}, {"tile": "Plating", "box": [2, 47, 62, 62]}], land__creep=[[20, 30], [34, 30]],
                seats=[{"at": [26, 26]}], shop__rooms=[{"seats": [1], "wait": [32, 59], "pads": [[6, 53], [14, 53], [22, 58], [42, 58], [50, 53], [58, 53]], "sign": [0, -3], "price": [3, 0]}])
    rows = [
        ("보스 없이", noboss),
        ("10분짜리로", but(ZERG, rules__win={"by": "시간", "seconds": 600})),
        ("우주 기지로", space),
        ("아주 어렵게", but(ZERG, difficulty="아주 어려움")),
        ("하나만 놓쳐도 지게", but(ZERG, rules__lose={"by": "닿으면", "who": "다 함께"}, rules__board="잡은 수", text__board="잡은 수", shop__goods=[g for g in ZERG["shop"]["goods"] if "lives" not in g.get("gives", {})],
                           shop__rooms=[{**ZERG["shop"]["rooms"][0], "pads": ZERG["shop"]["rooms"][0]["pads"][:-1]}])),
        ("상점 없이 돈으로만", TERRAN),
        ("콜로니를 성큰이나 스포어로 골라 키우게", but(ZERG, towers=[{"build": "크립 콜로니", "name": "콜로니", "ore": 0, "gas": 0, "seconds": 1, "grow": [{"arm": "sunken", "ore": 5, "gas": 0, "seconds": 1}, {"arm": "spore", "ore": 4, "gas": 0, "seconds": 1}]}],
                                       arms={**ZERG["arms"], "spore": {"unit": "스포어", "name": "스포어", "damage": 40}}, pay__time={"every": 10, "gives": {"ore": 2}})),
        ("벙커 대신 미사일 터렛으로 하늘을 막게", but(TERRAN, towers=[t for t in TERRAN["towers"] if t["build"] != "벙커"] + [{"build": "미사일 터렛", "name": "터렛", "ore": 6, "gas": 0, "seconds": 1, "becomes": "turret"}],
                                       arms={**{k: a for k, a in TERRAN["arms"].items() if k != "marine"}, "turret": {"unit": "미사일 터렛", "name": "터렛", "damage": 60}}, upgrades=[u for u in TERRAN["upgrades"] if u["lab"] != "보병"])),
        ("다음 웨이브를 우리가 부르게", but(ZERG, shop__goods=ZERG["shop"]["goods"][:-1] + [{"name": "다음 웨이브", "cost": 0, "sign": "깃발", "call": True}])),
        ("놓친 적은 처음으로 돌아가게", but(ZERG, rules__lose={**ZERG["rules"]["lose"], "back": True})),
        ("500마리 잡으면 이기게", but(TERRAN, rules__win={"by": "수", "count": 500})),
        ("포토를 겹쳐 짓게", but(TOSS, options={"stack": {"spots": [stack_spot(TOSS)], "layers": 5, "name": "겹치는 자리"}})),
        ("성큰을 더 센 것으로 바꿔 달게", but(ZERG, shop__goods=ZERG["shop"]["goods"][:-1] + [{"name": "탱크로 바꾸기", "cost": 2, "sign": "발전기", "promote": ["sunken", "tank"]}], arms={**ZERG["arms"], "tank": {"unit": "시즈 탱크", "name": "고정 탱크", "damage": 200}})),
        ("사람 수에 맞춰 난이도를 조절해 줘", but(TERRAN, options={"by_people": {"crowd": [1, 1.5, 2, 2.5], "tough": [60, 75, 90, 100], "count": [15, 20, 25, 30]}},
                                    waves=[{**w, "foes": [{**g, "same": True} if TERRAN["foes"][g["foe"]].get("boss") else g for g in w["foes"]]} for w in TERRAN["waves"]])),
        ("혼자 하는 맵", but(ZERG, people=1, lanes=ZERG["lanes"][:1], seats=ZERG["seats"][:1], aim=1, rules__lose__count=20, shop__rooms=[{**ZERG["shop"]["rooms"][0], "seats": [1]}])),
    ]
    for words, data in rows:
        try:
            d = design.Design(data)
            s = script.Script(d)
            text = s.text()
            why = [] if words != "우주 기지로" else ground_of(data)[1].faults
            ok(f"'{words}'", bool(text) and not why, str(why[:2]))
        except RecipeError as e:
            ok(f"'{words}'", False, str(e)[:300])


# --- 저장된 맵 ---

def stored(data, path):
    d = design.Design(data)
    cli, _ground = land.build(d, path)
    recipe.finish(d, cli, script.Script(d), path)
    return d, cli, path


def shown(name, d, cli, path):
    """저장된 맵의 FORC 깃발, 트리거, 놓인 유닛으로 한 사람에게 처음부터 보이는 넓이를 잰다."""
    cli.run("chk", path, path + ".chk")
    with open(path + ".chk", "rb") as f:
        sections = recipe.read_sections(f.read())
    seen = recipe.sight(d, sections)
    size = {p: round(100 * len(s) / d.wide / d.high) for p, s in seen.items()}
    print(f"        {name}: 처음 보이는 넓이 {size} %")
    if d.share:
        ok(f"{name}: 모두가 같은 곳을 본다", len({frozenset(s) for s in seen.values()}) == 1, str(size))
    elif d.rules["open"] == "자기 길":
        peek = {(p, i) for i, lane in enumerate(d.lanes, 1) for p in seen if lane["seat"] != p for x, y in [*lane["path"], d.seats[lane["seat"] - 1]["at"]] if (int(x), int(y)) in seen[p]}
        ok(f"{name}: 남의 길과 자리가 하나도 안 보인다", not peek, f"(사람, 길) {sorted(peek)}")
        ok(f"{name}: 자기 길은 모두 보인다", all((int(x), int(y)) in seen[lane["seat"]] for lane in d.lanes for x, y in lane["path"]))
        ok(f"{name}: 한 사람에게 맵의 3분의 1 넘게 보이지 않는다", max(size.values()) <= 33, str(size))


def saved():
    """예시마다 맵을 만들어 저장된 값까지 본다. 난이도는 '모의' 갈래와 --check 가 본다."""
    with tempfile.TemporaryDirectory() as folder:
        for name, data in EXAMPLES.items():
            d = design.Design(data)
            path = os.path.join(folder, name + ".scx")
            cli, ground = land.build(d, path)
            s = script.Script(d)
            bad = ground.faults + s.clashes() + recipe.weapons_clash(d)
            try:
                recipe.finish(d, cli, s, path)
            except (RecipeError, kit.scmap.CliError) as e:
                bad.append(str(e))
            ok(f"{name}: 만들고 다시 읽은 값이 설계와 같다", not bad, str(bad[:2])[:400])
            ok(f"{name}: 저장한 맵이 다시 저장해도 같다", "통과" in cli.run("roundtrip", path))
            shown(name, d, cli, path)
        shown("여섯 방에 시야 공유를 켠 것", *stored(but(OWN, land__share=True), os.path.join(folder, "share.scx")))
        room = ZERG["shop"]["rooms"][0]
        d = design.Design(but(ZERG, land__decor=[["짐 레이너", room["pads"][0][0], 82.2]]))
        path = os.path.join(folder, "wall.scx")
        cli, _g = land.build(d, path)
        try:
            recipe.finish(d, cli, script.Script(d), path)
            ok("벽에 몸이 닿는 유닛을 놓으면 저장하지 않는다", False, "거절하지 않았습니다")
        except RecipeError as e:
            ok("벽에 몸이 닿는 유닛을 놓으면 저장하지 않는다", "놓을 수 없다" in str(e), str(e)[:200])
        d = design.Design(ZERG)
        rows = script.Script(d).units()
        ok("비콘마다 값만큼 남은 미네랄이 옆에 있다", [u[5] for u in rows if len(u) > 5] == [g["cost"] for r in d.rooms for g in d.goods if g["cost"]])
    names = list(EXAMPLES)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            got = design.kin(EXAMPLES[a], EXAMPLES[b])
            ok(f"{a} 와 {b} 는 서로 다른 맵이다", len(got) < 3, str(got))
    twin = but(ZERG, text__title="다른 이름", concept="다른 말")
    ok("글과 숫자만 고친 맵을 거절한다", bool(design.twins(twin, {"예시": ZERG})))
    ok("일부러 비슷하게 해 달라면 푼다", not design.twins({**twin, "like": "예시랑 비슷하게 해 주세요"}, {"예시": ZERG}))


PARTS = {"형식": form, "땅": grounds, "규칙": rules, "모의": measure, "말": sayings, "저장": saved}

if __name__ == "__main__":
    for part in sys.argv[1:] or PARTS:
        print(f"[{part}]")
        PARTS[part]()
    print(f"\n{'모두 통과' if not FAILS else '실패 ' + str(len(FAILS)) + '개: ' + ', '.join(FAILS)}")
    sys.exit(bool(FAILS))
