#!/usr/bin/env python3
"""공중 편대로 치고 빠지며, 단계마다 추첨되는 난이도를 넘는 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx
    python3 recipe.py out.scx --unit wing="Terran Wraith" --theme my-theme.json
    python3 recipe.py --check-balance --players-in 1

단계·등급·보상·유닛은 data/map.json, 보이는 글은 data/theme.json 에 있다.
설계 까닭, 옵션 표, 더 얹는 법은 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import string
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import balance  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import terrain  # noqa: E402
from scmap import CliError  # noqa: E402

DATA = os.path.join(HERE, "data")
# 발판은 종류마다 이름을 하나씩만 가질 수 있어 등급마다 다른 종류를 쓴다. 그래서 등급은 다섯까지다.
PADS = ("Terran Beacon", "Protoss Beacon", "Zerg Beacon", "Terran Flag Beacon", "Protoss Flag Beacon")
SPIN_PAD = "Zerg Flag Beacon"
# 연구할 건물이 없어 처음부터 넣어 주는 것: 편대 유닛 → (업그레이드 번호들, 바뀐 속도)
WING_UPGRADES = {"Protoss Scout": ((41, 42), 1707)}
# 유닛 화면에 뜨는 변태·합체·생산. 할 수 없거나 해도 소용없으니 감춘다.
MAKES = {"Zerg Mutalisk": ("Zerg Guardian", "Zerg Devourer"), "Zerg Hydralisk": ("Zerg Lurker",),
         "Protoss High Templar": ("Protoss Archon",), "Protoss Dark Templar": ("Protoss Dark Archon",),
         "Protoss Reaver": ("Protoss Scarab",)}
WORKERS = ("Terran SCV", "Zerg Drone", "Protoss Probe")
PIP = "Khaydarin Crystal"                   # 등급의 순서를 개수로 보여 주는 수정
RACES = {1: "zerg", 2: "terran", 4: "protoss"}
STATS = ("hp", "shields", "armor", "minerals", "gas", "build_time")
STAGE_TEXT = ("title", "tip", "lose")
NUMBERS = {"players": (1, 4), "squad": (1, 11), "squad_max": (1, 11), "chances": (1, 9),
           "chances_max": (1, 9), "spins": (0, 9), "spins_max": (0, 9), "intro_time": (3, 60)}


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# --- 설정 확인 ---

def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


def check_game(game: dict) -> None:
    for key, (low, high) in NUMBERS.items():
        if not isinstance(game.get(key), int) or not low <= game[key] <= high:
            raise ValueError(f"{key} 는 {low}~{high} 입니다: {game.get(key)}")
    for key in rules.GAINS:
        if game[key] > game[key + "_max"]:
            raise ValueError(f"{key} 가 {key}_max 보다 큽니다")
    if not 1 <= len(game["tiers"]) <= len(PADS):
        raise ValueError(f"tiers 는 1~{len(PADS)}개입니다 (추첨 발판의 종류 수)")
    if not 1 <= len(game["stages"]) <= 60:
        raise ValueError("stages 는 1~60개입니다")
    for kind in ("tiers", "stages"):
        ids = [x["id"] for x in game[kind]]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{kind} 에 같은 id 가 있습니다")
    for tier in game["tiers"]:
        for key in rules.GAINS:
            tier.setdefault(key, 0)
        if tier["weight"] < 1 or tier["scale"] <= 0 or min(tier[k] for k in rules.GAINS) < 0:
            raise ValueError(f"등급 {tier['id']}: weight 는 1 이상, scale 은 0 보다 커야 하고 보상은 음수가 아니어야 합니다")
    foes = [r for r in game["roles"] if r not in ("wing", "anchor", "needle")]
    late = game.setdefault("late", None)
    if late and (late["foe"][0] not in foes or not 1 <= late["foe"][1] <= 10
                 or late["every"] < 3 or late["after"] < late["every"]):
        raise ValueError("late 는 적 역할 하나와 1~10기, every 3초 이상, after 는 every 이상이어야 합니다")
    for stage in game["stages"]:
        if stage["field"] not in terrain.FIELDS:
            raise ValueError(f"단계 {stage['id']}: 모르는 싸움터 {stage['field']}. "
                             f"쓸 수 있는 것: {', '.join(terrain.FIELDS)}")
        if not stage["foes"]:
            raise ValueError(f"단계 {stage['id']}: 적이 없습니다")
        for role, count, spot in stage["foes"]:
            if role not in foes:
                raise ValueError(f"단계 {stage['id']}: 모르는 적 역할 {role}. 쓸 수 있는 것: {', '.join(foes)}")
            if spot not in terrain.FIELDS[stage["field"]]["spots"]:
                raise ValueError(f"단계 {stage['id']}: 모르는 자리 {spot}")
            most = max(rules.scaled(count, t["scale"]) for t in game["tiers"])
            if count < 1 or most > 30:
                raise ValueError(f"단계 {stage['id']}: {role} 이 {most}기입니다. 한 자리에 1~30기까지입니다")


def resolve(game: dict, stats: dict) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 까닭과 함께 막는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids: dict[str, int] = {}
    used = {r for s in game["stages"] for r, _n, _at in s["foes"]} | ({game["late"]["foe"][0]} if game.get("late") else set())
    foes = [r for r in game["roles"] if r not in ("wing", "anchor", "needle")]
    for role, spec in game["roles"].items():
        name = spec["unit"]
        if name not in by_name:
            raise ValueError(f"{role}: 모르는 유닛입니다: {name} (splash-cli unit types 참고)")
        uid, row = by_name[name], stats[str(by_name[name])]
        air, ground = (balance._gun(stats, row, k) for k in ("air", "ground"))
        why = None
        if name in scmap.CRASHING_UNITS or "Turret" in name or row["invincible"]:
            why = "포탑·소모품 같은 더미 유닛입니다"
        elif row["staredit_group"] & 0x10 or not row["speed"] or name.endswith("(Siege Mode)"):
            why = "움직이지 못합니다"
        elif row["permanent_cloak"] or "Dark Templar" in name or name.startswith("Protoss Observer"):
            why = "늘 숨어 있는데 이 맵에는 탐지 수단이 없습니다"
        elif role == "wing":
            if not row["flyer"]:
                why = "날지 못합니다. 강을 건너 물러날 수 없습니다"
            elif name == "Zerg Scourge":
                why = "한 번 부딪치면 사라집니다"
            else:
                miss = [stats[str(by_name[game["roles"][r]["unit"]])]["flyer"] for r in used & set(foes)
                        if game["roles"][r]["unit"] in by_name]
                if any(miss) and not air:
                    why = "공중을 못 때려 날아오는 적을 잡지 못합니다"
                elif not all(miss) and not ground:
                    why = "땅을 못 때려 지상의 적을 잡지 못합니다"
        elif role == "anchor":
            if row["flyer"]:
                why = "날 수 있어 편대를 따라가 버립니다. 멀리 남아 있어야 편대가 뭉칩니다"
            elif name in WORKERS:
                why = "건물 짓기 버튼이 뜨는데 이 맵에는 지을 것이 없습니다"
        elif role == "needle":
            if not row["flyer"]:
                why = "날지 못해 발판 사이를 옮길 때 다른 유닛에 걸립니다"
        elif not air:
            why = "공중을 못 때립니다. 편대에게 위협이 되지 않습니다"
        elif row["flyer"] and name.startswith("Protoss Arbiter"):
            why = "둘레의 적을 숨기는데 이 맵에는 탐지 수단이 없습니다"
        if why:
            raise ValueError(f"{role}: {name} 은 쓸 수 없습니다 - {why}")
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            raise ValueError(f"{role} 과 {other} 이 같은 유닛({name})입니다. "
                             "이름과 능력치가 유닛 종류마다 하나라 나눌 수 없습니다")
        ids[role] = uid
    return ids


# --- 글 ---

def merge(base, top, where="theme"):
    """기본 테마 위에 고른 테마를 얹는다. 없는 칸은 오타로 보고 막는다."""
    out = copy.deepcopy(base)
    for key, value in top.items():
        free = where in ("theme.stages", "theme.tiers", "theme.unit_names", "theme.units", "theme.extra")
        if key not in base and not free:
            raise ValueError(f"{where} 에 모르는 칸이 있습니다: {key}")
        if isinstance(base.get(key), dict):
            out[key] = merge(base[key], value, f"{where}.{key}")
        else:
            out[key] = value
    return out


class Word(str):
    """자리표에 들어가는 말. {wing:을/를} 처럼 적으면 받침을 보고 조사를 골라 붙인다."""

    def __format__(self, spec: str) -> str:
        if "/" not in spec:
            return str(self)
        closed, opened = spec.split("/", 1)
        last = next((c for c in reversed(self) if c.isalnum()), "")
        tail = (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else {
            "0": 21, "1": 8, "3": 16, "6": 1, "7": 8, "8": 8}.get(last, 0)
        if closed == "으로" and tail == 8:   # 서울로, 7로
            tail = 0
        return str(self) + (closed if tail else opened)


class Theme:
    """테마에서 글을 꺼내고 자리표를 채운다. 맵에 보이는 글은 모두 여기를 지난다."""

    def __init__(self, data: dict, game: dict):
        self.data, self.game = data, game
        self.fixed = {r: data["unit_names"].get(r) or data["units"].get(s["unit"]) or s["unit"]
                      for r, s in game["roles"].items()}
        late = game.get("late")
        self.fixed |= {"stages": len(game["stages"]), "players": game["players"], "squad": game["squad"],
                       "squad_max": game["squad_max"], "chances": game["chances"], "spins": game["spins"],
                       "late_unit": self.fixed[late["foe"][0]] if late else "",
                       "late_after": late["after"] if late else 0}
        shares = rules.shares(rules.shares([t["weight"] for t in game["tiers"]]), 100)     # 더하면 꼭 100%
        self.fixed["odds"] = "\n".join(self("odds_line", chance=s, **self.tier(t))
                                       for t, s in zip(game["tiers"], shares))

    def _fill(self, text: str, where: str, **kw) -> str:
        table = {k: Word(v) for k, v in {**self.fixed, **kw}.items()}
        for _lit, field, _spec, _conv in string.Formatter().parse(text):
            if field is not None and field not in table:
                raise ValueError(f"테마 {where} 에 모르는 자리표가 있습니다: {{{field}}}. "
                                 f"쓸 수 있는 것: {', '.join(sorted(table))}")
        return text.format(**table)

    def __call__(self, key: str, **kw) -> str:
        return self._fill(self.data[key], key, **kw)

    def extra(self) -> dict:
        """얹는 트리거가 {{text:이름}} 으로 부르는 글."""
        return {k: self._fill(v, f"extra.{k}") for k, v in self.data["extra"].items()}

    def tier(self, tier: dict) -> dict:
        got = [self._fill(self.data["reward_" + k], "reward_" + k, n=tier[k]) for k in rules.GAINS if tier[k]]
        return {"tier": tier.get("name") or self.data["tiers"].get(tier["id"], tier["id"]),
                "percent": round(tier["scale"] * 100),
                "reward": ", ".join(got) or self.data["reward_none"]}

    def stage(self, stage: dict) -> dict:
        text = {**self.data["stages"].get(stage["id"], {}), **{k: stage[k] for k in STAGE_TEXT if stage.get(k)}}
        text.setdefault("title", stage["id"])
        return {k: self._fill(text.get(k, ""), f"stages.{stage['id']}.{k}") for k in STAGE_TEXT}


def briefing(theme: Theme, portrait: str) -> str:
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{portrait}", 0);\n']
    for i, line in enumerate(theme.data["briefing"]):
        line = theme._fill(line, f"briefing[{i}]")
        ms = 3000 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return rules.SEP.join([f'{who}\tMission Objectives("{rules.esc(theme("objectives"))}");\n}}',
                           who + "".join(body) + "}"])


# --- 조립 ---

def pads(count: int) -> list[tuple[int, int, int, int]]:
    """추첨 발판 자리(타일 상자). 섬 가운데 띠에 고르게 늘어놓는다."""
    x, y, w, h = terrain.PADS
    return [(x + round(w * (i + .5) / count) - 1, y, 3, h) for i in range(count)]


def locations(game: dict) -> dict[str, tuple[int, int, int, int]]:
    out = {"hub": terrain.HUB_BOX, "rest": terrain.REST, "spin": terrain.SPIN, "chase": (0, 0, 2, 2)}
    for i, box in enumerate(pads(len(game["tiers"])), 1):
        out[f"pad {i}"] = box
    for field in dict.fromkeys(s["field"] for s in game["stages"]):
        spec = terrain.FIELDS[field]
        out[f"{field} enter"] = terrain.spot_box(spec["enter"])
        spots = [at for s in game["stages"] if s["field"] == field for _r, _n, at in s["foes"]]
        for spot in dict.fromkeys((["near"] if game["late"] else []) + spots):
            out[f"{field} {spot}"] = terrain.spot_box(spec["spots"][spot])
    return out


def check_extra_objects(extra: dict, taken) -> None:
    if set(extra) - {"locations", "units"}:
        raise ValueError("얹는 자리 파일에는 locations 와 units 만 적습니다")
    for loc in extra.get("locations", []):
        if loc["name"] in taken:
            raise ValueError(f"이미 있는 로케이션 이름입니다: {loc['name']}")
        if not (0 <= loc["x"] and 0 <= loc["y"] and loc["w"] > 0 and loc["h"] > 0
                and loc["x"] + loc["w"] <= terrain.SIZE and loc["y"] + loc["h"] <= terrain.SIZE):
            raise ValueError(f"로케이션 {loc['name']} 이 맵 밖입니다")
    for u in extra.get("units", []):
        if u["owner"] == 8:
            raise ValueError(f"{u['unit']}: Player 8 유닛을 놓으면 단계가 끝나지 않습니다. 7 이나 12 를 쓰세요")


def build(out: str, game: dict, theme_data: dict, stats: dict,
          extra_triggers: str = "", extra_objects: dict | None = None) -> dict:
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    check_game(game)
    ids = resolve(game, stats)
    theme = Theme(theme_data, game)
    where = locations(game)
    more = extra_objects or {}
    check_extra_objects(more, where)
    logic = rules.build(game, theme, extra_triggers)
    n, roles = game["players"], game["roles"]

    # 임시 폴더에서 만들고 다 된 것만 옮긴다. CLI 가 파일 이름으로 임시 자리를 잡아, 초안
    # 이름이 같으면 나란히 돌린 다른 실행과 부딪친다.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        draft = os.path.join(tmp, os.path.basename(tmp) + ".scx")
        cli = scmap.new_map(draft, terrain.SIZE, terrain.SIZE, terrain.TILESET, terrain="Tar", melee=False)
        terrain.paint(cli)
        terrain.decorate(cli, scmap)
        cli.set_map_name(theme("title"), theme("description").replace("\n", "\r\n"))
        race = RACES.get(stats[str(ids["wing"])]["staredit_group"] & 7, "zerg")
        scmap.setup_usemap_players(cli, n, [7, 8], race, "terran")
        cli.edit("player", "set", draft, "8", "--force", "3")
        for i, key in enumerate(("players", "props", "foes"), 1):
            cli.edit("force", "set", draft, str(i), "--name", theme._fill(theme_data["forces"][key], f"forces.{key}"))
        for name, (x, y, w, h) in where.items():
            cli.edit("location", "add", draft, *(str(v * 32) for v in (x, y, x + w, y + h)), "--name", name)

        # 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
        for role, spec in roles.items():
            args = []
            if spec.get("stats"):
                row = dict(stats[str(ids[role])], **spec["stats"])
                for key in STATS:
                    args += ["--" + key.replace("_", "-"), str(row[key])]
            if theme_data["unit_names"].get(role):
                args += ["--name", theme_data["unit_names"][role]]
            if args:
                cli.edit("unitdef", "set", draft, str(ids[role]), *args)
        for pad, tier in zip(PADS, game["tiers"]):
            cli.edit("unitdef", "set", draft, pad, "--name", theme.tier(tier)["tier"])
        cli.edit("unitdef", "set", draft, SPIN_PAD, "--name", theme("spin_pad"))
        cli.edit("unitdef", "sync-weapons", draft, cli.install)
        for t in range(44):                 # 은폐나 마법이 끼면 조종만으로 겨루는 맵이 아니게 된다
            cli.edit("tech", "set", draft, str(t), "--available", "none", "--researched", "none",
                     "--uses-default", "none")
        for name in {m for r in ("wing", "anchor") for m in MAKES.get(roles[r]["unit"], ())}:
            cli.edit("unitdef", "set", draft, name, "--buildable", "none", "--uses-default", "none")
        for up in WING_UPGRADES.get(roles["wing"]["unit"], ((), 0))[0]:
            for p in range(1, n + 1):
                cli.edit("upgrade", "set", draft, str(up), "--start-level", "1", "--max-level", "1", "--player", str(p))

        x, y, w, _h = terrain.REST
        for p in range(1, n + 1):
            cli.place("Start Location", x + 1 + 2 * (p - 1), y + 2, owner=p)
        for p in (7, 8):
            cli.place("Start Location", x + w - 1, y + p - 6, owner=p)

        fixed = len(cli.units())            # 여기부터 놓는 것은 모두 무적이다
        for p in range(1, n + 1):
            cli.place(roles["anchor"]["unit"], x + 1 + 2 * (p - 1), y + 3, owner=p, check=False)
        spots = pads(len(game["tiers"]))
        for i, (px, py, _w, _h) in enumerate(spots, 1):
            cli.place(PADS[i - 1], px + 1, py + 1, owner=7, sub_x=16, sub_y=16, check=False)
            for k in range(i):
                cli.place(PIP, px + 1, py - 2, owner=7, sub_x=16 + 18 * k - 9 * (i - 1), check=False)
        x, y, _w, _h = terrain.SPIN
        cli.place(SPIN_PAD, x + 1, y + 1, owner=7, sub_x=16, sub_y=16, check=False)
        cli.place(roles["needle"]["unit"], spots[0][0] + 1, spots[0][1] + 1, owner=7, check=False)
        for i in range(fixed, len(cli.units())):
            cli.edit("unit", "set", draft, str(i), "--invincible", "on")
        for loc in more.get("locations", []):
            box = (loc["x"], loc["y"], loc["x"] + loc["w"], loc["y"] + loc["h"])
            cli.edit("location", "add", draft, *(str(v * 32) for v in box), "--name", loc["name"])
        for u in more.get("units", []):
            at = len(cli.units())
            cli.place(u["unit"], u["x"], u["y"], owner=u["owner"])
            if u.get("invincible"):
                cli.edit("unit", "set", draft, str(at), "--invincible", "on")
        scmap.reveal_for_all(cli, n, spacing=16)

        cli.apply_triggers(logic)
        cli.apply_briefing(briefing(theme, roles["wing"]["unit"]))
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        os.replace(draft, out)
    return ids


# --- 셈 ---

def plan(game: dict, stats: dict) -> dict:
    """balance 가 쓰는 꼴. 땅 유닛이 걸을 칸은 실제로 그린 지형에서 읽는다."""
    check_game(game)
    ids = resolve(game, stats)
    units = {r: balance.fighter(stats, ids[r], s.get("stats")) for r, s in game["roles"].items()}
    speed = WING_UPGRADES.get(units["wing"]["name"], (0, 0))[1]
    if speed:
        units["wing"]["speed"] = speed / 256
    used = {"wing"} | {r for s in game["stages"] for r, _n, _at in s["foes"]}
    unknown = sorted(units[r]["name"] for r in used if units[r]["speed"] is None)
    if unknown:
        raise ValueError("걸음 속도를 몰라 셈하지 못합니다: " + ", ".join(unknown)
                         + " (balance.py 의 WALK 에 픽셀/프레임 값을 적으세요)")
    with tempfile.TemporaryDirectory() as tmp:
        cli = scmap.new_map(os.path.join(tmp, "ground.scx"), terrain.SIZE, terrain.SIZE,
                            terrain.TILESET, terrain="Tar", melee=False)
        terrain.paint(cli)
        grid = [bytes(r) for r in scmap.walk_grid(cli, terrain.TILESET, 0, 0, terrain.SIZE, terrain.SIZE)]
    px = lambda p: (p[0] * 32 + 16, p[1] * 32 + 16)
    return dict(game, units=units, grid=grid, fields={
        name: {"enter": px(f["enter"]), "spots": {k: px(p) for k, p in f["spots"].items()}}
        for name, f in terrain.FIELDS.items()})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="역할의 유닛을 바꾼다")
    ap.add_argument("--map", default=os.path.join(DATA, "map.json"), help="단계·등급·보상·유닛 파일")
    ap.add_argument("--theme", help="보이는 글 파일. 바꿀 칸만 적어도 된다")
    for key, text in (("players", "사람 자리 수"), ("squad", "처음 편대 수"), ("chances", "처음 목숨 수"),
                      ("spins", "처음 다시 뽑기 수")):
        ap.add_argument("--" + key, type=int, help=text)
    ap.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션·유닛 (JSON)")
    ap.add_argument("--check-balance", action="store_true", help="조종 실력별로 깰 수 있는지 셈한다")
    ap.add_argument("--players-in", type=int, default=1, help="셈할 때 들어온 사람 수")
    ap.add_argument("--seeds", type=int, default=16, help="셈할 때 되풀이할 판 수")
    ap.add_argument("--by-stage", action="store_true", help="단계와 등급마다 이긴 비율도 낸다")
    args = ap.parse_args(argv)
    if not args.out and not args.check_balance:
        ap.error("만들 맵이나 --check-balance 가 필요합니다")
    try:
        game = load(args.map)
        for pair in args.unit:
            role, sep, unit = pair.partition("=")
            if not sep or role not in game["roles"]:
                raise ValueError(f"--unit 은 역할=유닛 꼴입니다. 역할: {', '.join(game['roles'])}")
            game["roles"][role]["unit"] = unit.strip()
        for key in ("players", "squad", "chances", "spins"):
            if getattr(args, key) is not None:
                game[key] = getattr(args, key)
        stats = unit_stats()
        if args.out:
            theme = load(os.path.join(DATA, "theme.json"))
            if args.theme:
                theme = merge(theme, load(args.theme))
            extra = ""
            if args.extra_triggers:
                with open(args.extra_triggers, encoding="utf-8") as f:
                    extra = f.read()
            build(args.out, game, theme, stats, extra, load(args.extra_objects) if args.extra_objects else None)
            print(f"만들었습니다: {args.out}")
            if args.unit and not args.check_balance:
                print("유닛을 바꿨습니다. --check-balance 로 깰 수 있는지 보세요.")
        if args.check_balance:
            print(balance.report(plan(game, stats), args.players_in, args.seeds, args.by_stage))
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
