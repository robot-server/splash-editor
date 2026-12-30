"""선택 항목 eud_forms: 모습마다 이동 속도와 사거리를 정한다. EUD 를 쓴다.

설계의 options.eud_forms 에 적은 모습만 바뀐다. 적지 않으면 이 파일은 아무것도 하지 않는다.
어느 자리를 왜 바꾸는지는 NOTES.md 의 '선택 항목' 에 있다.
"""
from __future__ import annotations

import math
import re

import recipe
import simulate
import spec

PATH = "options.eud_forms"
# 게임 메모리의 표: (시작 주소, 한 칸의 바이트). 이름은 splash-cli eud offsets 가 부르는 것과 같다
TABLES = {"movementControl": (0x6C9858, 1), "topSpeed": (0x6C9EF8, 4), "acceleration": (0x6C9C78, 2),
          "haltDistance": (0x6C9930, 4), "turnSpeed": (0x6C9E20, 1), "maxRange": (0x657470, 4), "seekRange": (0x662DB8, 1)}
DEATHS = 0x58A364
FRAME = simulate.FPS / 32                     # 한 프레임에 1픽셀이면 1초에 몇 타일인가
# simulate.SPEED 와 다른 것. BWAPI 의 속도 표와 OpenBW 의 update_unit_speed_upgrades 에서 읽었다 (한 프레임에 가는 픽셀)
SPEED = {"Devouring One (Zergling)": 5.5, "Torrasque (Ultralisk)": 5.1, "Fenix (Zealot)": 6.0}
QUICK = {"Fenix (Zealot)", "Hunter Killer (Hydralisk)"}      # 속도 업그레이드를 타고난 유닛. 게임이 최고 속도에 1.5 를 곱한다
SLOWEST_QUICK = 853                           # 그때 이보다 느려지지 않는다 (픽셀의 1/256)
FAR = {"Fenix (Dragoon)": 64}                 # 게임이 사거리에 늘 더하는 픽셀
ACCEL = {"Terran Vulture": 100, "Jim Raynor (Vulture)": 100, "Protoss Archon": 160, "Tassadar/Zeratul (Archon)": 160}
TURN = {"Terran Goliath": 17, "Alan Schezar (Goliath)": 17, "Terran Siege Tank (Tank Mode)": 13,
        "Edmund Duke (Tank Mode)": 13, "Zerg Zergling": 27, "Devouring One (Zergling)": 27}      # 나머지는 40

SHOOTER = 96                                  # 원래 사거리가 이보다 짧으면 붙어 때리는 무기로 본다 (픽셀)
STRETCH = 2                                   # 원래보다 이만큼까지만 늘리거나 줄인다 (타일)
FEEL = (.1, .5)                               # 이보다 적게 바꾸면 플레이어가 모른다 (속도의 비율, 사거리 타일)
SPREAD = 1.3                                  # 적은 모습 가운데 제일 빠른 것이 제일 느린 것의 몇 배는 되어야 하나
FEWEST = (3, 2)                               # 모습과 갈래의 가장 적은 수


def option(design: dict) -> dict | None:
    return design.get("options", {}).get("eud_forms")


def rows(design: dict) -> dict[str, dict]:
    return {r["id"]: r for r in (option(design) or {}).get("forms", [])}


def said(design: dict, form: str) -> str:
    """그 모습이 됐다는 글 밑에 붙는 한마디."""
    row = rows(design).get(form)
    return "\n" + row["say"] if row else ""


def usual(stats: dict, unit: str) -> tuple[float, float]:
    """이 유닛의 원래 (이동 속도, 사거리). 타일로 센다."""
    row = recipe.find_unit(stats, unit)
    name = row["name"]
    gun = row if row["ground_weapon"] < 130 else {r["id"]: r for r in stats.values()}.get(row["subunit1"], row)
    return SPEED.get(name, simulate.SPEED.get(name, 4.0)) * FRAME, (gun["ground_range"] + FAR.get(name, 0)) / 32


def top_speed(name: str, speed: float) -> int:
    """flingy.dat 의 최고 속도. 게임이 곱하는 만큼 나누어 적는다."""
    return round(speed / FRAME * 256 / (1.5 if name in QUICK else 1))


