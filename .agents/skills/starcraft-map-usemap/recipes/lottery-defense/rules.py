"""복권 디펜스의 트리거. 값·자리·글은 모두 설계(Design)에서 받는다."""
from __future__ import annotations

import math

import options
from design import SIEGE, SOUNDS, TICK, CliError, _needed, prize, scmap, size, slots

ENEMY, SYSTEM, ME = "Player 7", "Player 8", "Current Player"

# 죽음 수를 변수로 쓴다. 맵에 나오지 않는 건물만 고른다.
V_ROUND = "Terran Command Center"      # P8: 지금 웨이브
V_SEATS = "Terran Refinery"            # P8: 이번 바퀴에 앉아 있는 사람 수 (headcount 를 켰을 때만)
V_START = "Terran Supply Depot"        # P8: 시작할 때의 사람 수. 보정할 값을 정한다 (headcount 를 켰을 때만)
LANES = ("Terran Barracks", "Terran Factory", "Terran Bunker", "Terran Comsat Station")
#   적의 줄마다 P7: 이 웨이브에서 더 나올 횟수 / P8: 다음에 나올 때까지 남은 바퀴
V_BOSS = "Terran Nuclear Silo"         # P8: 방금 나온 보스의 번호. 누구나 한 번 본다
V_FELL = "Terran Academy"              # P8: 방금 잡힌, 상이 있는 적의 번호
V_OVER = "Terran Missile Turret"       # P8: 한도를 넘은 채 지난 바퀴 (rules.grace)
V_DRY = "Terran Bunker"                # 사람: 이어진 꽝
V_POOR = "Terran Nuclear Silo"         # 사람: 시민이 한 명도 없이 지난 바퀴
V_PAY = "Terran Academy"               # 사람: 줄 시민 수
V_NEWS = "Terran Missile Turret"       # 사람: 모두에게 알릴 큰 당첨 번호
V_ALERT = "Terran Comsat Station"      # 사람: 마지막으로 알린 경고 단계
V_END = "Terran Covert Ops"            # P8·사람: 끝난 까닭
V_REST = "Terran Starport"             # P8: 체력 깎기를 다시 쓸 때까지 남은 바퀴 (선택 항목 cut)
V_CUTS = "Terran Starport"             # P7: 체력 깎기를 쓴 횟수
V_ARMY = "Terran Machine Shop"         # 사람: 가진 당첨 유닛 수 (선택 항목 sell)
V_STAY = "Terran Control Tower"        # 사람: 되파는 자리에 유닛이 서 있은 바퀴
V_HASTE = "Terran Physics Lab"         # P8: 모두의 공격 속도 단계 (선택 항목 eud_haste)
V_LOCK = "Terran Physics Lab"          # P7: 다음 단계를 살 수 있을 때까지 남은 바퀴
END_PILE, END_WIN, END_LATE = 1, 2, 3
HURRY = 3                              # 다 잡으면 화면 시계를 이만큼으로 줄인다 (rules.pace 가 clear 일 때)


def trig(owners, conds, acts, once=False):
    owners = [owners] if isinstance(owners, str) else owners
    acts = list(acts) + ([] if once else ["Preserve Trigger()"])
    if len(acts) > 64 or len(conds) > 16:
        raise CliError("트리거 하나에 조건 16개, 동작 64개까지입니다")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in acts) + "}")


def deaths(who, var, how, n):
    return f'Deaths("{who}", "{var}", {how}, {n})'


def put(who, var, how, n):
    return f'Set Deaths("{who}", "{var}", {how}, {n})'


def play(c, name):
    return f'Play WAV("{scmap.wav_trigger_literal(c.screen.get("sounds", {}).get(name, SOUNDS[name]))}", 0)'


def humans(c):
    return [f"Player {p}" for p in range(1, c.players + 1)]


def triggers(c) -> list[str]:
    """플레이어마다 위에서 아래로 돈다. 사람 → 적(P7) → 시스템(P8) 차례다."""
    return [*_setup(c), *_waves(c), *_tickets(c), *_income(c), *_pile(c), *_cut(c), *_haste(c), *_sell(c), *_ending(c)]


def _show(c, key, **kw):
    return f'Display Text Message(Always Display, "{c.say(key, **kw)}")'


