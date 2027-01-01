"""키우기: 유닛을 받아(정해 주기, 골라서, 랜덤으로) 늘리고 키워서 적 건물을 부수며 끝까지 가는 협동 유즈맵의 골격.

    python3 recipe.py --design 내설계.json out.scx [--piece 조각.json] [--triggers 더얹을트리거.txt]
    python3 recipe.py --design 내설계.json --check          # 맵은 안 만들고 설계만 잰다
    python3 recipe.py --design 내설계.json --land look.scx  # 거절된 설계의 땅을 눈으로 볼 때
    python3 recipe.py --form                                # 설계의 칸 모두

맵의 내용은 모두 설계에 있다. 검사를 하나라도 넘지 못하면 까닭과 고칠 칸을 말하고 맵을 내보내지 않는다.
"""
import argparse
import os
import re
import struct
import sys
import tempfile

import bw
import design
import land
import plan as planner
import rules
import triggers
from common import FOE, FRAMES, TILESETS, RecipeError, install, scmap, unit_facts

import fix_names      # noqa: E402
import spawn_spots    # noqa: E402

CLOSED = {9, 10, 11}              # 클로킹과 버로우는 닫는다. 적이 못 보거나 숨은 채 안 맞으면 놀이가 멈춘다
ASK = """설계 파일이 없어 맵을 만들지 않았습니다. 레시피는 골격이고 맵의 내용은 그때마다 새로 짭니다.
NOTES.md 의 "새 맵을 설계하는 순서"를 따라 정하고 --design 으로 주세요. 먼저 정할 것:
  1. concept, dilemmas   어떤 상황이고 플레이어가 무엇을 고민하나
  2. start               유닛을 정해 주나, 고르나, 랜덤으로 받나
  3. recruit, heroes     건물에서 뽑나, 뽑기권으로 뽑나, 합치나. 영웅은 어떻게 얻나
  4. sites, rooms        적이 어떻게 나오나(쳐들어오기, 들어가면 나오기, 깔려 있기, 부수면 쏟아지기). 길은 트였나, 막혔나, 갈라지나
  5. end                 보스인가, 정한 건물을 다 부수나, 하나도 안 남기나
칸은 --form 으로 봅니다. examples/ 는 꼴을 보는 것입니다. 베껴서 조금 고치지 마세요."""


# --- 저장되는 표 ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def values(p):
    """유닛 번호 → 맵에 적을 능력치. 저장할 때 쓰고, 저장한 맵을 다시 읽어 견줄 때도 쓴다."""
    out = {}
    for u in [*p.ours.values(), *p.foes.values()]:
        out[u["id"]] = {"hp": u["hp"], "shield": u["shield"], "armor": u["armor"], "ore": u.get("price") or 0, "seconds": u.get("seconds") or (p.stats[u["id"]]["build_time"] / FRAMES if p.towns else 1),
                        "guns": {g: (u["hit"], u.get("bonus") or 0) for g in p.guns(u["id"])}}
    for s in p.sites:
        out[p.number(s["unit"])] = {"hp": s["hp"], "shield": 0, "armor": s["armor"], "ore": 0, "seconds": 1, "guns": {}}
    for unit, one in p.helpers.items():              # 능력으로 나오는 유닛. 안 적은 값은 게임 기본값
        n, s = p.number(unit), p.stat(unit)
        if one.get("hit") or one.get("hp"):
            out[n] = {"hp": one.get("hp") or s["hp"], "shield": 0 if one.get("hp") else s["shields"], "armor": s["armor"], "ore": 0, "seconds": 1, "guns": {g: (one["hit"], 0) for g in p.guns(n)} if one.get("hit") else {}}
    for t in p.towns:                                # 컴퓨터가 뽑을 유닛. foes 에 적은 것은 위에서 넣었다
        taken = {g for u in out.values() for g in u["guns"]}
        for n in sorted({n for b, units in bw.MADE_AT.items() if p.race(b) == t["race"] for n in units} - set(out)) if (t["hp"], t["hit"]) != (1, 1) else []:
            s, guns = p.stats[n], {}
            for part in p.parts(n):
                guns.update({part[k + "_weapon"]: (max(1, round(part[k + "_damage"] * t["hit"])), part[k + "_bonus"]) for k in ("ground", "air") if part[k + "_weapon"] < 130 and part[k + "_weapon"] not in taken})
            taken |= set(guns)
            out[n] = {"hp": round(s["hp"] * t["hp"]), "shield": round(s["shields"] * t["hp"]), "armor": s["armor"], "ore": s["minerals"], "seconds": s["build_time"] / FRAMES, "guns": guns}
    if p.healer:
        out[p.number(p.healer["unit"])] = {"hp": 60, "shield": 0, "armor": 0, "ore": p.healer["price"], "seconds": p.healer["seconds"], "guns": {}}
    for unit, one in [(p.worker, p.build["worker"]), *((b["unit"], b) for b in p.build["list"])] if p.build else []:
        n = p.number(unit)
        out[n] = {"hp": one["hp"], "shield": one.get("shield") or 0, "armor": p.stats[n]["armor"], "ore": one["price"], "seconds": one["seconds"], "guns": {g: (one["hit"], 0) for g in p.guns(n)} if one.get("hit") else {}}
    for unit in p.loads():                           # 탄은 트리거가 채운다. 눌러도 돈이 안 들게 둔다
        s = p.stat(unit_facts.AMMO[unit])
        out[p.number(s["name"])] = {"hp": s["hp"], "shield": s["shields"], "armor": s["armor"], "ore": 0, "seconds": 1, "guns": {}}
    return out


