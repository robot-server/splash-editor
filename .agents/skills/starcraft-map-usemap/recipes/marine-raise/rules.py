"""설계가 지켜야 할 것. 어긋나면 까닭과 고칠 곳을 적어 거절한다. 기준값의 근거는 NOTES.md 에 있다.

structure 는 설계만 보고, ground 와 walks 는 그려진 땅을 본다. 난이도는 balance.py 가 본다.
"""
import math
import re
from collections import deque

import recipe
import scmap
import terrain

ROOMS, NESTS, FIRST = 5, 8, 40            # 본진을 뺀 방 수, 부술 건물 수, 첫 건물까지 거리의 끝
TEXTS = ("title", "description", "objectives", "briefing", "forces", "board", "start", "tips", "broken", "broken_final",
         "locked", "elite_made", "defeat", "victory")
NAMES = ("exchange_pad", "elite_pad", "heal_pad")
DEAR, STURDY, SHOTS = 10, 30, 3          # 한 기 값이 첫 업글의 몇 배, 첫 적에게 몇 대, 처음 나오는 적을 몇 발에
PRICE_GAP = (.75, 1.5)                    # 둘째 병종의 값은 키우는 유닛 값의 이 안에서
COLORS = {2: "기본색", 3: "노랑", 4: "흰색", 6: "빨강", 7: "초록"}       # 게임 안 글에 쓰는 색
NOTICES = ("start", "broken", "broken_final", "locked", "warp_open", "arrived", "ambush", "brain", "elite_made", "mailed", "wiped", "victory", "defeat")
FLOOR = (.18, .5)                         # 걷는 땅의 비율
HILLY = (.4, .8)                          # 언덕까지 쓰는 맵. 버리는 땅이 적어야 한다
ROOM_WIDE, ROAD_WIDE = 18, 10            # 본진 말고 방의 짧은 쪽, 길의 폭. 이보다 넓으면 휑한 벌판이 된다


def fail(why):
    raise recipe.RecipeError(why)


def need(ok, why):
    if not ok:
        fail(why)


