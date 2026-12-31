"""방 일곱 종류. 종류마다 정할 것(FIELDS), 자리, 트리거를 적었다. 수와 자리는 모두 설계에서 온다.

칸(부스)이 있는 방은 한 칸에 한 명씩 들어간다. 들어간 사람의 말은 문 발판 위에 서 있고, 떨어진 곳에 있는 시험장에서 받은 유닛을 다룬다.
성공하면 다음 방 문 앞으로 옮겨지고, 실패하면 말이 죽는다. bays 와 sync 는 말 자체를 움직이며 모두가 함께 푼다.
"""
from __future__ import annotations

import rules
from rules import ENTER, ME, NOBODY, PLAY, SYSTEM, TEAM, born, bring, gas, is_, make, move, none, order, ore, put, set_, slay, take, var

SIEGED = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}
# 생산 건물마다: 만들 수 있는 유닛, 유닛마다 사람이 미리 가져야 하는 건물, 인구 건물, 떠오를 수 있나, 파일런이 있어야 하나, 크기
# 다크템플러와 아비터는 뺐다. 전시한 유닛이 투명해져 보고 따라 뽑을 수 없다
MAKERS = {
    "Terran Barracks": ({"Terran Marine": [], "Terran Firebat": ["Terran Academy"], "Terran Medic": ["Terran Academy"],
                         "Terran Ghost": ["Terran Academy", "Terran Covert Ops"]}, "Terran Supply Depot", True, False, (4, 3)),
    "Protoss Gateway": ({"Protoss Zealot": [], "Protoss Dragoon": ["Protoss Cybernetics Core"], "Protoss High Templar": ["Protoss Templar Archives"]}, "Protoss Pylon", False, True, (4, 3)),
    "Protoss Stargate": ({"Protoss Scout": [], "Protoss Corsair": []}, "Protoss Pylon", False, True, (4, 3)),
}
KEYS = {"Terran Marine": "M", "Terran Firebat": "F", "Terran Medic": "C", "Terran Ghost": "G", "Protoss Zealot": "Z", "Protoss Dragoon": "D",
        "Protoss High Templar": "T", "Protoss Scout": "S", "Protoss Corsair": "O"}
FOOT = {"Terran Academy": (3, 2), "Terran Covert Ops": (2, 2), "Terran Supply Depot": (3, 2), "Protoss Pylon": (2, 2),
        "Protoss Cybernetics Core": (3, 2), "Protoss Templar Archives": (3, 2)}

# 칸: (꼴, 뜻, 가장 작은 값, 가장 큰 값). 꼴은 form.py 의 TYPES 에 있다.
ONE_ROOM = {"doors": ("spots", "문 발판. 한 칸에 하나", 1, 7), "booths": ("origins", "시험장이 놓일 곳. doors 와 같은 수", 1, 7)}


def box(p, w, h=None):
    """p 를 가운데로 하는 타일 상자."""
    h = h or w
    return p[0] - w / 2 + .5, p[1] - h / 2 + .5, w, h