def buttons(p):
    """사람이 누를 수 있는 것: (뽑는 유닛, 공·방업 {번호: 끝 단계}, 한 번짜리 연구, 배울 기술, 처음부터 아는 기술)."""
    guns = lambda n: {s[k] for s in p.parts(n) for k in ("ground_dmg_upgrade", "air_dmg_upgrade")}
    mine = {u["id"] for k, u in p.ours.items() if k not in p.heroes}
    open_ = bw.openings(p.kit, mine, {p.ours[k]["id"] for k in p.heroes}, {str(n): s for n, s in p.stats.items()}, guns, CLOSED)
    if not p.towns and not any(p.stats[f["id"]]["mechanical"] for f in p.foes.values()):       # 기계 적이 없으면 락다운과 그 마나 업은 쓸 데가 없다
        open_["learn"], open_["free"], open_["extra"] = open_["learn"] - {1}, open_["free"] - {1}, open_["extra"] - {21}
    if not any(u["shield"] for u in p.ours.values()):        # 보호막이 없으면 보호막 업그레이드는 쓸 데가 없다
        open_["fight"].pop(15, None)
    made = {p.ours[k]["id"] for k in (p.train or {}).get("units", [])} | ({p.number(p.healer["unit"])} if p.healer else set())
    made |= {bw.MORPH[n][0] for n in made if n in bw.MORPH}
    made |= {p.number(u) for u in (p.worker, *(b["unit"] for b in p.build["list"]))} if p.build else set()
    made |= {p.number(unit_facts.AMMO[u["unit"]]) for u in p.ours.values() if u["unit"] in unit_facts.AMMO}      # 탄이 막혀 있으면 트리거로도 안 채워진다
    top = p.d["upgrade"]["max"]
    return made, {i: top if full else 1 for i, full in open_["fight"].items()}, open_["extra"], open_["learn"], open_["free"]