def structure(plan):
    d, rooms, nests = plan.d, plan.rooms, plan.nests
    w, h = plan.size
    need(1 <= d["players"] <= 5, "players 는 1~5 입니다.")
    need(all(v in (64, 96, 128, 192, 256) for v in (w, h)), "맵 크기는 64, 96, 128, 192, 256 가운데서 고르세요.")
    # 방과 길
    need(len(rooms) == len(d["rooms"]), "rooms 의 id 가 겹칩니다. 방마다 다르게 적으세요.")
    seen, under = [], {}
    for r in d["rooms"]:
        need(r["id"] == "home" and not seen and not r.get("from") or r.get("from") in seen,
             f"방 {r['id']} 의 from 이 앞에 나온 방이 아닙니다. 첫 방은 home 이고, 나머지는 앞 방에서 이어야 합니다.")
        x0, y0, x1, y1 = terrain.box(r)
        need(x0 >= 0 and y0 >= 0 and x1 <= w and y1 <= h, f"방 {r['id']} 이 맵 밖으로 나갑니다(타일 {x0:.0f},{y0:.0f}~{x1:.0f},{y1:.0f}, 맵 {w}×{h}). rooms 의 at·r·points 를 고치세요.")
        seen.append(r["id"])
        under[r["id"]] = [r["id"], *under.get(r.get("from"), [])]
    need(len(rooms) - 1 >= ROOMS, f"본진 말고 방이 {ROOMS}곳 이상 있어야 전선이 옮겨 가는 맛이 납니다. 방을 늘리세요.")
    for r in d["rooms"][1:]:
        x0, y0, x1, y1 = terrain.box(r)
        need(breadth(r) <= ROOM_WIDE, f"방 {r['id']} 이 너무 넓습니다(가장 넓은 곳 {breadth(r):.0f}타일). {ROOM_WIDE}타일 안의 긴 띠로 만드세요. 건물이 많으면 넓히지 말고 길게 늘이세요.")
        need(r.get("width", 6) <= ROAD_WIDE, f"방 {r['id']} 로 가는 길이 너무 넓습니다(width {r.get('width')}). {ROAD_WIDE}타일 안으로 줄이세요. 5~8이 알맞습니다.")
    areas = [math.prod((b - a) for a, b in zip(terrain.box(r)[:2], terrain.box(r)[2:])) for r in d["rooms"][1:]]
    need(max(areas) >= 1.3 * min(areas), "방 크기가 모두 같습니다. rooms 의 r 이나 points 를 고쳐 넓은 방과 좁은 방을 섞으세요.")
    # 건물
    ids = [n["id"] for n in nests]
    need(len(set(ids)) == len(ids), f"nests 의 id 가 겹칩니다: {', '.join(sorted({i for i in ids if ids.count(i) > 1}))}. 건물마다 다르게 적으세요.")
    need(NESTS <= len(nests) <= 32, f"부술 건물은 {NESTS}~32채입니다. 지금 {len(nests)}채입니다.")
    for n in nests:
        need(n.get("room") in rooms, f"건물 {n['id']} 의 room '{n.get('room')}' 은 rooms 에 없는 방입니다.")
        need(terrain.depth(rooms[n["room"]], *n["at"]) >= 3, f"건물 {n['id']} 가 방 {n['room']} 밖이거나 벽에 붙었습니다. 벽에서 3타일 넘게 띄우세요(nests 의 at, 지금 {n['at']}).")
        need(n["label"], f"names 에 {n['unit']} 이름이 없습니다.")
        guards = any(terrain.depth(rooms[n["room"]], *h["at"]) > 0 for h in d["hordes"])        # 떼가 깔린 방의 건물은 그 떼가 위험이다
        need(n["score"] > 0 and all(n["bursts"]) and (n["bursts"] or guards),
             f"건물 {n['id']} 를 부숴도 점수나 쏟아지는 적이 없습니다. 부술 때마다 보상과 위험이 함께 있어야 합니다.")
        need(all(math.dist(n["at"], m["at"]) >= 7 for m in nests if m is not n), f"건물 {n['id']} 가 다른 건물({', '.join(m['id'] for m in nests if m is not n and math.dist(n['at'], m['at']) < 7)})과 7타일보다 가깝습니다. nests 의 at 을 옮기세요.")
    streams = [n for n in nests if n.get("stream")]
    need(streams and nests[0] is streams[0] and not nests[0]["stream"].get("after"),
         "첫 건물이 처음부터 적을 보내야 합니다(stream, after 없이). 그 적이 돈벌이입니다.")
    need(len(streams) >= 3, "적을 계속 보내는 건물이 세 채는 있어야 뒤로 갈수록 압박이 커집니다. stream 을 더 넣으세요.")
    for n in streams[1:]:
        need(n["stream"].get("after") in ids, f"건물 {n['id']} 의 stream 에 after(어느 건물이 부서지면 시작하는지)가 없습니다.")
        need(n["stream"]["after"] != n["id"], f"건물 {n['id']} 의 stream 이 자기 자신을 기다립니다.")
    waits = {n["stream"].get("after") for n in streams}
    for n in streams:
        need(n["id"] == d["final"] or n["id"] in waits,
             f"건물 {n['id']} 가 부서지면 적을 보내는 건물이 없어 돈벌이가 끊깁니다. 다음 건물의 stream 에 after: {n['id']} 를 적으세요.")
    need(any(n["id"] == d["final"] for n in streams), "마지막 건물도 적을 보내야(stream) 막판에 돈이 모자란 사람이 멈춰 서지 않습니다.")
    groups = [g for n in nests for g in n["bursts"]] + [n["stream"]["foes"] for n in streams] + [r["foes"] for r in d["raids"]] + [t["foes"] for t in d["traps"]] + [t["foes"] for t in d["hordes"]]
    groups += [d["boss"]["stream"]["foes"]] if d["boss"].get("stream") else []
    unknown = {k for g in groups for k in g} | {p[0] for p in d["posts"]} | {d["boss"]["foe"]}
    need(unknown <= set(plan.foes), f"foes 에 없는 적입니다: {', '.join(sorted(unknown - set(plan.foes)))}")
    for g in groups:
        need(sum(g.values()) * d["players"] <= 250, f"한 번에 나오는 적이 너무 많습니다(모두 앉으면 {sum(g.values()) * d['players']}기): {g}. 250기 아래로 줄이세요.")
    fixed = {f["unit"] for f in plan.foes.values()} | {n["unit"] for n in nests}
    need(not fixed & {c[0] for c in d["clutter"]}, f"clutter 의 {', '.join(fixed & {c[0] for c in d['clutter']})} 은 nests 나 foes 에서 쓰는 유닛입니다. 능력치가 함께 바뀌니 다른 건물을 쓰세요.")
    units = [f["unit"] for f in plan.foes.values()]
    need(len(set(units)) == len(units), f"foes 의 {', '.join(k for k, f in plan.foes.items() if units.count(f['unit']) > 1)} 이 같은 유닛을 씁니다. 능력치는 유닛마다 하나뿐이니 unit 을 다르게 하세요.")
    one_body(plan)
    # 잠긴 길과 끝
    locks = [r for r in d["rooms"] if r.get("lock")]
    need(locks, "막아 둔 길이 하나는 있어야 합니다. 건물을 부수면 열리는 길을 rooms 의 lock 에 적으세요.")
    for r in locks:
        need(set(r["lock"]) <= set(ids), f"방 {r['id']} 의 lock 에 없는 건물이 있습니다.")
        behind = [n["id"] for n in nests if r["id"] in under[n["room"]]]
        need(not set(r["lock"]) & set(behind), f"방 {r['id']} 앞을 막는 건물이 그 길 안쪽에 있어 영영 안 열립니다.")
        plan.lock(r)
    need(d["final"] in ids, f"final 의 '{d['final']}' 은 nests 에 없는 건물입니다.")
    home = under[nests[plan.order[d["final"]]]["room"]]
    need(any(rooms[r].get("lock") for r in home), "마지막 건물로 가는 길에 lock 이 없습니다. 다른 건물을 건너뛰고 바로 끝낼 수 있습니다.")
    need(all(d["boss"]["foe"] not in g for g in groups) and all(p[0] != d["boss"]["foe"] for p in d["posts"]),
         f"최종 보스({d['boss']['foe']})가 bursts, stream, posts, raids, traps 에도 나옵니다. 보스를 잡았는지 셀 수 없으니 다른 유닛을 쓰세요.")
    need(terrain.depth(rooms[nests[plan.order[d["final"]]]["room"]], *d["boss"]["at"]) >= 2, "보스 자리(boss.at)가 마지막 건물이 있는 방 밖입니다.")
    if d["boss"].get("shield"):
        need(plan.stats[str(plan.foes[d["boss"]["foe"]]["id"])]["shields"] > 0, "보스의 보호막은 원래 보호막이 있는 유닛(프로토스)에만 줄 수 있습니다.")
    # 본진
    need(len(d["home"]["yards"]) >= d["players"], f"home.yards 가 {len(d['home']['yards'])}곳인데 사람은 {d['players']}명입니다. 사람 수만큼 적으세요.")
    need(not d["raids"] or d["home"].get("raid_spots"), "raids 가 있으면 home.raid_spots 에 나타날 자리를 적으세요.")
    if d["warp"]:
        need(d["warp"]["after"] in ids, f"warp.after 의 '{d['warp']['after']}' 은 nests 에 없는 건물입니다.")
    if d["players"] > 1:
        need(d["mail"] or d["base"], "둘 이상이 하는 맵은 돈 보내는 곳(mail)이 있어야 합니다. 부대를 잃은 사람을 도울 방법입니다.")
        need(not d["mail"] or terrain.box(d["mail"])[2] - terrain.box(d["mail"])[0] >= 4 * d["players"] + 3 and min(d["mail"]["r"]) >= 6,
             "돈 보내는 방(mail.r)이 좁습니다. 사람 수만큼 비콘이 한 줄로 들어가야 합니다.")
    elif d["mail"]:
        fail("혼자 하는 맵에는 mail 이 필요 없습니다.")
    need(plan.limit >= plan.crowded() + 150, f"깔린 떼가 {plan.crowded()}기인데 foe_limit 이 {plan.limit} 이라 건물이 적을 보내지 못합니다. foe_limit 을 빼거나 올리고, 떼가 1100기를 넘으면 hordes 를 줄이세요.")
    need(plan.limit + len(plan.units()) <= 1600, f"적과 건물이 모두 {plan.limit + len(plan.units())}기까지 늘어 게임의 유닛 한도(1700)에 닿습니다. hordes 나 clutter 를 줄이세요.")
    need(1 <= d["party"] <= d["players"], f"party 는 1~{d['players']} 입니다. 적의 수를 몇 명에 맞출지 적으세요.")
    # 값
    u, rates = d["upgrade"], [ore / points for points, ore in d["exchange"]]
    need(u["first"] >= u["step"] > 0 and u["first"] + 252 * u["step"] <= 65535,
         "upgrade 는 step 이 1 이상, first 가 step 이상, first + 252×step 이 65535 이하여야 합니다. 오를수록 비싸지고 끝없이 오릅니다.")
    slow = max(u.get("seconds", 0), d["special"].get("seconds", 0))
    need(0 <= slow <= 1 or u.get("why"), f"업그레이드가 {slow}초 걸립니다. 누르면 바로 끝나는 것이 기본입니다. upgrade.seconds 와 special.seconds 를 빼세요. 기다리는 것이 이 맵의 컨셉이면 upgrade.why 에 까닭을 적으세요.")
    need(d["exchange"] == sorted(d["exchange"]) and max(rates) <= 2 * min(rates), "exchange 는 작은 점수부터 적고, 비율은 두 배 넘게 벌어지지 않게 하세요.")
    after = d["elite"].get("after")
    if after:
        need(set(after) <= set(ids) and d["final"] not in after, "elite.after 에는 마지막 건물이 아닌 nests 의 id 를 적으세요.")
        need(not plan.second and not d["home"].get("elite"), "elite.after 를 쓰면 영웅 비콘(home.elite)과 둘째 병종은 쓰지 않습니다.")
    else:
        need(d["home"].get("elite"), "home.elite 에 영웅 만드는 비콘 자리를 적으세요.")
    need(after or d["elite"]["price"] > d["hero"]["price"], "영웅으로 바꾸는 값이 새로 한 기 뽑는 값보다 싸면 아무도 새로 뽑지 않습니다.")
    # 시작은 가난해야 한다. 원본도 한 기가 6000인데 5000으로 시작한다. 회복 비콘 옆에서 버티며 번 돈으로 뽑는다
    need(0 <= d["start_ore"] < d["hero"]["price"],
         f"시작 미네랄(start_ore {d['start_ore']})은 0 이상, 한 기 값({d['hero']['price']})보다 적어야 합니다. 처음 부대로 버티기 힘들면 돈을 더 주지 말고 첫 건물의 stream 을 줄이세요.")
    # 한 기가 아까워야 한다. 싸고 약하면 키우는 맵이 아니라 계속 채워 넣는 맵이 된다
    need(d["hero"]["price"] >= DEAR * u["first"],
         f"키우는 유닛이 너무 쌉니다(hero.price {d['hero']['price']}, 첫 업글 {u['first']}). 한 기 값이 첫 업글의 {DEAR}배는 넘어야 새로 뽑기보다 키우게 됩니다. hero.price 를 올리거나 upgrade.first 를 낮추세요.")
    for key in nests[0]["stream"]["foes"]:
        blows = d["hero"]["hp"] / max(.5, d["foes"][key]["hit"] - d["hero"].get("armor", 0) - recipe.START_LEVEL)
        need(blows >= STURDY, f"키우는 유닛이 너무 약합니다. 처음 나오는 {key} 에게 {blows:.0f}대 만에 죽습니다({STURDY}대는 버텨야 합니다). hero.hp 를 올리거나 foes.{key}.hit 을 낮추세요.")
        shots = math.ceil(d["foes"][key]["hp"] / max(.5, d["hero"]["hit"] - d["foes"][key]["armor"]))
        need(shots >= SHOTS, f"키우는 유닛의 공격력이 너무 셉니다. 처음 나오는 {key} 가 {shots}발에 죽습니다({SHOTS}발은 버텨야 합니다). 튼튼함은 hp 와 price 로 살리고 hero.hit 을 낮추거나, foes.{key}.hp 를 올리세요.")
    if plan.second:
        second(plan)
    extras(plan)
    need(1 <= d["hero"]["start"] <= 6, "시작 부대는 1~6기입니다. 약한 몇 기로 시작하는 놀이입니다.")
    for name, value in (("hero", plan.hero), *plan.foes.items()):
        need(0 < value["hp"] < 8_000_000 and value.get("raw", 1) < 65535, f"{name} 의 값이 게임에 들어가지 않습니다.")
    words(plan)


