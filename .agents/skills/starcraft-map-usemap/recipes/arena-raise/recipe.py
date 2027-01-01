"""설계 파일을 받아 상대를 골라 버티며 병사를 키우는 투기장 유즈맵을 만든다.

    python3 recipe.py --design 설계.json --check                품질만 본다(땅은 안 그린다)
    python3 recipe.py --design 설계.json --land 땅.scx           난이도는 안 보고 땅과 놓인 유닛만 그린다
    python3 recipe.py --design 설계.json out.scx [--unit 마린=고스트] [--extra-triggers 글.txt] [--extra-objects 자리.json] [--draft]

정해진 맵은 없다. 설계가 최소 품질에 못 미치면 까닭을 알려 주고 맵을 내보내지 않는다.
SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계하는 법은 NOTES.md.
"""
import argparse
import importlib.util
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
sys.path[:0] = [HERE, os.path.normpath(os.path.join(HERE, "..", "..", "scripts"))]
import fix_names                                            # noqa: E402
import land                                                 # noqa: E402
import quality                                              # noqa: E402
import scmap                                                # noqa: E402
import unit_facts as facts                                  # noqa: E402
import spawn_spots                                          # noqa: E402
from design import KNOW, ORE, STEPS, Design, RecipeError, read_json    # noqa: E402
from triggers import Triggers                               # noqa: E402

SEED = int(os.environ.get("SPLASH_SEED", "7"))
# 세 번 합친 병사 둘을 또 합쳐 나온 일꾼이 지을 수 있는 건물과 거기서 나오는 유닛. 원본은 모두 열려 있다. 기술이 막혀 할 일이 없는 것(메딕, 사이언스 베슬,
# 퀸, 디파일러, 템플러, 컴셋)과 늘 회색으로 남는 것(뮤탈의 변태, 핵)은 뺀다
BUILDS = {0, 1, 2, 3, 5, 7, 8, 11, 12, 32, 58, 37, 38, 39, 41, 42, 43, 47, 60, 61, 64, 65, 66, 69, 70, 71, 72, 73, 83, 84, 85, 106, *range(109, 119), 120,
          122, 123, 124, 125, *range(131, 136), *range(138, 145), 146, 149, *range(154, 168), *range(169, 173)} - {119}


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

