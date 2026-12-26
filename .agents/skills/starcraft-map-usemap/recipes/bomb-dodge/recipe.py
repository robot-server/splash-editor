#!/usr/bin/env python3
"""폭탄피하기의 골격. 설계 파일을 받아 맵을 만든다.

    python3 recipe.py --design 내설계.json out.scx
    python3 recipe.py --design 내설계.json --check          # 맵을 만들지 않고 잰다
    python3 recipe.py --design 내설계.json out.scx --unit runner="Terran Marine" --beat fit
    python3 recipe.py --design 내설계.json out.scx --extra-triggers 더.txt --extra-objects 더.json

구도, 폭탄, 지형, 글, 수치는 모두 설계에서 온다. 설계하는 순서와 기준은 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import struct
import sys
import tempfile
from pathlib import Path

import course
from design import ASKED, GUIDE, LIMITS, MISSES, TILESETS, Design, Refused, scmap

CLOCK, BOMBER = "Player 7", "Player 8"
# 맵에 나오지 않는 유닛의 죽음 수를 셈에 쓴다.
IDLE, FRESH, TOLD = "Psi Disrupter", "Ion Cannon", "Khaydarin Crystal Formation"
LOSE_AFTER = 30                 # 전멸이 이만큼 이어지면 진다 (하이퍼 트리거로 약 2.5초)
COUNT_AT, OPEN_AFTER = (2, 4), 5    # 사람 수를 세는 때와 첫 스테이지가 열리는 때 (Elapsed Time 초)
HEADS = 100                     # Switch101~106: 시작할 때 몇 명이었나
SIGHT = 9                       # Map Revealer 하나가 밝힌다고 치는 거리(타일)


def humans(d: Design) -> list[str]:
    return [f"Player {n}" for n in range(1, d.players + 1)]


# --- 로케이션 ---

def locations(d: Design, spare: int = 0) -> list[tuple[str, int, int, int, int]]:
    """(이름, 타일 x, y, 너비, 높이). 이름은 트리거가 가리키는 열쇠다."""
    last = len(d.steps) + 1
    out = [("goal" if n == last else f"entry {n}", *d.pad(n)) for n in range(1, last + 1)]
    for n, found in d.bombs(spare).items():
        for i, (_, box) in enumerate(found):
            xs, ys = zip(*box)
            out.append((f"bomb {n}-{i}", min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1))
    return out


# --- 트리거 ---

def quote(text: str) -> str:
    out = "".join({"\\": "\\\\", '"': '\\"', "\n": "\\r\\n"}.get(c, c if c >= " " else f"\\x{ord(c):02X}")
                  for c in text)
    return f'"{out}"'


def trigger(owners, conditions: list[str], actions: list[str]) -> str:
    names = ",".join(quote(o) for o in ([owners] if isinstance(owners, str) else owners))
    return (f"Trigger({names}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in actions) + "}")


def bomb_trigger(d: Design, n: int, boxes: list) -> str:
    """한 걸음은 만들기 전부 → 그 칸 죽이기 전부 → 남은 폭탄 치우기 → 기다리기."""
    acts = [f'Comment("bombs {n}")', "Preserve Trigger()"]
    for role, groups, wait in d.steps[n]:
        now = [(f"bomb {n}-{i}", len(box)) for i, (group, box) in enumerate(boxes) if group in groups]
        acts += [f'Create Unit("{BOMBER}", {quote(d.units[role])}, {count}, "{name}")' for name, count in now]
        acts += [f'Kill Unit At Location("All players", "Men", All, "{name}")' for name, _ in now]
        acts += [f'Kill Unit("{BOMBER}", "Men")', f"Wait({wait})"]
    return trigger(BOMBER, [f'Switch("Switch{n}", set)'], acts)


def triggers(d: Design, spare: int = 0, extra: str = "") -> str:
    text, people = d.text, humans(d)
    team, runner = quote(text["force_players"]), quote(d.units["runner"])
    me = '"Current Player"'
    say = lambda key, **kw: f"Display Text Message(Always Display, {quote(text[key].format(**kw))})"
    alive = lambda where: f'Bring({team}, {runner}, "{where}", At least, 1)'
    dead = f"Command({me}, {runner}, Exactly, 0)"
    mark = lambda unit, value: f'Set Deaths({me}, "{unit}", Set To, {value})'
    marked = lambda unit, value: f'Deaths({me}, "{unit}", Exactly, {value})'
    fresh, again = f'Deaths({me}, "{FRESH}", At least, 1)', "Preserve Trigger()"
    out = scmap.hyper_triggers(CLOCK)

    def add(owners, conditions, actions, name):
        out.append(trigger(owners, conditions, [*actions, f'Comment("{name}")']))

    add(BOMBER, ["Always()"], [f"Set Alliance Status({team}, Ally)"], "bombs are allies")
    # 첫 안내문을 읽을 틈을 두고 연다.
    add(BOMBER, [f"Elapsed Time(At least, {OPEN_AFTER})"], ['Set Switch("Switch1", set)'], "open stage 1")
    add(people, ["Always()"], [
        f"Set Alliance Status({team}, Ally)", f'Set Alliance Status("{BOMBER}", Ally)',
        f"Set Resources({me}, Set To, 0, ore)", f"Set Resources({me}, Set To, 1, gas)",
        f'Create Unit({me}, {runner}, 1, "entry 1")', 'Center View("entry 1")',
        say("welcome", title=text["title"]), f'Set Mission Objectives({quote(text["objectives"])})'], "start")
    # 사람 수에 맞춘 여분 목숨. 첫 스테이지가 열리기 전이라 아직 아무도 안 죽었다.
    for count, lives in enumerate(d.lives, 1):
        if lives:
            add(people, [f"Elapsed Time(At least, {COUNT_AT[0]})", f"Elapsed Time(At most, {COUNT_AT[1]})",
                         f"Command({team}, {runner}, Exactly, {count})"], [
                f"Set Resources({me}, Set To, {lives}, ore)", f'Set Switch("Switch{HEADS + count}", set)',
                say("lives", lives=lives)], f"{count} players")

    # 도착은 부활이나 패배보다 먼저 본다. 같은 순간에 겹치면 이긴 쪽으로 친다.
    add(people, [alive("goal")], [say("win"), "Victory()"], "win")

    # 넘어가는 트리거는 사람이 가진다. P8 은 늘 Wait 에 걸려 있다.
    for n in d.steps:
        if n > 1:
            add(people, [f'Switch("Switch{n - 1}", set)', alive(f"entry {n}")], [
                f'Set Switch("Switch{n - 1}", clear)', f'Set Switch("Switch{n}", set)'], f"go to {n}")
    for n in d.steps:
        acts = [say("stage", n=n, name=d.names[n]), f"Set Resources({me}, Set To, {n}, gas)"]
        if d.beacon(n):     # 살아 있는 유닛은 불러오고, 모자란 만큼은 아래 revive 가 만든다
            acts += [say("checkpoint", bodies=d.beacon(n)), f'Move Unit({me}, {runner}, All, "Anywhere", "entry {n}")',
                     f'Center View("entry {n}")', mark(FRESH, 1)]
        add(people, [f'Switch("Switch{n}", set)'], acts, f"enter {n}")
    for n in d.steps:
        for have in range(d.beacon(n)):     # 모자란 만큼 채운다. FRESH 를 바로 바꿔 두 번 만들지 않는다
            add(people, [marked(FRESH, 1), f'Switch("Switch{n}", set)',
                         f"Command({me}, {runner}, Exactly, {have})"], [
                f'Create Unit({me}, {runner}, {d.beacon(n) - have}, "entry {n}")', mark(FRESH, 2), again],
                f"revive {n} from {have}")
    for count, lives in enumerate(d.lives, 1):
        if lives:
            add(people, [fresh, f'Switch("Switch{HEADS + count}", set)'], [
                f"Set Resources({me}, Set To, {lives}, ore)", again], f"refill {count}")
    add(people, [fresh], [mark(FRESH, 0), again], "revived")
    for n in d.steps:
        add(people, [f'Switch("Switch{n}", set)', dead, f"Accumulate({me}, At least, 1, ore)"], [
            f"Set Resources({me}, Subtract, 1, ore)", f'Create Unit({me}, {runner}, 1, "entry {n}")',
            f'Center View("entry {n}")', say("respawn"), again], f"respawn {n}")
    add(people, [dead, f"Accumulate({me}, Exactly, 0, ore)", marked(TOLD, 0)], [
        say("out"), mark(TOLD, 1), again], "out")
    add(people, [f"Command({me}, {runner}, At least, 1)"], [mark(TOLD, 0), again], "back")

    # 여분 목숨이 있으면 바로 되살아나므로 전멸이 이어질 때만 진다.
    add(people, [f"Command({team}, {runner}, Exactly, 0)"], [
        f'Set Deaths({me}, "{IDLE}", Add, 1)', again], "nobody alive")
    add(people, [f"Command({team}, {runner}, At least, 1)"], [mark(IDLE, 0), again], "somebody alive")
    add(people, [f'Deaths({me}, "{IDLE}", At least, {LOSE_AFTER})'], [say("lose"), "Defeat()"], "lose")

    out += [bomb_trigger(d, n, boxes) for n, boxes in d.bombs(spare).items()]
    if extra.strip():
        for hole, name in (("{players}", team), ("{bombs}", quote(text["force_bombs"])), ("{runner}", runner)):
            extra = extra.replace(hole, name[1:-1])
        out.append(extra.strip())
    return ("\n\n//" + "-" * 65 + "//\n\n").join(out) + "\n"


def briefing(d: Design) -> str:
    lines = [f'\tShow Portrait({quote(d.units["runner"])}, 0);',
             f'\tMission Objectives({quote(d.text["objectives"])});']
    for text in d.text["briefing"]:
        pause = 1500 + 90 * len(text)
        lines += [f"\tText Message({quote(text)}, {pause});", f"\tWait({pause});"]
    return "Briefing(" + ",".join(quote(h) for h in humans(d)) + "){\n" + "\n".join(lines) + "\n}\n"


# --- 조립 ---

class Map:
    def __init__(self, path: str, d: Design, install: str | None):
        self.cli = scmap.new_map(path, d.width, d.height, TILESETS.index(d.raw["tileset"]),
                                 terrain=d.raw["void"], melee=False, install=install)

    def edit(self, *args, korean: bool = False) -> None:
        extra = ["--encoding", "cp949"] if korean else []
        self.cli.run(*[str(a) for a in args], *extra, "-o", self.cli.path)

    def file(self, group: str, command: str, body: str, *place) -> None:
        with tempfile.TemporaryDirectory() as folder:
            part = Path(folder) / "part.txt"
            part.write_text(body, encoding="utf-8")
            self.edit(group, command, self.cli.path, *place, part, "--install", self.cli.install)


def paint(m: Map, d: Design) -> None:
    """장식 지형을 ISOM 으로 칠해 기슭을 살리고, 그 위에 길을 얹고, 장식 땅에만 두대드를 흩는다."""
    tileset, rng = TILESETS.index(d.raw["tileset"]), random.Random(json.dumps(d.rows))
    brush, grounds = m.cli.terrain_types(), scmap.terrain_types_table(tileset)
    for c, ground in d.raw["scenery"].items():
        m.cli.isom_batch([(x, y, brush[ground], 1) for (x, y), v in d.at.items() if v == c and x % 2 == 0])
    grid, props = m.cli.tiles(), scmap.tileset_tiles(m.cli, tileset)
    whole = {}                  # (바닥, 짝홀) → 어디나 걸을 수 있는 변종들
    for c, ground in d.raw["floor"].items():
        for side in (0, 1):
            group = int(grounds[ground]["groups"][side])
            whole[c, side] = [t for t in range(group * 16, group * 16 + 16) if props.get(t, (0,) * 5)[4] == 0xFFFF]
    pick = {}
    for x, y in d.path_tiles:
        c = d.at[x, y]
        c = "bomb" if c.isdigit() else "pad"
        if (c, x // 2, y) not in pick:      # 두 칸이 한 짝이라 변종 번호가 같아야 그림이 이어진다
            choice = [t & 15 for t in whole[c, 0] if t & 15 in {q & 15 for q in whole[c, 1]}]
            pick[c, x // 2, y] = rng.choice(choice[:4] * 5 + choice)    # 앞쪽 변종이 무늬가 고르다
        grid[y][x] = whole[c, x % 2][0] >> 4 << 4 | pick[c, x // 2, y]
    m.cli.paste_tiles(0, 0, grid)
    rooms = []
    for c in d.raw["scenery"]:
        left = {p for p, v in d.at.items() if v == c}
        while left:
            todo, part = [left.pop()], []
            while todo:
                p = todo.pop()
                part.append(p)
                for q in ((p[0] + 1, p[1]), (p[0] - 1, p[1]), (p[0], p[1] + 1), (p[0], p[1] - 1)):
                    if q in left:
                        left.remove(q)
                        todo.append(q)
            xs, ys = zip(*part)
            rooms.append((min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1))
    scmap.decorate_rim(m.cli, tileset, rooms, rng, want_tiles=d.width * d.height // 60, inset=1,
                       keep_clear=[(x, y, 1, 1) for x, y in d.path_tiles])


def check_ground(cli, d: Design) -> None:
    """만들어진 지형을 다시 읽어, 걸어서 닿는 곳이 설계의 길과 똑같은지 본다."""
    tileset = TILESETS.index(d.raw["tileset"])
    grid = scmap.walk_grid(cli, tileset, 0, 0, d.width, d.height)
    x, y, *_ = d.pad(1)
    seen, todo = {(x * 4 + 2, y * 4 + 2)}, [(x * 4 + 2, y * 4 + 2)]
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= q[1] < len(grid) and 0 <= q[0] < len(grid[0]) and grid[q[1]][q[0]] and q not in seen:
                seen.add(q)
                todo.append(q)
    want = {(tx * 4 + a, ty * 4 + b) for tx, ty in d.path_tiles for a in range(4) for b in range(4)}
    if leak := seen - want:
        x, y = min(p for p in leak if want & {(p[0] + 1, p[1]), (p[0] - 1, p[1]), (p[0], p[1] + 1), (p[0], p[1] - 1)})
        raise Refused([f"길에서 장식 지형으로 빠져나갈 수 있습니다: 타일 ({x // 4}, {y // 4}). 그쪽 장식 지형을 길에서 더 띄우세요"])
    if cut := want - seen:
        x, y = min(cut)
        raise Refused([f"길이 막혔습니다: 타일 ({x // 4}, {y // 4}). 다른 바닥 지형을 고르세요"])


def eyes(d: Design) -> list[tuple[int, int]]:
    """길을 모두 밝힐 Map Revealer 자리. 아직 어두운 길을 가장 많이 밝히는 자리부터 고른다."""
    dark, out = set(d.path_tiles), []
    spots = [(x, y) for x, y in sorted(d.path_tiles) if x % 3 == 0 and y % 3 == 0]
    near = {s: {p for p in dark if (p[0] - s[0]) ** 2 + (p[1] - s[1]) ** 2 <= SIGHT ** 2} for s in spots}
    while dark and (best := max(spots, key=lambda s: len(near[s] & dark))) and near[best] & dark:
        out.append(best)
        dark -= near[best]
    return out


def objects(d: Design, places, table: dict, more_units=()) -> str:
    """유닛과 로케이션을 한 번에 붙일 글. 유닛 하나는 x y 번호 소유자(0부터) 체력 …"""
    lines = ["splash-objects 1", f"{d.width} {d.height}"]
    middle = lambda box: (box[0] + box[2] / 2, box[1] + box[3] / 2)

    def unit(kind, tx, ty, owner):
        lines.append(f"unit {int(tx * 32)} {int(ty * 32)} {table[kind]} {owner - 1} 100 100 100 0 0 0 -1 nydus")

    x, y, w, h = d.pad(1)
    for p in range(1, d.players + 1):       # 시작 위치: 사람은 출발점, 컴퓨터는 도착점
        unit("Start Location", x + w * ((p - 1) % 3 + 1) / 4, y + h * ((p - 1) // 3 + 1) / 3, p)
    gx, gy, gw, gh = goal = d.pad(len(d.steps) + 1)
    for p in (7, 8):
        unit("Start Location", gx + gw * (p - 6) / 3, gy + gh / 4, p)
    for n in d.steps:
        if d.beacon(n):
            unit(d.units["beacon"], *middle(d.pad(n)), 12)
    unit(d.units["goal"], *middle(goal), 12)
    for p in range(1, d.players + 1):       # 코스 전체가 판단 재료이고, 죽은 사람은 구경해야 한다
        for tx, ty in eyes(d):
            unit("Map Revealer", tx, ty, p)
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


def extra_objects(d: Design, table: dict, given: dict, taken: set[str]) -> tuple[list, list]:
    """더 얹을 로케이션과 유닛. 자리는 모두 타일 단위다."""
    if unknown := set(given) - {"locations", "units"}:
        raise ValueError("더 얹을 파일에 모르는 항목이 있습니다: " + ", ".join(sorted(unknown)))
    places, units = [], []
    for item in given.get("locations", []):
        x, y, w, h = (item[k] for k in "xywh")
        if item["name"] in taken or item["name"] == "Anywhere":
            raise ValueError(f"로케이션 이름 '{item['name']}' 은 이미 쓰고 있습니다")
        if not (0 <= x < x + w <= d.width and 0 <= y < y + h <= d.height):
            raise ValueError(f"로케이션 '{item['name']}' 이 맵 밖으로 나갑니다")
        taken.add(item["name"])
        places.append((item["name"], x, y, w, h))
    for item in given.get("units", []):
        if item["unit"] not in table:
            raise ValueError(f"'{item['unit']}' 라는 유닛이 없습니다 (splash-cli unit types)")
        if not (0 < item["x"] < d.width and 0 < item["y"] < d.height and 1 <= item["owner"] <= 12):
            raise ValueError(f"'{item['unit']}' 의 자리나 소유자가 맞지 않습니다")
        units.append((item["unit"], item["x"], item["y"], item["owner"]))
    return places, units


def reread(m: Map, d: Design, spare: int, places) -> None:
    """저장된 맵을 다시 읽어 박자·목숨·마리 수(트리거)와 로케이션이 설계와 같은지 본다. 재 본 것과 맵이 다르면 안 된다."""
    clean = lambda text: [re.sub(r"\s+", " ", b) for b in re.findall(r"(?ms)^Trigger\(.*?^\}", text)]
    want, saved = clean(triggers(d, spare)), clean(m.cli.trigger_text())
    for i, block in enumerate(want):
        if saved[i:i + 1] != [block]:
            raise ValueError(f"저장된 맵의 트리거 {i + 1}번이 설계와 다릅니다: {block[:120]}")
    with tempfile.TemporaryDirectory() as folder:
        part = Path(folder) / "a.chk"
        m.cli.run("chk", m.cli.path, str(part))
        raw = part.read_bytes()
    for name, x, y, w, h in places:
        if struct.pack("<4I", x * 32, y * 32, (x + w) * 32, (y + h) * 32) not in raw:
            raise ValueError(f"저장된 맵의 로케이션 '{name}' 자리가 설계와 다릅니다")


def draw_only(raw: dict, out: str, install: str | None = None) -> str:
    """거절된 설계의 지형만 그린다. 트리거와 유닛이 없어 놀 수 없는 맵이다."""
    d = Design(raw, loose=True)
    if not hasattr(d, "path_tiles"):
        raise ValueError("맵 그림의 크기가 맞지 않아 지형을 그릴 수 없습니다")
    out = str(Path(out).with_suffix("")) + "-쓰지마세요.scx"
    m = Map(out, d, install)
    paint(m, d)
    m.edit("map", "name", out, "쓰지 마세요 (거절된 설계)", korean=True)
    return out


def build(d: Design, out: str, install: str | None = None, extra: str = "", more: dict | None = None) -> None:
    more = more or {}
    spare = len(more.get("locations", []))
    places = locations(d, spare)
    script = triggers(d, spare, extra)
    path, text = out + ".part.scx", d.text
    try:
        m = Map(path, d, install)
        table = {name.strip(): int(number) for number, name in
                 re.findall(r"(?m)^\s*(\d+)\s+(.+)$", m.cli.run("unit", "types"))}
        more_places, more_units = extra_objects(d, table, more, {p[0] for p in places})
        paint(m, d)
        check_ground(m.cli, d)
        for p in range(1, 9):
            human = p <= d.players
            m.edit("player", "set", path, p, "--race", "terran" if human else "zerg",
                   "--slot", "열림" if human else "컴퓨터" if p > 6 else "닫힘", "--force", 1 if p <= 6 else 2)
        for number, key in ((1, "force_players"), (2, "force_bombs")):
            m.edit("force", "set", path, number, "--name", text[key], "--allied-victory", "on",
                   "--shared-vision", "on", "--random-allies", "off", "--randomize-start", "off", korean=True)
        m.edit("map", "name", path, text["title"], korean=True)
        m.edit("map", "description", path, text["description"].replace("\n", "\r\n"), korean=True)
        m.file("object", "paste", objects(d, places + more_places, table, more_units), 0, 0)
        if text["runner_name"]:
            m.edit("unitdef", "set", path, d.units["runner"], "--name", text["runner_name"], korean=True)
        close_all(m)
        m.file("trigger", "apply", script)
        m.file("briefing", "apply", briefing(d))
        reread(m, d, spare, places)
        os.replace(path, out)
    finally:
        if os.path.exists(path):
            os.unlink(path)


# --- 옵션 ---

def fit(d: Design, units: dict, stages: list) -> None:
    """조종 유닛을 바꿨을 때, 200ms 틀리는 사람이 살 확률이 스테이지마다 원래 설계와 비슷하도록 박자를 다시 잡는다.

    박자는 84ms 씩만 바뀌어 딱 맞지 않는다. 남은 차이는 다음 스테이지로 넘겨 끝까지 깰 확률을 맞춘다."""
    def lived(way, runner):
        m = course.measure(*way, runner)
        return m, course.survive(*way, runner, m["slack"], (200,))[200] if m["slack"] >= LIMITS["slack"] else -1

    new, over = d.changed(units=units), 0.0
    new.faults = []
    new.check_plain()
    if new.faults:
        raise Refused(new.faults)
    ratio = new.lag() / d.lag()         # 느려진 만큼의 앞뒤만 살펴본다
    for n in d.steps:
        want, (floor, start, goal, waves) = lived(d.course(n), d.units["runner"])[1], new.course(n)
        tried, best = set(), None
        for part in range(round(14 * ratio), round(24 * ratio) + 1):
            waits = tuple(round(wait * part / 20 / course.TICK_MS) * course.TICK_MS for _, wait in waves)
            if waits in tried:
                continue
            tried.add(waits)
            m, now = lived((floor, start, goal, [(cells, wait) for (cells, _), wait in zip(waves, waits)]), units["runner"])
            if now > 0 and m["dash"] <= LIMITS["dash"]:
                off = over + math.log(now / want)
                if best is None or abs(off) < abs(best[0]):
                    best = off, waits
                if off > .3:
                    break
        if best:
            over = best[0]
            stages[n - 1]["steps"] = [f"{s.rsplit(' ', 1)[0]} {w}" for s, w in zip(stages[n - 1]["steps"], best[1])]


def change(d: Design, a) -> Design:
    """옵션을 설계에 얹는다. 얹은 설계도 처음부터 다시 잰다."""
    units, stages = dict(d.raw["units"]), json.loads(json.dumps(d.raw["stages"]))
    for option in a.unit:
        role, eq, unit = option.partition("=")
        if not eq or role not in units:
            raise ValueError(f"'{option}' 의 역할을 모릅니다. 쓸 수 있는 역할: {', '.join(units)}")
        units[role] = unit
    if "fit" in a.beat:
        fit(d, units, stages)
    for option in a.beat:
        if option == "fit":
            continue
        key, eq, value = option.partition("=")
        if not eq or (key != "all" and key not in map(str, d.steps)) or not re.fullmatch(r"x[\d.]+|\d+(,\d+)*", value):
            raise ValueError(f"'{option}' 를 읽지 못했습니다. all=x1.3 이나 3=x1.3 이나 3=400,600 처럼 적으세요")
        for n in d.steps if key == "all" else [int(key)]:
            old = [s.rsplit(" ", 1) for s in stages[n - 1]["steps"]]
            new = ([round(int(w) * float(value[1:])) for _, w in old] if value[0] == "x" else
                   [int(v) for v in value.split(",")])
            if len(new) != len(old):
                raise ValueError(f"스테이지 {n} 은 기다리는 시간이 {len(old)}개 필요합니다")
            stages[n - 1]["steps"] = [f"{what} {wait}" for (what, _), wait in zip(old, new)]
    players = a.players or d.players
    lives = d.lives[:players] + [0] * (players - len(d.lives))
    if a.lives:
        given = [int(v) for v in a.lives.split(",")]
        lives = given if len(given) > 1 else given * players
    return d.changed(units=units, stages=stages, players=players, lives=lives, asked=sorted({*d.asked, *a.asked}))


def report(d: Design, found: dict) -> None:
    print(f"{d.text['title']} ({d.raw['tileset']} {d.width}x{d.height}, 조종 유닛 {d.units['runner']})\n"
          "스테이지  여유(ms)  폭탄 없을 때의 배수  안 보고 달려 살 확률  한 바퀴(ms)")
    for n, m in found["stages"].items():
        print(f"{n:>5}     {m['slack_ms']:>5}     {m['ratio']:>8.2f}      {m['dash'] * 100:>10.0f}%     "
              f"{m['period_ms']:>10}{'   비콘' if d.beacon(n) else ''}")
    if not found["odds"]:
        print("못 건너는 스테이지가 있어 끝까지 깰 확률은 재지 않았습니다")
        return
    print("끝까지 깰 확률 (한꺼번에 뛰어들 때 ~ 한 명씩 나갈 때)\n사람  여분 목숨  안 보고 달리기만"
          + "".join(f"  {miss}ms 틀림 " for miss in MISSES))
    for people, odds in found["odds"].items():
        print(f"{people:>3}   {d.lives[people - 1]:>5}     {odds['blind'] * 100:>10.0f}%    " + "".join(
            f"  {odds['together'][m] * 100:>3.0f}~{odds['in_turn'][m] * 100:.0f}%   " for m in MISSES))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?")
    p.add_argument("--design", metavar="파일", help="설계 JSON (NOTES.md 의 순서대로 새로 쓴다)")
    p.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="설계의 units 에 있는 역할을 바꾼다")
    p.add_argument("--beat", action="append", default=[], metavar="fit|N=x배|N=ms,ms,…",
                   help="폭탄 박자 (N 대신 all). fit 은 바꾼 조종 유닛에 맞춰 스테이지마다 다시 잡는다")
    p.add_argument("--lives", metavar="N|N,N,…", help="여분 목숨. 하나면 모두 같게, 여럿이면 1명일 때부터 차례로")
    p.add_argument("--asked", action="append", default=[], metavar="이름",
                   help="사용자가 직접 바꿔 달라고 한 기준만 푼다: " + ", ".join(ASKED))
    p.add_argument("--players", type=int, metavar="N", help="최대 사람 수 (1~6)")
    p.add_argument("--extra-triggers", action="append", default=[], metavar="파일",
                   help="골격 트리거 뒤에 붙일 트리거 글. {players} {bombs} {runner} 를 쓸 수 있다")
    p.add_argument("--extra-objects", metavar="파일", help="더 놓을 로케이션과 유닛 JSON (자리는 타일 단위)")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 재기만 한다")
    p.add_argument("--draft", action="store_true",
                   help="거절되면 지형만 그린 맵을 '이름-쓰지마세요.scx' 로 남긴다. 눈으로 볼 때만 쓴다")
    p.add_argument("--install", help="StarCraft 설치 폴더 (없으면 SC_INSTALL)")
    a = p.parse_args()
    if not a.design:
        print(GUIDE, file=sys.stderr)
        return 2
    if not a.out and not a.check:
        p.error("만들 맵 이름을 주거나 --check 를 쓰세요")
    try:
        d = change(Design.load(a.design), a)
        extra = "\n\n".join(Path(f).read_text(encoding="utf-8") for f in a.extra_triggers)
        more = json.loads(Path(a.extra_objects).read_text(encoding="utf-8")) if a.extra_objects else {}
        try:
            report(d, d.check())
        except Refused as e:
            if e.found:
                report(d, e.found)
                sys.stdout.flush()
            raise
        if a.out and not a.check:
            build(d, a.out, a.install, extra, more)
            print(f"만들었습니다: {a.out}")
    except KeyError as e:
        print(f"오류: 설계나 얹을 파일에서 '{e.args[0]}' 를 찾지 못했습니다", file=sys.stderr)
        return 1
    except (ValueError, OSError, scmap.CliError) as e:
        print(f"오류: {e}", file=sys.stderr)
        if a.draft and a.out and isinstance(e, Refused):
            try:
                print(f"지형만 그려 두었습니다: {draw_only(json.loads(Path(a.design).read_text(encoding='utf-8')), a.out, a.install)}",
                      file=sys.stderr)
            except (KeyError, ValueError, OSError, scmap.CliError) as why:
                print(f"지형도 그리지 못했습니다: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
