#!/usr/bin/env python3
"""한 명씩 차례로 나가 판마다 다른 부대로 싸우는 컨트롤 맵의 골격. 설계를 받아 재 보고, 통과하면 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check                     # 맵은 안 만들고 재기만 한다
    python3 recipe.py --design 설계.json --terrain-only ground.scx   # 구도와 지형만 빨리 본다

설계 하나에 구도·판·수치·보이는 글이 다 들어간다. 무엇을 어떤 차례로 정하는지는 NOTES.md 에 있다.
examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap  # noqa: E402
import engine  # noqa: E402
import facts as unit_table  # noqa: E402
import fight  # noqa: E402
import layout  # noqa: E402
import plan  # noqa: E402
import quality  # noqa: E402
import spawn_spots  # noqa: E402

GUIDE = """설계가 필요합니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 아래를 정해 JSON 파일 하나에 적으세요.
  1. 컨셉 한 문장과 고민 두세 가지      concept, choices
  2. 난이도와 규칙                      difficulty, rules(차례, 넘기는 때, 기회나 목숨, 끝맺음)
  3. 사람 수(안 적으면 7), 맵 크기, 구도  people, map, arena 나 arenas, lobby, line
  4. 지형 (붓으로, 네모로, 섞어서)      terrain, look, decor
  5. 판: 받는 부대, 적이 나오는 법, 목표  stages, levels, stats
  6. 시간                               seconds
  7. 모든 글, 줄 서는 유닛, 소리        theme, marker, sounds
그다음: python3 recipe.py --design 설계.json --check"""

FORM, STAGES, TEXTS, PLAN = "설계 형식", "판과 규칙: stages, rules", "글: theme, stages[].title, stages[].tip", "구도: map, arena, lobby, line, marker"
HARD, FLOW, GROUND = "난이도: difficulty, stages, rules", "차례: people, seconds, stages", "지형: terrain, look, lobby"


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다."""

    def __init__(self, groups: dict[str, list[str]]):
        self.groups = {k: v for k, v in groups.items() if v}
        super().__init__("\n".join(f"[{k}] {len(v)}건\n" + "\n".join(f"  - {r}" for r in v) for k, v in self.groups.items()))


def no_twins(pairs: list) -> dict:
    """같은 칸을 두 번 적으면 JSON 은 말없이 마지막 값만 남긴다. 그러지 않게 알린다."""
    keys = [k for k, _ in pairs]
    twins = sorted({k for k in keys if keys.count(k) > 1})
    if twins:
        raise Refused({FORM: [f"같은 자리에 {k} 를 두 번 적었습니다. 하나만 남기세요(나머지 값은 사라집니다)" for k in twins]})
    return dict(pairs)


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=no_twins)


def examples() -> dict:
    folder = os.path.join(HERE, "examples")
    return {f: load_json(os.path.join(folder, f)) for f in sorted(os.listdir(folder)) if f.endswith(".json")}


def load(path: str) -> tuple[dict, dict]:
    """설계를 읽는다. 유닛 자료는 설계의 units 로 덮어쓸 수 있다."""
    design = load_json(path)
    units = unit_table.fill(load_json(os.path.join(HERE, "units.json")))
    for name, facts in design.get("units", {}).get("fighters", {}).items():
        base = units["fighters"].get(name, {})
        if "speed" in facts and "foe_speed" not in facts:       # 속도를 하나만 적으면 적도 그 속도다
            base = {k: v for k, v in base.items() if k != "foe_speed"}
        units["fighters"][name] = base | facts
        units["blocked"].pop(name, None)
    return design, units


def examine(design: dict, units: dict, extra: str = "", games: int = 16, ground: str | None = None) -> dict:
    """잴 수 있는 것을 모두 재고, 못 노는 것을 종류별로 한꺼번에 알린다(Refused). 취향은 report["notes"] 로 알려 주기만 한다.

    ground 를 주면 거기에 지형을 깔아 땅까지 잰다. 한 종류가 어긋나도 나머지는 계속 잰다.
    """
    if form := quality.shape(design):            # 칸이 비면 다른 것을 잴 수 없다
        raise Refused({FORM: form})
    d = plan.norm(design)
    bad, report = {STAGES: quality.stages(d, units), TEXTS: quality.texts(d)}, {"design": d, "notes": d["_notes"]}
    unknown = quality.looks(d)
    bad[PLAN] = unknown or quality.layout_plan(d)
    if ground and not unknown:
        bad[GROUND] = lay(ground, d, units)
        bad[FORM] = quality.sounds(scmap.Cli(ground), d)
    if not bad[STAGES]:
        bad[HARD], more = quality.balance(d, units, games)
        report |= more
        if not bad[TEXTS]:
            bad[FLOW], more = quality.flow(d, units, report["stages"], extra)
            report |= more
    if any(bad.values()):
        raise Refused(bad)
    return report