def cell(table: str, index: int, value: int) -> tuple[int, int, int]:
    """(EPD, 값, 마스크). 한 주소에 여러 유닛의 값이 들어 있으므로 그 유닛 것만 고른다."""
    start, size = TABLES[table]
    addr = start + size * index
    shift, top = 8 * (addr % 4), (1 << 8 * size) - 1
    if not 0 <= value <= top:
        raise ValueError(f"{table} 에 {value} 는 들어가지 않습니다")
    return (addr - addr % 4 - DEATHS) // 4, value << shift, top << shift


def memory(design: dict, stats: dict) -> list[tuple[int, int, int]]:
    """바꿀 자리 전부: (EPD, 값, 마스크). 같은 주소는 하나로 합친다."""
    cells, known = [], recipe.forms(design)
    for form, row in rows(design).items():
        unit = recipe.find_unit(stats, known[form]["unit"])
        name, f = unit["name"], unit["flingy"]
        if "speed" in row:
            top = top_speed(name, row["speed"])
            if unit["move_control"] == 2:      # 걷는 그림이 속도를 정하는 유닛. 표의 속도를 따르게 하고 바로 멈추고 돌게 한다
                cells += [cell("movementControl", f, 0), cell("acceleration", f, top), cell("haltDistance", f, 0),
                          cell("turnSpeed", f, 2 * TURN.get(name, 40))]
            else:
                cells.append(cell("haltDistance", f, top * top // (2 * ACCEL[name])))
            cells.append(cell("topSpeed", f, top))
        if "range" in row:
            cells.append(cell("maxRange", recipe.gun_of(stats, unit), round(row["range"] * 32) - FAR.get(name, 0)))
            cells += [cell("seekRange", u, math.ceil(row["range"])) for u in {unit["id"], unit["subunit1"]} if u < 228]
    out: dict[int, tuple[int, int]] = {}
    for epd, value, mask in cells:
        old, seen = out.get(epd, (0, 0))
        out[epd] = (old & ~mask | value, seen | mask)
    return [(epd, *out[epd]) for epd in sorted(out)]


def triggers(design: dict, stats: dict) -> list[str]:
    """속도는 유닛이 생길 때 베껴 가므로 야생과 사람의 동물이 하나라도 나오기 전에 한 번 적는다."""
    lines = [f"Set Memory Masked({epd}, Set To, {value}, {mask})" for epd, value, mask in memory(design, stats)]
    return [recipe.trig(recipe.WILD, ["Always()"], lines[i:i + 60], keep=False) for i in range(0, len(lines), 60)]


# --- 검사 ---

def others(design: dict, stats: dict) -> list[tuple[str, dict]]:
    """진화 모습 말고 맵에 나오는 것: (설계의 칸이나 하는 일, 유닛 자료)."""
    out = [(path, form["unit"]) for path, form in recipe.roles(design) if not path.startswith("lines[")]
    out += [("이 맵이 쓰는 유닛", u) for u in (recipe.SPLIT, "Lurker Egg", recipe.EYE, recipe.LARVA, *recipe.NAMED, *recipe.LAB_PLAN,
                                        *(b for v in recipe.BUTTONS.values() for b in v))]
    found = []
    for path, unit in out:
        try:
            found.append((path, recipe.find_unit(stats, unit)))
        except ValueError:                     # 없는 이름은 유닛 검사가 알려 준다
            continue
    return found


def shared(stats: dict, a: dict, b: dict) -> tuple[bool, bool]:
    """두 유닛이 같은 flingy 를, 같은 무기를 쓰는가."""
    gun = recipe.gun_of(stats, a)
    return a["flingy"] == b["flingy"], gun is not None and gun in (recipe.gun_of(stats, b), recipe.gun_of(stats, b, "air"))


def check(design: dict, stats: dict) -> None:
    """eud_forms 의 값. 기준의 근거는 NOTES.md '선택 항목' 에 있다."""
    opt, bad = option(design), spec.Faults()
    if not opt:
        return
    known, homes = recipe.forms(design), {z["id"] for z in recipe.births(design)}
    no = lambda where, why: bad.add("선택 항목", f"{PATH}.{where}", why)
    if "EUD" not in opt["description"]:
        no("description", "맵 설명에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다")
    theme = design["theme"]                    # 함께 나오는 글까지 더해 한 화면에 들어가야 한다
    become = max((theme.get(k, "") for k in ("evolved_first", "evolved", "fused")), key=len)
    for where, text in (("description", theme.get("description", "") + "\n" + opt["description"]), ("how", opt["how"]),
                        *((f"forms[{i}].say", become + "\n" + r["say"]) for i, r in enumerate(opt["forms"]))):
        if len(text) > recipe.TEXT_LIMIT:
            no(where, f"함께 나오는 글과 더해 {len(text)}자입니다. {recipe.TEXT_LIMIT}자까지로 줄이세요")
    early = {r["form"] for r in design["wild"] if r.get("from", "start") == "start" and r["zone"] in homes and min(r["count"])}
    feel, units = {}, {}
    for k, row in known.items():
        try:
            units[k] = recipe.find_unit(stats, row["unit"])
        except ValueError:
            continue
        feel[k] = list(usual(stats, units[k]["name"]))
    seen = set()
    for i, row in enumerate(opt["forms"]):
        form, at = row["id"], f"forms[{i}]"
        if form not in known:
            no(f"{at}.id", f"진화 갈래에 없는 모습입니다: {form}. 있는 것: {', '.join(known)}")
            continue
        if form in seen:
            no(f"{at}.id", f"{form} 을 두 번 적었습니다. 한 줄로 합치세요")
        seen.add(form)
        if "speed" not in row and "range" not in row:
            no(at, "speed 나 range 를 적으세요. 바뀌는 것이 없습니다")
        if form not in units:
            continue
        unit = units[form]
        name, (speed, far) = unit["name"], usual(stats, unit["name"])
        if "speed" in row:
            least = SLOWEST_QUICK * FRAME / 256 if name in QUICK else 0
            if row["speed"] < least:
                no(f"{at}.speed", f"{name} 은 {least:.1f} 보다 느려지지 않습니다. 속도 업그레이드를 타고난 유닛입니다")
            if unit["move_control"] != 2 and name not in ACCEL:
                no(f"{at}.speed", f"{name} 의 가속을 몰라 멈출 자리를 못 정합니다. 이 유닛은 range 만 적으세요")
            if abs(row["speed"] / speed - 1) < FEEL[0]:
                no(f"{at}.speed", f"{name} 은 원래 {speed:.1f} 입니다. {FEEL[0]:.0%} 넘게 바꿔야 다른 줄 압니다. 그대로 둘 거면 이 칸을 빼세요")
            feel[form][0] = row["speed"]
        if "range" in row:
            if far * 32 < SHOOTER:
                no(f"{at}.range", f"{name} 은 붙어서 때리는 무기입니다. 멀리서 때리면 닿지도 않았는데 맞는 것처럼 보입니다. speed 만 적으세요")
            elif not FEEL[1] <= abs(row["range"] - far) <= STRETCH:
                no(f"{at}.range", f"{name} 은 원래 {far:g}타일입니다. {FEEL[1]}~{STRETCH}타일만큼 늘리거나 줄이세요")
            if row["range"] > unit["sight"]:
                no(f"{at}.range", f"{name} 의 시야가 {unit['sight']}타일입니다. 안 보이는 데까지 쏠 수는 없습니다")
            feel[form][1] = row["range"]
        if form in early and known[form]["stage"] and (feel[form][0] > speed * 1.001 or feel[form][1] > far):
            no(at, f"태어나는 구역에 처음부터 나오는 센 동물입니다. 야생도 함께 바뀌어 세포가 도망칠 수 없게 됩니다. 원래(속도 {speed:.1f}, "
                   f"사거리 {far:g})보다 빠르거나 멀리 쏘게 하지 마세요")
        # 속도는 flingy 마다, 사거리는 무기마다 하나뿐이다
        for path, other in others(design, stats):
            same_body, same_gun = shared(stats, unit, other)
            if "speed" in row and same_body or "range" in row and same_gun:
                no(at, f"{path} 의 {other['name']} 도 함께 바뀝니다. 같은 {'flingy' if same_body else '무기'} 를 씁니다. 둘 가운데 하나를 다른 유닛으로 하세요")
        for k, other in units.items():
            if k == form or "speed" not in row or other["flingy"] != unit["flingy"]:
                continue
            twin = rows(design).get(k, {}).get("speed")
            same = row["speed"] * (1.5 if other["name"] in QUICK else 1) / (1.5 if name in QUICK else 1)
            if twin is None or abs(twin - same) > .01:
                no(f"{at}.speed", f"{k} ({other['name']}) 도 함께 바뀝니다. 같은 flingy 를 쓰는 유닛은 표의 속도가 하나뿐입니다. "
                                  f"{k} 에도 speed {same:.2f} 를 적거나 유닛을 바꾸세요")
    listed = sorted(k for k in seen if k in units)
    if len(seen) < FEWEST[0] or len({known[k]["line"] for k in seen}) < FEWEST[1]:
        no("forms", f"모습 {FEWEST[0]}개, 갈래 {FEWEST[1]}개는 적으세요. 적으면 무엇을 먹을지 고민이 늘지 않습니다")
    elif listed:
        quick, slow = max(feel[k][0] for k in listed), min(feel[k][0] for k in listed)
        if quick < SPREAD * slow:
            no("forms", f"적은 모습의 속도가 {slow:.1f}~{quick:.1f} 로 비슷합니다. 제일 빠른 것이 제일 느린 것의 {SPREAD}배는 되게 하세요")
    for k in listed:                           # 같은 단계에서 혼자 제일 빠르고 제일 멀리 쏘면 다른 것을 먹을 까닭이 없다
        rest = [feel[j] for j in units if j != k and known[j]["stage"] == known[k]["stage"]]
        if rest and all(feel[k][0] > s and feel[k][1] > r for s, r in rest):
            no("forms", f"{k} 이 같은 단계에서 제일 빠르고 제일 멀리 쏩니다. 하나는 내려서 다른 동물도 고를 만하게 하세요")
    bad.stop()


def check_extra(design: dict, stats: dict, name: str) -> None:
    """--extra-objects 로 얹는 유닛이 함께 바뀌면 거절한다."""
    row, known = recipe.find_unit(stats, name), recipe.forms(design)
    for form, want in rows(design).items():
        unit = recipe.find_unit(stats, known[form]["unit"])
        same_body, same_gun = shared(stats, unit, row)
        if unit["id"] != row["id"] and ("speed" in want and same_body or "range" in want and same_gun):
            raise ValueError(f"--extra-objects 의 {name}: {PATH} 의 {form} 과 함께 속도나 사거리가 바뀝니다. 다른 유닛을 쓰세요")


def written(text: str) -> list[tuple[int, int, int]]:
    """맵에서 뽑은 트리거 글의 EUD 동작: (EPD, 값, 마스크)."""
    return sorted((int(e), int(v, 0), int(m, 0)) for e, v, m in
                  re.findall(r"Set Memory Masked\((\d+), Set To, (\w+), (\w+)\)", text))


def notice(design: dict, stats: dict) -> str:
    return (f"이 맵은 EUD 를 씁니다 (eud_forms): 모습 {len(rows(design))}개의 이동 속도와 사거리를 시작할 때 메모리 "
            f"{len(memory(design, stats))}자리에 적습니다. 게임 판본에 따라 안 될 수 있으니 받는 사람에게 알리세요")


def check_map(cli, design: dict, stats: dict) -> None:
    """저장한 맵의 EUD 가 적기로 한 것 그대로인지, 안 되는 자리가 없는지 본다."""
    got = written(cli.trigger_text())
    if lost := [w for w in memory(design, stats) if w not in got]:
        raise ValueError(f"{PATH}: 맵에 안 들어간 EUD 자리가 있습니다 (EPD {', '.join(str(e) for e, _, _ in lost)})")
    report = cli.run("eud", "check", cli.path)
    if wrong := [line.strip() for line in report.splitlines() if re.search(r"(안 되는|막힌|아닌|모르는) 자리\s*: [1-9]", line)]:
        raise ValueError(f"{PATH}: eud check 를 통과하지 못했습니다: {'; '.join(wrong)}")
