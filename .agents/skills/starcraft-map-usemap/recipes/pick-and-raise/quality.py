"""설계가 최소 품질을 넘는지 잰다. 하나라도 어긋나면 recipe.py 가 맵을 만들지 않는다.

`design_faults` 는 규칙, 자리, 유닛, 글을 보고 `play_faults` 는 끝까지 굴려 본다. 기준값과 그
근거는 NOTES.md 의 "품질 검사" 에 있다. 돌려주는 글은 무엇이 왜 안 되고 무엇을 고칠지다.
"""
from __future__ import annotations

import glob
import json
import math
import os
import re

import balance
import bw
import optional
import terrain

HERE = os.path.dirname(os.path.abspath(__file__))
LIMITS = {
    "zones": (6, 12),          # 원본은 10곳. 적으면 키울 틈이 없고, 많으면 트리거와 유닛이 넘친다
    "picks": 3,                # 처음에 고를 유닛은 이만큼은 있어야 고르는 맛이 난다
    "heroes": 2,
    "pick_gap": 2.2,           # 고른 유닛에 따라 걸리는 시간이 이 배를 넘게 벌어지면 안 된다
    "lazy": 1.35,              # 한 가지 방법만 되풀이하면 이만큼은 더 걸리거나 져야 한다
    "use": .55,                # 뽑는 유닛마다 어느 구역에서는 최고의 이만큼은 해야 한다
    "wait": .5,                # 한 구역이 전체 시간에서 차지하는 최대 몫
    "road_half": (2.5, 5),     # 길 너비의 절반(타일)
    "copied": .3,              # 예시와 같은 문장이나 좌표가 이 몫을 넘으면 새 설계가 아니다
    "crowded": .52,            # 건물이 구역 넓이에서 차지하는 최대 몫. 넘으면 놓을 자리를 못 찾는다
    "units": 1100,             # 놓은 유닛 + 나올 수 있는 유닛. 게임 한도 1700 에서 넉넉히 뗀다
}
MESSAGES = {                   # 칸 → 쓸 수 있는 값
    "welcome": (), "chosen": ("unit", "zone"), "farm": (), "cash": (), "hero_head": (),
    "hero_line": ("base", "hero", "price"), "hero_made": ("hero",), "sent": ("n", "ore"),
    "gate_down": ("zone", "ore"), "gate_down_last": ("zone", "ore"), "next": ("zone", "foes"), "sweep": (),
    "victory": (), "defeat": ()}
MUST = {"chosen": ("unit",), "hero_line": ("base", "hero", "price"), "gate_down": ("ore",), "next": ("zone",)}
PLACES = {"all": (), "yard": (), "hall": (), "home": (), "exit": (), "hero": (), "pick": ("unit",), "trade": ("n",),
          "spawn": ("zone",), "pick_pad": (), "trade_pad": ()}
CLOAKED = {61, 74, 75, 71}      # 늘 안 보이는 유닛(아비터는 둘레를 숨긴다)
SEES = {9, 42, 57, 84, 124, 144, 162}      # 탐지기: 베슬, 오버로드, 이곤드라기스, 옵저버, 터렛, 스포어, 캐논
AMMO = {72: "캐리어는 인터셉터를", 82: "간트리서는 인터셉터를", 83: "리버는 스캐럽을", 81: "워브링어는 스캐럽을",
        14: "핵은 사일로를"}


def footprint(d, stats, z) -> int:
    """그 구역의 건물이 먹는 타일 수. 건물마다 한 칸씩 띄우고, 파일런과 적 나오는 자리도 넣는다."""
    size = lambda u: (stats[str(u)]["place_w"] + 1) * (stats[str(u)]["place_h"] + 1)
    us = [d["gates"][z["gate"]]["unit"], *(d["_no"][b] for b in z.get("buildings", []))]
    us += [d["enemies"][r]["unit"] for r, n in z["guards"].items() for _ in range(n)
           if stats[str(d["enemies"][r]["unit"])]["staredit_group"] & 0x10]
    if z["spot"] in d.get("options", {}).get("trap", {}).get("zones", {}):
        row = stats[str(d["options"]["trap"]["unit"])]
        more = (row["place_w"] + 3) * (row["place_h"] + 3)      # 매복이 나올 자리까지
    else:
        more = 0
    power = sum(u in bw.POWERED for u in us)
    return sum(map(size, us)) + 9 * min(4, math.ceil(power / 2)) + 20 + more


