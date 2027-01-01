"""차례를 돌리고 판을 넘기는 트리거. 수치·부대·글·자리는 모두 편 설계(plan.norm)에서 받는다.

한 바퀴에서 사람(P1~P7)의 트리거가 먼저, 진행을 맡은 컴퓨터(P8)의 트리거가 나중에 돈다. 단계(st)는 P8 만 바꾸므로
'한 바퀴짜리' 단계에서는 사람 쪽 트리거가 꼭 한 번씩만 돈다. 하이퍼 트리거와 Wait 는 쓰지 않는다. 한 바퀴는 31프레임이다.

차례는 줄이다. 사람마다 몇 번째에 섰는지(pos)를 갖고, 바퀴마다 자기 칸(slot)에 표시를 남긴다. 앞 칸의 표시가 끊기면 한 칸
당겨 선다. 그래서 처음부터 없는 사람, 도중에 나간 사람, 혼자 남은 경우를 따로 다루지 않아도 줄이 저절로 메워진다.

규칙은 조각마다 따로 있다: 줄(queue), 결과(outcome), 판 돌리기(deal), 싸움(battle), 적(waves), 목표(goals), 끝맺음(ending).
"""
from __future__ import annotations

import re

import facts
import layout
import plan
from layout import ARENA, BEACON, FOE, GOAL, HUNT, LOBBY, MINE, loc, pad, scmap

ME, HOST, NOBODY = "Current Player", "Player 8", "Player 12"
CYCLE = 31 / 23.8            # 트리거가 한 바퀴 도는 초 (가장 빠름)
MARCH = 2                    # 적에게 공격 명령을 다시 내리는 간격 (바퀴)
BEAT = 3                     # 이만큼의 바퀴 동안 표시가 없으면 빈 칸으로 본다
SHUFFLES = 6                 # 차례를 섞는 바퀴 수
OUT = 99                     # 목숨을 다 쓴 사람의 pos. 줄에 다시 서지 않는다
SOUND_MS = 1500              # 다음 액션을 미루지 않는다. 자막을 맞출 일이 없어 어림으로 둔다

# 맵 전체의 단계. (한) 은 한 바퀴만 머문다.
STATES = ("LINE_UP", "SEAT", "SHUFFLE", "REST", "DEAL", "PREP", "FIGHT", "WON", "LOST", "GONE", "COUNT", "TALLY", "WIN", "LOSE")
LINE_UP, SEAT, SHUFFLE, REST, DEAL, PREP, FIGHT, WON, LOST, GONE, COUNT, TALLY, WIN, LOSE = range(14)    # SEAT DEAL WON LOST GONE COUNT TALLY (한)
WIPED, TIMEOUT, KEEP = 1, 2, 3                     # 못 깬 까닭

# 값을 적어 두는 죽음 수. 맵에 나올 수 없는 건물만 쓴다. 부술 목표로는 이 건물을 못 쓴다(quality 가 거절한다).
MINE_VARS = {"pos": "Zerg Hatchery", "told": "Zerg Lair", "lives": "Zerg Hive", "won": "Zerg Spire"}
HOST_VARS = dict(zip(
    ("st", "stage", "left", "who", "fell", "why", "go", "open", "march", *(f"slot{k}" for k in range(1, 8)),
     "wave", "tick", "come", "done", "timed", "field", "run", "tried", "streak", "bonus", "top", "slot8"),
    ("Terran Comsat Station", "Terran Nuclear Silo", "Terran Control Tower", "Terran Covert Ops", "Terran Physics Lab", "Terran Machine Shop",
     "Terran Refinery", "Terran Academy", "Terran Armory", "Terran Engineering Bay", "Zerg Extractor", "Zerg Creep Colony", "Zerg Nydus Canal",
     "Zerg Queen's Nest", "Zerg Evolution Chamber", "Zerg Ultralisk Cavern", "Zerg Defiler Mound", "Zerg Greater Spire", "Zerg Hydralisk Den",
     "Zerg Spawning Pool", "Protoss Assimilator", "Protoss Observatory", "Protoss Robotics Support Bay", "Protoss Citadel of Adun",
     "Protoss Fleet Beacon", "Protoss Arbiter Tribunal", "Protoss Cybernetics Core", "Protoss Forge")))
