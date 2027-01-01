#!/usr/bin/env python3
"""복권을 긁어 나온 것으로 단계마다 오는 적과 싸우는 컨트롤 맵을 설계 파일에서 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my.json --quick          # 값·글·지형만 본다
    python3 recipe.py --design my.json --check          # 난이도까지 잰다
    python3 recipe.py --design my.json out.scx          # 재고, 통과하면 만든다

여기 있는 것은 뼈대다: 복권을 긁는다, 이번 적과 다음 적을 미리 본다, 안 쓴 복권은 남는다. 구도, 적이 오는 방식, 단계의 목표, 유닛이 남는지,
목숨, 돈과 가게, 난이도와 길이, 글과 소리는 모두 설계 파일에서 온다. 설계하는 순서는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys

import balance
import design as plan
import fight
import land
import rules
import scmap
from scmap import CliError

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.join(HERE, "..", "..", "scripts"))
import fix_names  # noqa: E402
import spawn_spots  # noqa: E402

ORDER = """\
설계 파일을 --design 으로 주세요. 정해진 맵은 없습니다. 이 차례로 정합니다 (자세한 것은 NOTES.md).
  1. concept, dilemmas, difficulty   어떤 상황이고 무엇을 고민하며, 몇 명이 얼마나 어렵게 하는가
  안 적은 칸은 배운 맵의 방식이 나온다: 함께 싸우고, 유닛은 단계마다 사라지고, 준비되면 직접 시작한다.
  2. rules               함께 싸우나 저마다 싸우나, 유닛이 다음 단계로 가나, 목숨은 몇 개인가
  3. pool, blank         복권에서 무엇이 얼마나 나오는가. 일꾼(프로브, SCV, 드론)이 있으면 미네랄로 건물을 짓는다
  4. stages              단계마다 어떤 적이 어디서 어떻게 오고, 무엇을 하면 끝나는가. balance.py --fit 이 수를 맞춘다
  5. tickets 와 bonus, pay   복권과 돈. shop(복권 가게)과 upgrades(공·방업)는 사용자가 바랄 때만
  6. map, places         싸움터, 복권방, 포지가 설 마당. 붓이나 네모 타일
  7. text, sounds        화면에 나오는 글과 소리 전부