def extras(plan):
    """영웅 단계, 사람 수 환전, 난이도 고르기, 돈 주기."""
    d, w = plan.d, "options."
    inside = lambda at, room: terrain.depth(room, *at) > 0          # 진짜 땅인지는 그린 뒤에 ground 가 본다
    if plan.ranks:
        r = plan.ranks
        need(not plan.second, w + "ranks 와 second 는 함께 켤 수 없습니다. 영웅 자리가 둘로 갈립니다.")
        need(inside(r["at"], plan.rooms["home"]), w + "ranks.at 은 시작 구역 안이어야 합니다.")
        need(all(math.dist(r["at"], d["home"][k]) >= 4 for k in ("exchange", "start")), w + "ranks.at 을 home 의 exchange·start 에서 4타일 넘게 띄우세요. 돈을 바꾸러 갔다가 영웅이 바뀝니다.")
        need(r["price"] > d["hero"]["price"], f"{w}ranks.price 가 한 기 값({d['hero']['price']})보다 싸면 새로 뽑을 까닭이 없습니다.")
        need(not r.get("first") or r["first"] > d["hero"]["price"], f"{w}ranks.first 가 한 기 값({d['hero']['price']})보다 싸면 새로 뽑을 까닭이 없습니다.")
        need(r["hp"] * r["hit"] > 1.3 * d["elite"]["hp"] * d["elite"]["hit"], w + "ranks 의 hp·hit 이 elite 와 비슷합니다. 둘을 곱한 값이 1.3배는 넘어야 돈을 더 낼 까닭이 있습니다.")
        need(0 <= r.get("armor", 0) <= 255 and plan.hero["hp"] * r["hp"] < 8_000_000, w + "ranks 의 값이 게임에 들어가지 않습니다.")
    if plan.crowd:
        rows = plan.crowd["percent"]
        need(len(rows) == d["players"] and all(isinstance(p, (int, float)) and 20 <= p <= 300 for p in rows), f"{w}crowd.percent 는 사람 수({d['players']})만큼, 20~300 사이로 적으세요.")
        need(rows == sorted(rows, reverse=True) and rows[0] > rows[-1], w + "crowd.percent 는 사람이 많을수록 작아야 합니다. 혼자일 때 돈이 잘 모이게 하려는 것입니다.")
    if plan.levels:
        rows, names = plan.levels["rows"], [r["name"] for r in plan.levels["rows"]]
        need(d["base"], w + "levels 는 생산 구역(base)이 따로 있는 설계에서만 켤 수 있습니다.")
        need(2 <= len(rows) <= 4 and len(set(names)) == len(names) and len({r["unit"] for r in rows}) == len(rows), w + "levels.rows 는 2~4개이고 이름과 unit 이 저마다 달라야 합니다.")
        need(plan.levels["usual"] in names, f"{w}levels.usual 은 rows 의 name 가운데 하나여야 합니다: {', '.join(names)}")
        need(next(r for r in rows if r["name"] == plan.levels["usual"])["percent"] == 100 and not next(r for r in rows if r["name"] == plan.levels["usual"]).get("hordes"), w + "levels.usual 난이도는 percent 100, hordes 0 이어야 합니다. 설계의 값이 그 난이도입니다.")
        need(all(0 <= r.get("hordes", 0) <= 100 and 20 <= r["percent"] <= 300 for r in rows), w + "levels.rows 의 hordes 는 0~100, percent 는 20~300 입니다.")
        need(5 <= plan.levels["wait"] <= 90, w + "levels.wait 은 5~90초입니다.")
        spots = [r["at"] for r in rows]
        need(all(inside(at, d["base"]) for at in [*spots, plan.levels["start"]]), w + "levels 의 at 과 start 는 생산 구역(base) 안이어야 합니다.")
        need(all(math.dist(a, b) >= 3 for i, a in enumerate(spots) for b in spots[:i]) and all(math.dist(at, plan.levels["start"]) >= 3 for at in spots), w + "levels 의 자리끼리 3타일 넘게 띄우세요. 겹치면 엉뚱한 난이도가 골라집니다.")
        body = {f["unit"] for f in plan.foes.values()} | {n["unit"] for n in plan.nests} | {plan.name(u[k]) for u in plan.squads for k in (*recipe.KIN, "healer") if k in u} | {recipe.COURIER, recipe.COMMANDER, *recipe.KEEPERS.values()}
        need(not body & {r["unit"] for r in rows}, f"{w}levels.rows 의 unit 이 다른 데서 쓰는 유닛입니다: {', '.join(sorted(body & {r['unit'] for r in rows}))}. 이름이 함께 바뀌니 다른 유닛을 적으세요.")
    need(not (plan.levels or plan.gift) or d["options"].get("courier"), w + "courier 에 심부름꾼의 이름을 적으세요. levels 와 gift 가 쓰는 유닛입니다.")
    if plan.gift:
        need(d["base"] and d["players"] > 1 and not d["mail"], w + "gift 는 생산 구역(base)이 따로 있고 둘 넘게 앉는 설계에서만 켭니다. mail 과는 함께 쓰지 않습니다.")
        need(0 < plan.gift["amount"] <= d["hero"]["price"], f"{w}gift.amount 는 0보다 크고 한 기 값({d['hero']['price']}) 이하여야 합니다.")


