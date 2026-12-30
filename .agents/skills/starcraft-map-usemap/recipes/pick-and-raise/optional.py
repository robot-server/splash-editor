"""설계의 `options` 에 적었을 때만 켜지는 요소: 합체 영웅(`merge`)과 돈 내고 회복(`heal`).

적지 않으면 여기 있는 것은 하나도 쓰이지 않고 맵은 바이트까지 예전과 같다. 칸의 뜻과 켤 때는
NOTES.md 의 "선택 항목" 에 있다. 유닛, 자리, 값, 글은 모두 설계에서 온다.
"""
from __future__ import annotations

import math
import re

import balance
import bw
import terrain

SIZE = [5, 4]              # 합체 자리의 크기(타일). 비콘(3x2)보다 조금 넓어야 여러 기가 올라선다
WAIT = 2                   # 합체 자리에 서서 기다리는 초. 안내를 읽고 물러설 틈이다
TRIED = 1_000_000          # 합체 숫자 칸이 이보다 크면 "방금 만들어 봤다" 는 표시다. 기다린 박자로는 안 닿는다
BEACONS = range(194, 200)
BODY = {1: 22, 2: 30}      # 덩치마다 자리를 먹는 너비(픽셀). 나머지는 40
SPEC = {"unit", "name", "of", "price", "limit", "hp", "shields", "armor", "damage", "air_damage", "bonus", "caster"}
FIELDS = {                 # 요소 → (꼭 적을 칸, 빼도 되는 칸)
    "merge": ({"at", "marker", "name", "into", "text"}, {"size", "seconds"}),
    "heal": ({"unit", "name", "price", "time", "every", "text"}, set())}
TEXTS = {                  # 글 칸 → 꼭 들어가야 하는 값
    "merge": {"head": (), "line": ("parts", "unit", "price"), "part": ("unit", "n"), "plus": (), "made": ("unit",), "full": (),
              "tip": (), "objective": ()},
    "heal": {"done": (), "wait": (), "ready": (), "tip": ("unit", "price"), "objective": ("unit", "price")}}
MAY = {"heal": {"unit", "price", "every"}}      # 어느 글에나 써도 되는 값


def on(design, name) -> dict | None:
    return design.get("options", {}).get(name)


def _strings(x):
    return [x] if isinstance(x, str) else [s for v in (x.values() if isinstance(x, dict) else x) for s in _strings(v)]


def words(design) -> list[str]:
    """요소의 글과 이름. 글 검사가 함께 본다."""
    out = []
    for o in design.get("options", {}).values():
        out += [o["name"], *_strings(o["text"]), *(s["name"] for s in o.get("into", {}).values())]
    return out


# ---------------------------------------------------------------- 읽기

def _number(x, lo, hi, whole=True):
    return isinstance(x, int if whole else (int, float)) and not isinstance(x, bool) and lo <= x <= hi


def _pair(x, lo, hi):
    return isinstance(x, list) and len(x) == 2 and all(_number(v, lo, hi, False) for v in x)


