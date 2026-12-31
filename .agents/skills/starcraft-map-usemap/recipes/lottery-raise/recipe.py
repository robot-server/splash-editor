#!/usr/bin/env python3
"""뽑은 캐릭터를 키우며 적진을 밀고 나가는 협동 맵을 설계 파일로 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py                                   # 무엇을 정해야 하는지 알려 준다
    python3 recipe.py --design my.json --check          # 맵을 만들지 않고 검사만
    python3 recipe.py --design my.json out.scx

이 파일에는 규칙, 트리거 기술, 검사만 있다. 구도, 명단, 적, 수치, 글은 모두 설계에서 온다.
설계하는 순서는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import collections
import copy
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import balance  # noqa: E402
import ground  # noqa: E402
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

SYS, GUARD = "Player 8", "Player 7"             # 적과 시계를 맡는 컴퓨터, 기지를 지키는 우리 편 컴퓨터
TICKS = 12                                      # 하이퍼 트리거에서 1초에 도는 바퀴 수로 잡은 값
GAME_SECOND = .672                              # Elapsed Time 의 1 이 흐르는 실제 초 (Fastest)
ROLL = 128
HP_LIMIT = 2 ** 31 // 256 - 1                   # 체력은 256배로 저장된다. 부호 있는 32비트에 들어가는 값 (8388607)
PADS = {"draw": "Terran Beacon", "merge": "Zerg Beacon", "bank": "Protoss Beacon", "buy": "Terran Flag Beacon",
        "jump": "Protoss Flag Beacon", "home": "Zerg Flag Beacon"}
GIFT_FLAG = "Flag"                               # 돈 보내기 자리의 표지. 주인의 색으로 누구 자리인지 알린다
HEALER = "Terran Medic"                         # 회복 자리의 표지
BASE_PLACES = ("camp", "arrive", "heal", "bank", "aside", "merge", "buy", "jump", "front", "tickets", "draw")
# 무기 업그레이드 -> (계열, 건물, 둘째 단계부터 필요한 것까지)
LANES = {
    7: ("infantry", "Terran Engineering Bay", ["Terran Science Facility"]),
    8: ("vehicle", "Terran Armory", ["Terran Science Facility"]),
    9: ("ship", "Terran Armory", ["Terran Science Facility"]),
    13: ("ground", "Protoss Forge", ["Protoss Templar Archives", "Protoss Pylon"]),
    14: ("air", "Protoss Cybernetics Core", ["Protoss Fleet Beacon", "Protoss Pylon"]),
    10: ("claw", "Zerg Evolution Chamber", ["Zerg Hive"]),
    11: ("spine", "Zerg Evolution Chamber", ["Zerg Hive"]),
    12: ("wing", "Zerg Spire", ["Zerg Hive"]),
}
ARMOR_AT = {0: 7, 1: 8, 2: 9, 5: 13, 6: 14, 3: 10, 4: 12}        # 방어 업그레이드 -> 같은 건물을 쓰는 무기 업그레이드
# 유닛이 원래 쓰는 기술과, 공격·방어가 아닌 업그레이드. OpenBW 의 unit_can_use_tech 와 속도·사거리·에너지 함수에서 옮겼다.
TECHS = {0: [0, 32, 20, 10], 1: [1, 16, 99, 100, 104], 2: [9], 3: [2, 19], 5: [5, 30, 23, 25], 6: [9, 22], 7: [9, 22], 8: [12, 28, 29, 102], 9: [8, 21],
         10: [1, 16, 99, 100, 104], 11: [37, 38, 41, 46, 50, 103, 48, 52, 53, 54],
         13: [45, 49], 14: [46, 52], 15: [46, 52], 16: [46, 52, 51, 104], 17: [45, 49, 51], 18: [45, 49], 19: [67, 79, 51],
         20: [67, 79], 21: [71, 86], 22: [71, 86], 24: [34], 25: [60, 98], 30: [34], 34: [34]}
SHUT_TECHS = {20: "할루시네이션으로 만든 가짜를 합치기에 올리면 별이 공짜로 생긴다",
              23: "하이 템플러 둘이 아콘이 되면 명단에 없는 캐릭터가 생긴다", 28: "다크 템플러 둘도 마찬가지다"}
EXTRAS = {16: [0], 17: [2, 19], 19: [9], 20: [1], 21: [1], 22: [8], 23: [12], 51: [34], 54: [3], 27: [37], 28: [37], 29: [38],
          30: [38], 33: [66], 34: [65], 40: [67], 41: [70], 42: [70], 44: [71], 52: [39, 48], 53: [39], 24: [42], 25: [42],
          26: [42], 31: [45], 32: [46]}
# 버튼을 누르면 다른 유닛으로 바뀌는 것. 짝에도 같은 수치를 적어야 바뀐 뒤에 기본 체력으로 돌아가지 않는다.
TWINS = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}
STANDS, WANDERS = 2, 166        # unit-stats 의 ai_human_idle. 마린과 시민은 2(제자리), 크리터는 166(돌아다님)
BURROW = 11
SKILLS = {"summon": ("unit", "count", "every", "cap"), "shield": ("every",), "energy": ("every", "percent"), "greed": ("percent",)}
SPARE_POOL = ["Khalis Crystal", "Uraj Crystal", "Khaydarin Crystal", "Psi Emitter", "Data Disc", "Young Chrysalis",
              "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Refinery", "Terran Supply Depot",
              "Terran Nuclear Silo", "Terran Machine Shop", "Terran Control Tower", "Terran Comsat Station", "Protoss Gateway",
              "Protoss Stargate", "Protoss Observatory", "Protoss Shield Battery", "Protoss Arbiter Tribunal",
              "Protoss Robotics Facility", "Protoss Robotics Support Bay", "Protoss Citadel of Adun", "Protoss Assimilator",
              "Protoss Nexus", "Zerg Extractor", "Zerg Nydus Canal", "Terran Command Center", "Terran Civilian",
              "Zerg Ultralisk Cavern", "Zerg Hydralisk Den", "Zerg Defiler Mound", "Zerg Queen's Nest", "Protoss Temple",
              "Xel'Naga Temple", "Zerg Creep Colony", "Zerg Spawning Pool"]
OWN = ("req", "roll", "pair", "take", "sum", "hint", "alive", "used", "stall", "news")
SHARED = ("people", "alive_all", "lost", "left", "heal")
BOSS_SHARED = ("duel", "clock", "called")        # 보스 곁에 사람이 있음, 부하를 부를 때까지, 방금 불렀음
BOSS_NEAR = 9                                    # 보스 자리에서 이만큼(타일) 안에 사람이 오면 부하를 부르기 시작한다
# 선택 항목(options). 적은 것만 켜지고, 적지 않으면 아래 이름은 맵 어디에도 안 나온다.
SKILL_OWN = ("cast", "cool")
# 스킬 건물 -> 다른 건물 없이 뽑을 수 있는 유닛. 테란 건물은 떠서 날아갈 수 있어 뺐다. 모두 파일런 전기와 프로토스 인구를 쓴다.
SKILL_HOUSES = {"Protoss Robotics Facility": ("Protoss Shuttle",), "Protoss Nexus": ("Protoss Probe",),
                "Protoss Gateway": ("Protoss Zealot",), "Protoss Stargate": ("Protoss Scout",)}
PYLON, PYLONS = "Protoss Pylon", 25             # 한자리에 겹친 파일런 25개면 인구가 끝(200)까지 찬다. 인구가 차면 버튼이 안 눌린다
POWER = (6, 3)                                  # 파일런 가운데에서 전기가 넉넉히 닿는 가로, 세로 타일
OPTION_FIELDS = {
    "skill": {"building", "building_name", "unit", "unit_name", "price", "cooldown", "casts", "texts"},
    "casts": {"character", "name", "reach", "kills", "effect", "say"}, "effect": {"unit", "count"},
    "eud_roles": {"notice", "roles"}}
SKILL_TEXTS = {"learn": "스킬 캐릭터를 처음 얻음 {name} {skill}", "ready": "다시 쓸 수 있게 됨", "cool": "아직 못 쓰는데 누름. 돈은 돌려준다",
               "none": "스킬 캐릭터가 없는데 누름. 돈은 돌려준다 {who}", "empty": "둘레에 스킬이 듣는 적이 없음. 돈은 돌려준다"}
# eud_roles 가 바꾸는 자리와 한 칸의 바이트. 게임 메모리의 .dat 표라 종류마다 하나이고, 모든 사람에게 함께 먹는다.
EUD_AT = {"cooldown": (0x656FB8, 1), "maxRange": (0x657470, 4), "seekRange": (0x662DB8, 1), "topSpeed": (0x6C9EF8, 4), "haltDistance": (0x6C9930, 4)}
ROLE_FIELDS = {"character", "interval", "range", "speed", "power", "hp", "note"}
# 속도 표를 보는 유닛의 flingy -> 가속도. 걷는 유닛은 걸음이 그림에 묶여 있어 표를 바꿔도 그대로다. 멈추는 거리 = 속도² / (2 x 가속도)
ACCEL = {7: 27, 11: 67, 38: 160, 43: 48, 70: 27, 80: 67, 88: 100}
FAR = {0: 1, 38: 1, 66: 2, 67: 2, 8: 3, 10: 3}   # 무기 -> 사거리 업그레이드나 영웅이 덤으로 받는 타일. 시야를 넘지 않게 뺀다
SHOW_OFF = ("Terran Dropship", "Protoss Shuttle", "Zerg Overlord", "Protoss Corsair", "Zerg Queen")      # 높은 별이 나올 때 터뜨린다


class RecipeError(ValueError):
    pass


def together(*checks) -> list:
    """검사를 모두 돌려 까닭을 한꺼번에 알린다. 하나에서 멈추면 뒤의 문제가 가려진다."""
    out, bad = [], []
    for check in checks:
        try:
            out.append(check())
        except RecipeError as e:
            bad += [line for line in str(e).split("\n") if line not in bad]
    if bad:
        raise RecipeError("\n".join(bad))
    return out


# --- 글 ---

JOSA = {"이": ("이", "가"), "을": ("을", "를"), "은": ("은", "는"), "과": ("과", "와"), "으로": ("으로", "로")}


def fill(text: str, values: dict) -> str:
    """{이름} 과 {이름:조사} 를 채운다. 값 끝의 색 코드는 받침을 볼 때 건너뛴다."""
    def one(m):
        key, josa = m.group(1), m.group(2)
        if key not in values:
            raise RecipeError(f"글에 모르는 자리가 있습니다: {{{key}}} (쓸 수 있는 것: {', '.join(values)})")
        word = str(values[key])
        if not josa:
            return word
        if josa not in JOSA:
            raise RecipeError(f"모르는 조사입니다: {josa} (쓸 수 있는 것: {', '.join(JOSA)})")
        last = re.sub(r"\\x..", "", word)[-1:] or " "
        if last.isdigit():                      # 숫자는 읽는 소리의 받침을 본다
            tail = {"0": 21, "1": 8, "3": 16, "6": 1, "7": 8, "8": 8}.get(last, 0)
        else:
            tail = (ord(last) - 0xAC00) % 28 if 0xAC00 <= ord(last) <= 0xD7A3 else 0
        closed = bool(tail) and not (josa == "으로" and tail == 8)      # ㄹ 받침 뒤에는 "로"
        return word + JOSA[josa][0 if closed else 1]
    return re.sub(r"\{(\w+)(?::(\w+))?\}", one, text)


COLORS = {"02": "기본색", "03": "노랑(할 일, 제목, 비콘)", "04": "흰색(이름, 숫자, 가격)", "06": "빨강(경고, 실패, 보스)", "07": "초록(성공, 획득)"}


def sayings(row, where: str) -> dict[str, str]:
    """겹겹이 든 칸에서 글만 모은다."""
    if isinstance(row, str):
        return {where: row}
    pairs = row.items() if isinstance(row, dict) else enumerate(row, 1) if isinstance(row, list) else ()
    return {k: v for key, value in pairs for k, v in sayings(value, f"{where}.{key}").items()}


def raw(text: str) -> str:
    """\\x03 처럼 적은 색을 실제 글자로. 유닛 이름과 맵 이름은 CLI 인자로 들어간다."""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), text)


def quoted(text: str) -> str:
    """트리거 글 안에 넣을 꼴. 색 코드 \\xNN 은 그대로 둔다."""
    text = text.replace('"', "'").replace("\n", "\\r\\n")
    text.encode("cp949")
    return text


# 글 칸 -> 언제 나오는가. 설계는 이 칸을 모두 채워야 한다.
TEXTS = {
    "intro": "시작하자마자. 뽑기권을 어디에 올리는지", "got": "캐릭터가 나옴 {stars} {name} {lane} {note}",
    "news": "남이 높은 별을 뽑음 {seat} {stars} {name}", "gift": "뽑기에서 뽑기권이 나옴 {ticket} {n}",
    "win_merge": "합치기 성공. 뒤에 got 이 이어진다", "lose_merge": "합치기 실패. 뒤에 got 이 이어진다",
    "merge_hint": "합치기 비콘에 하나만 올림", "bank_poor": "환전 비콘에 섰는데 골드가 모자람",
    "buy_done": "뽑기권을 삼 {price}", "buy_poor": "뽑기권 살 돈이 모자람 {price}",
    "jump_done": "순간이동함 {region}", "jump_poor": "순간이동할 돈이 모자람 {price}", "gift_done": "돈을 보냄 {seat} {amount}",
    "gift_empty": "빈자리나 나간 사람의 비콘에 올라감. 돈은 그대로다 {seat}",
    "revive": "다 죽어서 한 번 살려 줌", "out": "다시 다 죽음. 남은 사람을 응원", "ambush": "매복 {region}",
    "clear": "목표를 부숨 {region} {target} {bonus}", "left": "그다음 줄. 남은 목표 수 {left}",
    "win": "이김", "lose": "모두 쓰러짐", "reward": "보상을 받음 {why} {prize}", "board": "점수판 이름",
}
PRICE_WORDS = {"pad_buy": "{draw_price}", "pad_jump": "{jump_price}", "pad_gift": "{gift}", "pad_bank": "{bank_gold} {bank_ore} {bulk_gold} {bulk_ore}"}
NAMES = ("draw_ticket", "rare_ticket", "pad_draw", "pad_merge", "pad_bank", "pad_buy", "pad_jump", "pad_gift", "pad_home", "healer",
         "weapon_shop", "annex")
PLAIN = ("title", "description", "noun", "currency", "gold", "objectives")
TOP = {"concept", "choices", "players", "map", "ground", "base", "start", "tickets", "odds", "merge", "unique_from", "grades",
       "melee_hp", "characters", "upgrade", "bank", "prices", "enemies", "regions", "mob_percent", "rewards", "texts", "names",
       "lanes", "forces", "briefing", *PLAIN}
MORE = {"options", "unique_merge_from", "boss", "few"}                                    # 안 적어도 되는 칸

TODO = """설계 파일이 없으면 맵을 만들지 않습니다. 아래를 정해 JSON 하나로 쓴 다음 --design 으로 주세요.
순서와 고를 수 있는 폭은 NOTES.md 의 "새 맵을 설계하는 순서" 에 있습니다.

  1 컨셉      concept, choices(플레이어가 계속 하는 고민 2~3개)
  2 구도      map(크기, 타일셋), ground(땅 그림), base(기지의 자리들)
  3 적진      regions(구역마다 목표, 무리, 소굴, 매복), enemies(역할마다 유닛과 수치)
  4 명단      characters(이름, 별, 유닛, 능력), grades(별마다 체력과 화력)
  5 뽑기      start, tickets, odds, merge, unique_from
  6 돈        bank(골드 → 미네랄), upgrade, prices, rewards
  7 글        title, description, objectives, briefing, texts, names, lanes ...
  8 선택      options(직접 쓰는 스킬 skill). EUD 를 쓰는 eud_roles 는 사용자가 원할 때만. 컨셉에 맞을 때만. 안 적으면 꺼진다

