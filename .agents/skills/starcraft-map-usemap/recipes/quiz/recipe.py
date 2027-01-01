#!/usr/bin/env python3
"""설계 파일을 받아 퀴즈 맵을 만든다. 정해진 맵도 문제도 없다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py                               # 무엇을 정해야 하는지
    python3 recipe.py --fields                      # 설계 파일의 칸
    python3 recipe.py --tilesets                    # 타일셋마다 쓸 수 있는 바닥과 색
    python3 recipe.py --unit "Zerg Zergling"        # 설치본의 능력치. proof 와 source 에 쓴다
    python3 recipe.py --design my.json --check      # 맵을 남기지 않고 문제, 규칙, 지형, 확률을 본다
    python3 recipe.py --design my.json out.scx      # 모두 통과해야 맵이 나온다
    python3 recipe.py --design my.json out.scx --draft          # 떨어져도 눈으로 볼 맵을 out-draft.scx 로 남긴다
    python3 recipe.py --design my.json out.scx --unlike 앞맵.json  # 앞서 만든 맵과 닮지 않았는지도 본다
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import bank  # noqa: E402
import fix_names  # noqa: E402
import form  # noqa: E402
import ground  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import spawn_spots  # noqa: E402
from scmap import CliError  # noqa: E402

_STATS = None


class Refused(ValueError):
    def __init__(self, groups: dict):
        self.faults = {k: v for k, v in groups.items() if v}
        super().__init__("설계를 이대로는 맵으로 만들지 않습니다. 앞에 적힌 칸을 고치세요.\n" + "\n".join(
            f"[{k}] {len(v)}가지\n" + "\n".join("  - " + x for x in v) for k, v in self.faults.items()))


def unit_stats() -> dict:
    global _STATS
    if _STATS is None:
        run = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
        _STATS = {v["name"]: {**v, "id": int(k)} for k, v in json.loads(run.stdout).items()}
    return _STATS


def load(path: str) -> dict:
    def once(pairs):
        seen = [k for k, _ in pairs]
        twice = {k for k in seen if seen.count(k) > 1}
        if twice:
            raise ValueError(f"{path}: 두 번 적은 칸이 있습니다: {', '.join(sorted(twice))}")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        d = json.load(f, object_pairs_hook=once)
    if isinstance(d, dict) and "questions" in d:
        d.setdefault("players", bank.SEATS)
    return d


# --- 자리 ---

def locations(d: dict) -> dict[str, tuple]:
    """로케이션 이름 → (왼쪽, 위, 너비, 높이) 타일."""
    out, spot = {}, rules.Rules.spot
    for name, b in d["boards"].items():
        for k, (ox, oy) in enumerate(b["at"], 1):
            out[spot(name, k, "start")] = (ox + b["start"][0] - 2, oy + b["start"][1] - 1.5, 4, 3)
            if "view" in b:
                out[spot(name, k, "view")] = (ox + b["view"][0] - 1, oy + b["view"][1] - 1, 2, 2)
            for x in b["lands"]:
                zx, zy, zw, zh = bank.zone(x)
                out[spot(name, k, x["id"])] = (ox + zx, oy + zy, zw, zh)
                if "inner" in x:
                    out[spot(name, k, x["id"] + " inner")] = (ox + x["inner"][0], oy + x["inner"][1], *x["inner"][2:])
            for key, (x, y, w, h) in b["places"].items():
                out[spot(name, k, key)] = (ox + x, oy + y, w, h)
    if "stands" in d:
        out["stands"] = tuple(d["stands"])
    return out


def fixed_units(d: dict) -> list[tuple]:
    """미리 놓는 것: (유닛, 픽셀 x, y, 주인, 무적)."""
    out = []
    for p in d["map"].get("props", []):
        for ox, oy in ground.spots(d, p):
            out.append((p["unit"], int((ox + p["at"][0]) * 32), int((oy + p["at"][1]) * 32), 12, True))
    for b in d["boards"].values():
        for x in b["lands"]:
            if "sign" in x:
                out += [(x["sign"]["unit"], int((ox + x["sign"]["at"][0]) * 32), int((oy + x["sign"]["at"][1]) * 32), 12, True) for ox, oy in b["at"]]
    return out


def eyes(d: dict) -> list[tuple]:
    """처음부터 밝힐 곳: (사람 번호, 픽셀 x, y). 무대만 밝히고 나머지는 검게 둔다. 따로 쓰는 무대는 그 주인에게만 보인다."""
    out, (W, H) = [], d["map"]["size"]
    for b in d["boards"].values():
        rects = [x["box"] for x in b["lands"]] + [[b["start"][0] - 2, b["start"][1] - 2, 4, 4]] + list(b["places"].values())
        x0, y0 = min(r[0] for r in rects) - 1, min(r[1] for r in rects) - 1
        x1, y1 = max(r[0] + r[2] for r in rects) + 1, max(r[1] + r[3] for r in rects) + 1
        nx, ny = max(1, round((x1 - x0) / 13)), max(1, round((y1 - y0) / 13))
        for k, (ox, oy) in enumerate(b["at"], 1):
            for p in range(1, d["players"] + 1) if len(b["at"]) == 1 else [k]:
                for i in range(nx):
                    for j in range(ny):
                        x, y = ox + x0 + (x1 - x0) * (i + .5) / nx, oy + y0 + (y1 - y0) * (j + .5) / ny
                        out.append((p, int(min(W - 1, max(1, x)) * 32), int(min(H - 1, max(1, y)) * 32)))
    return out


# --- 만들기 ---

def buttons(cli) -> None:
    """걸어 다니기만 하는 놀이다. 연구, 업그레이드, 생산을 모두 닫는다."""
    for t in range(44):
        cli.edit("tech", "set", cli.path, str(t), "--available", "none", "--researched", "none", "--uses-default", "none")
    for u in range(61):
        cli.edit("upgrade", "set", cli.path, str(u), "--start-level", "0", "--max-level", "0")
    for u in range(228):
        cli.edit("unitdef", "set", cli.path, str(u), "--buildable", "none", "--uses-default", "none")


def tight(cli, d: dict, stats: dict) -> list[str]:
    """미리 놓는 유닛 가운데 몸이 벽에 닿는 것. 시작하자마자 "유닛을 놓을 수 없다" 는 글이 뜨고 안 나온다.

    건물과 비콘은 게임이 자리를 안 보고, 나는 유닛은 벽이 없다. 다른 유닛과 겹친 것은 둘레로 옮겨질 뿐이다."""
    (w, h), out = d["map"]["size"], []
    grid = scmap.walk_grid(cli, d["map"]["tileset"], 0, 0, w, h)
    for unit, x, y, _o, _s in fixed_units(d):
        if stats[unit]["flags"] & 1 or stats[unit]["flyer"]:
            continue
        if not spawn_spots.stands(grid, stats[unit]["body"], x, y) or y + stats[unit]["body"][3] >= h * 32 - 32:
            out.append(f"map.props 나 lands.sign 의 {unit} ({x / 32:.1f}, {y / 32:.1f}): 몸이 벽에 닿아 시작할 때 못 놓습니다. 벽에서 떼어 놓으세요")
    return out


def paint(path: str, d: dict):
    """빈 맵에 땅을 그리고 잰다. (맵, 고칠 것, 볼 것, 무대마다 걷는 거리)."""
    (w, h), m = d["map"]["size"], d["map"]
    kinds = ground.names(m["tileset"])
    cli = scmap.new_map(path, w, h, m["tileset"], terrain=m["base"] if m["base"] in kinds and m["tileset"] != 2 else kinds[0], melee=False)
    p = ground.Painter(cli, d)
    p.paint()
    bad, look, reach = ground.survey(cli, d, p.under)
    bad += tight(cli, d, unit_stats())
    if not bad:
        keep = [(x - 1, y - 1, a + 2, b + 2) for key, (x, y, a, b) in locations(d).items() if key.endswith(" start")]
        for b in d["boards"].values():
            for box in [x["box"] for x in b["lands"]] + list(b["places"].values()):          # 답이 되는 땅과 보여 주는 자리는 깨끗해야 읽힌다
                keep += [(ox + box[0], oy + box[1], *box[2:]) for ox, oy in b["at"]]
        keep += [(x // 32 - 3, y // 32 - 2, 6, 5) for _u, x, y, _o, _s in fixed_units(d)]
        if p.decorate(keep):
            bad, _, reach = ground.survey(cli, d)
            bad += tight(cli, d, unit_stats())
    return cli, bad, look, reach


def briefing(d: dict, say) -> str:
    head, body = 'Briefing("All players"){\n', [f'\tShow Portrait("{d["runner"]}", 0);\n']
    for line in (x.strip() for x in say("briefing").split("\n")):
        if line:
            ms = 1500 + int(1000 * bank.seen(line) / d["pace"]["read"])
            body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = re.sub("[\2-\7]", "", say("objectives"))      # 브리핑에서는 같은 코드가 다른 색이다
    return rules.SEP.join([f'{head}\tMission Objectives("{rules.esc(goal)}");\n}}', head + "".join(body) + "}"])


def full(d: dict, stats: dict, unit: str) -> dict:
    return {**{k: stats[unit][k] for k in form.STATS}, **d.get("stats", {}).get(unit, {})}


def named(d: dict) -> dict:
    return {u: d["names"].get(u) for u in bank.cast(d) if u in d["names"] or u in d.get("stats", {})}


def reread(cli, d: dict, stats: dict, where: dict, fixed: list) -> list[str]:
    """저장한 맵을 다시 읽어 설계와 견준다."""
    bad = []
    for unit, name in named(d).items():
        rows = dict(re.findall(r"^\s*(\S[^:\n]*?)\s*: (.*)$", cli.run("unitdef", "get", cli.path, unit), re.M))
        if name and (rows.get("표시 이름", "").rpartition(" [")[0] != name or rows["기본값"] != "아니오"):
            bad.append(f"names.{unit}: 설계는 {name}, 맵은 {rows.get('표시 이름')}")
        for key, label in form.STATS.items():
            have = int(re.match(r"\d+", rows[label.split("(")[0]])[0])
            if have != full(d, stats, unit)[key]:
                bad.append(f"stats.{unit}.{key}: 설계는 {full(d, stats, unit)[key]}, 맵은 {have}")
    put = [(u["type_name"], u["x"], u["y"], u["owner"]) for u in cli.units()]
    bad += [f"미리 놓은 유닛이 다릅니다: {n} ({x}, {y}) P{o}" for n, x, y, o, _s in fixed if (n, x, y, o) not in put]
    seen = {n.strip(): tuple(map(int, b)) for *b, n in re.findall(r"\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\S+\s+(.+)", cli.run("location", "list", cli.path))}
    return bad + [f"로케이션이 다릅니다: {n} {seen.get(n)}" for n, (x, y, a, b) in where.items() if seen.get(n) != tuple(int(v * 32) for v in (x, y, x + a, y + b))]


def compiled(path: str, logic: str, stats: dict) -> list[str]:
    """저장된 트리거의 유닛 번호가 쓴 글과 같은지 하나씩 견준다.

    값을 유닛의 죽은 수에 적으므로 이름 하나가 다른 유닛으로 저장되면 두 값이 섞여 놀이가 멈춘다. 글로만 돌려 보는 모의에서는 안 보인다."""
    import struct
    from compare_maps import load as chk
    raw, blocks = chk(path)["TRIG"], re.findall(r"^Trigger\(.*?^\}", logic, re.M | re.S)
    if len(raw) // 2400 != len(blocks):
        return [f"트리거 {len(blocks)}개를 썼는데 맵에는 {len(raw) // 2400}개입니다"]
    unit = re.compile(r'^\t(?:Deaths|Bring|Set Deaths|Create Unit|Kill Unit At Location|Remove Unit At Location|Remove Unit|Move Unit|Order|Set Invincibility)\("[^"]*", "([^"]*)"', re.M)
    bad = set()
    for i, block in enumerate(blocks):
        o, (conds, acts) = i * 2400, block.split("\nActions:\n")
        have = [struct.unpack_from("<H", raw, o + c * 20 + 12)[0] for c in range(16) if raw[o + c * 20 + 15] in (3, 15)]
        have += [struct.unpack_from("<H", raw, o + 320 + a * 32 + 24)[0] for a in range(64) if raw[o + 320 + a * 32 + 26] in (22, 23, 24, 25, 39, 43, 44, 45, 46)]
        want = unit.findall(conds) + unit.findall(acts)
        if len(have) != len(want):
            bad.add(f"{i + 1}번 트리거의 유닛 수가 다릅니다({len(want)} → {len(have)})")
        bad |= {f"{w}({stats[w]['id']}) 이 {h} 번 유닛으로 저장됐습니다" for w, h in zip(want, have) if stats[w]["id"] != h}
    return sorted(bad)


def build(out: str, d: dict, stats: dict, extra="", more=None, draft=False) -> dict:
    """맵을 만들고 {글 수, 트리거 수 …} 를 돌려준다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    say, more, (w, h), n = rules.Say(d), more or {}, d["map"]["size"], d["players"]
    where, fixed = locations(d), fixed_units(d)
    if set(more) - {"locations", "units"} or any(x["name"] in where for x in more.get("locations", [])):
        raise ValueError("얹는 자리 파일에는 locations 와 units 만 적고, 로케이션 이름은 겹치지 않게 하세요")
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        path = os.path.join(tmp, os.path.basename(tmp) + ".scx")          # CLI 가 파일 이름으로 임시 자리를 잡아 서로 부딪치지 않게 한다
        cli, bad, _, reach = paint(path, d)
        if bad and not draft:
            raise Refused({"지형": bad})
        logic = rules.Rules(d, say, stats, {**{k: 8 for k in d["boards"]}, **reach}).build(extra)
        cli.set_map_name(("[쓰지 마세요] " if draft else "") + d["title"], d["description"].replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for i, key in enumerate(("people", "computer"), 1):
            # 이기는 것은 트리거가 사람마다 정한다. 시야를 나누면 따로 쓰는 무대에서 남의 답이 보인다
            cli.edit("force", "set", path, str(i), "--name", d["text"][key], "--allied-victory", "off", "--shared-vision", "off")
        begin, first = d["boards"][d["start"]["board"]], []
        for p in [*range(1, n + 1), 8]:
            ox, oy = begin["at"][p - 1 if len(begin["at"]) > 1 and p <= n else 0]
            first.append(("Start Location", int((ox + begin["start"][0]) * 32), int((oy + begin["start"][1]) * 32), p, False))
        lines = [f"unit {x} {y} {stats[u]['id']} {o - 1} 100 100 100 0 0 {16 if safe else 0} -1 nydus" for u, x, y, o, safe in first + fixed + [("Map Revealer", x, y, p, False) for p, x, y in eyes(d)]]
        lines += [f"location {int(x * 32)} {int(y * 32)} {int((x + a) * 32)} {int((y + b) * 32)} 0 {name}" for name, (x, y, a, b) in where.items()]
        paste = os.path.join(tmp, "all.objects")
        with open(paste, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(lines) + "\n")
        cli.edit("object", "paste", path, "0", "0", paste, "--install", cli.install)
        for unit, name in named(d).items():
            args = [v for k, x in full(d, stats, unit).items() for v in ("--" + k.replace("_", "-"), str(x))]
            cli.edit("unitdef", "set", path, unit, "--default", "off", *args, *(["--name", name] if name else []))
        cli.edit("unitdef", "sync-weapons", path, cli.install)
        buttons(cli)
        for x in more.get("locations", []):
            cli.edit("location", "add", path, *(str(v * 32) for v in (x["x"], x["y"], x["x"] + x["w"], x["y"] + x["h"])), "--name", x["name"])
        for u in more.get("units", []):
            cli.place(u["unit"], u["x"], u["y"], owner=u["owner"])
        cli.apply_triggers(logic)
        wrong = compiled(path, logic, stats)
        if wrong:
            raise CliError("트리거가 쓴 대로 저장되지 않았습니다:\n  - " + "\n  - ".join(wrong[:10]))
        cli.apply_briefing(briefing(d, say))
        fix_names.apply(path)
        if not cli.roundtrip():
            raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
        wrong = reread(cli, d, stats, where, fixed)
        if wrong:
            raise CliError("저장한 맵이 설계와 다릅니다:\n  - " + "\n  - ".join(wrong[:20]))
        try:
            for line in spawn_spots.nudge(path):
                print("자리를 옮겼습니다:", line)
        except CliError as e:
            if not draft:
                raise
            print(e)
        os.replace(path, out)
    return {"트리거": len(re.findall(r"^Trigger", logic, re.M)), "로케이션": len(where), "글": len(set(re.findall(r'"((?:\\.|[^"\\])*[가-힣](?:\\.|[^"\\])*)"', logic)))}


# --- 판정 ---

def sounds(d: dict) -> list[str]:
    """설치본에 없는 소리."""
    want = {f"sounds.{k}": v for k, v in d["sounds"].items()}
    for w, x in [(f"questions[{q['id']}]", q) for q in d["questions"]] + [(f"course[{i}번째]", s) for i, s in enumerate(d["course"], 1)]:
        want.update({f"{w}.show": a["sound"] for a in x.get("show", []) if "sound" in a})
    bad, seen = [], {}
    for k, v in want.items():
        if v not in seen:
            run = subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), v], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            seen[v] = "있음" in run.stdout
        if not seen[v]:
            bad.append(f"{k}: {v} 이 설치본에 없습니다. sound\\Misc\\Button.wav 처럼 적으세요")
    return bad


