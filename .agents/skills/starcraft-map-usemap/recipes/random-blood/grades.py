"""선택 항목 `options.eud_grades`: 영웅 등급마다 공격 간격과 사거리가 다르다. 설계에 적었을 때만 켜지고, 켜면 맵이 EUD 를 쓴다.

판이 시작할 때 게임의 무기 표(weapons.dat)와 유닛 표(units.dat)를 한 번 고친다. 표는 무기와 유닛 종류마다 하나라
모든 플레이어와 컴퓨터에게 똑같이 먹는다. 그래서 고칠 무기를 다른 유닛이 함께 쓰면 거절한다.

수치와 글은 모두 설계에서 온다. 칸의 뜻과 켤 때, 게임에서 확인할 것은 NOTES.md 의 "선택 항목" 에 있다.
"""
from __future__ import annotations

import copy
import re
import statistics

from design import SIEGED, Problems, bodies, drawable, fighters, guns_of, show_names

# 고치는 표: (첫 주소, 한 칸의 바이트 수). 이름은 splash-cli eud offsets 와 같다
TABLES = {"cooldown": (0x00656FB8, 1), "maxRange": (0x00657470, 4), "seekRange": (0x00662DB8, 1)}
DEATHS = 0x0058A364
LEAST, MOST = 5, 250         # 게임이 공격 간격을 이 안으로 자른다 (프레임)
GUN = 64                     # 사거리가 이만큼(픽셀)은 되어야 총이나 포로 본다. 근접 무기는 늘리면 허공을 치고, 화염은 제 앞만 태워 안 맞는다
FARTHEST = 12                # 시즈 모드와 같은 거리 (타일)
# 공중에만 쏘는 무기의 간격. unit-stats 가 공중 무기의 간격은 안 내서 설치본의 weapons.dat 에서 옮겼다
AIR_COOLDOWN = {8: 22, 10: 22, 16: 30, 18: 30, 20: 30, 22: 30, 24: 22, 74: 22, 76: 22, 115: 22}
# 무기 표에는 없지만 게임이 더해 주는 사거리 (타일). 앞의 넷은 사거리 업그레이드이고 이 맵에서는 끝난 것으로 둔다
BUILT_IN = {0: 1, 38: 1, 66: 2, 8: 3, 67: 2, 10: 3}
ACTIONS = 60                 # 트리거 하나에 넣는 동작 수 (64개까지 된다)

FORMAT = [
    ("options.eud_grades", "칸?", 0, 0, "", "영웅 등급마다 공격 간격과 사거리가 다르다. **EUD 를 쓴다**"),
    ("options.eud_grades.grades", "목록", 2, 4, "개", "1등급부터 하나씩. 영웅의 등급 수와 같게"),
    ("options.eud_grades.grades[]", "칸", 0, 0, "", "등급 하나"),
    ("options.eud_grades.grades[].interval", "정수", 50, 300, "%", "공격 간격. 원래의 몇 %인가. 100 보다 작으면 빨리 때린다"),
    ("options.eud_grades.grades[].range", "정수", -3, 6, "타일", "사거리에 더하는 칸. 원래 사거리가 두 칸은 되는 무기만 바뀐다"),
    ("options.eud_grades.grades[].damage", "정수?", 40, 300, "%", "한 방의 피해. 원래의 몇 %인가. 빼면 100. EUD 가 아니라 맵의 유닛 설정에 적는다"),
    ("options.eud_grades.grades[].note", "글", 2, 30, "자", "이 등급이 어떻게 다른지. 영웅을 뽑을 때와 임무 목표에 나온다"),
    ("options.eud_grades.grades[].note_close", "글?", 2, 30, "자", "사거리가 안 바뀌는 영웅(근접, 화염)을 뽑았을 때 대신 나올 글. `range` 가 0 이 아니고 그런 영웅이 있으면 꼭 적는다"),
    ("options.eud_grades.text", "칸", 0, 0, "", "새로 생기는 글. 뼈대나 팀전의 글 뒤에 붙는다"),
    ("options.eud_grades.text.description", "글", 5, 60, "자", "맵 설명 뒤에 붙는다. EUD 를 쓴다고 적는다"),
    ("options.eud_grades.text.objectives", "글", 5, 160, "자", "임무 목표 뒤에 붙는다. 들어갈 값: `{grades}`"),
    ("options.eud_grades.text.grade", "글", 5, 40, "자", "`{grades}` 의 한 줄. 들어갈 값: `{rank}` `{note}`"),
    ("options.eud_grades.text.hero", "글", 5, 40, "자", "영웅을 뽑았을 때의 설명. 들어갈 값: `{note}`(영웅) `{grade}`(등급)"),
    ("options.eud_grades.text.briefing", "글", 5, 90, "자", "시작 전 안내 뒤에 붙는 한 줄"),
]
MUST = {"objectives": {"grades"}, "grade": {"rank", "note"}, "hero": {"note", "grade"}}


