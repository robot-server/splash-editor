#!/usr/bin/env python3
"""자리 대진으로 컨트롤을 겨루는 토너먼트 맵의 골격. 설계를 받아 재 보고, 통과하면 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check                     # 맵은 안 만들고 재기만 한다
    python3 recipe.py --design 설계.json --terrain-only ground.scx   # 구도와 지형만 빨리 본다

설계 하나에 구도·조합·수치·보이는 글이 다 들어간다. 무엇을 어떤 차례로 정하는지는
NOTES.md 에 있다. examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap  # noqa: E402
import engine  # noqa: E402
import layout  # noqa: E402
import quality  # noqa: E402

GUIDE = """설계가 필요합니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 아래를 정해 JSON 파일 하나에 적으세요.
  1. 컨셉 한 문장과 고민 두세 가지      concept, choices
  2. 대진 크기 (4 또는 8자리)            seats
  3. 맵 크기, 타일셋, 구도               map, arenas, rooms, board
  4. 지형                                terrain, decor
  5. 경기 조합 6개 이상                  cards
  6. 점수, 대회 수, 시간, 컴퓨터 크기    win_points, goal, max_cups, solo_cups, seconds, draw_limit, cpu_size
  7. 대진표 표시 유닛                    markers
  8. 모든 글                             theme
그다음: python3 recipe.py --design 설계.json --check"""


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다."""

    def __init__(self, reasons: list[str]):
        super().__init__("\n".join(f"  - {r}" for r in reasons))
        self.reasons = reasons


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def examples() -> dict:
    folder = os.path.join(HERE, "examples")
    return {f: load_json(os.path.join(folder, f)) for f in sorted(os.listdir(folder)) if f.endswith(".json")}


def load(path: str) -> tuple[dict, dict]:
    """설계를 읽는다. 유닛 자료는 설계의 units 로 덮어쓸 수 있다."""
    design = load_json(path)
    units = load_json(os.path.join(HERE, "units.json"))
    for name, facts in design.get("units", {}).get("fighters", {}).items():
        units["fighters"][name] = units["fighters"].get(name, {}) | facts
        units["blocked"].pop(name, None)
    return design, units


def examine(design: dict, units: dict, extra: str = "", games: int = 8) -> dict:
    """맵을 만들기 전에 잴 수 있는 것을 모두 잰다. 어긋나면 Refused."""
    bad = quality.shape(design)
    if not bad:
        bad = quality.cards(design, units) + quality.texts(design) + quality.plan(design)
    if bad:
        raise Refused(bad)
    (one, report), (two, more) = quality.balance(design, units, games), quality.flow(design, units, extra)
    if one + two:
        raise Refused(one + two)
    return report | more


# --- 조립 ---

def lay(path: str, design: dict) -> list[str]:
    """지형과 장식을 깔고, 걸리는 것을 돌려준다."""
    w, h = design["map"]["size"]
    for _ in range(3):                           # 절벽 조각이 만들 때마다 조금씩 달라 가끔만 걸리는 자리가 있다
        cli = scmap.new_map(path, w, h, design["map"]["tileset"], terrain=design["terrain"]["base"], melee=False)
        layout.lay_terrain(cli, design)
        layout.decorate(cli, design)
        bad = quality.terrain(cli, design)
        if not bad or len(bad) > 3:
            break
    return bad


def make_base(path: str, design: dict) -> None:
    """지형, 로케이션, 처음 놓는 유닛. 지형이 기준에 못 미치면 Refused."""
    bad = lay(path, design)
    if bad:
        raise Refused(bad)
    cli = scmap.Cli(path)
    for name, box in layout.boxes(design).items():
        cli.edit("location", "add", path, *(str(round(v * 32)) for v in box), "--name", name)

    def put_at(unit, spot, owner):
        x, y = spot
        cli.place(unit, int(x), int(y), owner=owner, sub_x=int(x % 1 * 32), sub_y=int(y % 1 * 32), check=False)

    spots = layout.lookouts(design)
    for p, room in enumerate(design["rooms"], 1):
        put_at("Start Location", room["spot"], p)
        for spot in spots:
            put_at("Map Revealer", spot, p)
    put_at("Start Location", design["arenas"][-1]["left"], 8)


def set_players(cli, design: dict) -> None:
    people = layout.Bracket(design["seats"]).people
    scmap.setup_usemap_players(cli, people, [8], "terran", "zerg")
    for force, key in ((1, "people"), (2, "computer")):
        cli.edit("force", "set", cli.path, str(force), "--name", design["theme"]["forces"][key],
                 "--random-allies", "off", "--allied-victory", "off", "--shared-vision", "off")
    for p in range(1, people + 1):
        cli.edit("player", "set", cli.path, str(p), "--color", str(p - 1))


def seen_units(design: dict) -> list[str]:
    """맵에 나오는 전투 유닛."""
    return sorted({u for c in design["cards"] for side in (c["left"], c["right"], *c.get("cpu", {}).values()) for u in side})


