"""놀이 규칙을 트리거 글로 옮긴다. 수치와 구성은 모두 설계에서 받는다.

사람마다 자기 싸움터에서 따로 진행한다. 진행 값은 그 사람(Current Player)의 죽은 수 칸에 있고,
한 바퀴(약 0.08초)에 단계 값(phase)은 하나다. phase 를 바꾸는 것은 사람 트리거의 맨 끝에 있는
"넘김" 뿐이라, 앞의 트리거와 얹은 트리거는 모두 같은 값을 꼭 한 바퀴씩 본다.
"""
from __future__ import annotations

import re

SYSTEM, PROPS = "Player 8", "Player 7"      # 적 / 터지는 것을 보여 주는 소품
ME = "Current Player"
SEP = "\n\n//-----------------------------------------------------------------//\n\n"
TURN = .084                                 # 한 바퀴의 초

# 추첨 숫자가 바뀌는 간격(바퀴). 뒤로 갈수록 느려지다 멈춘다.
TICKS = (1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 4, 5, 7, 9)
READY, DRAW = 1, 2
SPIN = [DRAW + 1 + sum(TICKS[:i + 1]) for i in range(len(TICKS))]
REVEAL = SPIN[-1] + 2                       # 숫자가 멈추고 무엇이 나올지 알려 준다
SPAWN = REVEAL + 28                         # 편대와 적이 나온다
FIGHT = SPAWN + 10
GIFT, GIFT_END = 200, 224                   # 선물 번호가 나왔다. 받고 다시 뽑는다
WON, WON_END = 300, 336
FAILED, FAILED_END = 400, 436
CHAMPION, OUT, DONE = 500, 510, 520
PHASES = {k: v for k, v in list(globals().items()) if k.isupper() and isinstance(v, int)}
OVERHEAD = (SPAWN - READY + 10 + WON_END - WON) * TURN     # 싸움 하나에 딸린 기다림(초)

ROLL_BITS = 6
SW_TICK, SW_MULTI, SW_DONE, SW_JUMP = 9, 10, 11, 12        # 스위치 1~6 은 추첨이 쓴다. 7, 8 은 비었다
PATROL = 54                                 # 적이 갈 자리를 다시 고르는 간격(바퀴)
CHASE = 12                                  # 쫓아오는 적에게 편대 자리를 알려 주는 간격
WARN = 18                                   # 폭격 자리를 보여 주고 떨어질 때까지(바퀴)
BOARD = 60                                  # 순위표가 바뀌는 간격
# 값을 담는 칸(죽은 수). 이 맵에 나올 일이 없는 건물이라 저절로 바뀌지 않는다.
COUNTERS = {"phase": "Protoss Temple", "level": "Psi Disrupter", "boss": "Ion Cannon",
            "pos": "Power Generator", "roll": "Overmind Cocoon", "stars": "Stasis Cell/Prison",
            "beat": "Zerg Overmind", "clock": "Warp Gate", "chase": "Zerg Cerebrate"}
GIVE_UP, NEST = "Zerg Overlord", "Zerg Hive"
MARK_FX, BLAST_FX = "Protoss Observer", "Terran Science Vessel"
GIMMICKS = {"touch": {"size"}, "summon": {"foe", "every", "max"}, "pulse": {"percents", "every"},
            "strike": {"size", "every", "most"}, "none": set()}
SOUND = {"tick": "sound\\\\Misc\\\\Button.wav", "stop": "sound\\\\Misc\\\\Buzz.wav",
         "good": "sound\\\\Misc\\\\TRescue.wav"}
MAX_ACTIONS = 63


def turns(seconds: float) -> int:
    return max(1, round(seconds / TURN))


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
    """가중치를 추첨 눈으로 나눈다. 0 이 아니면 적어도 하나는 받는다."""
    total = sum(weights)
    raw = [w * size / total for w in weights]
    out = [max(1, int(r)) for r in raw]
    while sum(out) != size:
        step = 1 if sum(out) < size else -1
        i = max((i for i in range(len(out)) if step > 0 or out[i] > 1),
                key=lambda i: (raw[i] - out[i]) * step)
        out[i] += step
    return out


