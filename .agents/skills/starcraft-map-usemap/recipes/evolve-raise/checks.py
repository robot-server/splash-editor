"""설계가 놀 수 있는 것인지 본다. 못 노는 것만 거절하고(Faults), 취향은 알려 주기만 한다(remarks)."""
from __future__ import annotations

import collections
import os
import re

import moves
import recipe
import scmap
import spec
import unit_facts
from recipe import FAMILIES, HIVE, HYDRA, LAB_PLAN, LARVA, NEEDS, SLOTS, SPLIT, find_unit, forms, gun_of

COLORS = {2: "기본색", 3: "노랑", 4: "흰색", 6: "빨강", 7: "초록"}      # 게임 안 글에 쓰는 색 코드
TEXT_LIMIT = 260                              # 한 번에 띄우는 글자 수. 넘으면 화면에서 다 못 읽는다


def check_design(design: dict, stats: dict) -> None:
    """고칠 칸과 까닭을 모두 모아 알려 주고 멈춘다."""
    spec.check_format(design)
    spec.gather(lambda: check_rules(design), lambda: check_units(design, stats), lambda: check_theme(design), lambda: moves.check(design, stats))


# --- 규칙 ---

def check_rules(design: dict) -> None:
    bad = spec.Faults()
    no = lambda where, why: bad.add("규칙", where, why)
    seats, lines, zones, bend = design["seats"], design["lines"], {z["id"]: z for z in design["zones"]}, design.get("bend", {})
    prices, grow, cell, back, goal = design["prices"], design["grow"], design["cell"], design["backstage"], design["goal"]
    homes, known, all_, steps = recipe.births(design), forms(design), recipe.creatures(design), recipe.steps(design)
    if seats < spec.SEATS and "seats" not in bend:
        no("seats", f"빈자리가 {spec.SEATS - seats}개 남습니다. 빼면 {spec.SEATS}명입니다. 사용자가 적은 인원을 바랐으면 그 말을 bend.seats 에 적으세요")
    if more := recipe.upgrades(design):
        if (more["levels"], more["start"]) != (255, 0) and "upgrades" not in bend:
            no("upgrades.levels, upgrades.start", "0단계에서 시작해 255단계까지 여세요. 사람이 세지면 적을 더 세게 하는 것으로 맞춥니다. 사용자가 바랐으면 그 말을 bend.upgrades 에 적으세요")
        if more["price"] + more["step"] * more["levels"] > 65535 or more["start"] >= more["levels"]:
            no("upgrades", "마지막 단계의 값이 65535 를 넘거나 시작 단계가 최대 단계보다 낮지 않습니다")
    if len(design["minutes"]) != 2 or design["minutes"][0] >= design["minutes"][-1]:
        no("minutes", "[짧아도, 길어도] 두 수를 작은 것부터 적으세요")
    # 이기는 길
    kind = goal["kind"]
    for k, need in (("food", "food"), ("apex", "apex"), ("survive", "seconds")):
        if kind == k and need not in goal:
            no(f"goal.{need}", f"goal.kind 가 {k} 면 꼭 적습니다")
        elif kind != k and need in goal:
            no(f"goal.{need}", f"goal.kind 가 {kind} 라 쓰지 않습니다. 빼세요")
    if kind == "boss" and not design.get("bosses"):
        no("bosses", "goal.kind 가 boss 인데 잡을 주인이 없습니다")
    if kind == "survive" and (design["sides"] != "together" or "limit" in design):
        no("goal.kind", "survive 는 함께(together) 버티는 것이고 limit 과 같이 쓰지 못합니다")
    # 갈래
    if not 2 <= len(lines) <= 12 and not (len(lines) == 1 and "one_line" in bend):
        no("lines", f"진화 갈래가 {len(lines)}개입니다. 2~12개여야 무엇을 먹을지 고를 것이 있습니다. 사용자가 바라면 bend.one_line 에 까닭을 적으세요")
    for i, ln in enumerate(lines):
        if not 1 <= len(ln["stages"]) <= 5:
            no(f"lines[{i}].stages", "1~5개입니다")
        if ln.get("fuse") and (len(ln["fuse"]["needs"]) != len(ln["stages"]) or sum(ln["fuse"]["needs"]) < 2):
            no(f"lines[{i}].fuse.needs", f"단계마다 하나씩 {len(ln['stages'])}개를 적고, 모두 더해 2마리 넘게 하세요")
        both = ln["stages"] + ([ln["fuse"]] if ln.get("fuse") else [])
        for low, high in zip(both, both[1:]):
            if high["hp"] <= low["hp"] and high.get("damage", 0) <= low.get("damage", 0):
                no(f"lines[{i}] 의 {high['id']}", f"{low['id']} 보다 hp 나 damage 가운데 하나는 커야 합니다. 돈을 내고 약해집니다")
    if steps:
        n = len(prices.get("evolve", []))
        if n not in (1, steps):
            no("prices.evolve", f"가장 긴 갈래가 {steps}번 진화합니다. 값을 {steps}개 적거나, 모두 같은 값이면 하나만 적으세요 (지금 {n}개)")
        elif grow["how"] == "button" and n > 2:
            no("prices.evolve", "스타게이트의 진화 버튼은 둘뿐입니다. 값을 하나만 적어 버튼 하나로 묶거나 grow.how 를 beacon 으로 하세요")
    elif "evolve" in prices:
        no("prices.evolve", "진화하는 갈래가 없습니다. 빼세요")
    if recipe.fused(design) != ("fuse" in prices):
        no("prices.fuse", "합치는 갈래(lines[].fuse)가 있으면 적고, 없으면 빼세요")
    if grow["how"] == "button" and len(have := recipe.button_units(design)) < (need := (min(2, len(prices.get("evolve", []))) if steps else 0) + 1 + recipe.fused(design)):
        no("grow.how", f"스타게이트 버튼이 {need}개 필요한데 {len(have)}개만 남습니다. 동물이나 심부름꾼이 스타게이트 유닛을 씁니다: "
           f"{', '.join(sorted(set(recipe.BUTTONS.values()) & recipe.spoken(design)))}. beacon 으로 하거나 prices.evolve 를 하나로 묶으세요")
    # 늘리기와 발판
    if cell["clone_how"] == "morph" and find(cell["unit"]) != HYDRA:
        no("cell.clone_how", f"morph 는 러커로 변하는 {HYDRA} 만 됩니다. auto 나 beacon 을 쓰거나 cell.unit 을 바꾸세요")
    need = ({"clone"} if cell["clone_how"] == "beacon" else set()) | \
        ({"breed"} | ({"evolve"} if steps else set()) | ({"fuse"} if recipe.fused(design) else set()) if grow["how"] == "beacon" else set())
    spots = grow.get("spots", {})
    if set(spots) != need:
        no("grow.spots", f"적을 것: {', '.join(sorted(need)) or '없음'} (지금 {', '.join(sorted(spots)) or '없음'})")
    elif "evolve" in need and len(spots["evolve"]) != steps:
        no("grow.spots.evolve", f"진화 단계마다 하나씩 {steps}곳이어야 합니다")
    # 구역과 야생
    if gate := design.get("gate"):
        for a, b in (("in", "back"), ("out", "arrive")):
            if max(abs(p - q) for p, q in zip(gate[a], gate[b])) < 5:
                no(f"gate.{b}", f"gate.{a} 와 너무 가깝습니다. 나오자마자 다시 들어가지 않게 4타일 넘게 떨어뜨리세요")
    if not homes:
        no("zones[].births", "태어날 구역이 하나는 있어야 합니다")
    for i, z in enumerate(design["zones"]):
        if z.get("births") and not (0 < z.get("line", 0) <= len(lines)):
            no(f"zones[{i}].line", f"{z['id']} 에서 태어나 아무 동물도 못 먹으면 될 갈래의 번호를 1~{len(lines)} 로 적으세요")
    ids, reach = [], {z.get("line") for z in homes}
    timely = lambda at, when: None if when == "start" or when.get("stage", 1) <= steps + 1 else \
        no(at, f"stage 는 {steps + 1} 까지입니다 (합친 우두머리는 세지 않습니다)")
    for i, row in enumerate(design["wild"]):
        at = f"wild[{i}]"
        if row["form"] not in all_:
            no(f"{at}.form", f"lines 와 beasts 에 없는 동물입니다: {row['form']}. 있는 것: {', '.join(all_)}")
        elif row.get("from", "start") == "start" and all_[row["form"]]["stage"] == 0:
            reach.add(all_[row["form"]]["line"])
        if row["zone"] not in zones:
            no(f"{at}.zone", f"없는 구역입니다: {row['zone']}. 있는 구역: {', '.join(zones)}")
        elif row.get("pack", 1) * (len(zones[row["zone"]]["dens"]) if row.get("all_dens") else 1) > row["count"]:
            no(f"{at}.count", "한 번에 나오는 수(pack, all_dens 면 굴마다)보다 작아서 한 번도 못 나옵니다")
        timely(f"{at}.from", row.get("from", "start"))
        if recipe.wild_id(row) in ids:
            no(at, f"같은 구역에 같은 동물이 또 있습니다: {recipe.wild_id(row)}. 한 줄로 합치세요")
        ids.append(recipe.wild_id(row))
    if lost := [ln["stages"][0]["id"] for k, ln in enumerate(lines, 1) if k not in reach]:
        no("wild", f"처음부터 나오는 새끼도, 거기로 태어나는 구역도 없어 고를 수 없는 갈래: {', '.join(lost)}. from 이 없는 줄을 넣으세요")
    if unused := [b["id"] for b in design.get("beasts", []) if not any(r["form"] == b["id"] for r in design["wild"])]:
        no("beasts", f"wild 에 안 적어서 안 나옵니다: {', '.join(unused)}")
    for i, b in enumerate(design.get("bosses", [])):
        if w := b.get("wakes"):
            timely(f"bosses[{i}].wakes.from", w["from"])
            if wrong := [z for z in w["route"] if z not in zones]:
                no(f"bosses[{i}].wakes.route", f"없는 구역입니다: {', '.join(wrong)}")
    # 대기실
    many, how = len(homes) > 1, design.get("revive", {})
    if "choose_seconds" in design and not many:
        no("choose_seconds", "태어날 구역이 하나라 고르지 않습니다. 빼세요")
    if design["sides"] == "versus" and "price" in how:
        no("revive.price", "서로 적이라 살려 줄 동료가 없습니다. 빼고 lives 를 쓰세요")
    if "revive" in design and not ("price" in how or "lives" in how):
        no("revive", "price 나 lives 가운데 하나는 적으세요")
    if grow["how"] == "button" and how.get("price", 1e9) < prices["breed"]:
        no("revive.price", f"다 자란 사람에게는 이 먹이를 건네준다. 새끼 값(prices.breed {prices['breed']})보다 적으면 받아도 새끼를 못 칩니다")
    if how.get("where") == "spring" and not design.get("springs"):
        no("revive.where", "샘(springs)이 없습니다")
    if "spring_price" in design and not design.get("springs"):
        no("spring_price", "샘(springs)이 없습니다")
    for key, n in (("choices", len(homes) if many else 0), ("messengers", seats), ("revives", seats if "price" in how else 0), ("labs", seats if grow["how"] == "button" or design.get("upgrades") else 0)):
        if len(back.get(key, [])) != n:
            no(f"backstage.{key}", f"{n}곳이어야 합니다 (지금 {len(back.get(key, []))}곳)" + ("" if n else ". 쓰지 않으니 빼세요"))
    if bool(design.get("upgrades")) != ("yard" in back):
        no("backstage.yard", "upgrades 가 있으면 적고, 없으면 빼세요")
    if "scale" in design and (len(design["scale"]) != seats or design["scale"][0] != 100 or design["scale"] != sorted(design["scale"])):
        no("scale", f"1~{seats}명일 때의 비율 {seats}개를 100 부터 줄지 않게 적으세요")
    if len(ids) + 3 * len(design["prey"]) + 3 * sum("wakes" in b for b in design.get("bosses", [])) + len(design.get("bosses", [])) + 12 + seats + steps > len(set(SLOTS) - recipe.spoken(design)):
        no("wild", f"값을 적어 둘 칸이 모자랍니다. wild {len(ids)}줄, prey {len(design['prey'])}가지를 합쳐 줄이세요")
    bad.stop()


