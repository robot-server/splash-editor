#!/usr/bin/env python3
"""거점을 맡는 사람과 영웅을 키우는 사람이 역할을 나눠 구역을 여는 협동 RPG 맵의 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx [--against 앞설계.json] [--extra-triggers 더할것.txt] [--extra-objects 더할것.json] [--draft]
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
import likeness  # noqa: E402
import play      # noqa: E402
import rules     # noqa: E402
import scmap     # noqa: E402
import spawn_spots  # noqa: E402
import terrain   # noqa: E402
from design import CliError, Rejected  # noqa: E402

FRAMES = 23.81                # Fastest 의 1초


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
    """무기 번호 -> (0단계 피해, 한 단계의 몫)."""
    out = {}
    for _, unit, spec in D.fighters(design):
        if "damage" in spec:
            for w in D.weapons(stats, unit):
                out[w] = (spec["damage"] * 3 // 2 if w == 27 else spec["damage"], spec.get("bonus", 0))      # 시즈 모드는 반만큼 더 세다
    return out


def buttons(design) -> set:
    """사람이 뽑거나 지을 수 있는 것."""
    out = set()
    for b in D.bases(design):
        out |= {*b["troops"], *D.built(b)} | ({D.RACES[b["race"]][1]} if "mine" in b else set())
        out |= {u for u, s in b["buildings"].items() if u == "Zerg Overlord" and "ore" in s}
    return out


def techs(design, stats) -> set:
    """여는 기술: 나오는 유닛이 쓰고, 숨거나 마법을 쓰는 것이 아닌 것. 마법으로만 싸우는 병사의 마법은 연다."""
    ours = {stat for b in D.bases(design) for stat in b["troops"]} | {c["unit"] for c in D.heroes(design)["classes"]}
    ours |= {s["unit"] for b in D.bases(design) for s in (b.get("leader"), D.heir(b)) if s}
    ids = {D.NUMBER[u] for u in ours}
    return {t for t in D.OPEN_TECH if ids & set(D.B.TFREE.get(t, []))} | ({5} if D.TANK in ours else set()) \
        | {t for table in (D.B.TFREE, D.B.TUSE) for t, who in table.items() if t != 23 and {D.NUMBER[u] for u in D.casters(design, stats)} & set(who)}


def upgrades(design, stats) -> dict:
    """여는 업그레이드: 번호 -> (끝 단계, 시작 단계). 공격과 방어는 안 적으면 0단계에서 255단계까지다."""
    h, out = D.heroes(design), {}
    for c in h["classes"]:
        attack, armor = D.upgrades_of(stats, c["unit"])
        out.update({u: D.levels(design)[k] for u, k in ((attack, "attack"), (armor, "armor")) if u is not None and D.levels(design)[k][0]})
    for unit in [*[c["unit"] for c in h["classes"]], *D.troops(design)]:
        out.update({up: (1, 1) for up in D.WITH.get(unit, [])})
    return out


def patch(cli, design, stats) -> None:
    """생산, 기술, 업그레이드를 모두 막고 쓰는 것만 연다. CLI 에 기본값 표와 피해를 정하는 명령이 없어 CHK 를 고친다."""
    raw = bytearray(chk_of(cli.path))
    where, everyone = sections(raw), range(design["players"])
    stock = {name: bytes(raw[where[name] + at:where[name] + at + size]) for name, at, size in ((b"PTEx", 1056, 88), (b"PUPx", 1464, 122))}      # 새 맵의 기본값
    pos = where[b"PUNI"]
    raw[pos:pos + 2964] = bytes(2964)
    raw[pos + 2964:pos + 2964 + 2736] = b"\1" * 2736
    for unit in buttons(design):
        for p in everyone:
            raw[pos + p * 228 + stats[unit]["id"]] = 1
            raw[pos + 2964 + p * 228 + stats[unit]["id"]] = 0
    for side, seats in (("ours", [*everyone, 6]), ("foes", [7])):      # 탄이 막혀 있으면 트리거로도 안 채워진다
        for unit in D.ammo(design, side):
            for p in seats:
                raw[pos + p * 228 + stats[D.F.AMMO[unit]]["id"]], raw[pos + 2964 + p * 228 + stats[D.F.AMMO[unit]]["id"]] = 1, 0
    pos = where[b"PTEx"]
    raw[pos:pos + 1144] = bytes(1144)
    raw[pos + 1144:pos + 1144 + 528] = b"\1" * 528
    for tech in techs(design, stats):
        for p in [*everyone, 6]:
            raw[pos + p * 44 + tech] = raw[pos + 528 + p * 44 + tech] = 1
            raw[pos + 1144 + p * 44 + tech] = 0
    pos = where[b"PUPx"]
    raw[pos:pos + 1586] = bytes(1586)
    raw[pos + 1586:pos + 1586 + 732] = b"\1" * 732
    for up, (top, now) in upgrades(design, stats).items():
        for p in [*everyone, 6]:                 # 빈자리를 맡는 P7 도 같은 단계에서 시작한다
            raw[pos + p * 61 + up], raw[pos + 732 + p * 61 + up], raw[pos + 1586 + p * 61 + up] = (top if p != 6 else now), now, 0
    if D.lairs(design):                          # 적의 AI 는 제 종족의 것을 모두 뽑고 연구한다. 못 하는 것이 있으면 AI 가 거기서 멈출 수 있다
        for x in D.lairs(design):
            for unit in D.natives(stats, x["race"]):
                raw[where[b"PUNI"] + 7 * 228 + stats[unit]["id"]], raw[where[b"PUNI"] + 2964 + 7 * 228 + stats[unit]["id"]] = 1, 0
        pos = where[b"PTEx"]
        raw[pos + 7 * 44:pos + 8 * 44], raw[pos + 528 + 7 * 44:pos + 528 + 8 * 44], raw[pos + 1144 + 7 * 44:pos + 1144 + 8 * 44] = stock[b"PTEx"][:44], stock[b"PTEx"][44:], bytes(44)
        pos = where[b"PUPx"]
        raw[pos + 7 * 61:pos + 8 * 61], raw[pos + 732 + 7 * 61:pos + 732 + 8 * 61], raw[pos + 1586 + 7 * 61:pos + 1586 + 8 * 61] = stock[b"PUPx"][:61], stock[b"PUPx"][61:], bytes(61)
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


def inn_name(design, inn) -> str:
    """여관의 유닛 이름. 돈이 드는 것(회복, 부활)은 값이 이름에 보인다."""
    text, h, words = design["text"], D.heroes(design), D.names(design)
    name = D.inn_name(design, inn)
    if inn.get("price"):
        name = rules.plain(text["inn_sign"], **{**words, "name": name, "price": inn["price"]})
    return rules.plain(text["revive_sign"], **{**words, "name": name, "price": h["revive"]["ore"]}) if inn["id"] == h.get("home") and h["revive"].get("ore") else name


def hall_name(design, unit, name) -> str:
    """영웅이 거점에서 일어나면 부활 값은 그 거점의 회관 이름에 보인다."""
    h = D.heroes(design)
    home = next((b for b in D.bases(design) if b["id"] == h.get("home") and D.hall(b) == unit), None)
    return rules.plain(design["text"]["revive_sign"], **{**D.names(design), "name": name, "price": h["revive"]["ore"]}) if home and h["revive"].get("ore") else name


def set_units(cli, design, stats) -> None:
    text, h = design["text"], D.heroes(design)

    def unit(name, shown=None, **spec):
        row, spec = stats[name], {**D.dues(design, stats, name), **spec}
        value = {k: spec.get(k, row[k]) for k in ("hp", "shields", "armor")}
        cost = {"minerals": spec.get("ore", 0), "gas": spec.get("gas", 0), "build-time": max(1, round(spec.get("seconds", 1) * FRAMES))}
        args = [x for k, v in {**value, **cost}.items() for x in (f"--{k}", str(v))]
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", *args, *(["--name", shown] if shown else []))

    pick = lambda spec: {"shields": 0, **{k: v for k, v in spec.items() if k in ("hp", "shields", "armor", "ore", "gas", "seconds")}}
    for _, name, spec in D.fighters(design) + D.structures(design):
        unit(name, hall_name(design, name, spec["name"]), **pick(spec))
        if name == D.TANK:
            unit(D.SIEGE, spec["name"], hp=spec["hp"], shields=0, armor=spec["armor"])
    for b in D.bases(design):
        if "mine" in b:
            w = b["mine"]["worker"]
            unit(D.RACES[b["race"]][1], w["name"], **{k: v for k, v in w.items() if k != "name"})
    for inn in design["inns"]:
        if "base" not in inn:
            unit(inn["unit"], inn_name(design, inn))
    for r in D.raids(design)["rifts"]:
        unit(r["unit"], r["name"])
    unit(design["choose"]["unit"], text["chooser"])
    unit(D.BEACON, text["beacon"])
    if "gate" in design:
        unit(design["gate"]["unit"], text["gate"])
    known = {n for _, n, _ in D.structures(design) + D.fighters(design)}
    for lab in sorted({u for c in h["classes"] for u in D.lab_gifts(stats, c["unit"])} - known):
        unit(lab, text["lab"])
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)      # 피해를 적기 전에만 돌린다
    for up in sorted({u for c in h["classes"] for u in D.upgrades_of(stats, c["unit"]) if u is not None}):
        cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off", "--minerals", "0", "--mineral-factor", "0",
                 "--gas", str(h["cost"]["first"]), "--gas-factor", str(h["cost"]["step"]), "--time", "1", "--time-factor", "0")
    patch(cli, design, stats)


def read_back(path, design, stats) -> list:
    """저장한 맵을 다시 읽어 설계와 다른 능력치를 적는다."""
    raw, bad = chk_of(path), []
    pos = sections(raw)[b"UNIx"]
    short = lambda at: struct.unpack_from("<H", raw, pos + at)[0]
    for where, name, spec in D.fighters(design) + D.structures(design):
        n, due = stats[name]["id"], {**D.dues(design, stats, name), **spec}
        have = {"기본값 사용": raw[pos + n], "hp": struct.unpack_from("<I", raw, pos + 228 + 4 * n)[0] / 256, "shields": short(228 * 5 + 2 * n),
                "armor": raw[pos + 228 * 7 + n], "build_time": short(228 * 8 + 2 * n), "ore": short(228 * 10 + 2 * n), "gas": short(228 * 12 + 2 * n)}
        want = {"기본값 사용": 0, "hp": spec["hp"], "shields": spec.get("shields", 0), "armor": spec["armor"], "ore": due.get("ore", 0), "gas": due.get("gas", 0),
                "build_time": max(1, round(due.get("seconds", 1) * FRAMES))}
        bad += [f"{where} {name}: {k} 가 설계 {want[k]}, 맵 {have[k]}" for k in want if have[k] != want[k]]
    for w, (amount, bonus) in weapon_table(design, stats).items():
        have = short(228 * 16 + 2 * w), short(228 * 16 + 260 + 2 * w)
        if have != (amount, bonus):
            bad.append(f"무기 {w}: 피해가 설계 {(amount, bonus)}, 맵 {have}")
    pos = sections(raw)[b"PUNI"]
    for side, seat in (("ours", 0), ("ours", 6), ("foes", 7)):
        bad += [f"{u}: {seat + 1}번의 {D.F.AMMO[u]} 이 막혀 있어 쏘지 못합니다" for u in D.ammo(design, side) if not raw[pos + seat * 228 + stats[D.F.AMMO[u]]["id"]] or raw[pos + 2964 + seat * 228 + stats[D.F.AMMO[u]]["id"]]]
    for inn in design["inns"]:
        if inn_name(design, inn) not in scmap.Cli(path).run("unitdef", "get", path, str(stats[inn["unit"]]["id"])):
            bad.append(f"inns {inn['id']}: 이름이 맵에 안 들어갔습니다: {inn_name(design, inn)}")
    return bad


# --- 조립 ---

def build(out, design, stats, extra_triggers="", extra_objects=None, tries=1, say=lambda line: None, draft=None, measured=False, notes=None) -> dict:
    """설계를 재고 맵을 만든다. measured 는 난이도를 이미 잰 설계일 때만 켠다.

    draft 를 주면 거절될 때 지형과 놓인 것만 그 경로에 남긴다. 놀 수 있는 맵이 아니다.
    """
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    extra, found, notes = extra_objects or {}, {}, [] if notes is None else notes
    D.check(design, stats, notes)
    tmp, n, ground, text = out + ".part.scx", design["players"], design["terrain"], design["text"]
    try:
        (wide, high), tileset = design["size"], ground["tileset"]
        cli = scmap.new_map(tmp, wide, high, tileset, terrain=None if ground["base"] == terrain.VOID else ground["base"], melee=False)
        terrain.draw(cli, design)
        grid, floor, plan = scmap.walk_grid(cli, tileset, 0, 0, wide, high), terrain.build_grid(cli, tileset, (wide, high)), None
        try:
            plan = terrain.layout(design, stats, grid, floor)
        except Rejected as e:
            found["자리"] = e.reasons
        if plan:
            found["지형"] = terrain.looks(design, cli, plan["area"], plan["busy"], notes)
            if not measured and not found["지형"]:
                found["난이도"], lines = play.judge(design, stats, plan, tries, notes)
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
        words = D.names(design)
        shown = rules.fill(text["title"], **words)
        for name, code in rules.COLORS.items():      # 맵 찾기 화면은 색 표가 다르다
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
        terrain.paste(cli, [f"unit {x} {y} {stats[name]['id']} {owner - 1} 100 100 100 {plan["ore"].get((x, y), 0)} 0 {16 if safe else 0} -1 nydus"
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
    ap.add_argument("--against", action="append", default=[], metavar="설계.json", help="닮았는지 함께 견줄, 앞서 만든 설계")
    ap.add_argument("--extra-triggers", help="골격 트리거 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", help="더할 로케이션과 유닛 (NOTES.md 의 '더 얹을 때')")
    ap.add_argument("--tries", type=int, default=1, help="난이도를 잴 때 되풀이할 수. 기준 가까이에서 흔들리면 2~3으로 올려 다시 잰다")
    ap.add_argument("--check", action="store_true", help="재기만 하고 맵은 만들지 않는다")
    ap.add_argument("--fast", action="store_true", help="난이도를 재지 않는다. 지형과 자리를 다듬을 때만 쓴다")
    ap.add_argument("--draft", action="store_true", help="거절돼도 지형을 볼 수 있게 '<이름>-쓰지말것.scx' 를 남긴다")
    ap.add_argument("--show-names", action="store_true", help="추가 트리거에서 쓸 칸 이름과 로케이션을 보인다")
    args = ap.parse_args(argv)
    if not args.design:
        print(D.GUIDE, file=sys.stderr)
        return 2
    notes = []
    try:
        design, stats = copy.deepcopy(D.load(args.design)), D.unit_stats()
        extra = open(args.extra_triggers, encoding="utf-8").read() if args.extra_triggers else ""
        things = D.load(args.extra_objects) if args.extra_objects else {}
        D.check(design, stats)
        if args.show_names:
            for key, unit in rules.allot(design, stats, [u["unit"] for u in things.get("units", [])]).items():
                print(f"{key:<12} {unit}")
            print("로케이션:", ", ".join(play.flat_plan(design, stats)["boxes"]))
            return 0
        same = likeness.copied(design, args.design, args.against)
        if same:
            raise Rejected({"예시나 앞선 설계와 닮음": same})
        if not args.out and not args.check:
            ap.error("만들 맵 경로가 필요합니다")
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "check.scx") if args.check else args.out
            draft = re.sub(r"\.scx$", "-쓰지말것.scx", args.out) if args.draft and args.out else None
            if draft and os.path.exists(draft):
                os.unlink(draft)
            build(out, design, stats, extra, things, args.tries, say=print, draft=draft, measured=args.fast, notes=notes)
    except (ValueError, KeyError, CliError) as e:
        print(f"실패: {e if not isinstance(e, KeyError) else f'설계에 {e} 가 없습니다'}", file=sys.stderr)
        return 1
    finally:
        for line in dict.fromkeys(notes):
            print("알림:", line)
    print("기준에 모두 맞습니다" if args.check else f"만들었습니다: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