def var(name, how, n, who=ME):
    return f'Deaths("{who}", "{COUNTERS[name]}", {how}, {n})'


def put(name, how, n, who=ME):
    return f'Set Deaths("{who}", "{COUNTERS[name]}", {how}, {n})'


def at(n):
    return var("phase", "Exactly", n)


def spread(foes, spots) -> list[tuple[str, int, str]]:
    """[역할, 수, 자리] 를 자리마다 몇 기인지로 편다. 자리가 "spread" 면 모든 자리에 고르게 나눈다."""
    out = []
    for role, count, spot in foes:
        if spot != "spread":
            out.append((role, count, spot))
            continue
        names = list(spots)
        for i, name in enumerate(names):
            n = count // len(names) + (i < count % len(names))
            if n:
                out.append((role, n, name))
    return out


def build(game: dict, say, ground, extra: str = "", places=()) -> str:
    """game 은 확인을 마친 설계, say(글 칸, **자리값) 은 설계의 글을 꺼낸다."""
    people = [f"Player {i}" for i in range(1, game["players"] + 1)]
    unit = {role: spec["unit"] for role, spec in game["roles"].items()}
    wing, levels, bosses, spots = unit["wing"], game["levels"], game["bosses"], list(ground.spots)
    top = len(levels) + 1                    # 0 은 선물, 1.. 은 levels, 맨 위 번호는 보스
    roam = [unit[r] for r, s in game["roles"].items() if r != "wing" and not s.get("chase") and not s.get("fixed")]
    out: list[str] = []

    def add(owners, conditions, actions, keep=True):
        out.append(trig(owners, conditions, actions, keep))

    def text(key, **kw):
        return f'Display Text Message(Always Display, "{esc(say(key, **kw))}")'

    def sound(name, ms=500):
        return f'Play WAV("{SOUND[name]}", {ms})'

    fighting = at(FIGHT)

    # --- 처음 한 번 ---
    for p in people:
        others = [q for q in people if q != p]
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Ally)' for q in others]
            + [f'Run AI Script("+Vi{i}")' for i in range(len(people)) if f"Player {i + 1}" != p]
            + [f'Set Mission Objectives("{esc(say("objectives"))}")', text("intro"),
               f'Center View("start {p[-1]}")'], keep=False)
        for q in others:                     # 혼자 시작했으면 "나만 남았다" 로 끝나지 않는다
            add([p], [f'Command("{q}", "{NEST}", At least, 1)'], [f'Set Switch("Switch {SW_MULTI}", set)'], keep=False)
    add(people, ["Always()"], [f'Set Score("{ME}", Set To, 1, Custom)', f'Set Resources("{ME}", Set To, {game["lives"]}, gas)',
                               f'Set Resources("{ME}", Set To, 0, ore)'], keep=False)

    # --- 추첨 ---
    add(people, [at(READY), f'Accumulate("{ME}", At least, 1, ore)'], [text("upgrade_ready")])
    add(people, [at(DRAW)], [put("roll", "Set To", 0), put("boss", "Set To", 0)]
        + [f'Set Switch("Switch {b + 1}", randomize)' for b in range(ROLL_BITS)])
    for b in range(ROLL_BITS):
        add(people, [at(DRAW), f'Switch("Switch {b + 1}", set)'], [put("roll", "Add", 1 << b)])
    # 숫자는 0 부터 맨 위까지 올라갔다 내려오기를 되풀이한다. 언제나 같은 걸음 수로 돌고,
    # 뽑힌 번호에서 거꾸로 세어 출발점을 정한다.
    faces = list(range(top + 1)) + list(range(top - 1, 0, -1))
    low = 0
    for n, part in enumerate(shares([game["gift"]["weight"]] + [x["weight"] for x in levels] + [game["boss_weight"]])):
        add(people, [at(DRAW), var("roll", "At least", low), var("roll", "At most", low + part - 1)],
            [put("level", "Set To", n)])
        low += part
    # 뒤로 갈수록, 또 목숨을 쌓아 둘수록 맨 위 번호만 나온다.
    for why in (f'Score("{ME}", Custom, At least, {game["boss_from"]})',
                f'Accumulate("{ME}", At least, {game["lives_cap"]}, gas)'):
        add(people, [at(DRAW), why], [put("level", "Set To", top)])
    for n in range(top + 1):
        add(people, [at(DRAW), var("level", "Exactly", n)], [put("pos", "Set To", (n - len(TICKS)) % len(faces))])
    add(people, [f'Switch("Switch {SW_TICK}", set)'], [f'Set Switch("Switch {SW_TICK}", clear)'])
    for t in SPIN:
        add(people, [at(t)], [put("pos", "Add", 1), f'Set Switch("Switch {SW_TICK}", set)'])
    add(people, [var("pos", "At least", len(faces))], [put("pos", "Subtract", len(faces))])
    for i, face in enumerate(faces):
        add(people, [f'Switch("Switch {SW_TICK}", set)', var("pos", "Exactly", i)],
            [text("spin", number=face), sound("tick", 100)])
    add(people, [at(SPIN[0]), var("level", "Exactly", top)], [f'Set Switch("Switch {b}", randomize)' for b in (1, 2, 3)])
    for i, combos in enumerate(_eighths([b["weight"] for b in bosses]), 1):
        for bits in combos:
            add(people, [at(SPIN[0]), var("level", "Exactly", top)] + bits, [put("boss", "Set To", i)])

    # --- 뽑힌 것을 알린다 ---
    for n, level in enumerate(levels, 1):
        add(people, [at(REVEAL), var("level", "Exactly", n)],
            [text("draw", number=n, **say.entry("levels", level["id"])), sound("stop")])
    for i, boss in enumerate(bosses, 1):
        add(people, [at(REVEAL), var("boss", "Exactly", i)],
            [text("draw_boss", number=top, **say.entry("bosses", boss["id"])), sound("stop")])
    for n in range(1, top + 1):              # 나온 번호만큼 별이 쌓인다
        add(people, [at(REVEAL), var("level", "Exactly", n)], [put("stars", "Add", n)])
    add(people, [at(REVEAL), var("level", "At least", 1), var("stars", "At least", game["stars"])],
        [put("stars", "Set To", 0), f'Set Resources("{ME}", Add, 1, ore)', text("stars_full"), sound("good")])
    for n in range(1, game["stars"]):
        add(people, [at(REVEAL), var("level", "At least", 1), var("stars", "Exactly", n)], [text("stars", stars=n)])
    # 선물 번호: 목숨 아니면 미네랄. 받고 다시 뽑는다.
    add(people, [at(REVEAL), var("level", "Exactly", 0)], ['Set Switch("Switch 1", randomize)', sound("good")])
    for state, kind, key in (("set", "gas", "gift_life"), ("clear", "ore", "gift_mineral")):
        add(people, [at(REVEAL), var("level", "Exactly", 0), f'Switch("Switch 1", {"set" if state == "set" else "not set"})'],
            [f'Set Resources("{ME}", Add, 1, {kind})', text(key)])

    # --- 싸움터마다 ---
    for p in people:
        i = p[-1]
        arena, start = f"arena {i}", f"start {i}"
        mine = f'Bring("{ME}", "{wing}", "{arena}", At least, 1)'
        # 편대는 단계마다 새로 받는다. 앞 단계의 것이 남아 있으면 지운다.
        add([p], [at(SPAWN)], [f'Remove Unit At Location("{SYSTEM}", "Any unit", All, "{arena}")',
                               f'Remove Unit("{ME}", "{wing}")',
                               f'Create Unit("{ME}", "{wing}", {game["squad"]}, "{start}")',
                               put("beat", "Set To", 0), put("clock", "Set To", 0), put("chase", "Set To", 0),
                               f'Center View("{start}")', text("start")])
        fights = [(var("level", "Exactly", n), x["foes"]) for n, x in enumerate(levels, 1)]
        fights += [(var("boss", "Exactly", n), [["", 1, b["at"]]] + b["guards"]) for n, b in enumerate(bosses, 1)]
        for k, (cond, foes) in enumerate(fights):
            boss = bosses[k - len(levels)]["role"] if k >= len(levels) else None
            add([p], [at(SPAWN), cond],
                [f'Create Unit("{SYSTEM}", "{unit[role or boss]}", {count}, "{spot} {i}")'
                 for role, count, spot in spread(foes, spots)])
        # 남의 싸움터로 넘어간 편대는 제자리로 돌려보낸다.
        for j in range(1, len(people) + 1):
            if str(j) != i:
                add([p], [f'Bring("{ME}", "{wing}", "arena {j}", At least, 1)'],
                    [f'Move Unit("{ME}", "{wing}", All, "arena {j}", "{start}")', text("trespass")])
        # 적은 자리 사이를 돌아다닌다. 종류마다 다른 자리로 보내 한 덩어리로 몰리지 않게 한다.
        add([p], [fighting, var("beat", "Exactly", 1)], [f'Set Switch("Switch {b}", randomize)' for b in (1, 2, 3)])
        for r, combos in enumerate(_eighths([1] * len(spots)) if roam else ()):
            for bits in combos:
                add([p], [fighting, var("beat", "Exactly", 1)] + bits,
                    [f'Order("{SYSTEM}", "{u}", "{arena}", "{spots[(r + k) % len(spots)]} {i}", patrol)'
                     for k, u in enumerate(roam)])
        chasers = sorted({unit[r] for r, s in game["roles"].items() if s.get("chase")})
        add([p], [fighting, mine], [f'Move Location("{ME}", "{wing}", "{arena}", "wing {i}")'])
        if chasers:
            add([p], [fighting, mine, var("chase", "Exactly", 1)],
                [f'Order("{SYSTEM}", "{u}", "{arena}", "wing {i}", attack)' for u in chasers])
        for n, boss in enumerate(bosses, 1):
            _gimmick(add, sound, p, n, boss, unit, wing, arena, text)
        add([p], [f'Command("{ME}", "{GIVE_UP}", At least, 1)', fighting], [f'Remove Unit("{ME}", "{wing}")', text("give_up")])
        # --- 승패 ---
        add([p], [at(FAILED)], [f'Remove Unit At Location("{SYSTEM}", "Any unit", All, "{arena}")'])
    add(people, [f'Command("{ME}", "{GIVE_UP}", At least, 1)'], [f'Remove Unit("{ME}", "{GIVE_UP}")'])
    add(people, [at(WON)], [f'Remove Unit("{ME}", "{wing}")', f'Set Score("{ME}", Add, 1, Custom)', sound("good")])
    add(people, [at(WON), var("boss", "Exactly", 0)], [text("won")])
    add(people, [at(WON), var("boss", "At least", 1)], [f'Set Resources("{ME}", Add, 1, ore)', text("won_boss")])
    add(people, [at(FAILED)], [f'Remove Unit("{ME}", "{wing}")', f'Set Resources("{ME}", Subtract, 1, gas)',
                               text("lost"), sound("stop")])
    # 다 깬 사람이 나가도 남은 사람이 "나만 남았다" 로 이기지 않게 표시해 둔다.
    add(people, [at(CHAMPION)], [f'Set Switch("Switch {SW_DONE}", set)'], keep=False)
    add(people, [at(CHAMPION + 2)], ["Victory()"], keep=False)
    add(people, [at(OUT)], [text("defeat"), f'Remove Unit("{ME}", "Any unit")'], keep=False)
    add(people, [at(OUT + 5)], ["Defeat()"], keep=False)

    if extra.strip():                        # 얹은 트리거. 넘김보다 앞이라 모든 순간을 본다
        out.append(fill(extra, game, say, ground, places).strip())

    # --- 넘김. 한 바퀴에 많아야 한 번만 넘어간다 ---
    jumped = f'Switch("Switch {SW_JUMP}", not set)'

    def jump(owners, conditions, to, actions=()):
        add(owners, [jumped] + conditions, [f'Set Switch("Switch {SW_JUMP}", set)', put("phase", "Set To", to), *actions])

    for name, wrap in (("beat", PATROL), ("chase", CHASE)):
        add(people, [fighting], [put(name, "Add", 1)])
        add(people, [var(name, "At least", wrap + 1)], [put(name, "Set To", 1)])
    add(people, [fighting], [put("clock", "Add", 1)])
    jump(people, [at(0), f'Elapsed Time(At least, {game["intro_time"]})'], READY)
    for p in people:
        rivals = [q for q in people if q != p]
        if rivals:
            jump([p], [var("phase", "At least", READY), var("phase", "At most", WON_END), f'Switch("Switch {SW_MULTI}", set)',
                       f'Switch("Switch {SW_DONE}", not set)'] + [f'Command("{q}", "{NEST}", Exactly, 0)' for q in rivals],
                 CHAMPION, [text("survivor")])
        # 마지막 적과 함께 쓰러진 것은 깬 것으로 친다.
        jump([p], [fighting, f'Bring("{SYSTEM}", "Any unit", "arena {p[-1]}", Exactly, 0)'], WON)
        jump([p], [fighting, f'Bring("{ME}", "{wing}", "Anywhere", Exactly, 0)'], FAILED)
    jump(people, [at(REVEAL), var("level", "Exactly", 0)], GIFT)
    jump(people, [at(GIFT_END)], READY)
    jump(people, [at(WON_END), f'Score("{ME}", Custom, At least, {game["goal"]})'], CHAMPION, [text("champion")])
    jump(people, [at(WON_END)], READY)
    jump(people, [at(FAILED_END), f'Accumulate("{ME}", Exactly, 0, gas)'], OUT)
    jump(people, [at(FAILED_END)], READY)
    for low, high in ((READY, FIGHT - 1), (GIFT, DONE - 1)):
        add(people, [jumped, var("phase", "At least", low), var("phase", "At most", high)], [put("phase", "Add", 1)])
    add(people, ["Always()"], [f'Set Switch("Switch {SW_JUMP}", clear)'])

    # --- 순위표. 지금 단계와 남은 목숨을 번갈아 보여 준다 ---
    me = [SYSTEM]
    add(me, ["Always()"], ["Leaderboard Computer Players(disabled)"], keep=False)
    add(me, ["Always()"], [put("beat", "Add", 1, SYSTEM)])
    add(me, [var("beat", "Exactly", 1, SYSTEM)], [f'Leader Board Points("{esc(say("board_stage"))}", Custom)'])
    add(me, [var("beat", "Exactly", BOARD, SYSTEM)], [f'Leader Board Resources("{esc(say("board_lives"))}", gas)'])
    add(me, [var("beat", "At least", 2 * BOARD, SYSTEM)], [put("beat", "Set To", 0, SYSTEM)])
    hyper = trig(me, ["Always()"], ["Wait(0)"] * 63)
    return SEP.join(out + [hyper] * 3)