def remarks(design: dict) -> list[str]:
    """거절하지 않고 알려만 주는 것. 일부러 그런 것이면 그대로 둔다."""
    out, homes, all_ = [], {z["id"] for z in recipe.births(design)}, recipe.creatures(design)
    start = [r for r in design["wild"] if r.get("from", "start") == "start"]
    if calm := homes - {r["zone"] for r in start if r["form"] in all_ and all_[r["form"]]["stage"] > 0}:
        out.append(f"태어나는 구역에 나보다 센 동물이 없습니다: {', '.join(sorted(calm))}. 순한 시작을 바란 것이면 그대로 두세요")
    if len(start) == len(design["wild"]) and not any(b.get("wakes") for b in design.get("bosses", [])):
        out.append("나중에 새로 나오는 것이 없습니다. 끝까지 같은 동물만 나옵니다")
    prices = [design["cell"]["clone_food"], design["prices"]["breed"], *design["prices"].get("evolve", [])[:1]]
    if prices != sorted(prices):
        out.append(f"값이 늘리기, 새끼, 진화 차례로 비싸지 않습니다: {prices}. 늘릴지 키울지 고민이 줄 수 있습니다")
    out.append("인원 보정을 껐습니다. 몇 명이 하든 가득 찼을 때의 수가 나옵니다" if design.get("headcount") == "off" else
               "인원 보정을 켰습니다. 지금 있는 사람 수(1명부터)마다 야생의 수: " + " ".join(f"{s:.0%}" for s in recipe.crowd(design)))
    if not design.get("healer") and not design.get("springs"):
        out.append("회복할 곳이 없습니다. 원본은 날아다니는 것(healer) 곁에서 회복합니다")
    if design["sides"] == "versus":
        out.append("서로 싸우는 것은 모의로 재지 못합니다. 혼자 목표까지 가는 시간만 쟀습니다")
    out += unit_notes(design)
    if free := spec.unset(design):
        out.append("안 적어서 기본값으로 둔 칸: " + ", ".join(free))
    return ["알림: " + t for t in out] + [f"푼 검사 {k}: {why}" for k, why in design.get("bend", {}).items()]


