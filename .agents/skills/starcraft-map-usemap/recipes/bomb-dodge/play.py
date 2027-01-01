"""난이도: 스테이지를 굴려 재고, 설계가 고른 난이도(level)와 기준 인원(party)에 맞는지 본다. 근거는 NOTES.md "난이도" 에 있다."""
from __future__ import annotations

import course

MISSES = (100, 200, 300)
# 기준 인원이 200ms 틀릴 때 깰 확률. 아래보다 낮으면 그 난이도보다 어렵고, 위보다 높으면 쉽다.
LEVELS = {"easy": (.6, 1.0), "normal": (.2, .9), "hard": (.05, .6), "brutal": (.005, .3)}
# 경주는 지는 판이 없으므로 끝까지 가며 한 사람이 죽는 횟수로 본다.
FALLS = {"easy": (0, 8), "normal": (2, 25), "hard": (8, 70), "brutal": (25, 400)}
NAMES = {"easy": "쉬움", "normal": "보통", "hard": "어려움", "brutal": "아주 어려움"}
BLIND = {"easy": .1, "normal": .02, "hard": .02, "brutal": .02}       # 안 보고 달리기만 해서 깰 확률은 이만큼까지
RACE_MINUTES = 40               # 경주가 이보다 길면 끝이 안 난다
DASH, SEE = .5, 12000           # 안 보고 달려 이만큼 살면 알린다. 처음 보는 길은 두 바퀴, 길어야 이만큼(ms) 구경한다


def measure(d) -> tuple[dict, dict, list[str], list[str]]:
    """스테이지마다 잰 것, 틀리는 사람마다의 확률, 못 노는 까닭, 알릴 것."""
    rows, lived, bad, note = {}, {miss: [] for miss in MISSES}, [], []
    least = 0 if d.level == "brutal" else 1
    for n in d.steps:
        runner, way = d.runner(n), d.course(n)
        m = rows[n] = course.measure(*way, runner, d.pace(n))
        for part in d.lanes[n] if len(d.lanes[n]) > 1 else ():
            if not d.walks(n) and course.measure(*d.course(n, part), runner, d.pace(n))["slack"] < least:
                note.append(f"스테이지 {n}: 갈림길 가운데 {min(part)} 에서 시작하는 쪽은 건널 수 없습니다. 일부러 둔 함정이 아니면 박자를 늦추세요")
        if m["slack"] < least:
            why = "건널 수 없습니다" if m["slack"] < 0 else "건널 수 있지만 한순간도 어긋나면 안 됩니다(그런 길은 level 이 brutal 일 때만)"
            bad.append(f"스테이지 {n}: {runner} 로는 {why}. 기다리는 시간을 늘리거나(--beat {n}=x1.3) 주머니, 쉼터(.)를 넣거나 더 빠른 유닛을 쓰세요")
            continue
        if m["dash"] > DASH:
            note.append(f"스테이지 {n}: 박자를 안 보고 달려도 {m['dash']:.0%} 가 삽니다. 쉬어 가는 길이 아니면 주머니나 꺾인 곳을 더하세요")
        for miss, chance in course.survive(*way, runner, m["slack"], MISSES, d.pace(n)).items():
            lived[miss].append(chance)
    return rows, lived, bad, note


