"""설계 파일을 읽고, 놀이가 되는 설계인지 본다.

설계에는 맵마다 새로 정할 것이 모두 들어 있다. 무엇을 어떤 차례로 정하는지는 NOTES.md 의
"새 맵을 설계하는 순서" 에 있다. 여기서 재는 것은 맵을 만들지 않아도 알 수 있는 것뿐이고,
난이도는 balance.py, 지형과 자리는 recipe.py 가 잰다.
"""
from __future__ import annotations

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
import options as O   # noqa: E402
import pieces as P    # noqa: E402
import scmap     # noqa: E402
from scmap import CliError  # noqa: E402

SHIP, KEEP, FOE = 6, 7, 8     # 배와 수비대, 맡아 두는 쪽(고를 직업·강화 건물·디스크), 적
# 공격 업그레이드 번호 -> 연구 건물. 방어 업그레이드를 다른 건물이 맡으면 둘 다 놓는다
LABS = {7: "Terran Engineering Bay", 0: "Terran Engineering Bay", 8: "Terran Armory", 1: "Terran Armory",
        9: "Terran Armory", 2: "Terran Armory", 13: "Protoss Forge", 5: "Protoss Forge",
        14: "Protoss Cybernetics Core", 6: "Protoss Cybernetics Core", 10: "Zerg Evolution Chamber",
        11: "Zerg Evolution Chamber", 3: "Zerg Evolution Chamber", 12: "Zerg Spire", 4: "Zerg Spire"}
# 2단계부터 요구하는 건물. 0단계에서 시작하면 직업을 고를 때 하나씩 받는다. 하이브는 레어를 대신한다
NEEDS = {"Terran Engineering Bay": "Terran Science Facility", "Terran Armory": "Terran Science Facility",
         "Protoss Forge": "Protoss Templar Archives", "Protoss Cybernetics Core": "Protoss Fleet Beacon",
         "Zerg Evolution Chamber": "Zerg Hive", "Zerg Spire": "Zerg Hive"}
# 연구하지 않아도 쓰는 기술. "사용 불가" 로 막으면 못 쓰게 되니 쓰는 유닛이 있으면 열어 둔다
FREE_TECH = {"Jim Raynor (Marine)": [0], "Gui Montag (Firebat)": [0], "Sarah Kerrigan (Ghost)": [1, 10],
             "Samir Duran (Ghost)": [1, 10], "Alexei Stukov (Ghost)": [1, 10],
             "Jim Raynor (Vulture)": [3], "Terran Medic": [34], "Tom Kazansky (Wraith)": [9],
             "Norad II (Battlecruiser)": [8], "Infested Kerrigan (Infested Terran)": [16, 17, 19],
             "Infested Duran": [1, 10, 16], "Hunter Killer (Hydralisk)": [11], "Devouring One (Zergling)": [11]}
DETECT = {"Zerg Spore Colony", "Protoss Photon Cannon", "Terran Missile Turret"}
POWERED = {"Protoss Photon Cannon", "Protoss Gateway", "Protoss Forge", "Protoss Cybernetics Core",
           "Protoss Shield Battery", "Protoss Robotics Facility", "Protoss Citadel of Adun",
           "Protoss Templar Archives", "Protoss Stargate", "Protoss Observatory"}

TOP = {"concept", "worries", "players", "size", "aim", "terrain", "ship", "growth", "classes", "foes", "buildings",
       "bases", "finale", "disk", "disks", "text"}
MORE = {"raid", "roam", "lives", "crowd", "bend", "options"}      # 켤 때만 적는다
INNER = {"aim": ({"heads", "level", "minutes"}, set()),
         "ship": ({"unit", "at", "radius", "start", "evolve", "upgrade", "store", "chooser", "choose_seconds", "guards"},
                  {"flying", "from", "posts", "heal"}),
         "growth": ({"point_every", "points", "evolve", "attack", "armor"}, {"start_level", "fork"}),
         "classes": ({"id", "pad", "lab", "stages"}, {"beacon", "support", "seats"}),
         "bases": ({"id", "at", "radius", "nest", "buildings", "spawn"}, {"raid", "nest_at", "spawn_at", "first"}),
         "disk": ({"unit"}, {"carry"}), "disks": ({"at", "base"}, set())}
