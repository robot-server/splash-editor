"""다 만든 유즈맵을 한 번에 검사한다: python3 check_map.py 맵.scx ...   (SC_INSTALL 필요, 결과가 하나라도 나쁘면 1)

안 나오는 이름, 못 쓰는 버튼, 벽에 걸려 유닛이 안 나오는 자리, 벽에 닿게 미리 놓은 유닛, 값이 안 보이는 상점, 조각난 바닥 그림, 게임에서 겪은 버그, 게임이 무시하는 변수 자리, 색 없는 글, 다시 저장해도 같은지, verify_map 을 본다. 통과했다고 재미있는 맵은 아니다."""
import functools, json, os, re, struct, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scmap
import check_buttons, check_names, check_play, spawn_spots, unit_facts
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


def no_room(path, s):
    """미리 놓은 땅 유닛 가운데 몸이 벽에 닿아 시작할 때 "유닛을 놓을 수 없다" 는 글이 뜰 것: [(이름, 타일 x, 타일 y)].

    OpenBW 의 place_completed_unit 과 find_unit_placement 를 따른다. 건물과 비콘은 자리를 보지 않으니 겹쳐 쌓거나 벽 위에 놓아도 된다.
    앞서 놓인 것과 겹친 유닛은 둘레의 빈 자리로 옮겨지므로 세지 않는다. 사용자가 게임에서 글을 본 맵이 이 규칙에 걸렸다."""
    w, h = struct.unpack_from("<HH", s["DIM "])
    cli = scmap.Cli(path)
    out = subprocess.run([scmap.find_cli(), "unit-stats", cli.install, "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
    stats, walk = json.loads(out.stdout), scmap.walk_grid(cli, struct.unpack_from("<H", s["ERA "])[0] & 7, 0, 0, w, h)
    placed, bad = [], []
    for o in range(0, len(s.get("UNIT", b"")) - 35, 36):
        x, y, unit = struct.unpack_from("<HHH", s["UNIT"], o + 4)
        if unit == 214:                                                    # Start Location
            continue
        v = stats[str(unit)]
        building, powerup = v["flags"] & 1, v["flags"] & 1 << 11
        left, top, right, bottom = v["body"]
        l, t, r, b = x - left, y - top, x + right, y + bottom
        if v["flyer"]:
            continue
        if not building and not any(l <= R and r >= L and t <= B and b >= T and (not powerup or solid) for L, T, R, B, solid in placed):
            inside = l >= 0 and t >= 0 and r < w * 32 and b < h * 32 - 32
            if not inside or not all(walk[j][i] for j in range(t // 8, b // 8 + 1) for i in range(l // 8, r // 8 + 1)):
                bad.append((v["name"], x // 32, y // 32))
        placed.append((l, t, r, b, building or powerup))
    return bad


SHOP_NEAR, SHOP_SIZE = 6 * 32, 16 * 32          # 비콘에서 이 안에 값이 보여야 한다. 이보다 큰 로케이션은 상점으로 안 본다


def shown_units(s):
    """놓여 있는 유닛마다 (x, y, 보이는 숫자들). 숫자는 지은 이름에 든 것과, 미네랄·가스통의 남은 양이다."""
    d, rows, out = s.get("UNIx") or s["UNIS"], table(s), []
    at = 228 * 14                                                                # 기본값 1, 체력 4, 실드 2, 방어 1, 시간 2, 미네랄 2, 가스 2 바이트 뒤가 이름
    for o in range(0, len(s.get("UNIT", b"")) - 35, 36):
        x, y, u = struct.unpack_from("<HHH", s["UNIT"], o + 4)
        k = struct.unpack_from("<H", d, at + 2 * u)[0] if u < 228 else 0
        name = rows[k - 1] if 0 < k <= len(rows) and not d[u] else ""
        name = name.decode("utf-8", "replace") if isinstance(name, bytes) else name
        nums = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", re.sub(r"[\x00-\x1f]", " ", name))}
        if u in (110, 149, 157, 176, 177, 178, 188):                             # 정제소 셋, 미네랄 셋, 가스 간헐천
            nums.add(struct.unpack_from("<I", s["UNIT"], o + 20)[0])
        out.append((x, y, nums))
    return out


def hidden_prices(s):
    """값이 안 보이는 상점: ([(로케이션 이름, 값들)], 맵 어디에도 안 보이는 값들).

    유닛을 올리면 미네랄이나 가스가 빠지는 로케이션을 상점으로 본다. 값이 여럿이면(단계마다 다름) 하나만 보여도 된다. 1 은 셈에 쓰는 값이라 뺀다.
    둘째 것은 상점인지 알 수 없는 트리거에서 나온 값이라 사람이 본다."""
    t, cost, every = s.get("TRIG", b""), {}, set()
    for o in range(0, len(t) - 2399, 2400):
        pay = {struct.unpack_from("<I", t, a + 20)[0] for a in range(o + 320, o + 2368, 32) if t[a + 26] == 26 and t[a + 27] == 9} - {0, 1}
        every |= pay
        for c in range(o, o + 320, 20):
            where, _, n = struct.unpack_from("<III", t, c)
            if pay and t[c + 15] == 3 and t[c + 14] != 1 and n:                   # Bring, At most 아님, 1기 이상
                cost.setdefault(where, set()).update(pay)
    units, rows, bad = shown_units(s), table(s), []
    for where, pay in sorted(cost.items()):
        x0, y0, x1, y1, k = struct.unpack_from("<IIIIH", s["MRGN"], 20 * (where - 1))
        (x0, x1), (y0, y1) = sorted((x0, x1)), sorted((y0, y1))
        if x1 - x0 > SHOP_SIZE or y1 - y0 > SHOP_SIZE:
            continue
        if not any(nums & pay for x, y, nums in units if x0 - SHOP_NEAR <= x <= x1 + SHOP_NEAR and y0 - SHOP_NEAR <= y <= y1 + SHOP_NEAR):
            name = rows[k - 1] if 0 < k <= len(rows) else str(where)
            bad.append((name.decode("utf-8", "replace") if isinstance(name, bytes) else name, sorted(pay)))
    told = {p for _, pay in bad for p in pay} | {n for *_, nums in units for n in nums}
    return bad, sorted(every - told)


def loud_prices(s):
    """상점 비콘에 서 있는 동안 그 상점의 값을 글로 되풀이해 띄우는 트리거의 글들. 값은 이름이나 미네랄로 보이면 되고, 글로 거듭 띄우면 시끄럽다.

    유닛을 올리는 조건이 있고 Preserve 로 되풀이되며, 글에 그 로케이션에서 빠지는 돈의 수가 들어 있고, 그 트리거가 돈을 받지는 않는 것."""
    t, rows, cost, found = s.get("TRIG", b""), table(s), {}, []
    each = []
    for o in range(0, len(t) - 2399, 2400):
        acts = [a for a in range(o + 320, o + 2368, 32) if t[a + 26] and not t[a + 28] & 2]
        pay = {struct.unpack_from("<I", t, a + 20)[0] for a in acts if t[a + 26] == 26 and t[a + 27] == 9} - {0, 1}
        spots = {struct.unpack_from("<I", t, c)[0] for c in range(o, o + 320, 20) if t[c + 15] == 3 and t[c + 14] != 1 and struct.unpack_from("<I", t, c + 8)[0]}
        for w in spots if pay else ():
            cost.setdefault(w, set()).update(pay)
        if spots and not pay and any(t[a + 26] == 3 for a in acts):
            each.append((spots, [struct.unpack_from("<I", t, a + 4)[0] for a in acts if t[a + 26] == TEXT]))
    for spots, texts in each:
        here = set().union(*(cost.get(w, set()) for w in spots))
        for n in texts:
            if 0 < n <= len(rows):
                x = rows[n - 1]
                x = re.sub(r"[\x00-\x1f]", " ", x.decode("utf-8", "replace") if isinstance(x, bytes) else x).strip()
                if here & {int(k.replace(",", "")) for k in re.findall(r"\d[\d,]*", x)} and x not in found:
                    found.append(x)
    return found


def turned_away(s):
    """돈이 모자란다고 사람의 유닛을 상점에서 밀어내는 로케이션 이름들. 그대로 두면 돈이 모이는 대로 사진다.

    돈을 받는 로케이션 위의 유닛을 옮기는데 그 트리거가 돈은 안 받고, 돈이 모자란다는 조건(Accumulate At most)이 있거나 모자란다는 글을 띄우는 것."""
    t, rows, paid, moved = s.get("TRIG", b""), table(s), set(), set()
    for o in range(0, len(t) - 2399, 2400):
        acts = [a for a in range(o + 320, o + 2368, 32) if t[a + 26] and not t[a + 28] & 2]
        spots = {struct.unpack_from("<I", t, c)[0] for c in range(o, o + 320, 20) if t[c + 15] == 3 and t[c + 14] != 1 and struct.unpack_from("<I", t, c + 8)[0]}
        if any(t[a + 26] == 26 and t[a + 27] == 9 and struct.unpack_from("<I", t, a + 20)[0] > 1 for a in acts):
            paid |= spots
            continue
        said = b" ".join(x if isinstance(x, bytes) else x.encode() for a in acts if t[a + 26] == TEXT for n in [struct.unpack_from("<I", t, a + 4)[0]] if 0 < n <= len(rows) for x in [rows[n - 1]])
        poor = any(t[c + 15] == 4 and t[c + 14] == 1 for c in range(o, o + 320, 20)) or any(w.encode() in said for w in ("모자", "부족"))
        if poor:
            moved |= spots & {struct.unpack_from("<I", t, a)[0] for a in acts if t[a + 26] == 39}
    out = []
    for w in sorted(paid & moved):
        k = struct.unpack_from("<H", s["MRGN"], 20 * (w - 1) + 16)[0]
        name = rows[k - 1] if 0 < k <= len(rows) else str(w)
        out.append(name.decode("utf-8", "replace") if isinstance(name, bytes) else name)
    return out


def never_made(s):
    """트리거로 만들라고 했지만 게임이 만들지 않는 유닛들: {이름: 트리거 액션 수}.

    units.dat 의 staredit_avail 에 2 가 없으면 Create Unit 이 아무 일도 하지 않는다(OpenBW trigger_create_unit, docs/unit/heroes.md).
    알, 라바, 멩스크, 알다리스 등이 그렇다. 미리 놓은 것은 된다."""
    t, out = s.get("TRIG", b""), {}
    no = {row["id"]: name for name, row in unit_facts.table().items() if not row["staredit_avail"] & 2}
    for o in range(0, len(t) - 2399, 2400):
        for a in range(o + 320, o + 2368, 32):
            unit = struct.unpack_from("<H", t, a + 24)[0]
            if t[a + 26] in (11, 44) and not t[a + 28] & 2 and unit in no:
                out[no[unit]] = out.get(no[unit], 0) + 1
    return out


def dark_builds(s):
    """컴퓨터가 트리거로 세우려는 건물 가운데, 그 자리가 컴퓨터에게 안 가 본 검은 땅이라 안 설 수 있는 것: {(유닛, 플레이어): 로케이션들}.

    OpenBW 는 건물의 주인이 안 가 본 칸이 하나라도 있으면 세우지 않는다(can_place_building 의 explored). 실제 게임의 리플레이에서는 검은 땅에도
    선 일이 있어 늘 그런 것은 아니다. 가리개를 걷어서 잃는 것이 없으니 걷어 두게 한다.
    사람은 그 자리에 유닛을 데려가는 일이 많아 컴퓨터 것만 본다. 컴퓨터의 가리개를 걷으면 선다: splash-cli fog all 맵 7,8 off"""
    t, rows, facts = s.get("TRIG", b""), table(s), {r["id"]: r for r in unit_facts.table().values()}
    wide, high = struct.unpack_from("<2H", s["DIM "])
    mask, owner, units, out = s.get("MASK", b""), s["OWNR"], s.get("UNIT", b""), {}
    eyes = {}
    for o in range(0, len(units) - 35, 36):
        x, y, n = struct.unpack_from("<3H", units, o + 4)
        eyes.setdefault(units[o + 16], []).append((x // 32, y // 32, facts[n]["sight"] if n in facts else 0))

    @functools.lru_cache(maxsize=None)
    def known(who, x, y):
        k = y * wide + x
        return k < len(mask) and not mask[k] >> who & 1 or any((x - a) ** 2 + (y - b) ** 2 <= r * r for a, b, r in eyes.get(who, ()))

    for o in range(0, len(t) - 2399, 2400):
        runs = [i for i in range(8) if t[o + 2372 + i] or t[o + 2372 + 17]]
        for a in range(o + 320, o + 2368, 32):
            row = facts.get(struct.unpack_from("<H", t, a + 24)[0])
            spot, who = struct.unpack_from("<I", t, a)[0], struct.unpack_from("<I", t, a + 16)[0]
            if t[a + 26] not in (11, 44) or t[a + 28] & 2 or not spot or not row or not row["flags"] & 1:
                continue
            left, top, right, bottom = struct.unpack_from("<4I", s["MRGN"], 20 * (spot - 1))
            w, h = max(1, row["place_w"]), max(1, row["place_h"])
            x, y = ((left + right) // 2 - w * 16) // 32, ((top + bottom) // 2 - h * 16) // 32
            cells = [(i, j) for i in range(max(0, x), min(wide, x + w)) for j in range(max(0, y), min(high, y + h))]
            for one in [who] if who < 8 else runs if who == 13 else range(8) if who == 17 else ():
                if owner[one] == 5 and not all(known(one, *c) for c in cells):
                    k = struct.unpack_from("<H", s["MRGN"], 20 * (spot - 1) + 16)[0]
                    name = rows[k - 1] if 0 < k <= len(rows) else str(spot)
                    out.setdefault((row["name"], one + 1), []).append(name.decode("utf-8", "replace") if isinstance(name, bytes) else name)
    return out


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
    tight = no_room(path, s)
    if tight:
        bad.append('미리 놓은 유닛이 벽에 닿아 시작하자마자 "유닛을 놓을 수 없다" 는 글이 뜬다. 벽에서 몸이 들어갈 만큼 떼어 놓는다: '
                   + ", ".join(f"{n} ({x},{y})" for n, x, y in tight[:6]) + (f" 등 {len(tight)}기" if len(tight) > 6 else ""))
    shops, unseen = hidden_prices(s)
    if shops:
        bad.append("값이 안 보이는 상점 " + f"{len(shops)}곳: " + "; ".join(f"{n} {'·'.join(map(str, v[:4]))}" for n, v in shops[:6])
                   + ". 견본 유닛 이름에 값을 넣거나(파이어뱃 250원) 비콘 옆에 남은 양이 값과 같은 미네랄을 놓는다")
    if unseen:
        look.append(f"빠져나가는 돈인데 이름에도 미네랄 양에도 안 보이는 값: {', '.join(map(str, unseen[:8]))}. 사는 값이면 그 자리에서 보이게 한다")
    never = never_made(s)
    if never:
        bad.append("트리거로 만들어도 게임에 안 나오는 유닛(미리 놓고 옮기거나 다른 유닛을 쓴다): " + ", ".join(f"{n} {k}번" for n, k in never.items()))
    dark = dark_builds(s)
    if dark:
        bad.append("컴퓨터에게 검은 땅이라 트리거로 세워도 안 설 수 있는 건물(splash-cli fog all 맵 컴퓨터번호 off 로 컴퓨터 것만 걷는다): "
                   + ", ".join(f"P{p} {n} {len(at)}번({at[0]})" for (n, p), at in list(dark.items())[:6]))
    away = turned_away(s)
    if away:
        bad.append(f"돈이 모자라면 돌려보내는 상점 {len(away)}곳: {', '.join(away[:6])}. 그대로 세워 두고 돈이 모이면 바로 사지게 한다")
    loud = loud_prices(s)
    if loud:
        bad.append(f"상점 값을 글로 되풀이해 띄운다 {len(loud)}가지: " + " / ".join(x[:40] for x in loud[:4])
                   + ". 값은 견본 이름이나 비콘 옆 미네랄로만 보이고, 돈이 모자라면 아무 글도 안 띄우고 그대로 둔다")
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
