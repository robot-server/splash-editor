"""이 놀이를 이루는 트리거. 값과 자리는 모두 설계에서 받는다.

사람은 1번부터, 적은 언제나 8번이다. 8번이 하이퍼 트리거와 라운드 시계도 맡는다.
"""
from __future__ import annotations

import items
from design import BOX, CliError, Design, PASS, SPARE, TIMER, needed, scmap

FOE = "Player 8"
ME = "Current Player"
ALIVE, STACKED, LEFT, DONE = 1, 2, 3, 4     # state 칸의 값. 0 은 들어오지 않은 자리. DONE 은 다 비우고 남을 기다리는 사람
TOLD = 6                                    # DONE 인데 기다리라는 글을 이미 봤음
# 사람마다 '지금 하고 있다' 는 표시. 게임은 빈자리, 진 사람, 나간 사람 칸에 적는 것을 무시하고 읽은 값도 믿을 수 없어 8번 칸에 둔다.
# 8번은 건물을 갖지 않으므로 건물의 죽음 수는 저절로 안 오른다.
HERE = ("Terran Supply Depot", "Terran Refinery", "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Science Facility")
CROWD = "Terran Bunker"                     # 처음에 앉은 사람 수. 마지막 한 사람을 가릴 때만 쓴다
BEAT = 12                                   # 표시가 이만큼의 바퀴(1초쯤) 동안 안 찍히면 나간 것으로 본다
LATE = 5                                    # 선택 항목 '기한 있는 보스' 를 켰을 때만: 시간 안에 보스를 못 잡음


