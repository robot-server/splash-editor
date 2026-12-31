"""땅을 그리기 전에 알 수 있는 잘못. 못 노는 것만 거절하고, 취향은 알려 주기만 한다(notes)."""
import glob
import json
import math
import os
import re

import design
from common import HERE

COLORS = {2, 3, 4, 6, 7}
COLOR = re.compile(r"\\x([0-9A-Fa-f]{2})|([\x01-\x08\x0b-\x1f])")
LEVELS = {"쉬움": (.6, .6, None), "보통": (.8, .6, None), "어려움": (.95, .4, .6), "아주 어려움": (.98, .2, .8)}      # (솜씨, 이만큼은 이긴다, 이 솜씨로는 못 이긴다)


def structure(p):
    d, bad = p.d, []

    def need(ok, text):
        if not ok:
            bad.append(text)
        return ok
    sites, ids, rooms = p.sites, [s["id"] for s in p.sites], p.rooms
    need(1 <= d["players"] <= 6, "players 는 1~6 입니다.")
    need(1 <= d["party"] <= d["players"], "party 는 1 부터 players 까지입니다. 적의 수와 난이도를 몇 명에 맞출지 적으세요.")
    need(all(v in (64, 96, 128, 192, 256) for v in d["size"]), "size 는 64·96·128·192·256 가운데서 고르세요.")
    need(d["difficulty"]["level"] in LEVELS, f"difficulty.level 은 {', '.join(LEVELS)} 가운데 하나입니다.")
    need(0 < d["difficulty"]["minutes"][0] < d["difficulty"]["minutes"][1], "difficulty.minutes 는 [짧게, 길게] 입니다.")
    need(d["land"]["style"] in ("isom", "rect"), "land.style 은 isom 이나 rect 입니다.")
    need(d["rooms"][0]["id"] == "home" and not d["rooms"][0]["from"], "첫 방은 home 이고 from 이 없습니다.")
    need(len(rooms) == len(d["rooms"]), "rooms 의 id 가 겹칩니다.")
    need(len(set(ids)) == len(ids), "sites 의 id 가 겹칩니다.")
    seen, under = [], {}
    for r in d["rooms"]:
        if r["id"] != "home":
            need(r["from"] in seen, f"방 {r['id']} 의 from 이 앞에 나온 방이 아닙니다.")
        seen.append(r["id"])
        under[r["id"]] = [r["id"], *under.get(r["from"], [])]
        need(not (r["ramp"] and d["land"]["style"] == "rect"), f"방 {r['id']}: 램프는 isom 땅에서만 놓습니다.")
        need(bool(r["high"]) == bool(r["ramp"]) or r["high"] == rooms.get(r["from"], {}).get("high"), f"방 {r['id']}: 언덕 위의 방(high)은 ramp 로 이어야 합니다.")
        need(set(r["lock"]) <= set(ids), f"방 {r['id']} 의 lock 에 없는 건물이 있습니다.")
        for g in r["laid"]:
            known(need, p.foes, g.get("foes") or {}, f"rooms.{r['id']}.laid")
            need(g.get("groups"), f"rooms.{r['id']}.laid 에 groups(몇 무리)를 적으세요.")
        known(need, p.foes, r["guards"] or {}, f"rooms.{r['id']}.guards")
    if bad:
        return bad
    people(p, need)
    foes(p, need, under, ids)
    finish(p, need, ids)
    extras(p, need)
    words(p, need)
    copied(p, need)
    return bad


def known(need, table, group, where):
    lost = [k for k in group if k not in table and not k.startswith("_")]
    return need(not lost, f"{where} 에 모르는 이름이 있습니다: {', '.join(lost)}")


