"""땅을 그리기 전에 설계만 보고 거르는 것. bad 는 못 노는 것이라 거절하고, look 은 취향이라 알려 주기만 한다."""
import collections
import glob
import math
import os
import re

import form
from common import ATONCE, HERE, SIZES, SPELLS, WORKERS, unit_facts
from plan import outcomes

ALIKE = {"길": .85, "내 유닛": .7, "적의 차례": .5, "얻는 법": .7, "글": .3}


def check(plan):
    bad, look = [], []
    for part in (_frame, _get, _fight, _waves, _ends, _words):
        b, n = part(plan)
        bad, look = bad + b, look + n
    if plan.build and not bad:
        import base
        bad, more = base.check(plan)
        look += more
    return bad, look


def _frame(p):
    d, bad, look = p.d, [], []
    if not 1 <= p.people <= p.most:
        bad.append(f"players: 1~{p.most}명입니다. 나머지 자리는 적과 골격이 씁니다")
    elif p.people < p.most and "players" not in d["bend"]:
        bad.append(f"players: {p.most}명까지 앉을 수 있는데 {p.people}명입니다. 자리를 남기지 마세요. 땅이 모자라면 맵을 키우고, 사용자가 바라거나 컨셉에 꼭 필요하면 bend.players 에 까닭을 적으세요")
    if any(v not in SIZES for v in d["map"]["size"]):
        bad.append(f"map.size: {', '.join(map(str, SIZES))} 가운데 고르세요")
    if d["field"]["share"] not in ("each", "all"):
        bad.append("field.share: each 나 all 입니다")
    if p.each:
        if len(d["field"]["spots"] or []) != p.people:
            bad.append(f"field.spots: 사람 수({p.people})만큼 적으세요")
        if d["field"]["size"][0] % 2:
            bad.append("field.size: 가로를 짝수로 하세요. 바닥 그림이 두 칸 한 짝이라 뒤집으면 어긋납니다")
    elif isinstance(d["field"]["drop"][0], (list, tuple)) and len(d["field"]["drop"]) not in (1, p.people):
        bad.append(f"field.drop: 하나나 사람 수({p.people})만큼 적으세요")
    for i, r in enumerate(p.roads):
        pts = r["points"]
        if len(pts) < (3 if r["loop"] else 2):
            bad.append(f"field.roads[{i}].points: 고리는 3곳, 입구에서 출구로 가는 길은 2곳이 넘게 적으세요")
            continue
        sides = [math.dist(a, b) for a, b in zip(pts, pts[1:] + (pts[:1] if r["loop"] else []))]
        if min(sides) < r["width"]:
            bad.append(f"field.roads[{i}].points: 이웃한 점이 {min(sides):.0f}칸 떨어져 있습니다. 길 너비({r['width']})보다 멀어야 명령이 안 섞입니다")
        if sum(sides) < 60 and "road" not in d["bend"]:
            bad.append(f"field.roads[{i}]: 길이 {sum(sides):.0f}칸입니다. 60칸이 넘어야 자리를 고르는 맛이 납니다. 일부러면 bend.road 에 까닭을 적으세요")
        if any(k not in range(len(pts)) or k == len(pts) - 1 and not r["loop"] for k in r["doors"]) or not r["doors"]:
            bad.append(f"field.roads[{i}].doors: 점의 번호 0~{len(pts) - 1 - (not r['loop'])} 가운데 하나 이상 적으세요. 출구는 안 됩니다")
        # 남의 모퉁이가 이 길 위에 있으면 거기서 엉뚱한 쪽으로 간다
        for j, other in enumerate(p.roads):
            for q in other["points"] if j != i else ():
                if tuple(q) not in {tuple(x) for x in pts} and min(_far(q, a, b) for a, b in zip(pts, pts[1:] + (pts[:1] if r["loop"] else []))) < (r["width"] + other["width"]) / 2 - 1:
                    bad.append(f"field.roads[{j}] 의 점 {q} 가 roads[{i}] 위에 있어 적이 길을 바꿉니다. 길이 만나는 곳은 두 길에 같은 점을 적고, 엇갈리는 곳에는 점을 두지 마세요")
    if d["field"]["open"] not in (0, 1, 2):
        bad.append("field.open: 0, 1, 2 가운데 하나입니다")
    if d["upgrade"] and d["upgrade"]["seconds"] > 1 and "slow" not in d["bend"]:
        bad.append("upgrade.seconds: 강화는 누르면 바로 끝나게 합니다(1초 안). 일부러 오래 걸리게 하려면 bend.slow 에 까닭을 적으세요")
    if (p.lines and not p.build or p.buttons) and not d["annex"]:
        if "yard" not in d["bend"]:
            bad.append("annex: 강화 건물과 버튼 건물은 유닛이 서는 터가 아니라 떨어진 땅에 사람마다 모읍니다. annex 에 사람마다 네모 하나를 적고 map.paint 에서 on: annex 로 칠하세요. 컨셉에 꼭 필요해 터 안에 두려면 bend.yard 에 까닭을 적으세요")
        elif p.buttons and (not p.buttons["food"] or "at" not in p.buttons["house"] or isinstance(p.buttons["needs"], list)):
            bad.append("buttons: 건물을 터 안에 두면 house.at, food, needs 의 자리를 모두 적으세요")
    if d["annex"] and (len(d["annex"]) != p.people or any(not isinstance(b, (list, tuple)) or len(b) != 4 for b in d["annex"])):
        bad.append(f"annex: 사람 수({p.people})만큼 [왼, 위, 오른, 아래] 로 적으세요")
    if not bad and not p.build:
        try:
            dark = {u for q in p.humans for u in p.dark(q)}
        except Exception:                                  # 자리가 모자란 것은 뒤에서 까닭과 함께 거절한다
            dark = set()
        if dark:
            bad.append(f"{', '.join(sorted(dark))}: 파일런에서 멀어 돌아가지 않습니다. 파일런을 가로 7칸, 세로 3칸 안에 두거나 annex 를 쓰세요")
    low = [f"{h} {x['start']}~{x['levels']}" for h, x in p.lines.items() if x["levels"] < 255 or x["start"]]
    if low and "levels" not in d["bend"]:
        bad.append(f"upgrade: 강화는 0단계에서 시작해 255단계까지 엽니다(지금 {', '.join(low)}). 너무 세지면 뒤 라운드의 적을 키우세요. 사용자가 바랐으면 bend.levels 에 그 말을 적으세요")
    if any(not 0 <= x["start"] <= x["levels"] <= 255 or x["ore"] + x["step"] * x["levels"] > 65535 for x in p.lines.values()):
        bad.append("upgrade: start 는 0 이상, levels 는 255 이하이고, 마지막 단계의 값이 65535 를 넘지 않아야 합니다")
    for on, rows in ((p.gift, [("gift.enter", p.gift.get("enter"))] + [(f"gift.pads[{i}]", q) for i, q in enumerate(p.gift.get("pads") or [])]),):
        if on and len(on["pads"]) != p.people:
            bad.append(f"gift.pads: 사람 수({p.people})만큼 적으세요")
        bad += [f"{k}: 방({on['size'][0]}x{on['size'][1]}) 안의 자리로 적으세요" for k, q in rows if on and q and not all(1.5 <= a <= b - 1.5 for a, b in zip(q, on["size"]))]
    if p.gift and not p.gift["send"] and not p.buttons.get("gift"):
        bad.append("gift.send: 선물 방으로 가는 비콘을 적거나 buttons.gift 를 적으세요")
    if p.open and not any(m["crush"] for m in p.mothers) and "still" not in d["bend"]:
        bad.append("field.open: 유닛이 길로 나가면 적을 막아 세울 수 있습니다. 길을 쓸고 가는 산란체(mothers[].crush)를 두거나, 일부러면 bend.still 에 까닭을 적으세요")
    if d["map"]["tileset"] == "Installation" and (p.build or p.arena):
        bad.append("map.tileset: Installation 에는 건물을 지을 바닥이 없습니다")
    return bad, look