def judge(d: dict, stats: dict, others=(), me="") -> tuple[dict, list[str], list[str]]:
    """맵을 그리지 않고 볼 수 있는 것을 모두 본다. (고칠 것 묶음, 볼 것, 알릴 것)."""
    faults = form.check(d)
    if faults:
        return {"형식": faults}, [], []
    say, groups, look, tell = rules.Say(d), {}, [], []
    groups["자리"] = bank.boards(d, stats)
    groups["유닛"] = bank.units(d, stats)
    groups["규칙"], more = bank.rules(d, stats)
    look += more
    try:
        groups["문제"], more = bank.questions(d, stats, say)
        look += more
        groups["글"] = texts(d, say)
        look += dull(d)
    except ValueError as e:
        groups["글"] = [str(e)]
    groups["소리"] = sounds(d)
    if not any(groups.values()):
        bad, more, tell = bank.difficulty(d)
        groups["난이도"], look = bad, look + more
    groups["닮음"] = []
    folder = os.path.join(HERE, "examples")
    for path in [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".json")] + list(others):
        if os.path.realpath(path) != os.path.realpath(me or "."):
            groups["닮음"] += bank.likeness(d, load(path), os.path.basename(path))
    return groups, look, tell


def texts(d: dict, say) -> list[str]:
    bad, r = [], d["rules"]
    demo = {"number": 88, "worth": 5, "points": 88, "lives": 9, "every": 9, "land": "", "pick": "", "text": "", "ask": "", "picks": "", "answer": "", "why": ""}
    for k in d["text"]:
        if k in ("question", "reveal", "pick"):
            continue
        keys = {x: demo[x] for x in (form.TEXTS[k][2] or "").split() if x in demo}
        bad += bank.lines(say.fill(d["text"][k], {**say.base, **keys}, f"text.{k}"), f"text.{k}", 60 if k == "briefing" else bank.LINES)
    for g in d["grades"]:
        bad += bank.lines(g["text"], "grades", bank.LINES)
    if d["grades"] and min(g["right"] for g in d["grades"]) > 0:
        bad.append("grades: right 가 0 인 줄이 없습니다. 많이 못 맞힌 사람은 아무 말도 못 봅니다")
    goal = d["text"]["objectives"]
    miss = [why for c, why in (("\3", "노랑(\\u0003) 제목"), ("\7", "초록(\\u0007) 이기는 법"), ("\6", "빨강(\\u0006) 지는 법")) if c not in goal]
    if miss:
        bad.append(f"text.objectives: 색이 빠졌습니다. {', '.join(miss)}")
    if len(d["title"]) > 40 or bank.wide(d["text"]["board"]) > 24:
        bad.append("title 은 40자, text.board 는 한글 12자 안으로 줄이세요")
    del r
    return bad


