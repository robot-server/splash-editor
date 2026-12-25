"""단계 목록을 무리로 펴고, 적 유닛의 능력치를 정한다. 맵과 모의가 함께 쓴다."""

HORDE_SIZE = 12
FRAMES = 1000 / 42          # Fastest 1초의 프레임 수


def wave_list(stages, hordes):
    """단계 목록 → 무리 목록. 한 줄에 오는 부대 수의 합이 정확히 hordes 다.

    size 는 [첫 무리, 마지막 무리] 의 크기 비율이다. 부대 수를 바꿔도 단계의 흐름은 그대로다.
    """
    rows = []
    for s, stage in enumerate(stages):
        first, last = stage["size"]
        n = stage["waves"]
        for i in range(n):
            rows.append({"stage": s, "first": i == 0, "weight": first + (last - first) * i / max(1, n - 1),
                         "boss": stage.get("boss", 0), "escort": stage.get("escort", 0)})
    total, used, acc = sum(r["weight"] for r in rows), 0, 0.0
    for r in rows:
        acc += r["weight"] * hordes / total
        r["size"] = max(1, round(acc) - used)
        used += r["size"]
    rows[-1]["size"] += hordes - used
    if min(r["size"] for r in rows) < 1:
        raise ValueError(f"부대 수 {hordes} 는 무리 {len(rows)}번에 나누기에 너무 적습니다.")
    return rows


def caps(stages, rows):
    """단계마다 한 줄에 이만큼 남으면 다음 무리가 온다. next_when 은 그 단계 무리 크기에 대한 비율이다."""
    out = []
    for s, stage in enumerate(stages):
        mine = [r["size"] * HORDE_SIZE for r in rows if r["stage"] == s]
        out.append(round(stage["next_when"] * sum(mine) / len(mine)))
    return out


def weapon_of(stats, unit, air=False):
    """유닛이 땅(또는 하늘)을 때리는 무기의 (번호, 사거리, 쿨다운, 타격 수, 피해 형식, 튀는 범위)."""
    key, s = "air" if air else "ground", stats[str(unit)]
    if s[key + "_weapon"] == 130 and s["subunit1"] != 228:
        s = stats[str(s["subunit1"])]
    # unit-stats 에는 하늘 공격의 주기가 없다. 이 레시피가 쓰는 유닛은 땅 공격과 주기가 같다
    return (s[key + "_weapon"], s[key + "_range"], s["ground_cooldown"], s[key + "_hits"] * s[key + "_dmg_factor"],
            s[key + "_dmg_type"], s["splash_outer"])


def enemy_stats(stats, unit, role, strength=1.0):
    """역할의 세기(체력, 초당 피해)를 고른 유닛에 옮긴다: 체력과 한 번 타격의 피해.

    사거리·속도·공격 주기는 유닛 것을 그대로 쓰므로, 나머지 차이는 strength 를 모의로 맞춰 메운다.
    """
    _weapon, _reach, cooldown, hits, _kind, _splash = weapon_of(stats, unit)
    damage = max(1, round(role["dps"] * strength ** .6 * cooldown / FRAMES / hits))
    return {"hp": max(1, round(role["hp"] * strength ** .6)), "damage": damage, "armor": role["armor"]}