# --- 유닛 ---

def find(name: str) -> str:
    return recipe.trigger_name(name)


def taken(design: dict) -> set[str]:
    """이 설계에서 다른 일에 쓰는 유닛."""
    out = {LARVA, HIVE, *LAB_PLAN, *NEEDS.values(), "Protoss Pylon", *recipe.named(design), *recipe.button_units(design).values()}
    return out | ({SPLIT, "Lurker Egg", "Zerg Lurker Egg"} if design["cell"]["clone_how"] == "morph" else set())


def unit_notes(design: dict) -> list[str]:
    """막지 않고 알려만 주는 유닛: 모의가 힘을 잘 못 재거나, 게임에서 봐야 하는 것."""
    table, out = unit_facts.table(), []
    for path, form in recipe.roles(design):
        name = find_unit(table, form["unit"])["name"]
        why = [unit_facts.rough(name)] if unit_facts.rough(name) else []
        why += ["숨어 있어서 서로 시야를 나눠 때리게 했습니다"] if recipe.body(table, form) in recipe.cloaked(design, table) else []
        why += ["나온 지 75초쯤 지나면 저절로 죽습니다"] if name == "Zerg Broodling" else []
        why += ["파일런이 있어야 켜지는 건물이라 밑에 하나씩 겹쳐 두었습니다"] if table[name]["flags"] & 0x80000 else []
        if why:
            out.append(f"{path} {form['unit']}: {', '.join(w.removesuffix('.') for w in why)}. 게임에서 확인하세요")
    return out


