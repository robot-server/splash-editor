#!/usr/bin/env python3
"""배운 맵 없이 도는 시험: python3 test_recipe.py [갈래 ...]   갈래: rules flow land build skill
갈래마다 따로 돌 수 있다. 아무것도 안 주면 모두 돈다. SPLASH_CLI, SC_INSTALL 이 필요하다."""
from __future__ import annotations

import copy
import json
import os
import struct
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
DOORS, CANYON = (os.path.join(HERE, "examples", n) for n in ("space-doors.json", "desert-canyon.json"))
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
    for path in (ICE, POND, PASSES, DOORS, CANYON):
        assert not recipe.faults(plan.load(path)), path
    cases = {
        "공중 적이 오는데": lambda d: d.update(start_units=[]) or d["shop"].update(goods=[g for g in d["shop"]["goods"] if g["unit"] in ("ling", "zealot", "ultra")], upgrades=d["shop"]["upgrades"][4:5]),
        "8의 배수": lambda d: d["shop"].update(supply={"terran": 30}),
        "건물에서 뽑아 주지 않습니다": lambda d: d["shop"]["goods"].append({"unit": "boss", "price": 20}),
        "혼자 나와서": lambda d: d["units"]["boss"].update(unit="Spider Mine"),
        "못 이깁니다": lambda d: d["shop"].update(comsat=False, goods=[g for g in d["shop"]["goods"] if g["unit"] not in ("scv", "probe", "drone")]),
        "핵은 고스트가": lambda d: d["shop"].update(nuke=90, goods=[g for g in d["shop"]["goods"] if g["unit"] != "ghost"]),
        "가 변한 것입니다": lambda d: d["shop"].update(goods=[g for g in d["shop"]["goods"] if g["unit"] != "hydra"]),
        "Protoss Pylon 도 지을 수": lambda d: d["shop"].update(builds={"Protoss Photon Cannon": 15}),
        "파는 일꾼이 지을 수 있는 것": lambda d: d["shop"].update(builds={"Terran Barracks": 15}),
        "처음부터 싸움터에": lambda d: d.update(start_units=[["없는 이름", 1]]),
        "마법 유닛이 나올 때의 마나": lambda d: d["rounds"][4]["foes"][0].update(energy=50),
        "한 칸으로 합치세요": lambda d: d["units"].update(twin={"unit": "Terran Marine", "name": "쌍둥이"}),
        "모르는 칸": lambda d: d.update(speed=3),
        "level 은": lambda d: d.update(level="아무거나"),
        "라운드는 3~60개": lambda d: d.update(rounds=d["rounds"][:2]),
        "와 같습니다": lambda d: d["rounds"][4].update(foes=copy.deepcopy(d["rounds"][5]["foes"])),
        "한꺼번에 못 나옵니다": lambda d: d["rounds"][4]["foes"][0].update(count=70),
        "gates 에 없습니다": lambda d: d["rounds"][4]["foes"][0].update(gate="뒤"),
        "text.wave 를 적어야": lambda d: d["rounds"][4].update(more=[{"after": 20, "foes": [{"unit": "ling", "count": 5}]}]),
        "text.retry 를 적어야": lambda d: d["rules"].update(lives=3, retry_gas=50),
        "가장 싼 유닛도 못": lambda d: d["rules"].update(lives=3, retry_gas=1),
        "비콘 옆 자리": lambda d: d["shop"]["goods"][0].update(at=[10, 10]),
        "모르는 자리표": lambda d: d["text"].update(cleared="가스 {gas} {money}"),
        "지는 조건은 빨강": lambda d: d["text"].update(goal=d["text"]["goal"].replace("\x06", "")),
        "조사를 둘 다": lambda d: d["text"].update(lost="유닛을(를) 잃었습니다"),
        "파일런에서 멀어": lambda d: d["land"]["shop"].update(places={"Protoss Gateway": [23, 18]}),
        "겹칩니다": lambda d: d["land"]["shop"].update(places={"Protoss Gateway": [13, 13]}),
        "섞여 있습니다: Terran Academy": lambda d: d["land"]["shop"].update(places={"Terran Academy": [18, 4]}),
        "shop.labs.zerg 에 {at, wide}": lambda d: d["land"]["shop"]["labs"].pop("zerg"),
        "x/2+y": lambda d: d["land"]["seats"].__setitem__(0, [0, 1]),
        "없는 지형입니다": lambda d: d["land"]["seat"].update(floor="tile:Lawn"),
        "extras 는": lambda d: d["shop"].update(extras={"stim": 20}),
        "bend.levels 에": lambda d: d["shop"]["upgrades"][0].update(max=20),
        "0~20단계입니다": lambda d: d["shop"]["upgrades"][0].update(max=20),
        "3~255단계입니다": lambda d: d["shop"]["upgrades"][0].update(start=3),
        "65535 를 넘습니다": lambda d: d["shop"]["upgrades"][0].update(more=300),
        "쓸모없는 버튼": lambda d: d["shop"]["upgrades"].append({"line": 12, "name": "날개", "price": 9}),
    }
    for need, change in cases.items():
        got = spoiled(change)
        assert need in got, f"'{need}' 로 거절되어야 하는데: {got or '통과했다'}"
    # 여러 잘못을 한 번에 모두 알려 준다
    both = spoiled(lambda d: (d["text"].update(lost=""), d["rounds"][3]["foes"][0].update(count=70)))
    assert "text.lost" in both and "한꺼번에" in both, both
    # 예시를 베껴 이름만 고친 설계
    with tempfile.TemporaryDirectory() as folder:
        d = raw()
        d["text"]["title"] = "새 이름"
        path = os.path.join(folder, "copy.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        assert "examples/ice-bend.json 과 같습니다" in str(plan.Rejected({"x": plan.fresh(plan.load(path))}))
        d["bend"] = {"similar": "얼음 맵이랑 똑같은데 이름만 바꿔 줘"}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        assert not plan.fresh(plan.load(path)), "사용자가 바란 닮은 맵은 만들어야 한다"


def test_original():
    """아무 말이 없으면 원본(G8B764TV)의 방식이 나온다. 다른 방식은 적어야 켜진다."""
    d = raw()
    d.pop("rules")
    for k in ("supply", "extras", "builds", "comsat", "nuke", "ammo"):
        d["shop"].pop(k, None)
    got = plan.prepare(d)
    assert got["rules"] == plan.USUAL and got["rules"]["win"] == "race"
    assert got["room"] == {"terran": 200, "zerg": 200, "protoss": 200} and all((u["start"], u["max"], u["more"]) == (0, 255, 0) for u in got["lines"].values())
    assert got["comsat"] and got["nuke"] == 100 and got["ammo"] == {army.SCARAB: 2}
    assert {b: v["price"] for b, v in got["builds"].items()} == {"Terran Bunker": 15, "Terran Missile Turret": 10, "Protoss Pylon": 25, "Protoss Photon Cannon": 15,
                                                                "Zerg Hatchery": 10, "Zerg Creep Colony": 15, "Zerg Sunken Colony": 0, "Zerg Spore Colony": 0}
    assert all(got["extras"][x] == 0 for x in ("storm", "lockdown", "mines", "plague", "consume", "hallucination", "burrow"))
    for path in (ICE, POND):                          # A, B 는 원본이 파는 마법 유닛과 일꾼을 모두 팔고 적으로도 낸다
        d = plan.load(path)
        name = lambda keys: {d["units"][k]["unit"] for k in keys}
        sold, foes = name(d["made"]), name({f["unit"] for r in d["rounds"] for f in plan.every_foe(r)})
        assert {"Protoss High Templar", "Zerg Defiler", "Zerg Lurker", "Protoss Reaver", "Terran Ghost", "Terran Vulture", *army.WORKERS} <= sold
        assert {"Protoss High Templar", "Zerg Defiler", "Zerg Lurker", "Protoss Reaver"} <= foes and d["comsat"] and d["nuke"]
        assert plan.vague(d) and not recipe.faults(d), "못 재는 것은 막지 않고 알린다"


def test_yard():
    """유닛을 뽑는 건물과 업그레이드하는 건물이 갈려 있다. 사용자가 섞인 기지를 바라면 만든다."""
    for path in (ICE, POND, PASSES, DOORS, CANYON):
        d = plan.load(path)
        yard = land.yard(d)
        make, lab = ({n for n, *_ in yard[k]} for k in ("shop", "labs"))
        assert lab and not land.mixed(d) and make & lab <= {"Protoss Pylon"}, path
        assert {army.GOODS[d["units"][k]["unit"]]["maker"] for k in d["made"]} <= make | {"Zerg Hydralisk Den"}, path
        assert {army.LINES[line][0] for line in d["lines"]} <= lab, path
        # 파일런을 두 구역에 세워도 인구는 그대로다
        d["_ids"] = {u["unit"] for u in d["units"].values()}
        for name, race in (("Protoss Pylon", "protoss"), ("Terran Supply Depot", "terran")):
            got = sum(n == name and who == 1 for n, _, _, who, *_ in recipe.placed(d))
            free = {"terran": 10 * sum(n == "Terran Command Center" for n, *_ in yard["shop"]), "protoss": 9 * ("Protoss Nexus" in make)}[race]
            assert not d["room"][race] or d["room"][race] <= got * 8 + free < d["room"][race] + 8, (path, name, got)
    d = raw()
    d["land"]["shop"]["places"] = {"Terran Academy": [18, 4]}
    d["bend"] = {"mixed": "그냥 한데 모여 있는 기지로 해 줘"}
    assert not recipe.faults(plan.prepare(d, os.path.realpath(ICE)))


def test_seats():
    """컴퓨터는 P8 하나라 사람 자리는 일곱이 기본이다. 적게 두려면 까닭을 적는다. 다 찬 판이 유닛 한도를 넘으면 거절한다."""
    for path in (ICE, POND, PASSES, DOORS, CANYON):
        d = plan.load(path)
        assert "players" not in raw(path) and d["players"] == 7 and len(d["land"]["seats"]) == 7, path

    def six(d):
        d["players"] = 6
        d["land"]["seats"].pop(), d["land"]["shops"].pop()
    assert "자리를 1개 남깁니다" in spoiled(six)
    assert not spoiled(lambda d: (six(d), d.update(bend={"few": "여섯 명이 모이는 모임에서 쓸 맵이다"})))
    assert "1~7" in spoiled(lambda d: d.update(players=8))
    d = plan.load(ICE)
    assert recipe.packed(d, {"x": [{"crowd": {3: 90}}] * 4})[0] == [] and recipe.packed(d, {"x": [{"crowd": {3: 150}}] * 4})[0]


def free_air(d: dict) -> None:
    """예전에 거절하던 유닛으로: 배틀크루저부터 셔틀까지 건물에서 뽑고, 워브링어와 간트리서가 적으로 오고, 비콘에는 영웅 다크 템플러를 올린다."""
    for key, unit, name in (("valk", "Terran Valkyrie", "발키리"), ("vessel", "Terran Science Vessel", "베슬"), ("drop", "Terran Dropship", "드랍십"), ("queen", "Zerg Queen", "퀸"),
                            ("scourge", "Zerg Scourge", "스커지"), ("devour", "Zerg Devourer", "디바우러"), ("carrier", "Protoss Carrier", "캐리어"), ("cors", "Protoss Corsair", "커세어"),
                            ("arb", "Protoss Arbiter", "아비터"), ("shut", "Protoss Shuttle", "셔틀"), ("war", "Warbringer (Reaver)", "큰 리버"), ("gan", "Gantrithor (Carrier)", "큰 캐리어")):
        d["units"][key] = {"unit": unit, "name": name}
    sell = ["marine", "ghost", "cruiser", "valk", "vessel", "drop", "queen", "scourge", "muta", "guardian", "devour", "ling", "dragoon", "carrier", "cors", "arb", "shut"]
    d["shop"].update(goods=[{"unit": k, "price": {"marine": 10, "ling": 11, "scourge": 8}.get(k, 30)} for k in sell], starter="Protoss Dark Templar (Hero)",
                     upgrades=[{"line": 7, "name": "보병 공격", "price": 39}, {"line": 12, "name": "저그 비행 공격", "price": 39}])
    d["rounds"][6]["foes"] = [{"unit": "war", "count": 3}, {"unit": "valk", "count": 4}]
    d["rounds"][9]["foes"] = [{"unit": "gan", "count": 3}, {"unit": "marine", "count": 5}]
    use = {f["unit"] for r in d["rounds"] for f in plan.every_foe(r)} | set(sell) | {d["start_units"][0][0]}
    d["units"] = {k: u for k, u in d["units"].items() if k in use}
    L = d["land"]
    L["size"], L["seats"] = [256, 192], [[x, y if y < 64 else 96] for x, y in L["seats"]]
    L["shops"] = [[x, y + 36] for x, y in L["seats"]]
    L["shop"].update(size=[62, 34], shape=[{"rect": [2, 1, 51, 30]}], paint=[], terran={"at": [5, 4], "wide": 19}, zerg={"at": [5, 20], "wide": 17, "hives": 3}, protoss={"at": [5, 24], "wide": 19, "gap": 0},
                     labs={"terran": {"at": [32, 4], "wide": 19}, "zerg": {"at": [32, 20], "wide": 19}, "protoss": {"at": [32, 24], "wide": 19}})


def free_props(d: dict) -> None:
    """비콘에 나는 퀸을 올리고, 치료권은 결정, 견본은 옵저버, 용병은 인구를 먹는 커세어."""
    opt = d["options"]["passes"]
    d["units"][opt["unit"]] = {"unit": "Protoss Corsair", "name": "용병 커세어"}
    d["shop"]["starter"] = "Zerg Queen"
    opt.update(token="Khalis Crystal", sign="Protoss Observer")


def test_units():
    """유닛은 자유롭게. 막는 것은 게임이 막는 것과 그 유닛이면 판이 깨지는 것뿐이다."""
    foe = lambda unit, only=True: lambda d: (d["units"].update(x={"unit": unit, "name": "새 적"}), d["rounds"][3].update(foes=([] if only else d["rounds"][3]["foes"]) + [{"unit": "x", "count": 2}]))
    post = lambda name: lambda d: d["shop"].update(starter=name)
    token = lambda name: lambda d: d["options"]["passes"].update(token=name)
    sign = lambda name: lambda d: d["options"]["passes"].update(sign=name)
    for change, path in ((free_air, ICE), (free_props, PASSES), (foe("Warbringer (Reaver)"), ICE), (foe("Gantrithor (Carrier)"), ICE), (foe("Terran Valkyrie", False), ICE),
                         (post("Devouring One (Zergling)"), ICE), (post("Terran Dropship"), ICE), (token("Protoss Observer"), PASSES), (sign("Protoss Pylon"), PASSES)):
        assert not spoiled(change, path), (getattr(change, "__name__", ""), spoiled(change, path))
    for need, change, path in (("거저 깨집니다", foe("Terran Valkyrie"), ICE), ("트리거로 만들 수 없습니다", foe("Arcturus Mengsk (Battlecruiser)"), ICE), ("겹친 자리에 건물을", foe("Protoss Photon Cannon"), ICE),
                               ("units 에 있는 유닛이라", post("Zerg Zergling"), ICE), ("저 혼자 돌아다닙니다", post("Rhynadon (Badlands Critter)"), ICE), ("움직이지 못해", post("Zerg Larva"), ICE),
                               ("싸움터까지 닿습니다", post("Edmund Duke (Tank Mode)"), ICE), ("모르는 유닛입니다", post("없는 유닛"), ICE), ("인구를 주는 유닛이라", post("Yggdrasill (Overlord)"), ICE),
                               ("트리거로 만들 수 없습니다", token("Mineral Cluster Type 1"), PASSES), ("같은 유닛입니다", token("Terran Civilian"), PASSES), ("여러 개를 못 쌓습니다", token("Protoss Shield Battery"), PASSES),
                               ("저 혼자 돌아다닙니다", sign("Ursadon (Ice World Critter)"), PASSES),
                               ("건물에서 뽑아 주지 않습니다", lambda d: (d["units"].update(x={"unit": "Fenix (Zealot)", "name": "피닉스"}), d["shop"]["goods"].append({"unit": "x", "price": 30})), ICE)):
        assert need in spoiled(change, path), (need, spoiled(change, path) or "통과했다")
    d = raw()
    free_air(d)
    side = campaign.Side(plan.prepare(d))
    side.gas = 999
    assert not side.can("guardian"), "뮤탈이 없으면 가디언으로 못 변한다"
    side.buy("muta"), side.buy("guardian")
    assert [u.s["name"] for u in side.army if u.s["name"].startswith("Zerg")] == ["Zerg Guardian"]


def test_asks():
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 된다. 글, 규칙, 땅의 칸과 트리거까지 본다(난이도는 수치를 새로 맞춰야 한다)."""
    keep = lambda d, *names: d["shop"].update(goods=[g for g in d["shop"]["goods"] if g["unit"] in names])
    say = lambda d, **kw: d["text"].update(kw)
    drop = lambda d: [d["units"].pop(k) for k in list(d["units"]) if k not in {g["unit"] for g in d["shop"]["goods"]} | {f["unit"] for r in d["rounds"] for f in plan.every_foe(r)}]

    def terran(d):                                    # "테란만 나오는 맵으로"
        keep(d, "marine", "medic", "goliath", "tank")
        d["start_units"] = []
        d["shop"].update(upgrades=d["shop"]["upgrades"][:3], supply={"terran": 80})
        [d["land"]["shop"].pop(k) for k in ("zerg", "protoss", "overlords")]
        [d["land"]["shop"]["labs"].pop(k) for k in ("zerg", "protoss")]
        drop(d)

    def ground(d):                                    # "지상전만, 보스 없이"
        fly = {k for k, u in d["units"].items() if army.stats()[u["unit"]]["flyer"]} | {"boss"}
        for n, r in enumerate(d["rounds"]):
            r["foes"] = [f for f in r["foes"] if f["unit"] not in fly] or [{"unit": "ling", "count": 9 + n}]
        d["start_units"] = []
        drop(d)

    def split(d):                                     # "두 번에 나눠서, 뒤에서도 오게"
        d["land"]["seat"]["gates"] = {"뒤": [36, 16, 6, 6]}
        d["rounds"][3]["more"] = [{"after": 25, "foes": [{"unit": "ling", "count": 6, "gate": "뒤"}]}]
        say(d, then=", 이어서 {foes}", wave="\x06또 옵니다!\x02 {foes}")

    def boss_last(d):                                 # "보스는 부하가 다 죽으면 나오게"
        last = d["rounds"][-1]
        boss = [f for f in last["foes"] if f["unit"] == "boss"]
        last.update(foes=[f for f in last["foes"] if f not in boss], more=[{"after": "clear", "foes": boss}])
        say(d, then=", 다 잡으면 {foes}", wave="\x06나왔습니다!\x02 {foes}")

    def beacon(d):                                    # "비콘에 올라서 사게"
        d["land"]["shop"].update(size=[58, 28])
        d["shop"]["goods"] = [{"unit": "marine", "price": 9, "at": [46, 22]}, *[g for g in d["shop"]["goods"] if g["unit"] != "marine"]]
        d["text"]["beacons"]["buy"] = "소총병 사기"
        say(d, price="값")

    def lives(d):                                     # "목숨 세 개 줘, 30초 지나면 저절로 시작하게"
        d["rules"].update(lives=3, retry_gas=60, prep=30)
        say(d, retry="\x06목숨이 줄었습니다.\x02 {left}번 남았습니다.", soon="\x03{seconds}초 뒤\x02 시작합니다.")

    def reward(d):                                    # "킬마다 돈을 주고, 안 잃으면 보너스, 5라운드 깨면 영웅 하나"
        d["pay"] = {"kills": {"points": 300, "gas": 1}, "flawless": 10}
        d["units"]["hero"] = {"unit": "Fenix (Dragoon)", "name": "떠돌이 드라군"}
        d["rounds"][4]["reward"] = {"units": [["hero", 1]], "heal": True}
        say(d, reward="\x07{units}\x02 합류", flawless="\x07안 잃었습니다.\x02 가스 {gas}")

    def short(d):                                     # "8라운드짜리 짧고 아주 쉽게"
        d.update(level="쉬움", rounds=d["rounds"][:7] + d["rounds"][-1:], start_units=[])
        drop(d)

    def square(d):                                    # "우주 기지로 네모나게"
        L, F = d["land"], "tile:Platform"
        L.update(tileset="space", base="void")
        L.pop("ground", None)
        L["seat"].update(floor=F, shape=[{"rect": [2, 2, 58, 30]}], paint=[{"terrain": "tile:Plating", "shape": [{"rect": [20, 8, 20, 18]}]}])
        L["seat"].pop("holes", None)
        L["shop"].update(floor=F, paint=[])

    def stealth(d):                                   # "다크 템플러랑 레이스도 팔아 줘", "유닛은 원래 스타 그대로"
        for u in d["units"].values():
            [u.pop(k, None) for k in ("hp", "shields", "armor", "damage", "bonus", "siege")]
        d["shop"]["goods"] += [{"unit": "wraith", "price": 25}]

    def plain_war(d):                                 # "마법이랑 건물 짓기는 빼고 유닛끼리만", "인구는 32씩", "다 같이 이기게"
        keep(d, "marine", "medic", "goliath", "tank", "ling", "hydra", "ultra", "zealot", "dragoon")
        d["start_units"] = []
        for r in d["rounds"]:
            r["foes"] = [f for f in r["foes"] if f["unit"] not in ("templar", "defiler", "lurker", "reaver", "dark")]
        d["shop"].update(supply={"terran": 32, "zerg": 24, "protoss": 24}, comsat=False)
        d["rules"] = {"win": "together", "watch": "after"}
        d["text"]["wait"] = "아직 싸우는 사람이 있습니다."
        drop(d)

    def beacon_magic(d):                              # "비콘에서 템플러 둘을 세트로"
        d["land"]["shop"].update(size=[58, 28])
        d["shop"]["goods"] = [g for g in d["shop"]["goods"] if g["unit"] != "templar"] + [{"pack": [["templar", 2]], "name": "템플러 둘", "price": 60, "at": [46, 22]}]
        d["text"]["beacons"]["buy"] = "템플러 사기"
        say(d, price="값")

    for ask in (plain_war, beacon_magic, terran, ground, split, boss_last, beacon, lives, reward, short, square, stealth):
        d = raw()
        ask(d)
        ready = plan.prepare(d, os.path.realpath(ICE))
        why = recipe.faults(ready)
        rest = {k: [x for x in v if "상점" not in x and "shop." not in x] if k == "land.shop" else v for k, v in why.items()}      # 건물이 늘면 자리는 새로 잡아야 한다
        assert not any(rest.values()), (ask.__name__, why)
        assert "Trigger(" in recipe.triggers(ready), ask.__name__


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

def together(d: dict) -> None:
    """선택 항목: 다 깬 사람이 기다렸다가 함께 이긴다."""
    d["rules"].update(win="together", watch="after")
    d["text"]["wait"] = "아직 싸우는 사람이 있습니다."


def board(path=ICE, people=(1, 2, 3, 4, 5, 6, 7), stale=False, change=None) -> tuple[dict, flow.Board]:
    d = raw(path)
    change and change(d)
    d = plan.prepare(d, os.path.realpath(path))
    b = flow.Board(recipe.triggers(d), list(people), plan.STARTER, d["homes"].get("zerg", ("Zerg Overlord", 0)), stale)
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
        assert b.result == {me: "Victory"}, b.result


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


def test_flow_race():
    """원본: 먼저 끝까지 깬 사람이 그 자리에서 이기고 나머지는 진다."""
    for path in (ICE, POND):
        d, b = board(path, (2, 3))
        b.units[3]["muster3"]["Terran Ghost"] = 3
        go(b, 3)
        finish(d, b, 2)
        b.cycle(2)
        assert b.result == {2: "Victory", 3: "Defeat"}, b.result
        assert recipe.triggers(d).count("Victory()") == d["players"]


def test_flow_together():
    """선택 항목 rules.win 이 together. 먼저 다 깬 사람 때문에 남이 지지 않는다. 남은 사람이 다 깨거나, 지거나, 나가면 끝난다. P1 자리는 비어 있다."""
    for stale in (False, True):
        for end in ("깬다", "진다", "나간다", "먼저 깬 사람이 나간다"):
            d, b = board(people=(2, 3), stale=stale, change=together)
            unit = d["units"][next(iter(d["cost"]))]["unit"]
            b.units[3]["muster3"][unit] = 3
            go(b, 3)
            finish(d, b, 2)
            b.cycle(20)
            assert not b.result and foes(b, 3), (stale, end, b.result)
            assert [plain(t) for t in b.said[2]].count(plan.fill(d["text"]["wait"])) == 1, "기다리라는 글은 한 번 나온다"
            if end == "진다":
                b.units[3]["muster3"].clear()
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


def test_flow_full():
    """유닛 한도가 꽉 차 적이 하나도 안 나오면 깬 것으로 치지 않고 다시 부른다. 진 사람의 유닛은 모두 치운다."""
    d, b = board(people=(7,))
    b.units[7]["muster7"][d["units"][next(iter(d["cost"]))]["unit"]] = 3
    go(b, 7)
    while not foes(b, 7):
        b.cycle()
    for _ in range(3):                                # 나오자마자 지워 못 나온 것처럼 만든다
        slay(b, 7)
        b.cycle()
        assert foes(b, 7) and b.bank[7]["ore"] == 1, "빈 라운드를 깬 것으로 쳤다"
    b.cycle(5)
    b.units[7]["muster7"].clear()
    b.cycle(8)
    assert b.result == {7: "Defeat"} and not any(n for spot in b.units[7].values() for n in spot.values()), b.units[7]


def test_flow_lose():
    d, b = board()
    unit = d["units"][next(iter(d["cost"]))]["unit"]
    gift = d["units"][d["start_units"][0][0]]["unit"]
    for p in (1, 2, 3, 4):
        assert b.units[p][f"muster{p}"][gift] == 1, "처음부터 서 있는 유닛이 없다"
        b.units[p][f"muster{p}"][gift] = 0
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


def test_flow_builds():
    """원본: 싸움터에 건물만 남아 있어도 지지 않는다. 마인과 러커 알도 그렇다. 적은 남은 것에게 간다. 일꾼도 싸움터로 간다."""
    d, b = board(people=(1, 2))
    gift = d["units"][d["start_units"][0][0]]["unit"]
    b.units[1]["shop1"].update({"Terran SCV": 1, "Zerg Lurker": 1, "Protoss High Templar": 2})
    b.cycle()
    assert all(b.units[1]["muster1"][u] for u in ("Terran SCV", "Zerg Lurker", "Protoss High Templar")), b.units[1]["muster1"]
    for left in ("Terran Bunker", "Zerg Sunken Colony", recipe.MINE, recipe.LURKER_EGG):
        b.units[1]["muster1"].clear()
        b.units[1]["muster1"][left] = 1
        go(b, 1)
        b.cycle(12)
        assert not b.result and foes(b, 1), (left, b.result)
        slay(b, 1)
        b.cycle(3)
    b.units[1]["muster1"][gift] = 0
    go(b, 1)
    b.cycle(3)
    b.units[1]["muster1"].clear()
    b.cycle(10)
    assert b.result == {1: "Defeat"}, b.result
    rows = [t for t in recipe.triggers(d).split("//") if 'Move Location("Player 1"' in t]
    assert [next(k for k in recipe.bodies(d) if f'Move Location("Player 1", "{k}"' in t) for t in rows] == recipe.bodies(d)


def test_flow_leave():
    """처음부터 없는 사람의 자리에는 아무것도 안 나오고, 나간 사람의 자리는 치워진다."""
    d, b = board(people=(2, 4))
    unit = d["units"][next(iter(d["cost"]))]["unit"]
    b.units[2]["muster2"][unit] = 3
    b.units[4]["muster4"][unit] = 3
    b.units[2]["muster2"]["Terran Bunker"] = 1
    go(b, 2), go(b, 4)
    b.cycle(8)
    assert foes(b, 2) and foes(b, 4) and not foes(b, 1)
    b.leave(2)
    b.cycle(3)
    assert not foes(b, 2) and foes(b, 4), "나간 사람의 자리에 적이 남았다"
    slay(b, 4)
    b.cycle(3)
    assert b.bank[4]["ore"] == 2 and not b.result, "남은 사람의 판이 이어지지 않는다"


def test_flow_doors():
    """비콘으로 사기, 나뉘어 오는 적, 목숨, 사는 시간, 시간 제한, 잡은 만큼 받는 가스."""
    d, b = board(DOORS, (3,))
    name = {k: u["unit"] for k, u in d["units"].items()}
    first = next(iter(d["cost"].values()))
    kind, many = name[first["units"][0][0]], first["units"][0][1]

    def buy(k):
        b.units[3]["wait3"][plan.STARTER], b.units[3][f"buy{k} 3"][plan.STARTER] = 0, 1
        b.cycle()
    buy(0)
    assert b.bank[3]["gas"] == d["start_gas"] - first["price"] and b.units[3]["muster3"][kind] == many
    b.cycle(3)
    assert b.units[3]["wait3"][plan.STARTER] == 1 and b.units[3]["muster3"][kind] == many, "한 번 올리면 하나만 사고 제자리로 온다"
    b.bank[3]["gas"], said = first["price"] - 1, len(b.said[3])
    buy(0)
    b.cycle(3)
    assert b.units[3]["buy0 3"][plan.STARTER] == 1 and len(b.said[3]) == said, "모자라면 돌려보내지도 말하지도 않는다"
    assert b.units[3]["muster3"][kind] == many and b.bank[3]["gas"] == first["price"] - 1
    b.bank[3]["gas"] += first["price"] + 1            # 가스가 모이면 서 있던 채로 하나만 사고 제자리로 온다
    b.cycle(3)
    assert b.units[3]["muster3"][kind] == 2 * many and b.bank[3]["gas"] == first["price"] and b.units[3]["wait3"][plan.STARTER] == 1
    b.bank[3]["gas"] = 0
    # 사는 시간이 지나면 저절로 시작한다
    for _ in range(recipe.ticks(d["rules"]["prep"]) + 4):
        if foes(b, 3):
            break
        b.cycle()
    b.cycle(4)
    r = d["rounds"][0]
    assert foes(b, 3) == sum(f["count"] for f in r["foes"]), "저절로 안 시작했다"
    slay(b, 3)
    b.cycle(2)
    assert foes(b, 3) == sum(f["count"] for f in r["more"][0]["foes"]) and b.bank[3]["ore"] == 1, "앞을 다 잡으면 다음 무리가 와야 한다"
    b.score[3] = d["pay"]["kills"]["points"] * 5
    b.cycle(3)
    assert b.bank[3]["gas"] == 5 * d["pay"]["kills"]["gas"]
    slay(b, 3)
    b.cycle(3)
    assert b.bank[3]["ore"] == 2 and b.bank[3]["gas"] == 5 + r["gas"]
    # 시간이 되면 앞 무리가 남아 있어도 온다
    go(b, 3)
    b.cycle(8)
    before = foes(b, 3)
    b.cycle(recipe.ticks(d["rounds"][1]["more"][0]["after"]))
    assert foes(b, 3) > before
    # 전멸하면 목숨이 줄고 같은 라운드를 다시 한다. 시간이 넘어도 그렇다. 셋째에는 진다
    b.units[3]["muster3"][kind] = 0
    gas = b.bank[3]["gas"]
    b.cycle(8)
    assert not b.result and b.bank[3]["ore"] == 2 and foes(b, 3) == 0 and b.bank[3]["gas"] == gas + d["rules"]["retry_gas"]
    b.units[3]["muster3"][kind] = 4
    go(b, 3)
    b.cycle(recipe.ticks(d["rules"]["limit"]) + 6)
    assert not b.result and b.deaths[3, recipe.slots(d)["life"]] == 0 and foes(b, 3) == 0, "시간이 넘으면 목숨이 준다"
    go(b, 3)
    b.cycle(recipe.ticks(d["rules"]["limit"]) + 6)
    assert b.result == {3: "Defeat"}, b.result


def test_flow_canyon():
    """먼저 끝낸 사람이 이기는 판, 안 잃은 보너스, 보상 유닛, 서 있는 적."""
    d, b = board(CANYON, (1, 3))
    unit = d["units"][next(iter(d["value"]))]["unit"]
    b.units[3]["muster3"][unit] = b.units[1]["muster1"][unit] = 4
    gas = d["start_gas"]
    ally = d["units"][d["rounds"][3]["reward"]["units"][0][0]]["unit"]
    for n, r in enumerate(d["rounds"]):
        go(b, 1)
        b.cycle(7)
        lost = n % 2                                  # 한 번 걸러 하나씩 잃는다
        b.deaths[1, unit] += lost
        for _ in plan.waves(r):
            slay(b, 1)
            b.cycle(2)
        b.cycle(2)
        gas += r.get("gas", 0) + (0 if lost or "gas" not in r else d["pay"]["flawless"])
        assert b.bank[1]["gas"] == gas, (n + 1, b.bank[1]["gas"], gas)
        assert b.units[1]["muster1"][ally] == int(n >= 3)
    assert b.result == {1: "Victory", 3: "Defeat"}, b.result
    # 서 있는 적은 움직이라는 명령을 안 받는다
    rows = recipe.orders(d, "Player 1")
    wait = {(n, d["units"][f["unit"]]["unit"]) for n, r in enumerate(d["rounds"], 1) for f in plan.every_foe(r) if f.get("move") == "stand"}
    moved = {(int(c[0].split(", ")[2]), u) if c else (n, u) for c, u in rows for n in range(1, len(d["rounds"]) + 1)}
    assert not wait & moved, wait & moved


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
        for spot in ("wait", "hire", "heal"):
            b.units[1][f"{spot}1"][plan.STARTER] = int(spot == kind)
        b.cycle(2)
    step("hire")
    assert b.units[1]["muster1"][hero] == 1 and b.units[1]["vault1"][plan.TOKEN] == 0
    step("heal")
    assert b.units[1]["heal1"][plan.STARTER] == 1, "모자라면 돌려보내지 않는다"
    b.units[1]["vault1"][plan.TOKEN] = 2 * opt["heal"]
    b.cycle(3)
    assert b.units[1]["vault1"][plan.TOKEN] == opt["heal"] and b.units[1]["wait1"][plan.STARTER] == 1, "한 번 올리면 한 번만 쓰고 제자리로 온다"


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

def spells(d: dict, t: dict) -> None:
    """저장한 맵에서 마법과 탄, 먼저 깬 사람의 승리가 정말 켜져 있는지 바이트로 본다."""
    tech = lambda p, n: (t["PTEx"][p * 44 + n], t["PTEx"][528 + p * 44 + n], t["PTEx"][1144 + p * 44 + n])
    may = lambda p, name: t["PUNI"][p * 228 + army.stats()[name]["id"]]
    mine, foe = ({d["units"][k]["unit"] for k in keys} for keys in (plan.owned(d), {f["unit"] for r in d["rounds"] for f in plan.every_foe(r)}))
    for unit, skills in {"Protoss High Templar": (19, 20, 23), "Zerg Defiler": (14, 15, 16), "Zerg Lurker": (11, 32), "Terran Ghost": (1,), "Terran Vulture": (3,), "Terran Medic": (24, 30, 34)}.items():
        for n in skills:
            if unit in mine:
                assert all(tech(p, n) == (1, 1, 0) for p in range(d["players"])), (unit, n)
            if unit in foe:
                assert tech(7, n) == (1, int(n != 11), 0), ("적", unit, n)
    for unit, (shot, _) in army.AMMO.items():
        assert unit not in foe or may(7, shot) and f'Modify Unit Hanger Count("Player 8", "{unit}"' in recipe.triggers(d)
        assert unit not in mine or may(0, shot)
    assert all(may(p, b) for p in range(d["players"]) for b in d["builds"]) and bool(may(0, army.NUKE)) == bool(d["nuke"])
    # 이기는 트리거: 경주면 마지막 라운드의 적을 다 잡은 바로 그 트리거가 Victory 를 준다. 동맹 승리는 꺼져 있다
    wins = [b for b in (t["TRIG"][a:a + 2400] for a in range(0, len(t["TRIG"]), 2400)) if any(b[320 + 32 * k + 26] == 1 for k in range(64))]
    assert len(wins) == d["players"] and bool(t["FORC"][16] & 4) == (d["rules"]["win"] != "race")
    for b in wins if d["rules"]["win"] == "race" else ():
        rows = [struct.unpack_from("<IIIHBBBB", b, 20 * k) for k in range(16)]
        assert any(r[5] == 4 and r[2] == len(d["rounds"]) for r in rows), "마지막 라운드를 안 본다"      # Accumulate
        assert any(r[5] == 3 and r[1] == 7 and r[2] == 0 for r in rows), "적이 0 인지 안 본다"           # Bring, P8
    # 프리셋: 마나를 채워 나오는 적
    for (energy, dug), n in recipe.presets(d).items():
        valid, _, _, _, _, power = struct.unpack_from("<HHBBBB", t["UPRP"], 20 * (n - 1))
        assert not energy or power == energy, (n, valid, power)


def test_build():
    """다섯 설계가 맵이 되고, 공통 검사를 통과하고, 서로 거의 안 겹친다."""
    import compare_maps
    import scmap
    with tempfile.TemporaryDirectory() as folder:
        made = []
        for path in (ICE, POND, PASSES, DOORS, CANYON):
            out = os.path.join(folder, os.path.basename(path)[:-5] + ".scx")
            recipe.build(plan.load(path), out)
            made.append(out)
            tool = lambda name, *a: subprocess.run([sys.executable, os.path.join(SCRIPTS, name), *a], capture_output=True, text=True)
            for name in ("check_map.py", "check_buttons.py"):
                r = tool(name, out)
                assert r.returncode == 0, f"{name} {path}\n{r.stdout}{r.stderr}"
            eud = subprocess.run([scmap.find_cli(), "eud", "list", out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            assert "Memory" not in eud.stdout and "EUD" not in recipe.triggers(plan.load(path)), eud.stdout
            spells(plan.load(path), compare_maps.load(out))
            # 한 사람에게 처음부터 보이는 곳은 제 상점과 제 싸움터뿐이다. 남의 것까지 보는 것은 watch 가 always 인 설계만이다
            d, seen = plan.load(path), recipe.seen(out)
            L = d["land"]
            mine = lambda p: [(*L["shops"][p - 1], *L["shop"]["size"])] + ([(*L["seats"][p - 1], *L["seat"]["size"])] if d["rules"]["light"] == "field" else [])
            for p, share in seen.items():
                # 리빌러는 제 칸의 가장자리에서 SIGHT 칸까지 넘겨 보인다
                most = sum((w + 2 * recipe.SIGHT) * (h + 2 * recipe.SIGHT) for *_, w, h in mine(p)) / (L["size"][0] * L["size"][1])
                assert (d["rules"]["watch"] == "always" or share <= min(most, .35)), f"{path}: P{p} 에게 {share:.0%} 가 보인다"
            # 제 상점 바닥과 (light 가 field 면) 제 싸움터 바닥은 처음부터 밝다
            eyes = [(x / 32, y / 32, army.stats()[n]["sight"]) for n, x, y, who, *_ in recipe.placed(d) if who == 7 and n != "Start Location"]
            for piece, at in ((L["shop"], L["shops"][6]), *([(L["seat"], L["seats"][6])] if d["rules"]["light"] == "field" else [])):
                floor = land.cells(piece["shape"], piece["size"], L["seed"])
                dark = [(x, y) for x, y in floor if not any((at[0] + x - a) ** 2 + (at[1] + y - b) ** 2 <= r * r for a, b, r in eyes)]
                assert len(dark) < .02 * len(floor), f"{path}: 바닥 {len(dark)}/{len(floor)}칸이 어둡다"
        # 세력이 시야를 나누면 잡아낸다
        leak = os.path.join(folder, "leak.scx")
        subprocess.run([scmap.find_cli(), "force", "set", made[0], "1", "--shared-vision", "on", "-o", leak], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        assert min(recipe.seen(leak).values()) > 4 * max(recipe.seen(made[0]).values()) and any("시야" in w for w in recipe.differences(leak, plan.load(ICE)))
        # 같은 설계는 같은 맵이 된다
        again = os.path.join(folder, "again.scx")
        recipe.build(plan.load(ICE), again)
        assert compare_maps.load(made[0]) == compare_maps.load(again), "같은 설계인데 맵이 다르다"


def test_build_extra():
    """상점 비콘 하나와 회복 트리거를 얹는다."""
    with open(os.path.join(HERE, "examples", "extra", "fountain.txt"), encoding="utf-8") as f:
        extra = f.read()
    d = plan.load(ICE)
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "more.scx")
        recipe.build(d, out, [extra], recipe.more_places(["fountain=30,10,4,4"], d), recipe.more_units(["Protoss Shield Battery@32,8,12", "Vespene Geyser@36,8,12=10"], d))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_map.py"), out], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout
    for bad in ("Zerg Zergling@3,3,8", "없는 유닛@3,3,1"):
        try:
            recipe.more_units([bad], d)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_build_units():
    """바꾼 유닛이 저장본에도 들어 있고, 본디 유닛은 안 나온다. 혼자 한 라운드를 끝까지 돌려 본다."""
    names = {row["id"]: n for n, row in army.stats().items()}
    fresh, plan.fresh = plan.fresh, lambda d: []      # 예시에서 유닛만 바꾼 것이라 닮은 것은 안 본다
    try:
        for path, change in ((ICE, free_air), (PASSES, free_props)):
            d = raw(path)
            change(d)
            d = plan.prepare(d)
            with tempfile.TemporaryDirectory() as folder:
                out = os.path.join(folder, "free.scx")
                recipe.build(d, out)
                for tool in ("check_map.py", "check_buttons.py"):
                    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, tool), out], capture_output=True, text=True)
                    assert r.returncode == 0, r.stdout
                t = recipe.compare_maps.load(out)
            put = [(t["UNIT"][k + 16] + 1, names[struct.unpack_from("<H", t["UNIT"], k + 8)[0]], struct.unpack_from("<I", t["UNIT"], k + 32)[0]) for k in range(0, len(t["UNIT"]), 36)]
            born = {(struct.unpack_from("<I", t["TRIG"], a + 16)[0], names.get(struct.unpack_from("<H", t["TRIG"], a + 24)[0])) for o in range(0, len(t["TRIG"]), 2400) for a in range(o + 320, o + 2368, 32) if t["TRIG"][a + 26] in (11, 44)}
            assert all(sum(row[:2] == (p, d["starter"]) for row in put) == 1 for p in range(1, 8)) and not any(n == plan.STARTER for _, n, _ in put)
            if d["token"]:
                assert any(n == d["token"] for _, n in born) and not any(n == plan.TOKEN for _, n in born) and sum(row[:2] == (12, d["sign"]) for row in put) == 7
            assert all((7, d["units"][f["unit"]]["unit"]) in born for r in d["rounds"] for f in plan.every_foe(r))
            assert {d["units"][k]["unit"] for k in d["made"]} <= {n for i, n in names.items() if t["PUNI"][6 * 228 + i]}
            assert all(link for _, n, link in put if n in land.ADDONS), "애드온이 본 건물에 안 이어졌다"
            b = flow.Board(recipe.triggers(d), [7], d["starter"], d["homes"]["zerg"])
            b.cycle(2)
            b.units[7]["muster7"][d["units"][next(iter(d["cost"]))]["unit"]] = 3
            b.units[7]["wait7"][d["starter"]], b.units[7]["go7"][d["starter"]] = 0, 1
            b.cycle(8)
            assert foes(b, 7) and b.units[7]["wait7"][d["starter"]] == 1
            slay(b, 7)
            b.cycle(3)
            assert b.bank[7]["ore"] == 2 and (not d["token"] or b.units[7]["vault7"][d["token"]] == 1)
    finally:
        plan.fresh = fresh


def test_build_levels():
    """강화의 시작과 끝 단계는 설계에 적은 대로 저장된다. 안 적으면 0~255 다."""
    d = raw()
    for up in d["shop"]["upgrades"][:2]:
        up.update(max=20, start=1)
    d["bend"] = {"levels": "업글은 20까지만, 1에서 시작"}
    d = plan.prepare(d, os.path.realpath(ICE))
    assert not recipe.faults(d)
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "levels.scx")
        recipe.build(d, out)                          # 저장본이 설계와 다르면 여기서 거절된다
        top = recipe.compare_maps.load(out)["PUPx"]
        a, b, free = d["shop"]["upgrades"][0]["line"], d["shop"]["upgrades"][1]["line"], d["shop"]["upgrades"][2]["line"]
        for p in range(7):
            at = p * 61
            assert [(top[12 * 61 + at + x], top[at + x]) for x in (a, b, free)] == [(1, 20), (1, 20), (0, 255)], p


# --- skill: 난이도 검사가 망친 설계를 거른다 ---

def test_skill_easy_and_hard():
    """다 잴 수 있는 설계는 난이도가 어긋나면 거절하고, 못 재는 것이 섞인 설계는 무엇을 못 쟀는지와 함께 알리기만 한다."""
    for path, scale, need in ((CANYON, 2.2, "너무 쉽습니다"), (CANYON, .55, "너무 어렵습니다"), (ICE, 2.2, "너무 쉽습니다")):
        d = raw(path)
        d["start_gas"] = round(d["start_gas"] * scale)
        for r in d["rounds"][:-1]:
            r["gas"] = round(r["gas"] * scale)
        ready = plan.prepare(d)
        why, look = campaign.problems(ready, campaign.survey(ready, 8, again=0))
        if plan.vague(ready):
            assert not why and any("못 쟀습니다" in w for w in look) and any(need in w for w in look), (path, scale, why, look)
        else:
            assert any(need in w for w in why), (path, scale, why)


def test_skill_one_unit():
    """한 유닛만 사도 되는 설계는 거절된다."""
    d = raw()
    next(g for g in d["shop"]["goods"] if g["unit"] == "marine")["price"] = 2
    d["units"]["marine"]["hp"] = 90
    ready = plan.prepare(d)
    why, _ = campaign.problems(ready, campaign.survey(ready, 8, again=0))
    assert any("소총병만 사도" in w for w in why + _), why + _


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
            foe = [(0, [(army.spec("Protoss Zealot", d["units"]["zealot"], False), 9, (d["field"][1], 0), False)])]
            army.fight(side.army, foe, *d["field"], hand, random.Random(seed))
            total += len(side.army)
        left.append(total)
    assert left[0] < left[1] <= left[2] + 6, left


def test_skill_damage():
    """피해는 방어력을 뺀 뒤 폭발·진동·크기 배율을 곱한다."""
    small, big = ({"armor": 1, "size": n} for n in (1, 3))
    assert army.bite((21, 1, army.FACTOR[1]), small) == 10 and army.bite((21, 1, army.FACTOR[1]), big) == 20
    assert army.bite((9, 3, army.FACTOR[2]), small) == 24 and army.bite((9, 3, army.FACTOR[2]), big) == 6


GROUPS = {"rules": "test_rules test_original test_yard test_seats test_units test_words test_asks", "flow": "test_flow_", "land": "test_land", "build": "test_build", "skill": "test_skill_"}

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
