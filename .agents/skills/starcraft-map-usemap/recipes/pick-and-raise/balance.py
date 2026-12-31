#!/usr/bin/env python3
"""설계를 게임 없이 끝까지 굴려 보는 모의기.

    python3 balance.py 설계.json                 # 혼자, 고른 유닛과 돈 쓰는 법마다
    python3 balance.py 설계.json --players 3

원본의 돈 버는 고리를 그대로 옮겼다: 구역에 들어가면 게이트에서 적이 계속 나온다 → 잡아서
킬 점수를 모은다 → 본진에 돌아가 돈으로 바꾸고 회복한다 → 유닛, 업그레이드, 영웅을 산다 →
게이트를 부술 만큼 세지면 부수고 다음 구역으로 간다. 싸움은 반 초 간격으로 무리끼리 셈한다.
사거리, 덩치, 공격 간격은 units.dat, 체력과 피해는 설계에서 읽는다. 조종은 넣지 않았다.
"""
from __future__ import annotations

import argparse
import json
import math
import os

import bw

FPS = 1000 / 42                  # Fastest 한 프레임은 42ms
STEP = .5                        # 한 걸음(초)
CAP = 150 * 60                   # 이보다 길어지면 못 깬 것으로 친다
PULL = 9                         # 한꺼번에 덤비는 수비대의 수
SCALE = {0: (0, 0, 0, 0), 1: (0, .5, .75, 1), 2: (0, 1, .5, .25), 3: (0, 1, 1, 1), 4: (0, 1, 1, 1)}
DOUBLE = {65, 77}                # 한 번 휘두를 때 두 번 때린다(그림 스크립트)
# 걷는 속도(픽셀/프레임). units.dat 에는 비어 있어 널리 알려진 값을 적는다. 없으면 4.5.
WALK = {37: 5.5, 38: 3.7, 39: 5.1, 43: 6.7, 44: 2.5, 45: 6.7, 46: 4, 65: 4, 66: 5, 67: 3.2, 68: 4.9, 70: 5}

STYLES = {
    "think": "다음 구역의 적에 가장 잘 듣는 것을 산다",
    "same": "처음 고른 유닛만 더 뽑는다",
    "cheap": "가장 싼 유닛만 뽑는다",
    "attack": "공격 업그레이드만 한다",
    "armor": "방어 업그레이드만 한다",
    "hero": "영웅 살 돈만 모은다",
    "rush": "돈을 안 쓰고 게이트부터 친다",
}
# 선택 항목을 켰을 때만 더 해 보는 방법
MORE_STYLES = {"merge": {"merge": "합체할 것만 산다(회복도 켰으면 그것까지)"},
               "heal": {"heal": "돈을 모두 회복에 쓰며 게이트부터 친다",
                        "same+heal": "처음 고른 유닛만 뽑고 회복으로 버틴다"},
               "trap": {"trap": "함정 건물이 보이면 바로 깬다"}}
HURT = .7                        # 체력이 이만큼 남으면 회복을 뽑는다(그냥 돌아가는 것은 .45)
KEPT = .5                        # 생각하는 플레이어: 잃은 체력의 이만큼은 아직 산 유닛의 상처라 회복이 듣는다
REACH = 1.5                      # 생각하는 플레이어가 합체를 노리는 때: 드는 돈이 가진 돈의 이 배 안
BRAVE = .45                      # 매복을 다 잡고도 체력이 이 몫보다 덜 깎일 것 같으면 함정 건물을 깬다
GROW = 8 * 60                    # 키우고 깨려고 게이트를 살려 두는 가장 긴 시간(초). 그래도 안 되면 지나간다
ESCAPE = 5                       # 매복이 붙은 채로 구역을 벗어나는 데 걸리는 초. 그동안은 맞기만 한다
RICH = 5                         # 생각하는 플레이어는 회복 값의 이 배를 가졌을 때만 한 번 쓸 돈을 남긴다


def gun(stats, unit, air=False) -> dict | None:
    """그 유닛의 땅/하늘 무기. 포탑이 따로면 포탑의 무기를 읽는다. 없으면 None."""
    row, side = stats[str(unit)], "air" if air else "ground"
    if row["ground_weapon"] == 130 and row["air_weapon"] == 130 and row["subunit1"] not in (0, 228):
        row = stats[str(row["subunit1"])]
    if row[side + "_weapon"] == 130:
        return None
    return {"id": row[side + "_weapon"], "dmg": row[side + "_damage"], "cool": max(1, row[side + "_cooldown"])
            if side + "_cooldown" in row else max(1, row["ground_cooldown"] or 22),
            "range": row[side + "_range"], "kind": row[side + "_dmg_type"], "up": row[side + "_dmg_upgrade"],
            "hits": 2 if unit in DOUBLE else max(1, row[side + "_dmg_factor"]), "splash": row["splash_outer"]}


