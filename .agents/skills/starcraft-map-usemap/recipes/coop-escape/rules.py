"""한 판의 규칙을 트리거 글로 옮긴다. 섬마다 다른 과제는 missions.py 에 있다.

흐름: 섬에 들어감(모두 새 유닛을 받는다) → 잠깐 묶어 두고 할 일을 알림 → 목표를 다 부수면 곧바로 다음 섬
→ 한 섬에서 모두 죽으면 그 자리에서 패배. 활약 점수가 차면 기술병을 받아 모두에게 무적이나 회복을 쓴다.

한 바퀴(약 0.08초)는 사람 → P8 차례로 돈다. 단계는 P8 의 맨 뒤에서 한 바퀴에 한 번만 넘어가므로
어느 트리거든 단계 값을 꼭 한 바퀴씩 본다.
"""
from __future__ import annotations

import math
import re

SYSTEM, PROPS, TEAM, ME = "Player 8", "Player 7", "Force 1", "Current Player"
SEP = "\n\n//-----------------------------------------------------------------//\n\n"
INTRO, ENTER, COUNT, SPAWN, HOLD, FIGHT, DEAD, WON, LOST = range(9)
PHASES = {"INTRO": INTRO, "ENTER": ENTER, "SPAWN": SPAWN, "HOLD": HOLD, "FIGHT": FIGHT, "DEAD": DEAD, "WON": WON, "LOST": LOST}
TICK = 2 / 23.81                             # 한 바퀴의 초. 화면 시계 1 은 8바퀴다
CLOCK = 8

# 값을 담는 칸(Player 8 의 죽은 수). 이 맵에 나올 일이 없는 건물이라 저절로 바뀌지 않는다.
VARS = {
    "phase": "Protoss Temple", "stage": "Psi Disrupter", "party": "Ion Cannon", "wait": "Power Generator",
    "beat": "Overmind Cocoon", "lock": "Terran Academy", "guard": "Stasis Cell/Prison", "call": "Zerg Overmind",
    "news": "Zerg Defiler Mound", "show": "Zerg Queen's Nest", "why": "Zerg Evolution Chamber", "ai": "Warp Gate",
    "m1": "Protoss Fleet Beacon", "m2": "Protoss Observatory", "m3": "Protoss Arbiter Tribunal",
    "lead": "Terran Armory",
}
SPARE = ("Protoss Forge", "Protoss Stargate", "Protoss Gateway", "Terran Barracks", "Terran Bunker")
NEWS = {"shield": 1, "heal": 2, "room": 3}
MAX_ACTIONS = 63


def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(body) > MAX_ACTIONS + 1 or len(conditions) > 16:
        raise ValueError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개입니다. 16개, 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def scale(value, players: int) -> list[int]:
    """사람 수마다 쓸 값. [혼자, 모두] 로 적으면 사이를 고르게 채운다."""
    if isinstance(value, (int, float)):
        return [int(value)] * players
    low, high = value
    return [round(low + (high - low) * i / max(1, players - 1)) for i in range(players)]


def squad(mission: dict, players: int) -> list[int]:
    """한 사람이 받는 유닛 수. [혼자, 모두] 면 적이 느는 만큼 합도 늘게 나눠 받고, 절반 넘게 모이면 모두일 때와 같다."""
    value = mission.get("squad", 1)
    if isinstance(value, int):
        return [value] * players
    alone, all_ = value
    grow = (all_ * players - alone) / max(1, players - 1)
    return [max(all_, math.ceil((alone + grow * i) / (i + 1))) if i == 0 or (i + 1) * 2 <= players else all_ for i in range(players)]


