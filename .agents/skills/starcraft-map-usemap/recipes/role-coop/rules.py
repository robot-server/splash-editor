"""설계를 트리거 글로 바꾼다. 여기에는 규칙만 있고 좌표, 수치, 문장은 모두 설계에서 온다.

자리는 사람(P1~P6), 빈 역할을 맡는 컴퓨터(P7), 적(P8)이다. 거점은 몇 곳이든 같은 트리거를 돌고, 거점마다 다른 점은 설계의
조각(캐기, 약탈, 우두머리가 죽으면)을 적었는지로 갈린다. 적의 본진(lairs)은 원본처럼 게임의 AI 에게 맡긴다.

게임은 빈 자리, 나간 자리, 진 자리, P9~P12 의 죽음 수를 바꾸라는 말을 조용히 무시한다. 그래서 남이 봐야 하는 값은 모두 P8 칸에
두고, 사람은 자기 차례마다 그 칸을 3으로 채운다. P8 이 하나씩 빼서 0 이 되면 그 자리는 없거나 나간 것이다.
"""
from __future__ import annotations

import re

import design as D
import scmap

HELPER, FOE, NEUTRAL = "Player 7", "Player 8", "Player 12"
ME = "Current Player"
CYCLES = 12                 # 1초(Fastest)에 도는 트리거 횟수. 하이퍼 트리거는 2프레임마다 한 바퀴다
HERO, OUT = 10, 9           # role 값. 거점은 1부터, 영웅은 HERO + 직업 순번
CHOOSE, PLAY, WON, LOST = 0, 1, 2, 3      # phase 값
BEATS = 3                   # 사람이 채운 표시가 이만큼 도는 동안 남는다
SWEEP, RUIN = 5, 8          # 나간 사람의 것을 거두는 초, 회관이 없는 채로 이만큼 지나면 진다
DEAD, GONE = 200, 1         # fallen 이 DEAD 면 다시 안 일어나는 영웅, exile 이 GONE 으로 남으면 거점을 영영 잃은 사람이다
SEP = "\n\n//" + "-" * 65 + "//\n\n"
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}      # 게임 안에서 보이는 색
MINE = ["role", "auto", "fallen", "exile", "heir", "rest", "end", "loot", "life"]      # 본인만 자기 차례에 바꾼다
SHARED = ["phase", "tick", "beat", "wait", "clock", "heads", "front", "tier", "heroes", "up", "rout", "sized", "raid", "wave", "drill", "stop", "sweep", "hire"]


# ------------------------------------------------------------------ 글