def design_faults(d, stats) -> list[str]:
    out = _rules(d, stats)
    if out:
        return out
    return _ground(d) + _units(d, stats) + _texts(d, stats) + _fresh(d) + optional.faults(d, stats)


# ------------------------------------------------------------ 놀이의 뼈대

def _rules(d, stats) -> list[str]:
    out, pl = [], d["players"]
    bad = out.append
    if not str(d["concept"]).strip() or not 2 <= len(d["dilemmas"]) <= 4:
        bad("concept 에 상황 한 문장, dilemmas 에 계속 할 고민을 2~4가지 적어 주세요. 설계는 여기서 시작합니다.")
    if not 1 <= pl["humans"] <= 5:
        bad("players.humans 는 1~5 입니다. 사람은 1번부터 차례로 앉습니다.")
    foes = pl["enemies"]
    if not 1 <= len(foes) <= 2 or len(set(foes)) != len(foes) or any(not pl["humans"] < e <= 8 for e in foes) \
            or len(foes) != len(pl["enemy_races"]):
        bad("players.enemies 는 사람 뒤 번호로 1~2편, enemy_races 는 같은 수만큼 적습니다. 예: [7, 8]")
    races = {"zerg", "terran", "protoss"}
    if pl["race"] not in races or any(r not in races for r in pl["enemy_races"]):
        bad("종족은 zerg, terran, protoss 중 하나입니다.")
    if pl["race"] in pl["enemy_races"]:
        bad("적 종족이 우리와 같습니다. 유닛 종류마다 능력치가 하나뿐이라 한쪽만 바꿀 수 없으니 종족을 다르게 하세요.")
    lo, hi = LIMITS["zones"]
    if not lo <= len(d["zones"]) <= hi:
        bad(f"구역이 {len(d['zones'])}곳입니다. {lo}~{hi}곳으로 하세요. 구역이 키우기의 단계입니다.")
    spots = d["terrain"]["clearings"]
    for n in ("yard", "hall", "home"):
        if n not in spots:
            bad(f"terrain.clearings 에 {n} 이 없습니다. yard=생산 건물 방, hall=고르는 방, home=본진입니다.")
    for z in d["zones"]:
        s = z["spot"]
        if s not in spots:
            bad(f"zones 의 {s} 가 terrain.clearings 에 없습니다.")
        lack = [k for k in ("enemy", "gate", "every", "limit", "reward", "wave", "guards") if k not in z]
        if lack:
            bad(f"{s} 에 {', '.join(lack)} 칸이 없습니다.")
            continue
        if z["enemy"] not in foes:
            bad(f"{s}: 적 플레이어 {z['enemy']} 가 players.enemies 에 없습니다.")
        if z["gate"] not in d["gates"]:
            bad(f"{s}: 게이트 {z['gate']} 가 gates 에 없습니다. 게이트가 있어야 적이 계속 나오고, 부숴야 멈춥니다.")
        if not z["wave"]:
            bad(f"{s}: wave 가 비었습니다. 게이트에서 나오는 적을 잡는 것이 돈벌이라 비워 둘 수 없습니다.")
        for r in {**z["wave"], **z["guards"]}:
            if r not in d["enemies"]:
                bad(f"{s}: {r} 가 enemies 에 없습니다.")
        if not 4 <= z["every"] <= 20:
            bad(f"{s}: every 는 4~20초입니다. 짧으면 화면이 막히고, 길면 돈 버는 동안 할 일이 없습니다.")
    if len({z["spot"] for z in d["zones"]}) != len(d["zones"]):
        bad("같은 자리(spot)를 두 구역이 씁니다.")
    if {z["enemy"] for z in d["zones"]} != set(foes):
        bad("구역이 하나도 없는 적이 있습니다. 그 적을 빼거나 구역을 맡기세요. 유닛이 없으면 이긴 것으로 셉니다.")
    x = d["exchange"]
    if x["score"] <= 0 or x["ore"] <= 0:
        bad("exchange 는 킬 점수를 본진에서 돈으로 바꾸는 비율입니다. score 와 ore 를 0보다 크게 적으세요.")
    if d["start"]["ore"] < 0 or d["rules"]["trade"] <= 0:
        bad("start.ore 는 0 이상, rules.trade(한 번에 보내는 돈)는 0보다 커야 합니다.")
    picks = [k for k, s in d["roster"].items() if s.get("pick")]
    if len(picks) < LIMITS["picks"]:
        bad(f"처음에 고를 유닛이 {len(picks)}가지입니다. {LIMITS['picks']}가지 이상에 pick(시작 마릿수)을 적으세요.")
    if set(picks) != set(d["places"]["picks"]):
        bad("places.picks 의 이름은 roster 에서 pick 을 적은 유닛과 같아야 합니다.")
    if len(d["heroes"]) < LIMITS["heroes"]:
        bad(f"영웅은 {LIMITS['heroes']}가지 이상 있어야 합니다. 모은 돈의 큰 쓸 곳입니다.")
    for k, h in d["heroes"].items():
        if h.get("from") not in balance.roles(d):
            bad(f"heroes.{k}.from 은 영웅으로 바꿀 유닛의 이름(roster) 또는 hero.이름 입니다.")
    for k, u in d["upgrades"].items():
        if k != "extra" and not 5 <= u["levels"] <= 255:
            bad(f"upgrades.{k}.levels 는 5~255 입니다. 원본은 255단계이고, 끝이 빨리 오면 키우는 맛이 없습니다.")
    for part in ("yards", "walkers", "trade"):
        if len(d["places"][part]) < pl["humans"]:
            bad(f"places.{part} 에 사람 수({pl['humans']})만큼 자리를 적어 주세요.")
    if d["rules"]["supply"] < 8:
        bad("인구가 모자랍니다. yard 에 인구를 주는 것(오버로드, 파일런)을 count 로 더 놓으세요.")
    return out