assert len(set(HOST_VARS)) == 28 == len(set(HOST_VARS.values())) and f"slot{layout.MOST_PEOPLE + 1}" in HOST_VARS
# 설계가 위 건물을 판에 세우면 그 칸 대신 쓸 건물. 부서진 수가 변수에 섞이지 않게 한다
SPARE = ("Terran Science Facility", "Terran Barracks", "Terran Factory", "Terran Starport", "Terran Command Center", "Protoss Gateway", "Protoss Stargate",
         "Protoss Nexus", "Protoss Robotics Facility", "Protoss Templar Archives", "Protoss Shield Battery", "Infested Command Center", "Warp Gate",
         "Psi Disrupter", "Power Generator", "Ion Cannon", "Norad II (Crashed)", "Protoss Temple", "Xel'Naga Temple", "Zerg Cerebrate", "Zerg Overmind",
         "Zerg Cerebrate Daggoth", "Zerg Overmind (With Shell)", "Mature Crysalis", "Overmind Cocoon", "Khaydarin Crystal Formation",
         "Terran Bunker", "Terran Missile Turret", "Terran Supply Depot", "Protoss Photon Cannon", "Zerg Spore Colony", "Zerg Sunken Colony")
assert not set(SPARE) & set([*HOST_VARS.values(), *MINE_VARS.values()]) and len(set(SPARE)) == 32
SWITCHES = ("Switch1", "Switch2", "Switch3")


# --- 트리거 글 ---

def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def slot(name: str, who: str | None = None) -> tuple[str, str]:
    return (who or ME, MINE_VARS[name]) if name in MINE_VARS else (HOST, HOST_VARS[name])


def moved(d: dict) -> dict[str, str]:
    """설계가 판에 쓰는 건물과 겹친 변수 칸 → 대신 쓸 칸. 겹치지 않으면 비어 있다. 옮길 칸이 모자라면 ValueError."""
    used = {u for s in plan.norm(d)["stages"] for u in plan.foes(s)}
    clash = [u for u in [*MINE_VARS.values(), *HOST_VARS.values()] if u in used]
    free = [u for u in SPARE if u not in used]
    if len(clash) > len(free):
        raise ValueError(f"판에 나오는 건물이 너무 여러 가지라 변수로 쓸 칸이 {len(clash) - len(free)}개 모자랍니다")
    return dict(zip(clash, free))