def trig(owners, conds, acts, once=False):
    owners = [owners] if isinstance(owners, str) else owners
    acts = list(acts) + ([] if once else ["Preserve Trigger()"])
    if len(acts) > 64 or len(conds) > 16:
        raise CliError("트리거 하나에 조건 16개, 동작 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def at(p, key):
    """사람 p 의 구역 안 자리 이름."""
    return f"{p}-{key}"


def pad(copy, key):
    """상점 copy 의 자리 이름."""
    return f"S{copy}-{key}"


def slots(des: Design) -> dict[str, str]:
    """죽음 수 칸. 사람 칸과 8번 칸은 주인이 달라 같은 유닛을 나눠 쓴다."""
    play = {*des.crew.values(), *(d["unit"] for d in des.guns.values()), *(f["unit"] for f in des.foes.values()),
            *des.buildings(), *items.units(des).values()}
    res, spare, v = scmap.MapResources(play), iter(SPARE), {}
    for k in ("state", "seen", "line", "warn", "user1", "user2", *(("rest", "cast") if des.items else ())):
        try:
            v[k] = res.counter(k)
        except CliError:                     # 이 맵에 안 나오는 동물의 칸을 쓴다
            v[k] = next(spare, None)
            if v[k] is None:
                raise CliError("죽음 수 칸이 모자랍니다. 유닛 종류를 줄이거나 options.items 를 빼세요")
    return v | {"round": v["state"], "left": v["seen"], "gap": v["line"], "crowd": CROWD} | {f"here{p}": HERE[p - 1] for p in range(1, des.people + 1)}


def playing(V, p):
    """8번이 보는 조건: p 가 앉아 있고 아직 안 끝났다."""
    return f'Deaths("{FOE}", "{V[f"here{p}"]}", At least, 1)'


def triggers(des: Design) -> list[str]:
    rules, V, last = des.rules, slots(des), len(des.rounds)
    people = range(1, des.people + 1)
    humans = [f"Player {p}" for p in people]
    msg = lambda s: f'Display Text Message(Always Display, "{s}")'
    say = lambda key, **kw: msg(des.say(key, **kw))
    ore = lambda how, n, who=ME: f'Set Resources("{who}", {how}, {n}, ore)'
    put = lambda who, k, how, n: f'Set Deaths("{who}", "{V[k]}", {how}, {n})'
    has = lambda who, k, how, n: f'Deaths("{who}", "{V[k]}", {how}, {n})'
    timer = lambda s: f"Set Countdown Timer(Set To, {round(s / TIMER)})"
    stack = lambda p, how, n: f'Bring("{FOE}", "Any unit", "{at(p, "zone")}", {how}, {n})'
    common, due = des.common(), des.due()
    late = lambda key, **kw: msg(des.option_say("boss_deadline", key, **kw))
    snd = lambda key: sound(des, key)
    out = scmap.hyper_triggers(FOE) + scmap.part_ally_humans(humans)

    # 준비. 시계를 먼저 걸어야 0 으로 읽혀 1라운드가 바로 열리지 않는다.
    out.append(trig(FOE, ["Always()"], [timer(rules["prep_seconds"])], once=True))
    out.append(trig(humans, ["Always()"], [
        put(ME, "state", "Set To", ALIVE), ore("Set To", rules["start_ore"]),
        f'Set Mission Objectives("{goals(des)}")', "Leaderboard Computer Players(disabled)",
        f'Leader Board Kills("{des.say("board")}", "Men")',
        *(msg(des.text(s, **common)) for s in des.texts["start"]),
        msg(des.price_list()),
        *([late("start", rounds=des.due_rounds())] if due else []),
        *([msg(des.option_say("items", "start", token=des.items["token"]["name"], max=des.items["max"]))] if des.items else []),
        *([put(FOE, "crowd", "Add", 1)] if rules["end"] == "last_one" else [])], once=True))
    for p in people if rules.get("start_units") else ():
        out.append(trig(f"Player {p}", ["Always()"], [f'Create Unit("{ME}", "{des.guns[r]["unit"]}", {n}, "{at(p, "in")}")' for r, n in rules["start_units"].items()], once=True))
    out.append(trig(humans, ["Always()"], [f'Set Invincibility("{ME}", "Any unit", "Anywhere", enabled)',
                                           *(f'Set Switch("Switch{i}", randomize)' for i in range(1, max([rules["luck_switches"], *map(des.luck, des.trade)]) + 1))]))
    # 사람은 하고 있는 동안 바퀴마다 표시를 찍고, 8번은 바퀴마다 하나씩 뺀다. 끝나면 곧바로 0 으로 만든다
    for p in people:
        out.append(trig(f"Player {p}", [has(ME, "state", "Exactly", ALIVE)], [put(FOE, f"here{p}", "Set To", BEAT)]))
    out += [trig(FOE, [playing(V, p)], [put(FOE, f"here{p}", "Subtract", 1)]) for p in people]
    end = lambda p, how: [put(f"Player {p}", "state", "Set To", how), put(FOE, f"here{p}", "Set To", 0)]
    for p in people:                         # 들어오지 않은 자리의 물건을 치운다
        out.append(trig(FOE, ["Elapsed Time(At least, 3)", has(f"Player {p}", "state", "Exactly", 0)],
                        [f'Remove Unit("Player {p}", "Any unit")'], once=True))

    # 기한 있는 보스. 라운드 시계가 곧 기한이다. 시계를 다시 거는 트리거보다 앞에 있어야 0 인 순간을 본다.
    for n, b in due.items():
        for p in people:
            out.append(trig(FOE, [has(FOE, "round", "Exactly", n), playing(V, p), "Countdown Timer(At most, 0)",
                                  f'Bring("{FOE}", "{des.foes[b]["unit"]}", "{at(p, "zone")}", At least, 1)'],
                            end(p, LATE), once=True))

    # 라운드 시계. 8번의 round 칸이 라운드 번호다. 이 칸이 바뀌는 때가 새 라운드가 열리는 때다.
    for n in range(1, last + 1):
        out.append(trig(FOE, ["Countdown Timer(At most, 0)", "Elapsed Time(At least, 3)", has(FOE, "round", "Exactly", n - 1)],
                        [put(FOE, "round", "Set To", n), put(FOE, "left", "Set To", des.ticks(n)), put(FOE, "gap", "Set To", round(des.round(n)["delay"] / PASS)),
                         timer(des.round(n)["seconds"] + (rules["final_seconds"] if n == last else 0))], once=True))
    mouths = des.land["arena"]["mouths"]
    for n in range(1, last + 1):
        r = des.round(n)
        for p in people:
            alive = [has(FOE, "round", "Exactly", n), playing(V, p)]
            out.append(trig(FOE, [*alive, has(FOE, "gap", "Exactly", 0), has(FOE, "left", "At least", 1)],
                            [f'Create Unit("{FOE}", "{des.foes[f]["unit"]}", {c}, "{at(p, f"way{m}")}")'
                             for m in mouths for f, c in r["foes"].items() if m in des.mouths(n, f)]))
            if r["bosses"]:                  # 열릴 때는 아직 하나도 안 나온 바퀴에, 끝에는 다 나온 바퀴에. 여럿이면 입구를 나눠 나온다
                when = has(FOE, "left", "At least", des.ticks(n)) if r["boss_when"] == "start" else has(FOE, "left", "Exactly", 0)
                out.append(trig(FOE, [*alive, when], [f'Create Unit("{FOE}", "{des.foes[b]["unit"]}", 1, "{at(p, f"way{mouths[i % len(mouths)]}")}")'
                                                      for i, b in enumerate(r["bosses"])], once=True))
        out += items.spawns(des, V, n)
    for gap in sorted({des.round(n)["gap"] for n in range(1, last + 1)}):        # 간격이 같은 라운드끼리 묶는다
        same = [n for n in range(1, last + 1) if des.round(n)["gap"] == gap]
        for a, b in runs(same):
            out.append(trig(FOE, [has(FOE, "round", "At least", a), has(FOE, "round", "At most", b), has(FOE, "gap", "Exactly", 0), has(FOE, "left", "At least", 1)],
                            [put(FOE, "left", "Subtract", 1), put(FOE, "gap", "Set To", max(1, round(gap / PASS)))]))
    out.append(trig(FOE, [has(FOE, "gap", "At least", 1)], [put(FOE, "gap", "Subtract", 1)]))
    k = len(des.land["arena"]["way"])
    out.append(trig(FOE, ["Always()"], [f'Order("{FOE}", "Any unit", "{at(p, f"way{i}")}", "{at(p, f"way{(i + 1) % k}")}", move)'
                                        for p in people for i in range(k)]))

    # 쌓임·탈락·끝
    for p in people:
        who = f"Player {p}"
        alive = playing(V, p)
        out.append(trig(FOE, [alive, stack(p, "At least", rules["stack_limit"])], end(p, STACKED)))
        done = [has(FOE, "round", "Exactly", last), alive]
        out += [trig(FOE, conds, end(p, how)) for conds, how in finish(des, p, done, has, stack)]
        # 진 사람과 나간 사람의 구역을 치운다. 나간 사람의 적을 두면 맵 전체의 유닛 한도를 먹는다
        out.append(trig(FOE, [has(FOE, f"here{p}", "Exactly", 0)],
                        [f'Remove Unit At Location("{FOE}", "Any unit", All, "{at(p, "zone")}")', *items.sweep(des, who)]))
        for i, n in enumerate(rules["warn_at"], 1):
            out.append(trig(who, [has(ME, "warn", "At most", i - 1), stack(p, "At least", n)],
                            [put(ME, "warn", "Set To", i), say("warn", n=n, limit=rules["stack_limit"]), *snd("warn")]))
        out.append(trig(who, [has(ME, "warn", "At least", 1), stack(p, "At most", rules["warn_at"][0] * 2 // 3)],
                        [put(ME, "warn", "Set To", 0)]))
    out.append(trig(humans, [has(ME, "state", "Exactly", STACKED)], [say("lost_stack", **common), *snd("lost"), "Defeat()"], once=True))
    if rules["end"] in ("clear", "boss"):
        out.append(trig(humans, [has(ME, "state", "Exactly", LEFT)], [say("lost_end"), *snd("lost"), "Defeat()"], once=True))
    # 한 사람이 이기는 순간 아직 승패가 없는 사람은 모두 진다. 그래서 먼저 비운 사람은 아무도 안 남을 때까지 기다렸다가 같은 바퀴에 함께 이긴다.
    # 기다리는 사람은 here 가 0 이라 8번이 더는 지는 조건을 보지 않고, 구역도 계속 비워 준다.
    for p in people if "wait" in needed(des) else ():
        out.append(trig(humans, [has(ME, "state", "Exactly", DONE), playing(V, p)], [say("wait"), put(ME, "state", "Set To", TOLD)]))
    for state in (DONE, TOLD):
        out.append(trig(humans, [has(ME, "state", "Exactly", state), *(has(FOE, f"here{p}", "Exactly", 0) for p in people)], [say("won"), *snd("won"), "Victory()"], once=True))
    for n, b in due.items():
        # 못 잡은 것이 정해진 바퀴에 시계도 다음 라운드로 넘어가 있다
        out.append(trig(humans, [has(ME, "state", "Exactly", LATE), has(FOE, "round", "Exactly", n + 1)], [late("lost", boss=des.name(b)), "Defeat()"], once=True))
        for left in des.deadline["warn_at"]:
            for p in people:
                out.append(trig(f"Player {p}", [has(FOE, "round", "Exactly", n), has(ME, "state", "Exactly", ALIVE), f"Countdown Timer(At most, {left})",
                                                f'Bring("{FOE}", "{des.foes[b]["unit"]}", "{at(p, "zone")}", At least, 1)'],
                                [late("left", boss=des.name(b), clock=left)], once=True))

    # 라운드가 열릴 때 사람마다 한 번
    for n in range(1, last + 1):
        r = des.round(n)
        acts = [put(ME, "seen", "Set To", n), ore("Add", r["ore"])]
        kw = dict(n=n, rounds=last, wave=des.wave(n))
        prize = [ore_ for _, _, ore_, k in des.prizes() if k == n]
        acts.append(say("round_boss", boss=", ".join(des.name(b) for b in r["bosses"]), ore=sum(prize), **kw) if r["bosses"] else
                    say("round", ground=des.size_of(next(iter(r["foes"]))), **kw))
        acts += [say("next", n=n + 1, wave=des.wave(n + 1))] if "next" in des.texts and n < last else []
        acts += snd("boss" if r["bosses"] and "boss" in des.data.get("sounds", {}) else "round")
        acts += [msg(des.price_list())] * (n in rules.get("price_rounds", []))
        acts += [say("last", limit=rules["stack_limit"])] * (n == last)
        for key, k in (("now", n), ("next", n + 1)):
            if k in due:
                acts.append(late(key, n=k, boss=des.name(due[k]), clock=des.clock(k)))
        if des.items and any(row["round"] == n for row in des.items.get("carrier", {}).get("rounds", [])):
            acts.append(msg(des.option_say("items", "box", token=des.items["token"]["name"], carrier=des.name(BOX))))
        for role, d in des.shop.items():
            if d.get("until") == n - 1:
                acts.append(say("closed", name=des.name(role)))
            elif d.get("until") == n and n > 1:
                acts.append(say("early", name=des.name(role), n=n))
            if d.get("late", {}).get("round") == n:
                acts.append(say("raised", name=des.name(role), price=d["late"]["price"]))
        out.append(trig(humans, [has(FOE, "round", "Exactly", n), has(ME, "seen", "Exactly", n - 1),
                                 has(ME, "state", "Exactly", ALIVE)], acts))

    for b, k, prize, _ in des.prizes():          # 같은 보스가 여러 번 나오면 몇 마리째인지로 센다
        if prize:
            out.append(trig(humans, [f'Kill("{ME}", "{des.foes[b]["unit"]}", At least, {k})'], [ore("Add", prize), say("boss_down", boss=des.name(b), ore=prize)], once=True))
    if "Zerg Hive" in des.around(des.buildings()):      # 하이브에서 라바가 나와 돌아다니지 않게 한다
        out.append(trig(humans, ["Always()"], [f'Remove Unit("{ME}", "Zerg Larva")']))
    # 나는 유닛은 남의 구역에 들어가면 제 언덕으로 돌아온다
    for unit in [d["unit"] for d in des.guns.values() if des.stats[d["unit"]]["flyer"]]:
        for p in people:
            out += [trig(f"Player {p}", [f'Bring("{ME}", "{unit}", "{at(q, "zone")}", At least, 1)'],
                         [f'Move Unit("{ME}", "{unit}", All, "{at(q, "zone")}", "{at(p, "in")}")']) for q in people if q != p]

    # 먼저 가진 계열부터 rules.upgrade.lines 개까지만 강화 건물을 남긴다. line 칸은 고른 계열을 비트로 모은 값이다. 모두 남기면 트리거가 없다.
    all_, keep = des.buildings(), rules["upgrade"]["lines"]
    for mask in range(1 << len(all_)) if keep < len(all_) else ():
        if mask.bit_count() >= keep:
            continue
        for i, b in enumerate(all_):
            if mask >> i & 1:
                continue
            new = mask | 1 << i
            left = [x for k, x in enumerate(all_) if new >> k & 1]
            stay = left + des.around(left)
            gone = [x for x in all_ + des.around(all_) if x not in stay]
            done = [*(f'Remove Unit("{ME}", "{x}")' for x in gone), say("line", building=", ".join(map(des.name, left)))] * (new.bit_count() == keep)
            for role, d in des.guns.items():
                if des.building(role) == b:
                    out.append(trig(humans, [has(ME, "line", "Exactly", mask), f'Command("{ME}", "{d["unit"]}", At least, 1)'],
                                    [put(ME, "line", "Set To", new), *done]))
    for copy, s in enumerate(des.land["shops"], 1):
        out += shop(des, V, copy, s["people"])
    return out + items.triggers(des, V)


def runs(ns):
    """이어진 수끼리 (처음, 끝) 으로 묶는다."""
    out = []
    for n in ns:
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def sound(des, key):
    path = des.data.get("sounds", {}).get(key)
    return [f'Play WAV("{scmap.wav_trigger_literal(path)}", 0)'] if path else []


def finish(des, p, done, has, stack):
    """마지막 라운드에서 p 의 끝을 정하는 (조건들, 결과). 끝맺음마다 다르다."""
    zero, end = "Countdown Timer(At most, 0)", des.rules["end"]
    if end == "clear":
        return [([*done, zero, stack(p, "At least", 1)], LEFT),
                ([*done, has(FOE, "left", "Exactly", 0), has(FOE, "gap", "Exactly", 0), stack(p, "Exactly", 0)], DONE)]
    if end == "boss":
        kinds = dict.fromkeys(des.foes[b]["unit"] for b in des.round(len(des.rounds))["bosses"])
        dead = [f'Bring("{FOE}", "{u}", "{at(p, "zone")}", Exactly, 0)' for u in kinds]
        return [([*done, zero, f'Bring("{FOE}", "{u}", "{at(p, "zone")}", At least, 1)'], LEFT) for u in kinds] + [([*done, has(FOE, "left", "Exactly", 0), has(FOE, "gap", "Exactly", 0), *dead], DONE)]
    alone = [([has(FOE, "crowd", "At least", 2), done[-1], *(has(FOE, f"here{q}", "Exactly", 0) for q in range(1, des.people + 1) if q != p)], DONE)] if end == "last_one" else []
    return alone + [([*done, zero], DONE)]


def shop(des, V, copy, people):
    """상점 하나: 유닛 사기, 교환권 받기·사기·쓰기. 심부름 유닛을 돌려보내므로 한 번에 한 번만 값이 나간다."""
    rules, owners, crew = des.rules, [f"Player {p}" for p in people], des.crew
    say = lambda key, **kw: f'Display Text Message(Always Display, "{des.say(key, **kw)}")'
    snd = lambda key: sound(des, key)
    ore = lambda how, n: f'Set Resources("{ME}", {how}, {n}, ore)'
    on = lambda unit, key, n=1: f'Bring("{ME}", "{unit}", "{pad(copy, key)}", At least, {n})'
    back = lambda unit, key, home: f'Move Unit("{ME}", "{unit}", All, "{pad(copy, key)}", "{pad(copy, home)}")'
    rich = lambda n: f'Accumulate("{ME}", At least, {n}, ore)'
    poor = lambda n: f'Accumulate("{ME}", At most, {n - 1}, ore)'
    before = lambda n: f'Deaths("{FOE}", "{V["round"]}", At most, {n})'
    since = lambda n: f'Deaths("{FOE}", "{V["round"]}", At least, {n})'
    out, run, last = [], crew["runner"], len(des.rounds)

    for i, (role, d) in enumerate(des.shop.items(), 1):
        key, phases = f"shop{i}", []
        end, late = d.get("until", last), d.get("late")
        if late:
            phases = [(d["price"], [before(late["round"] - 1)]), (late["price"], [since(late["round"])])]
        else:
            phases = [(d["price"], [])]
        if "until" in d:
            phases = [(c, [*w, before(end)]) for c, w in phases]
            out.append(trig(owners, [on(run, key), since(end + 1)], [back(run, key, "home"), say("closed", name=des.name(role))]))
            out.append(trig(FOE, [since(end + 1)], [f'Remove Unit At Location("Player 12", "Any unit", All, "{pad(copy, f"show{i}")}")'], once=True))
        for cost, when in phases:
            out.append(trig(owners, [on(run, key), poor(cost), *when], [back(run, key, "home"), say("poor", price=cost), *snd("poor")]))
            for p in people:
                out.append(trig(f"Player {p}", [on(run, key), rich(cost), *when],
                                [back(run, key, "home"), ore("Subtract", cost),
                                 f'Create Unit("{ME}", "{d["unit"]}", 1, "{at(p, "in")}")', say("bought", name=des.name(role), price=cost), *snd("buy")]))

    # 덤은 원래 몫을 주기 전에 본다. 스위치는 바퀴마다 섞인다.
    for i, t in enumerate(des.trade, 1):
        key, unit, need = f"trade{i}", crew[t["ticket"]], t.get("need", 1)
        bits = [f'Switch("Switch{k}", set)' for k in range(1, des.luck(t) + 1)]
        if need > 1:
            out.append(trig(owners, [on(unit, key), f'Bring("{ME}", "{unit}", "{pad(copy, key)}", At most, {need - 1})',
                                     f'Command("{ME}", "{unit}", At most, {need - 1})'],
                            [back(unit, key, f"wait_{t['ticket']}"), say("ticket_short", ticket=des.name(t["ticket"]), count=need)]))
        spend = f'Remove Unit At Location("{ME}", "{unit}", {need}, "{pad(copy, key)}")'
        if "ore" in t:
            if bits:
                out.append(trig(owners, [on(unit, key, need), *bits], [ore("Add", t["bonus"]), say("lucky_cash", ore=t["bonus"])]))
            out.append(trig(owners, [on(unit, key, need)], [spend, ore("Add", t["ore"]), say("cash", ore=t["ore"])]))
            continue
        hero, name = des.heroes[t["hero"]]["unit"], des.name(t["hero"])
        for p in people:
            make = lambda n: f'Create Unit("{ME}", "{hero}", {n}, "{at(p, "in")}")'
            if bits:
                out.append(trig(f"Player {p}", [on(unit, key, need), *bits],
                                [make(t.get("bonus", 1)), say("lucky_hero", name=name, count=t.get("bonus", 1))]))
            out.append(trig(f"Player {p}", [on(unit, key, need)], [spend, make(t["count"]), say("hero", name=name, count=t["count"])]))

    for i, v in enumerate(des.vendor, 1):
        key, unit = f"vendor{i}", crew["broker"]
        out.append(trig(owners, [on(unit, key), poor(v["price"])], [back(unit, key, "desk"), say("poor", price=v["price"])]))
        out.append(trig(owners, [on(unit, key), rich(v["price"])],
                        [back(unit, key, "desk"), ore("Subtract", v["price"]),
                         f'Create Unit("{ME}", "{crew[v["ticket"]]}", 1, "{pad(copy, "wait_" + v["ticket"])}")',
                         say("ticket_bought", ticket=des.name(v["ticket"]))]))
    for kills, (gold, tickets) in des.rewards().items():
        out.append(trig(owners, [f'Kill("{ME}", "Men", At least, {kills})'],
                        [ore("Add", gold)] * bool(gold)
                        + [x for t in tickets for x in (f'Create Unit("{ME}", "{crew[t]}", 1, "{pad(copy, "wait_" + t)}")',
                                                        say("ticket", ticket=des.name(t), kills=kills))]
                        + (snd("ticket") if tickets else []), once=True))
    if rules.get("start_tickets"):
        out.append(trig(owners, ["Always()"], [f'Create Unit("{ME}", "{crew[t]}", {n}, "{pad(copy, "wait_" + t)}")' for t, n in rules["start_tickets"].items()], once=True))
    return out


def goals(des):
    """임무 목표 칸. 설계의 goal 뒤에 상점 유닛을 한 줄씩 적는다."""
    w, lines = des.texts["words"], [des.text(s, **des.common()) for s in des.texts["goal"]]
    if des.due():
        lines.append(des.option_say("boss_deadline", "goal", rounds=des.due_rounds()))
    kinds = {1: "explosive", 2: "concussive", 3: "normal"}
    for role, d in des.shop.items():
        g, a = des.gun(role), des.gun(role, True)
        lines.append(des.text(des.texts["shop_line"], name=des.name(role), price=d["price"], kind=w[kinds[(g or a)["type"]]],
                              range=round((g or a)["range"] / 32), air=w["air_yes" if a else "air_no"]))
    return "\\r\\n".join(lines + des.trade_lines() + items.lines(des))      # 값이 먼저 보이게 유닛을 위에 둔다