예시는 examples/ 에 있습니다. 보고 배우는 것이지 고쳐 쓰는 출발점이 아닙니다."""


# --- 설계 읽기 ---

def load(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


OPEN = ("enemies.", "names.", "lanes.", "base.places.", "options.")        # 새 이름을 더할 수 있는 곳


def overlay(base: dict, top: dict, where="") -> dict:
    """적은 항목만 덮는다. "regions+" 처럼 + 를 붙이면 목록에 더하고, "before": "이름" 이 있으면 그 앞에 끼운다.

    "regions[늪]" 처럼 적으면 목록에서 id 나 name 이 그 이름인 줄만 고친다.
    """
    out = copy.deepcopy(base)
    for key, value in top.items():
        if key.startswith("_"):
            continue
        name = lambda row: row.get("id", row.get("name")) if isinstance(row, dict) else None
        one = re.fullmatch(r"(\w+)\[(.+)\]", key)
        if one and isinstance(base.get(one[1]), list):
            rows = out[one[1]]
            hit = [i for i, row in enumerate(rows) if name(row) == one[2]]
            if not hit:
                raise RecipeError(f"{where}{key}: {one[2]} 이 없습니다. 있는 것: {', '.join(map(str, map(name, rows)))}")
            rows[hit[0]] = {**rows[hit[0]], **value}
        elif key.endswith("+") and isinstance(base.get(key[:-1]), list):
            rows = out[key[:-1]]
            for row in value:
                spot = len(rows)
                if isinstance(row, dict) and "before" in row:
                    row = dict(row)
                    ids = [name(r) for r in rows]
                    if row["before"] not in ids:
                        raise RecipeError(f"{where}{key}: before 의 {row['before']} 이 없습니다. 있는 것: {', '.join(map(str, ids))}")
                    spot = ids.index(row.pop("before"))
                rows.insert(spot, row)
        elif key not in base and where not in OPEN:
            raise RecipeError(f"모르는 항목입니다: {where}{key}")
        elif isinstance(base.get(key), dict) and isinstance(value, dict):
            out[key] = overlay(base[key], value, f"{where}{key}.")
        else:
            out[key] = value
    return out


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {int(k): v for k, v in json.loads(proc.stdout).items()}


def crowd_reach(foe: dict, n: int) -> int:
    """n 마리를 촘촘히 세울 때 자리에서 가장 멀리 가는 타일."""
    if foe["still"]:
        return math.ceil(1.6 * math.sqrt(n) + 4)
    return 3 + math.ceil(math.sqrt(n) * body_radius(foe["size"], foe["place"][0]) / 2.2)


def body_radius(size: int, width: int) -> int:
    """몸 반지름 (8픽셀 칸)."""
    return 1 if size == 1 else 2 if size == 2 or width == 1 else 3


class Design:
    """설계와 설치본의 유닛 자료를 묶어, 캐릭터와 적의 실제 수치를 정한다. 말이 안 되는 설계는 여기서 멈춘다."""

    def __init__(self, plan: dict, units=None, stats=None, extras=(), triggers=(), players=None):
        self.plan, self.triggers, self.notices = copy.deepcopy(plan), list(triggers), []
        self.places, self.units = {}, []
        for extra in extras:                    # 더 얹는 파일: 설계의 일부, 로케이션, 유닛
            for key in extra:
                if key not in ("design", "locations", "units") and not key.startswith("_"):
                    raise RecipeError(f"더 얹는 파일에 모르는 항목입니다: {key} (design, locations, units 만 됩니다)")
            if "options" in extra.get("design", {}):
                self.plan.setdefault("options", {})
            self.plan = overlay(self.plan, extra.get("design", {}))
            self.places.update(extra.get("locations", {}))
            self.units += extra.get("units", [])
        if players is not None:
            self.plan["players"] = players
        self.stats = stats or unit_stats()
        self.ids = {row["name"]: uid for uid, row in self.stats.items()}
        self.check_shape()
        self.swap(units or {})
        p = self.plan
        self.people, self.regions = p["players"], p["regions"]
        self.roles = self.read_roles()
        made = together(*(lambda i=i, c=c: self.character(i, c) for i, c in enumerate(p["characters"])),
                        *(lambda r=r, s=s: self.enemy(r, s) for r, s in p["enemies"].items()))
        self.kinds, self.foes = made[:len(p["characters"])], dict(zip(p["enemies"], made[len(p["characters"]):]))
        self.stars = max(k["stars"] for k in self.kinds)
        self.minions = {k["skill"]["unit"]: k for k in self.kinds if k["skill"].get("type") == "summon"}
        self.skill = None
        self.boss, wrong = None, []
        try:                                        # 명단을 볼 때 보스의 유닛도 봐야 해서 먼저 읽고, 틀린 까닭은 다른 것과 함께 알린다
            self.boss = self.read_boss()
        except RecipeError as e:
            wrong.append(e)

        def boss_is_fine():
            if wrong:
                raise wrong[0]
        *_, self.pools, _ = together(self.read_options, boss_is_fine, self.check_cast, self.check_regions, self.make_pools, self.check_rest)
        self.check_roles()
        self.check_prices()

    # --- 꼴 ---

    def check_shape(self) -> None:
        p = self.plan
        lack = sorted(TOP - set(p))
        if lack:
            raise RecipeError(f"설계에 빠진 항목이 있습니다: {', '.join(lack)}")
        odd = [k for k in p if k not in TOP | MORE and not k.startswith("_")]
        if odd:
            raise RecipeError(f"설계에 모르는 항목이 있습니다: {', '.join(odd)}")
        if not 1 <= p["players"] <= 6:
            raise RecipeError("players 는 1~6 입니다. 7번은 기지를 지키고 8번은 적입니다")
        if p["map"]["tileset"] not in ground.TILESETS:
            raise RecipeError(f"map.tileset 은 {', '.join(ground.TILESETS)} 중 하나입니다")
        if any(v not in ground.SIZES for v in p["map"]["size"]):
            raise RecipeError(f"map.size 는 {ground.SIZES} 안에서 고릅니다")
        missing = [k for k in (*BASE_PLACES, *(f"gift{i}" for i in range(1, p["players"] + 1) if p["players"] > 1))
                   if k not in p["base"]["places"]]
        if missing:
            raise RecipeError(f"base.places 에 빠진 자리가 있습니다: {', '.join(missing)}")
        if len(p["base"]["shops"]) < p["players"]:
            raise RecipeError("base.shops 에 사람마다 한 칸씩 있어야 합니다")
        for key, need in (("texts", TEXTS), ("names", [*NAMES, *p["enemies"]])):
            lack = [k for k in need if not str(p[key].get(k, "")).strip()]
            if lack:
                raise RecipeError(f"{key} 에 빈 글이 있습니다: " + ", ".join(f"{k}({TEXTS[k]})" if k in TEXTS else k for k in lack))
        lack = [c for c in COLORS if c != "02"]
        told = {"objectives": p["objectives"], **{f"texts.{k}": v for k, v in p["texts"].items()}, **{f"names.{k}": v for k, v in p["names"].items()},
                **{f"grades {n}번째 color": g.get("color", "") for n, g in enumerate(p["grades"], 1)}}
        for row, where in ((p.get("boss"), "boss"), (p.get("few"), "few"), (p.get("options"), "options")):
            told.update(sayings(row, where))
        odd = [f"{where}(\\x{c})" for where, text in told.items() for c in re.findall(r"\\x(..)", str(text)) if c.upper() not in COLORS]
        if odd:
            raise RecipeError("글자 색은 " + ", ".join(f"\\x{c} {what}" for c, what in COLORS.items()) + " 만 씁니다: " + ", ".join(odd))
        if not any(f"\\x{c}" in p["objectives"] for c in lack):
            raise RecipeError("objectives 에 색이 없습니다. 제목은 \\x03, 이기는 조건은 \\x07, 지는 조건은 \\x06, 숫자와 이름은 \\x04 로 띄우고 \\x02 로 돌아옵니다")
        lack = [k for k in (*PLAIN, "concept") if not str(p[k]).strip()] + ([] if p["briefing"] else ["briefing"])
        if lack or len(p["choices"]) < 2:
            raise RecipeError(f"빈 글이 있습니다: {', '.join(lack) or 'choices 는 둘 넘게 적습니다'}")
        if len(p["characters"]) > 40:
            raise RecipeError("캐릭터는 40명까지입니다")

    # 유닛 바꾸기. 역할은 캐릭터 이름이거나 적 이름(enemies 의 키나 names 의 글)이다.
    def swap(self, units: dict) -> None:
        cast = {c["name"]: c for c in self.plan["characters"]}
        foes = dict(self.plan["enemies"])
        foes.update({self.plan["names"][r]: spec for r, spec in self.plan["enemies"].items()})
        for role, unit in units.items():
            spec = cast.get(role) or foes.get(role)
            if spec is None:
                raise RecipeError(f"모르는 역할입니다: {role}. 캐릭터 {', '.join(cast)} / 적 {', '.join(foes)}")
            spec["unit"] = unit
            if role in cast:
                self.notices.append(f"{role}: 유닛만 바꿨습니다. 소개 글(note)이 맞는지 보세요: {spec.get('note', '')}")

    # --- 유닛 ---

    def guns(self, unit: str) -> dict:
        """땅과 하늘을 때리는 무기의 자료."""
        row = self.stats[self.ids[unit]]
        gun = self.stats[row["subunit1"]] if row["ground_weapon"] == row["air_weapon"] == 130 and row["subunit1"] != 228 else row
        out = {}
        for side in ("ground", "air"):
            if gun[side + "_weapon"] != 130:
                hits = max(1, gun[side + "_hits"]) * max(1, gun[side + "_dmg_factor"])
                out[side] = {"weapon": gun[side + "_weapon"], "type": gun[side + "_dmg_type"], "upgrade": gun[side + "_dmg_upgrade"],
                             "range": gun[side + "_range"], "hits": hits, "cooldown": gun["ground_cooldown"] or 30,      # CLI 는 공중 간격을 안 준다
                             "rate": hits * balance.FPS / (gun["ground_cooldown"] or 30)}
        return out

    def fighter(self, who: str, unit: str, building=False) -> dict:
        if unit not in self.ids:
            raise RecipeError(f"{who}: 모르는 유닛입니다: {unit} (splash-cli unit types 참고)")
        row, guns, why = self.stats[self.ids[unit]], self.guns(unit), None
        still = bool(row["staredit_group"] & 0x10)
        if unit in scmap.CRASHING_UNITS or "Turret" in unit and not still or unit in ("Spider Mine", "Nuclear Missile"):
            why = "놓을 수 없는 유닛입니다"
        elif still and not building:
            why = "건물입니다"
        elif row["permanent_cloak"]:
            why = "늘 숨어 있어 상대가 때리지 못합니다"
        elif unit == "Zerg Broodling":
            why = "시간이 지나면 저절로 사라집니다"
        elif unit == "Infested Terran":
            why = "한 번 때리면 사라집니다"
        elif not still and not guns:
            why = "그냥 두면 아무것도 때리지 못합니다" + (" (스캐럽·인터셉터는 돈이 따로 듭니다)" if "Reaver" in unit or "Carrier" in unit else "")
        elif unit in TWINS.values() or unit == "Protoss Interceptor":
            why = "혼자 움직이지 못합니다"
        elif unit == "Zerg Lurker":
            why = "버로우해야 때립니다"
        if why:
            raise RecipeError(f"{who}: {unit} 은 쓸 수 없습니다. {why}. 쓸 수 있는 유닛은 NOTES.md 의 '쓸 만한 유닛' 에 있습니다")
        return {"unit": unit, "id": self.ids[unit], "guns": guns, "size": row["size"], "still": still, "flyer": row["flyer"],
                "melee": bool(guns) and max(g["range"] for g in guns.values()) <= 64, "armor_upgrade": row["armor_upgrade"],
                "shielded": row["shields"] > 0, "score": row["destroy_score"], "place": (row["place_w"], row["place_h"])}

    def character(self, index: int, spec: dict) -> dict:
        """별마다 정한 체력과 화력을 그 유닛의 공격 속도와 형태에 맞춰 나눈다."""
        name = spec["name"]
        odd = set(spec) - {"name", "stars", "unit", "note", "hp", "power", "armor", "skill"}
        if odd:
            raise RecipeError(f"{name}: 모르는 항목입니다: {', '.join(odd)}")
        k, role = self.fighter(name, spec["unit"]), self.roles.get(name, {})
        for side in k["guns"].values() if "interval" in role else ():      # 간격이 바뀌면 초당 피해가 그대로이게 한 방의 피해가 바뀐다
            side["cooldown"] = min(250, max(8, round(side["cooldown"] * role.get("interval", 100) / 100)))
            side["rate"] = side["hits"] * balance.FPS / side["cooldown"]
        spec = spec | {x: spec.get(x, 1) * role[x] for x in ("power", "hp") if x in role} | ({"note": role["note"]} if "note" in role else {})
        if "ground" not in k["guns"]:
            raise RecipeError(f"{name}: {spec['unit']} 은 땅을 때리지 못해 목표를 부술 수 없습니다")
        gun = k["guns"]["ground"]
        if gun["upgrade"] not in LANES or k["armor_upgrade"] not in ARMOR_AT:
            raise RecipeError(f"{name}: {spec['unit']} 은 업그레이드를 받지 않습니다")
        if spec["stars"] not in range(1, len(self.plan["grades"]) + 1):
            raise RecipeError(f"{name}: stars 는 1~{len(self.plan['grades'])} 입니다 (grades 의 줄 수)")
        g = self.plan["grades"][spec["stars"] - 1]
        for side in k["guns"].values():
            side["damage"] = max(1, round(g["dps"] * spec.get("power", 1) / side["rate"] / (sum(balance.SIZE_FACTOR[side["type"]]) / 3)))
            side["bonus"] = max(1, round(side["damage"] * self.plan["upgrade"]["bonus"]))
        skill = dict(spec.get("skill") or {})
        if skill:
            if skill.get("type") not in SKILLS:
                raise RecipeError(f"{name}: skill.type 은 {', '.join(SKILLS)} 중 하나입니다")
            lack = [x for x in SKILLS[skill["type"]] if x not in skill]
            if lack:
                raise RecipeError(f"{name}: {skill['type']} 능력에 {', '.join(lack)} 이 없습니다")
        k.update(index=index, name=name, stars=spec["stars"], grade=spec["stars"] - 1, note=spec.get("note", ""), skill=skill,
                 lane=LANES[gun["upgrade"]][0], dps=g["dps"] * spec.get("power", 1), armor=g["armor"] + spec.get("armor", 0),
                 hp=round(g["hp"] * spec.get("hp", 1) * (self.plan["melee_hp"] if k["melee"] else 1)))
        if not 0 <= k["armor"] <= 255:
            raise RecipeError(f"{name}: 방어가 {k['armor']} 입니다. grades 의 armor 와 characters 의 armor 를 더해 0~255 여야 합니다")
        if k["hp"] > HP_LIMIT or k["hp"] < 2:
            raise RecipeError(f"{name}: 체력이 {k['hp']} 입니다. grades 의 hp 와 characters 의 hp 를 곱해 2~{HP_LIMIT} 여야 합니다")
        if skill.get("type") == "shield" and not k["shielded"]:
            raise RecipeError(f"{name}: shield 능력은 실드가 있는 토스 유닛만 됩니다")
        return k

    def enemy(self, role: str, spec: dict) -> dict:
        f = self.fighter(self.plan["names"][role], spec["unit"], building=True) | {"role": role, "armor": 0}
        odd = set(spec) - {"unit", "hp", "damage", "armor"}
        if odd or "hp" not in spec:
            raise RecipeError(f"enemies.{role}: hp 가 있어야 하고 unit, hp, damage, armor 만 적습니다")
        if f["guns"] and "damage" not in spec:
            raise RecipeError(f"enemies.{role}: 때리는 유닛이니 damage 를 적습니다")
        if any(not isinstance(spec.get(k, 0), int) or spec.get(k, 0) < 0 for k in ("hp", "damage", "armor")) or spec["hp"] < 1:
            raise RecipeError(f"enemies.{role}: hp, damage, armor 는 정수로 적습니다")
        if spec["hp"] > HP_LIMIT:
            raise RecipeError(f"enemies.{role}: 체력은 {HP_LIMIT} 까지입니다")
        for side in f["guns"].values():
            side["damage"] = spec["damage"]
        if not 0 <= spec.get("armor", 0) <= 255:
            raise RecipeError(f"enemies.{role}: armor 는 0~255 입니다")
        f.update(hp=spec["hp"], armor=spec.get("armor", 0))
        return f

    def read_boss(self) -> dict | None:
        """마지막 보스. 하나뿐이라 수로 난이도를 맞출 수 없다. 사람이 적으면 fewer 의 다른 유닛이 나온다.

        능력치는 종류마다 하나라, 사람 수마다 체력을 다르게 하려면 종류가 달라야 한다.
        """
        if "boss" not in self.plan:
            return None
        b, role = self.plan["boss"], self.regions[-1]["target"]["role"]
        if not isinstance(b, dict) or {k for k in b if not k.startswith("_")} != {"fewer", "call"} or not isinstance(b["fewer"], list) or not isinstance(b["call"], dict):
            raise RecipeError('boss 는 {"fewer": [...], "call": {...}} 꼴입니다')
        if role not in self.foes or self.foes[role]["still"]:
            raise RecipeError("boss: 맨 뒤 구역의 목표가 움직이는 유닛일 때만 씁니다")
        whole, bad, bodies, last = lambda v, lo, hi: isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi, [], [], 0
        for n, spec in enumerate(b["fewer"], 1):
            if not isinstance(spec, dict) or set(spec) - {"upto", "unit", "hp", "damage", "armor"} or not {"upto", "unit", "hp"} <= set(spec) or not whole(spec["upto"], last + 1, 5):
                bad.append(f"boss.fewer {n}번째: upto(1~5, 앞의 것보다 크게), unit, hp 를 적고 damage 와 armor 는 뺄 수 있습니다(보스의 것과 같아짐)")
                break
            last = spec["upto"]
            base = {"damage": self.plan["enemies"][role].get("damage", 0), "armor": self.foes[role]["armor"]}
            bodies.append(self.enemy(role, base | {k: v for k, v in spec.items() if k != "upto"}) | {"upto": last})
            if bodies[-1]["still"] or bodies[-1]["flyer"]:
                bad.append(f"boss.fewer {n}번째: 걸어 다니는 유닛이어야 합니다: {spec['unit']}")
        c = b["call"]
        if set(c) != {"mob", "count", "every", "cap", "say"}:
            bad.append("boss.call: mob, count, every, cap, say 를 모두 적습니다")
        else:
            if c["mob"] not in self.foes or self.foes[c["mob"]]["still"] or c["mob"] == role:
                bad.append(f"boss.call.mob: enemies 에 있는 움직이는 졸개여야 합니다: {c['mob']}")
            for key, hi in (("count", 12), ("cap", 40)):
                if not isinstance(c[key], list) or len(c[key]) < self.people or not all(whole(v, 1, hi) for v in c[key]) or c[key] != sorted(c[key]):
                    bad.append(f"boss.call.{key}: 사람 수마다 하나씩, 1~{hi}, 뒤로 갈수록 커야 합니다")
            if not bad and any(n > m for n, m in zip(c["count"], c["cap"])):
                bad.append("boss.call.cap 은 count 보다 작을 수 없습니다")
            if not whole(c["every"], 8, 120):
                bad.append("boss.call.every 는 8~120초입니다")
            if not str(c["say"]).strip():
                bad.append("boss.call.say: 빈 글입니다")
        if bad:
            raise RecipeError("\n".join(bad))
        return {"role": role, "bodies": bodies, "call": c}

    def share(self, count: int, people: int) -> int:
        """이 사람 수일 때 나오는 적의 수. 체력은 깎지 않고 수로 난이도를 맞춘다."""
        return max(1, round(count * self.plan["mob_percent"][people - 1] / 100))

    def brood(self, count: int, people: int) -> int:
        """소굴에서 나오는 수. 돈을 벌 곳이라 무리의 절반만큼만 줄인다."""
        return max(1, round(count * (100 + self.plan["mob_percent"][people - 1]) / 200))

    def last_boss(self) -> str | None:
        """맨 뒤 구역의 목표가 움직이는 유닛이면 그 역할."""
        role = self.regions[-1]["target"]["role"]
        return None if self.foes[role]["still"] else role

    def body(self, people: int) -> dict:
        """이 사람 수일 때 나오는 보스."""
        return next((x for x in self.boss["bodies"] if people <= x["upto"]), self.foes[self.boss["role"]])

    def check_cast(self) -> None:
        """같은 종류의 유닛과 무기는 이름과 능력치가 하나뿐이라 두 역할이 나눠 쓸 수 없다."""
        for g in range(1, self.stars + 1):
            if not any(k["stars"] == g for k in self.kinds):
                raise RecipeError(f"별 {g} 캐릭터가 하나는 있어야 합니다")
        if self.stars < 3:
            raise RecipeError("별은 셋 넘게 있어야 합치는 맛이 납니다")
        names = [k["name"] for k in self.kinds]
        if len(set(names)) != len(names):
            raise RecipeError("이름이 같은 캐릭터가 있습니다")
        owner = {}
        def claim(key, name, what):
            if owner.setdefault(key, name) != name:
                raise RecipeError(fill("{a:과} {b:이} ", {"a": name, "b": owner[key]}) + f"같은 {what}을 씁니다. "
                                  "이름과 능력치는 종류마다 하나뿐이라 나눌 수 없습니다")
        bodies = self.boss["bodies"] if self.boss else []
        for who in [*self.kinds, *self.foes.values(), *bodies]:
            name = who.get("name") or self.plan["names"][who["role"]] + (f"({who['upto']}인까지)" if "upto" in who else "")
            claim(("유닛", who["id"]), name, f"유닛({who['unit']})")
            for g in who["guns"].values():
                claim(("무기", g["weapon"]), name, f"무기({who['unit']})")
            if who["unit"] in TWINS:
                twin = TWINS[who["unit"]]
                claim(("유닛", self.ids[twin]), name, f"유닛({twin})")
                claim(("무기", self.guns(twin)["ground"]["weapon"]), name, f"무기({twin})")
        for unit, k in self.minions.items():
            self.fighter(f"{k['name']}의 소환물", unit)
            claim(("유닛", self.ids[unit]), f"{k['name']}의 소환물", f"유닛({unit})")
            for g in self.guns(unit).values():
                claim(("무기", g["weapon"]), f"{k['name']}의 소환물", f"무기({unit})")
            for key in ("hp", "damage", "name"):
                if key not in k["skill"]:
                    raise RecipeError(f"{k['name']}: 소환물의 {key} 를 skill 에 적습니다")
        for key in ("draw", "rare"):
            unit = self.plan["tickets"][key]
            row = self.stats.get(self.ids.get(unit, -1))
            if not row or not row["staredit_group"] & 8 or self.guns(unit) or row["flyer"]:
                raise RecipeError(f"tickets.{key}: 걸어 다니고 싸우지 않는 유닛이어야 합니다: {unit}")
            if row["ai_human_idle"] != STANDS:
                raise RecipeError(f"tickets.{key}: {unit} 은 가만히 두면 저 혼자 돌아다니다 비콘을 밟습니다. "
                                  "제자리에 서 있는 유닛을 쓰세요: Terran Civilian, Zerg Defiler, Protoss Dark Archon")
            if any(self.ids[unit] in TECHS[n] for n in self.techs() if n != BURROW):
                raise RecipeError(f"tickets.{key}: 명단이 여는 마법을 {unit} 도 쓸 수 있어 뽑기권이 싸웁니다. 다른 유닛을 쓰세요")
            claim(("유닛", self.ids[unit]), self.plan["names"][key + "_ticket"], f"유닛({unit})")
        look = {self.stats[self.ids[u]]["flingy"] for u in self.plan["tickets"].values()}
        if len(look) < 2:
            raise RecipeError("tickets: 두 뽑기권의 생김새가 같습니다. 한눈에 구별되는 유닛을 쓰세요")
        for unit in (HEALER, *PADS.values(), *(g["unit"] for g in self.plan["base"].get("guards", ()))):
            claim(("유닛", self.ids[unit]), f"기지의 {unit}", f"유닛({unit})")
        guards, hurt = self.plan["base"].get("guards", []), {}
        for g in guards:
            guns = self.guns(g["unit"])
            if not guns and g["unit"] != "Protoss Pylon" or bool(guns) != ("damage" in g):
                raise RecipeError(f"base.guards: {g['unit']} 은 혼자 쏘지 못하거나 damage 가 빠졌습니다. 쏘는 유닛에 damage 를 적습니다")
            if self.stats[self.ids[g["unit"]]]["staredit_group"] & 0x14 == 0x14 and guns and not any(
                    o["unit"] == "Protoss Pylon" and math.dist(o["at"], g["at"]) <= 5 for o in guards):
                raise RecipeError(f"base.guards: {g['unit']} 은 5타일 안에 Protoss Pylon 이 있어야 쏩니다")
            for gun in guns.values():
                claim(("무기", gun["weapon"]), f"기지의 {g['unit']}", f"무기({g['unit']})")
                if hurt.setdefault(gun["weapon"], g["damage"]) != g["damage"]:
                    raise RecipeError(f"base.guards: {g['unit']} 의 damage 가 {hurt[gun['weapon']]} 과 {g['damage']} 로 다릅니다. "
                                      "피해는 유닛 종류마다 하나뿐이라 마지막 값만 남습니다. 같게 적거나 다른 유닛을 쓰세요")
        if self.skill:
            claim(("유닛", self.ids[self.skill["unit"]]), "스킬 버튼", f"유닛({self.skill['unit']})")
            for c in self.skill["casts"]:
                claim(("유닛", self.ids[c["effect"]["unit"]]), "스킬 효과", f"유닛({c['effect']['unit']})")
        for unit in self.shop_buildings():      # 경비로 세운 Pylon 은 이름을 안 바꾸므로 겹쳐도 된다
            who = owner.get(("유닛", self.ids[unit]))
            if who and not who.startswith("기지의"):
                raise RecipeError(f"{who}: {unit} 은 작업장에 서는 업그레이드 건물입니다. enemies 에서 다른 건물을 고르세요")
        if sum(k["skill"].get("type") == "greed" for k in self.kinds) > 1:
            raise RecipeError("greed 능력은 한 캐릭터만 가질 수 있습니다")
        lack = [x for x in self.lanes if x not in self.plan["lanes"]]
        if lack:
            raise RecipeError(f"무기 계열이 늘었는데 부를 이름이 없습니다. 설계나 --extra 파일의 lanes 에 이름을 적으세요: {', '.join(lack)}")

    # --- 선택 항목 ---

    def read_options(self) -> None:
        """options 에 적은 것만 켠다. 틀린 칸은 모아서 한꺼번에 알린다."""
        opts, bad = self.plan.get("options", {}), []
        if not isinstance(opts, dict):
            raise RecipeError("options 는 {\"skill\": {...}} 꼴입니다")
        opts = {k: v for k, v in opts.items() if not k.startswith("_")}
        whole = lambda v, lo, hi: isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi

        def shape(where, spec, kind, texts=None) -> bool:
            if not isinstance(spec, dict):
                bad.append(f"{where}: {{...}} 꼴로 적습니다")
                return False
            lack, odd = OPTION_FIELDS[kind] - set(spec), {k for k in spec if not k.startswith("_")} - OPTION_FIELDS[kind]
            if lack or odd:
                bad.append(f"{where}: 빠진 항목 {sorted(lack)}, 모르는 항목 {sorted(odd)}")
                return False
            for key in [k for k in spec if k.endswith("name") or k == "say"]:
                if not isinstance(spec[key], str) or not spec[key].strip():
                    bad.append(f"{where}.{key}: 빈 글입니다")
            if texts:
                said = spec["texts"] if isinstance(spec["texts"], dict) else {}
                lack, odd = [k for k in texts if not str(said.get(k, "")).strip()], sorted(set(said) - set(texts))
                bad.extend(f"{where}.texts.{k}: 빈 글입니다 ({texts[k]})" for k in lack)
                bad.extend(f"{where}.texts.{k}: 모르는 글입니다. 있는 것: {', '.join(texts)}" for k in odd)
            return True
        odd = sorted(set(opts) - {"skill", "eud_roles"})
        if odd:
            bad.append(f"options 에 모르는 항목이 있습니다: {', '.join(odd)}. 있는 것: skill, eud_roles")
        if "skill" in opts and shape("options.skill", opts["skill"], "skill", SKILL_TEXTS):
            self.read_skill(opts["skill"], bad, whole, shape)
        if bad:
            self.skill = None
            raise RecipeError("\n".join(bad))

    def read_skill(self, s, bad, whole, shape) -> None:
        if s["unit"] not in SKILL_HOUSES.get(s["building"], ()):
            bad.append("options.skill: building 과 unit 은 이 짝 중에서 고릅니다: "
                       + ", ".join(f"{b} - {u}" for b, us in SKILL_HOUSES.items() for u in us))
        if not whole(s["price"], 1, 65535):
            bad.append("options.skill.price 는 1~65535 의 정수입니다")
        if not whole(s["cooldown"], 10, 600):
            bad.append("options.skill.cooldown 은 10~600초입니다")
        cast, goals = {k["name"]: k for k in self.kinds}, {r["target"]["role"] for r in self.regions}
        if not isinstance(s["casts"], list) or not 1 <= len(s["casts"]) <= 4:
            bad.append("options.skill.casts 는 1~4개입니다")
            return
        casts = []
        for n, c in enumerate(s["casts"], 1):
            where = f"options.skill.casts {n}번째"
            if not shape(where, c, "casts") or not shape(where + " effect", c["effect"], "effect"):
                continue
            k, fx = cast.get(c["character"]), c["effect"]
            if k is None:
                bad.append(f"{where}: 명단에 없는 캐릭터입니다: {c['character']}. 있는 것: {', '.join(cast)}")
            elif k["unit"] in TWINS:
                bad.append(f"{where}: {c['character']} 은 시즈 모드로 바뀌면 없는 것으로 세어집니다. 다른 캐릭터를 고르세요")
            if not whole(c["reach"], 4, 16):
                bad.append(f"{where}: reach 는 4~16타일입니다(캐릭터가 가운데인 네모의 한 변)")
            if not isinstance(c["kills"], dict) or not c["kills"]:
                bad.append(f"{where}: kills 에 죽일 적과 수를 적습니다")
            else:
                for role, many in c["kills"].items():
                    foe = self.foes.get(role)
                    if foe is None:
                        bad.append(f"{where}: enemies 에 없는 역할입니다: {role}")
                    elif foe["still"] or role in goals:
                        bad.append(f"{where}: {role} 은 {'건물' if foe['still'] else '보스'}이라 스킬로 못 죽입니다. 목표는 직접 부숴야 합니다")
                    if not whole(many, 1, 30):
                        bad.append(f"{where}: kills.{role} 은 1~30마리입니다")
            row = self.stats.get(self.ids.get(fx["unit"], -1))
            if row is None or not row["flyer"] or row["staredit_group"] & 0x90 or not row["staredit_group"] & 8:
                bad.append(f"{where}: effect.unit 은 나는 유닛이어야 자리가 없어도 터집니다: {fx['unit']}")
            if not whole(fx["count"], 1, 12):
                bad.append(f"{where}: effect.count 는 1~12입니다")
            casts.append({**c, "kind": k})
        if len({c["character"] for c in casts}) < len(casts):
            bad.append("options.skill.casts: 한 캐릭터에 스킬은 하나입니다")
        self.skill = {**s, "casts": casts}

    def read_roles(self) -> dict:
        """options.eud_roles: 캐릭터 이름 -> 바꿀 것. 명단의 수치를 정하기 전에 읽는다."""
        opts = self.plan.get("options")
        if not isinstance(opts, dict) or "eud_roles" not in opts:
            return {}
        s, bad, out = opts["eud_roles"], [], {}
        if not isinstance(s, dict) or {k for k in s if not k.startswith("_")} != OPTION_FIELDS["eud_roles"] or not isinstance(s["roles"], list):
            raise RecipeError("options.eud_roles 는 {\"notice\": 글, \"roles\": [...]} 꼴입니다")
        if not isinstance(s["notice"], str) or "EUD" not in s["notice"]:
            bad.append("options.eud_roles.notice: 맵 설명에 붙는 글입니다. EUD 를 쓴다고 적으세요")
        cast = {c["name"]: c for c in self.plan["characters"]}
        real = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        for n, r in enumerate(s["roles"], 1):
            where = f"options.eud_roles.roles {n}번째"
            if not isinstance(r, dict) or not r.get("character") or not str(r.get("note", "")).strip() or set(r) - ROLE_FIELDS:
                bad.append(f"{where}: character 와 note 는 꼭 적고, 나머지는 {', '.join(sorted(ROLE_FIELDS))} 만 적습니다")
                continue
            if r["character"] not in cast or r["character"] in out:
                bad.append(f"{where}: 명단에 없거나 두 번 적은 캐릭터입니다: {r['character']}")
                continue
            for key, lo, hi, what in (("interval", 50, 250, "%"), ("range", -4, 5, "타일"), ("speed", 60, 140, "%"), ("power", .5, 1.5, "배"), ("hp", .5, 1.5, "배")):
                if key in r and not (real(r[key]) and lo <= r[key] <= hi and (key in ("power", "hp") or isinstance(r[key], int))):
                    bad.append(f"{where}: {key} 는 {lo}~{hi}{what} 입니다")
                    break
            else:
                get = lambda key: r.get(key, 0 if key == "range" else 100 if key in ("interval", "speed") else 1)
                if not (abs(get("interval") - 100) >= 15 or get("range") or abs(get("speed") - 100) >= 15):
                    bad.append(f"{where}: 달라지는 것이 없습니다. interval 이나 speed 를 15% 넘게 바꾸거나 range 를 1타일 넘게 바꾸세요")
                # 느리고 센 한 방은 방어를 잘 뚫으니 좋은 점, 빠르고 약한 것은 그 반대다
                gain = get("range") > 0 or get("speed") > 100 or get("power") > 1 or get("hp") > 1 or get("interval") > 100
                loss = get("range") < 0 or get("speed") < 100 or get("power") < 1 or get("hp") < 1 or get("interval") < 100
                if gain != loss:
                    bad.append(f"{where}: {'좋아지기만' if gain else '나빠지기만'} 합니다. 얻는 것과 잃는 것이 다 있어야 누구를 데려갈지 고민이 됩니다. power 나 hp 로 맞추세요")
                out[r["character"]] = r
        same = collections.Counter(tuple(r.get(k) for k in ("interval", "range", "speed")) for r in out.values())
        if not bad and (len(out) < 2 or max(same.values()) > 1):
            bad.append("options.eud_roles.roles: 서로 다르게 바뀌는 캐릭터가 둘은 있어야 역할이 갈립니다")
        if bad:
            raise RecipeError("\n".join(bad))
        return out

    def check_roles(self) -> None:
        """표에 적을 값을 정한다. (자리, 번호, 값) 의 목록이고, eud_roles 를 안 켜면 비어 있다."""
        self.eud, bad = [], []
        if not self.roles:
            return
        crowd = collections.defaultdict(set)        # 속도 표는 생김새가 같은 유닛이 나눠 쓴다
        for unit in [k["unit"] for k in self.kinds] + [f["unit"] for f in [*self.foes.values(), *(self.boss["bodies"] if self.boss else [])]] + list(self.minions) + list(self.plan["tickets"].values()) \
                + [u["unit"] for u in self.units if u["unit"] in self.ids]:
            crowd[self.stats[self.ids[unit]]["flingy"]].add(unit)
        for k in self.kinds:
            r = self.roles.get(k["name"])
            if not r:
                continue
            row, who = self.stats[k["id"]], f"options.eud_roles: {k['name']}({k['unit']})"
            if k["unit"] in TWINS:
                bad.append(f"{who} 은 시즈 모드로 바뀌면 무기가 달라집니다. 다른 캐릭터를 고르세요")
                continue
            guns = {g["weapon"]: g for g in k["guns"].values()}
            if r.get("interval", 100) != 100:
                self.eud += [("cooldown", w, g["cooldown"]) for w, g in guns.items()]
            if r.get("range"):
                if k["melee"]:
                    bad.append(f"{who} 은 붙어서 때려 range 를 못 바꿉니다")
                    continue
                reach = {w: g["range"] + 32 * r["range"] for w, g in guns.items()}
                main, top = k["guns"]["ground"]["weapon"], lambda w: 32 * (row["sight"] - FAR.get(w, 0))
                if not 64 <= reach[main] <= top(main):
                    bad.append(f"{who} 의 사거리가 {reach[main] / 32:g}타일이 됩니다. 2~{top(main) // 32}타일이어야 합니다(시야보다 멀면 못 봅니다)")
                    continue
                reach = {w: v if w == main else max(64, min(v, max(guns[w]["range"], top(w)))) for w, v in reach.items()}
                self.eud += [("maxRange", w, v) for w, v in reach.items()]
                # 스스로 적을 찾는 거리는 게임이 시작할 때 한 번 정해진다. 사거리만 늘리면 예전 거리에서야 때리기 시작한다.
                was = max([row["target_range"], *(g["range"] // 32 for g in guns.values())])
                if max(reach.values()) // 32 > was:
                    self.eud += [("seekRange", n, max(reach.values()) // 32) for n in {k["id"], row["subunit1"]} - {228}]
            if r.get("speed", 100) != 100:
                f = row["flingy"]
                if f not in ACCEL:
                    bad.append(f"{who} 은 걸음이 그림에 묶여 있어 speed 가 안 먹습니다. 되는 것: "
                               + ", ".join(sorted(s["name"] for s in self.stats.values() if s["flingy"] in ACCEL and not s["staredit_group"] & 0x90 and s["staredit_group"] & 8 and s["ground_weapon"] != 130)))
                    continue
                if crowd[f] != {k["unit"]}:
                    bad.append(f"{who} 의 속도는 {', '.join(sorted(crowd[f] - {k['unit']}))} 과 한 칸을 나눠 써서 함께 바뀝니다. speed 를 빼거나 유닛을 바꾸세요")
                    continue
                v = round(row["speed"] * r["speed"] / 100)
                self.eud += [("topSpeed", f, v), ("haltDistance", f, v * v // (2 * ACCEL[f]))]
        if bad:
            raise RecipeError("\n".join(bad))

    def without_eud(self) -> "Design":
        """eud_roles 만 끈 같은 설계. 끈 채로도 놀 만한지 재는 데 쓴다."""
        plan = copy.deepcopy(self.plan)
        del plan["options"]["eud_roles"]
        return Design(plan, stats=self.stats)

    def skill_words(self) -> dict:
        s = self.skill
        return {"price": s["price"], "cooldown": s["cooldown"], "who": ", ".join(c["character"] for c in s["casts"]),
                "house": s["building_name"], "button": s["unit_name"]}

    @property
    def lanes(self) -> list[str]:
        return sorted({k["lane"] for k in self.kinds})

    # --- 적진 ---

    def check_regions(self) -> None:
        w, h = self.plan["map"]["size"]
        if not 3 <= len(self.regions) <= 12:
            raise RecipeError(f"regions 는 3~12개입니다. 지금 {len(self.regions)}개. 적으면 할 일이 짧고 많으면 한 판이 너무 깁니다")
        ids = [r["id"] for r in self.regions]
        if len(set(ids)) != len(ids):
            raise RecipeError("id 가 같은 구역이 있습니다")
        placed, spawned, used, goals = set(), set(), set(), collections.Counter()
        for r in self.regions:
            odd = set(r) - {"id", "name", "zone", "target", "groups", "nests", "ambush", "home", "jump", "bonus"}
            lack = {"id", "name", "zone", "target", "groups"} - set(r)
            if odd or lack:
                raise RecipeError(f"구역 {r.get('id')}: 빠진 항목 {sorted(lack)}, 모르는 항목 {sorted(odd)}")
            goals[r["target"]["role"]] += 1
            placed |= {m for g in r["groups"] for m in g["mobs"]} | set((r.get("ambush") or {}).get("mobs", ()))
            for n in r.get("nests", ()):
                spawned.add(n["mob"])
                used.add(n["role"])
                if n["role"] in self.foes and not self.foes[n["role"]]["still"]:
                    raise RecipeError(f"구역 {r['id']}: 소굴은 건물이어야 합니다")
            if not r["groups"]:
                raise RecipeError(f"구역 {r['id']}: 지키는 무리가 없습니다")
        used |= placed | spawned | set(goals)
        lost = used - set(self.foes)
        if lost:
            raise RecipeError(f"enemies 에 없는 역할을 씁니다: {', '.join(sorted(lost))}")
        idle = set(self.foes) - used
        if idle:
            raise RecipeError(f"아무 데도 나오지 않는 적입니다: {', '.join(sorted(idle))}")
        for role, n in goals.items():
            if not self.foes[role]["still"] and (n > 1 or role in placed | spawned):
                raise RecipeError(f"{role}: 움직이는 목표는 맵에 하나뿐이어야 합니다. 다 죽은 것을 세어 구역을 끝냅니다")
            if self.foes[role]["flyer"] and not all("air" in k["guns"] for k in self.kinds):
                raise RecipeError(f"{role}: 목표가 공중 유닛이면 땅만 때리는 캐릭터로는 이길 수 없습니다")
        hidden = [k["name"] for k in self.kinds if self.stats[k["id"]]["cloakable"]]
        for r in self.regions[1:]:
            seen = {m for g in r["groups"] for m in g["mobs"]} | {r["target"]["role"]}
            if hidden and not any(self.stats[self.foes[m]["id"]]["detector"] for m in seen):
                raise RecipeError(f"구역 {r['id']}: 숨을 수 있는 캐릭터({', '.join(hidden)})를 찾아낼 탐지기가 없습니다. "
                                  "Zerg Spore Colony 나 Terran Missile Turret 같은 적을 무리에 하나 넣으세요")
        if spawned & placed:
            raise RecipeError(f"소굴에서 나오는 적은 무리에 넣지 않습니다. 살아 있는 수로 소굴을 멈춥니다: {', '.join(spawned & placed)}")
        if not spawned:
            raise RecipeError("소굴(nests)이 하나는 있어야 합니다. 초반에 약한 캐릭터로 골드를 모을 곳입니다")
        self.placed, self.spawned = placed, spawned
        for r in self.regions:
            for name, (x, y, a, b) in [("zone", r["zone"]), *ground.region_places(r)]:
                if x < 0 or y < 0 or x + a > w or y + b > h:
                    raise RecipeError(f"구역 {r['id']}: {name} 이 맵({w}x{h})을 벗어납니다")
        for name, (x, y, a, b) in {**self.plan["base"]["places"], **self.places}.items():
            if a <= 0 or b <= 0 or x < 0 or y < 0 or x + a > w or y + b > h:
                raise RecipeError(f"자리 {name} 이 맵({w}x{h})을 벗어납니다")
        clash = set(self.places) & set(self.locations(own=False))
        if clash:
            raise RecipeError(f"레시피가 쓰는 로케이션 이름입니다: {', '.join(clash)}")
        for u in self.units:
            if u.get("unit") not in self.ids or not (0 <= u["x"] < w and 0 <= u["y"] < h):
                raise RecipeError(f"더 얹는 유닛의 이름이나 자리가 틀렸습니다: {u}")

    def inside_map(self, box: tuple) -> tuple:
        (x, y, w, h), (width, height) = box, self.plan["map"]["size"]
        left, top = max(0, x), max(0, y)
        return left, top, min(width, x + w) - left, min(height, y + h) - top

    def locations(self, own=True) -> dict[str, tuple]:
        """맵에 넣는 구역 전부. 구역마다 goal, nest, out, amb, from, home, jump 에 번호가 붙는다."""
        out = {k: tuple(v) for k, v in self.plan["base"]["places"].items()}
        around = lambda at, r: (at[0] - r, at[1] - r, 2 * r, 2 * r)
        for i, r in enumerate(self.regions, 1):
            out[f"zone{i}"], out[f"goal{i}"] = tuple(r["zone"]), around(r["target"]["at"], 3)
            for n, g in enumerate(r["groups"], 1):      # 무리가 선 자리. 사람이 적으면 여기서 덜어 낸다
                out[f"mobs{i}_{n}"] = self.inside_map(around(g["at"], max(crowd_reach(self.foes[m], k) for m, k in g["mobs"].items())))
            for n, nest in enumerate(r.get("nests", ()), 1):
                out[f"nest{i}_{n}"], out[f"out{i}_{n}"] = around(nest["at"], 3), around(nest["out"], 2)
            if r.get("ambush"):
                out[f"amb{i}"], out[f"from{i}"] = tuple(r["ambush"]["at"]), around(r["ambush"]["from"], 2)
            if r.get("home"):
                out[f"home{i}"] = (r["home"][0] - 1, r["home"][1] - 1, 3, 3)
            if r.get("jump"):
                out[f"jump{i}"] = around(r["jump"], 1)
        if self.boss:
            out["duel"] = around(self.regions[-1]["target"]["at"], BOSS_NEAR)
            out["prey"] = around(self.regions[-1]["target"]["at"], 1)       # 보스와 싸우는 사람을 따라간다
        x, y, *_ = self.plan["base"]["places"]["arrive"]
        out["near"] = (x, y, 5, 5)                  # 능력을 쓸 때 캐릭터를 따라다닌다
        if self.skill:
            for i, c in enumerate(self.skill["casts"], 1):
                out[f"cast{i}"] = (x, y, c["reach"], c["reach"])       # 스킬을 쓸 때 캐릭터를 따라간다
        return {**out, **self.places} if own else out

    # --- 뽑기 ---

    def make_pools(self) -> dict[str, list]:
        """주머니마다 (결과, 처음 눈, 끝 눈, 성공인가). 한 별의 몫은 그 별의 캐릭터가 고르게 나눈다."""
        p, rows = self.plan, {}
        for pool in ("draw", "rare"):
            rows[pool] = [(r, None) for r in p["odds"][pool]]
        for total in range(2, 2 * self.stars + 1):
            spec = p["merge"].get(str(total))
            if not spec:
                raise RecipeError(f"merge 에 별 합계 {total} 의 결과가 없습니다 (2~{2 * self.stars} 를 모두 적습니다)")
            rows[f"merge{total}"] = [(r, True) for r in spec["win"]] + [(r, False) for r in spec["lose"]]
            win = sum(r["w"] for r in spec["win"])
            if not 0 < win < ROLL and total < 2 * self.stars:
                raise RecipeError(f"merge.{total}: 성공과 실패가 모두 있어야 합치기가 고민이 됩니다")
        out = {}
        for pool, lines in rows.items():
            total = sum(r["w"] for r, _ in lines)
            if total != ROLL:
                raise RecipeError(f"{pool}: 몫(w)의 합이 {ROLL} 이어야 합니다. 지금 {total}")
            at, out[pool] = 0, []
            for r, win in lines:
                if ("stars" in r) == ("give" in r):
                    raise RecipeError(f"{pool}: 한 줄에 stars 나 give 중 하나를 적습니다: {r}")
                who = [k for k in self.kinds if k["stars"] == r.get("stars")] or [r]
                if "stars" in r and who == [r]:
                    raise RecipeError(f"{pool}: 별 {r['stars']} 캐릭터가 없습니다")
                for i, k in enumerate(who):
                    n = r["w"] * (i + 1) // len(who) - r["w"] * i // len(who)
                    if n:
                        out[pool].append((k, at, at + n - 1, win))
                        at += n
        return out

    def once(self, pool: str, who: dict) -> bool:
        """팀이 이미 가졌으면 다시 던지는 결과인가. 뽑기권과, 별 합계가 큰 합치기에만 먹는다. 작은 합치기까지 막으면 여럿일 때
        센 캐릭터가 한 사람에 하나도 안 돌아가 뒤 구역에서 막힌다."""
        p = self.plan
        return bool(p["unique_from"]) and who.get("stars", 0) >= p["unique_from"] and (
            not pool.startswith("merge") or int(pool[5:]) >= p.get("unique_merge_from", 2 * self.stars - 1))

    def check_rest(self) -> None:
        p = self.plan
        if len(p["mob_percent"]) < p["players"]:
            raise RecipeError("mob_percent 는 1인부터 사람 수만큼 적습니다")
        if not 2 <= p.get("unique_merge_from", 2) <= 2 * self.stars:
            raise RecipeError(f"unique_merge_from 은 합치는 두 캐릭터의 별 합계라 2~{2 * self.stars} 입니다")
        if not all(10 <= v <= 100 for v in p["mob_percent"]) or sorted(p["mob_percent"]) != p["mob_percent"]:
            raise RecipeError("mob_percent 는 10~100 이고 사람이 늘수록 커져야 합니다")
        few = p.get("few")
        if few is not None:
            fine = isinstance(few, dict) and set(few) == {"draw", "say"} and isinstance(few["draw"], list) and len(few["draw"]) >= p["players"] \
                and all(isinstance(v, int) and 0 <= v <= 12 for v in few["draw"]) and few["draw"] == sorted(few["draw"], reverse=True) and str(few["say"]).strip()
            if not fine:
                raise RecipeError('few 는 {"draw": 1인부터 더 주는 뽑기권(0~12, 사람이 늘수록 작게), "say": 글} 꼴입니다')
        if p["start"]["draw"] + p["start"].get("rare", 0) < 1:
            raise RecipeError("start 에 뽑기권이 하나는 있어야 시작합니다")
        up = p["upgrade"]
        if not 1 <= up["levels"] <= 255:
            raise RecipeError("upgrade.levels 는 1~255 입니다")
        if not 0 < up["seconds"] * up["levels"] <= 120:     # 모의는 돈만 있으면 바로 오르는 것으로 셈한다
            raise RecipeError(f"upgrade.seconds: 한 계열을 끝까지 올리는 데 {up['seconds'] * up['levels']:.0f}초 걸립니다. 120초 안쪽으로 줄이세요")
        for r in p["rewards"]:
            if len(r.get("when", {})) != 1 or next(iter(r["when"])) not in ("kills", "all_kills", "gold", "ore") or not r.get("why"):
                raise RecipeError(f"rewards 한 줄은 when(kills, all_kills, gold, ore 중 하나), give, why 입니다: {r}")
            if "kills" in r["when"] and r["when"]["kills"][0] not in self.foes:
                raise RecipeError(f"rewards: 모르는 적입니다: {r['when']['kills'][0]}")
        if sum(bool(r.get("jump")) for r in self.regions) < 2:
            raise RecipeError("순간이동으로 떨어질 곳(jump)이 두 구역에는 있어야 랜덤입니다")
        # 안 쓰는 유닛 이름을 변수로 쓴다
        busy = {k["unit"] for k in self.kinds} | {f["unit"] for f in [*self.foes.values(), *(self.boss["bodies"] if self.boss else [])]} | set(p["tickets"].values()) \
            | set(self.minions) | set(self.shop_buildings()) | {HEALER, *PADS.values()} | {u["unit"] for u in self.units} \
            | {g["unit"] for g in p["base"].get("guards", ())} \
            | ({self.skill["unit"], *(c["effect"]["unit"] for c in self.skill["casts"])} if self.skill else set())
        self.spare = [u for u in SPARE_POOL if u in self.ids and u not in busy]
        self.show_off = next((u for u in SHOW_OFF if u not in busy), None)

    def upgrades(self) -> list[int]:
        """명단이 쓰는 공격과 방어 업그레이드 번호."""
        return sorted({k["guns"]["ground"]["upgrade"] for k in self.kinds} | {k["armor_upgrade"] for k in self.kinds})

    def techs(self) -> list[int]:
        """명단이 원래 쓰는 기술 가운데 여는 것."""
        cast = {k["id"] for k in self.kinds} | {self.ids[u] for u in self.minions}
        return [n for n in range(44) if set(TECHS.get(n, ())) & cast and n not in SHUT_TECHS]

    def shop_buildings(self) -> dict[str, str]:
        """작업장에 놓을 건물 -> 보일 이름."""
        names, t = {}, self.plan
        for up in sorted({k["guns"]["ground"]["upgrade"] for k in self.kinds} | {ARMOR_AT[k["armor_upgrade"]] for k in self.kinds}):
            _, lab, annexes = LANES[up]
            names[lab] = t["names"]["weapon_shop"]
            if t["upgrade"]["levels"] > 1:
                for a in annexes:
                    names.setdefault(a, t["names"]["annex"])
            elif "Protoss Pylon" in annexes:
                names.setdefault("Protoss Pylon", t["names"]["annex"])
        if self.skill:
            names[self.skill["building"]] = fill(self.skill["building_name"], self.values() | self.skill_words())
            names.setdefault(PYLON, t["names"]["annex"])
        return names

    # --- 글에 넣는 값 ---

    def values(self) -> dict:
        p, n = self.plan, self.plan["names"]
        v = {"noun": p["noun"], "currency": p["currency"], "gold": p["gold"], "start": p["start"]["draw"],
             "players": "1" if p["players"] == 1 else f"1~{p['players']}", "goals": len(self.regions),
             "draw_price": p["prices"]["draw"], "jump_price": p["prices"]["jump"], "gift": p["prices"]["gift"],
             "bulk_gold": (p["bank"].get("bulk") or [p["bank"]["gold"]])[0], "bulk_ore": (p["bank"].get("bulk") or [0, p["bank"]["ore"]])[1],
             "bank_gold": p["bank"]["gold"], "bank_ore": p["bank"]["ore"]}
        return v | {k: n[k] for k in n}

    def say(self, text: str, **more) -> str:
        return fill(text, self.values() | more)

    def check_prices(self) -> None:
        """돈이나 골드가 드는 비콘은 이름에 값이 나와야 한다. 밟기 전에 눌러 보고 알 수 있게."""
        p, bad = self.plan, []
        need = {"pad_buy": [p["prices"]["draw"]], "pad_jump": [p["prices"]["jump"]], "pad_gift": [p["prices"]["gift"]],
                "pad_bank": [p["bank"]["gold"], p["bank"]["ore"], *(p["bank"].get("bulk") or [])]}
        for key, costs in need.items():
            name = self.say(p["names"][key])
            lack = [str(n) for n in costs if not re.search(rf"(?<!\d){n}(?!\d)", name)]
            if lack:
                bad.append(f"names.{key}: 이름에 값 {', '.join(lack)} 이 안 보입니다. 숫자를 적지 말고 {PRICE_WORDS[key]} 를 넣으세요. 지금: {name}")
        if bad:
            raise RecipeError("\n".join(bad))

    def text(self, key: str, **more) -> str:
        return self.say(self.plan["texts"][key], **more)

    def title_of(self, k: dict) -> str:
        return f"{self.plan['grades'][k['grade']].get('color', chr(92) + 'x02')}{'★' * k['stars']}"

    def prize(self, give: dict) -> str:
        """보상을 글로. 이름은 모두 설계에서 온다."""
        p, out = self.plan, []
        for key, name in (("draw", p["names"]["draw_ticket"]), ("rare", p["names"]["rare_ticket"])):
            if give.get(key):
                out.append(f"{name} x{give[key]}")
        for key, name in (("gold", p["gold"]), ("ore", p["currency"])):
            if give.get(key):
                out.append(f"{name} +{give[key]}")
        return ", ".join(out)


# --- 트리거 기술 ---

def trigger(owners, conditions, actions, once=False) -> str:
    who = ",".join(f'"{o}"' for o in ([owners] if isinstance(owners, str) else owners))
    if len(conditions) > 16 or len(actions) > 63:
        raise RecipeError(f"트리거 하나에 조건 {len(conditions)}, 액션 {len(actions)}개는 넣을 수 없습니다")
    body = list(actions) + ([] if once else ["Preserve Trigger()"])
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


ME = '"Current Player"'
HERE_ALL = '"Anywhere"'


class Script:
    """놀이의 규칙을 트리거로 옮긴다. 값과 자리와 글은 모두 설계에서 받는다."""

    def __init__(self, design: Design):
        self.d, self.p = design, design.plan
        self.people = [f"Player {i}" for i in range(1, design.people + 1)]
        self.pool_id = {name: i + 1 for i, name in enumerate(design.pools)}
        self.skilled = [k for k in design.kinds if k["skill"].get("type") in ("summon", "shield", "energy")]
        self.nests = [(i, n, nest) for i, r in enumerate(design.regions, 1) for n, nest in enumerate(r.get("nests", ()), 1)]
        shared = [*SHARED, *(BOSS_SHARED if design.boss else ()), *(f"skill{k['index']}" for k in self.skilled), *(f"nest{i}_{n}" for i, n, _ in self.nests)]
        own = OWN + (SKILL_OWN if design.skill else ())
        if max(len(own), len(shared)) > len(design.spare):
            raise RecipeError(f"변수로 쓸 유닛이 모자랍니다. 능력이나 소굴을 {len(shared) - len(design.spare)}개 줄이세요")
        # 사람 칸과 시스템 칸은 임자가 달라 같은 유닛 이름을 나눠 써도 섞이지 않는다
        self.own, self.shared = dict(zip(own, design.spare)), dict(zip(shared, design.spare))
        # 스위치 1~7 뽑기 눈, 8~10 순간이동, 그 뒤로 구역마다 끝남·매복 두 개
        n = len(design.regions)
        self.done = {i: 10 + i for i in range(1, n + 1)}
        self.sprung = {i: 10 + n + i for i in range(1, n + 1)}
        self.switches = 10 + 2 * n
        self.out: list[str] = []

    def mine(self, name, how, n):
        return f'Deaths({ME}, "{self.own[name]}", {how}, {n})'

    def let(self, name, how, n):
        return f'Set Deaths({ME}, "{self.own[name]}", {how}, {n})'

    def sys(self, name, how, n):
        return f'Deaths("{SYS}", "{self.shared[name]}", {how}, {n})'

    def put(self, name, how, n):
        return f'Set Deaths("{SYS}", "{self.shared[name]}", {how}, {n})'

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

    @staticmethod
    def on(unit, place, n=1, how="At least", who=ME):
        return f'Bring({who}, "{unit}", "{place}", {how}, {n})'

    @staticmethod
    def here(q, yes=True):
        """그 자리에 사람이 있는가. 사람은 처음부터 Map Revealer 와 작업장을 갖고, 빈자리와 나간 사람은 아무것도 없다."""
        return f'Command("{q}", "Any unit", {"At least, 1" if yes else "Exactly, 0"})'

    @staticmethod
    def rich(n, how="At least"):
        return f"Accumulate({ME}, {how}, {n}, ore)"

    @staticmethod
    def pay(n):
        return f"Set Resources({ME}, Subtract, {n}, ore)"

    def give(self, what: dict) -> list[str]:
        out = []
        for key in ("draw", "rare"):
            if what.get(key):
                out.append(f'Create Unit({ME}, "{self.p["tickets"][key]}", {what[key]}, "tickets")')
        if what.get("draw") or what.get("rare"):
            out.append('Minimap Ping("tickets")')
        if what.get("gold"):
            out.append(f'Set Score({ME}, Add, {what["gold"]}, Kills and razings)')
        if what.get("ore"):
            out.append(f'Set Resources({ME}, Add, {what["ore"]}, ore)')
        return out

    def build(self) -> str:
        for part in (self.opening, self.alive, self.revive, self.draw, self.merge, self.roll, self.bank, self.buy, self.gifts,
                     self.jump, self.skills, *([self.cast] if self.d.skill else []), self.rewards, self.stories, self.finish, self.keeper, self.war, self.extras):
            part()
        self.out += scmap.hyper_triggers(SYS)
        return scmap.TRIGGER_SEP.join(self.out)

    def extras(self):
        """사용자가 더 얹은 트리거. ${left} 는 변수 칸의 유닛, ${구역이름} 이나 ${캐릭터} 는 그 역할의 유닛으로 바뀐다."""
        table = {**self.own, **self.shared, **{k["name"]: k["unit"] for k in self.d.kinds},
                 **{role: f["unit"] for role, f in self.d.foes.items()},
                 **{f"done:{r['id']}": f"Switch {self.done[i]}" for i, r in enumerate(self.d.regions, 1)}}

        def swap(m):
            if m.group(1) not in table:
                raise RecipeError(f"더 얹는 트리거에 모르는 이름입니다: {m.group()}. 쓸 수 있는 것: {', '.join(table)}")
            return table[m.group(1)]
        for text in self.d.triggers:
            text = re.sub(r"(?m)^\s*//(?!-).*\n?", "", text)      # 설명 줄
            self.out += [part.strip() for part in re.split(r"(?m)^//-+//\s*$", re.sub(r"\$\{([^}]+)\}", swap, text))
                         if part.strip()]

    # --- 사람 ---

    def opening(self):
        p = self.p
        acts = []
        for name, n, value in self.d.eud:           # 옆 칸을 안 건드리게 그 칸의 바이트만 바꾼다
            base, size = EUD_AT[name]
            at = base + n * size
            shift = at % 4 * 8
            acts.append(f"Set Memory Masked({(at - at % 4 - 0x58A364) // 4}, Set To, {value << shift}, 0x{(256 ** size - 1) << shift:X})")
        for n in range(0, len(acts), 60):           # 트리거 하나에 동작은 64개까지다
            self.add(SYS, [], acts[n:n + 60], once=True)
        self.add(GUARD, [], [f'Set Alliance Status("{q}", Ally)' for q in self.people] + [f'Set Alliance Status("{SYS}", Enemy)'], once=True)
        self.add(SYS, [], [f'Set Alliance Status("{q}", Enemy)' for q in (*self.people, GUARD)], once=True)
        for q in self.people:
            self.add(q, [], [f'Set Alliance Status("{o}", Allied Victory)' for o in self.people if o != q]
                     + [f'Set Alliance Status("{GUARD}", Ally)', self.put("people", "Add", 1)]
                     + self.give(p["start"])
                     + [f'Set Mission Objectives("{quoted(self.d.say(p["objectives"]))}")',
                        f'Leader Board Points("{quoted(self.d.text("board"))}", Kills and razings)',
                        "Leaderboard Computer Players(disabled)", 'Center View("tickets")', self.show("intro")], once=True)
        if p.get("few"):                            # 사람이 적으면 뽑기권을 더 준다
            for crowd, people in self.by_people():
                n = p["few"]["draw"][people - 1]
                if n:
                    said = quoted(self.d.say(p["few"]["say"], n=n))
                    self.add(self.people, ["Elapsed Time(At least, 2)", crowd], [*self.give({"draw": n}), f'Display Text Message(Always Display, "{said}")'], once=True)
        self.add(self.people, [self.mine("news", "At least", 1)], [self.let("news", "Set To", 0)])
        self.add(self.people, [self.mine("hint", "At least", 1)], [self.let("hint", "Subtract", 1)])

    def alive(self):
        """싸울 캐릭터나 뽑기권이 있는가. 소환물은 치지 않는다."""
        self.add(self.people, [], [self.let("alive", "Set To", 0)])
        for unit in [k["unit"] for k in self.d.kinds] + sorted(set(self.p["tickets"].values())):
            self.add(self.people, [f'Command({ME}, "{unit}", At least, 1)'], [self.let("alive", "Set To", 1)])
        for var in ("req", "take", "sum"):
            self.add(self.people, [self.mine(var, "At least", 1)], [self.let("alive", "Set To", 1)])

    def revive(self):
        gone = ["Elapsed Time(At least, 5)", self.mine("alive", "Exactly", 0)]
        self.add(self.people, [*gone, self.mine("used", "Exactly", 1)], [self.let("used", "Set To", 2), self.show("out")], once=True)
        self.add(self.people, [*gone, self.mine("used", "Exactly", 0)],
                 [self.let("used", "Set To", 1), self.let("alive", "Set To", 1), *self.give({"draw": 1}),
                  'Center View("tickets")', self.show("revive")], once=True)
        self.add(self.people, [self.mine("alive", "Exactly", 1)], [self.put("alive_all", "Set To", 1)])

    def draw(self):
        """뽑기권을 비콘에 올리면 사라지고 주사위를 던진다."""
        for pool in ("draw", "rare"):
            unit = self.p["tickets"][pool]
            self.add(self.people, [self.on(unit, "draw"), self.mine("req", "Exactly", 0)],
                     [f'Remove Unit At Location({ME}, "{unit}", 1, "draw")', self.let("req", "Set To", self.pool_id[pool])])

    def merge(self):
        """둘이 올라오면 둘 다 거두고, 별 합계로 주머니를 고른다. 하나만 올라오면 거두지 않고 알려 준다."""
        self.add(self.people, [], [self.let("pair", "Set To", 0)])
        for k in self.d.kinds:
            self.add(self.people, [self.on(k["unit"], "merge", 2)], [self.let("pair", "Add", 2)])
            self.add(self.people, [self.on(k["unit"], "merge", 1, "Exactly")], [self.let("pair", "Add", 1)])
        idle = [self.mine(v, "Exactly", 0) for v in ("req", "take", "sum")]
        self.add(self.people, [self.mine("pair", "Exactly", 1), self.mine("hint", "Exactly", 0), *idle],
                 [self.show("merge_hint"), self.let("hint", "Set To", 8 * TICKS)])
        self.add(self.people, [self.mine("pair", "At least", 2), *idle], [self.let("take", "Set To", 2)])
        for k in self.d.kinds:
            self.add(self.people, [self.mine("take", "At least", 1), self.on(k["unit"], "merge")],
                     [f'Remove Unit At Location({ME}, "{k["unit"]}", 1, "merge")', self.let("take", "Subtract", 1),
                      self.let("sum", "Add", k["stars"])])
        for total in range(2, 2 * self.d.stars + 1):
            self.add(self.people, [self.mine("take", "Exactly", 0), self.mine("sum", "Exactly", total)],
                     [self.let("sum", "Set To", 0), self.let("req", "Set To", self.pool_id[f"merge{total}"])])

    def roll(self):
        asked = self.mine("req", "At least", 1)
        self.add(self.people, [asked], [self.let("roll", "Set To", 0), self.let("stall", "Add", 1)]
                 + [self.turn(n, "randomize") for n in range(1, 8)])
        for n in range(1, 8):
            self.add(self.people, [asked, self.switch(n)], [self.let("roll", "Add", 1 << (n - 1))])
        big = max(3, self.d.stars - 1)
        for pool, rows in self.d.pools.items():
            for who, lo, hi, win in rows:
                hit = [self.mine("req", "Exactly", self.pool_id[pool]), self.mine("roll", "At least", lo), self.mine("roll", "At most", hi)]
                said = [] if win is None else [self.show("win_merge" if win else "lose_merge")]
                end = [self.let("req", "Set To", 0), self.let("stall", "Set To", 0)]
                if "give" in who:
                    self.add(self.people, hit, [*said, *self.give({who["give"]: who["n"]}), 'Center View("tickets")',
                             self.show("gift", ticket=self.p["names"][who["give"] + "_ticket"], n=who["n"]), *end])
                    continue
                acts = list(said)
                if who["stars"] >= big:
                    if self.d.show_off:
                        acts += [f'Create Unit({ME}, "{self.d.show_off}", {who["stars"] - big + 1}, "arrive")',
                                 f'Kill Unit({ME}, "{self.d.show_off}")']
                    acts.append(self.let("news", "Set To", who["index"] + 1))
                acts += [f'Create Unit({ME}, "{who["unit"]}", 1, "arrive")', 'Center View("arrive")', 'Minimap Ping("arrive")',
                         self.show("got", stars=self.d.title_of(who), name=who["name"], lane=self.p["lanes"][who["lane"]],
                                   note=self.d.say(who["note"])), *end]
                if self.d.once(pool, who):
                    # 누가 이미 가진 캐릭터면 다시 던진다. 3초 넘게 안 나오면 겹쳐도 준다.
                    self.add(self.people, hit + [f'Command({ME}, "{who["unit"]}", Exactly, 0)', f'Command("Allies", "{who["unit"]}", Exactly, 0)'], acts)
                    hit = hit + [self.mine("stall", "At least", 3 * TICKS)]
                self.add(self.people, hit, acts)
        for n, q in enumerate(self.people, 1):
            others = [o for o in self.people if o != q]
            for k in self.d.kinds:
                if k["stars"] >= big and others:
                    # 나간 사람의 칸은 아무도 못 지운다. 안 보면 같은 글이 끝없이 나온다
                    self.add(others, [f'Deaths("{q}", "{self.own["news"]}", Exactly, {k["index"] + 1})', self.here(q)],
                             [self.show("news", seat=n, stars=self.d.title_of(k), name=k["name"])])

    def bank(self):
        """적을 잡아 모은 골드(점수)를 기지에서 미네랄로 바꾼다."""
        b = self.p["bank"]
        greedy = next((k for k in self.d.kinds if k["skill"].get("type") == "greed"), None)
        rows = [(b["gold"], b["ore"])] + ([tuple(b["bulk"])] if b.get("bulk") else [])
        for gold, ore in sorted(rows, reverse=True):
            for have, much in ((None, ore),) if not greedy else (("Exactly, 0", ore), ("At least, 1", ore * greedy["skill"]["percent"] // 100)):
                self.add(self.people, [self.on("Men", "bank"), f"Score({ME}, Kills and razings, At least, {gold})"]
                         + ([f'Command({ME}, "{greedy["unit"]}", {have})'] if have else []),
                         [f"Set Score({ME}, Subtract, {gold}, Kills and razings)", f"Set Resources({ME}, Add, {much}, ore)",
                          self.let("hint", "Set To", 4 * TICKS)])
        self.add(self.people, [self.on("Men", "bank"), f"Score({ME}, Kills and razings, At most, {b['gold'] - 1})",
                               self.mine("hint", "Exactly", 0)], [self.show("bank_poor"), self.let("hint", "Set To", 8 * TICKS)])

    def aside(self, pad):
        return f'Move Unit({ME}, "Men", All, "{pad}", "aside")'

    def buy(self):
        price = self.p["prices"]["draw"]
        self.add(self.people, [self.on("Men", "buy"), self.rich(price - 1, "At most"), self.mine("hint", "Exactly", 0)],
                 [self.show("buy_poor", price=price), self.let("hint", "Set To", 6 * TICKS)])
        self.add(self.people, [self.on("Men", "buy"), self.rich(price)],
                 [self.pay(price), *self.give({"draw": 1}), self.aside("buy"), 'Center View("tickets")', self.show("buy_done", price=price),
                  self.let("hint", "Set To", 4 * TICKS)])

    def gifts(self):
        n = self.p["prices"]["gift"]
        for to, q in enumerate(self.people, 1):
            others = [o for o in self.people if o != q]
            if others:                              # 빈자리나 나간 사람에게 주면 돈만 사라진다
                self.add(others, [self.on("Men", f"gift{to}"), self.here(q, False)], [self.aside(f"gift{to}"), self.show("gift_empty", seat=to)])
                self.add(others, [self.on("Men", f"gift{to}"), self.rich(n)],
                         [self.pay(n), f'Set Resources("{q}", Add, {n}, ore)', self.aside(f"gift{to}"),
                          self.show("gift_done", seat=to, amount=n)])

    def jump(self):
        price = self.p["prices"]["jump"]
        spots = [(i, r) for i, r in enumerate(self.d.regions, 1) if r.get("jump")]
        self.add(self.people, [self.on("Men", "jump"), self.rich(price - 1, "At most"), self.mine("hint", "Exactly", 0)],
                 [self.show("jump_poor", price=price), self.let("hint", "Set To", 6 * TICKS)])
        for dice in range(8):
            i, r = spots[dice % len(spots)]
            self.add(self.people, [self.on("Men", "jump"), self.rich(price)]
                     + [self.switch(8 + b, "set" if dice >> b & 1 else "not set") for b in range(3)],
                     [self.pay(price), f'Move Unit({ME}, "Men", 1, "jump", "jump{i}")', f'Center View("jump{i}")',
                      self.show("jump_done", region=r["name"])])
        for i, r in enumerate(self.d.regions, 1):
            if r.get("home"):
                self.add(self.people, [self.on("Men", f"home{i}")],
                         [f'Move Unit({ME}, "Men", All, "home{i}", "arrive")', 'Center View("arrive")'])
        self.add(self.people, [self.sys("heal", "Exactly", 1)],
                 [f'Modify Unit {what} Points({ME}, "Men", 100, 0, "heal")' for what in ("Hit", "Shield")])

    def skills(self):
        """캐릭터마다 저절로 도는 능력. 기지 안에서는 쉰다."""
        for k in self.skilled:
            s = k["skill"]
            when = [self.sys(f"skill{k['index']}", "Exactly", 1), f'Command({ME}, "{k["unit"]}", At least, 1)',
                    self.on(k["unit"], "camp", 0, "Exactly")]
            if s["type"] == "shield":
                self.add(self.people, when[:2], [f'Modify Unit Shield Points({ME}, "{k["unit"]}", 100, 0, {HERE_ALL})'])
            elif s["type"] == "energy":
                self.add(self.people, when[:2], [f'Modify Unit Energy({ME}, "{k["unit"]}", {s["percent"]}, 0, {HERE_ALL})'])
            else:
                self.add(self.people, when + [f'Command({ME}, "{s["unit"]}", At most, {s["cap"] - s["count"]})'],
                         [f'Move Location({ME}, "{k["unit"]}", {HERE_ALL}, "near")',
                          f'Create Unit({ME}, "{s["unit"]}", {s["count"]}, "near")'])

    # --- 선택 항목 ---

    def cast(self):
        """스킬 버튼. 뽑힌 유닛은 바로 거두고, 못 쓰면 돈을 돌려주며 까닭을 알린다.

        cast: 0 쉼, 1 눌렀음, 2 스킬 캐릭터가 있음, 3부터 그 차례의 스킬이 나감. cool: 다시 쓸 때까지 남은 바퀴.
        트리거로 죽은 적은 점수를 주지 않으므로 스킬로 잡으면 골드가 안 나온다.
        """
        s, words = self.d.skill, self.d.skill_words()
        say = lambda text, **more: f'Display Text Message(Always Display, "{quoted(self.d.say(text, **words, **more))}")'
        holds = lambda c: f'Command({ME}, "{c["kind"]["unit"]}", At least, 1)'
        back = [f"Set Resources({ME}, Add, {s['price']}, ore)", self.let("cast", "Set To", 0)]
        for c in s["casts"]:
            self.add(self.people, [holds(c)], [say(s["texts"]["learn"], name=c["character"], skill=c["name"])], once=True)
            self.add(self.people, [self.mine("cool", "Exactly", 1), holds(c)], [self.let("cool", "Set To", 0), say(s["texts"]["ready"])])
        self.add(self.people, [self.mine("cool", "At least", 1)], [self.let("cool", "Subtract", 1)])
        self.add(self.people, [f'Command({ME}, "{s["unit"]}", At least, 1)'], [f'Remove Unit({ME}, "{s["unit"]}")', self.let("cast", "Set To", 1)])
        self.add(self.people, [self.mine("cast", "Exactly", 1), self.mine("cool", "At least", 1)], [*back, say(s["texts"]["cool"])])
        for c in s["casts"]:
            self.add(self.people, [self.mine("cast", "Exactly", 1), holds(c)], [self.let("cast", "Set To", 2)])
        self.add(self.people, [self.mine("cast", "Exactly", 1)], [*back, say(s["texts"]["none"])])
        for i, c in enumerate(s["casts"], 1):
            held, place = [self.mine("cast", "Exactly", 2), holds(c)], f"cast{i}"
            self.add(self.people, held, [f'Move Location({ME}, "{c["kind"]["unit"]}", {HERE_ALL}, "{place}")'])
            for role in c["kills"]:
                self.add(self.people, held + [self.on(self.d.foes[role]["unit"], place, who=f'"{SYS}"')], [self.let("cast", "Set To", 2 + i)])
            fx = c["effect"]
            self.add(self.people, [self.mine("cast", "Exactly", 2 + i)],
                     [f'Create Unit({ME}, "{fx["unit"]}", {fx["count"]}, "{place}")', f'Kill Unit({ME}, "{fx["unit"]}")']
                     + [f'Kill Unit At Location("{SYS}", "{self.d.foes[role]["unit"]}", {n}, "{place}")' for role, n in c["kills"].items()]
                     + [self.let("cast", "Set To", 0), self.let("cool", "Set To", s["cooldown"] * TICKS), say(c["say"], name=c["character"], skill=c["name"])])
        self.add(self.people, [self.mine("cast", "Exactly", 2)], [*back, say(s["texts"]["empty"])])

    def rewards(self):
        for r in self.p["rewards"]:
            (how, what), = r["when"].items()
            test = {"kills": lambda: f'Kill({ME}, "{self.d.foes[what[0]]["unit"]}", At least, {what[1]})',
                    "all_kills": lambda: f'Kill({ME}, "Men", At least, {what})',
                    "gold": lambda: f"Score({ME}, Kills and razings, At least, {what})", "ore": lambda: self.rich(what)}[how]()
            self.add(self.people, ["Elapsed Time(At least, 5)", test],
                     [*self.give(r["give"]), self.show("reward", why=self.d.say(r["why"]), prize=self.d.prize(r["give"]))], once=True)

    def stories(self):
        """매복과 구역 끝. 스위치가 켜지면 사람마다 한 번씩 보인다."""
        for i, r in enumerate(self.d.regions, 1):
            if r.get("ambush"):
                self.add(self.people, [self.on("Men", f"amb{i}"), self.switch(self.sprung[i], "not set")], [self.turn(self.sprung[i])])
                self.add(self.people, [self.switch(self.sprung[i])],
                         [self.show("ambush", region=r["name"]), f'Minimap Ping("from{i}")'], once=True)
            bonus = r.get("bonus", {})
            self.add(self.people, [self.switch(self.done[i])],
                     [self.show("clear", region=r["name"], target=self.p["names"][r["target"]["role"]], bonus=self.d.prize(bonus)),
                      *self.give(bonus)], once=True)
        for n in range(len(self.d.regions) - 1, 0, -1):
            self.add(self.people, ["Elapsed Time(At least, 5)", self.sys("left", "Exactly", n)], [self.show("left", left=n)], once=True)

    def finish(self):
        self.add(self.people, ["Elapsed Time(At least, 5)", self.sys("left", "Exactly", 0)], [self.show("win"), "Victory()"], once=True)
        self.add(self.people, [self.sys("lost", "At least", 3 * TICKS)], [self.show("lose"), "Defeat()"], once=True)

    # --- 여기부터 Player 8. 사람 트리거가 모두 돈 다음에 돈다 ---

    def keeper(self):
        self.add(SYS, [], [self.put("left", "Set To", len(self.d.regions))], once=True)
        self.add(SYS, [], [self.turn(n, "randomize") for n in (8, 9, 10)])
        beats = [("heal", 2)] + [(f"skill{k['index']}", k["skill"]["every"]) for k in self.skilled]
        for name, seconds in beats:
            self.add(SYS, [], [self.put(name, "Add", 1)])
            self.add(SYS, [self.sys(name, "At least", round(seconds * TICKS) + 1)], [self.put(name, "Set To", 1)])
        self.add(SYS, ["Elapsed Time(At least, 10)", self.sys("alive_all", "Exactly", 0)], [self.put("lost", "Add", 1)])
        self.add(SYS, [self.sys("alive_all", "At least", 1)], [self.put("lost", "Set To", 0)])
        self.add(SYS, [], [self.put("alive_all", "Set To", 0)])

    def by_people(self):
        return [(self.sys("people", "Exactly", n), n) for n in range(1, len(self.people) + 1)]

    def make(self, unit, n, place):
        return f'Create Unit("{SYS}", "{unit}", {n}, "{place}")'

    def war(self):
        """적진: 사람 수에 맞춘 적의 수, 소굴, 매복, 구역 끝. 적의 체력은 깎지 않는다."""
        for crowd, people in self.by_people():      # 무리는 정원에 맞춰 세워 두고, 사람이 적으면 시작하자마자 덜어 낸다
            less = [f'Remove Unit At Location("{SYS}", "{self.d.foes[m]["unit"]}", {k - self.d.share(k, people)}, "mobs{i}_{n}")'
                    for i, r in enumerate(self.d.regions, 1) for n, g in enumerate(r["groups"], 1)
                    for m, k in g["mobs"].items() if k > self.d.share(k, people)]
            for at in range(0, len(less), 60):
                self.add(SYS, ["Elapsed Time(At least, 2)", crowd], less[at:at + 60], once=True)
        for i, n, nest in self.nests:
            clock, mob = f"nest{i}_{n}", self.d.foes[nest["mob"]]["unit"]
            stands = self.on(self.d.foes[nest["role"]]["unit"], clock, who=f'"{SYS}"')
            self.add(SYS, [stands, "Elapsed Time(At least, 5)"], [self.put(clock, "Add", 1)])
            for crowd, people in self.by_people():
                count, cap = self.d.brood(nest["count"], people), self.d.brood(nest["cap"], people)
                self.add(SYS, [stands, crowd, self.sys(clock, "At least", round(nest["every"] * TICKS)),
                               f'Command("{SYS}", "{mob}", At most, {max(0, cap - count)})'],
                         [self.put(clock, "Set To", 0), self.make(mob, count, f"out{i}_{n}")]
                         + ([f'Order("{SYS}", "{mob}", "out{i}_{n}", "front", attack)'] if nest.get("march") else []))
        for i, r in enumerate(self.d.regions, 1):
            if r.get("ambush"):
                for crowd, people in self.by_people():
                    acts = [self.make(self.d.foes[m]["unit"], self.d.share(n, people), f"from{i}") for m, n in r["ambush"]["mobs"].items()]
                    self.add(SYS, [self.switch(self.sprung[i]), crowd],
                             acts + [f'Order("{SYS}", "Men", "from{i}", "amb{i}", attack)'], once=True)
            foe = self.d.foes[r["target"]["role"]]
            fallen = [self.on(foe["unit"], f"goal{i}", 0, "Exactly", f'"{SYS}"') if foe["still"] else f'Command("{SYS}", "{foe["unit"]}", Exactly, 0)']
            if self.d.boss and i == len(self.d.regions):
                fallen += [f'Command("{SYS}", "{b["unit"]}", Exactly, 0)' for b in self.d.boss["bodies"]]
                self.duel(f"goal{i}")
            self.add(SYS, ["Elapsed Time(At least, 5)", *fallen], [self.turn(self.done[i]), self.put("left", "Subtract", 1)], once=True)


    def duel(self, goal):
        """마지막 보스. 사람 수를 센 다음 맞는 보스를 하나 내보내고, 사람이 곁에 오면 부하를 부른다."""
        call = self.d.boss["call"]
        mob = self.d.foes[call["mob"]]["unit"]
        for crowd, n in self.by_people():
            unit, count, cap = self.d.body(n)["unit"], call["count"][n - 1], call["cap"][n - 1]
            self.add(SYS, ["Elapsed Time(At least, 3)", crowd], [f'Create Unit("{SYS}", "{unit}", 1, "{goal}")'], once=True)
            self.add(SYS, [crowd, f'Command("{SYS}", "{unit}", At least, 1)', self.sys("clock", "At least", round(call["every"] * TICKS)),
                           self.on(mob, "duel", cap - count, "At most", f'"{SYS}"')],
                     [self.put("clock", "Set To", 0), self.put("called", "Set To", 2), self.make(mob, count, goal),
                      f'Order("{SYS}", "{mob}", "{goal}", "prey", attack)'])
        names = self.p["names"]
        self.add(self.people, [self.on("Men", "duel")], [f'Move Location({ME}, "Men", "duel", "prey")', self.put("duel", "Set To", 1)])
        said = quoted(self.d.say(call["say"], mob=names[call["mob"]], boss=names[self.d.boss["role"]]))
        self.add(self.people, [self.sys("called", "Exactly", 1)], [f'Display Text Message(Always Display, "{said}")'])
        self.add(SYS, [self.sys("called", "At least", 1)], [self.put("called", "Subtract", 1)])
        self.add(SYS, [self.sys("duel", "Exactly", 1)], [self.put("clock", "Add", 1), self.put("duel", "Set To", 0)])


def briefing(design: Design) -> str:
    who = 'Briefing("All players"){\n'
    best = max(design.kinds, key=lambda k: k["stars"])
    body = f'\tShow Portrait("{best["unit"]}", 0);\n'
    for line in design.plan["briefing"]:
        line = quoted(design.say(line))
        ms = 2500 + 90 * len(line)
        body += f'\tText Message("{line}", {ms});\n\tWait({ms + 400});\n'
    goal = quoted(design.say(design.plan["objectives"]))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + body + "}"])


# --- 놓기 ---

class Placer:
    """유닛을 어디에 세울지 정한다. 자리가 모자라면 겹쳐 놓지 않고 알려 준다."""

    def __init__(self, design: Design, field: ground.Field):
        self.d, self.field, self.rows, self.taken = design, field, [], set()

    @staticmethod
    def tiles(x, y, w, h) -> set:
        return {(i, j) for i in range(x * 4, (x + w) * 4) for j in range(y * 4, (y + h) * 4)}

    def put(self, unit, x, y, owner, invincible=False, fixed=False):
        """x, y 는 타일(소수)이고 유닛의 가운데다."""
        row = self.d.stats[self.d.ids[unit]]
        if row["staredit_group"] & 0x10 or "Beacon" in unit:       # 건물은 타일 줄에 맞춘다
            w, h = row["place_w"], row["place_h"]
            left, top = round(x - w / 2), round(y - h / 2)
            if "Beacon" not in unit:                # 못 짓는 땅이면 가까운 데로 옮긴다
                spots = sorted((i * i + j * j, left + i, top + j) for i in range(-3, 4) for j in range(-3, 4)
                               if self.field.buildable(left + i, top + j, w, h) and not self.taken & self.tiles(left + i, top + j, w, h))
                if not spots or fixed and spots[0][0]:
                    raise RecipeError(f"{unit}({left}, {top}): 건물이 설 수 없는 땅입니다. 둘레를 한 지형으로 넓게 칠하거나 자리를 옮기세요 (Rocky Ground 처럼 못 짓는 지형도 있습니다)")
                left, top = spots[0][1:]
            x, y = left + w / 2, top + h / 2
            self.taken |= self.tiles(left, top, w, h)
        self.rows.append((self.d.ids[unit], round(x * 32), round(y * 32), owner, invincible))

    def crowd(self, name, unit, n, at, owner=8):
        """at 둘레에 n 마리를 촘촘히 세운다."""
        row = self.d.stats[self.d.ids[unit]]
        r = body_radius(row["size"], row["place_w"])
        cx, cy, left, reach = at[0] * 4, at[1] * 4, n, 4 * (3 + math.ceil(math.sqrt(n) * r / 2.2))
        spots = sorted(((i * i + j * j, cx + i, cy + j) for i in range(-reach, reach + 1) for j in range(-reach, reach + 1)))
        for _, x, y in spots:
            if not left:
                return
            body = {(i, j) for i in range(x - r, x + r + 1) for j in range(y - r, y + r + 1)}
            if body & self.taken or not row["flyer"] and not self.field.open(x, y):
                continue
            self.taken |= body
            self.put(unit, x / 4, y / 4, owner)
            left -= 1
        raise RecipeError(f"{name}: {unit} {n}마리를 세울 땅이 모자랍니다({left}마리 남음). 자리를 넓은 곳으로 옮기거나 수를 줄이세요")

    def everything(self) -> list[tuple]:
        d, p = self.d, self.d.plan
        places = p["base"]["places"]
        mid = lambda box: (box[0] + box[2] / 2, box[1] + box[3] / 2)
        x, y = mid(places["arrive"])
        for q in range(1, d.people + 1):
            self.put("Start Location", x - 3 + q, y, q)
        self.put("Start Location", x, y + 1, 7)
        self.put("Start Location", *d.regions[-1]["target"]["at"], 8)
        for name in ("draw", "merge", "bank", "buy", "jump"):
            self.put(PADS[name], *mid(places[name]), 12)
        hx, hy = mid(places["heal"])
        self.put(HEALER, places["heal"][0] - .5, hy, 12, True)
        for q in range(1, d.people + 1):
            if d.people > 1:
                gx, gy = mid(places[f"gift{q}"])
                self.put(GIFT_FLAG, gx, gy, q, True)
        for g in p["base"].get("guards", ()):
            self.put(g["unit"], *g["at"], 7, True)
        self.shops()
        for name in ("camp", "tickets"):
            bx, by, w, h = places[name]
            for q in range(1, d.people + 1):
                for i in range(7, w + 7, 14):
                    for j in range(7, h + 7, 14):
                        self.put("Map Revealer", bx + min(i, w - 1), by + min(j, h - 1), q)
        for r in d.regions:
            foe, at = d.foes[r["target"]["role"]], r["target"]["at"]
            self.put(foe["unit"], *at, 8) if foe["still"] else self.crowd(r["id"], foe["unit"], 1, at)
            if d.boss and r is d.regions[-1]:           # 자리가 있는지만 보고 비워 둔다. 트리거가 사람 수에 맞는 보스를 내보낸다
                self.rows.pop()
            for nest in r.get("nests", ()):
                self.put(d.foes[nest["role"]]["unit"], *nest["at"], 8)
            if r.get("home"):
                self.put(PADS["home"], r["home"][0] + .5, r["home"][1] + .5, 12)
            for n, g in enumerate(r["groups"], 1):
                still = [(m, k) for m, k in g["mobs"].items() if d.foes[m]["still"]]
                spot = 0
                for m, k in still:                  # 건물은 무리 가운데에 둥글게
                    for _ in range(k):
                        turn = 2.4 * spot
                        dist = 0 if spot == 0 else 1.6 * math.sqrt(spot) + 1
                        self.put(d.foes[m]["unit"], g["at"][0] + dist * math.cos(turn), g["at"][1] + dist * math.sin(turn), 8)
                        spot += 1
                for m, k in g["mobs"].items():
                    if not d.foes[m]["still"]:
                        self.crowd(f"{r['id']} 무리 {n}", d.foes[m]["unit"], k, g["at"])
        for u in d.units:
            self.put(u["unit"], u["x"] + .5, u["y"] + .5, u.get("owner", 12), u.get("invincible", True))
        return self.rows

    def shops(self):
        """사람마다 업그레이드 건물을 선반처럼 채운다. 걸어갈 일 없이 건물만 누른다."""
        d = self.d
        size = lambda b: (d.stats[d.ids[b]]["place_w"], d.stats[d.ids[b]]["place_h"])
        width, height = d.plan["base"]["shop_size"]
        spots, x, y, row = [], 0, 0, 0
        for b in sorted(d.shop_buildings(), key=lambda b: (-size(b)[1], b)):
            w, h = size(b)
            if x + w > width:
                x, y, row = 0, y + row, 0
            if y + h > height or w > width:
                raise RecipeError(f"업그레이드 건물이 작업장 한 칸({width}x{height})에 다 들어가지 않습니다. shop_size 를 키우거나 명단의 계열을 줄이세요")
            spots.append((b, x + w / 2, y + h / 2))
            x, row = x + w, max(row, h)
        for q, (x0, y0) in enumerate(d.plan["base"]["shops"][:d.people], 1):
            for b, cx, cy in spots:
                self.put(b, x0 + cx, y0 + cy, q, True, fixed=True)
                if d.skill and b == PYLON:          # 같은 자리에 겹친다
                    self.rows += [self.rows[-1]] * (PYLONS - 1)
        if d.skill:
            at = {b: (cx, cy) for b, cx, cy in spots}
            (hx, hy), (px, py) = at[d.skill["building"]], at[PYLON]
            if abs(hx - px) > POWER[0] or abs(hy - py) > POWER[1]:
                raise RecipeError(f"options.skill: {d.skill['building']} 이 파일런에서 멀어 전기가 안 들어옵니다. base.shop_size 의 너비를 바꿔 가까이 서게 하세요")


def edit_chk(cli, change) -> None:
    """CHK 를 꺼내 섹션 몇 개만 고쳐 다시 넣는다. change 가 건드리지 않은 바이트는 그대로다."""
    with tempfile.TemporaryDirectory() as tmp:
        chk, out = os.path.join(tmp, "map.chk"), os.path.join(tmp, "map.scx")
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            data = f.read()
        parts, pos = [], 0
        while pos + 8 <= len(data):
            size = struct.unpack_from("<i", data, pos + 4)[0]
            parts.append([data[pos:pos + 4], bytearray(data[pos + 8:pos + 8 + size])])
            pos += 8 + size
        change({name: body for name, body in parts})
        with open(chk, "wb") as f:
            f.write(b"".join(name + struct.pack("<i", len(body)) + bytes(body) for name, body in parts))
        cli.run("roundtrip", chk, out)
        shutil.copyfile(out, cli.path)


GUNS_AT = 228 * (1 + 4 + 2 + 1 + 2 + 2 + 2 + 2)       # UNIx 에서 무기 피해가 시작하는 곳


def numbers(design: Design) -> list[dict]:
    """설계가 정한 수치를 역할마다 한 줄로. 맵에 쓸 때도, 저장한 맵과 견줄 때도 이 목록을 본다."""
    rows = []

    def add(who, unit, label, hp, shield=0, armor=0, guns=()):
        rows.append({"who": who, "unit": unit, "label": label, "hp": hp, "shield": shield, "armor": armor, "guns": list(guns)})
        if unit in TWINS:                       # 시즈 모드: 체력은 같고, 피해는 원래 두 무기의 비율대로
            twin, (weapon, damage, bonus) = TWINS[unit], rows[-1]["guns"][0]
            base = lambda u: design.stats[design.stats[design.ids[u]]["subunit1"]]["ground_damage"]
            up = base(twin) / base(unit)
            add(who, twin, label, hp, shield, armor, [(design.guns(twin)["ground"]["weapon"], round(damage * up), round(bonus * up))])
    fire = lambda who: [(g["weapon"], g["damage"], g.get("bonus", 0)) for g in who["guns"].values()]
    for k in design.kinds:
        shield = round(k["hp"] * .4) if k["shielded"] else 0
        add(k["name"], k["unit"], f"{design.title_of(k)} {k['name']}", k["hp"] - shield, shield, k["armor"], fire(k))
    for unit, k in design.minions.items():
        s = k["skill"]
        add(f"{k['name']}의 소환물", unit, design.say(s["name"]), s["hp"], 0, s.get("armor", 0),
            [(g["weapon"], s["damage"], 0) for g in design.guns(unit).values()])
    for role, f in design.foes.items():
        add(f"enemies.{role}", f["unit"], design.plan["names"][role], f["hp"], 0, f["armor"], fire(f))
    for f in design.boss["bodies"] if design.boss else ():
        add(f"boss.fewer({f['upto']}인까지)", f["unit"], design.plan["names"][f["role"]], f["hp"], 0, f["armor"], fire(f))
    # 이름만 짓는 비콘·건물·뽑기권. 기본값을 꺼야 이름이 게임에 나오고, 끄면 원래 능력치도 함께 적어야 한다.
    def plain(who, unit, label=None, guns=()):
        s = design.stats[design.ids[unit]]
        if not any(row["unit"] == unit for row in rows):
            add(who, unit, label, max(1, s["hp"]), s["shields"], s["armor"], guns)
    names = design.plan["names"]
    for key, pad in PADS.items():
        plain(f"names.pad_{key}", pad, design.say(names["pad_" + key]))
    if design.people > 1:                       # 자리 임자 색의 깃발. 얼마를 보내는지 이름으로 보인다
        plain("names.pad_gift", GIFT_FLAG, design.say(names["pad_gift"]))
    plain("names.healer", HEALER, design.say(names["healer"]))
    for key in ("draw", "rare"):
        plain(f"tickets.{key}", design.plan["tickets"][key], names[key + "_ticket"])
    for unit, label in design.shop_buildings().items():
        plain("작업장", unit, design.say(label))
    if design.skill:
        s = design.skill
        plain("options.skill", s["unit"], fill(s["unit_name"], design.values() | design.skill_words()))
        rows[-1].update(price=s["price"], time=1)           # 누르면 바로 나온다. 재사용 시간은 트리거가 잰다
    for g in design.plan["base"].get("guards", ()):         # 이름은 원래 것을 두되, 기본값을 꺼야 피해가 확실히 바뀐다
        plain("base.guards", g["unit"], guns=[(gun["weapon"], g["damage"], 0) for gun in design.guns(g["unit"]).values()])
    return rows


def sections(cli) -> dict[bytes, bytes]:
    """저장한 맵의 CHK 섹션. 같은 이름이 여럿이면 게임처럼 마지막 것을 본다."""
    with tempfile.TemporaryDirectory() as tmp:
        cli.run("chk", cli.path, os.path.join(tmp, "map.chk"))
        with open(os.path.join(tmp, "map.chk"), "rb") as f:
            data = f.read()
    out, pos = {}, 0
    while pos + 8 <= len(data):
        size = struct.unpack_from("<i", data, pos + 4)[0]
        out[data[pos:pos + 4]] = data[pos + 8:pos + 8 + size]
        pos += 8 + size
    return out


def switches_told(text: str) -> list[tuple]:
    """트리거 글에 적은 스위치 번호. 트리거마다 (조건들, 액션들). 번호가 아닌 이름은 None 이다."""
    out = []
    for body in re.split(r"(?m)^\s*Trigger\s*\(", text)[1:]:
        found = re.findall(r'(?m)^\s*(Set )?Switch\(\s*"?(?:Switch )?([^",]*)', body)
        out.append(tuple([int(n) if n.strip().isdigit() else None for put, n in found if bool(put) == act] for act in (False, True)))
    return out


def switches_saved(trig: bytes) -> list[tuple]:
    """저장본의 스위치 번호. 저장본은 0부터 센다."""
    return [([trig[p + 16] + 1 for p in range(t, t + 320, 20) if trig[p + 15] == 11],
             [struct.unpack_from("<I", trig, p + 20)[0] + 1 for p in range(t + 320, t + 2368, 32) if trig[p + 26] == 13])
            for t in range(0, len(trig) - 2399, 2400)]


def eud_list(path: str) -> str:
    """맵의 EUD 를 모두 적은 글. 안 되거나 네 바이트에 안 맞는 자리가 있으면 멈춘다."""
    said = []
    for how in ("list", "check"):
        proc = subprocess.run([scmap.find_cli(), "eud", how, path], capture_output=True, stdin=subprocess.DEVNULL)
        said.append(proc.stdout.decode("utf-8", "replace"))
        if proc.returncode:
            raise CliError(f"eud {how}: " + (proc.stderr.decode("utf-8", "replace").strip() or said[-1]))
    return said[0]


def string(s: dict, n: int) -> str:
    """CHK 의 n 번째 글. STRx 는 4바이트, STR 은 2바이트 자리표를 쓴다."""
    wide = b"STRx" in s
    data, size, code = s[b"STRx" if wide else b"STR "], 4 if wide else 2, "<I" if wide else "<H"
    if not 0 < n <= struct.unpack_from(code, data)[0]:
        return ""
    at = struct.unpack_from(code, data, n * size)[0]
    text = data[at:data.index(b"\0", at)]
    try:
        return text.decode("utf-8")
    except UnicodeDecodeError:
        return text.decode("cp949", "replace")


def reread(cli, design: Design, placed: list[tuple]) -> list[str]:
    """저장한 맵을 다시 읽어 설계와 다른 수치를 모은다. 두 역할이 한 종류를 나눠 쓰면 여기서도 드러난다."""
    s, bad = sections(cli), []
    unix, up, pup = s[b"UNIx"], design.plan["upgrade"], s[b"PUPx"]

    def same(who, what, want, got):
        if want != got:
            bad.append(f"{who}: 설계의 {what} 은 {want} 인데 맵에는 {got} 입니다. 같은 종류의 유닛이나 무기를 두 곳에서 쓰는지 보세요")
    for row in numbers(design):
        n = design.ids[row["unit"]]
        same(row["who"], "체력", row["hp"] * 256, struct.unpack_from("<I", unix, 228 + n * 4)[0])
        same(row["who"], "실드", row["shield"], struct.unpack_from("<H", unix, 228 * 5 + n * 2)[0])
        same(row["who"], "방어", row["armor"], unix[228 * 7 + n])
        if unix[n]:
            bad.append(f"{row['who']}: {row['unit']} 의 기본값 사용이 켜져 있어 게임에는 원래 이름과 능력치가 나옵니다")
        if row["label"]:
            same(row["who"], "이름", raw(row["label"]), string(s, struct.unpack_from("<H", unix, 228 * 14 + n * 2)[0]))
    for n in range(228):
        if unix[n] and struct.unpack_from("<H", unix, 228 * 14 + n * 2)[0]:
            bad.append(f"{design.stats[n]['name']}: 이름을 지었는데 기본값 사용이 켜져 있어 게임에는 원래 이름이 나옵니다")
    for row in numbers(design):
        for weapon, damage, bonus in row["guns"]:
            same(row["who"], "피해", damage, struct.unpack_from("<H", unix, GUNS_AT + weapon * 2)[0])
            same(row["who"], "추가 피해", bonus, struct.unpack_from("<H", unix, GUNS_AT + (130 + weapon) * 2)[0])
    if design.skill:
        n, puni = design.ids[design.skill["unit"]], s[b"PUNI"]
        same("options.skill", "price, gas", [design.skill["price"], 0], [struct.unpack_from("<H", unix, 228 * k + n * 2)[0] for k in (10, 12)])
        same("options.skill", "버튼", [228 * q + n for q in range(design.people)], [i for i in range(228 * 13) if puni[i]])
    for n in design.upgrades():
        cost = [struct.unpack_from("<H", s[b"UPGx"], 62 + (61 * i + n) * 2)[0] for i in (0, 1)]
        same(f"upgrade {n}", "price, step", [up["price"], up["step"]], cost)
        same(f"upgrade {n}", "seconds", round(up["seconds"] * 15), struct.unpack_from("<H", s[b"UPGx"], 62 + (61 * 4 + n) * 2)[0])
        same(f"upgrade {n}", "levels", up["levels"], pup[2 * 12 * 61 + n])
    got = [struct.unpack_from("<IHHHHHHBBBB", s[b"UNIT"], i) for i in range(0, len(s[b"UNIT"]), 36)]
    places = re.findall(r"0x([0-9A-Fa-f]{8}), SetTo, (\d+), 0x([0-9A-Fa-f]{8})\)", eud_list(cli.path))
    want = []
    for name, i, value in design.eud:
        at = EUD_AT[name][0] + i * EUD_AT[name][1]
        want.append((at - at % 4, value << at % 4 * 8, (256 ** EUD_AT[name][1] - 1) << at % 4 * 8))
    told, kept = switches_told(Script(design).build()), switches_saved(s[b"TRIG"])
    same("트리거", "수", len(told), len(kept))
    for i, pair in enumerate(zip(told, kept), 1):
        for kind, a, b in zip(("조건", "액션"), *pair):
            if len(a) != len(b) or any(x is not None and x != y for x, y in zip(a, b)):
                bad.append(f"트리거 {i}번째의 스위치 {kind}: 설계는 {a} 인데 맵에는 {b} 입니다. 구역 보상과 매복이 안 나옵니다. splash-cli 가 최신인지 보세요")
    same("options.eud_roles", "EUD 자리", sorted(want), sorted((int(a, 16), int(v), int(m, 16)) for a, v, m in places))
    same("유닛 배치", "수와 자리", sorted(r[:4] for r in placed), sorted((g[3], g[1], g[2], g[7] + 1) for g in got))
    # 사람이 갖는 크리터. 더 얹은 트리거가 만드는 것도 본다 (Create Unit 두 가지 가운데 Player 7·8 에게 주지 않는 것)
    pets = {g[3] for g in got if g[7] < 6}
    for t in range(0, len(s[b"TRIG"]) - 2399, 2400):
        for a in range(t + 320, t + 2368, 32):
            if s[b"TRIG"][a + 26] in (11, 44) and struct.unpack_from("<I", s[b"TRIG"], a + 16)[0] not in (6, 7):
                pets.add(struct.unpack_from("<H", s[b"TRIG"], a + 24)[0])
    for n in sorted(pets):
        if n in design.stats and design.stats[n]["ai_human_idle"] == WANDERS:
            bad.append(f"{design.stats[n]['name']}: 사람이 갖는 크리터는 저 혼자 돌아다니다 비콘을 밟습니다. 제자리에 서 있는 유닛으로 바꾸세요")
    return bad


def write_tables(cli, design: Design, rows: list[tuple]) -> None:
    """유닛 배치, 무기 피해, 생산 막기. CLI 로 하나씩 하면 오래 걸리거나 명령이 없는 것들이다."""
    guns = {weapon: (damage, bonus) for row in numbers(design) for weapon, damage, bonus in row["guns"]}

    def change(s):
        # UNIx: 유닛 228칸(기본값·체력·실드·방어·시간·미네랄·가스·이름) 뒤에 무기 130칸의 피해와 추가 피해
        at = GUNS_AT
        if len(s[b"UNIx"]) != at + 130 * 4 or len(s[b"PUNI"]) != 228 * 25:
            raise CliError("UNIx 나 PUNI 의 크기가 다릅니다")
        for weapon, (damage, bonus) in guns.items():
            struct.pack_into("<H", s[b"UNIx"], at + weapon * 2, damage)
            struct.pack_into("<H", s[b"UNIx"], at + (130 + weapon) * 2, bonus)
        s[b"PUNI"][:] = bytes(228 * 25)             # 아무도 아무것도 만들 수 없다. 이 놀이에는 생산이 없다
        if design.skill:                            # 스킬 버튼 하나만 연다
            for q in range(design.people):
                s[b"PUNI"][228 * q + design.ids[design.skill["unit"]]] = 1
        s[b"UNIT"][:] = b"".join(struct.pack("<IHHHHHHBBBBIHHII", n, x, y, uid, 0, 16 if still else 0, 63, owner - 1, 100, 100, 100,
                                             0, 0, 16 if still else 0, 0, 0)
                                 for n, (uid, x, y, owner, still) in enumerate(rows))
    edit_chk(cli, change)


def set_tables(cli, design: Design) -> None:
    """유닛 이름과 능력치, 업그레이드, 기술."""
    p = design.plan

    def unit(name, *args):
        cli.edit("unitdef", "set", cli.path, str(design.ids[name]), *map(str, args))

    for n in numbers(design):
        row = design.stats[design.ids[n["unit"]]]
        unit(n["unit"], "--default", "off", "--hp", n["hp"], "--shields", n["shield"], "--armor", n["armor"], "--build-time", n.get("time", row["build_time"]),
             "--minerals", n.get("price", row["minerals"]), "--gas", 0 if "price" in n else row["gas"], *(["--name", raw(n["label"])] if n["label"] else []))
    # 모든 무기를 원래 피해로 덮는다. 설계의 피해는 이 뒤에 write_tables 가 적는다. 차례를 바꾸면 피해가 사라진다.
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)

    up = p["upgrade"]
    cast, wanted, techs = {k["id"] for k in design.kinds} | {design.ids[u] for u in design.minions}, design.upgrades(), design.techs()
    for n in range(61):
        level = 1 if set(EXTRAS.get(n, ())) & cast else 0        # 속업·사업은 처음부터 되어 있다
        args = ["--start-level", level, "--max-level", level]
        if n in wanted:
            args = ["--default-costs", "off", "--minerals", up["price"], "--mineral-factor", up["step"], "--gas", 0, "--gas-factor", 0,
                    "--time", round(up["seconds"] * 15), "--time-factor", 0, "--start-level", 0, "--max-level", up["levels"]]
        cli.edit("upgrade", "set", cli.path, str(n), *map(str, args))
    for n in range(44):
        on = "all" if n in techs else "none"
        cli.edit("tech", "set", cli.path, str(n), "--available", on, "--researched", on, "--uses-default", "none")


def survey(design: Design, path: str) -> tuple:
    """땅을 그려 보고, 놀 수 없는 까닭을 모은다."""
    size, tileset = design.plan["map"]["size"], ground.TILESETS.index(design.plan["map"]["tileset"])
    cli = scmap.new_map(path, *size, tileset, terrain=design.plan["map"]["void"], melee=False)
    ground.paint(cli, design.plan)
    field = ground.Field(cli, design.plan)
    bad, far = ground.judge(field, design.plan)
    return cli, field, bad, far


def refuse(bad: list[str], kind="") -> None:
    if bad:
        raise RecipeError("이 설계로는 맵을 내보내지 않습니다.\n" + (f"[{kind}]\n" if kind else "") + "\n".join(f"  - {line}" for line in bad))


def build(out: str | None, design: Design, games: int = 16, keep: str | None = None) -> dict:
    """설계를 재고, 통과하면 맵을 만든다. out 이 없으면 재기만 한다. games 가 0 이면 모의를 건너뛴다(검사용).

    keep 을 주면 거절할 때 땅과 유닛만 있는 맵을 그 이름으로 남긴다. 눈으로 보고 고치라는 것이지 놀 수 있는 맵이 아니다.
    """
    if out and not out.lower().endswith(".scx"):
        raise RecipeError("브루드워 맵이라 출력은 .scx 여야 합니다")
    p, n = design.plan, design.people
    text = Script(design).build()
    with tempfile.TemporaryDirectory() as folder:
        tmp = os.path.join(folder, "map.scx")
        cli, field, land, far = survey(design, tmp)
        placer, seats, report, hard = Placer(design, field), [], [], []
        try:
            placer.everything()
        except RecipeError as e:
            seats = str(e).split("\n")
        rows = placer.rows
        if games and len(far) == len(design.regions):       # 못 가는 곳이 있으면 모의가 뜻이 없다
            report, hard = balance.verdict(design, far, games)
        for line in report:
            print("  " + line)
        if land or seats or hard:
            if keep:
                write_tables(cli, design, rows)
                cli.set_map_name("REJECTED - DO NOT PLAY", "REJECTED - DO NOT PLAY")
                shutil.copyfile(tmp, keep)
            raise RecipeError("이 설계로는 맵을 내보내지 않습니다." + "".join(
                f"\n[{kind}]\n" + "\n".join(f"  - {line}" for line in lines)
                for kind, lines in (("땅: map, ground, base, regions 의 자리", land), ("유닛 자리: regions, base", seats),
                                    ("난이도: grades, enemies, mob_percent, 돈", hard)) if lines)
                              + (f"\n눈으로 볼 맵을 남겼습니다(놀 수 없음): {keep}" if keep else ""))
        if not out:
            return far
        about = design.say(p["description"]) + ("\n" + design.say(p["options"]["eud_roles"]["notice"]) if design.eud else "")
        cli.set_map_name(raw(design.say(p["title"])), raw(about))
        scmap.setup_usemap_players(cli, n, [7, 8], "terran", "zerg")
        cli.edit("player", "set", tmp, "7", "--race", "terran", "--slot", "computer", "--force", "1")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(f), "--name", raw(design.say(p["forces"][key])))
        for name, (x, y, w, h) in design.locations().items():
            cli.edit("location", "add", tmp, *(str(v * 32) for v in (x, y, x + w, y + h)), "--name", name)
        set_tables(cli, design)
        write_tables(cli, design, rows)
        cli.apply_triggers(text)
        cli.apply_briefing(briefing(design))
        refuse(reread(cli, design, rows), "저장한 맵이 설계와 다름")
        shutil.copyfile(tmp, out)
    return far


def add_design_options(ap) -> None:
    ap.add_argument("--design", metavar="JSON", help="설계 파일")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="캐릭터나 적의 유닛을 바꾼다 (여러 번)")
    ap.add_argument("--extra", action="append", default=[], metavar="JSON", help="설계 위에 더 얹는다 (여러 번)")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="TXT", help="맨 뒤에 붙일 트리거 (여러 번)")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~6)")


def design_from(args) -> Design:
    units = {}
    for pair in args.unit:
        role, sep, unit = pair.partition("=")
        if not sep:
            raise RecipeError('--unit 은 "역할=유닛" 꼴입니다')
        units[role.strip()] = unit.strip()
    texts = []
    for path in args.extra_triggers:
        with open(path, encoding="utf-8") as f:
            texts.append(f.read())
    return Design(load(args.design), units, extras=[load(x) for x in args.extra], triggers=texts, players=args.players)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 검사만 한다")
    ap.add_argument("--keep-rejected", action="store_true", help="거절돼도 땅과 유닛만 있는 맵을 이름-REJECTED.scx 로 남긴다")
    ap.add_argument("--list-roles", action="store_true", help="역할, 유닛, 수치를 보인다")
    ap.add_argument("--list-slots", action="store_true", help="쓰는 변수·스위치·로케이션과 비어 있는 것을 보인다")
    ap.add_argument("--list-texts", action="store_true", help="채워야 하는 글 칸을 보인다")
    add_design_options(ap)
    args = ap.parse_args(argv)
    if args.list_texts:
        print("\n".join(f"{k:12} {v}" for k, v in TEXTS.items()))
        return 0
    if not args.design:
        print(TODO, file=sys.stderr)
        return 2
    if not (args.out or args.check or args.list_roles or args.list_slots):
        ap.error("만들 맵이나 --check 가 필요합니다")
    try:
        design = design_from(args)
        if args.list_roles:
            for k in design.kinds:
                g = k["guns"]["ground"]
                print(f"{'★' * k['stars']:5} {k['name']} = {k['unit']} ({design.plan['lanes'][k['lane']]}, 체력 {k['hp']}, 방어 {k['armor']}, "
                      f"피해 {g['damage']}+{g['bonus']}, {'공중도 때림' if 'air' in k['guns'] else '땅만'}{', 날아다님' if k['flyer'] else ''})")
            for role, f in design.foes.items():
                print(f"{role:8} {design.plan['names'][role]} = {f['unit']} (체력 {f['hp']}, 방어 {f['armor']}, "
                      f"피해 {design.plan['enemies'][role].get('damage', 0)}, 잡으면 {f['score']})")
        if args.list_slots:
            script = Script(design)
            for title, table in (("사람마다 쓰는 변수 (Deaths, Current Player)", script.own), (f"시스템 변수 (Deaths, {SYS})", script.shared)):
                print(title + ":\n" + "\n".join(f"  ${{{v}}} = {u}" for v, u in table.items()))
                print("  비어 있음: " + ", ".join(design.spare[len(table):]))
            print(f"스위치: 1~{script.switches} 사용, 나머지는 비어 있음")
            for i, r in enumerate(design.regions, 1):
                print(f"  ${{done:{r['id']}}} = Switch {script.done[i]} ({r['name']}: 목표를 부수면 켜짐), Switch {script.sprung[i]} (매복이 나오면 켜짐)")
            for name, box in design.locations().items():
                print(f"로케이션 {name}: x {box[0]}, y {box[1]}, 너비 {box[2]}, 높이 {box[3]}")
        if args.out or args.check:
            keep = args.keep_rejected and os.path.splitext(args.out or args.design)[0] + "-REJECTED.scx"
            build(args.out, design, keep=keep or None)
            print(f"만들었습니다: {args.out}" if args.out else "검사를 통과했습니다")
            if design.eud:
                print(f"알림: EUD 를 씁니다({len(design.eud)}군데: {', '.join(sorted({name for name, *_ in design.eud}))}). 게임 판본을 탑니다. 맵 설명에도 적었습니다")
            for line in design.notices:
                print("알림: " + line)
    except (RecipeError, ground.GroundError, CliError) as e:
        print(f"만들지 못했습니다: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
