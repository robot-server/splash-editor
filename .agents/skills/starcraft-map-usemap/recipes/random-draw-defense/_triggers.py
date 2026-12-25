"""설계를 받아 트리거 글을 만든다. 자리와 값은 모두 인자로 온다."""
from __future__ import annotations

import _design  # noqa: F401  스킬의 scripts 폴더를 먼저 연다
import scmap
from _design import (BURROW, ENEMY, STIM, SYSTEM, V_ALIVE, V_BOSS, V_GAP, V_MODE, V_NEW, V_OUT, V_OVER,  # noqa: F401
                     V_QUEUE, V_ROUND, CliError)

ME = "Current Player"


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
        say("choose", names=d.text["list_join"].join(m["name"] for m in d.modes)),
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
                        [ore("Set To", m["ore"]), say("mode", name=m["name"], ore=m["ore"])], once=True))
    for p in d.humans:
        out.append(trig(f"Player {p}", [var(SYSTEM, V_MODE, "At least", 1)],
                        [move(boss, "Anywhere", loc(p, "home")), say("home")], once=True))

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
        acts = [put(ME, V_QUEUE, "Set To", x["count"]), put(ME, V_GAP, "Set To", 0), ore("Add", x["ore"]),
                say("last_round" if last else "first_round" if n == 1 else "round", n=n, income=x["ore"], **show(x))]
        if not last:
            acts.append(say("next", **show(rounds[n])))
        out.append(trig(humans, [here(n + 1), playing], acts, once=True))
    for k in r["kill_rewards"]:
        gifts = [f'Create Unit("{ME}", "{unit[g]}", {n}, "@out@")' for g, n in k["give"].items() if g != "ore"]
        text = d.text["reward_join"].join(
            d.text["reward_ore"].format(ore=n) if g == "ore" else d.text["reward_unit"].format(name=d.name(g), n=n)
            for g, n in k["give"].items())
        for p in d.humans if gifts else (0,):
            out.append(trig(f"Player {p}" if p else humans, [f'Kill("{ME}", "Men", At least, {k["kills"]})', playing],
                            [g.replace("@out@", loc(p, "out")) for g in gifts]
                            + ([ore("Add", k["give"]["ore"])] if "ore" in k["give"] else [])
                            + [say("reward", kills=k["kills"], reward=text)], once=True))

    for p in d.humans:
        out += zone_triggers(d, p, unit, say, here, playing)
    out += boss_triggers(d, humans, say)
    out += gift_triggers(d, humans, say)

    # 11. 끝. 마지막 라운드의 시간이 다 될 때까지 버티면 이긴다. 모두 탈락하면 진다.
    out.append(trig(humans, [here(end + 1), var(SYSTEM, V_OVER, "Exactly", 0)], [say("won"), "Victory()"], once=True))
    out.append(trig(humans, [var(SYSTEM, V_OVER, "At least", 1)], [say("all_lost"), "Defeat()"], once=True))
    out.append(trig(SYSTEM, [var(SYSTEM, V_ALIVE, "Exactly", 0)], [put(SYSTEM, V_OVER, "Set To", 1)], once=True))
    out.append(trig(SYSTEM, ["Always()"], [put(SYSTEM, V_ALIVE, "Set To", 0)]))
    return out