TEXT = ("title", "description", "forces", "names", "classes", "bases", "briefing", "board", "intro", "goal_choose",
        "picked", "first", "goal", "upgrade", "point", "evolved", "enter", "nest_down", "disk", "out", "won", "lost")
# 뼈대에서 풀 수 있는 것. 까닭(사용자가 한 말)을 적는다. 여기 없는 기준은 놀 수 있는지를 재는 것이라 못 푼다
BEND = {"evolve": "진화가 한 번도 없는 판", "upgrade": "공격이나 방어 한쪽만 올리는 판",
        "terrain": "볼거리가 적은 벌판", "copy": "예시나 앞서 만든 맵과 닮은 판"}

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 정해 설계 파일을 새로 쓰세요. 무엇을 보고 정하는지는 NOTES.md 의
"맵마다 판단할 것" 에 있습니다. examples/ 는 보고 배우는 것이고, 베끼면 거절합니다.

  1. concept, worries   처한 상황 한 문장, 계속 하는 고민 두세 가지
  2. aim, players       몇 명이서(heads), 얼마나 어렵게(level), 몇 분짜리로(minutes), 자리는 몇 개
  3. terrain, size      타일셋과 칠할 차례. 둥근 땅(layers), 네모난 방(rects), 둘을 섞기
  4. ship               본거지: 무엇이고 어디에 있나, 날아와 떨어지나, 어떻게 낫나
  5. disks, bases       모을 것과 지키는 기지, 그 밖의 사냥터. 어디에 놓을지는 자유
  6. raid, roam         습격이 어디서 오나, 돌아다니는 적이 있나. 없어도 됨
  7. foes, buildings    적과 건물의 체력·방어·피해
  8. classes, growth    직업, 진화 갈래, 강화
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
        return json.load(f, object_pairs_hook=once)


def known_units() -> dict:
    return load(os.path.join(HERE, "data", "units.json"))


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


def guns(stats: dict, name: str) -> dict:
    """무기가 달린 줄. 골리앗은 포탑 쪽에 달려 있다."""
    row = stats[name]
    if row["ground_weapon"] >= 130 and row["subunit1"] != 228:
        return next(r for r in stats.values() if r["id"] == row["subunit1"])
    return row


def weapons(stats: dict, name: str) -> set[int]:
    gun = guns(stats, name)
    return {w for w in (gun["ground_weapon"], gun["air_weapon"]) if w < 130}


def crowd(design: dict, n: int, heads: int) -> int:
    """적의 수. 몇 명이 하든 같다. 설계에 crowd(1인부터의 배율)를 적었을 때만 사람 수를 따라간다."""
    return max(1, round(n * design["crowd"][heads - 1])) if "crowd" in design else n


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
    return stats[bodies(cls)[0]["unit"]]["flyer"]


def fighters(design: dict) -> list[tuple[str, dict]]:
    """능력치를 새로 정하는 유닛과 건물: (어디에 적힌 것인지, 설정)."""
    out = [(f"classes {c['id']} {a['level'] + 1}단계", a["spec"]) for c in design["classes"] for a in nodes(c)]
    out += [(f"foes {key}", s) for key, s in design["foes"].items()]
    out += [(f"buildings {name}", {"unit": name, **s}) for name, s in design["buildings"].items()]
    out += [(f"guards {g['unit']}", g) for g in design["ship"]["guards"]]
    out += [("finale 보스", design["finale"])] if design["finale"]["kind"] == "boss" else []
    return out + [(where, s) for where, s, _ in O.followers(design)]


def upgrades_of(stats: dict, cls: dict) -> tuple[int | None, int]:
    """그 직업이 쓰는 (공격, 방어) 업그레이드 번호."""
    attack = {guns(stats, s["unit"])["ground_dmg_upgrade"] for s in bodies(cls) if weapons(stats, s["unit"])}
    armor = {stats[s["unit"]]["armor_upgrade"] for s in bodies(cls)}
    if len(attack) != 1 or len(armor) != 1:
        raise ValueError(f"직업 {cls['id']}: 단계끼리 공격이나 방어 업그레이드가 다릅니다. 진화하면 올려 둔 강화가 "
                         "사라지니 한 계열로 맞추세요(테란 보병끼리, 프로토스 지상끼리)")
    return attack.pop(), armor.pop()


