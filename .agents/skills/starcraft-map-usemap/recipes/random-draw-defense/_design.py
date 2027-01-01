"""설계 파일을 읽고, 맵을 만들기 전에 걸러 낼 수 있는 잘못을 걸러 낸다.

구도·좌표·유닛·수치·글은 모두 설계에서 온다. 이 파일에는 그 값이 없다.
"""
from __future__ import annotations

import argparse
import collections
import functools
import glob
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

# 죽음 수를 변수로 쓰는 유닛. 맵에 나오지 않는 건물만 쓴다. 저절로 오르지 않아야 한다.
V_ROUND = "Terran Academy"            # SYSTEM: 지금 라운드 + 1. 1 은 준비 시간
V_MODE = "Terran Covert Ops"          # SYSTEM: 고른 난이도 (0 이면 아직)
V_ALIVE = "Terran Physics Lab"        # SYSTEM: 살아 있는 사람 수. 바퀴마다 다시 센다
V_NEW = "Terran Comsat Station"       # SYSTEM: 보스 건물을 놓은 뒤 체력을 맞출 때까지 남은 바퀴
V_BOSS = "Terran Nuclear Silo"        # SYSTEM: 나온 보스 건물의 번호. 끝나면 0
V_OVER = "Terran Refinery"            # SYSTEM: 1 모두 탈락, 2 이김, 3 시간 안에 못 끝냄
V_BUSY = "Protoss Assimilator"        # SYSTEM: 아직 할 일이 남은 사람 수. 끝맺음이 clear, boss 일 때만
V_SEEN = "Zerg Queen's Nest"          # SYSTEM: 마지막 라운드가 열린 것을 본 사람 수
V_QUEUES = ("Zerg Extractor", "Zerg Ultralisk Cavern", "Zerg Defiler Mound")          # 사람: 무리마다 아직 안 나온 적
V_GAPS = ("Terran Machine Shop", "Zerg Hydralisk Den", "Zerg Spawning Pool")          # 사람: 다음 적까지 남은 바퀴
V_OUT = "Terran Control Tower"        # 사람: 탈락했는가
V_SELL = "Terran Bunker"              # 사람: 팔기를 눌렀는가
V_MIX = "Terran Missile Turret"       # 사람: 조합 자리에 유닛이 머문 바퀴. 제자리 조합이면 버튼을 눌렀는가
V_DUEL = "Protoss Citadel of Adun"    # 사람: 내 길의 보스. 2k-1 막 나옴, 2k 살아 있음
VARIABLES = {V_ROUND, V_MODE, V_ALIVE, V_NEW, V_BOSS, V_OVER, V_BUSY, V_SEEN, *V_QUEUES, *V_GAPS, V_OUT, V_SELL, V_MIX, V_DUEL}

# 버튼으로 쓰는 생산 건물 → 뽑는 유닛 → 있어야 하는 건물. 유닛이 나오는 순간 트리거가 없애고 일을 한다.
HOUSES = {
    "Protoss Stargate": {"Protoss Corsair": None, "Protoss Scout": None, "Protoss Carrier": "Protoss Fleet Beacon",
                         "Protoss Arbiter": "Protoss Arbiter Tribunal"},
    "Protoss Gateway": {"Protoss Zealot": None, "Protoss Dragoon": "Protoss Cybernetics Core",
                        "Protoss High Templar": "Protoss Templar Archives", "Protoss Dark Templar": "Protoss Templar Archives"},
    "Protoss Robotics Facility": {"Protoss Shuttle": None, "Protoss Reaver": "Protoss Robotics Support Bay",
                                  "Protoss Observer": "Protoss Observatory"},
    "Terran Barracks": {"Terran Marine": None}, "Terran Factory": {"Terran Vulture": None}, "Terran Starport": {"Terran Wraith": None},
}
# 인구를 주는 건물과 하나가 주는 인구(8이 유닛 8기 몫). 프로토스 건물은 그 옆에 있어야 돌아간다.
FOOD = {"Protoss": "Protoss Pylon", "Terran": "Terran Supply Depot"}
PYLON, FOOD_EACH = "Protoss Pylon", 8
# 떠서 옮겨 앉는 건물. 길에 앉으면 적이 막힌다.
FLOATS = {"Terran Barracks", "Terran Factory", "Terran Starport", "Terran Engineering Bay", "Terran Science Facility", "Terran Command Center"}
ACTIONS = ("sell", "mix", "trade", "boss")          # 유닛을 올려놓고 하는 일. 버튼이나 구역의 비콘으로 한다

# 피해 형태 × 크기(1 작음, 2 중간, 3 큼). 표에 없는 일반 피해는 모두 1.0 이다.
DAMAGE_FACTOR = {1: {1: .5, 2: .75, 3: 1.0}, 2: {1: 1.0, 2: .5, 3: .25}}

# 사람에게 열어 줄 기술. 나머지는 모두 막는다. 까닭은 NOTES.md 에 있다.
# 방어 유닛은 무적이고 회복이 없어서 체력이 곧 남은 스팀팩 횟수다. 한 번에 10 이 깎이고 10 이하면 못 쓴다.
STIM, LOCKDOWN, SPIDER, BURROW = 0, 1, 3, 11
STIM_COST, STIM_FRAMES, STIMS = 10, 37 * 8, 3
STIM_UNITS = {"Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)"}
LOCKDOWN_HEROES = {"Sarah Kerrigan (Ghost)", "Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran"}
BURROW_UNITS = {"Zerg Lurker"}
MINE, MINES = "Vulture Spider Mine", 3          # 벌처 하나가 심는 마인 수
MINE_UNITS = {"Terran Vulture", "Jim Raynor (Vulture)"}

# 포탑만 있는 유닛, 시즈 모드, 저절로 죽는 것. 비콘이나 길에서 제구실을 못 한다.
NOT_WALKING = {
    "Siege Tank Turret (Tank Mode)", "Siege Tank Turret (Siege Mode)", "Alan Schezar Turret", "Goliath Turret",
    "Edmund Duke Turret (Tank Mode)", "Edmund Duke Turret (Siege Mode)",
    "Terran Siege Tank (Siege Mode)", "Edmund Duke (Siege Mode)",
    "Spider Mine", "Protoss Scarab", "Protoss Interceptor", "Zerg Broodling", "Zerg Larva", "Zerg Egg",
}
# 값을 보여 주는 미네랄. 남은 양이 곧 값이다. 하는 일마다 종류를 달리해서 이름을 따로 붙인다.
SIGNS = {"shop": "Mineral Field (Type 1)", "send": "Mineral Field (Type 2)"}
# 함께 쓰는 방. 방끼리, 방과 구역은 걸어서 오갈 수 없다. 안에 둘 것이 있는 방만 쓴다.
ROOMS = {"draw": ("desk", "draw", "shop", "mode", "send"), "pick": ("spare", "pick"), "mix": ("mix",),
         "trade": ("trade", "gift"), "boss": ("arrive", "exit", "boss", "guard")}
NEEDED = {
    "players": "사람 수 (1~6)", "map": "맵 크기, 타일셋, 바탕 지형, 지형 파일",
    "zones": "사람마다 자기 구역이 놓일 자리와 뒤집는 방향",
    "zone": "구역 크기, 적이 도는 길, 유닛이 나오는 자리, 팔기·조합 같은 일을 하는 버튼이나 비콘",
    "common": "함께 쓰는 방. 뽑기 방만 꼭 있고 구매, 고르기, 조합, 선물, 보스 방은 쓸 때만",
    "roles": "조종 유닛, 재료, 방어 유닛, 본진 건물, 버튼 건물", "pads": "하는 일마다 쓸 비콘 종류",
    "draw": "뽑기 값과 나올 것", "merges": "조합식", "rules": "시간, 쌓이면 지는 수, 끝맺음, 보상",
    "modes": "난이도마다 느낌(feel), 적 체력 비율, 시작 미네랄. 하나면 고르지 않고 바로 시작한다",
    "rounds": "라운드마다 적·수·체력·미네랄. 섞기, 몰려나오기, 여러 곳에서 나오기를 여기서 정한다",
    "bosses": "보스. 건물이면 보스 방에, 유닛이면 길에 나온다. 없으면 []", "text": "화면에 나오는 글 전부",
}
# 안 적으면 들어가는 값. 만들 때 무엇이 들어갔는지 알려 준다.
RULE_DEFAULTS = {"spawn_gap_cycles": 12, "gift_ore": 0, "mine_kills": 0, "kill_rewards": [], "start": {}, "end": "time",
                 "scale_by_people": False, "board_step": 5, "mix_wait": 10, "choose_time": 30}
