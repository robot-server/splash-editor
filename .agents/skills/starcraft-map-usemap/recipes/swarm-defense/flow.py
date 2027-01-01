"""설계를 로케이션과 트리거 글로 옮긴다. 판 전체의 값은 모두 Player 8 의 죽음 수에 둔다.

사람 칸에 두면 안 된다. 빈자리와 나간 사람 칸의 Set Deaths 는 게임이 무시한다. 한 바퀴는 1.3초이고 하이퍼 트리거는 쓰지 않는다.
"""
import kit
import scmap
from design import MOTHERS, SLOTS, SWARM, TEAM, RecipeError

# 이 맵에 나타나지 않는 유닛의 죽음 수를 변수로 쓴다
STAGE, CLOCK = "Dark Swarm", "Nuclear Missile"           # 지금 단계(1부터, 0은 시작 전), 단계가 시작되고 지난 바퀴
END, ALARM = "Disruption Web", "Terran Marker"           # 1 승리 2 패배, 이번에 알릴 경고 번호
HEADS, FIRST = "Scanner Sweep", "Zerg Marker"            # 지금 사람 수, 시작할 때 사람 수. headcount 를 켰을 때만 쓴다
SEATS = ["Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon", "Flag", "Protoss Marker", "Terran Beacon"]
RESTS = ["Terran Civilian", "Zerg Beacon", "Protoss Beacon", "Young Chrysalis", "Psi Disrupter"]                    # 경고마다 쉬는 바퀴
BEATS = ["Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal", "Psi Emitter", "Data Disc"]                                    # 산란 박자
WAVES = ["Power Generator", "Protoss Vespene Gas Orb Type 1", "Protoss Vespene Gas Orb Type 2", "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2"]   # 몰려 나왔다 쉬는 물결
STOPS = ["Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2", "Ion Cannon"]                          # 산란하는 것이 가다가 서는 때
VARIABLES = {STAGE, CLOCK, END, ALARM, HEADS, FIRST, *SEATS, *RESTS, *BEATS, *WAVES, *STOPS}
GUARD = kit.CAP - 90                    # 맵의 유닛이 이만큼 차면 산란을 멈춘다
CLOCK_UNIT = kit.CLOCK
turns = lambda seconds: max(1, round(seconds / kit.CYCLE))
elapsed = lambda seconds: max(1, round(seconds / kit.CLOCK))


def paths(plan):
    """쓰는 길마다 (이름, 길, 플레이어, 유닛). 떼는 앞으로 돌고, 산란하는 것은 저마다 정한 쪽으로 돈다."""
    out = [(f"road{i}", ring, SWARM[i], "Men") for i, ring in enumerate(plan.rings)]
    for m in plan.mothers:
        ring = plan.rings[m["road"]]
        out.append((f"road{m['road']}" + ("back" if m["way"] == "뒤" else ""), ring.back() if m["way"] == "뒤" else ring, MOTHERS, m["unit"]))
    return out


def locations(plan):
    limit = (plan.land.width * 32, plan.land.height * 32)
    px = lambda b: tuple(max(0, min(limit[i % 2], round(v * 32))) for i, v in enumerate(b))
    out = {}
    for name, ring, _owner, _unit in paths(plan):
        out.update({f"{name} {i}": px(ring.corner_box(i)) for i in range(ring.n)})
        out.update({f"{name} go{k}": px(box) for k, (box, _to) in enumerate(ring.orders())})
    for k, m in enumerate(plan.mothers):
        (x, y), (w, h) = plan.rings[m["road"]].corners[m["from"]], m["crush"] or [4, 4]
        out[f"nest{k}"] = px((x - w / 2, y - h / 2, x + w / 2, y + h / 2))
    for k, (_id, (x, y), _r) in enumerate(plan.mouths):
        out[f"mouth{k}"] = px((x - 2, y - 2, x + 2, y + 2))
    if len(out) > 240:
        raise RecipeError(f"land.roads: 로케이션이 {len(out)}개 필요해 게임 한도 255에 가깝습니다. 비스듬한 토막이나 길의 수를 줄이세요")
    return out


