"""땅이 다 된 맵에 나머지를 굽는다: 플레이어, 로케이션, 배치, 유닛 값, 강화, 막는 버튼, 트리거. 그리고 저장한 맵을 다시 읽어 설계와 견준다."""
import collections
import math
import os
import re
import struct

from common import FPS, NEUTRAL, SIEGED, SPELLS, RecipeError, scmap, unit_facts
from triggers import triggers
import form
import fix_names     # noqa: E402  common 이 스킬의 scripts 폴더를 연다

# units.dat 의 이름 → 트리거 글이 쓰는 이름. 맵을 다시 읽어 견줄 때만 쓴다
OTHER = {
    "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Tank)", "Raszagal (Corsair)": "Raszagal (Dark Templar)", "Gerard DuGalle (BattleCruiser)": "Gerard DuGalle (Ghost)",
    "Protoss Dark Templar (Hero)": "Dark Templar (Hero)", "Disruption Web": "Disruption Field", "Norad II (Crashed)": "Norad II (Crashed Battlecruiser)",
    "Cantina (Unused)": "Cantina", "Mining Platform (Unused)": "Mining Platform", "Ruins (Unused)": "Ruins", "Khadarin Crystal Formation (Unused)": "Kyadarin Crystal Formation",
    "Independent Command Center (Unused)": "Independent Command Center", "Independent Starport (Unused)": "Independent Starport", "Independent Jump Gate (Unused)": "Jump Gate",
    "Rhynadon (Badlands Critter)": "Rhynadon (Badlands)", "Bengalaas (Jungle Critter)": "Bengalaas (Jungle)", "Scantid (Desert Critter)": "Scantid (Desert)",
    "Kakaru (Twilight Critter)": "Kakaru (Twilight)", "Ragnasaur (Ashworld Critter)": "Ragnasaur (Ash World)", "Ursadon (Ice World Critter)": "Ursadon (Ice World)",
    "Starbase (Unused)": "Unused Terran Bldg type 1", "Repair Bay (Unused)": "Unused Terran Bldg type 2", "Unused Protoss Building 1": "Protoss Unused type 1",
    "Unused Protoss Building 2": "Protoss Unused type 2", "Cave (Unused)": "Cave", "Cave-in (Unused)": "Cave-in", "Floor Hatch (Unused)": "Floor Hatch (UNUSED)",
    "Unused Zerg Building 1": "Unused Zerg Bldg"}
SIZE = {"PUNI": (228, 13), "UPGR": (46, 26), "PUPx": (61, 26), "PTEC": (24, 26), "PTEx": (44, 26)}        # 칸 수와, 0 으로 비울 줄 수. 그 뒤 12줄은 "기본값을 따른다" 표시다
SEE = 14                                           # 리빌러는 10칸을 본다. 이만큼씩 띄우면 네모가 빈틈없이 덮인다. 맵의 유닛 수에 들어가 아껴 놓는다
BURROW, HEAL = 11, 34
MELD = {"Protoss Archon": 23, "Protoss Dark Archon": 28}          # 둘을 합치는 기술


