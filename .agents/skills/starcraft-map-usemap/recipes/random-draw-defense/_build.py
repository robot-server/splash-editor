"""설계 하나를 맵으로 짓는다. 배치, 유닛 설정, 막는 버튼, 얹은 것까지."""
from __future__ import annotations

import collections
import os
import re
import struct

import _design
import _options
import _terrain
import fix_names  # _terrain 이 스킬의 scripts 폴더를 먼저 연다
import scmap
from _design import (BURROW, BUTTONS, CliError, plain, LOCKDOWN, PYLON, SPIDER, STIM, STIM_COST, read_json, unit_name)  # noqa: F401
from _triggers import LOCATED, loc, objectives, triggers

# units.dat 의 이름 → 트리거 글이 쓰는 이름. 맵을 다시 읽어 견줄 때만 쓴다.
OTHER_NAMES = {
    "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Tank)", "Raszagal (Corsair)": "Raszagal (Dark Templar)",
    "Gerard DuGalle (BattleCruiser)": "Gerard DuGalle (Ghost)", "Protoss Dark Templar (Hero)": "Dark Templar (Hero)",
    "(Ashworld Critter)": "(Ash World)", " Critter)": ")",
}
UNIX_WEAPONS = {"UNIx": 130, "UNIS": 100}


def add_extra_options(ap):
    ap.add_argument("--extra-triggers", metavar="파일",
                    help="레시피 트리거 뒤에 붙일 트리거 글. @P@ 는 사람 번호, @역할@ 은 그 역할의 유닛으로 바뀐다")
    ap.add_argument("--extra-objects", metavar="파일",
                    help="더할 로케이션·유닛·유닛 설정을 적은 JSON (NOTES.md 의 '더 얹을 때')")


def fill_roles(d, text):
    return re.sub(r"@(\w+)@", lambda m: d.unit_of(m.group(1)), text)


def load_extra(d, triggers_path, objects_path):
    """얹을 것을 읽어 (트리거 목록, 물건) 으로 돌려준다. 겹치거나 비면 여기서 막는다."""
    objects = {"locations": [], "units": [], "unit_settings": []}
    if objects_path:
        given = read_json(objects_path)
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
            for p in d.humans if "@P@" in t else (0,):
                trigs.append(fill_roles(d, t.replace("@P@", str(p))))
    names = {loc(p, k) for p in d.humans for k in [*filter(LOCATED, d.zone_boxes()), *(["lift"] if _options.lifts(d) else [])]} | set(d.common_boxes())
    locations = []
    for x in objects["locations"]:
        # zone_box 는 구역 좌표라 사람마다 하나씩, box 는 맵 좌표라 하나만 생긴다.
        rows = ([{"name": loc(p, x["name"]), "box": d.box(p, x["zone_box"])} for p in d.humans]
                if "zone_box" in x else [x])
        for row in rows:
            if row["name"] in names:
                raise CliError(f"이미 있는 로케이션 이름입니다: {row['name']}")
            names.add(row["name"])
        locations += rows
    objects["locations"] = locations
    units = []
    for x in objects["units"]:
        x = {**x, "unit": unit_name(d, fill_roles(d, x["unit"]))}
        if "zone_at" in x:
            for p in d.humans:
                px, py = d.place(p, *x["zone_at"])
                units.append({**x, "x": px, "y": py})
        else:
            units.append(x)
    objects["units"] = units
    used = {u for _, u, *_ in unit_settings(d)} | set(_options.houses(d))
    for x in objects["unit_settings"]:
        x["unit"] = unit_name(d, fill_roles(d, x["unit"]))
        if x["unit"] in used:
            raise CliError(f"{x['unit']} 설정은 설계가 이미 씁니다. design.json 에서 바꾸세요")
    return trigs, objects


def build(d, path, extra=((), None)):
    extra_trigs, objects = extra[0], extra[1] or {"locations": [], "units": [], "unit_settings": []}
    cli = _terrain.paint(d, path)
    finish(d, cli, extra_trigs, objects)
    fix_names.apply(path)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
    return cli