def people(p, need):
    """시작, 늘리기, 영웅, 회복, 값."""
    d, how, ours = p.d, p.d["start"]["how"], p.ours
    start = d["start"]
    need(how in ("given", "pick", "draw"), "start.how 는 given, pick, draw 가운데 하나입니다.")
    if how == "given" and need(start["give"], "start.give 에 처음 주는 유닛을 적으세요."):
        known(need, ours, start["give"], "start.give")
    if how == "pick" and need(start["picks"] and len(start["picks"]) >= 2 and start["hall"], "start.picks 에 고를 유닛 둘 넘게, start.hall 에 고르는 방을 적으세요."):
        known(need, ours, {r["unit"]: 1 for r in start["picks"]}, "start.picks")
        need(start["hall"]["r"][0] * 2 >= 3 * len(start["picks"]) + 2 and start["hall"]["r"][1] >= 3.5, "start.hall 이 좁습니다. 견본마다 가로 3타일, 세로 반지름 3.5 넘게 잡으세요.")
    need(how != "draw" or (start["tickets"] and p.draw), "start.how 가 draw 면 start.tickets 와 recruit.draw 가 있어야 합니다.")
    need(0 <= start["revive"] <= 9, "start.revive 는 0~9 입니다.")
    need(p.train or p.draw or p.merge, "recruit 에 train, draw, merge 가운데 하나는 있어야 합니다.")
    for k in (p.train or {}).get("units", []):
        need(k in ours and ours[k]["price"], f"recruit.train.units 의 {k} 가 units 에 없거나 price 가 없습니다.")
    for name, pool in p.pools.items():
        known(need, {**ours, "ticket": 1, "none": 1}, {w: 1 for w, *_ in pool}, name)
        need(pool and len(pool) <= 60, f"{name} 에서 나올 것을 적으세요(give, pool).")
    for i, r in enumerate((p.merge or {}).get("rules", []), 1):
        where = f"recruit.merge.rules[{i - 1}]"
        if need(bool(r.get("of")) != bool(r.get("stars")), f"{where} 에는 of(정한 유닛들)나 stars(같은 별 아무나) 가운데 하나만 적으세요."):
            known(need, ours, r.get("of") or {}, where)
            need(not r.get("stars") or r.get("count", 0) >= 2 and any(u["stars"] == r["stars"] for u in ours.values()), f"{where}: count 는 2 이상이고, 그 별의 유닛이 있어야 합니다.")
    need(not any(w == "ticket" for q in p.pools.values() for w, *_ in q) or p.draw, "뽑기권이 나오려면 recruit.draw 가 있어야 합니다.")
    for i, h in enumerate(d["heroes"]):
        known(need, ours, {h["unit"]: 1, h["from"]: 1}, f"heroes[{i}]")
        need(h["by"] in ("ore", "goal"), f"heroes[{i}].by 는 ore 나 goal 입니다. 합쳐서 얻는 영웅은 recruit.merge 에, 뽑는 영웅은 recruit.draw.pool 에 적으세요.")
        need(h["by"] != "ore" or h["price"] > 0 and d["home"]["hero"], f"heroes[{i}]: 돈으로 만드는 영웅은 price 와 home.hero 가 있어야 합니다.")
        need(h["by"] != "goal" or h["after"] and set(h["after"]) <= set(p.order), f"heroes[{i}].after 에 부숴야 하는 건물의 id 를 적으세요.")
    need(0 <= d["hero_limit"] <= 6, "hero_limit 은 0~6 입니다.")
    u = d["upgrade"]
    need(1 <= u["max"] <= 255 and u["first"] >= 0 and u["step"] >= 0 and u["first"] + u["step"] * u["max"] <= 65535, "upgrade 는 max 1~255, first + step×max 가 65535 이하입니다.")
    need(d["exchange"] and d["exchange"] == sorted(d["exchange"]) and all(a > 0 and b > 0 for a, b in d["exchange"]), "exchange 는 [[점수, 미네랄], …] 을 작은 점수부터 적습니다.")
    gun = {}
    for k, one in {**ours, **p.foes}.items():
        need(0 < one["hp"] < 8_000_000 and 0 <= one["armor"] <= 255 and 0 <= one["shield"] <= 65535, f"{k} 의 hp·armor·shield 가 게임에 들어가지 않습니다.")
        for g in p.guns(one["id"]):
            need(0 < one["hit"] <= 65535, f"{k} 의 hit 이 게임에 들어가지 않습니다.")
            other = gun.setdefault(g, (k, one["hit"], one.get("bonus")))
            need(other[1:] == (one["hit"], one.get("bonus")), f"{other[0]} 과 {k} 이 같은 무기를 쓰는데 hit 이나 bonus 가 다릅니다. 피해는 무기마다 하나뿐입니다. 한쪽 unit 을 바꾸세요.")
    for k, one in ours.items():
        need(not one["price"] or one["price"] <= 65535, f"units.{k}.price 는 65535 이하입니다.")
        s = one["skill"]
        if s:
            need(s.get("type") in ("summon", "shield", "heal", "energy") and s.get("every", 0) >= 3, f"units.{k}.skill 은 type(summon, shield, heal, energy)과 every(3초 이상)를 적습니다.")
            need(s.get("type") != "summon" or s.get("unit") in p.ids and s.get("count") and s.get("cap", 0) >= s.get("count", 0), f"units.{k}.skill: 소환은 unit, count, cap(count 이상)이 있어야 합니다.")
    need(not p.healer or p.train or p.healer, "")