def _cases(c):
    """(조건, 사람 수). 사람 수 보정이 없으면 조건 없이 하나다."""
    return [([_seated(k)] if k else [], k) for k in c.cases()]


def _seated(k):
    return deaths(SYSTEM, V_START, "Exactly", k)


def _gift(who, x):
    """모두에게 줄 것 {citizens, minerals} 을 who 에게 주는 동작."""
    return ([put(who, V_PAY, "Add", x["citizens"])] if x.get("citizens") else []) + (
        [f'Set Resources("{who}", Add, {x["minerals"]}, ore)'] if x.get("minerals") else [])


def _foes(how, n):
    return f'Bring("{ENEMY}", "Men", "Anywhere", {how}, {n})'


def _setup(c):
    people = humans(c)
    # 카운트다운을 먼저 걸어야 첫 바퀴에 1웨이브가 바로 열리지 않는다
    yield trig(ENEMY, [], [f"Set Countdown Timer(Set To, {c.d['prep']})"], once=True)
    yield from scmap.hyper_triggers(SYSTEM)
    yield from scmap.part_ally_humans(people)
    yield trig(people, [], [f'Set Mission Objectives("{objectives(c)}")', f'Set Resources("{ME}", Set To, 0, ore and gas)',
                             f'Set Resources("{ME}", Set To, {c.d["start"].get("minerals", 0)}, ore)', put(ME, V_PAY, "Add", c.d["start"]["citizens"])], once=True)
    for p, who in enumerate(people, 1):
        first = [f'Create Unit("{ME}", "{c.unit(r)}", 1, "{c.drop(p)}")' for r in c.d["start"].get("units", [])]
        yield trig(who, [], [*first, *_joined(c, len(first)), f'Center View("P{p} home")'], once=True)
    # 추첨 스위치는 사람마다 자기 차례 맨 앞에서 굴린다. 그래서 서로의 결과에 영향을 주지 않는다
    dice = max(size(t) for t in c.tickets).bit_length() - 1
    yield trig(people, [], [*(f'Set Switch("Switch{i}", randomize)' for i in range(1, dice + 1)),
                            *([put(SYSTEM, V_SEATS, "Add", 1)] if c.cases() != [None] else []), f'Set Invincibility("{ME}", "Any unit", "Anywhere", enabled)'])
    for seated, k in _cases(c):
        if k:
            yield trig(SYSTEM, [_seated(0), deaths(SYSTEM, V_SEATS, "Exactly", k)], [put(SYSTEM, V_START, "Set To", k)], once=True)
        yield trig(people, seated, [f'Leader Board Control At Location("{c.say("leaderboard", limit=c.limit(k))}", "Men", "Anywhere")',
                                    "Leaderboard Computer Players(enabled)",
                                    *(f'Display Text Message(Always Display, "{c.text(s)}")' for s in c.theme["messages"]["start"]),
                                    *(f'Display Text Message(Always Display, "{s}")' for s in options.start_lines(c, k))], once=True)
    if "Zerg Hive" in c.yard():                 # 하이브가 라바를 낳는다. 뽑을 것이 없으니 치운다
        yield trig(people, [f'Bring("{ME}", "Zerg Larva", "yard", At least, 1)'],
                   [f'Remove Unit At Location("{ME}", "Zerg Larva", All, "yard")'])


def _clear():
    """이 웨이브의 적이 다 나왔고 길이 비었다."""
    return [*(deaths(ENEMY, v, "Exactly", 0) for v in LANES), _foes("Exactly", 0)]


