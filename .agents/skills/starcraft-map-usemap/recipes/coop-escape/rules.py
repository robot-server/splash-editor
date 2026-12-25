"""섬 탈출의 규칙을 트리거 글로 옮긴다.

한 바퀴(약 0.08초)는 사람(P1~P4) → P7 → P8 차례로 돈다. 값을 바꾸는 큰 흐름은 모두 P8 의
맨 뒤에 있고 한 바퀴에 한 번만 넘어간다. 그래서 어느 트리거든 단계 값을 꼭 한 바퀴씩 본다.
과제는 kind 마다 함수 하나다. data/stages.json 에 줄을 더하면 같은 과제를 다른 섬에서 또 쓴다.
"""
from __future__ import annotations

import re

SYSTEM, PROPS = "Player 8", "Player 7"       # 적과 진행 / 표시·발판·보급 상자
ME = "Current Player"
SEP = "\n\n//-----------------------------------------------------------------//\n\n"

READY, START, FIGHT = 1, 17, 100
CLEARED, CLEARED_END, FAILED, FAILED_END, WON, LOST = 200, 245, 300, 345, 400, 401
PHASES = {"READY": READY, "FIGHT": FIGHT, "CLEARED": CLEARED, "FAILED": FAILED, "WON": WON, "LOST": LOST}
FILL = 14                                    # 유닛을 채우는 바퀴 수. 한 바퀴에 하나씩 늘어도 9기가 찬다

# 값을 담는 칸(Player 8 의 죽은 수). 이 맵에 나올 일이 없는 건물이라 저절로 바뀌지 않는다.
VARS = {
    "phase": "Protoss Temple", "stage": "Psi Disrupter", "party": "Ion Cannon", "supply": "Power Generator",
    "beat": "Overmind Cocoon", "sub": "Stasis Cell/Prison", "round": "Zerg Overmind", "step": "Warp Gate",
    "mode": "Protoss Fleet Beacon", "last": "Protoss Observatory", "want": "Protoss Arbiter Tribunal",
    "done": "Protoss Templar Archives", "fill": "Protoss Cybernetics Core", "news": "Zerg Defiler Mound",
    "show": "Zerg Queen's Nest", "pulse": "Zerg Ultralisk Cavern", "crate": "Zerg Hydralisk Den",
    "lock": "Terran Academy", "slot": "Terran Armory", "turn": "Terran Science Facility",
    "why": "Zerg Evolution Chamber", "event": "Zerg Spawning Pool",
    "a1": "Terran Factory", "a2": "Terran Starport", "a3": "Terran Engineering Bay",
    "a4": "Protoss Citadel of Adun", "a5": "Protoss Robotics Support Bay",
}
CHARGED = "Terran Refinery"                  # 사람마다 따로 세는 칸: 충전 발판에서 내려왔는지
SPARE = ("Protoss Forge", "Protoss Stargate", "Protoss Gateway", "Terran Barracks", "Terran Bunker")
MEMO = ("a1", "a2", "a3", "a4", "a5")
NEWS = {"crate": 1, "refill": 2, "time": 3, "wrong": 4, "right": 5, "pad_empty": 6, "armed": 7, "wave": 8}
SOUND = {"crate": "TRescue", "refill": "PRescue", "time": "Transmission", "wrong": "Buzz", "right": "Button",
         "pad_empty": "Buzz", "armed": "Button", "wave": "ZRescue"}
MAX_ACTIONS = 63