def foes(p, need, under, ids):
    """적과 건물: 이름, 겹침, 돈 벌 길."""
    d, body = p.d, {}
    kinds = [(f"foes.{k}", f) for k, f in p.foes.items()] + [(f"sites 의 {s['id']}", s) for s in p.sites]
    for where, one in kinds:
        same = body.setdefault(one["unit"], (where, one["hp"], one["armor"]))
        need(same[1:] == (one["hp"], one["armor"]) and (same[0] == where or "foes." not in where + same[0]),
             f"{same[0]} 과 {where} 이 같은 {one['unit']} 입니다. 체력과 이름은 유닛 종류마다 하나뿐이니 다른 유닛을 쓰거나 값을 같게 하세요.")
        need(not p.stat(one["unit"])["invincible"], f"{where} 의 {one['unit']} 은 원래 무적이라 부술 수 없습니다.")
    for k, f in p.foes.items():
        need(f["ground"], f"foes.{k} 는 땅을 공격하지 못합니다.")
    need(any(u["air"] for u in p.ours.values()) or not any(f["flyer"] for f in p.foes.values()), "하늘 적이 있는데 우리 유닛은 아무도 하늘을 못 때립니다.")
    clash = {u["unit"] for u in p.ours.values()} & set(body)
    need(not clash, f"{', '.join(sorted(clash))} 은 우리 유닛이라 적으로 쓸 수 없습니다. 능력치와 이름이 함께 바뀝니다.")
    need(len({u["unit"] for u in p.ours.values()}) == len(p.ours), "units 의 unit 이 겹칩니다. 저마다 다른 유닛이어야 합니다.")
    for w in d["names"]["clutter"]:
        need(w in p.ids and w not in body, f"names.clutter 의 {w} 은 없는 유닛이거나 sites·foes 에서 쓰는 유닛입니다.")
    need(not any(r["clutter"] for r in d["rooms"]) or d["names"]["clutter"], "rooms 에 clutter 를 적었으면 names.clutter 에 건물과 이름을 적으세요.")
    need(len(p.sites) >= 1 and len(p.sites) <= 60, "sites 는 1~60 채입니다.")
    for s in p.sites:
        where = f"sites 의 {s['id']}"
        need(s["room"] in p.rooms, f"{where}: 없는 방입니다.")
        need(s["pay"] in ("broken", "cleared") and (s["pay"] == "broken" or s["burst"]), f"{where}: pay 가 cleared 면 burst 가 있어야 합니다.")
        known(need, {**p.ours}, (s["reward"] or {}).get("units") or {}, where + ".reward.units")
        need(not (s["reward"] or {}).get("tickets") or p.draw, f"{where}: 뽑기권을 주려면 recruit.draw 가 있어야 합니다.")
        for g in s["burst"]:
            known(need, p.foes, g, where + ".burst")
        for w in s["spawn"]:
            known(need, p.foes, w["foes"], where + ".spawn")
            need(w["how"] in ("march", "inside") and w["every"] >= 2, f"{where}.spawn: how 는 march 나 inside, every 는 2초 이상입니다.")
            need(not w["after"] or w["after"] in ids and w["after"] != s["id"], f"{where}.spawn.after 는 다른 건물의 id 입니다.")
    for i, f in enumerate(d["feats"]):
        known(need, p.foes, {f["foe"]: 1}, f"feats[{i}]")
        known(need, p.ours, f["reward"].get("units") or {}, f"feats[{i}].reward.units")
        need(not f["reward"].get("tickets") or p.draw, f"feats[{i}]: 뽑기권을 주려면 recruit.draw 가 있어야 합니다.")
    for g in [*d["traps"], *d["raids"]]:
        known(need, p.foes, g["foes"], "traps·raids")
    for r in d["rooms"]:
        behind = [s["id"] for s in p.sites if r["id"] in under.get(s["room"], [])]
        need(not set(r["lock"]) & set(behind), f"방 {r['id']} 앞을 막는 건물이 그 안쪽에 있어 영영 안 열립니다.")
    # 돈 벌 길: 시작하자마자 만날 수 있는 적이 있어야 한다
    shut = {r["id"] for r in d["rooms"] if any(p.rooms[x]["lock"] for x in under[r["id"]])}
    first = [s["id"] for s in p.sites if s["room"] not in shut and any(not w["after"] for w in s["spawn"])]
    need(first or any(r["laid"] for r in d["rooms"] if r["id"] not in shut), "시작하자마자 잡을 적이 없습니다. 잠기지 않은 방에 after 없는 spawn 이나 laid 를 두세요.")
    need(p.limit() >= p.crowded() + 150, f"깔린 떼가 {p.crowded()}기라 건물이 적을 더 보내지 못합니다. laid 를 줄이세요(1100기 아래).")


