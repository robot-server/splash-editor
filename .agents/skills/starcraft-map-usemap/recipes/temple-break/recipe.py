#!/usr/bin/env python3
"""부대를 골라 짜서 싸우고, 다 죽으면 다시 짜서 상대 팀의 건물을 부수는 맵(신뿌, 넥뿌)의 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --sketch out.scx            # 지형과 배치만. 모의를 안 돌려 빠르다
    python3 recipe.py --design 설계.json --against 먼저만든.json out.scx   # 먼저 만든 설계와 닮았는지도 본다
    python3 recipe.py --design 설계.json --extra-triggers 더.txt out.scx

여기에는 트리거를 만드는 기술과 놀이가 되는지 재는 검사만 있다. 지형, 부대, 이름, 글, 수치는 모두 설계에서 온다.
설계를 쓰는 순서와 칸은 NOTES.md 에 있다. 검사에 걸리면 맵을 내보내지 않고 고칠 칸을 모두 알려 준다.
"""
from __future__ import annotations

import argparse
import collections
import glob
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import balance  # noqa: E402
import design as form  # noqa: E402
import land  # noqa: E402
import rules  # noqa: E402
import world  # noqa: E402
from design import CASTS, WALKER_FIX, Bad, Refused, Seats, gun, labs, load, mixes, named_units, scmap, stats, upgrades, used_units  # noqa: E402

import fix_names  # noqa: E402
import spawn_spots  # noqa: E402

OWN_TECH = {10: [0], 20: [0], 19: [3], 23: [5], 25: [5], 9: [6, 7], 22: [2, 6, 7], 28: [8], 29: [8], 102: [8], 34: [34], 103: [11], 52: [11, 14, 15, 16], 53: [11], 54: [11],
            45: [12, 13, 17, 18], 49: [12, 13, 17, 18], 46: [14, 15, 16], 51: [16, 17, 19], 104: [16], 79: [19, 20], 87: [19, 20], 86: [21, 22], 98: [25]}
# 연구해야 쓰는 기술 {기술: 유닛들}. 부대에 있으면 연구된 채로 연다. 겐세이가 되는 합체(27, 31)와 버로우(러커만)는 뺀다
TECH = {0: (0, 32), 1: (1,), 3: (2,), 5: (5,), 7: (9,), 2: (9,), 8: (12,), 9: (8,), 10: (1,), 13: (45,), 17: (45,), 15: (46,), 16: (46,), 19: (67,), 20: (67,), 21: (71,), 22: (71,),
        24: (34,), 30: (34,), 25: (60,), 11: (103,)}
FREE_LEVEL = 3                   # 2, 3단계 요구 건물에 걸리지 않게 3단계에서 시작한다


# --------------------------------------------------------------- CHK 고치기

def read_chk(cli):
    path = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            raw = bytearray(f.read())
    finally:
        if os.path.exists(path):
            os.unlink(path)
    body, at = {}, 0
    while at + 8 <= len(raw):
        body[raw[at:at + 4].decode("latin1")] = at + 8, struct.unpack_from("<I", raw, at + 4)[0]
        at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
    return raw, body


def write_chk(cli, raw):
    chk, packed = cli.path + ".chk", cli.path + ".new.scx"
    try:
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for p in (chk, packed):
            if os.path.exists(p):
                os.unlink(p)


def body_specs(d):
    """유닛 이름 → 맵에 적을 {hp, shields, armor, damage?, name?, ore, gas, time}. 값이 드는 버튼은 업그레이드뿐이라 유닛 값은 0 이다."""
    s, out = stats(), {}

    def put(u, name=None, **more):
        v, one = s[u], (d.get("stats") or {}).get(u, {})
        out[u] = {"hp": max(1, v["hp"]), "shields": v["shields"], "armor": v["armor"], "time": 1, **one, **more, "name": name or d["names"].get(u)}
    for u in named_units(d):
        put(u)
    for a, b in WALKER_FIX.items():
        if a in out:                                                           # 시즈 모드는 다른 유닛 번호다. 능력치를 따로 넣어야 한다
            one = (d.get("stats") or {}).get(a, {})
            put(b, **{k: v for k, v in one.items() if k != "damage"}, **({"damage": round(one["damage"] * 7 / 3)} if "damage" in one else {}))
    for f in [d["break"]["core"], *(d["break"].get("fronts") or {}).values()]:
        put(f["unit"], **{k: f[k] for k in ("hp", "shields", "armor", "damage") if k in f})
    for g, n in land.gas_labels(d).items():
        put(s["_by_id"][n]["name"], f"가스 {g}")
    if any("Reaver" in u for u in out):
        put("Protoss Scarab", "스캐럽")
    if "Protoss Pylon" not in out and any(u in form.POWERED for u in out):
        put("Protoss Pylon", d["names"].get("Protoss Pylon", "파일런"))
    return out


