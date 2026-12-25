"""random-draw-defense 의 알맹이: 데이터 읽기·검사, 판 배치, 트리거, 맵 조립.

지형과 배치는 여기서 셈으로 만든다. 글은 theme.json, 유닛은 roles.json,
라운드와 돈은 rounds.json 에만 있다. 이 파일에는 화면에 나오는 글을 적지 않는다.
"""
from __future__ import annotations

import collections
import functools
import json
import os
import random
import re
import struct
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.join(HERE, "data")
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "scripts")))
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

# --- 판 (한 사람 몫 32x32 칸, 단위는 타일) ---
ARENA = 32
HUMANS = 4
LANE_W = 4
LANE_CENTER, LANE_FAR = 4, 28        # 고리 길 가운데 선
PLATFORM = (7, 24)                   # 방어 유닛이 서는 단 (끝 칸 포함)
ENEMY, SYSTEM = "Player 7", "Player 8"
TILESET = 1                          # Space Platform. 아래 넷은 고도가 모두 같다
TILE_VOID, TILE_LANE, TILE_FLOOR, TILE_PAD = 2, 4, 6, 16   # 타일 그룹

# 칸 안의 자리: (왼쪽, 위, 오른쪽, 아래)
BOXES = {
    "arena": (0, 0, 32, 32),
    "c0": (2, 2, 6, 6), "c1": (26, 2, 30, 6), "c2": (26, 26, 30, 30), "c3": (2, 26, 6, 30),
    "pick0": (10, 9, 13, 11), "pick1": (14.5, 9, 17.5, 11), "pick2": (19, 9, 22, 11),
    "draw": (10, 13, 13, 15), "home": (15, 12, 17, 14), "sell": (19, 13, 22, 15),
    "merge": (13, 15, 19, 19), "out": (13, 20, 19, 23),
}
PADS = {"draw": "Terran Beacon", "pick": "Zerg Beacon", "sell": "Protoss Beacon"}

# --- 죽음 수를 변수로 쓰는 유닛. 맵에 나오지 않는 건물만 쓴다 ---
V_ROUND = "Terran Academy"        # SYSTEM 칸: 지금 라운드
V_QUEUE = "Terran Armory"         # 사람 칸: 아직 안 나온 적
V_GAP = "Terran Machine Shop"     # 사람 칸: 다음 적까지 남은 바퀴
V_LAST = "Terran Control Tower"   # 사람 칸: 마지막 라운드가 시작됐는가

# 피해 형태 × 크기(1 작음, 2 중간, 3 큼). 표에 없는 일반 피해는 모두 1.0 이다.
DAMAGE_FACTOR = {1: {1: .5, 2: .75, 3: 1.0}, 2: {1: 1.0, 2: .5, 3: .25}}

UNIX_WEAPONS = {"UNIx": 130, "UNIS": 100}

# 사람에게 열어 줄 기술. 나머지는 모두 막는다. 막은 기술과 까닭은 NOTES.md 에 있다.
# 방어 유닛은 무적이고 회복이 없어서 체력이 곧 남은 스팀팩 횟수다. 한 번에 10 이 깎이고 10 이하면 못 쓴다.
STIM, LOCKDOWN, BURROW = 0, 1, 11
STIM_COST, STIM_FRAMES, STIMS = 10, 37 * 8, 3
STIM_UNITS = {"Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)"}
LOCKDOWN_HEROES = {"Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran"}
BURROW_UNITS = {"Zerg Lurker"}


