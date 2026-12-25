"""설계 파일을 읽고, 맵을 만들기 전에 걸러 낼 수 있는 잘못을 걸러 낸다.

구도·좌표·유닛·수치·글은 모두 설계에서 온다. 이 파일에는 그 값이 없다.
"""
from __future__ import annotations

import argparse
import collections
import functools
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "scripts")))
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

ENEMY, SYSTEM = "Player 7", "Player 8"

# 죽음 수를 변수로 쓰는 유닛. 맵에 나오지 않는 건물만 쓴다.
V_ROUND = "Terran Academy"            # SYSTEM: 지금 라운드
V_MODE = "Terran Covert Ops"          # SYSTEM: 고른 난이도 (0 이면 아직)
V_ALIVE = "Terran Physics Lab"        # SYSTEM: 살아 있는 사람 수. 바퀴마다 다시 센다
V_NEW = "Terran Comsat Station"       # SYSTEM: 보스를 놓은 뒤 체력을 맞출 때까지 남은 바퀴
V_BOSS = "Terran Nuclear Silo"        # SYSTEM: 나온 보스 번호
V_OVER = "Terran Refinery"            # SYSTEM: 모두 탈락
V_QUEUE = "Terran Armory"             # 사람: 아직 안 나온 적
V_GAP = "Terran Machine Shop"         # 사람: 다음 적까지 남은 바퀴
V_OUT = "Terran Control Tower"        # 사람: 탈락했는가
VARIABLES = {V_ROUND, V_MODE, V_ALIVE, V_NEW, V_BOSS, V_OVER, V_QUEUE, V_GAP, V_OUT}

# 피해 형태 × 크기(1 작음, 2 중간, 3 큼). 표에 없는 일반 피해는 모두 1.0 이다.
DAMAGE_FACTOR = {1: {1: .5, 2: .75, 3: 1.0}, 2: {1: 1.0, 2: .5, 3: .25}}

# 사람에게 열어 줄 기술. 나머지는 모두 막는다. 까닭은 NOTES.md 에 있다.
# 방어 유닛은 무적이고 회복이 없어서 체력이 곧 남은 스팀팩 횟수다. 한 번에 10 이 깎이고 10 이하면 못 쓴다.
STIM, LOCKDOWN, BURROW = 0, 1, 11
STIM_COST, STIM_FRAMES, STIMS = 10, 37 * 8, 3
STIM_UNITS = {"Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)"}
LOCKDOWN_HEROES = {"Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran"}
BURROW_UNITS = {"Zerg Lurker"}

# 포탑만 있는 유닛, 시즈 모드, 저절로 죽는 것. 비콘이나 길에서 제구실을 못 한다.
NOT_WALKING = {
    "Siege Tank Turret (Tank Mode)", "Siege Tank Turret (Siege Mode)", "Alan Schezar Turret", "Goliath Turret",
    "Edmund Duke Turret (Tank Mode)", "Edmund Duke Turret (Siege Mode)",
    "Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)",
    "Spider Mine", "Protoss Scarab", "Protoss Interceptor", "Zerg Broodling", "Zerg Larva", "Zerg Egg",
}
# 비콘은 종류마다 이름이 하나라 하는 일이 다르면 종류도 다르다.
PAD_KINDS = ("draw", "shop", "pick", "sell", "move", "mode")
ZONE_BOXES = ("home", "draw", "merge", "out", "sell", "gate", "core")
NEEDED = {
    "players": "사람 수 (1~6)", "map": "맵 크기, 타일셋, 바탕 지형, 지형 파일",
    "zones": "사람마다 자기 구역이 놓일 자리와 뒤집는 방향",
    "zone": "구역 크기, 적이 도는 길, 비콘과 조합 자리", "common": "함께 쓰는 자리: 들어오는 곳, 보스, 돌아가기·주기 비콘, 난이도 비콘",
    "roles": "조종 유닛, 재료, 방어 유닛, 본진 건물", "pads": "하는 일마다 쓸 비콘 종류",
    "draw": "뽑기 값과 여덟 칸", "merges": "조합식", "rules": "시간, 쌓이면 지는 수, 보상",
    "modes": "난이도마다 적 체력 비율과 시작 미네랄", "rounds": "라운드마다 적·수·체력·미네랄",
    "bosses": "보스 건물, 나오는 라운드와 기한", "text": "화면에 나오는 글 전부",
}


