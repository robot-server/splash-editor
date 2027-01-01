"""방 아홉 종류. 종류마다 정할 것(FIELDS), 자리, 트리거를 적었다. 수와 자리는 모두 설계에서 온다.

칸(부스)이 있는 방은 한 칸에 한 명씩 들어간다. 들어간 사람의 말은 문 발판 위에 서 있고, 떨어진 곳에 있는 시험장에서 받은 유닛을 다룬다.
성공하면 다음 방 문 앞으로 옮겨지고, 실패하면 말이 죽는다. bays, mine, sync, raid 는 모두가 함께 푼다. 어느 종류든 몇 번째 방에나 쓸 수 있다.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import rules  # noqa: E402
import unit_facts  # noqa: E402
from rules import CLEAR, FALLEN, ME, NOBODY, PLAY, SYSTEM, TEAM, born, bring, gas, give, is_, make, move, none, order, ore, put, set_, slay, take, var

SIEGED = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}
# 생산 건물마다: 만들 수 있는 유닛, 유닛마다 사람이 미리 가져야 하는 건물, 인구를 주는 것, 떠오를 수 있나, 파일런이 있어야 하나, 크기
# 머신샵이나 컨트롤 타워가 붙어야 나오는 유닛(시즈탱크, 드랍십, 베슬, 배틀크루저, 발키리)은 뺐다. 트리거로는 애드온을 못 붙인다
BROOD = {"Zerg Drone": [], "Zerg Overlord": [], "Zerg Zergling": ["Zerg Spawning Pool"], "Zerg Hydralisk": ["Zerg Hydralisk Den"], "Zerg Mutalisk": ["Zerg Spire"], "Zerg Scourge": ["Zerg Spire"],
         "Zerg Queen": ["Zerg Queen's Nest"], "Zerg Ultralisk": ["Zerg Ultralisk Cavern"], "Zerg Defiler": ["Zerg Defiler Mound"]}
MAKERS = {
    "Terran Barracks": ({"Terran Marine": [], "Terran Firebat": ["Terran Academy"], "Terran Medic": ["Terran Academy"],
                         "Terran Ghost": ["Terran Academy", "Terran Covert Ops"]}, "Terran Supply Depot", True, False, (4, 3)),
    "Protoss Gateway": ({"Protoss Zealot": [], "Protoss Dragoon": ["Protoss Cybernetics Core"], "Protoss High Templar": ["Protoss Templar Archives"],
                         "Protoss Dark Templar": ["Protoss Templar Archives"]}, "Protoss Pylon", False, True, (4, 3)),
    "Terran Factory": ({"Terran Vulture": [], "Terran Goliath": ["Terran Armory"]}, "Terran Supply Depot", True, False, (4, 3)),
    "Terran Starport": ({"Terran Wraith": []}, "Terran Supply Depot", True, False, (4, 3)),
    "Protoss Stargate": ({"Protoss Scout": [], "Protoss Corsair": [], "Protoss Carrier": ["Protoss Fleet Beacon"], "Protoss Arbiter": ["Protoss Arbiter Tribunal"]}, "Protoss Pylon", False, True, (4, 3)),
    "Protoss Robotics Facility": ({"Protoss Shuttle": [], "Protoss Reaver": ["Protoss Robotics Support Bay"], "Protoss Observer": ["Protoss Observatory"]}, "Protoss Pylon", False, True, (3, 2)),
    "Zerg Hatchery": (BROOD, "Zerg Overlord", False, False, (4, 3)), "Zerg Lair": (BROOD, "Zerg Overlord", False, False, (4, 3)), "Zerg Hive": (BROOD, "Zerg Overlord", False, False, (4, 3)),
}
NESTS = ("Zerg Hatchery", "Zerg Lair", "Zerg Hive")      # 라바에서 뽑는 건물
TWINS = ("Zerg Zergling", "Zerg Scourge")                # 알 하나에서 둘이 나온다
KEYS = {"Terran Marine": "M", "Terran Firebat": "F", "Terran Medic": "C", "Terran Ghost": "G", "Protoss Zealot": "Z", "Protoss Dragoon": "D",
        "Protoss High Templar": "T", "Protoss Scout": "S", "Protoss Corsair": "O", "Terran Vulture": "V", "Terran Goliath": "G", "Terran Wraith": "W",
        "Protoss Dark Templar": "K", "Protoss Carrier": "C", "Protoss Arbiter": "B", "Protoss Shuttle": "S", "Protoss Reaver": "V", "Protoss Observer": "O",
        "Zerg Drone": "D", "Zerg Overlord": "V", "Zerg Zergling": "Z", "Zerg Hydralisk": "H", "Zerg Mutalisk": "M", "Zerg Scourge": "S", "Zerg Queen": "Q", "Zerg Ultralisk": "U", "Zerg Defiler": "F"}
LURKER = "Zerg Lurker"
# 떠서 다녀 마인이 안 달려드는 유닛(설치본 units.dat)
HOVER = ("Terran Vulture", "Jim Raynor (Vulture)", "Terran SCV", "Zerg Drone", "Protoss Probe", "Protoss Archon", "Tassadar/Zeratul (Archon)", "Protoss Dark Archon")

# 칸: (꼴, 뜻, 가장 작은 값, 가장 큰 값). 꼴은 form.py 의 TYPES 에 있다.
PICK = ("pick", "order 면 적은 차례대로 되풀이해 외울 수 있고, random 이면 무작위", None, None)
WAVES = ("waves", '언제 어디서 무엇이 나오나. {"at": 시작하고 몇 바퀴 뒤 또는 "clear"(앞 물결을 다 잡으면), "foes": [[몇째 foe, 몇째 den, 수]...]}', 1, 12)
GROW = 50                                    # 다 같이 싸우는 방에서 한 사람이 늘 때마다 더 나오는 적(%)
MINE, MINE_T = "Spider Mine", "Vulture Spider Mine"      # 같은 유닛이다. 유닛 설정과 트리거가 부르는 이름이 다르다
WIDE = 3                                     # 마인이 적을 알아채는 거리(타일)
ONE_ROOM = {"doors": ("spots", "문 발판. 한 칸에 하나", 1, 7), "booths": ("origins", "시험장이 놓일 곳. doors 와 같은 수", 1, 7)}


def box(p, w, h=None):
    """p 를 가운데로 하는 타일 상자."""
    h = h or w
    return p[0] - w / 2 + .5, p[1] - h / 2 + .5, w, h


def several(v):
    return v if isinstance(v, list) else [v]


def cloaked(u: str) -> bool:
    """늘 숨어 있나."""
    return bool(unit_facts.table()[u]["permanent_cloak"])


def hidden(m: dict) -> bool:
    """이 방의 P8 유닛 가운데 탐지가 없으면 안 보이거나 못 때리는 것이 있나."""
    roles = {"order": ("types",), "pick": ("target", "decoy"), "gun": ("foe",), "kite": ("foe",), "raid": ("foe",)}.get(m["kind"], ())
    return any(u == LURKER and m["kind"] in ("kite", "raid") or cloaked(u) or u == "Protoss Arbiter" and m["kind"] == "order" for k in roles for u in several(m["units"][k]))


def stack(m: dict) -> int:
    """라바에서 뽑는 방에 겹쳐 두는 둥지의 수. 하나에 라바가 셋까지 차고 14초에 하나씩 다시 나온다."""
    return m["count"] + 2


def squad(d: dict, m: dict, row: dict, people: int) -> list:
    """한 물결에 나오는 [foe, den, 수]. 인원 보정이 꺼졌으면 몇 명이든 가득 찬 때의 수다."""
    n = people if d.get("headcount", True) else d["players"]
    out = [[f, den, rules.crowd(k, n, d["players"], m.get("grow", GROW))] for f, den, k in row["foes"]]
    return [x for x in out if x[2]]


class Kind:
    hostile = False          # P8 이 이 방에서 적인가. 아니면 동맹이라 A 를 누르고 클릭해야 때린다
    booth = True             # 한 칸에 한 명씩 들어가나. 아니면 모두가 함께 푼다
    leaves = ()              # 사람에게 준 유닛의 역할. 끝나면 치운다
    foes = ()                # P8 이 내놓는 유닛의 역할
    OPTIONAL = ()
    SPARE_ROLES = ()         # 안 적어도 되는 역할
    shared = False           # 한 칸에 여럿이 함께 들어가나

    @staticmethod
    def hub(m) -> dict:
        """시험장이 아니라 방에 두는 자리."""
        return {}

    def __init__(self, R: rules.Rules, n: int, room: dict):
        self.R, self.n, self.room, self.u = R, n, room, room["units"]
        self.m = {**room, **room.get("arena", {})}
        self.play = [is_("phase", PLAY), is_("stage", n)]
        self.next = f"r{n + 1} entry" if n < len(R.d["rooms"]) else "goal"
        self.booths = range(1, len(room.get("doors", [])) + 1)

    # --- 칸 안에서 쓰는 말 ---
    def at(self, b, spot):
        return f"r{self.n}b{b} {spot}"

    def me(self, b):
        """이 칸에 들어간 사람만 돈다."""
        return self.play + [is_("in", b, ME)]

    # busy 와 pulse 는 칸마다 P8 에, 나머지는 칸에 들어간 사람에게 적는다. Player <칸 번호> 에 적으면 그 자리가 비었을 때 게임이 무시한다
    @staticmethod
    def v(b, name, how, n):
        return var(f"{name}{b}", how, n) if name in rules.BOOTH else var(name, how, n, ME)

    @staticmethod
    def s(b, name, n, how="Set To"):
        return put(f"{name}{b}", how, n) if name in rules.BOOTH else put(name, how, n, ME)

    def mine(self):
        out = [u for r in self.leaves for u in several(self.u[r])]
        return out + [SIEGED[u] for u in out if u in SIEGED]

    def theirs(self):
        return [u for r in self.foes if r in self.u for u in several(self.u[r])]

    def look(self, where):
        """숨은 적이 있으면 사람에게 탐지 유닛을 하나 준다."""
        eye = self.R.eye
        return [make(ME, eye, where), f'Set Invincibility("{ME}", "{eye}", "{where}", enabled)'] if hidden(self.room) else []

    def blind(self, who=ME):
        return [f'Remove Unit("{who}", "{self.R.eye}")'] if hidden(self.room) else []

    def clean(self, b, who=ME):
        arena = self.at(b, "arena")
        return self.blind(who) + [take(who, u, arena) for u in self.mine()] + [take(SYSTEM, u, arena) for u in self.theirs()] + [self.s(b, "busy", 0)]

    def done(self, b):
        """깼다."""
        return self.clean(b) + [set_("in", 0, ME), set_("ok", 1, ME), set_("won", 1, ME), move(ME, self.R.runner, "Anywhere", self.next), ore("Set To", 0), gas("Set To", 0),
                                f'Center View("{self.next}")', self.R.text("pass"), self.R.wav("pass")]

    def fail(self, b):
        return self.clean(b) + [set_("in", 0, ME), f'Kill Unit("{ME}", "{self.R.runner}")', self.R.text("fail", self.room)]

    def limit(self):
        return self.m.get("limit", 0)

    def pick(self, b, when, choices):
        self.choose(self.R.folk, when, choices, lambda k, how, n: self.v(b, k, how, n), lambda k, n, how="Set To": self.s(b, k, n, how))

    def choose(self, run, when, choices, v, s):
        """choices 가운데 하나를 고른다. 차례대로면 step 이 몇째인지 세고, 무작위면 자리보다 큰 눈이 나왔을 때 다음 바퀴에 다시 굴린다. 고른 뒤에는 when 이 거짓이 되어야 한다."""
        k = len(choices)
        for i, acts in enumerate(choices):
            if self.m["pick"] == "order":
                run(when + [v("step", "Exactly", i)], acts + [s("step", (i + 1) % k)])
            else:
                run(when + self.R.face((k - 1).bit_length(), i), acts)

    def build(self):
        R, runner = self.R, self.R.runner
        for b in self.booths:
            door = f"r{self.n} door{b}"
            # 들어간다. 먼저 돈 사람이 칸을 잡으면 다음 사람은 같은 바퀴에 막힌다
            R.folk(self.play + [self.v(b, "busy", "Exactly", 0)] * (not self.shared) + [is_("in", 0, ME), is_("ok", 0, ME), bring(ME, runner, door)],
                   [set_("in", b, ME), put("tries", "Add", 1, ME)] + [self.s(b, "busy", 1), self.s(b, "pulse", 3)] * (not self.shared) + [self.s(b, k, 0) for k in ("clock", "sec", "step", "aux", "cyc")]
                   + [ore("Set To", 0), gas("Set To", self.limit() // 12)] + self.begin(b) + [f'Center View("{self.view(b)}")', R.text("start", self.room), R.wav("enter")])
            if not self.shared:
                R.folk(self.play + [self.v(b, "busy", "At least", 1), var("in", "At most", 0, ME), bring(ME, runner, door)],
                       [move(ME, runner, door, f"r{self.n} back"), R.text("busy")])
            R.folk(self.me(b), [self.s(b, "pulse", 3), self.s(b, "clock", 1, "Add"), self.s(b, "sec", 1, "Add")])
            if self.limit():
                R.folk(self.me(b) + [self.v(b, "sec", "At least", 12)], [self.s(b, "sec", 0), gas("Subtract", 1)])
            if self.leaves:                  # 말은 문 발판에 서서 "이 칸은 하고 있음" 을 보여 준다
                R.folk(self.me(b) + [none(ME, runner, door)], [move(ME, runner, "Anywhere", door)])
            self.rules(b)
            for u in dict.fromkeys(self.mine()) if self.hostile else []:
                if u in unit_facts.AMMO:
                    R.folk(self.me(b), [rules.load(ME, u, self.at(b, "arena"))])
            if self.limit():
                R.folk(self.me(b) + [self.v(b, "clock", "At least", self.limit())], self.done(b) if self.m.get("win") == "hold" else self.fail(b))
            # 하던 사람이 나가면 칸을 비운다
            R.sys(self.play + [self.v(b, "busy", "At least", 1), self.v(b, "pulse", "At most", 0)],
                  self.clean(b, NOBODY) + [take(TEAM, u, self.at(b, "arena")) for u in self.mine()])
            R.sys(self.play, [self.s(b, "pulse", 1, "Subtract")])

    def view(self, b):
        return self.at(b, "post")

    def begin(self, b):
        return []

    def rules(self, b):
        pass


class Bays(Kind):
    """피하기. 저마다 다른 자리를 맡아, 모두 한순간에 서 있으면 끝난다. 날아드는 것이 오면 비켰다가 돌아온다."""
    booth = False
    foes = ("raider",)
    ROLES = {"raider": ("flyer", "자리로 날아드는 것. 빠를수록 급하다")}
    FIELDS = {"bays": ("spots", "서야 하는 자리. 사람 수만큼 앞에서부터 쓴다. 어려운(먼) 자리를 앞에 적는다", 1, 7), "nest": ("spot", "날아드는 것이 나오는 곳", None, None),
              "period": ("int", "몇 바퀴마다 한 마리", 3, 90), "need": ("int", "빼면 모두 서 있는 그 순간 끝난다(원본). 적으면 모두 서 있던 바퀴를 이만큼 모아야 끝난다", 2, 400)}
    OPTIONAL = ("need",)

    @staticmethod
    def boxes(m, w=0):
        return {**{f"bay{i}": box(p, 2) for i, p in enumerate(m["bays"], 1)}, "nest": box(m["nest"], 2)}

    def build(self):
        R, m, runner, n = self.R, self.m, self.R.runner, self.R.n
        nest, raider = f"r{self.n} nest", self.u["raider"]
        bay = lambda i: f"r{self.n} bay{i}"
        gap, need = m["period"], m.get("need", 1)
        for k in range(1, n + 1):
            here = self.play + [is_("here", k)]
            full = here + [bring(TEAM, runner, bay(i)) for i in range(1, k + 1)]
            R.sys(full, [put("hold", "Add", 1)] + [f'Set Resources("{TEAM}", Add, 1, gas)'] * ("need" in m))
            R.sys(here + [var("hold", "At least", need)], [set_("open", 1)])
            R.sys(here + [var("cycle", "At least", gap)], [set_("cycle", 0), set_("pick", 99)])
        R.sys(self.play, [put("cycle", "Add", 1)] + R.dice(3))
        for v in range(8):                   # 여덟 가운데 하나를 뽑고, 사람 수보다 크면 그만큼 뺀다
            R.sys(self.play + [is_("pick", 99)] + R.face(3, v), [set_("pick", v + 1)])
        for k in range(1, n + 1):
            for _ in range((8 - 1) // k):
                R.sys(self.play + [is_("here", k), var("pick", "At least", k + 1)], [put("pick", "Subtract", k)])
        for i in range(1, len(m["bays"]) + 1):
            R.sys(self.play + [is_("pick", i), is_("open", 0)], [set_("pick", 0), make(SYSTEM, raider, nest), order(SYSTEM, raider, nest, bay(i))])
            R.sys(self.play + [bring(SYSTEM, raider, bay(i))], [slay(TEAM, runner, bay(i)), slay(SYSTEM, raider, bay(i))])
            R.sys(self.play + [var("here", "At least", i), none(SYSTEM, self.R.d["mark"], bay(i))], [make(SYSTEM, self.R.d["mark"], bay(i))])
            R.sys(self.play + [var("here", "At most", i - 1), bring(SYSTEM, self.R.d["mark"], bay(i))], [take(SYSTEM, self.R.d["mark"], bay(i))])
        R.folk(self.play + [is_("open", 1), is_("ok", 0, ME), bring(ME, runner, "Anywhere")],
               [set_("ok", 1, ME), set_("won", 1, ME), move(ME, runner, "Anywhere", self.next), gas("Set To", 0), f'Center View("{self.next}")', R.text("pass"), R.wav("pass")])
        R.sys(self.play + [is_("open", 1)], [f'Remove Unit("{SYSTEM}", "{raider}")', f'Remove Unit("{SYSTEM}", "{self.R.d["mark"]}")'])


class Order_(Kind):
    """뽑기. 전시된 유닛과 똑같이 생산 건물에서 뽑는다. 없는 것을 뽑거나, 시계 유닛이 끝에 닿으면 실패."""
    leaves = ("maker",)
    foes = ("types", "walker")
    ROLES = {"maker": ("maker", "생산 건물"), "types": ("types", "뽑을 유닛 1~4종. 생산 건물이 만들 수 있는 것"), "walker": ("mover", "걸어서 남은 시간을 보여 주는 유닛")}
    FIELDS = {**ONE_ROOM, "pad": ("spot", "생산 건물 자리(가운데)", None, None), "board": ("spot", "보고 따라 할 유닛이 서는 곳(가운데)", None, None),
              "walk": ("spots", "시계 유닛이 걷는 길의 처음과 끝", 2, 2),
              "mix": ("mix", '뽑을 유닛의 구성. "random" 이면 count 만큼 고르게 무작위, {유닛: 수} 면 늘 그대로', None, None), "count": ("int", "뽑을 유닛 수. mix 가 random 일 때만 적는다", 2, 20)}
    OPTIONAL = ("count",)

    @staticmethod
    def boxes(m, w=0):
        a, b = m["walk"]
        # 건물은 타일에 맞춰 선다. 가운데가 pad 의 오른쪽 모서리에 오게 4x3 상자를 준다
        return {"post": (m["pad"][0] - 1, m["pad"][1] - 1, 4, 3), "yard": box(m["pad"], 10, 8), "air": box(m["pad"], 12, 10), "board": box(m["board"], 9, 6), "from": box(a, 2), "to": box(b, 2)}

    def mine(self):
        return [self.u["maker"]] * (self.u["maker"] not in NESTS) + ["Zerg Egg"] * (self.u["maker"] in NESTS) + several(self.u["types"])

    def clean(self, b, who=ME):              # 둥지와 남은 라바는 P8 에게 돌려준다
        nest = self.u["maker"]
        return ([give(who, SYSTEM, u, self.at(b, "yard")) for u in (nest, "Zerg Larva")] if nest in NESTS else []) + super().clean(b, who)

    def begin(self, b):
        return self.look(self.at(b, "board"))

    def rules(self, b):
        R, m, u, live = self.R, self.m, self.u, self.v(b, "step", "Exactly", 1)
        board, yard = self.at(b, "board"), self.at(b, "yard")
        fill = self.me(b) + [self.v(b, "step", "Exactly", 0)]
        types = several(u["types"])
        faces = 2 if len(types) == 2 else 4
        pair = lambda t: 2 if t in TWINS else 1
        if isinstance(m["mix"], dict):
            R.folk(fill + [self.v(b, "aux", "Exactly", 0)], [make(SYSTEM, t, board, k) for t, k in m["mix"].items()] + [self.s(b, "aux", m["count"]), ore("Set To", m["count"])])
            faces = 0
        else:
            R.folk(fill, R.dice(2))
        for v in range(faces):               # 세 종류면 네 번째 눈은 다음 바퀴에 다시 굴린다
            if v < len(types):
                R.folk(fill + [self.v(b, "aux", "At most", m["count"] - 1)] + R.face(1 if faces == 2 else 2, v),
                       [make(SYSTEM, types[v], board, pair(types[v])), self.s(b, "aux", pair(types[v]), "Add"), ore("Add", pair(types[v]))])
        # 다 서면 건물을 준다. 그 전에 주면 아직 안 나온 유닛을 뽑아 억울하게 죽는다
        nest = u["maker"] in NESTS
        R.folk(fill + [self.v(b, "aux", "At least", m["count"])] + [bring(SYSTEM, "Zerg Larva", yard, "At least", min(m["count"], 20))] * nest,      # 라바가 다시 찰 때까지 시계도 안 간다
               [self.s(b, "step", 1)] + ([give(SYSTEM, ME, v, yard) for v in (u["maker"], "Zerg Larva")] if nest else [make(ME, u["maker"], self.at(b, "post"))]) + [make(SYSTEM, u["walker"], self.at(b, "from")),
                order(SYSTEM, u["walker"], self.at(b, "from"), self.at(b, "to")), R.wav("go")])
        now = self.me(b) + [live]
        R.folk(now + [none(SYSTEM, t, board) for t in types] + [self.v(b, "clock", "At least", 2)], self.done(b))
        for t in types:                      # 틀린 것부터 본다. 같은 바퀴에 지운 것을 다시 세지 않게 한다
            R.folk(now + [bring(ME, t, yard), none(SYSTEM, t, board)], self.fail(b))
        for t in types:
            R.folk(now + [bring(ME, t, yard), bring(SYSTEM, t, board)], [take(ME, t, yard, 1), take(SYSTEM, t, board, 1), ore("Subtract", 1)])
        R.folk(now + [bring(SYSTEM, u["walker"], self.at(b, "to"))], self.fail(b))
        if MAKERS[u["maker"]][2]:            # 건물을 띄우면 다른 데로 날아가 버린다
            R.folk(now + [bring(ME, u["maker"], self.at(b, "air"))], self.fail(b))


class Pick(Kind):
    """골라 쏘기. 여럿 가운데 진짜 하나만 쏜다. 정해진 시간 안에 여러 번 되풀이한다."""
    leaves = ("hero",)
    foes = ("target", "decoy")
    ROLES = {"hero": ("shooter", "쏘는 유닛. 사거리 4 이상, 옆으로 안 튀는 것"), "target": ("prey", "진짜"), "decoy": ("prey", "가짜. 진짜와 그림이 같으면 하나씩 눌러 봐야 한다")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "내 유닛이 서는 곳", None, None), "marks": ("spots", "진짜와 가짜가 서는 곳", 3, 8),
              "rounds": ("int", "몇 번 맞혀야 하나", 3, 12), "limit": ("int", "들어간 때부터 모두 끝낼 때까지의 바퀴", 60, 600)}

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 2), **{f"mark{i}": box(p, 2) for i, p in enumerate(m["marks"], 1)}}

    def begin(self, b):
        return self.look(self.at(b, "post")) + [make(ME, self.u["hero"], self.at(b, "post")), ore("Set To", self.m["rounds"])]

    def rules(self, b):
        R, m, u, arena = self.R, self.m, self.u, self.at(b, "arena")
        k, now = len(m["marks"]), self.me(b)
        bits = 2 if k <= 4 else 3
        live = now + [self.v(b, "step", "Exactly", 1)]
        R.folk(live + [bring(SYSTEM, u["decoy"], arena, "At most", k - 2)], self.fail(b))
        R.folk(live + [none(SYSTEM, u["target"], arena)],
               [take(SYSTEM, u["decoy"], arena), self.s(b, "aux", 1, "Add"), ore("Subtract", 1), self.s(b, "step", 0), R.wav("hit")])
        R.folk(live + [none(ME, u["hero"], arena)], self.fail(b))
        R.folk(now + [self.v(b, "step", "Exactly", 0)], R.dice(bits))
        blank = now + [self.v(b, "step", "Exactly", 0), none(SYSTEM, u["decoy"], arena), none(SYSTEM, u["target"], arena)]
        R.folk(blank + [self.v(b, "aux", "At least", m["rounds"])], self.done(b))
        for v in range(k):                   # 자리보다 큰 눈이 나오면 다음 바퀴에 다시 굴린다
            R.folk(blank + R.face(bits, v), [make(SYSTEM, u["target"] if i == v else u["decoy"], self.at(b, f"mark{i + 1}")) for i in range(k)] + [self.s(b, "step", 1)])


class Siege(Kind):
    """시즈로 건너기. 폭탄이 뜬 칸에서 시즈하고 버티다가, 터지면 풀고 달린다. 끝에서 시즈하면 통과. 여럿이 한 통로를 함께 건넌다."""
    leaves = ("hero",)
    foes = ("bomb",)
    ROLES = {"hero": ("tank", "시즈탱크나 듀크"), "bomb": ("flyer", "칸 위에 떴다가 터지는 것. 공중 유닛이라 길을 안 막는다")}
    FIELDS = {"doors": ("spots", "문 발판. 하나를 여럿이 함께 써도 된다", 1, 7), "booths": ("origins", "시험장이 놓일 곳. 하나면 모두 함께 건넌다(원본). queue 를 true 로 하면 doors 와 같은 수", 1, 7),
              "queue": ("flag", "true 면 다른 방처럼 한 칸에 한 명씩 들어간다. 빼면 함께 건넌다", None, None), "post": ("spot", "탱크가 나오는 곳", None, None), "finish": ("spot", "시즈하면 통과하는 곳", None, None),
              "zones": ("rects", "터지는 칸", 2, 12), "waves": ("groups", "한꺼번에 터질 칸 번호의 묶음들. [[1, 3], [2, 4]] 처럼", 1, 8), "pick": PICK,
              "warn": ("int", "폭탄이 뜨고 터질 때까지의 바퀴", 8, 60), "period": ("int", "폭탄이 뜨는 간격", 30, 160), "limit": ("int", "한 사람의 제한 시간(바퀴)", 200, 3000)}
    OPTIONAL = ("queue",)

    def __init__(self, R, n, room):
        super().__init__(R, n, room)
        self.shared = not room.get("queue")

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 3), "finish": box(m["finish"], 4), **{f"zone{i}": tuple(z) for i, z in enumerate(m["zones"], 1)}}

    def at(self, b, spot):
        return f"r{self.n}b{1 if self.shared else b} {spot}"

    def clean(self, b, who=ME):
        if not self.shared:
            return super().clean(b, who)
        return [take(who, u, self.at(b, "arena")) for u in self.mine()]      # 남이 아직 건너는 중이라 폭탄은 그대로 둔다

    def begin(self, b):
        return [make(ME, self.u["hero"], self.at(b, "post"))]

    def rules(self, b):
        R, m, tank, arena, now = self.R, self.m, self.u["hero"], self.at(b, "arena"), self.me(b)
        fort = SIEGED[tank]
        R.folk(now + [bring(ME, fort, self.at(b, "finish"))], self.done(b))
        lost = now + [self.v(b, "clock", "At least", 3), none(ME, tank, arena), none(ME, fort, arena)]
        if self.shared:                      # 한꺼번에 들어와 자리가 없으면 탱크가 안 나온다. 나올 때까지 다시 만든다
            R.folk(lost + [self.v(b, "step", "Exactly", 0)], [make(ME, tank, self.at(b, "post")), self.s(b, "clock", 0)])
            R.folk(now + [self.v(b, "step", "Exactly", 0), bring(ME, tank, arena)], [self.s(b, "step", 1)])
            R.folk(lost + [self.v(b, "step", "Exactly", 1)], self.fail(b))
        else:
            R.folk(lost, self.fail(b))
            self.bombs(b, now, R.folk, lambda k, how, n: self.v(b, k, how, n), lambda k, n, how="Set To": self.s(b, k, n, how), ME)

    def build(self):
        super().build()
        if self.shared:                      # 폭탄은 누가 들어오든 나가든 한 박자로 돈다
            R, name = self.R, {"cyc": "cycle", "aux": "pick", "step": "hold"}
            self.bombs(1, self.play, R.sys, lambda k, how, n: var(name[k], how, n), lambda k, n, how="Set To": put(name[k], how, n), TEAM)
            R.folk(self.play + [is_("cycle", 2)], [R.wav("warn")])
            R.sys([is_("phase", CLEAR), is_("stage", self.n)], [take(SYSTEM, self.u["bomb"], self.at(1, "arena"))])
            R.sys([is_("stage", self.n)], [take(NOBODY, u, self.at(1, "arena")) for u in self.mine()])      # 나간 사람의 탱크

    def bombs(self, b, now, run, v, s, whose):
        R, m, tank, bomb, arena = self.R, self.m, self.u["hero"], self.u["bomb"], self.at(b, "arena")
        # cyc 1 에서 칸 묶음(aux)이 정해질 때까지 기다린다
        run(now + [v("cyc", "Exactly", 0)], [s("cyc", 1), s("aux", 0)])
        run(now + [v("aux", "At least", 1)], [s("cyc", 1, "Add")])
        run(now, R.dice(3))
        groups = dict(enumerate(m["waves"], 1))
        self.choose(run, now + [v("cyc", "Exactly", 1), v("aux", "Exactly", 0)], [[s("aux", g)] + [R.wav("warn")] * (not self.shared) for g in groups], v, s)
        for g, zones in groups.items():
            here = now + [v("aux", "Exactly", g)]
            run(here + [v("cyc", "Exactly", 2)], [make(SYSTEM, bomb, self.at(b, f"zone{i}")) for i in zones])
            # 시즈한 탱크는 다른 종류로 세므로 안 죽는다
            run(here + [v("cyc", "Exactly", 2 + m["warn"])], [slay(SYSTEM, bomb, arena)] + [slay(whose, tank, self.at(b, f"zone{i}")) for i in zones])
        run(now + [v("cyc", "At least", m["period"])], [s("cyc", 0)])


class Kite(Kind):
    """치고 빠지기. 혼자 들어가 달려드는 것들을 거리를 벌려 가며 모두 잡거나, 정한 시간을 버틴다."""
    hostile = True
    leaves = ("hero",)
    foes = ("foe",)
    ROLES = {"hero": ("hero", "치고 빠질 유닛. 멀리서 쏘고 적보다 빠른 것이 어울린다"), "foe": ("fighters", "달려드는 유닛 1~4종")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "내 유닛이 나오는 곳", None, None), "dens": ("spots", "적이 나오는 곳", 1, 9), "waves": WAVES,
              "win": ("win", "kill 이면 모두 잡아야, hold 면 limit 까지 버텨야 통과", None, None), "limit": ("int", "제한 시간(바퀴)", 120, 3000)}

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 2), "hunt": box(m["post"], 2), **{f"den{i}": box(p, 2) for i, p in enumerate(m["dens"], 1)}}

    def begin(self, b):
        return [self.s(b, "cyc", 9)] + self.look(self.at(b, "post")) + [make(ME, self.u["hero"], self.at(b, "post"))]

    def spawn(self, b, row):
        born_ = lambda u, den, k: born(SYSTEM, u, den, rules.SUNK, k) if u == LURKER else make(SYSTEM, u, den, k)      # 러커는 묻힌 채 나와야 때린다
        return [born_(several(self.u["foe"])[f - 1], self.at(b, f"den{den}"), k) for f, den, k in row["foes"]]

    def chasers(self):
        """쫓아다니는 적. 묻힌 러커와 건물은 제자리에서 때린다."""
        return [f for f in self.theirs() if f != LURKER and not unit_facts.building(f)]

    def refill(self, where):
        for f in self.theirs():
            if f in unit_facts.AMMO:
                self.R.sys(self.play, [rules.load(SYSTEM, f, where)])

    def rules(self, b):
        R, u, arena, hunt, rows = self.R, self.u, self.at(b, "arena"), self.at(b, "hunt"), self.m["waves"]
        now, gone = self.me(b), [none(SYSTEM, f, arena) for f in self.theirs()]
        R.folk(now + [self.v(b, "clock", "At least", 3), none(ME, u["hero"], arena)], self.fail(b))
        if self.m["win"] == "kill":
            R.folk(now + gone + [self.v(b, "step", "Exactly", len(rows)), bring(ME, u["hero"], arena)], self.done(b))
        for i, row in reversed(list(enumerate(rows))):      # 뒤의 것부터 적어 한 바퀴에 한 물결만 나온다
            when = gone if row["at"] == "clear" else [self.v(b, "clock", "At least", row["at"])]
            R.folk(now + when + [self.v(b, "step", "Exactly", i)], [self.s(b, "step", 1, "Add")] + self.spawn(b, row))
        R.folk(now, [self.s(b, "cyc", 1, "Add")])
        # 가만히 있는 컴퓨터 유닛이 스스로 달려드는지 확인하지 못해, 쫓을 곳을 계속 새로 알려 준다
        R.folk(now + [self.v(b, "cyc", "At least", 12)], [self.s(b, "cyc", 0), f'Move Location("{ME}", "{u["hero"]}", "{arena}", "{hunt}")']
               + [order(SYSTEM, f, arena, hunt, "attack") for f in self.chasers()] + ([order(ME, R.eye, "Anywhere", hunt)] if hidden(self.room) else []))
        self.refill(arena)


class Raid(Kite):
    """다 같이 싸우기. 모두 한 시험장에서 싸울 유닛을 받아 몰려오는 적이나 보스를 함께 잡거나, 정한 시간을 버틴다."""
    booth = False
    ROLES = {"hero": ("heroes", "싸울 유닛 1~7종. 여럿이면 1번 자리부터 차례로 나눠 받는다"), "foe": ("fighters", "몰려오는 유닛 1~6종. 보스는 stats 에서 체력을 올린다")}
    FIELDS = {"doors": ("spots", "문 발판. 하나를 여럿이 함께 써도 된다", 1, 7), "booths": ("origins", "모두 함께 쓰는 시험장 하나가 놓일 곳", 1, 1), "post": ("spot", "싸울 유닛이 나오는 곳(4x4)", None, None),
              "dens": ("spots", "적이 나오는 곳", 1, 9), "waves": (*WAVES[:1], WAVES[1] + ". 수는 혼자일 때의 것이고 사람이 늘면 grow 만큼 는다. 보스처럼 따로 정할 것은 수 자리에 [혼자, 가득 찼을 때] 를 적는다. 물결마다 혼자일 때도 하나는 나와야 한다", *WAVES[2:]),
              "grow": ("int", f"한 사람이 늘 때마다 더 나오는 적(%). 빼면 {GROW}", 0, 200), "win": Kite.FIELDS["win"], "limit": ("int", "hold 면 버틸 시간, kill 이면 제한 시간(바퀴). kill 에서 0 이면 제한 없음", 0, 6000),
              "wipe": ("wipe", "싸우던 사람이 모두 죽으면. reset 은 처음부터 다시, keep 은 남은 적 그대로", None, None)}
    OPTIONAL = ("grow",)

    @staticmethod
    def boxes(m, w=0):
        return {**Kite.boxes(m), "post": box(m["post"], 4)}

    def heroes(self):
        """(자리, 유닛)."""
        hs = several(self.u["hero"])
        return [(i, hs[(i - 1) % len(hs)]) for i in range(1, self.R.n + 1)]

    def build(self):
        R, runner, m, arena, rows = self.R, self.R.runner, self.m, self.at(1, "arena"), self.m["waves"]
        now, on = self.me(1), self.play + [is_("pick", 1), is_("open", 0)]
        gone, mine = [none(SYSTEM, f, arena) for f in self.theirs()], dict.fromkeys(self.mine())
        for i, hero in self.heroes():
            for door in range(1, len(m["doors"]) + 1):
                R.one(i, self.play + [is_("in", 0, ME), is_("ok", 0, ME), is_("open", 0), bring(ME, runner, f"r{self.n} door{door}")],
                      [set_("in", 1, ME), set_("clock", 0, ME)] + self.look(self.at(1, "post")) + [make(ME, hero, self.at(1, "post")), f'Center View("{self.at(1, "post")}")', R.text("start", self.room), R.wav("enter")])
            forms = [hero] + ([SIEGED[hero]] if hero in SIEGED else [])
            R.one(i, now + [var("clock", "At least", 3, ME)] + [none(ME, h, arena) for h in forms],
                  self.blind() + [set_("in", 0, ME), f'Kill Unit("{ME}", "{runner}")', R.text("fail", self.room)])
        for h in mine:
            if h in unit_facts.AMMO:
                R.folk(now, [rules.load(ME, h, arena)])
        self.refill(arena)
        if hidden(self.room):
            R.folk(now, [order(ME, R.eye, "Anywhere", self.at(1, "hunt"))])
        R.folk(now, [put("clock", "Add", 1, ME), put("inside", "Add", 1)])
        R.folk(self.play + [is_("open", 1), is_("ok", 0, ME), bring(ME, runner, "Anywhere")],
               self.blind() + [take(ME, h, arena) for h in mine] + [set_("ok", 1, ME), set_("won", 1, ME), set_("in", 0, ME), move(ME, runner, "Anywhere", self.next), gas("Set To", 0), f'Center View("{self.next}")', R.text("pass"), R.wav("pass")])
        # 모두 들어오면 시작한다. 죽었다가 돌아온 사람은 싸우는 데로 바로 들어간다
        over = [f'Remove Unit("{SYSTEM}", "{f}")' for f in self.theirs()]
        again = over + [set_(v, 0) for v in ("pick", "hold", "cycle")] + [f'Set Resources("{TEAM}", Set To, 0, gas)']
        for k in range(1, R.n + 1):
            R.sys(self.play + [is_("pick", 0), is_("here", k), is_("inside", k)], [set_("pick", 1)])
        R.sys(on + (gone + [is_("cycle", len(rows))] if m["win"] == "kill" else [var("hold", "At least", m["limit"])]), [set_("open", 1)])
        for i, row in reversed(list(enumerate(rows))):
            due = on + (gone if row["at"] == "clear" else [var("hold", "At least", row["at"])]) + [is_("cycle", i)]
            for k in range(1, R.n + 1):      # 나올 때마다 지금 게임에 남아 있는 사람을 센다. 죽어서 기다리는 사람도 든다
                R.sys(due + [is_("here", k)], [put("cycle", "Add", 1), R.wav("warn")] + self.spawn(1, {"foes": squad(R.d, m, row, k)}))
        R.sys(on, [put("hold", "Add", 1), f'Set Resources("{TEAM}", Add, 1, gas)', self.s(1, "pulse", 1, "Add")])
        if m["win"] == "kill" and m["limit"]:
            R.sys(on + [var("hold", "At least", m["limit"])], again + [slay(TEAM, h, arena) for h in mine])
        if m["wipe"] == "reset":
            R.sys(on + [is_("inside", 0)], again)
        # 싸우는 유닛 하나를 골라 그리로 공격하러 간다. 가는 길에 가까운 것부터 친다
        hunt = self.at(1, "hunt")
        for h in mine:
            R.sys(on + [self.v(1, "pulse", "At least", 12), bring(TEAM, h, arena)], [f'Move Location("{TEAM}", "{h}", "{arena}", "{hunt}")'])
        R.sys(on + [self.v(1, "pulse", "At least", 12)], [self.s(1, "pulse", 0)] + [order(SYSTEM, f, arena, hunt, "attack") for f in self.chasers()])
        R.sys(self.play + [is_("open", 1)], over)
        R.sys([is_("stage", self.n)], [take(NOBODY, h, arena) for h in mine])      # 나간 사람의 유닛


class Gun(Kind):
    """지나가는 적 모두 잡기. 줄지어 날아오는 것을 하나씩 쏜다. 하나라도 내 자리에 닿거나 시계 유닛이 끝에 닿으면 실패."""
    leaves = ("hero",)
    foes = ("foe", "walker")
    SPARE_ROLES = ("walker",)
    ROLES = {"hero": ("gunner", "공중을 쏘는 유닛. 고스트면 락다운으로 급한 것을 세운다"), "foe": ("flyers", "날아오는 것 1~4종. 고스트면 기계여야 락다운이 듣는다"), "walker": ("pacer", "남은 시간을 보여 주며 가는 유닛(원본). 나는 것도 된다. 빼면 시계 없이 한다")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "내 유닛이 서는 곳. 여기 닿으면 실패", None, None), "paths": ("paths", "날아오는 길 1~4개. 길마다 점 2~7개이고 첫 점에서 나와 마지막 점(post 가까이)으로 온다", 1, 4),
              "line": ("pairs", "나오는 차례. [몇째 foe, 몇째 길] 의 목록을 되풀이한다", 1, 8), "pick": PICK,
              "count": ("int", "모두 몇 마리", 3, 40), "gap": ("int", "몇 바퀴마다 한 마리", 6, 80), "energy": ("int", "락다운 마나. 가득 찬 마나는 200(영웅 250)", 40, 150),
              "walk": ("spots", "시계 유닛이 걷는 길의 처음과 끝. walker 를 적으면 꼭", 2, 2)}
    OPTIONAL = ("energy", "walk")

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 3), **{f"way{k}_{i}": box(p, 2) for k, path in enumerate(m["paths"], 1) for i, p in enumerate(path, 1)},
                **({"from": box(m["walk"][0], 2), "to": box(m["walk"][1], 2)} if "walk" in m else {})}

    def begin(self, b):
        u = self.u.get("walker")
        return ([make(SYSTEM, u, self.at(b, "from")), order(SYSTEM, u, self.at(b, "from"), self.at(b, "to")), f'Set Invincibility("{SYSTEM}", "{u}", "{self.at(b, "arena")}", enabled)'] if u else []) + self.look(self.at(b, "post")) + [born(ME, self.u["hero"], self.at(b, "post"), rules.FULL), ore("Set To", self.m["count"]),
                self.s(b, "cyc", self.m["gap"] - 18 if self.m["gap"] > 18 else 0)]

    def rules(self, b):
        R, m, foes, arena = self.R, self.m, several(self.u["foe"]), self.at(b, "arena")
        now = self.me(b)
        if "walker" in self.u:
            R.folk(now + [bring(SYSTEM, self.u["walker"], self.at(b, "to"))], self.fail(b))
        for foe in foes:
            R.folk(now + [bring(SYSTEM, foe, self.at(b, "post"))], self.fail(b))
        R.folk(now + [self.v(b, "clock", "At least", 3), none(ME, self.u["hero"], arena)], self.fail(b))
        R.folk(now + [self.v(b, "aux", "At least", m["count"])] + [none(SYSTEM, foe, arena) for foe in foes], self.done(b))
        R.folk(now, [self.s(b, "cyc", 1, "Add")] + R.dice(3))
        self.pick(b, now + [self.v(b, "cyc", "At least", m["gap"]), self.v(b, "aux", "At most", m["count"] - 1)],
                  [[self.s(b, "cyc", 0), self.s(b, "aux", 1, "Add"), ore("Subtract", 1), make(SYSTEM, foes[f - 1], self.at(b, f"way{k}_1"))] for f, k in m["line"]])
        for k, path in enumerate(m["paths"], 1):
            for i in range(1, len(path) + 1):
                way, to = self.at(b, f"way{k}_{i}"), self.at(b, f"way{k}_{i + 1}" if i < len(path) else "post")
                for foe in foes:
                    R.folk(now + [bring(SYSTEM, foe, way)], [order(SYSTEM, foe, way, to)])


class Mine(Kind):
    """마인 달고 버티기. 저마다 제 줄에 들어가면 마인이 하나 달라붙는다. 마인을 피하며 표시가 뜬 쪽에 서 있어야 하고, 모두 맞으면 막대가 나아간다. 한 명이라도 틀리면 막대가 되돌아간다."""
    booth = False
    hostile = True
    ROLES = {"walker": ("pacer", "모두가 맞게 서 있으면 나아가고 아니면 되돌아가는 막대 유닛. 느릴수록 잠깐 틀린 것을 봐준다")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "말이 놓이는 곳. 줄의 가운데", None, None), "dens": ("spots", "마인이 묻히는 곳. 원본은 하나. post 에서 3타일 안이라야 달려든다", 1, 4),
              "sides": ("rects", "왼쪽과 오른쪽. 표시가 뜬 쪽 안에 서 있어야 맞다", 2, 2), "flags": ("spots", "표시가 뜨는 곳. sides 와 같은 차례", 2, 2),
              "exit": ("spot", "밟으면 마인을 치우고 방으로 돌아간다. 목숨은 안 준다", None, None), "bar": ("spots", "막대 유닛이 오가는 길의 처음과 끝. 방 좌표", 2, 2),
              "calm": ("int", "들어간 뒤 줄에 놓이기까지의 바퀴. 마인은 33바퀴쯤에 깨어난다", 0, 60), "gaps": ("ints", "표시를 다시 뽑을 때까지의 바퀴. 넷 가운데 하나가 뽑힌다. 모두 한 박자에 뽑고, 어느 쪽인지는 줄마다 다르다", 4, 4),
              "count": ("int", "막대가 끝에 닿은 뒤 세는 초", 2, 30)}
    OPTIONAL = ("exit",)

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 2), **{f"den{i}": box(p, 2) for i, p in enumerate(m["dens"], 1)}, **{f"side{i}": tuple(z) for i, z in enumerate(m["sides"], 1)},
                **{f"flag{i}": box(p, 2) for i, p in enumerate(m["flags"], 1)}, **({"exit": box(m["exit"], 2)} if "exit" in m else {})}

    @staticmethod
    def hub(m):
        (x, y), (p, q) = m["bar"]
        return {"from": box(m["bar"][0], 2), "to": box(m["bar"][1], 4, 3), "bar": (min(x, p) - 2, min(y, q) - 2, abs(x - p) + 5, abs(y - q) + 5)}

    def view(self, b):
        return self.at(b, "arena")

    def clean(self, b, who=ME):
        arena = self.at(b, "arena")
        return [self.s(b, "busy", 0), take(SYSTEM, self.R.d["mark"], arena), take(SYSTEM, MINE_T, arena)]

    def begin(self, b):
        return [make(SYSTEM, MINE_T, self.at(b, f"den{i}")) for i in range(1, len(self.m["dens"]) + 1)]

    def rules(self, b):
        R, m, mark, runner, door, arena = self.R, self.m, self.R.d["mark"], self.R.runner, f"r{self.n} door{b}", self.at(b, "arena")
        now = self.me(b)
        R.folk(now + [none(ME, runner)], self.fail(b))
        # 놓이기 전까지는 문 발판에서 기다린다. 놓인 뒤에는 무적이 아니다(무적이면 마인이 안 달려든다)
        R.folk(now + [self.v(b, "clock", "At most", m["calm"]), none(ME, runner, door)], [move(ME, runner, "Anywhere", door)])
        R.folk(now + [self.v(b, "clock", "Exactly", m["calm"] + 1)], [move(ME, runner, "Anywhere", self.at(b, "post"))])
        R.folk(now, [f'Set Invincibility("{ME}", "{runner}", "{arena}", disabled)'])
        on = now + [self.v(b, "clock", "At least", m["calm"] + 2)]
        R.folk(now + [self.v(b, "clock", "At most", m["calm"] + 1)], [set_("pick", 1)])
        if "exit" in m:
            R.folk(on + [bring(ME, runner, self.at(b, "exit"))], self.clean(b) + [set_("in", 0, ME), move(ME, runner, "Anywhere", f"r{self.n} back"), f'Center View("r{self.n} back")'])
        for i in (1, 2):
            R.folk(on + [self.v(b, "aux", "Exactly", i), bring(ME, runner, self.at(b, f"side{i}"))], [put("inside", "Add", 1)])
        # 박자(news)는 모두 함께 쓰고, 어느 쪽인지는 줄마다 따로 뽑는다. cyc 1 이면 이번에 뽑을 차례다
        R.folk(on + [self.v(b, "aux", "Exactly", 0)], [self.s(b, "cyc", 1)])
        R.folk(on + [is_("news", 999)], [self.s(b, "cyc", 1)])
        R.folk(on + [self.v(b, "cyc", "Exactly", 1)], R.dice(1))
        for i in (1, 2):
            turn = on + [self.v(b, "cyc", "Exactly", 1)] + R.face(1, i - 1)
            R.folk(turn + [self.v(b, "aux", "Exactly", i)], [self.s(b, "cyc", 0)])
            R.folk(turn, [self.s(b, "aux", i), self.s(b, "cyc", 0), take(SYSTEM, mark, arena), make(SYSTEM, mark, self.at(b, f"flag{i}")), R.wav("warn")])

    def build(self):
        super().build()
        R, m, r, walker = self.R, self.m, f"r{self.n}", self.u["walker"]
        live, go = self.play + [is_("open", 0)], lambda to: order(SYSTEM, walker, f"{r} bar", f"{r} {to}")
        for state in (0, FALLEN):            # 줄 밖에 있는 사람이 하나라도 있으면 못 센다
            R.folk(live + [is_("in", state, ME)], [set_("pick", 1)])
        R.sys(live + [none(SYSTEM, walker)], [make(SYSTEM, walker, f"{r} from"), set_("news", m["gaps"][0])])
        R.sys(live, R.dice(2))
        for v, gap in enumerate(m["gaps"]):
            R.sys(live + [is_("news", 999)] + R.face(2, v), [set_("news", gap)])
        R.sys(live + [is_("news", 0)], [set_("news", 1000)])
        R.sys(live, [put("news", "Subtract", 1)])
        R.sys(self.play, [set_("cycle", 0)])
        for k in range(1, R.n + 1):
            R.sys(self.play + [is_("here", k), is_("inside", k)], [set_("cycle", 1)])
        # 바퀴마다 다시 시킨다. 가만두면 저 혼자 돌아다니는 유닛이 있다(오버로드)
        R.sys(live + [is_("cycle", 1)], [go("to")])
        R.sys(live + [is_("cycle", 0)], [go("from")])
        R.sys(live + [is_("pick", 0), bring(SYSTEM, walker, f"{r} to")], [put("hold", "Add", 1)])
        R.sys(live + [is_("pick", 1)], [set_("hold", 0)])
        R.sys(live + [none(SYSTEM, walker, f"{r} to")], [set_("hold", 0)])
        R.sys(self.play, [set_("pick", 0)])
        R.sys(live + [var("hold", "At least", m["count"] * 12)], [set_("open", 1)])
        for i in range(m["count"]):
            R.folk(live + [is_("hold", i * 12 + 1)], [f'Display Text Message(Always Display, "{rules.esc(chr(3) + str(m["count"] - i))}")', R.wav("count" if "count" in R.d["sounds"] else "hit")])
        R.folk(self.play + [is_("open", 1), is_("ok", 0, ME), bring(ME, R.runner, "Anywhere")],
               [set_("ok", 1, ME), set_("won", 1, ME), set_("in", 0, ME), move(ME, R.runner, "Anywhere", self.next), f'Center View("{self.next}")', R.text("pass"), R.wav("pass")])
        R.sys(self.play + [is_("open", 1)], [f'Remove Unit("{SYSTEM}", "{u}")' for u in (MINE_T, R.d["mark"], walker)])


class Sync(Kind):
    """다 같이 발판 옮기기. 마인 없이 하는 방이다. 모두 제 칸에 들어가면 시작한다. 표시가 뜬 발판으로 옮겨 다니며 함께 버틴다."""
    booth = False
    ROLES = {}
    FIELDS = {**ONE_ROOM, "pads": ("spots", "칸 안의 발판. 첫 발판에서 시작한다", 2, 6), "pick": ("pick", "다음 발판. order 면 적은 차례로 돌고, random 이면 다른 발판 가운데 무작위", None, None),
              "slip": ("wipe", "한 명이 죽으면. reset 은 버틴 시간을 처음부터 다시, keep 은 돌아올 때까지 시간만 멈춘다", None, None), "gaps": ("ints", "표시가 옮겨 갈 때까지의 바퀴. 넷 가운데 하나가 뽑힌다", 4, 4),
              "grace": ("int", "옮겨 간 뒤 따라갈 시간(바퀴)", 8, 48), "need": ("int", "모두 살아서 버틸 바퀴", 60, 500)}

    @staticmethod
    def boxes(m, w=0):
        return {f"pad{i}": box(p, 3) for i, p in enumerate(m["pads"], 1)}

    def view(self, b):
        return self.at(b, "arena")

    def clean(self, b, who=ME):
        return [self.s(b, "busy", 0), take(SYSTEM, self.R.d["mark"], self.at(b, "arena"))]

    def begin(self, b):
        return [move(ME, self.R.runner, f"r{self.n} door{b}", self.at(b, "pad1")), self.s(b, "aux", 1), self.s(b, "cyc", 24), make(SYSTEM, self.R.d["mark"], self.at(b, "pad1"))]

    def build(self):
        super().build()
        R = self.R
        need = self.m["need"]
        for k in range(1, R.n + 1):
            all_in = self.play + [is_("here", k), is_("inside", k)]
            R.sys(all_in, [put("hold", "Add", 1), f'Set Resources("{TEAM}", Add, 1, gas)'])
            if self.m["slip"] == "reset":
                R.sys(self.play + [is_("here", k), var("inside", "At most", k - 1)], [set_("hold", 0), f'Set Resources("{TEAM}", Set To, 0, gas)'])
            R.sys(all_in + [var("hold", "At least", need)], [set_("open", 1)])
        R.folk(self.play + [is_("open", 1), is_("ok", 0, ME), bring(ME, R.runner, "Anywhere")],
               [set_("ok", 1, ME), set_("won", 1, ME), set_("in", 0, ME), move(ME, R.runner, "Anywhere", self.next), gas("Set To", 0), f'Center View("{self.next}")', R.text("pass"), R.wav("pass")])
        R.sys(self.play + [is_("open", 1)], [f'Remove Unit("{SYSTEM}", "{R.d["mark"]}")'])

    def rules(self, b):
        R, m, mark, runner = self.R, self.m, self.R.d["mark"], self.R.runner
        now = self.me(b)
        R.folk(now, [put("inside", "Add", 1)])
        # 모두 들어온 뒤(hold 1부터)에만 표시가 움직인다
        go = now + [var("hold", "At least", 1), is_("open", 0)]
        R.folk(now + [is_("hold", 1)], [self.s(b, "step", self.m["grace"])])
        R.folk(go, [self.s(b, "cyc", 1, "Subtract"), self.s(b, "step", 1, "Subtract")] + R.dice(3))
        pads = range(1, len(m["pads"]) + 1)
        for i in pads:
            R.folk(go + [self.v(b, "aux", "Exactly", i), self.v(b, "step", "At most", 0), none(ME, runner, self.at(b, f"pad{i}"))], self.fail(b))
        # cyc 0 이면 다음 발판을 고르고(999), 그다음 바퀴에 언제 또 옮길지를 고른다
        for i in pads:
            others = [i % len(pads) + 1] if m["pick"] == "order" else [j for j in pads if j != i]
            when = go + [self.v(b, "cyc", "At most", 0), self.v(b, "aux", "Exactly", i)]
            for v, j in enumerate(others):
                R.folk(when + (R.face((len(others) - 1).bit_length(), v) if len(others) > 1 else []),
                       [self.s(b, "aux", j), self.s(b, "cyc", 999), self.s(b, "step", m["grace"]), take(SYSTEM, mark, self.at(b, "arena")), make(SYSTEM, mark, self.at(b, f"pad{j}")), R.wav("warn")])
        for v, gap in enumerate(m["gaps"]):
            R.folk(go + [self.v(b, "cyc", "At least", 990)] + R.face(2, v), [self.s(b, "cyc", gap)])


KINDS = {"bays": Bays, "order": Order_, "pick": Pick, "siege": Siege, "kite": Kite, "gun": Gun, "mine": Mine, "sync": Sync, "raid": Raid}
