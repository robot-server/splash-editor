#!/usr/bin/env python3
"""설계 파일로 복권 디펜스 맵을 만든다. 설계가 기준에 못 미치면 까닭을 알려 주고 맵을 만들지 않는다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json out.scx --unit tank="Protoss Dragoon" --theme 다른글.json

설계를 쓰는 순서와 기준값은 NOTES.md 에 있다. examples/ 는 보고 배우는 예시이지 기본값이 아니다.
"""
import argparse
import json
import os
import re
import struct
import sys

import balance
import design
import land
import rules
from design import CliError, scmap

NEUTRAL = 12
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
    used = {c.unit(r) for r in c.roles()} | {t["pad"] for t in c.tickets} | set(c.yard())
    for x in objects["units"] + objects["unit_settings"]:
        x["unit"] = c.find_unit(fill(x["unit"]))
    for x in objects["unit_settings"]:
        if x["unit"] in used:
            raise CliError(f"{x['unit']} 설정은 레시피가 이미 씁니다. 설계에서 바꾸세요")
    return trigs, objects


# --- 맵 조립 ---

def px(v):
    return str(round(v * 32))


def build(c, path, extra=((), None)):
    extra_trigs, objects = extra[0], extra[1] or {"locations": [], "units": [], "unit_settings": []}
    cli = land.base(c, path)
    scmap.setup_usemap_players(cli, c.players, [7, 8], "terran", "zerg")
    for i, name in enumerate(c.theme["forces"], 1):
        cli.edit("force", "set", path, str(i), "--name", name)
    cli.set_map_name(c.theme["title"], c.text(c.theme["description"]))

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
    for x in objects["units"]:
        put(x["unit"], x["x"], x["y"], x["owner"])
    scmap.reveal_for_all(cli, c.players)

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
    for w in c.waves:
        settings(w["unit"], c.name(w["id"]), w["hp"], 0, 0)
    for t in c.tickets:
        cli.edit("unitdef", "set", path, t["pad"], "--name", c.text(c.theme["pad"], ticket=c.ticket_name(t), cost=t["cost"]))
    for x in objects["unit_settings"]:
        settings(x["unit"], x.get("name"), x.get("hp"), x.get("shields", 0), x.get("armor"))
    up = c.d["upgrades"]
    for u in c.upgrades():
        cli.edit("upgrade", "set", path, str(u), "--default-costs", "off", "--minerals", str(up["cost"]), "--mineral-factor", str(up["step"]),
                 "--gas", "0", "--gas-factor", "0", "--time", "0", "--time-factor", "0")

    cli.apply_triggers(scmap.TRIGGER_SEP.join([*rules.triggers(c), *extra_trigs]))
    cli.apply_briefing(scmap.briefing_text([c.text(s) for s in c.theme["briefing"]],
                                           "\r\n".join(c.text(s) for s in c.theme["objectives"]), portraits=[(c.unit("citizen"), 0)]))
    cli.edit("unitdef", "sync-weapons", path, cli.install)
    patch_chk(cli, c)
    return cli


def buttons(c):
    """생산·업그레이드·기술 구역의 바이트. 쓰는 것만 열고 나머지는 화면에 뜨지 않게 모두 막는다.

    구역 끝의 "기본값을 따른다" 칸은 1 로 채우고, 플레이어 칸과 기본값 칸에 같은 값을 적는다.
    """
    def table(n, players, on, value):
        row = bytes(value if i in on else 0 for i in range(n))
        return row * players, row
    ups, top = set(c.upgrades()), c.d["upgrades"]["max"]
    out = {"PUNI": bytes(228 * 13) + b"\1" * (228 * 12)}
    for tag, n in (("UPGR", 46), ("PUPx", 61)):
        each, base = table(n, 12, ups, top)
        out[tag] = each + bytes(n * 12) + base + bytes(n) + b"\1" * (n * 12)
    for tag, n in (("PTEC", 24), ("PTEx", 44)):
        each, base = table(n, 12, set(c.techs()), 1)             # 쓸 수 있고, 연구도 끝난 것으로 둔다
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


def inspect(c, say=print):
    """설계가 최소 품질을 지키는지 잰다. 어긋난 것이 있으면 맵을 만들지 않는다."""
    ground = land.survey(c)
    bad = list(land.problems(c, ground)) or balance.judge(c, ground, say=say)
    if bad:
        raise CliError("설계가 기준에 못 미칩니다. 맵을 만들지 않았습니다\n" + "\n".join(f"  - {b}" for b in bad))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    design.add_options(ap)
    ap.add_argument("--extra-triggers", metavar="파일",
                    help="레시피 트리거 뒤에 붙일 트리거 글. @P@ 는 플레이어 번호, @ALL@ 은 사람 모두, @역할@ 은 그 역할의 유닛, @DROP@ 은 당첨 유닛이 나오는 로케이션")
    ap.add_argument("--extra-objects", metavar="파일", help="더할 로케이션·유닛·유닛 설정을 적은 JSON")
    a = ap.parse_args()
    c = design.load(a)
    if not (a.out or "").lower().endswith(".scx"):
        ap.error("만들 맵 이름을 .scx 로 적으세요 (브루드워 유닛을 씁니다)")
    extra = load_extra(c, a.extra_triggers, a.extra_objects)
    inspect(c)
    tmp = a.out + ".part.scx"
    try:
        cli = build(c, tmp, extra)
        if not cli.roundtrip():
            raise CliError("다시 열어 저장한 CHK 가 달라졌습니다")
        os.replace(tmp, a.out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"{a.out}: 트리거 {len(rules.triggers(c)) + len(extra[0])}개 (얹은 것 {len(extra[0])}개)")


if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        sys.exit(f"실패: {e}")
