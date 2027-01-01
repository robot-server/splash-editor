#!/usr/bin/env python3
"""설계 파일을 받아 좀비 도시를 뚫고 나가는 맵을 만든다. 정해진 맵은 없다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py                                    # 무엇을 정해야 하는지
    python3 recipe.py --fields | --kinds | --shapes | --tilesets | --units
    python3 recipe.py --design my.json --check           # 맵을 남기지 않고 형식, 지형, 난이도를 잰다
    python3 recipe.py --design my.json --look land.scx   # 난이도를 재지 않고 지형과 배치만 놓아 눈으로 본다
    python3 recipe.py --design my.json out.scx           # 모두 통과해야 맵이 나온다
    python3 recipe.py --design my.json --options 조각.json out.scx    # 선택 항목만 적은 파일을 얹는다
    python3 recipe.py --design my.json --unlike 앞맵.json out.scx     # 앞서 만든 맵과 닮지 않았는지도 본다

설계하는 순서와 기댈 자료는 NOTES.md 에 있다. examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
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
import cast  # noqa: E402
import fix_names  # noqa: E402
import form  # noqa: E402
import land  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import simulate  # noqa: E402
import spawn_spots  # noqa: E402
import unit_facts  # noqa: E402
from scmap import CliError  # noqa: E402

FRAMES = 15                                  # 생산 시간 한 칸은 1/15초


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다. groups 는 종류 → 까닭과 고칠 칸."""

    def __init__(self, groups: dict[str, list[str]]):
        self.groups = {k: v for k, v in groups.items() if v}
        self.faults = [f for v in self.groups.values() for f in v]
        super().__init__("이 설계로는 맵을 만들지 않습니다. 앞에 적힌 칸을 고치세요.\n" + "\n".join(
            f"[{k}] {len(v)}가지\n  - " + "\n  - ".join(v) for k, v in self.groups.items()))


# --- 글 ---

JOSA = {"은": ("은", "는"), "이": ("이", "가"), "을": ("을", "를"), "과": ("과", "와"), "으로": ("으로", "로")}


