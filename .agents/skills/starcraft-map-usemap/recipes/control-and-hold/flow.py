"""설계 → 트리거 글. 장치만 있고 내용은 모두 설계에서 온다.

한 바퀴에서 사람(P1~P7)이 먼저, P8(진행과 적, 시야)이 나중에 돈다. 지킬 건물이 있는 맵만 P7 이 그 건물과 시야의 주인이다. 단계는 P8 의 phase 하나이고, 옮길 단계는 next 에
적어 두었다가 P8 의 맨 끝에서만 옮긴다. 그래서 한 바퀴짜리 단계에서는 사람 쪽 트리거가 꼭 한 번씩 돈다.
"""
import re

import scmap
from plan import SOUNDS, TECHS, Refused

ME, FOE = "Current Player", "Player 8"
COUNT, NEWS, GAP, AGAIN, MINE, READY, FOES, FIGHT, CLEAR, FAIL, OVER = range(1, 12)
WIN, DEAD, LATE, LOST = 1, 2, 3, 4
# 이 맵에 나올 수 없는 유닛의 죽음 수를 변수로 쓴다. 사람 칸에 두는 것은 rank 와 prize 뿐이고 나머지는 P8 칸이다
VARS = dict(zip(("phase", "next", "round", "heads", "alive", "beat", "over", "place", "rank", "wave", "age", "lit", "lives", "prize", "now"), (
    "Khaydarin Crystal Formation", "Psi Emitter", "Data Disc", "Young Chrysalis", "Uraj Crystal", "Khalis Crystal", "Zerg Flag Beacon",
    "Terran Flag Beacon", "Protoss Flag Beacon", "Zerg Beacon", "Protoss Beacon", "Zerg Marker", "Terran Marker", "Protoss Marker", "Terran Beacon")))
SPARE = ("Mining Platform", "Independent Command Center", "Protoss Temple", "Khaydarin Crystal", "Floor Missile Trap", "Floor Hatch (UNUSED)", "Left Wall Missile Trap", "Right Wall Missile Trap")
MARCH = {"push": 24, "roam": 48}            # 적에게 다시 명령하는 간격(바퀴). 배운 맵은 2초마다 우리 자리로 순찰을 보낸다
BEATS = 8                                   # 화면 시계의 1 은 16프레임이고 한 바퀴는 2프레임이다


def presets(plan):
    """체력 비율과 마나 → 트리거에 적는 프리셋 번호(1부터). 맵에 저장된 자리(0부터)는 여기서 1을 뺀 곳이다."""
    shares = sorted({hp for r in plan.rounds for h in range(1, plan.people + 1) for row in plan.crowd(r, h) for _u, _n, hp in row if hp < 100})
    return {("hp", v): i for i, v in enumerate(shares, 1)} | {("energy", 100): len(shares) + 1}


def energized(plan, u):
    """마나를 가득 채워 주는 유닛. 마법을 쓰는 유닛은 배운 맵처럼 마나가 가득 찬 채로 나온다."""
    return plan.facts[u].get("energy") or any(plan.taught(u, t) and TECHS[t].get("energy") for t in plan.tech)


