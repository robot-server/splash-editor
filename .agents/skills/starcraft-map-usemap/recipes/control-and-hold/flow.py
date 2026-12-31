"""설계 → 트리거 글. 장치만 있고 내용은 모두 설계에서 온다.

한 바퀴에서 사람(P1~P6)이 먼저, P7(보기 도우미), P8(진행과 적)이 차례로 돈다. 단계는 P8 의 phase 하나이고, 옮길 단계는 next 에
적어 두었다가 P8 의 맨 끝에서만 옮긴다. 그래서 한 바퀴짜리 단계에서는 사람 쪽 트리거가 꼭 한 번씩 돈다.
"""
import re

import scmap
from plan import Refused

ME, SHOW, FOE = "Current Player", "Player 7", "Player 8"
COUNT, NEWS, GAP, AGAIN, MINE, READY, FOES, FIGHT, CLEAR, OVER = range(1, 11)
WIN, DEAD, LATE = 1, 2, 3
# 이 맵에 나올 수 없는 유닛의 죽음 수를 변수로 쓴다
VARS = dict(zip(("phase", "next", "round", "heads", "alive", "beat", "over", "place", "rank"), (
    "Khaydarin Crystal Formation", "Psi Emitter", "Data Disc", "Young Chrysalis", "Uraj Crystal", "Khalis Crystal", "Zerg Flag Beacon",
    "Terran Flag Beacon", "Protoss Flag Beacon")))
SPARE = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon", "Zerg Marker", "Terran Marker", "Protoss Marker", "Independent Command Center", "Protoss Temple")
MARCH = 48                                  # 적에게 다시 명령하는 간격(바퀴, 약 4초)
CALL, DONE = "sound\\\\Misc\\\\TRescue.wav", "sound\\\\Misc\\\\PRescue.wav"


def presets(plan):
    """체력 비율과 마나 → 트리거에 적는 프리셋 번호(1부터). 맵에 저장된 자리(0부터)는 여기서 1을 뺀 곳이다."""
    shares = sorted({hp for r in plan.rounds for h in range(1, plan.people + 1) for _u, _n, hp in plan.crowd(r, h) if hp < 100})
    return {("hp", v): i for i, v in enumerate(shares, 1)} | {("energy", 100): len(shares) + 1}