def _far(q, a, b):
    from land import segment
    return segment(*q, a, b)


def _get(p):
    """유닛과 토큰이 나오는 길과 쓰는 곳."""
    d, bad, look = p.d, [], []
    ids = collections.Counter(x["id"] for x in p.pads)
    bad += [f"pads: 이름표 {k} 가 둘입니다" for k, n in ids.items() if n > 1]
    if p.pads and not d["hall"]:
        bad.append("hall: 비콘(pads)이 있으면 상점 자리를 적으세요")
    if (p.guides or p.skip) and not d["hall"]:
        bad.append("hall: guides 와 options.skip 의 비콘은 상점에 있습니다. 상점 자리를 적으세요")
    if (p.pads or d["modes"] or p.skip or p.guides) and d["hall"]:
        miss = [q for q in p.humans if not p.hall_of(q)]
        if miss:
            bad.append(f"hall.spots: {miss}번 사람이 쓰는 상점이 없습니다. people 에 넣으세요")
    marks = [(f"guides[{i}]", x["at"]) for i, x in enumerate(p.guides)] + ([("options.skip", p.skip["at"])] if p.skip else []) + [(x["id"], x["at"]) for x in p.pads] + [(f"modes {m['name']}", m["at"]) for m in d["modes"]] + [(f"send {i + 1}", q) for i, q in enumerate((d["options"].get("send") or {}).get("at", []))]
    for i, (a, p1) in enumerate(marks):
        for b, p2 in marks[i + 1:]:
            if abs(p1[0] - p2[0]) < 4.5 and abs(p1[1] - p2[1]) < 4:
                bad.append(f"{a} 비콘과 {b} 비콘이 겹칩니다. 가로 4.5칸이나 세로 4칸 넘게 띄우세요")
    pays = {next(iter(x["pay"])) for x in p.pads}
    if ("ore" in pays or d["options"].get("send")) and not d["runner"]:
        bad.append("runner: 미네랄로 사거나 돈을 보내는 비콘이 있으면 밟고 다닐 심부름꾼을 적으세요")
    if d["modes"] and not d["runner"] and not any(k in p.tokens for k in d["income"]["start"]):
        bad.append("modes: 난이도 비콘을 밟을 유닛이 없습니다. runner 를 적거나 income.start 에 토큰을 주세요")
    for where, unit in [(f"tokens.{k}", t["unit"]) for k, t in p.tokens.items()] + ([("runner", d["runner"]["unit"])] if d["runner"] else []):
        s = p.stats[unit]
        if unit in WORKERS:
            bad.append(f"{where}: 일꾼은 미네랄을 캐거나 값을 적은 물건을 집어 갑니다. 시민이나 메딕 같은 유닛을 쓰세요")
        elif s["flyer"] or s["id"] >= 106:
            bad.append(f"{where}: 땅을 걷는 유닛이어야 비콘을 밟습니다")
        elif "Critter" in unit:
            bad.append(f"{where}: 크리터는 저 혼자 돌아다니며 비콘을 밟습니다. 시민을 쓰세요")
    rows = [(f"units.{k}", v["unit"], "placed" if v["posts"] is not None else "create") for k, v in p.units.items()]
    rows += [(f"foes.{k}", v["unit"], "create") for k, v in p.foes.items()] + [(f"tokens.{k}", v["unit"], "create") for k, v in p.tokens.items()]
    rows += ([("runner", d["runner"]["unit"], "create")] if d["runner"] else []) + [(f"mothers.{m['id']}", m["unit"], "placed") for m in p.mothers]
    rows += [(f"arena.bosses[{i}]", b["unit"], "create") for i, b in enumerate(p.arena.get("bosses", []))]
    bad += [f"{where}: {unit} 은 게임이 막습니다. {why}" for where, unit, by in rows for why in unit_facts.limits(unit, by)]
    look += [f"units.{k}: 모의가 {v['unit']} 의 힘을 잘 못 잽니다({unit_facts.rough(v['unit'])}). 게임에서 확인하세요" for k, v in p.units.items() if v["power"] and unit_facts.rough(v["unit"])]
    look += [f"units.{k}: {v['unit']} 은 나온 지 75초쯤 지나면 저절로 죽습니다" for k, v in p.units.items() if v["unit"] == "Zerg Broodling"]
    once = sorted(ATONCE & ({n for v in p.units.values() for n in v["spells"] or {}} | set(p.build.get("techs", {}))))
    if once:
        look.append(f"{', '.join(once)}: 체력이 많은 적도 한 번에 없앱니다. 보스에게도 듣는지 게임에서 확인하세요")
    made = collections.Counter(k for _w, g in p.gives() for k in g) + collections.Counter(list(p.build.get("arms", {})))
    spent = set(pays) | {k for x in p.pads for k in (*(x["own"] or {}), *(x["trade"] or {}))} | {k for k, v in p.units.items() if v["spells"]} | {k for r in p.merge.get("rules", []) for k in r["needs"]} | set(p.sell.get("prices", {}))
    for k, v in p.units.items():
        if not made[k]:
            bad.append(f"units.{k}: 얻는 길이 없습니다. pads, merge, income.start, build.arms 가운데 한 곳에서 주거나 지우세요")
        for n, x in (v["spells"] or {}).items():
            if v["unit"] not in SPELLS[n][4]:
                bad.append(f"units.{k}.spells: {v['unit']} 은 {n} 을 못 씁니다. 쓸 수 있는 유닛: {', '.join(SPELLS[n][4])}")
            elif isinstance(x, dict) and ("damage" in x and SPELLS[n][2] is None or set(x) - {"mana", "damage"}):
                bad.append(f"units.{k}.spells.{n}: mana 와 damage 를 적습니다. damage 는 {', '.join(s for s, r in SPELLS.items() if r[2] is not None)} 에만 됩니다")
        if v["zap"] and not {"Spider Mines", "Dark Swarm"} & set(v["spells"] or {}):
            bad.append(f"units.{k}.zap: 마인(Spider Mines)이나 다크스웜(Dark Swarm)을 쓰는 유닛에만 적습니다")
        if v["posts"] is not None and (not p.each or p.stats[v["unit"]]["id"] < 106):
            bad.append(f"units.{k}.posts: 길이 저마다 따로인 맵(field.share: each)에서, 못 움직이는 포탑(Floor Gun Trap, Zerg Sunken Colony 따위)에만 적습니다")
        elif v["posts"] is None and p.stats[v["unit"]]["id"] >= 106:
            bad.append(f"units.{k}.posts: {v['unit']} 은 못 움직입니다. 미리 서 있을 자리를 적으세요")
        if v["until"] is not None and not 2 <= v["until"] <= len(p.waves):
            bad.append(f"units.{k}.until: 2~{len(p.waves)} 라운드 가운데 적으세요")
        if not v["power"] and k not in spent:
            bad.append(f"units.{k}: 싸우지도 않고 합치는 데도 안 쓰입니다. power 를 적거나 merge 의 재료로 쓰세요")
    for k in p.tokens:
        if not made[k]:
            bad.append(f"tokens.{k}: 얻는 길이 없습니다. income, waves[].give, 상이나 뽑기에서 주세요")
        if k not in pays:
            bad.append(f"tokens.{k}: 쓰는 비콘이 없습니다")
    for x in p.pads:
        rows = outcomes(x)
        total = sum(r[0] for r in rows)
        if bool(x["give"]) == bool(x["draw"]):
            bad.append(f"pads.{x['id']}: give 와 draw 가운데 하나만 적으세요")
        if x["pity"] and all(g for _n, g, _b in rows):
            bad.append(f"pads.{x['id']}.pity: 꽝이 없는데 꽝 보상이 있습니다")
        (k, n), = x["pay"].items()
        back = sum(m * (g or {}).get(k, 0) for m, g, _b in rows) / total
        if x["pity"] and k in x["pity"]["give"]:
            dry, run = sum(m for m, g, _b in rows if not g) / total, x["pity"]["blanks"]
            back += x["pity"]["give"][k] * dry ** run * (1 - dry) / (1 - dry ** run)          # 꽝이 run 번 이어질 몫
        if n and back >= n * .97:
            bad.append(f"pads.{x['id']}: {n}을 내고 평균 {back:.2f} 을 돌려받아 끝없이 늘어납니다. 꽝을 늘리거나 값을 올리세요")
        elif n and back > n * .85:
            look.append(f"pads.{x['id']}: 낸 것의 {back / n:.0%} 를 돌려받습니다. 이것만 되풀이하기 쉽습니다")
        if k in p.tokens and n > 12:
            bad.append(f"pads.{x['id']}.pay: 비콘 위에 {n}기가 함께 서기 어렵습니다. 12 아래로 하세요")
        if x["later"] and not 2 <= x["later"]["from"] <= len(p.waves):
            bad.append(f"pads.{x['id']}.later.from: 2~{len(p.waves)} 라운드 가운데 적으세요")
        if x["waves"] and not 1 <= x["waves"][0] <= x["waves"][1]:
            bad.append(f"pads.{x['id']}.waves: [부터, 까지] 입니다")
    for i, x in enumerate(p.patterns):
        price = {q["id"]: next(iter(q["pay"].items())) for q in p.pads}
        over = [k for k, n in x["put"].items() if k in price and n >= price[k][1]]
        if over:
            bad.append(f"patterns[{i}].put: {', '.join(over)} 에는 그 비콘의 값보다 적게 세워야 합니다. 값만큼 서면 그 비콘이 먼저 가져갑니다")
        if len({price[k][0] for k in x["put"]}) != 1 or price[next(iter(x["put"]))][0] == "ore":
            bad.append(f"patterns[{i}].put: 같은 토큰을 내는 비콘만 적습니다")
        if bool(x["give"]) == bool(x["draw"]):
            bad.append(f"patterns[{i}]: give 와 draw 가운데 하나만 적으세요")
        if len(x["put"]) > 8:
            bad.append(f"patterns[{i}].put: 비콘은 여덟 곳까지입니다")
    for i, x in enumerate(d["income"]["packs"]):
        if set(x) != {"foes", "give"} or not x["foes"]:
            bad.append(f"income.packs[{i}]: {{\"foes\": {{적: 수}}, \"give\": {{...}}}} 꼴입니다")
            continue
        for f, n in x["foes"].items():
            most = sum(p.born(j, g) / len(g["foes"]) for j, w in enumerate(p.waves) for g in w["groups"] if f in g["foes"])
            if n > most:
                bad.append(f"income.packs[{i}]: {p.name(f)} 는 모두 {most:.0f}마리 나오는데 {n}마리를 잡으라고 합니다")
    for i, x in enumerate(d["income"]["tolls"]):
        if set(x) - {"kills", "ore", "gas"} or "kills" not in x or not (x.get("ore") or x.get("gas")):
            bad.append(f"income.tolls[{i}]: {{\"kills\": 마리, \"ore\": 수, \"gas\": 수}} 꼴입니다")
    given, table = d["options"].get("headcount"), None
    if given not in (None, "off"):
        table = given.get("count") if isinstance(given, dict) and "count" in given and set(given) <= {"count", "off"} else None
        if not table or len(table) != p.people or any(not 20 <= x <= 2000 for x in table):
            bad.append(f'options.headcount: {{"count": [혼자, 둘, ... 일 때의 %]}} 를 {p.people}개 적거나, 끄려면 "off" 라고 적으세요')
        elif not p.each and (table[0] != 100 or table != sorted(table)):
            bad.append("options.headcount.count: 혼자가 100 이고 사람이 늘수록 커져야 합니다. 바탕은 혼자일 때의 적 수입니다")
    if not bad and p.heads:
        look.append("인원 보정 꺼짐: 몇 명이 하든 가득 찬 수의 적이 나옵니다" if p.fixed else f"인원 보정 켜짐(적의 수만): 혼자부터 차례로 {' '.join(f'{x}%' for x in p.heads)}. 쌓임 한도와 잡을 수도 같은 비율입니다")
        for key in ("title", "description", "briefing"):
            if any(w in "".join(t) for t in [d["text"].get(key) or ""] for w in ("${limit", "${kills", "${downs")):
                bad.append(f"text.{key}: 시작하기 전에는 몇 명인지 몰라 한도와 잡을 수를 적을 수 없습니다. 임무 목표에 적으세요")
    elif not bad:
        look.append("인원 보정: 저마다 자기 길이라 있는 사람의 길에만 적이 나옵니다. 길마다의 수는 몇 명이든 같습니다")
    off = {"kills", "pile", "lives", None}
    if d["options"].get("board") not in off or d["options"].get("board") == "lives" and not p.lose["lives"] or d["options"].get("board") == "pile" and not p.lose["pile"]:
        bad.append("options.board: kills, pile(쌓이면 지는 맵), lives(라이프가 있는 맵) 가운데 하나입니다")
    if p.skip and set(p.skip) != {"at", "wait"}:
        bad.append("options.skip: {\"at\": [x, y], \"wait\": 초} 꼴입니다")
    bad += [f"options: 모르는 칸 {k}. 쓸 수 있는 것: skip, host, board, follow, send, headcount" for k in d["options"] if k not in ("skip", "host", "board", "follow", "send", "headcount") and not k.startswith("_")]
    weaken = [(w, g["weaken"]) for w, g in p.gives() if "weaken" in g]
    bad += [f"{w}: weaken 은 적의 체력을 이 %로 맞춥니다. 10~60 으로 하세요. 그보다 적게 남은 적은 도로 찹니다" for w, n in weaken if not 10 <= n <= 60]
    if weaken:
        look.append("weaken 은 많이 맞은 적의 체력을 도로 채울 수 있습니다. 임무 목표나 비콘 이름에서 알려 주세요")
    if p.merge:
        if not p.merge["at"] and not p.buttons.get("mix"):
            bad.append("merge.at: 합치는 비콘의 자리를 적거나 buttons.mix 를 적으세요")
        for i, r in enumerate(p.merge["rules"]):
            if not 2 <= sum(r["needs"].values()) <= 12:
                bad.append(f"merge.rules[{i}].needs: 재료는 모두 2~12기입니다")
            if bool(r["give"]) == bool(r["draw"]):
                bad.append(f"merge.rules[{i}]: give 와 draw 가운데 하나만 적으세요")
        same = collections.Counter(tuple(sorted(r["needs"].items())) for r in p.merge["rules"])
        bad += [f"merge.rules: 재료가 같은 식이 둘입니다: {dict(k)}. 결과가 여럿이면 draw 로 적으세요" for k, n in same.items() if n > 1]
    if p.sell and not p.sell["at"] and not p.buttons.get("sell"):
        bad.append("sell.at: 파는 비콘의 자리를 적거나 buttons.sell 을 적으세요")
    if p.buttons:
        for k, x in p.pressed().items():
            if x["unit"] in {u["unit"] for u in (*p.units.values(), *p.foes.values(), *p.tokens.values())}:
                bad.append(f"buttons.{k}.unit: {x['unit']} 은 다른 데 쓰는 유닛입니다. 버튼을 누르면 모두 사라지니 안 쓰는 것으로 하세요")
        if any(k in p.pressed() and not on for k, on in (("mix", p.merge), ("sell", p.sell), ("arena", p.arena), ("gift", p.gift))):
            bad.append("buttons: 버튼이 하는 일(merge, sell, arena, gift)이 설계에 없습니다")
    return bad, look


