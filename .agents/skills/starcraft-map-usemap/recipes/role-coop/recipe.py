#!/usr/bin/env python3
"""마을, 야만족, 영웅으로 역할을 나눠 마법사를 잡는 협동 RPG 맵의 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx [--extra-triggers 더할것.txt] [--extra-objects 더할것.json] [--draft]
    python3 recipe.py --design 설계.json --check [--tries 3]      # 재기만 하고 맵은 안 만든다

정해진 맵은 없다. 구도, 지형, 배치, 글, 수치는 설계 파일에서 오고 여기에는 규칙과 검사만 있다.
설계하는 순서와 칸의 뜻은 NOTES.md 에 있다. 기준에 못 미치는 설계는 까닭을 알리고 만들지 않는다.
"""
from __future__ import annotations

import argparse
import copy
import os
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import design as D   # noqa: E402  (scripts 를 찾아 둔다)
import play      # noqa: E402
import rules     # noqa: E402
import scmap     # noqa: E402
import spawn_spots  # noqa: E402
import terrain   # noqa: E402
from design import CliError, Rejected  # noqa: E402

FRAMES = 23.81                # Fastest 의 1초
SIEGE = "Terran Siege Tank (Siege Mode)"


# --- CHK ---

def sections(raw) -> dict:
    at, where = 0, {}
    while at + 8 <= len(raw):
        where[bytes(raw[at:at + 4])] = at + 8
        at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
    return where


def chk_of(path: str) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "a.chk")
        scmap.Cli(path).run("chk", path, out)
        with open(out, "rb") as f:
            return f.read()


def weapon_table(design, stats) -> dict:
    """무기 번호 -> (0단계 피해, 한 단계의 몫). 3단계에서 시작하니 그만큼 빼 둔다."""
    out = {}
    for _, unit, spec in D.fighters(design):
        if "damage" in spec:
            bonus = spec.get("bonus", 0)
            for w in D.weapons(stats, unit):
                amount = spec["damage"] * 3 // 2 if w == 27 else spec["damage"]      # 시즈 모드는 반만큼 더 세다
                out[w] = (amount - D.START_LEVEL * bonus, bonus)
    return out


def buttons(design) -> set:
    """사람이 뽑거나 지을 수 있는 것."""
    town, camp = design["town"], design["camp"]
    kit, tribe = D.TOWNS[town["kit"]], D.CAMPS[camp["kit"]]
    out = {kit["worker"], *town["troops"], *D.town_buildings(design), *camp["warriors"]} - {kit["hall"]}
    if not town["gas_income"]:
        out.discard(kit["gas"])
    return out | ({"Zerg Overlord"} if tribe["house"] == "Zerg Overlord" else set())


def techs(design) -> set:
    units = [c["unit"] for c in design["heroes"]["classes"]] + [*design["town"]["troops"], *design["camp"]["warriors"], design["camp"]["chief"]["unit"], design["camp"]["heir"]["unit"]]
    return {t for u in units for t in D.FREE_TECH.get(u, [])}


def upgrades(design, stats) -> dict:
    """여는 업그레이드: 번호 -> (사람의 끝 단계, 시작 단계)."""
    h, out = design["heroes"], {}
    for c in h["classes"]:
        attack, armor = D.upgrades_of(stats, c)
        out[attack] = (D.START_LEVEL + h["levels"]["attack"], D.START_LEVEL)
        out[armor] = (D.START_LEVEL + h["levels"]["armor"], D.START_LEVEL)
    for unit in [*[c["unit"] for c in h["classes"]], *design["town"]["troops"], *design["camp"]["warriors"]]:
        out.update({up: (1, 1) for up in D.WITH.get(unit, [])})
    return out


