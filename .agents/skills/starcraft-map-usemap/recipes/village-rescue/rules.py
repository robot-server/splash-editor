"""한 판의 규칙을 트리거로 옮긴다. 값과 자리는 모두 설계에서 온다.

사람마다 상태가 있다: 고르기(CHOOSE) -> 지도(FIELD) <-> 싸움터(BATTLE) -> 마지막 싸움(LAST) -> 쓰러짐(OUT).
값은 이 맵에 나오지 않는 건물의 죽음 수에 적는다. 표식을 맡아 두는 쪽은 KEEP, 적은 FOE 다.
게임은 빈자리와 나간 사람 칸의 값을 바꾸는 액션을 무시한다. 그래서 접속 표시(here)와 표식을 맡겼는지(held)는
적 컴퓨터 칸에 사람마다 따로 두고, 사람 칸의 값(state 따위)은 here 가 살아 있을 때만 믿는다.
"""
from __future__ import annotations

import re

import design as D
import scmap
from design import FOE, KEEP, LABS

SYS, HOLD = f"Player {FOE}", f"Player {KEEP}"
ME = "Current Player"
CPS = 12                      # 하이퍼 트리거에서 1초에 도는 바퀴 수(Fastest 어림값)
CHOOSE, FIELD, BATTLE, LAST, OUT = 1, 2, 3, 4, 5      # state (0 은 빈자리)
PLAY, GATHER, END, WON, LOST = 0, 1, 2, 3, 4          # phase
READ = 7                      # 승패 글을 읽는 초
CALM = 3                      # 싸움이 끝나고 다시 부딪치지 않는 초
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 건물만 고르고, 나타나면 건너뛴다
POOL = ["Terran Comsat Station", "Terran Nuclear Silo", "Terran Refinery", "Terran Control Tower", "Terran Covert Ops",
        "Terran Physics Lab", "Terran Machine Shop", "Ion Cannon", "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal",
        "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Ultralisk Cavern", "Zerg Extractor", "Protoss Assimilator",
        "Protoss Observatory", "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Protoss Shield Battery",
        "Protoss Fleet Beacon", "Protoss Stargate", "Protoss Citadel of Adun", "Protoss Robotics Facility",
        "Infested Command Center", "Zerg Cerebrate", "Protoss Temple", "Xel'Naga Temple", "Warp Gate", "Psi Disrupter",
        "Power Generator", "Overmind Cocoon", "Zerg Spire", "Zerg Defiler Mound", "Zerg Hydralisk Den",
        "Zerg Spawning Pool", "Zerg Hatchery", "Protoss Templar Archives", "Protoss Cybernetics Core", "Protoss Gateway",
        "Protoss Nexus", "Terran Science Facility", "Terran Starport", "Terran Factory", "Terran Academy",
        "Terran Missile Turret", "Terran Bunker", "Terran Barracks", "Terran Supply Depot", "Terran Command Center"]
PARTICLES = {"이": ("이", "가"), "을": ("을", "를"), "은": ("은", "는"), "과": ("과", "와"), "으로": ("으로", "로")}
FOLK = "Terran SCV"


# --- 글 ---