def _fight(p):
    bad, look, guns = [], [], {}
    euds = [k for k in p.units if p.units[k]["eud"]]
    if euds and "EUD" not in p.text.get("description", ""):
        bad.append("text.description: units[].eud 는 EUD 를 씁니다. 맵 설명에 EUD 라고 적으세요")
    for k in euds:
        e = p.units[k]["eud"]
        if set(e) - {"range", "cooldown"} or not 1 <= e.get("range", 5) <= 12 or not 5 <= e.get("cooldown", 20) <= 250:
            bad.append(f"units.{k}.eud: range 1~12칸, cooldown 5~250프레임입니다")
    if euds:
        look.append(f"이 맵은 EUD 를 씁니다({', '.join(map(p.name, euds))}). 사용자가 원한다고 했을 때만 켭니다")
    fliers = sorted({p.name(f) for _w, g in p.groups() for f in g["foes"] if p.flies(f)})
    walkers = any(not p.flies(f) for _w, g in p.groups() for f in g["foes"])
    if not p.fighters:
        bad.append("units: 싸우는 유닛이 없습니다. power 를 적으세요")
    for k in p.fighters:
        g = p.guns(k)
        if not g:
            bad.append(f"units.{k}: {p.units[k]['unit']} 은 공격하지 못합니다")
            continue
        if p.stat(k)["permanent_cloak"]:
            look.append(f"units.{k}: 늘 숨는 유닛입니다. 놀이에는 상관없습니다")
        for x in g:
            if x["weapon"] in guns:
                bad.append(f"units.{k} 와 units.{guns[x['weapon']]} 는 같은 무기를 씁니다. 피해는 무기마다 하나라 한쪽을 다른 유닛으로 바꾸세요")
            guns[x["weapon"]] = k
            if x["damage"] > 65535 or x["damage"] + p.bonus(x) * p.d["upgrade"].get("levels", 0) > 65535:
                bad.append(f"units.{k}.power: 한 발의 피해가 게임의 한도(65535)를 넘습니다")
    if fliers and not any(p.weapon(k, True) for k in p.fighters):
        bad.append(f"나는 적({', '.join(fliers)})을 칠 수 있는 유닛이 없습니다")
    if p.hidden:
        look.append(f"숨는 적({', '.join(p.hidden)})이 있어 사람들에게 적의 시야를 줍니다. 탐지 유닛 없이 보고 쏘지만, 적이 있는 둘레가 모두에게 보입니다")
    if walkers and not any(p.weapon(k) for k in p.fighters):
        bad.append("걷는 적을 칠 수 있는 유닛이 없습니다")
    for k, f in p.foes.items():
        s = p.stats[f["unit"]]
        if unit_facts.building(f["unit"]) or not unit_facts.pace(f["unit"]):
            bad.append(f"foes.{k}: {f['unit']} 은 못 걸어 길을 못 돕니다. 움직이는 유닛을 쓰세요")
        elif f["unit"] == "Zerg Broodling":
            bad.append(f"foes.{k}: Zerg Broodling 은 75초쯤 지나면 저절로 죽어 가만히 있어도 막힙니다. 저글링처럼 안 죽는 유닛을 쓰세요")
        elif f["unit"] in unit_facts.DIES:
            look.append(f"foes.{k}: {f['unit']} 은 때리면 죽습니다. 길만 따라 걷는지 게임에서 확인하세요")
        elif any(w in f["unit"] for w in unit_facts.STRAY):
            look.append(f"foes.{k}: {f['unit']} 은 저 혼자 돌아다니기도 합니다. 길을 잘 따라 걷는지 게임에서 확인하세요")
        if f["unit"] in WORKERS:
            look.append(f"foes.{k}: 일꾼은 미네랄을 보고 멈출 수 있습니다. 게임에서 확인하세요")
        if not 1 <= f["hp"] <= 8000000 or not 0 <= f["armor"] <= 255:
            bad.append(f"foes.{k}: hp 는 1~8000000, armor 는 0~255 입니다")
        if f["again"] and f["leak"] < 1:
            bad.append(f"foes.{k}: 다시 도는 적은 leak 이 1 이상이어야 끝이 납니다")
    lines = {n for x in p.lines.values() for n in x["numbers"]}
    if p.d["upgrade"]:
        bad += [f"upgrade.lines: {h} 에서 올릴 유닛이 없습니다" for h in p.d["upgrade"]["lines"] if h not in p.lines]
        if not lines:
            bad.append("upgrade: 강화할 수 있는 유닛이 없습니다")
        if p.d["upgrade"]["keep"] and p.d["upgrade"]["keep"] >= len(p.lines):
            look.append("upgrade.keep: 건물 수만큼이라 없는 것과 같습니다")
    dead = [p.name(k) for k in p.units if k in p.fighters and not any(g["line"] in lines for g in p.guns(k))] if p.d["upgrade"] else []
    if dead:
        look.append(f"강화가 안 듣는 유닛: {', '.join(dead)}")
    return bad, look