def damage(stats, spec, air=False) -> tuple[int, int]:
    """설계의 한 방과 업그레이드 증가량. 하늘 무기가 따로면 원래 비율대로 맞춘다."""
    g, a = gun(stats, spec["unit"]), gun(stats, spec["unit"], True)
    d, b = spec.get("damage", 0), spec.get("bonus", 0)
    if air and g and a and g["id"] != a["id"]:
        k = a["dmg"] * a["hits"] / max(1, g["dmg"] * g["hits"])
        return spec.get("air_damage", max(1, round(d * k))), max(1, round(b * k)) if b else 0
    return d, b


def roles(design) -> dict:
    """역할 이름 → 수치 칸. 뽑는 유닛, 영웅(`hero.이름`), 적, 게이트(`gate.이름`)."""
    out = dict(design["roster"])
    out.update({f"hero.{k}": v for k, v in design["heroes"].items()})
    out.update(design["enemies"])
    out.update({f"gate.{k}": v for k, v in design["gates"].items()})
    out.update(merged(design))
    if "trap" in design.get("options", {}):
        out["trap"] = design["options"]["trap"]
    return out


def merged(design) -> dict:
    """합체로 나오는 유닛(`merge.이름`). 요소를 안 켜면 비어 있다."""
    return {f"merge.{k}": v for k, v in design.get("options", {}).get("merge", {}).get("into", {}).items()}


def champions(design) -> set:
    """트리거로만 나오는 우리 유닛: 영웅과 합체 영웅"""
    return {s["unit"] for s in [*design["heroes"].values(), *merged(design).values()]}


def styles(design) -> dict:
    more = {k: v for name in MORE_STYLES if name in design.get("options", {}) for k, v in MORE_STYLES[name].items()}
    return {**STYLES, **more}


def wave(design, zone, players) -> dict:
    """그 인원일 때 한 번에 나오는 적."""
    return scaled(design, zone["wave"], players)


def scaled(design, group, players) -> dict:
    """인원에 맞춰 늘린 적 무리"""
    k = 1 + design["rules"].get("per_extra_player", 0) * (players - 1)
    return {r: max(n, math.floor(n * k + .5)) for r, n in group.items()}


def ambush(design, spot, players) -> dict:
    """그 인원일 때 함정 건물을 깨면 나오는 적"""
    return scaled(design, design["options"]["trap"]["zones"][spot]["ambush"], players)


def route_length(design, spot) -> float:
    """본진에서 그 구역까지 길을 따라 잰 타일 수."""
    links = {}
    for r in design["terrain"]["roads"]:
        a, b = r["between"]
        far = sum(math.dist(p, q) for p, q in zip(r["points"], r["points"][1:]))
        links.setdefault(a, []).append((b, far))
        links.setdefault(b, []).append((a, far))
    best, todo = {"home": 0.0}, ["home"]
    while todo:
        n = min(todo, key=best.get)
        todo.remove(n)
        for m, far in links.get(n, ()):
            if best[n] + far < best.get(m, 1e9):
                best[m] = best[n] + far
                todo.append(m)
    return best.get(spot, 1e9)


