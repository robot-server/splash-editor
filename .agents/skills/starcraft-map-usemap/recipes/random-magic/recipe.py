"""설계 파일을 받아 랜덤 부대와 랜덤 마법으로 막는 유즈맵을 만든다.

    python3 recipe.py --design 설계.json out.scx [--role ling=히드라] [--extra-triggers 글.txt] [--extra-objects 자리.json] [--options 선택.json]
        [--against 먼저_만든_설계.json] [--draft]

정해진 맵은 없다. 설계가 최소 품질에 못 미치면 까닭을 알려 주고 맵을 내보내지 않는다.
SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계하는 법은 NOTES.md.
"""
import argparse
import json
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import land                                                 # noqa: E402
import likeness                                                 # noqa: E402
import quality                                              # noqa: E402
import scmap                                                # noqa: E402
from design import COOLDOWN, CORE, KNOW, MISSILE, SECONDS, STEPS, Design, RecipeError, plain, read_json     # noqa: E402
from simulate import Ground                                 # noqa: E402
from triggers import Triggers                               # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402

FRAMES = 23.81


def install():
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return path


def unit_table():
    """설치본 units.dat·weapons.dat 를 읽는다."""
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


# --- 지형 ---

def dress(cli, d, seed=11):
    """절벽 위와 물, 길가에 두대드를 놓고 로케이션도 함께 넣는다. 걷는 땅에는 걸을 수 있는 것만 놓는다."""
    rng, kinds = random.Random(seed), scmap.group_terrain_name(d.map["tileset"])
    walk, grid, pool = scmap.doodad_walk_table(d.map["tileset"]), cli.tiles(0, 0, d.width, d.height), {}
    for item in cli.doodad_catalogue():
        if item["w"] * item["h"] <= 30 and (item["kind"] == "Water" or walk.get(item["id"], {}).get("walk")):
            pool.setdefault(item["kind"], []).append(item)
    used = {(x // 32 + a, y // 32 + b) for u, x, y, _o, _s in d.units() if u != 101 for a in range(-3, 4) for b in range(-3, 4)}
    used |= {(x + a, y + b) for x, y in d.places["towers"] for a in range(-1, 12) for b in range(-1, 9)}
    # 부대가 나오거나 적이 나오는 곳, 뽑는 방에는 놓지 않는다
    p = d.places
    clear = [p["camp"], *p["gates"], *([p["goal"]] if d.aim == "goal" else []), *([[*p["hall"], 8, 6], *(pen["at"] for _r, _k, pen in d.pens)] if not d.auto else []),
             *([p["portal"], *([*r["enter"], 6, 4] for r in p["rooms"])] if d.rules["draw"] == "rooms" else []), *([x, y, 5, 5] for x, y in p.get("shop", []))]
    used |= {(a, b) for x0, y0, x1, y1 in map(d.box, clear) for a in range(x0 // 32, x1 // 32 + 1) for b in range(y0 // 32, y1 // 32 + 1)}
    rows, want = [], round(d.width * d.height / 80 * d.map.get("decor", 1))
    for _ in range(want * 40):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, d.width - 6), rng.randrange(1, d.height - 5)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool:
            continue
        item = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(item["w"]) for j in range(item["h"])}
        if cells & used or any(a >= d.width or b >= d.height or kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + item['w'] * 16} {y * 32 + item['h'] * 16} {item['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    rows += [f"location {x0} {y0} {x1} {y1} 0 {name}" for name, (x0, y0, x1, y1) in d.locations().items()]
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{d.width} {d.height}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None


def make_land(d, path):
    """땅을 그리고 걷기 격자를 돌려준다."""
    cli = scmap.new_map(path, d.width, d.height, d.map["tileset"], d.map["base"], melee=False, install=install())
    try:
        land.paint(cli, d.terrain())
    except ValueError as e:
        raise RecipeError(str(e)) from None
    # CLI 는 지형 그림을 아무거나 고르고 그림마다 걷는 칸이 조금 다르다. 같은 설계에서 같은 땅이 나오게 0번 그림으로 맞춘 뒤 흩는다
    cli.paste_tiles(0, 0, [[v >> 4 << 4 for v in row] for row in cli.tiles(0, 0, d.width, d.height)])
    spec = d.tiles()
    if spec:
        try:
            land.lay(cli, d.map["tileset"], spec, d.width, d.height)
        except ValueError as e:
            raise RecipeError(str(e)) from None
    scmap.scatter_tile_variants(cli, d.map["tileset"], random.Random(5), 1)
    dress(cli, d)
    return cli, scmap.walk_grid(cli, d.map["tileset"], 0, 0, d.width, d.height)


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def definitions(d):
    """유닛 번호 → 바꿀 능력치. 적지 않은 것은 게임 기본값 그대로다."""
    out = {}
    for unit, row in d.numbers().items():
        guns = {g: row["damage"] for g in d.guns(unit)} if "damage" in row else {}
        for n in d.parts(unit):
            out[n] = {"hp": row.get("hp"), "shields": row.get("shields"), "armor": row.get("armor"), "guns": guns}
        if unit == "Terran Siege Tank (Tank Mode)":          # 시즈를 해도 같은 몸이다
            out[d.ids["Terran Siege Tank (Siege Mode)"]] = {"hp": row.get("hp"), "armor": row.get("armor"), "guns": {}}
    for name, (unit, _key, _need) in d.buttons.items():
        out.setdefault(d.ids[unit], {"guns": {}}).update(minerals=d.cost(name), seconds=d.rules["press_time"])
    build = d.rules.get("build") or {}
    for unit in d.workers():
        out.setdefault(d.ids[unit], {"guns": {}}).update(minerals=d.prices[unit], seconds=build.get("seconds", 10))
    if d.nuke():
        out[d.ids[MISSILE]] = {"minerals": d.nuke()["price"], "seconds": d.nuke()["seconds"], "guns": {}}
    return out


def fill_tables(sections, d):
    """유닛 배치, 능력치, 생산 목록, 업그레이드, 기술을 채운다. 나머지 섹션은 건드리지 않는다."""
    table = {name: body for name, body in sections}
    unix = table["UNIx"]
    for n, row in definitions(d).items():
        s = d.stats[str(n)]
        unix[n] = 0                   # 기본값을 쓰지 않으므로 모든 칸을 채운다
        def pick(key, default):
            return default if row.get(key) is None else row[key]
        struct.pack_into("<I", unix, 228 + n * 4, pick("hp", s["hp"]) * 256)
        struct.pack_into("<H", unix, 228 * 5 + n * 2, pick("shields", s["shields"]))
        unix[228 * 7 + n] = pick("armor", s["armor"])
        struct.pack_into("<H", unix, 228 * 8 + n * 2, max(1, round(row["seconds"] * FRAMES)) if "seconds" in row else s["build_time"])
        struct.pack_into("<H", unix, 228 * 10 + n * 2, pick("minerals", s["minerals"]))
        struct.pack_into("<H", unix, 228 * 12 + n * 2, 0 if "minerals" in row else s["gas"])
        for gun, damage in row["guns"].items():
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, damage)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, 0)
    # 생산은 마법 버튼, 일꾼이 지을 것, 핵만 열고 나머지는 모두 막는다. 트리거의 Create Unit 은 이 표를 보지 않는다
    able = {d.ids[b[0]] for b in d.buttons.values()} | {n for n, row in definitions(d).items() if "minerals" in row}
    puni = table["PUNI"]
    puni[228 * 12:228 * 13] = bytes(int(i in able) for i in range(228))
    puni[228 * 13:] = b"\1" * (228 * 12)
    pupx = table["PUPx"]              # 업그레이드 건물이 없으므로 모두 막는다
    pupx[61 * 24:61 * 26] = bytes(61 * 2)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    # 기술은 부대에 나오는 유닛이 쓰는 것만 배운 채로 연다
    known = {t for s in d.squads.values() for u in s["units"] for t in KNOW["skills"].get(u, [])}
    ptex = table["PTEx"]
    for i in range(44):
        ptex[44 * 24 + i] = ptex[44 * 25 + i] = int(i in known)
    ptex[44 * 26:] = b"\1" * (44 * 12)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * safe, 3 if unit in (101, 214) else 7, owner - 1, 100, 100, 100, 0, 0, 0,
                    16 * safe, 0) for n, (unit, x, y, owner, safe) in enumerate(d.units()))      # 16 은 무적