examples/ 의 설계는 보고 배우는 것이지 고쳐 쓰는 바탕이 아닙니다."""


# --- 얹기 ---

def parse_extra(triggers=(), locations=(), units=()) -> dict:
    """명령줄 값을 build 가 받는 꼴로 바꾼다."""
    out = {"triggers": [], "locations": [], "units": []}
    for path in triggers:
        with open(path, encoding="utf-8") as f:
            out["triggers"].append(f.read().strip())
    for text in locations:
        m = re.fullmatch(r"(.+)=(\d+),(\d+),(\d+),(\d+)", text)
        if not m:
            raise ValueError(f"--extra-location 은 이름=x,y,너비,높이 (타일) 꼴입니다: {text}")
        x, y, w, h = map(int, m.groups()[1:])
        out["locations"].append((m[1], (x, y, x + w, y + h)))
    for text in units:
        m = re.fullmatch(r"(.+)@(\d+),(\d+),(\d+)", text)
        if not m:
            raise ValueError(f"--extra-unit 은 유닛@x,y,주인번호 (타일) 꼴입니다: {text}")
        out["units"].append((m[1], *map(int, m.groups()[1:])))
    return out


def fill_extra(text: str, d: dict, free: list[str]) -> str:
    """얹는 트리거 글의 {{이름}} 을 이 맵의 값으로 바꾼다."""
    r = rules.Rules(d, {}, 0)
    known = {k: rules.cell(k) for k in rules.SHARED} | {
        "people": ",".join(f'"{p}"' for p in r.people), "system": f'"{rules.BOSS}"', **d["units"], "last_stage": len(d["stages"]),
        **{k: getattr(rules, k) for k in ("OPEN", "PREP", "FIGHT", "NEXT", "WON", "LOST")},
        **{f"free{i}": u for i, u in enumerate(free, 1)}}

    def swap(m):
        if m[1] not in known:
            raise ValueError(f"얹는 트리거에 모르는 자리표가 있습니다: {m[0]}. 쓸 수 있는 것: {', '.join(known)}")
        return str(known[m[1]])
    return re.sub(r"\{\{([^{}]+)\}\}", swap, text)


# --- 맵 조립 ---

def px(v) -> str:
    return str(round(v * 32))


def opened(d: dict) -> tuple[set, dict]:
    """사람 쪽에 여는 것: (처음부터 끝난 기술, 업그레이드 번호 → (시작, 끝)). 잠근 것은 뺀다."""
    f, techs, ups = fight.facts(), set(), {}
    no_up, no_tech = plan.locked(d)
    for p in plan.fighters(d):
        techs |= set(f[p["unit"]].get("tech", ())) - no_tech
        ups.update({u: (1, 1) for u in f[p["unit"]].get("up", ()) if u not in no_up})
    ups.update({u: (plan.starts(d)[u], top) for u, (_, _, top) in plan.lines(d).items()})
    return techs, ups


def learned(d: dict) -> set[int]:
    """적에게 열어 줄 기술. 마법을 쓰는 적과 버로우하는 러커만 받는다."""
    f = fight.facts()
    return {t for s in range(len(d["stages"])) for u in plan.foes_of(d, s) if isinstance(f[u].get("foe"), str) for t in f[u].get("tech", ())}


def values(d: dict) -> dict[str, dict]:
    """맵에 적을 능력치와 값: 설계의 stats 와, 일꾼이 짓는 건물의 값과 시간."""
    return {**(d.get("stats") or {}), **{u: {"minerals": n, "gas": 0, "build_time": 15} for u, n in plan.made(d).items()}}


def used(d: dict) -> list[str]:
    """싸우는 유닛 모두(적과 내 것)."""
    return list(dict.fromkeys([p["unit"] for p in plan.fighters(d)] + [u for s in range(len(d["stages"])) for u in plan.foes_of(d, s)]))


def patch(cli, d: dict) -> None:
    """생산·업그레이드·기술·능력치 구역을 CHK 바이트로 적는다. 쓰는 것만 열고 나머지는 화면에 안 뜨게 모두 막는다.

    사람 칸에만 열고 적의 칸은 닫아 둔다. 그래서 속업·사업이 끝난 것은 사람 유닛뿐이다. 마법을 쓰는 적만 그 기술을 받는다.
    """
    techs, ups = opened(d)
    men = range(d["players"])

    def grid(n, value):
        return b"".join(bytes(value(i) if p in men else 0 for i in range(n)) for p in range(12))
    may = {fight.dat()[u]["id"] for u in plan.made(d)}
    want = {"PUNI": grid(228, lambda i: int(i in may)) + bytes(228) + bytes(228 * 12)}
    for tag, n in (("UPGR", 46), ("PUPx", 61)):
        want[tag] = grid(n, lambda i: ups.get(i, (0, 0))[1]) + grid(n, lambda i: ups.get(i, (0, 0))[0]) + bytes(n * 2) + bytes(n * 12)
    for tag, n in (("PTEC", 24), ("PTEx", 44)):
        rows = [techs if p in men else learned(d) if p == plan.SYSTEM - 1 else () for p in range(12)]
        want[tag] = b"".join(bytes(int(i in row) for i in range(n)) for row in rows) * 2 + bytes(n * 2) + bytes(n * 12)
    chk, out = cli.path + ".chk", cli.path + ".tmp.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        pos, seen = 0, set()
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            tag, pos = tag.decode("latin1"), pos + 8
            if tag in want:
                if size != len(want[tag]):
                    raise CliError(f"{tag} 크기가 {size} 입니다 ({len(want[tag])} 이어야 합니다)")
                raw[pos:pos + size] = want[tag]
                seen.add(tag)
            if tag == "UNIx" and values(d):
                body = raw[pos:pos + size]
                stat_bytes(d, body)
                raw[pos:pos + size] = body
            pos += size
        if not {"PUNI", "PUPx", "PTEx"} <= seen:
            raise CliError("맵에 PUNI·PUPx·PTEx 가 다 있지 않습니다")
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, out)
        os.replace(out, cli.path)
    finally:
        for x in (chk, out):
            if os.path.exists(x):
                os.unlink(x)


GUNS = 228 * 16                                 # UNIx 에서 무기 피해가 시작하는 곳. 느는 피해는 260바이트 뒤


def stat_bytes(d: dict, unix: bytearray) -> None:
    """바꾼 능력치와 무기 피해. 기본값을 꺼야 게임이 이 값을 읽는다. 쓸 수 있는 유닛끼리는 같은 무기를 함께 쓰는 짝이 없다(모든 유닛을 세어 봤다)."""
    stats, dat = values(d), fight.dat()
    for u in stats:
        row = {**dat[u], **stats[u]}
        i = row["id"]
        unix[i] = 0
        struct.pack_into("<I", unix, 228 + i * 4, row["hp"] * 256)
        unix[228 * 7 + i] = row["armor"]
        for at, k in ((5, "shields"), (8, "build_time"), (10, "minerals"), (12, "gas")):
            struct.pack_into("<H", unix, 228 * at + i * 2, row[k])
        for w, (damage, bonus) in fight.shots(u, stats).items():
            struct.pack_into("<H", unix, GUNS + w * 2, damage)
            struct.pack_into("<H", unix, GUNS + 260 + w * 2, bonus)


def names(d: dict) -> dict[str, str]:
    """맵에서 이름을 바꾸는 유닛. 바꾸는 값은 이름에 적어, 비콘을 눌러 보면 나온다."""
    t = d["text"]["names"]
    out = {u: t[k] for k, u in d["units"].items() if k in t}
    out.update({b: t[k] for k, b in plan.BEACONS.items()})
    out.update({b: t["trade"].replace("{cost}", str(c)).replace("{gain}", str(g)) for b, (c, g) in zip(plan.FLAGS, plan.trades(d))})
    if shop := d.get("shop"):
        out[plan.FLAGS[-1]] = t["shop"].replace("{cost}", str(shop["ore"])).replace("{gain}", str(shop["tickets"]))
    return {**out, **d["text"].get("unit_names", {})}


def build(d: dict, out: str, extra: dict | None = None) -> list[str]:
    """검사를 거친 설계로 맵을 만든다. 만들면서 고친 것을 글로 돌려준다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    extra = extra or parse_extra()
    tmp, n, pl = out + ".part.scx", d["players"], d["places"]
    try:
        cli = land.lay(d, tmp)
        ground = land.Land(*land.measure(d, cli))
        if bad := land.problems(d, ground)[0]:   # 절벽 그림은 만들 때마다 달라서 다시 잰다
            raise plan.Rejected({"만든 지형": bad})
        parts, room = land.zones(d, ground)
        d = {**d, "_joined": room in parts}
        scmap.setup_usemap_players(cli, n, [plan.SYSTEM], "terran", "zerg")
        for i, k in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(i), "--name", plan.fill(d, d["text"]["forces"][k]))
        cli.set_map_name(plan.fill(d, d["text"]["title"]), plan.fill(d, d["text"]["description"]).replace("\n", "\r\n"))

        arenas = land.rings(d, ground)
        spots = plan.boxes(d) | arenas
        outs = land.outside(d, ground)
        spots.update({rules.OUTSIDE.format(i): b for i, b in enumerate(outs, 1)})
        lights, each, first = [], d["rules"]["fight"] == "each", plan.arena_of(d, 0)
        for k, part in enumerate(parts):        # 처음 싸우는 곳만 밝혀 두고, 다른 싸움터는 갈 때 트리거가 밝힌다
            lights.append([])
            for i, (x, y) in enumerate(land.lights(ground.rect(part)), 1):
                if each or k == first:
                    for p in [k + 1] if each else range(1, n + 1):
                        cli.place("Map Revealer", x, y, owner=p, check=False)
                else:
                    lights[k].append(f"light {k + 1}-{i}")
                    spots[lights[k][-1]] = plan.around((x + .5, y + .5), 1, 1)
        if not d["_joined"]:
            for x, y in land.lights(ground.rect(room)):
                for p in range(1, n + 1):
                    cli.place("Map Revealer", x, y, owner=p, check=False)
        for name, box in extra["locations"]:
            if name in spots:
                raise ValueError(f"레시피가 쓰는 로케이션 이름입니다: {name}")
            spots[name] = box
        if len(spots) > 250:
            raise plan.Rejected({"places": [f"로케이션이 {len(spots)}개입니다. 250개까지이니 싸움터나 적이 나오는 자리를 줄이세요"]})
        for name, box in spots.items():
            cli.edit("location", "add", tmp, *map(px, box), "--name", name)

        def put(unit, x, y, owner, solid=False):
            cli.edit("unit", "place", tmp, unit, px(x), px(y), "--owner", str(owner))
            if solid:
                cli.edit("unit", "set", tmp, str(len(cli.units()) - 1), "--invincible", "on")
        for x, y in land.creep(d, ground):      # 드론이 콜로니를 지으려면 크립이 있어야 한다. 중립 콜로니가 깔아 둔다
            put(plan.COLONY, x, y, plan.NEUTRAL, True)
        for p in range(1, n + 1):
            put("Start Location", *pl["home"], p)
            for b, x, y in plan.yard(d, p - 1):
                put(b, x, y, p, True)
        put("Start Location", *next(iter(pl["arenas"][first]["foes"].values())), plan.SYSTEM)
        for k, b in plan.BEACONS.items():
            put(b, *pl[k], plan.NEUTRAL)
        for b, at in zip(plan.FLAGS, pl.get("trades", ())):
            put(b, *at, plan.NEUTRAL)
        for x, y in plan.signs(d):
            put(d["units"]["ticket"], x, y, plan.NEUTRAL, True)
        if "shop" in pl:                        # 남은 양이 값과 같은 미네랄. 눌러 보면 얼마인지 나온다
            put(plan.FLAGS[-1], *pl["shop"], plan.NEUTRAL)
            put("Mineral Field (Type 1)", pl["shop"][0], pl["shop"][1] - 2.5, plan.NEUTRAL)
            cli.set_resource(len(cli.units()) - 1, d["shop"]["ore"])
        for unit, x, y in pl.get("shows", []):
            put(unit, x, y, plan.NEUTRAL, True)
        for unit, x, y, owner in extra["units"]:
            put(unit, x, y, owner)

        for unit, name in names(d).items():
            cli.edit("unitdef", "set", tmp, unit, "--name", name)
        for u, (cost, step, _) in plan.lines(d).items():
            cli.edit("upgrade", "set", tmp, str(u), "--default-costs", "off", "--minerals", str(cost), "--mineral-factor", str(step),
                     "--gas", "0", "--gas-factor", "0", "--time", "0", "--time-factor", "0")
        presets = dict.fromkeys(d["units"].values(), 1)        # 복권과 비콘에 올리는 유닛은 무적이라 싸움에 휘말려도 안 죽는다
        cli.edit("preset", "set", tmp, "0", "--invincible", "on")
        for p in used(d):
            if (e := fight.facts()[p].get("energy")) and p not in presets:
                presets[p] = len(set(presets.values())) + 1
                cli.edit("preset", "set", tmp, str(presets[p] - 1), "--energy", str(e))

        text = [rules.Rules(d, presets, len(outs), lights).text(), *(fill_extra(x, d, free(d, extra)) for x in extra["triggers"])]
        bad = dead_cells("\n".join(text)) + [f"{u}: 레시피가 변수로 쓰는 유닛입니다. 맵에 두지 마세요" for u in in_play(d, extra) & {*rules.SHARED.values(), *rules.MINE.values()}]
        if bad:
            raise plan.Rejected({"죽음 수 칸": bad})
        cli.apply_triggers(scmap.TRIGGER_SEP.join(text))
        cli.apply_briefing(rules.briefing(d))
        fix_names.apply(tmp)
        patch(cli, d)
        notes = spawn_spots.nudge(tmp)
        if wrong := differences(tmp, d):
            raise plan.Rejected({"저장한 맵이 설계와 다릅니다": wrong})
        os.replace(tmp, out)
        return notes
    finally:
        for x in (tmp, tmp + ".chk", tmp + ".tmp.scx"):
            if os.path.exists(x):
                os.unlink(x)