class Model:
    """설계에서 자주 쓰는 값을 미리 뽑아 둔다."""

    def __init__(self, design, stats):
        self.d, self.stats = design, stats
        self.mine = {**design["roster"], **{f"hero.{k}": v for k, v in design["heroes"].items()}, **merged(design)}
        self.mix, self.heal = merged(design), design.get("options", {}).get("heal")
        self.traps = design.get("options", {}).get("trap", {}).get("zones", {})
        self.guns = {k: (gun(stats, v["unit"]), gun(stats, v["unit"], True))
                     for k, v in {**self.mine, **design["enemies"]}.items()}
        self.row = {k: stats[str(v["unit"])] for k, v in roles(design).items()}
        self.far = {z["spot"]: route_length(design, z["spot"]) for z in design["zones"]}
        built = {s["unit"] for s in design["yard"]}
        open_ = bw.openings(built, {s["unit"] for s in design["roster"].values()},
                            champions(design), stats, self.gun_ups)
        self.fight = open_["fight"]
        self.memo = {}
        if self.heal:
            self.heal_supply = stats[str(self.heal["unit"])]["supply"]
            self.walk_cost = {z["spot"]: self.earns(z) * 2 * self.far[z["spot"]] * 32 / (4.5 * FPS) / 60
                              for z in design["zones"]}

    def earns(self, zone) -> float:
        """물결만 잡아서 버는 분당 돈"""
        rate = self.d["exchange"]["ore"] / self.d["exchange"]["score"]
        return sum(self.row[r]["destroy_score"] * n for r, n in zone["wave"].items()) * rate * 60 / zone["every"]

    def gun_ups(self, unit):
        return {g["up"] for g in (gun(self.stats, unit), gun(self.stats, unit, True)) if g}

    def price(self, key) -> int:
        s = self.d["roster"][key]
        if s.get("from"):
            n = bw.MORPH[s["unit"]][1]
            return (0 if s["unit"] in bw.FUSED else s["price"]) + n * self.price(s["from"])
        return s["price"]

    def per_kill(self, key, level, foe) -> float:
        """우리 유닛 하나가 그 적 하나를 잡는 데 걸리는 초. 못 때리면 무한."""
        memo = (key, level, foe)
        if memo in self.memo:
            return self.memo[memo]
        spec, row = roles(self.d)[foe], self.row[foe]
        g = self.guns[key][1 if row["flyer"] else 0]
        out = math.inf
        if g:
            d, b = damage(self.stats, self.mine[key], row["flyer"])
            out = self._seconds(g, d + b * level, spec["hp"], spec.get("shields", 0), spec["armor"], row["size"])
        self.memo[memo] = out
        return out

    @staticmethod
    def _seconds(g, dmg, hp, shields, armor, size):
        hit = max(.5, (dmg - armor) * SCALE[g["kind"]][size])
        swings = math.ceil(shields / max(1, dmg)) + math.ceil(hp / hit)
        busy = .6 if g["range"] < 40 else .85      # 달려가고 돌아서는 동안은 못 때린다
        more = min(1.8, 1 + g["splash"] / 60)
        return swings * g["cool"] / g["hits"] / FPS / busy / more

    def hurts(self, foe, key, armor_level, shield_level=0) -> float:
        """그 적 하나가 우리 유닛에게 초당 주는 피해."""
        memo = (foe, key, armor_level, "<")
        if memo not in self.memo:
            spec, row = self.d["enemies"][foe], self.row[key]
            g = self.guns[foe][1 if row["flyer"] else 0]
            out = 0.0
            if g:
                d, _ = damage(self.stats, spec, row["flyer"])
                hit = max(.5, (d - self.mine[key]["armor"] - armor_level) * SCALE[g["kind"]][row["size"]])
                out = hit * g["hits"] / g["cool"] * FPS * min(1.6, 1 + g["splash"] / 80) \
                    * (.55 if g["range"] < 40 else .8)
            self.memo[memo] = out
        return self.memo[memo]