class Kind:
    hostile = False          # P8 이 이 방에서 적인가. 아니면 동맹이라 A 를 누르고 클릭해야 때린다
    booth = True             # 한 칸에 한 명씩 들어가나
    leaves = ()              # 사람에게 준 유닛의 역할. 끝나면 치운다
    foes = ()                # P8 이 내놓는 유닛의 역할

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
        out = [self.u[r] for r in self.leaves]
        return out + [SIEGED[u] for u in out if u in SIEGED]

    def theirs(self):
        out = []
        for r in self.foes:
            out += self.u[r] if isinstance(self.u[r], list) else [self.u[r]]
        return out

    def clean(self, b, who=ME):
        arena = self.at(b, "arena")
        return [take(who, u, arena) for u in self.mine()] + [take(SYSTEM, u, arena) for u in self.theirs()] + [self.s(b, "busy", 0)]

    def done(self, b):
        """깼다."""
        return self.clean(b) + [set_("in", 0, ME), set_("ok", 1, ME), move(ME, self.R.runner, "Anywhere", self.next), ore("Set To", 0), gas("Set To", 0),
                                f'Center View("{self.next}")', self.R.text("pass"), self.R.wav("pass")]

    def fail(self, b):
        return self.clean(b) + [set_("in", 0, ME), f'Kill Unit("{ME}", "{self.R.runner}")', self.R.text("fail", self.room)]

    def limit(self):
        return self.m.get("limit", 0)

    def build(self):
        R, runner = self.R, self.R.runner
        for b in self.booths:
            door = f"r{self.n} door{b}"
            # 들어간다. 먼저 돈 사람이 칸을 잡으면 다음 사람은 같은 바퀴에 막힌다
            R.folk(self.play + [self.v(b, "busy", "Exactly", 0), is_("in", 0, ME), is_("ok", 0, ME), bring(ME, runner, door)],
                   [set_("in", b, ME), self.s(b, "busy", 1), self.s(b, "pulse", 3)] + [self.s(b, k, 0) for k in ("clock", "sec", "step", "aux", "cyc")]
                   + [ore("Set To", 0), gas("Set To", self.limit() // 12)] + self.begin(b) + [f'Center View("{self.view(b)}")', R.text("start", self.room), R.wav("enter")])
            R.folk(self.play + [self.v(b, "busy", "At least", 1), var("in", "At most", 0, ME), bring(ME, runner, door)],
                   [move(ME, runner, door, f"r{self.n} back"), R.text("busy")])
            R.folk(self.me(b), [self.s(b, "pulse", 3), self.s(b, "clock", 1, "Add"), self.s(b, "sec", 1, "Add")])
            if self.limit():
                R.folk(self.me(b) + [self.v(b, "sec", "At least", 12)], [self.s(b, "sec", 0), gas("Subtract", 1)])
            if self.leaves:                  # 말은 문 발판에 서서 "이 칸은 하고 있음" 을 보여 준다
                R.folk(self.me(b) + [none(ME, runner, door)], [move(ME, runner, "Anywhere", door)])
            self.rules(b)
            if self.limit():
                R.folk(self.me(b) + [self.v(b, "clock", "At least", self.limit())], self.fail(b))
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
    """피하기. 자리마다 한 명씩 서서 모두 자리를 채운 시간을 모은다. 떨어지는 것이 오면 비켰다가 돌아온다."""
    booth = False
    foes = ("raider",)
    ROLES = {"raider": ("flyer", "자리로 날아드는 것. 빠를수록 급하다")}
    FIELDS = {"bays": ("spots", "서야 하는 자리. 사람 수만큼 앞에서부터 쓴다. 어려운(먼) 자리를 앞에 적는다", 1, 7), "nest": ("spot", "날아드는 것이 나오는 곳", None, None),
              "period": ("both", "몇 바퀴마다 한 마리", 14, 90), "need": ("both", "모두 자리를 채운 바퀴를 이만큼 모으면 끝", 24, 400)}

    @staticmethod
    def boxes(m, w=0):
        return {**{f"bay{i}": box(p, 2) for i, p in enumerate(m["bays"], 1)}, "nest": box(m["nest"], 2)}

    def build(self):
        R, m, runner, n = self.R, self.m, self.R.runner, self.R.n
        nest, raider = f"r{self.n} nest", self.u["raider"]
        bay = lambda i: f"r{self.n} bay{i}"
        for k, (gap, need) in enumerate(zip(R.scale(m["period"]), R.scale(m["need"])), 1):
            here = self.play + [is_("here", k)]
            full = here + [bring(TEAM, runner, bay(i)) for i in range(1, k + 1)]
            R.sys(full, [put("hold", "Add", 1), f'Set Resources("{TEAM}", Add, 1, gas)'])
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
               [set_("ok", 1, ME), move(ME, runner, "Anywhere", self.next), gas("Set To", 0), f'Center View("{self.next}")', R.text("pass"), R.wav("pass")])
        R.sys(self.play + [is_("open", 1)], [f'Remove Unit("{SYSTEM}", "{raider}")', f'Remove Unit("{SYSTEM}", "{self.R.d["mark"]}")'])


class Order_(Kind):
    """뽑기. 전시된 유닛과 똑같이 생산 건물에서 뽑는다. 없는 것을 뽑거나, 시계 유닛이 끝에 닿으면 실패."""
    leaves = ("maker",)
    foes = ("types", "walker")
    ROLES = {"maker": ("maker", "생산 건물"), "types": ("types", "뽑을 유닛 2~4종. 생산 건물이 만들 수 있는 것"), "walker": ("mover", "걸어서 남은 시간을 보여 주는 유닛")}
    FIELDS = {**ONE_ROOM, "pad": ("spot", "생산 건물 자리(가운데)", None, None), "board": ("spot", "보고 따라 할 유닛이 서는 곳(가운데)", None, None),
              "walk": ("spots", "시계 유닛이 걷는 길의 처음과 끝", 2, 2), "count": ("int", "뽑을 유닛 수", 6, 14)}

    @staticmethod
    def boxes(m, w=0):
        a, b = m["walk"]
        # 건물은 타일에 맞춰 선다. 가운데가 pad 의 오른쪽 모서리에 오게 4x3 상자를 준다
        return {"post": (m["pad"][0] - 1, m["pad"][1] - 1, 4, 3), "yard": box(m["pad"], 10, 8), "air": box(m["pad"], 12, 10), "board": box(m["board"], 9, 6), "from": box(a, 2), "to": box(b, 2)}

    def mine(self):
        return [self.u["maker"], *self.u["types"]]

    def rules(self, b):
        R, m, u, live = self.R, self.m, self.u, self.v(b, "step", "Exactly", 1)
        board, yard = self.at(b, "board"), self.at(b, "yard")
        fill = self.me(b) + [self.v(b, "step", "Exactly", 0)]
        R.folk(fill, R.dice(2))
        types, faces = u["types"], 2 if len(u["types"]) == 2 else 4
        for v in range(faces):               # 세 종류면 네 번째 눈은 다음 바퀴에 다시 굴린다
            if v < len(types):
                R.folk(fill + [self.v(b, "aux", "At most", m["count"] - 1)] + R.face(1 if faces == 2 else 2, v),
                       [make(SYSTEM, types[v], board), self.s(b, "aux", 1, "Add"), ore("Add", 1)])
        # 다 서면 건물을 준다. 그 전에 주면 아직 안 나온 유닛을 뽑아 억울하게 죽는다
        R.folk(fill + [self.v(b, "aux", "At least", m["count"])],
               [self.s(b, "step", 1), make(ME, u["maker"], self.at(b, "post")), make(SYSTEM, u["walker"], self.at(b, "from")),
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
    ROLES = {"hero": ("shooter", "쏘는 유닛. 사거리 4 이상, 옆으로 안 튀는 것"), "target": ("ground", "진짜"), "decoy": ("ground", "가짜. 진짜와 그림이 같으면 하나씩 눌러 봐야 한다")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "내 유닛이 서는 곳", None, None), "marks": ("spots", "진짜와 가짜가 서는 곳", 3, 8),
              "rounds": ("int", "몇 번 맞혀야 하나", 3, 12), "limit": ("int", "들어간 때부터 모두 끝낼 때까지의 바퀴", 60, 600)}

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 2), **{f"mark{i}": box(p, 2) for i, p in enumerate(m["marks"], 1)}}

    def begin(self, b):
        return [make(ME, self.u["hero"], self.at(b, "post")), ore("Set To", self.m["rounds"])]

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
    """시즈로 건너기. 폭탄이 뜬 칸에서 시즈하고 버티다가, 터지면 풀고 달린다. 끝에서 시즈하면 통과."""
    leaves = ("hero",)
    foes = ("bomb",)
    ROLES = {"hero": ("tank", "시즈탱크나 듀크"), "bomb": ("flyer", "칸 위에 떴다가 터지는 것. 공중 유닛이라 길을 안 막는다")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "탱크가 나오는 곳", None, None), "finish": ("spot", "시즈하면 통과하는 곳", None, None),
              "zones": ("rects", "터지는 칸. 홀수째와 짝수째가 두 무리다", 3, 8), "warn": ("int", "폭탄이 뜨고 터질 때까지의 바퀴", 10, 40),
              "period": ("int", "폭탄이 뜨는 간격", 30, 120), "limit": ("int", "제한 시간(바퀴)", 300, 1500)}

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 3), "finish": box(m["finish"], 4), **{f"zone{i}": tuple(z) for i, z in enumerate(m["zones"], 1)}}

    def begin(self, b):
        return [make(ME, self.u["hero"], self.at(b, "post"))]

    def rules(self, b):
        R, m, tank, bomb, arena = self.R, self.m, self.u["hero"], self.u["bomb"], self.at(b, "arena")
        now, k = self.me(b), len(m["zones"])
        fort = SIEGED[tank]
        R.folk(now + [bring(ME, fort, self.at(b, "finish"))], self.done(b))
        R.folk(now + [self.v(b, "clock", "At least", 3), none(ME, tank, arena), none(ME, fort, arena)], self.fail(b))
        R.folk(now, [self.s(b, "cyc", 1, "Add")] + R.dice(2))
        groups = {1: range(1, k + 1, 2), 2: range(2, k + 1, 2), 3: range(1, k + 1)}
        for v, g in enumerate((1, 2, 3, 3)):     # 절반은 한 무리, 절반은 모두
            R.folk(now + [self.v(b, "cyc", "Exactly", 1)] + R.face(2, v), [self.s(b, "aux", g), R.wav("warn")])
        for g, zones in groups.items():
            here = now + [self.v(b, "aux", "Exactly", g)]
            R.folk(here + [self.v(b, "cyc", "Exactly", 2)], [make(SYSTEM, bomb, self.at(b, f"zone{i}")) for i in zones])
            # 시즈한 탱크는 다른 종류로 세므로 안 죽는다
            R.folk(here + [self.v(b, "cyc", "Exactly", 2 + m["warn"])], [slay(SYSTEM, bomb, arena)] + [slay(ME, tank, self.at(b, f"zone{i}")) for i in zones])
        R.folk(now + [self.v(b, "cyc", "At least", m["period"])], [self.s(b, "cyc", 0)])


