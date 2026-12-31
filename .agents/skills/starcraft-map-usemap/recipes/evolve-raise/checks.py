"""설계가 놀 수 있는 것인지 본다. 못 노는 것만 거절하고(Faults), 취향은 알려 주기만 한다(remarks)."""
from __future__ import annotations

import collections
import os
import re

import moves
import recipe
import scmap
import spec
from recipe import BUTTONS, EYE, FAMILIES, HIVE, HYDRA, LAB_PLAN, LARVA, MESSENGER, NEEDS, REAVERS, SLOTS, SPLIT, find_unit, forms, gun_of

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
    if design["party"] > seats:
        no("party", f"seats({seats}) 보다 클 수 없습니다")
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
    if kind == "survive" and (design["sides"] == "versus" or "limit" in design):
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
            if high["hp"] <= low["hp"] and high["damage"] <= low["damage"]:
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
    if design["sides"] == "versus" and "price" in how:
        no("revive.price", "서로 적이라 살려 줄 동료가 없습니다. 빼고 lives 를 쓰세요")
    if "revive" in design and not ("price" in how or "lives" in how):
        no("revive", "price 나 lives 가운데 하나는 적으세요")
    if how.get("where") == "spring" and not design.get("springs"):
        no("revive.where", "샘(springs)이 없습니다")
    if "spring_price" in design and not design.get("springs"):
        no("spring_price", "샘(springs)이 없습니다")
    for key, n in (("choices", len(homes) if many else 0), ("messengers", seats), ("revives", seats if "price" in how else 0), ("labs", seats if grow["how"] == "button" or design.get("upgrades") else 0)):
        if len(back.get(key, [])) != n:
            no(f"backstage.{key}", f"{n}곳이어야 합니다 (지금 {len(back.get(key, []))}곳)" + ("" if n else ". 쓰지 않으니 빼세요"))
    if bool(design.get("upgrades")) != ("yard" in back):
        no("backstage.yard", "upgrades 가 있으면 적고, 없으면 빼세요")
    if "scale" in design and len(design["scale"]) != seats:
        no("scale", f"1~{seats}명일 때의 비율 {seats}개를 적으세요")
    if len(ids) + 3 * len(design["prey"]) + 3 * sum("wakes" in b for b in design.get("bosses", [])) + 9 + steps > len(SLOTS):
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
    if design.get("scale"):
        out.append("인원수 보정(scale)을 켰습니다. 사용자가 바란 것인지 확인하세요")
    if design["sides"] == "versus":
        out.append("서로 싸우는 것은 모의로 재지 못합니다. 혼자 목표까지 가는 시간만 쟀습니다")
    if free := spec.unset(design):
        out.append("안 적어서 기본값으로 둔 칸: " + ", ".join(free))
    return ["알림: " + t for t in out] + [f"푼 검사 {k}: {why}" for k, why in design.get("bend", {}).items()]


# --- 유닛 ---

def find(name: str) -> str:
    return recipe.trigger_name(name)


def taken(design: dict) -> set[str]:
    """이 설계에서 다른 일에 쓰는 유닛."""
    out = {MESSENGER, EYE, LARVA, HIVE, SPLIT, "Lurker Egg", "Zerg Lurker Egg", *LAB_PLAN, *NEEDS.values(), "Protoss Pylon", *recipe.named(design)}
    return out | ({b for v in BUTTONS.values() for b in v} if design["grow"]["how"] == "button" else set())


def misfit(design: dict, stats: dict, path: str, row: dict, form: dict) -> str | None:
    """이 자리에 쓸 수 없는 유닛이면 까닭."""
    name, gun, guard, grows = row["name"], gun_of(stats, row), path.endswith("guards"), path.startswith("lines")
    building = bool(row["staredit_group"] & 0x10) or row["speed"] == 0
    if name in scmap.CRASHING_UNITS or row["invincible"]:
        return "놓을 수 없는 유닛입니다"
    if not guard and (building or name.endswith("(Siege Mode)")):
        return "움직이지 못합니다"
    if name in taken(design):
        return "이 맵이 다른 일에 쓰는 유닛입니다"
    if name in SLOTS:
        return "이 맵이 이 유닛의 죽음 수에 값을 적어 둡니다. 죽으면 규칙이 어긋납니다"
    if row["permanent_cloak"] or "Dark Templar" in name:
        return "숨어 있어서 상대가 때리지 못합니다"
    if name in ("Infested Terran", "Zerg Infested Terran", "Zerg Scourge"):
        return "한 번 공격하면 사라집니다"
    if name in REAVERS or "Carrier" in name:
        return "스캐럽이나 인터셉터를 만들 버튼이 없습니다"
    if name == "Zerg Broodling":
        return "수명이 있어 저절로 죽을 수 있습니다"
    if not path.startswith("prey") and gun is None:
        return "지상을 때리는 무기가 없습니다"
    if row["flyer"] and (path == "cell" or path.startswith("prey")):
        return "날아다녀서 땅에서만 때리는 동물과 서로 못 건드립니다"
    if row["destroy_score"] < 1:
        return "킬 점수가 없어 누가 잡았는지 알 수 없습니다"
    if grows and design.get("upgrades") and recipe.family(stats, form) not in FAMILIES:
        return "공격과 방어 업그레이드를 둘 다 받지 않습니다. 먹이를 쓸 데가 줄어듭니다"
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
    # 하늘을 나는 것: 서로 때릴 수 있어야 한다
    up = lambda i: i in fit and gun_of(stats, fit[i], "air") is not None
    flies = [k for k in forms(design) if k in fit and fit[k]["flyer"]]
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
    out += ["gate_in", "gate_out"] * ("gate" in design) + ["spring"] * bool(design.get("springs"))
    out += ["dead", "dead_ask"] * ("price" in how) + ["revived"] * bool(how)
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
