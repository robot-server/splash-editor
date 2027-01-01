"""한 판의 규칙을 트리거로 옮긴다. 값과 자리는 모두 설계에서 온다.

흐름: 직업 고르기(CHOOSE) -> 사냥하고 디스크 모으기(HUNT) -> 끝맺음(pieces.finale)을 넘기면 WON, 모두 죽으면 LOST.
맵마다 갈리는 규칙은 pieces.py, 파는 것은 options.py 에 있다.
값은 이 맵에 나오지 않는 건물의 죽음 수에 적는다.
"""
from __future__ import annotations

import re

import options as O
import pieces as P
import scmap
import spells as M
import town as T
from design import bodies, crowd as crowd_of, forms, swell, FOE, KEEP, MARK, NEEDS, SHIP, flies, known_units, nodes, seats, tools as tools_of

SYS, CREW, HOLD = f"Player {FOE}", f"Player {SHIP}", f"Player {KEEP}"
ME = "Current Player"
CPS = 12                      # 하이퍼 트리거에서 1초에 도는 바퀴 수(Fastest 어림값)
TIMER = 0.672                 # Elapsed Time 한 칸의 실제 초
HUNT, WON, LOST = 1, 2, 3     # phase (0 은 직업 고르는 때)
CHOOSING, PLAYING, OUT, DOWN, WAITING = 1, 2, 3, 4, 5      # state (0 은 빈자리, 4 는 되살아나는 중, 5 는 동료를 기다림)
READ = 5                      # 승패 글을 읽는 초
STAY = 3                      # 고르는·살아 있는·걷는 사람이 있다는 표시가 남는 바퀴 수. 사람이 바퀴마다 다시 채운다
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
        "Xel'Naga Temple", "Warp Gate", "Psi Disrupter", "Power Generator", "Overmind Cocoon",
        # 적 AI 가 제 종족의 건물을 짓고 잃으면 그 칸을 못 쓴다. 모자라면 이 맵에 안 나오는 물건과 건물을 쓴다
        "Zerg Cerebrate Daggoth", "Khaydarin Crystal Formation", "Mature Crysalis", "Young Chrysalis", "Khalis Crystal", "Psi Emitter", "Flag",
        "Zerg Flag Beacon", "Terran Flag Beacon", "Protoss Flag Beacon", "Uraj Crystal", "Khaydarin Crystal", "Data Disc"]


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
    first = [b for b in design["bases"] if b.get("first")] or design["bases"][:2]
    return {"ship": text["names"]["ship"], "disk": text["names"]["disk"], "lab": text["names"]["lab"],
            "disks": len(design["disks"]), "every": g["point_every"], "evolve": " / ".join(map(str, g["evolve"])),
            "classes": ", ".join(text["classes"][c["id"]]["name"] for c in design["classes"]),
            "seconds": design["ship"]["choose_seconds"],
            "easy": ", ".join(text["bases"][b["id"]]["name"] for b in first),
            "lives": design.get("lives", {}).get("count", 1), "heads": design["aim"]["heads"], "players": design["players"],
            "raiders": ", ".join(text["bases"][b["id"]]["name"] for b in P.raiders(design))}


def goal_text(design: dict) -> str:
    """임무 목표. 켠 선택 항목이 있으면 그 줄을 뒤에 붙인다."""
    base = common(design)
    # 앞 줄의 색이 넘어오지 않게 덧붙는 줄은 기본색에서 시작한다
    return "\n".join([fill(design["text"]["goal"], **base)] + ["\x02" + fill(words["goal"], **base, **kw).lstrip("\x02") for words, kw in O.lines(design)])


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
    out = {s["unit"] for c in design["classes"] for s in bodies(c)} | {s["unit"] for s in design["foes"].values()}
    out |= set(design["buildings"]) | {g["unit"] for g in ship["guards"]}
    out |= {ship["unit"], ship.get("flying", ship["unit"]), ship["chooser"], design["disk"]["unit"], "Start Location", "Protoss Pylon", MARK}
    out |= {beacon(c) for c in design["classes"]} | O.units(design) | P.units(design) | set(NEEDS.values()) | T.units(design)
    out |= {r["unit"] for _, r in M.rides(design, bodies)} | {"Protoss Robotics Support Bay"}
    # 강화 건물은 직업에 따라 달라지니 될 수 있는 것을 모두 뺀다
    return out | {"Terran Engineering Bay", "Terran Armory", "Protoss Forge", "Protoss Cybernetics Core",
                  "Zerg Evolution Chamber", "Zerg Spire"}


