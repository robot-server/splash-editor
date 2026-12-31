"""설계 → 트리거 글. 장치를 만드는 기술만 있고 수치, 자리, 문장은 모두 설계에서 온다."""
import math
import re

import scmap
from design import BEACON, CLASSES, COOLDOWN, RecipeError

SHOW, FOE, ME = "Player 7", "Player 8", "Current Player"      # 보여 주는 유닛의 주인, 적, 지금 도는 사람
CYCLE = 2 / 23.81            # 하이퍼 트리거가 도는 간격(초). 두 프레임에 한 번
HELPLESS = (10, 30)          # 때릴 유닛도 쓰는 마법도 없이 지나면 메딕을, 마법사까지 치우는 때(초)
NONE, DRAW, FIGHT, WIPE = 0, 1, 2, 3         # 판의 단계
# 적(P8)만 쓰는 변수. 죽음 수는 플레이어마다 따로라 사람이 쓰는 변수와 같은 유닛 칸을 나눠 써도 된다.
# 빈자리와 나간 사람 칸에는 Set Deaths 가 안 먹혀 옛 값이 남는다. 누가 있는지(here1~6)와 판 전체의 값은 꼭 여기에 둔다
FOE_ONLY = ("beat", "heads", "waiting", "gap", "round", "left", "phase", "setup", "boss_in", "way", "gate", "nudge", "over", "slow", "armed", "living", *(f"here{n}" for n in range(1, 7)))
MINE = "Vulture Spider Mine"
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 특수 유닛만 고른다
SPARE = [203, 205, 206, 207, 208, 209, 210, 211, 212, 213, 190, 200, 201, 126, 127, 128, 129, 216, 217, 218, 219, 220, 221, 222, 223,
         224, 225, 226, 227, 189, 215, 150, 148, 147, 175, 202, 105]


