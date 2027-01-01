#!/usr/bin/env python3
"""돌아가며 컨트롤 판을 만들고 다 같이 깨는 맵의 골격. 설계를 받아 재 보고, 통과하면 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check                     # 맵은 안 만들고 재기만 한다
    python3 recipe.py --design 설계.json --terrain-only ground.scx   # 구도와 지형만 빨리 본다

설계 하나에 구도·명단·수치·보이는 글이 다 들어간다. 무엇을 어떤 차례로 정하는지는 NOTES.md 에 있다.
examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap  # noqa: E402
import design as form  # noqa: E402
import fight  # noqa: E402
import ground  # noqa: E402
import play  # noqa: E402
import quality  # noqa: E402
import rules  # noqa: E402

GUIDE = """설계가 필요합니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 아래를 정해 JSON 파일 하나에 적으세요.
  1. 컨셉 한 문장과 고민 두세 가지            concept, choices
  2. 무엇을 겨루나: 목표와 적의 행동          goals, orders
  3. 셈과 끝맺음, 돈, 시간, 정원              rules, turn, watch
  4. 명단: 유닛, 값, 바꾼 능력치, 영웅        roster, units
  5. 맵 크기, 타일셋, 경기장, 공방            people, map, terrain, grounds, hall, decor
  6. 혼자 들어왔을 때 나오는 판 (빼도 된다)   solo
  7. 모든 글과 소리                           text, sounds
그다음: python3 recipe.py --design 설계.json --check"""

FORM, RULES, TEXTS, PLAN = "설계 형식", "규칙: roster, goals, orders, rules, solo", "글: text", "구도: map, grounds, hall"
GROUND, HARD, TURNS = "지형: terrain, looks", "난이도: solo.boards", "진행 모의"

# 비콘마다 곁에 세우는 이름표. 유닛 종류마다 이름을 하나씩만 가질 수 있어 서로 다른 유닛을 쓴다. hall.signs 로 바꾼다
SIGNS = {"start": "Khalis Crystal", "mine": "Data Disc", "foe": "Psi Emitter", "ground": "Khaydarin Crystal", "flip": "Young Chrysalis",
         "goal": "Uraj Crystal", "order": "Zerg Flag Beacon", "give_up": "Flag", "button": "Terran Flag Beacon", "to_mine": "Protoss Beacon", "to_foe": "Zerg Beacon",
         "start_spot": rules.MARK}
PRICE_TAG = "Mineral Field (Type 1)"         # 진열대의 값. 남은 양이 값이다
SUPPLIES, BUILD_TIME = 10, 10                # 종족마다 인구 건물 수, 뽑는 시간(1/15초)


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다."""

    def __init__(self, groups: dict[str, list[str]]):
        self.groups = {k: v for k, v in groups.items() if v}
        super().__init__("\n".join(f"[{k}] {len(v)}건\n" + "\n".join(f"  - {r}" for r in v) for k, v in self.groups.items()))


def no_twins(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    twins = sorted({k for k in keys if keys.count(k) > 1})
    if twins:
        raise Refused({FORM: [f"같은 자리에 {k} 를 두 번 적었습니다. 하나만 남기세요" for k in twins]})
    return dict(pairs)


UNITS: dict = {}


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=no_twins)


def load(path: str) -> tuple[dict, dict, list[str]]:
    """(편 설계, 명단 유닛의 사실, 알릴 것)"""
    try:
        return form.settle(load_json(path), UNITS)
    except form.Bad as e:
        raise Refused({FORM: e.rows}) from None


UNITS |= load_json(os.path.join(HERE, "units.json"))


def examples() -> dict:
    folder = os.path.join(HERE, "examples")
    return {f: load(os.path.join(folder, f))[0] for f in sorted(os.listdir(folder)) if f.endswith(".json")}


def survey(path: str, design: dict, facts: dict) -> tuple[list[str], list[str]]:
    """지형을 깔고 (걸리는 것, 알릴 것)을 돌려준다. 절벽 조각이 만들 때마다 조금씩 달라 가끔만 걸리는 자리가 있다."""
    for _ in range(3):
        bad, notes = quality.terrain(ground.lay(path, design, facts), design, facts, UNITS)
        if not bad or len(bad) > 3:
            break
    return bad, notes


