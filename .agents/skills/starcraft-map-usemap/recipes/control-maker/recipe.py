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
import json
import os
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap  # noqa: E402
import fight  # noqa: E402
import ground  # noqa: E402
import play  # noqa: E402
import quality  # noqa: E402
import rules  # noqa: E402

GUIDE = """설계가 필요합니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 아래를 정해 JSON 파일 하나에 적으세요.
  1. 컨셉 한 문장과 고민 두세 가지          concept, choices
  2. 명단: 판에 넣을 수 있는 유닛과 값       roster
  3. 맵 크기, 타일셋, 경기장 1~3가지, 공방   people, map, terrain, grounds, hall, decor
  4. 목숨, 정원, 시간, 끝나는 차례           rules
  5. 혼자 할 때 나오는 판 6개 이상           solo.boards
  6. 모든 글                                 text
그다음: python3 recipe.py --design 설계.json --check"""

FORM, ROSTER, TEXTS, PLAN = "설계 형식", "명단과 수치: roster, rules, solo", "글: text", "구도: map, grounds, hall"
GROUND, HARD, FLOW, TURNS = "지형: terrain, grounds[].look", "난이도: solo.boards, roster", "길이: rules", "진행 모의"

# 비콘마다 곁에 세우는 이름표. 종류마다 이름을 하나씩만 가질 수 있어 서로 다른 유닛을 쓴다
SIGNS = {"start": "Khalis Crystal", "mine": "Data Disc", "foe": "Psi Emitter", "ground": "Khaydarin Crystal", "flip": "Young Chrysalis"}
QUIT, BUTTON, TO_MINE, TO_FOE = "Flag", "Terran Flag Beacon", "Protoss Beacon", "Zerg Beacon"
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


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=no_twins)


def load(path: str) -> tuple[dict, dict]:
    return load_json(path), load_json(os.path.join(HERE, "units.json"))


def examples() -> dict:
    folder = os.path.join(HERE, "examples")
    return {f: load_json(os.path.join(folder, f)) for f in sorted(os.listdir(folder)) if f.endswith(".json")}


def survey(path: str, design: dict, units: dict) -> list[str]:
    """지형을 깔고 걸리는 것을 돌려준다. 절벽 조각이 만들 때마다 조금씩 달라 가끔만 걸리는 자리가 있다."""
    for _ in range(3):
        bad = quality.terrain(ground.lay(path, design), design, units)
        if not bad or len(bad) > 3:
            break
    return bad


def examine(design: dict, units: dict, path: str) -> dict:
    """잴 수 있는 것을 모두 재고, 어긋난 것을 종류별로 한꺼번에 알린다. path 에는 지형을 깐 맵이 남는다."""
    form = quality.shape(design)
    if form:
        raise Refused({FORM: form})
    bad, report = {ROSTER: quality.roster(design, units), TEXTS: quality.texts(design), PLAN: quality.looks(design)}, {}
    if not bad[ROSTER]:
        bad[HARD], report = quality.balance(design, units)
        bad[FLOW], more = quality.flow(design, report["rows"])
        report |= more
    if not bad[PLAN] and not bad[ROSTER]:
        bad[PLAN] = quality.plan(design, units)
        if not bad[PLAN]:
            bad[GROUND] = survey(path, design, units)
            if not bad[TEXTS]:
                bad[TURNS] = play.rehearse(design, units)
    if any(bad.values()):
        raise Refused(bad)
    return report


# --- 조립 ---