ENDS = {"time": "마지막 라운드의 시간까지 버티면 이긴다", "clear": "마지막 라운드의 적을 모두 다 잡으면 이긴다. 시간이 다 되면 자기 길을 비운 사람만 이긴다",
        "boss": "마지막 보스를 잡으면 이긴다. 시간이 다 되면 진다(길을 도는 보스면 자기 것을 잡은 사람은 이긴다)"}
FEELS = ("easy", "normal", "hard", "brutal")
# 검사를 풀 때 적는 까닭. 사용자가 그렇게 해 달라고 했을 때만 적는다.
BENDS = {"length": "라운드 수와 판 길이", "one_way": "한 가지만 되풀이해도 이길 수 있는 것", "merge": "조합이 없거나 얕은 것",
         "solo": "혼자서는 깰 길이 없는 것", "copy": "예시나 앞서 만든 맵과 비슷한 것"}


class Design:
    def __init__(self, data, folder, stats):
        self.data, self.folder, self.options = data, folder, data.get("options", {})
        for k in NEEDED:
            setattr(self, k, data[k])
        self.bend, self.told = data.get("bend", {}), []
        self.rules = {**RULE_DEFAULTS, **data["rules"]}
        self.told += [f"rules.{k}={v}" for k, v in RULE_DEFAULTS.items() if k not in data["rules"] and (k != "choose_time" or len(self.modes) > 1)]
        self.people = data.get("target", {}).get("people", self.players)
        if "target" not in data:
            self.told.append(f"target.people={self.players}")
        self.told += [f"map.{k}={v}" for k, v in (("seed", 1), ("race", "terran"), ("reveal", ["draw", "pick"]), ("share_vision", False)) if k not in self.map]
        self.told += [f"bosses.{b['id']}.fail=lose" for b in self.bosses if "fail" not in b]
        self.roles = {"materials": {}, "buttons": {}, **data["roles"]}
        self.defenders, self.materials = self.roles["defenders"], self.roles["materials"]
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
        """구역 안의 자리 이름 → 상자. 쓰지 않는 자리는 빠진다."""
        z, r, b = self.zone, self.zone["path_box"] / 2, self.zone["boxes"]
        out = {"arena": [0, 0, *z["size"]], "out": b["out"], "core": b["core"]}
        if self.presses:
            out.update({k: b[k] for k in ("hold", "house", "pylon")})
            out.update({f"need{i}": x for i, x in enumerate(b.get("needs", []))})
        out.update({f"do {k}": x for k, x in z.get("acts", {}).items() if self.how(k) == "pad"})
        out.update({f"c{i}": [x - r, y - r, x + r, y + r] for i, (x, y) in enumerate(z["path"])})
        out.update({f"up {unit}": h["box"] for unit, h in _options.houses(self).items()})
        return out

    @property
    def anchor(self):
        """단 한가운데로 치는 자리."""
        return "hold" if self.presses else "out"

    def common_boxes(self):
        """함께 쓰는 자리. 쓰지 않는 기능의 자리는 적혀 있어도 빠진다."""
        c = self.common
        keys = ["desk", "draw", *(["spare"] if self.picks else []), *(["mix"] if "mix" in c and self.mixes else []),
                *(["trade"] if self.gifts else []), *(["arrive", "exit", "boss"] if self.buildings else []),
                *(["guard"] if any("guard" in b for b in self.buildings) else [])]
        out = {k: c[k] for k in keys}
        out.update({f"shop{i}": x["box"] for i, x in enumerate(self.shops)})
        out.update({f"pick{i}": x["box"] for i, x in enumerate(self.picks)})
        out.update({f"send{i}": b for i, b in enumerate(self.sends, 1)})
        out.update({f"gift{i}": b for i, b in enumerate(self.gifts, 1)})
        out.update({f"mode{i}": b for i, b in enumerate(c["modes"] if len(self.modes) > 1 else [], 1)})
        return out

    def rooms(self):
        """안에 둘 것이 있는 방의 이름 → 상자."""
        used = {room_of(k) for k in self.common_boxes()}
        return {k: b for k, b in self.common["rooms"].items() if k in used}

    def pad_kinds(self):
        """쓰는 비콘의 종류. 구역의 비콘은 하는 일의 이름으로 부른다."""
        return ["draw", *(["shop"] if self.shops else []), *(["pick"] if self.picks else []), *(["hold"] if self.presses else []),
                *(["move"] if self.sends or self.gifts or self.buildings else []), *(["mode"] if len(self.modes) > 1 else []),
                *(k for k in ACTIONS if self.how(k) == "pad")]

    # -- 무엇을 켰는가 --
    shops = property(lambda self: self.common.get("shops", []))
    picks = property(lambda self: self.common.get("picks", []))
    sends = property(lambda self: self.common.get("sends", []))
    gifts = property(lambda self: self.common.get("gifts", []))
    buildings = property(lambda self: [b for b in self.bosses if self.stats[b["unit"]]["id"] >= 106])
    walkers = property(lambda self: [b for b in self.bosses if self.stats[b["unit"]]["id"] < 106])
    mixes = property(lambda self: bool(self.merges or _options.missions(self)))
    presses = property(lambda self: [k for k in ACTIONS if k in self.roles["buttons"]])

    def how(self, action):
        """그 일을 무엇으로 하는가: 버튼, 구역의 비콘, 아니면 못 한다."""
        return "button" if action in self.roles["buttons"] else "pad" if action in self.zone.get("acts", {}) else None

    def actions(self):
        """이 설계에서 할 일이 있는 것."""
        return [k for k, on in (("sell", self.how("sell")), ("mix", self.mixes), ("trade", self.gifts), ("boss", self.buildings)) if on]

    # -- 라운드 --
    def groups(self, r):
        """라운드에 나오는 무리. 첫째는 라운드 줄 자신이고 나머지는 with 에 적은 것이다."""
        return [{"gap": self.rules["spawn_gap_cycles"], "burst": 1, "start": 0, "at": 0, "armor": 0, "id": f"{r['id']}.{i}", **g}
                for i, g in enumerate([r, *r.get("with", [])])]

    def time(self, n):
        """n 라운드의 길이 (카운트다운)."""
        return self.rounds[n - 1].get("time", self.rules["final_time" if n == len(self.rounds) else "round_time"])

    def foes(self):
        """적으로 나오는 유닛이 적힌 줄: (어디, 줄)."""
        for r in self.rounds:
            for i, g in enumerate([r, *r.get("with", [])]):
                yield f"rounds 의 {r['id']}" + (f" with[{i - 1}]" if i else ""), g
        for b in self.bosses:
            yield f"bosses 의 {b['id']}", b
            if "guard" in b:
                yield f"bosses 의 {b['id']}.guard", b["guard"]

    # -- 유닛 --
    def weapon(self, role, air=False):
        """역할의 무기. 없으면 None. 골리앗·전차는 포탑 유닛이 무기를 든다. air 면 나는 적을 치는 것."""
        d, side = self.defenders[role], "air" if air else "ground"
        w = base = self.stats[d["unit"]]
        if base["ground_weapon"] >= 130 and base["air_weapon"] >= 130 and base["subunit1"] != 228:
            w = self.by_id[base["subunit1"]]
        if w[f"{side}_weapon"] >= 130:
            return None
        # CLI 의 표에는 공중 무기의 주기가 없다. 지상 무기의 것을 쓴다 (둘이 다른 레이스와 스카웃은 실제가 조금 더 빠르다).
        cooldown, hits = w["ground_cooldown"] or 22, max(1, w[f"{side}_hits"])
        kind = w[f"{side}_dmg_type"]
        # power 는 작은·중간·큰 적에게 주는 초당 피해의 평균이다. 유닛을 바꿔도 역할의
        # 화력이 그대로이도록 무기의 주기·타수·피해 형태에 맞춰 한 발의 피해를 거꾸로 셈한다.
        mean = sum(DAMAGE_FACTOR.get(kind, {}).get(s, 1.0) for s in (1, 2, 3)) / 3
        damage = max(1, round(d["power"] * cooldown * 42 / 1000 / hits / mean))
        return {"name": d["unit"], "damage": damage, "weapon": w[f"{side}_weapon"],
                "range": w[f"{side}_range"], "cooldown": cooldown, "hits": hits, "type": kind, "line": w[f"{side}_dmg_upgrade"]}

    @property
    def flying(self):
        """나는 적이 나오는가."""
        return any(self.stats[g["unit"]]["flyer"] for _, g in self.foes())

    def guns(self, role):
        """피해를 적어야 하는 무기. 공중 무기는 나는 적이 나올 때만 본다."""
        out = [self.weapon(role)] + ([self.weapon(role, True)] if self.flying else [])
        return list({w["weapon"]: w for w in out if w}.values())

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
        if units & LOCKDOWN_HEROES and any(self.stats[g["unit"]]["mechanical"] for r in self.rounds for g in self.groups(r)):
            out.add(LOCKDOWN)
        # 러커는 버로우해야만 공격한다.
        if units & BURROW_UNITS:
            out.add(BURROW)
        if self.miners():
            out.add(SPIDER)
        return out

    def miners(self):
        """마인을 심을 수 있는 역할. mine_kills 가 0 이면 마인을 막는다."""
        return [r for r, x in self.defenders.items() if x["unit"] in MINE_UNITS] if self.rules["mine_kills"] else []

    @property
    def commander(self):
        return self.roles["commander"]["unit"]

    def button(self, k):
        return self.roles["buttons"][k]["unit"]

    def button_needs(self):
        """버튼 건물 곁에 있어야 하는 건물."""
        if not self.presses:
            return []
        makes = HOUSES.get(self.button("house"), {})
        return list(dict.fromkeys(b for b in (makes.get(self.button(k)) for k in self.presses) if b))

    @property
    def food(self):
        """버튼을 누를 인구를 주는 건물."""
        return FOOD[self.button("house").split()[0]]

    def floats(self):
        """구역에 놓은 것 가운데 떠다닐 수 있는 건물 → 제자리 상자. 트리거가 데려온다. 로케이션은 'P1 lift0' 꼴이다."""
        boxes = self.zone_boxes()
        rows = [(self.unit_of("core"), "core"), *([(self.button("house"), "house")] if self.presses else []),
                *((u, f"up {u}") for u in _options.houses(self))]
        return {u: boxes[k] for u, k in rows if u in FLOATS}

    def owned(self):
        """사람이 갖는 유닛의 역할 → 유닛."""
        return {"commander": self.commander, **{k: v["unit"] for k, v in self.materials.items()},
                **{k: v["unit"] for k, v in self.defenders.items()}}

    def slot(self, role):
        """역할의 유닛이 적힌 칸."""
        if role.startswith("btn_") and role[4:] in ("house", *self.presses):
            return self.roles["buttons"][role[4:]]
        for group in (self.roles, self.materials, self.defenders):
            if role in group and "unit" in group[role]:
                return group[role]
        for _, g in self.foes():
            if g.get("id") == role:
                return g
        for r in self.rounds:
            if role.startswith(r["id"] + "."):
                return r["with"][int(role.split(".")[-1]) - 1]
        raise CliError(f"모르는 역할 '{role}'. 쓸 수 있는 역할: " + ", ".join(
            [*self.owned(), "core", *(f"btn_{k}" for k in ("house", *self.presses) if self.presses), *(g["id"] for _, g in self.foes() if "id" in g)]))

    def unit_of(self, role):
        return self.slot(role)["unit"]

    def boss_hp(self, b):
        """난이도 100% 일 때의 보스 전체 체력."""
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
        return self.join(r for r in self.defenders if (self.weapon(r) or self.weapon(r, True))["type"] == kind)

    def reward(self, give):
        """보상을 적은 글."""
        t = self.text
        return t["reward_join"].join(t["reward_ore"].format(ore=n) if g == "ore" else t["reward_unit"].format(name=self.name(g), n=n)
                                     for g, n in give.items())

    def fill(self, s, **kw):
        base = {"draw_cost": self.draw["cost"], "limit": self.rules["lane_limit"], "rounds": len(self.rounds),
                "gift": self.rules["gift_ore"], "players": self.players, "mine_kills": self.rules["mine_kills"]}
        base.update({f"shop{i}": x["cost"] for i, x in enumerate(self.shops, 1)})
        # 버튼은 화면에 유닛 그림으로 나온다. 글에서도 그 유닛 이름으로 부른다.
        base.update({f"b_{k}": self.text["unit_names"].get(self.button(k), self.button(k)) for k in ("house", *self.presses) if self.presses})
        if "{commander}" in s:
            base["commander"] = self.name("commander")
        if "{core}" in s:
            base["core"] = self.name("core")
        return s.format(**{**base, **kw})

    def say(self, key, **kw):
        return self.fill(self.text["messages"][key], **kw)


