"""설계 파일을 읽고, 셈하지 않고도 알 수 있는 잘못을 한꺼번에 걸러 낸다. 칸의 뜻은 NOTES.md 에 있다.

놀 수 없는 것만 거절하고(Rejected), 취향은 알리기만 한다(notes). 알림은 bend 에 까닭을 적으면 멎는다.
아무 말이 없는 칸은 배운 맵의 방식이 나온다(load 와 strays).
"""
from __future__ import annotations

import json
import os
import re

import balance
import fight
import unit_facts

SYSTEM, NEUTRAL = 8, 12
TILESETS = ("badlands", "space", "installation", "ash", "jungle", "desert", "ice", "twilight")
SIZES = (64, 96, 128, 192, 256)
SLOTS = (16, 32, 64)                            # 복권 칸의 합. 스위치로 고르므로 2의 거듭제곱이어야 확률이 정확하다
BEACONS = {"scratch": "Terran Beacon", "go": "Zerg Beacon", "odds": "Protoss Beacon"}
FLAGS = ("Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon")      # 보너스 비콘은 앞에서부터, 복권 가게는 맨 뒤
# 업그레이드 번호 → (건물, 2단계부터 있어야 하는 건물, 부르는 이름). 저그 건물에서 나오는 라바는 트리거가 치운다.
LABS = {7: ("Terran Engineering Bay", "Terran Science Facility", "보병 공업"),
        0: ("Terran Engineering Bay", "Terran Science Facility", "보병 방업"),
        8: ("Terran Armory", "Terran Science Facility", "차량 공업"),
        1: ("Terran Armory", "Terran Science Facility", "차량 방업"),
        9: ("Terran Armory", "Terran Science Facility", "공중 공업"),
        2: ("Terran Armory", "Terran Science Facility", "공중 방업"),
        13: ("Protoss Forge", "Protoss Templar Archives", "지상 공업"),
        5: ("Protoss Forge", "Protoss Templar Archives", "지상 방업"),
        14: ("Protoss Cybernetics Core", "Protoss Fleet Beacon", "프로토스 공중 공업"),
        6: ("Protoss Cybernetics Core", "Protoss Fleet Beacon", "프로토스 공중 방업"),
        16: ("Terran Academy", None, "마린 사업"), 33: ("Protoss Cybernetics Core", None, "드라군 사업"),
        34: ("Protoss Citadel of Adun", None, "질럿 발업"),
        10: ("Zerg Evolution Chamber", "Zerg Hive", "저그 근접 공업"), 11: ("Zerg Evolution Chamber", "Zerg Hive", "저그 원거리 공업"),
        3: ("Zerg Evolution Chamber", "Zerg Hive", "저그 지상 방업"),
        12: ("Zerg Spire", "Zerg Hive", "저그 공중 공업"), 4: ("Zerg Spire", "Zerg Hive", "저그 공중 방업"),
        27: ("Zerg Spawning Pool", None, "저글링 발업"), 29: ("Zerg Hydralisk Den", None, "히드라 발업"), 30: ("Zerg Hydralisk Den", None, "히드라 사업"),
        53: ("Zerg Ultralisk Cavern", None, "울트라 발업"), 52: ("Zerg Ultralisk Cavern", None, "울트라 방어 강화")}
ONCE = (16, 33, 34, 27, 29, 30, 52, 53)         # 한 번만 사는 것. 팔지 않으면 처음부터 끝나 있다
SWARM = (10, 11, 3, 12, 4)                      # 저그 공·방업. 하나라도 팔면 나오는 저그 유닛 것을 모두 팔아야 하고, 안 팔면 없다고 알린다
LIFTS = ("Terran Engineering Bay", "Terran Science Facility", "Terran Barracks")
NESTS = ("Zerg Hatchery", "Zerg Hive")          # 라바를 낳는다
FEET = {"Terran Engineering Bay": (4, 3), "Terran Science Facility": (4, 3), "Terran Armory": (3, 2), "Terran Academy": (3, 2),
        "Protoss Forge": (3, 2), "Protoss Templar Archives": (3, 2), "Protoss Cybernetics Core": (3, 2), "Protoss Fleet Beacon": (3, 2),
        "Protoss Citadel of Adun": (3, 2), "Protoss Pylon": (2, 2), "Protoss Gateway": (4, 3), "Terran Barracks": (4, 3),
        "Zerg Hatchery": (4, 3), "Zerg Hive": (4, 3), "Zerg Evolution Chamber": (3, 2), "Zerg Spire": (2, 2), "Zerg Spawning Pool": (3, 2),
        "Zerg Hydralisk Den": (3, 2), "Zerg Ultralisk Cavern": (3, 2)}
PROBE, PYLON, CANNON, COLONY = "Protoss Probe", "Protoss Pylon", "Protoss Photon Cannon", "Zerg Creep Colony"
# 복권에서 나오는 일꾼 → {지을 수 있는 것: (값(미네랄), 마당에 있어야 하는 건물, 먼저 지어야 하는 것)}. 짓는 데는 1초다
WORKS = {PROBE: {PYLON: (3, None, None), CANNON: (4, "Protoss Forge", PYLON), "Protoss Shield Battery": (4, "Protoss Gateway", PYLON)},
         "Terran SCV": {"Terran Bunker": (5, "Terran Barracks", None), "Terran Missile Turret": (3, "Terran Engineering Bay", None),
                        "Terran Supply Depot": (2, "Terran Barracks", None)},
         "Zerg Drone": {COLONY: (2, "Zerg Hatchery", None), "Zerg Sunken Colony": (3, "Zerg Spawning Pool", COLONY), "Zerg Spore Colony": (3, "Zerg Evolution Chamber", COLONY)}}
USUAL = {PROBE: (PYLON, CANNON), "Terran SCV": ("Terran Bunker", "Terran Missile Turret"), "Zerg Drone": (COLONY, "Zerg Sunken Colony")}     # 안 적었을 때 짓는 것
EYES = 0x8000                                   # units.dat 의 탐지기 깃발
TOP = 255                                       # 공·방업의 끝 단계. 안 적으면 이것이고, 낮추려면 까닭이 있어야 한다
CROWD = 240                                     # 한 단계에 나오는 적의 끝. 복권을 잔뜩 아낀 일곱 명(600기쯤)과 더해도 게임의 유닛 한도 1700 에 한참 못 미친다
SEATS = 7                                       # 사람 자리의 끝. 컴퓨터는 P8 하나뿐이라 나머지를 모두 사람이 쓴다
GIVES = {"ore": "미네랄", "ticket": "복권", "token": "보너스"}      # 유닛 말고 복권에서 나올 수 있는 것
ORDERS = ("attack", "patrol", "hold")
LEVELS = {"쉬움": (.75, 1.), "보통": (.5, .8), "어려움": (.25, .55), "아주 어려움": (.05, .3), "지옥": (.005, .08)}
SOUNDS = {"unit": "sound\\Misc\\Button.wav", "blank": "sound\\Misc\\Buzz.wav", "stage": "sound\\Misc\\Transmission.wav", "wave": "", "gift": "",
          "won": "", "lost": ""}
BEND = {"similar": "예시나 먼저 만든 맵과 닮아도 만든다", "players": "사람 자리를 남긴다", "upgrades": "나오는 유닛의 공업과 방업을 일부만 판다",
        "levels": "공·방업을 0단계보다 높게 시작하거나 255단계보다 낮게 막는다",
        "mix": "단계의 섞임 알림을 끈다", "pool": "복권의 짜임 알림을 끈다", "economy": "보너스와 돈 알림을 끈다", "habits": "버릇마다의 승률 알림을 끈다"}

NEED = ("concept", "dilemmas", "difficulty", "rules", "map", "places", "units", "tickets", "pool", "blank", "stages", "text")
MAY = ("players", "skill", "build", "prep", "bonus", "pay", "shop", "upgrades", "locked", "stats", "sounds", "board", "headcount", "minutes", "bend", "options")
# 글 칸마다 (쓸 수 있는 자리표, 길이, 언제 꼭 있어야 하나)
HAS = {"blank": lambda d: d["blank"] > 0, "pity": lambda d: d["tickets"].get("pity"), "bonus": lambda d: d.get("bonus"),
       "pay": lambda d: d.get("pay"), "shop": lambda d: d.get("shop"), "each": lambda d: d["rules"]["fight"] == "each",
       "wave": lambda d: any(len(s.get("waves", ())) > 1 for s in d["stages"]), "lives": lambda d: d["rules"]["lives"] > 1,
       "reward": lambda d: any(s.get("reward") for s in d["stages"]), "moved": lambda d: len({arena_of(d, i) for i in range(len(d["stages"]))}) > 1,
       "prize": lambda d: any("gives" in p for p in d["pool"])}