def free(d: dict, extra: dict) -> list[str]:
    """얹는 트리거가 쓸 수 있는 죽음 수 칸의 유닛 이름. 유닛 구성에 따라 덜 남는다."""
    pool, out = scmap.MapResources(in_play=in_play(d, extra)), []
    for i in range(1, 8):
        try:
            out.append(pool.counter(f"free{i}"))
        except CliError:
            break
    return out


def dead_cells(text: str) -> list[str]:
    """게임이 무시하는 죽음 수 칸(P9~P12)에 적는 동작. 컴파일은 되고 값은 늘 0 이다."""
    return [f"Player {p} 의 죽음 수는 게임에서 바뀌지 않습니다. {rules.BOSS} 의 칸을 쓰세요"
            for p in sorted(set(re.findall(r'Set Deaths\("Player (9|1[0-2])"', text)), key=int)]


def in_play(d: dict, extra: dict) -> set[str]:
    """맵에 나올 수 있는 유닛 이름. 이것과 얽힌 죽음 수 칸은 변수로 쓰지 않는다."""
    out = {*plan.pulled(d), *used(d), *d["units"].values(), *names(d), *plan.buildings(d), *(u for u, *_ in d["places"].get("shows", [])), *(u for u, *_ in extra["units"]), *plan.made(d), *(("Zerg Larva", "Zerg Egg") if set(plan.NESTS) & set(plan.buildings(d)) else ())}
    kin = {"Sarah Kerrigan (Ghost)": "Sarah Kerrigan", "Hunter Killer (Hydralisk)": "Hunter Killer", "Gantrithor (Carrier)": "Gantrithor"}
    return out | {kin[u] for u in out if u in kin} | ({"Terran Ghost"} if any("(Ghost)" in u for u in out) else set())


