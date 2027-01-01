"""한 판의 규칙을 트리거로 옮긴다. 값과 자리는 모두 설계에서 온다.

사람마다 상태가 있다: 고르기(CHOOSE) -> 지도(FIELD) <-> 싸움터(BATTLE) -> 마지막 싸움(LAST) -> 쓰러짐(OUT).
싸움터는 여럿일 수 있고, 사람마다 지금 있는 싸움터의 번호를 my where 에 적는다. 보스가 있는 싸움터는 our busy 가 1 이다.
값은 이 맵에 나오지 않는 건물의 죽음 수에 적는다. 표식을 맡아 두는 쪽은 KEEP, 적은 FOE 다.
게임은 빈자리와 나간 사람 칸의 값을 바꾸는 액션을 무시한다. 그래서 접속 표시(here)와 표식을 맡겼는지(held)는
적 컴퓨터 칸에 사람마다 따로 두고, 사람 칸의 값(state 따위)은 here 가 살아 있을 때만 믿는다.
"""
from __future__ import annotations

import re

import design as D
import scmap
from design import CALLS, FOE, KEEP

SYS, HOLD = f"Player {FOE}", f"Player {KEEP}"
ME = "Current Player"
CPS = 12                      # 하이퍼 트리거에서 1초에 도는 바퀴 수(Fastest 어림값)
CHOOSE, FIELD, BATTLE, LAST, OUT = 1, 2, 3, 4, 5      # state (0 은 빈자리)
PLAY, GATHER, END, WON, LOST = 0, 1, 2, 3, 4          # phase
READ = 7                      # 승패 글을 읽는 초
CALM = 3                      # 싸움이 끝나고 다시 부딪치지 않는 초
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 건물만 고르고, 나타나면 건너뛴다
POOL = ["Terran Comsat Station", "Terran Nuclear Silo", "Terran Refinery", "Terran Control Tower", "Terran Covert Ops",
        "Terran Physics Lab", "Terran Machine Shop", "Ion Cannon", "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal",
        "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Ultralisk Cavern", "Zerg Extractor", "Protoss Assimilator",
        "Protoss Observatory", "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Protoss Shield Battery",
        "Protoss Fleet Beacon", "Protoss Stargate", "Protoss Citadel of Adun", "Protoss Robotics Facility",
        "Infested Command Center", "Zerg Cerebrate", "Protoss Temple", "Xel'Naga Temple", "Warp Gate", "Psi Disrupter",
        "Power Generator", "Overmind Cocoon", "Zerg Spire", "Zerg Defiler Mound", "Zerg Hydralisk Den",
        "Zerg Spawning Pool", "Zerg Hatchery", "Protoss Templar Archives", "Protoss Cybernetics Core", "Protoss Gateway",
        "Protoss Nexus", "Terran Science Facility", "Terran Starport", "Terran Factory", "Terran Academy",
        "Terran Missile Turret", "Terran Bunker", "Terran Barracks", "Terran Supply Depot", "Terran Command Center"]
PARTICLES = {"이": ("이", "가"), "을": ("을", "를"), "은": ("은", "는"), "과": ("과", "와"), "으로": ("으로", "로")}


# --- 글 ---