class Flow:
    def __init__(self, plan):
        self.p, self.d, self.t, self.out = plan, plan.design, plan.design["text"], []
        self.seats = range(1, plan.seats + 1)
        self.humans, self.us, self.them = ", ".join(f'"Player {p}"' for p in self.seats), plan.line(self.t["forces"][0]), plan.line(self.t["forces"][1])

    # --- 조각 ---

    def add(self, owner, conds, acts, keep=False):
        rows = [a for a in acts if a]
        owner = owner if owner.startswith('"') else f'"{owner}"'
        for i in range(0, len(rows), 60):            # 한 트리거에 액션은 64줄까지다
            body = rows[i:i + 60] + (["Preserve Trigger()"] if keep else [])
            self.out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds) + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")

    def show(self, text, **more):
        return f'Display Text Message(Always Display, "{self.p.line(text, **more)}")'

    def hear(self, path):
        return f'Play WAV("{scmap.wav_trigger_literal(path)}", 0)' if path else ""

    var = staticmethod(lambda name, how, value: f'Deaths("{TEAM}", "{name}", {how}, {value})')
    put = staticmethod(lambda name, how, value: f'Set Deaths("{TEAM}", "{name}", {how}, {value})')

    def killed(self, how, value):
        return f'Kill("{self.us}", "Men", {how}, {value})'

    def alive(self, how, value):
        return f'Command("{self.them}", "Men", {how}, {value})'

    def give(self, row, sign=1):
        return [f'Set Resources("Current Player", {"Add" if row[k] > 0 else "Subtract"}, {abs(row[k])}, {k})' for k in ("ore", "gas") if row.get(k)]

    def cases(self, key, which):
        """사람 수에 따라 달라지는 값: [(조건들, 곱할 수)]. headcount 를 안 켰으면 하나뿐이다."""
        rows = (self.d["headcount"] or {}).get(key)
        return [([self.var(which, "Exactly", n)], rows[n - 1]) for n in self.seats] if rows else [([], 1)]

    # --- 트리거 ---

    def triggers(self):
        self.people()
        self.brood()
        self.ends()
        return scmap.TRIGGER_SEP.join(self.out + self.p.extra)

    def people(self):
        d, t, add, show = self.d, self.t, self.add, self.show
        counting = any((d["headcount"] or {}).values())
        used = [int(o[-1]) for o in SWARM[:len(self.p.rings)]] + [7]
        for p in self.seats:            # headcount 를 켰을 때만 자리마다 살아 있다는 표시를 남긴다. 나가면 떼가 네 바퀴 만에 지운다
            add(f"Player {p}", ["Always()"], [self.put(SEATS[p - 1], "Set To", 4) if counting else "", 'Set Invincibility("Current Player", "Any unit", "Anywhere", enabled)'], keep=True)
            others = [q for q in self.seats if q != p]
            add(f"Player {p}", ["Always()"], [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others] + [f'Set Alliance Status("Player {q}", Enemy)' for q in used]
                + [f'Run AI Script("+Vi{q - 1}")' for q in others + used]
                + [f'Set Resources("Current Player", Set To, {d["start"][k]}, {k})' for k in ("ore", "gas")]
                + ["Leaderboard Computer Players(disabled)", f'Leader Board Kills("{self.p.line(t["board"])}", "Men")', self.hear((d["sounds"] or {}).get("start")), show(t["start"])])
        kids = [(n, kit.ARMS[n]["kids"]) for rows in d["arms"].values() for n in rows if "kids" in kit.ARMS[n]]
        if kids:
            add(self.humans, ["Always()"], [f'Modify Unit Hanger Count("Current Player", "{n}", {k}, 0, "Anywhere")' for n, k in kids], keep=True)
        goal, limit = d["win"]["kills"] or 0, d["lose"]["limit"]
        for conds, times in self.cases("goal", FIRST):
            for more, wide in self.cases("limit", FIRST):
                if conds and more and conds != more:
                    continue
                facts = {"goal": round(goal * times), "limit": round(limit * wide), "minutes": round((d["win"]["survive"] or d["lose"]["seconds"] or 0) / 60)}
                add(self.humans, list(dict.fromkeys(conds + more)) or ["Always()"], [f'Set Mission Objectives("{self.p.line(t["objectives"], **facts)}")'])
        for x in t["tips"]:
            add(self.humans, [f'Elapsed Time(At least, {elapsed(x["at"])})'], [self.hear(x["sound"]), show(x["say"])])
        for i, s in enumerate(self.p.stages, 1):
            add(self.humans, [self.var(STAGE, "Exactly", i), f"Elapsed Time(At least, {24 if i == 1 else 1})"], [self.hear(s["sound"]), show(s["say"])])
        self.money()
        mark = t["progress"]
        if mark and goal:
            for conds, times in self.cases("goal", HEADS):
                end = round(goal * times)
                for n in mark["at"] or range(mark["every"], end, mark["every"]):
                    if n < end:
                        add(self.humans, conds + [self.killed("At least", n), self.killed("At most", n + max(40, end // 12))], [show(mark["say"], kills=n, left=end - n)])
        for j, a in enumerate(t["alarms"], 1):
            for conds, wide in self.cases("limit", FIRST):
                add(self.humans, [self.var(ALARM, "Exactly", j)] + conds, [self.hear(a["sound"]), show(a["say"], alive=round(limit * wide * a["at"]), limit=round(limit * wide))], keep=True)
        for m in self.p.mothers:
            if m["hp"]:
                prize = m["prize"] or {"ore": 0, "gas": 0}
                add(self.humans, [f'Deaths("{MOTHERS}", "{m["unit"]}", At least, 1)'], self.give(prize) + [self.hear(m["sound"]), show(m["gone"], ore=prize["ore"], gas=prize["gas"])])
        for value, key, act in ((1, "victory", "Victory()"), (2, "defeat", "Defeat()")):
            add(self.humans, [self.var(END, "Exactly", value)], [self.hear((d["sounds"] or {}).get(key)), show(t[key]), act])

    def money(self):
        inc, own = self.d["income"], lambda n: f'Kill("Current Player", "Men", At least, {n})'
        for r in inc["purse"]:
            sums = {k: abs(r[k]) for k in ("ore", "gas")}
            if r["warning"]:
                self.add(self.humans, [own(max(1, r["kills"] - r["warn"]))], [self.show(r["warning"], **sums)])
            self.add(self.humans, [own(r["kills"])], self.give(r) + [self.hear(r["sound"]), self.show(r["say"], **sums)])
        if inc["bounty"]:
            most = self.d["win"]["kills"] or 4000
            marks = range(inc["bounty"]["every"], most + 1, inc["bounty"]["every"])
            for n in marks:
                self.add(self.humans, [own(n)], self.give(inc["bounty"]))
        if inc["wage"]:
            step, most = inc["wage"]["every"], (self.d["win"]["survive"] or 60 * self.d["difficulty"]["minutes"][1] * 1.5)
            for k in range(1, int(most / step) + 1):
                self.add(self.humans, [f"Elapsed Time(At least, {elapsed(k * step)})"], self.give(inc["wage"]))

    def brood(self):
        d, p, add, var, put = self.d, self.p, self.add, self.var, self.put
        # 산란하는 것: 길을 따라 돈다. 설 때가 되면 제자리로 가라고 시킨다
        for k, (m, (name, ring, owner, unit)) in enumerate(zip(p.mothers, paths(p)[len(p.rings):])):
            going = [f'Order("{owner}", "{unit}", "{name} go{i}", "{name} {to}", move)' for i, (_box, to) in enumerate(ring.orders())]
            if m["stops"]:
                go = turns(m["stops"]["go"])
                add(MOTHERS, [var(STOPS[k], "At most", go)], going, keep=True)
                add(MOTHERS, [var(STOPS[k], "At least", go + 1)], [f'Order("{owner}", "{unit}", "Anywhere", "nest{k}", move)'], keep=True)
            else:
                add(MOTHERS, ["Always()"], going, keep=True)
        lit = d["land"]["reveal"]
        if lit["what"] == "road":       # 한 번 본 땅은 계속 보인다. 리빌러를 치워 맵의 유닛 수를 아낀다
            add(MOTHERS, [f"Elapsed Time(At least, {elapsed(lit['seconds'])})"], [f'Remove Unit("{MOTHERS}", "Map Revealer")'])
        add(TEAM, ["Always()"], [f'Set Alliance Status("Player {q}", Enemy)' for q in self.seats])
        most = max(len(s["lay"]) for s in p.stages)
        waves = sorted({j for s in p.stages for j, x in enumerate(s["lay"]) if x["burst"]})
        rests = range(len(self.t["alarms"]))
        add(TEAM, ["Always()"], [put(ALARM, "Set To", 0), put(CLOCK, "Add", 1)] + [put(RESTS[j], "Subtract", 1) for j in rests] + [put(b, "Add", 1) for b in BEATS[:most]]
            + [put(WAVES[j], "Add", 1) for j in waves] + [put(STOPS[k], "Add", 1) for k, m in enumerate(p.mothers) if m["stops"]], keep=True)
        for k, m in enumerate(p.mothers):
            if m["stops"]:
                add(TEAM, [var(STOPS[k], "At least", turns(m["stops"]["go"]) + turns(m["stops"]["rest"]) + 1)], [put(STOPS[k], "Set To", 1)], keep=True)
        if any((d["headcount"] or {}).values()):
            add(TEAM, ["Always()"], [put(HEADS, "Set To", 0)], keep=True)
            for n in self.seats:
                add(TEAM, [var(SEATS[n - 1], "At least", 1)], [put(HEADS, "Add", 1), put(SEATS[n - 1], "Subtract", 1)], keep=True)
            for n in self.seats:
                add(TEAM, [var(FIRST, "Exactly", 0), var(HEADS, "Exactly", n)], [put(FIRST, "Set To", n)])
        add(TEAM, ["Always()"], ['Remove Unit("Player 12", "Men")', 'Remove Unit("Player 12", "Buildings")'], keep=True)       # 도중에 나간 사람의 유닛
        for k, m in enumerate(p.mothers):
            crush = [f'Kill Unit At Location("{self.us}", "{what}", All, "nest{k}")' for what in ["Men"] + ["Buildings"] * m["buildings"]] if m["crush"] else []
            add(TEAM, self.lives(m) or ["Always()"], [f'Move Location("{MOTHERS}", "{m["unit"]}", "Anywhere", "nest{k}")'] + crush, keep=True)
        self.steps()
        self.lays()
        for i, ring in enumerate(p.rings):
            add(TEAM, ["Always()"], [f'Order("{SWARM[i]}", "Men", "road{i} go{k}", "road{i} {to}", move)' for k, (_box, to) in enumerate(ring.orders())], keep=True)

    def lives(self, m):
        """잡을 수 있는 것은 살아 있을 때만 따라다닌다."""
        return [f'Command("{MOTHERS}", "{m["unit"]}", At least, 1)'] if m["hp"] else []

    def steps(self):
        """단계를 넘긴다: 팀이 잡은 수, 지난 시간, 남은 적 가운데 하나로."""
        d, stages, clock = self.d, self.p.stages, self.d["clock"]
        whole = {"survive": d["win"]["survive"], "lose": d["lose"]["seconds"]}.get(clock)
        for i, s in enumerate(stages, 1):
            when, fresh = s["start"], [self.put(STAGE, "Set To", i), self.put(CLOCK, "Set To", 0)] + [self.put(b, "Set To", 0) for b in BEATS[:len(s["lay"])] + WAVES[:len(s["lay"])]]
            after = stages[i]["start"]["seconds"] if i < len(stages) else None
            if clock == "stage" and after:
                fresh.append(f"Set Countdown Timer(Set To, {elapsed(after)})")
            elif whole and i == 1:
                fresh.append(f"Set Countdown Timer(Set To, {elapsed(whole)})")
            here = [self.var(STAGE, "Exactly", i - 1)]
            if i == 1:
                self.add(TEAM, here, fresh)
            elif when["kills"]:
                for conds, times in self.cases("goal", HEADS):
                    self.add(TEAM, here + conds + [self.killed("At least", round(when["kills"] * times))], fresh)
            elif when["seconds"]:
                self.add(TEAM, here + [self.var(CLOCK, "At least", turns(when["seconds"]))], fresh)
            else:                       # 앞 단계의 적이 나올 틈을 준 뒤에 센다
                self.add(TEAM, here + [self.var(CLOCK, "At least", 8), self.alive("At most", when["left"])], fresh)

    def lays(self):
        """박자가 차면 낳는다. 맵의 유닛이 거의 차면 쉰다. 물결은 몰려 나왔다 쉬고, 랜덤은 스위치 둘로 고른다."""
        p, var, put = self.p, self.var, self.put
        spots = {m["id"]: (f"nest{k}", m["road"], self.lives(m), k) for k, m in enumerate(p.mothers)} | {name: (f"mouth{k}", r, [], None) for k, (name, _at, r) in enumerate(p.mouths)}
        if any(len(p.units_of(x)) > 1 for s in p.stages for x in s["lay"]):
            self.add(TEAM, ["Always()"], ['Set Switch("Switch 1", randomize)', 'Set Switch("Switch 2", randomize)'], keep=True)
        for i, s in enumerate(p.stages, 1):
            for j, x in enumerate(s["lay"]):
                where, road, lives, k = spots[x["at"]]
                conds = [var(STAGE, "Exactly", i), var(BEATS[j], "At least", x["every"]), var(END, "Exactly", 0), f'Command("All players", "Any unit", At most, {GUARD})'] + lives
                if x["burst"]:
                    on, off = turns(x["burst"]["on"]), turns(x["burst"]["off"])
                    self.add(TEAM, [var(STAGE, "Exactly", i), var(WAVES[j], "At least", on + off)], [put(WAVES[j], "Set To", 0)], keep=True)
                    conds.append(var(WAVES[j], "At most", on - 1))
                if x["only"]:
                    conds.append(var(STOPS[k], "At least", turns(p.mothers[k]["stops"]["go"]) + 1))
                kinds = p.units_of(x)
                for n, unit in enumerate(kinds):
                    pick = [f'Switch("Switch {b + 1}", {"set" if n >> b & 1 else "not set"})' for b in range({1: 0, 2: 1, 4: 2}[len(kinds)])]
                    for more, times in self.cases("lay", HEADS):
                        self.add(TEAM, conds + pick + more, [f'Create Unit("{SWARM[road]}", "{unit}", {max(1, round(x["count"] * times))}, "{where}")', put(BEATS[j], "Set To", 0)], keep=True)

    def ends(self):
        d, add, var, put = self.d, self.add, self.var, self.put
        for j in range(len(self.t["alarms"]), 0, -1):          # 큰 경고부터 본다. 하나가 뜨면 작은 것은 쉰다
            a = self.t["alarms"][j - 1]
            for conds, wide in self.cases("limit", FIRST):
                add(TEAM, conds + [var(ALARM, "Exactly", 0), var(RESTS[j - 1], "Exactly", 0), self.alive("At least", round(d["lose"]["limit"] * wide * a["at"]))],
                    [put(ALARM, "Set To", j)] + [put(RESTS[k], "Set To", turns(a["rest"])) for k in range(j)], keep=True)
        w, open_ = d["win"], var(END, "Exactly", 0)
        ways = []
        if w["kills"]:
            ways.append([conds + [self.killed("At least", round(w["kills"] * times))] for conds, times in self.cases("goal", HEADS)])
        if w["survive"]:
            ways.append([[f'Elapsed Time(At least, {elapsed(w["survive"])})']])
        if w["mothers"]:
            ways.append([[f'Deaths("{MOTHERS}", "{m["unit"]}", At least, 1)' for m in self.p.mothers]])
        if w["need"] == "all":
            joined = [[]]
            for way in ways:
                joined = [a + b for a in joined for b in way]
            ways = [joined]
        for way in ways:
            for conds in way:
                add(TEAM, [open_] + conds, [put(END, "Set To", 1)])
        for conds, wide in self.cases("limit", FIRST):
            add(TEAM, [open_] + conds + [self.alive("At least", round(d["lose"]["limit"] * wide))], [put(END, "Set To", 2)])
        if d["lose"]["seconds"]:
            add(TEAM, [open_, f'Elapsed Time(At least, {elapsed(d["lose"]["seconds"])})'], [put(END, "Set To", 2)])


def briefing(plan):
    t, d = plan.design["text"], plan.design
    facts = {"goal": d["win"]["kills"] or 0, "limit": d["lose"]["limit"], "minutes": round((d["win"]["survive"] or d["lose"]["seconds"] or 0) / 60)}
    face = plan.mothers[0]["unit"] if plan.mothers else next(iter(d["foes"]))
    return scmap.briefing_text([plan.line(x) for x in t["briefing"]], plan.line(t["objectives"], **facts), 7000, [(face, 0)])
