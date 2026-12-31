#!/usr/bin/env python3
"""복권을 긁어 나온 유닛으로 단계마다 정해진 적과 싸우는 컨트롤 맵을 설계 파일에서 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my.json --quick          # 값·글·지형만 본다
    python3 recipe.py --design my.json --check          # 난이도까지 잰다
    python3 recipe.py --design my.json out.scx          # 재고, 통과하면 만든다

여기 있는 것은 골격이다: 복권, 보너스, 단계, 이기고 지는 트리거와 품질 검사. 구도, 단계, 복권 칸, 수치, 글은 모두
설계 파일에서 온다. 설계하는 순서는 NOTES.md 에 있다.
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
  1. concept, dilemmas   어떤 상황이고 무엇을 고민하는가
  2. pool, blank         복권에서 무엇이 얼마나 나오는가
  3. stages              단계마다 어떤 적이 오는가. balance.py --tune 이 수를 맞춘다
  4. tickets, bonus, pay, upgrades   복권과 보너스와 돈을 얼마나 주는가
  5. map, places         싸움터, 복권방, 업그레이드 마당
  6. text                화면에 나오는 글 전부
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


def fill_extra(text: str, d: dict, cells: list[str]) -> str:
    """얹는 트리거 글의 {{이름}} 을 이 맵의 값으로 바꾼다."""
    r = rules.Rules(d, cells, {}, 0)
    known = {k: r.cell(k) for k in rules.SHARED} | {
        "people": ",".join(f'"{p}"' for p in r.people), "system": f'"{rules.BOSS}"', "ticket": d["units"]["ticket"],
        "token": d["units"]["token"], "last_stage": len(d["stages"]),
        **{k: getattr(rules, k) for k in ("OPEN", "PREP", "SPAWN", "RISE", "FIGHT", "NEXT", "WON", "LOST")},
        **{f"free{i}": u for i, u in enumerate(cells[3:], 1)}}

    def swap(m):
        if m[1] not in known:
            raise ValueError(f"얹는 트리거에 모르는 자리표가 있습니다: {m[0]}. 쓸 수 있는 것: {', '.join(known)}")
        return str(known[m[1]])
    return re.sub(r"\{\{([^{}]+)\}\}", swap, text)


# --- 맵 조립 ---

def px(v) -> str:
    return str(round(v * 32))


def opened(d: dict) -> tuple[set, dict, set]:
    """사람 쪽에 여는 것: (처음부터 끝난 기술, 업그레이드 번호 → (시작, 끝), 생산은 없음)."""
    f, techs, ups = fight.facts(), set(), {}
    for p in d["pool"]:
        techs |= set(f[p["unit"]].get("tech", ()))
        ups.update({u: (1, 1) for u in f[p["unit"]].get("up", ())})
    ups.update({u: (0, d["upgrades"]["max"]) for u in d["upgrades"]["ids"]})
    return techs, ups, set()


def patch(cli, d: dict) -> None:
    """생산·업그레이드·기술 구역을 CHK 바이트로 적는다. 쓰는 것만 열고 나머지는 화면에 안 뜨게 모두 막는다.

    사람 칸에만 열고 적의 칸은 닫아 둔다. 그래서 속업·사업이 끝난 것은 사람 유닛뿐이다.
    """
    techs, ups, _ = opened(d)
    men = range(d["players"])

    def grid(n, value):
        return b"".join(bytes(value(i) if p in men else 0 for i in range(n)) for p in range(12))
    want = {"PUNI": bytes(228 * 13) + bytes(228 * 12)}
    for tag, n in (("UPGR", 46), ("PUPx", 61)):
        want[tag] = grid(n, lambda i: ups.get(i, (0, 0))[1]) + grid(n, lambda i: ups.get(i, (0, 0))[0]) + bytes(n * 2) + bytes(n * 12)
    for tag, n in (("PTEC", 24), ("PTEx", 44)):
        want[tag] = grid(n, lambda i: int(i in techs)) * 2 + bytes(n * 2) + bytes(n * 12)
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


def names(d: dict) -> dict[str, str]:
    """맵에서 이름을 바꾸는 유닛."""
    t = d["text"]["names"]
    out = {d["units"][k]: t[k] for k in ("ticket", "token", "starter")}
    out.update({b: t[k] for k, b in plan.BEACONS.items()})
    out.update({b: t["trade"].replace("{cost}", str(c)).replace("{gain}", str(g)) for b, (c, g) in zip(plan.TRADES, d["bonus"]["trades"])})
    return {**out, **d["text"].get("unit_names", {})}


def build(d: dict, out: str, extra: dict | None = None) -> list[str]:
    """검사를 거친 설계로 맵을 만든다. 만들면서 고친 것을 글로 돌려준다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    extra = extra or parse_extra()
    tmp, n, pl, stats = out + ".part.scx", d["players"], d["places"], fight.dat()
    try:
        cli = land.lay(d, tmp)
        ground = land.Land(*land.measure(d, cli))
        bad = list(land.problems(d, ground))     # 절벽 그림은 만들 때마다 달라서 다시 잰다
        if bad:
            raise plan.Rejected({"만든 지형": bad})
        scmap.setup_usemap_players(cli, n, [plan.SYSTEM], "terran", "zerg")
        for i, k in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(i), "--name", plan.fill(d, d["text"]["forces"][k]))
        cli.set_map_name(plan.fill(d, d["text"]["title"]), plan.fill(d, d["text"]["description"]).replace("\n", "\r\n"))

        ring = ground.rect(land.zones(d, ground)[0])
        m = land.MARGIN
        spots = plan.boxes(d) | {"arena": (max(0, ring[0] - m), max(0, ring[1] - m), min(ground.w, ring[2] + m), min(ground.h, ring[3] + m))}
        outs = land.outside(d, ground)
        spots.update({rules.OUTSIDE.format(i): b for i, b in enumerate(outs, 1)})
        for name, box in extra["locations"]:
            if name in spots:
                raise ValueError(f"레시피가 쓰는 로케이션 이름입니다: {name}")
            spots[name] = box
        for name, box in spots.items():
            cli.edit("location", "add", tmp, *map(px, box), "--name", name)

        def put(unit, x, y, owner, solid=False):
            cli.edit("unit", "place", tmp, unit, px(x), px(y), "--owner", str(owner))
            if solid:
                cli.edit("unit", "set", tmp, str(len(cli.units()) - 1), "--invincible", "on")
        for p in range(1, n + 1):
            put("Start Location", *pl["home"], p)
            for b, x, y in plan.yard(d, p - 1):
                put(b, x, y, p, True)
        put("Start Location", *pl["foe"], plan.SYSTEM)
        for k, b in plan.BEACONS.items():
            put(b, *pl[k], plan.NEUTRAL)
        for b, at in zip(plan.TRADES, pl["trades"]):
            put(b, *at, plan.NEUTRAL)
        for x, y in plan.signs(d):
            put(d["units"]["ticket"], x, y, plan.NEUTRAL, True)
        for unit, x, y in pl.get("shows", []):
            put(unit, x, y, plan.NEUTRAL, True)
        for unit, x, y, owner in extra["units"]:
            put(unit, x, y, owner)
        for box in [ground.rect(k) for k in land.zones(d, ground)] + [plan.yards(d)]:
            for x, y in land.lights(box):
                for p in range(1, n + 1):
                    cli.place("Map Revealer", x, y, owner=p, check=False)

        for unit, own in (d.get("stats") or {}).items():
            row = dict(stats[unit], **own)
            cli.edit("unitdef", "set", tmp, unit, "--default", "off", "--hp", str(row["hp"]), "--shields", str(row["shields"]),
                     "--armor", str(row["armor"]), "--build-time", str(row["build_time"]), "--minerals", str(row["minerals"]), "--gas", str(row["gas"]))
        if d.get("stats"):
            cli.edit("unitdef", "sync-weapons", tmp, cli.install)
        for unit, name in names(d).items():
            cli.edit("unitdef", "set", tmp, unit, "--name", name)
        up = d["upgrades"]
        for u in up["ids"]:
            cli.edit("upgrade", "set", tmp, str(u), "--default-costs", "off", "--minerals", str(up["cost"]), "--mineral-factor", str(up["step"]),
                     "--gas", "0", "--gas-factor", "0", "--time", "0", "--time-factor", "0")
        presets = {}
        for p in d["pool"]:
            if e := fight.facts()[p["unit"]].get("energy"):
                presets[p["unit"]] = len(presets) + 1
                cli.edit("preset", "set", tmp, str(len(presets) - 1), "--energy", str(e))

        cells = slots(d, extra)
        text = [rules.Rules(d, cells, presets, len(outs)).text(), *(fill_extra(x, d, cells) for x in extra["triggers"])]
        bad = dead_cells("\n".join(text)) + [f"{u}: 레시피가 변수로 쓰는 유닛입니다. 맵에 두지 마세요" for u in in_play(d, extra) & set(rules.SHARED.values())]
        if bad:
            raise plan.Rejected({"죽음 수 칸": bad})
        cli.apply_triggers(scmap.TRIGGER_SEP.join(text))
        cli.apply_briefing(rules.briefing(d))
        patch(cli, d)
        fix_names.apply(tmp)
        notes = spawn_spots.nudge(tmp)
        wrong = differences(tmp, d)
        if wrong:
            raise plan.Rejected({"저장한 맵이 설계와 다릅니다": wrong})
        os.replace(tmp, out)
        return notes
    finally:
        for x in (tmp, tmp + ".chk", tmp + ".tmp.scx"):
            if os.path.exists(x):
                os.unlink(x)