class Config:
    def __init__(self, roles, rules, theme, stats):
        self.roles, self.rules, self.theme = roles, rules, theme
        self.stats = {v["name"]: {**v, "id": int(k)} for k, v in stats.items()}
        self.by_id = {int(k): v for k, v in stats.items()}

    def weapon(self, role):
        """역할의 지상 무기. 골리앗·전차는 포탑 유닛이 무기를 든다."""
        d = self.roles["defenders"][role]
        base = self.stats[d["unit"]]
        w = base
        if base["ground_weapon"] >= 130 and base["subunit1"] != 228:
            w = self.by_id[base["subunit1"]]
        cooldown, hits = max(1, w["ground_cooldown"]), max(1, w["ground_hits"])
        kind = w["ground_dmg_type"]
        # power 는 작은·중간·큰 적에게 주는 초당 피해의 평균이다. 유닛을 바꿔도 역할의
        # 화력이 그대로이도록 무기의 주기·타수·피해 형태에 맞춰 한 발의 피해를 거꾸로 셈한다.
        mean = sum(DAMAGE_FACTOR.get(kind, {}).get(s, 1.0) for s in (1, 2, 3)) / 3
        damage = max(1, round(d["power"] * cooldown * 42 / 1000 / hits / mean))
        return {"name": d["unit"], "damage": damage, "weapon": w["ground_weapon"],
                "range": w["ground_range"], "cooldown": cooldown, "hits": hits, "type": kind}

    def dps(self, role, size):
        """방어력 0 인 적에게 주는 초당 피해."""
        w = self.weapon(role)
        return (w["damage"] * DAMAGE_FACTOR.get(w["type"], {}).get(size, 1.0)
                * w["hits"] / w["cooldown"] * 1000 / 42)

    def power(self, role):
        """이 맵의 적 크기별 총 체력으로 가중한 초당 피해."""
        hp = collections.Counter()
        for r in self.rules["rounds"]:
            hp[self.stats[r["unit"]]["size"]] += r["count"] * r["hp"]
        return sum(self.dps(role, s) * n for s, n in hp.items()) / sum(hp.values())

    def stims(self, role):
        """스팀팩을 몇 번 쓸 수 있는가. 못 쓰는 유닛이면 0."""
        d = self.roles["defenders"][role]
        return d.get("stims", STIMS) if d["unit"] in STIM_UNITS else 0

    def open_techs(self):
        """지금 유닛 구성에서 쓸모가 있어 사람에게 여는 기술."""
        units = {d["unit"] for d in self.roles["defenders"].values()}
        out = set()
        if any(map(self.stims, self.roles["defenders"])):
            out.add(STIM)
        # 락다운은 기계 적에게만 듣는다.
        if units & LOCKDOWN_HEROES and any(self.stats[r["unit"]]["mechanical"] for r in self.rules["rounds"]):
            out.add(LOCKDOWN)
        # 러커는 버로우해야만 공격한다.
        if units & BURROW_UNITS:
            out.add(BURROW)
        return out

    def role_cost(self):
        """역할 하나에 들어가는 1등급 수 × 뽑기 값."""
        merges = {m["result"]: m["needs"] for m in self.roles["merges"]}

        def cost(r):
            if r in merges:
                return sum(cost(k) * n for k, n in merges[r].items())
            return self.rules["draw_cost"]
        return {r: cost(r) for r in self.roles["defenders"]}

    def unit_of(self, role):
        if role == "commander":
            return self.roles["commander"]["unit"]
        if role in self.roles["defenders"]:
            return self.roles["defenders"][role]["unit"]
        return next((r["unit"] for r in self.rules["rounds"] if r["id"] == role), None)

    def name(self, role):
        """역할 이름을 따로 적었으면 그것, 아니면 유닛을 부르는 이름, 그것도 없으면 영문 이름."""
        names, unit = self.theme["names"], self.unit_of(role)
        return self.text(names[role] if role in names else self.theme["unit_names"].get(unit, unit))

    def size(self, role):
        return self.theme["sizes"][self.stats[self.unit_of(role)]["size"] - 1]

    def strong(self, kind):
        """피해 형태가 kind(1 폭발형, 2 진동형)인 방어 유닛 이름."""
        return self.theme["list_join"].join(
            self.name(r) for r in self.roles["defenders"] if self.weapon(r)["type"] == kind)

    def stim_names(self):
        return self.theme["list_join"].join(self.name(r) for r in self.roles["defenders"] if self.stims(r))

    def text(self, s, **kw):
        base = {k: self.rules[k] for k in ("draw_cost", "pick_cost")}
        base.update(limit=self.rules["lane_limit"], rounds=len(self.rules["rounds"]))
        if "{commander}" in s:
            base["commander"] = self.name("commander")
        return s.format(**{**base, **kw})

    def say(self, key, **kw):
        return self.text(self.theme["messages"][key], **kw)


# --- 읽기와 검사 ---

def add_options(ap):
    ap.add_argument("--theme", default=os.path.join(DATA, "theme.json"), help="글 파일")
    ap.add_argument("--roles", default=os.path.join(DATA, "roles.json"), help="방어 유닛·뽑기·조합 파일")
    ap.add_argument("--rounds", default=os.path.join(DATA, "rounds.json"), help="라운드·돈 파일")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛",
                    help="역할의 유닛만 바꾼다. 여러 번 쓸 수 있다 (예: t1a=\"Terran Firebat\", r3=\"Zerg Drone\")")


def add_extra_options(ap):
    ap.add_argument("--extra-triggers", metavar="파일",
                    help="레시피 트리거 뒤에 붙일 트리거 글. @P@ 는 플레이어 1~4, @역할@ 은 그 역할의 유닛으로 바뀐다")
    ap.add_argument("--extra-objects", metavar="파일",
                    help="더할 로케이션·유닛·유닛 설정을 적은 JSON (NOTES.md 의 '더 얹을 때')")