def _waves(p):
    bad, look, used = [], [], collections.Counter()
    if not p.waves:
        return ["waves: 라운드가 없습니다"], []
    if len(p.waves) > 80:
        bad.append("waves: 80라운드까지입니다")
    for i, w in enumerate(p.waves):
        where = f"waves[{i}]"
        if len(w["groups"]) > 4:
            bad.append(f"{where}.groups: 무리는 넷까지입니다")
        if w["seconds"] < 8:
            bad.append(f"{where}.seconds: 8초가 넘어야 합니다")
        nxt = w["next"]
        if not (nxt in ("clock", "clear") or isinstance(nxt, dict) and len(nxt) == 1 and set(nxt) <= {"kills", "left"}):
            bad.append(f"{where}.next: clock, clear, {{\"kills\": 수}}, {{\"left\": 수}} 가운데 하나입니다")
        for k, g in enumerate(w["groups"]):
            at = f"{where}.groups[{k}]"
            used.update(g["foes"])
            if len(g["foes"]) not in (1, 2, 4):
                bad.append(f"{at}.foe: 랜덤은 2개나 4개의 목록입니다")
            door = g["door"]
            if isinstance(door, str) and door != "all":
                if p.mother_of(g) is None:
                    bad.append(f"{at}.door: mothers 에 없는 {door}")
            elif door != "all" and any(x not in range(1, len(p.doors) + 1) for x in (door if isinstance(door, list) else [door])):
                bad.append(f"{at}.door: 문은 1~{len(p.doors)}번입니다")
            if g["gap"] < .08 or not 1 <= g["burst"] <= 12 or not 1 <= g["hp"] <= 100:
                bad.append(f"{at}: gap 은 0.08초, burst 는 1~12, hp 는 1~100% 입니다")
                continue
            if g["count"] and not bad:
                end = g["start"] + (p.pulses(i, g, max(m["count"] for m in p.levels)) - 1) * p.pace(g)
                if end > w["seconds"] - 1:
                    bad.append(f"{at}: 다 나오는 데 {end:.0f}초 걸리는데 라운드는 {w['seconds']}초입니다. gap 을 줄이거나 seconds 를 늘리세요")
            if g["must"] is not None and not any(p.foes[f]["boss"] for f in g["foes"]):
                bad.append(f"{at}.must: 보스(foes 의 boss)에만 적습니다")
            if g["must"] is not None and g["must"] not in ("lose", "leave") and not (isinstance(g["must"], dict) and set(g["must"]) == {"ore"}):
                bad.append(f'{at}.must: lose, leave, {{"ore": 수}} 가운데 하나입니다')
    if bad:
        return bad, look
    look += [f"foes.{k}: 어느 라운드에도 안 나옵니다" for k in p.foes if not used[k]]
    if len(p.presets) > 60:
        bad.append(f"waves: 서로 다른 체력 비율이 {len(p.presets)}가지입니다. 60가지까지입니다")
    if not any(len(w["groups"]) > 1 or any(g["burst"] > 1 or g["start"] for g in w["groups"]) for w in p.waves):
        look.append("적이 늘 한 종류씩 고르게 나옵니다. 섞기(groups 여럿), 몰려나오기(burst), 늦게 나오기(start)를 섞으면 덜 지루합니다")
    total = p.crowd() * len(p.lanes) + 50 * p.people + 150     # 적, 사람마다의 부대와 건물, 비콘과 리빌러. 다 만든 뒤 sim.judge 가 놓인 것과 부대를 세어 한 번 더 본다
    if total > 1600:
        bad.append(f"맵의 유닛이 {total}기까지 늘 수 있어 게임의 한도(1700)에 가깝습니다. lose.pile 이나 적의 수를 줄이세요")
    return bad, look