# --- 조립 ---

def lay(path: str, design: dict, units: dict) -> list[str]:
    """지형과 장식을 깔고, 걸리는 것을 돌려준다."""
    (w, h), land = design["map"]["size"], design["terrain"]["base"]
    if land in (layout.WALL, layout.VOID):       # 붓이 아는 지형으로 새 맵을 만들고 그 위에 네모로 깐다
        land = next(iter(layout.names(design["map"]["tileset"])))
    for _ in range(3):                           # 절벽 조각이 만들 때마다 조금씩 달라 가끔만 걸리는 자리가 있다
        cli = scmap.new_map(path, w, h, design["map"]["tileset"], terrain=land, melee=False)
        layout.lay_terrain(cli, design)
        layout.decorate(cli, design)
        bad = quality.terrain(cli, design, units)
        if not bad or len(bad) > 3:
            break
    return bad


def furnish(path: str, design: dict) -> None:
    """lay 로 깐 지형 위에 로케이션과 처음 놓는 유닛을 둔다."""
    cli = scmap.Cli(path)
    for name, box in layout.boxes(design).items():
        cli.edit("location", "add", path, *(str(round(v * 32)) for v in box), "--name", name)

    def put_at(unit, spot, owner):
        x, y = spot
        cli.place(unit, int(x), int(y), owner=owner, sub_x=int(x % 1 * 32), sub_y=int(y % 1 * 32), check=False)

    home = [layout.pad_at(design, at) for at in design["line"]]
    if design["rules"]["order"] == "beacon":
        put_at(design["lobby"].get("beacon_unit", "Terran Beacon"), design["lobby"]["beacon"], 12)
        home = design["lobby"]["spots"]
    spots = layout.lookouts(design)
    for p, spot in enumerate(home, 1):
        put_at("Start Location", spot, p)
        put_at(design["marker"], spot, p)
        for at in spots:
            put_at("Map Revealer", at, p)
    put_at("Start Location", next(iter(design["arenas"][0]["foes"].values())), 8)


def set_players(cli, design: dict) -> None:
    people = design["people"]
    scmap.setup_usemap_players(cli, people, [8], "terran", "zerg")
    for force, key in ((1, "people"), (2, "computer")):
        cli.edit("force", "set", cli.path, str(force), "--name", design["theme"]["forces"][key],
                 "--random-allies", "off", "--allied-victory", "on" if force == 1 else "off", "--shared-vision", "on" if force == 1 else "off")
    for p in range(1, people + 1):
        cli.edit("player", "set", cli.path, str(p), "--color", str(p - 1))


def seen_units(d: dict, side: str | None = None) -> list[str]:
    """맵에 나오는 유닛. side 는 mine 이나 foes."""
    return sorted({u for s in d["stages"] for one, army in (("mine", s["mine"]), ("foes", plan.foes(s))) if side in (None, one) for u in army})


def upgrades(d: dict, units: dict, side: str) -> bytes:
    """그 편의 업그레이드 단계 61칸. speed 는 속도·사거리·마나, weapon 과 armor 는 그 유닛들의 공업과 방업이다."""
    want, out = d["levels"][side], bytearray(61)
    for u in seen_units(d, side):
        row = fight.row_of(u)
        for i in units["fighters"].get(u, {}).get("upgrade", []) if want.get("speed") else []:
            out[i] = 1
        if row["armor_upgrade"] < 60:
            out[row["armor_upgrade"]] = want.get("armor", 0)
        for kind in ("ground", "air"):
            gun = fight.gun_of(u, kind)
            if gun and gun[f"{kind}_dmg_upgrade"] < 60:
                out[gun[f"{kind}_dmg_upgrade"]] = want.get("weapon", 0)
    return bytes(out)


def tool_tables(d: dict, units: dict) -> dict[bytes, bytes]:
    """사람이 받는 유닛의 기술만 끝내 두고, 업그레이드는 levels 대로 시작하게 하고, 나머지 기술·업그레이드·생산은 모두 막는 표."""
    n = layout.MOST_PEOPLE
    techs = bytes(any(i in units["fighters"][u].get("tech", []) for u in seen_units(d, "mine")) for i in range(44)) * n + bytes(44 * (12 - n))
    ups = upgrades(d, units, "mine") * n + upgrades(d, units, "foes") + bytes(61 * (11 - n))
    return {b"PTEx": techs * 2 + bytes(44 * 2 + 44 * 12),                        # 가능, 끝남, 기본값, 기본값 사용
            b"PUPx": ups * 2 + bytes(61 * 2 + 61 * 12),                          # 최대, 시작, 기본값, 기본값 사용
            b"PUNI": bytes(228 * 12 + 228 + 228 * 12)}                           # 아무것도 못 만든다


