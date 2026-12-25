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
STAGE_KEYS = ("id", "site", "mob", "keep", "every", "chief", "count", "hp_percent", "reward", "minutes", "lives",
              "bomb_seconds", "adds_seconds", "adds", "adds_count")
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
SHARED = ("people", "alive", "lost", "tell", "stage", "enter", "wake", "phase", "pay", "heal", "bomb", "adds",
          "hole", "absent", "clock1", "clock2", "clock3", "clock4", "clock5", "clock6")
GAME_SECOND = .672                              # Countdown Timer 와 Elapsed Time 의 1 이 흐르는 실제 초 (Fastest)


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


OPEN = ("enemies.", "names.", "zones.")          # 새 이름을 더할 수 있는 곳


def overlay(base: dict, top: dict, where="") -> dict:
    """적은 항목만 덮는다. 목록은 통째로 바꾸고, "stages+" 처럼 + 를 붙이면 목록에 더한다.

    더하는 줄에 "before": "이름" 이 있으면 id 나 name 이 그 이름인 줄 앞에 끼운다. 모르는 항목은 오타로 본다.
    """
    out = copy.deepcopy(base)
    for key, value in top.items():
        if key.startswith("_"):
            continue
        if key.endswith("+") and isinstance(base.get(key[:-1]), list):
            for row in value:
                spot = len(out[key[:-1]])
                if isinstance(row, dict) and "before" in row:
                    row = dict(row)
                    ids = [r.get("id", r.get("name")) for r in out[key[:-1]]]
                    if row["before"] not in ids:
                        raise RecipeError(f"{where}{key}: before 의 {row['before']} 이 없습니다. 있는 것: {', '.join(ids)}")
                    spot = ids.index(row.pop("before"))
                out[key[:-1]].insert(spot, row)
            continue
        if key not in base:
            if where not in OPEN:
                raise RecipeError(f"모르는 항목입니다: {where}{key}")
            out[key] = value
        elif isinstance(base[key], dict) and isinstance(value, dict):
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

    def __init__(self, theme=None, rules=None, units=None, stats=None, extras=(), triggers=()):
        self.theme = overlay(load(os.path.join(HERE, "data", "theme.json")), theme or {})
        self.rules = overlay(load(os.path.join(HERE, "data", "rules.json")), rules or {})
        self.places, self.units, self.triggers = {}, [], list(triggers)
        for extra in extras:                    # 더 얹는 파일: 글, 수치, 로케이션, 유닛
            for key in extra:
                if key not in ("theme", "rules", "locations", "units") and not key.startswith("_"):
                    raise RecipeError(f"더 얹는 파일에 모르는 항목입니다: {key}")
            self.theme = overlay(self.theme, extra.get("theme", {}))
            self.rules = overlay(self.rules, extra.get("rules", {}))
            self.places.update(extra.get("locations", {}))
            self.units += extra.get("units", [])
        self.stats = stats or unit_stats()
        self.ids = {row["name"]: uid for uid, row in self.stats.items()}
        self.notices: list[str] = []
        self.stages = self.make_stages()
        self.sites = sorted({st["site"] for st in self.stages})
        self.swap(units or {})
        self.check_rules()
        self.kinds = [self.character(i, c) for i, c in enumerate(self.theme["characters"])]
        self.foes = {role: self.enemy(role, spec) for role, spec in self.rules["enemies"].items()}
        self.check_cast()
        self.pools = self.make_pools()
        self.check_extras()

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
        texts = []
        for path in args.extra_triggers:
            with open(path, encoding="utf-8") as f:
                texts.append(f.read())
        return cls(theme, rules, units, extras=[load(p) for p in args.extra], triggers=texts)

    def make_stages(self) -> list[dict]:
        """단계 목록의 빈칸을 채운다. 앞 단계를 깨야 다음 단계의 비콘이 열린다."""
        out, taken = [], {st["site"] for st in self.rules["stages"] if "site" in st}
        for st in copy.deepcopy(self.rules["stages"]):
            for key in st:
                if key not in STAGE_KEYS:
                    raise RecipeError(f"단계 {st.get('id')}: 모르는 항목입니다: {key}")
            for key in ("id", "chief", "count"):
                if key not in st:
                    raise RecipeError(f"단계 {st.get('id')}: {key} 가 있어야 합니다")
            if "site" not in st:
                free = [i for i in layout.SITES if i not in taken]
                if not free:
                    raise RecipeError(f"단계 {st['id']}: 남은 섬이 없습니다. 섬은 {len(layout.SITES)}개입니다")
                st["site"] = free[0]
                taken.add(free[0])
            st = {"mob": None, "reward": 0, "minutes": 0, "lives": 1, "hp_percent": [100] * 4, "bomb_seconds": [],
                  "adds_seconds": [], "adds": None, "adds_count": 0} | st
            st["boss"] = bool(st["bomb_seconds"] or st["adds_seconds"] or st["lives"] > 1)
            out.append(st)
        return out

    def check_stages(self) -> None:
        stages, foes = self.stages, self.rules["enemies"]
        if not stages:
            raise RecipeError("단계가 하나는 있어야 합니다")
        for key, what in (("id", "id"), ("site", "섬"), ("chief", "대장")):
            seen = [st[key] for st in stages]
            if len(set(seen)) != len(seen):
                raise RecipeError(f"단계끼리 같은 {what}을 쓸 수 없습니다: {seen}")
        chiefs, used = {st["chief"] for st in stages}, {"bomber"}
        for st in stages:
            name = f"단계 {st['id']}"
            if st["site"] not in layout.SITES:
                raise RecipeError(f"{name}: site 는 1~{len(layout.SITES)} 입니다")
            for key in ("mob", "chief", "adds"):
                if st[key] and st[key] not in foes:
                    raise RecipeError(f"{name}: enemies 에 {st[key]} 이 없습니다")
                used.add(st[key])
            if st["mob"] in chiefs or st["adds"] in chiefs:
                raise RecipeError(f"{name}: 대장은 졸개를 겸할 수 없습니다. 대장이 죽은 것을 세어 단계를 넘깁니다")
            if st["mob"] and not ("every" in st and len(st.get("keep", ())) == 4):
                raise RecipeError(f"{name}: mob 이 있으면 keep 네 개(1~4인)와 every 가 있어야 합니다")
            for key in ("count", "hp_percent"):
                if len(st[key]) != 4:
                    raise RecipeError(f"{name}: {key} 는 1~4인 몫 네 개입니다")
            for key in ("bomb_seconds", "adds_seconds"):
                if st[key] and len(st[key]) != st["lives"]:
                    raise RecipeError(f"{name}: {key} 는 lives 와 개수가 같아야 합니다")
            if st["adds_seconds"] and not (st["adds"] and st["adds_count"]):
                raise RecipeError(f"{name}: 졸개를 부르려면 adds 와 adds_count 를 적습니다")
            if foes[st["chief"]]["hp"] > HP_LIMIT:
                raise RecipeError(f"{name}: 대장 체력은 {HP_LIMIT} 까지입니다. 더 질기게 하려면 lives 를 늘리세요")
            if st["id"] not in self.theme["zones"]:
                raise RecipeError(f"{name}: 테마의 zones 에 구역 이름이 없습니다")
        spare = set(foes) - used
        if spare:
            raise RecipeError(f"아무 단계도 쓰지 않는 적입니다: {', '.join(sorted(spare))}")
        for role in foes:
            if role not in self.theme["names"]:
                raise RecipeError(f"테마의 names 에 {role} 의 이름이 없습니다")

    def check_extras(self) -> None:
        taken, size = layout.locations(self.sites), (layout.W, layout.height(self.sites))
        for name, box in self.places.items():
            if name in taken:
                raise RecipeError(f"레시피가 쓰는 로케이션 이름입니다: {name}")
            x, y, w, h = box
            if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > size[0] or y + h > size[1]:
                raise RecipeError(f"로케이션 {name} 이 맵({size[0]}x{size[1]} 타일)을 벗어납니다")
        for u in self.units:
            if u.get("unit") not in self.ids or not (0 <= u["x"] < size[0] and 0 <= u["y"] < size[1]):
                raise RecipeError(f"더 얹는 유닛의 이름이나 자리가 틀렸습니다: {u}")

    # 유닛 바꾸기. 역할은 캐릭터 이름이거나 적 이름(mob1, boss, 또는 테마의 이름)이다.
    def swap(self, units: dict) -> None:
        cast = {c["name"]: c for c in self.theme["characters"]}
        foes = dict(self.rules["enemies"])
        foes.update({self.theme["names"].get(r, r): spec for r, spec in self.rules["enemies"].items()})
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
        self.check_stages()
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
        if row["staredit_group"] & 0x10 or not row["staredit_group"] & 0x8 or unit in scmap.CRASHING_UNITS or unit == "Spider Mine":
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
    def lanes(self) -> list[str]:
        return sorted({k["lane"] for k in self.kinds})

    def make_pools(self) -> dict[str, list[tuple[dict, int, int]]]:
        """주머니마다 (캐릭터, 처음 눈, 끝 눈). 한 별의 몫을 그 별의 캐릭터가 고르게 나눈다."""
        rows = {k: v for k, v in self.rules["odds"].items() if not k.startswith("_")}
        only = lambda g: [ROLL if i == g else 0 for i in range(4)]
        lanes_at = lambda g: {k["lane"] for k in self.kinds if k["grade"] == g}
        rows.update({f"merge{g}": only(g) for g in (1, 2, 3)}, **{f"fall{g}": only(g) for g in (0, 1, 2)})
        # 같은 계열 둘을 합치면 그 계열에서 나온다. 윗 별에 그 계열이 없으면 아무거나 나온다.
        rows.update({f"merge{g}_{lane}": only(g) for g in (1, 2, 3) for lane in sorted(lanes_at(g)) if len(lanes_at(g)) > 1})
        out = {}
        for pool, weights in rows.items():
            at, out[pool] = 0, []
            lane = pool.partition("_")[2]
            for grade, weight in enumerate(weights):
                who = [k for k in self.kinds if k["grade"] == grade and lane in ("", k["lane"])]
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
             "slots": self.rules["slots"], "players": self.rules["players"] if self.rules["players"] == 1
             else f"1~{self.rules['players']}", "lives": self.stages[-1]["lives"], "boss": names[self.stages[-1]["chief"]],
             "minutes": f"{self.rules['clock']['minutes']:g}", "hurry": self.rules["clock"]["hurry_seconds"]}
        return v | {k: names[k] for k in ("bomber", "helper")}

    def say(self, text: str, **more) -> str:
        return fill(text, self.values() | more)

    def text(self, key: str, **more) -> str:
        return self.say(self.theme["texts"][key], **more)

    def title_of(self, k: dict) -> str:
        return f"{STAR_COLOR[k['grade']]}{'★' * k['stars']}"

    def zone_name(self, st: dict) -> str:
        return self.theme["zones"][st["id"]]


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
        self.stages = design.stages
        # 구역 소식의 번호. 시스템이 tell 에 적으면 다음 바퀴에 사람 모두가 그 소식을 본다.
        self.news_id: dict[tuple, int] = {}
        for s, st in enumerate(self.stages, 1):
            for key in [("clear", s), ("wake", s), *(("again", s, i) for i in range(1, st["lives"]))]:
                self.news_id[key] = len(self.news_id) + 1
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
                     self.chiefs, self.patterns, self.watch, self.extras):
            part()
        self.out += scmap.hyper_triggers(SYS)
        return scmap.TRIGGER_SEP.join(self.out)

    # 스위치 1~7 뽑기 눈, 8~9 몬스터 자리, 10~11 구덩이. 12 부터는 비어 있다.
    SWITCHES = 11

    def tell(self, *key):
        return self.put("tell", "Set To", self.news_id[key])

    def on_news(self, *key):
        return self.sys("tell", "Exactly", self.news_id[key])

    def extras(self):
        """사용자가 더 얹은 트리거. ${stage} 는 변수 칸의 유닛, ${boss} 나 ${소총수} 는 그 역할의 유닛으로 바뀐다."""
        table = {**self.slot, **{k["name"]: k["unit"] for k in self.d.kinds},
                 **{role: f["unit"] for role, f in self.d.foes.items()}, "helper": HELPER}
        def swap(m):
            if m.group(1) not in table:
                raise RecipeError(f"더 얹는 트리거에 모르는 이름입니다: {m.group()}. 쓸 수 있는 것: {', '.join(table)}")
            return table[m.group(1)]
        for text in self.d.triggers:
            text = re.sub(r"(?m)^\s*//(?!-).*\n?", "", text)      # 설명 줄
            self.out += [part.strip() for part in re.split(r"(?m)^//-+//\s*$", re.sub(r"\$\{([^}]+)\}", swap, text))
                         if part.strip()]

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
                                self.let("req", "Set To", self.pool_id[self.merged(g + 1, a, b)]),
                                self.let("busy", "Set To", SHOW)])
        self.add(self.people, ['Bring("Current Player", "Men", "merge", At least, 1)',
                               self.mine("hint", "Exactly", 0), *free],
                 [self.show("merge_hint"), self.let("hint", "Set To", 6 * TICKS)])

    def merged(self, grade, a, b):
        same = f"merge{grade}_{a['lane']}"
        return same if a["lane"] == b["lane"] and same in self.d.pools else f"merge{grade}"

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
                                   lane=self.d.theme["lanes"][k["lane"]], note=self.d.say(k["note"])),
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
        for s, st in enumerate(self.stages, 1):
            i = st["site"]
            stand = f'Bring("Current Player", "Men", "gate{i}", At least, 1)'
            # 옮기고 나면 비콘 위에 아무도 없으므로 깨우는 줄이 먼저다
            self.add(self.people, [stand, self.sys("stage", "Exactly", s)], [self.put("wake", "Set To", 1)])
            self.add(self.people, [stand, self.sys("stage", "At least", s)], self.move_cast(f"area{i}", f"arrive{i}"))
            if s > 1:
                self.add(self.people, [stand, self.sys("stage", "At most", s - 1), self.mine("hint", "Exactly", 0)],
                         [self.show("closed", guard=names[self.stages[s - 2]["chief"]]), self.let("hint", "Set To", 6 * TICKS)])
            self.add(self.people, [f'Bring("Current Player", "Men", "back{i}", At least, 1)'],
                     self.move_cast(f"exit{i}", "plaza"))

    def messages(self):
        t = self.d.theme
        for s, st in enumerate(self.stages, 1):
            chief, lair = t["names"][st["chief"]], f'Minimap Ping("lair{st["site"]}")'
            if s < len(self.stages):
                after = self.stages[s]
                self.add(self.people, [self.on_news("clear", s)],
                         [f'Set Resources("Current Player", Add, {st["reward"]}, ore)',
                          f'Minimap Ping("gate{after["site"]}")',
                          self.show("open", guard=chief, reward=st["reward"], more=f"{st['minutes']:g}",
                                    zone=self.d.zone_name(after))])
            self.add(self.people, [self.on_news("wake", s)],
                     [self.show("boss_wake" if st["boss"] else "guard_wake", guard=chief), lair])
            for i in range(1, st["lives"]):
                self.add(self.people, [self.on_news("again", s, i)],
                         [self.show("boss_again", guard=chief, left=st["lives"] - i), lair])
            if st["bomb_seconds"]:
                for h, hole in enumerate("abc", 1):
                    self.add(self.people, [self.sys("stage", "Exactly", s), self.sys("bomb", "Exactly", 1),
                                           self.sys("hole", "Exactly", h)],
                             [self.show("bomb_warn", hole=t["holes"][h - 1]), f'Minimap Ping("{hole}{st["site"]}")'])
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
        self.add(self.people, [self.sys("stage", "Exactly", len(self.stages) + 1)], [self.show("win"), "Victory()"], once=True)
        playing = [self.sys("stage", "At least", 1), self.sys("stage", "At most", len(self.stages))]
        self.add(self.people, [*playing, f'Countdown Timer(At most, {game_seconds(self.r["clock"]["hurry_seconds"])})'],
                 [self.show("hurry")], once=True)
        self.add(self.people, [*playing, "Countdown Timer(At most, 0)"], [self.show("time_up"), "Defeat()"], once=True)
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
        """사냥터마다 모자란 만큼 몬스터를 채운다. 깬 사냥터도 계속 채운다."""
        begin = "Elapsed Time(At least, 3)"
        self.add(SYS, [begin], [self.put("stage", "Set To", 1), self.put("enter", "Set To", 1),
                                f'Set Countdown Timer(Set To, {game_seconds(self.r["clock"]["minutes"] * 60)})'], once=True)
        dice = {"a": ("set", "set"), "b": ("set", "not set"), "c": ("not set", "set")}
        for s, st in enumerate(self.stages, 1):
            if not st["mob"]:
                continue
            mob, clock, i = self.d.foes[st["mob"]]["unit"], f"clock{s}", st["site"]
            full = round(st["every"] * TICKS)
            for n, crowd in self.by_people():
                self.add(SYS, [crowd, self.sys("enter", "Exactly", s)],
                         [f'Create Unit("{SYS}", "{mob}", {m}, "{spot}{i}")'
                          for spot, m in zip("abc", split3(st["keep"][n])) if m])
                self.add(SYS, [crowd, self.sys("stage", "At least", s)], [self.put(clock, "Add", n + 1)])
                for spot, (one, two) in dice.items():
                    self.add(SYS, [crowd, self.sys(clock, "At least", full), self.switch(8, one), self.switch(9, two),
                                   f'Bring("{SYS}", "{mob}", "zone{i}", At most, {st["keep"][n] - 1})'],
                             [f'Create Unit("{SYS}", "{mob}", 1, "{spot}{i}")', self.put(clock, "Subtract", full)])
            self.add(SYS, [self.sys(clock, "At least", full)], [self.put(clock, "Set To", full)])
        self.add(SYS, [self.sys("enter", "At least", 1)], [self.put("enter", "Set To", 0)])

    def chiefs(self):
        """대장과 보스. 그 단계의 비콘을 처음 밟으면 나타나고, 다 잡으면 다음 단계가 열린다.

        지금 단계(stage)의 대장만 살아 있으므로 phase, bomb 같은 변수를 단계끼리 나눠 쓴다.
        뒤 단계부터 적어야 한 바퀴에 두 단계를 건너뛰지 않는다.
        """
        restart = [self.put("bomb", "Set To", 2), self.put("adds", "Set To", 1), self.put("absent", "Set To", 0),
                   self.put("hole", "Set To", 0)]
        for s in range(len(self.stages), 0, -1):
            st, now = self.stages[s - 1], self.sys("stage", "Exactly", s)
            unit = self.d.foes[st["chief"]]["unit"]
            gone = f'Command("{SYS}", "{unit}", Exactly, 0)'
            dead = [f'Deaths("{SYS}", "{unit}", At least, 1)', gone]
            forget = f'Set Deaths("{SYS}", "{unit}", Set To, 0)'
            acts = [forget, self.put("phase", "Set To", 0), self.put("wake", "Set To", 0),
                    self.put("stage", "Set To", s + 1), self.tell("clear", s)]
            if s < len(self.stages):
                acts += [self.put("enter", "Set To", s + 1),
                         f'Set Countdown Timer(Add, {game_seconds(st["minutes"] * 60)})']
            self.add(SYS, [now, self.sys("phase", "Exactly", st["lives"]), *dead], acts)
            for i in range(st["lives"] - 1, 0, -1):
                self.add(SYS, [now, self.sys("phase", "Exactly", i), *dead],
                         [forget, self.put("phase", "Set To", i + 1), self.tell("again", s, i), *restart])
            self.add(SYS, [now, self.sys("phase", "Exactly", 0), self.sys("wake", "At least", 1)],
                     [forget, self.put("phase", "Set To", 1), self.tell("wake", s), *restart])
            # 없으면 1초 뒤에 만든다. 자리가 막혀 못 만들었을 때도 이 줄이 다시 만들어 판이 멈추지 않는다.
            up = self.sys("phase", "At least", 1)
            self.add(SYS, [now, up, gone], [self.put("absent", "Add", 1)])
            for n, crowd in self.by_people():
                hp = st["hp_percent"][n]
                self.add(SYS, [now, up, crowd, self.sys("absent", "At least", TICKS)],
                         [f'Create Unit("{SYS}", "{unit}", {st["count"][n]}, "lair{st["site"]}")']
                         + ([f'Modify Unit Hit Points("{SYS}", "{unit}", {hp}, 0, "lair{st["site"]}")'] if hp != 100 else [])
                         + [self.put("absent", "Set To", 0)])

    def patterns(self):
        """보스의 버릇: 구덩이를 먼저 알리고 2초 뒤에 자폭병, 그리고 졸개."""
        up = self.sys("phase", "At least", 1)
        self.add(SYS, [up], [self.put("bomb", "Add", 1), self.put("adds", "Add", 1)])
        for s, st in enumerate(self.stages, 1):
            i, now = st["site"], self.sys("stage", "Exactly", s)
            order = lambda unit: f'Order("{SYS}", "{unit}", "zone{i}", "lair{i}", attack)'
            for phase, seconds in enumerate(st["bomb_seconds"], 1):
                for h, (one, two) in enumerate((("set", "set"), ("set", "not set"), ("not set", "set")), 1):
                    self.add(SYS, [now, self.sys("phase", "Exactly", phase), self.switch(10, one), self.switch(11, two),
                                   self.sys("bomb", "At least", round(seconds * TICKS))],
                             [self.put("hole", "Set To", h), self.put("bomb", "Set To", 1)])
            for phase, seconds in enumerate(st["adds_seconds"], 1):
                unit = self.d.foes[st["adds"]]["unit"]
                for n, crowd in self.by_people():
                    self.add(SYS, [now, self.sys("phase", "Exactly", phase), crowd,
                                   self.sys("adds", "At least", round(seconds * TICKS))],
                             [self.put("adds", "Set To", 1),
                              f'Create Unit("{SYS}", "{unit}", {st["adds_count"] * (n + 1)}, "a{i}")', order(unit)])
            if st["bomb_seconds"]:
                unit = self.d.foes["bomber"]["unit"]
                for h, hole in enumerate("abc", 1):
                    for n, crowd in self.by_people():
                        self.add(SYS, [now, up, crowd, self.sys("bomb", "Exactly", 2 * TICKS), self.sys("hole", "Exactly", h)],
                                 [f'Create Unit("{SYS}", "{unit}", {2 * (n + 1)}, "{hole}{i}")', order(unit),
                                  self.put("hole", "Set To", 0)])

    def watch(self):
        self.add(SYS, ["Elapsed Time(At least, 10)", self.sys("alive", "Exactly", 0)], [self.put("lost", "Add", 1)])
        self.add(SYS, [self.sys("alive", "At least", 1)], [self.put("lost", "Set To", 0)])
        self.add(SYS, [], [self.put("alive", "Set To", 0)])