def josa(word: str, kind: str) -> str:
    last = next((c for c in reversed(word) if c.isalnum()), "")
    tail = (ord(last) - ord("가")) % 28 if "가" <= last <= "힣" else {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(last, 0)
    return JOSA[kind][0 if tail and not (kind == "으로" and tail == 8) else 1]


class Say:
    """설계에서 글을 꺼내 자리표를 채운다. {commander|이} 처럼 적으면 받침에 맞는 조사가 붙는다. 설계에 없는 글은 빈 글이다."""

    def __init__(self, d: dict):
        self.d, names = d, d["names"]
        self.base = {r: names.get(u, u) for r, u in d["units"].items()}
        self.base.update({f: names.get(u, u) for f, u in d["foes"].items()}, players=d["players"], count=len(d["sections"]), hero=names.get(d["heroes"][0]["unit"], ""))
        self.base.update({f"hero{i}": names.get(h["unit"], "") for i, h in enumerate(d["heroes"], 1)})
        self.base.update({k: d["death"][k] for k in ("bites", "returns", "lives") if k in d["death"]})
        if d["lose"]["below"]:
            self.base["below"] = d["lose"]["below"][1]

    def fill(self, text: str, table: dict, where: str) -> str:
        def one(m):
            key, _, tail = m[1].partition("|")
            tail, bare, _ = tail.partition("|")          # {이름|조사|} 는 조사만 낸다
            if key not in table or (tail and tail not in JOSA):
                raise ValueError(f"{where}: 모르는 자리표 {{{m[1]}}} 가 있습니다. 쓸 수 있는 것: {', '.join(sorted(table))}")
            return ("" if bare else str(table[key])) + (josa(str(table[key]), tail) if tail else "")
        # 이름에만 색을 입힌다. 이름 뒤의 조사는 기본색으로 둔다
        text = re.sub(r"([\x03\x04\x06\x07])\{([^{}|]+)\|([^{}]+)\}\x02", lambda m: f"{m[1]}{{{m[2]}}}\x02{{{m[2]}|{m[3]}|}}", text)
        return re.sub(r"\{([^{}]+)\}", one, text)

    def __call__(self, key: str, section: dict | None = None, **kw) -> str:
        d, table = self.d, dict(self.base, **kw)
        if section:
            if "seconds" in section:
                table["clock"] = f"{section['seconds'] // 60}:{section['seconds'] % 60:02d}"
            for k in ("guard", "cargo"):
                if k in section:
                    table[k] = d["names"].get(section[k]["unit"], "")
            table.update({f"boss{i or ''}": self.base[b["foe"]] for i, b in enumerate(section["bosses"])})
            table.update({f"target{i or ''}": d["names"].get(t[0], "") for i, t in enumerate(section["targets"])})
            table["title"] = section["text"]["title"]
            if key in form.SECTION_TEXT:
                return self.fill(section["text"].get(key, ""), table, f"sections[{section['id']}].text.{key}")
        head, *tail = key.split(" ")
        if head == "skill":
            s = d["skills"][int(tail[0])]
            return self.fill(s["text"], dict(table, name=s["name"], to=d["names"].get(s.get("to"), "")), f"skills[{tail[0]}].text")
        if head == "offer":
            return self.fill(d["offers"][tail[0]], table, f"offers.{tail[0]}")
        if head in ("ask", "way"):
            fork = next(f for f in d["options"]["forks"] if f["section"] == tail[0])
            text = fork["ask"] if head == "ask" else fork["ways"][tail[1]]["text"]
            return self.fill(text, dict(table, a=fork["ways"]["a"]["name"], b=fork["ways"]["b"]["name"]), f"options.forks[{tail[0]}] {key}")
        return self.fill(d["text"].get(key, ""), table, f"text.{key}")


def every_text(d) -> list[tuple[str, str]]:
    """플레이어가 보는 모든 글을 자리표를 채워 낸다."""
    say, out, on = Say(d), [], form.used(d)
    for key in d["text"]:
        if not on & set(form.TEXTS[key][1].split()):      # 이 설계에서는 안 나오는 글
            continue
        if key == "forces":
            out += [("text.forces", t) for t in d["text"]["forces"]]
        elif key == "briefing":
            out += [(f"text.briefing[{i}]", say.fill(t, say.base, f"text.briefing[{i}]")) for i, t in enumerate(d["text"]["briefing"])]
        else:
            out.append((f"text.{key}", say(key, n=3, found=1, need=3, who=1)))
    out += [(f"skills[{i}].text", say(f"skill {i}")) for i in range(len(d["skills"]))] + [(f"offers.{k}", say(f"offer {k}")) for k in d["offers"]]
    out += [(f"sections[{s['id']}].text.{k}", say(k, s)) for s in d["sections"] for k in s["text"]]
    out += [(f"options.forks[{f['section']}] {k}", say(k)) for f in d["options"]["forks"] for k in (f"ask {f['section']}", f"way {f['section']} a", f"way {f['section']} b")]
    return out + [("title", d["title"]), ("description", d["description"])] + [(f"names.{u}", t) for u, t in d["names"].items()]


def briefing(d: dict, say: Say) -> str:
    who, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{d["heroes"][0]["unit"]}", 0);\n']
    for i, line in enumerate(d["text"]["briefing"]):
        line = say.fill(line, say.base, f"text.briefing[{i}]")
        ms = 3000 + 90 * len(line)
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return rules.SEP.join([f'{who}\tMission Objectives("{rules.esc(say("objectives"))}");\n}}', who + "".join(body) + "}"])


# --- 자리 ---

def box(p, w, h=None):
    """p 를 가운데로 하는 타일 상자 (왼쪽, 위, 너비, 높이)."""
    h = h or w
    return p[0] + .5 - w / 2, p[1] + .5 - h / 2, w, h


def gate_spots(s, wall) -> list[tuple[float, float]]:
    """바리케이드 하나하나의 가운데(타일). 사이로 작은 유닛도 못 지나가게 겹쳐 세운다. 작은 건물은 몸 너비만큼 촘촘히 놓는다."""
    l, t, r, b = unit_stats()[wall]["body"]
    wide, high = min(2, (l + r) / 32), min(1.4, (t + b) / 32)
    (ax, ay), (bx, by) = s["gate"]
    n = max(1, (math.ceil if wide < 2 or high < 1.4 else round)(max(abs(bx - ax) / wide, abs(by - ay) / high)))
    return [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n + 1)]