def shape_faults(design) -> list[str]:
    """칸 이름과 값의 꼴. 여기서 걸리면 뒤의 검사가 뜻이 없다."""
    out, opts = [], design["options"]
    bad = out.append
    if not isinstance(opts, dict):
        return ["options 는 {\"merge\": {...}, \"heal\": {...}} 꼴로 적습니다."]
    for name, o in opts.items():
        if name not in FIELDS:
            bad(f"options.{name} 은 없는 선택 항목입니다. 쓸 수 있는 것: {', '.join(FIELDS)}")
            continue
        if not isinstance(o, dict):
            bad(f"options.{name} 에 칸을 적어 주세요. 끄려면 options 에서 지우세요.")
            continue
        must, may = FIELDS[name]
        if must - set(o):
            bad(f"options.{name} 에 빠진 칸이 있습니다: {', '.join(sorted(must - set(o)))}")
        if set(o) - must - may:
            bad(f"options.{name} 에 모르는 칸이 있습니다: {', '.join(sorted(set(o) - must - may))}")
        if "name" in o and not (isinstance(o["name"], str) and o["name"].strip()):
            bad(f"options.{name}.name 에 화면에 보일 이름을 적어 주세요.")
        _text_faults(name, o.get("text", {}), bad)
    if out:
        return out
    m, h = opts.get("merge"), opts.get("heal")
    if m:
        if not _pair(m["at"], 0, 256):
            bad("options.merge.at 은 합체 비콘의 자리 [x, y](타일)입니다. 본진 빈터 안에 두세요.")
        if not _pair(m.get("size", SIZE), 3, 8):
            bad("options.merge.size 는 [가로, 세로] 3~8타일입니다.")
        if not _number(m.get("seconds", WAIT), 1, 10):
            bad("options.merge.seconds 는 올라서서 기다리는 초이고 1~10 입니다. 안내를 읽고 물러설 틈입니다.")
        if not isinstance(m["into"], dict) or not 1 <= len(m["into"]) <= 6:
            bad("options.merge.into 에 합체 결과를 1~6가지 적어 주세요.")
            return out
        for k, s in m["into"].items():
            at = f"options.merge.into.{k}"
            if not isinstance(s, dict):
                bad(f"{at} 에 칸을 적어 주세요.")
                continue
            lack = {"unit", "name", "of", "price", "hp", "armor"} - set(s)
            if lack or set(s) - SPEC:
                bad(f"{at}: " + "; ".join(t for t in (lack and f"빠진 칸 {', '.join(sorted(lack))}", set(s) - SPEC and
                                                    f"모르는 칸 {', '.join(sorted(set(s) - SPEC))}") if t))
                continue
            if not (isinstance(s["name"], str) and s["name"].strip()):
                bad(f"{at}.name 에 화면에 보일 이름을 적어 주세요.")
            for part, lo, hi in (("price", 0, 65535), ("hp", 1, 9999), ("shields", 0, 9999), ("armor", 0, 255),
                                 ("damage", 0, 9999), ("air_damage", 0, 9999), ("bonus", 0, 9999), ("limit", 1, 3)):
                if part in s and not _number(s[part], lo, hi):
                    bad(f"{at}.{part} 는 {lo}~{hi} 의 수입니다.")
            if not isinstance(s["of"], dict) or not all(_number(n, 1, 12) for n in s["of"].values()) \
                    or not 2 <= sum(s["of"].values()) <= 12:
                bad(f"{at}.of 는 재료와 마릿수입니다. 모두 합쳐 2~12기로 적으세요. 예: {{\"hydra\": 2}}")
    if h:
        for part, lo, hi, why in (("price", 50, 65535, "공짜로 나으면 본진에 돌아갈 까닭이 없습니다"),
                                  ("time", 1, 30, "뽑는 초입니다"),
                                  ("every", 10, 180, "한 번 낫고 다음까지의 초입니다. 짧으면 연타로 버팁니다")):
            if not _number(h[part], lo, hi):
                bad(f"options.heal.{part} 는 {lo}~{hi} 입니다. {why}.")
    return out


def _text_faults(name, text, bad):
    if not isinstance(text, dict):
        bad(f"options.{name}.text 에 글 칸을 적어 주세요: {', '.join(TEXTS[name])}")
        return
    for k in set(text) - set(TEXTS[name]):
        bad(f"options.{name}.text.{k} 는 없는 글 칸입니다. 쓸 수 있는 칸: {', '.join(TEXTS[name])}")
    for k, need in TEXTS[name].items():
        v = text.get(k)
        if not v or not (isinstance(v, str) or isinstance(v, list) and all(isinstance(s, str) for s in v)):
            bad(f"options.{name}.text.{k} 에 글을 적어 주세요.")
            continue
        used = set(re.findall(r"\{(\w+)", " ".join(_strings(v))))
        if used - set(need) - MAY.get(name, set()):
            bad(f"options.{name}.text.{k} 에 못 쓰는 값이 있습니다: {', '.join(sorted(used - set(need) - MAY.get(name, set())))}")
        if set(need) - used:
            bad(f"options.{name}.text.{k} 에 {{{'}, {'.join(sorted(set(need) - used))}}} 가 들어가야 합니다.")


def read(design, stats, no):
    """유닛 이름을 번호로 바꾸고, 이름과 비콘을 뼈대가 쓰는 칸에 넣는다."""
    if "options" not in design:
        return
    faults = shape_faults(design)
    if faults:
        from scmap import CliError      # recipe.py 가 경로를 잡은 뒤에만 불러올 수 있다
        raise CliError("options 를 읽지 못했습니다.\n  - " + "\n  - ".join(faults))
    units = design["text"]["units"]
    m, h = on(design, "merge"), on(design, "heal")
    if m:
        for k, s in m["into"].items():
            s["unit"] = no(s["unit"], f"options.merge.into.{k}")
            for part in ("shields", "damage"):
                s.setdefault(part, 0)
            units[stats[str(s["unit"])]["name"]] = s["name"]
        design["markers"]["merge"] = no(m["marker"], "options.merge.marker")
    if h:
        h["unit"] = no(h["unit"], "options.heal.unit")
        units[stats[str(h["unit"])]["name"]] = h["name"]