def patch(cli, d):
    """무기 피해, 생산, 업그레이드, 기술을 한 번에 고친다. 모두 막고 이 맵이 쓰는 것만 연다."""
    s, up = stats(), d["upgrade"]
    raw, body = read_chk(cli)

    def fill(name, at, size, v):
        a = body[name][0] + at
        raw[a:a + size] = bytes([v]) * size
    word = lambda name, at, v: struct.pack_into("<H", raw, body[name][0] + at, v)
    for u, one in body_specs(d).items():
        if "damage" in one:
            for air in (False, True):
                g = gun(u, air, u in WALKER_FIX.values())
                if g:
                    word("UNIx", 228 * 16 + 2 * g[6], one["damage"])
    ids = {s[u]["id"] for u in used_units(d)}
    fill("PUNI", 0, 13 * 228, 0)
    fill("PUNI", 13 * 228, 12 * 228, 1)
    for parent, child in ((72, 73), (83, 85)):                                  # 인터셉터와 스캐럽은 채울 수 있어야 한다
        if parent in ids:
            fill("PUNI", 12 * 228 + child, 1, 1)
    fill("PUPx", 0, 24 * 61, 0)
    fill("PUPx", 24 * 61, 16, 0)
    fill("PUPx", 24 * 61 + 16, 45, 1)
    fill("PUPx", 25 * 61, 16, 0)
    fill("PUPx", 25 * 61 + 16, 45, 1)                                           # 속도, 사거리 업그레이드는 다 된 채로 시작한다
    fill("PUPx", 26 * 61, 12 * 61, 1)
    for n in upgrades(d):
        fill("PUPx", 24 * 61 + n, 1, FREE_LEVEL + up["levels"])
        fill("PUPx", 25 * 61 + n, 1, FREE_LEVEL)
        fill("UPGx", n, 1, 0)
        # 게임은 이미 세 번 오른 값에서 받는다. 첫 값이 ore 가 되게 뺀다
        for k, v in enumerate((max(0, up["ore"] - FREE_LEVEL * up["step"]), up["step"], 0, 0, 30, 0)):
            word("UPGx", 62 + k * 122 + 2 * n, v)
    fill("PTEx", 0, 26 * 44, 0)
    fill("PTEx", 26 * 44, 12 * 44, 1)
    for t in {t for u in ids for t in OWN_TECH.get(u, [])} | {t for t, who in TECH.items() if ids & set(who)}:
        fill("PTEx", 24 * 44 + t, 2 - 1, 1)
        fill("PTEx", 25 * 44 + t, 1, 1)
    write_chk(cli, raw)


def put_units(cli, rows):
    """유닛을 한 번에 놓는다: (이름이나 번호, 타일 x, y, 주인, 무적). 하나씩 명령을 부르면 몇 분이 걸린다."""
    raw, body = read_chk(cli)
    s, out = stats(), bytearray()
    w, h = struct.unpack_from("<HH", raw, body["DIM "][0])
    for i, (u, x, y, own, safe) in enumerate(rows, 1):
        v = s["_by_id"][u] if isinstance(u, int) else s[u]
        px, py = round(x * 32), round(y * 32)
        if not (0 <= px < w * 32 and 0 <= py < h * 32):
            raise ValueError(f"맵 밖에 놓으려 했습니다: {v['name']} ({x:.0f}, {y:.0f})")
        state = 16 if safe else 0
        out += struct.pack("<IHHHHHHBBBBIHHII", i, px, py, v["id"], 0, 16, 1 | 2 | (4 if v["shields"] else 0) | 8, own - 1, 100, 100 if v["shields"] else 0, 100, 0, 0, state, 0, 0)
    at, size = body["UNIT"]
    raw[at - 4:at + size] = struct.pack("<I", len(out)) + out
    write_chk(cli, raw)


# ------------------------------------------------------------------ 배치