def josa(word: str, pair: str) -> str:
    """받침에 맞는 조사를 고른다. pair 는 '을', '이', '은', '으로', '과' 가운데 하나다."""
    last = re.sub(r"[^가-힣0-9A-Za-z]", "", word)[-1:]
    if "가" <= last <= "힣":
        tail = (ord(last) - 0xAC00) % 28
    else:
        tail = {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(last, 0)
    table = {"을": "를", "이": "가", "은": "는", "과": "와", "으로": "로"}
    if pair == "으로" and tail == 8:
        return "로"
    return pair if tail else table[pair]


def fill(text: str, **values) -> str:
    """{이름}, {이름|을} 을 채운다. 모르는 이름은 쓸 수 있는 이름을 알려 주며 멈춘다."""
    def one(m):
        name, _, pair = m[1].partition("|")
        if name in COLORS:
            return m[0]
        if name not in values:
            raise ValueError(f"글에 모르는 칸 {{{name}}} 이 있습니다. 쓸 수 있는 것: {', '.join(sorted(values))}")
        word = str(values[name])
        return word + (josa(word, pair) if pair else "")
    return re.sub(r"\{([^{}]+)\}", one, text)


def rich(text: str, **values) -> str:
    """트리거 글로 바꾼다. 색은 \\xNN, 줄바꿈은 \\n 이다."""
    text = fill(text, **values)
    for name, code in COLORS.items():
        text = text.replace("{%s}" % name, "\\x%02X" % code)
    return text.replace('"', "'").replace("\r", "").replace("\n", "\\n")


def plain(text: str, **values) -> str:
    return re.sub(r"\{(%s)\}" % "|".join(COLORS), "", fill(text, **values))


# ------------------------------------------------------------------ 트리거

def trig(who, conds, acts, keep=True) -> str:
    who = [who] if isinstance(who, str) else list(who)
    acts = list(acts) + (["Preserve Trigger()"] if keep else [])
    if len(conds) > 16 or len(acts) > 64:
        raise ValueError(f"트리거가 너무 깁니다({len(conds)}/{len(acts)}): {acts[:2]}. 유닛 종류를 줄이세요")
    names = ",".join(f'"{w}"' for w in who)
    return (f"Trigger({names}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def allot(design: dict, stats: dict, extra=()) -> dict:
    """변수마다 죽음 수 칸 하나. 맵에 나올 수 있는 유닛은 쓰지 않는다."""
    zones, tricks = list(enumerate(design["zones"], 1)), D.tricks(design)
    names = SHARED + [f"free {n}" for n in range(1, 5)]
    names += [f"{v} {j}" for v in ("base", "guard", "march", "ruin") for j in range(1, len(D.bases(design)) + 1)]
    names += [f"{v} {k}" for v in ("in", "spawn", "done") for k, _ in zones]
    names += [f"hold {k}" for k, z in zones if "hold" in z["goal"]] + [f"turn {k}" for k, z in zones if z["flow"]["kind"] == "turn"]
    names += [f"trick {n}" for n in range(1, len(tricks) + 1)] + [f"hop {n}" for n, (_, _, t) in enumerate(tricks, 1) if t["kind"] not in ("call", "march")]
    names += [f"class {k}" for k in range(1, len(D.heroes(design)["classes"]) + 1)]
    names += [f"inn {n}" for n, i in enumerate(design["inns"], 1) if "base" in i] + [f"gone {j}" for j, b in enumerate(D.bases(design), 1) if "lost" in b.get("leader", {}).get("then", {})]
    names += [f"woke {n}" for n in range(1, len(D.lairs(design)) + 1)]
    names += [f"{v} {i}" for v in ("here", "was") for i in range(1, design["players"] + 1)]
    busy = D.in_play(design).union(extra, *[D.natives(stats, x["race"]) for x in D.lairs(design)])
    pool = [r["name"] for r in sorted(stats.values(), key=lambda r: r["id"]) if r["id"] < 228 and (r["name"].startswith(("Zerg ", "Protoss ", "Terran ")) or r["staredit_group"] & 8 and "(" in r["name"])
            and not re.search(r"Beacon|Marker|Egg|Cocoon|Scarab|Interceptor|Turret|Mode\)|Mine|Type|Gas|Unused", r["name"]) and r["name"] not in busy]
    pool.sort(key=lambda n: (not n.startswith(("Zerg ", "Protoss ", "Terran ")), not stats[n]["staredit_group"] & 16))      # 건물부터, 영웅은 맨 나중에
    if len(pool) < len(names):
        raise ValueError(f"변수로 쓸 유닛이 모자랍니다({len(names)}개 필요, {len(pool)}개 남음). 나오는 유닛 종류나 구역, 직업을 줄이세요")
    return {**dict(zip(names, pool)), **dict(zip(MINE, pool))}      # 본인 칸과 P8 칸은 서로 다른 칸이라 같은 유닛을 함께 써도 된다


class Script:
    def __init__(self, design, stats, extra="", taken=(), cycles=CYCLES, without=()):
        self.d, self.stats, self.extra, self.cycles = design, stats, extra, cycles
        self.without = set(without)              # 시험용: 대행까지 빼 버릴 역할
        self.var = allot(design, stats, taken)
        self.people = [f"Player {i}" for i in range(1, design["players"] + 1)]
        self.zones, self.bases, self.h = design["zones"], D.bases(design), D.heroes(design)
        self.classes, self.t, self.words = self.h["classes"], design["text"], D.names(design)
        self.at = {z["id"]: k for k, z in enumerate(self.zones, 1)}
        self.gates = D.gates(design)
        self.out = []

    # -- 짧은 말 ------------------------------------------------------
    def is_(self, who, var, how, n):
        return f'Deaths("{who}", "{self.var[var]}", {how}, {n})'

    def put(self, who, var, how, n):
        return f'Set Deaths("{who}", "{self.var[var]}", {how}, {n})'

    def all_(self, var, how, n):
        return self.is_(FOE, var, how, n)

    def set_(self, var, how, n):
        return self.put(FOE, var, how, n)

    def role(self, n, how="Exactly"):
        return self.is_(ME, "role", how, n)

    beat = property(lambda self: self.all_("beat", "Exactly", 1))              # 1초에 한 번만 참이다
    playing = property(lambda self: self.all_("phase", "Exactly", PLAY))

    def say(self, key, group=None, **values):
        """글 하나. 설계의 sounds 에 같은 이름이 있으면 소리도 낸다."""
        text = self.t[key] if group is None else self.t[key][group]
        out = [f'Display Text Message(Always Display, "{rich(text, **{**self.words, **values})}")']
        wav = self.d.get("sounds", {}).get(key)
        return out + (['Play WAV("%s", 1000)' % scmap.wav_trigger_literal(wav)] if wav else [])

    def goal(self, key, **values):
        return f'Set Mission Objectives("{rich(self.t["goal"][key], **{**self.words, **values})}")'

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def alike(self, acts, conds=(), keep=True):
        """모든 사람에게 같은 일을 한다."""
        self.add(self.people, list(conds), acts, keep)

    def foe(self, conds, acts, keep=True):
        self.add(FOE, list(conds), acts, keep)

    def ore(self, amount, how="Add", what="ore", who=ME):
        return f'Set Resources("{who}", {how}, {amount}, {what})'

    def give(self, src, dst, types, where="Anywhere"):
        return [f'Give Units to Player("{src}", "{dst}", "{u}", All, "{where}")' for u in types]

    def tick_down(self, *names, conds=(), beat=True):
        for v in names:
            self.foe([*([self.beat] if beat else []), *conds, self.all_(v, "At least", 1)], [self.set_(v, "Subtract", 1)])

    def open_(self, k):
        """그 구역이 열려 있는가: 먼저 끝내야 하는 구역이 다 끝났다."""
        return [self.all_(f"done {self.at[a]}", "At least", 1) for a in self.zones[k - 1]["after"]]

    def live(self, k):
        return [self.playing, *self.open_(k), self.all_(f"done {k}", "Exactly", 0)]

    # -- 전체 ---------------------------------------------------------
    def build(self) -> str:
        for part in (self.setup, self.choosing, self.settle, self.heroes, self.ammo, self.inns, self.presence, self.pulse, self.zones_, self.flows,
                     self.tricks, self.lairs, self.raids, self.stand_in, self.ending):
            part()
        if self.extra:
            self.out.append(re.sub(r"\{([a-z]+(?: \d+)?)\}", lambda m: self.var.get(m[1], m[0]), self.extra).strip())
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    def setup(self):
        d = self.d
        allies = [f'Set Alliance Status("{p}", Allied Victory)' for p in [*self.people, HELPER]]
        self.alike([*allies, f'Set Alliance Status("{FOE}", Enemy)', self.ore(0, "Set To", "ore and gas"),
                    f'Create Unit("{ME}", "{d["choose"]["unit"]}", 1, "choose")', 'Center View("choose")',
                    f'Leader Board Kills("{plain(self.t["board"], **self.words)}", "Any unit")', "Leaderboard Computer Players(disabled)",
                    self.goal("choose"), *self.say("intro")], keep=False)
        self.add(HELPER, [], [*allies[:-1], f'Set Alliance Status("{FOE}", Enemy)'], keep=False)
        if D.hidden(d, self.stats, "foes"):      # 시야를 받는 쪽은 숨은 유닛도 보고 친다
            self.add([*self.people, HELPER], [], [f'Run AI Script("+Vi{int(FOE[-1]) - 1}")'], keep=False)
        if D.hidden(d, self.stats, "ours"):
            self.foe([], [f'Run AI Script("+Vi{int(p[-1]) - 1}")' for p in [*self.people, HELPER]], keep=False)
        first = next(k for k, z in enumerate(self.zones, 1) if not z["after"])
        self.foe([], [f'Set Alliance Status("{p}", Enemy)' for p in [*self.people, HELPER]]
                 + [self.set_("front", "Set To", first), self.set_("tier", "Set To", 1), self.set_("raid", "Set To", D.raids(d).get("first", 0))], keep=False)

    # -- 역할 고르기 ----------------------------------------------------
    def choosing(self):
        chooser, nobody = self.d["choose"]["unit"], self.role(0)
        gone, back = f'Remove Unit At Location("{ME}", "{chooser}", All, "Anywhere")', f'Move Unit("{ME}", "{chooser}", All, "Anywhere", "choose")'

        def pick(n, pad, free, acts, name):
            on = f'Bring("{ME}", "{chooser}", "pad {pad}", At least, 1)'
            for how in (on, self.is_(ME, "auto", "Exactly", n)):
                self.alike([gone, self.put(ME, "auto", "Set To", 0), *acts], [nobody, how, *[self.all_(var, "At most", limit - 1) for var, limit in free]])
            for var, limit in free:                  # 자리가 찼으면 까닭을 알리고 돌려보낸다
                self.alike([back, *self.say("full", role=name)], [nobody, on, self.all_(var, "At least", limit)])

        for k, c in enumerate(self.classes, 1):
            pick(k, c["id"], [(f"class {k}", 1), ("heroes", self.h["seats"])],
                 [self.put(ME, "role", "Set To", HERO + k), self.set_(f"class {k}", "Set To", BEATS), self.set_("heroes", "Add", 1),
                  self.put(ME, "life", "Set To", self.h["revive"].get("lives", 0)), f'Create Unit("{ME}", "{c["unit"]}", 1, "home")', 'Center View("home")',
                  self.goal("hero", role=c["name"]), *self.say("picked", c["id"])], c["name"])
        for j, b in enumerate(self.bases, 1):
            pick(len(self.classes) + j, b["id"], [(f"base {j}", 1)],
                 [self.put(ME, "role", "Set To", j), self.set_(f"base {j}", "Set To", BEATS), *self.give(HELPER, ME, D.kinds(b)),
                  *([f'Create Unit("{ME}", "{b["leader"]["unit"]}", 1, "hall {b["id"]}")'] if "leader" in b else []),
                  self.ore(b["ore"], "Set To"), self.ore(b["gas"], "Set To", "gas"), f'Center View("hall {b["id"]}")', self.goal(b["id"]), *self.say("picked", b["id"])], b["name"])
        # 시간이 지나도 안 고르면 빈 역할을 차례로 대 본다. auto 가 n 인 동안 n 번째 비콘을 밟은 것으로 친다. 찼으면 1초 뒤 다음 역할로 간다
        self.alike([self.put(ME, "auto", "Add", 1)], [nobody, self.is_(ME, "auto", "At least", 1), self.beat])
        self.alike([self.put(ME, "auto", "Set To", 1)], [nobody, self.is_(ME, "auto", "At least", len(self.classes) + len(self.bases) + 1)])
        self.alike([self.put(ME, "auto", "Set To", 1)], [nobody, self.is_(ME, "auto", "Exactly", 0), self.all_("phase", "Exactly", CHOOSE),
                                                         self.all_("clock", "At least", self.d["choose"]["seconds"])])

    # -- 거점 -----------------------------------------------------------
    def settle(self):
        for j, b in enumerate(self.bases, 1):
            mine, i, folk = self.role(j), b["id"], D.kinds(b)
            if "bounty" in b:                    # 한 번에 한 묶음씩이라 여러 마리를 한꺼번에 잡아도 안 샌다
                self.alike([f'Set Score("{ME}", Subtract, {b["bounty"]["score"]}, Kills)', self.ore(b["bounty"]["ore"])],
                           [mine, f'Score("{ME}", Kills, At least, {b["bounty"]["score"]})'])
            if "plunder" in b:                   # 병사들이 싸우는 구역에 들어가 있는 동안 돈이 들어온다
                for k in range(1, len(self.zones) + 1):
                    self.alike([self.put(ME, "loot", "Add", 1)], [mine, *self.live(k), self.beat, f'Bring("{ME}", "Men", "zone {self.zones[k - 1]["id"]}", At least, {b["plunder"]["men"]})'])
                self.alike([self.put(ME, "loot", "Set To", 0), self.ore(b["plunder"]["ore"])], [mine, self.is_(ME, "loot", "At least", b["plunder"]["every"])])
            if b.get("relief"):                  # 돈줄이 끊겨 영영 막히지 않게. "Men" 으로 세면 오버로드까지 들어간다
                due = [self.playing, self.all_("drill", "At least", 20), mine, self.is_(ME, "exile", "Exactly", 0)]
                self.alike([f'Create Unit("{ME}", "{next(iter(b["troops"]))}", 1, "hall {i}")'], [*due, *[f'Command("{ME}", "{u}", At most, {b["relief"]})' for u in b["troops"]]])
                if "mine" in b:
                    worker = D.RACES[b["race"]][1]
                    self.alike([f'Create Unit("{ME}", "{worker}", 1, "hall {i}")'], [*due, f'Command("{ME}", "{worker}", At most, 1)'])
            if "leader" not in b:
                continue
            lead, then = b["leader"]["unit"], b["leader"]["then"]
            if "lost" in then:                   # 거점을 영영 잃고, 일꾼과 돈을 받아 다른 데서 새로 시작한다
                new = then["lost"]
                where = "home" if self.classes else f"hall {i}"
                self.alike([self.put(ME, "exile", "Set To", GONE), *self.give(ME, HELPER, folk), f'Create Unit("{ME}", "{D.RACES[b["race"]][1]}", {new["workers"]}, "{where}")',
                            self.ore(new["ore"]), self.ore(new["gas"], what="gas"), f'Center View("{where}")', *self.say("seized", name=b["leader"]["name"])],
                           [mine, self.playing, self.is_(ME, "exile", "Exactly", 0), f'Command("{ME}", "{lead}", At most, 0)'])
            if "exile" in then:                  # 컴퓨터가 잠시 맡았다가 새 우두머리와 함께 돌려준다
                self.alike([self.put(ME, "exile", "Set To", then["exile"] + 1), *self.give(ME, HELPER, folk), *self.say("exile", name=b["leader"]["name"], wait=then["exile"])],
                           [mine, self.playing, self.is_(ME, "exile", "Exactly", 0), f'Command("{ME}", "{lead}", At most, 0)'])
                self.alike([self.put(ME, "exile", "Subtract", 1)], [mine, self.is_(ME, "exile", "At least", 2), self.beat])
                self.alike([self.put(ME, "exile", "Set To", 0), f'Create Unit("{ME}", "{lead}", 1, "hall {i}")', *self.give(HELPER, ME, folk),
                            f'Center View("hall {i}")', *self.say("returned", name=b["leader"]["name"])], [mine, self.is_(ME, "exile", "Exactly", 1)])
            if "heir" in then:
                kin = then["heir"]
                self.alike([self.put(ME, "heir", "Set To", 1), f'Create Unit("{ME}", "{kin["unit"]}", 1, "hall {i}")', f'Center View("hall {i}")',
                            *self.say("heir", name=b["leader"]["name"], heir=kin["name"])], [mine, self.is_(ME, "heir", "Exactly", 0), f'Command("{ME}", "{lead}", At most, 0)'])
                self.alike([self.put(ME, "role", "Set To", OUT), self.put(ME, "end", "Set To", 6), *self.give(ME, HELPER, folk), *self.say("out", name=kin["name"])],
                           [mine, self.playing, self.is_(ME, "heir", "Exactly", 1), f'Command("{ME}", "{kin["unit"]}", At most, 0)'])
        if any(D.heir(b) for b in self.bases):   # 뒤를 이은 우두머리까지 잃은 그 사람만 진다
            self.alike([self.put(ME, "end", "Subtract", 1)], [self.is_(ME, "end", "At least", 2), self.beat])
            self.alike(["Defeat()"], [self.role(OUT), self.is_(ME, "end", "Exactly", 1)], keep=False)

    # -- 영웅 -----------------------------------------------------------
    def heroes(self):
        h, rev = self.h, self.h.get("revive", {})
        if not h["classes"]:
            return
        payers = [j for j, b in enumerate(self.bases, 1) if set(b) & {"mine", "bounty", "plunder"}] if rev.get("ore") else []
        for k, c in enumerate(self.classes, 1):
            me, unit, lab, labs = self.role(HERO + k), c["unit"], f"lab {c['id']}", D.lab_gifts(self.stats, c["unit"])
            down = f'Command("{ME}", "{unit}", At most, 0)'
            self.alike(self.give(HELPER, ME, labs, lab), [me, f'Bring("{ME}", "{unit}", "{lab}", At least, 1)'])      # 서 있는 동안만 건물을 받는다
            self.alike(self.give(ME, HELPER, labs, lab), [me, f'Bring("{ME}", "{unit}", "{lab}", At most, 0)'])
            self.alike([self.set_("up", "Set To", BEATS)], [me, f'Command("{ME}", "{unit}", At least, 1)'])
            if not rev or "lives" in rev:        # 목숨이 다했다. 지지는 않고 지켜본다. 이기면 함께 이긴다
                self.alike([self.put(ME, "fallen", "Set To", DEAD), *self.say("hero_out")],
                           [me, self.playing, self.is_(ME, "fallen", "Exactly", 0), self.is_(ME, "life", "At most", 1 if rev else 0), down])
            if not rev:
                continue
            self.alike([self.put(ME, "fallen", "Set To", rev["seconds"] + 1), self.put(ME, "life", "Subtract", 1), *self.say("fallen")],
                       [me, self.is_(ME, "fallen", "Exactly", 0), *([self.is_(ME, "life", "At least", 2)] if "lives" in rev else []), down])
            back = [f'Create Unit("{ME}", "{unit}", 1, "home")', self.put(ME, "fallen", "Set To", 0), 'Center View("home")', *self.say("back")]
            ready = [me, self.is_(ME, "fallen", "Exactly", 1)]
            # 거점을 맡은 사람이 있으면 그 사람 돈이 든다. 모두 컴퓨터가 맡았으면 그냥 살려 준다
            self.alike(back, [*ready, *[self.all_(f"base {j}", "Exactly", 0) for j in payers]])
            for j in payers:
                for i, p in enumerate(self.people, 1):
                    self.alike([self.ore(rev["ore"], "Subtract", who=p), *back],
                               [*ready, self.all_(f"base {j}", "At least", 1), self.all_(f"here {i}", "At least", 1), self.is_(p, "role", "Exactly", j), f'Accumulate("{p}", At least, {rev["ore"]}, ore)'])
        hero = self.role(HERO, "At least")
        self.alike([self.put(ME, "fallen", "Subtract", 1)], [self.is_(ME, "fallen", "At least", 2), self.is_(ME, "fallen", "At most", DEAD - 1), self.beat])
        self.alike([f'Set Score("{ME}", Subtract, {h["score"]}, Kills)', self.ore(h["gas"], what="gas")], [hero, f'Score("{ME}", Kills, At least, {h["score"]})'])
        for f in h["friends"]:
            self.alike([f'Create Unit("{ME}", "{f["unit"]}", {f["count"]}, "home")', *self.say("friend", kills=f["kills"], friend=self.words[D.slug(f["unit"])], count=f["count"])],
                       [hero, f'Kill("{ME}", "Any unit", At least, {f["kills"]})'], keep=False)

    def ammo(self):
        """스캐럽과 인터셉터는 트리거가 채운다. 안 채우면 리버와 캐리어는 한 발도 못 쏜다."""
        for side, owners in (("ours", (ME, HELPER)), ("foes", (FOE,))):
            for who in owners:
                acts = [f'Modify Unit Hanger Count("{who}", "{u}", {D.SHELLS[D.F.AMMO[u]]}, 0, "Anywhere")' for u in D.ammo(self.d, side)]
                if acts:
                    self.add(self.people if who == ME else FOE, [self.playing, self.beat], acts)

    # -- 여관 -----------------------------------------------------------
    def inns(self):
        """지은 여관은 회복 자리가 그 건물을 따라다닌다. 둘이면 먼저 지은 쪽이고, 부서져 하나도 없으면 아무도 못 낫는다.
        거점을 영영 잃은 사람은 새로 지어야 한다. 아무도 안 맡은 거점의 여관은 컴퓨터의 건물이 맡는다."""
        for n, inn in enumerate(self.d["inns"], 1):
            if "base" in inn:
                j, unit = next(j for j, b in enumerate(self.bases, 1) if b["id"] == inn["base"]), inn["unit"]
                stands = lambda who: [f'Move Location("{who}", "{unit}", "Anywhere", "inn {inn["id"]}")', self.set_(f"inn {n}", "Set To", BEATS)]
                self.alike(stands(ME), [self.role(j), f'Command("{ME}", "{unit}", At least, 1)'])
                self.tick_down(f"inn {n}", beat=False)
                self.foe([self.all_(f"base {j}", "Exactly", 0), *([self.all_(f"gone {j}", "Exactly", 0)] if f"gone {j}" in self.var else []), f'Command("{HELPER}", "{unit}", At least, 1)'], stands(HELPER))
        for n, inn in enumerate(self.d["inns"], 1):
            name, here = D.inn_name(self.d, inn), [self.all_(f"inn {n}", "At least", 1)] if "base" in inn else []
            at, price = f'Bring("{ME}", "Men", "inn {inn["id"]}", At least, 1)', inn.get("price", 0)
            whom = [self.role(j) for j, b in enumerate(self.bases, 1) if b["id"] in inn["for"]] + ([self.role(HERO, "At least")] if "heroes" in inn["for"] else [])
            for who in whom:                     # 돈이 모자라면 아무 일도 없다. 그대로 서 있으면 모이는 순간 낫는다
                self.alike([f'Modify Unit {what}("{ME}", "Men", 100, 0, "inn {inn["id"]}")' for what in ("Hit Points", "Shield Points", "Energy")]
                           + [self.put(ME, "rest", "Set To", inn["every"])] + ([self.ore(price, "Subtract")] if price else []),
                           [who, self.is_(ME, "rest", "Exactly", 0), *here, at, *([f'Accumulate("{ME}", At least, {price}, ore)'] if price else [])])
                if price:                        # 계속 서 있는 동안 값이 또 나가지 않는다. 비켰다가 다시 오면 또 낫는다
                    self.alike([self.put(ME, "rest", "Set To", inn["every"])], [who, self.is_(ME, "rest", "At least", 1), at])
                # 알림은 처음 한 번만. 여관 앞에서 기다릴 때 글이 화면을 덮지 않게 한다
                self.alike(self.say("healed", name=name), [who, self.playing, self.all_("clock", "At least", 15), self.is_(ME, "rest", "At least", 1), *here, at], keep=False)
        self.alike([self.put(ME, "rest", "Subtract", 1)], [self.is_(ME, "rest", "At least", 1), self.beat])

    # -- 누가 있고 누가 나갔나 ---------------------------------------------
    def presence(self):
        full = lambda v: self.set_(v, "Set To", BEATS)
        for i, p in enumerate(self.people, 1):
            self.add(p, [], [full(f"here {i}"), self.set_(f"was {i}", "Set To", 1)])
        self.alike([full("wait")], [self.role(0)])
        for j in range(1, len(self.bases) + 1):
            self.alike([full(f"base {j}")], [self.role(j), self.is_(ME, "exile", "Exactly", 0)])
            if f"gone {j}" in self.var:
                self.alike([full(f"gone {j}")], [self.role(j), self.is_(ME, "exile", "At least", 1)])
                self.tick_down(f"gone {j}", beat=False)
        for k in range(1, len(self.classes) + 1):
            self.alike([full(f"class {k}")], [self.role(HERO + k)])
        for k, z in enumerate(self.zones, 1):
            here = f'Bring("{ME}", "Men", "zone {z["id"]}", At least, 1)'
            self.alike([full(f"in {k}"), f'Move Location("{ME}", "Men", "zone {z["id"]}", "lead")'], [*self.live(k), here])
            self.alike(self.say("enter", z["id"]), [self.playing, here], keep=False)
        self.foe([], [self.set_(v, "Set To", 0) for v in ("heads", "heroes")])
        self.tick_down("wait", "up", *[f"base {j}" for j in range(1, len(self.bases) + 1)], *[f"in {k}" for k in range(1, len(self.zones) + 1)], beat=False)
        for k in range(1, len(self.classes) + 1):
            self.foe([self.all_(f"class {k}", "At least", 1)], [self.set_(f"class {k}", "Subtract", 1), self.set_("heroes", "Add", 1)])
        # 나간 사람의 것은 중립(P12)이 된다. 바로 바뀌지 않을 수도 있어 몇 초 동안 거두고, 그 자리에 남는 경우도 거둔다
        units = [c["unit"] for c in self.classes]
        movable = sorted({u for b in self.bases for u in D.kinds(b)} | {u for c in self.classes for u in D.lab_gifts(self.stats, c["unit"])})
        chunks = [movable[n:n + 55] for n in range(0, len(movable), 55)]
        for i, p in enumerate(self.people, 1):
            left = [self.all_(f"here {i}", "Exactly", 0), self.all_(f"was {i}", "Exactly", 1)]
            for part in [*chunks, units]:
                if part:
                    self.foe(left, self.give(p, HELPER, part))
            self.foe(left, [self.set_(f"was {i}", "Set To", 0), self.set_("sweep", "Set To", SWEEP * self.cycles)])
            self.foe([self.all_(f"here {i}", "At least", 1)], [self.set_(f"here {i}", "Subtract", 1), self.set_("heads", "Add", 1)])
        sweep = self.all_("sweep", "At least", 1)
        for part in chunks:
            self.foe([sweep], self.give(NEUTRAL, HELPER, part))
        rooms = ["home", *[f"base {b['id']}" for b in self.bases], *[f"{r} {z['id']}" for r in ("zone", "rally") for z in self.zones]]
        for unit in units:                       # 고르는 방에 세워 둔 같은 영웅은 건드리지 않게 방마다 거둔다. 중립은 지울 수 없어 P7 에 넘겨 지운다
            self.foe([sweep], [x for w in rooms for x in self.give(NEUTRAL, HELPER, [unit], w)] + [f'Remove Unit At Location("{HELPER}", "{unit}", All, "Anywhere")'])
        self.foe([sweep], [self.set_("sweep", "Subtract", 1)])

    # -- 시계 -----------------------------------------------------------
    def pulse(self):
        self.foe([], [self.set_("beat", "Set To", 0), self.set_("tick", "Add", 1)])
        self.foe([self.all_("tick", "At least", self.cycles)], [self.set_("tick", "Set To", 0), self.set_("beat", "Set To", 1), self.set_("clock", "Add", 1)])
        self.foe([self.all_("phase", "Exactly", CHOOSE), self.all_("wait", "Exactly", 0), self.all_("clock", "At least", 3), self.all_("heads", "At least", 1)],
                 [self.set_("phase", "Set To", PLAY), self.set_("clock", "Set To", 0)], keep=False)
        self.alike(self.say("begin"), [self.playing], keep=False)
        self.foe([self.all_("drill", "At least", 20)], [self.set_("drill", "Set To", 0)])
        self.foe([self.beat, self.playing], [self.set_("drill", "Add", 1)])
        self.foe([self.all_("drill", "At least", 20)], [self.set_("stop", "Set To", 1)])

    # -- 구역 -----------------------------------------------------------
    def zones_(self):
        """목표를 이루면 구역이 끝나고, 그것을 기다리던 문이 열린다."""
        reward = self.d["reward"]
        for k, z in enumerate(self.zones, 1):
            goal, i = z["goal"], z["id"]
            if "hold" in goal:
                self.foe([*self.live(k), self.beat, self.all_(f"in {k}", "At least", 1)], [self.set_(f"hold {k}", "Add", 1)])
                met = self.all_(f"hold {k}", "At least", goal["hold"])
            elif "raze" in goal:
                met = f'Bring("{FOE}", "{goal["raze"]}", "zone {i}", At most, 0)'
            else:
                met = f'Deaths("{FOE}", "{z["boss"]["unit"]}", At least, 1)'
            self.foe([*self.live(k), met], [self.set_(f"done {k}", "Set To", 1), self.set_("tier", "Add", 1)], keep=False)
            done = self.all_(f"done {k}", "At least", 1)
            if i in self.t["cleared"]:
                self.alike(self.say("cleared", i), [done], keep=False)
            if reward["ore"] and self.bases:
                self.alike([self.ore(reward["ore"])], [done, self.role(1, "At least"), self.role(OUT - 1, "At most")], keep=False)
            if reward["gas"] and self.classes:
                self.alike([self.ore(reward["gas"], what="gas")], [done, self.role(HERO, "At least")], keep=False)
            self.foe([*self.live(k), self.all_(f"in {k}", "At least", 1)], [self.set_("front", "Set To", k)])
            for j in range(1, len(self.zones) + 1):      # 끝난 구역 앞에 서 있지 않게 다음 열린 구역으로 옮긴다
                if j != k:
                    self.foe([self.all_("front", "Exactly", k), done, *self.live(j)], [self.set_("front", "Set To", j)])
        for g in self.gates:
            unit, at = self.d["gate"]["unit"], f"gate {g['n']}"
            self.foe([c for c in dict.fromkeys(x for i in g["locks"] for x in self.open_(self.at[i]))],
                     [f'Set Invincibility("{FOE}", "{unit}", "{at}", disabled)', f'Kill Unit At Location("{FOE}", "{unit}", All, "{at}")'], keep=False)
        # 처음부터 서 있는 적도 시작할 때의 사람 수만큼 더한다
        for z in self.zones:
            self.by_heads([self.playing, self.all_("sized", "Exactly", 0)], self.units(z["guards"]),
                          lambda counts, z=z: [f'Create Unit("{FOE}", "{u}", {c}, "boss {z["id"]}")' for u, c in counts if c], less=1)
        self.foe([self.playing], [self.set_("sized", "Set To", 1)])

    def by_heads(self, conds, group, make, cap=None, less=0):
        """적을 만든다. 나올 때마다 지금 남아 있는 사람 수로 적의 수(D.scale)가 갈린다. cap 은 (로케이션, 한도)로, 함께 늘어난다. less 면 혼자일 때의 수를 뺀다."""
        rows = {}
        for heads in range(1, self.d["players"] + 1):
            counts = tuple((u, D.crowd(self.d, n, heads) - less * D.crowd(self.d, n, 1)) for u, n in group)
            rows.setdefault((counts, cap and D.crowd(self.d, cap[1], heads)), []).append(heads)
        for (counts, most), heads in rows.items():
            if any(c for _, c in counts):
                self.foe([*conds, *([f'Bring("{FOE}", "Men", "{cap[0]}", At most, {most})'] if cap else []),
                          *([] if len(rows) == 1 else [self.all_("heads", "At least", heads[0]), self.all_("heads", "At most", heads[-1])])], make(counts))

    def units(self, foes):
        return [(self.d["foes"][f]["unit"], c) for f, c in foes.items()]

    def target(self):
        """적이 노리는 거점: 부서지면 지는 곳, 없으면 첫 거점."""
        return next((x["hall"] for x in self.d["lose"] if "hall" in x), self.bases[0]["id"] if self.bases else None)

    def flows(self):
        """사람이 그 구역에 들어가 있을 때만 적이 나온다."""
        for k, z in enumerate(self.zones, 1):
            clock, here, n = f"spawn {k}", [*self.live(k), self.all_(f"in {k}", "At least", 1)], D.spawns(z)
            kind = z["flow"]["kind"]
            self.tick_down(clock)
            for m in range(1, n + 1):
                spot = f"nest {z['id']} {m}"
                mine = z["packs"] if kind == "burst" else [z["packs"][(m - 1) % len(z["packs"])]] if z["packs"] else []
                for p in mine:
                    move = {"patrol": [f'Order("{FOE}", "Men", "{spot}", "nest {z["id"]} {m % n + 1}", patrol)'], "hold": [],
                            "march": [f'Order("{FOE}", "Men", "{spot}", "hall {self.target()}", attack)'] if self.bases else []}[p["do"]]
                    self.by_heads([*here, self.all_(clock, "Exactly", 0), *([self.all_(f"turn {k}", "Exactly", m - 1)] if kind == "turn" else [])], self.units(p["foes"]),
                                  lambda counts, spot=spot, move=move: [f'Create Unit("{FOE}", "{u}", {c}, "{spot}")' for u, c in counts] + move, cap=(f"zone {z['id']}", z["flow"]["cap"]))
            due = [*here, self.all_(clock, "Exactly", 0)]
            if kind == "turn":
                self.foe(due, [self.set_(f"turn {k}", "Add", 1)])
                self.foe([self.all_(f"turn {k}", "At least", n)], [self.set_(f"turn {k}", "Set To", 0)])
            self.foe(due, [self.set_(clock, "Set To", z["flow"]["every"])])

    # -- 우두머리의 재주 --------------------------------------------------
    def tricks(self):
        for n, (k, z, t) in enumerate(D.tricks(self.d), 1):
            boss, clock, hop, spots, i = z["boss"]["unit"], f"trick {n}", f"hop {n}", D.spawns(z), z["id"]
            alive = f'Command("{FOE}", "{boss}", At least, 1)'
            busy = [*self.live(k), alive, *([] if t["kind"] == "march" else [self.all_(f"in {k}", "At least", 1)])]
            self.foe([*busy, self.beat], [self.set_(clock, "Add", 1)])
            due = [*busy, self.all_(clock, "At least", t.get("every", t.get("after", 0)))]
            if t["kind"] == "call":              # 우두머리 곁에서 부하가 나온다
                self.by_heads(due, self.units(t["foes"]), lambda counts, boss=boss: [f'Move Location("{FOE}", "{boss}", "Anywhere", "omen")', *[f'Create Unit("{FOE}", "{u}", {c}, "omen")' for u, c in counts]])
                self.foe(due, [self.set_(clock, "Set To", 0)])
            if t["kind"] in ("blink", "roam"):
                for m in range(1, spots + 1):
                    act = f'Move Unit("{FOE}", "{boss}", All, "Anywhere", "nest {i} {m}")' if t["kind"] == "blink" else f'Order("{FOE}", "{boss}", "Anywhere", "nest {i} {m}", patrol)'
                    self.foe([*due, self.all_(hop, "Exactly", m - 1)], [act])
                self.foe(due, [self.set_(hop, "Add", 1), self.set_(clock, "Set To", 0)])
                self.foe([self.all_(hop, "At least", spots)], [self.set_(hop, "Set To", 0)])
            if t["kind"] == "strike":            # 자리를 알려 준 다음 몇 초 뒤 그 자리의 병사를 없앤다
                flash = [f'Create Unit("{FOE}", "{D.flash(self.d)}", 1, "omen {n}")', f'Kill Unit At Location("{FOE}", "{D.flash(self.d)}", All, "omen {n}")']
                self.alike([f'Move Location("{ME}", "Men", "zone {i}", "omen {n}")'], [*self.live(k), alive, self.all_(clock, "Exactly", t["every"]), self.all_(hop, "Exactly", 0),
                                                                                    f'Bring("{ME}", "Men", "zone {i}", At least, 1)'])
                self.alike(self.say("strike", i, warn=t["warn"]), [*self.live(k), self.beat, self.all_(clock, "Exactly", t["every"] + 1)])
                self.foe([*self.live(k), self.all_(clock, "At least", t["every"] + 1), self.all_(hop, "Exactly", 0)], [*flash, self.set_(hop, "Set To", 1)])
                self.foe([self.all_(clock, "At least", t["every"] + 1 + t["warn"])], [f'Kill Unit At Location("{p}", "Men", {t["kills"]}, "omen {n}")' for p in [*self.people, HELPER]]
                         + [*flash, self.set_(clock, "Set To", 0), self.set_(hop, "Set To", 0)])
            if t["kind"] == "march":             # 때가 되면 거점으로 온다
                self.foe([*due, self.all_("stop", "Exactly", 1)], [f'Order("{FOE}", "{boss}", "Anywhere", "hall {t["to"]}", attack)'])
        for k, z in D.bosses(self.d):            # 쫓아 나갔으면 제자리로 부른다. 거점까지 끌고 와 잡는 길을 막는다
            if not any(t["kind"] == "march" for t in z["boss"].get("tricks", [])):
                boss = z["boss"]["unit"]
                self.foe([self.all_("drill", "Exactly", 10), f'Command("{FOE}", "{boss}", At least, 1)', f'Bring("{FOE}", "{boss}", "zone {z["id"]}", At most, 0)'],
                         [f'Order("{FOE}", "{boss}", "Anywhere", "boss {z["id"]}", move)'])

    # -- 적의 본진 --------------------------------------------------------
    def lairs(self):
        """원본처럼 우두머리가 죽거나 많이 잡으면 적 쪽에 게임의 AI 가 켜져 스스로 캐고 짓고 쳐들어온다."""
        for n, x in enumerate(D.lairs(self.d), 1):
            for w in x["wakes"]:
                when = self.all_(f"done {self.at[w['after']]}", "At least", 1) if "after" in w else f'Kill("Foes", "Any unit", At least, {w["kills"]})'
                acts = [f'Run AI Script At Location("{D.LETTER[x["race"]]}{D.AI[w["ai"]]}", "lair {x["id"]}")', self.set_(f"woke {n}", "Set To", 1)] if "ai" in w else []
                self.foe([self.playing, when], acts + [self.ore(w[k], what=k, who=FOE) for k in ("ore", "gas") if w.get(k)], keep=False)
            self.alike(self.say("wake", x["id"], lair=x["name"]), [self.all_(f"woke {n}", "At least", 1)], keep=False)

    # -- 습격 -----------------------------------------------------------
    def raids(self):
        r = D.raids(self.d)
        if not r["waves"]:
            return
        self.tick_down("raid", conds=[self.playing])
        for n, wave in enumerate(r["waves"]):
            due = [self.playing, self.all_("raid", "Exactly", 0), self.all_("wave", "At least" if n == len(r["waves"]) - 1 else "Exactly", n)]
            self.by_heads(due, self.units(wave["foes"]), lambda counts: [f'Create Unit("{FOE}", "{u}", {c}, "rift {wave["from"]}")' for u, c in counts]
                          + [f'Order("{FOE}", "Men", "rift {wave["from"]}", "hall {wave["to"]}", attack)'])
            rift = next(x["name"] for x in r["rifts"] if x["id"] == wave["from"])
            soon = [self.playing, self.all_("raid", "Exactly", 1), self.beat, self.all_("wave", "At least" if n == len(r["waves"]) - 1 else "Exactly", n)]
            self.alike([*self.say("raid", to=self.words[f"base_{wave['to']}"], rift=rift), f'Minimap Ping("rift {wave["from"]}")'], soon)
        self.foe([self.playing, self.all_("raid", "Exactly", 0)], [self.set_("raid", "Set To", r["every"]), self.set_("wave", "Add", 1)])
        # 멈춰 선 습격대를 다시 보낸다
        again = [f'Order("{FOE}", "Men", "rift {x["id"]}", "hall {self.target()}", attack)' for x in r["rifts"]] + [f'Order("{FOE}", "Men", "base {b["id"]}", "hall {b["id"]}", attack)' for b in self.bases]
        self.foe([self.all_("drill", "At least", 20)], again)
        off = [b["id"] for b in self.bases if b["id"] != self.target()]
        if off:
            self.foe([self.playing, self.all_("raid", "Exactly", r["every"] // 3), self.beat], [f'Order("{FOE}", "Men", "base {i}", "hall {self.target()}", attack)' for i in off])

    # -- 빈자리를 맡는 컴퓨터 ------------------------------------------------
    def stand_in(self):
        """거점은 지키며 지원군을 보내고, 영웅 자리는 용병이 채운다. stand_in 을 안 적은 역할은 비면 빈 채로 둔다.

        사람이 구역에 들어가면 그 사람 유닛이 있는 곳(lead)으로 따라간다. 없으면 구역 어귀에서 기다린다. 그래서 사람이 아무것도
        안 하면 이기지 않고, 어느 역할이 비어도 앞으로 갈 힘은 남는다.
        """
        allies, tiers, zs = self.d["allies"], len(self.zones) + 1, [z["id"] for z in self.zones]
        few = f'Command("{HELPER}", "Men", At most, {allies["cap"]})'
        pick = lambda rows, t: rows[min(t, len(rows)) - 1]
        tier = lambda t: self.all_("tier", "At least" if t == tiers else "Exactly", t)

        def send(due, unit, count, spot, extra=()):
            for k, z in enumerate(zs, 1):        # 어귀에 끝없이 쌓이면 습격을 다 막아 버려 아무도 안 움직이는 판이 안 끝난다
                self.foe([*due, self.all_("front", "Exactly", k), *extra, f'Bring("{HELPER}", "Men", "rally {z}", At most, {allies["wait"]})'],
                         [f'Create Unit("{HELPER}", "{unit}", {count}, "{spot}")', f'Order("{HELPER}", "{unit}", "{spot}", "rally {z}", attack)'])

        for j, b in enumerate(self.bases, 1):
            if "stand_in" not in b or b["id"] in self.without:
                continue
            p, i, empty = b["stand_in"], b["id"], self.all_(f"base {j}", "Exactly", 0)
            works = f'Command("{HELPER}", "{D.works_of(b)}", At least, 1)'
            self.tick_down(f"guard {j}", f"march {j}", conds=[self.playing])
            for t in range(1, tiers + 1):
                for unit, count in pick(p["guards"], t).items() if p["guards"] else ():
                    self.foe([self.playing, empty, self.all_(f"guard {j}", "Exactly", 0), tier(t), f'Bring("{HELPER}", "{unit}", "base {i}", At most, {count - 1})', works],
                             [f'Create Unit("{HELPER}", "{unit}", 1, "yard {i}")'])
                for unit, count in pick(p["squads"], t).items() if p["squads"] else ():
                    send([self.playing, empty, self.all_(f"march {j}", "Exactly", 0), tier(t), few, works], unit, count, f"muster {i}")
            self.foe([self.playing, self.all_(f"guard {j}", "Exactly", 0)], [self.set_(f"guard {j}", "Set To", p["guard_every"])])
            self.foe([self.playing, self.all_(f"march {j}", "Exactly", 0)], [self.set_(f"march {j}", "Set To", p["every"])])
        rows = D.ranks(self.d)
        if rows and "heroes" not in self.without:
            self.tick_down("hire", conds=[self.playing])
            for t in range(1, tiers + 1):
                unit = pick(rows, t)["unit"]
                for n in range(self.h["seats"]):         # 빈 영웅 자리만큼만
                    for k, z in enumerate(zs, 1):
                        self.foe([self.playing, self.all_("hire", "Exactly", 0), self.all_("heroes", "Exactly", n), tier(t), self.all_("front", "Exactly", k),
                                  f'Command("{HELPER}", "{unit}", At most, {self.h["seats"] - n - 1})'],
                                 [f'Create Unit("{HELPER}", "{unit}", 1, "home")', f'Order("{HELPER}", "{unit}", "home", "rally {z}", attack)'])
            self.foe([self.playing, self.all_("hire", "Exactly", 0)], [self.set_("hire", "Set To", self.h["stand_in"]["every"])])
        for k, z in enumerate(zs, 1):            # 한자리에 멈춰 있지 않게 다시 보낸다
            on, src = [self.playing, self.all_("stop", "Exactly", 1), self.all_("front", "Exactly", k)], [f"{r} {x}" for r in ("zone", "rally") for x in zs]
            for busy, goal in ((self.all_(f"in {k}", "At least", 1), "lead"), (self.all_(f"in {k}", "Exactly", 0), f"rally {z}")):
                self.foe([*on, busy], [f'Order("{HELPER}", "Men", "{s}", "{goal}", attack)' for s in src])
        self.foe([self.all_("stop", "Exactly", 1)], [self.set_("stop", "Set To", 0)])

    # -- 끝 -------------------------------------------------------------
    def ending(self):
        d, finish = self.d, lambda phase: [self.set_("phase", "Set To", phase), self.set_("clock", "Set To", 0)]
        limit = d["win"].get("survive") or next((x["minutes"] for x in d["lose"] if "minutes" in x), None)
        if "clear" in d["win"]:
            self.foe([self.playing, *[self.all_(f"done {self.at[i]}", "At least", 1) for i in d["win"]["clear"]]], finish(WON), keep=False)
        if limit:
            self.foe([self.playing, self.all_("clock", "At least", round(limit * 60))], finish(WON if "survive" in d["win"] else LOST), keep=False)
            for left in [m for m in (30, 20, 10, 5, 1) if m < limit]:
                self.alike(self.say("left", left=left), [self.playing, self.all_("clock", "At least", round((limit - left) * 60))], keep=False)
        for x in d["lose"]:
            if "hall" in x:
                j, b = next((j, b) for j, b in enumerate(self.bases, 1) if b["id"] == x["hall"])
                unit = D.hall(b)                 # 맡은 사람이 나가면 회관이 잠깐 중립이 된다. 부서진 것으로 알지 않게 몇 초를 두고 본다
                self.foe([self.playing, self.beat, *[f'Command("{p}", "{unit}", At most, 0)' for p in [*self.people, HELPER, NEUTRAL]]], [self.set_(f"ruin {j}", "Add", 1)])
                for p in [*self.people, HELPER]:
                    self.foe([self.all_(f"ruin {j}", "At least", 1), f'Command("{p}", "{unit}", At least, 1)'], [self.set_(f"ruin {j}", "Set To", 0)])
                self.foe([self.playing, self.all_(f"ruin {j}", "At least", RUIN)], finish(LOST), keep=False)
            if "heroes" in x:
                self.foe([self.playing, self.beat, self.all_("heroes", "At least", 1), self.all_("up", "Exactly", 0)], [self.set_("rout", "Add", 1)])
                self.foe([self.all_("up", "At least", 1)], [self.set_("rout", "Set To", 0)])
                self.foe([self.playing, self.all_("rout", "At least", 4)], finish(LOST), keep=False)
        for phase, key, act in [(WON, "won", "Victory()")] + [(LOST, "lost", "Defeat()")] * bool(d["lose"]):      # 이길 사람 모두에게 한 바퀴에 준다
            self.alike(self.say(key), [self.all_("phase", "Exactly", phase)], keep=False)
            self.alike([act], [self.all_("phase", "Exactly", phase), self.all_("clock", "At least", 6)], keep=False)


def briefing(design: dict) -> str:
    words = D.names(design)
    acts = [f'\tMission Objectives("{rich(plain(design["text"]["goal"]["choose"], **words))}");']      # 브리핑의 색은 확인하지 못했다
    for line in (rich(x, **words) for x in design["text"]["briefing"]):
        stay = max(5000, 220 * len(re.sub(r"\\x..", "", line)))
        acts += [f'\tText Message("{line}", {stay});', f"\tWait({stay});"]
    return 'Briefing("All players"){\n' + "\n".join(acts) + "\n}\n"