def locations(d: dict) -> dict[str, tuple]:
    camp = d["camp"]
    out = {"start": box(camp["start"], 5, 4), "hq": box(camp["army"], 4, 3), "feet": box(camp["start"], 3)}
    for i in range(1, d["players"] + 1):
        out[f"me{i}"], out[f"near{i}"] = box(camp["start"], 2), box(camp["start"], 9, 7)
    if d["crew"] == "pick":
        out.update({f"pad{k}": box(p, 3, 2) for k, p in enumerate(d["pick"]["pads"])})
    out.update({f"item{k}": box(s["by"].get("item") or s["by"]["at"], 3, 2) for k, s in enumerate(d["skills"]) if "item" in s["by"] or "at" in s["by"]})
    cargo = next((s["cargo"]["at"] for s in d["sections"] if "at" in s.get("cargo", {})), None)
    if cargo:
        out["cargo"] = box(cargo, 10, 8)
    forks = {f["section"]: f for f in d["options"]["forks"]}
    for n, s in enumerate(d["sections"], 1):
        put = {"stop": box(s["stop"], 9, 7) if s["kind"] == "run" else box(s["stop"], 8, 6), "trip": box(s.get("trip") or s.get("cargo", {}).get("at") or s["stop"], 12, 10)}
        put.update({f"nest {k}": box(p, 4) for k, p in s["nests"].items()})
        for key, name, size in (("kits", "kit", (2, 2)), ("barrels", "barrel", tuple(d["barrel"]["blast"])), ("people", "people", (6, 5)), ("finds", "find", (3, 2))):
            thing = d["units"].get(name)
            if name in ("kit", "find") and thing and thing not in rules.LOOSE:      # 몸이 있는 것은 곁에만 서도 닿게 넓힌다
                l, t, r, b = unit_stats()[thing]["body"]
                size = (l + r) / 32 + 3, (t + b) / 32 + 3
            put.update({f"{name}{i}": box(p[:2], *size) for i, p in enumerate(s[key])})
        put.update({f"sleep{i}": box(p, 4) for i, (_f, _n, p) in enumerate(s["sleepers"])})
        put.update({f"target{i}": box(p[1:], 6, 5) for i, p in enumerate(s["targets"])})
        put.update({f"den{i}": box(b["at"], 4) for i, b in enumerate(s["bosses"])})
        if "guard" in s:
            put["guard"] = box(s["guard"]["at"], 7, 6)
        if "gate" in s:
            xs, ys = zip(*gate_spots(s, d["units"]["wall"]))
            put["gate"] = (min(xs) - 1.5, min(ys) - 1.5, max(xs) - min(xs) + 4, max(ys) - min(ys) + 4)
        for key, way in forks[s["id"]]["ways"].items() if s["id"] in forks else []:
            put[f"fork {key}"], put[f"via {key}"] = box(way["sign"], 3, 2), box(way["via"], 7, 6)
        out.update({f"s{n} {k}": v for k, v in put.items()})
    w, h = d["map"]["size"]
    clip = {}
    for k, (x, y, a, b) in out.items():
        x0, y0, x1, y1 = max(0, x), max(0, y), min(w, x + a), min(h, y + b)
        clip[k] = (x0, y0, max(.5, x1 - x0), max(.5, y1 - y0))
    return clip


