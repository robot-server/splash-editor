"""지은 유닛 이름이 게임에 나오는지 본다: python3 check_names.py 맵.scx ...

UNIx 의 "기본값 사용" 이 켜진 유닛은 게임이 이름까지 건너뛴다. 이름을 적었는데 기본값이 켜져 있으면 원래 이름이 나온다.
맵에 놓였거나 트리거가 만드는 유닛만 센다. 하나라도 있으면 1 로 끝난다."""
import os, re, struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_maps import load, table


def hidden(path):
    s = load(path); x = s.get("UNIx") or s.get("UNIS"); tab = table(s); used = set()
    u = s.get("UNIT", b"")
    for o in range(0, len(u) - 35, 36): used.add(struct.unpack_from("<H", u, o + 8)[0])
    t = s.get("TRIG", b"")
    for o in range(0, len(t) - 2399, 2400):
        for a in range(64):
            q = o + 320 + a * 32
            if t[q + 26] in (11, 44): used.add(struct.unpack_from("<H", t, q + 24)[0])
    out = []
    for i in range(228):
        n = struct.unpack_from("<H", x, 228 * 14 + i * 2)[0]
        if n and i in used and x[i]:
            r = tab[n - 1] if n <= len(tab) else b""
            try: v = r.decode("utf-8")
            except UnicodeDecodeError: v = r.decode("cp949", "replace")
            out.append((i, re.sub(r"[\x00-\x1f]", "", v)))
    return out

if __name__ == "__main__":
    bad = 0
    for p in sys.argv[1:]:
        h = hidden(p); bad += bool(h)
        print(f"{os.path.basename(p)}: 안 나오는 이름 {len(h)}개" + ("" if not h else "  " + ", ".join(f"{i} {v}" for i, v in h)))
    sys.exit(bool(bad))
