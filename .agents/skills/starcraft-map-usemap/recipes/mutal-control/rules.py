"""놀이 규칙을 트리거 글로 옮긴다.

한 바퀴(약 0.08초)에 단계 값(phase)은 하나다. 값을 바꾸는 것은 맨 끝의 "넘김" 트리거뿐이라
사람·장치·진행 트리거와 뒤에 얹은 트리거가 모두 같은 값을 꼭 한 바퀴씩 본다.
"""
from __future__ import annotations

import re

SYSTEM, PROPS = "Player 8", "Player 7"      # 적과 진행 / 추첨판
SEP = "\n\n//-----------------------------------------------------------------//\n\n"

# 추첨 바늘이 움직이는 간격(바퀴). 뒤로 갈수록 느려진다.
TICKS = (2, 2, 2, 2, 2, 3, 3, 3, 4, 4, 5, 6, 8, 10, 13)
READY, READY_END = 1, 14                    # 편대를 채우는 동안. squad_max 보다 길어야 한다
DRAW = 15
SPIN = [DRAW + 1 + sum(TICKS[:i + 1]) for i in range(len(TICKS))]
REVEAL = SPIN[-1] + 5
GO = REVEAL + 95                            # 이 사이에 다시 뽑을지 고른다. 약 8초
HURRY = REVEAL + 34                         # 다시 뽑기가 없으면 여기서 바로 넘어간다
SPAWN = GO + 24
FIGHT = SPAWN + 6
CLEARED, FAILED, WON, LOST = 300, 301, 310, 311
PHASES = {"READY": READY, "DRAW": DRAW, "REVEAL": REVEAL, "GO": GO, "SPAWN": SPAWN,
          "FIGHT": FIGHT, "CLEARED": CLEARED, "FAILED": FAILED, "WON": WON, "LOST": LOST}

ROLL_BITS = 5
SW_TICK = ROLL_BITS + 1                     # 스위치 1~5 는 추첨, 6 은 바늘
CHASE_SLOT = 18                             # 적이 쫓을 사람을 바꾸는 간격(바퀴)
# 값을 담는 칸(Player 8 의 죽은 수). 이 맵에 나올 일이 없는 건물이라 저절로 바뀌지 않는다.
COUNTERS = {"phase": "Protoss Temple", "stage": "Psi Disrupter", "tier": "Ion Cannon",
            "pos": "Power Generator", "roll": "Overmind Cocoon", "chances": "Stasis Cell/Prison",
            "squad": "Zerg Overmind", "beat": "Warp Gate", "spins": "Zerg Cerebrate",
            "again": "Zerg Cerebrate Daggoth", "clock": "Norad II (Crashed Battlecruiser)"}
GAINS = ("squad", "spins", "chances")       # 등급이 줄 수 있는 보상. 이 차례로 글에 나온다
TURN = .084                                 # 한 바퀴의 초
CLICK = "sound\\\\Misc\\\\Button.wav"
MAX_ACTIONS = 63


