#!/usr/bin/env python3
"""설계 파일로 복권 디펜스 맵을 만든다. 설계가 기준에 못 미치면 까닭을 모두 알려 주고 맵을 만들지 않는다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json out.scx --unit tank="Protoss Dragoon" --theme 다른글.json

설계를 쓰는 순서와 기준값은 NOTES.md 에 있다. examples/ 는 보고 배우는 예시이지 기본값이 아니다.
"""
import argparse
import collections
import os
import re
import struct
import sys
import time

import balance
import balance_options
import design
import land
import options
import rules
from design import CliError, scmap

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402

NEUTRAL = 12
MINERALS = {"Mineral Field (Type 1)", "Mineral Field (Type 2)", "Mineral Field (Type 3)"}
SIGHT = 9                                                       # 리빌러 하나가 넉넉히 밝히는 거리(타일)
NEAR = 6                                                        # 얹은 상점의 값이 보여야 하는 거리(타일)
UNIX_WEAPONS = {"UNIx": 130, "UNIS": 100}                       # 구역마다 들어 있는 무기 수


# --- 얹을 것 ---

def load_extra(c, triggers_path=None, objects_path=None):
    """(추가 트리거 목록, 추가 물건). 이름이 겹치거나 모르는 항목이 있으면 여기서 막는다."""
    def fill(s):
        s = s.replace("@ALL@", ",".join(f'"Player {p}"' for p in range(1, c.players + 1)))
        return re.sub(r"@(\w+)@", lambda m: c.unit(m[1]), s)
    objects = {"locations": [], "units": [], "unit_settings": []}
    if objects_path:
        given = design.read(objects_path)
        if set(given) - set(objects):
            raise CliError(f"모르는 항목: {', '.join(set(given) - set(objects))}")
        objects.update(given)
    trigs = []
    if triggers_path:
        with open(triggers_path, encoding="utf-8") as f:
            parts = [t.strip() for t in re.split(r"^//-+//\s*$", f.read(), flags=re.M)]
        for t in filter(None, parts):
            if not t.startswith("Trigger("):
                raise CliError(f"추가 트리거는 Trigger( 로 시작해야 합니다: {t[:40]!r}")
            seats = range(1, c.players + 1) if "@P@" in t else (0,)
            trigs += [fill(t.replace("@DROP@", c.drop(p or 1)).replace("@P@", str(p))) for p in seats]
    names = set(c.boxes())
    for x in objects["locations"]:
        if x["name"] in names:
            raise CliError(f"이미 있는 로케이션 이름입니다: {x['name']}")
        names.add(x["name"])
    used = {c.unit(r) for r in c.roles()} | {t["pad"] for t in c.tickets} | set(c.yard()) | {x["unit"] for x in c.options.values()}
    for x in objects["units"] + objects["unit_settings"]:
        x["unit"] = c.find_unit(fill(x["unit"]))
    foes = {x["unit"] for x in objects["units"] if x["owner"] in (7, 8)}
    foes |= {c.find_unit(u) for t in trigs for u in re.findall(r'Create Unit(?: with Properties)?\("Player [78]", "([^"]+)"', t)}
    for unit in sorted(foes):
        if options.clash(c, unit):
            raise CliError(f"{unit} 은 당첨 유닛과 같은 무기를 써서 options.eud_haste 를 사면 함께 빨라집니다. 얹을 적을 다른 유닛으로 바꾸세요")
    for x in objects["unit_settings"]:
        if x["unit"] in used:
            raise CliError(f"{x['unit']} 설정은 레시피가 이미 씁니다. 설계에서 바꾸세요")
    blind = list(hidden_prices(c, trigs, objects))
    if blind:
        raise design.refuse(blind, "값이 안 보이는 상점이 있습니다")
    return trigs, objects


def hidden_prices(c, trigs, objects):
    """얹은 상점 가운데 근처 유닛의 이름에 값이 없는 곳. 유닛을 올리면 돈이나 시민이 빠지는 자리를 상점으로 본다."""
    names = {x["unit"]: x.get("name", "") for x in objects["unit_settings"]}
    boxes, seen = {**c.boxes(), **{x["name"]: x["box"] for x in objects["locations"]}}, set()
    for t in trigs:
        pay = set(re.findall(r'Set Resources\([^)]*Subtract, (\d+)', t))
        pay |= set(re.findall(rf'Remove Unit At Location\("[^"]+", "{re.escape(c.unit("citizen"))}", (\d+)', t))
        for where in re.findall(r'Bring\("[^"]+", "[^"]+", "([^"]+)", (?:At least|Exactly), [1-9]', t) if pay else ():
            if where not in boxes or (where, *sorted(pay)) in seen:
                continue
            seen.add((where, *sorted(pay)))
            a, b, x, y = boxes[where]
            shown = {n for u in objects["units"] if a - NEAR <= u["x"] <= x + NEAR and b - NEAR <= u["y"] <= y + NEAR
                     for n in re.findall(r"\d+", design.plain(names.get(u["unit"], "")))}
            if not pay <= shown:
                yield (f"{where}: 드는 값 {', '.join(sorted(pay - shown, key=int))} 이 근처에 안 보입니다. {NEAR}칸 안에 견본 유닛을 세우고 "
                       "unit_settings 의 name 에 값을 넣으세요")