def beacon(cls: dict) -> str:
    return cls.get("beacon", "Terran Beacon")


def slots(design: dict, extra_units=()) -> dict[str, str]:
    """값 이름 -> 죽음 수를 빌려 쓰는 유닛. 남는 칸은 더 얹을 때 쓴다."""
    mine, extra = P.slots(design)
    people = ["state", "class", "stage", "lab"] + ["seat"] * any(seats(c) > 1 for c in design["classes"]) + mine + O.slots(design)
    ours = ["phase", "here", "heads", "tick", "busy", "alive", "walkers", "wings", "done", "wait", "end", "raid", "raided"] + extra
    ours += [f"taken {c['id']}" for c in design["classes"]]
    ours += [f"disk {i}" for i in range(1, len(design["disks"]) + 1)]
    ours += [f"spawn {b['id']} {s['foe']}" for b in design["bases"] for s in b["spawn"]]
    free = [u for u in POOL if u not in play_units(design) | set(extra_units)]
    assert not set(people) & set(ours), "사람 칸과 모두의 칸은 이름이 달라야 한다"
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


class Book:
    """트리거를 모으는 공책. 조건과 동작을 적는 짧은 이름을 여기에 두고 rules·pieces·options 가 함께 쓴다."""
    ME, SYS, CREW, HOLD = ME, SYS, CREW, HOLD
    PLAYING, OUT, DOWN, WAITING, WON, STAY = PLAYING, OUT, DOWN, WAITING, WON, STAY

    def __init__(self, design, stats, slot):
        self.g, self.stats, self.slot, self.out = design, stats, slot, []
        self.people = [f"Player {i}" for i in range(1, design["players"] + 1)]
        self.base, self.marks = common(design), dict.fromkeys(["busy", "alive", "walkers"])
        self.hunting, self.playing = self.our("phase", "Exactly", HUNT), self.my("state", "Exactly", PLAYING)
        self.shop = O.Shop(design, self.add, self.people, self.tell, self.my, self.put, self.at, self.has, [self.hunting, self.playing], self.secs)

    secs = staticmethod(lambda s: max(1, round(s * CPS)))
    clock = staticmethod(lambda s: round(s / TIMER))

    def add(self, owners, conditions, actions, keep=True):
        self.out.append(trig(owners, conditions, actions, keep))

    def my(self, key, how, n, who=ME):
        return f'Deaths("{who}", "{self.slot[key]}", {how}, {n})'

    def our(self, key, how, n):
        return self.my(key, how, n, SYS)

    def put(self, key, how, n, who=ME):
        return f'Set Deaths("{who}", "{self.slot[key]}", {how}, {n})'

    def ours(self, key, how, n):
        return self.put(key, how, n, SYS)

    def swell(self, heads):
        return swell(self.g, heads)

    def crowd(self, n, heads):
        return crowd_of(self.g, n, heads)

    def sizes(self):
        return sizes(self)

    def keep(self, unit, where):
        """맡아 두는 쪽(중립)의 유닛을 만든다. 게임이 중립으로는 못 만들게 하니 적으로 만들어 바로 넘긴다."""
        return [f'Create Unit("{SYS}", "{unit}", 1, "{where}")', f'Give Units to Player("{SYS}", "{HOLD}", "{unit}", All, "{where}")']

    def mark(self, key):
        """있는 사람이 바퀴마다 컴퓨터 칸에 다시 채우는 표시. 사람이 나가면 트리거가 멈춰 저절로 0 이 된다."""
        self.marks.setdefault(key)
        return self.ours(key, "Set To", STAY)

    def tell(self, words, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(words, **{**self.base, **kw}))}")'

    def say(self, key, **kw):
        return self.tell(self.g["text"][key], **kw)

    def at(self, where, how="At least", n=1, who=ME, unit="Men"):
        return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'

    def has(self, unit, how="At least", n=1, who=ME):
        return f'Command("{who}", "{unit}", {how}, {n})'

    def score(self, n):
        return f'Score("{ME}", Kills and razings, At least, {n})'

    def foe(self, key):
        return self.g["foes"][key]["unit"]

    def order(self, foe, where, to):
        return f'Order("{SYS}", "{self.foe(foe)}", "{where}", "{to}", attack)'