# ------------------------------------------------------------------ 자리

def _ground(d) -> list[str]:
    out, t = [], d["terrain"]
    bad, spots, roads = out.append, t["clearings"], t["roads"]
    w, h = d["map"]["width"], d["map"]["height"]
    rooms = terrain.closed_rooms(d)
    for r in roads:
        a, b = r["between"]
        for n, p in ((a, r["points"][0]), (b, r["points"][-1])):
            if n not in spots:
                bad(f"길 {a}–{b}: {n} 이라는 빈터가 없습니다.")
            elif terrain.edge(spots[n], *p) > 0:
                bad(f"길 {a}–{b}: 끝점 {p} 이 {n} 밖에 있습니다. 끝점을 빈터 안에 두세요.")
        lo, hi = LIMITS["road_half"]
        if not lo <= r["half"] <= hi:
            bad(f"길 {a}–{b}: half 는 {lo}~{hi} 입니다. 좁으면 큰 유닛이 끼고, 넓으면 벌판이 됩니다.")
    if out:
        return out
    for n in ("yard", "hall"):
        if n not in rooms:
            bad(f"{n} 은 막힌 방이어야 합니다. 길을 잇지 마세요. 적이 들어오거나 안의 유닛이 나갑니다.")
    for z in d["zones"]:
        if balance.route_length(d, z["spot"]) > 1e8:
            bad(f"{z['spot']} 로 가는 길이 없습니다. roads 로 앞 구역이나 home 에 이어 주세요.")
    far = [balance.route_length(d, z["spot"]) for z in d["zones"]]
    if min(far) < 18:
        bad(f"첫 구역이 본진에서 {min(far):.0f}타일입니다. 18타일은 떼세요. 붙어 있으면 오가는 고민이 없습니다.")
    if not out and max(far) < 90:
        bad(f"가장 먼 구역이 {max(far):.0f}타일입니다. 90타일은 넘겨야 언제 돌아갈지가 고민이 됩니다.")
    near = {frozenset(r["between"]) for r in roads}
    names = list(spots)
    for i, a in enumerate(names):
        s = spots[a]
        ex, ey = (s["box"][0] / 2, s["box"][1] / 2) if "box" in s else (s["r"] * s.get("stretch", 1), s["r"])
        if s["x"] - ex < 1 or s["y"] - ey < 1 or s["x"] + ex > w - 1 or s["y"] + ey > h - 1:
            bad(f"{a} 가 맵 밖으로 나갑니다. 가장자리에서 1타일은 떼세요.")
        for b in names[i + 1:]:
            if frozenset((a, b)) in near:
                continue
            gap = min(terrain.edge(spots[b], *_toward(s, spots[b])), terrain.edge(s, *_toward(spots[b], s)))
            if gap < 6.5:
                bad(f"{a} 와 {b} 사이가 {gap:.1f}타일입니다. 길이 없는 두 곳은 6.5타일은 떼어야 사이에 벽이 섭니다.")
    span = sum((s["box"][0] * s["box"][1]) if "box" in s else math.pi * s["r"] ** 2 * s.get("stretch", 1)
               for s in spots.values())
    if span > w * h * .45:
        bad("빈터가 맵의 45%를 넘습니다. 벌판이 됩니다. 구역을 줄이거나 맵을 키우세요.")
    bend = [r for r in roads if len(r["points"]) > 2]
    if len(bend) * 2 < len(roads):
        bad("길의 절반은 중간에 꺾여야 합니다(points 3개 이상). 곧은 길만 있으면 칸막이처럼 보입니다.")
    return out