def layers(d):
    """설계 폴더의 지형 파일에서 layers(가로, 세로) 를 부른다. [(지형 이름, 칸)] 이고, 이름 앞에 = 가 붙은 것은 네모 칸으로 깐다."""
    path = os.path.join(d.folder, d.map["terrain"])
    if not os.path.exists(path):
        raise RecipeError(f"지형 파일이 없습니다: {path}. land.py 의 함수로 layers(w, h) 를 적으세요.")
    spec = importlib.util.spec_from_file_location("arena_terrain", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.layers(d.width, d.height)


def dress(cli, d):
    """못 걷는 땅과 방 가장자리에 두대드를 놓고 로케이션도 함께 넣는다. 걷는 땅에는 걸을 수 있는 것만 놓는다."""
    rng, kinds = random.Random(SEED), scmap.group_terrain_name(d.map["tileset"])
    walk, grid, pool = scmap.doodad_walk_table(d.map["tileset"]), cli.tiles(0, 0, d.width, d.height), {}
    for item in cli.doodad_catalogue():
        if item["h"] == 1 and item["kind"].endswith("Jungle") or item["kind"].endswith("Compound"):
            continue                             # 정글 풀밭의 한 줄짜리와 사막 건물터의 장식은 바탕색이 달라 네모로 튄다
        if item["w"] * item["h"] <= 30 and (item["kind"] in ("Water", "Tar", "Ice") or walk.get(item["id"], {}).get("walk")):
            pool.setdefault(item["kind"], []).append(item)
    eyes = d.ids["Map Revealer"]
    used = {(x // 32 + a, y // 32 + b) for u, x, y, *_ in d.units() if u != eyes for a in range(-3, 4) for b in range(-3, 4)}
    keep = ("yard", "fresh", "pick", "gate", "bossgate", "stand", "up", "fuse", "foe", "boss", "recruit", "heal", "hire")
    for name, (x0, y0, x1, y1) in d.locations().items():
        if re.sub(r"\d+$", "", name) in keep:
            used |= {(a, b) for a in range(x0 // 32 - 1, x1 // 32 + 2) for b in range(y0 // 32 - 1, y1 // 32 + 2)}
    rows, want = [], d.width * d.height * d.map.get("doodads", 11) // 1000       # doodads 는 1000칸에 놓을 장식의 수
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
        all_layers = layers(d)
        land.paint(cli, all_layers)
    except ValueError as e:
        raise RecipeError(str(e)) from None
    # CLI 는 지형 그림을 아무거나 고르고 그림마다 걷는 칸이 조금 다르다. 같은 설계에서 같은 땅이 나오게 0번 그림으로 맞춘 뒤 흩는다
    cli.paste_tiles(0, 0, [[v >> 4 << 4 for v in row] for row in cli.tiles(0, 0, d.width, d.height)])
    scmap.scatter_tile_variants(cli, d.map["tileset"], random.Random(SEED), 1)
    try:
        land.lay(cli, d.map["tileset"], all_layers, SEED, d.width, d.height)
    except ValueError as e:
        raise RecipeError(str(e)) from None
    dress(cli, d)
    return cli, scmap.walk_grid(cli, d.map["tileset"], 0, 0, d.width, d.height)


def path_of(d):
    """땅을 그려 문에서 병사들이 서는 곳까지 걷는 거리를 잰다. 땅이 아직 없거나 거절되면 None(모의가 어림한다)."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            cli, grid = make_land(d, os.path.join(tmp, "path.scx"))
            bad, path, _notes = quality.look_at_ground(cli, d, grid)
        except (RecipeError, scmap.CliError):
            return None
    return None if bad else path


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, d):
    """유닛 배치, 능력치, 생산, 업그레이드, 기술을 채운다. 나머지 섹션은 건드리지 않는다."""
    table = {name: body for name, body in sections}
    unix = table["UNIx"]
    for row in d.rows():
        for n in d.parts(row["unit"]):
            s = d.stats[str(n)]
            unix[n] = 0                   # 기본값을 쓰지 않으므로 모든 칸을 채운다
            struct.pack_into("<I", unix, 228 + n * 4, (row["hp"] if n == d.ids[row["unit"]] else s["hp"]) * 256)
            struct.pack_into("<H", unix, 228 * 5 + n * 2, row.get("shields", 0))
            unix[228 * 7 + n] = row["armor"]
            if row["unit"] in facts.AMMO and n == d.parts(row["unit"])[-1]:      # 탄(인터셉터, 스캐럽)은 제 몸의 값을 그대로 둔다
                struct.pack_into("<H", unix, 228 * 5 + n * 2, s["shields"])
                unix[228 * 7 + n] = s["armor"]
            struct.pack_into("<H", unix, 228 * 8 + n * 2, s["build_time"])
            struct.pack_into("<H", unix, 228 * 10 + n * 2, min(65535, row.get("price", 0)))      # 정보 화면에 안 나오지만 값과 맞춰 둔다
            struct.pack_into("<H", unix, 228 * 12 + n * 2, 0)
        for gun in d.guns(row["unit"]):
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, row["damage"])
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, 0)
    # 생산 건물도 업그레이드 건물도 없다. 모두 막아 못 쓰는 버튼이 남지 않게 한다
    puni = table["PUNI"]
    puni[228 * 12:228 * 13] = bytes(n in BUILDS for n in range(228)) if d.summits() else bytes(228)      # 세 번 합친 둘을 또 합치면 나오는 일꾼이 건물과 군대를 짓는다
    puni[228 * 13:] = b"\1" * (228 * 12)
    pupx = table["PUPx"]
    pupx[61 * 24:61 * 26] = bytes(61 * 2)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    ptex, burrow = table["PTEx"], {11} if any(r["unit"] == "Zerg Lurker" for r in d.ours()) else set()       # 러커는 땅에 묻혀야 때린다
    ptex[44 * 24:44 * 26] = bytes(n in ({KNOW["tech"][t] for t in d.tech} | burrow) for n in range(44)) * 2        # 설계의 tech 만 처음부터 배운 채로 연다
    ptex[44 * 26:] = b"\1" * (44 * 12)
    plain = {d.ids[n] for n in ("Map Revealer", "Start Location")}
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * safe, 3 if unit in plain else 17 if amount else 7, owner - 1, 100, 100, 100, amount, 0, 0, 16 * safe, 0)
        for n, (unit, x, y, owner, safe, amount) in enumerate(d.units()))      # 앞의 16 은 무적, 17 은 주인과 남은 양을 쓴다는 표시


def read_back(d, path):
    """저장된 맵의 능력치와 시계를 다시 읽어 설계와 견준다. 능력치는 종류마다, 피해는 무기마다 하나뿐이다."""
    chk = path + ".back.chk"
    cli = scmap.Cli(path)
    try:
        cli.run("chk", path, chk)
        with open(chk, "rb") as f:
            table = {name: bytes(body) for name, body in read_sections(f.read())}
        unix, placed = table["UNIx"], table["UNIT"]
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
    bad = []
    for row in d.rows():
        n = d.ids[row["unit"]]
        real = {"기본값": unix[n], "hp": struct.unpack_from("<I", unix, 228 + n * 4)[0] / 256, "shields": struct.unpack_from("<H", unix, 228 * 5 + n * 2)[0],
                "armor": unix[228 * 7 + n]}
        want = {"기본값": 0, "hp": row["hp"], "shields": row.get("shields", 0), "armor": row["armor"]}
        bad += [f"{row['name']} 의 {k}: 설계 {want[k]}, 맵 {v}" for k, v in real.items() if v != want[k]]
        for gun in d.guns(row["unit"]):
            v = struct.unpack_from("<H", unix, 228 * 16 + gun * 2)[0]
            if v != row["damage"]:
                bad.append(f"{row['name']} 의 damage: 설계 {row['damage']}, 맵 {v}")
    rows = [struct.unpack_from("<HHHHHHBBBBI", placed, o + 4) for o in range(0, len(placed) - 35, 36)]
    for shop, prices in d.unseen([(r[0], r[1], r[10]) for r in rows if r[2] == d.ids[ORE] and r[5] & 16]):
        bad.append(f"{shop} 비콘 둘레에 값이 안 보입니다: {', '.join(map(str, prices))}")
    text = cli.trigger_text()
    clocks = {int(n) for n in re.findall(r"Set Countdown Timer\(Set To, (\d+)\)", text)}
    want = {d.rules["prep_time"], *(d.clock(n) for n in range(len(d.foes) + bool(d.bosses)))}
    if not want <= clocks:
        bad.append(f"화면 시계가 설계와 다릅니다: 설계 {sorted(want)}, 맵 {sorted(clocks)}")
    if re.search(r"Memory(?: Masked)?\(", text) and not re.search(r"Memory", d.extra_triggers):
        bad.append("EUD 를 쓰지 않는 레시피인데 맵에 EUD 가 있습니다")
    if bad:
        raise RecipeError("저장된 맵의 수치가 설계와 다릅니다.\n" + "\n".join("  - " + b for b in bad))


def build(d, out, check=True, tell=print, draft=False, land_only=False, against=()):
    """맵을 만든다. 품질이 모자라면 RecipeError 를 내고 아무것도 남기지 않는다. draft 면 눈으로 볼 거절본을 남긴다."""
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        cli, grid = make_land(d, work)
        bad, path, more = quality.look_at_ground(cli, d, grid)
        d.notes += more
        if check:
            tell(f"문에서 병사들이 서는 곳까지 평균 {path:.0f}타일. 싸움을 모의로 돌려 봅니다.")
            bad += quality.look_at_games(d, path, tell) + quality.copied(d, against)
        if bad and not draft and not land_only:
            quality.refuse(bad)
        cli.set_map_name(d.fill(d.texts["title"]), d.fill(d.texts["description"]))
        scmap.setup_usemap_players(cli, len(d.seats), [8], d.map.get("race", "terran"), d.map.get("foe_race", "zerg"))
        for n, name in enumerate(d.texts["forces"], 1):
            cli.edit("force", "set", work, str(n), "--name", d.fill(name), "--random-allies", "off")
        cli.edit("unitdef", "sync-weapons", work, install())
        for row in [*d.rows(), d.picker]:
            cli.edit("unitdef", "set", work, row["unit"], "--name", d.fill(row["name"]))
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
        for line in spawn_spots.nudge(work):
            tell("자리를 조금 옮겼습니다: " + line)
        fix_names.apply(work)     # 지은 이름이 게임에 나오게 한다
        read_back(d, work)
        if land_only:
            os.replace(work, out)
            return bad
        if bad:
            out = os.path.splitext(out)[0] + "-거절됨-쓰지마세요.scx"
            os.replace(work, out)
            tell(f"눈으로 볼 거절본을 남겼습니다: {out}")
            quality.refuse(bad)
        os.replace(work, out)
        for note in dict.fromkeys(d.notes):
            tell("볼 것: " + note)
        tell(f"남은 죽음 수 칸: 사람 {len(t.pools[True])}개, P8 {len(t.pools[False])}개. 스위치는 쓰지 않는다. 로케이션 {len(d.locations())}개, 트리거 {len(t.out) + 3}개.")
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 설계와 난이도만 본다")
    p.add_argument("--land", action="store_true", help="난이도를 재지 않고 땅만 본다. 어긋난 자리를 알려 주고, 눈으로 볼 맵(이름에 땅만 이라고 적힌다)을 남긴다")
    p.add_argument("--unit", action="append", default=[], metavar="지금유닛=새유닛", help="설계의 유닛 하나를 바꾼다(영문 이름이나 한국어 이름)")
    p.add_argument("--extra-triggers", help="맨 뒤에 붙일 트리거 글")
    p.add_argument("--extra-objects", help="더할 로케이션과 유닛 JSON")
    p.add_argument("--against", action="append", default=[], metavar="설계.json", help="예시 말고 이 설계와도 닮았는지 본다")
    p.add_argument("--draft", action="store_true", help="거절돼도 지형을 볼 수 있게 이름에 거절됨을 적은 맵을 남긴다")
    args = p.parse_args()
    if not args.design:
        raise RecipeError(STEPS)
    if any("=" not in r for r in args.unit):
        raise RecipeError("--unit 은 지금유닛=새유닛 꼴로 적어 주세요.")
    if not args.check and (not args.out or not args.out.lower().endswith(".scx")):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    more = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            more = f.read()
    began = time.time()
    d = Design(args.design, unit_table(), swaps=dict(r.split("=", 1) for r in args.unit),
               extra=read_json(args.extra_objects) if args.extra_objects else None, extra_triggers=more)
    if args.check:
        path = path_of(d)
        if path is None:
            print("땅이 아직 안 되어 걷는 거리를 어림했습니다. --land 로 땅을 먼저 보세요.")
        bad = quality.look_at_games(d, path) + quality.copied(d, args.against)
        for note in dict.fromkeys(d.notes):
            print("볼 것: " + note)
        quality.refuse(bad)
        print(f"통과했습니다({time.time() - began:.0f}초). 맵을 만들어도 됩니다.")
        return
    if args.land:
        out = os.path.splitext(args.out)[0] + "-땅만-쓰지마세요.scx"
        bad = build(d, out, check=False, land_only=True)
        print(f"눈으로 볼 맵: {out} ({time.time() - began:.0f}초)")
        if bad:
            raise RecipeError("땅을 고쳐야 합니다.\n" + "\n".join(f"  - {b}" for b in bad))
        print("땅은 통과했습니다.")
        return
    build(d, args.out, draft=args.draft, against=args.against)
    print(f"상대 {len(d.foes)}개, 갈래 {len(d.classes)}개, 보스 {len(d.bosses)}종 → {args.out} ({time.time() - began:.0f}초)")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
