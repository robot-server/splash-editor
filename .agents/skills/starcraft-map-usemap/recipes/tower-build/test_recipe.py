"""배운 맵 없이 도는 시험. 갈래를 나눠 따로 돌린다(한꺼번에 돌리면 몇 분 걸린다).

    python3 test_recipe.py 형식 | 땅 | 규칙 | 모의 | 말 | 유닛 | 저장      갈래 하나
    python3 test_recipe.py                                      모두 차례로
"""
import copy
import glob
import os
import re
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
TERRAN = pick(lambda d: d["builder"]["race"] == "테란" and d.get("upgrades"))
AIR = pick(lambda d: d["pay"].get("milestones"))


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
    refused("다른 종족 땅에만 서는 포탑", but(TERRAN, arms__tank__unit="성큰"), "저그 땅")
    refused("랜덤의 몫이 2의 거듭제곱이 아님", but(TERRAN, towers__0__roll=[{"weight": 3, "arm": "tank"}]), "weight")
    refused("크리터를 비콘에 올림", but(ZERG, shop__clerk="Kakaru (Twilight Critter)"), "저 혼자")
    refused("끝이 없는 길에서 놓치면 지는 규칙", but(TOSS, lanes=[{**l, "loop": True} for l in TOSS["lanes"]]), "끝이 있어야")
    refused("성큰 맵에서 적의 길과 짓는 땅을 나눔", but(ZERG, land__apart=True), "길 위에 짓습니다")
    refused("포토 맵에서 적의 길과 짓는 땅을 나눔", but(TOSS, land__apart=True), "길 위에 짓습니다")
    refused("때리지 못하는 적이 길 위에 짓는 맵에 나온다", but(TOSS, foes__gol__unit="하이 템플러", shop__clerk="질럿"), "때리지 못해")
    ok("예시는 모두 일곱 자리를 다 쓴다", all(x["people"] == design.PEOPLE == len(x["seats"]) for x in EXAMPLES.values()))
    ok("사람 수를 안 적으면 최대인 일곱이다", design.Design(but(ZERG, people=...)).people == 7)
    few = dict(people=4, lanes=ZERG["lanes"][:4], seats=ZERG["seats"][:4], shop__rooms=[{**ZERG["shop"]["rooms"][0], "seats": [1, 2, 3, 4]}])
    refused("까닭 없이 자리를 남김", but(ZERG, **few), "자리를 남기지")
    ok("까닭을 적으면 적은 인원도 된다", design.Design(but(ZERG, fewer="사용자가 네 명이서만 하겠다고 함", **few)).people == 4)
    refused("길의 너비를 안 적음", but(ZERG, lanes__0__wide=...), "wide")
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
    refused("목숨을 사람 수마다 다르게 적음", but(ZERG, rules__lose__count=[20, 30, 40, 50]), "수 하나로")
    refused("세레브레이트 수와 목숨이 다름", but(AIR, rules__lose__count=20), "rules.hearts")
    refused("길을 막을 수 있는 맵의 총공격", but(ZERG, rules__assault=5), "rules.assault")
    ok("터렛을 짓는 맵에도 시야 비콘이 저절로 들어간다", len(design.Design(but(AIR, options=..., land__paint=[o for o in AIR["land"]["paint"] if o.get("note") != "시야 스위치"])).stack["places"]) >= 1)
    for old in ({"tough": [60] * 7}, {"start": [1] * 7}):
        refused("적 체력이나 시작 돈을 사람 수로 바꾸는 보정", but(TERRAN, options={"by_people": old}), "by_people")
    refused("사람이 늘면 적이 줄어드는 배수", but(TERRAN, options={"by_people": [1, 2, 3, 3, 2, 5, 6]}), "줄어들지 않게")
    refused("자기 길인 맵에 배수까지 적음", but(ZERG, options={"by_people": [1, 1, 1, 1, 2, 2, 2]}), "앉은 사람의 길에서만")
    refused("사람마다 길이 있는데 빈 길에도 적을 보냄", but(ZERG, rules__open="모두"), "'자기 길' 로")
    every = design.Design(but(ZERG, rules__open="모두", options={"all_lanes": True}))
    ok("빈 길에도 보내는 원본 방식은 선택 항목으로 켤 수 있다", every.together and not every.scaled and set(every.crowd) == {1})
    d = design.Design(TERRAN)
    ok("함께 막는 길은 사람 수에 맞춰 적이 느는 것이 기본이다", d.scaled and d.crowd[0] == 1 and d.crowd[-1] > d.crowd[3] > 1 and len(set(d.limit)) == 1, str(d.crowd))
    off = design.Design(but(TERRAN, options={**TERRAN.get("options", {}), "headcount": False}))
    ok("끄면 몇 명이 하든 가득 찬 인원의 수가 나온다", set(off.crowd) == {d.crowd[-1]} and not off.scaled)
    refused("까닭 없이 강화를 낮은 단계에서 막음", but(TERRAN, upgrades__0__levels=40), "255단계까지")
    refused("까닭 없이 3단계에서 시작", but(TERRAN, upgrades__0__start=3), "0단계가 아닌")
    some = design.Design(but(TERRAN, upgrades__0__levels=20, upgrades__0__start=5, upgrades__0__why="사용자: 업글은 5부터 20까지만"))
    ok("사용자가 말한 단계는 까닭을 적으면 그대로 된다", (some.d["upgrades"][0]["start"], some.d["upgrades"][0]["levels"]) == (5, 20))
    refused("255단계의 값이 넘침", but(TERRAN, upgrades__0__more=300), "65535")
    d = design.Design(TERRAN)
    put = [(n, p) for n, _x, _y, p in land.fixtures(d)]
    ok("강화마다 2단계부터 찾는 건물을 사람마다 놓는다", all((kit.REQUIRED[u["id"]], p) in put and (kit.LABS[u["id"]][1], p) in put for u in d.d["upgrades"] for p in range(1, 8)))
    refused("EUD 를 알리지 않음", but(flat(), text__description="여섯 방"), "EUD 를 쓴다고")
    refused("EUD 겹치기인데 배터리를 지어 포토로 바꿈", but(flat(), towers__0__build="실드 배터리"), "어긋나")
    refused("랜덤인데 탱크만 나옴", but(TERRAN, towers__0__roll=[{"weight": 13, "arm": "tank", "n": 1}, {"weight": 1, "arm": "gol", "n": 1}, {"weight": 2, "nothing": True}]), "비슷한 것만")
    refused("드론으로 시야를 끄고 겹치기", but(ZERG, options={"stack": {"unit": "메딕", "name": "스위치", "places": [{"seats": [1, 2, 3, 4], "wait": [64, 30], "off": [58, 30], "on": [70, 30]}]}}), "드론은")
    # 글이 코드에 박혀 있지 않은가: 화면에 나오는 한글은 모두 설계에서 온 것이어야 한다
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
    for name, data in EXAMPLES.items():
        one, at = ground_of(data)
        way = {(int(a[0] + (b[0] - a[0]) * k / 40), int(a[1] + (b[1] - a[1]) * k / 40)) for l in at.lines for a, b in zip(l, l[1:]) for k in range(4, 37)}
        on = len(way & {(x + i, y + j) for s in at.spots for x, y in s for i in (0, 1) for j in (0, 1)}) / len(way)
        if one.sealed and not one.airy:
            ok(f"{name}: 짓는 칸을 모두 막아도 길이 이어진다", bool(at.road) and not at.road & at.free)
        if not one.apart:
            ok(f"{name}: 적이 걷는 길 한가운데에 포탑을 지을 수 있다", on > .7, f"{on:.0%}")
    ok("크립은 못 짓는 땅과 그 바로 윗줄에 안 퍼진다", all(g.fact[y][x][2] and g.fact[y + 1][x][2] for s in g.spots for x, y in s))
    a, b = TOSS["lanes"][0]["path"][:2]
    _d, bad = ground_of(but(pick(lambda d: d["land"].get("edge")), land__paint=[o for o in pick(lambda d: d["land"].get("edge"))["land"]["paint"] if "감기는" not in o.get("note", "")]))
    ok("벽 쪽 띠를 안 깔면 거절한다", any("띠" in f or "지형으로" in f or "막힙니다" in f for f in bad.faults), str(bad.faults[:2]))
    hard = [*TOSS["land"]["paint"], {"tile": "Rocky Ground", "box": [min(a[0], b[0]) - 6, min(a[1], b[1]), max(a[0], b[0]) + 6, max(a[1], b[1])]}]
    _d, bad = ground_of(but(TOSS, land__paint=hard))
    ok("적의 길을 못 짓는 땅으로 깔면 거절한다", any("짓는 땅이어야" in f for f in bad.faults), str(bad.faults[:2]))
    soft = [o for o in TOSS["land"]["paint"] if o.get("note") != "못 짓는 곳"]
    _d, bad = ground_of(but(TOSS, land__paint=soft))
    ok("적이 나오는 곳과 가는 끝에 지을 수 있으면 거절한다", any("못 짓는 지형으로" in f for f in bad.faults), str(bad.faults[:2]))
    _d, bad = ground_of(but(ZERG, land__creep=[[10, 122]]))
    ok("크립이 터에 안 닿으면 거절한다", any("creep" in f or "지을 자리" in f for f in bad.faults), str(bad.faults[:2]))
    away = copy.deepcopy(ZERG["shop"]["rooms"])
    away[0]["pads"][0] = [64, 7]
    _d, bad = ground_of(but(ZERG, shop__rooms=away))
    ok("걸어갈 수 없는 비콘을 거절한다", any("걸어갈 수 없습니다" in f for f in bad.faults), str(bad.faults[:2]))
    for what, k, at, word in (("멀리 떨어진", "on", [20, 64], "너무 멉니다"), ("서 있는 유닛이 밟는", "off", [10, 64], "비콘을 밟습니다")):
        far = stacked()
        far["options"]["stack"]["places"][0][k] = at
        _d, bad = ground_of(far)
        ok(f"{what} 시야 비콘을 거절한다", any(word in f for f in bad.faults), str(bad.faults[:2]))
    near = stacked()
    near["options"]["stack"]["places"][0].update(wait=[12, 42], off=[8, 42], on=[16, 42])
    near["land"]["paint"][-1]["box"] = [4, 41, 22, 44]
    _d, bad = ground_of(near)
    ok("포토 짓는 땅에 붙은 시야 비콘을 거절한다", any("못 겹칩니다" in f for f in bad.faults), str(bad.faults[:2]))
    bare = silent()
    d, g = ground_of(bare)
    own = [(r["seats"], r["wait"]) for r in d.stack["places"]]
    ok("포토 맵이 겹치기에 대해 아무 말이 없으면 시야 비콘이 사람마다 저절로 들어간다", sorted(p for s, _w in own for p in s) == list(range(1, d.people + 1)) and not g.faults, f"{own} {g.faults[:2]}")
    s = script.Script(d)
    ok("저절로 들어간 비콘도 시야를 끄고 켠다", all(f'Run AI Script("{sign}Vi{p - 1}")' in s.text() for p in range(1, d.people + 1) for sign in "+-") and "겹치기" in d.text["objectives"])
    d = design.Design(but(bare, options={"stack": False}))
    ok("빼 달라고 하면(false) 시야 비콘이 없다", not d.stack and "-Vi" not in script.Script(d).text())
    ok("EUD 로 겹치는 맵과 포토가 없는 맵에는 시야 비콘이 안 들어간다", not any(design.Design(x).stack for x in (flat(), ZERG, TERRAN)))
    s = script.Script(design.Design(but(ZERG, lanes__1__path=[[120, 74], [10, 72], [64, 62]], rules__next={"by": "먼저 되는 것", "seconds": 120, "rest": 5})))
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
    def sent(data, here, leave=None):
        """첫 웨이브에 길마다 나온 적의 수. leave 면 첫 적이 나온 뒤 그 사람이 나간다."""
        d = design.Design(data)
        g, got = replay.Play(script.Script(d), here), {}
        act = g.act

        def watch(action, me):
            if action[0] == "Create Unit with Properties" and action[1][0] == "Player 8":
                lane = int(action[1][3].split()[1].split("-")[0])
                got[lane] = got.get(lane, 0) + int(action[1][2])
                if leave and leave in g.here:
                    g.leave(leave)
            act(action, me)
        g.act = watch
        while g.value("step") < 1 or g.value("left 0") > 0:
            g.step(2)
        return got, g
    d = design.Design(TERRAN)
    first = TERRAN["waves"][0]["foes"][0]
    for here in ([5], [1, 3, 5, 7], [1, 2, 3, 4, 5, 6, 7]):
        got, _g = sent(TERRAN, here)
        ok(f"함께 막는 길: {len(here)}명이면 정한 배수만큼 나온다", got == {1: d.horde(first, len(here))}, f"{got} {d.horde(first, len(here))}")
    got, _g = sent(TERRAN, [1, 2, 3, 4, 5, 6, 7], leave=7)
    ok("함께 막는 길: 한 명이 나가면 그다음부터 덜 나온다", d.horde(first, 1) < got[1] < d.horde(first, 7), str(got))
    d, first = design.Design(ZERG), ZERG["waves"][0]["foes"][0]
    for here in ([5], [1, 3, 5, 7], [1, 2, 3, 4, 5, 6, 7]):
        got, _g = sent(ZERG, here)
        ok(f"자기 길: {len(here)}명이면 앉은 사람의 길에서만 똑같이 나온다", got == {i: d.horde(first, 1) for i in here}, str(got))
    got, g = sent(ZERG, [1, 3, 5], leave=3)
    ok("자기 길: 나간 사람의 길에는 더 안 나오고 오던 적도 치운다", got.get(3, 0) < got[1] == got[5] and not g.of(8, "Men", "gone 3") and len([k for k in g.boxes if k.startswith("gone")]) == 7, str(got))
    for name, data in EXAMPLES.items():
        d = design.Design(data)
        s = script.Script(d)
        text, hurt = s.text(), {k: d.smash(f) for k, f in d.foes.items() if not f["flies"]}
        orders = [line for line in text.split("\n") if f'Order("{script.HOST}"' in line]
        ok(f"{name}: 적에게는 걷기 명령만 내리고(총공격 웨이브는 빼고) 순간이동은 없다", bool(orders) and (all("move)" in o for o in orders) or bool(d.assault)) and (d.rules["lose"].get("back") or f'Move Unit("{script.HOST}"' not in text))
        if d.sealed:
            ok(f"{name}: 길이 안 막히는 맵은 모두 무적이고 적의 무기가 1 이다", "Set Invincibility" in text and set(hurt.values()) <= {1})
        else:
            ok(f"{name}: 길을 막을 수 있는 맵은 지은 것이 무적이 아니고 땅으로 오는 적의 무기가 살아 있다", "Set Invincibility" not in text and min(hurt.values()) > 1, str(hurt))
            beat = [int(x) for x in __import__("re").findall(r'Set Deaths\("Player 8", "' + s.cell("turn") + r'", Set To, (\d+)\)', text)]
            ok(f"{name}: 멈춘 적이 때릴 틈이 있게 명령을 천천히 다시 내린다", min(beat) * 2 >= 31, str(beat))
    d = design.Design(ZERG)
    g = follow(ZERG, [1], limit=60)
    ok("콜로니가 성큰으로 바뀐다", len(g.of(1, "Zerg Sunken Colony")) >= 3 and not g.of(1, "Zerg Creep Colony"))
    fixed = {kit.name(a["id"]) for a in design.Design(TERRAN).arms.values()} | {kit.name(7)}
    g = follow(TERRAN, [2], limit=60, seed=3)
    ok("디팟이 랜덤 탑으로 바뀐다", not g.of(2, "Terran Supply Depot") and any(u.name in fixed and u.name != kit.name(7) for u in g.of(2)))
    s = script.Script(design.Design(TERRAN))
    walkers = {a["id"] for t in TERRAN["towers"] for r in t.get("roll", []) if "arm" in r for a in [s.d.arms[r["arm"]]]} - {kit.SIEGE}
    l, t, r, b = s.boxes["nowhere"]
    ok("랜덤으로 나온 유닛은 모두 맵 바깥으로 옮기라고 해서 제자리에 묶는다", l >= s.d.wide * 32 and all(f'Move Unit("{script.ME}", "{kit.name(n)}", All, "Anywhere", "nowhere")' in s.text() for n in walkers) and len(walkers) >= 5)
    g = replay.Play(s, [1])
    seen = set()
    for _ in range(200):
        g.units.append(replay.Unit(1, kit.name(109), 640, 640))
        g.step(2)
        seen |= {u.name for u in g.of(1)}
    ok("디팟을 200번 지으면 표에 있는 유닛이 모두 나온다", {kit.name(s.d.arms[r["arm"]]["id"]) for r in TERRAN["towers"][0]["roll"] if "arm" in r} <= seen, str(seen))
    d = design.Design(TOSS)
    g = replay.Play(script.Script(d), [1, 3])
    g.step(60)
    for u in g.of(3, kit.name(d.worker)):
        g.units.remove(u)
    g.step(3)
    ok("프로브가 다 죽으면 시작 자리에 하나가 다시 나온다", len(g.of(3, kit.name(d.worker), "seat 3")) == 1 and g.heard(3, "worker_back") and not g.heard(1, "worker_back"))
    g.step(200)
    ok("살아 있으면 더 나오지 않는다", [len(g.of(p, kit.name(d.worker))) for p in (1, 3)] == [1, 1])
    ok("드론은 다시 안 주고, 모두 무적인 맵에도 안 넣는다", not design.Design(ZERG).revives and not design.Design(TERRAN).revives)
    # 터렛 디펜스: 킬 영웅, 터지는 세레브레이트, 총공격
    d = design.Design(AIR)
    s = script.Script(d)
    g, heart = replay.Play(s, [2]), kit.name(d.hearts["id"])
    first = d.d["pay"]["milestones"][0]
    while not g.foes():
        g.step(2)
    g.kills[2] = first["kills"] - 1
    g.step(2)
    hero = kit.name(d.arms[next(iter(first["gives"]))]["id"])
    none = not g.of(2, hero)
    g.kill(g.foes()[0], 2)
    g.step(40)
    ok("정한 킬을 채우면 영웅이 한 번만 나온다", none and len(g.of(2, hero)) == 1 and g.heard(2, "hero"))
    while not g.foes():
        g.step(2)
    had = len(g.of(12, heart))
    g.put(g.foes()[0], f"way 1-{len(d.lanes[0]['path']) - 1}")
    g.step(1)
    ok("하나 놓치면 세레브레이트가 하나 터지고 목숨이 하나 준다", had == d.limit[0] == len(d.hearts["at"]) and len(g.of(12, heart)) == had - 1 == g.value("life"))
    calm = [x for x in replay.parse(s.text()) if any(k == "Order" for k, _a in x["do"])]
    step = s.cell("step")
    when = {a[4]: [c[1] for c in x["if"] if c[0] == "Deaths" and c[1][1] == step] for x in calm for k, a in x["do"] if k == "Order"}
    ok("총공격 웨이브부터만 공격하며 온다", when["move"] == [["Player 8", step, "At most", str(d.assault - 1)]] and when["attack"] == [["Player 8", step, "At least", str(d.assault)]])
    soft = [x for x in replay.parse(s.text()) if any(k == "Set Invincibility" and a[3] == "disabled" for k, a in x["do"])]
    ok("총공격 때 터렛과 유닛의 무적이 풀리고 적의 무기가 산다", len(soft) == 1 and any("Turret" in a[1] for _k, a in soft[0]["do"] if len(a) > 1) and d.smash(d.foes[AIR["waves"][-1]["foes"][0]["foe"]]) > 1 and d.smash(d.foes[AIR["waves"][0]["foes"][0]["foe"]]) == 1)
    # 겹치기: 시야를 끄고 켠다
    d = design.Design(stacked())
    lamps = [u for u in script.Script(d).units() if u[0] in d.lamps]
    ok("시야 비콘은 컴퓨터 것이라 시야를 꺼도 그 자리가 보인다", len(lamps) == 2 and all(u[3] == 8 for u in lamps))
    g = replay.Play(script.Script(d), [2, 3])
    one = g.of(2, kit.name(d.switch))[0]
    g.put(one, "eyes off 1")
    g.step(1)
    ok("시야 끄기 비콘을 밟으면 그 사람의 시야만 꺼지고 적은 계속 보인다", g.eyes[2] == {7} and g.eyes[3] == {2}, str(dict(g.eyes)))
    ok("스위치는 제자리로 돌아오고 알림이 뜬다", g.inside(one, "eyes 1") and g.heard(2, "eyes_off"))
    g.put(one, "eyes on 1")
    g.step(1)
    ok("시야 켜기 비콘을 밟으면 되돌아온다", g.eyes[2] == {1} and g.heard(2, "eyes_on"), str(dict(g.eyes)))
    d = design.Design(flat())
    s, at = script.Script(d), lambda base, n: (base - 0x58A364) // 4 + n
    ok("EUD 항목은 포토의 칸을 1픽셀로 줄이고 몸은 2x2 칸으로 채우고 파일런 필요를 끈다",
       dict(s.memory()) == {at(0x662860, 162): 0x10001, at(0x6617C8, 324): 0x200020, at(0x6617C8, 325): 0x1f001f, **{at(0x664080, n): kit.stats()[n]["flags"] & ~0x80000 for n in (162, 166)}})
    left, right = (dict(s.memory())[at(0x6617C8, k)] & 0xffff for k in (324, 325))
    ok("EUD 판도 포토를 나란히 지으면 틈 없이 길이 막힌다", left + right + 1 == 64 and all(l["wide"] % 2 == 0 for l in d.lanes))
    ok("EUD 판도 막힌 적이 포토를 부순다: 무적이 아니고 땅으로 오는 적의 무기가 살아 있다", "Set Invincibility" not in s.text() and min(d.smash(f) for f in d.foes.values() if not f["flies"]) > 1)
    g = replay.Play(s, [1])
    g.units += [replay.Unit(1, kit.name(162), 640, 640) for _ in range(3)]
    g.step(3)
    ok("지은 포토를 트리거가 건드리지 않는다", len(g.of(1, kit.name(162))) == 3 and "Shield Battery" not in s.text())
    ok("끄면 EUD 가 한 줄도 없다", all("Set Memory" not in script.Script(design.Design(d)).text() for d in [*EXAMPLES.values(), stacked()]))