def _ends(p):
    d, bad, look, by = p.d, [], [], p.win["by"]
    bosses = p.boss_groups()
    open_road = any(not r["loop"] for r in p.roads)
    if p.lose["who"] not in ("me", "all"):
        bad.append("lose.who: me 나 all 입니다")
    if p.lose["who"] == "me" and not p.each:
        bad.append("lose.who: 길을 함께 쓰면 다 같이 집니다. all 로 하세요")
    if not p.lose["pile"] and not p.lose["lives"] and not any(g["must"] == "lose" for *_x, g, _f in bosses):
        bad.append("lose: 지는 길이 없습니다. pile, lives 나 보스의 must: lose 가운데 하나는 있어야 합니다")
    if p.lose["lives"] and not open_road:
        bad.append("lose.lives: 모두 닫힌 고리라 새는 적이 없습니다. 출구가 있는 길(loop: 0)을 두거나 pile 을 쓰세요")
    if open_road and not p.lose["lives"]:
        bad.append("lose.lives: 출구에 닿은 적이 아무 일도 안 일으킵니다. 라이프를 적으세요")
    warn = p.lose["warn"]
    if p.lose["pile"] and (warn != sorted(warn) or any(x >= p.lose["pile"] for x in warn)):
        bad.append("lose.warn: 쌓인 수는 작은 것부터, 한도보다 작게 적습니다")
    if p.lose["lives"] and not p.lose["pile"] and (warn != sorted(warn, reverse=True) or any(x >= p.lose["lives"] for x in warn)):
        bad.append("lose.warn: 남은 라이프는 큰 것부터, 처음 라이프보다 작게 적습니다")
    if not by or set(by) - {"clear", "time", "boss", "kills", "mothers", "last"}:
        bad.append("win.by: clear, time, boss, kills, mothers, last 가운데 하나 이상 적습니다")
    if "boss" in by and not bosses and not p.arena:
        bad.append("win.by: 마지막 보스를 잡아야 하는데 보스가 없습니다")
    if "kills" in by and not p.win["kills"]:
        bad.append("win.kills: 잡을 수를 적으세요")
    elif "kills" in by and not bad:
        total = sum(p.born(i, g) for i, w in enumerate(p.waves) for g in w["groups"])
        if p.win["kills"] > total * .97:
            bad.append(f"win.kills: 적이 모두 {total}마리라 {p.win['kills']}마리를 잡을 수 없습니다")
    if "mothers" in by and not any(m["hp"] for m in p.mothers):
        bad.append("win.by: 산란체를 잡아야 하는데 hp 가 적힌 산란체가 없습니다")
    if "last" in by and (not p.each or p.lose["who"] != "me"):
        bad.append("win.by: 마지막 한 사람이 이기는 판은 길이 저마다 따로(field.share: each)이고 저마다 져야(lose.who: me) 합니다")
    if by == ["last"]:
        bad.append("win.by: last 만 있으면 혼자일 때 끝이 안 납니다. time 이나 clear 를 함께 적으세요")
    for m in p.mothers:
        r = m["road"] - 1
        if p.each or r not in range(len(p.roads)) or not p.roads[r]["loop"] or m["from"] - 1 not in range(len(p.roads[r]["points"])):
            bad.append(f"mothers.{m['id']}: 산란체는 모두가 함께 막는 맵(field.share: all)의 닫힌 고리에서만 돕니다. road 와 from 은 1부터입니다")
    for i, b in enumerate(p.arena.get("bosses", [])):
        need = {"unit", "name", "hp", "from", "until"}
        if need - set(b) or set(b) - need - {"armor", "fail", "prize", "tricks"}:
            bad.append(f"arena.bosses[{i}]: {', '.join(sorted(need))} 은 꼭, armor fail prize tricks 는 빼도 됩니다")
        elif any(set(t) - {"do", "every", "for"} or t.get("do") not in ("scatter", "pull", "shield", "expel") or not 2 <= t.get("every", 0) <= 600 for t in b.get("tricks") or []):
            bad.append(f"arena.bosses[{i}].tricks: {{\"do\": scatter·pull·shield·expel, \"every\": 2~600초}} 꼴입니다. shield 에는 for(무적인 초)를 적을 수 있습니다")
        elif not 1 <= b["from"] <= b["until"] <= len(p.waves) or i and b["from"] <= p.arena["bosses"][i - 1]["until"]:
            bad.append(f"arena.bosses[{i}]: from ~ until 은 라운드 번호이고 앞 보스와 겹치지 않게 합니다")
    if p.arena and not p.arena["send"] and not p.buttons.get("arena"):
        bad.append("arena.send: 보스에게 가는 비콘을 적거나 buttons.arena 를 적으세요")
    return bad, look