# --- 저장한 맵을 다시 읽어 견주기 ---

def chunks(path: str) -> dict[str, bytes]:
    cli, raw = scmap.Cli(path), path + ".chk"
    try:
        cli.run("chk", path, raw)
        with open(raw, "rb") as f:
            data = f.read()
    finally:
        if os.path.exists(raw):
            os.unlink(raw)
    out, i = {}, 0
    while i + 8 <= len(data):
        tag, size = struct.unpack_from("<4si", data, i)
        out[tag.decode("latin1")] = data[i + 8:i + 8 + size]
        i += 8 + size
    return out


def differences(path: str, d: dict) -> list[str]:
    """설계와 모의가 쓴 값이 맵에 그대로 들어갔는지. 적었다고 믿지 않고 맵의 바이트를 본다."""
    c, dat, stats, out = chunks(path), fight.dat(), values(d), []
    unix, tops, tech, trig, upx = c["UNIx"], c["PUPx"], c["PTEx"], c["TRIG"], c["UPGx"]

    def same(what, want, got):
        if want != got:
            out.append(f"{what}: 설계는 {want}, 맵은 {got}")
    word = lambda body, at: struct.unpack_from("<H", body, at)[0]
    for u in dict.fromkeys([*used(d), *values(d)]):
        row = {**dat[u], **stats.get(u, {})}
        i = row["id"]
        if unix[i]:                             # 기본값을 쓰는 유닛은 게임의 원래 값이 나온다
            same(f"{u} 의 능력치", False, u in stats)
            continue
        same(f"{u} 의 체력·실드·방어력", (row["hp"], row["shields"], row["armor"]), (struct.unpack_from("<I", unix, 228 + i * 4)[0] / 256, word(unix, 1140 + i * 2), unix[1596 + i]))
        if "minerals" in stats.get(u, {}):
            same(f"{u} 의 값과 짓는 시간", (row["minerals"], 0, row["build_time"]), tuple(word(unix, 228 * at + i * 2) for at in (10, 12, 8)))
        for w, hit in fight.shots(u, stats).items():
            same(f"{u} 의 피해", tuple(hit), (word(unix, GUNS + w * 2), word(unix, GUNS + 260 + w * 2)))
    techs, ups = opened(d)
    built = {dat[u]["id"] for u in plan.made(d)}
    same("적의 기술", learned(d), {t for t in range(44) if tech[528 + (plan.SYSTEM - 1) * 44 + t]})
    for p in range(d["players"]):
        same(f"{p + 1}번이 지을 수 있는 것", built, {i for i in range(228) if c["PUNI"][p * 228 + i]})
        same(f"{p + 1}번의 업그레이드", dict(ups), {u: (tops[732 + p * 61 + u], tops[p * 61 + u]) for u in range(61) if tops[p * 61 + u] or tops[732 + p * 61 + u]})
        same(f"{p + 1}번의 기술", techs, {t for t in range(44) if tech[528 + p * 44 + t]})
    for u, (cost, step, _) in plan.lines(d).items():
        same(f"업그레이드 {u} 의 값과 시간", (0, cost, step, 0, 0, 0, 0), (upx[u], *(word(upx, 62 + 122 * k + u * 2) for k in range(6))))
    want, got = {}, {}
    lanes = d["players"] if d["rules"]["fight"] == "each" else 1
    for s in range(len(d["stages"])):           # 사람 수마다의 트리거가 따로 있으니 모두 더해 견준다
        for _, _, group in plan.variants(d, s):
            for w in group:
                for u, n in w["foes"].items():
                    want[dat[u]["id"]] = want.get(dat[u]["id"], 0) + n * lanes
    for at in range(0, len(trig) - 2399, 2400):
        for k in range(64):
            a = trig[at + 320 + k * 32:at + 352 + k * 32]
            if a[26] in (44, 11) and struct.unpack_from("<I", a, 16)[0] == plan.SYSTEM - 1:
                u = word(a, 24)
                got[u] = got.get(u, 0) + a[27]
    ghosts = {word(trig, at + 320 + k * 32 + 24) for at in range(0, len(trig) - 2399, 2400) for k in range(64) if trig[at + 320 + k * 32 + 26] in (44, 11)}
    for u, row in dat.items():                  # 얹은 트리거가 만드는 것까지 본다
        if row["id"] in ghosts and not row["staredit_avail"] & 2:
            out.append(f"{u}: 트리거로 만들어도 게임에 안 나오는 유닛입니다. 다른 유닛으로 바꾸거나 미리 놓고 옮기세요")
    same("만드는 적", dict(sorted(want.items())), dict(sorted(got.items())))
    return out