def load_extra(cfg, triggers_path, objects_path):
    """얹을 것을 읽어 (트리거 목록, 물건) 으로 돌려준다. 겹치거나 비면 여기서 막는다."""
    objects = {"locations": [], "units": [], "unit_settings": []}
    if objects_path:
        with open(objects_path, encoding="utf-8") as f:
            given = json.load(f)
        if set(given) - set(objects):
            raise CliError(f"모르는 항목: {', '.join(set(given) - set(objects))}")
        objects.update(given)
    trigs = []
    if triggers_path:
        with open(triggers_path, encoding="utf-8") as f:
            parts = [t.strip() for t in re.split(r"^//-+//\s*$", f.read(), flags=re.M)]
        for t in filter(None, parts):
            if not t.startswith("Trigger("):
                raise CliError(f"추가 트리거는 Trigger( 로 시작해야 합니다: {t[:40]!r}")
            for p in range(1, HUMANS + 1) if "@P@" in t else (0,):
                trigs.append(_fill(cfg, t.replace("@P@", str(p))))
    names = {loc(p, k) for p in range(1, HUMANS + 1) for k in BOXES}
    for x in objects["locations"]:
        if x["name"] in names:
            raise CliError(f"이미 있는 로케이션 이름입니다: {x['name']}")
        names.add(x["name"])
    used = {cfg.unit_of(r) for r in ["commander", *cfg.roles["defenders"], *(r["id"] for r in cfg.rules["rounds"])]}
    for x in objects["units"] + objects["unit_settings"]:
        x["unit"] = _unit_name(cfg, _fill(cfg, x["unit"]))
    for x in objects["unit_settings"]:
        if x["unit"] in used:
            raise CliError(f"{x['unit']} 설정은 레시피가 이미 씁니다. roles.json 이나 rounds.json 에서 바꾸세요")
    return trigs, objects


def _fill(cfg, text):
    def unit(m):
        u = cfg.unit_of(m.group(1))
        if u is None:
            raise CliError(f"모르는 역할 {m.group()}")
        return u
    return re.sub(r"@(\w+)@", unit, text)


@functools.lru_cache(maxsize=1)
def unit_stats():
    """설치본의 units.dat·weapons.dat. 읽는 데 몇 초 걸릴 수 있어 한 번만 읽는다."""
    cli = scmap.Cli("")
    return json.loads(cli.run("unit-stats", cli.install, "--json"))