def finish(d, cli, extra_trigs, objects):
    """지형이 다 된 맵에 나머지를 넣는다."""
    path = cli.path
    scmap.setup_usemap_players(cli, d.players, [7, 8], d.map.get("race", "terran"), "zerg")
    for i, name in enumerate(d.text["forces"], 1):
        cli.edit("force", "set", path, str(i), "--name", name)
    cli.set_map_name(d.text["title"], d.fill(d.text["description"]))
    px = lambda v: str(round(v * 32))

    def put(unit, at, owner):
        cli.edit("unit", "place", path, unit, px(at[0]), px(at[1]), "--owner", str(owner))

    def area(name, box):
        cli.edit("location", "add", path, *map(px, box), "--name", name)

    mid, boxes, common = _terrain.center, d.zone_boxes(), d.common_boxes()
    for k, b in common.items():
        area(k, b)
    zw, zh = d.zone["size"]
    for p in d.humans:
        at = {}
        for k, b in boxes.items():
            at[k] = mid(d.box(p, b))
            if LOCATED(k):
                area(loc(p, k), d.box(p, b))
        put("Start Location", at["hold"], p)
        put(d.unit_of("core"), at["core"], p)
        put(d.pads["hold"], at["hold"], 12)
        # 버튼 건물. 파일런은 한자리에 겹쳐 놓는다. 인구 때문에 버튼이 막히면 팔기도 조합도 못 한다.
        for _ in range(d.roles["buttons"]["pylons"]):
            put(PYLON, at["pylon"], p)
        put(d.button("house"), at["house"], p)
        for i, unit in enumerate(d.button_needs()):
            put(unit, at[f"need{i}"], p)
        for unit in _options.houses(d):
            put(unit, at[f"up {unit}"], p)
            if unit in _options.lifts(d):
                x, y = at[f"up {unit}"]
                area(loc(p, "lift"), [x - .5, y - .5, x + .5, y + .5])
        # 뽑기 방의 조종 유닛. 이것은 쓰이지 않고 늘 그 방에 남아 비콘을 밟는다.
        x, y = mid(common["desk"])
        put(d.commander, (x + (p - (d.players + 1) / 2) * 1.2, y), p)
        # 방어 유닛을 놓기 전에도 자기 길이 다 보이게 한다.
        for x, y in spread(zw, zh, 9):
            put("Map Revealer", d.place(p, x, y), p)
        put(d.pads["move"], mid(common[f"gift{p}"]), p)
        put(d.pads["move"], mid(common[f"send{p}"]), p)
        # 함께 쓰는 방은 모두에게 보인다
        for x0, y0, x1, y1 in d.common["rooms"].values():
            for x, y in spread(x1 - x0, y1 - y0, 10):
                put("Map Revealer", (x0 + x, y0 + y), p)
    for k, b in common.items():
        kind = {"exit": "move"}.get(k, re.sub(r"\d+$", "", k))
        if kind in ("draw", "shop", "pick", "move"):
            put(d.pads[kind], mid(b), 12)
    for x in d.common["picks"]:                          # 고르기 견본
        put(d.owned()[x["role"]], x["sample"], 12)
    for i in range(1, len(d.modes) + 1):
        put(d.pads["mode"], mid(common[f"mode{i}"]), 8)
    def sign(unit, at, amount):
        """남은 양이 값과 같은 미네랄. 눌러 보면 값이 나온다."""
        put(unit, at, 12)
        cli.set_resource(len(cli.units()) - 1, amount)

    for kind, cost, x, y in _terrain.signs(d, cli):
        sign(_design.SIGNS[kind], (x, y), cost)
    for i, p in enumerate((7, 8)):
        put("Start Location", (3 + 4 * i, 3), p)

    for role, unit, hp, armor in unit_settings(d):
        st, enemy = d.stats[unit], hp is not None
        cli.edit("unitdef", "set", path, unit, "--default", "off",
                 "--hp", str(hp if enemy else st["hp"]), "--shields", str(0 if enemy else st["shields"]),
                 "--armor", str(armor), "--build-time", str(st["build_time"]),
                 "--minerals", str(st["minerals"]), "--gas", str(st["gas"]), "--name", d.name(role))
    # 버튼은 값도 시간도 들지 않는다.
    for k in BUTTONS:
        st = d.stats[d.button(k)]
        cli.edit("unitdef", "set", path, d.button(k), "--default", "off", "--hp", str(st["hp"]),
                 "--shields", str(st["shields"]), "--armor", str(st["armor"]), "--build-time", "1",
                 "--minerals", "0", "--gas", "0", "--name", d.name(f"btn_{k}"))
    for kind, unit in d.pads.items():
        cli.edit("unitdef", "set", path, unit, "--name", d.name(f"pad_{kind}"))
    for kind, unit in _design.SIGNS.items():
        cli.edit("unitdef", "set", path, unit, "--name", d.name(f"sign_{kind}"))
    for unit, x in _options.houses(d).items():
        st = d.stats[unit]
        cli.edit("unitdef", "set", path, unit, "--default", "off", "--hp", str(st["hp"]), "--shields", str(st["shields"]),
                 "--armor", str(st["armor"]), "--build-time", str(st["build_time"]), "--minerals", str(st["minerals"]),
                 "--gas", str(st["gas"]), "--name", d.fill(x["name"]))
    for n, x in _options.upgrades(d).items():
        cli.edit("upgrade", "set", path, str(n), "--default-costs", "off", *map(str, (
            "--minerals", upgrade_costs(x)[0], "--mineral-factor", x["step"], "--gas", 0, "--gas-factor", 0,
            "--time", upgrade_costs(x)[4], "--time-factor", 0)))
    for i, m in enumerate(d.modes, 1):
        # CLI 의 프리셋 번호는 0부터, 트리거의 번호는 1부터다. 트리거의 i 번이 읽는 자리는 i - 1 이다.
        cli.edit("preset", "set", path, str(i - 1), "--hp", str(m["hp"]))
    # 얹은 것. 상자와 자리는 타일 단위다.
    for x in objects["locations"]:
        area(x["name"], x["box"])
    for x in objects["units"]:
        put(x["unit"], (x["x"], x["y"]), x["owner"])
        if "resource" in x:
            cli.set_resource(len(cli.units()) - 1, x["resource"])
    for x in objects["unit_settings"]:
        st = d.stats[x["unit"]]
        cli.edit("unitdef", "set", path, x["unit"], "--default", "off", "--hp", str(x.get("hp", st["hp"])),
                 "--shields", str(x.get("shields", 0)), "--armor", str(x.get("armor", st["armor"])),
                 "--build-time", str(st["build_time"]), "--minerals", str(st["minerals"]),
                 "--gas", str(st["gas"]), *(("--name", x["name"]) if "name" in x else ()))

    cli.apply_triggers(scmap.TRIGGER_SEP.join([*triggers(d), *extra_trigs]))
    cli.apply_briefing(scmap.briefing_text([d.fill(s) for s in d.text["briefing"]],
                                           plain(d.fill(d.text["objectives"][0])),      # 브리핑은 색이 다르게 나온다
                                           portraits=[(d.commander, 0)]))
    cli.edit("unitdef", "sync-weapons", path, cli.install)
    patch_chk(cli, {d.weapon(r)["weapon"]: saved_damage(d, r) for r in d.defenders}, d.open_techs(), d.players,
              [d.stats[d.button(k)]["id"] for k in BUTTONS], tops(d))


