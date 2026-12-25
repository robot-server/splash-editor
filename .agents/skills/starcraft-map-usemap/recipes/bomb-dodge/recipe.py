#!/usr/bin/env python3
"""폭탄피하기 한 장을 만든다. 나선 길, 12스테이지, 사람 1~6명.

    python3 recipe.py out.scx
    python3 recipe.py out.scx --unit runner="Terran Marine" --beat all=x1.4
    python3 recipe.py out.scx --stages 내목록.json --extra-triggers 더.txt --extra-objects 더.json
    python3 recipe.py --check          # 맵을 만들지 않고 난이도만 잰다

규칙과 바꿀 수 있는 값은 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
import scmap  # noqa: E402

import course  # noqa: E402

SIZE = 64
DESERT = 5
HUMANS = [f"Player {n}" for n in range(1, 7)]
CLOCK, BOMBER = "Player 7", "Player 8"
IDLE = "Psi Disrupter"          # 맵에 나오지 않는 유닛. 전멸 시간을 재는 데 쓴다
LOSE_AFTER = 30                 # 전멸이 이만큼 이어지면 진다 (하이퍼 트리거로 약 2.5초)
OPEN_AFTER = 5                  # 첫 스테이지가 열리는 때 (Elapsed Time 초)
LOCATIONS = 254                 # 255자리 가운데 하나는 Anywhere 다

# 사막 타일. 모래밭은 늘 안전하다. 함께 터지는 칸끼리 바닥을 같게 깔아서
# 터지기 전에도 모양이 보인다.
VOID, SAND = 6 * 16, 8 * 16
HOT = (16 * 16, 1 * 16, 14 * 16, 10 * 16)

# 폭탄은 32x32 칸에 서야 하고 "Men" 으로 죽어야 한다. 건물·대형 유닛은 안 된다.
BOMBS = ("Zerg Scourge", "Terran Firebat", "Protoss Zealot", "Terran Marine", "Terran Medic",
         "Terran SCV", "Protoss Probe", "Zerg Drone", "Zerg Zergling", "Zerg Hydralisk",
         "Zerg Broodling", "Protoss High Templar", "Kakaru (Twilight)")


# --- 길 ---

TURNS = [(1, 0)] * 3 + [(0, 1)] * 3 + [(-1, 0)] * 3 + [(0, -1)] * 2 + [(1, 0)] * 2 + [(0, 1), (-1, 0)]
HALLS = {12: (24, 20, 12, 12), 13: (36, 20, 8, 12), 14: (36, 36, 8, 8), 15: (20, 36, 8, 8)}


def route() -> tuple[list[tuple[int, int]], list[tuple[int, int, int, int]]]:
    """입구의 왼쪽 위 타일과, 스테이지마다 (첫 칸 x, y, 나아가는 dx, dy)."""
    x, y, entries, fields = 12, 12, [(12, 12)], []
    for dx, dy in TURNS:
        fields.append((x + (4 if dx > 0 else -1 if dx < 0 else 0),
                       y + (4 if dy > 0 else -1 if dy < 0 else 0), dx, dy))
        x, y = x + 12 * dx, y + 12 * dy
        entries.append((x, y))
    return entries, fields


ENTRIES, FIELDS = route()


def goal_of(stages: dict) -> tuple[int, int, int, int]:
    """마지막 스테이지 다음 자리. 안쪽에 자리가 있으면 넓은 광장을 둔다."""
    return HALLS.get(len(stages), (*ENTRIES[len(stages)], 4, 4))


def tile_of(stage, row: int, col: int) -> tuple[int, int]:
    x, y, dx, dy = FIELDS[int(stage) - 1]
    return x + col * dx + row * abs(dy), y + col * dy + row * abs(dx)


def kinds(steps: list[dict]) -> dict[tuple[int, int], tuple[int, ...]]:
    """폭탄 칸마다 터지는 걸음들. 이것이 같은 칸은 늘 함께 터진다."""
    out: dict = {}
    for i, step in enumerate(steps):
        for cell in course.cells(step["cells"]):
            out[cell] = (*out.get(cell, ()), i)
    return dict(sorted(out.items()))


def terrain(stages: dict) -> list[list[int]]:
    grid = [[VOID] * SIZE for _ in range(SIZE)]

    def fill(x, y, w, h, tile):
        for ty in range(y, y + h):
            for tx in range(x, x + w):
                grid[ty][tx] = tile

    for x, y in ENTRIES[:len(stages)]:
        fill(x, y, 4, 4, SAND)
    fill(*goal_of(stages), SAND)
    for n, row in stages.items():
        kind = kinds(row["steps"])
        floor = dict(zip(sorted(set(kind.values())), HOT))
        for r in range(4):
            for c in range(8):
                x, y = tile_of(n, r, c)
                grid[y][x] = floor[kind[r, c]] if (r, c) in kind else SAND
    return grid


def boxes(steps: list[dict], pair: bool) -> dict[tuple, tuple]:
    """로케이션 하나가 맡는 칸들 → 터지는 걸음들. pair 면 함께 터지는 이웃 두 칸을 묶는다."""
    left, out = kinds(steps), {}
    while left:
        (r, c), when = next(iter(left.items()))
        mate = next((m for m in ((r + 1, c), (r, c + 1)) if pair and left.get(m) == when), None)
        out[((r, c), mate) if mate else ((r, c),)] = when
        for cell in ((r, c), mate):
            left.pop(cell, None)
    return out


def bomb_boxes(stages: dict, spare: int = 0) -> dict[str, dict]:
    """스테이지마다 폭탄 로케이션. 자리가 모자라면 많이 줄어드는 스테이지부터 두 칸씩 묶는다."""
    out = {n: boxes(row["steps"], False) for n, row in stages.items()}
    paired = {n: boxes(row["steps"], True) for n, row in stages.items()}
    room = LOCATIONS - len(stages) - 1 - spare
    for n in sorted(stages, key=lambda n: len(paired[n]) - len(out[n])):
        if sum(map(len, out.values())) <= room:
            break
        out[n] = paired[n]
    used = sum(map(len, out.values()))
    if used > room:
        raise ValueError(f"로케이션이 {used - room}개 모자랍니다. 폭탄 칸이나 더 얹은 로케이션을 줄이세요")
    return out


def locations(stages: dict, spare: int = 0) -> list[tuple[str, int, int, int, int]]:
    """(이름, 타일 x, y, 너비, 높이). 이름은 트리거가 가리키는 열쇠다."""
    out = [(f"entry {n}", *ENTRIES[int(n) - 1], 4, 4) for n in stages]
    out.append(("goal", *goal_of(stages)))
    for n, found in bomb_boxes(stages, spare).items():
        for box in found:
            xs, ys = zip(*(tile_of(n, r, c) for r, c in box))
            out.append((box_name(n, box), min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1))
    return out


def box_name(n: str, box: tuple) -> str:
    return f"bomb {n}-{box[0][0]}-{box[0][1]}"


# --- 트리거 ---

def quote(text: str) -> str:
    out = "".join({"\\": "\\\\", '"': '\\"', "\n": "\\r\\n"}.get(c, c if c >= " " else f"\\x{ord(c):02X}")
                  for c in text)
    return f'"{out}"'


def trigger(owners, conditions: list[str], actions: list[str]) -> str:
    if len(actions) > 64:
        raise ValueError(f"트리거 하나에 액션이 {len(actions)}개입니다 (최대 64). 폭탄 칸이나 걸음을 줄이세요")
    names = ",".join(quote(o) for o in ([owners] if isinstance(owners, str) else owners))
    return (f"Trigger({names}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in actions) + "}")


def bomb_trigger(number: str, steps: list[dict], places: dict, units: dict, over: dict) -> str:
    """한 걸음은 만들기 전부 → 그 칸 죽이기 전부 → 남은 폭탄 치우기 → 기다리기."""
    acts = [f'Comment("bombs {number}")', "Preserve Trigger()"]
    for i, step in enumerate(steps):
        unit = quote(over.get(number) or units[step["bomb"]])
        now = [(box_name(number, box), len(box)) for box, when in places.items() if i in when]
        acts += [f'Create Unit("{BOMBER}", {unit}, {count}, "{name}")' for name, count in now]
        acts += [f'Kill Unit At Location("All players", "Men", All, "{name}")' for name, _ in now]
        acts += [f'Kill Unit("{BOMBER}", "Men")', f'Wait({step["wait"]})']
    return trigger(BOMBER, [f'Switch("Switch{number}", set)'], acts)


def objectives(theme: dict, bonus: int) -> str:
    text = theme["objectives"] + ("\n" + theme["objectives_bonus"] if bonus else "")
    return quote(text.format(bonus=bonus))


def triggers(stages: dict, theme: dict, units: dict, over: dict, lives: int, bonus: int,
             spare: int = 0, extra: str = "") -> str:
    team, runner = quote(theme["force_players"]), quote(units["runner"])
    say = lambda key, **kw: ("Display Text Message(Always Display, "
                             + quote(theme[key].format(bonus=bonus, **kw)) + ")")
    alive = lambda where: f'Bring({team}, {runner}, "{where}", At least, 1)'
    none_left = f"Command({team}, {runner}, Exactly, 0)"
    out = scmap.hyper_triggers(CLOCK)
    out.append(trigger(BOMBER, ["Always()"], [
        f"Set Alliance Status({team}, Ally)", 'Comment("bombs are allies")']))
    # 첫 안내문을 읽을 틈을 두고 연다.
    out.append(trigger(BOMBER, [f"Elapsed Time(At least, {OPEN_AFTER})"], [
        'Set Switch("Switch1", set)', 'Comment("open stage 1")']))
    out.append(trigger(HUMANS, ["Always()"], [
        f"Set Alliance Status({team}, Ally)", f'Set Alliance Status("{BOMBER}", Ally)',
        f'Set Resources("Current Player", Set To, {lives}, ore)',
        'Set Resources("Current Player", Set To, 1, gas)',
        f'Create Unit("Current Player", {runner}, 1, "entry 1")', 'Center View("entry 1")',
        say("welcome", title=theme["title"]),
        f"Set Mission Objectives({objectives(theme, bonus)})",
        'Comment("start")']))

    # 도착은 목숨 처리보다 먼저 본다. 같은 순간에 겹치면 이긴 쪽으로 친다.
    out.append(trigger(HUMANS, [alive("goal")], [say("win"), "Victory()", 'Comment("win")']))

    # 넘어가는 트리거는 사람이 가진다. P8 은 늘 Wait 에 걸려 있다.
    last = len(stages)
    for n in range(2, last + 1):
        out.append(trigger(HUMANS, [f'Switch("Switch{n - 1}", set)', alive(f"entry {n}")], [
            f'Set Switch("Switch{n - 1}", clear)', f'Set Switch("Switch{n}", set)',
            f'Comment("go to {n}")']))
    for n in range(1, last + 1):
        acts = [say("stage", n=n, name=theme["stage_names"][n - 1]),
                f'Set Resources("Current Player", Set To, {n}, gas)']
        if stages[str(n)].get("beacon") and bonus:
            acts += [f'Set Resources("Current Player", Add, {bonus}, ore)', say("checkpoint")]
        out.append(trigger(HUMANS, [f'Switch("Switch{n}", set)'], acts + [f'Comment("enter {n}")']))
    for n in range(1, last + 1):
        out.append(trigger(HUMANS, [
            f'Switch("Switch{n}", set)', f'Command("Current Player", {runner}, Exactly, 0)',
            'Accumulate("Current Player", At least, 1, ore)'], [
            'Set Resources("Current Player", Subtract, 1, ore)',
            f'Create Unit("Current Player", {runner}, 1, "entry {n}")', f'Center View("entry {n}")',
            say("respawn"), "Preserve Trigger()", f'Comment("respawn {n}")']))

    out.append(trigger(HUMANS, [f'Command("Current Player", {runner}, Exactly, 0)',
                                'Accumulate("Current Player", Exactly, 0, ore)'], [say("out"), 'Comment("out")']))

    # 목숨이 남은 사람이 있으면 바로 되살아나므로 전멸이 이어질 때만 진다.
    # 목숨을 남기고 나간 사람이 있어도 판이 끝난다.
    clock = f'"Current Player", "{IDLE}"'
    out.append(trigger(HUMANS, [none_left], [
        f"Set Deaths({clock}, Add, 1)", "Preserve Trigger()", 'Comment("nobody alive")']))
    out.append(trigger(HUMANS, [f"Command({team}, {runner}, At least, 1)"], [
        f"Set Deaths({clock}, Set To, 0)", "Preserve Trigger()", 'Comment("somebody alive")']))
    out.append(trigger(HUMANS, [f"Deaths({clock}, At least, {LOSE_AFTER})"], [
        say("lose"), "Defeat()", 'Comment("lose")']))

    places = bomb_boxes(stages, spare)
    out += [bomb_trigger(n, row["steps"], places[n], units, over) for n, row in stages.items()]
    if extra.strip():
        for mark, name in (("{players}", team), ("{bombs}", quote(theme["force_bombs"])), ("{runner}", runner)):
            extra = extra.replace(mark, name[1:-1])
        out.append(extra.strip())
    return ("\n\n//" + "-" * 65 + "//\n\n").join(out) + "\n"


def briefing(theme: dict, units: dict, bonus: int) -> str:
    lines = [f'\tShow Portrait({quote(units["runner"])}, 0);',
             f"\tMission Objectives({objectives(theme, bonus)});"]
    for text in theme["briefing"]:
        pause = 1500 + 90 * len(text)
        lines += [f"\tText Message({quote(text)}, {pause});", f"\tWait({pause});"]
    return "Briefing(" + ",".join(quote(h) for h in HUMANS) + "){\n" + "\n".join(lines) + "\n}\n"


# --- 조립 ---

class Map:
    def __init__(self, path: str, install: str | None):
        self.cli = scmap.new_map(path, SIZE, SIZE, DESERT, melee=False, install=install)

    def edit(self, *args, korean: bool = False) -> None:
        extra = ["--encoding", "cp949"] if korean else []
        self.cli.run(*[str(a) for a in args], *extra, "-o", self.cli.path)

    def file(self, group: str, command: str, body: str, *place) -> None:
        with tempfile.TemporaryDirectory() as folder:
            part = Path(folder) / "part.txt"
            part.write_text(body, encoding="utf-8")
            self.edit(group, command, self.cli.path, *place, part, "--install", self.cli.install)


def objects(stages: dict, places, more_units=()) -> str:
    """유닛과 로케이션을 한 번에 붙일 글. 유닛 하나는 x y 번호 소유자(0부터) 체력 …"""
    lines = ["splash-objects 1", f"{SIZE} {SIZE}"]
    gx, gy, gw, gh = goal_of(stages)

    def unit(kind, tx, ty, owner):
        lines.append(f"unit {int(tx * 32)} {int(ty * 32)} {kind} {owner - 1} 100 100 100 0 0 0 -1 nydus")

    for p in range(1, 7):   # 시작 위치: 사람은 첫 입구, 컴퓨터는 광장
        unit(214, 13 + (p - 1) % 3, 13 + (p - 1) // 3 * 2, p)
    for p in (7, 8):
        unit(214, gx + gw * (p - 6) / 3, gy + gh / 4, p)
    for n, row in stages.items():   # Terran Beacon
        if row.get("beacon"):
            unit(195, ENTRIES[int(n) - 1][0] + 2, ENTRIES[int(n) - 1][1] + 2, 12)
    unit(194, gx + gw / 2, gy + gh / 2, 12)     # Zerg Beacon
    for p in range(1, 7):   # Map Revealer. 코스 전체가 판단 재료라 모두 밝힌다
        for ty in (18, 32, 46):
            for tx in (18, 32, 46):
                unit(101, tx, ty, p)
    for kind, tx, ty, owner in more_units:
        unit(kind, tx, ty, owner)
    lines += [f"location {x * 32} {y * 32} {(x + w) * 32} {(y + h) * 32} 0 {name}"
              for name, x, y, w, h in places]
    return "\n".join(lines) + "\n"


def close_all(m: Map) -> None:
    """업그레이드·기술·생산을 모두 막는다. 이 맵은 아무것도 쓰지 않는다.

    트리거의 Create Unit 은 생산 불가 설정에 막히지 않는다(NOTES.md).
    """
    for up in range(61):
        m.edit("upgrade", "set", m.cli.path, up, "--start-level", 0, "--max-level", 0)
    for tech in range(44):
        m.edit("tech", "set", m.cli.path, tech, "--available", "none", "--researched", "none",
               "--uses-default", "none")
    for unit in range(228):
        m.edit("unitdef", "set", m.cli.path, unit, "--buildable", "none", "--uses-default", "none")


def extra_objects(cli, given: dict, taken: set[str]) -> tuple[list, list]:
    """더 얹을 로케이션과 유닛. 자리는 모두 타일 단위다."""
    unknown = set(given) - {"locations", "units"}
    if unknown:
        raise ValueError("더 얹을 파일에 모르는 항목이 있습니다: " + ", ".join(sorted(unknown)))
    places, units = [], []
    for item in given.get("locations", []):
        x, y, w, h = (item[k] for k in "xywh")
        if item["name"] in taken or item["name"] == "Anywhere":
            raise ValueError(f"로케이션 이름 '{item['name']}' 은 이미 쓰고 있습니다")
        if not (0 <= x < x + w <= SIZE and 0 <= y < y + h <= SIZE):
            raise ValueError(f"로케이션 '{item['name']}' 이 맵 밖으로 나갑니다")
        taken.add(item["name"])
        places.append((item["name"], x, y, w, h))
    if given.get("units"):
        table = {name.strip(): int(number) for number, name in
                 re.findall(r"(?m)^\s*(\d+)\s+(.+)$", cli.run("unit", "types"))}
        for item in given["units"]:
            if item["unit"] not in table:
                raise ValueError(f"'{item['unit']}' 라는 유닛이 없습니다 (splash-cli unit types)")
            if not (0 < item["x"] < SIZE and 0 < item["y"] < SIZE and 1 <= item["owner"] <= 12):
                raise ValueError(f"'{item['unit']}' 의 자리나 소유자가 맞지 않습니다")
            units.append((table[item["unit"]], item["x"], item["y"], item["owner"]))
    return places, units


def build(out: str, stages: dict, theme: dict, units: dict, over: dict, lives: int, bonus: int,
          install: str | None = None, extra: str = "", more: dict | None = None) -> None:
    more = more or {}
    spare = len(more.get("locations", []))
    places = locations(stages, spare)
    script = triggers(stages, theme, units, over, lives, bonus, spare, extra)
    part = out + ".part.scx"
    try:
        m = Map(part, install)
        path = part
        more_places, more_units = extra_objects(m.cli, more, {p[0] for p in places})
        m.cli.paste_tiles(0, 0, terrain(stages))
        for p in range(1, 9):
            human = p <= 6
            m.edit("player", "set", path, p, "--race", "terran" if human else "zerg",
                   "--slot", "열림" if human else "컴퓨터", "--force", 1 if human else 2)
        for number, key in ((1, "force_players"), (2, "force_bombs")):
            m.edit("force", "set", path, number, "--name", theme[key], "--allied-victory", "on",
                   "--shared-vision", "on", "--random-allies", "off", "--randomize-start", "off",
                   korean=True)
        m.edit("map", "name", path, theme["title"], korean=True)
        m.edit("map", "description", path, theme["description"].replace("\n", "\r\n"), korean=True)
        m.file("object", "paste", objects(stages, places + more_places, more_units), 0, 0)
        if theme["runner_name"]:
            m.edit("unitdef", "set", path, units["runner"], "--name", theme["runner_name"], korean=True)
        close_all(m)
        m.file("trigger", "apply", script)
        m.file("briefing", "apply", briefing(theme, units, bonus))
        os.replace(part, out)
    finally:
        if os.path.exists(part):
            os.unlink(part)


# --- 옵션 ---

def load(name: str) -> dict:
    return json.loads((HERE / "data" / name).read_text(encoding="utf-8"))


def load_stages(path: str | None, units: dict) -> dict:
    """목록 순서가 스테이지 번호다. {"1": {"beacon": 참거짓, "steps": [...]}, …}"""
    rows = json.loads(Path(path).read_text(encoding="utf-8")) if path else load("stages.json")
    if not 1 <= len(rows) <= len(FIELDS):
        raise ValueError(f"스테이지는 1~{len(FIELDS)}개까지 놓을 수 있습니다 (지금 {len(rows)}개)")
    for n, row in enumerate(rows, 1):
        for step in row["steps"]:
            if len(step["cells"]) != 4 or any(not re.fullmatch(r"\.[.#]{6}\.", line) for line in step["cells"]):
                raise ValueError(f"스테이지 {n}: 그림은 8칸짜리 4줄이고, 양 끝 칸은 비워야 합니다")
            if step["bomb"] not in units or step["bomb"] == "runner":
                raise ValueError(f"스테이지 {n}: 폭탄 역할 '{step['bomb']}' 를 모릅니다")
            if step["wait"] <= 0:
                raise ValueError(f"스테이지 {n}: wait 는 0보다 커야 합니다")
        if len(set(kinds(row["steps"]).values())) > len(HOT):
            raise ValueError(f"스테이지 {n}: 따로 터지는 칸 무리는 {len(HOT)}가지까지입니다 (바닥 색이 모자랍니다)")
    return {str(n): row for n, row in enumerate(rows, 1)}


def load_theme(path: str | None, count: int = 12) -> dict:
    """빠진 글은 기본 테마에서 채운다."""
    theme = load("theme.json")
    if path:
        given = json.loads(Path(path).read_text(encoding="utf-8"))
        unknown = set(given) - set(theme)
        if unknown:
            raise ValueError("테마에 없는 항목입니다: " + ", ".join(sorted(unknown)))
        theme.update(given)
    if len(theme["stage_names"]) < count:
        raise ValueError(f"스테이지가 {count}개인데 stage_names 는 {len(theme['stage_names'])}개입니다. "
                         "새 스테이지 이름을 테마에 적으세요")
    json.dumps(theme, ensure_ascii=False).encode("cp949")   # 맵에 못 적는 글자는 여기서 걸린다
    return theme


def pick(option: str, keys) -> tuple[list[str], str]:
    key, eq, value = option.partition("=")
    if not eq or not value or (key != "all" and key not in keys):
        raise ValueError(f"'{option}' 를 읽지 못했습니다. {', '.join(keys)} 또는 all 에 '=값' 을 붙이세요")
    return (list(keys) if key == "all" else [key]), value


def set_beat(stages: dict, option: str) -> None:
    numbers, value = pick(option, stages)
    for n in numbers:
        old = [s["wait"] for s in stages[n]["steps"]]
        new = ([round(w * float(value[1:])) for w in old] if value.startswith("x")
               else [int(v) for v in value.split(",")])
        if len(new) != len(old) or min(new) <= 0:
            raise ValueError(f"스테이지 {n} 은 0보다 큰 Wait 가 {len(old)}개 필요합니다")
        for step, wait in zip(stages[n]["steps"], new):
            step["wait"] = wait


def set_units(units: dict, options: list[str]) -> None:
    for option in options:
        role, eq, unit = option.partition("=")
        if not eq or role not in units:
            raise ValueError(f"'{option}' 의 역할을 모릅니다. 쓸 수 있는 역할: {', '.join(units)}")
        units[role] = unit
    check_units(units, {})


def check_units(units: dict, over: dict) -> None:
    if units["runner"] not in course.RUNNERS:
        raise ValueError(f"'{units['runner']}' 는 조종 유닛으로 쓸 수 없습니다. 고를 수 있는 것: "
                         + ", ".join(course.RUNNERS))
    for where, unit in [*((k, v) for k, v in units.items() if k != "runner"), *over.items()]:
        if unit not in BOMBS:
            raise ValueError(f"'{unit}' 는 폭탄으로 쓸 수 없습니다. 고를 수 있는 것: " + ", ".join(BOMBS))
        if unit == units["runner"]:
            raise ValueError(f"폭탄 '{where}' 가 조종 유닛과 같은 {unit} 입니다. 화면에서 가려낼 수 없습니다")


def report(stages: dict, runner: str, lives: int, bonus: int) -> bool:
    """스테이지마다 숫자를 찍고, 모두 건널 수 있으면 참."""
    ok, found = True, {}
    print(f"조종 유닛 {runner}\n스테이지  여유(ms)  폭탄 없을 때의 배수  곧장 달려 살 확률  한 바퀴(ms)")
    for n, row in stages.items():
        m = found[n] = course.measure(row["steps"], runner)
        if m["slack"] < 0:
            ok = False
            print(f"{n:>5}     건널 수 없습니다")
            continue
        note = "  ← 어긋날 여유가 없습니다" if m["slack"] == 0 else "  ← 그냥 달려도 뚫립니다" if m["dash"] > .5 else ""
        print(f"{n:>5}     {m['slack_ms']:>5}     {m['ratio']:>8.2f}      {m['dash'] * 100:>10.0f}%     "
              f"{m['period_ms']:>8}{note}")
    if ok:
        beacons = [bool(row.get("beacon")) for row in stages.values()]
        print("끝까지 깰 확률            1명     6명")
        for name, chance in [("안 보고 달리기만", [m["dash"] for m in found.values()])] + [
                (f"박자를 {ms}ms쯤 틀림", [course.survive(row["steps"], runner, found[n]["slack"], ms)
                                   for n, row in stages.items()]) for ms in (100, 200, 300)]:
            one, six = (course.clear(chance, beacons, lives, bonus, people) for people in (1, 6))
            print(f"  {name:<18} {one * 100:>5.0f}%  {six * 100:>5.0f}%")
    return ok


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?")
    p.add_argument("--theme", metavar="파일", help="맵 이름·안내문을 바꿀 JSON (data/theme.json 참고)")
    p.add_argument("--unit", action="append", default=[], metavar="역할=유닛",
                   help="역할: runner(조종), spark(짧은 폭탄), wall(넓은 폭탄), last(되막는 폭탄)")
    p.add_argument("--bomb", action="append", default=[], metavar="N=유닛", help="그 스테이지의 폭탄을 한 종류로")
    p.add_argument("--beat", action="append", default=[], metavar="N=x배|N=ms,ms,…", help="폭탄 박자")
    p.add_argument("--lives", type=int, default=5, help="처음 목숨 (기본 5)")
    p.add_argument("--bonus", type=int, default=2, help="모서리 구역에서 모두 받는 목숨 (기본 2)")
    p.add_argument("--stages", metavar="파일", help="스테이지 목록 JSON (data/stages.json 을 베껴 고친다)")
    p.add_argument("--extra-triggers", action="append", default=[], metavar="파일",
                   help="레시피 트리거 뒤에 붙일 트리거 글. {players} {bombs} {runner} 를 쓸 수 있다")
    p.add_argument("--extra-objects", metavar="파일", help="더 놓을 로케이션과 유닛 JSON (자리는 타일 단위)")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 난이도만 잰다")
    p.add_argument("--install", help="StarCraft 설치 폴더 (없으면 SC_INSTALL)")
    a = p.parse_args()
    if not a.out and not a.check:
        p.error("만들 맵 이름을 주거나 --check 를 쓰세요")
    try:
        units, over = load("units.json"), {}
        stages = load_stages(a.stages, units)
        theme = load_theme(a.theme, len(stages))
        extra = "\n\n".join(Path(f).read_text(encoding="utf-8") for f in a.extra_triggers)
        more = json.loads(Path(a.extra_objects).read_text(encoding="utf-8")) if a.extra_objects else {}
        set_units(units, a.unit)
        for option in a.bomb:
            numbers, unit = pick(option, stages)
            over.update(dict.fromkeys(numbers, unit))
        check_units(units, over)
        for option in a.beat:
            set_beat(stages, option)
        if not 0 <= a.lives <= 99 or not 0 <= a.bonus <= 99:
            raise ValueError("목숨은 0~99 입니다")
        if not report(stages, units["runner"], a.lives, a.bonus):
            raise ValueError("건널 수 없는 스테이지가 있어 만들지 않습니다. "
                             "박자를 늦추거나(--beat all=x1.4) 더 빠른 유닛을 고르세요")
        if a.out and not a.check:
            build(a.out, stages, theme, units, over, a.lives, a.bonus, a.install, extra, more)
            print(f"만들었습니다: {a.out}")
    except KeyError as e:
        print(f"오류: 읽은 파일의 글이나 항목에서 '{e.args[0]}' 를 찾지 못했습니다", file=sys.stderr)
        return 1
    except (ValueError, OSError, scmap.CliError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
