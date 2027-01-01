"""설계를 트리거로 옮긴다. 놀이의 뼈대가 여기 있다: 떼가 자리마다 걸어오고, 잡은 만큼 벌고, 기지로 버틴다.

변수는 모두 Player 8(적) 칸에 둔다. 게임은 비었거나 나간 사람 자리와 P9~P12 의 값을 바꾸지 않는다. 그런 자리에 두면
나간 줄에서 적이 끝없이 나온다. 칸으로 쓰는 유닛은 맵에 놓지 않는 것이라 저절로 오르지 않는다.
"""
import re

import scmap
import waves
from design import RecipeError, UNIT_LIMIT, owned

FOE = "Player 8"
CYCLE = 1.26           # 하이퍼 트리거 없이 트리거가 한 바퀴 도는 초
WAVE, GO, HEADS, ALERT, SHAKE = "Dark Swarm", "Disruption Web", "Nuclear Missile", "Scanner Sweep", "Terran Civilian"
BUSY, CALM, TIMER, LEAK, TEAM, INCOME = (f"Terran {n}" for n in ("Physics Lab", "Marker", "Control Tower", "Comsat Station", "Nuclear Silo", "Refinery"))
WARN = "Zerg Marker"      # 사람이 있는 기지가 뚫렸다고 알릴 때 1
HERE_NOW = ["Cave (Unused)", "Cave-in (Unused)", "Cantina (Unused)", "Mining Platform (Unused)", "Independent Command Center (Unused)",
            "Independent Starport (Unused)", "Independent Jump Gate (Unused)"]      # 자리에 사람이 있으면 1 이상
OUT = ["Norad II (Crashed)", "Ion Cannon", "Psi Disrupter", "Power Generator", "Overmind Cocoon", "Protoss Temple", "Xel'Naga Temple"]    # 탈락했으면 1
QUEUE = [["Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door", "Left Wall Missile Trap", "Left Wall Flame Trap", "Right Wall Missile Trap",
          "Protoss Marker"],
         ["Floor Missile Trap", "Floor Hatch (Unused)", "Floor Gun Trap", "Right Wall Flame Trap", "Ruins (Unused)", "Khadarin Crystal Formation (Unused)", "Uraj Crystal",
          "Mineral Cluster Type 1"],
         ["Khalis Crystal", "Starbase (Unused)", "Repair Bay (Unused)", "Young Chrysalis", "Psi Emitter", "Data Disc", "Khaydarin Crystal",
          "Mineral Cluster Type 2"]]


def cell(name, how, number):
    return f'Deaths("{FOE}", "{name}", {how}, {number})'


def put(name, how, number):
    return f'Set Deaths("{FOE}", "{name}", {how}, {number})'


def turns(seconds):
    return max(1, round(seconds / CYCLE))