class Rules:
    trig = staticmethod(trig)

    def __init__(self, design: dict, say, memory=None):
        """memory 는 섬마다 들어갈 때 할 EUD 동작. 선택 항목을 안 켰으면 비어 있다."""
        self.d, self.say = design, say
        self.memory = memory or [[] for _ in design["missions"]]
        self.people = [f"Player {i}" for i in range(1, design["players"] + 1)]
        self.human, self.system = [], []

    # --- 짧은 말 ---
    def var(self, name, how, n):
        return f'Deaths("{SYSTEM}", "{VARS[name]}", {how}, {n})'

    def is_(self, name, n):
        return self.var(name, "Exactly", n)

    def put(self, name, how, n):
        return f'Set Deaths("{SYSTEM}", "{VARS[name]}", {how}, {n})'

    def set_(self, name, n):
        return self.put(name, "Set To", n)

    def news(self, key):
        return self.set_("news", NEWS[key])

    def text(self, key, **kw):
        return f'Display Text Message(Always Display, "{esc(self.say(key, **kw))}")'

    def wav(self, key):
        return f'Play WAV("sound\\\\Misc\\\\{self.d["sounds"][key]}.wav", 0)'

    def people_(self, *args, **kw):
        self.human.append(trig(self.people, *args, **kw))

    def sys(self, *args, **kw):
        self.system.append(trig([SYSTEM], *args, **kw))

    @staticmethod
    def shuffle(bits):
        return [f'Set Switch("Switch{i}", randomize)' for i in range(1, bits + 1)]

    @staticmethod
    def pick(bits, k):
        return [f'Switch("Switch{i + 1}", {"set" if k >> i & 1 else "not set"})' for i in range(bits)]

    def scale(self, value):
        return scale(value, len(self.people))

    def party(self, p, q=None):
        """p~q 명일 때"""
        q, top = q or p, len(self.people)
        if p == 1 and q == top:
            return []
        return [self.var("party", "At least", p)] if q == top else [self.is_("party", p)] if p == q else \
            [self.var("party", "At least", p), self.var("party", "At most", q)]

    def by_party(self, conds, value, make, add=None, **kw):
        """사람 수마다 다른 수를 쓰는 트리거. 같은 수는 한 트리거로 묶는다. add 가 없으면 P8 이 돈다."""
        counts, p = value if isinstance(value, tuple) else self.scale(value), 1
        while p <= len(counts):
            q = p
            while q < len(counts) and counts[q] == counts[p - 1]:
                q += 1
            (add or self.sys)(conds + self.party(p, q), make(counts[p - 1]), **kw)
            p = q + 1

    # --- 전체 ---
    def build(self, extra: str = "") -> str:
        import missions
        d, out = self.d, []
        for p in self.people:
            out.append(trig([p], [], [f'Set Alliance Status("{q}", Allied Victory)' for q in self.people if q != p]
                            + [f'Set Alliance Status("{PROPS}", Ally)', f'Set Alliance Status("{SYSTEM}", Enemy)',
                               f'Set Mission Objectives("{esc(self.say("objectives"))}")', self.text("intro"),
                               'Center View("room")', "Leaderboard Computer Players(disabled)",
                               f'Leader Board Points("{esc(self.say("board"))}", Custom)'], keep=False))
        out.append(trig([PROPS], [], [f'Set Alliance Status("{q}", Ally)' for q in self.people + [SYSTEM]], keep=False))
        out.append(trig([SYSTEM], [], [f'Set Alliance Status("{PROPS}", Ally)']
                        + [f'Set Alliance Status("{q}", Enemy)' for q in self.people], keep=False))
        self.common()
        ends = []
        for n, m in enumerate(d["missions"], 1):
            job = missions.Mission(self, n, m)
            self.enter(n, m, missions)
            if self.memory[n - 1]:           # 선택 항목 eud_islands. 적이 움직이기 전에 이 섬의 값을 적는다
                self.sys([self.is_("phase", SPAWN), self.is_("stage", n)], self.memory[n - 1])
            ends.append(job.build())
            self.score(n, m)
            self.fence(n, m, missions)
        self.after()
        out += self.human + self.system
        if extra.strip():                    # 얹은 트리거. 흐름보다 앞이라 모든 순간을 본다
            out.append(fill(extra, d).strip())
        self.system = []
        self.flow(ends, missions)
        hyper = trig([SYSTEM], [], ["Wait(0)"] * 63)
        return SEP.join(out + self.system + [hyper] * 3) + "\n"

    def common(self):
        """기술병, 점수, 신호. 섬과 상관없이 늘 돈다."""
        d, u = self.d, self.d["room"]["units"]
        points, token = d["skills"]["points"], u["token"]
        self.people_([f'Score("{ME}", Custom, At least, {points})'],
                     [f'Set Score("{ME}", Subtract, {points}, Custom)', f'Create Unit("{ME}", "{token}", 1, "tokens")',
                      'Minimap Ping("tokens")', self.text("token"), self.wav("token")])
        for pad, code in (("shield", 1), ("heal", 2)):
            use = [f'Remove Unit At Location("{ME}", "{token}", 1, "{pad}")', self.set_("news", code)]
            if pad == "shield":
                use += [self.set_("guard", d["skills"]["shield_ticks"]), f'Set Invincibility("{TEAM}", "Men", "Anywhere", enabled)']
            else:
                use += [f'Modify Unit {what} Points("{TEAM}", "Any unit", 100, 0, "Anywhere")' for what in ("Hit", "Shield")]
            self.people_([f'Bring("{ME}", "{token}", "{pad}", At least, 1)'], use)
        for key, code in NEWS.items():
            self.people_([self.is_("show", code)], [self.text(key), self.wav("warn" if key == "room" else key)])
        self.sys([], [self.set_("show", 0)])
        self.sys([self.is_("guard", 1)], [f'Set Invincibility("{TEAM}", "Men", "Anywhere", disabled)'])
        self.sys([], [self.put("guard", "Subtract", 1), f'Set Invincibility("{TEAM}", "{token}", "room", enabled)'])
        # 맨 앞자리 사람이 신호 유닛을 받아, 발판에 올리면 모두에게 셋, 둘, 하나를 센다. 가진 사람이 나가면
        # lead 가 0 이 되어 남은 사람 가운데 맨 앞이 새로 받는다. 1번 자리가 비어 있어도 된다.
        lead = u["signal"]
        self.people_([f'Command("{ME}", "{lead}", At least, 1)'], [self.set_("lead", 12)])
        self.people_([self.is_("lead", 0)], [self.set_("lead", 12), f'Create Unit("{ME}", "{lead}", 1, "caller")'])
        self.sys([], [self.put("lead", "Subtract", 1), f'Set Invincibility("{TEAM}", "{lead}", "room", enabled)'])
        self.people_([f'Bring("{ME}", "{lead}", "signal", At least, 1)'],
                     [f'Move Unit("{ME}", "{lead}", All, "signal", "caller")', self.set_("call", 46)])
        for at, key in ((46, "three"), (34, "two"), (22, "one"), (10, "go")):
            self.people_([self.is_("call", at)], [self.text(key), self.wav("count")])
        self.sys([], [self.put("call", "Subtract", 1)])

    def enter(self, n, m, missions):
        """섬에 들어설 때 사람마다 유닛을 받고 할 일을 듣는다."""
        hero, start = m["units"]["hero"], f"s{n} start"
        here = [self.is_("phase", SPAWN), self.is_("stage", n)]
        self.by_party(here, tuple(squad(m, len(self.people))), lambda c: [f'Create Unit("{ME}", "{hero}", {c}, "{start}")'], self.people_)
        self.people_(here, [f'Set Score("{ME}", Set To, 0, Kills)',
                      self.text("stage", mission=m, number=n), self.wav("enter"), f'Center View("{start}")'])

    def score(self, n, m):
        """잡으면 점수, 위험한 곳에서 버티면 점수."""
        F, s = [self.is_("phase", FIGHT), self.is_("stage", n)], m["score"]
        per, points = s["kill"]
        self.people_(F + [f'Score("{ME}", Kills, At least, {per})'],
                     [f'Set Score("{ME}", Subtract, {per}, Kills)', f'Set Score("{ME}", Add, {points}, Custom)'])
        if s.get("risk"):
            self.people_(F + [f'Bring("{ME}", "{m["units"]["hero"]}", "s{n} danger", At least, 1)'],
                         [f'Set Score("{ME}", Add, {s["risk"]}, Custom)'])

    def fence(self, n, m, missions):
        """날 수 있는 유닛이 다른 섬으로 새지 않게 섬 둘레에서 되돌린다."""
        if m["kind"] not in missions.FLYING:
            return
        back = f"s{n} start"
        for i in range(1, 5):
            edge = f"s{n} edge{i}"
            self.sys([self.is_("phase", FIGHT), self.is_("stage", n)],
                     [f'Move Unit("{TEAM}", "Men", All, "{edge}", "{back}")', f'Order("{SYSTEM}", "Men", "{edge}", "{back}", patrol)'])

    def after(self):
        """전멸과 끝. 글은 한 번만 나온다."""
        for why, key in ((1, "wiped"), (2, "timeout")):
            lost = [m["text"].get("lost", "") for m in self.d["missions"]]
            for n, line in enumerate(lost, 1):
                self.people_([self.is_("phase", DEAD), self.is_("wait", 48), self.is_("why", why), self.is_("stage", n)],
                             [self.text(key, mission=self.d["missions"][n - 1], number=n), self.wav("lose")])
        self.people_([self.is_("phase", WON), self.is_("wait", 48)], [self.text("won"), self.wav("win")])
        self.people_([self.is_("phase", WON), self.is_("wait", 0)], ["Victory()"], keep=False)
        self.people_([self.is_("phase", LOST)], ["Defeat()"], keep=False)
        self.people_([self.is_("phase", COUNT)], [self.put("party", "Add", 1)])

    def flow(self, ends, missions):
        """단계 넘김. lock 이 있어 한 바퀴에 한 번만 넘어간다."""
        d, free = self.d, self.is_("lock", 0)

        def move(conds, actions, **kw):
            self.sys([free] + conds, [self.set_("lock", 1)] + actions, **kw)
        for code in NEWS.values():
            self.sys([self.is_("news", code)], [self.set_("show", code), self.set_("news", 0)])
        F = [self.is_("phase", FIGHT), self.var("beat", "At least", 6)]
        for n, (m, end) in enumerate(zip(d["missions"], ends), 1):
            here = [self.is_("stage", n)]
            sweep = [f'Remove Unit("{who}", "{u}")' for u in missions.theirs(m) for who in (SYSTEM, PROPS)]
            clean = [f'Remove Unit("{TEAM}", "{u}")' for u in missions.ours(m)] + sweep \
                + [f'Set Resources("{TEAM}", Set To, 0, ore and gas)', "Set Countdown Timer(Set To, 0)"]
            last = n == len(d["missions"])
            move(F + here + end, clean + ([self.set_("phase", WON), self.set_("wait", 49)] if last else
                                          [self.set_("phase", ENTER), self.put("stage", "Add", 1)]))
            gone = [f'Bring("{TEAM}", "{u}", "Anywhere", At most, 0)' for u in missions.forms(m)]
            move(F + here + gone, [self.set_("phase", DEAD), self.set_("why", 1), self.set_("wait", 49)])
            move([self.is_("phase", HOLD), self.is_("wait", 0)] + here,
                 [self.set_("phase", FIGHT), self.set_("beat", 0), f'Set Invincibility("{TEAM}", "Men", "s{n} zone", disabled)',
                  f'Set Countdown Timer(Set To, {m["limit"]})'])
            self.sys([self.is_("phase", HOLD)] + here, [f'Move Unit("{TEAM}", "Men", All, "s{n} zone", "s{n} start")',
                                                              f'Set Invincibility("{TEAM}", "Men", "s{n} zone", enabled)'])
        move(F + ["Countdown Timer(At most, 0)", self.var("beat", "At least", 24)],
             [self.set_("phase", DEAD), self.set_("why", 2), self.set_("wait", 49)])
        move([self.is_("phase", DEAD), self.is_("wait", 0)], [self.set_("phase", LOST)])
        move([self.is_("phase", ENTER)], [self.set_("phase", COUNT), self.set_("party", 0)])
        move([self.is_("phase", COUNT)], [self.set_("phase", SPAWN)])
        move([self.is_("phase", SPAWN)], [self.set_("phase", HOLD), self.set_("wait", d["hold_ticks"]), self.set_("beat", 0)]
             + [self.set_(v, 0) for v in ("m1", "m2", "m3", "ai")])
        move([self.is_("phase", INTRO), self.var("beat", "At least", d["intro_ticks"])], [self.set_("stage", 1), self.set_("phase", ENTER)])
        self.sys([self.var("beat", "At most", 60000)], [self.put("beat", "Add", 1)])
        self.sys([], [self.put("wait", "Subtract", 1), self.set_("lock", 0)])


