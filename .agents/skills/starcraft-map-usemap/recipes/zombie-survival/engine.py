"""설계의 규칙·자리·글을 트리거 글로 바꾼다.

여기에는 "무엇이 일어나는가" 만 있다. 좌표·수치·문장은 모두 설계에서 온다.
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402

# 설계의 "초" 는 모두 화면 시계(Countdown Timer)의 초다. 시계가 늘 보이므로 글도 이 숫자로 적어야 맞는다.
CLOCK = 0.672               # 시계 1초가 실제로 걸리는 초 (Fastest). 시계는 실제보다 빨리 준다
CYCLES = 8                  # 시계 1초(16프레임)에 도는 트리거 횟수. 하이퍼 트리거는 2프레임마다 한 바퀴다
FRAMES = 16                 # 시계 1초의 프레임 수. 건설·업그레이드 시간에 쓴다
ALLY, FOE, NEUTRAL = "Player 7", "Player 8", "Player 12"
BEACON = "Terran Beacon"
GHOST = "Protoss Arbiter"   # 맵에 없는 유닛. 로케이션을 다른 로케이션 가운데로 옮길 때 쓴다.
ME = "Current Player"
SEP = "\n\n//" + "-" * 65 + "//\n\n"
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "회색": 5, "빨강": 6, "초록": 7}     # 게임 안에서 보이는 색
ITEMS = ("cash", "ammo", "food", "heal", "cure")
DAY, NIGHT = 1, 2
WON, LOST = 1, 2

# 사람마다 쓰는 변수와 P8 이 쓰는 변수. 이름마다 맵에 안 나오는 유닛의 죽음 수 칸을 하나 준다.
VARS = ["here", "absent", "cash", "ammo", "food", "meal", "bite", "sick", "alive", "saved", "empty", "hungry", "thin",
        "nag", "served", "stipend", "pay", "revived",
        "mode", "night", "tick", "wait", "who", "gate", "go", "first", "news", "people", "chase", "turn",
        "ship", "gone", "over"]


# ------------------------------------------------------------------ 글

def plain(text, **values):
    """자리표시를 채우고 색을 뗀 글 (맵 이름·유닛 이름처럼 색이 없는 자리용)."""
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    return re.sub(r"\{(%s)\}" % "|".join(COLORS), "", text)


def rich(text, **values):
    """트리거 글 문법으로 바꾼다. 색은 \\xNN, 줄바꿈은 \\n 이다."""
    for k, v in values.items():
        text = text.replace("{%s}" % k, str(v))
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("|", "\\n")
    text = re.sub(r"\{(%s)\}" % "|".join(COLORS), lambda m: "\\x%02X" % COLORS[m.group(1)], text)
    left = re.search(r"\{[^}]*\}", text)
    if left:
        raise SystemExit(f"글에 채우지 못한 자리가 있습니다: {left.group()} — {text}")
    return "\\x02" + text


def trig(who, conds, acts, keep=True, note=None):
    who = [who] if isinstance(who, str) else who
    acts = list(acts)
    if keep:
        acts.append("Preserve Trigger()")
    if note:                    # 맵에 남는 글이라 영문으로만 적는다
        acts.append(f'Comment("{note}")')
    if len(conds) > 16 or len(acts) > 64:
        raise SystemExit(f"트리거가 너무 깁니다: {note} ({len(conds)}/{len(acts)})")
    names = ",".join(f'"{w}"' for w in who)
    return (f"Trigger({names}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def cycles(seconds):
    return max(1, round(seconds * CYCLES))


def total(d):
    """판의 길이. 시계의 초로."""
    return d["clock"]["timer"] * 60


def sw(name, on):
    return f'Switch("{name}", {"set" if on else "not set"})'


def wav(path, ms):
    return 'Play WAV("%s", %d)' % (path.replace("\\", "\\\\"), ms)


def used_units(d):
    """맵에 한 번이라도 나올 수 있는 유닛. 이들의 죽음 수는 변수로 못 쓴다."""
    return ({*d["units"].values(), BEACON, GHOST, "Map Revealer", "Start Location"}
            | {sign(d, i) for i in d["shop"]["items"]} | {b["unit"] for b in d["boxes"]} | {p["unit"] for p in d["props"]}
            | {x["unit"] for x in d.get("extra_units", [])})


def sign(d, item):
    """비콘 곁에 세울 견본 유닛. 적어 두지 않으면 파는 것 그대로다."""
    role = next(iter(item["give"]))
    return item.get("sign") or d["units"]["cash" if role in ("cash", "stipend") else role]


def portion(d, amount, absent):
    """빈자리가 absent 개일 때 하나 주워서 얻는 양. 20 이 넘으면 5 단위로 맞춘다."""
    v = amount * (1 - d["absent_loot"] * absent)
    return max(1, round(v / 5) * 5 if v >= 20 else round(v))


def leavers(d, count, absent):
    """빈자리가 absent 개일 때 처음부터 없는 동료의 수."""
    return {r: min(count[r], round(count[r] * d["absent_loot"] * absent)) for r in d["recruits"]}


def allot(d, stats):
    """변수마다 죽음 수 칸을 준다. 맵에 안 나오는 저그·프로토스 건물을 쓰고, 모자라면 공중 유닛을 쓴다."""
    names = VARS + [f"bought {i['key']}" for i in d["shop"]["items"] if i.get("limit")]
    names += [f"den {i}" for i in range(len(d["dens"]))]
    busy = used_units(d)
    pool = [v["name"] for v in stats.values() if v["name"].startswith(("Zerg ", "Protoss "))
            and not v["name"].endswith(("Beacon", "Marker", "Egg", "Cocoon")) and v["name"] not in busy]
    kind = {v["name"]: v for v in stats.values()}
    pool = [n for n in pool if kind[n]["staredit_group"] & 0x10] + [n for n in pool if kind[n].get("flyer") and not kind[n]["staredit_group"] & 0x10]
    if len(pool) < len(names):
        raise SystemExit(f"변수로 쓸 유닛이 모자랍니다: {len(names)}개가 필요한데 {len(pool)}개뿐입니다. 건물 종류를 줄이세요.")
    return dict(zip(names, pool)), pool[len(names):]


class Script:
    def __init__(self, d, stats, extra=""):
        self.d, self.extra = d, extra
        self.u, self.m = d["units"], d["messages"]
        self.humans = [f"Player {i}" for i in range(1, d["players"] + 1)]
        self.var, self.free = allot(d, stats)
        self.out = []

    # -- 도우미 ------------------------------------------------------
    def is_(self, who, var, how, n):
        return f'Deaths("{who}", "{self.var[var]}", {how}, {n})'

    def put(self, who, var, how, n):
        return f'Set Deaths("{who}", "{self.var[var]}", {how}, {n})'

    def say(self, key, **values):
        return f'Display Text Message(Always Display, "{rich(self.m[key], **values)}")'

    def play(self, key):
        return wav(*self.d["sounds"][key])

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def hero(self, how, n, who=ME):
        return f'Command("{who}", "{self.u["hero"]}", {how}, {n})'

    def at(self, loc, how="At least", n=1, who=ME, unit="hero"):
        return f'Bring("{who}", "{self.u[unit]}", "{loc}", {how}, {n})'

    def heal(self, who=ME):
        return f'Modify Unit Hit Points("{who}", "Men", 100, 0, "Anywhere")'

    def back(self):
        return f'Move Unit("{ME}", "{self.u["shopper"]}", All, "Anywhere", "lobby")'

    def goals(self):
        return rich(self.d["objectives"] + "|" + self.m["prices"])

    # -- 전체 --------------------------------------------------------
    def build(self):
        self.setup()
        self.follow()
        self.pick()
        self.recruit()
        self.ammo()
        self.hunger()
        self.infection()
        self.fallen()
        self.shop()
        self.dens()
        self.news()
        self.boarding()
        self.clock()
        self.hordes()
        self.boxes()
        self.ending()
        if self.extra:
            self.out.append(self.extra)
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    def setup(self):
        s, H = self.d["start"], self.humans
        self.add(H, [], [
            f'Set Alliance Status("{ALLY}", Ally)', f'Set Alliance Status("{FOE}", Enemy)',
            *[f'Set Alliance Status("{h}", Ally)' for h in H], self.put(ME, "here", "Set To", 1),
            f'Set Resources("{ME}", Set To, {s["money"]}, ore)', f'Set Resources("{ME}", Set To, {s["ammo"]}, gas)',
            f'Set Score("{ME}", Set To, {s["food"]}, Custom)', f'Set Score("{ME}", Set To, 0, Kills)',
            f'Set Mission Objectives("{self.goals()}")',
            f'Leader Board Points("{plain(self.d["leaderboard"])}", Custom)',
            "Leaderboard Computer Players(disabled)", self.say("start")], keep=False, note="setup")
        for i, h in enumerate(H, 1):
            self.add(h, [], [f'Create Unit("{ME}", "{self.u["hero"]}", 1, "home {i}")',
                             f'Create Unit("{ME}", "{self.u["shopper"]}", 1, "lobby")',
                             f'Give Units to Player("{ALLY}", "{ME}", "{self.u["upgrader"]}", All, "desk {i}")',
                             f'Center View("home {i}")', 'Minimap Ping("rescue")'], keep=False, note=f"start {i}")
        for who, foe in ((ALLY, "Ally"), (FOE, "Enemy")):
            self.add(who, [], [f'Set Alliance Status("{h}", {foe})' for h in H]
                     + [f'Set Alliance Status("{FOE if who == ALLY else ALLY}", Enemy)'], keep=False)

        # 빈자리를 센다. 놓인 물건은 지우지 않는다. 눈앞에서 사라지면 고장으로 보인다. 대신 하나 주울 때의 양이 준다.
        for h in H:
            self.add(FOE, [self.is_(h, "here", "Exactly", 0)], [self.put(FOE, "absent", "Add", 1)], keep=False, note="empty slot")
        # 동료는 반으로 쪼갤 수 없어 수를 줄인다. 화면이 열리는 첫 바퀴에 하므로 사라지는 것이 보이지 않는다.
        for k in range(1, len(H)):
            less = [f'Remove Unit At Location("{NEUTRAL}", "{self.u[r]}", {n}, "Anywhere")'
                    for r, n in leavers(self.d, self.d["_count"], k).items() if n]
            if less:
                self.add(FOE, [self.is_(FOE, "absent", "Exactly", k)], less, keep=False, note=f"fewer helpers {k}")

    def follow(self):
        """로케이션 둘이 조종 유닛을 따라다닌다: body(2x2, 줍기)와 near(좀비가 알아채는 넓이)."""
        for i, h in enumerate(self.humans, 1):
            self.add(h, [self.hero("At least", 1)],
                     [f'Move Location("{h}", "{self.u["hero"]}", "Anywhere", "body {i}")',
                      f'Move Location("{h}", "{self.u["hero"]}", "Anywhere", "near {i}")',
                      self.put(ME, "alive", "Set To", 1), self.put(FOE, "people", "Add", 1)])
        self.add(self.humans, [self.is_(ME, "nag", "At least", 1)], [self.put(ME, "nag", "Subtract", 1)])
        self.add(self.humans, [], [self.put(ME, "served", "Set To", 0)])

    # -- 줍기 --------------------------------------------------------
    def pick(self):
        for i, h in enumerate(self.humans, 1):
            for kind in ITEMS:
                unit = self.u[kind]
                on = [self.hero("At least", 1), f'Bring("{NEUTRAL}", "{unit}", "body {i}", At least, 1)']
                gone = f'Remove Unit At Location("{NEUTRAL}", "{unit}", 1, "body {i}")'
                if kind == "heal":
                    self.add(h, on, [gone, self.heal(), self.play("medic"), self.say("got_heal")], note="heal")
                elif kind == "cure":
                    self.add(h, [*on, self.is_(ME, "sick", "At least", 1)],
                             [gone, self.put(ME, "sick", "Set To", 0), self.play("medic"), self.say("got_cure")], note="cure")
                    self.add(h, [*on, self.is_(ME, "sick", "Exactly", 0), self.is_(ME, "nag", "Exactly", 0),
                                 self.is_(ME, "bite", "Exactly", 0)],
                             [self.put(ME, "nag", "Set To", cycles(8)), self.say("cure_later")])
                else:
                    self.add(h, on, [gone, self.put(ME, kind, "Add", 1), self.play("pick")], note=kind)
        # 양은 스위치 둘로 네 가지 가운데 하나를 뽑는다.
        for kind in ("cash", "ammo", "food"):
            for absent in range(len(self.humans)):
                for n, amount in enumerate(self.d["pickups"][kind]):
                    amount = portion(self.d, amount, absent)
                    self.add(self.humans, [self.is_(ME, kind, "At least", 1), self.is_(FOE, "absent", "Exactly", absent),
                                           sw("luck 1", n & 1), sw("luck 2", n & 2)],
                             [self.put(ME, kind, "Subtract", 1), *self.gift({kind: amount}),
                              self.say(f"got_{kind}", 수=amount)], note=f"{kind} {n + 1}")
        self.add(FOE, [], ['Set Switch("luck 1", randomize)', 'Set Switch("luck 2", randomize)'])

    def gift(self, gift, body=None):
        acts = []
        for what, n in gift.items():
            if what == "cash":
                acts.append(f'Set Resources("{ME}", Add, {n}, ore)')
            elif what == "ammo":
                acts.append(f'Set Resources("{ME}", Add, {n}, gas)')
            elif what == "food":
                acts.append(f'Set Score("{ME}", Add, {n}, Custom)')
            elif what == "heal":
                acts.append(self.heal())
            elif what == "cure":
                acts.append(self.put(ME, "sick", "Set To", 0))
            elif what == "stipend":
                acts.append(self.put(ME, "stipend", "Add", n))
            else:
                acts.append(f'Create Unit("{ME}", "{self.u[what]}", {n}, "{body}")')
        return acts

    def recruit(self):
        """곁에 가면 합류한다."""
        for i, h in enumerate(self.humans, 1):
            for role in self.d["recruits"]:
                self.add(h, [self.hero("At least", 1), self.at(f"body {i}", who=NEUTRAL, unit=role)],
                         [f'Give Units to Player("{NEUTRAL}", "{ME}", "{self.u[role]}", 1, "body {i}")',
                          self.play("join"), self.say("joined", 이름=plain(self.d["names"][role]))], note=f"join {role}")

    # -- 탄약과 식량 -------------------------------------------------
    def ammo(self):
        H = self.humans
        self.add(H, [f'Score("{ME}", Kills, At least, 1)'],
                 [f'Set Score("{ME}", Set To, 0, Kills)', f'Set Resources("{ME}", Subtract, 1, gas)'], note="shot")
        self.add(H, [f'Accumulate("{ME}", Exactly, 0, gas)', self.is_(ME, "empty", "Exactly", 0)],
                 [f'Set Alliance Status("{FOE}", Ally)', self.put(ME, "empty", "Set To", 1),
                  self.say("no_ammo"), self.play("warn")], note="ammo zero")
        self.add(H, [f'Accumulate("{ME}", At least, 1, gas)', self.is_(ME, "empty", "At least", 1)],
                 [f'Set Alliance Status("{FOE}", Enemy)', self.put(ME, "empty", "Set To", 0), self.say("ammo_back")])
        few = self.d["start"]["ammo_warn"]
        self.add(H, [f'Accumulate("{ME}", At most, {few}, gas)', f'Accumulate("{ME}", At least, 1, gas)',
                     self.is_(ME, "thin", "Exactly", 0)],
                 [self.put(ME, "thin", "Set To", 1), self.say("low_ammo", 수=few), self.play("warn")])
        self.add(H, [f'Accumulate("{ME}", At least, {few * 2}, gas)'], [self.put(ME, "thin", "Set To", 0)])

    def hunger(self):
        H, few = self.humans, self.d["start"]["food_warn"]
        self.add(H, [self.hero("At least", 1)], [self.put(ME, "meal", "Add", 1)])
        self.add(H, [self.is_(ME, "meal", "At least", cycles(self.d["hunger"]))],
                 [self.put(ME, "meal", "Set To", 0), f'Set Score("{ME}", Subtract, 1, Custom)'], note="eat")
        self.add(H, [f'Score("{ME}", Custom, At most, {few})', self.is_(ME, "hungry", "Exactly", 0),
                     self.hero("At least", 1)],
                 [self.put(ME, "hungry", "Set To", 1), self.say("low_food", 수=few), self.play("warn")])
        self.add(H, [f'Score("{ME}", Custom, At least, {few * 2})'], [self.put(ME, "hungry", "Set To", 0)])
        self.add(H, ["Elapsed Time(At least, 10)", f'Score("{ME}", Custom, At most, 0)', self.hero("At least", 1)],
                 [self.say("starved"), f'Kill Unit("{ME}", "{self.u["hero"]}")'], note="starve")

    # -- 감염 --------------------------------------------------------
    def infection(self):
        rule = self.d["infection"]
        biters = [self.u[k] for k in self.d["biters"]]
        limit, total = cycles(rule["contact"]), cycles(rule["time"])
        for i, h in enumerate(self.humans, 1):
            near = lambda unit, how, n: f'Bring("{FOE}", "{unit}", "body {i}", {how}, {n})'
            for b in biters:
                self.add(h, [self.hero("At least", 1), self.is_(ME, "sick", "Exactly", 0), near(b, "At least", 1)],
                         [self.put(ME, "bite", "Add", 1)])
            self.add(h, [self.is_(ME, "bite", "At least", 1), *[near(b, "Exactly", 0) for b in biters]],
                     [self.put(ME, "bite", "Subtract", 1)])
            self.add(h, [self.is_(ME, "sick", "Exactly", 1), self.hero("At least", 1)],
                     [self.put(ME, "sick", "Set To", 0), self.say("turned"), f'Kill Unit("{ME}", "{self.u["hero"]}")',
                      f'Create Unit("{FOE}", "{self.u[self.d["final_form"]]}", 1, "body {i}")'], note="turned")
        self.add(self.humans, [self.is_(ME, "bite", "At least", limit), self.hero("At least", 1)],
                 [self.put(ME, "bite", "Set To", 0), self.put(ME, "sick", "Set To", total),
                  self.say("infected", 초=rule["time"]), self.play("sick")], note="infected")
        self.add(self.humans, [self.is_(ME, "sick", "At least", 2)], [self.put(ME, "sick", "Subtract", 1)])
        self.add(self.humans, [self.is_(ME, "sick", "Exactly", cycles(rule["warn"]))],
                 [self.say("sick_warn", 초=rule["warn"]), self.play("sick")])

    # -- 죽음과 부활 -------------------------------------------------
    def fallen(self):
        r, H = self.d["revive"], self.humans
        gone = self.hero("Exactly", 0)
        self.add(H, [self.is_(ME, "alive", "Exactly", 1), gone, self.is_(ME, "saved", "Exactly", 0)],
                 [self.put(ME, "alive", "Set To", 0), self.put(ME, "sick", "Set To", 0), self.put(ME, "bite", "Set To", 0),
                  self.say("dead"), self.play("dead"), 'Center View("lobby")'], note="dead")
        on = [self.at("clinic", unit="shopper")]
        for i, h in enumerate(H, 1):
            back = [f'Create Unit("{ME}", "{self.u["hero"]}", 1, "home {i}")', f'Center View("home {i}")',
                    f'Set Score("{ME}", Add, {r["food"]}, Custom)', self.back(), self.put(ME, "served", "Set To", 1),
                    self.play("join"), self.say("revived", 수=r["food"])]
            ok = [*on, gone, self.is_(ME, "saved", "Exactly", 0), self.is_(ME, "served", "Exactly", 0)]
            self.add(h, [*ok, self.is_(ME, "revived", "Exactly", 0)], [self.put(ME, "revived", "Set To", 1), *back],
                     keep=False, note="free return")
            self.add(h, [*ok, self.is_(ME, "revived", "Exactly", 1), f'Accumulate("{ME}", At least, {r["cost"]}, ore)'],
                     [f'Set Resources("{ME}", Subtract, {r["cost"]}, ore)', *back], note="paid return")
        self.refuse(on, [gone], "poor", r["cost"])
        self.refuse(on, [], "no_need")

    def refuse(self, on, why, key, cost=None):
        """살 수 없으면 까닭을 알리고 대기실로 돌려보낸다."""
        self.add(self.humans, [*on, *why, self.is_(ME, "served", "Exactly", 0)],
                 [self.back(), self.put(ME, "served", "Set To", 1), self.play("deny"),
                  self.say(key, **({"값": cost} if cost is not None else {}))])

    # -- 상점 --------------------------------------------------------
    def shop(self):
        H, st = self.humans, self.d["stipend"]
        for k, item in enumerate(self.d["shop"]["items"]):
            on = [self.at(f"shop {k}", unit="shopper")]
            give, cost = item["give"], item["cost"]
            self.refuse(on, [self.hero("Exactly", 0)], "dead_shop")
            if "cure" in give:
                self.refuse(on, [self.is_(ME, "sick", "Exactly", 0)], "no_need")
            if "stipend" in give:
                self.refuse(on, [self.is_(ME, "stipend", "At least", st["max"])], "sold_out")
            limit = f"bought {item['key']}"
            if item.get("limit"):
                self.refuse(on, [self.is_(ME, limit, "At least", item["limit"])], "sold_out")
            acts = [f'Set Resources("{ME}", Subtract, {cost}, ore)', self.back(), self.put(ME, "served", "Set To", 1),
                    self.play("buy"), f'Display Text Message(Always Display, "{rich(item["bought"])}")']
            if item.get("limit"):
                acts.append(self.put(ME, limit, "Add", 1))
            ok = [*on, self.is_(ME, "served", "Exactly", 0), f'Accumulate("{ME}", At least, {cost}, ore)']
            if set(give) & set(self.u) - set(ITEMS):          # 유닛은 산 사람 곁에 나온다
                for i, h in enumerate(H, 1):
                    self.add(h, ok, [*acts, *self.gift(give, f"body {i}")], note=f"sale {item['key']}")
            else:
                self.add(H, ok, [*acts, *self.gift(give)], note=f"sale {item['key']}")
            self.refuse(on, [], "poor", cost)
        self.add(H, ["Elapsed Time(At least, 25)"], [self.say("prices")], keep=False, note="price list")
        # 지원금: 단계 x 금액을 때마다 받는다.
        self.add(H, [], [self.put(ME, "pay", "Add", 1)])
        due = self.is_(ME, "pay", "At least", cycles(st["every"]))
        for n in range(1, st["max"] + 1):
            self.add(H, [due, self.is_(ME, "stipend", "Exactly", n)],
                     [self.put(ME, "pay", "Set To", 0), f'Set Resources("{ME}", Add, {n * st["amount"]}, ore)',
                      self.say("stipend", 수=n * st["amount"]), self.play("pick")], note=f"stipend {n}")
        self.add(H, [due], [self.put(ME, "pay", "Set To", 0)])

    # -- 소굴 --------------------------------------------------------
    def dens(self):
        """입구 비콘을 밟으면 안으로 간다. 안에 있는 동안 적이 조금씩 나온다."""
        for k, den in enumerate(self.d["dens"]):
            for frm, to, key in ((f"den {k} door", f"den {k} inside", "den_in"), (f"den {k} exit", f"den {k} outside", "den_out")):
                self.add(self.humans, [self.at(frm)],
                         [f'Move Unit("{ME}", "Men", All, "{frm}", "{to}")',
                          f'Move Unit("{ME}", "Men", All, "{frm} area", "{to}")',
                          f'Center View("{to}")', self.say(key, 이름=plain(den["name"]))], note=key)
            pack, tick = den["pack"], f"den {k}"
            self.add(self.humans, [self.at(f"den {k}")], [self.put(FOE, tick, "Add", 1)])
            self.add(FOE, [self.is_(FOE, tick, "At least", cycles(pack["every"])),
                           f'Bring("{FOE}", "Men", "den {k}", At most, {pack["cap"]})'],
                     [self.put(FOE, tick, "Set To", 0),
                      *[f'Create Unit("{FOE}", "{self.u[r]}", {n}, "den {k} nest")' for r, n in pack["foes"].items()]],
                     note=f"den {k} pack")

    # -- 알림 --------------------------------------------------------
    def news(self):
        fresh, H = self.is_(FOE, "news", "Exactly", 1), self.humans
        for n in range(1, len(self.d["nights"]) + 1):
            self.add(H, [fresh, self.is_(FOE, "mode", "Exactly", NIGHT), self.is_(FOE, "night", "Exactly", n)],
                     [self.say("night", 밤=n), self.play("night"),
                      *([f'Display Text Message(Always Display, "{rich(self.d["nights"][n - 1]["warn"])}")']
                        if self.d["nights"][n - 1].get("warn") else [])], keep=False, note=f"night {n}")
        self.add(H, [fresh, self.is_(FOE, "mode", "Exactly", DAY)], [self.say("day"), self.play("day")], note="day")
        soon = self.d["clock"]["soon"]
        self.add(H, ["Elapsed Time(At least, 10)", f"Countdown Timer(At most, {round(soon * 60)})"],
                 [self.say("rescue_soon", 분=soon), self.play("rescue"), 'Minimap Ping("rescue")'],
                 keep=False, note="rescue soon")
        self.add(H, [self.is_(FOE, "ship", "Exactly", 1)],
                 [self.say("rescue"), self.play("rescue"), 'Minimap Ping("rescue")'], keep=False, note="rescue")
        self.add(H, [self.is_(FOE, "gone", "Exactly", 2), self.is_(FOE, "over", "Exactly", 0)],
                 [self.say("all_dead", 초=self.d["revive"]["grace"]), self.play("warn")], note="all dead")

    def boarding(self):
        self.add(self.humans, [self.is_(FOE, "ship", "At least", 1), self.at("rescue")],
                 [f'Remove Unit("{ME}", "{self.u["hero"]}")', self.put(ME, "saved", "Set To", 1),
                  self.put(FOE, "saved", "Add", 1), self.say("boarded"), self.play("rescue")], keep=False, note="boarded")
        for code, key, end in ((WON, "win", "Victory()"), (LOST, "lose", "Defeat()")):
            self.add(self.humans, [self.is_(FOE, "over", "Exactly", code)], [self.say(key), "Wait(5000)", end], keep=False, note=key)

    # -- 낮과 밤 (P8) ------------------------------------------------
    def clock(self):
        c = self.d["clock"]
        going = "Countdown Timer(At least, 1)"
        self.add(FOE, [], [self.put(FOE, "news", "Set To", 0), self.put(FOE, "tick", "Add", 1)])
        self.add(FOE, [], [f'Set Countdown Timer(Set To, {round(total(self.d))})', self.put(FOE, "mode", "Set To", DAY),
                           self.put(FOE, "news", "Set To", 1), self.put(FOE, "tick", "Set To", 0)], keep=False, note="first day")
        dusk = [self.is_(FOE, "mode", "Exactly", DAY), self.is_(FOE, "tick", "At least", cycles(c["day"])), going]
        dawn = [self.is_(FOE, "mode", "Exactly", NIGHT), self.is_(FOE, "tick", "At least", cycles(c["night"])), going]
        self.add(FOE, dawn, [self.put(FOE, "mode", "Set To", DAY), self.put(FOE, "tick", "Set To", 0), self.put(FOE, "news", "Set To", 1),
                             self.put(FOE, "who", "Set To", 0),
                             f'Kill Unit At Location("{FOE}", "Men", All, "outside")'], note="dawn")
        self.add(FOE, dusk, [self.put(FOE, "mode", "Set To", NIGHT), self.put(FOE, "tick", "Set To", 0), self.put(FOE, "news", "Set To", 1),
                             self.put(FOE, "night", "Add", 1), self.put(FOE, "first", "Set To", 1),
                             self.put(FOE, "wait", "Set To", 9999)], note="dusk")
        self.add(FOE, ["Elapsed Time(At least, 10)", "Countdown Timer(At most, 0)"],
                 [self.put(FOE, "ship", "Set To", 1), f'Create Unit("{ALLY}", "{self.u["rescue"]}", 1, "rescue")'], keep=False, note="ship")

    def hordes(self):
        """밤마다 가장자리에서 떼가 나와 사람을 찾아간다.

        한 바퀴에 한 사람씩 맡는다. gate 자리에 spawn 을, 그 사람 자리에 prey 를 옮기고
        거리의 적이 상한 아래면 만든다. 상한은 살아 있는 사람 수만큼 곱한다.
        """
        d, P = self.d, self.d["players"]
        G, N = len(d["gates"]), len(d["nights"])
        night = self.is_(FOE, "mode", "Exactly", NIGHT)
        self.add(FOE, [night], [self.put(FOE, "wait", "Add", 1)])
        for n, spec in enumerate(d["nights"], 1):
            which = self.is_(FOE, "night", "Exactly" if n < N else "At least", n)
            self.add(FOE, [night, which, self.is_(FOE, "wait", "At least", cycles(spec["every"]))],
                     [self.put(FOE, "wait", "Set To", 0), self.put(FOE, "who", "Set To", P + 1)], note=f"round {n}")
        busy = [night, self.is_(FOE, "who", "At least", 1)]
        for g in range(G):
            self.add(FOE, [*busy, self.is_(FOE, "gate", "Exactly", g)], [f'Move Location("{FOE}", "{GHOST}", "gate {g}", "spawn")'])
        for i, h in enumerate(self.humans, 1):
            self.add(FOE, [*busy, self.is_(FOE, "who", "Exactly", i), self.hero("At least", 1, h), self.at("outside", who=h)],
                     [f'Move Location("{h}", "{self.u["hero"]}", "Anywhere", "prey")', self.put(FOE, "go", "Set To", 1)])
        go = self.is_(FOE, "go", "Exactly", 1)
        for n, spec in enumerate(d["nights"], 1):
            which = self.is_(FOE, "night", "Exactly" if n < N else "At least", n)
            if spec.get("special"):
                self.add(FOE, [go, which, self.is_(FOE, "first", "Exactly", 1)], self.spawn(spec["special"]), note=f"special {n}")
            for k in range(1, P + 1):
                self.add(FOE, [go, which, self.is_(FOE, "people", "Exactly", k),
                               f'Bring("{FOE}", "Men", "outside", At most, {spec["cap"] * k - 1})'],
                         self.spawn(spec["pack"]), note=f"pack {n} x{k}")
        self.add(FOE, [go], [f'Order("{FOE}", "Men", "spawn", "prey", attack)', self.put(FOE, "gate", "Add", 1)])
        self.add(FOE, [self.is_(FOE, "gate", "At least", G)], [self.put(FOE, "gate", "Set To", 0)])
        self.add(FOE, [self.is_(FOE, "who", "Exactly", 1)], [self.put(FOE, "first", "Set To", 0)])
        self.add(FOE, [self.is_(FOE, "who", "At least", 1)], [self.put(FOE, "who", "Subtract", 1), self.put(FOE, "go", "Set To", 0)])
        # 가까운 적은 곁 사람을 바로 쫓고, 헤매는 적은 네 번에 한 번만 한 사람에게 다시 보낸다.
        # 자주 부르면 무리가 갈팡질팡한다.
        hunt = self.is_(FOE, "chase", "At least", cycles(d["chase"]))
        self.add(FOE, [], [self.put(FOE, "chase", "Add", 1)])
        self.add(FOE, [hunt], [self.put(FOE, "turn", "Add", 1)])
        for i, h in enumerate(self.humans, 1):
            self.add(FOE, [hunt, self.is_(FOE, "turn", "Exactly", 4 * i), self.at("outside", who=h)],
                     [f'Order("{FOE}", "Men", "outside", "body {i}", attack)'])
        for i, h in enumerate(self.humans, 1):
            self.add(FOE, [hunt, self.at("outside", who=h)], [f'Order("{FOE}", "Men", "near {i}", "body {i}", attack)'])
            for k in range(len(d["dens"])):
                self.add(FOE, [hunt, self.at(f"den {k}", who=h)], [f'Order("{FOE}", "Men", "den {k}", "body {i}", attack)'])
        self.add(FOE, [hunt], [self.put(FOE, "chase", "Set To", 0)])
        self.add(FOE, [self.is_(FOE, "turn", "At least", 4 * P)], [self.put(FOE, "turn", "Set To", 0)])

    def spawn(self, pack):
        return [f'Create Unit("{FOE}", "{self.u[r]}", {n}, "spawn")' for r, n in pack.items()]

    def boxes(self):
        """부수면 그 자리에 물건이 떨어진다."""
        for k, box in enumerate(self.d["boxes"]):
            if box.get("drop"):
                self.add(FOE, ["Elapsed Time(At least, 5)", f'Bring("{NEUTRAL}", "{box["unit"]}", "box {k}", Exactly, 0)'],
                         [f'Create Unit("{NEUTRAL}", "{self.u[r]}", {n}, "box {k}")' for r, n in box["drop"].items()],
                         keep=False, note=f"box {k}")

    def ending(self):
        """한 명이라도 탔고 땅에 남은 사람이 없으면 모두 이긴다. 다 죽고 부활도 없으면 모두 진다."""
        live, still = "Elapsed Time(At least, 10)", self.is_(FOE, "over", "Exactly", 0)
        none = self.is_(FOE, "people", "Exactly", 0)
        self.add(FOE, [live, still, none, self.is_(FOE, "saved", "At least", 1)], [self.put(FOE, "over", "Set To", WON)], keep=False, note="won")
        self.add(FOE, [live, still, none, self.is_(FOE, "saved", "Exactly", 0)], [self.put(FOE, "gone", "Add", 1)])
        self.add(FOE, [self.is_(FOE, "people", "At least", 1)], [self.put(FOE, "gone", "Set To", 0)])
        self.add(FOE, [still, self.is_(FOE, "gone", "At least", cycles(self.d["revive"]["grace"]))],
                 [self.put(FOE, "over", "Set To", LOST)], keep=False, note="lost")
        self.add(FOE, [], [self.put(FOE, "people", "Set To", 0)])
