"""표(data/)에 없는 유닛을 게임 자료에서 읽어 들인다. 이름으로 막지 않고, 게임이 막는 것과 놀이가 안 되는 것만 거절한다."""
import waves

EYES = ("Terran Missile Turret", "Terran Science Vessel", "Protoss Photon Cannon", "Protoss Observer", "Zerg Spore Colony", "Zerg Overlord")
LURKER = "Zerg Lurker"
WORKERS = {"Terran SCV", "Protoss Probe", "Zerg Drone"}
SAME = (("Zerg Hive", "Zerg Lair"), ("Zerg Lair", "Zerg Hatchery"), ("Zerg Greater Spire", "Zerg Spire"))       # 앞의 것이 있으면 뒤의 것도 있는 셈이다


def reach(names):
    """가질 수 있는 건물. 변해서 된 건물은 앞선 건물의 몫도 한다."""
    names = set(names)
    for big, small in SAME:
        if big in names:
            names.add(small)
    return names


def cannot(name, by="placed"):
    """게임이 막아 쓸 수 없는 까닭. 쓸 수 있으면 None. by 는 create(트리거로 만듦)나 placed(미리 놓음)."""
    f = waves.facts()
    if f.building(name):
        return "건물입니다"
    if name.endswith("(Siege Mode)"):
        return "제자리에 박혀 못 움직입니다. Tank Mode 를 쓰세요"
    if "(Unused)" in name or name in ("Protoss Interceptor", "Nuclear Missile"):
        return "혼자 쓰는 유닛이 아닙니다"
    if (f.pace(name) or 0) < .6:
        return "스스로 움직이지 못합니다"
    return "; ".join(f.limits(name, by)) or None


def label(plan, name):
    called = plan.roster["names"].get(str(plan.ids[name]))
    return called[0] if called else name


def sides(design):
    return [s for s in design["sides"].values() if isinstance(s, dict)]


def welcome(plan):
    """kit 과 sides 에 나온 유닛을 표에 더한다. 건물에서 못 뽑는 유닛은 처음에 놓아 주는 것으로만 받는다. 못 쓰는 까닭의 목록을 돌려준다."""
    d, rules, faults = plan.design, plan.rules, []
    used = [n for s in sides(d) for part in ("start", "back", "trains") for n in (s.get(part) or ())]
    for name in dict.fromkeys([*d["kit"], *used]):
        if name not in plan.ids or any(name in rules[part] for part in ("fighters", "support", "buildings")):
            continue
        back = any(name in (s.get("back") or ()) for s in sides(d))
        why = cannot(name, "create" if back else "placed")
        if why:
            faults.append(f"{name}: 쓸 수 없습니다. {why}")
            continue
        s, guns = plan.stats[str(plan.ids[name])], [waves.weapon_of(plan.stats, plan.ids[name], air) for air in (False, True)]
        rule = {"label": label(plan, name), "race": {1: "저그", 2: "테란", 4: "프로토스"}.get(s["staredit_group"] & 7, ""), "at": [], "needs": [], "born": rules["heroes"].get(name, [])}
        far = max(g[1] for g in guns)
        if any(g[0] != 130 for g in guns):
            rules["fighters"][name] = {**rule, "slot": 0 if far <= 64 else 1 if far < 256 else 2, "focus": "떼" if guns[0][5] else "큰 적", "read": True}
        else:
            rules["support"][name] = rule
    for name in dict.fromkeys(used):
        rule = rules["fighters"].get(name, {})
        for key in upgrades(plan, name) if rule.get("read") else ():
            if name not in rules["upgrades"][key]["for"]:
                rules["upgrades"][key]["for"].append(name)
        tech = rule.get("tech")
        if tech and tech not in d["techs"] and any(name in s.get("trains", ()) for s in sides(d)):
            d["techs"][tech] = "처음부터"
            plan.quiet.append(f"techs.{tech}({rules['techs'][tech]['label']}): 처음부터. {rule['label']}에 꼭 필요합니다")
    return faults


def upgrades(plan, name):
    """그 유닛이 받는 공격·방어·실드 업그레이드의 번호."""
    number = plan.ids[name]
    s = plan.stats[str(number)]
    found = {s["armor_upgrade"]} | ({15} if s["shields"] else set())
    for i in [number, *([s["subunit1"]] if s["subunit1"] != 228 else []), *plan.ammo(number)]:
        row = plan.stats[str(i)]
        found |= {row[f"{k}_dmg_upgrade"] for k in ("ground", "air") if row[f"{k}_weapon"] != 130}
    return [str(k) for k in sorted(found) if str(k) in plan.rules["upgrades"]]


