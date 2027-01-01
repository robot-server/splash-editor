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
PRICE = "Mineral Field (Type 1)"         # 비콘 옆에 놓는 값. 남은 양이 값이라 눌러 보면 숫자가 나온다
GHOST = "Protoss Arbiter"   # 맵에 없는 유닛. 로케이션을 다른 로케이션 가운데로 옮길 때 쓴다.
ME = "Current Player"
SEP = "\n\n//" + "-" * 65 + "//\n\n"
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}     # 게임 안에서 보이는 색 (recipes/README.md 의 색 표)
ITEMS = ("cash", "ammo", "food", "heal", "cure")
DAY, NIGHT = 1, 2
WON, LOST = 1, 2
LIST_AGAIN = 30                # 값표를 다시 띄우기까지 (시계 초). 살 때마다 뜨면 다른 글이 밀려난다
SIGHT = 0x00663238             # units.dat 의 시야. 유닛마다 한 바이트, 한 칸이 1타일 (선택 항목 eud_night 만 쓴다)
BARRACKS, BUNKER, TOWER = "Terran Barracks", "Terran Bunker", "Terran Missile Turret"   # 스타가 정해 둔 짝: 벙커는 배럭이 있어야 짓는다

# 사람마다 쓰는 변수와 P8 이 쓰는 변수. 이름마다 맵에 안 나오는 유닛의 죽음 수 칸을 하나 준다.
VARS = ["here", "absent", "cash", "ammo", "food", "meal", "bite", "sick", "alive", "saved", "empty", "hungry", "thin",
        "nag", "served", "look", "list", "stipend", "pay", "revived",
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


def option(d, name):
    """켜 둔 선택 항목의 설계. 안 켰으면 None 이고, 그때 나오는 맵은 이 항목이 없던 때와 같다."""
    return (d.get("options") or {}).get(name)


def option_units(d):
    """선택 항목이 새로 쓰는 유닛 (유닛, 이름, 체력과 값, 사람이 짓는가)."""
    out, build, core = [], option(d, "build"), option(d, "core")
    if build:
        out.append((build["item"]["unit"], build["item"]["name"], None, False))
        out.append((BUNKER, build["bunker"]["name"], build["bunker"], True))
        if build.get("tower"):
            out.append((TOWER, build["tower"]["name"], build["tower"], True))
    if core:
        out.append((core["unit"], core["name"], core, False))
    return out


def night_memory(d, stats):
    """eud_night 가 밤과 낮에 적을 자리: [(EPD, 밤 값, 낮 값, 마스크)]. 한 주소에 네 유닛의 시야가 있어 그 유닛 것만 고른다.

    골리앗과 탱크는 포탑이 다른 유닛이라 함께 적는다. 낮 값은 스타의 원래 시야다.
    """
    night, out = option(d, "eud_night"), []
    for role in night["units"] if night else ():
        unit = stats[d["units"][role]]
        for one in [unit, *[x for x in stats.values() if x.get("id") == unit["subunit1"]]]:
            at = SIGHT + one["id"]
            shift = at % 4 * 8
            out.append(((at - at % 4 - 0x0058A364) // 4, night["sight"] << shift, one["sight"] << shift, 0xFF << shift))
    return out


GEAR = {"weapon": 7, "vest": 0}          # 줍는 장비 → 스타의 업그레이드 번호 (보병 공격, 보병 방어)
LEVELS = 0x0058D2B0                      # 사람마다 업그레이드 46칸, 한 칸에 1바이트. 지금 단계다 (선택 항목 eud_gear 만 쓴다)


def gear(d):
    """켜 둔 줍는 장비의 역할들."""
    return [k for k in GEAR if (option(d, "eud_gear") or {}).get(k)]


def gear_memory(player, kind):
    """player(1부터)의 장비 단계를 하나 올릴 자리: (EPD, 더할 값). scmscx id 3t6yxhfg 의 비콘 장비와 같은 자리다."""
    at = LEVELS + (player - 1) * 46 + GEAR[kind]
    return (at - at % 4 - 0x0058A364) // 4, 1 << at % 4 * 8


def core_box(d):
    """핵 둘레. 여기 들어오면 지키는 적이 나온다. 소굴 밖으로는 안 나간다. (타일 x0, y0, x1, y1)"""
    core = option(d, "core")
    box, (x, y), r = next(n["box"] for n in d["dens"] if n["name"] == core["den"]), core["at"], core["reach"]
    return max(box[0], x - r), max(box[1], y - r), min(box[2], x + r + 1), min(box[3], y + r + 1)


def scale(d, key):
    """사람 수에 맞춰 바꾸는 보정. 설계의 scale 에 적은 것만 켜진다. 안 적으면 몇 명이 하든 적도 물자도 같다."""
    return (d.get("scale") or {}).get(key)


def core_share(d, absent):
    """빈자리가 absent 개일 때 핵의 체력이 몇 % 에서 시작하는가. 보정(scale.core_alone)을 켰을 때만 줄고, 혼자일 때와 다 찼을 때 사이를 고르게 나눈다."""
    core, empty, alone = option(d, "core"), absent / max(1, d["players"] - 1), scale(d, "core_alone")
    return max(1, round(100 * (core["hp"] - (core["hp"] - alone) * empty) / core["hp"])) if alone else 100


def used_units(d):
    """맵에 한 번이라도 나올 수 있는 유닛. 이들의 죽음 수는 변수로 못 쓴다."""
    return ({u for u, *_rest in option_units(d)} | ({BARRACKS} if option(d, "build") else set()) |
            {*d["units"].values(), BEACON, PRICE, GHOST, "Map Revealer", "Start Location"}
            | {u for k, u in (d["map"].get("doors") or {}).items() if k in ("wide", "side")}
            | {sign(d, i) for i in d["shop"]["items"]} | {b["unit"] for b in d["boxes"]} | {p["unit"] for p in d["props"]}
            | {x["unit"] for x in d.get("extra_units", [])})


def sign(d, item):
    """비콘 곁에 세울 견본 유닛. 적어 두지 않으면 파는 것 그대로다."""
    role = next(iter(item["give"]))
    return item.get("sign") or d["units"]["cash" if role in ("cash", "stipend") else role]


def portion(d, amount, absent):
    """하나 주워서 얻는 양. 보정(scale.loot)을 켰으면 빈자리 absent 개만큼 준다. 20 이 넘으면 5 단위로 맞춘다."""
    if not scale(d, "loot"):
        return amount
    v = amount * (1 - scale(d, "loot") * absent)
    return max(1, round(v / 5) * 5 if v >= 20 else round(v))


def leavers(d, count, absent):
    """빈자리가 absent 개일 때 처음부터 없는 동료와 줍는 장비의 수. 보정(scale.loot)을 켰을 때만 있다. 반으로 쪼갤 수 없어 수를 줄인다."""
    return {r: min(count[r], round(count[r] * (scale(d, "loot") or 0) * absent)) for r in [*d["recruits"], *gear(d)]}


def allot(d, stats):
    """변수마다 죽음 수 칸을 준다. 맵에 안 나오는 저그·프로토스 건물을 쓰고, 모자라면 공중 유닛을 쓴다."""
    names = VARS + [f"bought {i['key']}" for i in d["shop"]["items"] if i.get("limit")]
    names += [f"den {i}" for i in range(len(d["dens"]))]
    names += ["plan", "full", "inside", "where"] * bool(option(d, "build")) + ["core", "by core", "broke"] * bool(option(d, "core"))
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
        self.u, self.m = d["units"], dict(d["messages"])
        self.make, self.core = option(d, "build"), option(d, "core")
        self.dark = night_memory(d, stats)
        self.gear = gear(d)
        self.bay = (option(d, "eud_gear") or {}).get("bay", True)            # 돈으로 올리는 장비 건물을 두는가
        for name in ("build", "core", "eud_night", "eud_gear"):          # 선택 항목의 글은 build_got 처럼 부른다
            self.m.update({f"{name}_{k}": v for k, v in (option(d, name) or {"text": {}})["text"].items()})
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
        more = [self.m[k] for k in ("build_goal", "core_goal", "eud_night_goal", "eud_gear_goal") if k in self.m]
        return rich("|".join([self.d["objectives"], *more, self.m["prices"]]))

    # -- 벙커에 탄 사람 -----------------------------------------------
    # 벙커에 탄 유닛을 Command 는 세지만 Bring 과 Move Location 은 놓칠 수 있다. 놓치면 따라다니는 로케이션이
    # 맵 한가운데로 튄다. 그래서 건설을 켠 맵에서는 어디 있는지를 where 에 적어 두고 그것을 본다.
    def street(self, who=ME):
        """거리에 있는가. 나간 사람의 where 는 마지막 값으로 굳으니 P8 이 볼 때는 살아 있는지(on_foot)도 함께 본다."""
        return self.is_(who, "where", "Exactly", 1) if self.make else self.at("outside", who=who)

    def on_foot(self, who):
        return [self.hero("At least", 1, who)] if self.make else []

    def in_den(self, k, who=ME):
        return self.is_(who, "where", "Exactly", 2 + k) if self.make else self.at(f"den {k}", who=who)

    # -- 전체 --------------------------------------------------------
    def build(self):
        self.setup()
        self.follow()
        self.pick()
        if self.make:
            self.building()
        self.recruit()
        self.ammo()
        self.hunger()
        self.infection()
        self.fallen()
        self.shop()
        if self.core:
            self.heart()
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
                             *[f'Give Units to Player("{ALLY}", "{ME}", "{self.u["upgrader"]}", All, "desk {i}")'] * self.bay,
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
        seen = []
        if self.make:
            seen = [self.is_(ME, "inside", "Exactly", 0)]
            self.add(self.humans, [], [self.put(ME, "inside", "Set To", 0)])
            self.add(self.humans, [self.hero("At least", 1), self.at("Anywhere", "At most", 0)], [self.put(ME, "inside", "Set To", 1)], note="in bunker")
            self.add(self.humans, seen, [self.put(ME, "where", "Set To", 0)])
            for n, loc in enumerate(["outside", *[f"den {k}" for k in range(len(self.d["dens"]))]], 1):
                self.add(self.humans, [*seen, self.at(loc)], [self.put(ME, "where", "Set To", n)])
        for i, h in enumerate(self.humans, 1):
            if self.make:                    # 벙커에 타면 타기 직전 자리에 멈춘 로케이션을 그 벙커 가운데로 옮긴다
                self.add(h, [self.hero("At least", 1), self.is_(ME, "inside", "Exactly", 1), f'Bring("{ME}", "{BUNKER}", "body {i}", At least, 1)'],
                         [f'Move Location("{h}", "{BUNKER}", "body {i}", "near {i}")', f'Move Location("{h}", "{BUNKER}", "body {i}", "body {i}")'])
                self.add(h, [self.hero("At least", 1), self.is_(ME, "inside", "Exactly", 1)],
                         [self.put(ME, "alive", "Set To", 1), self.put(FOE, "people", "Add", 1)])
            self.add(h, [self.hero("At least", 1), *seen],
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
            for kind in self.gear:                          # 선택 항목 eud_gear: 주운 사람의 장비만 한 단계 오른다
                unit, (epd, step) = self.u[kind], gear_memory(i, kind)
                self.add(h, [self.hero("At least", 1), f'Bring("{NEUTRAL}", "{unit}", "body {i}", At least, 1)'],
                         [f'Remove Unit At Location("{NEUTRAL}", "{unit}", 1, "body {i}")', f"Set Memory({epd}, Add, {step})",
                          self.play("join"), self.say(f"eud_gear_got_{kind}")], note=f"gear {kind}")
        # 양은 스위치 둘로 네 가지 가운데 하나를 뽑는다.
        for kind in ("cash", "ammo", "food"):
            for absent in range(len(self.humans)) if scale(self.d, "loot") else [None]:
                for n, amount in enumerate(self.d["pickups"][kind]):
                    amount = portion(self.d, amount, absent or 0)
                    self.add(self.humans, [self.is_(ME, kind, "At least", 1), *[self.is_(FOE, "absent", "Exactly", absent)] * (absent is not None),
                                           sw("luck 1", n & 1), sw("luck 2", n & 2)],
                             [self.put(ME, kind, "Subtract", 1), *self.gift({kind: amount}),
                              self.say(f"got_{kind}", 수=amount)], note=f"{kind} {n + 1}")
        self.add(FOE, [], ['Set Switch("luck 1", randomize)', 'Set Switch("luck 2", randomize)'])

    # -- 건설 해금 (선택 항목) ----------------------------------------
    def building(self):
        """설계도를 주우면 벙커와 감시탑을 짓는다.

        벙커에 필요한 배럭을 넘겨주는 것이 열쇠다. 감시탑에 필요한 엔지니어링 베이는 업그레이드 건물이라 처음부터 있다.
        그래서 줍기 전에는 지을 일꾼을 못 갖게 해서 (상점도 안 판다) 건설 버튼이 아예 안 보인다.
        """
        b, H, item = self.make, self.humans, self.make["item"]["unit"]
        builder = self.u[b["builder"]]
        for i, h in enumerate(H, 1):
            on = [self.hero("At least", 1), f'Bring("{NEUTRAL}", "{item}", "body {i}", At least, 1)']
            free = [f'Create Unit("{ME}", "{builder}", {b["free"]}, "body {i}")'] if b["free"] else []
            self.add(h, [*on, self.is_(ME, "plan", "Exactly", 0)],
                     [f'Remove Unit At Location("{NEUTRAL}", "{item}", 1, "body {i}")', self.put(ME, "plan", "Set To", 1),
                      self.put(ME, "nag", "Set To", cycles(8)), *free, self.play("join"), self.say("build_got")], keep=False, note="plan")
            if len(b["spots"]) > 1:
                self.add(h, [*on, self.is_(ME, "plan", "Exactly", 1), self.is_(ME, "nag", "Exactly", 0)],
                         [self.put(ME, "nag", "Set To", cycles(8)), self.say("build_again")])
        # 벙커를 다 지으면 배럭을 거둬 더 못 짓게 하고, 부서지면 돌려준다. At most 는 짓는 중인 것도 센다.
        have, n = self.is_(ME, "plan", "Exactly", 1), b["bunker"]["limit"]
        room = f'Command("{ME}", "{BUNKER}", At most, {n - 1})'
        barracks = lambda how, k: f'Command("{ME}", "{BARRACKS}", {how}, {k})'
        self.add(H, [have], [self.put(ME, "full", "Set To", 1)])
        self.add(H, [have, room], [self.put(ME, "full", "Set To", 0)])
        self.add(H, [have, self.is_(ME, "full", "Exactly", 0), barracks("Exactly", 0)],
                 [f'Give Units to Player("{ALLY}", "{ME}", "{BARRACKS}", 1, "Anywhere")'], note="bunker open")
        self.add(H, [have, self.is_(ME, "full", "Exactly", 1), barracks("At least", 1)],
                 [f'Give Units to Player("{ME}", "{ALLY}", "{BARRACKS}", All, "Anywhere")', self.say("build_bunker_full")], note="bunker full")
        # 감시탑은 버튼을 닫을 길이 없다. 넘치면 방금 지은 일꾼 곁의 것을 헐고 값을 돌려준다.
        # 지운 유닛은 다음 프레임에야 수에서 빠지므로 한 바퀴에 하나만 헌다.
        if b.get("tower"):
            t = b["tower"]
            over = f'Command("{ME}", "{TOWER}", At least, {t["limit"] + 1})'
            back = [f'Set Resources("{ME}", Add, {t["cost"]}, ore)', self.play("deny"), self.say("build_tower_full")]
            for i, h in enumerate(H, 1):
                self.add(h, [over, f'Command("{ME}", "{builder}", At least, 1)'], [f'Move Location("{h}", "{builder}", "Anywhere", "site {i}")'])
                for loc in (f"site {i}", "Anywhere"):
                    self.add(h, [over, self.is_(ME, "served", "Exactly", 0), f'Bring("{ME}", "{TOWER}", "{loc}", At least, 1)'],
                             [self.put(ME, "served", "Set To", 1), f'Remove Unit At Location("{ME}", "{TOWER}", 1, "{loc}")', *back], note="tower limit")

    # -- 소굴 부수기 (선택 항목) ---------------------------------------
    def heart(self):
        """소굴의 핵을 부수면 모두 이긴다. 구조대로 이기는 길은 그대로 있다."""
        core, H = self.core, self.humans
        k = next(i for i, x in enumerate(self.d["dens"]) if x["name"] == core["den"])
        name, g = core["unit"], core["guard"]
        self.add(FOE, ["Elapsed Time(At least, 10)", self.is_(FOE, "over", "Exactly", 0), f'Bring("{FOE}", "{name}", "Anywhere", At most, 0)'],
                 [self.put(FOE, "over", "Set To", WON), self.put(FOE, "broke", "Set To", 1)], keep=False, note="core broken")
        for absent in range(1, len(H)) if scale(self.d, "core_alone") else ():          # 사람 수만큼만 체력을 남긴다. 저그 건물은 저절로 나으니 처음 들어갈 때 맞춘다
            self.add(FOE, [self.is_(FOE, "absent", "Exactly", absent), self.is_(FOE, f"den {k}", "At least", 1)],
                     [f'Modify Unit Hit Points("{FOE}", "{name}", {core_share(self.d, absent)}, 0, "Anywhere")'], keep=False, note=f"core x{len(H) - absent}")
        self.add(H, [self.at("core area")], [self.say("core_found"), self.play("warn"), 'Minimap Ping("core area")'], keep=False, note="core found")
        near = [self.at("core area")]
        self.add(H, near, [self.put(FOE, "by core", "Set To", 1)])
        for i, h in enumerate(H if self.make else (), 1):      # 벙커 안에서 쏴도 지키는 적은 나온다
            self.add(h, [self.is_(ME, "inside", "Exactly", 1), self.in_den(k), self.at("core area", "Exactly", 0),
                         f'Bring("{ME}", "{BUNKER}", "core area", At least, 1)'], [self.put(FOE, "by core", "Set To", 1)])
        # 몇 명이 와 있든 같은 빠르기로 나온다. 같이 간 사람끼리 나눠 맡으라는 뜻이다
        self.add(FOE, [self.is_(FOE, "by core", "At least", 1)], [self.put(FOE, "core", "Add", 1), self.put(FOE, "by core", "Set To", 0)])
        self.add(FOE, [self.is_(FOE, "broke", "Exactly", 0), self.is_(FOE, "core", "At least", cycles(g["every"])),
                       f'Bring("{FOE}", "Men", "den {k}", At most, {g["cap"] - 1})'],
                 [self.put(FOE, "core", "Set To", 0),
                  *[f'Create Unit("{FOE}", "{self.u[r]}", {c}, "core guard")' for r, c in g["foes"].items()]], note="core guard")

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
        if self.make:                                     # 벽 너머로는 안 물린다
            self.add(self.humans, [self.is_(ME, "inside", "Exactly", 1)], [self.put(ME, "bite", "Set To", 0)])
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
            if self.make and self.make["builder"] in give:
                self.refuse(on, [self.is_(ME, "plan", "Exactly", 0)], "build_locked")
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
        # 비콘에는 글자가 없다. 심부름꾼이 대기실을 나서면 값표를, 비콘 곁에 가면 그 물건의 이름과 값을 보여 준다. 값표는 자주 되풀이하지 않는다.
        self.add(H, [self.is_(ME, "list", "At least", 1)], [self.put(ME, "list", "Subtract", 1)])
        self.add(H, [f'Command("{ME}", "{self.u["shopper"]}", At least, 1)', self.at("lobby", "Exactly", 0, unit="shopper"), self.is_(ME, "list", "Exactly", 0)],
                 [self.put(ME, "list", "Set To", cycles(LIST_AGAIN)), self.say("prices")], note="price list again")
        self.add(H, [self.at("lobby", unit="shopper")], [self.put(ME, "look", "Set To", 0)])
        tags = [("price_tag", {"이름": plain(i["label"]), "값": i["cost"]}) for i in self.d["shop"]["items"]] + [("revive_tag", {"값": self.d["revive"]["cost"]})]
        for k, (key, values) in enumerate(tags, 1):
            for how in (("At most", k - 1), ("At least", k + 1)):          # 마지막에 본 비콘이 아닐 때 한 번만
                self.add(H, [self.at(f"look {k}", unit="shopper"), self.is_(ME, "look", *how)], [self.put(ME, "look", "Set To", k), self.say(key, **values)], note=f"tag {k}")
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
            self.add(self.humans, [self.in_den(k)], [self.put(ALLY, f"den {k}", "Set To", 1)])
            self.add(FOE, [self.is_(ALLY, f"den {k}", "At least", 1)], [self.put(FOE, tick, "Add", 1), self.put(ALLY, f"den {k}", "Set To", 0)])     # 몇 명이 들어가 있든 같은 빠르기다
            stop = [self.is_(FOE, "broke", "Exactly", 0)] if self.core and self.core["den"] == den["name"] else []     # 핵이 부서진 소굴에서는 더 안 나온다
            self.add(FOE, [*stop, self.is_(FOE, tick, "At least", cycles(pack["every"])),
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
        way = lambda n: [self.is_(FOE, "broke", "Exactly", n)] if self.core else []          # 어느 길로 이겼는지에 따라 글만 다르다
        for code, key, end, more in ((WON, "win", "Victory()", way(0)), (LOST, "lose", "Defeat()", []),
                                     *[(WON, "core_win", "Victory()", way(1))] * bool(self.core)):
            self.add(self.humans, [self.is_(FOE, "over", "Exactly", code), *more], [self.say(key), "Wait(5000)", end], keep=False, note=key)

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
        if self.dark:                                         # 선택 항목 eud_night: 낮밤이 바뀐 그 바퀴에 한 번만 적는다. 첫 낮에도 적어 지난 판의 값을 지운다
            for mode, k in ((NIGHT, 1), (DAY, 2)):
                self.add(FOE, [self.is_(FOE, "news", "Exactly", 1), self.is_(FOE, "mode", "Exactly", mode)],
                         [f"Set Memory Masked({x[0]}, Set To, {x[k]}, {x[3]})" for x in self.dark], note=f"sight {'night' if mode == NIGHT else 'day'}")
            self.add(self.humans, [self.is_(FOE, "news", "Exactly", 1), self.is_(FOE, "mode", "Exactly", NIGHT)],
                     [self.say("eud_night_dusk")], keep=False, note="first dark")
        self.add(FOE, ["Elapsed Time(At least, 10)", "Countdown Timer(At most, 0)"],
                 [self.put(FOE, "ship", "Set To", 1), f'Create Unit("{ALLY}", "{self.u["rescue"]}", 1, "rescue")'], keep=False, note="ship")

    def hordes(self):
        """밤마다 가장자리에서 떼가 나와 사람을 찾아간다.

        때가 되면 party 무리가 나온다. 한 바퀴에 많아야 한 무리다. P7 의 who 칸이 사람을 돌아가며 가리키고, 살아서 거리에 있는 사람이면
        gate 자리에 spawn 을, 그 사람 자리에 prey 를 옮겨 거기로 보낸다. 거리의 적은 모두 합쳐 cap x party 마리까지다.
        몇 명이 하든 같다. 보정(scale.horde)을 켜면 party 대신 그때 살아 있는 사람 수를 쓴다.
        """
        d, P = self.d, self.d["players"]
        G, N, live = len(d["gates"]), len(d["nights"]), scale(d, "horde")
        night = self.is_(FOE, "mode", "Exactly", NIGHT)
        self.add(FOE, [night], [self.put(FOE, "wait", "Add", 1)])
        for n, spec in enumerate(d["nights"], 1):
            which = self.is_(FOE, "night", "Exactly" if n < N else "At least", n)
            for k in range(1, P + 1) if live else [d["party"]]:
                self.add(FOE, [night, which, self.is_(FOE, "wait", "At least", cycles(spec["every"])), *[self.is_(FOE, "people", "Exactly", k)] * bool(live)],
                         [self.put(FOE, "wait", "Set To", 0), self.put(FOE, "who", "Set To", k)], note=f"round {n}")
        busy = [night, self.is_(FOE, "who", "At least", 1)]
        for g in range(G):
            self.add(FOE, [*busy, self.is_(FOE, "gate", "Exactly", g)], [f'Move Location("{FOE}", "{GHOST}", "gate {g}", "spawn")'])
        self.add(FOE, busy, [self.put(ALLY, "who", "Add", 1)])
        self.add(FOE, [self.is_(ALLY, "who", "At least", P + 1)], [self.put(ALLY, "who", "Set To", 1)])
        for i, h in enumerate(self.humans, 1):
            self.add(FOE, [*busy, self.is_(ALLY, "who", "Exactly", i), self.hero("At least", 1, h), self.street(h)],
                     [f'Move Location("{FOE}", "{GHOST}", "body {i}", "prey")' if self.make else
                      f'Move Location("{h}", "{self.u["hero"]}", "Anywhere", "prey")', self.put(FOE, "go", "Set To", 1)])
        go = self.is_(FOE, "go", "Exactly", 1)
        for n, spec in enumerate(d["nights"], 1):
            which = self.is_(FOE, "night", "Exactly" if n < N else "At least", n)
            if spec.get("special"):
                self.add(FOE, [go, which, self.is_(FOE, "first", "Exactly", 1)], self.spawn(spec["special"]), note=f"special {n}")
            for k in range(1, P + 1) if live else [d["party"]]:
                self.add(FOE, [go, which, *[self.is_(FOE, "people", "Exactly", k)] * bool(live),
                               f'Bring("{FOE}", "Men", "outside", At most, {spec["cap"] * k - 1})'],
                         self.spawn(spec["pack"]), note=f"pack {n} x{k}")
        self.add(FOE, [go], [f'Order("{FOE}", "Men", "spawn", "prey", attack)', self.put(FOE, "gate", "Add", 1)])
        self.add(FOE, [self.is_(FOE, "gate", "At least", G)], [self.put(FOE, "gate", "Set To", 0)])
        self.add(FOE, [go, self.is_(FOE, "who", "Exactly", 1)], [self.put(FOE, "first", "Set To", 0)])
        self.add(FOE, [go], [self.put(FOE, "who", "Subtract", 1), self.put(FOE, "go", "Set To", 0)])
        # 가까운 적은 곁 사람을 바로 쫓고, 헤매는 적은 네 번에 한 번만 한 사람에게 다시 보낸다.
        # 자주 부르면 무리가 갈팡질팡한다.
        hunt = self.is_(FOE, "chase", "At least", cycles(d["chase"]))
        self.add(FOE, [], [self.put(FOE, "chase", "Add", 1)])
        self.add(FOE, [hunt], [self.put(FOE, "turn", "Add", 1)])
        for i, h in enumerate(self.humans, 1):
            self.add(FOE, [hunt, self.is_(FOE, "turn", "Exactly", 4 * i), *self.on_foot(h), self.street(h)],
                     [f'Order("{FOE}", "Men", "outside", "body {i}", attack)'])
        for i, h in enumerate(self.humans, 1):
            self.add(FOE, [hunt, *self.on_foot(h), self.street(h)], [f'Order("{FOE}", "Men", "near {i}", "body {i}", attack)'])
            for k in range(len(d["dens"])):
                self.add(FOE, [hunt, *self.on_foot(h), self.in_den(k, h)], [f'Order("{FOE}", "Men", "den {k}", "body {i}", attack)'])
        self.add(FOE, [hunt], [self.put(FOE, "chase", "Set To", 0)])
        self.add(FOE, [self.is_(FOE, "turn", "At least", 4 * P)], [self.put(FOE, "turn", "Set To", 0)])

    def spawn(self, pack):
        return [f'Create Unit("{FOE}", "{self.u[r]}", {n}, "spawn")' for r, n in pack.items()]

    def boxes(self):
        """부수면 창고에 미리 놓아 둔 물건을 그 자리로 옮긴다.

        트리거로 만들 수는 없다. P9~P12 의 Create Unit 은 게임이 무시하고, 돈과 탄약으로 쓰는 조각은 컴퓨터가 만들어도 안 나온다
        (units.dat 의 staredit_avail 이 0 이다). scmscx id 3t6yxhfg 의 자판기도 이렇게 옮긴다.
        """
        for k, box in enumerate(self.d["boxes"]):
            if box.get("drop"):
                self.add(FOE, ["Elapsed Time(At least, 5)", f'Bring("{NEUTRAL}", "{box["unit"]}", "box {k}", Exactly, 0)'],
                         [f'Move Unit("All players", "{self.u[r]}", {n}, "stash", "box {k}")' for r, n in box["drop"].items()],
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