def sizes(b):
    """인원마다 (조건, 인원). 지금 게임에 남아 있는 사람을 센다. 적의 수가 안 달라지는 맵이면 하나."""
    scaled = swell(b.g, 1) != swell(b.g, b.g["players"]) or any(len(row) > 3 and (row[3] or 1) > 1 for q in b.g["bases"] for row in q["buildings"])
    n = b.g["players"]
    return [([b.our("heads", "Exactly", h)], h) for h in range(1, n + 1)] if scaled else [([], n)]


def triggers(design: dict, stats: dict, slot: dict, extra: str = "", taken=()) -> str:
    b = Book(design, stats, slot)
    text, ship, classes = design["text"], design["ship"], design["classes"]
    vision = [f'Run AI Script("+Vi{i - 1}")' for i in [*range(1, design["players"] + 1), SHIP]]
    choosing(b, vision)
    leaving(b)
    P.heal(b)
    labs(b)
    growing(b)
    # 선택 항목: 사고, 쓰고, 동료를 곁에 붙들어 둔다. 켜지 않았으면 아무것도 안 더한다.
    b.shop.sell()
    b.shop.spend()
    b.shop.follow()
    helping(b)
    P.disks(b)
    for n in range(1, len(design["disks"])):
        b.add(b.people, [b.hunting, b.our("done", "Exactly", n)], [b.say("disk", done=n, left=len(design["disks"]) - n)], keep=False)
    if any(stats[s["unit"]]["flyer"] for c in classes for s in bodies(c)) and "wings" in text:
        b.add(b.people, [b.hunting, b.our("wings", "Exactly", 1)], [b.say("wings")], keep=False)
    P.death(b, [([b.my("class", "Exactly", n), b.my("stage", "Exactly", a["n"])], a["spec"]["unit"], a["spec"].get("ride", {}).get("unit"))
                for n, c in enumerate(classes, 1) for a in nodes(c)])
    # 사람 칸을 컴퓨터가 읽거나 고치면 안 된다. 빈자리와 나간 사람 칸에 적는 것은 게임이 무시하고 옛 값이 남는다.
    b.add(b.people, [b.my("state", "Exactly", CHOOSING)], [b.mark("busy")])
    b.add(b.people, [b.playing], [b.mark("alive")])
    for n, c in enumerate(classes, 1):
        walks = [a["n"] for a in nodes(c) if not stats[a["spec"]["unit"]]["flyer"]]
        for k in [None] if len(walks) == len(nodes(c)) else walks:        # 걷다가 날게 되는 직업은 단계마다 본다
            b.add(b.people, [b.playing, b.my("class", "Exactly", n)] + ([b.my("stage", "Exactly", k)] if k else []), [b.mark("walkers")])
    telling(b)
    crew(b, vision)
    foes(b)
    extra = named(extra, slot, spare(design, slot, taken))
    return scmap.TRIGGER_SEP.join(b.out + ([extra.strip()] if extra.strip() else []) + scmap.hyper_triggers(SYS))


