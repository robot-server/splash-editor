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
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import scmap  # noqa: E402
import engine  # noqa: E402
import fight  # noqa: E402
import kinds  # noqa: E402
import layout  # noqa: E402
import quality  # noqa: E402
import spawn_spots  # noqa: E402

GUIDE = """설계가 필요합니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 아래를 정해 JSON 파일 하나에 적으세요.
  1. 컨셉 한 문장과 고민 두세 가지      concept, choices
  2. 몇 명이 몇 분, 얼마나 어렵게       aim
  3. 원본과 다르게 할 규칙만             rules, seats
  4. 맵 크기, 타일셋, 구도               map, arenas, rooms, board
  5. 지형                                terrain, decor
  6. 경기 조합                           cards
  7. 점수, 시간, 컴퓨터 크기             win_points, goal, solo_cups, seconds, cpu_size
  8. 대진표 표시                         markers
  9. 모든 글                             theme
그다음: python3 recipe.py --design 설계.json --check"""

FORM, CARDS, TEXTS, PLAN = "설계 형식", "조합: cards", "글: theme", "구도: map, arenas, rooms, board, markers"
HARD, FLOW, GROUND = "조합과 난이도: cards, cpu_size, solo_cups", "진행과 길이: goal, max_cups, seconds, aim", "지형: terrain, arenas[].look, rooms"


def refusals(found: list[str]) -> list[str]:
    return [x for x in found if not x.startswith(quality.NOTE)]