def zone_triggers(d, p, unit, say, here, playing):
    """한 사람 구역에서 일어나는 일."""
    r, boss, core = d.rules, d.commander, d.unit_of("core")
    who, L, out = f"Player {p}", lambda key: loc(p, key), []
    foes = lambda how, n: bring(ENEMY, "Men", L("arena"), how, n)
    # 6. 한 번에 한 마리씩 간격을 두고 내보낸다. 난이도는 체력 비율(프리셋)로 준다.
    for n, x in enumerate(d.rounds, 1):
        for i, _ in enumerate(d.modes, 1):
            out.append(trig(who, [here(n + 1), playing, var(SYSTEM, V_MODE, "Exactly", i),
                                  var(ME, V_QUEUE, "At least", 1), var(ME, V_GAP, "Exactly", 0)],
                            [f'Create Unit with Properties("{ENEMY}", "{x["unit"]}", 1, "{L("c0")}", {i})',
                             put(ME, V_QUEUE, "Subtract", 1), put(ME, V_GAP, "Set To", r["spawn_gap_cycles"])]))

    # 7. 뽑기·사기·고르기·팔기. 조종 유닛을 돌려보내므로 한 번 밟으면 한 번만 값이 나간다.
    on = lambda pad: bring(ME, boss, L(pad), "At least", 1)
    back = lambda pad: move(boss, L(pad), L("home"))
    rich = lambda n: f'Accumulate("{ME}", At least, {n}, ore)'
    poor = lambda n: f'Accumulate("{ME}", At most, {n - 1}, ore)'
    make = lambda role, n=1: f'Create Unit("{ME}", "{unit[role]}", {n}, "{L("out")}")'
    c = d.draw["cost"]
    for i, role in enumerate(d.draw["slots"]):
        bits = [f'Switch("Switch{b + 1}", {"set" if i >> b & 1 else "not set"})'
                for b in range(len(d.draw["slots"]).bit_length() - 1)]
        out.append(trig(who, [on("draw"), rich(c), *bits],
                        [back("draw"), ore("Subtract", c), make(role), say("drawn", name=d.name(role))]))
    out.append(trig(who, [on("draw"), poor(c)], [back("draw"), say("broke", cost=c)]))
    for i, s in enumerate(d.zone["shops"]):
        pad, c = f"shop{i}", s["cost"]
        out.append(trig(who, [on(pad), rich(c)], [back(pad), ore("Subtract", c), *(make(k, n) for k, n in s["give"].items()),
                        say("bought", what=d.text["list_join"].join(f"{d.name(k)} {n}" for k, n in s["give"].items()))]))
        out.append(trig(who, [on(pad), poor(c)], [back(pad), say("broke", cost=c)]))
    # 고르기는 조종 유닛 하나를 쓴다. 하나 남은 것까지 쓰면 뽑을 손이 없어져 놀이가 멈춘다.
    for i, x in enumerate(d.zone["picks"]):
        pad = f"pick{i}"
        out.append(trig(who, [on(pad), bring(ME, boss, "Anywhere", "At least", 2)],
                        [remove(ME, boss, 1, L(pad)), back(pad), make(x["role"]), say("picked", name=d.name(x["role"]))]))
        out.append(trig(who, [on(pad), bring(ME, boss, "Anywhere", "Exactly", 1)], [back(pad), say("last_one")]))
    for role, spec in [*d.materials.items(), *d.defenders.items()]:
        out.append(trig(who, [bring(ME, unit[role], L("sell"), "At least", 1)],
                        [remove(ME, unit[role], 1, L("sell")), ore("Add", spec["refund"]),
                         say("sold", name=d.name(role), refund=spec["refund"])]))
    out.append(trig(who, [on("sell")], [back("sell")]))
    # 8. 조합. 재료마다 정확한 수와 발판 위 전체 수를 함께 봐서 엉뚱한 유닛을 먹지 않는다.
    for m in d.merges:
        k = m["needs"].get("commander", 0)
        base = ([bring(ME, unit[x], L("merge"), "Exactly", v) for x, v in m["needs"].items()]
                + [bring(ME, "Men", L("merge"), "Exactly", sum(m["needs"].values()))])
        if k:
            out.append(trig(who, base + [bring(ME, boss, "Anywhere", "Exactly", k)], [back("merge"), say("last_one")]))
        out.append(trig(who, base + ([bring(ME, boss, "Anywhere", "At least", k + 1)] if k else []),
                        [remove(ME, "Men", "All", L("merge")), make(m["result"]), say("merged", name=d.name(m["result"]))]))
    # 광장으로 가는 비콘
    out.append(trig(who, [bring(ME, "Men", L("gate"), "At least", 1)], [move("Men", L("gate"), "arrive")]))

    # 9. 쌓인 수: 점수판, 경고, 탈락. 본진이 부서지면 그 사람 유닛이 모두 사라지고 남은 사람은 계속한다.
    step = 5
    for lo in range(0, r["lane_limit"], step):
        out.append(trig(who, [foes("At least", lo), foes("At most", lo + step - 1)],
                        [f'Set Score("{ME}", Set To, {lo}, Custom)']))
    for n in r["warn_at"]:
        out.append(trig(who, [foes("At least", n), playing], [say("warn", n=n)], once=True))
    clear = remove(ENEMY, "Men", "All", L("arena"))
    out.append(trig(who, [foes("At least", r["lane_limit"]), playing],
                    [put(ME, V_OUT, "Set To", 1), put(ME, V_QUEUE, "Set To", 0), clear,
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
    """자기 비콘에 올리면 집으로 돌아가고, 남의 비콘에 올리면 그 사람에게 준다."""
    out, boss, n = [], d.commander, d.rules["gift_ore"]
    core = d.unit_of("core")
    for p in d.humans:
        who, pad = f"Player {p}", f"gift{p}"
        others = [h for h in humans if h != who]
        out.append(trig(who, [bring(who, "Men", pad, "At least", 1)], [move("Men", pad, loc(p, "out"))]))
        if not others:
            continue
        there = bring(who, core, "Anywhere", "At least", 1)
        # 조종 유닛은 미네랄을 보내고 돌아온다. 다른 유닛은 주인이 바뀐다.
        out.append(trig(others, [bring(ME, boss, pad, "At least", 1), there, f'Accumulate("{ME}", At least, {n}, ore)'],
                        [move(boss, pad, "arrive"), ore("Subtract", n), ore("Add", n, who), say("gift_sent", to=p, ore=n)]))
        out.append(trig(others, [bring(ME, boss, pad, "At least", 1), there, f'Accumulate("{ME}", At most, {n - 1}, ore)'],
                        [move(boss, pad, "arrive"), say("broke", cost=n)]))
        out.append(trig(others, [bring(ME, boss, pad, "Exactly", 0), bring(ME, "Men", pad, "At least", 1), there],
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
    return "\r\n".join(lines)