# --- 맵 조립 ---

def px(v):
    return str(round(v * 32))


def build(c, path, extra=((), None)):
    extra_trigs, objects = extra[0], extra[1] or {"locations": [], "units": [], "unit_settings": []}
    cli = land.base(c, path)
    scmap.setup_usemap_players(cli, c.players, [7, 8], "terran", "zerg")
    for i, name in enumerate(c.theme["forces"], 1):
        cli.edit("force", "set", path, str(i), "--name", name)
    cli.set_map_name(c.theme["title"], c.text(c.theme["description"]) + options.about(c))

    def put(unit, x, y, owner):
        cli.edit("unit", "place", path, unit, px(x), px(y), "--owner", str(owner))

    for name, box in [*c.boxes().items(), *((x["name"], x["box"]) for x in objects["locations"])]:
        cli.edit("location", "add", path, *map(px, box), "--name", name)
    for p, (x, y) in enumerate(c.places["homes"], 1):
        put("Start Location", x, y, p)
        for b, bx, by in c.yard_spots(p):
            put(b, bx, by, p)
    for p, s in zip((7, 8), [c.spawns[0], c.spawns[-1]]):
        put("Start Location", *s["at"], p)
    for t in c.tickets:
        put(t["pad"], *t["at"], NEUTRAL)
        put(c.show(t), *t["show_at"], NEUTRAL)                                 # 무엇이 나오는 복권인지 보여 주는 견본
    for x in c.options.values():
        put(x["unit"], *x["at"], NEUTRAL)
    for x in objects["units"]:
        put(x["unit"], x["x"], x["y"], x["owner"])
    costs = {c.show(t): t["cost"] for t in c.tickets if c.show(t) in MINERALS}
    for row in cli.units():                                                    # 견본 미네랄이 1500 으로 나오면 값으로 읽힌다. 드는 시민 수로 맞춘다
        if row["type_name"] in costs:
            cli.set_resource(row["index"], costs[row["type_name"]])
    for x, y in land.lamps(c, land.survey(c), SIGHT):
        for p in range(1, c.players + 1):
            put("Map Revealer", x, y, p)

    # 유닛 능력치. 하나만 고쳐도 그 유닛의 모든 칸이 쓰이므로 다 채운다
    def settings(unit, name=None, hp=None, shields=None, armor=None):
        st = c.stats[unit]
        cli.edit("unitdef", "set", path, unit, "--default", "off", "--hp", str(st["hp"] if hp is None else hp),
                 "--shields", str(st["shields"] if shields is None else shields),
                 "--armor", str(st["armor"] if armor is None else armor), "--build-time", str(st["build_time"]),
                 "--minerals", str(st["minerals"]), "--gas", str(st["gas"]), *(("--name", name) if name else ()))
    for role in ["citizen", *c.units]:
        settings(c.unit(role), c.name(role))
        if c.unit(role) in design.SIEGE:
            settings(design.SIEGE[c.unit(role)], c.name(role))
    for role, x in c.foes.items():
        settings(x["unit"], c.name(role), x["hp"], 0, x.get("armor", 0))
    for t in c.tickets:
        for unit in c.signs(t):
            cli.edit("unitdef", "set", path, unit, "--name", c.pad_name(t))
    for name, x in c.options.items():
        settings(x["unit"], options.say(c, name, "name"))
    for x in objects["unit_settings"]:
        settings(x["unit"], x.get("name"), x.get("hp"), x.get("shields", 0), x.get("armor"))
    for u in c.upgrades():
        up = c.up(u)
        cli.edit("upgrade", "set", path, str(u), "--default-costs", "off", "--minerals", str(up["cost"]), "--mineral-factor", str(up["step"]),
                 "--gas", "0", "--gas-factor", "0", "--time", "0", "--time-factor", "0")

    cli.apply_triggers(scmap.TRIGGER_SEP.join([*rules.triggers(c), *extra_trigs]))
    cli.apply_briefing(scmap.briefing_text([c.text(s) for s in c.theme["briefing"]],
                                           design.plain("\r\n".join(c.text(s) for s in c.theme["objectives"])), portraits=[(c.unit("citizen"), 0)]))
    cli.edit("unitdef", "sync-weapons", path, cli.install)
    patch_chk(cli, c)
    return cli


