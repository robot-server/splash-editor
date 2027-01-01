#!/usr/bin/env python3
"""폭탄피하기의 골격. 설계 파일을 받아 맵을 만든다.

    python3 recipe.py --design 내설계.json out.scx
    python3 recipe.py --design 내설계.json --check          # 맵을 만들지 않고 잰다
    python3 recipe.py --design 내설계.json out.scx --unit runner="Terran Marine" --beat fit
    python3 recipe.py --design 내설계.json out.scx --extra-triggers 더.txt --extra-objects 더.json
    python3 recipe.py --design 내설계.json out.scx --options 선택항목.json

구도, 폭탄, 지형, 글, 수치는 모두 설계에서 온다. 설계하는 순서와 기준은 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import boss
import clock
import course
import kinds
import pace
import play
import race
from design import GUIDE, MISSES, SIGHT, TILESETS, Design, Refused, plain, scmap
from pen import (AGAIN, ALL, BOMBER, CLEARED, CLOCK, FAILED, FIRST, FRESH, HERE, HOLD, IDLE, LATE, ME, P7, READY, SWAP, TOLD, Pen, boss_percent, flip,
                 mark, marked, off, on, quote, trigger)

LOSE_AFTER = 30                 # 전멸이 이만큼 이어지면 진다 (하이퍼 트리거로 약 2.5초)
COUNT_AT, OPEN_AFTER = (2, 4), 5    # 사람 수를 세는 때와 첫 스테이지가 열리는 때 (Elapsed Time 초)
HEADS = 100                     # Switch101~106: 시작할 때 몇 명이었나. lives 가 사람 수마다 다를 때만 쓴다
OUT, SLAIN = "Switch111", "Switch112"           # 첫 보스가 나왔다, 잡았다. 보스가 더 있으면 113 부터 이어 쓴다
SETTLE, PARTY = IDLE, FRESH                     # P7: 보스 스테이지가 열린 뒤 지난 판정 수, 그때 있던 사람 수
SETTLED = 4                     # 이만큼 기다리면 여섯 사람이 모두 PARTY 를 올렸다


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
    out += [(f"boss {n}", *one["at"], 1, 1) for n, one in d.bosses.items()]
    return out + d.others()


# --- 트리거 ---

def bomb_trigger(pen: Pen, n: int, boxes: list) -> str:
    """한 걸음은 만들기 전부 → 그 칸 죽이기 전부 → 남은 폭탄 치우기 → 기다리기."""
    d, acts = pen.d, [f'Comment("bombs {n}")', AGAIN]
    here = n in d.bosses
    # 보스 스테이지에서는 사람 편만 죽인다. 보스가 밀려나도 폭탄에 죽지 않는다. 폭탄 유닛은 아래에서 따로 치운다
    hurt = pen.team if here else '"All players"'
    for role, groups, wait in d.steps[n]:
        now = [(f"bomb {n}-{i}", len(box)) for i, (group, box) in enumerate(boxes) if group in groups]
        acts += [f'Create Unit("{BOMBER}", {quote(d.units[role])}, {count}, "{name}")' for name, count in now]
        acts += [f'Kill Unit At Location({hurt}, "Men", All, "{name}")' for name, _ in now]
        acts += [f'Kill Unit("{BOMBER}", "Men")', f"Wait({wait})"]
    return trigger(BOMBER, [on(f"Switch{n}"), *([off(pen.boss_switches(n)[1])] if here else [])], acts)


def boss_triggers(pen: Pen, n: int, one: dict) -> None:
    """선택 항목 boss. 스테이지가 열리면 나오고, 잡으면 폭탄이 멈추고 다음으로 갈 수 있다.

    보스는 P7 이고 사람 편의 적이라 가까이 온 사람을 때린다. fights 가 false 면 P7 쪽만 동맹으로 두어 맞아도 가만히 있는다. 체력은 나올 때
    한 번만 정하고 다시 채우지 않는다. 죽고 돌아와도 깎은 만큼 그대로다."""
    d, add, unit, box, (out, slain) = pen.d, pen.add, quote(one["unit"]), f"boss {n}", pen.boss_switches(n)
    open_, there = on(f"Switch{n}"), pen.spot(n + 1)
    # 죽었는지는 나오게 하기보다 먼저 본다. 나온 바로 그 판정에 잡은 것으로 치지 않는다
    add(CLOCK, [on(out), f"Command({P7}, {unit}, Exactly, 0)"], [flip(out, "clear"), flip(slain, "set")], f"boss {n} is dead")
    waiting = [open_, off(slain), off(out)]
    add(CLOCK, waiting, [mark(SETTLE, 1, P7, "Add"), AGAIN], f"boss {n} waits")
    ready = [*waiting, marked(SETTLE, SETTLED, P7, "At least")]
    arrive = [f"Set Alliance Status({pen.team}, {'Enemy' if one['body'] else 'Ally'})", f'Create Unit({P7}, {unit}, 1, "{box}")']
    done = [flip(out, "set"), mark(SETTLE, 0, P7), mark(PARTY, 0, P7)]
    if len(set(one["hp"])) == 1:
        add(CLOCK, ready, [*arrive, *done], f"boss {n} comes")
    else:                       # bend.headcount 일 때만. 트리거는 가장 큰 체력의 몇 % 로만 바꿀 수 있다
        for count in range(1, d.players + 1):
            add(CLOCK, [*ready, marked(PARTY, count, P7)], [
                *arrive, f'Modify Unit Hit Points({P7}, {unit}, {boss_percent(one, count)}, 0, "{box}")', *done], f"boss {n} for {count}")
    add(CLOCK, [on(out), f"Command({P7}, {unit}, At least, 1)", f'Bring({P7}, {unit}, "{box}", Exactly, 0)'], [
        f'Move Unit({P7}, {unit}, All, "Anywhere", "{box}")', AGAIN], f"boss {n} stays")
    # 다음 구간의 폭탄은 아직 꺼져 있다. 돌려보내지 않으면 끝까지 걸어가 버린다
    add(pen.people, [open_, off(slain), pen.at(there)], [
        *pen.tell(one, "blocked"), f'Move Unit({ME}, {pen.kind}, All, "{there}", "entry {n}")', f'Center View("entry {n}")', AGAIN], f"boss {n} first")
    add(pen.people, [on(slain)], pen.tell(one, "down"), f"boss {n} down")


def gather(pen: Pen) -> None:
    """한 명이 아니라 여럿이 와야 넘어가는 규칙(rules.advance 가 one 이 아닐 때).

    닿은 사람은 다음 안전지대에 붙들어 둔다. 다음 구간의 폭탄이 아직 꺼져 있어서, 놓아두면 끝까지 걸어가 버린다. 사람마다 자기 칸(HOLD)에
    닿았는지 적고, 판정마다 P7 칸에 도착한 사람, 오는 중인 사람, 판에 있는 사람을 새로 센다. 나간 사람은 저절로 빠진다."""
    d, add, people = pen.d, pen.add, pen.people
    bodies = max([1, *(d.beacon(n) for n in d.steps)])
    for n in d.steps:
        there, here = pen.spot(n + 1), on(f"Switch{n}")
        come = [here, marked(HOLD, 0), pen.at(there), *pen.slain(n)]
        if first := pen.score("first", "Add", 1):
            add(people, [*come, off(FIRST)], [*first, flip(FIRST, "set"), AGAIN], f"first to {n + 1}")
        add(people, come, [mark(HOLD, 1), f'Move Unit({ME}, {pen.kind}, All, "Anywhere", "{there}")', *pen.say("wait"), AGAIN], f"reach {n + 1}")
        for have in range(1, bodies + 1):
            add(people, [here, marked(HOLD, 1), f"Command({ME}, {pen.kind}, Exactly, {have})", f'Bring({ME}, {pen.kind}, "{there}", At most, {have - 1})'],
                [f'Move Unit({ME}, {pen.kind}, All, "Anywhere", "{there}")', AGAIN], f"stay in {n + 1} with {have}")
    count = lambda unit: [mark(unit, 1, P7, "Add"), AGAIN]
    add(people, ["Always()"], count(ALL), "count all")
    add(people, [marked(HOLD, 1), pen.alive], count(HERE), "count here")
    add(people, [marked(HOLD, 0), pen.alive], count(LATE), "count late")
    if d.endless or max(d.lives):       # 곧 다시 나올 사람도 오는 중이다
        add(people, [marked(HOLD, 0), pen.dead, *([] if d.endless else [f"Accumulate({ME}, At least, 1, ore)"])], count(LATE), "count back soon")

    strict = d.rules["short"] == "lose"
    if not strict:              # 모자라도 남은 사람이 다 왔으면 간다
        add(CLOCK, [marked(HERE, 1, P7, "At least"), marked(LATE, 0, P7)], [flip(READY, "set"), AGAIN], "everyone left is here")
    if strict or d.rules["advance"] != "all":
        for there in range(1, d.players + 1):
            add(CLOCK, [marked(ALL, there, P7), marked(HERE, d.need(there), P7, "At least")], [flip(READY, "set"), AGAIN], f"enough of {there}")
    for n in d.steps:
        last = n == pen.last
        add(CLOCK, [on(READY), on(f"Switch{n}")], [flip(READY, "clear"), flip(FIRST, "clear"), flip(f"Switch{n}", "clear"),
                                                 *([flip(CLEARED, "set")] if last else [flip(f"Switch{n + 1}", "set"), *walk(d, n + 1)])], f"go to {n + 1}")
    if strict:
        for there in range(1, d.players + 1):
            for here in range(d.need(there)):
                add(CLOCK, [marked(ALL, there, P7), marked(HERE, here, P7), marked(LATE, d.need(there) - 1 - here, P7, "At most"), off(CLEARED)],
                    [flip(FAILED, "set")], f"too few of {there} with {here}")
        add(people, [on(FAILED)], [*pen.say("lose"), "Defeat()"], "too few")
    add(CLOCK, ["Always()"], [mark(ALL, 0, P7), mark(HERE, 0, P7), mark(LATE, 0, P7), AGAIN], "count again")


def walk(d: Design, n: int) -> list[str]:
    """선택 항목 eud_speed. 빠르기는 유닛이 생길 때 정해진다. 그래서 표를 고친 다음에 유닛을 만든다."""
    return pace.writes(d.units["runner"], d.eud_speed["speeds"][n - 1], n == 1) if n == 1 and d.eud_speed or d.shifted(n) else []


def together(pen: Pen) -> None:
    """함께 가는 놀이. 한 구간씩 열리고, 비콘에서 모두 되살아난다."""
    d, add, people, kind = pen.d, pen.add, pen.people, pen.kind
    lives, scaled, one = d.lives[0], len(set(d.lives)) > 1, d.rules["advance"] == "one"
    renew = lambda n, count: [f"Remove Unit({ME}, {kind})", *pen.make(n, count)]
    # 사람 수에 맞춘 여분 목숨(인원 보정). 첫 스테이지가 열리기 전이라 아직 아무도 안 죽었다.
    for count, given in enumerate(d.lives, 1):
        if scaled and given:
            add(people, [f"Elapsed Time(At least, {COUNT_AT[0]})", f"Elapsed Time(At most, {COUNT_AT[1]})",
                         f"Command({pen.team}, {kind}, Exactly, {count})"], [
                f"Set Resources({ME}, Set To, {given}, ore)", flip(f"Switch{HEADS + count}", "set"), *pen.say("lives", lives=given)], f"{count} players")

    # 도착은 부활이나 패배보다 먼저 본다. 같은 순간에 겹치면 이긴 쪽으로 친다.
    goal = [pen.at("goal", pen.team), *pen.slain(pen.last)] if one else [on(CLEARED)]
    add(people, goal, [*pen.say("win"), "Victory()"], "win")

    # 넘어가는 트리거는 사람이 가진다. P8 은 늘 Wait 에 걸려 있다. 먼저 닿은 횟수를 세는 맵이면 닿은 그 사람이 넘긴다
    first = pen.score("first", "Add", 1)
    for n in d.steps if one else ():
        if n > 1:
            add(people, [on(f"Switch{n - 1}"), pen.at(f"entry {n}", ME if first else pen.team), *pen.slain(n - 1)], [
                flip(f"Switch{n - 1}", "clear"), flip(f"Switch{n}", "set"), *walk(d, n), *first], f"go to {n}")
    for n in d.steps:
        acts = [*pen.say("stage", n=n, name=d.names[n]), f"Set Resources({ME}, Set To, {n}, gas)", *(pen.see(n) if n > 1 else [])]
        acts += [] if one else [mark(HOLD, 0)]
        if d.shifted(n):    # 옛 빠르기로 걷는 유닛이 남지 않게 모두 지우고 새로 준다. 표는 위의 go to 가 이미 고쳤다
            acts += pen.show(d.eud_speed["text"]["faster" if d.shifted(n) > 0 else "slower"])
        if d.beacon(n):
            acts += pen.say("checkpoint", bodies=d.beacon(n))
        if n in d.swaps:
            acts += pen.say("swap")
        if d.beacon(n) and d.rules["revive"] == "all":      # 원본대로 살아 있던 사람까지 모두 죽고, 다친 데 없는 새 몸으로 함께 시작한다
            acts += [f"Kill Unit({ME}, {kind})", *pen.make(n, d.beacon(n)), mark(FRESH, 2)]
        elif d.beacon(n) and (d.shifted(n) or n in d.swaps):
            acts += [*renew(n, d.beacon(n)), mark(FRESH, 2)]
        elif d.beacon(n):   # 살아 있는 유닛은 불러오고, 모자란 만큼은 아래 revive 가 만든다
            acts += [f'Move Unit({ME}, {kind}, All, "Anywhere", "entry {n}")', f'Center View("entry {n}")', mark(FRESH, 1)]
        elif d.shifted(n):
            acts.append(mark(SWAP, 1))
        if n in d.bosses:
            acts += [*pen.tell(d.bosses[n], "appear"), mark(PARTY, 1, P7, "Add")]
        add(people, [on(f"Switch{n}")], acts, f"enter {n}")
    # 비콘이 아닌 곳에서는 살아 있던 만큼만 새로 준다. 지운 유닛은 이번 판정이 끝나야 셈에서 빠지므로 SWAP 을 바로 내려 두 번 만들지 않는다
    for n in d.steps:
        if d.shifted(n) and not d.beacon(n):
            most = max([1, *(d.beacon(k) for k in d.steps if k < n)])
            for have in range(1, most + 1):
                add(people, [marked(SWAP, 1), on(f"Switch{n}"), f"Command({ME}, {kind}, {'At least' if have == most else 'Exactly'}, {have})"], [
                    *renew(n, have), mark(SWAP, 0), AGAIN], f"new speed {n} for {have}")
    if any(d.shifted(n) and not d.beacon(n) for n in d.steps):
        add(people, [marked(SWAP, 1)], [mark(SWAP, 0), AGAIN], "nobody to swap")
    for n in d.steps:
        for have in range(d.beacon(n) if d.rules["revive"] == "missing" else 0):     # 모자란 만큼 채운다. FRESH 를 바로 바꿔 두 번 만들지 않는다
            add(people, [marked(FRESH, 1), on(f"Switch{n}"), f"Command({ME}, {kind}, Exactly, {have})"], [
                pen.make(n, d.beacon(n) - have)[0], mark(FRESH, 2), AGAIN], f"revive {n} from {have}")
    fresh = marked(FRESH, 1, ME, "At least")
    for count, given in enumerate(d.lives, 1):
        if scaled and given:
            add(people, [fresh, on(f"Switch{HEADS + count}")], [f"Set Resources({ME}, Set To, {given}, ore)", AGAIN], f"refill {count}")
    add(people, [fresh], [*([f"Set Resources({ME}, Set To, {lives}, ore)"] if lives and not scaled else []), mark(FRESH, 0), AGAIN], "revived")
    for n in d.steps if d.endless or max(d.lives) else ():
        pay = ([f"Accumulate({ME}, At least, 1, ore)"], [f"Set Resources({ME}, Subtract, 1, ore)"]) if not d.endless else ([], [])
        add(people, [on(f"Switch{n}"), pen.dead, *pay[0]], [*pay[1], *pen.make(n, 1), *pen.score("deaths", "Add", 1), *pen.say("respawn"), AGAIN], f"respawn {n}")
    if not d.endless:
        add(people, [pen.dead, f"Accumulate({ME}, Exactly, 0, ore)", marked(TOLD, 0)], [
            *pen.score("deaths", "Add", 1), *pen.say("out"), mark(TOLD, 1), AGAIN], "out")
        add(people, [pen.alive], [mark(TOLD, 0), AGAIN], "back")
    if d.rules["minutes"]:
        add(people, ["Countdown Timer(At most, 0)", "Elapsed Time(At least, 10)"], [*pen.say("timeup"), "Defeat()"], "time is up")
    if not one:
        gather(pen)
    if d.bosses:
        # 같은 세력이어도 세력 동맹을 꺼 두어 처음에는 서로 적이다. 폭탄이 나올 때 보스가 거기로 덤비지 않게 한다
        for me, other in ((CLOCK, BOMBER), (BOMBER, CLOCK)):
            add(me, ["Always()"], [f'Set Alliance Status("{other}", Ally)'], f"{other} is an ally")
    for n, spec in d.bosses.items():
        boss_triggers(pen, n, spec)


def sights(pen: Pen) -> None:
    """늘 숨어 있는 유닛은 시야를 나눠 받은 쪽에게 보인다. 폭탄, 예고, 장애물, 보스는 사람에게, 조종 유닛은 때려야 하는 보스에게 보여야 한다."""
    d, fights = pen.d, any(one["body"] for one in pen.d.bosses.values())
    used = {*(role for rows in d.steps.values() for role, _, _ in rows), *(one["unit"] for rows in d.movers.values() for one in rows), *(["warn"] if d.warn else [])}
    look = [f'Run AI Script("+Vi{n}")' for n, hidden in ((6, any(kinds.cloaked(one["unit"]) for one in d.bosses.values())),
                                                         (7, any(kinds.cloaked(d.units[role]) for role in used))) if hidden]
    if look:
        pen.add(pen.people, ["Always()"], look, "see what is hidden")
    if fights and any(kinds.cloaked(unit) for unit in {d.units["runner"], *d.swaps.values()}):
        pen.add(CLOCK, ["Always()"], [f'Run AI Script("+Vi{n}")' for n in range(d.players)], "the boss sees everyone")


def triggers(d: Design, spare: int = 0, extra: str = "") -> str:
    pen, text = Pen(d), d.text
    add, people, team, kind = pen.add, pen.people, pen.team, pen.kind
    pen.out += scmap.hyper_triggers(CLOCK)
    board = [f'Leader Board Points({quote(text["board"])}, Custom)', "Leaderboard Computer Players(disabled)"] if "board" in d.raw else []
    timer = [f"Set Countdown Timer(Set To, {scmap.game_ticks(d.rules['minutes'] * 60)})"] if d.rules["minutes"] else []
    add(BOMBER, ["Always()"], [f"Set Alliance Status({team}, Ally)", *board, *timer], "bombs are allies")
    if not d.race:              # 첫 안내문을 읽을 틈을 두고 연다. 경주는 처음부터 모든 구간이 돈다
        add(BOMBER, [f"Elapsed Time(At least, {OPEN_AFTER})"], [flip("Switch1", "set")], "open stage 1")
    ore = 0 if len(set(d.lives)) > 1 else d.lives[0]
    add(people, ["Always()"], [
        f"Set Alliance Status({team}, Ally)", f'Set Alliance Status("{BOMBER}", Ally)',
        f"Set Resources({ME}, Set To, {ore}, ore)", f"Set Resources({ME}, Set To, 1, gas)", *walk(d, 1), *pen.make(1, 1), *pen.see(1),
        *([mark(HOLD, 1), mark(race.HOME, 1), *pen.score("stage", "Set To", 1)] if d.race else []),
        *pen.say("welcome", title=text["title"]), *(pen.say("lives", lives=ore) if ore else []),
        f'Set Mission Objectives({quote(text["objectives"])})'], "start")
    sights(pen)
    (race.triggers if d.race else together)(pen)

    # 여분 목숨이 있으면 바로 되살아나므로 전멸이 이어질 때만 진다.
    if not d.endless:
        add(people, [f"Command({team}, {kind}, Exactly, 0)"], [mark(IDLE, 1, ME, "Add"), AGAIN], "nobody alive")
        add(people, [f"Command({team}, {kind}, At least, 1)"], [mark(IDLE, 0), AGAIN], "somebody alive")
        add(people, [marked(IDLE, LOSE_AFTER, ME, "At least")], [*pen.say("lose"), "Defeat()"], "all dead")

    bombs = d.bombs(spare)
    if d.clocked:
        clock.triggers(pen, bombs)
    else:
        pen.out += [bomb_trigger(pen, n, boxes) for n, boxes in bombs.items()]
    if extra.strip():
        for hole, name in (("{players}", team), ("{bombs}", quote(text["force_bombs"])), ("{runner}", quote(d.units["runner"]))):
            extra = extra.replace(hole, name[1:-1])
        pen.out.append(extra.strip())
    return ("\n\n//" + "-" * 65 + "//\n\n").join(pen.out) + "\n"


def briefing(d: Design) -> str:
    lines = [f'\tShow Portrait({quote(d.units["runner"])}, 0);',
             f'\tMission Objectives({quote(plain(d.text["objectives"]))});']     # 브리핑에는 색을 넣지 않는다
    for text in [*d.text["briefing"], *(one["text"]["briefing"].format(name=one["text"]["name"]) for one in d.bosses.values()),
                 *([d.eud_speed["text"]["briefing"]] if d.eud_speed else [])]:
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
    """장식 지형을 ISOM 으로 칠해 기슭을 살리고, 그 위에 길과 네모로 까는 장식(rect)을 얹고, 장식 땅에만 두대드를 흩는다."""
    tileset, rng = TILESETS.index(d.raw["tileset"]), random.Random(json.dumps(d.rows))
    brush, grounds = m.cli.terrain_types(), scmap.terrain_types_table(tileset)
    square = {c: g for c, g in d.raw["scenery"].items() if c in d.raw.get("rect", "")}
    for c, ground in d.raw["scenery"].items():
        if c in square:
            continue
        m.cli.isom_batch([(x, y, brush[ground], 1) for (x, y), v in d.at.items() if v == c and x % 2 == 0])
    grid, props = m.cli.tiles(), scmap.tileset_tiles(m.cli, tileset)
    whole = {}                  # (바닥, 짝홀) → 어디나 걸을 수 있는 변종들
    for ground in {g for z in d.zones for c, g in z.items() if c != "from"} | set(square.values()):
        for side in (0, 1):
            group = int(grounds[ground]["groups"][side])
            whole[ground, side] = [t for t in range(group * 16, group * 16 + 16) if props.get(t, (0,) * 5)[4] == 0xFFFF]
    pick = {}
    ground_at = {(x, y): square[c] for (x, y), c in d.at.items() if c in square}
    ground_at |= {p: d.zones[0]["bomb" if d.at[p].isdigit() else "pad"] for p in d.path_tiles}      # 거절된 설계를 그릴 때는 끊긴 길도 있다
    for n in range(1, len(d.letters) + 1):
        ground_at |= dict.fromkeys(d.pad_tiles(n), d.zone(d.letters[n - 1])["pad"])
    for n in d.lanes:
        ground_at |= {p: d.zone(d.letters[n - 1])["bomb" if d.at[p].isdigit() else "pad"] for p in d.shape(n)}
    ground_at |= {one["at"]: d.zone(d.letters[n - 1])["pad"] for n, one in d.bosses.items()}
    for (x, y), c in sorted(ground_at.items()):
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
    """처음부터 다 보이는 맵(reveal 이 all)에서 길을 모두 밝힐 자리. 아직 어두운 길을 가장 많이 밝히는 자리부터 고른다."""
    if d.raw.get("reveal", {}).get("how") != "all":
        return []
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
    lit = eyes(d)
    for p in range(1, d.players + 1):
        for tx, ty in lit:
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


def set_damage(m: Map, hits: dict[int, int]) -> None:
    """무기의 피해를 적는다. CLI 에 이 명령이 없어 CHK 의 UNIx 에서 그 자리만 고친다."""
    with tempfile.TemporaryDirectory() as folder:
        chk, packed = Path(folder) / "a.chk", Path(folder) / "a.scx"
        m.cli.run("chk", m.cli.path, str(chk))
        raw, at = bytearray(chk.read_bytes()), 0
        while raw[at:at + 4] != b"UNIx":
            at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
        for gun, hit in hits.items():           # 유닛 228 종의 능력치(종마다 16바이트) 다음이 무기 피해다
            struct.pack_into("<H", raw, at + 8 + 228 * 16 + 2 * gun, hit)
        chk.write_bytes(raw)
        m.cli.run("roundtrip", str(chk), str(packed))
        shutil.move(packed, m.cli.path)


def dress(m: Map, d: Design) -> None:
    """이름과 보스의 체력. 이름만 적으면 게임에 안 나와서 기본값을 끈다. 끄면 능력치도 맵의 것을 쓰므로 원래 값을 함께 적는다."""
    path = m.cli.path
    named = {one["unit"]: (one["text"]["name"], max(one["hp"])) for one in d.bosses.values()}
    hits = {boss.gun(one["unit"])[0]: one["damage"] for one in d.bosses.values() if one["damage"]}
    if d.text.get("runner_name"):
        named[d.units["runner"]] = (d.text["runner_name"], None)
    if not named:
        return
    stats = {v["name"]: v for v in json.loads(m.cli.run("unit-stats", m.cli.install, "--json")).values()}
    for unit, (name, hp) in named.items():
        now = stats[unit]
        hp, shields, armor = (hp, 0, 0) if hp else (now["hp"], now["shields"], now["armor"])
        m.edit("unitdef", "set", path, unit, "--name", name, korean=True)
        m.edit("unitdef", "set", path, unit, "--default", "off", "--hp", hp, "--shields", shields, "--armor", armor)
    m.edit("unitdef", "sync-weapons", path, m.cli.install)
    if hits:
        set_damage(m, hits)
    guns = {int(gun): int(hit) for gun, hit in re.findall(r"(?m)^weapon (\d+) (\d+) ", m.cli.run("unitdef", "weapons", path))}
    if any(guns[gun] != hit for gun, hit in hits.items()):
        raise ValueError(f"저장된 맵의 보스 무기 피해가 설계와 다릅니다: {hits}")
    for unit, (name, hp) in named.items():
        saved = m.cli.run("unitdef", "get", path, unit)
        for want in (rf"표시 이름: {re.escape(name)} ", r"기본값 +: 아니오", *([rf"체력 +: {hp} ", r"방패 +: 0\n", r"방어력 +: 0\n"] if hp else [])):
            if not re.search(want, saved):
                raise ValueError(f"저장된 맵의 {unit} 이 설계와 다릅니다: {want}\n{saved}")


def check_sounds(m: Map, d: Design) -> None:
    """설치본에 없는 소리를 적으면 게임에서 아무 소리도 안 난다."""
    for key, path in d.raw.get("sounds", {}).items():
        found = subprocess.run([m.cli.cli, "has-asset", m.cli.install, path], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if "있음" not in found.stdout:
            raise Refused([f"sounds.{key}: {path} 이 설치본에 없습니다. sound\\Misc\\Button.wav 처럼 있는 소리를 적으세요"])


def check_speed_table(m: Map, d: Design, table: dict, more_units: list, extra: str) -> None:
    """eud_speed 가 고치는 자리를 다른 유닛이 함께 쓰지 않는지 설치본의 표로 본다."""
    stats, runner = json.loads(m.cli.run("unit-stats", m.cli.install, "--json")), d.units["runner"]
    mine = stats[str(table[runner])]["flingy"]
    if mine != pace.walk(runner)[0]:
        raise ValueError(f"{runner} 의 flingy 번호가 {pace.walk(runner)[0]} 이 아니라 {mine} 입니다. pace.py 의 표를 고치세요")
    named = {*d.units.values(), *(kind for kind, *_ in more_units), *re.findall(r'"([^"\n]+)"', extra), *(b["unit"] for b in d.bosses.values())}
    if both := sorted(u for u in named - {runner} if str(table.get(u)) in stats and stats[str(table[u])]["flingy"] == mine):
        raise Refused([f"{', '.join(both)} 는 조종 유닛 {runner} 와 빠르기를 적는 자리(flingy {mine})가 같아 함께 바뀝니다. 다른 유닛을 쓰세요"])


def check_eud(m: Map, d: Design) -> int:
    """맵에 든 EUD 가 설계가 적기로 한 만큼인지, 정적 진단에 걸리는 것이 없는지 본다."""
    want = len(re.findall(r"Set Memory Masked\(", triggers(d)))
    said = m.cli.run("eud", "check", m.cli.path)
    if not re.search(rf"모두 +: {want}군데", said) or re.search(r"(안 되는 자리|막힌 자리|아닌 자리|모르는 자리|달라지는 자리) *: *[1-9]", said):
        raise ValueError(f"EUD 자리가 설계와 다르거나 못 쓰는 자리입니다 ({want}군데여야 합니다)\n{said}")
    return want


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
    about = "\n".join([text["description"], *([d.eud_speed["text"]["description"]] if d.eud_speed else [])])
    try:
        m = Map(path, d, install)
        table = {name.strip(): int(number) for number, name in
                 re.findall(r"(?m)^\s*(\d+)\s+(.+)$", m.cli.run("unit", "types"))}
        more_places, more_units = extra_objects(d, table, more, {p[0] for p in places})
        if d.eud_speed:
            check_speed_table(m, d, table, more_units, extra)
        check_sounds(m, d)
        paint(m, d)
        check_ground(m.cli, d)
        for p in range(1, 9):
            human = p <= d.players
            m.edit("player", "set", path, p, "--race", "terran" if human else "zerg",
                   "--slot", "열림" if human else "컴퓨터" if p > 6 else "닫힘", "--force", 1 if p <= 6 else 2)
        for number, key in ((1, "force_players"), (2, "force_bombs")):
            m.edit("force", "set", path, number, "--name", text[key], "--allied-victory", "off" if d.race else "on",
                   "--shared-vision", "on", "--random-allies", "off", "--randomize-start", "off", korean=True)
        m.edit("map", "name", path, text["title"], korean=True)
        m.edit("map", "description", path, about.replace("\n", "\r\n"), korean=True)
        m.file("object", "paste", objects(d, places + more_places, table, more_units), 0, 0)
        dress(m, d)
        close_all(m)
        m.file("trigger", "apply", script)
        m.file("briefing", "apply", briefing(d))
        reread(m, d, spare, places)
        if d.eud_speed and not extra:       # 더 얹은 트리거의 EUD 는 얹은 사람이 본다
            check_eud(m, d)
        os.replace(path, out)
    finally:
        if os.path.exists(path):
            os.unlink(path)


# --- 옵션 ---

def fit(d: Design, units: dict, stages: list) -> None:
    """조종 유닛을 바꿨을 때, 200ms 틀리는 사람이 살 확률이 스테이지마다 원래 설계와 비슷하도록 박자를 다시 잡는다.

    박자는 84ms 씩만 바뀌어 딱 맞지 않는다. 남은 차이는 다음 스테이지로 넘겨 끝까지 깰 확률을 맞춘다."""
    def lived(way, runner):
        m = course.measure(*way, runner, d.pace(n))
        return m, course.survive(*way, runner, m["slack"], (200,), d.pace(n))[200] if m["slack"] >= 1 else -1

    if d.mixed:
        raise ValueError("비콘에서 유닛이 바뀌는 맵에는 --beat fit 을 쓸 수 없습니다. 스테이지마다 박자를 적으세요")
    new, over = d.changed(units=units), 0.0
    new.faults = []
    new.check_plain()
    if new.faults:
        raise Refused(new.faults)
    ratio = new.lag() / d.lag()         # 느려진 만큼의 앞뒤만 살펴본다
    for n in d.steps:
        if d.walks(n):          # 장애물의 빠르기는 그대로라 박자만으로 못 맞춘다
            continue
        want, (floor, start, goal, waves) = lived(d.course(n), d.units["runner"])[1], new.course(n)
        tried, best = set(), None
        for part in range(round(14 * ratio), round(48 * ratio) + 1):
            if best and part > round(24 * ratio):       # 몸집이 커져서 그 안에 건널 박자가 없을 때만 더 늦춰 본다
                break
            waits = tuple(round(wait * part / 20 / course.TICK_MS) * course.TICK_MS for _, wait in waves)
            if waits in tried:
                continue
            tried.add(waits)
            way = course.Beat((cells, wait) for (cells, _), wait in zip(waves, waits))
            way.clocked, way.loop = waves.clocked, way.period()
            m, now = lived((floor, start, goal, way), units["runner"])
            if now > 0 and m["dash"] <= play.DASH:
                off = over + math.log(now / want)
                if best is None or abs(off) < abs(best[0]):
                    best = off, waits
                if off > .3:
                    break
        if best:
            over = best[0]
            stages[n - 1]["steps"] = [f"{role} {groups} {w}" for (role, groups, _), w in zip(d.steps[n], best[1])]


def change(d: Design, a) -> Design:
    """옵션을 설계에 얹는다. 얹은 설계도 처음부터 다시 잰다."""
    units, stages, more = dict(d.raw["units"]), json.loads(json.dumps(d.raw["stages"])), {}
    if d.bosses:    # 보스가 정한 걸음을 stages 로 옮긴다. 그래야 --beat 가 실제로 쓰는 걸음을 바꾼다
        given = d.raw["options"]["boss"]
        specs = [dict(one) for one in (given if isinstance(given, list) else [given])]
        for spec in specs:
            stages[spec["stage"] - 1]["steps"] = list(spec.pop("steps", stages[spec["stage"] - 1]["steps"]))
        d = d.changed(stages=stages, options={**d.raw["options"], "boss": specs})
        more["options"] = {**d.raw["options"], "boss": [{**one, "hp": one["hp"][:a.players] if isinstance(one["hp"], list) and a.players else one["hp"]} for one in specs]}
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
    players, lives = a.players or d.players, d.raw["lives"]
    if a.lives:
        lives = a.lives if a.lives == "endless" else [int(v) for v in a.lives.split(",")] if "," in a.lives else int(a.lives)
    elif isinstance(lives, list):
        lives = lives[:players] + [0] * (players - len(lives))
    if a.level:
        more["level"] = a.level
    if a.party or "party" in d.raw:
        more["party"] = min(a.party or d.party, players)
    rules = dict(d.raw.get("rules", {}))
    for option in a.rule:
        key, _, value = option.partition("=")
        rules[key] = int(value) if value.isdigit() else value
    if rules:
        more["rules"] = rules
    new = d.changed(units=units, stages=stages, players=players, lives=lives, **more)
    new.against = list(a.against)
    return new


def report(d: Design, found: dict) -> None:
    print(f"{d.text['title']} ({d.raw['tileset']} {d.width}x{d.height}, 조종 유닛 {d.units['runner']})\n"
          "스테이지  여유(ms)  폭탄 없을 때의 배수  안 보고 달려 살 확률  한 바퀴(ms)")
    for n, m in found["stages"].items():
        print(f"{n:>5}     {m['slack_ms']:>5}     {m['ratio']:>8.2f}      {m['dash'] * 100:>10.0f}%     "
              f"{m['period_ms']:>10}{'   비콘' if d.beacon(n) else ''}"
              + (f"   빠르기 {d.pace(n):.0%}" if d.eud_speed else "") + (f" (원래 박자대로 가면 {d.habits[n]:.0%} 가 삶)" if d.eud_speed and n in d.habits else ""))
    if d.eud_speed:
        print(f"이 맵은 EUD 를 씁니다(eud_speed). 조종 유닛의 flingy.dat {pace.walk(d.units['runner'])[0]}번 자리를 게임 중에 바꿉니다. 게임 판본을 타니 대상 게임에서 해 보세요.")
    for n, fight in sorted(found.get("fights", {}).items()):
        one = d.bosses[n]
        print(f"보스 {one['text']['name']} ({one['unit']}, 스테이지 {n}, 때릴 수 있는 칸 {fight['spots']}개)\n"
              + (f"보스가 반격한다: 무기 피해 {one['damage']}, {one['runner']} 한 마리가 {one['body']}대째에 죽는다\n" if one["body"] else "보스는 맞아도 가만히 있는다\n")
              + f"가만히 서서 때리면 많아야 {fight['stand']}대를 때리고 죽는다 (한 대 {fight['damage']})\n"
              "한 번 들어가   때리는 수   맞는 수   있는 시간(ms)   살 확률 " + " / ".join(f"{miss}ms" for miss in MISSES) + " 틀림")
        for v in fight["visits"]:
            print(f"   폭발을 {v['slack'] * course.TICK_MS:>3}ms 피해   {v['hits']:>3}대   {v['blows'] if one['body'] else 0:>3}대     {v['ms']:>6}        "
                  + " / ".join(f"{p:>4.0%}" for p in v["lived"].values()))
        if fight.get("people"):
            print(f"혼자 한 마리로 안 틀리면 {fight['solo_ms'] / 1000:.0f}초, 100ms 틀리는 사람이 혼자서 잡을 확률 {fight['one']:.0%}\n"
                  "사람  체력  몸   서서 때리다 다 죽으면 깎는 몫   잡을 확률 " + " / ".join(f"{miss}ms" for miss in MISSES) + "   걸리는 시간(200ms)")
            for people, row in fight["people"].items():
                print(f"{people:>3}  {row['hp']:>5}  {row['bodies']:>2}   {row['stand']:>12.0%}                 "
                      + " / ".join(f"{sum(row['after'][m].values()):>4.0%}" for m in MISSES) + f"   {row['ms'][200] / 1000:>6.0f}초")
    if found["odds"]:
        print("\n".join(play.table(d, found)))
    else:
        print("못 건너는 스테이지가 있어 끝까지 깰 확률은 재지 않았습니다")
    for line in dict.fromkeys(d.notes):
        print("알림: " + line)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?")
    p.add_argument("--design", metavar="파일", help="설계 JSON (NOTES.md 의 순서대로 새로 쓴다)")
    p.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="설계의 units 에 있는 역할을 바꾼다")
    p.add_argument("--beat", action="append", default=[], metavar="fit|N=x배|N=ms,ms,…",
                   help="폭탄 박자 (N 대신 all). fit 은 바꾼 조종 유닛에 맞춰 스테이지마다 다시 잡는다")
    p.add_argument("--lives", metavar="N,N,…|N|endless", help="1명일 때부터 차례로 여분 목숨. 하나만 적으면 몇 명이 하든 같다(인원 보정 끔)")
    p.add_argument("--level", choices=play.LEVELS, help="난이도. 그 난이도에 맞는지만 본다")
    p.add_argument("--party", type=int, metavar="N", help="난이도를 맞출 사람 수")
    p.add_argument("--rule", action="append", default=[], metavar="이름=값", help="설계의 rules 를 바꾼다. 예) advance=all, win=first")
    p.add_argument("--against", action="append", default=[], metavar="설계", help="먼저 만든 맵의 설계. 이것과 닮아도 거절한다")
    p.add_argument("--players", type=int, metavar="N", help="최대 사람 수 (1~6)")
    p.add_argument("--extra-triggers", action="append", default=[], metavar="파일",
                   help="골격 트리거 뒤에 붙일 트리거 글. {players} {bombs} {runner} 를 쓸 수 있다")
    p.add_argument("--extra-objects", metavar="파일", help="더 놓을 로케이션과 유닛 JSON (자리는 타일 단위)")
    p.add_argument("--options", metavar="파일", help='설계에 얹을 선택 항목 JSON. {"options": {...}} 만 담는다 (NOTES.md "선택 항목")')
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
        d = Design.load(a.design)
        if a.options:
            piece = json.loads(Path(a.options).read_text(encoding="utf-8"))
            if set(piece) != {"options"} or "options" in d.raw:
                raise ValueError("--options 파일에는 options 칸 하나만 적고, 설계에 이미 options 가 있으면 한쪽에만 적으세요")
            d = d.changed(**piece)
        d = change(d, a)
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
