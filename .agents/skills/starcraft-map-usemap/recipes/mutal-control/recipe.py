#!/usr/bin/env python3
"""뽑힌 번호의 적을 공중 편대로 치고 빠지며 잡는 맵의 골격. 맵은 설계가 있어야 나온다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my-map/design.json out.scx
    python3 recipe.py --design my-map/design.json --check-balance

설계는 폴더 하나다: design.json(수치·적·보스), text.json(보이는 글), ground.py(지형과 자리).
무엇을 어떤 차례로 정하는지는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import balance  # noqa: E402
import check  # noqa: E402
import kit  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import spawn_spots  # noqa: E402
import words  # noqa: E402
from scmap import CliError  # noqa: E402

ASK = """설계가 없습니다. 이 레시피는 뼈대라 설계 없이는 맵을 만들지 않습니다.

먼저 NOTES.md 를 읽고, 폴더 하나에 아래를 정해 적으세요. 안 정한 칸은 하나하나 알려 줍니다.
  design.json  컨셉과 고민, 난이도, 몇 단계인지, 적이 정해지는 법(추첨, 차례대로), 끝맺음(먼저 깬 사람, 다 함께, 팀),
               편대와 다시 받는 법, 번호마다의 적과 오는 법, 깨는 법(다 잡기, 정한 적만, 버티기), 보스가 있는지, 보상과 업그레이드
  ground.py    싸움터 하나의 모양(붓이나 네모 타일), 편대가 나오는 곳, 건물 자리, 적의 자리 1~8곳
  text.json    보이는 글 전부 (이 설계에 필요한 칸은 --design 설계 --slots)