def buttons(c):
    """생산·업그레이드·기술 구역의 바이트. 쓰는 것만 열고 나머지는 화면에 뜨지 않게 모두 막는다.

    구역 끝의 "기본값을 따른다" 칸은 1 로 채우고, 플레이어 칸과 기본값 칸에 같은 값을 적는다.
    """
    def table(n, players, on, value):
        row = bytes(value(i) if i in on else 0 for i in range(n))
        return row * players, row
    ups, top = set(c.upgrades()), lambda u: c.up(u)["max"]
    out = {"PUNI": bytes(228 * 13) + b"\1" * (228 * 12)}
    for tag, n in (("UPGR", 46), ("PUPx", 61)):
        each, base = table(n, 12, ups, top)
        out[tag] = each + bytes(n * 12) + base + bytes(n) + b"\1" * (n * 12)
    for tag, n in (("PTEC", 24), ("PTEx", 44)):
        each, base = table(n, 12, set(c.techs()), lambda _: 1)             # 쓸 수 있고, 연구도 끝난 것으로 둔다
        out[tag] = each * 2 + base * 2 + b"\1" * (n * 12)
    return out


def patch_chk(cli, c):
    """CLI 에 명령이 없거나 일부만 고치는 칸을 CHK 바이트로 고친다: 무기 피해, 업그레이드·기술·생산."""
    chk, out, locks = cli.path + ".chk", cli.path + ".tmp.scx", buttons(c)
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        pos, seen = 0, set()
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            tag, pos = tag.decode("latin1"), pos + 8
            if tag in UNIX_WEAPONS:
                n = UNIX_WEAPONS[tag]                            # 기본값·체력·방패·방어·값·이름 칸 다음이 무기 피해, 그다음이 오르는 값이다
                for w, (damage, bonus) in c.weapons().items():
                    if w < n:
                        struct.pack_into("<H", raw, pos + 228 * 16 + w * 2, damage)
                        struct.pack_into("<H", raw, pos + 228 * 16 + (n + w) * 2, bonus)
            if tag in locks:
                if size != len(locks[tag]):
                    raise CliError(f"{tag} 크기가 {size} 입니다 ({len(locks[tag])} 이어야 합니다)")
                raw[pos:pos + size] = locks[tag]
            seen.add(tag)
            pos += size
        if not {"UNIx", "PUNI", "PUPx", "PTEx"} <= seen:
            raise CliError("맵에 UNIx·PUNI·PUPx·PTEx 가 다 있지 않습니다")
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, out)
        os.replace(out, cli.path)
    finally:
        for x in (chk, out):
            if os.path.exists(x):
                os.unlink(x)


def chunks(cli):
    """저장한 맵의 구역 이름 → 바이트."""
    path = cli.path + ".read.chk"
    try:
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            raw = f.read()
    finally:
        if os.path.exists(path):
            os.unlink(path)
    out, pos = {}, 0
    while pos + 8 <= len(raw):
        tag, size = struct.unpack_from("<4si", raw, pos)
        out[tag.decode("latin1")] = raw[pos + 8:pos + 8 + size]
        pos += 8 + size
    return out


