#!/usr/bin/env python3
"""뽑은 캐릭터를 합치고 강화해 함께 보스를 잡는 협동 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx
    python3 recipe.py out.scx --theme my-theme.json --unit "검투사=Fenix (Zealot)"
    python3 balance.py                 # 이길 수 있는지 모의로 잰다

보이는 글과 캐릭터 명단은 data/theme.json, 수치는 data/rules.json, 땅은 layout.py 에 있다.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import balance  # noqa: E402
import layout  # noqa: E402
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

SYS = "Player 8"             # 몬스터를 부리고 시계를 세는 컴퓨터
HELPER = "Terran Science Vessel"
TICKS = 12                   # 하이퍼 트리거에서 1초에 도는 바퀴 수로 잡은 값
SHOW = 18                    # 뽑힌 캐릭터가 단상에 서 있는 바퀴 수
ROLL = 128
HP_LIMIT = 2 ** 31 // 256 // 100     # 체력을 %로 바꿀 때 32비트를 넘지 않는 값 (83886)
STAR_COLOR = ("\\x05", "\\x07", "\\x03", "\\x11")
# 무기 강화 번호 -> (계열, 강화소, 둘째 단계부터 필요한 건물들)
LANES = {
    7: ("infantry", "Terran Engineering Bay", ["Terran Science Facility"]),
    8: ("vehicle", "Terran Armory", ["Terran Science Facility"]),
    13: ("psi", "Protoss Forge", ["Protoss Templar Archives", "Protoss Pylon"]),
    10: ("claw", "Zerg Evolution Chamber", ["Zerg Hive"]),
    11: ("spine", "Zerg Evolution Chamber", ["Zerg Hive"]),
}
STORM_CASTERS = ("Tassadar (Templar)", "Aldaris (Templar)", "Protoss High Templar")
FIREWORKS = {3: ("Terran Wraith", 1), 4: ("Terran Battlecruiser", 2)}
# 이 맵에 나올 길이 없는 건물의 죽은 수를 변수로 쓴다
SPARE = ["Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Bunker",
         "Terran Refinery", "Terran Supply Depot", "Terran Missile Turret", "Terran Nuclear Silo",
         "Protoss Gateway", "Protoss Stargate", "Protoss Nexus", "Protoss Photon Cannon", "Protoss Observatory",
         "Protoss Shield Battery", "Protoss Arbiter Tribunal", "Protoss Robotics Facility",
         "Protoss Citadel of Adun", "Protoss Fleet Beacon", "Zerg Spire", "Zerg Queen's Nest"]
OWN = ("req", "roll", "busy", "dry", "news", "hint", "here")
SHARED = ("people", "alive", "lost", "tell", "phase", "pay", "heal", "bomb", "adds", "hole", "absent",
          "clock1", "clock2", "clock3", "spawn1", "spawn2", "spawn3", "fill")


class RecipeError(ValueError):
    pass


# --- 글 ---

JOSA = {"이": ("이", "가"), "을": ("을", "를"), "은": ("은", "는"), "과": ("과", "와"),
        "으로": ("으로", "로"), "도": ("도", "도")}


def fill(text: str, values: dict) -> str:
    """{이름} 과 {이름:조사} 를 채운다. 값 끝의 색 코드는 받침을 볼 때 건너뛴다."""
    def one(m):
        key, josa = m.group(1), m.group(2)
        if key not in values:
            raise RecipeError(f"글에 모르는 자리가 있습니다: {{{key}}}")
        word = str(values[key])
        if not josa:
            return word
        if josa not in JOSA:
            raise RecipeError(f"모르는 조사입니다: {josa} (쓸 수 있는 것: {', '.join(JOSA)})")
        last = ord(re.sub(r"\\x..", "", word)[-1:] or " ")
        tail = (last - 0xAC00) % 28 if 0xAC00 <= last <= 0xD7A3 else 0
        closed = bool(tail) and not (josa == "으로" and tail == 8)      # ㄹ 받침 뒤에는 "로"
        return word + JOSA[josa][0 if closed else 1]
    return re.sub(r"\{(\w+)(?::(\w+))?\}", one, text)


def raw(text: str) -> str:
    """\\x03 처럼 적은 색을 실제 글자로. 유닛 이름과 맵 이름은 CLI 인자로 들어간다."""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), text)


def quoted(text: str) -> str:
    """트리거 글 안에 넣을 꼴. 색 코드 \\xNN 은 그대로 둔다."""
    text = text.replace('"', "'").replace("\n", "\\r\\n")
    text.encode("cp949")
    return text


# --- 자료 읽기 ---

def load(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def overlay(base: dict, top: dict, where="") -> dict:
    """적은 항목만 덮는다. 목록은 통째로 바꾼다. 모르는 항목은 오타로 본다."""
    out = copy.deepcopy(base)
    for key, value in top.items():
        if key.startswith("_"):
            continue
        if key not in base:
            raise RecipeError(f"모르는 항목입니다: {where}{key}")
        if isinstance(base[key], dict) and isinstance(value, dict):
            out[key] = overlay(base[key], value, f"{where}{key}.")
        else:
            out[key] = value
    return out


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {int(k): v for k, v in json.loads(proc.stdout).items()}


class Design:
    """테마와 규칙과 설치본의 유닛 자료를 묶어, 캐릭터와 적의 실제 수치를 정한다."""

    def __init__(self, theme=None, rules=None, units=None, stats=None):
        self.theme = overlay(load(os.path.join(HERE, "data", "theme.json")), theme or {})
        self.rules = overlay(load(os.path.join(HERE, "data", "rules.json")), rules or {})
        self.stats = stats or unit_stats()
        self.ids = {row["name"]: uid for uid, row in self.stats.items()}
        self.notices: list[str] = []
        self.swap(units or {})
        self.check_rules()
        self.kinds = [self.character(i, c) for i, c in enumerate(self.theme["characters"])]
        self.foes = {role: self.enemy(role, spec) for role, spec in self.rules["enemies"].items()}
        self.check_cast()
        self.pools = self.make_pools()

    @classmethod
    def from_args(cls, args):
        units = {}
        for pair in args.unit:
            role, sep, unit = pair.partition("=")
            if not sep:
                raise RecipeError('--unit 은 "역할=유닛" 꼴입니다')
            units[role.strip()] = unit.strip()
        theme = load(args.theme) if args.theme else None
        rules = load(args.rules) if args.rules else {}
        if args.players is not None:
            rules["players"] = args.players
        return cls(theme, rules, units)

    # 유닛 바꾸기. 역할은 캐릭터 이름이거나 적 이름(mob1, boss, 또는 테마의 이름)이다.
    def swap(self, units: dict) -> None:
        cast = {c["name"]: c for c in self.theme["characters"]}
        foes = dict(self.rules["enemies"])
        foes.update({self.theme["names"][r]: spec for r, spec in self.rules["enemies"].items()})
        for role, unit in units.items():
            spec = cast.get(role) or foes.get(role)
            if spec is None:
                raise RecipeError(f"모르는 역할입니다: {role}. 캐릭터 {', '.join(cast)} / 적 {', '.join(foes)}")
            spec["unit"] = unit
            if role in cast:
                self.notices.append(f"{role}: 유닛만 바꿨습니다. 소개 글(note)이 맞는지 보세요: {spec.get('note', '')}")

    def check_rules(self) -> None:
        r = self.rules
        if not 1 <= r["players"] <= 4:
            raise RecipeError("players 는 1~4 입니다 (작업장이 네 칸입니다)")
        for name, row in r["odds"].items():
            if not name.startswith("_") and (len(row) != 4 or sum(row) != ROLL or min(row) < 0):
                raise RecipeError(f"odds.{name} 은 별 1~4 의 몫 네 개이고 합이 {ROLL} 이어야 합니다: {row}")
        boss = r["boss"]
        if not 1 <= self.lives == len(boss["adds_seconds"]):
            raise RecipeError("boss.bomb_seconds 와 adds_seconds 는 보스가 일어나는 횟수만큼, 같은 개수로 적습니다")
        if r["enemies"]["boss"]["hp"] > HP_LIMIT:
            raise RecipeError(f"보스 체력은 {HP_LIMIT} 까지입니다. 더 질기게 하려면 bomb_seconds 와 adds_seconds 를 늘려 "
                              f"한 번 더 일어나게 하세요")
        for g in range(1, 5):
            if not any(c["stars"] == g for c in self.theme["characters"]):
                raise RecipeError(f"별 {g} 캐릭터가 하나는 있어야 합니다")
        if len(self.theme["characters"]) > 20:
            raise RecipeError("캐릭터는 20명까지입니다")
        names = [c["name"] for c in self.theme["characters"]]
        if len(set(names)) != len(names):
            raise RecipeError("이름이 같은 캐릭터가 있습니다")

    def fighter(self, role: str, unit: str) -> dict:
        """때리는 지상 유닛인지 보고 무기 자료를 돌려준다."""
        if unit not in self.ids:
            raise RecipeError(f"{role}: 모르는 유닛입니다: {unit} (splash-cli unit types 참고)")
        row = self.stats[self.ids[unit]]
        gun = row
        if row["ground_weapon"] == 130 and row["subunit1"] != 228:
            gun = self.stats[row["subunit1"]]
        why = None
        if row["staredit_group"] & 0x10 or not row["staredit_group"] & 0x8 or unit in scmap.CRASHING_UNITS:
            why = "움직이는 전투 유닛이 아닙니다"
        elif row["flyer"]:
            why = "공중 유닛입니다. 섬을 넘나들고, 땅만 때리는 짝이 생깁니다"
        elif "Siege Mode" in unit or "Turret" in unit:
            why = "움직이지 못합니다"
        elif row["permanent_cloak"]:
            why = "늘 숨어 있는데 이 맵에는 탐지 수단이 없습니다"
        elif gun["ground_weapon"] == 130 or unit in ("Zerg Lurker", "Protoss Reaver", "Warbringer (Reaver)"):
            why = "그냥 두면 땅을 때리지 못합니다"
        elif unit == "Zerg Broodling":
            why = "시간이 지나면 저절로 사라집니다"
        if why:
            raise RecipeError(f"{role}: {unit} 은 쓸 수 없습니다. {why}")
        hits = max(1, gun["ground_hits"]) * max(1, gun["ground_dmg_factor"])
        return {"unit": unit, "id": self.ids[unit], "weapon": gun["ground_weapon"], "size": row["size"], "armor": 0,
                "type": gun["ground_dmg_type"], "rate": hits * balance.FPS / max(1, gun["ground_cooldown"]),
                "melee": gun["ground_range"] <= 64, "upgrade": gun["ground_dmg_upgrade"],
                "shielded": row["shields"] > 0, "score": row["destroy_score"]}

    def character(self, index: int, spec: dict) -> dict:
        """별마다 정한 체력과 화력을 그 유닛의 공격 속도와 형태에 맞춰 나눈다."""
        name = spec["name"]
        k = self.fighter(name, spec["unit"])
        if k["upgrade"] not in LANES:
            raise RecipeError(f"{name}: {spec['unit']} 은 강화소에서 올릴 수 있는 무기가 아닙니다")
        if spec["stars"] not in (1, 2, 3, 4):
            raise RecipeError(f"{name}: stars 는 1~4 입니다")
        g = self.rules["grades"][spec["stars"] - 1]
        mean = sum(balance.SIZE_FACTOR[k["type"]]) / 3
        damage = max(1, round(g["dps"] / k["rate"] / mean))
        hp = round(g["hp"] * (self.rules["melee_hp"] if k["melee"] else 1))
        k.update(index=index, name=name, stars=spec["stars"], grade=spec["stars"] - 1, note=spec.get("note", ""),
                 lane=LANES[k["upgrade"]][0], hp=hp, damage=damage, dps=g["dps"],
                 bonus=max(1, round(damage * self.rules["upgrade"]["bonus"])))
        return k

    def enemy(self, role: str, spec: dict) -> dict:
        f = self.fighter(self.theme["names"][role], spec["unit"]) | {"role": role, "shielded": False}
        if role == "bomber" and spec["unit"] != "Infested Terran":
            raise RecipeError("bomber: 달려들어 터지는 유닛은 Infested Terran 뿐입니다")
        if role != "bomber" and spec["unit"] == "Infested Terran":
            raise RecipeError(f"{role}: Infested Terran 은 한 번 때리면 사라집니다")
        f.update({k: v for k, v in spec.items() if k != "unit"})
        soft = [balance.SIZE_FACTOR[f["type"]][k["size"] - 1] for k in self.kinds]
        f["dps"] = f["damage"] * f["rate"] * sum(soft) / len(soft)
        return f

    def check_cast(self) -> None:
        seen, guns = {}, {}
        for who in [*self.kinds, *self.foes.values()]:
            name = who.get("name") or self.theme["names"][who["role"]]
            for table, key, what in ((seen, who["id"], "유닛"), (guns, who["weapon"], "무기")):
                if key in table:
                    raise RecipeError(fill("{a:과} {b:이} ", {"a": name, "b": table[key]}) + f"같은 {what}({who['unit']})입니다. "
                                      f"이름·능력치는 종류마다 하나뿐이라 나눌 수 없습니다")
                table[key] = name
        if len(self.lanes) > 3:
            raise RecipeError(f"강화 계열은 셋까지입니다 (작업장 자리). 지금은 {', '.join(self.lanes)}")

    @property
    def lives(self) -> int:
        """보스를 몇 번 쓰러뜨려야 하는가."""
        return len(self.rules["boss"]["bomb_seconds"])

    @property
    def lanes(self) -> list[str]:
        return sorted({k["lane"] for k in self.kinds})

    def make_pools(self) -> dict[str, list[tuple[dict, int, int]]]:
        """주머니마다 (캐릭터, 처음 눈, 끝 눈). 한 별의 몫을 그 별의 캐릭터가 고르게 나눈다."""
        rows = {k: v for k, v in self.rules["odds"].items() if not k.startswith("_")}
        only = lambda g: [ROLL if i == g else 0 for i in range(4)]
        rows.update({f"merge{g}": only(g) for g in (1, 2, 3)}, **{f"fall{g}": only(g) for g in (0, 1, 2)})
        out = {}
        for pool, weights in rows.items():
            at, out[pool] = 0, []
            for grade, weight in enumerate(weights):
                who = [k for k in self.kinds if k["grade"] == grade]
                for i, k in enumerate(who):
                    n = weight * (i + 1) // len(who) - weight * i // len(who)
                    if n:
                        out[pool].append((k, at, at + n - 1))
                        at += n
        return out

    def values(self) -> dict:
        d, names = self.rules["draw"], self.theme["names"]
        v = {"noun": self.theme["noun"], "currency": self.theme["currency"], "price": d["price"],
             "premium_price": d["premium_price"], "start_draws": d["start_draws"], "pity": d["pity"],
             "slots": self.rules["slots"], "lives": self.lives, "players": self.rules["players"]}
        return v | {k: names[k] for k in ("boss", "bomber", "helper")}

    def say(self, text: str, **more) -> str:
        return fill(text, self.values() | more)

    def text(self, key: str, **more) -> str:
        return self.say(self.theme["texts"][key], **more)

    def title_of(self, k: dict) -> str:
        return f"{STAR_COLOR[k['grade']]}{'★' * k['stars']}"

    def zone_name(self, i: int) -> str:
        return self.theme["zones"][i]


# --- 트리거 ---

def trigger(owners, conditions, actions, once=False) -> str:
    who = ",".join(f'"{o}"' for o in ([owners] if isinstance(owners, str) else owners))
    if len(conditions) > 16 or len(actions) > 63:
        raise RecipeError(f"트리거 하나에 조건 {len(conditions)}, 액션 {len(actions)}개는 넣을 수 없습니다")
    body = list(actions) + ([] if once else ["Preserve Trigger()"])
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


class Script:
    def __init__(self, design: Design):
        self.d, self.r = design, design.rules
        self.lives = design.lives
        self.people = [f"Player {i}" for i in range(1, self.r["players"] + 1)]
        if max(len(OWN), len(SHARED)) > len(SPARE):
            raise RecipeError("변수로 쓸 칸이 모자랍니다")
        # 사람 칸과 시스템 칸은 임자가 달라 같은 유닛 이름을 나눠 써도 섞이지 않는다
        self.slot = {**dict(zip(OWN, SPARE)), **dict(zip(SHARED, SPARE))}
        self.pool_id = {name: i + 1 for i, name in enumerate(design.pools)}
        self.out: list[str] = []

    # 짧은 표기
    def mine(self, name, how, n):
        return f'Deaths("Current Player", "{self.slot[name]}", {how}, {n})'

    def let(self, name, how, n):
        return f'Set Deaths("Current Player", "{self.slot[name]}", {how}, {n})'

    def sys(self, name, how, n):
        return f'Deaths("{SYS}", "{self.slot[name]}", {how}, {n})'

    def put(self, name, how, n):
        return f'Set Deaths("{SYS}", "{self.slot[name]}", {how}, {n})'

    def show(self, key, **more):
        return f'Display Text Message(Always Display, "{quoted(self.d.text(key, **more))}")'

    def add(self, owners, conditions, actions, once=False):
        self.out.append(trigger(owners, conditions, actions, once))

    @staticmethod
    def switch(n, state="set"):
        return f'Switch("Switch {n}", {state})'

    @staticmethod
    def turn(n, state="set"):
        return f'Set Switch("Switch {n}", {state})'

    def build(self) -> str:
        for part in (self.opening, self.clear_news, self.stage, self.falls, self.draw, self.merge, self.roll,
                     self.money, self.gates, self.messages, self.finish, self.keeper, self.hunting,
                     self.guards, self.boss, self.watch):
            part()
        self.out += scmap.hyper_triggers(SYS)
        return scmap.TRIGGER_SEP.join(self.out)

    # 스위치 1~7 뽑기 눈, 8~9 몬스터 자리, 10~11 구덩이, 12~14 열린 발판, 15 보스 깨움, 16 첫 준비
    OPEN = {2: 12, 3: 13, 4: 14}
    WAKE, READY = 15, 16

    def opening(self):
        r = self.r
        for p in self.people:
            self.add(p, [], [f'Set Alliance Status("{q}", Allied Victory)' for q in self.people if q != p]
                     + [self.let("here", "Set To", 1), self.put("people", "Add", 1),
                        f'Set Resources("Current Player", Set To, {r["draw"]["price"] * r["draw"]["start_draws"]}, ore)',
                        f'Create Unit("Current Player", "{HELPER}", 1, "helper")',
                        f'Set Invincibility("Current Player", "{HELPER}", "Anywhere", enabled)',
                        f'Set Mission Objectives("{quoted(self.d.say(self.d.theme["objectives"]))}")',
                        f'Leader Board Points("{quoted(self.d.text("board"))}", Custom)',
                        "Leaderboard Computer Players(disabled)",
                        'Center View("draw")', self.show("intro"), 'Minimap Ping("draw")'], once=True)

    def clear_news(self):
        """자랑은 한 바퀴만 남긴다. 앞 번호 사람은 다음 바퀴에, 뒤 번호 사람은 이번 바퀴에 한 번씩 본다."""
        self.add(self.people, [self.mine("news", "At least", 1)], [self.let("news", "Set To", 0)])
        self.add(self.people, [self.mine("hint", "At least", 1)], [self.let("hint", "Subtract", 1)])

    def stage(self):
        self.add(self.people, [self.mine("busy", "At least", 1)], [self.let("busy", "Subtract", 1)])
        self.add(self.people, [self.mine("busy", "Exactly", 1)],
                 ['Move Unit("Current Player", "Men", All, "stage", "plaza")'])     # 단상에서 걸어 내려가도 데려온다

    def falls(self):
        for k in self.d.kinds:
            star = f'Set Score("Current Player", Subtract, {k["stars"]}, Custom)'
            dead = f'Deaths("Current Player", "{k["unit"]}", At least, 1)'
            take = f'Set Deaths("Current Player", "{k["unit"]}", Subtract, 1)'
            if k["grade"]:
                self.add(self.people, [dead, self.mine("req", "Exactly", 0)],
                         [take, star, self.show("demoted", name=k["name"]),
                          self.let("req", "Set To", self.pool_id[f"fall{k['grade'] - 1}"])])
            else:
                self.add(self.people, [dead], [take, star, self.show("fallen", name=k["name"])])

    def draw(self):
        d, slots = self.r["draw"], self.r["slots"]
        free = [self.mine("req", "Exactly", 0), self.mine("busy", "Exactly", 0)]
        # 도우미도 Men 에 들므로 자리 수 이하면 캐릭터는 자리 수보다 하나 적다
        room = f'Command("Current Player", "Men", At most, {slots})'
        at = lambda pad: f'Bring("Current Player", "{HELPER}", "{pad}", At least, 1)'
        rich = lambda n: f'Accumulate("Current Player", At least, {n}, ore)'
        pay = lambda n: f'Set Resources("Current Player", Subtract, {n}, ore)'
        go = lambda pool: [self.let("req", "Set To", self.pool_id[pool]), self.let("busy", "Set To", SHOW)]
        self.add(self.people, [at("draw"), rich(d["price"]), room, *free, self.mine("dry", "At least", d["pity"] - 1)],
                 [pay(d["price"]), self.show("pity"), *go("pity")])
        self.add(self.people, [at("draw"), rich(d["price"]), room, *free],
                 [pay(d["price"]), self.let("dry", "Add", 1), *go("draw")])
        self.add(self.people, [at("premium"), rich(d["premium_price"]), room, *free],
                 [pay(d["premium_price"]), *go("premium")])
        quiet = [self.mine("hint", "Exactly", 0), *free]
        later = self.let("hint", "Set To", 6 * TICKS)
        full = f'Command("Current Player", "Men", At least, {slots + 1})'
        for pad, price in (("draw", d["price"]), ("premium", d["premium_price"])):
            self.add(self.people, [at(pad), full, *quiet], [self.show("full"), later])
            self.add(self.people, [at(pad), f'Accumulate("Current Player", At most, {price - 1}, ore)', *quiet],
                     [self.show("poor"), later])

    def merge(self):
        free = [self.mine("req", "Exactly", 0), self.mine("busy", "Exactly", 0)]
        on = lambda k, n: f'Bring("Current Player", "{k["unit"]}", "merge", At least, {n})'
        off = lambda k, n: f'Remove Unit At Location("Current Player", "{k["unit"]}", {n}, "merge")'
        for g in (0, 1, 2):
            who = [k for k in self.d.kinds if k["grade"] == g]
            for i, a in enumerate(who):
                for b in who[i:]:
                    pair = a is b
                    self.add(self.people, [on(a, 2)] + free if pair else [on(a, 1), on(b, 1)] + free,
                             ([off(a, 2)] if pair else [off(a, 1), off(b, 1)])
                             + [f'Set Score("Current Player", Subtract, {2 * (g + 1)}, Custom)',
                                self.let("req", "Set To", self.pool_id[f"merge{g + 1}"]),
                                self.let("busy", "Set To", SHOW)])
        self.add(self.people, ['Bring("Current Player", "Men", "merge", At least, 1)',
                               self.mine("hint", "Exactly", 0), *free],
                 [self.show("merge_hint"), self.let("hint", "Set To", 6 * TICKS)])

    def roll(self):
        asked = self.mine("req", "At least", 1)
        self.add(self.people, [asked], [self.let("roll", "Set To", 0)]
                 + [self.turn(n, "randomize") for n in range(1, 8)])
        for n in range(1, 8):
            self.add(self.people, [asked, self.switch(n)], [self.let("roll", "Add", 1 << (n - 1))])
        for pool, rows in self.d.pools.items():
            fall, merged = pool.startswith("fall"), pool.startswith("merge")
            for k, lo, hi in rows:
                spot = "plaza" if fall else f"stage{k['stars']}"
                acts = []
                if k["stars"] in FIREWORKS and not fall:
                    boom, n = FIREWORKS[k["stars"]]
                    acts += [f'Create Unit("Current Player", "{boom}", {n}, "{spot}")',
                             f'Kill Unit("Current Player", "{boom}")', f'Minimap Ping("{spot}")',
                             self.let("news", "Set To", k["index"] + 1)]
                if k["stars"] >= 3 and pool in ("draw", "pity"):
                    acts.append(self.let("dry", "Set To", 0))
                acts += [f'Create Unit("Current Player", "{k["unit"]}", 1, "{spot}")',
                         f'Set Score("Current Player", Add, {k["stars"]}, Custom)',
                         self.show("merged" if merged else "got", stars=self.d.title_of(k), name=k["name"],
                                   note=self.d.say(k["note"])),
                         self.let("req", "Set To", 0)]
                self.add(self.people, [self.mine("req", "Exactly", self.pool_id[pool]),
                                       self.mine("roll", "At least", lo), self.mine("roll", "At most", hi)], acts)

    def money(self):
        inc = self.r["income"]
        for score in (1000, 200, 50):
            self.add(self.people, [f'Score("Current Player", Kills, At least, {score})'],
                     [f'Set Score("Current Player", Subtract, {score}, Kills)',
                      f'Set Resources("Current Player", Add, {score // 50 * inc["ore_per_50_kills_score"]}, ore)'])
        self.add(self.people, [self.sys("pay", "Exactly", 1)],
                 [f'Set Resources("Current Player", Add, {inc["allowance"]}, ore)'])
        self.add(self.people, [self.sys("heal", "Exactly", 1)],
                 [f'Modify Unit {what} Points("Current Player", "Men", 100, 0, "village")' for what in ("Hit", "Shield")])

    def move_cast(self, start, goal):
        # Men 으로 옮기면 도우미까지 따라가므로 캐릭터를 하나씩 적는다
        return [f'Move Unit("Current Player", "{k["unit"]}", All, "{start}", "{goal}")' for k in self.d.kinds]

    def gates(self):
        names = self.d.theme["names"]
        for z in (1, 2, 3, 4):
            stand = f'Bring("Current Player", "Men", "gate{z}", At least, 1)'
            is_open = [self.switch(self.OPEN[z])] if z > 1 else []
            self.add(self.people, [stand, *is_open], self.move_cast(f"area{z}", f"arrive{z}")
                     + ([self.turn(self.WAKE)] if z == 4 else []))
            if z > 1:
                self.add(self.people, [stand, self.switch(self.OPEN[z], "not set"), self.mine("hint", "Exactly", 0)],
                         [self.show("closed", guard=names[f"guard{z - 1}"]), self.let("hint", "Set To", 6 * TICKS)])
            self.add(self.people, [f'Bring("Current Player", "Men", "back{z}", At least, 1)'],
                     self.move_cast(f"exit{z}", "plaza"))

    # tell 값: 1~3 수문장이 쓰러짐, 4 보스 깨어남, 5 보스 되살아남
    def messages(self):
        t = self.d.theme
        for g in (1, 2, 3):
            reward = self.r["enemies"][f"guard{g}"]["reward"]
            self.add(self.people, [self.sys("tell", "Exactly", g)],
                     [f'Set Resources("Current Player", Add, {reward}, ore)', f'Minimap Ping("gate{g + 1}")',
                      self.show("open", guard=t["names"][f"guard{g}"], reward=reward, zone=self.d.zone_name(g))])
        self.add(self.people, [self.sys("tell", "Exactly", 4)], [self.show("boss_wake"), 'Minimap Ping("lair")'])
        for phase in range(1, self.lives):
            self.add(self.people, [self.sys("tell", "Exactly", 4 + phase)],
                     [self.show("boss_again", left=self.lives - phase), 'Minimap Ping("lair")'])
        for i, hole in enumerate("abc", 1):
            self.add(self.people, [self.sys("bomb", "Exactly", 1), self.sys("hole", "Exactly", i)],
                     [self.show("bomb_warn", hole=t["holes"][i - 1]), f'Minimap Ping("hole_{hole}")'])
        for n, p in enumerate(self.people, 1):
            others = [q for q in self.people if q != p]
            for k in self.d.kinds:
                if k["stars"] in FIREWORKS and others:
                    self.add(others, [f'Deaths("{p}", "{self.slot["news"]}", Exactly, {k["index"] + 1})'],
                             [self.show("news", seat=n, stars=self.d.title_of(k), name=k["name"])])
        self.add(self.people, [self.sys("lost", "Exactly", 1)], [self.show("wipe_warn")])

    def finish(self):
        for hope in ('Command("Current Player", "Men", At least, 2)',
                     f'Accumulate("Current Player", At least, {self.r["draw"]["price"]}, ore)',
                     self.mine("req", "At least", 1), self.mine("busy", "At least", 1)):
            self.add(self.people, [hope], [self.put("alive", "Set To", 1)])
        self.add(self.people, [self.sys("phase", "Exactly", self.lives + 1)], [self.show("win"), "Victory()"], once=True)
        self.add(self.people, [self.sys("lost", "At least", 5 * TICKS)], [self.show("lose"), "Defeat()"], once=True)

    # --- 여기부터 Player 8. 사람 트리거가 모두 돈 다음에 돈다 ---

    def keeper(self):
        """빈자리 치우기, 시계, 주사위."""
        for p in self.people:
            self.add(SYS, ["Elapsed Time(At least, 3)", f'Deaths("{p}", "{self.slot["here"]}", Exactly, 0)'],
                     [f'Remove Unit("{p}", "Any unit")'], once=True)
        self.add(SYS, [], [self.turn(n, "randomize") for n in (8, 9, 10, 11)])
        self.add(SYS, [], [self.put("pay", "Set To", 1)], once=True)     # 시작하자마자 용돈이 나가지 않게
        for name, seconds in (("pay", self.r["income"]["allowance_seconds"]), ("heal", 2)):
            self.add(SYS, [], [self.put(name, "Add", 1)])
            self.add(SYS, [self.sys(name, "At least", round(seconds * TICKS) + 1)], [self.put(name, "Set To", 1)])
        self.add(SYS, [self.sys("tell", "At least", 1)], [self.put("tell", "Set To", 0)])

    def by_people(self):
        """사람 수에 따라 갈리는 줄. (번호, 조건)"""
        return [(n - 1, self.sys("people", "Exactly", n)) for n in range(1, len(self.people) + 1)]

    def hunting(self):
        begin = "Elapsed Time(At least, 3)"
        self.add(SYS, [begin, self.switch(self.READY, "not set")], [self.put("fill", "Set To", 1)], once=True)
        three = {"a": ("set", "set"), "b": ("set", "not set"), "c": ("not set", "set")}
        for z, zone in enumerate(self.r["zones"], 1):
            mob, clock, spawn = self.d.foes[zone["mob"]]["unit"], f"clock{z}", f"spawn{z}"
            is_open = [self.switch(self.OPEN[z])] if z > 1 else [begin]
            for i, crowd in self.by_people():
                self.add(SYS, [crowd, self.sys("fill", "Exactly", z)],
                         [f'Create Unit("{SYS}", "{mob}", {n}, "spawn{z}{s}")'
                          for s, n in zip("abc", split3(zone["keep"][i])) if n])
                self.add(SYS, [crowd, *is_open], [self.put(clock, "Add", i + 1)])
            full = round(zone["every"] * TICKS)
            # 한 바퀴에 최대 4씩 오르므로 넘친 몫을 버리지 않게 뺀다. 가득 차면 시계를 멈춘다.
            for i, crowd in self.by_people():
                self.add(SYS, [crowd, self.sys(clock, "At least", full),
                               f'Bring("{SYS}", "{mob}", "zone{z}", At most, {zone["keep"][i] - 1})'],
                         [self.put(clock, "Subtract", full), self.put(spawn, "Set To", 1)])
            self.add(SYS, [self.sys(clock, "At least", full)], [self.put(clock, "Set To", full)])
            for s, (one, two) in three.items():
                self.add(SYS, [self.sys(spawn, "Exactly", 1), self.switch(8, one), self.switch(9, two)],
                         [f'Create Unit("{SYS}", "{mob}", 1, "spawn{z}{s}")', self.put(spawn, "Set To", 0)])
        self.add(SYS, [self.sys("fill", "At least", 1)], [self.put("fill", "Set To", 0)])

    def guards(self):
        """수문장은 사람 수만큼 나온다. 하나만 두면 여럿이 한꺼번에 때려 순식간에 끝난다."""
        begin = "Elapsed Time(At least, 3)"
        for i, crowd in self.by_people():
            self.add(SYS, [begin, crowd, self.switch(self.READY, "not set")],
                     [f'Create Unit("{SYS}", "{self.d.foes[f"guard{z}"]["unit"]}", {i + 1}, "guard{z}")' for z in (1, 2, 3)])
        self.add(SYS, [begin], [self.turn(self.READY)], once=True)
        for z in (1, 2, 3):
            unit = self.d.foes[f"guard{z}"]["unit"]
            # 몇 마리가 나왔는지 세지 않고 "죽은 적이 있고 남은 것이 없다"로 본다. 생성이 덜 되어도 막히지 않는다.
            self.add(SYS, [f'Deaths("{SYS}", "{unit}", At least, 1)', f'Command("{SYS}", "{unit}", Exactly, 0)',
                           self.sys("tell", "Exactly", 0)],
                     [f'Set Deaths("{SYS}", "{unit}", Set To, 0)', self.put("tell", "Set To", z),
                      self.turn(self.OPEN[z + 1])] + ([self.put("fill", "Set To", z + 1)] if z < 3 else []))

    def boss(self):
        b, unit = self.r["boss"], self.d.foes["boss"]["unit"]
        dead = f'Deaths("{SYS}", "{unit}", At least, 1)'
        forget = f'Set Deaths("{SYS}", "{unit}", Set To, 0)'
        restart = [self.put("bomb", "Set To", 2), self.put("adds", "Set To", 1), self.put("absent", "Set To", 0)]
        # 뒤 싸움부터 본다. 거꾸로 두면 한 바퀴에 두 번 넘어갈 수 있다.
        self.add(SYS, [self.sys("phase", "Exactly", self.lives), dead], [forget, self.put("phase", "Set To", self.lives + 1)])
        for phase in range(self.lives - 1, 0, -1):
            self.add(SYS, [self.sys("phase", "Exactly", phase), dead],
                     [forget, self.put("phase", "Set To", phase + 1), self.put("tell", "Set To", 4 + phase), *restart])
        self.add(SYS, [self.sys("phase", "Exactly", 0), self.switch(self.WAKE)],
                 [self.put("phase", "Set To", 1), self.put("tell", "Set To", 4), *restart])
        fighting = [self.sys("phase", "At least", 1), self.sys("phase", "At most", self.lives)]
        # 보스가 없으면 만든다. 자리가 막혀 못 만들었을 때도 이 줄이 다시 만들어 판이 멈추지 않는다.
        self.add(SYS, [*fighting, f'Command("{SYS}", "{unit}", Exactly, 0)'], [self.put("absent", "Add", 1)])
        for i, crowd in self.by_people():
            self.add(SYS, [*fighting, crowd, self.sys("absent", "At least", TICKS)],
                     [f'Create Unit("{SYS}", "{unit}", 1, "lair")',
                      f'Modify Unit Hit Points("{SYS}", "{unit}", {b["hp_percent"][i]}, 0, "lair")',
                      self.put("absent", "Set To", 0)])
        # 자폭병: 구덩이를 먼저 알리고 2초 뒤에 나온다
        bomber, adds = self.d.foes["bomber"]["unit"], self.d.foes[b["adds_role"]]["unit"]
        self.add(SYS, fighting, [self.put("bomb", "Add", 1), self.put("adds", "Add", 1)])
        for phase in range(1, self.lives + 1):
            now = self.sys("phase", "Exactly", phase)
            for i, (one, two) in enumerate((("set", "set"), ("set", "not set"), ("not set", "set")), 1):
                self.add(SYS, [now, self.sys("bomb", "At least", round(b["bomb_seconds"][phase - 1] * TICKS)),
                               self.switch(10, one), self.switch(11, two)],
                         [self.put("hole", "Set To", i), self.put("bomb", "Set To", 1)])
            for i, crowd in self.by_people():
                self.add(SYS, [now, crowd, self.sys("adds", "At least", round(b["adds_seconds"][phase - 1] * TICKS))],
                         [self.put("adds", "Set To", 1),
                          f'Create Unit("{SYS}", "{adds}", {b["adds"] * (i + 1)}, "hole_a")',
                          f'Order("{SYS}", "{adds}", "zone4", "lair", attack)'])
        for h, hole in enumerate("abc", 1):
            for i, crowd in self.by_people():
                self.add(SYS, [*fighting, crowd, self.sys("bomb", "Exactly", 2 * TICKS), self.sys("hole", "Exactly", h)],
                         [f'Create Unit("{SYS}", "{bomber}", {2 * (i + 1)}, "hole_{hole}")',
                          f'Order("{SYS}", "{bomber}", "zone4", "lair", attack)', self.put("hole", "Set To", 0)])

    def watch(self):
        self.add(SYS, ["Elapsed Time(At least, 10)", self.sys("alive", "Exactly", 0)], [self.put("lost", "Add", 1)])
        self.add(SYS, [self.sys("alive", "At least", 1)], [self.put("lost", "Set To", 0)])
        self.add(SYS, [], [self.put("alive", "Set To", 0)])


def split3(n: int) -> list[int]:
    return [(n + 2 - i) // 3 for i in range(3)]


def briefing(design: Design) -> str:
    who = 'Briefing("All players"){\n'
    body = f'\tShow Portrait("{design.kinds[-1]["unit"]}", 0);\n'
    for line in design.theme["briefing"]:
        line = quoted(design.say(line))
        ms = 2500 + 90 * len(line)
        body += f'\tText Message("{line}", {ms});\n\tWait({ms + 400});\n'
    goal = quoted(design.say(design.theme["objectives"]))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + body + "}"])


# --- 조립 ---

def set_weapons(cli, guns: dict[int, tuple[int, int]]) -> None:
    """무기 피해와 강화 한 단계의 몫을 적는다. CLI 에 이 명령이 없어 UNIx 를 직접 고친다.

    UNIx 는 유닛 228칸(기본값·체력·방패·방어력·시간·미네랄·가스·이름) 뒤에 무기 130칸의
    피해와 추가 피해가 u16 으로 잇는다. 다른 바이트는 건드리지 않는다.
    """
    at = 228 * (1 + 4 + 2 + 1 + 2 + 2 + 2 + 2)
    with tempfile.TemporaryDirectory() as tmp:
        chk = os.path.join(tmp, "map.chk")
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            data = bytearray(f.read())
        pos, found = 0, False
        while pos + 8 <= len(data):
            name, size = data[pos:pos + 4], struct.unpack_from("<i", data, pos + 4)[0]
            if name == b"UNIx":
                if size != at + 130 * 4:
                    raise CliError(f"UNIx 크기가 다릅니다: {size}")
                found = True
                for weapon, (damage, bonus) in guns.items():
                    struct.pack_into("<H", data, pos + 8 + at + weapon * 2, damage)
                    struct.pack_into("<H", data, pos + 8 + at + (130 + weapon) * 2, bonus)
            pos += 8 + size
        if not found:
            raise CliError("UNIx 섹션이 없습니다")
        with open(chk, "wb") as f:
            f.write(data)
        out = os.path.join(tmp, "map.scx")
        cli.run("roundtrip", chk, out)
        shutil.copyfile(out, cli.path)


DECOR = os.path.join(HERE, "data", "decor.json")


def ground_key() -> str:
    """땅 그림의 지문. 땅을 고치면 장식도 다시 계산해야 한다."""
    return hashlib.sha256(repr((layout.strokes(), layout.PLACES, layout.SHOPS)).encode()).hexdigest()[:16]


def lay_terrain(cli) -> None:
    decor = load(DECOR) if os.path.exists(DECOR) else {}
    if decor.get("ground") != ground_key():
        raise RecipeError("땅이 바뀌었습니다. python3 recipe.py --redecorate 로 장식을 다시 계산하세요 (몇 분)")
    cli.isom_batch(layout.strokes())
    rows = cli.tiles(0, 0, layout.W, layout.H)
    for x, y, *tiles in decor["runs"]:
        rows[y][x:x + len(tiles)] = tiles
    cli.paste_tiles(0, 0, rows)
    cli._tile_grid = None


def redecorate() -> int:
    """장식을 다시 계산해 data/decor.json 에 타일로 적는다. 두대드 하나에 1초쯤 걸려 따로 떼었다."""
    with tempfile.TemporaryDirectory() as tmp:
        cli = scmap.new_map(os.path.join(tmp, "a.scx"), layout.W, layout.H, layout.TILESET, terrain=layout.SEA, melee=False)
        cli.isom_batch(layout.strokes())
        before = cli.tiles(0, 0, layout.W, layout.H)
        count = decorate(cli)
        after = cli.tiles(0, 0, layout.W, layout.H)
    runs = []
    for y, (old, new) in enumerate(zip(before, after)):
        for x, (a, b) in enumerate(zip(old, new)):
            if a != b:
                if runs and runs[-1][1] == y and runs[-1][0] + len(runs[-1]) - 2 == x:
                    runs[-1].append(b)
                else:
                    runs.append([x, y, b])
    with open(DECOR, "w", encoding="utf-8") as f:
        f.write('{"_": "recipe.py --redecorate 가 만든다. runs 는 [x, y, 타일...]", "ground": "%s", "runs": [\n' % ground_key())
        f.write(",\n".join(json.dumps(run) for run in runs) + "\n]}\n")
    return count


def decorate(cli) -> int:
    """바위와 풀을 흩는다. 길을 막는 것은 발판·생성 자리에서 떨어진 곳에만 놓는다."""
    rng = random.Random(7)
    walk = scmap.doodad_walk_table(layout.TILESET)
    names = scmap.group_terrain_name(layout.TILESET)
    tiles = cli.tiles(0, 0, layout.W, layout.H)
    kinds: dict[str, list[dict]] = {}
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 12 and d["id"] in walk and "Cliff" not in d["kind"] and "Compound" not in d["kind"]:
            kinds.setdefault(d["kind"], []).append(d)
    near = [box for name, box in layout.PLACES.items() if not name.startswith("zone") and name != "village"]
    near += [(x, y, *layout.SHOP_SIZE) for x, y in layout.SHOPS]

    def clear(x, y, w, h, gap):
        return all(x + w + gap <= bx or bx + bw + gap <= x or y + h + gap <= by or by + bh + gap <= y
                   for bx, by, bw, bh in near)
    placed, used = 0, set()
    for _ in range(4000):
        if placed >= 110:
            break
        x, y = rng.randrange(2, layout.W - 8), rng.randrange(2, layout.H - 6)
        kind = names.get(tiles[y][x] >> 4)
        if kind not in kinds:
            continue
        d = rng.choice(kinds[kind])
        cells = {(i, j) for i in range(x, x + d["w"]) for j in range(y, y + d["h"])}
        if cells & used or any(names.get(tiles[j][i] >> 4) != kind for i, j in cells):
            continue
        if not clear(x, y, d["w"], d["h"], 0 if walk[d["id"]].get("walk") else 2):
            continue
        if kind == "Tar" and rng.random() < .75:
            continue                            # 바다에는 드문드문만
        cx, cy = scmap.doodad_anchor(x, y, d["w"], d["h"])
        if not cli.doodad_fits(d["id"], cx, cy):
            continue
        scmap.place_doodad(cli, d["id"], x, y, d["w"], d["h"])
        used |= {(i + a, j + b) for i, j in cells for a in (-1, 0, 1) for b in (-1, 0, 1)}
        placed += 1
    return placed


def check_ground(cli) -> None:
    """섬 안은 모두 이어지고 섬끼리는 끊겼는지 본다. 단상은 저마다 따로여도 된다."""
    grid = scmap.walk_grid(cli, layout.TILESET, 0, 0, layout.W, layout.H)
    island = {}
    for name, (x, y, w, h) in layout.PLACES.items():
        if name.startswith("zone") or name in ("village", "helper"):
            continue
        spots = [(i, j) for j in range(y * 4, (y + h) * 4) for i in range(x * 4, (x + w) * 4) if grid[j][i]]
        if len(spots) < w * h * 16 * .8:
            raise CliError(f"{name} 자리의 {1 - len(spots) / (w * h * 16):.0%} 가 걸을 수 없는 땅입니다")
        number = re.search(r"\d", name)
        if name.startswith("stage"):
            home = name
        elif name.startswith(("lair", "hole")):
            home = "zone4"
        elif number and not name.startswith("gate"):
            home = "zone" + number.group()
        else:
            home = "village"
        island.setdefault(home, []).append((name, min(spots, key=lambda p: abs(p[0] - x * 4 - w * 2) + abs(p[1] - y * 4 - h * 2))))
    label = scmap._components(grid, [p for group in island.values() for _, p in group])
    seen, at = {}, 0
    for home, group in island.items():
        parts = set(label[at:at + len(group)])
        at += len(group)
        clash = [seen[p] for p in parts if p in seen and not (home.startswith("stage") and seen[p].startswith("stage"))]
        if len(parts) != 1 or clash:
            raise CliError(f"{home} 섬이 {'와 이어졌습니다: ' + clash[0] if clash else '끊겼습니다'}")
        seen[parts.pop()] = home


def place_shops(cli, design: Design) -> dict[str, str]:
    """사람마다 강화소와 부속 건물을 선반처럼 채운다. 건물 -> 보일 이름."""
    names, t = {}, design.theme
    for lane in design.lanes:
        _, lab, annexes = next(v for v in LANES.values() if v[0] == lane)
        title = fill(t["names"]["lab"], {"lane": t["lanes"][lane]})
        names[lab] = f"{names[lab]}·{t['lanes'][lane]}" if lab in names else title
        for a in annexes:
            names.setdefault(a, t["names"]["annex"])
    order = sorted(names, key=lambda b: (-design.stats[design.ids[b]]["place_h"], b))
    width, height = layout.SHOP_SIZE
    spots, x, y, row = [], 0, 0, 0
    for b in order:
        s = design.stats[design.ids[b]]
        if x + s["place_w"] > width:
            x, y, row = 0, y + row, 0
        if y + s["place_h"] > height:
            raise RecipeError("강화소 건물이 작업장 한 칸에 다 들어가지 않습니다")
        spots.append((b, x + s["place_w"] / 2, y + s["place_h"] / 2))
        x, row = x + s["place_w"] + 1, max(row, s["place_h"])
    for p, (x0, y0) in enumerate(layout.SHOPS[:design.rules["players"]], 1):
        for b, cx, cy in spots:
            px, py = round((x0 + cx) * 32), round((y0 + cy) * 32)
            cli.edit("unit", "place", cli.path, b, str(px), str(py), "--owner", str(p))
            cli.edit("unit", "set", cli.path, str(len(cli.units()) - 1), "--invincible", "on")
    return names


def set_tables(cli, design: Design, buildings: dict[str, str]) -> None:
    """유닛 이름·능력치, 무기, 강화, 기술."""
    t, r = design.theme, design.rules

    def unit(uid, *args):
        cli.edit("unitdef", "set", cli.path, str(uid), *args)

    def stats(who, name, shield):
        row = design.stats[who["id"]]
        unit(who["id"], "--hp", str(who["hp"] - shield), "--shields", str(shield), "--armor", "0",
             "--build-time", str(row["build_time"]), "--minerals", str(row["minerals"]), "--gas", str(row["gas"]),
             "--name", raw(name))
    for k in design.kinds:
        stats(k, f"{design.title_of(k)} {k['name']}", round(k["hp"] * .35) if k["shielded"] else 0)
    for role, f in design.foes.items():
        stats(f, f"\\x07{t['names'][role]}" if role.startswith(("guard", "boss")) else t["names"][role], 0)
    unit(design.ids[HELPER], "--name", t["names"]["helper"])
    for b, name in buildings.items():
        unit(design.ids[b], "--name", name)
    for addon in ("Terran Physics Lab", "Terran Covert Ops"):       # 부속 건물로 돈을 날리지 않게
        unit(design.ids[addon], "--buildable", "none", "--uses-default", "none")
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)

    up = r["upgrade"]
    wanted = {k["upgrade"] for k in design.kinds}
    for n in range(61):
        try:
            if n in wanted:
                cli.edit("upgrade", "set", cli.path, str(n), "--default-costs", "off", "--minerals", str(up["price"]),
                         "--mineral-factor", str(up["step"]), "--gas", "0", "--gas-factor", "0",
                         "--time", str(up["seconds"]), "--time-factor", "0", "--start-level", "0",
                         "--max-level", str(up["levels"]))
            else:
                cli.edit("upgrade", "set", cli.path, str(n), "--start-level", "0", "--max-level", "0")
        except CliError:
            break                               # 번호가 끝났다
    storm = any(k["unit"] in STORM_CASTERS for k in design.kinds)
    for n in range(44):
        on = "all" if n == 19 and storm else "none"
        try:
            cli.edit("tech", "set", cli.path, str(n), "--available", on, "--researched", on, "--uses-default", "none")
        except CliError:
            break
    guns = {k["weapon"]: (k["damage"], k["bonus"]) for k in design.kinds}
    guns.update({f["weapon"]: (f["damage"], 0) for f in design.foes.values()})
    set_weapons(cli, guns)


def place_signs(cli, design: Design) -> None:
    """발판과, 그 발판이 무엇인지 보여 주는 무적 중립 유닛."""
    centre = lambda name: tuple(v * 32 for v in (layout.PLACES[name][0] + layout.PLACES[name][2] / 2,
                                                 layout.PLACES[name][1] + layout.PLACES[name][3] / 2))
    def put(unit, x, y, owner=12, still=True):
        cli.edit("unit", "place", cli.path, unit, str(round(x)), str(round(y)), "--owner", str(owner))
        if still:
            cli.edit("unit", "set", cli.path, str(len(cli.units()) - 1), "--invincible", "on")
    pads = {"draw": "Terran Beacon", "premium": "Protoss Beacon", "merge": "Zerg Beacon",
            **{f"gate{z}": "Terran Flag Beacon" for z in (1, 2, 3, 4)},
            **{f"back{z}": "Protoss Flag Beacon" for z in (1, 2, 3, 4)}}
    for name, unit in pads.items():
        put(unit, *centre(name), still=False)
    for z, role in enumerate(("mob1", "mob2", "mob3", "boss"), 1):
        x, y = centre(f"gate{z}")
        put(design.foes[role]["unit"], x + (-88 if z < 3 else 88), y)
    best = max(design.kinds, key=lambda k: k["stars"])
    x, y = centre("premium")
    put(best["unit"], x + 88, y - 8)


def build(out: str, design: Design) -> None:
    if not out.lower().endswith(".scx"):
        raise RecipeError("브루드워 맵이라 출력은 .scx 여야 합니다")
    t, n = design.theme, design.rules["players"]
    text = Script(design).build()
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, layout.W, layout.H, layout.TILESET, terrain=layout.SEA, melee=False)
        lay_terrain(cli)
        check_ground(cli)
        cli.set_map_name(raw(design.say(t["title"])), raw(design.say(t["description"])))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(f), "--name", raw(design.say(t["forces"][key])))
        for name, (x, y, w, h) in layout.locations().items():
            cli.edit("location", "add", tmp, *(str(v * 32) for v in (x, y, x + w, y + h)), "--name", name)
        x, y, _, _ = layout.PLACES["plaza"]
        for p in range(1, n + 1):
            cli.edit("unit", "place", tmp, "Start Location", str((x + 2 * p) * 32), str((y + 2) * 32), "--owner", str(p))
        lx, ly, _, _ = layout.PLACES["lair"]
        cli.edit("unit", "place", tmp, "Start Location", str((lx + 3) * 32), str((ly + 2) * 32), "--owner", "8")
        buildings = place_shops(cli, design)
        place_signs(cli, design)
        for box in (layout.STAGE, layout.PLACES["village"]):
            scmap.reveal_rect(cli, n, *box)
        set_tables(cli, design, buildings)
        cli.apply_triggers(text)
        cli.apply_briefing(briefing(design))
        shutil.move(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def add_design_options(ap) -> None:
    ap.add_argument("--theme", metavar="JSON", help="글과 캐릭터 명단. 적은 항목만 덮는다")
    ap.add_argument("--rules", metavar="JSON", help="수치. 적은 항목만 덮는다")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="캐릭터나 적의 유닛 (여러 번)")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~4)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--list-roles", action="store_true", help="역할, 유닛, 수치를 보인다")
    ap.add_argument("--redecorate", action="store_true", help="layout.py 를 고친 뒤 장식을 다시 계산한다 (몇 분)")
    add_design_options(ap)
    args = ap.parse_args(argv)
    if not (args.out or args.list_roles or args.redecorate):
        ap.error("만들 맵이나 --list-roles 가 필요합니다")
    try:
        if args.redecorate:
            print(f"장식 {redecorate()}개를 {DECOR} 에 적었습니다")
        design = Design.from_args(args)
        if args.list_roles:
            for k in design.kinds:
                print(f"{'★' * k['stars']:4} {k['name']} = {k['unit']} ({design.theme['lanes'][k['lane']]}, "
                      f"체력 {k['hp']}, 피해 {k['damage']}+{k['bonus']}, 초당 {k['dps']})")
            for role, f in design.foes.items():
                ore = f["score"] // 50 * design.rules["income"]["ore_per_50_kills_score"]
                print(f"{role:7} {design.theme['names'][role]} = {f['unit']} (체력 {f['hp']}, 피해 {f['damage']}, 잡으면 {ore})")
        if args.out:
            build(args.out, design)
            print(f"만들었습니다: {args.out}")
            for line in design.notices:
                print("알림: " + line)
    except (RecipeError, CliError) as e:
        print(f"만들지 못했습니다: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