def var(name: str, n: int, how: str = "Exactly", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Deaths("{owner}", "{unit}", {how}, {n})'


def put(name: str, n: int, how: str = "Set To", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Set Deaths("{owner}", "{unit}", {how}, {n})'


def clock(n: int) -> str:
    return f"Set Countdown Timer(Set To, {n})"


def turns_of(seconds: float) -> int:
    """시계 숫자를 바퀴 수로."""
    return max(1, round(seconds * scmap.GAME_TIME_UNIT / CYCLE))


TIME_UP = "Countdown Timer(At most, 0)"
LIVE = [var("st", PREP, "At least"), var("st", FIGHT, "At most")]


class Script:
    def __init__(self, design: dict, units: dict):
        self.d = plan.norm(design)
        self.units, self.theme, self.sec, self.rules = units["fighters"], self.d["theme"], self.d["seconds"], self.d["rules"]
        self.people, self.back = self.d["people"], self.d["people"] + 1      # back: 방금 끝낸 사람이 서는 맨 뒤
        self.men = [f"Player {p}" for p in range(1, self.people + 1)]
        self.marker, self.stages, self.moved = self.d["marker"], self.d["stages"], moved(self.d)
        self.fill = {"total": len(self.stages), "chances": self.rules["chances"] or 0, "lives": self.rules["lives"] or 0, "people": self.people,
                     "line": self.sec.get("line", 0), "ready": self.sec["ready"], "fight": self.sec["fight"] or 0}
        self.out: list[str] = []

    # --- 짧은 이름 ---

    def add(self, owners, when, do, keep=True) -> None:
        owners = [owners] if isinstance(owners, str) else owners
        do = do + (["Preserve Trigger()"] if keep else [])
        if len(when) > 16 or len(do) > 64:
            raise ValueError("트리거 하나에 조건 16개, 액션 64개까지만 들어갑니다")
        self.out.append("Trigger(" + ",".join(f'"{o}"' for o in owners) + "){\nConditions:\n"
                        + "".join(f"\t{c};\n" for c in when) + "\nActions:\n"
                        + "".join(f"\t{a};\n" for a in do) + "}")

    def say(self, key: str, **kw) -> str:
        return f'Display Text Message(Always Display, "{esc(self.theme["messages"][key].format(**self.fill | kw))}")'

    def play(self, key: str) -> list[str]:
        path = self.d["sounds"].get(key)
        return [f'Play WAV("{esc(path)}", {SOUND_MS})'] if path else []

    def army_text(self, army: dict) -> str:
        return ", ".join(f"{self.theme['names'][u]} {n}" for u, n in army.items())

    def killers(self, army) -> list[str]:
        """상대를 잡을 수 있는 유닛. 이것이 다 없어지면 진 것이다."""
        fact = lambda u: self.units.get(u, {})                               # 건물은 units.json 에 없다
        return list(dict.fromkeys(x for u in army if not fact(u).get("support") for x in [u] + fact(u).get("becomes", [])))

    def shift(self, text: str) -> str:
        """트리거 글의 변수 칸을 moved 대로 옮기고, 유닛을 저장본이 부르는 이름으로 적는다."""
        if self.moved:
            text = re.sub(r'(Deaths\("[^"]+", ")([^"]+)(")', lambda m: m[1] + self.moved.get(m[2], m[2]) + m[3], text)
        return facts.say(text)

    def none_left(self, who: str, kinds, ring: str | None = None) -> list[str]:
        """At most 는 합체 중인 유닛까지 센다. Exactly 는 다 만들어진 것만 세어 아콘이 되는 동안 전멸로 본다.

        사람 쪽은 ring(경기장) 안만 센다. 판이 끝날 때 치우는 범위와 같아야 다른 데 남은 유닛 때문에 판이 안 끝나는 일이 없다.
        """
        return [f'Bring("{who}", "{u}", "{ring}", At most, 0)' if ring else f'Command("{who}", "{u}", At most, 0)' for u in kinds]

    def fallen(self, s: dict) -> list[str]:
        """이 유닛들이 다 없어지면 그 판은 못 깬 것이다. 닿기와 버티기에서는 싸우지 못하는 유닛도 센다.

        빼앗거나 낳은 유닛이 남는 판(다크 아콘, 퀸)은 무엇이든 하나라도 살아 있으면 계속한다.
        """
        if any(self.units[u].get("leaves") for u in s["mine"]):
            return ["Men"]
        kinds = self.killers(s["mine"])
        return kinds if kinds and s["goal"]["kind"] in ("kill", "target") else list(dict.fromkeys(self.killers(s["mine"]) + list(s["mine"])))

    def create(self, who: str, army: dict, place: str) -> list[str]:
        out = []
        for unit, n in army.items():
            out.append(f'Create Unit("{who}", "{unit}", {n}, "{place}")')
            energy = self.units.get(unit, {}).get("energy")
            if energy:
                out.append(f'Modify Unit Energy("{who}", "{unit}", {energy}, 0, "{place}")')   # 0 은 모두
        return out

    def flyers(self, a: int) -> list[str]:
        """a 번 경기장에서 사람이 받는 유닛 가운데 밖으로 나갈 수 있는 것."""
        return sorted({u for s in self.stages if s["arena"] == a for u in s["mine"] if self.units[u].get("flyer")})

    def words(self, i: int) -> dict:
        s = self.stages[i - 1]
        return {"n": i, "title": s["title"], "mine": self.army_text(s["mine"]), "foe": self.army_text(plan.foes(s)), "tip": s["tip"],
                "fight": s["fight"] or 0}

    # --- 사람 쪽 ---

    def humans(self) -> None:
        add, men, home = self.add, self.men, LOBBY if self.rules["order"] == "beacon" else loc(ARENA, 1)
        for man in men:
            friends = [f'Set Alliance Status("{q}", Ally)' for q in men if q != man]
            add(man, ["Always()"], friends + [f'Set Alliance Status("{HOST}", Enemy)', f'Set Score("{ME}", Set To, 0, Custom)',
                f'Set Mission Objectives("{esc(self.theme["objectives"].format(**self.fill))}")', f'Center View("{home}")',
                self.say("welcome")] + ([put("lives", self.rules["lives"])] if self.rules["lives"] else []), keep=False)
        add(men, ["Always()"], [f'Set Invincibility("{ME}", "{self.marker}", "Anywhere", enable)'])
        self.queue()
        self.outcome()
        self.deal()
        self.battle()
        self.ending()

    def queue(self) -> None:
        """줄 서기. 빈 칸이 생기면 한 칸씩 당겨 선다."""
        add, men, back, settled = self.add, self.men, self.back, []
        join = [put("pos", back)]
        if self.rules["order"] == "beacon":
            add(men, [var("st", LINE_UP), var("pos", 0), f'Bring("{ME}", "{self.marker}", "{BEACON}", At least, 1)'], join)
        add(men, [var("st", SEAT), var("pos", 0)], join)                    # 안 올라간 사람은 남은 자리에
        if self.rules["order"] == "random":                                 # 바퀴마다 저마다 8분의 1로 줄을 선다. 먼저 뽑힌 사람이 앞이다
            settled = [var("st", REST, "At least")]
            add(men, [var("st", SHUFFLE), var("pos", 0)], [f'Set Switch("{w}", randomize)' for w in SWITCHES])
            add(men, [var("st", SHUFFLE), var("pos", 0)] + [f'Switch("{w}", set)' for w in SWITCHES], join)
        for k in range(1, back + 1):
            add(men, [var("pos", k)], [put(f"slot{k}", BEAT)])
        for k in range(back, 1, -1):                                        # 뒤에서부터 보아 한 바퀴에 끝까지 당겨 선다
            free = [var("pos", k), var(f"slot{k - 1}", 0)]
            if k == 2:                                                      # 싸우는 중에는 맨 앞자리를 안 채운다
                free.append(var("st", REST, "At most"))
            add(men, free, [put("pos", k - 1), put(f"slot{k - 1}", BEAT), put(f"slot{k}", 0)])
        for k in range(1, self.people + 1):
            here = var("pos", k)
            add(men, settled + [here, var("told", 0)], [self.say("place", place=k), put("told", 1)])
            add(men, [here, f'Bring("{ME}", "{self.marker}", "{pad(k)}", Exactly, 0)'],
                [f'Remove Unit("{ME}", "{self.marker}")', f'Create Unit("{ME}", "{self.marker}", 1, "{pad(k)}")'])

    def outcome(self) -> None:
        """한 판의 결과. 구경하던 사람에게 먼저 알리고, 넘길 차례면 하던 사람이 줄 맨 뒤로 간다."""
        add, men, rules = self.add, self.men, self.rules
        watching, playing = var("pos", 2, "At least"), var("pos", 1)
        for p, man in enumerate(men, 1):
            others = [m for m in men if m != man]
            if others:
                color = self.theme["colors"][p - 1]
                add(others, [var("st", WON), var("who", p), watching], [self.say("win_other", color=color)])
                add(others, [var("st", LOST), var("who", p), watching], [self.say("lose_other", color=color)])
        add(men, [var("st", GONE)], [self.say("gone")])
        add(men, [var("st", WON), playing], [self.say("win"), f'Set Score("{ME}", Add, 1, Custom)'])
        limited = any(s["fight"] and s["goal"]["kind"] != "survive" for s in self.stages)
        whys = [(WIPED, "wiped")] + ([(TIMEOUT, "timeout")] if limited else []) + ([(KEEP, "keep_lost")] if any(s["keep"] for s in self.stages) else [])
        for why, key in whys:
            add(men, [var("st", LOST), playing, var("why", why)], [self.say(key)])
        if rules["chances"]:
            most = rules["chances"] + (len(self.stages) // rules["bonus"] if rules["bonus"] else 0)
            for n in range(2, most + 1):
                add(men, [var("st", LOST), var("left", n)], [self.say("last" if n == 2 else "left", left=n - 1)])
        if rules["bonus"]:
            add(men, [var("bonus", 1)], [self.say("bonus")])
        for st, key in ((WON, "win"), (LOST, "lose")):
            if self.play(key):
                add(men, [var("st", st)], self.play(key))
        if rules["lives"]:                                                  # 목숨을 다 쓰면 줄에서 빠져 구경한다
            for n in range(2, rules["lives"] + 1):
                add(men, [var("st", LOST), playing, var("lives", n)], [self.say("last" if n == 2 else "left", left=n - 1)])
            add(men, [var("st", LOST), playing], [put("lives", 1, "Subtract")])
            add(men, [var("st", LOST), playing, var("lives", 0)], [self.say("out"), put("pos", OUT), put("slot1", 0), f'Remove Unit("{ME}", "{self.marker}")'])
        for st, spent, most in ((WON, "run", rules["wins"]), (LOST, "tried", rules["tries"])):
            if not most:                                                    # 0 이면 넘기지 않고 계속한다
                continue
            enough = [var("st", st), playing] + ([var(spent, most - 1, "At least")] if most > 1 else [])
            more = [var("stage", len(self.stages) - 1, "At most")] if st == WON or rules["on_fail"] == "skip" else []
            more += [var("left", 2, "At least")] if st == LOST and rules["chances"] else []
            add(men, enough + more + [var("slot2", 1, "At least")], [self.say("hand_over")])      # 혼자거나 여기서 끝나면 넘길 사람이 없다
            add(men, enough, [put("pos", self.back), put(f"slot{self.back}", BEAT), put("slot1", 0)])

    def deal(self) -> None:
        """새 판. 앞사람은 부대를 받고, 모두가 무슨 판인지 안다."""
        add, men, on = self.add, self.men, var("st", DEAL)
        playing, watching = var("pos", 1), var("pos", 2, "At least")
        for p, man in enumerate(men, 1):
            add(man, [on, playing], [put("who", p)])
        for i, s in enumerate(self.stages, 1):
            here, words = [on, var("stage", i)], self.words(i)
            add(men, here + [watching], [self.say("stage", **words), f'Center View("{loc(ARENA, s["arena"])}")'])
            add(men, here + [playing], [self.say("turn", **words)] + self.create(ME, s["mine"], loc(MINE, s["arena"]))
                + [f'Center View("{loc(MINE, s["arena"])}")'])
        add(men, [on, var("pos", 2)], [self.say("next")])
        for a, eyes in layout.late_eyes(self.d).items():                    # 뒤의 경기장은 처음 쓸 때 밝힌다
            add(men, [var("field", a)], [f'Create Unit("{ME}", "Map Revealer", 1, "{name}")' for name in eyes], keep=False)
        if self.play("stage"):
            add(men, [on], self.play("stage"))

    def battle(self) -> None:
        add, men, playing = self.add, self.men, var("pos", 1)
        live = LIVE + [playing]
        add(men, [var("go", 1), playing], [self.say("go")])
        if any(w["after"] for s in self.stages for w in s["waves"]):
            add(men, [var("come", 1)], [self.say("wave")])
        for a in range(1, len(self.d["arenas"]) + 1):
            ring = loc(ARENA, a)
            add(men, live + [f'Bring("{ME}", "Men", "{ring}", At least, 1)'], [f'Move Location("{ME}", "Men", "{ring}", "{HUNT}")'])
            for owners, who, when, army in ((men, ME, live, lambda s: s["mine"]), (HOST, HOST, LIVE, plan.foes)):
                for u, n in sorted((u, k["hangar"]) for u, k in self.units.items()
                                   if k.get("hangar") and any(u in army(s) for s in self.stages if s["arena"] == a)):
                    add(owners, when, [f'Modify Unit Hanger Count("{who}", "{u}", {n}, 0, "{ring}")'])
            if self.flyers(a):
                add(men, [var("field", a)], [f'Kill Unit At Location("{ME}", "{u}", All, "{at}")'
                                             for at in layout.fence(self.d, a) for u in self.flyers(a)])
        for i, s in enumerate(self.stages, 1):
            here, goal = live + [var("stage", i)], s["goal"]
            if goal["kind"] == "reach":
                kind = goal.get("unit", "Men")
                add(men, here + [f'Bring("{ME}", "{kind}", "{loc(GOAL, s["arena"])}", At least, {goal.get("need", 1)})'], [put("done", 1)])
            # 탄 유닛은 경기장 안에서 안 세어진다. 태우는 유닛이 있는 판은 맵 전체를 센다
            ring = None if any(self.units[u].get("carries") for u in s["mine"]) and not any(self.units[u].get("leaves") for u in s["mine"]) else loc(ARENA, s["arena"])
            add(men, here + self.none_left(ME, self.fallen(s), ring), [put("fell", WIPED)])
            if s["keep"]:
                add(men, here + self.none_left(ME, [s["keep"]], ring), [put("fell", KEEP)])
        for st in (WON, LOST, GONE):                                        # 받은 부대는 어디에 있든 거둔다. 경기장 안은 P8 이 한 번 더 치운다
            add(men, [var("st", st)], [f'Remove Unit("{ME}", "{u}")' for u in self.handed()])

    def handed(self) -> list[str]:
        """사람이 갖게 되는 유닛 종류: 받은 것, 그것이 변한 것, 마인을 쓰는 맵이면 마인."""
        kinds = {x for s in self.stages for u in s["mine"] for x in [u, *self.units.get(u, {}).get("becomes", [])]}
        return sorted(kinds) + (["Vulture Spider Mine"] if any(3 in self.units.get(u, {}).get("tech", []) for u in kinds) else [])

    def ending(self) -> None:
        """끝맺음. 배운 맵처럼 글과 승패를 한 트리거에서 바로 준다. 시계나 다른 표시를 기다리지 않는다.

        함께 이길 사람은 모두 같은 바퀴에 Victory 를 받는다. 한 명이라도 이기면 남은 사람은 진다.
        """
        add, men, most = self.add, self.men, self.rules["win"] == "most"
        if most:                                                            # 가장 많이 깬 수를 찾고, 그만큼 깬 사람을 표시한다
            for n in range(1, len(self.stages) + 1):
                enough = f'Score("{ME}", Custom, At least, {n})'
                add(men, [var("st", COUNT), enough, var("top", n - 1, "At most")], [put("top", n)])
                add(men, [var("st", TALLY), enough, var("top", n)], [put("won", 1)])
        lost = lambda when, text="defeat": add(men, when, [self.say(text)] + self.play("defeat") + ["Defeat()"], keep=False)
        add(men, [var("st", WIN)] + ([var("won", 1)] if most else []), [self.say("victory")] + self.play("victory") + ["Victory()"], keep=False)
        if most:                                                            # 아무도 못 깼으면 더 깬 사람도 없다
            lost([var("st", WIN), var("won", 0), var("top", 1, "At least")])
            lost([var("st", WIN), var("won", 0), var("top", 0)], "nobody")
        lost([var("st", LOSE)])

    # --- 진행(P8) 쪽 ---

    def host(self) -> None:
        sec, rules, order = self.sec, self.rules, self.rules["order"]
        at = lambda *a: self.add(HOST, *a)
        go = lambda n: put("st", n)
        self.add(HOST, ["Always()"], [f'Set Alliance Status("{p}", Enemy)' for p in self.men]
                 + [put("stage", 1), put("field", self.stages[0]["arena"]), put("left", rules["chances"] or 0), "Leaderboard Computer Players(disable)",
                    f'Leader Board Points("{esc(self.theme["board"].format(**self.fill))}", Custom)'], keep=False)
        at(["Always()"], [put(v, 0) for v in ("go", "come", "bonus")] + [f'Remove Unit("{NOBODY}", "Men")'])
        for k in range(1, self.people + 1):                                 # 빈 칸에 남은 표시(나간 사람)
            at([var(f"slot{k}", 0)], [f'Remove Unit At Location("{p}", "{self.marker}", All, "{pad(k)}")' for p in self.men])
        self.settle(at, go)

        # 줄 서기를 닫는다
        rest = [go(REST), clock(sec["rest"])]
        if order == "beacon":
            beacon = self.d["lobby"].get("beacon_unit", "Terran Beacon")
            at([var("st", SEAT)], rest + [f'Remove Unit("{NOBODY}", "{beacon}")'])
            opened = [var("st", LINE_UP), var("open", 1)]
            at(opened + [TIME_UP], [go(SEAT)])
            at(opened + [f'Bring("{p}", "{self.marker}", "{LOBBY}", Exactly, 0)' for p in self.men], [go(SEAT)])
            at([var("st", LINE_UP), var("open", 0)], [put("open", 1), clock(sec["line"])])
        elif order == "seat":
            at([var("st", SEAT)], rest)
            at([var("st", LINE_UP)], [go(SEAT)])
        else:
            at([var("st", SEAT)], rest)                                     # 그때까지 안 뽑힌 사람은 번호 차례로 뒤에 선다
            at([var("st", SHUFFLE)], [put("tick", 1, "Add")])
            at([var("st", SHUFFLE), var("tick", SHUFFLES, "At least")], [go(SEAT), put("tick", 0)])
            at([var("st", LINE_UP)], [go(SHUFFLE), put("tick", 0)])
        self.power(at)
        self.goals(at, go)
        self.waves(at, go)
        at([var("st", REST), TIME_UP, var("slot1", 1, "At least")], [go(DEAL)])
        if rules["lives"]:                                                  # 줄에 아무도 없다. 모두 목숨을 썼다
            at([var("st", REST)] + [var(f"slot{k}", 0) for k in range(1, self.back + 1)], [go(LOSE)])
        at(["Always()"], [put(f"slot{k}", 1, "Subtract") for k in range(1, self.back + 1)])     # 늘 맨 끝

    def settle(self, at, go) -> None:
        """한 바퀴짜리 단계를 끝낸다. 사람들은 이 바퀴에 이미 보았다. 넘겼으면 slot1 이 비어 있다."""
        rules, total, sec = self.rules, len(self.stages), self.sec
        rest, end = [go(REST), clock(sec["rest"])], [go(COUNT)] if rules["win"] == "most" else [go(WIN)]
        clear = [f'Remove Unit("{HOST}", "Men")', f'Remove Unit("{HOST}", "Buildings")'] + [
            f'Remove Unit At Location("{p}", "Men", All, "{loc(ARENA, a)}")' for p in self.men for a in range(1, len(self.d["arenas"]) + 1)]
        if rules["win"] == "most":
            at([var("st", TALLY)], [go(WIN)])
            at([var("st", COUNT)], [go(TALLY)])
        at([var("st", GONE)], clear + rest + [put("run", 0), put("tried", 0)])      # 나간 사람의 판은 기회를 안 깎고 다음 사람이 한다
        for st, up, zero in ((WON, "run", "tried"), (LOST, "tried", "run")):
            at([var("st", st)], clear + [put(up, 1, "Add"), put(zero, 0)])
            at([var("st", st), var("slot1", 0)], [put("run", 0), put("tried", 0)])
        if rules["bonus"]:
            at([var("st", LOST)], [put("streak", 0)])
            at([var("st", WON)], [put("streak", 1, "Add")])
            at([var("st", WON), var("streak", rules["bonus"], "At least")], [put("streak", 0), put("left", 1, "Add"), put("bonus", 1)])
        if rules["chances"]:
            at([var("st", LOST)], [put("left", 1, "Subtract")])
            at([var("st", LOST), var("left", 0)], [go(LOSE)])
        moves = [WON] + ([LOST] if rules["on_fail"] == "skip" else [])
        for st in moves:
            at([var("st", st), var("stage", total)], end)
            at([var("st", st)], [put("stage", 1, "Add")] + rest)
        if LOST not in moves:
            at([var("st", LOST)], rest)

    def power(self, at) -> None:
        """파일런 힘이 있어야 서는 건물. 힘은 파일런이 나온 다음 바퀴부터 있으므로 준비 시간에 세운다."""
        for i, s in enumerate(self.stages, 1):
            late = [w for w in s["waves"] if not w["after"]]
            for u in dict.fromkeys(u for w in late for u in w["units"] if facts.needs_power(u)):
                at([var("st", PREP), var("stage", i)] + self.none_left(HOST, [u]),
                   [a for w in late if u in w["units"] for spot in w["at"] for a in self.create(HOST, {u: w["units"][u]}, layout.foe_at(self.d, s["arena"], spot))])

    def goals(self, at, go) -> None:
        """판의 목표. 깬 것을 먼저 보므로, 양쪽이 같은 바퀴에 전멸하면 깬 것이다."""
        for i, s in enumerate(self.stages, 1):
            slow = any(facts.needs_power(u) for w in s["waves"] for u in w["units"])      # 준비 시간에 서는 건물이 있으면 싸움이 시작된 뒤에 본다
            here, goal, count = ([var("st", FIGHT)] if slow else LIVE) + [var("stage", i)], s["goal"], len(s["waves"])
            if goal["kind"] == "kill":
                at(here + [var("wave", count)] + self.none_left(HOST, self.killers(plan.foes(s))), [go(WON)])
            elif goal["kind"] == "target":
                last = max(k for k, w in enumerate(s["waves"], 1) if goal["unit"] in w["units"])
                at(here + [var("wave", last, "At least")] + self.none_left(HOST, [goal["unit"]]), [go(WON)])
        if any(s["goal"]["kind"] == "reach" for s in self.stages):
            at(LIVE + [var("done", 1)], [go(WON)])
        at(LIVE + [var("slot1", 0)], [go(GONE)])
        for why in (WIPED, KEEP):
            at(LIVE + [var("fell", why)], [go(LOST), put("why", why)])
        at([var("st", FIGHT), var("timed", 2), TIME_UP], [go(WON)])         # 버티기
        at([var("st", FIGHT), var("timed", 1), TIME_UP], [go(LOST), put("why", TIMEOUT)])

    def waves(self, at, go) -> None:
        """적이 나오는 법. 처음 무리는 부대와 함께 나오고, 뒤의 무리는 때가 되면 차례로 나온다."""
        fighting = [var("st", FIGHT)]
        at(fighting, [put("march", 1, "Add"), put("tick", 1, "Add")])
        marching = fighting + [var("march", MARCH, "At least")]
        for i, s in enumerate(self.stages, 1):
            stand = {u for w in s["waves"] if w["how"] == "hold" for u in w["units"]}
            chase = sorted({u for w in s["waves"] if w["how"] == "attack" for u in w["units"]} - stand)
            kinds = chase if stand else ["Men"]
            if kinds:
                at(marching + [var("stage", i)], [f'Order("{HOST}", "{u}", "Anywhere", "{HUNT}", attack)' for u in kinds])
        at(marching, [put("march", 0)])
        for i, s in enumerate(self.stages, 1):
            here = var("stage", i)
            timed = 2 if s["goal"]["kind"] == "survive" else 1 if s["fight"] else 0
            at([var("st", PREP), TIME_UP, here], [go(FIGHT), put("march", MARCH), put("tick", 0), put("go", 1), put("timed", timed)]
               + ([clock(s["fight"])] if s["fight"] else []))
            first = next((k for k, w in enumerate(s["waves"]) if w["after"]), len(s["waves"]))
            make = lambda w: [a for spot in w["at"] for a in self.create(HOST, w["units"], layout.foe_at(self.d, s["arena"], spot))]
            start = [w | {"units": {u: n for u, n in w["units"].items() if not facts.needs_power(u) and facts.needs_dark(u) == dark}} for dark in (True, False)
                     for w in s["waves"][:first]]                           # 크립이 있어야 하는 건물은 아직 아무것도 못 볼 때 먼저 세운다
            at([var("st", DEAL), here], [a for w in start for a in make(w)] + [put("wave", first)])
            for k in range(first, len(s["waves"])):
                w = s["waves"][k]
                when = (var("tick", turns_of(w["after"]["seconds"]), "At least") if "seconds" in w["after"]
                        else f'Command("{HOST}", "Men", At most, {w["after"]["left"]})')
                at(fighting + [here, var("wave", k), when], make(w) + [put("wave", k + 1), put("come", 1), put("march", MARCH)])
            if len(self.d["arenas"]) > 1:
                at([var("st", DEAL), here], [put("field", s["arena"])])
        at([var("st", DEAL)], [go(PREP), clock(self.sec["ready"]), put("fell", 0), put("done", 0)])

    def text(self, extra: str = "") -> str:
        self.out = []
        self.humans()
        self.host()
        self.out = [self.shift(x) for x in self.out]
        return scmap.TRIGGER_SEP.join(self.out + ([self.shift(extra.strip())] if extra.strip() else []))
