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
import json
import math
import os
import re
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
import words  # noqa: E402
from scmap import CliError  # noqa: E402

ASK = """설계가 없습니다. 이 레시피는 골격이라 설계 없이는 맵을 만들지 않습니다.

먼저 NOTES.md 의 "새 맵을 설계하는 순서" 를 읽고 폴더 하나에 아래를 적으세요.
  design.json  컨셉 한 문장과 고민 두세 가지, 사람 수, 목표 단계, 목숨, 번호마다의 적, 보스와 기믹
  ground.py    싸움터 하나의 모양, 편대가 나오는 곳, 건물 자리, 적이 돌아다닐 자리 3~8곳
  text.json    보이는 글 전부 (칸 설명은 --slots)
그다음:  python3 recipe.py --design 폴더/design.json out.scx
examples/ 의 설계는 예시입니다. 그대로 베끼지 말고 구도와 적을 새로 정하세요."""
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
    if name in (rules.GIVE_UP, rules.MARK_FX, rules.BLAST_FX):
        return "포기 버튼이나 폭격 표시로 이미 씁니다"
    if name in scmap.CRASHING_UNITS or name.endswith("Turret") and name not in TURRETS or row["invincible"]:
        return "포탑 부품·소모품 같은 더미 유닛입니다"
    if name in ("Protoss Interceptor", "Protoss Scarab"):
        return "혼자서는 움직이지 못하는 딸린 유닛입니다"
    if row["permanent_cloak"] or "Dark Templar" in name:
        return "늘 숨어 있어 서로 못 때립니다"
    if role == "wing":
        if not row["flyer"]:
            return "날지 못합니다. 물 위로 물러날 수 없습니다"
        if name == "Zerg Scourge":
            return "한 번 부딪치면 사라집니다"
        if "Carrier" in name or name == "Gantrithor (Carrier)":
            return "인터셉터를 돈 주고 채워야 싸울 수 있습니다"
        used = {r for x in game["levels"] for r, _n, _at in x["foes"]} | {b["role"] for b in game["bosses"]}
        used |= {r for b in game["bosses"] for r, _n, _at in b["guards"]} | {b["gimmick"]["foe"][0] for b in game["bosses"] if "foe" in b["gimmick"]}
        flies = {r: stats[str(by_name[game["roles"][r]["unit"]])]["flyer"] for r in used if game["roles"][r]["unit"] in by_name}
        if any(flies.values()) and not air:
            return "공중을 못 때려 날아오는 적을 잡지 못합니다"
        if not all(flies.values()) and not ground:
            return "땅을 못 때려 지상의 적을 잡지 못합니다"
        lab = LABS.get(_weapon_upgrade(row, stats))
        if not lab:
            return "무기 업그레이드를 연구할 건물을 모릅니다 (recipe.py 의 LABS)"
        return None
    if name in TURRETS:
        return None
    if row["staredit_group"] & 0x10 or not row["speed"] or name.endswith("(Siege Mode)"):
        return f"움직이지 못합니다. 서 있는 적은 {', '.join(TURRETS)} 만 됩니다"
    boss = next((b for b in game["bosses"] if b["role"] == role), None)
    if not air and not (boss and boss["gimmick"]["kind"] in ("touch", "summon", "strike")):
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
    for role, spec in game["roles"].items():
        name = spec.get("unit")
        if name not in by_name:
            bad.append((f"{role}: 모르는 유닛 {name}", "splash-cli unit types 의 영어 이름으로 적으세요"))
            continue
        why = _why_not(role, stats[str(by_name[name])], game, stats, by_name)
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
    row = stats[str(ids["wing"])]
    techs, done = SKILLS.get(row["name"], ((), ()))
    notes = []
    if CLOAK in techs:
        techs, done = (), ()                 # 숨는 데 쓰는 에너지 업그레이드도 함께 뺀다
        notes.append("클로킹은 일부러 막았습니다. 적에게 탐지 수단이 없어 숨으면 아무도 못 때립니다")
    weapon = _weapon_upgrade(row, stats)
    return {"research": (weapon, row["armor_upgrade"]), "labs": (LABS[weapon][0], *LABS[weapon][1]),
            "techs": techs, "done": done, "notes": notes}


# --- 설계 읽기 ---

def read_design(path: str, stats: dict, changes: dict | None = None, extra_text: dict | None = None):
    """(설계, 땅, 글 자료, 유닛 번호). 꼴이 틀리면 까닭을 모아 거절한다."""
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
    wrong = check.design(game, ground.spots)
    whole = all(game.get(k) for k in ("roles", "levels", "bosses"))     # 목록이 있어야 글을 맞춰 볼 수 있다
    ids, units = ({}, []) if wrong else resolve(game, stats)
    refuse_all(("설계가 골격에 맞지 않습니다. (design.json)", wrong), ("유닛을 쓸 수 없습니다. (design.json 의 roles)", units),
               ("글이 모자랍니다. (text.json, 칸 설명은 --slots)", words.problems(text, game) if whole else []))
    return game, ground, text, ids