def esc(text: str) -> str:
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\\r\\n")
        elif ch in '"\\':
            out.append("\\" + ch)
        else:
            out.append(f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    if len(actions) > MAX_ACTIONS:
        raise ValueError(f"한 트리거의 동작이 {len(actions)}개입니다. {MAX_ACTIONS}개까지만 됩니다")
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def shares(weights: list[int], size: int = 1 << ROLL_BITS) -> list[int]:
    """가중치를 추첨 눈 32개로 나눈다. 0 이 아니면 적어도 하나는 받는다."""
    total = sum(weights)
    raw = [w * size / total for w in weights]
    out = [max(1, int(r)) for r in raw]
    while sum(out) != size:
        step = 1 if sum(out) < size else -1
        i = max((i for i in range(len(out)) if step > 0 or out[i] > 1),
                key=lambda i: (raw[i] - out[i]) * step)
        out[i] += step
    return out


def build(game: dict, say, extra: str = "") -> str:
    """game 은 확인을 마친 설정, say(key, **자리값) 은 테마에서 글을 꺼낸다."""
    people = [f"Player {i}" for i in range(1, game["players"] + 1)]
    unit = {role: spec["unit"] for role, spec in game["roles"].items()}
    wing, stages, tiers = unit["wing"], game["stages"], game["tiers"]
    every = "Current Player"
    out: list[str] = []

    def var(name, how, n):
        return f'Deaths("{SYSTEM}", "{COUNTERS[name]}", {how}, {n})'

    def put(name, how, n):
        return f'Set Deaths("{SYSTEM}", "{COUNTERS[name]}", {how}, {n})'

    def at(n):
        return var("phase", "Exactly", n)

    def text(key, **kw):
        return f'Display Text Message(Always Display, "{esc(say(key, **kw))}")'

    def add(*args, **kw):
        out.append(trig(*args, **kw))

    # --- 사람 ---
    for p in people:
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Allied Victory)' for q in people if q != p]
            + [f'Set Mission Objectives("{esc(say("objectives"))}")', text("intro"), 'Center View("hub")'],
            keep=False)
    for n in range(1, len(stages) + 1):     # 미네랄 칸은 단계, 가스 칸은 남은 기회
        add(people, [var("stage", "Exactly", n)], [f'Set Resources("{every}", Set To, {n}, ore)'])
    for n in range(game["chances_max"] + 1):
        add(people, [var("chances", "Exactly", n)], [f'Set Resources("{every}", Set To, {n}, gas)'])

    add(people, [at(READY)], [f'Move Unit("{every}", "{wing}", All, "Anywhere", "rest")',
                              f'Move Unit("{every}", "{unit["anchor"]}", All, "Anywhere", "rest")',
                              'Center View("hub")'])
    for n, stage in enumerate(stages, 1):   # 무엇이 나올지 먼저 알아야 다시 뽑을지 고를 수 있다
        add(people, [at(READY), var("stage", "Exactly", n)], [text("next_line", number=n, **say.stage(stage))])
    # 몇 번째 편대기가 비었는지로 하나씩 채운다. 만든 것이 곧바로 세어지든 다음 바퀴에
    # 세어지든 같은 수가 된다.
    for k in range(1, game["squad_max"] + 1):
        add(people, [var("phase", "At least", READY), var("phase", "At most", READY_END),
                     var("squad", "At least", k), f'Command("{every}", "{wing}", Exactly, {k - 1})'],
            [f'Create Unit("{every}", "{wing}", 1, "rest")'])
    for t in SPIN:
        add(people, [at(t)], [f'Play WAV("{CLICK}", 300)'])
    for i, tier in enumerate(tiers, 1):
        add(people, [at(REVEAL), var("tier", "Exactly", i)],
            [text("draw_line", **say.tier(tier)), f'Minimap Ping("pad {i}")'])
    # 다시 뽑기. 바늘이 멈추기 전부터 비콘에 올라가 있던 것은 치지 않는다.
    add(people, [at(REVEAL)], [f'Move Unit("{every}", "{wing}", All, "spin", "rest")'])
    for n in range(1, game["spins_max"] + 1):
        add(people, [at(REVEAL), var("spins", "Exactly", n)], [text("spin_offer", n=n), 'Minimap Ping("spin")'])
    add(people, [var("phase", "At least", REVEAL + 1), var("phase", "At most", GO - 2),
                 var("spins", "At least", 1), f'Bring("{every}", "{wing}", "spin", At least, 1)'],
        [put("again", "Set To", 1)])
    add(people, [at(DRAW), var("again", "Exactly", 1)], [text("spin_again")])
    for n, stage in enumerate(stages, 1):
        field = stage["field"]
        add(people, [at(GO), var("stage", "Exactly", n)],
            [f'Move Unit("{every}", "{wing}", All, "Anywhere", "{field} enter")',
             f'Modify Unit Hit Points("{every}", "{wing}", 100, 0, "Anywhere")',
             f'Modify Unit Shield Points("{every}", "{wing}", 100, 0, "Anywhere")',
             f'Center View("{field} enter")', text("stage_line", number=n, **say.stage(stage))])
        # 적은 사람 트리거가 만든다. 그래서 들어온 사람 수만큼 늘고 빈자리는 저절로 빠진다.
        for i, tier in enumerate(tiers, 1):
            add(people, [at(SPAWN), var("stage", "Exactly", n), var("tier", "Exactly", i)],
                [f'Create Unit("{SYSTEM}", "{unit[role]}", {scaled(count, tier["scale"])}, "{field} {spot}")'
                 for role, count, spot in stage["foes"]])
    for i, p in enumerate(people):
        add([p], [at(FIGHT), var("beat", "Exactly", i * CHASE_SLOT + 1),
                  f'Command("{every}", "{wing}", At least, 1)'],
            [f'Move Location("{every}", "{wing}", "Anywhere", "chase")',
             f'Order("{SYSTEM}", "Any unit", "Anywhere", "chase", attack)'])
    for i, tier in enumerate(tiers, 1):
        add(people, [at(CLEARED), var("tier", "Exactly", i)], [text("cleared", **say.tier(tier))])
    late = game["late"]
    if late:                                # 물 위에서 버티기만 하면 자폭 유닛이 찾아온다
        role, count = late["foe"]
        for n, stage in enumerate(stages, 1):
            add(people, [at(FIGHT), var("clock", "Exactly", turns(late["after"])), var("stage", "Exactly", n)],
                [f'Create Unit("{SYSTEM}", "{unit[role]}", {count}, "{stage["field"]} near")', text("late")])
    for n, stage in enumerate(stages, 1):   # 왜 졌는지
        if say.stage(stage)["lose"]:
            add(people, [at(FAILED), var("stage", "Exactly", n)], [text("lose_line", **say.stage(stage))])
    for left in range(game["chances_max"]):
        add(people, [at(FAILED), var("chances", "Exactly", left + 1)], [text("failed", left=left)])
    add(people, [at(WON)], [text("victory"), "Victory()"], keep=False)
    add(people, [at(LOST)], [text("defeat"), "Defeat()"], keep=False)

    # --- 진행 ---
    me = [SYSTEM]
    add(me, ["Always()"], [f'Set Switch("Switch {b + 1}", randomize)' for b in range(ROLL_BITS)])
    add(me, [at(DRAW)], [put("roll", "Set To", 0), put("again", "Set To", 0)])
    for b in range(ROLL_BITS):
        add(me, [at(DRAW), f'Switch("Switch {b + 1}", set)'], [put("roll", "Add", 1 << b)])
    low, n_tiers = 0, len(tiers)
    for i, part in enumerate(shares([t["weight"] for t in tiers]), 1):
        # 바늘은 언제나 같은 걸음 수로 돈다. 뽑힌 자리에서 거꾸로 세어 출발점을 정한다.
        start = (i - 1 - len(TICKS)) % n_tiers + 1
        add(me, [at(DRAW), var("roll", "At least", low), var("roll", "At most", low + part - 1)],
            [put("tier", "Set To", i), put("pos", "Set To", start), f'Set Switch("Switch {SW_TICK}", set)'])
        low += part
    for t in SPIN:
        add(me, [at(t)], [put("pos", "Add", 1), f'Set Switch("Switch {SW_TICK}", set)'])
    add(me, [var("pos", "At least", n_tiers + 1)], [put("pos", "Subtract", n_tiers)])
    for i in range(1, n_tiers + 1):
        add(me, [f'Switch("Switch {SW_TICK}", set)', var("pos", "Exactly", i)],
            [f'Move Unit("{PROPS}", "{unit["needle"]}", All, "Anywhere", "pad {i}")'])
    add(me, [f'Switch("Switch {SW_TICK}", set)'], [f'Set Switch("Switch {SW_TICK}", clear)'])

    for i, tier in enumerate(tiers, 1):     # 보상
        gain = [put(k, "Add", tier[k]) for k in GAINS if tier[k]]
        if gain:
            add(me, [at(CLEARED), var("tier", "Exactly", i)], gain)
    for k in GAINS:
        add(me, [var(k, "At least", game[k + "_max"] + 1)], [put(k, "Set To", game[k + "_max"])])
    add(me, [at(FAILED)], [f'Remove Unit("{SYSTEM}", "Any unit")', put("chances", "Subtract", 1)])
    add(me, [at(FIGHT)], [put("beat", "Add", 1), put("clock", "Add", 1)])
    if late:
        n = turns(late["after"]) + 1
        add(me, [var("clock", "At least", n)], [put("clock", "Set To", n - turns(late["every"]))])
    add(me, [var("beat", "At least", CHASE_SLOT * 4 + 1)], [put("beat", "Set To", 1)])

    if extra.strip():                       # 얹은 트리거. 넘김보다 앞이라 모든 순간을 본다
        out.append(fill(extra, game, say).strip())

    # --- 넘김. 순서가 뜻이다: 앞 트리거가 적은 값을 뒤 트리거가 같은 바퀴에 또 넘기면 안 된다 ---
    # 앞의 둘은 하나 모자란 값을 적고, 바로 뒤의 하나 올리기가 그 값을 채운다.
    add(me, [var("phase", "At least", REVEAL + 1), var("phase", "At most", GO - 2), var("again", "Exactly", 1)],
        [put("spins", "Subtract", 1), put("phase", "Set To", DRAW - 1)])
    add(me, [at(HURRY), var("spins", "Exactly", 0)], [put("phase", "Set To", GO - 1)])
    add(me, [var("phase", "At least", READY), var("phase", "At most", FIGHT - 1)], [put("phase", "Add", 1)])
    add(me, [at(CLEARED), var("stage", "At least", len(stages))], [put("phase", "Set To", WON)])
    add(me, [at(CLEARED)], [put("stage", "Add", 1), put("phase", "Set To", READY)])
    add(me, [at(FAILED), var("chances", "Exactly", 0)], [put("phase", "Set To", LOST)])
    add(me, [at(FAILED)], [put("phase", "Set To", READY)])
    # 마지막 적과 함께 쓰러진 것은 통과로 친다.
    add(me, [at(FIGHT), f'Command("{SYSTEM}", "Any unit", Exactly, 0)'],
        [put("phase", "Set To", CLEARED), put("beat", "Set To", 0), put("clock", "Set To", 0)])
    add(me, [at(FIGHT)] + [f'Command("{p}", "{wing}", Exactly, 0)' for p in people],
        [put("phase", "Set To", FAILED), put("beat", "Set To", 0), put("clock", "Set To", 0)])
    add(me, [f'Elapsed Time(At least, {game["intro_time"]})'],
        [put("stage", "Set To", 1), put("chances", "Set To", game["chances"]),
         put("squad", "Set To", game["squad"]), put("spins", "Set To", game["spins"]), put("phase", "Set To", READY)], keep=False)
    hyper = trig(me, ["Always()"], ["Wait(0)"] * 63)
    return SEP.join(out + [hyper] * 3)


