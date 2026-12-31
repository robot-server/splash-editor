"""설계를 트리거 글로 바꾼다. 여기에는 규칙만 있고 좌표·수치·문장은 모두 설계에서 온다.

자리는 사람 여섯(P1~P6), 빈자리를 맡는 컴퓨터(P7), 적(P8)이다. 사람마다 role 에 맡은 역할을 적는다.
빈 역할은 P7 이 AI 스크립트가 아니라 여기 트리거로 맡는다. 무엇을 하는지 정해져 있어야 검사할 수 있어서다.
"""
from __future__ import annotations

import re

import design as D
import scmap

HELPER, FOE, NEUTRAL = "Player 7", "Player 8", "Player 12"
ME = "Current Player"
CYCLES = 12                 # 1초(Fastest)에 도는 트리거 횟수. 하이퍼 트리거는 2프레임마다 한 바퀴다
TOWN, CAMP, HERO, OUT = 1, 2, 10, 9       # role 값. 영웅은 HERO + 직업 순번(1부터)
CHOOSE, PLAY, WON, LOST = 0, 1, 2, 3      # phase 값
BEATS = 3                   # 사람이 채운 표시가 이만큼 도는 동안 남는다
SWEEP, RUIN = 5, 8          # 나간 사람의 것을 거두는 초, 회관이 없는 채로 이만큼 지나면 진다
SEP = "\n\n//" + "-" * 65 + "//\n\n"
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}      # 게임 안에서 보이는 색

# 사람마다 쓰는 칸과 P8 이 쓰는 칸. 이름마다 맵에 안 나오는 유닛의 죽음 수를 하나 준다.
# MINE 은 본인만 자기 차례에 바꾼다. 남이 봐야 하는 것과 나간 뒤에도 맞아야 하는 것은 SHARED 에 둔다
MINE = ["role", "auto", "fallen", "exile", "heir", "rest", "nag", "end", "loot"]
SHARED = ["phase", "tick", "beat", "wait", "clock", "heads", "stage", "town", "camp", "heroes", "sized", "raid",
          "wave", "guard", "march", "band", "hire", "drill", "stop", "sweep", "ruin"]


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


def words_of(d: dict) -> dict:
    """글에서 쓸 수 있는 이름과 숫자."""
    return {**D.names(d), "gas": d["heroes"]["gas"], "revive": d["heroes"]["revive"]["seconds"], "price": d["heroes"]["revive"]["ore"],
            "exile": d["town"]["exile"], "seconds": d["choose"]["seconds"], "heal": d["inns"]["every"], "seats": d["heroes"]["seats"]}


def allot(design: dict, stats: dict, extra=()) -> dict:
    """변수마다 죽음 수 칸 하나. 맵에 나올 수 있는 유닛은 쓰지 않는다."""
    names = MINE + SHARED + [f"in {k}" for k in range(1, len(design["zones"]) + 1)]
    names += [f"spawn {k}" for k in range(1, len(design["zones"]) + 1)]
    names += [f"class {k}" for k in range(1, len(design["heroes"]["classes"]) + 1)] + ["free 1", "free 2", "free 3", "free 4"]
    names += [f"{v} {i}" for v in ("here", "was") for i in range(1, design["players"] + 1)]
    busy = D.in_play(design) | set(extra)
    rows = sorted(stats.values(), key=lambda r: r["id"])
    pool = [r["name"] for r in rows if r["id"] < 228 and r["name"].startswith(("Zerg ", "Protoss ", "Terran "))
            and not re.search(r"Beacon|Marker|Egg|Cocoon|Scarab|Interceptor|Turret|Mode\)|Mine|Type|Gas", r["name"])
            and r["name"] not in busy]
    pool.sort(key=lambda n: not stats[n]["staredit_group"] & 16)          # 건물부터
    if len(pool) < len(names):
        raise ValueError(f"변수로 쓸 유닛이 모자랍니다({len(names)}개 필요, {len(pool)}개 남음). 나오는 유닛 종류를 줄이세요")
    return dict(zip(names, pool))


