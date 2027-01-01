"""설계 파일을 읽고, 놀 수 없는 값을 걸러 낸다. 취향은 알려 주기만 한다(notes).

맵마다 달라지는 것(구도·지형·자리·유닛·복권·웨이브·수치·글)은 모두 설계에 있다. 여기 있는 것은 뜻과
한계뿐이다. 항목마다 무엇을 정하는지는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다.
"""
from __future__ import annotations

import argparse
import copy
import functools
import glob
import json
import math
import os
import re
import string
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
for _p in (HERE, os.path.normpath(os.path.join(HERE, "..", "..", "scripts"))):
    sys.path.insert(0, _p)
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

TILESETS = ["badlands", "space", "installation", "ash", "jungle", "desert", "ice", "twilight"]
PADS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon", "Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon")
MAX_HUMANS = 6                       # P7 이 적, P8 이 시스템이다
SLOTS = (8, 16, 32, 64)              # 복권의 칸 수. 스위치 셋~여섯으로 고른다
LANES = 4                            # 한 웨이브에 함께 도는 적의 줄 수
TICK = 8                             # 카운트다운 1 = 16프레임 = 하이퍼 트리거 여덟 바퀴
FACTOR = {1: {1: .5, 2: .75, 3: 1.}, 2: {1: 1., 2: .5, 3: .25}}      # 폭발형·진동형 × 크기
FLYERS_ONLY, GROUND_MIN = 0, 128     # 땅에 서는 유닛은 사거리 4칸은 되어야 길에 닿는다

# 공격 업그레이드 번호 → (하는 건물, 2단계부터 있어야 하는 건물). 저그는 3단계에 하이브가 있어야 해서 처음부터 하이브다
YARD = {7: ("Terran Engineering Bay", "Terran Science Facility"), 8: ("Terran Armory", "Terran Science Facility"),
        9: ("Terran Armory", "Terran Science Facility"), 11: ("Zerg Evolution Chamber", "Zerg Hive"),
        12: ("Zerg Spire", "Zerg Hive"), 13: ("Protoss Forge", "Protoss Templar Archives"),
        14: ("Protoss Cybernetics Core", "Protoss Fleet Beacon")}
SIEGE = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}
# 이 놀이에서 쓸모 있는 기술 → 쓰는 유닛. 나머지 기술은 막는다(까닭은 NOTES.md "버튼")
TECHS = {0: ("Terran Marine", "Terran Firebat", "Jim Raynor (Marine)", "Gui Montag (Firebat)"),
         5: tuple(SIEGE),
         8: ("Terran Battlecruiser", "Hyperion (Battlecruiser)", "Norad II (Battlecruiser)", "Arcturus Mengsk (Battlecruiser)",
             "Gerard DuGalle (BattleCruiser)")}
YAMATO_WEAPON, YAMATO_SECONDS = 30, 10      # 야마토 한 방 = 그 배틀이 10초 동안 주는 피해
NO_WALK = ("Zerg Broodling", "Spider Mine", "Zerg Larva", "Zerg Egg", "Lurker Egg", "Terran Siege Tank (Siege Mode)",
           "Edmund Duke (Siege Mode)", "Infested Terran", "Scanner Sweep", "Map Revealer", "Disruption Web")

# 설계 파일의 칸. (빼도 되는가, 꼴, 뜻). NOTES.md 의 "설계 파일 형식" 표와 같아야 한다(테스트가 본다)
FIELDS = {
    "": {"concept": (0, str, "컨셉 한 문장"), "choices": (0, list, "플레이어가 계속 하는 고민 2~3개"),
         "players": (0, int, f"사람 수 (1~{MAX_HUMANS})"), "difficulty": (0, dict, "얼마나 어려운 판인지, 몇 명에 맞추는지"),
         "rules": (0, dict, "이기는 법, 다음 웨이브로 넘어가는 법, 한도를 넘었을 때 봐주는 시간"),
         "map": (0, dict, "크기·타일셋·칠할 지형"), "places": (0, dict, "적의 길, 나오는 굴, 유닛 자리, 복권방, 업그레이드 마당"),
         "units": (0, dict, "당첨 유닛의 역할·종류·화력"), "start": (0, dict, "처음 받는 시민과 유닛, 미네랄"),
         "tickets": (0, list, "복권의 값과 칸"), "jackpots": (1, list, "모두에게 알릴 상품"),
         "pity": (1, dict, "꽝이 이어질 때 돌려줄 시민"), "aid": (1, int, "시민이 한 명도 없을 때 얼마 뒤 1명을 줄지"),
         "upgrades": (1, dict, "업그레이드 값과 오르는 폭"), "kills_per_citizen": (0, int, "몇 마리를 잡을 때마다 시민 1명인지"),
         "prep": (0, int, "첫 적이 나올 때까지의 시간"), "foes": (0, dict, "적의 종류마다 유닛·체력·방어력·보스인지"),
         "waves": (0, list, "웨이브마다 무엇이 언제 어떻게 나오는지"), "limit": (0, int, "적이 몇 마리 쌓이면 지는지"),
         "warn": (0, list, "한도의 몇 할에서 알릴지"), "theme": (0, (str, dict), "맵에 나오는 글 전부"),
         "screen": (1, dict, "확률표를 보일지, 보스가 나올 때의 화면, 소리"), "options": (1, dict, "선택 항목"),
         "headcount": (1, dict, "사람 수에 따른 보정. 사용자가 바랄 때만"), "bend": (1, dict, "뼈대의 검사 가운데 풀 것과 까닭")},
    "difficulty": {"level": (0, str, ""), "seats": (0, int, "")},
    "rules": {"win": (0, str, ""), "pace": (0, str, ""), "grace": (0, int, "")},
    "headcount": {"why": (0, str, ""), "crowd": (1, list, ""), "limit": (1, list, ""), "cut": (1, list, ""), "eud_haste": (1, list, "")},
    "screen": {"odds": (1, bool, ""), "boss": (1, list, ""), "sounds": (1, dict, "")},
    "map": {"size": (0, list, ""), "tileset": (0, str, ""), "ground": (0, str, ""), "paint": (1, list, ""), "order": (1, list, ""),
            "wobble": (1, list, ""), "blocks": (1, list, ""), "walls": (1, list, ""), "doodads": (1, list, ""), "reveal": (0, list, "")},
    "map.paint[]": {"terrain": (0, str, ""), "shape": (0, str, ""), "at": (1, list, ""), "r": (1, list, ""), "power": (1, (int, float), ""),
                    "width": (1, (int, float), ""), "points": (1, list, ""), "closed": (1, bool, ""), "wobble": (1, (int, float), "")},
    "map.blocks[]": {"terrain": (0, str, ""), "box": (0, list, "")},
    "places": {"path": (0, list, ""), "way_size": (1, list, ""), "spawns": (0, list, ""), "drops": (0, list, ""), "homes": (0, list, ""),
               "yards": (1, list, ""), "yard_columns": (1, int, "")},
    "places.spawns[]": {"at": (0, list, ""), "to": (0, int, "")},
    "units{}": {"unit": (0, str, ""), "power": (0, (int, float), "")},
    "start": {"citizens": (0, int, ""), "unit": (0, str, ""), "units": (1, list, ""), "minerals": (1, int, "")},
    "tickets[]": {"id": (0, str, ""), "cost": (0, int, ""), "slots": (0, (list, dict), ""), "pad": (0, str, ""), "at": (0, list, ""),
                  "show": (0, str, ""), "show_at": (0, list, "")},
    "pity": {"blanks": (0, int, ""), "citizens": (0, int, "")},
    "upgrades": {"bonus": (0, (int, float), ""), "cost": (0, int, ""), "step": (0, int, ""), "max": (0, int, ""), "lines": (1, dict, "")},
    "foes{}": {"unit": (0, str, ""), "hp": (0, int, ""), "armor": (1, int, ""), "boss": (1, bool, ""), "prize": (1, dict, "")},
    "waves[]": {"send": (0, list, ""), "seconds": (0, int, ""), "rest": (1, int, ""), "gift": (1, dict, ""), "press": (1, (int, float), "")},
    "waves[].send[]": {"foe": (0, str, ""), "count": (0, int, ""), "pack": (1, int, ""), "start": (1, int, ""), "until": (1, int, ""),
                       "caves": (1, list, ""), "must": (1, bool, ""), "hold": (1, (int, float), "")}}
