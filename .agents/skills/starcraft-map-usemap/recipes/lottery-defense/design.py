"""설계 파일을 읽고, 원본의 핵심에서 벗어나거나 놀이가 깨지는 값을 걸러 낸다.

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
SLOTS = 8                            # 스위치 셋 = 여덟 갈래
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
         "players": (0, int, f"사람 수 (2~{MAX_HUMANS})"), "map": (0, dict, "크기·타일셋·칠할 지형"),
         "places": (0, dict, "적의 길, 나오는 굴, 유닛 자리, 복권방, 업그레이드 마당"),
         "units": (0, dict, "당첨 유닛의 역할·종류·화력"), "start": (0, dict, "처음 받는 시민과 유닛"),
         "tickets": (0, list, "복권 4~6종의 값과 여덟 칸"), "jackpots": (1, list, "모두에게 알릴 상품"),
         "pity": (0, dict, "꽝이 이어질 때 돌려줄 시민"), "aid": (0, int, "시민이 한 명도 없을 때 몇 초(타이머) 뒤 1명을 줄지"),
         "upgrades": (0, dict, "업그레이드 값과 오르는 폭"), "kills_per_citizen": (0, int, "몇 마리를 잡을 때마다 시민 1명인지"),
         "prep": (0, int, "첫 적이 나올 때까지의 시간"), "waves": (0, list, "웨이브마다 적·체력·수·시간"),
         "crowd": (0, list, "사람 수에 따른 적의 배수"), "limit": (0, list, "사람 수에 따른 패배 한도"),
         "warn": (0, list, "한도의 몇 할에서 알릴지"), "theme": (0, (str, dict), "맵에 나오는 글 전부"),
         "options": (1, dict, "선택 항목")},
    "map": {"size": (0, list, ""), "tileset": (0, str, ""), "ground": (0, str, ""), "paint": (0, list, ""), "order": (1, list, ""),
            "wobble": (1, list, ""), "doodads": (1, list, "")},
    "map.paint[]": {"terrain": (0, str, ""), "shape": (0, str, ""), "at": (1, list, ""), "r": (1, list, ""), "power": (1, (int, float), ""),
                    "width": (1, (int, float), ""), "points": (1, list, ""), "closed": (1, bool, ""), "wobble": (1, (int, float), "")},
    "places": {"path": (0, list, ""), "way_size": (1, list, ""), "spawns": (0, list, ""), "drops": (0, list, ""), "homes": (0, list, ""),
               "yards": (0, list, ""), "yard_columns": (1, int, "")},
    "places.spawns[]": {"at": (0, list, ""), "to": (0, int, "")},
    "units{}": {"unit": (0, str, ""), "power": (0, (int, float), "")},
    "start": {"citizens": (0, int, ""), "unit": (0, str, ""), "units": (1, list, "")},
    "tickets[]": {"id": (0, str, ""), "cost": (0, int, ""), "slots": (0, list, ""), "pad": (0, str, ""), "at": (0, list, ""),
                  "show": (0, str, ""), "show_at": (0, list, "")},
    "pity": {"blanks": (0, int, ""), "citizens": (0, int, "")},
    "upgrades": {"bonus": (0, (int, float), ""), "cost": (0, int, ""), "step": (0, int, ""), "max": (0, int, "")},
    "waves[]": {"id": (0, str, ""), "unit": (0, str, ""), "hp": (0, int, ""), "count": (0, int, ""), "seconds": (0, int, "")}}
SHAPES = {"ellipse": ("at", "r"), "ring": ("at", "r", "width"), "line": ("points", "width"), "poly": ("points",)}
NEED = {k: v[2] for k, v in FIELDS[""].items() if not v[0]}
TEXTS = {"title": (), "description": ("waves", "players"), "forces": (), "names": (), "tickets": (), "blank": (), "citizens": ("n",),
         "minerals": ("n",), "many": ("name", "n"), "pad": ("ticket", "cost"), "odds_line": ("ticket", "cost", "odds"),
         "odds_item": ("prize", "n"), "join": (), "messages": (), "objectives": (), "briefing": ()}
MESSAGES = {"start": (), "wave": ("n", "name", "clock"), "wave_last": ("n", "name", "clock"), "next": ("name",),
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
        self.players, self.places, self.map = data["players"], data["places"], data["map"]
        self.tileset = TILESETS.index(self.map["tileset"])
        self.w, self.h = self.map["size"]
        self.spawns = self.places["spawns"]
        self.options = data.get("options", {})

    # -- 유닛 --
    def roles(self):
        return ["citizen", *self.units, *(w["id"] for w in self.waves)]

    def slot(self, role):
        if role == "citizen":
            return self.d["start"]
        if role in self.units:
            return self.units[role]
        for w in self.waves:
            if w["id"] == role:
                return w
        raise CliError(f"모르는 역할 '{role}'. 쓸 수 있는 역할: {', '.join(self.roles())}")

    def unit(self, role):
        return self.slot(role)["unit"]

    def back(self, t):
        """이 복권만 계속 살 때 한 장에 돌아오는 시민의 평균. 꽝이 이어져 돌려받는 몫을 넣는다."""
        blank, pity = t["slots"].count("none") / SLOTS, self.d["pity"]
        streak = blank ** pity["blanks"] * (1 - blank) / (1 - blank ** pity["blanks"]) if blank < 1 else 1 / pity["blanks"]
        return sum(prize(k)[2] for k in t["slots"] if prize(k)[0] == "citizens") / SLOTS + streak * pity["citizens"]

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
                "damage": damage, "bonus": max(1, round(damage * self.d["upgrades"]["bonus"])), "upgrade": w[k + "_dmg_upgrade"]}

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

    def upgrades(self):
        """당첨 유닛이 받는 공격 업그레이드 번호."""
        return sorted({self.weapon(r)["upgrade"] for r in self.units})

    def yard(self):
        """한 사람 마당에 놓을 건물."""
        out = []
        for u in self.upgrades():
            out += [b for b in YARD[u] if b not in out]
        return out + (["Protoss Pylon"] if any(b.startswith("Protoss") for b in out) else [])

    def broken(self):
        """모르는 유닛이나 무기 없는 유닛, 어긋난 개수가 있어 지형과 난이도를 잴 수 없는가."""
        try:
            self.upgrades(), self.yard()
            for r in self.roles():
                self.stats[self.unit(r)]
            kinds = [prize(k) for t in self.tickets for k in t["slots"]]
            return not (all(len(t["slots"]) == SLOTS for t in self.tickets) and all(k != "unit" or role in self.units for k, role, _ in kinds)
                        and len(self.d["crowd"]) == len(self.d["limit"]) == self.players and set(self.upgrades()) <= set(YARD))
        except (KeyError, TypeError, CliError):
            return True

    def yard_note(self):
        return f"업그레이드 건물은 한 사람에 {len(self.yard())}채: " + ", ".join(self.yard())

    def yard_spots(self, p):
        """(건물, 가운데 x, y). 4x3 칸으로 나눠 columns 개씩 놓는다."""
        x, y = self.places["yards"][p - 1]
        n = self.places.get("yard_columns", 2)
        return [(b, x + 2 + 4 * (i % n), y + 1.5 + 3 * (i // n)) for i, b in enumerate(self.yard())]

    def techs(self):
        have = {d["unit"] for d in self.units.values()}
        return [t for t, who in TECHS.items() if have & set(who)]

    # -- 웨이브 --
    def total(self, w, seats):
        """seats 명일 때 이 웨이브에 나오는 적. 굴마다 같은 수가 나온다."""
        n = len(self.spawns)
        return max(1, round(w["count"] * self.d["crowd"][seats - 1] / n)) * n

    def gap(self, w, seats):
        """한 번 나오고 다음에 나올 때까지의 트리거 바퀴."""
        return max(1, int(w["seconds"] * TICK * .95 / (self.total(w, seats) / len(self.spawns))))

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
        base = {"waves": len(self.waves), "players": self.players, "kills": self.d["kills_per_citizen"], "citizen": self.name("citizen"), "blanks": self.d["pity"]["blanks"], "citizens": self.d["pity"]["citizens"]}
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

    def odds(self, t):
        """확률표 한 줄. 칸을 세어 만들므로 늘 실제 확률과 같다."""
        seen = {}
        for k in t["slots"]:
            seen[k] = seen.get(k, 0) + 1
        items = [self.text(self.theme["odds_item"], prize=self.prize_name(k), n=n) for k, n in seen.items()]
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
        spec, here = FIELDS[re.sub(r"\[\d+\]", "[]", re.sub(r"^units\..*", "units{}", where))], where + "." if where else ""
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
    for k in ("map", "places", "start", "pity", "upgrades"):
        yield from look(k, data[k])
    for role, x in data["units"].items():
        yield from look(f"units.{role}", x)
    lists = {"tickets": data["tickets"], "waves": data["waves"], "map.paint": data["map"].get("paint"), "places.spawns": data["places"].get("spawns")}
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


def _core(c):
    """원본의 핵심: 여섯 갈래 복권 중 무엇을 살지, 자기가 잡아 번 시민으로, 끝까지 버티기."""
    kinds = {t["id"]: {prize(k)[0] for k in t["slots"]} - {"none"} for t in c.tickets}
    if not 4 <= len(c.tickets) <= len(PADS):
        yield f"tickets: 복권이 {len(c.tickets)}종입니다. 4~{len(PADS)}종이어야 무엇을 살지 고르는 놀이가 됩니다"
    if len({x["id"] for x in c.tickets}) != len(c.tickets):
        yield "tickets: id 가 겹칩니다"
    for t in c.tickets:
        if len(t["slots"]) != SLOTS:
            yield f"복권 {t['id']}: 칸은 {SLOTS}개여야 합니다 (스위치 셋 = 여덟 갈래)"
        for k in t["slots"]:
            what, role, _ = prize(k)
            if what == "unit" and role not in c.units:
                yield f"복권 {t['id']}: 모르는 상품 {k}"
        if t["cost"] not in range(1, 13):
            yield f"복권 {t['id']}: 값은 시민 1~12명입니다. 더 비싸면 비콘에 다 못 올라갑니다"
        back = c.back(t)
        if back >= t["cost"]:
            yield (f"tickets 의 {t['id']}: 연속 꽝에 돌려받는 것까지 시민이 평균 {back:.2f}명 나와 값 {t['cost']}명 이상입니다. 계속 사면 끝없이 "
                   "늘어납니다. citizens 칸이나 pity 의 citizens 를 줄이세요")
    if not any(t["cost"] == 1 and kinds[t["id"]] == {"unit"} and "none" not in t["slots"] for t in c.tickets):
        yield "tickets: 시민 1명짜리 꽝 없는 유닛 복권이 있어야 합니다. 운이 나빠도 막을 수 있게 하는 바닥입니다"
    for need, what in (("minerals", "미네랄 복권(업그레이드 돈)"), ("citizens", "시민 복권(불리기)")):
        if not any(need in k for k in kinds.values()):
            yield f"tickets: {what} 이 없습니다. 유닛을 살지, 업그레이드를 할지, 시민을 불릴지가 이 놀이의 고민입니다"
    if len({t["cost"] for t in c.tickets}) < 3 or max(t["cost"] for t in c.tickets) < 3:
        yield "tickets: 값이 세 가지는 되고 3명 이상짜리가 있어야 지금 살지 모을지 고민합니다"
    if not any("none" in t["slots"] for t in c.tickets):
        yield "tickets: 꽝이 하나도 없습니다. 도박이 아니게 됩니다"
    if not (2 <= c.d["pity"]["blanks"] <= 6 and c.d["pity"]["citizens"] >= 1):
        yield "pity: 꽝 2~6번에 시민 1명 이상을 돌려줍니다"
    if not 20 <= c.d["aid"] <= 90:
        yield "aid 는 20~90 입니다. 운 나쁜 사람이 이보다 오래 구경만 하면 안 되고, 너무 짧으면 잡지 않아도 시민이 옵니다"
    if not 1300 <= c.length() <= 2700:
        yield (f"waves: 한 판이 타이머 {c.length()} 입니다. 1300~2700 (실제 15~30분) 안으로 맞추세요. "
               "원본은 2100 입니다")
    if not 8 <= len(c.waves) <= 20:
        yield f"waves: {len(c.waves)}개입니다. 8~20개로 하세요"


def _units(c):
    owner, weapons = {}, {}
    if len(set(c.roles())) != len(c.roles()):
        yield "역할 이름이 겹칩니다 (citizen, units, waves 의 id)"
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
    used = {prize(k)[1] for t in c.tickets for k in t["slots"]}
    for role in set(c.units) - used - set(c.d["start"].get("units", [])):
        yield f"{role}: 어느 복권에서도 나오지 않습니다"
    pads = [t["pad"] for t in c.tickets]
    if set(pads) - set(PADS) or len(set(pads)) < len(pads):
        yield f"tickets: pad 는 복권마다 다른 비콘이어야 합니다. 이름표가 비콘 종류마다 하나입니다. {', '.join(PADS)}"
    elif len(c.tickets) > 1:
        for t in c.tickets:
            near = min((x for x in c.tickets if x is not t), key=lambda x: math.dist(x["at"], t["at"]))
            if near["pad"].split()[0] == t["pad"].split()[0] and t["id"] < near["id"]:
                yield (f"tickets 의 {t['id']}, {near['id']}: 가장 가까운 두 비콘이 같은 종족({t['pad'].split()[0]})이라 비슷해 보입니다. "
                       "pad 를 바꿔 옆에는 다른 종족 비콘이 오게 하세요")
    shown = [c.show(t) for t in c.tickets]
    if len(set(shown)) < len(shown):
        yield "tickets: 견본(show)이 같은 복권이 있습니다. 복권마다 다른 유닛을 세워야 구별됩니다"
    for t in c.tickets:
        if c.show(t) not in c.stats:
            yield f"복권 {t['id']}: show 는 역할 이름이나 유닛 이름입니다"
    for x in c.waves:
        st = c.stats[x["unit"]]
        if st["permanent_cloak"] or "Dark Templar" in x["unit"]:
            yield f"{x['id']}: {x['unit']} - 늘 숨어 있어 아무도 못 칩니다"
        if not st["destroy_score"]:
            yield f"{x['id']}: {x['unit']} - 잡아도 킬 점수가 없어 시민이 늘지 않습니다"
        if st["flyer"] and sum(bool(c.weapon(r, air=True)) for r in c.units) < len(c.units) / 2:
            yield f"{x['id']}: {x['unit']} - 공중을 치는 당첨 유닛이 절반이 안 됩니다. 운으로 지게 됩니다"


def _numbers(c):
    d, n = c.d, c.players
    if n not in range(2, MAX_HUMANS + 1):
        yield f"players 는 2~{MAX_HUMANS} 입니다"
        return
    for key in ("crowd", "limit"):
        if len(d[key]) != n or min(d[key]) <= 0 or sorted(d[key]) != d[key]:
            yield f"{key} 는 1명~{n}명일 때의 값 {n}개이고 사람이 늘 때 줄지 않습니다"
            return
    if d["crowd"][0] != 1:
        yield "crowd 의 첫 값은 1 입니다. 혼자일 때 적의 수는 waves 의 count 로 정합니다"
    if max(d["limit"]) > 500:
        yield "limit: 500 을 넘기면 유닛이 너무 많아 못 나오는 유닛이 생깁니다"
    if not (len(d["warn"]) in (1, 2, 3) and all(0 < x < 1 for x in d["warn"]) and sorted(d["warn"]) == d["warn"]):
        yield "warn 은 한도의 몇 할인지 작은 것부터 1~3개입니다 (0과 1 사이)"
    if not 15 <= d["prep"] <= 90:
        yield "prep 은 15~90 입니다. 너무 길면 할 일 없이 기다립니다"
    if d["prep"] % 5:
        yield "prep 은 5의 배수로 적습니다. 화면 시계가 이 값에서 시작합니다"
    if not 3 <= d["kills_per_citizen"] <= 15:
        yield "kills_per_citizen 은 3~15 입니다. 사람 수와 상관없이 하나만 적습니다"
    if not 5 <= d["start"]["citizens"] <= 20:
        yield "start.citizens 는 5~20 입니다"
    each = [d["crowd"][k] / (k + 1) for k in range(n)]
    if max(each) > min(each) * 1.35:
        yield "crowd: 사람 수로 나눈 값(한 사람이 버는 시민)이 35% 넘게 차이 납니다. " + ", ".join(f"{k + 1}명 {v:.2f}" for k, v in enumerate(each))
    up = d["upgrades"]
    if not (.02 <= up["bonus"] <= .3 and 1 <= up["cost"] and 0 <= up["step"] and 10 <= up["max"] <= 255):
        yield "upgrades: bonus .02~.3, cost 1 이상, step 0 이상, max 10~255 입니다"
    for w in c.waves:
        if not 60 <= w["seconds"] <= 300:
            yield f"{w['id']}: seconds 는 60~300 입니다"
        if w["seconds"] % 5:
            yield f"{w['id']}: seconds 는 5의 배수로 적습니다. 화면 시계가 이 값에서 시작합니다"
        if not 1 <= w["hp"] <= 200000:
            yield f"{w['id']}: hp 는 1~200000 입니다"
        for k in range(1, n + 1):
            if c.total(w, k) / len(c.spawns) > w["seconds"] * TICK * .95:
                yield f"{w['id']}: {k}명일 때 {c.total(w, k)}마리가 시간 안에 다 나오지 못합니다"
    if any(b["hp"] < a["hp"] * .6 for a, b in zip(c.waves, c.waves[1:])):
        yield "waves: 앞 웨이브보다 체력이 40% 넘게 줄어드는 곳이 있습니다. 긴장이 풀립니다"
    if c.waves[-1]["hp"] * c.waves[-1]["count"] / c.waves[-1]["seconds"] < 6 * c.waves[0]["hp"] * c.waves[0]["count"] / c.waves[0]["seconds"]:
        yield "waves: 끝 웨이브가 첫 웨이브보다 여섯 배는 세야 커지는 맛이 있습니다"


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


def _texts(c):
    th, d = c.theme, c.d
    miss = [k for k in TEXTS if k not in th] + [f"messages.{k}" for k in MESSAGES if k not in th.get("messages", {})]
    miss += [f"tickets.{t['id']}" for t in c.tickets if t["id"] not in th.get("tickets", {})]
    if miss:
        yield "theme 에 빠진 글: " + ", ".join(miss)
        return
    if len(str(d["concept"])) < 10 or not 2 <= len(d["choices"]) <= 3:
        yield "concept 는 한 문장, choices 는 2~3개를 적습니다. 수치를 정하기 전에 먼저 적으세요"
    for key, s in [*((k, th[k]) for k in TEXTS), *((f"messages.{k}", th["messages"][k]) for k in MESSAGES)]:
        if key == "messages":
            continue
        for x in strings(s):
            yield from line_faults(f"theme {key}", x, TEXTS.get(key) or MESSAGES.get(key.partition(".")[2]) or (), key == "join")
    if not isinstance(th["messages"]["start"], list) or not 3 <= len(th["messages"]["start"]) <= 6:
        yield "messages.start 는 3~6줄입니다. 무엇을 하고 어떻게 이기고 지는지 알려 줍니다"
    if "{cost}" not in th["pad"] or "{ticket}" not in th["pad"]:
        yield "pad 에는 {ticket} 과 {cost} 가 있어야 합니다. 비콘을 누르면 이 이름이 나옵니다. 긁기 전에 시민이 몇 명 드는지 알아야 합니다"
    if "{limit}" not in th["messages"]["warn"] or "{limit}" not in th["messages"]["leaderboard"]:
        yield "warn 과 leaderboard 에는 {limit} 가 있어야 언제 지는지 압니다"
    yield from _colors(c)


# --- 예시와 견주기 ---

ALIKE = {"길 모양": .95, "웨이브의 적": .7, "복권의 여덟 칸": .5, "당첨 유닛": .7, "글": .2}      # 이만큼 넘게 같으면 베낀 것으로 본다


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
        return {re.sub(r"[\x00-\x1f]", "", x) for k, x in th.items() if k not in ("names", "tickets", "blank", "citizens", "join") for x in strings(x)}
    power = lambda d: lambda k: k if prize(k)[0] != "unit" else round(d["units"][prize(k)[1]]["power"]) * prize(k)[2]        # 역할 이름만 바꾼 것을 가려낸다
    slots = lambda d: [(t["cost"], tuple(sorted(map(str, map(power(d), t["slots"]))))) for t in d["tickets"]]
    return {"길 모양": same_path(d["places"]["path"], o["places"]["path"]), "웨이브의 적": share([w["unit"] for w in d["waves"]], [w["unit"] for w in o["waves"]]),
            "복권의 여덟 칸": share(slots(d), slots(o)), "당첨 유닛": share([u["unit"] for u in d["units"].values()], [u["unit"] for u in o["units"].values()]),
            "글": share(lines(c.theme), lines(other.theme))}


def copied(c):
    """examples/ 의 설계를 베낀 곳. 예시 자신은 자기와 견주지 않는다."""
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
    bad = c.bad + list(copied(c))
    print("\n".join(f"  - {b}" for b in bad) or "값과 글 검사 통과. 지형은 land.py, 난이도는 balance.py 로 봅니다")
    raise SystemExit(bool(bad))


import options  # noqa: E402  이 파일의 이름을 쓰므로 끝에서 부른다

if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        raise SystemExit(f"실패: {e}")