def examine(design: dict, facts: dict, path: str) -> dict:
    """잴 수 있는 것을 모두 재고, 못 노는 것을 종류별로 한꺼번에 알린다. path 에는 지형을 깐 맵이 남는다."""
    bad, notes, report = {RULES: quality.rules(design, facts), TEXTS: quality.texts(design), PLAN: quality.looks(design, facts)}, [], {}
    if not bad[RULES]:
        bad[HARD], notes, report = quality.balance(design, facts)
        more, length = quality.flow(design, facts)
        notes, report = notes + more, report | length
    if not bad[PLAN]:
        bad[PLAN] = quality.plan(design, facts, UNITS)
        if not bad[PLAN]:
            bad[GROUND], more = survey(path, design, facts)
            notes += more
            if not bad[RULES] and not bad[TEXTS]:
                bad[TURNS] = play.rehearse(design, facts, UNITS)
    bad["소리: sounds"] = [f"sounds.{k}: 설치본에 {v} 가 없습니다. `splash-cli has-asset` 으로 있는 소리를 찾아 적으세요"
                         for k, v in design.get("sounds", {}).items() if not heard(v)]
    if any(bad.values()):
        raise Refused(bad)
    return report | {"notes": notes}


def heard(path: str) -> bool:
    return subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), path], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0


# --- 조립 ---

def signs(design: dict) -> dict[str, str]:
    return SIGNS | design["hall"]["signs"]