def share_out(n, gates):
    """n 마리를 나오는 곳에 나눈다. [(곳, 수)]"""
    return [(g, n // len(gates) + (i < n % len(gates))) for i, g in enumerate(gates) if n // len(gates) + (i < n % len(gates))]


class Flow:
    def __init__(self, plan, extra=""):
        self.p, self.extra, self.out = plan, extra, []
        self.humans = ", ".join(f'"Player {i}"' for i in range(1, plan.people + 1))
        self.slots, self.spare = presets(plan), list(SPARE)
        self.show = "Player 7" if plan.guarded else FOE
        self.vars, self.order = dict(VARS), list(plan.places)

    def add(self, owner, when, do, keep=True):
        rows = list(do) + (["Preserve Trigger()"] if keep else [])
        if len(rows) > 64:
            raise Refused("트리거 하나에 액션이 64개를 넘었습니다. 한 떼에 섞은 유닛 종류나 나오는 곳을 줄이세요")
        who = owner if owner.startswith('"') else f'"{owner}"'
        self.out.append(f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in when or ["Always()"])
                        + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def is_(self, name, n, how="Exactly", who=FOE):
        return f'Deaths("{who}", "{self.vars[name]}", {how}, {n})'

    def set_(self, name, n, how="Set To", who=FOE):
        return f'Set Deaths("{who}", "{self.vars[name]}", {how}, {n})'

    def say(self, text):
        return f'Display Text Message(Always Display, "{text}")'

    def play(self, key):
        path = self.p.raw.get("sounds", {}).get(key, SOUNDS[key])
        return [f'Play WAV("{path}", 0)'.replace("\\", "\\\\")] if path else []

    def make(self, who, unit, count, where, preset=None):
        real = self.p.specs[unit]["unit"]
        if preset:
            return f'Create Unit with Properties("{who}", "{real}", {count}, "{where}", {self.slots[preset]})'
        return f'Create Unit("{who}", "{real}", {count}, "{where}")'

    def give(self, kit, where):
        return [self.make(ME, u, c, f"{where} mine", ("energy", 100) if energized(self.p, u) else None) for u, c in kit.items()]

    def text(self):
        self.out = []
        self.begin()
        self.people()
        self.lights()
        self.leader()
        text = scmap.TRIGGER_SEP.join(self.out + scmap.hyper_triggers(self.show))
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
        # 시야 유닛의 주인에게서 시야를 받는다. 켜는 쪽이 받는다. 적(P8)에게서 받으면 숨은 적도 보인다
        eyes = [7] * p.guarded + [8] * (not p.guarded or any(p.facts[u].get("hidden") for r in p.rounds for g in r["waves"] for u in g["units"]))
        for i in range(1, p.people + 1):
            others = [k for k in range(1, p.people + 1) if k != i]
            self.add(f"Player {i}", [], [f'Set Alliance Status("Player {k}", Allied Victory)' for k in others]
                     + [f'Set Alliance Status("{self.show}", Ally)'] * p.guarded + [f'Set Alliance Status("{FOE}", Enemy)']
                     + [f'Run AI Script("+Vi{k - 1}")' for k in [*others, *eyes]]
                     + [f'Set Mission Objectives("{t["objectives"]}")', *([f'Leader Board Kills("{t["kills"]}", "Any unit")', "Leaderboard Computer Players(disabled)"] if "kills" in t else []),
                        f'Center View("{p.rounds[0]["where"]} mine")', self.say(t["start"])], keep=False)
        if p.guarded:
            self.add(self.show, [], [f'Set Alliance Status("Player {k}", Ally)' for k in range(1, p.people + 1)] + [f'Set Alliance Status("{FOE}", Enemy)'], keep=False)
        # 적은 숨은 유닛(버로우한 러커)도 본다. 원본이 쓰던 방법이다
        self.add(FOE, [], [f'Set Alliance Status("Player {k}", Enemy)' for k in [*range(1, p.people + 1), *[7] * p.guarded]]
                 + [f'Run AI Script("+Vi{k - 1}")' for k in range(1, p.people + 1)]
                 + [self.set_("round", 1), self.set_("next", COUNT), self.set_("lives", p.lives), f"Set Countdown Timer(Set To, {p.clock['first']})"], keep=False)

    def people(self):
        p, t = self.p, self.p.text
        at = lambda phase: self.is_("phase", phase)
        self.add(self.humans, [], [self.set_("now", 1, "Add")])      # 지금 방에 남아 있는 사람. 죽어서 기다리는 사람도 센다. P8 이 바퀴마다 지운다
        # 살아 있는 사람이 있는지. 나간 사람은 트리거가 돌지 않으니 저절로 빠진다. 마인도 Men 이라 마인을 열면 유닛마다 따로 센다
        mine = sorted({p.specs[u]["unit"] for r in p.rounds for kit in r["mine"] for u in kit} | {p.specs[u]["unit"] for u in p.prize})
        mine += [p.facts[u]["dig"] for u in p.used if p.facts[u].get("dig", p.specs[u]["unit"]) != p.specs[u]["unit"]]
        if "마인 심기" in p.tech and any(p.taught(u, "마인 심기") for u in p.used) or any(p.facts[u]["kind"] == "마인" for r in p.rounds for kit in r["mine"] for u in kit):
            if any(p.facts[u]["kind"] == "다크 아칸" for r in p.rounds for kit in r["mine"] for u in kit):      # 빼앗은 유닛만 남아도 산 것이다
                mine = sorted({*mine, *(p.specs[u]["unit"] for u in p.used)})
            mine = [u for u in mine if u != "Vulture Spider Mine"]
        else:
            mine = ["Men"]
        for unit in mine:
            self.add(self.humans, [f'Command("{ME}", "{unit}", At least, 1)'], [self.set_("alive", 1)])
        for name in self.order:
            for i in range(1, 5):
                self.add(self.humans, [f'Bring("{ME}", "Men", "{name} line {i}", At least, 1)'],
                         [f'Kill Unit At Location("{ME}", "Men", All, "{name} line {i}")', self.say(t["line"])])
        for phase in (COUNT, AGAIN):                     # 들어와 있는 차례대로 1, 2, 3 … 번호를 받는다. 유닛을 주기 직전에 다시 센다
            for i in range(1, p.people + 1):
                self.add(f"Player {i}", [at(phase)], [self.set_("heads", 1, "Add")])
                for k in range(1, i + 1):
                    self.add(f"Player {i}", [at(phase), self.is_("heads", k)], [self.set_("rank", k, who=ME)])
        for n, r in enumerate(p.rounds, 1):
            here, where = [self.is_("round", n)], r["where"]
            for heads in range(1, p.people + 1):
                self.add(self.humans, [at(NEWS), *here, self.is_("heads", heads)], [self.say(p.line(n - 1, heads))])
            gates = dict.fromkeys(g for w in r["waves"] for g in w["from"])
            self.add(self.humans, [at(NEWS), *here], [f'Center View("{where} mine")', *(f'Minimap Ping("{where} foe {g}")' for g in gates), *self.play("round")])
            for rank, kit in p.kits(r, p.people):
                self.add(self.humans, [at(MINE), *here, self.is_("rank", rank + 1, who=ME)], self.give(kit, where))
        if p.prize:                                      # 살아남은 사람이 다음 판에 더 받는 유닛
            for k, where in enumerate(self.order, 1):
                self.add(self.humans, [at(MINE), self.is_("place", k), self.is_("prize", 1, who=ME)], self.give(p.prize, where))
            self.add(self.humans, [at(READY)], [self.set_("prize", 0, who=ME)])
            for unit in mine:                            # 마인만 남은 사람은 산 것이 아니다
                self.add(self.humans, [at(CLEAR), f'Command("{ME}", "{unit}", At least, 1)'], [self.set_("prize", 1, who=ME)])
        for who, me in ((self.humans, ME), (FOE, FOE)):    # 스캐럽과 인터셉터. 트리거로 만든 리버와 캐리어는 비어 있다
            for u in p.used:
                if p.facts[u].get("hangar"):
                    self.add(who, [self.is_("phase", FIGHT, "At most"), self.is_("phase", MINE, "At least")],
                             [f'Modify Unit Hanger Count("{me}", "{p.specs[u]["unit"]}", {5 if p.facts[u]["kind"] == "리버" else 4}, 0, "{k}")' for k in self.order])
        self.add(self.humans, [at(CLEAR)], [f'Remove Unit("{ME}", "Men")', self.say(t["clear"]), *self.play("clear")])
        for left in range(1, p.lives + 1):
            self.add(self.humans, [at(FAIL), self.is_("lives", left)], [self.say(t["retry"].replace("{left}", str(left - 1)))])
        for how, key in ((WIN, "victory"), (DEAD, "defeat"), *((n, k) for n, k in ((LATE, "timeout"), (LOST, "lost")) if k in t)):
            self.add(self.humans, [self.is_("over", how)], [self.say(t[key]), "Victory()" if how == WIN else "Defeat()"], keep=False)

    def lights(self):
        """지금 싸우는 자리만 밝힌다. 자리가 바뀌면 시야 유닛을 모두 치우고 새 자리에 다시 놓는다. 시야 유닛은 로케이션으로 못 지운다."""
        if self.p.sight != "arena":
            return
        import ground
        for k, (name, p) in enumerate(ground.places(self.p).items(), 1):
            rows = [f'Remove Unit("{self.show}", "Map Revealer")', *(f'Create Unit("{self.show}", "Map Revealer", 1, "{name} eye {i}")' for i in range(1, len(p.eyes()) + 1)), self.set_("lit", k)]
            for other in ([self.is_("lit", k - 1, "At most")], [self.is_("lit", k + 1, "At least")]):
                for i in range(0, len(rows), 60):
                    self.add(self.show, [self.is_("phase", NEWS), self.is_("place", k), *other], rows[i:i + 60])

    def leader(self):
        p, zero, last = self.p, "Countdown Timer(At most, 0)", len(self.p.rounds)
        at = lambda phase: self.is_("phase", phase)
        self.add(FOE, [at(COUNT)], [self.set_("next", NEWS)])
        for n, r in enumerate(p.rounds, 1):              # 판이 바뀔 때마다 자리를 적어 둔다
            self.add(FOE, [at(COUNT), self.is_("round", n)], [self.set_("place", self.order.index(r["where"]) + 1)])
        self.add(FOE, [at(NEWS)], [self.set_("next", GAP)])
        self.add(FOE, [at(GAP), zero], [self.set_("next", AGAIN), self.set_("heads", 0)])
        self.add(FOE, [at(AGAIN)], [self.set_("next", MINE)])
        self.add(FOE, [at(MINE)], [self.set_("next", READY), f"Set Countdown Timer(Set To, {p.clock['ready']})"])
        for n, r in enumerate(p.rounds, 1):
            if "guard" in r["goal"]:
                self.add(FOE, [at(MINE), self.is_("round", n)], [f'Create Unit("{self.show}", "{p.building(r["goal"]["guard"])["unit"]}", 1, "{r["where"]} guard")'])
        self.add(FOE, [at(READY), zero], [self.set_("next", FOES)])
        for n, r in enumerate(p.rounds, 1):
            if p.limit(r):
                self.add(FOE, [at(FOES), self.is_("round", n)], [f"Set Countdown Timer(Set To, {p.limit(r)})"])
            for w, g in enumerate(r["waves"]):
                when = [at(FOES)] if w == 0 else [at(FIGHT), self.is_("wave", w), f'Command("{FOE}", "Men", At most, {g["after"]["left"]})' if isinstance(g["after"], dict)
                                                  else self.is_("age", g["after"] * BEATS, "At least")]
                for heads in range(1, p.people + 1) if p.scale else [0]:
                    self.add(FOE, [*when, self.is_("round", n), *([self.is_("now", heads)] if p.scale else [])],
                             [self.make(FOE, u, c, f"{r['where']} foe {gate}", ("hp", hp) if hp < 100 else None)
                              for u, count, hp in p.crowd(r, heads or 1)[w] for gate, c in share_out(count, g["from"])]
                             + [self.set_("wave", w + 1), self.set_("beat", 0)])
        self.add(FOE, [at(FOES)], [self.set_("next", FIGHT), self.set_("age", 0)])
        # 배운 맵: 적의 마나는 늘 가득하다. 그래서 적의 마법은 끊이지 않고, 피드백 한 번에 레이스가 떨어진다
        self.add(FOE, [at(FIGHT)], [f'Modify Unit Energy("{FOE}", "Any unit", 100, 0, "{k}")' for k in self.order])
        self.fight(at, zero)
        clean = [f'Remove Unit("{FOE}", "Men")', *(f'Remove Unit("Player {k}", "Men")' for k in range(1, p.people + 1)), *[f'Remove Unit("{self.show}", "Buildings")'] * p.guarded,
                 *(f'Remove Unit At Location("Player 12", "Men", All, "{k}")' for k in self.order), self.set_("heads", 0), self.set_("next", COUNT), f"Set Countdown Timer(Set To, {p.clock['gap']})"]
        self.add(FOE, [at(CLEAR)], [*clean, self.set_("round", 1, "Add")])
        if p.lives:
            self.add(FOE, [at(FAIL)], [*clean, self.set_("lives", 1, "Subtract"), *([] if p.retry else [self.set_("round", 1, "Add")])])
        for phase in (CLEAR, FAIL):
            self.add(FOE, [at(phase), self.is_("round", last + 1)], [self.set_("next", OVER), self.set_("over", WIN)])
        self.add(FOE, [], [self.set_("alive", 0), self.set_("now", 0)])
        for phase in range(COUNT, OVER + 1):
            self.add(FOE, [self.is_("next", phase)], [self.set_("phase", phase), self.set_("next", 0)])

    def fight(self, at, zero):
        """이겼는지 먼저 정하고 졌는지를 나중에 적어 덮는다. 같이 전멸하면 진 것이다."""
        p = self.p
        self.add(FOE, [at(FIGHT)], [self.set_("beat", 1, "Add"), self.set_("age", 1, "Add")])
        lose = lambda why: [self.set_("next", FAIL)] if p.lives else [self.set_("next", OVER), self.set_("over", why)]
        spent = lambda why: [at(FIGHT), self.is_("lives", 0)] if p.lives else [at(FIGHT)]
        timed = [n for n, r in enumerate(p.rounds, 1) if r["goal"]["kind"] != "survive" and p.limit(r)]      # 안 적으면 시간 제한이 없다
        for n in timed:
            self.add(FOE, [at(FIGHT), self.is_("round", n), zero], lose(LATE))
        won = [self.set_("next", CLEAR), self.set_("over", 0)]
        for n, r in enumerate(p.rounds, 1):
            here, goal, waves = [at(FIGHT), self.is_("round", n)], r["goal"], r["waves"]
            self.add(FOE, [*here, self.is_("wave", len(waves)), f'Command("{FOE}", "Men", At most, 0)'], won)
            if goal["kind"] == "survive":
                self.add(FOE, [*here, zero], won)
            if goal["kind"] == "target":
                out = max(w for w, g in enumerate(waves, 1) if set(g["units"]) & set(goal["units"]))
                self.add(FOE, [*here, self.is_("wave", out, "At least"), *(f'Command("{FOE}", "{p.specs[u]["unit"]}", At most, 0)' for u in goal["units"])], won)
            if "guard" in goal:
                self.add(FOE, [*here, f'Command("{self.show}", "{p.building(goal["guard"])["unit"]}", At most, 0)'], lose(LOST))
        self.add(FOE, [at(FIGHT), self.is_("alive", 0)], lose(DEAD))
        if p.lives:                                      # 목숨이 없으면 여기서 끝난다. 까닭은 차례대로 덮는다
            for why, when in ((LATE, [[self.is_("round", n), zero] for n in timed]), (LOST, [[self.is_("round", n), f'Command("{self.show}", "{p.building(r["goal"]["guard"])["unit"]}", At most, 0)'] for n, r in enumerate(p.rounds, 1) if "guard" in r["goal"]]),
                              (DEAD, [[self.is_("alive", 0)]])):
                for row in when:
                    self.add(FOE, [*spent(why), self.is_("next", FAIL), *row], [self.set_("over", why)])
            self.add(FOE, [*spent(0), self.is_("next", FAIL), self.is_("over", 1, "At least")], [self.set_("next", OVER)])
        turns = {"push": 1, "roam": 6, "stay": 0}
        for n, r in enumerate(p.rounds, 1):              # roam 은 우리 자리로 네 번, 온 곳으로 두 번. 숨어 다녀도 찾아낸다
            here, name, how = [at(FIGHT), self.is_("round", n)], r["where"], r["how"]
            goal, foes = f"{name} guard" if "guard" in r["goal"] else f"{name} mine", {u for g in r["waves"] for u in g["units"]}
            # 명령을 받으면 마인은 땅에서 나온다. 섞여 있으면 나머지에게만 시킨다
            mines = {u for u in foes if p.facts[u]["kind"] == "마인"}
            who = [p.specs[u]["unit"] for u in sorted(foes - mines)] if mines else ["Men"]
            for turn in range(turns[how] if who else 0):
                to = goal if turn < 4 else f"{name} foe {r['waves'][0]['from'][0]}"
                self.add(FOE, [*here, self.is_("beat", turn * MARCH[how] + 2)], [f'Order("{FOE}", "{u}", "{name}", "{to}", patrol)' for u in who])
            if turns[how]:
                self.add(FOE, [*here, self.is_("beat", turns[how] * MARCH[how] + 1, "At least")], [self.set_("beat", 1)])

    def briefing(self):
        t = self.p.text
        first = self.p.specs[next(iter(self.p.rounds[0]["mine"][0]))]["unit"]
        return scmap.briefing_text(t["briefing"], t["objectives"], portraits=[(first, 0)])