def rewrite(cli, change) -> None:
    """CHK 를 꺼내 change(이름, 바이트) 가 돌려준 것으로 섹션을 바꿔 넣는다. 크기는 그대로여야 하고, None 이면 그대로 둔다."""
    chk, packed = cli.path + ".chk", cli.path + ".tools.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        at = 0
        while at + 8 <= len(raw):
            name, size = bytes(raw[at:at + 4]), int.from_bytes(raw[at + 4:at + 8], "little")
            new = change(name, bytes(raw[at + 8:at + 8 + size]))
            if new is not None:
                if len(new) != size:
                    raise ValueError(f"{name.decode()} 의 크기가 다릅니다: {size}")
                raw[at + 8:at + 8 + size] = new
            at += 8 + size
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def set_tools(cli, d: dict, tables: dict[bytes, bytes]) -> None:
    """CLI 는 한 번에 하나씩만 고치고 기술의 맵 기본값과 무기 피해는 고치지 못한다. 그래서 표를 통째로 적는다."""
    def change(name, body):
        if name != b"UNIx":
            return tables.get(name)
        body = bytearray(body)
        for u, own in d["stats"].items():
            for kind in ("ground", "air"):
                gun = fight.gun_of(u, kind)
                if not gun:
                    continue
                for at, key in ((3648, "damage"), (3908, "bonus")):
                    if key in own:
                        body[at + gun[f"{kind}_weapon"] * 2:at + gun[f"{kind}_weapon"] * 2 + 2] = own[key].to_bytes(2, "little")
                turret = fight.row_of(u)["subunit1"]
                if turret != 228 and {"damage", "bonus"} & set(own):               # 포탑의 기본값도 꺼야 포탑 무기의 피해가 먹는다
                    body[turret] = 0
        return bytes(body)
    rewrite(cli, change)


def unit_names(design: dict, units: dict) -> dict[str, str]:
    """맵에 나오는 유닛(합쳐진 모습, 줄 서는 유닛, 비콘까지)과 지은 이름."""
    theme = design["theme"]
    names = {u: theme["names"][u] for u in seen_units(design)}
    for u in list(names):
        for later in units["fighters"].get(u, {}).get("becomes", []):
            names.setdefault(later, theme["names"].get(later, theme["names"][u]))
    return names | {design["marker"]: theme["marker"]} | (
        {design["lobby"].get("beacon_unit", "Terran Beacon"): theme["beacon"]} if design["rules"]["order"] == "beacon" else {})


def set_names(cli, d: dict, names: dict[str, str]) -> None:
    """이름을 짓고, 게임이 그 이름을 읽도록 기본값 사용을 끈다. 그러면 맵에 적힌 능력치를 쓰므로 원래 값이나 stats 의 값을 함께 적는다."""
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    for n, row in fight.raw_table().items():
        if row["name"] in names:
            row = row | {k: v for k, v in d["stats"].get(row["name"], {}).items() if k in ("hp", "shields", "armor")}
            values = [str(row[k]) for k in ("hp", "shields", "armor", "build_time", "minerals", "gas")]
            flags = ("--hp", "--shields", "--armor", "--build-time", "--minerals", "--gas")
            cli.edit("unitdef", "set", cli.path, n, "--default", "off", "--name", names[row["name"]],
                     *(x for pair in zip(flags, values) for x in pair))


def briefing(theme: dict, fill: dict, portrait: str) -> str:
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{portrait}", 0);\n']
    for line in theme["briefing"]:
        line = line.format(**fill)
        ms = 2500 + 80 * len(line)
        body.append(f'\tText Message("{engine.esc(line)}", {ms});\n\tWait({ms + 300});\n')
    goal = engine.esc(theme["objectives"].format(**fill))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])


def add_extra(cli, extra: dict) -> None:
    """사용자가 얹는 로케이션과 유닛. 좌표는 타일이다."""
    for spot in extra.get("locations", []):
        cli.edit("location", "add", cli.path, *(str(v) for v in spot["box"]), "--name", spot["name"], "--tiles")
    for u in extra.get("units", []):
        cli.place(u["unit"], u["x"], u["y"], owner=u.get("owner", 12))


