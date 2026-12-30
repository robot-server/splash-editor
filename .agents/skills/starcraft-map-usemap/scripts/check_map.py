"""다 만든 유즈맵을 한 번에 검사한다: python3 check_map.py 맵.scx ...   (SC_INSTALL 필요, 결과가 하나라도 나쁘면 1)

안 나오는 이름, 못 쓰는 버튼, 벽에 걸려 유닛이 안 나오는 자리, 조각난 바닥 그림, 게임에서 겪은 버그, 다시 저장해도 같은지, verify_map 을 본다. 통과했다고 재미있는 맵은 아니다."""
import os, struct, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scmap
import check_buttons, check_names, check_play, spawn_spots
from compare_maps import load

VERIFY = Path(scmap.__file__).resolve().parent / "verify_map.py"


def split_floor(s):
    """바닥 그림은 가로 두 칸이 한 짝이다. 변종 번호가 어긋난 짝의 수와 모든 짝의 수를 돌려준다."""
    w, h = struct.unpack_from("<HH", s["DIM "])
    n = min(w * h, len(s["MTXM"]) // 2)
    t, odd, every = struct.unpack_from(f"<{n}H", s["MTXM"]), 0, 0
    for i in range(n - 1):
        a, b = t[i], t[i + 1]
        if (i + 1) % w and 2 <= a >> 4 < 1024 and (a >> 4) % 2 == 0 and b >> 4 == (a >> 4) + 1:
            every += 1
            odd += (a ^ b) & 15 != 0
    return odd, every


def check(path):
    """나쁜 것과 사람이 볼 것을 나눠 돌려준다."""
    bad, look = [], []
    names = check_names.hidden(path)
    if names:
        bad.append("지은 이름이 게임에 안 나온다(기본값 사용이 켜짐, fix_names.py 로 고친다): " + ", ".join(f"{i} {n}" for i, n in names))
    buttons = [k for k in check_buttons.reach(load(path))[1] if k[3]]
    if buttons:
        bad.append(f"못 쓰는 버튼 {len(buttons)}개. check_buttons.py 로 무엇인지 본다")
    stuck = spawn_spots.find(path)
    if stuck:
        bad.append("벽에 걸려 유닛이 안 나오는 자리(spawn_spots.py 로 옮길 곳을 본다): " + "; ".join(map(spawn_spots.tell, stuck[:4]))
                   + (f" 등 {len(stuck)}곳" if len(stuck) > 4 else ""))
    odd, every = split_floor(load(path))
    if odd * 20 > every:
        bad.append(f"바닥 그림이 조각나 보인다. 두 칸 한 짝인 타일 {every}쌍 가운데 {odd}쌍의 변종 번호가 다르다")
    critters, allies, zero, morph = check_play.look(path)
    if critters:
        bad.append(f"사람이 갖는 크리터는 저 혼자 돌아다닌다: {sorted(critters)}")
    if morph:
        look.append(f"변태할 수 있는 유닛이 있다({sorted(morph)}). 변태하는 동안 전멸로 세지 않는지 패배 트리거를 읽는다. Exactly 0: {zero or '없음'}")
    if allies:
        look.append(f"트리거로 동맹을 맺는 컴퓨터(P{', P'.join(str(p + 1) for p in sorted(allies))})의 유닛이 처음부터 놓여 있다. 세력 설정에서 처음부터 동맹이거나 멀리 있는지 본다")
    r = subprocess.run([scmap.find_cli(), "roundtrip", path], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode or "통과" not in r.stdout:
        bad.append("roundtrip 이 맞지 않는다: " + (r.stdout + r.stderr).strip()[-200:])
    v = subprocess.run([sys.executable, str(VERIFY), path], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    look += ["verify_map: " + x.strip() for x in v.stdout.splitlines() if "[!!]" in x]
    if "[!!]" not in v.stdout and v.returncode:
        bad.append("verify_map 이 끝까지 돌지 못했다: " + v.stderr.strip()[-200:])
    return bad, look


if __name__ == "__main__":
    if not sys.argv[1:]:
        sys.exit(__doc__)
    fail = 0
    for path in sys.argv[1:]:
        try:
            bad, look = check(path)
        except subprocess.CalledProcessError as e:
            why = e.stderr if isinstance(e.stderr, str) else (e.stderr or b"").decode("utf-8", "replace")
            bad, look = ["맵을 열지 못했다: " + why.strip()[-200:]], []
        fail += bool(bad)
        print(f"== {os.path.basename(path)}: {'고칠 것 ' + str(len(bad)) + '가지' if bad else '통과'}")
        for x in bad:
            print("   고칠 것:", x)
        for x in look:
            print("   볼 것:", x)
    sys.exit(bool(fail))
