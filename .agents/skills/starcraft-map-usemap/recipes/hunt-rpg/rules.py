"""한 판의 규칙을 트리거로 옮긴다. 값과 자리는 모두 설계에서 온다.

흐름: 직업 고르기(CHOOSE) -> 사냥하고 디스크 모으기(HUNT) -> 모두 모으면 WON, 모두 죽으면 LOST.
값은 이 맵에 나오지 않는 건물의 죽음 수에 적는다.
"""
from __future__ import annotations

import re

import options as O
import scmap
from design import crowd as crowd_of, FOE, KEEP, POWERED, SHIP, flies, known_units, labs_of

SYS, CREW, HOLD = f"Player {FOE}", f"Player {SHIP}", f"Player {KEEP}"
ME = "Current Player"
CPS = 12                      # 하이퍼 트리거에서 1초에 도는 바퀴 수(Fastest 어림값)
TIMER = 0.672                 # Elapsed Time 한 칸의 실제 초
HUNT, WON, LOST = 1, 2, 3     # phase (0 은 직업 고르는 때)
CHOOSING, PLAYING, OUT = 1, 2, 3      # state (0 은 빈자리)
READ = 5                      # 승패 글을 읽는 초
AIRLESS = 56                  # 로케이션 높이 깃발: 공중 세 칸을 뺀다
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 건물만 고르고, 나타나면 건너뛴다
POOL = ["Terran Command Center", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Supply Depot",
        "Terran Refinery", "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport",
        "Terran Control Tower", "Terran Science Facility", "Terran Covert Ops", "Terran Physics Lab",
        "Terran Machine Shop", "Terran Missile Turret", "Terran Bunker", "Ion Cannon", "Zerg Hatchery",
        "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den", "Zerg Defiler Mound",
        "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Ultralisk Cavern", "Zerg Spire",
        "Zerg Spawning Pool", "Zerg Extractor", "Protoss Nexus", "Protoss Robotics Facility",
        "Protoss Assimilator", "Protoss Observatory", "Protoss Gateway", "Protoss Citadel of Adun",
        "Protoss Cybernetics Core", "Protoss Templar Archives", "Protoss Stargate",
        "Protoss Fleet Beacon", "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay",
        "Protoss Shield Battery", "Infested Command Center", "Zerg Cerebrate", "Protoss Temple",
        "Xel'Naga Temple", "Warp Gate", "Psi Disrupter", "Power Generator", "Overmind Cocoon"]


# --- 글 ---

PARTICLES = {"이": ("이", "가"), "을": ("을", "를"), "은": ("은", "는"), "과": ("과", "와"),
             "으로": ("으로", "로")}


def fill(text: str, **values) -> str:
    """{이름} 을 채운다. {이름|이} 는 받침을 보고 조사까지 붙인다."""
    def put(m):
        if m[1] not in values:
            raise ValueError(f"글에 모르는 값 {{{m[1]}}} 가 있습니다. 쓸 수 있는 것: {', '.join(sorted(values))}")
        word, pair = str(values[m[1]]), PARTICLES.get(m[2])
        if not pair:
            return word
        code = ord(word[-1]) - 0xAC00 if word else -1
        tail = code % 28 if 0 <= code < 11172 else 0
        return word + (pair[0] if tail and not (m[2] == "으로" and tail == 8) else pair[1])
    return re.sub(r"\{(\w+)(?:\|(\w+))?\}", put, text)


def shown(spec: dict) -> str:
    """화면에 쓰는 유닛 이름. 설계가 정하지 않으면 흔히 부르는 한국어 이름을 쓴다."""
    return spec.get("name") or known_units()[spec["unit"]][0]


def common(design: dict) -> dict:
    """어느 글에서나 쓸 수 있는 값."""
    text, g = design["text"], design["growth"]
    raids = [b for b in design["bases"] if b.get("raid") is not None]
    return {"ship": text["names"]["ship"], "disk": text["names"]["disk"], "lab": text["names"]["lab"],
            "disks": len(design["disks"]), "every": g["point_every"], "evolve": " / ".join(map(str, g["evolve"])),
            "classes": ", ".join(text["classes"][c["id"]]["name"] for c in design["classes"]),
            "seconds": design["ship"]["choose_seconds"],
            "easy": ", ".join(text["bases"][b["id"]]["name"] for b in design["bases"][:2]),
            "raiders": ", ".join(text["bases"][b["id"]]["name"] for b in raids)}