def option_texts(plan):
    """{자리: 글}. 켠 선택 항목의 글."""
    return {f"options.{name}.texts.{k}": v for name, o in (("ranks", plan.ranks), ("crowd", plan.crowd), ("levels", plan.levels), ("gift", plan.gift)) if o for k, v in o["texts"].items()}


def second(plan):
    """둘째 병종도 한 기 한 기가 아까워야 한다. 키우는 유닛과 같은 자로 잰다."""
    d, s, where = plan.d, plan.d["options"]["second"], "options.second"
    for key in ("price", "hp", "hit", "bonus", "seconds"):
        need(s[key] > 0, f"{where}.{key} 는 0보다 커야 합니다. 지금 {s[key]}")
    for key in ("price", "hp", "hit"):
        need(s["elite"][key] > 0, f"{where}.elite.{key} 는 0보다 커야 합니다. 지금 {s['elite'][key]}")
    need(0 <= s.get("armor", 0) <= 255 and 0 <= s["elite"].get("armor", 0) <= 255, f"{where} 의 armor 는 0~255 입니다.")
    first = d["upgrade"]["first"]
    need(s["price"] >= DEAR * first, f"둘째 병종이 너무 쌉니다({where}.price {s['price']}, 첫 업글 {first}). 한 기 값이 첫 업글의 {DEAR}배는 넘어야 합니다.")
    for key in plan.nests[0]["stream"]["foes"]:
        blows = s["hp"] / max(.5, d["foes"][key]["hit"] - s.get("armor", 0) - recipe.START_LEVEL)
        need(blows >= STURDY, f"둘째 병종이 너무 약합니다. 처음 나오는 {key} 에게 {blows:.0f}대 만에 죽습니다({STURDY}대는 버텨야 합니다). {where}.hp 를 올리세요.")
        shots = math.ceil(d["foes"][key]["hp"] / max(.5, s["hit"] - d["foes"][key]["armor"]))
        need(shots >= SHOTS, f"둘째 병종의 공격력이 너무 셉니다. 처음 나오는 {key} 가 {shots}발에 죽습니다({SHOTS}발은 버텨야 합니다). {where}.hit 을 낮추세요.")
    low, high = (d["hero"]["price"] * k for k in PRICE_GAP)
    need(low <= s["price"] <= high, f"{where}.price {s['price']} 이 키우는 유닛 값({d['hero']['price']})과 너무 다릅니다({low:.0f}~{high:.0f}). 한쪽이 싸면 인구를 채울 때 고민할 것이 없습니다.")
    need(s["bonus"] <= s["hit"] / 4, f"{where}.bonus 는 hit 의 1/4 아래여야 합니다. 업글 한 번에 너무 세지면 첫 몇 단계로 끝납니다.")
    need(s["elite"]["price"] > s["price"], f"{where}.elite.price 가 한 기 값({s['price']})보다 싸면 아무도 새로 뽑지 않습니다.")
    need(max(plan.second["price"], plan.hero["price"]) < 65536 and plan.second["hp"] * s["elite"]["hp"] < 8_000_000, f"{where} 의 값이 게임에 들어가지 않습니다.")
    need(0 < s["texts"]["tip"]["seconds"] < 3600, f"{where}.texts.tip.seconds 는 1~3600 초입니다.")


