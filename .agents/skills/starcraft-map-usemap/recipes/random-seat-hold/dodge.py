"""폭탄 피하기: 부대를 바로 고르는 대신 유닛 하나로 폭탄 길을 건너 상을 뽑는다.

원본 방식 그대로다(NOTES.md 의 '원본과 견주기').
- 정한 단계부터 고르는 유닛을 도전 비콘에 올리면 그 단계의 고르는 몫을 쓰고 달리는 유닛을 받는다.
- 폭탄은 정한 차례로 쉬지 않고 터진다. 그 칸에 있으면 죽고, 그 단계는 부대가 없다.
- 싸움이 시작돼도, 단계가 넘어가도 계속 달릴 수 있다. 끝에 닿으면 그때 상을 뽑고 자리도 그때 뽑는다.
"""
import collections
import math

import plan as P

BEAT, WAIT = "Zerg Hatchery", "Zerg Extractor"            # 판 전체(Player 8): 지금 박자, 다음 박자까지 남은 주기


class Dodge:
    def __init__(self, design):
        self.d, self.o, f = design, design.data["dodge"], design.faults
        o, zones = self.o, len(self.o["zones"])
        key = o["runner"]
        if key not in design.units:
            f.add("폭탄 피하기", "dodge.runner", f"'{key}' 가 units 에 없습니다")
        elif any(key in s.get("units", {}) for s in design.sets.values()) or any(key == w[0] for st in design.stages for w in st["waves"]):
            f.add("폭탄 피하기", "dodge.runner", "세트나 적에도 나오는 유닛입니다. 단계가 끝날 때 함께 거두게 되므로 다른 유닛으로 하세요")
        if o["from"] > len(design.stages):
            f.add("폭탄 피하기", "dodge.from", f"단계가 {len(design.stages)}개뿐입니다")
        bad = sorted({n for beat in o["beats"] for n in beat if not 1 <= n <= zones})
        if bad:
            f.add("폭탄 피하기", "dodge.beats", f"없는 칸 번호입니다: {bad}. 칸은 1~{zones}")
        idle = sorted(set(range(1, zones + 1)) - {n for beat in o["beats"] for n in beat})
        if idle:
            f.tell("dodge.zones", f"한 번도 안 터지는 칸: {idle}")
        for name in o["prizes"]:
            if name != P.NOTHING and (name not in design.sets or "random" in design.sets[name]):
                f.add("폭탄 피하기", "dodge.prizes", f"'{name}' 는 유닛이 적힌 세트가 아닙니다. 꽝은 \"{P.NOTHING}\" 로 적습니다")
        for hall, _x, _y in o["doors"]:
            if not 1 <= hall <= len(design.halls):
                f.add("폭탄 피하기", "dodge.doors", f"{hall}번 방이 없습니다")
        open_halls = {st["hall"] for st in design.stages[o["from"] - 1:]}
        lost = sorted(open_halls - {row[0] for row in o["doors"]})
        if lost:
            f.tell("dodge.doors", f"{lost}번 방에는 도전 비콘이 없습니다. 그 방을 쓰는 단계에는 도전할 수 없습니다")
        f.stop()

    def spots(self, hall):
        return [[x, y] for n, x, y in self.o["doors"] if self.d.halls[n - 1] is hall]

    def box(self):
        """폭탄 길 전체를 덮는 네모."""
        rows = self.o["zones"] + [self.o["goal"], [*self.o["start"], *self.o["start"]]]
        return [min(r[0] for r in rows) - 1, min(r[1] for r in rows) - 1, max(r[2] for r in rows) + 1, max(r[3] for r in rows) + 1]

    def locations(self, out):
        for i, (_hall, x, y) in enumerate(self.o["doors"], 1):
            out[f"door{i}"] = [x - 1.5, y - 1, x + 1.5, y + 1]
        x, y = self.o["start"]
        out["run"], out["goal"] = [x - 1, y - 1, x + 1, y + 1], self.o["goal"]
        out.update({f"bomb{i}": box for i, box in enumerate(self.o["zones"], 1)})

    def triggers(self, maker):
        from recipe import BOX_SWITCHES, CYCLES, DRAWN, FOE, LIFE, ME, PHASE, PICK as CHOSE, PREP, QUOTA, RUN, STAGE, atl, atm, isd, setd, share
        d, o, add, show, me = self.d, self.o, maker.add, maker.show, "Current Player"
        man, runner, bomb = d.name("picker"), d.name(o["runner"]), d.stats[str(o["bomb"])]["name"]
        for i, (hall, _x, _y) in enumerate(o["doors"], 1):
            here, back = f'Bring({ME}, "{man}", "door{i}", At least, 1)', f'Move Unit({ME}, "{man}", All, "door{i}", "hall{hall}")'
            add(maker.all, [here, atm(FOE, STAGE, o["from"] - 1)], [show("dodge_early"), back])
            ready = [here, isd(FOE, PHASE, PREP), atl(FOE, STAGE, o["from"]), isd(me, CHOSE, 0), atl(me, QUOTA, 1)]
            for p in maker.people:                       # 고르는 몫 하나를 쓴다. 이미 달리고 있었으면 처음부터 다시다
                add(f"Player {p}", ready, [f'Remove Unit({ME}, "{runner}")', f'Create Unit({ME}, "{runner}", 1, "run")', 'Center View("run")', show("dodge_go"),
                                           *(setd(*x, 1, "Subtract") for x in ((me, QUOTA), share(p))), setd(me, RUN, 1), back])
            add(maker.all, [here], [back])
        gone = f'Bring({ME}, "{runner}", "Anywhere", Exactly, 0)'
        add(maker.all, [isd(me, RUN, 1), gone], [show("dodge_die"), setd(me, RUN, 0)])
        # 끝에 닿으면 상을 뽑는다. 부대는 대기실에 나와 그때 뽑힌 자리로 간다
        prizes = o["prizes"]
        bits = BOX_SWITCHES[:max(1, (len(prizes) - 1).bit_length())]
        there = [isd(me, RUN, 1), f'Bring({ME}, "{runner}", "goal", At least, 1)', isd(me, CHOSE, 0)]
        add(maker.all, there, [f'Set Switch("Switch {b}", randomize)' for b in bits])
        for n, name in enumerate(prizes):
            roll = [f'Switch("Switch {b}", {"set" if n >> k & 1 else "not set"})' for k, b in enumerate(bits)]
            for p in maker.people:
                add(f"Player {p}", there + roll, [f'Remove Unit({ME}, "{runner}")', setd(me, RUN, 0)] + ([show("dodge_none")] if name == P.NOTHING else
                    maker.create(d.group(name)) + [show("dodge_prize", set=d.set_text(name)), setd(me, CHOSE, 1), setd(me, DRAWN, 0), *(setd(*x, 1, "Add") for x in ((me, QUOTA), share(p)))]))
        # 폭탄: 정한 차례로 쉬지 않고 돈다
        live, ticks = atl(FOE, STAGE, o["from"]), max(1, round(o["pace"] * CYCLES))
        add(FOE, [live, atl(FOE, WAIT, 1)], [setd(FOE, WAIT, 1, "Subtract")])
        for b, zones in enumerate(o["beats"]):
            acts = [x for z in zones for x in (f'Create Unit("{LIFE}", "{bomb}", 1, "bomb{z}")', f'Kill Unit At Location("{LIFE}", "{bomb}", All, "bomb{z}")')]
            acts += [f'Kill Unit At Location("Player {p}", "{runner}", All, "bomb{z}")' for z in zones for p in maker.people]
            step = [setd(FOE, BEAT, (b + 1) % len(o["beats"])), setd(FOE, WAIT, ticks)]
            for i in range(0, max(1, len(acts)), 60):    # 한 트리거에 다 안 들어가면 나누고, 박자는 마지막 것이 넘긴다
                add(FOE, [live, isd(FOE, BEAT, b), isd(FOE, WAIT, 0)], acts[i:i + 60] + (step if i + 60 >= len(acts) else []))

    def crossing(self, grid):
        """건너는 데 드는 (가장 빠른 시간, 폭탄이 없을 때의 시간) 초. 못 건너면 첫째가 None.

        걷는 칸(8픽셀) 위를 유닛 속도로 움직이거나 멈추며, 박자마다 터지는 칸 안에 있으면 죽는다. 어느 박자에 출발할지는 기다려 고를 수 있다.
        """
        from recipe import CYCLES
        d, o = self.d, self.o
        speed = d.row(d.units[o["runner"]]["id"]).get("speed") or d.stats[str(d.units[o["runner"]]["id"])]["speed"] / 256 or 5.5
        unit = d.stats[str(d.units[o["runner"]]["id"])]["body"]
        half = max(unit) / 32                                         # 몸이 걸치기만 해도 로케이션 안으로 친다
        cell, pace = 8 / speed / P.FRAMES, max(1, round(o["pace"] * CYCLES)) / CYCLES      # 한 칸 가는 시간, 한 박자(초)
        slot = max(1, round(pace / cell))                             # 한 박자에 걷는 칸 수
        period, x0, y0, x1, y1 = slot * len(o["beats"]), *(int(v * 4) for v in self.box())
        walk = lambda x, y: x0 <= x < x1 and y0 <= y < y1 and 0 <= y < len(grid) and 0 <= x < len(grid[0]) and grid[y][x]
        hot = [set() for _ in o["beats"]]
        for b, zones in enumerate(o["beats"]):
            for z in zones:
                l, t, r, u = o["zones"][z - 1]
                hot[b] |= {(x, y) for x in range(int((l - half) * 4), math.ceil((r + half) * 4)) for y in range(int((t - half) * 4), math.ceil((u + half) * 4))}
        g, start = o["goal"], (int(o["start"][0] * 4), int(o["start"][1] * 4))
        done = lambda x, y: g[0] * 4 <= x < g[2] * 4 and g[1] * 4 <= y < g[3] * 4

        def best(bombs):
            loop = period if bombs else 1
            seen, todo = {(start, t) for t in range(loop)}, collections.deque(((start, t), 0) for t in range(loop))
            while todo:
                ((x, y), t), n = todo.popleft()
                if done(x, y):
                    return n * pace / slot
                u = (t + 1) % loop
                fire = hot[u // slot] if bombs and u % slot == 0 else ()
                for a, b in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                    c = (x + a, y + b)
                    if walk(*c) and c not in fire and (c, u) not in seen:
                        seen.add((c, u))
                        todo.append(((c, u), n + 1))
            return None
        return best(True), best(False)

    def ground(self, grid, faults):
        quick, free = self.crossing(grid)
        if free is None:
            faults.add("폭탄 피하기", "dodge.goal", "시작하는 곳에서 끝까지 걸어갈 수 없습니다. 지형 파일에서 이으세요")
        elif quick is None:
            faults.add("폭탄 피하기", "dodge.beats", "때를 맞춰도 건널 수 없습니다. 함께 터지는 칸을 줄이거나 pace 를 늘리세요")
        else:
            faults.tell("dodge", f"폭탄 길은 가장 빨리 건너면 {quick:.1f}초, 폭탄이 없으면 {free:.1f}초입니다" + (". 거의 그냥 달려도 지나가니 너무 쉽지 않은지 보세요" if quick < free * 1.1 else ""))