def _toward(a, b):
    """a 가장자리에서 b 쪽으로 가장 가까운 점"""
    if "box" in a:
        return (min(max(b["x"], a["x"] - a["box"][0] / 2), a["x"] + a["box"][0] / 2),
                min(max(b["y"], a["y"] - a["box"][1] / 2), a["y"] + a["box"][1] / 2))
    k = a.get("stretch", 1)
    dx, dy = (b["x"] - a["x"]) / k, b["y"] - a["y"]
    n = math.hypot(dx, dy) or 1
    return a["x"] + dx / n * a["r"] * k, a["y"] + dy / n * a["r"]


# ------------------------------------------------------------------ 유닛

def _units(d, stats) -> list[str]:
    out, m = [], balance.Model(d, stats)
    bad, name, table = out.append, lambda u: stats[str(u)]["name"], balance.roles(d)
    built = {s["unit"] for s in d["yard"]}
    # 능력치는 유닛 종류마다, 피해는 무기마다 하나뿐이다.
    seen, weapon = {}, {}
    for k, s in table.items():
        u = s["unit"]
        if u in seen:
            bad(f"{seen[u]} 와 {k} 가 같은 유닛({name(u)})입니다. 능력치가 하나뿐이라 다른 유닛을 써야 합니다.")
        seen[u] = k
        if s["hp"] < 1 or s["hp"] > 9999 or s["armor"] > 255:
            bad(f"{k}: 체력은 1~9999, 방어는 255까지입니다.")
        for air in (False, True):
            g = balance.gun(stats, u, air)
            if g and s["damage"]:
                want = balance.damage(stats, s, air)
                if weapon.setdefault(g["id"], (want, k))[0] != want:
                    bad(f"{k} 와 {weapon[g['id']][1]} 는 무기가 같아서 피해를 따로 줄 수 없습니다. damage 와 bonus 를 "
                        "같게 하거나 유닛을 바꾸세요.")
    for b in built:
        if b in seen:
            bad(f"생산 건물 {name(b)} 을 적도 씁니다. 다른 건물로 바꾸세요.")
        if b in bw.LIFTS:
            bad(f"{name(b)} 은 떠다닙니다. 막힌 방에서 날아 나오므로 생산 건물로 쓸 수 없습니다.")
        if b in bw.POWERED and bw.PYLON not in built:
            bad(f"{name(b)} 은 파일런이 있어야 돕니다. yard 에 Protoss Pylon 을 넣으세요.")
    mid = lambda s: (s["dx"] + stats[str(s["unit"])]["place_w"] / 2, s["dy"] + stats[str(s["unit"])]["place_h"] / 2)
    poles = [mid(s) for s in d["yard"] if s["unit"] == bw.PYLON]
    for s in d["yard"]:
        x, y = mid(s)
        if s["unit"] in bw.POWERED and poles and not any(abs(x - a) <= 6.5 and abs(y - b) <= 4 for a, b in poles):
            bad(f"yard 의 {name(s['unit'])} 가 파일런에서 멀어 안 돕니다. 가로 6타일 안에 파일런을 놓으세요.")
        if s.get("count", 1) > 1 and not stats[str(s["unit"])]["flyer"]:
            bad(f"yard 의 {name(s['unit'])} 는 겹쳐 놓을 수 없습니다. count 대신 자리를 나눠 여러 줄 적으세요.")
    open_ = bw.openings(built, {s["unit"] for s in d["roster"].values()}, balance.champions(d),
                        stats, m.gun_ups, {int(k) for k in d["tech"].get("closed", {})})
    for k, s in d["roster"].items():
        u = s["unit"]
        if u in AMMO:
            bad(f"roster.{k}: {AMMO[u]} 따로 사야 해서 이 골격에서 못 씁니다.")
        elif u not in open_["units"]:
            need = [" 또는 ".join(name(b) for b in alt) for alt in bw.UNIT_NEEDS.get(u, []) if not built & set(alt)]
            makers = [name(b) for b, us in bw.MADE_AT.items() if u in us]
            bad(f"roster.{k}: {name(u)} 을 뽑을 수 없습니다. yard 에 필요한 것: {', '.join(need or makers) or '없음(뽑을 수 없는 유닛)'}")
        if u in bw.FUSED and s.get("price"):
            bad(f"roster.{k}: 합체에는 돈이 안 듭니다. price 를 지우고 재료 유닛의 값으로 맞추세요.")
        elif u not in bw.FUSED and s.get("price", 0) <= 0:
            bad(f"roster.{k}: price 를 적어 주세요.")
        if s["damage"] and not s.get("bonus") and not s.get("caster"):
            bad(f"roster.{k}: bonus(공격업 한 단계에 오르는 피해)가 0 이라 공격업이 소용없습니다.")
        if not (m.guns[k][0] or m.guns[k][1]) and not s.get("caster"):
            bad(f"roster.{k}: 무기가 없는 유닛입니다. 마법 유닛이면 \"caster\": true 를 적으세요.")
    if not any(7 <= i <= 14 for i in open_["fight"]) or not any(i < 7 for i in open_["fight"]):
        bad("공격 업그레이드와 방어 업그레이드가 하나씩은 열려야 합니다. yard 에 업그레이드 건물을 넣으세요.")
    for i, two in open_["fight"].items():
        if not two:
            bad(f"업그레이드 {i}번은 2단계에 {name(bw.LEVEL2_NEEDS[i])} 이 있어야 합니다. yard 에 넣으세요.")
    for k, why in d["tech"].get("closed", {}).items():
        if not str(why).strip() or int(k) not in bw.TECH_NAMES:
            bad(f"tech.closed.{k}: 기술 번호와 막은 까닭을 적어 주세요. 까닭이 없으면 여세요.")
    # 하늘과 은폐
    fly = [k for k, s in m.mine.items() if stats[str(s["unit"])]["flyer"]]
    hidden = [k for k, s in m.mine.items() if s["unit"] in CLOAKED]
    for z in d["zones"]:
        gate = d["gates"][z["gate"]]["unit"]
        if not stats[str(gate)]["staredit_group"] & 0x10:
            bad(f"gates.{z['gate']}: 게이트는 건물이어야 합니다. 걸어 다니면 구역을 벗어납니다.")
        if name(gate) in z.get("buildings", []):
            bad(f"{z['spot']}: 게이트와 같은 건물이 buildings 에 있습니다. 둘을 가려낼 수 없으니 다른 건물로 바꾸세요.")
        there = [*z["wave"], *z["guards"]]
        aims = [r for r in z["wave"] if m.guns[r][1] and d["enemies"][r]["damage"]]
        if fly and not aims:
            bad(f"{z['spot']}: 나오는 적이 하늘을 못 때립니다. {', '.join(fly)} 만 있으면 안 다치니 wave 에 대공 유닛을 넣으세요.")
        for r in there:
            u = d["enemies"][r]["unit"]
            hit = [k for k in d["roster"] if m.per_kill(k, 0, r) < math.inf]
            if not hit:
                bad(f"{z['spot']}: {name(u)} 를 때릴 수 있는 유닛이 roster 에 없습니다.")
            if u in CLOAKED and not built & SEES and not {s["unit"] for s in d["roster"].values()} & SEES:
                bad(f"{z['spot']}: {name(u)} 는 안 보입니다. 우리 쪽에 탐지기가 없으니 다른 유닛으로 바꾸세요.")
        if hidden and not {d["enemies"][r]["unit"] for r in there} & SEES:
            bad(f"{z['spot']}: 우리 {', '.join(hidden)} 는 늘 안 보여서 탐지기가 없으면 안 다칩니다. wave 나 guards 에 탐지기를 넣으세요.")
    for z in d["zones"]:
        need, s = footprint(d, stats, z), d["terrain"]["clearings"][z["spot"]]
        area = math.pi * s["r"] ** 2 * s.get("stretch", 1)
        if need > area * LIMITS["crowded"]:
            want = math.ceil(math.sqrt(need / LIMITS["crowded"] / math.pi / s.get("stretch", 1)) * 2) / 2
            bad(f"{z['spot']}: 건물이 빽빽해 다 못 놓습니다. r 을 {want:g} 이상으로 키우거나 buildings, 포탑을 줄이세요.")
    stock = sum(sum(z["guards"].values()) * 2 + z["limit"] + len(z.get("buildings", [])) + 1 for z in d["zones"]) \
        + d["players"]["humans"] * (sum(s.get("count", 1) for s in d["yard"]) + d["rules"]["supply"] * 2
                                    + sum(s.get("limit", 1) for s in balance.merged(d).values())) \
        + sum(sum(balance.ambush(d, k, d["players"]["humans"]).values()) + 1 for k in d.get("options", {}).get("trap", {}).get("zones", {}))
    if stock > LIMITS["units"]:
        bad(f"유닛이 {stock}까지 늘 수 있습니다. {LIMITS['units']} 안으로 줄이세요(guards, limit, 인구). 한도에 닿으면 적도 유닛도 안 나옵니다.")
    return out


