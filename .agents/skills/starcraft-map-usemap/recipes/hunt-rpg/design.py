"""설계 파일을 읽고, 놀이가 되는 설계인지 본다.

설계에는 맵마다 새로 정할 것이 모두 들어 있다. 무엇을 어떤 차례로 정하는지는 NOTES.md 의
"새 맵을 설계하는 순서" 에 있다. 여기서 재는 것은 맵을 만들지 않아도 알 수 있는 것뿐이고,
난이도는 balance.py, 지형과 자리는 recipe.py 가 잰다.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
if os.path.join(ROOT, "tools", "mapgen") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "tools", "mapgen"))
if os.path.normpath(os.path.join(HERE, "..", "..", "scripts")) not in sys.path:
    sys.path.append(os.path.normpath(os.path.join(HERE, "..", "..", "scripts")))
import options as O   # noqa: E402
import pieces as P    # noqa: E402
import scmap     # noqa: E402
import spells as M    # noqa: E402
import town as T      # noqa: E402
import unit_facts as U   # noqa: E402
from scmap import CliError  # noqa: E402

# 배와 수비대, 맡아 두는 쪽(고를 직업·강화 건물·디스크), 적. 맡아 두는 쪽은 싸우지도 트리거를 돌리지도 않으니 중립이면 된다.
# 그래서 컴퓨터는 둘뿐이고 사람은 여섯까지 앉는다
SHIP, KEEP, FOE = 7, 12, 8
MOST = 6                      # 사람 자리. 안 적으면 이만큼
TOP_LEVEL = 255               # 공격과 방어를 올릴 수 있는 단계. 안 적으면 이만큼
SWELL = [1, 1.25, 1.5, 1.7, 1.85, 2]      # 사람 수마다 적의 수에 곱하는 값. 혼자일 때가 1 이다
# 공격 업그레이드 번호 -> 연구 건물. 방어 업그레이드를 다른 건물이 맡으면 둘 다 놓는다
LABS = {7: "Terran Engineering Bay", 0: "Terran Engineering Bay", 8: "Terran Armory", 1: "Terran Armory",
        9: "Terran Armory", 2: "Terran Armory", 13: "Protoss Forge", 5: "Protoss Forge",
        14: "Protoss Cybernetics Core", 6: "Protoss Cybernetics Core", 10: "Zerg Evolution Chamber",
        11: "Zerg Evolution Chamber", 3: "Zerg Evolution Chamber", 12: "Zerg Spire", 4: "Zerg Spire",
        35: "Protoss Robotics Support Bay"}
# 2단계부터 요구하는 건물. 0단계에서 시작하면 강화 건물과 함께 빌려준다. 하이브는 레어를 대신한다
NEEDS = {"Terran Engineering Bay": "Terran Science Facility", "Terran Armory": "Terran Science Facility",
         "Protoss Forge": "Protoss Templar Archives", "Protoss Cybernetics Core": "Protoss Fleet Beacon",
         "Zerg Evolution Chamber": "Zerg Hive", "Zerg Spire": "Zerg Hive"}
# 연구하지 않아도 쓰는 기술. "사용 불가" 로 막으면 못 쓰게 되니 쓰는 유닛이 있으면 열어 둔다
STILL = {2}                   # 두면 제자리에 서 있는 명령(ai_human_idle). 메딕은 고치러 가고 수송선과 동물은 돌아다닌다
FREE_TECH = {"Hyperion (Battlecruiser)": [8], "Zerg Lurker": [11], "Jim Raynor (Marine)": [0], "Gui Montag (Firebat)": [0], "Sarah Kerrigan (Ghost)": [1, 10],
             "Samir Duran (Ghost)": [1, 10], "Alexei Stukov (Ghost)": [1, 10],
             "Jim Raynor (Vulture)": [3], "Terran Medic": [34], "Tom Kazansky (Wraith)": [9],
             "Norad II (Battlecruiser)": [8], "Infested Kerrigan (Infested Terran)": [16, 17, 19],
             "Infested Duran": [1, 10, 16], "Hunter Killer (Hydralisk)": [11], "Devouring One (Zergling)": [11]}
DETECT = {"Zerg Spore Colony", "Protoss Photon Cannon", "Terran Missile Turret"}
POWERED = {"Protoss Photon Cannon", "Protoss Gateway", "Protoss Forge", "Protoss Cybernetics Core",
           "Protoss Shield Battery", "Protoss Robotics Facility", "Protoss Citadel of Adun",
           "Protoss Templar Archives", "Protoss Stargate", "Protoss Observatory", "Protoss Robotics Support Bay"}

TOP = {"concept", "worries", "players", "size", "aim", "terrain", "ship", "growth", "classes", "foes", "buildings",
       "bases", "finale", "disk", "disks", "text"}
MARK = "Terran Flag Beacon"       # 강화하는 곳에 세우는 표식
MORE = {"labs", "ai", "mana", "raid", "roam", "lives", "crowd", "bend", "options"}      # 바꿀 때만 적는다. ai 는 안 적으면 켜진다
INNER = {"aim": ({"heads", "level", "minutes"}, set()),
         "ship": ({"unit", "at", "radius", "start", "evolve", "upgrade", "store", "chooser", "choose_seconds", "guards"},
                  {"flying", "from", "posts", "heal"}),
         "growth": ({"point_every", "points", "evolve", "attack", "armor"}, {"start_level", "fork"}),
         "classes": ({"id", "pad", "stages"}, {"lab", "beacon", "support", "seats"}),
         "bases": ({"id", "at", "radius", "nest", "buildings", "spawn"}, {"raid", "nest_at", "spawn_at", "first"}),
         "disk": ({"unit"}, {"carry"}), "disks": ({"at", "base"}, set())}
TEXT = ("title", "description", "forces", "names", "classes", "bases", "briefing", "board", "intro", "goal_choose",
        "picked", "first", "goal", "upgrade", "point", "evolved", "enter", "nest_down", "disk", "out", "won", "lost")
# 뼈대에서 풀 수 있는 것. 까닭(사용자가 한 말)을 적는다. 여기 없는 기준은 놀 수 있는지를 재는 것이라 못 푼다
BEND = {"evolve": "진화가 한 번도 없는 판", "upgrade": "공격이나 방어 한쪽만 올리는 판",
        "terrain": "볼거리가 적은 벌판", "copy": "예시나 앞서 만든 맵과 닮은 판", "players": "사람 자리를 비워 두는 판",
        "levels": "강화 단계를 낮게 막거나 0 이 아닌 단계에서 시작하는 판",
        "labs": "강화 건물을 본거지에 섞은 판"}

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 정해 설계 파일을 새로 쓰세요. 무엇을 보고 정하는지는 NOTES.md 의
"맵마다 판단할 것" 에 있습니다. examples/ 는 보고 배우는 것이고, 베끼면 거절합니다.

  1. concept, worries   처한 상황 한 문장, 계속 하는 고민 두세 가지
  2. aim, players       몇 명이서(heads), 얼마나 어렵게(level), 몇 분짜리로(minutes). 자리는 안 적으면 여섯이 가득, 적의 수는 사람 수를 따라간다(crowd)
  3. terrain, size      타일셋과 칠할 차례. 둥근 땅(layers), 네모난 방(rects), 둘을 섞기
  4. ship, labs         본거지: 무엇이고 어디에 있나, 날아와 떨어지나, 어떻게 낫나. 강화 건물은 떨어진 구석에 모은다
  5. disks, bases       모을 것과 지키는 기지, 그 밖의 사냥터. 어디에 놓을지는 자유
  6. ai                 적이 스스로 짓고 쳐들어온다(안 적으면 이것). 정한 수만 나오게 하려면 false 로 하고 raid, roam
  7. foes, buildings    적과 건물의 체력·방어·피해
  8. classes, growth    직업(때리는 몸과 마법 쓰는 몸), 진화 갈래, 강화, mana
  9. lives              목숨이 여럿인가, 동료가 살리나. 안 적으면 하나
 10. finale             다 모은 뒤: 바로 승리, 돌아가기, 보스, 버티기
 11. text               제목과 안내문 전부

검사만 하려면 --check 를 붙입니다."""