def build(out: str, design: dict, units: dict, *, extra: dict | None = None, extra_triggers: str = "",
          checked: bool = False, keep_refused: bool = False) -> dict:
    """checked 는 examine 을 이미 거친 설계를 다시 만들 때. keep_refused 면 거절돼도 지형만 깐 맵을 남긴다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    if form := quality.shape(design):
        raise Refused({FORM: form})
    design = plan.norm(design)
    tmp, theme, report = out + ".part.scx", design["theme"], {"design": design, "notes": design["_notes"]}
    try:
        try:
            if not checked:
                report = examine(design, units, extra_triggers, ground=tmp)
            elif bad := lay(tmp, design, units):
                raise Refused({GROUND: bad})
        except Refused:
            if keep_refused and os.path.exists(tmp):
                os.replace(tmp, refused_name(out))
            raise
        script, tables, names = engine.Script(design, units), tool_tables(design, units), unit_names(design, units)
        furnish(tmp, design)
        cli = scmap.Cli(tmp)
        cli.set_map_name(theme["title"], theme["description"].format(**script.fill))
        set_players(cli, design)
        set_names(cli, design, names)
        set_tools(cli, design, tables)
        cli.edit("fog", "all", tmp, engine.HOST.split()[1], "off")      # 엔진은 주인이 안 가 본 땅에 건물을 안 세운다. 사람 화면은 그대로 검다
        add_extra(cli, extra or {})
        cli.apply_triggers(script.text(extra_triggers))
        cli.apply_briefing(briefing(theme, script.fill, next(iter(design["stages"][0]["mine"]))))
        wrong = quality.readback(cli, design, units, tables, script.out, names)
        if wrong:
            raise RuntimeError("만든 맵을 다시 읽어 보니 설계와 다릅니다. 맵을 내보내지 않았습니다.\n  - " + "\n  - ".join(wrong))
        spawn_spots.nudge(tmp)                   # 벽 그림이 만들 때마다 달라 유닛 나오는 자리가 걸릴 수 있다
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return report | {"triggers": len(script.out)}


def refused_name(out: str) -> str:
    return out[:-4] + "-거절됨.scx"


def tell_pads(design: dict) -> None:
    """차례 칸은 붓이 닿는 점으로 당겨진다. 적은 자리와 다르면 알린다."""
    for k, at in enumerate(design["line"], 1):
        if tuple(at) != layout.pad_at(design, at):
            print(f"차례 칸 line[{k}] 은 {at} 가 아니라 {list(layout.pad_at(design, at))} 에 생깁니다")


def show(report: dict) -> None:
    d = report["design"]
    if "stages" in report:
        print(fight.HEAD)
        for r in report["stages"]:
            print(fight.line(r, d))
        if report["clear"]:
            print("끝까지 가는 비율: " + ", ".join(f"손놀림 {h:g} 이면 {100 * p:.0f}%" for h, p in report["clear"].items()) + f" (이 맵을 할 사람은 {plan.levels(d)[2]:g})")
        print(f"끝까지 깨면 {report['whole']:.0f}분. 한 차례 평균 {report['turn']:.0f}초(준비 포함)")
        print("다음 차례까지 평균: " + ", ".join(f"{p}명 {w:.0f}초" for p, w in report["wait"].items()))
    for text in report["notes"]:
        print("알림:", text)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (JSON)")
    ap.add_argument("--against", action="append", default=[], metavar="설계.json", help="앞서 만든 설계와도 견준다. 여러 번 적을 수 있다")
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
        if form := quality.shape(design):
            raise Refused({FORM: form})
        design = plan.norm(design)
        if args.terrain_only:
            if form := quality.looks(design):
                raise Refused({FORM: form})
            bad = {PLAN: quality.layout_plan(design), GROUND: lay(args.out, design, units)}
            if any(bad.values()):
                os.replace(args.out, refused_name(args.out))
                print(f"지형을 고쳐야 합니다. 눈으로 볼 수 있게 남겼습니다(쓰지 마세요): {refused_name(args.out)}\n{Refused(bad)}", file=sys.stderr)
                return 1
            tell_pads(design)
            print(f"지형 통과: {args.out} (지형만 있는 맵입니다)")
            return 0
        others = {f"예시 {name}": plan.norm(x) for name, x in examples().items()} | {path: plan.norm(load_json(path)) for path in args.against}
        if "similar" not in design["bend"] and (same := quality.copied(design, others)):
            raise Refused({"너무 같음": same})
        extra_triggers = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra_triggers = f.read()
        if args.check:
            with tempfile.TemporaryDirectory() as tmp:
                show(examine(design, units, extra_triggers, ground=os.path.join(tmp, "ground.scx")))
            print("통과")
            return 0
        report = build(args.out, design, units, extra=load_json(args.extra) if args.extra else None, extra_triggers=extra_triggers,
                       keep_refused=args.keep_refused)
    except Refused as e:
        print(f"설계를 고쳐야 합니다. 맵을 만들지 않았습니다.\n{e}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, OSError, RuntimeError, scmap.CliError) as e:
        print(f"실패: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    show(report)
    tell_pads(design)
    print(f"만들었습니다: {args.out} (트리거 {report['triggers']}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
