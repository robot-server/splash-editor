"""한 판의 규칙을 트리거 글로 옮긴다. 섬마다 다른 과제는 missions.py 에 있다.

흐름: 다음 섬을 고름(PICK) → 섬에 들어감(모두 새 유닛을 받는다) → 잠깐 묶어 두고 할 일을 알림 → 목표를 이루면 다음 섬.
한 섬에서 모두 죽거나 시간이 다 되면 진다. 다시 할 횟수(retry)가 남았으면 그 섬부터 다시 한다.
섬의 차례는 적은 대로거나, 섞거나, 몇 개만 뽑는다. 되살리기(revive)와 점수로 사는 것(skills)은 설계가 고른다.

한 바퀴(약 0.08초)는 사람 → P8 차례로 돈다. 단계는 P8 의 맨 뒤에서 한 바퀴에 한 번만 넘어가므로
어느 트리거든 단계 값을 꼭 한 바퀴씩 본다.
"""
from __future__ import annotations

import math
import re

SYSTEM, PROPS, TEAM, ME = "Player 8", "Player 7", "Force 1", "Current Player"
SEP = "\n\n//-----------------------------------------------------------------//\n\n"
INTRO, ENTER, COUNT, SPAWN, HOLD, FIGHT, DEAD, WON, LOST, PICK, AGAIN = range(11)
PHASES = {"INTRO": INTRO, "ENTER": ENTER, "SPAWN": SPAWN, "HOLD": HOLD, "FIGHT": FIGHT, "DEAD": DEAD, "WON": WON, "LOST": LOST, "PICK": PICK, "AGAIN": AGAIN}
TICK = 2 / 23.81                             # 한 바퀴의 초. 화면 시계 1 은 8바퀴다
CLOCK = 8

# 값을 담는 칸(Player 8 의 죽은 수). 이 맵에 나올 일이 없는 건물이라 저절로 바뀌지 않는다.
VARS = {
    "phase": "Protoss Temple", "stage": "Psi Disrupter", "party": "Ion Cannon", "wait": "Power Generator",
    "beat": "Overmind Cocoon", "lock": "Terran Academy", "guard": "Stasis Cell/Prison", "call": "Zerg Overmind",
    "news": "Zerg Defiler Mound", "show": "Zerg Queen's Nest", "why": "Zerg Evolution Chamber", "ai": "Warp Gate",
    "m1": "Protoss Fleet Beacon", "m2": "Protoss Observatory", "m3": "Protoss Arbiter Tribunal",
    "lead": "Terran Armory", "step": "Terran Science Facility", "tries": "Terran Factory", "lives": "Terran Starport", "blast": "Protoss Robotics Facility",
    "down": "Protoss Cybernetics Core", "fallen": "Protoss Templar Archives", "raise": "Protoss Citadel of Adun", "calm": "Protoss Shield Battery",
}
# 사람마다 제 칸(제 죽은 수)에 두는 값: 무적이 남은 바퀴, 몇 번째 사람인가, 죽고 지난 바퀴, 이 섬에서 유닛을 바꿨나
GUARD, RANK, FALL, SWAP = "Zerg Spawning Pool", "Zerg Hydralisk Den", "Zerg Ultralisk Cavern", "Zerg Spire"
SPARE = ("Protoss Forge", "Protoss Stargate", "Protoss Gateway", "Terran Barracks", "Terran Bunker")
ROOM, PAD = 3, 10                            # news 로 알리는 것: 리콜 섬의 방, 발판(10 + 차례)
DONE = 20                                    # 섞는 차례에서 끝낸 섬을 표시하는 스위치의 앞 번호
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


def trio(m: dict) -> list[str]:
    """사람 순서대로 받을 유닛"""
    hero = m["units"]["hero"]
    return hero if isinstance(hero, list) else [hero]


def order(d: dict) -> tuple[list[int], list[int], int, list[int]]:
    """(앞에 고정한 섬, 섞는 섬, 그중 뽑는 수, 뒤에 고정한 섬). 번호는 설계에 적은 차례다."""
    ids, how = [m["id"] for m in d["missions"]], d.get("route") or {}
    first, last = ([ids.index(i) + 1 for i in how.get(k, []) if i in ids] for k in ("first", "last"))
    if not how:
        return list(range(1, len(ids) + 1)), [], 0, []
    pool = [n for n in range(1, len(ids) + 1) if n not in first + last]
    return first, pool, min(how.get("draw", len(pool)), len(pool)), last


