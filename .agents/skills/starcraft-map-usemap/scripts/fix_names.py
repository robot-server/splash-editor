"""지은 이름이 게임에 나오게 저장된 맵을 고친다: python3 fix_names.py 들어온맵.scx 나갈맵.scx

"기본값 사용" 을 끄고 units.dat 의 원래 체력·방패·방어력·값·생산 시간을 적는다. 그래서 이름만 달라지고 능력치는 그대로다.
무기 피해는 건드리지 않는다. `unitdef sync-weapons` 는 바꿔 둔 피해까지 모두 원래 값으로 덮으므로, 피해가 하나도 적히지 않은 맵에서만 쓴다.
레시피는 맵을 다 만든 뒤 `fix_names.apply(맵)` 을 부른다. 끝나면 다른 섹션과 다른 유닛의 값이 한 바이트도 안 바뀌었는지 견주고, 다르면 멈춘다."""
import json, os, shutil, struct, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scmap
from check_names import hidden
from compare_maps import load

TURRET = {3, 5, 17, 23, 25, 30}            # 무기가 다음 번호(포탑)에 달린 유닛
SIZE = (1, 4, 2, 1, 2, 2, 2)               # 기본값, 체력, 방패, 방어력, 생산 시간, 미네랄, 가스

def run(*a):
    r = subprocess.run([scmap.find_cli(), *map(str, a)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode: raise scmap.CliError(f"{' '.join(map(str, a))}\n{r.stderr or r.stdout}")
    return r.stdout

def cells(x, i):
    o, out = 0, []
    for n in SIZE:
        out.append(int.from_bytes(x[o + i * n:o + i * n + n], "little")); o += 228 * n
    return out + [struct.unpack_from("<H", x, o + i * 2)[0]]

def fix(src, dst):
    st = {int(k): v for k, v in json.loads(run("unit-stats", scmap.find_install(), "--json")).items()}
    todo = [i for i, _ in hidden(src)]; shutil.copyfile(src, dst)
    if not todo: return []
    guns = lambda i: {st[j][s + "_weapon"]: (st[j][s + "_damage"], st[j][s + "_bonus"]) for j in ({i, i + 1} if i in TURRET else {i}) for s in ("ground", "air") if st[j][s + "_weapon"] < 130}
    was = load(src); x = was["UNIx"]; W = 228 * 16
    dmg = lambda b, w: (struct.unpack_from("<H", b, W + w * 2)[0], struct.unpack_from("<H", b, W + 260 + w * 2)[0])
    live = {w for i in range(228) if not x[i] for w in guns(i)}
    lack = {w: v for i in todo for w, v in guns(i).items() if w not in live and dmg(x, w) != v}
    sync = bool(lack) and not any(x[W:W + 520])
    if lack and not sync: raise scmap.CliError(f"{os.path.basename(src)}: 무기 {lack} 의 피해가 맵에 {[dmg(x, w) for w in lack]} 로 적혀 있습니다. 기본값을 끄면 피해가 달라집니다.")
    for i in todo:
        s = st[i]
        run("unitdef", "set", dst, i, "--default", "off", "--hp", s["hp"], "--shields", s["shields"], "--armor", s["armor"],
            "--build-time", s["build_time"], "--minerals", s["minerals"], "--gas", s["gas"], "--in-place")
    if sync: run("unitdef", "sync-weapons", dst, scmap.find_install(), "--in-place")
    now = load(dst); y = now["UNIx"]
    bad = [k for k in was.keys() | now.keys() if k not in ("UNIx", "UNIS") and was.get(k) != now.get(k)]
    for i in range(228):
        a, b = cells(x, i), cells(y, i); s = st[i]
        want = [0, s["hp"] * 256, s["shields"], s["armor"], s["build_time"], s["minerals"], s["gas"], a[7]] if i in todo else a
        if b != want: bad.append(f"유닛 {i}: {b} (바라는 값 {want})")
    if not sync and x[W:] != y[W:]: bad.append("무기 피해")
    if sync: bad += [f"무기 {w}" for i in todo for w, v in guns(i).items() if dmg(y, w) != v]
    if hidden(dst): bad.append("아직 안 나오는 이름이 있음")
    if bad: raise scmap.CliError(f"{os.path.basename(src)}: 달라지면 안 되는 것이 달라졌습니다: {bad[:8]}")
    return todo

def apply(path):
    """그 자리에서 고치고, 고친 유닛 번호를 돌려준다. 고칠 것이 없으면 맵을 건드리지 않는다."""
    if not hidden(path): return []
    tmp = path + ".names.scx"
    try:
        done = fix(path, tmp); os.replace(tmp, path)
        return done
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

if __name__ == "__main__":
    try: n = fix(sys.argv[1], sys.argv[2])
    except scmap.CliError as e: sys.exit(str(e))
    print(f"{os.path.basename(sys.argv[2])}: 이름 {len(n)}개가 게임에 나오게 고쳤습니다. 능력치와 무기 피해는 그대로입니다.")