class Kite(Kind):
    """치고 빠지기. 서로 한 대면 죽는다. 달려드는 것들을 거리를 벌려 가며 모두 잡는다."""
    hostile = True
    leaves = ("hero",)
    foes = ("foe",)
    ROLES = {"hero": ("shooter", "치고 빠질 유닛. 적보다 빨라야 한다"), "foe": ("melee", "달려드는 근접 유닛")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "내 유닛이 나오는 곳", None, None), "dens": ("spots", "적이 나오는 곳. 한 곳에 하나", 2, 9),
              "limit": ("int", "제한 시간(바퀴)", 180, 1500)}

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 2), "hunt": box(m["post"], 2), **{f"den{i}": box(p, 2) for i, p in enumerate(m["dens"], 1)}}

    def begin(self, b):
        return [self.s(b, "cyc", 9), make(ME, self.u["hero"], self.at(b, "post"))] + [make(SYSTEM, self.u["foe"], self.at(b, f"den{i}")) for i in range(1, len(self.m["dens"]) + 1)]

    def rules(self, b):
        R, u, arena, hunt = self.R, self.u, self.at(b, "arena"), self.at(b, "hunt")
        now = self.me(b) + [self.v(b, "clock", "At least", 3)]
        R.folk(now + [none(ME, u["hero"], arena)], self.fail(b))
        R.folk(now + [none(SYSTEM, u["foe"], arena), bring(ME, u["hero"], arena)], self.done(b))
        R.folk(now, [self.s(b, "cyc", 1, "Add")])
        # 가만히 있는 컴퓨터 유닛이 스스로 달려드는지 확인하지 못해, 쫓을 곳을 계속 새로 알려 준다
        R.folk(now + [self.v(b, "cyc", "At least", 12)], [self.s(b, "cyc", 0), f'Move Location("{ME}", "{u["hero"]}", "{arena}", "{hunt}")',
                                                         order(SYSTEM, u["foe"], arena, hunt, "attack")])