def verify(cli, c, extra=((), None)):
    """저장한 맵을 다시 읽어 설계와 다른 곳을 돌려준다. 적었다고 믿지 않고 맵에 든 값을 본다."""
    sec, objects, names = chunks(cli), extra[1] or {}, {}
    plain = lambda s: re.sub(r"[\x00-\x1f]", "", s)              # 색 글자는 명령이 보여 줄 때 빠질 수 있다
    unix = sec["UNIx"]

    def same(what, have, want):
        if have != want:
            yield f"{what}: 맵에는 {have}, 설계에는 {want}"
    for role in c.roles():
        i, st = c.stats[c.unit(role)]["id"], c.stats[c.unit(role)]
        hp, shield, armor = (c.slot(role)["hp"], 0, c.slot(role).get("armor", 0)) if role in c.foes else (st["hp"], st["shields"], st["armor"])
        yield from same(f"{role} 의 (체력, 방패, 방어)", (struct.unpack_from("<I", unix, 228 + i * 4)[0] // 256,
                                                  struct.unpack_from("<H", unix, 228 * 5 + i * 2)[0], unix[228 * 7 + i]), (hp, shield, armor))
        names[c.unit(role)] = c.name(role)
    names.update({unit: c.pad_name(t) for t in c.tickets for unit in c.signs(t)})
    names.update({x["unit"]: options.say(c, name, "name") for name, x in c.options.items()})
    for unit, name in names.items():
        got = re.search(r"표시 이름: (.*) \[맵 이름\]", cli.run("unitdef", "get", cli.path, unit))
        yield from same(f"{unit} 의 이름", plain(got[1]) if got else None, plain(name))
    for w, want in c.weapons().items():
        yield from same(f"무기 {w} 의 (피해, 오르는 값)", tuple(struct.unpack_from("<H", unix, 228 * 16 + (w + k) * 2)[0] for k in (0, 130)), want)
    for tag, want in buttons(c).items():
        if tag in sec and sec[tag] != want:
            yield f"{tag}: 업그레이드·기술·생산 칸이 설계와 다릅니다"
    # 놓인 것: 종류마다 수
    have = collections.Counter(struct.unpack_from("<H", sec["UNIT"], at + 8)[0] for at in range(0, len(sec["UNIT"]), 36))
    want = collections.Counter({"Start Location": c.players + 2})
    want.update(b for p in range(1, c.players + 1) for b, _, _ in c.yard_spots(p))
    want.update(x for t in c.tickets for x in (t["pad"], c.show(t)))
    want.update(x["unit"] for x in c.options.values())
    want.update(x["unit"] for x in objects.get("units", []))
    want["Map Revealer"] += len(land.lamps(c, land.survey(c), SIGHT)) * c.players
    amount = {struct.unpack_from("<H", sec["UNIT"], at + 8)[0]: struct.unpack_from("<I", sec["UNIT"], at + 20)[0] for at in range(0, len(sec["UNIT"]), 36)}
    for t in c.tickets:
        if c.show(t) in MINERALS:
            yield from same(f"복권 {t['id']} 의 견본 미네랄의 양", amount[c.stats[c.show(t)]["id"]], t["cost"])
    for unit, n in want.items():
        yield from same(f"{unit} 의 수", have[c.stats[unit]["id"]], n)
    boxes = {**c.boxes(), **{x["name"]: x["box"] for x in objects.get("locations", [])}}
    spots = {struct.unpack_from("<4I", sec["MRGN"], at) for at in range(0, len(sec["MRGN"]) - 19, 20)}
    lost = [k for k, box in boxes.items() if tuple(int(px(v)) for v in box) not in spots]
    if lost:
        yield f"로케이션이 맵에 없거나 크기가 다릅니다: {', '.join(lost)}"
    text = cli.trigger_text()
    yield from same("트리거 수", len(re.findall(r"^Trigger\(", text, re.M)), len(rules.triggers(c)) + len(extra[0]))
    wrote = collections.Counter(tuple(int(v, 0) for v in row) for row in re.findall(r"Set Memory Masked\((\w+), Set To, (\w+), (\w+)\)", text))
    asked = collections.Counter(x for level in range(len(c.options["eud_haste"]["cooldown"]) + 1) for x in options.memory(c, level)) if "eud_haste" in c.options else {}
    mine = sum(len(re.findall(r"\bMemory\b", t)) for t in extra[0])
    if any(wrote[k] < n for k, n in asked.items()) or len(re.findall(r"\bMemory\b", text)) != sum(asked.values()) + mine:
        yield "EUD: 맵이 적는 메모리 자리가 설계와 다릅니다"
    clocks = [int(x) for x in re.findall(r"Set Countdown Timer\(Set To, (\d+)\)", text)]
    if collections.Counter([c.d["prep"], *(w["seconds"] for w in c.waves)]) - collections.Counter(clocks):
        yield "화면 시계: 웨이브의 seconds 와 다른 값이 맵에 있습니다"


