"""한 판의 흐름을 트리거 글로 옮긴다. 방마다 하는 일은 kinds.py 에 있다.

로비에서 방식을 고름 → 방에 들어섬 → 빈 칸에 한 명씩 들어가 시험을 봄 → 깬 사람은 문 너머에서 기다림 → 모두 깨면 문이 열림 → 다음 방.
칸에서 실패하면 말이 죽는다. 되살아나는지는 고른 방식이 정한다.

한 바퀴(약 0.084초)는 사람 → P8 차례로 돈다. 단계는 P8 의 맨 뒤에서만 바뀌므로 어느 트리거든 단계 값을 꼭 한 바퀴씩 본다.
"""
from __future__ import annotations

SYSTEM, TEAM, ME, NOBODY = "Player 8", "Force 1", "Current Player", "Player 12"
SEP = "\n\n//-----------------------------------------------------------------//\n\n"
TICK = 2 / 23.81                             # 한 바퀴의 초
CLOCK = 8                                    # 화면 시계 1 이 줄어드는 데 걸리는 바퀴
LOBBY, ENTER, PLAY, CLEAR, WON, LOST = range(6)
LIVES, ONE, COIN = 1, 2, 3                   # 방식: 목숨제, 한 명만 살아 있으면 됨, 아무도 안 죽기
MODES = {"lives": LIVES, "one": ONE, "coin": COIN}
TIME, WIPED, FELL = 1, 2, 3                  # 모두 진 까닭
FALLEN = 9                                   # 사람의 in 값. 말이 죽어 되살아나기를 기다린다
BOOTHS = 7
FULL = 1                                     # Create Unit with Properties 의 번호: 마나 가득. 맵의 프리셋 자리는 하나 적은 0 이다

# 값을 담는 칸. 이 맵에 나올 일이 없는 유닛의 죽은 수다. 
# 아무도 없는 자리, 나가거나 진 자리, P9~P12 의 죽은 수는 게임이 안 바꾼다. 그래서 두 곳에만 적는다.
#   P8: 모두가 함께 보는 값과, 칸(부스)이 비었는지. 칸마다 다른 유닛을 쓴다(busy1, busy2 …)
#   Current Player: 그 사람의 값. 칸 안에서 재는 것도 들어간 사람의 것이라 여기다. 들어갈 때 비운다
SHARED = {"stage": "Psi Disrupter", "phase": "Protoss Temple", "wait": "Power Generator", "beat": "Overmind Cocoon", "here": "Ion Cannon",
          "done": "Stasis Cell/Prison", "mode": "Zerg Overmind", "why": "Warp Gate", "open": "Xel'Naga Temple", "hold": "Zerg Overmind (With Shell)",
          "inside": "Khaydarin Crystal Formation", "pick": "Norad II (Crashed)", "cycle": "Zerg Cerebrate Daggoth", "news": "Floor Missile Trap"}
BOOTH = {"busy": ("Terran Command Center", "Terran Factory", "Terran Starport", "Terran Science Facility", "Terran Engineering Bay", "Terran Armory", "Terran Missile Turret"),
         "pulse": ("Protoss Nexus", "Protoss Robotics Facility", "Protoss Observatory", "Protoss Forge", "Protoss Fleet Beacon", "Protoss Citadel of Adun", "Protoss Arbiter Tribunal")}
OWN = {"in": "Zerg Extractor", "ok": "Zerg Evolution Chamber", "clock": "Zerg Ultralisk Cavern", "sec": "Zerg Queen's Nest",
       "step": "Zerg Greater Spire", "aux": "Zerg Spawning Pool", "cyc": "Zerg Hydralisk Den"}
SPARE = ("Floor Gun Trap", "Left Wall Missile Trap", "Left Wall Flame Trap", "Right Wall Missile Trap", "Right Wall Flame Trap")
VARS = {**SHARED, **{f"{k}{b}": u for k, us in BOOTH.items() for b, u in enumerate(us, 1)}, **OWN}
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


# --- 조건과 동작의 짧은 말 ---

def var(name, how, n, who=SYSTEM):
    return f'Deaths("{who}", "{VARS[name]}", {how}, {n})'


def put(name, how, n, who=SYSTEM):
    return f'Set Deaths("{who}", "{VARS[name]}", {how}, {n})'