def notes(groups: dict[str, list[str]]) -> list[str]:
    return [x.removeprefix(quality.NOTE) for v in groups.values() for x in v if x.startswith(quality.NOTE)]


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다."""

    def __init__(self, groups: dict[str, list[str]]):
        self.groups = {k: v for k, v in ((k, refusals(v)) for k, v in groups.items()) if v}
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


def over(base: dict, part: dict) -> dict:
    """base 에 part 의 칸만 덮은 설계. 목록은 통째로 바뀌고, 글을 null 로 적으면 뺀다."""
    out = {k: v for k, v in base.items() if k not in part}
    for k, v in part.items():
        out[k] = over(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    if isinstance(out.get("messages"), dict):
        out["messages"] = {k: v for k, v in out["messages"].items() if v is not None}
    return out


def load_design(path: str) -> dict:
    """설계 파일. base 에 다른 설계의 파일 이름을 적으면 그것에서 바꿀 칸만 적은 것이다."""
    design = load_json(path)
    if "base" in design:
        design = over(load_design(os.path.join(os.path.dirname(path), design.pop("base"))), design)
    return layout.filled(design)


def based(path: str) -> bool:
    """다른 설계에서 몇 칸만 바꾼 것인지."""
    return "base" in load_json(path)


def examples() -> dict:
    """처음부터 새로 짠 예시들. 다른 예시에서 몇 칸만 바꾼 것은 뺀다."""
    folder = os.path.join(HERE, "examples")
    paths = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".json")]
    return {os.path.basename(p): load_design(p) for p in paths if not based(p)}


def load(path: str) -> tuple[dict, dict]:
    """설계를 읽는다. 안 적은 규칙은 원본 방식으로 채운다. 유닛 자료는 kinds.gather 가 모은다."""
    design = load_design(path)
    return design, kinds.gather(design)


def examine(design: dict, units: dict, extra: str = "", games: int = 8, ground: str | None = None) -> dict:
    """잴 수 있는 것을 모두 재고, 어긋난 것을 종류별로 한꺼번에 알린다(Refused).

    ground 를 주면 거기에 지형을 깔아 땅까지 잰다. 한 종류가 어긋나도 나머지는 계속 잰다.
    """
    form = quality.shape(design)
    if form:                                     # 칸이 비면 다른 것을 잴 수 없다
        raise Refused({FORM: form})
    bad, report = {CARDS: quality.cards(design, units), TEXTS: quality.texts(design)}, {}
    unknown = quality.looks(design)
    bad[PLAN] = unknown + quality.plan(design, units)
    if ground and not refusals(unknown):
        bad[GROUND] = lay(ground, design)
    if not refusals(bad[CARDS]):
        bad[HARD], report = quality.balance(design, units, games)
        if not refusals(bad[TEXTS]):
            bad[FLOW], more = quality.flow(design, units, extra)
            report |= more
    if any(map(refusals, bad.values())):
        raise Refused(bad)
    return report | {"notes": notes(bad)}


# --- 조립 ---

def lay(path: str, design: dict) -> list[str]:
    """지형과 장식을 깔고, 걸리는 것을 돌려준다."""
    w, h = design["map"]["size"]
    for _ in range(3):                           # 절벽 조각이 만들 때마다 조금씩 달라 가끔만 걸리는 자리가 있다
        cli = scmap.new_map(path, w, h, design["map"]["tileset"], terrain=layout.first_ground(design), melee=False)
        layout.lay_terrain(cli, design)
        layout.decorate(cli, design)
        bad = quality.terrain(cli, design)
        if not refusals(bad) or len(refusals(bad)) > 3:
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

    spots = layout.lookouts(design)
    for p, room in enumerate(design["rooms"], 1):
        put_at("Start Location", room["spot"], p)
        for spot in spots:
            put_at("Map Revealer", spot, p)
    if layout.Bracket(design).computer:
        put_at("Start Location", design["arenas"][-1]["left"], 8)
    win = design["rules"]["win"]
    for l, t, r, b in (a["box"] for a in design["arenas"]) if isinstance(win, dict) and win.get("marker") else ():
        put_at(win["marker"], ((l + r) / 2, (t + b) / 2), 12)


def set_players(cli, design: dict) -> None:
    b = layout.Bracket(design)
    people, computer = b.people, b.computer
    scmap.setup_usemap_players(cli, people, [8] if computer else [], "terran", "zerg")
    for force, key in ((1, "people"), (2, "computer"))[:1 + computer]:
        cli.edit("force", "set", cli.path, str(force), "--name", design["theme"]["forces"][key],
                 "--random-allies", "off", "--allied-victory", "off", "--shared-vision", "off")
    for p in range(1, people + 1):
        cli.edit("player", "set", cli.path, str(p), "--color", str(p - 1))


def seen_units(design: dict) -> list[str]:
    """맵에 나오는 전투 유닛."""
    return sorted({u for c in design["cards"] for side in (c["left"], c["right"], *c.get("cpu", {}).values()) for u in side})


def tool_tables(design: dict, units: dict) -> dict[bytes, bytes]:
    """나오는 유닛이 쓰는 기술과 업그레이드만 처음부터 끝내 두고, 나머지 기술·업그레이드·생산은 막는 표.

    플레이어 12칸과 맵 기본값을 모두 같은 값으로 둔다.
    """
    kinds = [units["fighters"][u] for u in seen_units(design)]
    techs = bytes(any(n in k["tech"] for k in kinds) for n in range(44))
    level = {n: units.get("levels", {}).get(kind, 0) for kind, ids in (("armor", range(7)), ("attack", range(7, 15))) for n in ids}
    ups = bytes(level.get(n) or any(n in k["upgrade"] for k in kinds) for n in range(61))
    return {b"PTEx": techs * 12 + techs * 12 + techs * 2 + bytes(44 * 12),       # 가능, 끝남, 기본값
            b"PUPx": ups * 12 + ups * 12 + ups * 2 + bytes(61 * 12),             # 최대, 시작, 기본값
            b"PUNI": bytes(228 * 12 + 228 + 228 * 12)}                           # 아무것도 못 만든다


def set_tools(cli, tables: dict[bytes, bytes], stats: dict) -> None:
    """CLI 는 한 번에 하나씩만 고치고 기술의 맵 기본값은 고치지 못한다. 그래서 표를 통째로 적는다. 무기 피해는 CLI 에 칸이 없어 여기서 적는다."""
    tables, arms = dict(tables), quality.damages(stats) if stats else {}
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
            for w, pair in arms.items() if name == b"UNIx" else ():
                for k, v in enumerate(pair):
                    spot = at + 8 + 228 * 16 + (w + 130 * k) * 2
                    raw[spot:spot + 2] = v.to_bytes(2, "little")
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


def unit_names(design: dict, units: dict) -> dict[str, str]:
    """맵에 나오는 유닛(변신한 모습과 표시 유닛까지)과 지은 이름."""
    theme = design["theme"]
    names = {u: theme["names"][u] for u in seen_units(design)}
    for u in list(names):
        for later in units["fighters"][u].get("becomes", []):
            names.setdefault(later, theme["names"].get(later, theme["names"][u]))
    return names | {design["markers"][k]: theme["markers"][k] for k in quality.MARKERS if design["board"] and design["markers"][k]}


def set_names(cli, names: dict[str, str], stats: dict) -> None:
    """이름을 짓고, 게임이 그 이름을 읽도록 기본값 사용을 끈다. 그러면 맵에 적힌 능력치를 쓰므로 원래 값을 함께 적는다."""
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    for n, row in fight.raw_table().items():
        if row["name"] in names:
            own = row | stats.get(row["name"], {})
            values = [str(own[k]) for k in ("hp", "shields", "armor", "build_time", "minerals", "gas")]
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
    goal = engine.esc(re.sub(r"[\x00-\x09\x0b-\x1f]", "", theme["objectives"].format(**fill)))    # 색은 게임 안에서만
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
    tmp, theme, report = out + ".part.scx", design["theme"], {}
    try:
        try:
            if not checked:
                report = examine(design, units, extra_triggers, ground=tmp)
            elif bad := refusals(lay(tmp, design)):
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
        set_names(cli, names, units["stats"])
        set_tools(cli, tables, units["stats"])
        add_extra(cli, extra or {})
        cli.apply_triggers(script.text(extra_triggers))
        cli.apply_briefing(briefing(theme, script.fill, theme.get("portrait") or next(iter(design["cards"][0]["left"]))))
        wrong = quality.readback(cli, design, units, tables, script.out, names)
        if wrong:
            raise RuntimeError("만든 맵을 다시 읽어 보니 설계와 다릅니다. 맵을 내보내지 않았습니다.\n  - " + "\n  - ".join(wrong))
        spawn_spots.nudge(tmp)                   # 벽 그림이 만들 때마다 달라 유닛 나오는 자리가 걸릴 수 있다
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return report | {"triggers": len(script.out) + 3}


def refused_name(out: str) -> str:
    return out[:-4] + "-거절됨.scx"


def show(report: dict) -> None:
    for x in report.get("notes", []):
        print("알림:", x)
    if "cards" in report:
        cards = report["cards"]
        print("조합마다 왼쪽 승률:", " ".join(f"{100 * r['even']:.0f}%" for r in cards))
        print("손 쓰는 쪽 승률:", " ".join(f"{100 * r['hand']:.0f}%" for r in cards))
        if "solo" in report:
            print("혼자 목표 달성: 손을 쓰면 {:.0f}%, 반쯤 쓰면 {:.0f}%, 어택땅만 하면 {:.0f}%".format(*(100 * x for x in report["solo"])))
        print("한 판(가장 오래 기다린 시간):", ", ".join(
            f"{p}명 {m:.0f}분({report['waits'][p]:.0f}초)" for p, m in report["minutes"].items()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (JSON)")
    ap.add_argument("--similar", action="store_true", help="예시와 비슷해도 만든다 (사용자가 예시를 조금 고쳐 달라고 했을 때만)")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 재기만 한다")
    ap.add_argument("--terrain-only", action="store_true", help="구도와 지형만 재고 지형만 깐 맵을 남긴다")
    ap.add_argument("--keep-refused", action="store_true", help="거절돼도 지형을 볼 수 있게 '이름-거절됨.scx' 를 남긴다")
    ap.add_argument("--vars", action="store_true", help="이 설계가 쓰는 변수 자리를 보여 준다 (트리거를 얹을 때)")
    ap.add_argument("--extra", help="더 얹을 로케이션·유닛 파일 (JSON)")
    ap.add_argument("--extra-triggers", help="더 얹을 트리거 파일 (SCMDraft 글 꼴)")
    args = ap.parse_args(argv)
    if not args.design or not (args.out or args.check or args.vars):
        print(GUIDE, file=sys.stderr)
        return 2
    try:
        design, units = load(args.design)
        if args.vars:
            script = engine.Script(design, units)
            print("\n".join(f"{k:8} {who}  {unit}" for k, (who, unit) in script.vars.items()))
            print("\n".join(f"{k:8} 사람마다  {unit}" for k, unit in engine.MINE_VARS.items()))
            return 0
        if args.terrain_only:
            form = quality.shape(design) or quality.looks(design)
            if form:
                raise Refused({FORM: form})
            bad = {PLAN: quality.plan(design, units), GROUND: lay(args.out, design)}
            print("\n".join("알림: " + x for x in notes(bad)))
            if any(map(refusals, bad.values())):
                os.replace(args.out, refused_name(args.out))
                print(f"지형을 고쳐야 합니다. 눈으로 볼 수 있게 남겼습니다(쓰지 마세요): {refused_name(args.out)}\n{Refused(bad)}", file=sys.stderr)
                return 1
            print(f"지형 통과: {args.out} (지형만 있는 맵입니다)")
            return 0
        if not args.similar and not based(args.design) and not quality.shape(design) and (same := quality.copied(design, examples())):
            raise Refused({"예시와 너무 같음": same})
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
    print(f"만들었습니다: {args.out} (트리거 {report['triggers']}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
