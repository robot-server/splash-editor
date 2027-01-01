"""눌리게 열려 있지만 할 수 없거나 해도 소용없는 버튼을 찾는다: python3 check_buttons.py [-v] 맵.scx ...

사람 플레이어마다 가질 수 있는 유닛을 먼저 구한다(놓인 것, 트리거가 만들거나 넘겨주는 것, 그것들이
생산·변태하는 것). 그다음 열려 있는 버튼을 하나씩 본다.
  할 수 없음 : 요구하는 건물을 가질 길이 없다(처음부터, 또는 몇 단계부터).
  소용없음   : 그 업그레이드·기술을 쓰는 유닛을 가질 길이 없거나, 오르는 값이 0 이거나,
               지어도 쓸 버튼이 없는 애드온이다.
  꺼져 있음   : 미리 놓은 프로토스 건물에 같은 주인의 파일런 힘이 안 닿는다. 버튼이 보여도 안 눌린다.
못 보는 것: 돈·인구·크립 때문에 못 하는 것, 게임 중에 지은 건물의 파일런, 만든 유닛이 놀이에 쓸모 있는지, 조건이 영영
안 맞는 트리거, 붙일 본 건물이 없는 애드온. 오래 걸리는 업그레이드는 "참고" 로 알려만 준다. -v 로 남은 버튼까지 보고 사람이 판단한다. 나쁜 버튼이 있으면 종료 코드 1."""
import json, os, re, struct, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scmap
from compare_maps import load
UP = {122:[0,7],123:[1,2,8,9],112:[16,51],120:[17,54],116:[19],115:[22],117:[20,21],118:[23],139:[3,10,11],
      132:[24,25,26],133:[24,25,26],142:[27,28],135:[29,30],138:[31],136:[32],141:[4,12],137:[4,12],140:[52,53],
      166:[5,13,15],164:[6,14,33],163:[34],165:[40,49],171:[35,36,37],159:[38,39],169:[41,42,43,47],170:[44]}
TE = {112:[0,24,30],120:[3,5],116:[2,7],115:[9],117:[1,10],118:[8],131:[11],132:[11],133:[11],135:[32],138:[13,17],
      136:[15,16],165:[19,20,27,31],169:[25],170:[21,22]}
MK = {106:[7,107,108],111:[0,32,34,1],113:[2,5,3,120],114:[8,11,9,12,58,115],116:[117,118],108:[14],
      131:[41,42,37,38,43,39,47,45,46,132],132:[41,42,37,38,43,39,47,45,46,133],133:[41,42,37,38,43,39,47,45,46],
      141:[137],143:[144,146],154:[64],160:[65,66,67,61],155:[69,83,84],167:[70,72,71,60],
      7:[106,109,110,111,112,113,114,116,122,123,124,125],41:[131,134,135,136,138,139,140,141,142,143,149],
      64:[154,155,156,157,159,160,162,163,164,165,166,167,169,170,171,172],83:[85],72:[73]}

MK[42] = []; MK[37] = []
MORPH = {38:[103], 43:[44,62], 35:[], 67:[68], 61:[63]}          # 기술·건물이 있어야 하는 변태·합체
STAT = {int(k): v for k, v in json.loads(subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout).items()}
ZG = [37,38,41,46,50,103,48,52,53,54]
# 공격·방어가 아닌 업그레이드를 실제로 받는 유닛. 영웅은 대개 처음부터 붙어 있거나 듣지 않는다.
# 아래 세 표는 OpenBW bwgame.h(update_unit_speed_upgrades, weapon_max_range, unit_max_energy, unit_armor,
# unit_can_use_tech)를 읽고 옮겼다. 게임에서 돌려 확인한 것은 아니다.
UUSE = {16:[0],17:[2,19],19:[9],20:[1],21:[1],22:[8],23:[12],51:[34],54:[3],24:[42],25:[42],26:[42],27:[37],28:[37],29:[38],30:[38],
        31:[45],32:[46],33:[66],34:[65],35:[83,81],36:[83],37:[69],38:[84],39:[84],40:[67],41:[70],42:[70],43:[72],44:[71],47:[60],49:[63],52:[39,48],53:[39]}