def labs_of(stats: dict, cls: dict) -> list[str]:
    return sorted({LABS[u] for u in upgrades_of(stats, cls)})


def techs_of(design: dict, stats: dict, cls: dict) -> list[str]:
    """강화를 계속 올리려면 가지고 있어야 하는 건물. 3단계에서 시작하면 필요 없다."""
    return [] if start_level(design) >= 3 else sorted({NEEDS[n] for n in labs_of(stats, cls)})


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
    bend = design.get("bend", {})
    if set(bend) - set(BEND) or not all(isinstance(v, str) and v.strip() for v in bend.values()):
        bad.append(f"bend: 풀 수 있는 것은 {', '.join(BEND)} 이고 까닭(사용자가 한 말)을 글로 적습니다. 다른 기준은 놀 수 있는지를 재는 것이라 못 풉니다")
    if bad:
        return bad
    if not all(c["stages"] and not isinstance(c["stages"][0], list) for c in design["classes"]):
        return ["classes[].stages 의 첫 칸은 갈래 없이 하나만 적으세요"]
    bad += P.shape(design)
    if bad:
        return bad
    text = design["text"]
    bad += [f"text.{k} 가 비었습니다" for k in (*TEXT, *P.words(design)) if not text.get(k)]
    for group in ("classes", "bases"):
        for row in design[group]:
            for k in ("name", "hint"):
                if not text.get(group, {}).get(row["id"], {}).get(k):
                    bad.append(f"text.{group}.{row['id']}.{k} 가 비었습니다")
    bad += [f"text.names.{k} 가 비었습니다" for k in ("ship", "chooser", "lab", "disk") if not text.get("names", {}).get(k)]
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
    if not 1 <= design["players"] <= 5:
        bad.append("players 는 1~5 입니다")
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
                if worth(b["spec"]) <= worth(a["spec"]):
                    bad.append(f"직업 {c['id']}: {b['spec']['unit']} 로 진화하면 오히려 약해집니다(체력 x 초당 피해). 진동형 무기(고스트·"
                               "벌처·파이어뱃)는 큰 유닛과 건물에 4분의 1만 들어가니 damage 를 더 크게 적으세요")
    return bad


# 난이도마다 (덤벙대는 사람, 보통 사람, 조심하는 사람) 이 이기는 몫의 폭. balance.py 가 잰다
LEVELS = {"쉬움": ((.5, 1), (.8, 1), (.9, 1)), "보통": ((0, .9), (.5, 1), (.75, 1)),
          "어려움": ((0, .5), (0, .8), (.5, 1)), "아주 어려움": ((0, .25), (0, .5), (.1, .75))}