def choosing(b, vision):
    """들어오기와 직업 고르기. 실제로 들어온 사람의 트리거만 돈다. 고르는 동안은 적과도 싸우지 않는다."""
    ship, text, life = b.g["ship"], b.g["text"], P.lives(b.g)
    b.add(b.people, ["Always()"],
          vision + [f'Set Alliance Status("{p}", Ally)' for p in b.people + [CREW, SYS]]
          + [b.put("state", "Set To", CHOOSING), 'Center View("start")',
             f'Create Unit("{ME}", "{ship["chooser"]}", 1, "start")',
             f'Leader Board Points("{esc(fill(text["board"], **b.base))}", Kills and razings)',
             f'Set Mission Objectives("{esc(fill(text["goal_choose"], **b.base))}")', b.say("intro")], keep=False)
    many = any(seats(c) > 1 for c in b.g["classes"])
    for auto in (False, True):
        for n, c in enumerate(b.g["classes"], 1):
            when = b.our("wait", "At least", b.secs(ship["choose_seconds"])) if auto else b.at(f"pad {c['id']}")
            for s in range(1, seats(c) + 1):        # 자리마다 하나. 다 차면 비콘을 치운다
                b.add(b.people, [b.our("phase", "Exactly", 0), b.my("state", "Exactly", CHOOSING), b.our(f"taken {c['id']}", "Exactly", s - 1), when],
                      [b.ours(f"taken {c['id']}", "Set To", s), b.put("class", "Set To", n), b.put("stage", "Set To", 1), b.put("state", "Set To", PLAYING)]
                      + ([b.put("seat", "Set To", s)] if many else []) + ([b.put("lives", "Set To", life.get("count", 1) - 1)] if life else [])
                      + [f'Give Units to Player("{HOLD}", "{ME}", "{c["stages"][0]["unit"]}", 1, "show {c["id"]}")',
                         f'Remove Unit("{ME}", "{ship["chooser"]}")'] + P.ride(b, c["stages"][0])
                      + [f'Remove Unit At Location("{HOLD}", "{beacon(c)}", All, "pad {c["id"]}")'] * (s == seats(c))
                      + [b.say("picked", name=text["classes"][c["id"]]["name"], hint=text["classes"][c["id"]]["hint"])])


def leaving(b):
    """출발. 모두 배 앞으로 모으고 적과 싸우기 시작한다."""
    first = [q for q in b.g["bases"] if q.get("first")] or b.g["bases"][:2]
    b.add(b.people, [b.hunting, b.playing],
          [f'Set Alliance Status("{SYS}", Enemy)', f'Move Unit("{ME}", "Men", All, "Anywhere", "start")',
           'Center View("start")', f'Set Mission Objectives("{esc(goal_text(b.g))}")', b.say("first")]
          + [f'Minimap Ping("base {q["id"]}")' for q in first], keep=False)
    b.shop.start()
    b.shop.track([(n, a["n"], a["spec"]["unit"], b.stats[a["spec"]["unit"]]["flyer"]) for n, c in enumerate(b.g["classes"], 1) for a in nodes(c)])
    # 시즈 모드인 동안에도 어디 있는지 안다. 맨 처음 칸을 지우는 줄은 위에서 한 번만 돈다
    b.shop.track([(n, a["n"], forms(a["spec"]["unit"])[1], False) for n, c in enumerate(b.g["classes"], 1) for a in nodes(c) if len(forms(a["spec"]["unit"])) > 1], clear=False)


def labs(b):
    """강화하는 곳에 서 있는 동안만 강화 건물과 요구 건물을 받고, 화면이 그리로 간다(원본과 같다)."""
    b.add([SYS], [b.hunting], b.keep(MARK, "upgrade"), keep=False)
    for n, c in enumerate(b.g["classes"], 1):
        tools = tools_of(b.g, b.stats, c)
        if not tools:
            continue                                    # 올릴 것이 없는 직업
        for s in range(1, seats(c) + 1):
            mine, lab = [b.my("class", "Exactly", n)] + ([b.my("seat", "Exactly", s)] if seats(c) > 1 else []), f"lab {c['id']} {s}"
            b.add(b.people, [b.hunting, *mine, b.my("lab", "Exactly", 0), b.shop.here("upgrade")],
                  [b.put("lab", "Set To", 1)] + [f'Give Units to Player("{HOLD}", "{ME}", "{u}", All, "{lab}")' for u in tools] + [f'Center View("{lab}")'])
            b.add(b.people, [*mine, b.my("lab", "Exactly", 1), b.shop.away("upgrade")],
                  [b.put("lab", "Set To", 0)] + [f'Give Units to Player("{ME}", "{HOLD}", "{u}", All, "{lab}")' for u in tools])
    if b.g["growth"]["points"]:
        b.add(b.people, [b.hunting, b.shop.here("upgrade")], [b.say("upgrade")], keep=False)