def upgrade_costs(x):
    """UPGx 에 적을 여섯 값: 미네랄, 미네랄 증가, 가스, 가스 증가, 시간, 시간 증가. 값은 지금 단계만큼 늘어난다."""
    return x["cost"] - _options.START * x["step"], x["step"], 0, 0, x["time"] * _options.FRAMES, 0


def tops(d):
    """여는 업그레이드 번호 → 가장 높은 단계."""
    return {n: _options.START + x["levels"] for n, x in _options.upgrades(d).items()}


def saved_damage(d, role):
    """맵에 적을 (한 발 피해, 강화 한 번에 느는 피해). 안 여는 계열은 느는 피해를 건드리지 않는다."""
    more = _options.bonus(d, role)
    return d.weapon(role)["damage"] - _options.START * more, more or None


def sections(cli):
    """맵의 CHK 구역. 이름 → 바이트."""
    chk = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw, pos, out = f.read(), 0, {}
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
    while pos + 8 <= len(raw):
        tag, size = struct.unpack_from("<4si", raw, pos)
        out[tag.decode("latin1")] = raw[pos + 8:pos + 8 + size]
        pos += 8 + size
    return out


def differs(d, cli, extra_trigs=()):
    """저장된 맵을 다시 읽어 설계와 다른 것을 찾는다.

    유닛 능력치는 맵에서 종류마다 하나뿐이라, 같은 유닛에 값을 다르게 적으면 마지막 것만 남는다.
    그래서 정리한 표가 아니라 설계에 적힌 줄을 하나씩 견준다.
    """
    unix, bad = sections(cli)["UNIx"], []

    def same(where, unit, what, want, got):
        if want != got:
            bad.append(f"{where} ({unit}): 설계의 {what} 는 {want} 인데 맵에는 {got} 입니다. 같은 유닛을 다른 값으로 또 적은 곳이 없는지 보세요")
    guards = [(f"bosses 의 {b['id']}.guard", b["guard"]) for b in d.bosses if "guard" in b]
    for where, x in [*((f"rounds 의 {r['id']}", r) for r in d.rounds), *((f"bosses 의 {b['id']}", b) for b in d.bosses), *guards]:
        u = d.stats[x["unit"]]["id"]
        same(where, x["unit"], "hp", x["hp"], struct.unpack_from("<I", unix, 228 + u * 4)[0] / 256)
        same(where, x["unit"], "실드", 0, struct.unpack_from("<H", unix, 1140 + u * 2)[0])
        same(where, x["unit"], "armor", x.get("armor", 0), unix[1596 + u])
    for role in d.defenders:
        w, where = d.weapon(role), f"roles.defenders 의 {role}"
        now, more = (struct.unpack_from("<H", unix, 3648 + w["weapon"] * 2 + 260 * i)[0] for i in (0, 1))
        plus = _options.bonus(d, role)
        same(where, w["name"], "한 발 피해", w["damage"], now + _options.START * plus)
        if plus:
            same(where, w["name"], "강화 한 번에 느는 피해", plus, more)
        if d.stims(role):
            u = d.stats[w["name"]]["id"]
            same(where, w["name"], "스팀팩 체력", STIM_COST * (d.stims(role) + 1), struct.unpack_from("<I", unix, 228 + u * 4)[0] / 256)
    if _options.upgrades(d):
        got = sections(cli)
        for n, x in _options.upgrades(d).items():
            costs = tuple(struct.unpack_from("<H", got["UPGx"], 62 + 122 * i + n * 2)[0] for i in range(6))
            same("options.upgrades.lines", x["line"], "값과 시간", (0, *upgrade_costs(x)), (got["UPGx"][n], *costs))
        same("options.upgrades.lines", "여는 업그레이드", "단계", True, got["PUPx"] == locked("PUPx", humans=d.players, ups=tops(d)))
    # 라운드의 적과 수, 돈, 시간, 조합식은 모두 트리거에 있다.
    def tidy(text):
        text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", lambda m: f"\\x{ord(m.group()):02X}", text)
        # 트리거 글은 몇몇 유닛을 units.dat 과 다른 이름으로 적는다.
        for ours, theirs in OTHER_NAMES.items():
            text = text.replace(ours, theirs)
        text = text.replace("\\r", "").replace("\\n", " ").replace("\r", "")
        return collections.Counter(filter(None, (re.sub(r"\s+", " ", t).strip() for t in re.split(r"^//-+//\s*$", text, flags=re.M))))
    want, got = tidy(scmap.TRIGGER_SEP.join([*triggers(d), *extra_trigs])), tidy(cli.trigger_text())
    if want != got:
        first = next(iter((want - got) or (got - want)))
        bad.append(f"트리거 {(want - got).total()}개가 맵에 다르게 저장됐습니다. 처음 것: {first[:200]}")
    return bad