# -------------------------------------------------------------------- 글

def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


_plain = lambda s: re.sub(r"<[0-9A-Fa-f]{1,2}>|[\s.,!?·:]", "", s)


def _texts(d, stats) -> list[str]:
    out, tx = [], d["text"]
    bad = out.append
    for k in ("title", "description", "forces", "units", "zones", "places", "words", "messages", "briefing", "objectives",
              "leaderboard"):
        if k not in tx:
            bad(f"text.{k} 가 없습니다. 칸마다 무엇을 알려야 하는지는 NOTES.md 의 글 표에 있습니다.")
    if out:
        return out
    if len(tx["forces"]) != 2 or len(set(tx["forces"])) != 2:
        bad("text.forces 는 우리 편과 적의 이름 둘이고 서로 달라야 합니다. 트리거가 이 이름으로 편을 부릅니다.")
    if "join" not in tx["words"]:
        bad('text.words.join 은 적 이름을 잇는 말입니다. 예: ", "')
    for part, want in (("messages", MESSAGES), ("places", PLACES)):
        for k, slots in want.items():
            if k not in tx[part]:
                bad(f"text.{part}.{k} 가 없습니다.")
                continue
            used = set(re.findall(r"\{(\w+)", " ".join(_strings(tx[part][k]))))
            if used - set(slots):
                bad(f"text.{part}.{k} 에 못 쓰는 값이 있습니다: {', '.join(sorted(used - set(slots)))}. 쓸 수 있는 값: {', '.join(slots) or '없음'}")
            need = set(MUST.get(k, ())) if part == "messages" else set(slots)
            if need - used:
                bad(f"text.{part}.{k} 에 {{{'}, {'.join(sorted(need - used))}}} 가 들어가야 합니다.")
    if set(re.findall(r"\{(\w+)", tx["leaderboard"])) != {"score", "ore"}:
        bad("text.leaderboard 에 {score} 와 {ore} 를 넣어 킬 점수 얼마가 돈 얼마가 되는지 늘 보이게 하세요. 예: 킬 점수 ({score}점 = {ore}원)")
    for z in d["zones"]:
        if z["spot"] not in tx["zones"]:
            bad(f"text.zones.{z['spot']} 에 구역 이름을 적어 주세요.")
    need = {s["unit"] for s in [*d["roster"].values(), *d["heroes"].values(), *d["enemies"].values(), *d["gates"].values()]}
    for u in sorted(need | {d["walker"]}):
        if stats[str(u)]["name"] not in tx["units"]:
            bad(f"text.units 에 \"{stats[str(u)]['name']}\" 의 한글 이름을 적어 주세요.")
    for s in [*_strings(tx), *optional.words(d)]:
        if not s.strip():
            bad("text 에 빈 글이 있습니다.")
        if re.search(r"[을를이가은는과와]\([을를이가은는과와]\)", s):
            bad(f"조사를 둘 다 적은 글이 있습니다: {s}  {{unit|을}} 처럼 적으면 받침을 보고 고릅니다.")
        for line in s.split("\n"):
            if len(_plain(line)) > 60:
                bad(f"한 줄이 너무 깁니다(60자까지): {line[:40]}…  두 줄로 나누세요.")
        odd = set(re.findall(r"<([0-9A-Fa-f]{1,2})>", s)) - {"2", "3", "4", "6", "7"}
        if odd:
            bad(f"글에 쓰는 색은 <2> <3> <4> <6> <7> 뿐입니다. {', '.join(f'<{c}>' for c in sorted(odd))} 을 바꾸세요: {s[:30]}")
    for c, what in (("3", "제목이나 할 일을 노랑 <3>"), ("7", "이기는 조건을 초록 <7>"), ("6", "지는 조건을 빨강 <6>")):
        if f"<{c}>" not in tx["objectives"]:
            bad(f"text.objectives 에 색이 모자랍니다. {what} 으로 적으세요.")
    for k, o in d.get("options", {}).items():
        if not re.search("<[3467]>", o["text"]["objective"]):
            bad(f"options.{k}.text.objective 에 색이 없습니다. 비콘이나 할 일은 <3>, 이름과 값은 <4> 로 띄우고 <2> 로 돌아오세요.")
    if not 2 <= len(tx["briefing"]) <= 6:
        bad("text.briefing 은 2~6장입니다.")
    return out