def room_of(key):
    """자리 이름이 어느 방의 것인가."""
    return next(r for r, has in ROOMS.items() if re.sub(r"\d+$", "", key) in has)


# --- 읽기 ---

def add_options(ap):
    ap.add_argument("--design", metavar="설계.json", help="맵 설계 (NOTES.md 의 '새 맵을 설계하는 순서')")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛",
                    help='역할의 유닛만 바꾼다. 여러 번 쓸 수 있다 (예: a1="Zerg Hydralisk")')
    ap.add_argument("--text", metavar="글.json", help="설계의 text 를 이 파일로 바꾼다")
    ap.add_argument("--options", metavar="조각.json", help="설계의 options 를 이 파일의 것으로 바꾼다 (NOTES.md 의 '선택 항목')")
    ap.add_argument("--against", action="append", default=[], metavar="설계.json", help="앞서 만든 설계. 이것과도 너무 비슷하면 거절한다")


def _once(path, rows):
    """같은 칸을 두 번 적으면 JSON 은 말없이 마지막 것만 남긴다."""
    twice = [k for k, n in collections.Counter(k for k, _ in rows).items() if n > 1]
    if twice:
        raise CliError(f"{path}: 같은 칸을 두 번 적었습니다: {', '.join(twice)}. 하나를 지우거나 이름을 바꾸세요")
    return dict(rows)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=lambda rows: _once(path, rows))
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


@functools.lru_cache(maxsize=1)
def unit_stats():
    """설치본의 units.dat·weapons.dat. 읽는 데 몇 초 걸릴 수 있어 한 번만 읽는다."""
    cli = scmap.Cli("")
    return json.loads(cli.run("unit-stats", cli.install, "--json"))


def load(args) -> Design:
    if not args.design:
        raise CliError("설계가 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.\n"
                       "컨셉을 먼저 정하고 아래를 새로 설계해 --design 으로 주세요. 순서와 무엇을 보고 정하는지는 NOTES.md 에 있습니다.\n"
                       + "\n".join(f"  {k:8} {v}" for k, v in NEEDED.items()))
    data = read_json(args.design)
    if args.text:
        data["text"] = read_json(args.text)
    if args.options:
        piece = read_json(args.options)
        if set(piece) != {"options"}:
            raise CliError(f"{args.options}: 맨 위에는 options 칸 하나만 적습니다")
        data["options"] = piece["options"]
    return make(data, os.path.dirname(os.path.abspath(args.design)), args.unit, getattr(args, "against", []))


def make(data, folder, swaps=(), against=()) -> Design:
    missing = [f"{k} ({v})" for k, v in NEEDED.items() if k not in data]
    if missing:
        raise CliError("설계에 빠진 것: " + ", ".join(missing))
    extra = set(data) - set(NEEDED) - {"options", "bend", "target", "concept"}
    if extra:
        raise CliError(f"모르는 칸: {', '.join(sorted(extra))}. 쓸 수 있는 칸: {', '.join([*NEEDED, 'concept', 'target', 'bend', 'options'])}")
    _options.shape(data.get("options", {}))
    try:
        d = Design(data, folder, unit_stats())
        for item in swaps:
            role, sep, unit = item.partition("=")
            if not sep:
                raise CliError(f"--unit 은 역할=유닛 꼴입니다: {item}")
            d.slot(role.strip())["unit"] = unit_name(d, unit.strip())
        check(d, against)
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

class Rejected(CliError):
    """설계가 거절됐다. 지형이라도 그려 볼 수 있게 설계를 들고 있다."""
    design = None


def report(head, groups):
    """종류별로 묶은 잘못을 글로. groups 는 [(제목, 고칠 칸, 잘못 목록)]."""
    return head + "".join(f"\n[{title}] 고칠 칸: {where}\n" + "\n".join(f"- {b}" for b in bad)
                          for title, where, bad in groups if bad)