LEVELS = {"easy": (.88, 1.), "normal": (.65, .92), "hard": (.35, .68), "extreme": (.08, .38)}      # 보고 고르는 사람이 이길 몫
WINS = {"time": "끝 웨이브의 시계가 0 이 될 때까지 버틴다", "clear": "끝 웨이브의 적까지 다 잡는다", "boss": "끝 웨이브의 보스를 잡는다"}
PACES = {"clock": "시계가 0 이 되면 다음 웨이브", "clear": "다 잡으면 기다리지 않고 다음 웨이브"}
REVEALS = {"shop": "복권방", "road": "적의 길", "arena": "유닛 자리", "all": "맵 전체"}
SOUNDS = {"click": "sound/Misc/Button.wav", "alarm": "sound/Misc/Buzz.wav", "prize": "sound/Misc/TRescue.wav",
          "jackpot": "sound/Misc/TRescue.wav", "boss": "sound/Misc/Buzz.wav"}          # screen.sounds 로 바꾼다. 스타에 원래 있는 소리만 쓴다
# 빼면 다른 놀이가 되는 것. 사용자가 바라면 bend 에 이 이름과 까닭을 적어 푼다
BEND = {"few": "복권 세 종류 이상", "luck": "꽝이나 섞인 상품이 있는 복권", "floor": "싸고 꽝 없는 유닛 복권이나 꽝 보상",
        "copy": "예시와 닮지 않기", "reveal": "안 가 본 곳은 가리기"}
SHAPES = {"ellipse": ("at", "r"), "ring": ("at", "r", "width"), "line": ("points", "width"), "poly": ("points",)}
NEED = {k: v[2] for k, v in FIELDS[""].items() if not v[0]}
TEXTS = {"title": (), "description": ("waves", "players"), "forces": (), "names": (), "tickets": (), "blank": (), "citizens": ("n",),
         "minerals": ("n",), "many": ("name", "n"), "pad": ("ticket", "cost"), "odds_line": ("ticket", "cost", "odds"),
         "odds_item": ("prize", "n", "all"), "join": (), "messages": (), "objectives": (), "briefing": ()}
MESSAGES = {"start": (), "wave": ("n", "name", "clock"), "wave_last": ("n", "name", "clock"), "next": ("name",), "boss": ("name",),
            "felled": ("name", "prize"), "gift": ("prize",), "late": (), "grace": ("limit",),
            "prize": ("ticket", "prize"), "blank": ("ticket",), "pity": ("blanks", "citizens"), "aid": (), "jackpot": ("prize",),
            "warn": ("count", "limit"), "leaderboard": ("limit",), "won": (), "lost": ("limit",)}
COLORS = {"\x02": "기본", "\x03": "노랑", "\x04": "흰색", "\x06": "빨강", "\x07": "초록"}
GOAL_COLORS = {"\x03": "할 일", "\x07": "이기는 조건", "\x06": "지는 조건"}


def strings(x):
    """설계 안의 모든 글."""
    if isinstance(x, str):
        yield x
    elif isinstance(x, (dict, list)):
        for v in x.values() if isinstance(x, dict) else x:
            yield from strings(v)


def slots(t):
    """복권의 상품 → 칸 수. 목록이면 세고, {"none": 40, "battle": 1} 처럼 적었으면 그대로 쓴다."""
    x = t["slots"]
    return dict(x) if isinstance(x, dict) else {k: x.count(k) for k in dict.fromkeys(x)}


def size(t):
    return sum(slots(t).values())


def prize(kind):
    """상품 글을 (갈래, 역할, 수) 로 푼다: none, citizens:5, minerals:120, 역할, 역할*3"""
    m = re.fullmatch(r"(citizens|minerals):([1-9]\d*)", kind)
    if m:
        return m[1], None, int(m[2])
    if kind == "none":
        return "none", None, 0
    role, _, n = kind.partition("*")
    if n and not re.fullmatch(r"[1-9]", n):
        raise CliError(f"상품 {kind}: 한 칸에 유닛은 1~9기입니다")
    return "unit", role, int(n or 1)


@functools.lru_cache(maxsize=1)
def unit_stats():
    cli = scmap.Cli("")
    return json.loads(cli.run("unit-stats", cli.install, "--json"))