def hints(design: dict, stats: dict) -> list[str]:
    """거절할 일은 아니지만 알고 정했는지 볼 것."""
    out, (wide, high), ship = [], design["size"], design["ship"]["at"]
    for key, what in (("raid", "습격이 없습니다"), ("roam", "돌아다니는 적이 없습니다"), ("lives", "목숨은 하나입니다")):
        if key not in design:
            out.append(f"{key} 를 안 적었습니다. {what}")
    if "seed" not in design["terrain"]:
        out.append("terrain.seed 를 안 적어 concept 글에서 뽑은 수로 무늬를 정합니다")
    if "crowd" in design or any(len(row) > 3 and (row[3] or 1) > 1 for b in design["bases"] for row in b["buildings"]):
        out.append("사람 수에 따라 적이 달라집니다(crowd, buildings 의 넷째 칸). 사용자가 바란 것인지 보세요")
    if start_level(design):
        out.append(f"강화가 {start_level(design)}단계에서 시작합니다. 안 적으면 0단계입니다")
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
        if where.startswith("classes") and name not in known:
            bad.append(f"{where}: {name} 은 조종할 유닛으로 못 씁니다. data/units.json 에서 고르세요")
        if where.startswith(("foes", "finale")) and name not in known:
            bad.append(f"{where}: 적은 data/units.json 에 있는 유닛이어야 합니다")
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
    shown = {g["unit"]: f"options {g['id']}" for g in O.items(design)}
    for key in ("unit", "flying", "chooser"):
        if key in ship:
            plain[ship[key]] = f"ship.{key}"
    plain[design["disk"]["unit"]] = "disk.unit"
    for c in design["classes"]:
        plain[c.get("beacon", "Terran Beacon")] = f"classes {c['id']}.beacon"
        try:
            labs = labs_of(stats, c)
        except (ValueError, KeyError):
            continue
        for lab in labs + techs_of(design, stats, c):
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
        if len({stats[s["unit"]]["flyer"] for s in bodies(c)}) > 1:
            bad.append(f"직업 {c['id']}: 지상과 공중이 섞였습니다. 공중은 디스크를 못 집으니 한쪽으로 맞추세요")
        if not 1 <= seats(c) <= 5:
            bad.append(f"직업 {c['id']}: seats 는 1~5 입니다")
        try:
            upgrades_of(stats, c)
        except ValueError as e:
            bad.append(str(e))
        for s in bodies(c):
            if s.get("damage") and s.get("bonus", 0) < 1:
                bad.append(f"직업 {c['id']}: {s['unit']} 의 bonus 가 없어 공격 강화가 헛돈입니다")
            if s.get("damage") and s["damage"] <= start_level(design) * s.get("bonus", 0):
                bad.append(f"직업 {c['id']}: {s['unit']} 는 {start_level(design)}단계에서 시작하므로 damage 가 bonus 의 {start_level(design)}배보다 커야 합니다")
            if not s.get("damage") and "support" not in c:
                bad.append(f"직업 {c['id']}: {s['unit']} 는 못 때려서 경험치를 못 얻습니다. support 를 주세요")
        if "support" in c and "posts" not in design["ship"]:
            bad.append(f"직업 {c['id']}: support 는 ship.posts(지킬 건물)가 있어야 합니다")
    wings = sorted(k for k, s in design["foes"].items() if stats[s["unit"]]["flyer"])
    shoots = [c for c in design["classes"] if any(guns(stats, s["unit"])["air_weapon"] < 130 for s in bodies(c))]
    if (wings or design["finale"]["kind"] == "boss" and stats[design["finale"]["unit"]]["flyer"]) and len(shoots) * 2 < len(design["classes"]):
        bad.append(f"나는 적({', '.join(wings) or '보스'})이 있는데 하늘을 쏘는 직업이 {len(shoots)}개뿐입니다. 절반은 되어야 합니다")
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
    g, bend = design["growth"], design.get("bend", {})
    if not 0 <= g["points"] <= 60 or g["point_every"] <= 0:
        bad.append("growth.points(받는 강화 점수)는 0~60, point_every 는 1 이상입니다")
    if start_level(design) not in (0, 3):
        bad.append("growth.start_level 은 0(요구 건물을 함께 받는다)이나 3(요구 건물 없이 끝까지 오른다)입니다")
    if max(g["attack"], g["armor"]) + start_level(design) > 60:
        bad.append("growth.attack 과 armor 는 시작 단계까지 더해 60 이하입니다")
    if "upgrade" not in bend and (min(g["attack"], g["armor"]) < 1 or g["attack"] + g["armor"] <= g["points"]):
        bad.append("growth.attack 과 armor 를 둘 다 열고 합이 points 보다 커야 어느 것을 올릴지 고민이 됩니다. 한쪽만 바라면 bend.upgrade 에 까닭을 적으세요")
    if g["attack"] + g["armor"] < g["points"] and not O.goods(design):
        bad.append(f"강화 점수를 {g['points']}점 받는데 쓸 곳은 {g['attack'] + g['armor']}점뿐입니다. points 를 줄이세요")
    many = design.get("crowd", [])
    if "crowd" in design and (len(many) < design["players"] or min(many) <= 0):
        bad.append("crowd 는 인원마다 하나씩 적는 배율입니다. 예: [1, 1.6, 2.1, 2.5, 2.8]. 사람 수에 맞추지 않으려면 칸째 빼세요")
    if not 15 <= design["ship"]["choose_seconds"] <= 90:
        bad.append("ship.choose_seconds 는 15~90초입니다. 길면 다 고른 사람이 기다립니다")
    if "posts" in design["ship"] and design["ship"]["posts"]["unit"] not in {x["unit"] for x in design["ship"]["guards"]}:
        bad.append("ship.posts.unit 은 guards 에 있는 건물이어야 합니다")
    return bad + P.clash(design, stats) + O.clash(design, stats, known)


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
    korean = {v[0]: k for k, v in known_units().items()}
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