TEXT = {
    "title": ((), 30, None), "description": ((), 160, None), "intro": ((), 120, None), "first": ((), 80, None), "goal": ((), 120, None),
    "stage": (("n", "foes", "next"), 60, None), "last": ((), 20, None), "won_unit": (("name",), 30, None), "prize": (("name",), 40, "prize"),
    "blank": ((), 30, "blank"), "pity": ((), 60, "pity"), "bonus": ((), 80, "bonus"), "pay": (("ore",), 40, "pay"),
    "trade": (("cost", "gain"), 40, "bonus"), "buy": (("cost", "gain"), 40, "shop"),
    "odds_head": ((), 60, None), "odds_blank": (("part",), 30, "blank"), "call": ((), 80, None), "fight": ((), 40, None),
    "wave": (("foes",), 40, "wave"), "reward": (("gift",), 60, "reward"), "moved": ((), 60, "moved"), "half": ((), 60, None), "out": ((), 60, None),
    "life": (("lives",), 80, "lives"), "gone": ((), 80, "each"), "board": ((), 30, None), "won": ((), 80, None), "lost": ((), 120, None)}
NAMES = {"ticket": None, "starter": None, "scratch": None, "go": None, "odds": None, "token": "bonus", "trade": "bonus", "buyer": "shop", "shop": "shop"}
COLORS = set("\x02\x03\x04\x06\x07\n")


class Rejected(ValueError):
    """놀 수 없는 설계. {고칠 칸: 까닭들} 을 받아 칸별로 묶어 보여 준다."""

    def __init__(self, why: dict[str, list[str]]):
        super().__init__("이 설계로는 맵을 만들지 않습니다." + "".join(
            f"\n[{part}]" + "".join("\n- " + w for w in dict.fromkeys(rows)) for part, rows in why.items() if rows))
        self.why = why


def load(path: str) -> dict:
    """설계를 읽고, 안 적은 인원은 가장 많게, 안 적은 규칙은 배운 맵의 방식으로 채운다."""
    d = read(path)
    d.setdefault("players", SEATS)
    d["rules"] = {"fight": "together", "keep": "none", "lives": 1, **(d.get("rules") or {})}
    return equip(d)


def equip(d: dict) -> dict:
    """복권에서 나오는 일꾼마다 짓는 것을 채운다: {일꾼: {건물: 값}}. {"pylon", "cannon"} 은 프로브의 것을 줄여 적은 꼴이다."""
    raw, short = dict(d.get("build") or {}), {"pylon": PYLON, "cannon": CANNON}
    mine = [w for w in WORKS if any(isinstance(p, dict) and p.get("unit") == w for p in d.get("pool", ()))]
    if PROBE in mine and (own := {short[k]: raw.pop(k) for k in short if k in raw}):
        raw[PROBE] = {PYLON: WORKS[PROBE][PYLON][0], CANNON: WORKS[PROBE][CANNON][0], **own}
    for w in mine:
        raw.setdefault(w, {b: WORKS[w][b][0] for b in USUAL[w]})
        if isinstance(raw[w], dict):            # 파일런이나 크립 콜로니처럼 먼저 지어야 하는 것은 알아서 넣는다
            for first in {WORKS[w][b][2] for b in raw[w] if b in WORKS[w]} - {None} - set(raw[w]):
                raw[w] = {first: WORKS[w][first][0], **raw[w]}
    if raw:
        d["build"] = raw
    return d