def without(design) -> dict:
    """요소를 모두 끈 같은 설계. 안 써도 깰 수 있는지 볼 때 쓴다."""
    out = {k: v for k, v in design.items() if k != "options"}
    out["markers"] = {k: v for k, v in design["markers"].items() if k != "merge"}
    return out


# ---------------------------------------------------------------- 검사

def faults(d, stats) -> list[str]:
    """자리와 유닛. 뼈대의 유닛 검사(quality._units)가 못 보는 것만 본다."""
    out, table = [], balance.roles(d)
    bad, name = out.append, lambda u: stats[str(u)]["name"]
    m, h = on(d, "merge"), on(d, "heal")
    if m:
        pl, home = d["places"], d["terrain"]["clearings"]["home"]
        (x, y), (w, t) = m["at"], m.get("size", SIZE)
        if any(terrain.edge(home, x + a * w / 2, y + b * t / 2) > 0 for a in (-1, 1) for b in (-1, 1)):
            bad(f"options.merge.at {m['at']} 이 본진 빈터 밖으로 나갑니다. home 안쪽으로 옮기거나 size 를 줄이세요.")
        humans = d["players"]["humans"]
        near = [("영웅 비콘", pl["hero"], 3, 2), ("새 유닛 나오는 자리", pl["yard_exit"], 4, 4),
                *[(f"{p}번 돈 비콘", at, 3, 2) for p, at in enumerate(pl["trade"][:humans], 1) if humans > 1]]
        for what, (a, b), tw, th in near:
            if abs(x - a) < (w + tw) / 2 and abs(y - b) < (t + th) / 2:
                bad(f"options.merge.at 이 {what}({a}, {b})과 겹칩니다. 유닛이 엉뚱한 데 쓰이니 떼어 놓으세요.")
        others = {k: v for k, v in d["markers"].items() if k != "merge"}
        if d["markers"]["merge"] not in BEACONS or d["markers"]["merge"] in others.values():
            bad(f"options.merge.marker 는 markers 에 안 쓴 비콘이어야 합니다({', '.join(name(b) for b in BEACONS if b not in others.values())}).")
        for k, s in m["into"].items():
            at = f"options.merge.into.{k}"
            wrong = [r for r in s["of"] if r not in d["roster"] and r not in {"hero." + n for n in d["heroes"]}]
            if wrong:
                bad(f"{at}.of 에 없는 재료가 있습니다: {', '.join(wrong)}. 뽑는 유닛(roster) 이름이나 hero.이름 을 적으세요.")
                continue
            chiefs = sum(n for r, n in s["of"].items() if r.startswith("hero."))
            if chiefs > 1:
                bad(f"{at}: 영웅은 한 번에 한 명뿐이라 재료로 {chiefs}명을 모을 수 없습니다. 하나만 넣으세요.")
            crowd = sum(n * BODY.get(stats[str(table[r]["unit"])]["size"], 40) ** 2 for r, n in s["of"].items())
            if crowd > w * t * 1024:
                bad(f"{at}: 재료가 합체 자리에 다 못 올라갑니다. size 를 키우거나 마릿수를 줄이세요.")
            need = sum(n * stats[str(table[r]["unit"])]["supply"] for r, n in s["of"].items())
            if need > d["rules"]["supply"] * 2 * .8:
                bad(f"{at}: 재료만으로 인구 {need / 2:g}을 먹습니다(모두 {d['rules']['supply']}). 마릿수를 줄이세요.")
            if s["unit"] in {103, *AMMO}:
                bad(f"{at}: {name(s['unit'])} 는 탄을 따로 사거나 버로우해야 싸웁니다. 다른 유닛으로 바꾸세요.")
            elif not s.get("caster") and (not (balance.gun(stats, s["unit"]) or balance.gun(stats, s["unit"], True))
                                          or not s["damage"] or not s.get("bonus")):
                bad(f"{at}: 무기가 있는 유닛에 damage 와 bonus 를 적어 주세요. 마법만 쓰는 유닛이면 \"caster\": true 를 적으세요.")
            if stats[str(s["unit"])]["staredit_group"] & 0x10:
                bad(f"{at}: 건물로는 합체할 수 없습니다.")
            elif not stats[str(s["unit"])]["staredit_avail"] & 2:
                bad(f"{at}: {name(s['unit'])} 는 트리거로 만들 수 없는 유닛입니다. 다른 유닛으로 바꾸세요.")
            for k2, s2 in m["into"].items():
                if k2 != k and all(s2["of"].get(r, 0) >= n for r, n in s["of"].items()):
                    bad(f"{at} 의 재료가 {k2} 의 재료에 다 들어 있습니다. {k2} 를 모으는 중에 {k} 가 먼저 되니 재료를 가르세요.")
    if h:
        u, row = h["unit"], stats[str(h["unit"])]
        busy = {s["unit"]: k for k, s in table.items()} | {d["walker"]: "walker"}
        built = {s["unit"] for s in d["yard"]}
        if u in busy:
            bad(f"options.heal.unit: {name(u)} 는 이미 {busy[u]} 로 씁니다. 뽑으면 사라지는 유닛이니 안 쓰는 것으로 고르세요.")
        if u in bw.PAIR or u in bw.MORPH or row["flyer"] or row["spellcaster"]:
            bad(f"options.heal.unit: {name(u)} 는 못 씁니다. 하나씩 나오고, 걷고, 마법이 없는 유닛이어야 합니다"
                "(둘씩 나오면 회복도 둘로 나뉘고, 날면 방을 나갑니다). 예: 드론, 프로브")
        elif not makers(u) & built or not bw.has(built, bw.UNIT_NEEDS.get(u, [])):
            need = [name(b) for b in makers(u)] + [name(b) for alt in bw.UNIT_NEEDS.get(u, []) for b in alt]
            bad(f"options.heal.unit: {name(u)} 을 뽑을 수 없습니다. yard 에 필요한 것: {', '.join(need) or '없음(뽑을 수 없는 유닛)'}")
    return out