def slots(d: dict, extra: dict) -> list[str]:
    """변수로 쓸 죽음 수 칸. 앞의 셋은 레시피가, 나머지는 얹는 트리거가 쓴다. 유닛 구성에 따라 덜 남는다."""
    pool = scmap.MapResources(in_play=in_play(d, extra))
    out = [pool.counter(k) for k in ("mine", "shared", "seen")]
    for i in range(1, 5):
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
    out = {*plan.pulled(d), *(p["unit"] for p in d["pool"]), *(u for s in d["stages"] for u in s["foes"]), *d["units"].values(), *names(d),
           *plan.buildings(d), *(u for u, *_ in d["places"].get("shows", [])), *(u for u, *_ in extra["units"])}
    out |= set(re.findall(r'"([^"]+)"', "\n".join(extra["triggers"]))) & set(fight.dat())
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
    c, stats, out = chunks(path), fight.dat(), []
    unix, tops, tech, trig, upx = c["UNIx"], c["PUPx"], c["PTEx"], c["TRIG"], c["UPGx"]

    def same(what, want, got):
        if want != got:
            out.append(f"{what}: 설계는 {want}, 맵은 {got}")
    fighters = {p["unit"] for p in d["pool"]} | {u for s in d["stages"] for u in s["foes"]}
    for u in fighters:
        row = dict(stats[u], **(d.get("stats") or {}).get(u, {}))
        i = row["id"]
        got = (stats[u]["hp"], stats[u]["shields"], stats[u]["armor"]) if unix[i] else (
            struct.unpack_from("<I", unix, 228 + i * 4)[0] / 256, struct.unpack_from("<H", unix, 1140 + i * 2)[0], unix[1596 + i])
        same(f"{u} 의 체력·실드·방어력", (row["hp"], row["shields"], row["armor"]), tuple(got))
        for g, k in ((fight.weapon(row, k), k) for k in ("ground", "air")):
            if g and not unix[i]:
                w = g[f"{k}_weapon"]
                same(f"{u} 의 피해", (g[f"{k}_damage"], g[f"{k}_bonus"]), tuple(struct.unpack_from("<H", unix, at + w * 2)[0] for at in (3648, 3908)))
    techs, ups, _ = opened(d)
    for p in range(d["players"]):
        same(f"{p + 1}번의 업그레이드", {u: v for u, v in ups.items()},
             {u: (tops[732 + p * 61 + u], tops[p * 61 + u]) for u in range(61) if tops[p * 61 + u] or tops[732 + p * 61 + u]})
        same(f"{p + 1}번의 기술", techs, {t for t in range(44) if tech[528 + p * 44 + t]})
    up = d["upgrades"]
    for u in up["ids"]:
        same(f"업그레이드 {u} 의 값과 시간", (0, up["cost"], up["step"], 0, 0, 0, 0),
             (upx[u], *(struct.unpack_from("<H", upx, 62 + 122 * k + u * 2)[0] for k in range(6))))
    want, got = [], []
    for s in d["stages"]:
        for foes in {json.dumps(balance.crowd(d, s, n)) for n in range(1, d["players"] + 1)}:
            want += [(stats[u]["id"], n) for u, n in json.loads(foes).items()]
    for at in range(0, len(trig) - 2399, 2400):
        for k in range(64):
            a = trig[at + 320 + k * 32:at + 352 + k * 32]
            if a[26] == 44 and struct.unpack_from("<I", a, 16)[0] == plan.SYSTEM - 1:
                got.append((struct.unpack_from("<H", a, 24)[0], a[27]))
    same("만드는 적", sorted(want), sorted(got))
    return out


# --- 명령 ---

def inspect(d: dict, folder: str) -> land.Land:
    """값·글·지형을 모두 보고, 걸리는 것이 있으면 한 번에 알린다. 싸움터의 치수를 설계에 적어 둔다."""
    why, ground = {}, None
    bad = plan.shape(d)
    if bad:
        raise plan.Rejected({"칸": bad})
    try:
        plan.check(d, folder)
    except plan.Rejected as e:
        why.update(e.why)
    if not {"map", "players"} & {k for k, v in why.items() if v}:
        try:
            ground = land.survey(d)
            why["map, places"] = list(land.problems(d, ground))
        except plan.Rejected as e:
            why.update(e.why)
    if any(why.values()):
        raise plan.Rejected(why)
    d["_field"] = land.field(d, ground)
    return ground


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
        inspect(d, os.path.join(HERE, "examples"))
        print("값, 글, 지형은 걸리는 것이 없습니다.")
        if a.quick:
            return 0
        found = balance.survey(d)
        print(balance.table(found, d))
        if why := balance.problems(found, d):
            raise plan.Rejected({"난이도": why})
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
