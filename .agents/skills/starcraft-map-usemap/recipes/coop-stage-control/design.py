"""설계 파일을 읽고, 셈하지 않고도 알 수 있는 잘못을 걸러 낸다.

설계의 꼴과 고르는 법은 NOTES.md 에 있다. 놀 수 없는 것만 거절하고 취향은 알려 주기만 한다.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re

import balance
import land

SEATS = 7                    # 사람 자리. 여덟 가운데 적을 부리는 컴퓨터가 쓰는 8번만 뺀다
SIZES = (64, 96, 128, 192, 256)
TEXTS = ("title", "description", "objectives", "intro", "cleared", "failed", "victory", "stage_line")
LENGTH = {"title": 30, "description": 160, "objectives": 400, "board": 30}
COLORS = set("\x02\x03\x04\x06\x07\n")
HUES = {"\x03": "노랑(\\u0003)", "\x06": "빨강(\\u0006)", "\x07": "초록(\\u0007)"}
# 색만 봐도 갈려야 하는 글: 칸 -> (색, 그 색으로 띄울 것). 뜻은 ../README.md 의 색 표와 같다.
VIVID = {"objectives": (("\x03", "제목"), ("\x07", "이기는 조건"), ("\x06", "지는 조건")),
         "intro": (("\x03", "할 일"),), "stage_line": (("\x03", "몇 단계인지 알리는 말"),), "cleared": (("\x07", "깼다는 말"),),
         "failed": (("\x06", "졌다는 말"),), "victory": (("\x07", "이겼다는 말"),)}
PLACEHOLDERS = {"reward", "stages", "players", "lives", "rest"}

NEED = ("concept", "dilemmas", "size", "tileset", "palette", "terrain", "places", "goal", "shop", "reward",
        "roles", "stages", "text")
# 빼도 되는 칸: 이름 -> (안 적으면 들어가는 값, 그 뜻). 들어간 값은 만들 때 모두 알려 준다.
RULES = {"headcount": (.5, "사람이 한 명 늘 때마다 적이 혼자일 때 수의 절반씩 더 나온다"),
         "lives": (0, "모두 죽으면 바로 끝난다"), "rest": (0, "깨면 바로 다음 적이 온다"), "heal": (True, "단계마다 체력을 채운다"),
         "revive": (True, "죽은 사람도 다음 단계에 돌아온다"), "regroup": (True, "단계마다 시작 자리로 옮긴다"),
         "sight": ("arena", "싸우는 곳을 처음부터 밝힌다"), "mines": (False, "마인을 못 쓴다"), "start_ore": (0, "빈손으로 시작한다")}
MAY = {"players": (SEATS, f"사람 자리를 가장 많은 {SEATS}개로 한다"),
       "crew": ([{"role": "player", "count": 1}], "모두 player 한 기를 몬다"), "decor": ([], "장식이 없다"),
       "sounds": ({}, "소리가 없다"), "seed": (1, "바닥 무늬와 장식 자리의 번호")}
SOUNDS = ("start", "stage", "cleared", "retry", "failed", "victory")
SKY = 12                     # 나는 유닛의 경기장은 적이 오는 길에서 이만큼 안쪽이다(칸)
TOP = 255                    # 공업과 방업의 끝 단계. 키우는 것을 막지 않고 적을 세게 해서 맞춘다
LIMITS = {"hp": (1, 9999), "shields": (0, 9999), "armor": (0, 255), "damage": (1, 999), "bonus": (0, 99)}
KINDS = {"attack": "공업", "armor": "방업", "speed": "속업", "range": "사거리업"}
SELLS = {"heal": "체력 채우기", "life": "함께 쓰는 목숨 하나", "unit": "내 유닛 하나 더"}
HOWS = ("patrol", "hunt", "hold", "burrow")
GOALS = {"kill": (), "target": ("role",), "survive": ("seconds",)}
# 뼈대이거나 최소 품질이라 막지만, 사용자가 바라면 까닭을 적고 풀 수 있는 것
BEND = {"stand": "서서 쏘기만 해도 이긴다", "similar": "예시나 앞서 만든 맵과 닮았다", "plain": "아무것도 없는 빈 벌판이다",
        "few": "사람 자리를 남긴다", "cap": "공업이나 방업을 0단계에서 시작하지 않거나 255단계까지 안 연다"}


class Rejected(ValueError):
    """놀 수 없는 설계. {고칠 칸: 까닭들} 을 받아 칸별로 묶어 보여 준다."""

    def __init__(self, why: dict[str, list[str]]):
        super().__init__("이 설계로는 맵을 만들지 않습니다." + "".join(
            f"\n[{part}]" + "".join("\n- " + w for w in dict.fromkeys(rows)) for part, rows in why.items() if rows))
        self.why = why


# --- 읽기 ---

def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        design = json.load(f)
    design["_path"] = os.path.realpath(path)
    return prepare(design)


def prepare(design: dict) -> dict:
    """빠졌거나 모르는 칸을 거절하고, 안 적은 칸을 채우며 무엇을 채웠는지 _tell 에 적는다."""
    d, tell = copy.deepcopy(design), []
    why = [f"설계에 {k} 칸이 없습니다. NOTES 의 '설계 파일 형식'을 보세요" for k in NEED if k not in d] or check_shape(d)
    if why:
        raise Rejected({"설계 파일의 칸": why})
    rules = d.setdefault("rules", {})
    for row, table, name in ((rules, RULES, "rules."), (d, MAY, "")):
        for k, (value, means) in table.items():
            if k not in row:
                row[k] = copy.deepcopy(value)
                tell.append(f"{name}{k} 를 안 적었습니다: {means}")
    d.setdefault("bend", {})
    if len(d["crew"]) == 1:
        d["crew"] *= d["players"]
    d["shop"].setdefault("beacons", [])
    for row in d["shop"]["lines"]:
        row.setdefault("step", 0)
        row.setdefault("start", 0)
        row.setdefault("max", TOP if row["kind"] in ("attack", "armor") else 1)
    for s in d["stages"]:
        s.setdefault("start", "start")
        s.setdefault("goal", {"kind": "kill"})
        for f in s["foes"]:
            f.setdefault("at", "foe")
            f["at"] = [f["at"]] if isinstance(f["at"], str) else f["at"]
            f.setdefault("how", "patrol")
    d["_tell"] = tell
    return d


def check_shape(d: dict) -> list[str]:
    """빠졌거나 모르는 칸. 모르는 칸을 말없이 버리면 적은 값이 맵에 들어간 줄 안다."""
    out = []

    def keys(where, row, need, may=()):
        if not isinstance(row, dict):
            out.append(f"{where} 는 {{...}} 꼴이어야 합니다")
            return False
        out.extend(f"{where} 에 {k} 칸이 없습니다" for k in need if k not in row)
        out.extend(f"{where} 의 {k} 는 모르는 칸입니다. 쓸 수 있는 칸: {', '.join((*need, *may))}"
                   for k in row if k not in need and k not in may and k[0] != "_")
        return all(k in row for k in need)

    def number(where, v, low, high):
        if type(v) is not int or not low <= v <= high:
            out.append(f"{where} 는 {low}~{high} 사이 정수입니다(지금 {v})")

    def one_of(where, v, allowed):
        if v not in allowed:
            out.append(f"{where} 는 {', '.join(map(str, allowed))} 가운데 하나입니다(지금 {v})")

    keys("설계", d, NEED, (*MAY, "rules", "bend"))
    seats = d.get("players", SEATS)
    number("players", seats, 1, SEATS)
    number("tileset", d["tileset"], 0, 7)
    number("reward", d["reward"], 0, 999)
    if len(d["size"]) != 2 or any(v not in SIZES for v in d["size"]):
        out.append(f"size 는 {SIZES} 가운데서 두 수를 고릅니다")
    if keys("goal", d["goal"], ("skill", "win"), ("minutes", "people")):
        number("goal.people", d["goal"].get("people", 1), 1, SEATS)
        one_of("goal.skill", d["goal"]["skill"], balance.SKILLS)
        win = d["goal"]["win"]
        pair = lambda v, top: isinstance(v, list) and len(v) == 2 and 0 <= v[0] < v[1] <= top
        if not (win in balance.WINS if isinstance(win, str) else pair(win, 1)):
            out.append(f"goal.win 은 {', '.join(balance.WINS)} 이나 [낮은 확률, 높은 확률] 입니다")
        if not pair(d["goal"].get("minutes", [0, 1]), 600):
            out.append("goal.minutes 는 [짧게, 길게] 두 수(분)입니다")
    rules = d.get("rules", {})
    keys("rules", rules, (), RULES)
    for k, high in (("lives", 20), ("rest", 120), ("start_ore", 9999)):
        number(f"rules.{k}", rules.get(k, 0), 0, high)
    more = rules.get("headcount", .5)
    if more is not False and (type(more) not in (int, float) or not 0 < more <= 5):
        out.append(f"rules.headcount 는 0 보다 크고 5 까지인 수(혼자일 때 수의 몇 배씩 느는지)나 false(끔)입니다(지금 {more})")
    for k in ("heal", "revive", "regroup", "mines"):
        one_of(f"rules.{k}", rules.get(k, True), (True, False))
    one_of("rules.sight", rules.get("sight", "arena"), ("arena", "own"))
    keys("bend", d.get("bend", {}), (), BEND)
    out += [f"bend.{k} 에는 사용자가 바란 까닭을 글로 적습니다" for k, v in d.get("bend", {}).items() if not str(v).strip() or v is True]
    keys("sounds", d.get("sounds", {}), (), SOUNDS)
    for role, spec in d["roles"].items():
        keys(f"roles.{role}", spec, ("unit",), ("stats",))
        keys(f"roles.{role}.stats", spec.get("stats", {}), (), LIMITS)
        for k, v in spec.get("stats", {}).items():
            if k in LIMITS:
                number(f"roles.{role}.stats.{k}", v, *LIMITS[k])
    crew = d.get("crew", MAY["crew"][0])
    if len(crew) not in (1, seats):
        out.append(f"crew 는 한 줄(모두 같게)이거나 사람 수만큼({seats}줄) 적습니다")
    for i, row in enumerate(crew, 1):
        if keys(f"crew {i}번째", row, ("role", "count")):
            one_of(f"crew {i}번째 role", row["role"], d["roles"])
            number(f"crew {i}번째 count", row["count"], 1, 4)
    shop = d["shop"]
    lines = shop.get("lines", []) if keys("shop", shop, ("lines",), ("at", "size", "beacons")) else []
    if lines:
        keys("shop", shop, ("lines", "at", "size"), ("beacons",))
    for i, row in enumerate(lines, 1):
        if keys(f"shop.lines {i}번째", row, ("kind", "price"), ("step", "max", "start")):
            one_of(f"shop.lines {i}번째 kind", row["kind"], KINDS)
            for k, low in (("price", 0), ("step", 0), ("start", 0), ("max", row.get("start", 0) if type(row.get("start", 0)) is int else 0)):
                number(f"shop.lines {i}번째 {k}", row.get(k, low), low, 255 if k in ("start", "max") else 9999)
    if len({r.get("kind") for r in lines}) < len(lines):
        out.append("shop.lines 에 같은 kind 가 두 번 있습니다. 강화마다 한 줄입니다")
    if len(shop.get("beacons", [])) > 3:
        out.append("shop.beacons 는 셋까지입니다")
    for i, row in enumerate(shop.get("beacons", []), 1):
        if keys(f"shop.beacons {i}번째", row, ("sell", "price", "at")):
            one_of(f"shop.beacons {i}번째 sell", row["sell"], SELLS)
            number(f"shop.beacons {i}번째 price", row["price"], 1, 9999)
    if isinstance(d["terrain"], list):
        for i, op in enumerate(d["terrain"], 1):
            if op.get("draw") not in land.SHAPES:
                out.append(f"terrain {i}번째: draw 는 {', '.join(land.SHAPES)} 가운데 하나입니다")
            else:
                keys(f"terrain {i}번째({op['draw']})", op, ("draw", *land.SHAPES[op["draw"]], "with"), ("mirror",))
    for i, row in enumerate(d.get("decor", []), 1):
        keys(f"decor {i}번째", row, ("on", "count"), ("max",))
    if len(d["dilemmas"]) < 2 or not str(d["concept"]).strip():
        out.append("concept 한 문장과 dilemmas 두 가지 이상을 먼저 적으세요. 고민할 것이 없으면 재미가 없습니다")
    if not 1 <= len(d["stages"]) <= 40:
        out.append(f"단계는 1~40 개입니다(지금 {len(d['stages'])})")
    for n, s in enumerate(d["stages"], 1):
        if not keys(f"{n}단계", s, ("title", "tip", "foes"), ("start", "goal", "reward")):
            continue
        number(f"{n}단계 reward", s.get("reward", 0), 0, 999)
        for f in s["foes"] or [{}]:
            if not keys(f"{n}단계 foes", f, ("role", "count"), ("at", "how", "after", "grow")):
                continue
            number(f"{n}단계 {f['role']} count", f["count"], 1, 60)
            if type(f.get("grow", 0)) not in (int, float) or not 0 <= f.get("grow", 0) <= 5:
                out.append(f"{n}단계 {f['role']} grow 는 0~5 사이 수입니다(지금 {f['grow']})")
            one_of(f"{n}단계 {f['role']} how", f.get("how", "patrol"), HOWS)
            if f["role"] not in d["roles"]:
                out.append(f"{n}단계: 모르는 적 역할입니다: {f['role']}")
            after = f.get("after")
            if after is not None and (not isinstance(after, dict) or len(after) != 1 or next(iter(after)) not in ("seconds", "left")):
                out.append(f"{n}단계 {f['role']} after 는 {{\"seconds\": 초}} 나 {{\"left\": 남은 마리 수}} 입니다")
        goal = s.get("goal", {"kind": "kill"})
        if goal.get("kind") not in GOALS:
            out.append(f"{n}단계 goal.kind 는 {', '.join(GOALS)} 가운데 하나입니다")
        elif keys(f"{n}단계 goal", goal, ("kind", *GOALS[goal["kind"]])) and goal["kind"] == "survive":
            number(f"{n}단계 goal.seconds", goal["seconds"], 5, 300)
    return out


# --- 설계에서 읽어 내는 것 ---

def rewards(d: dict) -> list[int]:
    """단계마다 깼을 때 받는 돈."""
    return [s.get("reward", d["reward"]) for s in d["stages"]]


def waves(stage: dict) -> list[tuple[dict | None, list[dict]]]:
    """[(언제, 함께 나오는 적)]. 첫 번째는 단계가 열릴 때 나온다. 같은 때를 적은 줄은 함께 나온다."""
    out: list = []
    for f in sorted(stage["foes"], key=lambda f: f.get("after") is not None):
        when = f.get("after")
        same = next((rows for t, rows in out if t == when), None)
        same.append(f) if same is not None else out.append((when, [f]))
    return out


def amount(d: dict, f: dict, people: int) -> int:
    """사람이 people 명일 때 한 자리에 나오는 수. count 는 혼자일 때 수다. 보정을 끄면 몇 명이든 가득 찼을 때 수다."""
    rate = d["rules"]["headcount"]
    if rate is False:
        people, rate = d["players"], RULES["headcount"][0]
    return max(1, int(f["count"] * (1 + f.get("grow", rate) * (people - 1)) + .5))


def steps(d: dict, f: dict) -> list[tuple[int, int]]:
    """[(몇 명부터, 한 자리에 더 나올 수)]. 첫 줄은 늘 나오는 수다."""
    if d["rules"]["headcount"] is False:
        return [(1, amount(d, f, 1))]
    rows = [(1, amount(d, f, 1))] + [(n, amount(d, f, n) - amount(d, f, n - 1)) for n in range(2, d["players"] + 1)]
    return [r for r in rows if r[1]]


def field(d: dict, ground: land.Ground, start: str) -> set:
    """start 에서 시작하는 단계들의 경기장 칸. 모두 나는 유닛을 몰면 벽이 없으니 적이 오는 길의 둘레로 본다."""
    if not flying(d):
        return ground.region(d["places"][start])
    used = {start} | {a for s in d["stages"] if s["start"] == start for f in s["foes"] for a in f["at"]}
    (w, h), (ax, ay), out = d["size"], land.cell(d["places"][start]), set()
    for bx, by in (land.cell(d["places"][a]) for a in used if a in d["places"]):
        far = max(abs(bx - ax), abs(by - ay), 1)
        for k in range(0, far + 1, 2):
            x, y = ax + (bx - ax) * k // far, ay + (by - ay) * k // far
            out |= {(c, e) for c in range(max(0, x - SKY), min(w, x + SKY + 1)) for e in range(max(0, y - SKY), min(h, y + SKY + 1))}
    return out


def flying(d: dict) -> bool:
    """모는 유닛이 모두 나는가."""
    return all(c["role"] in d.get("_air", ()) for c in d["crew"])


def home(d: dict, beacon: dict) -> str:
    """비콘에서 산 유닛이 돌아갈 자리. 그 비콘이 있는 경기장의 시작 자리다."""
    starts = list(dict.fromkeys(s["start"] for s in d["stages"]))
    if len(starts) > 1:
        ground = land.make(d)[1]
        starts = [s for s in starts if tuple(beacon["at"]) in field(d, ground, s)] or starts
    return starts[0]


def sizes(d: dict) -> list[int]:
    """난이도를 재는 인원. 보정이 켜져 있으면 혼자, 절반, 가득이다."""
    full = d["players"]
    if "people" in d["goal"]:
        return [d["goal"]["people"]]
    return [full] if d["rules"]["headcount"] is False else sorted({1, (full + 1) // 2, full})


# --- 검사 ---

def check_rules(d: dict) -> list[str]:
    """숫자와 이름의 앞뒤가 맞는가."""
    out, foes = [], {f["role"] for s in d["stages"] for f in s["foes"]}
    if foes & {c["role"] for c in d["crew"]}:
        out.append("사람이 모는 역할이 적으로도 나옵니다. 능력치와 이름이 유닛 종류마다 하나이니 다른 유닛을 쓰세요")
    if d["goal"].get("people", 1) > d["players"]:
        out.append("goal.people 이 players 보다 많습니다")
    if d["players"] < SEATS and "few" not in d["bend"]:
        out.append(f"사람 자리를 {SEATS - d['players']}개 남겼습니다. players 를 빼거나 {SEATS} 로 하고 shop.at 과 crew 도 그만큼 적으세요. "
                   "사용자가 적은 인원을 바라거나 컨셉에 꼭 필요하면 bend.few 에 까닭을 적으세요")
    for r in d["shop"]["lines"]:
        if r["kind"] in ("attack", "armor") and (r["start"], r["max"]) != (0, TOP) and "cap" not in d["bend"]:
            out.append(f"{KINDS[r['kind']]}을 {r['start']}~{r['max']}단계로 막았습니다. start 와 max 를 빼면 0~{TOP} 입니다. 세지는 만큼 뒤 적을 세게 하세요. "
                       "사용자가 바라면 bend.cap 에 까닭을 적으세요")
        if balance.price(r, r["max"]) > 65535:
            out.append(f"{KINDS[r['kind']]} 값이 {r['max']}단계에서 65535 를 넘습니다. step 을 줄이세요")
    for n, s in enumerate(d["stages"], 1):
        for name in (s["start"], *[a for f in s["foes"] for a in f["at"]]):
            if name not in d["places"]:
                out.append(f"{n}단계: places 에 {name} 자리가 없습니다. 있는 것: {', '.join(d['places'])}")
        flow = waves(s)
        if flow[0][0] is not None:
            out.append(f"{n}단계: 처음에 나오는 적이 없습니다. after 를 안 적은 줄이 하나는 있어야 합니다")
        for f in s["foes"]:
            if f["how"] == "burrow" and d["roles"].get(f["role"], {}).get("unit") != "Zerg Lurker":
                out.append(f"{n}단계 {f['role']}: 묻힌 채 때리는 유닛은 Zerg Lurker 뿐입니다")
            if f["how"] != "burrow" and d["roles"].get(f["role"], {}).get("unit") == "Zerg Lurker":
                out.append(f"{n}단계 {f['role']}: 러커는 묻혀야 공격합니다. how 를 burrow 로 하세요")
        born = {}                               # 떼마다, 자리마다. 뒤에 오는 떼는 앞의 떼가 걸어 나간 뒤에 나온다
        for k, (_, rows) in enumerate(flow):
            for f in rows:
                for a in f["at"]:
                    born[k, a] = born.get((k, a), 0) + amount(d, f, d["players"])
        if max(born.values()) > 40:
            out.append(f"{n}단계: {d['players']}명이면 한 자리에서 {max(born.values())}마리가 나옵니다. 40마리가 넘으면 다 못 나오니 자리를 나누세요")
        if s["goal"]["kind"] == "target" and s["goal"]["role"] not in {f["role"] for f in s["foes"]}:
            out.append(f"{n}단계: 잡아야 할 {s['goal']['role']} 이 이 단계에 안 나옵니다")
    bad = [k for k in d["places"] if re.search(r'["\\]|^(hunt|Anywhere|(shop|spot|arena|eye)[\d_]*)$', k)]
    if bad:
        out.append(f"places 에 쓸 수 없는 이름입니다: {', '.join(bad)}")
    money = sum(rewards(d)[:-1]) + d["rules"]["start_ore"]
    sells = d["shop"]["lines"] or d["shop"]["beacons"]
    if money and not sells:
        out.append("미네랄을 주는데 살 것이 없습니다. reward 를 0 으로 하거나 shop 에 팔 것을 적으세요")
    if sells and not money and any(r["max"] > r["start"] for r in d["shop"]["lines"]):
        out.append("팔 것은 있는데 돈을 안 줍니다. reward 나 rules.start_ore 를 적으세요")
    if any(b["sell"] == "life" for b in d["shop"]["beacons"]) and not d["rules"]["lives"]:
        out.append("목숨을 파는데 rules.lives 가 0 입니다. 첫 목숨을 하나는 주세요")
    return out


def advice(d: dict) -> list[str]:
    """막을 일은 아니지만 알고 정해야 하는 것."""
    out = []
    if len({json.dumps(s["foes"], sort_keys=True) for s in d["stages"]}) < len(d["stages"]) * .8:
        out.append("같은 적 구성이 되풀이됩니다")
    if d["shop"]["beacons"]:
        out.append("비콘에서 산 것은 난이도 모의에 안 들어갑니다. 실제는 잰 것보다 조금 쉽습니다")
    if d["rules"]["mines"]:
        out.append("마인은 난이도 모의가 모릅니다. 실제는 잰 것보다 쉽습니다")
    if d["rules"]["headcount"] is False:
        out.append("인원 보정이 꺼져 있습니다. 혼자여도 가득 찬 인원만큼 적이 나옵니다")
    else:
        out.append("인원 보정이 켜져 있습니다. 남아 있는 사람이 많을수록 적의 수만 늘어납니다. 1단계는 "
                   + ", ".join(f"{n}명 {sum(amount(d, f, n) * len(f['at']) for f in d['stages'][0]['foes'])}마리" for n in range(1, d["players"] + 1)))
    for n, s in enumerate(d["stages"], 1):
        flow = waves(s)
        first = sum(amount(d, f, 1) * len(f["at"]) for f in flow[0][1])
        if len(flow) > 1 and "left" in flow[1][0] and flow[1][0]["left"] >= first:
            out.append(f"{n}단계: 혼자면 처음에 {first}마리뿐이라 다음 떼가 바로 나옵니다(after.left {flow[1][0]['left']})")
    if "people" in d["goal"]:
        out.append(f"난이도를 {d['goal']['people']}명일 때만 쟀습니다(goal.people). 빼면 혼자, 절반, 가득 찬 인원을 모두 잽니다")
    return out


def need_text(d: dict) -> dict[str, set]:
    """꼭 있어야 하는 글 -> 그 글에서만 쓰는 자리표."""
    out = {k: set() for k in TEXTS}
    out["stage_line"] = {"number", "title", "tip"}
    if d["rules"]["lives"]:
        out["retry"] = {"left"}
    if d["rules"]["rest"]:
        out["resting"] = set()
    for b in d["shop"]["beacons"]:
        out[f"sold_{b['sell']}"] = set()
    return out


def check_text(d: dict) -> tuple[list[str], list[str]]:
    """(거절할 것, 알려 줄 것)"""
    out, tell, text, need = [], [], d["text"], need_text(d)
    rows = [(k, text.get(k, "")) for k in need] + [("board", text.get("board", ""))] * ("board" in text)
    rows += [(f"forces.{k}", text.get("forces", {}).get(k, "")) for k in ("players", "foes")]
    rows += [(f"briefing[{i}]", v) for i, v in enumerate(text.get("briefing") or [""])]
    rows += [(f"names.{k}", v) for k, v in text.get("names", {}).items()]
    out += [f"text.{k} 는 모르는 칸입니다. 이 설계에 쓰는 글: {', '.join((*need, 'board', 'forces', 'briefing', 'names'))}"
            for k in text if k not in (*need, "board", "forces", "briefing", "names")]
    out += [f"text.names 의 {k} 는 roles 에 없습니다" for k in text.get("names", {}) if k not in d["roles"]]
    for i, s in enumerate(d["stages"], 1):
        rows += [(f"{i}단계 {k}", s.get(k, "")) for k in ("title", "tip")]
    for key, value in rows:
        plain = "".join(c for c in value if ord(c) >= 32).strip()
        if not plain:
            out.append(f"글: {key} 이 비었습니다")
        if re.search(r"[을를이가은는과와]\([을를이가은는과와]\)", value):
            out.append(f"글: {key} 에 조사를 둘 다 적었습니다. 받침에 맞게 하나만 쓰세요")
        if any(ord(c) < 32 and c not in COLORS for c in value):
            out.append(f"글: {key} 에 화면이 깨질 수 있는 조절 문자가 있습니다")
        left = set(re.findall(r"\{(\w*)\}", value)) - PLACEHOLDERS - need.get(key, set())
        if left:
            out.append(f"글: {key} 에 모르는 자리표가 있습니다: {', '.join(sorted(left))}")
        limit = LENGTH.get(key, 60 if key.endswith(("title", "tip")) else 160 if "briefing" in key else 90)
        if len(plain) > limit:
            out.append(f"글: {key} 이 {len(plain)}자로 깁니다({limit}자까지)")
    for key, wants in VIVID.items():
        for hue, what in wants:
            if hue not in text.get(key, ""):
                (out if key == "objectives" else tell).append(
                    f"글: {key} 에 색이 모자랍니다. {what}을 {HUES[hue]}으로 띄우고 \\u0002 로 돌아오세요")
    for key in ("title", "tip"):
        if f"{{{key}}}" not in text.get("stage_line", ""):
            out.append(f"글: stage_line 에 {{{key}}} 가 없어 다음 단계에 무엇이 오는지 안 보입니다")
    guide = text.get("objectives", "") + " ".join(text.get("briefing", []))
    sold = [r["kind"] for r in d["shop"]["lines"] if r["max"] > r["start"]]
    if sold and not any(w in guide for w in ("강화", "업그레이드", *KINDS.values())):
        out.append("글: 어디서 강화하는지 objectives 나 briefing 에 적으세요")
    for kind in ("speed", "range"):
        if kind in sold and KINDS[kind] not in guide:
            tell.append(f"글: {KINDS[kind]}을 어디서 하는지 안 적혀 있습니다")
    return out, tell


def check_terrain(d: dict, g: land.Ground, big: int, footprint) -> tuple[list[str], list[str]]:
    """(거절할 것, 알려 줄 것). big 은 가장 큰 유닛이 지나갈 너비(칸). footprint(칸 x, 칸 y, 건물) 은 건물이 덮는 칸이다."""
    out, tell, (w, h) = [], [], d["size"]
    air, flown = d.get("_air", set()), flying(d)
    walkers = {s["start"] for s in d["stages"] if not flown} | {a for s in d["stages"] for f in s["foes"] if f["role"] not in air for a in f["at"]}
    walkers |= {k for k in d["places"] if k not in {s["start"] for s in d["stages"]} | {a for s in d["stages"] for f in s["foes"] for a in f["at"]}}
    for name, (x, y, bw, bh) in d["places"].items():
        if x < 0 or y < 0 or x + bw > w or y + bh > h:
            return [f"places.{name} 이 맵 밖입니다"], tell
        if bw < 3 or bh < 3 or name in walkers and not all(g.walk[b][a] for a in range(x, x + bw) for b in range(y, y + bh)):
            out.append(f"places.{name} 은 3x3 칸 넘게, 못 걷는 칸이 없어야 합니다. 유닛이 한꺼번에 나옵니다")
    if out:
        return out, tell
    regions, seen = {}, set()
    for s in d["stages"]:
        if s["start"] not in regions:
            regions[s["start"]] = field(d, g, s["start"])
    for n, s in enumerate(d["stages"], 1):
        region, a = regions[s["start"]], land.cell(d["places"][s["start"]])
        roomy = land.wide(region, big)
        near = lambda c: next(((x, y) for x in range(c[0] - big + 1, c[0] + 1) for y in range(c[1] - big + 1, c[1] + 1)
                               if (x, y) in roomy), None)
        reach = land.flood(roomy, near(a)) if near(a) else {}
        # 걷는 적과 걷는 사람 사이에만 길이 있어야 한다. 어느 한쪽이 날면 만난다
        on_foot = {p for f in s["foes"] if f["role"] not in air and any(c["role"] not in air for c in d["crew"]) for p in f["at"]}
        for name in dict.fromkeys(p for f in s["foes"] for p in f["at"]):
            if (s["start"], name) in seen:
                continue
            seen.add((s["start"], name))
            b = land.cell(d["places"][name])
            if name in on_foot and b not in region:
                out.append(f"{n}단계: {s['start']} 와 {name} 사이에 길이 없습니다. 적을 못 만나면 단계가 안 끝납니다")
            elif name in on_foot and near(b) not in reach:
                out.append(f"{n}단계: {s['start']} 와 {name} 사이의 길이 {big}칸보다 좁아 큰 유닛이 낍니다")
            elif math.dist(a, b) < 10:
                out.append(f"{n}단계: {s['start']} 와 {name} 가 {math.dist(a, b):.0f}칸 떨어져 있어 나오자마자 맞습니다. 10칸 넘게 띄우세요")
            elif math.dist(a, b) < 25 and not d["rules"]["rest"]:
                tell.append(f"{s['start']} 와 {name} 가 {math.dist(a, b):.0f}칸입니다. 쉬는 시간도 없어 강화할 틈이 짧습니다")
    for name, region in regions.items():
        if len(region) < 300:
            out.append(f"{name} 의 경기장이 {len(region)}칸으로 좁아 빠질 곳이 없습니다. 300칸 넘게 하세요")
        kinds: dict = {}
        for x, y in region:
            kinds[g.kind[y][x]] = kinds.get(g.kind[y][x], 0) + 1
        solid = {(x, y) for y in range(-1, h + 1) for x in range(-1, w + 1)} - region
        inner, holes = solid - set(land.flood(solid, (-1, -1), corners=True)), 0
        while inner:                            # 장식이 막는 두세 칸은 벽으로 치지 않는다
            lump = set(land.flood(inner, next(iter(inner)), corners=True))
            inner -= lump
            holes = max(holes, len(lump))
        if flown:                               # 나는 유닛에는 벽도 높이도 없다. 바닥이 단조로운지만 본다
            holes = 0
        if max(kinds.values(), default=0) > .93 * len(region) and holes < 8:
            (tell if "plain" in d["bend"] else out).append(
                f"{name} 의 경기장이 한 가지 바닥뿐인 빈 벌판입니다. 다른 바닥으로 길과 발판을 칠하거나 벽, 장식을 두세요. "
                "사용자가 바라면 bend.plain 에 까닭을 적으세요")
        levels = [g.level[y][x] for x, y in region]
        if not flown and len(levels) - max(map(levels.count, set(levels)), default=0) > .05 * len(levels):
            tell.append(f"{name} 의 경기장에 높이가 다른 바닥이 있습니다. 낮은 데서 높은 데로 쏘면 절반쯤 빗나가는데 모의는 그것을 모릅니다")
        if holes >= 8:
            tell.append(f"{name} 의 경기장에 벽이나 기둥이 있습니다. 끼고 도는 싸움이라 모의가 덜 정확합니다")
    if g.shut > .8:
        out.append(f"못 걷는 칸이 {g.shut:.0%} 입니다. 너무 많으면 게임이 튕길 수 있으니 80% 밑으로 줄이세요")
    if flown and {(x + a, y + b) for x, y in d["shop"].get("at", []) for a in range(d["shop"]["size"][0]) for b in range(d["shop"]["size"][1])} & set().union(*regions.values()):
        out.append(f"shop.at 이 경기장과 겹칩니다. 나는 유닛의 경기장은 적이 오는 길에서 {SKY}칸까지입니다. 건물을 더 떼어 놓으세요")
    if d["decor"] and g.decor < sum(r["count"] for r in d["decor"]) * .6:
        tell.append(f"장식이 {g.decor}개만 놓였습니다. 그 바닥이 좁거나 max 가 작습니다")
    out += _check_shops(d, g, footprint)
    every = set().union(*regions.values())
    for i, b in enumerate(d["shop"]["beacons"], 1):
        x, y = b["at"]
        if not {(x + a, y + c) for a in (-1, 0, 1) for c in (-1, 0, 1)} <= every:
            out.append(f"shop.beacons {i}번째: 경기장 안에 벽 없이 3x3 칸이 있어야 합니다")
        elif max(abs(a - c) for a, c in zip((x, y), land.cell(d["places"][home(d, b)]))) < 5:
            out.append(f"shop.beacons {i}번째: 시작 자리와 너무 가깝습니다. 사고 나서 돌아간 자리가 비콘에 닿으면 또 사집니다. 5칸 넘게 떼세요")
    return out, tell


# --- 강화 건물 ---

LABS = {7: ("Terran Engineering Bay", "Terran Science Facility"), 0: ("Terran Engineering Bay", "Terran Science Facility"),
        8: ("Terran Armory", "Terran Science Facility"), 1: ("Terran Armory", "Terran Science Facility"),
        13: ("Protoss Forge", "Protoss Templar Archives"), 5: ("Protoss Forge", "Protoss Templar Archives"),
        10: ("Zerg Evolution Chamber", "Zerg Hive"), 11: ("Zerg Evolution Chamber", "Zerg Hive"),
        3: ("Zerg Evolution Chamber", "Zerg Hive"),
        9: ("Terran Armory", "Terran Science Facility"), 2: ("Terran Armory", "Terran Science Facility"),
        14: ("Protoss Cybernetics Core", "Protoss Fleet Beacon"), 6: ("Protoss Cybernetics Core", "Protoss Fleet Beacon"),
        12: ("Zerg Spire", "Zerg Hive"), 4: ("Zerg Spire", "Zerg Hive")}      # 강화 번호 -> (연구하는 건물, 둘째 단계부터 필요한 건물)
# 유닛마다 듣는 속업·사거리업: (번호, 건물, 있어야 하는 건물, 속도 배 또는 늘어나는 사거리). OpenBW 의 표와 같다
EXTRA = {("Terran Vulture", "speed"): (17, "Terran Machine Shop", None, 1.5), ("Jim Raynor (Vulture)", "speed"): (17, "Terran Machine Shop", None, 1.5),
         ("Terran Marine", "range"): (16, "Terran Academy", None, 32), ("Protoss Dragoon", "range"): (33, "Protoss Cybernetics Core", None, 64),
         ("Protoss Zealot", "speed"): (34, "Protoss Citadel of Adun", None, 1.5), ("Zerg Hydralisk", "speed"): (29, "Zerg Hydralisk Den", None, 1.5),
         ("Zerg Hydralisk", "range"): (30, "Zerg Hydralisk Den", None, 32), ("Zerg Zergling", "speed"): (27, "Zerg Spawning Pool", None, 1.5),
         ("Zerg Ultralisk", "speed"): (53, "Zerg Ultralisk Cavern", None, 1.5), ("Protoss Scout", "speed"): (42, "Protoss Fleet Beacon", None, 1.33)}
FEET = {"Terran Engineering Bay": (4, 3), "Terran Science Facility": (4, 3), "Terran Armory": (3, 2), "Terran Machine Shop": (2, 2),
        "Terran Academy": (3, 2), "Protoss Forge": (3, 2), "Protoss Templar Archives": (3, 2), "Protoss Cybernetics Core": (3, 2),
        "Protoss Citadel of Adun": (3, 2), "Protoss Pylon": (2, 2), "Zerg Evolution Chamber": (3, 2), "Zerg Hive": (4, 3),
        "Zerg Hydralisk Den": (3, 2), "Zerg Spawning Pool": (3, 2),
        "Protoss Fleet Beacon": (3, 2), "Zerg Spire": (2, 2), "Zerg Ultralisk Cavern": (3, 2)}
FACILITY = "Terran Science Facility"      # 띄울 수 있어 경기장으로 몰고 올 수 있다


def upgrades(d: dict, i: int) -> dict[int, dict]:
    """i 번째 사람이 살 수 있는 강화 번호 -> shop 의 줄. 그 유닛에 안 듣는 줄은 빠진다."""
    lab, unit, out = d["_labs"][i], d["roles"][d["crew"][i]["role"]]["unit"], {}
    for row in d["shop"]["lines"]:
        at = lab.get(row["kind"]) if row["kind"] in ("attack", "armor") else EXTRA.get((unit, row["kind"]), (None,))[0]
        if at is not None:
            out[at] = row
    return out


def buildings(d: dict, i: int) -> list[tuple[str, int, int]]:
    """i 번째 사람에게 놓을 건물과 자리. 쓰는 강화에 필요한 것만 칸 안에 왼쪽부터 줄지어 놓는다."""
    unit, want = d["roles"][d["crew"][i]["role"]]["unit"], []
    for at, row in upgrades(d, i).items():
        if row["max"] <= row["start"]:
            continue
        lab, more = LABS[at] if at in LABS else EXTRA[unit, row["kind"]][1:3]
        want += [lab] + [more] * bool(more and row["max"] > 1)
    if any(n.startswith("Protoss") for n in want):
        want.insert(0, "Protoss Pylon")
    if not want:
        return []
    (x0, y0), (w, _) = d["shop"]["at"][i], d["shop"]["size"]
    out, x, y, tall = [], x0 + 1, y0 + 1, 0
    for name in dict.fromkeys(want):
        fw, fh = FEET[name]
        if x + fw > x0 + w - 1 and x > x0 + 1:
            x, y, tall = x0 + 1, y + tall + 1, 0
        out.append((name, x + fw // 2, y + fh // 2))
        x, tall = x + fw + 1, max(tall, fh)
    return out


def _check_shops(d: dict, g: land.Ground, footprint) -> list[str]:
    out, used, (w, h) = [], set(), d["size"]
    if not any(buildings(d, i) for i in range(d["players"]) if len(d["shop"].get("at", [])) > i or not d["shop"]["lines"]):
        if d["shop"]["lines"] and any(r["max"] > r["start"] for r in d["shop"]["lines"]):
            out.append("shop.at 이 사람 수보다 적거나, 모는 유닛에 듣는 강화가 없습니다")
        return out
    if len(d["shop"]["at"]) < d["players"]:
        return [f"shop.at 이 {len(d['shop']['at'])}개로 사람 수보다 적습니다"]
    walked = set() if flying(d) else set().union(*(g.leaks(d["places"][s["start"]]) for s in {s["start"]: s for s in d["stages"]}.values()))
    sw, sh = d["shop"]["size"]
    for i, (x, y) in enumerate(d["shop"]["at"][:d["players"]], 1):
        box = {(a, b) for a in range(x, x + sw) for b in range(y, y + sh)}
        if any(not (0 <= a < w and 0 <= b < h) for a, b in box):
            out.append(f"shop.at {i}번째가 맵 밖입니다")
            continue
        if box & walked:
            out.append(f"shop.at {i}번째가 경기장과 이어집니다. 벽으로 막거나 떼어 놓으세요")
        if box & used:
            out.append(f"shop.at {i}번째가 다른 사람 자리와 겹칩니다")
        used |= box
        feet = [c for name, bx, by in buildings(d, i - 1) for c in footprint(bx, by, name)]
        if not set(feet) <= box:
            out.append(f"shop.size {sw}x{sh} 에 건물이 다 안 들어갑니다. 넓히세요")
    for kind in {r["kind"] for r in d["shop"]["lines"]}:
        if not any(row["kind"] == kind for i in range(d["players"]) for row in upgrades(d, i).values()):
            out.append(f"shop.lines: {KINDS[kind]}이 듣는 유닛을 아무도 안 몹니다. 줄을 빼세요")
    return out


# --- 베꼈는지 ---

def check_fresh(d: dict, folder: str, others=()) -> list[str]:
    """예시나 앞서 만든 설계와 닮았는지. 예시 파일 자체는 괜찮다."""
    out, mine = [], d.get("_path", "")
    lines = lambda v: {re.sub(r"\W", "", x) for x in _strings(v) if len(re.sub(r"\W", "", x)) > 5}
    boxes = lambda v: {tuple(b) for b in v["places"].values()} | {tuple(a) for a in v["shop"].get("at", [])}
    foes = lambda v: {str(sorted((v["roles"][f["role"]]["unit"], f["count"]) for f in s["foes"]
                                 if f["role"] in v["roles"])) for s in v["stages"]}
    ops = lambda v: {json.dumps(o, sort_keys=True) for o in v["terrain"] if isinstance(o, dict)}   # 파이썬 지형은 견주지 않는다
    paths = [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if n.endswith(".json")]
    for path in [*(paths if os.path.dirname(mine) != os.path.realpath(folder) else []), *others]:
        if os.path.realpath(path) == mine:
            continue
        with open(path, encoding="utf-8") as f:
            other = json.load(f)
        same = [label for label, take in (
            ("글", lambda v: lines([v["text"], [[s["title"], s["tip"]] for s in v["stages"]]])),
            ("자리", boxes), ("단계의 적 구성", foes), ("지형", ops))
            if len(take(d) & take(other)) > .4 * max(1, min(len(take(d)), len(take(other))))]
        if same:
            out.append(f"{os.path.basename(path)} 와 {', '.join(same)}이 40% 넘게 같습니다. 새로 설계하세요. "
                       "사용자가 일부러 비슷하게 해 달라면 bend.similar 에 까닭을 적으세요")
    return out


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, (dict, list)):
        for x in v.values() if isinstance(v, dict) else v:
            yield from _strings(x)