def growing(b):
    """경험치(잡고 부순 점수)가 쌓이면 강화 점수 1, 정해진 점수마다 다음 몸으로 진화. 갈래가 있으면 비콘을 밟아 고른다."""
    grow = b.g["growth"]
    for i in range(1, grow["points"] + 1):
        b.add(b.people, [b.score(i * grow["point_every"])],
              [f'Set Resources("{ME}", Add, 1, ore)', b.say("point")], keep=False)
    for n, c in enumerate(b.g["classes"], 1):
        table = {a["n"]: a for a in nodes(c)}
        for a in table.values():
            ways = [table[m] for m in a["next"]]
            old = a["spec"]["unit"]
            due = [b.my("class", "Exactly", n), b.my("stage", "Exactly", a["n"]), b.playing, b.hunting] + ([b.score(grow["evolve"][a["level"]])] if ways else [])
            if len(ways) > 1:
                names = [shown(w["spec"]) for w in ways]
                b.add(b.people, due, [b.say("fork", **{f"way{k}": x for k, x in enumerate(names, 1)}, ways=", ".join(names)),
                                      *[f'Minimap Ping("fork {k}")' for k in range(1, len(ways) + 1)]], keep=False)
            for k, w in enumerate(ways, 1):
                new = w["spec"]["unit"]
                fork = [b.shop.here(f"fork {k}")] if len(ways) > 1 else []
                # 새 유닛이 정말 선 다음에 앞 유닛을 치운다. 자리가 막히면 다음 바퀴에 다시 만든다
                for body in forms(old):
                    b.add(b.people, due + [b.has(body)] + fork + [b.has(new, "Exactly", 0)], [f'Create Unit("{ME}", "{new}", 1, "evolve")'])
                b.add(b.people, due + [b.has(new)],
                      [f'Remove Unit("{ME}", "{body}")' for body in forms(old)] + P.ride(b, a["spec"], off=True) + P.ride(b, w["spec"])
                      + [b.put("stage", "Set To", w["n"]), 'Center View("evolve")', b.say("evolved", name=shown(w["spec"]))])


def helping(b):
    """못 때리거나 마법을 쓰는 단계는 수비 건물이 남아 있는 동안 경험치가 저절로 오른다."""
    for n, c in enumerate(b.g["classes"], 1):
        for a in nodes(c):
            xp = M.drip(c, a)
            if xp:
                posts, now = b.g["ship"]["posts"], [b.hunting, b.playing, b.my("class", "Exactly", n), b.my("stage", "Exactly", a["n"])]
                b.add(b.people, now + [b.our("tick", "Exactly", 0), b.has(posts["unit"], "At least", posts["least"], CREW)],
                      [f'Set Score("{ME}", Add, {max(1, round(xp))}, Kills)'])
                b.add(b.people, now, [b.say("helper", xp=max(1, round(xp)), post=posts["name"], least=posts["least"])], keep=False)