def fill(text: str, **values) -> str:
    """{이름} 을 채운다. {이름|이} 는 받침을 보고 조사까지 붙인다."""
    def put(m):
        if m[1] not in values:
            raise ValueError(f"글에 모르는 값 {{{m[1]}}} 가 있습니다. 쓸 수 있는 것: {', '.join(sorted(values))}")
        word, pair = str(values[m[1]]), PARTICLES.get(m[2])
        if not pair:
            return word
        last = re.sub(r"[^가-힣0-9A-Za-z]", "", word)[-1:]
        code = ord(last) - 0xAC00 if last else -1
        tail = code % 28 if 0 <= code < 11172 else {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(last, 0)
        return word + (pair[0] if tail and not (m[2] == "으로" and tail == 8) else pair[1])
    return re.sub(r"\{(\w+)(?:\|(\w+))?\}", put, text)


def common(design: dict) -> dict:
    """어느 글에서나 쓸 수 있는 값."""
    t, up = design["text"], design["promote"]
    return {"home": t["names"]["home"], "token": t["names"]["token"], "lab": t["names"]["lab"], "portal": t["names"]["portal"],
            "villages": len(design["villages"]), "boss_level": design["final"]["level"], "seconds": design["final"]["gather"],
            "need_exp": up["exp"], "need_gold": up["gold"], "town": t["places"][up["village"]]["name"],
            "lose_exp": design["fall"]["exp"], "last": ", ".join(t["foes"]["last"])}


def goal_text(design: dict) -> str:
    base, charm = common(design), design.get("options", {}).get("charm")
    return fill(design["text"]["goal"], **base) + ("\n" + fill(charm["text"]["shop"], **base, **charm_words(design)) if charm else "")


def charm_words(design: dict) -> dict:
    c = design["options"]["charm"]
    return {"charm": c["name"], "price": c["price"], "max": c["max"], "shop": design["text"]["places"][c["village"]]["name"]}


def shops(design: dict) -> list[tuple[str, int, str]]:
    """돈을 쓰는 비콘마다 (로케이션, 값, 옆에 놓을 값 표시의 이름)."""
    base, charm = common(design), design.get("options", {}).get("charm")
    cost = fill(design["text"]["names"]["cost"], **base)
    return [(f"promote {order}", design["promote"]["gold"], cost) for order in ("first", "second")] + (
        [("charm", charm["price"], fill(charm["text"]["cost"], **base, **charm_words(design)))] if charm else [])


def group_text(design: dict, group) -> str:
    return ", ".join(f"{D.shown(design, k)} {n}" for k, n in group)


def esc(text: str) -> str:
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\\r\\n")
        elif ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 32:
            out.append(f"\\x{ord(ch):02X}")
        else:
            out.append(ch)
    return "".join(out)


# --- 값을 적는 칸 ---

def folk(design: dict) -> str:
    return design["text"]["names"].get("folk_unit", FOLK)


def play_units(design: dict) -> set[str]:
    out = {s["unit"] for _, s in D.fighters(design)} | set(LABS.values()) | {"Protoss Pylon", "Start Location", design["gate_unit"], design["token"], folk(design)}
    out |= {row[0] for h in [design["home"], *design["villages"]] for row in h["houses"]}
    return out


def packs(design: dict):
    """(번호, 지역, 돌아다니는 무리). 번호는 1부터이고 사람마다 '지금 싸우는 무리' 로 적는다."""
    rows = [(z, p) for z in design["zones"] for p in z["packs"]]
    return [(n, z, p) for n, (z, p) in enumerate(rows, 1)]


def slots(design: dict, stats: dict, taken=()) -> dict[str, str]:
    """값 이름 -> 죽음 수를 빌려 쓰는 유닛. 남는 칸은 더 얹을 때 쓴다."""
    people = ["state", "first", "second", "points", "save", "pack", "age", "calm", "rest", "told", "drawn", "charm"]
    people += [f"kind {k}" for k in range(1, len(D.kinds(design, stats)) + 1)]
    ours = ["phase", "tick", "second", "boss", "sized", "fighters", "crew", "saved", "wait", "final", "alive", "end", "round"]
    ours += [f"saved {v['id']}" for v in design["villages"]] + [f"taken {c['id']}" for c in design["classes"]]
    ours += [f"{k} {i}" for i in range(1, design["players"] + 1) for k in ("here", "held")]
    free = [u for u in POOL if u not in play_units(design) | set(taken)]
    # 사람 칸과 적 칸은 같은 유닛을 써도 주인이 달라 섞이지 않는다
    over = max(len(ours), len(people)) - len(free)
    if over > 0:
        raise ValueError(f"영웅과 마을이 너무 많아 값을 적을 칸이 {over}개 모자랍니다")
    return {**{f"my {k}": u for k, u in zip(people, free)}, **{f"our {k}": u for k, u in zip(ours, free)}}


def spare(design: dict, slot: dict, taken=()) -> list[str]:
    return [u for u in POOL if u not in slot.values() and u not in play_units(design) | set(taken)]


def named(text: str, slot: dict, free: list[str]) -> str:
    """추가 트리거 글의 "{our phase}" 같은 이름을 실제 칸으로 바꾼다. "{free 1}" 부터는 빈 칸이다."""
    def put(m):
        key = m[1]
        if key.startswith("free "):
            return f'"{free[int(key[5:]) - 1]}"'
        if key not in slot:
            raise ValueError(f"추가 트리거의 {{{key}}} 는 모르는 이름입니다. --show-names 로 보세요")
        return f'"{slot[key]}"'
    return re.sub(r'"\{([\w -]+)\}"', put, text)


# --- 트리거 ---

def trig(owners, conditions, actions, keep=True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(conditions) > 16 or len(body) > 64:
        raise ValueError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개는 너무 많습니다")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def triggers(design: dict, stats: dict, slot: dict, extra: str = "", taken=()) -> str:
    people = [f"Player {i}" for i in range(1, design["players"] + 1)]
    text, grow, fall, final = design["text"], design["growth"], design["fall"], design["final"]
    towns, classes, token = design["villages"], design["classes"], design["token"]
    kinds, base, out = D.kinds(design, stats), common(design), []
    charm = design.get("options", {}).get("charm")
    secs = lambda s: max(1, round(s * CPS))

    def add(owners, conditions, actions, keep=True):
        out.append(trig(owners, conditions, actions, keep))

    def my(key, how, n, who=ME):
        return f'Deaths("{who}", "{slot["my " + key]}", {how}, {n})'

    def our(key, how, n):
        return f'Deaths("{SYS}", "{slot["our " + key]}", {how}, {n})'

    def put(key, how, n, who=ME):
        return f'Set Deaths("{who}", "{slot["my " + key]}", {how}, {n})'

    def ours(key, how, n):
        return f'Set Deaths("{SYS}", "{slot["our " + key]}", {how}, {n})'

    tell = lambda words, **kw: f'Display Text Message(Always Display, "{esc(fill(words, **{**base, **kw}))}")'
    say = lambda key, **kw: tell(text[key], **kw)

    def at(where, how="At least", n=1, who=ME, unit="Men"):
        return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'

    def heal(where, hp=100, unit="Men"):
        return [f'Modify Unit {what}("{ME}", "{unit}", {hp if what != "Shield Points" or hp == 100 else 0}, 0, "{where}")'
                for what in ("Hit Points", "Shield Points")]

    state = lambda n, how="Exactly", who=ME: my("state", how, n, who)
    phase = lambda n, how="Exactly": our("phase", how, n)
    place = lambda v: text["places"][v["id"]]
    vision = [f'Run AI Script("+Vi{i - 1}")' for i in [*range(1, len(people) + 1), KEEP]]

    # 1. 들어오기. 실제로 들어온 사람의 트리거만 돈다.
    add(people, ["Always()"],
        vision + [f'Set Alliance Status("{p}", Ally)' for p in people + [HOLD]]
        + [put("state", "Set To", CHOOSE), f'Set Resources("{ME}", Set To, 0, ore and gas)',
           f'Create Unit("{ME}", "{token}", 1, "hall")', f'Set Invincibility("{ME}", "{token}", "hall", enable)', 'Center View("hall")',
           f'Leader Board Points("{esc(fill(text["board"], **base))}", Kills)',
           f'Set Mission Objectives("{esc(fill(text["goal_choose"], **base))}")', say("intro")], keep=False)

    # 2. 영웅 둘 고르기. 비콘을 밟으면 대기실에 선다. 한 영웅은 한 사람만 쓴다.
    for i, p in enumerate(people, 1):
        add([p], ["Always()"], [ours(f"here {i}", "Set To", 3 * CPS)])
        for n, c in enumerate(classes, 1):
            words, kind = text["classes"][c["id"]], kinds.index(D.upgrades_of(stats, c)) + 1
            lab = D.lab_of(stats, c)
            tools = ["Protoss Pylon"] * (lab == "Protoss Forge") + [lab]
            for order, before in (("first", [my("first", "Exactly", 0)]), ("second", [my("first", "At least", 1), my("second", "Exactly", 0)])):
                add([p], [state(CHOOSE), our(f"taken {c['id']}", "Exactly", 0), at(f"pad {c['id']}", unit=token)] + before,
                    [ours(f"taken {c['id']}", "Set To", 1), put(order, "Set To", n), put(f"kind {kind}", "Add", 1),
                     f'Create Unit("{ME}", "{c["stages"][0]["unit"]}", 1, "party {i}")']
                    + [f'Give Units to Player("{HOLD}", "{ME}", "{u}", All, "room {i}")' for u in tools]
                    + [f'Remove Unit At Location("{HOLD}", "Any unit", All, "pad {c["id"]}")',
                       f'Remove Unit At Location("{HOLD}", "Men", All, "show {c["id"]}")',
                       say("picked", name=words["name"], hint=words["hint"], left="하나 더 고르세요." if order == "first" else "")])
        ready = [state(CHOOSE), my("second", "At least", 1)]
        # 같은 계열 둘은 강화 하나가 둘 다 듣는다. 다른 계열이면 레벨마다 강화 점수를 둘 받는다
        for k in range(1, len(kinds) + 1):
            add([p], ready + [my(f"kind {k}", "Exactly", 2)], [put("points", "Set To", 1), say("same")], keep=False)
        add([p], ready + [my("points", "Exactly", 0)], [put("points", "Set To", 2), say("mixed")], keep=False)
        add([p], ready, [put("state", "Set To", FIELD), put("calm", "Set To", secs(CALM)),
                         f'Remove Unit At Location("{HOLD}", "Any unit", All, "room {i}")',
                         f'Move Unit("{ME}", "{token}", All, "Anywhere", "inn home")', 'Center View("inn home")',
                         f'Set Mission Objectives("{esc(goal_text(design))}")', say("first")]
            + [f'Minimap Ping("zone {z["id"]}")' for z in design["zones"] if z["level"] <= 1], keep=False)

        # 3. 지도: 표식을 따라다니는 칸, 회복, 무리와 부딪치기.
        near, field = f"near {i}", [state(FIELD), phase(PLAY)]
        add([p], [state(FIELD)], [f'Move Location("{ME}", "{token}", "Anywhere", "{near}")'])
        for n, h in enumerate([{"id": "home"}, *towns]):
            open_ = [our(f"saved {h['id']}", "Exactly", 1)] if n else []
            here = [state(FIELD), at(f"inn {h['id']}", unit=token)] + open_
            add([p], here, heal(f"room {i}") + [put("save", "Set To", n)])
            add([p], here + [my("rest", "Exactly", 0)], [say("heal"), put("rest", "Set To", secs(20))])
        enter = [put("state", "Set To", BATTLE), put("age", "Set To", 0), ours(f"held {i}", "Set To", 1),
                 f'Give Units to Player("{ME}", "{HOLD}", "{token}", 1, "{near}")']
        march = [f'Move Unit("{ME}", "Men", All, "room {i}", "arena ours")', 'Center View("arena")']
        for n, z, k in packs(design):
            mark = design["foes"][k["mark"]]["unit"]
            add([p], field + [my("calm", "Exactly", 0), at(f"zone {z['id']}", unit=token), at(near, who=SYS, unit=mark)],
                enter + [put("pack", "Set To", n), f'Move Unit("{SYS}", "{mark}", 1, "{near}", "den {z["id"]}")']
                + [f'Create Unit("{SYS}", "{design["foes"][f]["unit"]}", {m}, "arena foes")' for f, m in k["group"]]
                + march + [say("battle", foes=group_text(design, k["group"]))])

        # 4. 보스. 닿은 사람이 싸움을 열면 지도에 있는 사람이 모두 끌려간다.
        for n, v in enumerate(towns, 1):
            add([p], field + [my("calm", "Exactly", 0), our("boss", "Exactly", 0), our(f"saved {v['id']}", "Exactly", 0),
                              at(f"touch {v['id']}", unit=token), at(f"lair {v['id']}", who=SYS, unit=v["boss"]["unit"])],
                [ours("boss", "Set To", n), ours("sized", "Set To", 0),
                 f'Remove Unit At Location("{SYS}", "{v["boss"]["unit"]}", All, "lair {v["id"]}")',
                 f'Create Unit("{SYS}", "{v["boss"]["unit"]}", 1, "arena foes")'])
            pulled = [our("boss", "Exactly", n), my("drawn", "Exactly", 0)]
            add([p], [state(FIELD)] + pulled, enter + [put("drawn", "Set To", 1), put("pack", "Set To", 0)] + march
                + [say("boss", boss=place(v)["boss"], name=place(v)["name"])])
            add([p], [state(BATTLE)] + pulled, [put("drawn", "Set To", 1), say("boss", boss=place(v)["boss"], name=place(v)["name"])])

            # 부하는 끌려온 사람마다 나온다. 사람이 많을수록 한 사람 몫도 는다
            for h in range(1, len(people) + 1):
                add([p], [our("boss", "Exactly", n), my("drawn", "Exactly", 1), our("crew", "Exactly", h)], [put("drawn", "Set To", 2)]
                    + [f'Create Unit("{SYS}", "{design["foes"][f]["unit"]}", {m}, "arena foes")' for f, m in D.escort(design, v, h)])

        # 5. 쓰러진 영웅은 조금 남은 체력으로 대기실에 돌아오고, 경험치를 잃는다. 마지막 싸움에서는 못 돌아온다.
        for c in classes:
            for k, s in enumerate(c["stages"]):
                name = text["classes"][c["id"]]["up" if k else "name"]
                dead = [f'Deaths("{ME}", "{s["unit"]}", At least, 1)']
                clear = f'Set Deaths("{ME}", "{s["unit"]}", Set To, 0)'
                if charm:
                    # 보스와 싸울 때만 듣는다. 작은 싸움에서 저절로 닳으면 아껴 둘 수가 없다
                    for now, where, chief in ((BATTLE, "arena", [our("boss", "At least", 1)]), (LAST, "final", [])):
                        add([p], [state(now), my("charm", "At least", 1)] + chief + dead,
                            [clear, put("charm", "Subtract", 1), f'Create Unit("{ME}", "{s["unit"]}", 1, "{where} ours")',
                             tell(charm["text"]["used"], name=name, **charm_words(design))])
                add([p], [state(FIELD, "At least"), state(BATTLE, "At most")] + dead,
                    [clear, f'Create Unit("{ME}", "{s["unit"]}", 1, "party {i}")', *heal(f"party {i}", fall["hp"], s["unit"]),
                     f'Set Score("{ME}", Subtract, {fall["exp"]}, Kills)', say("fallen", name=name)])

        # 6. 싸움의 끝. 적이 하나도 없으면 이기고, 내 영웅이 하나도 안 남으면 진다.
        add([p], [state(BATTLE)], [put("age", "Add", 1)])
        over = [state(BATTLE), my("age", "At least", CPS)]
        won = over + [our("boss", "Exactly", 0), at("arena", "Exactly", 0, SYS), at("arena")]
        for n, z, k in packs(design):
            add([p], won + [my("pack", "Exactly", n)], [f'Set Resources("{ME}", Add, {k["gold"]}, ore)', put("pack", "Set To", 0),
                                                        say("win", gold=k["gold"])])
        back = [put("state", "Set To", FIELD), put("calm", "Set To", secs(CALM)), ours(f"held {i}", "Set To", 0),
                f'Give Units to Player("{HOLD}", "{ME}", "{token}", 1, "{near}")']
        add([p], won, back + [f'Move Unit("{ME}", "Men", All, "arena", "party {i}")', f'Center View("{near}")'])
        for n, h in enumerate([{"id": "home"}, *towns]):
            add([p], over + [at("arena", "Exactly", 0), my("save", "Exactly", n)],
                back + [f'Move Unit("{ME}", "{token}", All, "Anywhere", "inn {h["id"]}")', f'Center View("inn {h["id"]}")', say("lose")])
        for t in ("calm", "rest", "told"):
            add([p], [my(t, "At least", 1)], [put(t, "Subtract", 1)])

        # 7. 승급. 처음 고른 영웅과 두 번째 영웅의 비콘이 따로 있다.
        up = design["promote"]
        for order in ("first", "second"):
            here = [state(FIELD), our(f"saved {up['village']}", "Exactly", 1), at(f"promote {order}", unit=token)]
            enough = [f'Score("{ME}", Kills, At least, {up["exp"]})', f'Accumulate("{ME}", At least, {up["gold"]}, ore)']
            for n, c in enumerate(classes, 1):
                old, new = (s["unit"] for s in c["stages"])
                add([p], here + [my(order, "Exactly", n), f'Command("{ME}", "{old}", At least, 1)'] + enough,
                    [f'Remove Unit("{ME}", "{old}")', f'Create Unit("{ME}", "{new}", 1, "party {i}")',
                     f'Set Resources("{ME}", Subtract, {up["gold"]}, ore)', put("told", "Set To", secs(20)),
                     say("promoted", name=text["classes"][c["id"]]["name"], up=text["classes"][c["id"]]["up"])])
                add([p], here + [my(order, "Exactly", n), f'Command("{ME}", "{old}", At least, 1)', my("told", "Exactly", 0)],
                    [put("told", "Set To", secs(12)), say("poor")])
        if charm:
            here = [state(FIELD), our(f"saved {charm['village']}", "Exactly", 1), at("charm", unit=token), my("told", "Exactly", 0)]
            rich, words = f'Accumulate("{ME}", At least, {charm["price"]}, ore)', charm_words(design)
            for full in range(charm["max"], 0, -1):
                add([p], here + [my("charm", "Exactly", full - 1), rich],
                    [put("charm", "Set To", full), f'Set Resources("{ME}", Subtract, {charm["price"]}, ore)',
                     put("told", "Set To", secs(3)), tell(charm["text"]["bought"], have=full, **words)])
            add([p], here + [my("charm", "At least", charm["max"])], [put("told", "Set To", secs(8)), tell(charm["text"]["full"], **words)])
            add([p], here + [my("charm", "At most", charm["max"] - 1)], [put("told", "Set To", secs(8)), tell(charm["text"]["poor"], **words)])

        # 8. 마지막 싸움으로. 모두 다 나은 몸으로 간다.
        for n, where in ((FIELD, f"room {i}"), (BATTLE, "arena")):
            add([p], [phase(END), state(n)],
                [f'Move Unit("{ME}", "Men", All, "arena", "final ours")', f'Move Unit("{ME}", "Men", All, "room {i}", "final ours")',
                 f'Remove Unit("{ME}", "{token}")', *([f'Remove Unit At Location("{HOLD}", "{token}", 1, "{near}")'] if n == BATTLE else []),
                 *heal("final"), put("state", "Set To", LAST), put("age", "Set To", 0), ours(f"held {i}", "Set To", 0), 'Center View("final")', say("last")])
        add([p], [state(LAST)], [put("age", "Add", 1)])
        add([p], [state(LAST), my("age", "At least", 2 * CPS), at("final", "Exactly", 0), phase(END)], [put("state", "Set To", OUT), say("out")])

    # 9. 레벨. 경험치는 잡은 점수다. 한 번 오른 레벨은 안 내려간다.
    for n, need in enumerate(grow["levels"], 1):
        for pts in (1, 2):
            add(people, [my("points", "Exactly", pts), f'Score("{ME}", Kills, At least, {need})'],
                [f'Set Resources("{ME}", Add, {pts}, gas)', say("level", level=n, points=pts)], keep=False)

    # 10. 그때그때 알려 주는 글.
    for z in design["zones"]:
        add(people, [state(FIELD), at(f"zone {z['id']}", unit=token)],
            [tell("\x03{name}\x02  {hint}", name=place(z)["name"], hint=fill(place(z)["hint"], **base, level=z["level"]))], keep=False)
    for n, v in enumerate(towns, 1):
        kw = {"name": place(v)["name"], "boss": place(v)["boss"], "level": v["level"], "exp": v["exp"], "gold": v["gold"],
              "hint": fill(place(v)["hint"], **base, level=v["level"]), "next": fill(place(v)["next"], **base)}
        add(people, [state(FIELD), our(f"saved {v['id']}", "Exactly", 0), at(f"warn {v['id']}", unit=token)], [say("lair", **kw)], keep=False)
        add(people, [our(f"saved {v['id']}", "Exactly", 1), my("second", "At least", 1)],
            [f'Set Score("{ME}", Add, {v["exp"]}, Kills)', f'Set Resources("{ME}", Add, {v["gold"]}, ore)', say("rescued", **kw)], keep=False)
        if "gate" in v:                             # 문이 정말 열렸을 때만 다음 보스를 가리킨다
            add(people, [our(f"saved {a}", "Exactly", 1) for a in v["gate"]["after"]] + [my("second", "At least", 1)],
                [f'Minimap Ping("lair {v["id"]}")'], keep=False)
        add(people, [our("round", "Exactly", n), my("second", "At least", 1)], [say("wiped", **kw)])
    add(people, [our("saved", "At least", len(towns))], [say("open"), 'Minimap Ping("portal")'], keep=False)
    add(people, [phase(PLAY), our("saved", "At least", len(towns)), state(FIELD), at("portal", unit=token)], [ours("phase", "Set To", GATHER)])
    add(people, [phase(GATHER)], [say("gather")], keep=False)
    for n, key, end in ((WON, "won", "Victory()"), (LOST, "lost", "Defeat()")):
        add(people, [phase(n)], [say(key)], keep=False)
        add(people, [phase(n), our("end", "At least", secs(READ))], [end], keep=False)

    # 11. 마을 쪽 컴퓨터.
    add([HOLD], ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in people + [SYS]]
        + [f'Create Unit("{HOLD}", "{folk(design)}", 2, "folk home")', f'Set Invincibility("{HOLD}", "Any unit", "Anywhere", enable)'], keep=False)

    # 12. 적 컴퓨터. 사람 트리거가 모두 돈 다음에 돈다.
    add([SYS], ["Always()"], [f'Set Alliance Status("{HOLD}", Ally)', "Leaderboard Computer Players(disable)"], keep=False)
    add([SYS], ["Always()"], [ours("tick", "Add", 1), ours("fighters", "Set To", 0), ours("crew", "Set To", 0), ours("alive", "Set To", 0),
                              ours("round", "Set To", 0)] + [ours(f"here {i}", "Subtract", 1) for i in range(1, len(people) + 1)])
    for i, p in enumerate(people, 1):
        # here 는 사람이 있으면 바퀴마다 다시 차고, 나가면 3초 만에 1 을 한 번 지나 0 이 된다. 빈자리는 처음부터 0 이다
        gone, here = [our(f"here {i}", "Exactly", 1)], [our(f"here {i}", "At least", 2)]
        add([SYS], gone + [our(f"held {i}", "Exactly", 1)], [f'Remove Unit At Location("{HOLD}", "{token}", 1, "near {i}")', ours(f"held {i}", "Set To", 0)])
        # 남은 유닛 치우기. 게임이 무시해도 진행에는 상관없다
        add([SYS], gone, [f'Remove Unit("{p}", "Any unit")'] + [f'Remove Unit At Location("Player 12", "Men", All, "{w}")' for w in ("arena", "final", f"room {i}")])
        add([SYS], here + [state(FIELD, "At least", p), state(BATTLE, "At most", p)], [ours("crew", "Add", 1)])
        add([SYS], here + [state(BATTLE, "Exactly", p)], [ours("fighters", "Add", 1)])
        add([SYS], here + [state(LAST, "Exactly", p)], [ours("alive", "Add", 1)])
    sweep = f'Remove Unit At Location("{SYS}", "Men", All, "arena")'
    for n, v in enumerate(towns, 1):
        boss, saved = v["boss"]["unit"], f"saved {v['id']}"
        now = our("boss", "Exactly", n)
        for h, part in enumerate(design["crowd"], 1):
            # 보스의 체력은 지금 하는 사람 수에 맞춘다
            add([SYS], [now, our("sized", "Exactly", 0), our("crew", "Exactly", h)],
                [f'Modify Unit {what}("{SYS}", "{boss}", {part}, 0, "arena")' for what in ("Hit Points", "Shield Points")] + [ours("sized", "Set To", 1)])
        add([SYS], [now, our(saved, "Exactly", 0), f'Deaths("{SYS}", "{boss}", At least, 1)'],
            [ours(saved, "Set To", 1), ours("saved", "Add", 1), f'Modify Unit Hit Points("{HOLD}", "Buildings", 100, 0, "town {v["id"]}")',
             f'Create Unit("{HOLD}", "{folk(design)}", 2, "folk {v["id"]}")', f'Set Invincibility("{HOLD}", "{folk(design)}", "Anywhere", enable)'])
        add([SYS], [now, our(saved, "Exactly", 1), at("arena", "Exactly", 0, SYS)], [ours("boss", "Set To", 0)])
        add([SYS], [now, our(saved, "Exactly", 1), our("fighters", "Exactly", 0)], [ours("boss", "Set To", 0)])
        add([SYS], [now, our(saved, "Exactly", 0), our("fighters", "Exactly", 0)],
            [sweep, f'Create Unit("{SYS}", "{boss}", 1, "lair {v["id"]}")', ours("boss", "Set To", 0), ours("round", "Set To", n)])
        if "gate" in v:
            add([SYS], [our(f"saved {a}", "Exactly", 1) for a in v["gate"]["after"]],
                [f'Remove Unit At Location("{HOLD}", "{design["gate_unit"]}", All, "gate {v["id"]}")'], keep=False)
    add([SYS], [our("boss", "Exactly", 0)], [put("drawn", "Set To", 0, p) for p in people])
    add([SYS], [our("boss", "Exactly", 0), our("fighters", "Exactly", 0), at("arena", who=SYS)], [sweep])

    # 돌아다니는 무리는 지역 안의 세 자리를 차례로 돈다. 길에서 멈춘 것은 가끔 첫 자리로 부른다.
    beat = our("tick", "At least", 2 * CPS)
    for n, z, k in packs(design):
        mark, zid = design["foes"][k["mark"]]["unit"], z["id"]
        ring = [1, 2, 3] if n % 2 else [3, 2, 1]
        add([SYS], [beat], [f'Order("{SYS}", "{mark}", "walk {zid} {a}", "walk {zid} {b}", move)' for a, b in zip(ring, ring[1:] + ring[:1])]
            + [f'Order("{SYS}", "{mark}", "den {zid}", "walk {zid} {ring[0]}", move)'])
        add([SYS], [our("second", "At least", 25)], [f'Order("{SYS}", "{mark}", "zone {zid}", "walk {zid} {ring[0]}", move)'])
    add([SYS], [our("second", "At least", 25)], [ours("second", "Set To", 0)])
    # 싸움터의 적은 가까운 영웅에게 달려든다
    for where in ("arena", "final"):
        for i, p in enumerate(people, 1):
            add([SYS], [beat, our(f"here {i}", "At least", 1), at(where, who=p), at(where, who=SYS)],
                [f'Move Location("{p}", "Men", "{where}", "prey")', f'Order("{SYS}", "Men", "{where}", "prey", attack)'])
    add([SYS], [beat], [ours("tick", "Set To", 0), ours("second", "Add", 1)])

    # 마지막 싸움
    add([SYS], [phase(GATHER)], [ours("wait", "Add", 1)])
    add([SYS], [phase(GATHER), our("wait", "At least", secs(final["gather"])), our("boss", "Exactly", 0)],
        [ours("phase", "Set To", END), ours("final", "Set To", 0)]
        + [f'Create Unit("{SYS}", "{b["unit"]}", 1, "final foes")' for b in final["bosses"]])
    for h, part in enumerate(design["crowd"], 1):
        add([SYS], [phase(END), our("crew", "Exactly", h)],
            [f'Modify Unit {what}("{SYS}", "{b["unit"]}", {part}, 0, "final")' for b in final["bosses"] for what in ("Hit Points", "Shield Points")]
            + [f'Create Unit("{SYS}", "{design["foes"][f]["unit"]}", {m * h}, "final foes")' for f, m in D.escort(design, final, h)], keep=False)
    add([SYS], [phase(END)], [ours("final", "Add", 1)])
    late = our("final", "At least", 4 * CPS)
    add([SYS], [phase(END), late, at("final", "Exactly", 0, SYS)], [ours("phase", "Set To", WON)])
    add([SYS], [phase(END), late, our("alive", "Exactly", 0)], [ours("phase", "Set To", LOST)])
    add([SYS], [phase(WON, "At least")], [ours("end", "Add", 1)])

    extra = named(extra, slot, spare(design, slot, taken))
    return scmap.TRIGGER_SEP.join(out + ([extra.strip()] if extra.strip() else []) + scmap.hyper_triggers(SYS))


def briefing(design: dict) -> str:
    base, text = common(design), design["text"]
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{design["classes"][0]["stages"][1]["unit"]}", 0);\n']
    for line in text["briefing"]:
        line = fill(line, **base)
        ms = 2500 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = re.sub(r"[\x02-\x07]", "", goal_text(design))      # 브리핑 화면에는 색을 넣지 않는다
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{esc(goal)}");\n}}', who + "".join(body) + "}"])