def _words(p):
    """글이 빠지지 않았는지, 못 쓰는 자리표가 없는지."""
    bad, look, t, flags = [], [], p.text, p.flags()
    known = {w[0] for w in form.WORDS}
    bad += [f"text.{k}: 모르는 글입니다. --form 에서 이름을 보세요" for k in t if k not in known and not k.startswith("_")]
    for name, what, when in form.WORDS:
        if name not in t and (not when or when in flags):
            bad.append(f"text.{name}: 없습니다. {what}")
    if bad:
        return bad, look
    for key in ("objectives", "start", "briefing", "forces"):
        if not isinstance(t[key], list):
            bad.append(f"text.{key}: 목록으로 적으세요")
    if isinstance(t["forces"], list) and len(t["forces"]) != 2:
        bad.append("text.forces: [사람 편, 적 편] 둘입니다")
    for key in ("title", "description", "forces", "briefing"):
        if re.search(r"[\x01-\x1f]", "".join(t[key]).replace("\n", "")):
            bad.append(f"text.{key}: 이 화면에서는 색이 다르게 나옵니다. 색을 빼세요")
    goal = "".join(t["objectives"])
    if not {"\x03", "\x06", "\x07"} <= set(goal):
        bad.append("text.objectives: 할 일은 \\u0003 노랑, 이기는 법은 \\u0007 초록, 지는 법은 \\u0006 빨강으로 눈에 띄게 하세요. 끝나면 \\u0002 로 돌아옵니다")
    skip = {"title", "description", "forces", "briefing", "board", "sign", "ore", "token", "join", "item", "life", "beacon", "merge_pad", "sell_pad", "merge_rule", "sounds", "tips", "objectives", "later", "free", "gas", "guide_pad", "skip_pad", "gift_pad"}
    dull = [k for k, v in t.items() if k not in skip and not k.startswith("_") and not re.search(r"[\x03\x06\x07]", "".join(v) if isinstance(v, list) else str(v))]
    if dull:
        look.append(f"text: 색이 없는 글 {', '.join(dull)}. 먼저 봐야 할 낱말 하나는 색으로 띄우세요")
    clock = [k for k, v in t.items() if k != "tips" and re.search(r"\d+\s*초", form.plain("".join(v) if isinstance(v, list) else str(v)))]
    if clock:
        look.append(f"text.{', '.join(clock)}: 글에 적은 초는 화면 시계와 다르게 흐릅니다. ${{clock}} 을 쓰거나 숫자를 빼세요")
    return bad, look