class Player:
    def __init__(self, model, pick):
        self.m, self.pick = model, pick
        self.units = {pick: float(model.d["roster"][pick]["pick"])}   # 역할 → 마릿수(다친 만큼 소수)
        self.ore, self.score = model.d["start"]["ore"], 0.0
        self.up = {}
        self.bought = {}
        self.heals, self.next_heal, self.coming = 0, 0.0, None      # 회복: 쓴 횟수, 다음에 되는 때, 뽑는 중이면 나올 때

    def level(self, key):
        """그 유닛의 (공격, 방어) 업그레이드 단계"""
        g = self.m.guns[key][0] or self.m.guns[key][1]
        return self.up.get(g["up"], 0) if g else 0, self.up.get(self.m.row[key]["armor_upgrade"], 0)

    def bulk(self, key):
        s = self.m.mine[key]
        return s["hp"] + s.get("shields", 0)

    def supply(self):
        return sum(math.ceil(n) * self.m.row[k]["supply"] for k, n in self.units.items())

    def rate(self):
        return self.m.d["exchange"]["ore"] / self.m.d["exchange"]["score"]

    # ---- 살 것 고르기
    def force(self, zone) -> float:
        """그 구역에서 얼마나 센가: 초당 잡는 양 × 버티는 양."""
        foes = {r: n + zone["guards"].get(r, 0) * .3 for r, n in zone["wave"].items()}
        foes.update({r: n * .3 for r, n in zone["guards"].items() if r not in foes})
        gate = "gate." + zone["gate"]
        kill = hold = 0.0
        speed = {f: 0.0 for f in foes}
        ram = 0.0
        for k, n in self.units.items():
            a, d = self.level(k)
            ram += n / self.m.per_kill(k, a, gate)
            for f in foes:
                speed[f] += n / self.m.per_kill(k, a, f)
            pain = sum(c * self.m.hurts(f, k, d) for f, c in foes.items() if self.m.d["enemies"][f].get("damage"))
            hold += n * self.bulk(k) / max(pain, 1)
        busy = sum(c / max(speed[f], 1e-4) for f, c in foes.items())
        kill = 1 / (busy + .25 / max(ram, 1e-5))
        return kill * hold

    def parts(self, key):
        """합체 재료 중 모자란 것을 사는 데 드는 (돈, 인구). 만들 길이 없으면 None."""
        d, m = self.m.d, self.m
        ore, room = m.mix[key]["price"], 0
        for r, n in m.mix[key]["of"].items():
            lack = max(0, n - math.floor(self.units.get(r, 0) + 1e-6))
            if lack and r.startswith("hero."):
                h = d["heroes"][r[5:]]
                if h["from"].startswith("hero.") or any(k.startswith("hero.") for k in self.units):
                    return None                          # 다른 영웅을 데리고 있으면 못 만든다
                ore, room = ore + h["price"] + m.price(h["from"]), room + m.row[h["from"]]["supply"]
            elif lack:
                pair = bw.PAIR.get(m.mine[r]["unit"], 1)
                ore, room = ore + math.ceil(lack / pair) * m.price(r), room + lack * m.row[r]["supply"]
        return ore, room

    def options(self, style):
        d, m = self.m.d, self.m
        out = []
        if style in ("merge", "think"):
            for k, s in m.mix.items():
                got = self.parts(k) if self.units.get(k, 0) < s.get("limit", 1) and not s.get("caster") else None
                # 생각하는 플레이어는 재료 값까지 거의 모였을 때만 노린다. 처음부터 아끼면 아무것도 못 산다.
                if got and self.supply() + got[1] <= d["rules"]["supply"] * 2 and (style == "merge" or got[0] <= self.ore * REACH):
                    out.append(("merge", k[6:], got[0]))
        style = {"same+heal": "same"}.get(style, style)
        roster = {k: s for k, s in d["roster"].items() if not s.get("caster")}
        if style in ("same", "cheap", "think"):
            keys = {"same": [self.pick], "cheap": [min(roster, key=lambda k: m.price(k))], "think": list(roster)}
            for k in keys[style]:
                if self.supply() + m.row[k]["supply"] * bw.PAIR.get(m.mine[k]["unit"], 1) <= d["rules"]["supply"] * 2:
                    out.append(("unit", k, m.price(k)))
        if style in ("attack", "armor", "think"):
            for i in m.fight:
                spec = d["upgrades"]["attack" if 7 <= i <= 14 else "armor"]
                now = self.up.get(i, 0)
                if (style == "think" or (style == "attack") == (7 <= i <= 14)) and now < spec["levels"] and i != 15:
                    out.append(("up", i, spec["price"] + spec["step"] * now))
        if style in ("hero", "think") and not any(k.startswith("hero.") for k in self.units):
            for k, h in d["heroes"].items():
                base = h["from"]
                if base.startswith("hero.") or m.mine[f"hero.{k}"].get("caster"):
                    continue
                own = 0 if self.units.get(base, 0) > .5 else m.price(base)
                out.append(("hero", k, h["price"] + own))
        return out

    def take(self, kind, what):
        d = self.m.d
        if kind == "unit":
            self.units[what] = self.units.get(what, 0) + bw.PAIR.get(d["roster"][what]["unit"], 1)
        elif kind == "up":
            self.up[what] = self.up.get(what, 0) + 1
        elif kind == "merge":
            for r, n in self.m.mix["merge." + what]["of"].items():
                left = max(0, self.units.get(r, 0) - n)
                self.units[r] = left
                if left <= 1e-6:
                    del self.units[r]
            self.units["merge." + what] = self.units.get("merge." + what, 0) + 1
        else:
            base = d["heroes"][what]["from"]
            if self.units.get(base, 0) > .5:
                self.units[base] -= 1
                if self.units[base] <= 1e-6:
                    del self.units[base]
            self.units["hero." + what] = 1.0

    def gain(self, kind, what, price, zone, base):
        """1000원에 얼마나 세지나."""
        keep = dict(self.units), dict(self.up)
        self.take(kind, what)
        out = (self.force(zone) / max(base, 1e-9)) ** .5 - 1
        self.units, self.up = keep
        return out / price * 1000

    def shop(self, style, zone):
        """살 수 있을 때까지 산다. 다음에 살 것의 값을 돌려준다(모을 목표). 회복에 쓸 돈은 떼어 둔다."""
        keep = self.fund(style, zone)
        self.ore -= keep
        goal = self._shop(style, zone)
        self.ore += keep
        return goal + keep

    def fund(self, style, zone) -> float:
        heal = self.m.heal
        if not heal or style not in ("think", "same+heal", "merge"):
            return 0
        if style == "think":            # 걸어갔다 오는 것이 더 비싼 먼 구역에서만 남긴다
            return heal["price"] if self.m.walk_cost[zone["spot"]] > heal["price"] and self.ore > heal["price"] * RICH else 0
        return min(self.ore, heal["price"] * 3)

    def mend(self, now, full, style, spot) -> bool:
        """다쳤으면 회복을 뽑고, 나오면 부대를 낫게 한다. 회복을 기다리는 중이면 True."""
        heal = self.m.heal
        if not heal or style not in ("think", "heal", "same+heal", "merge") or not self.units:
            return False
        if style == "think" and self.m.walk_cost[spot] <= heal["price"]:
            return False                                 # 가까우면 걸어가서 낫는 편이 싸다
        if self.coming is not None:
            if now < self.coming:
                return True
            share = KEPT if style == "think" else 1      # 되풀이하는 쪽은 회복이 가장 잘 듣는 것으로 친다
            for k, n in full.items():
                have = self.units.get(k, 0)
                if have or share == 1:
                    self.units[k] = min(n, max(math.ceil(have), have + (n - have) * share))
            full.clear()
            full.update(self.units)
            self.coming, self.next_heal, self.heals = None, now + heal["every"], self.heals + 1
            return False
        body = lambda us: sum(n * self.bulk(k) for k, n in us.items())
        if body(self.units) < body(full) * HURT and self.ore >= heal["price"] \
                and self.supply() + self.m.heal_supply <= self.m.d["rules"]["supply"] * 2:
            self.ore -= heal["price"]
            self.coming = max(now + heal["time"], self.next_heal)
            return True
        return False

    def _shop(self, style, zone):
        while True:
            opts = self.options(style)
            if not opts:
                return math.inf
            if style == "think":
                base = self.force(zone)
                opts.sort(key=lambda o: -self.gain(*o, zone, base))
                best = opts[0]
                if best[2] > self.ore:
                    near = [o for o in opts[1:4] if o[2] <= self.ore
                            and self.gain(*o, zone, base) > .55 * self.gain(*best, zone, base)]
                    if not near:
                        return best[2]
                    best = near[0]
            else:
                best = min(opts, key=lambda o: o[2])
                if best[2] > self.ore:
                    return best[2]
            self.ore -= best[2]
            self.take(best[0], best[1])
            self.bought[best[:2]] = self.bought.get(best[:2], 0) + 1