def dull(d: dict) -> list[str]:
    plain = [k for k in ("intro", "ready", "question", "reveal", "right", "wrong", "win", "lose") if not set("\3\4\6\7") & set(d["text"][k])]
    return [f"text: 색으로 강조하지 않은 글이 있습니다: {', '.join(plain)}"] if plain else []


def tilesets() -> str:
    out = []
    for n in range(8):
        name, walk = scmap._TS_NAMES[n], scmap.tileset_tiles(scmap.Cli("x.scx"), n)
        out.append(f"{n} {name}" + ("" if n in ground.WALLS else ", 건물 벽 없음") + (", brush 못 씀" if n == 2 else ""))
        for k, v in scmap.terrain_types_table(n).items():
            fact = walk.get(v["groups"][0] << 4, (0, 0, 0))
            out.append(f"    {k:22s} {'걷는다' if fact[1] else '못 걷는다'}  높이 {fact[0]}  색 {ground.color(n, k)}")
    return "\n".join(out)


def guide() -> str:
    return "\n".join(["설계 파일이 없습니다. 이 레시피는 정해진 맵도 문제도 없습니다. NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 하나를 쓰고 --design 으로 주세요.", "", "정할 것:"]
                     + [f"  {k:12s} {v[2]}" for k, v in form.SPEC.items() if v[1]] + ["", "모든 칸은 --fields, 바닥은 --tilesets, 유닛 능력치는 --unit 으로 봅니다."])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일(JSON)")
    ap.add_argument("--fields", action="store_true")
    ap.add_argument("--tilesets", action="store_true")
    ap.add_argument("--unit", metavar="이름")
    ap.add_argument("--check", action="store_true", help="맵을 남기지 않고 보기만 한다")
    ap.add_argument("--draft", action="store_true", help="떨어져도 눈으로 볼 맵을 <이름>-draft.scx 로 남긴다")
    ap.add_argument("--unlike", action="append", default=[], metavar="설계.json", help="앞서 만든 설계. 이것과도 닮지 않았는지 본다")
    ap.add_argument("--extra-triggers", help="레시피 트리거에 얹을 트리거 글")
    ap.add_argument("--extra-objects", help="더 놓을 로케이션·유닛 (JSON)")
    args = ap.parse_args(argv)
    try:
        if args.fields or args.tilesets:
            print(form.table() if args.fields else tilesets())
            return 0
        stats = unit_stats()
        if args.unit:
            rows = {k: v for k, v in stats.items() if args.unit.lower() in k.lower()}
            print("\n".join(f"{k}: " + ", ".join(f"{a} {b}" for a, b in v.items() if a not in ("name", "flags", "body")) for k, v in rows.items()) or "그런 유닛이 없습니다")
            return 0
        if not args.design:
            print(guide(), file=sys.stderr)
            return 2
        d = load(args.design)
        groups, look, tell = judge(d, stats, args.unlike, args.design)
        if "형식" in groups or groups["자리"] or groups["규칙"] or groups["유닛"] or groups.get("글"):
            raise Refused(groups)
        with tempfile.TemporaryDirectory() as tmp:
            _, groups["지형"], more, reach = paint(os.path.join(tmp, "survey.scx"), d)
        look += more
        say = rules.Say(d)
        if len(reach) == len(d["boards"]):
            for q in d["questions"]:
                have, need = bank.limit(d, stats, reach, q, say), bank.least(d, stats, reach, q, say)
                if have < need:
                    groups["문제"].append(f"questions[{q['id']}].seconds: {have:.0f}초로는 읽고 걸어갈 수 없습니다. {need:.1f}초 넘게 하세요")
            rival = d["rules"].get("rival")
            if rival and any(rival["early"] < reach[b] * 32 / (bank.pace(rival["unit"], stats) * 23.81) + .3 for b in d["boards"]):
                groups["규칙"].append("rules.rival.early: 답까지 걸어갈 시간이 모자랍니다. 더 일찍 떠나게 하세요")
            span = [bank.limit(d, stats, reach, q, say) for q in d["questions"]]
            tell.append(f"시간: 한 판 {bank.minutes(d, stats, reach, say):.0f}분쯤, 푸는 시간 {min(span):.0f}~{max(span):.0f}초, 답까지 걷는 거리 " + ", ".join(f"{k} {v:.0f}칸" for k, v in reach.items()))
        for x in look:
            print("볼 것:", x)
        for x in tell:
            print("알림:", x)
        extra = open(args.extra_triggers, encoding="utf-8").read() if args.extra_triggers else ""
        more = load(args.extra_objects) if args.extra_objects else None
        if any(groups.values()):
            if args.draft and args.out:
                shown = args.out[:-4] + "-draft.scx"
                build(shown, d, stats, extra, more, draft=True)
                print(f"검사에 떨어졌습니다. 눈으로만 볼 맵: {shown}")
            raise Refused(groups)
        if args.check or not args.out:
            print("모두 통과했습니다")
            return 0
        made = build(args.out, d, stats, extra, more)
        print(f"만들었습니다: {args.out}  (" + ", ".join(f"{k} {v}" for k, v in made.items()) + ")")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {type(e).__name__ + ' ' if isinstance(e, KeyError) else ''}{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