def telling(b):
    """그때그때 알려 주는 글과 승패."""
    text = b.g["text"]
    for q in b.g["bases"]:
        words = text["bases"][q["id"]]
        kw = {"name": words["name"], "hint": words["hint"], "nest": text["names"].get(q["nest"], ""),
              "foe": ", ".join(shown(b.g["foes"][s["foe"]]) for s in q["spawn"])}
        b.add(b.people, [b.hunting, b.playing, b.at(f"base {q['id']}")], [b.say("enter", **kw)], keep=False)
        b.add(b.people, [b.hunting, T.stands(b, q, "Exactly", 0)], [b.say("nest_down", **kw)], keep=False)
    if "raid" in b.g:
        b.add(b.people, [b.hunting, b.our("raided", "Exactly", 1)], [b.say("raid"), 'Minimap Ping("home")'])
    for phase, key, end in ((WON, "won", "Victory()"), (LOST, "lost", "Defeat()")):
        b.add(b.people, [b.our("phase", "Exactly", phase)], [b.say(key)], keep=False)
        b.add(b.people, [b.our("phase", "Exactly", phase), b.our("end", "At least", b.secs(READ))], [end], keep=False)


def crew(b, vision):
    """본거지와 수비대, 맡아 두는 쪽. flying 을 적은 맵이면 배가 날아와 떨어지는 장면도 여기서 만든다."""
    ship = b.g["ship"]
    fly = ship.get("flying")
    b.add([CREW], ["Always()"], vision + [f'Set Alliance Status("{p}", Ally)' for p in b.people + [SYS]]
          + ([f'Create Unit("{CREW}", "{fly}", 1, "arrive")', f'Order("{CREW}", "{fly}", "Anywhere", "wreck", move)'] if fly else []), keep=False)
    if fly:
        b.add([CREW], [b.our("phase", "At most", HUNT), b.at("wreck", unit=fly)], [f'Kill Unit("{CREW}", "{fly}")'], keep=False)
        # 못 오더라도 출발 전에는 반드시 세워 둔다
        for when in ([b.has(fly, "Exactly", 0), "Elapsed Time(At least, 4)"], [b.hunting]):
            b.add([CREW], when + [b.has(ship["unit"], "Exactly", 0)],
                  [f'Remove Unit("{CREW}", "{fly}")', f'Create Unit("{CREW}", "{ship["unit"]}", 1, "wreck")',
                   f'Set Invincibility("{CREW}", "{ship["unit"]}", "Anywhere", enable)'])
    b.add([CREW], ["Always()"], ['Run AI Script At Location("EnBk", "home")'], keep=False)
    b.add([CREW], [b.hunting], [f'Set Alliance Status("{SYS}", Enemy)'], keep=False)
    b.add([CREW], [b.hunting], [f'Remove Unit("{HOLD}", "{u}")' for u in sorted({beacon(c) for c in b.g["classes"]})]
          + [f'Remove Unit At Location("{HOLD}", "Men", All, "show {c["id"]}")' for c in b.g["classes"]], keep=False)