def ready(m, crew, z, players) -> bool:
    """그 구역에 서서 돈을 벌 수 있나: 물결을 제때 잡고, 1분에 체력을 60% 넘게 잃지 않는가."""
    comes, pool = wave(m.d, z, players), sum(n * p.bulk(k) for p in crew for k, n in p.units.items())
    busy = 0.0
    for r, n in comes.items():
        speed = sum(c / m.per_kill(k, p.level(k)[0], r) for p in crew for k, c in p.units.items())
        busy += n / speed if speed else 0 if not m.d["enemies"][r].get("damage") else math.inf
    if busy > z["every"] * .8:
        return False
    guards = min(PULL, sum(z["guards"].values())) / max(1, sum(z["guards"].values()))
    hurt = 0.0
    for p in crew:
        for k, n in p.units.items():
            part = n * p.bulk(k) / pool
            hurt += part * sum((c * busy / z["every"] * .6 + z["guards"].get(r, 0) * guards * .25)
                               * m.hurts(r, k, p.level(k)[1]) for r, c in {**dict.fromkeys(z["guards"], 0), **comes}.items()
                               if m.d["enemies"][r].get("damage"))
    return hurt * 60 < pool * .6


def brave(m, crew, z, here, players) -> bool:
    """함정 건물을 깨고 나온 적을 다 잡을 만한가. 남은 수비대와 물결 한 번까지 함께 덤빈다고 본다."""
    foes = ambush(m.d, z["spot"], players)
    for part in (here["guards"], wave(m.d, z, players)):
        for r, n in part.items():
            foes[r] = foes.get(r, 0) + n
    body = sum(n * p.bulk(k) for p in crew for k, n in p.units.items())
    time = pain = 0.0
    for r, n in foes.items():
        speed = sum(c / m.per_kill(k, p.level(k)[0], r) for p in crew for k, c in p.units.items())
        if m.d["enemies"][r].get("damage"):
            time += n / speed if speed else math.inf
            pain += sum(n * c * p.bulk(k) / body * m.hurts(r, k, p.level(k)[1]) for p in crew for k, c in p.units.items())
    return pain * time * .55 < body * BRAVE


