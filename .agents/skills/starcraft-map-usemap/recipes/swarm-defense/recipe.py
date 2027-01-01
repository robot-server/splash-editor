"""고리 길을 도는 떼가 쌓이기 전에, 저마다 기지를 지어 잡는 협동 맵을 설계 파일로 만든다.

    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check              # 맵 없이 셈과 난이도만 잰다
    python3 recipe.py --design 설계.json --tune 새설계.json    # 적의 체력과 종족마다의 피해를 설계의 난이도에 맞춘다

무엇을 정하는지는 NOTES.md 에 있다. SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다.
칸과 검사는 design.py, 트리거는 flow.py, 땅은 land.py, 모의는 balance.py, 게임의 표는 kit.py 에 있다. 여기서는 맵 파일을 굽는다.
"""
import argparse
import contextlib
import json
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, *[os.pardir] * 2, "scripts")]
import scmap     # noqa: E402
import flow      # noqa: E402
import kit       # noqa: E402
import land      # noqa: E402
from design import Plan, RecipeError, alike, load     # noqa: E402

EXAMPLES = os.path.join(HERE, "examples")


def install():
    if not os.environ.get("SC_INSTALL"):
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return os.environ["SC_INSTALL"]


def unit_table():
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 생산 목록, 업그레이드, 기술. 나머지 섹션은 건드리지 않는다."""
    table, d = dict((n, b) for n, b in sections), plan.design
    unix = table["UNIx"]
    for i, v in plan.definitions().items():
        unix[i] = 0
        struct.pack_into("<I", unix, 228 + i * 4, v["hp"] * 256)
        unix[228 * 7 + i] = min(255, v["armor"])
        for column, n in ((5, v["shields"]), (8, round(v["seconds"] * kit.FRAMES)), (10, v["minerals"]), (12, v["gas"])):
            struct.pack_into("<H", unix, 228 * column + i * 2, n)
        for gun, (one, more) in v["guns"].items():
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, one)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, more)
    ours = {plan.ids[n] for n in plan.open_units()}
    puni = table["PUNI"]
    puni[228 * 12:228 * 13] = bytes(int(i in ours) for i in range(228))
    puni[228 * 13:] = b"\1" * (228 * 12)
    upgx, pupx = table["UPGx"], table["PUPx"]
    shown = {i for race in plan.races for i in plan.ups(race)}
    ready = {i for rows in d["arms"].values() for n in rows for i in kit.READY.get(n, [])}
    for i in range(61):
        u = plan.upgrade(i) if i in shown else None
        pupx[61 * 24 + i], pupx[61 * 25 + i] = (u["levels"], 0) if u else (1, 1) if i in ready else (0, 0)
        if u:
            upgx[i] = 0
            for column, value in enumerate((u["ore"], u["more"], u["gas"], u["more"], round(u["seconds"] * kit.FRAMES), 0)):
                struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    techs = {i for rows in d["arms"].values() for n in rows for i in kit.TECHS.get(n, []) + kit.ARMS[n].get("spell", [])}
    ptex = table["PTEx"]
    for column in range(26):
        ptex[44 * column:44 * (column + 1)] = bytes(int(i in techs) for i in range(44))
    ptex[44 * 26:] = b"\1" * (44 * 12)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, i, 0, 16 if safe else 0, 7 | 16 * bool(ore), owner - 1, 100, 100, 100, ore, 0, 16 if safe else 0, 0, 0)
        for n, (i, x, y, owner, ore, safe) in enumerate(plan.units()))


def compare(plan, path):
    """저장한 맵을 다시 읽어 설계의 칸과 견준다. 넣을 때 쓴 표가 아니라 설계에서 곧바로 셈한다."""
    from compare_maps import load as chk
    import check_buttons
    s, d, wrong = chk(path), plan.design, []
    unix, word = s["UNIx"], lambda b, at: struct.unpack_from("<H", b, at)[0]

    def same(where, want, got):
        if want != got:
            wrong.append(f"{where}: 설계 {want}, 맵 {got}")
    for where, name, f in [(f"foes.{n}", n, f) for n, f in d["foes"].items()] + [(f"mothers[{i}]", m["unit"], m) for i, m in enumerate(plan.mothers) if m["hp"]]:
        i = plan.ids[name]
        same(where, (0, f["hp"], 0, f["armor"]), (unix[i], struct.unpack_from("<I", unix, 228 + i * 4)[0] / 256, word(unix, 228 * 5 + i * 2), unix[228 * 7 + i]))
    for race, rows in d["arms"].items():
        for name, a in rows.items():
            i = plan.ids[name]
            same(f"arms.{race}.{name}", (0, a["minerals"], a["gas"]), (unix[i], word(unix, 228 * 10 + i * 2), word(unix, 228 * 12 + i * 2)))
            ground, air = plan.guns(name)
            for key, gun, want in (("damage", ground, a["damage"]), ("air", air, a["air"] or a["damage"]), ("siege", 27, a["siege"])):
                if want and gun != 130:
                    same(f"arms.{race}.{name}.{key}", list(want), [word(unix, 228 * 16 + gun * 2), word(unix, 228 * 16 + 260 + gun * 2)])
    # 종족을 대기실에서 고르므로 맵에는 본건물이 없다. 종족마다 본건물과 일꾼을 가졌다고 치고 못 쓰는 버튼을 찾는다
    for race in plan.races:
        fake = dict(s)
        fake["UNIT"] = b"".join(struct.pack("<IHHHHHHBBBBIHHII", 1, 0, 0, plan.ids[n], 0, 0, 7, p, 100, 100, 100, 0, 0, 0, 0, 0)
                                for p in range(plan.seats) for n in (kit.HALL[race], kit.WORKER[race], kit.SUPPLY[race]))
        have = check_buttons.reach(fake)
        useless = sorted({f"{b} {kind} {i} {why}" for (b, kind, i, why), _p in have[1].items() if why})
        if useless:
            wrong.append(f"{kit.RACE_KO[race]}에게 못 쓰는 버튼이 있습니다: {', '.join(useless[:6])}")
        # 원래 쓰는 기술까지 막으면 유닛이 망가진다(합체가 막히면 아콘을 못 만든다). 아콘을 안 여는 맵의 하이 템플러만 합체를 막아 둔다
        shut = sorted(f"{t} 번 유닛의 기술 {i}" for (t, i) in have[3] if not (i == 23 and "Protoss Archon" not in d["arms"][race]))
        if shut:
            wrong.append(f"{kit.RACE_KO[race]}이 원래 쓰는 기술이 막혔습니다: {', '.join(shut)}")
        made = {k[2] for k in have[1] if k[1] == "생산"}
        lost = [n for n in d["arms"][race] if plan.ids[n] not in made and "base" not in kit.ARMS[n] and "from_two" not in kit.ARMS[n]]
        if lost:
            wrong.append(f"{kit.RACE_KO[race]}이 만들 길이 없는 유닛: {', '.join(lost)}")
    if wrong:
        raise RecipeError("저장한 맵이 설계와 다릅니다. 맵을 남기지 않습니다.\n- " + "\n- ".join(wrong))


@contextlib.contextmanager
def fixed_tiles(seed):
    old = os.environ.get("SPLASH_SEED")
    os.environ["SPLASH_SEED"] = str(seed)
    try:
        yield
    finally:
        os.environ.pop("SPLASH_SEED")
        if old is not None:
            os.environ["SPLASH_SEED"] = old


def shape_land(plan, work, strict=True):
    ground, floor = plan.land, plan.design["land"]["palette"]["floor"]
    fresh = [scmap.find_cli(), "new", work, str(ground.width), str(ground.height), str(ground.tileset), "--install", install()]
    cli = scmap.Cli(work, install())
    try:
        # rect 로만 깔 때는 붓이 모르는 바닥도 되니, 처음 지형으로 만든 뒤 모두 덮는다
        out = subprocess.run(fresh + ([] if ground.how == "rect" else ["--terrain", floor]), capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if out.returncode:
            raise RecipeError(f"land.palette.floor: {floor} 로 바닥을 깔지 못했습니다. {out.stderr.strip()[-200:]}")
        bad = ground.faults(cli)
        if bad:
            raise RecipeError("- " + "\n- ".join(bad))
        ground.draw(cli)
        taken = set()
        for ores, wells in ground.mines():
            taken |= {(int(x) + i, int(y) + j) for x, y in ores + wells for i in range(-3, 4) for j in range(-2, 3)}
        rows = land.dress(cli, ground, taken, ground.spec["dress"])
        if rows:
            with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
                f.write(f"splash-objects 1\n{ground.width} {ground.height}\n" + "\n".join(rows) + "\n")
                f.flush()
                cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli._tile_grid = None
        on_foot = any(kit.ARMS[n].get("road") and not plan.stat(n)["flyer"] for rows in plan.design["arms"].values() for n in rows)
        plan.measured = land.survey(cli, ground, {m["road"] for m in plan.mothers if m["crush"] and m["buildings"] and not m["hp"]}, on_foot, plan.flying)
    except land.LandError as e:
        if strict:
            raise RecipeError(f"- {e}") from None
    return cli


def build(plan, out):
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        with fixed_tiles(plan.land.seed):
            cli = shape_land(plan, work)
        t = plan.design["text"]
        cli.set_map_name(plan.line(t["title"]), plan.line(t["description"]))
        swarms = [int(o[-1]) for o in flow.SWARM[:len(plan.rings)]]
        scmap.setup_usemap_players(cli, plan.seats, [7] + swarms, "terran", "zerg")
        for p, b in enumerate(plan.design["land"]["bases"], 1):          # 종족을 안 정한 자리는 대기실에서 고른다. 그러면 본건물과 일꾼 넷이 저절로 나온다
            cli.edit("player", "set", work, str(p), "--race", b["race"] or "userselect")
        cli.edit("player", "set", work, "7", "--force", "3")
        for number, name in enumerate(t["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", plan.line(name), "--random-allies", "off")
        for name, (x0, y0, x1, y1) in flow.locations(plan).items():
            cli.edit("location", "add", work, str(x0), str(y0), str(x1), str(y1), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, install())
        for name, shown in plan.names().items():
            cli.edit("unitdef", "set", work, name, "--name", shown)
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, plan)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        cli.apply_triggers(flow.Flow(plan).triggers())
        cli.apply_briefing(flow.briefing(plan))
        compare(plan, work)
        os.replace(work, out)
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON. 맵마다 새로 쓴다")
    p.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일(여러 번 가능)")
    p.add_argument("--draft", action="store_true", help="거절돼도 땅만 그린 맵을 <이름>-NOT-PLAYABLE.scx 로 남긴다")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 셈과 난이도만 잰다")
    p.add_argument("--tune", metavar="새설계.json", help="적의 체력과 종족마다의 피해를 난이도에 맞게 옮긴 새 설계를 적는다")
    args = p.parse_args()
    if not args.design:
        raise RecipeError("설계가 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.\n정할 것: 컨셉과 고민, 길과 기지, 적과 단계, 산란하는 것, 세 종족의 유닛과 값, 목표와 한도, 글.\n"
                          "NOTES.md 의 '새 맵을 설계하는 순서' 대로 JSON 을 쓴 뒤 --design 으로 주세요. examples/ 는 베끼지 말고 꼴만 봅니다.")
    if not args.check and not args.tune and not (args.out or "").lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    extra = []
    for name in args.extra_triggers:
        with open(name, encoding="utf-8") as f:
            extra.append(f.read().strip())
    import balance
    design, stats = load(args.design), unit_table()
    plan = Plan(stats, design, extra)
    if args.draft and args.out:
        path = os.path.splitext(os.path.abspath(args.out))[0] + "-NOT-PLAYABLE.scx"
        with fixed_tiles(plan.land.seed):
            shape_land(plan, path, strict=False)
        print(f"땅만 그린 맵: {path}")
    same, near = alike(plan, design, EXAMPLES)
    if same:
        raise RecipeError("\n- ".join(["이미 있는 설계와 닮았습니다. 컨셉에 맞게 새로 쓰거나, 사용자가 비슷하게 해 달라고 했으면 bend.similar 에 그 말을 적으세요."] + same))
    if args.tune:
        times, force = balance.tune(plan)
        with open(args.tune, "w", encoding="utf-8") as f:
            json.dump(tidy(plan.design), f, ensure_ascii=False, indent=1)
        print(f"적의 체력 {times:.2f}배, 우리 편 피해 " + ", ".join(f"{kit.RACE_KO[r]} {v:.2f}배" for r, v in force.items()) + f" → {args.tune}")
        plan = Plan(stats, plan.design, extra)
    faults, look, report = balance.judge(plan)
    print(report)
    if plan.filled:
        print("안 적어서 채운 칸(이대로 좋은지 보세요): " + "; ".join(plan.filled))
    for x in dict.fromkeys(near + plan.look + look):
        print("알림:", x)
    if faults:
        raise RecipeError("난이도를 고쳐야 합니다.\n- " + "\n- ".join(faults))
    if args.check or not args.out:
        return
    build(plan, args.out)
    for x in plan.measured["look"]:
        print("알림:", x)
    print(f"땅: 아무것도 없는 가장 큰 바닥 {plan.measured['empty']}타일, 길 한 바퀴 {', '.join(f'{r.lap:.0f}' for r in plan.rings)}타일 → {args.out}")


def tidy(v):
    """안 쓰는 칸(null)을 뺀다."""
    if isinstance(v, dict):
        return {k: tidy(x) for k, x in v.items() if x is not None}
    return [tidy(x) for x in v] if isinstance(v, list) else v


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError, land.LandError) as e:
        sys.exit(f"오류: {e}")