class Gun(Kind):
    """지나가는 적 모두 잡기. 줄지어 날아오는 것을 하나씩 쏜다. 하나라도 내 자리에 닿으면 실패."""
    leaves = ("hero",)
    foes = ("foe",)
    ROLES = {"hero": ("gunner", "공중을 쏘는 유닛. 고스트면 락다운으로 급한 것을 세운다"), "foe": ("flyer", "날아오는 것. 고스트면 기계여야 락다운이 듣는다")}
    FIELDS = {**ONE_ROOM, "post": ("spot", "내 유닛이 서는 곳. 여기 닿으면 실패", None, None), "path": ("spots", "날아오는 길. 첫 점에서 나와 마지막 점(post 가까이)으로 온다", 2, 7),
              "count": ("int", "모두 몇 마리", 5, 20), "gap": ("int", "몇 바퀴마다 한 마리", 8, 80), "energy": ("int", "락다운 마나. 가득 찬 마나는 200(영웅 250)", 40, 150)}
    OPTIONAL = ("energy",)

    @staticmethod
    def boxes(m, w=0):
        return {"post": box(m["post"], 3), **{f"way{i}": box(p, 2) for i, p in enumerate(m["path"], 1)}}

    def begin(self, b):
        return [born(ME, self.u["hero"], self.at(b, "post"), rules.FULL), ore("Set To", self.m["count"]),
                self.s(b, "cyc", self.m["gap"] - 18 if self.m["gap"] > 18 else 0)]

    def rules(self, b):
        R, m, foe, arena = self.R, self.m, self.u["foe"], self.at(b, "arena")
        now, last = self.me(b), len(m["path"])
        R.folk(now + [bring(SYSTEM, foe, self.at(b, "post"))], self.fail(b))
        R.folk(now + [self.v(b, "clock", "At least", 3), none(ME, self.u["hero"], arena)], self.fail(b))
        R.folk(now + [self.v(b, "aux", "At least", m["count"]), none(SYSTEM, foe, arena)], self.done(b))
        R.folk(now, [self.s(b, "cyc", 1, "Add")])
        R.folk(now + [self.v(b, "cyc", "At least", m["gap"]), self.v(b, "aux", "At most", m["count"] - 1)],
               [self.s(b, "cyc", 0), self.s(b, "aux", 1, "Add"), ore("Subtract", 1), make(SYSTEM, foe, self.at(b, "way1"))])
        for i in range(1, last + 1):
            way, to = self.at(b, f"way{i}"), self.at(b, f"way{i + 1}" if i < last else "post")
            R.folk(now + [bring(SYSTEM, foe, way)], [order(SYSTEM, foe, way, to)])


