#!/usr/bin/env python3
"""섬마다 다른 유닛으로 다른 과제를 풀며 빠져나가는 협동 맵을 만든다. 1~4인용.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx
    python3 recipe.py out.scx --theme my-theme.json --unit guide="Terran Wraith" --only bombs,kite,ferry
    python3 recipe.py --check-balance

섬·과제·수치·유닛은 data/stages.json, 보이는 글은 data/theme.json, 역할에 쓸 수 있는
유닛은 data/units.json 에 있다. 설계 까닭, 옵션 표, 더 얹는 법은 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import rules  # noqa: E402
import scmap  # noqa: E402
import terrain  # noqa: E402
from scmap import CliError  # noqa: E402

DATA = os.path.join(HERE, "data")
STATS = ("hp", "shields", "armor", "minerals", "gas", "build_time")
# 바닥 표시. 이름은 종류마다 하나라 쓰임마다 다른 종류를 쓴다.
PADS = {"goal": "Terran Beacon", "pad": "Zerg Beacon", "crate": "Protoss Flag Beacon",
        "refill": "Terran Flag Beacon", "time": "Zerg Flag Beacon", "deck": "Protoss Beacon"}
WRECK = "Norad II (Crashed)"
CLOAK, SWARM, CONSUME = 10, 14, 16           # 이 맵에서 쓰는 기술 번호
TECH_OF = {"sneak": (CLOAK,), "caster": (SWARM, CONSUME)}
KINDS = {"bombs", "memory", "kite", "stealth", "hold", "lure", "swarm", "ferry"}
NEEDS = {"kite": ("brute", "swarm"), "stealth": ("guard", "sensor"), "hold": ("swarm",), "lure": ("beast", "marker"),
         "swarm": ("battery",), "ferry": ("crew", "sensor", "marker"), "bombs": ("marker",), "memory": ("guide",)}


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


# --- 설정 확인 ---

def check_game(game: dict, units: dict) -> None:
    if not 1 <= game["players"] <= 4:
        raise ValueError("players 는 1~4 입니다")
    if not 0 <= game["supplies"] <= game["supplies_max"] <= 20:
        raise ValueError("supplies 는 0 이상 supplies_max 이하, supplies_max 는 20 이하입니다")
    if min(game["retry_cost"], game["refill_cost"], game["time_cost"]) < 1:
        raise ValueError("보급 값(retry_cost, refill_cost, time_cost)은 1 이상입니다. 0 이면 끝없이 쓸 수 있습니다")
    if not game["stages"]:
        raise ValueError("stages 가 비었습니다")
    ids = [s["id"] for s in game["stages"]]
    if len(set(ids)) != len(ids):
        raise ValueError("stages 에 같은 id 가 있습니다")
    seen: dict[str, str] = {}
    for role, spec in game["roles"].items():
        name, ok = spec["unit"], units["allowed"][role]
        if name not in ok:
            raise ValueError(f"{role}: {name} 은 쓸 수 없습니다. {units['why'][role]}. 쓸 수 있는 것: {', '.join(ok)}")
        if name in seen:
            other = game["roles"][seen[name]]
            if spec.get("stats") != other.get("stats"):
                raise ValueError(f"{role} 과 {seen[name]} 이 같은 유닛({name})인데 능력치가 다릅니다. "
                                 "능력치는 유닛 종류마다 하나입니다")
        seen.setdefault(name, role)
    rivals = (("kiter", ("brute", "swarm")), ("bait", ("beast",)), ("holder", ("swarm",)), ("runner", ("marker",)))
    for mine, foes in rivals:
        for foe in foes:
            if game["roles"][mine]["unit"] == game["roles"][foe]["unit"]:
                raise ValueError(f"{mine} 과 {foe} 이 같은 유닛이면 싸울 때 구별이 안 됩니다")
    for s in game["stages"]:
        where = f"섬 {s['id']}"
        if s["kind"] not in KINDS:
            raise ValueError(f"{where}: 모르는 과제 {s['kind']}. 쓸 수 있는 것: {', '.join(sorted(KINDS))}")
        for role, counts in s["roster"].items():
            if len(counts) < game["players"] or counts != sorted(counts, reverse=True) or not 1 <= counts[-1] <= counts[0] <= rules.FILL - 2:
                raise ValueError(f"{where}: roster.{role} 은 사람 수마다 하나씩, 줄어드는 차례로 1~{rules.FILL - 2} 입니다")
        if s["key"] not in s["roster"]:
            raise ValueError(f"{where}: key 는 roster 에 있는 역할이어야 합니다")
        if s["kind"] == "bombs":
            rows = {tuple(len(r) for r in v) for v in s["volleys"]}
            if len(rows) != 1 or any(len("".join(v)) != len(rules.bomb_cells(s)) for v in s["volleys"]):
                raise ValueError(f"{where}: volleys 의 줄 길이가 서로 다르거나 extra_cells 와 안 맞습니다")
        if s["kind"] == "memory" and (max(s["rounds"]) > 5 or s["rounds"] != sorted(s["rounds"])):
            raise ValueError(f"{where}: rounds 는 늘어나는 차례로 5 이하입니다")
        if s["kind"] == "ferry" and (len(s["orders"]) != 4 or any(sorted(o) != list(range(1, len(s["islets"]) + 1))
                                                                  for o in s["orders"])):
            raise ValueError(f"{where}: orders 는 섬 번호를 모두 한 번씩 적은 차례 네 가지입니다")
        if s["kind"] == "ferry" and any(p * s["people"][p - 1] * len(s["islets"]) < s["need"][p - 1]
                                       for p in range(1, game["players"] + 1)):
            raise ValueError(f"{where}: need 가 섬에 있는 사람보다 많습니다")


# --- 글 ---

JOSA = {"은": ("은", "는"), "이": ("이", "가"), "을": ("을", "를"), "과": ("과", "와"), "으로": ("으로", "로")}


def josa(word: str, kind: str) -> str:
    """받침을 보고 조사를 고른다."""
    last = next((c for c in reversed(word) if c.isalnum()), "")
    if "가" <= last <= "힣":
        tail = (ord(last) - ord("가")) % 28
    else:
        tail = {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(last, 0)
    return JOSA[kind][0 if tail and not (kind == "으로" and tail == 8) else 1]


def merge(base, top, where="theme"):
    """기본 테마 위에 고른 테마를 얹는다. 없는 칸은 오타로 보고 막는다."""
    out = copy.deepcopy(base)
    for key, value in top.items():
        if key not in base and where != "theme.stages":
            raise ValueError(f"{where} 에 모르는 칸이 있습니다: {key}")
        out[key] = merge(base[key], value, f"{where}.{key}") if isinstance(base.get(key), dict) else value
    return out


class Theme:
    """테마에서 글을 꺼내고 자리표를 채운다. {beast|은} 처럼 적으면 받침에 맞는 조사가 붙는다."""

    def __init__(self, data: dict, game: dict, units: dict):
        self.data, self.game = data, game
        self.names = {r: data["unit_names"].get(r) or units["allowed"][r][s["unit"]] for r, s in game["roles"].items()}
        by_unit: dict[str, str] = {}
        for role, spec in game["roles"].items():
            if by_unit.setdefault(spec["unit"], self.names[role]) != self.names[role]:
                raise ValueError(f"{spec['unit']} 을 여러 역할이 쓰는데 이름이 다릅니다. unit_names 를 같게 적으세요 ({role})")
        self.fixed = {**self.names, "stages": len(game["stages"])}
        self.fixed |= {k: v for k, v in game.items() if isinstance(v, int)}

    def fill(self, text: str, where: str, **kw) -> str:
        table = {**self.fixed, **kw}

        def one(m):
            key, _, tail = m[1].partition("|")
            if key not in table or (tail and tail not in JOSA):
                raise ValueError(f"테마 {where} 에 모르는 자리표가 있습니다: {{{m[1]}}}. "
                                 f"쓸 수 있는 것: {', '.join(sorted(table))}")
            word = str(table[key])
            return word + (josa(word, tail) if tail else "")
        return re.sub(r"\{([^{}]+)\}", one, text)

    def __call__(self, key: str, **kw) -> str:
        return self.fill(self.data[key], key, **kw)

    def stage(self, stage: dict) -> dict:
        """섬에 딸린 글. stages.json 에 title·tip·lost 를 바로 적어도 된다."""
        text = {**self.data["stages"].get(stage["id"], {}), **{k: stage[k] for k in ("title", "tip", "lost") if k in stage}}
        need = stage.get("need", 0)
        more = {"need": need} if isinstance(need, int) else {
            "need_list": ", ".join(f"{i}인 {n}명" for i, n in enumerate(need[:self.game["players"]], 1))}
        return {k: self.fill(text.get(k, stage["id"] if k == "title" else ""), f"stages.{stage['id']}.{k}", **more)
                for k in ("title", "tip", "lost")}


def briefing(theme: Theme, portrait: str) -> str:
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{portrait}", 0);\n']
    for i, line in enumerate(theme.data["briefing"]):
        line = theme.fill(line, f"briefing[{i}]")
        ms = 3000 + 90 * len(line)           # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return rules.SEP.join([f'{who}\tMission Objectives("{rules.esc(theme("objectives"))}");\n}}',
                           who + "".join(body) + "}"])


# --- 조립 ---

def box(p, w, h=None):
    """p 를 가운데로 하는 타일 상자."""
    h = h or w
    return p[0] - w // 2, p[1] - h // 2, w, h


def stage_boxes(s: dict) -> dict[str, tuple[int, int, int, int]]:
    """섬 안에서 트리거가 쓰는 자리. 칸 안 좌표."""
    out = {"zone": (0, 0, terrain.CELL_W, terrain.CELL_H), "start": box(s["start"], 5), "crate": box(s["crate"], 3, 2)}
    if "goal" in s:
        out["goal"] = box(s["goal"], 3, 3)
    if "den" in s:
        out["den"] = box(s["den"], 5)
    if "sensor" in s:
        out["sensor"] = (*s["sensor"], 2, 2)
    if "deck" in s:
        out["deck"] = box(s["deck"], 7, 5)
    if "core" in s:
        out["core"] = tuple(s["core"])
    if s["kind"] == "bombs":
        out |= {f"c{i}": (x, y, s["cell"], s["cell"]) for i, (x, y) in enumerate(rules.bomb_cells(s), 1)}
        # 유닛 몸이 조금만 걸쳐도 죽으므로 저글링 반 몸만큼 안으로 줄인다
        out |= {f"k{i}": (x + .25, y + .25, a - .5, b - .5) for i, (x, y, a, b) in enumerate(rules.bomb_reach(s), 1)}
    for key, name, w, h in (("pads", "pad", 3, 3), ("gates", "gate", 3, 3), ("traps", "trap", 5, 4), ("levers", "lever", 3, 2),
                            ("chargers", "charger", 3, 3)):
        out |= {f"{name}{i}": box(p, w, h) for i, p in enumerate(s.get(key, []), 1)}
    for i, p in enumerate(s.get("islets", []), 1):
        out[f"islet{i}"] = terrain.islet_box(p)
    if s["kind"] == "swarm":
        out |= {f"gun{i}": (*p, 2, 2) for i, (p, _least) in enumerate(rules.batteries(s), 1)}
    return out


def locations(game: dict) -> dict[str, tuple[int, int, int, int]]:
    out = {"chase": (0, 0, 3, 3)}
    ox, oy = terrain.camp_cell()
    camp = game["camp"]
    out["radio"] = (camp["radio"][0] + ox - 3, camp["radio"][1] + oy - 1, 6, 3)
    for k in ("refill", "time"):
        x, y, w, h = box(camp[k], 3, 2)
        out[k] = (x + ox, y + oy, w, h)
    for i, s in enumerate(game["stages"]):
        ox, oy = terrain.cell(i)
        out |= {f"s{i + 1} {k}": (x + ox, y + oy, w, h) for k, (x, y, w, h) in stage_boxes(s).items()}
    return out


def fixed_units(game: dict) -> list[tuple[str, float, float, int, bool]]:
    """미리 놓는 것: (유닛, 픽셀 x, y, 주인, 무적). 좌표는 가운데다."""
    out = []
    unit = {r: s["unit"] for r, s in game["roles"].items()}

    def put(name, origin, p, owner, safe=True, w=1, h=1):
        out.append((name, (origin[0] + p[0]) * 32 + w * 16, (origin[1] + p[1]) * 32 + h * 16, owner, safe))
    camp, o = game["camp"], terrain.camp_cell()
    for p in range(1, game["players"] + 1):
        put(unit["radio"], o, (camp["radio"][0] - 3 + 1.4 * p - .4, camp["radio"][1]), p)
    put(PADS["refill"], o, camp["refill"], 7)
    put(PADS["time"], o, camp["time"], 7)
    put(WRECK, o, camp["wreck"], 7)
    for i, s in enumerate(game["stages"]):
        o = terrain.cell(i)
        put(PADS["crate"], o, s["crate"], 7)
        if "goal" in s:
            put(PADS["goal"], o, s["goal"], 7)
        if "deck" in s:
            put(PADS["deck"], o, s["deck"], 7)
        for p in (s.get("pads", []) + s.get("levers", []) + s.get("chargers", [])):
            put(PADS["pad"], o, p, 7)
        for p in s.get("guards", []):
            put(unit["guard"], o, p, 8, True, 2, 2)
        if "sensor" in s:
            put(unit["sensor"], o, s["sensor"], 8, False, 2, 2)
        if "aa" in s:
            put(unit["sensor"], o, s["aa"], 8, True, 2, 2)
        if s["kind"] == "swarm":
            for p, least in rules.batteries(s):
                if least == 1:
                    put(unit["battery"], o, p, 8, False, 2, 2)
            for p in s["power"]:
                put("Protoss Pylon", o, p, 8, True, 2, 2)
    return out


def check_extra(extra: dict, taken, w: int, h: int) -> None:
    if set(extra) - {"locations", "units"}:
        raise ValueError("얹는 자리 파일에는 locations 와 units 만 적습니다")
    for loc in extra.get("locations", []):
        if loc["name"] in taken:
            raise ValueError(f"이미 있는 로케이션 이름입니다: {loc['name']}")
        if not (0 <= loc["x"] and 0 <= loc["y"] and loc["w"] > 0 and loc["h"] > 0
                and loc["x"] + loc["w"] <= w and loc["y"] + loc["h"] <= h):
            raise ValueError(f"로케이션 {loc['name']} 이 맵 밖입니다")
    for u in extra.get("units", []):
        if not (0 <= u["x"] < w and 0 <= u["y"] < h):
            raise ValueError(f"유닛 {u['unit']} 이 맵 밖입니다")


def build(out: str, game: dict, theme_data: dict, stats: dict, units: dict,
          extra_triggers: str = "", extra_objects: dict | None = None) -> None:
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    check_game(game, units)
    theme = Theme(theme_data, game, units)
    w, h = terrain.size(len(game["stages"]))
    where = locations(game)
    more = extra_objects or {}
    check_extra(more, where, w, h)
    logic = rules.Rules(game, theme).build(extra_triggers)
    n, roles = game["players"], game["roles"]
    by_name = {row["name"]: int(i) for i, row in stats.items()}

    # 임시 폴더에서 만들고 다 된 것만 옮긴다. CLI 가 파일 이름으로 임시 자리를 잡아, 초안
    # 이름이 같으면 나란히 돌린 다른 실행과 부딪친다.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli = scmap.new_map(draft, w, h, terrain.TILESET, terrain="Magma", melee=False)
        terrain.paint(cli, game, w, h)
        for i, s in enumerate(game["stages"]):
            if s["kind"] == "bombs":
                ox, oy = terrain.cell(i)
                cs = rules.bomb_cells(s)
                terrain.board(cli, scmap, [(x + ox, y + oy, s["cell"], s["cell"],
                                            ((x - cs[0][0]) // s["cell"] + (y - cs[0][1]) // s["cell"]) % 2)
                                           for x, y in cs])
        faults = terrain.check(cli, scmap, game, w, h)
        if faults:
            raise ValueError("땅이 설계와 다릅니다:\n  " + "\n  ".join(faults))
        keep = [(x - 1, y - 1, a + 2, b + 2) for name, (x, y, a, b) in where.items()
                if not name.endswith((" zone", " core")) and name != "chase"]
        terrain.decorate(cli, scmap, w, h, keep)

        cli.set_map_name(theme("title"), theme("description").replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [7, 8], "terran", "zerg")
        cli.edit("player", "set", draft, "8", "--force", "3")
        for i, key in enumerate(("players", "props", "foes"), 1):
            cli.edit("force", "set", draft, str(i), "--name", theme_data["forces"][key])
        for name, (x, y, a, b) in where.items():
            cli.edit("location", "add", draft, *(str(int(v * 32)) for v in (x, y, x + a, y + b)), "--name", name)

        # 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
        for role, spec in roles.items():
            args = []
            if spec.get("stats"):
                row = dict(stats[str(by_name[spec["unit"]])], **spec["stats"])
                for key in STATS:
                    args += ["--" + key.replace("_", "-"), str(row[key])]
            cli.edit("unitdef", "set", draft, spec["unit"], *args, "--name", theme.names[role])
        for key, pad in PADS.items():
            cli.edit("unitdef", "set", draft, pad, "--name", theme_data["pad_names"][key])
        cli.edit("unitdef", "sync-weapons", draft, cli.install)
        close_buttons(cli, game)

        ox, oy = terrain.camp_cell()
        for p in [*range(1, n + 1), 7, 8]:
            cli.place("Start Location", ox + 14 + p, oy + 23, owner=p)
        for name, x, y, owner, safe in fixed_units(game):
            at = len(cli.units()) if safe else 0
            cli.edit("unit", "place", draft, name, str(int(x)), str(int(y)), "--owner", str(owner))
            if safe:
                cli.edit("unit", "set", draft, str(at), "--invincible", "on")
        for loc in more.get("locations", []):
            cli.edit("location", "add", draft, *(str(v * 32) for v in (loc["x"], loc["y"], loc["x"] + loc["w"],
                                                                      loc["y"] + loc["h"])), "--name", loc["name"])
        for u in more.get("units", []):
            at = len(cli.units())
            cli.place(u["unit"], u["x"], u["y"], owner=u["owner"])
            if u.get("invincible"):
                cli.edit("unit", "set", draft, str(at), "--invincible", "on")
        scmap.reveal_for_all(cli, n, spacing=16)

        cli.apply_triggers(logic)
        cli.apply_briefing(briefing(theme, roles["radio"]["unit"]))
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        os.replace(draft, out)


def close_buttons(cli, game: dict) -> None:
    """이 맵에서 쓰지 않는 버튼을 모두 닫고, 섬에서 쓰는 기술만 연다."""
    people = ",".join(str(p) for p in range(1, game["players"] + 1))
    used = {r for s in game["stages"] for r in s["roster"]}
    on = {t for role, techs in TECH_OF.items() if role in used for t in techs}
    for t in range(44):
        who = people if t in on else "none"
        cli.edit("tech", "set", cli.path, str(t), "--available", who, "--researched", who, "--uses-default", "none")
    for u in range(61):
        cli.edit("upgrade", "set", cli.path, str(u), "--start-level", "0", "--max-level", "0")
    for u in range(228):
        cli.edit("unitdef", "set", cli.path, str(u), "--buildable", "none", "--uses-default", "none")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="역할의 유닛을 바꾼다")
    ap.add_argument("--stages", default=os.path.join(DATA, "stages.json"), help="섬·수치·유닛 파일")
    ap.add_argument("--only", help="쓸 섬과 차례. 예: bombs,kite,ferry")
    ap.add_argument("--theme", help="보이는 글 파일. 바꿀 칸만 적어도 된다")
    for key, text in (("players", "사람 자리 수"), ("supplies", "처음 보급"), ("time-bonus", "시간 연장 한 번에 늘어나는 시간")):
        ap.add_argument("--" + key, type=int, help=text)
    ap.add_argument("--time-scale", type=float, default=1.0, help="섬마다 제한 시간을 이만큼 곱한다")
    ap.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션·유닛 (JSON)")
    ap.add_argument("--check-balance", action="store_true", help="솜씨와 사람 수별로 깰 수 있는지 셈한다")
    ap.add_argument("--games", type=int, default=60, help="셈할 때 섬마다 되풀이할 수")
    args = ap.parse_args(argv)
    if not args.out and not args.check_balance:
        ap.error("만들 맵이나 --check-balance 가 필요합니다")
    try:
        game, units = load(args.stages), load(os.path.join(DATA, "units.json"))
        for pair in args.unit:
            role, sep, unit = pair.partition("=")
            if not sep or role not in game["roles"]:
                raise ValueError(f"--unit 은 역할=유닛 꼴입니다. 역할: {', '.join(game['roles'])}")
            game["roles"][role]["unit"] = unit.strip()
        for key in ("players", "supplies", "time_bonus"):
            if getattr(args, key) is not None:
                game[key] = getattr(args, key)
        if args.only:
            table = {s["id"]: s for s in game["stages"]}
            picked = args.only.split(",")
            if set(picked) - set(table):
                raise ValueError(f"모르는 섬: {', '.join(set(picked) - set(table))}. 있는 것: {', '.join(table)}")
            game["stages"] = [table[k] for k in picked]
        for s in game["stages"]:
            if s["kind"] != "ferry":             # 이 섬은 가라앉는 때가 정해져 있다
                s["limit"] = round(s["limit"] * args.time_scale)
        stats = unit_stats()
        if args.out:
            theme = load(os.path.join(DATA, "theme.json"))
            if args.theme:
                theme = merge(theme, load(args.theme))
            extra = ""
            if args.extra_triggers:
                with open(args.extra_triggers, encoding="utf-8") as f:
                    extra = f.read()
            build(args.out, game, theme, stats, units, extra, load(args.extra_objects) if args.extra_objects else None)
            print(f"만들었습니다: {args.out}")
        if args.check_balance:
            import balance
            check_game(game, units)
            print(balance.report(game, stats, args.games))
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