def standing(design: dict, facts: dict, shop: list[dict]) -> list[tuple]:
    """처음 놓는 유닛 (유닛, x픽셀, y픽셀, 주인 0~11, 짝의 번호, 자원량). 짝은 애드온이 붙은 건물이다. 공방과 견본은 모두 중립 P12 것이다."""
    hall, out, men, sign, keeper = design["hall"], [], range(design["people"]), signs(design), 11
    px = lambda v: round(v * 32)
    put = lambda unit, spot, who, amount=0, mate=None: out.append((unit, px(spot[0]), px(spot[1]), who, mate, amount))
    for item in shop:
        n = len(out)
        x, y, w, h = (item[k] for k in "xywh")
        mid, pair = (x + w / 2, y + h / 2), bool(item["addon"])
        put(item["unit"], mid, keeper, mate=n + 1 if pair else None)
        if pair:
            put(item["addon"], (x + w + 1, y + 2), keeper, mate=n)
        for _ in range(5 if item["unit"] == "Zerg Hive" else 0):           # 라바가 모자라지 않게 겹쳐 둔다
            put(item["unit"], mid, keeper)
    races = sorted({item["unit"].split()[0] for item in shop})
    for i, race in enumerate(races):
        l, t, r, b = hall["supply"]
        for _ in range(SUPPLIES):
            put(rules.SUPPLY[race], (l + (r - l) * (2 * i + 1) / 6, (t + b) / 2), keeper)
    for name, (x, y) in [*hall["buttons"].items(), *([("give_up", hall["give_up"])] if "give_up" in hall else [])]:
        put(sign["button"], (x, y), keeper)
        put(sign[name], (x, y - 1.5), keeper)
    for u, x, y in ground.shelf_spots(design, facts):                       # 견본, 비콘, 값만큼 남은 미네랄
        put(sign["button"], (x, y), keeper)
        put(u, (x - 1.3, y - 2.2), keeper)
        put(PRICE_TAG, (x + 1.4, y - 2.2), keeper, design["roster"][u]["price"])
    yard, wide = hall["yard"], hall["pad_width"]
    mid = (yard[1] + yard[3]) / 2
    put(sign["to_mine"], (yard[0] + wide / 2, mid), keeper)
    put(sign["to_foe"], (yard[2] - wide / 2, mid), keeper)
    for g in range(1, len(design["grounds"]) + 1):
        for p in men:
            for side in ground.sides_of(design):
                put(sign["start_spot"], ground.start_spot(design, g, p + 1, side), keeper)
    x, y = hall["seats"]
    for p in men:
        put("Start Location", ((yard[0] + yard[2]) / 2, mid), p)
        put(hall["picker"], (x + (p % 3 - 1) * hall["gap"], y + (p // 3 - 1) * hall["gap"]), p)
        for spot in ground.lookouts(design, p + 1):
            put("Map Revealer", spot, p)
    put("Start Location", ground.start_spot(design, 1, 1, "b"), 7)
    return out


def pack_units(rows: list[tuple]) -> bytes:
    """UNIT 섹션. 모두 무적으로 둔다. 자원은 남은 양이 유효하다는 표시(0x10)를 켜야 게임이 읽는다. 애드온은 게임이 붙은 것으로 알게 서로의 번호를 적는다."""
    ids, out = {k: v["id"] for k, v in fight.by_name().items()} | {"Start Location": 214, "Map Revealer": 101}, b""
    for n, (unit, x, y, who, mate, amount) in enumerate(rows):
        out += struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, ids[unit], 512 if mate is not None else 0, 28, 0x13 if amount else 3, who, 100, 100, 100,
                           amount, 0, 16, 0, mate + 1 if mate is not None else 0)
    return out


def allowed(design: dict, facts: dict, shop: list[dict]) -> dict[bytes, bytes]:
    """명단의 유닛만 뽑게 하고, 그 유닛이 쓰는 기술과 업그레이드만 처음부터 끝내 두는 표. 나머지 버튼은 안 보인다."""
    ids = {k: v["id"] for k, v in fight.by_name().items()}
    may = {ids[u] for u, f in facts.items() if f["from"] != "shelf"} | {ids[b["addon"]] for b in shop if b["addon"]}
    may |= {ids[fight.CARRIED[u]] for u in facts if u in fight.CARRIED} | {ids[x] for f in facts.values() for x in f.get("becomes", [])}
    make = bytes(n in may for n in range(228))
    techs = bytes(any(n in f["tech"] for f in facts.values()) for n in range(44))
    ups = bytes(any(n in f["upgrade"] for f in facts.values()) for n in range(61))
    return {b"PTEx": techs * 24 + techs * 2 + bytes(44 * 12), b"PUPx": ups * 24 + ups * 2 + bytes(61 * 12),
            b"PUNI": make * 12 + make + bytes(228 * 12)}


def damages(design: dict) -> dict[int, int]:
    """설계가 바꾼 피해: 무기 번호 → 값. 포탑과 실린 유닛의 무기까지 함께 바꾼다."""
    return {w: e["damage"] for u, e in design["roster"].items() if "damage" in e for w in fight.guns_of(u)}


def patch(cli, tables: dict[bytes, bytes], heights: dict[int, int], hits: dict[int, int]) -> None:
    """CLI 로 하나씩 고치기에는 많거나 고칠 수 없는 표를 통째로 적는다. 

    heights 는 로케이션 번호 → 안 볼 높이(7 이면 땅, 56 이면 하늘), hits 는 무기 번호 → 피해."""
    tables = dict(tables)
    chk, packed = cli.path + ".chk", cli.path + ".tools.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = f.read()
        at, out, seen = 0, b"", False
        while at + 8 <= len(raw):
            name, size = raw[at:at + 4], int.from_bytes(raw[at + 4:at + 8], "little")
            body = raw[at + 8:at + 8 + size]
            if name in tables:
                new = tables.pop(name)
                if name != b"UNIT" and len(new) != size:
                    raise ValueError(f"{name.decode()} 의 크기가 다릅니다: {size}")
                body = new
            if name == b"MRGN":
                body = bytearray(body)
                for n, flags in heights.items():
                    struct.pack_into("<H", body, (n - 1) * 20 + 18, flags)
                body, seen = bytes(body), True
            if name == b"UNIx":
                body = bytearray(body)
                for w, damage in hits.items():
                    struct.pack_into("<H", body, 228 * 16 + w * 2, damage)
                body = bytes(body)
            out += name + len(body).to_bytes(4, "little") + body
            at += 8 + size
        if tables or not seen:
            raise ValueError(f"맵에 없는 표가 있습니다: {', '.join(k.decode() for k in tables)}")
        with open(chk, "wb") as f:
            f.write(out)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def set_units(cli, design: dict, facts: dict, shop: list[dict]) -> dict[int, dict]:
    """값, 바꾼 능력치, 이름을 적는다. 기본값을 끄면 맵에 적힌 능력치를 쓰므로 원래 값을 함께 적는다. 적은 값을 돌려준다."""
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    label, stats, hall, sign = design["text"]["labels"], fight.by_name(), design["hall"], signs(design)
    wants = {}
    for u, e in design["roster"].items():
        own = {k: e[k] for k in ("hp", "shields", "armor", "name") if k in e}
        wants[u] = {"minerals": e["price"], "gas": 0, "build_time": BUILD_TIME} | own
        for later in facts[u].get("becomes", []):
            wants[later] = {"minerals": 0, "gas": 0, "build_time": BUILD_TIME} | own
        if u in fight.CARRIED:
            wants[fight.CARRIED[u]] = {"minerals": 0, "gas": 0}
    wants |= {b["addon"]: {"minerals": 0, "gas": 0, "build_time": 45} for b in shop if b["addon"]}
    names = {hall["picker"]: "civilian", sign["start_spot"]: "start_spot", **{sign[k]: k for k in ("button", "to_mine", "to_foe", *hall["buttons"])}}
    names |= ({sign["give_up"]: "give_up"} if "give_up" in hall else {}) | ({rules.FEEDER: "supply"} if any(b["unit"] == "Zerg Hive" for b in shop) else {})
    wants |= {u: {"name": label[k]} for u, k in names.items()}
    if "raze" in design["goals"]:
        wants[design["goals"]["raze"]["unit"]] = {"hp": design["goals"]["raze"]["hp"], "name": label["raze"]}
    done = {}
    for unit, change in wants.items():
        row = stats[unit]
        now = {k: change.get(k, row[k]) for k in ("hp", "shields", "armor", "build_time", "minerals", "gas")}
        flags = [x for k, v in now.items() for x in ("--" + k.replace("_", "-"), str(v))]
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", *flags, *(["--name", change["name"]] if "name" in change else []))
        done[row["id"]] = now
    return done


def briefing(text: dict, fill: dict, face: str = rules.CIV) -> str:
    who, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{face}", 0);\n']
    for line in text["briefing"]:
        line = line.format(**fill)
        ms = 2500 + 80 * len(line)
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 300});\n')
    goal = rules.esc(text["objectives"].format(**fill))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])