def one_body(plan):
    """게임은 능력치를 유닛 종류마다, 피해를 무기마다 하나만 둔다. 다르게 적은 것이 있으면 뒤의 값이 앞을 덮으므로 거절한다."""
    body, gun = {}, {}
    rows = [(f"foes.{k}", f["unit"], f["hp"], f["armor"]) for k, f in plan.foes.items()] + [(f"건물 {n['id']}", n["unit"], n["hp"], n["armor"]) for n in plan.nests]
    for where, unit, hp, armor in rows:
        first = body.setdefault(unit, (where, hp, armor))
        need(first[1:] == (hp, armor), f"{first[0]} 과 {where} 이 같은 {unit} 인데 값이 다릅니다(hp {first[1]}·armor {first[2]} / hp {hp}·armor {armor}). "
             f"체력과 방어는 유닛 종류마다 하나뿐이라 한쪽 값만 맵에 들어갑니다. {where} 의 unit 을 다른 것으로 바꾸거나 값을 같게 하세요.")
        need(not plan.stats[str(plan.number(unit))]["invincible"], f"{where} 의 {unit} 은 원래 무적이라 부술 수 없습니다. unit 을 바꾸세요.")
    ours = {plan.name(u[k]) for u in plan.squads for k in (*recipe.KIN, "healer") if k in u} | {plan.hero["producer"], plan.hero["forge"], *plan.hero["kit"]}
    both = sorted(ours & set(body))
    need(not both, f"{', '.join(both)} 은 사람 쪽 유닛·건물이라 {', '.join(body[u][0] for u in both)} 에 쓸 수 없습니다. unit 을 바꾸세요.")
    for k, f in plan.foes.items():
        for g in plan.guns(f["id"]):
            other = gun.setdefault(g, (k, f["raw"]))
            need(other[1] == f["raw"], f"foes.{other[0]} 과 foes.{k} 이 같은 무기를 쓰는데 hit 이 다릅니다. 피해는 무기마다 하나뿐입니다. 한쪽 unit 을 바꾸거나 hit 을 같게 하세요.")