그다음:  python3 recipe.py --design 폴더/design.json out.scx
examples/ 와 닮은 설계는 거절합니다. 구도와 적을 새로 정하세요."""
RACES = {1: "zerg", 2: "terran", 4: "protoss"}
STATS = ("hp", "shields", "armor", "minerals", "gas", "build_time")
TURRETS = ("Terran Missile Turret", "Zerg Spore Colony")    # 가만히 서서 쏘는 적으로 쓸 수 있는 건물
# 편대의 무기 업그레이드 번호 → (연구하는 건물, 높은 단계에 필요한 건물들). 방어 업그레이드는 유닛 표에서 읽는다.
LABS = {12: ("Zerg Greater Spire", ()), 9: ("Terran Armory", ("Terran Science Facility",)),
        14: ("Protoss Cybernetics Core", ("Protoss Fleet Beacon", "Protoss Pylon"))}
# 둥지와 연구소에서 눌리지만 이 맵에서 할 일이 없는 것들. 연구할 건물이 없는 나머지는 버튼이 안 뜬다.
HIDDEN_UNITS = ("Zerg Drone", "Zerg Zergling", "Zerg Hydralisk", "Zerg Mutalisk", "Zerg Ultralisk", "Zerg Scourge",
                "Zerg Queen", "Zerg Defiler", "Terran Covert Ops", "Terran Physics Lab")
HIDDEN_UPGRADES = (1, 2, 4, 6, 8, 9, 12, 14, 19, 24, 25, 26, 33, 41, 42, 43, 47)
HIDDEN_TECHS = (2, 7, 11, 25)
# 편대 유닛이 원래 쓰는 기술과, 연구할 곳이 없어 처음부터 끝내 두는 능력 업그레이드.
# 영웅은 기술이 "사용 불가" 면 연구 없이 쓰던 것도 못 쓴다.
CLOAK = 9
SKILLS = {"Terran Wraith": ((CLOAK,), ()), "Tom Kazansky (Wraith)": ((CLOAK,), ()),
          "Terran Battlecruiser": ((8,), (23,)), "Norad II (Battlecruiser)": ((8,), ()),
          "Hyperion (Battlecruiser)": ((8,), ()), "Gerard DuGalle (BattleCruiser)": ((8,), ()),
          "Protoss Scout": ((), (41, 42)), "Protoss Arbiter": ((21, 22), (44,)), "Danimoth (Arbiter)": ((21, 22), ()),
          "Protoss Corsair": ((25,), (47,)), "Raszagal (Corsair)": ((25,), ())}
SEERS = (*TURRETS, "Yggdrasill (Overlord)")     # 숨은 편대를 보는 적


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Refused(ValueError):
    """설계를 거절한다. 문제마다 고칠 방향이 붙는다."""

    def __init__(self, title: str, found):
        super().__init__(title + "\n" + "\n".join(f"  - {what}\n      → {how}" for what, how in found))


def refuse(title: str, found) -> None:
    if found:
        raise Refused(title, found)


def refuse_all(*groups) -> None:
    """(제목, 문제) 묶음을 한꺼번에 알린다. 한 가지를 고친 뒤에야 다음 문제가 보이는 일이 없게 한다."""
    groups = [g for g in groups if g[1]]
    if groups:
        rest = "".join("\n" + str(Refused(*g)) for g in groups[1:])
        first = Refused(*groups[0])
        first.args = (str(first) + rest,)
        raise first


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


# --- 유닛 ---

def _why_not(role: str, row: dict, game: dict, stats: dict, by_name: dict) -> str | None:
    """이 역할에 이 유닛을 쓰면 놀이가 깨지는 까닭. 괜찮으면 None."""
    name = row["name"]
    air, ground = (balance._gun(stats, row, k) for k in ("air", "ground"))
    ours = [r for r, _n in game["squad"]]
    if name in (rules.GIVE_UP, rules.MARK_FX, rules.BLAST_FX):
        return "포기 버튼이나 폭격 표시로 이미 씁니다"
    if name in scmap.CRASHING_UNITS or name.endswith("Turret") and name not in TURRETS or row["invincible"]:
        return "포탑 부품·소모품 같은 더미 유닛입니다"
    if name in ("Protoss Interceptor", "Protoss Scarab"):
        return "혼자서는 움직이지 못하는 딸린 유닛입니다"
    if row["permanent_cloak"] or "Dark Templar" in name:
        return "늘 숨어 있어 서로 못 때립니다"
    if role in ours:
        if not row["flyer"]:
            return "날지 못합니다. 물 위로 물러날 수 없습니다"
        if name == "Zerg Scourge" and role == ours[0]:
            return "한 번 부딪치면 사라집니다. squad 의 둘째부터 섞을 수 있습니다"
        if "Carrier" in name or name == "Gantrithor (Carrier)":
            return "인터셉터를 돈 주고 채워야 싸울 수 있습니다"
        if not air and not ground:
            return "공격하지 못합니다"
        if role == ours[0] and game["upgrades"] and _weapon_upgrade(row, stats) not in LABS:
            return "무기 업그레이드를 연구할 건물을 모릅니다. upgrades 를 null 로 하면 쓸 수 있습니다"
        return None
    guns = [balance._gun(stats, stats[str(by_name[game["roles"][r]["unit"]])], "air" if row["flyer"] else "ground") for r in ours if game["roles"][r]["unit"] in by_name]
    if guns and not any(guns):
        return "편대의 어느 유닛도 이 적을 때리지 못합니다"
    if name in TURRETS:
        return None
    if row["staredit_group"] & 0x10 or not row["speed"] or name.endswith("(Siege Mode)"):
        return f"움직이지 못합니다. 서 있는 적은 {', '.join(TURRETS)} 만 됩니다"
    boss = next((b for b in game["bosses"] if b["role"] == role), None)
    if not air and not (boss and {k["kind"] for k in boss["gimmicks"]} & {"touch", "summon", "strike"}):
        return "공중을 못 때립니다. 편대에게 위협이 되지 않습니다"
    if row["flyer"] and "Arbiter" in name:
        return "둘레의 적을 숨기는데 이 맵에는 탐지 수단이 없습니다"
    return None


def _weapon_upgrade(row: dict, stats: dict) -> int:
    if row["ground_weapon"] == 130 and row["air_weapon"] == 130:
        row = stats.get(str(row["subunit1"])) or row
    return row["ground_dmg_upgrade"] if row["ground_weapon"] != 130 else row["air_dmg_upgrade"]


def resolve(game: dict, stats: dict) -> tuple[dict[str, int], list]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 까닭과 함께 막는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids, bad = {}, []
    used = {r for r, _n in game["squad"]} | {r for f in rules.fights(game) for r, _n, _at in f["first"] + [g for _a, gs in f["waves"] for g in gs]}
    used |= {k["foe"][0] for b in game["bosses"] for k in b["gimmicks"] if "foe" in k}      # 안 나오는 역할은 무엇이든 괜찮다
    for role, spec in game["roles"].items():
        name = spec.get("unit")
        if name not in by_name:
            bad.append((f"{role}: 모르는 유닛 {name}", "splash-cli unit types 의 영어 이름으로 적으세요"))
            continue
        why = role in used and _why_not(role, stats[str(by_name[name])], game, stats, by_name)
        if why:
            bad.append((f"{role}: {name} 은 쓸 수 없습니다", why))
        elif by_name[name] in ids.values():
            other = next(r for r, i in ids.items() if i == by_name[name])
            bad.append((f"{role} 과 {other} 이 같은 유닛({name})입니다", "이름과 능력치가 유닛 종류마다 하나라 나눌 수 없습니다"))
        ids[role] = by_name[name]
        spec["fixed"] = name in TURRETS
    return ids, bad


def abilities(game: dict, ids: dict, stats: dict) -> dict:
    """편대가 쓰는 연구소·업그레이드·기술. 여기 없는 버튼은 모두 감춘다."""
    techs, done, notes, shop = set(), set(), [], game["upgrades"]
    for role, _n in game["squad"]:
        name = stats[str(ids[role])]["name"]
        have, ready = SKILLS.get(name, ((), ()))
        if CLOAK in have and not game["rules"].get("cloak"):
            notes.append(("클로킹은 막았습니다", "적에게 탐지 수단이 없으면 숨는 순간 아무도 못 때립니다. 탐지하는 적을 모든 번호에 넣고 rules.cloak 을 true 로 하면 열립니다"))
            continue                         # 숨는 데 쓰는 에너지 업그레이드도 함께 뺀다
        techs, done = techs | set(have), done | set(ready)
    row = stats[str(ids[game["squad"][0][0]])]
    weapon = _weapon_upgrade(row, stats)
    return {"research": {up: top for up, top in ((weapon, shop["attack"]), (row["armor_upgrade"], shop["armor"])) if top} if shop else {},
            "labs": (LABS[weapon][0], *LABS[weapon][1]) if shop else (), "techs": tuple(techs), "done": tuple(done), "notes": notes}


def guns(stats: dict, uid: int) -> set:
    """유닛과 포탑이 쓰는 무기 번호."""
    return {stats[str(i)][k] for i in (uid, stats[str(uid)]["subunit1"]) if i != 228 for k in ("ground_weapon", "air_weapon")} - {130}


def more_faults(game: dict, ids: dict, stats: dict) -> list:
    """유닛 표나 설치본을 봐야 아는 잘못: 무기를 함께 쓰는 유닛, 없는 소리, 숨은 편대를 못 보는 번호."""
    out, shot = [], {}
    for role, uid in ids.items():
        for gun in guns(stats, uid):
            other = shot.setdefault(gun, role)
            if other != role and game["roles"][role].get("stats", {}).get("damage") != game["roles"][other].get("stats", {}).get("damage"):
                out.append((f"roles.{role} 과 roles.{other} 는 같은 무기를 써서 damage 를 따로 줄 수 없습니다", "둘에 같은 값을 적거나 다른 유닛을 쓰세요"))
    for key, path in game["sounds"].items():
        if subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), path], capture_output=True, stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace").strip()[:2] != "있음":
            out.append((f"sounds.{key}: 게임에 {path} 가 없습니다", "splash-cli has-asset 으로 있는 소리를 찾아 적으세요"))
    if game["rules"].get("cloak"):
        blind = [f"{f['kind']}.{f['id']}" for f in rules.fights(game) if not any(game["roles"][r]["unit"] in SEERS for r, _n, _at in f["first"])]
        if blind:
            out.append((f"rules.cloak 인데 탐지하는 적이 없는 싸움: {', '.join(blind)}", f"처음부터 {', '.join(SEERS)} 가운데 하나가 나오게 하세요"))
    return out


# --- 설계 읽기 ---

def read_design(path: str, stats: dict, changes: dict | None = None, extra_text: dict | None = None, others=()):
    """(설계, 땅, 글 자료, 유닛 번호, 알릴 것). 꼴이 틀리면 까닭을 모아 거절한다."""
    game = load(path)
    for key, value in (changes or {}).items():
        if key == "units":
            for role, unit in value.items():
                if role not in game.get("roles", {}):
                    raise ValueError(f"--unit 의 역할이 없습니다: {role}. 역할: {', '.join(game.get('roles', {}))}")
                game["roles"][role]["unit"] = unit
        elif value is not None:
            game[key] = value
    here = os.path.dirname(os.path.abspath(path))
    ground = kit.Ground(os.path.join(here, game.get("ground", "ground.py")), max(1, min(int(game.get("players", 1)), 6)))
    text = load(os.path.join(here, game.get("text", "text.json")))
    text["extra"] = {**text.get("extra", {}), **(extra_text or {})}
    wrong, notes = check.design(game, ground.spots)
    ids, units = ({}, []) if wrong else resolve(game, stats)
    units = units or ([] if wrong else more_faults(game, ids, stats))
    lines, quiet = ([], []) if wrong else words.problems(text, game)
    paths = sorted(glob.glob(os.path.join(HERE, "examples", "*", "design.json")))
    twins = check.fresh(game, ground, text, path, [*paths, *others]) if not wrong and "similar" not in game.get("bend", {}) else []
    refuse_all(("설계가 골격에 맞지 않습니다. (design.json)", wrong), ("유닛을 쓸 수 없습니다. (design.json 의 roles)", units),
               ("글이 모자랍니다. (text.json, 칸 설명은 --slots)", lines),
               ("앞서 만든 맵과 닮았습니다.", twins))
    return game, ground, text, ids, notes + quiet


def make_plan(game: dict, ground, grid, ids: dict, stats: dict) -> dict:
    """balance 가 쓰는 꼴. 자리와 걷기 칸은 싸움터 하나의 것이다."""
    units = {r: balance.fighter(stats, ids[r], s.get("stats")) for r, s in game["roles"].items()}
    lost = sorted(u["name"] for u in units.values() if u["speed"] is None)
    if lost:
        raise ValueError(f"걸음 속도를 몰라 셈하지 못합니다: {', '.join(lost)} (balance.py 의 WALK 에 픽셀/프레임 값을 적으세요)")
    px = lambda p: (p[0] * 32 + 16, p[1] * 32 + 16)
    return dict({k: v for k, v in game.items() if k not in ("concept", "worries")}, units=units, grid=grid, fights=rules.fights(game),
                start=px(ground.start), spots={k: px(p) for k, p in ground.spots.items()})


# --- 조립 ---

def locations(game: dict, ground) -> dict[str, tuple[int, int, int, int]]:
    """이름 → 픽셀 상자."""
    out = {}
    for p in range(1, game["players"] + 1):
        out[f"arena {p}"] = tuple(v * 32 for v in ground.territory(p))
        out[f"start {p}"] = tuple(v * 32 for v in ground.spot_box(p, "start"))
        for s in ground.spots:
            out[f"{s} {p}"] = tuple(v * 32 for v in ground.spot_box(p, s))
        x, y = out[f"start {p}"][:2]
        out[f"wing {p}"] = (x, y, x + 64, y + 64)
        size = lambda b, kind: next((k["size"] for k in b["gimmicks"] if k["kind"] == kind), 2) * 32
        for n, b in enumerate(game["bosses"], 1):
            out[f"boss {n} {p}"] = (x, y, x + size(b, "touch"), y + size(b, "touch"))
        wide = max([size(b, "strike") for b in game["bosses"]] or [64])
        out[f"mark {p}"] = (x, y, x + wide, y + wide)
    if len(out) > 230:
        raise ValueError(f"로케이션이 {len(out)}개입니다. 자리나 보스를 줄이세요 (맵 하나에 255개까지)")
    return out


def check_extra_objects(extra: dict, taken, ground) -> None:
    if set(extra) - {"locations", "units"}:
        raise ValueError("얹는 자리 파일에는 locations 와 units 만 적습니다")
    for loc in extra.get("locations", []):
        if loc["name"] in taken:
            raise ValueError(f"이미 있는 로케이션 이름입니다: {loc['name']}")
        if not (0 <= loc["x"] and 0 <= loc["y"] and loc["w"] > 0 and loc["h"] > 0
                and loc["x"] + loc["w"] <= ground.w and loc["y"] + loc["h"] <= ground.h):
            raise ValueError(f"로케이션 {loc['name']} 이 싸움터 밖입니다")
    for u in extra.get("units", []):
        if u["owner"] == 8:
            raise ValueError(f"{u['unit']}: Player 8 유닛을 놓으면 단계가 끝나지 않습니다. 7, 12 나 \"me\" 를 쓰세요")


def build(out: str, design: str, stats: dict, extra_triggers="", extra_objects=None, changes=None,
          extra_text=None, seeds=3, quick=False, keep=False, others=()) -> dict:
    """맵을 만든다. 설계가 기준에 못 미치면 Refused 를 던지고 아무것도 남기지 않는다.

    quick 은 테스트용이다. 승산만 건너뛴다. keep 이면 거절된 지형을 볼 수 있게 `이름-REJECTED.scx` 로 남긴다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    game, ground, text_data, ids, notes = read_design(design, stats, changes, extra_text, others)
    text = words.Text(text_data, game)
    where, more = locations(game, ground), extra_objects or {}
    check_extra_objects(more, where, ground)
    logic = rules.build(game, text, ground, extra_triggers, [loc["name"] for loc in more.get("locations", [])])
    n, roles, skill = game["players"], game["roles"], abilities(game, ids, stats)

    # 임시 폴더에서 만들고 다 된 것만 옮긴다. CLI 가 파일 이름으로 임시 자리를 잡아, 초안
    # 이름이 같으면 나란히 돌린 다른 실행과 부딪친다.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli = scmap.new_map(draft, *ground.size, ground.tileset, terrain=ground.base, melee=False)
        grid = kit.paint(cli, scmap, ground)
        plan = make_plan(game, ground, grid, ids, stats)
        sizes = {v["name"]: (v["place_w"], v["place_h"]) for v in stats.values()}
        row = [(name, *sizes[name]) for name in (rules.NEST, *skill["labs"])]
        land, seen = check.land(grid, ground, plan)
        land += flat_home(cli, ground, sum(w for _n, w, _h in row), max(h for _n, _w, h in row))
        land += firm_spots(cli, ground, plan)
        flow, odds = check.flow(logic, plan), []
        notes += seen + skill["notes"]
        if not quick and not land:           # 땅이 틀리면 적이 못 걸어 승산은 재나 마나다
            odds, said = check.odds(plan, balance.study(plan, seeds))
            if odds:                         # 판 수가 적어 튄 것일 수 있으니 거절하기 전에 세 배로 다시 센다
                odds, said = check.odds(plan, balance.study(plan, seeds * 3))
            notes += said
        try:
            refuse_all(("지형이 기준에 못 미칩니다. (ground.py)", land), ("진행이 끝나지 않습니다. (얹은 트리거)", flow),
                       ("고른 난이도와 맞지 않습니다. 자세한 표는 --check-balance 로 봅니다. (design.json)", odds))
        except Refused:
            if keep:
                cli.set_map_name("REJECTED", "REJECTED")
                os.replace(draft, out[:-4] + "-REJECTED.scx")
            raise

        cli.set_map_name(text("title"), text("description").replace("\n", "\r\n"))
        race = RACES.get(stats[str(ids[game["squad"][0][0]])]["staredit_group"] & 7, "zerg")
        scmap.setup_usemap_players(cli, n, [7, 8], race, "terran")
        cli.edit("player", "set", draft, "8", "--force", "3")
        for i, key in enumerate(("force_players", "force_props", "force_foes"), 1):
            cli.edit("force", "set", draft, str(i), "--name", text(key))
        for name, box in where.items():
            cli.edit("location", "add", draft, *map(str, box), "--name", name)
        set_units(cli, draft, game, ids, stats, text, skill)

        people = [str(p) for p in range(1, n + 1)]
        for p in (*range(1, n + 1), 7, 8):  # 처음 화면이 잡히는 표시일 뿐이라 건물과 겹쳐도 된다
            ox, oy = ground.origin(p if p <= n else 1)
            cli.place("Start Location", ox + ground.home[0] + 5 + max(0, p - 6), oy + ground.home[1] + 1, owner=p, check=False)
        fixed = len(cli.units())            # 여기부터 놓는 건물은 모두 무적이다
        for p in range(1, n + 1):
            ox, oy = ground.origin(p)
            left, top = (ox + ground.home[0]) * 32, (oy + ground.home[1]) * 32
            for name, wide, tall in row:        # 짓는 칸에 맞춰 왼쪽부터 붙여 놓는다
                x, y = left + wide * 16, top + tall * 16
                cli.place(name, x // 32, y // 32, owner=p, sub_x=x % 32, sub_y=y % 32, check=False)
                left += wide * 32
        for i in range(fixed, len(cli.units())):
            cli.edit("unit", "set", draft, str(i), "--invincible", "on")
        for p in people:                    # 얹는 것은 싸움터마다 하나씩 놓는다
            ox, oy = ground.origin(int(p))
            for loc in more.get("locations", []):
                box = (ox + loc["x"], oy + loc["y"], ox + loc["x"] + loc["w"], oy + loc["y"] + loc["h"])
                cli.edit("location", "add", draft, *(str(v * 32) for v in box), "--name", f"{loc['name']} {p}")
            for u in more.get("units", []):
                at = len(cli.units())
                cli.place(u["unit"], ox + u["x"], oy + u["y"], owner=int(p) if u["owner"] == "me" else u["owner"])
                if u.get("invincible"):
                    cli.edit("unit", "set", draft, str(at), "--invincible", "on")
        for p in range(1, n + 1):           # 저마다 자기 싸움터만 밝힌다. 맵의 나머지는 검게 가려진 채다
            scmap.reveal_rect(cli, n, *ground.origin(p), ground.w, ground.h, spacing=14, owners=[p])

        cli.apply_triggers(logic)
        cli.apply_briefing(words.briefing(text, roles[game["squad"][0][0]]["unit"]))
        notes += [(line, "벽에 걸려 유닛이 안 나올 뻔한 자리를 옮겼습니다") for line in spawn_spots.nudge(draft)]
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        refuse("저장된 맵의 값이 설계와 다릅니다.", saved_values(cli, game, ids, stats, skill))
        os.replace(draft, out)
    return {"notes": notes, "plan": plan}


def saved_values(cli, game, ids, stats, skill) -> list[tuple[str, str]]:
    """맵을 다시 읽어 능력치와 업그레이드가 설계와 같은지 견준다. 모의는 설계 값으로 셌으니 다르면 승산이 거짓이 된다."""
    out = []

    def number(got, label):
        return int(re.search(rf"^\s*{label}\s*: *(\d+)", got, re.M).group(1))
    for role, spec in game["roles"].items():
        got = cli.run("unitdef", "get", cli.path, str(ids[role]))
        own = spec.get("stats", {})
        if re.search(r"기본값\s*: 예", got):
            if own:
                out.append((f"roles.{role}.stats 가 맵에 들어가지 않았습니다", "같은 유닛을 다른 곳에서 되돌리는지 보세요"))
            continue
        for key, label in (("hp", "체력"), ("shields", "방패"), ("armor", "방어력")):
            want, have = own.get(key, stats[str(ids[role])][key]), number(got, label)
            if want != have:
                out.append((f"roles.{role} 의 {key}: 설계 {want}, 맵 {have}", "유닛 능력치는 종류마다 하나입니다. 같은 유닛에 값을 두 번 적었는지 보세요"))
        if "damage" in own:
            body = chunk(cli, "UNIx")[0]
            have = {struct.unpack_from("<H", body, DAMAGE_AT + g * 2)[0] for g in guns(stats, ids[role])}
            if have != {own["damage"]}:
                out.append((f"roles.{role} 의 damage: 설계 {own['damage']}, 맵 {sorted(have)}", "같은 무기를 쓰는 유닛에 다른 값을 적었는지 보세요"))
    for up, top in skill["research"].items():
        got, shop = cli.run("upgrade", "get", cli.path, str(up)), game["upgrades"]
        have = tuple(int(re.search(p, got).group(1)) for p in (r"최대 (\d+)", r"미네랄\s*: (\d+)", r"미네랄\s*: \d+ \(\+(\d+)"))
        if have != (top, shop["cost"], shop["step"]):
            out.append((f"upgrades: 설계 {(top, shop['cost'], shop['step'])}, 맵 {have}", "업그레이드를 다른 곳에서 고치는지 보세요"))
    return out


def flat_home(cli, ground, wide: int, tall: int) -> list[tuple[str, str]]:
    """건물 줄이 놓일 땅이 평평한가. 아니면 놓을 수 있는 자리를 알려 준다."""
    ox, oy = ground.origin(1)

    def fits(x, y):
        cells = [cli._prop_at(ox + a, oy + b) for b in range(y, y + tall) for a in range(x, x + wide)]
        return all(c and c[1] and c[2] and c[0] == cells[0][0] for c in cells)
    hx, hy = ground.home
    if not fits(hx, hy):
        near = sorted((math.dist((x, y), (hx, hy)), x, y) for y in range(ground.h - tall) for x in range(ground.w - wide) if fits(x, y))
        spots = ", ".join(f"({x}, {y})" for _d, x, y in near[:3])
        return [(f"HOME {ground.home} 에 건물 줄({wide}x{tall}타일)을 놓을 수 없습니다. 지을 수 없는 땅이 섞였습니다",
                 f"HOME 을 {spots} 쪽으로 옮기세요" if spots else "HOME 둘레의 땅을 넓히세요. 못 짓는 바닥은 NOTES.md 의 타일셋 표에 있습니다")]
    return []


def firm_spots(cli, ground, plan) -> list[tuple[str, str]]:
    """포탑 건물이 나오는 자리는 걷기만 되어서는 모자라고 지을 수 있어야 한다. 아니면 게임이 안 만들 수 있다."""
    ox, oy = ground.origin(1)
    out = []
    for f in plan["fights"]:
        for role, _n, at in rules.spread(f["first"] + [g for _a, gs in f["waves"] for g in gs], ground.spots):
            x, y = ground.spots[at]
            cells = [cli._prop_at(ox + a, oy + b) for a in range(x - 1, x + 2) for b in range(y - 1, y + 2)]
            if plan["roles"][role].get("fixed") and not all(c and c[2] for c in cells):
                out.append((f"SPOTS 의 자리 {at} 둘레에 지을 수 없는 바닥이 있어 {role} 이 안 나올 수 있습니다", "그 자리 둘레 3x3 을 지을 수 있는 바닥으로 칠하세요. NOTES.md 의 타일셋 표를 보세요"))
    return sorted(set(out))


DAMAGE_AT = 3648                             # UNIx 안에서 무기 피해가 시작하는 자리


def chunk(cli, name: str) -> tuple[bytes, bytes, int]:
    """(덩어리, CHK 전체, 덩어리가 시작하는 자리)."""
    raw = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, raw)
        with open(raw, "rb") as f:
            data = f.read()
    finally:
        if os.path.exists(raw):
            os.unlink(raw)
    at = 0
    while data[at:at + 4] != name.encode():
        at += 8 + struct.unpack_from("<i", data, at + 4)[0]
    size = struct.unpack_from("<i", data, at + 4)[0]
    return data[at + 8:at + 8 + size], data, at + 8