def goal_text(design: dict) -> str:
    """임무 목표. 켠 선택 항목이 있으면 그 줄을 뒤에 붙인다."""
    base = common(design)
    return "\n".join([fill(design["text"]["goal"], **base)] + [fill(words["goal"], **base, **kw) for words, kw in O.lines(design)])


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

def play_units(design: dict) -> set[str]:
    ship = design["ship"]
    out = {s["unit"] for c in design["classes"] for s in c["stages"]} | {s["unit"] for s in design["foes"].values()}
    out |= set(design["buildings"]) | {g["unit"] for g in ship["guards"]}
    out |= {ship["unit"], ship["flying"], ship["chooser"], design["disk"]["unit"], "Start Location", "Protoss Pylon"}
    out |= {beacon(c) for c in design["classes"]} | O.units(design)
    # 강화 건물은 직업에 따라 달라지니 될 수 있는 것을 모두 뺀다
    return out | {"Terran Engineering Bay", "Terran Armory", "Protoss Forge", "Protoss Cybernetics Core",
                  "Zerg Evolution Chamber", "Zerg Spire"}


def beacon(cls: dict) -> str:
    return cls.get("beacon", "Terran Beacon")


def slots(design: dict, extra_units=()) -> dict[str, str]:
    """값 이름 -> 죽음 수를 빌려 쓰는 유닛. 남는 칸은 더 얹을 때 쓴다."""
    people = ["state", "class", "stage", "lab", "beat"] + O.slots(design)
    ours = ["phase", "heads", "tick", "busy", "alive", "walkers", "wings", "done", "wait", "end", "raid", "raided"]
    ours += [f"taken {c['id']}" for c in design["classes"]]
    ours += [f"disk {i}" for i in range(1, len(design["disks"]) + 1)]
    ours += [f"spawn {b['id']} {s['foe']}" for b in design["bases"] for s in b["spawn"]]
    free = [u for u in POOL if u not in play_units(design) | set(extra_units)]
    # 사람 칸과 Player 8 칸은 같은 유닛을 써도 주인이 달라 섞이지 않는다
    over = max(len(ours), len(people)) - len(free)
    if over > 0:
        raise ValueError(f"직업·디스크·기지가 너무 많아 값을 적을 칸이 {over}개 모자랍니다")
    return {**dict(zip(people, free)), **dict(zip(ours, free))}


def spare(design: dict, slot: dict, taken=()) -> list[str]:
    """아무도 안 쓰는 죽음 수 칸. 추가로 놓는 유닛(taken)도 뺀다."""
    return [u for u in POOL if u not in slot.values() and u not in play_units(design) | set(taken)]