def silent():
    """포토 맵에서 겹치기 이야기를 모두 뺀 것."""
    paint = [o for o in TOSS["land"]["paint"] if o.get("note") != "시야 스위치"]
    return but(TOSS, options=..., land__paint=paint, text__objectives=TOSS["text"]["objectives"].split("{노랑}포토 겹치기")[0] + "\n${prices}", **{"text__" + k: ... for k in ("eyes_off", "eyes_on", "off_pad", "on_pad")})


def stacked():
    """포토 맵의 시야 스위치를 여섯이 한곳에서 쓰게 한 것."""
    return but(TOSS, options={"stack": {"unit": "시민", "name": "시야 스위치", "places": [{"seats": list(range(1, TOSS["people"] + 1)), "wait": [12, 64], "off": [8, 64], "on": [16, 64]}]}}, land__paint=[*TOSS["land"]["paint"], {"tile": "Temple", "box": [4, 60, 22, 68]}],
               text__eyes_off="{노랑}시야를 껐습니다", text__eyes_on="{초록}시야를 켰습니다", text__off_pad="시야 끄기", text__on_pad="시야 켜기")


def flat():
    """포토 맵에 EUD 로 그대로 겹쳐 짓기를 더한 것."""
    return but(TOSS, options={"eud_stack": True}, land__pylons=..., builder__pylon=..., text__description="겹쳐 짓기에 EUD 를 씁니다")