class Rejected(ValueError):
    """기준에 못 미치는 설계. 까닭을 종류별로 모두 모아 알린다. reasons 는 목록이나 {종류: 목록}."""

    def __init__(self, reasons):
        groups = reasons if isinstance(reasons, dict) else {"": list(reasons)}
        self.reasons = [r for rows in groups.values() for r in rows]
        lines = ["이 설계로는 맵을 만들지 않습니다."]
        for name, rows in groups.items():
            lines += [f"[{name}]"] * bool(name and rows) + [f"  - {r}" for r in dict.fromkeys(rows)]
        super().__init__("\n".join(lines))


def load(path: str) -> dict:
    def once(pairs):
        # JSON 은 같은 이름을 두 번 적으면 말없이 뒤의 것만 남긴다
        names = [k for k, _ in pairs]
        twice = sorted({k for k in names if names.count(k) > 1})
        if twice:
            raise ValueError(f"{os.path.basename(path)}: 같은 칸을 두 번 적었습니다: {', '.join(twice)}. 능력치는 맵 전체에서 "
                             "유닛 종류마다 하나뿐이라 뒤에 적은 값만 남습니다. 하나로 합치거나 다른 유닛을 쓰세요")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        return ready(json.load(f, object_pairs_hook=once))


def ready(design: dict) -> dict:
    """안 적은 칸을 기본값으로 채운다: 사람은 가득, 강화는 끝까지."""
    grow = design.get("growth")
    if "concept" in design and isinstance(grow, dict):
        design.setdefault("players", MOST)
        for key in ("attack", "armor"):
            grow.setdefault(key, TOP_LEVEL - grow.get("start_level", 0))
        grow.setdefault("points", grow["attack"] + grow["armor"])
    return design


@functools.lru_cache(maxsize=1)
def own_units() -> dict:
    """이 레시피가 재어 둔 표. 여기 있는 유닛의 값은 공용 표보다 먼저 쓴다."""
    return load(os.path.join(HERE, "data", "units.json"))


@functools.lru_cache(maxsize=1)
def known_units() -> dict:
    """유닛 -> [부르는 이름, 처음부터 속업한 속도, 붙여 두는 업그레이드, 늘어난 사거리, 늘어난 방어]. 우리 표에 없으면 공용 표에서 채운다."""
    names = load(os.path.join(HERE, "data", "names.json"))
    return {**{n: [names.get(n, n), U.pace(n, True) or 4.5, [U.FASTER[n]] if n in U.FASTER else [], 0, 0]
               for n in U.table() if not barred(n, "foe", "placed")}, **own_units()}


# 시즈 모드로 바꾸면 유닛 종류가 달라진다. 직업이 쓰면 두 종류를 한 몸으로 센다
FORMS = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}


def forms(name: str) -> list[str]:
    return [name, FORMS[name]] if name in FORMS else [name]


def barred(name: str, role: str, by: str = "create") -> str | None:
    """그 자리에 못 쓰는 까닭. 게임이 막거나 놀이가 안 되는 것만 막는다. role: hero, mate, foe, token(소모품을 나타내는 유닛)."""
    stop = U.limits(name, by)
    if stop:
        return stop[0]
    row, pace = U.table()[name], U.pace(name)
    if U.building(name) or not row["staredit_group"] & 8:
        return "움직이는 유닛이 아닙니다"
    if role != "foe" and not pace:
        twin = next((a for a, b in FORMS.items() if b == name), None)
        return f"움직이지 못합니다. {twin} 를 적으면 시즈 모드도 함께 쓸 수 있습니다" if twin else "움직이지 못합니다"
    if role == "hero" and name in U.DIES:
        return "한 번 때리면 죽어 놀이가 끝납니다. 적이나 동료로는 쓸 수 있습니다"
    if role == "token" and (U.gun(name) or U.gun(name, "air") or name in U.AMMO):
        return "무기가 있어 혼자 싸우러 갑니다"
    if role == "token" and row["ai_human_idle"] not in STILL or role == "hero" and by == "placed" and any(w in name for w in U.STRAY):
        return "저 혼자 돌아다닙니다"
    return None


def unborn(text: str) -> list[str]:
    """트리거 글이 만들려는 유닛 가운데 게임에서 조용히 안 나오는 것."""
    names = sorted(set(re.findall(r'Create Unit(?: with Properties)?\("[^"]*", "([^"]+)"', text)))
    return [n for n in names if n in U.table() and U.limits(n)]


def nearest(role: str, by: str = "create") -> str:
    """대신 쓸 만한 것."""
    return ", ".join([n for n in own_units() if not barred(n, role, by)][:6] + ["Terran Civilian"] * (role == "token"))


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