def misfit(design: dict, stats: dict, path: str, row: dict, form: dict) -> str | None:
    """이 자리에 쓸 수 없는 유닛이면 까닭. 게임이 막는 것과, 그 자리에서는 놀이가 안 되는 것만 막는다."""
    name, gun, grows, prey = row["name"], gun_of(stats, row), path.startswith("lines"), path.startswith("prey")
    placed, ours = path.startswith("bosses"), path == "cell" or grows
    if name in scmap.CRASHING_UNITS or row["invincible"]:
        return "놓을 수 없는 유닛입니다"
    if stuck := unit_facts.limits(name, "placed" if placed else "create"):
        return " ".join(stuck).rstrip(".")
    if name in taken(design) or recipe.trigger_name(name) in taken(design):
        return "이 맵이 다른 일에 쓰는 유닛입니다"
    still = unit_facts.pace(name) == 0
    if ours and still:
        return "움직이지 못합니다. 먹이를 찾아갈 수 없습니다"
    if form.get("wakes") and still:
        return "움직이지 못하는 주인은 일어나 쳐들어올 수 없습니다. wakes 를 빼세요"
    if not placed and unit_facts.building(name):
        return "건물은 잡아도 킬 점수가 안 올라 누가 먹었는지 알 수 없습니다"
    if (name in unit_facts.DIES or name == "Zerg Broodling") and (ours or path.startswith("bosses") and not path.endswith("guards")):
        return ("나온 지 75초쯤 지나면" if name == "Zerg Broodling" else "한 번 공격하면") + " 저절로 죽습니다. " + ("남는 동물이 없습니다" if ours else "가만히 있어도 이깁니다")
    if ours and gun is None and (path == "cell" or path.endswith("stages[0]")):
        return "지상을 때리는 무기가 없어 아무것도 못 잡습니다"
    if prey and row["flyer"] and gun_of(stats, find_unit(stats, design["cell"]["unit"]), "air") is None:
        return f"날아다녀서 처음 모습({design['cell']['unit']})이 못 때립니다. 공중을 때리는 처음 모습을 쓰거나 땅에 있는 먹이를 쓰세요"
    if row["destroy_score"] < 1 and not placed:
        return "킬 점수가 없어 누가 잡았는지 알 수 없습니다"
    if grows and design.get("upgrades") and recipe.family(stats, form) not in FAMILIES:
        return "공격과 방어 업그레이드를 둘 다 받지 않습니다. 먹이를 쓸 데가 줄어듭니다"
    return None


