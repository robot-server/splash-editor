"""설계 파일을 받아 일꾼으로 포탑을 지어 막는 디펜스 맵을 만든다. 정해진 맵은 없고, 맵마다 달라지는 것은 모두 설계에 있다.

    python3 recipe.py                                  무엇을 정해야 하는지 보여 준다
    python3 recipe.py --format                         설계 파일의 모든 칸
    python3 recipe.py --list-units                     고를 수 있는 이름
    python3 recipe.py --design 설계.json --check        맵을 남기지 않고 최소 품질만 본다
    python3 recipe.py --design 설계.json --tune 새.json  적 체력과 사람 수 배수를 난이도에 맞춘다
    python3 recipe.py --design 설계.json out.scx         맵을 만든다
        [--unlike 먼저만든설계.json ...]  그것과도 닮지 않았는지 본다    [--draft]  거절돼도 땅만 그린 맵을 '못쓰는맵-' 으로 남긴다

SPLASH_CLI 와 SC_INSTALL 이 필요하다. 설계하는 순서는 NOTES.md 에 있다.
"""
import argparse
import glob
import json
import math
import os
import re
import struct
import sys
import tempfile

import kit
from kit import RecipeError, scmap
import balance
import design
import land
import script
import fix_names
import spawn_spots

SPOILED = "못쓰는맵"
ASK = """설계 파일(--design)이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다. 아래를 정해 설계를 적어 주세요.
고를 폭은 NOTES.md 의 '새 맵을 설계하는 순서' 에, 모든 칸은 --format 에 있습니다.

 1. 컨셉과 고민: 어디에서 무엇을 막는가, 플레이어가 계속 무엇을 고민하는가, 난이도
 2. 사람 수는 최대인 7명이 기본이다. 자리를 남기려면 까닭(fewer)을 적는다. 구도: 다 함께 지키는 길 여럿 / 저마다 자기 길 / 한 줄 길 / 가운데로 모이는 길. 끝이 있는가, 도는가
 3. 땅: 타일셋, isom 과 tile 을 어떻게 섞나, 길(걷지만 못 짓는 땅)과 짓는 땅
 4. 포탑: 종족, 무엇을 지으면 무엇이 되나(그대로, 정해진 포탑, 키우기, 랜덤, 벙커)
 5. 살림: 무엇을 받고(표, 미네랄, 가스) 무엇으로 바꾸나(일꾼, 영웅, 목숨, 뽑기, 바꿔 달기, 강화), 상점이 있는가
 6. 적: 종류와 순서, 나오는 방식, 보스가 있는가
 7. 끝: 어떻게 이기고 어떻게 지는가
 8. 글"""


def cell(blob, at, size):
    return int.from_bytes(blob[at:at + size], "little")