def patch(cli, design, stats) -> None:
    """생산, 기술, 업그레이드를 모두 막고 쓰는 것만 연다. CLI 에 기본값 표와 피해를 정하는 명령이 없어 CHK 를 고친다."""
    raw = bytearray(chk_of(cli.path))
    where, everyone = sections(raw), range(design["players"])
    pos = where[b"PUNI"]
    raw[pos:pos + 2964] = bytes(2964)
    raw[pos + 2964:pos + 2964 + 2736] = b"\1" * 2736
    for unit in buttons(design):
        for p in everyone:
            raw[pos + p * 228 + stats[unit]["id"]] = 1
            raw[pos + 2964 + p * 228 + stats[unit]["id"]] = 0
    pos = where[b"PTEx"]
    raw[pos:pos + 1144] = bytes(1144)
    raw[pos + 1144:pos + 1144 + 528] = b"\1" * 528
    for tech in techs(design):
        for p in [*everyone, 6]:
            raw[pos + p * 44 + tech] = raw[pos + 528 + p * 44 + tech] = 1
            raw[pos + 1144 + p * 44 + tech] = 0
    pos = where[b"PUPx"]
    raw[pos:pos + 1586] = bytes(1586)
    raw[pos + 1586:pos + 1586 + 732] = b"\1" * 732
    for up, (top, now) in upgrades(design, stats).items():
        for p in [*everyone, 6]:                 # 빈자리를 맡는 P7 도 같은 단계에서 시작한다
            raw[pos + p * 61 + up], raw[pos + 732 + p * 61 + up], raw[pos + 1586 + p * 61 + up] = (top if p != 6 else now), now, 0
    pos = where[b"UNIx"] + 228 * 16
    for weapon, (amount, bonus) in weapon_table(design, stats).items():
        struct.pack_into("<H", raw, pos + 2 * weapon, amount)
        struct.pack_into("<H", raw, pos + 260 + 2 * weapon, bonus)
    chk, packed = cli.path + ".chk", cli.path + ".fix.scx"
    try:
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def inn_sign(design) -> str:
    return rules.plain(design["text"]["inn_sign"], **rules.words_of(design))


def set_units(cli, design, stats) -> None:
    text = design["text"]

    def unit(name, shown=None, **spec):
        row = stats[name]
        value = {k: spec.get(k, row[k]) for k in ("hp", "shields", "armor")}
        cost = {"minerals": spec.get("ore", 0), "gas": spec.get("gas", 0), "build-time": max(1, round(spec.get("seconds", 1) * FRAMES))}
        args = [x for k, v in {**value, **cost}.items() for x in (f"--{k}", str(v))]
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", *args, *(["--name", shown] if shown else []))

    for _, name, spec in D.fighters(design) + D.structures(design):
        unit(name, spec["name"], **{"shields": 0, **{k: v for k, v in spec.items() if k in ("hp", "shields", "armor", "ore", "gas", "seconds")}})
        if name == "Terran Siege Tank (Tank Mode)":
            unit(SIEGE, spec["name"], hp=spec["hp"], shields=0, armor=spec["armor"])
    kit = D.TOWNS[design["town"]["kit"]]
    unit(kit["worker"], design["town"]["worker"], ore=50, seconds=12.6)
    unit(design["choose"]["unit"], text["chooser"])
    unit(design["inns"]["town"]["unit"], inn_sign(design))      # 영웅이 돈을 내고 일어나는 곳이라 값이 이름에 보인다
    unit(design["inns"]["camp"]["unit"], design["inns"]["camp"]["name"])
    unit(design["raids"]["rift"], text["rift"])
    unit(D.BEACON, text["beacon"])
    for z in design["zones"][:-1]:
        unit(z["gate"]["unit"], text["gate"])
    known = {n for _, n, _ in D.structures(design) + D.fighters(design)}
    for lab in sorted({u for c in design["heroes"]["classes"] for u in D.lab_gifts(stats, c)} - known):
        unit(lab, text["lab"])
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)      # 피해를 적기 전에만 돌린다
    cost = design["heroes"]["cost"]
    for up in sorted({u for c in design["heroes"]["classes"] for u in D.upgrades_of(stats, c)}):
        cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off", "--minerals", "0", "--mineral-factor", "0",
                 "--gas", str(cost["first"] - D.START_LEVEL * cost["step"]), "--gas-factor", str(cost["step"]), "--time", "1", "--time-factor", "0")
    patch(cli, design, stats)