# --- 얹는 트리거 ---

def names(d: dict) -> dict:
    """얹는 트리거 글에서 쓰는 이름표."""
    out = {k: f'"{SYSTEM}", "{v}"' for k, v in VARS.items()}
    out.update({k: str(v) for k, v in PHASES.items()})
    for i, m in enumerate(d["missions"], 1):
        out["stage:" + m["id"]] = str(i)
        out.update({f'unit:{m["id"]}.{r}': f'"{u}"' for r, u in m["units"].items()})
        out[f'at:{m["id"]}'] = f"s{i}"
    out.update({f"unit:{r}": f'"{u}"' for r, u in d["room"]["units"].items()})
    out.update({"spare" + str(i): f'"{SYSTEM}", "{u}"' for i, u in enumerate(SPARE, 1)})
    out.update(people=",".join(f'"Player {i}"' for i in range(1, d["players"] + 1)), SYSTEM=f'"{SYSTEM}"', TEAM=f'"{TEAM}"')
    return out


def fill(extra: str, d: dict) -> str:
    table = names(d)

    def one(m):
        if m[1] not in table:
            raise ValueError(f"얹는 트리거에 모르는 이름표가 있습니다: {{{{{m[1]}}}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
        return table[m[1]]
    return re.sub(r"\{\{([^{}]+)\}\}", one, extra)