# 연구해야 쓰는 유닛
TUSE = {0:[0,32],1:[1],2:[9],3:[2],5:[5,30],7:[9],8:[12],9:[8],10:[1],11:[37,38,41,46,50],13:[45],17:[45],15:[46],16:[46],19:[67],20:[67],
        21:[71],22:[71],24:[34],30:[34],25:[60],27:[63],31:[63],32:[38]}
# 연구 없이 쓰는 유닛(영웅과 원래 쓰는 기술). 기술을 "사용 불가" 로 막으면 이것도 못 쓴다.
TFREE = {0:[10,20],1:[16,99,100,104],2:[22],3:[19],4:[107],5:[23,25],6:[9,22],7:[22],8:[28,29,102],9:[21],10:[16,99,100,104],11:[103,52,53,54],
         12:[45,49],13:[49],14:[46,52],15:[52],16:[52,51,104],17:[49,51],18:[45,49],19:[79,51],20:[79],21:[86],22:[86],23:[67],25:[98],28:[61],29:[63],34:[34]}
# 요구 건물: 안쪽 목록 중 하나만 있으면 된다. 건물이 붙어 있어야 하는 애드온도 있는지만 본다.
# 2·3단계 요구 건물은 3단계 이상에서 시작하면 걸리지 않는다. 실제 맵에서 요구 건물 없이 여러 단계를 연 129건 중
# 107건이 3단계 이상에서 시작한다(게임에서 따로 확인하지는 않았다).
LAIR, HIVE, SPIRE = [132,133], [133], [141,137]
UREQ1 = {54:[[123]], 28:[HIVE]}
UREQ2 = {**{i:[[116]] for i in (0,7,1,2,8,9)}, **{i:[LAIR] for i in (3,10,11,4,12)}, 5:[[165]], 13:[[165]], 15:[[164]], 6:[[169]], 14:[[169]]}
UREQ3 = {i:[HIVE] for i in (3,10,11,4,12)}
TREQ = {32:[LAIR]}
HATCH = [131,132,133]
MREQ = {32:[[112]],34:[[112]],1:[[112],[117]],5:[[120]],3:[[123]],8:[],11:[[115]],9:[[115],[116]],12:[[115],[118]],58:[[115],[123]],107:[[112]],108:[[117]],
        37:[[142]],38:[[135]],43:[SPIRE],47:[SPIRE],39:[[140]],45:[[138]],46:[[136]],132:[[142]],133:[[138]],137:[HIVE],144:[[139]],146:[[142]],
        66:[[164]],67:[[165]],61:[[165]],83:[[171]],84:[[159]],72:[[169]],71:[[170]],
        111:[[106]],112:[[111]],113:[[111]],114:[[113]],116:[[114]],122:[[106]],123:[[113]],124:[[122]],125:[[111]],
        134:[HIVE],135:[[142]],136:[HIVE],138:[LAIR],139:[HATCH],140:[HIVE],141:[LAIR],142:[HATCH],
        155:[[164]],159:[[155]],160:[[154]],162:[[166]],163:[[164]],164:[[160]],165:[[163]],166:[[154]],167:[[164]],169:[[167]],170:[[165],[167]],171:[[155]],172:[[160]],
        103:[LAIR],44:[HIVE],62:[HIVE]}