# --- 모의 ---

def measure():
    base = but(TOSS, people=1, fewer="시험", aim=1, lanes=TOSS["lanes"][:1], seats=TOSS["seats"][:1], shop__rooms=[{**TOSS["shop"]["rooms"][0], "seats": [1]}], options__stack__places=TOSS["options"]["stack"]["places"][:1])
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
    space = but(ZERG, people=1, fewer="시험", lanes=[{"path": [[8, 23], [56, 23]], "loop": False, "wide": 18}], rules__open="모두", aim=1, rules__lose__count=20, land__size=[64, 64], land__tileset="Space", land__base="Space", land__doodads=0, land__shed=[24, 48, 40, 54], land__decor=...,
                land__paint=[{"tile": "Platform", "box": [2, 12, 62, 34]}, {"tile": "Rusty Pit", "box": [4, 19, 12, 27]}, {"tile": "Rusty Pit", "box": [52, 19, 60, 27]}, {"tile": "Plating", "box": [2, 47, 62, 62]}], land__creep=[[20, 15], [34, 15], [20, 31], [34, 31]],
                seats=[{"at": [30, 23]}], shop__rooms=[{"seats": [1], "wait": [32, 59], "pads": [[6, 53], [14, 53], [22, 58], [42, 58], [50, 53], [58, 53]], "sign": [0, -3], "price": [3, 0]}])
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
        ("시야 끄고 포토 겹치기", stacked()),
        ("EUD 로 포토를 그대로 쌓고 파일런도 없이", flat()),
        ("성큰을 더 센 것으로 바꿔 달게", but(ZERG, shop__goods=ZERG["shop"]["goods"][:-1] + [{"name": "탱크로 바꾸기", "cost": 2, "sign": "발전기", "promote": ["sunken", "tank"]}], arms={**ZERG["arms"], "tank": {"unit": "시즈 탱크", "name": "고정 탱크", "damage": 200}})),
        ("몇 명이 하든 적이 똑같이 나오게", but(TERRAN, options={**TERRAN.get("options", {}), "headcount": False})),
        ("혼자 하는 맵", but(ZERG, people=1, fewer="시험", lanes=ZERG["lanes"][:1], seats=ZERG["seats"][:1], aim=1, rules__lose__count=20, shop__rooms=[{**ZERG["shop"]["rooms"][0], "seats": [1]}])),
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


