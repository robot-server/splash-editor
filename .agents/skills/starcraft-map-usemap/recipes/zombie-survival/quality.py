"""설계의 최소 품질을 잰다. 하나라도 어긋나면 까닭과 고칠 방향을 적어 멈춘다.

check_form  글·수치·원본의 핵심이 다 있는가 (맵을 만들기 전)
check_units 바꾼 유닛으로도 놀이가 되는가
check_map   길·빈터·자리의 공평함을 재고, 물자 놓을 자리를 정한다
check_play  한 판을 짧게 모의해 난이도와 "한 가지 방법만으로 이기는가" 를 본다
"""
from __future__ import annotations

import bisect
import collections
import copy
import itertools
import json
import math
import os
import random
import re
import struct

import form
import rooms as city  # 방 그리기. 이 파일에서는 rooms 라는 이름을 다른 데 쓴다
from engine import (AT_ONCE, BAYS, BEACON, CRAFT, HEAVY, PYLON, TOP, CLOCK, COLORS, GEAR, GHOST, ITEMS, PRICE, SEATS, allot, bay, craft, core_box, gear, gear_memory, labs, flock, levels, more, most, night_memory, option, packs, scaled,
                    option_units, plain, power, scmap, sign, swarm, total, unit_facts, unlock, upgrade_time, upgrades)
import compare_maps  # engine 이 scripts 폴더를 길에 넣은 다음이라야 찾는다

# ------------------------------------------------------------------ 기준값 (까닭은 NOTES.md). 시간은 모두 화면 시계의 초다
RANGE = {
    "players": (4, 6, "여럿이 흩어져 시작하는 협동 놀이다"),
    "clock.timer": (35, 75, "한 판은 화면 시계로 35~75분(실제 약 25~50분)이다"),
    "clock.day": (90, 270, "낮은 물자를 모을 만큼, 밤을 잊지 않을 만큼이어야 한다"),
    "clock.night": (90, 270, "밤은 버티기 벅차되 지루하지 않아야 한다"),
    "clock.soon": (1, 10, "가운데로 걸어올 시간을 주고 알려야 한다"),
    "hunger": (0.35, 1.5, "식량은 가만히 있어도 줄어야 한다"),
    "infection.contact": (3, 15, "스치기만 해도 감염되거나, 붙어 있어도 괜찮으면 안 된다"),
    "infection.time": (90, 360, "치료제를 구하러 갈 시간은 있고 마음은 급해야 한다"),
    "revive.grace": (20, 90, "혼자 하는 사람이 부활시키러 갈 시간이다"),
    "stipend.max": (3, 15, "지원금은 여러 번 올려야 쓸모가 커진다"),
}
OPTION_RANGE = {                # 선택 항목을 켰을 때만 본다
    "build.free": (0, 2, "일꾼이 많으면 벙커가 쉬지 않고 고쳐진다"),
    "build.shelter.hp": (300, 3000, "금방 부서지면 지을 까닭이 없고, 안 부서지면 밤이 무섭지 않다"),
    "build.shelter.armor": (0, 3, "방어력이 높으면 흔한 적이 아예 못 부순다"),
    "build.shelter.cost": (100, 600, "지원금이나 장비와 견줘 고민이 되는 값이어야 한다"),
    "build.shelter.ammo": (0, 60, "탄약이 바닥나면 벙커 안에서도 못 쏜다"),
    "build.shelter.build": (10, 60, "떼가 온 다음에 지으면 늦어야 한다"),
    "build.shelter.limit": (1, 2, "여러 개를 이어 지으면 밤마다 거기만 있게 된다"),
    "build.tower.hp": (80, 400, "길을 통째로 막는 벽이 되면 안 된다"),
    "build.tower.armor": (0, 3, "길을 통째로 막는 벽이 되면 안 된다"),
    "build.tower.cost": (50, 300, "값이 없으면 벽처럼 이어 짓는다"),
    "build.tower.build": (5, 60, "짓는 동안 일꾼을 지켜야 한다"),
    "build.tower.limit": (1, 4, "많으면 길을 막는 벽이 된다"),
    "bomb.size": (3, 6, "한 칸만 날리면 쓸모가 없고, 넓으면 산 사람이 못 피한다"),
    "bomb.fuse": (5, 12, "내려놓고 물러날 시간은 있어야 한다"),
    "options.eud_night.sight": (4, 8, "너무 짧으면 총을 쏘기도 전에 물리고, 길면 낮과 다를 것이 없다"),
    "options.core.hp": (500, 30000, "들어가자마자 부서지거나 끝까지 안 부서지면 안 된다"),
    "options.core.armor": (0, 100, "처음 장비를 막되 다 올리면 듣는 값이어야 한다"),
    "options.core.reach": (4, 16, "멀리서 몰래 쏘거나, 소굴에 들어가자마자 나오면 안 된다"),
    "options.core.guard.every": (4, 20, "핵을 치는 동안 계속 나와야 한다"),
    "options.core.guard.cap": (4, 20, "혼자서도 감당할 수 있어야 한다"),
}
# 핵으로 못 쓰는 건물: 애벌레가 나오거나, 자원 건물이거나, 드나드는 굴이다
NO_CORE = {"Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Extractor", "Protoss Assimilator", "Zerg Nydus Canal"}
RUSH = 5                        # 공격을 한 번도 안 올리고 핵으로 달려가 부술 수 있는 한계(%)
CORE_GOOD = (20, 90)            # 익숙한 사람이 준비해서 갔을 때 핵을 부수는 비율(%)
CORE_EARLY = 0.45               # 핵이 부서지는 때(가운데 값)가 판의 이만큼은 지나야 한다
SKILLS = (("익숙한 사람", 1.0), ("서툰 사람", 0.6))
SIEGES = (300, 450, 600)        # 핵을 몇 초 쏴야 깨질 만큼 세졌을 때 치러 가는가. 짧을수록 오래 준비한다
FAIR = 45                       # 선택 항목은 익숙한 사람이 이만큼(%) 이기는 크기로 떼를 줄이고 견준다
SHELTER = (30, 200, 400)        # 벙커까지 이만큼(초) 안이면 돌아간다, 이만큼 넘는 탄약과 식량이 있으면 밤을 벙커에서 넘긴다
REBUILD = 8                     # 지을 수 있는 수에 끝이 없으면(원본) 이만큼(초)보다 먼 벙커로는 안 돌아가고 선 자리에 새로 짓는다
SHELTERED = 20                  # 같은 밤을 벙커 안에서 버티면 적어도 한 경우는 이만큼(%포인트) 더 살아야 한다
BUILD_GAIN = 35                 # 벙커를 써서 더 이겨도 되는 한계(%포인트)
BUILD_LOSS = 10                 # 벙커를 써서 덜 이겨도 되는 한계(%포인트)
BUILD_HELP = 8                  # 익숙하든 서툴든 한쪽은 벙커를 써서 판 전체로 이만큼(%포인트) 넘게 더 이겨야 한다
FULL = 30                       # ZOMBIE_GAMES 가 이보다 적으면 빨리 보는 것으로 치고 BUILD_HELP 를 가리지 않는다. 안 가렸다고 화면에 적는다
BUILD_GAMES = 150               # 벙커를 견주는 판 수. 30판으로는 차이를 못 가린다
BRIGHT = 3                      # 밤에도 시야가 이만큼 더 긴 동료나 감시탑이 하나는 있어야 고를 것이 생긴다
CORE_GAIN = 10                  # 핵을 노리는 쪽이 기다리는 쪽보다 이만큼 넘게(%) 더 이기면 기다릴 까닭이 없다
GOOD = {"익숙한 사람": (50, 98), "서툰 사람": (8, 80)}   # 탈출한 사람의 비율(%). 혼자, 자리의 절반, 다 찼을 때 모두 이 안이어야 한다
ONLY = 15                       # 공격이나 방어 하나만 올리는 것이 고루 올리는 것보다 이만큼(%포인트) 넘게 나으면 안 된다
EASY = 10                       # 혼자가 여럿보다 이만큼(%포인트) 넘게 더 이기면 안 된다. 혼자가 더 어려운 것은 괜찮다
STUCK = 50                      # 혼자라도 이만큼(%)의 판에서는 첫 밤을 넘겨 아침을 봐야 한다. 혼자 이기는 비율은 기준으로 삼지 않는다
LAZY = 20                       # 한 가지 방법만 되풀이했을 때 이겨도 되는 한계(%)
OPEN_MAX = 24                   # 벽 하나 없는 정사각형 빈터의 한계(타일)
YARD = 12                       # 12x12 가 다 비었으면 트인 땅으로 센다
ROAD_MIN, ROAD_GOOD = 3, 5      # 길 너비(타일). 이보다 좁으면 거절한다 / 이 너비가 넘는 것이 좋다
SUPPLY = 0.5                    # 여럿이 다 주웠을 때 식량이 먹을 양의 몇 할은 되어야 하는가
SAME_LAND, SAME_TEXT = 0.45, 3  # 예시와 지형이 이만큼 겹치거나 문장이 이만큼 넘게 같으면 베낀 것으로 본다
MESSAGES = {k: must for k, _why, must, _may in form.MESSAGES}
MAY = {k: may for k, _why, _must, may in form.MESSAGES if may}
SOUNDS = tuple(k for k, _when, _v in form.SOUNDS)
ROLES = ("hero", "shopper", "upgrader", "rescue", *ITEMS)
JOSA = re.compile(r"을\(를\)|이\(가\)|은\(는\)|와\(과\)|으\(로\)|\(으\)로")
# 줍는 물건의 실제 색. 설치본 그림을 그려 보고 적었다. 이름의 1·2 는 크기만 다르고 색은 같다.
ITEM_COLOR = {"Mineral Cluster Type 1": "파랑", "Mineral Cluster Type 2": "파랑",
              **{f"{n} Type {i}": "초록" for n in ("Protoss Vespene Gas Orb", "Zerg Vespene Gas Sac", "Terran Vespene Gas Tank") for i in (1, 2)},
              "Khalis Crystal": "하늘", "Uraj Crystal": "보라", "Khaydarin Crystal": "연보라", "Young Chrysalis": "갈색",
              "Psi Emitter": "은색", "Data Disc": "흰색"}