def guns(stats: dict, name: str) -> dict:
    """무기가 달린 줄. 골리앗은 포탑 쪽에, 리버와 캐리어는 낳은 것에 달려 있다."""
    row = stats[name]
    if name in M.AMMO:
        what, reach, wait, hits, _ = M.AMMO[name]
        return {**stats[what], "ground_range": reach, "ground_cooldown": wait, "ground_hits": hits}
    if row["ground_weapon"] >= 130 and row["subunit1"] != 228:
        return next(r for r in stats.values() if r["id"] == row["subunit1"])
    return row


def weapons(stats: dict, name: str) -> set[int]:
    gun = guns(stats, name)
    return {w for w in (gun["ground_weapon"], gun["air_weapon"]) if w < 130}


def swell(design: dict, heads: int) -> float:
    """사람 수에 따라 적의 수에 곱하는 값. crowd 가 false 면 몇 명이 하든 가득 찬 인원의 값이다."""
    table = design.get("crowd")
    return (table or SWELL)[(design["players"] if table is False else heads) - 1]


def crowd(design: dict, n: int, heads: int) -> int:
    """설계에 적은 수(혼자일 때)를 그 인원의 수로 바꾼다. 바뀌는 것은 적의 수뿐이다."""
    return max(1, round(n * swell(design, heads)))


def usual(design: dict) -> int:
    """진화가 끝날 때까지 버는 강화 점수. 모의가 얼마나 키웠는지 가늠할 때 쓴다."""
    grow = design["growth"]
    return min(grow["points"], (grow["evolve"] or [20 * grow["point_every"]])[-1] // grow["point_every"])


def seed(design: dict) -> int:
    """무늬를 정하는 수. 안 적으면 concept 글에서 뽑아 맵마다 다르게 한다."""
    return design["terrain"].get("seed") or zlib.crc32(design["concept"].encode()) % 9973 + 1


def start_level(design: dict) -> int:
    """공격과 방어가 시작하는 단계."""
    return design["growth"].get("start_level", 0)


def seats(cls: dict) -> int:
    return cls.get("seats", 1)


def nodes(cls: dict) -> list[dict]:
    """진화 단계를 갈래까지 펼친 것: {"n": 번호, "level": 몇 단계, "spec": 설정, "next": 다음 번호들}.

    stages 의 한 칸에 설정을 여럿 적으면 갈래다. after 는 앞 단계의 몇째 갈래에서 이어지는지고, 빼면 어디서든 이어진다.
    """
    rows, out = [s if isinstance(s, list) else [s] for s in cls["stages"]], []
    for level, row in enumerate(rows):
        for pick, spec in enumerate(row, 1):
            out.append({"n": len(out) + 1, "level": level, "pick": pick, "spec": spec})
    for a in out:
        a["next"] = [b["n"] for b in out if b["level"] == a["level"] + 1 and b["spec"].get("after", a["pick"]) == a["pick"]]
    return out


def bodies(cls: dict) -> list[dict]:
    return [a["spec"] for a in nodes(cls)]


def paths(cls: dict) -> list[dict]:
    """갈래마다 하나씩, 한 줄로 이어진 직업. 모의는 이것으로 잰다."""
    table = {a["n"]: a for a in nodes(cls)}

    def walk(n):
        a = table[n]
        return [[a["spec"], *rest] for m in a["next"] for rest in walk(m)] if a["next"] else [[a["spec"]]]
    return [{**cls, "stages": row} for row in walk(1)]


def fixed(stats: dict, name: str) -> bool:
    """건물인가."""
    return bool(stats[name]["staredit_group"] & 16)


def flies(stats: dict, cls: dict) -> bool:
    """처음 몸이 나나."""
    return stats[bodies(cls)[0]["unit"]]["flyer"]


def sieged(spec: dict) -> dict:
    """시즈 모드의 능력치. siege 를 안 적으면 원래 게임의 비율(70/30)만큼 세다."""
    more = {k: round(spec[k] * 7 / 3) for k in ("damage", "bonus") if spec.get(k)}
    return {**{k: v for k, v in spec.items() if k != "siege"}, "name": spec.get("name") or known_units()[spec["unit"]][0], "unit": FORMS[spec["unit"]], **more, **spec.get("siege", {})}


def fighters(design: dict) -> list[tuple[str, dict]]:
    """능력치를 새로 정하는 유닛과 건물: (어디에 적힌 것인지, 설정)."""
    out = [(f"classes {c['id']} {a['level'] + 1}단계", a["spec"]) for c in design["classes"] for a in nodes(c)]
    out += [(f"foes {key}", s) for key, s in design["foes"].items()]
    out += [(f"buildings {name}", {"unit": name, **s}) for name, s in design["buildings"].items()]
    out += [(f"guards {g['unit']}", g) for g in design["ship"]["guards"]]
    out += [("finale 보스", design["finale"])] if design["finale"]["kind"] == "boss" else []
    out += M.rides(design, bodies) + [(where, s) for where, s, _ in O.followers(design)]
    return out + [(f"forms {where}", sieged(s)) for where, s in out if s["unit"] in FORMS and where.startswith(("classes", "foes"))]


def upgrades_of(stats: dict, cls: dict) -> tuple[list[int], list[int]]:
    """그 직업이 쓰는 (공격들, 방어들) 업그레이드 번호. 계열을 바꿔 진화하면 여럿이다."""
    rows = [guns(stats, s["unit"]) for s in bodies(cls) if weapons(stats, s["unit"])]
    attack = {g["ground_dmg_upgrade"] if g["ground_weapon"] < 130 else g["air_dmg_upgrade"] for g in rows}
    return sorted(attack & set(LABS)), sorted({stats[s["unit"]]["armor_upgrade"] for s in bodies(cls)} & set(LABS))


def labs_of(stats: dict, cls: dict) -> list[str]:
    return sorted({LABS[u] for ups in upgrades_of(stats, cls) for u in ups})


def techs_of(design: dict, stats: dict, cls: dict) -> list[str]:
    """강화를 계속 올리려면 가지고 있어야 하는 건물. 3단계에서 시작하면 필요 없다."""
    return [] if start_level(design) >= 3 else sorted({NEEDS[n] for n in labs_of(stats, cls) if n in NEEDS})


def tools(design: dict, stats: dict, cls: dict) -> list[str]:
    """강화하는 동안 빌려 쓰는 건물 모두. 프로토스 건물은 제 파일런이 있어야 돌아간다."""
    rows = labs_of(stats, cls) + techs_of(design, stats, cls)
    return rows + ["Protoss Pylon"] * bool(set(rows) & POWERED)


def shape(design: dict) -> list[str]:
    """빠진 칸과 모르는 칸. 여기를 지나야 나머지가 안심하고 읽는다."""
    bad = [f"{key} 가 없습니다" for key in sorted(TOP - set(design))]
    more = sorted(set(design) - TOP - MORE)
    for name, (need, spare) in INNER.items():
        rows = design.get(name)
        for row in rows if isinstance(rows, list) else [rows] if rows else []:
            bad += [f"{name} {row.get('id', '')}: {k} 가 없습니다" for k in sorted(need - set(row))]
            more += [f"{name}.{k}" for k in sorted(set(row) - need - spare)]
    if more:
        bad.append(f"모르는 칸입니다: {', '.join(more)}. 쓸 수 있는 칸은 NOTES.md 의 '설계 파일 형식' 에 있습니다. "
                   "거기 없는 규칙은 --extra-triggers 로 얹습니다")
    zone, mixed = design.get("labs"), [c.get("id") for c in design.get("classes", []) if "lab" in c]
    if zone is not None and not (isinstance(zone, list) and len(zone) == 4 and all(isinstance(v, int) and v >= 0 for v in zone)):
        bad.append("labs(강화 구역)는 타일 [x, y, 너비, 높이] 입니다")
    if zone is None and len(mixed) < len(design.get("classes", [])):
        bad.append("labs(강화 구역) 가 없습니다. 사냥터와 본거지에서 떨어진 가장자리의 [x, y, 너비, 높이] 를 적고 높은 지형으로 두르세요")
    if mixed and "labs" not in design.get("bend", {}):
        bad.append(f"직업 {', '.join(map(str, mixed))} 의 강화 건물(lab)이 본거지에 섞입니다. lab 을 빼고 labs 에 모으세요. 일부러라면 bend.labs 에 까닭을 적으세요")
    bend = design.get("bend", {})
    if set(bend) - set(BEND) or not all(isinstance(v, str) and v.strip() for v in bend.values()):
        bad.append(f"bend: 풀 수 있는 것은 {', '.join(BEND)} 이고 까닭(사용자가 한 말)을 글로 적습니다. 다른 기준은 놀 수 있는지를 재는 것이라 못 풉니다")
    if bad:
        return bad
    if not all(c["stages"] and not isinstance(c["stages"][0], list) for c in design["classes"]):
        return ["classes[].stages 의 첫 칸은 갈래 없이 하나만 적으세요"]
    bad += T.shape(design) + M.shape(design) + P.shape(design)
    if bad:
        return bad
    text = design["text"]
    bad += [f"text.{k} 가 비었습니다" for k in (*TEXT, *P.words(design)) if not text.get(k)]
    for group in ("classes", "bases"):
        for row in design[group]:
            for k in ("name", "hint"):
                if not text.get(group, {}).get(row["id"], {}).get(k):
                    bad.append(f"text.{group}.{row['id']}.{k} 가 비었습니다")
    bad += [f"text.names.{k} 가 비었습니다" for k in ("ship", "chooser", "lab", "upgrade", "disk") if not text.get("names", {}).get(k)]
    if re.search(r"을\(를\)|이\(가\)|은\(는\)|과\(와\)|\(으\)로", json.dumps(text, ensure_ascii=False)):
        bad.append("글에 을(를) 같은 조사가 있습니다. {이름|을} 로 적으면 받침을 보고 고릅니다")
    if not bad:
        bad = colors(design) + O.shape(design)
    return bad


COLORS = {2: "기본색", 3: "노랑", 4: "흰색", 6: "빨강", 7: "초록"}        # 게임 안 글에 쓰는 색. 표는 recipes/README.md 의 "글"


def colors(design: dict) -> list[str]:
    """임무 목표에 색이 있는지, 정해진 색만 쓰는지. 맵 제목과 설명은 화면이 달라 안 본다."""
    bad, text = [], {k: v for k, v in design["text"].items() if k not in ("title", "description")}
    bad += [f"text.{k}: 임무 목표에 색이 없습니다. 이기는 조건은 \\u0007(초록), 할 일은 \\u0003(노랑), 목숨은 \\u0006(빨강), "
            "숫자와 이름은 \\u0004(흰색)로 띄우고 \\u0002 로 돌아옵니다" for k in ("goal_choose", "goal") if not re.search("[\3\4\6\7]", text[k])]

    def walk(where, v):
        for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
            walk(f"{where}.{k}", x)
        if isinstance(v, str):
            odd = sorted({ord(c) for c in v if ord(c) < 32 and c != "\n"} - set(COLORS))
            if odd:
                bad.append(f"{where}: 쓰지 않는 색 코드 {', '.join(f'0x{n:02X}' for n in odd)}. "
                           f"쓸 수 있는 것: {', '.join(f'0x{n:02X} {name}' for n, name in COLORS.items())}")
    walk("text", text)
    walk("options", design.get("options", {}))
    return bad


FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25)}       # 폭발형·진동형이 작은·중간·큰 유닛에 들어가는 몫