# --- 유닛을 바꾼 설계 ---

def units():
    """목록에 없던 유닛으로 바꿔도 맵이 나오고, 게임이 막는 것과 놀이가 안 되는 것만 거절하는가."""
    for what, data, word in (
            ("트리거로 못 만드는 포탑", but(ZERG, arms__sunken__unit="Protoss Scarab"), "트리거로 만들 수 없습니다"),
            ("때리지 못하는 포탑", but(ZERG, arms__sunken__unit="메딕"), "공격하지 못합니다"),
            ("못 움직이는 적", but(AIR, foes__ship__unit="Protoss Nexus"), "못 움직입니다"),
            ("저절로 죽는 적", but(AIR, foes__ship__unit="브루들링"), "저절로 죽어서"),
            ("길을 막으면 영영 멈추는 적", but(ZERG, foes__hyd__unit="러커"), "때리지 못해"),
            ("일꾼이 못 짓는 건물", but(TERRAN, towers__0__build="Terran Machine Shop"), "빈 땅에 지을 수"),
            ("버튼을 여는 건물과 같은 건물", but(TERRAN, towers__0__build="배럭"), "구별이 안 되니"),
            ("움직이는 목숨 표시", but(AIR, rules__hearts__unit="마린"), "움직입니다"),
            ("없는 이름", but(ZERG, foes__ling__unit="없는 유닛"), "찾지 못했습니다")):
        refused(what, data, word)
    swaps = {
        "마린 탑, 다크 템플러와 감염된 케리건, 표는 파이어뱃": (but(ZERG, arms__sunken__unit="마린", arms__sunken__name="마린 탑", foes__zeal__unit="다크 템플러", foes__vul__unit="Infested Kerrigan (Infested Terran)", shop__clerk="파이어뱃"),
                                              {"마린 탑": 0, "다크": 61, "케리건": 51, "표": 32}),
        "오버로드와 아비터가 오고 간트리서를 받고 목숨은 파일런": (but(AIR, foes__ship__unit="오버로드", foes__shut__unit="Protoss Arbiter", arms__mojo__unit="간트리서", rules__hearts__unit="Protoss Pylon", options__stack__unit="고스트"),
                                         {"오버로드": 42, "아비터": 71, "간트리서": 82, "목숨": 156, "스위치": 1}),
        "스타포트를 지어 리버와 러커가 나오는 랜덤 탑": (but(TERRAN, towers__0__build="스타포트", arms__tank__unit="리버", arms__hunter__unit="러커"), {"스타포트": 114, "리버": 83, "러커": 103})}
    with tempfile.TemporaryDirectory() as folder:
        for k, (what, (data, want)) in enumerate(swaps.items()):
            d = design.Design(data)
            path = os.path.join(folder, f"{k}.scx")
            cli, ground = land.build(d, path)
            s = script.Script(d)
            bad = ground.faults + s.clashes() + recipe.weapons_clash(d)
            try:
                recipe.finish(d, cli, s, path)
                cli.run("chk", path, path + ".chk")
                with open(path + ".chk", "rb") as f:
                    table = {n: bytes(b) for n, b in recipe.read_sections(f.read())}
            except (RecipeError, kit.scmap.CliError) as e:
                bad.append(str(e))
            ok(f"{what}: 맵이 나온다", not bad, str(bad[:2])[:500])
            if bad:
                continue
            trig, raw = table["TRIG"], table["UNIT"]
            used = {recipe.cell(raw, o + 8, 2) for o in range(0, len(raw) - 35, 36)} | {recipe.cell(trig, a + 24, 2) for t in range(0, len(trig) - 2399, 2400) for a in range(t + 320, t + 2368, 32) if trig[a + 26] in (11, 23, 25, 39, 44)}
            ok(f"{what}: 저장본의 트리거와 배치에 그 유닛이 있다", set(want.values()) <= used, str({w: n for w, n in want.items() if n not in used}))
            ok(f"{what}: 이름과 능력치도 그 유닛의 칸에 들어간다", all(n in recipe.names(d) and not table["UNIx"][n] for n in want.values() if n in recipe.definitions(d)))
            if k == 0:
                ok("걷는 포탑은 지은 자리에 묶인다", d.arms["sunken"]["pinned"] and f'Move Unit("{script.ME}", "{kit.name(0)}", All, "Anywhere", "nowhere")' in s.text())
                ok("숨은 적은 컴퓨터의 시야를 받아 보인다", 'Run AI Script("+Vi7")' in s.text() and bool(d.hidden))
                field = balance.Field(d, ground)
                ok("걷는 포탑으로도 모의가 돈다", balance.Game(field, 1, .5).play() in (True, False))
            else:
                ok(f"{what}: 탄을 채운다", "Modify Unit Hanger Count" in s.text())
                ok(f"{what}: 잘 못 재는 유닛을 알린다", any("게임에서 확인" in n for n in d.notes), str(d.notes))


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
            faces = set(re.findall(r'Show Portrait\("([^"]+)"', cli.run("briefing", "show", path, "--install", cli.install)))
            ok(f"{name}: 브리핑에는 플레이어의 일꾼 얼굴만 나온다", faces == {kit.name(d.worker)}, str(faces))
            shown(name, d, cli, path)
            with open(path + ".chk", "rb") as f:
                pupx = next(bytes(b) for n, b in recipe.read_sections(f.read()) if n == "PUPx")
            if d.d.get("upgrades"):
                ok(f"{name}: 강화는 0단계에서 시작해 255단계까지 오른다", all((pupx[61 * 25 + u["id"]], pupx[61 * 24 + u["id"]]) == (0, 255) for u in d.d["upgrades"]))
        shown("일곱 방에 시야 공유를 켠 것", *stored(but(OWN, land__share=True), os.path.join(folder, "share.scx")))
        room = ZERG["shop"]["rooms"][0]
        d = design.Design(but(ZERG, land__decor=[["짐 레이너", room["pads"][0][0], 94.2]]))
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


PARTS = {"형식": form, "땅": grounds, "규칙": rules, "모의": measure, "말": sayings, "유닛": units, "저장": saved}

if __name__ == "__main__":
    for part in sys.argv[1:] or PARTS:
        print(f"[{part}]")
        PARTS[part]()
    print(f"\n{'모두 통과' if not FAILS else '실패 ' + str(len(FAILS)) + '개: ' + ', '.join(FAILS)}")
    sys.exit(bool(FAILS))