AMMO = {72, 82, 83, 81}


def makers(unit) -> set:
    return {b for t in (bw.MADE_AT, bw.WORKERS_AT) for b, us in t.items() if unit in us}


PURSES = (4000, 8000, 16000)      # 견줄 부대의 값
WEAK = 90                         # 회복 없이 이만큼(초)도 못 버티면 약한 부대로 친다
SPAM = 15                         # 약한 부대가 한 번(길어야 15분) 나가서 회복을 이만큼 넘게, 곧 1분에 한 번 넘게 누르면 안 된다


def _go(m, z, purse, level, ore, style):
    """값이 정해진 섞은 부대로 그 구역에 한 번 나간다."""
    keys = [k for k, s in m.d["roster"].items() if not s.get("caster")]
    p = balance.Player(m, keys[0])
    p.units = {k: float(max(1, round(purse / len(keys) / m.price(k) * bw.PAIR.get(m.mine[k]["unit"], 1)))) for k in keys}
    p.up, p.ore = dict.fromkeys(m.fight, round(level)), ore
    army = dict(p.units)
    guards = {} if style == "think" else dict(z["guards"])
    return p, army, balance._stay(m.d, m, [p], z, {"guards": guards, "gate": 1.0, "town": 0}, [math.inf], style, 0.0, 1, True)


def outings(d, stats) -> list[dict]:
    """구역과 부대마다, 물결만 잡고 돌아올 때 분당 남는 돈. 오가는 시간, 회복 값, 잃은 유닛 값을 뺀다."""
    m, rate, out = balance.Model(d, stats), d["exchange"]["ore"] / d["exchange"]["score"], []
    for i, z in enumerate(d["zones"]):
        walk = 2 * m.far[z["spot"]] * 32 / (4.5 * balance.FPS)
        for purse in PURSES:
            net = []
            for heals in (0, 4):
                p, army, got = _go(m, z, purse, i * 1.2, m.heal["price"] * heals, "think")
                lost = sum(m.price(k) / bw.PAIR.get(m.mine[k]["unit"], 1) * (n - math.ceil(p.units.get(k, 0) - 1e-6))
                           for k, n in army.items())
                ore = p.score * rate * (got["end"] != "dead") - m.heal["price"] * p.heals - lost
                net.append(ore / (got["time"] + walk) * 60)
            out.append({"spot": z["spot"], "purse": purse, "plain": net[0], "healed": net[1], "used": p.heals})
    return out


