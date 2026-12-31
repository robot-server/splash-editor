"""놀이의 규칙을 트리거로 옮기는 곳. 설계가 고른 등장 방식, 라이프, 끝맺음, 발판을 그대로 따른다.

변수는 모두 컴퓨터(5~8) 칸에 둔다. 아무도 없거나 나간 자리와 9~12번 칸에 하는 Set Deaths 는 게임이 무시한다.
사람 칸에는 그 사람이 스스로 쓰는 QUIET 와 DRAW 만 둔다.
"""
import math
import re

import scmap

CYCLE = 2 / (1000 / 42)       # 하이퍼 트리거를 깔았을 때 트리거가 한 바퀴 도는 초
MASTER = "Player 8"           # 난이도 시계와 하이퍼 트리거. 네 번째 레인의 적도 맡는다
CROWD = 12                    # 나온 자리에 이만큼 서 있으면 더 내주지 않는다. 설 자리가 없으면 값만 빠지기 때문이다
HIVE = 133                    # 업그레이드에 필요한 하이브

# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다.
HERE_NOW = "Dark Swarm"                   # 적: 이 레인에 사람이 있으면 1 이상. 사람이 늘 채우고 적이 깎는다
QUIET = "Disruption Web"                  # 사람: 안내 글을 다시 띄울 때까지 남은 바퀴 수
DRAW = "Scanner Sweep"                    # 사람: 지금 뽑는 뽑기의 번호
WAITS = ["Norad II (Crashed)", "Ion Cannon", "Psi Disrupter", "Power Generator"]              # 적: 줄기마다 다음 적이 나올 때까지 남은 바퀴 수
COUNTS = ["Infested Command Center", "Stasis Cell/Prison", "Protoss Temple", "Xel'Naga Temple"]  # 적: 줄기마다 이 단계에 나온 수
SWEEP = "Warp Gate"                       # 적: 이동 명령을 다시 내릴 때까지 남은 바퀴 수
CLEAR = "Zerg Flag Beacon"                # 적: 이 레인이 할 일을 다 했으면 1
STEP = "Cantina (Unused)"                 # Player 8: 지금 몇 단계인가. 0 은 준비 시간
LIVES = "Mining Platform (Unused)"        # 남은 라이프. 함께 쓰면 Player 8, 따로 쓰면 레인의 적 칸
LEAKED = "Ruins (Unused)"                 # 라이프와 같은 칸: 한 번이라도 놓쳤으면 1
GO = "Khadarin Crystal Formation (Unused)"   # Player 8: 누가 시작 발판을 밟았으면 1
STOCK = "Overmind Cocoon"                 # 라이프와 같은 칸: 더 살 수 있는 라이프

SOUNDS = ("start", "begin", "step", "last", "leak", "low", "poor", "lives", "minerals", "won", "blank", "bomb", "victory", "defeat")


def cycles(seconds):
    return max(1, round(seconds / CYCLE))


def have(player, var, how, n):
    return f'Deaths("{player}", "{var}", {how}, {n})'


def put(player, var, how, n):
    return f'Set Deaths("{player}", "{var}", {how}, {n})'


def bring(player, unit, place, how, n):
    return f'Bring("{player}", "{unit}", "{place}", {how}, {n})'