def frontier(design, cleared):
    """지금 갈 수 있는 구역. 길로 이어진 앞 구역을 깼어야 한다."""
    links = {}
    for r in design["terrain"]["roads"]:
        a, b = r["between"]
        links.setdefault(a, set()).add(b)
        links.setdefault(b, set()).add(a)
    zones = [z["spot"] for z in design["zones"]]
    return [z for z in zones if z not in cleared
            and any(n == "home" or n in cleared for n in links.get(z, ()))]


def play(design, stats, team, style="think", model=None, dare=None) -> dict:
    """한 판. `team` 은 사람마다 고른 유닛. 돌려주는 것은 이겼는지, 걸린 분, 까닭.

    `dare` 는 구역마다 함정 건물을 어떻게 하나: now(보이면 깬다), ready(지나는 길에 잡을 만하면 깬다),
    grow(게이트를 살려 두고 잡을 만해질 때까지 키워서 깬다), never(안 깬다).
    안 적으면 ready 다. 되풀이하는 방법들은 함정 건물을 안 건드린다.
    """
    m = model or Model(design, stats)
    plan = dict.fromkeys(m.traps, {"think": "ready", "trap": "now"}.get(style, "never"))
    plan.update(dare or {})
    style = "think" if style == "trap" else style
    crew = [Player(m, k) for k in team]
    farm = {}
    zones = {z["spot"]: z for z in design["zones"]}
    left = {s: {"guards": dict(z["guards"]), "gate": z.get("gate_hp", 100) / 100,
                "town": sum(stats[str(design["_no"][b])]["hp"] + stats[str(design["_no"][b])]["shields"]
                            for b in z.get("buildings", [])),
                "trap": 1.0 if s in m.traps else 0.0, "dare": plan.get(s), "mob": {}, "opened": None} for s, z in zones.items()}
    cleared, now, trips = [], 0.0, 0
    marks = []
    while len(cleared) < len(zones) and now < CAP:
        spot = min(frontier(design, cleared), key=lambda s: list(zones).index(s))
        z, here = zones[spot], left[spot]
        for p in crew:                                   # 본진: 바꾸고, 고치고, 산다
            p.ore += p.score * p.rate()
            p.score = 0.0
            p.units = {k: float(math.ceil(n - 1e-6)) for k, n in p.units.items() if n > 1e-6}
        goal = [p.shop(style, z) if style not in ("rush", "heal") else math.inf for p in crew]
        now += 15
        alive = [p for p in crew if p.units]
        if not alive:
            return {"won": False, "min": now / 60, "at": spot, "why": "전멸", "marks": marks, "crew": crew}
        pace = min(WALK.get(m.mine[k]["unit"], 4.5) for p in alive for k in p.units)
        now += m.far[spot] * 32 / (pace * FPS) * 1.15
        trips += 1
        later = [zones[s] for s in frontier(design, [*cleared, spot])]
        # 생각하는 플레이어는 다음 구역을 버틸 만할 때까지 이 게이트를 살려 두고 돈을 번다.
        hold = style == "think" and later and farm.get(spot, 0) < 7 * 60 \
            and not any(ready(m, alive, x, len(team)) for x in later)
        hold = hold or here["dare"] == "grow" and here["trap"] > 0 and farm.get(spot, 0) < GROW
        got = _stay(design, m, alive, z, here, goal, style, now, len(team), hold)
        farm[spot] = farm.get(spot, 0) + got["time"]
        now += got["time"]
        if got["end"] == "dead":
            return {"won": False, "min": now / 60, "at": spot, "why": "전멸", "marks": marks, "crew": crew}
        if got["end"] == "clear":
            cleared.append(spot)
            marks.append(round(now / 60, 1))
            for p in crew:
                p.score += z["reward"]
        else:
            now += m.far[spot] * 32 / (pace * FPS)
    won = len(cleared) == len(zones)
    return {"won": won, "min": now / 60, "at": None if won else spot, "why": "" if won else "시간 초과",
            "marks": marks, "crew": crew, "trips": trips, "opened": {s: x["opened"] for s, x in left.items() if x["opened"]}}


