"""선택 항목: 설계의 options 에 적은 것만 켜진다. 없으면 맵이 바이트까지 그대로다.

supplies  사 두고 쓰는 소모품. 강화 점수로 사서 배에 두었다가, 쓰는 자리로 보내면 어디에 있든 듣는다
mates     동료 고용. 강화 점수로 사고, 영웅 곁을 못 떠나며, 영웅이 죽으면 함께 사라진다

값을 치르는 돈은 강화 점수(미네랄)다. 번 점수는 경험치로 세고, 여기서 쓴 점수는 owed 에 따로 센다. 살 때
경험치를 빼지 않으므로 강화 점수가 두 번 나오거나 진화가 늦어지지 않는다. 강화 점수를 다 받고 진화도 끝난 뒤에
더 번 경험치는 owed 만큼만 강화 점수로 되돌려 준다. 그래서 강화를 모두 더한 수는 뼈대와 같고, 많이 샀다고 판이
막히지도 않는다. 되돌릴 때는 경험치를 빼지만 어느 문턱보다도 높은 데서만 빼서 이미 센 것이 달라지지 않는다.
"""
from __future__ import annotations

import json
import math
import re

ME = "Current Player"
# 소모품을 나타내는 유닛. 무기도 일꾼 단추도 합체도 없고, 두면 제자리에 서 있는 것만 골랐다
CARRIERS = ("Protoss Dark Archon", "Zerg Defiler", "Unclean One (Defiler)", "Terran Civilian")
BEACONS = ("Zerg Beacon", "Terran Beacon", "Protoss Beacon")
ROOM = 4                      # 쓰는 자리와 보관하는 자리 둘레로 소모품이 돌아다닐 칸
DONE = 9                      # order 의 끝자리: 샀거나 거절당했다. 자리를 벗어나야 다시 산다

KINDS = {
    "supplies": ({"bag", "use", "beacon", "sign", "max", "rest", "items", "text"}, ("guide", "goal", "bought", "poor", "full", "back", "rest")),
    "mates": ({"beacon", "sign", "leash", "kinds", "text"}, ("guide", "goal", "bought", "poor", "full", "back"))}
ITEM = {"id", "effect", "unit", "name", "price", "pad", "used"}
CALL = {"unit", "name", "hp", "armor", "damage", "shields", "count", "seconds", "over"}
KIND = {"id", "unit", "name", "hp", "armor", "damage", "shields", "price", "max", "pad"}


# --- 읽기 ---

def merge(design: dict, piece: dict) -> dict:
    """설계에 선택 항목 조각을 얹는다."""
    if set(piece) != {"options"}:
        raise ValueError("--options 파일에는 options 칸 하나만 적습니다")
    if "options" in design:
        raise ValueError("설계에 이미 options 가 있습니다. 한쪽에만 적으세요")
    return {**piece, **design}


def on(design: dict) -> dict:
    return design.get("options") or {}


def items(design: dict) -> list[dict]:
    return on(design).get("supplies", {}).get("items", [])


def calls(design: dict) -> list[dict]:
    return [i for i in items(design) if i["effect"] == "call"]


def kinds(design: dict) -> list[dict]:
    return on(design).get("mates", {}).get("kinds", [])


def followers(design: dict) -> list[tuple[str, dict, int]]:
    """영웅 곁에서 싸우는 것: (어디에 적힌 것인지, 설정, 한 사람이 거느리는 수)."""
    return ([(f"options.mates {k['id']}", k, k["max"]) for k in kinds(design)]
            + [(f"options.supplies {i['id']}.call", i["call"], i["call"]["count"]) for i in calls(design)])


def goods(design: dict) -> list[dict]:
    """파는 것 모두. spot 은 산 것이 나오는 로케이션이다."""
    opt = on(design)
    return ([{**i, "max": opt["supplies"]["max"], "spot": "shelf", "text": opt["supplies"]["text"], "safe": True} for i in items(design)]
            + [{**k, "spot": f"shop {k['id']}", "text": opt["mates"]["text"], "safe": False} for k in kinds(design)])


def tag(good: dict) -> str:
    """값을 붙인 이름. 비콘 옆 견본의 이름으로 쓴다. 누르면 사기 전에 값이 보인다."""
    return f"{good['name']} {good['price']}점"