def check(d: Design, against=()):
    """종류마다 모두 재서 한꺼번에 알린다. 한 가지에 막혀 다른 잘못이 가려지지 않게 한다."""
    groups = []
    for title, where, part in (("칸", "bend, rules, modes", check_shape),
                               ("유닛", "roles, rounds[].unit, bosses[].unit", check_units),
                               ("배치", "map, zones, zone, common, pads", check_plan),
                               ("규칙과 수치", "draw, merges, rules, modes, rounds, bosses", check_rules),
                               ("글", "text", check_text),
                               ("선택 항목", "options", _options.check),
                               ("비슷한 맵", "zone.path, roles, merges, rounds, text", lambda d: check_copy(d, against))):
        try:
            groups.append((title, where, part(d)))
        except (KeyError, IndexError, TypeError) as e:
            # 앞의 잘못 때문에 못 잰 것이면 앞의 것만 알린다.
            if not any(bad for *_, bad in groups):
                raise CliError(f"설계의 {where} 에 빠진 칸이 있거나 없는 이름을 가리킵니다: {e}")
        if title == "칸" and groups[-1][2]:
            break
    if any(bad for *_, bad in groups):
        e = Rejected(report("설계를 고쳐야 합니다.", groups))
        e.design = d
        raise e


def check_shape(d):
    """뜻을 볼 수 없게 만드는 잘못."""
    bad, r = [], d.rules
    for k, why in d.bend.items():
        if k not in BENDS:
            bad.append(f"bend.{k}: 풀 수 있는 것은 {', '.join(BENDS)} 입니다. 다른 검사는 놀 수 있는지를 재는 것이라 못 풉니다")
        elif not str(why).strip():
            bad.append(f"bend.{k}: 까닭(사용자가 한 말)을 적으세요")
    known = {*RULE_DEFAULTS, "prep_time", "round_time", "final_time", "lane_limit", "warn_at"}
    bad += [f"rules.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(sorted(known))}" for k in r if k not in known]
    bad += [f"rules.{k} 가 없습니다" for k in sorted(known - set(r))]
    if r["end"] not in ENDS:
        bad.append("rules.end 는 " + ", ".join(f"{k}({v})" for k, v in ENDS.items()) + " 가운데 하나입니다")
    if r["end"] == "boss" and not d.bosses:
        bad.append("rules.end 가 boss 인데 bosses 가 비었습니다")
    if not 1 <= len(d.modes) <= 4:
        bad.append("modes 는 1~4개입니다")
    for m in d.modes:
        if m.get("feel") not in FEELS:
            bad.append(f"modes 의 {m.get('name')}: feel 에 {', '.join(FEELS)} 가운데 하나를 적으세요. 모의가 그 느낌에 맞는지 봅니다")
    if not 1 <= d.people <= d.players:
        bad.append(f"target.people 은 1~{d.players} 입니다. 난이도를 맞출 사람 수입니다")
    for x in d.zone.get("acts", {}):
        if x not in ACTIONS:
            bad.append(f"zone.acts.{x}: 할 수 있는 일은 {', '.join(ACTIONS)} 입니다")
    both = set(d.zone.get("acts", {})) & set(d.presses)
    if both:
        bad.append(f"{', '.join(both)}: 버튼과 zone.acts 비콘에 둘 다 적었습니다. 하나만 고르세요")
    fields = {"id", "unit", "count", "hp", "armor", "gap", "burst", "start", "at"}
    for i, x in enumerate(d.rounds):
        for g in (x, *x.get("with", [])):
            odd = set(g) - fields - ({"ore", "with", "time", "press"} if g is x else set())
            if odd:
                bad.append(f"rounds[{i}]: 모르는 칸 {', '.join(sorted(odd))}")
        if len(x.get("with", [])) >= len(V_QUEUES):
            bad.append(f"rounds[{i}]: 무리는 with 까지 합쳐 {len(V_QUEUES)}개까지입니다")
    for b in d.bosses:
        fail = b.get("fail", "lose")
        if fail not in ("lose", "leave") and not (isinstance(fail, dict) and set(fail) == {"ore"} and fail["ore"] > 0):
            bad.append(f"보스 {b['id']}: fail 은 lose(진다), leave(그냥 사라진다), {{\"ore\": 수}}(돈을 뺏고 사라진다) 가운데 하나입니다")
    return bad


def check_units(d):
    bad = []
    owned = d.owned()
    walking = [(w, g) for w, g in d.foes() if w.startswith("rounds") or d.stats.get(g["unit"], {"id": 0})["id"] < 106 and ".guard" not in w]
    enemies = {w: g["unit"] for w, g in walking}
    buildings = {"core": d.unit_of("core"), **{b["id"]: b["unit"] for b in d.buildings},
                 **{b["guard"]["id"]: b["guard"]["unit"] for b in d.bosses if "guard" in b}}
    for role, unit in [*owned.items(), *enemies.items(), *buildings.items()]:
        if unit not in d.stats:
            return [f"{role}: 모르는 유닛 {unit}"]
    if d.presses:
        house, presses = d.button("house"), {f"btn_{k}": d.button(k) for k in d.presses}
        if house not in HOUSES:
            return [f"btn_house: {house} - 버튼으로 쓸 건물은 {', '.join(HOUSES)} 가운데 고릅니다"]
        if not set(presses.values()) <= set(HOUSES[house]) or len(set(presses.values())) < len(presses):
            return [f"roles.buttons 의 {', '.join(d.presses)} 는 {house} 에서 나오는 서로 다른 유닛이어야 합니다: {', '.join(HOUSES[house])}. "
                    "모자라면 나머지 일은 zone.acts 의 비콘으로 하세요"]
        for role, unit in presses.items():
            bad += [f"{r}: {unit} 은 버튼({role})이라 값과 이름을 따로 씁니다. 다른 유닛으로 바꾸세요" for r, u in {**owned, **enemies}.items() if u == unit]
        for unit in {*d.button_needs(), house} & set(buildings.values()):
            bad.append(f"{unit} 은 버튼에 쓰는 건물이라 본진이나 보스로 쓸 수 없습니다")
        food = d.roles["buttons"]["pylons"] * FOOD_EACH + (9 if d.unit_of("core") == "Protoss Nexus" and d.food == PYLON else 0)
        if not 160 <= food <= 209:
            bad.append(f"roles.buttons.pylons 로 인구가 {food} 이 됩니다. 160~209 로 맞추세요. 모자라면 유닛이 늘었을 때 버튼이 안 눌립니다")
    for role, unit in [*owned.items(), *enemies.items(), *buildings.items()]:
        if unit in scmap.CRASHING_UNITS:
            bad.append(f"{role}: {unit} - 놓으면 게임이 튕깁니다")
        if unit in VARIABLES:
            bad.append(f"{role}: {unit} - 골격이 변수로 쓰는 유닛입니다. 다른 것을 고르세요")
    if d.stats[d.unit_of("core")]["id"] < 106:
        bad.append(f"core: {d.unit_of('core')} - 건물이어야 합니다")
    for b in d.bosses:
        if "guard" in b and (b in d.walkers or d.stats[b["guard"]["unit"]]["id"] < 106):
            bad.append(f"{b['id']}: guard 는 보스 건물에 붙는 건물입니다. 길을 도는 보스에는 못 붙입니다")
    for group in (owned, buildings):
        seen = {}
        for role, unit in group.items():
            if unit in seen:
                bad.append(f"{role}, {seen[unit]}: 같은 유닛 {unit}. 이름·체력·피해가 유닛 종류마다 하나라 섞입니다")
            seen[unit] = role
    seen = {}
    for where, g in walking:
        spec = g["hp"], g.get("armor", 0)
        if seen.setdefault(g["unit"], (spec, where))[0] != spec:
            bad.append(f"{where}, {seen[g['unit']][1]}: 같은 유닛 {g['unit']} 의 체력이나 방어가 다릅니다. 유닛 종류마다 하나뿐이니 값을 맞추거나 다른 유닛을 쓰세요")
    for role, unit in [*owned.items(), *enemies.items()]:
        st = d.stats[unit]
        if st["speed"] <= 0 or st["id"] >= 106 or unit in NOT_WALKING:
            bad.append(f"{role}: {unit} - 혼자 움직이는 유닛이 아닙니다")
    for role in ("commander", *d.materials):
        if d.stats[owned[role]]["flyer"]:
            bad.append(f"{role}: 나는 유닛은 비콘을 벗어나 떠다닙니다. 걷는 유닛으로 바꾸세요")
    weapons = {}
    for r in d.defenders:
        unit, ground = owned[r], d.weapon(r)
        if not ground and not (d.flying and d.weapon(r, True)):
            bad.append(f"{r}: {unit} - 이 맵의 적을 칠 무기가 없습니다"); continue
        for w in d.guns(r):
            if w["range"] < 96:
                bad.append(f"{r}: {unit} 의 사거리 {w['range']/32:.1f}칸으로는 절벽 너머 길에 닿지 않습니다. 3칸 이상인 유닛을 고르세요")
            if weapons.setdefault(w["weapon"], r) != r:
                bad.append(f"{r}, {weapons[w['weapon']]}: 무기가 같습니다. 피해를 따로 줄 수 없으니 하나를 바꾸세요")
            if w["damage"] > 65535:
                bad.append(f"{r}: 한 발의 피해가 65535 를 넘습니다. power 를 낮추세요")
        if not 0 <= d.defenders[r].get("stims", STIMS) <= 100:
            bad.append(f"{r}: stims 는 0~100 입니다")
        if d.stims(r) and unit in enemies.values():
            bad.append(f"{r}: {unit} 은 체력이 스팀팩 횟수라 적으로도 쓸 수 없습니다. 적이나 {r} 의 유닛을 바꾸세요")
    if d.flying and not any(d.weapon(r, True) for r in d.defenders):
        bad.append("나는 적이 나오는데 공중을 치는 방어 유닛이 하나도 없습니다")
    for where, unit in enemies.items():
        if d.stats[unit]["permanent_cloak"] or "Dark Templar" in unit:
            bad.append(f"{where}: {unit} - 늘 숨어 있어 아무도 못 칩니다")
    return bad