class Design:
    def __init__(self, data, folder, stats):
        self.data, self.folder = data, folder
        for k in NEEDED:
            setattr(self, k, data[k])
        self.defenders, self.materials = self.roles["defenders"], self.roles["materials"]
        self.commander = self.roles["commander"]["unit"]
        self.stats = {v["name"]: {**v, "id": int(k)} for k, v in stats.items()}
        self.by_id = {int(k): v for k, v in stats.items()}

    # -- 자리 --
    @property
    def humans(self):
        return range(1, self.players + 1)

    def place(self, p, x, y):
        """구역 안의 자리 → 맵의 자리 (타일)."""
        z, (w, h) = self.zones[p - 1], self.zone["size"]
        f = z.get("flip", "")
        return z["at"][0] + (w - x if "h" in f else x), z["at"][1] + (h - y if "v" in f else y)

    def box(self, p, b):
        (x0, y0), (x1, y1) = self.place(p, b[0], b[1]), self.place(p, b[2], b[3])
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]

    def zone_boxes(self):
        """구역 안의 자리 이름 → 상자."""
        z, r = self.zone, self.zone["path_box"] / 2
        out = {"arena": [0, 0, *z["size"]], **{k: z["boxes"][k] for k in ZONE_BOXES}}
        out.update({f"c{i}": [x - r, y - r, x + r, y + r] for i, (x, y) in enumerate(z["path"])})
        out.update({f"pick{i}": x["box"] for i, x in enumerate(z["picks"])})
        out.update({f"shop{i}": x["box"] for i, x in enumerate(z["shops"])})
        return out

    def common_boxes(self):
        c = self.common
        out = {"arrive": c["arrive"], "boss": c["boss"]}
        if "guard" in c:
            out["guard"] = c["guard"]
        out.update({f"gift{i}": b for i, b in enumerate(c["gifts"], 1)})
        out.update({f"mode{i}": b for i, b in enumerate(c["modes"], 1)})
        return out

    # -- 유닛 --
    def weapon(self, role):
        """역할의 지상 무기. 골리앗·전차는 포탑 유닛이 무기를 든다."""
        d = self.defenders[role]
        w = base = self.stats[d["unit"]]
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

    def stims(self, role):
        """스팀팩을 몇 번 쓸 수 있는가. 못 쓰는 유닛이면 0."""
        d = self.defenders[role]
        return d.get("stims", STIMS) if d["unit"] in STIM_UNITS else 0

    def open_techs(self):
        """지금 유닛 구성에서 쓸모가 있어 사람에게 여는 기술."""
        units, out = {d["unit"] for d in self.defenders.values()}, set()
        if any(map(self.stims, self.defenders)):
            out.add(STIM)
        # 락다운은 기계 적에게만 듣는다.
        if units & LOCKDOWN_HEROES and any(self.stats[r["unit"]]["mechanical"] for r in self.rounds):
            out.add(LOCKDOWN)
        # 러커는 버로우해야만 공격한다.
        if units & BURROW_UNITS:
            out.add(BURROW)
        return out

    def owned(self):
        """사람이 갖는 유닛의 역할 → 유닛."""
        return {"commander": self.commander, **{k: v["unit"] for k, v in self.materials.items()},
                **{k: v["unit"] for k, v in self.defenders.items()}}

    def slot(self, role):
        """역할의 유닛이 적힌 칸."""
        for group in (self.roles, self.materials, self.defenders):
            if role in group and "unit" in group[role]:
                return group[role]
        for r in [*self.rounds, *self.bosses, *(b["guard"] for b in self.bosses if "guard" in b)]:
            if r["id"] == role:
                return r
        raise CliError(f"모르는 역할 '{role}'. 쓸 수 있는 역할: " + ", ".join(
            [*self.owned(), "core", *(r["id"] for r in self.rounds), *(b["id"] for b in self.bosses)]))

    def unit_of(self, role):
        return self.slot(role)["unit"]

    def boss_hp(self, b):
        """사람이 다 찼을 때, 난이도 100% 일 때의 보스 전체 체력."""
        return b["hp"] + b.get("guard", {}).get("hp", 0)

    # -- 글 --
    def name(self, role):
        """역할 이름을 따로 적었으면 그것, 아니면 유닛을 부르는 이름, 그것도 없으면 영문 이름."""
        names = self.text["names"]
        if role in names:
            return self.fill(names[role])
        unit = self.unit_of(role)
        return self.text["unit_names"].get(unit, unit)

    def size(self, role):
        return self.text["sizes"][self.stats[self.unit_of(role)]["size"] - 1]

    def join(self, roles):
        return self.text["list_join"].join(map(self.name, roles))

    def strong(self, kind):
        """피해 형태가 kind(1 폭발형, 2 진동형)인 방어 유닛 이름."""
        return self.join(r for r in self.defenders if self.weapon(r)["type"] == kind)

    def fill(self, s, **kw):
        base = {"draw_cost": self.draw["cost"], "limit": self.rules["lane_limit"], "rounds": len(self.rounds),
                "gift": self.rules["gift_ore"], "players": self.players}
        base.update({f"shop{i}": x["cost"] for i, x in enumerate(self.zone["shops"], 1)})
        if "{commander}" in s:
            base["commander"] = self.name("commander")
        if "{core}" in s:
            base["core"] = self.name("core")
        return s.format(**{**base, **kw})

    def say(self, key, **kw):
        return self.fill(self.text["messages"][key], **kw)