def picker_fault(design: dict, stats: dict) -> str | None:
    """심부름꾼으로 못 쓰는 까닭."""
    unit = design["backstage"].get("messenger", recipe.MESSENGER)
    try:
        name = find_unit(stats, unit)["name"]
    except ValueError:
        return "없는 이름입니다"
    busy = {recipe.trigger_name(f["unit"]) for _p, f in recipe.roles(design)} | {LARVA, recipe.EYE, SPLIT, "Lurker Egg", *recipe.button_units(design).values()}
    busy |= {recipe.trigger_name(design["healer"]["unit"])} if design.get("healer") else set()
    if stuck := unit_facts.limits(name, "placed"):
        return " ".join(stuck).rstrip(".")
    if recipe.trigger_name(name) in busy or name in busy:
        return "이 맵이 다른 일에 쓰는 유닛입니다. 발판에 올라가면 섞입니다"
    if unit_facts.pace(name) == 0:
        return "움직이지 못해 발판에 올릴 수 없습니다"
    if stats[name]["flyer"]:
        return "날 수 있어 대기실을 나가 굴을 막거나 싸웁니다. 땅에 있는 유닛을 쓰세요"
    if "Critter" in name:
        return "저 혼자 돌아다녀 발판을 밟습니다"
    if name in recipe.WORKERS and recipe.price_tags(design):
        return "일꾼은 값을 보여 주는 미네랄을 캐 버립니다"
    return None