class Design:
    def __init__(self, data):
        self.d = data
        stats = unit_stats()
        self.stats = {v["name"]: {**v, "id": int(k)} for k, v in stats.items()}
        self.by_id = {int(k): v for k, v in stats.items()}
        with open(os.path.join(HERE, "data", "unit-names.json"), encoding="utf-8") as f:
            self.unit_names = json.load(f)
        self.units, self.waves, self.tickets, self.theme = data["units"], data["waves"], data["tickets"], data["theme"]
        self.foes, self.rules, self.screen, self.head = data["foes"], data["rules"], data.get("screen", {}), data.get("headcount", {})
        self.seats, self.level, self.bend = data["difficulty"]["seats"], LEVELS.get(data["difficulty"]["level"]), data.get("bend", {})
        self.players, self.places, self.map = data["players"], data["places"], data["map"]
        self.tileset = TILESETS.index(self.map["tileset"])
        self.w, self.h = self.map["size"]
        self.spawns = self.places["spawns"]
        self.options = data.get("options", {})

    # -- 유닛 --
    def roles(self):
        return ["citizen", *self.units, *self.foes]

    def slot(self, role):
        if role == "citizen":
            return self.d["start"]
        if role in self.units:
            return self.units[role]
        if role in self.foes:
            return self.foes[role]
        raise CliError(f"모르는 역할 '{role}'. 쓸 수 있는 역할: {', '.join(self.roles())}")

    def unit(self, role):
        return self.slot(role)["unit"]

    def back(self, t):
        """이 복권만 계속 살 때 한 장에 돌아오는 시민의 평균. 꽝이 이어져 돌려받는 몫을 넣는다."""
        kinds, n, pity = slots(t), size(t), self.d.get("pity")
        blank, streak = kinds.get("none", 0) / n, 0.
        if pity:
            streak = pity["citizens"] * (blank ** pity["blanks"] * (1 - blank) / (1 - blank ** pity["blanks"]) if blank < 1 else 1 / pity["blanks"])
        return sum(prize(k)[2] * m for k, m in kinds.items() if prize(k)[0] == "citizens") / n + streak

    def show(self, t):
        """복권 앞에 세울 견본 유닛."""
        return self.unit(t["show"]) if t["show"] in self.roles() else t["show"]

    def pad_name(self, t):
        """비콘의 이름. 역할이 아닌 견본(미네랄 덩이 등)도 이 이름을 쓴다. 역할 유닛의 이름은 당첨된 유닛에도 붙어서 값을 못 넣는다."""
        return self.text(self.theme["pad"], ticket=self.ticket_name(t), cost=t["cost"])

    def signs(self, t):
        """복권의 이름과 값이 이름으로 나오는 유닛."""
        return [t["pad"], *([self.show(t)] if t["show"] not in self.roles() and self.show(t) not in {self.unit(r) for r in self.roles()} else [])]

    def find_unit(self, text):
        if text.isdigit() and int(text) in self.by_id:
            return self.by_id[int(text)]["name"]
        for name in self.stats:
            if name.lower() == text.lower():
                return name
        raise CliError(f"모르는 유닛 '{text}'. `splash-cli unit-stats` 의 이름이나 번호를 씁니다")

    def weapon(self, role, air=False, unit=None):
        """역할의 무기. 없으면 None. power 는 소형·중형·대형에게 주는 초당 피해의 평균이다(업그레이드 전).

        유닛을 바꿔도 화력이 그대로이도록 주기·타수·피해 형태에 맞춰 한 발의 피해를 거꾸로 셈한다.
        골리앗과 탱크는 포탑이 무기를 든다. 설치본 표에 공중 공격 주기가 없어 지상 주기를 쓴다.
        """
        d = self.units[role]
        w = self.stats[unit or d["unit"]]
        if w["ground_weapon"] >= 130 and w["air_weapon"] >= 130 and w["subunit1"] != 228:
            w = self.by_id[w["subunit1"]]
        k = "air" if air else "ground"
        if w[k + "_weapon"] >= 130:
            return None
        cooldown, hits, kind = max(1, w["ground_cooldown"] or 22), max(1, w[k + "_hits"]), w[k + "_dmg_type"]
        mean = sum(FACTOR.get(kind, {}).get(s, 1.) for s in (1, 2, 3)) / 3
        damage = max(1, round(d["power"] * cooldown * .042 / hits / mean))
        return {"weapon": w[k + "_weapon"], "range": w[k + "_range"], "cooldown": cooldown, "hits": hits, "type": kind,
                "damage": damage, "bonus": max(1, round(damage * self.up(w[k + "_dmg_upgrade"])["bonus"])), "upgrade": w[k + "_dmg_upgrade"]}

    def weapons(self):
        """맵에 적을 무기 번호 → (피해, 업그레이드마다 오르는 값)."""
        out = {}
        for role, d in self.units.items():
            for w in (self.weapon(role), self.weapon(role, air=True),
                      self.weapon(role, unit=SIEGE[d["unit"]]) if d["unit"] in SIEGE else None):
                if w:
                    out.setdefault(w["weapon"], (w["damage"], w["bonus"]))
            if d["unit"] in TECHS[8]:
                hit = min(65000, round(d["power"] * YAMATO_SECONDS))
                out[YAMATO_WEAPON] = max(out.get(YAMATO_WEAPON, (0, 0)), (hit, 0))
        return out

    def lines(self):
        """당첨 유닛이 받는 공격 업그레이드 번호."""
        return sorted({self.weapon(r)["upgrade"] for r in self.units})

    def upgrades(self):
        """맵에서 여는 업그레이드. 설계에 upgrades 가 없으면 없다."""
        return self.lines() if "upgrades" in self.d else []

    def up(self, line):
        """이 갈래의 값. lines 에는 그 갈래를 쓰는 역할 이름으로 다른 값만 적는다."""
        base = self.d.get("upgrades") or {"bonus": 0, "cost": 1, "step": 0, "max": 0}
        own = {}
        for role, x in base.get("lines", {}).items():
            st = self.stats[self.unit(role)]
            st = st if st["ground_weapon"] < 130 or st["air_weapon"] < 130 or st["subunit1"] == 228 else self.by_id[st["subunit1"]]
            if line in (st["ground_dmg_upgrade"], st["air_dmg_upgrade"]):
                own = x
        return {**{k: v for k, v in base.items() if k != "lines"}, **own}

    def yard(self):
        """한 사람 마당에 놓을 건물."""
        out = []
        for u in self.upgrades():
            out += [b for b in YARD[u] if b not in out]
        return out + (["Protoss Pylon"] if any(b.startswith("Protoss") for b in out) else [])

    def broken(self):
        """모르는 유닛이나 무기 없는 유닛, 어긋난 개수가 있어 지형과 난이도를 잴 수 없는가."""
        try:
            self.lines(), self.yard()
            for r in self.roles():
                self.stats[self.unit(r)]
            kinds = [prize(k) for t in self.tickets for k in slots(t)]
            sends = [s for w in self.waves for s in w["send"]]
            return not (all(size(t) in SLOTS for t in self.tickets) and all(k != "unit" or role in self.units for k, role, _ in kinds)
                        and set(self.lines()) <= set(YARD) and self.level and 1 <= self.seats <= self.players and self.rules["win"] in WINS
                        and self.rules["pace"] in PACES and self.limit(1) > 0 and self.waves and all(w["send"] for w in self.waves)
                        and all(s["foe"] in self.foes and s["count"] > 0 and set(self.gates(s)) <= set(range(1, len(self.spawns) + 1)) for s in sends)
                        and all(len(v) == self.players for k, v in self.head.items() if k != "why"))
        except (KeyError, TypeError, IndexError, CliError):
            return True

    def yard_note(self):
        return f"업그레이드 건물은 한 사람에 {len(self.yard())}채: " + ", ".join(self.yard()) if self.yard() else "업그레이드가 없는 맵입니다"

    def yard_spots(self, p):
        """(건물, 가운데 x, y). 4x3 칸으로 나눠 columns 개씩 놓는다."""
        if not self.yard():
            return []
        x, y = self.places["yards"][p - 1]
        n = self.places.get("yard_columns", 2)
        return [(b, x + 2 + 4 * (i % n), y + 1.5 + 3 * (i // n)) for i, b in enumerate(self.yard())]

    def techs(self):
        have = {d["unit"] for d in self.units.values()}
        return [t for t, who in TECHS.items() if have & set(who)]

    # -- 사람 수 보정. 기본은 없다 --
    def cases(self):
        """트리거와 셈을 나눌 사람 수. 보정이 없으면 몇 명이든 하나로 본다(None)."""
        return list(range(1, self.players + 1)) if set(self.head) - {"why"} else [None]

    def scaled(self, key, base, seats):
        return self.head[key][(seats or 1) - 1] if key in self.head else base

    def limit(self, seats=None):
        return self.scaled("limit", self.d["limit"], seats)

    def price(self, name, seats=None):
        """선택 항목의 (첫) 값."""
        return self.scaled(name, self.options[name]["cost"], seats)

    # -- 웨이브 --
    def gates(self, s):
        """이 줄의 적이 나오는 굴의 번호(1부터)."""
        return s.get("caves") or list(range(1, len(self.spawns) + 1))

    def lane(self, w, s, seats=None):
        """적 한 줄을 트리거가 쓰는 값으로: 굴마다 each 기씩 pops 번, first 바퀴 뒤부터 gap 바퀴마다."""
        gates = self.gates(s)
        want = s["count"] * self.scaled("crowd", 1, seats)
        each = max(1, round(min(s.get("pack", len(gates)), want) / len(gates)))
        pops = max(1, round(want / (each * len(gates))))
        first, last = s.get("start", 0) * TICK, s.get("until", w["seconds"] - w.get("rest", 0)) * TICK
        gap = max(1, int((last - first) * .95 / pops))
        return {"foe": s["foe"], "gates": gates, "each": each, "pops": pops, "first": first, "gap": gap, "last": first + (pops - 1) * gap,
                "total": each * len(gates) * pops}

    def total(self, w, seats=None):
        return sum(self.lane(w, s, seats)["total"] for s in w["send"])

    def wave_name(self, w):
        names = [self.name(r) for r in dict.fromkeys(s["foe"] for s in w["send"])]
        return self.theme["join"].join(names[:3])

    def final_boss(self):
        """끝 웨이브에서 잡아야 이기는 보스 (역할, 수)."""
        rows = [s for s in self.waves[-1]["send"] if self.foes[s["foe"]].get("boss")]
        return (rows[0]["foe"], sum(self.lane(self.waves[-1], s)["total"] for s in rows if s["foe"] == rows[0]["foe"])) if rows else (None, 0)

    def length(self):
        return self.d["prep"] + sum(w["seconds"] for w in self.waves)

    # -- 자리 --
    def drop(self, p):
        return "drop" if len(self.places["drops"]) == 1 else f"P{p} drop"

    def boxes(self):
        """로케이션 이름 → 상자(타일)."""
        def box(at, w, h):
            return (at[0] - w / 2, at[1] - h / 2, at[0] + w / 2, at[1] + h / 2)
        pl = self.places
        out = {f"way {i}": box(at, *pl.get("way_size", [6, 6])) for i, at in enumerate(pl["path"])}
        out.update({f"cave {i}": box(s["at"], 4, 4) for i, s in enumerate(self.spawns, 1)})
        out.update({f"pad {t['id']}": box(t["at"], 4, 3) for t in self.tickets})
        out.update({f"P{p} home": box(at, 1.5, 1.5) for p, at in enumerate(pl["homes"], 1)})
        if len(pl["drops"]) == 1:
            out["drop"] = box(pl["drops"][0], 6, 6)
        else:
            out.update({f"P{p} drop": box(at, 4, 4) for p, at in enumerate(pl["drops"], 1)})
        if "Zerg Hive" in self.yard():
            xs, ys = [x for x, _ in pl["yards"]], [y for _, y in pl["yards"]]
            out["yard"] = (max(0, min(xs) - 3), max(0, min(ys) - 3), min(self.w, max(xs) + 16), min(self.h, max(ys) + 16))
        out.update({name: options.box(x) for name, x in self.options.items()})
        return out

    # -- 글 --
    def name(self, role):
        names, unit = self.theme["names"], self.unit(role)
        return names[role] if role in names else self.unit_names.get(unit, unit)

    def text(self, s, **kw):
        pity = self.d.get("pity") or {"blanks": 0, "citizens": 0}
        base = {"waves": len(self.waves), "players": self.players, "kills": self.d["kills_per_citizen"], "citizen": self.name("citizen"), **pity}
        return s.format(**{**base, **kw})

    @staticmethod
    def clock(w):
        """이 웨이브가 열릴 때 화면 시계에 보이는 숫자."""
        return f"{w['seconds'] // 60}:{w['seconds'] % 60:02d}"

    def say(self, key, **kw):
        return self.text(self.theme["messages"][key], **kw)

    def ticket_name(self, t):
        return self.theme["tickets"][t["id"]]

    def prize_name(self, kind):
        what, role, n = prize(kind)
        if what == "none":
            return self.theme["blank"]
        if what != "unit":
            return self.text(self.theme[what], n=n)
        return self.name(role) if n == 1 else self.text(self.theme["many"], name=self.name(role), n=n)

    def gift_name(self, x):
        """선물 {citizens, minerals} 를 부르는 말."""
        return self.theme["join"].join(self.text(self.theme[k], n=x[k]) for k in ("citizens", "minerals") if x.get(k))

    def odds(self, t):
        """확률표 한 줄. 칸을 세어 만들므로 늘 실제 확률과 같다."""
        items = [self.text(self.theme["odds_item"], prize=self.prize_name(k), n=n, all=size(t)) for k, n in slots(t).items()]
        return self.text(self.theme["odds_line"], ticket=self.ticket_name(t), cost=t["cost"], odds=self.theme["join"].join(items))


# --- 읽기 ---

def add_options(ap):
    ap.add_argument("--design", metavar="설계.json", help="맵 설계. 무엇을 정하는지는 NOTES.md 에 있다")
    ap.add_argument("--theme", metavar="파일", help="설계의 글 대신 쓸 글 파일")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛",
                    help='역할의 유닛만 바꾼다. 여러 번 쓸 수 있다 (예: gun="Terran Ghost")')
    ap.add_argument("--options", metavar="조각.json", help="설계의 options 를 이 파일의 것으로 바꾼다 (NOTES.md 의 '선택 항목')")


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise CliError(f"{path} 를 읽을 수 없습니다: {e}")


def pretty(x, pad=""):
    """사람이 고치기 좋게 짧은 것은 한 줄로 적은 JSON."""
    line = json.dumps(x, ensure_ascii=False)
    if len(pad + line) <= 150 or not isinstance(x, (dict, list)):
        return line
    inner = pad + " "
    if isinstance(x, dict):
        return "{\n" + ",\n".join(f"{inner}{json.dumps(k, ensure_ascii=False)}: {pretty(v, inner)}" for k, v in x.items()) + f"\n{pad}}}"
    if all(isinstance(v, (int, float)) or isinstance(v, list) and len(v) <= 3 for v in x):          # 좌표 목록은 붙여 적는다
        return "[" + ", ".join(json.dumps(v) for v in x) + "]"
    return "[\n" + ",\n".join(inner + pretty(v, inner) for v in x) + f"\n{pad}]"


def write(path, change):
    """설계 파일의 값만 고쳐 다시 적는다."""
    data = read(path)
    change(data)
    with open(path, "w", encoding="utf-8") as f:
        f.write(pretty(data) + "\n")


def load(args, strict=True) -> Design:
    """strict 가 거짓이면 어긋난 것이 있어도 멈추지 않고 .bad 에 담는다. 다른 문제와 한꺼번에 알리려는 것이다."""
    if not args.design:
        raise CliError("설계가 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다. NOTES.md 의 \"새 맵을 설계하는 순서\" 를 "
                       "따라 아래를 정해 --design 으로 주세요.\n" + "\n".join(f"  {k:18s} {v}" for k, v in NEED.items()))
    data = read(args.design)
    if isinstance(data, dict) and "crowd" in data:
        raise CliError("옛 꼴의 설계입니다. crowd 와 사람 수마다의 limit 은 없어졌고(보정은 headcount), 적은 foes 와 waves[].send 로 적습니다. NOTES.md 의 \"설계 파일 형식\"")
    if isinstance(data.get("theme"), str):
        data["theme"] = read(os.path.join(os.path.dirname(os.path.abspath(args.design)), data["theme"]))
    if args.theme:
        data["theme"] = read(args.theme)
    if getattr(args, "options", None):
        piece = read(args.options)
        if not isinstance(piece, dict) or set(piece) != {"options"}:
            raise CliError(f"{args.options}: 맨 위에는 options 칸 하나만 적습니다")
        data["options"] = piece["options"]
    c = make(data, args.unit, strict)
    c.source = os.path.realpath(args.design)
    return c


def refuse(bad, head="설계를 고쳐야 합니다"):
    return CliError(head + "\n" + "\n".join(f"  - {b}" for b in bad))


def make(data, swaps=(), strict=True) -> Design:
    bad = list(shape(data))
    if bad:                                                    # 칸이 빠졌으면 나머지는 잴 수 없다
        raise refuse(bad, "설계 파일의 꼴이 다릅니다. NOTES.md 의 \"설계 파일 형식\" 표를 보세요")
    c = Design(copy.deepcopy(data))
    for item in swaps:
        role, sep, unit = item.partition("=")
        if not sep:
            raise CliError(f"--unit 은 역할=유닛 꼴입니다: {item}")
        c.slot(role.strip())["unit"] = c.find_unit(unit.strip())
    c.bad = problems(c)
    if c.bad and strict:
        raise refuse(c.bad)
    return c


# --- 검사 ---

def shape(data):
    """빠진 칸, 모르는 칸, 꼴이 다른 칸."""
    def look(where, x):
        if not isinstance(x, dict):
            yield f"{where}: 이름과 값의 묶음({{…}})이어야 합니다"
            return
        spec, here = FIELDS[re.sub(r"\[\d+\]", "[]", re.sub(r"^(units|foes)\..*", r"\1{}", where))], where + "." if where else ""
        for k, (spare, kind, about) in spec.items():
            if k not in x:
                if not spare:
                    yield f"{here}{k}: 빠졌습니다" + (f" ({about})" if about else "")
            elif not isinstance(x[k], kind) or isinstance(x[k], bool) and kind is not bool:
                want = {str: "글", int: "정수", list: "목록", dict: "묶음", bool: "true/false"}.get(kind, "수" if kind == (int, float) else "글이나 묶음")
                yield f"{here}{k}: {want} 이어야 하는데 {str(x[k])[:40]!r} 입니다"
        for k in x.keys() - spec.keys():
            yield f"{here}{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(spec)}"
    if not isinstance(data, dict):
        yield "설계 파일은 {…} 하나입니다"
        return
    top = list(look("", data))
    yield from top
    if top:
        return
    for k in ("difficulty", "rules", "map", "places", "start", "pity", "upgrades", "screen", "headcount"):
        if k in data:
            yield from look(k, data[k])
    for key in ("units", "foes"):
        for role, x in data[key].items():
            yield from look(f"{key}.{role}", x)
    lists = {"tickets": data["tickets"], "waves": data["waves"], "map.paint": data["map"].get("paint"), "map.blocks": data["map"].get("blocks"),
             "places.spawns": data["places"].get("spawns")}
    lists.update({f"waves[{i}].send": w["send"] for i, w in enumerate(data["waves"]) if isinstance(w, dict) and "send" in w})
    for k, items in lists.items():
        for i, x in enumerate(items if isinstance(items, list) else []):
            yield from look(f"{k}[{i}]", x)
            if k == "map.paint" and isinstance(x, dict):
                lack = [f for f in SHAPES.get(x.get("shape"), ()) if f not in x]
                if x.get("shape") not in SHAPES:
                    yield f"{k}[{i}].shape: {', '.join(SHAPES)} 중 하나입니다"
                elif lack:
                    yield f"{k}[{i}]: {x['shape']} 에는 {', '.join(lack)} 도 적습니다"
    if data["map"].get("tileset") not in TILESETS:
        yield f"map.tileset: {', '.join(TILESETS)} 중 하나입니다"
    yield from options.shape(data.get("options", {}))


def problems(c: Design):
    """값만 보고 아는 문제. 지형은 land.py, 난이도는 balance.py 가 본다."""
    out = []
    for check in (_core, _units, _numbers, _texts, options.problems):
        try:
            out += check(c)
        except CliError as e:
            out.append(str(e))
    return out


def notes(c: Design):
    """거절하지 않고 알려 주기만 하는 것. 일부러 그렇게 한 것이면 그대로 둔다."""
    kinds = {prize(k)[0] for t in c.tickets for k in slots(t)}
    for need, what in (("minerals", "미네랄이 나오는 복권"), ("citizens", "시민이 나오는 복권")):
        if need not in kinds:
            yield f"tickets: {what}이 없습니다. 유닛을 살지 다른 것에 걸지의 고민이 하나 줄어듭니다"
    if len({t["cost"] for t in c.tickets}) < 2:
        yield "tickets: 값이 모두 같습니다. 모을 까닭이 없어 바로바로 긁는 판이 됩니다"
    if "pity" not in c.d:
        yield "pity: 꽝이 이어져도 돌려주지 않습니다"
    if "aid" not in c.d:
        yield "aid: 시민이 0명이 되면 적을 잡기 전에는 할 일이 없습니다"
    if c.head:
        yield f"headcount: 사람 수에 따라 보정합니다 ({', '.join(k for k in c.head if k != 'why')}). 까닭: {c.head.get('why')}"
    for k, why in c.bend.items():
        yield f"bend.{k}: '{BEND.get(k)}' 검사를 풀었습니다. 까닭: {why}"
    ways = {("보스" if c.foes[s["foe"]].get("boss") else "떼" if x["each"] >= 4 else "고르게") for w in c.waves for s in w["send"] for x in [c.lane(w, s)]}
    if len(ways) == 1 and all(len(w["send"]) == 1 for w in c.waves):
        yield f"waves: 모든 웨이브가 한 종류씩 {ways.pop()} 나옵니다. 섞거나 몰아서 내보내는 웨이브가 없습니다"
    for t in c.tickets if len(c.tickets) > 1 else ():
        near = min((x for x in c.tickets if x is not t), key=lambda x: math.dist(x["at"], t["at"]))
        if near["pad"].split()[0] == t["pad"].split()[0] and t["id"] < near["id"]:
            yield (f"tickets 의 {t['id']}, {near['id']}: 가장 가까운 두 비콘이 같은 종족({t['pad'].split()[0]})이라 비슷해 보입니다. "
                   "pad 를 바꿔 옆에는 다른 종족 비콘이 오게 하면 눈에 잘 갈립니다")
    off = [f"{i}웨이브 {s['foe']} {s['count']}→{x['total']}" for i, w in enumerate(c.waves, 1) for s in w["send"] for x in [c.lane(w, s)]
           if abs(x["total"] - s["count"]) > s["count"] * .1]
    if off:
        yield "waves: pack 과 굴의 수로 나누어떨어지지 않아 실제 수가 다릅니다: " + ", ".join(off[:6])
    minutes = c.length() * .0112
    yield f"한 판은 시계로 {c.length()}, 실제 약 {minutes:.0f}분입니다" + (" (다 잡으면 더 빨리 끝납니다)" if c.rules["pace"] == "clear" else "")
    yield "처음부터 보이는 곳: " + ", ".join(REVEALS.get(x, x) for x in c.map["reveal"]) + ". 나머지는 검게 가립니다"


def _core(c):
    """놀이의 뼈대: 시민으로 운을 사고, 자기가 잡아 번 시민으로 또 사고, 쌓이면 진다."""
    odd = [k for k in c.bend if k not in BEND or not str(c.bend[k]).strip()]
    if odd:
        yield f"bend: {', '.join(odd)} - 풀 수 있는 것은 {', '.join(f'{k}({v})' for k, v in BEND.items())} 이고 까닭을 적습니다. 다른 기준은 놀 수 있는지를 재는 것이라 못 풉니다"
    ask = lambda k: f" 사용자가 바라면 bend.{k} 에 까닭을 적으세요"
    kinds = {t["id"]: slots(t) for t in c.tickets}
    if not 1 <= len(c.tickets) <= len(PADS):
        yield f"tickets: 1~{len(PADS)}종입니다. 비콘이 {len(PADS)}종류뿐입니다"
        return
    if len(c.tickets) < 3 and "few" not in c.bend:
        yield f"tickets: 복권이 {len(c.tickets)}종입니다. 세 종류는 되어야 무엇을 살지 고릅니다." + ask("few")
    if len(kinds) != len(c.tickets):
        yield "tickets: id 가 겹칩니다"
    for t in c.tickets:
        if size(t) not in SLOTS or min(slots(t).values()) < 1:
            yield f"복권 {t['id']}: 칸을 모두 더하면 {size(t)} 입니다. {', '.join(map(str, SLOTS))} 가운데 하나여야 합니다 (스위치로 고릅니다)"
        for k in slots(t):
            what, role, n = prize(k)
            if what == "unit" and role not in c.units:
                yield f"복권 {t['id']}: 모르는 상품 {k}"
        if t["cost"] not in range(1, 13):
            yield f"복권 {t['id']}: 값은 시민 1~12명입니다. 더 비싸면 비콘에 다 못 올라갑니다"
        back = c.back(t)
        if back >= t["cost"]:
            yield (f"tickets 의 {t['id']}: 연속 꽝에 돌려받는 것까지 시민이 평균 {back:.2f}명 나와 값 {t['cost']}명 이상입니다. 계속 사면 끝없이 "
                   "늘어납니다. citizens 칸이나 pity 의 citizens 를 줄이세요")
    if all(len(k) == 1 for k in kinds.values()) and "luck" not in c.bend:
        yield "tickets: 복권마다 나오는 것이 하나뿐입니다. 도박이 아니라 상점입니다." + ask("luck")
    if not any("none" not in k and any(prize(x)[0] == "unit" for x in k) and t["cost"] <= 2 for t in c.tickets for k in [kinds[t["id"]]]) \
            and "pity" not in c.d and "floor" not in c.bend:
        yield "tickets: 싸고 꽝 없는 유닛 복권도, 꽝 보상(pity)도 없습니다. 처음 몇 장이 꽝이면 아무것도 못 해 보고 집니다." + ask("floor")
    pity = c.d.get("pity")
    if pity and not (1 <= pity["blanks"] <= 10 and pity["citizens"] >= 1):
        yield "pity: 꽝 1~10번에 시민 1명 이상을 돌려줍니다. 없애려면 pity 를 빼세요"
    if pity and not any("none" in k for k in kinds.values()):
        yield "pity: 꽝이 있는 복권이 없어 나올 일이 없습니다. 빼세요"
    if "aid" in c.d and not 10 <= c.d["aid"] <= 200:
        yield "aid 는 10~200 입니다. 없애려면 aid 를 빼세요"
    gives = [w.get("gift", {}) for w in c.waves] + [x.get("prize", {}) for x in c.foes.values()] + [c.d["start"]]
    ore = any(prize(k)[0] == "minerals" for t in kinds.values() for k in t) or any(x.get("minerals") for x in gives) or "sell" in c.options
    use = "upgrades" in c.d or any(k in c.options for k in ("cut", "eud_haste"))
    if use and not ore:
        yield "미네랄이 나올 데가 없는데 쓸 데가 있습니다. 복권의 minerals, waves 의 gift, foes 의 prize, start.minerals 가운데 하나를 넣거나 upgrades 를 빼세요"
    if ore and not use:
        yield "미네랄이 나오는데 쓸 데가 없습니다. upgrades 나 options.cut 을 넣거나 미네랄을 빼세요"


def _units(c):
    owner, weapons = {}, {}
    if len(set(c.roles())) != len(c.roles()):
        yield "역할 이름이 겹칩니다 (citizen, units, foes)"
    for role in c.roles():
        unit = c.unit(role)
        if unit not in c.stats:
            yield f"{role}: 모르는 유닛 {unit}"
            return
        st = c.stats[unit]
        if unit in owner:
            yield f"{role}, {owner[unit]}: 같은 유닛 {unit}. 이름과 체력이 유닛 종류마다 하나라 섞입니다"
        owner[unit] = role
        if unit in scmap.CRASHING_UNITS or st["id"] >= 106 or unit in NO_WALK:
            yield f"{role}: {unit} - 놓을 수 없거나 스스로 움직이지 못합니다"
    if c.stats[c.unit("citizen")]["flyer"]:
        yield "citizen: 나는 유닛은 복권방 밖으로 나갑니다"
    for role in c.units:
        w, st = c.weapon(role), c.stats[c.unit(role)]
        if not w:
            yield f"{role}: {c.unit(role)} - 땅을 치는 무기가 없습니다(캐리어·리버는 인터셉터·스캐럽을 따로 만들어야 쏩니다). 쓸 수 있는 유닛은 `design.py --units`"
            continue
        if "Lurker" in c.unit(role):
            yield f"{role}: 럴커는 버로우해야 쏘는데 버로우를 열면 다른 저그 유닛에도 쓸데없는 버튼이 뜹니다"
        if w["range"] < GROUND_MIN and not st["flyer"]:
            yield f"{role}: {c.unit(role)} 의 사거리 {w['range'] / 32:.1f}칸으로는 길에 닿지 않습니다 (4칸 필요)"
        if w["upgrade"] not in YARD:
            yield f"{role}: {c.unit(role)} 의 공격은 업그레이드할 수 없습니다"
        for x in filter(None, (w, c.weapon(role, air=True))):
            if weapons.setdefault(x["weapon"], role) != role:
                yield f"{role}, {weapons[x['weapon']]}: 무기가 같아 피해를 따로 줄 수 없습니다"
    used = {prize(k)[1] for t in c.tickets for k in slots(t)}
    for role in set(c.units) - used - set(c.d["start"].get("units", [])):
        yield f"{role}: 어느 복권에서도 나오지 않습니다"
    pads = [t["pad"] for t in c.tickets]
    if set(pads) - set(PADS) or len(set(pads)) < len(pads):
        yield f"tickets: pad 는 복권마다 다른 비콘이어야 합니다. 이름표가 비콘 종류마다 하나입니다. {', '.join(PADS)}"
    shown = [c.show(t) for t in c.tickets]
    if len(set(shown)) < len(shown):
        yield "tickets: 견본(show)이 같은 복권이 있습니다. 복권마다 다른 유닛을 세워야 구별됩니다"
    for t in c.tickets:
        if c.show(t) not in c.stats:
            yield f"복권 {t['id']}: show 는 역할 이름이나 유닛 이름입니다"
    for role, x in c.foes.items():
        st = c.stats[x["unit"]]
        if st["permanent_cloak"] or "Dark Templar" in x["unit"]:
            yield f"foes.{role}: {x['unit']} - 늘 숨어 있어 아무도 못 칩니다"
        if not st["destroy_score"]:
            yield f"foes.{role}: {x['unit']} - 잡아도 킬 점수가 없어 시민이 늘지 않습니다"
        if st["flyer"] and sum(bool(c.weapon(r, air=True)) for r in c.units) < len(c.units) / 2:
            yield f"foes.{role}: {x['unit']} - 공중을 치는 당첨 유닛이 절반이 안 됩니다. 운으로 지게 됩니다"
        if not 1 <= x["hp"] <= 1000000 or not 0 <= x.get("armor", 0) <= 250:
            yield f"foes.{role}: hp 는 1~1000000, armor 는 0~250 입니다"
        if role not in {s["foe"] for w in c.waves for s in w["send"]}:
            yield f"foes.{role}: 어느 웨이브에도 안 나옵니다"
        yield from _gift(f"foes.{role}.prize", x)


def _gift(where, x, key="prize"):
    """잡거나 웨이브가 열릴 때 모두가 받는 것."""
    g = x.get(key)
    if g is not None and (not g or set(g) - {"citizens", "minerals"} or any(type(v) is not int or not 1 <= v <= 5000 for v in g.values())):
        yield f"{where}: citizens 와 minerals 가운데 줄 것만 1 이상으로 적습니다"


def _numbers(c):
    d, n = c.d, c.players
    if n not in range(1, MAX_HUMANS + 1):
        yield f"players 는 1~{MAX_HUMANS} 입니다"
        return
    if d["difficulty"]["level"] not in LEVELS:
        yield f"difficulty.level: {', '.join(f'{k}(이길 몫 {a:.0%}~{b:.0%})' for k, (a, b) in LEVELS.items())} 가운데 하나입니다"
    if not 1 <= c.seats <= n:
        yield f"difficulty.seats: 난이도를 맞출 사람 수입니다 (1~{n})"
    for key, table in (("win", WINS), ("pace", PACES)):
        if c.rules[key] not in table:
            yield f"rules.{key}: " + ", ".join(f"{k}({v})" for k, v in table.items()) + " 가운데 하나입니다"
    if not 0 <= c.rules["grace"] <= 60:
        yield "rules.grace: 한도를 넘은 채 이만큼 지나면 집니다. 0(바로 집니다)~60"
    if c.head:
        if not str(c.head.get("why", "")).strip() or len(c.head) < 2:
            yield "headcount: 사용자가 바랄 때만 씁니다. why 에 사용자가 한 말을, crowd·limit·cut·eud_haste 가운데 보정할 것을 적습니다"
        for k, v in c.head.items():
            if k != "why" and (len(v) != n or any(not isinstance(x, (int, float)) or x <= 0 for x in v) or k != "crowd" and any(type(x) is not int for x in v)):
                yield f"headcount.{k}: 1명~{n}명일 때의 값 {n}개입니다"
                return
            if k in ("cut", "eud_haste") and k not in c.options:
                yield f"headcount.{k}: options.{k} 를 켜지 않았습니다"
    if not all(10 <= c.limit(k) <= 600 for k in c.cases()):
        yield "limit: 10~600 입니다. 더 많으면 유닛이 너무 많아 못 나오는 유닛이 생깁니다"
    if not (len(d["warn"]) in (1, 2, 3) and all(0 < x < 1 for x in d["warn"]) and sorted(d["warn"]) == d["warn"]):
        yield "warn 은 한도의 몇 할인지 작은 것부터 1~3개입니다 (0과 1 사이)"
    if not 10 <= d["prep"] <= 300 or d["prep"] % 5:
        yield "prep 은 10~300 이고 5의 배수입니다. 화면 시계가 이 값에서 시작합니다"
    if not 1 <= d["kills_per_citizen"] <= 60:
        yield "kills_per_citizen 은 1~60 입니다"
    if not 1 <= d["start"]["citizens"] <= 60 or not 0 <= d["start"].get("minerals", 0) <= 50000:
        yield "start: citizens 는 1~60, minerals 는 0~50000 입니다"
    if "upgrades" in d:
        for where, up in (("upgrades", d["upgrades"]), *((f"upgrades.lines.{r}", x) for r, x in d["upgrades"].get("lines", {}).items())):
            role = where.rpartition(".")[2]
            if where != "upgrades" and role not in c.units:
                yield f"{where}: 그 갈래를 쓰는 당첨 유닛의 역할 이름으로 적습니다"
                continue
            if set(up) - {"bonus", "cost", "step", "max", "lines"}:
                yield f"{where}: bonus, cost, step, max 가운데 다르게 할 것만 적습니다"
            up = {**{"bonus": .1, "cost": 1, "step": 0, "max": 10}, **up}
            if not (.01 <= up["bonus"] <= 1 and 1 <= up["cost"] and 0 <= up["step"] and 1 <= up["max"] <= 255):
                yield f"{where}: bonus .01~1, cost 1 이상, step 0 이상, max 1~255 입니다"
    if not 2 <= len(c.waves) <= 40 or not 300 <= c.length() <= 6000:
        yield f"waves: {len(c.waves)}개에 한 판이 시계로 {c.length()} 입니다. 2~40개, 300~6000(실제 약 3~67분)까지 됩니다"
    if any(w.get("press") is not None for w in c.waves) and not all(isinstance(w.get("press"), (int, float)) and .02 <= w["press"] <= .95 for w in c.waves):
        yield "waves: press(가장 쌓였을 때 한도의 몫, .02~.95)는 모든 웨이브에 적거나 하나도 안 적습니다"
    for i, w in enumerate(c.waves, 1):
        yield from _gift(f"waves {i}번째.gift", w, "gift")
        if not 10 <= w["seconds"] <= 600 or w["seconds"] % 5:
            yield f"waves {i}번째: seconds 는 10~600 이고 5의 배수입니다. 화면 시계가 이 값에서 시작합니다"
        if not 0 <= w.get("rest", 0) < w["seconds"]:
            yield f"waves {i}번째: rest 는 웨이브 끝에 아무것도 안 나오는 시간이라 seconds 보다 작아야 합니다"
        if not 1 <= len(w["send"]) <= LANES:
            yield f"waves {i}번째: send 는 1~{LANES}줄입니다"
            continue
        for s in w["send"]:
            here = f"waves {i}번째의 {s['foe']}"
            if s["foe"] not in c.foes:
                yield f"{here}: foes 에 없습니다"
                continue
            if s["count"] < 1 or s.get("pack", 1) < 1 or set(c.gates(s)) - set(range(1, len(c.spawns) + 1)):
                yield f"{here}: count 와 pack 은 1 이상, caves 는 굴의 번호(1~{len(c.spawns)})입니다"
                continue
            if not 0 <= s.get("start", 0) < s.get("until", w["seconds"]) <= w["seconds"]:
                yield f"{here}: start 와 until 은 웨이브가 열린 뒤의 시간입니다 (0 <= start < until <= {w['seconds']})"
                continue
            for k in c.cases():
                x = c.lane(w, s, k)
                if x["last"] >= w["seconds"] * TICK or x["each"] > 60:
                    yield f"{here}: {x['total']}마리가 시간 안에 다 나오지 못하거나 한 굴에 {x['each']}기씩 몰립니다(60까지). pack 이나 count 를 고치세요"
            if "hold" in s and not (c.foes[s["foe"]].get("boss") and .05 <= s["hold"] <= .95):
                yield f"{here}: hold(나온 뒤 남은 시간 가운데 얼마나 버티는 보스인지)는 보스에만, .05~.95 로 적습니다"
            if s.get("must") and not c.foes[s["foe"]].get("boss"):
                yield f"{here}: must(이 웨이브 안에 못 잡으면 짐)는 foes 에 boss 라고 적은 적에만 씁니다"
    if c.rules["win"] == "boss":
        role, _ = c.final_boss()
        if not role:
            yield "rules.win 이 boss 인데 끝 웨이브에 보스가 없습니다. foes 에 boss: true 를 적고 끝 웨이브의 send 에 넣으세요"
        elif c.foes[role].get("prize") or any(s["foe"] == role for w in c.waves[:-1] for s in w["send"]):
            yield f"foes.{role}: 잡으면 이기는 보스는 끝 웨이브에만 나오고 prize 가 없어야 합니다"
    m = c.map
    if not m["reveal"] or set(m["reveal"]) - set(REVEALS):
        yield "map.reveal: 처음부터 보일 곳입니다. " + ", ".join(f"{k}({v})" for k, v in REVEALS.items())
    elif "all" in m["reveal"] and "reveal" not in c.bend:
        yield "map.reveal: 맵 전체를 처음부터 보여 주려면 bend.reveal 에 까닭을 적으세요"
    elif "shop" not in m["reveal"] and "all" not in m["reveal"]:
        yield "map.reveal: 복권방(shop)은 처음부터 보여야 비콘을 고릅니다"
    screen = c.screen
    if set(screen.get("boss", [])) - {"ping", "view"}:
        yield "screen.boss: 보스가 나올 때의 화면입니다. ping(미니맵에 표시), view(그 굴로 화면 이동) 가운데 고릅니다"
    if set(screen.get("sounds", {})) - set(SOUNDS) or any(not str(x).lower().endswith(".wav") for x in screen.get("sounds", {}).values()):
        yield f"screen.sounds: {', '.join(SOUNDS)} 의 소리를 스타에 원래 있는 .wav 경로로 바꿉니다"


def line_faults(where, x, may, blank=False):
    """글 한 토막의 문제. may 는 늘 쓸 수 있는 것 말고 이 글에서 더 쓸 수 있는 칸이다."""
    if not x.strip() and not blank:
        yield f"{where}: 빈 글이 있습니다"
    odd = {f for _, f, _, _ in string.Formatter().parse(x) if f} - {"waves", "players", "kills", "citizen", "blanks", "citizens"} - set(may)
    if odd:
        yield f"{where}: 쓸 수 없는 칸 {{{', '.join(sorted(odd))}}}"
    if re.search(r"\d\s*(분|초)", x):
        yield (f"{where}: 시간을 숫자로 적었습니다: {x[:30]!r}. 화면 시계는 실제 초보다 빨리 줄어 글과 어긋납니다. "
               "시간은 빼거나 wave 글에서 {clock} (시계가 시작하는 숫자)을 쓰세요")
    if '"' in x:
        yield f"{where}: 큰따옴표를 쓸 수 없습니다"
    if re.search(r"을\(를\)|를\(을\)|이\(가\)|가\(이\)|은\(는\)|는\(은\)|과\(와\)|와\(과\)|\(으\)로", x):
        yield f"{where}: 조사가 둘 다 나옵니다: {x!r}"
    if any(len(re.sub(r"[\x00-\x1f]", "", ln)) > 70 for ln in x.splitlines()):
        yield f"{where}: 한 줄은 70자까지입니다. 화면에서 잘립니다: {x[:30]!r}…"


def plain(x):
    """색 부호를 뺀 글. 줄바꿈은 남긴다."""
    return re.sub(r"[\x00-\x09\x0b\x0c\x0e-\x1f]", "", x)


def _colors(c):
    """게임 안 글이 색만 봐도 갈리는가. 색의 뜻은 NOTES.md 의 "글자 색" 에 있다."""
    th, picked = c.theme, c.options.items()
    told = {f"messages.{k}": "".join(strings(v)) for k, v in th["messages"].items() if k in MESSAGES and k not in ("start", "leaderboard")}
    told.update({f"messages.start 의 {i}번째": x for i, x in enumerate(th["messages"]["start"], 1)})
    told.update({f"options.{n}.text.{k}": s for n, x in picked for k, s in x["text"].items() if k not in options.NO_COLOR + options.GOALS})
    goal = "".join(strings(th["objectives"]))
    ingame = [*told.items(), ("objectives", goal), ("odds_line", th["odds_line"]),
              *((f"options.{n}.text.{k}", x["text"][k]) for n, x in picked for k in options.GOALS if k in x["text"])]
    for where, x in ingame:
        odd = sorted({ch for ch in x if plain(ch) == ""} - set(COLORS))
        if odd:
            yield f"{where}: {', '.join(f'0x{ord(ch):02X}' for ch in odd)} 은 쓰지 않습니다. 게임 안 글의 색은 {', '.join(f'0x{ord(k):02X} {v}' for k, v in COLORS.items())} 뿐입니다"
    outside = [*((k, x) for k in TEXTS if k not in ("messages", "objectives", "odds_line") for x in strings(th[k])), ("messages.leaderboard", th["messages"]["leaderboard"]),
               *((f"options.{n}.text.{k}", x["text"][k]) for n, x in picked for k in options.NO_COLOR if k in x["text"])]
    for where in dict.fromkeys(where for where, x in outside if plain(x) != x):
        yield f"{where}: 색 부호를 빼세요. 대기실·브리핑·순위표는 색이 다르게 나오고, 이름은 다른 글 속에 끼어 색이 샙니다"
    lack = [f"{what} {COLORS[ch]}(0x{ord(ch):02X})" for ch, what in GOAL_COLORS.items() if ch not in goal]
    if lack:
        yield f"objectives: 임무 창에서 이기고 지는 법이 색으로 갈려야 합니다. 없는 것: {', '.join(lack)}"
    lit = sum(any(ch in x for ch in GOAL_COLORS) for x in told.values())
    if lit * 2 < len(told):
        yield f"알리는 글 {len(told)}개 가운데 노랑·빨강·초록으로 띄운 것이 {lit}개뿐입니다. 절반은 넘기세요"


def _needed(c):
    """이 설계에서 나올 일이 있는 글."""
    kinds = {k for t in c.tickets for k in slots(t)}
    sends = [s for w in c.waves for s in w["send"]]
    skip = {"blank": "none" not in kinds, "pity": "pity" not in c.d, "aid": "aid" not in c.d, "jackpot": not c.d.get("jackpots"),
            "boss": not any(x.get("boss") for x in c.foes.values()), "felled": not any(x.get("prize") for x in c.foes.values()),
            "gift": not any(w.get("gift") for w in c.waves), "late": c.rules["win"] == "time" and not any(s.get("must") for s in sends),
            "grace": not c.rules["grace"], "next": len(c.waves) < 2}
    return {k for k in MESSAGES if not skip.get(k)}


def _texts(c):
    th, d = c.theme, c.d
    need = _needed(c)
    miss = [k for k in TEXTS if k not in th] + [f"messages.{k}" for k in MESSAGES if k in need and k not in th.get("messages", {})]
    miss += [f"tickets.{t['id']}" for t in c.tickets if t["id"] not in th.get("tickets", {})]
    if miss:
        yield "theme 에 빠진 글: " + ", ".join(miss)
        return
    if len(str(d["concept"])) < 10 or not 2 <= len(d["choices"]) <= 3:
        yield "concept 는 한 문장, choices 는 2~3개를 적습니다. 수치를 정하기 전에 먼저 적으세요"
    if th["messages"].keys() - MESSAGES.keys():
        yield f"messages: 모르는 글 {', '.join(sorted(th['messages'].keys() - MESSAGES.keys()))}"
    for key, s in [*((k, th[k]) for k in TEXTS), *((f"messages.{k}", th["messages"][k]) for k in MESSAGES if k in th["messages"])]:
        if key == "messages":
            continue
        for x in strings(s):
            yield from line_faults(f"theme {key}", x, TEXTS.get(key) or MESSAGES.get(key.partition(".")[2]) or (), key == "join")
    if not isinstance(th["messages"]["start"], list) or not 2 <= len(th["messages"]["start"]) <= 8:
        yield "messages.start 는 2~8줄입니다. 무엇을 하고 어떻게 이기고 지는지 알려 줍니다"
    if "{cost}" not in th["pad"] or "{ticket}" not in th["pad"]:
        yield "pad 에는 {ticket} 과 {cost} 가 있어야 합니다. 비콘을 누르면 이 이름이 나옵니다. 긁기 전에 시민이 몇 명 드는지 알아야 합니다"
    if "{limit}" not in th["messages"]["warn"] or "{limit}" not in th["messages"]["leaderboard"]:
        yield "warn 과 leaderboard 에는 {limit} 가 있어야 언제 지는지 압니다"
    yield from _colors(c)


# --- 예시와 견주기 ---

ALIKE = {"길 모양": .95, "웨이브의 적": .7, "복권의 칸": .5, "당첨 유닛": .7, "글": .2}      # 이만큼 넘게 같으면 베낀 것으로 본다


def outline(path):
    """길을 고르게 나눈 24점. 가운데를 0 으로, 크기를 1 로 맞춘다."""
    sides = list(zip(path, path[1:] + path[:1]))
    total, out = sum(math.dist(a, b) for a, b in sides), []
    for i in range(24):
        left = total * i / 24
        for a, b in sides:
            if left <= math.dist(a, b):
                t = left / (math.dist(a, b) or 1)
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                break
            left -= math.dist(a, b)
    cx, cy = (sum(p[i] for p in out) / len(out) for i in (0, 1))
    size = math.sqrt(sum((x - cx) ** 2 + (y - cy) ** 2 for x, y in out) / len(out))
    return [((x - cx) / size, (y - cy) / size) for x, y in out]


def same_path(a, b):
    """두 길이 얼마나 같은가(0~1). 돌리거나 뒤집은 것, 시작점이 다른 것도 같은 것으로 센다."""
    a, b, best = outline(a), outline(b), 9.
    for flip in (1, -1):
        for turn in range(4):
            pts = [(x * flip, y) for x, y in b]
            for _ in range(turn):
                pts = [(-y, x) for x, y in pts]
            far = [min(math.dist(p, q) for q in pts) for p in a] + [min(math.dist(p, q) for q in a) for p in pts]
            best = min(best, sum(far) / len(far))
    return max(0., 1 - max(0., best - .08))                      # 점을 뜬 간격만큼은 0 으로 본다


def alike(c, other):
    """예시 other 와 같은 몫."""
    d, o = c.d, other.d

    def share(mine, theirs):
        theirs, hit = list(theirs), 0
        for x in (mine := list(mine)):
            if x in theirs:
                theirs.remove(x)
                hit += 1
        return hit / max(1, len(mine))

    def lines(th):
        return {re.sub(r"[\x00-\x1f]", "", x) for k, x in th.items() if k not in ("names", "tickets", "blank", "citizens", "minerals", "many", "pad", "odds_line", "odds_item", "join") for x in strings(x)}
    power = lambda d: lambda k: k if prize(k)[0] != "unit" else round(d["units"][prize(k)[1]]["power"]) * prize(k)[2]        # 역할 이름만 바꾼 것을 가려낸다
    kinds = lambda d: [(t["cost"], tuple(sorted((str(power(d)(k)), n / size(t)) for k, n in slots(t).items()))) for t in d["tickets"]]
    return {"길 모양": same_path(d["places"]["path"], o["places"]["path"]), "웨이브의 적": share([x["unit"] for x in d["foes"].values()], [x["unit"] for x in o["foes"].values()]),
            "복권의 칸": share(kinds(d), kinds(o)), "당첨 유닛": share([u["unit"] for u in d["units"].values()], [u["unit"] for u in o["units"].values()]),
            "글": share(lines(c.theme), lines(other.theme))}


def copied(c):
    """examples/ 의 설계를 베낀 곳. 예시 자신은 자기와 견주지 않는다."""
    if "copy" in c.bend:
        return
    for path in sorted(glob.glob(os.path.join(HERE, "examples", "*", "design.json"))):
        if os.path.realpath(path) == getattr(c, "source", None):
            continue
        name = os.path.basename(os.path.dirname(path))
        hit = {k: v for k, v in alike(c, load(argparse.Namespace(design=path, theme=None, unit=[]), strict=False)).items() if v > ALIKE[k]}
        if hit:
            yield f"예시 {name} 와 너무 같습니다: " + ", ".join(f"{k} {v:.0%} (기준 {ALIKE[k]:.0%} 이하)" for k, v in hit.items()) + ". 새로 짜세요"


# --- 목록 보기 ---

GROUP = {7: "테란 보병", 8: "테란 차량", 9: "테란 비행", 11: "저그 원거리", 12: "저그 비행", 13: "프로토스 지상", 14: "프로토스 비행"}


def unit_table():
    """당첨 유닛으로 쓸 수 있는 것과 못 쓰는 것. (이름, 사거리, 나는가, 공중을 치는가, 업그레이드, 무기) / (이름, 까닭)"""
    stats = unit_stats()
    good, no = [], []
    for i, v in ((int(i), v) for i, v in stats.items() if int(i) < 106):
        w = stats[str(v["subunit1"])] if v["ground_weapon"] >= 130 and v["air_weapon"] >= 130 and v["subunit1"] != 228 else v
        if v["name"] in NO_WALK or v["name"] in scmap.CRASHING_UNITS or "Turret" in v["name"] or "Unused" in v["name"] or i in (73, 85):
            continue
        why = ("인터셉터·스캐럽을 돈 주고 만들어야 쏜다" if re.search("Carrier|Reaver", v["name"]) else
               "공중만 친다" if w["ground_weapon"] >= 130 > w["air_weapon"] else "공격하지 않는다" if w["ground_weapon"] >= 130 else
               "버로우해야 쏜다" if "Lurker" in v["name"] else
               f"사거리 {w['ground_range'] / 32:.1f}칸이라 길에 안 닿는다" if w["ground_range"] < GROUND_MIN and not v["flyer"] else
               "공격 업그레이드가 없다" if w["ground_dmg_upgrade"] not in YARD else "")
        if why:
            no.append((v["name"], why))
        else:
            good.append((v["name"], w["ground_range"] / 32, bool(v["flyer"]), w["air_weapon"] < 130, w["ground_dmg_upgrade"], w["ground_weapon"]))
    return good, no


def main():
    ap = argparse.ArgumentParser(description="설계의 값과 글만 빠르게 검사한다. --units 는 쓸 수 있는 유닛 목록을 보여 준다")
    add_options(ap)
    ap.add_argument("--units", action="store_true")
    a = ap.parse_args()
    if a.units:
        good, no = unit_table()
        for name, reach, fly, air, up, gun in sorted(good, key=lambda x: (x[4], x[1])):
            print(f"{name:34s} 사거리 {reach:3.1f}칸 {'날아다님' if fly else '지상    '} {'지상·공중' if air else '지상만   '} {GROUP[up]} (무기 {gun})")
        print("\n당첨 유닛으로 못 쓰는 것")
        for name, why in no:
            print(f"{name:34s} {why}")
        return
    c = load(a, strict=False)
    if not c.broken():
        print(c.yard_note())
        print("\n".join(f"  알림: {x}" for x in notes(c)))
    bad = c.bad + list(copied(c))
    print("\n".join(f"  - {b}" for b in bad) or "값과 글 검사 통과. 지형은 land.py, 난이도는 balance.py 로 봅니다")
    raise SystemExit(bool(bad))


import options  # noqa: E402  이 파일의 이름을 쓰므로 끝에서 부른다

if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        raise SystemExit(f"실패: {e}")
