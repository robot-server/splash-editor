"""한 판의 규칙을 트리거 글로 옮긴다. 수치와 자리는 모두 설계에서 온다.

사람마다 제 구역 번호를 갖고 혼자서도 나아간다. 승강기는 여럿일 수 있고 되돌아가기도 한다. 무기는 몸이 바뀌는 것으로 나타낸다. 순찰병은 자리에 닿을 때마다 다음 자리를
주사위로 고른다. 그래서 길을 외워도 소용이 없고 보고 판단해야 한다. 한 바퀴는 사람 1~6 → P7 차례로 돈다.
"""
from __future__ import annotations

import re

import form
from form import COLORS, TAG, by, varies

FOE, PROPS, ME, TEAM = "Player 7", "Player 8", "Current Player", "Force 1"
HUMANS = [f"Player {n}" for n in range(1, 7)]
SEP = "\n\n//" + "-" * 65 + "//\n\n"
EYE = "Map Revealer"
CYCLES = 12                                   # 하이퍼 트리거로 1초에 도는 횟수(2프레임에 한 바퀴)
# 값을 담는 칸. 이 맵에 나올 일이 없는 유닛의 죽은 수다. 판 전체의 값은 모두 P7(컴퓨터) 칸에 둔다.
# P9~P12 에는 Set Deaths 가 먹히지 않는다(EUD 맵은 예외). 거기 흩어 두었더니 게임에서 시작하자마자 졌다. P8 은 중립이라 함께 피한다.
SPARE = ["Protoss Temple", "Psi Disrupter", "Ion Cannon", "Overmind Cocoon", "Stasis Cell/Prison", "Zerg Overmind", "Warp Gate", "Protoss Fleet Beacon",
         "Protoss Observatory", "Protoss Arbiter Tribunal", "Protoss Forge", "Protoss Stargate", "Terran Barracks", "Terran Bunker", "Power Generator",
         "Protoss Gateway", "Zerg Queen's Nest", "Zerg Evolution Chamber", "Zerg Defiler Mound", "Protoss Citadel of Adun", "Protoss Templar Archives",
         "Zerg Spire", "Zerg Greater Spire", "Zerg Hydralisk Den", "Zerg Ultralisk Cavern", "Terran Factory", "Terran Starport", "Terran Armory"]
# SPARE 로 모자라면 차례로 더 쓴다: 건물과 장식, 설계에 못 쓰는 유닛, 설계가 안 쓴 유닛. 포탑, 알, 마법처럼 엔진이 스스로 만들고 없애는 것은 뺀다
NEVER = {4, 6, 13, 14, 18, 24, 26, 31, 33, 35, 36, 40, 59, 73, 85, 97, 101, 105, 176, 177, 178, 188, 202, 214, 215, *range(194, 200)}


def spare(P: form.Plan, busy=()) -> list[str]:
    """변수로 쓸 수 있는 유닛 이름. 이 맵에 나오는 것(busy 는 더 얹은 것)은 뺀다."""
    names = [n for i, n in enumerate(P.stats) if i not in NEVER]
    ids = {n: i for i, n in enumerate(P.stats)}
    names.sort(key=lambda n: (n in form.SPEED or ids[n] >= 216, not 106 <= ids[n] < 216, ids[n]))
    used = {*P.units(), *P.d["props"].values(), *busy}
    return [n for n in dict.fromkeys([*SPARE, *names]) if n not in used]


MINE = {k: u for k, u in zip(("area", "form", "lives", "wait", "out", "told", "n_hostage", "n_saved", "n_lost", "n_gate", "n_task", "n_fake", "n_alarm", "n_calm", "n_team", "n_escape", "look", "nag", "aboard", "fell"), SPARE)}


def esc(text: str) -> str:
    text = TAG.sub(lambda m: chr(COLORS[m[1]]) if m[1] in COLORS else m[0], text.replace("|", "\n"))
    return "".join("\\r\\n" if c == "\n" else "\\" + c if c in '"\\' else f"\\x{ord(c):02X}" if ord(c) < 32 else c for c in text)