def fill_tables(sections, p):
    """유닛 배치, 능력치, 생산, 업그레이드, 기술을 채운다. 나머지 섹션은 건드리지 않는다."""
    table, d, seats = dict((name, body) for name, body in sections), p.d, len(p.seats)
    unix = table["UNIx"]
    hp, sh, ar, time, ore, gas = (228 * k for k in (1, 5, 7, 8, 10, 12))
    for n, u in values(p).items():
        for part in [n] + ([p.stats[n]["subunit1"]] if p.stats[n]["subunit1"] != 228 else []):
            unix[part] = 0
            struct.pack_into("<I", unix, hp + part * 4, u["hp"] * 256)
            struct.pack_into("<H", unix, sh + part * 2, u["shield"])
            unix[ar + part] = u["armor"]
            for at, value in ((time, max(1, round(u["seconds"] * FRAMES))), (ore, u["ore"]), (gas, 0)):
                struct.pack_into("<H", unix, at + part * 2, value)
        for g, (hit, bonus) in u["guns"].items():
            struct.pack_into("<H", unix, 228 * 16 + g * 2, hit)
            struct.pack_into("<H", unix, 228 * 16 + 260 + g * 2, bonus)
    made, fight, extra, learn, free = buttons(p)
    puni = table["PUNI"]                         # 컴퓨터와 중립은 트리거가 막히지 않게 모두 열어 둔다
    for s in range(12):
        puni[s * 228:s * 228 + 228] = bytes(int(i in made) for i in range(228)) if s < seats else bytes([1]) * 228
    puni[228 * 12:] = bytes(228) + bytes(228 * 12)
    u = d["upgrade"]
    armor = {s["armor_upgrade"] for one in p.ours.values() for s in p.parts(one["id"])}
    upgx, pupx = table["UPGx"], table["PUPx"]
    pupx[:] = bytes(61 * 26) + bytes(61 * 12)
    for i in [*fight, *extra]:
        first, step = (u["armor"] or (u["first"], u["step"])) if i in armor else (u["first"], u["step"])
        row = (first, step, 0, 0, round(u["seconds"] * FRAMES), 0) if i in fight else (u["extra"], 0, 0, 0, round(u["seconds"] * FRAMES), 0)
        upgx[i] = 0
        for column, value in enumerate(row):
            struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
        for s in range(seats):
            pupx[s * 61 + i] = fight.get(i, 1)
            pupx[732 + s * 61 + i] = u["start"] if i in fight else 0      # 사람마다 시작하는 단계
    tecx, ptex = table["TECx"], table["PTEx"]
    ptex[:] = bytes(len(ptex))
    for t in p.towns:                                # 막아 둔 것이 있으면 스크립트가 거기서 멈춘다
        at = t["seat"] - 1
        pupx[at * 61:at * 61 + 61] = bytes(3 if i < 16 else 1 for i in range(61))
        ptex[at * 44:at * 44 + 44] = bytes([1]) * 44
    for i in learn | free:
        tecx[i] = 0
        for column, value in enumerate((u["extra"], 0, round(u["seconds"] * FRAMES))):
            struct.pack_into("<H", tecx, 44 + column * 88 + i * 2, value)
        for s in range(seats):
            ptex[s * 44 + i] = 1
            ptex[528 + s * 44 + i] = int(i in free)
    table["UNIT"][:] = b"".join(struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16, 3 if unit in (101, 214) else 19 if unit in (176, 177, 178, 188) else 7, owner - 1, 100, 100, 100, 50000 if unit in (176, 177, 178, 188) else 0, 0, 16 * safe, 0, 0)
                                for n, (unit, x, y, owner, safe) in enumerate(p.units()))


def study_times(p, path):
    """저장된 맵에서 사람이 누를 수 있는 업그레이드와 기술이 걸리는 초들."""
    cli, chk = scmap.Cli(path, install()), path + ".read.chk"
    cli.run("chk", path, chk)
    with open(chk, "rb") as f:
        table = {name: bytes(body) for name, body in read_sections(f.read())}
    os.unlink(chk)
    _made, fight, extra, learn, _free = buttons(p)
    rows = [(table["UPGx"], i, 62 + 4 * 122) for i in [*fight, *extra]] + [(table["TECx"], i, 44 + 2 * 88) for i in learn]
    return {round(struct.unpack_from("<H", body, at + i * 2)[0] / FRAMES) if not body[i] else None for body, i, at in rows}


def study_steps(p, path):
    """저장된 맵에서 사람마다 공·방업이 시작하는 단계와 끝 단계 {(시작, 끝)}."""
    cli, chk = scmap.Cli(path, install()), path + ".read.chk"
    cli.run("chk", path, chk)
    with open(chk, "rb") as f:
        pupx = next(bytes(body) for name, body in read_sections(f.read()) if name == "PUPx")
    os.unlink(chk)
    pick = lambda at, usual, s, i: pupx[usual + i] if pupx[1586 + s * 61 + i] else pupx[at + s * 61 + i]
    return {(pick(732, 1525, s - 1, i), pick(0, 1464, s - 1, i)) for s in p.seats for i in buttons(p)[1]}


