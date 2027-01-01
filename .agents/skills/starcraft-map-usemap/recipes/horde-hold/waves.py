"""단계 목록을 무리로 펴고, 적 유닛의 능력치를 정한다. 맵과 모의가 함께 쓴다."""

FRAMES = 1000 / 42          # Fastest 1초의 프레임 수


def wave_list(stages, hordes, gates):
    """단계 목록 → 무리 목록. 한 자리에 오는 부대 수의 합이 정확히 hordes 다.

    size 는 [첫 무리, 마지막 무리] 의 크기 비율이다. 부대 수를 바꿔도 단계의 흐름은 그대로다.
    여러 쪽에서 오는 단계는 한 무리를 쪽마다 나눈다. 남는 부대는 무리마다 돌아가며 맡는다.
    """
    rows = []
    for s, stage in enumerate(stages):
        first, last = stage["size"]
        n = stage["waves"]
        for i in range(n):
            rows.append({"stage": s, "first": i == 0, "last": i == n - 1, "weight": first + (last - first) * i / max(1, n - 1)})
    total, used, acc = sum(r["weight"] for r in rows), 0, 0.0
    for r in rows:
        acc += r["weight"] * hordes / total
        r["size"] = max(1, round(acc) - used)
        used += r["size"]
    rows[-1]["size"] += hordes - used
    if min(r["size"] for r in rows) < 1:
        raise ValueError(f"hordes {hordes} 는 무리 {len(rows)}번에 나누기에 너무 적습니다.")
    for i, r in enumerate(rows):
        stage = stages[r["stage"]]
        used = stage.get("from") or gates[:1]
        share, more = divmod(r["size"], len(used))
        r["split"] = {g: share + ((k - i) % len(used) < more) for k, g in enumerate(used)}
        r["extra"] = {k: v for k, v in stage.get("with", {}).items()}
        if r["last"]:
            for k, v in stage.get("end_with", {}).items():
                r["extra"][k] = r["extra"].get(k, 0) + v
        r["once"] = stage.get("once", {}) if r["last"] else {}
    return rows


def caps(stages, rows):
    """단계마다 한 자리에 이만큼 남으면 다음 무리가 온다. next_when 은 그 단계 무리 크기에 대한 비율이다. 안 적었으면 None."""
    out = []
    for s, stage in enumerate(stages):
        mine = [r["size"] * sum(stage["horde"].values()) for r in rows if r["stage"] == s]
        out.append(round(stage["next_when"] * sum(mine) / len(mine)) if "next_when" in stage else None)
    return out


# 탄을 채워야 때리는 유닛이 한 번에 담는 수. 캐리어는 담은 인터셉터가 모두 함께 쏜다
HANGAR = {"Protoss Carrier": 4, "Gantrithor (Carrier)": 8, "Protoss Reaver": 5, "Warbringer (Reaver)": 10}


def facts():
    """값을 따로 적어 두지 않은 유닛의 속도, 무기, 막힌 까닭을 주는 공용 표(scripts/unit_facts.py)."""
    import unit_facts
    return unit_facts


def weapon_of(stats, unit, air=False):
    """유닛이 땅(또는 하늘)을 때리는 무기의 (번호, 사거리, 쿨다운, 타격 수, 피해 형식, 튀는 범위)."""
    name = stats[str(unit)]["name"]
    if name in HANGAR or air and not stats[str(unit)]["ground_cooldown"] and stats[str(unit)]["air_weapon"] != 130 and not stats[str(unit)]["flags"] & 1:
        gun = facts().gun(name, "air" if air else "ground")          # 인터셉터와 스캐럽, 하늘만 쏘는 유닛
        if gun:
            return (gun["weapon"], gun["range"], gun["cooldown"], gun["hits"] * (HANGAR[name] if "Carrier" in name else 1), gun["type"], gun["splash"])
    key, s = "air" if air else "ground", stats[str(unit)]
    if s[key + "_weapon"] == 130 and s["subunit1"] != 228:
        s = stats[str(s["subunit1"])]
    # unit-stats 에는 하늘 공격의 주기가 없다. 이 레시피가 쓰는 유닛은 땅 공격과 주기가 같다
    return (s[key + "_weapon"], s[key + "_range"], s["ground_cooldown"], s[key + "_hits"] * s[key + "_dmg_factor"],
            s[key + "_dmg_type"], s["splash_outer"])


def main_gun(stats, unit):
    """적의 세기를 재는 무기. 땅을 못 때리는 유닛이면 하늘 것이다."""
    ground = weapon_of(stats, unit)
    return ground if ground[0] != 130 else weapon_of(stats, unit, True)


def enemy_stats(stats, unit, spec, strength=1.0):
    """설계의 세기(체력, 초당 피해)를 고른 유닛에 옮긴다: 체력과 한 번 타격의 피해.

    fixed 인 적은 적은 체력을 그대로 쓴다. 나머지는 모의가 맞춘 strength 만큼 바뀐다.
    """
    weapon, _reach, cooldown, hits, _kind, _splash = main_gun(stats, unit)
    much = 1 if spec.get("fixed") else strength ** .6
    return {"hp": max(1, round(spec["hp"] * much)), "damage": max(1, round(spec["dps"] * much * cooldown / FRAMES / hits)) if weapon != 130 else 0,
            "armor": spec.get("armor", 0)}