def is_(name, n, who=SYSTEM):
    return var(name, "Exactly", n, who)


def set_(name, n, who=SYSTEM):
    return put(name, "Set To", n, who)


def bring(who, unit, where, how="At least", n=1):
    return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'


def none(who, unit, where="Anywhere"):
    return bring(who, unit, where, "At most", 0)


def make(who, unit, where, n=1):
    return f'Create Unit("{who}", "{unit}", {n}, "{where}")'


def born(who, unit, where, slot):
    """속성을 붙여 만든다. slot 은 FULL."""
    return f'Create Unit with Properties("{who}", "{unit}", 1, "{where}", {slot})'


def take(who, unit, where, n="All"):
    return f'Remove Unit At Location("{who}", "{unit}", {n}, "{where}")'


def slay(who, unit, where, n="All"):
    return f'Kill Unit At Location("{who}", "{unit}", {n}, "{where}")'


def move(who, unit, frm, to, n="All"):
    return f'Move Unit("{who}", "{unit}", {n}, "{frm}", "{to}")'


def order(who, unit, frm, to, how="move"):
    return f'Order("{who}", "{unit}", "{frm}", "{to}", {how})'


def gas(how, n):
    return f'Set Resources("{ME}", {how}, {n}, gas)'


def ore(how, n):
    return f'Set Resources("{ME}", {how}, {n}, ore)'