def finish(p, need, ids):
    end, b = p.d["end"], p.boss
    need(end["win"] in ("boss", "sites", "wipe"), "end.win 은 boss, sites, wipe 가운데 하나입니다.")
    if end["win"] == "boss" and need(b, "end.boss 를 적으세요."):
        need(b["foe"] in p.foes and b["after"] in ids and 1 <= b["count"] <= 20, "end.boss 의 foe 는 foes 의 이름, after 는 sites 의 id 입니다.")
        others = [g for r in p.d["rooms"] for g in [x["foes"] for x in r["laid"]] + [r["guards"] or {}]] + [g for s in p.sites for g in s["burst"] + [w["foes"] for w in s["spawn"]]]
        need(not any(b["foe"] in g for g in others), "보스는 다른 데서 나오면 안 됩니다. 보스가 하나도 없는지로 이긴 것을 봅니다.")
        known(need, p.foes, (b["spawn"] or {}).get("foes") or {}, "end.boss.spawn")
    need(set(end["sites"]) <= set(ids), "end.sites 에 없는 건물이 있습니다.")
    need(end["win"] != "wipe" or all(s["need"] for s in p.sites), "end.win 이 wipe 면 모든 건물을 부숴야 합니다. need 0 인 건물은 두지 마세요.")


def extras(p, need):
    d = p.d
    if p.levels or p.gift:
        need(d["desk"], "options 의 levels 와 gift 는 desk(따로 떨어진 작은 구역)가 있어야 합니다.")
    if d["desk"]:                                    # 심부름꾼이 처음부터 그 앞에 서 있으면 저절로 골라지거나 돈이 간다
        marks = [r.get("at") for r in (p.levels or {}).get("rows", [])] + list((p.gift or {}).get("at", []))
        need(all(m and math.dist(m, s) >= 3 for m in marks for s in p.desk_seats()), f"options 의 levels·gift 자리가 심부름꾼이 서 있는 곳({', '.join(f'{x:.0f},{y:.0f}' for x, y in p.desk_seats())})과 3타일보다 가깝습니다.")
        need(all(math.dist(a, b) >= 2.5 for i, a in enumerate(marks) for b in marks[:i] if a and b), "options 의 levels·gift 자리끼리 2.5타일 넘게 띄우세요.")
    if p.levels:
        rows, names = p.levels["rows"], [r.get("name") for r in p.levels["rows"]]
        if need(2 <= len(rows) <= 4 and all(r.get("name") and r.get("unit") in p.ids and r.get("at") and r.get("percent") for r in rows), "options.levels.rows 는 2~4줄이고 name, unit, at, percent 가 있어야 합니다."):
            usual = next((r for r in rows if r["name"] == p.levels["usual"]), None)
            need(usual and usual["percent"] == 100 and not usual.get("laid"), "options.levels.usual 은 rows 의 이름이고 그 줄은 percent 100, laid 0 이어야 합니다. 설계의 값이 그 난이도입니다.")
            need(all(math.dist(a["at"], b["at"]) >= 3 for i, a in enumerate(rows) for b in rows[:i]) and len(set(names)) == len(names), "options.levels.rows 의 자리를 3타일 넘게 띄우고 이름을 다르게 하세요.")
            used = {u["unit"] for u in [*p.ours.values(), *p.foes.values(), *p.sites]}
            need(not used & {r["unit"] for r in rows} and len({r["unit"] for r in rows}) == len(rows), "options.levels.rows 의 unit 은 다른 데 안 쓰는, 저마다 다른 유닛이어야 합니다.")
    if p.crowd:
        need(len(p.crowd["percent"]) == d["players"] and all(10 <= v <= 500 for v in p.crowd["percent"]), "options.crowd.percent 는 사람 수만큼, 10~500 입니다.")
    if p.gift:
        need(d["players"] > 1 and len(p.gift["at"]) == d["players"] and 0 < p.gift["amount"] <= 65535, "options.gift 는 둘 넘게 앉는 맵에서, at 을 사람 수만큼 적습니다.")


