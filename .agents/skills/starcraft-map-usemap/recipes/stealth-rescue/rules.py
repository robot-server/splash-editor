"""한 판의 규칙을 트리거 글로 옮긴다. 수치와 자리는 모두 설계에서 온다.

사람마다 제 구역 번호를 갖고 혼자서도 나아간다. 구역은 문으로 이어지고, 한 번 열린 문으로는 누구나 걸어 다닌다. 문이 아닌 곳은 밟으면 옮겨진다. 무기는 몸이 바뀌는 것으로 나타낸다.
순찰병은 적힌 자리를 차례대로 쉬지 않고 오간다. 길과 박자를 외워 그 틈에 지나가는 것이 이 놀이다. 한 바퀴는 사람 1~6 → P7 차례로 돈다.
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
# 153(Unused Zerg Building 2)은 CLI 가 145 로 저장해 두 변수가 한 칸을 쓰게 된다.
# SPARE 로 모자라면 차례로 더 쓴다: 건물과 장식, 설계에 못 쓰는 유닛, 설계가 안 쓴 유닛. 포탑, 알, 마법처럼 엔진이 스스로 만들고 없애는 것은 뺀다
NEVER = {4, 6, 13, 14, 18, 24, 26, 31, 33, 35, 36, 40, 59, 73, 85, 97, 101, 105, 153, 176, 177, 178, 188, 202, 214, 215, *range(194, 200)}


def spare(P: form.Plan, busy=()) -> list[str]:
    """변수로 쓸 수 있는 유닛 이름. 이 맵에 나오는 것(busy 는 더 얹은 것)은 뺀다."""
    names = [n for i, n in enumerate(P.stats) if i not in NEVER]
    ids = {n: i for i, n in enumerate(P.stats)}
    names.sort(key=lambda n: (n in form.SPEED or ids[n] >= 216, not 106 <= ids[n] < 216, ids[n]))
    used = {*P.units(), *P.d["props"].values(), *busy}
    return [n for n in dict.fromkeys([*SPARE, *names]) if n not in used]


MINE = {k: u for k, u in zip(("area", "form", "lives", "wait", "out", "told", "n_hostage", "n_saved", "n_lost", "n_gate", "n_task", "n_fake", "n_alarm", "n_calm", "n_team", "n_escape", "look", "nag", "aboard", "fell", "heal", "shot", "n_talk", "shot1", "shot2", "shot3", "shot4"), SPARE)}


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
            if x["door"]:                          # 문 앞 어디에 서도 된다. leaf 는 문짝만 담는다
                dx, dy, dw, dh = x["door"]
                x0, y0 = max(0, dx - form.GRIP), max(0, dy - form.GRIP)
                out[x["name"]] = (x0, y0, min(w, dx + dw + form.GRIP) - x0, min(h, dy + dh + form.GRIP) - y0)
                out[f"leaf {x['name']}"] = x["door"]
            else:
                box(x["name"], P.at(i, x["at"]), 3, 2)
        for k, x in enumerate(a.get("notes", [])):
            box(f"note {i}.{k}", P.at(i, x["at"]), 5, 4)
            if "light" in x:
                box(f"light {i}.{k}", P.at(i, x["light"]), 1, 1)
        if "meet" in a:
            box(f"meet {i}", P.at(i, a["meet"]["at"]), 4, 3)
        if "at" in a.get("dogs", {}):
            box(f"bark {i}", P.at(i, a["dogs"]["at"]), 5, 4)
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
            drawn = a["field"].get("draw")
            for k, p in enumerate(P.banks(i) if drawn else []):
                box(f"bank {i}.{k}", p, 3, 2)
            for r in range(a["field"]["rows"]):
                for c in range(a["field"]["columns"]):
                    x, y, cw, ch = P.cell(i, r, c)
                    if drawn or c != a["field"]["safe"][r] - 1:
                        out[f"mine {i}.{r}.{c}"] = (max(0, x), y, min(w, x + cw) - max(0, x), ch)
                    if drawn:
                        box(f"step {i}.{r}.{c}", P.step(i, r, c), 1, 1)
            if not drawn:
                continue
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
        """사람 수마다 다른 표가 있으면 (인원, 그때의 조건), 없으면 한 번만. people 은 지금 남아 있는 사람이다. 쓰러져 진 사람도 센다."""
        return [(n, [self.is_("people", "Exactly", n)]) for n in range(1, self.d["players"] + 1)] if varies(*(t[:self.d["players"]] for t in tables)) else [(1, [])]

    def build(self, extra: str = "") -> str:
        for step in (self.start, self.body, self.pick, self.notes, self.talk, self.hostages, self.missile, self.mines, self.noise, self.lift, self.cross, self.signs, self.death, self.news, self.ending,
                     self.clock, self.checks, self.enter, self.squad, self.dogs, self.patrol, self.guide):
            step()
        if extra:
            self.out.append(self.token(extra).strip())
        import scmap
        self.early_loss()
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    def early_loss(self):
        """미사일을 모두 써서 지는 규칙이, 다른 길로 끝에 갈 수 있는데도 켜지면 거절한다. 더 얹은 트리거도 함께 본다."""
        over = self.put("over", "Set To", 5)
        for block in SEP.join(self.out).split(SEP):
            conds, _, acts = block.partition("Actions:")
            shut = frozenset(i for i, a in enumerate(self.P.areas) if a["kind"] == "missile" and self.is_(f"done {i}", "Exactly", 0) in conds)
            if over in acts and ("again" in self.d or self.P.walk(shut)[2]):
                raise ValueError(f"areas: 미사일을 모두 쓰면 지는 규칙이 켜졌는데 다른 길로 끝에 갈 수 있습니다(문이 안 열린 구역: {', '.join(self.P.areas[i]['id'] for i in sorted(shut)) or '안 적힘'})")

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
            f'Set Mission Objectives("{self.fill(self.d["objectives"])}")',
            *([f'Leader Board Points("{esc(self.d["board"])}", Custom)', "Leaderboard Computer Players(disabled)"] if form.revive(self.d) else []),
            self.word("start")], keep=False)
        if form.revive(self.d):
            k = self.d["lives"]
            self.add(HUMANS, ["Elapsed Time(At least, 2)"], [set_my("lives", "Set To", k), f'Set Score("{ME}", Set To, {k}, Custom)'], keep=False)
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
                        self.add(HUMANS, [my("area", "Exactly", i + 1), my("form", "Exactly", was), *self.here(f"spot {i}", k), bring(ME, self.types[was], f"spot {i}.{k}")],
                                 [f'Remove Unit("{ME}", "{self.types[was]}")', make(ME, self.types[f], 1, f"spot {i}.{k}"), set_my("form", "Set To", f), set_my("nag", "Set To", 0), self.say(a["pickup"]["say"]), self.play("pick")])
            for k in range(len(a.get("loot", {}).get("spots", []))):
                self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"done {i}", "Exactly", 0), *self.here(f"loot {i}", k), bring(ME, "Men", f"loot {i}.{k}")],
                         [self.put(f"done {i}", "Set To", 1), set_my("n_task", "Set To", i + 1, TEAM), f'Remove Unit At Location("{PROPS}", "{self.d["props"]["loot"]}", All, "loot {i}.{k}")'])
            for k in range(len(a.get("food", []))):
                at, heal = [my("area", "Exactly", i + 1), bring(ME, "Men", f"food {i}.{k}")], f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "food {i}.{k}")'
                self.add(HUMANS, at, [heal, self.word("food"), self.play("pick")], keep=False)
                if not self.d.get("food_once"):       # 원본은 밟을 때마다 낫는다. 게임이 트리거를 돌리는 박자(1.3초)로 되풀이한다
                    self.add(HUMANS, [*at, my("heal", "Exactly", 0)], [heal, set_my("heal", "Set To", cyc(1.3))])
            for k in range(len(a.get("extra", []))):
                self.add(HUMANS, [my("area", "Exactly", i + 1), "Elapsed Time(At least, 3)", bring(ME, "Men", f"extra {i}.{k}")],
                         [set_my("lives", "Add", 1), f'Set Score("{ME}", Add, 1, Custom)', self.word("extra"), self.play("pick")], keep=False)
            for k in range(len(a.get("lures", []))):
                self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"lure {i}.{k}", "Exactly", 0), bring(ME, "Men", f"lure {i}.{k}")],
                         [self.put(f"lure {i}.{k}", "Set To", cyc(30)), f'Minimap Ping("lure {i}.{k}")', self.word("lure"), self.play("alarm")])

        if any(a.get("food") for a in self.P.areas) and not self.d.get("food_once"):
            self.add(HUMANS, [my("heal", "At least", 1)], [set_my("heal", "Subtract", 1)])

    def here(self, name, k):
        """물건이 k 째 자리에 있다는 조건. 자리가 하나면 늘 거기라 조건이 없다."""
        return [self.is_(name, "Exactly", k + 1)] if name in self.P.draws() else []

    def notes(self):
        """가까이 가면 나오는 안내. 무엇이 어디 있는지 말하고 그 자리를 비춘다. 사람마다 한 번씩이다."""
        for i, a in enumerate(self.P.areas):
            for k, x in enumerate(a.get("notes", [])):
                self.add(HUMANS, [my("area", "Exactly", i + 1), bring(ME, "Men", f"note {i}.{k}")], [self.say(x["say"]), *([make(ME, EYE, 1, f"light {i}.{k}")] if "light" in x else [])], keep=False)

    def talk(self):
        """인질에게 다가가면 말을 나누고, 말이 끝나면 인질은 죽는다. 데려가지 않는다."""
        line = 0
        for i, a in enumerate(self.P.areas):
            if "meet" not in a:
                continue
            m, name = a["meet"], f"talk {i}"
            self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(name, "Exactly", 0), bring(ME, "Men", f"meet {i}")], [self.put(name, "Set To", 1)])
            self.add(FOE, [self.is_(name, "At least", 1)], [self.put(name, "Add", 1)])
            for k, v in enumerate(m["say"]):
                line += 1
                self.add(FOE, [self.is_(name, "At least", 2 + k * cyc(3.5))], [set_my("n_talk", "Set To", line, TEAM)], keep=False)
                self.add(HUMANS, [my("n_talk", "Exactly", line)], [set_my("n_talk", "Set To", 0), self.say(v)])
            line += 1
            self.add(FOE, [self.is_(name, "At least", 2 + len(m["say"]) * cyc(3.5) - cyc(1))], [f'Kill Unit At Location("{PROPS}", "{m["unit"]}", All, "meet {i}")', set_my("n_talk", "Set To", line, TEAM)], keep=False)
            goal = [f'Set Mission Objectives("{self.fill(m["objectives"])}")'] if "objectives" in m else []
            self.add(HUMANS, [my("n_talk", "Exactly", line)], [set_my("n_talk", "Set To", 0), self.play("alarm"), *goal])

    def doors(self, i):
        """나가는 곳마다 (그곳, 다 됐다는 조건들, 하나씩 모자란 조건들). 할 일과 들고 있는 무기가 곧 문이 열리는 조건이다."""
        for x in self.P.exits(i):
            pairs = [(self.is_(f"done {k}", "At least", 1), self.is_(f"done {k}", "Exactly", 0)) for k in x["need"] if not self.P.free(k)]
            if x["form"]:
                pairs.append((my("form", "At least", x["form"]), my("form", "At most", x["form"] - 1)))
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

    def shot(self, i):
        """이 구역의 미사일을 썼는지 적는 사람 칸. 구역마다 따로 두어야 갈림길의 다른 미사일을 써도 안 섞인다."""
        n = [k for k, a in enumerate(self.P.areas) if a["kind"] == "missile"].index(i)
        return f"shot{n}" if n else "shot"

    def missile(self):
        for i, a in enumerate(self.P.areas):
            if a["kind"] == "missile":
                u = self.P.missile.type
                go = [make(ME, u, 1, f"launch {i}"), f'Center View("launch {i}")', f'Minimap Ping("target {i}")', self.word("launch"), self.play("lift")]
                todo = [my("area", "Exactly", i + 1), self.is_(f"done {i}", "Exactly", 0)]
                if "again" in self.d:                 # 터지면 얼마 뒤에 다시 나온다
                    for f in self.P.bodies(i):
                        self.add(HUMANS, [*todo, self.is_("fly", "Exactly", 0), owns(TEAM, u, "Exactly", 0), bring(ME, self.types[f], f"panel {i}")], [*go, self.put("fly", "Set To", cyc(self.d["again"]))])
                else:                                 # 원본처럼 한 사람에 하나. 모두 쓰고도 못 열 때 다른 길이 없으면 진다(clock)
                    self.add(HUMANS, [*todo, bring(ME, "Men", f"panel {i}")], [*go, set_my(self.shot(i), "Set To", i + 1)], keep=False)
                    if any(i in w for w in self.P.wrecks):
                        self.add(HUMANS, [my("area", "At least", 1), my("out", "Exactly", 0), my(self.shot(i), "Exactly", 0)], [self.put(f"spare {i}", "Set To", cyc(3))])
                        self.add(HUMANS, [owns(ME, u)], [self.put(f"spare {i}", "Set To", cyc(3))])
                self.add(HUMANS, [bring(ME, u, f"target {i}")],
                         [f'Kill Unit("{ME}", "{u}")', f'Remove Unit At Location("{PROPS}", "{self.d["props"]["gate"]}", All, "gate {i}")', self.put(f"done {i}", "Set To", 1), self.tell("gate")])

    def mines(self):
        for i, a in enumerate(self.P.areas):
            if i in self.P.strip:
                f = self.P.strip[i]
                self.add(HUMANS, [my("area", "Exactly", i + 1), my("form", "At least", f + 1)],
                         [*[f'Remove Unit("{ME}", "{u}")' for u in self.types[f + 1:]], make(ME, self.types[f], 1, f"in {i}"), set_my("form", "Set To", f), self.word("stripped"), self.play("alarm")], keep=False)
            if "field" in a and not a["field"].get("draw"):       # 안 보이고 늘 같은 죽는 자리
                for r, safe in enumerate(a["field"]["safe"]):
                    for c in range(a["field"]["columns"]):
                        if c != safe - 1:
                            self.add(HUMANS, [my("area", "Exactly", i + 1), bring(ME, "Men", f"mine {i}.{r}.{c}")], [f'Kill Unit At Location("{ME}", "Men", All, "mine {i}.{r}.{c}")', self.word("mine"), self.play("alarm")])
            for r in range(a["field"]["rows"] if a.get("field", {}).get("draw") else 0):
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
        u, count = self.P.backup.type, self.P.squad
        self.add(FOE, [], [self.put("march", "Add", 1)])
        for i in self.P.loud:
            alert, back = lambda how, n: self.is_(f"alert {i}", how, n), bring(FOE, u, self.P.den(i))
            for n, crowd in self.crowds(count):
                self.add(FOE, [self.is_(f"ring {i}", "Exactly", 1), *crowd], [self.put(f"ring {i}", "Set To", 0), *([make(FOE, u, by(count, n), self.P.den(i)), order(FOE, u, f"zone {i}", "noise")] if by(count, n) else [])])
            self.add(FOE, [alert("At least", 2), self.is_("march", "At least", cyc(2))], [order(FOE, u, f"zone {i}", "noise")])
            self.add(FOE, [alert("Exactly", 1)], [order(FOE, u, f"zone {i}", self.P.den(i), "move"), self.tell("calm")])
            self.add(FOE, [alert("At least", 1)], [self.put(f"alert {i}", "Subtract", 1)])
            self.add(FOE, [alert("Exactly", 0), back], [f'Remove Unit At Location("{FOE}", "{u}", All, "{self.P.den(i)}")'])
        self.add(FOE, [self.is_("march", "At least", cyc(2))], [self.put("march", "Set To", 0)])
        if self.alarm.get("kill"):
            for p, (i, unit, nodes, count, *_r) in enumerate(self.P.patrols):
                if i in self.P.loud and unit is not self.P.boss.get(i):
                    table = count[:self.d["players"]]
                    for left in range(max(table)):     # 하나 죽을 때마다 한 번씩 운다. 처음부터 그만큼 서 있던 인원일 때만 센다
                        stood = [self.is_("stood", "At least", next(n for n, k in enumerate(table, 1) if k > left))] if varies(table) else []
                        self.add(FOE, [self.is_(f"made {i}", "Exactly", 1), bring(FOE, unit.type, f"zone {i}", "At most", left), *stood], [self.put(f"cry {i}", "Set To", 1)], keep=False)
        if self.alarm.get("limit"):
            self.add(FOE, [self.is_("rings", "At least", self.alarm["limit"]), self.is_("over", "Exactly", 0)], [self.put("over", "Set To", 3)], keep=False)

    def lift(self):
        """문과 옮겨 주는 자리. 조건이 맞는 사람이 서면 바로 열린다. 모자라면 왜 안 열리는지 알린다."""
        for i in range(len(self.P.areas)):
            for x, ready, lacks in self.doors(i):
                here = [my("area", "Exactly", i + 1), bring(ME, "Men", x["name"])]
                if x["door"]:                          # 한 번 열면 그 뒤로는 모두에게 열려 있다
                    shut = self.is_(f"open {x['name']}", "Exactly", 0)
                    self.add(HUMANS, [*here, *ready, shut], [f'Remove Unit At Location("{PROPS}", "{self.d["props"]["gate"]}", All, "leaf {x["name"]}")', self.put(f"open {x['name']}", "Set To", 1),
                                                             self.put(f"reach {x['to']}", "Set To", 1), self.tell("gate")])
                    for lack in lacks:
                        self.add(HUMANS, [*here, shut, lack, my("told", "Exactly", 0)], [self.word("locked"), set_my("told", "Set To", cyc(6))])
                    continue
                if x["to"] is not None:
                    j = x["to"]
                    go = [f'Move Unit("{ME}", "Men", All, "{x["name"]}", "in {j}")', set_my("area", "Set To", j + 1), self.put(f"reach {j}", "Set To", 1), set_my("told", "Set To", 0),
                          f'Center View("in {j}")', self.say(self.P.areas[j]["enter"]), self.play("lift"), *self.glimpse(j)]
                elif self.d["win"] == "모두":
                    go = [set_my("aboard", "Set To", cyc(2))]
                    self.add(HUMANS, [*here, *ready, my("aboard", "At least", 1), my("told", "Exactly", 0)], [self.word("team"), set_my("told", "Set To", cyc(6))])
                elif self.d["win"] == "닿은 사람":
                    self.add(HUMANS, [*here, *ready], [self.word("win"), self.play("win"), "Wait(3000)", "Victory()"], keep=False)
                    go = []
                else:
                    go = [self.put("won", "Set To", 1)]
                if go:
                    self.add(HUMANS, [*here, *ready, *([self.is_("open", "Exactly", 1)] if self.d["lift"][1] else [])], go)
                if self.d["lift"][1]:
                    self.add(HUMANS, [*here, *ready, self.is_("open", "Exactly", 0), my("told", "Exactly", 0)], [self.word("waiting"), set_my("told", "Set To", cyc(6))])
                for lack in lacks:
                    self.add(HUMANS, [*here, lack, my("told", "Exactly", 0)], [self.word("locked"), set_my("told", "Set To", cyc(6))])

    def cross(self):
        """열린 문으로 걸어 넘어가면 구역 번호가 바뀐다. 이쪽 상자를 다 벗어나고 저쪽에 들어섰을 때만 바뀌어 문턱에서 오락가락하지 않는다."""
        P = self.P
        for i, j, _name, _box in P.leaves:
            for a, b in ((i, j), (j, i)):
                for f in sorted({*P.bodies(i), *P.bodies(j)}):
                    u = self.types[f]
                    self.add(HUMANS, [my("area", "Exactly", a + 1), my("form", "Exactly", f), bring(ME, u, f"zone {b}"), bring(ME, u, f"zone {a}", "Exactly", 0)],
                             [set_my("area", "Set To", b + 1), set_my("told", "Set To", 0), set_my("nag", "Set To", 0)])
        for j in sorted({j for _i, j, *_r in P.leaves}):
            self.add(HUMANS, [my("area", "Exactly", j + 1)], [self.say(P.areas[j]["enter"]), *self.glimpse(j)], keep=False)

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
            if i in self.P.gives and any(x["form"] == self.P.gives[i] for x in self.P.exits(i)):          # 보스는 돌아다니므로 찍지 않는다
                ping(i, [self.is_(f"done {i}", "At least", 1), my("form", "At most", self.P.gives[i] - 1)], [f"spot {i}.{k}" for k in range(len(a["pickup"]["spots"]))])
            for x, ready, lacks in self.doors(i):
                ping(i, ready, [x["name"]])
        self.add(HUMANS, [my("area", "At least", 1), my("nag", "Exactly", 0)], [set_my("nag", "Set To", cyc(self.d["lead"][1]))])

    def death(self):
        gone = [my("area", "At least", 1), my("out", "Exactly", 0), my("wait", "Exactly", 0), "Elapsed Time(At least, 3)", *[owns(ME, t, "Exactly", 0) for t in self.types]]
        fell = [set_my("fell", "Set To", 1)] if self.alarm else []
        most = self.d["lives"] + sum(len(a.get("extra", [])) for a in self.P.areas)
        for n in range(1, most + 1) if form.revive(self.d) else []:
            self.add(HUMANS, [*gone, my("lives", "Exactly", n)], [set_my("lives", "Set To", n - 1), set_my("wait", "Set To", cyc(self.d.get("respawn", 4))), f'Set Score("{ME}", Set To, {n - 1}, Custom)', self.word("dead", n - 1), *fell])
        free = [f'Give Units to Player("{ME}", "{PROPS}", "{self.P.hostage.type}", All, "Anywhere")'] if self.P.hostage else []
        self.add(HUMANS, [*gone, my("lives", "Exactly", 0)], [set_my("out", "Set To", 1), *free, self.word("out"), *fell])
        if not self.d.get("stay"):                     # 원본처럼 유닛이 없어진 사람은 그 자리에서 진다. 남은 사람은 계속한다
            for n, h in enumerate(HUMANS, 1):          # 진 사람은 게임이 내보낸다. 나간 것과 가려서 적의 수를 안 줄인다. 그래야 죽었다고 쉬워지지 않는다
                self.add(h, [my("out", "Exactly", 1)], [self.put(f"fallen {n}", "Set To", 1)], keep=False)
            self.add(HUMANS, [my("out", "Exactly", 1), self.is_("won", "Exactly", 0)], [self.play("lose"), "Wait(3000)", "Defeat()"], keep=False)
        if not form.revive(self.d):
            return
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
        for n, key, on in ((1, "lose_out", self.d.get("stay")), (2, "lose_hostage", self.P.hostage), (3, "lose_alarm", self.alarm.get("limit")), (4, "lose_time", "escape" in self.d), (5, "lose_missile", self.P.wrecks)):
            if on:
                self.add(HUMANS, [self.is_("over", "Exactly", n), self.is_("won", "Exactly", 0)], [self.word(key), self.play("lose"), "Wait(5000)", "Defeat()"], keep=False)

    # -- 진행 (P7) --
    def clock(self):
        self.add(FOE, [], [*[f'Set Alliance Status("{h}", Enemy)' for h in HUMANS], f'Set Alliance Status("{PROPS}", Ally)'], keep=False)
        if self.P.bare:                                # 숨는 요원도 경비가 본다. 켜는 쪽이 시야를 받는다
            self.add(FOE, [], [f'Run AI Script("+Vi{i}")' for i in range(self.d["players"])], keep=False)
        for who, units in ((HUMANS, self.P.forms), (FOE, [*self.P.guards.values(), *self.P.boss.values(), *self.P.fake.values(), *(u for u in (self.P.backup, self.P.dog) if u)])):
            for u in dict.fromkeys(u.type for u in units if u.type in form.AMMO):          # 탄을 채워야 때린다
                me = ME if who is HUMANS else FOE
                self.add(who, [owns(me, u)], [f'Modify Unit Hanger Count("{me}", "{u}", {form.AMMO[u]}, 0, "Anywhere")'])
        for name, n in self.P.draws().items():        # 없는 번호가 나오면 다음 바퀴에 다시 뽑는다. 그래서 확률이 고르다
            self.add(FOE, [self.is_(name, "Exactly", 0)], self.dice())
            for r in range(n):
                self.add(FOE, [self.is_(name, "Exactly", 0), *self.rolled(r)], [self.put(name, "Set To", r + 1)])
        for i, a in enumerate(self.P.areas):
            for key, name, prop in (("pickup", "spot", "weapon"), ("loot", "loot", "loot")):
                for k in range(len(a.get(key, {}).get("spots", []))):
                    self.add(FOE, self.here(f"{name} {i}", k), [make(PROPS, self.d["props"][prop], 1, f"{name} {i}.{k}")], keep=False)
            if self.P.free(i):
                self.add(FOE, [], [self.put(f"done {i}", "Set To", 1)], keep=False)
        stay, away = map(cyc, self.d["lift"])
        if self.d["lift"][1]:
            self.add(FOE, [], [self.put("lift", "Add", 1), self.put("open", "Set To", 0)])
            self.add(FOE, [self.is_("lift", "At least", stay + away)], [self.put("lift", "Set To", 0)])
            self.add(FOE, [self.is_("lift", "At most", stay - 1)], [self.put("open", "Set To", 1)])
        else:
            self.add(FOE, [], [self.put("open", "Set To", 1)], keep=False)
        for shut in map(sorted, self.P.wrecks):       # 이 구역들의 미사일을 모두 쓰고도 하나도 못 열었으면 정말 막힌 것이다
            self.add(FOE, [*[c for i in shut for c in (self.is_(f"reach {i}", "Exactly", 1), self.is_(f"done {i}", "Exactly", 0), self.is_(f"spare {i}", "Exactly", 0))], self.is_("alive", "At least", 1), "Elapsed Time(At least, 9)", self.is_("over", "Exactly", 0)],
                     [self.put("over", "Set To", 5)], keep=False)
        for i in sorted({i for w in self.P.wrecks for i in w}):
            self.add(FOE, [self.is_(f"spare {i}", "At least", 1)], [self.put(f"spare {i}", "Subtract", 1)])
        if self.P.missile and "again" in self.d:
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
            self.add(FOE, [self.is_(f"here {n}", "Exactly", 1), *([] if self.d.get("stay") else [self.is_(f"fallen {n}", "Exactly", 0)])], [self.put("people", "Subtract", 1)])
            self.add(FOE, [self.is_(f"here {n}", "At least", 1)], [self.put(f"here {n}", "Subtract", 1)])
        self.shrink()
        for i, a in enumerate(P.areas):
            if a["kind"] == "hostage":
                lost = [self.is_(f"jail {i}", "Exactly", 1), self.is_(f"done {i}", "Exactly", 0), owns(TEAM, u, "Exactly", 0), owns(PROPS, u, "Exactly", 0)]
                self.add(FOE, [*lost, self.is_("gone", "Exactly", 1)], [make(PROPS, u, 1, "hug")])
                self.add(FOE, [*lost, self.is_("away", "Exactly", 0)], [self.put(f"done {i}", "Set To", 1), self.put("dead", "Add", 1), self.tell("lost")])
            if i in P.boss:
                self.add(FOE, [self.is_(f"made {i}", "Exactly", 1), self.is_(f"slain {i}", "Exactly", 0), owns(FOE, P.boss[i].type, "Exactly", 0)],
                         [self.put(f"slain {i}", "Set To", 1), self.put(f"done {i}", "Set To", 1), set_my("n_task", "Set To", i + 1, TEAM), *([f'Kill Unit("{FOE}", "{P.fake[i].type}")'] if i in P.fake else [])])
            if i in P.fake:
                f, punish = P.fake[i].type, a["boss"].get("punish", "없음")
                for s in range(4 if P.drawn(i) else 1):
                    for n, crowd in self.crowds(P.punish) if punish == "개" else [(1, [])]:
                        hit = [make(FOE, P.dog.type, by(P.punish, n), f"node {self.boss_patrol(i)}.{s % len(a['boss']['spots'])}"), order(FOE, P.dog.type, f"zone {i}", f"in {i}")] if punish == "개" else [self.put(f"cry {i}", "Set To", 1)] if punish == "경보" else []
                        self.add(FOE, [self.is_(f"slain {i}", "Exactly", 0), *([self.is_(f"seed {i}", "Exactly", s + 1)] if P.drawn(i) else []), f'Deaths("{FOE}", "{f}", At least, 1)', *crowd], [f'Set Deaths("{FOE}", "{f}", Subtract, 1)', *hit, self.tell("fake")])
        if P.hostage:
            room = sum(a["kind"] == "hostage" for a in P.areas) - self.d["need"]
            self.add(FOE, [self.is_("dead", "At least", room + 1), self.is_("over", "Exactly", 0)], [self.put("over", "Set To", 2)], keep=False)
            self.add(FOE, [owns(PROPS, u)], [f'Move Location("{PROPS}", "{u}", "Anywhere", "hug")'])

    def shrink(self):
        """사람이 나가면 서 있는 경비도 그만큼 줄인다. 저마다의 구역에 있는 것만 지운다. stood 는 지금 경비가 몇 명 몫인지다."""
        for n in range(self.d["players"], 1, -1):
            extra = [(i, u.type, by(count, n) - by(count, n - 1)) for i, u, _nodes, count, *_r in self.P.patrols]
            acts = [f'Remove Unit At Location("{FOE}", "{u}", {k}, "zone {i}")' for i, u, k in extra if k > 0]
            if any(varies(row[3][:self.d["players"]]) for row in self.P.patrols):
                self.add(FOE, [self.is_("stood", "Exactly", n), self.is_("people", "At most", n - 1)], [*acts, self.put("stood", "Set To", n - 1)])

    def boss_patrol(self, i):
        return next(p for p, row in enumerate(self.P.patrols) if row[0] == i and row[1] is self.P.boss.get(i))

    def enter(self):
        """적은 시작할 때 모두 세운다. 그래서 순찰의 박자가 들어간 때에 따라 달라지지 않는다."""
        P = self.P
        if any(varies(row[3][:self.d["players"]]) for row in P.patrols):
            for n in range(1, self.d["players"] + 1):
                self.add(FOE, [self.is_("people", "Exactly", n), self.is_("stood", "Exactly", 0)], [self.put("stood", "Set To", n)])
        for i, a in enumerate(P.areas):
            mine = [(p, row) for p, row in enumerate(P.patrols) if row[0] == i]
            for s in range(4 if P.drawn(i) else 1):
                for n, crowd in self.crowds(*[row[3] for _p, row in mine]):
                    acts = [self.put(f"made {i}", "Set To", 1)]
                    for p, row in mine:
                        _at, unit, nodes, count = row[:4]
                        if by(count, n):
                            acts.append(make(FOE, unit.type, by(count, n), f"node {p}.{(0 if row[5] else s + p if unit is not P.boss.get(i) else s) % len(nodes)}"))
                    if i in P.boss:
                        spots = a["boss"]["spots"]
                        if a["boss"]["style"] == "tank":
                            acts.append(make(FOE, P.boss[i].type, 1, f"tank {i}.{s % len(spots)}"))
                        if i in P.fake:
                            acts += [make(FOE, P.fake[i].type, 1, f"node {self.boss_patrol(i)}.{k}") for k in range(len(spots)) if k != s % len(spots)]
                    self.add(FOE, [self.is_(f"made {i}", "Exactly", 0), *([self.is_(f"seed {i}", "Exactly", s + 1)] if P.drawn(i) else []), *crowd], acts)
            for k in range(len(a.get("cells", []))):
                self.add(FOE, [self.is_(f"reach {i}", "Exactly", 1), self.is_(f"cell {i}", "Exactly", k + 1)],
                         [make(PROPS, P.hostage.type, 1, f"cell {i}.{k}"), self.put(f"jail {i}", "Set To", 1)], keep=False)
            if a.get("field", {}).get("draw"):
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
                live = [self.is_(f"reach {i}", "Exactly", 1), self.is_(f"slain {i}", "Exactly", 0)]
                self.add(FOE, [*live, self.is_(f"rage {i}", "At most", cyc(r["after"]) - 1)], [self.put(f"rage {i}", "Add", 1)])
                for n, crowd in self.crowds(P.call[i]) if r["call"] else []:
                    self.add(FOE, [*live, self.is_(f"rage {i}", "At least", cyc(r["after"])), self.is_(f"called {i}", "Exactly", 0), *crowd],
                             [self.put(f"called {i}", "Set To", 1), make(FOE, P.dog.type, by(P.call[i], n), P.den(i)), order(FOE, P.dog.type, f"zone {i}", f"in {i}")])
        for i in [i for i in homes if "at" in P.areas[i]["dogs"]]:          # 정해진 자리를 밟으면 정해진 곳에서 나온다
            a, u = P.areas[i]["dogs"], P.dog.type
            for n, crowd in self.crowds(P.pack[i]):
                if by(P.pack[i], n):
                    self.add(HUMANS, [my("area", "Exactly", i + 1), self.is_(f"loose {i}", "Exactly", 0), bring(ME, "Men", f"bark {i}"), *crowd],
                             [self.put(f"loose {i}", "Set To", 1), *[make(FOE, u, by(P.pack[i], n), f"dog {i}.{k}") for k in range(len(a["from"]))], order(FOE, u, f"zone {i}", f"bark {i}"), self.play("alarm")])
        homes = [i for i in homes if "at" not in P.areas[i]["dogs"]]
        if not homes:
            return
        u = P.dog.type
        for i in homes:
            a = P.areas[i]["dogs"]
            for k in range(len(a["from"])):
                for n, crowd in self.crowds(P.pack[i]):
                    if by(P.pack[i], n):
                        self.add(FOE, [self.is_(f"met {i}", "Exactly", 1), self.is_(f"loose {i}", "Exactly", 0), self.is_(f"dog {i}", "Exactly", k + 1), *crowd],
                                 [self.put(f"loose {i}", "Set To", 1), make(FOE, u, by(P.pack[i], n), f"dog {i}.{k}")])
        self.add(FOE, [], [self.put("sniff", "Add", 1)])
        for i in homes:
            self.add(FOE, [self.is_("sniff", "At least", cyc(1)), self.is_(f"loose {i}", "Exactly", 1), self.is_(f"done {i}", "Exactly", 0)], [order(FOE, u, f"zone {i}", "hug")])
        self.add(FOE, [self.is_("sniff", "At least", cyc(1))], [self.put("sniff", "Set To", 0)])

    def patrol(self):
        """자리에 서 있을 때만 다음 자리로 보낸다. 차례대로 도는 순찰은 쫓다가도 제 길로 돌아가므로 따로 부르지 않는다. 부르면 박자가 깨진다."""
        for p, (i, unit, nodes, _count, pace, line) in enumerate(self.P.patrols):
            n, u, live = len(nodes), unit.type, self.is_(f"made {i}", "Exactly", 1)
            if n > 1:
                r = self.P.areas[i].get("boss", {}).get("rage") if unit is self.P.boss.get(i) else None
                how = "patrol" if line and n == 2 and pace <= 1.3 and not r else "attack"          # 두 자리를 쉬지 않고 오가는 것은 원본과 같은 명령이다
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
                                     [order(FOE, u, f"node {p}.{k}", f"node {p}.{to}", how)])          # 여럿이 떨어져 서도 저마다 제때 떠난다. 그래야 수가 늘어도 박자가 같다
            lures = range(len(self.P.areas[i].get("lures", []))) if unit is not self.P.boss.get(i) else []
            if line and n > 1:
                for k in lures:                        # 미끼. 보러 갔다가 얼마 뒤에 제 길로 돌아온다
                    self.add(FOE, [live, self.is_(f"lure {i}.{k}", "Exactly", cyc(30))], [order(FOE, u, f"zone {i}", f"lure {i}.{k}")])
                    self.add(FOE, [live, self.is_(f"lure {i}.{k}", "Exactly", cyc(15))], [order(FOE, u, f"zone {i}", f"node {p}.0")])
                continue
            off = [bring(FOE, u, f"node {p}.{k}", "Exactly", 0) for k in range(n)]
            self.add(FOE, [live], [self.put(f"stray {p}", "Add", 1), self.put("go", "Set To", 0)])
            self.add(FOE, [live, self.is_(f"stray {p}", "At least", cyc(max(14, pace * 4)))], [self.put(f"stray {p}", "Set To", 0), self.put("go", "Set To", 3), *self.dice()])
            for roll in range(4 if n > 1 else 1):
                self.add(FOE, [live, self.is_("go", "Exactly", 3), *off, *(self.rolled(roll) if n > 1 else [])], [order(FOE, u, f"zone {i}", f"node {p}.{roll % n}")])
            if lures:
                for k in lures:                        # 소리 난 곳을 보러 갔다가 한참 뒤에 돌아온다
                    self.add(FOE, [live, self.is_(f"lure {i}.{k}", "Exactly", cyc(30))], [order(FOE, u, f"zone {i}", f"lure {i}.{k}"), self.put(f"stray {p}", "Set To", 0)])
        for i, a in enumerate(self.P.areas):
            for k in range(len(a.get("lures", []))):
                self.add(FOE, [self.is_(f"lure {i}.{k}", "At least", 1)], [self.put(f"lure {i}.{k}", "Subtract", 1)])

    def guide(self):
        """정비병은 안전한 칸만 밟고 지뢰밭을 오간다. 보고 외우거나 바로 뒤를 따라간다."""
        for i, a in enumerate(self.P.areas):
            if not a.get("field", {}).get("draw"):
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