# --- 닮은 맵 ---

def traits(d):
    """견줄 것만 뽑는다."""
    def ring(points):
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1
        pts = [((x - (min(xs) + max(xs)) / 2) / span, (y - (min(ys) + max(ys)) / 2) / span) for x, y in points]
        return [(ax + (bx - ax) * i / 8, ay + (by - ay) * i / 8) for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]) for i in range(8)]
    get = [(next(iter(p["pay"])) == "ore", next(iter(p["pay"].values())), tuple(sorted((str(r[0]), *sorted(map(str, (r[1] or {}).values()))) for r in (p.get("draw") or [[1, p.get("give")]])))) for p in d.get("pads") or []]
    get += [("merge", tuple(sorted(r["needs"].values()))) for r in (d.get("merge") or {}).get("rules", [])]
    words = lambda x: {form.plain(x)} if isinstance(x, str) else {w for y in (x.values() if isinstance(x, dict) else x) for w in words(y)} if isinstance(x, (dict, list)) else set()
    foes = [d["foes"][f]["unit"] for w in d["waves"] for g in w["groups"][:1] for f in [g["foe"] if isinstance(g["foe"], str) else g["foe"][0]]]
    return {"길": ring(d["field"]["roads"][0]["points"]), "내 유닛": {u["unit"] for u in d["units"].values()}, "적의 차례": foes, "얻는 법": collections.Counter(map(str, get)),
            "글": {w for k, v in d["text"].items() if k not in ("sounds", "ore", "token", "join", "item", "sign") for w in words(v) if len(w) > 9}}