def power(stats: dict, spec: dict) -> float:
    """초당 피해. 작은 적과 큰 적에게 들어가는 몫의 평균으로 셈한다."""
    gun = guns(stats, spec["unit"])
    if not spec.get("damage"):
        return 0
    return (spec["damage"] * max(1, gun["ground_hits"]) / max(1, gun["ground_cooldown"]) * 23.81
            * sum(FACTOR.get(gun["ground_dmg_type"], (1, 1, 1))) / 3)


def core(design: dict, stats: dict) -> list[str]:
    """빼면 다른 놀이가 되는 것: 나가서 사냥하고, 진화하고 강화하고, 지키는 것을 뚫어 모은다."""
    bad, bend, steps = [], design.get("bend", {}), design["growth"]["evolve"]
    aim, ids = design["aim"], [b["id"] for b in design["bases"]]
    if not design["disks"]:
        bad.append("disks 가 비었습니다. 모을 것이 하나는 있어야 끝이 납니다")
    if len(design["disks"]) > 8:
        bad.append("disks 는 8개까지입니다. 값을 적을 칸이 모자랍니다")
    homes = [d["base"] for d in design["disks"]]
    if set(homes) - set(ids) or len(set(homes)) != len(homes):
        bad.append("디스크마다 지키는 기지(disks.base)가 하나씩 달라야 합니다")
    if set(ids) <= set(homes):
        bad.append("디스크 없는 기지(사냥터)가 하나는 있어야 처음에 클 곳이 있습니다")
    if not 1 <= design["players"] <= MOST:
        bad.append(f"players 는 1~{MOST} 입니다. 안 적으면 {MOST} 입니다")
    elif design["players"] < MOST and "players" not in bend:
        bad.append(f"사람 자리가 {design['players']}개뿐입니다. {MOST}명까지 앉을 수 있으니 players 를 빼세요. 일부러 비우려면 bend.players 에 까닭을 적으세요")
    if not 1 <= aim["heads"] <= design["players"]:
        bad.append("aim.heads(난이도를 맞출 인원)는 1명부터 players 까지입니다")
    if aim["level"] not in LEVELS:
        bad.append(f"aim.level 은 {', '.join(LEVELS)} 가운데 하나입니다")
    low, high = (aim["minutes"] + [0, 0])[:2] if isinstance(aim["minutes"], list) else (0, 0)
    if not 5 <= low < high <= 120 or high < low * 1.3:
        bad.append("aim.minutes 는 [짧으면, 길면] 분입니다. 5~120분 안에서 긴 쪽을 1.3배 넘게 적으세요")
    if sum(map(seats, design["classes"])) < design["players"]:
        bad.append(f"직업 자리가 {sum(map(seats, design['classes']))}개라 {design['players']}명이 다 못 고릅니다. 직업을 늘리거나 classes[].seats(같은 직업을 고를 수 있는 사람 수)를 올리세요")
    if not steps and "evolve" not in bend or len(steps) > 6 or steps != sorted(set(steps)):
        bad.append("growth.evolve 는 커지는 점수 1~6개입니다. 진화 없는 판을 바라면 bend.evolve 에 까닭을 적으세요")
    for c in design["classes"]:
        if len(c["stages"]) != len(steps) + 1:
            bad.append(f"직업 {c['id']}: 단계가 {len(c['stages'])}개입니다. 진화 점수가 {len(steps)}개라 {len(steps) + 1}개여야 합니다")
            continue
        table = {a["n"]: a for a in nodes(c)}
        for a in table.values():
            if a["level"] < len(steps) and not a["next"]:
                bad.append(f"직업 {c['id']}: {a['spec']['unit']} 다음에 이어지는 단계가 없습니다. 다음 칸의 after 를 보세요")
            if a["level"] and not any(a["n"] in b["next"] for b in table.values()):
                bad.append(f"직업 {c['id']}: {a['spec']['unit']} 로 진화할 길이 없습니다. after 를 보세요")
            for b in (table[n] for n in a["next"]):
                worth = lambda s: (s["hp"] + s.get("shields", 0)) * max(1, power(stats, s))
                if not M.vague([a["spec"], b["spec"]]) and worth(b["spec"]) <= worth(a["spec"]):
                    bad.append(f"직업 {c['id']}: {b['spec']['unit']} 로 진화하면 오히려 약해집니다(체력 x 초당 피해). 진동형 무기(고스트·"
                               "벌처·파이어뱃)는 큰 유닛과 건물에 4분의 1만 들어가니 damage 를 더 크게 적으세요")
    return bad