def set_damage(cli, game, ids, stats) -> None:
    """무기 피해는 CLI 에 고치는 명령이 없어 UNIx 표에 직접 적는다. 나머지 바이트는 그대로 둔다."""
    want = {g: s["stats"]["damage"] for r, s in game["roles"].items() if "damage" in s.get("stats", {}) for g in guns(stats, ids[r])}
    if not want:
        return
    body, data, at = chunk(cli, "UNIx")
    body = bytearray(body)
    for gun, damage in want.items():
        struct.pack_into("<H", body, DAMAGE_AT + gun * 2, damage)
    for uid in ids.values():                 # 포탑의 기본값도 꺼야 포탑 무기의 피해가 먹는다
        turret = stats[str(uid)]["subunit1"]
        if turret != 228 and guns(stats, uid) & set(want):
            body[turret] = 0
    raw, packed = cli.path + ".raw.chk", cli.path + ".packed.scx"
    with open(raw, "wb") as f:
        f.write(data[:at] + bytes(body) + data[at + len(body):])
    cli.run("roundtrip", raw, packed)
    os.replace(packed, cli.path)
    os.unlink(raw)


def set_units(cli, draft, game, ids, stats, text, skill) -> None:
    """능력치와 이름, 그리고 열어 둘 버튼. 포기 버튼과 편대 업그레이드 둘만 남기고 모두 감춘다."""
    # 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
    for role, spec in game["roles"].items():
        args = []
        if spec.get("stats") or text.data.get("unit_names", {}).get(role):     # 기본값을 꺼야 이름도 게임에 나온다
            row = dict(stats[str(ids[role])], **spec.get("stats", {}))
            for key in STATS:
                args += ["--" + key.replace("_", "-"), str(row[key])]
        if text.data.get("unit_names", {}).get(role):
            args += ["--name", text.data["unit_names"][role]]
        if args:
            cli.edit("unitdef", "set", draft, str(ids[role]), *args)
    if game["rules"]["give_up"]:
        row = next(v for v in stats.values() if v["name"] == rules.GIVE_UP)
        cli.edit("unitdef", "set", draft, rules.GIVE_UP, "--name", text("give_up_name"), "--hp", str(row["hp"]), "--shields", "0",
                 "--armor", "0", "--minerals", "0", "--gas", "0", "--build-time", "15")
    else:
        cli.edit("unitdef", "set", draft, rules.GIVE_UP, "--buildable", "none", "--uses-default", "none")
    cli.edit("unitdef", "sync-weapons", draft, cli.install)
    set_damage(cli, game, ids, stats)
    for name in HIDDEN_UNITS + ("Zerg Guardian", "Zerg Devourer"):
        cli.edit("unitdef", "set", draft, name, "--buildable", "none", "--uses-default", "none")
    for t in sorted({*HIDDEN_TECHS, CLOAK, *skill["techs"]}):
        on = "all" if t in skill["techs"] else "none"
        cli.edit("tech", "set", draft, str(t), "--available", on, "--researched", on, "--uses-default", "none")
    for up in sorted({*HIDDEN_UPGRADES, *skill["done"], *skill["research"]}):
        if up in skill["research"]:
            cli.edit("upgrade", "set", draft, str(up), "--default-costs", "off", "--minerals", str(game["upgrades"]["cost"]), "--mineral-factor", str(game["upgrades"]["step"]),
                     "--gas", "0", "--gas-factor", "0", "--time", "15", "--time-factor", "0",
                     "--start-level", "0", "--max-level", str(skill["research"][up]))
        else:
            level = "1" if up in skill["done"] else "0"
            cli.edit("upgrade", "set", draft, str(up), "--start-level", level, "--max-level", level)


