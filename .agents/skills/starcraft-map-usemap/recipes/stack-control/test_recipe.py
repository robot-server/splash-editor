#!/usr/bin/env python3
"""배운 맵 없이 도는 시험: python3 test_recipe.py [갈래 ...]   갈래: rules flow bad land build skill
갈래마다 따로 돌 수 있다. 아무것도 안 주면 모두 돈다. SPLASH_CLI, SC_INSTALL 이 필요하다."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import recipe  # noqa: E402  (경로를 잡아 준다)
import army  # noqa: E402
import campaign  # noqa: E402
import design as plan  # noqa: E402
import flow  # noqa: E402
import land  # noqa: E402

ICE, POND = (os.path.join(HERE, "examples", n) for n in ("ice-bend.json", "jungle-pond.json"))
PASSES = os.path.join(HERE, "examples", "options", "passes.json")
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")


def raw(path=ICE) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def spoiled(change, path=ICE) -> str:
    """설계를 망친 뒤 나오는 거절 글. 거절되지 않으면 빈 글."""
    d = raw(path)
    change(d)
    try:
        why = recipe.faults(plan.prepare(d, os.path.realpath(path)))
        return str(plan.Rejected(why)) if why else ""
    except plan.Rejected as e:
        return str(e)


# --- rules: 설계의 칸 ---

def test_rules():
    for path in (ICE, POND, PASSES):
        assert not recipe.faults(plan.load(path)), path
    cases = {
        "공중": lambda d: [r.update(foes=[f for f in r["foes"] if f["unit"] not in ("muta", "wraith", "guardian", "cruiser")] or [{"unit": "ling", "count": 7 + n}])
                         for n, r in enumerate(d["rounds"])],
        "세 종족": lambda d: d["shop"].update(goods=[g for g in d["shop"]["goods"] if g["unit"] not in ("zealot",)]),
        "8의 배수": lambda d: d["shop"]["supply"].update(terran=30),
        "팔 수 없습니다": lambda d: d["shop"]["goods"].append({"unit": "wraith", "price": 20}),
        "숨은 유닛": lambda d: d["units"]["boss"].update(unit="Protoss Dark Templar"),
        "한 칸으로 합치세요": lambda d: d["units"].update(twin={"unit": "Terran Marine", "name": "쌍둥이"}),
        "모르는 칸": lambda d: d.update(speed=3),
        "라운드는 12~30개": lambda d: d.update(rounds=d["rounds"][:5]),
        "와 같습니다": lambda d: d["rounds"][4].update(foes=copy.deepcopy(d["rounds"][5]["foes"])),
        "마리는 한곳에": lambda d: d["rounds"][4]["foes"][0].update(count=70),
        "모르는 자리표": lambda d: d["text"].update(cleared="가스 {gas} {money}"),
        "지는 조건은 빨강": lambda d: d["text"].update(goal=d["text"]["goal"].replace("\x06", "")),
        "조사를 둘 다": lambda d: d["text"].update(lost="유닛을(를) 잃었습니다"),
        "파일런에서 멀어": lambda d: d["land"]["shop"].update(protoss={"at": [26, 12], "wide": 24}, zerg={"at": [27, 5], "wide": 12}),
        "겹칩니다": lambda d: d["land"]["shop"].update(zerg={"at": [8, 5], "wide": 13}),
        "x/2+y": lambda d: d["land"]["seats"].__setitem__(0, [0, 1]),
        "절반을 넘습니다": lambda d: [u.pop(k, None) for u in d["units"].values() for k in ("hp", "damage", "shields", "armor", "siege", "bonus")],
        "쓸모없는 버튼": lambda d: d["shop"]["upgrades"].append({"line": 5, "name": "방패", "price": 9, "more": 1, "max": 3})
        or d["shop"].update(goods=[g for g in d["shop"]["goods"] if g["unit"] not in ("zealot", "dragoon")]),
    }
    for need, change in cases.items():
        got = spoiled(change)
        assert need in got, f"'{need}' 로 거절되어야 하는데: {got or '통과했다'}"
    # 여러 잘못을 한 번에 모두 알려 준다
    both = spoiled(lambda d: (d["text"].update(lost=""), d["rounds"][3]["foes"][0].update(count=70)))
    assert "text.lost" in both and "한곳에" in both, both
    # 예시를 베껴 이름만 고친 설계
    with tempfile.TemporaryDirectory() as folder:
        d = raw()
        d["text"]["title"] = "새 이름"
        path = os.path.join(folder, "copy.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        assert "examples/ice-bend.json 과 같습니다" in str(plan.Rejected({"x": plan.fresh(plan.load(path))}))


def test_words():
    """글이 코드에 박혀 있지 않다: 글에 모두 표시를 붙이면 표시 없는 한글이 안 나온다."""
    d = raw(PASSES)
    mark = lambda v: {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else "@" + v.replace("\n", "\n@")
    d["text"] = mark(d["text"])
    for u in d["units"].values():
        u["name"] = "@" + u["name"]
    for r in d["rounds"]:
        r["hint"] = "@" + r["hint"]
    ready = plan.prepare(d)
    text = recipe.triggers(ready) + recipe.briefing(ready)
    for line in __import__("re").findall(r'"((?:[^"\\]|\\.)*[가-힣](?:[^"\\]|\\.)*)"', text):
        for part in line.split("\\r\\n"):
            assert "@" in part or not __import__("re").search("[가-힣]", part), f"코드에 박힌 글: {part}"


# --- flow: 트리거를 돌려 본다 ---

def board(path=ICE, people=(1, 2, 3, 4), stale=False) -> tuple[dict, flow.Board]:
    d = plan.load(path)
    b = flow.Board(recipe.triggers(d), list(people), plan.STARTER, d["room"]["zerg"] // 8, stale)
    b.cycle(2)
    return d, b


def go(b, p):
    b.units[p][f"wait{p}"][plan.STARTER], b.units[p][f"go{p}"][plan.STARTER] = 0, 1


def foes(b, p):
    return sum(n for *_, n in b.find(8, "Any unit", f"field{p}"))


def slay(b, p):
    for spot, kind, _ in b.find(8, "Any unit", f"field{p}"):
        b.units[8][spot][kind] = 0


def test_flow_win():
    """어느 자리든 혼자 앉아 끝까지. 라운드마다 정한 적이 한 번만 나오고, 깨면 정한 가스를 받는다."""
    for path, me in [(path, p) for path in (ICE, POND) for p in range(1, plan.load(path)["players"] + 1)]:
        d, b = board(path, (me,))
        first = d["units"][next(iter(d["cost"]))]["unit"]
        assert b.bank[me]["gas"] == d["start_gas"] and b.bank[me]["ore"] == 1
        b.units[me][f"shop{me}"][first] = 5
        b.cycle()
        assert b.units[me][f"muster{me}"][first] == 5, "산 유닛이 싸움터로 안 갔다"
        gas = d["start_gas"]
        for n, r in enumerate(d["rounds"]):
            assert foes(b, me) == 0 and b.bank[me]["ore"] == n + 1
            go(b, me)
            b.cycle(8)
            assert foes(b, me) == sum(f["count"] for f in r["foes"]), f"{n + 1}라운드의 적이 다르다: {foes(b, me)}"
            go(b, me)                                  # 싸우는 중에 비콘을 또 밟아도 아무 일 없다
            b.cycle(3)
            assert foes(b, me) == sum(f["count"] for f in r["foes"])
            slay(b, me)
            b.cycle(3)
            gas += r.get("gas", 0)
            assert b.bank[me]["gas"] == gas, f"{n + 1}라운드 가스 {b.bank[me]['gas']} (바라는 값 {gas})"
        assert b.result == {me: "Victory"} and plan.fill(d["text"]["wait"]) not in map(plain, b.said[me]), b.result


def plain(shown: str) -> str:
    """트리거 글의 \\x02 따위를 설계 글로 되돌린다."""
    return __import__("re").sub(r"\\x([0-9A-F]{2})", lambda m: chr(int(m[1], 16)), shown).replace("\\r\\n", "\n")


def finish(d, b, p):
    """p 의 남은 라운드를 모두 깬다."""
    b.units[p][f"muster{p}"][d["units"][next(iter(d["cost"]))]["unit"]] = 3
    for _ in range(len(d["rounds"]) - b.bank[p]["ore"] + 1):
        go(b, p)
        b.cycle(6)
        assert foes(b, p)
        slay(b, p)
        b.cycle(3)


def test_flow_first():
    """먼저 다 깬 사람 때문에 남이 지지 않는다. 남은 사람이 다 깨거나, 지거나, 나가면 끝난다. P1 자리는 비어 있다."""
    for stale in (False, True):
        for end in ("깬다", "진다", "나간다", "먼저 깬 사람이 나간다"):
            d, b = board(people=(2, 3), stale=stale)
            unit = d["units"][next(iter(d["cost"]))]["unit"]
            b.units[3]["muster3"][unit] = 3
            go(b, 3)
            finish(d, b, 2)
            b.cycle(20)
            assert not b.result and foes(b, 3), (stale, end, b.result)
            assert [plain(t) for t in b.said[2]].count(plan.fill(d["text"]["wait"])) == 1, "기다리라는 글은 한 번 나온다"
            if end == "진다":
                b.units[3]["muster3"][unit] = 0
                b.cycle(10)
                assert b.result == {2: "Victory", 3: "Defeat"}, b.result
            elif end == "나간다":
                b.leave(3)
                b.cycle(3)
                assert b.result == {2: "Victory"}, b.result
            else:
                if end != "깬다":
                    b.leave(2)
                    b.cycle(3)
                    assert not b.result
                slay(b, 3)
                b.cycle(3)
                finish(d, b, 3)
                b.cycle(3)
                assert b.result == {p: "Victory" for p in b.people}, b.result


def test_flow_lose():
    d, b = board()
    unit = d["units"][next(iter(d["cost"]))]["unit"]
    # 유닛 없이는 출전이 안 되고, 가스가 있으면 지지도 않는다
    go(b, 1)
    b.cycle(20)
    assert foes(b, 1) == 0 and not b.result
    # 싸우다 전멸하면 진다. 남의 판은 그대로다
    for p in (1, 2):
        b.units[p][f"muster{p}"][unit] = 3
        go(b, p)
    b.cycle(6)
    b.units[1]["muster1"][unit] = 0
    b.cycle(2)
    assert not b.result, "급히 뽑을 틈이 없다"
    b.units[1]["shop1"][unit] = 1                     # 남겨 둔 가스로 뽑은 유닛이 닿으면 계속 싸운다
    b.cycle(8)
    assert not b.result
    b.units[1]["muster1"][unit] = 0
    b.cycle(8)
    assert b.result == {1: "Defeat"}, b.result
    assert foes(b, 2) > 0
    # 유닛도 가스도 없으면 끝난다. 알 속에 있으면 기다린다
    b.bank[3]["gas"] = 0
    b.units[3]["shop3"]["Zerg Egg"] = 1
    b.cycle(20)
    assert 3 not in b.result
    b.units[3]["shop3"]["Zerg Egg"] = 0
    b.cycle(20)
    assert b.result.get(3) == "Defeat"
    # 마지막 적과 함께 죽으면 깬 것이다
    b.units[2]["muster2"][unit] = 0
    slay(b, 2)
    b.cycle(3)
    assert 2 not in b.result and b.bank[2]["ore"] == 2


def test_flow_leave():
    """처음부터 없는 사람의 자리에는 아무것도 안 나오고, 나간 사람의 자리는 치워진다."""
    d, b = board(people=(2, 4))
    unit = d["units"][next(iter(d["cost"]))]["unit"]
    b.units[2]["muster2"][unit] = 3
    b.units[4]["muster4"][unit] = 3
    go(b, 2), go(b, 4)
    b.cycle(8)
    assert foes(b, 2) and foes(b, 4) and not foes(b, 1)
    b.leave(2)
    b.cycle(3)
    assert not foes(b, 2) and foes(b, 4), "나간 사람의 자리에 적이 남았다"
    slay(b, 4)
    b.cycle(3)
    assert b.bank[4]["ore"] == 2 and not b.result, "남은 사람의 판이 이어지지 않는다"


def test_flow_passes():
    d, b = board(PASSES)
    opt = d["options"]["passes"]
    hero, unit = d["units"][opt["unit"]]["unit"], d["units"][next(iter(d["cost"]))]["unit"]
    b.units[1]["muster1"][unit] = 3
    for k in range(opt["hire"]):
        go(b, 1)
        b.cycle(6)
        slay(b, 1)
        b.cycle(3)
        assert b.units[1]["vault1"][plan.TOKEN] == k + 1
    def step(kind):
        b.units[1]["wait1"][plan.STARTER], b.units[1][f"{kind}1"][plan.STARTER] = 0, 1
        b.cycle(2)
    step("hire")
    assert b.units[1]["muster1"][hero] == 1 and b.units[1]["vault1"][plan.TOKEN] == 0
    step("heal")
    assert b.units[1]["vault1"][plan.TOKEN] == 0 and b.units[1]["wait1"][plan.STARTER] == 1


# --- land ---

def test_land():
    """길을 끊은 땅과 좁은 목이 있는 땅은 거절된다."""
    ends = [{"oval": [15, 13, 8, 8]}, {"oval": [46, 20, 8, 7.5]}]
    for shape, need in ((ends, "길이 없습니다"), (ends + [{"line": [[15, 13], [46, 20]], "wide": 1.5}], "좁은 목이 있습니다")):
        d = raw()
        d["land"]["seat"].update(shape=shape, paint=[])
        with tempfile.TemporaryDirectory() as folder:
            _, bad, _ = recipe.draw(plan.prepare(d), os.path.join(folder, "cut.scx"))
            assert any(need in b for b in bad), (need, bad)


# --- build ---

def test_build():
    """세 설계가 맵이 되고, 공통 검사를 통과하고, 서로 거의 안 겹친다."""
    import scmap
    with tempfile.TemporaryDirectory() as folder:
        made = []
        for path in (ICE, POND, PASSES):
            out = os.path.join(folder, os.path.basename(path)[:-5] + ".scx")
            recipe.build(plan.load(path), out)
            made.append(out)
            tool = lambda name, *a: subprocess.run([sys.executable, os.path.join(SCRIPTS, name), *a], capture_output=True, text=True)
            for name in ("check_map.py", "check_buttons.py"):
                r = tool(name, out)
                assert r.returncode == 0, f"{name} {path}\n{r.stdout}{r.stderr}"
            eud = subprocess.run([scmap.find_cli(), "eud", "list", out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            assert "Memory" not in eud.stdout and "EUD" not in recipe.triggers(plan.load(path)), eud.stdout
        # 같은 설계는 같은 맵이 된다
        again = os.path.join(folder, "again.scx")
        recipe.build(plan.load(ICE), again)
        import compare_maps
        assert compare_maps.load(made[0]) == compare_maps.load(again), "같은 설계인데 맵이 다르다"


def test_build_extra():
    """상점 비콘 하나와 회복 트리거를 얹는다."""
    with open(os.path.join(HERE, "examples", "extra", "fountain.txt"), encoding="utf-8") as f:
        extra = f.read()
    d = plan.load(ICE)
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "more.scx")
        recipe.build(d, out, [extra], recipe.more_places(["fountain=30,10,4,4"], d), recipe.more_units(["Protoss Shield Battery@32,12,12"], d))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_map.py"), out], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout
    for bad in ("Zerg Zergling@3,3,8", "없는 유닛@3,3,1"):
        try:
            recipe.more_units([bad], d)
        except ValueError:
            continue
        raise AssertionError(bad)


# --- skill: 난이도 검사가 망친 설계를 거른다 ---

def test_skill_easy_and_hard():
    for scale, need in ((2.2, "너무 쉽습니다"), (.55, "너무 어렵습니다")):
        d = raw()
        d["start_gas"] = round(d["start_gas"] * scale)
        for r in d["rounds"][:-1]:
            r["gas"] = round(r["gas"] * scale)
        ready = plan.prepare(d)
        why = campaign.problems(ready, campaign.survey(ready, 8, again=0))
        assert any(need in w for w in why), (scale, why)


def test_skill_one_unit():
    """한 유닛만 사도 되는 설계는 거절된다."""
    d = raw()
    next(g for g in d["shop"]["goods"] if g["unit"] == "marine")["price"] = 2
    d["shop"]["supply"]["terran"] = 96
    d["units"]["marine"]["hp"] = 90
    ready = plan.prepare(d)
    why = campaign.problems(ready, campaign.survey(ready, 8, again=0))
    assert any("소총병만 사도" in w or "테란만 사도" in w for w in why), why


def test_skill_micro():
    """모의에서 손놀림이 좋으면 덜 잃는다."""
    import random
    d = plan.load(ICE)
    left = []
    for hand in (0, .5, .85):
        total = 0
        for seed in range(12):
            side = campaign.Side(d)
            side.gas = 10 ** 6
            for _ in range(20):
                side.buy("marine")
            foe = [army.One(army.spec("Protoss Zealot", d["units"]["zealot"], False)) for _ in range(9)]
            army.fight(side.army, foe, *d["field"], hand, random.Random(seed))
            total += len(side.army)
        left.append(total)
    assert left[0] < left[1] <= left[2] + 6, left


def test_skill_damage():
    """피해는 방어력을 뺀 뒤 폭발·진동·크기 배율을 곱한다."""
    small, big = ({"armor": 1, "size": n} for n in (1, 3))
    assert army.bite((21, 1, army.FACTOR[1]), small) == 10 and army.bite((21, 1, army.FACTOR[1]), big) == 20
    assert army.bite((9, 3, army.FACTOR[2]), small) == 24 and army.bite((9, 3, army.FACTOR[2]), big) == 6


GROUPS = {"rules": "test_rules test_words", "flow": "test_flow_", "land": "test_land", "build": "test_build", "skill": "test_skill_"}

if __name__ == "__main__":
    want = sys.argv[1:] or list(GROUPS)
    fail = 0
    for name, test in list(globals().items()):
        if name.startswith("test_") and any(name.startswith(p) for g in want for p in GROUPS[g].split()):
            try:
                test()
                print(f"통과  {name}", flush=True)
            except Exception:
                fail += 1
                print(f"실패  {name}\n{traceback.format_exc()}", flush=True)
    print(f"실패 {fail}개" if fail else "모두 통과")
    sys.exit(bool(fail))