def esc(text: str) -> str:
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\\r\\n")
        elif ch in '"\\':
            out.append("\\" + ch)
        else:
            out.append(f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(body) > MAX_ACTIONS + 1 or len(conditions) > 16:
        raise ValueError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개입니다. 16개, 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def wav(name: str) -> str:
    return f'Play WAV("sound\\\\Misc\\\\{name}.wav", 0)'


class Rules:
    def __init__(self, game: dict, say):
        self.game, self.say = game, say
        self.people = [f"Player {i}" for i in range(1, game["players"] + 1)]
        self.unit = {r: s["unit"] for r, s in game["roles"].items()}
        self.sizes = range(1, game["players"] + 1)
        self.human, self.system = [], []     # 사람 트리거, P8 트리거

    # --- 짧은 말 ---
    def var(self, name, how, n):
        return f'Deaths("{SYSTEM}", "{VARS[name]}", {how}, {n})'

    def is_(self, name, n):
        return self.var(name, "Exactly", n)

    def put(self, name, how, n):
        return f'Set Deaths("{SYSTEM}", "{VARS[name]}", {how}, {n})'

    def set_(self, name, n):
        return self.put(name, "Set To", n)

    def text(self, key, **kw):
        return f'Display Text Message(Always Display, "{esc(self.say(key, **kw))}")'

    def add(self, *args, **kw):              # 사람마다 도는 트리거
        self.human.append(trig(self.people, *args, **kw))

    def sys(self, *args, **kw):              # P8 이 도는 트리거
        self.system.append(trig([SYSTEM], *args, **kw))

    def create(self, owner, role, n, where):
        return f'Create Unit("{owner}", "{self.unit[role]}", {n}, "{where}")'

    def kill_at(self, owner, unit, where, n="All"):
        return f'Kill Unit At Location("{owner}", "{unit}", {n}, "{where}")'

    def news(self, key):
        return self.set_("news", NEWS[key])

    def by_party(self, conds, counts, make):
        """사람 수마다 다른 수를 쓰는 P8 트리거. 같은 수는 한 트리거로 묶는다."""
        p = 1
        while p <= len(self.sizes):
            q = p
            while q < len(self.sizes) and counts[q] == counts[p - 1]:
                q += 1
            size = [self.var("party", "At least", p)] if q == len(self.sizes) else \
                [self.is_("party", p)] if p == q else \
                [self.var("party", "At least", p), self.var("party", "At most", q)]
            self.sys(conds + size, make(counts[p - 1]))
            p = q + 1

    # --- 전체 ---
    def build(self, extra: str = "") -> str:
        g, out = self.game, []
        for p in self.people:
            out.append(trig([p], [], [f'Set Alliance Status("{q}", Allied Victory)' for q in self.people if q != p]
                            + [f'Set Alliance Status("{PROPS}", Ally)', f'Set Alliance Status("{SYSTEM}", Enemy)',
                               f'Set Mission Objectives("{esc(self.say("objectives"))}")',
                               self.text("intro"), 'Center View("radio")'], keep=False))
        out.append(trig([PROPS], [], [f'Set Alliance Status("{q}", Ally)' for q in self.people + [SYSTEM]], keep=False))
        out.append(trig([SYSTEM], [], [f'Set Alliance Status("{PROPS}", Ally)']
                        + [f'Set Alliance Status("{q}", Enemy)' for q in self.people]
                        + [self.set_("supply", g["supplies"])], keep=False))
        self.common_people()
        self.common_head()
        for n, stage in enumerate(g["stages"], 1):
            self.roster(n, stage)
            getattr(self, "kind_" + stage["kind"])(n, stage, [self.is_("phase", FIGHT), self.is_("stage", n)])
        out += self.human + self.system
        if extra.strip():                    # 얹은 트리거. 흐름보다 앞이라 모든 순간을 본다
            out.append(fill(extra, g).strip())
        self.system = []
        self.flow()
        hyper = trig([SYSTEM], [], ["Wait(0)"] * 63)
        return SEP.join(out + self.system + [hyper] * 3)

    def common_people(self):
        g = self.game
        radio = self.unit["radio"]
        for n in range(g["supplies_max"] + 1):    # 미네랄 칸은 남은 보급, 가스 칸은 지금 섬의 진행
            self.add([self.is_("supply", n)], [f'Set Resources("{ME}", Set To, {n}, ore)'])
        self.add([self.is_("pulse", 1)], [f'Set Resources("{ME}", Add, 1, gas)'])
        kinds = dict.fromkeys(self.unit[r] for s in g["stages"] for r in s["roster"])
        kinds[self.unit["crew"]] = None
        self.add([self.is_("phase", READY)],
                 [self.put("party", "Add", 1), f'Set Resources("{ME}", Set To, 0, gas)',
                  f'Move Unit("{ME}", "{radio}", All, "Anywhere", "radio")']
                 + [f'Remove Unit("{ME}", "{u}")' for u in kinds])
        for key, code in NEWS.items():
            self.add([self.is_("show", code)], [self.text(key), wav(SOUND[key])])

        # 무전: 보급을 써서 지금 섬을 버틴다
        for n, stage in enumerate(g["stages"], 1):
            if stage["kind"] == "ferry":         # 가라앉는 때도 함께 늦춘다
                self.add([self.is_("phase", FIGHT), self.is_("stage", n), self.var("supply", "At least", g["time_cost"]),
                          self.at_radio("time")], [self.put("beat", "Subtract", g["time_bonus"] * 8)])
        for pad, cost, act in (("refill", g["refill_cost"], [self.set_("fill", FILL)]),
                               ("time", g["time_cost"], [f'Set Countdown Timer(Add, {g["time_bonus"]})'])):
            back = f'Move Unit("{ME}", "{radio}", All, "Anywhere", "radio")'
            here = self.at_radio(pad)
            self.add([self.is_("phase", FIGHT), here, self.var("supply", "At most", cost - 1)],
                     [self.text("no_supply"), wav("Buzz"), back])
            self.add([self.is_("phase", FIGHT), here, self.var("supply", "At least", cost)],
                     [self.put("supply", "Subtract", cost), self.news(pad), back] + act)
            for how, k in (("At most", FIGHT - 1), ("At least", FIGHT + 1)):
                self.add([self.var("phase", how, k), here], [self.text("not_now"), back])

        # 단계 알림
        for n, stage in enumerate(g["stages"], 1):
            self.add([self.is_("phase", 4), self.is_("stage", n)],
                     [f'Center View("s{n} start")', self.text("stage_line", number=n, **self.say.stage(stage)),
                      wav("Transmission")])
            self.add([self.is_("phase", CLEARED), self.is_("stage", n)],
                     [self.text("cleared", number=n, left=len(g["stages"]) - n, **self.say.stage(stage)), wav("TRescue")])
            for why, key in ((1, "wiped"), (2, "timeout")):
                self.add([self.is_("phase", FAILED), self.is_("why", why), self.is_("stage", n)],
                         [self.text(key, number=n, **self.say.stage(stage)), wav("Buzz")])
        self.add([self.is_("phase", WON)], [self.text("victory"), "Victory()"], keep=False)
        self.add([self.is_("phase", LOST)], [self.text("defeat"), "Defeat()"], keep=False)

    def at_radio(self, pad):
        return f'Bring("{ME}", "{self.unit["radio"]}", "{pad}", At least, 1)'

    def common_head(self):
        """P8 이 바퀴마다 먼저 하는 일."""
        self.sys([], [self.set_(k, 0) for k in ("show", "pulse", "lock")]
                 + ['Set Switch("Switch 1", randomize)', 'Set Switch("Switch 2", randomize)'])
        self.sys([self.is_("phase", READY)],
                 [self.set_(k, 0) for k in ("beat", "sub", "round", "step", "mode", "last", "want", "done", "news",
                                            "why", "event", "turn", *MEMO)]
                 + [self.set_("fill", FILL), self.set_("slot", 1)]
                 + [f'Remove Unit("{SYSTEM}", "{self.unit[r]}")' for r in ("brute", "swarm", "beast")])
        for t in (READY, CLEARED, FAILED):
            self.sys([self.is_("phase", t)], [f'Remove Unit("{PROPS}", "{self.unit[r]}")' for r in ("marker", "guide")])
        self.sys([self.is_("phase", FIGHT)], [self.put("beat", "Add", 1), self.put("sub", "Add", 1)])

    def roster(self, n, stage):
        """들어온 사람 수에 맞춰 유닛을 준다. 모자란 만큼만 만들어 무전으로 채울 때도 같이 쓴다."""
        here = self.is_("stage", n)
        fill_on = self.var("fill", "At least", 1)
        for role, counts in stage["roster"].items():
            for k in range(1, max(counts[:len(self.sizes)]) + 1):
                most = max(p for p in self.sizes if counts[p - 1] >= k)
                size = [self.var("party", "At most", most)] if most < len(self.sizes) else []
                self.add([fill_on, here, f'Command("{ME}", "{self.unit[role]}", Exactly, {k - 1})'] + size,
                         [self.create(ME, role, 1, f"s{n} start")])
        units = [self.unit[r] for r in stage["roster"]]
        self.add([fill_on, here], [f'Modify Unit Hit Points("{ME}", "{u}", 100, 0, "Anywhere")' for u in units]
                 + [f'Modify Unit Shield Points("{ME}", "{u}", 100, 0, "Anywhere")' for u in units])
        if "energy" in stage:
            magic = self.unit["caster" if "caster" in stage["roster"] else "sneak"]
            for how, k, amount in (("At most", FIGHT - 1, stage["energy"]), ("Exactly", FIGHT, stage["refill_energy"])):
                self.add([fill_on, here, self.var("phase", how, k)],
                         [f'Modify Unit Energy("{ME}", "{magic}", {amount}, 0, "Anywhere")'])
        g = self.game
        self.add([self.is_("phase", FIGHT), here, self.is_("crate", 0),
                  f'Bring("{ME}", "{self.unit[stage["key"]]}", "s{n} crate", At least, 1)'],
                 [self.set_("crate", 1), self.put("supply", "Add", g["crate_gain"]), self.news("crate"),
                  f'Remove Unit At Location("{PROPS}", "Protoss Flag Beacon", All, "s{n} crate")'])

    def chase(self, n, F, slot, role, foes):
        """적이 한 사람을 slot 바퀴 동안 쫓고 다음 사람으로 넘어간다. 살아 있는 사람만 쫓는다."""
        size = len(self.people)
        unit = self.unit[role]
        for i, p in enumerate(self.people, 1):
            mine = F + [self.is_("slot", i), f'Command("{ME}", "{unit}", At least, 1)']
            self.human.append(trig([p], mine, [f'Move Location("{ME}", "{unit}", "s{n} zone", "chase")']))
            self.sys(F + [self.is_("slot", i), self.is_("turn", 0), f'Command("{p}", "{unit}", At least, 1)'],
                     [f'Order("{SYSTEM}", "{self.unit[f]}", "s{n} zone", "chase", attack)' for f in foes])
        self.sys(F, [self.put("turn", "Add", 1)])
        self.sys(F + [self.var("turn", "At least", 12)], [self.set_("turn", 0), self.put("event", "Add", 12)])
        self.sys(F + [self.var("event", "At least", slot)], [self.set_("event", 0), self.put("slot", "Add", 1)])
        for i, p in enumerate(self.people, 1):   # 없거나 쓰러진 사람은 건너뛴다
            self.sys(F + [self.is_("slot", i), f'Command("{p}", "{unit}", Exactly, 0)'], [self.put("slot", "Add", 1)])
        self.sys(F + [self.var("slot", "At least", size + 1)], [self.set_("slot", 1)])

    def pulse(self):
        return self.set_("pulse", 1)

    # --- 과제 ---
    def kind_bombs(self, n, s, F):
        """표시가 뜬 칸에 곧 화산탄이 떨어진다. 표시 없는 칸으로 옮겨 가며 끝까지 간다."""
        T = s["period"]
        self.sys(F + [self.var("sub", "At least", T * len(s["volleys"]) + 1)], [self.set_("sub", 1)])
        for v, volley in enumerate(s["volleys"]):
            hot = [i for i, ch in enumerate("".join(volley), 1) if ch == "x"]
            self.sys(F + [self.is_("sub", v * T + 1)], [self.create(PROPS, "marker", 1, f"s{n} c{i}") for i in hot])
            boom = F + [self.is_("sub", v * T + 1 + s["warn"])]
            self.add(boom, [self.kill_at(ME, "Any unit", f"s{n} k{i}") for i in hot])
            self.sys(boom, [f'Kill Unit("{PROPS}", "{self.unit["marker"]}")'])
        self.add(F + [f'Bring("{ME}", "{self.unit[s["key"]]}", "s{n} goal", At least, 1)'], [self.set_("done", 1)])

    def kind_memory(self, n, s, F):
        """안내 유닛이 뜬 차례를 외워 발판을 밟는다. mode: 1 뽑기, 2 보여 주기, 3 밟기."""
        top, pads, flash = max(s["rounds"]), range(1, 5), s["flash"]
        self.sys(F + [self.is_("round", 0), self.var("beat", "At least", 30)],
                 [self.set_("round", 1), self.set_("mode", 1), self.set_("step", 1)])
        # 뽑기: 앞과 같은 발판이 나오면 다음 바퀴에 다시 뽑는다
        roll = F + [self.is_("mode", 1)]
        for i in range(1, top + 1):
            for v in pads:
                b1, b2 = ("set" if (v - 1) & b else "not set" for b in (1, 2))
                self.sys(roll + [self.is_("step", i), f'Switch("Switch 1", {b1})', f'Switch("Switch 2", {b2})'],
                         [self.set_(MEMO[i - 1], v)])
        for i in range(2, top + 1):
            for v in pads:
                self.sys(roll + [self.is_("step", i), self.is_(MEMO[i - 1], v), self.is_(MEMO[i - 2], v)],
                         [self.set_(MEMO[i - 1], 0)])
        for i in range(top, 0, -1):
            self.sys(roll + [self.is_("step", i), self.var(MEMO[i - 1], "At least", 1)], [self.set_("step", i + 1)])
        self.sys(roll + [self.is_("step", top + 1)], [self.set_("mode", 2), self.set_("sub", 0)])
        # 보여 주기
        show = F + [self.is_("mode", 2)]
        for i in range(1, top + 1):
            t = 10 + (i - 1) * flash
            rounds = [r for r, size in enumerate(s["rounds"], 1) if size >= i]
            on = show + [self.is_("sub", t), self.var("round", "At least", min(rounds))]
            for v in pads:
                self.sys(on + [self.is_(MEMO[i - 1], v)], [self.create(PROPS, "guide", 1, f"s{n} pad{v}")])
                self.add(show + [self.is_("sub", t), self.var("round", "At least", min(rounds)), self.is_(MEMO[i - 1], v)],
                         [f'Minimap Ping("s{n} pad{v}")', wav("Button")])
            self.sys(show + [self.is_("sub", t + flash - 3)], [f'Remove Unit("{PROPS}", "{self.unit["guide"]}")'])
        for r, size in enumerate(s["rounds"], 1):
            self.sys(show + [self.is_("round", r), self.var("sub", "At least", 10 + size * flash)],
                     [self.set_("mode", 3), self.set_("sub", 0), self.set_("step", 1), self.set_("last", 0)])
        # 밟기. want 는 지금 밟을 발판이다
        go = F + [self.is_("mode", 3)]
        self.sys(go, [self.set_("want", 0)])
        for i in range(1, top + 1):
            for v in pads:
                self.sys(go + [self.is_("step", i), self.is_(MEMO[i - 1], v)], [self.set_("want", v)])
        for v in pads:
            on = f'Bring("{ME}", "{self.unit[s["key"]]}", "s{n} pad{v}", At least, 1)'
            self.add(go + [self.is_("want", v), on],
                     [self.set_("want", 0), self.set_("last", v), self.put("step", "Add", 1), self.news("right")])
            for a in ((("At most", v - 1), ("At least", v + 1))):
                for b in ((("At most", v - 1), ("At least", v + 1))):
                    self.add(go + [on, self.var("sub", "At least", 30), self.var("want", "At least", 1),
                                   self.var("want", *a), self.var("last", *b)],
                             [self.kill_at(ME, "Any unit", f"s{n} pad{v}"), self.set_("want", 0), self.set_("mode", 2),
                              self.set_("sub", 0), self.news("wrong")])
        for r, size in enumerate(s["rounds"], 1):
            last = r == len(s["rounds"])
            self.sys(go + [self.is_("round", r), self.is_("step", size + 1)],
                     [self.pulse()] + ([self.set_("done", 1), self.set_("mode", 0)] if last else
                                       [self.put("round", "Add", 1), self.set_("mode", 1), self.set_("step", 1)]
                                       + [self.set_(m, 0) for m in MEMO]))

    def kind_kite(self, n, s, F):
        """붙으면 죽는 적을 거리를 벌리며 모두 잡는다."""
        used = [r for r in ("brute", "swarm") if any(r in w for w in s["waves"])]
        self.sys(F + [self.is_("round", 0)], [self.set_("round", 1), self.set_("sub", 0)])
        for w, wave in enumerate(s["waves"], 1):
            now = F + [self.is_("round", w)]
            for role, counts in wave.items():
                self.by_party(now + [self.is_("sub", 24)], counts,
                              lambda c, role=role: [self.create(SYSTEM, role, c, f"s{n} den")])
            self.sys(now + [self.is_("sub", 24)], [self.news("wave")])
            self.sys(now + [self.var("sub", "At least", 40)]
                     + [f'Command("{SYSTEM}", "{self.unit[r]}", Exactly, 0)' for r in used],
                     [self.pulse(), self.set_("sub", 0)]
                     + [self.set_("done", 1) if w == len(s["waves"]) else self.set_("round", w + 1)])
        self.chase(n, F, s["slot"], s["key"], used)

    def kind_stealth(self, n, s, F):
        """숨을 수 있는 시간이 짧다. 언제 숨을지 재어 가며 포탑 앞을 지난다."""
        unit = self.unit[s["key"]]
        there = f'Bring("{SYSTEM}", "{self.unit["sensor"]}", "s{n} sensor", Exactly, 0)'
        self.sys([self.is_("phase", READY), self.is_("stage", n), there], [self.create(SYSTEM, "sensor", 1, f"s{n} sensor")])
        self.sys([self.is_("phase", READY + 2), self.is_("stage", n)],
                 [f'Modify Unit Hit Points("{SYSTEM}", "{self.unit["sensor"]}", 100, 0, "s{n} sensor")'])
        off = [f'Bring("{ME}", "{unit}", "s{n} charger{i}", Exactly, 0)' for i in range(1, len(s["chargers"]) + 1)]
        self.add(F + off, [f'Set Deaths("{ME}", "{CHARGED}", Set To, 0)'])
        for i in range(1, len(s["chargers"]) + 1):
            # 올라설 때 한 번만 채운다. 서 있는 내내 채우면 숨은 채로 나가 끝까지 안 들킨다
            self.add(F + [f'Deaths("{ME}", "{CHARGED}", Exactly, 0)', f'Bring("{ME}", "{unit}", "s{n} charger{i}", At least, 1)'],
                     [f'Set Deaths("{ME}", "{CHARGED}", Set To, 1)', wav("PRescue"),
                      f'Modify Unit Energy("{ME}", "{unit}", {s["energy"]}, 0, "s{n} charger{i}")',
                      f'Modify Unit Hit Points("{ME}", "{unit}", 100, 0, "s{n} charger{i}")'])
        self.add(F + [f'Bring("{ME}", "{unit}", "s{n} goal", At least, 1)'], [self.set_("done", 1)])

    def kind_hold(self, n, s, F):
        """발판 셋을 모두 밟고 있어야 충전된다. 몰려오는 쪽으로 사람을 나눠 옮긴다."""
        flags = MEMO[:len(s["pads"])]
        for i, flag in enumerate(flags, 1):
            self.add(F + [f'Bring("{ME}", "{self.unit[s["key"]]}", "s{n} pad{i}", At least, 1)'], [self.set_(flag, 1)])
        full = [self.is_(flag, 1) for flag in flags]
        self.sys(F + full, [self.put("step", "Add", 1), self.set_("mode", 1)])
        for flag in flags:
            self.sys(F + [self.is_(flag, 0), self.is_("mode", 1)], [self.set_("mode", 0), self.news("pad_empty")])
        self.sys(F, [self.set_(flag, 0) for flag in flags])
        self.sys(F + [self.var("step", "At least", 12)], [self.set_("step", 0), self.put("round", "Add", 1), self.pulse()])
        self.sys(F + [self.var("round", "At least", s["need"])], [self.set_("done", 1)])
        for k, gates in enumerate(s["plan"]):
            t = 24 + k * s["every"]              # 먼저 알리고 warn 바퀴 뒤에 나온다. 그 사이에 옮긴다
            at = F + [self.is_("beat", t + s["warn"])]
            for i, gate in enumerate(gates):
                counts = [hold_wave(s, k, p)[i] for p in self.sizes]
                self.by_party(at, counts, lambda c, gate=gate: [
                    self.create(SYSTEM, "swarm", c, f"s{n} gate{gate}"),
                    f'Order("{SYSTEM}", "{self.unit["swarm"]}", "s{n} gate{gate}", "s{n} pad{gate}", attack)'])
            self.add(F + [self.is_("beat", t)], [f'Minimap Ping("s{n} gate{gate}")' for gate in gates] + [wav("ZRescue")])
        end = 24 + s["warn"] + len(s["plan"]) * s["every"]
        self.sys(F + [self.is_("beat", end)], [self.set_("beat", end - 1 - 3 * s["every"])])

    def kind_lure(self, n, s, F):
        """때려서는 못 잡는 괴물을 덫으로 꾀어 들인다. 레버를 밟으면 덫이 잠깐 켜진다."""
        beast = self.unit["beast"]
        self.sys(F, [f'Set Invincibility("{SYSTEM}", "{beast}", "Anywhere", enabled)'])
        for most in sorted(set(s["at_once"])):
            size = [p for p in self.sizes if s["at_once"][p - 1] == most]
            if size:
                self.sys(F + [self.var("sub", "At least", 36), f'Command("{SYSTEM}", "{beast}", At most, {most - 1})',
                              self.var("party", "At least", size[0]), self.var("party", "At most", size[-1])],
                         [self.create(SYSTEM, "beast", 1, f"s{n} den"), self.set_("sub", 0)])
        self.sys(F + [self.var("want", "At least", 1)], [self.set_("want", 0)])
        for i in range(1, len(s["traps"]) + 1):
            t, rest, full = MEMO[i - 1], s["rest"], s["rest"] + s["armed"]
            trap, marker = f"s{n} trap{i}", self.unit["marker"]
            self.add(F + [self.is_(t, 0), f'Bring("{ME}", "{self.unit[s["key"]]}", "s{n} lever{i}", At least, 1)'],
                     [self.set_(t, full), self.news("armed"), f'Minimap Ping("{trap}")'])
            self.add(F + [self.is_("want", i)], [self.kill_at(ME, "Any unit", trap)])
            self.sys(F + [self.is_(t, full)], [self.create(PROPS, "marker", 1, trap)])
            self.sys(F + [self.var(t, "At least", 1)], [self.put(t, "Subtract", 1)])
            self.sys(F + [self.is_(t, rest)], [f'Remove Unit At Location("{PROPS}", "{marker}", All, "{trap}")'])
            self.sys(F + [self.var(t, "At least", rest + 1), f'Bring("{SYSTEM}", "{beast}", "{trap}", At least, 1)'],
                     [self.kill_at(SYSTEM, beast, trap, 1), self.kill_at(PROPS, marker, trap), self.set_(t, rest - 1),
                      self.set_("want", i), self.put("round", "Add", 1), self.pulse(), self.set_("sub", 0)])
        for p in self.sizes:
            self.sys(F + [self.is_("party", p), self.var("round", "At least", s["kills"][p - 1])], [self.set_("done", 1)])
        self.chase(n, F, s["slot"], s["key"], ["beast"])

    def kind_swarm(self, n, s, F):
        """원거리 공격을 막는 구름을 깔고 포대를 부순다. 마나가 모자라면 아군을 먹여 채운다."""
        gun = self.unit["battery"]
        for i, (_pos, least) in enumerate(batteries(s), 1):
            here = f"s{n} gun{i}"
            gone = f'Bring("{SYSTEM}", "{gun}", "{here}", Exactly, 0)'
            base = [self.is_("phase", READY), self.is_("stage", n)]
            self.sys(base + [gone, self.var("party", "At least", least)], [self.create(SYSTEM, "battery", 1, here)])
            if least > 1:
                self.sys(base + [self.var("party", "At most", least - 1)],
                         [f'Remove Unit At Location("{SYSTEM}", "{gun}", All, "{here}")'])
        for what in ("Hit", "Shield"):
            self.sys([self.is_("phase", READY + 2), self.is_("stage", n)],
                     [f'Modify Unit {what} Points("{SYSTEM}", "{gun}", 100, 0, "s{n} zone")'])
        self.sys(F + [f'Bring("{SYSTEM}", "{gun}", "s{n} core", Exactly, 0)'], [self.set_("done", 1)])

    def kind_ferry(self, n, s, F):
        """섬이 하나씩 가라앉는다. 남은 사람을 태워 갑판에 내려놓는다."""
        crew = self.unit["crew"]
        for p in self.sizes:
            self.add([self.is_("phase", 8), self.is_("stage", n), self.is_("party", p)],
                     [self.create(ME, "crew", s["people"][p - 1], f"s{n} islet{i}") for i in range(1, len(s["islets"]) + 1)])
        orders = ferry_orders(s)
        for k in range(4):
            b1, b2 = ("set" if k & b else "not set" for b in (1, 2))
            self.sys([self.is_("phase", READY + 1), self.is_("stage", n), f'Switch("Switch 1", {b1})',
                      f'Switch("Switch 2", {b2})'], [self.set_("mode", k + 1)])
        for k, order in enumerate(orders, 1):
            for j, islet in enumerate(order):
                t, where = s["first_sink"] + j * s["sink_every"], f"s{n} islet{islet + 1}"
                warn = F + [self.is_("mode", k), self.is_("beat", t - s["sink_warn"])]
                self.sys(warn, [self.create(PROPS, "marker", 3, where)])
                self.add(warn, [f'Minimap Ping("{where}")', wav("Buzz")])
                self.add(F + [self.is_("mode", k), self.is_("beat", t)], [self.kill_at(ME, crew, where)])
                self.sys(F + [self.is_("mode", k), self.is_("beat", t)], [self.kill_at(PROPS, self.unit["marker"], where)])
        self.add(F + [f'Bring("{ME}", "{crew}", "s{n} deck", At least, 1)'],
                 [f'Remove Unit At Location("{ME}", "{crew}", 1, "s{n} deck")', self.put("event", "Add", 1)])
        self.sys(F + [self.var("event", "At least", 1)],
                 [self.put("event", "Subtract", 1), self.put("round", "Add", 1), self.pulse()])
        for p in self.sizes:
            self.sys(F + [self.is_("party", p), self.var("round", "At least", s["need"][p - 1])], [self.set_("done", 1)])

    # --- 흐름 ---
    def flow(self):
        """단계 넘김. lock 이 있어 한 바퀴에 한 번만 넘어간다."""
        g = self.game
        free = self.is_("lock", 0)

        def move(conds, actions, **kw):
            self.sys([free] + conds, [self.set_("lock", 1)] + actions, **kw)
        self.sys([self.var("supply", "At least", g["supplies_max"] + 1)], [self.set_("supply", g["supplies_max"])])
        self.sys([self.var("fill", "At least", 1)], [self.put("fill", "Subtract", 1)])
        for code in NEWS.values():
            self.sys([self.is_("news", code)], [self.set_("show", code), self.set_("news", 0)])
        F = [self.is_("phase", FIGHT)]
        begin = [self.set_("phase", READY), self.set_("party", 0)]
        move(F + [self.is_("done", 1)], [self.set_("phase", CLEARED), "Set Countdown Timer(Set To, 0)"])
        for n, s in enumerate(g["stages"], 1):
            move(F + [self.is_("stage", n), self.is_("fill", 0)]
                 + [f'Command("{p}", "{self.unit[s["key"]]}", Exactly, 0)' for p in self.people],
                 [self.set_("phase", FAILED), self.set_("why", 1), "Set Countdown Timer(Set To, 0)"])
            move([self.is_("phase", START), self.is_("stage", n)],
                 [self.set_("phase", FIGHT), f'Set Countdown Timer(Set To, {s["limit"]})'])
        move(F + [self.var("beat", "At least", 24), "Countdown Timer(At most, 0)"],
             [self.set_("phase", FAILED), self.set_("why", 2)])
        move([self.is_("phase", CLEARED_END), self.is_("stage", len(g["stages"]))], [self.set_("phase", WON)])
        move([self.is_("phase", CLEARED_END)], [self.put("stage", "Add", 1), self.set_("crate", 0)] + begin)
        move([self.is_("phase", FAILED_END), self.var("supply", "At most", g["retry_cost"] - 1)], [self.set_("phase", LOST)])
        move([self.is_("phase", FAILED_END)], [self.put("supply", "Subtract", g["retry_cost"])] + begin)
        for low, high in ((READY, START - 1), (CLEARED, CLEARED_END - 1), (FAILED, FAILED_END - 1)):
            move([self.var("phase", "At least", low), self.var("phase", "At most", high)], [self.put("phase", "Add", 1)])
        self.sys([self.is_("phase", 0), self.is_("stage", 0)], [self.put("beat", "Add", 1)])
        move([self.is_("phase", 0), self.var("beat", "At least", g["intro_ticks"])], [self.set_("stage", 1)] + begin, keep=False)


# --- 데이터에서 셈하는 것. 트리거와 모의(balance.py)가 함께 쓴다 ---

def bomb_cells(s: dict) -> list[tuple[int, int]]:
    """낙하 칸의 왼쪽 위 좌표. volleys 의 글자 차례와 같다."""
    x0, y0, size = *s["grid"], s["cell"]
    rows = [r for r in s["volleys"][0] if len(r) > 1]
    return ([(x0 + c * size, y0 + r * size) for r, row in enumerate(rows) for c in range(len(row))]
            + [tuple(c) for c in s["extra_cells"]])


def bomb_reach(s: dict) -> list[tuple[int, int, int, int]]:
    """칸마다 터질 때 죽는 상자. 맨 윗줄과 맨 아랫줄은 물가까지 넓혀 옆으로 돌아가지 못하게 한다.
    상자를 둔 턱만 쉬어 가는 자리로 남긴다."""
    size, rows = s["cell"], len([r for r in s["volleys"][0] if len(r) > 1])
    top, low, wide = s["grid"][1], s["grid"][1] + (rows - 1) * size, 4
    out = []
    for i, (x, y) in enumerate(bomb_cells(s)):
        lane = i < len(bomb_cells(s)) - len(s["extra_cells"])
        ledge = abs(x + size / 2 - s["crate"][0]) < 5
        up, down = wide if lane and y == top and not ledge else 0, wide if lane and y == low else 0
        out.append((x, y - up, size, size + up + down))
    return out


def hold_wave(s: dict, k: int, party: int) -> list[int]:
    """k 번째 물결에서 입구마다 나올 수."""
    total, gates = s["size"][party - 1] + s["grow"] * k, len(s["plan"][k])
    return [(total + i) // gates for i in range(gates)]


def batteries(s: dict) -> list[tuple[list[int], int]]:
    """(자리, 몇 명부터 놓는지)"""
    return [(p, 1) for p in s["targets"] + [s["lone"]]] + [(p, 2) for p in s["more_targets"]]


def ferry_orders(s: dict) -> list[list[int]]:
    """가라앉는 차례 네 가지 (0 부터 센 섬 번호). 섬을 한 방향으로 도는 것만으로는 못 맞추게 섞어 둔다."""
    return [[i - 1 for i in order] for order in s["orders"]]


def names(game: dict) -> dict:
    """얹는 트리거 글에서 쓰는 이름표."""
    out = {k: f'"{SYSTEM}", "{v}"' for k, v in VARS.items()}
    out.update({k: str(v) for k, v in PHASES.items()})
    out.update({"unit:" + r: f'"{s["unit"]}"' for r, s in game["roles"].items()})
    out.update({"stage:" + s["id"]: str(i) for i, s in enumerate(game["stages"], 1)})
    out.update({"spare" + str(i): f'"{SYSTEM}", "{u}"' for i, u in enumerate(SPARE, 1)})
    out.update(people=",".join(f'"Player {i}"' for i in range(1, game["players"] + 1)), SYSTEM=f'"{SYSTEM}"')
    return out


def fill(extra: str, game: dict) -> str:
    table = names(game)

    def one(m):
        if m[1] not in table:
            raise ValueError(f"얹는 트리거에 모르는 이름표가 있습니다: {{{{{m[1]}}}}}. "
                             f"쓸 수 있는 것: {', '.join(sorted(table))}")
        return table[m[1]]
    return re.sub(r"\{\{([^{}]+)\}\}", one, extra)