def sections(path, cli):
    """맵의 CHK 구역 [[이름, 바이트], ...]."""
    chk = path + ".chk"
    try:
        cli.run("chk", path, chk)
        with open(chk, "rb") as f:
            blob = f.read()
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
    out, at = [], 0
    while at + 8 <= len(blob):
        size = struct.unpack_from("<i", blob, at + 4)[0]
        out.append([blob[at:at + 4].decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def write(path, cli, rows):
    chk, out = path + ".chk", path + ".tmp" + os.path.splitext(path)[1]
    try:
        with open(chk, "wb") as f:
            f.write(b"".join(n.encode("latin1") + struct.pack("<i", len(b)) + bytes(b) for n, b in rows))
        cli.run("roundtrip", chk, out)
        os.replace(out, path)
    finally:
        for p in (chk, out):
            if os.path.exists(p):
                os.unlink(p)


# --- 배치 ---

def spread(b, gap):
    """네모를 gap 칸 간격으로 덮는 점."""
    w, h = b[2] - b[0], b[3] - b[1]
    nx, ny = max(1, round(w / gap)), max(1, round(h / gap))
    return [(b[0] + (i + .5) * w / nx, b[1] + (j + .5) * h / ny) for j in range(ny) for i in range(nx)]


def layout(plan, ground):
    """맵에 놓을 것 [(유닛, (x, y), 주인, 자원, 무적)]. 자리는 타일이다."""
    d, rows, out = plan.d, plan.locations(), []
    mid = lambda k: ((rows[k][0] + rows[k][2]) / 2, (rows[k][1] + rows[k][3]) / 2)
    put = lambda unit, at, owner, ore=0, safe=False: out.append((unit, at, owner, ore, safe))
    look = d["map"]["look"]
    for p in plan.humans:
        # 종족을 대기실에서 고르는 자리에는 게임이 시작 자리에 본건물과 일꾼 넷을 놓아 준다
        home = plan.place(plan.lane(p), *plan.build["bases"][p - 1]["at"]) if plan.build else plan.desk(p) if plan.halls else plan.drop(p)
        put("Start Location", home, p)
        for unit, at in plan.props(p):
            put(unit, at, p)
        if d["runner"]:
            put(d["runner"]["unit"], plan.desk(p), p)
        for at in spread(d["annex"][p - 1], SEE) if d["annex"] else ():
            put("Map Revealer", at, p)
        own = [rows[f"L{plan.lane(p)} zone"]] if plan.each else []
        if plan.each and "all" in look:
            own = [rows[f"L{n} zone"] for n in plan.lanes]
        for b in own:
            for at in spread(b, SEE):
                put("Map Revealer", at, p)
        if plan.halls:
            n = plan.hall_of(p)
            for at in spread(plan.hall_box(n, [0, 0, *d["hall"]["size"]]), SEE):
                put("Map Revealer", at, p)
        if plan.arena and "arena" in look:
            put("Map Revealer", plan.arena_place(*plan.arena["boss"]), p)
    for n in plan.lanes:
        for k, v in plan.units.items():
            for at in plan.posts(n, k):                    # 아직 아무도 안 켠 포탑. 주인이 없어 쏘지 않는다
                put(v["unit"], at, NEUTRAL)
    if not plan.each:                                     # 함께 쓰는 길은 그 둘레만 밝힌다. 리빌러도 맵의 유닛 수에 들어가 아껴 놓는다
        spots = []
        for x, y in (q for r in range(len(plan.roads)) for q in ground.track(1, r, 1)):
            if all(math.dist((x, y), q) > SEE - 1 for q in spots):
                spots.append((x, y))
        for p in plan.humans:
            for at in spots:
                put("Map Revealer", at, p)
    for key, kind in plan.field_beacons().items():
        for n in plan.lanes:
            at = {"arena": "send", "gift": "give"}.get(key, key)
            if f"L{n} {at}" in rows:
                put(kind, mid(f"L{n} {at}"), NEUTRAL)
    if plan.arena:
        put(plan.field_beacons()["arena"], mid("arena_out"), NEUTRAL)
    signs = plan.signs()
    for n in range(1, len(plan.halls) + 1):
        pads = [(p["id"], mid(f"H{n} {p['id']}"), p["beacon"], plan.sample(p)) for p in plan.pads]
        sends = [(f"send{q}", mid(f"H{n} send{q}")) for q in plan.humans] if d["options"].get("send") else []
        modes = [(f"mode{i}", mid(f"H{n} mode{i}")) for i in range(1, len(d["modes"]) + 1)]
        more = [(k, mid(f"H{n} {k}")) for k in [f"guide{i}" for i in range(1, len(plan.guides) + 1)] + ["skip"] * bool(plan.skip)]
        taken = [(x - 2, y - 1.5, x + 2, y + 1.5) for _k, (x, y), *_r in pads + sends + modes + more] + [rows[f"P{p} desk"] for p in plan.halls[n - 1]]
        for key, at, kind, show in pads:
            put(kind, at, NEUTRAL)
            for unit, far, sign in ((show, 2.4, False), (signs[key][0], 2.6, True)):
                if not unit:
                    continue
                got = ground.free(at, unit, taken, far=far)
                if not got:
                    raise RecipeError(f"pads.{key}: 비콘 곁에 {'값을 적은 물건' if sign else '견본'}을 놓을 자리가 없습니다. 비콘끼리 가로 6칸, 세로 5칸 넘게 띄우거나 상점을 넓히세요")
                taken.append(got[1])
                put(unit, got[0], NEUTRAL, signs[key][1] if sign and unit.startswith("Mineral Field") else 0)
        for key, at in sends:
            put(plan.field_beacons().get("sell", "Protoss Flag Beacon"), at, int(key[4:]))      # 받을 사람의 색이 보이고, 그 자리가 비면 비콘도 없다
            got = ground.free(at, signs["send"][0], taken, far=2.6)
            if not got:
                raise RecipeError("options.send.at: 비콘 곁에 값을 적은 물건을 놓을 자리가 없습니다. 비콘 사이를 넓히세요")
            taken.append(got[1])
            put(signs["send"][0], got[0], NEUTRAL, signs["send"][1] if signs["send"][0].startswith("Mineral Field") else 0)
        for _key, at in modes:
            put(plan.mode_beacon, at, 8)
        kinds = plan.field_beacons()
        for k in [f"guide{i}" for i in range(1, len(plan.guides) + 1)] + ["skip"] * bool(plan.skip):
            put(kinds[k.rstrip("0123456789")], mid(f"H{n} {k}"), NEUTRAL)
        for x, y, many in plan.pictures(n):                # 어디에 몇을 세우는지 작게 세워 둔 그림
            for i in range(many):
                put(plan.tokens[plan.pay_of(plan.patterns[0])]["unit"], (x + (i - (many - 1) / 2) * .9, y), NEUTRAL)
    for q in plan.humans if plan.gift else ():
        put(plan.field_beacons()["gift"], mid(f"gift{q}"), q)
    for k, m in enumerate(plan.mothers):
        put(m["unit"], mid(f"nest{k}"), 8, 0, not m["hp"])
    if plan.build:
        import base
        for unit, at, owner, ore in base.layout(plan):
            put(unit, at, owner, ore)
    for p in plan.computers:                                  # 컴퓨터의 시작 자리도 걷는 땅이어야 한다
        put("Start Location", ground.track(plan.lanes[0], 0)[0], p)
    return out


def units(plan):
    """값과 이름을 적는 유닛: {영문 이름: {hp, shields, armor, build_time, minerals, gas, name}}."""
    d, out = plan.d, {}

    def put(unit, name=None, **given):
        s = plan.stats[unit]
        out[unit] = {"name": name and form.plain(name), **{k: given.get(k, s[k]) for k in ("hp", "shields", "armor", "build_time", "minerals", "gas")}}
    for g in (plan.units, plan.tokens):
        for v in g.values():
            put(v["unit"], v["name"])
    if d["runner"]:
        put(d["runner"]["unit"], d["runner"]["name"])
    for f in plan.foes.values():
        put(f["unit"], f["name"], hp=max(1, round(f["hp"])), shields=0, armor=f["armor"])
    for m in plan.mothers:
        put(m["unit"], m["name"], **({"hp": round(m["hp"]), "shields": 0, "armor": m["armor"]} if m["hp"] else {}))
    for b in plan.arena.get("bosses", []):
        put(b["unit"], b["name"], hp=round(b["hp"]), shields=0, armor=b.get("armor", 0))
    if plan.build:
        import base
        roles = {v["unit"]: v["name"] for v in plan.units.values()}
        for unit, (ore, gas, secs) in base.opened(plan).items():
            put(unit, roles.get(unit), minerals=ore, gas=gas, build_time=max(1, round(secs * FPS)))
    price = {p["id"]: p for p in plan.pads}
    for key, (unit, n) in plan.signs().items():
        name = price[key]["name"] if key in price else ""
        put(unit, plan.say("sign", name=name, price=plan.tag(price[key])) if key in price else plan.price({"ore": n}))
    for k, kind in {**{f"pad {b}": b for b in {p["beacon"] for p in plan.pads}}, **plan.field_beacons()}.items():
        text = {"mix": "merge_pad", "sell": "sell_pad", "guide": "guide_pad", "skip": "skip_pad", "gift": "gift_pad"}.get(k, "beacon")
        if text in plan.text:
            put(kind, plan.say(text))
    if plan.buttons:
        put(plan.buttons["house"]["unit"], plan.buttons["house"]["name"])
        for x in plan.pressed().values():
            put(x["unit"], x["name"], build_time=1, minerals=0, gas=0)
    return out


# --- 굽기 ---

def grid(tag, fill, people):
    """사람마다의 표 하나. fill(사람, 칸) 이 값을 주면 그 칸만 연다: (줄 묶음 → 값)."""
    width, zero = SIZE[tag]
    out = bytearray(b"\0" * (width * zero) + b"\1" * (width * 12))
    for p in range(people):
        for i, values in fill.items():
            if i < width:
                for row, v in values.items():
                    out[width * (row + p) + i] = v
                out[width * (zero + p) + i] = 0
    return out


def bake(plan, cli, ground, extra=()):
    d, path = plan.d, cli.path
    for key, sound in plan.text.get("sounds", {}).items():
        try:
            cli.run("has-asset", cli.install, sound)          # 없는 소리는 게임에서 조용히 안 난다
        except scmap.CliError:
            raise RecipeError(f"text.sounds.{key}: 설치본에 {sound} 가 없습니다. `splash-cli has-asset` 으로 있는 소리를 찾아 적으세요")
    scmap.setup_usemap_players(cli, plan.people, plan.computers, plan.races[0], "zerg")
    for p, race in enumerate(plan.race, 1):
        if race != plan.race[0] or race == "pick":
            cli.edit("player", "set", path, str(p), "--race", "userselect" if race == "pick" else race)
    for i, name in enumerate(plan.say("forces"), 1):
        # 시야를 나누면 남의 터까지 처음부터 다 보인다. 함께 막는 맵이나 설계가 바랄 때만 켠다
        share = i == 2 or not plan.each or "all" in d["map"]["look"]
        cli.edit("force", "set", path, str(i), "--name", name, "--shared-vision", "on" if share else "off")
    # 엔진은 주인이 안 가 본 땅에 건물을 세우지 않는다. 컴퓨터의 가리개만 걷는다. 사람의 화면은 그대로 검다
    cli.edit("fog", "all", path, ",".join(map(str, plan.computers)), "off")
    cli.set_map_name(plan.say("title"), plan.say("description").replace("\\r\\n", "\n"))
    for name, b in plan.locations().items():
        cli.edit("location", "add", path, *(str(round(v * 32)) for v in b), "--name", name)
    table = units(plan)
    for unit, v in table.items():
        if v["name"]:
            cli.edit("unitdef", "set", path, unit, "--default", "off", "--name", v["name"])
    for i, percent in enumerate(plan.presets):        # CLI 의 번호는 0부터, 트리거의 번호는 1부터다
        cli.edit("preset", "set", path, str(i), "--hp", str(percent))
    made = triggers(plan) + list(extra)
    cli.apply_triggers(scmap.TRIGGER_SEP.join(made))
    face = next(iter(plan.units.values()))["unit"]
    cli.apply_briefing(scmap.briefing_text(list(plan.say("briefing")), form.plain("\\r\\n".join(plan.say("objectives"))), portraits=[(face, 0)]))
    cli.edit("unitdef", "sync-weapons", path, cli.install)
    rows = sections(path, cli)
    fill(plan, dict((n, b) for n, b in rows), table, layout(plan, ground))
    write(path, cli, rows)
    fix_names.apply(path)
    bad = differs(plan, cli, made)
    if bad:
        raise RecipeError("저장한 맵이 설계와 다릅니다. 맵을 내보내지 않습니다.\n" + "\n".join(f"- {b}" for b in bad[:12]))
    return made


def opened(plan):
    """사람이 만들 수 있는 유닛의 번호, 여는 업그레이드 {번호: 단계}, 처음부터 아는 기술, 처음부터 돼 있는 업그레이드, 연구해야 하는 기술."""
    makes = {plan.stats[x["unit"]]["id"] for x in plan.pressed().values()}
    ups = {n: x["levels"] for x in plan.lines.values() for n in x["numbers"]}
    techs = {BURROW} if any(u["unit"] == "Zerg Lurker" for u in plan.units.values()) else set()
    techs |= {SPELLS[n][0] for n in plan.spells()}
    ready, study = set(), set()
    if plan.build:
        import base
        makes |= {plan.stats[u]["id"] for u in base.opened(plan)}
        trained = {plan.units[k]["unit"] for k in plan.build["arms"]} | set(plan.build["extra"])
        for unit in trained:
            techs |= set(base.TECHS.get(unit, []))
            ready |= set(base.READY.get(unit, []))
        study = {SPELLS[n][0] for n in plan.build["techs"] if base.STUDY[n][1]}
        techs |= {SPELLS[n][0] for n in plan.build["techs"] if not base.STUDY[n][1]} | {t for n, t in {**MELD, "Terran Medic": HEAL}.items() if n in trained}
    return makes, ups, techs, ready, study


def lessons(plan):
    """기술 번호 → (미네랄, 가스, 프레임, 마나). 연구는 누르면 바로 끝난다."""
    out = {SPELLS[n][0]: (0, 0, 1, round(x["mana"])) for n, x in plan.spells().items()}
    for n, x in (plan.build["techs"] if plan.build else {}).items():
        out[SPELLS[n][0]] = (round(x.get("ore", 0)), round(x.get("gas", 0)), frames(x.get("seconds", 0)), round(x.get("mana", SPELLS[n][1])))
    return out


def shots(plan):
    """기술의 무기 번호 → 피해. 사람이 안 적은 것도 원래 값을 적는다. 0 으로 비어 있으면 피해가 0 이 될 수 있다."""
    out = {w: round(damage) for _i, _m, w, damage, _who in SPELLS.values() if w is not None}
    out |= {SPELLS[n][2]: round(x["damage"]) for n, x in plan.spells().items() if SPELLS[n][2] is not None}
    for n, x in (plan.build["extra"] if plan.build else {}).items():
        for side in ("ground", "air"):
            if x.get("damage") and plan.stats[n][f"{side}_weapon"] < 130:
                out[plan.stats[n][f"{side}_weapon"]] = round(x["damage"])
            elif x.get("damage") and unit_facts.gun(n, side):        # 포탑, 인터셉터, 스캐럽에 달린 무기
                out[unit_facts.gun(n, side)["weapon"]] = round(x["damage"])
    for role in plan.fighters:                             # 시즈 모드는 다른 무기다. 탱크 모드의 피해에 원래의 비율을 곱한다
        g = plan.weapon(role)
        if plan.units[role]["unit"] in SIEGED and g:
            out[SIEGED[plan.units[role]["unit"]][0]] = min(65535, round(g["damage"] * SIEGED[plan.units[role]["unit"]][1]))
    return out


def frames(seconds):
    return max(1, round(seconds * FPS))


def costs(plan):
    """업그레이드 번호 → (미네랄, 증가, 가스, 증가, 프레임, 증가)."""
    secs = plan.d["upgrade"].get("seconds", 0) if plan.d["upgrade"] else 0
    return {n: (round(x["ore"]), round(x["step"]), 0, 0, frames(secs), 0) for x in plan.lines.values() for n in x["numbers"]}


def fill(plan, table, values, things):
    unix = table["UNIx"]
    for name, v in values.items():
        i = plan.stats[name]["id"]
        unix[i] = 0
        struct.pack_into("<I", unix, 228 + i * 4, v["hp"] * 256)
        unix[228 * 7 + i] = min(255, v["armor"])
        for column, n in ((5, v["shields"]), (8, v["build_time"]), (10, v["minerals"]), (12, v["gas"])):
            struct.pack_into("<H", unix, 228 * column + i * 2, n)
    for role in plan.fighters:
        for g in plan.guns(role):
            struct.pack_into("<H", unix, 228 * 16 + g["weapon"] * 2, g["damage"])
            struct.pack_into("<H", unix, 228 * 16 + 260 + g["weapon"] * 2, plan.bonus(g))
            if "UNIS" in table and g["weapon"] < 100:
                struct.pack_into("<H", table["UNIS"], 228 * 16 + g["weapon"] * 2, g["damage"])
                struct.pack_into("<H", table["UNIS"], 228 * 16 + 200 + g["weapon"] * 2, plan.bonus(g))
    for w, damage in shots(plan).items():
        struct.pack_into("<H", unix, 228 * 16 + w * 2, damage)
        if "UNIS" in table and w < 100:
            struct.pack_into("<H", table["UNIS"], 228 * 16 + w * 2, damage)
    for role in plan.fighters:
        g = plan.weapon(role)
        if plan.units[role]["unit"] in SIEGED and g:
            struct.pack_into("<H", unix, 228 * 16 + 260 + SIEGED[plan.units[role]["unit"]][0] * 2, round(plan.bonus(g) * SIEGED[plan.units[role]["unit"]][1]))
    makes, ups, techs, ready, study = opened(plan)
    table["PUNI"][:] = grid("PUNI", {i: {0: 1} for i in makes}, plan.people)
    begin = {n: x["start"] for x in plan.lines.values() for n in x["numbers"]}
    for tag in ("UPGR", "PUPx"):
        if tag in table:
            table[tag][:] = grid(tag, {**{i: {0: 1, 12: 1} for i in ready}, **{i: {0: n, 12: begin[i]} for i, n in ups.items()}}, plan.people)
    for tag in ("PTEC", "PTEx"):
        if tag in table:
            table[tag][:] = grid(tag, {**{i: {0: 1, 12: 0} for i in study}, **{i: {0: 1, 12: 1} for i in techs}}, plan.people)
    for n, row in lessons(plan).items():
        table["TECx"][n] = 0
        for column, value in enumerate(row):
            struct.pack_into("<H", table["TECx"], 44 + column * 88 + n * 2, value)
    for n, row in costs(plan).items():
        table["UPGx"][n] = 0
        for column, value in enumerate(row):
            struct.pack_into("<H", table["UPGx"], 62 + column * 122 + n * 2, value)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, round(x * 32), round(y * 32), plan.stats[u]["id"], 0, 16 if safe else 0, 7 | 16 * bool(ore), owner - 1, 100, 100, 100, ore, 0, 16 if safe else 0, 0, 0)
        for n, (u, (x, y), owner, ore, safe) in enumerate(things))