def signs(design: dict) -> dict[str, str]:
    """비콘 유닛 -> 보일 이름."""
    return {o["beacon"]: o["sign"] for o in on(design).values()}


def places(design: dict) -> list[str]:
    """영웅이 서 있는지 따로 재는 자리. 동료가 대신 밟으면 안 되는 곳이다."""
    if not followers(design):
        return []
    n = range(1, len(design["disks"]) + 1)
    return ["upgrade"] + [f"disk {i}" for i in n] + [f"air {i}" for i in n] + [f"shop {g['id']}" for g in goods(design)]


def full(design: dict) -> int:
    """강화 점수도 다 받고 진화도 끝난 경험치. 이보다 더 번 것만 되돌려 주는 데 쓴다."""
    return max(design["growth"]["points"] * design["growth"]["point_every"], design["growth"]["evolve"][-1])


def slots(design: dict) -> list[str]:
    """사람마다 따로 적는 값의 이름."""
    if not on(design):
        return []
    return (["order", "owed"] + ["quiet"] * bool(items(design)) + [f"called {i['id']}" for i in calls(design)]
            + [f"on {p}" for p in places(design)])


def units(design: dict) -> set[str]:
    return ({g["unit"] for g in goods(design)} | {s["unit"] for _, s, _ in followers(design)} | set(signs(design)))


def pocket(design: dict) -> int:
    """처음 몸으로 있는 동안 버는 강화 점수."""
    return (design["growth"]["evolve"][0] - 1) // design["growth"]["point_every"]


