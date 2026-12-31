"""차례를 돌리고 판을 넘기는 트리거. 수치·부대·글·자리는 모두 설계에서 받는다.

한 바퀴에서 사람(P1~P6)의 트리거가 먼저, 진행을 맡은 컴퓨터(P7)의 트리거가 나중에 돈다. 단계(st)는 P7 만 바꾸므로
'한 바퀴짜리' 단계에서는 사람 쪽 트리거가 꼭 한 번씩만 돈다. 하이퍼 트리거와 Wait 는 쓰지 않고, 시계는 모두가 보는
Countdown Timer 하나뿐이다. 한 번에 한 명만 싸우므로 하나로 충분하다.

차례는 줄이다. 사람마다 몇 번째에 섰는지(pos)를 갖고, 바퀴마다 자기 칸(slot)에 표시를 남긴다. 앞 칸의 표시가 끊기면 한 칸
당겨 선다. 그래서 처음부터 없는 사람, 도중에 나간 사람, 혼자 남은 경우를 따로 다루지 않아도 줄이 저절로 메워진다.
"""
from __future__ import annotations

import layout
from layout import ARENA, BEACON, FOE, HUNT, LOBBY, MINE, pad, scmap

ME, HOST, NOBODY = "Current Player", "Player 7", "Player 12"
MARCH = 2                    # 적에게 공격 명령을 다시 내리는 간격 (바퀴)
BEAT = 3                     # 이만큼의 바퀴 동안 표시가 없으면 빈 칸으로 본다

# 맵 전체의 단계. (한) 은 한 바퀴만 머문다.
LINE_UP, SEAT, REST, DEAL, PREP, FIGHT, WON, LOST, GONE, WIN, LOSE = range(11)       # SEAT DEAL WON LOST GONE (한)
STATES = ("LINE_UP", "SEAT", "REST", "DEAL", "PREP", "FIGHT", "WON", "LOST", "GONE", "WIN", "LOSE")
WIPED, TIMEOUT = 1, 2        # 실패한 까닭

# 값을 적어 두는 죽음 수. 이 맵에 나올 수 없는 건물만 쓴다.
MINE_VARS = {"pos": "Zerg Hatchery", "told": "Zerg Lair"}
HOST_VARS = dict(zip(
    ("st", "stage", "left", "who", "fell", "why", "go", "open", "march", *(f"slot{k}" for k in range(1, layout.MOST_PEOPLE + 2))),
    ("Terran Command Center", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Supply Depot", "Terran Refinery",
     "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Control Tower", "Terran Science Facility",
     "Terran Covert Ops", "Terran Physics Lab", "Terran Machine Shop", "Terran Engineering Bay", "Terran Armory")))


# --- 트리거 글 ---

def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def slot(name: str, who: str | None = None) -> tuple[str, str]:
    return (who or ME, MINE_VARS[name]) if name in MINE_VARS else (HOST, HOST_VARS[name])