def _waves(c):
    """카운트다운이 0 이 될 때마다 다음 웨이브. 한 웨이브에 적이 네 줄까지 저마다의 때와 간격으로 나온다."""
    people, last, ways, roles = humans(c), len(c.waves), len(c.places["path"]), list(c.foes)
    # 앞 바퀴에 적어 둔 소식을 사람들이 모두 본 뒤 지운다. 사람이 P7 보다 먼저 돈다
    yield trig(ENEMY, [], [put(SYSTEM, V_BOSS, "Set To", 0), put(SYSTEM, V_FELL, "Set To", 0)])
    for i, role in enumerate(roles, 1):
        x = c.foes[role]
        if x.get("prize"):
            yield trig(ENEMY, [deaths(ENEMY, x["unit"], "At least", 1)],
                       [put(ENEMY, x["unit"], "Subtract", 1), put(SYSTEM, V_FELL, "Set To", i), *(a for who in people for a in _gift(who, x["prize"]))])
            yield trig(people, [deaths(SYSTEM, V_FELL, "Exactly", i)], [play(c, "prize"), _show(c, "felled", name=c.name(role), prize=c.gift_name(x["prize"]))])
        if x.get("boss"):
            yield trig(people, [deaths(SYSTEM, V_BOSS, "Exactly", i)], [play(c, "boss"), _show(c, "boss", name=c.name(role))])
    for n, w in enumerate(c.waves, 1):
        opened, over = deaths(SYSTEM, V_ROUND, "Exactly", n), "Countdown Timer(At most, 0)"
        yield trig(ENEMY, [deaths(SYSTEM, V_ROUND, "Exactly", n - 1), over],
                   [put(SYSTEM, V_ROUND, "Set To", n), f"Set Countdown Timer(Set To, {w['seconds']})"], once=True)
        note = [_show(c, "wave_last" if n == last else "wave", n=n, name=c.wave_name(w), clock=c.clock(w))]
        if n < last:
            note.append(_show(c, "next", name=c.wave_name(c.waves[n])))
        if w.get("gift"):
            note += [_show(c, "gift", prize=c.gift_name(w["gift"])), *_gift(ME, w["gift"])]
        yield trig(people, [opened], [*note, play(c, "alarm")], once=True)
        for seated, k in _cases(c):
            rows = [c.lane(w, s, k) for s in w["send"]]
            yield trig(ENEMY, [opened, *seated], [a for x, v in zip(rows, LANES) for a in (put(ENEMY, v, "Set To", x["pops"]), put(SYSTEM, v, "Set To", x["first"]))], once=True)
            for x, v in zip(rows, LANES):
                foe = c.foes[x["foe"]]
                show = [f'Center View("cave {x["gates"][0]}")'] if "view" in c.screen.get("boss", []) else []
                show += [f'Minimap Ping("cave {i}")' for i in x["gates"]] if "ping" in c.screen.get("boss", []) else []
                yield trig(ENEMY, [opened, *seated, deaths(ENEMY, v, "At least", 1), deaths(SYSTEM, v, "Exactly", 0)],
                           [*(f'Create Unit("{ENEMY}", "{foe["unit"]}", {x["each"]}, "cave {i}")' for i in x["gates"]),
                            put(ENEMY, v, "Subtract", 1), put(SYSTEM, v, "Set To", x["gap"]),
                            *([put(SYSTEM, V_BOSS, "Set To", roles.index(x["foe"]) + 1)] if foe.get("boss") else [])])
                if foe.get("boss") and show:
                    yield trig(people, [opened, *seated, deaths(SYSTEM, V_BOSS, "Exactly", roles.index(x["foe"]) + 1)], show, once=True)
        # 이 웨이브 안에 잡아야 하는 보스가 남았으면 다음 웨이브가 열리기 전에 끝난다
        for foe in dict.fromkeys(s["foe"] for s in w["send"] if s.get("must")):
            yield trig(ENEMY, [opened, over, deaths(SYSTEM, V_END, "Exactly", 0), f'Bring("{ENEMY}", "{c.unit(foe)}", "Anywhere", At least, 1)'], _end(c, END_LATE), once=True)
    for v in LANES[:max(len(w["send"]) for w in c.waves)]:
        yield trig(ENEMY, [deaths(SYSTEM, v, "At least", 1)], [put(SYSTEM, v, "Subtract", 1)])
    if c.rules["pace"] == "clear":
        yield trig(ENEMY, [deaths(SYSTEM, V_ROUND, "At least", 1), *_clear(), f"Countdown Timer(At least, {HURRY + 1})"], [f"Set Countdown Timer(Set To, {HURRY})"])
    yield trig(ENEMY, [], [f'Order("{ENEMY}", "Men", "cave {i}", "way {s["to"]}", move)' for i, s in enumerate(c.spawns, 1)]
               + [f'Order("{ENEMY}", "Men", "way {i}", "way {(i + 1) % ways}", move)' for i in range(ways)])