def read_back(path, design, stats) -> list:
    """저장한 맵을 다시 읽어 설계와 다른 능력치를 적는다."""
    raw, bad = chk_of(path), []
    pos = sections(raw)[b"UNIx"]
    short = lambda at: struct.unpack_from("<H", raw, pos + at)[0]
    for where, name, spec in D.fighters(design) + D.structures(design):
        n = stats[name]["id"]
        have = {"기본값 사용": raw[pos + n], "hp": struct.unpack_from("<I", raw, pos + 228 + 4 * n)[0] / 256, "shields": short(228 * 5 + 2 * n),
                "armor": raw[pos + 228 * 7 + n], "build_time": short(228 * 8 + 2 * n), "ore": short(228 * 10 + 2 * n), "gas": short(228 * 12 + 2 * n)}
        want = {"기본값 사용": 0, "hp": spec["hp"], "shields": spec.get("shields", 0), "armor": spec["armor"], "ore": spec.get("ore", 0), "gas": spec.get("gas", 0),
                "build_time": max(1, round(spec.get("seconds", 1) * FRAMES))}
        bad += [f"{where} {name}: {k} 가 설계 {want[k]}, 맵 {have[k]}" for k in want if have[k] != want[k]]
    for w, (amount, bonus) in weapon_table(design, stats).items():
        have = short(228 * 16 + 2 * w), short(228 * 16 + 260 + 2 * w)
        if have != (amount, bonus):
            bad.append(f"무기 {w}: 피해가 설계 {(amount, bonus)}, 맵 {have}")
    inn = scmap.Cli(path).run("unitdef", "get", path, str(stats[design["inns"]["town"]["unit"]]["id"]))
    if inn_sign(design) not in inn:
        bad.append(f"마을 여관의 이름에 부활 값이 없습니다: {inn_sign(design)}")
    return bad


# --- 조립 ---