def standing(design: dict, shop: list[dict]) -> list[tuple]:
    """처음 놓는 유닛 (유닛, x픽셀, y픽셀, 주인 0~11, 짝의 번호). 짝은 애드온이 붙은 건물이다."""
    hall, out, men = design["hall"], [], range(design["people"])
    px = lambda v: round(v * 32)
    put = lambda unit, spot, who: out.append((unit, px(spot[0]), px(spot[1]), who, None))
    for item in shop:
        n = len(out)
        x, y, w, h = (item[k] for k in "xywh")
        pair = bool(item["addon"])
        out.append((item["unit"], px(x + w / 2), px(y + h / 2), 6, n + 1 if pair else None))
        if pair:
            out.append((item["addon"], px(x + w + 1), px(y + 2), 6, n))
        if item["unit"] == "Zerg Hive":                  # 라바가 모자라지 않게 겹쳐 둔다
            out += [(item["unit"], px(x + w / 2), px(y + h / 2), 6, None)] * 5
    l, t, r, b = hall["supply"]
    for i, race in enumerate(sorted({item["unit"].split()[0] for item in shop})):
        out += [(rules.SUPPLY[race], px(l + (r - l) * (2 * i + 1) / 6), px((t + b) / 2), 6, None)] * SUPPLIES
    for name, sign in SIGNS.items():
        x, y = hall["buttons"][name]
        put(BUTTON, (x, y), 11)
        put(sign, (x, y - 1.5), 11)
    put(BUTTON, hall["give_up"], 11)
    put(QUIT, (hall["give_up"][0], hall["give_up"][1] - 1.5), 11)
    yard, wide = hall["yard"], hall.get("pad_width", 5)
    put(TO_MINE, (yard[0] + wide / 2, (yard[1] + yard[3]) / 2), 11)
    put(TO_FOE, (yard[2] - wide / 2, (yard[1] + yard[3]) / 2), 11)
    for g in range(1, len(design["grounds"]) + 1):
        for p in men:
            for side in ground.SIDES:
                put(rules.MARK, ground.start_spot(design, g, p + 1, side), 6)
    x, y = hall["seats"]
    for p in men:
        put("Start Location", ((hall["yard"][0] + hall["yard"][2]) / 2, (yard[1] + yard[3]) / 2), p)
        put(rules.CIV, (x + (p % 3 - 1) * .8, y + (p // 3 - .5) * .8), p)
        for spot in ground.lookouts(design):
            put("Map Revealer", spot, p)
    put("Start Location", hall["console"], 6)
    put("Start Location", ground.start_spot(design, 1, 1, "b"), 7)
    return out


def pack_units(rows: list[tuple]) -> bytes:
    """UNIT 섹션. 모두 무적으로 둔다. 애드온은 게임이 붙은 것으로 알게 서로의 번호를 적는다."""
    ids, out = {k: v["id"] for k, v in fight.by_name().items()} | {"Start Location": 214, "Map Revealer": 101}, b""
    for n, (unit, x, y, who, mate) in enumerate(rows):
        out += struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, ids[unit], 512 if mate is not None else 0, 28, 3, who, 100, 100, 100,
                           0, 0, 16, 0, mate + 1 if mate is not None else 0)
    return out


def allowed(design: dict, units: dict, shop: list[dict]) -> dict[bytes, bytes]:
    """명단의 유닛만 뽑게 하고, 그 유닛이 쓰는 기술과 업그레이드만 처음부터 끝내 두는 표. 나머지 버튼은 안 보인다."""
    ids, facts = {k: v["id"] for k, v in fight.by_name().items()}, [units["units"][u] for u in design["roster"]]
    may = {ids[u] for u in design["roster"]} | {ids[b["addon"]] for b in shop if b["addon"]}
    may |= {ids["Protoss Scarab"]} if "Protoss Reaver" in design["roster"] else set()
    may |= {ids[x] for f in facts for x in f.get("becomes", [])}
    make = bytes(n in may for n in range(228))
    techs = bytes(any(n in f["tech"] for f in facts) for n in range(44))
    ups = bytes(any(n in f["upgrade"] for f in facts) for n in range(61))
    return {b"PTEx": techs * 24 + techs * 2 + bytes(44 * 12), b"PUPx": ups * 24 + ups * 2 + bytes(61 * 12),
            b"PUNI": make * 12 + make + bytes(228 * 12)}


def patch(cli, tables: dict[bytes, bytes], air: int) -> None:
    """CLI 로 하나씩 고치기에는 많거나 고칠 수 없는 표를 통째로 적는다. air 는 하늘만 보는 로케이션의 번호."""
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
                struct.pack_into("<H", body, (air - 1) * 20 + 18, 7)     # 낮은·중간·높은 땅을 뺀다
                body, seen = bytes(body), True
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


def set_units(cli, design: dict, units: dict, shop: list[dict]) -> dict[int, dict]:
    """값과 이름을 적는다. 기본값을 끄면 맵에 적힌 능력치를 쓰므로 원래 값을 함께 적는다. 적은 값을 돌려준다."""
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    label, stats = design["text"]["labels"], fight.by_name()
    names = {rules.CIV: "civilian", rules.MARK: "start_spot", BUTTON: "button", TO_MINE: "to_mine", TO_FOE: "to_foe", SIGNS["start"]: "start",
             SIGNS["mine"]: "clear_mine", SIGNS["foe"]: "clear_foe", SIGNS["ground"]: "ground", SIGNS["flip"]: "flip", QUIT: "give_up",
             rules.FEEDER: "supply"}
    wants = {u: {"minerals": price, "gas": 0, "build_time": BUILD_TIME} for u, price in design["roster"].items()}
    for u in design["roster"]:
        for later in units["units"][u].get("becomes", []):
            wants[later] = {"minerals": 0, "gas": 0, "build_time": BUILD_TIME}
    wants["Protoss Scarab"] = {"minerals": 0, "gas": 0}
    wants |= {b["addon"]: {"minerals": 0, "gas": 0, "build_time": 45} for b in shop if b["addon"]}
    wants |= {u: {"name": label[k]} for u, k in names.items()}
    done = {}
    for unit, change in wants.items():
        row = stats[unit]
        now = {k: change.get(k, row[k]) for k in ("hp", "shields", "armor", "build_time", "minerals", "gas")}
        flags = [x for k, v in now.items() for x in ("--" + k.replace("_", "-"), str(v))]
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", *flags, *(["--name", change["name"]] if "name" in change else []))
        done[row["id"]] = now
    return done


def briefing(text: dict, fill: dict) -> str:
    who, body = 'Briefing("All players"){\n', ['\tShow Portrait("Terran Civilian", 0);\n']
    for line in text["briefing"]:
        line = line.format(**fill)
        ms = 2500 + 80 * len(line)
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 300});\n')
    goal = rules.esc(text["objectives"].format(**fill))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])