def read_back(d, chk):
    """저장된 맵의 능력치를 다시 읽어 모의가 쓴 값과 견준다. 유닛 능력치는 종류마다, 피해는 무기마다 하나뿐이다."""
    with open(chk, "rb") as f:
        unix = {name: bytes(body) for name, body in read_sections(f.read())}["UNIx"]
    bad = []
    for unit in dict.fromkeys([*d.fighters(), d.mage["unit"]]):
        want, given = d.details(unit), d.numbers().get(unit, {})
        for n in d.parts(unit)[:1]:
            s, default = d.stats[str(n)], unix[n]
            real = {"hp": s["hp"] if default else struct.unpack_from("<I", unix, 228 + n * 4)[0] / 256,
                    "shield": s["shields"] if default else struct.unpack_from("<H", unix, 228 * 5 + n * 2)[0],
                    "armor": s["armor"] if default else unix[228 * 7 + n]}
            bad += [f"{unit} 의 {k}: 설계 {want[k]}, 맵 {v}" for k, v in real.items() if v != want[k]]
        for gun in d.guns(unit):
            damage = struct.unpack_from("<H", unix, 228 * 16 + gun * 2)[0]
            if "damage" in given and damage != given["damage"]:
                bad.append(f"{unit} 의 damage: 설계 {given['damage']}, 맵 {damage}")
        gun = next((d.stats[str(i)] for i in d.parts(unit) if d.stats[str(i)]["ground_weapon"] != 130), None)
        if gun and "damage" not in given and struct.unpack_from("<H", unix, 228 * 16 + gun["ground_weapon"] * 2)[0] != gun["ground_damage"]:
            bad.append(f"{unit} 의 damage: 게임 기본값 {gun['ground_damage']} 이어야 하는데 맵은 다릅니다")
    for name, (unit, _key, _need) in d.buttons.items():
        n = d.ids[unit]
        price, real = d.cost(name), struct.unpack_from("<H", unix, 228 * 10 + n * 2)[0]
        frames, wait = max(1, round(d.rules["press_time"] * FRAMES)), struct.unpack_from("<H", unix, 228 * 8 + n * 2)[0]
        if real != price:
            bad.append(f"{name} 버튼({unit})의 값: 설계 {price}, 맵 {real}")
        if wait != frames:
            bad.append(f"{name} 버튼({unit})의 시간(프레임): 설계 {frames}, 맵 {wait}")
    if bad:
        raise RecipeError("저장된 맵의 수치가 설계와 다릅니다.\n" + "\n".join("  - " + b for b in bad))