def judge(d) -> tuple[dict, list[str], list[str]]:
    rows, lived, bad, note = measure(d)
    found = {"stages": rows, "odds": {}, "fights": d.fights}
    if len(lived[100]) < len(d.steps) or any(not f.get("people") for f in d.fights.values()):
        return found, bad, note
    dash, beacons = [m["dash"] for m in rows.values()], [d.beacon(n) for n in d.steps]
    race, simple = d.race, d.rules["advance"] == "one" and not d.endless and not d.rules["minutes"]
    times = [(min(SEE, 2 * m["period_ms"]), m["cross_ms"]) for m in rows.values()]
    for people in range(1, d.players + 1):
        lives, row = d.lives[people - 1], {}
        if simple and not race:         # 한 명만 닿으면 되는 규칙은 셈으로 바로 나온다
            def win(chances, together, miss=None):
                # 보스 스테이지는 건너는 확률 대신, 보스를 잡고 남은 몸의 수로 잇는다. 안 보고 달리기만 하면 보스를 못 잡는다
                after = {n: f["people"][people]["after"][miss] if miss else {} for n, f in d.fights.items()}
                return course.clear(chances, beacons, lives, people, together, after)
            row = {"blind": win(dash, False), "together": {miss: win(lived[miss], True, miss) for miss in MISSES},
                   "in_turn": {miss: win(lived[miss], False, miss) for miss in MISSES}}
        elif people in (1, d.party):
            rule = {"race": race, "back": d.rules["back"], "need": d.need, "short": d.rules["short"], "limit": d.rules["minutes"]}
            if d.rules["advance"] == "one":
                rule["need"], rule["short"] = (lambda _: 1), "go"
            elif d.rules["advance"] == "all" and d.rules["short"] == "go":
                rule["need"] = None
            tries, spans = {miss: list(lived[miss]) for miss in MISSES}, list(times)
            for n, f in d.fights.items():       # 보스: 잡는 동안 한 사람이 평균으로 잃는 몸의 수에 맞는 확률로 바꾼다
                now = f["people"][people]
                for miss, after in now["after"].items():
                    won = sum(after.values())
                    lost = now["bodies"] - sum(k * p for k, p in after.items()) / max(1e-9, won)
                    tries[miss][n - 1] = won / (1 + lost / people)
                spans[n - 1] = times[n - 1][0], now["ms"][200]
            go = lambda chances, times: course.play(chances, times, beacons, -1 if d.endless else lives, people, rule)
            row = {"play": {miss: go(tries[miss], spans) for miss in MISSES}, "blind_play": go([0 if n in d.fights else max(.001, v) for n, v in zip(d.steps, dash)], [(0, t) for _, t in times])}
        if row:
            found["odds"][people] = row
    party, (low, high), name = found["odds"][d.party], LEVELS[d.level], NAMES[d.level]
    who = f"{d.party}명이 200ms 쯤 틀리면"
    if race:
        run, blind = party["play"][200], party["blind_play"]
        least, most = FALLS[d.level]
        if not least <= run["deaths"] <= most:
            bad.append(f"{who} 한 사람이 {run['deaths']:.0f}번 죽습니다. {name} 경주는 {least}~{most}번입니다. 박자를 {'당기' if run['deaths'] < least else '늦추'}거나 level 을 바꾸세요")
        if run["minutes"] > RACE_MINUTES:
            bad.append(f"{who} 첫 사람이 닿는 데 {run['minutes']:.0f}분 걸립니다({RACE_MINUTES}분까지). 비콘을 늘리거나 스테이지를 줄이세요")
        if blind["minutes"] < run["minutes"] and "blind" not in d.bend:
            bad.append(f"박자를 안 보고 달리기만 해도 {blind['minutes']:.1f}분에 닿아, 보고 가는 사람({run['minutes']:.1f}분)보다 빠릅니다. 비콘 사이를 멀리 하거나 박자를 당기세요")
        if d.lives[0] and not d.endless and run["win"] < .5:
            bad.append(f"{who} 아무도 못 닿는 판이 {1 - run['win']:.0%} 입니다. lives 를 늘리거나 endless 로 하세요")
        return found, bad, note
    if simple:
        worst, best, blind = party["together"][200], party["in_turn"][200], party["blind"]
    else:
        worst = best = party["play"][200]["win"]
        blind = party["blind_play"]["win"]
    if worst < low:
        bad.append(f"{who} 깰 확률이 {worst:.0%} 입니다. {name}({low:.0%} 이상)보다 어렵습니다. 여유가 작은 스테이지의 박자를 늦추거나 비콘이나 lives 를 늘리거나 level 을 바꾸세요")
    if best > high:
        bad.append(f"{who} 깰 확률이 {best:.0%} 입니다. {name}({high:.0%} 이하)보다 쉽습니다. 여유가 큰 스테이지의 박자를 84ms 씩 당기거나 lives 를 줄이거나 level 을 바꾸세요")
    if blind > BLIND[d.level] and "blind" not in d.bend:
        bad.append(f"{d.party}명이 박자를 안 보고 달리기만 해도 {blind:.0%} 가 깹니다({BLIND[d.level]:.0%} 까지). 순서를 외울 까닭이 없습니다. 사용자가 바란 것이면 bend.blind 에 까닭을 적으세요")
    alone = found["odds"][1]
    if (skilled := alone["together"][100] if simple else alone["play"][100]["win"]) < .01:
        note.append(f"혼자서는 100ms 만 틀려도 깰 확률이 {skilled:.1%} 입니다. 시작과 진행은 되지만 거의 못 깹니다")
    solo = alone["together"][200] if simple else alone["play"][200]["win"]
    if d.party > 1 and solo < low:
        note.append(f"혼자 200ms 쯤 틀리면 깰 확률이 {solo:.0%} 입니다. {name}({low:.0%} 이상)보다 어렵습니다. lives 의 첫 값을 늘리세요")
    third = max(1, len(rows) // 3)
    early, late = (sum(lived[200][s]) / third for s in (slice(third), slice(-third, None)))
    if late > early:
        note.append("뒤쪽 스테이지가 앞쪽보다 쉽습니다. 일부러 그런 흐름이 아니면 순서를 바꾸세요")
    return found, bad, note


def table(d, found: dict) -> list[str]:
    """화면에 보일 표."""
    out = [f"난이도 {NAMES[d.level]}, 기준 인원 {d.party}명. " + d.rule_line()]
    for people, row in found["odds"].items():
        if "play" in row:
            out.append(f"{people}명: " + ", ".join(
                f"{miss}ms 틀리면 " + ("" if d.race and d.endless else f"{'누가 닿을' if d.race else '깰'} 확률 {r['win']:.0%}, ") + f"{r['minutes']:.0f}분쯤, 한 사람이 {r['deaths']:.0f}번 죽음"
                for miss, r in row["play"].items()))
    simple = {people: row for people, row in found["odds"].items() if "together" in row}
    if simple:
        out.append("끝까지 깰 확률 (한꺼번에 뛰어들 때 ~ 한 명씩 나갈 때)\n사람  여분 목숨  안 보고 달리기만" + "".join(f"  {miss}ms 틀림 " for miss in MISSES))
        for people, odds in simple.items():
            out.append(f"{people:>3}   {d.lives[people - 1]:>5}     {odds['blind'] * 100:>10.0f}%    " + "".join(
                f"  {odds['together'][m] * 100:>3.0f}~{odds['in_turn'][m] * 100:.0f}%   " for m in MISSES) + ("  <- 기준" if people == d.party else ""))
    return out