def trig(who, conds, acts, keep=True) -> str:
    who, acts = [who] if isinstance(who, str) else who, list(acts) + (["Preserve Trigger()"] if keep else [])
    if len(conds) > 16 or len(acts) > 64:
        raise ValueError(f"트리거 하나에 조건 {len(conds)}개, 동작 {len(acts)}개입니다(16개, 64개까지)")
    return ("Trigger(%s){\nConditions:\n" % ",".join(f'"{w}"' for w in who) + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def cyc(seconds: float) -> int:
    return max(1, round(seconds * CYCLES))


def bring(who, unit, where, how="At least", n=1):
    return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'


def owns(who, unit, how="At least", n=1):
    return f'Command("{who}", "{unit}", {how}, {n})'


def make(who, unit, n, where):
    return f'Create Unit("{who}", "{unit}", {n}, "{where}")'


def order(who, unit, a, b, how="attack"):
    return f'Order("{who}", "{unit}", "{a}", "{b}", {how})'


def my(name, how, n):
    return f'Deaths("{ME}", "{MINE[name]}", {how}, {n})'


def set_my(name, how, n, who=ME):
    return f'Set Deaths("{who}", "{MINE[name]}", {how}, {n})'


def places(P: form.Plan) -> dict[str, tuple]:
    """로케이션 이름 → 타일 상자 (x, y, 너비, 높이)."""
    out, (w, h) = {}, P.d["map"]["size"]

    def box(name, p, a, b):
        x, y = p[0] + .5 - a / 2, p[1] + .5 - b / 2
        out[name] = (max(0, x), max(0, y), a, b)
    for i, a in enumerate(P.areas):
        out[f"zone {i}"] = (*a["at"], *a["size"])
        box(f"in {i}", P.at(i, a["in"]), 5, 3)
        for x in P.exits(i):
            box(x["name"], P.at(i, x["at"]), 3, 2)
        for key, size in (("panel", (3, 2)), ("launch", (3, 3)), ("target", (3, 3))):
            if key in a:
                box(f"{key} {i}", P.at(i, a[key]), *size)
        if "gate" in a:
            x, y, gw, gh = a["gate"]
            out[f"gate {i}"] = (*P.at(i, (x, y)), gw, gh)
        for name, rows, size in (("spot", a.get("pickup", {}).get("spots", []), 2), ("loot", a.get("loot", {}).get("spots", []), 2), ("food", a.get("food", []), 2), ("extra", a.get("extra", []), 2),
                                 ("lure", a.get("lures", []), 2), ("cell", a.get("cells", []), 2), ("dog", a.get("dogs", {}).get("from", []), 3)):
            for k, p in enumerate(rows):
                box(f"{name} {i}.{k}", P.at(i, p), size, size)
        for k, e in enumerate(a.get("eyes", [])):
            out[f"eye {i}.{k}"] = (*P.at(i, e["box"][:2]), *e["box"][2:])
        if a.get("boss", {}).get("style") == "tank":
            for k, p in enumerate(a["boss"]["spots"]):
                box(f"tank {i}.{k}", P.at(i, p), 3, 3)
        if "field" in a:
            for k, p in enumerate(P.banks(i)):
                box(f"bank {i}.{k}", p, 3, 2)
            for r in range(a["field"]["rows"]):
                for c in range(a["field"]["columns"]):
                    x, y, cw, ch = P.cell(i, r, c)
                    out[f"mine {i}.{r}.{c}"] = (max(0, x), y, min(w, x + cw) - max(0, x), ch)
                    box(f"step {i}.{r}.{c}", P.step(i, r, c), 1, 1)
            for r in range(a["field"]["rows"] + 1):
                for c in range(a["field"]["columns"]):
                    box(f"lane {i}.{r}.{c}", P.lane(i, r, c), 1.5, 1)
    for p, (i, _u, nodes, *_rest) in enumerate(P.patrols):
        for k, at in enumerate(nodes):
            box(f"node {p}.{k}", at, 3, 3)
    start = P.at(0, P.areas[0]["in"])
    if P.hostage:
        box("hug", start, 4, 3)
    if P.loud:
        side = P.d["alarm"].get("near", 1) * 2 + 1        # 몸 한 타일에 near 만큼 양쪽으로
        box("me", start, side, side)
        box("noise", start, 3, 3)
    return out


class Rules:
    def __init__(self, P: form.Plan, busy=()):
        self.P, self.d, self.out, self.vars = P, P.d, [], {}
        self.slots = iter([(FOE, u) for u in spare(P, busy)])
        self.types = [f.type for f in P.forms]
        self.alarm = P.d.get("alarm", {}) if P.loud else {}

    # -- 짧은 말 --
    def slot(self, name):
        if name not in self.vars:
            free = next(self.slots, None)
            if free is None:
                raise ValueError(f"areas: 값을 담을 칸이 모자랍니다({len(self.vars)}개까지). 구역이나 순찰을 줄이세요")
            self.vars[name] = free
        return self.vars[name]

    def is_(self, name, how, n):
        who, u = self.slot(name)
        return f'Deaths("{who}", "{u}", {how}, {n})'

    def put(self, name, how, n):
        who, u = self.slot(name)
        return f'Set Deaths("{who}", "{u}", {how}, {n})'

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def fill(self, text, n=0):
        for k, v in {"인질": sum(a["kind"] == "hostage" for a in self.P.areas), "필요": self.d.get("need", 0), "수": n}.items():
            text = text.replace("{" + k + "}", str(v))
        return esc(text)

    def say(self, text, n=0):
        return f'Display Text Message(Always Display, "{self.fill(text, n)}")'

    def word(self, key, n=0):
        return self.say(self.d["text"][key], n)

    def play(self, key):
        name = self.d["sounds"][key]
        path = name if "\\" in name else f"sound\\Misc\\{name}.wav"
        return 'Play WAV("%s", 1000)' % path.replace("\\", "\\\\")

    def tell(self, key):
        """모든 사람에게 알린다. 글은 트리거 주인에게만 보여서 사람마다 표시를 남긴다."""
        return set_my("n_" + key, "Set To", 1, TEAM)

    def dice(self):
        return ['Set Switch("Switch 1", randomize)', 'Set Switch("Switch 2", randomize)']

    def rolled(self, r):
        return [f'Switch("Switch {b + 1}", {"set" if r >> b & 1 else "not set"})' for b in range(2)]

    def crowds(self, *tables):
        """사람 수마다 다른 표가 있으면 (인원, 그때의 조건), 없으면 한 번만."""
        return [(n, [self.is_("people", "Exactly", n)]) for n in range(1, self.d["players"] + 1)] if varies(*tables) else [(self.d["crew"], [])]

    def build(self, extra: str = "") -> str:
        for step in (self.start, self.body, self.pick, self.hostages, self.missile, self.mines, self.noise, self.lift, self.signs, self.death, self.news, self.ending,
                     self.clock, self.checks, self.enter, self.squad, self.dogs, self.patrol, self.guide):
            step()
        if extra:
            self.out.append(self.token(extra).strip())
        import scmap
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    def token(self, text):
        """더 얹는 트리거의 이름표. {칸:done 3} 은 Deaths·Set Deaths 의 앞 두 인자, {구역:lab} 은 그 구역의 번호(0부터), {내칸:lives} 는 사람 칸의 유닛 이름."""
        def one(m):
            kind, name = m[1], m[2]
            if kind == "구역" and name in self.P.no:
                return str(self.P.no[name])
            if kind == "칸" and name in self.vars:
                return '"%s", "%s"' % self.vars[name]
            if kind == "내칸" and name in MINE:
                return f'"{MINE[name]}"'
            raise ValueError(f"더 얹는 트리거에 모르는 이름표가 있습니다: {m[0]}")
        text = re.sub(r"\{(구역):([^{}]*)\}", one, text)
        return re.sub(r"\{(칸|내칸):([^{}]*)\}", one, text)

    # -- 사람 --
    def start(self):
        self.add(HUMANS, [], [
            self.put("people", "Add", 1), set_my("area", "Set To", 1), self.put("reach 0", "Set To", 1),
            *[f'Set Alliance Status("{h}", Allied Victory)' for h in HUMANS], f'Set Alliance Status("{FOE}", Enemy)', f'Set Alliance Status("{PROPS}", Ally)',
            *[f'Run AI Script("+Vi{i}")' for i in range(6)], make(ME, self.types[0], 1, "in 0"), 'Center View("in 0")', *self.glimpse(0),
            f'Set Mission Objectives("{self.fill(self.d["objectives"])}")', f'Leader Board Points("{esc(self.d["board"])}", Custom)', "Leaderboard Computer Players(disabled)",
            self.word("start")], keep=False)
        for n, crowd in self.crowds(self.d["lives"]):
            k = by(self.d["lives"], n)
            self.add(HUMANS, ["Elapsed Time(At least, 2)", *crowd], [set_my("lives", "Set To", k), f'Set Score("{ME}", Set To, {k}, Custom)'], keep=False)
        self.add(HUMANS, ["Elapsed Time(At least, 5)"], [self.say(self.P.areas[0]["enter"]), set_my("nag", "Set To", 0)], keep=False)

    def body(self):
        alive = [my("area", "At least", 1), my("out", "Exactly", 0)]
        self.add(HUMANS, alive, [self.put("alive", "Add", 1)])
        if self.d["win"] == "모두":
            self.add(HUMANS, [*alive, my("aboard", "Exactly", 0)], [self.put("missing", "Set To", 1)])
            self.add(HUMANS, [my("aboard", "At least", 1)], [set_my("aboard", "Subtract", 1)])
        for n, h in enumerate(HUMANS, 1):              # 나간 사람의 트리거는 멈춘다. 이 칸이 비면 나간 것이다
            self.add(h, [my("area", "At least", 1)], [self.put(f"here {n}", "Set To", cyc(3))])
        self.add(HUMANS, [my("told", "At least", 1)], [set_my("told", "Subtract", 1)])
        if self.P.hostage:
            self.add(HUMANS, [owns(ME, self.P.hostage.type)], [f'Move Location("{ME}", "{self.P.hostage.type}", "Anywhere", "hug")'])

    def pick(self):
        """무기를 주우면 몸이 바뀐다. 치료약과 재투입 상자는 한 사람이 한 번씩 쓴다."""
        for i, a in enumerate(self.P.areas):
            if i in self.P.gives:
                f = self.P.gives[i]
                for k in range(len(a["pickup"]["spots"])):
                    for was in sorted(x for x in self.P.enters[i] if x < f):
                        self.add(HUMANS, [my("area", "Exactly", i + 1), my("form", "Exactly", was), self.is_(f"spot {i}", "Exactly", k + 1), bring(ME, self.types[was], f"spot {i}.{k}")],
                                 [f'Remove Unit("{ME}", "{self.types[was]}")', make(ME, self.types[f], 1, f"spot {i}.{k}"), set_my("form", "Set To", f), set_my("nag", "Set To", 0), self.say(a["pickup"]["say"]), self.play("pick")])
            for k in range(len(a.get("loot", {}).get("spots", []))):
                self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"done {i}", "Exactly", 0), self.is_(f"loot {i}", "Exactly", k + 1), bring(ME, "Men", f"loot {i}.{k}")],
                         [self.put(f"done {i}", "Set To", 1), set_my("n_task", "Set To", i + 1, TEAM), f'Remove Unit At Location("{PROPS}", "{self.d["props"]["loot"]}", All, "loot {i}.{k}")'])
            for k in range(len(a.get("food", []))):
                self.add(HUMANS, [my("area", "Exactly", i + 1), bring(ME, "Men", f"food {i}.{k}")],
                         [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "food {i}.{k}")', self.word("food"), self.play("pick")], keep=False)
            for k in range(len(a.get("extra", []))):
                self.add(HUMANS, [my("area", "Exactly", i + 1), "Elapsed Time(At least, 3)", bring(ME, "Men", f"extra {i}.{k}")],
                         [set_my("lives", "Add", 1), f'Set Score("{ME}", Add, 1, Custom)', self.word("extra"), self.play("pick")], keep=False)
            for k in range(len(a.get("lures", []))):
                self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"lure {i}.{k}", "Exactly", 0), bring(ME, "Men", f"lure {i}.{k}")],
                         [self.put(f"lure {i}.{k}", "Set To", cyc(30)), f'Minimap Ping("lure {i}.{k}")', self.word("lure"), self.play("alarm")])

    def doors(self, i):
        """승강기마다 (승강기, 다 됐다는 조건들, 하나씩 모자란 조건들). 할 일이 곧 문이 열리는 조건이다."""
        for x in self.P.exits(i):
            pairs = [(self.is_(f"done {k}", "At least", 1), self.is_(f"done {k}", "Exactly", 0)) for k in x["need"]]
            if x["arm"]:
                pairs.append((my("form", "At least", self.P.gives[i]), my("form", "At most", self.P.gives[i] - 1)))
            if x["to"] is None and self.d.get("need"):
                pairs.append((self.is_("saved", "At least", self.d["need"]), self.is_("saved", "At most", self.d["need"] - 1)))
            if self.alarm.get("lock") and i in self.P.loud:
                pairs.append((self.is_(f"alert {i}", "Exactly", 0), self.is_(f"alert {i}", "At least", 1)))
            yield x, [a for a, _ in pairs], [b for _, b in pairs]

    def hostages(self):
        for i, a in enumerate(self.P.areas):
            if a["kind"] == "hostage":
                u, todo = self.P.hostage.type, self.is_(f"done {i}", "Exactly", 0)
                self.add(HUMANS, [my("area", "Exactly", i + 1), todo, owns(PROPS, u), bring(ME, "Men", "hug")],
                         [f'Give Units to Player("{PROPS}", "{ME}", "{u}", All, "Anywhere")', self.put(f"met {i}", "Set To", 1), self.tell("hostage")])
                if a.get("wake"):
                    self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"met {i}", "Exactly", 1), owns(ME, u)], self.ring(i), keep=False)
                quiet = [self.is_(f"alert {i}", "Exactly", 0)] if self.alarm.get("lock") and i in self.P.loud else []
                for x in self.P.exits(i):
                    self.add(HUMANS, [bring(ME, u, x["name"]), todo, self.is_("open", "Exactly", 1), *quiet],
                             [f'Remove Unit("{ME}", "{u}")', self.put(f"done {i}", "Set To", 1), self.put("saved", "Add", 1), self.tell("saved")])

    def missile(self):
        for i, a in enumerate(self.P.areas):
            if a["kind"] == "missile":
                u = self.P.missile.type
                for f in sorted({*self.P.enters[i], self.P.gives.get(i, 0)}):
                    self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"done {i}", "Exactly", 0), self.is_("fly", "Exactly", 0), owns(TEAM, u, "Exactly", 0), bring(ME, self.types[f], f"panel {i}")],
                             [make(ME, u, 1, f"launch {i}"), self.put("fly", "Set To", cyc(self.d.get("again", 6))), f'Center View("launch {i}")', f'Minimap Ping("target {i}")', self.word("launch"), self.play("lift")])
                self.add(HUMANS, [bring(ME, u, f"target {i}")],
                         [f'Kill Unit("{ME}", "{u}")', f'Remove Unit At Location("{PROPS}", "{self.d["props"]["gate"]}", All, "gate {i}")', self.put(f"done {i}", "Set To", 1), self.tell("gate")])

    def mines(self):
        for i, a in enumerate(self.P.areas):
            if i in self.P.strip:
                f = self.P.strip[i]
                self.add(HUMANS, [my("area", "Exactly", i + 1), my("form", "At least", f + 1)],
                         [*[f'Remove Unit("{ME}", "{u}")' for u in self.types[f + 1:]], make(ME, self.types[f], 1, f"in {i}"), set_my("form", "Set To", f), self.word("stripped"), self.play("alarm")], keep=False)
            for r in range(a.get("field", {}).get("rows", 0)):
                for c in range(a["field"]["columns"]):
                    for safe in range(a["field"]["columns"]):
                        if safe != c:
                            self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"row {i}.{r}", "Exactly", safe + 1), bring(ME, "Men", f"mine {i}.{r}.{c}")],
                                     [f'Kill Unit At Location("{ME}", "Men", All, "mine {i}.{r}.{c}")', self.word("mine"), self.play("alarm")])
            for k, e in enumerate(a.get("eyes", [])):
                if e["does"] == "죽음":
                    self.add(HUMANS, [my("area", "Exactly", i + 1), *self.lit(i, k, e), bring(ME, "Men", f"eye {i}.{k}")],
                             [f'Kill Unit At Location("{ME}", "Men", All, "eye {i}.{k}")', self.word("eye"), self.play("alarm")])

    # -- 경보. 게임에는 "들켰다" 는 조건이 없어 거리, 드론, 쓰러짐, 경비가 죽음으로 잰다 --
    def lit(self, i, k, e):
        return [self.is_(f"eye {i}.{k}", "At least", 2), self.is_(f"eye {i}.{k}", "At most", cyc(e["on"]))]

    def ring(self, i):
        """사람 쪽 트리거에서 쓴다. me 는 그 사람의 둘레다."""
        return [self.put(f"alert {i}", "Set To", cyc(self.alarm["last"])), self.put(f"ring {i}", "Set To", 1), self.put("rings", "Add", 1), f'Move Location("{ME}", "Men", "me", "noise")', self.tell("alarm")]

    def noise(self):
        if not self.alarm:
            return
        for f, u in enumerate(self.types):
            self.add(HUMANS, [my("form", "Exactly", f), owns(ME, u)], [f'Move Location("{ME}", "{u}", "Anywhere", "me")'])
        for i in self.P.loud:
            here, off, on = my("area", "Exactly", i + 1), self.is_(f"alert {i}", "Exactly", 0), self.is_(f"alert {i}", "At least", 1)
            why = [[bring(FOE, "Men", "me"), owns(ME, "Men")]] if self.alarm.get("near") else []
            why += [[*self.lit(i, k, e), bring(ME, "Men", f"eye {i}.{k}")] for k, e in enumerate(self.P.areas[i].get("eyes", [])) if e["does"] == "경보"]
            for conds in why:
                self.add(HUMANS, [here, off, *conds], self.ring(i))
                self.add(HUMANS, [here, on, *conds], [self.put(f"alert {i}", "Set To", cyc(self.alarm["last"])), f'Move Location("{ME}", "Men", "me", "noise")'])      # 보이는 동안은 안 꺼진다
            if self.alarm.get("fall"):
                self.add(HUMANS, [here, off, my("fell", "Exactly", 1)], self.ring(i))
            if self.alarm.get("kill") or self.P.areas[i].get("boss", {}).get("punish") == "경보":
                self.add(HUMANS, [here, off, self.is_(f"cry {i}", "Exactly", 1)], [self.put(f"cry {i}", "Set To", 0), *self.ring(i)])
                self.add(HUMANS, [here, on, self.is_(f"cry {i}", "Exactly", 1)], [self.put(f"cry {i}", "Set To", 0)])
        self.add(HUMANS, [my("fell", "At least", 1)], [set_my("fell", "Set To", 0)])

    def squad(self):
        """경보가 울리면 증원이 승강기에서 나와 소리 난 곳으로 간다. 꺼지면 돌아가 사라진다."""
        if not self.alarm:
            return
        u, count = self.P.backup.type, self.alarm["count"]
        self.add(FOE, [], [self.put("march", "Add", 1)])
        for i in self.P.loud:
            alert, back = lambda how, n: self.is_(f"alert {i}", how, n), bring(FOE, u, f"out {i}")
            for n, crowd in self.crowds(count):
                self.add(FOE, [self.is_(f"ring {i}", "Exactly", 1), *crowd], [self.put(f"ring {i}", "Set To", 0), *([make(FOE, u, by(count, n), f"out {i}"), order(FOE, u, f"zone {i}", "noise")] if by(count, n) else [])])
            self.add(FOE, [alert("At least", 2), self.is_("march", "At least", cyc(2))], [order(FOE, u, f"zone {i}", "noise")])
            self.add(FOE, [alert("Exactly", 1)], [order(FOE, u, f"zone {i}", f"out {i}", "move"), self.tell("calm")])
            self.add(FOE, [alert("At least", 1)], [self.put(f"alert {i}", "Subtract", 1)])
            self.add(FOE, [alert("Exactly", 0), back], [f'Remove Unit At Location("{FOE}", "{u}", All, "out {i}")'])
        self.add(FOE, [self.is_("march", "At least", cyc(2))], [self.put("march", "Set To", 0)])
        if self.alarm.get("kill"):
            for p, (i, unit, nodes, count, *_r) in enumerate(self.P.patrols):
                if i in self.P.loud and unit is not self.P.boss.get(i):
                    for n, crowd in self.crowds(count):
                        if by(count, n):
                            self.add(FOE, [self.is_(f"made {i}", "Exactly", 1), bring(FOE, unit.type, f"zone {i}", "At most", by(count, n) - 1), *crowd], [self.put(f"cry {i}", "Set To", 1)], keep=False)
        if self.alarm.get("limit"):
            self.add(FOE, [self.is_("rings", "At least", self.alarm["limit"]), self.is_("over", "Exactly", 0)], [self.put("over", "Set To", 3)], keep=False)

    def lift(self):
        """승강기. 서 있는 동안만 탈 수 있다. 할 일이 남았으면 왜 안 열리는지 알린다."""
        for i in range(len(self.P.areas)):
            for x, ready, lacks in self.doors(i):
                here = [my("area", "Exactly", i + 1), bring(ME, "Men", x["name"])]
                if x["to"] is not None:
                    j = x["to"]
                    go = [f'Move Unit("{ME}", "Men", All, "{x["name"]}", "in {j}")', set_my("area", "Set To", j + 1), self.put(f"reach {j}", "Set To", 1), set_my("told", "Set To", 0),
                          f'Center View("in {j}")', self.say(self.P.areas[j]["enter"]), self.play("lift"), *self.glimpse(j)]
                elif self.d["win"] == "모두":
                    go = [set_my("aboard", "Set To", cyc(2))]
                    self.add(HUMANS, [*here, *ready, my("aboard", "At least", 1), my("told", "Exactly", 0)], [self.word("team"), set_my("told", "Set To", cyc(6))])
                else:
                    go = [self.put("won", "Set To", 1)]
                self.add(HUMANS, [*here, *ready, self.is_("open", "Exactly", 1)], go)
                if self.d["lift"][1]:
                    self.add(HUMANS, [*here, *ready, self.is_("open", "Exactly", 0), my("told", "Exactly", 0)], [self.word("waiting"), set_my("told", "Set To", cyc(6))])
                for lack in lacks:
                    self.add(HUMANS, [*here, lack, my("told", "Exactly", 0)], [self.word("locked"), set_my("told", "Set To", cyc(6))])

    def glimpse(self, i):
        """안 가 본 곳은 검다. 구역에 들어서면 승강기 둘레를 잠깐 비춘다. 지형과 비콘은 본 뒤에도 남고, 경비는 계속 안 보인다."""
        light = self.d["lead"][0]
        return [set_my("nag", "Set To", 0), *([make(ME, EYE, 1, x["name"]) for x in self.P.exits(i)] + [set_my("look", "Set To", cyc(light))] if light else [])]

    def signs(self):
        """지금 갈 곳을 미니맵에 찍는다. 들어설 때, 할 일이 바뀔 때, 그리고 lead 에 적은 초마다."""
        if self.d["lead"][0]:
            self.add(HUMANS, [my("look", "At least", 2)], [set_my("look", "Subtract", 1)])
            self.add(HUMANS, [my("look", "Exactly", 1)], [f'Remove Unit("{ME}", "{EYE}")', set_my("look", "Set To", 0)])
        if not self.d["lead"][1]:
            return
        self.add(HUMANS, [my("nag", "At least", 1)], [set_my("nag", "Subtract", 1)])
        ping = lambda i, conds, where: self.add(HUMANS, [my("area", "Exactly", i + 1), my("out", "Exactly", 0), my("nag", "Exactly", 0), *conds], [f'Minimap Ping("{w}")' for w in where])
        for i, a in enumerate(self.P.areas):
            todo = self.is_(f"done {i}", "Exactly", 0)
            if a["kind"] == "hostage":
                ping(i, [todo, self.is_(f"met {i}", "Exactly", 0)], [f"cell {i}.{k}" for k in range(len(a["cells"]))])
                ping(i, [todo, self.is_(f"met {i}", "Exactly", 1)], [f"out {i}"])
            if a["kind"] == "missile":
                ping(i, [todo], [f"panel {i}"])
            if a["kind"] == "steal":
                ping(i, [todo], [f"loot {i}.{k}" for k in range(len(a["loot"]["spots"]))])
            if i in self.P.gives and any(x["arm"] for x in self.P.exits(i)):          # 보스는 돌아다니므로 찍지 않는다
                ping(i, [self.is_(f"done {i}", "At least", 1), my("form", "At most", self.P.gives[i] - 1)], [f"spot {i}.{k}" for k in range(len(a["pickup"]["spots"]))])
            for x, ready, lacks in self.doors(i):
                ping(i, ready, [x["name"]])
        self.add(HUMANS, [my("area", "At least", 1), my("nag", "Exactly", 0)], [set_my("nag", "Set To", cyc(self.d["lead"][1]))])

    def death(self):
        gone = [my("area", "At least", 1), my("out", "Exactly", 0), my("wait", "Exactly", 0), "Elapsed Time(At least, 3)", *[owns(ME, t, "Exactly", 0) for t in self.types]]
        fell = [set_my("fell", "Set To", 1)] if self.alarm else []
        most = max(by(self.d["lives"], n) for n in range(1, 7)) + sum(len(a.get("extra", [])) for a in self.P.areas)
        for n in range(1, most + 1):
            self.add(HUMANS, [*gone, my("lives", "Exactly", n)], [set_my("lives", "Set To", n - 1), set_my("wait", "Set To", cyc(self.d.get("respawn", 4))), f'Set Score("{ME}", Set To, {n - 1}, Custom)', self.word("dead", n - 1), *fell])
        free = [f'Give Units to Player("{ME}", "{PROPS}", "{self.P.hostage.type}", All, "Anywhere")'] if self.P.hostage else []
        self.add(HUMANS, [*gone, my("lives", "Exactly", 0)], [set_my("out", "Set To", 1), *free, self.word("out"), *fell])
        self.add(HUMANS, [my("wait", "At least", 2)], [set_my("wait", "Subtract", 1)])
        for i in range(len(self.P.areas)):
            for f in sorted({*self.P.enters[i], *([max(max(self.P.enters[i]), self.P.gives[i])] if i in self.P.gives else [])}):
                self.add(HUMANS, [my("wait", "Exactly", 1), my("area", "Exactly", i + 1), my("form", "Exactly", f)],
                         [make(ME, self.types[f], 1, f"in {i}"), set_my("wait", "Set To", 0), f'Center View("in {i}")', self.word("back")])

    def news(self):
        fresh = set_my("nag", "Set To", 0)
        for key, sound in (("hostage", "alarm"), ("saved", "good"), ("lost", "alarm"), ("gate", "good"), ("fake", "alarm"), ("calm", "good")):
            if key in form.needs_text(self.d):
                self.add(HUMANS, [my("n_" + key, "At least", 1)], [set_my("n_" + key, "Set To", 0), fresh, self.word(key), self.play(sound)])
        if self.alarm:
            limit = self.alarm.get("limit", 0)
            for n in range(1, limit + 1) if limit else [0]:
                self.add(HUMANS, [my("n_alarm", "At least", 1), *([self.is_("rings", "Exactly", n)] if limit else [])], [set_my("n_alarm", "Set To", 0), self.word("alarm", limit - n), self.play("alarm"), 'Minimap Ping("noise")'])
        for i, a in enumerate(self.P.areas):
            say = a.get("boss", a.get("loot", {})).get("say")
            if say:
                self.add(HUMANS, [my("n_task", "Exactly", i + 1)], [set_my("n_task", "Set To", 0), fresh, self.say(say), self.play("good")])
        if "escape" in self.d:
            self.add(HUMANS, [my("n_escape", "At least", 1)], [set_my("n_escape", "Set To", 0), self.say(self.d["escape"]["say"]), self.play("alarm")])

    def ending(self):
        self.add(HUMANS, [self.is_("won", "At least", 1)], [self.word("win"), self.play("win"), "Wait(5000)", "Victory()"], keep=False)
        for n, key, on in ((1, "lose_out", True), (2, "lose_hostage", self.P.hostage), (3, "lose_alarm", self.alarm.get("limit")), (4, "lose_time", "escape" in self.d)):
            if on:
                self.add(HUMANS, [self.is_("over", "Exactly", n), self.is_("won", "Exactly", 0)], [self.word(key), self.play("lose"), "Wait(5000)", "Defeat()"], keep=False)

    # -- 진행 (P7) --
    def clock(self):
        self.add(FOE, [], [*[f'Set Alliance Status("{h}", Enemy)' for h in HUMANS], f'Set Alliance Status("{PROPS}", Ally)'], keep=False)
        for name, n in self.P.draws().items():        # 없는 번호가 나오면 다음 바퀴에 다시 뽑는다. 그래서 확률이 고르다
            self.add(FOE, [self.is_(name, "Exactly", 0)], self.dice())
            for r in range(n):
                self.add(FOE, [self.is_(name, "Exactly", 0), *self.rolled(r)], [self.put(name, "Set To", r + 1)])
        for i, a in enumerate(self.P.areas):
            for key, name, prop in (("pickup", "spot", "weapon"), ("loot", "loot", "loot")):
                for k in range(len(a.get(key, {}).get("spots", []))):
                    self.add(FOE, [self.is_(f"{name} {i}", "Exactly", k + 1)], [make(PROPS, self.d["props"][prop], 1, f"{name} {i}.{k}")], keep=False)
            if a["kind"] in ("sneak", "mines"):
                self.add(FOE, [], [self.put(f"done {i}", "Set To", 1)], keep=False)
        stay, away = map(cyc, self.d["lift"])
        if self.d["lift"][1]:
            self.add(FOE, [], [self.put("lift", "Add", 1), self.put("open", "Set To", 0)])
            self.add(FOE, [self.is_("lift", "At least", stay + away)], [self.put("lift", "Set To", 0)])
            self.add(FOE, [self.is_("lift", "At most", stay - 1)], [self.put("open", "Set To", 1)])
        else:
            self.add(FOE, [], [self.put("open", "Set To", 1)], keep=False)
        if self.P.missile:
            self.add(FOE, [self.is_("fly", "At least", 1)], [self.put("fly", "Subtract", 1)])
        if self.d["win"] == "모두":
            self.add(FOE, [self.is_("alive", "At least", 1), self.is_("missing", "Exactly", 0)], [self.put("won", "Set To", 1)])
            self.add(FOE, [], [self.put("missing", "Set To", 0)])
        if "escape" in self.d:
            e = self.d["escape"]
            self.add(FOE, [self.is_(f"reach {self.P.no[e['from']]}", "Exactly", 1)], [self.put("escape", "Set To", 1), f"Set Countdown Timer(Set To, {e['clock']})", self.tell("escape")], keep=False)
            self.add(FOE, [self.is_("escape", "Exactly", 1), "Countdown Timer(At most, 0)", self.is_("over", "Exactly", 0), self.is_("won", "Exactly", 0)], [self.put("over", "Set To", 4)], keep=False)

    def checks(self):
        """만드는 트리거보다 앞에 둔다. 갓 만든 것을 같은 바퀴에 '없다' 고 세지 않게 한다."""
        P, u = self.P, self.P.hostage.type if self.P.hostage else None
        self.add(FOE, ["Elapsed Time(At least, 5)", self.is_("alive", "Exactly", 0)], [self.put("quiet", "Add", 1)])
        self.add(FOE, [self.is_("alive", "At least", 1)], [self.put("quiet", "Set To", 0)])
        self.add(FOE, [self.is_("quiet", "At least", cyc(2)), self.is_("over", "Exactly", 0)], [self.put("over", "Set To", 1)])
        self.add(FOE, [], [self.put("alive", "Set To", 0)])
        # 나간 사람의 칸은 읽히지도 적히지도 않고, 그 유닛은 중립(P12)이 되어 트리거에 안 잡힐 수 있다. 그래서 P7 의 칸(here)만 보고,
        # 3초 비면 나간 것으로 친다. 그가 데리고 있던 인질은 마지막 자리(hug)에 새로 세운다. 세는 동안(away)에는 인질이 안 보여도 죽었다고 하지 않는다
        self.add(FOE, [], [self.put("away", "Set To", 0), self.put("gone", "Set To", 0)])
        for n, h in enumerate(HUMANS, 1):
            self.add(FOE, [self.is_(f"here {n}", "At least", 1), self.is_(f"here {n}", "At most", cyc(3) - 1)], [self.put("away", "Set To", 1)])
            body = dict.fromkeys([*self.types, *([P.missile.type] if P.missile else []), EYE, *([u] if u else [])])
            self.add(FOE, [self.is_(f"here {n}", "Exactly", 1)], [self.put("gone", "Set To", 1), *[f'Remove Unit("{who}", "{t}")' for who in (h, "Player 12") for t in body]])
            self.add(FOE, [self.is_(f"here {n}", "At least", 1)], [self.put(f"here {n}", "Subtract", 1)])
        for i, a in enumerate(P.areas):
            if a["kind"] == "hostage":
                lost = [self.is_(f"jail {i}", "Exactly", 1), self.is_(f"done {i}", "Exactly", 0), owns(TEAM, u, "Exactly", 0), owns(PROPS, u, "Exactly", 0)]
                self.add(FOE, [*lost, self.is_("gone", "Exactly", 1)], [make(PROPS, u, 1, "hug")])
                self.add(FOE, [*lost, self.is_("away", "Exactly", 0)], [self.put(f"done {i}", "Set To", 1), self.put("dead", "Add", 1), self.tell("lost")])
            if i in P.boss:
                self.add(FOE, [self.is_(f"made {i}", "Exactly", 1), self.is_(f"done {i}", "Exactly", 0), owns(FOE, P.boss[i].type, "Exactly", 0)],
                         [self.put(f"done {i}", "Set To", 1), set_my("n_task", "Set To", i + 1, TEAM), *([f'Kill Unit("{FOE}", "{P.fake[i].type}")'] if i in P.fake else [])])
            if i in P.fake:
                f, punish = P.fake[i].type, a["boss"].get("punish", "없음")
                for s in range(4):
                    hit = [make(FOE, P.dog.type, 2, f"node {self.boss_patrol(i)}.{s % len(a['boss']['spots'])}"), order(FOE, P.dog.type, f"zone {i}", f"in {i}")] if punish == "개" else [self.put(f"cry {i}", "Set To", 1)] if punish == "경보" else []
                    self.add(FOE, [self.is_(f"done {i}", "Exactly", 0), self.is_(f"seed {i}", "Exactly", s + 1), f'Deaths("{FOE}", "{f}", At least, 1)'], [f'Set Deaths("{FOE}", "{f}", Subtract, 1)', *hit, self.tell("fake")])
        if P.hostage:
            room = sum(a["kind"] == "hostage" for a in P.areas) - self.d["need"]
            self.add(FOE, [self.is_("dead", "At least", room + 1), self.is_("over", "Exactly", 0)], [self.put("over", "Set To", 2)], keep=False)
            self.add(FOE, [owns(PROPS, u)], [f'Move Location("{PROPS}", "{u}", "Anywhere", "hug")'])

    def boss_patrol(self, i):
        return next(p for p, row in enumerate(self.P.patrols) if row[0] == i and row[1] is self.P.boss.get(i))

    def enter(self):
        """누가 처음 들어서면 그 구역의 적을 뽑힌 자리에 세운다."""
        P = self.P
        for i, a in enumerate(P.areas):
            mine = [(p, row) for p, row in enumerate(P.patrols) if row[0] == i]
            share = a.get("boss", {}).get("share", 100)
            for s in range(4):
                for n, crowd in self.crowds(share, *[row[3] for _p, row in mine]):
                    acts = [self.put(f"made {i}", "Set To", 1)]
                    for p, (_at, unit, nodes, count, *_r) in mine:
                        if by(count, n):
                            acts.append(make(FOE, unit.type, by(count, n), f"node {p}.{(s + p if unit is not P.boss.get(i) else s) % len(nodes)}"))
                    if i in P.boss:
                        spots = a["boss"]["spots"]
                        if a["boss"]["style"] == "tank":
                            acts.append(make(FOE, P.boss[i].type, 1, f"tank {i}.{s % len(spots)}"))
                        if i in P.fake:
                            acts += [make(FOE, P.fake[i].type, 1, f"node {self.boss_patrol(i)}.{k}") for k in range(len(spots)) if k != s % len(spots)]
                        if by(share, n) < 100:         # 가짜도 같은 만큼 깎는다. 그러지 않으면 체력 막대만 보고 진짜를 안다
                            acts += [f'Modify Unit Hit Points("{FOE}", "{u.type}", {by(share, n)}, 0, "zone {i}")' for u in (P.boss[i], P.fake.get(i)) if u]
                    self.add(FOE, [self.is_(f"reach {i}", "Exactly", 1), self.is_(f"made {i}", "Exactly", 0), self.is_(f"seed {i}", "Exactly", s + 1), *crowd], acts)
            for k in range(len(a.get("cells", []))):
                self.add(FOE, [self.is_(f"reach {i}", "Exactly", 1), self.is_(f"cell {i}", "Exactly", k + 1)],
                         [make(PROPS, P.hostage.type, 1, f"cell {i}.{k}"), self.put(f"jail {i}", "Set To", 1)], keep=False)
            if "field" in a:
                self.add(FOE, [self.is_(f"reach {i}", "Exactly", 1)], [make(PROPS, P.guide.type, 1, f"bank {i}.0"), f'Set Invincibility("{PROPS}", "{P.guide.type}", "zone {i}", enabled)'], keep=False)
            for k, e in enumerate(a.get("eyes", [])):      # 감시 드론. 떠 있는 동안이 걸리는 때다. 중립이 갖고 있어 쏠 수 없다
                name, turn, drone = f"eye {i}.{k}", lambda how, n: self.is_(f"eye {i}.{k}", how, n), self.d["props"]["drone"]
                self.add(FOE, [self.is_(f"made {i}", "Exactly", 1)], [self.put(name, "Add", 1)])
                self.add(FOE, [turn("At least", cyc(e["on"]) + cyc(e["off"]) + 1)], [self.put(name, "Set To", 1)])
                self.add(FOE, [turn("Exactly", 1)], [make(PROPS, drone, 1, name)])
                self.add(FOE, [turn("Exactly", cyc(e["on"]) + 1)], [f'Remove Unit At Location("{PROPS}", "{drone}", All, "{name}")'])

    def dogs(self):
        P = self.P
        homes = [i for i, a in enumerate(P.areas) if "dogs" in a]
        for i, a in enumerate(P.areas):
            r = a.get("boss", {}).get("rage")
            if r:                                      # 게임에는 보스의 남은 체력을 재는 조건이 없어 시간으로 사나워진다
                live = [self.is_(f"made {i}", "Exactly", 1), self.is_(f"done {i}", "Exactly", 0)]
                self.add(FOE, [*live, self.is_(f"rage {i}", "At most", cyc(r["after"]) - 1)], [self.put(f"rage {i}", "Add", 1)])
                if r["call"]:
                    self.add(FOE, [*live, self.is_(f"rage {i}", "At least", cyc(r["after"]))], [make(FOE, P.dog.type, r["call"], f"out {i}"), order(FOE, P.dog.type, f"zone {i}", f"in {i}")], keep=False)
        if not homes:
            return
        u = P.dog.type
        for i in homes:
            a = P.areas[i]["dogs"]
            for k in range(len(a["from"])):
                for n, crowd in self.crowds(a["count"]):
                    if by(a["count"], n):
                        self.add(FOE, [self.is_(f"met {i}", "Exactly", 1), self.is_(f"loose {i}", "Exactly", 0), self.is_(f"dog {i}", "Exactly", k + 1), *crowd],
                                 [self.put(f"loose {i}", "Set To", 1), make(FOE, u, by(a["count"], n), f"dog {i}.{k}")])
        self.add(FOE, [], [self.put("sniff", "Add", 1)])
        for i in homes:
            self.add(FOE, [self.is_("sniff", "At least", cyc(1)), self.is_(f"loose {i}", "Exactly", 1), self.is_(f"done {i}", "Exactly", 0)], [order(FOE, u, f"zone {i}", "hug")])
        self.add(FOE, [self.is_("sniff", "At least", cyc(1))], [self.put("sniff", "Set To", 0)])

    def patrol(self):
        """자리에 서 있을 때만 다음 자리를 고른다. 쫓아가다 길을 벗어난 순찰은 가끔 불러들인다."""
        for p, (i, unit, nodes, _count, pace, line) in enumerate(self.P.patrols):
            n, u, live = len(nodes), unit.type, self.is_(f"made {i}", "Exactly", 1)
            if n > 1:
                r = self.P.areas[i].get("boss", {}).get("rage") if unit is self.P.boss.get(i) else None
                self.add(FOE, [live], [self.put(f"beat {p}", "Add", 1), self.put("go", "Set To", 0)])
                go = [self.put(f"beat {p}", "Set To", 0), self.put("go", "Set To", 1), *([] if line else self.dice())]
                self.add(FOE, [live, self.is_(f"beat {p}", "At least", cyc(pace))], go)
                if r:
                    self.add(FOE, [live, self.is_(f"rage {i}", "At least", cyc(r["after"])), self.is_(f"beat {p}", "At least", cyc(r["pace"]))], go)
                for roll in range(1 if line else 4):
                    for k in range(n):
                        to = (k + 1) % n if line else pick(k, roll, n)
                        if to != k:                    # 가끔은 그 자리에 더 머문다
                            self.add(FOE, [live, self.is_("go", "Exactly", 1), bring(FOE, u, f"node {p}.{k}"), *([] if line else self.rolled(roll))],
                                     [order(FOE, u, f"node {p}.{k}", f"node {p}.{to}"), self.put("go", "Set To", 2)])
            off = [bring(FOE, u, f"node {p}.{k}", "Exactly", 0) for k in range(n)]
            self.add(FOE, [live], [self.put(f"stray {p}", "Add", 1), self.put("go", "Set To", 0)])
            self.add(FOE, [live, self.is_(f"stray {p}", "At least", cyc(max(14, pace * 4)))], [self.put(f"stray {p}", "Set To", 0), self.put("go", "Set To", 3), *self.dice()])
            for roll in range(4 if n > 1 else 1):
                self.add(FOE, [live, self.is_("go", "Exactly", 3), *off, *(self.rolled(roll) if n > 1 else [])], [order(FOE, u, f"zone {i}", f"node {p}.{roll % n}")])
            if unit is not self.P.boss.get(i):
                for k in range(len(self.P.areas[i].get("lures", []))):      # 미끼. 소리 난 곳을 보러 갔다가 한참 뒤에 돌아온다
                    self.add(FOE, [live, self.is_(f"lure {i}.{k}", "Exactly", cyc(30))], [order(FOE, u, f"zone {i}", f"lure {i}.{k}"), self.put(f"stray {p}", "Set To", 0)])
        for i, a in enumerate(self.P.areas):
            for k in range(len(a.get("lures", []))):
                self.add(FOE, [self.is_(f"lure {i}.{k}", "At least", 1)], [self.put(f"lure {i}.{k}", "Subtract", 1)])

    def guide(self):
        """정비병은 안전한 칸만 밟고 지뢰밭을 오간다. 보고 외우거나 바로 뒤를 따라간다."""
        for i, a in enumerate(self.P.areas):
            if "field" not in a:
                continue
            u = self.P.guide.type
            rows, cols = a["field"]["rows"], a["field"]["columns"]
            tick, down, up = self.is_(f"walk {i}", "At least", cyc(.5)), self.is_(f"back {i}", "Exactly", 0), self.is_(f"back {i}", "Exactly", 1)
            here = lambda where: bring(PROPS, u, where)
            row = lambda r, c: self.is_(f"row {i}.{r}", "Exactly", c + 1)
            self.add(FOE, [self.is_(f"made {i}", "Exactly", 1)], [self.put(f"walk {i}", "Add", 1), self.put(f"rest {i}", "Add", 1)])
            for end, turn in ((0, 0), (1, 1)):
                self.add(FOE, [here(f"bank {i}.{end}"), self.is_(f"back {i}", "Exactly", 1 - turn)], [self.put(f"back {i}", "Set To", turn), self.put(f"rest {i}", "Set To", 0)])
            go = lambda way, a, conds, b: self.add(FOE, [tick, way, here(a), *conds], [order(PROPS, u, a, b, "move")])
            ready = self.is_(f"rest {i}", "At least", cyc(4))
            for c in range(cols):                      # 줄 사이 띠에서 옆으로 옮기고, 줄에는 곧게 들어간다. 비스듬히 걸으면 지뢰 칸을 스친다
                go(down, f"bank {i}.0", [ready, row(0, c)], f"lane {i}.0.{c}")
                go(up, f"bank {i}.1", [ready, row(rows - 1, c)], f"lane {i}.{rows}.{c}")
                go(down, f"lane {i}.{rows}.{c}", [], f"bank {i}.1")
                go(up, f"lane {i}.0.{c}", [], f"bank {i}.0")
                for r in range(rows):
                    go(down, f"step {i}.{r}.{c}", [row(r, c)], f"lane {i}.{r + 1}.{c}")
                    go(up, f"step {i}.{r}.{c}", [row(r, c)], f"lane {i}.{r}.{c}")
                    for x in range(cols):              # x 는 지금 선 열, c 는 안전한 열
                        go(down, f"lane {i}.{r}.{x}", [row(r, c)], f"step {i}.{r}.{c}" if x == c else f"lane {i}.{r}.{c}")
                        go(up, f"lane {i}.{r + 1}.{x}", [row(r, c)], f"step {i}.{r}.{c}" if x == c else f"lane {i}.{r + 1}.{c}")
            self.add(FOE, [tick], [self.put(f"walk {i}", "Set To", 0)])


def pick(k: int, r: int, n: int) -> int:
    """자리 k 에서 주사위 r(0~3) 이 고르는 다음 자리. 남는 눈은 제자리에 머문다."""
    others = [j for j in range(n) if j != k]
    if n == 2:
        return others[0] if r < 3 else k
    if n == 3:
        return [others[0], others[1], others[r % 2], k][r]
    return others[r] if r < 3 else k