def read_clock(d, triggers):
    """저장된 맵의 트리거 글에서 화면 시계와 안내문의 초를 다시 읽어 견준다. 마법이 이어지는 시간은 시계가 없으니 뺀다."""
    want = 0 if d.auto else d.rules["draw_time"]
    clocks = [int(n) for n in re.findall(r"Set Countdown Timer\(Set To, (\d+)\)", triggers)]
    bad = [f"화면 시계가 {n} 에서 시작합니다. rules.draw_time 은 {want} 입니다" for n in sorted(set(clocks) - {0, want})]
    drawing = 0 if d.auto else sum(d.picks(row) > 0 for row in d.rounds)
    if clocks.count(want) < drawing:
        bad.append(f"화면 시계를 {want} 로 맞추는 라운드가 {clocks.count(want)}개뿐입니다. 뽑는 라운드는 {drawing}개입니다")
    tips = [plain(d.tip(s)) for s in d.spells] + ([plain(d.slow_says(k)) for k in ("on", "off")] if d.slow else [])
    mine = [plain(t) for t in re.findall(r'"([^"]*)"', d.extra_triggers)]      # 더 얹은 트리거의 글은 뽑는 시계와 상관없다
    for text in dict.fromkeys(re.findall(r'"([^"]*초[^"]*)"', triggers)):
        said = plain(text)
        if said in mine or any(t in said for t in tips):
            continue
        bad += [f"글은 {n}초인데 화면 시계는 {want} 에서 시작합니다: {said.strip()[:40]}" for n in SECONDS.findall(said) if float(n) != want]
    if bad:
        raise RecipeError("저장된 맵의 글과 화면 시계가 어긋납니다.\n" + "\n".join("  - " + b for b in bad))