def check_units(design: dict, stats: dict) -> None:
    """놀이가 깨지는 유닛을 까닭과 함께 막는다. 같은 유닛이나 무기를 두 번 쓰면 마지막에 적은 값만 맵에 남으므로 막는다."""
    bad, users, guns, fit = spec.Faults(), {}, {}, {}
    for path, form in recipe.roles(design):
        no = lambda why: bad.add("유닛", f"{path}.unit ({form['id']})", f"{form['unit']}: {why}")
        try:
            row = find_unit(stats, form["unit"])
        except ValueError:
            no("없는 이름입니다. NOTES.md 의 유닛 표나 splash-cli unit types 에서 고르세요")
            continue
        gun, why = gun_of(stats, row), misfit(design, stats, path, row, form)
        if why:
            no(why)
        elif row["id"] in users:
            other, first = users[row["id"]]
            diff = [f"{k} {first.get(k, 0)}/{form.get(k, 0)}" for k in ("hp", "armor", "damage", "bonus") if first.get(k, 0) != form.get(k, 0)]
            no(f"{other} 이 이미 씁니다. 이름과 능력치가 종류마다 맵에 하나뿐입니다"
               + (f" (다르게 적은 것: {', '.join(diff)})" if diff else "") + ". 다른 유닛을 고르세요")
        elif gun is not None and gun in guns:
            no(f"{guns[gun]} 과 같은 무기를 씁니다. 피해가 무기마다 하나뿐입니다. 다른 유닛을 고르세요")
        elif gun is not None and "damage" not in form:
            bad.add("유닛", f"{path}.damage", f"{form['unit']} 은 무기가 있습니다. 안 적으면 게임 기본 피해가 들어갑니다")
        elif gun is None and "damage" in form:
            bad.add("유닛", f"{path}.damage", f"{form['unit']} 은 무기가 없습니다. 이 칸을 빼세요")
        else:
            fit[form["id"]] = row
        users.setdefault(row["id"], (path, form))
        if gun is not None:
            guns.setdefault(gun, path)
    if design.get("upgrades"):
        for k, line in enumerate(design["lines"]):
            both = [s for s in line["stages"] + ([line["fuse"]] if line.get("fuse") else []) if s["id"] in fit]
            if len({recipe.family(stats, s) for s in both}) > 1:
                bad.add("유닛", f"lines[{k}]", "유닛들이 받는 업그레이드가 다릅니다. 진화하면 산 업그레이드가 소용없어지니 같은 계열로 고르거나 upgrades 를 빼세요: "
                        + ", ".join(f"{s['id']} {FAMILIES.get(recipe.family(stats, s), '없음')}" for s in both))
    if why := picker_fault(design, stats):
        bad.add("유닛", "backstage.messenger", f"{design['backstage'].get('messenger', recipe.MESSENGER)}: {why}")
    if healer := design.get("healer"):
        try:
            row = find_unit(stats, healer["unit"])
        except ValueError:
            row = None
        others = {find_unit(stats, f["unit"])["id"] for _p, f in recipe.roles(design) if any(f["unit"] in (k, recipe.trigger_name(k)) for k in stats)}
        why = "없는 이름입니다" if not row else "무기가 있어 사람을 때립니다" if gun_of(stats, row) is not None or gun_of(stats, row, "air") is not None else \
            "움직이지 못합니다" if unit_facts.pace(row["name"]) == 0 else \
            "이 맵이 다른 일에 쓰는 유닛입니다" if row["name"] == LARVA or row["id"] in others or \
            recipe.trigger_name(row["name"]) in {recipe.messenger(design), recipe.eye(design), *recipe.button_units(design).values()} else None
        if why:
            bad.add("유닛", "healer.unit", f"{healer['unit']}: {why}. 원본은 Zerg Queen 입니다")
    # 하늘을 나는 것: 서로 때릴 수 있어야 한다
    up = lambda i: i in fit and gun_of(stats, fit[i], "air") is not None
    flies = [k for k in ("cell", *forms(design)) if k in fit and fit[k]["flyer"]]
    if flies:
        hunters = {r["form"] for r in design["wild"] if up(r["form"])}
        safe = [b["id"] for b in design.get("bosses", []) if b["id"] in fit and not up(b["id"]) and not up(b.get("guards", {}).get("id"))]
        if len(hunters) < 2 or safe:
            bad.add("유닛", "lines", f"하늘을 나는 모습이 있습니다: {', '.join(flies)}. 공중을 때리는 야생이 두 가지는 있어야 하고(지금 {len(hunters)}), 주인이나 "
                    f"지키는 것도 공중을 때려야 합니다{f'(못 때리는 것: {chr(44).join(safe)})' if safe else ''}. 아니면 안전하게 혼자 다 잡습니다")
    for b in design.get("bosses", []):
        if b["id"] in fit and fit[b["id"]]["flyer"]:
            if weak := [ln["stages"][0]["id"] for ln in design["lines"] if not any(up(s["id"]) for s in ln["stages"] + ([ln["fuse"]] if ln.get("fuse") else []))]:
                bad.add("유닛", b["id"], f"하늘을 나는 주인입니다. 공중을 때리는 모습이 하나도 없는 갈래: {', '.join(weak)}")
    bad.stop()


# --- 글 ---

def needed(design: dict) -> list[str]:
    """이 설계의 규칙이 실제로 화면에 띄우는 글만 요구한다."""
    how, board = design.get("revive", {}), design["board"] != "none"
    out = ["title", "description", "forces.people", "forces.wild", "picked", "last_meal", "evolved_first", "bred", "win", "lost", "objectives"]
    out += ["choose"] * (len(recipe.births(design)) > 1) + ["board"] * board + ["evolved"] * (recipe.steps(design) > 0)
    out += ["no_evolve"] * (design["grow"]["how"] == "button" and recipe.steps(design) > 0)
    out += ["fused", "no_fuse", "need_item", "need_join"] * recipe.fused(design)
    out += ["cannot_fuse"] * (recipe.fused(design) and not all(ln.get("fuse") for ln in design["lines"]))
    out += ["gate_in", "gate_out"] * ("gate" in design) + ["spring"] * bool(design.get("springs") or design.get("healer"))
    out += ["dead", "dead_ask"] * ("price" in how) + ["revived"] * bool(how)
    out += ["gift"] * ("price" in how and design["grow"]["how"] == "button")
    out += ["beaten"] * (design["sides"] != "together")
    return out + ["half"] * (design["goal"]["kind"] in ("food", "survive") or "limit" in design)


