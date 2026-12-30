"""트리거로 만든 유닛이 벽에 걸려 안 나오는 자리를 찾는다: python3 spawn_spots.py 맵.scx ...   (SC_INSTALL 필요)

`Create Unit` 은 로케이션 한가운데에 유닛을 세운다. 가운데에 다른 유닛이 있으면 둘레의 빈자리를 찾지만, 비어 있는데
몸이 벽에 닿으면 찾지 않고 그냥 안 만든다(OpenBW 의 find_unit_placement). 그래도 트리거의 나머지는 그대로 돌아 돈만
사라진다. 벽 그림은 만들 때마다 달라지므로 다 만든 맵에서 본다. 레시피는 맵을 내보내기 전에 nudge 로 자리를 고친다."""
import collections, json, os, struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scmap
from compare_maps import load

CREATE, CREATE_WITH, MOVE_LOCATION = 44, 11, 38
STEP, FAR = 8, 48          # 옮겨 볼 간격과 가장 먼 거리(픽셀)


def made(s):
    """(자리마다 만드는 유닛 번호들, 트리거가 옮기는 자리들). 자리 번호는 1부터다."""
    t, out, moved = s.get("TRIG", b""), collections.defaultdict(set), set()
    for o in range(0, len(t) - 2399, 2400):
        for a in range(64):
            q = o + 320 + a * 32
            kind = t[q + 26]
            if kind in (CREATE, CREATE_WITH):
                out[struct.unpack_from("<I", t, q)[0]].add(struct.unpack_from("<H", t, q + 24)[0])
            elif kind == MOVE_LOCATION:
                moved.add(struct.unpack_from("<I", t, q + 20)[0])
    return out, moved


def stands(grid, body, x, y):
    """몸(왼쪽, 위, 오른쪽, 아래)이 (x, y) 에서 걸을 수 있는 땅에만 닿는가."""
    l, t, r, b = body
    x0, y0, x1, y1 = (x - l) // 8, (y - t) // 8, (x + r) // 8, (y + b) // 8
    return (0 <= x0 and 0 <= y0 and y1 < len(grid) and x1 < len(grid[0])
            and all(grid[j][i] for j in range(y0, y1 + 1) for i in range(x0, x1 + 1)))


def find(path):
    """걸리는 자리마다 {번호, 이름, 가운데, 걸리는 유닛 이름들, 옮길 곳(없으면 None)}. 트리거가 옮기는 자리는 게임 중에
    달라져 여기서는 알 수 없으므로 뺀다."""
    cli, s = scmap.Cli(path), load(path)
    stats = {int(k): v for k, v in json.loads(cli.run("unit-stats", cli.install, "--json")).items()}
    if "body" not in stats[0]:
        raise scmap.CliError("splash-cli 가 오래되어 몸 크기를 모른다. 다시 빌드한다")
    (spots, moved), (w, h) = made(s), struct.unpack("<HH", s["DIM "])
    grid = scmap.walk_grid(cli, struct.unpack_from("<H", s["ERA "])[0] % 8, 0, 0, w, h)
    names = {int(l.split()[0]): l.split(")  ")[-1].strip() for l in cli.run("location", "list", path).splitlines() if l.split()[:1] and l.split()[0].isdigit()}
    out = []
    for n, units in sorted(spots.items()):
        walkers = [u for u in units if u in stats and not stats[u]["flyer"]]
        if n in moved or not walkers or n * 20 > len(s["MRGN"]):
            continue
        l, t, r, b = struct.unpack_from("<4i", s["MRGN"], (n - 1) * 20)
        x, y = (l + r) // 2, (t + b) // 2
        stuck = [u for u in walkers if not stands(grid, stats[u]["body"], x, y)]
        if stuck:
            most = [max(stats[u]["body"][i] for u in walkers) for i in range(4)]
            steps = range(-FAR, FAR + 1, STEP)
            free = [(dx * dx + dy * dy, dx, dy) for dx in steps for dy in steps
                    if min(l + dx, t + dy) >= 0 and r + dx <= w * 32 and b + dy <= h * 32 and stands(grid, most, x + dx, y + dy)]
            out.append({"n": n, "name": names.get(n, str(n)), "at": (x, y), "units": [stats[u]["name"] for u in sorted(stuck)],
                        "move": min(free)[1:] if free else None})
    return out


def tell(k):
    return f"{k['name']}: {', '.join(k['units'][:3])}{' 등 ' + str(len(k['units'])) + '종' if len(k['units']) > 3 else ''} (픽셀 {k['at'][0]}, {k['at'][1]})"


def nudge(path):
    """걸리는 자리를 크기는 두고 조금 옮긴다. 한 일을 글로 돌려주고, 가까이에 설 땅이 없으면 CliError 를 낸다."""
    cli, bad = scmap.Cli(path), find(path)
    lost = [tell(k) for k in bad if not k["move"]]
    if lost:
        raise scmap.CliError(f"유닛이 나올 자리가 벽에 걸리고 {FAR}픽셀 안에 설 땅이 없습니다. 설계에서 자리를 옮기세요.\n  - " + "\n  - ".join(lost))
    for k in bad:
        cli.edit("location", "move", path, str(k["n"]), *map(str, k["move"]))
    left = find(path) if bad else []
    if left:
        raise scmap.CliError("자리를 옮겼는데도 벽에 걸립니다: " + "; ".join(map(tell, left)))
    return [f"{tell(k)} → {k['move'][0]:+d}, {k['move'][1]:+d} 픽셀 옮김" for k in bad]


if __name__ == "__main__":
    if not sys.argv[1:]:
        sys.exit(__doc__)
    fail = 0
    for p in sys.argv[1:]:
        bad = find(p)
        fail |= bool(bad)
        print(f"== {os.path.basename(p)}: {'걸리는 자리 ' + str(len(bad)) + '곳' if bad else '통과'}")
        for k in bad:
            print("  ", tell(k), "→", "%+d, %+d 옮기면 됨" % k["move"] if k["move"] else f"{FAR}픽셀 안에 설 땅이 없음")
    sys.exit(fail)