def spread(w, h, gap):
    """넓이 w x h 를 gap 칸 간격으로 덮는 점."""
    nx, ny = max(1, round(w / gap)), max(1, round(h / gap))
    return [((i + .5) * w / nx, (j + .5) * h / ny) for j in range(ny) for i in range(nx)]


def unit_settings(d):
    """(역할, 유닛, 체력, 방어력). 같은 유닛을 적도 쓰면 적의 체력과 방어력을 따른다."""
    rows = {}
    for x in d.rounds:
        rows[x["unit"]] = (x["id"], x["unit"], x["hp"], x.get("armor", 0))
    for b in d.bosses:
        for x in (b, b.get("guard")):
            if x:
                rows[x["unit"]] = (x["id"], x["unit"], x["hp"], x.get("armor", 0))
    for role, unit in [*d.owned().items(), ("core", d.unit_of("core"))]:
        n = d.stims(role) if role in d.defenders else 0
        # 못 쓰는 스팀팩 버튼이 남지 않게, 쓸 수 있는 횟수만큼만 체력을 준다.
        rows.setdefault(unit, (role, unit, STIM_COST * (n + 1) if n else None, d.stats[unit]["armor"]))
    return list(rows.values())


# 업그레이드는 선택 항목으로 켠 것만 사람 칸에서 연다. 유닛은 트리거가 만들고, 생산은 버튼 네 개만 연다. 기술은 막아 놓고
# open_techs 만 사람 칸에서 연다.
# 구역마다 (0 으로 비울 앞 바이트 수, 전체 크기). 뒤에 남는 것은 "기본값을 따른다" 표시라
# 1 로 채운다. 플레이어 칸과 맵 기본값 칸이 모두 0 이라 어느 쪽을 봐도 막혀 있다.
LOCKED = {
    "PUNI": (228 * 13, 228 * 25),              # 생산: 플레이어 12 + 기본값, 표시 12
    "UPGR": (46 * 26, 46 * 38),                # 업그레이드: 최대·시작 단계
    "PUPx": (61 * 26, 61 * 38),
    "PTEC": (24 * 26, 24 * 38),                # 기술: 사용 가능·연구 완료
    "PTEx": (44 * 26, 44 * 38),
}
TECHS = {"PTEC": 24, "PTEx": 44}
UPGRADES = {"UPGR": 46, "PUPx": 61}