def needed_names(design: dict) -> list[str]:
    out = [form["id"] for _path, form in recipe.roles(design)] + list(dict.fromkeys(recipe.named(design).values()))
    out += ["splitting", "split"] if design["cell"]["clone_how"] == "morph" else []
    if design["grow"]["how"] == "button":
        out += ["breed"] + [f"evolve{k + 1}" for k in range(min(len(design["prices"].get("evolve", [])), 2))] + ["fuse"] * recipe.fused(design)
    return list(dict.fromkeys(out))


def every_text(value, path: str) -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(path, value)]
    if not isinstance(value, (dict, list)):
        return []
    inner = value.items() if isinstance(value, dict) else enumerate(value)
    return [t for k, v in inner for t in every_text(v, f"{path}.{k}" if isinstance(value, dict) else f"{path}[{k}]")]


def check_theme(design: dict) -> None:
    theme, lost, bad, want = design["theme"], [], spec.Faults(), needed(design)
    for key in want:
        value = theme
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if not isinstance(value, str) or (not value.strip() and key != "need_join"):
            lost.append(key)
        elif len(value) > TEXT_LIMIT:
            bad.add("글", f"theme.{key}", f"글이 너무 깁니다 ({len(value)}자, {TEXT_LIMIT}자까지)")
    names, events = needed_names(design), [r["say"] for r in design["wild"] if r.get("say")] + [b["wakes"]["say"] for b in design.get("bosses", []) if "wakes" in b]
    lost += [f"names.{k}" for k in names if not theme.get("names", {}).get(k)]
    lost += [f"zone_names.{z['id']}" for z in design["zones"] if not theme.get("zone_names", {}).get(z["id"])]
    lost += [f"events.{k}" for k in events if not theme.get("events", {}).get(k)]
    lost += [] if theme.get("briefing") else ["briefing"]
    for key in lost:
        bad.add("글", f"theme.{key}", "빈 글입니다. NOTES.md 의 '글 칸' 표를 보고 쓰세요")
    extra = set(theme) - {k.split(".")[0] for k in want} - {"names", "zone_names", "events", "briefing", "hints"}
    extra |= {f"names.{k}" for k in set(theme.get("names", {})) - set(names)}
    for key in sorted(extra):
        bad.add("글", f"theme.{key}", "이 설계에서는 화면에 안 나오는 글입니다. 빼거나, 그 규칙을 켜세요")
    places = {b[0] for b in recipe.boxes(design)}
    hints = theme.get("hints")
    if not isinstance(hints, list) or not all(isinstance(h, dict) and h.get("when") in ("born", "grown") and isinstance(h.get("at"), int)
                                              and isinstance(h.get("text"), str) and set(h) <= {"when", "at", "text", "ping"} for h in hints or [{}]):
        bad.add("글", "theme.hints", '[{"when": "born" 이나 "grown", "at": 초, "text": 글, "ping": 로케이션(안 적어도 됨)}] 꼴로 적으세요')
        bad.stop()
    if len({h["when"] for h in hints}) < 2:
        bad.add("글", "theme.hints", "태어난 뒤(born)와 첫 진화 뒤(grown)에 하나씩은 있어야 합니다. 늘리는 법과 진화하는 법을 알려 주세요")
    for i, h in enumerate(hints):
        if h.get("ping", "birth") not in places:
            bad.add("글", f"theme.hints[{i}].ping", f"없는 로케이션입니다: {h['ping']}")
    if not lost and "spring_price" in design:
        cost, shown = str(design["spring_price"]), lambda text: re.findall(r"\d+", recipe.fill(text, **recipe.text_values(design)) if "{" in text else text)
        if cost in shown(theme["spring"]):
            bad.add("글", "theme.spring", "샘의 값을 글로 거듭 띄우면 시끄럽습니다. 값은 이름(names.well 에 {spring_price})과 옆의 미네랄로만 보이게 하세요")
    if not lost:
        if recipe.fused(design):
            shown = set(re.findall(r"\d+", recipe.names_of(design)["fuse"]))
            if hidden := [k for k, n in recipe.fuse_needs(design).items() if n and str(n) not in shown]:
                bad.add("글", "theme.names.fuse", "합치는 데 몇 마리가 드는지 버튼에서 안 보입니다. 이름에 넣으세요: " + ", ".join(f"{{{k}}}" for k in hidden))
        known = {*recipe.text_values(design), "zones", "zone", "line", "name", "food", "seat", "needs", "count"}
        for key, text in every_text(theme, "theme") + every_text(design.get("options", {}), "options"):
            if odd := sorted({ord(c) for c in text if ord(c) < 32 and c != "\n"} - set(COLORS)):
                bad.add("글", key, f"안 쓰는 색 코드입니다: {', '.join(f'{c:#04x}' for c in odd)}. 쓰는 것은 "
                        + ", ".join(f"{c:#04x} {name}" for c, name in COLORS.items()))
            for word, mark in re.findall(r"\{([^{}|]*)\|?([^{}]*)\}", text):
                if word not in known or mark not in ("", *"이가을를은는과와로"):
                    bad.add("글", key, f"모르는 칸이 있습니다: {{{word}{'|' + mark if mark else ''}}}. "
                            "조사는 이 가 을 를 은 는 과 와 로 가운데 하나입니다")
            if re.search(r"[을를이가은는과와]\([을를이가은는과와]\)", text):
                bad.add("글", key, "조사를 괄호로 쓰지 않습니다. {name|을} 처럼 적으세요")
    goal = theme.get("objectives", "")
    if isinstance(goal, str) and goal.strip() and (dull := [name for c, name in ((3, "제목은 노랑"), (7, "이기는 조건은 초록"), (6, "지는 조건은 빨강"))
                                                            if chr(c) not in goal]):
        bad.add("글", "theme.objectives", f"색이 모자랍니다: {', '.join(dull)}. \\u0003 노랑, \\u0007 초록, \\u0006 빨강, \\u0002 기본색")
    bad.stop()