# --- 읽기 ---

def add_options(ap):
    ap.add_argument("--design", metavar="설계.json", help="맵 설계 (NOTES.md 의 '새 맵을 설계하는 순서')")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛",
                    help='역할의 유닛만 바꾼다. 여러 번 쓸 수 있다 (예: a1="Zerg Hydralisk")')
    ap.add_argument("--text", metavar="글.json", help="설계의 text 를 이 파일로 바꾼다")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError as e:
        raise CliError(f"{path} 를 못 읽습니다: {e.strerror}")
    except json.JSONDecodeError as e:
        raise CliError(f"{path} {e.lineno}번째 줄: JSON 이 깨졌습니다 ({e.msg})")


def dump(x, pad=""):
    """JSON 을 사람이 고치기 좋게 적는다. 짧은 묶음은 한 줄에 둔다."""
    line = json.dumps(x, ensure_ascii=False)
    if not isinstance(x, (dict, list)) or len(pad) + len(line) <= 110 and pad:
        return line
    deep = pad + " "
    if isinstance(x, dict):
        body = [f"{deep}{json.dumps(k, ensure_ascii=False)}: {dump(v, deep)}" for k, v in x.items()]
        return "{\n" + ",\n".join(body) + f"\n{pad}}}"
    return "[\n" + ",\n".join(deep + dump(v, deep) for v in x) + f"\n{pad}]"


@functools.lru_cache(maxsize=1)
def unit_stats():
    """설치본의 units.dat·weapons.dat. 읽는 데 몇 초 걸릴 수 있어 한 번만 읽는다."""
    cli = scmap.Cli("")
    return json.loads(cli.run("unit-stats", cli.install, "--json"))


def load(args) -> Design:
    if not args.design:
        raise CliError("설계가 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.\n"
                       "컨셉을 먼저 정하고 아래를 새로 설계해 --design 으로 주세요. 순서와 폭은 NOTES.md 에 있습니다.\n"
                       + "\n".join(f"  {k:8} {v}" for k, v in NEEDED.items()))
    data = read_json(args.design)
    if args.text:
        data["text"] = read_json(args.text)
    return make(data, os.path.dirname(os.path.abspath(args.design)), args.unit)