def _eighths(weights) -> list[list[list[str]]]:
    """스위치 1~3 의 여덟 눈을 가중치대로 나눠, 항목마다 걸리는 조건들을 돌려준다."""
    out, face = [], 0
    for part in shares(weights, 8):
        out.append([[f'Switch("Switch {b + 1}", {"set" if v >> b & 1 else "not set"})' for b in range(3)]
                    for v in range(face, face + part)])
        face += part
    return out


def _gimmick(add, sound, p, n, boss, unit, wing, arena, text) -> None:
    """보스마다 하나씩 붙는 버릇. 조종으로 풀어야 하는 것이라 시간이나 자리에 걸린다."""
    i, u, kind = p[-1], unit[boss["role"]], boss["gimmick"]["kind"]
    spec, spot = boss["gimmick"], f"boss {n} {i}"
    here = [at(FIGHT), var("boss", "Exactly", n), f'Bring("{SYSTEM}", "{u}", "{arena}", At least, 1)']
    follow = f'Move Location("{SYSTEM}", "{u}", "{arena}", "{spot}")'
    if kind == "touch":                      # 둘레에 들어온 편대는 바로 죽는다
        add([p], here, [follow, f'Kill Unit At Location("{ME}", "{wing}", All, "{spot}")'])
    elif kind == "summon":                   # 시간을 끌수록 부하가 는다
        role, count = spec["foe"]
        every = turns(spec["every"])
        add([p], here + [var("clock", "At least", every), f'Bring("{SYSTEM}", "{unit[role]}", "{arena}", At most, {spec["max"] - 1})'],
            [follow, f'Create Unit("{SYSTEM}", "{unit[role]}", {count}, "{spot}")', text("summon")])
        add([p], [at(FIGHT), var("boss", "Exactly", n), var("clock", "At least", every)], [put("clock", "Set To", 0)])
    elif kind == "pulse":                    # 체력이 주기마다 바뀐다. 낮을 때 몰아서 잡는다
        every = turns(spec["every"])
        for k, percent in enumerate(spec["percents"]):
            add([p], here + [var("clock", "Exactly", k * every + 1)],
                [f'Modify Unit Hit Points("{SYSTEM}", "{u}", {percent}, 0, "{arena}")', follow, sound("tick", 100)])
        add([p], [at(FIGHT), var("boss", "Exactly", n), var("clock", "At least", len(spec["percents"]) * every)],
            [put("clock", "Set To", 0)])
    elif kind == "strike":                   # 편대가 있던 자리에 조금 뒤 폭격이 떨어진다
        every = turns(spec["every"])
        add([p], here + [var("clock", "Exactly", every - WARN), f'Bring("{ME}", "{wing}", "{arena}", At least, 1)'],
            [f'Move Location("{ME}", "{wing}", "{arena}", "mark {i}")', f'Create Unit("{PROPS}", "{MARK_FX}", 2, "mark {i}")',
             f'Kill Unit("{PROPS}", "{MARK_FX}")', sound("tick", 300), text("strike")])
        add([p], here + [var("clock", "Exactly", every)],
            [f'Create Unit("{PROPS}", "{BLAST_FX}", 1, "mark {i}")', f'Kill Unit("{PROPS}", "{BLAST_FX}")',
             f'Kill Unit At Location("{ME}", "{wing}", {spec["most"]}, "mark {i}")'])
        add([p], [at(FIGHT), var("boss", "Exactly", n), var("clock", "At least", every)], [put("clock", "Set To", 0)])