def _stay(design, m, crew, z, here, goal, style, now, players, hold=False):
    """한 번 나갔다가 돌아온다. 매복이 남아 있으면 빠져나오는 동안 더 맞는다."""
    got = _fight(design, m, crew, z, here, goal, style, now, players, hold)
    if got["end"] == "home" and here.get("mob"):
        body = sum(n * p.bulk(k) for p in crew for k, n in p.units.items())
        for p in crew:
            for k, n in list(p.units.items()):
                pain = sum(c * m.hurts(r, k, p.level(k)[1]) for r, c in here["mob"].items() if m.d["enemies"][r].get("damage"))
                p.units[k] = n - pain * n / body * ESCAPE
                if p.units[k] <= .02:
                    del p.units[k]
        got["time"] += ESCAPE
        if not any(p.units for p in crew):
            got["end"] = "dead"
    return got


def _fight(design, m, crew, z, here, goal, style, now, players, hold):
    """한 번 나가서 싸우다가 돌아오기로 할 때까지."""
    mob, dare, sure = here.setdefault("mob", {}), here.get("dare"), False
    comes, every, limit = wave(design, z, players), z["every"], z["limit"]
    foes, clock, t = {}, every * .5, 0.0
    full = sum(n * p.bulk(k) for p in crew for k, n in p.units.items())
    gate = "gate." + z["gate"]
    ram = here["gate"] / max(1e-9, sum(n / m.per_kill(k, p.level(k)[0], gate) for p in crew for k, n in p.units.items()))
    # 게이트를 2분 안에 부술 수 있을 때 친다. 그 전에는 나오는 적만 잡아 돈을 번다.
    strike = style in ("rush", "heal") or (ram < 120 and not hold)
    whole = [dict(p.units) for p in crew]
    while t < 900 and now + t < CAP:
        t += STEP
        if here["gate"] > 0:
            clock += STEP
            if clock >= every:
                clock = 0.0
                if sum(foes.values()) < limit:
                    for r, n in comes.items():
                        foes[r] = foes.get(r, 0) + n
        # 우리가 때린다: 게이트에서 나온 적 → 수비대 → 게이트 → 건물
        lines = [foes, mob, here["guards"]] if mob else [foes, here["guards"]]
        eager = here.get("trap", 0) > 0 and here["gate"] > 0 and dare in ("now", "ready", "grow")
        if eager and dare != "now" and not sure and round(t / STEP) % 20 == 1:
            sure = brave(m, crew, z, here, players)
        eager = eager and (dare == "now" or sure)
        for p in crew:
            for k, n in p.units.items():
                a, spare = p.level(k)[0], STEP * n
                if eager and dare == "now" and here["trap"] > 0:      # 앞뒤 안 가리고 함정 건물부터 때린다
                    spare = _crack(m, here, k, a, spare)
                for line in lines:
                    for r in list(line):
                        if spare <= 0:
                            break
                        need = m.per_kill(k, a, r)
                        if need == math.inf:
                            continue
                        dead = min(line[r], spare / need)
                        spare -= dead * need
                        line[r] -= dead
                        p.score += dead * m.row[r]["destroy_score"]
                        if line[r] < 1e-6:
                            del line[r]
                if eager and spare > 0 and here["trap"] > 0:
                    spare = _crack(m, here, k, a, spare)
                if spare > 0 and strike:
                    if here["gate"] > 0:
                        here["gate"] -= spare / m.per_kill(k, a, gate)
                        if here["gate"] <= 0:
                            p.score += m.row[gate]["destroy_score"]
                    elif here["town"] > 0:
                        g = m.guns[k][0]
                        if g:
                            d, b = damage(m.stats, m.mine[k])
                            here["town"] -= spare * (d + b * a) * SCALE[g["kind"]][3] * g["hits"] / g["cool"] * FPS
        if here.get("opened") and not here.get("paid") and not mob:      # 매복을 다 잡았다: 모두가 큰돈을 받는다
            here["paid"] = True
            for p in crew:
                p.ore += m.traps[z["spot"]]["ore"]
        if eager and here["trap"] <= 0:                  # 깨졌다: 매복이 나온다
            mob.update(ambush(design, z["spot"], players))
            here["opened"] = round((now + t) / 60, 1)
            crew[0].score += m.row["trap"]["destroy_score"]      # 적 건물이라 마지막에 때린 사람이 킬 점수도 받는다
        # 적이 때린다
        pull, mad = PULL + 3 * (players - 1), dict(foes)
        for r, n in mob.items():
            mad[r] = mad.get(r, 0) + n
        for r, n in here["guards"].items():
            got = min(n, max(0, pull - sum(mad.values())))
            if got:
                mad[r] = mad.get(r, 0) + got
        body = sum(n * p.bulk(k) for p in crew for k, n in p.units.items())
        for p in crew:
            for k, n in list(p.units.items()):
                part, d = n * p.bulk(k) / body, p.level(k)[1]
                pain = sum(c * m.hurts(r, k, d) for r, c in mad.items() if m.d["enemies"][r].get("damage"))
                p.units[k] = n - pain * part * STEP / p.bulk(k)
                if p.units[k] <= .02:
                    del p.units[k]
        waits = [p.mend(now + t, w, style, z["spot"]) for p, w in zip(crew, whole)] if m.heal else ()
        body = sum(n * p.bulk(k) for p in crew for k, n in p.units.items())
        if body <= 0 or not any(p.units for p in crew):
            return {"end": "dead", "time": t}
        if here["gate"] <= 0 and here["town"] <= 0 and not here["guards"] and not foes and not mob:
            return {"end": "clear", "time": t}
        if here["gate"] <= 0 and here["town"] <= 0 and t > 300:
            return {"end": "home", "time": t}          # 못 때리는 적만 남았다
        if style in ("rush", "heal"):
            continue
        if body < full * .45 and not any(waits):
            return {"end": "home", "time": t}
        if m.traps and t < 2 * m.far[z["spot"]] * 32 / (4.5 * FPS):
            continue                               # 오가는 시간만큼은 벌고 돌아간다. 함정 건물 셋을 견줄 때만 쓴다
        if not strike and not mob and all(p.ore + p.score * p.rate() >= g for p, g in zip(crew, goal) if g < math.inf) \
                and min(goal) < math.inf:
            return {"end": "home", "time": t}
    return {"end": "home", "time": t}