def readback(cli, stats: dict, tables: dict, triggers: int, places: list[str]) -> list[str]:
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
    if s["OWNR"][6:8] != b"\x07\x05":
        bad.append("P7 은 중립, P8 은 컴퓨터 자리여야 합니다")
    bad += [f"{k.decode()} 표가 다릅니다" for k, v in tables.items() if k != b"UNIT" and s[k.decode()] != v]
    if len(s["UNIT"]) != len(tables[b"UNIT"]):
        bad.append("놓인 유닛 수가 다릅니다")
    if len(s["TRIG"]) // 2400 != triggers:
        bad.append(f"트리거가 {len(s['TRIG']) // 2400}개입니다 (바라는 값 {triggers})")
    text = cli.trigger_text()
    bad += [f"트리거에 {x} 가 있습니다" for x in ("No Location", "Unknown") if x in text]
    bad += [f"로케이션 {x} 가 없습니다" for x in places if f'"{x}"' not in text and x in ("yard", "shop", "hall")]
    return bad


def refused_name(out: str) -> str:
    return out[:-4] + "-거절됨.scx"


def build(out: str, design: dict, units: dict, *, extra: dict | None = None, extra_triggers: str = "", checked: bool = False,
          keep_refused: bool = False) -> dict:
    """checked 는 examine 을 이미 거친 설계를 다시 만들 때."""
    if re.search(r'Set Deaths\(\s*"?Player (9|1[0-2])\b', extra_triggers):
        raise ValueError("얹는 트리거가 P9~P12 에 Set Deaths 를 합니다. 게임이 무시합니다. P8 칸에 두세요")
    clash = [u["unit"] for u in (extra or {}).get("units", []) if u.get("owner") == 8 and (rules.HOST, u["unit"]) in rules.VARS.values()]
    if clash:
        raise ValueError(f"P8 의 {', '.join(clash)} 죽음 수는 진행이 값을 적는 칸입니다. 죽으면 값이 틀어지니 다른 유닛을 얹으세요")
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp, text, report = out + ".part.scx", design["text"], {}
    try:
        try:
            if not checked:
                report = examine(design, units, tmp)
            elif bad := survey(tmp, design, units):
                raise Refused({GROUND: bad})
        except Refused:
            if keep_refused and os.path.exists(tmp):
                os.replace(tmp, refused_name(out))
            raise
        cli, shop = scmap.Cli(tmp), ground.shop_of(design, units)
        script, places = rules.Script(design, units, shop), ground.boxes(design, shop)
        for name, box in places.items():
            cli.edit("location", "add", tmp, *(str(round(v * 32)) for v in box), "--name", name)
        for spot in (extra or {}).get("locations", []):  # 얹는 트리거가 이름으로 부르므로 트리거보다 먼저
            cli.edit("location", "add", tmp, *(str(v) for v in spot["box"]), "--name", spot["name"], "--tiles")
        cli.set_map_name(text["title"], text["description"].format(**script.fill))
        scmap.setup_usemap_players(cli, design["people"], [8], "terran", "zerg")
        # 공방과 견본을 맡는 P7 은 중립 자리다. 닫힌 자리면 게임이 트리거를 무시한다
        cli.edit("player", "set", tmp, "7", "--race", "terran", "--slot", "neutral", "--force", "2")
        for force, key in ((1, "people"), (2, "computer")):
            cli.edit("force", "set", tmp, str(force), "--name", text["forces"][key], "--random-allies", "off", "--allied-victory", "off",
                     "--shared-vision", "on" if force == 1 else "off")
        for p in range(1, design["people"] + 1):
            cli.edit("player", "set", tmp, str(p), "--color", str(p - 1))
        stats = set_units(cli, design, units, shop)
        cli.apply_triggers(script.text(extra_triggers))
        cli.apply_briefing(briefing(text, script.fill))
        numbers = {line.split(")  ")[-1].strip(): int(line.split()[0]) for line in cli.run("location", "list", tmp).splitlines() if line.split()[:1] and line.split()[0].isdigit()}
        tables = allowed(design, units, shop) | {b"UNIT": pack_units(standing(design, shop))}
        patch(cli, tables, numbers["shop air"])
        wrong = readback(cli, stats, tables, script.text(extra_triggers).count("){\n"), list(places))
        if wrong:
            raise RuntimeError("만든 맵을 다시 읽어 보니 설계와 다릅니다. 맵을 내보내지 않았습니다.\n  - " + "\n  - ".join(wrong[:12]))
        for u in (extra or {}).get("units", []):
            cli.place(u["unit"], u["x"], u["y"], owner=u.get("owner", 12))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return report | {"triggers": len(script.out) + 3}


