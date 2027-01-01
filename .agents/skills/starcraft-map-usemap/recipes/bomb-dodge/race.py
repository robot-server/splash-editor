"""경주: 저마다 따로 달리고, 끝에 먼저 닿은 사람만 이긴다. 폭탄은 모든 구간에서 처음부터 돈다(clock.py).

사람마다 지금 스테이지(HOLD)와 죽으면 돌아갈 스테이지(HOME)를 자기 칸에 적는다. 나간 사람의 값은 아무도 안 읽는다."""
from __future__ import annotations

from pen import AGAIN, CLOCK, FRESH, HOLD, HOME, ME, P7, TOLD, WON, Pen, flip, mark, marked, off, on

DONE, END, WAIT = "Switch122", "Switch123", 36      # 누가 끝에 닿았다, 승패를 낸다, 그 사이(판정 수, 약 3초)
TIME, WINNERS = "Zerg Marker", "Terran Marker"      # P7: 닿은 뒤 지난 판정 수, 닿은 사람 수


def triggers(pen: Pen) -> None:
    d, add, people = pen.d, pen.add, pen.people
    lives = d.lives[0]
    homes = [n for n in d.steps if n == 1 or d.beacon(n) or d.rules["back"] == "pad"]
    here = lambda n: [mark(HOLD, n), f"Set Resources({ME}, Set To, {n}, gas)", *pen.see(n), *pen.score("stage", "Set To", n)]
    # 같은 판정에 함께 닿으면 함께 이긴다. 그래서 판정이 끝난 다음 P7 이 문을 닫는다
    add(people, [marked(HOLD, pen.last), marked(WON, 0), off(DONE), pen.at("goal")], [mark(WON, 1), mark(WINNERS, 1, P7, "Add")], "finish")
    add(CLOCK, [marked(WINNERS, 1, P7, "At least")], [flip(DONE, "set")], "someone finished")
    add(CLOCK, [on(DONE)], [mark(TIME, 1, P7, "Add"), AGAIN], "wait for the end")
    add(CLOCK, [marked(TIME, WAIT, P7, "At least")], [flip(END, "set")], "end")
    add(people, [on(DONE)], pen.say("first"), "first")
    add(people, [on(END), marked(WON, 1)], [*pen.say("win"), "Victory()"], "win")
    add(people, [on(END), marked(WON, 0)], [*pen.say("lose"), "Defeat()"], "lose")

    for n in d.steps:
        if n == 1:
            continue
        acts = [*here(n), *pen.say("stage", n=n, name=d.names[n])]
        if n in homes:
            acts.append(mark(HOME, n))
        if d.beacon(n):
            acts += pen.say("checkpoint", bodies=d.beacon(n))
            acts += [f"Set Resources({ME}, Set To, {lives}, ore)"] if lives else []
            if n in d.swaps:
                acts += [*pen.say("swap"), f'Remove Unit({ME}, "Men")', *pen.make(n, d.beacon(n))]
            else:
                acts += [f'Move Unit({ME}, {pen.kind}, All, "Anywhere", "entry {n}")', mark(FRESH, 1)]
        add(people, [marked(HOLD, n - 1), pen.at(f"entry {n}")], [*acts, AGAIN], f"enter {n}")
    for n in d.steps:
        for have in range(d.beacon(n)) if n not in d.swaps else ():
            add(people, [marked(FRESH, 1), marked(HOLD, n), f"Command({ME}, {pen.kind}, Exactly, {have})"],
                [pen.make(n, d.beacon(n) - have)[0], mark(FRESH, 0), AGAIN], f"fill {n} from {have}")
    add(people, [marked(FRESH, 1)], [mark(FRESH, 0), AGAIN], "filled")
    pay = [] if d.endless else [f"Accumulate({ME}, At least, 1, ore)"]
    for n in homes:
        add(people, [marked(HOME, n), pen.dead, off(DONE), "Elapsed Time(At least, 1)", *pay], [
            *([] if d.endless else [f"Set Resources({ME}, Subtract, 1, ore)"]), *here(n), *pen.make(n, max(1, d.beacon(n))),
            *pen.score("deaths", "Add", 1), *pen.say("respawn"), AGAIN], f"respawn {n}")
    if not d.endless:
        add(people, [pen.dead, *[p.replace("At least, 1", "Exactly, 0") for p in pay], marked(TOLD, 0)], [*pen.say("out"), mark(TOLD, 1), AGAIN], "out")