CARRIES = {"Bring": 3, "Deaths": 15, "Command": 2, "Kills": 5}                  # 유닛을 가리키는 조건과 동작의 번호
DOES = {"Kill Unit": 22, "Kill Unit At Location": 23, "Remove Unit": 24, "Remove Unit At Location": 25, "Move Location": 38, "Move Unit": 39, "Create Unit": 44,
        "Set Deaths": 45, "Order": 46, "Give Units to Player": 48, "Modify Unit Energy": 50, "Modify Unit Hanger Count": 53}


def swapped(text: str, saved: bytes) -> list[str]:
    """트리거 글의 유닛과 저장본의 유닛 번호가 다른 것. CLI 는 어떤 이름을 다른 번호로 적는다(Unused Zerg Building 2 → 145).

    값을 적는 칸이 그렇게 바뀌면 두 값이 한 칸에 섞이는데, 글만 보는 모의는 모른다."""
    ids = {k: v["id"] for k, v in fight.by_name().items()} | {"Any unit": 229, "Men": 230, "Buildings": 231, "Factories": 232}
    blocks, bad = re.split(r"^Trigger\(", text, flags=re.M)[1:], collections.Counter()
    for n, block in enumerate(blocks[:len(saved) // 2400]):
        when, do = block.split("Conditions:", 1)[1].split("Actions:", 1)
        row = saved[n * 2400:n * 2400 + 2400]
        for part, kinds, cells in ((when, CARRIES, [(row[o + 15], row[o + 12:o + 14]) for o in range(0, 320, 20)]),
                                   (do, DOES, [(row[o + 26], row[o + 24:o + 26]) for o in range(320, 2368, 32)])):
            wrote = [(name, args) for name, args in (play.split(x.strip().rstrip(";")) for x in part.split("\n") if x.strip().endswith(";")) if name in kinds]
            got = [(kind, int.from_bytes(unit, "little")) for kind, unit in cells if kind in kinds.values()]
            if len(wrote) != len(got):
                bad[f"트리거 {n + 1} 의 조건이나 동작 수가 글과 다릅니다"] += 1
                continue
            for (name, args), (kind, unit) in zip(wrote, got):
                want = next((a for a in args if a in ids), None)
                if kinds[name] != kind or want is not None and ids[want] != unit:
                    bad[f"트리거의 {want}({ids.get(want)}) 가 저장본에는 {unit} 번입니다"] += 1
    return [f"{k} ({n}곳)" for k, n in bad.items()]


def readback(cli, people: int, stats: dict, tables: dict, hits: dict[int, int], triggers: str) -> list[str]:
    """저장된 맵을 다시 읽어 적은 것과 같은지 본다."""
    from compare_maps import load as sections
    s, bad = sections(cli.path), []
    for n, now in stats.items():
        x, at, got = s["UNIx"], 0, []
        for size, key in ((1, "default"), (4, "hp"), (2, "shields"), (1, "armor"), (2, "build_time"), (2, "minerals"), (2, "gas")):
            got.append((key, int.from_bytes(x[at + n * size:at + n * size + size], "little")))
            at += 228 * size
        got = dict(got) | {"hp": dict(got)["hp"] // 256}
        bad += [f"유닛 {n} 의 {k}: {got[k]} (바라는 값 {v})" for k, v in (now | {"default": 0}).items() if got[k] != v]
    bad += [f"무기 {w} 의 피해가 {v} 이 아닙니다" for w, v in hits.items() if struct.unpack_from("<H", s["UNIx"], 228 * 16 + w * 2)[0] != v]
    if s["OWNR"][:8] != bytes([6] * people + [0] * (7 - people) + [5]):
        bad.append(f"P1~P{people} 은 사람, P8 은 컴퓨터 자리여야 합니다: {list(s['OWNR'][:8])}")
    bad += [f"{k.decode()} 표가 다릅니다" for k, v in tables.items() if k != b"UNIT" and s[k.decode()] != v]
    if len(s["UNIT"]) != len(tables[b"UNIT"]):
        bad.append("놓인 유닛 수가 다릅니다")
    count = triggers.count("){\n")
    if len(s["TRIG"]) // 2400 != count:
        bad.append(f"트리거가 {len(s['TRIG']) // 2400}개입니다 (바라는 값 {count})")
    bad += swapped(triggers, s["TRIG"])
    text = cli.trigger_text()
    bad += [f"트리거에 {x} 가 있습니다" for x in ("No Location", "Unknown") if x in text]
    return bad


def refused_name(out: str) -> str:
    return out[:-4] + "-거절됨.scx"


def build(out: str, design: dict, facts: dict, *, extra: dict | None = None, extra_triggers: str = "", checked: bool = False,
          keep_refused: bool = False) -> dict:
    """checked 는 examine 을 이미 거친 설계를 다시 만들 때."""
    extra, slots = extra or {}, rules.slots(design)
    if re.search(r'Set Deaths\(\s*"?Player (9|1[0-2])\b', extra_triggers):
        raise ValueError("얹는 트리거가 P9~P12 에 Set Deaths 를 합니다. 게임이 무시합니다. P8 칸에 두세요")
    if "eud" not in design.get("bend", {}) and re.search(r"\bMemory|EUD|EPD", extra_triggers):
        raise ValueError("EUD 는 사용자가 바랄 때만 씁니다. 사용자가 한 말을 bend.eud 에 적고 맵 설명에 EUD 를 쓴다고 알리세요")
    clash = [u["unit"] for u in extra.get("units", []) if u.get("owner") == 8 and (rules.HOST, u["unit"]) in slots.values()]
    if clash:
        raise ValueError(f"P8 의 {', '.join(clash)} 죽음 수는 진행이 값을 적는 칸입니다. 죽으면 값이 틀어지니 다른 유닛을 얹으세요")
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp, text, report = out + ".part.scx", design["text"], {}
    try:
        try:
            if not checked:
                report = examine(design, facts, tmp)
            elif bad := survey(tmp, design, facts)[0]:
                raise Refused({GROUND: bad})
        except Refused:
            if keep_refused and os.path.exists(tmp):
                os.replace(tmp, refused_name(out))
            raise
        cli, shop = scmap.Cli(tmp), ground.shop_of(design, facts, UNITS["size"])
        script, places = rules.Script(design, facts, shop), ground.boxes(design, facts, shop)
        for name, box in places.items():
            cli.edit("location", "add", tmp, *(str(round(v * 32)) for v in box), "--name", name)
        for spot in extra.get("locations", []):          # 얹는 트리거가 이름으로 부르므로 트리거보다 먼저
            cli.edit("location", "add", tmp, *(str(v) for v in spot["box"]), "--name", spot["name"], "--tiles")
        cli.set_map_name(text["title"], text["description"].format(**script.fill))
        scmap.setup_usemap_players(cli, design["people"], [8], "terran", "zerg")
        # 시야 공유는 남의 경기장까지 보여 준다. 구경하는 맵(watch: all)에서만 켠다
        for force, key in ((1, "people"), (2, "computer")):
            cli.edit("force", "set", tmp, str(force), "--name", text["forces"][key], "--random-allies", "off", "--allied-victory", "off",
                     "--shared-vision", "on" if force == 1 and design["watch"] == "all" else "off")
        for p in range(1, design["people"] + 1):
            cli.edit("player", "set", tmp, str(p), "--color", str(p - 1))
        stats, hits = set_units(cli, design, facts, shop), damages(design)
        triggers = script.text(extra_triggers)
        cli.apply_triggers(triggers)
        cli.apply_briefing(briefing(text, script.fill, script.civ))
        numbers = {line.split(")  ")[-1].strip(): int(line.split()[0]) for line in cli.run("location", "list", tmp).splitlines() if line.split()[:1] and line.split()[0].isdigit()}
        # 뜬 건물을 잡는 자리는 하늘만, 도착을 보는 시작 자리는 땅만 본다
        heights = {numbers[n]: 7 for n in places if n == "shop air"} | {numbers[n]: 56 for n in places if n.startswith("start ")}
        tables = allowed(design, facts, shop) | {b"UNIT": pack_units(standing(design, facts, shop))}
        patch(cli, tables, heights, hits)
        wrong = readback(cli, design["people"], stats, tables, hits, triggers)
        if wrong:
            raise RuntimeError("만든 맵을 다시 읽어 보니 설계와 다릅니다. 맵을 내보내지 않았습니다.\n  - " + "\n  - ".join(wrong[:12]))
        # 컴퓨터가 안 가 본 검은 땅에는 트리거로 건물이 안 선다. 컴퓨터의 가리개만 걷는다. 사람 화면은 그대로 검다
        cli.edit("fog", "all", tmp, "8", "off")
        for u in extra.get("units", []):
            cli.place(u["unit"], u["x"], u["y"], owner=u.get("owner", 12))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return report | {"triggers": triggers.count("){\n")}


def show(design: dict, report: dict, notes: list[str]) -> None:
    if report.get("rows"):
        print(f"혼자 하는 판({design['solo']['level']})마다 이기는 부대의 비율:", " ".join(f"{100 * r['share']:.0f}%" for r in report["rows"]))
    if "party" in report:
        solo = [f"혼자 {report['solo_minutes']:.0f}분"] if report["solo_minutes"] else []
        print("한 판:", ", ".join(solo + [f"{n}명 {m:.0f}분" for n, (_, m, _) in report["party"].items()]))
    for line in notes + report.get("notes", []):
        print("알림:", line)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (JSON)")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 재기만 한다")
    ap.add_argument("--terrain-only", action="store_true", help="구도와 지형만 재고 지형만 깐 맵을 남긴다")
    ap.add_argument("--keep-refused", action="store_true", help="거절돼도 지형을 볼 수 있게 '이름-거절됨.scx' 를 남긴다")
    ap.add_argument("--extra", help="더 얹을 로케이션·유닛 파일 (JSON)")
    ap.add_argument("--extra-triggers", help="더 얹을 트리거 파일 (SCMDraft 글 꼴)")
    args = ap.parse_args(argv)
    if not args.design or not (args.out or args.check):
        print(GUIDE, file=sys.stderr)
        return 2
    try:
        design, facts, notes = load(args.design)
        if args.terrain_only:
            bad = {RULES: quality.rules(design, facts), PLAN: quality.looks(design, facts) or quality.plan(design, facts, UNITS)}
            more = []
            if not bad[PLAN]:
                bad[GROUND], more = survey(args.out, design, facts)
            show(design, {"notes": more}, notes)
            if any(bad.values()):
                print(f"고쳐야 합니다.\n{Refused(bad)}", file=sys.stderr)
                if os.path.exists(args.out):
                    os.replace(args.out, refused_name(args.out))
                    print(f"눈으로 볼 수 있게 지형을 남겼습니다(쓰지 마세요): {refused_name(args.out)}", file=sys.stderr)
                return 1
            print(f"지형 통과: {args.out} (지형만 있는 맵입니다)")
            return 0
        here = os.path.realpath(args.design)
        if "similar" not in design.get("bend", {}):
            same = quality.copied(design, {k: v for k, v in examples().items() if here != os.path.join(HERE, "examples", k)})
            if same:
                raise Refused({"예시와 너무 같음": same})
        if args.check:
            with tempfile.TemporaryDirectory() as tmp:
                show(design, examine(design, facts, os.path.join(tmp, "ground.scx")), notes)
            print("통과")
            return 0
        extra_triggers = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra_triggers = f.read()
        report = build(args.out, design, facts, extra=load_json(args.extra) if args.extra else None, extra_triggers=extra_triggers,
                       keep_refused=args.keep_refused)
    except Refused as e:
        print(f"설계를 고쳐야 합니다. 맵을 만들지 않았습니다.\n{e}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, OSError, RuntimeError, scmap.CliError) as e:
        print(f"실패: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    show(design, report, notes)
    print(f"만들었습니다: {args.out} (트리거 {report['triggers']}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