def _fresh(d) -> list[str]:
    """예시를 베껴 조금 고친 설계는 받지 않는다."""
    out = []
    spots = lambda x: {(k, s["x"], s["y"]) for k, s in x["terrain"]["clearings"].items()}
    # 유닛 이름처럼 누가 적어도 같은 짧은 말은 세지 않는다.
    lines = lambda x: {_plain(s) for k, v in x["text"].items() if k != "units" for s in _strings(v) if len(_plain(s)) > 9}
    for path in sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))):
        with open(path, encoding="utf-8") as f:
            e = json.load(f)
        if "terrain" not in e or e.get("concept") == d["concept"]:
            continue
        for what, of in (("자리", spots), ("글", lines)):
            mine = of(d)
            same = len(mine & of(e)) / max(1, len(mine))
            if same > LIMITS["copied"]:
                out.append(f"{what}의 {same:.0%} 가 예시 {os.path.basename(path)} 와 같습니다. 예시는 적는 법을 보는 용도이니 "
                           "컨셉에 맞춰 새로 설계하세요.")
    return out


# ------------------------------------------------------------ 끝까지 해 보기

def usefulness(d, stats) -> dict:
    """뽑는 유닛마다, 가장 잘 맞는 구역에서 최고 유닛에 견준 힘(같은 돈, 같은 인구 중 나은 쪽)."""
    m = balance.Model(d, stats)
    keys = [k for k, s in d["roster"].items() if not s.get("caster")]
    best = dict.fromkeys(keys, 0.0)
    for i, z in enumerate(d["zones"]):
        level = round(i * 1.2)
        for of in ("price", "supply"):
            power = {}
            for k in keys:
                p = balance.Player(m, next(iter(d["places"]["picks"])))
                pair = bw.PAIR.get(m.mine[k]["unit"], 1)
                n = 8000 / m.price(k) * pair if of == "price" else d["rules"]["supply"] * 2 / m.row[k]["supply"]
                p.units, p.up = {k: n}, {u: level for u in m.fight}
                power[k] = p.force(z) ** .5
            top = max(power.values()) or 1
            for k in keys:
                best[k] = max(best[k], power[k] / top)
    return best