def length(d: dict) -> int:
    """한 판에 지나는 섬 수"""
    first, _pool, draw, last = order(d)
    return len(first) + draw + len(last)


class Rules:
    trig, GUARD = staticmethod(trig), GUARD

    def __init__(self, design: dict, say, memory=None):
        """memory 는 섬마다 들어갈 때 할 EUD 동작. 선택 항목을 안 켰으면 비어 있다."""
        self.d, self.say = design, say
        self.memory = memory or [[] for _ in design["missions"]]
        self.people = [f"Player {i}" for i in range(1, design["players"] + 1)]
        self.human, self.system = [], []
        self.retry, self.revive = design.get("retry", {}).get("times", 0), design.get("revive")

    # --- 짧은 말 ---
    def var(self, name, how, n):
        return f'Deaths("{SYSTEM}", "{VARS[name]}", {how}, {n})'

    def is_(self, name, n):
        return self.var(name, "Exactly", n)

    def put(self, name, how, n):
        return f'Set Deaths("{SYSTEM}", "{VARS[name]}", {how}, {n})'

    def set_(self, name, n):
        return self.put(name, "Set To", n)

    @staticmethod
    def own(unit, how, n):
        return f'Deaths("{ME}", "{unit}", {how}, {n})'

    @staticmethod
    def mine(unit, how, n):
        return f'Set Deaths("{ME}", "{unit}", {how}, {n})'

    def news(self, key):
        return self.set_("news", ROOM)

    def show(self, text):
        return f'Display Text Message(Always Display, "{esc(text)}")'

    def text(self, key, **kw):
        return self.show(self.say(key, **kw))

    def wav(self, key):
        return self.play(self.d["sounds"][key])

    @staticmethod
    def play(name):
        return f'Play WAV("sound\\\\Misc\\\\{name}.wav", 0)'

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

    def cases(self, value, *others):
        """값이 하나면 조건 없이 한 번. [혼자, 모두] 면 같은 수를 쓰는 사람 수끼리 묶는다. others 도 함께 갈리는 값이다."""
        rows = list(zip(*[v if isinstance(v, tuple) else self.scale(v) for v in (value, *others)]))
        out, p = [], 1
        while p <= len(rows):
            q = p
            while q < len(rows) and rows[q] == rows[p - 1]:
                q += 1
            out.append((self.party(p, q), rows[p - 1][0]))
            p = q + 1
        return out

    def by_party(self, conds, value, make, add=None, **kw):
        """사람 수마다 다른 수를 쓰는 트리거. add 가 없으면 P8 이 돈다."""
        for size, v in self.cases(value):
            (add or self.sys)(conds + size, make(v), **kw)

    # --- 전체 ---
    def build(self, extra: str = "") -> str:
        import missions
        d, out = self.d, []
        home = ['Center View("room")'] if "room" in d else []
        for p in self.people:
            out.append(trig([p], [], [f'Set Alliance Status("{q}", Allied Victory)' for q in self.people if q != p]
                            + [f'Set Alliance Status("{PROPS}", Ally)', f'Set Alliance Status("{SYSTEM}", Enemy)', 'Run AI Script("+Vi6")',
                               f'Set Mission Objectives("{esc(self.say("objectives"))}")', self.text("intro"),
                               *home, *(["Leaderboard Computer Players(disabled)", f'Leader Board Points("{esc(self.say("board"))}", Custom)'] if d.get("skills") else [])], keep=False))
        out.append(trig([PROPS], [], [f'Set Alliance Status("{q}", Ally)' for q in self.people + [SYSTEM]], keep=False))
        out.append(trig([SYSTEM], [], [f'Set Alliance Status("{PROPS}", Ally)']
                        + [f'Set Alliance Status("{q}", Enemy)' for q in self.people]
                        + [self.set_("tries", self.retry), self.set_("lives", (self.revive or {}).get("lives", 0))], keep=False))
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
        """섬과 상관없이 늘 도는 것: 무적 시간, 점수로 사는 것, 신호."""
        d, room = self.d, self.d.get("room", {})
        self.people_([self.own(GUARD, "At least", 2)], [f'Set Invincibility("{ME}", "Men", "Anywhere", enabled)'])
        self.people_([self.own(GUARD, "Exactly", 1)], [f'Set Invincibility("{ME}", "Men", "Anywhere", disabled)'])
        self.people_([], [self.mine(GUARD, "Subtract", 1)])
        if any(m["kind"] == "recall" for m in d["missions"]):
            self.people_([self.is_("show", ROOM)], [self.text("room"), self.wav("warn")])
        if d.get("skills"):
            self.shop()
        self.sys([], [self.set_("show", 0)])
        if "signal" in room:
            self.signal(room["units"]["signal"], room.get("signal_for", "first") == "all")

    def shop(self):
        """점수가 차면 기술병을 받고, 발판에 올려 쓴다. 값이 모자라면 아무 일도 없다."""
        import missions
        d, points, token = self.d, self.d["skills"]["points"], self.d["room"]["units"]["token"]
        self.people_([f'Score("{ME}", Custom, At least, {points})'],
                     [f'Set Score("{ME}", Subtract, {points}, Custom)', f'Create Unit("{ME}", "{token}", 1, "tokens")',
                      'Minimap Ping("tokens")', self.text("token"), self.wav("token")])
        self.sys([], [f'Set Invincibility("{TEAM}", "{token}", "room", enabled)'])
        for i, pad in enumerate(d["skills"]["pads"], 1):
            cost, effect, who = pad.get("cost", 1), pad["effect"], ME if pad.get("who") == "me" else TEAM
            here = [f'Bring("{ME}", "{token}", "pad{i}", At least, {cost})']
            pay = [f'Remove Unit At Location("{ME}", "{token}", {cost}, "pad{i}")']
            told = self.set_("news", PAD + i) if who == TEAM else self.show(self.say.pad(pad))
            tell = [told, *([self.play(pad["sound"])] if who == ME else [])]
            if effect == "shield":
                self.people_(here, [*pay, *tell] + ([self.mine(GUARD, "Set To", pad["ticks"])] if who == ME else []))
            elif effect == "heal":
                self.people_(here, [*pay, *tell] + [f'Modify Unit {what} Points("{who}", "Any unit", 100, 0, "Anywhere")' for what in ("Hit", "Shield")])
            elif effect == "revive":         # 죽은 사람이 있을 때만 쓰인다
                self.people_([*here, self.is_("phase", FIGHT), self.var("fallen", "At least", 1)], [*pay, *tell, self.set_("raise", 2)])
            elif effect == "calm":
                self.people_([*here, self.is_("phase", FIGHT)], [*pay, *tell, self.set_("calm", pad["ticks"])])
            elif effect == "strike":         # 섬마다 지울 적이 다르다. 목표 하나를 잡는 섬에서는 안 쓰인다
                for n, m in enumerate(d["missions"], 1):
                    if missions.prey(m):
                        self.people_([*here, self.is_("phase", FIGHT), self.is_("stage", n)],
                                     [*pay, *tell] + [f'Kill Unit At Location("{SYSTEM}", "{u}", {pad["kills"]}, "s{n} zone")' for u in dict.fromkeys(missions.prey(m))])
            if who == TEAM:
                self.people_([self.is_("show", PAD + i)], [self.show(self.say.pad(pad)), self.play(pad["sound"])]
                             + ([self.mine(GUARD, "Set To", pad["ticks"])] if effect == "shield" else []))
        if any(p["effect"] == "calm" for p in d["skills"]["pads"]):
            self.sys([self.var("calm", "At least", 2)], [f'Set Alliance Status("{TEAM}", Ally)'])
            self.sys([self.is_("calm", 1)], [f'Set Alliance Status("{TEAM}", Enemy)'])
            self.sys([], [self.put("calm", "Subtract", 1)])

    def signal(self, lead, everyone):
        """신호 유닛을 발판에 올리면 모두에게 셋, 둘, 하나를 센다. everyone 이 아니면 맨 앞자리 사람만 받고,
        가진 사람이 나가면 lead 가 0 이 되어 남은 사람 가운데 맨 앞이 새로 받는다. 1번 자리가 비어 있어도 된다."""
        has = f'Command("{ME}", "{lead}", At {{}}, {{}})'
        make = f'Create Unit("{ME}", "{lead}", 1, "caller")'
        if everyone:
            self.people_([has.format("most", 0)], [make])
        else:
            self.people_([has.format("least", 1)], [self.set_("lead", 12)])
            self.people_([self.is_("lead", 0)], [self.set_("lead", 12), make])
        self.sys([], [self.put("lead", "Subtract", 1), f'Set Invincibility("{TEAM}", "{lead}", "room", enabled)'])
        self.people_([f'Bring("{ME}", "{lead}", "signal", At least, 1)'],
                     [f'Move Unit("{ME}", "{lead}", All, "signal", "caller")', self.set_("call", 46)])
        for at, key in ((46, "three"), (34, "two"), (22, "one"), (10, "go")):
            self.people_([self.is_("call", at)], [self.text(key), self.wav("count")])
        self.sys([], [self.put("call", "Subtract", 1)])

    def born(self, conds, n, m, more=()):
        """제 순서에 맞는 유닛을 받는다. 하나만 적었으면 모두 같은 것이다."""
        men = trio(m)
        for i, hero in enumerate(men):
            turns = [k for k in range(1, len(self.people) + 1) if (k - 1) % len(men) == i] if len(men) > 1 and m.get("share") != "pick" else [None] if i == 0 else []
            for k in turns:
                self.by_party(conds + ([self.own(RANK, "Exactly", k)] if k else []), tuple(squad(m, len(self.people))),
                              lambda c: [f'Create Unit("{ME}", "{hero}", {c}, "s{n} start")', *more], self.people_)

    def enter(self, n, m, missions):
        """섬에 들어설 때 사람마다 유닛을 받고 할 일을 듣는다."""
        start, here = f"s{n} start", [self.is_("phase", SPAWN), self.is_("stage", n)]
        self.born(here, n, m)
        if "helper" in m["units"]:
            self.people_(here, [f'Create Unit("{ME}", "{m["units"]["helper"]}", 1, "{start}")'])
        self.people_(here, [f'Set Score("{ME}", Set To, 0, Kills)', self.mine(FALL, "Set To", 0), self.mine(SWAP, "Set To", 0),
                            self.text("stage", mission=m, number=n), self.wav("enter"), f'Center View("{start}")'])
        fight, gone = [self.is_("phase", FIGHT), self.is_("stage", n)], [f'Command("{ME}", "{u}", At most, 0)' for u in missions.forms(m)]
        if self.revive or self.uses("revive"):
            self.people_(fight + gone, [self.mine(FALL, "Add", 1), self.put("down", "Add", 1)])
            up = [self.mine(FALL, "Set To", 0), self.mine(GUARD, "Set To", 24), f'Center View("{start}")']
            if self.uses("revive"):
                self.born(fight + gone + [self.var("raise", "At least", 1)], n, m, up)
            if self.revive:
                left = [self.var("lives", "At least", 1)] if self.revive["lives"] else []
                pay = [self.put("lives", "Subtract", 1)] if left else []
                self.born(fight + gone + left + [self.own(FALL, "At least", self.revive["ticks"])], n, m, [*up, *pay, self.text("back"), self.wav("enter")])
        if m.get("share") == "pick":         # 섬마다 한 번, 발판을 밟아 다른 유닛으로 바꾼다
            for i, hero in enumerate(trio(m), 1):
                others = [h for h in trio(m) if h != hero]
                for old in others:
                    self.people_(fight + [self.own(SWAP, "Exactly", 0), f'Bring("{ME}", "{old}", "s{n} swap{i}", At least, 1)'],
                                 [self.mine(SWAP, "Set To", 1), f'Remove Unit At Location("{ME}", "{old}", 1, "s{n} swap{i}")', f'Create Unit("{ME}", "{hero}", 1, "s{n} start")'])
        eyes = [f's{n} eye{i}' for i in range(1, len(missions.eyes(m)) + 1)] if self.d["sight"]["mode"] != "all" else []
        if eyes:
            self.sys(here, [f'Remove Unit At Location("{PROPS}", "Map Revealer", All, "s{n} zone")'] + [f'Create Unit("{PROPS}", "Map Revealer", 1, "{e}")' for e in eyes])

    def uses(self, effect):
        return any(p["effect"] == effect for p in (self.d.get("skills") or {}).get("pads", []))

    def score(self, n, m):
        """잡으면 점수, 위험한 곳에서 버티면 점수."""
        if not self.d.get("skills"):
            return
        F, s = [self.is_("phase", FIGHT), self.is_("stage", n)], m["score"]
        if "kill" in s:
            per, points = s["kill"]
            self.people_(F + [f'Score("{ME}", Kills, At least, {per})'],
                         [f'Set Score("{ME}", Subtract, {per}, Kills)', f'Set Score("{ME}", Add, {points}, Custom)'])
        if s.get("risk"):
            self.people_(F + [f'Bring("{ME}", "Men", "s{n} danger", At least, 1)'],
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
        for phase in (DEAD, *([AGAIN] if self.retry else [])):
            for why, key in ((1, "wiped"), (2, "timeout")):
                for n, m in enumerate(self.d["missions"], 1):
                    if why == 1 or self.timed(m):
                        self.people_([self.is_("phase", phase), self.is_("wait", 48), self.is_("why", why), self.is_("stage", n)],
                                     [self.text(key, mission=m, number=n), self.wav("lose" if phase == DEAD else "bad")])
        for left in range(self.retry) if self.retry < 20 else [None]:
            if self.retry:
                self.people_([self.is_("phase", AGAIN), self.is_("wait", 36)] + ([self.is_("tries", left)] if left is not None else []), [self.show(self.say("again", left=left if left is not None else ""))])
        self.people_([self.is_("phase", WON), self.is_("wait", 48)], [self.text("won"), self.wav("win")])
        self.people_([self.is_("phase", WON), self.is_("wait", 0)], ["Victory()"], keep=False)
        self.people_([self.is_("phase", LOST)], ["Defeat()"], keep=False)
        # 앞사람부터 차례로 센다. 센 순서가 이 섬에서 몇 번째 사람인지다. 큰 수부터 보아 한 번만 걸린다
        for k in range(len(self.people), 0, -1):
            self.people_([self.is_("phase", COUNT), self.is_("party", k - 1)], [self.put("party", "Add", 1), self.mine(RANK, "Set To", k)])
        if self.d.get("route"):              # 차례를 섞으면 몇 번째인지는 글로 따로 알린다
            for k in range(1, length(self.d) + 1):
                self.people_([self.is_("phase", COUNT), self.is_("step", k - 1)], [self.show(self.say("step", number=k))])

    @staticmethod
    def timed(m):
        """시계가 다 되면 지는 섬. shelling 은 시계가 다 되면 이긴다."""
        return bool(m.get("limit")) and m["kind"] != "shelling"

    def flow(self, ends, missions):
        """단계 넘김. lock 이 있어 한 바퀴에 한 번만 넘어간다."""
        d, free = self.d, self.is_("lock", 0)

        def move(conds, actions, **kw):
            self.sys([free] + conds, [self.set_("lock", 1)] + actions, **kw)
        for code in [ROOM] + [PAD + i for i in range(1, len((d.get("skills") or {}).get("pads", [])) + 1)]:
            self.sys([self.is_("news", code)], [self.set_("show", code), self.set_("news", 0)])
        self.sys([self.var("fallen", "At least", 1)], [self.put("fallen", "Subtract", 1)])
        self.sys([self.var("down", "At least", 1)], [self.set_("fallen", 2), self.set_("down", 0)])
        self.sys([], [self.put("raise", "Subtract", 1)])
        F = [self.is_("phase", FIGHT), self.var("beat", "At least", 6)]
        first, pool, draw, last = order(d)
        for n, (m, end) in enumerate(zip(d["missions"], ends), 1):
            here = [self.is_("stage", n)]
            sweep = [f'Remove Unit("{who}", "{u}")' for u in missions.theirs(m) for who in (SYSTEM, PROPS)]
            if d["sight"]["mode"] == "now":
                sweep.append(f'Remove Unit At Location("{PROPS}", "Map Revealer", All, "s{n} zone")')
            clean = [f'Remove Unit("{TEAM}", "{u}")' for u in missions.ours(m)] + sweep \
                + [f'Set Resources("{TEAM}", Set To, 0, ore and gas)', "Set Countdown Timer(Set To, 0)"]
            move(F + here + end, clean + [self.set_("phase", PICK), self.put("step", "Add", 1), *([f'Set Switch("Switch{DONE + n}", set)'] if n in pool else [])])
            gone = [f'Bring("{TEAM}", "{u}", "Anywhere", At most, 0)' for u in missions.forms(m)]
            if self.revive and self.revive["lives"]:      # 목숨이 남았으면 모두 죽어도 살아나길 기다린다
                gone.append(self.is_("lives", 0))
            fails = [(gone, 1)] + ([(["Countdown Timer(At most, 0)", self.var("beat", "At least", 24)], 2)] if self.timed(m) else [])
            for why, code in fails:
                if self.retry:               # 이 섬을 비우고 다시 들어온다
                    move(F + here + why + [self.var("tries", "At least", 1)],
                         clean + [self.set_("phase", AGAIN), self.set_("why", code), self.set_("wait", 49), *([self.put("tries", "Subtract", 1)] if self.retry < 20 else [])])
                move(F + here + why, [self.set_("phase", DEAD), self.set_("why", code), self.set_("wait", 49)])
            move([self.is_("phase", HOLD), self.is_("wait", 0)] + here,
                 [self.set_("phase", FIGHT), self.set_("beat", 0), f'Set Invincibility("{TEAM}", "Men", "s{n} zone", disabled)']
                 + ([f'Set Countdown Timer(Set To, {m["limit"]})'] if m.get("limit") else []))
            self.sys([self.is_("phase", HOLD)] + here, [f'Move Unit("{TEAM}", "Men", All, "s{n} zone", "s{n} start")',
                                                              f'Set Invincibility("{TEAM}", "Men", "s{n} zone", enabled)'])
        move([self.is_("phase", DEAD), self.is_("wait", 0)], [self.set_("phase", LOST)])
        if self.retry:
            move([self.is_("phase", AGAIN), self.is_("wait", 0)], [self.set_("phase", ENTER)])
        # 다음 섬. 고정한 차례는 그대로, 섞는 차례는 아직 안 한 섬이 나올 때까지 바퀴마다 제비를 뽑는다
        total, bits = length(d), max(1, (len(pool) - 1).bit_length()) if pool else 0
        move([self.is_("phase", PICK), self.var("step", "At least", total)], [self.set_("phase", WON), self.set_("wait", 49)])
        for k, n in [*enumerate(first), *enumerate(last, len(first) + draw)]:
            move([self.is_("phase", PICK), self.is_("step", k)], [self.set_("stage", n), self.set_("phase", ENTER)])
        if pool:
            self.sys([self.is_("phase", PICK)], self.shuffle(bits))
            for k, n in enumerate(pool):
                move([self.is_("phase", PICK), self.var("step", "At least", len(first)), *self.pick(bits, k), f'Switch("Switch{DONE + n}", not set)'],
                     [self.set_("stage", n), self.set_("phase", ENTER)])
        move([self.is_("phase", ENTER)], [self.set_("phase", COUNT), self.set_("party", 0)])
        move([self.is_("phase", COUNT)], [self.set_("phase", SPAWN)])
        move([self.is_("phase", SPAWN)], [self.set_("phase", HOLD), self.set_("wait", d["hold_ticks"]), self.set_("beat", 0)]
             + [self.set_(v, 0) for v in ("m1", "m2", "m3", "ai", "blast", "raise", "fallen")]
             + ([self.set_("lives", self.revive["lives"])] if self.revive and self.revive.get("refill") else []))
        move([self.is_("phase", INTRO), self.var("beat", "At least", d["intro_ticks"])], [self.set_("phase", PICK)])
        self.sys([self.var("beat", "At most", 60000)], [self.put("beat", "Add", 1)])
        self.sys([], [self.put("wait", "Subtract", 1), self.set_("lock", 0)])


# --- 얹는 트리거 ---

def names(d: dict) -> dict:
    """얹는 트리거 글에서 쓰는 이름표."""
    out = {k: f'"{SYSTEM}", "{v}"' for k, v in VARS.items()}
    out.update({k: str(v) for k, v in PHASES.items()})
    for i, m in enumerate(d["missions"], 1):
        out["stage:" + m["id"]] = str(i)
        out.update({f'unit:{m["id"]}.{r}': f'"{u}"' for r, u in m["units"].items() if isinstance(u, str)})
        out[f'at:{m["id"]}'] = f"s{i}"
    out.update({f"unit:{r}": f'"{u}"' for r, u in d.get("room", {}).get("units", {}).items()})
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