def fill(text: str, **values) -> str:
    """{이름} 을 채운다. {이름|이} 는 받침을 보고 조사까지 붙인다."""
    def put(m):
        if m[1] not in values:
            raise ValueError(f"글에 모르는 값 {{{m[1]}}} 가 있습니다. 쓸 수 있는 것: {', '.join(sorted(values))}")
        word, pair = str(values[m[1]]), PARTICLES.get(m[2])
        if not pair:
            return word
        last = re.sub(r"[^가-힣0-9A-Za-z]", "", word)[-1:]
        code = ord(last) - 0xAC00 if last else -1
        tail = code % 28 if 0 <= code < 11172 else {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(last, 0)
        return word + (pair[0] if tail and not (m[2] == "으로" and tail == 8) else pair[1])
    return re.sub(r"\{(\w+)(?:\|(\w+))?\}", put, text)


def common(design: dict) -> dict:
    """어느 글에서나 쓸 수 있는 값."""
    t, final, lose = design["text"], design.get("final"), design.get("lose", {})
    names = t["names"]
    out = {"home": names["home"], "token": names["token"], "lab": names["lab"], "villages": len(design["villages"]),
           "lose_exp": design["fall"]["exp"], "party": design["party"]["size"], "players": design["players"], "copies": D.copies(design)}
    if final:
        out.update(portal=names["portal"], boss_level=final["level"], last=", ".join(t["foes"]["last"]))
        out.update({"seconds": final["gather"]} if final.get("gather") else {})
    stats, gold = D.unit_stats(), D.purse(design)
    if D.skies(design, stats):
        out["air"] = ", ".join(t["classes"][k]["names"][0] for k in D.shooters(design, stats))
    if gold:
        out.update(kill=gold["kill"], most=gold["most"])
    if lose.get("clock"):
        out["clock"] = lose["clock"]
    if lose.get("falls"):
        out["falls"] = lose["falls"]
    for k, up in reversed(list(enumerate(design["promote"], 1))):      # 둘째 승급부터는 이름 뒤에 번호가 붙는다
        tail = str(k) if k > 1 else ""
        out.update({f"need_exp{tail}": up["exp"], f"need_gold{tail}": up["gold"], f"town{tail}": t["places"][up["village"]]["name"]})
    return out


def shop_words(design: dict, key: str) -> dict:
    s = design["options"][key]
    return {**common(design), key: s["name"], "price": s["price"], "max": s.get("max"), "points": s.get("points"), "shop": design["text"]["places"][s["village"]]["name"]}


def stores(design: dict) -> list[str]:
    return [k for k in D.SHOPS if k in design.get("options", {})]


def goal_text(design: dict) -> str:
    return "\n".join([fill(design["text"]["goal"], **common(design))]
                     + [fill(design["options"][k]["text"]["shop"], **shop_words(design, k)) for k in stores(design)])


def shops(design: dict) -> list[tuple[str, int, str]]:
    """돈을 쓰는 비콘마다 (로케이션, 값, 옆에 놓을 값 표시의 이름)."""
    out = []
    for n, up in enumerate(design["promote"], 1):
        shown = fill(design["text"]["names"]["cost"], **{**common(design), "need_exp": up["exp"], "need_gold": up["gold"]})
        out += [(f"promote {n} {order}", up["gold"], shown) for order in D.orders(design)]
    return out + [(k, design["options"][k]["price"], fill(design["options"][k]["text"]["cost"], **shop_words(design, k))) for k in stores(design)]


def group_text(design: dict, group) -> str:
    return ", ".join(f"{D.shown(design, k)} {n}" for k, n in group)


def esc(text: str) -> str:
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\\r\\n")
        elif ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 32:
            out.append(f"\\x{ord(ch):02X}")
        else:
            out.append(ch)
    return "".join(out)


# --- 값을 적는 칸 ---

def folk(design: dict) -> str:
    return D.folk_unit(design)


def play_units(design: dict, stats: dict) -> set[str]:
    out = {s["unit"] for _, s in D.fighters(design)} | set(D.yard_of(design, stats))
    out |= {"Start Location", design.get("gate_unit"), design["token"], folk(design)}
    return out | {row[0] for h in [design["home"], *design["villages"]] for row in h["houses"]}


def packs(design: dict):
    """(번호, 지역, 돌아다니는 무리). 번호는 1부터이고 사람마다 '지금 싸우는 무리' 로 적는다."""
    rows = [(z, p) for z in design["zones"] for p in z["packs"]]
    return [(n, z, p) for n, (z, p) in enumerate(rows, 1)]


def slots(design: dict, stats: dict, taken=()) -> dict[str, str]:
    """값 이름 -> 죽음 수를 빌려 쓰는 유닛. 남는 칸은 더 얹을 때 쓴다."""
    people = ["state", *D.orders(design), "points", "save", "pack", "age", "calm", "rest", "told", "drawn", "charm", "where", "down"]
    people += [f"kind {k}" for k in range(1, len(D.kinds(design, stats)) + 1)]
    ours = ["phase", "tick", "second", "boss", "sized", "crew", "saved", "wait", "final", "alive", "end", "round", "falls", "trick", "leap", "turn", "risen"]
    ours += [f"{k} {a}" for a in design["arenas"] for k in ("fighters", "busy")] + [f"saved {v['id']}" for v in design["villages"]]
    ours += [f"{k} {i}" for i in range(1, design["players"] + 1) for k in ("here", "held")]
    free = [u for u in POOL if u not in play_units(design, stats) | set(taken)]
    # 사람 칸과 적 칸은 같은 유닛을 써도 주인이 달라 섞이지 않는다
    over = max(len(ours), len(people)) - len(free)
    if over > 0:
        raise ValueError(f"값을 적을 칸이 {over}개 모자랍니다. 싸움터나 마을을 줄이거나 houses 의 건물 종류를 줄이세요")
    return {**{f"my {k}": u for k, u in zip(people, free)}, **{f"our {k}": u for k, u in zip(ours, free)}}


def spare(design: dict, stats: dict, slot: dict, taken=()) -> list[str]:
    return [u for u in POOL if u not in slot.values() and u not in play_units(design, stats) | set(taken)]


def named(text: str, slot: dict, free: list[str]) -> str:
    """추가 트리거 글의 "{our phase}" 같은 이름을 실제 칸으로 바꾼다. "{free 1}" 부터는 빈 칸이다."""
    def put(m):
        key = m[1]
        if key.startswith("free "):
            return f'"{free[int(key[5:]) - 1]}"'
        if key not in slot:
            raise ValueError(f"추가 트리거의 {{{key}}} 는 모르는 이름입니다. --show-names 로 보세요")
        return f'"{slot[key]}"'
    return re.sub(r'"\{([\w -]+)\}"', put, text)


# --- 트리거 ---

def trig(owners, conditions, actions, keep=True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(conditions) > 16 or len(body) > 64:
        raise ValueError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개는 너무 많습니다")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def secs(s: float) -> int:
    return max(1, round(s * CPS))


class Script:
    """트리거를 차례로 쌓는다. 사람 것이 먼저, 마을 쪽, 적 순서로 돈다."""

    def __init__(self, design: dict, stats: dict, slot: dict):
        self.d, self.stats, self.slot, self.out = design, stats, slot, []
        self.text, self.base = design["text"], common(design)
        self.people = [f"Player {i}" for i in range(1, design["players"] + 1)]
        self.orders, self.kinds = D.orders(design), D.kinds(design, stats)
        self.final, self.lose = design.get("final"), design.get("lose", {})
        self.arenas = {k: n for n, k in enumerate(design["arenas"], 1)}
        self.skies, self.gold = D.skies(design, stats), D.purse(design)
        self.token, self.towns, self.stores = design["token"], design["villages"], stores(design)
        self.charm = design.get("options", {}).get("charm")
        # (죽은 몸, 다시 세울 몸, 이름). 시즈 모드로 죽은 탱크는 탱크로 돌아온다
        self.heroes = [(u, s["unit"], self.text["classes"][c["id"]]["names"][k]) for c in design["classes"] for k, s in enumerate(c["stages"])
                       for u in (s["unit"], D.SIEGE.get(s["unit"])) if u]
        self.heroes += [(u, s["unit"], self.text["mates"][k]) for k, s in design.get("mates", {}).items() for u in (s["unit"], D.SIEGE.get(s["unit"])) if u]
        self.squad = sorted({unit for _, unit, _ in self.heroes})

    # 조건과 동작을 적는 짧은 말
    def add(self, owners, conditions, actions, keep=True):
        self.out.append(trig(owners, conditions, actions, keep))

    def my(self, key, how, n, who=ME):
        return f'Deaths("{who}", "{self.slot["my " + key]}", {how}, {n})'

    def our(self, key, how, n):
        return f'Deaths("{SYS}", "{self.slot["our " + key]}", {how}, {n})'

    def put(self, key, how, n, who=ME):
        return f'Set Deaths("{who}", "{self.slot["my " + key]}", {how}, {n})'

    def ours(self, key, how, n):
        return f'Set Deaths("{SYS}", "{self.slot["our " + key]}", {how}, {n})'

    def state(self, n, how="Exactly", who=ME):
        return self.my("state", how, n, who)

    def phase(self, n, how="Exactly"):
        return self.our("phase", how, n)

    def saved(self, vid, n=1):
        return self.our(f"saved {vid}", "Exactly", n)

    def at(self, where, how="At least", n=1, who=ME, unit="Men"):
        return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'

    def tell(self, words, sound=None, **kw):
        path = self.d.get("sounds", {}).get(sound)
        return [f'Display Text Message(Always Display, "{esc(fill(words, **{**self.base, **kw}))}")'] + (
            [f'Play WAV("{scmap.wav_trigger_literal(path)}", 0)'] if path else [])

    def say(self, key, **kw):
        return self.tell(self.text[key], key, **kw)

    def store(self, shop, key, **kw):
        return self.tell(self.d["options"][shop]["text"][key], **{**shop_words(self.d, shop), **kw})

    def heal(self, where, hp=100, unit="Men", who=ME):
        return [f'Modify Unit {what}("{who}", "{unit}", {hp if what != "Shield Points" or hp == 100 else 0}, 0, "{where}")'
                for what in ("Hit Points", "Shield Points")]

    def place(self, v):
        return self.text["places"][v["id"]]

    def spawn(self, field, group):
        """무리를 그 싸움터의 적이 나오는 쪽들에 고루 나눠 낸다."""
        sides, out, turn = len(D.fields(self.d)[field]["foes"]), [], 0
        for f, m in group:
            for j in range(sides):
                k = m // sides + ((j - turn) % sides < m % sides)
                out += [f'Create Unit("{SYS}", "{self.d["foes"][f]["unit"]}", {k}, "{field} foes {j + 1}")'] * (k > 0)
            turn += m
        return out

    def wide(self, field):
        """적을 찾는 네모. 나는 적은 벽 너머로 조금 나가니 더 넓게 본다."""
        return f"sky {field}" if field in self.skies else field

    def sweep(self, field):
        return f'Remove Unit At Location("{SYS}", "Men", All, "{self.wide(field)}")'

    def heads(self, what="crew"):
        """인원 보정이 켜졌으면 사람 수로 갈라진다: (조건, 인원). what 은 센 값이 든 칸이다."""
        if D.counted(self.d):
            return [([self.our(what, "Exactly", h)], h) for h in range(1, len(self.people) + 1)]
        return [([], len(self.people))]

    # --- 사람 ---

    def hello(self):
        """들어오기. 실제로 들어온 사람의 트리거만 돈다."""
        vision = [f'Run AI Script("+Vi{i - 1}")' for i in [*range(1, len(self.people) + 1), KEEP]]
        self.add(self.people, ["Always()"],
                 vision + [f'Set Alliance Status("{p}", Ally)' for p in self.people + [HOLD]]
                 + [self.put("state", "Set To", CHOOSE), f'Set Resources("{ME}", Set To, 0, ore and gas)',
                    f'Create Unit("{ME}", "{self.token}", 1, "hall")', f'Set Invincibility("{ME}", "{self.token}", "hall", enable)', 'Center View("hall")',
                    f'Leader Board Points("{esc(fill(self.text["board"], **self.base))}", Kills)',
                    f'Set Mission Objectives("{esc(fill(self.text["goal_choose"], **self.base))}")', *self.say("intro")], keep=False)
        if "Zerg Hive" in D.yard_of(self.d, self.stats):         # 하이브가 라바를 낳는다. 쓸 데가 없으니 치운다
            self.add(self.people, [f'Command("{ME}", "Zerg Larva", At least, 1)'], [f'Remove Unit("{ME}", "Zerg Larva")'])

    def choose(self, i, p):
        """영웅 고르기. 비콘을 밟으면 대기실에 선다. 한 영웅은 한 사람만 쓴다: 전시된 영웅이 사라지면 못 고른다."""
        d, party, many = self.d, len(self.orders), D.copies(self.d)
        self.add([p], ["Always()"], [self.ours(f"here {i}", "Set To", 3 * CPS)])
        for n, c in enumerate(d["classes"], 1):
            words, kind, first = self.text["classes"][c["id"]], self.kinds.index(D.upgrades_of(self.stats, c)) + 1, c["stages"][0]["unit"]
            for k, order in enumerate(self.orders):
                before = [self.my(order, "Exactly", 0)] + [self.my(self.orders[k - 1], "At least", 1)] * (k > 0)
                before += [f'Command("{ME}", "{first}", Exactly, 0)'] * (many > 1 and k > 0)       # 같은 영웅 둘은 못 데려간다
                left = self.text["more"] if k + 1 < party else ""
                self.add([p], [self.state(CHOOSE), self.at(f"pad {c['id']}", unit=self.token), self.at(f"show {c['id']}", who=HOLD, unit=first)] + before,
                         [self.put(order, "Set To", n), self.put(f"kind {kind}", "Add", 1), f'Create Unit("{ME}", "{first}", 1, "party {i}")']
                         + [f'Give Units to Player("{HOLD}", "{ME}", "{u}", All, "room {i}")' for u in D.tools_of(d, self.stats, c)]
                         + [f'Remove Unit At Location("{HOLD}", "{first}", 1, "show {c["id"]}")',
                            *self.say("picked", name=words["names"][0], hint=words["hint"], left=fill(left, **self.base, left=party - k - 1))])
        ready = [self.state(CHOOSE), self.my(self.orders[-1], "At least", 1)]
        # 같은 계열은 강화 하나가 모두 듣는다. 계열이 다르면 레벨마다 그 수만큼 강화 점수를 받는다
        for k in range(1, len(self.kinds) + 1):
            self.add([p], ready + [self.my(f"kind {k}", "At least", 1)], [self.put("points", "Add", 1)], keep=False)
        for n in range(1, party + 1) if party > 1 else ():
            self.add([p], ready + [self.my("points", "Exactly", n)], self.say("same" if n == 1 else "mixed", points=n), keep=False)
        self.add([p], ready, [self.put("state", "Set To", FIELD), self.put("calm", "Set To", secs(CALM)),
                              f'Remove Unit At Location("{HOLD}", "Any unit", All, "room {i}")',
                              f'Move Unit("{ME}", "{self.token}", All, "Anywhere", "inn home")', 'Center View("inn home")',
                              f'Set Mission Objectives("{esc(goal_text(d))}")', *self.say("first")]
                 + [f'Minimap Ping("zone {z["id"]}")' for z in d["zones"] if z["level"] <= 1], keep=False)

    def field(self, i, p):
        """지도: 표식을 따라다니는 칸, 회복, 무리와 부딪치기, 보스."""
        d, near = self.d, f"near {i}"
        roam = [self.state(FIELD), self.phase(PLAY)]
        self.add([p], [self.state(FIELD)], [f'Move Location("{ME}", "{self.token}", "Anywhere", "{near}")'])
        for n, h in enumerate([{"id": "home"}, *self.towns]):
            here = [self.state(FIELD), self.at(f"inn {h['id']}", unit=self.token)] + ([self.saved(h["id"])] if n else [])
            self.add([p], here, self.heal(f"room {i}") + [self.put("save", "Set To", n)])
            self.add([p], here + [self.my("rest", "Exactly", 0)], [*self.say("heal"), self.put("rest", "Set To", secs(20))])

        def enter(a):
            return [self.put("state", "Set To", BATTLE), self.put("age", "Set To", 0), self.put("where", "Set To", self.arenas[a]),
                    self.ours(f"held {i}", "Set To", 1), f'Give Units to Player("{ME}", "{HOLD}", "{self.token}", 1, "{near}")',
                    f'Move Unit("{ME}", "Men", All, "room {i}", "arena {a} ours")', f'Center View("arena {a}")']
        for n, z, k in packs(d):
            mark = d["foes"][k["mark"]]["unit"]
            self.add([p], roam + [self.my("calm", "Exactly", 0), self.at(f"zone {z['id']}", unit=self.token), self.at(near, who=SYS, unit=mark)],
                     [self.put("pack", "Set To", n), f'Move Unit("{SYS}", "{mark}", 1, "{near}", "den {z["id"]}")']
                     + self.spawn(f"arena {z['arena']}", k["group"]) + enter(z["arena"]) + self.say("battle", foes=group_text(d, k["group"])))
        # 닿은 사람이 보스와의 싸움을 열고, boss.call 에 맞는 사람이 함께 들어간다
        for n, v in enumerate(self.towns, 1):
            boss, a, call = v["boss"]["unit"], v["arena"], v["boss"].get("call", CALLS[0])
            self.add([p], roam + [self.my("calm", "Exactly", 0), self.our("boss", "Exactly", 0), self.saved(v["id"], 0),
                                  self.at(f"touch {v['id']}", unit=self.token), self.at(f"lair {v['id']}", who=SYS, unit=boss)],
                     [self.ours("boss", "Set To", n), self.ours(f"busy {a}", "Set To", 1)]
                     + [self.ours(k, "Set To", 0) for k in ("sized", "trick", "leap", "risen")]
                     + [f'Remove Unit At Location("{SYS}", "{boss}", All, "lair {v["id"]}")', f'Create Unit("{SYS}", "{boss}", 1, "arena {a} foes 1")'])
            pulled = [self.our("boss", "Exactly", n), self.my("drawn", "Exactly", 0)]
            near_by = [] if call == CALLS[0] else [self.at(f"{'warn' if call == CALLS[1] else 'touch'} {v['id']}", unit=self.token)]
            hail = self.say("boss", boss=self.place(v)["boss"], name=self.place(v)["name"])
            self.add([p], [self.state(FIELD)] + pulled + near_by, enter(a) + [self.put("drawn", "Set To", 1), self.put("pack", "Set To", 0)] + hail)
            self.add([p], [self.state(BATTLE), self.my("where", "Exactly", self.arenas[a])] + pulled, [self.put("drawn", "Set To", 1)] + hail)

    def fallen(self, i, p):
        """쓰러진 영웅은 조금 남은 체력으로 대기실에 돌아오고, 경험치를 잃는다. 한 번뿐인 마지막 싸움에서는 못 돌아온다."""
        fall, back = self.d["fall"], BATTLE + bool(self.final and self.final.get("retry"))
        fights = [(BATTLE, k, [self.my("drawn", "At least", 1), self.my("where", "Exactly", self.arenas[k[6:]])]) for k in D.fields(self.d) if k != "final"
                  and any(f"arena {v['arena']}" == k for v in self.towns)] + [(LAST, "final", [])] * bool(self.final)
        for body, unit, name in self.heroes:
            dead, clear = [f'Deaths("{ME}", "{body}", At least, 1)'], [f'Set Deaths("{ME}", "{body}", Subtract, 1)']
            count = [self.ours("falls", "Add", 1)] * bool(self.lose.get("falls"))
            for now, where, chief in fights if self.charm else ():
                # 보스와 싸울 때만 듣는다. 작은 싸움에서 저절로 닳으면 아껴 둘 수가 없다
                self.add([p], [self.state(now), self.my("charm", "At least", 1)] + chief + dead,
                         clear + [self.put("charm", "Subtract", 1), f'Create Unit("{ME}", "{unit}", 1, "{where} ours")', *self.store("charm", "used", name=name)])
            self.add([p], [self.state(FIELD, "At least"), self.state(back, "At most")] + dead,
                     clear + count + [f'Create Unit("{ME}", "{unit}", 1, "party {i}")', *self.heal(f"party {i}", fall["hp"], unit),
                                      f'Set Score("{ME}", Subtract, {fall["exp"]}, Kills)', *self.say("fallen", name=name)])
            if count and back == BATTLE and self.final:
                self.add([p], [self.state(LAST)] + dead, clear + count)

    def ending(self, i, p):
        """싸움의 끝. 적이 하나도 없으면 이기고, 내 영웅이 하나도 안 남으면 진다."""
        d, near = self.d, f"near {i}"
        self.add([p], [self.state(BATTLE)], [self.put("age", "Add", 1)])
        back = [self.put("state", "Set To", FIELD), self.put("calm", "Set To", secs(CALM)), self.ours(f"held {i}", "Set To", 0),
                f'Give Units to Player("{HOLD}", "{ME}", "{self.token}", 1, "{near}")']
        for a, k in self.arenas.items():
            over = [self.state(BATTLE), self.my("where", "Exactly", k), self.my("age", "At least", CPS)]
            won = over + [self.our(f"busy {a}", "Exactly", 0), self.at(self.wide(f"arena {a}"), "Exactly", 0, SYS), self.at(f"arena {a}")]
            for n, z, one in packs(d):
                if z["arena"] == a:
                    self.add([p], won + [self.my("pack", "Exactly", n)], [f'Set Resources("{ME}", Add, {one.get("gold", 0)}, ore)'] * ("gold" in one)
                             + [self.put("pack", "Set To", 0), *self.say("win", gold=one.get("gold"))])
            for v in self.towns:
                if D.gives(v, "salve"):
                    self.add([p], won + [self.saved(v["id"])], self.heal(f"arena {a}"))
            self.add([p], won, back + [f'Move Unit("{ME}", "Men", All, "arena {a}", "party {i}")', f'Center View("{near}")'])
            self.add([p], over + [self.at(f"arena {a}", "Exactly", 0)], [self.put("down", "Set To", 1)])
        for n, h in enumerate([{"id": "home"}, *self.towns]):
            self.add([p], [self.my("down", "Exactly", 1), self.my("save", "Exactly", n)],
                     back + [self.put("down", "Set To", 0), f'Move Unit("{ME}", "{self.token}", All, "Anywhere", "inn {h["id"]}")',
                             f'Center View("inn {h["id"]}")', *self.say("lose")])
        for t in ("calm", "rest", "told"):
            self.add([p], [self.my(t, "At least", 1)], [self.put(t, "Subtract", 1)])

    def shopping(self, i, p):
        """승급과 가게. 데리고 다니는 영웅마다 승급 비콘이 따로 있다.

        모자라면 아무것도 하지 않고 그대로 둔다. 모이는 순간 사진다. 사면 비콘 밖으로 내려놓아 한 번에 하나만 사진다.
        """
        back = lambda key: f'Move Unit("{ME}", "{self.token}", All, "{key}", "off {key}")'
        d, quiet = self.d, self.my("told", "Exactly", 0)
        for u, up in enumerate(d["promote"]):
            cost = {"need_exp": up["exp"], "need_gold": up["gold"]}
            enough = [f'Score("{ME}", Kills, At least, {up["exp"]})', f'Accumulate("{ME}", At least, {up["gold"]}, ore)']
            for order in self.orders:
                here = [self.state(FIELD), self.saved(up["village"]), self.at(f"promote {u + 1} {order}", unit=self.token)]
                for n, c in enumerate(d["classes"], 1):
                    if u + 1 >= len(c["stages"]):         # 더 올라갈 모습이 없는 영웅
                        continue
                    names, old, new = self.text["classes"][c["id"]]["names"], c["stages"][u]["unit"], c["stages"][u + 1]["unit"]
                    for body in filter(None, (old, D.SIEGE.get(old))):
                        self.add([p], here + [self.my(order, "Exactly", n), f'Command("{ME}", "{body}", At least, 1)'] + enough,
                                 [f'Remove Unit("{ME}", "{body}")', f'Create Unit("{ME}", "{new}", 1, "party {i}")',
                                  f'Set Resources("{ME}", Subtract, {up["gold"]}, ore)', back(f"promote {u + 1} {order}"),
                                  *self.say("promoted", name=names[u], up=names[u + 1], **cost)])
        for key in self.stores:
            shop = d["options"][key]
            here = [self.state(FIELD), self.saved(shop["village"]), self.at(key, unit=self.token), quiet]
            rich, pay = f'Accumulate("{ME}", At least, {shop["price"]}, ore)', f'Set Resources("{ME}", Subtract, {shop["price"]}, ore)'
            if key == "forge":
                self.add([p], here + [rich], [pay, f'Set Resources("{ME}", Add, {shop["points"]}, gas)', back(key), self.put("told", "Set To", secs(3)), *self.store(key, "bought")])
                continue
            for full in range(shop["max"], 0, -1):
                self.add([p], here + [self.my("charm", "Exactly", full - 1), rich],
                         [self.put("charm", "Set To", full), pay, back(key), self.put("told", "Set To", secs(3)), *self.store(key, "bought", have=full)])
            self.add([p], here + [self.my("charm", "At least", shop["max"])], [self.put("told", "Set To", secs(8)), *self.store(key, "full")])

    def special(self, i, p):
        """나는 영웅은 벽을 넘어가니 제자리로 부르고, 리버와 캐리어는 싸우는 동안 탄을 채운다. 그런 영웅이 없으면 아무것도 안 한다."""
        wheres = [([self.state(BATTLE), self.my("where", "Exactly", k)], f"arena {a}") for a, k in self.arenas.items()] + [([self.state(LAST)], "final")] * bool(self.final)
        for unit in self.squad:
            if D.flies(self.stats, unit):
                alive, home = f'Command("{ME}", "{unit}", At least, 1)', self.at(f"room {i}", "Exactly", 0, unit=unit)
                self.add([p], [self.state(FIELD, "At most"), alive, home], [f'Move Unit("{ME}", "{unit}", All, "Anywhere", "party {i}")'])
                for now, where in wheres:
                    self.add([p], now + [alive, home, self.at(where, "Exactly", 0, unit=unit)], [f'Move Unit("{ME}", "{unit}", All, "Anywhere", "{where} ours")'])
            if unit in D.AMMO:
                for now, where in wheres:
                    self.add([p], now + [self.at(where, unit=unit)], [f'Modify Unit Hanger Count("{ME}", "{unit}", {D.FULL[D.AMMO[unit]]}, 0, "{where}")'])

    def last(self, i, p):
        """마지막 싸움으로. 원본처럼 다친 몸 그대로 가고, gather(기다리는 초)를 적었을 때만 다 나은 몸으로 간다."""
        if not self.final:
            return
        for n, a in [(FIELD, None), *((BATTLE, a) for a in self.arenas)]:
            self.add([p], [self.phase(END), self.state(n)] + ([self.my("where", "Exactly", self.arenas[a])] if a else []),
                     ([f'Move Unit("{ME}", "Men", All, "arena {a}", "final ours")'] if a else [])
                     + [f'Move Unit("{ME}", "Men", All, "room {i}", "final ours")', f'Remove Unit("{ME}", "{self.token}")']
                     + ([f'Remove Unit At Location("{HOLD}", "{self.token}", 1, "near {i}")'] if a else [])
                     + [*(self.heal("final") if self.final.get("gather") else []), self.put("state", "Set To", LAST), self.put("age", "Set To", 0), self.put("down", "Set To", 0),
                        self.ours(f"held {i}", "Set To", 0), 'Center View("final")', *self.say("last")])
        self.add([p], [self.state(LAST)], [self.put("age", "Add", 1)])
        self.add([p], [self.state(LAST), self.my("age", "At least", 2 * CPS), self.at("final", "Exactly", 0), self.phase(END)], [self.put("state", "Set To", OUT), *self.say("out")])
        if self.final.get("retry"):
            self.add([p], [self.phase(PLAY), self.state(OUT)],
                     [self.put("state", "Set To", FIELD), self.put("calm", "Set To", secs(CALM)), f'Create Unit("{ME}", "{self.token}", 1, "inn home")',
                      f'Set Invincibility("{ME}", "{self.token}", "inn home", enable)', 'Center View("inn home")', *self.say("again")])

    def news(self):
        """레벨과 그때그때 알려 주는 글. 경험치는 잡은 점수다. 한 번 오른 레벨은 안 내려간다."""
        d, everyone, ready = self.d, self.people, self.my(self.orders[-1], "At least", 1)
        for n, need in enumerate(d["growth"]["levels"], 1):
            for pts in range(1, len(self.orders) + 1):
                self.add(everyone, [self.my("points", "Exactly", pts), f'Score("{ME}", Kills, At least, {need})'],
                         [f'Set Resources("{ME}", Add, {pts}, gas)', *self.say("level", level=n, points=pts)], keep=False)
        # 잡을 때마다 골드. 원본처럼 마릿수마다 한 번씩 주고, 정한 수를 넘으면 더 안 준다. 막타를 친 사람 몫이다
        for n in range(1, self.gold["most"] + 1) if self.gold else ():
            self.add(everyone, [f'Kill("{ME}", "Men", At least, {n})'], [f'Set Resources("{ME}", Add, {self.gold["kill"]}, ore)'], keep=False)
        for where, words in self.text.get("folk", {}).items():      # 주민마다 한 번씩 말을 건다
            for n, line in enumerate(words, 1):
                self.add(everyone, [self.state(FIELD), self.at(f"talk {where} {n}", unit=self.token)], self.tell(line, "folk"), keep=False)
        for z in d["zones"]:
            self.add(everyone, [self.state(FIELD), self.at(f"zone {z['id']}", unit=self.token)],
                     self.say("zone", name=self.place(z)["name"], level=z["level"], hint=fill(self.place(z)["hint"], **self.base, level=z["level"])), keep=False)
        for n, v in enumerate(self.towns, 1):
            kw = {"name": self.place(v)["name"], "boss": self.place(v)["boss"], "level": v["level"], "exp": v["exp"], "gold": v["gold"],
                  "hint": fill(self.place(v)["hint"], **self.base, level=v["level"]), "next": fill(self.place(v)["next"], **self.base)}
            done, points = [self.saved(v["id"]), ready], sum(g["n"] for g in D.gives(v, "points"))
            self.add(everyone, [self.state(FIELD), self.saved(v["id"], 0), self.at(f"warn {v['id']}", unit=self.token)], self.say("lair", **kw), keep=False)
            self.add(everyone, done, [f'Set Score("{ME}", Add, {v["exp"]}, Kills)', f'Set Resources("{ME}", Add, {v["gold"]}, ore)']
                     + [f'Set Resources("{ME}", Add, {points}, gas)'] * bool(points) + self.say("rescued", **kw), keep=False)
            for g in D.gives(v, "mate"):
                for i, p in enumerate(self.people, 1):
                    self.add([p], done, [f'Create Unit("{ME}", "{d["mates"][g["id"]]["unit"]}", 1, "party {i}")'], keep=False)
            if D.gives(v, "watch"):                      # 남은 보스의 자리를 밝힌다
                self.add(everyone, done, [f'Create Unit("{ME}", "Map Revealer", 1, "lair {w["id"]}")' for w in self.towns if w is not v]
                         + [f'Minimap Ping("lair {w["id"]}")' for w in self.towns if w is not v], keep=False)
            if "gate" in v:                              # 문이 정말 열렸을 때만 다음 보스를 가리킨다
                self.add(everyone, [self.saved(a) for a in v["gate"]["after"]] + [ready], [f'Minimap Ping("lair {v["id"]}")'], keep=False)
            self.add(everyone, [self.our("round", "Exactly", n), ready], self.say("wiped", **kw))
            if D.trick(v["boss"], "rise"):
                self.add(everyone, [self.our("boss", "Exactly", n), self.our("risen", "Exactly", 1), self.my("drawn", "At least", 1)], self.say("rise", **kw), keep=False)
        if self.final:
            whole = self.our("saved", "At least", len(self.towns))
            if any(D.trick(b, "rise") for b in self.final["bosses"]):
                self.add(everyone, [self.phase(END), self.our("risen", "Exactly", 1), self.state(LAST)], self.say("rise", boss=self.base["last"], name=self.base["portal"]), keep=False)
            self.add(everyone, [whole], [*self.say("open"), 'Minimap Ping("portal")'], keep=False)
            self.add(everyone, [self.phase(PLAY), whole, self.state(FIELD), self.at("portal", unit=self.token), self.my("calm", "Exactly", 0)],
                     [self.ours("phase", "Set To", GATHER), self.ours("wait", "Set To", 0)])
            if self.final.get("gather"):
                self.add(everyone, [self.phase(GATHER), self.our("wait", "Exactly", 1)], self.say("gather"))
        falls = self.lose.get("falls", 0)
        for left in sorted({falls // 2, falls // 4, 1} - {0, falls}, reverse=True) if falls else ():
            self.add(everyone, [self.our("falls", "Exactly", falls - left)], self.say("few", left=left), keep=False)
        for n, key, end in ((WON, "won", "Victory()"), (LOST, "lost", "Defeat()")):
            self.add(everyone, [self.phase(n)], self.say(key), keep=False)
            self.add(everyone, [self.phase(n), self.our("end", "At least", secs(READ))], [end], keep=False)

    # --- 컴퓨터 ---

    def keeper(self):
        self.add([HOLD], ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in self.people + [SYS]]
                 + [f'Create Unit("{HOLD}", "{folk(self.d)}", 2, "folk home")'] * ("home" not in self.text.get("folk", {}))
                 + [ f'Set Invincibility("{HOLD}", "Any unit", "Anywhere", enable)'], keep=False)

    def count(self):
        """적 컴퓨터의 바퀴가 시작될 때 사람들을 센다. 사람 트리거가 모두 돈 다음이다."""
        clock, fights = self.lose.get("clock"), [f"fighters {a}" for a in self.arenas]
        self.add([SYS], ["Always()"], [f'Set Alliance Status("{HOLD}", Ally)', "Leaderboard Computer Players(disable)"]
                 + ([f"Set Countdown Timer(Set To, {D.seconds(clock)})"] if clock else []), keep=False)
        if any(D.hides(u) or u == D.LURKER for u in self.squad):      # 숨는 영웅도 적이 보고 때리게 사람의 시야를 나눠 받는다
            self.add([SYS], ["Always()"], [f'Run AI Script("+Vi{i}")' for i in range(len(self.people))], keep=False)
        self.add([SYS], ["Always()"], [self.ours("tick", "Add", 1)] + [self.ours(k, "Set To", 0) for k in ("crew", "alive", "round", *fights)]
                 + [self.ours(f"here {i}", "Subtract", 1) for i in range(1, len(self.people) + 1)])
        for i, p in enumerate(self.people, 1):
            # here 는 사람이 있으면 바퀴마다 다시 차고, 나가면 3초 만에 1 을 한 번 지나 0 이 된다. 빈자리는 처음부터 0 이다
            gone, here = [self.our(f"here {i}", "Exactly", 1)], [self.our(f"here {i}", "At least", 2)]
            self.add([SYS], gone + [self.our(f"held {i}", "Exactly", 1)], [f'Remove Unit At Location("{HOLD}", "{self.token}", 1, "near {i}")', self.ours(f"held {i}", "Set To", 0)])
            # 남은 유닛 치우기. 게임이 무시해도 진행에는 상관없다
            self.add([SYS], gone, [f'Remove Unit("{p}", "Any unit")'] + [f'Remove Unit At Location("Player 12", "Men", All, "{w}")' for w in (*D.fields(self.d), f"room {i}")])
            self.add([SYS], here, [self.ours("crew", "Add", 1)])           # 지금 게임에 있는 사람. 고르는 중이거나 쓰러져 있어도 센다
            for a, k in self.arenas.items():
                self.add([SYS], here + [self.state(BATTLE, "Exactly", p), self.my("where", "Exactly", k, p)], [self.ours(f"fighters {a}", "Add", 1)])
            self.add([SYS], here + [self.state(LAST, "Exactly", p)], [self.ours("alive", "Add", 1)])
        if clock:
            self.add([SYS], [self.phase(GATHER, "At most"), "Countdown Timer(At most, 0)"], [self.ours("phase", "Set To", LOST)])
        if self.lose.get("falls"):
            self.add([SYS], [self.phase(END, "At most"), self.our("falls", "At least", self.lose["falls"])], [self.ours("phase", "Set To", LOST)])

    def tricks(self, now, boss, field, timer, alone=1):
        """보스의 요령. now 는 이 싸움이 벌어지고 있다는 조건, timer 는 싸움이 시작되고 센 바퀴 수다. 부르는 쪽이 이 다음에 timer 를 1 올린다."""
        unit, here, wide = boss["unit"], self.at(self.wide(field), who=SYS, unit=boss["unit"]), self.wide(field)
        for t in boss.get("tricks", []):
            if t["do"] == "rise":                        # 한 번 쓰러지면 부하를 불러 다시 일어난다
                self.add([SYS], now + [self.our("risen", "Exactly", 0), f'Deaths("{SYS}", "{unit}", At least, 1)'],
                         [f'Set Deaths("{SYS}", "{unit}", Set To, 0)', self.ours("risen", "Set To", 1), f'Create Unit("{SYS}", "{unit}", 1, "{field} foes 1")',
                          *self.heal(field, t["hp"], unit, SYS), *self.spawn(field, t.get("group", []))])
            elif t["do"] == "summon":
                for k in range(1, t["times"] + 1):
                    self.add([SYS], now + [self.our(timer, "Exactly", secs(k * t["every"])), here], self.spawn(field, t["group"]))
            elif t["do"] == "leap":                      # 사람을 돌아가며 골라 그 옆으로 옮겨 간다
                ready = now + [self.our("leap", "At least", secs(t["every"])), here]
                self.add([SYS], now, [self.ours("leap", "Add", 1)])
                for i, p in enumerate(self.people, 1):
                    self.add([SYS], ready + [self.our("turn", "At most", i - 1), self.our(f"here {i}", "At least", 1), self.at(field, who=p)],
                             [f'Move Location("{p}", "Men", "{field}", "prey")', f'Move Unit("{SYS}", "{unit}", 1, "{wide}", "prey")',
                              self.ours("leap", "Set To", 0), self.ours("turn", "Set To", i)])
                self.add([SYS], ready, [self.ours("turn", "Set To", 0)])
            elif t["do"] == "guard":                     # 부하가 남아 있으면 보스가 안 맞는다
                for how, n, on in (("At least", alone + 1, "enable"), ("At most", alone, "disable")):
                    self.add([SYS], now + [f'Bring("{SYS}", "Men", "{wide}", {how}, {n})'], [f'Set Invincibility("{SYS}", "{unit}", "{wide}", {on})'])

    def bosses(self):
        for n, v in enumerate(self.towns, 1):
            boss, a, vid = v["boss"]["unit"], v["arena"], v["id"]
            field, now, open_ = f"arena {a}", [self.our("boss", "Exactly", n)], [self.ours("boss", "Set To", 0), self.ours(f"busy {a}", "Set To", 0)]
            # 함께 들어갈 사람이 다 들어온 다음 바퀴에 부하를 낸다. 모두 끌려가는 보스는 게임에 있는 사람을, 아니면 들어간 사람을 센다
            for only, h in self.heads("crew" if v["boss"].get("call", CALLS[0]) == CALLS[0] else f"fighters {a}"):
                self.add([SYS], now + [self.our("sized", "Exactly", 0), self.our("trick", "At least", 1)] + only, self.spawn(field, D.crew(self.d, v, h)) + [self.ours("sized", "Set To", 1)])
            self.tricks(now, v["boss"], field, "trick")
            self.add([SYS], now, [self.ours("trick", "Add", 1)])
            self.add([SYS], now + [self.saved(vid, 0), f'Deaths("{SYS}", "{boss}", At least, 1)'],
                     [self.ours(f"saved {vid}", "Set To", 1), self.ours("saved", "Add", 1), f'Modify Unit Hit Points("{HOLD}", "Buildings", 100, 0, "town {vid}")',
                      f'Create Unit("{HOLD}", "{folk(self.d)}", 2, "folk {vid}")', f'Set Invincibility("{HOLD}", "{folk(self.d)}", "Anywhere", enable)'])
            self.add([SYS], now + [self.saved(vid), self.at(self.wide(field), "Exactly", 0, SYS)], open_)
            self.add([SYS], now + [self.saved(vid), self.our(f"fighters {a}", "Exactly", 0)], open_)
            self.add([SYS], now + [self.saved(vid, 0), self.our(f"fighters {a}", "Exactly", 0)],
                     [self.sweep(field), f'Remove Unit("{SYS}", "{boss}")', f'Create Unit("{SYS}", "{boss}", 1, "lair {vid}")', *open_, self.ours("round", "Set To", n)])
            if "gate" in v:
                self.add([SYS], [self.saved(a) for a in v["gate"]["after"]],
                         [f'Remove Unit At Location("{HOLD}", "{self.d["gate_unit"]}", All, "gate {vid}")'], keep=False)
        self.add([SYS], [self.our("boss", "Exactly", 0)], [self.put("drawn", "Set To", 0, p) for p in self.people])
        for c in self.d["classes"]:                      # 데려갈 영웅이 안 남은 비콘은 치운다
            self.add([SYS], [self.at(f"show {c['id']}", "Exactly", 0, HOLD, c["stages"][0]["unit"])], [f'Remove Unit At Location("{HOLD}", "Any unit", All, "pad {c["id"]}")'], keep=False)
        for a in self.arenas:
            self.add([SYS], [self.our(f"busy {a}", "Exactly", 0), self.our(f"fighters {a}", "Exactly", 0), self.at(self.wide(f"arena {a}"), who=SYS)], [self.sweep(f"arena {a}")])
        # 리버는 스스로 스캐럽을 안 만든다. 원본처럼 싸우는 동안 열 발까지 계속 채운다. 캐리어의 인터셉터도 같다
        for where, units in D.cast(self.d).items():
            for unit in sorted(units & set(D.AMMO)):
                self.add([SYS], [self.at(where, who=SYS, unit=unit)], [f'Modify Unit Hanger Count("{SYS}", "{unit}", {D.FULL[D.AMMO[unit]]}, 0, "{where}")'])

    def orders_to_foes(self):
        """지도의 무리는 돌거나, 버티거나, 쫓아온다. 싸움터의 적은 가까운 영웅에게 달려든다."""
        d, beat = self.d, self.our("tick", "At least", 2 * CPS)
        for n, z, k in packs(d):
            mark, zid, move = d["foes"][k["mark"]]["unit"], z["id"], k.get("move", "돌기")
            order = lambda a, b: f'Order("{SYS}", "{mark}", "{a}", "{b}", move)'
            if move == "돌기":                            # 길에서 멈춘 것은 가끔 첫 자리로 부른다
                ring = [1, 2, 3] if n % 2 else [3, 2, 1]
                self.add([SYS], [beat], [order(f"walk {zid} {a}", f"walk {zid} {b}") for a, b in zip(ring, ring[1:] + ring[:1])] + [order(f"den {zid}", f"walk {zid} {ring[0]}")])
                self.add([SYS], [self.our("second", "At least", 25)], [order(f"zone {zid}", f"walk {zid} {ring[0]}")])
            elif move == "쫓기":
                for i, p in enumerate(self.people, 1):
                    self.add([SYS], [beat, self.our(f"here {i}", "At least", 1), self.state(FIELD, who=p), self.my("calm", "Exactly", 0, p), self.at(f"zone {zid}", who=p, unit=self.token)],
                             [order(f"zone {zid}", f"near {i}")])
        self.add([SYS], [self.our("second", "At least", 25)], [self.ours("second", "Set To", 0)])
        for where in D.fields(d):
            for i, p in enumerate(self.people, 1):
                self.add([SYS], [beat, self.our(f"here {i}", "At least", 1), self.at(where, who=p), self.at(self.wide(where), who=SYS)],
                         [f'Move Location("{p}", "Men", "{where}", "prey")', f'Order("{SYS}", "Men", "{self.wide(where)}", "prey", attack)'])
        self.add([SYS], [beat], [self.ours("tick", "Set To", 0), self.ours("second", "Add", 1)])

    def finish(self):
        final = self.final
        if not final:                                    # 마을을 모두 구하면 이긴다
            self.add([SYS], [self.phase(PLAY), self.our("saved", "At least", len(self.towns)), self.our("boss", "Exactly", 0)], [self.ours("phase", "Set To", WON)])
        else:
            start, late = [self.phase(END), self.our("final", "Exactly", 0)], self.our("final", "At least", 4 * CPS)
            self.add([SYS], [self.phase(GATHER)], [self.ours("wait", "Add", 1)])
            self.add([SYS], [self.phase(GATHER), self.our("wait", "At least", secs(final["gather"]) if final.get("gather") else 1), self.our("boss", "Exactly", 0)],
                     [self.ours("phase", "Set To", END)] + [self.ours(k, "Set To", 0) for k in ("final", "leap", "risen")]
                     + ["Set Countdown Timer(Set To, 0)"] * bool(self.lose.get("clock"))
                     + [f'Set Deaths("{SYS}", "{b["unit"]}", Set To, 0)' for b in final["bosses"] if D.trick(b, "rise")]
                     + [f'Create Unit("{SYS}", "{b["unit"]}", 1, "final foes {n % len(final["foes"]) + 1}")' for n, b in enumerate(final["bosses"])])
            for only, h in self.heads():
                self.add([SYS], start + only, self.spawn("final", D.crew(self.d, final, h)) + [self.ours("final", "Add", 1)])
            for b in final["bosses"]:
                self.tricks([self.phase(END)], b, "final", "final", len(final["bosses"]))
            self.add([SYS], [self.phase(END), self.our("final", "At least", 1)], [self.ours("final", "Add", 1)])
            gone = [f'Command("{SYS}", "{b["unit"]}", Exactly, 0)' for b in final["bosses"]]       # 벽 너머로 나간 보스를 잡은 것으로 세지 않는다
            self.add([SYS], [self.phase(END), late, self.at(self.wide("final"), "Exactly", 0, SYS), *gone], [self.ours("phase", "Set To", WON)])
            self.add([SYS], [self.phase(END), late, self.our("alive", "Exactly", 0)],
                     [self.sweep("final"), *(f'Remove Unit("{SYS}", "{b["unit"]}")' for b in final["bosses"]), self.ours("phase", "Set To", PLAY)] if final.get("retry") else [self.ours("phase", "Set To", LOST)])
        self.add([SYS], [self.phase(WON, "At least")], [self.ours("end", "Add", 1)])


def triggers(design: dict, stats: dict, slot: dict, extra: str = "", taken=()) -> str:
    s = Script(design, stats, slot)
    s.hello()
    for i, p in enumerate(s.people, 1):
        for part in (s.choose, s.field, s.fallen, s.ending, s.shopping, s.last, s.special):
            part(i, p)
    s.news()
    for part in (s.keeper, s.count, s.bosses, s.orders_to_foes, s.finish):
        part()
    extra = named(extra, slot, spare(design, stats, slot, taken))
    return scmap.TRIGGER_SEP.join(s.out + ([extra.strip()] if extra.strip() else []) + scmap.hyper_triggers(SYS))


def briefing(design: dict) -> str:
    base, text = common(design), design["text"]
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{design["classes"][0]["stages"][-1]["unit"]}", 0);\n']
    for line in text["briefing"]:
        line = fill(line, **base)
        ms = 2500 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = re.sub(r"[\x02-\x07]", "", goal_text(design))      # 브리핑 화면에는 색을 넣지 않는다
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{esc(goal)}");\n}}', who + "".join(body) + "}"])