def words(p, need):
    """꼭 있어야 하는 글과 이름, 자리표시, 조사, 색."""
    d, t, names = p.d, p.d["texts"], p.d["names"]
    luck = [w for q in p.pools.values() for w, *_ in q]
    froms = {h["from"] for h in d["heroes"] if h["by"] == "ore"}
    on = {"": True, "train": p.train, "pick": d["start"]["how"] == "pick", "luck": any(w in p.ours for w in luck), "ticket": "ticket" in luck, "none": "none" in luck, "heroes": d["heroes"],
          "mixed": len(froms) > 1, "lock": any(r["lock"] for r in d["rooms"]), "traps": d["traps"], "optional": any(not s["need"] or s["pay"] == "cleared" for s in p.sites), "boss": d["end"]["win"] == "boss",
          "warps": any(w["after"] for w in d["warps"]), "levels": p.levels, "crowd": p.crowd, "gift": p.gift, "revive": d["start"]["revive"], "feats": d["feats"]}
    lost = [f"texts.{name}({what})" for name, what, when in design.WORDS if on[when] and not t.get(name)]
    unknown = [k for k in t if k not in {w[0] for w in design.WORDS} and not k.startswith("_")]
    want = {"hero": bool(froms), "draw": p.draw, "merge": p.merge, "ticket": p.uses_ticket(), "runner": p.runners()}
    lost += [f"names.{k}" for k, v in want.items() if v and not names[k]]
    if not need(not lost, "글이 비었습니다: " + ", ".join(lost)) or not need(not unknown, f"texts 에 모르는 칸이 있습니다: {', '.join(unknown)}"):
        return
    need(len(t["forces"]) == 2, "texts.forces 는 [우리 편, 적 편] 입니다.")
    more = {k: "" for k in ("site", "prize", "unit", "stars", "note", "sites", "warp", "level", "to", "count", "foe", "kills")}
    flat = [(k, v) for k, v in t.items() if isinstance(v, str)] + [("briefing", v) for v in t["briefing"]] + [("tips", v["text"]) for v in t.get("tips", [])] + [("raids", r["say"]) for r in d["raids"] if r["say"]]
    for key, text in flat:
        try:
            shown = design.say(text, {**p.values(), **more})
        except design.RecipeError as e:
            need(False, f"texts.{key}: {e}")
            continue
        used = {int(a, 16) if a else ord(b) for a, b in COLOR.findall(text)}
        need(used <= COLORS, f"texts.{key} 에 안 쓰는 색 코드가 있습니다. \\\\x02 기본, 03 노랑, 04 흰색, 06 빨강, 07 초록만 씁니다.")
        need(key not in ("title", "description", "briefing", "forces", "board") or not used, f"texts.{key} 에는 색을 넣지 않습니다. 화면마다 색이 다르게 나옵니다.")
        need(not re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로|\$\{\w+\}(을|를|이|가|은|는|으로|로)(?=[ ,.!?]|$)", text), f"texts.{key}: 조사는 ${{boss를}} 처럼 괄호 안에 적으세요: {text[:30]}")
        need(all(len(COLOR.sub("", line)) <= 90 for line in shown.split("\n")), f"texts.{key} 의 한 줄이 너무 깁니다(90자 아래로).")


def copied(p, need):
    """예시를 베껴 조금 고친 설계인가. 방 자리, 건물 자리, 글, 유닛 명단이 겹치는 몫의 평균으로 본다."""
    if p.d["bend"].get("same"):
        return
    def marks(d):
        rooms = {json.dumps(r.get("points") or [r.get("at"), r.get("r")]) for r in d.get("rooms", [])}
        sites = {(s.get("unit"), *map(round, s.get("at", []))) for s in d.get("sites", [])}
        texts = {str(v) for v in d.get("texts", {}).values()}
        units = {(k["unit"], k.get("hp"), k.get("hit")) for part in ("units", "foes") for k in d.get(part, {}).values() if isinstance(k, dict)}
        return rooms, sites, texts, units
    mine = marks(p.d)
    for path in glob.glob(os.path.join(HERE, "examples", "*.json")):
        with open(path, encoding="utf-8") as f:
            other = json.load(f)
        if other.get("concept") == p.d["concept"] and other.get("texts", {}).get("title") == p.d["texts"].get("title"):
            continue                                 # 그 예시 자신
        share = [len(a & b) / max(1, len(a)) for a, b in zip(mine, marks(other))]
        need(sum(share) / 4 < .4, f"예시 {os.path.basename(path)} 와 너무 닮았습니다(방 {share[0]:.0%}, 건물 {share[1]:.0%}, 글 {share[2]:.0%}, 명단 {share[3]:.0%}). 새로 짜세요. 사용자가 비슷하게 해 달라고 했으면 bend.same 에 그 말을 적으세요.")


def notes(p):
    """거절하지 않고 알려 줄 것."""
    d, out = p.d, []
    if p.filled:                                     # 같은 칸은 한 번만 말한다
        short = (re.sub(r"^(units|foes)\.\w+", r"\1", re.sub(r"\[\d+\](\([^)]*\))?", "[]", f)) for f in p.filled)
        out.append("안 적어서 이렇게 했습니다: " + ", ".join(dict.fromkeys(f for f in short if not f.endswith((".need = 1", ".width = 8", ".first = 6")))))
    if len({w["how"] for s in p.sites for w in s["spawn"]}) <= 1 and not any(r["laid"] for r in d["rooms"]) and not d["traps"]:
        out.append("적이 나오는 방식이 한 가지뿐입니다.")
    if p.scale or p.crowd:
        out.append("사람 수에 따라 적이나 돈이 달라지는 설계입니다. 사용자가 바란 것인지 확인하세요.")
    colors = {int(a, 16) if a else ord(b) for a, b in COLOR.findall(d["texts"]["objectives"])}
    if not {3, 6, 7} <= colors:
        out.append("임무 창에 노랑(할 일), 초록(승리), 빨강(패배)이 다 있지는 않습니다.")
    return out