def spamming(d, stats) -> list[dict]:
    """약한 부대가 돈 걱정 없이 회복만 누르면 게이트 앞에서 얼마나 버티나.

    회복이 잃은 체력을 모두 되돌린다고 후하게 친다. 수비대만 넘기면 그냥 버티는 부대는 회복을 가끔만
    쓴다. 끝없이 눌러서 버티는 것(`heals` 가 SPAM 을 넘는 것)이 있으면 안 된다.
    """
    m, out = balance.Model(d, stats), []
    for i, z in enumerate(d["zones"]):
        for purse, step in ((2000, .3), (4000, .6), (8000, .6)):
            bare = _go(m, z, purse, i * step, 0, "same+heal")[2]
            if bare["end"] == "clear" or bare["time"] >= WEAK:
                continue
            p, _, got = _go(m, z, purse, i * step, 1e9, "same+heal")
            out.append({"spot": z["spot"], "purse": purse, "bare": bare["time"], "stay": got["time"], "end": got["end"],
                        "heals": p.heals})
    return out


def play_faults(d, stats, thought, tell=None) -> list[str]:
    """요소가 쓸모 있고, 뼈대의 고민을 없애지 않는가. `thought` 는 생각하며 한 판들이다."""
    out = []
    bad = out.append
    if on(d, "merge"):
        for k in on(d, "merge")["into"]:
            used = sum(r["crew"][i].bought.get(("merge", k), 0) > 0 for r in thought for i in range(len(r["crew"])))
            seats = sum(len(r["crew"]) for r in thought)
            if tell:
                tell(f"  합체 {k}: {seats}명 중 {used}명이 만들었다")
            if not used:
                bad(f"options.merge.into.{k} 는 아무도 안 만듭니다. 같은 돈으로 다른 것을 사는 편이 낫습니다. "
                    "price 나 재료 수를 줄이거나 체력·피해를 올리세요.")
    if on(d, "heal"):
        price, cost = on(d, "heal")["price"], list(balance.Model(d, stats).walk_cost.items())
        if tell:
            tell(f"  회복 {price}: 본진에 다녀오면 못 버는 돈 " + ", ".join(f"{s} {c:.0f}" for s, c in cost))
        if price < cost[0][1] * 1.2:
            bad(f"options.heal.price {price} 가 너무 쌉니다. 첫 구역에서도 본진에 다녀오는 것보다 싸서 돌아올 까닭이 없습니다"
                f"({math.ceil(cost[0][1] * 1.2)} 이상).")
        if sum(c > price * 1.2 for _, c in cost) < 2:
            top = sorted((c for _, c in cost), reverse=True)[1]
            bad(f"options.heal.price {price} 가 너무 비쌉니다. 먼 구역에서도 걸어갔다 오는 편이 쌉니다({top / 1.2:.0f} 이하).")
        trips = outings(d, stats)
        gain = [r for r in trips if r["healed"] > r["plain"] * 1.03]
        if tell:
            tell(f"  회복을 써서 분당 버는 돈이 는 나들이: {len(trips)}번 중 {len(gain)}번 ("
                 + ", ".join(f"{r['spot']} {r['purse']}원 부대 +{r['healed'] / max(1, r['plain']) - 1:.0%}" for r in gain) + ")")
        if len(gain) < 2:
            bad("options.heal 을 써도 나아지는 때가 거의 없습니다. price 를 내리거나 every 를 줄이거나 먼 구역의 적을 세게 하세요.")
        worst = max(spamming(d, stats), key=lambda r: r["heals"], default=None)
        if tell and worst:
            tell(f"  약한 부대가 돈 걱정 없이 회복만 누르면: 가장 많이 누른 곳 {worst['spot']} 에서 {worst['heals']}번, {worst['stay']:.0f}초"
                 + (" 버티고 전멸" if worst["end"] == "dead" else ""))
        if worst and worst["heals"] > SPAM:
            bad(f"options.heal.every {on(d, 'heal')['every']}초가 짧습니다. {worst['spot']} 에서 약한 부대가 회복만 {worst['heals']}번 눌러 "
                f"{worst['stay']:.0f}초를 버팁니다. 더 늘리세요.")
    return out