class Rules:
    """설계 하나의 트리거를 모은다. kinds.py 의 방들이 people·system 에 얹는다."""

    def __init__(self, design: dict, say):
        self.d, self.say = design, say
        self.n = design["players"]
        self.people = [f"Player {i}" for i in range(1, self.n + 1)]
        self.runner = design["runner"]
        self.human, self.system = [], []

    def folk(self, conds, acts, **kw):
        self.human.append(trig(self.people, conds, acts, **kw))

    def sys(self, conds, acts, **kw):
        self.system.append(trig([SYSTEM], conds, acts, **kw))

    def text(self, key, room=None):
        return f'Display Text Message(Always Display, "{esc(self.say(key, room))}")'

    def wav(self, key):
        return f'Play WAV("sound\\\\Misc\\\\{self.d["sounds"][key]}.wav", 0)'

    def scale(self, value):
        return scale(value, self.n)

    @staticmethod
    def dice(bits):
        return [f'Set Switch("Switch{i}", randomize)' for i in range(1, bits + 1)]

    @staticmethod
    def face(bits, k):
        return [f'Switch("Switch{i + 1}", {"set" if k >> i & 1 else "not set"})' for i in range(bits)]

    # --- 전체 ---
    def build(self, extra: str = "") -> str:
        import kinds
        d, R = self.d, self.runner
        for p in self.people:                # 처음 한 번
            self.human.append(trig([p], [], [f'Set Alliance Status("{q}", Allied Victory)' for q in self.people if q != p]
                                   + [f'Set Mission Objectives("{esc(self.say("objectives"))}")', self.text("intro"), 'Center View("lobby start")',
                                      f'Set Alliance Status("{SYSTEM}", Ally)', "Leaderboard Computer Players(disabled)"], keep=False))
        self.sys([], [f'Set Alliance Status("{q}", Ally)' for q in self.people], keep=False)
        # 말은 늘 무적이다. 무기가 있는 말로 남의 말을 못 죽이게 한다. Kill Unit 은 무적도 죽인다.
        # splash-cli preset 은 무적의 유효 표시를 안 켜서(실제 맵은 모두 켠다) 프리셋으로 주지 않는다
        self.folk([], [put("here", "Add", 1), f'Set Invincibility("{ME}", "{R}", "Anywhere", enabled)'])
        self.folk([is_("phase", LOBBY), none(ME, R)], [make(ME, R, "lobby start")])
        for n, room in enumerate(d["rooms"], 1):
            self.enter(n, room, kinds)
            kinds.KINDS[room["kind"]](self, n, room).build()
        self.falls()
        self.ends()
        self.folk([is_("phase", PLAY), is_("ok", 1, ME)], [put("done", "Add", 1)])
        if extra.strip():
            self.system.append(fill(extra, d).strip())
        self.flow(kinds)
        hyper = trig([SYSTEM], [], ["Wait(0)"] * 63)
        return SEP.join(self.human + self.system + [hyper] * 3) + "\n"

    def enter(self, n, room, kinds):
        """방에 들어설 때 사람마다 값을 비우고 할 일을 듣는다. 첫 방은 로비에서 옮겨 온다."""
        here = [is_("phase", ENTER), is_("stage", n)]
        foe = kinds.KINDS[room["kind"]].hostile
        self.folk(here, [set_("ok", 0, ME), f'Set Alliance Status("{SYSTEM}", {"Enemy" if foe else "Ally"})', ore("Set To", 0), gas("Set To", 0)]
                  + ([move(ME, self.runner, "Anywhere", "r1 back")] if n == 1 else [])
                  + [self.text("stage", room), self.wav("enter"), f'Center View("r{n} back")'])
        self.sys(here, [f'Set Alliance Status("{p}", {"Enemy" if foe else "Ally"})' for p in self.people]
                 + ([slay(SYSTEM, self.d["gate"], f"r{n} gate")] if n > 1 else []))
        if n > 1:                            # 앞 방을 먼저 깬 사람은 문 앞에서 기다린다
            self.folk([is_("phase", PLAY), is_("stage", n - 1), bring(ME, self.runner, f"r{n} gate")], [move(ME, self.runner, f"r{n} gate", f"r{n} entry")])

    def falls(self):
        """말이 죽었을 때. 목숨은 한 번만 깎고, 자리가 없어 못 나오면 다음 바퀴에 다시 해 본다."""
        R, live = self.runner, [var("phase", "At least", ENTER), var("phase", "At most", CLEAR)]
        gone = live + [none(ME, R), var("in", "At most", FALLEN - 1, ME)]
        down = [set_("in", FALLEN, ME), ore("Set To", 0), gas("Set To", 0)]
        self.folk(gone + [is_("mode", LIVES), f'Score("{ME}", Custom, At least, 2)'],
                  down + [f'Set Score("{ME}", Subtract, 1, Custom)', self.text("life"), self.wav("fail")])
        self.folk(gone + [is_("mode", LIVES), f'Score("{ME}", Custom, At most, 1)'],
                  down + [f'Set Score("{ME}", Set To, 0, Custom)', self.text("out"), self.wav("lose"), "Defeat()"], keep=False)
        self.folk(gone + [is_("mode", ONE)], down + [f'Set Score("{ME}", Add, 1, Custom)', self.wav("fail")])
        self.folk(gone + [is_("mode", COIN)], down + [set_("why", FELL)])
        back = live + [is_("in", FALLEN, ME), none(ME, R)]
        for n in range(1, len(self.d["rooms"]) + 1):
            for mode, more in ((LIVES, []), (ONE, [bring(TEAM, R, "Anywhere")])):
                self.folk(back + [is_("stage", n), is_("mode", mode)] + more, [make(ME, R, f"r{n} back"), f'Center View("r{n} back")'])
        self.folk([is_("in", FALLEN, ME), bring(ME, R, "Anywhere")], [set_("in", 0, ME)])

    def ends(self):
        self.folk([is_("phase", CLEAR), is_("wait", 30)], [self.text("clear"), self.wav("clear")])
        self.folk([is_("phase", WON), is_("wait", 60)], [self.text("won"), self.wav("win"), 'Center View("goal")'])
        self.folk([is_("phase", WON), is_("wait", 0)], ["Victory()"], keep=False)
        for why, key in ((TIME, "timeout"), (WIPED, "wiped"), (FELL, "fell")):
            self.folk([is_("phase", LOST), is_("wait", 48), is_("why", why)], [self.text(key), self.wav("lose")])
        self.folk([is_("phase", LOST), is_("wait", 0)], ["Defeat()"], keep=False)

    def flow(self, kinds):
        """단계 넘김. 넘어갈 단계의 트리거보다 뒤에 적어, 사람들이 모든 단계를 꼭 한 바퀴씩 보게 한다."""
        d, R, last = self.d, self.runner, len(self.d["rooms"])
        # 도중에 나간 사람의 말은 중립으로 남는다
        self.sys([bring(NOBODY, R, "Anywhere")], [f'Remove Unit("{NOBODY}", "{R}")'])
        play = [is_("phase", PLAY)]
        # 같은 바퀴에 끝나면 깬 것이 먼저다
        for k in range(1, self.n + 1):
            self.sys(play + [is_("here", k), is_("done", k)], [set_("phase", CLEAR), set_("wait", 31)])
        bad = [set_("phase", LOST), set_("wait", 49)]
        self.sys(play + ["Countdown Timer(At most, 0)", var("beat", "At least", 24)], bad + [set_("why", TIME)])
        self.sys(play + [is_("mode", ONE), none(TEAM, R), var("here", "At least", 1)], bad + [set_("why", WIPED)])
        self.sys(play + [is_("why", FELL)], bad)
        self.sys([is_("phase", ENTER)], [set_("phase", PLAY)] + [set_(v, 0) for v in ("open", "hold", "pick", "cycle")]
                 + [set_(f"{v}{b}", 0) for b in range(1, BOOTHS + 1) for v in BOOTH])
        # ENTER 를 PLAY 로 넘기는 것보다 뒤에 적는다. 앞에 적으면 같은 바퀴에 두 번 넘어가 사람들이 ENTER 를 못 본다
        self.sys([is_("phase", CLEAR), is_("wait", 0), is_("stage", last)], [set_("phase", WON), set_("wait", 61)])
        self.sys([is_("phase", CLEAR), is_("wait", 0)], [put("stage", "Add", 1), set_("phase", ENTER)])
        # 로비: 절반 넘게 한 발판에 서면 시작한다
        clock, lives = self.scale(d["clock"]), self.scale(d["lives"])
        for key, mode in MODES.items():
            score = {LIVES: lives, ONE: [0] * self.n, COIN: [0] * self.n}[mode]
            board = f'Leader Board Control("{esc(self.say("board_coin"))}", "{R}")' if mode == COIN else \
                f'Leader Board Points("{esc(self.say("board_" + key))}", Custom)'
            for k in range(1, self.n + 1):
                self.sys([is_("phase", LOBBY), var("beat", "At least", 24), is_("here", k), bring(TEAM, R, f"lobby {key}", "At least", k // 2 + 1)],
                         [set_("mode", mode), set_("stage", 1), set_("phase", ENTER), set_("beat", 0), f"Set Countdown Timer(Set To, {clock[k - 1]})",
                          f'Set Score("{TEAM}", Set To, {score[k - 1]}, Custom)', board])
        self.sys([var("beat", "At most", 60000)], [put("beat", "Add", 1)])
        self.sys([], [put("wait", "Subtract", 1), set_("here", 0), set_("done", 0), set_("inside", 0)])


# --- 얹는 트리거 ---

def names(d: dict) -> dict:
    """얹는 트리거 글에서 {{이름}} 으로 쓰는 것."""
    out = {k: f'"{SYSTEM}", "{v}"' for k, v in SHARED.items()}
    out.update(LOBBY="0", ENTER="1", PLAY="2", CLEAR="3", runner=f'"{d["runner"]}"', SYSTEM=f'"{SYSTEM}"', TEAM=f'"{TEAM}"')
    for i, m in enumerate(d["rooms"], 1):
        out["stage:" + m["id"]] = str(i)
        out["at:" + m["id"]] = f"r{i}"
        out.update({f'unit:{m["id"]}.{r}': f'"{u}"' for r, u in m["units"].items() if isinstance(u, str)})
    out.update({f"spare{i}": f'"{SYSTEM}", "{u}"' for i, u in enumerate(SPARE, 1)})
    out.update(people=",".join(f'"Player {i}"' for i in range(1, d["players"] + 1)))
    return out


def fill(extra: str, d: dict) -> str:
    import re
    table = names(d)

    def one(m):
        if m[1] not in table:
            raise ValueError(f"얹는 트리거에 모르는 이름이 있습니다: {{{{{m[1]}}}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
        return table[m[1]]
    text = re.sub(r"\{\{([^{}]+)\}\}", one, extra)
    for lost in re.finditer(r'(Set Deaths|Create Unit(?: with Properties)?)\(\s*"?(Player \d+)', text):
        if lost[2] != SYSTEM:
            raise ValueError(f"얹는 트리거의 {lost[1]} 가 {lost[2]} 에게 겁니다. 그 자리가 비었거나 나갔으면, 그리고 P9~P12 면 늘 게임이 무시합니다. {SYSTEM} 이나 {ME} 로 하세요")
    return text