def middle(u, x, y):
    """건물을 타일 격자에 맞춘 가운데 자리."""
    v = stats()[u]
    return tuple(math.floor(c) + n % 2 / 2 for c, n in ((x, v["place_w"]), (y, v["place_h"])))


def layout(d, lobby):
    """놓을 것 모두: (유닛, x, y, 주인 1~12, 무적)."""
    seats, rows, pads = Seats(d), [], d["crew"]["pads"]
    fronts, need, labels = d["break"].get("fronts") or {}, d["break"].get("need", 0), land.gas_labels(d)
    where = land.places(d)
    for t, f, _, (x, y) in land.targets(d):
        unit = (fronts[f] if f else d["break"]["core"])["unit"]
        own = seats.owner[t]
        rows.append((unit, *middle(unit, x, y), own, bool(not f and fronts and need)))
        if unit == "Protoss Photon Cannon":
            rows.append(("Protoss Pylon", *middle("Protoss Pylon", x, y - 2), own, True))
    for t, p in enumerate(where):
        own = seats.owner[t]
        rows.append((pads["scrap"], *p["scrap"], 12, False))
        if "altar" in p and d.get("merges"):
            rows.append((pads["altar"], *p["altar"], 12, False))
        for u in d.get("team_units") or []:
            spot = land.image(d, t, u["at"])
            rows.append((u["unit"], *(middle(u["unit"], *spot) if stats()[u["unit"]]["flags"] & 1 else spot), own, u["invincible"]))
    everyone = seats.people + seats.bots
    for n in everyone:
        x, y = where[seats.team[n]]["home"]
        mates = [q for q in everyone if seats.team[q] == seats.team[n]]
        i = mates.index(n)
        rows.append(("Start Location", x + (i % 3 - 1) * 2, y + (i // 3 - .5) * 2, n, False))
    for b in d.get("bounty") or []:
        rows.append((b["unit"], *b["at"], 12, False))

    cloaked = []

    def show(units, left, top):
        for u, a, b in land.group_size(units)[1]:
            rows.append((u, left + a, top + b, 12, True))
            if stats()[u]["permanent_cloak"]:
                cloaked.append((left + 2.5, top + 1.5))
    if lobby.styles:
        for x, (a, b, c, e) in zip(d["styles"], lobby.styles.pads):
            rows.append((pads["hall"], a, b, 12, False))
            show({x["show"]: 1}, c, e)
    for h, room in lobby.halls.items():
        for pad, (a, b, c, e) in zip(d["halls"][h]["pads"], room.pads):
            rows.append((pads["hall"], a, b, 12, False))
            show(pad["gives"].get("units") or {pad["show"]: 1}, c, e)
    for r, room in lobby.rooms.items():
        for q, (a, b, c, e) in zip(d["rooms"][r], room.pads):
            sq = d["squads"][q]
            rows.append((pads["squad"], a, b, 12, False))
            show(sq["units"] if "units" in sq else {next(iter(u)): 1 for _, u in sq["any"]}, c, e)
            if sq["gas"]:
                rows.append((labels[sq["gas"]], a + 2.2, b + .3, 12, False))
    # 숨는 유닛의 견본이 보이게 팀마다 디텍터를 하나 띄운다. 중립 것은 사람 눈에 안 보인다
    for x, y in dict.fromkeys(cloaked):
        for t in range(len(d["teams"])):
            rows.append(("Protoss Observer", x + t * .4, y, seats.owner[t], True))
    if lobby.yard:
        x0, y0, _, _ = lobby.yard.box
        for i, n in enumerate(seats.people):
            for k, u in enumerate(lobby.items):
                rows.append((u, *middle(u, x0 + k % lobby.per * 5 + 3, y0 + (i * lobby.lines + k // lobby.per) * 4 + 2), n, True))
    # 고르는 방만 처음부터 보이게 한다. 나머지는 가 봐야 보인다
    for room in [lobby.styles, *lobby.halls.values(), *lobby.rooms.values()]:
        if room:
            x, y, w, h = room.box
            cols = max(1, round(w / 18))
            for n in seats.people:
                rows += [("Map Revealer", x + w * (k + .5) / cols, y + h / 2, n, False) for k in range(cols)]
    return rows


# --------------------------------------------------------------- 예시와 닮았나

def print_of(d):
    """설계에서 닮음을 견줄 것들."""
    texts = {re.sub(r"[\s\x00-\x1f]", "", x) for v in d["text"].values() for x in (v if isinstance(v, list) else [v]) if len(x) > 12}
    squads = {json.dumps([sorted(u.items()) for _, u in mixes(q)], sort_keys=True) for q in d["squads"].values()}
    x0, y0, w, h = d["land"]["field"]
    grid = set()
    for op in d["land"]["paint"]:
        for j in range(24):
            for i in range(24):
                if land.covers(d, op, x0 + (i + .5) * w / 24, y0 + (j + .5) * h / 24):
                    grid.add((i, j, op["shape"] == "wall" or op.get("terrain") in (land.VOID, d["land"]["base"])))
    flow = (len(d["teams"]), len(d["styles"]), len(d["styles"][0]["rooms"]), d["break"].get("need", 0), bool(d.get("gas")), bool(d.get("merges")), any(f["outpost"] for f in (d["break"].get("fronts") or {}).values()),
            tuple(sorted(k for hall in d["halls"].values() for p in hall["pads"] for k in p["gives"])))
    return texts, squads, grid, flow


def alike(d, paths, bad):
    if "alike" in (d.get("allow") or {}):
        return
    mine = print_of(d)
    for path in paths:
        other = load(path)
        if other == d:
            continue
        if form.check(other):
            continue
        yours, name = print_of(other), os.path.basename(path)
        for i, (what, at, most) in enumerate((("글", "text", .2), ("부대", "squads", .5))):
            share = len(mine[i] & yours[i]) / max(1, len(mine[i]))
            bad.need(share <= most, at, f"{name} 과 {what} {share:.0%} 가 같습니다 ({most:.0%} 까지). 이 컨셉에 맞게 새로 쓰세요")
        best = 0
        for turn in range(4):
            for flip in (False, True):
                turned = set()
                for i, j, k in yours[2]:
                    for _ in range(turn):
                        i, j = 23 - j, i
                    turned.add((23 - i if flip else i, j, k))
                best = max(best, len(mine[2] & turned) / max(1, len(mine[2] | turned)))
        bad.need(best <= .8 or not mine[2], "land.paint", f"{name} 과 지형이 {best:.0%} 겹칩니다 (80% 까지). 뒤집거나 돌린 것도 같은 것으로 봅니다")
        bad.need(mine[3] != yours[3], "break", f"{name} 과 팀 수, 고르는 법, 크는 법, 부수는 차례가 모두 같습니다. 하나는 바꾸세요")


# ------------------------------------------------------------------ 조립

def ground_of(cli, d, lobby, bad):
    """지형을 그리고 길을 잰다. 장식을 놓는 명령이 느려서, 같은 설계의 지형은 임시 폴더에 두었다가 다시 쓴다."""
    parts = [d["land"], d["teams"], d["break"], d["rooms"], d["styles"], {h: len(x["pads"]) for h, x in d["halls"].items()}, labs(d)]
    code = "".join(open(os.path.join(HERE, f), encoding="utf-8").read() for f in ("land.py",))
    kept = os.path.join(tempfile.gettempdir(), "temple-break-" + hashlib.sha1((json.dumps(parts, sort_keys=True) + code).encode()).hexdigest()[:20] + ".scx")
    if os.path.exists(kept):
        shutil.copyfile(kept, cli.path)
        ground = land.Ground(cli, d)
        return ground, ground.check(bad)
    painter = land.Painter(cli, d)
    painter.faults(bad)
    if bad:
        return None
    painter.paint(lobby)
    painter.lay_tiles(lobby)
    ground = land.Ground(cli, d)
    got = ground.check(bad)
    if bad:
        return None
    if d["land"]["doodads"]:
        land.decorate(cli, d, ground)
        ground = land.Ground(cli, d)
        got = ground.check(bad)
    if not bad:
        shutil.copyfile(cli.path, kept + f".{os.getpid()}")
        os.replace(kept + f".{os.getpid()}", kept)
    return ground, got


def new(path, d):
    land_ = d["land"]
    return scmap.new_map(path, *land_["size"], land_["tileset"], terrain=land_["base"], melee=False)


def sketch(d, out=None):
    """지형만 그려 모의에 쓸 길을 얻는다."""
    bad = form.check(d)
    if bad:
        raise Refused(bad)
    lobby = land.Lobby(d)
    with tempfile.TemporaryDirectory() as tmp:
        ground = ground_of(new(os.path.join(tmp, "a.scx"), d), d, lobby, bad)
        if bad:
            raise Refused(bad)
    return world.Maze(ground[0]), lobby


def checks_lobby(d, lobby, bad):
    for name, w, h in lobby.lost:
        bad.need(False, "land.lobby", f"{name} 방({w}x{h}칸)이 들어갈 데가 없습니다. land.lobby 를 넓히거나 방의 비콘을 줄이세요")
    x, y, w, h = d["land"]["field"]
    for i, (a, b, c, e) in enumerate(d["land"]["lobby"]):
        W, H = d["land"]["size"]
        bad.need(a >= 0 and b >= 0 and a + c <= W and b + e <= H, f"land.lobby[{i}]", "맵을 벗어납니다")
        bad.need(a % 2 == 0, f"land.lobby[{i}]", "왼쪽 끝은 짝수여야 바닥 그림이 이어집니다")
        bad.need(a >= x + w or a + c <= x or b >= y + h or b + e <= y, f"land.lobby[{i}]", "싸움터(land.field)와 겹칩니다")


def build(out, d, *, games=8, only_sketch=False, keep=False, against=(), extra=""):
    if not out.lower().endswith(".scx"):
        raise ValueError("출력은 .scx 여야 합니다")
    bad, look = form.check(d), []
    if bad:
        raise Refused(bad)
    lobby = land.Lobby(d)
    checks_lobby(d, lobby, bad)
    alike(d, [*sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))), *against], bad)
    for who in sorted(set(re.findall(r'Set Deaths\(\s*"?(Player (?:9|1[0-2]))\b', extra))):
        bad.need(False, "--extra-triggers", f"게임은 {who} 의 Set Deaths 를 무시합니다. Player 1~8 의 안 쓰는 칸에 적으세요")
    tmp = out + ".part.scx"
    try:
        cli = new(tmp, d)
        got = ground_of(cli, d, lobby, bad)
        if bad:
            raise Refused(bad)
        ground, far = got
        lines, table = ["적의 마지막 건물까지 " + ", ".join(f"{v:.0f}" for v in far["core"]) + "칸"], None
        if not only_sketch:
            more, table = balance.judge(d, world.Maze(ground), lobby, bad, look, games)
            lines += more
            if bad:
                raise Refused(bad)
        dress(cli, d, lobby, table, extra)
        bad = check_saved(cli, d, lobby)
        if bad:
            raise Refused(bad)
        os.replace(tmp, out)
        return lines, look
    except Refused:
        if keep and os.path.exists(tmp):
            os.replace(tmp, out[:-4] + "-거절됨-쓰지마세요.scx")
        raise
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def dress(cli, d, lobby, table, extra):
    """이름, 자리, 능력치, 배치, 트리거를 넣는다."""
    seats, tmp = Seats(d), cli.path
    cli.set_map_name(d["title"], d["about"])
    for n in range(1, 9):
        if n in seats.team:
            cli.edit("player", "set", tmp, str(n), "--race", "terran" if n in seats.people else "zerg", "--slot", "open" if n in seats.people else "computer", "--force", str(seats.team[n] + 1))
        else:
            cli.edit("player", "set", tmp, str(n), "--race", "inactive", "--slot", "inactive")
    for t, one in enumerate(d["teams"], 1):
        cli.edit("force", "set", tmp, str(t), "--name", one["name"], "--random-allies", "on", "--allied-victory", "on", "--shared-vision", "on", "--randomize-start", "off")
    for name, spot in land.spots(d, lobby).items():
        cli.edit("location", "add", tmp, *(str(round(v * 32)) for v in land.edges(d, spot)), "--name", name)
    s = stats()
    for u, one in body_specs(d).items():
        cli.edit("unitdef", "set", tmp, str(s[u]["id"]), "--default", "off", "--hp", str(one["hp"]), "--shields", str(one["shields"]), "--armor", str(one["armor"]),
                 "--minerals", "0", "--gas", "0", "--build-time", str(one["time"]), *(["--name", one["name"]] if one["name"] else []))
    cli.edit("unitdef", "sync-weapons", tmp, cli.install)
    patch(cli, d)
    for n, args in rules.PRESETS.items():
        cli.edit("preset", "set", tmp, str(n - 1), "--clear", *args)
    put_units(cli, layout(d, lobby))
    text = rules.Rules(d, lobby, table).text()
    cli.apply_triggers(text + (scmap.TRIGGER_SEP + extra.strip() if extra.strip() else ""))
    cli.apply_briefing(rules.briefing(d))
    if hasattr(spawn_spots, "nudge"):
        spawn_spots.nudge(tmp)
    fix_names.apply(tmp)


def check_saved(cli, d, lobby):
    """저장한 맵을 다시 읽어 설계와 견준다."""
    bad, (raw, body) = Bad(), read_chk(cli)
    s, at = stats(), body["UNIx"][0]
    for u, one in body_specs(d).items():
        i = s[u]["id"]
        hp, sh = struct.unpack_from("<I", raw, at + 228 + 4 * i)[0] / 256, struct.unpack_from("<H", raw, at + 228 * 5 + 2 * i)[0]
        bad.need(raw[at + i] == 0 and hp == one["hp"] and sh == one["shields"] and raw[at + 228 * 7 + i] == one["armor"], f"stats.{u}", f"맵에는 체력 {hp:.0f}, 실드 {sh} 로 적혔습니다")
        if "damage" in one and gun(u, False, u in WALKER_FIX.values()):
            g = gun(u, False, u in WALKER_FIX.values())
            wrote = struct.unpack_from("<H", raw, at + 228 * 16 + 2 * g[6])[0]
            bad.need(wrote == one["damage"], f"stats.{u}.damage", f"맵에는 {wrote} 입니다. 같은 무기를 쓰는 다른 유닛이 덮었습니다")
    want = collections.Counter(s[u]["id"] if isinstance(u, str) else u for u, *_ in layout(d, lobby))
    here = collections.Counter(struct.unpack_from("<H", raw, o + 8)[0] for o in range(body["UNIT"][0], sum(body["UNIT"]), 36))
    bad.need(want == here, "배치", f"놓은 것과 맵에 있는 것이 다릅니다: {dict((want - here) + (here - want))}")
    return bad


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다. NOTES.md 의 "새 맵을 설계하는 순서" 를 따라 설계를 쓰세요. 정할 것:
  concept, dilemmas   컨셉 한 문장과 플레이어가 계속 하는 고민 두세 가지
  land                맵 크기, 타일셋, 싸움터의 길과 벽, 1팀 자리(다른 팀은 저절로 돌려 놓는다), 고르는 방이 들어갈 자리
  teams, fill         팀 수와 자리, 컴퓨터가 빈자리만 채우는지 늘 함께 싸우는지
  break               먼저 부술 건물(없음, 앞 신전, 전진기지, 문지기)과 마지막 건물
  squads, rooms       비콘마다 나오는 부대와 그것을 놓을 방
  styles              처음에 고르는 것(경기 방식, 종족). 하나면 고르지 않는다
  start, late, gas, halls, levels, merges, upgrade   물량, 가스, 점수로 크는 법, 합치기, 업그레이드
  computer            컴퓨터의 난이도와 버릇
  names, text         모든 이름과 글
빠진 칸이 있으면 무엇을 정해야 하는지 하나씩 알려 줍니다. examples/ 는 적는 법을 보는 곳이지 기본값이 아닙니다."""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?")
    ap.add_argument("--design")
    ap.add_argument("--games", type=int, default=8, help="난이도를 재는 판 수")
    ap.add_argument("--sketch", action="store_true", help="모의 없이 지형과 배치만 본다. 나온 맵은 쓰지 않는다")
    ap.add_argument("--keep", action="store_true", help="거절돼도 지형을 볼 맵을 '-거절됨-쓰지마세요' 이름으로 남긴다")
    ap.add_argument("--against", action="append", default=[], metavar="JSON", help="닮았는지 견줄 먼저 만든 설계")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="TXT")
    a = ap.parse_args(argv)
    if not a.design or not a.out:
        print(GUIDE, file=sys.stderr)
        return 2
    extra = ""
    for p in a.extra_triggers:
        with open(p, encoding="utf-8") as f:
            extra += f.read() + "\n"
    try:
        lines, look = build(a.out, load(a.design), games=a.games, only_sketch=a.sketch, keep=a.keep, against=a.against, extra=extra)
    except (OSError, ValueError, scmap.CliError) as e:
        print(f"맵을 내보내지 않았습니다. {e}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {a.out}" + (" (모의를 안 돌린 밑그림입니다. 쓰지 마세요)" if a.sketch else ""))
    for x in lines:
        print("  " + x)
    for x in look:
        print("  볼 것: " + x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