# --- 얹는 트리거 ---

def names(game: dict, say=None) -> dict:
    """얹는 트리거 글에서 쓰는 이름표."""
    out = {k: f'"{ME}", "{v}"' for k, v in COUNTERS.items()}
    out.update({k: str(v) for k, v in PHASES.items()})
    out.update({"unit:" + r: f'"{s["unit"]}"' for r, s in game["roles"].items()})
    out.update({"level:" + x["id"]: str(i) for i, x in enumerate(game["levels"], 1)})
    out.update({"boss:" + b["id"]: str(i) for i, b in enumerate(game["bosses"], 1)})
    out.update(people=",".join(f'"Player {i}"' for i in range(1, game["players"] + 1)), SYSTEM=f'"{SYSTEM}"')
    if say:
        out.update({"text:" + k: f'"{esc(v)}"' for k, v in say.extra().items()})
    return out


def fill(extra: str, game: dict, say=None, ground=None, places=()) -> str:
    """이름표를 채운다. {{me}} 가 든 트리거는 사람 수만큼 늘어나고 {{arena}} 같은 자리도 그 사람 것이 된다.

    places 는 싸움터마다 얹은 로케이션 이름이다. {{at:이름}} 으로 부른다."""
    table = names(game, say)
    spots = {"spot:" + s: s for s in (ground.spots if ground else ())} | {"arena": "arena", "start": "start", "wing_at": "wing"} | {"at:" + s: s for s in places}

    def one(block, i):
        local = {"me": f'"Player {i}"', **{k: f'"{v} {i}"' for k, v in spots.items()}} if i else {}

        def swap(m):
            key = m[1]
            if key in local or key in table:
                return local.get(key, table.get(key))
            hint = " (트리거 주인을 {{me}} 로 적어야 쓸 수 있습니다)" if key in spots else ""
            raise ValueError(f"얹는 트리거에 모르는 이름표가 있습니다: {{{{{key}}}}}{hint}. "
                             f"쓸 수 있는 것: me, {', '.join(sorted(spots) + sorted(table))}")
        return re.sub(r"\{\{([^{}]+)\}\}", swap, block)
    out = []
    for block in re.split(r"\n\s*//-{5,}//\s*\n", extra.strip()):
        out += [one(block, i) for i in (range(1, game["players"] + 1) if "{{me}}" in block else (0,))]
    return SEP.join(out)