def foes(b):
    """적 컴퓨터. 사람 트리거가 모두 돈 다음에 돈다."""
    shooters = sorted({s["unit"] for s in [*b.g["foes"].values(), b.g["finale"]] if s.get("unit") in M.AMMO})
    if shooters:                                        # 적의 리버와 캐리어는 탄을 채워 줘야 쏜다
        b.add([SYS], [b.hunting, b.our("tick", "Exactly", 0)], [f'Modify Unit Hanger Count("{SYS}", "{u}", 5, 0, "Anywhere")' for u in shooters])
    b.add([SYS], ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in b.people + [CREW]]
          + ["Leaderboard Computer Players(disable)"], keep=False)
    b.add([SYS], [b.hunting], [f'Set Alliance Status("{p}", Enemy)' for p in b.people + [CREW]], keep=False)
    spot = len(b.out)
    # 지금 있는 사람을 센다. 죽어서 구경하는 사람도 들어가고, 나간 사람은 트리거가 안 돌아 빠진다
    b.add(b.people, ["Always()"], [b.ours("here", "Add", 1)])
    for h in range(1, b.g["players"] + 1):
        b.add([SYS], [b.our("here", "Exactly", h)], [b.ours("heads", "Set To", h)])
    b.add([SYS], ["Always()"], [b.ours("here", "Set To", 0)])
    b.add([SYS], [b.our("tick", "At least", CPS)], [b.ours("tick", "Set To", 0)])
    b.add([SYS], [b.our("phase", "Exactly", 0)], [b.ours("wait", "Add", 1)])
    P.finale(b)
    b.add([SYS], [b.hunting, b.our("alive", "Exactly", 0)], [b.ours("phase", "Set To", LOST)])
    b.add([SYS], [b.our("walkers", "At least", 1)], [b.ours("wings", "Set To", 0)])
    b.add([SYS], [b.hunting, b.our("walkers", "Exactly", 0)], [b.ours("wings", "Set To", 1)])
    b.add([SYS], [b.our("phase", "At least", WON)], [b.ours("end", "Add", 1)])
    spawns = [(q, s, f"spawn {q['id']} {s['foe']}", b.foe(s["foe"])) for q in b.g["bases"] for s in q["spawn"]]
    # 배가 떨어지는 장면을 볼 만큼은 기다렸다가 출발한다
    ready = [b.our("phase", "Exactly", 0), f"Elapsed Time(At least, {b.clock(8 if 'flying' in b.g['ship'] else 3)})", b.our("busy", "Exactly", 0), b.our("alive", "At least", 1)]
    for when, h in sizes(b):
        big = [(q, row, k) for q in b.g["bases"] for k, row in enumerate(q["buildings"], 1) if len(row) > 3 and (row[3] or 1) > h]
        b.add([SYS], ready + when,
              [f'Create Unit("{SYS}", "{unit}", {crowd_of(b.g, s["cap"], h)}, "spawn {q["id"]}")' for q, s, _, unit in spawns] + P.begin(b, h) + T.hands(b, h)
              + [f'Remove Unit At Location("{SYS}", "Any unit", All, "more {q["id"]} {k}")' for q, _, k in big], keep=False)
    b.add([SYS], ready, [b.ours("phase", "Set To", HUNT)], keep=False)
    # 적이 나오는 건물이 서 있는 동안만 나온다. ai 를 끄면 정해진 수까지 다시 채운다.
    T.wake(b)
    for q, s, key, unit in spawns:
        if T.on(b.g):                 # 원본: 하나씩 나와 맵을 돌아다닌다. 지키는 수는 AI 가 채운다
            T.strays(b, q, s, key, unit)
            continue
        # 같은 적이 나오는 기지가 여럿이면 함께 세어, 멀리 끌려 나간 적 때문에 끝없이 불어나지 않게 한다
        for when, h in sizes(b):
            total = sum(crowd_of(b.g, o["cap"], h) for r in b.g["bases"] for o in r["spawn"] if o["foe"] == s["foe"])
            short = [b.hunting, *when, b.at(f"base {q['id']}", unit=q["nest"], who=SYS),
                     b.at(f"base {q['id']}", "At most", crowd_of(b.g, s["cap"], h) - 1, SYS, unit), b.has(unit, "At most", total + 6, SYS)]
            b.add([SYS], short + [b.our(key, "At least", b.secs(s["every"] / swell(b.g, h)))],
                  [f'Create Unit("{SYS}", "{unit}", 1, "spawn {q["id"]}")', b.ours(key, "Set To", 0)])
            b.add([SYS], short, [b.ours(key, "Add", 1)])
    P.raids(b)
    P.roaming(b)
    # 표시를 하나씩 줄인다. 어떤 표시를 쓰는지는 조각을 다 만든 뒤에야 안다
    b.add([SYS], ["Always()"], [b.ours("tick", "Add", 1), b.ours("raided", "Set To", 0)] + [b.ours(k, "Subtract", 1) for k in b.marks])
    b.out.insert(spot, b.out.pop())


def briefing(design: dict) -> str:
    base, text = common(design), design["text"]
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{bodies(design["classes"][0])[-1]["unit"]}", 0);\n']
    for line in text["briefing"]:
        line = fill(line, **base)
        ms = 2500 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = esc(re.sub("[\\x01-\\x07]", "", goal_text(design)))      # 브리핑 화면은 색이 달라 빼고 적는다
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])