class Script:
    def __init__(self, design, stats, extra="", taken=(), cycles=CYCLES, without=()):
        self.d, self.stats, self.extra, self.cycles = design, stats, extra, cycles
        self.without = set(without)              # 시험용: 대행까지 빼 버릴 역할
        self.var = allot(design, stats, taken)
        self.people = [f"Player {i}" for i in range(1, design["players"] + 1)]
        self.zones, self.classes = design["zones"], design["heroes"]["classes"]
        self.t = design["text"]
        self.rooms = ["town", "camp"] + [f"{r} {k}" for r in ("zone", "rally") for k in range(1, len(self.zones) + 1)]
        self.townfolk, self.tribe = D.town_types(design), D.camp_types(design)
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

    @property
    def beat(self):
        """1초에 한 번만 참이다."""
        return self.all_("beat", "Exactly", 1)

    @property
    def playing(self):
        return self.all_("phase", "Exactly", PLAY)

    def say(self, key, group=None, **values):
        text = self.t[key] if group is None else self.t[key][group]
        return f'Display Text Message(Always Display, "{rich(text, **self.words, **values)}")'

    @property
    def words(self):
        return words_of(self.d)

    def add(self, *a, **k):
        self.out.append(trig(*a, **k))

    def give(self, src, dst, types, where="Anywhere"):
        return [f'Give Units to Player("{src}", "{dst}", "{u}", All, "{where}")' for u in types]

    def alike(self, action, conds=(), keep=True):
        """모든 사람에게 같은 일을 한다."""
        self.add(self.people, list(conds), action, keep)

    # -- 전체 ---------------------------------------------------------
    def build(self) -> str:
        self.setup()
        self.choosing()
        self.town()
        self.camp()
        self.relief()
        self.heroes()
        self.inns()
        self.presence()
        self.pulse()
        self.watch()
        self.bosses()
        self.zones_()
        self.raids()
        self.stand_in()
        self.ending()
        if self.extra:
            text = re.sub(r"\{([a-z]+(?: \d+)?)\}", lambda m: self.var.get(m[1], m[0]), self.extra)
            self.out.append(text.strip())
        self.out += scmap.hyper_triggers(FOE)
        return SEP.join(self.out)

    def setup(self):
        d = self.d
        allies = [f'Set Alliance Status("{p}", Allied Victory)' for p in [*self.people, HELPER]]
        self.alike([*allies, f'Set Alliance Status("{FOE}", Enemy)', f'Set Resources("{ME}", Set To, 0, ore and gas)',
                    f'Create Unit("{ME}", "{d["choose"]["unit"]}", 1, "choose")', 'Center View("choose")',
                    f'Leader Board Kills("{plain(self.t["board"], **self.words)}", "Any unit")', "Leaderboard Computer Players(disabled)",
                    f'Set Mission Objectives("{rich(self.t["goal"]["choose"], **self.words)}")', self.say("intro")], keep=False)
        self.add(HELPER, [], [*allies[:-1], f'Set Alliance Status("{FOE}", Enemy)'], keep=False)
        self.add(FOE, [], [f'Set Alliance Status("{p}", Enemy)' for p in [*self.people, HELPER]]
                 + [self.set_("stage", "Set To", 1), self.set_("raid", "Set To", d["raids"]["first"])], keep=False)

    # -- 역할 고르기 ----------------------------------------------------
    def choosing(self):
        d, chooser = self.d, self.d["choose"]["unit"]
        nobody, gone = self.is_(ME, "role", "Exactly", 0), f'Remove Unit At Location("{ME}", "{chooser}", All, "Anywhere")'
        back = f'Move Unit("{ME}", "{chooser}", All, "Anywhere", "choose")'

        def pick(pad, free, acts, order, name):
            on = f'Bring("{ME}", "{chooser}", "{pad}", At least, 1)'
            for how in (on, self.is_(ME, "auto", "Exactly", order)):
                self.alike([gone, self.put(ME, "auto", "Set To", 0), *acts], [nobody, how, *[self.all_(var, "At most", limit - 1) for var, limit in free]])
            for var, limit in free:                  # 자리가 찼으면 까닭을 알리고 돌려보낸다
                self.alike([back, self.say("full", role=name)], [nobody, on, self.all_(var, "At least", limit)])

        for k, c in enumerate(self.classes, 1):
            acts = [self.put(ME, "role", "Set To", HERO + k), self.set_(f"class {k}", "Set To", BEATS), self.set_("heroes", "Add", 1),
                    f'Create Unit("{ME}", "{c["unit"]}", 1, "inn town")', 'Center View("inn town")',
                    f'Set Mission Objectives("{rich(self.t["goal"]["hero"], **self.words, role=c["name"])}")', self.say("picked", c["id"])]
            pick(f"pad {c['id']}", [(f"class {k}", 1), ("heroes", d["heroes"]["seats"])],
                 acts, k, c["name"])
        town, camp = d["town"], d["camp"]
        n = len(self.classes)
        pick("pad town", [("town", 1)],
             [self.put(ME, "role", "Set To", TOWN), self.set_("town", "Set To", BEATS), *self.give(HELPER, ME, self.townfolk),
              f'Create Unit("{ME}", "{town["leader"]["unit"]}", 1, "hall")', f'Set Resources("{ME}", Set To, {town["ore"]}, ore)',
              f'Set Resources("{ME}", Set To, {town["gas"]}, gas)', 'Center View("hall")',
              f'Set Mission Objectives("{rich(self.t["goal"]["town"], **self.words)}")', self.say("picked", "town")], n + 1, self.words["town"])
        pick("pad camp", [("camp", 1)],
             [self.put(ME, "role", "Set To", CAMP), self.set_("camp", "Set To", BEATS), *self.give(HELPER, ME, self.tribe),
              f'Create Unit("{ME}", "{camp["chief"]["unit"]}", 1, "tent")', f'Set Resources("{ME}", Set To, {camp["ore"]}, ore)',
              'Center View("tent")', f'Set Mission Objectives("{rich(self.t["goal"]["camp"], **self.words)}")',
              self.say("picked", "camp")], n + 2, self.words["camp"])
        # 시간이 지나도 안 고르면 빈 역할을 차례로 대 본다. 자리를 비운 사람 하나 때문에 멈추지 않게 한다.
        # auto 가 k 인 동안 k 번째 역할의 비콘을 밟은 것으로 친다(위의 트리거). 찼으면 1초 뒤 다음 역할로 간다
        trying = [nobody, self.is_(ME, "auto", "At least", 1), self.beat]
        self.alike([self.put(ME, "auto", "Add", 1)], trying)
        self.alike([self.put(ME, "auto", "Set To", 1)], [nobody, self.is_(ME, "auto", "At least", n + 3)])
        self.alike([self.put(ME, "auto", "Set To", 1)], [nobody, self.is_(ME, "auto", "Exactly", 0),
                                                         self.all_("clock", "At least", d["choose"]["seconds"])])

    # -- 마을 -----------------------------------------------------------
    def bounty(self, role, pay):
        """잡은 점수를 돈으로 바꾼다. 한 번에 한 묶음씩이라 여러 마리를 한꺼번에 잡아도 안 샌다."""
        self.alike([f'Set Score("{ME}", Subtract, {pay["score"]}, Kills)', f'Set Resources("{ME}", Add, {pay["ore"]}, ore)'],
                   [self.is_(ME, "role", "Exactly", role), f'Score("{ME}", Kills, At least, {pay["score"]})'])

    def town(self):
        town, mine = self.d["town"], self.is_(ME, "role", "Exactly", TOWN)
        lead = town["leader"]["unit"]
        self.bounty(TOWN, town["bounty"])
        # 촌장이 죽으면 컴퓨터가 잠시 마을을 맡는다
        self.alike([self.put(ME, "exile", "Set To", town["exile"] + 1), *self.give(ME, HELPER, self.townfolk), self.say("exile")],
                   [mine, self.playing, self.is_(ME, "exile", "Exactly", 0), f'Command("{ME}", "{lead}", At most, 0)'])
        self.alike([self.put(ME, "exile", "Subtract", 1)], [mine, self.is_(ME, "exile", "At least", 2), self.beat])
        self.alike([self.put(ME, "exile", "Set To", 0), f'Create Unit("{ME}", "{lead}", 1, "hall")', *self.give(HELPER, ME, self.townfolk),
                    f'Create Unit("{ME}", "{D.TOWNS[town["kit"]]["worker"]}", 2, "hall")', 'Center View("hall")', self.say("returned")],
                   [mine, self.is_(ME, "exile", "Exactly", 1)])

    # -- 야만족 ---------------------------------------------------------
    def camp(self):
        camp, mine = self.d["camp"], self.is_(ME, "role", "Exactly", CAMP)
        chief, heir = camp["chief"]["unit"], camp["heir"]["unit"]
        self.bounty(CAMP, camp["bounty"])
        # 약탈: 전사들이 지금 싸우는 구역에 들어가 있는 동안 돈이 들어온다. 잡는 것만으로는 막타를 뺏겨 돈줄이 마른다
        loot = camp["plunder"]
        for k in range(1, len(self.zones) + 1):
            self.alike([self.put(ME, "loot", "Add", 1)], [mine, self.playing, self.beat, self.all_("stage", "Exactly", k),
                                                          f'Bring("{ME}", "Men", "zone {k}", At least, {loot["men"]})'])
        self.alike([self.put(ME, "loot", "Set To", 0), f'Set Resources("{ME}", Add, {loot["ore"]}, ore)'], [mine, self.is_(ME, "loot", "At least", loot["every"])])
        self.alike([self.put(ME, "heir", "Set To", 1), f'Create Unit("{ME}", "{heir}", 1, "tent")', 'Center View("tent")', self.say("heir")],
                   [mine, self.is_(ME, "heir", "Exactly", 0), f'Command("{ME}", "{chief}", At most, 0)'])
        self.alike([self.put(ME, "role", "Set To", OUT), self.put(ME, "end", "Set To", 6), *self.give(ME, HELPER, self.tribe), self.say("deposed")],
                   [mine, self.playing, self.is_(ME, "heir", "Exactly", 1), f'Command("{ME}", "{heir}", At most, 0)'])
        self.alike([self.put(ME, "end", "Subtract", 1)], [self.is_(ME, "end", "At least", 2), self.beat])
        self.alike(["Defeat()"], [self.is_(ME, "role", "Exactly", OUT), self.is_(ME, "end", "Exactly", 1)], keep=False)

    def relief(self):
        """돈줄이 끊겨 영영 막히지 않게 한다. 전사가 거의 없으면 한 명, 일꾼이 하나도 없으면 하나가 온다."""
        town, camp = self.d["town"], self.d["camp"]
        first, worker = next(iter(camp["warriors"])), D.TOWNS[town["kit"]]["worker"]
        due = [self.playing, self.all_("drill", "At least", 20)]
        self.alike([f'Create Unit("{ME}", "{first}", 1, "tent")'],
                   # "Men" 으로 세면 오버로드까지 들어가 전사가 다 죽어도 안 온다
                   [*due, self.is_(ME, "role", "Exactly", CAMP), *[f'Command("{ME}", "{u}", At most, {camp["relief"]})' for u in camp["warriors"]]])
        self.alike([f'Create Unit("{ME}", "{worker}", 1, "hall")'],
                   [*due, self.is_(ME, "role", "Exactly", TOWN), self.is_(ME, "exile", "Exactly", 0), f'Command("{ME}", "{worker}", At most, 1)'])

    # -- 영웅 -----------------------------------------------------------
    def heroes(self):
        h, rev = self.d["heroes"], self.d["heroes"]["revive"]
        for k, c in enumerate(self.classes, 1):
            me, unit, lab = self.is_(ME, "role", "Exactly", HERO + k), c["unit"], f"lab {c['id']}"
            labs = D.lab_gifts(self.stats, c)
            # 강화소에 서 있는 동안만 건물을 받는다
            self.alike(self.give(HELPER, ME, labs, lab), [me, f'Bring("{ME}", "{unit}", "{lab}", At least, 1)'])
            self.alike(self.give(ME, HELPER, labs, lab), [me, f'Bring("{ME}", "{unit}", "{lab}", At most, 0)'])
            self.alike([self.put(ME, "fallen", "Set To", rev["seconds"] + 1), self.say("fallen")],
                       [me, self.is_(ME, "fallen", "Exactly", 0), f'Command("{ME}", "{unit}", At most, 0)'])
            # 마을을 맡은 사람이 있으면 그 사람 돈이 든다. 컴퓨터가 맡은 마을은 그냥 살려 준다
            back = [f'Create Unit("{ME}", "{unit}", 1, "inn town")', self.put(ME, "fallen", "Set To", 0), 'Center View("inn town")', self.say("back")]
            ready = [me, self.is_(ME, "fallen", "Exactly", 1)]
            self.alike(back, [*ready, self.all_("town", "Exactly", 0)])
            for i, p in enumerate(self.people, 1):
                self.alike([f'Set Resources("{p}", Subtract, {rev["ore"]}, ore)', *back],
                           [*ready, self.all_("town", "At least", 1), self.all_(f"here {i}", "At least", 1), self.is_(p, "role", "Exactly", TOWN),
                            f'Accumulate("{p}", At least, {rev["ore"]}, ore)'])
            self.alike([self.put(ME, "nag", "Set To", 15), self.say("poor")],
                       [*ready, self.all_("town", "At least", 1), self.is_(ME, "nag", "Exactly", 0)])
        hero = self.is_(ME, "role", "At least", HERO)
        self.alike([self.put(ME, "fallen", "Subtract", 1)], [self.is_(ME, "fallen", "At least", 2), self.beat])
        self.alike([self.put(ME, "nag", "Subtract", 1)], [self.is_(ME, "nag", "At least", 1), self.beat])
        self.alike([f'Set Score("{ME}", Subtract, {h["score"]}, Kills)', f'Set Resources("{ME}", Add, {h["gas"]}, gas)'],
                   [hero, f'Score("{ME}", Kills, At least, {h["score"]})'])
        for f in h["friends"]:
            self.alike([f'Create Unit("{ME}", "{f["unit"]}", {f["count"]}, "inn town")',
                        self.say("friend", kills=f["kills"], friend=self.words[D.slug(f["unit"])], count=f["count"])],
                       [hero, f'Kill("{ME}", "Any unit", At least, {f["kills"]})'], keep=False)
        # 마을 돈이 모자라 못 일어나는 영웅이 있으면 마을을 맡은 사람에게 알린다
        for i, p in enumerate(self.people, 1):
            self.alike([self.put(ME, "nag", "Set To", 15), self.say("owed")],
                       [self.is_(ME, "role", "Exactly", TOWN), self.is_(ME, "nag", "Exactly", 0), self.all_(f"here {i}", "At least", 1), self.is_(p, "fallen", "Exactly", 1)])

    # -- 여관: 남의 여관에서만 낫는다 --------------------------------------
    def inns(self):
        for key, own in (("town", TOWN), ("camp", CAMP)):
            for role in ([self.is_(ME, "role", "Exactly", CAMP if own == TOWN else TOWN)], [self.is_(ME, "role", "At least", HERO)]):
                self.alike([f'Modify Unit {what}("{ME}", "Men", 100, 0, "inn {key}")' for what in ("Hit Points", "Shield Points", "Energy")]
                           + [self.put(ME, "rest", "Set To", self.d["inns"]["every"])],
                           [*role, self.is_(ME, "rest", "Exactly", 0), f'Bring("{ME}", "Men", "inn {key}", At least, 1)'])
                # 알림은 처음 한 번만. 여관 앞에서 싸우거나 기다릴 때 글이 화면을 덮지 않게 한다
                self.alike([self.say("inn", key)], [*role, self.all_("clock", "At least", 60), f'Bring("{ME}", "Men", "inn {key}", At least, 1)'], keep=False)
        self.alike([self.put(ME, "rest", "Subtract", 1)], [self.is_(ME, "rest", "At least", 1), self.beat])

    # -- 누가 있고 누가 나갔나 ---------------------------------------------
    def presence(self):
        """누가 있는지는 모두 P8 칸에 적는다.

        게임은 빈 자리, 나간 자리, 진 자리, P9~P12 의 죽음 수를 바꾸라는 말을 조용히 무시한다. 표시를 사람 칸에 두면
        나간 사람이 영영 있는 것으로 남는다. 그래서 사람은 자기 차례마다 P8 칸을 3으로 채우고, P8 이 하나씩 뺀다.
        0 이 되면 처음부터 없거나 나간 것이다. 자리 번호는 가리지 않아 혼자 P3 에 앉아도 된다.
        """
        role = lambda n: self.is_(ME, "role", "Exactly", n)
        for i, p in enumerate(self.people, 1):
            self.add(p, [], [self.set_(f"here {i}", "Set To", BEATS), self.set_(f"was {i}", "Set To", 1)])
        self.alike([self.set_("wait", "Set To", BEATS)], [role(0)])
        self.alike([self.set_("town", "Set To", BEATS)], [role(TOWN), self.is_(ME, "exile", "Exactly", 0)])
        self.alike([self.set_("camp", "Set To", BEATS)], [role(CAMP)])
        for k in range(1, len(self.classes) + 1):
            self.alike([self.set_(f"class {k}", "Set To", BEATS)], [role(HERO + k)])
        for k in range(1, len(self.zones) + 1):
            self.alike([self.set_(f"in {k}", "Set To", BEATS), f'Move Location("{ME}", "Men", "zone {k}", "lead")'],
                       [self.playing, self.all_("stage", "Exactly", k), f'Bring("{ME}", "Men", "zone {k}", At least, 1)'])
            self.add(FOE, [self.all_(f"in {k}", "At least", 1)], [self.set_(f"in {k}", "Subtract", 1)])
        self.add(FOE, [], [self.set_(v, "Set To", 0) for v in ("heads", "heroes")])
        for v in ("wait", "town", "camp"):
            self.add(FOE, [self.all_(v, "At least", 1)], [self.set_(v, "Subtract", 1)])
        for k in range(1, len(self.classes) + 1):
            self.add(FOE, [self.all_(f"class {k}", "At least", 1)], [self.set_(f"class {k}", "Subtract", 1), self.set_("heroes", "Add", 1)])
        # 나간 사람의 것은 중립(P12)이 된다. 바로 바뀌지 않을 수도 있어 몇 초 동안 거두고, 그 자리에 남는 경우도 거둔다
        labs = sorted({u for c in self.classes for u in D.lab_gifts(self.stats, c)})
        heroes = [c["unit"] for c in self.classes]
        movable = sorted({*self.townfolk, *self.tribe, *labs})
        for i, p in enumerate(self.people, 1):
            self.add(FOE, [self.all_(f"here {i}", "At least", 1)], [self.set_(f"here {i}", "Subtract", 1), self.set_("heads", "Add", 1)])
            self.add(FOE, [self.all_(f"here {i}", "Exactly", 0), self.all_(f"was {i}", "Exactly", 1)],
                     [self.set_(f"was {i}", "Set To", 0), self.set_("sweep", "Set To", SWEEP * self.cycles), *self.give(p, HELPER, movable + heroes)])
        sweep = self.all_("sweep", "At least", 1)
        self.add(FOE, [sweep], [self.set_("sweep", "Subtract", 1), *self.give(NEUTRAL, HELPER, movable)])
        for unit in heroes:                      # 고르는 방에 세워 둔 같은 영웅은 건드리지 않게 방마다 거둔다. 중립은 지울 수 없어 P7 에 넘겨 지운다
            self.add(FOE, [sweep], [x for w in self.rooms for x in self.give(NEUTRAL, HELPER, [unit], w)]
                     + [f'Remove Unit At Location("{HELPER}", "{unit}", All, "Anywhere")'])

    # -- 시계 -----------------------------------------------------------
    def pulse(self):
        self.add(FOE, [], [self.set_("beat", "Set To", 0), self.set_("tick", "Add", 1)])
        self.add(FOE, [self.all_("tick", "At least", self.cycles)], [self.set_("tick", "Set To", 0), self.set_("beat", "Set To", 1), self.set_("clock", "Add", 1)])
        self.add(FOE, [self.all_("phase", "Exactly", CHOOSE), self.all_("wait", "Exactly", 0), self.all_("clock", "At least", 3),
                       self.all_("heads", "At least", 1)], [self.set_("phase", "Set To", PLAY)], keep=False)
        self.alike([self.say("begin")], [self.playing], keep=False)

    # -- 구역 -----------------------------------------------------------
    def watch(self):
        """우두머리가 죽으면 다음 구역의 문이 열린다. 마지막 우두머리는 승리다."""
        reward = self.d["reward"]
        for k, z in enumerate(self.zones[:-1], 1):
            dead = f'Deaths("{FOE}", "{z["boss"]["unit"]}", At least, 1)'
            gate = z["gate"]["unit"]
            for who, res, amount in ((TOWN, "ore", reward["ore"]), (CAMP, "ore", reward["ore"]), (None, "gas", reward["gas"])):
                role = self.is_(ME, "role", "Exactly", who) if who else self.is_(ME, "role", "At least", HERO)
                self.alike([f'Set Resources("{ME}", Add, {amount}, {res})'], [dead, role], keep=False)
            self.alike([self.say("opened", z["id"]), f'Minimap Ping("gate {k}")'], [dead], keep=False)
            self.add(FOE, [dead], [self.set_("stage", "Set To", k + 1), f'Set Invincibility("{FOE}", "{gate}", "gate {k}", disabled)',
                                   f'Kill Unit At Location("{FOE}", "{gate}", All, "gate {k}")'], keep=False)
        for k, z in enumerate(self.zones, 1):
            self.alike([self.say("enter", z["id"])], [self.playing, f'Bring("{ME}", "Men", "zone {k}", At least, 1)'], keep=False)

    def bosses(self):
        """시작할 때 사람 수에 맞춰 우두머리의 체력을 깎아 둔다. 컴퓨터가 맡은 자리는 사람만큼 세지 않다."""
        for heads, share in enumerate(self.d["boss_share"], 1):
            if share < 100:
                self.add(FOE, [self.playing, self.all_("sized", "Exactly", 0), self.all_("heads", "Exactly", heads)],
                         [f'Modify Unit {what}("{FOE}", "{z["boss"]["unit"]}", {share}, 0, "zone {k}")' for k, z in enumerate(self.zones, 1)
                          for what in ("Hit Points", "Shield Points")], keep=False)
        self.add(FOE, [self.playing], [self.set_("sized", "Set To", 1)], keep=False)

    def by_heads(self, conds, group, make):
        """사람 수마다 마릿수가 다르면 나누고, 같으면 하나로 합친다."""
        rows = {}
        for heads in range(1, self.d["players"] + 1):
            rows.setdefault(tuple((u, D.crowd(self.d, n, heads)) for u, n in group), []).append(heads)
        for counts, heads in rows.items():
            self.add(FOE, [*conds, self.all_("heads", "At least", heads[0]), self.all_("heads", "At most", heads[-1])], make(counts))

    def zones_(self):
        for k, z in enumerate(self.zones, 1):
            clock, here = f"spawn {k}", [self.playing, self.all_(f"in {k}", "At least", 1), self.all_("stage", "Exactly", k)]
            self.add(FOE, [self.beat, self.all_(clock, "At least", 1)], [self.set_(clock, "Subtract", 1)])
            room = f'Bring("{FOE}", "Men", "zone {k}", At most, {z["cap"]})'
            spots = z["spawns"] if isinstance(z["spawns"], int) else len(z["spawns"])
            # 자리마다 다른 무리가 나와 순찰한다
            for n in range(1, spots + 1):
                group = [(self.d["foes"][f]["unit"], c) for f, c in z["packs"][(n - 1) % len(z["packs"])].items()]
                self.by_heads([*here, self.all_(clock, "Exactly", 0), room], group,
                              lambda counts, n=n: [f'Create Unit("{FOE}", "{u}", {c}, "nest {k} {n}")' for u, c in counts]
                              + [f'Order("{FOE}", "Men", "nest {k} {n}", "nest {k} {n % spots + 1}", patrol)'])
            self.add(FOE, [*here, self.all_(clock, "Exactly", 0)], [self.set_(clock, "Set To", z["every"])])

    # -- 습격 -----------------------------------------------------------
    def raids(self):
        r = self.d["raids"]
        self.add(FOE, [self.beat, self.playing, self.all_("raid", "At least", 1)], [self.set_("raid", "Subtract", 1)])
        for n, wave in enumerate(r["waves"]):
            last = n == len(r["waves"]) - 1
            due = [self.playing, self.all_("raid", "Exactly", 0), self.all_("wave", "At least" if last else "Exactly", n)]
            goal = "hall" if wave["to"] == "town" else "tent"
            self.by_heads(due, [(self.d["foes"][f]["unit"], c) for f, c in wave["foes"].items()],
                          lambda counts: [f'Create Unit("{FOE}", "{u}", {c}, "rift")' for u, c in counts]
                          + [f'Order("{FOE}", "Men", "rift", "{goal}", attack)'])
        self.alike([self.say("raid")], [self.playing, self.all_("raid", "Exactly", 1), self.beat])
        self.add(FOE, [self.playing, self.all_("raid", "Exactly", 0)], [self.set_("raid", "Set To", r["every"]), self.set_("wave", "Add", 1)])
        # 우두머리가 쫓아 나갔으면 제자리로 부른다. 마을까지 따라오면 놀이가 무너진다
        for k, z in enumerate(self.zones, 1):
            boss = z["boss"]["unit"]
            self.add(FOE, [self.all_("drill", "Exactly", 10), f'Command("{FOE}", "{boss}", At least, 1)', f'Bring("{FOE}", "{boss}", "zone {k}", At most, 0)'],
                     [f'Order("{FOE}", "{boss}", "Anywhere", "boss {k}", move)'])
        # 멈춰 선 습격대를 다시 보낸다
        self.add(FOE, [self.all_("drill", "At least", 20)], [self.set_("drill", "Set To", 0)])
        self.add(FOE, [self.beat, self.playing], [self.set_("drill", "Add", 1)])
        self.add(FOE, [self.all_("drill", "At least", 20)],
                 [f'Order("{FOE}", "Men", "rift", "hall", attack)', f'Order("{FOE}", "Men", "town", "hall", attack)',
                  f'Order("{FOE}", "Men", "camp", "tent", attack)', self.set_("stop", "Set To", 1)])
        self.add(FOE, [self.playing, self.all_("raid", "Exactly", 30), self.beat], [f'Order("{FOE}", "Men", "camp", "hall", attack)'])

    # -- 빈자리를 맡는 컴퓨터 ------------------------------------------------
    def stand_in(self):
        """마을은 지키며 지원군을 보내고, 야만족은 전사를 보내고, 영웅 자리는 용병이 채운다.

        사람이 그 구역에 들어가면 그 사람 유닛이 있는 곳(lead)으로 따라간다. 없으면 구역 어귀에서 기다린다.
        그래서 사람이 아무것도 안 하면 이기지 않고, 어느 역할이 비어도 앞으로 갈 힘은 남는다.
        """
        p, d = self.d["stand_in"], self.d
        few = f'Command("{HELPER}", "Men", At most, {p["cap"]})'
        # 처음 있는 뽑는 건물이 무너지면 더 나오지 않는다
        works = lambda side: f'Command("{HELPER}", "{D.first_works(d, side)}", At least, 1)'
        for clock in ("guard", "march", "band", "hire"):
            self.add(FOE, [self.beat, self.playing, self.all_(clock, "At least", 1)], [self.set_(clock, "Subtract", 1)])
        no_town, no_camp = self.all_("town", "Exactly", 0), self.all_("camp", "Exactly", 0)
        for k in range(1, len(self.zones) + 1) if "town" not in self.without else ():
            for unit, count in p["town"]["guards"][min(k, len(p["town"]["guards"])) - 1].items():
                self.add(FOE, [self.playing, no_town, self.all_("guard", "Exactly", 0), self.all_("stage", "Exactly", k),
                               f'Bring("{HELPER}", "{unit}", "town", At most, {count - 1})', works("town")],
                         [f'Create Unit("{HELPER}", "{unit}", 1, "yard")'])
        self.add(FOE, [self.playing, self.all_("guard", "Exactly", 0)], [self.set_("guard", "Set To", p["town"]["guard_every"])])
        for clock, empty, side, spot in (("march", no_town, "town", "muster town"), ("band", no_camp, "camp", "muster camp")):
            for k in range(1, len(self.zones) + 1) if side not in self.without else ():
                squad = p[side]["squads"][min(k, len(p[side]["squads"])) - 1]
                for unit, count in squad.items():
                    # 어귀에 끝없이 쌓이면 습격을 다 막아 버려 아무도 안 움직이는 판이 안 끝난다
                    self.add(FOE, [self.playing, empty, self.all_(clock, "Exactly", 0), self.all_("stage", "Exactly", k), few,
                                   f'Bring("{HELPER}", "Men", "rally {k}", At most, {p["wait"]})',
                                   works(side)],
                             [f'Create Unit("{HELPER}", "{unit}", {count}, "{spot}")',
                              f'Order("{HELPER}", "{unit}", "{spot}", "rally {k}", attack)'])
            self.add(FOE, [self.playing, self.all_(clock, "Exactly", 0)], [self.set_(clock, "Set To", p[side]["every"])])
        # 용병: 빈 영웅 자리만큼만. 단계가 오르면 더 센 용병이 온다
        seats = d["heroes"]["seats"]
        for k in range(1, len(self.zones) + 1) if "hero" not in self.without else ():
            unit = p["hero"]["ranks"][min(k, len(p["hero"]["ranks"])) - 1]["unit"]
            for n in range(seats):
                self.add(FOE, [self.playing, self.all_("hire", "Exactly", 0), self.all_("heroes", "Exactly", n), self.all_("stage", "Exactly", k),
                               f'Command("{HELPER}", "{unit}", At most, {seats - n - 1})'],
                         [f'Create Unit("{HELPER}", "{unit}", 1, "inn town")', f'Order("{HELPER}", "{unit}", "inn town", "rally {k}", attack)'])
        self.add(FOE, [self.playing, self.all_("hire", "Exactly", 0)], [self.set_("hire", "Set To", p["hero"]["every"])])
        # 한자리에 멈춰 있지 않게 다시 보낸다
        for k in range(1, len(self.zones) + 1):
            on = [self.playing, self.all_("stop", "Exactly", 1), self.all_("stage", "Exactly", k)]
            from_ = [f"zone {j}" for j in range(1, k + 1)] + [f"rally {j}" for j in range(1, k + 1)]
            for busy, goal in ((self.all_(f"in {k}", "At least", 1), "lead"), (self.all_(f"in {k}", "Exactly", 0), f"rally {k}")):
                self.add(FOE, [*on, busy], [f'Order("{HELPER}", "Men", "{src}", "{goal}", attack)' for src in from_])
        self.add(FOE, [self.all_("stop", "Exactly", 1)], [self.set_("stop", "Set To", 0)])

    # -- 끝 -------------------------------------------------------------
    def ending(self):
        hall = D.TOWNS[self.d["town"]["kit"]]["hall"]
        self.add(FOE, [self.playing, f'Deaths("{FOE}", "{self.zones[-1]["boss"]["unit"]}", At least, 1)'],
                 [self.set_("phase", "Set To", WON), self.set_("clock", "Set To", 0)], keep=False)
        # 마을을 맡은 사람이 나가면 회관이 잠깐 중립이 된다. 그것을 부서진 것으로 알지 않게 몇 초를 두고 본다
        none = [f'Command("{p}", "{hall}", At most, 0)' for p in [*self.people, HELPER, NEUTRAL]]
        self.add(FOE, [self.playing, self.beat, *none], [self.set_("ruin", "Add", 1)])
        for p in [*self.people, HELPER]:
            self.add(FOE, [self.all_("ruin", "At least", 1), f'Command("{p}", "{hall}", At least, 1)'], [self.set_("ruin", "Set To", 0)])
        self.add(FOE, [self.playing, self.all_("ruin", "At least", RUIN)], [self.set_("phase", "Set To", LOST), self.set_("clock", "Set To", 0)], keep=False)
        for phase, key, act in ((WON, "won", "Victory()"), (LOST, "lost", "Defeat()")):
            self.alike([self.say(key)], [self.all_("phase", "Exactly", phase)], keep=False)
            self.alike([act], [self.all_("phase", "Exactly", phase), self.all_("clock", "At least", 6)], keep=False)


def briefing(design: dict) -> str:
    words = words_of(design)
    lines = [rich(x, **words) for x in design["text"]["briefing"]]
    acts = [f'\tMission Objectives("{rich(plain(design["text"]["goal"]["choose"], **words))}");']      # 브리핑의 색은 확인하지 못했다
    for line in lines:
        stay = max(5000, 220 * len(re.sub(r"\\x..", "", line)))
        acts += [f'\tText Message("{line}", {stay});', f"\tWait({stay});"]
    return 'Briefing("All players"){\n' + "\n".join(acts) + "\n}\n"