def game_seconds(seconds: float) -> int:
    """실제 초를 Countdown Timer 에 적을 값으로."""
    return round(seconds / GAME_SECOND)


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
    every = sorted(layout.SITES)
    return hashlib.sha256(repr((layout.strokes(every), layout.places(every), layout.SHOPS)).encode()).hexdigest()[:16]


def lay_terrain(cli, sites) -> None:
    decor = load(DECOR) if os.path.exists(DECOR) else {}
    if decor.get("ground") != ground_key():
        raise RecipeError("땅이 바뀌었습니다. python3 recipe.py --redecorate 로 장식을 다시 계산하세요 (10분 넘게)")
    cli.isom_batch(layout.strokes(sites))
    high = layout.height(sites)
    rows = cli.tiles(0, 0, layout.W, high)
    empty = [layout.SITES[i]["zone"] for i in layout.SITES if i not in sites]
    for x, y, w, h, *tiles in decor["pieces"]:
        # 안 쓰는 섬의 장식은 뺀다. 그 자리는 바다다.
        if y + h > high or any(x < bx + bw and bx < x + w and y < by + bh and by < y + h for bx, by, bw, bh in empty):
            continue
        for n, tile in enumerate(tiles):
            if tile >= 0:
                rows[y + n // w][x + n % w] = tile
    cli.paste_tiles(0, 0, rows)
    cli._tile_grid = None


def redecorate() -> int:
    """장식을 다시 계산해 data/decor.json 에 타일로 적는다. 두대드 하나에 1초쯤 걸려 따로 떼었다."""
    every = sorted(layout.SITES)
    high = layout.height(every)
    with tempfile.TemporaryDirectory() as tmp:
        cli = scmap.new_map(os.path.join(tmp, "a.scx"), layout.W, high, layout.TILESET, terrain=layout.SEA, melee=False)
        cli.isom_batch(layout.strokes(every))
        before = cli.tiles(0, 0, layout.W, high)
        boxes = decorate(cli, every)
        after = cli.tiles(0, 0, layout.W, high)
    pieces = [[x, y, w, h, *(after[j][i] if after[j][i] != before[j][i] else -1
                             for j in range(y, y + h) for i in range(x, x + w))] for x, y, w, h in boxes]
    with open(DECOR, "w", encoding="utf-8") as f:
        f.write('{"_": "recipe.py --redecorate 가 만든다. pieces 는 [x, y, 너비, 높이, 타일... (-1 은 그대로)]", "ground": "%s", "pieces": [\n'
                % ground_key())
        f.write(",\n".join(json.dumps(p) for p in pieces) + "\n]}\n")
    return len(pieces)


def decorate(cli, sites) -> list[tuple[int, int, int, int]]:
    """바위와 풀을 흩는다. 길을 막는 것은 발판·생성 자리에서 떨어진 곳에만 놓는다."""
    rng = random.Random(7)
    walk = scmap.doodad_walk_table(layout.TILESET)
    names = scmap.group_terrain_name(layout.TILESET)
    tiles = cli.tiles(0, 0, layout.W, layout.height(sites))
    kinds: dict[str, list[dict]] = {}
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 12 and d["id"] in walk and "Cliff" not in d["kind"] and "Compound" not in d["kind"]:
            kinds.setdefault(d["kind"], []).append(d)
    near = [box for name, box in layout.places(sites).items() if not name.startswith("zone") and name != "village"]
    near += [(x, y, *layout.SHOP_SIZE) for x, y in layout.SHOPS]

    def clear(x, y, w, h, gap):
        return all(x + w + gap <= bx or bx + bw + gap <= x or y + h + gap <= by or by + bh + gap <= y
                   for bx, by, bw, bh in near)
    boxes, used = [], set()
    for _ in range(6000):
        if len(boxes) >= 150:
            break
        x, y = rng.randrange(2, layout.W - 8), rng.randrange(2, layout.height(sites) - 6)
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
        boxes.append((x, y, d["w"], d["h"]))
    return boxes


def check_ground(cli, sites) -> None:
    """섬 안은 모두 이어지고 섬끼리는 끊겼는지 본다. 단상은 저마다 따로여도 된다."""
    grid = scmap.walk_grid(cli, layout.TILESET, 0, 0, layout.W, layout.height(sites))
    island = {}
    for name, (x, y, w, h) in layout.places(sites).items():
        if name.startswith("zone") or name in ("village", "helper"):
            continue
        spots = [(i, j) for j in range(y * 4, (y + h) * 4) for i in range(x * 4, (x + w) * 4) if grid[j][i]]
        if len(spots) < w * h * 16 * .8:
            raise CliError(f"{name} 자리의 {1 - len(spots) / (w * h * 16):.0%} 가 걸을 수 없는 땅입니다")
        number = re.search(r"\d", name)
        if name.startswith("stage"):
            home = name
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
        chief = any(st["chief"] == role for st in design.stages)
        stats(f, f"\\x07{t['names'][role]}" if chief else t["names"][role], 0)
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
    boxes = layout.places(design.sites)
    centre = lambda name: tuple(v * 32 for v in (boxes[name][0] + boxes[name][2] / 2, boxes[name][1] + boxes[name][3] / 2))

    def put(unit, x, y, owner=12, still=True):
        cli.edit("unit", "place", cli.path, unit, str(round(x)), str(round(y)), "--owner", str(owner))
        if still:
            cli.edit("unit", "set", cli.path, str(len(cli.units()) - 1), "--invincible", "on")
    pads = {"draw": "Terran Beacon", "premium": "Protoss Beacon", "merge": "Zerg Beacon",
            **{f"gate{z}": "Terran Flag Beacon" for z in design.sites},
            **{f"back{z}": "Protoss Flag Beacon" for z in design.sites}}
    for name, unit in pads.items():
        put(unit, *centre(name), still=False)
    for st in design.stages:
        x, y = centre(f"gate{st['site']}")
        put(design.foes[st["mob"] or st["chief"]]["unit"], x + 88 * layout.SITES[st["site"]]["sign"], y)
    best = max(design.kinds, key=lambda k: k["stars"])
    x, y = centre("premium")
    put(best["unit"], x + 88, y - 8)
    for u in design.units:
        put(u["unit"], u["x"] * 32, u["y"] * 32, u.get("owner", 12), u.get("invincible", True))


def build(out: str, design: Design) -> None:
    if not out.lower().endswith(".scx"):
        raise RecipeError("브루드워 맵이라 출력은 .scx 여야 합니다")
    t, n = design.theme, design.rules["players"]
    text = Script(design).build()
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, layout.W, layout.height(design.sites), layout.TILESET, terrain=layout.SEA,
                            melee=False)
        lay_terrain(cli, design.sites)
        check_ground(cli, design.sites)
        cli.set_map_name(raw(design.say(t["title"])), raw(design.say(t["description"])))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(f), "--name", raw(design.say(t["forces"][key])))
        for name, (x, y, w, h) in {**layout.locations(design.sites), **design.places}.items():
            cli.edit("location", "add", tmp, *(str(v * 32) for v in (x, y, x + w, y + h)), "--name", name)
        x, y, _, _ = layout.HOME_PLACES["plaza"]
        for p in range(1, n + 1):
            cli.edit("unit", "place", tmp, "Start Location", str((x + 2 * p) * 32), str((y + 2) * 32), "--owner", str(p))
        lx, ly, _, _ = layout.SITES[design.stages[-1]["site"]]["lair"]
        cli.edit("unit", "place", tmp, "Start Location", str((lx + 3) * 32), str((ly + 2) * 32), "--owner", "8")
        buildings = place_shops(cli, design)
        place_signs(cli, design)
        for box in (layout.STAGE, layout.HOME_PLACES["village"]):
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
    ap.add_argument("--extra", action="append", default=[], metavar="JSON", help="더 얹을 글·수치·로케이션·유닛 (여러 번)")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="TXT", help="맨 뒤에 붙일 트리거 (여러 번)")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~4)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--list-roles", action="store_true", help="역할, 유닛, 수치를 보인다")
    ap.add_argument("--list-slots", action="store_true", help="쓰는 변수·스위치·로케이션과 비어 있는 것을 보인다")
    ap.add_argument("--redecorate", action="store_true", help="layout.py 를 고친 뒤 장식을 다시 계산한다 (10분 넘게)")
    add_design_options(ap)
    args = ap.parse_args(argv)
    if not (args.out or args.list_roles or args.list_slots or args.redecorate):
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
        if args.list_slots:
            script = Script(design)
            print("사람마다 쓰는 변수 (Deaths, Current Player):")
            print("\n".join(f"  ${{{v}}} = {script.slot[v]}" for v in OWN))
            print(f"시스템 변수 (Deaths, {SYS}):")
            print("\n".join(f"  ${{{v}}} = {script.slot[v]}" for v in SHARED))
            print(f"빈 변수: 사람 칸 {', '.join(SPARE[len(OWN):])} / {SYS} 칸 {', '.join(SPARE[len(SHARED):])}")
            print(f"스위치: 1~{Script.SWITCHES} 사용, {Script.SWITCHES + 1}~256 비어 있음")
            for name, box in {**layout.locations(design.sites), **design.places}.items():
                print(f"로케이션 {name}: x {box[0]}, y {box[1]}, 너비 {box[2]}, 높이 {box[3]}")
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