def read_slow(d, triggers):
    """저장된 맵의 EUD 가 설계와 같은지 본다. 적의 무기마다 느린 값과 원래 값이 하나씩, 그 밖에는 하나도 없어야 한다."""
    lines = re.findall(r"^\s*Set Memory Masked\((\d+), Set To, (\d+), 0x([0-9A-Fa-f]+)\);", triggers, re.M)
    want = sorted((COOLDOWN + gun // 4, frames << gun % 4 * 8, 0xFF << gun % 4 * 8) for gun, both in d.slow_guns().items() for frames in both)
    found = sorted((int(a), int(b), int(c, 16)) for a, b, c in lines)
    every = len(re.findall(r"Memory(?: Masked)?\(", triggers)) - len(re.findall(r"Memory(?: Masked)?\(", d.extra_triggers))
    if found != want or every != len(want):
        raise RecipeError(f"저장된 맵의 EUD 가 설계와 다릅니다. 설계 {len(want)}줄, 맵 {every}줄: {found} / {want}")


def shown_names(d):
    """맵에 보이는 유닛 이름."""
    t = d.texts
    ours = {u for s in d.squads.values() for u in s["units"]}
    out = {d.tower["unit"]: t["tower_name"], d.mage["unit"]: d.mage["name"],
           **{b[0]: s["name"] if d.choose else t[k + "_name"] for (k, b), s in zip(d.buttons.items(), d.spells if d.choose else d.buttons)}}
    out |= {x["show"]: f"{x['name']} {x['price']}원" for x in d.rules.get("shop", [])}       # 사기 전에 값이 보이게
    if d.rules["lose"] == "core":
        out[d.rules["core"]["unit"]] = d.rules["core"]["name"]
    out |= {r["unit"]: r["name"] for r in d.foes.values()} | {s["sign"]: s["name"] for s in d.spells if "sign" in s}
    if d.nuke() and "silo_name" in t:
        out["Terran Nuclear Silo"] = t["silo_name"]
    # 부대에 나오는 유닛은 늘 알던 이름이어야 우리를 고를 수 있다. 같은 유닛이 마법 버튼이나 적이어도 이름을 바꾸지 않는다
    out = {k: v for k, v in out.items() if k not in ours}
    return {k: d.fill(v) for k, v in (out | {s["summon"]["unit"]: s["summon"]["name"] for s in d.spells if "summon" in s}).items()}


def sounds(cli, d):
    """스타에 없는 소리를 적으면 게임에서 조용하다."""
    want = {f"sounds.{k}": v for k, v in d.data.get("sounds", {}).items()} | {f"spells.{s['id']}.sound": s["sound"] for s in d.spells if s.get("sound")}
    bad = [f"{k} 는 없는 때입니다. 쓸 수 있는 것: boss, fight, clear, win, lose" for k in d.data.get("sounds", {}) if k not in ("boss", "fight", "clear", "win", "lose")]
    for where, path in want.items():
        try:
            cli.run("has-asset", cli.install, path)
        except scmap.CliError:
            bad.append(f"{where}: 설치본에 {path} 가 없습니다. 스타에 원래 있는 소리를 splash-cli has-asset 으로 찾아 적으세요.")
    return bad


def build(d, out, check=True, tell=print, draft=False):
    """맵을 만든다. 품질이 모자라면 RecipeError 를 내고 아무것도 남기지 않는다. draft 면 눈으로 볼 거절본을 남긴다."""
    if d.slow:
        tell(f"options.eud_slow 를 켰습니다. 이 맵은 EUD 를 씁니다: 적 무기 {len(d.slow_guns())}개의 공격 간격(weapons.dat cooldown).")
    for line in d.notes():
        tell("참고: " + line)
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        cli, grid = make_land(d, work)
        ground = Ground(grid, d)
        bad = quality.look_at_ground(cli, d, grid, tell) + quality.look_at_path(d, ground, tell) + sounds(cli, d)
        if check and not bad:
            tell("싸움을 모의로 돌려 봅니다.")
            bad = quality.look_at_games(d, ground, tell)
        if bad and not draft:
            quality.refuse(bad)
        cli.set_map_name(d.fill(d.texts["title"]), d.description())
        scmap.setup_usemap_players(cli, len(d.seats), [*([CORE] if d.rules["lose"] == "core" else []), 8], d.map.get("race", "terran"), d.map.get("foe_race", "zerg"))
        for n, name in enumerate(d.texts["forces"], 1):
            cli.edit("force", "set", work, str(n), "--name", d.fill(name), "--random-allies", "off")
        if d.rules["lose"] == "core":
            cli.edit("player", "set", work, "8", "--force", "3")
        cli.edit("unitdef", "sync-weapons", work, install())
        for name, shown in shown_names(d).items():
            cli.edit("unitdef", "set", work, name, "--name", shown)
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, d)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        t = Triggers(d)
        cli.apply_triggers(t.text())
        cli.apply_briefing(t.briefing())
        fix_names.apply(work)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        cli.run("chk", work, chk)
        read_back(d, chk)
        said = cli.trigger_text()
        read_clock(d, said)
        read_slow(d, said)
        if bad:
            out = os.path.splitext(out)[0] + "-거절됨-쓰지마세요.scx"
            os.replace(work, out)
            tell(f"눈으로 볼 거절본을 남겼습니다: {out}")
            quality.refuse(bad)
        os.replace(work, out)
        tell(f"남은 죽음 수 칸: 사람 {len(t.pools[False])}개, P8 {len(t.pools[True])}개. 쓰는 스위치: Switch1~6. 로케이션 {len(d.locations())}개.")
        return ground
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON")
    p.add_argument("--role", action="append", default=[], metavar="역할=유닛", help="적, 소환, 마법사(mage)의 유닛을 바꾼다")
    p.add_argument("--extra-triggers", help="맨 뒤에 붙일 트리거 글")
    p.add_argument("--extra-objects", help="더할 로케이션과 유닛 JSON")
    p.add_argument("--options", help="켤 선택 항목 JSON({\"options\": {...}}). 설계의 options 에 얹는다")
    p.add_argument("--against", action="append", default=[], help="닮았는지 견줄 다른 설계 JSON(먼저 만든 맵). 여러 번 쓸 수 있다")
    p.add_argument("--draft", action="store_true", help="거절돼도 지형을 볼 수 있게 이름에 거절됨을 적은 맵을 남긴다")
    args = p.parse_args()
    if not args.design:
        raise RecipeError(STEPS)
    if not args.out or not args.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if any("=" not in r for r in args.role):
        raise RecipeError("--role 은 역할=유닛 꼴로 적어 주세요.")
    more = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            more = f.read()
    began = time.time()
    options = read_json(args.options) if args.options else {"options": {}}
    if list(options) != ["options"] or not isinstance(options["options"], dict):
        raise RecipeError(f"{args.options} 는 options 한 칸만 담은 파일이어야 합니다.")
    d = Design(args.design, unit_table(), dict(r.split("=", 1) for r in args.role), read_json(args.extra_objects) if args.extra_objects else None, more,
               options=options["options"])
    likeness.refuse(d, args.design, args.against, print)
    build(d, args.out, draft=args.draft)
    print(f"부대 {len(d.squads)}가지, 마법 {len(d.spells)}가지, {len(d.rounds)}라운드 → {args.out} ({time.time() - began:.0f}초)")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