def make(data, folder, swaps=()) -> Design:
    missing = [f"{k} ({v})" for k, v in NEEDED.items() if k not in data]
    if missing:
        raise CliError("설계에 빠진 것: " + ", ".join(missing))
    try:
        d = Design(data, folder, unit_stats())
        for item in swaps:
            role, sep, unit = item.partition("=")
            if not sep:
                raise CliError(f"--unit 은 역할=유닛 꼴입니다: {item}")
            d.slot(role.strip())["unit"] = unit_name(d, unit.strip())
        check(d)
    except KeyError as e:
        raise CliError(f"설계에 빠진 칸이 있거나 없는 이름을 가리킵니다: {e}")
    return d


def design(path, *swaps) -> Design:
    ap = argparse.ArgumentParser()
    add_options(ap)
    return load(ap.parse_args(["--design", path, *(x for s in swaps for x in ("--unit", s))]))


def unit_name(d, text):
    if text.isdigit() and int(text) in d.by_id:
        return d.by_id[int(text)]["name"]
    for name in d.stats:
        if name.lower() == text.lower():
            return name
    raise CliError(f"모르는 유닛 '{text}'. `splash-cli unit-stats` 의 이름이나 번호를 씁니다.")


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, (dict, list)):
        for v in x.values() if isinstance(x, dict) else x:
            yield from strings(v)


# --- 그림을 그리기 전에 알 수 있는 잘못 ---

def check(d: Design):
    for part in (check_units, check_plan, check_rules, check_text):
        bad = part(d)
        if bad:
            raise CliError("설계를 고쳐야 합니다.\n" + "\n".join(f"- {b}" for b in bad))


def check_units(d):
    bad, walkers = [], {}
    owned = d.owned()
    enemies = {r["id"]: r["unit"] for r in d.rounds}
    buildings = {"core": d.unit_of("core"), **{b["id"]: b["unit"] for b in d.bosses},
                 **{b["guard"]["id"]: b["guard"]["unit"] for b in d.bosses if "guard" in b}}
    for role, unit in [*owned.items(), *enemies.items(), *buildings.items()]:
        if unit not in d.stats:
            return [f"{role}: 모르는 유닛 {unit}"]
        if unit in scmap.CRASHING_UNITS:
            bad.append(f"{role}: {unit} - 놓으면 게임이 튕깁니다")
        if unit in VARIABLES:
            bad.append(f"{role}: {unit} - 골격이 변수로 쓰는 유닛입니다. 다른 것을 고르세요")
    for role, unit in buildings.items():
        if d.stats[unit]["id"] < 106:
            bad.append(f"{role}: {unit} - 건물이어야 합니다")
    for group in (owned, enemies, buildings):
        seen = {}
        for role, unit in group.items():
            if unit in seen:
                bad.append(f"{role}, {seen[unit]}: 같은 유닛 {unit}. 이름·체력·피해가 유닛 종류마다 하나라 섞입니다")
            seen[unit] = role
    for role, unit in [*owned.items(), *enemies.items()]:
        st = d.stats[unit]
        if st["id"] >= 106 or st["speed"] <= 0 or unit in NOT_WALKING:
            bad.append(f"{role}: {unit} - 혼자 걸어 다니는 유닛이 아닙니다")
        walkers[unit] = role
    for role in ("commander", *d.materials):
        if d.stats[owned[role]]["flyer"]:
            bad.append(f"{role}: 나는 유닛은 비콘을 벗어나 떠다닙니다. 걷는 유닛으로 바꾸세요")
    weapons = {}
    for r in d.defenders:
        unit, st = owned[r], d.stats[owned[r]]
        w = d.weapon(r)
        if w["weapon"] >= 130:
            bad.append(f"{r}: {unit} - 지상 무기가 없습니다"); continue
        if w["range"] < 96:
            bad.append(f"{r}: {unit} 의 사거리 {w['range']/32:.1f}칸으로는 절벽 너머 길에 닿지 않습니다. 3칸 이상인 유닛을 고르세요")
        if w["weapon"] in weapons:
            bad.append(f"{r}, {weapons[w['weapon']]}: 무기가 같습니다. 피해를 따로 줄 수 없으니 하나를 바꾸세요")
        weapons[w["weapon"]] = r
        if not 0 <= d.defenders[r].get("stims", STIMS) <= 100:
            bad.append(f"{r}: stims 는 0~100 입니다")
        if d.stims(r) and unit in enemies.values():
            bad.append(f"{r}: {unit} 은 체력이 스팀팩 횟수라 적으로도 쓸 수 없습니다. 적이나 {r} 의 유닛을 바꾸세요")
        if w["damage"] > 65535:
            bad.append(f"{r}: 한 발의 피해가 65535 를 넘습니다. power 를 낮추세요")
    for role, unit in enemies.items():
        st = d.stats[unit]
        if st["flyer"]:
            bad.append(f"{role}: 나는 적은 길을 벗어나고 지상만 치는 유닛이 못 잡습니다")
        if st["permanent_cloak"] or "Dark Templar" in unit:
            bad.append(f"{role}: {unit} - 늘 숨어 있어 아무도 못 칩니다")
    return bad