def names(kind, verb="list"):
    t = subprocess.run([scmap.find_cli(), kind, verb], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    return {int(m[1]): m[2].strip() for m in re.finditer(r"(?m)^\s*(\d+)\s+(.+)$", t)}

def reach(s):
    """플레이어마다 가질 수 있는 유닛 {종류: 어디서 왔는지} 와 열린 버튼 {(종류, 갈래, 번호): 상태}"""
    humans = [p for p in range(8) if s["OWNR"][p] == 6]
    have = {p: {} for p in humans}; unsure = set(); blocked = {}
    for o in range(0, len(s["UNIT"]) - 35, 36):
        t, own = struct.unpack_from("<H", s["UNIT"], o + 8)[0], s["UNIT"][o + 16]
        if own in have: have[own][t] = "배치"
    force = s["FORC"]
    for o in range(0, len(s["TRIG"]) - 2399, 2400):
        x = s["TRIG"][o:o+2400]; ex = [p for p in humans if x[2372+p] or x[2372+17] or x[2372+18+force[p]]]
        for a in range(64):
            q = 320 + a * 32; g1, g2 = struct.unpack_from("<II", x, q + 16); t, = struct.unpack_from("<H", x, q + 24); act = x[q+26]
            if act in (44, 11): g = g1
            elif act == 48: g = g2          # Give Units: 받는 쪽
            else: continue
            if x[q+28] & 2: continue
            to = [g] if g < 8 else ex if g == 13 else humans if g == 17 else [p for p in humans if force[p] == g - 18] if 18 <= g < 22 else []
            for p in to:
                if p not in have: continue
                if t < 228: have[p].setdefault(t, "트리거")
                else: unsure.add(p)
    pu, pt, un = s["PUPx"], s["PTEx"], s["PUNI"]
    lim = lambda p, i: (pu[1464+i], pu[1525+i]) if pu[1586+p*61+i] else (pu[p*61+i], pu[732+p*61+i])
    te = lambda p, i: (pt[1056+i], pt[1100+i]) if pt[1144+p*44+i] else (pt[p*44+i], pt[528+p*44+i])
    mk = lambda p, i: un[2736+i] if un[2964+p*228+i] else un[p*228+i]
    ok = lambda h, req: all(any(b in h for b in alt) for alt in req)
    out = {}
    for p in humans:
        h = have[p]; more = True
        while more:
            more = False
            for b in list(h):
                for t in MK.get(b, []) + MORPH.get(b, []):
                    if t in h or not mk(p, t) or not ok(h, MREQ.get(t, [])): continue
                    if t == 103 and not (te(p, 32)[1] or (te(p, 32)[0] and 135 in h)): continue
                    h[t] = "생산"; more = True
        def users_dmg(i):
            """이 공격·방어 업그레이드를 받는 유닛 중 오르는 값이 0 이 아닌 것"""
            hit = []
            for t in h:
                v = STAT.get(t)
                if not v: continue
                if v.get("armor_upgrade") == i and i in (0,1,2,3,4,5,6): hit.append(t)
                if i == 15 and v.get("shields", 0) and t < 228: hit.append(t)
                for sub in [t] + [v[k] for k in ("subunit1", "subunit2") if v.get(k) not in (None, 228)]:
                    w = STAT.get(sub, {})
                    for k in ("ground", "air"):
                        n = w.get(k + "_weapon", 130)
                        if n is None or n >= 130 or w.get(k + "_dmg_upgrade") != i: continue
                        bonus = w.get(k + "_bonus", 0) if s["UNIx"][t] else struct.unpack_from("<H", s["UNIx"], 3648 + 260 + n * 2)[0]
                        if bonus: hit.append(t)
            return hit
        ATK = {0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15}
        for b, how in list(h.items()):
            for i in UP.get(b, []):
                top, now = lim(p, i)
                if top <= now: continue
                who = users_dmg(i) if i in ATK else [t for t in UUSE.get(i, []) if t in h]
                why = ""
                if not who: why = "소용없음"
                elif not ok(h, UREQ1.get(i, [])): why = "할 수 없음"
                elif now < 3 and top >= 2 and not ok(h, UREQ2.get(i, [])): why = "2단계부터 할 수 없음"
                elif now < 3 and top >= 3 and not ok(h, UREQ3.get(i, [])): why = "3단계부터 할 수 없음"
                out.setdefault((b, "업그레이드", i, why), set()).add(p + 1)
            for i in TE.get(b, []):
                can, done = te(p, i)
                if not can or done: continue
                why = "소용없음" if not any(t in h for t in TUSE.get(i, [])) else "할 수 없음" if not ok(h, TREQ.get(i, [])) else ""
                out.setdefault((b, "기술", i, why), set()).add(p + 1)
            for i in MK.get(b, []):
                if mk(p, i): out.setdefault((b, "생산", i, "" if ok(h, MREQ.get(i, [])) else "할 수 없음"), set()).add(p + 1)
        # 유닛 화면에 뜨는 기술: 쓸 수 있게 열려 있는데 연구가 안 됐고 연구할 건물도 없으면 늘 회색이다
        for t in h:
            for i, who in TUSE.items():
                can, done = te(p, i)
                if t in who and can and not done and not any(b in h for b in TE if i in TE[b]):
                    out.setdefault((t, "쓰는 기술", i, "할 수 없음"), set()).add(p + 1)
        for t in h:
            for i, who in TFREE.items():
                if t in who and not te(p, i)[0]: blocked.setdefault((t, i), set()).add(p + 1)
        # 지어도 쓸 버튼이 없고 다른 것을 열어 주지도 않는 애드온
        for t, parent in ((115,114),(117,116),(118,116),(120,113),(108,106)):
            if parent not in h or not mk(p, t) or not ok(h, MREQ.get(t, [])): continue
            if any(k[0] == t and k[1] != "생산" and not k[3] and p + 1 in v for k, v in out.items()): continue
            if t == 108 and 1 in h: continue
            if any(mk(p, u) and [t] in q and any(u in MK[b] for b in h if b in MK) for u, q in MREQ.items()): continue
            old = out.get((parent, "생산", t, ""), set()); old.discard(p + 1)
            if not old: out.pop((parent, "생산", t, ""), None)
            out.setdefault((parent, "생산", t, "소용없음"), set()).add(p + 1)
    return humans, out, unsure, blocked

def slow(s, out, humans, limit=2):
    """눌러서 끝날 때까지 limit 초를 넘는 업그레이드와 기술 {(종류, 번호): 초}. 가장 빠름 기준(초당 23.81프레임)."""
    pu, late = s["PUPx"], {}
    for (_b, kind, i, why) in out:
        if why or kind not in ("업그레이드", "기술"): continue
        x, n = (s["UPGx"], 61) if kind == "업그레이드" else (s["TECx"], 44)
        if x[i]: late[kind, i] = None; continue             # 게임 기본값: 공·방업은 2분이 넘는다
        at = lambda c: struct.unpack_from("<H", x, n + n % 2 + (c * n + i) * 2)[0]
        frames = at(2)
        if kind == "업그레이드":
            top = max(pu[1464+i] if pu[1586+p*61+i] else pu[p*61+i] for p in humans)
            frames = at(4) + max(0, top - 1) * at(5)
        if frames / 23.81 > limit: late[kind, i] = frames / 23.81
    return late

POWERED = {155, 159, 160, 163, 164, 165, 166, 167, 169, 170, 171}     # 파일런 힘이 있어야 켜지고 누를 버튼이 있는 건물

def dark(s, out, humans):
    """누를 버튼이 있는데 꺼져 있는 미리 놓은 프로토스 건물 [(종류, 주인, 타일 x, 타일 y)]. 사람 것과, 컴퓨터가 들고 있다가 넘겨주는 것을 본다.

    힘이 닿는 자리는 OpenBW 의 is_in_psionic_matrix_range 를 따른다: 파일런에서 가로 8칸, 세로 5칸, 모서리는 깎인다. 주인이 같아야 한다."""
    use, given, pylons, found = {k[0] for k in out if not k[3] and k[1] in ("업그레이드", "기술", "생산")} & POWERED, set(), [], []
    for o in range(0, len(s["TRIG"]) - 2399, 2400):
        for q in range(o + 320, o + 2368, 32):
            act, t = s["TRIG"][q + 26], struct.unpack_from("<H", s["TRIG"], q + 24)[0]
            if act == 48: given |= {t} if t < 228 else POWERED
            elif act in (44, 11) and t == 156:                            # 트리거가 세워 주는 파일런: 누구 것이든 된다고 본다
                l, t_, r, b = struct.unpack_from("<4i", s["MRGN"], (struct.unpack_from("<I", s["TRIG"], q)[0] - 1) * 20)
                pylons.append(((l + r) // 2, (t_ + b) // 2, None))
    placed = [(*struct.unpack_from("<HHH", s["UNIT"], o + 4), s["UNIT"][o + 16]) for o in range(0, len(s["UNIT"]) - 35, 36)]
    pylons += [(x, y, p) for x, y, t, p in placed if t == 156]
    for x, y, t, p in placed:
        if t not in use or not (p in humans or p < 8 and t in given): continue
        if not any(q in (p, None) and abs(x - a) < 256 and abs(y - b) < 160 and abs(x - a) // 32 < (8, 8, 7, 6, 3)[abs(y - b) // 32] for a, b, q in pylons):
            found.append((t, p + 1, x // 32, y // 32))
    return found

def levels(s, out):
    """누를 수 있는 공격·방어·실드 업그레이드 가운데 0 이 아닌 단계에서 시작하는 것과 255 가 아닌 단계에서 막힌 것 {번호: (시작, 최대)}."""
    pu, odd = s["PUPx"], {}
    for (_b, kind, i, why), ps in out.items():
        if why or kind != "업그레이드" or i > 15: continue
        for p in (p - 1 for p in ps):
            top, now = (pu[1464+i], pu[1525+i]) if pu[1586+p*61+i] else (pu[p*61+i], pu[732+p*61+i])
            if now or top != 255: odd[i] = (now, top)
    return odd

def main():
    args = sys.argv[1:]; verbose = "-v" in args; files = [a for a in args if a != "-v"]
    label = {"업그레이드": names("upgrade"), "기술": names("tech"), "쓰는 기술": names("tech"), "생산": names("unit", "types")}; total = 0
    for f in files:
        humans, out, unsure, blocked = reach(load(f)); bad = {k: v for k, v in out.items() if k[3]}; total += len(bad)
        print(f"== {os.path.basename(f)} (사람 {len(humans)}명): 열린 버튼 {len(out)}개, 없앨 것 {len(bad)}개")
        for show, title in ((bad, "없앨 것"),) + (((({k: v for k, v in out.items() if not k[3]}), "남길 것"),) if verbose else ()):
            rows = {}
            for (b, kind, i, why), ps in sorted(show.items()):
                who = "" if len(ps) == len(humans) else " (P" + ",".join(map(str, sorted(ps))) + ")"
                rows.setdefault((label["생산"].get(b, str(b)), kind, why), []).append(label[kind].get(i, str(i)) + who)
            for (b, kind, why), v in rows.items(): print(f"   [{why or title}] {b} {kind}: {', '.join(v)}")
        s = load(f); same = [k for k in out if not k[3] and ((k[1] == "업그레이드" and s["UPGx"][k[2]]) or (k[1] == "기술" and s["TECx"][k[2]]) or (k[1] == "생산" and s["UNIx"][k[2]]))]
        off = dark(s, out, humans); total += len(off)
        for t, p, x, y in off: print(f"   [꺼져 있음] P{p} 의 {label['생산'].get(t, t)} ({x}, {y}): 같은 주인의 파일런이 가까이 없어 버튼이 안 눌린다. 파일런에서 가로 7칸, 세로 2칸 안에 둔다")
        odd = levels(s, out)
        if odd: print("   참고: 0~255 단계가 아닌 공·방업(사용자가 바랐거나 낮게 막을 까닭이 적혀 있지 않으면 0 에서 시작해 255 까지 연다. 요구 건물이 필요하다는 것은 3 에서 시작할 이유가 아니다): "
                      + ", ".join(f"{label['업그레이드'].get(i, i)} {a}~{b}" for i, (a, b) in sorted(odd.items())))
        late = slow(s, out, humans)
        if late: print(f"   참고: 바로 안 끝나는 업그레이드·기술 {len(late)}개(컨셉에 필요한 것이 아니면 1초 안에 끝나게 한다): "
                       + ", ".join(f"{label[k].get(i, i)} {'게임 기본값' if v is None else f'{v:.0f}초'}" for (k, i), v in sorted(late.items())))
        if same: print(f"   참고: 값이 게임 기본값 그대로인 버튼 {len(same)}개(잘못은 아니다. 이 맵에 맞는 값인지 본다): " + ", ".join(sorted({label[k[1]].get(k[2], str(k[2])) for k in same})))
        for (t, i), ps in sorted(blocked.items()):
            print(f"   확인: {label['생산'].get(t, t)}: 원래 쓰는 {label['기술'].get(i, i)} 기술이 사용 불가로 막혀 있다. 일부러 막은 것인지 본다")
        if unsure: print(f"   참고: P{','.join(str(p+1) for p in sorted(unsure))} 은 종류를 특정하지 않고 유닛을 넘겨받는 트리거가 있어 빠진 유닛이 있을 수 있다")
    return 1 if total else 0
if __name__ == "__main__": sys.exit(main())