def slots(game: dict | None) -> str:
    """적어야 할 글 칸. 설계를 주면 그 설계가 쓰는 것만."""
    rows = ["글 칸 | 언제 | 무엇을 | 글자 수 | 그 칸에서만 쓰는 자리표"]
    for k in words.needed(game) if game else words.SLOTS:
        when, what, most, more = words.SLOTS[k]
        rows.append(f"{k} | {when} | {what} | {most} | {' '.join('{' + m + '}' for m in more)}")
    rows += ["briefing | 시작 전 브리핑 | 2~5줄 목록 | 160 |", "levels.<id>, bosses.<id> | 무엇이 나올지 알릴 때 | title 과 tip | 110 |",
             "unit_names.<역할> | 유닛 이름 | 바꾸고 싶을 때만 | |", "",
             "어디서나 쓰는 자리표: 역할 이름({wing} 등), {goal} {players} {squad} {lives} {lives_cap} {boss_from} {stars_max} {top} {price}",
             "조사는 {wing:을/를} {wing:이/가} {wing:으로/로} 처럼 적으면 받침에 맞춰 고릅니다.", "",
             "색: \\u0002 기본, \\u0003 노랑(제목·할 일), \\u0004 흰색(이름·숫자), \\u0006 빨강(위험·실패), \\u0007 초록(획득·승리)"]
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (design.json)")
    ap.add_argument("--slots", action="store_true", help="적어야 할 글 칸을 보여 준다. --design 을 함께 주면 그 설계가 쓰는 것만")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="역할의 유닛을 바꾼다")
    ap.add_argument("--difficulty", help=", ".join(check.DIFFICULTY))
    for key, about in (("players", "사람 자리 수"), ("goal", "깨야 하는 단계 수"), ("lives", "처음 목숨 수")):
        ap.add_argument("--" + key, type=int, help=about)
    ap.add_argument("--against", action="append", default=[], metavar="design.json", help="앞서 만든 설계와도 닮았는지 본다")
    ap.add_argument("--extra-triggers", help="레시피 트리거에 얹을 트리거 글")
    ap.add_argument("--extra-objects", help="싸움터마다 더 놓을 로케이션·유닛 (JSON)")
    ap.add_argument("--extra-text", help="얹는 트리거가 {{text:이름}} 으로 부를 글 (JSON)")
    ap.add_argument("--check-balance", action="store_true", help="조종 실력과 버릇별 승산표를 보여 준다")
    ap.add_argument("--keep-rejected", action="store_true", help="거절돼도 지형을 눈으로 보게 이름-REJECTED.scx 로 남긴다. 쓰면 안 되는 맵이다")
    ap.add_argument("--quick", action="store_true", help="승산은 재지 않는다. 지형과 글을 다듬을 때만 쓴다")
    ap.add_argument("--seeds", type=int, default=3, help="같은 싸움을 몇 번 모의할지")
    args = ap.parse_args(argv)
    if not args.design and not args.slots:
        print(ASK, file=sys.stderr)
        return 2
    if args.slots:
        print(slots(load(args.design) if args.design else None))
        return 0
    if not args.out and not args.check_balance:
        ap.error("만들 맵이나 --check-balance 가 필요합니다")
    try:
        units = dict(pair.split("=", 1) for pair in args.unit if "=" in pair)
        if len(units) != len(args.unit):
            raise ValueError("--unit 은 역할=유닛 꼴로 적습니다")
        changes = {"units": units, **{k: getattr(args, k) for k in ("players", "goal", "lives", "difficulty")}}
        stats = unit_stats()
        if args.check_balance:
            game, ground, _text, ids, _notes = read_design(args.design, stats, changes, others=args.against)
            with tempfile.TemporaryDirectory() as tmp:
                cli = scmap.new_map(os.path.join(tmp, "ground.scx"), *ground.size, ground.tileset, terrain=ground.base, melee=False)
                plan = make_plan(game, ground, kit.paint(cli, scmap, ground), ids, stats)
            got = balance.study(plan, args.seeds, [*balance.SKILLS, *balance.HABITS])
            print(balance.report(plan, got))
            for what, how in sum(check.odds(plan, got), []):
                print(f"  - {what}\n      → {how}")
        if args.out:
            extra = ""
            if args.extra_triggers:
                with open(args.extra_triggers, encoding="utf-8") as f:
                    extra = f.read()
            made = build(args.out, args.design, stats, extra, load(args.extra_objects) if args.extra_objects else None, changes,
                         load(args.extra_text) if args.extra_text else None, args.seeds, args.quick, args.keep_rejected, args.against)
            print(f"만들었습니다: {args.out}")
            print("\n".join(f"알림: {what}. {how}" for what, how in made["notes"]))
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"거절: {e}" if isinstance(e, Refused) else f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
