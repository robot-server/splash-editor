"""말굽 언덕 디펜스를 조립한다.

지형과 자리는 layout.py, 글은 data/theme.json, 유닛은 data/roles.json, 적과 돈은
data/rounds.json 에 있다. 여기에는 특정한 이름이나 글을 적지 않는다.
"""
from __future__ import annotations

import json
import math
import os
import struct

import layout
from layout import HUMANS, box, scmap, spot

HERE = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.join(HERE, "data")
CliError = scmap.CliError

FPS = 1000 / 42                 # Fastest
TIMER = 0.672                   # Countdown 1 단위의 초
PASS = 2 / FPS                  # 하이퍼 트리거 한 바퀴의 초
SYSTEM = "Player 8"
SIZES = {1: "small", 2: "medium", 3: "large"}
KINDS = {1: "explosive", 2: "concussive", 3: "normal"}
FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1)}      # 피해 형태 → 작은·중간·큰
PADS = {"shop": "Terran Beacon", "luck": "Protoss Beacon", "retire": "Zerg Beacon"}
COLORS = {"<w>": "\x02", "<y>": "\x03", "<g>": "\x07", "<r>": "\x06"}

# 공격 업그레이드 번호 → 강화 건물과, 2단계부터 필요한 건물.
LINES = {
    7: ("Terran Engineering Bay", "Terran Science Facility"),
    8: ("Terran Armory", "Terran Science Facility"),
    9: ("Terran Armory", "Terran Science Facility"),
    10: ("Zerg Evolution Chamber", "Zerg Hive"),
    11: ("Zerg Evolution Chamber", "Zerg Hive"),
    13: ("Protoss Forge", "Protoss Templar Archives"),
}
# 사거리 연구는 처음부터 되어 있게 한다. 유닛 → (업그레이드, 늘어나는 픽셀)
REACH = {"Terran Marine": (16, 32), "Zerg Hydralisk": (30, 32), "Protoss Dragoon": (33, 64)}
SPARE = {"Bengalaas (Jungle)", "Ragnasaur (Ash World)", "Rhynadon (Badlands)", "Scantid (Desert)",
         "Ursadon (Ice World)", "Kakaru (Twilight)"}
NEVER = {"Zerg Broodling", "Spider Mine", "Vulture Spider Mine", "Zerg Larva", "Zerg Egg", "Zerg Cocoon",
         "Zerg Lurker Egg", "Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)",
         "Infested Terran", "Zerg Scourge", "Protoss Scarab", "Protoss Interceptor"}


class Config:
    def __init__(self, roles, rules, theme, stats):
        self.roles, self.rules, self.theme = roles, rules, theme
        self.by_id = {int(k): dict(v, id=int(k)) for k, v in stats.items()}
        self.stats = {}
        for v in self.by_id.values():
            self.stats.setdefault(v["name"], v)
        self.shop = {d["id"]: d for d in roles["shop"]}
        self.guns = {**self.shop, roles["elite"]["id"]: roles["elite"]}

    # 글 ------------------------------------------------------------
    def text(self, s: str) -> str:
        """색 표시(<y>)와 이름 표시([runner])를 채운다. 글이 이름을 따로 적지 않아 이름만 바꿔도 다 바뀐다."""
        for k, v in self.theme["names"].items():
            s = s.replace(f"[{k}]", v)
        for k, v in COLORS.items():
            s = s.replace(k, v)
        return s

    def name(self, role):
        return self.text(self.theme["names"][role])

    def say(self, key, **kw):
        return self.text(self.theme["messages"][key].format(**kw))

    def size_of(self, foe):
        f, words = self.rules["foes"][foe], self.theme["size"]
        st = self.stats[f["unit"]]
        return ((words["tough"] if f["armor"] >= self.rules["tough_armor"] else "")
                + (words["air"] if st["flyer"] else "") + words[SIZES[st["size"]]])

    def wave(self, n):
        """n 라운드(1부터)에 나오는 적을 한 줄로 적는다."""
        out = []
        for foe, count in self.rules["rounds"][n - 1]:
            form = "boss_mark" if self.is_boss(foe) else "wave_line"
            out.append(self.text(self.theme[form].format(size=self.size_of(foe), name=self.name(foe), count=count)))
        return ", ".join(out)

    # 수치 -----------------------------------------------------------
    @staticmethod
    def is_boss(foe):
        return foe.startswith("boss")

    def boss_of(self, n):
        return next((f for f, _ in self.rules["rounds"][n - 1] if self.is_boss(f)), None)

    def seconds(self, n):
        return self.rules["boss_seconds" if self.boss_of(n) else "round_seconds"]

    def refund(self, role):
        d = self.guns[role]
        return d.get("refund") or d["price"] * self.rules["refund_percent"] // 100

    def gun(self, role, air=False):
        """맞히는 대상에 쓰는 무기. 화력(dps)을 지켜 한 발 피해를 거꾸로 셈한다."""
        d = self.guns[role]
        base = self.stats[d["unit"]]
        src = self.by_id.get(base["subunit1"], base) if base["ground_weapon"] >= 130 else base
        k = "air" if air else "ground"
        if src.get(k + "_weapon", 130) >= 130:
            return None
        cooldown = src.get(k + "_cooldown") or src["ground_cooldown"]
        hits = max(1, src[k + "_hits"]) * (src["air_dmg_factor"] if air else src["ground_dmg_factor"])
        damage = max(1, round((d.get("air_dps") or d["dps"] if air else d["dps"]) * cooldown / FPS / hits))
        return {"weapon": src[k + "_weapon"], "damage": damage, "hits": hits, "cooldown": cooldown,
                "bonus": max(1, round(damage * self.rules["upgrade"]["percent"] / 100)),
                "range": src[k + "_range"] + REACH.get(d["unit"], (0, 0))[1],
                "type": src[k + "_dmg_type"], "line": src[k + "_dmg_upgrade"], "holder": src["name"]}

    def lines(self):
        """상점 유닛이 쓰는 강화 계열을 나온 차례대로."""
        return list(dict.fromkeys(self.gun(r)["line"] for r in self.shop))


