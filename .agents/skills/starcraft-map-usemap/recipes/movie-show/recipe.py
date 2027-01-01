#!/usr/bin/env python3
"""영상맵: 유닛들이 연기하고 글과 소리로 이야기가 흘러가는 것을 구경하는 맵. 대본(JSON)을 주면 맵이 나온다.

  python3 recipe.py --design 대본.json out.scx     만든다
  python3 recipe.py --design 대본.json             맵을 남기지 않고 검사와 시간표만 본다
  python3 recipe.py --fields | --tilesets | --sounds 말 | --unit 이름
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import wave

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import fix_names  # noqa: E402
import form  # noqa: E402
import ground  # noqa: E402
import scmap  # noqa: E402
import script  # noqa: E402
import show  # noqa: E402
import spawn_spots  # noqa: E402
from scmap import CliError  # noqa: E402

STATS = {"hp": "체력", "shields": "방패", "armor": "방어력", "build_time": "생산 시간", "minerals": "미네랄", "gas": "가스"}


class Refused(ValueError):
    def __init__(self, groups: dict):
        super().__init__("이 대본으로는 만들지 않습니다.\n" + "\n".join(f"[{k}]\n" + "\n".join(f"  - {x}" for x in v) for k, v in groups.items() if v))
        self.groups = groups


_stats: dict = {}


def unit_stats() -> dict:
    if not _stats:
        out = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
        _stats.update({v["name"]: {**v, "id": int(k)} for k, v in json.loads(out.stdout).items()})
    return _stats


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def sound_book() -> dict:
    return load(os.path.join(HERE, "data", "sounds.json"))


# --- 땅 ---

def paint(path: str, d: dict):
    """(맵, 걷는 길, 소품 자리의 잘못)."""
    (w, h), m, stats = d["map"]["size"], d["map"], unit_stats()
    kinds = ground.names(m["tileset"])
    cli = scmap.new_map(path, w, h, m["tileset"], terrain=m["base"] if m["base"] in kinds and m["tileset"] != 2 else kinds[0], melee=False)
    p = ground.Painter(cli, d)
    p.paint()
    spots = script.Show(d, stats)
    keep = []
    for s in d["stages"].values():                                        # 연기하는 데는 비워 둔다
        xs, ys = [v[0] for v in s["marks"].values()], [v[1] for v in s["marks"].values()]
        keep.append((s["box"][0] + min(xs) - 2, s["box"][1] + min(ys) - 2, max(xs) - min(xs) + 4, max(ys) - min(ys) + 4))
    for q in m["props"]:
        x, y = spots.spot(q)
        keep.append((x - 3, y - 2, 6, 5))
    p.decorate(keep)
    grid, blocks, bad = scmap.walk_grid(cli, m["tileset"], 0, 0, w, h), [], []
    bare = ground.Paths(grid)
    for q in m["props"]:
        (x, y), v = spots.spot(q), stats[q["unit"]]
        l, t, r, b = v["body"]
        px, py = int(x * 32), int(y * 32)
        if v["flags"] & 1:
            if not 190 < v["id"] < 200 and "id" not in q:                 # 비콘은 밟고 지나간다. 부술 소품은 부서질 때까지만 막으므로 공연하면서 막는다
                blocks.append((px - l, py - t, px + r, py + b))
        elif not v["flyer"] and not spawn_spots.stands(bare.g, v["body"], px, py):
            bad.append(f"map.props 의 {q['unit']} {q['at']}: 몸이 벽에 닿아 시작할 때 못 놓습니다. 벽에서 떼어 놓으세요")
    return cli, ground.Paths(grid, blocks), bad


# --- 만들기 ---

def named(d: dict) -> dict:
    """유닛 → 게임에 나올 이름. 한 유닛을 여러 배역이 나눠 쓰면 이름을 못 정하니 그대로 둔다."""
    seen = {}
    for c in d["cast"].values():
        seen.setdefault(c["unit"], set()).add(c["name"])
    return {**{u: next(iter(n)) for u, n in seen.items() if len(n) == 1}, **d.get("unit_names", {})}


def tuned(d: dict) -> dict:
    """유닛 → 바꿀 능력치."""
    out = {}
    for c in d["cast"].values():
        for k in ("hp", "armor"):
            if k in c:
                out.setdefault(c["unit"], {})[k] = c[k]
    return out


def place_props(cli, d, act, tmp):
    """그림을 뽑을 때 소품만 먼저 놓는다."""
    w, h = d["map"]["size"]
    path = os.path.join(tmp, "props.objects")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"splash-objects 1\n{w} {h}\n" + "".join(f"unit {int(x * 32)} {int(y * 32)} {unit_stats()[p['unit']]['id']} {act.owner(p) - 1} 100 100 100 0 0 0 -1 nydus\n" for p in d["map"]["props"] for x, y in [act.spot(p)]))
    cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)
    for s in d["sides"]:
        cli.edit("player", "set", cli.path, str(act.slot[s["name"]]), "--color", s["color"])


def build(out: str, d: dict, act: script.Show, cli, tmp: str, extra="", draft=False) -> dict:
    path, stats, n = cli.path, unit_stats(), act.seats
    w, h = d["map"]["size"]
    logic = act.triggers(extra)
    if len(act.where) > 254:
        raise ValueError(f"로케이션이 {len(act.where)}개라 게임의 한도(254)를 넘습니다. 자리나 무대를 줄이세요")
    cli.set_map_name(("[쓰지 마세요] " if draft else "") + d["title"], d["description"].replace("\n", "\r\n"))
    for p in range(1, 9):
        cli.edit("player", "set", path, str(p), "--race", "terran", "--slot", "open" if p <= n else "computer", "--force", "1" if p <= n else "2")
    left = [c for c in script.TINTS if c not in [s["color"] for s in d["sides"]]]      # 여덟 자리의 색이 하나도 안 겹치게
    for p in range(1, n + 1):
        cli.edit("player", "set", path, str(p), "--color", left[p - 1])
    for s in d["sides"]:
        groups = [stats[c["unit"]]["staredit_group"] for c in d["cast"].values() if c["side"] == s["name"]]
        race = max(("terran", 2), ("zerg", 1), ("protoss", 4), key=lambda r: sum(bool(g & r[1]) for g in groups))[0]
        cli.edit("player", "set", path, str(act.slot[s["name"]]), "--color", s["color"], "--race", race)
    for i, name in enumerate((d["crowd"], "배우"), 1):                     # 배우들은 처음부터 동맹이다. 싸울 때만 트리거가 적으로 바꾼다
        cli.edit("force", "set", path, str(i), "--name", name, "--random-allies", "on", "--allied-victory", "on", "--shared-vision", "on", "--randomize-start", "off")
    bx, by = d["map"]["black"]
    fixed = [("Start Location", bx, by, p, 0) for p in range(1, 9)]
    fixed += [(p["unit"], *act.spot(p), act.owner(p), 16 if act.owner(p) == 12 and "id" not in p else 0) for p in d["map"]["props"]]
    b = act.begin
    if b["how"] == "host":
        fixed.append((b["button_unit"], *act.point(f"{b['stage']}/{b['button']}"), 12, 16))
        fixed += [(b["seats"]["unit"], *act.point(f"{b['stage']}/{k}"), i, 0) for i, k in enumerate(b.get("seats", {"at": []})["at"], 1)]
    fixed = [(u, int(x * 32), int(y * 32), o, f) for u, x, y, o, f in fixed]
    where = {k: [max(0, int(x * 32)), max(0, int(y * 32)), min(w * 32, int((x + a) * 32)), min(h * 32, int((y + c) * 32))] for k, (x, y, a, c) in act.where.items()}
    paste = os.path.join(tmp, "all.objects")
    with open(paste, "w", encoding="utf-8") as f:
        f.write(f"splash-objects 1\n{w} {h}\n" + "".join(f"unit {x} {y} {stats[u]['id']} {o - 1} 100 100 100 0 0 {flag} -1 nydus\n" for u, x, y, o, flag in fixed)
                + "".join(f"location {x0} {y0} {x1} {y1} 0 {k}\n" for k, (x0, y0, x1, y1) in where.items()))
    cli.edit("object", "paste", path, "0", "0", paste, "--install", cli.install)
    change, label = tuned(d), named(d)
    for unit in sorted(set(change) | set(label)):
        full = {**{k: stats[unit][k] for k in STATS}, **change.get(unit, {})}
        cli.edit("unitdef", "set", path, unit, "--default", "off", *[v for k, x in full.items() for v in ("--" + k.replace("_", "-"), str(x))], *(["--name", label[unit]] if unit in label else []))
    cli.edit("unitdef", "sync-weapons", path, cli.install)
    for i, file in enumerate(d.get("own_sounds", {}).values(), 1):
        cli.edit("sound", "add", path, os.path.expanduser(file), "--map-path", f"staredit\\wav\\own{i}.wav")
    if b["how"] == "host":
        host_buttons(cli, b["unit"])
    cli.apply_triggers(logic)
    cli.apply_briefing(act.briefing())
    fix_names.apply(path)
    if not cli.roundtrip():
        raise CliError("다시 저장했더니 CHK 가 달라졌습니다")
    for line in spawn_spots.nudge(path):
        print("자리를 옮겼습니다:", line)
    wrong = reread(cli, label, fixed, act)
    if wrong and not draft:
        raise CliError("저장한 맵이 대본과 다릅니다:\n  - " + "\n  - ".join(wrong[:20]))
    os.replace(path, out)
    return {**act.size, "트리거": len(re.findall(r"^Trigger", logic, re.M)), "로케이션": len(where), "글": len({x[2] for x in act.texts}), "구경꾼 자리": n}


def host_buttons(cli, unit):
    """방장 유닛이 쓸 일 없는 기술과 버튼을 닫는다."""
    for t in range(44):
        cli.edit("tech", "set", cli.path, str(t), "--available", "none", "--researched", "none", "--uses-default", "none")


def boxes(cli) -> dict:
    return {n.strip(): tuple(map(int, b)) for *b, n in re.findall(r"\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\S+\s+(.+)", cli.run("location", "list", cli.path))}


def replay(cli, d: dict, act: script.Show, present=None, each=None) -> show.World:
    """저장된 맵을 열어 처음부터 끝까지 돌린다."""
    w = show.World(cli.trigger_text(), boxes(cli), act.people, [f"Player {n}" for n in sorted(act.slot.values())], d["crowd"], act.speed, present)
    for u in cli.units():
        who = f"Player {u['owner']}"
        if u["type"] != scmap.START_LOCATION and (who not in act.people or who in w.present):
            w.add(who, u["type_name"], u["x"], u["y"])
    b = act.begin

    def go(w):
        if b["how"] == "host" and w.frame == 250:                          # 10초쯤 뒤에 방장이 비콘으로 걸어간다
            for u in w.find(w.present, b["unit"], "Anywhere"):
                u[4] = w.mid(f"{b['stage']}/{b['button']}")
        if each:
            each(w)
    return w.play(each=go)


def reread(cli, label, fixed, act) -> list[str]:
    """저장한 맵의 유닛과 이름이 대본과 같은지, 처음부터 끝까지 돌려서 장면 차례와 시간이 같은지 본다."""
    bad, d = [], act.d
    for unit, name in label.items():
        rows = dict(re.findall(r"^\s*(\S[^:\n]*?)\s*: (.*)$", cli.run("unitdef", "get", cli.path, unit), re.M))
        if rows.get("표시 이름", "").rpartition(" [")[0] != name or rows.get("기본값") != "아니오":
            bad.append(f"{unit} 의 이름: 대본은 {name}, 맵은 {rows.get('표시 이름')}")
    put = [(u["type_name"], u["x"], u["y"], u["owner"]) for u in cli.units()]
    bad += [f"놓은 유닛이 다릅니다: {u} ({x}, {y}) P{o}" for u, x, y, o, _f in fixed if (u, x, y, o) not in put]
    last = act.people[-1]
    for seats, leaver, when in ((act.people, None, 0), ([last], None, 0), (act.people, act.people[0], 100), (act.people, act.people[0], 2500)):
        gone = lambda w: w.leave(leaver) if leaver and w.frame == when and leaver not in w.ended else None
        bad += faults_of(replay(cli, d, act, list(seats), gone), act, list(seats), leaver)
    return list(dict.fromkeys(bad))


def faults_of(w: show.World, act, seats, leaver=None) -> list[str]:
    who = f"{'다 함께' if len(seats) > 1 else seats[0] + ' 혼자'} 볼 때" + (f"({leaver} 이 나감)" if leaver else "")
    bad = [f"{who} {p} 이 끝까지 못 봅니다: {w.ended.get(p, '멈춤')}" for p in seats if p != leaver and w.ended.get(p) != "Victory"]
    eye = next(p for p in seats if p != leaver)
    want = [f"장면 {r['id']}" for r in act.rows[:-1]] + ["끝"]
    have = [n for _f, p, n in w.scenes if p == eye]
    if have != want:
        bad.append(f"{who} 장면 차례가 다릅니다: {have}")
    if w.clash:
        bad.append(f"{who} 기다림이 {w.clash}번 겹쳐 박자가 밀립니다")
    if w.ignored:
        bad.append(f"{who} 게임이 무시하는 자리에 값을 적습니다: {w.ignored[:3]}")
    lost = [x for x in w.stuck if not (x[1].startswith("Kill") and act.d and any("fight" in s for sc in act.d["scenes"] for s in sc["steps"]))]
    if lost:
        bad.append(f"{who} 없는 유닛에게 시킵니다: {lost[:3]}")
    return bad


# --- 판정 ---

def check_sounds(d: dict) -> list[str]:
    book = sound_book()
    known = {x.lower() for v in book["유닛 목소리"].values() for x in v} | {x.lower() for x in book["그 밖"]}
    ask = {k: v for k, v in d["sounds"].items() if v.lower() not in known}
    has = lambda v: "있음" in subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), v], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        return [f"sounds.{k}: {v} 이 설치본에 없습니다. --sounds 말 로 있는 것을 찾으세요" for (k, v), ok in zip(ask.items(), ex.map(has, ask.values())) if not ok]


def lengths(d: dict) -> list[str]:
    bad, d["_ms"] = [], {}
    for k, v in d.get("own_sounds", {}).items():
        try:
            with wave.open(os.path.expanduser(v)) as f:
                d["_ms"][k] = int(f.getnframes() / f.getframerate() * 1000)
        except (wave.Error, EOFError, OSError) as e:
            bad.append(f"own_sounds.{k}: 게임이 읽는 WAV 가 아닙니다({e})")
    return bad


def moves(d):
    return [next((k for k in s if k in script.STEPS and not (k == "wait" and "move" in s)), "?") for sc in d["scenes"] for s in sc["steps"]]


def lines(d):
    out = [re.sub(r"\W", "", str(s.get("text") or s.get("tell") or s.get("title") or "".join(x[0] for x in s.get("grow", [])))) for sc in d["scenes"] for s in sc["steps"]]
    return {x for x in out if len(x) > 5}


def likeness(d: dict, other: dict, name: str) -> list[str]:
    """예시나 앞서 만든 영상과 닮았는가. 글, 일어나는 일의 차례, 땅."""
    bad, mine, theirs = [], lines(d), lines(other)
    same = len(mine & theirs)
    if same * 5 > len(mine):
        bad.append(f"{name} 과 대사 {same}개가 같습니다({len(mine)}개 가운데). 이야기를 새로 쓰세요")
    a, b = moves(d), moves(other)
    grams = lambda m: {tuple(m[i:i + 6]) for i in range(len(m) - 5) if len(set(m[i:i + 6])) > 2}
    ga, gb = grams(a), grams(b)
    if ga and len(ga & gb) > .5 * len(ga):
        bad.append(f"{name} 과 일어나는 일의 차례가 거의 같습니다. 글만 바꾸지 말고 장면을 새로 짜세요")
    pa, pb = [json.dumps(x, sort_keys=True) for x in d["map"]["paint"]], [json.dumps(x, sort_keys=True) for x in other["map"]["paint"]]
    if pa and sum(x in pb for x in pa) * 2 > len(pa):
        bad.append(f"{name} 과 땅이 거의 같습니다. 무대를 새로 그리세요")
    return bad


def judge(d: dict, others=(), me="", tmp=".", close=False, quick=False):
    """(고칠 것 묶음, 볼 것, 공연, 맵)."""
    stats = unit_stats()
    bad = form.faults(d, stats)
    if bad:
        return {"형식": bad}, [], None, None
    groups = {"소리": lengths(d) + check_sounds(d)}
    if quick:                                                              # 땅을 안 그리고 대본만. 걷는 길은 곧은 줄로 어림한다
        cli, paths, groups["땅"] = None, None, []
    else:
        cli, paths, groups["땅"] = paint(os.path.join(tmp, os.path.basename(tmp) + ".scx"), d)      # CLI 가 파일 이름으로 임시 자리를 잡아 서로 부딪치지 않게 한다
    act = script.Show(d, stats, paths).run()
    groups["대본"] = act.bad
    real = act.now / 60
    if not .8 * d["minutes"] <= real <= 1.2 * d["minutes"]:
        groups["길이"] = [f"minutes: {d['minutes']}분이라고 했는데 재 보니 {real:.1f}분입니다. 장면을 더하거나 덜거나 minutes 를 고치세요"]
    groups["닮음"] = []
    folder = os.path.join(HERE, "examples")
    for p in [] if close else [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".json")] + list(others):
        if os.path.realpath(p) != os.path.realpath(me or "."):
            groups["닮음"] += likeness(d, load(p), os.path.basename(p))
    return groups, act.look, act, cli


def timetable(act: script.Show) -> str:
    clock = lambda s: f"{int(s // 60)}:{s % 60:04.1f}"
    out = ["장면                 무대              시작    끝      길이   글  화면"]
    pad = lambda t, n: t + " " * max(1, n - script.wide(t))
    for r in act.rows:
        out.append(pad(r["id"], 21) + pad(r["stage"], 18) + f"{clock(r['begin']):>6s} {clock(r['end']):>6s} {r['end'] - r['begin']:6.1f}초 {r['texts']:3d} {r['cuts']:4d}")
    return "\n".join(out + [f"모두 {clock(act.now)}, 글 {len(act.texts)}개, 화면 바꾸기 {len(act.cams)}번"])


def stills(cli, d, act, folder, every=False):
    """장면마다 한 장(every 면 말마다)씩, 그때 선 배우까지 놓고 화면만큼 그린다. 게임 화면이 아니라 구도를 보는 그림이다."""
    os.makedirs(folder, exist_ok=True)
    tool = os.path.join(HERE, *[".."] * 5, "tools", "mapgen", "preview.py")
    picks, stats = [], unit_stats()
    for row in act.rows:
        here = [s for s in act.stills if s["scene"] == row["id"] and row["begin"] <= s["at"] <= row["end"]]
        picks += here if every else here[len(here) * 2 // 3:][:1]
    w, h = d["map"]["size"]

    def draw(job):
        i, s = job
        name = os.path.join(folder, f"{i:02d} {re.sub(r'[^0-9A-Za-z가-힣]+', '_', s['scene'])}")
        rows = []
        for unit, owner, x, y, n in s["units"]:
            l, t, r, b = stats[unit]["body"]
            for k in range(n):                                             # 떼는 가운데에서 바깥으로 벌려 세운다
                side = 1
                while side * side <= k:
                    side += 1
                wide = max(1, round(n ** .5))
                rows.append((unit, owner, int(x * 32 + (k % wide - (wide - 1) / 2) * (l + r + 8)), int(y * 32 + (k // wide - (n / wide - 1) / 2) * (t + b + 8))))
        with open(name + ".objects", "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{w} {h}\n" + "".join(f"unit {min(w * 32 - 1, max(0, x))} {min(h * 32 - 1, max(0, y))} {stats[u]['id']} {o - 1} 100 100 100 0 0 0 -1 nydus\n" for u, o, x, y in rows))
        cli.run("object", "paste", cli.path, "0", "0", name + ".objects", "--install", cli.install, "-o", name + ".scx")
        x, y = int(s["view"][0] - 10), int(s["view"][1] - 6)
        subprocess.run([sys.executable, tool, name + ".scx", name + ".png", "--tiles", str(max(0, x)), str(max(0, y)), "20", "12", "--scale", "1", "--install", cli.install], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        os.unlink(name + ".objects")
        os.unlink(name + ".scx")
        return f"{os.path.basename(name)}.png  {s['at']:.0f}초  " + s["text"].replace("\n", " / ").translate({i: None for i in range(32)})
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        print("\n".join(ex.map(draw, enumerate(picks, 1))))


def tilesets() -> str:
    out = []
    for n in range(8):
        walk = scmap.tileset_tiles(scmap.Cli("x.scx"), n)
        out.append(f"{n} {scmap._TS_NAMES[n]}" + ("" if n in ground.WALLS else ", 건물 벽 없음") + (", brush 못 씀" if n == 2 else ""))
        for k, v in scmap.terrain_types_table(n).items():
            fact = walk.get(v["groups"][0] << 4, (0, 0, 0))
            out.append(f"    {k:22s} {'걷는다' if fact[1] else '못 걷는다'}  높이 {fact[0]}")
    return "\n".join(out)


def guide() -> str:
    return "\n".join(["대본이 없습니다. 이 레시피에는 정해진 이야기가 없습니다. NOTES.md 의 '새 영상을 쓰는 순서' 를 따라 JSON 하나를 쓰고 --design 으로 주세요.", "", form.table()])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="대본(JSON)")
    ap.add_argument("--fields", action="store_true", help="대본의 모든 칸")
    ap.add_argument("--tilesets", action="store_true", help="바닥 이름")
    ap.add_argument("--sounds", metavar="말", nargs="?", const="", help="스타에 있는 소리를 찾는다(예: Marine, Misc). 말을 안 주면 모두")
    ap.add_argument("--unit", metavar="이름", help="유닛을 찾는다")
    ap.add_argument("--quick", action="store_true", help="땅을 안 그리고 대본과 시간표만 바로 본다. 대본을 고치는 동안 쓴다")
    ap.add_argument("--stills", metavar="폴더", help="장면마다 배우를 세운 그림을 한 장씩 뽑는다. 구도를 눈으로 본다")
    ap.add_argument("--stills-all", action="store_true", help="--stills 를 말마다 한 장씩")
    ap.add_argument("--draft", action="store_true", help="떨어져도 눈으로 볼 맵을 <이름>-draft.scx 로 남긴다")
    ap.add_argument("--unlike", action="append", default=[], metavar="대본.json", help="앞서 만든 대본. 이것과도 닮지 않았는지 본다")
    ap.add_argument("--close", action="store_true", help="사용자가 일부러 비슷하게 해 달라고 했을 때. 닮음을 안 본다")
    ap.add_argument("--extra-triggers", help="뒤에 얹을 트리거 글")
    a = ap.parse_args(argv)
    try:
        if a.fields or a.tilesets:
            print(form.table() if a.fields else tilesets())
            return 0
        if a.sounds is not None:
            book = sound_book()
            rows = [x for k, v in [*book["유닛 목소리"].items(), ("", book["그 밖"])] for x in v if a.sounds.lower() in (k + x).lower()]
            print("\n".join(rows) or "그런 소리가 없습니다")
            return 0
        if a.unit:
            print("\n".join(f"{k}: 체력 {v['hp']}, 방패 {v['shields']}, {'난다' if v['flyer'] else '건물' if v['flags'] & 1 else '걷는다'}, 몸 {v['body']}" for k, v in unit_stats().items() if a.unit.lower() in k.lower()) or "그런 유닛이 없습니다")
            return 0
        if not a.design:
            print(guide(), file=sys.stderr)
            return 2
        if a.out and not a.out.lower().endswith(".scx"):
            raise ValueError("출력은 .scx 여야 합니다")
        d = load(a.design)
        with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(a.out)) if a.out else None) as tmp:
            groups, look, act, cli = judge(d, a.unlike, a.design, tmp, a.close, a.quick)
            for x in look:
                print("볼 것:", x)
            if act:
                print(timetable(act))
            if a.stills and cli:
                place_props(cli, d, act, tmp)
                stills(cli, d, act, a.stills, a.stills_all)
                cli = None
            extra = open(a.extra_triggers, encoding="utf-8").read() if a.extra_triggers else ""
            if any(groups.values()):
                if a.draft and a.out and cli:
                    shown = a.out[:-4] + "-draft.scx"
                    build(shown, d, act, cli, tmp, extra, draft=True)
                    print(f"검사에 떨어졌습니다. 눈으로만 볼 맵: {shown}")
                raise Refused(groups)
            if a.out and cli:
                made = build(a.out, d, act, cli, tmp, extra)
                print(f"만들었습니다: {a.out}  (" + ", ".join(f"{k} {v}" for k, v in made.items()) + ")")
            else:
                print("대본은 통과했습니다. 땅은 아직 안 봤습니다" if a.quick else "모두 통과했습니다")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {type(e).__name__ + ' ' if isinstance(e, KeyError) else ''}{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