def blocks(t):
    """복권의 칸을 (상품, 볼 스위치, 그 스위치의 값) 으로 묶는다. 칸이 64개여도 트리거는 상품마다 몇 개면 된다.

    칸 수를 2의 거듭제곱 덩어리로 쪼개 큰 것부터 늘어놓으면, 덩어리마다 위쪽 스위치만 보면 된다."""
    top = size(t).bit_length() - 1
    rows = sorted(((1 << b, i, kind) for i, (kind, n) in enumerate(slots(t).items()) for b in range(top + 1) if n >> b & 1), key=lambda x: (-x[0], x[1]))
    at = 0
    for n, _, kind in rows:
        yield kind, range(n.bit_length() - 1, top), at
        at += n


def _tickets(c):
    """비콘에 값만큼 올라오면 바로 결과가 나온다."""
    people, citizen, jackpots = humans(c), c.unit("citizen"), c.d.get("jackpots", [])
    for t in c.tickets:
        pad, cost = f"pad {t['id']}", t["cost"]
        for kind, low, bits in blocks(t):
            what, role, n = prize(kind)
            conds = [f'Bring("{ME}", "{citizen}", "{pad}", At least, {cost})', *(f'Switch("Switch{b + 1}", {"set" if bits >> b & 1 else "not set"})' for b in low)]
            pay = f'Remove Unit At Location("{ME}", "{citizen}", {cost}, "{pad}")'
            if what == "none":
                yield trig(people, conds, [pay, put(ME, V_DRY, "Add", 1), play(c, "click"), _show(c, "blank", ticket=c.ticket_name(t))])
                continue
            acts = [pay, put(ME, V_DRY, "Set To", 0), play(c, "jackpot" if kind in jackpots else "prize"), _show(c, "prize", ticket=c.ticket_name(t), prize=c.prize_name(kind))]
            if what == "citizens":
                acts.append(put(ME, V_PAY, "Add", n))
            elif what == "minerals":
                acts.append(f'Set Resources("{ME}", Add, {n}, ore)')
            if what == "unit":
                acts += _joined(c, n)
            if kind in jackpots:
                acts += [put(who, V_NEWS, "Set To", jackpots.index(kind) + 1) for who in people]
            if what == "unit" and len(c.places["drops"]) > 1:
                for p, who in enumerate(people, 1):
                    yield trig(who, conds, [f'Create Unit("{ME}", "{c.unit(role)}", {n}, "{c.drop(p)}")', *acts])
            else:
                yield trig(people, conds, ([f'Create Unit("{ME}", "{c.unit(role)}", {n}, "drop")'] if what == "unit" else []) + acts)
    pity = c.d.get("pity")
    if pity:
        yield trig(people, [deaths(ME, V_DRY, "At least", pity["blanks"])],
                   [put(ME, V_DRY, "Set To", 0), put(ME, V_PAY, "Add", pity["citizens"]), _show(c, "pity")])
    for i, kind in enumerate(jackpots, 1):
        yield trig(people, [deaths(ME, V_NEWS, "Exactly", i)],
                   [put(ME, V_NEWS, "Set To", 0), _show(c, "jackpot", prize=c.prize_name(kind))])


def _income(c):
    """자기가 잡은 만큼 자기 가스가 오르고, 다 차면 시민이 한 명 온다."""
    people = humans(c)
    yield trig(people, [f'Score("{ME}", Kills, At least, 1)'],
               [f'Set Score("{ME}", Set To, 0, Kills)', f'Set Resources("{ME}", Add, 1, gas)'])
    need = c.d["kills_per_citizen"]
    yield trig(people, [f'Accumulate("{ME}", At least, {need}, gas)'], [f'Set Resources("{ME}", Subtract, {need}, gas)', put(ME, V_PAY, "Add", 1)])
    # 여럿이면 센 유닛을 먼저 뽑은 사람이 적을 다 잡는다. 시민도 수입도 없는 사람이 구경만 하지 않게 한다
    if "aid" in c.d:
        yield trig(people, [f'Bring("{ME}", "{c.unit("citizen")}", "Anywhere", Exactly, 0)'], [put(ME, V_POOR, "Add", 1)])
        yield trig(people, [f'Bring("{ME}", "{c.unit("citizen")}", "Anywhere", At least, 1)'], [put(ME, V_POOR, "Set To", 0)])
        yield trig(people, [deaths(ME, V_POOR, "At least", c.d["aid"] * TICK)],
                   [put(ME, V_POOR, "Set To", 0), put(ME, V_PAY, "Add", 1), _show(c, "aid")])
    for p, who in enumerate(people, 1):
        yield trig(who, [deaths(ME, V_PAY, "At least", 1)],
                   [f'Create Unit("{ME}", "{c.unit("citizen")}", 1, "P{p} home")', put(ME, V_PAY, "Subtract", 1)])