def load(args) -> Config:
    def read(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    roles, rules, theme = read(args.roles), read(args.rounds), read(args.theme)
    cfg = Config(roles, rules, theme, unit_stats())
    for item in args.unit:
        role, sep, unit = item.partition("=")
        if not sep:
            raise CliError(f"--unit 은 역할=유닛 꼴입니다: {item}")
        slot = _slot(cfg, role.strip())
        slot["unit"] = _unit_name(cfg, unit.strip())
    check(cfg)
    return cfg


def _slot(cfg, role):
    if role == "commander":
        return cfg.roles["commander"]
    if role in cfg.roles["defenders"]:
        return cfg.roles["defenders"][role]
    for r in cfg.rules["rounds"]:
        if r["id"] == role:
            return r
    raise CliError(f"모르는 역할 '{role}'. 쓸 수 있는 역할: commander, "
                   + ", ".join(list(cfg.roles["defenders"]) + [r["id"] for r in cfg.rules["rounds"]]))


def _unit_name(cfg, text):
    if text.isdigit() and int(text) in cfg.by_id:
        return cfg.by_id[int(text)]["name"]
    for name in cfg.stats:
        if name.lower() == text.lower():
            return name
    raise CliError(f"모르는 유닛 '{text}'. `splash-cli unit-stats` 의 이름이나 번호를 씁니다.")


# 포탑만 있는 유닛, 시즈 모드, 저절로 죽는 것. 어느 역할에 넣어도 비콘이나 길에서 제구실을 못 한다.
NOT_WALKING = {
    "Siege Tank Turret (Tank Mode)", "Siege Tank Turret (Siege Mode)", "Alan Schezar Turret", "Goliath Turret",
    "Edmund Duke Turret (Tank Mode)", "Edmund Duke Turret (Siege Mode)",
    "Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)",
    "Spider Mine", "Protoss Scarab", "Zerg Broodling", "Zerg Larva", "Zerg Egg",
}


def check(cfg: Config):
    """바꾸면 놀이가 깨지는 값을 맵을 만들기 전에 막는다."""
    bad = []
    roles, rules = cfg.roles, cfg.rules
    defs, rounds = roles["defenders"], rules["rounds"]
    pieces = [("commander", roles["commander"]["unit"])]
    pieces += [(r, d["unit"]) for r, d in defs.items()] + [(r["id"], r["unit"]) for r in rounds]
    owner = {}
    for role, unit in pieces:
        if unit not in cfg.stats:
            bad.append(f"{role}: 모르는 유닛 {unit}"); continue
        if unit in owner:
            bad.append(f"{role}, {owner[unit]}: 같은 유닛 {unit}. "
                       "이름·체력·피해가 유닛 종류마다 하나라 섞입니다")
        owner[unit] = role
        if unit in scmap.CRASHING_UNITS:
            bad.append(f"{role}: {unit} - 놓으면 게임이 튕깁니다")
        if cfg.stats[unit]["id"] >= 106 or cfg.stats[unit]["speed"] <= 0 or unit in NOT_WALKING:
            bad.append(f"{role}: {unit} - 혼자 걸어 다니는 유닛이 아닙니다")
    if bad:
        raise CliError("; ".join(bad))

    if cfg.stats[roles["commander"]["unit"]]["flyer"]:
        bad.append("commander: 나는 유닛은 단 밖으로 나가 비콘을 벗어납니다")
    weapons = {}
    for r in defs:
        w, st = cfg.weapon(r), cfg.stats[defs[r]["unit"]]
        if w["weapon"] >= 130:
            bad.append(f"{r}: {w['name']} - 지상 무기가 없습니다"); continue
        if w["range"] < 128:
            bad.append(f"{r}: {w['name']} 의 사거리 {w['range']/32:.1f}칸으로는 단에서 길에 닿지 않습니다 (4칸 필요)")
        if st["flyer"]:
            bad.append(f"{r}: {w['name']} - 날아서 남의 판으로 갈 수 있습니다")
        if w["weapon"] in weapons:
            bad.append(f"{r}, {weapons[w['weapon']]}: 무기가 같습니다. 피해를 따로 줄 수 없습니다")
        weapons[w["weapon"]] = r
        if not 0 <= defs[r].get("stims", STIMS) <= 100:
            bad.append(f"{r}: stims 는 0~100 입니다")
        if w["damage"] > 65535:
            bad.append(f"{r}: 한 발의 피해가 65535 를 넘습니다. power 를 낮추세요")
    for r in rounds:
        st = cfg.stats[r["unit"]]
        if st["flyer"]:
            bad.append(f"{r['id']}: 나는 적은 고리 길을 벗어나고 공중 무기가 없는 역할이 못 칩니다")
        if st["permanent_cloak"] or "Dark Templar" in r["unit"]:
            bad.append(f"{r['id']}: {r['unit']} - 늘 숨어 있어 아무도 못 칩니다")
        if not 1 <= r["hp"] <= 9999 or r["count"] < 1:
            bad.append(f"{r['id']}: 체력은 1~9999, 수는 1 이상입니다")
        # 여덟 바퀴가 카운트다운 1단위쯤이다. 라운드의 절반 안에 다 나와야 한다.
        if r["count"] * rules["spawn_gap_cycles"] / 8 > rules["round_time"] / 2:
            bad.append(f"{r['id']}: {r['count']}기가 라운드 절반 안에 다 나오지 못합니다")
    if len(roles["draw_slots"]) != 8 or any(s not in defs for s in roles["draw_slots"]):
        bad.append("draw_slots 는 있는 역할 8칸이어야 합니다 (스위치 셋 = 여덟 갈래)")
    if len(roles["direct_picks"]) != 3 or any(s not in defs for s in roles["direct_picks"]):
        bad.append("direct_picks 는 있는 역할 3개여야 합니다 (골라 뽑기 비콘이 셋)")
    needs = [collections.Counter(m["needs"]) for m in roles["merges"]]
    for m, n in zip(roles["merges"], needs):
        if m["result"] not in defs or any(k not in defs for k in n):
            bad.append(f"조합 {m} 에 없는 역할이 있습니다")
        if any(o is not n and not (o - n) for o in needs):
            bad.append(f"조합 {m['result']} 의 재료를 놓는 도중에 다른 조합이 먼저 됩니다")
    # 합쳐서 약해지면 조합이 함정이 된다. 적 크기마다 강하고 약한 것은 유닛의 개성이라
    # 두고, 이 맵에 나오는 적 체력의 비중으로 가중한 화력을 재료의 합과 견준다.
    if not bad:
        for m in roles["merges"]:
            before = sum(cfg.power(k) * v for k, v in m["needs"].items())
            if cfg.power(m["result"]) < before:
                bad.append(f"조합 {m['result']} 의 화력 {cfg.power(m['result']):.0f} < 재료의 합 "
                           f"{before:.0f}. power 를 올리세요")
    if not 0 < max(rules["warn_at"]) < rules["lane_limit"]:
        bad.append("warn_at 은 lane_limit 보다 작아야 합니다")
    for s in _strings(cfg.theme):
        hit = re.search(r"을\(를\)|를\(을\)|이\(가\)|가\(이\)|은\(는\)|는\(은\)|과\(와\)|와\(과\)|\(으\)로", s)
        if hit:
            bad.append(f"theme 의 글에 '{hit.group()}' 가 그대로 나옵니다: {s!r}")
    if '"' in "".join(_strings(cfg.theme)):
        bad.append('theme 의 글에는 큰따옴표를 쓸 수 없습니다')
    if bad:
        raise CliError("; ".join(bad))


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


# --- 트리거 ---

def trig(owners, conds, acts, once=False):
    owners = [owners] if isinstance(owners, str) else owners
    acts = list(acts) + ([] if once else ["Preserve Trigger()"])
    if len(acts) > 64 or len(conds) > 16:
        raise CliError("트리거 하나에 조건 16개, 동작 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def loc(p, key):
    return f"P{p} {key}"


def triggers(cfg: Config) -> list[str]:
    roles, rules = cfg.roles, cfg.rules
    defs, rounds = roles["defenders"], rules["rounds"]
    unit = {r: d["unit"] for r, d in defs.items()}
    boss = roles["commander"]["unit"]
    humans = [f"Player {p}" for p in range(1, HUMANS + 1)]
    me = "Current Player"
    say = lambda key, **kw: f'Display Text Message(Always Display, "{cfg.say(key, **kw)}")'
    ore = lambda how, n: f'Set Resources("{me}", {how}, {n}, ore)'
    out = []

    # 1. 준비. 카운트다운을 먼저 걸어야 0 으로 읽혀 1라운드가 바로 열리지 않는다.
    out.append(trig(ENEMY, ["Always()"], [f"Set Countdown Timer(Set To, {rules['prep_time']})"], once=True))
    out += scmap.hyper_triggers(SYSTEM)
    out += scmap.part_ally_humans(humans)
    out.append(trig(humans, ["Always()"], [
        ore("Set To", rules["start_ore"]),
        f'Set Mission Objectives("{objectives(cfg)}")',
        "Leaderboard Computer Players(disabled)",
        f'Leader Board Points("{cfg.say("leaderboard")}", Custom)',
        *(f'Display Text Message(Always Display, "{cfg.text(s)}")' for s in cfg.theme["messages"]["start"]),
        *([say("stim", names=cfg.stim_names())] if STIM in cfg.open_techs() else []),
    ], once=True))
    # 2. 추첨 스위치는 사람마다 자기 차례 맨 앞에서 새로 굴린다.
    out.append(trig(humans, ["Always()"],
                    [f'Set Switch("Switch{i}", randomize)' for i in (1, 2, 3)]
                    + [f'Set Invincibility("{me}", "Any unit", "Anywhere", enabled)']))

    # 3. 라운드 시계. 라운드 번호와 카운트다운만 바꾼다.
    for n, _ in enumerate(rounds, 1):
        t = rules["final_time" if n == len(rounds) else "round_time"]
        out.append(trig(ENEMY, [f'Deaths("{SYSTEM}", "{V_ROUND}", Exactly, {n - 1})',
                                "Countdown Timer(At most, 0)"],
                        [f'Set Deaths("{SYSTEM}", "{V_ROUND}", Set To, {n})',
                         f"Set Countdown Timer(Set To, {t})"], once=True))
    # 4. 적은 모퉁이마다 다음 모퉁이로 가라는 명령을 다시 받는다.
    out.append(trig(ENEMY, ["Always()"],
                    [f'Order("{ENEMY}", "Men", "{loc(p, f"c{i}")}", "{loc(p, f"c{(i + 1) % 4}")}", move)'
                     for p in range(1, HUMANS + 1) for i in range(4)]))

    # 5. 라운드가 열리면 사람마다 내보낼 수를 적는다. 빈 자리는 트리거가 돌지 않아 적도 없다.
    for n, r in enumerate(rounds, 1):
        last = n == len(rounds)
        acts = [f'Set Deaths("{me}", "{V_QUEUE}", Set To, {r["count"]})',
                f'Set Deaths("{me}", "{V_GAP}", Set To, 0)']
        if n > 1:
            acts.append(ore("Add", rules["round_income"]))
        if last:
            acts.append(f'Set Deaths("{me}", "{V_LAST}", Set To, 1)')
        show = lambda x: {"name": cfg.name(x["id"]), "count": x["count"], "size": cfg.size(x["id"])}
        acts.append(say("last_round" if last else "first_round" if n == 1 else "boss_round" if r.get("boss") else "round",
                        n=n, income=rules["round_income"], **show(r)))
        if not last:
            acts.append(say("next", **show(rounds[n])))
        out.append(trig(humans, [f'Deaths("{SYSTEM}", "{V_ROUND}", Exactly, {n})'], acts, once=True))
    for k in rules["kill_rewards"]:
        out.append(trig(humans, [f'Kill("{me}", "Men", At least, {k["kills"]})'],
                        [ore("Add", k["ore"]), say("reward", **k)], once=True))

    for p in range(1, HUMANS + 1):
        who, L = f"Player {p}", lambda key: loc(p, key)
        foes = lambda how, n: f'Bring("{ENEMY}", "Men", "{L("arena")}", {how}, {n})'
        # 6. 한 번에 한 기씩 간격을 두고 내보낸다.
        for n, r in enumerate(rounds, 1):
            out.append(trig(who, [f'Deaths("{SYSTEM}", "{V_ROUND}", Exactly, {n})',
                                  f'Deaths("{me}", "{V_QUEUE}", At least, 1)',
                                  f'Deaths("{me}", "{V_GAP}", Exactly, 0)'],
                            [f'Create Unit("{ENEMY}", "{r["unit"]}", 1, "{L("c0")}")',
                             f'Set Deaths("{me}", "{V_QUEUE}", Subtract, 1)',
                             f'Set Deaths("{me}", "{V_GAP}", Set To, {rules["spawn_gap_cycles"]})']))

        # 7. 뽑기. 조종 유닛을 돌려보내므로 한 번 밟으면 한 번만 값이 나간다.
        on = lambda pad: f'Bring("{me}", "{boss}", "{L(pad)}", At least, 1)'
        back = lambda pad: f'Move Unit("{me}", "{boss}", All, "{L(pad)}", "{L("home")}")'
        rich = lambda n: f'Accumulate("{me}", At least, {n}, ore)'
        poor = lambda n: f'Accumulate("{me}", At most, {n - 1}, ore)'
        make = lambda role: f'Create Unit("{me}", "{unit[role]}", 1, "{L("out")}")'
        c = rules["draw_cost"]
        for i, role in enumerate(roles["draw_slots"]):
            bits = [f'Switch("Switch{b + 1}", {"set" if i >> b & 1 else "not set"})' for b in range(3)]
            out.append(trig(who, [on("draw"), rich(c), *bits],
                            [back("draw"), ore("Subtract", c), make(role), say("drawn", name=cfg.name(role))]))
        out.append(trig(who, [on("draw"), poor(c)], [back("draw"), say("broke", cost=c)]))
        c = rules["pick_cost"]
        for i, role in enumerate(roles["direct_picks"]):
            out.append(trig(who, [on(f"pick{i}"), rich(c)],
                            [back(f"pick{i}"), ore("Subtract", c), make(role), say("picked", name=cfg.name(role))]))
            out.append(trig(who, [on(f"pick{i}"), poor(c)], [back(f"pick{i}"), say("broke", cost=c)]))
        for role, d in defs.items():
            out.append(trig(who, [f'Bring("{me}", "{unit[role]}", "{L("sell")}", At least, 1)'],
                            [f'Remove Unit At Location("{me}", "{unit[role]}", 1, "{L("sell")}")',
                             ore("Add", d["refund"]), say("sold", name=cfg.name(role), refund=d["refund"])]))
        # 8. 조합. 재료마다 정확한 수와 발판 위 전체 수를 함께 봐서 엉뚱한 유닛을 먹지 않는다.
        for m in roles["merges"]:
            total = sum(m["needs"].values())
            out.append(trig(who, [f'Bring("{me}", "{unit[k]}", "{L("merge")}", Exactly, {v})'
                                  for k, v in m["needs"].items()]
                            + [f'Bring("{me}", "Men", "{L("merge")}", Exactly, {total})'],
                            [f'Remove Unit At Location("{me}", "Men", All, "{L("merge")}")',
                             make(m["result"]), say("merged", name=cfg.name(m["result"]))]))

        # 9. 쌓인 수: 점수판, 경고, 패배.
        for lo in range(0, rules["lane_limit"], 5):
            out.append(trig(who, [foes("At least", lo), foes("At most", lo + 4)],
                            [f'Set Score("{me}", Set To, {lo}, Custom)']))
        for n in rules["warn_at"]:
            out.append(trig(who, [foes("At least", n)],
                            [say("warn", n=n)], once=True))
        clear = f'Remove Unit At Location("{ENEMY}", "Any unit", All, "{L("arena")}")'
        out.append(trig(who, [foes("At least", rules["lane_limit"])],
                        [say("lost"), clear, "Defeat()"], once=True))
        # 10. 끝. 마지막 적을 만든 바로 그 바퀴에는 아직 세지지 않을 수 있어 V_GAP 도 기다린다.
        out.append(trig(who, [f'Deaths("{me}", "{V_LAST}", Exactly, 1)',
                              f'Deaths("{me}", "{V_QUEUE}", Exactly, 0)',
                              f'Deaths("{me}", "{V_GAP}", Exactly, 0)', foes("Exactly", 0)],
                        [say("won"), "Victory()"], once=True))
        out.append(trig(who, [f'Deaths("{me}", "{V_LAST}", Exactly, 1)', "Countdown Timer(At most, 0)",
                              foes("At least", 1)], [say("timeout"), clear, "Defeat()"], once=True))
        out.append(trig(who, [f'Deaths("{me}", "{V_GAP}", At least, 1)'],
                        [f'Set Deaths("{me}", "{V_GAP}", Subtract, 1)']))
    return out


def objectives(cfg):
    th = cfg.theme
    lines = [cfg.text(x, strong_small=cfg.strong(2), strong_large=cfg.strong(1)) for x in th["objectives"]]
    for m in cfg.roles["merges"]:
        needs = th["recipe_join"].join(th["recipe_need"].format(name=cfg.name(k), n=v) for k, v in m["needs"].items())
        lines.append(th["recipe_line"].format(needs=needs, result=cfg.name(m["result"])))
    if STIM in cfg.open_techs():
        lines += ["", cfg.text(th["objective_stim"], names=cfg.stim_names())]
    return "\r\n".join(lines)


# --- 맵 조립 ---

def terrain_rows(cli):
    """우주 바닥 위에 고리 길과 가운데 단. 길과 단은 한 칸 우주로 갈려 있다."""
    tiles = scmap.tileset_tiles(cli, TILESET)
    # 같은 그룹의 변종을 섞어 한 타일이 바둑판처럼 되풀이되지 않게 한다. 씨앗은 고정이다.
    rng = random.Random(1)
    pool = {g: [t for t in range(g * 16, g * 16 + 16) if t in tiles]
            for g in (TILE_VOID, TILE_LANE, TILE_FLOOR, TILE_PAD)}
    lo, hi = LANE_CENTER - LANE_W // 2, LANE_FAR + LANE_W // 2 - 1
    mx0, my0, mx1, my1 = BOXES["merge"]

    def kind(x, y):
        if PLATFORM[0] <= x <= PLATFORM[1] and PLATFORM[0] <= y <= PLATFORM[1]:
            return TILE_PAD if mx0 <= x < mx1 and my0 <= y < my1 else TILE_FLOOR
        if lo <= x <= hi and lo <= y <= hi and min(x - lo, hi - x, y - lo, hi - y) < LANE_W:
            return TILE_LANE
        return TILE_VOID
    return [[rng.choice(pool[kind(x % ARENA, y % ARENA)]) for x in range(ARENA * 2)] for y in range(ARENA * 2)]


def origin(p):
    return ((p - 1) % 2 * ARENA, (p - 1) // 2 * ARENA)


def build(cfg: Config, path: str, extra=((), None)):
    extra_trigs, objects = extra[0], extra[1] or {"locations": [], "units": [], "unit_settings": []}
    cli = scmap.new_map(path, ARENA * 2, ARENA * 2, TILESET, melee=False)
    cli.paste_tiles(0, 0, terrain_rows(cli))
    scmap.setup_usemap_players(cli, HUMANS, [7, 8], "terran", "zerg")
    for i, name in enumerate(cfg.theme["forces"], 1):
        cli.edit("force", "set", path, str(i), "--name", name)
    cli.set_map_name(cfg.theme["title"], cfg.text(cfg.theme["description"]))

    def px(v):
        return round(v * 32)

    def put(unit, x, y, owner):
        cli.edit("unit", "place", path, unit, str(px(x)), str(px(y)), "--owner", str(owner))

    for p in range(1, HUMANS + 1):
        ox, oy = origin(p)
        center = {}
        for key, (l, t, r, b) in BOXES.items():
            cli.edit("location", "add", path, *(str(px(v)) for v in (ox + l, oy + t, ox + r, oy + b)),
                     "--name", loc(p, key))
            center[key] = (ox + (l + r) / 2, oy + (t + b) / 2)
        put("Start Location", *center["home"], p)
        put(cfg.roles["commander"]["unit"], *center["home"], p)
        # 방어 유닛을 놓기 전에도 자기 길이 보이게 한다. 조합 발판에는 두지 않는다.
        for x, y in ((8, 8), (24, 8), (8, 24), (24, 24)):
            put("Map Revealer", ox + x, oy + y, p)
        put(PADS["draw"], *center["draw"], 12)
        put(PADS["sell"], *center["sell"], 12)
        for i, role in enumerate(cfg.roles["direct_picks"]):
            x, y = center[f"pick{i}"]
            put(PADS["pick"], x, y, 12)
            put(cfg.roles["defenders"][role]["unit"], x, y - 1.75, 12)   # 견본
    for p, (x, y) in ((7, (4, 4)), (8, (36, 4))):
        put("Start Location", x, y, p)

    for role, unit, hp, armor in unit_settings(cfg):
        st = cfg.stats[unit]
        enemy = role not in cfg.roles and role not in cfg.roles["defenders"]
        cli.edit("unitdef", "set", path, unit, "--default", "off",
                 "--hp", str(st["hp"] if hp is None else hp), "--shields", str(0 if enemy else st["shields"]),
                 "--armor", str(armor), "--build-time", str(st["build_time"]),
                 "--minerals", str(st["minerals"]), "--gas", str(st["gas"]), "--name", cfg.name(role))
    for pad, unit in PADS.items():
        cli.edit("unitdef", "set", path, unit, "--name", cfg.name(f"pad_{pad}"))
    # 얹은 것. 로케이션은 타일 단위 상자, 유닛은 타일 좌표다.
    for x in objects["locations"]:
        cli.edit("location", "add", path, *(str(px(v)) for v in x["box"]), "--name", x["name"])
    for x in objects["units"]:
        put(x["unit"], x["x"], x["y"], x["owner"])
    for x in objects["unit_settings"]:
        st = cfg.stats[x["unit"]]
        cli.edit("unitdef", "set", path, x["unit"], "--default", "off", "--hp", str(x.get("hp", st["hp"])),
                 "--shields", str(x.get("shields", 0)), "--armor", str(x.get("armor", st["armor"])),
                 "--build-time", str(st["build_time"]), "--minerals", str(st["minerals"]),
                 "--gas", str(st["gas"]), *(("--name", x["name"]) if "name" in x else ()))

    cli.apply_triggers(scmap.TRIGGER_SEP.join([*triggers(cfg), *extra_trigs]))
    cli.apply_briefing(scmap.briefing_text([cfg.text(s) for s in cfg.theme["briefing"]],
                                           cfg.text(cfg.theme["objectives"][0]),
                                           portraits=[(cfg.roles["commander"]["unit"], 0)]))
    cli.edit("unitdef", "sync-weapons", path, cli.install)
    patch_chk(cli, {w["weapon"]: w["damage"] for w in map(cfg.weapon, cfg.roles["defenders"])},
              cfg.open_techs())
    return cli


def unit_settings(cfg):
    yield "commander", cfg.roles["commander"]["unit"], None, 0
    for role, d in cfg.roles["defenders"].items():
        n = cfg.stims(role)
        yield role, d["unit"], STIM_COST * (n + 1) if n else None, cfg.stats[d["unit"]]["armor"]
    for r in cfg.rules["rounds"]:
        yield r["id"], r["unit"], r["hp"], r.get("armor", 0)


# 업그레이드와 생산은 하나도 쓰지 않는다. 유닛은 모두 트리거가 만든다. 기술은 막아 놓고
# open_techs 만 사람 칸에서 연다.
# 구역마다 (0 으로 비울 앞 바이트 수, 전체 크기). 뒤에 남는 것은 "기본값을 따른다" 표시라
# 1 로 채운다. 플레이어 칸과 맵 기본값 칸이 모두 0 이라 어느 쪽을 봐도 막혀 있다.
LOCKED = {
    "PUNI": (228 * 13, 228 * 25),              # 생산: 플레이어 12 + 기본값, 표시 12
    "UPGR": (46 * 26, 46 * 38),                # 업그레이드: 최대·시작 단계
    "PUPx": (61 * 26, 61 * 38),
    "PTEC": (24 * 26, 24 * 38),                # 기술: 사용 가능·연구 완료
    "PTEx": (44 * 26, 44 * 38),
}


TECHS = {"PTEC": 24, "PTEx": 44}


def locked(tag, techs=()) -> bytes:
    """막아 놓은 구역 하나. techs 는 사람에게만 쓸 수 있고 연구도 끝난 것으로 적는다.

    영웅은 쓸 수 있게만 열어도 되지만, 그러면 같은 기술의 보통 유닛에 회색 버튼이 남는다.
    """
    off, total = LOCKED[tag]
    out = bytearray(b"\0" * off + b"\1" * (total - off))
    n = TECHS.get(tag, 0)
    for t in techs:
        for p in range(HUMANS):
            if t < n:
                out[p * n + t] = out[(12 + p) * n + t] = 1      # 쓸 수 있음, 연구 끝남
                out[off + p * n + t] = 0                        # 기본값을 따르지 않음
    return bytes(out)


def patch_chk(cli, damage: dict[int, int], techs):
    """CLI 에 명령이 없거나 일부만 고치는 칸을 CHK 바이트로 고친다.

    무기 피해(UNIx·UNIS)는 정하는 명령이 없고, `tech set` 은 플레이어 칸만 고쳐 맵 기본값에
    "이미 연구됨" 이 남는다.
    """
    chk = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        pos, seen = 0, set()
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            tag = tag.decode("latin1")
            if tag in UNIX_WEAPONS:
                base = pos + 8 + 228 * 16          # 기본값·체력·방패·방어·값·이름 칸 다음
                for w, dmg in damage.items():
                    if w < UNIX_WEAPONS[tag]:
                        struct.pack_into("<H", raw, base + w * 2, dmg)
            if tag in LOCKED:
                if size != LOCKED[tag][1]:
                    raise CliError(f"{tag} 크기가 {size} 입니다 ({LOCKED[tag][1]} 이어야 합니다)")
                raw[pos + 8:pos + 8 + size] = locked(tag, techs)
            seen.add(tag)
            pos += 8 + size
        if not {"UNIx", "PUNI", "PUPx", "PTEx"} <= seen:
            raise CliError("맵에 UNIx·PUNI·PUPx·PTEx 가 다 있지 않습니다")
        with open(chk, "wb") as f:
            f.write(raw)
        out = cli.path + ".tmp" + os.path.splitext(cli.path)[1]
        cli.run("roundtrip", chk, out)
        os.replace(out, cli.path)
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