def set_tools(cli, design: dict, units: dict) -> None:
    """나오는 유닛이 쓰는 기술과 업그레이드만 처음부터 끝내 두고, 나머지 기술·업그레이드·생산은 막는다.

    CLI 는 한 번에 하나씩만 고치고 기술의 맵 기본값은 고치지 못한다. 그래서 표를 통째로 적는다.
    플레이어 12칸과 맵 기본값을 모두 같은 값으로 둔다.
    """
    kinds = [units["fighters"][u] for u in seen_units(design)]
    techs = bytes(any(n in k["tech"] for k in kinds) for n in range(44))
    ups = bytes(any(n in k["upgrade"] for k in kinds) for n in range(61))
    tables = {b"PTEx": techs * 12 + techs * 12 + techs * 2 + bytes(44 * 12),       # 가능, 끝남, 기본값
              b"PUPx": ups * 12 + ups * 12 + ups * 2 + bytes(61 * 12),             # 최대, 시작, 기본값
              b"PUNI": bytes(228 * 12 + 228 + 228 * 12)}                           # 아무것도 못 만든다
    chk, packed = cli.path + ".chk", cli.path + ".tools.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        at = 0
        while at + 8 <= len(raw):
            name, size = bytes(raw[at:at + 4]), int.from_bytes(raw[at + 4:at + 8], "little")
            if name in tables:
                table = tables.pop(name)
                if len(table) != size:
                    raise ValueError(f"{name.decode()} 의 크기가 다릅니다: {size}")
                raw[at + 8:at + 8 + size] = table
            at += 8 + size
        if tables:
            raise ValueError("기술·업그레이드·생산 표가 없는 맵입니다")
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def set_names(cli, design: dict, units: dict) -> None:
    theme = design["theme"]
    ids = {row["name"]: n for n, row in json.loads(cli.run("unit-stats", cli.install, "--json")).items()}
    names = {u: theme["names"][u] for u in seen_units(design)}
    for u in list(names):
        for later in units["fighters"][u].get("becomes", []):
            names.setdefault(later, theme["names"].get(later, theme["names"][u]))
    names |= {design["markers"][k]: theme["markers"][k] for k in quality.MARKERS}
    for unit, name in names.items():
        cli.edit("unitdef", "set", cli.path, ids[unit], "--name", name)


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
          base: str | None = None, checked: bool = False) -> dict:
    """checked 는 examine 을 이미 거친 설계를 다시 만들 때, base 는 make_base 로 만든 바탕을 다시 쓸 때."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    report = {} if checked else examine(design, units, extra_triggers)
    script, theme, tmp = engine.Script(design, units), design["theme"], out + ".part.scx"
    try:
        if base:
            shutil.copy(base, tmp)
        else:
            make_base(tmp, design)
        cli = scmap.Cli(tmp)
        cli.set_map_name(theme["title"], theme["description"].format(**script.fill))
        set_players(cli, design)
        set_names(cli, design, units)
        set_tools(cli, design, units)
        add_extra(cli, extra or {})
        cli.apply_triggers(script.text(extra_triggers))
        cli.apply_briefing(briefing(theme, script.fill, next(iter(design["cards"][0]["left"]))))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return report | {"triggers": len(script.out) + 3}


def show(report: dict) -> None:
    if "cards" in report:
        cards, (skilled, half, plain) = report["cards"], report["solo"]
        print("조합마다 왼쪽 승률:", " ".join(f"{100 * r['even']:.0f}%" for r in cards))
        print("손 쓰는 쪽 승률:", " ".join(f"{100 * r['hand']:.0f}%" for r in cards))
        print(f"혼자 목표 달성: 손을 쓰면 {100 * skilled:.0f}%, 반쯤 쓰면 {100 * half:.0f}%, 어택땅만 하면 {100 * plain:.0f}%")
        print("한 판:", ", ".join(f"{p}명 {m:.0f}분" for p, m in report["minutes"].items()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (JSON)")
    ap.add_argument("--similar", action="store_true", help="예시와 비슷해도 만든다 (사용자가 예시를 조금 고쳐 달라고 했을 때만)")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 재기만 한다 (지형은 만들어 봐야 잰다)")
    ap.add_argument("--terrain-only", action="store_true", help="지형만 깔아 구도를 본다. 걸리는 것이 있어도 맵을 남긴다")
    ap.add_argument("--extra", help="더 얹을 로케이션·유닛 파일 (JSON)")
    ap.add_argument("--extra-triggers", help="더 얹을 트리거 파일 (SCMDraft 글 꼴)")
    args = ap.parse_args(argv)
    if not args.design or not (args.out or args.check):
        print(GUIDE, file=sys.stderr)
        return 2
    try:
        design, units = load(args.design)
        if args.terrain_only:
            bad = quality.shape(design) or quality.plan(design)
            if not bad:
                bad = lay(args.out, design)
            print("\n".join(f"  - {b}" for b in bad) or "지형 통과")
            return int(bool(bad))
        bad = [] if args.similar else quality.shape(design) or quality.copied(design, examples())
        if bad:
            raise Refused(bad)
        extra_triggers = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra_triggers = f.read()
        if args.check:
            show(examine(design, units, extra_triggers))
            return 0
        report = build(args.out, design, units, extra=load_json(args.extra) if args.extra else None, extra_triggers=extra_triggers)
    except Refused as e:
        print(f"설계를 고쳐야 합니다. 맵을 만들지 않았습니다.\n{e}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, OSError, scmap.CliError) as e:
        print(f"실패: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    show(report)
    print(f"만들었습니다: {args.out} (트리거 {report['triggers']}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