def _pile(c):
    people = humans(c)
    for seated, k in _cases(c):
        limit = c.limit(k)
        levels = [math.ceil(limit * x) for x in c.d["warn"]]
        for i in range(len(levels), 0, -1):
            yield trig(people, [*seated, _foes("At least", levels[i - 1]), deaths(ME, V_ALERT, "At most", i - 1)],
                       [put(ME, V_ALERT, "Set To", i), play(c, "alarm"), _show(c, "warn", count=levels[i - 1], limit=limit)])
        # 넉넉히 줄어야 다시 알린다. 경계에서 오르내릴 때 도배되지 않게 한다
        yield trig(people, [*seated, _foes("At most", levels[0] * 7 // 10), deaths(ME, V_ALERT, "At least", 1)],
                   [put(ME, V_ALERT, "Set To", 0)])
        if c.rules["grace"]:
            yield trig(people, [*seated, deaths(SYSTEM, V_OVER, "Exactly", 1)], [play(c, "alarm"), _show(c, "grace", limit=limit)])


# --- 선택 항목 ---

def _option(c, name, key, /, **kw):
    return f'Display Text Message(Always Display, "{options.say(c, name, key, **kw)}")'


def _joined(c, n):
    """되팔기를 켰을 때만 당첨 유닛 수를 센다. Men 으로 세면 시민까지 들어가 마지막 유닛인지 알 수 없다."""
    return [put(ME, V_ARMY, "Add", n)] if n and "sell" in c.options else []


def _cut(c):
    """시민을 표시 유닛 옆에 세우면 미네랄을 내고 길 위 적의 체력을 모두 percent 로 맞춘다. 횟수와 간격은 다 같이 쓴다."""
    x = c.options.get("cut")
    if not x:
        return
    people, citizen, rest = humans(c), c.unit("citizen"), x["rest"] * TICK
    here = f'Bring("{ME}", "{citizen}", "cut", At least, 1)'
    # 보스는 그대로다. 체력의 몫을 깎으면 가장 센 적이 가장 많이 깎인다
    hit = [f'Modify Unit Hit Points("{ENEMY}", "{f["unit"]}", {x["percent"]}, 0, "Anywhere")' for f in c.foes.values() if not f.get("boss")]
    for p, who in enumerate(people, 1):
        # 돌려보내야 한 번만 돈다. 뒤의 트리거도 같은 바퀴에는 걸리지 않는다
        back = f'Move Unit("{ME}", "{citizen}", All, "cut", "P{p} home")'
        yield trig(who, [here, deaths(ENEMY, V_CUTS, "At least", x["uses"])], [back, play(c, "click"), _option(c, "cut", "empty")])
        yield trig(who, [here, deaths(SYSTEM, V_REST, "At least", 1)], [back, play(c, "click"), _option(c, "cut", "wait")])
        yield trig(who, [here, _foes("Exactly", 0)], [back, play(c, "click"), _option(c, "cut", "wait")])
        for seated, k in _cases(c):
            cost = c.price("cut", k)
            yield trig(who, [here, *seated, f'Accumulate("{ME}", At most, {cost - 1}, ore)'], [back, play(c, "click"), _option(c, "cut", "poor", cost=cost)])
            yield trig(who, [here, *seated, f'Accumulate("{ME}", At least, {cost}, ore)'],
                       [back, f'Set Resources("{ME}", Subtract, {cost}, ore)', *hit, put(SYSTEM, V_REST, "Set To", rest), put(ENEMY, V_CUTS, "Add", 1)])
    # 시스템이 한 번 줄인 다음 바퀴에 누구나 이 값을 꼭 한 번 본다
    for i in range(1, x["uses"] + 1):
        yield trig(people, [deaths(SYSTEM, V_REST, "Exactly", rest - 1), deaths(ENEMY, V_CUTS, "Exactly", i)],
                   [play(c, "prize"), _option(c, "cut", "done", left=x["uses"] - i)])
    yield trig(SYSTEM, [deaths(SYSTEM, V_REST, "At least", 1)], [put(SYSTEM, V_REST, "Subtract", 1)])


def _haste(c):
    """시민을 표시 유닛 옆에 세운 사람이 미네랄을 내고, 모두의 공격 간격이 짧아진다. 공격 간격은 EUD 로 바꾼다."""
    x = c.options.get("eud_haste")
    if not x:
        return
    people, citizen, rest, top = humans(c), c.unit("citizen"), x["rest"] * TICK, len(x["cooldown"])
    here, free = f'Bring("{ME}", "{citizen}", "eud_haste", At least, 1)', deaths(ENEMY, V_LOCK, "Exactly", 0)
    for p, who in enumerate(people, 1):
        back = f'Move Unit("{ME}", "{citizen}", All, "eud_haste", "P{p} home")'
        yield trig(who, [here, deaths(SYSTEM, V_HASTE, "At least", top)], [back, play(c, "click"), _option(c, "eud_haste", "top")])
        # 누가 먼저 사면 rest 동안 잠긴다. 둘이 한꺼번에 올려도 먼저 온 사람만 내고 한 단계만 오른다
        yield trig(who, [here, deaths(ENEMY, V_LOCK, "At least", 1)], [back, play(c, "click"), _option(c, "eud_haste", "wait")])
        for seated, k in _cases(c):
            for level in range(top):
                cost, now = options.price(c, k, level), [here, *seated, deaths(SYSTEM, V_HASTE, "Exactly", level), free]
                yield trig(who, [*now, f'Accumulate("{ME}", At most, {cost - 1}, ore)'],
                           [back, play(c, "click"), _option(c, "eud_haste", "poor", cost=cost)])
                yield trig(who, [*now, f'Accumulate("{ME}", At least, {cost}, ore)'],
                           [back, f'Set Resources("{ME}", Subtract, {cost}, ore)', put(SYSTEM, V_HASTE, "Add", 1), put(ENEMY, V_LOCK, "Set To", rest),
                            _option(c, "eud_haste", "paid", cost=cost)])
    # 시스템이 한 번 줄인 다음 바퀴에 누구나 이 값을 꼭 한 번 본다
    for i, percent in enumerate(x["cooldown"], 1):
        yield trig(people, [deaths(ENEMY, V_LOCK, "Exactly", rest - 1), deaths(SYSTEM, V_HASTE, "Exactly", i)],
                   [play(c, "prize"), _option(c, "eud_haste", "done", level=i, faster=options.faster(percent))])
        for seated, k in _cases(c) if i < top else ():      # 표시 유닛의 이름에는 첫 값만 있으니 오를 때마다 다음 값을 알린다
            yield trig(people, [deaths(ENEMY, V_LOCK, "Exactly", rest - 1), deaths(SYSTEM, V_HASTE, "Exactly", i), *seated],
                       [_option(c, "eud_haste", "next", cost=options.price(c, k, i))])
    yield trig(SYSTEM, [deaths(ENEMY, V_LOCK, "At least", 1)], [put(ENEMY, V_LOCK, "Subtract", 1)])
    # 0단계도 적는다. 어떤 값에서 시작하든 원래 간격으로 맞춘다
    for level in range(top + 1):
        yield trig(SYSTEM, [deaths(SYSTEM, V_HASTE, "Exactly", level)],
                   [f"Set Memory Masked({at}, Set To, {value}, 0x{mask:08X})" for at, value, mask in options.memory(c, level)], once=True)


def _sell(c):
    """표시 유닛 옆에 stay 만큼 서 있던 유닛을 한 기씩, 싼 것부터 판다. 지나가던 유닛은 팔리지 않는다."""
    x = c.options.get("sell")
    if not x:
        return
    people, full = humans(c), x["stay"] * TICK
    ready, stop = deaths(ME, V_STAY, "Exactly", full), put(ME, V_STAY, "Set To", full + 1)      # 못 팔면 비울 때까지 다시 묻지 않는다
    yield trig(people, [f'Bring("{ME}", "Men", "sell", Exactly, 0)', deaths(ME, V_STAY, "At least", 1)], [put(ME, V_STAY, "Set To", 0)])
    yield trig(people, [f'Bring("{ME}", "Men", "sell", At least, 1)', deaths(ME, V_STAY, "At most", full - 1)], [put(ME, V_STAY, "Add", 1)])
    yield trig(people, [ready, deaths(ME, V_ARMY, "At most", x["keep"])], [stop, play(c, "click"), _option(c, "sell", "last")])
    for role, price in options.by_price(c):
        for unit in filter(None, (c.unit(role), SIEGE.get(c.unit(role)))):
            yield trig(people, [ready, f'Bring("{ME}", "{unit}", "sell", At least, 1)'],
                       [f'Remove Unit At Location("{ME}", "{unit}", 1, "sell")', f'Set Resources("{ME}", Add, {price}, ore)', put(ME, V_ARMY, "Subtract", 1),
                        put(ME, V_STAY, "Set To", full - TICK), play(c, "click"), _option(c, "sell", "done", name=c.name(role), price=price)])
    if "no" in x["text"]:
        yield trig(people, [ready], [stop, play(c, "click"), _option(c, "sell", "no")])


def _end(c, why):
    return [put(SYSTEM, V_END, "Set To", why), *(put(who, V_END, "Set To", why) for who in humans(c))]


def _ending(c):
    people, running, last = humans(c), deaths(SYSTEM, V_END, "Exactly", 0), deaths(SYSTEM, V_ROUND, "Exactly", len(c.waves))
    over, by = [last, "Countdown Timer(At most, 0)"], c.rules["win"]
    for seated, k in _cases(c):
        if c.rules["grace"]:                    # 넘은 채로 이만큼 지나야 진다. 한도 아래로 줄이면 처음부터 다시 센다
            yield trig(SYSTEM, [*seated, _foes("At least", c.limit(k))], [put(SYSTEM, V_OVER, "Add", 1)])
            yield trig(SYSTEM, [*seated, _foes("At most", c.limit(k) - 1)], [put(SYSTEM, V_OVER, "Set To", 0)])
        else:
            yield trig(SYSTEM, [running, *seated, _foes("At least", c.limit(k))], _end(c, END_PILE), once=True)
    if c.rules["grace"]:
        yield trig(SYSTEM, [running, deaths(SYSTEM, V_OVER, "At least", c.rules["grace"] * TICK)], _end(c, END_PILE), once=True)
    if by == "time":
        yield trig(SYSTEM, [running, *over], _end(c, END_WIN), once=True)
    else:
        role, n = c.final_boss()
        done = _clear() if by == "clear" else [deaths(ENEMY, c.unit(role), "At least", n)]
        yield trig(SYSTEM, [running, last, *done], _end(c, END_WIN), once=True)
        yield trig(SYSTEM, [running, *over], _end(c, END_LATE), once=True)
    yield trig(people, [deaths(ME, V_END, "Exactly", END_WIN)], [_show(c, "won"), "Wait(5000)", "Victory()"], once=True)
    for seated, k in _cases(c):
        yield trig(people, [deaths(ME, V_END, "Exactly", END_PILE), *seated], [_show(c, "lost", limit=c.limit(k)), "Wait(5000)", "Defeat()"], once=True)
    if "late" in _needed(c):
        yield trig(people, [deaths(ME, V_END, "Exactly", END_LATE)], [_show(c, "late"), "Wait(5000)", "Defeat()"], once=True)
    if c.cases() != [None]:                     # 앉은 사람 수는 매 바퀴 새로 센다. 시스템이 다 읽은 뒤인 맨 끝에서 비운다
        yield trig(SYSTEM, [], [put(SYSTEM, V_SEATS, "Set To", 0)])


def objectives(c):
    odds = [c.odds(t) for t in c.tickets] if c.screen.get("odds", True) else []
    return "\r\n".join([*(c.text(s) for s in c.theme["objectives"]), *options.goal_lines(c), *odds])
