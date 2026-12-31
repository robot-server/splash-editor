"""트리거. 값과 자리와 글은 모두 설계에서 받는다.

한 바퀴에서 사람(P1~P6)의 트리거가 먼저, 진행을 맡은 P8 의 트리거가 나중에 돈다. 단계를 여는 OPEN 은 꼭 한 바퀴만
머물러, 그 바퀴에 사람마다 복권을 받고 싸움터가 치워진다.
"""
from __future__ import annotations

import math

import balance
import design as plan
import fight
import scmap

ME, BOSS = "Current Player", f"Player {plan.SYSTEM}"
WAIT, OPEN, PREP, SPAWN, RISE, FIGHT, NEXT, WON, LOST = range(9)
# 죽음 수를 변수로 쓴다. 모두가 함께 보는 값은 P8 의 칸에만 둔다. 게임은 P9~P12 와 비어 있는 자리의 죽음 수를 바꾸지 않아서,
# 거기에 두면 컴파일은 되지만 값이 늘 0 이다. 유닛은 맵에 안 나오는 건물로 골랐다.
MINE = {"roll": 0, "blanks": 1, "seen": 2}
SHARED = {"phase": "Protoss Temple", "stage": "Xel'Naga Temple", "size": "Zerg Overmind", "crew": "Zerg Overmind (With Shell)",
          "host": "Psi Disrupter", "alive": "Ion Cannon", "quiet": "Khaydarin Crystal Formation"}
SOUND = ("staredit\\\\wav\\\\ComBeep0.wav", 403)     # 스타에 원래 있는 소리
OUTSIDE = "out {}"


def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = [*actions, *(["Preserve Trigger()"] if keep else [])]
    if len(conditions) > 16 or len(body) > 63:
        raise scmap.CliError(f"트리거 하나에 다 안 들어갑니다 (조건 {len(conditions)}, 동작 {len(body)})")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