# 난이도마다 (덤벙대는 사람, 보통 사람, 조심하는 사람) 이 이기는 몫의 폭. balance.py 가 잰다
LEVELS = {"쉬움": ((.5, 1), (.8, 1), (.9, 1)), "보통": ((0, .9), (.5, 1), (.75, 1)),
          "어려움": ((0, .5), (0, .8), (.5, 1)), "아주 어려움": ((0, .25), (0, .5), (.1, .75))}


def hints(design: dict, stats: dict) -> list[str]:
    """거절할 일은 아니지만 알고 정했는지 볼 것."""
    out, (wide, high), ship = [], design["size"], design["ship"]["at"]
    if T.on(design):
        out.append(f"적은 {T.race(design)} AI({T.level(design)}, {T.script(design)})로 스스로 짓고 쳐들어옵니다. 본진은 {T.main(design)['id']} 입니다. "
                   "이 AI 가 만드는 적과 습격은 모의에 없어 난이도를 못 쟀습니다")
        if "raid" in design:
            out.append("AI 와 raid(정한 습격)를 함께 켰습니다. 정한 수만 오게 하려면 ai 를 false 로 하세요")
    known, label = own_units(), lambda s: s.get("name") or known_units()[s["unit"]][0]
    for where, s in fighters(design):
        if s["unit"] not in known and where.split()[0] in ("classes", "foes", "finale", "options.mates", "options.supplies"):
            rough, needs = U.rough(s["unit"]), U.needs(s["unit"])
            out += [f"{where}({label(s)}): {n}" for n in dict.fromkeys(([rough + ". 모의가 힘을 잘 못 재니 게임에서 확인하세요"] if rough else []) + [n for n in needs if "탄을" not in n and n != rough])]
            if s["unit"] in FORMS:
                out.append(f"{where}({label(s)}): 시즈 모드는 모의에 없습니다. 게임에서 확인하세요")
            if not U.pace(s["unit"]) and where.startswith("foes"):
                out.append(f"{where}({label(s)}): 제자리에서만 싸웁니다")
    for where, s, _ in O.followers(design):
        if stats[s["unit"]]["flyer"]:
            out.append(f"{where}: 나는 동료라 성큰 같은 지상 포탑이 못 때립니다. 너무 세지 않은지 게임에서 확인하세요")
    cast = {t for c in design["classes"] for s in bodies(c) for t in M.casts(s)}
    for i in O.items(design):
        both = cast & set(M.CASTERS.get(i["unit"], ((),))[0] + M.MORE.get(i["unit"], ()))
        if both:
            out.append(f"options.supplies {i['id']}: 소모품({label(i)})도 직업이 쓰는 마법({', '.join(M.MAGIC[t][0] for t in sorted(both))})을 쓸 수 있게 됩니다. 싫으면 unit 을 바꾸세요")
    for c in design["classes"]:
        if not any(upgrades_of(stats, c)):
            out.append(f"직업 {c['id']} 는 올릴 공격도 방어도 없어 강화 건물을 안 놓습니다")
    magic = [c["id"] for c in design["classes"] if M.vague(bodies(c))]
    if magic:
        out.append(f"마법이나 숨기, 낳은 것으로 싸우는 직업({', '.join(magic)})은 난이도를 못 쟀습니다. 나머지 직업으로만 잽니다")
    for c in design["classes"]:
        if max(map(len, upgrades_of(stats, c))) > 1:
            out.append(f"직업 {c['id']} 는 진화하며 강화 계열이 바뀝니다. 앞 계열에 올린 강화는 새 몸에 안 듣습니다")
    for key, what in ([] if T.on(design) else [("raid", "습격이 없습니다"), ("roam", "돌아다니는 적이 없습니다")]) + [("lives", "목숨은 하나입니다")]:
        if key not in design:
            out.append(f"{key} 를 안 적었습니다. {what}")
    if "seed" not in design["terrain"]:
        out.append("terrain.seed 를 안 적어 concept 글에서 뽑은 수로 무늬를 정합니다")
    if design.get("crowd") is False:
        out.append(f"인원 보정을 껐습니다. 몇 명이 하든 {design['players']}명일 때의 적이 나옵니다")
    else:
        out.append("인원 보정이 켜져 있습니다. 적의 수만 는다: " + ", ".join(f"{h}명 {swell(design, h)}배" for h in range(1, design["players"] + 1)) + ". 끄려면 crowd 를 false 로")
    far = lambda b: math.hypot((b["at"][0] - ship[0]) / wide, (b["at"][1] - ship[1]) / high)
    homes = {d["base"] for d in design["disks"]}
    corner = [b for b in design["bases"] if b["id"] in homes and min(b["at"][0], wide - b["at"][0]) < wide * .25 and min(b["at"][1], high - b["at"][1]) < high * .25]
    if .35 < ship[0] / wide < .65 and .35 < ship[1] / high < .65 and len(corner) >= len(homes) * .75 and len(homes) > 2:
        out.append("본거지가 가운데이고 모을 것이 구석마다 있습니다. 이 레시피에서 가장 흔한 구도입니다. 고민에 맞아서 고른 것인지 보세요")
    if max(map(far, design["bases"])) < .3:
        out.append("모든 기지가 본거지에서 가깝습니다. 나갔다 돌아오는 맛이 적을 수 있습니다")
    return out