def play_faults(d, stats, tell=None) -> list[str]:
    out = []
    bad = out.append
    if d.get("options"):                # 요소를 안 써도 깰 수 있어야 한다
        if tell:
            tell("  선택 항목을 안 쓰면")
        out += ["선택 항목을 안 쓰면: " + f for f in play_faults(optional.without(d), stats, tell)]
        if out:
            return out
        if tell:
            tell("  선택 항목을 쓰면")
    lo, hi = d["rules"].get("minutes", [25, 75])
    full = d["players"]["humans"]
    counts = sorted({1, (full + 2) // 2, full})
    rows = balance.survey(d, stats, counts, ("think",))
    for n in counts:
        mine = [r for r in rows if r["players"] == n]
        if tell:
            tell(f"  {n}인: " + ", ".join(f"{r['team']} {r['min']:.0f}분" + ("" if r["won"] else f" 못 깸({r['at']})") for r in mine))
        lost = [r for r in mine if not r["won"]]
        for r in lost:
            bad(f"{n}인이 {r['team']} 로 시작하면 {r['at']} 에서 막힙니다({r['why']}, 깬 때 {r['marks']}). 그 구역의 적이나 게이트를 "
                "약하게 하거나, 앞 구역의 돈벌이를 늘리세요.")
        if not lost:
            slow, fast = max(mine, key=lambda r: r["min"]), min(mine, key=lambda r: r["min"])
            if slow["min"] > hi:
                bad(f"{n}인 {slow['team']} 이 {slow['min']:.0f}분 걸립니다({hi}분까지). 돈벌이를 늘리거나 게이트 체력을 줄이세요.")
            if fast["min"] < lo:
                bad(f"{n}인 {fast['team']} 이 {fast['min']:.0f}분이면 깹니다({lo}분 이상). 뒤 구역의 적과 게이트를 세게 하거나 "
                    + ("값을 올리세요." if n == 1 else "rules.per_extra_player 를 올리세요."))
            if n == 1 and slow["min"] > fast["min"] * LIMITS["pick_gap"]:
                bad(f"처음에 {fast['team']} 을 고르면 {fast['min']:.0f}분, {slow['team']} 은 {slow['min']:.0f}분입니다. "
                    "약한 쪽의 pick(시작 마릿수)이나 체력을 올리세요.")
        for r in mine:
            if n == 1 and r["won"]:
                steps = [b - a for a, b in zip([0, *r["marks"]], r["marks"])]
                if max(steps) > r["min"] * LIMITS["wait"]:
                    z = d["zones"][steps.index(max(steps))]["spot"]
                    bad(f"{r['team']} 로 하면 {z} 한 곳에 {max(steps):.0f}분을 머뭅니다. 그 구역에서 버는 돈을 늘리거나 "
                        "다음 구역의 적을 약하게 해서 나누세요.")
    if out:
        return out
    pace = {r["team"]: r["min"] for r in rows if r["players"] == 1}
    out += optional.play_faults(d, stats, rows, tell)
    styles = balance.styles(d)
    lazy = balance.survey(d, stats, (1,), [s for s in styles if s != "think"])
    for r in lazy:
        if r["won"] and r["min"] < pace[r["team"]] * LIMITS["lazy"]:
            bad(f"{r['team']} 로 \"{styles[r['style']]}\" 만 되풀이해도 {r['min']:.0f}분에 깹니다(섞어 쓰면 {pace[r['team']]:.0f}분). "
                "그 방법이 안 통하는 구역을 넣거나 값을 올리세요.")
    if tell:
        tell("  한 가지만 되풀이: " + ", ".join(
            f"{s} {sum(r['won'] for r in lazy if r['style'] == s)}/{len(pace)}" for s in styles if s != "think") + " 번 깸")
    use = usefulness(d, stats)
    if tell:
        tell("  유닛 쓸모(잘 맞는 구역에서 최고와 견줌): " + ", ".join(f"{k} {v:.0%}" for k, v in use.items()))
    for k, v in use.items():
        if v < LIMITS["use"]:
            bad(f"roster.{k} 는 가장 잘 맞는 구역에서도 다른 유닛의 {v:.0%} 밖에 못 합니다. 값을 내리거나 체력·피해를 올리세요.")
    return out
