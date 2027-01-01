"""박자를 세어 폭탄을 돌리는 방식. 예고, 돌아다니는 장애물, 쓸고 지나가는 줄, 여러 구간이 함께 도는 경주에 쓴다.

보통 맵은 P8 의 Wait 로 폭탄을 돌린다. Wait 는 한 사람에게 하나씩만 돌아서 두 구간을 함께 못 돌리고, 터지기 전에 다른 일을 끼울 수도 없다.
여기서는 P7 이 판정(84ms)마다 스테이지의 수를 하나씩 올리고, 수가 맞는 트리거만 돈다. 하이퍼 트리거의 Wait 는 다른 트리거를 막지 않는다."""
from __future__ import annotations

from pen import AGAIN, BOMBER, CLOCK, P7, Pen, mark, marked, off, on, quote

# 스테이지마다 수를 적는 P7 의 죽음 수. P7 은 건물을 갖지 않으니 저절로 오르지 않는다.
COUNTS = ("Terran Command Center", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Supply Depot", "Terran Refinery", "Terran Barracks",
          "Terran Academy", "Terran Factory", "Terran Starport", "Terran Control Tower", "Terran Science Facility", "Terran Covert Ops",
          "Terran Physics Lab", "Terran Machine Shop", "Terran Engineering Bay", "Terran Armory", "Terran Missile Turret", "Terran Bunker",
          "Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den", "Zerg Defiler Mound", "Zerg Greater Spire")
P8 = quote(BOMBER)


def triggers(pen: Pen, bombs: dict) -> None:
    for n, boxes in bombs.items():
        stage(pen, n, boxes)


def stage(pen: Pen, n: int, boxes: list) -> None:
    d, count, beat = pen.d, COUNTS[n - 1], pen.d.waves(n)
    running = [] if d.race else [on(f"Switch{n}")]
    if n in d.bosses:
        running.append(off(pen.boss_switches(n)[1]))
    at = lambda tick: [*running, marked(count, tick + 1, P7)]
    pen.add(CLOCK, running or ["Always()"], [mark(count, 1, P7, "Add"), AGAIN], f"beat {n}")

    walkers = [(quote(d.units[one["unit"]]), f"mover {n}-{i}", f"way {n}-{i}-") for i, one in enumerate(d.movers.get(n, []), 1)]
    for i, (unit, me, way) in enumerate(walkers):
        # 한 바퀴가 돌 때마다 첫 칸에 맞춘다. 조금 늦어도 쌓이지 않는다
        pen.add(CLOCK, [*at(0), f'Bring({P8}, {unit}, "{me}", Exactly, 0)'], [f'Create Unit({P8}, {unit}, 1, "{way}0")', AGAIN], f"walker {n}-{i + 1} comes")
        pen.add(CLOCK, [*at(0), f'Bring({P8}, {unit}, "{me}", At least, 1)'], [f'Move Unit({P8}, {unit}, All, "{me}", "{way}0")', AGAIN], f"walker {n}-{i + 1} again")
        pen.add(CLOCK, at(0), [f'Move Location({P8}, {unit}, "{way}0", "{me}")', AGAIN], f"walker {n}-{i + 1} place")
        for tick, to in beat.orders[i]:
            pen.add(CLOCK, at(tick), [f'Order({P8}, {unit}, "{me}", "{way}{to}", move)', AGAIN], f"walker {n}-{i + 1} at {tick}")

    warn, mark_unit = beat.late, quote(d.units.get("warn", ""))
    steps = [([(f"bomb {n}-{i}", len(box)) for i, (group, box) in enumerate(boxes) if group in groups], quote(d.units[role]))
             for role, groups, _ in d.steps[n]]
    for i, (tick, _) in enumerate(beat.bursts()):
        now, unit = steps[i % len(steps)]
        if warn:
            pen.add(CLOCK, at((tick - warn) % beat.loop), [*(f'Create Unit({P8}, {mark_unit}, {size}, "{name}")' for name, size in now), AGAIN], f"warn {n} at {tick}")
        pen.add(CLOCK, at(tick), [*(f'Create Unit({P8}, {unit}, {size}, "{name}")' for name, size in now),
                                 *(f'Kill Unit At Location({pen.team}, "Men", All, "{name}")' for name, _ in now),
                                 *(f'Remove Unit At Location({P8}, {mark_unit}, All, "{name}")' for name, _ in now if warn),
                                 f"Kill Unit({P8}, {unit})", AGAIN], f"bombs {n} at {tick}")
    if walkers:
        # 로케이션이 장애물을 따라다니고, 거기 닿은 사람은 죽는다
        pen.add(CLOCK, running or ["Always()"], [a for unit, me, _ in walkers for a in (
            f'Move Location({P8}, {unit}, "{me}", "{me}")', f'Kill Unit At Location({pen.team}, "Men", All, "{me}")')] + [AGAIN], f"walkers {n} touch")
    pen.add(CLOCK, [marked(count, beat.loop, P7, "At least")], [mark(count, 0, P7), AGAIN], f"beat {n} again")
    clean = [f'Kill Unit At Location({P8}, {unit}, All, "{me}")' for unit, me, _ in walkers] + ([f"Remove Unit({P8}, {mark_unit})"] if warn else [])
    if running and clean:       # 구간이 끝나거나 보스를 잡으면 남은 것을 치운다
        for over in [off(f"Switch{n}"), *pen.slain(n)]:
            pen.add(CLOCK, [over, marked(count, 1, P7, "At least")], [*clean, mark(count, 0, P7), AGAIN], f"stage {n} is over")