def parts(design: dict, stats: dict) -> list[str]:
    """유닛과 수치가 서로 부딪치지 않는지."""
    bad, known, seen, armed = [], known_units(), {}, {}
    ids = [c["id"] for c in design["classes"]] + [b["id"] for b in design["bases"]]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"[a-z0-9_]+", i) for i in ids):
        bad.append("직업과 기지의 id 는 영어 소문자로, 서로 다르게 적으세요")
    for where, spec in fighters(design):
        name = spec["unit"]
        if name not in stats:
            bad.append(f"{where}: {name} 은 없는 유닛입니다")
            continue
        # 첫 단계는 비콘 옆에 놓아 둔 견본을 주는 것이라, 되살아나지 않는 판이면 트리거로 못 만드는 유닛도 된다
        role = "hero" if where.startswith("classes") else "foe" if where.startswith(("foes", "finale")) else "mate" if where.startswith(("options", "rides")) else None
        given = role == "hero" and where.endswith(" 1단계")
        why = role and ((barred(name, role, "placed") if given else None) or (None if given and not design.get("lives") else barred(name, role)))
        if why:
            bad.append(f"{where}: {name} 은 못 씁니다. {why}. 대신 쓸 만한 것: {nearest(role)}")
        if name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다. 체력과 이름을 따로 정할 수 없습니다")
        seen[name] = where
        if where.startswith("buildings") and not fixed(stats, name):
            bad.append(f"{where}: 건물이 아닙니다")
        for w in weapons(stats, name):
            if spec.get("damage") is None:
                bad.append(f"{where}: {name} 은 때리는 유닛이라 damage 가 필요합니다")
            if armed.get(w, name) != name:
                bad.append(f"{where}: {name} 과 {armed[w]} 이 같은 무기를 써서 피해를 따로 정할 수 없습니다")
            armed[w] = name
        if not 1 <= spec.get("hp", 0) <= 9999 or not 0 <= spec.get("armor", -1) <= 50:
            bad.append(f"{where}: hp 는 1~9999, armor 는 0~50 입니다")
    if bad:
        return bad
    # 배·강화 건물처럼 원래 값을 쓰는 것이 겹치면 그 값이 설계 값을 덮어쓴다
    ship, plain = design["ship"], {}
    born = {"ship.chooser": ship["chooser"], **({"ship.flying": ship["flying"], "ship.unit": ship["unit"]} if "flying" in ship else {}),
            **({"disk.unit": design["disk"]["unit"]} if design["disk"].get("carry") else {})}
    for where, name in born.items():
        if U.limits(name):
            bad.append(f"{where}: {name} 은 못 씁니다. {U.limits(name)[0]}")
    shown = {g["unit"]: f"options {g['id']}" for g in O.items(design)}
    for key in ("unit", "flying", "chooser"):
        if key in ship:
            plain[ship[key]] = f"ship.{key}"
    plain[design["disk"]["unit"]] = "disk.unit"
    for c in design["classes"]:
        plain[c.get("beacon", "Terran Beacon")] = f"classes {c['id']}.beacon"
        for lab in labs_of(stats, c) + techs_of(design, stats, c):
            plain[lab] = f"classes {c['id']} 의 강화 건물"
    if len(shown) < len(O.items(design)):
        bad.append("options.supplies: 두 소모품이 같은 유닛입니다. 생김새도 이름도 같아 가려 쓸 수 없습니다")
    for name, where in shown.items():
        if name in seen or name in plain:
            bad.append(f"{where} 과 {seen.get(name) or plain[name]} 이 같은 유닛({name})입니다. 이름을 따로 정할 수 없습니다")
    for name, where in plain.items():
        if name not in stats:
            bad.append(f"{where}: {name} 은 없는 유닛입니다")
        elif name in seen:
            bad.append(f"{seen[name]} 과 {where} 이 같은 유닛({name})입니다. 능력치는 종류마다 하나뿐이니 한쪽을 다른 것으로 바꾸세요")
    for c in design["classes"]:
        if not 1 <= seats(c) <= MOST:
            bad.append(f"직업 {c['id']}: seats 는 1~{MOST} 입니다")
        for a in nodes(c):
            s = a["spec"]
            gun = guns(stats, s["unit"])
            lifts = (gun["ground_dmg_upgrade"] if gun["ground_weapon"] < 130 else gun["air_dmg_upgrade"]) in LABS
            if s.get("damage") and lifts and s.get("bonus", 0) < 1:
                bad.append(f"직업 {c['id']}: {s['unit']} 의 bonus 가 없어 공격 강화가 헛돈입니다")
            if s.get("damage") and s["damage"] <= start_level(design) * s.get("bonus", 0):
                bad.append(f"직업 {c['id']}: {s['unit']} 는 {start_level(design)}단계에서 시작하므로 damage 가 bonus 의 {start_level(design)}배보다 커야 합니다")
            if a["next"] and guns(stats, s["unit"])["ground_weapon"] >= 130 and not M.drip(c, a):
                bad.append(f"직업 {c['id']}: {s['unit']} 는 땅을 못 때려서 경험치가 안 올라 진화를 못 합니다. 그 단계에 xp(1초에 저절로 오르는 점수)를 적으세요")
            if M.drip(c, a) and "posts" not in design["ship"]:
                bad.append(f"직업 {c['id']}: 저절로 오르는 경험치는 ship.posts(지킬 건물)가 있어야 합니다")
    wings = sorted(k for k, s in design["foes"].items() if stats[s["unit"]]["flyer"])
    wings += ["AI 가 만드는 공중 유닛"] * T.on(design)
    shoots = [c for c in design["classes"] if any(guns(stats, s["unit"])["air_weapon"] < 130 or M.casts(s) for s in bodies(c))]
    if (wings or design["finale"]["kind"] == "boss" and stats[design["finale"]["unit"]]["flyer"]) and len(shoots) * 2 < len(design["classes"]):
        bad.append(f"나는 적({', '.join(wings) or '보스'})이 있는데 하늘을 쏘거나 마법을 쓰는 직업이 {len(shoots)}개뿐입니다. 절반은 되어야 합니다")
    foes, places = design["foes"], design["buildings"]
    for b in design["bases"]:
        units = [b["nest"]] + [row[0] for row in b["buildings"]]
        for name in units:
            if name not in places:
                bad.append(f"기지 {b['id']}: {name} 의 능력치가 buildings 에 없습니다")
        if not b["spawn"] or any(s["foe"] not in foes for s in b["spawn"]):
            bad.append(f"기지 {b['id']}: spawn 이 비었거나 모르는 적입니다")
        if len({s["foe"] for s in b["spawn"]}) != len(b["spawn"]):
            bad.append(f"기지 {b['id']}: 같은 적을 두 줄로 적었습니다")
        if set(units) & POWERED and "Protoss Pylon" not in units:
            bad.append(f"기지 {b['id']}: 파일런이 없어 건물이 꺼져 있습니다")
        for row in b["buildings"]:
            if len(row) > 2 and row[2] and isinstance(row[2][0], list) and len(row[2]) != row[1]:
                bad.append(f"기지 {b['id']}: {row[0]} {row[1]}채인데 자리는 {len(row[2])}개입니다. 수를 맞추세요")
            if len(row) > 3 and row[1] != 1:
                bad.append(f"기지 {b['id']}: 사람이 많을 때만 세우는 건물은 한 줄에 하나씩 적으세요")
        for o in design["bases"]:
            if o["id"] < b["id"] and math.dist(o["at"], b["at"]) < o["radius"] + b["radius"] + 2:
                bad.append(f"기지 {b['id']} 와 {o['id']} 가 겹칩니다. radius 를 줄이거나 떼어 놓으세요")
        if math.dist(b["at"], design["ship"]["at"]) < b["radius"] + design["ship"]["radius"] + 3:
            bad.append(f"기지 {b['id']} 가 배에 너무 가깝습니다. 배에서 적과 싸우며 계속 회복하게 됩니다")
        for d in design["disks"]:
            if d["base"] == b["id"] and math.dist(d["at"], b["at"]) > b["radius"] + 2:
                bad.append(f"기지 {b['id']} 의 디스크가 기지 밖에 있습니다")
        if b["nest"] in [row[0] for row in b["buildings"]]:
            bad.append(f"기지 {b['id']}: 적이 나오는 건물(nest)과 같은 건물을 또 놓았습니다. 어느 것을 부숴야 하는지 알 수 없습니다")
    fixed_foes = {k for k, s in foes.items() if s["unit"] in stats and not U.pace(s["unit"]) and U.pace(s["unit"]) is not None}
    comes = {"raid.gates": [k for g in P.gates(design) for k in g["foes"]], "roam": [r["foe"] for r in P.roams(design)], "finale.waves": list(design["finale"].get("waves", {})),
             "bases[].raid": [s["foe"] for b in P.raiders(design) for s in b["spawn"]]}
    for where, keys in comes.items():
        if fixed_foes & set(keys):
            bad.append(f"{where}: {', '.join(sorted(fixed_foes & set(keys)))} 는 움직이지 못해 오지 않습니다. 다른 적으로 바꾸세요")
    if "comes" in design["finale"] and U.pace(design["finale"]["unit"]) == 0:
        bad.append("finale.comes: 보스가 움직이지 못해 오지 않습니다. comes 를 빼거나 다른 보스로 바꾸세요")
    g, bend = design["growth"], design.get("bend", {})
    if not 0 <= g["points"] <= 2 * TOP_LEVEL or g["point_every"] <= 0:
        bad.append(f"growth.points(받는 강화 점수)는 0~{2 * TOP_LEVEL}, point_every 는 1 이상입니다")
    if start_level(design) not in (0, 3):
        bad.append("growth.start_level 은 0(요구 건물을 함께 받는다)이나 3(요구 건물 없이 끝까지 오른다)입니다")
    if min(g["attack"], g["armor"]) < 0 or max(g["attack"], g["armor"]) + start_level(design) > TOP_LEVEL:
        bad.append(f"growth.attack 과 armor 는 0 부터, 시작 단계까지 더해 {TOP_LEVEL} 까지입니다")
    if "upgrade" not in bend and min(g["attack"], g["armor"]) < 1:
        bad.append("growth.attack 과 armor 를 둘 다 열어야 어느 것을 올릴지 고민이 됩니다. 한쪽만 바라면 bend.upgrade 에 까닭을 적으세요")
    short = any(0 < g[k] + start_level(design) < TOP_LEVEL for k in ("attack", "armor")) or g["points"] < g["attack"] + g["armor"]
    if (short or start_level(design)) and "levels" not in bend:
        bad.append(f"강화가 {start_level(design)}단계에서 시작해 공격 {g['attack']}, 방어 {g['armor']}까지, 모두 {g['points']}번뿐입니다. 0 에서 {TOP_LEVEL} 까지가 기본이니 growth 의 "
                   "attack, armor, points, start_level 을 빼고 적을 더 세게 하세요. 요구 건물은 까닭이 안 됩니다. 사용자가 정한 단계면 bend.levels 에 그 말을 적으세요")
    if g["attack"] + g["armor"] < g["points"] and not O.goods(design):
        bad.append(f"강화 점수를 {g['points']}점 받는데 쓸 곳은 {g['attack'] + g['armor']}점뿐입니다. points 를 줄이세요")
    many = design.get("crowd", SWELL)
    if many is not False and not (isinstance(many, list) and len(many) >= design["players"] and many[0] == 1 and many == sorted(many)):
        bad.append(f"crowd 는 혼자일 때를 1 로 두고 인원마다 하나씩, 줄지 않게 적는 배수입니다. 예: {SWELL}. 사람 수에 맞추지 않으려면 false 로 적으세요")
    full = T.eats(design, stats, design["players"]) if T.on(design) and not bad and 1 <= design["players"] <= MOST else 0
    if full > T.ROOM:
        bad.append(f"{design['players']}명일 때 지키는 적이 인구 {full:.0f} 를 먹습니다. 게임의 한도가 200 이라 {T.ROOM} 을 넘으면 AI 가 병력을 못 만듭니다. "
                   "bases[].spawn[].cap 이나 crowd 의 배수를 줄이고 적 하나하나를 세게 하세요")
    if not 15 <= design["ship"]["choose_seconds"] <= 90:
        bad.append("ship.choose_seconds 는 15~90초입니다. 길면 다 고른 사람이 기다립니다")
    if "posts" in design["ship"] and design["ship"]["posts"]["unit"] not in {x["unit"] for x in design["ship"]["guards"]}:
        bad.append("ship.posts.unit 은 guards 에 있는 건물이어야 합니다")
    mine = {s["unit"]: f"직업 {c['id']}" for c in design["classes"] for s in bodies(c)}
    mine.update({g["unit"]: "ship.guards" for g in design["ship"]["guards"]})
    mine.update({s["unit"]: where for where, s in M.rides(design, bodies) + [(w, s) for w, s, _ in O.followers(design)]})
    mine.update({g["unit"]: f"options {g['id']}" for g in O.items(design)})
    return bad + T.clash(design, stats, weapons, mine) + P.clash(design, stats) + O.clash(design, stats)


