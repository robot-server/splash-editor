"""두 맵이 얼마나 같은지 잰다: python3 compare_maps.py 첫맵.scx 둘째맵.scx

같은 레시피로 만든 두 맵, 또는 배운 맵과 새 맵을 견준다. 다른 검사가 쓰는 CHK 읽기 함수도 여기에 있다."""
import collections, os, re, struct, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scmap

def load(path):
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "a.chk")
        subprocess.run([scmap.find_cli(), "chk", path, out], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        with open(out, "rb") as f:
            b = f.read()
    s, p = {}, 0
    while p + 8 <= len(b):
        n = struct.unpack_from("<i", b, p + 4)[0]
        if n < 0:
            break
        k, v = b[p:p+4].decode("latin1"), b[p+8:p+8+n]; s[k] = v + s.get(k, b"")[len(v):]; p += 8 + n  # 같은 섹션이 또 나오면 앞의 것 위에 덮어쓴다
    return s

def table(s):
    t, f, w = (s["STRx"], "I", 4) if "STRx" in s else (s["STR "], "H", 2)
    n = struct.unpack_from("<" + f, t)[0]
    return [t[o:].split(b"\0")[0] for o in struct.unpack_from(f"<{n}{f}", t, w)]

def texts(s):
    out = set()
    for r in table(s):
        try: x = r.decode("utf-8")
        except UnicodeDecodeError: x = r.decode("cp949", "replace")
        x = re.sub(r"[\x00-\x1f\s]+", " ", x).strip()
        if len(re.findall("[가-힣]", x)) >= 2 or len(re.findall("[A-Za-z]", x)) >= 6: out.add(x)
    return out

def units(s):
    u = s.get("UNIT", b""); return collections.Counter(struct.unpack_from("<HHH", u, o + 4) for o in range(0, len(u) - 35, 36))

def locs(s):
    m = s.get("MRGN", b""); r = {struct.unpack_from("<4I", m, o) for o in range(0, len(m) - 19, 20)}
    w, h = struct.unpack("<HH", s["DIM "]); return {x for x in r if any(x) and x != (0, 0, w * 32, h * 32)}

def trigs(s):
    t, tab, out = s.get("TRIG", b""), table(s), collections.Counter()
    for o in range(0, len(t) - 2399, 2400):
        x = bytearray(t[o:o+2400]); tx = []
        for a in range(64):
            q = 320 + a * 32; i = struct.unpack_from("<I", x, q + 4)[0]
            tx.append(tab[i-1] if 0 < i <= len(tab) else b""); x[q+4:q+12] = b"\0" * 8
        out[bytes(x), tuple(tx)] += 1
    return out

def main():
    a, b = load(sys.argv[1]), load(sys.argv[2])
    same = texts(a) & texts(b); print(f"글: 둘째 맵 {len(texts(b))}개 중 똑같은 것 {len(same)}개")
    for x in sorted(same)[:20]: print("   ", x[:80])
    for name, f in (("유닛 배치(종류·좌표)", units), ("트리거", trigs)):
        x, y = f(a), f(b); print(f"{name}: 둘째 맵 {sum(y.values())}개 중 똑같은 것 {sum((x & y).values())}개")
    x, y = locs(a), locs(b); print(f"로케이션 상자: 둘째 맵 {len(y)}개 중 똑같은 것 {len(x & y)}개")
    print("맵 크기:", *(struct.unpack("<HH", s["DIM "]) for s in (a, b)))
    if a["DIM "] == b["DIM "] and a["ERA "] == b["ERA "]:
        n = min(len(a["MTXM"]), len(b["MTXM"])) // 2
        x, y = (struct.unpack_from(f"<{n}H", s["MTXM"]) for s in (a, b))
        print(f"지형 타일: 같은 자리에 같은 묶음 {sum(p >> 4 == q >> 4 for p, q in zip(x, y)) * 100 // n}%")
    else: print("지형 타일: 크기나 타일셋이 달라 겹치지 않음")


if __name__ == "__main__":
    main()