def inspect(c, say=print):
    """설계가 놀 수 있는 맵이 되는지 잰다. 걸린 것을 값·지형·난이도로 묶어 한꺼번에 알리고, 하나라도 있으면 맵을 만들지 않는다.
    취향에 드는 것은 "알림" 으로 말해 주기만 한다."""
    bad = {"값과 글 (design.py)": [*c.bad, *(design.copied(c) if getattr(c, "source", None) else ())]}
    later, tell = [], lambda rows: [say(f"알림: {x}") for x in rows]
    if c.broken():
        later.append("지형과 난이도는 재지 못했습니다. 위의 유닛·복권·웨이브 문제를 먼저 고치세요")
    else:
        say(c.yard_note())
        tell(design.notes(c))
        ground = land.survey(c)
        bad["지형 (land.py --show 로 볼 수 있음)"] = list(land.problems(c, ground))
        tell(land.notes(c, ground))
        if land.playable(c, ground):
            hard, soft = balance.judge(c, ground, say=say)
            bad["난이도 (balance.py --tune 이 맞춰 줌)"] = hard
            tell([*soft, *balance_options.judge(c, ground, say=say)])
        else:
            later.append("난이도는 재지 못했습니다. 길·유닛 자리·복권방이 제대로 나뉘어야 잴 수 있습니다")
    if any(bad.values()):
        raise CliError("이 설계로는 맵을 만들지 않습니다\n" + "\n".join(
            f"[{k}]\n" + "\n".join(f"  - {x}" for x in v) for k, v in bad.items() if v) + "".join(f"\n  * {x}" for x in later))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    design.add_options(ap)
    ap.add_argument("--extra-triggers", metavar="파일",
                    help="레시피 트리거 뒤에 붙일 트리거 글. @P@ 는 플레이어 번호, @ALL@ 은 사람 모두, @역할@ 은 그 역할의 유닛, @DROP@ 은 당첨 유닛이 나오는 로케이션")
    ap.add_argument("--extra-objects", metavar="파일", help="더할 로케이션·유닛·유닛 설정을 적은 JSON")
    ap.add_argument("--keep-land", action="store_true", help="거절되면 지형만 담은 맵을 <이름>.REJECTED.scx 로 남긴다. 그려 보는 데만 쓴다")
    a = ap.parse_args()
    if a.out and not a.out.lower().endswith(".scx"):
        ap.error("만들 맵 이름을 .scx 로 적으세요 (브루드워 유닛을 씁니다)")
    c = None
    try:
        c = design.load(a, strict=False)
        if not a.out:
            ap.error("만들 맵 이름을 적으세요")
        extra = load_extra(c, a.extra_triggers, a.extra_objects) if not c.broken() else ((), None)
        inspect(c)
        make(c, a.out, extra)
    except CliError as e:
        raise CliError("\n".join([str(e), *leftovers(a, c)]))
    print(f"{a.out}: 새로 만들었습니다. 트리거 {len(rules.triggers(c)) + len(extra[0])}개 (얹은 것 {len(extra[0])}개), 저장한 값이 설계와 같습니다")
    if "eud_haste" in c.options:
        print(f"이 맵은 EUD 를 씁니다(eud_haste). weapons.dat 의 공격 간격 {len(options.swift_weapons(c))}개를 단계마다 바꿉니다. 맵 설명에도 적었습니다. "
              "리마스터에서 직접 확인하세요")


def leftovers(a, c):
    """거절했을 때 폴더에 남은 것을 새 맵으로 착각하지 않게 알린다."""
    if a.keep_land and c and a.out:
        path = os.path.splitext(a.out)[0] + ".REJECTED.scx"
        try:
            land.base(c, path)
            yield f"\n{path}: 지형만 있는 맵입니다. 놀 수 없으니 그려 보는 데만 쓰세요"
        except CliError as e:
            yield f"\n지형을 남기지 못했습니다: {e}"
    if a.out and os.path.exists(a.out):
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(a.out)))
        yield f"\n주의: {a.out} 는 {when} 에 만든 옛 맵입니다. 이번 설계로 만든 것이 아닙니다"


def make(c, out, extra=((), None)):
    """맵을 만들어 다시 읽어 보고, 이상이 없을 때만 out 에 놓는다."""
    tmp = out + ".part.scx"
    try:
        cli = build(c, tmp, extra)
        fix_names.apply(tmp)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        if not cli.roundtrip():
            raise CliError("다시 열어 저장한 CHK 가 달라졌습니다")
        wrong = list(verify(cli, c, extra))
        if wrong:
            raise design.refuse(wrong, "저장한 맵이 설계와 다릅니다. 맵을 놓지 않았습니다")
        # 지형 변종은 만들 때마다 뽑으므로 앞서 잰 지형과 다를 수 있다. 내보낼 맵 그대로를 다시 잰다
        wrong = list(land.problems(c, land.Land(*land.measure(c, cli))))
        if wrong:
            raise design.refuse(wrong, "이번에 뽑힌 지형이 기준에 못 미칩니다. 맵을 놓지 않았습니다. 자리나 길이 벽에 너무 붙어 있으니 가운데로 옮기세요")
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        sys.exit(f"실패: {e}")