# --- 다시 읽어 견주기 ---

def differs(plan, cli, made):
    """저장된 맵을 다시 읽어 설계의 줄과 하나씩 견준다. 유닛 값은 종류마다 하나라, 같은 유닛에 다른 값을 적으면 마지막 것만 남는다."""
    got, bad = dict((n, b) for n, b in sections(cli.path, cli)), []
    unix = got["UNIx"]
    if any(b >> (c - 1) & 1 for c in plan.computers for b in got["MASK"]):
        bad.append("MASK: 컴퓨터에게 가려진 땅이 있어 트리거로 만드는 건물이 안 섭니다")

    def same(where, want, have):
        if want != have:
            bad.append(f"{where}: 설계 {want}, 맵 {have}")
    for k, f in plan.foes.items():
        i = plan.stats[f["unit"]]["id"]
        same(f"foes.{k}", (max(1, round(f["hp"])), 0, f["armor"]), (struct.unpack_from("<I", unix, 228 + i * 4)[0] / 256, struct.unpack_from("<H", unix, 1140 + i * 2)[0], unix[1596 + i]))
    for k in plan.fighters:
        for g in plan.guns(k):
            same(f"units.{k}", (g["damage"], plan.bonus(g)), tuple(struct.unpack_from("<H", unix, 3648 + w + g["weapon"] * 2)[0] for w in (0, 260)))
    for n, row in lessons(plan).items():
        same(f"기술 {n}번", row, tuple(struct.unpack_from("<H", got["TECx"], 44 + 88 * i + n * 2)[0] for i in range(4)))
    for w, damage in shots(plan).items():
        same(f"무기 {w}번", damage, struct.unpack_from("<H", unix, 3648 + w * 2)[0])
    for n, row in costs(plan).items():
        same(f"upgrade {n}번", row, tuple(struct.unpack_from("<H", got["UPGx"], 62 + 122 * i + n * 2)[0] for i in range(6)))

    def tidy(text):
        text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", lambda m: f"\\x{ord(m.group()):02X}", text)
        for ours, theirs in {**OTHER, "Spider Mine": "Vulture Spider Mine"}.items():
            text = text.replace(f'"{ours}"', f'"{theirs}"')
        text = text.replace("\\r", "").replace("\\n", " ").replace("\r", "")
        return collections.Counter(filter(None, (re.sub(r"\s+", " ", t).strip() for t in re.split(r"^//-+//\s*$", text, flags=re.M))))
    want, have = tidy(scmap.TRIGGER_SEP.join(made)), tidy(cli.trigger_text())
    if want != have:
        first, other = next(iter(want - have), ""), next(iter(have - want), "")
        bad.append(f"트리거 {(want - have).total()}개가 다르게 저장됐습니다. 처음 것: {first[:300]} / 맵의 것: {other[:300]}")
    return bad