def alike(a, b):
    """두 설계가 갈래마다 얼마나 닮았나(0~1). 길은 뒤집고 돌려도 같은 것으로 본다."""
    one, two = traits(a), traits(b)
    near = lambda p, q: sum(min(math.dist(x, y) for y in q) < .06 for x in p) / len(p)
    turned = [[(sx * (y if t else x), sy * (x if t else y)) for x, y in one["길"]] for sx in (1, -1) for sy in (1, -1) for t in (0, 1)]
    share = lambda p, q: len(p & q) / max(1, min(len(p), len(q)))
    fa, fb = one["적의 차례"], two["적의 차례"]
    return {"길": max(min(near(t, two["길"]), near(two["길"], t)) for t in turned), "내 유닛": share(one["내 유닛"], two["내 유닛"]),
            "적의 차례": sum(x == fb[min(len(fb) - 1, i * len(fb) // len(fa))] for i, x in enumerate(fa)) / max(1, len(fa)),
            "얻는 법": (one["얻는 법"] & two["얻는 법"]).total() / max(1, min(one["얻는 법"].total(), two["얻는 법"].total())), "글": share(one["글"], two["글"])}


def copies(plan, path, against=()):
    """예시나 앞 맵과 둘 이상 많이 닮았으면 거절한다."""
    bad = []
    for other in [*sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))), *against]:
        if "copy" in plan.d["bend"] or path and os.path.realpath(other) == os.path.realpath(path):
            continue
        raw = form.load(other)
        hit = {k: v for k, v in alike(plan.d, raw).items() if v > ALIKE[k]}
        if len(hit) >= 2:
            bad.append(f"{os.path.basename(other)} 와 너무 비슷합니다: " + ", ".join(f"{k} {v:.0%}" for k, v in hit.items()) + ". 새로 짜세요. 사용자가 비슷하게 해 달라고 했으면 bend.copy 에 그 말을 적으세요")
    return bad