def check(design: dict, stats: dict) -> None:
    bad = shape(design)
    if bad:
        raise Rejected({"빠진 칸과 모르는 칸": bad})
    names = [(where, s["unit"]) for where, s in fighters(design) if s["unit"] not in stats]
    if names:
        raise Rejected({"유닛": [f"{where}.unit: {name} 은 없는 유닛입니다. NOTES.md 의 유닛 표에서 고르세요" for where, name in names]})
    found = {"뼈대": core(design, stats), "유닛과 수치": parts(design, stats)}
    if any(found.values()):
        raise Rejected(found)


def swap(design: dict, pairs: list[str]) -> None:
    """--unit 자리=유닛. 자리는 '직업.단계'(갈래면 '직업.단계.몇째')나 적 이름이다. 한국어 이름도 된다. 수치는 그 자리 것을 쓴다."""
    korean = {v[0]: k for k, v in known_units().items() if k not in FORMS.values()}
    spots = dict(design["foes"])
    for c in design["classes"]:
        for k, row in enumerate(c["stages"], 1):
            spots.update({f"{c['id']}.{k}.{j}": s for j, s in enumerate(row, 1)} if isinstance(row, list) else {f"{c['id']}.{k}": row})
    for pair in pairs:
        spot, sep, name = (s.strip() for s in pair.partition("="))
        if not sep or spot not in spots:
            raise ValueError(f"--unit 은 자리=유닛 꼴입니다. 자리: {', '.join(spots)}")
        spots[spot]["unit"] = korean.get(name, name)
        spots[spot].pop("name", None)