class Triggers:
    def __init__(self, plan):
        self.plan, self.d, self.out = plan, plan.design, []
        self.seats, self.lanes, self.count = plan.seats, plan.lanes, len(plan.waves)
        self.humans = ", ".join(f'"Player {p}"' for p in self.seats)
        self.gates = list(plan.land.gates)
        self.loop = self.d["win"]["how"] == "버티기"
        self.firsts = [next(i for i, w in enumerate(plan.waves, 1) if w["stage"] == s) for s in range(len(plan.stages))]
        for part in (self.start, self.ending, self.money, self.losing, self.telling, self.counting, self.calling, self.spawning, self.breaking, self.shaking, self.loading):
            part()

    def text(self):
        return scmap.TRIGGER_SEP.join(self.out + self.plan.more_triggers)

    # --- 도우미 ---

    def add(self, owner, conditions, actions, keep=False):
        owner = owner if owner.startswith('"') else f'"{owner}"'
        rows = list(actions) + (["Preserve Trigger()"] if keep else [])
        if len(conditions) > 16 or len(rows) > 64:
            raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다. 단계에 섞는 적의 종류를 줄이세요.")
        self.out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                        + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def show(self, text, **extra):
        return f'Display Text Message(Always Display, "{self.plan.line(text, **extra)}")'

    def sound(self, key):
        path = self.d.get("sounds", {}).get(key)
        return [f'Play WAV("{scmap.wav_trigger_literal(path)}", 0)'] if path else []

    def unit(self, foe):
        return self.plan.name(self.plan.foes[foe]["id"])

    def elapsed(self, seconds):
        return f"Elapsed Time(At least, {scmap.game_ticks(seconds)})"

    def span(self, s):
        """단계 s 의 무리가 나와 있을 때의 무리 번호 [처음, 끝]."""
        return self.firsts[s], (self.firsts[s + 1] - 1 if s + 1 < len(self.firsts) else self.count)

    # --- 사람 ---

    def start(self):
        d, plan = self.d, self.plan
        for p in self.seats:
            self.add(f"Player {p}", ["Always()"], [put(HERE_NOW[p - 1], "Set To", 4)], keep=True)
        lives = d["breach"].get("lives") if d["breach"]["how"] == "목숨" else None
        board = plan.line(plan.text["board"])
        for p in self.seats:
            others = [q for q in self.seats if q != p]
            self.add(f"Player {p}", ["Always()"],
                     [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others] + [f'Set Alliance Status("{FOE}", Enemy)']
                     + [f'Run AI Script("+Vi{q - 1}")' for q in others + ([8] if d["see_foes"] else [])]      # 떼가 어디로 오는지 함께 본다
                     + [f'Center View("view{p}")', f'Set Resources("Current Player", Set To, {d["money"]["start"]}, ore)',
                        f'Set Mission Objectives("{plan.line(plan.text["objectives"])}")', "Leaderboard Computer Players(disabled)"]
                     + ([f'Set Score("Current Player", Set To, {lives}, Custom)', f'Leader Board Points("{board}", Custom)'] if lives
                        else [f'Leader Board Kills("{board}", "Men")']) + [self.show(plan.text["start"])] + self.sound("start"))

    def ending(self):
        t, win, breach = self.plan.text, self.d["win"], self.d["breach"]
        lose = [self.show(t["defeat"]), *self.sound("defeat"), "Defeat()"]
        self.add(self.humans, [self.elapsed(5)] + [f'Command("Player {p}", "Buildings", At most, 0)' for p in self.seats], lose)
        if breach["how"] == "목숨":
            self.add(self.humans, [cell(LEAK, "At least", breach["lives"])], lose)
        done = [cell(WAVE, "Exactly", self.count), cell(BUSY, "Exactly", 0)]
        when = {"다 막기": done + [f'Command("{FOE}", "Men", At most, 0)'],
                "버티기": [self.elapsed(win.get("minutes", 0) * 60)],
                "대장 잡기": done + [f'Command("{FOE}", "{self.unit(win["foe"])}", At most, 0)'] if "foe" in win else None}[win["how"]]
        self.add(self.humans, when, [self.show(t["victory"]), *self.sound("victory"), "Victory()"])

    def money(self):
        """잡은 만큼 받는 미네랄은 큰 단위부터 바꾼다. 파괴 점수를 돈으로 바꾸므로 큰 적은 저절로 더 준다."""
        m, base = self.d["money"], self.plan.base_score
        for bit in range(9, -1, -1) if m["per_kill"] else ():
            n = 1 << bit
            self.add(self.humans, [f'Score("Current Player", Kills, At least, {base * n})'],
                     [f'Set Score("Current Player", Subtract, {base * n}, Kills)',
                      f'Set Resources("Current Player", Add, {m["per_kill"] * n}, ore)'], keep=True)
        if "every" in m:
            self.add(self.humans, [cell(INCOME, "At least", turns(m["every"]["seconds"]))],
                     [f'Set Resources("Current Player", Add, {m["every"]["minerals"]}, ore)'], keep=True)
            self.add(FOE, [cell(INCOME, "At least", turns(m["every"]["seconds"]))], [put(INCOME, "Set To", 0)], keep=True)
            self.add(FOE, ["Always()"], [put(INCOME, "Add", 1)], keep=True)
        for i, w in enumerate(self.plan.waves, 1):
            gift = (m.get("per_wave", 0) if i > 1 else 0) + (self.plan.stages[w["stage"]].get("bonus", 0) if w["first"] else 0)
            if gift:
                self.add(self.humans, [cell(WAVE, "Exactly", i)], [f'Set Resources("Current Player", Add, {gift}, ore)'])

    def losing(self):
        """탈락하면 남은 것을 치운다. 그래야 모두 졌는지 알 수 있다."""
        rule, plan = self.d["out"], self.plan
        jobs = plan.rules["buildings"]
        for p in self.seats:
            side, load = plan.side(p), plan.loadout[self.d["seats"][p - 1]]
            have = {b[0] for b in owned(side)} | set(side["builds"])
            core = {n for n in have if jobs[n]["job"] == "본진"}
            # 배운 맵의 조건: 일꾼, 방어·생산 건물, 아카데미와 아머리. 커맨드 센터와 엔지니어링 베이, 사이언스 퍼실리티는 안 친다
            makers = {m for n in load["trains"] for m in (plan.rules["fighters"].get(n) or {"at": ()})["at"]}
            keep = core if rule["when"] == "본진" else {n for n in have if n in makers or jobs[n]["job"] in ("생산", "방어", "기술")} \
                - {"Terran Engineering Bay", "Terran Science Facility", "Terran Covert Ops", "Terran Physics Lab"} | {load["worker"]}
            if not core and rule["when"] == "본진":
                raise RecipeError(f"out.when 이 본진인데 sides.{self.d['seats'][p - 1]} 에 본진 건물이 없습니다.")
            self.add(f"Player {p}", [self.elapsed(5), cell(OUT[p - 1], "Exactly", 0)] + [f'Command("Player {p}", "{n}", At most, 0)' for n in sorted(keep)][:14],
                     [self.show(plan.text["out"]), *self.sound("out"), put(OUT[p - 1], "Set To", 1), f'Kill Unit("Player {p}", "Any unit")',
                      f'Kill Unit("Player {p}", "Buildings")'], keep=True)
            for first in self.firsts[1:] if "back" in side else ():
                self.add(f"Player {p}", [cell(OUT[p - 1], "At least", 1), cell(WAVE, "Exactly", first)],
                         [f'Create Unit("Player {p}", "{n}", {count}, "view{p}")' for n, count in side["back"].items()]
                         + [put(OUT[p - 1], "Set To", 0), f'Center View("view{p}")'])

    def telling(self):
        plan, done = self.plan, 0
        for tip in plan.text["tips"]:
            self.add(self.humans, [self.elapsed(tip["at"])], [self.show(tip["say"])])
        for i, w in enumerate(plan.waves, 1):
            stage = plan.stages[w["stage"]]
            if w["first"]:
                wav = [f'Play WAV("{scmap.wav_trigger_literal(stage["sound"])}", 0)'] if "sound" in stage else []
                self.add(self.humans, [cell(WAVE, "Exactly", i)], [self.show(stage["say"], left=plan.hordes - done, done=done)] + wav)
            elif i % plan.every == 0:
                self.add(self.humans, [cell(WAVE, "Exactly", i)], [self.show(plan.text["progress"], done=done, left=plan.hordes - done)])
            done += w["size"]
        self.add(self.humans, [cell(WARN, "At least", 1)], [self.show(plan.text["breach"]), *self.sound("breach"), 'Minimap Ping("hunt")'], keep=True)

    # --- 적 ---

    def counting(self):
        """남아 있는 사람을 세고, 빈 줄을 치운다. 도중에 나간 자리도 같다."""
        self.add(FOE, ["Always()"], [f'Set Alliance Status("Player {p}", Enemy)' for p in self.seats])
        self.add(FOE, ["Always()"], [put(HEADS, "Set To", 0), put(BUSY, "Set To", 0), put(WARN, "Set To", 0), put(TIMER, "Add", 1)], keep=True)
        for p in self.seats:
            self.add(FOE, [cell(HERE_NOW[p - 1], "At least", 1)], [put(HEADS, "Add", 1), put(HERE_NOW[p - 1], "Subtract", 1)], keep=True)
        for g in range(len(self.gates)):
            for p in self.lanes:
                self.add(FOE, [cell(QUEUE[g][p - 1], "At least", 1)], [put(BUSY, "Set To", 1)], keep=True)

    def calling(self):
        """다음 무리를 부른다. 남은 적이 기준 아래로 준 채 쉬는 시간이 지났거나, 정한 초가 됐을 때다."""
        plan = self.plan
        self.add(FOE, [self.elapsed(self.d["money"]["first_wait"]), cell(WAVE, "Exactly", 0)], [put(GO, "Set To", 1)])
        for s, stage in enumerate(plan.stages):
            first, last = self.span(s)
            here = [cell(WAVE, "At least", first), cell(WAVE, "At most", last if self.loop else min(last, self.count - 1)), cell(BUSY, "Exactly", 0)]
            if plan.caps[s] is not None:
                # 지금 있는 사람의 줄에서만 떼가 오므로 기준도 그 줄의 수만큼이다
                for n in [None] if plan.shared else self.seats:
                    cap = round(plan.caps[s] * (n or len(self.lanes)))
                    who = here + ([cell(HEADS, "Exactly", n)] if n else [])
                    self.add(FOE, who + [f'Command("{FOE}", "Men", At most, {cap})'], [put(CALM, "Add", 1)], keep=True)
                    self.add(FOE, who + [f'Command("{FOE}", "Men", At least, {cap + 1})'], [put(CALM, "Set To", 0)], keep=True)
                self.add(FOE, here + [cell(CALM, "At least", turns(stage.get("rest", 0)))], [put(GO, "Set To", 1)], keep=True)
            if "every" in stage:
                self.add(FOE, here + [cell(TIMER, "At least", turns(stage["every"]))], [put(GO, "Set To", 1)], keep=True)
        if self.loop:          # 정한 시간까지 마지막 단계를 되풀이한다
            self.add(FOE, [cell(GO, "Exactly", 1), cell(WAVE, "Exactly", self.count)], [put(WAVE, "Set To", self.firsts[-1] - 1)], keep=True)
        for i, w in enumerate(plan.waves, 1):
            acts = [put(WAVE, "Set To", i), put(GO, "Set To", 0), put(CALM, "Set To", 0), put(TIMER, "Set To", 0), put(BUSY, "Set To", 1)]
            for gate, size in w["split"].items():
                acts += [put(QUEUE[self.gates.index(gate)][p - 1], "Add", size) for p in self.lanes if size]
            gate = self.gates.index(next(iter(w["split"])))
            acts += [f'Create Unit("{FOE}", "{self.unit(k)}", {n}, "nest{gate}{p}")' for k, n in w["extra"].items() for p in self.lanes]
            acts += [put(TEAM, "Set To", 1)] if w["once"] else []
            self.add(FOE, [cell(GO, "Exactly", 1), cell(WAVE, "Exactly", i - 1)], acts, keep=self.loop)
            per = plan.stages[w["stage"]].get("once_per")
            for more in range(per + 1, len(self.seats) + 1, per) if w["once"] and per else ():       # 사람이 많으면 대장의 수를 늘린다. 체력은 안 바꾼다
                self.add(FOE, [cell(TEAM, "At least", 1), cell(WAVE, "Exactly", i), cell(HEADS, "At least", more)], [put(TEAM, "Add", 1)], keep=True)
            for p in self.seats if w["once"] else ():      # 대장은 사람이 있는 줄로 앞에서부터 하나씩 온다
                self.add(FOE, [cell(TEAM, "At least", 1), cell(WAVE, "Exactly", i), cell(HERE_NOW[p - 1], "At least", 1)],
                         [f'Create Unit("{FOE}", "{self.unit(k)}", {n}, "nest{gate}{p}")' for k, n in w["once"].items()] + [put(TEAM, "Subtract", 1)], keep=True)
        # 빈 줄에서는 부대도 대장도 치운다. 모두에게 하나뿐인 대장은 남긴다. 그것까지 치우면 나가는 것만으로 대장 잡기를 이긴다
        kinds = [self.unit(k) for k in plan.foes if k not in plan.lone]
        for p in self.seats if not plan.shared else ():
            self.add(FOE, [self.elapsed(3), cell(HERE_NOW[p - 1], "Exactly", 0)], [f'Remove Unit At Location("{FOE}", "{k}", All, "lane{p}")' for k in kinds])
        for p in self.seats:
            nests = range(len(self.gates))
            self.add(FOE, [self.elapsed(3), cell(HERE_NOW[p - 1], "Exactly", 0)],
                     [f'Remove Unit("Player {p}", "Any unit")'] + ([] if plan.shared else [put(QUEUE[g][p - 1], "Set To", 0) for g in nests]
                                                                   + [f'Remove Unit At Location("{FOE}", "{k}", All, "nest{g}{p}")' for g in nests for k in kinds]), keep=True)

    def spawning(self):
        """줄마다 부대가 나와 기지로 걸어간다. 밀린 부대가 많으면 한꺼번에 더 나온다."""
        plan, groups = self.plan, []
        for s, stage in enumerate(plan.stages):          # 구성이 같은 이웃 단계는 트리거를 함께 쓴다
            first, last = self.span(s)
            if groups and groups[-1][2] == stage["horde"]:
                groups[-1][1] = last
                groups[-1][3] |= set(stage.get("from") or self.gates[:1])
            else:
                groups.append([first, last, stage["horde"], set(stage.get("from") or self.gates[:1])])
        for g, gate in enumerate(self.gates):
            for p in self.lanes:
                for first, last, horde, used in groups:
                    for n in (3, 1) if gate in used else ():
                        self.add(FOE, [cell(QUEUE[g][p - 1], "At least", n), cell(WAVE, "At least", first), cell(WAVE, "At most", last),
                                       f'Bring("{FOE}", "Men", "nest{g}{p}", At most, 40)', f'Command("{FOE}", "Men", At most, {UNIT_LIMIT + 60})'],
                                 [f'Create Unit("{FOE}", "{self.unit(k)}", {count * n}, "nest{g}{p}")' for k, count in horde.items()]
                                 + [put(QUEUE[g][p - 1], "Subtract", n)], keep=True)
                self.add(FOE, [f'Bring("{FOE}", "Men", "nest{g}{p}", At least, 1)'], [f'Order("{FOE}", "Men", "nest{g}{p}", "end{p}", patrol)'], keep=True)

    def breaking(self):
        """기지 안까지 들어왔을 때. 몰림: 떼 전체가 남은 건물로 간다. 그대로: 빈 기지에 닿은 적만 옮겨 간다. 목숨: 들어온 만큼 깎이고 사라진다."""
        how, seats, lanes = self.d["breach"]["how"], self.seats, self.lanes
        self.add(FOE, [cell(ALERT, "At least", 1)], [put(ALERT, "Subtract", 1)], keep=True)
        inside = {p: f'Bring("{FOE}", "Men", "end{p}", At least, 1)' for p in lanes}
        for p in seats:
            self.add(FOE, [inside[p], cell(ALERT, "Exactly", 0), cell(HERE_NOW[p - 1], "At least", 1)], [put(WARN, "Set To", 1)], keep=True)
        for p in lanes:
            self.add(FOE, [inside[p], cell(ALERT, "Exactly", 0)], [put(ALERT, "Set To", 12), 'Move Location("%s", "Men", "end%d", "hunt")' % (FOE, p)], keep=True)
        if how == "목숨":
            for p, k, n in [(p, self.unit(k), n) for p in lanes for k in self.plan.foes if k not in self.plan.lone for n in (20, 5, 1)]:
                self.add(FOE, [f'Bring("{FOE}", "{k}", "end{p}", At least, {n})'],
                         [f'Remove Unit At Location("{FOE}", "{k}", {n}, "end{p}")', put(LEAK, "Add", n)]
                             + [f'Set Score("Player {q}", Subtract, {n}, Custom)' for q in seats], keep=True)
            # 하나뿐인 대장은 들어와도 안 사라진다. 들여보내는 것으로 이길 수 없게, 그 기지를 부수고 나면 남은 기지로 간다
            for k in map(self.unit, self.plan.lone):
                for p in seats:
                    self.add(FOE, [cell(ALERT, "Exactly", 12), f'Command("{FOE}", "{k}", At least, 1)', f'Command("Player {p}", "Buildings", At least, 1)'],
                             [f'Move Location("Player {p}", "Buildings", "Anywhere", "hunt")'], keep=True)
                for p in lanes:
                    self.add(FOE, [cell(ALERT, "Exactly", 12), f'Bring("{FOE}", "{k}", "end{p}", At least, 1)']
                             + ([f'Command("Player {p}", "Buildings", At most, 0)'] if p in seats else []),
                             [f'Order("{FOE}", "{k}", "end{p}", "hunt", patrol)'], keep=True)
            return
        # 살아 있는 기지 가운데 하나로. 몰림에서는 뚫린 기지에 건물이 남았으면 그곳이 먼저다
        for p in seats:
            self.add(FOE, [cell(ALERT, "Exactly", 12), f'Command("Player {p}", "Buildings", At least, 1)'],
                     [f'Move Location("Player {p}", "Buildings", "Anywhere", "hunt")'], keep=True)
        for p in seats if how == "몰림" else ():
            self.add(FOE, [cell(ALERT, "Exactly", 12), inside[p], f'Command("Player {p}", "Buildings", At least, 1)'],
                     [f'Move Location("Player {p}", "Buildings", "Anywhere", "hunt")'], keep=True)
        if how == "몰림":
            self.add(FOE, [cell(ALERT, "Exactly", 12)], [f'Order("{FOE}", "Men", "Anywhere", "hunt", patrol)'], keep=True)
        for p in lanes if how == "그대로" else ():
            self.add(FOE, [cell(ALERT, "Exactly", 12), inside[p]] + ([f'Command("Player {p}", "Buildings", At most, 0)'] if p in seats else []),
                     [f'Order("{FOE}", "Men", "end{p}", "hunt", patrol)'], keep=True)

    def shaking(self):
        """가끔 모두 다시 보낸다. 길에서 멈춘 적 때문에 다음 무리가 안 오는 일을 막는다."""
        self.add(FOE, [cell(SHAKE, "At least", 1)], [put(SHAKE, "Subtract", 1)], keep=True)
        calm = [cell(SHAKE, "Exactly", 0), cell(ALERT, "Exactly", 0)]
        for p in self.lanes:
            who = [] if self.plan.shared else [cell(HERE_NOW[p - 1], "At least", 1)]
            self.add(FOE, calm + who, [f'Order("{FOE}", "Men", "lane{p}", "end{p}", patrol)'], keep=True)
        self.add(FOE, calm, [put(SHAKE, "Set To", 24)], keep=True)


    def loading(self):
        """리버의 스캐럽과 캐리어의 인터셉터를 늘 채운다. 안 채우면 때리지 못한다."""
        for p in self.seats:
            mine = [n for n in waves.HANGAR if n in {**self.plan.side(p)["start"], **dict.fromkeys(self.plan.side(p)["trains"])}]
            if mine:
                self.add(f"Player {p}", ["Always()"], [f'Modify Unit Hanger Count("Player {p}", "{n}", 8, 0, "Anywhere")' for n in mine], keep=True)
        foes = [n for n in waves.HANGAR if n in {self.plan.name(f["id"]) for f in self.plan.foes.values()}]
        if foes:
            self.add(FOE, ["Always()"], [f'Modify Unit Hanger Count("{FOE}", "{n}", 8, 0, "Anywhere")' for n in foes], keep=True)


SPARE = ["Protoss Vespene Gas Orb Type 1", "Protoss Vespene Gas Orb Type 2", "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2"]


def triggers(plan):
    """트리거 글. 설계에 나온 유닛이 변수 칸과 겹치면 그 칸만 다른 유닛으로 옮긴다. 적이 쓰는 유닛은 죽을 때마다 값이 바뀐다."""
    text, spare = Triggers(plan).text(), iter(SPARE)
    for name in sorted({plan.name(f["id"]) for f in plan.foes.values()} | {row[0] for row in plan.more_units} | set(plan.kit)):
        if f'Set Deaths("{FOE}", "{name}"' in text:
            other = next(spare, None)
            if other is None:
                raise RecipeError(f"{name} 은 변수로 쓰는 칸인데 옮길 곳이 없습니다. 다른 유닛을 고르세요.")
            text = re.sub(rf'(Deaths\("{FOE}", "){re.escape(name)}"', rf'\g<1>{other}"', text)
    return text