# --- 명령 ---

def inspect(d: dict, against: list[str]) -> tuple[land.Land, list[str]]:
    """값·글·지형을 모두 보고, 걸리는 것이 있으면 한 번에 알린다. 싸움터의 치수를 설계에 적어 둔다. (지형, 알림)."""
    why, ground, told = {}, None, []
    if bad := plan.shape(d):
        raise plan.Rejected({"칸": bad})
    try:
        told = plan.check(d, against)
    except plan.Rejected as e:
        why.update(e.why)
    if not {"map", "players", "places", "pay, shop, upgrades", "pool, blank"} & {k for k, v in why.items() if v}:
        try:
            ground = land.survey(d)
            why["map, places"], more = land.problems(d, ground)
            told += more
        except plan.Rejected as e:
            why.update(e.why)
    if any(why.values()):
        raise plan.Rejected(why)
    d["_field"] = land.fields(d, ground)
    return ground, told


def keep_land(d: dict, out: str) -> str:
    path = re.sub(r"\.scx$", "", out, flags=re.I) + "-REJECTED.scx"
    cli = land.lay(d, path)
    cli.set_map_name("거절된 설계 (쓰지 마세요)", "지형을 보려고 남긴 맵입니다. 할 수 없습니다.")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (.json)")
    ap.add_argument("--quick", action="store_true", help="난이도 셈을 빼고 값·글·지형만 본다")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 난이도까지 잰다")
    ap.add_argument("--against", action="append", default=[], metavar="설계.json", help="먼저 만든 맵의 설계. 예시처럼 견줘 너무 닮으면 거절한다")
    ap.add_argument("--keep-rejected", action="store_true", help="거절돼도 지형만 담은 맵을 <이름>-REJECTED.scx 로 남긴다")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일", help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--extra-location", action="append", default=[], metavar="이름=x,y,너비,높이")
    ap.add_argument("--extra-unit", action="append", default=[], metavar="유닛@x,y,주인번호")
    a = ap.parse_args(argv)
    if not a.design:
        print(ORDER, file=sys.stderr)
        return 2
    if bool(a.out) == (a.check or a.quick):
        ap.error("만들 맵이나 --check, --quick 가운데 하나를 주세요")
    d = None
    try:
        extra = parse_extra(a.extra_triggers, a.extra_location, a.extra_unit)
        d = plan.load(a.design)
        _, told = inspect(d, plan.examples(os.path.join(HERE, "examples")) + a.against)
        print("값, 글, 지형은 걸리는 것이 없습니다.")
        print("\n".join(f"  알림: {w}" for w in told))
        if a.quick:
            return 0
        found = balance.survey(d)
        print(balance.table(found, d))
        bad, told = balance.problems(found, d)
        print("\n".join(f"  알림: {w}" for w in told))
        if bad:
            raise plan.Rejected({"난이도": bad})
        print("난이도도 걸리는 것이 없습니다.")
        if a.out:
            for note in build(d, a.out, extra):
                print("자리를 고쳤습니다:", note)
            print(f"만들었습니다: {a.out}\n렌더를 보고 NOTES 의 '눈으로 볼 것' 을 확인하세요.")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e!r}" if isinstance(e, KeyError) else f"실패: {e}", file=sys.stderr)
        if d and a.out and a.keep_rejected and isinstance(e, plan.Rejected):
            try:
                print(f"지형만 남겼습니다: {keep_land(d, a.out)}", file=sys.stderr)
            except (ValueError, KeyError, OSError, CliError) as again:
                print(f"지형도 그릴 수 없습니다: {again}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