class Sync(Kind):
    """다 같이 버티기. 모두 제 칸에 들어가면 시작한다. 표시가 뜬 쪽 발판으로 옮겨 다니며 함께 버틴다."""
    booth = False
    ROLES = {}
    FIELDS = {**ONE_ROOM, "pads": ("spots", "칸 안의 두 발판", 2, 2), "gaps": ("ints", "표시가 옮겨 갈 때까지의 바퀴. 넷 가운데 하나가 뽑힌다", 4, 4),
              "grace": ("int", "옮겨 간 뒤 따라갈 시간(바퀴)", 8, 48), "need": ("both", "모두 살아서 버틸 바퀴", 60, 500)}

    @staticmethod
    def boxes(m, w=0):
        a, b = m["pads"]
        return {"pad1": box(a, 3), "pad2": box(b, 3)}

    def view(self, b):
        return self.at(b, "arena")

    def clean(self, b, who=ME):
        return [self.s(b, "busy", 0), take(SYSTEM, self.R.d["mark"], self.at(b, "arena"))]

    def begin(self, b):
        return [move(ME, self.R.runner, f"r{self.n} door{b}", self.at(b, "pad1")), self.s(b, "aux", 1), self.s(b, "cyc", 24), make(SYSTEM, self.R.d["mark"], self.at(b, "pad1"))]

    def build(self):
        super().build()
        R = self.R
        for k, need in enumerate(R.scale(self.m["need"]), 1):
            all_in = self.play + [is_("here", k), is_("inside", k)]
            R.sys(all_in, [put("hold", "Add", 1), f'Set Resources("{TEAM}", Add, 1, gas)'])
            R.sys(self.play + [is_("here", k), var("inside", "At most", k - 1)], [set_("hold", 0), f'Set Resources("{TEAM}", Set To, 0, gas)'])
            R.sys(all_in + [var("hold", "At least", need)], [set_("open", 1)])
        R.folk(self.play + [is_("open", 1), is_("ok", 0, ME), bring(ME, R.runner, "Anywhere")],
               [set_("ok", 1, ME), set_("in", 0, ME), move(ME, R.runner, "Anywhere", self.next), gas("Set To", 0), f'Center View("{self.next}")', R.text("pass"), R.wav("pass")])
        R.sys(self.play + [is_("open", 1)], [f'Remove Unit("{SYSTEM}", "{R.d["mark"]}")'])

    def rules(self, b):
        R, m, mark, runner = self.R, self.m, self.R.d["mark"], self.R.runner
        now = self.me(b)
        R.folk(now, [put("inside", "Add", 1)])
        # 모두 들어온 뒤(hold 1부터)에만 표시가 움직인다
        go = now + [var("hold", "At least", 1), is_("open", 0)]
        R.folk(now + [is_("hold", 1)], [self.s(b, "step", self.m["grace"])])
        R.folk(go, [self.s(b, "cyc", 1, "Subtract"), self.s(b, "step", 1, "Subtract")] + R.dice(2))
        for side in (1, 2):
            pad = self.at(b, f"pad{side}")
            R.folk(go + [self.v(b, "aux", "Exactly", side), self.v(b, "step", "At most", 0), none(ME, runner, pad)], self.fail(b))
        for side in (1, 2):
            other = 3 - side
            R.folk(go + [self.v(b, "cyc", "At most", 0), self.v(b, "aux", "Exactly", side)],
                   [self.s(b, "aux", other), self.s(b, "cyc", 999), self.s(b, "step", m["grace"]), take(SYSTEM, mark, self.at(b, "arena")),
                    make(SYSTEM, mark, self.at(b, f"pad{other}")), R.wav("warn")])
        for v, gap in enumerate(m["gaps"]):
            R.folk(go + [self.v(b, "cyc", "At least", 990)] + R.face(2, v), [self.s(b, "cyc", gap)])


KINDS = {"bays": Bays, "order": Order_, "pick": Pick, "siege": Siege, "kite": Kite, "gun": Gun, "sync": Sync}
