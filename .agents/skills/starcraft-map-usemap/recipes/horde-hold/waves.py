"""부대 수를 웨이브로 나누고, 적 유닛의 능력치를 정한다. 맵과 모의가 함께 쓴다."""
import math

HORDE_SIZE = 12
FRAMES = 1000 / 42          # Fastest 1초의 프레임 수


def wave_sizes(hordes, rules):
    """웨이브마다 한 산길에 오는 부대 수. 합이 정확히 hordes 다.

    조금씩 늘다가 crest_every 번째마다 고비가 오고, 그 다음은 숨을 고르게 줄어든다.
    """
    scale = hordes / rules["hordes"]
    average = min(6.5, max(1.8, rules["wave_average"] * scale ** .5))   # 길게 할수록 한 번에 많이 온다
    growth = rules["growth"] * scale ** .4
    count = max(5, round(hordes / average))
    every = rules["crest_every"]
    weight = []
    for i in range(1, count + 1):
        w = 1 + growth * ((i - 1) / (count - 1)) ** rules["growth_power"]
        weight.append(w * (1.5 if i % every == 0 else .7 if i % every == 1 and i > 1 else 1))
    total, sizes, used, acc = sum(weight), [], 0, 0.0
    for w in weight:
        acc += w * hordes / total
        size = max(1, round(acc) - used)
        sizes.append(size)
        used += size
    sizes[-1] += hordes - used
    if min(sizes) < 1:
        raise ValueError(f"부대 수 {hordes} 는 너무 적습니다.")
    return sizes


def is_crest(number, count, rules):
    """number 번째(1부터) 웨이브가 고비인가. 마지막은 언제나 고비다."""
    return number % rules["crest_every"] == 0 or number == count


def weapon_of(stats, unit):
    """유닛이 땅을 때리는 무기의 (번호, 사거리, 쿨다운, 타격 수, 피해 형식, 튀는 범위)."""
    s = stats[str(unit)]
    if s["ground_weapon"] == 130 and s["subunit1"] != 228:
        s = stats[str(s["subunit1"])]
    return (s["ground_weapon"], s["ground_range"], s["ground_cooldown"],
            s["ground_hits"] * s["ground_dmg_factor"], s["ground_dmg_type"], s["splash_outer"])


def enemy_stats(stats, unit, role):
    """역할의 세기(체력, 초당 피해)를 고른 유닛에 옮긴다: 체력과 한 번 타격의 피해.

    멀리서 쏘는 유닛은 뒤에 선 것까지 한꺼번에 때리므로 사거리만큼 초당 피해를 낮춘다.
    """
    _weapon, reach, cooldown, hits, _kind, splash = weapon_of(stats, unit)
    dps = role["dps"] / (1 + max(0, reach - 32) / 64) / (1.6 if splash else 1)
    if stats[str(unit)]["flyer"]:
        dps *= .7          # 질럿과 리버가 때리지 못한다
    damage = max(1, round(dps * cooldown / FRAMES / hits))
    hp = role["hp"] * (.85 if reach > 64 else 1) * (.6 if stats[str(unit)]["flyer"] else 1)
    return {"hp": max(1, round(hp)), "damage": damage, "armor": role["armor"]}


def length(sizes, rules):
    """한 판의 길이(초). 마지막 무리를 잡는 시간은 40초로 본다."""
    waits = [rules["crest_wait" if is_crest(i, len(sizes), rules) else "wave_wait"]
             for i in range(1, len(sizes))]
    return rules["first_wait"] + sum(waits) + 40
