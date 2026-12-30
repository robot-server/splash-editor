"""설계를 받아 트리거 글을 만든다. 자리와 값은 모두 인자로 온다."""
from __future__ import annotations

import _design  # noqa: F401  스킬의 scripts 폴더를 먼저 연다
import _options
import scmap
from _design import (BUTTONS, ENEMY, MINE, SPIDER, STIM, SYSTEM, V_ALIVE, V_BOSS, V_GAP, V_MIX, V_MODE, V_NEW, V_OUT,
                     V_OVER, V_ROUND, V_SELL, CliError)

ME = "Current Player"
MIX_WAIT = 10                           # 조합 방에 이만큼 머물러도 안 합쳐지면 돌려보낸다 (바퀴)


def LOCATED(key):
    """구역 안의 자리 가운데 로케이션이 필요한 것."""
    return key in ("arena", "hold", "out") or key[0] == "c" and key[1:].isdigit()


def trig(owners, conds, acts, once=False):
    owners = [owners] if isinstance(owners, str) else owners
    acts = list(acts) + ([] if once else ["Preserve Trigger()"])
    if len(acts) > 64 or len(conds) > 16:
        raise CliError("트리거 하나에 조건 16개, 동작 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def loc(p, key):
    return f"P{p} {key}"


def bring(who, unit, where, how, n):
    return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'


def var(who, name, how, n):
    return f'Deaths("{who}", "{name}", {how}, {n})'


def put(who, name, how, n):
    return f'Set Deaths("{who}", "{name}", {how}, {n})'


def move(unit, at, to, n="All", who=ME):
    return f'Move Unit("{who}", "{unit}", {n}, "{at}", "{to}")'


def remove(who, unit, n, at):
    return f'Remove Unit At Location("{who}", "{unit}", {n}, "{at}")'


def ore(how, n, who=ME):
    return f'Set Resources("{who}", {how}, {n}, ore)'


def triggers(d) -> list[str]:
    """차례가 뜻이다. 사람 1~6, 적 7, 골격 8 의 차례로 돌고, 한 사람 안에서는 적힌 차례로 돈다."""
    unit, r, rounds = d.owned(), d.rules, d.rounds
    boss, core = d.commander, d.unit_of("core")
    humans = [f"Player {p}" for p in d.humans]
    say = lambda key, **kw: f'Display Text Message(Always Display, "{d.say(key, **kw)}")'
    here = lambda n: var(SYSTEM, V_ROUND, "Exactly", n)
    zeros = f'Countdown Timer(At most, 0)'
    out = []

    # 1. 시작. 카운트다운을 먼저 걸어야 0 으로 읽혀 바로 넘어가지 않는다.
    out.append(trig(ENEMY, ["Always()"], [f"Set Countdown Timer(Set To, {r['choose_time']})"], once=True))
    out += scmap.hyper_triggers(SYSTEM)
    out += scmap.part_ally_humans(humans)
    out.append(trig(humans, ["Always()"], [
        f'Set Mission Objectives("{objectives(d)}")',
        "Leaderboard Computer Players(disabled)",
        f'Leader Board Points("{d.say("leaderboard")}", Custom)',
        *(f'Display Text Message(Always Display, "{d.fill(s)}")' for s in d.text["messages"]["start"]),
        *([say("stim", names=d.join(x for x in d.defenders if d.stims(x)))] if STIM in d.open_techs() else []),
        *([say("mine", names=d.join(d.miners()))] if SPIDER in d.open_techs() else []),
        *(f'Display Text Message(Always Display, "{s}")' for s in _options.start_lines(d)),
        say("choose", names=d.text["list_join"].join(m["name"] for m in d.modes)), 'Center View("desk")',
    ], once=True))
    bits = len(d.draw["slots"]).bit_length() - 1
    out.append(trig(humans, ["Always()"],
                    [f'Set Switch("Switch{i + 1}", randomize)' for i in range(bits)]
                    + [f'Set Invincibility("{ME}", "Any unit", "Anywhere", enabled)']))
    # 살아 있는 사람은 바퀴마다 다시 센다. 빈 자리와 나간 사람은 트리거가 돌지 않아 저절로 빠진다.
    out.append(trig(humans, [bring(ME, core, "Anywhere", "At least", 1)], [put(SYSTEM, V_ALIVE, "Add", 1)]))

    # 2. 난이도. 먼저 올라간 사람의 것으로 정하고, 아무도 안 고르면 가운데 것으로 간다.
    for i, m in enumerate(d.modes, 1):
        out.append(trig(humans, [var(SYSTEM, V_MODE, "Exactly", 0), bring(ME, boss, f"mode{i}", "At least", 1)],
                        [put(SYSTEM, V_MODE, "Set To", i)], once=True))
    middle = (len(d.modes) + 1) // 2
    out.append(trig(ENEMY, [var(SYSTEM, V_MODE, "Exactly", 0), zeros], [put(SYSTEM, V_MODE, "Set To", middle)], once=True))
    out.append(trig(ENEMY, [var(SYSTEM, V_MODE, "At least", 1)],
                    [f"Set Countdown Timer(Set To, {r['prep_time']})", put(SYSTEM, V_ROUND, "Set To", 1)], once=True))
    for i in range(1, len(d.modes) + 1):
        out.append(trig(SYSTEM, [var(SYSTEM, V_MODE, "At least", 1)],
                        [remove(SYSTEM, d.pads["mode"], "All", f"mode{i}")], once=True))
    for i, m in enumerate(d.modes, 1):
        out.append(trig(humans, [var(SYSTEM, V_MODE, "Exactly", i)],
                        [ore("Set To", m["ore"]), say("mode", name=m["name"], ore=m["ore"]), say("home")], once=True))

    # 3. 라운드 시계. V_ROUND 는 (라운드 + 1) 이다. 1 은 준비 시간이다.
    for n, _ in enumerate(rounds, 1):
        t = r["final_time" if n == len(rounds) else "round_time"]
        out.append(trig(ENEMY, [here(n), zeros],
                        [put(SYSTEM, V_ROUND, "Set To", n + 1), f"Set Countdown Timer(Set To, {t})"], once=True))
    end = len(rounds) + 1
    out.append(trig(ENEMY, [here(end), zeros], [put(SYSTEM, V_ROUND, "Set To", end + 1)], once=True))
    # 4. 적은 모퉁이마다 다음 모퉁이로 가라는 명령을 다시 받는다.
    corners = len(d.zone["path"])
    orders = [f'Order("{ENEMY}", "Men", "{loc(p, f"c{i}")}", "{loc(p, f"c{(i + 1) % corners}")}", move)'
              for p in d.humans for i in range(corners)]
    out += [trig(ENEMY, ["Always()"], orders[i:i + 60]) for i in range(0, len(orders), 60)]

    # 5. 라운드가 열리면 사람마다 내보낼 수와 돈을 받는다.
    playing = var(ME, V_OUT, "Exactly", 0)
    for n, x in enumerate(rounds, 1):
        last = n == len(rounds)
        show = lambda y: {"name": d.name(y["id"]), "count": y["count"], "size": d.size(y["id"])}
        acts = [put(ME, d.v_queue, "Set To", x["count"]), put(ME, V_GAP, "Set To", 0), ore("Add", x["ore"]),
                say("last_round" if last else "first_round" if n == 1 else "round", n=n, income=x["ore"], **show(x))]
        if not last:
            acts.append(say("next", **show(rounds[n])))
        out.append(trig(humans, [here(n + 1), playing], acts, once=True))
    for k in r["kill_rewards"]:
        gifts = [f'Create Unit("{ME}", "{unit[g]}", {n}, "{"spare" if g == "commander" else "@out@"}")'
                 for g, n in k["give"].items() if g != "ore"]
        for p in d.humans if any("@out@" in g for g in gifts) else (0,):
            out.append(trig(f"Player {p}" if p else humans, [f'Kill("{ME}", "Men", At least, {k["kills"]})', playing],
                            [g.replace("@out@", loc(p, "out")) for g in gifts]
                            + ([ore("Add", k["give"]["ore"])] if "ore" in k["give"] else [])
                            + [say("reward", kills=k["kills"], reward=d.reward(k["give"]))], once=True))

    for p in d.humans:
        out += room_triggers(d, p, unit, say)
        out += zone_triggers(d, p, unit, say, here, playing)
    out += boss_triggers(d, humans, say)
    out += gift_triggers(d, humans, say)

    # 11. 끝. 마지막 라운드의 시간이 다 될 때까지 버티면 이긴다. 모두 탈락하면 진다.
    out.append(trig(humans, [here(end + 1), var(SYSTEM, V_OVER, "Exactly", 0)], [say("won"), "Victory()"], once=True))
    out.append(trig(humans, [var(SYSTEM, V_OVER, "At least", 1)], [say("all_lost"), "Defeat()"], once=True))
    out.append(trig(SYSTEM, [var(SYSTEM, V_ALIVE, "Exactly", 0)], [put(SYSTEM, V_OVER, "Set To", 1)], once=True))
    out.append(trig(SYSTEM, ["Always()"], [put(SYSTEM, V_ALIVE, "Set To", 0)]))
    return out


def room_triggers(d, p, unit, say):
    """한 사람이 함께 쓰는 방에서 하는 일. 뽑은 것과 고른 것이 자기 구역으로 가야 해서 사람마다 따로 둔다."""
    boss, who, out = d.commander, f"Player {p}", []
    on = lambda pad: bring(ME, boss, pad, "At least", 1)
    back = lambda pad: move(boss, pad, "desk")
    rich = lambda n: f'Accumulate("{ME}", At least, {n}, ore)'
    poor = lambda n: f'Accumulate("{ME}", At most, {n - 1}, ore)'
    make = lambda role, n=1, at=loc(p, "out"): f'Create Unit("{ME}", "{unit[role]}", {n}, "{at}")'
    # 6. 뽑기 방. 방의 조종 유닛은 비콘을 밟고 제자리로 돌아온다. 한 번 밟으면 한 번만 값이 나간다.
    # 뽑은 것은 조종 유닛까지 모두 구역으로 간다. 거기서는 조합 재료다.
    c = d.draw["cost"]
    for i, role in enumerate(d.draw["slots"]):
        bits = [f'Switch("Switch{b + 1}", {"set" if i >> b & 1 else "not set"})'
                for b in range(len(d.draw["slots"]).bit_length() - 1)]
        out.append(trig(who, [on("draw"), rich(c), *bits],
                        [back("draw"), ore("Subtract", c), make(role), say("drawn", name=d.name(role))]))
    out.append(trig(who, [on("draw"), poor(c)], [back("draw"), say("broke", cost=c)]))
    # 사 온 조종 유닛은 고르기 방으로 간다. 거기서 원하는 유닛으로 바꾸거나 재료로 구역에 보낸다.
    for i, s in enumerate(d.common["shops"]):
        pad, c = f"shop{i}", s["cost"]
        out.append(trig(who, [on(pad), rich(c)],
                        [back(pad), ore("Subtract", c),
                         *(make(k, n, "spare" if k == "commander" else loc(p, "out")) for k, n in s["give"].items()),
                         say("bought", what=d.text["list_join"].join(f"{d.name(k)} {n}" for k, n in s["give"].items()))]))
        out.append(trig(who, [on(pad), poor(c)], [back(pad), say("broke", cost=c)]))
    # 7. 고르기 방
    for i, x in enumerate(d.common["picks"]):
        out.append(trig(who, [on(f"pick{i}")],
                        [remove(ME, boss, 1, f"pick{i}"), make(x["role"]), say("picked", name=d.name(x["role"]))]))
    # 8. 버튼. 버튼 건물에서 뽑은 유닛은 나오는 순간 없어지고, 구역 가운데 비콘에 있던 유닛에게 일이 일어난다.
    hold = loc(p, "hold")
    for k, to in (("mix", "mix"), ("trade", "trade"), ("boss", "arrive")):
        out.append(trig(who, [bring(ME, d.button(k), "Anywhere", "At least", 1)],
                        [f'Remove Unit("{ME}", "{d.button(k)}")', move("Men", hold, to)]))
    out.append(trig(who, [bring(ME, d.button("sell"), "Anywhere", "At least", 1)],
                    [f'Remove Unit("{ME}", "{d.button("sell")}")', put(ME, V_SELL, "Set To", 1)]))
    # 한 번에 하나, 약한 것부터 판다. 섞어 올려도 조합한 유닛이 먼저 팔리지 않는다.
    goods = [("commander", d.roles["commander"]), *d.materials.items(),
             *sorted(d.defenders.items(), key=lambda x: x[1]["power"])]
    for role, spec in goods:
        out.append(trig(who, [var(ME, V_SELL, "At least", 1), bring(ME, unit[role], hold, "At least", 1)],
                        [put(ME, V_SELL, "Set To", 0), remove(ME, unit[role], 1, hold), ore("Add", spec["refund"]),
                         say("sold", name=d.name(role), refund=spec["refund"])]))
    out.append(trig(who, [var(ME, V_SELL, "At least", 1)], [put(ME, V_SELL, "Set To", 0)]))
    # 조합 방. 재료마다 정확한 수와 방 안의 전체 수를 함께 봐서 엉뚱한 유닛을 먹지 않는다.
    for m in d.merges:
        out.append(trig(who, [bring(ME, unit[x], "mix", "Exactly", v) for x, v in m["needs"].items()]
                        + [bring(ME, "Men", "mix", "Exactly", sum(m["needs"].values()))],
                        [remove(ME, "Men", "All", "mix"), make(m["result"]), put(ME, V_MIX, "Set To", 0),
                         say("merged", name=d.name(m["result"]))]))
    out += mission_triggers(d, p, unit, make)
    # 뜨는 강화 건물이 자리를 벗어나면 데려온다. 길에 내려앉으면 적이 막힌다.
    out += [trig(who, [bring(ME, u, loc(p, "lift"), "Exactly", 0), bring(ME, u, "Anywhere", "At least", 1)],
                 [move(u, "Anywhere", loc(p, "lift"))]) for u in _options.lifts(d)]
    out.append(trig(who, [bring(ME, "Men", "mix", "At least", 1)], [put(ME, V_MIX, "Add", 1)]))
    out.append(trig(who, [var(ME, V_MIX, "At least", MIX_WAIT)],
                    [put(ME, V_MIX, "Set To", 0), move("Men", "mix", loc(p, "out")), say("not_merged")]))
    # 보스 방에서 돌아오기
    out.append(trig(who, [bring(ME, "Men", "exit", "At least", 1)], [move("Men", "exit", loc(p, "out"))]))
    return out


def mission_triggers(d, p, unit, make):
    """선택 항목: 유닛을 모으면 보상을 한 번 받는다. Preserve 를 안 붙여 사람마다 한 번만 돈다.

    유닛을 남기는 것은 내 구역에 모이기만 하면 된다. 없애는 것은 조합 방에 딱 그만큼 보냈을 때만 받는다.
    모으던 유닛이 모르는 새 사라지지 않게 하려는 것이다.
    """
    out = []
    for m in _options.missions(d):
        if m["take"]:
            conds = [bring(ME, unit[x], "mix", "Exactly", v) for x, v in m["needs"].items()]
            conds.append(bring(ME, "Men", "mix", "Exactly", sum(m["needs"].values())))
            acts = [remove(ME, "Men", "All", "mix"), put(ME, V_MIX, "Set To", 0)]
        else:
            conds, acts = [bring(ME, unit[x], loc(p, "arena"), "At least", v) for x, v in m["needs"].items()], []
        if "until" in m:
            conds.append(var(SYSTEM, V_ROUND, "At most", m["until"] + 1))
        done = d.fill(d.options["missions"]["text"]["done"], needs=_options.needs_text(d, m["needs"]), reward=d.reward(m["give"]))
        acts += [ore("Add", n) if g == "ore" else make(g, n, "spare") if g == "commander" else make(g, n) for g, n in m["give"].items()]
        out.append(trig(f"Player {p}", conds, [*acts, f'Display Text Message(Always Display, "{done}")'], once=True))
    return out


def zone_triggers(d, p, unit, say, here, playing):
    """한 사람 구역에서 일어나는 일."""
    r, core = d.rules, d.unit_of("core")
    who, L, out = f"Player {p}", lambda key: loc(p, key), []
    foes = lambda how, n: bring(ENEMY, "Men", L("arena"), how, n)
    # 한 번에 한 마리씩 간격을 두고 내보낸다. 난이도는 체력 비율(프리셋)로 준다.
    for n, x in enumerate(d.rounds, 1):
        for i, _ in enumerate(d.modes, 1):
            out.append(trig(who, [here(n + 1), playing, var(SYSTEM, V_MODE, "Exactly", i),
                                  var(ME, d.v_queue, "At least", 1), var(ME, V_GAP, "Exactly", 0)],
                            [f'Create Unit with Properties("{ENEMY}", "{x["unit"]}", 1, "{L("c0")}", {i})',
                             put(ME, d.v_queue, "Subtract", 1), put(ME, V_GAP, "Set To", r["spawn_gap_cycles"])]))
    # 마인은 터뜨리지 않는다. 심으면 없어지면서 길의 적을 그만큼 데려간다.
    if SPIDER in d.open_techs():
        out.append(trig(who, [bring(ME, MINE, L("arena"), "At least", 1)],
                        [remove(ME, MINE, 1, L("arena")), remove(ENEMY, "Men", r["mine_kills"], L("arena"))]))

    # 9. 쌓인 수: 점수판, 경고, 탈락. 본진이 부서지면 그 사람 유닛이 모두 사라지고 남은 사람은 계속한다.
    step = 5
    for lo in range(0, r["lane_limit"], step):
        out.append(trig(who, [foes("At least", lo), foes("At most", lo + step - 1)],
                        [f'Set Score("{ME}", Set To, {lo}, Custom)']))
    for n in r["warn_at"]:
        out.append(trig(who, [foes("At least", n), playing], [say("warn", n=n)], once=True))
    clear = remove(ENEMY, "Men", "All", L("arena"))
    out.append(trig(who, [foes("At least", r["lane_limit"]), playing],
                    [put(ME, V_OUT, "Set To", 1), put(ME, d.v_queue, "Set To", 0), clear,
                     f'Kill Unit("{ME}", "{core}")', f'Remove Unit("{ME}", "Men")', say("lost")], once=True))
    out.append(trig(who, [var(ME, V_GAP, "At least", 1)], [put(ME, V_GAP, "Subtract", 1)]))
    return out


def boss_triggers(d, humans, say):
    """10. 보스 건물. 나온 뒤 기한 안에 못 부수면 다 같이 진다."""
    out = []
    here = lambda how, n: var(SYSTEM, V_ROUND, how, n + 1)
    for k, b in enumerate(d.bosses, 1):
        guard = b.get("guard")
        clear = [move("Men", spot, "arrive", who=h) for h in humans for spot in ("boss", *(["guard"] if guard else []))]
        make = [f'Create Unit("{ENEMY}", "{x["unit"]}", 1, "{at}")'
                for x, at in ((b, "boss"), (guard, "guard")) if x]
        # 보스 자리에 서 있던 유닛을 먼저 치운다. 그대로 두면 건물이 안 놓일 수 있다.
        out.append(trig(ENEMY, [here("Exactly", b["from"])], [*clear, *make, put(SYSTEM, V_NEW, "Set To", 3)], once=True))
        out.append(trig(humans, [here("Exactly", b["from"])],
                        [say("boss", name=d.name(b["id"]), until=b["until"]),
                         *([say("guard", name=d.name(guard["id"]), boss=d.name(b["id"]))] if guard else []),
                         'Minimap Ping("boss")'], once=True))
        alive = bring(ENEMY, b["unit"], "Anywhere", "At least", 1)
        dead = [var(SYSTEM, V_BOSS, "Exactly", k), bring(ENEMY, b["unit"], "Anywhere", "Exactly", 0)]
        out.append(trig(humans, dead, [ore("Add", b["ore"]), say("boss_dead", name=d.name(b["id"]), ore=b["ore"])], once=True))
        out.append(trig(humans, [here("Exactly", b["until"] - 1), alive], [say("boss_warn", name=d.name(b["id"]))], once=True))
        out.append(trig(humans, [here("At least", b["until"]), alive],
                        [say("boss_fail", name=d.name(b["id"])), "Defeat()"], once=True))
        if guard:
            for how, n, on in (("At least", 1, "enabled"), ("Exactly", 0, "disabled")):
                out.append(trig(ENEMY, [var(SYSTEM, V_BOSS, "Exactly", k), bring(ENEMY, guard["unit"], "Anywhere", how, n)],
                                [f'Set Invincibility("{ENEMY}", "{b["unit"]}", "Anywhere", {on})']))
        # 체력은 살아 있는 사람 수와 난이도에 맞춘다. 혼자서도 부술 수 있어야 한다.
        for i, m in enumerate(d.modes, 1):
            for n in d.humans:
                pct = max(1, round(m["hp"] * n / d.players))
                out.append(trig(SYSTEM, [var(SYSTEM, V_NEW, "Exactly", 1), here("Exactly", b["from"]),
                                         var(SYSTEM, V_MODE, "Exactly", i), var(SYSTEM, V_ALIVE, "Exactly", n)],
                                [f'Modify Unit Hit Points("{ENEMY}", "{x["unit"]}", {pct}, 0, "Anywhere")'
                                 for x in (b, guard) if x], once=True))
        out.append(trig(SYSTEM, [var(SYSTEM, V_NEW, "Exactly", 1), here("Exactly", b["from"])],
                        [put(SYSTEM, V_BOSS, "Set To", k)], once=True))
    out.append(trig(SYSTEM, [var(SYSTEM, V_NEW, "At least", 1)], [put(SYSTEM, V_NEW, "Subtract", 1)]))
    return out


def gift_triggers(d, humans, say):
    """남 돕기. 뽑기 방의 비콘은 돈을 보내고, 선물 방의 비콘은 유닛을 넘긴다."""
    out, boss, n = [], d.commander, d.rules["gift_ore"]
    core = d.unit_of("core")
    for p in d.humans:
        who, pad, purse = f"Player {p}", f"gift{p}", f"send{p}"
        others = [h for h in humans if h != who]
        # 선물 방의 자기 비콘에 있는 것은 자기 구역으로 간다. 남이 준 것도 주인이 바뀐 다음 바퀴에 이렇게 온다.
        out.append(trig(who, [bring(who, "Men", pad, "At least", 1)], [move("Men", pad, loc(p, "out"))]))
        out.append(trig(who, [bring(who, boss, purse, "At least", 1)], [move(boss, purse, "desk")]))
        if not others:
            continue
        there = bring(who, core, "Anywhere", "At least", 1)
        out.append(trig(others, [bring(ME, boss, purse, "At least", 1), there, f'Accumulate("{ME}", At least, {n}, ore)'],
                        [move(boss, purse, "desk"), ore("Subtract", n), ore("Add", n, who), say("gift_sent", to=p, ore=n)]))
        out.append(trig(others, [bring(ME, boss, purse, "At least", 1), there, f'Accumulate("{ME}", At most, {n - 1}, ore)'],
                        [move(boss, purse, "desk"), say("broke", cost=n)]))
        out.append(trig(others, [bring(ME, "Men", pad, "At least", 1), there],
                        [f'Give Units to Player("{ME}", "{who}", "Men", All, "{pad}")', say("gift_got", to=p)]))
    return out


def objectives(d):
    t = d.text
    lines = [d.fill(x, strong_small=d.strong(2), strong_large=d.strong(1)) for x in t["objectives"]]
    for m in d.merges:
        needs = t["recipe_join"].join(t["recipe_need"].format(name=d.name(k), n=v) for k, v in m["needs"].items())
        lines.append(t["recipe_line"].format(needs=needs, result=d.name(m["result"])))
    if STIM in d.open_techs():
        lines += ["", d.fill(t["objective_stim"], names=d.join(x for x in d.defenders if d.stims(x)))]
    if SPIDER in d.open_techs():
        lines += ["", d.fill(t["objective_mine"], names=d.join(d.miners()))]
    return "\r\n".join([*lines, *_options.objective_lines(d)])