class Flow:
    def __init__(self, plan, extra=""):
        self.p, self.extra, self.out = plan, extra, []
        self.humans = ", ".join(f'"Player {i}"' for i in range(1, plan.people + 1))
        self.slots, self.spare = presets(plan), list(SPARE)
        self.vars = dict(VARS)

    def add(self, owner, when, do, keep=True):
        rows = list(do) + (["Preserve Trigger()"] if keep else [])
        if len(rows) > 64:
            raise Refused("트리거 하나에 액션이 64개를 넘었습니다. 한 판에 나오는 유닛 종류를 줄이세요")
        who = owner if owner.startswith('"') else f'"{owner}"'
        self.out.append(f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in when or ["Always()"])
                        + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def is_(self, name, n, how="Exactly", who=FOE):
        return f'Deaths("{who}", "{self.vars[name]}", {how}, {n})'

    def set_(self, name, n, how="Set To", who=FOE):
        return f'Set Deaths("{who}", "{self.vars[name]}", {how}, {n})'

    def say(self, text):
        return f'Display Text Message(Always Display, "{text}")'

    def make(self, who, unit, count, where, preset=None):
        real = self.p.specs[unit]["unit"]
        if preset:
            return f'Create Unit with Properties("{who}", "{real}", {count}, "{where}", {self.slots[preset]})'
        return f'Create Unit("{who}", "{real}", {count}, "{where}")'

    def text(self):
        self.out = []
        self.begin()
        self.people()
        self.leader()
        text = scmap.TRIGGER_SEP.join(self.out + scmap.hyper_triggers(SHOW))
        more = re.sub(r"@(\w+)@", self.named, self.extra.strip())
        return text + (scmap.TRIGGER_SEP + more if more else "")

    def named(self, m):
        if m[1] not in self.vars:
            if not m[1].startswith("my_") or not self.spare:
                raise Refused(f"추가 트리거의 @{m[1]}@ 를 모르겠습니다. 있는 것: {', '.join(VARS)}. 새 변수는 @my_이름@ 으로 {len(SPARE)}개까지입니다")
            self.vars[m[1]] = self.spare.pop(0)
        return self.vars[m[1]]

    def begin(self):
        p, t = self.p, self.p.text
        for i in range(1, p.people + 1):
            others = [k for k in range(1, p.people + 1) if k != i]
            self.add(f"Player {i}", [], [f'Set Alliance Status("Player {k}", Allied Victory)' for k in others]
                     + [f'Set Alliance Status("{SHOW}", Ally)', f'Set Alliance Status("{FOE}", Enemy)']
                     + [f'Run AI Script("+Vi{k - 1}")' for k in [*others, 7]]
                     + [f'Set Mission Objectives("{t["objectives"]}")', f'Leader Board Kills("{t["kills"]}", "Any unit")',
                        "Leaderboard Computer Players(disabled)", 'Center View("field mine")', self.say(t["start"])], keep=False)
        self.add(SHOW, [], [f'Set Alliance Status("Player {k}", Ally)' for k in range(1, p.people + 1)], keep=False)
        # 적은 숨은 유닛(버로우한 러커)도 본다. 원본이 쓰던 방법이다
        self.add(FOE, [], [f'Set Alliance Status("Player {k}", Enemy)' for k in range(1, p.people + 1)]
                 + [f'Run AI Script("+Vi{k - 1}")' for k in range(1, p.people + 1)]
                 + [self.set_("round", 1), self.set_("next", COUNT), f"Set Countdown Timer(Set To, {p.clock['first']})"], keep=False)

    def people(self):
        p, t = self.p, self.p.text
        # 살아 있는 사람이 있는지. 나간 사람은 트리거가 돌지 않으니 저절로 빠진다
        self.add(self.humans, [f'Command("{ME}", "Men", At least, 1)'], [self.set_("alive", 1)])
        for name in ("field", "hold"):
            for i in range(1, 5):
                self.add(self.humans, [f'Bring("{ME}", "Men", "{name} line {i}", At least, 1)'],
                         [f'Kill Unit At Location("{ME}", "Men", All, "{name} line {i}")', self.say(t["line"])])
        for phase in (COUNT, AGAIN):                     # 들어와 있는 차례대로 1, 2, 3 … 번호를 받는다. 유닛을 주기 직전에 다시 센다
            for i in range(1, p.people + 1):
                self.add(f"Player {i}", [self.is_("phase", phase)], [self.set_("heads", 1, "Add")])
                for k in range(1, i + 1):
                    self.add(f"Player {i}", [self.is_("phase", phase), self.is_("heads", k)], [self.set_("rank", k, who=ME)])
        for n, r in enumerate(p.rounds, 1):
            here = [self.is_("round", n)]
            for heads in range(1, p.people + 1):
                self.add(self.humans, [self.is_("phase", NEWS), *here, self.is_("heads", heads)], [self.say(p.line(n - 1, heads))])
            give = lambda kit: [self.make(ME, u, c, f"{r['kind']} mine", ("energy", 100) if p.specs[u]["heals"] or p.specs[u]["storms"] else None) for u, c in kit.items()]
            for heads in range(1, p.least):              # 사람이 적으면 몫을 더 나눠 받는다
                for rank in range(heads):
                    self.add(self.humans, [self.is_("phase", MINE), *here, self.is_("heads", heads), self.is_("rank", rank + 1, who=ME)],
                             [a for who, kit in p.kits(r, heads) if who == rank for a in give(kit)])
            for rank, kit in p.kits(r, p.people):
                if rank < p.people:
                    self.add(self.humans, [self.is_("phase", MINE), *here, self.is_("heads", p.least, "At least"), self.is_("rank", rank + 1, who=ME)], give(kit))
        for kind, place in (("field", 1), ("hold", 2)):
            self.add(self.humans, [self.is_("phase", NEWS), self.is_("place", place)],
                     [f'Center View("{kind} mine")', f'Minimap Ping("{kind} foe")', f'Play WAV("{CALL}", 0)'])
        if any(p.specs[u]["unit"] == "Protoss Reaver" for u in p.used):
            self.add(self.humans, [self.is_("phase", FIGHT, "At most"), self.is_("phase", READY, "At least")],
                     [f'Modify Unit Hanger Count("{ME}", "Protoss Reaver", 5, 0, "{k}")' for k in ("field", "hold")])
        self.add(self.humans, [self.is_("phase", CLEAR)], [f'Remove Unit("{ME}", "Men")', self.say(t["clear"]), f'Play WAV("{DONE}", 0)'])
        for how, key in ((WIN, "victory"), (DEAD, "defeat"), (LATE, "timeout")):
            self.add(self.humans, [self.is_("over", how)], [self.say(t[key]), "Victory()" if how == WIN else "Defeat()"], keep=False)

    def leader(self):
        p, zero, last = self.p, "Countdown Timer(At most, 0)", len(self.p.rounds)
        at = lambda phase: self.is_("phase", phase)
        self.add(FOE, [at(COUNT)], [self.set_("next", NEWS)])
        for n in range(1, last + 1):                     # 판이 바뀔 때마다 자리를 적어 둔다
            self.add(FOE, [at(COUNT), self.is_("round", n)], [self.set_("place", 1 if p.rounds[n - 1]["kind"] == "field" else 2)])
        self.add(FOE, [at(NEWS)], [self.set_("next", GAP)])
        self.add(FOE, [at(NEWS), self.is_("round", 2, "At least")], [f"Set Countdown Timer(Set To, {p.clock['gap']})"])
        self.add(FOE, [at(GAP), zero], [self.set_("next", AGAIN), self.set_("heads", 0)])
        self.add(FOE, [at(AGAIN)], [self.set_("next", MINE)])
        self.add(FOE, [at(MINE)], [self.set_("next", READY), f"Set Countdown Timer(Set To, {p.clock['ready']})"])
        self.add(FOE, [at(READY), zero], [self.set_("next", FOES)])
        for n, r in enumerate(p.rounds, 1):
            for heads in range(1, p.people + 1):
                self.add(FOE, [at(FOES), self.is_("round", n), self.is_("heads", heads)],
                         [self.make(FOE, u, c, f"{r['kind']} foe", ("hp", hp) if hp < 100 else None) for u, c, hp in p.crowd(r, heads)]
                         + [f"Set Countdown Timer(Set To, {p.limit(r)})"])
        self.add(FOE, [at(FOES)], [self.set_("next", FIGHT), self.set_("beat", 0)])
        # 싸움. 비기면 진 것이다: 우리가 다 죽었는지를 먼저 본다
        self.add(FOE, [at(FIGHT)], [self.set_("beat", 1, "Add")])
        self.add(FOE, [at(FIGHT), self.is_("alive", 0)], [self.set_("next", OVER), self.set_("over", DEAD)])
        self.add(FOE, [at(FIGHT), self.is_("alive", 1), f'Command("{FOE}", "Men", At most, 0)'], [self.set_("next", CLEAR)])
        self.add(FOE, [at(FIGHT), self.is_("alive", 1), f'Command("{FOE}", "Men", At least, 1)', zero], [self.set_("next", OVER), self.set_("over", LATE)])
        order = lambda a, b: f'Order("{FOE}", "Men", "{a}", "{b}", attack)'
        for turn in range(1, 7):                         # 벌판에서는 사람 자리로 네 번, 되돌아가며 두 번. 숨어 다녀도 찾아낸다
            goal = "field mine" if turn <= 4 else "field foe"
            self.add(FOE, [at(FIGHT), self.is_("place", 1), self.is_("beat", (turn - 1) * MARCH + 2)], [order("field", goal)])
        self.add(FOE, [at(FIGHT), self.is_("place", 2), self.is_("beat", MARCH + 1, "At least")], [self.set_("beat", 1)])
        self.add(FOE, [at(FIGHT), self.is_("place", 2), self.is_("beat", 2)], [order("hold", "hold mine")])
        self.add(FOE, [at(FIGHT), self.is_("beat", 6 * MARCH, "At least")], [self.set_("beat", 1)])
        self.add(FOE, [at(CLEAR)], [f'Remove Unit("{FOE}", "Men")', *(f'Remove Unit("Player {k}", "Men")' for k in range(1, p.people + 1)), *(f'Remove Unit At Location("Player 12", "Men", All, "{k}")' for k in ("field", "hold")),
                                    self.set_("round", 1, "Add"), self.set_("heads", 0), self.set_("next", COUNT)])
        self.add(FOE, [at(CLEAR), self.is_("round", last + 1)], [self.set_("next", OVER), self.set_("over", WIN)])
        self.add(FOE, [], [self.set_("alive", 0)])
        for phase in range(COUNT, OVER + 1):
            self.add(FOE, [self.is_("next", phase)], [self.set_("phase", phase), self.set_("next", 0)])

    def briefing(self):
        t = self.p.text
        first = self.p.specs[next(iter(self.p.rounds[0]["mine"][0]))]["unit"]
        return scmap.briefing_text(t["briefing"], t["objectives"], portraits=[(first, 0)])