def spec(design: dict) -> dict | None:
    return design.get("options", {}).get("eud_grades")


def of(design: dict, tier: int) -> dict | None:
    """이 등급의 칸. 꺼져 있으면 None."""
    e = spec(design)
    return e["grades"][tier - 1] if e and tier <= len(e["grades"]) else None


def base(stats: dict, gun: int) -> tuple[int, int] | None:
    """무기의 원래 (사거리 픽셀, 공격 간격 프레임)."""
    for row in stats.values():
        if row["ground_weapon"] == gun:
            return row["ground_range"], row["ground_cooldown"]
    for row in stats.values():
        if row["air_weapon"] == gun and gun in AIR_COOLDOWN:
            return row["air_range"], AIR_COOLDOWN[gun]
    return None


def interval(frames: int, grade: dict) -> int:
    return round(frames * grade["interval"] / 100)


def reach(stats: dict, uid: int) -> bool:
    """사거리를 바꿀 수 있는 무기를 든 유닛인지."""
    found = [base(stats, g) for g in guns_of(stats, uid) if g is not None]
    return bool(found) and all(v and v[0] >= GUN for v in found)


def dress(design: dict) -> dict:
    """켰을 때의 피해와 글을 넣은 설계. design.dress 만 부른다."""
    e = spec(design)
    if not e:
        return design
    design = copy.deepcopy(design)
    e, text, heroes = spec(design), design["text"], design["units"]["heroes"]
    for h in heroes.values():
        g = of(design, h.get("tier", 0)) if "tier" in h else None
        if g:
            if "damage" in h:
                h["damage"] = max(1, round(h["damage"] * g.get("damage", 100) / 100))
            h["bonus"] = round(h.get("bonus", 1) * g.get("damage", 100) / 100) or min(1, h.get("bonus", 1))
    for slot, gap in (("description", " "), ("objectives", "\n\n")):
        text[slot] += gap + e["text"][slot]
    text["briefing"].append(e["text"]["briefing"])
    e["dressed"] = True
    return design


def fill(design: dict) -> dict:
    """켰을 때 어느 글에나 쓸 수 있는 값."""
    e = spec(design)
    if not e:
        return {}
    try:
        lines = [e["text"]["grade"].format(rank=rank, note=g["note"]) for rank, g in zip(design["text"]["ranks"], e["grades"])]
    except (KeyError, ValueError, IndexError):      # 틀린 자리표는 text_rows 가 알린다
        lines = []
    return {"grades": "\n".join(lines)}


def hero_note(design: dict, stats: dict, uid: int, hero: dict) -> str:
    """영웅을 뽑았을 때 보일 설명. 사거리가 그대로인 영웅에게 사거리가 길다고 하지 않는다."""
    g = of(design, hero["tier"]) if "tier" in hero else None
    if not g:
        return hero["note"]
    note = g["note"] if not g["range"] or reach(stats, uid) else g["note_close"]
    return spec(design)["text"]["hero"].format(note=hero["note"], grade=note)


def tell_heroes(design: dict, stats: dict, ids: dict) -> dict:
    """영웅마다 뽑았을 때의 설명을 채운 설계."""
    if not spec(design):
        return design
    design = copy.deepcopy(design)
    for role, h in design["units"]["heroes"].items():
        h["note"] = hero_note(design, stats, ids[role], h)
    return design