def make_plan(game: dict, ground, grid, ids: dict, stats: dict) -> dict:
    """balance 가 쓰는 꼴. 자리와 걷기 칸은 싸움터 하나의 것이다."""
    units = {r: balance.fighter(stats, ids[r], s.get("stats")) for r, s in game["roles"].items()}
    lost = sorted(u["name"] for u in units.values() if u["speed"] is None)
    if lost:
        raise ValueError(f"걸음 속도를 몰라 셈하지 못합니다: {', '.join(lost)} (balance.py 의 WALK 에 픽셀/프레임 값을 적으세요)")
    px = lambda p: (p[0] * 32 + 16, p[1] * 32 + 16)
    return dict({k: v for k, v in game.items() if k not in ("concept", "worries")}, units=units, grid=grid,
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
        for n, b in enumerate(game["bosses"], 1):
            size = b["gimmick"].get("size", 2) * 32
            out[f"boss {n} {p}"] = (x, y, x + size, y + size)
        size = max([b["gimmick"]["size"] for b in game["bosses"] if b["gimmick"]["kind"] == "strike"] or [2]) * 32
        out[f"mark {p}"] = (x, y, x + size, y + size)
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
          extra_text=None, seeds=5, quick=False, keep=False) -> dict:
    """맵을 만든다. 설계가 기준에 못 미치면 Refused 를 던지고 아무것도 남기지 않는다.

    quick 은 테스트용이다. 승산만 건너뛴다. keep 이면 거절된 지형을 볼 수 있게 `이름-REJECTED.scx` 로 남긴다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    game, ground, text_data, ids = read_design(design, stats, changes, extra_text)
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
        reach = max(u["air"]["range"] for r, u in plan["units"].items() if r != "wing" and u["air"]) / 32
        land = check.land(grid, ground, reach) + flat_home(cli, ground, sum(w for _n, w, _h in row), max(h for _n, _w, h in row))
        flow = check.flow(logic, plan)      # 땅이 틀리면 적이 못 걸어 승산은 재나 마나다
        odds = [] if quick or land else check.verdict(plan, seeds)
        try:
            refuse_all(("지형이 기준에 못 미칩니다. (ground.py)", land), ("진행이 끝나지 않습니다. (얹은 트리거)", flow),
                       ("승산이 기준에서 벗어났습니다. 자세한 표는 --check-balance 로 봅니다. (design.json)", odds))
        except Refused:
            if keep:
                cli.set_map_name("REJECTED", "REJECTED")
                os.replace(draft, out[:-4] + "-REJECTED.scx")
            raise

        cli.set_map_name(text("title"), text("description").replace("\n", "\r\n"))
        race = RACES.get(stats[str(ids["wing"])]["staredit_group"] & 7, "zerg")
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
        for p in range(1, n + 1):           # 저마다 자기 싸움터를 밝힌다. 남의 것은 시야 공유로 보인다
            scmap.reveal_rect(cli, n, *ground.origin(p), ground.w, ground.h, spacing=14, owners=[p])

        cli.apply_triggers(logic)
        cli.apply_briefing(words.briefing(text, roles["wing"]["unit"]))
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        refuse("저장된 맵의 값이 설계와 다릅니다.", saved_values(cli, game, ids, stats, skill))
        os.replace(draft, out)
    return {"notes": skill["notes"], "plan": plan}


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
    for up in skill["research"]:
        got = cli.run("upgrade", "get", cli.path, str(up))
        top = int(re.search(r"최대 (\d+)", got).group(1))
        if (top, number(got, "미네랄")) != (game["upgrade_max"], 1):
            out.append((f"upgrade_max: 설계 {game['upgrade_max']}, 맵 {top}", "업그레이드를 다른 곳에서 고치는지 보세요"))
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


def set_units(cli, draft, game, ids, stats, text, skill) -> None:
    """능력치와 이름, 그리고 열어 둘 버튼. 포기 버튼과 편대 업그레이드 둘만 남기고 모두 감춘다."""
    # 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
    for role, spec in game["roles"].items():
        args = []
        if spec.get("stats"):
            row = dict(stats[str(ids[role])], **spec["stats"])
            for key in STATS:
                args += ["--" + key.replace("_", "-"), str(row[key])]
        if text.data.get("unit_names", {}).get(role):
            args += ["--name", text.data["unit_names"][role]]
        if args:
            cli.edit("unitdef", "set", draft, str(ids[role]), *args)
    row = next(v for v in stats.values() if v["name"] == rules.GIVE_UP)
    cli.edit("unitdef", "set", draft, rules.GIVE_UP, "--name", text("give_up_name"), "--hp", str(row["hp"]), "--shields", "0",
             "--armor", "0", "--minerals", "0", "--gas", "0", "--build-time", "15")
    cli.edit("unitdef", "sync-weapons", draft, cli.install)
    for name in HIDDEN_UNITS + ("Zerg Guardian", "Zerg Devourer"):
        cli.edit("unitdef", "set", draft, name, "--buildable", "none", "--uses-default", "none")
    for t in sorted({*HIDDEN_TECHS, CLOAK, *skill["techs"]}):
        on = "all" if t in skill["techs"] else "none"
        cli.edit("tech", "set", draft, str(t), "--available", on, "--researched", on, "--uses-default", "none")
    for up in sorted({*HIDDEN_UPGRADES, *skill["done"], *skill["research"]}):
        if up in skill["research"]:
            cli.edit("upgrade", "set", draft, str(up), "--default-costs", "off", "--minerals", "1", "--mineral-factor", "0",
                     "--gas", "0", "--gas-factor", "0", "--time", "15", "--time-factor", "0",
                     "--start-level", "0", "--max-level", str(game["upgrade_max"]))
        else:
            level = "1" if up in skill["done"] else "0"
            cli.edit("upgrade", "set", draft, str(up), "--start-level", level, "--max-level", level)


def slots() -> str:
    rows = ["글 칸 | 언제 | 무엇을 | 글자 수 | 그 칸에서만 쓰는 자리표"]
    rows += [f"{k} | {when} | {what} | {most} | {' '.join('{' + m + '}' for m in more)}" for k, (when, what, most, more) in words.SLOTS.items()]
    rows += ["briefing | 시작 전 브리핑 | 2~5줄 목록 | 160 |", "levels.<id>, bosses.<id> | 번호·보스가 나왔을 때 | title 과 tip | 110 |",
             "unit_names.<역할> | 유닛 이름 | 바꾸고 싶을 때만 | |", "",
             "어디서나 쓰는 자리표: 역할 이름({wing} 등), {goal} {players} {squad} {lives} {lives_cap} {boss_from} {stars_max} {top}",
             "조사는 {wing:을/를} {wing:이/가} {wing:으로/로} 처럼 적으면 받침에 맞춰 고릅니다.", "",
             "게임 안 글의 색: \\u0002 기본, \\u0003 노랑(제목·할 일), \\u0004 흰색(이름·숫자), \\u0006 빨강(위험·실패), \\u0007 초록(획득·승리)",
             "색이 꼭 있어야 하는 칸: " + ", ".join(f"{k}({', '.join(v.values())})" for k, v in words.WANT.items())]
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (design.json)")
    ap.add_argument("--slots", action="store_true", help="적어야 할 글 칸을 보여 준다")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="역할의 유닛을 바꾼다")
    for key, about in (("players", "사람 자리 수"), ("goal", "이기는 단계"), ("lives", "처음 목숨 수"), ("squad", "단계마다 받는 편대 수")):
        ap.add_argument("--" + key, type=int, help=about)
    ap.add_argument("--extra-triggers", help="레시피 트리거에 얹을 트리거 글")
    ap.add_argument("--extra-objects", help="싸움터마다 더 놓을 로케이션·유닛 (JSON)")
    ap.add_argument("--extra-text", help="얹는 트리거가 {{text:이름}} 으로 부를 글 (JSON)")
    ap.add_argument("--check-balance", action="store_true", help="조종 실력별 승산표를 보여 준다")
    ap.add_argument("--keep-rejected", action="store_true", help="거절돼도 지형을 눈으로 보게 이름-REJECTED.scx 로 남긴다. 쓰면 안 되는 맵이다")
    ap.add_argument("--seeds", type=int, default=5, help="승산을 셀 때 한 칸에 되풀이할 판 수")
    args = ap.parse_args(argv)
    if args.slots:
        print(slots())
        return 0
    if not args.design:
        print(ASK, file=sys.stderr)
        return 2
    if not args.out and not args.check_balance:
        ap.error("만들 맵이나 --check-balance 가 필요합니다")
    try:
        units = dict(pair.split("=", 1) for pair in args.unit if "=" in pair)
        if len(units) != len(args.unit):
            raise ValueError("--unit 은 역할=유닛 꼴로 적습니다")
        changes = {"units": units, **{k: getattr(args, k) for k in ("players", "goal", "lives", "squad")}}
        stats = unit_stats()
        if args.check_balance:
            game, ground, _text, ids = read_design(args.design, stats, changes)
            with tempfile.TemporaryDirectory() as tmp:
                cli = scmap.new_map(os.path.join(tmp, "ground.scx"), *ground.size, ground.tileset, terrain=ground.base, melee=False)
                plan = make_plan(game, ground, kit.paint(cli, scmap, ground), ids, stats)
            print(balance.report(plan, args.seeds))
            for what, how in check.verdict(plan, args.seeds):
                print(f"  - {what}\n      → {how}")
        if args.out:
            extra = ""
            if args.extra_triggers:
                with open(args.extra_triggers, encoding="utf-8") as f:
                    extra = f.read()
            made = build(args.out, args.design, stats, extra, load(args.extra_objects) if args.extra_objects else None,
                         changes, load(args.extra_text) if args.extra_text else None, args.seeds,
                         keep=args.keep_rejected)
            print(f"만들었습니다: {args.out}")
            print("\n".join(made["notes"]))
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"거절: {e}" if isinstance(e, Refused) else f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