def var(name: str, n: int, how: str = "Exactly", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Deaths("{owner}", "{unit}", {how}, {n})'


def put(name: str, n: int, how: str = "Set To", who: str | None = None) -> str:
    owner, unit = slot(name, who)
    return f'Set Deaths("{owner}", "{unit}", {how}, {n})'


def clock(n: int) -> str:
    return f"Set Countdown Timer(Set To, {n})"


TIME_UP = "Countdown Timer(At most, 0)"


class Script:
    def __init__(self, design: dict, units: dict):
        self.d, self.units, self.theme, self.sec = design, units["fighters"], design["theme"], design["seconds"]
        self.people, self.back = design["people"], design["people"] + 1      # back: 방금 끝낸 사람이 서는 맨 뒤
        self.men = [f"Player {p}" for p in range(1, self.people + 1)]
        self.marker = design["marker"]
        self.stages = design["stages"]
        self.fill = {"total": len(self.stages), "chances": design["chances"], "people": self.people,
                     "line": self.sec["line"], "ready": self.sec["ready"], "fight": self.sec["fight"]}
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
        path = self.d.get("sounds", {}).get(key)
        return [f'Play WAV("{esc(path)}", {SOUND_MS})'] if path else []

    def army_text(self, army: dict) -> str:
        return ", ".join(f"{self.theme['names'][u]} {n}" for u, n in army.items())

    def limit(self, stage: dict) -> int:
        return stage.get("fight", self.sec["fight"])

    def killers(self, army: dict) -> list[str]:
        """이 부대에서 상대를 잡을 수 있는 유닛. 이것이 다 없어지면 진 것이다."""
        return list(dict.fromkeys(x for u in army if not self.units[u].get("support") for x in [u] + self.units[u].get("becomes", [])))

    def none_left(self, who: str, army: dict) -> list[str]:
        """At most 는 합체 중인 유닛까지 센다. Exactly 는 다 만들어진 것만 세어 아콘이 되는 동안 전멸로 본다."""
        return [f'Command("{who}", "{u}", At most, 0)' for u in self.killers(army)]

    def create(self, who: str, army: dict, place: str) -> list[str]:
        out = []
        for unit, n in army.items():
            out.append(f'Create Unit("{who}", "{unit}", {n}, "{place}")')
            if self.units[unit].get("energy"):
                out.append(f'Modify Unit Energy("{who}", "{unit}", {self.units[unit]["energy"]}, 0, "{place}")')   # 0 은 모두
        return out

    def flyers(self) -> list[str]:
        """사람이 받는 유닛 가운데 경기장 밖으로 나갈 수 있는 것."""
        return sorted({u for s in self.stages for u in s["mine"] if self.units[u].get("flyer")})

    # --- 사람 쪽 ---

    def humans(self) -> None:
        add, men = self.add, self.men
        for p, man in enumerate(men, 1):
            friends = [f'Set Alliance Status("{q}", Ally)' for q in men if q != man]
            add(man, ["Always()"], friends + [f'Set Alliance Status("{HOST}", Enemy)', f'Set Score("{ME}", Set To, 0, Custom)',
                f'Set Mission Objectives("{esc(self.theme["objectives"].format(**self.fill))}")', f'Center View("{LOBBY}")',
                self.say("welcome")], keep=False)
        add(men, ["Always()"], [f'Set Invincibility("{ME}", "{self.marker}", "Anywhere", enable)'])
        self.queue()
        self.outcome()
        self.deal()
        self.battle()
        for st, key, end in ((WIN, "victory", "Victory()"), (LOSE, "defeat", "Defeat()")):
            add(men, [var("st", st), var("told", 1)], [self.say(key), put("told", 2)] + self.play(key))
            add(men, [var("st", st), var("told", 2), TIME_UP], [end])

    def queue(self) -> None:
        """줄 서기. 비콘에 먼저 올라간 차례대로 서고, 빈 칸이 생기면 한 칸씩 당겨 선다."""
        add, men, back = self.add, self.men, self.back
        join = [put("pos", back)]
        add(men, [var("st", LINE_UP), var("pos", 0), f'Bring("{ME}", "{self.marker}", "{BEACON}", At least, 1)'], join)
        add(men, [var("st", SEAT), var("pos", 0)], join)                    # 안 올라간 사람은 남은 자리에
        for k in range(1, back + 1):
            add(men, [var("pos", k)], [put(f"slot{k}", BEAT)])
        for k in range(back, 1, -1):                                        # 뒤에서부터 보아 한 바퀴에 끝까지 당겨 선다
            free = [var("pos", k), var(f"slot{k - 1}", 0)]
            if k == 2:                                                      # 싸우는 중에는 맨 앞자리를 안 채운다
                free.append(var("st", REST, "At most"))
            add(men, free, [put("pos", k - 1), put(f"slot{k - 1}", BEAT), put(f"slot{k}", 0)])
        for k in range(1, self.people + 1):
            here = var("pos", k)
            add(men, [here, var("told", 0)], [self.say("place", place=k), put("told", 1)])
            add(men, [here, f'Bring("{ME}", "{self.marker}", "{pad(k)}", Exactly, 0)'],
                [f'Remove Unit("{ME}", "{self.marker}")', f'Create Unit("{ME}", "{self.marker}", 1, "{pad(k)}")'])

    def outcome(self) -> None:
        """한 판의 결과. 구경하던 사람에게 먼저 알리고, 하던 사람은 줄 맨 뒤로 간다."""
        add, men = self.add, self.men
        watching, playing = var("pos", 2, "At least"), var("pos", 1)
        for p, man in enumerate(men, 1):
            others = [m for m in men if m != man]
            if others:
                color = self.theme["colors"][p - 1]
                add(others, [var("st", WON), var("who", p), watching], [self.say("win_other", color=color)])
                add(others, [var("st", LOST), var("who", p), watching], [self.say("lose_other", color=color)])
        add(men, [var("st", GONE)], [self.say("gone")])
        add(men, [var("st", WON), playing], [self.say("win"), f'Set Score("{ME}", Add, 1, Custom)'])
        add(men, [var("st", LOST), playing, var("why", WIPED)], [self.say("wiped")])
        add(men, [var("st", LOST), playing, var("why", TIMEOUT)], [self.say("timeout")])
        for st in (WON, LOST):                                              # 혼자면 넘길 사람이 없다
            add(men, [var("st", st), playing, var("slot2", 1, "At least")], [self.say("hand_over")])
        for n in range(2, self.d["chances"] + 1):
            add(men, [var("st", LOST), var("left", n)], [self.say("last" if n == 2 else "left", left=n - 1)])
        for st, key in ((WON, "win"), (LOST, "lose")):
            if self.play(key):
                add(men, [var("st", st)], self.play(key))
            add(men, [var("st", st), playing], [put("pos", self.back), put(f"slot{self.back}", BEAT), put("slot1", 0)])

    def deal(self) -> None:
        """새 판. 앞사람은 부대를 받고, 모두가 무슨 판인지 안다."""
        add, men, on = self.add, self.men, var("st", DEAL)
        playing, watching = var("pos", 1), var("pos", 2, "At least")
        for p, man in enumerate(men, 1):
            add(man, [on, playing], [put("who", p)])
        for i, s in enumerate(self.stages, 1):
            words = {"n": i, "title": s["title"], "mine": self.army_text(s["mine"]), "foe": self.army_text(s["foes"]), "tip": s["tip"],
                     "fight": self.limit(s)}
            add(men, [on, var("stage", i), watching], [self.say("stage", **words)])
            add(men, [on, var("stage", i), playing], [self.say("turn", **words)] + self.create(ME, s["mine"], MINE))
        add(men, [on, var("pos", 2)], [self.say("next")])
        add(men, [on, playing], [f'Center View("{MINE}")'])
        add(men, [on, watching], [f'Center View("{ARENA}")'])
        if self.play("stage"):
            add(men, [on], self.play("stage"))

    def battle(self) -> None:
        add, men, playing = self.add, self.men, var("pos", 1)
        live = [var("st", PREP, "At least"), var("st", FIGHT, "At most"), playing]
        add(men, [var("go", 1), playing], [self.say("go")])
        add(men, live + [f'Bring("{ME}", "Men", "{ARENA}", At least, 1)'], [f'Move Location("{ME}", "Men", "{ARENA}", "{HUNT}")'])
        for u, n in sorted((u, k["hangar"]) for u, k in self.units.items() if k.get("hangar") and any(u in s["mine"] for s in self.stages)):
            add(men, live, [f'Modify Unit Hanger Count("{ME}", "{u}", {n}, 0, "{ARENA}")'])
        for i, s in enumerate(self.stages, 1):
            add(men, live + [var("stage", i)] + self.none_left(ME, s["mine"]), [put("fell", 1)])
        if self.flyers():
            add(men, ["Always()"], [f'Kill Unit At Location("{ME}", "{u}", All, "{at}")'
                                    for at in layout.fence(self.d, layout.boxes(self.d)[ARENA]) for u in self.flyers()])

    # --- 진행(P7) 쪽 ---

    def host(self) -> None:
        add, sec, total = self.add, self.sec, len(self.stages)
        at = lambda *a: add(HOST, *a)
        go = lambda n: put("st", n)
        people = [f'Set Alliance Status("{p}", Enemy)' for p in self.men]
        add(HOST, ["Always()"], people + [put("stage", 1), put("left", self.d["chances"]), "Leaderboard Computer Players(disable)",
            f'Leader Board Points("{esc(self.theme["board"].format(**self.fill))}", Custom)'], keep=False)
        at(["Always()"], [put("go", 0), f'Remove Unit("{NOBODY}", "Men")'])
        for k in range(1, self.people + 1):                                 # 빈 칸에 남은 표시(나간 사람)
            at([var(f"slot{k}", 0)], [f'Remove Unit At Location("{p}", "{self.marker}", All, "{pad(k)}")' for p in self.men])

        # 한 바퀴짜리 단계를 끝낸다. 사람들은 이 바퀴에 이미 보았다.
        clear = [f'Remove Unit("{HOST}", "Men")'] + [f'Remove Unit At Location("{p}", "Men", All, "{ARENA}")' for p in self.men]
        rest = [go(REST), clock(sec["rest"])]
        at([var("st", GONE)], clear + rest)                                 # 나간 사람의 판은 기회를 안 깎고 다음 사람이 한다
        at([var("st", LOST)], clear + [put("left", 1, "Subtract")] + rest)
        at([var("st", REST), var("left", 0)], [go(LOSE), clock(sec["ending"])])
        at([var("st", WON), var("stage", total)], clear + [go(WIN), clock(sec["ending"])])
        at([var("st", WON)], clear + [put("stage", 1, "Add")] + rest)

        # 줄 서기를 닫는다
        beacon = self.d["lobby"].get("beacon_unit", "Terran Beacon")
        at([var("st", SEAT)], rest + [f'Remove Unit("{NOBODY}", "{beacon}")'])
        opened = [var("st", LINE_UP), var("open", 1)]
        at(opened + [TIME_UP], [go(SEAT)])
        at(opened + [f'Bring("{p}", "{self.marker}", "{LOBBY}", Exactly, 0)' for p in self.men], [go(SEAT)])
        at([var("st", LINE_UP), var("open", 0)], [put("open", 1), clock(sec["line"])])

        # 승패. 양쪽이 같은 바퀴에 전멸하면 깬 것이다.
        live = [var("st", PREP, "At least"), var("st", FIGHT, "At most")]
        for i, s in enumerate(self.stages, 1):
            at(live + [var("stage", i)] + self.none_left(HOST, s["foes"]), [go(WON)])
        at(live + [var("slot1", 0)], [go(GONE)])
        at(live + [var("fell", 1)], [go(LOST), put("why", WIPED)])
        at([var("st", FIGHT), TIME_UP], [go(LOST), put("why", TIMEOUT)])

        # 적은 준비가 끝나면 그때그때 하던 사람의 부대를 쫓는다
        at([var("st", FIGHT)], [put("march", 1, "Add")])
        at([var("st", FIGHT), var("march", MARCH, "At least")],
           [put("march", 0), f'Order("{HOST}", "Men", "Anywhere", "{HUNT}", attack)'])
        for i, s in enumerate(self.stages, 1):
            at([var("st", PREP), TIME_UP, var("stage", i)], [go(FIGHT), clock(self.limit(s)), put("march", MARCH), put("go", 1)])
        for i, s in enumerate(self.stages, 1):
            at([var("st", DEAL), var("stage", i)], self.create(HOST, s["foes"], FOE))
        at([var("st", DEAL)], [go(PREP), clock(sec["ready"]), put("fell", 0)])
        at([var("st", REST), TIME_UP, var("slot1", 1, "At least")], [go(DEAL)])
        at(["Always()"], [put(f"slot{k}", 1, "Subtract") for k in range(1, self.back + 1)])     # 늘 맨 끝

    def text(self, extra: str = "") -> str:
        self.out = []
        self.humans()
        self.host()
        return scmap.TRIGGER_SEP.join(self.out + ([extra.strip()] if extra.strip() else []))


SOUND_MS = 1500              # 다음 액션을 미루지 않는다. 자막을 맞출 일이 없어 어림으로 둔다