def early(design: dict) -> list[tuple[int, int]]:
    """첫 진화 전에 번 강화 점수로 살 수 있는 것: (회복 소모품 수, 동료와 부른 병력의 체력 합) 의 조합들."""
    out = {(0, 0): pocket(design)}                 # 조합 -> 남는 점수
    for g in goods(design):
        extra = g.get("call", g)
        gain = (1, 0) if g.get("effect") == "heal" else (0, (extra["hp"] + extra.get("shields", 0)) * extra.get("count", 1))
        for (heals, decoy), left in list(out.items()):
            for n in range(1, min(g["max"], left // g["price"]) + 1):
                key = heals + n * gain[0], decoy + n * gain[1]
                out[key] = max(out.get(key, 0), left - n * g["price"])
    return list(out)


# --- 거르기 ---

def shape(design: dict) -> list[str]:
    """빠진 칸, 모르는 이름, 폭을 벗어난 값. 여기를 지나야 나머지 함수가 안심하고 읽는다."""
    if "options" not in design:
        return []
    opt, bad, ids = design["options"], [], []
    if not isinstance(opt, dict) or not opt:
        return [f"options 는 {', '.join(KINDS)} 가운데 켤 것을 적는 칸입니다. 안 쓰려면 칸째 빼세요"]

    def fields(where, row, allow, spare=()):
        if not isinstance(row, dict):
            bad.append(f"{where}: {{이름: 값}} 꼴로 적으세요")
            return False
        bad.extend(f"{where}: {k} 가 없습니다" for k in sorted(allow - set(row) - set(spare)))
        more = sorted(set(row) - allow)
        if more:
            bad.append(f"{where}: 모르는 칸입니다: {', '.join(more)}. 쓸 수 있는 것: {', '.join(sorted(allow))}")
        return not more and allow - set(spare) <= set(row)

    def number(where, row, key, low, high, why=""):
        v = row[key]
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            bad.append(f"{where}.{key}: {low}~{high} 의 정수로 적으세요(지금 {v}){why}")

    def spot(where, row, key):
        v = row[key]
        if not (isinstance(v, list) and len(v) == 2 and all(isinstance(n, int) and not isinstance(n, bool) for n in v)
                and 0 <= v[0] < design["size"][0] and 0 <= v[1] < design["size"][1]):
            bad.append(f"{where}.{key}: 맵 안의 타일 [x, y] 로 적으세요")

    def words(where, row, keys):
        bad.extend(f"{where}.{k}: 글이 비었습니다" for k in keys if not (isinstance(row.get(k), str) and row[k].strip()))

    def named(where, row, key="id"):
        if not re.fullmatch(r"[a-z0-9_]+", str(row[key])):
            bad.append(f"{where}.{key}: 영어 소문자로 적으세요")
        ids.append(row[key])

    def body(where, row):
        number(where, row, "hp", 1, 9999)
        number(where, row, "armor", 0, 50)
        for k in ("damage", "shields"):
            if k in row:
                number(where, row, k, 1, 9999)
        words(where, row, ["name"])

    def listed(where, rows, top):
        if isinstance(rows, list) and 1 <= len(rows) <= top:
            return True
        bad.append(f"{where}: 1~{top}개를 목록으로 적으세요")
        return False

    for name, row in opt.items():
        where = f"options.{name}"
        if name not in KINDS:
            bad.append(f"{where}: 모르는 선택 항목입니다. 쓸 수 있는 것: {', '.join(KINDS)}")
            continue
        allow, texts = KINDS[name]
        if not fields(where, row, allow) or not fields(f"{where}.text", row["text"], set(texts)):
            continue
        words(f"{where}.text", row["text"], texts)
        words(where, row, ["sign"])
        if row["beacon"] not in BEACONS:
            bad.append(f"{where}.beacon: {', '.join(BEACONS)} 가운데 하나로 적으세요")
        if name == "supplies":
            spot(where, row, "bag")
            spot(where, row, "use")
            number(where, row, "max", 1, 3, ". 많이 쌓아 두면 죽을 일이 없어집니다")
            number(where, row, "rest", 15, 180, ". 짧으면 잇달아 써서 안 죽습니다")
            if not listed(f"{where}.items", row["items"], 2):
                continue
            for i, item in enumerate(row["items"]):
                at = f"{where}.items[{i}]"
                called = isinstance(item, dict) and item.get("effect") == "call"
                if not fields(at, item, ITEM | ({"call"} if called else set())):
                    continue
                named(at, item)
                spot(at, item, "pad")
                number(at, item, "price", 1, 12)
                words(at, item, ("name", "used"))
                if item["effect"] not in ("heal", "call"):
                    bad.append(f"{at}.effect: heal(다 낫는다)이나 call(잠깐 싸울 병력이 곁에 나온다)로 적으세요")
                if item["unit"] not in CARRIERS:
                    bad.append(f"{at}.unit: {item['unit']} 은 소모품을 나타낼 유닛으로 못 씁니다. 무기나 일꾼 단추가 있거나 저 혼자 "
                               f"돌아다닙니다. 쓸 수 있는 것: {', '.join(CARRIERS)}")
                if called and fields(f"{at}.call", item["call"], CALL, ("damage", "shields")):
                    body(f"{at}.call", item["call"])
                    number(f"{at}.call", item["call"], "count", 1, 4)
                    number(f"{at}.call", item["call"], "seconds", 10, 90)
                    words(f"{at}.call", item["call"], ["over"])
        else:
            number(where, row, "leash", 4, 9, ". 넓으면 영웅은 뒤에 있고 동료만 사냥합니다")
            if not listed(f"{where}.kinds", row["kinds"], 2):
                continue
            for i, kind in enumerate(row["kinds"]):
                at = f"{where}.kinds[{i}]"
                if not fields(at, kind, KIND, ("damage", "shields")):
                    continue
                named(at, kind)
                spot(at, kind, "pad")
                body(at, kind)
                number(at, kind, "price", 1, 12)
                number(at, kind, "max", 1, 3, ". 많으면 영웅이 아니라 병력을 모는 놀이가 됩니다")
    if len(set(ids)) != len(ids):
        bad.append("options: id 가 겹칩니다")
    if re.search(r"을\(를\)|이\(가\)|은\(는\)|과\(와\)|\(으\)로", json.dumps(opt, ensure_ascii=False)):
        bad.append("options 의 글에 을(를) 같은 조사가 있습니다. {이름|을} 로 적으면 받침을 보고 고릅니다")
    return bad


def spots(design: dict) -> dict[str, list]:
    """새로 쓰는 자리: 로케이션 이름 -> 타일."""
    opt = on(design)
    out = {f"shop {g['id']}": g["pad"] for g in goods(design)}
    if "supplies" in opt:
        out.update(shelf=opt["supplies"]["bag"], use=opt["supplies"]["use"])
    return out


def bag(design: dict) -> tuple[int, int, int, int]:
    """소모품이 머무는 네모(타일). 벗어나면 되돌린다."""
    a, b = on(design)["supplies"]["bag"], on(design)["supplies"]["use"]
    return min(a[0], b[0]) - ROOM + 1, min(a[1], b[1]) - ROOM + 1, max(a[0], b[0]) + ROOM, max(a[1], b[1]) + ROOM


def clash(design: dict, stats: dict, known: dict) -> list[str]:
    """뼈대나 다른 항목과 부딪치는 것. 유닛 종류와 무기가 겹치는지는 design.parts 가 함께 본다."""
    opt, bad, ship, grow = on(design), [], design["ship"], design["growth"]
    if not opt:
        return bad
    ways = {"items": "options.supplies", "kinds": "options.mates"}
    for key, rows in (("items", items(design)), ("kinds", kinds(design))):
        for row in rows:
            if row["price"] > grow["points"] / 3:
                bad.append(f"{ways[key]} {row['id']}: 값이 {row['price']}점인데 한 판에 받는 강화 점수가 {grow['points']}점뿐입니다. "
                           "3분의 1 아래로 낮추세요")
    for where, spec, _ in followers(design):
        name = spec["unit"]
        if name in stats and (name not in known or stats[name]["flyer"]):
            bad.append(f"{where}: {name} 은 못 씁니다. data/units.json 의 지상 유닛에서 고르세요. 나는 동료는 성큰이 못 때려 혼자 다 부숩니다")
    if sum(k["max"] for k in kinds(design)) > 3:
        bad.append("options.mates: 한 사람이 거느리는 동료는 모두 더해 3명까지입니다")
    mine = {c.get("beacon", "Terran Beacon") for c in design["classes"]}
    for name, row in opt.items():
        if row["beacon"] in mine:
            bad.append(f"options.{name}.beacon: 직업 비콘과 같은 {row['beacon']} 입니다. 출발할 때 직업 비콘을 모두 치우니 다른 것으로 바꾸세요")
    if len({(o["beacon"], o["sign"]) for o in opt.values()}) != len({o["beacon"] for o in opt.values()}):
        bad.append("options: 같은 비콘에 이름(sign)이 둘입니다. 이름은 유닛 종류마다 하나뿐이니 이름을 맞추거나 비콘을 바꾸세요")
    for i in calls(design):
        if i["call"]["seconds"] > opt["supplies"]["rest"]:
            bad.append(f"options.supplies {i['id']}: call.seconds 가 rest 보다 깁니다. 부른 병력이 남은 채 또 부르게 됩니다")
    # 자리. 서로, 그리고 배의 다른 자리와 겹치면 엉뚱한 것이 일어난다
    old = {f"ship.{k}": ship[k] for k in ("start", "evolve", "upgrade", "store")}
    old.update({f"classes {c['id']}.pad": c["pad"] for c in design["classes"]})
    new = spots(design)
    for a, at in new.items():
        if math.dist(at, ship["at"]) > ship["radius"] * 1.2:
            bad.append(f"options 의 {a} 자리 {at} 가 배에서 너무 멉니다. 회복하는 곳 안(배에서 {ship['radius'] * 1.2:.0f}칸)에 두세요")
        for b, other in {**old, **{k: v for k, v in new.items() if k > a}}.items():
            if math.dist(at, other) < 4:
                bad.append(f"options 의 {a} 자리와 {b} 자리가 {math.dist(at, other):.0f}칸 거리입니다. 4칸 넘게 띄우세요")
    if "supplies" in opt:
        gap, box = math.dist(opt["supplies"]["bag"], opt["supplies"]["use"]), bag(design)
        if gap > 9:
            bad.append("options.supplies: bag 과 use 는 9칸 안에 두세요. 급할 때 쓰는 것이라 멀면 늦습니다")
        for name, at in {**old, **{k: v for k, v in new.items() if k.startswith("shop")}}.items():
            if box[0] - 1 <= at[0] <= box[2] + 1 and box[1] - 1 <= at[1] <= box[3] + 1:
                bad.append(f"options.supplies: 소모품을 두는 곳(타일 {box[0]},{box[1]}~{box[2]},{box[3]})에 {name} 이 들어 있습니다. "
                           "소모품이 대신 밟으니 떼어 놓으세요")
    return bad


# --- 자리 ---

def lay(design: dict, yard, box, centre, keep: int):
    """비콘과 진열품, 로케이션. (유닛 줄, 로케이션)."""
    put, boxes, opt = [], {}, on(design)
    if not opt:
        return put, boxes
    sx, sy = design["ship"]["at"]
    for name, at in spots(design).items():
        yard.reserve(at[0] - 1, at[1] - 1, 3, 3)
        boxes[name] = box(at, 3, 2)
    for key, rows in (("supplies", items(design)), ("mates", kinds(design))):
        for row in rows:
            x, y = row["pad"]
            away = math.atan2(y - sy, x - sx)
            look = (x + round(2.2 * math.cos(away)), y + round(2.2 * math.sin(away)))
            yard.reserve(look[0], look[1], 1, 1)
            put += [(opt[key]["beacon"], *centre((x, y)), keep, False), (row["unit"], *centre(look), keep, True)]
    if "supplies" in opt:
        put.append((opt["supplies"]["beacon"], *centre(opt["supplies"]["use"]), keep, False))
        a = bag(design)
        boxes["bag"] = tuple(max(0, v * 32) for v in a)
        boxes["use"] = box(opt["supplies"]["use"], 3, 2)
    if followers(design):
        wide = 2 * opt["mates"]["leash"] if "mates" in opt else 14
        boxes["near"] = box(design["ship"]["start"], wide)
    return put, boxes


# --- 트리거 ---

def lines(design: dict) -> list[tuple[dict, dict]]:
    """(글 묶음, 채울 값): 켠 항목마다 한 줄."""
    out = []
    for key, o in on(design).items():
        rows = o["items"] if key == "supplies" else o["kinds"]
        out.append((o["text"], {"goods": ", ".join(tag(r) for r in rows), "sign": o["sign"],
                                "max": o.get("max", sum(r.get("max", 0) for r in rows)), "rest": o.get("rest", 0)}))
    return out


class Shop:
    """rules.triggers 안에서 쓰는 트리거 묶음. 조건과 동작을 적는 함수는 rules 것을 받아 쓴다."""

    def __init__(self, design, add, people, tell, my, put, at, has, ready, secs):
        self.g, self.add, self.people, self.tell = design, add, people, tell
        self.my, self.put, self.at, self.has, self.ready, self.secs = my, put, at, has, ready, secs
        self.watched = set(places(design))

    def here(self, spot):
        """영웅이 그 자리에 있다. 동료가 없는 설계에서는 사람 유닛이 영웅뿐이라 그대로 센다."""
        return self.my(f"on {spot}", "Exactly", 1) if spot in self.watched else self.at(spot)

    def away(self, spot):
        return self.my(f"on {spot}", "Exactly", 0) if spot in self.watched else self.at(spot, "Exactly", 0)

    def leave(self):
        """영웅이 죽을 때 함께 치울 것."""
        gone = sorted({g["unit"] for g in goods(self.g)} | {s["unit"] for _, s, _ in followers(self.g)})
        return [f'Remove Unit("{ME}", "{u}")' for u in gone]

    def start(self):
        for text, kw in lines(self.g):
            self.add(self.people, self.ready, [self.tell(text["guide"], **kw)], keep=False)

    def track(self, bodies):
        """영웅만 골라 어디 있는지 적고, near 로케이션을 영웅에게 붙인다. bodies: (직업 번호, 단계, 유닛, 나는가)."""
        if not self.watched:
            return
        self.add(self.people, ["Always()"], [self.put(f"on {p}", "Set To", 0) for p in places(self.g)])
        for n, k, unit, flyer in bodies:
            mine = [*self.ready, self.my("class", "Exactly", n), self.my("stage", "Exactly", k)]
            self.add(self.people, mine + [self.has(unit)], [f'Move Location("{ME}", "{unit}", "Anywhere", "near")'])
            for p in places(self.g):
                # 나는 직업은 air 자리로만, 걷는 직업은 disk 자리로만 디스크를 집는다
                if not p.startswith("disk" if flyer else "air"):
                    self.add(self.people, mine + [self.at(p, unit=unit)], [self.put(f"on {p}", "Set To", 1)])

    def follow(self):
        """영웅에게서 멀어진 동료를 곁으로 부른다. 영웅이 물 위라 설 데가 없으면 배로 돌려보낸다."""
        for _, s, most in followers(self.g):
            for n in range(1, most + 1):
                for spot in ("near", "start"):
                    self.add(self.people, [*self.ready, self.has(s["unit"], "Exactly", n), self.at("near", "At most", n - 1, unit=s["unit"])],
                             [f'Move Unit("{ME}", "{s["unit"]}", All, "Anywhere", "{spot}")'])

    def sell(self):
        for m, g in enumerate(goods(self.g), 1):
            shop, unit, kw = f"shop {g['id']}", g["unit"], {"name": g["name"], "price": g["price"], "max": g["max"]}
            order = lambda n: self.my("order", "Exactly", n)
            coins = lambda how, n: f'Accumulate("{ME}", {how}, {n}, ore)'
            stand = [*self.ready, self.here(shop), order(0)]
            for j in range(g["max"]):
                # 정말 나온 것을 본 다음에 값을 치른다. 자리가 막혀 안 나왔으면 돈이 안 든다
                self.add(self.people, stand + [coins("At least", g["price"]), self.has(unit, "Exactly", j)],
                         [f'Create Unit("{ME}", "{unit}", 1, "{g["spot"]}")', self.put("order", "Set To", 10 * m + j)])
                self.add(self.people, [order(10 * m + j), self.has(unit, "At least", j + 1)],
                         [f'Set Resources("{ME}", Subtract, {g["price"]}, ore)', self.put("owed", "Add", g["price"]), self.put("order", "Set To", 10 * m + DONE)]
                         + [f'Set Invincibility("{ME}", "{unit}", "Anywhere", enable)'] * g["safe"] + [self.tell(g["text"]["bought"], **kw)])
                self.add(self.people, [order(10 * m + j), self.away(shop), self.has(unit, "At most", j)], [self.put("order", "Set To", 0)])
            for when, key in ((self.has(unit, "At least", g["max"]), "full"), (coins("At most", g["price"] - 1), "poor")):
                self.add(self.people, stand + [when], [self.put("order", "Set To", 10 * m + DONE), self.tell(g["text"][key], **kw)])
            self.add(self.people, [order(10 * m + DONE), self.away(shop)], [self.put("order", "Set To", 0)])
        if on(self.g):
            every, text = self.g["growth"]["point_every"], lines(self.g)[0][0]["back"]
            self.add(self.people, [*self.ready, self.my("owed", "At least", 1),
                                   f'Score("{ME}", Kills and razings, At least, {full(self.g) + every})'],
                     [f'Set Score("{ME}", Subtract, {every}, Kills)', self.put("owed", "Subtract", 1),
                      f'Set Resources("{ME}", Add, 1, ore)', self.tell(text)])

    def spend(self):
        """쓰는 자리에 넣은 소모품이 듣는다. 한 번 쓰면 rest 초 동안은 도로 내보낸다."""
        opt = on(self.g).get("supplies")
        if not opt:
            return
        for i in items(self.g):
            unit, kw = i["unit"], {"name": i["name"], "rest": opt["rest"]}
            for n in range(1, opt["max"] + 1):
                self.add(self.people, [self.has(unit, "Exactly", n), self.at("bag", "At most", n - 1, unit=unit)],
                         [f'Move Unit("{ME}", "{unit}", All, "Anywhere", "shelf")'])
            if i["effect"] == "heal":
                does = [f'Modify Unit {w}("{ME}", "Men", 100, 0, "Anywhere")' for w in ("Hit Points", "Shield Points")]
            else:
                does = [f'Create Unit("{ME}", "{i["call"]["unit"]}", {i["call"]["count"]}, "near")',
                        self.put(f"called {i['id']}", "Set To", self.secs(i["call"]["seconds"]))]
            self.add(self.people, [*self.ready, self.at("use", unit=unit), self.my("quiet", "Exactly", 0)],
                     [f'Remove Unit At Location("{ME}", "{unit}", 1, "use")', *does,
                      self.put("quiet", "Set To", self.secs(opt["rest"])), self.tell(i["used"], **kw)])
            self.add(self.people, [self.at("use", unit=unit), self.my("quiet", "At least", 1)],
                     [f'Move Unit("{ME}", "{unit}", All, "use", "shelf")', self.tell(opt["text"]["rest"], **kw)])
        self.add(self.people, [self.my("quiet", "At least", 1)], [self.put("quiet", "Subtract", 1)])
        for i in calls(self.g):
            key = f"called {i['id']}"
            self.add(self.people, [*self.ready, self.my(key, "Exactly", 1)],
                     [f'Remove Unit("{ME}", "{i["call"]["unit"]}")', self.tell(i["call"]["over"], name=i["call"]["name"])])
            self.add(self.people, [self.my(key, "At least", 1)], [self.put(key, "Subtract", 1)])