def build(out, design, stats, extra_triggers="", extra_objects=None, tries=1, say=lambda line: None, draft=None, measured=False) -> dict:
    """설계를 재고 맵을 만든다. measured 는 난이도를 이미 잰 설계일 때만 켠다.

    draft 를 주면 거절될 때 지형과 놓인 것만 그 경로에 남긴다. 놀 수 있는 맵이 아니다.
    """
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    extra, found = extra_objects or {}, {}
    D.check(design, stats)
    tmp, n, ground, text = out + ".part.scx", design["players"], design["terrain"], design["text"]
    try:
        (wide, high), tileset = design["size"], ground["tileset"]
        cli = scmap.new_map(tmp, wide, high, tileset, terrain=ground["base"], melee=False)
        terrain.draw(cli, design)
        scmap.settle_tile_variants(cli, tileset, ground.get("seed", 1))
        grid, floor = scmap.walk_grid(cli, tileset, 0, 0, wide, high), terrain.build_grid(cli, tileset, (wide, high))
        plan = None
        try:
            plan = terrain.layout(design, stats, grid, floor)
        except Rejected as e:
            found["자리"] = e.reasons
        if plan:
            found["지형"] = terrain.looks(design, cli, plan["area"], plan["busy"])
            if not measured and not found["지형"]:
                found["난이도"], lines = play.judge(design, stats, plan, tries)
                for line in lines:
                    say(line)
        if any(found.values()):
            if draft:
                cli.set_map_name("쓰면 안 되는 맵 (지형만)", "설계가 거절됐습니다. 지형을 보는 용도입니다")
                if plan:
                    terrain.paste(cli, [f"unit {x} {y} {stats[u]['id']} {p - 1} 100 100 100 0 0 0 -1 nydus" for u, x, y, p, _ in plan["units"]])
                os.replace(tmp, draft)
            raise Rejected(found)
        terrain.decorate(cli, design, plan["busy"], ground.get("doodads", 400))
        words = rules.words_of(design)
        shown = rules.fill(text["title"], **words)
        for name, code in rules.COLORS.items():      # 맵 찾기 화면은 색 표가 다르다: 노랑과 초록 자리의 코드가 바뀐다
            shown = shown.replace("{%s}" % name, "" if name == "기본" else chr(code))
        cli.set_map_name(shown, rules.plain(text["description"], **words).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [7, 8], "terran", "zerg")
        # P7 은 처음부터 사람과 한편이어야 첫 순간에 서로 안 때린다
        cli.edit("player", "set", tmp, "7", "--race", "terran", "--slot", "computer", "--force", "1")
        for force, key in ((1, "people"), (2, "foes")):
            cli.edit("force", "set", tmp, str(force), "--name", text["forces"][key], "--random-allies", "on", "--allied-victory", "on",
                     "--shared-vision", "on", "--randomize-start", "off")
        set_units(cli, design, stats)
        more = [(u["unit"], int(u["at"][0] * 32 + 16), int(u["at"][1] * 32 + 16), u.get("owner", 12), u.get("invincible", False)) for u in extra.get("units", [])]
        rows = list(plan["boxes"].items()) + [(row["name"], [int(v * 32) for v in row["box"]]) for row in extra.get("locations", [])]
        ore = lambda name: design["town"]["ore_each"] if name.startswith(("Mineral", "Vespene")) else 0
        terrain.paste(cli, [f"unit {x} {y} {stats[name]['id']} {owner - 1} 100 100 100 {ore(name)} 0 {16 if safe else 0} -1 nydus"
                            for name, x, y, owner, safe in plan["units"] + more]
                      + [f"location {int(b[0])} {int(b[1])} {int(b[2])} {int(b[3])} 0 {key}" for key, b in rows])
        script = rules.Script(design, stats, extra_triggers, [u["unit"] for u in extra.get("units", [])])
        cli.apply_triggers(script.build())
        cli.apply_briefing(rules.briefing(design))
        for line in spawn_spots.nudge(tmp):
            say(line)
        bad = read_back(tmp, design, stats)
        if bad:
            raise Rejected({"저장한 맵이 설계와 다름": bad})
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"slots": script.var, "plan": plan}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일. 없으면 무엇을 정해야 하는지 알려 준다")
    ap.add_argument("--extra-triggers", help="골격 트리거 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", help="더할 로케이션과 유닛 (NOTES.md 의 '더 얹을 때')")
    ap.add_argument("--tries", type=int, default=1, help="난이도를 잴 때 되풀이할 수. 기준 가까이에서 흔들리면 2~3으로 올려 다시 잰다")
    ap.add_argument("--check", action="store_true", help="재기만 하고 맵은 만들지 않는다")
    ap.add_argument("--draft", action="store_true", help="거절돼도 지형을 볼 수 있게 '<이름>-쓰지말것.scx' 를 남긴다")
    ap.add_argument("--show-names", action="store_true", help="추가 트리거에서 쓸 칸 이름과 로케이션을 보인다")
    args = ap.parse_args(argv)
    if not args.design:
        print(D.GUIDE, file=sys.stderr)
        return 2
    try:
        design, stats = copy.deepcopy(D.load(args.design)), D.unit_stats()
        extra = open(args.extra_triggers, encoding="utf-8").read() if args.extra_triggers else ""
        things = D.load(args.extra_objects) if args.extra_objects else {}
        if args.show_names:
            D.check(design, stats)
            for key, unit in rules.allot(design, stats, [u["unit"] for u in things.get("units", [])]).items():
                print(f"{key:<12} {unit}")
            print("로케이션:", ", ".join(play.flat_plan(design, stats)["boxes"]))
            return 0
        if args.check:
            with tempfile.TemporaryDirectory() as d:
                build(os.path.join(d, "check.scx"), design, stats, extra, things, args.tries, say=print)
            print("기준에 모두 맞습니다")
            return 0
        if not args.out:
            ap.error("만들 맵 경로가 필요합니다")
        draft = re.sub(r"\.scx$", "-쓰지말것.scx", args.out) if args.draft else None
        if draft and os.path.exists(draft):
            os.unlink(draft)
        build(args.out, design, stats, extra, things, args.tries, say=print, draft=draft)
    except (ValueError, KeyError, CliError) as e:
        print(f"실패: {e if not isinstance(e, KeyError) else f'설계에 {e} 가 없습니다'}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
