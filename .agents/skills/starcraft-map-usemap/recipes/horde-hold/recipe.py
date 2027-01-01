"""떼로 걸어오는 적을 기지로 버티는 맵을, 설계 파일을 받아 만든다.

    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check          # 맵을 만들지 않고 난이도만 잰다

설계에는 컨셉, 적의 구성, 구도와 지형, 기지, 이기고 지는 법, 수치, 글이 모두 들어간다. 무엇을 정해야 하는지는 NOTES.md 에 있다.
SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다.
"""
import argparse
import collections
import contextlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

from design import LEVELS, Plan, RecipeError, install, load, owned, scmap, unit_table
import balance
import land
import roster
import rules
import waves

RACES = {"테란": "terran", "프로토스": "protoss", "저그": "zerg"}


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def foe_open(plan):
    """적(P8)에게 열어 줄 (탄의 번호, 기술 번호). 그 적이 나올 때만 연다."""
    ids = {f["id"] for f in plan.foes.values()}
    return sorted({a for i in ids for a in plan.ammo(i)}), sorted({103: 11, 34: 34}[i] for i in ids & {103, 34})


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 생산 목록, 업그레이드, 기술을 채운다. 여는 버튼은 자리마다 다르다. 나머지 섹션은 건드리지 않는다."""
    table = dict((name, body) for name, body in sections)
    unix, frames = table["UNIx"], waves.FRAMES
    gun_at, bonus_at = 228 * 16, 228 * 16 + 260
    for number, d in plan.definitions().items():
        unix[number] = 0
        struct.pack_into("<I", unix, 228 + number * 4, d["hp"] * 256)
        struct.pack_into("<H", unix, 228 * 5 + number * 2, d["shields"])
        unix[228 * 7 + number] = d["armor"]
        for at, value in ((8, round(d["seconds"] * frames)), (10, d["minerals"]), (12, 0)):      # 시간, 미네랄, 가스
            struct.pack_into("<H", unix, 228 * at + number * 2, value)
        for gun, (damage, bonus) in d["weapons"].items():
            struct.pack_into("<H", unix, gun_at + gun * 2, damage)
            struct.pack_into("<H", unix, bonus_at + gun * 2, bonus)
    puni, pupx, ptex, upgx, tecx = (table[k] for k in ("PUNI", "PUPx", "PTEx", "UPGx", "TECx"))
    # 기본값은 모두 막고, 사람 자리만 따로 연다. 표마다 [자리별 값][기본값][자리가 기본값을 쓰는가] 의 차례다
    puni[228 * 12:] = bytes(228) + b"\1" * (228 * 12)
    pupx[61 * 24:] = bytes(61 * 2) + b"\1" * (61 * 12)
    ptex[44 * 24:] = bytes(44 * 2) + b"\1" * (44 * 12)
    for seat in plan.seats:
        p, load_ = seat - 1, plan.loadout[plan.design["seats"][seat - 1]]
        opened = {plan.ids[n] for n in plan.opened(seat)}
        puni[228 * p:228 * (p + 1)] = bytes(int(i in opened) for i in range(228))
        puni[228 * (13 + p):228 * (14 + p)] = bytes(228)
        for i in range(61):
            u = load_["upgrades"].get(str(i))
            pupx[61 * p + i], pupx[61 * (12 + p) + i], pupx[61 * (26 + p) + i] = u["levels"] if u else 0, u["start"] if u else 0, 0
        for i in range(44):
            t = load_["techs"].get(str(i))
            ptex[44 * p + i], ptex[44 * (12 + p) + i], ptex[44 * (26 + p) + i] = int(t is not None), int(t == "처음부터"), 0
            if str(i) in load_["born"]:
                ptex[44 * p + i], ptex[44 * (12 + p) + i] = 1, load_["born"][str(i)]
    made, techs = foe_open(plan)
    for i in made:                # 컴퓨터의 탄. 막아 두면 트리거로도 안 채워진다
        puni[228 * 7 + i], puni[228 * (13 + 7) + i] = 1, 0
    for i in techs:               # 컴퓨터가 연구 없이 쓰는 기술. 연구까지 켜면 다른 저그도 숨으므로 켜지 않는다
        ptex[44 * 7 + i], ptex[44 * (12 + 7) + i], ptex[44 * (26 + 7) + i] = 1, 0, 0
    for key, u in plan.upgrades.items():
        upgx[int(key)] = 0
        for column, value in enumerate((u["minerals"], u["more"], 0, 0, round(u["seconds"] * frames), 0)):
            struct.pack_into("<H", upgx, 62 + column * 122 + int(key) * 2, value)
    for key, t in plan.design["techs"].items():
        if t != "처음부터":
            tecx[int(key)] = 0
            for column, value in enumerate((t["minerals"], 0, round(t["seconds"] * frames), plan.rules["techs"][key].get("energy", 0))):
                struct.pack_into("<H", tecx, 44 + column * 88 + int(key) * 2, value)
    units = plan.units()
    link = {a: b for pair in plan.links for a, b in (pair, pair[::-1])}        # 딸린 건물과 그 본체. 관계 깃발 512
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 512 if n in link else 0, 0, 3 if unit == 214 else 16 if amount else 7, owner - 1,
                    100, 100, 100, amount, 0, 0, 0, link[n] + 1 if n in link else 0)
        for n, (unit, x, y, owner, amount) in enumerate(units))


def compare(plan, path):
    """저장한 맵을 다시 읽어 설계의 수치와 견준다. 다르면 거절한다.

    넣을 때 쓴 표가 아니라 설계의 칸에서 곧바로 기댓값을 셈한다. 그래야 넣는 쪽의 실수도 드러난다.
    """
    with tempfile.TemporaryDirectory() as folder:
        chk = os.path.join(folder, "back.chk")
        subprocess.run([scmap.find_cli(), "chk", path, chk], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        with open(chk, "rb") as f:
            table = dict((name, bytes(body)) for name, body in read_sections(f.read()))
    unix, upgx, wrong, d = table["UNIx"], table["UPGx"], [], plan.design

    def same(where, want, got):
        if want != got:
            wrong.append(f"{where}: 설계 {want}, 맵 {got}")

    def word(body, at):
        return struct.unpack_from("<H", body, at)[0]

    def unit(where, number, row, damage=None):
        same(where + " 기본값 쓰기", 0, unix[number])
        same(where + ".hp", row["hp"], struct.unpack_from("<I", unix, 228 + number * 4)[0] / 256)
        same(where + ".shields", row.get("shields", 0), word(unix, 228 * 5 + number * 2))
        same(where + ".armor", row.get("armor", 0), unix[228 * 7 + number])
        same(where + ".minerals", row.get("minerals", 0), word(unix, 228 * 10 + number * 2))
        same(where + ".seconds", round(row.get("seconds", 1) * waves.FRAMES), word(unix, 228 * 8 + number * 2))
        for gun in plan.guns(number)[1] if damage else ():
            same(f"{where}.damage(무기 {gun})", tuple(damage), (word(unix, 228 * 16 + gun * 2), word(unix, 228 * 16 + 260 + gun * 2)))
    for name, row in d["kit"].items():
        unit(f"kit.{name}", plan.ids[name], row, (row["damage"], row["bonus"]) if "damage" in row else None)
        if "siege" in row:
            unit(f"kit.{name}.siege", 30, row, row["siege"])
    for name, foe in plan.foes.items():
        want = waves.enemy_stats(plan.stats, foe["id"], foe["spec"], plan.strength)
        unit(f"foes.{name}", foe["id"], want, (want["damage"], 0))
    for key, row in d["upgrades"].items():
        same(f"upgrades.{key} 값과 시간", [row["minerals"], row["more"], round(row["seconds"] * waves.FRAMES)],
             [word(upgx, 62 + column * 122 + int(key) * 2) for column in (0, 1, 4)])
    same("적에게 연 탄과 기술", foe_open(plan), ([i for i in range(228) if table["PUNI"][228 * 7 + i] and not table["PUNI"][228 * 20 + i]], [i for i in range(44) if table["PTEx"][44 * 7 + i] and not table["PTEx"][44 * 33 + i]]))
    want = collections.Counter({(214, 8): 1})
    for seat, name in enumerate(d["seats"], 1):
        s, load_, p = d["sides"][name], plan.loadout[name], seat - 1
        same(f"{seat}번 자리의 열린 생산", sorted({plan.ids[n] for n in s["trains"] + s["builds"]} | {a for n in [*s["trains"], *s["start"]] for a in plan.ammo(plan.ids[n])}), [i for i in range(228) if table["PUNI"][228 * p + i]])
        same(f"{seat}번 자리의 업그레이드", {k: (u["start"], u["levels"]) for k, u in load_["upgrades"].items()},
             {str(i): (table["PUPx"][61 * (12 + p) + i], table["PUPx"][61 * p + i]) for i in range(61) if table["PUPx"][61 * p + i]})
        same(f"{seat}번 자리의 기술", sorted(map(int, {**load_["techs"], **load_["born"]})), [i for i in range(44) if table["PTEx"][44 * p + i]])
        want.update((plan.ids[n], seat) for n, _s, _a in owned(s))
        want.update({(plan.ids[n], seat): count for n, count in s["start"].items()})
        want[214, seat] += 1
        want[176, 12] += len(s.get("mine", {}).get("fields", []))
        want[101, seat] += sum(map(len, d["land"].get("reveal", {}).values()))
    want.update((plan.ids[n], owner) for n, _x, _y, owner in plan.more_units)
    body = table["UNIT"]
    got = collections.Counter((word(body, at + 8), body[at + 16] + 1) for at in range(0, len(body), 36))
    same("놓은 유닛", sorted((+want).items()), sorted(got.items()))
    # 변수로 쓰는 칸이 저장될 때 다른 유닛 번호가 되지 않았는지. 트리거 글만 돌려 보면 모르는 일이다
    trig, cells = table["TRIG"], set()
    for at in range(0, len(trig) - 2399, 2400):
        cells |= {word(trig, a + 24) for a in range(at + 320, at + 2368, 32) if trig[a + 26] == 45}
    text = rules.triggers(plan)
    same("변수로 쓰는 유닛 칸", sorted({plan.ids[n] for n in re.findall(r'Set Deaths\("[^"]+", "([^"]+)"', text)}), sorted(cells))
    if wrong:
        raise RecipeError("저장한 맵이 설계와 다릅니다. 맵을 남기지 않습니다.\n- " + "\n- ".join(wrong))


# --- 만들기 ---

@contextlib.contextmanager
def fixed_tiles(seed):
    """ISOM 붓이 고르는 바닥 그림도 설계를 따르게 한다. 그래야 같은 설계가 같은 맵이 된다."""
    old = os.environ.get("SPLASH_SEED")
    os.environ["SPLASH_SEED"] = str(seed)
    try:
        yield
    finally:
        os.environ.pop("SPLASH_SEED")
        if old is not None:
            os.environ["SPLASH_SEED"] = old


def shape_land(plan, work):
    """땅을 그리고 기지를 앉히고 꾸민 뒤 잰다. 안 맞으면 까닭을 적어 거절한다."""
    ground = plan.land
    sizes = {s["name"]: (s["place_w"], s["place_h"]) for s in plan.stats.values()}
    cli = scmap.new_map(work, ground.width, ground.height, ground.tileset, ground.ground["바닥"], melee=False, install=install())
    try:
        ground.labs = [ground.patch(seat, plan.side(seat)["lab"], sizes) for seat in plan.seats if plan.side(seat).get("lab")]
        ground.draw(cli, {seat: land.template_box(plan.side(seat)["buildings"], sizes) for seat in plan.seats})
        plan.sites = land.settle(cli, ground, sizes, plan)
        taken = {(int(x) + i, int(y) + j) for mine in plan.sites.values() for _n, x, y in mine["buildings"] + mine["troops"] + [("", *p) for p in mine["mine"]]
                 for i in range(-3, 6) for j in range(-3, 4)}
        rows = land.dress(cli, ground, taken, ground.dress)
        if rows:
            with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
                f.write(f"splash-objects 1\n{ground.width} {ground.height}\n" + "\n".join(rows) + "\n")
                f.flush()
                cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli._tile_grid = None
        plan.measured = land.inspect(cli, ground, plan.sites, sizes, plan.bend)
    except land.LandError as e:
        raise RecipeError(str(e)) from None
    return cli


def sketch(plan, out):
    """거절된 설계의 땅만 그려 눈으로 볼 수 있게 남긴다. 하는 맵이 아니므로 이름에 적는다. (경로, 땅의 문제)"""
    path, fault = os.path.splitext(os.path.abspath(out))[0] + "-NOT-PLAYABLE.scx", None
    work = path + ".making.scx"
    try:
        with fixed_tiles(plan.land.seed):
            shape_land(plan, work)
    except RecipeError as e:
        fault = str(e)
    try:
        shutil.move(work, path)
    finally:
        if os.path.exists(work):
            os.unlink(work)
    return path, fault


def build(plan, out):
    """맵을 만든다. 자리와 잰 값은 plan.sites, plan.measured 에 남는다."""
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        with fixed_tiles(plan.land.seed):
            cli = shape_land(plan, work)
        cli.set_map_name(plan.say(plan.text["title"]), plan.say(plan.text["description"]))
        ids = [f["id"] for f in plan.foes.values()]
        foe = max(("zerg", 35, 60), ("protoss", 60, 89), ("terran", 0, 35), key=lambda r: sum(r[1] <= i < r[2] for i in ids))[0]
        scmap.setup_usemap_players(cli, len(plan.seats), [8], "terran", foe)
        for seat in plan.seats:
            cli.edit("player", "set", work, str(seat), "--race", RACES[plan.side(seat)["race"]], "--slot", "open", "--force", "1")
        for number, name in enumerate(plan.text["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", plan.say(name), "--random-allies", "off")
        for name, (x0, y0, x1, y1) in plan.locations().items():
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
        cli.apply_triggers(rules.triggers(plan))
        goal = "".join(c for c in plan.text["objectives"] if c == "\n" or c >= " ")       # 브리핑 화면은 색이 다르다
        cli.apply_briefing(scmap.briefing_text([plan.line(t) for t in plan.text["briefing"]], plan.line(goal), 7000,
                                               [(plan.name(ids[0]), 0)]))
        compare(plan, work)
        os.replace(work, out)
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def list_units():
    stats, known, kit = unit_table(), load("units.json"), load("kit.json")
    called = {**known["names"], **{str(r["id"]): [r["label"]] for r in known["enemies"]}}
    fighters = {**kit["fighters"], **kit["support"]}
    for i, s in stats.items():
        name = s["name"]
        if i not in called:
            continue
        ways = [w for w, ok in (("뽑기", name in fighters), ("처음에 놓기", not roster.cannot(name)), ("적", not roster.cannot(name, "create"))) if ok]
        print(i, called[i][0], name, ", ".join(ways) or f"못 씀: {roster.cannot(name)}", sep="\t")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON. 맵마다 새로 쓴다")
    p.add_argument("--swap", action="append", default=[], metavar="이름=유닛", help="foes 의 유닛만 바꿔 본다 (여러 번 가능)")
    p.add_argument("--hordes", type=int, help="한 자리에 오는 부대 수만 바꿔 본다")
    p.add_argument("--level", help="난이도만 바꿔 본다: " + ", ".join(LEVELS))
    p.add_argument("--against", action="append", default=[], help="앞서 만든 설계. 이것과도 닮았는지 본다 (여러 번 가능)")
    p.add_argument("--add", action="append", default=[], help="단계·적·글·유닛·로케이션·트리거를 더 얹는 JSON (여러 번 가능)")
    p.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일 (여러 번 가능)")
    p.add_argument("--draft", action="store_true", help="거절돼도 땅만 그린 맵을 <이름>-NOT-PLAYABLE.scx 로 남긴다")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 설계와 난이도만 잰다")
    p.add_argument("--tune", metavar="새설계.json", help="우리 유닛과 업그레이드의 값을 조금씩 옮겨 새 설계로 적는다")
    p.add_argument("--list-units", action="store_true", help="유닛마다 우리 편으로 뽑기, 처음에 놓기, 적으로 쓰기가 되는지 보여 준다")
    args = p.parse_args()
    if args.list_units:
        list_units()
        return
    if not args.design:
        raise RecipeError("설계가 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.\n"
                          "먼저 정할 것: 컨셉과 고민, 난이도와 인원, 적의 구성과 단계, 어디서 오나, 이기고 지는 법, 자리마다 어떤 기지인가, 지형, 돈과 값, 글.\n"
                          "NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 을 쓴 뒤 --design 으로 주세요. examples/ 는 베끼지 말고 보고 배웁니다.")
    if not args.check and not args.tune and (not args.out or not args.out.lower().endswith(".scx")):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    swap = dict(s.split("=", 1) for s in args.swap if "=" in s)
    plan = Plan(unit_table(), load(os.path.abspath(args.design)), swap, args.hordes, args.level, args.add, args.extra_triggers)
    for name, same in plan.likeness(args.against):
        text = f"{name} 과 닮았습니다: {', '.join(same)}"
        if (len(same) > 1 or same[0].startswith("글")) and "similar" not in plan.bend:
            raise RecipeError(text + ". 컨셉에 맞게 새로 정하세요. 사용자가 비슷하게 해 달라고 했으면 bend.similar 에 그 말을 적으세요.")
        plan.notes.append(text)
    try:
        if args.tune:
            for key, (old, new) in balance.tune(plan).items():
                print(f"값을 옮김: {(plan.rules['upgrades'].get(key) or plan.rules['fighters'][key])['label']} {old} → {new}")
            with open(args.tune, "w", encoding="utf-8") as f:
                json.dump(plan.design, f, ensure_ascii=False, indent=1)
        report = balance.judge(plan)
    except balance.TooWeak as e:
        text = str(e)
        if args.out and args.draft:          # 난이도 문제가 땅의 문제를 가리지 않게 함께 알린다
            path, fault = sketch(plan, args.out)
            text += (f"\n땅도 고치세요: {fault}" if fault else "\n땅은 괜찮습니다.") + f"\n땅만 그린 맵: {path}"
        raise RecipeError(text) from None
    print(report["text"])
    if not args.check and args.out:
        try:
            build(plan, args.out)
        except RecipeError as e:
            raise RecipeError(f"{e}\n땅만 그린 맵: {sketch(plan, args.out)[0]}" if args.draft else str(e)) from None
        m = plan.measured
        print(f"땅: 적이 걸어오는 거리 {m['lengths']}타일, 바닥이 아닌 땅 {m['decor']:.0%}, 가장 큰 빈 네모 {m['empty']}타일")
        plan.notes += m["notes"]
        print(f"부대 {plan.hordes}, 무리 {len(plan.waves)}번 → {args.out}")
    for title, rows in (("안 적어서 이렇게 했습니다", plan.quiet), ("살펴보세요", plan.notes)):
        if rows:
            print(f"{title}:\n  - " + "\n  - ".join(rows))


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