def _crack(m, here, key, level, spare) -> float:
    """함정 건물을 때린다. 남은 시간을 돌려준다."""
    need = m.per_kill(key, level, "trap") * here["trap"]
    if need == math.inf:
        return spare
    if need <= spare:
        here["trap"] = 0.0
        return spare - need
    here["trap"] -= spare / m.per_kill(key, level, "trap")
    return 0.0


def survey(design, stats, players=(1,), styles=STYLES, picks=None) -> list[dict]:
    """고른 유닛 × 돈 쓰는 법마다 한 판씩."""
    m, out = Model(design, stats), []
    names = [k for k, s in design["roster"].items() if s.get("pick")]
    for n in players:
        teams = [[k] for k in (picks or names)] if n == 1 else \
            [[names[(i + j) % len(names)] for j in range(n)] for i in range(len(names))]
        for style in styles:
            for team in teams:
                out.append({"players": n, "style": style, "team": "+".join(team), **play(design, stats, team, style, m)})
    return out


def main():
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("design")
    ap.add_argument("--players", type=int, action="append")
    ap.add_argument("--style", action="append", choices=[*STYLES, *(s for v in MORE_STYLES.values() for s in v)])
    ap.add_argument("--extra", action="append", default=[])
    a = ap.parse_args()
    stats = recipe.load_stats()
    design = recipe.prepare(a.design, stats, extras=a.extra)
    for r in survey(design, stats, a.players or (1,), a.style or styles(design)):
        top = sorted(((k, n) for p in r["crew"] for k, n in p.bought.items()), key=lambda x: -x[1])[:7]
        print(f"{r['players']}인 {r['style']:7} {r['team']:26} {'이김' if r['won'] else '짐  '} {r['min']:5.0f}분 "
              f"{r['at'] or ''} {r['why']} {r['marks']}")
        if r["style"] == "think":
            print("        산 것:", ", ".join(f"{k[1]}×{n}" for k, n in top))


if __name__ == "__main__":
    os.chdir(os.getcwd())
    main()