def fixed_units(d: dict) -> list[tuple]:
    """처음부터 놓는 것: (유닛, 픽셀 x, 픽셀 y, 주인, 무적)."""
    u, out, own = d["units"], [], int(rules.props(d)[-1])      # 물건의 주인. 맞거나 쏠 수 있는 것은 중립(12)에 둔다

    def hold(name):
        return int(rules.keeper(d, name).split()[1])

    def put(name, p, owner, safe=False):
        out.append((name, round((p[0] + .5) * 32), round((p[1] + .5) * 32), owner, safe))
    x, y = d["camp"]["army"]
    ring = sorted(((dx * 1.5, dy * 1.5) for dx in range(-5, 6) for dy in range(-4, 5) if abs(dx) + abs(dy) > 1), key=lambda c: (c[0] ** 2 + c[1] ** 2 * 1.6, c))
    if "commander" in u:
        put(u["commander"], (x, y), 7)
    for name, (dx, dy) in zip([name for name, n in d["army"].items() for _ in range(n)], ring):
        put(name, (x + dx, y + dy), 7)
    if d["crew"] == "pick":                  # 비콘 뒤에 견본이 선다
        for hero, (px, py) in zip([h["unit"] for h in d["heroes"] if h["start"]], d["pick"]["pads"]):
            put(rules.MARKS["pick"], (px, py), own, True)
            put(hero, (px, py - 2), 12, True)
    for s in d["skills"]:
        if "item" in s["by"]:
            put(rules.MARKS["find"], s["by"]["item"], own, True)
            put(u["find"], s["by"]["item"], hold(u["find"]), True)
        elif "at" in s["by"]:
            put(rules.MARKS["offer"], s["by"]["at"], own, True)
            if s["kind"] == "unit":
                put(s["to"], (s["by"]["at"][0], s["by"]["at"][1] - 2), 12, True)
    for f in d["options"]["forks"]:
        for way in f["ways"].values():
            put(rules.MARKS["fork"], way["sign"], own, True)
    for s in d["sections"]:
        for key, role, who in (("kits", "kit", hold), ("barrels", "barrel", 12), ("vehicles", "vehicle", 12)):
            for p in s[key]:
                put(u[role], p, who if who == 12 else who(u[role]), who != 12)
        for p in s["finds"]:
            put(rules.MARKS["find"], p, own, True)
            put(u["find"], p, hold(u["find"]), True)
        for px, py, n, _unit in s["people"]:
            for i in range(min(n, 5)):
                put(u["civilian"], (px + (i % 3 - 1) * 1.1, py + (i // 3) * 1.2), 12)
        for name, px, py in s["targets"]:
            put(name, (px, py), 8, True)
        if "guard" in s:
            put(s["guard"]["unit"], s["guard"]["at"], 7, True)
        if "at" in s.get("cargo", {}):
            put(s["cargo"]["unit"], s["cargo"]["at"], 7, True)
        if "gate" in s:
            for p in gate_spots(s, u["wall"]):
                put(u["wall"], p, hold(u["wall"]), True)
    return out


# --- 만들기 ---

def sections_of(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        size = struct.unpack_from("<i", blob, at + 4)[0]
        out.append([blob[at:at + 4], bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def read_chk(cli):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "a.chk")
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            return sections_of(f.read())


def tables(cli, d, stats) -> None:
    """체력, 방어력, 피해를 적고 못 쓰는 버튼을 모두 없앤다."""
    parts = read_chk(cli)
    table = {bytes(k): v for k, v in parts}
    unix = table[b"UNIx"]
    for name, row in d["stats"].items():
        one = stats[name]
        for part in cast.bodies(stats, name):
            unix[part] = 0
            struct.pack_into("<I", unix, 228 + part * 4, row["hp"] * 256)
            struct.pack_into("<H", unix, 228 * 5 + part * 2, 0)
            unix[228 * 7 + part] = min(255, row.get("armor", one["armor"]))
            for at, key in ((8, "build_time"), (10, "minerals"), (12, "gas")):
                struct.pack_into("<H", unix, 228 * at + part * 2, one[key])
        if name in unit_facts.AMMO and "damage" in row:          # 피해는 탄 유닛의 무기에 든다. 그 유닛도 기본값을 꺼야 바뀐다
            own = stats[unit_facts.AMMO[name]]
            unix[own["id"]] = 0
            struct.pack_into("<I", unix, 228 + own["id"] * 4, own["hp"] * 256)
            struct.pack_into("<H", unix, 228 * 5 + own["id"] * 2, own["shields"])
            unix[228 * 7 + own["id"]] = own["armor"]
            for at, key in ((8, "build_time"), (10, "minerals"), (12, "gas")):
                struct.pack_into("<H", unix, 228 * at + own["id"] * 2, own[key])
        if "damage" in row:
            for gun in cast.guns(stats, name):
                struct.pack_into("<H", unix, 228 * 16 + gun * 2, row["damage"])
                struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, 0)
    n = d["players"]
    puni = table[b"PUNI"]
    for p in range(n):
        puni[p * 228:p * 228 + 228] = bytes(228)
        puni[228 * 13 + p * 228:228 * 13 + p * 228 + 228] = bytes(228)
    upgrades, techs = table[b"PUPx"], table[b"PTEx"]
    upgrades[:] = bytes(61 * 26) + bytes(61 * 12)
    techs[:] = bytes(len(techs))
    for t in cast.techs(d):                  # 연구가 끝난 채로 연다. 부대의 의무병도 치료해야 하니 7번도 연다
        for p in {*range(n), 6}:
            techs[p * 44 + t] = techs[528 + p * 44 + t] = 1
    with tempfile.TemporaryDirectory() as tmp:
        path, made = os.path.join(tmp, "b.chk"), os.path.join(tmp, "b.scx")
        with open(path, "wb") as f:
            for k, v in parts:
                f.write(bytes(k) + struct.pack("<i", len(v)) + v)
        cli.run("roundtrip", path, made)
        with open(made, "rb") as f, open(cli.path, "wb") as g:
            g.write(f.read())


def place(cli, units) -> None:
    """유닛을 한 번에 놓는다. 하나씩 놓으면 그때마다 맵을 열고 저장한다."""
    ids = {}
    for line in cli.run("unit", "types").splitlines():
        m = re.match(r"\s*(\d+)\s+(.+?)\s*$", line)
        if m:
            ids.setdefault(m[2], int(m[1]))
    parts = read_chk(cli)
    body = next(v for k, v in parts if bytes(k) == b"UNIT")
    serial = len(body) // 36
    for name, x, y, owner, safe in units:
        serial += 1
        state = 16 if safe else 0
        body += struct.pack("<IHHHHHHBBBBIHHII", serial, x, y, ids[name], 0, 16, 7, owner - 1, 100, 100, 100, 0, 0, state, 0, 0)
    with tempfile.TemporaryDirectory() as tmp:
        path, made = os.path.join(tmp, "c.chk"), os.path.join(tmp, "c.scx")
        with open(path, "wb") as f:
            for k, v in parts:
                f.write(bytes(k) + struct.pack("<i", len(v)) + v)
        cli.run("roundtrip", path, made)
        with open(made, "rb") as f, open(cli.path, "wb") as g:
            g.write(f.read())


def ground(path, d, where):
    """땅을 그리고 잰다. (맵, 폐건물 목록, 잰 거리, 못 노는 것, 알려 줄 것)"""
    w, h = d["map"]["size"]
    cli = scmap.new_map(path, w, h, d["map"]["tileset"], terrain=d["map"]["floor"], melee=False)
    land.paint(cli, d)
    fixed = fixed_units(d)
    keep = [(x - 1, y - 1, a + 2, b + 2) for k, (x, y, a, b) in where.items() if not re.search(r"trip|barrel|near|^s\d+ stop", k)]
    keep += [(x / 32 - 2, y / 32 - 2, 4, 4) for _n, x, y, *_ in fixed]
    ruins = land.ruins(cli, d, keep, unit_stats())
    land.decorate(cli, d, keep + [(x / 32 - a / 2 - 1, y / 32 - b / 2 - 1, a + 2, b + 2) for _n, x, y, a, b in ruins])
    faults, far, notes = land.check(cli, d, fixed, ruins, unit_stats())
    return cli, ruins, far, faults, notes


_STATS = None


def unit_stats() -> dict:
    global _STATS
    if _STATS is None:
        proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
        if proc.returncode:
            raise CliError(proc.stderr.decode("utf-8", "replace").strip())
        _STATS = {}
        for i, row in json.loads(proc.stdout).items():
            row["id"] = int(i)
            _STATS.setdefault(row["name"], row)
        _STATS["#"] = {r["id"]: r for r in list(_STATS.values())}
    return _STATS


def build(cli, d, stats, where, ruins, extra="", more=None) -> None:
    """땅이 그려진 맵에 유닛, 능력치, 트리거, 글을 넣는다."""
    draft, say, more, n = cli.path, Say(d), more or {}, d["players"]
    cli.set_map_name(d["title"], d["description"].replace("\n", "\r\n"))
    computers = [7, 8] if rules.helper(d) else [8]
    scmap.setup_usemap_players(cli, n, computers, "terran", "zerg")
    if rules.helper(d):                      # 부대는 처음부터 동맹이라야 첫 순간에 서로 안 때린다
        cli.edit("player", "set", draft, "7", "--race", "terran", "--force", "1")
    for i, name in enumerate(d["text"]["forces"], 1):
        cli.edit("force", "set", draft, str(i), "--name", name, "--random-allies", "on")     # 이름과 달리 "같은 세력은 동맹으로 시작" 이다
    extra_boxes = {q["name"]: (q["x"], q["y"], q["w"], q["h"]) for q in more.get("locations", [])}
    for name, (x, y, a, b) in {**where, **extra_boxes}.items():
        cli.edit("location", "add", draft, *(str(round(v * 32)) for v in (x, y, x + a, y + b)), "--name", name)
    cli.edit("unitdef", "sync-weapons", draft, cli.install)
    for unit, name in d["names"].items():
        cli.edit("unitdef", "set", draft, unit, "--name", name)
    tables(cli, d, stats)
    sx, sy = d["camp"]["start"]
    starts = [("Start Location", round((sx + .5) * 32), round((sy + .5) * 32), p, False) for p in [*range(1, n + 1), *computers]]
    place(cli, starts + fixed_units(d) + [(name, x, y, 12, True) for name, x, y, _a, _b in ruins]
          + [(q["unit"], round(q["x"] * 32), round(q["y"] * 32), q["owner"], bool(q.get("invincible"))) for q in more.get("units", [])])
    cli.apply_triggers(rules.Rules(d, say).build(extra))
    cli.apply_briefing(briefing(d, say))
    fix_names.apply(draft)
    if not cli.roundtrip():
        raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
    spawn_spots.nudge(draft)
    wrong = reread(cli, d, stats)
    if wrong:
        raise CliError("저장한 맵이 설계와 다릅니다:\n  - " + "\n  - ".join(wrong))


def reread(cli, d, stats) -> list[str]:
    """저장한 맵을 다시 읽어 설계의 수치와 견준다."""
    table, bad = {bytes(k): bytes(v) for k, v in read_chk(cli)}, []
    unix = table[b"UNIx"]
    for name, row in d["stats"].items():
        i = stats[name]["id"]
        got = {"hp": struct.unpack_from("<I", unix, 228 + i * 4)[0] // 256, "armor": unix[228 * 7 + i]}
        for gun in cast.guns(stats, name)[:1]:
            got["damage"] = struct.unpack_from("<H", unix, 228 * 16 + gun * 2)[0]
        if unix[i]:
            bad.append(f"stats.{name}: 게임 기본값을 쓰게 되어 있습니다")
        bad += [f"stats.{name}.{k}: 설계는 {v}, 맵은 {got.get(k)}" for k, v in row.items() if got.get(k) != v]
    placed = sorted((u["type_name"], int(u["x"]), int(u["y"]), u["owner"]) for u in cli.units())
    want = sorted((a, b, c, e) for a, b, c, e, _s in fixed_units(d))
    lost = [q for q in want if q not in placed]
    if lost:
        bad.append(f"놓은 유닛 {len(lost)}기가 맵에 없습니다: {lost[:3]}")
    return bad


# --- 명령줄 ---

def fields() -> str:
    head = ["| 칸 | 꼴 | 쓸 수 있는 값 | 필요 | 뜻 |", "|---|---|---|---|---|"]
    out = ["**맨 바깥**", "", *head, *form.table(form.TOP), "", "**기술 하나** (`skills`)", "", *head, *form.table(form.SKILL), "",
           "**구역 하나** (`sections`)", "", *head, *form.table(form.SECTION), "", "**갈림길 하나** (`options.forks`)", "", *head, *form.table(form.FORK),
           "", "**글** (`text`)", "", "| 칸 | 언제, 무엇 | 필요 |", "|---|---|---|",
           *(f"| `{k}` | {when} | {'꼭' if need == 'always' else ' 나 '.join(need.split()) + ' 를 쓸 때'} |" for k, (when, need) in form.TEXTS.items()),
           "", "**소리** (`sounds`, 빼도 됨). 게임 안의 소리 파일 경로를 적는다. 칸과 기본값: " + ", ".join(f"{k} `{v}`" for k, v in rules.SOUNDS.items()),
           "", "**일부러 벗어나기** (`bend`)", "", *(f"- `{k}`: {v}" for k, v in form.BENDS.items())]
    return "\n".join(out)


def guide() -> str:
    return "\n".join(["설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.",
                      "NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 하나를 쓰고 --design 으로 주세요.", "", "정할 것(자세한 꼴은 --fields):"]
                     + [f"  {k:14s} {v[3]}" for k, v in form.TOP.items() if "." not in k or k.split(".")[0] not in form.TOP])


def make(args) -> None:
    import balance
    import quality
    d = form.load(args.design)
    if args.options:
        piece = form.load(args.options)
        if set(piece) != {"options"} or "options" in d:
            raise ValueError("--options 파일에는 options 만 적고, 설계에는 options 가 없어야 합니다")
        d.update(piece)
    faults = form.check(d)
    if faults:
        raise Refused({"형식": faults})
    form.expand(d)
    stats = unit_stats()
    groups = {"구성": cast.judge(d, stats)}
    groups["구성"] += quality.design(d, stats, not groups["구성"])
    if not groups["구성"]:
        groups["글"] = quality.words(d)
    examples = os.path.join(HERE, "examples")
    for path in [os.path.join(examples, f) for f in sorted(os.listdir(examples)) if f.endswith(".json")] + args.unlike:
        other = form.load(path)
        if "sections" in other and os.path.realpath(path) != os.path.realpath(args.design):
            groups.setdefault("닮음", []).extend(quality.likeness(d, other, os.path.basename(path)))
    if "similar" in d["bend"]:
        groups.pop("닮음", None)
    extra = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            extra = f.read()
    more = form.load(args.extra_objects) if args.extra_objects else None
    try:
        where = locations(d)
    except KeyError as e:                    # 역할이 빠져 자리를 못 잡는다. 까닭은 구성에 있다
        raise Refused(groups) if groups["구성"] else e
    if len(where) + len((more or {}).get("locations", [])) > 254:
        groups["구성"].append(f"sections: 로케이션이 {len(where)}개입니다(254개까지). 떼가 나오는 곳이나 놓는 것을 줄이세요")
    target = args.look or args.out
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(target)) if target else None) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        far = None
        try:
            cli, ruins, far, groups["지형"], notes = ground(draft, d, where)
            d["notes"] += notes
            for key, path in d["sounds"].items():
                try:
                    cli.run("has-asset", cli.install, path)
                except CliError:
                    groups["구성"].append(f"sounds.{key}: 설치본에 {path} 가 없습니다. splash-cli has-asset 으로 있는 소리를 찾아 적으세요")
        except (KeyError, IndexError, CliError) as e:
            if not groups["구성"]:
                raise
            groups["지형"] = [f"구성이 틀려 땅을 재지 못했습니다({type(e).__name__} {e})"]
        if d["notes"]:
            print("[알림] 막지는 않습니다. 바란 대로인지 보세요\n  - " + "\n  - ".join(d["notes"]))
        if args.look and far is not None:
            place(cli, fixed_units(d) + [(name, x, y, 12, True) for name, x, y, _a, _b in ruins])
            cli.set_map_name("[쓰지 마세요] " + d["title"])
            os.replace(draft, args.look)
            print(f"지형과 배치만 놓았습니다(놀 수 없습니다): {args.look}")
            if any(groups.values()):
                raise Refused(groups)
            print("구성, 글, 지형은 통과했습니다. 난이도는 --check 로 재세요")
            return
        if not groups["구성"] and far is not None:
            table = balance.measure(d, stats, far, args.games)
            print(balance.report(d, table), flush=True)
            groups["난이도"], more_notes = balance.judge(d, table)
            if more_notes:
                print("[알림] 난이도\n  - " + "\n  - ".join(more_notes))
        if not groups["구성"] and not groups.get("글"):
            groups["진행"] = simulate.dead_end(d)
        failed = Refused(groups)
        if failed.faults:
            raise failed
        if args.check or not args.out:
            print("모두 통과했습니다")
            return
        if not args.out.lower().endswith(".scx"):
            raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
        build(cli, d, stats, where, ruins, extra, more)
        os.replace(draft, args.out)
    print(f"만들었습니다: {args.out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일(JSON). 꼭 있어야 한다")
    ap.add_argument("--options", metavar="조각.json", help="선택 항목(options)만 적은 파일. 설계에 얹는다")
    ap.add_argument("--check", action="store_true", help="맵을 남기지 않고 형식, 지형, 난이도를 잰다")
    ap.add_argument("--look", metavar="땅.scx", help="난이도를 재지 않고 지형과 배치만 놓은 맵을 남긴다")
    ap.add_argument("--unlike", action="append", default=[], metavar="설계.json", help="앞서 만든 설계. 이것과도 닮지 않았는지 본다")
    ap.add_argument("--games", type=int, default=60, help="난이도를 셀 때 방식마다 되풀이할 판 수")
    ap.add_argument("--extra-triggers", help="레시피 트리거에 얹을 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션과 유닛 (JSON)")
    for name, why in (("fields", "설계 파일의 칸"), ("kinds", "구역의 종류"), ("shapes", "땅 도형"), ("tilesets", "타일셋마다 바닥과 벽"), ("units", "역할마다 쓸 수 있는 유닛")):
        ap.add_argument("--" + name, action="store_true", help=why + "을 보여 준다")
    args = ap.parse_args(argv)
    try:
        for on, show in ((args.fields, fields), (args.kinds, cast.kinds), (args.shapes, lambda: land.__doc__), (args.tilesets, land.tilesets),
                         (args.units, lambda: cast.units(unit_stats()))):
            if on:
                print(show())
                return 0
        if not args.design:
            print(guide(), file=sys.stderr)
            return 2
        make(args)
    except (ValueError, OSError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