def text_rows(design: dict) -> list:
    """design.check_text 가 볼 줄: (칸, 글, 꼭 들어갈 값, 더 쓸 수 있는 값)."""
    e = spec(design)
    return [(f"options.eud_grades.text.{slot}", line, MUST.get(slot, ()), MUST.get(slot, set()))
            for slot, line in e["text"].items()] if e else []


def changes(design: dict, stats: dict, ids: dict) -> tuple[dict, dict, dict]:
    """무기마다 새 간격과 새 사거리, 유닛마다 새로 찾는 거리. ({무기: 프레임}, {무기: 픽셀}, {유닛 번호: 타일})"""
    cool, far, seek = {}, {}, {}
    heroes = design["units"]["heroes"]
    for role, uid, _ in bodies(design["units"], ids):
        g = of(design, heroes[role]["tier"]) if role in heroes and "tier" in heroes[role] else None
        if not g:
            continue
        guns = [n for n in dict.fromkeys(guns_of(stats, uid)) if n is not None and base(stats, n)]
        for n in guns:
            if g["interval"] != 100:
                cool[n] = interval(base(stats, n)[1], g)
        # 시즈 모드는 이미 가장 멀리 쏜다
        if g["range"] and uid not in SIEGED.values() and reach(stats, uid):
            for n in guns:
                far[n] = base(stats, n)[0] + 32 * g["range"]
            # 스스로 적을 찾는 거리. 포탑이 따로인 유닛은 둘 다 적는다. 게임은 시작할 때 이 값을 사거리에 맞춰 두므로 다시 맞춰 준다
            body = [uid, *([stats[str(uid)]["subunit1"]] if str(stats[str(uid)]["subunit1"]) in stats else [])]
            wide = max(stats[str(body[-1])]["target_range"], *(far[n] // 32 for n in guns))
            seek.update(dict.fromkeys(body, wide))
    return cool, far, seek


def memory(design: dict, stats: dict, ids: dict) -> list[tuple[str, int, int, int, int]]:
    """바꿀 자리: [(표 이름, 번호, EPD, 값, 마스크)]. 한 주소에 넷이 들어 있는 표는 그 칸만 고른다."""
    out = []
    for name, row in zip(TABLES, changes(design, stats, ids) if spec(design) else ()):
        first, size = TABLES[name]
        for n, value in sorted(row.items()):
            at = first + size * n
            shift = at % 4 * 8
            out.append((name, n, (at - at % 4 - DEATHS) // 4, value << shift, (2 ** (8 * size) - 1) << shift))
    return out


def triggers(design: dict, stats: dict, ids: dict) -> list[str]:
    """시작할 때 한 번 적는다. 어느 자리가 비어도 적히게 모두가 적는다. 같은 값을 다시 적어도 그대로다."""
    from recipe import trig
    rows = [f"Set Memory Masked({epd}, Set To, {value}, {mask})" for _, _, epd, value, mask in memory(design, stats, ids)]
    everyone = [f"Player {i}" for i in range(1, (design["players"]["humans"] + design["players"]["computers"]) + 1)]
    return [trig(everyone, ["Always()"], rows[i:i + ACTIONS], keep=False) for i in range(0, len(rows), ACTIONS)]


def clash(design: dict, stats: dict, ids: dict, more: list[tuple[str, str]] = ()) -> Problems:
    """고칠 무기를 함께 쓰는 다른 유닛. more 는 더 얹은 [(칸, 유닛 이름)]."""
    p, units = Problems("선택 항목"), design["units"]
    if not spec(design):
        return p
    by_name, names = {row["name"]: int(n) for n, row in stats.items()}, show_names(design)
    owner = {}
    for role, uid, _ in bodies(units, ids):
        if role in units["heroes"]:
            for g in {*guns_of(stats, uid)} - {None}:
                owner.setdefault(g, (role, uid))
    others = [(f"units.squads.{r}.unit", uid) for r, uid, _ in bodies(units, ids) if r in units["squads"]]
    others += [(f"units.heroes.{r}.unit", uid) for r, uid, _ in bodies(units, ids) if r in units["heroes"]]
    others += [(f"units.build[{i}].unit", by_name[b["unit"]]) for i, b in enumerate(units["build"], 1) if b["unit"] in by_name]
    others += [(at, by_name[name]) for at, name in more if name in by_name]
    mine = {uid for role, uid, _ in bodies(units, ids) if role in units["heroes"]}
    for at, uid in others:
        for g in {*guns_of(stats, uid)} & {*owner}:
            role, first = owner[g]
            p.need(uid == first or (uid in mine and at.startswith(f"units.heroes.{role}.")), at,
                   f"{stats[str(uid)]['name']} 이 영웅 {names[role]} 과 같은 무기를 씁니다. 공격 간격과 사거리는 무기마다 "
                   "하나라 함께 바뀝니다. 한쪽을 다른 유닛으로 바꾸세요")
    return p


def check(design: dict, stats: dict, ids: dict) -> Problems:
    """형식과 명단을 지난 설계의 등급 칸이 말이 되는지 본다."""
    p, e = Problems("선택 항목"), spec(design)
    if not e:
        return p
    at, grades, heroes, names = "options.eud_grades.", e["grades"], design["units"]["heroes"], show_names(design)
    lost = [r for r, h in heroes.items() if "tier" not in h]
    if not p.need(heroes and not lost and "draw" in design["rules"], "options.eud_grades", "영웅 뽑기(rules.draw)가 있고 모든 영웅에 tier 가 있어야 합니다"
                  + (f" (없는 것: {', '.join(lost)})" if lost else "")):
        return p
    tiers = max(h["tier"] for h in heroes.values())
    if not p.need(len(grades) == tiers, at + "grades", f"영웅이 {tiers}등급까지 있으니 {tiers}개여야 합니다 (지금 {len(grades)}개)"):
        return p
    p.need("EUD" in e["text"]["description"], at + "text.description", "EUD 를 쓴다고 적으세요. 맵을 받는 사람이 알아야 합니다")
    for i, a in enumerate(grades):
        for j, b in enumerate(grades[:i]):
            p.need(abs(a["interval"] - b["interval"]) >= 15 or a["range"] != b["range"], f"{at}grades[{i + 1}]",
                   f"{j + 1}등급과 거의 같아 알아챌 수 없습니다. interval 을 15 이상 벌리거나 range 를 다르게 하세요")
    p.need(any(g["interval"] != 100 or g["range"] for g in grades), at + "grades", "바뀌는 것이 하나도 없습니다")
    if len(ids) < len(fighters(design["units"])):
        return p
    import unit_facts
    for r, h in heroes.items():
        why = "무기가 없어" if guns_of(stats, ids[r]) == (None, None) else "탄을 쏘아" if h["unit"] in unit_facts.AMMO else "한 번 때리면 죽어" if h["unit"] in unit_facts.DIES else None
        p.need(not why, f"units.heroes.{r}.unit", f"{names[r]} 은 {why} 공격 간격을 바꿀 수 없습니다. 다른 유닛을 쓰거나 이 항목을 끄세요")
    if p:
        return p
    p += clash(design, stats, ids)
    for t, g in enumerate(grades, 1):
        here = f"{at}grades[{t}]"
        mine = {r: ids[r] for r, h in heroes.items() if h["tier"] == t}
        guns = {r: [n for u in (uid, SIEGED.get(uid)) if u is not None for n in {*guns_of(stats, u)} - {None}] for r, uid in mine.items()}
        for role, nums in guns.items():
            for n in nums:
                if not p.need(base(stats, n), f"units.heroes.{role}.unit", f"무기({n}번)의 원래 공격 간격을 몰라 바꿀 수 없습니다. "
                              "다른 유닛을 쓰세요"):
                    continue
                wide, frames = base(stats, n)
                new = interval(frames, g)
                p.need(LEAST <= new <= MOST, here + ".interval", f"{names[role]} 의 공격 간격이 {new}프레임이 되는데 게임이 "
                       f"{LEAST}~{MOST} 으로 자릅니다. {g['interval']}% 가 그대로 안 먹습니다")
                if g["range"] and reach(stats, mine[role]) and n in {*guns_of(stats, mine[role])}:
                    far = wide / 32 + g["range"] + BUILT_IN.get(n, 0)
                    p.need(GUN / 32 <= wide / 32 + g["range"] and far <= FARTHEST, here + ".range",
                           f"{names[role]} 의 사거리가 {far:.0f}칸이 됩니다 ({GUN // 32}~{FARTHEST}칸. 게임이 더해 주는 {BUILT_IN.get(n, 0)}칸 포함)")
        if g["range"]:
            far = [r for r in drawable(design["units"], t) if reach(stats, ids[r])]
            p.need(far, here + ".range", "이 등급에서 뽑는 영웅이 모두 근접이나 화염이라 사거리가 안 바뀝니다. 0 으로 두거나 총 쏘는 영웅을 넣으세요")
            near = [names[r] for r, uid in mine.items() if not reach(stats, uid)]
            p.need(not near or "note_close" in g, here + ".note_close", f"사거리가 그대로인 영웅이 있습니다: {', '.join(near)}. 이들에게 보일 글을 적으세요")
        else:
            p.need("note_close" not in g, here + ".note_close", "range 가 0 이면 쓰이지 않습니다. 빼세요")
    return p


def check_saved(cli, design: dict, stats: dict, ids: dict) -> Problems:
    """저장한 맵의 EUD 가 적기로 한 자리뿐인지, 정적 진단을 지나는지 본다."""
    p = Problems("저장한 맵")
    found = re.findall(r"SetMemoryMasked\(0x([0-9A-F]+), SetTo, (\d+), 0x([0-9A-F]+)\)", cli.run("eud", "list", cli.path))
    want = sorted((DEATHS + 4 * epd, value, mask) for _, _, epd, value, mask in memory(design, stats, ids))
    p.need(sorted((int(a, 16), int(v), int(m, 16)) for a, v, m in found) == want, "options.eud_grades",
           f"맵에 든 EUD {len(found)}자리가 적으려던 {len(want)}자리와 다릅니다")
    cli.run("eud", "check", cli.path)       # 안 되는 자리가 있으면 여기서 멈춘다
    return p


def report(design: dict, stats: dict, ids: dict) -> list[str]:
    """만들 때 화면에 알릴 줄. EUD 를 쓴다는 것과 영웅마다 달라지는 값."""
    e = spec(design)
    if not e:
        return []
    cool, far, seek = changes(design, stats, ids)
    names, out = show_names(design), [f"이 맵은 EUD 를 씁니다(eud_grades). 시작할 때 무기 표의 공격 간격 {len(cool)}자리와 사거리 {len(far)}자리, "
                                      f"유닛 표의 찾는 거리 {len(seek)}자리를 한 번 바꿉니다. 게임 판본을 타니 대상 게임에서 해 보세요"]
    for t, rank in enumerate(design["text"]["ranks"][:len(e["grades"])], 1):
        row = []
        for r, h in design["units"]["heroes"].items():
            if h["tier"] == t:
                n = next(g for g in guns_of(stats, ids[r]) if g is not None)
                wide, frames = base(stats, n)
                new = [f"간격 {frames}→{cool[n]}"] if n in cool else []
                new += [f"사거리 {wide // 32}→{far[n] // 32}칸"] if n in far else []
                if new:
                    row.append(f"{names[r]} {' '.join(new)}")
        out.append(f"  {rank}: " + (", ".join(row) or "그대로"))
    return out


def power(world, tier: int) -> tuple[float, float]:
    """이 등급 영웅 하나가 기본 유닛에게 주는 초당 피해와 벙커에 주는 초당 피해 (뽑는 영웅의 평균)."""
    pool = world.pools[tier - 1]
    return (statistics.fmean(statistics.fmean(world.vs[k, s] for s in world.squads) for k in pool),
            statistics.fmean(world.siege[k] for k in pool))
