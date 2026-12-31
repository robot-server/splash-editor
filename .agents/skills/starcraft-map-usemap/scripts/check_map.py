"""다 만든 유즈맵을 한 번에 검사한다: python3 check_map.py 맵.scx ...   (SC_INSTALL 필요, 결과가 하나라도 나쁘면 1)

안 나오는 이름, 못 쓰는 버튼, 벽에 걸려 유닛이 안 나오는 자리, 조각난 바닥 그림, 게임에서 겪은 버그, 게임이 무시하는 변수 자리, 색 없는 글, 다시 저장해도 같은지, verify_map 을 본다. 통과했다고 재미있는 맵은 아니다."""
import os, struct, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scmap
import check_buttons, check_names, check_play, spawn_spots
from compare_maps import load, table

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


TEXT, CREATE_WITH, GOAL, CREATE, SET_DEATHS = 9, 11, 12, 44, 45          # 글 띄우기, 프리셋으로 만들기, 임무 목표, 유닛 만들기, 데스 값 바꾸기


def actions(s):
    """트리거의 액션을 (종류, 글 번호, 플레이어 칸, 유닛) 으로 하나씩 준다."""
    t = s.get("TRIG", b"")
    for a in (o + 320 + i * 32 for o in range(0, len(t) - 2399, 2400) for i in range(64)):
        if t[a + 26]:
            yield t[a + 26], *struct.unpack_from("<I", t, a + 4), *struct.unpack_from("<I", t, a + 16), *struct.unpack_from("<H", t, a + 24)


def dead_slots(s):
    """게임이 무시하는 자리에 하는 일: (P9~P12 의 데스 값 바꾸기, 아무도 없는 P1~P8 의 데스 값 바꾸기, P9~P12 로 유닛 만들기) 의 수.
    무시된 값은 늘 0 으로 읽힌다. 변수로 쓰면 맵이 멈추거나 바로 진다. 빈 사람 자리와 나간 사람 자리도 그런데 그것은 맵만 보고 알 수 없다."""
    late = empty = born = 0
    for k, _, who, unit in actions(s):
        late += k == SET_DEATHS and 8 <= who < 12 and unit < 228
        empty += k == SET_DEATHS and who < 8 and unit < 228 and s["OWNR"][who] not in (3, 5, 6, 7)      # 구조, 컴퓨터, 사람, 중립
        born += k in (CREATE, CREATE_WITH) and 8 <= who < 12
    return late, empty, born


def seen_ground(s):
    """처음부터 지형이 보이는 칸의 비율. 사람 모두에게 가려진 칸만 검게 보인다."""
    people = sum(1 << i for i in range(8) if s["OWNR"][i] == 6)
    mask = s.get("MASK", b"")
    return sum(b & people != people for b in mask) / len(mask) if mask else 0


def plain_texts(s):
    """(강조한 글, 모든 글, 색이 없는 목표) 의 수. 강조는 노랑·빨강·초록이 있거나 두 색을 섞은 것이다."""
    rows, used = table(s), {TEXT: set(), GOAL: set()}
    for k, n, _, _ in actions(s):
        if k in used and 0 < n <= len(rows) and rows[n - 1].strip():
            used[k].add(rows[n - 1])
    hue = {x: {c for c in x if c in (2, 3, 4, 6, 7)} for x in used[TEXT] | used[GOAL]}
    return sum(bool(hue[x] & {3, 6, 7}) or len(hue[x]) > 1 for x in used[TEXT]), len(used[TEXT]), sum(not hue[x] - {2} for x in used[GOAL])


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
    s = load(path)
    late, empty, born = dead_slots(s)
    if late:
        bad.append(f"P9~P12 의 데스 값을 바꾸는 액션 {late}개. 게임이 무시한다. 변수는 컴퓨터 칸에 둔다")
    if empty:
        bad.append(f"아무도 없는 자리(P1~P8)의 데스 값을 바꾸는 액션 {empty}개. 게임이 무시한다. 변수는 컴퓨터 칸에 둔다")
    if born:
        bad.append(f"P9~P12 로 유닛을 만드는 액션 {born}개. 안 나온다. 컴퓨터로 만든 다음 Give Units 로 넘긴다")
    if seen_ground(s) > .5:
        look.append("안 가 본 곳의 지형이 처음부터 미니맵에 다 보인다. 일부러 그런 것이 아니면 `splash-cli fog all 맵 all on` 으로 검게 가린다")
    lit, said, dull = plain_texts(s)
    if lit * 2 < said:
        look.append(f"글 {said}개 가운데 색으로 강조한 것이 {lit}개뿐이다. recipes/README.md 의 색 표대로 더 쓴다")
    if dull:
        look.append(f"임무 목표 {dull}개에 색이 없다. 제목과 이기는 조건, 지는 조건에 색을 넣는다")
    odd, every = split_floor(s)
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