def scaled(count: int, scale: float) -> int:
    return max(1, int(count * scale + .5))


def turns(seconds: float) -> int:
    return round(seconds / TURN)


def names(game: dict, say=None) -> dict:
    """얹는 트리거 글에서 쓰는 이름표."""
    people = ",".join(f'"Player {i}"' for i in range(1, game["players"] + 1))
    out = {k: f'"{SYSTEM}", "{v}"' for k, v in COUNTERS.items()}
    out.update({k: str(v) for k, v in PHASES.items()})
    out.update({"unit:" + r: f'"{s["unit"]}"' for r, s in game["roles"].items()})
    out.update({"tier:" + t["id"]: str(i) for i, t in enumerate(game["tiers"], 1)})
    out.update({"stage:" + s["id"]: str(i) for i, s in enumerate(game["stages"], 1)})
    out.update(people=people, SYSTEM=f'"{SYSTEM}"')
    if say:
        out.update({"text:" + k: f'"{esc(v)}"' for k, v in say.extra().items()})
    return out


def fill(extra: str, game: dict, say=None) -> str:
    table = names(game, say)

    def one(m):
        if m[1] not in table:
            raise ValueError(f"얹는 트리거에 모르는 이름표가 있습니다: {{{{{m[1]}}}}}. "
                             f"쓸 수 있는 것: {', '.join(sorted(table))}")
        return table[m[1]]
    return re.sub(r"\{\{([^{}]+)\}\}", one, extra)