# --- 닮음 ---

def likeness(design: dict, other: dict, name: str) -> list[str]:
    """다른 설계를 베꼈는지. 자리(뒤집고 돌린 것까지), 직업과 적의 구성, 글을 견준다."""
    if "copy" in design.get("bend", {}):
        return []

    def spots(d):
        homes = {x["base"] for x in d["disks"]}
        return [("ship", *d["ship"]["at"], *d["size"])] + [("home" if b["id"] in homes else "hunt", *b["at"], *d["size"]) for b in d["bases"]]

    def turned(rows, k):
        out = []
        for kind, x, y, w, h in rows:
            x, y = x / w, y / h
            x, y = (1 - x if k & 1 else x), (1 - y if k & 2 else y)
            out.append((kind, *((y, x) if k & 4 else (x, y))))
        return out

    def words(d):
        out = []
        def walk(v):
            for x in v.values() if isinstance(v, dict) else v if isinstance(v, list) else ():
                walk(x)
            if isinstance(v, str):
                out.extend(re.sub(r"[\x01-\x08]", "", ln).strip() for ln in v.split("\n") if len(ln.strip()) > 9)
        walk(d["text"])
        return set(out)

    bad, mine, theirs = [], turned(spots(design), 0), spots(other)
    if len(mine) == len(theirs):
        for k in range(8):
            gap = [min((math.dist(a[1:], b[1:]) for b in turned(theirs, k) if a[0] == b[0]), default=1) for a in mine]
            if sum(gap) / len(gap) < .06:
                bad.append(f"배와 기지 자리가 {name} 과 거의 같습니다(뒤집거나 돌린 것도 같은 것으로 셉니다). 구도를 새로 잡으세요")
                break
    units = lambda d: ({s["unit"] for c in d["classes"] for s in bodies(c)}, {s["unit"] for s in d["foes"].values()} | set(d["buildings"]))
    same = [len(a & b) / max(1, len(a | b)) for a, b in zip(units(design), units(other))]
    if min(same) > .7:
        bad.append(f"직업과 적의 유닛이 {name} 과 {min(same) * 100:.0f}% 겹칩니다. 직업이나 적의 구성을 바꾸세요")
    text = words(design)
    copied = len(text & words(other))
    if copied > max(3, len(text) * .2):
        bad.append(f"글 {len(text)}줄 가운데 {copied}줄이 {name} 과 같습니다. 이 맵의 상황에 맞게 새로 쓰세요")
    return bad