def add_options(ap):
    ap.add_argument("--theme", default=os.path.join(DATA, "theme.json"), help="제목·이름·안내문 파일")
    ap.add_argument("--roles", default=os.path.join(DATA, "roles.json"), help="상점 유닛 파일")
    ap.add_argument("--rounds", default=os.path.join(DATA, "rounds.json"), help="적·라운드·돈 파일")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛",
                    help="역할의 유닛을 바꾼다. 여러 번 쓸 수 있다")
    ap.add_argument("--set", action="append", default=[], metavar="이름=값",
                    help="rounds.json 의 맨 위 숫자를 바꾼다 (예: stack_limit=30)")


def load(args) -> Config:
    def read(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    roles, rules, theme = read(args.roles), read(args.rounds), read(args.theme)
    cli = scmap.Cli("", None)
    cfg = Config(roles, rules, theme, json.loads(cli.run("unit-stats", cli.install, "--json")))
    for item in args.unit:
        role, _, unit = (s.strip() for s in item.partition("="))
        slot = (roles["runner"] if role == "runner" else cfg.guns.get(role) or rules["foes"].get(role))
        if slot is None:
            raise CliError(f"모르는 역할 '{role}'. 쓸 수 있는 역할: "
                           + ", ".join(["runner", *cfg.guns, *rules["foes"]]))
        slot["unit"] = _unit_name(cfg, unit)
    for item in args.set:
        key, _, value = (s.strip() for s in item.partition("="))
        if not isinstance(rules.get(key), (int, float)):
            raise CliError(f"'{key}' 은(는) 바꿀 수 있는 숫자가 아닙니다. 쓸 수 있는 이름: "
                           + ", ".join(k for k, v in rules.items() if isinstance(v, (int, float))))
        rules[key] = float(value) if "." in value else int(value)
    check(cfg)
    return cfg


def _unit_name(cfg, text):
    if text.isdigit() and int(text) in cfg.by_id:
        return cfg.by_id[int(text)]["name"]
    for name in cfg.stats:
        if name.lower() == text.lower():
            return name
    raise CliError(f"모르는 유닛 '{text}'. `splash-cli unit-stats` 의 이름이나 번호를 씁니다.")


def check(cfg: Config):
    """바꾸면 놀이가 깨지는 값을 맵을 만들기 전에 막는다."""
    bad, rules = [], cfg.rules
    foes = rules["foes"]
    pieces = {"runner": cfg.roles["runner"]["unit"], **{r: d["unit"] for r, d in cfg.guns.items()},
              **{r: d["unit"] for r, d in foes.items()}}
    seen = {}
    for role, unit in pieces.items():
        st = cfg.stats.get(unit)
        if st is None:
            bad.append(f"{role}: 모르는 유닛 {unit}")
        elif st["id"] >= 106 or st["speed"] <= 0 or unit in scmap.CRASHING_UNITS or unit in NEVER:
            bad.append(f"{role}: {unit} 은(는) 스스로 걸어 다니며 살아 있는 유닛이 아닙니다")
        if unit in seen:
            bad.append(f"{role} 과(와) {seen[unit]} 이(가) 같은 유닛입니다. 이름과 체력이 종류마다 하나라 섞입니다")
        seen[unit] = role
        if role not in cfg.theme["names"]:
            bad.append(f"theme 의 names 에 {role} 이(가) 없습니다")
    if bad:
        raise CliError("; ".join(bad))
    if cfg.stats[pieces["runner"]]["flyer"]:
        bad.append("runner: 나는 유닛은 남의 판매대까지 갈 수 있습니다")
    weapons = {}
    for role, d in cfg.guns.items():
        g, st = cfg.gun(role), cfg.stats[d["unit"]]
        if g is None:
            bad.append(f"{role}: {d['unit']} 은(는) 땅을 쏘는 무기가 없습니다"); continue
        if g["range"] < 160 and not st["flyer"]:
            bad.append(f"{role}: 사거리 {g['range'] / 32:g}칸으로는 언덕에서 길에 닿지 않습니다 (5칸 필요)")
        for w in (g, cfg.gun(role, True)):
            if w and weapons.setdefault(w["weapon"], role) != role:
                bad.append(f"{role} 과(와) {weapons[w['weapon']]} 이(가) 같은 무기를 써서 피해를 따로 줄 수 없습니다")
        if role in cfg.shop:
            if st["flyer"]:
                bad.append(f"{role}: 나는 유닛은 자리를 고를 필요가 없고 남의 언덕으로 갑니다")
            if g["line"] not in LINES:
                bad.append(f"{role}: {d['unit']} 의 공격력을 올리는 건물을 놓을 수 없습니다")
    if len(cfg.shop) != 4:
        bad.append("상점 유닛은 넷이어야 합니다 (판매대가 넷)")
    if all(cfg.gun(r, True) is None for r in cfg.shop) and any(cfg.stats[f["unit"]]["flyer"] for f in foes.values()):
        bad.append("나는 적이 나오는데 공중을 쏘는 상점 유닛이 없습니다")
    for role, f in foes.items():
        st = cfg.stats[f["unit"]]
        if st["permanent_cloak"] or "Dark Templar" in f["unit"]:
            bad.append(f"{role}: {f['unit']} 은(는) 늘 숨어 있어 아무도 못 칩니다")
        for k in ("ground_weapon", "air_weapon"):
            if st[k] in weapons:
                bad.append(f"{role}: {weapons[st[k]]} 와(과) 같은 무기를 써서 적의 피해만 0 으로 만들 수 없습니다")
        if not 1 <= f["hp"] <= 9999:
            bad.append(f"{role}: 체력은 1~9999 입니다")
    used = set()
    for n, wave in enumerate(rules["rounds"], 1):
        total = sum(c for _, c in wave)
        if total * rules["spawn_gap_seconds"] > cfg.seconds(n) * .75:
            bad.append(f"{n}라운드: {total}기가 라운드의 4분의 3 안에 다 나오지 못합니다")
        for foe, count in wave:
            if foe not in foes:
                bad.append(f"{n}라운드: 모르는 적 {foe}")
            if cfg.is_boss(foe) and (count != 1 or foe in used):
                bad.append(f"{n}라운드: 두목은 한 번, 한 기만 나와야 합니다")
            used.add(foe)
    if not cfg.boss_of(len(rules["rounds"])):
        bad.append("마지막 라운드에는 두목이 있어야 합니다")
    if len(rules["luck"]["outcomes"]) != 8:
        bad.append("운 시험의 결과는 여덟 가지여야 합니다 (스위치 셋)")
    if not 0 < rules["warn_at"] < rules["stack_limit"]:
        bad.append("warn_at 은 stack_limit 보다 작아야 합니다")
    if '\\"' in json.dumps(cfg.theme, ensure_ascii=False):
        bad.append("theme 의 글에는 큰따옴표를 쓸 수 없습니다")
    if bad:
        raise CliError("; ".join(bad))


# --- 트리거 -----------------------------------------------------------

def trig(owners, conds, acts, once=False):
    owners = [owners] if isinstance(owners, str) else owners
    acts = list(acts) + ([] if once else ["Preserve Trigger()"])
    if len(acts) > 64 or len(conds) > 16:
        raise CliError("트리거 하나에 조건 16개, 동작 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def loc(p, key):
    return f"{p}-{key}"


def slots(cfg):
    """죽음 수 칸. 사람 칸과 시스템(P8) 칸은 주인이 달라 같은 유닛을 나눠 쓴다."""
    lines = {b for n in cfg.lines() for b in LINES[n]}
    play = {d["unit"] for d in cfg.guns.values()} | {f["unit"] for f in cfg.rules["foes"].values()} | lines
    res = scmap.MapResources(play)
    # 유닛을 바꾸면 쓸 수 있는 칸이 줄 수 있다. 그때는 이 맵에 나오지 않는 동물의 칸을 쓴다.
    spare = iter(sorted(SPARE - play))
    v = {}
    for k in ("state", "seen", "job", "luck", "owned", "warn"):
        try:
            v[k] = res.counter(k)
        except CliError:
            v[k] = next(spare)
    return v | {"round": v["state"], "left": v["seen"], "gap": v["job"]}


ALIVE, OUT, WON = 1, 2, 3            # state 칸의 값. 0 은 들어오지 않은 자리
PAY, ROLL = 1, 2                     # job 칸의 값


def triggers(cfg: Config) -> list[str]:
    rules, V = cfg.rules, slots(cfg)
    foes, rounds = rules["foes"], rules["rounds"]
    people = range(1, HUMANS + 1)
    humans = [f"Player {p}" for p in people]
    raider = {p: f"Player {p + HUMANS}" for p in people}       # 사람마다 자기 적이 따로 있다
    me, last = "Current Player", len(rounds)
    runner = cfg.roles["runner"]["unit"]
    msg = lambda s: f'Display Text Message(Always Display, "{s}")'
    say = lambda key, **kw: msg(cfg.say(key, **kw))
    ore = lambda how, n, who=me: f'Set Resources("{who}", {how}, {n}, ore)'
    put = lambda who, k, how, n: f'Set Deaths("{who}", "{V[k]}", {how}, {n})'
    has = lambda who, k, how, n: f'Deaths("{who}", "{V[k]}", {how}, {n})'
    timer = lambda s: f"Set Countdown Timer(Set To, {round(s / TIMER)})"
    out = scmap.hyper_triggers(SYSTEM) + scmap.part_ally_humans(humans)

    # 준비. 카운트다운을 먼저 걸어야 0 으로 읽혀 1라운드가 바로 열리지 않는다.
    out.append(trig(SYSTEM, ["Always()"], [timer(rules["prep_seconds"])], once=True))
    out.append(trig(humans, ["Always()"], [
        put(me, "state", "Set To", ALIVE), ore("Set To", rules["start_ore"]),
        f'Set Mission Objectives("{objectives(cfg)}")',
        "Leaderboard Computer Players(disabled)",
        f'Leader Board Points("{cfg.theme["leaderboard"].format(limit=rules["stack_limit"])}", Custom)',
        *(msg(cfg.text(s.format(cap=rules["unit_cap"], first=cfg.wave(1)))) for s in cfg.theme["messages"]["start"]),
    ], once=True))
    # 들어오지 않은 자리의 물건을 치운다.
    for p in people:
        out.append(trig(SYSTEM, ["Elapsed Time(At least, 3)", has(f"Player {p}", "state", "Exactly", 0)],
                        [f'Remove Unit("Player {p}", "Any unit")'], once=True))

    # 라운드가 끝나는 순간: 두목을 못 잡은 사람을 먼저 가려내고, 그다음 라운드를 넘긴다.
    done = "Countdown Timer(At most, 0)"
    for n in range(1, last + 1):
        if boss := cfg.boss_of(n):
            for p in people:
                out.append(trig(SYSTEM, [done, has(SYSTEM, "round", "Exactly", n), has(f"Player {p}", "state", "Exactly", ALIVE),
                                         f'Command("{raider[p]}", "{foes[boss]["unit"]}", At least, 1)'],
                                [put(f"Player {p}", "state", "Set To", OUT), put(f"Player {p}", "job", "Set To", 9)]))
    # 마지막 라운드: 시간이 다 되었거나, 모두의 길이 비었으면 남은 사람이 함께 이긴다.
    cleared = [has(SYSTEM, "left", "Exactly", 0), has(SYSTEM, "gap", "Exactly", 0),
               *(f'Command("{raider[p]}", "Any unit", Exactly, 0)' for p in people)]
    for p in people:
        for end in ([done], cleared):
            out.append(trig(SYSTEM, [has(SYSTEM, "round", "Exactly", last), has(f"Player {p}", "state", "Exactly", ALIVE), *end],
                            [put(f"Player {p}", "state", "Set To", WON)]))
    for n, wave in enumerate(rounds, 1):
        out.append(trig(SYSTEM, [done, has(SYSTEM, "round", "Exactly", n - 1)],
                        [put(SYSTEM, "round", "Set To", n), put(SYSTEM, "left", "Set To", sum(c for _, c in wave)),
                         put(SYSTEM, "gap", "Set To", 0), timer(cfg.seconds(n))], once=True))

    # 적 내보내기. 살아 있는 사람마다 자기 길에 한 기씩, 같은 때에 나온다.
    for n, wave in enumerate(rounds, 1):
        hi = sum(c for _, c in wave)
        for foe, count in wave:
            for p in people:
                out.append(trig(SYSTEM, [has(SYSTEM, "round", "Exactly", n), has(SYSTEM, "gap", "Exactly", 0),
                                         has(SYSTEM, "left", "At most", hi), has(SYSTEM, "left", "At least", hi - count + 1),
                                         has(f"Player {p}", "state", "Exactly", ALIVE)],
                                [f'Create Unit("{raider[p]}", "{foes[foe]["unit"]}", 1, "{loc(p, "way0")}")',
                                 f'Set Score("Player {p}", Add, 1, Custom)']))
            hi -= count
    gap = round(rules["spawn_gap_seconds"] / PASS)
    out.append(trig(SYSTEM, [has(SYSTEM, "gap", "Exactly", 0), has(SYSTEM, "left", "At least", 1)],
                    [put(SYSTEM, "left", "Subtract", 1), put(SYSTEM, "gap", "Set To", gap + 1)]))
    out.append(trig(SYSTEM, [has(SYSTEM, "gap", "At least", 1)], [put(SYSTEM, "gap", "Subtract", 1)]))

    for p in people:
        who, foe = f"Player {p}", raider[p]
        step = lambda i: loc(p, f"way{i % len(layout.WAY)}")
        out.append(trig(SYSTEM, ["Always()"],
                        [f'Order("{foe}", "Any unit", "{step(i)}", "{step(i + 1)}", move)' for i in range(len(layout.WAY))]))
        # 처치 보상. 적의 주인이 사람마다 달라 누구 몫인지 헷갈리지 않는다.
        for f in foes.values():
            out.append(trig(SYSTEM, [f'Deaths("{foe}", "{f["unit"]}", At least, 1)'],
                            [f'Set Deaths("{foe}", "{f["unit"]}", Subtract, 1)', ore("Add", f["ore"], who),
                             f'Set Score("{who}", Subtract, 1, Custom)']))
        out.append(trig(SYSTEM, [has(who, "state", "Exactly", ALIVE),
                                 f'Command("{foe}", "Any unit", At least, {rules["stack_limit"]})'],
                        [put(who, "state", "Set To", OUT)]))
        out.append(trig(SYSTEM, [has(who, "state", "Exactly", OUT)], [f'Remove Unit("{foe}", "Any unit")']))
        out.append(trig(who, [has(me, "warn", "Exactly", 0), f'Command("{foe}", "Any unit", At least, {rules["warn_at"]})'],
                        [put(me, "warn", "Set To", 1), say("warn", n=rules["warn_at"], limit=rules["stack_limit"])]))
        out.append(trig(who, [has(me, "warn", "Exactly", 1), f'Command("{foe}", "Any unit", At most, {rules["warn_at"] // 2})'],
                        [put(me, "warn", "Set To", 0)]))
        out += shop(cfg, V, p, runner)

    # 라운드가 열리면 사람마다 한 번: 알림, 이자, 정해진 돈.
    for n in range(1, last + 1):
        acts = [put(me, "seen", "Set To", n), put(me, "job", "Set To", PAY), put(me, "luck", "Set To", 0),
                say("round", n=n, wave=cfg.wave(n))]
        if cfg.boss_of(n):
            acts.append(say("final" if n == last else "boss"))
        if n < last:
            acts.append(say("next", wave=cfg.wave(n + 1)))
        out.append(trig(humans, [has(SYSTEM, "round", "Exactly", n), has(me, "seen", "Exactly", n - 1),
                                 has(me, "state", "Exactly", ALIVE)], acts))
    it = rules["interest"]
    top = it["max"] // it["ore"]
    for k in range(top, 0, -1):
        conds = [has(me, "job", "Exactly", PAY), f'Accumulate("{me}", At least, {k * it["per"]}, ore)']
        out.append(trig(humans, conds, [put(me, "job", "Set To", 0), ore("Add", k * it["ore"] + rules["round_ore"]),
                                        say("interest", ore=k * it["ore"])]))
    out.append(trig(humans, [has(me, "job", "Exactly", PAY)], [put(me, "job", "Set To", 0), ore("Add", rules["round_ore"])]))

    # 끝.
    out.append(trig(humans, [has(me, "state", "Exactly", OUT), has(me, "job", "Exactly", 9)],
                    [say("lost_boss"), "Defeat()"], once=True))
    out.append(trig(humans, [has(me, "state", "Exactly", OUT), has(me, "job", "At most", 8)],
                    [say("lost_stack", limit=rules["stack_limit"]), "Defeat()"], once=True))
    out.append(trig(humans, [has(me, "state", "Exactly", WON)], [say("won"), "Victory()"], once=True))
    return out


def shop(cfg, V, p, runner):
    """한 사람의 판매대·운 시험대·전역 발판. 심부름꾼을 돌려보내므로 한 번에 한 번만 값이 나간다."""
    rules, who, me = cfg.rules, f"Player {p}", "Current Player"
    put = lambda k, how, n: f'Set Deaths("{me}", "{V[k]}", {how}, {n})'
    has = lambda k, how, n: f'Deaths("{me}", "{V[k]}", {how}, {n})'
    say = lambda key, **kw: f'Display Text Message(Always Display, "{cfg.say(key, **kw)}")'
    ore = lambda how, n: f'Set Resources("{me}", {how}, {n}, ore)'
    on = lambda pad: f'Bring("{me}", "{runner}", "{loc(p, pad)}", At least, 1)'
    back = lambda pad: f'Move Unit("{me}", "{runner}", All, "{loc(p, pad)}", "{loc(p, "home")}")'
    rich = lambda n: f'Accumulate("{me}", At least, {n}, ore)'
    poor = lambda n: f'Accumulate("{me}", At most, {n - 1}, ore)'
    make = lambda role: f'Create Unit("{me}", "{cfg.guns[role]["unit"]}", 1, "{loc(p, "enlist")}")'
    out = []
    for i, (role, d) in enumerate(cfg.shop.items(), 1):
        pad, cap = f"shop{i}", rules["unit_cap"]
        out.append(trig(who, [on(pad), has("owned", "At least", cap)], [back(pad), say("full")]))
        out.append(trig(who, [on(pad), poor(d["price"])], [back(pad), say("poor", price=d["price"])]))
        out.append(trig(who, [on(pad), rich(d["price"]), has("owned", "At most", cap - 1)],
                        [back(pad), ore("Subtract", d["price"]), put("owned", "Add", 1), make(role),
                         say("bought", name=cfg.name(role))]))
    for role, d in cfg.guns.items():
        out.append(trig(who, [f'Bring("{me}", "{d["unit"]}", "{loc(p, "retire")}", At least, 1)'],
                        [f'Remove Unit At Location("{me}", "{d["unit"]}", 1, "{loc(p, "retire")}")',
                         ore("Add", cfg.refund(role)), say("sold", name=cfg.name(role), ore=cfg.refund(role)),
                         *([put("owned", "Subtract", 1)] if role in cfg.shop else [])]))
    luck = rules["luck"]
    out.append(trig(who, [on("luck"), has("luck", "At least", 1)], [back("luck"), say("luck_used")]))
    out.append(trig(who, [on("luck"), poor(luck["price"])], [back("luck"), say("poor", price=luck["price"])]))
    out.append(trig(who, [on("luck"), rich(luck["price"]), has("luck", "Exactly", 0)],
                    [back("luck"), ore("Subtract", luck["price"]), put("luck", "Set To", 1), put("job", "Set To", ROLL),
                     *(f'Set Switch("Switch{i}", randomize)' for i in (1, 2, 3))]))
    for i, gift in enumerate(luck["outcomes"]):
        bits = [f'Switch("Switch{b + 1}", {"set" if i >> b & 1 else "not set"})' for b in range(3)]
        if gift == "elite":
            acts = [make(cfg.roles["elite"]["id"]), say("luck_elite", name=cfg.name(cfg.roles["elite"]["id"]))]
        else:
            acts = [ore("Add", gift), say("luck_ore", ore=gift)] if gift else [say("luck_none")]
        out.append(trig(who, [has("job", "Exactly", ROLL), *bits], [put("job", "Set To", 0), *acts]))
    return out


def objectives(cfg):
    r = cfg.rules
    kw = dict(rounds=len(r["rounds"]), limit=r["stack_limit"], per=r["interest"]["per"], interest=r["interest"]["ore"],
              max=r["interest"]["max"], luck=r["luck"]["price"])
    lines = [cfg.text(s.format(**kw)) for s in cfg.theme["objectives"]]
    for role, d in cfg.shop.items():
        g, up = cfg.gun(role), cfg.gun(role, True)
        air = "air_no" if up is None else "air_best" if "air_dps" in d else "air_yes"
        lines.append(cfg.text(cfg.theme["shop_line"]).format(
            name=cfg.name(role), price=d["price"], damage=cfg.theme["damage"][KINDS[g["type"]]],
            range=round(g["range"] / 32),
            air=cfg.theme[air].format(damage=cfg.theme["damage"][KINDS[(up or g)["type"]]])))
    return "\r\n".join(lines)


# --- 조립 --------------------------------------------------------------

def build(cfg: Config, path: str):
    cli = scmap.new_map(path, layout.WIDTH, layout.HEIGHT, layout.TILESET, terrain="Tar", melee=False)
    layout.paint(cli)
    layout.dress(cli)
    scmap.setup_usemap_players(cli, HUMANS, list(range(HUMANS + 1, 2 * HUMANS + 1)), "terran", "zerg")
    for i, name in enumerate(cfg.theme["forces"], 1):
        cli.edit("force", "set", path, str(i), "--name", name, "--random-allies", "off")
    cli.set_map_name(cfg.text(cfg.theme["title"]), cfg.text(cfg.theme["description"]))
    px = lambda v: str(round(v * 32))

    def put(unit, x, y, owner):
        cli.edit("unit", "place", path, unit, px(x), px(y), "--owner", str(owner))

    def middle(p, key):
        l, t, r, b = box(p, layout.BOXES[key])
        return (l + r) / 2, (t + b) / 2

    for p in range(1, HUMANS + 1):
        for key, rect in layout.BOXES.items():
            cli.edit("location", "add", path, *map(px, box(p, rect)), "--name", loc(p, key))
        put("Start Location", *middle(p, "home"), p)
        put(cfg.roles["runner"]["unit"], *middle(p, "home"), p)
        for x, y in layout.REVEAL:
            put("Map Revealer", *spot(p, x, y), p)
        for i, (role, d) in enumerate(cfg.shop.items(), 1):
            x, y = middle(p, f"shop{i}")
            put(PADS["shop"], x, y, p)
            put(d["unit"], x, y - 2, 12)                          # 견본
        put(PADS["luck"], *middle(p, "luck"), p)
        put(PADS["retire"], *middle(p, "retire"), p)
        for unit, (x, y) in zip(yard(cfg), layout.yard(len(yard(cfg)))):
            st = cfg.stats[unit]
            X, Y = spot(p, x, y)
            # 건물은 칸에 맞춰 선다. 너비가 홀수면 가운데가 반 칸 어긋난다.
            snap = lambda v, n: math.floor(v) + (.5 if n % 2 else 0)
            put(unit, snap(X, st["place_w"]), snap(Y, st["place_h"]), p)
        put("Start Location", *middle(p, "way3"), p + HUMANS)

    settings(cfg, cli)
    cli.apply_triggers(scmap.TRIGGER_SEP.join(triggers(cfg)))
    cli.apply_briefing(scmap.briefing_text([cfg.text(s) for s in cfg.theme["briefing"]], objectives(cfg).split("\r\n")[0],
                                           portraits=[(next(iter(cfg.shop.values()))["unit"], 0)]))
    cli.edit("unitdef", "sync-weapons", path, cli.install)
    set_weapons(cli, weapon_table(cfg))
    return cli


def yard(cfg):
    """강화 건물 목록. 계열마다 공격 건물 하나와 2단계부터 필요한 건물. 같은 건물은 한 번만."""
    lines = sorted(cfg.lines(), reverse=True)              # 수정탑의 힘이 닿게 프로토스 건물을 맨 앞에 모은다
    out = ["Protoss Pylon"] if 13 in lines else []
    return list(dict.fromkeys(out + [b for n in lines for b in LINES[n]]))


def settings(cfg, cli):
    path = cli.path

    def define(unit, name, hp=None, armor=None):
        st = cfg.stats[unit]
        cli.edit("unitdef", "set", path, unit, "--default", "off", "--hp", str(hp or max(1, st["hp"])),
                 "--shields", str(0 if hp else st["shields"]), "--armor", str(st["armor"] if armor is None else armor),
                 "--build-time", str(st["build_time"]), "--minerals", str(st["minerals"]), "--gas", str(st["gas"]),
                 *(["--name", name] if name else []))
    define(cfg.roles["runner"]["unit"], cfg.name("runner"))
    for role, d in cfg.guns.items():
        define(d["unit"], cfg.name(role))
        turret = cfg.stats[d["unit"]]["subunit1"]
        if turret < 228:                                          # 포탑 유닛의 무기는 포탑 쪽 설정을 따른다
            define(cfg.by_id[turret]["name"], None)
    for role, f in cfg.rules["foes"].items():
        define(f["unit"], cfg.name(role), f["hp"], f["armor"])
    for pad, unit in PADS.items():
        cli.edit("unitdef", "set", path, unit, "--name", cfg.name(f"pad_{pad}"))
    # 건물에서 유닛을 만들거나 기술을 써서 상점을 건너뛰지 못하게 한다.
    for unit in yard(cfg) + ["Terran Covert Ops", "Terran Physics Lab", "Zerg Drone", "Zerg Overlord"]:
        cli.edit("unitdef", "set", path, unit, "--buildable", "none", "--uses-default", "none")
    for t in range(44):
        cli.edit("tech", "set", path, str(t), "--uses-default", "none", "--available", "none", "--researched", "none")
    up = cfg.rules["upgrade"]
    reach = {REACH[d["unit"]][0] for d in cfg.shop.values() if d["unit"] in REACH}
    # 0~15 는 마당의 건물에서 올릴 수 있는 공격력·방어력이다. 나머지는 연구할 건물이 맵에 없다.
    for n in sorted({*range(16), *reach}):
        if n in cfg.lines():
            cli.edit("upgrade", "set", path, str(n), "--default-costs", "off", "--minerals", str(up["ore"]),
                     "--mineral-factor", str(up["step"]), "--gas", "0", "--gas-factor", "0",
                     "--time", str(up["seconds"]), "--time-factor", "0", "--start-level", "0", "--max-level", str(up["levels"]))
        else:
            lv = "1" if n in reach else "0"
            cli.edit("upgrade", "set", path, str(n), "--start-level", lv, "--max-level", lv)


def weapon_table(cfg):
    """무기 번호 → (피해, 강화 한 단계). 적의 무기는 0 으로 만들어 건물도 사람도 다치지 않는다."""
    table = {}
    for f in cfg.rules["foes"].values():
        st = cfg.stats[f["unit"]]
        for w in (st["ground_weapon"], st["air_weapon"]):
            if w < 130:
                table[w] = (0, 0)
    for role in cfg.guns:
        for g in (cfg.gun(role), cfg.gun(role, True)):
            if g:
                table[g["weapon"]] = (g["damage"], g["bonus"])
    return table


def set_weapons(cli, table):
    """UNIx·UNIS 의 무기 피해와 강화 칸을 고친다. CLI 에 이 칸을 정하는 명령이 없다."""
    chk = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        pos = 0
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            count = {b"UNIx": 130, b"UNIS": 100}.get(tag)
            if count:
                base = pos + 8 + 228 * 16              # 기본값·체력·방패·방어·시간·값·이름 칸 다음
                for w, (dmg, bonus) in table.items():
                    if w < count:
                        struct.pack_into("<H", raw, base + w * 2, dmg)
                        struct.pack_into("<H", raw, base + (count + w) * 2, bonus)
            pos += 8 + size
        with open(chk, "wb") as f:
            f.write(raw)
        out = cli.path + ".tmp" + os.path.splitext(cli.path)[1]
        cli.run("roundtrip", chk, out)
        os.replace(out, cli.path)
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