def _apart(a, b):
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def check_plan(d):
    """좌표만 보고 아는 것. 실제로 걸을 수 있는지는 지형을 그린 뒤에 잰다."""
    bad = []
    if not 1 <= d.players <= 6:
        return ["players 는 1~6 입니다. 7 과 8 은 적과 골격이 씁니다"]
    if len(d.zones) != d.players:
        return ["zones 는 사람 수만큼 있어야 합니다"]
    for k, x in (("gifts", d.gifts), ("sends", d.sends)):
        if x and len(x) != d.players:
            return [f"common.{k} 는 사람 수만큼 적거나 아예 빼세요"]
    if len(d.modes) > 1 and len(d.common.get("modes", [])) != len(d.modes):
        return ["common.modes 는 난이도 수만큼 있어야 합니다. 난이도가 하나면 고르지 않고 바로 시작하니 빼도 됩니다"]
    for k in d.actions():
        if not d.how(k):
            bad.append(f"{k} 를 할 길이 없습니다. roles.buttons.{k} 에 버튼으로 뽑을 유닛을 적거나 zone.acts.{k} 에 비콘 자리를 적으세요")
    if d.presses and len(d.zone["boxes"].get("needs", [])) != len(d.button_needs()):
        return [*bad, f"zone.boxes.needs 에 {', '.join(d.button_needs()) or '빈 목록'} 자리를 차례로 적으세요. 버튼이 눌리려면 있어야 합니다"]
    rooms = d.common["rooms"]
    lack = {room_of(k) for k in d.common_boxes()} - set(rooms)
    if lack or bad:
        return bad + ([f"common.rooms 에 방 {', '.join(sorted(lack))} 의 상자를 적으세요"] if lack else [])
    rooms = d.rooms()
    w, h = d.map["size"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        bad.append("맵 크기는 64, 96, 128, 192, 256 에서 고릅니다")
    if set(d.map.get("reveal", [])) - set(ROOMS):
        bad.append(f"map.reveal 에는 처음부터 밝힐 방의 이름을 적습니다: {', '.join(ROOMS)}")
    path, size = d.zone["path"], d.zone["size"]
    if len(path) < 3:
        return ["path 는 모퉁이 3곳 이상이어야 돌 수 있습니다"]
    for r in d.rounds:
        for g in d.groups(r):
            if not 0 <= g["at"] < len(path):
                bad.append(f"{g['id']}: at 은 적이 나올 zone.path 모퉁이의 차례(0~{len(path) - 1})입니다")
    boxes = d.zone_boxes()
    for k, b in boxes.items():
        if not (0 <= b[0] < b[2] <= size[0] and 0 <= b[1] < b[3] <= size[1]):
            bad.append(f"zone 의 {k} {b} 가 구역 밖으로 나갑니다")
    inner = [(k, b) for k, b in boxes.items() if k != "arena"]
    bad += [f"zone 의 {k} 와 {o} 가 겹칩니다. 떨어뜨리세요" for i, (k, b) in enumerate(inner)
            for o, c in inner[i + 1:] if not _apart(b, c)]
    place = lambda unit: (d.stats[unit]["place_w"], d.stats[unit]["place_h"])
    least = {"core": (2, 2), "out": (3, 2), **{k: (3, 2) for k in boxes if k.startswith("do ")}}
    exact = {}
    if d.presses:
        least["hold"] = (4, 3)
        exact = {"house": place(d.button("house")), "pylon": place(d.food), **{f"need{i}": place(u) for i, u in enumerate(d.button_needs())}}
    for k, (bw, bh) in {**least, **exact}.items():
        b = boxes[k]
        if b[2] - b[0] < bw or b[3] - b[1] < bh:
            bad.append(f"zone 의 {k}: {bw}x{bh}칸 이상이어야 합니다")
        elif k in exact and (any(v != int(v) for v in b) or (b[2] - b[0], b[3] - b[1]) != (bw, bh)):
            bad.append(f"zone 의 {k}: 건물 자리라 칸에 맞춘 {bw}x{bh} 상자로 적으세요")
    # 파일런의 힘이 닿는 넓이는 타원이다. 넉넉히 가로 7, 세로 4칸 안에 두면 걸치지 않는다.
    if d.presses and d.food == PYLON:
        px, py = (boxes["pylon"][0] + boxes["pylon"][2]) / 2, (boxes["pylon"][1] + boxes["pylon"][3]) / 2
        for k in ("house", *(f"need{i}" for i in range(len(d.button_needs())))):
            b = boxes[k]
            if math.hypot(((b[0] + b[2]) / 2 - px) / 7, ((b[1] + b[3]) / 2 - py) / 4) > 1:
                bad.append(f"zone 의 {k} 가 pylon 에서 멉니다. 가로 7칸, 세로 4칸 안에 두어야 전기가 들어옵니다")
    for unit, b in d.floats().items():
        if any(max(b[0] - x, x - b[2], b[1] - y, y - b[3]) < 2.5 for x, y in lane_line(d)):
            bad.append(f"{unit} {b}: 떠서 옮겨 앉을 수 있는 건물이라 적의 길을 막을 수 있습니다. zone.path 에서 2.5칸 넘게 떨어뜨리세요 (자리에서 벗어나면 트리거가 데려옵니다)")
    common = list(d.common_boxes().items())
    for k, b in common:
        if (k.startswith(("draw", "pick", "shop", "exit", "gift", "send", "mode"))) and (b[2] - b[0] < 2 or b[3] - b[1] < 1.5):
            bad.append(f"common 의 {k}: 비콘 자리가 너무 좁습니다. 가로 2, 세로 1.5 칸 이상으로 하세요")
        o = rooms[room_of(k)]
        if not (o[0] <= b[0] and o[1] <= b[1] and b[2] <= o[2] and b[3] <= o[3]):
            bad.append(f"common 의 {k} {b} 가 {room_of(k)} 방 {o} 밖에 있습니다")
    rects = list(rooms.items())
    for i, (k, b) in enumerate(rects):
        if b[0] < 0 or b[1] < 0 or b[2] > w or b[3] > h:
            bad.append(f"{k} 방이 맵 밖으로 나갑니다")
        wide = [b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2]
        bad += [f"{k} 방과 {o} 방 사이가 2칸도 안 됩니다. 떨어뜨려야 사이를 막을 수 있습니다"
                for o, c in rects[i + 1:] if not _apart(wide, c)]
    bad += [f"common 의 {k} 와 {o} 가 겹칩니다. 떨어뜨리세요" for i, (k, b) in enumerate(common)
            for o, c in common[i + 1:] if not _apart(b, c)]
    arenas = [(f"{p}번 구역", d.box(p, boxes["arena"])) for p in d.humans]
    for i, (k, b) in enumerate(arenas):
        if b[0] < 0 or b[1] < 0 or b[2] > w or b[3] > h:
            bad.append(f"{k} {b} 이 맵 밖으로 나갑니다")
        bad += [f"{k} 과 {o} 이 겹칩니다" for o, c in arenas[i + 1:] if not _apart(b, c)]
        bad += [f"{o} 방이 {k} 과 겹칩니다" for o, c in rects if not _apart(b, c)]
    picks = [x["role"] for x in d.picks]
    if len(set(picks)) != len(picks):
        bad.append("고르기 비콘은 서로 다른 역할로 둡니다")
    kinds = d.pad_kinds()
    lack = [k for k in kinds if k not in d.pads]
    if lack:
        return bad + [f"pads 에 {', '.join(lack)} 의 비콘 종류를 적으세요"]
    if any("Beacon" not in d.pads[k] or d.pads[k] not in d.stats for k in kinds):
        bad.append("pads 에는 비콘 유닛만 씁니다")
    named = {}
    for k in kinds:
        # 비콘 이름은 종류마다 하나다. 하는 일이 다른데 종류가 같으면 이름 하나로 둘 다 알아듣게 적어야 한다.
        name = d.text["names"].get(f"pad_{k}")
        if named.setdefault(d.pads[k], (k, name))[1] != name:
            bad.append(f"pads 의 {k} 와 {named[d.pads[k]][0]} 가 같은 비콘인데 이름이 다릅니다. 이름은 종류마다 하나라, 비콘을 달리하거나 names 를 똑같이 적으세요")
    # 지형 붓은 가로 두 칸 단위로 찍힌다. 홀수 자리에 놓거나 홀수 폭을 뒤집으면 구역마다 모양이 한 칸씩 어긋난다.
    if size[0] % 2 or any(z["at"][0] % 2 for z in d.zones):
        bad.append("zones 의 x 와 zone.size 의 가로는 짝수여야 구역마다 길과 절벽이 똑같이 나옵니다")
    n = (3 + len(d.zone.get("acts", {})) + len(d.floats()) + len(path)) * d.players + len(common)
    if n > 240:
        bad.append(f"로케이션이 {n}개라 255개 한도에 너무 가깝습니다. 길 모퉁이나 비콘을 줄이세요")
    return bad


def outcomes(m):
    """조합이 줄 수 있는 것. 정해진 것이면 하나, 랜덤이면 results 의 칸 그대로. None 은 실패."""
    return m["results"] if "results" in m else [m["result"]]


def main_result(m):
    """조합의 이름으로 삼을 결과. 랜덤이면 가장 자주 나오는 것."""
    return collections.Counter(x for x in outcomes(m) if x).most_common(1)[0][0]


def check_rules(d):
    bad, r, rounds = [], d.rules, d.rounds
    kinds = {"commander", *d.materials, *d.defenders}
    slots = d.draw["slots"]
    if len(slots) not in (1, 2, 4, 8, 16) or not set(slots) <= kinds:
        bad.append("draw.slots 는 있는 역할로 1, 2, 4, 8, 16칸 가운데 하나입니다 (스위치로 고르게 뽑습니다)")
    for x in d.picks:
        if x["role"] not in kinds:
            bad.append(f"고르기의 {x['role']} 역할이 없습니다")
    if d.picks and not any("commander" in s["give"] for s in d.shops) and "commander" not in slots:
        bad.append("고르기 방이 있는데 조종 유닛을 얻을 길이 없습니다. shops 에서 팔거나 draw.slots 에 넣으세요")
    for s in d.shops:
        if not set(s["give"]) <= kinds or s["cost"] < 1:
            bad.append(f"shops {s}: 없는 역할을 주거나 값이 없습니다")

    needs = [collections.Counter(m["needs"]) for m in d.merges]
    for i, (m, n) in enumerate(zip(d.merges, needs)):
        got = outcomes(m)
        at = f"조합 {m.get('result', f'merges[{i}]')}"
        if not set(filter(None, got)) <= set(d.defenders) or not any(got) or not set(n) <= kinds:
            bad.append(f"{at}: 없는 역할이 있습니다. 결과는 방어 유닛이어야 합니다"); continue
        if len(got) not in (1, 2, 4, 8, 16):
            bad.append(f"{at}: results 는 2, 4, 8, 16칸입니다. 실패는 null 로 적습니다")
        if len(n) > 12 or sum(n.values()) < 2:
            bad.append(f"{at}: 재료는 2개 이상, 12종류 이하입니다")
        if sum(n.values()) > 8:
            bad.append(f"{at}: 재료가 8개를 넘으면 한 번에 올려 보내기 어렵습니다")
        if any(o is not n and o == n for o in needs):
            bad.append(f"{at}: 재료가 똑같은 조합이 또 있습니다. 재료를 바꾸세요")
        # 합쳐서 약해지면 조합이 함정이 된다. 랜덤이면 평균으로 본다.
        before = sum(d.defenders[k]["power"] * v for k, v in n.items() if k in d.defenders)
        after = sum(d.defenders[x]["power"] for x in got if x) / len(got)
        if after <= before:
            bad.append(f"{at}: power {after:.0f} 가 재료의 합 {before:.0f} 이하라 합치면 손해입니다. power 를 올리세요")
    if bad:
        return bad
    # 만들 수 없는 것과 아무 데도 안 쓰는 재료
    # 고르기 방이 있으면 사 온 조종 유닛은 거기로 간다. 구역에서 재료로 쓰려면 뽑거나 고르기 방에서 보내야 한다.
    have = (set(slots) | {x["role"] for x in d.picks} | set(r["start"]) - {"ore"}
            | {k for s in d.shops for k in s["give"] if k != "commander" or not d.picks})
    while True:
        more = {x for m in d.merges if set(m["needs"]) <= have for x in outcomes(m) if x} - have
        if not more:
            break
        have |= more
    lost = kinds - have - ({"commander"} if not any("commander" in m["needs"] for m in d.merges) else set())
    if lost:
        bad.append(f"얻을 길이 없는 역할: {', '.join(sorted(lost))}. 뽑기·비콘·조합 가운데 한 곳에 넣으세요")
    idle = set(d.materials) - {k for m in d.merges for k in m["needs"]} - {k for m in _options.missions(d) for k in m["needs"]}
    if idle:
        bad.append(f"쓸 데가 없는 재료: {', '.join(sorted(idle))}. 조합식에 넣거나 빼세요")
    if len(set(slots) & set(d.defenders)) < 2:
        bad.append("뽑아서 바로 싸울 유닛이 2종류도 안 됩니다. 무엇이 나올지 모르는 뽑기가 이 놀이의 뼈대입니다")
    if (len(d.merges) < 3 or depth(d) < 2) and "merge" not in d.bend:
        bad.append(f"조합식 {len(d.merges)}개, 단계 {depth(d)}개입니다. 뽑은 것을 합쳐 키우는 것이 이 놀이의 뼈대라 3개, 2단계는 있어야 합니다. "
                   "사용자가 조합 없이 하자고 했으면 bend.merge 에 까닭을 적으세요")

    for m in d.modes:
        if not 1 <= m["hp"] <= 100 or not 10 <= m.get("count", 100) <= 300 or not 0 <= m.get("pay", 100) <= 500:
            bad.append(f"modes 의 {m['name']}: hp 는 1~100(%), count 는 10~300(%), pay 는 0~500(%) 입니다")
        if m["ore"] + r["start"].get("ore", 0) < d.draw["cost"] and not set(r["start"]) - {"ore"}:
            bad.append(f"modes 의 {m['name']}: 시작 미네랄로 한 번도 못 뽑습니다")
    ids = [x["id"] for x in [*rounds, *d.bosses]]
    if len(set(ids)) < len(ids):
        bad.append("rounds 와 bosses 의 id 가 겹칩니다. 저마다 다르게 적으세요")
    low, high = (3, 80) if "length" in d.bend else (8, 70)
    if not low <= len(rounds) <= high:
        bad.append(f"라운드가 {len(rounds)}개입니다. {low}~{high}개여야 합니다" + ("" if "length" in d.bend else ". 사용자가 바라면 bend.length 에 까닭을 적으세요 (그래도 3~80)"))
    for n, x in enumerate(rounds, 1):
        most = max(m.get("count", 100) for m in d.modes) / 100
        for g in d.groups(x):
            if g["hp"] < 1 or g["count"] < 1 or not 1 <= g["burst"] <= 12 or g["gap"] < 1 or g["start"] < 0:
                bad.append(f"{g['id']}: 체력, 수, gap 은 1 이상, burst(한 번에 나오는 수)는 1~12, start 는 0 이상입니다"); continue
            # 여덟 바퀴가 카운트다운 1단위쯤이다. 라운드의 7할까지는 다 나와야 한다.
            if (g["start"] + math.ceil(g["count"] * most / g["burst"]) * g["gap"]) / 8 > d.time(n) * .7:
                bad.append(f"{g['id']}: {g['count']}마리가 라운드 안에 넉넉히 나오지 못합니다. 수나 gap 을 줄이거나 burst 를 늘리세요")
        if sum(g["count"] for g in d.groups(x)) * most >= r["lane_limit"]:
            bad.append(f"{x['id']}: 한 라운드에 {sum(g['count'] for g in d.groups(x)) * most:.0f}마리라 나오기만 해도 집니다. lane_limit 를 올리거나 수를 줄이세요")
        if x["ore"] < 0:
            bad.append(f"{x['id']}: ore 는 0 이상입니다")
    low, high = (3, 120) if "length" in d.bend else (12, 75)
    if not low <= minutes(d) <= high:
        bad.append(f"한 판이 약 {minutes(d):.0f}분입니다. {low}~{high}분이어야 합니다" + ("" if "length" in d.bend else ". 사용자가 바라면 bend.length 에 까닭을 적으세요 (그래도 3~120)"))
    if any(not 0 < n < r["lane_limit"] for n in r["warn_at"]):
        bad.append("warn_at 은 lane_limit 보다 작은 수로 적습니다")
    if d.sends and r["gift_ore"] < 1:
        bad.append("common.sends 가 있으니 rules.gift_ore 에 보낼 돈을 1 이상으로 적으세요")
    if not 0 <= r["mine_kills"] <= 5 or not 1 <= r["board_step"] <= 10 or not 2 <= r["mix_wait"] <= 200:
        bad.append("mine_kills 는 0~5, board_step 은 1~10, mix_wait 는 2~200(바퀴) 입니다")
    if d.how("sell") and any("refund" not in x for x in (d.roles["commander"], *d.materials.values(), *d.defenders.values())):
        bad.append("파는 버튼이나 비콘이 있으니 조종 유닛, 재료, 방어 유닛마다 refund 를 적으세요")
    for k in [*r["kill_rewards"], {"kills": "start", "give": r["start"]}]:
        if not set(k["give"]) <= {"ore", *kinds}:
            bad.append(f"보상 {k}: 없는 역할을 줍니다")

    last = {True: 0, False: 0}
    for b in d.bosses:
        still = b in d.buildings
        # 잡으면 끝나는 마지막 보스는 판이 끝날 때까지 기한을 둘 수 있다
        edge = len(rounds) + (r["end"] == "boss" and b is d.bosses[-1])
        if not (last[still] < b["from"] < b["until"] <= edge and b["from"] <= len(rounds)):
            bad.append(f"보스 {b['id']}: from < until 이고 앞 보스의 기한 뒤, {edge} 안이어야 합니다")
        if still and b["until"] - b["from"] < 2:
            bad.append(f"보스 {b['id']}: 기한이 2라운드보다 짧으면 보내고 돌아올 틈이 없습니다")
        if b["hp"] < 1 or b["hp"] > 8_000_000:
            bad.append(f"보스 {b['id']}: 체력은 1~8000000 입니다")
        if "guard" in b and "guard" not in d.common:
            bad.append(f"보스 {b['id']} 에 guard 가 있는데 common.guard 자리가 없습니다")
        last[still] = b["until"]
    return bad


def steps(d):
    """역할마다 조합을 몇 번 거쳐야 나오는가. 뽑기로 나오면 0."""
    level = collections.defaultdict(int)
    for _ in d.merges:
        for m in d.merges:
            for x in filter(None, outcomes(m)):
                if x not in m["needs"]:
                    level[x] = min(20, max(level[x], 1 + max(level[k] for k in m["needs"])))
    return level


def depth(d):
    return max(steps(d).values(), default=0)


def needed_messages(d):
    """이 설계에서 화면에 나올 수 있는 글."""
    r, techs = d.rules, d.open_techs()
    fails = [b.get("fail", "lose") for b in d.bosses]
    slots = [x for m in d.merges for x in outcomes(m)]
    rows = {
        "home": 1, "drawn": 1, "broke": 1, "first_round": 1, "round": 1, "last_round": 1, "next": 1, "lost": 1, "all_lost": 1, "won": 1, "leaderboard": 1,
        "choose": len(d.modes) > 1, "mode": len(d.modes) > 1, "picked": d.picks, "bought": d.shops, "merged": d.merges, "not_merged": d.mixes,
        "merge_failed": None in slots, "sold": d.how("sell"), "mine": SPIDER in techs, "stim": STIM in techs, "reward": r["kill_rewards"], "warn": r["warn_at"],
        "boss": d.buildings, "boss_walker": d.walkers, "guard": any("guard" in b for b in d.bosses), "boss_warn": d.bosses, "boss_dead": d.bosses,
        "boss_fail": "lose" in fails, "boss_left": any(f != "lose" for f in fails), "gift_sent": d.sends, "gift_got": d.gifts, "time_up": r["end"] != "time"}
    return [k for k, on in rows.items() if on]


# 게임 안 글에 쓰는 색: 기본색, 노랑, 흰색, 빨강, 초록. 임무 목표에는 노랑, 초록, 빨강이 다 있어야 한다.
COLORS = "\x02\x03\x04\x06\x07"
GOAL_COLORS = {"\x03": "제목 노랑(\\u0003)", "\x07": "이기는 조건 초록(\\u0007)", "\x06": "지는 조건 빨강(\\u0006)"}


def plain(s):
    """색 코드를 뺀 글. 줄바꿈은 남긴다."""
    return re.sub(r"[\x00-\x09\x0b\x0c\x0e-\x1f]", "", s)


def lit(s):
    """색으로 강조한 글인가. 노랑, 빨강, 초록이 있거나 두 색을 섞었으면 그렇다."""
    hue = set(s) & set(COLORS)
    return bool(hue & set("\x03\x06\x07")) or len(hue) > 1


def check_colors(d):
    t, bad = d.text, []
    odd = {c for s in strings([t, d.modes, d.options]) for c in s if c < " " and c not in "\r\n" + COLORS}
    if odd:
        bad.append(f"글에 안 쓰는 색 코드가 있습니다: {', '.join(f'0x{ord(c):02X}' for c in sorted(odd))}. 0x02 0x03 0x04 0x06 0x07 만 씁니다")
    left = [what for code, what in GOAL_COLORS.items() if code not in "".join(t["objectives"])]
    if left:
        bad.append(f"text.objectives 에 색을 넣으세요: {', '.join(left)}. 임무 목표에서 이기고 지는 법이 색으로 갈려야 합니다")
    said = {k: t["messages"][k] for k in needed_messages(d) if k != "leaderboard"}
    said.update({f"start[{i}]": s for i, s in enumerate(t["messages"]["start"])})
    dull = [k for k, s in said.items() if not lit(s)]
    if len(dull) * 2 > len(said):
        bad.append(f"text.messages 글 {len(said)}개 가운데 색으로 강조하지 않은 것이 {len(dull)}개입니다: {', '.join(dull)}. NOTES.md 의 '글' 에 있는 색 표대로 넣으세요")
    return bad


# 글에 쓸 수 있는 자리표. 늘 되는 것(draw_cost, limit, rounds, gift, players, mine_kills, shop1~, b_*, commander, core)은 뺐다.
HOLES = {"choose": ("names",), "mode": ("name", "ore"), "stim": ("names",), "mine": ("names",), "drawn": ("name",), "picked": ("name",), "bought": ("what",),
         "broke": ("cost",), "merged": ("name",), "sold": ("name", "refund"), "reward": ("kills", "reward"), "boss": ("name", "until"), "boss_walker": ("name", "until"),
         "guard": ("name", "boss"), "boss_warn": ("name",), "boss_dead": ("name", "ore"), "boss_fail": ("name",), "boss_left": ("name", "ore"), "warn": ("n",),
         "gift_sent": ("to", "ore"), "gift_got": ("to",), **{k: ("n", "name", "count", "size", "what", "income") for k in ("first_round", "round", "last_round")},
         "next": ("name", "count", "size", "what")}


def check_text(d):
    t, bad = d.text, []
    need = needed_messages(d)
    lacking = [k for k in need if not str(t["messages"].get(k, "")).strip()]
    if lacking:
        bad.append(f"text.messages 에 비었거나 빠진 글: {', '.join(lacking)}")
    if not t["messages"].get("start"):
        bad.append("text.messages.start 에 시작하자마자 무엇을 하는지 적으세요")
    for key in ("title", "description", "forces", "objectives", "briefing", "sizes", "names", "unit_names"):
        if not t.get(key):
            bad.append(f"text.{key} 가 비었습니다")
    for i, m in enumerate(d.modes):
        if not m.get("name", "").strip():
            bad.append(f"{i + 1}번째 난이도에 이름이 없습니다")
    for k in d.pad_kinds():
        if f"pad_{k}" not in t.get("names", {}):
            bad.append(f"text.names.pad_{k} 가 없습니다")
    for k, on in (("shop", d.shops), ("send", d.sends)):
        if on and not t.get("names", {}).get(f"sign_{k}"):
            bad.append(f"text.names.sign_{k} 가 없습니다. 값만큼 남은 미네랄을 눌렀을 때 보일 이름입니다")
    for k, need_ in (("draw", "{draw_cost}"), ("pick", "{commander}")):
        if need_ not in t.get("names", {}).get(f"pad_{k}", need_):
            bad.append(f"text.names.pad_{k} 에 {need_} 이 없습니다. 비콘을 눌렀을 때 무엇이 얼마나 드는지 보여야 합니다")
    for k in d.presses:
        if f"btn_{k}" not in t.get("names", {}):
            bad.append(f"text.names.btn_{k} 가 없습니다. 버튼을 누를 때 보일 이름입니다")
    for k in ("house", *d.presses) if d.presses else ():
        if d.button(k) not in t["unit_names"]:
            bad.append(f"text.unit_names 에 {d.button(k)} 가 없습니다. 글의 {{b_{k}}} 에 들어갑니다")
    mixed = any(r.get("with") for r in d.rounds)
    if mixed and "foe" not in t:
        bad.append("섞여 나오는 라운드가 있으니 text.foe 에 무리 하나를 적는 꼴을 적으세요 (예: \"{name} {count}마리 ({size})\")")
    if bad:
        return bad
    if mixed:
        bad += [f"text.messages.{k}: 섞여 나오는 라운드가 있으니 {{name}} 대신 {{what}} 을 쓰세요. {{name}} 은 첫 무리만 알려 줍니다"
                for k in ("first_round", "round", "last_round", "next") if "{what}" not in t["messages"][k]]
    for k in need:
        try:
            d.say(k, **dict.fromkeys(HOLES.get(k, ()), 1))
        except (KeyError, IndexError, ValueError) as e:
            bad.append(f"text.messages.{k}: 이 설계에서 못 쓰는 자리표 {e} 가 있습니다. 이 글에 쓸 수 있는 것: {', '.join(HOLES.get(k, ())) or '늘 되는 것만'}")
    for s in [*t["objectives"], *t["briefing"], *t["messages"]["start"], t["description"]]:
        try:
            d.fill(s, strong_small="", strong_large="")
        except (KeyError, IndexError, ValueError) as e:
            bad.append(f"글에 이 설계에서 못 쓰는 자리표 {e} 가 있습니다: {plain(s)!r}")
    if bad:
        return bad
    for k, path in t.get("sounds", {}).items():
        if k not in need and k != "start" or not re.fullmatch(r"sound\\[\w\\]+\.wav", path, re.I):
            bad.append(f"text.sounds.{k}: 이 설계에서 나오는 글의 이름에 스타에 원래 있는 소리의 경로(sound\\...\\이름.wav)를 적습니다")
    bad += check_colors(d)
    for role in [*d.owned(), "core", *(g["id"] for r in d.rounds for g in d.groups(r)), *(b["id"] for b in d.bosses)]:
        if not re.search("[가-힣]", d.name(role)) and re.search("[a-z]{3}", d.name(role)):
            bad.append(f"{role}: {d.name(role)} 를 부르는 이름이 없습니다. text.unit_names 에 적으세요")
    # 이름은 유닛 종류마다 하나라, 우리 편과 적이 같은 유닛을 쓰면 이름도 같아야 한다.
    called = {}
    for role in [*d.owned(), *(g["id"] for r in d.rounds for g in d.groups(r)), *(b["id"] for b in d.walkers)]:
        u = d.unit_of(role)
        if called.setdefault(u, d.name(role)) != d.name(role):
            bad.append(f"{role}: {u} 의 이름이 '{called[u]}' 와 '{d.name(role)}' 로 갈립니다. names 에서 하나로 맞추세요")
    for s in strings([{k: v for k, v in t.items() if k != "sounds"}, d.modes, d.options]):
        hit = re.search(r"을\(를\)|를\(을\)|이\(가\)|가\(이\)|은\(는\)|는\(은\)|과\(와\)|와\(과\)|\(으\)로", s)
        if hit:
            bad.append(f"글에 '{hit.group()}' 가 그대로 나옵니다: {s!r}")
        if '"' in s:
            bad.append(f"글에는 큰따옴표를 쓸 수 없습니다: {s!r}")
    return bad


# --- 앞서 만든 맵과 닮았는가 ---

ALIKE = {"길": .9, "유닛": .75, "조합식": .5, "라운드의 적": .5, "글": .3}      # 둘 이상이 이보다 닮으면 거절한다


def alike(a: dict, b: dict):
    """두 설계(JSON)가 갈래마다 얼마나 닮았나 (0~1). 길은 뒤집고 돌려도 같은 것으로 본다."""
    def ring(d):
        path = d["zone"]["path"]
        xs, ys = [p[0] for p in path], [p[1] for p in path]
        span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1
        pts = [((x - (min(xs) + max(xs)) / 2) / span, (y - (min(ys) + max(ys)) / 2) / span) for x, y in path]
        return [(ax + (bx - ax) * i / 8, ay + (by - ay) * i / 8) for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]) for i in range(8)]
    one, two = ring(a), ring(b)
    near = lambda p, q: sum(min(math.dist(x, y) for y in q) < .06 for x in p) / len(p)
    turned = [[(sx * x, sy * y) if not swap else (sx * y, sy * x) for x, y in one] for sx in (1, -1) for sy in (1, -1) for swap in (0, 1)]
    units = lambda d: {k: v["unit"] for k, v in {**d["roles"].get("materials", {}), **d["roles"]["defenders"], "commander": d["roles"]["commander"]}.items()}
    share = lambda p, q: len(p & q) / max(1, min(len(p), len(q)))
    ua, ub = units(a), units(b)
    # 유닛만 바꾼 조합식도 같은 것으로 보게, 유닛이 아니라 재료의 단계와 수로 견준다
    shape = lambda d: collections.Counter(tuple(sorted((k[0], n) for k, n in m["needs"].items())) for m in d["merges"])
    by_unit = lambda d, u: {(u.get(main_result(m)), frozenset((u.get(k), n) for k, n in m["needs"].items())) for m in d["merges"]}
    ra, rb = [r["unit"] for r in a["rounds"]], [r["unit"] for r in b["rounds"]]
    words = lambda d: {plain(s) for s in strings([d["text"]["messages"], d["text"]["objectives"], d["text"]["briefing"]]) if len(plain(s)) > 8}
    return {"길": max(min(near(t, two), near(two, t)) for t in turned), "유닛": share(set(ua.values()), set(ub.values())),
            "조합식": max(share(by_unit(a, ua), by_unit(b, ub)), (shape(a) & shape(b)).total() / max(1, min(len(a["merges"]), len(b["merges"]))) - .25),
            "라운드의 적": sum(x == rb[min(len(rb) - 1, i * len(rb) // len(ra))] for i, x in enumerate(ra)) / len(ra), "글": share(words(a), words(b))}


def check_copy(d, against=()):
    bad = []
    for path in [*sorted(glob.glob(os.path.join(HERE, "examples", "*", "design.json"))), *against]:
        if "copy" in d.bend or os.path.realpath(os.path.dirname(os.path.abspath(path))) == os.path.realpath(d.folder):
            continue
        hit = {k: v for k, v in alike(d.data, read_json(path)).items() if v > ALIKE[k]}
        if len(hit) >= 2:
            bad.append(f"{path} 와 너무 비슷합니다: " + ", ".join(f"{k} {v:.0%}" for k, v in hit.items())
                       + ". 새로 짜세요. 사용자가 비슷하게 해 달라고 했으면 bend.copy 에 까닭을 적으세요")
    return bad


def minutes(d):
    return (d.rules["prep_time"] + sum(d.time(n) for n in range(1, len(d.rounds) + 1))) * .672 / 60


def path_length(path):
    return sum(math.dist(a, b) for a, b in zip(path, path[1:] + path[:1]))


def lane_line(d):
    """길 가운데 선의 점. 구역 안 좌표다."""
    path = d.zone["path"]
    for (ax, ay), (bx, by) in zip(path, path[1:] + path[:1]):
        n = max(1, round(math.dist((ax, ay), (bx, by))))
        yield from ((ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n))


import _options  # noqa: E402  이 파일의 이름을 쓰므로 끝에서 부른다