def read(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write(path: str, change) -> None:
    """설계 파일을 고쳐 다시 적는다. 짧은 목록과 묶음은 한 줄에 둔다."""
    d = read(path)
    change(d)

    def lay(v, deep=0):
        flat = json.dumps(v, ensure_ascii=False)
        if not isinstance(v, (dict, list)) or len(flat) + deep < 118 and deep:
            return flat
        pad = " " * (deep + 1)
        rows = [f"{json.dumps(k, ensure_ascii=False)}: {lay(x, deep + 1)}" for k, x in v.items()] if isinstance(v, dict) \
            else [lay(x, deep + 1) for x in v]
        a, b = "{}" if isinstance(v, dict) else "[]"
        return f"{a}\n{pad}" + f",\n{pad}".join(rows) + f"\n{' ' * deep}{b}"
    with open(path, "w", encoding="utf-8") as f:
        f.write(lay(d) + "\n")


# --- 설계에서 정해지는 것 ---

def slots(d: dict) -> int:
    return d["blank"] + sum(p["weight"] for p in d["pool"])


def called(d: dict, unit: str) -> str:
    """그 유닛을 부르는 이름."""
    return d["text"].get("unit_names", {}).get(unit) or fight.facts()[unit]["ko"]


def handle(d: dict, unit: str) -> str:
    """글의 자리표에 쓰는 이름. 띄어쓰기와 기호는 뺀다."""
    return re.sub(r"\W", "", called(d, unit))


def label(d: dict, p: dict) -> str:
    """복권 한 칸을 부르는 이름: 마린, 저글링 4기, 미네랄 50."""
    if "gives" in p:
        return p.get("name") or f"{GIVES[p['gives']]} {p['amount']}" + ("장" if p["gives"] == "ticket" else "")
    return called(d, p["unit"]) + (f" {p['count']}기" if p.get("count", 1) > 1 else "")


def fighters(d: dict) -> list[dict]:
    return [p for p in d["pool"] if "unit" in p]


def arena_of(d: dict, s: int) -> int:
    """s 번째(0부터) 단계를 치르는 싸움터의 번호(0부터). 적지 않은 단계는 앞 단계와 같은 곳이다."""
    for stage in reversed(d["stages"][:s + 1]):
        if "arena" in stage:
            return next((i for i, a in enumerate(d["places"]["arenas"]) if a["name"] == stage["arena"]), 0)
    return 0


def waves(d: dict, s: int, people: int = 1) -> list[dict]:
    """s 번째 단계의 적을 묶음으로: {"foes", "from": [자리 이름], "order", "after", ...}. 저마다 싸우면 자리 이름은 모든 싸움터가 같다."""
    stage, spots = d["stages"][s], list(d["places"]["arenas"][arena_of(d, s)]["foes"])
    out = []
    for w in stage.get("waves") or [{k: stage[k] for k in ("foes", "from", "order") if k in stage}]:
        at = w.get("from", spots[:1])
        out.append({"order": "patrol", "after": 0, **w, "from": [at] if isinstance(at, str) else at, "foes": balance.crowd(d, stage, w["foes"], people)})
    return out


def variants(d: dict, s: int) -> list[tuple[int, int, list[dict]]]:
    """(사람 수가 몇부터, 몇까지, 그때 나오는 묶음들). 인원 보정이 꺼졌거나 저마다 싸우면 하나다."""
    out = []
    for n in range(1, d["players"] + 1):
        got = waves(d, s, n)
        if out and out[-1][2] == got:
            out[-1] = out[-1][0], n, got
        else:
            out.append((n, n, got))
    return out


def foes_of(d: dict, s: int, people: int = 1) -> dict[str, int]:
    """s 번째 단계의 적을 모두 합친 것."""
    out: dict[str, int] = {}
    for w in waves(d, s, people):
        for u, n in w["foes"].items():
            out[u] = out.get(u, 0) + n
    return out


def pulled(d: dict) -> list[str]:
    """사람이 가질 수 있는 싸우는 유닛. 바뀐 뒤의 모습도 넣는다. 혼자서 못 싸우는 것은 뺀다."""
    f, out = fight.facts(), []
    for p in fighters(d):
        if not f[p["unit"]].get("support") and not f[p["unit"]].get("builder"):
            out += [p["unit"], *f[p["unit"]].get("forms", ())]
        if f[p["unit"]].get("spell") == "mind":     # 뺏은 적도 싸운다
            out += [u for s in range(len(d["stages"])) for u in foes_of(d, s)]
    return list(dict.fromkeys(out))


def men(d: dict) -> list[str]:
    """하나라도 남아 있으면 아직 지지 않은 유닛. 메딕과 일꾼도 센다. 지은 건물은 안 센다."""
    return list(dict.fromkeys([*pulled(d), *(p["unit"] for p in fighters(d))]))


def works(d: dict) -> dict[str, dict[str, int]]:
    """복권에서 나오는 일꾼 → {미네랄로 짓는 건물: 값}."""
    return {w: got for w, row in (d.get("build") or {}).items() if w in WORKS and isinstance(row, dict) and any(p["unit"] == w for p in fighters(d))
            if (got := {b: n for b, n in row.items() if b in WORKS[w]})}


def made(d: dict) -> dict[str, int]:
    """일꾼이 짓는 건물 → 값."""
    return {b: n for row in works(d).values() for b, n in row.items()}


def spotters(d: dict) -> list[str]:
    """숨은 적을 보게 해 주는 것: 복권에서 나오거나 일꾼이 짓는 탐지기."""
    return [u for u in dict.fromkeys([*(p["unit"] for p in fighters(d)), *made(d)]) if fight.dat()[u]["flags"] & EYES]


def lines(d: dict) -> dict[int, tuple[int, int, int]]:
    """파는 업그레이드 번호 → (첫 값, 오르는 값, 끝 단계)."""
    up, own = d.get("upgrades") or {"ids": []}, (d.get("upgrades") or {}).get("lines", {})
    out = {}
    for u in up["ids"]:
        row = {k: own.get(str(u), {}).get(k, up.get(k, TOP)) for k in ("cost", "step", "max")}
        out[u] = (row["cost"], row["step"], 1 if u in ONCE else row["max"])
    return out


def starts(d: dict) -> dict[int, int]:
    """파는 업그레이드 번호 → 처음 단계. 안 적으면 0."""
    up = d.get("upgrades") or {}
    return {u: 0 if u in ONCE else up.get("lines", {}).get(str(u), {}).get("start", up.get("start", 0)) for u in lines(d)}


def locked(d: dict) -> tuple[set[int], set[int]]:
    """(처음부터 끝나 있지 않은 업그레이드, 못 쓰는 기술)."""
    no = d.get("locked") or {}
    return {*no.get("upgrades", ()), *(u for u in lines(d) if u in ONCE)}, set(no.get("techs", ()))


def buildings(d: dict) -> list[str]:
    """한 사람의 마당에 놓을 건물."""
    out = []
    for u, (_, _, top) in lines(d).items():
        lab, deep, _ = LABS[u]
        out += [lab] + ([deep] if top > 1 and deep else [])
    out = list(dict.fromkeys(out))
    ours, theirs = [b for b in out if not b.startswith("Protoss")], [b for b in out if b.startswith("Protoss")]
    if theirs:                                  # 파일런에서 멀면 전기가 안 들어온다. 다른 건물과 가장 가까운 칸에 세운다
        wide, n = d["places"].get("yard_columns", 2), len(ours)
        far = lambda i: max(max(abs(k % wide - i % wide) * 4 / 6, abs(k // wide - i // wide) * 3 / 3.5) for k in range(n, n + len(theirs) + 1))
        theirs.insert(min(range(n, n + len(theirs) + 1), key=far) - n, "Protoss Pylon")
    for need in dict.fromkeys(WORKS[w][b][1] for w, row in works(d).items() for b in row):     # 짓는 버튼이 켜지려면 있어야 한다. 배운 맵처럼 전기는 없어도 된다
        if need and need not in ours + theirs and not (need in NESTS and set(NESTS) & set(ours)):
            ours.append(need)
    return ours + theirs


def yard(d: dict, p: int) -> list[tuple[str, float, float]]:
    """그 사람의 건물마다 (이름, 가운데 타일 x, y). 한 칸은 4x3 이고 한 줄에 yard_columns 채씩 놓는다."""
    if not buildings(d):
        return []
    x, y = d["places"]["yards"][p]
    wide, out = d["places"].get("yard_columns", 2), []
    for i, b in enumerate(buildings(d)):
        w, h = FEET[b]
        out.append((b, x + i % wide * 4 + w / 2, y + i // wide * 3 + h / 2))
    return out


def trades(d: dict) -> list:
    return (d.get("bonus") or {}).get("trades", [])


def signs(d: dict) -> list[tuple[float, float]]:
    """보너스 비콘마다 받을 복권 수만큼 세워 두는 견본의 자리. 비콘 위쪽에 한 줄로 선다."""
    return [(x + (k - (gain - 1) / 2) * .9, y - 2.3) for (x, y), (_, gain) in zip(d["places"].get("trades", ()), trades(d)) for k in range(gain)]


def around(at, w: float, h: float) -> tuple[float, float, float, float]:
    return at[0] - w / 2, at[1] - h / 2, at[0] + w / 2, at[1] + h / 2


def look(d: dict) -> tuple[float, float]:
    """시작할 때 화면 가운데에 두는 곳. 복권이 나오는 곳과 긁는 비콘이 함께 보여야 무엇을 할지 바로 안다."""
    a, b = d["places"]["home"], d["places"]["scratch"]
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def boxes(d: dict) -> dict[str, tuple[float, float, float, float]]:
    """로케이션 이름과 네모(타일). arena, light, out 은 지형을 잰 뒤 land.py 가 더한다."""
    pl = d["places"]
    out = {"home": around(pl["home"], 4, 4), "ready": around(pl["ready"], 2, 2), "look": around(look(d), 2, 2),
           **{k: around(pl[k], 3, 2) for k in BEACONS}}
    for k, a in enumerate(pl["arenas"], 1):
        out[f"start {k}"] = around(a["start"], 6, 6)
        for j, at in enumerate(a["foes"].values(), 1):
            out[f"foe {k}-{j}"] = around(at, 6, 6)
            out[f"gate {k}-{j}"] = around(at, 16, 16)       # 준비하는 동안 못 들어가는 곳
    out.update({f"trade {i}": around(at, 4, 3) for i, at in enumerate(pl.get("trades", ()), 1)})
    if "shop" in pl:
        out["shop"] = around(pl["shop"], 4, 3)
    out.update({f"yard {p}": around(yard(d, p - 1)[0][1:], 2, 2) for p in range(1, d["players"] + 1) if buildings(d)})
    return out


# --- 글 ---

# 숫자는 끝자리 읽는 소리로 조사를 고른다. 받침 있음: 0 1 3 6 7 8, 그 가운데 ㄹ 받침: 1 7 8
JOSA = {j: pair for pair in (("을", "를"), ("이", "가"), ("은", "는"), ("과", "와"), ("으로", "로")) for j in pair}


def josa(text: str) -> str:
    """숫자 바로 뒤의 조사를 소리에 맞춘다. 사이에 낀 색 글자는 그대로 둔다."""
    def pick(m):
        with_, without = JOSA[m[3]]
        closed = m[1] in ("036" if with_ == "으로" else "013678")
        return m[1] + m[2] + (with_ if closed else without)
    return re.sub(r"(\d)([\x01-\x1f]*)(으로|[을를이가은는과와로])(?![가-힣])", pick, text)


def fixed(d: dict) -> dict:
    """어느 글에서나 쓸 수 있는 자리표. 없는 규칙의 것은 못 쓴다."""
    out = {"stages": len(d["stages"]), "players": d["players"], "slots": slots(d), "lives": d["rules"]["lives"]}
    if d.get("prep"):
        out["prep"] = d["prep"]
    for b, n in made(d).items():                # {파일런} 처럼 건물 이름을 적으면 값이 된다
        out.update({handle(d, b): n, **({"pylon": n} if b == PYLON else {"cannon": n} if b == CANNON else {})})
    if d["blank"]:
        out["blank_part"] = d["blank"]
    if d["tickets"].get("pity"):
        out["pity"] = d["tickets"]["pity"]
    if d.get("bonus"):
        out["kills"] = d["bonus"]["kills"]
    if d.get("pay"):
        out.update(pay_kills=d["pay"]["kills"], ore=d["pay"]["ore"])
    if lines(d):
        out["top"] = max(top for _, _, top in lines(d).values())
    if d.get("shop"):
        out.update(shop_cost=d["shop"]["ore"], shop_gain=d["shop"]["tickets"])
    return out


def fill(d: dict, text: str, **kw) -> str:
    return josa(text.format(**{**fixed(d), **kw}))


def listing(d: dict, foes: dict[str, int]) -> str:
    """적의 이름과 수를 한 줄로."""
    return ", ".join(f"{called(d, u)} {n}" for u, n in foes.items())


def headed(d: dict, s: int, people: int = 1) -> dict[str, int]:
    """그 단계의 tip 과 aim.say 에 쓰는 자리표: {질럿} 은 질럿의 수. 이름의 띄어쓰기와 기호는 뺀다."""
    return {handle(d, u): n for u, n in foes_of(d, s, people).items()}


COUNTS = {w: n for n, words in enumerate(("하나 한", "둘 두", "셋 세", "넷 네", "다섯", "여섯", "일곱", "여덟", "아홉", "열"), 1) for w in words.split()}


def miscounted(d: dict, s: int, text: str) -> list[str]:
    """적 이름 바로 뒤에 적은 수가 실제와 다른 곳. --fit 이 수를 고치면 손으로 적은 수가 틀어진다."""
    plain, out = re.sub(r"[\x00-\x1f]", "", text), []
    for u in foes_of(d, s):
        real = {foes_of(d, s, n)[u] for n in range(1, d["players"] + 1)}
        name = re.escape(called(d, u))
        for m in re.finditer(rf"{name}[이가은는]?\s*(?:(\d+)|({'|'.join(COUNTS)})(?=\s*(?:마리|기|대|명)(?!씩)|입니다|이서|뿐|[,.]|$))", plain):
            if real != {int(m[1]) if m[1] else COUNTS[m[2]]}:
                out.append(f"'{m[0]}' 이라고 적었는데 {'~'.join(map(str, sorted({min(real), max(real)})))}마리가 나옵니다. 수는 {{{re.sub(chr(92) + 'W', '', called(d, u))}}} 로 적으면 늘 맞습니다")
    return out


def odds(d: dict) -> list[str]:
    """무엇이 얼마나 나오나. 칸을 세어 만들므로 실제 확률과 늘 같다."""
    rows = [f"{label(d, p)} {p['weight']}" if "count" not in p and "gives" not in p else f"{label(d, p)}({p['weight']})"
            for p in sorted(d["pool"], key=lambda p: -p["weight"])]
    return [", ".join(rows[i:i + 6]) for i in range(0, len(rows), 6)] + ([fill(d, d["text"]["odds_blank"], part=d["blank"])] if d["blank"] else [])


# --- 검사 ---

def number(why, where, value, low, high, whole=True) -> bool:
    ok = isinstance(value, int if whole else (int, float)) and not isinstance(value, bool) and low <= value <= high
    if not ok:
        why.append(f"{where}: {low}~{high} 사이의 {'정수' if whole else '수'}여야 합니다 (지금 {value!r})")
    return ok


def shape(d: dict) -> list[str]:
    """칸이 다 있고 모르는 칸이 없는가. 여기서 걸리면 나머지를 볼 수 없다."""
    ask = {"difficulty": '얼마나 어렵게: {"level": "보통"}. 잘하는 사람이 깨는 비율은 win 으로 직접 적어도 됩니다'}
    out = [f"{k} 칸이 없습니다" + (f". {ask[k]}" if k in ask else "") for k in NEED if k not in d]
    out += [f"{k} 는 모르는 칸입니다" for k in d if k not in NEED + MAY and k[0] != "_"]

    def keys(where, got, must, may=()):
        if not isinstance(got, dict):
            out.append(f"{where} 는 묶음({{}})이어야 합니다")
            return False
        out.extend(f"{where} 에 {k} 칸이 없습니다" for k in must if k not in got)
        out.extend(f"{where}.{k} 는 모르는 칸입니다" for k in got if k not in must and k not in may)
        return True
    if out:
        return out
    keys("difficulty", d["difficulty"], (), ("level", "win"))
    keys("rules", d["rules"], ("fight", "keep", "lives"), ("heal", "win"))
    keys("map", d["map"], ("size", "tileset", "ground"), ("paint", "wobble", "order", "doodads", "tiles"))
    keys("places", d["places"], ("arenas", "home", "ready", "scratch", "go", "odds"), ("trades", "shop", "yards", "yard_columns", "shows"))
    for i, a in enumerate(d["places"].get("arenas", ()), 1):
        if keys(f"places.arenas {i}번째", a, ("name", "start", "foes")) and not a.get("foes"):
            out.append(f"places.arenas {i}번째: 적이 나오는 자리(foes)가 하나는 있어야 합니다. 예: {{\"동쪽\": [80, 40]}}")
    keys("units", d["units"], ("ticket", "starter"), ("token", "buyer"))
    keys("tickets", d["tickets"], ("start", "each"), ("pity",))
    for name, must, may in (("bonus", ("kills", "trades"), ()), ("pay", ("kills", "ore"), ("start",)), ("shop", ("ore", "tickets"), ()),
                            ("upgrades", ("ids", "cost", "step"), ("max", "start", "lines")), ("locked", (), ("upgrades", "techs")), ("build", (), tuple(d["build"] or ()) if isinstance(d.get("build"), dict) else ()),
                            ("headcount", (), ("on", "grow", "boss")), ("sounds", (), tuple(SOUNDS)), ("bend", (), tuple(BEND))):
        if d.get(name) is not None and not (name == "headcount" and isinstance(d[name], bool)):
            keys(name, d[name], must, may)
    for i, p in enumerate(d["pool"], 1):
        keys(f"pool {i}번째", p, ("weight", "gives", "amount") if "gives" in p else ("weight", "unit"), ("say", "sound", "name") if "gives" in p else ("count", "say", "sound"))
    for i, s in enumerate(d["stages"], 1):
        many = "waves" in s
        if keys(f"{i}단계", s, ("waves" if many else "foes", "tip"), ("arena", "aim", "need", "grow", "tickets", "reward", "sound") + (() if many else ("from", "order"))) and many:
            for j, w in enumerate(s["waves"], 1):
                keys(f"{i}단계 {j}번째 묶음", w, ("foes",) if j == 1 else ("foes", "after"), ("from", "order", "say", "sound", "after"))
        if s.get("reward"):
            keys(f"{i}단계 reward", s["reward"], (), ("ticket", "ore", "token"))
        if s.get("aim") and keys(f"{i}단계 aim", s["aim"], ("say",), ("hold", "leader")) and len({"hold", "leader"} & set(s["aim"])) != 1:
            out.append(f"{i}단계 aim 은 hold(버틸 시계 숫자)나 leader(잡으면 끝나는 적) 가운데 하나입니다. 다 잡는 단계면 aim 을 빼세요")
    if d.get("options"):
        out.append("options: 이 레시피에는 선택 항목이 없습니다. 비워 두거나 칸을 지우세요")
    if out:
        return out
    must = [k for k, (_, _, when) in TEXT.items() if when is None or HAS[when](d)]
    keys("text", d["text"], (*must, "forces", "names", "briefing"), (*TEXT, "unit_names"))
    keys("text.names", d["text"].get("names", {}), [k for k, when in NAMES.items() if when is None or HAS[when](d)], tuple(NAMES))
    keys("text.forces", d["text"].get("forces", {}), ("players", "foes"))
    for name, key, when in (("units.token", "token", d.get("bonus") or any(p.get("gives") == "token" for p in d["pool"])), ("units.buyer", "buyer", d.get("shop"))):
        if bool(when) != (key in d["units"]):
            out.append(f"{name}: " + ("규칙에 쓰니 유닛을 정하세요" if when else "쓰는 규칙이 없습니다. 지우세요"))
    for key, when in (("trades", bool(d.get("bonus"))), ("shop", bool(d.get("shop"))), ("yards", bool(buildings(d)))):
        if when != (key in d["places"]):
            out.append(f"places.{key}: " + ("자리를 정하세요" if when else "쓰는 규칙이 없습니다. 지우세요"))
    return out


def check_rules(d: dict) -> dict[str, list[str]]:
    """숫자와 유닛의 앞뒤가 맞는가."""
    f, dat, why = fight.facts(), fight.dat(), {}
    put = lambda k: why.setdefault(k, [])
    if not str(d["concept"]).strip() or len(d["dilemmas"]) < 2:
        put("concept, dilemmas").append("컨셉 한 문장과 고민 두 가지 이상을 먼저 적으세요")
    if number(put("players"), "players", d["players"], 1, SEATS) and d["players"] < SEATS and "players" not in d.get("bend", {}):
        put("players").append(f"{SEATS - d['players']}자리가 남습니다. players 를 빼면 {SEATS}명입니다. 사용자가 바랐거나 컨셉에 꼭 필요하면 bend.players 에 그 까닭을 적으세요")
    rows, aim = put("difficulty"), d["difficulty"]
    if ("level" in aim) == ("win" in aim) or aim.get("level", "보통") not in LEVELS:
        rows.append(f"level({', '.join(LEVELS)})이나 win([낮은, 높은] 비율) 가운데 하나를 적으세요")
    elif "win" in aim and not (len(aim["win"]) == 2 and 0 < aim["win"][0] < aim["win"][1] <= 1):
        rows.append("win 은 [0.4, 0.7] 처럼 0 보다 큰 두 비율입니다")
    if d["map"]["tileset"] not in TILESETS or any(v not in SIZES for v in d["map"]["size"]):
        put("map").append(f"tileset 은 {', '.join(TILESETS)}, size 는 {SIZES} 가운데서 고릅니다")
    if not d["map"].get("paint") and not d["map"].get("tiles"):
        put("map").append("paint(붓으로 그리는 자연 지형)나 tiles(네모로 까는 바닥) 가운데 하나는 있어야 합니다")

    rows, r = put("rules"), d["rules"]
    if r["fight"] not in ("together", "each"):
        rows.append("fight 는 together(한 싸움터에서 함께)나 each(저마다 제 싸움터에서)입니다")
    if r.get("win", "together") not in ("together", "last") or r.get("win") == "last" and r["fight"] != "each":
        rows.append("win 은 together(함께 이김)나 last(마지막까지 남은 사람이 이김)입니다. last 는 fight 가 each 일 때만 됩니다")
    number(rows, "lives", r["lives"], 1, 9)
    if r["keep"] not in ("none", "all") and not (isinstance(r["keep"], list) and r["keep"] and set(r["keep"]) <= {p["unit"] for p in fighters(d)}):
        rows.append("keep 은 none(단계마다 모두 사라짐), all(살아남은 것은 다음 단계로), 또는 데려갈 유닛 이름의 목록(복권에 있는 것)입니다")
    if r.get("heal") and r["keep"] == "none":
        rows.append("heal 은 유닛을 데려가는 keep 일 때만 뜻이 있습니다")
    arenas = d["places"]["arenas"]
    if len({a["name"] for a in arenas}) < len(arenas):
        put("places").append("arenas 의 이름이 겹칩니다")
    if r["fight"] == "each" and (len(arenas) != d["players"] or len({tuple(a["foes"]) for a in arenas}) > 1):
        put("places").append(f"저마다 싸우면 arenas 가 사람 수({d['players']})만큼 있고, 적 자리의 이름이 모두 같아야 합니다")
    if max(len(a["foes"]) for a in arenas) > 4 or len(arenas) > SEATS:
        put("places").append(f"싸움터는 {SEATS}곳, 한 싸움터에 적이 나오는 자리는 4곳까지입니다")

    t, rows = d["tickets"], put("tickets")
    number(rows, "start (한 사람이 처음 받는 장수)", t["start"], 1, 60)
    number(rows, "each (둘째 단계부터 받는 장수)", t["each"], 0, 30)
    if t.get("pity"):
        number(rows, "pity", t["pity"], 2, 9)
    for key, row in (d["headcount"] if isinstance(d.get("headcount"), dict) else {}).items():
        if key == "on":
            if not isinstance(row, bool):
                put("headcount").append("on 은 true 나 false 입니다")
        elif not isinstance(row, list) or len(row) < d["players"] or row[0] != 1 or sorted(row) != row or key == "boss" and any(not isinstance(v, int) for v in row):
            put("headcount").append(f"{key} 는 1명, 2명… 차례로 적의 수가 혼자일 때의 몇 배인지 {d['players']}개를 적은 목록입니다. 1 에서 시작해 줄지 않아야 합니다" + (". boss 는 정수입니다" if key == "boss" else ""))

    rows, known = put("pool, blank"), [p for p in fighters(d) if p["unit"] in f]
    for p in fighters(d):
        if p["unit"] not in f:
            rows.append(f"{p['unit']}: 모르는 유닛입니다. `python3 ../../scripts/unit_facts.py` 로 이름을 보세요")
        elif f[p["unit"]].get("pull") is False:
            rows.append(f"{p['unit']} 은 복권에 넣을 수 없습니다: {f[p['unit']]['why']}")
        number(rows, f"{p['unit']} 의 count", p.get("count", 1), 1, 12)
    if len(known) < len(fighters(d)) or any(u not in f for s in range(len(d["stages"])) for w in waves_raw(d, s) for u in w["foes"]):
        check_stages(d, put("stages"), arenas)  # 모르는 유닛이 있으면 나머지를 셀 수 없다
        return {k: v for k, v in why.items() if v}
    seen = [(p["unit"], p.get("count", 1)) for p in fighters(d)]
    if len(set(seen)) < len(seen):
        rows.append("같은 유닛이 같은 수로 두 번 있습니다. weight 를 더해 한 줄로 적으세요")
    if not known or len(d["pool"]) > 30:
        rows.append("나오는 것은 유닛이 하나는 있어야 하고, 모두 30가지까지입니다")
    for p in d["pool"]:
        number(rows, f"{p.get('unit') or p['gives']} 의 weight", p["weight"], 1, 60)
        if "gives" in p:
            if p["gives"] not in GIVES:
                rows.append(f"gives 는 {', '.join(GIVES)} 가운데 하나입니다")
            number(rows, f"{p['gives']} 의 amount", p["amount"], 1, 10 if p["gives"] != "ore" else 5000)
    if slots(d) not in SLOTS:
        rows.append(f"weight 와 blank 를 더하면 {slots(d)} 입니다. {', '.join(map(str, SLOTS))} 가운데 하나로 맞추세요. 스위치로 뽑아서 그래야 확률이 맞습니다")
    if balance.free_tickets(d) >= 1:
        rows.append("복권에서 나오는 복권이 너무 많아 끝없이 긁게 됩니다. ticket 의 weight 나 amount 를 줄이세요")

    if d.get("bonus"):
        rows = put("bonus")
        number(rows, "kills", d["bonus"]["kills"], 1, 60)
        if not 1 <= len(trades(d)) <= (2 if d.get("shop") else 3) or any(len(x) != 2 or min(x) < 1 or x[0] > 9 or x[1] > 9 for x in trades(d)):
            rows.append("trades 는 [보너스 수, 복권 수] 가 1~3개이고 저마다 9까지입니다. shop 이 있으면 비콘이 모자라 2개까지입니다")
        elif len(d["places"]["trades"]) != len(trades(d)):
            rows.append(f"places.trades 가 {len(d['places']['trades'])}곳인데 trades 는 {len(trades(d))}개입니다")
    rows = put("pay, shop, upgrades")
    spent, earned = bool(d.get("shop") or lines(d) or works(d)), bool(d.get("pay") or any(p.get("gives") == "ore" for p in d["pool"]) or any((s.get("reward") or {}).get("ore") for s in d["stages"]))
    if spent != earned:
        rows.append("돈을 쓸 곳(복권의 일꾼, shop, upgrades)이 없는데 돈을 줍니다" if earned else "돈을 쓸 곳은 있는데 버는 길(pay, 복권의 ore, reward.ore)이 없습니다")
    if d.get("pay"):
        number(rows, "pay.kills", d["pay"]["kills"], 1, 50)
        number(rows, "pay.ore", d["pay"]["ore"], 1, 5000)
        number(rows, "pay.start", d["pay"].get("start", 0), 0, 9999)
    if d.get("shop"):
        number(rows, "shop.ore", d["shop"]["ore"], 2, 5000)
        number(rows, "shop.tickets", d["shop"]["tickets"], 1, 9)
    for w, row in (d.get("build") or {}).items():
        if w not in WORKS or all(p["unit"] != w for p in fighters(d)):
            rows.append(f"build 는 복권에 있는 일꾼의 것만 적습니다: {w}. 일꾼은 {', '.join(WORKS)} 입니다")
        elif not isinstance(row, dict):
            rows.append(f'build.{w} 는 {{"건물": 값}} 입니다')
        else:
            for b, n in row.items():
                if b not in WORKS[w]:
                    rows.append(f"build.{w}: {b} 은 싸움에 쓸모가 없거나 이 일꾼이 못 짓습니다. {', '.join(WORKS[w])} 가운데서 고르세요")
                else:
                    number(rows, f"build.{b}", n, 1, 1000)
    check_upgrades(d, known, rows)
    if "prep" in d:
        number(rows, "prep", d["prep"], 20, 400)
    if d.get("skill", "보통") not in balance.HANDS:
        put("skill").append(f"skill 은 {', '.join(balance.HANDS)} 가운데 하나입니다")

    rows, mine = put("units"), d["units"]
    fights = {*pulled(d), *(p["unit"] for p in known), *(u for s in range(len(d["stages"])) for w in waves_raw(d, s) for u in w["foes"])}
    for role, u in mine.items():
        row = dat.get(u)
        if row is None:
            rows.append(f"{role}: 모르는 유닛입니다: {u}")
        elif stop := unit_facts.limits(u):      # 이런 유닛은 만드는 동작이 아무 일도 안 해서, 게임에서만 안 나온다
            rows.append(f"{role}: {u} 은 쓸 수 없습니다: {'. '.join(stop)}. 다른 유닛으로 바꾸세요")
        elif row["flyer"] or row["speed"] == 0 or row["ai_human_idle"] != 2 or row["build_time"] == 0 and not row["hero"] and u != "Terran Civilian":
            rows.append(f"{role}: {u} 은 비콘까지 걸어가 가만히 서 있는 땅 유닛이 아닙니다")
        elif u in fights:
            rows.append(f"{role}: {u} 은 복권이나 적으로도 나옵니다. 이름이 섞이고 지는 때를 셀 수 없으니 다른 유닛으로 바꾸세요")
    if len(set(mine.values())) < len(mine):
        rows.append(f"{', '.join(mine)} 는 서로 다른 유닛이어야 합니다")
    if not why.get("headcount"):                # 배수가 틀리면 적의 수를 셀 수 없다
        check_stages(d, put("stages"), arenas)
    check_stats(d, put("stats"))
    return {k: v for k, v in why.items() if v}


def waves_raw(d: dict, s: int) -> list[dict]:
    return d["stages"][s].get("waves") or [d["stages"][s]]


def check_upgrades(d: dict, known: list, rows: list) -> None:
    up = d.get("upgrades")
    if not up:
        return
    if not up["ids"] or len(set(up["ids"])) < len(up["ids"]) or set(up["ids"]) - set(LABS):
        rows.append("upgrades.ids 는 서로 다른 번호입니다: " + ", ".join(f"{k} {v[2]}" for k, v in LABS.items()) + ". 업그레이드가 없는 맵이면 upgrades 를 통째로 빼세요")
        return
    if set(up.get("lines", {})) - {str(u) for u in up["ids"]} or any(set(v) - {"cost", "step", "max", "start"} for v in up.get("lines", {}).values()):
        rows.append('upgrades.lines 는 {"번호": {"cost", "step", "max", "start"}} 이고 번호는 ids 에 있어야 합니다')
        return
    for u, (cost, step, top) in lines(d).items():
        number(rows, f"{LABS[u][2]} cost", cost, 1, 9999)
        number(rows, f"{LABS[u][2]} step", step, 0, 9999)
        if number(rows, f"{LABS[u][2]} max", top, 1, TOP) and number(rows, f"{LABS[u][2]} start", starts(d)[u], 0, top):
            if cost + step * top > 65535:
                rows.append(f"{LABS[u][2]}: {top}단계의 값이 65535 를 넘습니다. step 을 줄이세요")
            if u not in ONCE and (top < TOP or starts(d)[u]) and "levels" not in d.get("bend", {}):
                rows.append(f"{LABS[u][2]}: 공·방업은 0단계에서 {TOP}단계까지입니다 (지금 {starts(d)[u]}~{top}). max 와 start 를 빼세요. 사용자가 바랐거나 낮게 막아야 놀이가 되면 bend.levels 에 그 까닭을 적으세요."
                            " 세지는 것이 걱정이면 뒤 단계의 적을 더 세게 만드세요")
        if not balance.takers(d, u):
            rows.append(f"{LABS[u][2]}({u}): 받는 유닛이 하나도 안 나옵니다. 빼세요")
    if "upgrades" not in d.get("bend", {}):
        for u, (_, _, name) in LABS.items():        # 나온 유닛의 공업이나 방업이 안 되면 고장으로 보인다
            if u in SWARM and not set(SWARM) & set(up["ids"]):
                continue
            who = [called(d, p["unit"]) for p in known if u < 16 and not fight.facts()[p["unit"]].get("builder") and (u in fight.upgrades_of(p["unit"])[0] or u == fight.upgrades_of(p["unit"])[1])]
            if who and u not in up["ids"]:
                rows.append(f"{name}({u}): {', '.join(dict.fromkeys(who))} 이 나오는데 살 수 없습니다. ids 에 {u} 을 넣거나, 사용자가 일부만 팔라고 했으면 bend.upgrades 에 까닭을 적으세요")
    spots = yard({**d, "places": {**d["places"], "yards": [[0, 0]]}}, 0)       # 파일런에서 멀면 전기가 끊겨 못 산다
    for _, px, py in [k for k in spots if k[0] == "Protoss Pylon"]:
        if far := [b for b, x, y in spots if b.startswith("Protoss") and (abs(x - px) > 6 or abs(y - py) > 3.5)]:
            rows.append(f"{', '.join(far)} 이 파일런에서 멀어 전기가 안 들어옵니다. yard_columns 를 늘리세요")


def check_stages(d: dict, rows: list, arenas: list) -> None:
    f, names = fight.facts(), [a["name"] for a in arenas]
    if not 1 <= len(d["stages"]) <= 60:
        rows.append(f"단계는 1~60개입니다 (지금 {len(d['stages'])}). 더 많으면 트리거와 글이 넘칩니다")
    for i, s in enumerate(d["stages"], 1):
        if "arena" in s and (s["arena"] not in names or d["rules"]["fight"] == "each"):
            rows.append(f"{i}단계 arena: {'저마다 싸울 때는 못 옮깁니다' if d['rules']['fight'] == 'each' else ', '.join(names) + ' 가운데서 고르세요'}")
            continue
        spots, kinds = arenas[arena_of(d, i - 1)]["foes"], set()
        for j, w in enumerate(waves_raw(d, i - 1), 1):
            where = f"{i}단계" + (f" {j}번째 묶음" if "waves" in s else "")
            if not w["foes"]:
                rows.append(f"{where}: 적이 없습니다")
            for u, n in w["foes"].items():
                kinds.add(u)
                if u not in f:
                    rows.append(f"{where}: {u} 은 모르는 유닛입니다. `python3 ../../scripts/unit_facts.py` 로 이름을 보세요")
                elif f[u].get("foe") is False:
                    rows.append(f"{where}: {u} 은 적으로 쓸 수 없습니다: {f[u]['why']}")
                number(rows, f"{where} {u}", n, 1, 80)
            at = w.get("from", list(spots)[:1])
            if missing := set([at] if isinstance(at, str) else at) - set(spots):
                rows.append(f"{where} from: {', '.join(missing)} 은 이 싸움터에 없습니다. 있는 자리: {', '.join(spots)}")
            if w.get("order", "patrol") not in ORDERS:
                rows.append(f"{where} order 는 attack(어택땅), patrol(왕복 순찰), hold(제자리) 가운데 하나입니다")
            if j > 1 and w["after"] != "clear":
                number(rows, f"{where} after (시계 숫자. 앞의 적을 다 잡으면 더 일찍 옵니다)", w["after"], 2, 600)
        if len(kinds) > 6:
            rows.append(f"{i}단계: 적은 여섯 종류까지입니다. 임무 창에 다 안 들어갑니다")
        goal = s.get("aim") or {}
        if "leader" in goal and goal["leader"] not in kinds:
            rows.append(f"{i}단계 aim.leader: 이 단계에 나오는 적이어야 합니다")
        if "hold" in goal:
            number(rows, f"{i}단계 aim.hold", goal["hold"], 20, 900)
        fair = [u for u in kinds if u in f and f[u].get("foe") is not False]
        if fair and not any(fight.hits(u, k) for u in fair for k in (0, 1)):
            rows.append(f"{i}단계: 아무도 못 때리는 적뿐이라 질 수가 없습니다. 때리는 적을 섞으세요")
        unseen = [u for u in fair if f[u].get("hidden") and ("leader" not in goal or u == goal["leader"])]
        if unseen and "hold" not in goal and not spotters(d):
            rows.append(f"{i}단계: 숨은 적({', '.join(called(d, u) for u in unseen)})을 볼 길이 없어 못 잡습니다. 복권에 탐지기(Protoss Observer, Zerg Overlord, Terran Science Vessel)나"
                        " 탐지하는 건물을 짓는 일꾼(프로브의 포토 캐논, SCV 의 터렛, 드론의 스포어)을 넣으세요")
        if any(f.get(u, {}).get("foe") is not False and u in f for u in kinds) and (most := max(sum(foes_of(d, i - 1, k).values()) for k in (1, d["players"]))) > CROWD:
            rows.append(f"{i}단계: 적이 {most}마리입니다. 유닛 수 한계 때문에 {CROWD}마리까지입니다. 수로 밀어붙이는 단계면 더 센 적으로 바꾸세요")
        for key, high in (("tickets", 30), ("grow", 3)):
            if key in s:
                number(rows, f"{i}단계 {key}", s[key], 0, high, whole=key == "tickets")
        for key, n in (s.get("reward") or {}).items():
            number(rows, f"{i}단계 reward.{key}", n, 1, 5000 if key == "ore" else 20)
            if key == "token" and not d.get("bonus"):
                rows.append(f"{i}단계 reward.token: bonus 가 없는 맵입니다")


def check_stats(d: dict, rows: list) -> None:
    f = fight.facts()
    for u, own in (d.get("stats") or {}).items():
        if u not in f:
            rows.append(f"모르는 유닛입니다: {u}")
            continue
        first, second = (fight.weapon(fight.dat()[u], k) for k in ("ground", "air"))
        for k, v in own.items():
            if k not in ("hp", "shields", "armor", "damage", "bonus", "air_damage", "air_bonus"):
                rows.append(f"{u}.{k} 는 고칠 수 없습니다. hp, shields, armor, damage, bonus, air_damage, air_bonus 만 됩니다")
            elif k in ("damage", "bonus") and not first or k.startswith("air") and (not second or first and first["ground_weapon"] == second["air_weapon"]):
                rows.append(f"{u}.{k}: " + ("땅과 하늘을 같은 무기로 쏴서 damage 하나로 정합니다" if first and second else "그 무기가 없습니다"))
            else:
                number(rows, f"{u}.{k}", v, 1 if k == "hp" else 0, 9999 if k != "armor" else 100)


def check_text(d: dict) -> list[str]:
    out, t = [], d["text"]
    rows = [(k, t[k], may, top) for k, (may, top, _) in TEXT.items() if k in t]
    rows += [(f"names.{k}", v, ("cost", "gain") if k in ("trade", "shop") else (), 24) for k, v in t["names"].items()]
    rows += [(f"forces.{k}", v, (), 20) for k, v in t["forces"].items()]
    rows += [(f"briefing[{i}]", v, (), 160) for i, v in enumerate(t["briefing"])]
    rows += [(f"unit_names.{k}", v, (), 16) for k, v in t.get("unit_names", {}).items()]
    for i, s in enumerate(d["stages"], 1):
        told = [(f"{i}단계 tip", s["tip"], 60)] + ([(f"{i}단계 aim.say", s["aim"]["say"], 40)] if s.get("aim") else [])
        rows += [(key, v, tuple(headed(d, i - 1)), top) for key, v, top in told]
        out += [f"{key}: {bad}" for key, v, _ in told for bad in miscounted(d, i - 1, str(v))]
        rows += [(f"{i}단계 묶음 say", w["say"], ("foes",), 60) for w in s.get("waves", ()) if "say" in w]
    rows += [(f"pool {label(d, p)} say", p["say"], ("name",), 40) for p in d["pool"] if "say" in p]
    for key, value, may, top in rows:
        if not isinstance(value, str) or not "".join(c for c in value if ord(c) >= 32).strip():
            out.append(f"{key} 이 비었습니다")
            continue
        if re.search(r"[을를이가은는과와]\([을를이가은는과와]\)|\(으\)로", value):
            out.append(f"{key}: 조사를 둘 다 적었습니다. 받침에 맞게 하나만 쓰세요")
        if any(ord(c) < 32 and c not in COLORS for c in value):
            out.append(f"{key}: 쓸 수 없는 색 글자가 있습니다. \\u0002 \\u0003 \\u0004 \\u0006 \\u0007 만 됩니다")
        if left := set(re.findall(r"\{(\w*)\}", value)) - set(may) - set(fixed(d)):
            out.append(f"{key}: 모르는 자리표 {', '.join(sorted(left))}" + (". 적의 이름은 그 단계에 나오는 것만 됩니다" if "단계" in key else ""))
        if (n := len(re.sub(r"[\x00-\x1f]|\{\w*\}", "", value))) > top:
            out.append(f"{key}: {n}자입니다. {top}자까지로 줄이세요")
        if re.search(r"\d\s*(초|분)(?![가-힣])", value) and key != "description":
            out.append(f"{key}: 시간을 숫자로 적지 마세요. 화면의 시계는 실제 초보다 빨리 줄어듭니다")
    for key, must in (("stage", ("foes", "next")), ("trade", ("cost", "gain")), ("won_unit", ("name",)), ("life", ("lives",))):
        out += [f"{key} 에 {{{k}}} 가 있어야 합니다" for k in must if key in t and f"{{{k}}}" not in str(t[key])]
    for key in ("trade", "shop"):
        if key in t["names"] and "{cost}" not in t["names"][key]:
            out.append(f"names.{key} 에 {{cost}} 가 있어야 합니다. 바꾸기 전에 값이 보여야 합니다")
    if not all(c in str(t["goal"]) for c in "\x06\x07") or "\x03" not in str(t["stage"]):
        out.append("임무 창의 글에 색이 없습니다. stage 의 제목은 노랑(\\u0003), goal 의 이기는 조건은 초록(\\u0007), 지는 조건은 빨강(\\u0006)으로 적으세요")
    if sum(any(c in str(s["tip"]) for c in "\x03\x04\x06\x07") for s in d["stages"]) < len(d["stages"]) * .7:
        out.append("tip 에 색이 거의 없습니다. 좋은 유닛은 흰색(\\u0004), 할 일은 노랑(\\u0003)으로 한 곳만 띄우고 \\u0002 로 돌아오세요")
    if not 2 <= len(t["briefing"]) <= 8:
        out.append("briefing 은 2~8칸입니다")
    for w, row in works(d).items():
        if (who := called(d, w)) not in " ".join([*map(str, t["briefing"]), str(t["intro"])]):
            out.append(f"briefing 이나 intro 에 {who} 안내가 없습니다. 이 일꾼이 나오면 미네랄로 짓는 것({', '.join(called(d, b) for b in row)})을 적으세요")
    if lines(d) and not re.search("업그레이드|강화|공업|방업", " ".join([*map(str, t["briefing"]), str(t["intro"])])):
        out.append("briefing 이나 intro 에 업그레이드 안내가 없습니다. 무엇으로 어디서 사는지, 끝까지 남는다는 것을 적으세요")
    tips = [s["tip"] for s in d["stages"]]
    if len(set(tips)) < len(tips):
        out.append("같은 tip 이 있습니다. 단계마다 그 적에게 맞는 말을 적으세요")
    return out


# --- 알림 ---

def notes(d: dict) -> list[str]:
    """거절하지는 않지만 알고 정해야 하는 것. bend 에 까닭을 적은 갈래는 멎는다."""
    out, f, bend = [], fight.facts(), d.get("bend", {})
    note = lambda key, text: key in bend or out.append(text + f" (일부러 그랬으면 bend.{key})")
    fight_ones = fighters(d)
    flying = [i for i in range(len(d["stages"])) if any(fight.dat()[u]["flyer"] for u in foes_of(d, i))]
    air = sum(p["weight"] for p in fight_ones if fight.One(p["unit"], True, {}, {}).air or f[p["unit"]].get("spell"))
    if flying and air < .4 * sum(p["weight"] for p in fight_ones):
        note("mix", f"공중 적이 {len(flying)}단계에 나오는데 하늘을 때리는 유닛은 {air / sum(p['weight'] for p in fight_ones):.0%} 입니다. 운이 나쁘면 못 때리고 집니다")
    kinds = [frozenset(foes_of(d, i)) for i in range(len(d["stages"]))]
    if len(set(kinds)) < len(kinds) * .7:
        note("mix", f"적의 종류 조합이 {len(kinds)}단계에 {len(set(kinds))}가지입니다. 다음 적을 미리 보는 뜻이 옅어집니다")
    if len(d["pool"]) < 8:
        note("pool", f"복권에서 나오는 것이 {len(d['pool'])}가지입니다. 단계마다 답이 뻔할 수 있습니다")
    if not .05 <= d["blank"] / slots(d) <= .35:
        note("pool", f"꽝이 {d['blank'] / slots(d):.0%} 입니다. 없으면 긁을 때 두근거림이 덜하고, 많으면 운에 끌려다닙니다")
    weak = sum(p["weight"] for p in fight_ones if f[p["unit"]].get("support"))
    if weak > slots(d) * .1:
        note("pool", f"혼자 못 싸워 꽝이나 같은 유닛({', '.join(dict.fromkeys(called(d, p['unit']) for p in fight_ones if f[p['unit']].get('support')))})이 {weak / slots(d):.0%} 나옵니다")
    rates = [gain / cost for cost, gain in trades(d)]
    if rates != sorted(set(rates)):
        note("economy", "보너스를 모아서 바꿔도 이득이 없습니다. 모을지 말지가 고민이 안 됩니다")
    if d["rules"]["fight"] == "each":
        out.append("인원 보정: 저마다 제 줄에서 싸우는 맵이라 쓰지 않습니다. 지금 있는 사람의 줄에만 똑같은 적이 나옵니다")
    elif not balance.scaled(d):
        out.append(f"인원 보정이 꺼져 있습니다. 몇 명이 하든 {d['players']}명일 때의 적이 나옵니다")
    else:
        row = [sum(sum(foes_of(d, s, n).values()) for s in range(len(d["stages"]))) for n in range(1, d["players"] + 1)]
        out.append("인원 보정이 켜져 있습니다. 바뀌는 것은 적의 수뿐입니다. 1명부터 모두 합쳐 " + ", ".join(map(str, row)) + "마리")
    if unsure := {u: f[u]["foe"] for i in range(len(d["stages"])) for u in foes_of(d, i) if isinstance(f[u].get("foe"), str)}:
        out.append("난이도를 못 쟀습니다. 게임에서 확인하세요: " + " / ".join(f"적 {called(d, u)}: {w}" for u, w in unsure.items()))
    if weakly := [called(d, u) for u in dict.fromkeys(p["unit"] for p in fight_ones) if u in by_hand(d)]:
        out.append("모의가 힘을 잘 못 재는 유닛입니다. 게임에서 확인하세요: " + ", ".join(weakly))
    if any(w in works(d) for w in WORKS if w != PROBE) and (dull := [called(d, b) for b in made(d) if not (fight.hits(b, 0) or fight.hits(b, 1)) and b not in (PYLON, COLONY)]):
        out.append(f"모의에 안 들어가는 건물: {', '.join(dull)}. 실제로는 잰 것보다 조금 쉽습니다")
    if lines(d) and not set(SWARM) & set(lines(d)) and any(u in SWARM for p in fight_ones for u in fight.upgrades_of(p["unit"])[0]):
        out.append("저그 유닛은 공·방업이 없습니다. 팔려면 upgrades.ids 에 " + ", ".join(f"{u}({LABS[u][2]})" for u in SWARM) + " 을 넣고, 안 팔면 briefing 에 적어 주세요")
    if other := strays(d):
        out.append("배운 맵과 다르게 고른 것: " + ", ".join(other) + ". 사용자가 바란 것이 아니면 그 칸을 빼세요")
    return out


def by_hand(d: dict) -> set[str]:
    """공용 표에서 가져온 유닛 가운데 어림이 거친 것: 마법으로 싸우거나, 탄을 쏘거나, 때리면 죽는 것."""
    f = fight.facts()
    return {p["unit"] for p in fighters(d) if f[p["unit"]].get("loaned") and (unit_facts.rough(p["unit"]) or fight.dat()[p["unit"]]["spellcaster"])}


def strays(d: dict) -> list[str]:
    """노는 방식이 배운 맵과 다른 곳. 모두 고를 수 있는 것이지만, 아무 말이 없으면 비어 있어야 한다."""
    r, stages = d["rules"], d["stages"]
    every = [w for i in range(len(stages)) for w in waves(d, i)]
    return [text for text, hit in (
        ("저마다 싸우기", r["fight"] == "each"), ("유닛 데려가기", r["keep"] != "none"), ("목숨", r["lives"] > 1),
        ("프로브가 안 나옴", not works(d)), ("프로브가 아닌 일꾼", any(w != PROBE for w in works(d))), ("공·방업", lines(d)), ("복권 가게", d.get("shop")), ("킬 보너스 없음", not d.get("bonus")),
        ("저절로 시작하는 시계", d.get("prep")), ("꽝이 이어지면 돌려주기", d["tickets"].get("pity")), ("꽝 없음", not d["blank"]),
        ("복권에서 나오는 돈이나 복권", any("gives" in p for p in d["pool"])), ("단계의 상", any(s.get("reward") for s in stages)),
        ("나눠 오기", any(len(s.get("waves", ())) > 1 for s in stages)), ("여러 곳에서 한꺼번에 오기", any(len(w["from"]) > 1 for w in every)),
        ("곧장 오거나 제자리를 지키는 적", any(w["order"] != "patrol" for w in every)), ("버티기나 대장 잡기", any(s.get("aim") for s in stages)),
        ("싸움터 옮기기", len({arena_of(d, i) for i in range(len(stages))}) > 1)) if hit]


# --- 예시나 먼저 만든 맵을 베꼈는가 ---

def trace(d: dict) -> dict[str, set]:
    """견줄 것들. 구도는 뒤집거나 돌려도 같은 것으로 본다."""
    (w, h), pl = d["map"]["size"], d["places"]
    pts = [p for a in pl["arenas"] for p in (a["start"], *a["foes"].values())] + [pl[k] for k in ("home", "scratch", "go", "odds")] + pl.get("trades", [])
    spots = [(round(x / w, 1), round(y / h, 1)) for x, y in pts]
    ways = [lambda x, y: (x, y), lambda x, y: (1 - x, y), lambda x, y: (x, 1 - y), lambda x, y: (1 - x, 1 - y)]
    ways += [lambda x, y, g=g: g(y, x) for g in ways[:4]]
    text = [v for v in [*(d["text"][k] for k in TEXT if k in d["text"]), *d["text"]["briefing"], *(s["tip"] for s in d["stages"])]]
    return {"places": [frozenset((i, *(round(v, 1) for v in g(*s))) for i, s in enumerate(spots)) for g in ways],
            "단계": {(f"{i + 1}단계", u) for i in range(len(d["stages"])) for u in foes_of(d, i)},
            "복권": {(label(d, p), p["weight"]) for p in d["pool"]},
            "글": {re.sub(r"[\W\x00-\x1f]|\{\w*\}", "", v) for v in text if len(v) > 8},
            "규칙": {f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in {**d["rules"], **d["tickets"], "bonus": d.get("bonus"), "pay": d.get("pay"), "shop": d.get("shop"),
                                                                           "upgrades": d.get("upgrades") and {k: d["upgrades"].get(k) for k in ("cost", "step", "max")}}.items()}}


def check_fresh(d: dict, paths: list[str]) -> tuple[list[str], list[str]]:
    """(너무 닮은 것, 알릴 것). 같은 설계 자신은 봐준다."""
    out, told, mine = [], [], trace(d)
    for path in paths:
        other = load(path)
        if "places" not in other or shape(other) or other["concept"] == d["concept"] and other["text"]["title"] == d["text"]["title"]:
            continue
        name, theirs = os.path.basename(path), trace(other)
        for k, top in (("단계", .4), ("복권", .5), ("글", .2)):
            same = len(mine[k] & theirs[k]) / max(1, len(mine[k]))
            if same > top:
                both = sorted(" ".join(map(str, x)) if isinstance(x, tuple) else x[:20] for x in mine[k] & theirs[k])
                out.append(f"{name}: {k}이 {same:.0%} 같습니다 ({top:.0%} 까지). 겹친 것: {', '.join(both[:12])}")
        same = max(len(g & theirs["places"][0]) for g in mine["places"]) / len(mine["places"][0])
        if same > .6:
            out.append(f"{name}: 자리가 {same:.0%} 같습니다. 뒤집거나 돌린 것도 같은 것으로 봅니다. 구도를 새로 그리세요")
        if len(mine["규칙"] & theirs["규칙"]) > .7 * len(mine["규칙"]):
            told.append(f"{name} 와 규칙과 돈이 거의 같습니다: {', '.join(sorted(mine['규칙'] & theirs['규칙']))}. 이 컨셉에 맞게 정한 것인지 다시 보세요")
    return out, told


def examples(folder: str) -> list[str]:
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if n.endswith(".json")] if os.path.isdir(folder) else []


def check(d: dict, against: list[str] = ()) -> list[str]:
    """걸리는 것을 모두 모아 한 번에 알린다. 통과하면 알림 목록을 돌려준다."""
    if bad := shape(d):
        raise Rejected({"칸": bad})
    why = check_rules(d)
    if any(why.values()):                       # 유닛이나 번호가 틀리면 나머지를 셀 수 없다
        raise Rejected(why | {"text": [] if {"pool, blank", "stages", "headcount"} & set(why) else check_text(d)})
    why["text"] = check_text(d)
    close, told = check_fresh(d, against)
    if "similar" not in d.get("bend", {}):
        why["닮은 곳"] = [c + ". 사용자가 비슷하게 해 달라고 했으면 bend.similar 에 그 말을 적으세요" for c in close]
        close = []
    if any(why.values()):
        raise Rejected(why)
    return notes(d) + told + close