def named(text: str, slot: dict, free: list[str]) -> str:
    """추가 트리거 글의 "{phase}" 같은 이름을 실제 칸으로 바꾼다. "{free 1}" 부터는 빈 칸이다."""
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
    text, ship, grow = design["text"], design["ship"], design["growth"]
    classes, bases, disks = design["classes"], design["bases"], design["disks"]
    base, out = common(design), []
    crowd = range(1, design["players"] + 1)
    secs = lambda s: max(1, round(s * CPS))
    clock = lambda s: round(s / TIMER)

    def add(owners, conditions, actions, keep=True):
        out.append(trig(owners, conditions, actions, keep))

    def my(key, how, n, who=ME):
        return f'Deaths("{who}", "{slot[key]}", {how}, {n})'

    def our(key, how, n):
        return my(key, how, n, SYS)

    def put(key, how, n, who=ME):
        return f'Set Deaths("{who}", "{slot[key]}", {how}, {n})'

    def ours(key, how, n):
        return put(key, how, n, SYS)

    def say(key, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(text[key], **base, **kw))}")'

    def objectives(key, **kw):
        return f'Set Mission Objectives("{esc(fill(text[key], **base, **kw))}")'

    def at(where, how="At least", n=1, who=ME, unit="Men"):
        return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'

    def has(unit, how="At least", n=1, who=ME):
        return f'Command("{who}", "{unit}", {how}, {n})'

    def score(n):
        return f'Score("{ME}", Kills and razings, At least, {n})'

    vision = [f'Run AI Script("+Vi{i - 1}")' for i in [*crowd, SHIP]]
    choosing, hunting = our("phase", "Exactly", 0), our("phase", "Exactly", HUNT)
    playing = my("state", "Exactly", PLAYING)
    goal = lambda: f'Set Mission Objectives("{esc(goal_text(design))}")'
    tell = lambda words, **kw: f'Display Text Message(Always Display, "{esc(fill(words, **base, **kw))}")'
    shop = O.Shop(design, add, people, tell, my, put, at, has, [hunting, playing], secs)
    here, away = shop.here, shop.away

    # 1. 들어오기. 실제로 들어온 사람의 트리거만 돈다. 고르는 동안은 적과도 싸우지 않는다.
    add(people, ["Always()"],
        vision + [f'Set Alliance Status("{p}", Ally)' for p in people + [CREW, HOLD, SYS]]
        + [put("state", "Set To", CHOOSING), ours("heads", "Add", 1), 'Center View("start")',
           f'Create Unit("{ME}", "{ship["chooser"]}", 1, "start")',
           f'Leader Board Points("{esc(fill(text["board"], **base))}", Kills and razings)',
           objectives("goal_choose"), say("intro")], keep=False)
    add(people, ["Always()"], [put("beat", "Set To", 3 * CPS)])

    # 2. 직업 고르기. 비콘을 밟으면 거기 선 유닛을 넘겨받는다. 한 직업에 한 명이다.
    for auto in (False, True):
        for n, c in enumerate(classes, 1):
            when = our("wait", "At least", secs(ship["choose_seconds"])) if auto else at(f"pad {c['id']}")
            add(people, [choosing, my("state", "Exactly", CHOOSING), our(f"taken {c['id']}", "Exactly", 0), when],
                [ours(f"taken {c['id']}", "Set To", 1), put("class", "Set To", n), put("stage", "Set To", 1),
                 put("state", "Set To", PLAYING),
                 f'Give Units to Player("{HOLD}", "{ME}", "{c["stages"][0]["unit"]}", 1, "show {c["id"]}")',
                 f'Remove Unit("{ME}", "{ship["chooser"]}")',
                 f'Remove Unit At Location("{HOLD}", "{beacon(c)}", All, "pad {c["id"]}")',
                 say("picked", name=text["classes"][c["id"]]["name"], hint=text["classes"][c["id"]]["hint"])])

    # 3. 출발. 모두 배 앞으로 모으고 적과 싸우기 시작한다.
    add(people, [hunting, playing],
        [f'Set Alliance Status("{SYS}", Enemy)', f'Move Unit("{ME}", "Men", All, "Anywhere", "start")',
         'Center View("start")', goal(), say("first")]
        + [f'Minimap Ping("base {b["id"]}")' for b in bases[:2]], keep=False)

    shop.start()
    shop.track([(n, k, s["unit"], flies(stats, c)) for n, c in enumerate(classes, 1) for k, s in enumerate(c["stages"], 1)])

    # 4. 배에서 회복, 강화하는 곳에 서 있는 동안만 강화 건물을 받는다.
    add(people, [playing, at("home")],
        [f'Modify Unit {what}("{ME}", "Men", 100, 0, "home")' for what in ("Hit Points", "Shield Points", "Energy")])
    for n, c in enumerate(classes, 1):
        mine, tools = my("class", "Exactly", n), labs_of(stats, c)
        # 프로토스 건물은 제 파일런이 있어야 돌아가니 파일런부터 함께 넘긴다
        tools = ["Protoss Pylon"] * bool(set(tools) & POWERED) + tools
        add(people, [hunting, mine, my("lab", "Exactly", 0), here("upgrade")],
            [put("lab", "Set To", 1)] + [f'Give Units to Player("{HOLD}", "{ME}", "{u}", All, "lab {c["id"]}")' for u in tools])
        add(people, [mine, my("lab", "Exactly", 1), away("upgrade")],
            [put("lab", "Set To", 0)] + [f'Give Units to Player("{ME}", "{HOLD}", "{u}", All, "lab {c["id"]}")' for u in tools])
    add(people, [hunting, here("upgrade")], [say("upgrade")], keep=False)

    # 5. 경험치(잡고 부순 점수)가 쌓이면 강화 점수 1, 정해진 점수마다 다음 유닛으로 진화.
    for i in range(1, grow["points"] + 1):
        add(people, [score(i * grow["point_every"])],
            [f'Set Resources("{ME}", Add, 1, ore)', say("point", count=i, points=grow["points"])], keep=False)
    for n, c in enumerate(classes, 1):
        for k, (old, new) in enumerate(zip(c["stages"], c["stages"][1:]), 1):
            due = [my("class", "Exactly", n), my("stage", "Exactly", k), playing, hunting, score(grow["evolve"][k - 1])]
            # 새 유닛이 정말 선 다음에 앞 유닛을 치운다. 자리가 막히면 다음 바퀴에 다시 만든다
            add(people, due + [has(old["unit"]), has(new["unit"], "Exactly", 0)],
                [f'Create Unit("{ME}", "{new["unit"]}", 1, "evolve")'])
            add(people, due + [has(new["unit"])],
                [f'Remove Unit("{ME}", "{old["unit"]}")', put("stage", "Set To", k + 1), 'Center View("evolve")',
                 say("evolved", name=shown(new))])

    # 선택 항목: 사고, 쓰고, 동료를 곁에 붙들어 둔다. 켜지 않았으면 아무것도 안 더한다.
    shop.sell()
    shop.spend()
    shop.follow()

    # 6. 돕는 직업은 수비 건물이 남아 있는 동안 경험치가 저절로 오른다.
    for n, c in enumerate(classes, 1):
        if "support" in c:
            keep, posts = c["support"], ship["posts"]
            safe = has(posts["unit"], "At least", posts["least"], CREW)
            for k in keep["stages"]:
                add(people, [hunting, playing, my("class", "Exactly", n), my("stage", "Exactly", k), our("tick", "Exactly", 0), safe],
                    [f'Set Score("{ME}", Add, {keep["xp"]}, Kills)'])
            add(people, [hunting, my("class", "Exactly", n)],
                [say("helper", xp=keep["xp"], post=posts["name"], least=posts["least"])], keep=False)

    # 7. 디스크: 사람이 밟으면 바로 배로 옮겨진다. 공중은 못 집되, 걸을 사람이 없으면 집는다.
    for i, d in enumerate(disks, 1):
        for spot, need in ((f"disk {i}", []), (f"air {i}", [our("wings", "Exactly", 1)])):
            add(people, [hunting, playing, our(f"disk {i}", "Exactly", 0), here(spot)] + need,
                [ours(f"disk {i}", "Set To", 1), ours("done", "Add", 1),
                 f'Move Unit("{HOLD}", "{design["disk"]["unit"]}", All, "air {i}", "store")'])
    for n in range(1, len(disks)):
        add(people, [hunting, our("done", "Exactly", n)], [say("disk", done=n, left=len(disks) - n)], keep=False)
    add(people, [hunting, our("wings", "Exactly", 1)], [say("wings")], keep=False)

    # 8. 죽으면 끝이다. 목숨은 하나다.
    for n, c in enumerate(classes, 1):
        for k, s in enumerate(c["stages"], 1):
            add(people, [playing, my("class", "Exactly", n), my("stage", "Exactly", k), has(s["unit"], "Exactly", 0)],
                [put("state", "Set To", OUT), say("out")] + shop.leave())

    # 9. 그때그때 알려 주는 글과 승패.
    for b in bases:
        words = text["bases"][b["id"]]
        kw = {"name": words["name"], "hint": words["hint"], "nest": text["names"].get(b["nest"], ""),
              "foe": ", ".join(shown(design["foes"][s["foe"]]) for s in b["spawn"])}
        add(people, [hunting, playing, at(f"base {b['id']}")], [say("enter", **kw)], keep=False)
        add(people, [hunting, at(f"base {b['id']}", "Exactly", 0, SYS, b["nest"])], [say("nest_down", **kw)], keep=False)
    add(people, [hunting, our("raided", "Exactly", 1)], [say("raid"), 'Minimap Ping("home")'])
    for phase, key, end in ((WON, "won", "Victory()"), (LOST, "lost", "Defeat()")):
        add(people, [our("phase", "Exactly", phase)], [say(key)], keep=False)
        add(people, [our("phase", "Exactly", phase), our("end", "At least", secs(READ))], [end], keep=False)

    # 10. 배와 수비대, 맡아 두는 쪽. 배가 날아와 떨어지는 장면도 여기서 만든다.
    add([CREW], ["Always()"], vision + [f'Set Alliance Status("{p}", Ally)' for p in people + [HOLD, SYS]]
        + [f'Create Unit("{CREW}", "{ship["flying"]}", 1, "arrive")',
           f'Order("{CREW}", "{ship["flying"]}", "Anywhere", "wreck", move)'], keep=False)
    add([CREW], [our("phase", "At most", HUNT), at("wreck", unit=ship["flying"])],
        [f'Kill Unit("{CREW}", "{ship["flying"]}")'], keep=False)
    # 못 오더라도 출발 전에는 반드시 세워 둔다
    for when in ([has(ship["flying"], "Exactly", 0), "Elapsed Time(At least, 4)"], [hunting]):
        add([CREW], when + [has(ship["unit"], "Exactly", 0)],
            [f'Remove Unit("{CREW}", "{ship["flying"]}")',
             f'Create Unit("{CREW}", "{ship["unit"]}", 1, "wreck")',
             f'Set Invincibility("{CREW}", "{ship["unit"]}", "Anywhere", enable)'])
    add([CREW], ["Always()"], ['Run AI Script At Location("EnBk", "home")'], keep=False)
    add([CREW], [hunting], [f'Set Alliance Status("{SYS}", Enemy)'], keep=False)
    add([HOLD], ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in people + [CREW, SYS]], keep=False)
    add([HOLD], [hunting], [f'Remove Unit("{HOLD}", "{b}")' for b in sorted({beacon(c) for c in classes})]
        + [f'Remove Unit At Location("{HOLD}", "Men", All, "show {c["id"]}")' for c in classes], keep=False)

    # 11. 적 컴퓨터. 사람 트리거가 모두 돈 다음에 돈다.
    add([SYS], ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in people + [CREW, HOLD]]
        + ["Leaderboard Computer Players(disable)"], keep=False)
    add([SYS], [hunting], [f'Set Alliance Status("{p}", Enemy)' for p in people + [CREW]], keep=False)
    add([SYS], ["Always()"], [ours("tick", "Add", 1), ours("busy", "Set To", 0), ours("alive", "Set To", 0),
                              ours("walkers", "Set To", 0), ours("raided", "Set To", 0)] + [put("beat", "Subtract", 1, p) for p in people])
    add([SYS], [our("tick", "At least", CPS)], [ours("tick", "Set To", 0)])
    add([SYS], [choosing], [ours("wait", "Add", 1)])
    for p in people:
        # 나간 사람의 자리는 비운다
        add([SYS], [my("beat", "Exactly", 0, p), my("state", "At least", 1, p)],
            [put("state", "Set To", 0, p), f'Remove Unit("{p}", "Men")'])
        add([SYS], [my("state", "Exactly", CHOOSING, p)], [ours("busy", "Add", 1)])
        add([SYS], [my("state", "Exactly", PLAYING, p)], [ours("alive", "Add", 1)])
        for n, c in enumerate(classes, 1):
            if not flies(stats, c):
                add([SYS], [my("state", "Exactly", PLAYING, p), my("class", "Exactly", n, p)], [ours("walkers", "Add", 1)])
    add([SYS], [hunting, our("done", "At least", len(disks))], [ours("phase", "Set To", WON)])
    add([SYS], [hunting, our("alive", "Exactly", 0)], [ours("phase", "Set To", LOST)])
    add([SYS], [our("walkers", "At least", 1)], [ours("wings", "Set To", 0)])
    add([SYS], [hunting, our("walkers", "Exactly", 0)], [ours("wings", "Set To", 1)])
    add([SYS], [our("phase", "At least", WON)], [ours("end", "Add", 1)])
    spawns = [(b, s, f"spawn {b['id']} {s['foe']}", design["foes"][s["foe"]]["unit"]) for b in bases for s in b["spawn"]]
    # 배가 떨어지는 장면을 볼 만큼은 기다렸다가 출발한다
    ready = [choosing, f"Elapsed Time(At least, {clock(8)})", our("busy", "Exactly", 0), our("alive", "At least", 1)]
    for h in crowd:
        big = [(b, row, k) for b in bases for k, row in enumerate(b["buildings"], 1) if len(row) > 3 and row[3] > h]
        add([SYS], ready + [our("heads", "Exactly", h)],
            [f'Create Unit("{SYS}", "{unit}", {crowd_of(design, s["cap"], h)}, "spawn {b["id"]}")' for b, s, _, unit in spawns]
            + [f'Remove Unit At Location("{SYS}", "Any unit", All, "more {b["id"]} {k}")' for b, _, k in big], keep=False)
    add([SYS], ready, [ours("phase", "Set To", HUNT)], keep=False)

    # 적이 나오는 건물이 서 있는 동안 정해진 수까지 다시 나온다. 부수면 멈춘다.
    for b, s, key, unit in spawns:
        # 같은 적이 나오는 기지가 여럿이면 함께 세어, 멀리 끌려 나간 적 때문에 끝없이 불어나지 않게 한다
        for h in crowd:
            total = sum(crowd_of(design, o["cap"], h) for q in bases for o in q["spawn"] if o["foe"] == s["foe"])
            more = crowd_of(design, 1, h)
            short = [hunting, our("heads", "Exactly", h), at(f"base {b['id']}", unit=b["nest"], who=SYS),
                     at(f"base {b['id']}", "At most", crowd_of(design, s["cap"], h) - 1, SYS, unit),
                     has(unit, "At most", total + 2 * h, SYS)]
            add([SYS], short + [our(key, "At least", secs(s["every"]))],
                [f'Create Unit("{SYS}", "{unit}", {more}, "spawn {b["id"]}")', ours(key, "Set To", 0)])
            add([SYS], short, [ours(key, "Add", 1)])

    # 습격: 때가 된 기지의 적이 배로 몰려온다.
    raid, never = design["raid"], secs(design["raid"]["every"])
    add([SYS], [hunting], [ours("raid", "Add", 1)])
    lead = max(0, never - secs(raid["first"]))
    if lead:
        add([SYS], [hunting], [ours("raid", "Add", lead)], keep=False)
    add([SYS], [hunting, our("raid", "At least", never)], [ours("raid", "Set To", 0)])
    for b in bases:
        if b.get("raid") is not None:
            for foe in {s["foe"] for s in b["spawn"]}:
                unit = design["foes"][foe]["unit"]
                add([SYS], [hunting, our("raid", "Exactly", 0), f"Elapsed Time(At least, {clock(b['raid'])})"],
                    [ours("raided", "Set To", 1), f'Order("{SYS}", "{unit}", "base {b["id"]}", "home", attack)'])

    extra = named(extra, slot, spare(design, slot, taken))
    return scmap.TRIGGER_SEP.join(out + ([extra.strip()] if extra.strip() else []) + scmap.hyper_triggers(SYS))


def briefing(design: dict) -> str:
    base, text = common(design), design["text"]
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{design["classes"][0]["stages"][-1]["unit"]}", 0);\n']
    for line in text["briefing"]:
        line = fill(line, **base)
        ms = 2500 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = esc(goal_text(design))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])