def show(report: dict) -> None:
    if "rows" in report:
        print("판마다 잘했을 때 승률:", " ".join(f"{100 * r['best']:.0f}%" for r in report["rows"]))
        print("판마다 이기는 부대의 비율:", " ".join(f"{100 * r['share']:.0f}%" for r in report["rows"]))
        print(f"혼자 끝까지: 잘하면 {100 * report['run']:.0f}%, 아무거나 어택땅 {100 * report['lazy']:.0f}%, 한 종류만 {100 * report['single']:.0f}%")
        print(f"한 판: 혼자 {report['solo_minutes']:.0f}분, " + ", ".join(f"{n}명 {m:.0f}분" for n, (_, m, _) in report["party"].items()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (JSON)")
    ap.add_argument("--similar", action="store_true", help="예시와 비슷해도 만든다 (사용자가 예시를 조금 고쳐 달라고 했을 때만)")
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
        design, units = load(args.design)
        if args.terrain_only:
            bad = {FORM: quality.shape(design)}
            if not bad[FORM]:
                bad[ROSTER] = quality.roster(design, units)
                bad[PLAN] = quality.looks(design) or quality.plan(design, units)
                bad[GROUND] = survey(args.out, design, units) if not bad[PLAN] else []
            if any(bad.values()):
                print(f"고쳐야 합니다.\n{Refused(bad)}", file=sys.stderr)
                if os.path.exists(args.out):
                    os.replace(args.out, refused_name(args.out))
                    print(f"눈으로 볼 수 있게 지형을 남겼습니다(쓰지 마세요): {refused_name(args.out)}", file=sys.stderr)
                return 1
            print(f"지형 통과: {args.out} (지형만 있는 맵입니다)")
            return 0
        if not args.similar and not quality.shape(design):
            same = quality.copied(design, {k: v for k, v in examples().items() if v != design or os.path.dirname(os.path.realpath(args.design)) != os.path.join(HERE, "examples")})
            if same:
                raise Refused({"예시와 너무 같음": same})
        if args.check:
            with tempfile.TemporaryDirectory() as tmp:
                show(examine(design, units, os.path.join(tmp, "ground.scx")))
            print("통과")
            return 0
        extra_triggers = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra_triggers = f.read()
        report = build(args.out, design, units, extra=load_json(args.extra) if args.extra else None, extra_triggers=extra_triggers,
                       keep_refused=args.keep_refused)
    except Refused as e:
        print(f"설계를 고쳐야 합니다. 맵을 만들지 않았습니다.\n{e}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, OSError, RuntimeError, scmap.CliError) as e:
        print(f"실패: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    show(report)
    print(f"만들었습니다: {args.out} (트리거 {report['triggers']}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