class Triggers:
    def __init__(self, design, cycle=CYCLE):
        self.d, self.cycle, self.slots, self.out = design, cycle, {}, []
        used = {u[0] for u in design.extra["units"]}
        pool = [design.stats[str(i)]["name"] for i in SPARE if design.stats[str(i)]["name"] not in used]
        self.pools = {True: pool, False: list(pool)}
        self.players = [f"Player {p}" for p in design.seats]
        self.humans = ", ".join(f'"{p}"' for p in self.players)
        self.mage, self.r, self.t = design.mage["unit"], design.rules, design.texts

    # --- 낱말 ---

    def slot(self, purpose):
        """변수로 쓸 죽음 수 칸."""
        if purpose not in self.slots:
            pool = self.pools[purpose in FOE_ONLY]
            if not pool:
                raise RecipeError(f"변수로 쓸 죽음 수 칸 {len(SPARE)}개가 모자랍니다. 마법 수를 줄이세요.")
            self.slots[purpose] = pool.pop(-1 if purpose == "armed" else 0)      # 끝에서 꺼내 다른 변수의 칸이 밀리지 않게 한다
        return self.slots[purpose]

    def ticks(self, seconds):
        return max(0, math.ceil(seconds / self.cycle - 1e-6))

    def is_(self, who, purpose, how, value):
        return f'Deaths("{who}", "{self.slot(purpose)}", {how}, {value})'

    def eq(self, who, purpose, value):
        return self.is_(who, purpose, "Exactly", value)

    def set_(self, who, purpose, value, how="Set To"):
        return f'Set Deaths("{who}", "{self.slot(purpose)}", {how}, {value})'

    def here(self, player, how="At least", n=1):
        """그 자리에 지금 사람이 있는지. 있는 동안 스스로 채우고 P8 이 줄이므로 나가면 2초 안에 0 이 된다."""
        return self.is_(FOE, "here" + player[-1], how, n)

    def alive(self, who, unit, how="At least", n=1):
        return f'Command("{who}", "{unit}", {how}, {n})'

    def say(self, key, **extra):
        text = self.d.fill(self.t.get(key, key), **extra).replace("\n", "\\r\\n")
        return f'Display Text Message(Always Display, "{text}")'

    def add(self, owner, when, do, keep=True):
        rows = list(do) + (["Preserve Trigger()"] if keep else [])
        if len(when) > 16 or len(rows) > 64:
            raise RecipeError("트리거 하나에 들어갈 수 있는 줄(조건 16, 액션 64)을 넘었습니다. 한 줄에 적은 것을 나누세요.")
        self.out.append(f'Trigger({owner if owner.startswith(chr(34)) else chr(34) + owner + chr(34)}){{\nConditions:\n'
                        + "".join(f"\t{c};\n" for c in when or ["Always()"]) + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    @staticmethod
    def dice(rows):
        """(필요한 스위치 수, 눈마다 나올 줄 번호). 비중의 합을 넘는 눈은 다음 바퀴에 다시 굴린다."""
        weights = [r.get("weight", 1) for r in rows]
        divide = math.gcd(*weights)
        faces = [i for i, w in enumerate(weights) for _ in range(w // divide)]
        bits = max(1, math.ceil(math.log2(len(faces))))
        if bits > 6:
            raise RecipeError("비중(weight)의 합은 64까지입니다.")
        return bits, faces

    @staticmethod
    def roll(bits):
        return [f'Set Switch("Switch{n + 1}", randomize)' for n in range(bits)]

    @staticmethod
    def face(bits, value):
        return [f'Switch("Switch{n + 1}", {"set" if value >> n & 1 else "not set"})' for n in range(bits)]

    # --- 전체 ---

    def text(self):
        self.out = []
        self._start()
        self._draw()
        self._buttons()
        self._hand()
        self._casting()
        for seat in self.d.seats:
            for number, spell in enumerate(self.d.spells, 1):
                self._spell(f"Player {seat}", f"{spell['id']}{seat}", number, spell)
        self._news()
        self._others()
        self._rounds()
        self._helpless()
        if self.d.slow:
            self._slow()
        text = scmap.TRIGGER_SEP.join(self.out + scmap.hyper_triggers(SHOW))
        more = re.sub(r"@(\w+)@", self.named, self.d.extra_triggers.strip())
        return text + (scmap.TRIGGER_SEP + more if more else "")

    def named(self, m):
        """추가 트리거의 @round@ 를 그 변수의 유닛 이름으로 바꾼다. @my_이름@ 은 빈 칸을 새로 잡는다."""
        if m[1] == "mage":
            return self.mage
        if m[1] not in self.slots and not m[1].startswith("my_"):
            raise RecipeError(f"추가 트리거에 모르는 변수가 있습니다: @{m[1]}@. 있는 것: {', '.join(self.slots)}. 새로 만들려면 @my_이름@ 으로 적으세요.")
        return self.slot(m[1])

    def _start(self):
        everyone = self.players
        for me in everyone:
            self.add(me, [], [self.set_(FOE, "here" + me[-1], self.ticks(2))])
            others = [q for q in everyone if q != me]
            self.add(me, [], [f'Set Alliance Status("{q}", Allied Victory)' for q in others]
                     + [f'Set Alliance Status("{SHOW}", Ally)', f'Set Alliance Status("{FOE}", Enemy)']
                     + [f'Run AI Script("+Vi{int(q[-1]) - 1}")' for q in others]
                     + [f'Set Resources("{ME}", Set To, {self.r["start_minerals"]}, ore)', 'Center View("hall")',
                        f'Set Mission Objectives("{self.d.fill(self.t["objectives"])}")'.replace("\n", "\\r\\n"),
                        f'Leader Board Kills("{self.d.fill(self.t["kills"])}", "Men")', "Leaderboard Computer Players(disabled)",
                        self.say("start")], keep=False)
        self.add(self.humans, [self.eq(FOE, "over", 1)], [self.say("victory"), "Victory()"], keep=False)
        self.add(self.humans, [self.eq(FOE, "over", 2)], [self.say("defeat"), "Defeat()"], keep=False)
        # 한 마리 잡을 때마다 미네랄 1. 점수로 세서 잡은 사람만 받는다
        self.add(self.humans, [f'Score("{ME}", Kills, At least, 1)'],
                 [f'Set Score("{ME}", Set To, 0, Kills)', f'Set Resources("{ME}", Add, 1, ore)'])

    # --- 부대 뽑기: 포탈 → 랜덤 방 → 우리 → 랜덤 부대 ---

    def _draw(self):
        d, mage = self.d, self.mage
        inside = f'Bring("{ME}", "{mage}", "%s", At least, 1)'
        rooms = d.places["rooms"]
        bits, faces = self.dice(rooms)
        self.add(self.humans, [inside % "portal"], self.roll(bits))
        for value, r in enumerate(faces):
            self.add(self.humans, [inside % "portal"] + self.face(bits, value),
                     [f'Move Unit("{ME}", "{mage}", All, "portal", "room{r + 1}")', f'Center View("room{r + 1}")',
                      self.say("room", pens=", ".join(pen["name"] for pen in rooms[r]["pens"]))])
        # 시간 안에 못 고른 사람은 아무 우리로 보낸다
        late = [self.eq(ME, "late", 1), self.eq(ME, "drawing", 1), self.eq(ME, "pen", 0)]
        some = [f"pen{r}{k}" for r, k, _p in d.pens][:16]
        bits, faces = self.dice([{}] * len(some))
        self.add(self.humans, late, self.roll(bits))
        for value, i in enumerate(faces):
            self.add(self.humans, late + self.face(bits, value) + [f'Bring("{ME}", "{mage}", "field", At most, 0)'],
                     [f'Move Unit("{ME}", "{mage}", All, "Anywhere", "{some[i]}")', self.set_(ME, "late", 0), self.say("late")])
        for n, (r, k, _pen) in enumerate(d.pens, 1):
            self.add(self.humans, [inside % f"pen{r}{k}", self.eq(ME, "drawing", 1), self.eq(ME, "pen", 0)],
                     [self.set_(ME, "pen", n), self.set_(ME, "picks", 1, "Add"), self.set_(ME, "late", 0),
                      f'Move Unit("{ME}", "{mage}", All, "pen{r}{k}", "camp")', 'Center View("camp")'])
        pick = [self.is_(ME, "pen", "At least", 1), self.is_(ME, "picks", "At least", 1)]
        most = max(self.dice([d.squads[s] for s in pen["squads"]])[0] for _r, _k, pen in d.pens)
        self.add(self.humans, pick, self.roll(most))
        self.add(self.humans, pick, [self.set_(ME, "fresh", 1)])
        for n, (_r, _k, pen) in enumerate(d.pens, 1):
            bits, faces = self.dice([d.squads[s] for s in pen["squads"]])
            for value, i in enumerate(faces):
                squad = d.squads[pen["squads"][i]]
                # fresh 는 주사위를 굴린 뒤 한 번만 뽑게 막는다
                self.add(self.humans, [self.eq(ME, "pen", n), self.is_(ME, "picks", "At least", 1), self.eq(ME, "fresh", 1)] + self.face(bits, value),
                         [f'Create Unit("{ME}", "{unit}", {count}, "camp")' for unit, count in squad["units"].items()]
                         + [self.set_(ME, "picks", 1, "Subtract"), self.set_(ME, "fresh", 0), self.say("squad", squad=squad["name"])])
        self.add(self.humans, [self.is_(ME, "pen", "At least", 1), self.eq(ME, "picks", 0)], [self.set_(ME, "drawing", 0)])
        if any("Vulture" in u for s in d.squads.values() for u in s["units"]):     # 벌처가 없으면 마인도 치운다. 마인만 남아 버티지 못하게
            cars = [u for u in ("Terran Vulture", "Jim Raynor (Vulture)") if any(u in s["units"] for s in d.squads.values())]
            self.add(self.humans, [self.alive(ME, u, "At most", 0) for u in cars] + [self.alive(ME, MINE)], [f'Kill Unit("{ME}", "{MINE}")'])

    # --- 마법 버튼과 손패 ---

    def _buttons(self):
        """마법 건물에서 뽑은 유닛은 버튼이다. 나오자마자 지우고 할 일을 적어 둔다."""
        n = range(1, len(self.d.spells) + 1)
        self.add(self.humans, [self.is_(ME, "wait", "At least", 1)], [self.set_(ME, "wait", 1, "Subtract")])
        for name, (unit, _key, _need) in self.d.buttons.items():
            self.add(self.humans, [self.alive(ME, unit), self.eq(ME, "wait", 0)],
                     [f'Remove Unit("{ME}", "{unit}")', self.set_(ME, "wait", self.ticks(.5)), self.set_(ME, name, 1)])
        self.add(self.humans, [self.eq(ME, "buy", 1), self.is_(ME, "next", "At least", 1), self.is_(ME, "now", "At least", 1)],
                 [self.set_(ME, "buy", 0), self.say("hand_full"), f'Set Resources("{ME}", Add, {self.r["price"]}, ore)'])
        self.add(self.humans, [self.eq(ME, "swap", 1), self.eq(ME, "next", 0)], [self.set_(ME, "swap", 0), self.say("no_next")])
        for i in n:         # 지금 → 임시, 다음 → 지금, 임시 → 다음
            self.add(self.humans, [self.eq(ME, "swap", 1), self.eq(ME, "now", i)], [self.set_(ME, "swap", 2), self.set_(ME, "spare", i)])
        for i in n:
            self.add(self.humans, [self.eq(ME, "swap", 2), self.eq(ME, "next", i)], [self.set_(ME, "swap", 3), self.set_(ME, "now", i)])
        for i in n:
            self.add(self.humans, [self.eq(ME, "swap", 3), self.eq(ME, "spare", i)],
                     [self.set_(ME, "swap", 0), self.set_(ME, "next", i), self.set_(ME, "show_now", 1), self.set_(ME, "show_next", 1)])
        self.add(self.humans, [self.eq(ME, "cast", 1), self.eq(ME, "now", 0)], [self.set_(ME, "cast", 0), self.say("hand_empty")])
        self.add(self.humans, [self.eq(ME, "cast", 1), f'Bring("{ME}", "{self.mage}", "field", At most, 0)'],
                 [self.set_(ME, "cast", 0), self.say("no_mage")])

    def _hand(self):
        bits, faces = self.dice(self.d.spells)
        ready = [self.eq(ME, "buy", 1), self.eq(ME, "next", 0)]
        self.add(self.humans, ready, self.roll(bits))
        for value, i in enumerate(faces):
            self.add(self.humans, ready + self.face(bits, value),
                     [self.set_(ME, "next", i + 1), self.set_(ME, "buy", 0), self.set_(ME, "show_next", 1)])

    def _spell(self, me, zone, number, spell):
        """마법 한 줄. 자리는 쓰는 순간의 마법사 자리로 굳는다. 시계가 사람과 마법마다 따로라 겹쳐도 섞이지 않는다."""
        d, clock = self.d, "t_" + spell["id"]
        delay, last = self.ticks(spell.get("delay", 0)), self.ticks(spell.get("last", 0))
        sign, summon = spell.get("sign"), spell.get("summon")
        units = {c: [r["unit"] for r in d.foes.values() if r["class"] == c] for c in CLASSES}
        free = f'Order("{FOE}", "Men", "{zone}", "camp", attack)'
        kill = [f'Kill Unit At Location("{FOE}", "{u}", {n}, "{zone}")' for c, n in spell.get("kill", {}).items() for u in units[c]]
        # 앞서 쓴 같은 마법이 아직 떨어지는 중이면 끝날 때까지 기다린다. 이어지는 중이면 거두고 옮긴다
        fresh = [self.is_(me, clock, "At most", last + 1)] if delay else []
        do = ([free] if spell.get("hold") else []) + ([f'Remove Unit At Location("{SHOW}", "{sign}", 1, "{zone}")'] if sign and last else []) \
            + [f'Move Location("{me}", "{self.mage}", "field", "{zone}")'] + ([f'Create Unit("{SHOW}", "{sign}", 1, "{zone}")'] if sign else [])
        self.add(me, [self.eq(me, "cast", 1), self.eq(me, "now", number)] + fresh,
                 do + [self.set_(me, "cast", 0), self.set_(me, "now", 0), self.set_(me, "show_now", 1), self.set_(me, clock, delay + last + 1)])
        hit = kill
        if spell.get("send"):
            hit = hit + [f'Move Unit("{FOE}", "Men", All, "{zone}", "spawn")', f'Order("{FOE}", "Men", "spawn", "camp", attack)']
        if spell.get("mend"):
            hit = hit + [f'Modify Unit {what}("{q}", "Men", {spell["mend"]}, 0, "{zone}")'          # 0 은 모두
                         for q in self.players for what in ("Hit Points", "Shield points")]
        if summon:
            hit = hit + [f'Create Unit("{me}", "{summon["unit"]}", {summon["count"]}, "{zone}")']
        hit = hit + [f'Give Units to Player("{FOE}", "{me}", "{u}", {n}, "{zone}")' for c, n in spell.get("charm", {}).items() for u in units[c]]
        if hit:
            self.add(me, [self.eq(me, clock, last + 1)], hit)
        running = [self.is_(me, clock, "At least", 2), self.is_(me, clock, "At most", last + 1)]
        if spell.get("hold"):
            self.add(me, running, [f'Order("{FOE}", "Men", "{zone}", "{zone}", move)'])
        if spell.get("tick_kill"):
            flash = [f'Kill Unit At Location("{SHOW}", "{sign}", 1, "{zone}")', f'Create Unit("{SHOW}", "{sign}", 1, "{zone}")'] if sign else []
            self.add(me, running + [self.eq(FOE, "beat", 0)],
                     [f'Kill Unit At Location("{FOE}", "{u}", {n}, "{zone}")' for c, n in spell["tick_kill"].items() for u in units[c]] + flash)
        done = [free] if spell.get("hold") else []
        if sign:
            done.append(f'{"Kill" if spell.get("burst") else "Remove"} Unit At Location("{SHOW}", "{sign}", 1, "{zone}")')
        if summon:
            done.append(f'Kill Unit("{me}", "{summon["unit"]}")')
        if done:
            self.add(me, [self.eq(me, clock, 1)], done)
        self.add(me, [self.is_(me, clock, "At least", 1)], [self.set_(me, clock, 1, "Subtract")])

    def _news(self):
        d = self.d
        for i in range(1, len(d.spells) + 1):        # 지금 마법이 비면 다음 마법이 올라온다
            self.add(self.humans, [self.eq(ME, "now", 0), self.eq(ME, "next", i)],
                     [self.set_(ME, "now", i), self.set_(ME, "next", 0), self.set_(ME, "show_now", 1), self.set_(ME, "show_next", 1)])
        for key in ("now", "next"):                  # 마법 건물 위에 들고 있는 마법을 세워 둔다
            flag = "show_" + key
            for me in self.players:
                self.add(me, [self.eq(ME, flag, 1)], [f'Remove Unit At Location("{SHOW}", "Any unit", All, "{key}{me[-1]}")', self.set_(ME, flag, 2)])
                for i, s in enumerate(d.spells, 1):
                    tip = d.tip(s)
                    self.add(me, [self.eq(ME, flag, 2), self.eq(ME, key, i)],
                             [f'Create Unit("{SHOW}", "{self.sign(s)}", 1, "{key}{me[-1]}")', self.say(key, spell=s["name"], tip=tip),
                              self.set_(ME, flag, 0)])
            self.add(self.humans, [self.eq(ME, flag, 2)], [self.set_(ME, flag, 0)])
        for i, row in enumerate(d.rounds, 1):        # 이번에 오는 적
            foes = ", ".join(d.foes[f]["name"] for f, n in row["foes"].items() if n)
            text = [self.say("round", round=i, foes=foes or d.foes[row["boss"]]["name"])]
            if row.get("boss"):
                text.append(self.say("boss", boss=d.foes[row["boss"]]["name"]))
            self.add(self.humans, [self.eq(ME, "news", 1), self.eq(FOE, "round", i)],
                     text + [self.set_(ME, "news", 0), 'Center View("hall")'], keep=False)
        for n in range(1, len(d.places["gates"]) + 1):
            self.add(self.humans, [self.eq(ME, "news", 2), self.eq(FOE, "gate", n)],
                     [self.say("fight"), f'Minimap Ping("gate{n}")', self.set_(ME, "news", 0)])
        self.add(self.humans, [self.eq(ME, "news", 3)], [self.say("clear"), self.set_(ME, "news", 0)])

    @staticmethod
    def sign(spell):
        return spell.get("sign") or spell["summon"]["unit"]

    def _others(self):
        for me, foes in ((SHOW, []), (FOE, self.players)):
            self.add(me, [], [f'Set Alliance Status("{q}", {"Enemy" if q in foes else "Ally"})' for q in [SHOW, FOE, *self.players] if q != me],
                     keep=False)

    # --- 라운드: 치우고 뽑기 → 적이 나와 싸우기 → 다 잡으면 다음 ---

    def _rounds(self):
        d, r, foe, count = self.d, self.r, FOE, len(self.d.rounds)
        everyone, news = self.players, lambda n: [self.set_(p, "news", n) for p in self.players]
        self.add(foe, [], [self.set_(foe, "beat", 1, "Add")])                 # 1초 박자
        self.add(foe, [self.is_(foe, "beat", "At least", self.ticks(1))], [self.set_(foe, "beat", 0)])
        self.add(foe, [self.is_(foe, "gap", "At least", 1)], [self.set_(foe, "gap", 1, "Subtract")])
        self.add(foe, [], [self.set_(foe, "heads", 0), self.set_(foe, "waiting", 0)])
        begun = "Elapsed Time(At least, 3)"
        for p in everyone:                           # 지금 있는 사람 수와 아직 고르는 사람 수. 나간 사람 것은 치운다
            here = self.here(p)
            self.add(foe, [here], [self.set_(foe, "heads", 1, "Add")])
            self.add(foe, [here, self.eq(p, "drawing", 1)], [self.set_(foe, "waiting", 1, "Add")])
            self.add(foe, [here], [self.set_(foe, "here" + p[-1], 1, "Subtract")])
            self.add(foe, [begun, self.here(p, "Exactly", 0)], [f'Remove Unit("{p}", "Any unit")'])
        # 다음 라운드. 모두 치우고 마법사만 모이는 곳에 세운다
        for i, row in enumerate(d.rounds, 1):
            self.add(foe, [begun, self.eq(foe, "round", i - 1), self.eq(foe, "phase", WIPE if i > 1 else NONE), self.eq(foe, "gap", 0)],
                     [self.set_(foe, "round", i), self.set_(foe, "left", row.get("waves", 1)), self.set_(foe, "phase", DRAW),
                      self.set_(foe, "setup", 1), self.set_(foe, "boss_in", 1), self.set_(foe, "gap", self.ticks(1)),
                      self.set_(foe, "way", row["gate"] if isinstance(row.get("gate"), int) else 0),
                      # 화면 시계에 보이는 숫자 그대로 넣는다. 글의 {draw_time} 도 같은 숫자다
                      f'Set Countdown Timer(Set To, {r["draw_time"]})'], keep=False)
        setup = self.eq(foe, "setup", 1)
        clocks = [self.set_(p, "t_" + s["id"], 0) for p in everyone for s in d.spells]
        for at in range(0, len(clocks), 60):
            self.add(foe, [setup], clocks[at:at + 60])
        self.add(foe, [setup], [f'Remove Unit At Location("{SHOW}", "Men", All, "field")', f'Remove Unit("{foe}", "Men")'])
        mines = [f'Remove Unit("%s", "{MINE}")'] if any("Vulture" in u for s in d.squads.values() for u in s["units"]) else []
        for p in everyone:
            self.add(foe, [setup], [f'Remove Unit("{p}", "Men")'] + [m % p for m in mines]
                     + [self.set_(p, k, 0) for k in ("pen", "picks", "late", "cast", "fresh")] + [self.set_(p, "news", 1)])
            self.add(foe, [setup, self.here(p)],
                     [f'Create Unit("{p}", "{self.mage}", 1, "hall")', self.set_(p, "drawing", 1),
                      f'Set Resources("{p}", Add, {r["round_minerals"]}, ore)'])
            if r.get("free_spell"):                  # 라운드마다 랜덤 마법 하나를 준다. 손이 차 있으면 받지 않는다
                self.add(foe, [setup, self.here(p), self.eq(p, "next", 0)], [self.set_(p, "buy", 1)])
            if r.get("solo_squads", 1) > 1:          # 혼자면 부대를 더 받는다
                self.add(foe, [setup, self.eq(foe, "heads", 1)], [self.set_(p, "picks", r["solo_squads"] - 1)])
        self.add(foe, [setup], [self.set_(foe, "setup", 0)])
        # 모두 골랐거나 시간이 다 되면 시작한다
        draw = [self.eq(foe, "phase", DRAW), self.eq(foe, "gap", 0)]         # gap 은 고르는 사람 수를 새로 셀 틈
        self.add(foe, draw + ["Countdown Timer(At most, 0)", self.is_(foe, "waiting", "At least", 1)],
                 [self.set_(p, "late", 1) for p in everyone])
        self.add(foe, draw + [self.eq(foe, "waiting", 0), self.is_(foe, "heads", "At least", 1)],
                 [self.set_(foe, "phase", FIGHT), self.set_(foe, "gap", self.ticks(r["warn"])), self.set_(foe, "gate", 0),
                  "Set Countdown Timer(Set To, 0)"])
        # 길 고르기
        gates = d.places["gates"]
        bits, faces = self.dice([{}] * len(gates))
        none = [self.eq(foe, "phase", FIGHT), self.is_(foe, "left", "At least", 1), self.eq(foe, "gate", 0)]
        go = [[self.set_(foe, "gate", n), f'Move Location("{SHOW}", "{BEACON}", "gate{n}", "spawn")'] for n in range(1, len(gates) + 1)]
        self.add(foe, none, self.roll(bits))
        for n, acts in enumerate(go, 1):
            self.add(foe, none + [self.eq(foe, "way", n)], acts + news(2))
        for value, n in enumerate(faces):
            self.add(foe, none + [self.eq(foe, "way", 0)] + self.face(bits, value), go[n] + news(2))
        # 나누어 내보내기. 사람마다 자기 몫만큼 나온다
        now = [self.eq(foe, "phase", FIGHT), self.is_(foe, "left", "At least", 1), self.eq(foe, "gap", 0), self.is_(foe, "gate", "At least", 1)]
        for i, row in enumerate(d.rounds, 1):
            troop = [(d.foes[f]["unit"], n) for f, n in row["foes"].items() if n]
            solo = [(unit, max(1, round(n * r.get("solo_foes", 1)))) for unit, n in troop]      # 혼자면 부대를 더 받는 만큼 적도 늘린다
            for p in everyone if troop else []:
                for heads, some in [([], troop)] if solo == troop else [([self.eq(foe, "heads", 1)], solo), ([self.is_(foe, "heads", "At least", 2)], troop)]:
                    self.add(foe, now + heads + [self.eq(foe, "round", i), self.here(p)],
                             [f'Create Unit("{foe}", "{unit}", {n}, "spawn")' for unit, n in some])
            for heads in d.seats if row.get("boss") else []:
                self.add(foe, now + [self.eq(foe, "round", i), self.eq(foe, "boss_in", 1), self.eq(foe, "heads", heads)],
                         [f'Create Unit("{foe}", "{d.foes[row["boss"]]["unit"]}", {self.bosses(heads)}, "spawn")', self.set_(foe, "boss_in", 0)])
        self.add(foe, now, [f'Order("{foe}", "Men", "spawn", "camp", attack)', self.set_(foe, "left", 1, "Subtract"),
                            self.set_(foe, "gap", self.ticks(r["wave_gap"]))])
        # 멈춰 선 적이 남지 않게 가끔 모두 다시 보낸다
        self.add(foe, [], [self.set_(foe, "nudge", 1, "Add")])
        self.add(foe, [self.is_(foe, "nudge", "At least", self.ticks(8))],
                 [self.set_(foe, "nudge", 0), f'Order("{foe}", "Men", "field", "camp", attack)'])
        clear = [self.eq(foe, "phase", FIGHT), self.eq(foe, "left", 0), self.alive(foe, "Men", "At most", 0), self.eq(foe, "over", 0)]
        self.add(foe, [], [self.set_(foe, "living", 0)])           # 나간 사람의 유닛이 남아 있어도 남은 사람의 패배를 막지 않게 있는 사람만 센다
        for p in everyone:
            self.add(foe, [self.here(p), self.alive(p, "Men")], [self.set_(foe, "living", 1)])
        self.add(foe, [self.eq(foe, "phase", FIGHT), self.eq(foe, "over", 0), self.is_(foe, "heads", "At least", 1), self.eq(foe, "living", 0)],
                 [self.set_(foe, "over", 2)], keep=False)
        self.add(foe, clear + [self.eq(foe, "round", count)], [self.set_(foe, "over", 1)], keep=False)
        self.add(foe, clear, [self.set_(foe, "phase", WIPE), self.set_(foe, "gap", self.ticks(r["rest"]))] + news(3))

    # --- 때릴 수 있는 유닛이 아무에게도 없으면 라운드가 끝나지 않는다 ---

    def _casting(self):
        """마법으로 싸우는 동안은 가망이 있다. 누가 마법을 쓰면 _helpless 의 시계를 처음부터 다시 센다."""
        self.add(self.humans, [self.eq(ME, "cast", 1), self.is_(ME, "now", "At least", 1)], [self.set_(FOE, "armed", self.ticks(HELPLESS[1]))])

    def _helpless(self):
        """메딕끼리 치료하며 버티거나 마법사가 숨으면 이기지도 지지도 않는다. 때릴 유닛도 쓰는 마법도 없이 시간이 지나면
        메딕을, 더 지나면 마법사도 치워 진 것으로 끝낸다. 한 사람에게라도 때릴 유닛이 있으면 아무 일도 없다."""
        foe, early, late = FOE, self.ticks(HELPLESS[0]), self.ticks(HELPLESS[1])
        self.add(foe, [self.is_(foe, "armed", "At least", 1)], [self.set_(foe, "armed", 1, "Subtract")])
        for phase in (NONE, DRAW, WIPE):
            self.add(foe, [self.eq(foe, "phase", phase)], [self.set_(foe, "armed", late)])
        shooters = self.d.shooters()
        for unit in shooters:
            self.add(self.humans, [self.alive(ME, unit)], [self.set_(foe, "armed", late)])
        fight = self.eq(foe, "phase", FIGHT)
        self.add(self.humans, [fight, self.eq(foe, "armed", late - early)], [self.say("helpless")])
        for unit in self.d.helpers():
            self.add(self.humans, [fight, self.is_(foe, "armed", "At most", late - early), self.alive(ME, unit)], [f'Kill Unit("{ME}", "{unit}")'])
        if self.mage not in shooters:
            self.add(self.humans, [fight, self.eq(foe, "armed", 0), self.alive(ME, self.mage)], [f'Kill Unit("{ME}", "{self.mage}")'])

    # --- 선택 항목 eud_slow: 적의 공격 간격을 늘린다 ---

    @staticmethod
    def cooldown(gun, frames):
        """weapons.dat 의 공격 간격 한 칸을 바꾼다. 네 바이트에 무기 넷이 들어 있어 마스크로 제 칸만 적는다."""
        shift = gun % 4 * 8
        return f"Set Memory Masked({COOLDOWN + gun // 4}, Set To, {frames << shift}, 0x{0xFF << shift:X})"

    def _slow(self):
        """켜고 끄는 순간을 기억하지 않고, 누군가의 마법이 도는지를 바퀴마다 새로 세어 느린 값이나 원래 값을 다시 적는다.
        겹쳐 써도 더 느려지지 않고, 마법이 끝나거나 쓴 사람이 나가거나 라운드나 판이 끝나면 그 바퀴에 원래 값이 된다."""
        foe, clock, everyone = FOE, "t_" + self.d.slow["id"], self.players
        self.add(foe, [], [self.set_(foe, "slow", 0)])
        for p in everyone:                           # 나간 사람은 시계가 멈추므로 here 도 본다
            self.add(foe, [self.is_(p, clock, "At least", 2), self.here(p)], [self.set_(foe, "slow", 1)])
        self.add(foe, [self.is_(foe, "over", "At least", 1)], [self.set_(foe, "slow", 0)])
        guns = sorted(self.d.slow_guns().items())
        for on in (0, 1):
            rows = [self.cooldown(gun, frames[on]) for gun, frames in guns]
            for at in range(0, len(rows), 60):
                self.add(foe, [self.eq(foe, "slow", on)], rows[at:at + 60])
        self.add(foe, [self.eq(foe, "phase", DRAW)], [self.set_(p, "slowed", 0) for p in everyone])      # 뽑는 동안에는 풀렸다는 글이 필요 없다
        for on, key in ((1, "on"), (0, "off")):
            self.add(self.humans, [self.eq(FOE, "slow", on), self.eq(ME, "slowed", 1 - on)],
                     [self.set_(ME, "slowed", on), f'Display Text Message(Always Display, "{self.d.slow_says(key)}")'.replace("\n", "\\r\\n")])

    def bosses(self, heads):
        return max(1, math.ceil(heads / self.r["boss_heads"]))

    def briefing(self):
        lines = [self.d.fill(x).replace("\n", "\\r\\n") for x in self.t["briefing"]]
        last = self.d.rounds[-1].get("boss") or next(iter(self.d.rounds[-1]["foes"]))
        return scmap.briefing_text(lines, self.d.fill(self.t["objectives"]).replace("\n", "\\r\\n"), 7000,
                                   [(self.mage, 0), (self.d.foes[last]["unit"], 3)])