def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        size = struct.unpack_from("<i", blob, at + 4)[0]
        out.append([blob[at:at + 4].decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def definitions(d):
    """유닛 번호 → {hp, armor, ore, gas, seconds, weapons {무기: (피해, 한 단계마다)}}."""
    out = {}

    def put(n, **more):
        out.setdefault(n, {"hp": design.TOUGH, "armor": 0, "ore": 0, "gas": 0, "seconds": 1, "weapons": {}}).update(more)
    put(d.worker)
    for a in d.arms.values():
        for n in kit.parts(a["id"]):
            put(n)
        for side, g in a["guns"].items():
            out[kit.parts(a["id"])[-1]]["weapons"][g["weapon"]] = (a.get("air", a["damage"]) if side == "하늘" else a["damage"], a.get("plus", 0))
    for t in d.towers:
        put(t["id"], ore=t["ore"], gas=t["gas"], seconds=t["seconds"])
        for g in t.get("grow", []):
            put(d.arms[g["arm"]]["id"], ore=g["ore"], gas=g["gas"], seconds=g["seconds"])
    p = d.d["builder"].get("pylon")
    if p:
        put(kit.PYLON, ore=p["ore"], gas=p["gas"], seconds=p["seconds"])
    if d.clerk is not None:
        put(d.clerk)
    for f in d.foes.values():
        for n in kit.parts(f["id"]):
            put(n, hp=f["hp"], armor=f["armor"])
        for side, g in kit.guns(f["id"]).items():  # 걷는 동안은 안 때린다. 길이 막혀 멈추면 땅 무기로 포탑을 때린다
            out[kit.parts(f["id"])[-1]]["weapons"][g["weapon"]] = (d.smash(f) if side == "땅" else 1, 0)
    return out


def fill_tables(sections, d, units):
    """능력치, 열린 버튼, 강화, 프리셋, 배치를 채운다. 버튼은 모두 막고 쓰는 것만 연다."""
    table = {name: body for name, body in sections}
    unix, arms = table["UNIx"], 228 * 16
    for n, row in definitions(d).items():
        unix[n] = 0
        struct.pack_into("<I", unix, 228 + n * 4, row["hp"] * 256)
        struct.pack_into("<H", unix, 228 * 5 + n * 2, 0)
        unix[228 * 7 + n] = row["armor"]
        struct.pack_into("<H", unix, 228 * 8 + n * 2, max(1, round(row["seconds"] * kit.FPS)))
        struct.pack_into("<H", unix, 228 * 10 + n * 2, row["ore"])
        struct.pack_into("<H", unix, 228 * 12 + n * 2, row["gas"])
        for gun, (damage, plus) in row["weapons"].items():
            struct.pack_into("<H", unix, arms + gun * 2, damage)
            struct.pack_into("<H", unix, arms + 260 + gun * 2, plus)
    puni, pupx, upgx, ptex = (table[n] for n in ("PUNI", "PUPx", "UPGx", "PTEx"))
    allowed = {t["id"] for t in d.towers} | {d.arms[g["arm"]]["id"] for t in d.towers for g in t.get("grow", [])} | ({kit.PYLON} if d.d["builder"].get("pylon") else set())
    puni[228 * 12:228 * 13] = bytes(int(n in allowed) for n in range(228))
    puni[228 * 13:] = b"\1" * (228 * 12)
    labs = {u["id"]: u for u in d.d.get("upgrades", [])}
    for i in range(61):                    # 설계가 안 적으면 0~255 단계. 2단계부터 찾는 건물은 land.fixtures 가 사람마다 놓는다
        pupx[61 * 24 + i] = labs[i]["levels"] if i in labs else 0
        pupx[61 * 25 + i] = labs[i]["start"] if i in labs else 0
    pupx[61 * 26:] = b"\1" * (61 * 12)
    for i, u in labs.items():
        upgx[i] = 0
        more_ore, more_gas = (u["more"] if u[k] else 0 for k in ("ore", "gas"))
        for k, v in enumerate((u["ore"], more_ore, u["gas"], more_gas, 1, 0)):      # 값은 기본 + 단계 x 오름
            struct.pack_into("<H", upgx, 62 + 122 * k + i * 2, v)
    for i in range(44):                    # 시즈 모드까지 모두 막는다. 그래야 시즈 탱크가 제자리에 선다
        ptex[44 * 24 + i] = ptex[44 * 25 + i] = int(i == 11 and any(a["id"] == 103 for a in d.arms.values()))      # 러커만 묻기를 연다. 묻혀야 쏜다
    ptex[44 * 26:] = b"\1" * (44 * 12)
    for hp, slot in d.slots.items():
        struct.pack_into("<HHBBBBIHHI", table["UPRP"], (slot - 1) * 20, 0, 2, 0, hp, 100, 100, 0, 0, 0, 0)
        table["UPUS"][slot - 1] = 1
    table["UNIT"][:] = b"".join(struct.pack("<IHHHHHHBBBBIHHII", k + 1, x, y, n, 0, 16 * still, 3 if n in (214, 101) else 19 if ore else 7, owner - 1, 100, 100, 100, ore[0] if ore else 0, 0, 16 * still, 0, 0)
                                for k, (n, x, y, owner, still, *ore) in enumerate(units))


def names(d):
    """유닛 종류 → 보일 이름."""
    out = {d.worker: d.d["builder"]["name"]}
    for a in d.arms.values():
        out[a["id"]] = a["name"]
    for f in d.foes.values():
        out[f["id"]] = f["name"]
    for t in d.towers:
        out.setdefault(t["id"], t["name"])
    if d.d["builder"].get("pylon"):
        out[kit.PYLON] = d.d["builder"]["pylon"]["name"]
    if d.shop:
        out[d.clerk] = d.text["token"]
        out[{"저그": 194, "테란": 195, "프로토스": 196}[d.race]] = d.text["pad"]
        for g in d.goods:                  # 이미 이름이 있는 유닛을 세웠으면 그 이름을 그대로 둔다
            out.setdefault(g["show"], g["name"])
        out[kit.TAG] = d.text["price_tag"]
    if d.hearts:
        out[d.hearts["id"]] = d.hearts["name"]
    if d.stack:
        out.update({d.switch: d.stack["name"], d.lamps[0]: d.text["off_pad"], d.lamps[1]: d.text["on_pad"]})
    for u in d.d.get("upgrades", []):
        out[kit.LABS[u["id"]][1]] = u["name"]
    return out


def compare(d, sections, s):
    """저장된 맵을 설계와 견준다. 다르면 모의한 숫자가 헛것이 된다."""
    table, bad = {name: bytes(body) for name, body in sections}, []
    unix = table["UNIx"]
    for n, row in definitions(d).items():
        have = (unix[n], cell(unix, 228 + n * 4, 4) // 256, unix[228 * 7 + n], cell(unix, 228 * 10 + n * 2, 2), cell(unix, 228 * 12 + n * 2, 2))
        want = (0, row["hp"], row["armor"], row["ore"], row["gas"])
        if have != want:
            bad.append(f"{kit.name(n)}: 저장된 (기본값, 체력, 방어력, 미네랄, 가스) 가 {have} 인데 설계는 {want} 입니다")
        for gun, (damage, plus) in row["weapons"].items():
            got = cell(unix, 228 * 16 + gun * 2, 2), cell(unix, 228 * 16 + 260 + gun * 2, 2)
            if got != (damage, plus):
                bad.append(f"{kit.name(n)} 의 무기 피해가 {got} 로 저장됐습니다. 설계는 {(damage, plus)} 입니다. 같은 무기를 쓰는 다른 유닛이 있는지 보세요")
    raw, soft = table["UNIT"], {}
    for o in range(0, len(raw) - 35, 36):      # 무적은 상태 칸(26)에 적어야 듣는다. 옆 칸에 적으면 저장은 되고 게임에서만 안 듣는다
        n, owner = cell(raw, o + 8, 2), raw[o + 16] + 1
        if (n in {143, kit.PYLON, *d.need, *kit.REQUIRED.values()} or owner == 12) and not cell(raw, o + 26, 2) & 16:
            soft[kit.name(n)] = soft.get(kit.name(n), 0) + 1
    if soft:
        bad.append(f"미리 놓은 것이 무적이 아닙니다: {soft}")
    trig = table["TRIG"]
    memory = [struct.unpack_from("<II", trig, a + 16) for t in range(0, len(trig) - 2399, 2400) for a in range(t + 320, t + 2368, 32) if trig[a + 26] == 45 and struct.unpack_from("<I", trig, a + 16)[0] > 26]
    if sorted(memory) != sorted(s.memory()):
        bad.append(f"EUD 자리가 {sorted(memory)} 입니다. 설계는 {sorted(s.memory())} 입니다")
    pairs, want = len(sharing(table)), d.people * (d.people - 1) * d.share
    if pairs != want:
        bad.append(f"land.share: 시야를 나누는 짝이 {pairs}쌍입니다. 설계대로면 {want}쌍입니다")
    return bad


def sharing(table):
    """저장된 맵에서 시야를 나누는 (보는 사람, 보여 주는 사람) 짝. 세력 깃발(FORC)과 트리거의 +Vi 를 함께 본다."""
    force, people = table["FORC"], [p for p in range(1, 9) if table["OWNR"][p - 1] == 6]
    pairs = {(a, b) for a in people for b in people if a != b and force[a - 1] == force[b - 1] and force[16 + force[a - 1]] & 8}
    trig = table["TRIG"]
    for t in range(0, len(trig) - 2399, 2400):
        owners = [p for p in people if trig[t + 2372 + p - 1] or trig[t + 2372 + 17] or trig[t + 2372 + 18 + force[p - 1]]]
        for a in range(t + 320, t + 2368, 32):
            if trig[a + 26] == 15 and trig[a + 20:a + 23] == b"+Vi":
                other = trig[a + 23] - 47
                pairs |= {pair for p in owners if other in people and other != p for pair in ((p, other), (other, p))}      # 어느 쪽이 보든 새는 것이다
    return pairs


def sight(d, sections):
    """저장된 맵에서 사람마다 처음부터 보는 칸. 맵에 놓인 유닛의 시야를 재고, 시야를 나누는 사람의 것을 더한다. 언덕이 가리는 것은 안 잰다."""
    table = {name: bytes(body) for name, body in sections}
    own = {p: set() for p in range(1, d.people + 1)}
    for o in range(0, len(table["UNIT"]) - 35, 36):
        x, y, n = struct.unpack_from("<HHH", table["UNIT"], o + 4)
        p = table["UNIT"][o + 16] + 1
        if p in own and n != 214:
            far = kit.stats()[n]["sight"]
            own[p] |= {(i, j) for i in range(max(0, x // 32 - far), min(d.wide, x // 32 + far + 1)) for j in range(max(0, y // 32 - far), min(d.high, y // 32 + far + 1))
                       if math.dist((i + .5, j + .5), (x / 32, y / 32)) <= far}
    pairs = sharing(table)
    return {p: own[p].union(*(own[b] for a, b in pairs if a == p and b in own)) for p in own}


def placed(d, sections, grid):
    """시작할 때 말썽이 되는 배치: 몸이 벽에 닿아 "유닛을 놓을 수 없다" 는 글이 뜨는 것, 값이 안 보이는 상점.

    건물과 비콘은 자리를 보지 않아 겹쳐도 되고, 앞서 놓인 것과 겹친 유닛은 둘레의 빈 자리로 옮겨진다(OpenBW). 공통 검사 check_map.py 의 no_room 과 같은 규칙이다."""
    raw, bad, before, tags = next(bytes(b) for n, b in sections if n == "UNIT"), [], [], []
    for o in range(0, len(raw) - 35, 36):
        x, y, n = struct.unpack_from("<HHH", raw, o + 4)
        if n == 214:
            continue
        if n == kit.TAG:
            tags.append((x, y, cell(raw, o + 20, 4)))
        v = kit.stats()[n]
        house, item, (left, top, right, bottom) = v["flags"] & 1, v["flags"] & 1 << 11, v["body"]
        box = x - left, y - top, x + right, y + bottom
        if v["flyer"]:
            continue
        over = any(box[0] <= r and box[2] >= l and box[1] <= b and box[3] >= t and (not item or solid) for l, t, r, b, solid in before)
        inside = box[0] >= 0 and box[1] >= 0 and box[2] < d.wide * 32 and box[3] < d.high * 32 - 32
        if not house and not over and not (inside and spawn_spots.stands(grid, v["body"], x, y)):
            bad.append(f"{v['name']} ({x // 32}, {y // 32}): 몸이 벽에 닿아 시작할 때 '유닛을 놓을 수 없다' 는 글이 뜹니다. shop.rooms[].sign 이나 land.decor, extra.units 의 자리를 벽에서 떼세요")
        before.append((*box, house or item))
    for i, room in enumerate(d.rooms, 1):
        for g, (x, y) in zip(d.goods, room["pads"]):
            if g["cost"] and not any(n == g["cost"] and abs(a - x * 32) <= 192 and abs(b - y * 32) <= 192 for a, b, n in tags):
                bad.append(f"shop.rooms[{i}] 의 {g['name']}: 비콘 옆에 값 {g['cost']} 이 안 보입니다")
    return bad


def weapons_clash(d):
    """피해는 무기마다 하나뿐이다. 같은 무기를 쓰는 둘에 다른 피해를 적으면 마지막 것만 남는다."""
    seen, bad = {}, []
    for n, row in definitions(d).items():
        for gun, pair in row["weapons"].items():
            if gun in seen and seen[gun][1] != pair:
                bad.append(f"arms, foes: {kit.name(seen[gun][0])} 과 {kit.name(n)} 은 같은 무기를 씁니다. 피해가 무기마다 하나뿐이라 함께 쓸 수 없습니다. 한쪽을 다른 유닛으로 바꾸세요")
            seen[gun] = (n, pair)
    return bad


def inspect(d, path, rivals=None):
    """땅을 그리고 재고 모의한다. (cli, 땅, 줄, {종류: [까닭]}, 알려 줄 것)."""
    s = script.Script(d)
    wrong = {"뼈대": weapons_clash(d) + s.clashes(), "닮은 맵": design.twins(d.d, rivals or {})}
    cli, ground = land.build(d, path)
    wrong["땅"] = ground.faults
    lines, notes = [], list(ground.notes)
    if not ground.faults:
        lines, wrong["난이도"], more = balance.judge(d, ground)
        notes += more
    return cli, ground, s, lines, wrong, notes


def finish(d, cli, s, out, sketch=False):
    """땅만 있는 맵에 자리, 능력치, 배치, 글, 트리거를 넣는다."""
    work, chk = cli.path, cli.path + ".chk"
    try:
        scmap.setup_usemap_players(cli, d.people, [8], kit.RACES[d.race][1], "zerg")
        for name, (x0, y0, x1, y1) in s.boxes.items():
            cli.edit("location", "add", work, str(x0), str(y0), str(x1), str(y1), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, scmap.find_install())
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, d, s.units())
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        title = d.fill(d.text["title"])
        cli.set_map_name(SPOILED if sketch else title, "검사를 통과하지 못한 설계입니다" if sketch else d.fill(d.text["description"]))
        if sketch:
            return
        for n, name in enumerate(d.text["forces"], 1):
            cli.edit("force", "set", work, str(n), "--name", d.fill(name), "--random-allies", "off", "--shared-vision", "on" if d.share else "off")
        for n, shown in names(d).items():
            cli.edit("unitdef", "set", work, str(n), "--name", shown)
        cli.apply_triggers(s.text())
        plain = design.TAG.sub("", d.text["objectives"])
        face = kit.name(d.worker)          # 말하는 얼굴은 플레이어의 일꾼. 적의 얼굴이 나오면 무슨 맵인지 헷갈린다
        clean = lambda x: re.sub(r"\\x[0-9A-F]{2}", "", d.line(x))
        cli.apply_briefing(scmap.briefing_text([clean(x) for x in d.text["briefing"]], clean(plain), 6500, [(face, 0)]))
        fix_names.apply(work)
        moved = spawn_spots.nudge(work)
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            now = read_sections(f.read())
        bad = compare(d, now, s) + placed(d, now, scmap.walk_grid(cli, d.tileset, 0, 0, d.wide, d.high))
        if bad:
            raise RecipeError(groups={"저장된 맵": bad})
        return moved
    finally:
        if os.path.exists(chk):
            os.unlink(chk)


def build(d, out, rivals=None, draft=False, say=print):
    work = os.path.abspath(out) + f".making{os.getpid()}.scx"
    try:
        cli, _ground, s, lines, wrong, notes = inspect(d, work, rivals)
        say("\n".join(lines))
        for n in notes:
            say("볼 것: " + n)
        if any(wrong.values()):
            if draft:
                folder, name = os.path.split(os.path.abspath(out))
                finish(d, cli, s, out, sketch=True)
                os.replace(work, os.path.join(folder, f"{SPOILED}-{name}"))
                say(f"땅과 배치만 남겼습니다. 배포하지 마세요 → {SPOILED}-{name}")
            raise RecipeError(groups=wrong)
        for line in finish(d, cli, s, out) or []:
            say("벽에 걸려 옮긴 자리: " + line)
        os.replace(work, out)
        if d.eud:
            say("이 맵은 EUD 를 씁니다. 게임에서 확인하지 못했습니다")
        say(f"→ {out}")
    finally:
        if os.path.exists(work):
            os.unlink(work)


def examples(but=None):
    """견줄 예시 설계들."""
    out = {}
    for path in sorted(glob.glob(os.path.join(kit.HERE, "examples", "*.json"))):
        if not but or os.path.realpath(path) != os.path.realpath(but):
            out["예시 " + os.path.basename(path)] = design.read(path)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?")
    p.add_argument("--design")
    p.add_argument("--check", action="store_true")
    p.add_argument("--tune", metavar="새설계.json")
    p.add_argument("--unlike", nargs="*", default=[], metavar="설계.json")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--format", action="store_true")
    p.add_argument("--list-units", action="store_true")
    a = p.parse_args()
    if a.format:
        print(design.tables(), "\n땅 칠하기 (land.paint)\n", land.PAINT, sep="\n")
        return
    if a.list_units:
        print("아래는 자주 쓰는 것의 우리말 이름입니다. 여기 없는 유닛도 영문 이름으로 적으면 됩니다. 게임이 막는 것만 거절합니다.\n")
        for what, table in (("쏘는 유닛 (arms)", kit.ARMS), ("길을 걷는 적 (foes)", kit.FOES), ("짓는 건물 (towers.build)", kit.BUILDS), ("비콘에 올릴 유닛 (shop.clerk)", kit.CLERKS), ("진열품 (sign). 쏘는 유닛도 된다", kit.SIGNS)):
            print(f"{what}: {', '.join(table)}\n")
        return
    if not a.design:
        raise SystemExit(ASK)
    d = design.Design(a.design)
    rivals = {**examples(a.design), **{os.path.basename(x): design.read(x) for x in a.unlike}}
    if a.tune or a.check:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.scx")
            if a.tune:
                _cli, ground = land.build(d, path)
                if ground.faults:
                    raise RecipeError(groups={"땅": ground.faults})
                new = balance.tune(d, ground)
                with open(a.tune, "w", encoding="utf-8") as f:
                    json.dump(new, f, ensure_ascii=False, indent=1)
                print("→", a.tune)
                return
            *_rest, lines, wrong, notes = inspect(d, path, rivals)
            print("\n".join(lines + ["볼 것: " + n for n in notes]))
            if any(wrong.values()):
                raise RecipeError(groups=wrong)
        return
    if not (a.out or "").lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요")
    build(d, a.out, rivals, a.draft)


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