class Rules:
    def __init__(self, d: dict, slots: list[str], presets: dict[str, int], outs: int):
        self.d, self.slots, self.presets, self.outs = d, slots, presets, outs
        self.people = [f"Player {i}" for i in range(1, d["players"] + 1)]
        self.out: list[str] = []

    # --- 짧은 이름 ---
    def cell(self, name: str) -> str:
        if name in MINE:
            return f'"{ME}", "{self.slots[MINE[name]]}"'
        return f'"{BOSS}", "{SHARED[name]}"'

    def var(self, name, how, n) -> str:
        return f"Deaths({self.cell(name)}, {how}, {n})"

    def put(self, name, how, n) -> str:
        return f"Set Deaths({self.cell(name)}, {how}, {n})"

    def at(self, phase) -> str:
        return self.var("phase", "Exactly", phase)

    def say(self, key: str, **kw) -> str:
        return self.show(plan.fill(self.d, self.d["text"].get(key, key), **kw))

    @staticmethod
    def show(text: str) -> str:
        return f'Display Text Message(Always Display, "{esc(text)}")'

    def add(self, owners, conditions, actions, keep=True) -> None:
        self.out.append(trig(owners, conditions, actions, keep))

    def spawn(self, who: str, unit: str, n: int, where: str) -> str:
        if who == ME and unit in self.presets:
            return f'Create Unit with Properties("{who}", "{unit}", {n}, "{where}", {self.presets[unit]})'
        return f'Create Unit("{who}", "{unit}", {n}, "{where}")'

    # --- 사람 쪽 ---
    def begin(self) -> None:
        d = self.d
        for i, p in enumerate(self.people):
            mates = [q for q in self.people if q != p]
            self.add([p], ["Always()"],
                     [f'Set Alliance Status("{q}", Allied Victory)' for q in mates]
                     + [f'Run AI Script("+Vi{q}")' for q in range(d["players"]) if q != i]
                     + [f'Set Resources("{ME}", Set To, {d["pay"]["start"]}, ore)', 'Center View("look")', self.say("intro")], keep=False)
        # 적이 사람의 시야를 함께 보면 숨은 유닛도 보고 쏜다. 시야를 받는 쪽이 켠다.
        self.add([BOSS], ["Always()"], [f'Run AI Script("+Vi{q}")' for q in range(d["players"])], keep=False)
        self.add(self.people, ["Always()"], [self.put("crew", "Add", 1), f'Leader Board Kills("{esc(plan.fill(d, d["text"]["board"]))}", "Any unit")',
                                             "Leaderboard Computer Players(disabled)"])
        # 방장은 지금 있는 사람 가운데 번호가 가장 앞인 사람이다. 나가면 다음 사람이 맡는다.
        for i, p in enumerate(self.people, 1):
            self.add([p], [self.var("host", "Exactly", 0)], [self.put("host", "Set To", i)])
            self.add([p], [self.var("host", "Exactly", i), self.at(PREP), f'Command("{ME}", "{d["units"]["starter"]}", Exactly, 0)'],
                     [self.spawn(ME, d["units"]["starter"], 1, "ready"), self.say("call")])
            self.add([p], [self.var("host", "Exactly", i), self.at(PREP), f'Bring("{ME}", "{d["units"]["starter"]}", "go", At least, 1)'],
                     [self.put("phase", "Set To", SPAWN)])

    def open_stage(self) -> None:
        d, people = self.d, self.people
        # "Any unit" 으로 치우면 시야를 여는 Map Revealer 까지 사라진다.
        self.add(people, [self.at(OPEN)], [f'Remove Unit At Location("{ME}", "Men", All, "arena")',
                                           f'Remove Unit("{ME}", "{d["units"]["starter"]}")', self.put("seen", "Set To", 0)])
        for n in range(1, d["players"] + 1):
            for key, when in (("start", ("Exactly", 1)), ("each", ("At least", 2))):
                self.add(people, [self.at(OPEN), self.var("size", "Exactly", n), self.var("stage", *when)],
                         [self.spawn(ME, d["units"]["ticket"], balance.handout(d, key, n), "home")])
        for s, stage in enumerate(d["stages"], 1):
            self.add(people, [self.at(OPEN), self.var("stage", "Exactly", s)], [self.show(plan.fill(d, stage["tip"]))])
            for low, high, text in self.boards(s):
                self.add(people, [self.at(OPEN), self.var("stage", "Exactly", s), self.var("size", "At least", low),
                                  self.var("size", "At most", high)],
                         [f'Set Mission Objectives("{esc(text + chr(10) + chr(10) + plan.fill(d, d["text"]["goal"]))}")', self.show(text), f'Play WAV("{SOUND[0]}", {SOUND[1]})'])
        # 첫 복권이 나올 때 어디로 가는지 알려 준다. 안 알려 주면 무엇이 복권인지도 모른다.
        self.add(people, [self.at(OPEN), self.var("stage", "Exactly", 1)], [self.say("first"), 'Minimap Ping("scratch")'])
        self.add(people, [self.at(RISE)], [self.say("fight"), 'Minimap Ping("foe")'])
        self.add(people, [self.at(PREP), f'Bring("{ME}", "Men", "half", At least, 1)'],
                 [f'Move Unit("{ME}", "Men", All, "half", "start")', self.say("half")])

    def boards(self, s: int) -> list[tuple[int, int, str]]:
        """그 단계에 임무 창에 적을 글. 사람 수가 달라도 글이 같으면 하나로 묶는다."""
        d, out = self.d, []
        for n in range(1, d["players"] + 1):
            now = plan.listing(d, balance.crowd(d, d["stages"][s - 1], n))
            after = plan.listing(d, balance.crowd(d, d["stages"][s], n)) if s < len(d["stages"]) else plan.fill(d, d["text"]["last"])
            text = plan.fill(d, d["text"]["stage"], n=s, foes=now, next=after)
            if out and out[-1][2] == text:
                out[-1] = out[-1][0], n, text
            else:
                out.append((n, n, text))
        return out

    def scratch(self) -> None:
        """한 바퀴에 한 장. 스위치로 칸을 뽑고 그 칸의 유닛을 싸움터에 만든다."""
        d, people, ticket = self.d, self.people, self.d["units"]["ticket"]
        bits = int(math.log2(plan.slots(d)))
        open_ = [self.var("phase", "At least", PREP), self.var("phase", "At most", FIGHT)]
        self.add(people, [*open_, f'Bring("{ME}", "{ticket}", "scratch", At least, 1)'],
                 [f'Remove Unit At Location("{ME}", "{ticket}", 1, "scratch")', self.put("roll", "Set To", 1),
                  f'Play WAV("{SOUND[0]}", {SOUND[1]})'] + [f'Set Switch("Switch{b}", randomize)' for b in range(1, bits + 1)])
        for b in range(bits):
            self.add(people, [self.var("roll", "At least", 1), f'Switch("Switch{b + 1}", set)'], [self.put("roll", "Add", 1 << b)])
        low = 1
        for p in d["pool"]:
            high = low + p["weight"] - 1
            self.add(people, [self.var("roll", "At least", low), self.var("roll", "At most", high)],
                     [self.spawn(ME, p["unit"], 1, "start"), 'Minimap Ping("start")', self.put("roll", "Set To", 0),
                      self.put("blanks", "Set To", 0), self.say("won_unit", name=plan.called(d, p["unit"]))])
            low = high + 1
        self.add(people, [self.var("roll", "At least", low)],
                 [self.put("roll", "Set To", 0), self.put("blanks", "Add", 1), self.say("blank")])
        self.add(people, [self.var("blanks", "At least", d["tickets"]["pity"])],
                 [self.put("blanks", "Set To", 0), self.spawn(ME, ticket, 1, "home"), self.say("pity")])

    def rewards(self) -> None:
        d, people, u = self.d, self.people, self.d["units"]
        total = sum(sum(s["foes"].values()) for s in d["stages"])
        most = max(total, sum(sum(balance.crowd(d, s, d["players"]).values()) for s in d["stages"]) // max(1, d["players"] - 1))
        for n in range(d["pay"]["kills"], most + 1, d["pay"]["kills"]):
            self.add(people, [f'Kill("{ME}", "Any unit", At least, {n})'],
                     [f'Set Resources("{ME}", Add, {d["pay"]["ore"]}, ore)', self.say("pay")], keep=False)
        for n in range(d["bonus"]["kills"], most + 1, d["bonus"]["kills"]):
            self.add(people, [f'Kill("{ME}", "Any unit", At least, {n})'],
                     [self.spawn(ME, u["token"], 1, "home"), 'Minimap Ping("home")', self.say("bonus")], keep=False)
        for i, (cost, gain) in enumerate(d["bonus"]["trades"], 1):
            self.add(people, [f'Bring("{ME}", "{u["token"]}", "trade {i}", At least, {cost})'],
                     [f'Remove Unit At Location("{ME}", "{u["token"]}", {cost}, "trade {i}")',
                      self.spawn(ME, u["ticket"], gain, "home"), self.say("trade", cost=cost, gain=gain)])
        # 확률표는 올라선 순간 한 번만 보여 준다.
        for unit in (u["ticket"], u["token"]):
            self.add(people, [f'Bring("{ME}", "{unit}", "odds", At least, 1)', self.var("seen", "Exactly", 0)],
                     [self.show(plan.fill(d, d["text"]["odds_head"]) + "\n" + "\n".join(plan.odds(d))), self.put("seen", "Set To", 1)])
        self.add(people, [f'Bring("{ME}", "Men", "odds", Exactly, 0)'], [self.put("seen", "Set To", 0)])

    def upkeep(self) -> None:
        d, people, f = self.d, self.people, fight.facts()
        for u in {d["units"]["token"], d["units"]["starter"]}:
            if fight.dat()[u]["spellcaster"]:
                self.add(people, [f'Command("{ME}", "{u}", At least, 1)'], [f'Modify Unit Energy("{ME}", "{u}", 0, 0, "Anywhere")'])
        for p in d["pool"]:
            if n := f[p["unit"]].get("hangar"):
                self.add(people, [f'Command("{ME}", "{p["unit"]}", At least, 1)'],
                         [f'Modify Unit Hangar Count("{ME}", "{p["unit"]}", {n}, 0, "Anywhere")'])
        for i in range(1, self.outs + 1):
            self.add(people, [f'Bring("{ME}", "Men", "{OUTSIDE.format(i)}", At least, 1)'],
                     [f'Kill Unit At Location("{ME}", "Men", All, "{OUTSIDE.format(i)}")', self.say("out")])
        for b in plan.buildings(d):
            if b in plan.LIFTS:                 # 띄워서 싸움터를 가리지 못하게 한다
                for i, p in enumerate(self.people, 1):
                    self.add([p], [f'Bring("{ME}", "{b}", "arena", At least, 1)'], [f'Move Unit("{ME}", "{b}", All, "arena", "yard {i}")'])
        # 아직 할 것이 남은 사람이 있는지. 혼자서 못 싸우는 유닛은 세지 않는다.
        for u in plan.pulled(d):
            self.add(people, [f'Command("{ME}", "{u}", At least, 1)'], [self.put("alive", "Set To", 1)])
        self.add(people, [f'Command("{ME}", "{d["units"]["ticket"]}", At least, 1)'], [self.put("alive", "Set To", 1)])
        self.add(people, [f'Command("{ME}", "{d["units"]["token"]}", At least, {d["bonus"]["trades"][0][0]})'], [self.put("alive", "Set To", 1)])
        self.add(people, [self.at(WON)], [self.say("won"), "Victory()"], keep=False)
        self.add(people, [self.at(LOST)], [self.say("lost"), "Defeat()"], keep=False)

    # --- 진행 쪽 ---
    def drive(self) -> None:
        d, me = self.d, [BOSS]
        self.add(me, [self.at(OPEN)], [self.put("phase", "Set To", PREP), f'Set Countdown Timer(Set To, {d["prep"]})',
                                       'Remove Unit At Location("Player 12", "Men", All, "arena")',
                                       f'Remove Unit("Player 12", "{d["units"]["starter"]}")'])
        self.add(me, [self.at(PREP), "Countdown Timer(At most, 0)"], [self.put("phase", "Set To", SPAWN)])
        self.add(me, [self.at(RISE)], [self.put("phase", "Set To", FIGHT)])
        for s, stage in enumerate(d["stages"], 1):
            for low, high, foes in self.waves(stage):
                self.add(me, [self.at(SPAWN), self.var("stage", "Exactly", s), self.var("size", "At least", low), self.var("size", "At most", high)],
                         [f'Create Unit("{BOSS}", "{u}", {n}, "foe")' for u, n in foes.items()])
        self.add(me, [self.at(SPAWN)], [self.put("phase", "Set To", RISE), "Set Countdown Timer(Set To, 0)"])
        for u in dict.fromkeys(u for s in d["stages"] for u in s["foes"]):
            if n := fight.facts()[u].get("hangar"):
                self.add(me, [f'Command("{BOSS}", "{u}", At least, 1)'], [f'Modify Unit Hangar Count("{BOSS}", "{u}", {n}, 0, "Anywhere")'])
        # 적은 두 자리 사이를 오가다 가까운 사람을 스스로 문다.
        self.add(me, [self.var("phase", "At least", RISE), self.var("phase", "At most", FIGHT)],
                 [f'Order("{BOSS}", "Men", "foe", "start", patrol)', f'Order("{BOSS}", "Men", "start", "foe", patrol)'])
        for s, stage in enumerate(d["stages"], 1):
            self.add(me, [self.at(FIGHT), self.var("stage", "Exactly", s)] + [f'Command("{BOSS}", "{u}", Exactly, 0)' for u in stage["foes"]],
                     [self.put("phase", "Set To", WON if s == len(d["stages"]) else NEXT)])
        # 단계를 깨면서 함께 죽은 것은 위에서 이미 통과로 넘어갔다. 합체하는 동안은 유닛이 안 세어져서 조금 기다린다.
        self.add(me, [self.var("alive", "Exactly", 1)], [self.put("quiet", "Set To", 0)])
        self.add(me, [self.var("alive", "Exactly", 0), self.var("phase", "At least", PREP), self.var("phase", "At most", FIGHT)],
                 [self.put("quiet", "Add", 1)])
        merge = any(p["unit"] == "Protoss High Templar" for p in d["pool"])
        self.add(me, [self.var("quiet", "At least", 14 if merge else 3), self.var("phase", "At most", FIGHT)], [self.put("phase", "Set To", LOST)])
        self.add(me, ["Elapsed Time(At least, 3)"], [self.put("phase", "Set To", NEXT)], keep=False)
        for n in range(1, d["players"] + 1):
            self.add(me, [self.at(NEXT), self.var("crew", "Exactly", n)],
                     [self.put("size", "Set To", n), self.put("stage", "Add", 1), self.put("quiet", "Set To", 0), self.put("phase", "Set To", OPEN)])
        self.add(me, ["Always()"], [self.put(k, "Set To", 0) for k in ("crew", "host", "alive")])

    def waves(self, stage: dict) -> list[tuple[int, int, dict]]:
        out = []
        for n in range(1, self.d["players"] + 1):
            foes = balance.crowd(self.d, stage, n)
            if out and out[-1][2] == foes:
                out[-1] = out[-1][0], n, foes
            else:
                out.append((n, n, foes))
        return out

    def text(self) -> str:
        self.begin()
        self.open_stage()
        self.scratch()
        self.rewards()
        self.upkeep()
        self.drive()
        return scmap.TRIGGER_SEP.join(self.out)


def briefing(d: dict) -> str:
    who = 'Briefing("All players"){\n'
    goal = esc(plan.fill(d, d["text"]["description"]))
    body = [f'\tShow Portrait("{d["units"]["ticket"]}", 0);\n']
    for line in d["text"]["briefing"]:
        line = plan.fill(d, line)
        ms = 3000 + 90 * len(line)              # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])