def reread(p, path):
    """만든 맵을 다시 읽어 설계와 견준다. 다른 것을 글로 돌려준다."""
    cli, chk, out = scmap.Cli(path, install()), path + ".read.chk", []
    cli.run("chk", path, chk)
    with open(chk, "rb") as f:
        table = {name: bytes(body) for name, body in read_sections(f.read())}
    os.unlink(chk)
    unix, trig = table["UNIx"], table["TRIG"]
    get = lambda kind, at: struct.unpack_from(kind, unix, at)[0]
    for n, u in values(p).items():
        got = {"hp": get("<I", 228 + n * 4) // 256, "shield": get("<H", 228 * 5 + n * 2), "armor": unix[228 * 7 + n], "ore": get("<H", 228 * 10 + n * 2),
               "guns": {g: (get("<H", 228 * 16 + g * 2), get("<H", 228 * 16 + 260 + g * 2)) for g in u["guns"]}}
        out += [f"{p.stats[n]['name']} 의 {k} 이 설계는 {u[k]}, 맵은 {v}" for k, v in got.items() if u[k] != v]
        if unix[n]:
            out.append(f"{p.stats[n]['name']} 이 게임 기본값을 쓴다")
    # 스위치 번호와 변수로 쓰는 유닛이 적은 대로 들어갔는가. 죽음 수를 게임이 무시하는 자리에 적지 않았는가
    text = triggers.Script(p).text()
    text = text[:len(text) - len(p.more.strip())] if p.more.strip() else text
    ends = range(0, 2400 * len(re.findall(r"^Trigger\(", text, re.M)), 2400)
    acts = [(t, at) for t in range(0, len(trig) - 2399, 2400) for at in range(t + 320, t + 2368, 32)]
    seen = [trig[at + 16] + 1 for t in ends for at in range(t, t + 320, 20) if trig[at + 15] == 11]
    turned = [struct.unpack_from("<I", trig, at + 20)[0] + 1 for t, at in acts if t in ends and trig[at + 26] == 13]
    for what, got, name in (("보는", seen, r"(?<!Set )Switch"), ("켜는", turned, "Set Switch")):
        if got != [int(n) for n in re.findall(name + r'\("Switch (\d+)"', text)]:
            out.append(f"스위치를 {what} 번호가 다르다(splash-cli 를 새로 빌드하세요)")
    alive = {13, *(s - 1 for s in [*p.seats, *p.computers()])}
    sets = [(t, struct.unpack_from("<I", trig, at + 16)[0], struct.unpack_from("<H", trig, at + 24)[0]) for t, at in acts if trig[at + 26] == 45]
    if any(who < 12 and who not in alive for _t, who, _u in sets):
        out.append(f"맵에 없는 자리의 죽음 수를 바꾸는 동작이 있다(게임이 무시한다. Player {FOE} 칸을 쓰세요)")
    want = [(FOE - 1 if who == f"Player {FOE}" else 13, p.ids[unit]) for who, unit in re.findall(r'Set Deaths\("([^"]+)", "([^"]+)"', text)]
    if [(who, unit) for t, who, unit in sets if t in ends] != want:
        out.append("변수로 쓰는 유닛이나 자리가 적은 것과 다르다")
    placed = [struct.unpack_from("<IHHH", table["UNIT"], i)[1:] for i in range(0, len(table["UNIT"]), 36)]
    if sorted(placed) != sorted((x, y, n) for n, x, y, *_ in p.units()):
        out.append("놓인 유닛이 다르다")
    return out + [f"P{who} 의 {p.stats[n]['name']} ({x // 32}, {y // 32}) 에 파일런의 힘이 안 닿는다" for n, x, y, who in dark(p, table["UNIT"])]


def dark(p, body):
    """저장된 유닛 가운데 꺼져 있으면 안 되는데 꺼진 프로토스 건물 [(번호, x, y, 주인)].

    사람이 누르는 건물, 스스로 움직이는 적 기지의 건물, 쏘아야 하는 포토 캐논만 본다. 장식 건물은 꺼져 있어도 된다.
    """
    rows = [(*struct.unpack_from("<HHH", body, i + 4), body[i + 16] + 1) for i in range(0, len(body) - 35, 36)]
    used = {*p.seats, *(t["seat"] for t in p.towns)}
    return [(n, x, y, who) for x, y, n, who in rows if (n in bw.POWERED and who in used or n == bw.CANNON)
            and not bw.lit((x, y), [(a, b) for a, b, k, own in rows if k == bw.PYLON and own == who])]


# --- 만들기 ---

def ground(p, path, loose=False):
    """땅을 그리고, 자리를 정하고, 잰다. (걸어가는 거리, 알릴 것, 놓은 장식 수, 잘못들)"""
    cli, ramps = land.draw(path, p.d, install())
    g = land.Ground(cli, p, ramps)
    bad = g.settle()
    far, more, look = g.check() if not bad or loose else ({}, [], [])
    bad += more
    if bad and not loose:
        raise RecipeError("땅에 고칠 것이 있습니다.\n- " + "\n- ".join(bad[:12]))
    rows = land.dress(g, p)
    count = len(rows)
    rows += [f"location {a} {b} {c} {e} 0 {name}" for name, (a, b, c, e) in p.places().items()]
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{p.size[0]} {p.size[1]}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", path, "0", "0", f.name, "--install", cli.install)
    return far, look, count, bad


def write_chk(cli, path, p, text=True):
    chk = path + ".chk"
    try:
        cli.run("chk", path, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, p)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(path)
        cli.run("roundtrip", chk, path)
    finally:
        if os.path.exists(chk):
            os.unlink(chk)


