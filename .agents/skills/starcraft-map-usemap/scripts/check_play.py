"""게임에서 해 보고 찾은 버그와 같은 것이 있는지 본다: python3 check_play.py 맵.scx ...

1 크리터를 사람이 갖는다(가만히 두면 돌아다닌다)  2 처음부터 놓인 컴퓨터 유닛과 트리거로만 동맹을 맺는다(그 전에 때린다)
3 변태할 수 있는 유닛이 있는데 Command·Bring 의 Exactly 0 으로 센다(알이나 고치인 동안 없는 것으로 본다)"""
import os, struct, sys, collections
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_maps import load
CRIT = {89, 90, 93, 94, 95, 96}; MORPH = {38: 103, 43: 44}
def look(p):
    s = load(p); own = s["OWNR"]; T = s.get("TRIG", b""); U = s.get("UNIT", b""); F = s.get("FORC", b"\0" * 20); hum = {i for i in range(8) if own[i] == 6}
    here = collections.Counter((U[o + 16], struct.unpack_from("<H", U, o + 8)[0]) for o in range(0, len(U) - 35, 36))
    crit = {(u, "처음부터") for (o, u), _ in here.items() if o in hum and u in CRIT}; ally = set(); zero = collections.Counter(); made = {u for (o, u) in here if o in hum}
    for t in range(0, len(T) - 2399, 2400):
        run = {i for i in range(8) if T[t + 2372 + i]} | {i for g in range(4) if T[t + 2372 + 18 + g] for i in range(8) if F[i] == g} | (set(range(8)) if T[t + 2372 + 17] else set())
        who = lambda g: {g} if g < 8 else run if g == 13 else set(range(8)) if g == 17 else {i for i in range(8) if F[i] == g - 18} if 18 <= g <= 21 else set(range(8)) if g in (14, 15, 16) else set()
        acts = [(T[a + 26], struct.unpack_from("<I", T, a + 16)[0], struct.unpack_from("<H", T, a + 24)[0], T[a + 27]) for a in range(t + 320, t + 2368, 32)]
        for k, g, u, m in acts:
            if k in (11, 44) and who(g) & hum:
                made.add(u)
                if u in CRIT: crit.add((u, "트리거"))
            if k == 57 and u in (1, 2):
                for a in run:
                    for b in who(g):
                        if a != b and (a in hum) != (b in hum): ally.add(b if a in hum else a)
        for c in range(t, t + 320, 20):
            k, m, n, u = T[c + 15], T[c + 14], struct.unpack_from("<I", T, c + 8)[0], struct.unpack_from("<H", T, c + 12)[0]
            if k in (2, 3) and m == 10 and n == 0 and (u in MORPH or u >= 229) and who(struct.unpack_from("<I", T, c + 4)[0]) & hum:
                zero[u, "패배" if any(x[0] == 2 for x in acts) else "다른 일"] += 1
    ally = {b: dict(collections.Counter(u for (o, u), n in here.items() if o == b for _ in range(n))) for b in ally if b not in hum and own[b] == 5}
    P = s.get("PUNI", b""); can = {m for m, to in MORPH.items() if m in made and any(P[228 * h + to] if not P[228 * 13 + 228 * h + to] else P[228 * 12 + to] for h in hum)} if P else set()
    return crit, {b: v for b, v in ally.items() if v}, {k: n for k, n in zero.items()} if can else {}, can
if __name__ == "__main__":
    for p in sys.argv[1:]:
        c, a, z, m = look(p); print(os.path.basename(p), "|", "크리터", sorted(c) or "-", "| 트리거 동맹인 컴퓨터의 처음 유닛", {b: list(v.items())[:14] for b, v in a.items()} or "-", "| 변태 가능", sorted(m) or "-", "Exactly 0:", z or "-")