def half(d):
    """자리의 절반. 난이도는 혼자, 절반, 다 찼을 때를 모두 잰다."""
    return max(2, d["players"] // 2)


class Bad(SystemExit):
    pass


class Report:
    """어긋난 것을 종류별로 모으고, 잰 수치도 함께 들고 있는다. 거절할 때 둘 다 보여 준다."""

    def __init__(self):
        self.bad, self.notes, self.fatal = {}, [], False

    def no(self, kind, why, fatal=False):
        """fatal 이면 이것을 고치기 전에는 뒤를 잴 수 없다."""
        self.bad.setdefault(kind, {})[why] = True
        self.fatal |= fatal

    def note(self, line):
        self.notes.append(line)

    def finish(self):
        if self.bad:
            lines = ["설계가 품질 기준에 못 미쳐 맵을 만들지 않았습니다."]
            for kind, whys in self.bad.items():
                lines += [f"[{kind}]", *[f"- {w}" for w in whys]]
            if self.notes:
                lines += ["[잰 것]", *[f"  {n}" for n in self.notes]]
            if self.fatal:
                lines.append("위의 것을 고쳐야 나머지를 잴 수 있습니다.")
            raise Bad("\n".join(lines))

    def pause(self):
        """뒤를 잴 수 없을 때만 여기서 멈춘다."""
        if self.fatal:
            self.finish()


def dig(d, path):
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def player_units(d):
    """사람이 다루게 되는 유닛."""
    roles = {"hero", "shopper", "upgrader", *d["recruits"]}
    for item in d["shop"]["items"]:
        roles |= set(item["give"]) - {"cash", "stipend", *ITEMS}
    if option(d, "build"):
        roles.add(option(d, "build")["builder"])
    units = {d["units"][r] for r in roles if r in d["units"]}
    if units & set(CRAFT) and "barricade" in d["units"]:
        units.add(d["units"]["barricade"])
    units |= {unit for unit, _name, _st, made in option_units(d) if made}
    return units | {x["unit"] for x in d["extra_units"] if x["owner"] <= d["players"]}


# ------------------------------------------------------------------ 1. 글과 수치

def texts(d):
    """(어디, 글) 목록. 맵에 나타나는 글은 여기 다 있다."""
    out = [(k, d.get(k)) for k in ("title", "description", "objectives", "leaderboard")]
    out += [(f"briefing {i + 1}번째", t) for i, t in enumerate(d.get("briefing", []))]
    out += [(f"messages.{k}", d.get("messages", {}).get(k)) for k in MESSAGES if k != "all_dead" or d["revive"].get("grace")]
    out += [(f"names.{k}", d.get("names", {}).get(k)) for k in d.get("units", {})]
    out += [(f"prop_names.{k}", v) for k, v in d.get("prop_names", {}).items()]
    out += [(f"box_names.{k}", v[0]) for k, v in d.get("box_names", {}).items()]
    out += [("map.doors.name", d["map"]["doors"]["name"])] if (d["map"].get("doors") or {}).get("name") else []
    out += [(f"settings.{x['unit']}", x["name"]) for x in d.get("settings", [])]
    out += [(f"forces.{k}", d.get("forces", {}).get(k)) for k in ("survivors", "infected")]
    out += [(f"shop.{i.get('key')}.label", i.get("label")) for i in d.get("shop", {}).get("items", [])]
    out += [(f"shop.{i.get('key')}.bought", i.get("bought")) for i in d.get("shop", {}).get("items", [])]
    out += [(f"dens.{i + 1}번째 이름", x.get("name")) for i, x in enumerate(d["dens"])]
    out += [(f"nights.{i + 1}번째 warn", n["warn"]) for i, n in enumerate(d.get("nights", [])) if "warn" in n]
    for key in ("build", "core", "eud_night", "eud_gear"):
        x = option(d, key)
        if x:
            out += [(f"{'' if key == 'build' else 'options.'}{key}.text.{k}", v) for k, v in x["text"].items()]
    out += [(f"bomb.text.{k}", v) for k, v in (d.get("bomb") or {"text": {}})["text"].items()]
    out += [(f"options 의 {u} 이름", name) for u, name, _st, _made in option_units(d)]
    return out


def times(d):
    """글에 적어도 되는 시간 (칸, 화면 시계의 초)."""
    c = d["clock"]
    more = [(p, dig(d, p)) for p in ("build.shelter.build", "build.tower.build", "options.core.guard.every", "revive.grace", "bomb.fuse")]
    return [(p, v) for p, v in more if v] + [("clock.timer", total(d)), ("clock.soon", c["soon"] * 60), ("clock.day", c["day"]), ("clock.night", c["night"]),
            ("infection.time", d["infection"]["time"]), ("infection.warn", d["infection"]["warn"]),
            ("infection.contact", d["infection"]["contact"]),
            ("stipend.every", d["stipend"]["every"]), *[("upgrade.seconds", upgrade_time(d))] * (upgrade_time(d) > AT_ONCE)]


def clock_words(text):
    """글에 적힌 시간을 (적힌 그대로, 초) 로 낸다. "1시간 5분", "2분 30초", "90초" 를 읽는다."""
    for m in re.finditer(r"(?:(\d+)\s*시간\s*)?(?:(\d+)\s*분(?!의)\s*)?(?:(\d+)\s*초)?", text):
        if m.group().strip():
            h, mi, s = (int(v or 0) for v in m.groups())
            yield m.group().strip(), h * 3600 + mi * 60 + s


def show_time(seconds):
    m, s = divmod(round(seconds), 60)
    return " ".join([f"{m}분"] * bool(m) + [f"{s}초"] * bool(s or not m))


def check_times(d, rep):
    """화면에 시계가 늘 떠 있다. 글의 시간이 시계와 다르면 플레이어가 속는다."""
    c, known, seen = d["clock"], times(d), {}
    if c["timer"] % 5:
        rep.no("시간", f"clock.timer = {c['timer']} 는 5의 배수로 적으세요. 화면 시계가 60:00 처럼 딱 떨어지는 값에서 시작해야 글과 맞습니다.")
    if c["soon"] != int(c["soon"]):
        rep.no("시간", f"clock.soon = {c['soon']} 은 정수(분)로 적으세요. 글에 그 숫자가 그대로 나옵니다.")
    for where, text in texts(d):
        if not isinstance(text, str):
            continue
        if re.search(r"(한|두|세|반)\s*시간", text):
            rep.no("시간", f"{where} 의 시간을 화면 시계와 견줄 수 있게 숫자로 적으세요: {text}")
        for word, secs in clock_words(re.sub(r"\{[^}]*\}", " ", text)):
            match = [name for name, v in known if abs(v - secs) < 0.5]
            if match:
                seen.setdefault(f"{word} = {' 또는 '.join(match)}", []).append(where)
            else:
                rep.no("시간", f"{where} 에 적힌 {word} 는 설계의 어느 시간과도 다릅니다. 화면 시계의 숫자로 적으세요 "
                       f"(판 {c['timer']}분, 낮 {show_time(c['day'])}, 밤 {show_time(c['night'])}, 감염 {show_time(d['infection']['time'])}, "
                       f"지원금 {show_time(d['stipend']['every'])}마다). 실제로 걸리는 시간은 글에 적지 않습니다.")
    for name in ("description", "objectives"):
        if total(d) not in [s for _w, s in clock_words(d[name])]:
            rep.no("시간", f"{name} 에 판의 길이 {c['timer']}분이 없습니다. 언제까지 버티는지 시계의 숫자로 알려야 합니다.")
    rep.note(f"시간: 시계는 {c['timer']}:00 에서 시작한다(실제로는 약 {total(d) * CLOCK / 60:.0f}분). 낮 {show_time(c['day'])}, 밤 {show_time(c['night'])}")
    if seen:
        rep.note("글 속 시간: " + "; ".join(f"{k} ({', '.join(v)})" for k, v in seen.items()))


def fit_night(c):
    """시계는 그대로 두고, 밤 한가운데에 끝나는 가까운 낮·밤 길이를 찾는다."""
    whole = c["timer"] * 60
    best = min(((abs(a - c["day"]) + abs(b - c["night"]), a, b) for a in range(90, 271, 5) for b in range(90, 271, 5)
                if a + b * 0.4 <= whole % (a + b) <= a + b * 0.9), default=None)
    return best[1:] if best else (c["day"], c["night"])


def check_form(d, rep=None):
    alone, rep = rep is None, rep or Report()
    for why in form.check(d):
        rep.no("형식", why + (" FORMAT.md 를 보세요." if not rep.bad else ""), fatal=True)
    rep.pause()                                     # 칸이 빠졌으면 뒤를 읽을 수 없다
    if len(d["dilemmas"]) < 2:
        rep.no("규칙", "dilemmas 가 두 개보다 적습니다. 플레이어가 무엇을 두고 고르는지 먼저 적으세요.")
    for path, (lo, hi, why) in RANGE.items():
        v = dig(d, path)
        if v is not None and not lo <= v <= hi:
            rep.no("수치", f"{path} = {v} 는 {lo}~{hi} 를 벗어납니다. {why}.")
    wait, slow = upgrade_time(d), d["upgrade"].get("slow", "").strip()
    if wait <= 0:
        rep.no("수치", f"upgrade.seconds = {wait} 는 0보다 커야 합니다. 바로 끝나게 하려면 칸을 지우세요.")
    elif wait > AT_ONCE and not slow:
        rep.no("수치", f"upgrade.seconds = {wait} 면 누르고 기다려야 합니다. 바로 끝나게 칸을 지우거나, 기다림이 컨셉에 왜 필요한지 upgrade.slow 에 적으세요.")
    elif wait <= AT_ONCE and slow:
        rep.no("수치", "upgrade.slow 는 upgrade.seconds 가 1초를 넘을 때만 적습니다. 칸을 지우세요.")
    fewer = (d.get("without") or {}).get("seats", "").strip()
    if d["players"] < SEATS and not fewer:
        rep.no("규칙", f"players = {d['players']} 이면 자리가 {SEATS - d['players']}개 남습니다. 칸을 지워 {SEATS}명으로 하고 시작 자리와 건물을 늘리거나, 사용자가 바란 것이면 without.seats 에 까닭을 적으세요.")
    elif d["players"] >= SEATS and fewer:
        rep.no("규칙", "자리를 다 열었는데 without.seats 에 줄인 까닭을 적었습니다. 지우세요.")
    by = (d.get("scale") or {}).get("by")
    if by is not None and (len(by) != d["players"] or by[0] != 1 or any(b <= a for a, b in zip(by, by[1:])) or by[-1] > 8):
        rep.no("수치", f"scale.by = {by} 는 인원마다 하나씩 {d['players']}개를 적습니다. 첫 수는 1 이고 사람이 늘 때마다 커져야 하며 8 까지입니다.", fatal=True)
        rep.pause()                                 # 뒤에서 인원마다의 수를 꺼내 쓴다
    (low, top), why = levels(d), d["upgrade"].get("why", "").strip()
    if not 0 <= low < top <= TOP or low != int(low) or top != int(top):
        rep.no("수치", f"upgrade.start = {low}, levels = {top} 입니다. 0 <= start < levels <= {TOP} 인 정수여야 합니다.")
    elif (low, top) != (0, TOP) and not why:
        rep.no("수치", f"장비가 {low}단계에서 시작해 {top}단계에서 막힙니다. start 와 levels 를 지우면 0에서 {TOP}단계까지 오릅니다. 플레이어가 세져서 쉬우면 막지 말고 뒤쪽 밤에 더 센 적을 내보내세요. "
               "사용자가 그렇게 바랐거나 막아야 놀이가 되면 upgrade.why 에 까닭을 적으세요.")
    elif (low, top) == (0, TOP) and why:
        rep.no("수치", "upgrade.why 는 upgrade.start 나 levels 를 바꿨을 때만 적습니다. 칸을 지우세요.")
    if ("chase" in d) != ("sight" in d) or d.get("chase", 1) <= 0:
        rep.no("수치", "chase 와 sight 는 함께 적거나 함께 뺍니다. 빼면 좀비가 저마다 사람을 찾아가고(원본), 적으면 떼를 한 사람씩 돌아가며 보냅니다.", fatal=True)
    for key, what in (("bomb", "상점에서 사서 둘레의 모든 것을 날리는 폭탄"), ("build", "로봇으로 감시탑을 짓고, 설계도를 주우면 벙커도 짓는 것")):
        why = (d.get("without") or {}).get(key, "").strip()
        if not d.get(key) and not why:
            rep.no("규칙", f"{key} 가 없습니다. {what}은 원본에 늘 있는 장치입니다. FORMAT.md 를 보고 적거나, 사용자가 빼 달라고 했으면 without.{key} 에 까닭을 적으세요.")
        elif d.get(key) and why:
            rep.no("규칙", f"{key} 를 적어 놓고 without.{key} 에 뺀 까닭도 적었습니다. 하나를 지우세요.")
    if set(d.get("without") or {}) - {"bomb", "build", "seats"}:
        rep.no("규칙", "without 에는 bomb, build, seats 만 적습니다.")
    for path in ("clock.day", "clock.night", "hunger", "infection.contact", "infection.time", "stipend.every", "stipend.amount",
                 "start.ammo", "start.food"):
        if dig(d, path) <= 0:
            rep.no("수치", f"{path} 는 0보다 커야 합니다.", fatal=True)
    for where, text in texts(d):
        if not isinstance(text, str) or not text.strip():
            rep.no("글", f"{where} 글이 비었습니다.")
            continue
        if JOSA.search(text):
            rep.no("글", f"{where} 에 괄호 조사가 있습니다. 조사가 필요 없게 고쳐 쓰세요: {text}")
        key = where.partition(".")[2]
        marks = set(re.findall(r"\{([^}]*)\}", text)) - set(COLORS)
        want = set(MESSAGES.get(key, ())) if where.startswith("messages.") else set()
        may = want | set(MAY.get(key, ())) if where.startswith("messages.") else set()
        if want - marks:
            rep.no("글", f"{where} 에 {{{'}, {'.join(sorted(want - marks))}}} 가 빠졌습니다. 플레이어가 숫자를 알아야 합니다.")
        if marks - may:
            rep.no("글", f"{where} 에 모르는 자리가 있습니다: {sorted(marks - may)}")
    lack = [c for c in ("노랑", "초록", "빨강") if "{%s}" % c not in str(d["objectives"])]
    if lack:
        rep.no("글", f"objectives 에 {', '.join(lack)} 이 없습니다. 제목은 {{노랑}}, 이기는 조건은 {{초록}}, 지는 조건은 {{빨강}} 으로 칠하고 {{기본}} 으로 돌아오세요.")
    for k in d["messages"]:
        if k == "all_dead" and not d["revive"].get("grace"):
            rep.no("글", "messages.all_dead 는 revive.grace 를 적었을 때만 나옵니다. 지금은 모두 죽는 순간 지니 지우세요.")
        elif k not in MESSAGES:
            rep.no("글", f"messages.{k} 는 쓰이지 않는 칸입니다. FORMAT.md 의 글 표를 보세요.")
    for k in SOUNDS:
        if k not in d["sounds"]:
            rep.no("소리", f"sounds.{k} 가 없습니다. FORMAT.md 의 소리 표에 쓸 만한 값이 있습니다.")
        elif d["sounds"][k][0].lower().startswith("staredit"):
            rep.no("소리", f"sounds.{k} 는 맵에 넣는 소리 경로입니다. 스타에 원래 있는 소리만 쓰세요.")
    units = d["units"]
    for r in dict.fromkeys([*ROLES, *d["recruits"], *d["foes"], *d["biters"], d["final_form"]]):
        if r not in units:
            rep.no("유닛", f"units 에 {r} 역할이 없습니다.", fatal=True)
    for r in dict.fromkeys(["hero", "shopper", "upgrader", "rescue", *d["recruits"], *d["foes"], d["final_form"]]):
        if r not in d["stats"]:
            rep.no("유닛", f"stats 에 {r} 의 체력이 없습니다.", fatal=True)
    colors = collections.defaultdict(list)
    for role in (*ITEMS, *gear(d)):
        colors[ITEM_COLOR.get(units[role])].append(role)
    if option(d, "build"):
        colors[ITEM_COLOR.get(option(d, "build")["item"]["unit"])].append("build.item")
    for color, roles in colors.items():
        if color and len(roles) > 1:
            free = [f"{n}({c})" for n, c in ITEM_COLOR.items() if c not in colors and "Type 2" not in n]
            rep.no("유닛", f"{', '.join(roles)} 가 모두 {color}색입니다. 멀리서 구별이 안 되니 다른 색을 쓰세요: {', '.join(free)}")
    # 같은 유닛 종류에 값을 두 번 적으면 마지막 값만 맵에 남는다
    twice = collections.defaultdict(list)
    for r in d["stats"]:
        twice[units.get(r)].append(f"stats.{r}")
    for x in d.get("settings", []):
        twice[units.get(x["unit"], x["unit"])].append("settings")
    for u in d.get("box_names", {}):
        twice[u].append("box_names")
    for u in d.get("prop_names", {}):
        twice[u].append("prop_names")
    for u, *_rest in option_units(d):
        twice[u].append("options")
    named = set(twice) | set(units.values())
    for key, used in (("props", d["props"]), ("extra_units", d["extra_units"]), ("비콘", [{"unit": BEACON}]), ("값을 보여 주는 미네랄", [{"unit": PRICE}]),
                      ("build.unlock", [{"unit": unlock(d)}] * bool(unlock(d))), ("shop.labs", [{"unit": bay(d)["lab"]}] * bool(labs(d))),
                      ("장비 건물을 켜는 파일런", [{"unit": PYLON}] * (units.get("upgrader") == "Protoss Forge"))):
        bare = {x["unit"] for x in used} - named - set(units)
        if bare:
            rep.no("유닛", f"{key} 에 쓴 {', '.join(sorted(bare))} 의 이름이 없습니다. prop_names 에 적으세요. 안 적으면 스타의 원래 이름이 그대로 보입니다.")
    for u, where in twice.items():
        if len(where) > 1:
            rep.no("유닛", f"{u} 의 능력치를 {', '.join(where)} 에 두 번 적었습니다. 능력치는 유닛 종류마다 하나뿐이라 마지막 값만 남습니다.")
    for b in {b["unit"] for b in d["boxes"]} - set(d.get("box_names", {})):
        rep.no("유닛", f"box_names 에 {b} 의 이름과 체력이 없습니다. 부수는 건물은 무엇이 나오는지 이름으로 알아야 합니다.")
    for i, b in enumerate(d["boxes"], 1):
        if set(b["drop"]) - set(ITEMS):
            rep.no("물자", f"boxes {i}번째 drop 에 줍는 물건이 아닌 것이 있습니다: {sorted(set(b['drop']) - set(ITEMS))}", fatal=True)
    # 원본의 핵심
    core = [(len(d["foes"]) >= 3 and set(d["biters"]) <= set(d["foes"]) and d["biters"],
             "적은 세 가지가 넘고 그중 하나는 닿으면 감염시켜야 합니다."),
            (len(d["recruits"]) >= 2, "도시에서 구하는 동료가 두 가지는 있어야 합니다. 힘이 느는 길 가운데 하나입니다."),
            (len(d["gates"]) >= 6, "좀비가 나오는 가장자리 자리(gates)는 여섯 군데가 넘어야 합니다. 한쪽만 막고 버티면 안 됩니다."),
            (d["revive"]["cost"] > 0, "두 번째 부활부터는 돈이 들어야 합니다.")]
    for ok, why in core:
        if not ok:
            rep.no("규칙", why)
    paid = (option(d, "eud_gear") or {}).get("bay", True)
    if not len(d["starts"]) == d["players"] == len(d["shop"]["desks"]):
        rep.no("규칙", f"starts({len(d['starts'])}개)와 shop.desks({len(d['shop']['desks'])}개)는 사람 수({d['players']})만큼 있어야 합니다.", fatal=True)
    if paid and len(labs(d)) != (d["players"] if levels(d)[1] > 1 else 0):
        rep.no("규칙", f"shop.labs 가 {len(labs(d))}개입니다. 장비는 0단계에서 시작하고 2단계부터 {bay(d)['lab']} 가 있어야 하니 사람 수({d['players']})만큼 적으세요. 한 단계뿐이면 지우세요.", fatal=True)
    if not all(len(d["pickups"][k]) == 4 for k in ("cash", "ammo", "food")):
        rep.no("규칙", "pickups 의 cash·ammo·food 는 네 가지 양을 적습니다.", fatal=True)
    gives = [k for i in d["shop"]["items"] for k in i["give"]]
    for k in ("food", "ammo", "cure", "heal", "stipend", *["bomb"] * bool(d.get("bomb"))):
        if k not in gives:
            rep.no("상점", f"상점에 {k} 가 없습니다. 주워서 못 구한 것을 돈으로 사는 길이 있어야 합니다.", fatal=k == "stipend")
    for i in d["shop"]["items"]:
        unknown = set(i["give"]) - {"cash", "stipend", *ITEMS} - set(units)
        if unknown or i["cost"] <= 0 or not i["give"]:
            rep.no("상점", f"상점 물건 {i['key']} 의 값이나 주는 것이 이상합니다: {sorted(unknown)}", fatal=True)
            continue
        if any(units.get(k) in CRAFT for k in i["give"]) and "barricade" not in units:
            rep.no("상점", "일꾼을 팔려면 지을 것(barricade 역할)이 있어야 합니다. 없으면 건설 버튼이 쓸모없습니다.")
        if units.get(next(iter(i["give"]))) == "Spider Mine" and not i.get("sign"):
            rep.no("상점", f"상점 물건 {i['key']} 에 sign(견본 유닛)을 적으세요. 지뢰는 땅에 묻혀 견본으로 안 보입니다.")
    beacons = [*[(i["key"], i["at"]) for i in d["shop"]["items"]], ("부활", d["shop"]["revive"])]
    for (a, p), (b, q) in itertools.combinations(beacons, 2):
        if max(abs(p[0] - q[0]), abs(p[1] - q[1])) < 5:
            rep.no("상점", f"상점 비콘 {a} 와 {b} 가 {max(abs(p[0] - q[0]), abs(p[1] - q[1]))}칸 떨어졌습니다. 곁에 가면 뜨는 값이 서로 섞이니 가로나 세로로 5칸 넘게 떼세요.")
    keys = [i["key"] for i in d["shop"]["items"]]
    if len(set(keys)) != len(keys):
        rep.no("상점", "상점 물건의 key 가 겹칩니다.")
    check_options(d, rep)
    check_times(d, rep)
    # 긴장이 오르는가
    c, nights = d["clock"], d["nights"]
    if not nights:
        rep.no("밤", "nights 가 비었습니다.", fatal=True)
        rep.pause()
    power = [sum(n["pack"].values()) * n["cap"] / n["every"] for n in nights]
    if any(b < a * 0.8 for a, b in zip(power, power[1:])) or power[-1] < 2.5 * power[0]:
        rep.no("밤", "밤이 갈수록 떼가 커져야 합니다. nights 의 cap·pack 을 늘리거나 every 를 줄이세요 "
               f"(지금 크기 {', '.join(str(round(p)) for p in power)}).")
    for i, n in enumerate(nights, 1):
        bad = (set(n["pack"]) | set(n.get("special", {}))) - set(d["foes"])
        if bad:
            rep.no("밤", f"{i}번째 밤에 모르는 적이 있습니다: {sorted(bad)}", fatal=True)
        if most(d, n["cap"], d["players"]) > 400:
            rep.no("밤", f"{i}번째 밤의 상한은 {d['players']}명이면 {most(d, n['cap'], d['players'])}마리라 400 을 넘습니다. 유닛이 너무 많으면 더 만들어지지 않습니다.")
    round_, turn = c["day"] + c["night"], total(d) % (c["day"] + c["night"])
    if turn <= c["day"] + 22:
        day, night = fit_night(c)
        rep.no("밤", f"구조대가 낮에 옵니다. 마지막이 싱거워지니 밤에 끝나게 clock.day·night 를 고치세요 (예: 낮 {day}초, 밤 {night}초). "
               "clock.timer 는 5분씩만 바꿀 수 있습니다.")
    count = math.ceil((total(d) - c["day"]) / round_)
    if not count - 3 <= len(nights) <= count or count < 5:
        rep.no("밤", f"밤이 {count}번 오는데 nights 는 {len(nights)}개입니다. 밤은 다섯 번이 넘고, 내용은 {max(1, count - 3)}~{count}개 적으세요.")
    for i, n in enumerate(nights, 1):
        if "마지막 밤" in n.get("warn", "") and i != count:
            rep.no("밤", f"{i}번째 밤의 warn 에 마지막 밤이라고 적었는데 밤은 {count}번 옵니다.")
    # 지형 밑그림
    m = d["map"]
    w, h = m["size"]
    if m["tileset"] == 2:
        rep.no("지형", "타일셋 2(Installation)에는 물자와 건물을 놓을 수 있는 바닥이 없습니다. 다른 타일셋을 고르세요.")
    if w not in (96, 128, 192, 256) or h not in (96, 128, 192, 256) or w * h < 96 * 128:
        rep.no("지형", "맵 크기는 96x128 이 넘어야 돌아다닐 도시가 됩니다. 가로·세로는 96, 128, 192, 256 중에서 고르세요.", fatal=True)
    wrong = [f"{i + 1}번째 줄이 {len(r)}칸" for i, r in enumerate(m["rows"]) if len(r) != w // 2]
    if len(m["rows"]) != h // 2 or wrong:
        rep.no("지형", f"map.rows 는 {w // 2}칸 x {h // 2}줄이어야 합니다 (지금 {len(m['rows'])}줄{', ' + ', '.join(wrong[:4]) if wrong else ''}).", fatal=True)
    unknown = ({ch for r in m["rows"] for ch in r} | set(m["order"])) - set(m["legend"]) - set(m.get("flat", {})) - {"."}
    if unknown:
        rep.no("지형", f"map.legend 에 없는 글자가 있습니다: {sorted(unknown)}", fatal=True)
    for why in city.faults(d):
        rep.no("방", why)
    if not m.get("rooms") and not m.get("open_field"):
        rep.no("방", "map.rooms 가 없습니다. 이 놀이는 방을 하나씩 부수고 들어가 뒤지는 도시입니다. sketch.py 의 City 로 집과 가게를 그리세요. "
               "일부러 벌판으로 만들 때만 map.open_field 를 true 로 적습니다.")
    lost = [k for k in ("rooms", "locked", "open", "indoors") if k not in (m.get("city") or {})] if m.get("rooms") else []
    if lost:
        rep.no("방", f"map.city 에 {', '.join(lost)} 을 적으세요. 어떤 도시를 바라는지입니다: rooms 방의 수, locked 문을 부숴야 들어가는 방의 몫(0~1), "
               "open 12x12 넘게 트인 땅의 몫(0~1), indoors 물자를 방 안에 두는 몫(0~1). 컨셉에서 정합니다. 문이 다 열린 마을도, 큰 공원이 있는 도시도 됩니다.", fatal=True)
        rep.pause()
    if (m.get("doors") or {}).get("wide") == units.get("barricade") and units.get("barricade"):
        full = d["stats"]["barricade"]["hp"]
        if not 0.4 * full <= m["doors"]["hp"] <= full:
            rep.no("방", f"map.doors.hp 는 바리케이드 체력 {full} 의 40~100% 로 적으세요. 테란 건물은 1/3 아래면 불이 붙어 저절로 무너집니다.")
    if m["legend"].get(".", m["ground"]) != m["ground"]:
        rep.no("지형", f"legend 의 '.' 은 ground({m['ground']}) 와 같은 번호여야 합니다. 비워 둔 칸은 ground 그대로 남습니다.")
    unpainted = {ch for r in m["rows"] for ch in r} - set(m["order"]) - set(m.get("flat", {})) - {"."}
    if unpainted:
        rep.no("지형", f"map.order 에 없는 글자는 칠해지지 않습니다: {sorted(unpainted)}")
    outside = [(n, at) for n, at in [("rescue", d["rescue"]), *[(f"starts {i + 1}번째", s) for i, s in enumerate(d["starts"])],
                                     *[(f"gates {i + 1}번째", s) for i, s in enumerate(d["gates"])],
                                     *[(f"상점 {i['key']}", i["at"]) for i in d["shop"]["items"]], ("shop.lobby", d["shop"]["lobby"]),
                                     ("shop.revive", d["shop"]["revive"]), *[(f"shop.desks {i + 1}번째", s) for i, s in enumerate(d["shop"]["desks"])],
                                     *[(f"소굴 {x['name']} {k}", x[k]) for x in d["dens"] for k in ("door", "outside", "inside", "exit", "nest")],
                                     *[(f"boxes {i + 1}번째", x["at"]) for i, x in enumerate(d["boxes"])],
                                     *[(f"props {i + 1}번째", x["at"]) for i, x in enumerate(d["props"])]]
               if not (2 <= at[0] < w - 2 and 2 <= at[1] < h - 2)]
    for name, at in outside:
        rep.no("자리", f"{name} {tuple(at)} 는 맵 끝에서 두 칸 안쪽이어야 합니다 (맵 {w}x{h}).", fatal=not (0 <= at[0] < w and 0 <= at[1] < h))
    x0, y0, x1, y1 = m["street"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        rep.no("지형", f"map.street {m['street']} 가 맵 {w}x{h} 를 벗어납니다.", fatal=True)
    if abs(d["rescue"][0] - cx) > (x1 - x0) * 0.2 or abs(d["rescue"][1] - cy) > (y1 - y0) * 0.2:
        rep.no("자리", f"구조 자리는 거리의 가운데({cx:.0f},{cy:.0f}) 가까이에 두세요. 흩어진 사람이 마지막에 가운데로 모입니다.")
    for g in d["gates"]:
        if min(g[0] - x0, x1 - 1 - g[0], g[1] - y0, y1 - 1 - g[1]) > 8:
            rep.no("자리", f"gates 의 {g} 는 거리의 가장자리에서 8칸 넘게 떨어졌습니다.")
    if len({(g[0] > cx, g[1] > cy) for g in d["gates"]}) < 4:
        rep.no("자리", "gates 가 네 방향에 고루 있지 않습니다. 한쪽으로 물러나 버티면 이깁니다.")
    for (i, a), (k, b) in itertools.combinations(enumerate(d["starts"], 1), 2):
        near = max(abs(a[0] - b[0]), abs(a[1] - b[1]))
        if near < 14:
            rep.no("자리", f"시작 자리 {i} 와 {k} 가 {near}칸밖에 안 떨어졌습니다. 14칸 넘게 흩어 놓으세요.")
    check_fresh(d, rep)
    rep.finish() if alone else rep.pause()


# -- 선택 항목

def friends(d):
    """사람이 움직이는 역할. 주인공, 거리에서 합류하는 동료, 상점에서 사는 동료."""
    sold = [r for item in d["shop"]["items"] for r in item["give"] if r not in (*ITEMS, "stipend", "bomb")]
    return list(dict.fromkeys(r for r in ("hero", *d["recruits"], *sold) if r in d["units"]))


def check_options(d, rep):
    """켠 선택 항목의 수와 짝을 본다. 자리와 난이도는 check_map 과 check_play 가 본다."""
    build, core = option(d, "build"), option(d, "core")
    for path, (lo, hi, why) in OPTION_RANGE.items():
        v = dig(d, path)
        if v is not None and not lo <= v <= hi:
            rep.no("선택 항목", f"{path} = {v} 는 {lo}~{hi} 를 벗어납니다. {why}.")
        whole = path.rpartition(".")[2] not in ("every", "build")
        if v is not None and whole and v != int(v):
            rep.no("선택 항목", f"{path} = {v} 는 정수로 적으세요.")
    if build:
        sold = any(build["builder"] in i["give"] for i in d["shop"]["items"])
        kit, worker = craft(d), d["units"].get(build["builder"])
        if worker not in CRAFT or build["builder"] not in d["stats"] or build["builder"] not in d["names"]:
            rep.no("선택 항목", f"build.builder = {build['builder']} 는 units·stats·names 에 있는 일꾼 역할이어야 합니다. Terran SCV 는 벙커와 감시탑을, Protoss Probe 는 포톤 캐논을 짓습니다."
                   + (" 드론은 지으면 사라지고 크립 위에만 지을 수 있어 거리에서 못 씁니다." if worker == "Zerg Drone" else ""), fatal=True)
        if not sold and build.get("free", 0) < 1:
            rep.no("선택 항목", "설계도를 주워도 지을 일꾼이 없습니다. build.free 를 1 이상으로 하거나 상점에서 일꾼을 파세요.")
        lost, plans = set(build["where"]) - {a["name"] for a in d["areas"]}, sum(build["where"].values())
        if lost or plans < 1:
            rep.no("선택 항목", f"build.where 에는 areas 의 이름마다 설계도의 수를 적습니다. 모르는 동네 {sorted(lost)}, 모두 {plans}개.", fatal=True)
        elif plans < d["players"]:
            rep.note(f"설계도가 {plans}개라 {d['players']}명이 다 못 가집니다. 누가 주울지 정하게 하려는 것이면 글에 적으세요. 원본은 여섯 명에 열다섯 개입니다.")
        if build["shelter"].get("limit") and not build["text"].get("shelter_full"):
            rep.no("선택 항목", "build.text.shelter_full 이 없습니다. 벙커를 더 못 지을 때 까닭을 알려야 합니다.")
        if unlock(d) and len(build.get("unlock", [])) != d["players"]:
            rep.no("선택 항목", f"build.unlock 은 사람 수({d['players']})만큼 적으세요. 사람마다 {unlock(d)} 하나가 있어야 {kit['shelter']} 버튼이 열립니다.", fatal=True)
        if not unlock(d):                                      # 포지가 장비 건물이라 포톤 캐논 버튼이 처음부터 열려 있다
            if "locked" not in build["text"] or build["builder"] in d["recruits"]:
                rep.no("선택 항목", f"{kit['unlock']} 가 장비 건물이라 {kit['shelter']} 버튼이 처음부터 열립니다. 설계도가 쓸모 있게 build.text.locked 를 적어 설계도를 줍기 전에는 일꾼을 안 팔고, 일꾼을 recruits 에서 빼세요.")
            if build["shelter"].get("limit"):
                rep.no("선택 항목", f"{kit['unlock']} 가 장비 건물이라 거둘 수 없어 build.shelter.limit 을 못 지킵니다. 지우세요.")
        if build.get("tower") and not kit["tower"]:
            rep.no("선택 항목", f"{worker} 가 조건 없이 지을 망루가 없습니다. build.tower 를 지우고 글에서도 빼세요. 바리케이드({kit['wall']})가 시야를 밝힙니다.")
        if not kit["enter"] and d["units"].get("barricade") != kit["wall"]:
            rep.no("선택 항목", f"{kit['shelter']} 은 {kit['wall']} 곁에만 지을 수 있습니다. barricade 역할을 {kit['wall']} 로 두세요.")
        if (build.get("tower") or {}).get("limit") and not build["text"].get("tower_full"):
            rep.no("선택 항목", "build.text.tower_full 이 없습니다. 감시탑이 넘쳐 헐릴 때 까닭을 알려야 합니다.")
        early = build.get("tower") and kit["tower"] and ("locked" not in build["text"] or build["builder"] in d["recruits"])      # 일꾼을 설계도보다 먼저 얻을 수 있는가
        if early and plain(build["tower"]["name"]) in plain(build["text"]["got"]):
            rep.no("선택 항목", f"build.text.got 에 {plain(build['tower']['name'])} 이 나옵니다. 감시탑은 엔지니어링 베이가 있어 설계도를 줍기 전에도 지을 수 있으니, 여기에는 벙커만 적으세요.")
        if kit["enter"] and (d["units"]["upgrader"] != "Terran Engineering Bay" or d["units"]["hero"] == "Infested Duran"):
            rep.no("선택 항목", f"{d['units']['hero']} 은 벙커에 못 탑니다. 벙커에는 테란 보병만 들어갑니다. 짓는 일꾼(build.builder 역할)을 Protoss Probe 로 바꿔 포톤 캐논을 짓게 하거나, "
                   "주인공을 바꾸거나, build 를 빼고 without.build 에 까닭을 적으세요.")
        for unit in {kit["shelter"], kit["tower"]} - {None}:
            if any(x["unit"] == unit for x in [*d["props"], *d["boxes"]]):
                rep.no("선택 항목", f"{unit} 을 props 나 boxes 에도 썼습니다. 직접 지은 것과 구별되지 않고 능력치도 하나뿐이니 그 건물을 다른 종류로 바꾸세요.")
    if core:
        if core["den"] not in [x["name"] for x in d["dens"]]:
            rep.no("선택 항목", f"options.core.den = {core['den']} 인 소굴이 없습니다. dens 의 name 을 그대로 적으세요: {', '.join(x['name'] for x in d['dens'])}", fatal=True)
        bad = set(core["guard"]["foes"]) - set(d["foes"])
        if bad or not core["guard"]["foes"]:
            rep.no("선택 항목", f"options.core.guard.foes 에는 foes 에 있는 적을 적으세요: {sorted(bad)}", fatal=True)
    dark = option(d, "eud_night")
    if dark:
        bad = [r for r in dark["units"] if r not in friends(d)]
        if bad:
            rep.no("선택 항목", f"options.eud_night.units 에는 주인공과 동료의 역할을 적으세요: {bad}. 쓸 수 있는 것: {', '.join(friends(d))}", fatal=True)
        if "hero" not in dark["units"] or len(set(dark["units"])) != len(dark["units"]):
            rep.no("선택 항목", "options.eud_night.units 에는 hero 를 꼭 적고, 같은 역할은 한 번만 적으세요.")
        if "EUD" not in dark["text"]["description"]:
            rep.no("선택 항목", "options.eud_night.text.description 에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다.")


    pick = option(d, "eud_gear")
    if pick:
        if not gear(d):
            rep.no("선택 항목", "options.eud_gear 에 weapon(공격)이나 vest(방어)를 적으세요. 주울 것이 없습니다.", fatal=True)
        there = {a["name"] for a in d["areas"]}
        for k in gear(d):
            lost = set(pick[k]["where"]) - there
            if lost:
                rep.no("선택 항목", f"options.eud_gear.{k}.where 에 없는 동네가 있습니다: {', '.join(sorted(lost))}. areas 의 이름을 그대로 적으세요.", fatal=True)
            if f"got_{k}" not in pick["text"]:
                rep.no("선택 항목", f"options.eud_gear.text.got_{k} 를 적으세요. 주운 사람이 무엇이 올랐는지 알아야 합니다.", fatal=True)
        if "EUD" not in pick["text"]["description"]:
            rep.no("선택 항목", "options.eud_gear.text.description 에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다.")


# -- 예시를 베꼈는가

def alike(a, b):
    """두 밑그림이 얼마나 같은 모양인지 0~1 로 잰다. 글자가 무엇인지는 보지 않고, 같은 데서 갈리는지만 본다."""
    n = len(a)
    ca, cb, both = collections.Counter(a), collections.Counter(b), collections.Counter(zip(a, b))
    entropy = lambda c: -sum(v / n * math.log(v / n) for v in c.values())
    ha, hb = entropy(ca), entropy(cb)
    if not ha or not hb:
        return 0.0
    return sum(v / n * math.log(v * n / (ca[x] * cb[y])) for (x, y), v in both.items()) / math.sqrt(ha * hb)


def turned(rows):
    """돌리고 뒤집은 여덟 모양."""
    for _ in range(4):
        rows = ["".join(r) for r in zip(*rows[::-1])]
        yield rows
        yield [r[::-1] for r in rows]


def check_fresh(d, rep):
    """예시를 조금 고친 것이면 거절한다. 예시는 보고 배우는 것이고, 맵은 매번 새로 설계한다."""
    here = os.path.join(os.path.dirname(os.path.realpath(__file__)), "examples")
    if os.path.dirname(d.get("_path", "")) == here:
        return
    say = lambda x: {t.strip() for _w, t in texts(x) if isinstance(t, str) and len(t) > 12}
    for name in sorted(os.listdir(here)):
        rows = os.path.join(here, name[:-5] + ".txt")
        if not name.endswith(".json") or not os.path.exists(rows):
            continue
        with open(os.path.join(here, name), encoding="utf-8") as f:
            other = json.load(f)
        with open(rows, encoding="utf-8") as f:
            land = [r.rstrip("\n") for r in f if r.strip() and not r.startswith(";")]
        other.setdefault("dens", [])
        if isinstance(other["map"].get("rooms"), str):
            with open(os.path.join(here, other["map"]["rooms"]), encoding="utf-8") as f:
                other["map"].update(json.load(f))
        land, mine = city.picture(other["map"], land), "".join(city.picture(d["map"], d["map"]["rows"]))
        near = max((alike(mine, "".join(t)) for t in turned(land) if len(t) == len(d["map"]["rows"]) and len(t[0]) == len(d["map"]["rows"][0])), default=0)
        same = len(say(d) & say(other))
        rep.note(f"예시 {name[:-5]} 와 견주면: 지형이 {100 * near:.0f}% 겹치고 같은 문장이 {same}개")
        if near > SAME_LAND:
            rep.no("예시", f"지형이 예시 {name[:-5]} 와 {100 * near:.0f}% 겹칩니다(돌리거나 뒤집은 것도 셉니다). 구도를 새로 그리세요.")
        if same > SAME_TEXT:
            rep.no("예시", f"예시 {name[:-5]} 와 똑같은 문장이 {same}개입니다. 컨셉에 맞춰 새로 쓰세요.")


# ------------------------------------------------------------------ 2. 유닛

def check_units(d, stats, rep=None):
    alone, rep, units = rep is None, rep or Report(), d["units"]
    everyone = [*units.items(), *[("boxes", b["unit"]) for b in d["boxes"]], *[("props", b["unit"]) for b in d["props"]]]
    everyone += [("상점 견본", sign(d, i)) for i in d["shop"]["items"]] + [("settings", x["unit"]) for x in d.get("settings", [])]
    for role, unit in everyone:
        if unit not in stats and units.get(unit) not in stats:
            rep.no("유닛", f"모르는 유닛입니다: {unit} ({role}). NOTES.md 의 유닛 표에 있는 이름을 그대로 적으세요.", fatal=True)
    rep.pause()
    for line in d.get("_followed", []):
        rep.note(line)
    walks = lambda s: not s["flyer"] and not s["staredit_group"] & 0x10
    made = {"hero", "shopper", *d["foes"], d["final_form"], *[k for i in d["shop"]["items"] for k in i["give"] if k not in ITEMS]}      # 트리거가 만드는 역할
    sees = [u for u in player_units(d) if u in stats and stats[u]["detector"]]
    for role, unit in units.items():
        s, gun = stats[unit], unit_facts.gun(unit)
        if role in made and unit_facts.limits(unit):
            rep.no("유닛", f"{role}: {unit} 은 {'. '.join(unit_facts.limits(unit))}.")
        elif role in ("hero", *d["foes"], d["final_form"]):
            if not walks(s) or not gun or unit_facts.pace(unit) == 0:
                rep.no("유닛", f"{role}: {unit} 은 걸어 다니며 지상을 때리는 유닛이 아닙니다. 조종 유닛과 적은 그래야 합니다.")
            elif unit == "Zerg Broodling":
                rep.no("유닛", f"{role}: 미리 놓은 브루들링은 저절로 죽습니다. 저글링을 쓰세요.")
            elif role in d["foes"] and s["permanent_cloak"] and not sees:
                rep.no("유닛", f"{role}: {unit} 은 눈에 안 보여 피할 수 없습니다. 탐지할 것을 더하면 쓸 수 있습니다: 감시탑(build.tower)을 켜거나 상점에서 Terran Science Vessel, Protoss Observer, Zerg Overlord 를 파세요.")
            elif role in d["biters"] and gun["range"] > 40:
                rep.no("유닛", f"{role}: {unit} 은 멀리서 때려 감염시키지 못합니다. 붙어서 때리는 유닛을 쓰세요.")
            elif role in d["foes"] and gun["damage"] >= 200:
                rep.no("유닛", f"{role}: {unit} 의 한 방({gun['damage']})에 조종 유닛이 죽습니다.")
            elif role in d["foes"] and unit in ("Zerg Drone", "Terran SCV", "Protoss Probe"):
                rep.note(f"주의: {role} 에 쓴 {unit} 은 일꾼이라 때려도 쫓아오지 않고 도망갈 수 있고, 바로 곁에 와야 싸웁니다. 저글링 쪽이 낫습니다.")
        elif role in d["recruits"] and not walks(s):
            rep.no("유닛", f"{role}: 동료는 걸어 다니는 유닛이어야 합니다 ({unit}).")
        elif role in (*ITEMS, *GEAR) and unit not in ITEM_COLOR:
            rep.no("유닛", f"{role}: {unit} 은 줍는 물건으로 쓸 수 없습니다. 쓸 수 있는 것: {', '.join(ITEM_COLOR)}")
    for role in sorted({"hero", *d["foes"], d["final_form"], *d["recruits"]} & set(units)):       # 모의가 잘 못 재는 것. 막지 않고 알려 준다
        unit = units[role]
        why = [unit_facts.rough(unit)] * bool(unit_facts.rough(unit)) + ["숨는 적입니다. 탐지할 것이 있는지 보세요"] * (role in d["foes"] and (stats[unit]["permanent_cloak"] or unit == "Zerg Lurker"))
        if role == "hero" and unit == "Infested Duran":
            why.append("방어는 저그 갑피라 엔지니어링 베이의 방어 단추가 안 듣습니다")
        if why:
            rep.note(f"게임에서 확인하세요: {role} 에 쓴 {unit}. {'. '.join(why)}.")
    if d.get("_weapon"):                                      # 보병 맵의 메딕·탱크는 늘 그랬으니 보병이 아닌 주인공일 때만 알린다
        other = [f"{r}({units[r]})" for r in d["recruits"] if r in units and (g := unit_facts.gun(units[r])) and stats[g["owner"]]["ground_dmg_upgrade"] != d["_weapon"]]
        if other:
            rep.note(f"동료 {', '.join(other)} 은 주인공과 계열이 달라 공격 단계가 안 오릅니다. 혼자가 어려우면 {units['hero']} 과 같은 계열로 바꾸세요.")
    shopper = units["shopper"]
    why = (["날아다녀 상점을 벗어납니다"] * stats[shopper]["flyer"] or ["움직이지 못합니다"] * (not walks(stats[shopper]) or not unit_facts.pace(shopper))
           or ["저 혼자 돌아다녀 비콘을 제멋대로 밟습니다"] * any(w in shopper for w in unit_facts.STRAY) or ["몸집이 커서 대기실에 여럿이 못 섭니다"] * (stats[shopper]["place_w"] > 1))
    if why:
        rep.no("유닛", f"shopper: {shopper} 은 {why[0]}. 비콘까지 걸어가 가만히 서는 유닛을 쓰세요 (예: Terran Civilian, Protoss High Templar).")
    if "barricade" in units:
        walls = {x["wall"]: who for who, x in CRAFT.items()}
        if units["barricade"] not in walls:
            rep.no("유닛", f"barricade: {units['barricade']} 은 일꾼이 조건 없이 짓는 건물이 아닙니다. " + ", ".join(f"{who} 는 {wall}" for wall, who in walls.items()) + " 를 짓습니다.")
    if not stats[units["rescue"]]["flyer"]:
        rep.no("유닛", "rescue 는 땅의 적이 때리지 못하는 공중 유닛이어야 합니다.")
    arm = unit_facts.gun(units["hero"])
    if arm and stats[arm["owner"]]["ground_dmg_upgrade"] not in bay(d)["weapon"] or units["upgrader"] not in BAYS:
        rep.no("유닛", f"hero: {units['hero']} 의 공격을 올려 줄 건물이 없어 장비 버튼이 쓸모없습니다. 공격 업그레이드가 있는 유닛을 쓰세요(일꾼과 스캐럽을 쏘는 리버는 안 됩니다).")
    both = [u for u, n in collections.Counter(units.values()).items() if n > 1]
    if both:
        rep.no("유닛", f"두 역할이 같은 유닛을 씁니다: {both}")
    check_option_units(d, stats, rep)
    clash = set(units.values()) & {BEACON, GHOST, "Map Revealer", "Start Location"}
    if clash:
        rep.no("유닛", f"골격이 다른 데 쓰는 유닛입니다: {sorted(clash)}")
    scenery = {b["unit"] for b in [*d["boxes"], *d["props"]]} & set(units.values())
    if scenery:
        rep.no("유닛", f"상자·건물과 역할이 같은 유닛을 씁니다: {sorted(scenery)}. boxes 나 props 의 그 건물을 다른 종류로 바꾸세요")
    for b in {b["unit"] for b in d["boxes"]} & {b["unit"] for b in d["props"]}:
        rep.no("유닛", f"{b} 를 boxes 와 props 에 함께 썼습니다. 부서지는 것과 안 부서지는 것이 똑같이 보입니다.")
    try:
        allot(d, stats)                  # 변수 칸이 모자라면 여기서 안다
    except SystemExit as e:
        rep.no("유닛", str(e))
    rep.finish() if alone else rep.pause()


def check_option_units(d, stats, rep):
    build, core, dark = option(d, "build"), option(d, "core"), option(d, "eud_night")
    taken = {*d["units"].values(), *[x["unit"] for x in [*d["boxes"], *d["props"], *d["extra_units"]]], *[sign(d, i) for i in d["shop"]["items"]]}
    for unit, name, _st, _made in option_units(d):
        if unit not in stats:
            rep.no("선택 항목", f"모르는 유닛입니다: {unit} ({name}).", fatal=True)
        elif unit in taken:
            rep.no("선택 항목", f"{unit}({plain(name)}) 은 이미 다른 데 쓰는 유닛입니다. 다른 유닛을 고르세요.")
    rep.pause()
    if d.get("bomb") and (d["bomb"]["unit"] not in (*ITEM_COLOR, "Flag") or not stats.get(d["bomb"]["unit"], {}).get("staredit_avail", 2) & 2):
        rep.no("유닛", f"bomb.unit: {d['bomb']['unit']} 은 폭탄으로 못 씁니다. 살 때 트리거로 만드니 만들 수 있는 물건을 쓰세요: {', '.join(u for u in (*ITEM_COLOR, "Flag") if stats.get(u, {}).get('staredit_avail', 0) & 2)}")
    if build and build["item"]["unit"] not in ITEM_COLOR:
        rep.no("선택 항목", f"build.item: {build['item']['unit']} 은 줍는 물건으로 쓸 수 없습니다. 쓸 수 있는 것: {', '.join(ITEM_COLOR)}")
    if core:
        s = stats[core["unit"]]
        if (s["staredit_group"] & 0x12) != 0x10 or not s["staredit_avail"] & 2 or s["ground_damage"] or s["flyer"] or s["invincible"] or core["unit"] in NO_CORE:
            rep.no("선택 항목", f"options.core.unit: {core['unit']} 은 핵으로 못 씁니다. 쏘지 않고 애벌레가 안 나오는 저그·프로토스 건물을 쓰세요 "
                   "(예: Overmind Cocoon, Zerg Cerebrate, Stasis Cell/Prison). 테란 건물은 불이 붙어 저절로 부서집니다.")
        need = math.ceil(shooter(stats[d["units"]["hero"]], stats)["ground_range"] / 32) + 2
        if core["reach"] < need:
            rep.no("선택 항목", f"options.core.reach = {core['reach']} 이면 지키는 적이 안 나오는 데서 핵을 쏩니다. 주인공 사거리에 맞춰 {need} 이상으로 하세요.")


    if dark:
        day, night = {r: stats[d["units"][r]]["sight"] for r in friends(d)}, dark["sight"]
        far = max((math.ceil(shooter(stats[d["units"][r]], stats)["ground_range"] / 32), d["names"][r]) for r in d["foes"])
        if night < far[0]:
            rep.no("선택 항목", f"options.eud_night.sight = {night} 이면 {plain(far[1])}(사거리 {far[0]}타일)이 안 보이는 데서 쏩니다. {far[0]} 이상으로 하세요.")
        if night > day["hero"] - 2:
            rep.no("선택 항목", f"options.eud_night.sight = {night} 는 주인공의 낮 시야({day['hero']}타일)보다 2 이상 짧아야 밤이 어두워진 줄 압니다.")
        same = [r for r in dark["units"] if day[r] <= night]
        if same:
            rep.no("선택 항목", f"options.eud_night.units 의 {', '.join(same)} 은 원래 시야가 {night}타일 이하라 줄지 않습니다. 빼세요.")
        if not [r for r in day if r not in dark["units"] and day[r] >= night + BRIGHT] and not (build and build.get("tower")):
            rep.no("선택 항목", f"밤에 앞을 봐 줄 동료가 없습니다. 낮 시야가 {night + BRIGHT}타일 이상인 동료 하나를 options.eud_night.units 에서 빼거나 감시탑(build.tower)을 켜세요. "
                   "누구를 데리고 밤에 나갈지 고르게 하려는 것입니다.")


def shooter(unit, stats):
    """쏘는 유닛. 골리앗과 탱크는 포탑이 쏜다."""
    return unit if unit["ground_damage"] else next((x for x in stats.values() if x.get("id") == unit["subunit1"]), unit)


RAW = {}


def raw_stats(c):
    RAW.update(json.loads(c.run("unit-stats", c.install, "--json")))


def check_sounds(d, c, rep):
    """설치본에 없는 소리는 게임에서 조용히 넘어간다."""
    for path in {v[0] for v in d["sounds"].values()}:
        try:
            c.run("has-asset", c.install, path)
        except scmap.CliError:
            rep.no("소리", f"스타에 없는 소리입니다: {path}. FORMAT.md 의 소리 표에서 고르세요.")


# ------------------------------------------------------------------ 3. 길과 자리

class Ground:
    """걸을 수 있는 자리. 타일마다 8픽셀 눈금 16칸이 다 비어야 걷는 칸으로 친다."""

    def __init__(self, d, b):
        self.w, self.h = d["map"]["size"]
        self.mini = grid = scmap.walk_grid(b.c, d["map"]["tileset"], 0, 0, self.w, self.h)
        self.land = [[all(grid[4 * y + j][4 * x + i] for j in range(4) for i in range(4)) for x in range(self.w)] for y in range(self.h)]
        self.flat = [[bool((p := b.c._prop_at(x, y)) and p[2]) for x in range(self.w)] for y in range(self.h)]
        self.open = [row[:] for row in self.land]
        build, core = option(d, "build"), option(d, "core")
        more = [{"unit": unlock(d), "at": at} for at in build["unlock"]] if unlock(d) else []
        more += [{"unit": bay(d)["lab"], "at": at} for at in labs(d)] + [{"unit": PYLON, "at": at} for at in power(d)]
        more += [core] if core else []
        for x in [*d["boxes"], *d["props"], *more, *[{"unit": d["units"]["upgrader"], "at": at} for at in d["shop"]["desks"]]]:
            s = b.stats[x["unit"]]
            for xx, yy in scmap.footprint_cells(*x["at"], s["place_w"], s["place_h"]):
                if 0 <= xx < self.w and 0 <= yy < self.h:
                    self.open[yy][xx] = False

    def roomy(self, x, y):
        """물건은 (x-1, y-1) 부터 2x2 라 네 칸이 다 평평해야 하고, 맵 끝에는 못 놓는다."""
        return 2 <= x < self.w - 2 and 2 <= y < self.h - 2 and all(self.flat[y + j][x + i] for j in (-1, 0) for i in (-1, 0))

    def far(self, at):
        """at 에서 걸어서 몇 칸인지. 못 가는 칸은 빠진다."""
        start = tuple(at)
        if not self.open[start[1]][start[0]]:
            return {}
        dist, queue = {start: 0}, collections.deque([start])
        while queue:
            x, y = queue.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q = (x + dx, y + dy)
                if 0 <= q[0] < self.w and 0 <= q[1] < self.h and q not in dist and self.open[q[1]][q[0]]:
                    dist[q] = dist[(x, y)] + 1
                    queue.append(q)
        return dist


def fixed_spots(d):
    """(이름, 자리, 반지름) — 물자나 장식이 덮으면 안 되는 곳."""
    out = [("시작 자리", s, 3) for s in d["starts"]] + [("구조 자리", d["rescue"], 4)] + [("gate", g, 3) for g in d["gates"]]
    out += [("상점", d["shop"]["lobby"], 4), ("부활", d["shop"]["revive"], 3)] + [("상점", i["at"], 3) for i in d["shop"]["items"]]
    out += [("책상", s, 3) for s in d["shop"]["desks"]]
    for den in d["dens"]:
        out += [("소굴", den[k], 3) for k in ("door", "exit", "inside", "outside", "nest")]
    out += [("사이언스 퍼실리티", s, 3) for s in labs(d)]
    out += [("파일런", at, 2) for at in power(d)]
    if unlock(d):
        out += [("배럭", at, 3) for at in option(d, "build")["unlock"]]
    if option(d, "core"):
        out += [("핵", option(d, "core")["at"], 4), ("핵을 지키는 적", option(d, "core")["guard"]["at"], 2)]
    out += [("문", at, 2) for _unit, at in city.doors(d)]
    return out + [("상자", b["at"], 3) for b in d["boxes"]] + [("건물", b["at"], 2 if b.get("_small") else 3) for b in d["props"]]


def keep_clear(d, plan):
    spots = [(at, r) for _n, at, r in fixed_spots(d)] + [(at, 1) for _r, at in plan]
    return {(x, y) for at, r in spots for x in range(at[0] - r, at[0] + r + 1) for y in range(at[1] - r, at[1] + r + 1)}


def walls(d, base):
    """밑그림에서 못 가는 덩어리마다 (칸 수, 가로, 세로)."""
    rows, x0, y0, x1, y1 = d["map"]["rows"], *d["map"]["street"]
    cells = [(i, r) for r in range(y0 // 2, y1 // 2) for i in range(x0 // 2, x1 // 2)]
    shut = {p for p in cells if not any((2 * p[0] + a, 2 * p[1] + b) in base for a in (0, 1) for b in (0, 1))}
    count, closed = collections.Counter(rows[r][i] for i, r in cells), collections.Counter(rows[r][i] for i, r in shut)
    floor = {ch for ch in count if closed[ch] * 2 < count[ch]}             # 대개 걸을 수 있는 글자는 바닥이다
    solid = {(i, r) for i, r in shut if rows[r][i] not in floor}
    out = []
    while solid:
        todo, lump = [solid.pop()], []
        while todo:
            x, y = todo.pop()
            lump.append((x, y))
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q in solid:
                    solid.remove(q)
                    todo.append(q)
        xs, ys = [p[0] for p in lump], [p[1] for p in lump]
        out.append((len(lump), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1))
    return out


def road_widths(g, home, goals, street=None, top=ROAD_GOOD + 1):
    """home 에서 goals 까지 가장 넓은 길의 너비(타일)와 그 길에서 가장 좁은 자리.

    k x k 네모가 지나갈 수 있으면 너비가 k 다. 여러 길이 있으면 넓은 쪽으로 친다.
    """
    size = [[0] * (g.w + 1) for _ in range(g.h + 1)]          # 왼쪽 위가 (x, y) 인 가장 큰 빈 네모
    for y in range(g.h - 1, -1, -1):
        for x in range(g.w - 1, -1, -1):
            if g.open[y][x]:
                size[y][x] = 1 + min(size[y + 1][x], size[y][x + 1], size[y + 1][x + 1])
    def around(at, k):
        """at 을 덮거나 바로 곁(3칸)에 있는 k x k 네모들."""
        return [(x, y) for y in range(max(0, at[1] - k - 2), min(g.h, at[1] + 4)) for x in range(max(0, at[0] - k - 2), min(g.w, at[0] + 4))
                if size[y][x] >= k]
    def flood(at, k):
        prev = {p: None for p in around(at, k)}
        queue = collections.deque(prev)
        while queue:
            x, y = queue.popleft()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q not in prev and 0 <= q[0] < g.w and 0 <= q[1] < g.h and size[q[1]][q[0]] >= k:
                    prev[q] = (x, y)
                    queue.append(q)
        return prev
    floods = {k: flood(home, k) for k in range(1, top + 1)}
    out = {}
    for name, at in goals:
        for k in range(top, 0, -1):
            q = next((p for p in around(at, k) if p in floods[k]), None)
            if not q:
                continue
            wide = flood(at, k + 1) if k < top else {}
            spot = q
            while q and any((q[0] - i, q[1] - j) in wide for i in (0, 1) for j in (0, 1)):   # 더 넓은 데가 끝나는 자리까지 간다
                spot = q = floods[k][q]
            spot = spot or home
            x0, y0, x1, y1 = street or (0, 0, g.w, g.h)
            edge = lambda p: not name.startswith("gate") or min(p[0] + 1 - x0, x1 - 2 - p[0], p[1] + 1 - y0, y1 - 2 - p[1]) <= 8
            better = min((p for p in floods[ROAD_MIN] if x0 <= p[0] < x1 and y0 <= p[1] < y1 and edge(p)), key=lambda p: abs(p[0] + 1 - at[0]) + abs(p[1] + 1 - at[1]), default=None)
            out[name] = (k, (spot[0] + k // 2, spot[1] + k // 2), better and (better[0] + 1, better[1] + 1))
            break
    return out


def price_spots(d):
    """값을 보여 주는 미네랄의 (자리, 값). 비콘 바로 아래다."""
    return [((x, y + 1), cost) for (x, y), cost in [*[(i["at"], i["cost"]) for i in d["shop"]["items"]], (d["shop"]["revive"], d["revive"]["cost"])]]


def check_spots(d, b, rep):
    """건물과 비콘이 적어 둔 자리에 그대로 놓이는지 본다. 못 놓으면 가까운 빈 자리를 알려 준다."""
    u = d["units"]
    todo = [("장비 건물", u["upgrader"], at) for at in d["shop"]["desks"]] + [("shop.labs", bay(d)["lab"], at) for at in labs(d)]
    todo += [("구조 비콘", BEACON, d["rescue"]), ("부활 비콘", BEACON, d["shop"]["revive"])] + [(f"상점 {i['key']}", BEACON, i["at"]) for i in d["shop"]["items"]]
    todo += [(f"값 {cost}", PRICE, at) for at, cost in price_spots(d)]
    todo += [(f"소굴 {x['name']} {k}", BEACON, x[k]) for x in d["dens"] for k in ("door", "exit")]
    todo += [(f"{k} {i}번째", x["unit"], x["at"]) for k in ("boxes", "props") for i, x in enumerate(d[k], 1)]
    todo += [("extra_units", u.get(x["unit"], x["unit"]), x["at"]) for x in d["extra_units"]]
    todo += [(f"문 {i}번째", unit, at) for i, (unit, at) in enumerate(city.doors(d), 1)]
    if unlock(d):
        todo += [("build.unlock", unlock(d), at) for at in option(d, "build")["unlock"]]
    if option(d, "core"):
        todo += [("options.core", option(d, "core")["unit"], option(d, "core")["at"])]
    taken = {}
    for what, unit, at in todo:
        near = b.c.nearest_legal(unit, *at, b.w, b.h)
        if near != tuple(at):
            rep.no("자리", f"{what}: {unit} 을 {tuple(at)} 에 놓을 수 없습니다. 가까운 빈 자리는 {near} 입니다.")
            continue
        s = b.stats[unit]
        for cell in scmap.footprint_cells(*at, max(1, s["place_w"]), max(1, s["place_h"])):
            if cell in taken:
                rep.no("자리", f"{what} {tuple(at)} 가 {taken[cell]} 과 겹칩니다.")
                break
            taken[cell] = f"{what} {tuple(at)}"
    if u["upgrader"] == "Protoss Forge":
        d["_power"] = power_spots(d, b, taken, rep)


PSI = (8, 8, 7, 6, 3)           # 파일런의 힘이 닿는 가로 칸 수. 세로로 몇 칸 떨어졌는지마다 (OpenBW 의 is_in_psionic_matrix_range)


def power_spots(d, b, taken, rep):
    """포지마다 켜 줄 파일런의 자리. 책상 곁에서 비어 있고 상점의 비콘과 대기실을 안 막는 가장 가까운 데다."""
    full, out, x0, y0, x1, y1 = set(taken), [], *d["map"]["street"]
    for (x, y), r in [(d["shop"]["lobby"], 3), (d["shop"]["revive"], 3), *[(i["at"], 3) for i in d["shop"]["items"]]]:
        full |= {(x + i, y + j) for i in range(-r, r + 1) for j in range(-r, r + 1)}
    for n, (x, y) in enumerate(d["shop"]["desks"], 1):
        near = sorted(((x + i, y + j) for j in range(-3, 4) for i in range(-6, 7) if abs(i) < PSI[abs(j)] - 1), key=lambda p: (abs(p[0] - x) + 2 * abs(p[1] - y), p))
        spot = next((p for p in near if not set(scmap.footprint_cells(*p, 2, 2)) & full and not (x0 <= p[0] < x1 and y0 <= p[1] < y1)
                     and b.c.nearest_legal(PYLON, *p, b.w, b.h) == p), None)
        if spot is None:
            rep.no("자리", f"{n}번째 장비 건물 {(x, y)} 을 켤 파일런을 둘 데가 없습니다. 곁에 2x2 빈 땅이 있게 shop.desks 를 옮기세요.")
            continue
        out.append(spot)
        full |= set(scmap.footprint_cells(*spot, 2, 2))
    return out


def locked_rooms(d, g):
    """문을 하나도 부수지 않고는 못 들어가는 방의 번호. 방이 방으로 이어진 집도 있어 문이 아니라 길로 본다."""
    rooms = d["map"].get("rooms", [])
    gate = {(i, j) for r in rooms for o in r.get("doors", []) if city.closed(o) for x, y, w, h in [city.door_cells(r, o)] for i in range(x, x + w) for j in range(y, y + h)}
    seen, todo = set(), [tuple(s) for s in d["starts"]]
    while todo:
        x, y = todo.pop()
        if (x, y) in seen or (x, y) in gate or not (0 <= x < g.w and 0 <= y < g.h) or not g.open[y][x]:
            continue
        seen.add((x, y))
        todo += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return {n for n, r in enumerate(rooms) if not city.inside(r) & seen}


def check_rooms(d, g, base, rep):
    """방에 다 들어갈 수 있는가, 설계가 map.city 에 적은 대로 그려졌는가. 얼마가 알맞은지는 여기서 정하지 않는다."""
    x0, y0, x1, y1 = d["map"]["street"]
    rooms, city_ = [r for r in d["map"]["rooms"] if x0 <= r["box"][0] < x1 and y0 <= r["box"][1] < y1], d["map"]["city"]
    shut = [f"{r.get('name', '방')} {tuple(r['box'][:2])}" for r in rooms if not city.inside(r) & set(base)]
    size, wide = {}, set()
    for y in range(y0, y1):
        for x in range(x0, x1):
            if (x, y) in base:
                size[x, y] = 1 + min(size.get((x - 1, y), 0), size.get((x, y - 1), 0), size.get((x - 1, y - 1), 0))
                if size[x, y] >= YARD:
                    wide |= {(x - i, y - j) for i in range(YARD) for j in range(YARD)}
    share = len(wide) / max(1, sum(x0 <= x < x1 and y0 <= y < y1 for x, y in base))
    shut_in = locked_rooms(d, g)
    locked = sum(n in shut_in for n, r in enumerate(d["map"]["rooms"]) if r in rooms)
    rep.note(f"방: {len(rooms)}개, 문을 부숴야 들어가는 방 {locked}개({100 * locked / max(1, len(rooms)):.0f}%), {YARD}x{YARD} 넘게 트인 땅이 거리의 {100 * share:.0f}% "
             f"(방 하나에 거리 {(x1 - x0) * (y1 - y0) / max(1, len(rooms)):.0f}칸. 방이 많은 남의 맵 셋은 230칸쯤에 하나, 트인 땅 4~5%)")
    if shut:
        rep.no("방", f"들어갈 수 없는 방이 있습니다: {', '.join(shut[:6])}{' 등' if len(shut) > 6 else ''}. 문을 내거나, 문 앞을 막은 벽을 치우세요.")
    if len(rooms) < city_["rooms"]:
        rep.no("방", f"거리에 방이 {len(rooms)}개입니다. 설계(map.city.rooms)는 {city_['rooms']}개를 바랐습니다. 빈 땅에 더 그리거나 바라는 수를 고치세요.")
    if share > city_["open"]:
        rep.no("방", f"{YARD}x{YARD}칸 넘게 트인 땅이 거리의 {100 * share:.0f}% 입니다. 설계(map.city.open)는 {100 * city_['open']:.0f}% 까지였습니다. 넓은 데에 방이나 담, 나무를 놓거나, 일부러 넓힌 터면 그 값을 올리세요.")
    if abs(locked / max(1, len(rooms)) - city_["locked"]) > 0.15:
        rep.no("방", f"문을 부숴야 들어가는 방이 {100 * locked / max(1, len(rooms)):.0f}% 입니다. 설계(map.city.locked)는 {100 * city_['locked']:.0f}% 를 바랐습니다. 문에 open 을 붙이거나 떼세요.")


def check_map(d, b, rep=None):
    """지형과 자리를 재고 물자 놓을 자리를 정한다. 어긋난 것은 모아 두고 끝까지 간다."""
    alone, rep = rep is None, rep or Report()
    check_spots(d, b, rep)
    g = Ground(d, b)
    x0, y0, x1, y1 = d["map"]["street"]
    base = g.far(d["starts"][0])
    if len(base) < 200:                                       # 첫 자리가 막혔으면 가장 넓은 땅을 기준으로 삼는다
        rep.no("길", f"첫 시작 자리 {tuple(d['starts'][0])} 가 막힌 땅이거나 좁은 데 갇혔습니다.")
        base = max((g.far(p) for p in [*d["starts"], *d["gates"], d["rescue"]]), key=len)
        if len(base) < 200:
            rep.no("길", "걸을 수 있는 거리를 찾지 못했습니다. sketch.py look 으로 지형을 보세요.", fatal=True)
            rep.pause()
    goals = [*[(f"시작 자리 {i + 1}", s) for i, s in enumerate(d["starts"])], ("구조 자리", d["rescue"]),
             *[(f"gate {i + 1}", s) for i, s in enumerate(d["gates"])],
             *[(f"소굴 {x['name']} {k}", x[k]) for x in d["dens"] for k in ("door", "outside")]]
    lost = [f"{name} {tuple(at)}" for name, at in goals if tuple(at) not in base]
    if lost:
        rep.no("길", f"거리에서 걸어갈 수 없습니다: {', '.join(lost)}. 지형에 길을 내거나 자리를 옮기세요.")
    widths = road_widths(g, d["rescue"], [(n, at) for n, at in goals if n != "구조 자리" and tuple(at) in base], d["map"]["street"])
    if widths:
        thin = {n: v for n, v in widths.items() if v[0] < ROAD_MIN}
        k, spot, _to = min(widths.values())
        rep.note(f"길: 구조 자리로 가는 가장 넓은 길에서 제일 좁은 데가 {k}{'타일 이상' if k > ROAD_GOOD else '타일'}"
                 + (f" ({', '.join(n for n, v in widths.items() if v[0] == k)}, {spot} 근처)" if k <= ROAD_GOOD else ""))
        if thin:
            rep.no("길", f"길이나 다리가 {ROAD_MIN}타일보다 좁습니다: " + ", ".join(f"{n} 에서 가는 길이 {v[1]} 근처에서 {v[0]}타일(자리를 옮긴다면 {v[2]})" for n, v in thin.items())
                   + f". 떼와 동료가 끼니 {ROAD_GOOD}타일쯤으로 넓히세요(밑그림에서는 양쪽 가장자리가 먹는 만큼 더 넓게).")
    for i, x in enumerate(d["boxes"]):
        if not any((x["at"][0] + dx, x["at"][1] + dy) in base for dx in range(-4, 5) for dy in range(-3, 4)) and not any(
                den["box"][0] <= x["at"][0] < den["box"][2] and den["box"][1] <= x["at"][1] < den["box"][3] for den in d["dens"]):
            rep.no("길", f"boxes {i + 1}번째({x['unit']}, {tuple(x['at'])}) 곁에 갈 수 없습니다.")
    shop = g.far(d["shop"]["lobby"])
    lost = [f"{name} {tuple(at)}" for name, at in [("부활 비콘", d["shop"]["revive"]), *[(i["key"], i["at"]) for i in d["shop"]["items"]]] if tuple(at) not in shop]
    if lost:
        rep.no("상점", f"상점 대기실에서 걸어갈 수 없습니다: {', '.join(lost)}")
    lost = [i["key"] for i in d["shop"]["items"] if (i["at"][0], i["at"][1] - 2) not in shop]
    if lost:
        rep.no("상점", f"견본을 세울 자리(비콘 두 칸 위)가 막혔습니다: {', '.join(lost)}. 비콘을 옮기세요.")
    if set(shop) & set(base):
        rep.no("상점", "상점이 거리와 이어져 있습니다. 심부름꾼이 좀비를 만나지 않게 벽으로 떼어 놓으세요.")
    inside = {}
    for den in d["dens"]:
        room = g.far(den["inside"])
        inside[den["name"]] = room
        bx = den["box"]
        if tuple(den["exit"]) not in room or tuple(den["nest"]) not in room:
            rep.no("소굴", f"소굴 {den['name']} 안에서 나가는 비콘이나 적이 나오는 자리로 갈 수 없습니다.")
        if set(room) & set(base):
            rep.no("소굴", f"소굴 {den['name']} 이 거리와 이어져 있습니다. 입구 비콘으로만 드나들어야 합니다.")
        if bx[0] < x1 and bx[2] > x0 and bx[1] < y1 and bx[3] > y0:
            rep.no("소굴", f"소굴 {den['name']} 이 map.street 와 겹칩니다. 아침마다 그 안의 적까지 사라집니다.")
        for a, z in (("door", "outside"), ("exit", "inside")):
            if max(abs(den[a][0] - den[z][0]), abs(den[a][1] - den[z][1])) < 4:
                rep.no("소굴", f"소굴 {den['name']} 의 {a} 와 {z} 가 너무 가깝습니다. 옮기자마자 되돌아갑니다. 4칸 넘게 떼세요.")
    check_option_spots(d, g, base, shop, inside, rep)
    if not rep.bad:                                            # 자리가 다 맞아야 어디가 막힌 땅인지 안다
        try:
            stash(d, g)
        except Bad as why:
            rep.no("자리", str(why))
    # 빈터와 벽 모양
    best, corner, row = 0, None, [0] * (x1 - x0 + 1)
    solid = 0
    for y in range(y0, y1):
        new = [0] * (x1 - x0 + 1)
        for x in range(x0, x1):
            if (x, y) in base:
                new[x - x0 + 1] = 1 + min(row[x - x0 + 1], row[x - x0], new[x - x0])
                if new[x - x0 + 1] > best:
                    best, corner = new[x - x0 + 1], (x, y)
            else:
                solid += 1
        row = new
    share = 100 * solid / ((x1 - x0) * (y1 - y0))
    lumps = [w for w in walls(d, base) if w[0] >= 6]
    odd = sum(1 for n, w, h in lumps if n < w * h)
    rep.note(f"지형: 막힌 땅 {share:.0f}%, 가장 큰 빈터 {best}x{best}, 벽 덩어리 {len(lumps)}개(네모 아닌 것 {odd}개)")
    if best > OPEN_MAX:
        rep.no("지형", f"({corner[0] - best + 1},{corner[1] - best + 1}) 부터 {best}x{best} 타일이 텅 비어 있습니다. {OPEN_MAX}x{OPEN_MAX} 보다 큰 빈터에는 건물이나 벽을 넣으세요.")
    if not 20 <= share <= 65:
        rep.no("지형", f"거리에서 막힌 땅이 {share:.0f}% 입니다. 20~65% 여야 골목이 생기고 돌아다닐 데도 남습니다.")
    if d["map"].get("rooms"):
        check_rooms(d, g, base, rep)
    elif len(lumps) < 6 or len({(w, h) for _n, w, h in lumps}) < 5 or odd * 4 < len(lumps):
        rep.no("지형", f"벽 덩어리 {len(lumps)}개 가운데 네모가 아닌 것이 {odd}개입니다. 여섯 개 넘게, 크기도 다섯 가지 넘게, "
               "넷에 하나는 꺾인 모양으로 그리세요. 이어진 물은 통째로 한 덩이로 셉니다.")
    letters = collections.Counter(ch for r in d["map"]["rows"] for ch in r)
    if not d["map"].get("rooms") and sum(1 for n in letters.values() if n * 50 >= sum(letters.values())) < 4:
        rep.no("지형", "맵의 2% 를 넘는 바닥 종류가 네 가지보다 적습니다. 길·맨땅·물처럼 동네를 알아볼 바닥을 더 쓰세요.")
    # 물자 놓을 자리
    rng = random.Random(d["map"]["seed"])
    luck = {(x, y): rng.random() for y in range(g.h) for x in range(g.w)}     # 경계 타일이 조금 달라져도 나머지 자리는 그대로다
    busy = keep_clear(d, []) | b.sign_cells()
    plan, goods, lot = [], [], city.indoors(d)
    locked = locked_rooms(d, g)
    for a in d["areas"]:
        ax0, ay0, ax1, ay1 = a["box"]
        den = next((x for x in d["dens"] if x["box"][0] <= ax0 and ax1 <= x["box"][2] and x["box"][1] <= ay0 and ay1 <= x["box"][3]), None)
        reach = inside[den["name"]] if den else base
        cells = [(x, y) for x in range(max(0, ax0), min(g.w, ax1)) for y in range(max(0, ay0), min(g.h, ay1))
                 if (x, y) in reach and g.roomy(x, y) and (x, y) not in busy]
        cells.sort(key=luck.get)
        spots, mine = [], []
        lots, held = collections.defaultdict(list), collections.Counter()          # 방마다 빈 칸, 방마다 놓은 수
        for c in cells:
            lots[lot.get(c)].append(c)

        def take():
            """다음 자리. 다섯에 넷은 방 안에, 덜 놓인 방부터 고른다."""
            rooms = sorted((k for k in lots if k is not None), key=lambda k: (held[k], luck[lots[k][-1]] if lots[k] else 0))
            for k in [*rooms, None] if rooms and rng.random() < d["map"]["city"]["indoors"] else [None, *rooms]:
                while lots.get(k) and lots[k][-1] in busy:
                    lots[k].pop()
                if lots.get(k):
                    held[k] += 1
                    return lots[k].pop()
        wanted = {**a.get("items", {}), **{k: option(d, "eud_gear")[k]["where"][a["name"]] for k in gear(d) if option(d, "eud_gear")[k]["where"].get(a["name"])},
                  **({"module": n} if (n := (option(d, "build") or {"where": {}})["where"].get(a["name"])) else {}), **a.get("recruits", {}), **a.get("foes", {})}
        strange = [r for r in wanted if r not in d["units"]]
        if strange:
            rep.no("물자", f"areas 의 {a['name']} 에 모르는 역할이 있습니다: {', '.join(strange)}")
        if any(r in d["foes"] and n for r, n in wanted.items()) and not den:
            rep.no("물자", f"areas 의 {a['name']} 은 거리인데 적이 있습니다. 첫 낮은 안전해야 하니 적은 소굴에만 두세요.")
        turn = [r for r, n in wanted.items() if r not in strange for _ in range(n)]
        if lot:                                                 # 사람부터 세운다. 물건은 그 둘레를 비우고 놓는다
            turn.sort(key=lambda r: (r in ITEMS, r in (*GEAR, "module")))
        for role in turn:
            at = take()
            if at is None:
                break
            busy |= {(at[0] + dx, at[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if at not in lot or role not in (*ITEMS, *GEAR, "module") or not dx or not dy}      # 방 안의 물건끼리는 비스듬히 붙어도 된다
            spots.append(at)
            mine.append((role, at))
        want = sum(n for r, n in wanted.items() if r not in strange)
        if len(spots) < want:
            rep.no("물자", f"{a['name']} {tuple(a['box'])} 에 {want}개를 놓아야 하는데 {len(spots)}개까지만 들어갑니다. {want - len(spots)}개를 줄이거나 네모를 넓히세요.")
        plan += mine
        goods.append((a, den, mine))
    rng.shuffle(plan)                    # 빈자리만큼의 동료는 맵에 놓인 차례로 빠지니, 섞어 두어야 한 동네만 비지 않는다
    count = collections.Counter(r for r, _ in plan)
    helpers = sum(count[r] for r in d["recruits"])
    if helpers < 2 * d["players"]:
        rep.no("물자", f"도시에 있는 동료가 {helpers}명입니다. 사람마다 둘은 돌아가게 {2 * d['players']}명 넘게 두세요.")
    if min(count[k] for k in ITEMS) == 0:
        rep.no("물자", f"거리에 없는 물자가 있습니다: {[k for k in ITEMS if not count[k]]}")
    if len(plan) + len(stock(d)) + len(d["boxes"]) + len(d["props"]) + max(most(d, n["cap"], d["players"]) for n in d["nights"]) > 1400:
        rep.no("물자", "유닛이 1400개를 넘을 수 있습니다. 스타는 1700개까지라 여유가 있어야 떼가 나옵니다.")
    check_supply(d, count, rep)
    # 자리마다 조건이 같은가
    near, home = [], []
    for s in d["starts"]:
        dist = g.far(s)
        near.append(sum(1 for r, at in plan if r in ITEMS and dist.get(at, 999) <= 30))
        home.append(dist.get(tuple(d["rescue"]), 999))
    rep.note(f"시작 자리: 30칸 안 물자 {near}, 구조 자리까지 {home}칸")
    if min(near) < 5 or min(near) * 2.5 < max(near):
        rep.no("자리", f"시작 자리마다 가까운 물자가 {near} 로 차이가 큽니다. 적은 쪽 동네의 물자를 늘리세요 (적은 쪽이 많은 쪽의 40% 이상, 5개 이상).")
    if min(home) * 2.5 < max(home):
        rep.no("자리", f"구조 자리까지의 거리가 {home} 로 차이가 큽니다. 시작 자리를 옮기세요.")
    # 모의에 쓸 거리표: 동네마다 물자가 가장 많이 모인 칸을 대표로 삼는다.
    nodes = []
    for a, den, mine in goods:
        if mine:
            mid = [sum(p[1][i] for p in mine) / len(mine) for i in (0, 1)]
            at = min((p[1] for p in mine), key=lambda q: abs(q[0] - mid[0]) + abs(q[1] - mid[1]))
            nodes.append({"name": a["name"], "at": tuple(den["outside"]) if den else at, "den": den, "goods": collections.Counter(p[0] for p in mine),
                          "shut": len({lot[p[1]] for p in mine if lot.get(p[1]) in locked})})
    if not nodes:
        rep.no("물자", "areas 에 물자를 하나도 놓지 못했습니다.", fatal=True)
        rep.pause()
    for x in d["boxes"]:                                       # 부수면 나오는 것은 가까운 동네 몫으로 친다
        if x.get("drop") and not heavy(d, x):
            n = min(nodes, key=lambda q: abs(q["at"][0] - x["at"][0]) + abs(q["at"][1] - x["at"][1]))
            n.setdefault("boxed", collections.Counter()).update(x["drop"])
    spots = [*[n["at"] for n in nodes], *map(tuple, d["starts"]), tuple(d["rescue"])]
    d["_geo"] = {"nodes": nodes, "dist": [[t.get(q, 400) for q in spots] for t in map(g.far, spots)],
                 "gate": sum(base.values()) / len(base) * 0.6}
    option_nodes(d, rep)
    if alone:
        rep.finish()
    return plan, rep.notes


def den_at(d, at):
    """그 자리를 안에 둔 소굴. 없으면 None."""
    return next((x for x in d["dens"] if x["box"][0] <= at[0] < x["box"][2] and x["box"][1] <= at[1] < x["box"][3]), None)


def check_option_spots(d, g, base, shop, inside, rep):
    """설계도에는 갈 수 있고, 배럭에는 못 가고, 핵은 소굴 깊이 있어야 한다."""
    build, core = option(d, "build"), option(d, "core")
    x0, y0, x1, y1 = d["map"]["street"]
    for what, at in [*[("build.unlock", tuple(s)) for s in (build["unlock"] if unlock(d) else [])], *[("shop.labs", tuple(s)) for s in labs(d)]]:
        around = {(at[0] + dx, at[1] + dy) for dx in range(-3, 4) for dy in range(-3, 4)}
        if x0 <= at[0] < x1 and y0 <= at[1] < y1 or around & (set(base) | set(shop)) or any(around & set(room) for room in inside.values()):
            rep.no("자리", f"{what} {at} 는 거리·상점·소굴에서 닿지 않는 땅에 두세요. 좀비가 치거나 길을 막습니다.")
    if core:
        den = next(x for x in d["dens"] if x["name"] == core["den"])
        room, (x, y) = inside[den["name"]], core["at"]
        side = [room[p] for p in ((x + dx, y + dy) for dx in range(-3, 4) for dy in range(-3, 4)) if p in room]
        if den_at(d, core["at"]) is not den or den_at(d, core["guard"]["at"]) is not den or tuple(core["guard"]["at"]) not in room or len(side) < 8:
            rep.no("선택 항목", f"options.core 의 at 과 guard.at 은 소굴 {den['name']} 안에서 걸어갈 수 있는 자리여야 합니다.")
        elif min(side) < 10:
            rep.no("선택 항목", f"핵이 소굴에 들어가는 자리에서 {min(side)}칸입니다. 10칸 넘게 안쪽에 두세요.")
        bx = core_box(d)
        if bx[0] <= den["inside"][0] < bx[2] and bx[1] <= den["inside"][1] < bx[3]:
            rep.no("선택 항목", "소굴에 들어가는 자리가 options.core.reach 안입니다. 물자만 주우러 온 사람에게도 지키는 적이 나오니 핵을 더 안쪽에 두거나 reach 를 줄이세요.")


def option_nodes(d, rep):
    """모의에 쓸 자리: 설계도와 핵이 어느 동네에 있는지."""
    nodes, build, core = d["_geo"]["nodes"], option(d, "build"), option(d, "core")
    def node(at):
        den = den_at(d, at)
        same = [i for i, n in enumerate(nodes) if (n["den"] and n["den"]["name"]) == (den and den["name"])]
        return min(same, key=lambda i: 0 if den else abs(nodes[i]["at"][0] - at[0]) + abs(nodes[i]["at"][1] - at[1]), default=None)
    if build:
        d["_geo"]["plans"] = [i for i, n in enumerate(nodes) for _ in range(n["goods"]["module"])]
    if core:
        d["_geo"]["core"] = node(core["at"])
    if None in [*d["_geo"].get("plans", []), d["_geo"].get("core", 0)]:
        rep.no("선택 항목", "설계도나 핵이 있는 소굴에 물자가 없습니다. areas 에 그 소굴의 물자를 적으세요.", fatal=True)
        rep.pause()


def stock(d):
    """부순 상자에서 나올 물건을 모두 늘어놓은 것. 맵 구석의 창고에 미리 놓아 두었다가 상자가 부서지면 옮긴다."""
    n = collections.Counter()
    for box in d["boxes"]:
        n.update(box.get("drop", {}))
    return sorted(n.elements())


def heavy(d, box):
    """폭탄으로 여는 창고인가. 모의는 폭탄을 안 쓰니 여기 든 것은 못 얻는 것으로 친다."""
    return d["box_names"][box["unit"]][1] >= HEAVY


STASH_GAP = 4          # 창고는 사람이 걸어갈 수 있는 데서 이만큼(타일)은 떨어져야 한다. 줍는 로케이션이 2x2 다


def stash(d, g):
    """상자에서 나올 물건을 미리 놓아 둘 자리: [(역할, 칸)]. 걸을 수는 있어도 아무도 못 들어가는 땅에서 사람과 가장 먼 네모를 고른다.
    거리(map.street) 바깥에 자리가 있으면 바깥을 쓴다.

    길이 이어졌는지는 넉넉하게 본다. 8픽셀 눈금 하나만 이어져도 갈 수 있다고 친다. 상자의 둘레도 닿는 땅이라 곁에는 안 잡힌다.
    """
    goods = stock(d)
    if not goods:
        return []
    W, H, mini = g.w * 4, g.h * 4, g.mini
    todo = [(4 * x + i, 4 * y + j) for x, y in [*d["starts"], *d["gates"], d["rescue"], d["shop"]["lobby"], d["shop"]["revive"], *[i["at"] for i in d["shop"]["items"]],
            *[x[k] for x in d["dens"] for k in ("door", "outside", "inside", "exit", "nest")]] for i in range(4) for j in range(4)]
    seen = {p for p in todo if mini[p[1]][p[0]]}
    todo = list(seen)
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= q[0] < W and 0 <= q[1] < H and q not in seen and mini[q[1]][q[0]]:
                seen.add(q)
                todo.append(q)
    away = {(x // 4, y // 4): 0 for x, y in seen}                   # 닿는 칸에서 몇 칸 떨어졌는가
    queue = collections.deque(away)
    while queue:
        x, y = queue.popleft()
        for q in ((x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
            if 0 <= q[0] < g.w and 0 <= q[1] < g.h and q not in away:
                away[q] = away[x, y] + 1
                queue.append(q)
    busy = keep_clear(d, []) | {(x["at"][0] + i, x["at"][1] + j) for x in [*d["extra_units"], *d["locations"]] for i in range(-3, 4) for j in range(-3, 4)}
    x0, y0, x1, y1 = d["map"]["street"]
    out = lambda cells: not any(x0 <= x < x1 and y0 <= y < y1 for x, y in cells)
    ok = lambda x, y: g.open[y][x] and away[x, y] >= STASH_GAP and (x, y) not in busy
    free = {(x, y) for y in range(1, g.h - 2) for x in range(1, g.w - 1) if ok(x, y)}
    for cols in sorted(range(1, len(goods) + 1), key=lambda n: (abs(n - len(goods) ** 0.5), n)):          # 네모반듯한 것부터
        rows = -(-len(goods) // cols)
        spots = [(out(cells), min(away[p] for p in cells), -y, -x) for x, y in free
                 for cells in [[(x + i, y + j) for i in range(cols) for j in range(rows)]] if free.issuperset(cells)]
        if spots:
            _out, _far, y, x = max(spots)
            return [(role, (-x + n % cols, -y + n // cols)) for n, role in enumerate(goods)]
    raise Bad(f"상자에서 나올 물건 {len(goods)}개를 미리 놓아 둘 데가 없습니다. 거리·상점·소굴에서 {STASH_GAP}칸 넘게 떨어지고 아무도 못 들어가는 맨땅을 "
              f"한 군데({math.ceil(len(goods) ** 0.5)}x{math.ceil(len(goods) ** 0.5)}칸쯤) 그리세요. 맵 구석의 벽 속이 좋습니다.")


def check_triggers(d, stats, text):
    """게임이 아무 말 없이 무시하는 일이 트리거 글에 있으면 멈춘다. 컴파일도 모의도 통과하고 게임에서만 안 된다."""
    live = {f"Player {n}" for n in [*range(1, d["players"] + 1), 7, 8]}
    slot = lambda who: re.fullmatch(r"Player \d+", who) and who not in live
    bad = {f"{who} 의 Set Deaths 는 게임이 무시합니다. 변수는 P8 칸에 두세요" for who in re.findall(r'Set Deaths\("([^"]+)"', text) if slot(who)}
    for who, unit in re.findall(r'Create Unit(?: with Properties)?\("([^"]+)", "([^"]+)"', text):
        if slot(who):
            bad.add(f"{who} 로 {unit} 을 만들 수 없습니다. 컴퓨터로 만들어 넘기거나 미리 놓아 두고 옮기세요")
        if unit in stats and not stats[unit]["staredit_avail"] & 2:
            bad.add(f"{unit} 은 트리거로 못 만드는 유닛이라 게임에서 안 나옵니다. 다른 유닛을 쓰세요")
    if bad:
        raise Bad("트리거에 게임이 무시하는 일이 있습니다.\n" + "\n".join(f"- {x}" for x in sorted(bad)))


def check_supply(d, count, rep):
    """사람 수에 견줘 물자가 넉넉한지 셈으로 먼저 본다. 모의를 돌리기 전에 무엇이 모자랄지 안다."""
    people = d["players"]
    have = collections.Counter({k: count[k] for k in ("cash", "ammo", "food")})
    for b in d["boxes"]:
        if not heavy(d, b):
            have.update({k: n for k, n in b["drop"].items() if k in have})
    mean = {k: sum(d["pickups"][k]) / 4 for k in have}
    eat = total(d) / d["hunger"]
    price = next((i for i in d["shop"]["items"] if "food" in i["give"]), None)
    shares = {}
    for n in sorted({1, half(d), people}):
        each = {k: have[k] * mean[k] / n for k in have}
        shares[n] = (d["start"]["food"] + each["food"]) / eat
        rep.note(f"물자({'혼자' if n == 1 else f'{n}명이면 한 사람에'}): 돈 {d['start']['money'] + each['cash']:.0f}, 탄약 {d['start']['ammo'] + each['ammo']:.0f}, "
                 f"식량 {d['start']['food'] + each['food']:.0f} (먹을 양 {eat:.0f} 의 {100 * shares[n]:.0f}%)")
    if shares[people] < SUPPLY:
        more = math.ceil((SUPPLY * eat - shares[people] * eat) * people / mean["food"])
        rep.no("물자", f"{people}명이 나누면 식량이 먹을 양의 {100 * shares[people]:.0f}% 뿐입니다({100 * SUPPLY:.0f}% 넘게). 모두 다 주워도 굶습니다. "
               f"areas 의 food 를 모두 합쳐 {more}개쯤 늘리거나, hunger·start.food 를 키우세요."
               + (f" 상점 식량은 {price['cost']}원에 {price['give']['food']} 입니다." if price else ""))


def check_fit(d, b):
    """미리 놓은 유닛이 모두 설 수 있는가. 못 서면 게임이 시작하면서 "유닛을 놓을 수 없다" 는 글을 띄운다.

    OpenBW 의 place_completed_unit 과 find_unit_placement 를 따른다. 건물과 비콘은 자리를 보지 않으니 벽에 닿거나 겹쳐도 된다.
    걷는 유닛과 줍는 물건은 앞서 놓인 것과 겹치면 둘레의 빈 자리로 옮겨지고, 안 겹친 채 몸이 벽에 닿으면 못 선다.
    scripts/check_map.py 의 no_room 과 같은 규칙이다.
    """
    chk, rep = compare_maps.load(b.c.path), Report()
    grid, stats = scmap.walk_grid(b.c, d["map"]["tileset"], 0, 0, b.w, b.h), {v["id"]: v for v in b.stats.values()}
    stand = []
    for o in range(0, len(chk["UNIT"]), 36):
        x, y, unit = struct.unpack_from("<HHH", chk["UNIT"], o + 4)
        v = stats[unit]
        if v["name"] == "Start Location" or v["flyer"]:
            continue
        building, goods = v["flags"] & 1, v["flags"] & 1 << 11
        x0, y0, x1, y1 = x - v["body"][0], y - v["body"][1], x + v["body"][2], y + v["body"][3]
        if not building and not any(x0 <= a1 and x1 >= a0 and y0 <= b1 and y1 >= b0 and (not goods or solid) for a0, b0, a1, b1, solid in stand):
            if x0 < 0 or y0 < 0 or x1 >= b.w * 32 or y1 >= b.h * 32 - 32 or not all(grid[j][i] for j in range(y0 // 8, y1 // 8 + 1) for i in range(x0 // 8, x1 // 8 + 1)):
                rep.no("놓을 수 없는 유닛", f"{v['name']} ({x // 32},{y // 32}) 의 몸이 벽이나 맵 끝에 닿습니다. 한 칸 떼세요.")
        stand.append((x0, y0, x1, y1, building or goods))
    rep.finish()


def check_paths(d, b):
    """장식까지 놓은 뒤에도 갈 곳이 다 이어지는지 다시 본다."""
    g = Ground(d, b)
    base = g.far(d["starts"][0])
    rep = Report()
    cut = [tuple(at) for at in [*d["starts"], *d["gates"], d["rescue"], *[x["door"] for x in d["dens"]]] if tuple(at) not in base]
    x0, y0, x1, y1 = d["map"]["street"]
    cut += [f"{r.get('name', '방')} {tuple(r['box'][:2])}" for r in d["map"].get("rooms", []) if x0 <= r["box"][0] < x1 and y0 <= r["box"][1] < y1 and not city.inside(r) & set(base)]
    if cut:
        rep.no("길", f"장식이 길을 막았습니다: {cut}. map.seed 를 바꾸세요.")
    rep.finish()


# ------------------------------------------------------------------ 4. 한 판 모의

def real(d):
    """설계의 시계 초를 실제 초로 바꾼 사본. 걷는 속도와 쏘는 속도가 실제 초라 모의는 이것으로 한다."""
    d = {**d, **{k: copy.deepcopy(d[k]) for k in ("clock", "infection", "stipend", "revive", "nights", "_geo")}}
    c = d["clock"]
    c.update(total=total(d) * CLOCK, day=c["day"] * CLOCK, night=c["night"] * CLOCK)
    d["hunger"] *= CLOCK
    d["infection"]["time"] *= CLOCK
    d["infection"]["contact"] *= CLOCK
    d["stipend"]["every"] *= CLOCK
    d["revive"]["grace"] = d["revive"].get("grace", 0) * CLOCK
    for x in [*d["nights"], *[n["den"]["pack"] for n in {id(n["den"]): n for n in d["_geo"]["nodes"] if n["den"]}.values()]]:
        x["every"] *= CLOCK
    if d.get("options"):
        d["options"] = copy.deepcopy(d["options"])
        if option(d, "core"):
            option(d, "core")["guard"]["every"] *= CLOCK
    if option(d, "build"):
        d["build"] = copy.deepcopy(d["build"])
        d["build"]["shelter"]["build"] *= CLOCK
    return d


def beat(t, every):
    """t 초에 every 초 간격의 때가 왔는가 (간격이 정수가 아니어도 된다)."""
    return int(t / every) != int((t - 1) / every)


class Game:
    """동네 사이를 걷고, 줍고, 싸우고, 사는 것만 1초씩 흉내 낸다. 화면 조작은 skill 하나로 뭉뚱그린다."""

    def __init__(self, d, stats, people, seed, skill=1.0, stay=None, shop=True, helpers=True, fight=True, build=None, core=None, once=False, siege=450, only=None):
        self.d, self.s, self.rng = d, stats, random.Random(seed)
        self.skill, self.stay, self.buys, self.helpers, self.fight = skill, stay, shop, helpers, fight
        geo = d["_geo"]
        self.nodes = [{**n, "goods": collections.Counter(n["goods"]), "boxed": collections.Counter(n.get("boxed", {}))} for n in geo["nodes"]]
        self.dist, self.delay = geo["dist"], geo["gate"] / 3.2
        self.cost = {}
        for item in d["shop"]["items"]:
            for k, v in item["give"].items():
                self.cost.setdefault(k, (item["cost"], v, item.get("limit", 99), item["key"]))
        self.hold = {k: i["hold"] for i in d["shop"]["items"] for k in i["give"] if i.get("hold")}
        self.rescue_at = len(self.nodes) + d["players"]
        self.whole = self.lying()
        order = list(range(d["players"]))
        self.rng.shuffle(order)
        self.team = [self.person(len(self.nodes) + i) for i in order[:people]]
        self.dps = {r: self.power(u) for r, u in d["units"].items()}
        if d.get("_weapon"):                                  # 보병이 아닌 주인공이면 같은 계열의 동료만 공격 단계가 오른다. 보병 맵은 맞춰 둔 셈을 그대로 쓴다
            for r in self.dps:
                g = unit_facts.gun(d["units"][r])
                if not g or stats[g["owner"]]["ground_dmg_upgrade"] != d["_weapon"]:
                    self.dps[r] = (*self.dps[r][:4], 0, self.dps[r][5])
        dmg, hits, rate = self.dps["hero"][:3]
        self.knock = (d["map"].get("doors") or {"hp": 0})["hp"] / max(1, (dmg - 1) * hits * rate) + 2       # 문 하나 부수고 들어가는 초
        # eud_night: 사거리보다 짧아진 시야만큼 다가오는 적을 못 쏘는 초. 적이 제일 느릴 때(한 프레임 3.6픽셀)로 넉넉히 잡는다
        dark, self.blind = option(d, "eud_night"), {}
        # 시야가 안 준 동료가 곁에 있으면 앞을 봐 주니 그대로 쏜다
        self.eyes = {r for r in friends(d) if dark and r not in dark["units"] and stats[d["units"][r]]["sight"] >= dark["sight"] + BRIGHT}
        for r in dark["units"] if dark else ():
            unit = stats[d["units"][r]]
            lost = min(self.power(d["units"][r])[3] / 32, unit["sight"]) - dark["sight"]
            self.blind[r] = max(0, lost) * 32 / 3.6 / 23.8
        # 선택 항목. build: use 찾아서 쓴다, given 처음부터 벙커를 갖고 시작한다. core: hunt 준비해서 간다, rush 공격을 안 올리고 간다
        # once: 지뢰를 한 번 터지면 없어지는 것으로 센다. 끄면 상점 유닛은 모두 동료로 친다(뼈대의 모의가 이렇다)
        self.once, self.siege, self.aim, self.first, self.only = once, siege, 0, False, only       # only: 이 장비만 올린다
        self.bay = (option(d, "eud_gear") or {}).get("bay", True)
        self.build, self.core, self.night, self.dusk, self.broke = build and option(d, "build"), core, False, False, None
        self.walls = craft(d)["enter"]                        # 지은 것에 들어가 버티는가(벙커), 곁에 서서 함께 쏘는가(포톤 캐논)
        self.cannon = None if self.walls else self.power(craft(d)["shelter"])
        self.up = upgrades(d)["weapon"]
        self.walk = 2.6 * ((unit_facts.pace(d["units"]["hero"]) or 4) / 4 if d.get("_weapon") else 1)       # 1초에 몇 칸. 보병은 모두 같은 빠르기라 그대로다
        self.plans = list(geo.get("plans", ()))
        if build == "given":
            for p in self.team:
                p.update(plan=True, robot=1)
        if core:
            self.whole_heart = option(d, "core")["hp"]
            self.heart = self.whole_heart
            self.regen = 0.37 if stats[option(d, "core")["unit"]].get("regenerates_hp") else 0

    def lying(self):
        """거리에 아직 남은 물자."""
        return collections.Counter({k: sum(n["goods"][k] + n["boxed"][k] for n in self.nodes) for k in ("cash", "ammo", "food")})

    def person(self, home):
        st = self.d["start"]
        return {"at": home, "home": home, "road": 0, "money": st["money"], "ammo": st["ammo"], "food": st["food"],
                "hp": self.d["stats"]["hero"]["hp"], "pals": [], "foes": {}, "coming": [], "sick": 0, "bite": 0.0, "stipend": 0,
                "plan": False, "seek": False, "mines": 0, "robot": 0, "bunker": None, "inside": False, "raid": False, "gun": levels(self.d)[0], "armor": levels(self.d)[0], "desk": math.inf, "work": 0, "dead": 0, "lives": 0, "out": False, "bought": collections.Counter(), "why": None, "met": 0, "log": []}

    def fit(self, kind, foe):
        """피해 종류와 몸집. 진동형은 큰 적에게, 폭발형은 작은 적에게 덜 듣는다."""
        size = self.s[self.d["units"][foe]]["size"]
        return {1: (1, .5, .75, 1), 2: (1, 1, .5, .25)}.get(kind, (1, 1, 1, 1))[size]

    def power(self, unit):
        x = self.s[unit]
        if x["subunit1"] != 228 and not x["ground_damage"]:           # 골리앗·탱크는 포탑이 쏜다
            x = RAW.get(str(x["subunit1"]), x)
        if unit in unit_facts.AMMO:                                     # 리버는 스캐럽이 때린다
            g = unit_facts.gun(unit)
            return g["damage"], g["hits"], 23.8 / g["cooldown"], g["range"], g["bonus"], g["type"]
        return x["ground_damage"], max(1, x["ground_hits"]), 23.8 / max(1, x["ground_cooldown"]), x["ground_range"], x["ground_bonus"], x["ground_dmg_type"]

    def buy(self, p, what):
        if what not in self.cost or not self.buys:
            return False
        cost, n, limit, key = self.cost[what]
        builder = self.build and what == self.build["builder"]
        if p["money"] < cost or p["bought"][key] >= limit or sum(x[0] == what for x in p["pals"]) + (p["robot"] if builder else 0) >= self.hold.get(what, 99):
            return False
        p["money"] -= cost
        p["bought"][key] += 1
        p["work"] = 4 / self.skill
        if what in ("ammo", "food"):
            p[what] += n
        elif what == "cure":
            p["sick"] = 0
        elif what == "heal":
            p["hp"] = self.d["stats"]["hero"]["hp"]
        elif what == "stipend":
            p["stipend"] += 1
        elif self.once and self.d["units"][what] == "Spider Mine":
            p["mines"] += n
        else:
            p["pals"] += [[what, self.d["stats"].get(what, {"hp": 60})["hp"]] for _ in range(min(n, 2))]
        return True

    def choose(self, p, left):
        """지금 가장 아쉬운 것을 사거나 주우러 간다."""
        d, hp = self.d, self.d["stats"]["hero"]["hp"]
        if p["sick"] and self.buy(p, "cure") or p["hp"] < 0.35 * hp and self.buy(p, "heal"):
            return
        if p["food"] < 200 and self.buy(p, "food") or p["ammo"] < 30 and self.buy(p, "ammo"):
            return
        if self.buys and not p["sick"]:
            st = d["stipend"]
            pay = left / st["every"] * st["amount"]
            if p["stipend"] < st["max"] and p["stipend"] < 9 * self.skill ** 1.5 and pay > 1.6 * self.cost["stipend"][0] and self.buy(p, "stipend"):
                return
            desk = self.bay and left <= p["desk"]              # 앞의 것이 끝나야 다음 것을 누른다
            if desk and self.core == "hunt" and p["gun"] < min(levels(d)[1], p["armor"] + 3) and p["money"] >= d["upgrade"]["weapon"] + 300:
                p["money"] -= d["upgrade"]["weapon"]                     # 핵을 노리면 공격을 앞세운다
                p["gun"] += 1
                p["desk"] = left - upgrade_time(d) * CLOCK
                return
            for k, key in (("gun", "weapon"), ("armor", "armor")) if desk else ():
                if k == "gun" and self.core == "rush":
                    continue
                if self.only and k != self.only:
                    continue
                if p[k] < levels(d)[1] and (self.only or p[k] <= min(p["gun"], p["armor"])) and p["money"] >= d["upgrade"][key] + 500:
                    p["money"] -= d["upgrade"][key]
                    p[k] += 1
                    p["desk"] = left - upgrade_time(d) * CLOCK
                    return
            for what in self.cost:
                if self.once and p["mines"] >= 6 and d["units"].get(what) == "Spider Mine":
                    continue
                if what not in (*ITEMS, "stipend", "bomb") and d["units"].get(what) in self.s and p["money"] >= self.cost[what][0] + 600 and self.buy(p, what):
                    return
        if self.build and p["plan"] and not self.build["shelter"].get("limit") and self.stay is None and p["at"] != self.rescue_at and left < 1.1 * d["clock"]["night"]:
            p.update(inside=False, road=self.dist[p["at"]][self.rescue_at] / self.walk, at=self.rescue_at)      # 마지막 밤은 구조 자리에 새 벙커를 짓고 기다린다
            return
        if self.build and self.shelter(p, left):
            return
        if self.stay == "home":
            return
        go = self.rescue_at if self.stay == "rescue" else None
        if go is None and left < self.dist[p["at"]][self.rescue_at] / 2.4 + 40:
            go = self.rescue_at
        if go is not None:
            if p["at"] != go:
                p["road"], p["at"] = self.dist[p["at"]][go] / self.walk, go
            return
        if self.build and self.find_plan(p) or self.core and self.raid(p, left):
            return
        want = {"cash": 1.0, "ammo": 3.0 if p["ammo"] < 60 else 0.8, "food": 3.5 if p["food"] < 400 else 1.0,
                "heal": 6 if p["hp"] < 0.5 * hp else 0.1, "cure": 40 if p["sick"] else 0.02, **{k: 6.0 for k in gear(d)}}
        best = None
        last = not d["revive"]["grace"] and not any(q is not p and not q["dead"] and not q["out"] for q in self.team)      # 내가 죽으면 그 자리에서 진다
        for i, n in enumerate(self.nodes):
            strong = p["hp"] > 0.7 * hp and len(p["pals"]) >= (4 if last else 2) and p["ammo"] > 80                          # 그럴 때는 동료를 더 모아서 소굴에 간다
            if n["den"] and (not strong or p["sick"]):
                continue
            worth = sum(min(12, n["goods"][k]) * v for k, v in want.items()) + (sum(4 * n["goods"][r] for r in d["recruits"]) if self.helpers else 0)
            worth += 0.6 * sum(min(12, n["boxed"][k]) * v for k, v in want.items())
            if worth > 0.3:
                score = worth / (self.dist[p["at"]][i] / self.walk + 12) * self.rng.uniform(0.7, 1.3)
                best = max(best or (0, 0), (score, i))
        if best and best[1] != p["at"]:
            p["road"], p["at"] = self.dist[p["at"]][best[1]] / self.walk, best[1]
            if self.nodes[best[1]]["den"]:
                self.enter(p, self.nodes[best[1]])
        elif best:
            self.grab(p, self.nodes[best[1]], want)

    # -- 선택 항목: 건설 해금 --------------------------------------------
    def find_plan(self, p):
        """설계도를 찾으러 간다. 소굴에 있으면 동료를 데리고 간다."""
        if p["plan"] or not self.plans or p["sick"]:
            return False
        go = min(self.plans, key=lambda i: (bool(self.nodes[i]["den"]), self.dist[p["at"]][i]))      # 거리에 있는 것부터
        if p["at"] == go:
            self.plans.remove(go)
            p.update(plan=True, seek=False, robot=p["robot"] + self.build.get("free", 0), work=2 / self.skill)
            return True
        if self.night or len(p["pals"]) < 2 or p["ammo"] < 80 or p["food"] < 200 or p["hp"] < 0.7 * self.d["stats"]["hero"]["hp"]:
            return False                                       # 낮에, 동료가 있고 급한 것이 없을 때 간다
        if self.nodes[go]["den"] and len(p["pals"]) < 4 or sum(q["seek"] for q in self.team if q is not p) >= len(self.plans):
            return False                                       # 소굴은 동료를 더 모아서 간다. 여럿이면 한 장에 한 사람만 간다
        p["seek"] = True
        p["road"], p["at"] = self.dist[p["at"]][go] / self.walk, go
        if self.nodes[go]["den"]:
            self.enter(p, self.nodes[go])
        return True

    def shelter(self, p, left):
        """밤에 벙커를 짓거나, 지어 둔 벙커로 돌아가 버틴다. True 면 여기 머문다.

        앞쪽 밤에는 물자를 줍다가 떼에 밀릴 때만 들어간다. 판의 절반이 지나고 탄약과 식량이 쌓였으면 해 지기 전에 들어가 밤을 넘긴다.
        """
        b, hp, clock = self.build["shelter"], self.d["stats"]["hero"]["hp"], self.d["clock"]
        if not p["plan"] or left < 60 and self.stay is None and p["at"] != self.rescue_at:
            p["inside"] = False
            return False
        mine = lambda: [x for x in p["pals"] if x[0] == self.build["builder"]]           # 데리고 다니던 일꾼에게 짓게 한다
        if not p["robot"] and (mine() or self.build["builder"] in self.cost and self.buy(p, self.build["builder"])):
            p["robot"] = 1
            p["pals"].remove(mine()[0])
        den = p["at"] < len(self.nodes) and self.nodes[p["at"]]["den"]
        crowd, home = sum(p["foes"].values()) + sum(sum(x[1].values()) for x in p["coming"]), p["bunker"]
        far, ammo, food = SHELTER
        late = (clock["total"] - left) // (clock["day"] + clock["night"]) >= len(self.d["nights"]) // 2
        settle = (self.night or self.dusk) and late and not p["sick"] and p["ammo"] > ammo and p["food"] > food
        pushed = self.night and not p["sick"] and p["ammo"] > 15 and p["food"] > 60 and (
            p["hp"] < 0.7 * hp or crowd > (1 if home and home["at"] == p["at"] else 6 + 3 * len(p["pals"])))
        if not (self.stay or settle or pushed) or den and not home:
            p["inside"] = False
            return False
        if home and home["at"] != p["at"] and not b.get("limit") and self.stay is None and self.dist[p["at"]][home["at"]] / self.walk > REBUILD:
            home = None                                        # 지을 수 있는 수에 끝이 없으면(원본) 선 자리에 새로 짓는다
        if home and home["at"] != p["at"]:
            if self.stay or self.dist[p["at"]][home["at"]] / self.walk > far:
                return False
            p["inside"], p["road"], p["at"] = False, self.dist[p["at"]][home["at"]] / self.walk, home["at"]
            return True
        if not home and p["robot"] and p["money"] >= b["cost"] and p["ammo"] > b.get("ammo", 0) + 30 and (self.stay != "rescue" or p["at"] == self.rescue_at):
            p["money"] -= b["cost"]
            p["ammo"] -= b.get("ammo", 0)
            home = p["bunker"] = {"at": p["at"], "hp": b["hp"], "wait": b["build"]}
        if not home:
            p["inside"] = False
            return False
        if self.walls:
            p["inside"] = home["wait"] <= 0
            p["work"] = 1
        return True                                            # 포톤 캐논이면 밖에서 함께 쏜다. 두 손이 비어 있다

    def behind_wall(self, p):
        """벙커 안에 있는 1초. 적은 벙커를 치고, 일꾼은 밖에서 고치다 죽을 수 있다."""
        d, b, home = self.d, self.build["shelter"], p["bunker"]
        room, hurt = 14, 0.0
        for r, n in sorted(p["foes"].items(), key=lambda x: -self.dps[x[0]][3]):
            dmg, hits, rate, reach, _b, kind = self.dps[r]
            touch = n if reach > 40 else min(n, room)
            room -= 0 if reach > 40 else touch
            hurt += 0.8 * touch * max(0.5, dmg - b.get("armor", 0)) * hits * rate * {1: 1, 2: .25}.get(kind, 1)
        home["hp"] -= hurt
        if p["robot"] and home["hp"] < b["hp"] and p["money"] >= 1:                 # 고치는 데 드는 돈은 지은 값의 1/4 로 친다
            fix = min(b["hp"] - home["hp"], b["hp"] / b["build"] * 0.5 * self.skill)
            home["hp"] += fix
            p["money"] -= fix / b["hp"] * b["cost"] / 4
            if self.rng.random() < 0.004 * sum(p["foes"].values()) / self.skill:
                p["robot"] -= 1
        if home["hp"] <= 0:
            p["bunker"], p["inside"] = None, False

    # -- 선택 항목: 소굴 부수기 -------------------------------------------
    def strike(self, p):
        """핵에 1초 동안 주는 피해."""
        core, out = option(self.d, "core"), 0.0
        for role, eff in [("hero", 0.9), *[(r, 0.7) for r, _h in p["pals"]]]:
            unit = self.s[self.d["units"][role]]
            if unit["name"] == "Spider Mine":                                       # 지뢰는 건물에 안 터진다
                continue
            if unit["subunit1"] != 228 and not unit["ground_damage"]:
                unit = RAW.get(str(unit["subunit1"]), unit)
            if not unit["ground_damage"]:
                continue
            up = p["gun"] if unit["ground_dmg_upgrade"] == self.up else 0       # 주인공과 계열이 다르면 장비 건물의 공격이 안 오른다
            size = self.s[core["unit"]]["size"]
            soft = {1: (1, .5, .75, 1), 2: (1, 1, .5, .25)}.get(unit["ground_dmg_type"], (1, 1, 1, 1))[size]
            out += eff * max(0.5, unit["ground_damage"] + unit["ground_bonus"] * up - core["armor"]) * soft * max(1, unit["ground_hits"]) * 23.8 / max(1, unit["ground_cooldown"])
        return out

    def raid(self, p, left):
        """핵을 치러 간다. 다치거나 탄약이 떨어지면 물러났다가 다시 온다."""
        hp, spot = self.d["stats"]["hero"]["hp"], self.d["_geo"]["core"]
        away = min((i for i, n in enumerate(self.nodes) if not n["den"]), key=lambda i: self.dist[spot][i])
        if p["raid"]:
            if p["hp"] < 0.4 * hp or p["ammo"] < 15 or p["sick"] or p["food"] < 60:
                p.update(raid=False, road=self.dist[spot][away] / self.walk + 4, at=away)
            else:
                p["work"] = 1
            return True
        fit = lambda q: (not q["dead"] and q["hp"] > 0.8 * hp and q["ammo"] > 110 and q["food"] > 200 and len(q["pals"]) >= 2 and not q["sick"])
        ready = fit(p)
        if ready and self.core == "hunt":                      # 갈 만한 사람이 다 같이 가서 siege 초 안에 깨지면 간다
            ready = self.heart / sum(self.strike(q) for q in self.team if q["raid"] or fit(q)) < self.siege
        if not ready or left < self.dist[p["at"]][spot] / self.walk + 90:
            return False
        p.update(raid=True, road=self.dist[p["at"]][spot] / self.walk if p["at"] != spot else 0, at=spot)
        self.enter(p, self.nodes[spot])
        return True

    def at_heart(self, p, t):
        """핵 곁에서의 1초. 지키는 적이 많으면 그쪽을 먼저 쏜다."""
        g, crowd = option(self.d, "core")["guard"], sum(p["foes"].values())
        here = [q for q in self.team if q["raid"] and q["road"] <= 0 and not q["dead"]]
        if p is here[0] and beat(t, g["every"]) and sum(sum(q["foes"].values()) for q in here) < most(self.d, g["cap"], len(self.team)):
            for r, n in g["foes"].items():                     # 게임에 남아 있는 사람 수만큼 더 나와 와 있는 사람 아무에게나 붙는다
                for _ in range(max(1, round(n * more(self.d, len(self.team))))):
                    q = self.rng.choice(here)
                    q["foes"][r] = q["foes"].get(r, 0) + 1
        if p["ammo"] > 0:
            self.heart -= self.strike(p) * (1 if crowd < 1 else 0.5 if crowd <= 5 else 0.15)

    def horde(self, live, spec, t, dusk):
        """거리에 떼를 내보낸다. 게임에 남아 있는 사람 수에 맞춘 무리(packs)가 나오고, 상한은 모두 합쳐 most(cap) 마리다.

        좀비가 저마다 찾아가는 맵(원본, swarm)에서는 한 마리씩 아무 유닛이나 골라 간다. 동료가 많은 사람에게 더 많이 간다. 그 사람이 소굴에 있거나
        상점의 심부름꾼을 골랐으면 못 닿고 한참 헤매다 다른 사람을 고른다. 스크립트의 속은 몰라서 이 모의는 어림이다.
        죽어서 기다리는 사람도 센다. 소굴 안에 있는 사람에게는 안 간다.
        """
        size = len(self.team)
        many, top = packs(self.d, size), most(self.d, spec["cap"], size)
        pack, special = flock(self.d, spec["pack"], size), flock(self.d, spec.get("special") or {}, size)
        out = [p for p in live if not (p["at"] < len(self.nodes) and self.nodes[p["at"]]["den"])]
        if not out:
            return
        def send(when, what):
            if swarm(self.d):
                flock = [(p, 1 + len(p["pals"]) + p["robot"]) for p in live]
                lost = len(self.team) + sum(n for p, n in flock if p not in out)          # 못 닿는 것: 심부름꾼과 소굴 안 사람
                for r in [r for r, n in what.items() for _ in range(n)]:
                    late = when
                    while self.rng.random() * (sum(n for _p, n in flock) + len(self.team)) < lost and late < when + 120:
                        late += self.delay
                    p = self.rng.choices([p for p, _n in flock if p in out], [n for p, n in flock if p in out])[0]
                    bisect.insort(p["coming"], (late + self.rng.uniform(0, 8), {r: 1}), key=lambda x: x[0])
                return
            self.aim += 1
            out[self.aim % len(out)]["coming"].append((when, what))
        if beat(t, spec["every"]):
            crowd = sum(sum(p["foes"].values()) + sum(sum(x[1].values()) for x in p["coming"]) for p in out)
            for _ in range(many):
                if crowd < top:
                    send(t + self.delay * self.rng.uniform(0.5, 1.4), pack)
                    crowd += sum(pack.values())
        if dusk and spec.get("special"):
            for _ in range(many):
                send(t + self.delay, special)

    def enter(self, p, n):
        for r in self.d["foes"]:
            if n["goods"][r]:
                p["foes"][r] = p["foes"].get(r, 0) + n["goods"].pop(r)

    def grab(self, p, n, want):
        d = self.d
        p["work"] = 2.0 / self.skill
        for r in d["recruits"]:
            if self.helpers and n["goods"][r]:
                n["goods"][r] -= 1
                p["pals"].append([r, d["stats"][r]["hp"]])
                return
        bag = n["goods"] if any(n["goods"][k] for k in want if want[k] > 0.05) else n["boxed"]
        if bag is n["boxed"]:
            p["work"] = 5.0 / self.skill
        k = max((k for k in want if bag[k]), key=lambda k: want[k] * self.rng.uniform(0.5, 1.5), default=None)
        if k is None:
            return
        if n["shut"] and bag is n["goods"] and self.rng.random() < n["shut"] / max(1, sum(bag.values())):       # 새 방이면 문부터 부순다
            n["shut"] -= 1
            p["work"] += self.knock / self.skill
        bag[k] -= 1
        if k in ("cash", "ammo", "food"):
            p["money" if k == "cash" else k] += self.rng.choice(d["pickups"][k])
        elif k == "heal":
            p["hp"] = d["stats"]["hero"]["hp"]
        elif k in GEAR:
            p["gun" if k == "weapon" else "armor"] += 1
        else:
            p["sick"] = 0

    def battle(self, p, busy):
        d, foes = self.d, p["foes"]
        hero = d["stats"]["hero"]
        size = sum(foes.values())
        if size <= 0:
            p["bite"] = max(0, p["bite"] - 1)
            return
        aim = (0.55 if busy else 0.9) * (0.75 + 0.25 * self.skill)
        up = p["gun"]
        shot = [(self.dps["hero"], aim)] + [(self.dps[r], 0.6) for r, _h in p["pals"]]
        home = p["bunker"]
        guard = home if self.build and not self.walls and home and home["at"] == p["at"] and home["wait"] <= 0 and p["road"] <= 0 else None      # 곁에 선 포톤 캐논
        if self.blind and self.night and not p["inside"] and not any(r in self.eyes for r, _h in p["pals"]):
            shot = [(gun, eff * min(1, max(0, 1 + p["met"] - self.blind.get(r, 0))))
                    for (gun, eff), r in zip(shot, ["hero", *[r for r, _h in p["pals"]]])]
            p["met"] += 1
        if p["ammo"] > 0 and self.fight:
            for (dmg, hits, rate, _r, bonus, kind), eff in shot:
                if not dmg or not foes:
                    continue
                r = max(foes, key=foes.get)
                st = d["stats"][r]
                each = max(0.5, dmg + bonus * up - st.get("armor", 0)) * self.fit(kind, r) * hits * rate * eff
                killed = min(foes[r], each / st["hp"])
                foes[r] -= killed
                p["ammo"] -= killed
                if foes[r] <= 0.02:
                    del foes[r]
            if guard and foes:                                   # 공격 단계가 안 듣고, 잡은 만큼 탄약은 똑같이 준다
                dmg, hits, rate, _r, _bonus, kind = self.cannon
                r = max(foes, key=foes.get)
                killed = min(foes[r], max(0.5, dmg - d["stats"][r].get("armor", 0)) * self.fit(kind, r) * hits * rate * 0.9 / d["stats"][r]["hp"])
                foes[r] -= killed
                p["ammo"] -= killed
                if foes[r] <= 0.02:
                    del foes[r]
            p["ammo"] = max(0, p["ammo"])
        if self.build and self.walls and home and home["at"] == p["at"] and home["wait"] <= 0 and p["road"] <= 0 and p["ammo"] > 15 and not p["sick"]:
            if size >= 3 and (len(p["pals"]) < 4 or p["hp"] < 0.7 * hero["hp"]):      # 곁에 벙커가 있으면 줍다가도 바로 들어간다
                p["inside"] = True
        if p["inside"]:
            self.behind_wall(p)
            p["bite"] = 0
            return
        if p["mines"] and p["road"] <= 0 and sum(foes.values()) >= 4:      # 지뢰 하나가 뭉친 적 둘쯤을 잡고 없어진다
            p["mines"] -= 1
            r = max(foes, key=foes.get)
            foes[r] -= min(foes[r], 2 * min(1, 125 / d["stats"][r]["hp"]))
        body = 1 + len(p["pals"])
        room, hurt, biters = 7 + 2 * body, 0.0, 0.0
        for r, n in sorted(foes.items(), key=lambda x: -self.dps[x[0]][3]):
            dmg, hits, rate, reach, _b, _k = self.dps[r]
            touch = min(n, room)
            room -= touch
            miss = (0.55 if reach > 40 else 0.26) / self.skill * (1.6 if busy or p["ammo"] <= 0 else 1)
            hurt += touch * max(0.5, dmg - hero.get("armor", 0) - p["armor"]) * hits * rate * min(0.9, miss)
            if r in d["biters"]:
                biters += touch
        if guard:                                              # 포톤 캐논도 동료 하나처럼 나눠 맞는다
            share = hurt / (2 + len(p["pals"]))
            guard["hp"] -= share
            hurt -= share
            if guard["hp"] <= 0:
                p["bunker"] = None
        mine = hurt / (1 + 0.9 * len(p["pals"]))
        p["hp"] -= mine
        rest = hurt - mine
        for pal in p["pals"]:
            pal[1] -= rest / len(p["pals"])
        p["pals"] = [x for x in p["pals"] if x[1] > 0]
        if any(d["units"][r] == "Terran Medic" for r, _h in p["pals"]):
            p["hp"] = min(hero["hp"], p["hp"] + 3)
        p["bite"] += min(1.0, biters * 0.12 / self.skill / (1 + 0.5 * len(p["pals"]))) - 0.35
        p["bite"] = max(0, p["bite"])
        if p["bite"] >= d["infection"]["contact"] and not p["sick"]:
            p["sick"], p["bite"] = d["infection"]["time"], 0

    def play(self):
        d, c, t, empty = self.d, self.d["clock"], 0, 0
        while t < c["total"] + 240:
            t += 1
            left = c["total"] - t
            turn = min(t, c["total"] - 1) % (c["day"] + c["night"])
            night = self.night = turn >= c["day"]
            self.dusk = turn >= c["day"] - 30
            if self.core and self.heart < self.whole_heart:
                self.heart = min(self.whole_heart, self.heart + self.regen)
            which = int(t / (c["day"] + c["night"]))
            spec = d["nights"][min(which, len(d["nights"]) - 1)]
            live = [p for p in self.team if not p["dead"] and not p["out"]]
            if night:
                self.horde(live, spec, t, turn < c["day"] + 1)
            for p in self.team:
                p["pay"] = p.get("pay", 0) + 1
                if p["pay"] >= d["stipend"]["every"]:
                    p["pay"] -= d["stipend"]["every"]
                    p["money"] += p["stipend"] * d["stipend"]["amount"]
            self.first = self.first or bool(live) and t > c["day"] + c["night"]      # 첫 밤을 넘기고 아침을 봤다
            for p in live:
                den = p["at"] < len(self.nodes) and self.nodes[p["at"]]["den"]
                p["food"] -= 1 / d["hunger"]
                if turn < 1 and not den:
                    p["foes"], p["coming"] = {}, []
                if den and beat(t, den["pack"]["every"]) and sum(p["foes"].values()) < den["pack"]["cap"]:
                    for r, n in den["pack"]["foes"].items():
                        p["foes"][r] = p["foes"].get(r, 0) + n
                while p["coming"] and p["coming"][0][0] <= t:
                    p["met"] = 0 if not p["foes"] or not swarm(d) else p["met"]
                    for r, n in p["coming"].pop(0)[1].items():
                        p["foes"][r] = p["foes"].get(r, 0) + n
                if self.build and p["bunker"]:
                    p["bunker"]["wait"] -= 1
                    p["inside"] = p["inside"] and p["road"] <= 0
                if self.core and p["raid"] and p["road"] <= 0:
                    self.at_heart(p, t)
                self.battle(p, not p["raid"] and not p["inside"] and p["work"] > 0 or p["road"] > 0)
                if p["sick"]:
                    p["sick"] = max(0, p["sick"] - 1)
                    if not p["sick"]:
                        p["hp"], p["why"] = 0, "감염"
                if p["food"] <= 0:
                    p["hp"], p["why"] = 0, "굶음"
                if p["hp"] <= 0:
                    p.update(raid=False, inside=False, seek=False)
                    p.update(dead=1, sick=0, bite=0, foes={}, coming=[], road=0, work=0)
                    p["why"] = p["why"] or "전투"
                    p["log"].append((which + 1 if night else 0, p["why"]))
                    continue
                if left <= 0 and p["at"] == self.rescue_at and p["road"] <= 0:
                    p["out"] = True
                    continue
                p["road"], p["work"] = max(0, p["road"] - 1), max(0, p["work"] - 1)
                if not p["road"] and not p["work"]:
                    self.choose(p, left)
            if self.core and self.heart <= 0:                       # 핵을 부수면 죽은 사람까지 모두 이긴다
                self.broke = t
                for p in self.team:
                    p["out"] = True
                return True, t
            for p in self.team:                                     # 부활
                if p["dead"]:
                    p["dead"] += 1
                    r = d["revive"]
                    if p["dead"] > 6 / self.skill and self.buys and (not p["lives"] or p["money"] >= r["cost"]):
                        p["money"] -= r["cost"] if p["lives"] else 0
                        p.update(dead=0, lives=p["lives"] + 1, hp=d["stats"]["hero"]["hp"], at=p["home"], food=max(0, p["food"]) + r["food"], why=None)
            walking = [p for p in self.team if not p["dead"] and not p["out"]]
            if not walking:
                if any(p["out"] for p in self.team):
                    return True, t
                empty += 1
                if empty >= d["revive"]["grace"]:                    # 안 적었으면 0 이라 모두 죽은 그때 진다
                    return False, t
            else:
                empty = 0
        return any(p["out"] for p in self.team), t


def rate(d, stats, people, games, detail=None, **how):
    """(탈출한 사람의 비율 %, 진 판이 끝난 때의 가운데 값). 여럿일 때 한 명만 타도 이기지만, 못 탄 사람이 많으면 어려운 맵이다.

    진 때는 화면 시계로 시작하고 몇 분인지다. detail 을 주면 죽은 까닭과 남은 물자를 담는다.
    """
    share, lost, d = 0, [], real(d)
    box = {"why": collections.Counter(), "when": collections.Counter(), "left": collections.Counter(), "whole": collections.Counter(), "money": 0, "broke": [], "first": 0, "gun": [], "armor": []}
    for s in range(games):
        game = Game(d, stats, people, 1000 * people + s, **how)
        won, t = game.play()
        share += sum(p["out"] for p in game.team) / people / games
        box["first"] += 100 * game.first / games
        if game.broke:
            box["broke"].append(game.broke / 60 / CLOCK)
        box["left"] += game.lying()
        box["whole"] += game.whole
        box["gun"] += [p["gun"] for p in game.team]
        box["armor"] += [p["armor"] for p in game.team]
        for p in game.team:
            box["money"] += p["money"] / people / games
            for night, why in p["log"]:
                box["why"][why] += 1 / people / games
                box["when"][night] += 1
        if not won:
            lost.append(t)
    lost.sort()
    if detail is not None:
        detail.update(box)
    return 100 * share, lost[len(lost) // 2] / 60 / CLOCK if lost else None


def advice(d, when, box, easy):
    """어렵거나 쉬울 때 무엇을 고칠지. 죽은 까닭을 보고 고른다."""
    late = when and when > d["clock"]["timer"] * 0.6
    if easy:
        return "뒤쪽 밤의 cap·pack 을 키우거나 areas 의 물자를 줄이세요."
    why = max(box["why"], key=box["why"].get, default="전투")
    if why == "굶음":
        return "굶어 죽습니다. areas 의 food 를 늘리거나 hunger·상점 식량의 양을 키우세요."
    if why == "감염":
        return "감염으로 죽습니다. infection.time 을 늘리거나 cure 를 더 놓거나 상점 치료제 값을 내리세요."
    return ("싸우다 죽습니다. 차례로 고쳐 보세요: areas 의 ammo·food 를 늘린다 → 뒤쪽 밤의 cap 을 10% 줄인다 → upgrade 값을 내린다 → revive.cost 를 내린다."
            if late else "일찍 싸우다 죽습니다. 앞쪽 밤의 cap 을 줄이거나 start.ammo 와 동네의 ammo 를 늘리세요.")


def check_play(d, stats, rep=None, quick=None):
    alone, rep = rep is None, rep or Report()
    few = quick or int(os.environ.get("ZOMBIE_GAMES", 30))
    if any(k in rep.bad for k in ("길", "자리", "물자")):
        rep.note("아래 모의는 길·자리·물자를 고치기 전의 것이라 참고만 하세요.")
    # 적의 수가 사람 수를 따라가니 혼자, 자리의 절반, 다 찼을 때가 모두 고른 난이도 안이어야 한다.
    team, some, seen = d["players"], half(d), {}
    rep.note("인원 보정: " + (f"켜짐. 적의 수만 는다. 혼자 1배, {some}명 {more(d, some):.1f}배, {team}명 {more(d, team):.1f}배" if scaled(d) else f"꺼짐. 몇 명이 하든 {team}명일 때의 적이 나온다"))
    build = {"build": "use"} if option(d, "build") else {}                     # 벙커는 늘 있는 장치라 쓰는 것으로 잰다
    if swarm(d) or d.get("bomb"):
        rep.note("난이도를 못 잰 것: " + ", ".join(["좀비가 저마다 사람을 고르는 스크립트(어림으로 흉내 냈다)"] * swarm(d) + ["상점 폭탄과 폭탄으로 여는 창고(모의는 안 쓴다)"] * bool(d.get("bomb"))) + ". 게임에서 해 보고 맞추세요.")
    for people in sorted({1, some, team}):
        for name, skill in SKILLS:
            box = {}
            win, when = rate(d, stats, people, max(4, few // (1 if people == 1 else 2)), box, skill=skill, **build)
            seen[name, people] = win
            rep.note(f"모의 {name} {people}명: {win:.0f}% 탈출. 한 사람이 죽은 수 {sum(box['why'].values()):.1f}"
                     + (f" ({', '.join(f'{k} {v:.1f}' for k, v in box['why'].most_common())}" if box["why"] else "")
                     + (f", 가장 많이 죽은 때 {'낮' if (n := box['when'].most_common(1)[0][0]) == 0 else f'{n}번째 밤'})" if box["when"] else "")
                     + f", 끝났을 때 거리에 남은 물자 {', '.join(f'{label} {100 * box['left'][k] / max(1, box['whole'][k]):.0f}%' for k, label in (('cash', '돈'), ('ammo', '탄약'), ('food', '식량')))}"
                     + f", 남은 돈 {box['money']:.0f}" + (f". 지는 때 {when:.0f}분쯤" if when else ""))
            lo, hi = GOOD[name]
            if people == 1:
                rep.note(f"혼자서 첫 밤을 넘긴 판 {box['first']:.0f}% ({name}). 끝났을 때 공격 {max(box['gun'] or [0])}단계, 방어 {max(box['armor'] or [0])}단계까지 올렸습니다")
                if skill == 1.0 and box["first"] < STUCK:
                    rep.no("난이도", f"{name} 혼자면 첫 밤을 넘기는 판이 {box['first']:.0f}% 뿐입니다({STUCK}% 넘게). 시작도 못 해 보니 첫 밤의 cap·pack 을 줄이거나 start.ammo 를 늘리세요.")
            if people == 1 and not scaled(d):
                continue                                       # 보정을 껐으면 혼자는 어려운 것이 맞다
            if win < lo:
                rep.no("난이도", f"{name} {people}명: {win:.0f}% 만 탈출합니다({lo}~{hi}% 여야 합니다). {advice(d, when, box, False)}" + (f" 이 인원만 어려우면 scale.by 의 {people}번째 수를 내리세요." if people > 1 else ""))
            elif win > hi:
                rep.no("난이도", f"{name} {people}명: {win:.0f}% 가 탈출합니다({lo}~{hi}% 여야 합니다). {advice(d, when, box, True)}")
    good = SKILLS[0][0]
    if round(seen[good, 1]) > round(min(seen[good, some], seen[good, team])) + EASY:
        rep.no("난이도", f"{good}이 혼자면 {seen[good, 1]:.0f}%, {some}명이면 {seen[good, some]:.0f}%, {team}명이면 {seen[good, team]:.0f}% 탈출합니다. 혼자가 여럿보다 쉬우면 안 됩니다({EASY}%포인트까지). "
               "nights 의 cap 과 pack 을 올리고 scale.by 의 뒤쪽 수를 내리세요.")
    for k, what in (("armor", "방어"), ("gun", "공격")):
        box = {}
        win, _when = rate(d, stats, some, max(6, few // 2), box, only=k, **build)
        top = sorted(box.get(k) or [0])[-1]
        rep.note(f"모의 {what}만 올리기 {some}명: {win:.0f}% 탈출, 많게는 {top}단계")
        if win > seen[good, some] + ONLY:
            rep.no("난이도", f"{what}만 올려도 {win:.0f}% 가 이깁니다. 고루 올린 {seen[good, some]:.0f}% 보다 {ONLY}%포인트 넘게 높습니다. 값을 올리지 말고 뒤쪽 밤에 " + ("한 방이 센 적을 섞으세요." if k == "armor" else "체력과 방어력이 높은 적을 섞으세요."))
    for name, how in (("시작 자리에서 버티기", {"stay": "home"}), ("구조 자리에서 버티기", {"stay": "rescue"}),
                      ("싸우지 않고 줍기만", {"fight": False}), ("상점 안 쓰기", {"shop": False})):
        win, _when = rate(d, stats, some, max(6, few // 3), **{**build, **how})
        rep.note(f"모의 {name} {some}명: {win:.0f}% 탈출")
        if win > LAZY:
            rep.no("난이도", f"{name}만 해도 {win:.0f}% 가 이깁니다({LAZY}% 까지). " + {
                "시작 자리에서 버티기": "처음 식량·탄약을 줄이거나 hunger 를 빠르게 하세요.",
                "구조 자리에서 버티기": "처음 식량·탄약을 줄이거나 hunger 를 빠르게 하세요.",
                "싸우지 않고 줍기만": "적의 수나 피해를 늘리세요.",
                "상점 안 쓰기": "거리의 식량·탄약을 줄여 돈을 쓸 까닭을 만드세요."}[name])
    if option(d, "build") or option(d, "core"):
        fair = {some: fair_horde(d, stats, some, few)}
        if option(d, "build"):
            play_build(d, stats, rep, few, fair)
        if option(d, "core"):
            play_core(d, stats, rep, few, fair, seen)
    if alone:
        rep.finish()
    return rep.notes


def fair_horde(d, stats, people, few):
    """선택 항목을 견줄 떼의 크기를 찾는다. (줄인 설계, 배수, 솜씨마다 (탈출 %, 죽은 수))

    뼈대의 모의는 상점 지뢰를 없어지지 않는 동료로 쳐서, 돈을 다른 데 쓰면 무조건 손해로 나온다. 그래서 여기서는 지뢰를
    한 번 터지면 없어지는 것으로 세고, 익숙한 사람이 절반쯤 이길 때까지 떼를 줄인 뒤 켠 것과 안 켠 것을 견준다.
    두 판을 나란히 놓고 보는 값일 뿐, 실제로 몇 % 가 이기는지가 아니다.
    """
    games = max(4, few // (1 if people == 1 else 2))
    def tried(size):
        less = {**d, "nights": [{**n, "cap": max(2, round(n["cap"] * size)), "every": n["every"] / size} for n in d["nights"]]}
        out = {}
        for name, skill in SKILLS:
            box = {}
            win, _when = rate(less, stats, people, games, box, skill=skill, once=True)
            out[name] = (win, sum(box["why"].values()))
        return less, round(size, 3), out
    # 익숙한 사람이 FAIR 만큼 이기는 가장 큰 떼를 찾는다. 크기가 조금만 달라도 이기는 비율이 크게 뛰니 사이를 반씩 좁힌다.
    wins = lambda got: got[2][SKILLS[0][0]][0]
    high = 1.0
    for low in (1, 0.7, 0.5, 0.35, 0.28, 0.2, 0.15):
        got = tried(low)
        if wins(got) >= FAIR:
            break
        high = low
    for _ in range(4):
        if high <= low or wins(got) <= FAIR + 15:
            break
        middle = tried((high + low) / 2)
        if wins(middle) >= FAIR:
            got, low = middle, (high + low) / 2
        else:
            high = (high + low) / 2
    return got


def one_night(d, stats, night, pals, gun, bunker, games=5):
    """한 사람 몫의 떼를 한자리에서 받아 그 밤을 버틴 비율(%). 벙커가 있고 없고만 다르고 나머지는 같다."""
    d, alive = real(d), 0
    spec, kinds = d["nights"][night], d["recruits"]
    for s in range(games):
        g = Game(d, stats, 1, 7000 + s, build="given", once=True)
        p, g.night = g.team[0], True
        p.update(money=0, ammo=400, food=900, gun=gun, armor=gun, pals=[[kinds[k % len(kinds)], d["stats"][kinds[k % len(kinds)]]["hp"]] for k in range(pals)])
        if bunker:
            p["bunker"], p["inside"] = {"at": p["at"], "hp": g.build["shelter"]["hp"], "wait": 0}, g.walls
        for t in range(int(d["clock"]["night"])):
            if beat(t, spec["every"]) and sum(p["foes"].values()) < spec["cap"]:
                for r, n in spec["pack"].items():
                    p["foes"][r] = p["foes"].get(r, 0) + n
            g.battle(p, False)
            if p["hp"] <= 0:
                break
        alive += p["hp"] > 0
    return 100 * alive / games


def play_build(d, stats, rep, few, fair):
    """벙커를 쓰면 판 전체로 더 이기고, 벙커만으로는 못 이겨야 한다. 안 써도 깰 수 있는지는 뼈대의 모의가 본다."""
    best, helps, first = 0, {}, next(iter(fair.values()))
    for night in range(len(d["nights"])):
        gun, got = min(levels(d)[1], levels(d)[0] + night), []
        for pals in (0, 2, 4):
            bare, safe = (one_night(first[0], stats, night, pals, gun, x) for x in (False, True))
            got.append(f"동료 {pals}명 {bare:.0f} → {safe:.0f}%")
            best = max(best, safe - bare)
        rep.note(f"모의 {night + 1}번째 밤을 한자리에서 버티기(떼 {first[1]}배, 장비 {gun}단계), 벙커 없이 → 벙커 안: {', '.join(got)}")
    if best < SHELTERED:
        rep.no("선택 항목", f"벙커에 들어가도 밤을 넘기는 비율이 많아야 {best:.0f}%포인트 오릅니다({SHELTERED}%포인트는 넘어야 합니다). build.shelter 의 hp·armor 를 올리세요.")
    for people, (less, size, _was) in fair.items():
        games = BUILD_GAMES if few >= FULL else few
        for name, skill in SKILLS:
            before, win = (rate(less, stats, people, games, skill=skill, build=x, once=True)[0] for x in (None, "use"))
            rep.note(f"모의 건설 {name} {people}명(떼 {size}배, {games}판): 안 쓰면 {before:.0f}%, 쓰면 {win:.0f}% 탈출")
            helps[name] = win - before
            if win > before + BUILD_GAIN:
                rep.no("선택 항목", f"벙커를 쓰면 {name} {people}명이 {before:.0f}% 에서 {win:.0f}% 로 뜁니다({BUILD_GAIN}%포인트까지). 벙커를 안 짓는 사람이 손해니 build.shelter 의 hp 를 줄이거나 cost·ammo 를 올리세요.")
            if win < before - BUILD_LOSS:
                rep.no("선택 항목", f"벙커를 쓰면 {name} {people}명이 {before:.0f}% 에서 {win:.0f}% 로 떨어집니다({BUILD_LOSS}%포인트까지). 지을수록 손해니 build.shelter 의 cost·ammo 를 내리거나 hp 를 올리세요.")
    if few < FULL:
        rep.note(f"판 수가 적어(ZOMBIE_GAMES {few}) 벙커로 승률이 오르는지는 가리지 않았습니다. {FULL} 이상으로 다시 만들어 확인하세요.")
    elif max(helps.values()) <= BUILD_HELP:
        rep.no("선택 항목", f"벙커를 써도 판 전체 승률이 {', '.join(f'{k} {v:+.0f}' for k, v in helps.items())}%포인트입니다. 한쪽은 {BUILD_HELP}%포인트 넘게 올라야 합니다. "
               "build.where 를 늘리거나, 벙커의 cost·ammo 를 내리거나 hp 를 올리세요. 그래도 안 되면 build 를 빼세요.")
    for name, stay in (("시작 자리", "home"), ("구조 자리", "rescue")):
        for what, world in (("", d), (f", 떼 {first[1]}배", first[0])):
            win, _when = rate(world, stats, half(d), max(6, few // 3), stay=stay, build="given", once=True)
            rep.note(f"모의 {name}에서 벙커만 지키기 {half(d)}명(처음부터 지을 수 있다고 쳐서{what}): {win:.0f}% 탈출")
            if win > LAZY:
                rep.no("선택 항목", f"{name}에서 벙커만 지켜도 {win:.0f}% 가 이깁니다({LAZY}% 까지). build.shelter 의 hp·limit 을 줄이거나 값을 올리세요.")


def play_core(d, stats, rep, few, fair, seen):
    """처음 장비로는 못 부수고, 준비하면 부수고, 기다리는 것보다 늘 낫지는 않아야 한다.

    뼈대의 모의(지뢰가 안 없어진다)와 떼를 줄인 모의(지뢰가 한 번에 없어진다) 두 쪽에서 다 잰다. 실제는 그 사이다.
    얼마나 세졌을 때 치러 가는지(SIEGES)는 가장 잘 부수는 것을 고른다.
    """
    core, timer = option(d, "core"), d["clock"]["timer"]
    g = Game(real(d), stats, 1, 0)
    for people, (less, size, was) in fair.items():
        whole, need = core["hp"], []
        for gun in (0, 5, 10):
            g.team[0].update(gun=gun, pals=[[r, 1] for r in d["recruits"]])
            need.append(f"{gun}단계 {show_time(whole / people / g.strike(g.team[0]) / CLOCK)}")
        rep.note(f"핵 {people}명: 체력 {whole:.0f}. 저마다 동료를 종류마다 하나씩 데리고 쉬지 않고 쏘면 공격 {', '.join(need)}")
        games, best = max(4, few // 2), 0
        knob = "options.core 의 hp·armor 나 guard 를"
        for world, once, what in ((d, False, "그대로"), (less, True, f"떼 {size}배, 지뢰 한 번")):
            waits = {name: seen[name, people] if world is d else was[name][0] for name, _skill in SKILLS}
            def hunt(skill, siege):
                box = {}
                win, _when = rate(world, stats, people, games, box, skill=skill, core="hunt", once=once, siege=siege)
                return 100 * len(box["broke"]) / games, win, siege, sorted(box["broke"])
            (name, skill), (low, slack) = SKILLS
            tries = [hunt(skill, siege) for siege in SIEGES]
            pick = max(tries, key=lambda x: x[:2])
            for who, (broke, win, siege, when) in ((name, pick), (low, hunt(slack, pick[2]))):
                half = when[len(when) // 2] if when else None
                rep.note(f"모의 소굴 {who} {people}명({what}): 핵을 부순 판 {broke:.0f}%" + (f"(가운데 값 {half:.0f}분)" if half else "")
                         + f". 이긴 비율은 기다리면 {waits[who]:.0f}%, 핵을 노리면 {win:.0f}%")
                if half and half < timer * CORE_EARLY:
                    rep.no("선택 항목", f"{who} {people}명이 핵을 {half:.0f}분에 부숩니다. 판이 너무 일찍 끝나니({timer * CORE_EARLY:.0f}분 뒤여야 합니다) armor 를 올리세요.")
            top, best = max(x[1] for x in tries), max(best, pick[0])
            if top > waits[name] + CORE_GAIN:
                rep.no("선택 항목", f"{name} {people}명은 핵을 노리면 {top:.0f}%, 기다리면 {waits[name]:.0f}% 이깁니다({CORE_GAIN}%포인트까지). 기다릴 까닭이 없으니 {knob} 올리세요.")
            box = {}
            rate(world, stats, people, games, box, core="rush", once=once)
            broke = 100 * len(box["broke"]) / games
            rep.note(f"모의 공격을 안 올리고 동료만 모아 소굴로 {people}명({what}): 핵을 부순 판 {broke:.0f}%")
            if broke > RUSH:
                rep.no("선택 항목", f"공격을 안 올리고도 {people}명이 {broke:.0f}% 의 판에서 핵을 부숩니다({RUSH}% 까지). options.core.armor 를 올리세요.")
        if not CORE_GOOD[0] <= best <= CORE_GOOD[1]:
            rep.no("선택 항목", f"익숙한 사람 {people}명이 핵을 부순 판이 많아야 {best:.0f}% 입니다({CORE_GOOD[0]}~{CORE_GOOD[1]}%). {knob} " + ("줄이세요." if best < CORE_GOOD[0] else "올리세요."))


# ------------------------------------------------------------------ 5. 저장된 맵을 다시 읽어 견주기

def check_saved(d, c):
    """설계에 적은 시간과 능력치가 저장된 맵에 그대로 들어갔는지 본다.

    이름은 적혀 있기만 해서는 안 된다. '기본값 사용' 이 켜져 있으면 게임이 이름을 읽지 않는다.
    """
    rep, path = Report(), c.path + ".trg"
    try:
        c.run("trigger", "show", c.path, path, "--install", c.install)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    finally:
        if os.path.exists(path):
            os.unlink(path)
    if d.get("_stash"):                                        # 상자마다 옮길 물건이 창고에 그만큼 놓여 있는가
        chk, need, have = compare_maps.load(c.path), collections.Counter(), collections.Counter()
        spots = {tuple(at) for _role, at in d["_stash"]}
        (left, top), (right, low) = (tuple(32 * (f(at[i] for at in spots) + k) for i in (0, 1)) for f, k in ((min, 0), (max, 1)))
        for a in (t + 320 + 32 * i for t in range(0, len(chk["TRIG"]), 2400) for i in range(64)):
            (loc,), (who, _to, unit, kind, n) = struct.unpack_from("<I", chk["TRIG"], a), struct.unpack_from("<IIHBB", chk["TRIG"], a + 16)
            if (kind, who) == (39, 17) and struct.unpack_from("<4I", chk["MRGN"], 20 * (loc - 1)) == (left, top, right, low):      # Move Unit, All players, 창고에서
                need[unit] += n
        for o in range(0, len(chk["UNIT"]), 36):
            x, y, unit, owner = *struct.unpack_from("<HHH", chk["UNIT"], o + 4), chk["UNIT"][o + 16]
            if owner == 11 and (x // 32, y // 32) in spots:
                have[unit] += 1
        if need != have or sum(need.values()) != len(stock(d)):
            rep.no("저장본", f"상자에서 나올 물건과 창고에 놓인 물건이 다릅니다. 나올 것 {dict(need)}, 놓인 것 {dict(have)} (유닛 번호: 수)")
    clocks = [int(n) for n in re.findall(r"Set Countdown Timer\(Set To, (\d+)\)", text)]
    if clocks != [total(d)]:
        rep.no("저장본", f"화면 시계가 {clocks} 초로 들어갔습니다. {total(d)}초({d['clock']['timer']}:00) 하나여야 합니다.")
    if f"Countdown Timer(At most, {round(d['clock']['soon'] * 60)})" not in text:
        rep.no("저장본", f"구조대 알림이 시계 {d['clock']['soon']}:00 에 걸려 있지 않습니다.")
    units = {v["name"]: {**v, "id": int(k)} for k, v in json.loads(c.run("unit-stats", c.install, "--json")).items()}
    plan = [(epd, value, mask) for epd, night, day, mask in night_memory(d, units) for value in (night, day)]
    found = [tuple(int(v, 0) for v in row) for row in re.findall(r"Set Memory Masked\((\w+), Set To, (\w+), (\w+)\)", text)]
    plan += [gear_memory(d, i, k) for k in gear(d) for i in range(1, d["players"] + 1)]
    found += [tuple(int(v, 0) for v in row) for row in re.findall(r"Set Memory\((\w+), Add, (\w+)\)", text)]
    if sorted(found) != sorted(plan) or len(re.findall(r"\bMemory\b", text)) != len(plan):
        rep.no("저장본", f"EUD 로 적는 자리가 설계와 다릅니다. 있어야 할 것 {sorted(plan)}, 저장된 것 {sorted(found)}. 끈 맵에는 하나도 없어야 합니다.")
    for n in upgrades(d).values():
        got = re.search(r"시작 (\d+), 최대 (\d+)", c.run("upgrade", "get", c.path, str(n)))
        if not got or tuple(map(int, got.groups())) != levels(d):
            rep.no("저장본", f"{n}번 업그레이드가 {got and got.group()} 입니다. 설계는 시작 {levels(d)[0]}, 최대 {levels(d)[1]} 입니다.")
    want = {d["units"][r]: (st["hp"], st.get("armor", 0), d["names"][r]) for r, st in d["stats"].items()}
    want.update({d["units"].get(x["unit"], x["unit"]): (x["hp"], x.get("armor", 0), x["name"]) for x in d.get("settings", [])})
    want.update({u: (hp, (armor or [0])[0], name) for u, (name, hp, *armor) in d.get("box_names", {}).items()})
    want.update({u: (st["hp"], st.get("armor", 0), name) for u, name, st, _made in option_units(d) if st})
    names = {u: name for u, name, _st, _made in option_units(d)} | {d["units"][r]: n for r, n in d["names"].items() if r in d["units"]} | d.get("prop_names", {}) | {u: v[2] for u, v in want.items()}
    hidden = [f"{unit}({plain(name)})" for unit, name in names.items()
              if not re.search(rf"표시 이름: {re.escape(plain(name))} \[맵 이름\]\s*기본값\s*: 아니오", c.run("unitdef", "get", c.path, unit))]
    if hidden:
        rep.no("저장본", f"이름이 게임에 나오지 않습니다: {', '.join(hidden)}. 이름을 적고 기본값을 꺼야 합니다.")
    for unit, (hp, armor, name) in want.items():
        got = c.run("unitdef", "get", c.path, unit)
        found = [re.search(p, got) for p in (r"체력\s*: ([\d.]+)", r"방어력\s*: (\d+)", r"표시 이름: (.*?) \[맵")]
        if not all(found) or (float(found[0][1]), int(found[1][1]), found[2][1]) != (float(hp), armor, plain(name)):
            rep.no("저장본", f"{unit} 의 이름·체력·방어력이 설계({plain(name)}, {hp}, {armor})와 다릅니다: {[f and f[1] for f in found]}")
    rep.finish()