def furnish(p, path):
    """지형 맵에 사람, 글, 유닛, 능력치, 트리거를 넣는다."""
    cli, texts = scmap.Cli(path, install()), p.d["texts"]
    race = lambda unit: p.race(p.number(unit))
    first = p.stats[p.kit[0]]["name"] if p.kit else "Terran Marine"
    cli.set_map_name(p.say("title"), p.say("description"))
    scmap.setup_usemap_players(cli, len(p.seats), p.computers(), race(first), race(p.sites[0]["unit"]))
    for t in p.towns:                            # AI 스크립트는 종족이 맞아야 돈다
        cli.edit("player", "set", path, str(t["seat"]), "--race", t["race"], "--slot", "computer", "--force", "2")
    for number, name in enumerate([*texts["forces"], " ", " "], 1):
        cli.edit("force", "set", path, str(number), "--name", name, "--random-allies", "off")
    cli.edit("unitdef", "sync-weapons", path, install())
    for name, shown in p.names().items():
        cli.edit("unitdef", "set", path, name, "--name", shown)
    write_chk(cli, path, p)
    cli.apply_triggers(triggers.Script(p).text())
    cli.apply_briefing(triggers.briefing(p))
    fix_names.apply(path)                        # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
    return spawn_spots.nudge(path)


def build(p, out, gate=True):
    """설계를 재고 맵을 만든다. 모두 통과한 뒤에만 out 자리에 놓는다. 알릴 줄들을 돌려준다."""
    import war
    work = os.path.abspath(out) + ".making.scx"
    try:
        far, look, doodads, _bad = ground(p, work)
        lines = rules.notes(p) + look + [f"바위와 풀 {doodads}개, 깔린 적 {sum(sum(g['foes'].values()) for g in p.hordes)}기(한 명 몫), 포탑 {len(p.posts)}, 장식 건물 {len(p.clutter)}",
                                         "시작 구역에서(타일): " + ", ".join(f"{s['id']} {far[s['id']]:.0f}" for s in p.sites)]
        if gate:
            lines += war.gate(p, far)
        lines += furnish(p, work)
        wrong = reread(p, work)
        if wrong:
            raise RecipeError("만든 맵을 다시 읽으니 설계와 다릅니다. 골격의 잘못입니다: " + "; ".join(wrong[:6]))
        os.replace(work, out)
        return lines
    finally:
        if os.path.exists(work):
            os.unlink(work)


def sketch(p, out):
    """재지 않고 지형과 유닛만 놓은 맵. 걸린 것들을 돌려준다."""
    work = os.path.abspath(out) + ".making.scx"
    try:
        _far, look, _n, bad = ground(p, work, loose=True)
        write_chk(scmap.Cli(work, install()), work, p)
        os.replace(work, out)
        return ["고칠 것: " + b for b in bad] + look
    finally:
        if os.path.exists(work):
            os.unlink(work)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("out", nargs="?", help="만들 .scx 경로")
    a.add_argument("--design", help="설계 JSON")
    a.add_argument("--piece", help="설계에 얹을 조각 JSON. 목록은 뒤에 잇고 표는 덮는다")
    a.add_argument("--triggers", help="맨 뒤에 붙일 트리거 글 파일")
    a.add_argument("--land", action="store_true", help="땅과 유닛만 놓은 맵을 남긴다(놀 수 없는 맵)")
    a.add_argument("--check", action="store_true", help="맵을 만들지 않고 설계만 잰다")
    a.add_argument("--state", action="store_true", help="더 얹을 때 볼 표: 스위치, 로케이션, 변수로 쓰는 유닛")
    a.add_argument("--form", action="store_true", help="설계의 칸 모두")
    args = a.parse_args()
    if args.form:
        print("\n".join(design.table()))
        return
    if not args.design:
        raise RecipeError(ASK)
    extra = ""
    if args.triggers:
        with open(args.triggers, encoding="utf-8") as f:
            extra = f.read()
    p = planner.Plan(args.design, args.piece, extra)
    if args.state:
        for s in p.sites:
            print(s["id"], s["name"], f"부서지면 켜지는 스위치 {p.order[s['id']]}", sep="\t")
        print("로케이션:", ", ".join(p.places()), "\n변수로 쓰는 유닛:", ", ".join(triggers.Script(p).vars.values()))
        return
    if not args.check and not (args.out or "").lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if args.land:
        print("\n".join(sketch(p, args.out)) or "땅에서 걸리는 것은 없습니다. 난이도는 아직 재지 않았습니다.")
        return
    with tempfile.TemporaryDirectory() as temp:
        print("\n".join(build(p, os.path.join(temp, "check.scx") if args.check else args.out)))
    print("통과" if args.check else f"만들었습니다: {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError, ValueError) as e:
        sys.exit(f"오류: {e}")
