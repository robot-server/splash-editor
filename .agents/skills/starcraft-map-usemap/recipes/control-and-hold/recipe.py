"""설계 파일을 받아 컨트롤 판과 디펜스 판을 번갈아 하는 협동 유즈맵을 만든다.

    python3 recipe.py --design 설계.json --terrain-only 땅.scx      # 구도와 지형만 빨리 본다
    python3 recipe.py --design 설계.json --tune 맞춘설계.json        # 적의 수를 사람 수마다 맞춘다
    python3 recipe.py --design 설계.json --check                    # 맵 없이 재기만 한다
    python3 recipe.py --design 설계.json out.scx                    # 다 재고, 통과하면 만든다

정해진 맵은 없다. 설계가 최소 품질에 못 미치면 까닭을 모두 알려 주고 맵을 내보내지 않는다.
SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계하는 법은 NOTES.md.
"""
import argparse
import glob
import json
import os
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import fix_names       # noqa: E402
import ground          # noqa: E402
import quality         # noqa: E402
import scmap           # noqa: E402
import spawn_spots     # noqa: E402
from flow import Flow, presets                                    # noqa: E402
from plan import FIGHTERS, REFUSED, STEPS, Plan, Refused, plain, read, similar       # noqa: E402

os.environ.setdefault("SPLASH_SEED", "7")     # CLI 가 지형 그림을 고르는 난수. 고정해야 잰 땅과 만든 땅이 같다
SAME_ROUNDS, SAME_LAND = .25, .8          # 예시와 이보다 많이 겹치면 거절한다


def unit_table():
    out = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise Refused("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


def swap(raw, pairs):
    """--unit 벌처=골리앗. 설계 어디에 나오든 함께 바꾼다."""
    names = dict(p.split("=", 1) for p in pairs)
    change = lambda group: {names.get(u, u): n for u, n in group.items()}
    for r in [*raw["rounds"], raw["final"]]:
        r["mine"], r["foes"] = [change(kit) for kit in r["mine"]], change(r["foes"])
        r.pop("share", None)
    raw["units"] = {u: row for u, row in raw.get("units", {}).items() if u not in names}
    raw["faster"] = list(dict.fromkeys(names.get(u, u) for u in raw.get("faster", []) if FIGHTERS.get(names.get(u, u), {}).get("up")))
    return raw


def copies(plan, path):
    """예시를 베낀 설계를 거른다."""
    bad = []
    for other in sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))):
        if path and os.path.realpath(path) == os.path.realpath(other):
            continue
        raw, name = read(other), os.path.basename(other)
        if "rounds" not in raw or raw == plan.raw:
            continue
        rounds, words = similar(plan, raw)
        if rounds > SAME_ROUNDS:
            bad.append(f"rounds: {name} 과 같은 대진이 {rounds:.0%} 입니다({SAME_ROUNDS:.0%} 까지입니다). 새로 짜세요")
        if words:
            bad.append(f"text/tip: {name} 과 똑같은 글이 {len(words)}개입니다: {words[0][:30]}")
        land = ground.alike(plan, raw)
        if land > SAME_LAND:
            bad.append(f"hold: {name} 의 디펜스 판과 모양이 {land:.0%} 겹칩니다(뒤집거나 돌린 것도 셉니다). 새로 그리세요")
    return bad


# --- CHK ---

def sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        size = struct.unpack_from("<i", blob, at + 4)[0]
        out.append([blob[at:at + 4].decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def known(plan):
    """(열어 둘 기술, 켜 둘 업그레이드)."""
    techs = {t for r in plan.rounds for kit in r["mine"] for u in kit for t in FIGHTERS[u].get("tech", [])}
    ups = {n for u in plan.raw.get("faster", []) for n in FIGHTERS[u]["up"]}
    return techs, ups


def fill(plan, table):
    """능력치, 생산, 업그레이드, 기술, 유닛 배치를 적는다."""
    unix = table["UNIx"]
    for u in plan.used:
        fact, given = FIGHTERS[u], plan.raw.get("units", {}).get(u, {})
        for unit in dict.fromkeys([fact["unit"], fact.get("dig", fact["unit"])]):
            n = plan.ids[unit]
            s = plan.stats[str(n)]
            unix[n] = 0
            struct.pack_into("<I", unix, 228 + n * 4, given.get("hp", s["hp"]) * 256)
            struct.pack_into("<H", unix, 228 * 5 + n * 2, given.get("shields", s["shields"]))
            unix[228 * 7 + n] = given.get("armor", s["armor"])
            for at, key in ((8, "build_time"), (10, "minerals"), (12, "gas")):
                struct.pack_into("<H", unix, 228 * at + n * 2, s[key])
        for gun, damage in plan.guns(u).items():
            if damage is not None:
                struct.pack_into("<H", unix, 228 * 16 + gun * 2, damage)
    # 짓고 뽑는 것은 없다. 업그레이드 건물도 없으니 단계만 정해 두고 버튼은 없다. 트리거의 Create Unit 은 이 표를 안 본다
    techs, ups = known(plan)
    puni, pupx, ptex = table["PUNI"], table["PUPx"], table["PTEx"]
    puni[228 * 12:228 * 13], puni[228 * 13:] = bytes(228), b"\1" * (228 * 12)
    for i in range(61):
        pupx[61 * 24 + i] = pupx[61 * 25 + i] = int(i in ups)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    for i in range(44):
        ptex[44 * 24 + i] = ptex[44 * 25 + i] = int(i in techs)
    ptex[44 * 26:] = b"\1" * (44 * 12)


def unit_rows(plan, more):
    """시작 위치와 판을 밝히는 유닛. 사람 유닛은 라운드마다 트리거가 만든다."""
    rows = []
    for owner in [*range(1, plan.people + 1), 7, 8]:       # 시작 위치는 컨트롤 판 사람 자리에 겹쳐 둔다. 처음 화면이 여기서 열린다
        x, y = plan.raw["field"]["mine"]
        rows.append((214, x * 32, y * 32, owner))
    for p in ground.places(plan).values():
        l, t, r, b = p.box
        nx, ny = max(1, round((r - l) / 11)), max(1, round((b - t) / 11))
        rows += [(101, (l + (r - l) * (i + .5) / nx) * 32, (t + (b - t) * (j + .5) / ny) * 32, 7) for i in range(nx) for j in range(ny)]
    for name, x, y, owner in more.get("units", []):
        if name not in plan.ids:
            raise Refused(f"추가 배치: 모르는 유닛입니다: {name}")
        rows.append((plan.ids[name], x * 32, y * 32, owner))
    return b"".join(struct.pack("<IHHHHHHBBBBIHHII", n, int(x), int(y), unit, 0, 0, 3 if unit in (101, 214) else 7, owner - 1, 100, 100, 100, 0, 0, 0, 0, 0)
                    for n, (unit, x, y, owner) in enumerate(rows, 1))


def read_back(plan, cli):
    """저장된 맵을 다시 읽어 능력치, 업, 기술, 나오는 유닛 수를 설계와 견준다."""
    chk, bad = cli.path + ".back.chk", []
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            table = {n: bytes(b) for n, b in sections(f.read())}
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
    unix = table["UNIx"]
    for u in plan.used:
        s, n = plan.specs[u], plan.ids[plan.specs[u]["unit"]]
        real = {"hp": struct.unpack_from("<I", unix, 228 + n * 4)[0] / 256, "shields": struct.unpack_from("<H", unix, 228 * 5 + n * 2)[0], "armor": unix[228 * 7 + n]}
        bad += [f"units.{u}.{k}: 설계 {s[k]}, 맵 {v}" for k, v in real.items() if v != s[k]]
        if unix[n]:
            bad.append(f"units.{u}: 기본값이 켜져 있어 이름과 능력치가 게임에 안 나옵니다")
        body = plan.body(FIGHTERS[u].get("gun", plan.specs[u]["unit"]))
        for kind in ("ground", "air"):
            if plan.specs[u][kind]:
                got = struct.unpack_from("<H", unix, 228 * 16 + body[f"{kind}_weapon"] * 2)[0]
                if got != plan.specs[u][kind][0]:
                    bad.append(f"units.{u} 의 {kind} 피해: 설계 {plan.specs[u][kind][0]}, 맵 {got}")
    techs, ups = known(plan)
    if {i for i in range(44) if table["PTEx"][44 * 25 + i]} != techs or {i for i in range(61) if table["PUPx"][61 * 25 + i]} != ups:
        bad.append("기술이나 업그레이드가 설계와 다릅니다")
    for (kind, v), slot in presets(plan).items():            # 트리거의 M 번은 M-1 자리를 읽는다. 체력, 방패, 마나 순서
        row = table["UPRP"][(slot - 1) * 20:slot * 20]
        real = tuple(row[at] if row[2] & bit else None for at, bit in ((5, 2), (6, 4), (7, 8)))
        if real != ((v, v, None) if kind == "hp" else (100, 100, v)):
            bad.append(f"프리셋 {slot}번: 설계 {kind} {v}%, 맵 (체력, 방패, 마나) {real}")
    slots, said = {v: k for k, v in presets(plan).items()}, cli.trigger_text()
    made = {}
    for block in said.split(scmap.TRIGGER_SEP.strip()):
        n = re.search(r'Deaths\("Player 8", "Data Disc", Exactly, (\d+)\)', block)
        h = re.search(r'Deaths\("Player 8", "Young Chrysalis", Exactly, (\d+)\)', block)
        for props, unit, count, slot in re.findall(r'Create Unit( with Properties)?\("Player 8", "([^"]+)", (\d+), "[^"]+"(?:, (\d+))?\)', block):
            if n and h:
                made.setdefault((int(n[1]), int(h[1])), set()).add((unit, int(count), slots[int(slot)][1] if props else 100))
    for i, r in enumerate(plan.rounds, 1):
        for h in range(1, plan.people + 1):
            want = {(plan.specs[u]["unit"], c, hp) for u, c, hp in plan.crowd(r, h)}
            if made.get((i, h)) != want:
                bad.append(f"{i}라운드 {h}명의 적: 설계 {sorted(want)}, 맵 {sorted(made.get((i, h), []))}")
    if bad:
        raise Refused(["저장한 맵이 설계와 다릅니다. " + b for b in bad])


def build(plan, out, path=None, extra="", more=None, tell=print, draft=False, terrain_only=False, measure=True):
    """맵을 만든다. 품질이 모자라면 Refused 를 내고 아무것도 남기지 않는다."""
    more, work, chk = more or {}, os.path.abspath(out) + ".making.scx", os.path.abspath(out) + ".making.chk"
    try:
        cli, grid = ground.draw(plan, work)
        lands, bad = ground.survey(plan, grid)
        if terrain_only:
            os.replace(work, out)
            tell(f"지형만 그렸습니다(놀 수 없는 맵): {out}")
            if bad:
                raise Refused(bad)
            return None
        bad += copies(plan, path)
        found = None
        if not bad and measure:
            if any("share" not in r for r in plan.rounds):
                tell("share 가 없는 라운드가 있어 적을 사람 수에 비례해 넣습니다. --tune 을 먼저 돌리는 것이 좋습니다.")
            tell("싸움을 모의로 돌려 봅니다(30초~1분).")
            found = quality.measure(plan, lands)
            for h, row in quality.tally(plan, found).items():
                tell(f"  {h}명: 끝까지 깨는 비율 컨트롤 {row['good']:.0%}, 어택땅 {row['plain']:.1%}, 한 판 {row['minutes']:.0f}분")
            bad = quality.judge(plan, found)
        if bad and not draft:
            raise Refused(bad)
        t = plan.text
        cli.set_map_name(t["title"], t["description"])
        scmap.setup_usemap_players(cli, plan.people, [7, 8], "terran", "zerg")
        for n, name in enumerate(t["forces"], 1):
            cli.edit("force", "set", work, str(n), "--name", name, "--random-allies", "off")
        cli.edit("player", "set", work, "8", "--force", "3")
        cli.edit("unitdef", "sync-weapons", work, cli.install)     # 바꿀 피해는 이 뒤에 적는다
        for u in plan.used:
            for unit in dict.fromkeys([plan.specs[u]["unit"], FIGHTERS[u].get("dig", plan.specs[u]["unit"])]):
                cli.edit("unitdef", "set", work, unit, "--name", plan.name(u))
        for (kind, v), slot in presets(plan).items():         # 트리거의 번호는 1부터, preset set 의 자리는 0부터다
            cli.edit("preset", "set", work, str(slot - 1), *(("--hp", str(v), "--shield", str(v)) if kind == "hp" else ("--hp", "100", "--shield", "100", "--energy", "100")))
        boxes = ground.locations(plan) | {k: (x - w / 2, y - h / 2, x + w / 2, y + h / 2) for k, (x, y, w, h) in more.get("locations", {}).items()}
        ground.paste(cli, plan, ["location " + " ".join(str(round(v * 32)) for v in box) + f" 0 {name}" for name, box in boxes.items()])
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            parts = sections(f.read())
        table = {n: b for n, b in parts}
        fill(plan, table)
        table["UNIT"][:] = unit_rows(plan, more)
        with open(chk, "wb") as f:
            for name, body in parts:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        flow = Flow(plan, extra)
        cli.apply_triggers(flow.text())
        cli.apply_briefing(flow.briefing())
        fix_names.apply(work)
        spawn_spots.nudge(work)
        read_back(plan, cli)
        if bad:
            out = os.path.splitext(out)[0] + "-거절됨-쓰지마세요.scx"
            os.replace(work, out)
            tell(f"눈으로 볼 거절본을 남겼습니다: {out}")
            raise Refused(bad)
        os.replace(work, out)
        return found
    finally:
        for p in (work, chk):
            if os.path.exists(p):
                os.unlink(p)


def survey_only(plan):
    """맵을 남기지 않고 땅만 얻는다."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        _cli, grid = ground.draw(plan, os.path.join(d, "land.scx"))
    lands, bad = ground.survey(plan, grid)
    if bad:
        raise Refused(bad)
    return lands


def write(raw, path):
    """라운드 하나를 한 줄에 적어 읽기 쉽게 남긴다."""
    text = json.dumps({k: v for k, v in raw.items() if k != "rounds"}, ensure_ascii=False, indent=2)
    rows = ",\n".join("    " + json.dumps(r, ensure_ascii=False) for r in raw["rounds"])
    with open(path, "w", encoding="utf-8") as f:
        f.write(text[:-2] + ',\n  "rounds": [\n' + rows + "\n  ]\n}\n")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON")
    p.add_argument("--terrain-only", metavar="땅.scx", help="땅만 그려 본다")
    p.add_argument("--tune", metavar="새설계.json", help="적의 수를 사람 수마다 맞춰 새 설계로 적는다")
    p.add_argument("--check", action="store_true", help="맵 없이 난이도만 잰다")
    p.add_argument("--round", type=int, action="append", help="--check 와 --tune 에서 이 라운드만(1부터, 마지막 라운드는 끝 번호)")
    p.add_argument("--unit", action="append", default=[], metavar="벌처=골리앗", help="유닛을 통째로 바꾼다. --tune 과 함께 쓴다")
    p.add_argument("--extra-triggers", help="맨 뒤에 붙일 트리거 글")
    p.add_argument("--extra-objects", help="더할 로케이션과 유닛 JSON")
    p.add_argument("--draft", action="store_true", help="거절돼도 볼 수 있게 이름에 거절됨을 적은 맵을 남긴다")
    p.add_argument("--list-units", action="store_true", help="쓸 수 있는 유닛")
    a = p.parse_args()
    stats = unit_table()
    if a.list_units:
        for u, fact in FIGHTERS.items():
            row = next(r for r in stats.values() if r["name"] == fact["unit"])
            side = "우리만" if not fact.get("foe", True) else "적만" if not fact.get("mine", True) else "양쪽"
            print(f"{u}: {fact['unit']}, {side}, 체력 {row['hp']}+{row['shields']} 방어 {row['armor']}, 속도 {fact['speed']}" + (f"→{fact['fast']}(faster)" if "fast" in fact else ""))
        print("쓸 수 없는 것: " + ", ".join(f"{u}({why})" for u, why in REFUSED.items()))
        return
    if not a.design:
        raise Refused(STEPS)
    raw = read(a.design)
    plan = Plan(swap(raw, a.unit) if a.unit else raw, stats)
    only = [n - 1 for n in a.round] if a.round else None
    if a.terrain_only:
        build(plan, a.terrain_only, terrain_only=True)
    elif a.tune:
        print("적의 수를 맞춥니다(1~3분. 컴퓨터가 바쁘면 더 걸립니다).", flush=True)
        for i, share in quality.tune(plan, survey_only(plan), lambda s: print(s, flush=True), only).items():
            row = plan.raw["final"] if i == len(plan.rounds) - 1 else plan.raw["rounds"][i]
            quality.settle(row, share)
        write(plan.raw, a.tune)
        print(f"맞춘 설계: {a.tune}")
    elif a.check:
        found = quality.measure(plan, survey_only(plan), only=only)
        print(quality.table(plan, found))
        if not only:
            for h, row in quality.tally(plan, found).items():
                print(f"{h}명: 끝까지 깨는 비율 컨트롤 {row['good']:.0%}, 어택땅 {row['plain']:.1%}, 한 판 {row['minutes']:.0f}분")
            bad = quality.judge(plan, found) + copies(plan, a.design)
            if bad:
                raise Refused(bad)
            print("기준을 모두 넘었습니다.")
    else:
        if not a.out or not a.out.lower().endswith(".scx"):
            raise Refused("만들 맵의 경로를 .scx 로 적어 주세요")
        extra = ""
        if a.extra_triggers:
            with open(a.extra_triggers, encoding="utf-8") as f:
                extra = f.read()
        build(plan, a.out, a.design, extra, read(a.extra_objects) if a.extra_objects else None, draft=a.draft)
        print(f"{len(plan.rounds)}라운드, {plan.people}명까지: {a.out}")


if __name__ == "__main__":
    try:
        main()
    except (Refused, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