def locked(tag, techs=(), humans=0, makes=(), ups=()) -> bytes:
    """막아 놓은 구역 하나. techs 는 사람에게만 쓸 수 있고 연구도 끝난 것으로 적는다.

    영웅은 쓸 수 있게만 열어도 되지만, 그러면 같은 기술의 보통 유닛에 회색 버튼이 남는다.
    """
    off, total = LOCKED[tag]
    out = bytearray(b"\0" * off + b"\1" * (total - off))
    n = TECHS.get(tag, 0)
    for t in techs:
        for p in range(humans):
            if t < n:
                out[p * n + t] = out[(12 + p) * n + t] = 1      # 쓸 수 있음, 연구 끝남
                out[off + p * n + t] = 0                        # 기본값을 따르지 않음
    n = UPGRADES.get(tag, 0)
    for u in ups:
        for p in range(humans):
            if u < n:
                out[p * n + u], out[(12 + p) * n + u] = ups[u], _options.START     # 가장 높은 단계, 시작 단계
                out[off + p * n + u] = 0
    for unit in makes if tag == "PUNI" else ():
        for p in range(humans):
            out[p * 228 + unit], out[off + p * 228 + unit] = 1, 0
    return bytes(out)


def patch_chk(cli, damage: dict[int, tuple], techs, humans, makes=(), ups=()):
    """CLI 에 명령이 없거나 일부만 고치는 칸을 CHK 바이트로 고친다.

    무기 피해(UNIx·UNIS)는 정하는 명령이 없고, `tech set` 은 플레이어 칸만 고쳐 맵 기본값에
    "이미 연구됨" 이 남는다.
    """
    chk = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        pos, seen = 0, set()
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            tag = tag.decode("latin1")
            if tag in UNIX_WEAPONS:
                base = pos + 8 + 228 * 16          # 기본값·체력·방패·방어·값·이름 칸 다음
                for w, (dmg, more) in damage.items():
                    if w < UNIX_WEAPONS[tag]:
                        struct.pack_into("<H", raw, base + w * 2, dmg)
                        if more is not None:
                            struct.pack_into("<H", raw, base + (UNIX_WEAPONS[tag] + w) * 2, more)
            if tag in LOCKED:
                if size != LOCKED[tag][1]:
                    raise CliError(f"{tag} 크기가 {size} 입니다 ({LOCKED[tag][1]} 이어야 합니다)")
                raw[pos + 8:pos + 8 + size] = locked(tag, techs, humans, makes, ups)
            seen.add(tag)
            pos += 8 + size
        if not {"UNIx", "PUNI", "PUPx", "PTEx"} <= seen:
            raise CliError("맵에 UNIx·PUNI·PUPx·PTEx 가 다 있지 않습니다")
        with open(chk, "wb") as f:
            f.write(raw)
        out = cli.path + ".tmp" + os.path.splitext(cli.path)[1]
        cli.run("roundtrip", chk, out)
        os.replace(out, cli.path)
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