class Rules:
    """Design 이 물려받는다. self.steps, self.pads, self.eco 를 읽어 트리거 글을 돌려준다."""

    def bank(self, seat):
        """라이프와 재고를 적는 칸. 함께 쓰면 하나, 따로 쓰면 레인마다."""
        return MASTER if self.together else f"Player {seat + 4}"

    def lives(self, seat, how, n):
        """라이프를 바꾸고 순위판의 점수를 맞춘다."""
        who = self.seats if self.together else [seat]
        return [put(self.bank(seat), LIVES, how, n)] + [f'Set Score("Player {q}", {how}, {n}, Custom)' for q in who]

    def doors(self, seat):
        """레인의 입구마다 로케이션 이름."""
        return [f"{seat} spawn" + (f" {k}" if k > 1 else "") for k in range(1, len(self.gates(self.lanes[seat - 1])) + 1)]

    def triggers(self):
        self._out = []
        self._begin()
        self._end()
        self._income()
        for i, pad in enumerate(self.pads, 1):
            self._pad(i, pad)
        self._tell()
        self._clock()
        self._march()
        if self.extra_triggers.strip():
            self._out.append(re.sub(r"[\x02-\x07]", lambda m: f"\\x{ord(m[0]):02X}", self.fill(self.extra_triggers, quotes=True)).strip().strip("/-").strip())
        if self.roles:
            self._add(MASTER, ["Always()"], [f"Set Memory Masked({at}, Set To, {value}, {mask})" for at, value, mask in self.memory()])
        return scmap.TRIGGER_SEP.join(self._out + scmap.hyper_triggers(MASTER))

    # --- 줄 하나를 짜는 도구 ---

    def _add(self, owner, conditions, actions, keep=False):
        owner = owner if owner.startswith('"') else f'"{owner}"'
        rows = list(actions) + (["Preserve Trigger()"] if keep else [])
        if len(conditions) > 16 or len(rows) > 64:
            raise ValueError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다")
        self._out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                         + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def _say(self, key, text=None, **more):
        """글을 띄우고, 설계가 그 일에 소리를 적었으면 함께 낸다."""
        sound = self.text.get("sounds", {}).get(key)
        return [f'Display Text Message(Always Display, "{self.line(text or self.text[key], **more)}")'] \
            + ([f'Play WAV("{scmap.wav_trigger_literal(sound)}", 0)'] if sound else [])

    @property
    def _humans(self):
        return ", ".join(f'"Player {p}"' for p in self.seats)

    # --- 시작과 끝 ---

    def _begin(self):
        eco, me = self.eco, "Current Player"
        for p in self.seats:
            self._add(f"Player {p}", ["Always()"], [put(f"Player {p + 4}", HERE_NOW, "Set To", 24)], keep=True)
        for p in self.seats:
            others = [q for q in self.seats if q != p]
            per_head = self.together and eco.get("lives_per_player")
            self._add(f"Player {p}", ["Always()"],
                      [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                      + [f'Set Alliance Status("Player {q}", Enemy)' for q in range(5, 9)]
                      + ([f'Run AI Script("+Vi{q - 1}")' for q in others] if self.watch else [])
                      + ['Center View("coins")', f'Create Unit("{me}", "{self.name(self.coin["id"])}", {eco["start_coins"]}, "coins")']
                      + (self.lives(p, "Add", eco["lives"]) if per_head else [] if self.together else self.lives(p, "Set To", eco["lives"]))
                      + [f'Set Mission Objectives("{self.line(self.text["objectives"])}")', "Leaderboard Computer Players(disabled)",
                         f'Leader Board Points("{self.line(self.text["board"])}", Custom)', *self._say("start")])
        stock = sum(p["stock"] for p in self.pads if p["gives"] == "lives")
        for q in sorted({p + 4 for p in self.seats} | {8}):
            mine = q - 4 in self.seats and not self.together
            self._add(f"Player {q}", ["Always()"],
                      [f'Set Alliance Status("Player {p}", Enemy)' for p in self.seats]
                      + [f'Set Alliance Status("Player {o}", Ally)' for o in range(5, 9) if o != q]
                      + ([f"Set Countdown Timer(Set To, {eco['ready_clock']})"] if q == 8 else [])
                      + ([put(f"Player {q}", STOCK, "Set To", stock)] if mine or q == 8 and self.together else [])
                      + (self.lives(1, "Set To", eco["lives"]) if q == 8 and self.together and not eco.get("lives_per_player") else []))

    def _end(self):
        """지는 법: 라이프가 다 떨어진다. 이기는 법: goal. 함께 이길 사람은 같은 바퀴에 이긴다."""
        started, count = "Elapsed Time(At least, 5)", len(self.steps)
        for p in self.seats if not self.together else [None]:
            who, bank = (self._humans, MASTER) if p is None else (f"Player {p}", self.bank(p))
            for i in range(count + 2):
                self._add(who, [started, have(bank, LIVES, "At most", 0), have(MASTER, STEP, "Exactly", i)],
                          self._say("defeat", step=min(max(i, 1), count)) + ["Defeat()"])
        done = {"timer": [have(MASTER, STEP, "Exactly", count + 1)],
                "clear": [have(MASTER, STEP, "Exactly", count + 1)] + [have(f"Player {q + 4}", CLEAR, "At least", 1) for q in self.seats],
                "hunt": [have(f"Player {q + 4}", CLEAR, "At least", 1) for q in self.seats]}[self.goal["type"]]
        for p in self.seats if not self.together else [None]:
            who, bank = (self._humans, MASTER) if p is None else (f"Player {p}", self.bank(p))
            self._add(who, [started, *done, have(bank, LIVES, "At least", 1)], self._say("victory") + ["Victory()"])

    # --- 돈 ---

    def _income(self):
        """하나 잡으면 가스 1, 가스가 차면 코인 1. 레인마다 적의 주인이 달라 죽음 수가 곧 그 레인에서 잡은 수다."""
        eco, me, coin = self.eco, "Current Player", self.name(self.coin["id"])
        starter = self.name(self.starter["id"])
        self._add(self._humans, [bring(me, starter, "start", "At least", 1)], [put(MASTER, GO, "Set To", 1)])
        self._add(self._humans, [have(MASTER, STEP, "At least", 1)], [f'Remove Unit("{me}", "{starter}")', *self._say("begin")])
        for p in self.seats:
            for f in self.foes.values():
                for n in (8, 4, 2, 1):
                    self._add(f"Player {p}", [have(f"Player {p + 4}", self.name(f["id"]), "At least", n)],
                              [put(f"Player {p + 4}", self.name(f["id"]), "Subtract", n), f'Set Resources("{me}", Add, {n}, gas)'], keep=True)
        self._add(self._humans, [f'Accumulate("{me}", At least, {eco["kills_per_coin"]}, gas)', bring(me, coin, "coins", "At most", CROWD - 1)],
                  [f'Set Resources("{me}", Subtract, {eco["kills_per_coin"]}, gas)', f'Create Unit("{me}", "{coin}", 1, "coins")'], keep=True)
        self._add(self._humans, [have(me, QUIET, "At least", 1)], [put(me, QUIET, "Subtract", 1)], keep=True)
        if any(row[0] == HIVE for row in self.buildings()):          # 하이브가 라바를 낳는다. 뽑을 것이 없으니 치운다
            self._add(self._humans, [f'Command("{me}", "Zerg Larva", At least, 1)'], [f'Remove Unit("{me}", "Zerg Larva")'], keep=True)

    def _pad(self, i, pad):
        """발판 하나. 코인을 값만큼 올리면 코인이 사라지고 물건을 받는다."""
        me, coin, cost, spot, kind = "Current Player", self.name(self.coin["id"]), self.price(pad), f"pad{i}", pad["gives"]
        on, quiet, hush = bring(me, coin, spot, "At least", cost), have(me, QUIET, "Exactly", 0), put(me, QUIET, "Set To", cycles(6))
        pay = f'Remove Unit At Location("{me}", "{coin}", {cost}, "{spot}")'
        if cost > 1:
            self._add(self._humans, [bring(me, coin, spot, "At least", 1), bring(me, coin, spot, "At most", cost - 1), quiet],
                      self._say("poor", coins=cost) + [hush], keep=True)
        if kind == "unit":
            row = self.caster if pad["unit"] == "caster" else self.guns[pad["unit"]]
            for p in self.seats:
                self._full(p, [on, quiet], hush)
                self._add(f"Player {p}", [on, bring(me, "Men", f"{p} court", "At most", CROWD - 1)],
                          [pay, f'Create Unit with Properties("{me}", "{self.name(row["id"])}", 1, "{p} court", {1 + (row is self.caster)})'], keep=True)
        elif kind == "minerals":
            n = cost * self.eco["minerals_per_coin"]
            self._add(self._humans, [on, quiet], self._say("minerals", amount=n) + [hush], keep=True)
            self._add(self._humans, [on], [pay, f'Set Resources("{me}", Add, {n}, ore)'], keep=True)
        elif kind == "lives":
            for p in self.seats:
                self._add(f"Player {p}", [on, have(self.bank(p), STOCK, "At most", pad["amount"] - 1), quiet], self._say("sold_out") + [hush], keep=True)
                self._add(f"Player {p}", [on, have(self.bank(p), STOCK, "At least", pad["amount"])],
                          [pay, put(self.bank(p), STOCK, "Subtract", pad["amount"]), *self.lives(p, "Add", pad["amount"]),
                           *self._say("lives", amount=pad["amount"])], keep=True)
        elif kind == "energy":
            unit = self.name(self.caster["id"])
            self._add(self._humans, [on, f'Command("{me}", "{unit}", At least, 1)'],
                      [pay, f'Modify Unit Energy("{me}", "{unit}", 100, 0, "Anywhere")', *self._say("energy")], keep=True)
        elif kind == "bomb":
            for p in self.seats:
                foes = [f'Remove Unit("Player {p + 4}", "{self.name(f["id"])}")' for f in self.foes.values() if f["leak"] == 1]
                self._add(f"Player {p}", [on], [pay, *foes, *self._say("bomb")], keep=True)
        else:
            self._draw(pad, 1 + sum(x["gives"] == "draw" for x in self.pads[:i - 1]), on, pay)

    def _full(self, seat, conditions, hush):
        """유닛이 나올 자리가 차 있으면 받지 않고 알린다."""
        self._add(f"Player {seat}", conditions + [bring("Current Player", "Men", f"{seat} court", "At least", CROWD)],
                  self._say("crowded") + [hush], keep=True)

    def _draw(self, pad, number, on, pay):
        """뽑기: 코인을 걷고 스위치를 흩은 다음 바로 뒤 트리거들이 결과를 준다. 같은 바퀴 안에서 끝나 사람끼리 섞이지 않는다."""
        me, switches = "Current Player", int(math.log2(len(pad["prizes"])))
        for p in self.seats:
            self._add(f"Player {p}", [on, bring(me, "Men", f"{p} court", "At most", CROWD - 1)], [pay, put(me, DRAW, "Set To", number)]
                      + [f'Set Switch("Switch {i}", randomize)' for i in range(1, switches + 1)], keep=True)
            self._full(p, [on, have(me, QUIET, "Exactly", 0)], put(me, QUIET, "Set To", cycles(6)))
        for bits, prize in enumerate(pad["prizes"]):
            mine = [have(me, DRAW, "Exactly", number)] + [f'Switch("Switch {i + 1}", {"set" if bits >> i & 1 else "not set"})' for i in range(switches)]
            done = put(me, DRAW, "Set To", 0)
            if not prize:
                self._add(self._humans, mine, self._say("blank") + [done], keep=True)
            elif prize[0] == "minerals":
                self._add(self._humans, mine, [f'Set Resources("{me}", Add, {prize[1]}, ore)', *self._say("minerals", amount=prize[1]), done], keep=True)
            else:
                for p in self.seats:
                    if prize[0] == "lives":
                        got = [*self.lives(p, "Add", prize[1]), *self._say("lives", amount=prize[1])]
                    else:
                        gun = self.guns[prize[0]]
                        got = [f'Create Unit with Properties("{me}", "{self.name(gun["id"])}", {prize[1]}, "{p} court", 1)',
                               *self._say("won", unit=gun["label"], amount=prize[1])]
                    self._add(f"Player {p}", mine, got + [done], keep=True)

    # --- 안내 ---

    def _tell(self):
        me, eco, count = "Current Player", self.eco, len(self.steps)
        self._add(self._humans, [f"Elapsed Time(At least, {max(8, eco['ready_clock'] // 4)})"], self._say("tip_place"))
        self._add(self._humans, [have(MASTER, STEP, "At least", 2)], self._say("tip_upgrade"))
        met, news = set(), {s["id"]: s["news"] for s in self.data["stages"]}
        for i, step in enumerate(self.steps, 1):
            rows = []
            if step.streams:
                first = step.streams[0]
                rows += self._say("step", step=i, foe=self.foes[first["foe"]]["label"], hp=first["hp"])
                for x in step.streams:
                    if x["foe"] not in met:
                        met.add(x["foe"])
                        rows += self._say("news", news[x["foe"]])
            else:
                rows += self._say("rest", step=i)
            if i == count:
                rows += self._say("last")
            if i > 1 and eco.get("step_coins"):
                rows.append(f'Create Unit("{me}", "{self.name(self.coin["id"])}", {eco["step_coins"]}, "coins")')
            self._add(self._humans, [have(MASTER, STEP, "Exactly", i)], rows)
        for p in self.seats if not self.together else [None]:
            who, bank = (self._humans, MASTER) if p is None else (f"Player {p}", self.bank(p))
            self._add(who, [have(bank, LEAKED, "At least", 1)], self._say("leak"))
            for left in eco.get("warn_at", [10, 5]):
                self._add(who, ["Elapsed Time(At least, 5)", have(bank, LIVES, "At most", left), have(bank, LIVES, "At least", 1)], self._say("low", left=left))

    # --- 적 ---

    def _clock(self):
        """난이도 시계. 단계가 바뀔 때 줄기마다 센 수와 기다림을 새로 맞춘다. 끊기지 않는다."""
        count = len(self.steps)
        self._add(MASTER, [have(MASTER, STEP, "Exactly", 0), have(MASTER, GO, "At least", 1), "Elapsed Time(At least, 3)"], ["Set Countdown Timer(Set To, 0)"])
        for i in range(count + 1):
            step = self.steps[i] if i < count else None
            fresh = []
            for q in (f"Player {p + 4}" for p in self.seats):
                for k, x in enumerate(step.streams if step else []):
                    # 앞 단계와 같은 적이 끊기지 않고 이어질 때는 기다림을 그대로 둔다
                    fresh += ([put(q, COUNTS[k], "Set To", 0)] if x["count"] else []) + ([put(q, WAITS[k], "Set To", cycles(x["after"]))] if x["after"] else [])
            self._add(MASTER, ["Elapsed Time(At least, 4)", "Countdown Timer(At most, 0)", have(MASTER, STEP, "Exactly", i)],
                      [put(MASTER, STEP, "Set To", i + 1), *fresh] + ([f"Set Countdown Timer(Set To, {step.clock})"] if step else []))

    def _march(self):
        me, count = "Current Player", len(self.steps)
        used = max((len(s.streams) for s in self.steps), default=1)
        lanes = ", ".join(f'"Player {p + 4}"' for p in self.seats)
        for p in self.seats:
            foe = f"Player {p + 4}"
            # 사람이 없는 레인은 비운다. 도중에 나가거나 진 자리도 같다
            self._add(foe, [have(foe, HERE_NOW, "At least", 1)], [put(foe, HERE_NOW, "Subtract", 1)], keep=True)
            self._add(foe, ["Elapsed Time(At least, 3)", have(foe, HERE_NOW, "Exactly", 0)],
                      [put(foe, w, "Set To", 24) for w in WAITS[:used]] + [f'Remove Unit("{foe}", "Men")', put(foe, CLEAR, "Set To", 1)], keep=True)
        for var in WAITS[:used] + [SWEEP]:
            self._add(lanes, [have(me, var, "At least", 1)], [put(me, var, "Subtract", 1)], keep=True)
        for p in self.seats:
            foe, exit_ = f"Player {p + 4}", f"{p} exit"
            for i, step in enumerate(self.steps, 1):
                for k, x in enumerate(step.streams):
                    unit = self.name(self.foes[x["foe"]]["id"])
                    made = []
                    for door in x["door"]:
                        place = self.doors(p)[door - 1]
                        made += [f'Create Unit with Properties("{foe}", "{unit}", {x["pack"]}, "{place}", {self.slots[x["hp"]]})',
                                 f'Order("{foe}", "Men", "{place}", "{exit_}", move)']
                    limit = [have(foe, COUNTS[k], "At most", x["count"] - 1)] if x["count"] else []
                    self._add(foe, [have(MASTER, STEP, "Exactly", i), have(foe, WAITS[k], "Exactly", 0), *limit],
                              made + [put(foe, WAITS[k], "Set To", cycles(x["gap"]))]
                              + ([put(foe, COUNTS[k], "Add", x["pack"] * len(x["door"]))] if x["count"] else []), keep=True)
            # 길은 게임이 스스로 찾는다. 엉켜서 멈춘 적이 있을 수 있어 2초마다 다시 보낸다
            self._add(foe, [have(foe, SWEEP, "Exactly", 0)], [f'Order("{foe}", "Men", "Anywhere", "{exit_}", move)', put(foe, SWEEP, "Set To", cycles(2))], keep=True)
            for f in self.foes.values():
                unit = self.name(f["id"])
                gone = ([f'Move Unit("{foe}", "{unit}", 1, "{exit_}", "{p} spawn")', f'Order("{foe}", "{unit}", "{p} spawn", "{exit_}", move)'] if f["again"]
                        else [f'Remove Unit At Location("{foe}", "{unit}", 1, "{exit_}")'])
                self._add(foe, [bring(foe, unit, exit_, "At least", 1)],
                          gone + [*self.lives(p, "Subtract", f["leak"]), put(self.bank(p), LEAKED, "Set To", 1)], keep=True)
        if self.goal["type"] == "clear":
            self._add(lanes, [have(MASTER, STEP, "Exactly", count + 1), f'Command("{me}", "Men", At most, 0)'], [put(me, CLEAR, "Set To", 1)])
        elif self.goal["type"] == "hunt":
            unit = self.name(self.foes[self.goal["foe"]]["id"])
            last, k = max((i, k) for i, s in enumerate(self.steps, 1) for k, x in enumerate(s.streams) if x["foe"] == self.goal["foe"])
            out = [have(me, COUNTS[k], "At least", self.steps[last - 1].streams[k]["count"])]
            for when in ([have(MASTER, STEP, "Exactly", last), *out], [have(MASTER, STEP, "At least", last + 1)]):
                self._add(lanes, [*when, f'Command("{me}", "{unit}", At most, 0)'], [put(me, CLEAR, "Set To", 1)])