def born(plan, side, mine, techs, have):
    """연구 없이 쓰는 기술 {번호: 연구된 것으로 적는가}. 사용 불가로 두면 그 유닛이 제 기술을 못 쓴다.

    연구하는 건물이 있으면 쓸데없는 연구 버튼이 뜨지 않게 연구된 것으로 적는다.
    """
    rules, out = plan.rules, {}
    for name in dict.fromkeys(mine):
        row = rules["fighters"].get(name) or rules["support"][name]
        for key in row.get("born", ()):
            if key not in techs:
                out[key] = int(rules["techs"][key]["at"] in have)
    if out:
        plan.quiet.append(f"sides.{side}: 유닛이 원래 쓰는 기술을 엽니다({', '.join(rules['techs'][k]['label'] for k in out)})")
    return out


def tell(plan, at, mine):
    """우리 쪽 유닛을 쓸 때 알아 둘 것."""
    for name in dict.fromkeys(mine):
        if name in waves.HANGAR:
            plan.quiet.append(f"{at}: {plan.label(name)}의 탄은 저절로 채웁니다")
        if hides(plan, name) and name != "Protoss Observer" and not any(sees(plan, f["id"]) for f in plan.foes.values()):
            plan.notes.append(f"{at}: 적이 {plan.label(name)}의 숨은 모습을 못 찾습니다. 너무 쉬우면 stages 의 with 에 사이언스 베슬이나 오버로드를 섞으세요.")


def hides(plan, name):
    return plan.stats[str(plan.ids[name])]["permanent_cloak"] or name == LURKER


def sees(plan, number):
    return plan.stats[str(number)]["detector"]


# --- 적 ---

def unarmed(plan, word):
    """아무것도 못 때리는 적인지. 모르는 이름이면 뒤에서 알린다."""
    try:
        return waves.main_gun(plan.stats, plan.find(word)["id"])[0] == 130
    except Exception:
        return False


def enemy(plan, number):
    """표에 없는 적 한 줄. told 는 만들어 주되 알려 줄 것이다."""
    name, f, told = plan.name(number), waves.facts(), []
    ground = waves.weapon_of(plan.stats, number)[0] != 130
    if f.rough(name):
        told.append(f"{f.rough(name)}. 모의는 이 힘을 어림으로만 잽니다. 게임에서 확인하세요")
    if name == LURKER:
        told.append("땅에 묻혀야 때립니다. 컴퓨터가 스스로 묻는지 게임에서 확인하세요")
    if name in f.DIES:
        told.append("스스로 터져 죽으면 그 몫의 돈이 안 들어옵니다")
    if name == "Zerg Broodling":
        told.append("시간이 지나면 저절로 죽을 수 있습니다")
    if name in WORKERS:
        told.append("일꾼은 스스로 싸우지 않을 수 있습니다")
    elif not ground:
        told.append("땅을 못 때립니다" if waves.main_gun(plan.stats, number)[0] != 130 else "때리지 않습니다")
    if "Critter" in name:
        told.append("저 혼자 돌아다닙니다")
    return {"id": number, "label": label(plan, name), "speed": f.pace(name), "hidden": hides(plan, name), "bites": ground and name not in WORKERS and name != LURKER, "told": told}


def twin(plan, number, mine):
    """우리 편도 쓰는 유닛이면 같은 모습의 다른 유닛으로 바꾼다. 능력치가 종류마다 하나뿐이라서다."""
    if number not in mine:
        return number
    pairs = {int(a): b for a, b in plan.roster["twins"].items()}
    other = pairs.get(number, next((a for a, b in pairs.items() if b == number), number))
    return other if other not in mine else number


def threat(plan):
    """단계마다 기지를 때릴 수 있는 적이 섞였는지. 없으면 가만히 있어도 안 진다. 목숨을 깎는 맵은 들어오기만 해도 된다."""
    from design import RecipeError
    if plan.design["breach"]["how"] == "목숨":
        return
    weak = [(i, [plan.foes[k]["label"] for k in {**s["horde"], **s.get("with", {})}]) for i, s in enumerate(plan.stages, 1)
            if not any(plan.foes[k]["bites"] for k in {**s["horde"], **s.get("with", {})})]
    if weak:
        raise RecipeError("\n- ".join(f"stages 의 {i}번째: {', '.join(names)} 만으로는 기지를 부수지 못합니다. 땅을 때리는 적을 horde 나 with 에 섞으세요." for i, names in weak))