# --- 베낀 설계 ---

def shape(design: dict) -> set[tuple]:
    """구역과 자리의 짜임. 종류와 가운데 자리(타일)."""
    out = {("구역", x + w / 2, y + h / 2) for x, y, w, h in (z["box"] for z in design["zones"])}
    for z in design["zones"]:
        out |= {("굴", *s) for s in z["dens"]} | {("태어남", *s) for s in z.get("births", [])}
    out |= {("먹이", *s) for p in design["prey"] for s in p["spots"]}
    return out | {("주인", *b["at"]) for b in design.get("bosses", [])} | {("샘", *s) for s in design.get("springs", [])}


def likeness(new: dict, old: dict, size: tuple[int, int]) -> dict[str, float]:
    """옛 설계와 닮은 몫(0~1): 짜임(뒤집거나 돌리거나 옮긴 것 포함), 글, 갈래의 유닛, 수치."""
    mine, best, (w, h) = shape(new), 0, size
    for turn in range(8):
        votes = collections.Counter()
        for kind, x, y in shape(old):
            x, y = w - x if turn & 1 else x, h - y if turn & 2 else y
            x, y = (y, x) if turn & 4 else (x, y)
            votes.update({(round((a - x) / 3), round((b - y) / 3)) for k, a, b in mine if k == kind})
        best = max(best, max(votes.values(), default=0))
    plain = lambda d: {re.sub(r"[\x00-\x1f\s\d]", "", t) for _k, t in every_text(d["theme"], "") if len(t) > 6}
    units = lambda d: {frozenset(s["unit"] for s in ln["stages"]) for ln in d["lines"]}
    numbers = lambda d: {(f["unit"], f["hp"], f.get("damage")) for _p, f in recipe.roles(d)} | {("값", k, str(v)) for k, v in d["prices"].items()} | \
        {("처음", k, v) for k, v in d["cell"].items() if k != "unit"}
    share = lambda a, b: len(a & b) / max(1, len(a))
    return {"짜임": best / max(1, len(mine)), "글": share(plain(new), plain(old)), "갈래의 유닛": share(units(new), units(old)), "수치": share(numbers(new), numbers(old))}


def check_copy(design: dict, where: str, size: tuple[int, int]) -> None:
    """예시를 조금 고친 설계를 거른다. 예시 자신은 견주지 않는다."""
    bad, root = spec.Faults(), os.path.join(recipe.HERE, "examples")
    if "copy" in design.get("bend", {}):
        return
    limits = {"짜임": .5, "글": .2, "갈래의 유닛": .4, "수치": .3}
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name, "design.json")
        if not os.path.exists(path) or os.path.realpath(where or ".") == os.path.realpath(os.path.join(root, name)):
            continue
        for what, share in likeness(design, recipe.load_json(path), size).items():
            if share > limits[what]:
                bad.add("베낌", what, f"examples/{name} 과 {share:.0%} 같습니다. {limits[what]:.0%} 아래가 되게 컨셉에 맞춰 새로 정하세요. "
                        "사용자가 비슷하게 해 달라고 했으면 bend.copy 에 그 말을 적으세요")
    bad.stop()