def _apart(a, b):
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def check_plan(d):
    """좌표만 보고 아는 것. 실제로 걸을 수 있는지는 지형을 그린 뒤에 잰다."""
    bad = []
    if not 1 <= d.players <= 6:
        return ["players 는 1~6 입니다. 7 과 8 은 적과 골격이 씁니다"]
    if len(d.zones) != d.players or len(d.common["gifts"]) != d.players:
        return ["zones 와 common.gifts 는 사람 수만큼 있어야 합니다"]
    w, h = d.map["size"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        bad.append("맵 크기는 64, 96, 128, 192, 256 에서 고릅니다")
    path, size = d.zone["path"], d.zone["size"]
    if len(path) < 3:
        return ["path 는 모퉁이 3곳 이상이어야 돌 수 있습니다"]
    boxes = d.zone_boxes()
    for k, b in boxes.items():
        if not (0 <= b[0] < b[2] <= size[0] and 0 <= b[1] < b[3] <= size[1]):
            bad.append(f"zone 의 {k} {b} 가 구역 밖으로 나갑니다")
        if (k.startswith(("draw", "pick", "shop", "sell", "gate"))) and (b[2] - b[0] < 2 or b[3] - b[1] < 1.5):
            bad.append(f"zone 의 {k}: 비콘 자리가 너무 좁습니다. 가로 2, 세로 1.5 칸 이상으로 하세요")
    inner = [(k, b) for k, b in boxes.items() if k != "arena"]
    bad += [f"zone 의 {k} 와 {o} 가 겹칩니다. 떨어뜨리세요" for i, (k, b) in enumerate(inner)
            for o, c in inner[i + 1:] if not _apart(b, c)]
    common = list(d.common_boxes().items())
    bad += [f"common 의 {k} 와 {o} 가 겹칩니다. 떨어뜨리세요" for i, (k, b) in enumerate(common)
            for o, c in common[i + 1:] if not _apart(b, c) and not {k[:4], o[:4]} == {"mode", "boss"}]
    arenas = [(f"{p}번 구역", d.box(p, boxes["arena"])) for p in d.humans]
    for i, (k, b) in enumerate(arenas):
        if b[0] < 0 or b[1] < 0 or b[2] > w or b[3] > h:
            bad.append(f"{k} {b} 이 맵 밖으로 나갑니다")
        bad += [f"{k} 과 {o} 이 겹칩니다" for o, c in arenas[i + 1:] if not _apart(b, c)]
        bad += [f"common 의 {o} 가 {k} 안에 있습니다" for o, c in common if not _apart(b, c)]
    if len(d.common["modes"]) != len(d.modes):
        bad.append("common.modes 는 난이도 수만큼 있어야 합니다")
    picks = [x["role"] for x in d.zone["picks"]]
    if len(picks) < 3 or len(set(picks)) != len(picks):
        bad.append("골라 뽑기 비콘은 서로 다른 역할로 3개 이상 둡니다. 고를 것이 있어야 뽑기가 고민이 됩니다")
    if len(set(d.pads.values())) != len(PAD_KINDS) or set(d.pads) != set(PAD_KINDS):
        bad.append(f"pads 는 {', '.join(PAD_KINDS)} 에 서로 다른 비콘을 하나씩 정합니다")
    if any("Beacon" not in u or u not in d.stats for u in d.pads.values()):
        bad.append("pads 에는 비콘 유닛만 씁니다")
    # 지형 붓은 가로 두 칸 단위로 찍힌다. 홀수 자리에 놓거나 홀수 폭을 뒤집으면 구역마다 모양이 한 칸씩 어긋난다.
    if size[0] % 2 or any(z["at"][0] % 2 for z in d.zones):
        bad.append("zones 의 x 와 zone.size 의 가로는 짝수여야 구역마다 길과 절벽이 똑같이 나옵니다")
    n = len(boxes) * d.players + len(common)
    if n > 240:
        bad.append(f"로케이션이 {n}개라 255개 한도에 너무 가깝습니다. 길 모퉁이나 비콘을 줄이세요")
    return bad


def check_rules(d):
    bad, r, rounds = [], d.rules, d.rounds
    kinds = {"commander", *d.materials, *d.defenders}
    slots = d.draw["slots"]
    if len(slots) not in (4, 8, 16) or not set(slots) <= kinds:
        bad.append("draw.slots 는 있는 역할로 4, 8, 16칸 가운데 하나입니다 (스위치 2~4개로 고르게 뽑습니다)")
    if not set(slots) & {"commander", *d.materials}:
        bad.append("뽑기에 조종 유닛이나 재료가 하나도 없습니다. 뽑은 것을 유닛으로 바꿀지 재료로 쓸지 "
                   "고르는 것이 이 놀이의 핵심입니다. slots 에 넣으세요")
    if not any(set(m["needs"]) & {"commander", *d.materials} for m in d.merges):
        bad.append("조합식에 조종 유닛이나 재료를 쓰는 것이 하나도 없습니다. 원본의 핵심이 빠집니다")
    for x in d.zone["picks"]:
        if x["role"] not in kinds:
            bad.append(f"골라 뽑기의 {x['role']} 역할이 없습니다")
    if not any("commander" in s["give"] for s in d.zone["shops"]):
        bad.append("shops 에 조종 유닛을 파는 비콘이 없습니다. 조종 유닛이 하나 남으면 고르기도 조합도 못 합니다")
    for s in d.zone["shops"]:
        if not set(s["give"]) <= kinds or s["cost"] < 1:
            bad.append(f"shops {s}: 없는 역할을 주거나 값이 없습니다")

    needs = [collections.Counter(m["needs"]) for m in d.merges]
    made = [m["result"] for m in d.merges]
    for m, n in zip(d.merges, needs):
        if m["result"] not in d.defenders or not set(n) <= kinds:
            bad.append(f"조합 {m['result']}: 없는 역할이 있습니다"); continue
        if len(n) > 12 or sum(n.values()) < 2:
            bad.append(f"조합 {m['result']}: 재료는 2개 이상, 12종류 이하입니다")
        if any(o is not n and not (o - n) for o in needs):
            bad.append(f"조합 {m['result']}: 재료를 놓는 도중에 다른 조합이 먼저 됩니다. 재료를 바꾸세요")
        # 합쳐서 약해지면 조합이 함정이 된다.
        before = sum(d.defenders[k]["power"] * v for k, v in n.items() if k in d.defenders)
        if d.defenders[m["result"]]["power"] <= before:
            bad.append(f"조합 {m['result']}: power {d.defenders[m['result']]['power']} 가 재료의 합 {before:.0f} "
                       "이하라 합치면 손해입니다. power 를 올리세요")
    if bad:
        return bad
    # 만들 수 없는 것과 아무 데도 안 쓰는 재료
    have = set(slots) | {x["role"] for x in d.zone["picks"]} | {k for s in d.zone["shops"] for k in s["give"]}
    while True:
        more = {m["result"] for m in d.merges if set(m["needs"]) <= have} - have
        if not more:
            break
        have |= more
    if kinds - have:
        bad.append(f"얻을 길이 없는 역할: {', '.join(sorted(kinds - have))}. 뽑기·비콘·조합 가운데 한 곳에 넣으세요")
    used = {k for m in d.merges for k in m["needs"]}
    idle = set(d.materials) - used
    if idle:
        bad.append(f"쓸 데가 없는 재료: {', '.join(sorted(idle))}. 조합식에 넣거나 빼세요")
    if len(made) < 6 or depth(d) < 3:
        bad.append(f"조합식 {len(made)}개, 단계 {depth(d)}개입니다. 6개 이상, 3단계 이상이어야 키우는 맛이 납니다")

    if not 1 <= len(d.modes) <= 3 or any(not 10 <= m["hp"] <= 100 for m in d.modes):
        bad.append("난이도는 1~3개, hp 는 10~100(%) 입니다")
    elif [m["hp"] for m in d.modes] != sorted({m["hp"] for m in d.modes}):
        bad.append("난이도는 쉬운 것부터 hp 가 커지는 차례로 적습니다")
    if not 10 <= len(rounds) <= 70:
        bad.append("라운드는 10~70개입니다")
    cycle = r["spawn_gap_cycles"]
    for x in rounds:
        if x["hp"] < 1 or x["count"] < 1:
            bad.append(f"{x['id']}: 체력과 수는 1 이상입니다")
        # 여덟 바퀴가 카운트다운 1단위쯤이다. 라운드의 절반쯤에는 다 나와야 한다.
        if x["count"] * cycle / 8 > r["round_time"] * .7:
            bad.append(f"{x['id']}: {x['count']}마리가 라운드 안에 넉넉히 나오지 못합니다. 수나 spawn_gap_cycles 를 줄이세요")
        if x["count"] >= r["lane_limit"]:
            bad.append(f"{x['id']}: 한 번에 {x['count']}마리라 나오기만 해도 집니다. lane_limit 를 올리거나 수를 줄이세요")
    total = (r["prep_time"] + r["round_time"] * (len(rounds) - 1) + r["final_time"]) * .672 / 60
    if not 25 <= total <= 70:
        bad.append(f"한 판이 약 {total:.0f}분입니다. 원본은 55분쯤이라 25~70분 안에 들게 라운드 수나 round_time 을 맞추세요")
    if not r["warn_at"] or not 0 < max(r["warn_at"]) < r["lane_limit"]:
        bad.append("warn_at 은 lane_limit 보다 작은 수로 하나 이상 적습니다")
    if r["start_commanders"] < 1 or r["gift_ore"] < 1:
        bad.append("start_commanders 와 gift_ore 는 1 이상입니다")
    if any(m["ore"] < d.draw["cost"] for m in d.modes):
        bad.append("시작 미네랄로 한 번도 못 뽑는 난이도가 있습니다")
    for k in r["kill_rewards"]:
        if not set(k["give"]) <= {"ore", *kinds}:
            bad.append(f"kill_rewards {k}: 없는 역할을 줍니다")

    last = 0
    if not d.bosses:
        bad.append("보스가 없습니다. 기한 안에 보스를 못 부수면 다 같이 지는 것이 원본의 핵심입니다")
    for b in d.bosses:
        if not (last < b["from"] < b["until"] <= len(rounds)):
            bad.append(f"보스 {b['id']}: from < until 이고 앞 보스의 기한 뒤, 마지막 라운드 안이어야 합니다")
        if b["until"] - b["from"] < 2:
            bad.append(f"보스 {b['id']}: 기한이 2라운드보다 짧으면 보내고 돌아올 틈이 없습니다")
        if b["hp"] < 1 or b["hp"] > 8_000_000:
            bad.append(f"보스 {b['id']}: 체력은 1~8000000 입니다")
        if "guard" in b and "guard" not in d.common:
            bad.append(f"보스 {b['id']} 에 guard 가 있는데 common.guard 자리가 없습니다")
        last = b["until"]
    return bad


def steps(d):
    """역할마다 조합을 몇 번 거쳐야 나오는가. 뽑기로 나오면 0."""
    level = collections.defaultdict(int)
    for _ in d.merges:
        for m in d.merges:
            level[m["result"]] = max(level[m["result"]], 1 + max(level[k] for k in m["needs"]))
    return level


def depth(d):
    return max(steps(d).values(), default=0)


MESSAGES = ("choose", "mode", "home", "drawn", "picked", "bought", "broke", "last_one", "merged", "sold",
            "first_round", "round", "last_round", "next", "reward", "boss", "guard", "boss_warn", "boss_dead",
            "boss_fail", "warn", "lost", "all_lost", "won", "gift_sent", "gift_got", "leaderboard", "stim")


def check_text(d):
    t, bad = d.text, []
    lacking = [k for k in MESSAGES if not str(t["messages"].get(k, "")).strip()]
    if lacking:
        bad.append(f"text.messages 에 비었거나 빠진 글: {', '.join(lacking)}")
    if len(t["messages"].get("start", [])) < 3:
        bad.append("text.messages.start 는 3줄 이상이어야 처음 하는 사람이 할 일을 압니다")
    for key in ("title", "description", "forces", "objectives", "briefing", "sizes", "names", "unit_names"):
        if not t.get(key):
            bad.append(f"text.{key} 가 비었습니다")
    for i, m in enumerate(d.modes):
        if not m.get("name", "").strip():
            bad.append(f"{i + 1}번째 난이도에 이름이 없습니다")
    for k in PAD_KINDS:
        if f"pad_{k}" not in t.get("names", {}):
            bad.append(f"text.names.pad_{k} 가 없습니다")
    if bad:
        return bad
    for role in [*d.owned(), "core", *(r["id"] for r in d.rounds), *(b["id"] for b in d.bosses)]:
        if not re.search("[가-힣]", d.name(role)) and re.search("[a-z]{3}", d.name(role)):
            bad.append(f"{role}: {d.name(role)} 를 부르는 이름이 없습니다. text.unit_names 에 적으세요")
    # 이름은 유닛 종류마다 하나라, 우리 편과 적이 같은 유닛을 쓰면 이름도 같아야 한다.
    called = {}
    for role in [*d.owned(), *(r["id"] for r in d.rounds)]:
        u = d.unit_of(role)
        if called.setdefault(u, d.name(role)) != d.name(role):
            bad.append(f"{role}: {u} 의 이름이 '{called[u]}' 와 '{d.name(role)}' 로 갈립니다. names 에서 하나로 맞추세요")
    for s in strings([t, d.modes]):
        hit = re.search(r"을\(를\)|를\(을\)|이\(가\)|가\(이\)|은\(는\)|는\(은\)|과\(와\)|와\(과\)|\(으\)로", s)
        if hit:
            bad.append(f"글에 '{hit.group()}' 가 그대로 나옵니다: {s!r}")
        if '"' in s:
            bad.append(f"글에는 큰따옴표를 쓸 수 없습니다: {s!r}")
    return bad


def minutes(d):
    r = d.rules
    return (r["prep_time"] + r["round_time"] * (len(d.rounds) - 1) + r["final_time"]) * .672 / 60


def path_length(path):
    return sum(math.dist(a, b) for a, b in zip(path, path[1:] + path[:1]))