def words(plan):
    d = plan.d
    t, names = d["texts"], d["names"]
    after = d["elite"].get("after")
    need(not d["base"] or t.get("arrived"), "texts.arrived 가 없습니다. 따로 떨어진 구역에서 뽑은 유닛이 시작 자리로 나올 때 나오는 글입니다.")
    pads = tuple(k for k in NAMES if k != "elite_pad" or not after)
    want = TEXTS + (("mailed", "wiped") if d["mail"] else ()) + (("warp_open",) if d["warp"] else ())
    empty = [k for k in want if not t.get(k)] + [k for k in pads + (("mailbox", "courier") if d["mail"] else ()) + (("warp",) if d["warp"] else ())
                                                 if not names.get(k)]
    need(not empty, "글이 비었습니다: " + ", ".join(empty))
    need(len(t["forces"]) == 2 and t["forces"][0] != t["forces"][1], "forces 는 사람 편과 적 편 이름 두 개입니다.")
    # 유닛을 바꾸면 적의 이름도 바뀐다. 키울 수 있는 유닛 이름은 어느 것도 글에 바로 적지 않는다
    labels = {r["label"] for r in plan.roster["heroes"]} | {plan.find(d["unit"])["healer_label"]}
    heroes = {word for r in plan.roster["heroes"] for word in (r["label"], r["elite_label"].split()[-1])}
    for key in pads:
        need(not any(word in names[key] for word in heroes), f"names.{key} 에 유닛 이름이 들어 있습니다. 유닛을 바꾸면 틀리니 하는 일로 적으세요: {names[key]}")
    flat = [v for v in t.values() if isinstance(v, str)] + t["briefing"] + [tip["text"] for tip in t["tips"]]
    if plan.second:
        more = plan.second_texts()
        labels |= {r["label"] for r in plan.roster["seconds"]}
        flat += [more["guide"], more["tip"]["text"], more["made"], more["both"], d["options"]["second"].get("role", "")]
        for word, text in (("second", more["guide"]), ("second_elite", more["guide"]), ("elite_pad", more["guide"]), ("second", more["tip"]["text"])):
            need("${" + word in text, f"options.second.texts 의 글에 ${{{word}}} 이야기가 없습니다. guide 는 무엇을 어떻게 뽑고 영웅으로 바꾸는지, tip 은 언제 쓰는지 적으세요: {text[:30]}")
    more = option_texts(plan)
    flat += more.values()
    for name, words_ in (("ranks", ("rank_pad", "apex", "rank_price")), ("gift", ("courier", "gift_amount"))):
        for word in words_ if d["options"].get(name) else ():
            need("${" + word in more[f"options.{name}.texts.guide"], f"options.{name}.texts.guide 에 ${{{word}}} 이야기가 없습니다. 어디에 가서 무엇을 얼마에 하는지 적으세요.")
    for text in flat:
        plan.say(text, nest="", score=0, inside="", count=1, level="", to=1)
        text = recipe.COLOR.sub("", text)          # 색은 화면에 글자로 나오지 않는다
        need(not re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로", text), f"조사는 ${{hero를}} 처럼 붙여 적으세요: {text[:30]}")
        need(not re.search(r"\$\{\w+\}(을|를|이|가|은|는|으로|로)(?=[ ,.!?]|$)", text), f"조사는 ${{hero를}} 처럼 괄호 안에 적어야 받침에 맞게 바뀝니다: {text[:30]}")
        for label in labels:
            need(label not in text, f"글에 '{label}' 이 그대로 있습니다. 유닛을 바꾸면 틀리니 자리표시(${{hero}}, ${{healer}})로 적으세요: {text[:30]}")
        need(all(len(line) <= 90 for line in text.split("\n")), f"한 줄이 너무 깁니다(90자 아래로): {text[:30]}")
    colors(plan)
    guide = " ".join([t["start"], t["objectives"], *t["briefing"], *(tip["text"] for tip in t["tips"])])
    for word, what in (("exchange_pad", "점수를 돈으로 바꾸는 비콘"), ("healer", "치료 유닛"), ("elite_pad", "영웅으로 바꾸는 비콘"), ("heal_pad", "회복 자리")):
        need("${" + (word if word != "elite_pad" or not after else "elite") in guide, f"안내문 어디에도 {what}(${{{word}}}) 이야기가 없습니다. start, tips, objectives 가운데 한 곳에 적으세요.")


def colors(plan):
    """임무 목표와 알림에는 색이 있어야 하고, 정한 다섯 가지만 쓴다. 대기실과 브리핑에는 넣지 않는다."""
    t = plan.d["texts"]
    used = lambda text: {int(a, 16) if a else ord(b) for a, b in recipe.COLOR.findall(text)}
    said = {k: t[k] for k in ("objectives", *NOTICES) if t.get(k)}
    said.update({f"tips[{i}]": tip["text"] for i, tip in enumerate(t["tips"])})
    if plan.second:
        more = plan.second_texts()
        said.update({"options.second.texts." + k: v for k, v in (("guide", more["guide"]), ("tip", more["tip"]["text"]), ("made", more["made"]), ("both", more["both"]))})
    said.update(option_texts(plan))
    for key, text in said.items():
        odd = sorted(used(text) - set(COLORS))
        need(not odd, f"{key} 에 안 쓰는 색 코드가 있습니다: {', '.join(f'{c:02x}' for c in odd)}. " + ", ".join(f"{c:02x} {n}" for c, n in COLORS.items()) + " 만 쓰세요.")
        need(key.startswith("tips") or used(text) - {2}, f"{key} 에 색이 없습니다. 눈에 먼저 들어와야 할 낱말을 색으로 띄우세요. NOTES 의 \"글\" 표를 보세요: {text[:30]}")
    lack = [COLORS[c] for c in (3, 6, 7) if c not in used(t["objectives"])]
    need(not lack, f"objectives 에 {', '.join(lack)} 이 없습니다. 이기는 조건은 초록(\\\\x07), 지는 조건은 빨강(\\\\x06), 비콘과 할 일은 노랑(\\\\x03)으로 띄우세요.")
    for key in ("description", "board", "briefing", "forces"):
        need(not any(used(text) for text in ([t[key]] if isinstance(t[key], str) else t[key])), f"{key} 에는 색을 넣지 않습니다. 대기실, 점수판, 브리핑 화면은 색이 다르게 나옵니다.")


# --- 그려진 땅 ---

def ground(cli, plan):
    """건물과 유닛 밑이 모두 걸을 수 있는 땅인지, 건물끼리 겹치지 않는지 본다."""
    w, h = plan.size
    tiles, grid, taken, out = scmap.tileset_tiles(cli, plan.tileset), cli.tiles(0, 0, w, h), {}, []
    def where(unit, x, y):
        """어느 칸에서 온 유닛인지. 고칠 곳을 가리키려고 쓴다."""
        d, spot = plan.d, (x / 32, y / 32)
        marks = [(f"nests 의 {n['id']}", n["at"]) for n in plan.nests] + [(f"posts[{i}]", p[1:]) for i, p in enumerate(d["posts"])]
        marks += [(f"home.{k}", d["home"][k]) for k in ("exchange", "elite", "heal", "start") if d["home"].get(k)] + [(f"home.yards[{i}]", (a + 5, b + 3)) for i, (a, b) in enumerate(d["home"]["yards"])]
        marks += [("warp.at", d["warp"]["at"])] if d["warp"] else []
        marks += [("mail.at", d["mail"]["at"])] if d["mail"] else []
        return min(marks, key=lambda m: math.dist(m[1], spot))[0]
    for unit, x, y, owner, _safe in plan.units():
        s = plan.stats[str(unit)]
        if unit in (101, 214) or s["flyer"]:
            continue
        a0, b0, big = (x - s["place_w"] * 16) // 32, (y - s["place_h"] * 16) // 32, s["place_w"] * s["place_h"] > 1
        for a in range(a0, a0 + s["place_w"]):
            for b in range(b0, b0 + s["place_h"]):
                if not (0 <= a < w and 0 <= b < h) or not tiles[grid[b][a]][1]:
                    out.append(f"{s['name']} ({a},{b}) 밑이 벽 → {where(unit, x, y)}")
                elif big and not tiles[grid[b][a]][2]:
                    out.append(f"{s['name']} ({a},{b}) 밑이 건물을 못 짓는 지형 → {where(unit, x, y)}")
                # 인구 건물은 한자리에 겹쳐 놓는다. 자리를 아끼려는 것이다
                elif big and taken.setdefault((a, b), (unit, x, y)) != (unit, x, y):
                    out.append(f"{s['name']} ({a},{b}) 겹침 → {where(unit, x, y)}")
    places = plan.locations()
    fields = {"horde": "hordes 의 at", "back": "그 방(rooms)으로 가는 길", "arrive": "home.start", "raid": "home.raid_spots", "trap": "traps 의 at·size", "warp": "warp.to", "nest": "nests 의 at", "heal": "home.heal", "boss": "boss.at"}
    for name, (x0, y0, x1, y1) in places.items():
        if name.startswith(("back-", "horde", "arrive", "raid", "trap", "warp-out", "nest-", "heal", "boss")):
            bad = [(a, b) for a in range(x0 // 32, (x1 + 31) // 32) for b in range(y0 // 32, (y1 + 31) // 32)
                   if not (a < w and b < h and tiles[grid[b][a]][1])]
            if len(bad) > ((x1 - x0) // 32) * ((y1 - y0) // 32) * .15:
                out.append(f"로케이션 {name} {bad[0]} 이 벽 위 → {next(v for k, v in fields.items() if name.startswith(k))}")
    need(not out, "놓을 수 없는 자리가 있습니다(→ 뒤가 고칠 칸): " + ", ".join(sorted(set(out))[:8]) + ". 벽이나 울퉁불퉁한 지형(Rocky 가 붙은 것 등)에서 떼거나 서로 띄우세요.")


def breadth(room):
    """방의 폭. 비스듬한 방은 둘레 상자로 재면 실제보다 넓게 나오므로, 안에 들어가는 가장 큰 원의 지름으로 잰다."""
    x0, y0, x1, y1 = terrain.box(room)
    return 2 * max(terrain.depth(room, x0 + (x1 - x0) * i / 40, y0 + (y1 - y0) * k / 40) for i in range(41) for k in range(41))


def flood(open_, start):
    far, todo, w, h = {start: 0}, deque([start]), len(open_[0]), len(open_)
    while todo:
        x, y = todo.popleft()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= n[0] < w and 0 <= n[1] < h and open_[n[1]][n[0]] and n not in far:
                far[n] = far[x, y] + 1
                todo.append(n)
    return far


def walks(cli, plan, doodads):
    """본진에서 건물까지, 건물에서 건물까지 걷는 길이를 재면서 길과 벽을 확인한다."""
    d, (w, h) = plan.d, plan.size
    grid = scmap.walk_grid(cli, plan.tileset, 0, 0, w, h)
    # 유닛 몸집이 지나갈 폭이 있는 칸만 길로 본다. 반 타일 눈금이다
    def room_for(half):
        return [[all(0 <= 2 * y + b < h * 4 and 0 <= 2 * x + a < w * 4 and grid[2 * y + b][2 * x + a] for a in (-half, 0, half) for b in (-half, 0, half))
                 for x in range(w * 2)] for y in range(h * 2)]
    # 길은 큰 유닛도 지나가야 하니 넉넉히, 새는 틈은 마린 하나(17×20 픽셀)도 못 지나가야 하니 빠듯하게 본다
    # 램프는 비스듬해서 좁다. 가장 큰 유닛인 울트라리스크(38×32 픽셀)가 지나가면 된다
    wide, tight = room_for(2 if any(r.get("ramp") for r in d["rooms"]) else 3), room_for(1)

    def cell(at):
        x, y = round(at[0] * 2), round(at[1] * 2)
        return min(((a, b) for a in range(x - 4, x + 5) for b in range(y - 4, y + 5) if 0 <= a < w * 2 and 0 <= b < h * 2 and wide[b][a]),
                   key=lambda c: math.dist(c, (x, y)), default=(x, y))
    home, far, gaps = flood(wide, cell(d["home"]["heal"])), {}, {}
    goals = {n["id"]: cell(n["at"]) for n in plan.nests}
    for name, at in {**goals, "보스 자리": cell(d["boss"]["at"]), "환전 비콘": cell(d["home"]["exchange"]), **({"영웅 비콘": cell(d["home"]["elite"])} if d["home"].get("elite") else {}),
                     **{f"야전 메딕 {i}": cell(a) for i, a in enumerate(d["aid"], 1)}, **{f"깔린 떼 {i}": cell(h["at"]) for i, h in enumerate(d["hordes"], 1)},
                     **({"지름길 비콘": cell(d["warp"]["at"]), "지름길 끝": cell(d["warp"]["to"])} if d["warp"] else {}),
                     **{f"숨은 적 자리 {i}": cell(t["at"]) for i, t in enumerate(d["traps"], 1)}}.items():
        need(at in home, f"본진에서 {name} 까지 길이 끊겼습니다. 그 방(rooms)으로 가는 길(from, via, width)이나 방 바닥(floor)을 고치세요. --land 로 지형을 볼 수 있습니다.")
        far[name] = home[at] / 2
    first = far[plan.nests[0]["id"]]
    need(first <= FIRST, f"첫 건물이 너무 멉니다({first:.0f}타일). {FIRST}타일 안에 두어야 처음부터 싸움이 납니다.")
    # 잠긴 길: 상자를 막으면 그 뒤로 못 가야 한다
    boxes = plan.locations()
    for r in d["rooms"]:
        if r.get("lock"):
            x0, y0, x1, y1 = (v / 16 for v in boxes[f"lock-{r['id']}"])
            shut = [[ok and not (x0 <= x <= x1 and y0 <= y <= y1) for x, ok in enumerate(row)] for y, row in enumerate(tight)]
            reach, inside = flood(shut, cell(d["home"]["heal"])), [n for n in plan.nests if n["room"] == r["id"]]
            need(all(goals[n["id"]] not in reach for n in inside) and cell(terrain.middle(r)) not in reach,
                 f"방 {r['id']} 앞을 막아도 돌아서 들어갈 수 있습니다. rooms 의 {r['id']} 에서 width 를 줄이거나 옆길을 없애세요.")
            need(cell(terrain.middle({"at": [(boxes[f'back-{r["id"]}'][0] + boxes[f'back-{r["id"]}'][2]) / 64,
                                             (boxes[f'back-{r["id"]}'][1] + boxes[f'back-{r["id"]}'][3]) / 64], "r": [1, 1]})) in reach,
                 f"방 {r['id']} 앞에서 밀려나는 자리가 막힌 곳 안입니다. rooms 의 {r['id']} 를 앞 방에서 더 띄우세요.")
    if d["base"]:
        need(cell(d["base"]["at"]) not in home, "뽑고 업글하는 구역(base)이 본진과 이어졌습니다. base.at 을 옮겨 벽으로 떼어 놓으세요.")
    if d["mail"]:
        need(cell(d["mail"]["at"]) not in home, "돈 보내는 방(mail)이 본진과 이어졌습니다. mail.at 을 옮겨 벽으로 떼어 놓으세요.")
    if not any(r.get("high") for r in d["rooms"]):        # 언덕과 낮은 땅이 맞붙은 맵은 트여 있는 것이 맞다. 잠근 길만 위에서 확인한다
        shortcuts(plan, tight)
    for name, at in goals.items():
        reach = flood(wide, at)
        for other, to in goals.items():
            gaps[name, other] = reach[to] / 2
    # 땅의 생김새
    tiles, names = cli.tiles(0, 0, w, h), scmap.group_terrain_name(plan.tileset)
    count = {}
    for row in tiles:
        for t in row:
            count[names.get(t >> 4)] = count.get(names.get(t >> 4), 0) + 1
    kinds = [k for k, n in count.items() if k and n >= w * h * .015]
    share = len(home) / (w * h * 4)         # 벽 위도 걷는 땅이라, 본진에서 갈 수 있는 땅만 센다
    low, high = HILLY if any(r.get("high") for r in d["rooms"]) else FLOOR
    need(low <= share <= high, f"걷는 땅이 {share:.0%} 입니다. {low:.0%}~{high:.0%} 라야 방과 길이 또렷합니다. rooms 의 r 과 width 를 고치세요.")
    need(len(kinds) >= 4, f"눈에 띄는 지형이 {len(kinds)}가지뿐입니다({', '.join(kinds)}). 방 바닥(floor)과 road_marks, wall_marks 로 4가지는 쓰세요.")
    need(doodads >= w * h / 250, f"바위나 풀이 {doodads}개뿐입니다. land.doodads 를 늘리거나 두대드가 있는 지형을 쓰세요.")
    return {"far": far | {("gap", a, b): v for (a, b), v in gaps.items()}, "share": share, "kinds": kinds, "doodads": doodads}


def shortcuts(plan, wide):
    """from 으로 잇지 않은 두 방이 벽 없이 이어지면 거절한다. 순서를 건너뛰고 갈 수 있게 된다."""
    w, h, owner, todo = len(wide[0]), len(wide), {}, deque()
    # 방 모서리에는 벽 위 땅이 걸친다. 본진에서 걸어갈 수 있는 땅만 본다
    x, y = (round(v * 2) for v in plan.home["heal"])
    begin = min(((a, b) for a in range(max(0, x - 6), min(w, x + 7)) for b in range(max(0, y - 6), min(h, y + 7)) if wide[b][a]), key=lambda c: math.dist(c, (x, y)), default=None)
    reach = flood(wide, begin) if begin else {}
    wide = [[ok and (x, y) in reach for x, ok in enumerate(row)] for y, row in enumerate(wide)]
    for r in plan.d["rooms"]:
        x0, y0, x1, y1 = terrain.box(r)
        for y in range(max(0, int(y0 * 2)), min(h, int(y1 * 2) + 1)):
            for x in range(max(0, int(x0 * 2)), min(w, int(x1 * 2) + 1)):
                if wide[y][x] and terrain.depth(r, x / 2, y / 2) >= 0 and (x, y) not in owner:
                    owner[x, y] = r["id"]
                    todo.append((x, y))
    linked = {frozenset((r["from"], r["id"])) for r in plan.d["rooms"] if r.get("from")}
    # 길은 두 방이 함께 쓰는 땅이다. 먼저 칠해 두면 방 둘레만 번진다
    lines = [(a, b, terrain.walk_line(line, .5), wide_) for a, b, line, wide_ in terrain.roads(plan.d["rooms"])]
    for a, b, line, _wide in lines:
        for i, (x, y) in enumerate(line):
            c = (round(x * 2), round(y * 2))
            if 0 <= c[0] < w and 0 <= c[1] < h and wide[c[1]][c[0]] and c not in owner:
                owner[c] = a if i < len(line) / 2 else b
                todo.append(c)
    while todo:
        x, y = todo.popleft()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if not (0 <= n[0] < w and 0 <= n[1] < h and wide[n[1]][n[0]]):
                continue
            if n not in owner:
                owner[n] = owner[x, y]
                todo.append(n)
            elif owner[n] != owner[x, y] and frozenset((owner[n], owner[x, y])) not in linked:
                fail(f"방 {owner[x, y]} 와 {owner[n]} 사이가 뚫려 순서를 건너뛸 수 있습니다({n[0] // 2},{n[1] // 2} 근처). rooms 의 at·r 로 두 방을 더 띄우거나 via 로 길을 돌리세요. wall_marks 가 걷는 지형이면 거리(둘째 값)를 늘리세요.")
