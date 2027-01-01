"""놀이 규칙을 트리거 글로 옮긴다. 수치와 구성은 모두 설계에서 받는다.

사람마다 자기 싸움터에서 싸운다. 진행 값은 그 사람(Current Player)의 죽은 수 칸에 있고, 한 바퀴(약 0.08초)에
단계 값(phase)은 하나다. phase 를 바꾸는 것은 사람 트리거의 맨 끝에 있는 "넘김" 뿐이라, 앞의 트리거와 얹은
트리거는 모두 같은 값을 꼭 한 바퀴씩 본다.

승리는 끝낼 사람 모두에게 한 바퀴에 준다. 한 사람이라도 이기면 게임이 나머지를 모두 패배로 치기 때문이다.
"""
from __future__ import annotations

import re

import unit_facts

SYSTEM = "Player 8"                         # 적. 폭격 그림도 여기서 나온다
SEATS = 7                                   # 사람 자리. 컴퓨터가 하나뿐이라 나머지는 모두 사람이 앉는다
ME = "Current Player"
SEP = "\n\n//-----------------------------------------------------------------//\n\n"
TURN = .084                                 # 한 바퀴의 초

# 추첨 숫자가 바뀌는 간격(바퀴). 뒤로 갈수록 느려지다 멈춘다. none 은 숫자를 돌리지 않는다.
SPINS = {"long": (1,) * 8 + (2,) * 4 + (3, 3, 4, 5, 7, 9), "short": (1, 1, 1, 1, 2, 2, 3, 4), "none": ()}
READY, DRAW = 1, 2
GIFT, GIFT_END = 200, 224                   # 선물 번호가 나왔다. 받고 다시 뽑는다
WON, WON_END = 300, 336
FAILED, FAILED_END = 400, 436
CHAMPION, WAIT, OUT, DONE = 500, 524, 540, 550

ROLL_BITS = 6
# 스위치 1~6 은 추첨과 적을 다시 부르는 데 쓴다. 13 부터는 비었다
SW_BUSY, SW_END, SW_TICK, SW_MULTI, SW_DONE, SW_JUMP = 7, 8, 9, 10, 11, 12
PATROL = 54                                 # roam 인 적이 갈 자리를 다시 고르는 간격(바퀴)
CHASE = 12                                  # 쫓아오는 적에게 편대 자리를 알려 주는 간격
WARN = 18                                   # 폭격 자리를 보여 주고 떨어질 때까지(바퀴)
BOARD = 60                                  # 순위표가 바뀌는 간격
# 값을 담는 칸(죽은 수). 이 맵에 나올 일이 없는 건물이라 저절로 바뀌지 않는다.
COUNTERS = {"phase": "Protoss Temple", "level": "Psi Disrupter", "boss": "Ion Cannon",
            "pos": "Power Generator", "roll": "Overmind Cocoon", "stars": "Stasis Cell/Prison",
            "beat": "Zerg Overmind", "clock": "Warp Gate", "chase": "Zerg Cerebrate",
            "clock2": "Zerg Cerebrate Daggoth", "time": "Xel'Naga Temple", "wave": "Zerg Overmind (With Shell)",
            "extra": "Norad II (Crashed)", "owned": "Protoss Observatory", "last": "Protoss Templar Archives"}
GIVE_UP, NEST = "Zerg Overlord", "Zerg Hive"
MARK_FX, BLAST_FX = "Protoss Observer", "Terran Science Vessel"      # 폭격 자리 표시와 터지는 그림. 보스의 strike 에 mark, blast 로 바꾼다
HANGAR = {"Protoss Interceptor": 8, "Protoss Scarab": 10}             # 캐리어와 리버에 늘 채워 두는 탄
GIMMICKS = {"touch": {"size"}, "summon": {"foe", "every", "max"}, "pulse": {"percents", "every"},
            "strike": {"size", "every", "most"}, "blink": {"every"}, "shield": {"every", "seconds"}}
GIVES = {"ore": "미네랄", "life": "목숨", "squad": "편대"}
# 배운 맵이 노는 방식. 설계가 안 적은 칸은 이것으로 채운다. 다른 방식은 설계가 적을 때만 켜진다.
ORIGINAL = {"order": "once", "finish": "first", "last_one": "win", "refill": "new", "view": "watch", "spin": "long", "notice": 2.4, "intro": 6,
            "give_up": True, "board": ["stage", "lives"], "energy": "full"}
SHOP = {"attack": 255, "armor": 255, "start": 0, "cost": 1, "step": 0}      # 공·방업의 끝 단계, 시작 단계, 첫 값, 단계마다 오르는 값
CENTER = "center"                           # SPOTS 의 맨 앞 자리. 적이 뭉쳐 지키는 곳
MAX_ACTIONS = 63
MAX_EXTRA = 24                              # 보상으로 늘릴 수 있는 편대


def strike_fx(game: dict) -> dict[str, tuple[str, str]]:
    """폭격하는 보스마다 (표시, 터지는 그림)."""
    return {b["id"]: (k.get("mark", MARK_FX), k.get("blast", BLAST_FX)) for b in game["bosses"] for k in b.get("gimmicks", []) if k.get("kind") == "strike"}


def beats(game: dict) -> dict:
    """설계가 고른 추첨 길이와 알림 시간으로 정해지는 순간들."""
    ticks = SPINS[game["rules"]["spin"]]
    spin = [DRAW + 1 + sum(ticks[:i + 1]) for i in range(len(ticks))]
    reveal = (spin[-1] if spin else DRAW + 1) + 2
    spawn = reveal + turns(game["rules"]["notice"])
    return {"READY": READY, "DRAW": DRAW, "SPIN": spin, "REVEAL": reveal, "SPAWN": spawn, "FIGHT": spawn + 10, "GIFT": GIFT,
            "WON": WON, "FAILED": FAILED, "CHAMPION": CHAMPION, "WAIT": WAIT, "OUT": OUT}


def settle(game: dict) -> list[str]:
    """안 적은 칸을 배운 맵의 방식으로 채우고, 채운 칸의 이름을 돌려준다."""
    got = []

    def fill(where, key, value, label=None):
        if key not in where:
            where[key] = value
            got.append(f"{label or key} = {value}")
    rule = game.setdefault("rules", {})
    listed, bosses = isinstance(rule.get("order"), list), bool(game.get("bosses"))
    for key, value in ORIGINAL.items():
        fill(rule, key, "none" if key == "spin" and listed else value, "rules." + key)
    drawn = bosses and not listed
    whole = lambda key, other: game[key] if isinstance(game.get(key), int) else other
    fill(rule, "boss_from", max(1, whole("goal", 20) - 3) if drawn else None, "rules.boss_from")
    fill(rule, "lives_cap", whole("lives", 2) + 2 if drawn else None, "rules.lives_cap")
    fill(game, "players", SEATS)
    fill(game, "squad", [["wing", 11]])
    fill(game, "stars", 0 if listed else 25)
    fill(game, "upgrades", dict(SHOP))
    if isinstance(game["upgrades"], dict):
        for key, value in SHOP.items():
            fill(game["upgrades"], key, value, "upgrades." + key)
    fill(game, "gift", None if listed else {"weight": 10, "rewards": [{"give": "life", "count": 1, "weight": 1}, {"give": "ore", "count": 1, "weight": 1}]})
    fill(game, "boss_weight", 20 if bosses else 0)
    for role, spec in game.get("roles", {}).items():
        if role not in [x[0] for x in game["squad"] if x]:
            fill(spec, "move", "guard", f"roles.{role}.move")
    for kind in ("levels", "bosses"):
        for x in game.get(kind, []):
            if not listed:
                fill(x, "weight", 10, f"{kind}.{x.get('id')}.weight")
            if kind == "bosses":
                fill(x, "at", CENTER, f"bosses.{x.get('id')}.at")
                fill(x, "gimmicks", [], f"bosses.{x.get('id')}.gimmicks")
                fill(x, "reward", {"ore": 1} if game["upgrades"] else {}, f"bosses.{x.get('id')}.reward")
    return got


def overhead(game: dict) -> float:
    """싸움 하나에 딸린 기다림(초)."""
    return (beats(game)["FIGHT"] + WON_END - WON) * TURN


def fights(game: dict) -> list[dict]:
    """번호와 보스를 한 꼴로 편다: 무엇일 때(when), 처음 나올 적(first), 뒤에 올 떼(waves), 깨는 법, 제한 시간, 보상.

    적은 [역할, 수] 나 [역할, 수, 자리] 나 {"role", "count", "at", "after"} 다. 자리를 안 적으면 가운데, after 가 있으면 뒤에 온다."""
    out = []
    rows = [("levels", n, x, x["foes"]) for n, x in enumerate(game["levels"], 1)]
    rows += [("bosses", n, b, [[b["role"], 1, b["at"]]] + b.get("guards", [])) for n, b in enumerate(game["bosses"], 1)]
    for kind, n, x, foes in rows:
        first, waves = [], []
        for f in foes:
            f = {"at": CENTER, **(dict(zip(("role", "count", "at"), f)) if isinstance(f, list) else f)}
            group = [[f["role"], f["count"], at] for at in ([f["at"]] if isinstance(f["at"], str) else f["at"])]
            if f.get("after"):
                if waves and waves[-1][0] == f["after"]:
                    waves[-1][1].extend(group)
                else:
                    waves.append((f["after"], group))
            else:
                first += group
        out.append({"id": x["id"], "kind": kind, "when": var("level" if kind == "levels" else "boss", "Exactly", n), "n": n,
                    "first": first, "waves": waves, "win": x.get("win", {"kind": "kill"}), "limit": x.get("limit"),
                    "reward": x.get("reward", {}), "once": kind == "bosses" and not x.get("reward_again"), "boss": x if kind == "bosses" else None})
    return out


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
    """[역할, 수, 자리] 를 자리마다 몇 기인지로 편다. "center" 는 맨 앞 자리, "spread" 는 모든 자리에 고르게 나눈다."""
    out = []
    for role, count, spot in foes:
        if spot == CENTER and CENTER not in spots:
            spot = next(iter(spots))
        if spot != "spread":
            out.append((role, count, spot))
            continue
        names = list(spots)
        for i, name in enumerate(names):
            n = count // len(names) + (i < count % len(names))
            if n:
                out.append((role, n, name))
    return out


# --- 트리거로 세우는 건물 ---
# 게임은 건물을 로케이션 한가운데에만 세우고, 안 되면 조용히 안 세운다 (OpenBW trigger_create_unit, can_place_building):
#   주인이 안 가 본 칸이 있으면 안 선다 → 저장할 때 컴퓨터의 가리개를 걷는다
#   저그 건물은 그 칸을 주인이 지금 보고 있으면 크립이 있어야 선다 → 맨 먼저, 서로 안 보이는 자리에 세운다
#   프로토스 건물은 파일런의 힘이 닿아야 한다. 파일런은 선 다음 바퀴부터 힘을 낸다 → 두 바퀴 늦게 세운다
#   먼저 선 건물과 겹치면 안 선다 → 한 자리에 여럿이면 옆으로 벌려 세운다
SIGHT = 13                                  # 크립이 드는 건물끼리, 또 적에게서 이만큼(타일) 떨어져야 안 보인다
STALE = 102                                 # 본 칸이 안 보이는 칸으로 돌아가기까지(프레임)
SIDES = ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1))


def standing(name: str) -> str | None:
    """세우는 조건: creep(저그), pylon, plain(아무 데나), power(파일런이 있어야). 건물이 아니면 None."""
    if not unit_facts.building(name):
        return None
    flags = unit_facts.table()[name]["flags"]
    return "creep" if flags & 0x20000 else "power" if flags & 0x80000 else "pylon" if name == "Protoss Pylon" else "plain"


def site(spot: str, k: int) -> str:
    return spot if not k else f"{spot}+{k}"


def muster(f: dict, game: dict, spots) -> tuple[list, list, list]:
    """한 싸움에 나올 것을 (먼저, 두 바퀴 뒤, 떼마다) 로 나눈다. 저마다 [(역할, 수, 로케이션 앞이름)]. 건물은 하나씩 옆으로 벌린다."""
    used: dict = {}

    def part(rows):
        kind = {r: standing(game["roles"][r]["unit"]) for r, _n, _s in rows}
        houses = sorted((x for x in rows if kind[x[0]]), key=lambda x: ("creep", "pylon", "plain", "power").index(kind[x[0]]))
        early, late = [], []
        for role, n, spot in houses:
            for _ in range(n):
                k = used[spot] = used.get(spot, -1) + 1
                (late if kind[role] == "power" else early).append((role, 1, site(spot, k)))
        return early, late, [x for x in rows if not kind[x[0]]]
    early, late, units = part(spread(f["first"], spots))
    waves = [sum(part(spread(foes, spots)), []) for _after, foes in f["waves"]]
    return (early, late + units, waves) if late else (early + units, [], waves)      # 늦게 서는 것이 있으면 적도 그 뒤에 나와 자리를 안 막는다


def plots(game: dict, spots) -> dict[str, tuple[int, int]]:
    """건물을 벌려 세우느라 더 쓰는 로케이션 앞이름 → 그 자리 한가운데에서 옮길 타일."""
    sizes = [(row["place_w"], row["place_h"]) for s in game["roles"].values() if standing(s["unit"]) for row in [unit_facts.table()[s["unit"]]]]
    wide, tall = (max([x[i] for x in sizes] or [0]) for i in (0, 1))
    out = {}
    for f in fights(game):
        first, late, waves = muster(f, game, spots)
        for _role, _n, name in first + late + sum(waves, []):
            if "+" in name:
                a, b = SIDES[min(int(name.split("+")[1]), len(SIDES) - 1)]
                out[name] = (a * wide, b * tall)
    return out


def yards(game: dict, spots: dict) -> dict:
    """해석기가 건물이 서는지 가릴 때 쓰는 것: 자리의 타일(싸움터 안), 유닛마다의 조건."""
    at = dict(spots)
    for name, (a, b) in plots(game, spots).items():
        x, y = spots[name.split("+")[0]]
        at[name] = (x + a, y + b)
    return {"at": at, "kind": {s["unit"]: standing(s["unit"]) for s in game["roles"].values() if standing(s["unit"])}}


def build(game: dict, say, ground, extra: str = "", places=()) -> str:
    """game 은 확인을 마친 설계, say(글 칸, **자리값) 은 설계의 글을 꺼낸다."""
    people = [f"Player {i}" for i in range(1, game["players"] + 1)]
    unit = {role: spec["unit"] for role, spec in game["roles"].items()}
    rule, levels, bosses, spots = game["rules"], game["levels"], game["bosses"], list(ground.spots)
    now, battles, team = beats(game), fights(game), rule["finish"] == "team"
    squad = [(unit[r], n) for r, n in game["squad"]]
    wings, wing, keep = [u for u, _n in squad], squad[0][0], rule["refill"] != "new"
    fixed_order = isinstance(rule["order"], list)
    top = len(levels) + bool(bosses)         # 0 은 선물, 1.. 은 levels, 보스가 있으면 맨 위 번호가 보스
    ours = {r for r, _n in game["squad"]}
    out: list[str] = []

    def add(owners, conditions, actions, keep=True):
        if actions:
            out.append(trig(owners, conditions, actions, keep))

    def text(key, **kw):
        return f'Display Text Message(Always Display, "{esc(say(key, **kw))}")'

    def sound(name, ms=500):
        path = game["sounds"].get(name)
        return [f'Play WAV("{esc(path)}", {ms})'] if path else []

    def whose():                             # 단계와 목숨을 함께 쓰면 모두의 값을 한꺼번에 바꾼다
        return people if team else [ME]

    def give(kind, count):
        if kind == "life":
            return [f'Set Resources("{q}", Add, {count}, gas)' for q in whose()]
        if kind == "ore":
            return [f'Set Resources("{ME}", Add, {count}, ore)']
        return [put("extra", "Add", count)]

    def reward(conditions, gains, note=(), keep_on=True):
        """보상을 주고 알린다. 살아남은 편대로 이어 가는 맵이면 늘어난 편대를 바로 내준다. keep_on 이 아니면 처음 한 번만 준다."""
        for kind, count in gains.items():
            add(people, conditions, give(kind, count) + [text("gain_" + kind, count=count), *note], keep_on)
            if kind == "squad" and keep:
                for p in people:
                    add([p], conditions + [var("owned", "Exactly", 1)], [f'Create Unit("{ME}", "{wing}", {count}, "start {p[-1]}")'], keep_on)

    # 가운데로 모여 지키는 적. 포탑 건물은 명령을 안 받는다
    guards = sorted({unit[r] for r, s in game["roles"].items() if r not in ours and s["move"] == "guard" and not s.get("fixed")})
    middle = CENTER if CENTER in spots else spots[0]

    def gather(u, i):
        return f'Order("{SYSTEM}", "{u}", "arena {i}", "{middle} {i}", patrol)'

    fighting = at(now["FIGHT"])
    fighters = [unit[r] for r, _n in game["squad"] if not game["roles"][r].get("helper")]      # 거들기만 하는 유닛이 남아도 전멸이다
    gone = [f'Bring("{ME}", "{u}", "Anywhere", Exactly, 0)' for u in fighters]
    clean = [f'Remove Unit("{ME}", "{u}")' for u in wings]

    # --- 처음 한 번 ---
    for p in people:
        others = [q for q in people if q != p]
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Ally)' for q in others]
            + [f'Run AI Script("+Vi{int(q[-1]) - 1}")' for q in others if rule["view"] == "watch"]
            + [f'Set Mission Objectives("{esc(say("objectives"))}")', text("intro"), f'Center View("start {p[-1]}")'], keep=False)
        for q in others:                     # 혼자 시작했으면 "나만 남았다" 로 끝나지 않는다
            add([p], [f'Command("{q}", "{NEST}", At least, 1)'], [f'Set Switch("Switch {SW_MULTI}", set)'], keep=False)
    add(people, ["Always()"], [f'Set Score("{ME}", Set To, 1, Custom)', f'Set Resources("{ME}", Set To, {game["lives"]}, gas)',
                               f'Set Resources("{ME}", Set To, 0, ore)'], keep=False)

    roles, foes = game["roles"], {r for f in battles for r, _n, _at in f["first"] + [g for _a, gs in f["waves"] for g in gs]}
    foes |= {k["foe"][0] for b in bosses for k in b["gimmicks"] if "foe" in k}
    if any(roles[r].get("hidden") for r in foes) and not any(roles[r].get("detector") for r in ours):      # 숨은 적의 시야를 받아야 보고 때린다
        add(people, ["Always()"], [f'Run AI Script("+Vi{int(SYSTEM[-1]) - 1}")'], keep=False)
    if any(roles[r].get("hidden") for r in ours):                                                          # 숨은 편대도 적이 보고 쏜다
        add([SYSTEM], ["Always()"], [f'Run AI Script("+Vi{int(p[-1]) - 1}")' for p in people], keep=False)

    # --- 다음 적을 정한다 ---
    if game["upgrades"]:
        add(people, [at(READY), f'Accumulate("{ME}", At least, {game["upgrades"]["cost"]}, ore)'], [text("upgrade_ready")])
    if fixed_order:                          # 단계마다 정해 둔 적
        where = {f["id"]: f for f in battles}
        for stage in range(1, game["goal"] + 1):
            f = where[rule["order"][(stage - 1) % len(rule["order"])]]
            add(people, [at(DRAW), f'Score("{ME}", Custom, Exactly, {stage})'],
                [put("level", "Set To", f["n"] if f["kind"] == "levels" else top), put("boss", "Set To", 0 if f["kind"] == "levels" else f["n"])])
    else:
        add(people, [at(DRAW)], [put("roll", "Set To", 0), put("boss", "Set To", 0)] + ([put("last", "Set To", 0)] if rule["order"] == "once" else [])
            + [f'Set Switch("Switch {b + 1}", randomize)' for b in range(ROLL_BITS)])
        for b in range(ROLL_BITS):
            add(people, [at(DRAW), f'Switch("Switch {b + 1}", set)'], [put("roll", "Add", 1 << b)])
        low, odds = 0, lots(game)
        for (n, _w), part in zip(odds, shares([w for _n, w in odds])):
            add(people, [at(DRAW), var("roll", "At least", low), var("roll", "At most", low + part - 1)], [put("level", "Set To", n)])
            low += part
        if bosses:                           # 뒤로 갈수록, 또 목숨을 쌓아 둘수록 보스만 나온다
            for key, why in (("boss_from", f'Score("{ME}", Custom, At least, {rule["boss_from"]})'),
                             ("lives_cap", f'Accumulate("{ME}", At least, {rule["lives_cap"]}, gas)')):
                if rule[key]:
                    add(people, [at(DRAW), why], [put("level", "Set To", top)])
            pick = at(DRAW + 1)                                   # 배운 맵도 보스는 되풀이해 나온다
            add(people, [pick, var("level", "Exactly", top)], [f'Set Switch("Switch {b}", randomize)' for b in (1, 2, 3)])
            for i, combos in enumerate(_eighths([b["weight"] for b in bosses]), 1):
                for bits in combos:
                    add(people, [pick, var("level", "Exactly", top)] + bits, [put("boss", "Set To", i)])
        if rule["order"] == "once":          # 번호마다 사람당 한 번. 배운 맵처럼 한 번 걸리고 사라지는 트리거로 센다
            for n in range(1, len(levels) + 1):
                add(people, [at(DRAW), var("level", "Exactly", n)], [put("last", "Set To", 1)], keep=False)
    if now["SPIN"]:
        # 숫자는 0 부터 맨 위까지 올라갔다 내려오기를 되풀이한다. 언제나 같은 걸음 수로 돌고, 뽑힌 번호에서 거꾸로 세어 출발한다.
        faces = list(range(top + 1)) + list(range(top - 1, 0, -1))
        for n in range(top + 1):
            add(people, [at(DRAW), var("level", "Exactly", n)], [put("pos", "Set To", (n - len(now["SPIN"])) % len(faces))])
        add(people, [f'Switch("Switch {SW_TICK}", set)'], [f'Set Switch("Switch {SW_TICK}", clear)'])
        for t in now["SPIN"]:
            add(people, [at(t)], [put("pos", "Add", 1), f'Set Switch("Switch {SW_TICK}", set)'])
        add(people, [var("pos", "At least", len(faces))], [put("pos", "Subtract", len(faces))])
        for i, face in enumerate(faces):
            add(people, [f'Switch("Switch {SW_TICK}", set)', var("pos", "Exactly", i)], [text("spin", number=face)] + sound("tick", 100))

    # --- 무엇이 나올지 알린다 ---
    reveal = at(now["REVEAL"])
    for f in battles:
        add(people, [reveal, f["when"]] + ([var("boss", "Exactly", 0)] if f["kind"] == "levels" else []),
            [text("draw" if f["kind"] == "levels" else "draw_boss", number=f["n"] if f["kind"] == "levels" else top,
                  **say.entry(f["kind"], f["id"]))] + sound("stop"))
    if game["stars"]:                        # 나온 번호만큼 별이 쌓인다
        for n in range(1, top + 1):
            add(people, [reveal, var("level", "Exactly", n)], [put("stars", "Add", n)])
        full = [reveal, var("level", "At least", 1), var("stars", "At least", game["stars"])]
        reward(full, {"ore": 1}, sound("good"))
        add(people, full, [put("stars", "Set To", 0)])
        for n in range(1, game["stars"]):
            add(people, [reveal, var("level", "At least", 1), var("stars", "Exactly", n)], [text("stars", stars=n)])
    if game["gift"] and not fixed_order:     # 0번: 싸우지 않고 하나 받은 뒤 다시 뽑는다
        zero = [reveal, var("level", "Exactly", 0)]
        add(people, zero, [f'Set Switch("Switch {b}", randomize)' for b in (1, 2, 3)] + [text("gift")] + sound("good"))
        for got, combos in zip(game["gift"]["rewards"], _eighths([g["weight"] for g in game["gift"]["rewards"]])):
            for bits in combos:
                reward(zero + bits, {got["give"]: got["count"]})

    # --- 싸움터마다 ---
    spawn = at(now["SPAWN"])
    for p in people:
        i = p[-1]
        arena, start = f"arena {i}", f"start {i}"
        here = [f'Bring("{ME}", "{u}", "{arena}", At least, 1)' for u in fighters]
        sweep = f'Remove Unit At Location("{SYSTEM}", "Any unit", All, "{arena}")'
        full = [f'Create Unit("{ME}", "{u}", {n}, "{start}")' for u, n in squad]
        add([p], [spawn], [sweep, put("wave", "Set To", 0), f'Center View("{start}")', text("start")]
            + [put(k, "Set To", 0) for k in ("beat", "clock", "clock2", "chase", "time")]
            + ([] if keep else [put("owned", "Set To", 0)]))
        if keep:                             # 살아남은 편대를 제자리로 부른다
            add([p], [spawn], [f'Move Unit("{ME}", "{u}", All, "Anywhere", "{start}")' for u in wings]
                + [f'Modify Unit {what} Points("{ME}", "{u}", 100, 0, "Anywhere")' for u in wings for what in ("Hit", "Shield") if rule["refill"] == "heal"])
        add([p], [spawn, var("owned", "Exactly", 0)], clean + full)
        for k in range(MAX_EXTRA) if most_extra(game) else ():
            add([p], [spawn, var("owned", "Exactly", 0), var("extra", "At least", k + 1)], [f'Create Unit("{ME}", "{wing}", 1, "{start}")'])
        add([p], [spawn], [put("owned", "Set To", 1)])
        for f in battles:
            add([p], [spawn, f["when"]] + ([var("boss", "Exactly", 0)] if f["kind"] == "levels" else []),
                [f'Create Unit("{SYSTEM}", "{unit[r]}", {n}, "{s} {i}")' for r, n, s in muster(f, game, spots)[0]]
                + ([put("wave", "Set To", len(f["waves"]))] if f["waves"] else []))
            later = muster(f, game, spots)[1]
            add([p], [at(now["SPAWN"] + 2), f["when"]] + ([var("boss", "Exactly", 0)] if f["kind"] == "levels" else []),
                [f'Create Unit("{SYSTEM}", "{unit[r]}", {n}, "{s} {i}")' for r, n, s in later] + [gather(u, i) for u in guards if u in {unit[r] for r, _n, _s in later}])
        # 남의 싸움터로 넘어간 편대는 제자리로 돌려보낸다.
        for j in range(1, len(people) + 1):
            for u in wings if str(j) != i else ():
                add([p], [f'Bring("{ME}", "{u}", "arena {j}", At least, 1)'],
                    [f'Move Unit("{ME}", "{u}", All, "arena {j}", "{start}")', text("trespass")])
        if int(i) == len(people) and ground.spare():     # 싸움터가 없는 빈칸. 마지막 사람만 거기로 달아날 수 있으면 불공평하다
            for u in wings:
                add([p], [f'Bring("{ME}", "{u}", "spare {i}", At least, 1)'],
                    [f'Move Unit("{ME}", "{u}", All, "spare {i}", "{start}")', text("trespass")])
        # guard 는 가운데로 모여 거기를 지킨다. 명령은 나왔을 때 한 번이고, 흩어지면 맨 끝의 컴퓨터 트리거가 가끔 다시 부른다.
        add([p], [at(now["SPAWN"] + 1)], [gather(u, i) for u in guards])
        # roam 은 종류마다 다른 자리로 계속 돌아다닌다. hold 는 명령을 주지 않아 나온 자리를 지킨다.
        roam = [(unit[r], s.get("path") or spots) for r, s in game["roles"].items() if r not in ours and s["move"] == "roam" and not s.get("fixed")]
        if roam:
            add([p], [fighting, var("beat", "Exactly", 1)], [f'Set Switch("Switch {b}", randomize)' for b in (1, 2, 3)])
            for face in range(8):
                bits = [f'Switch("Switch {b + 1}", {"set" if face >> b & 1 else "not set"})' for b in range(3)]
                add([p], [fighting, var("beat", "Exactly", 1)] + bits,
                    [f'Order("{SYSTEM}", "{u}", "{arena}", "{path[(face + k) % len(path)]} {i}", patrol)' for k, (u, path) in enumerate(roam)])
        for u, cond in reversed(list(zip(fighters, here))):
            add([p], [fighting, cond], [f'Move Location("{ME}", "{u}", "{arena}", "wing {i}")'])
        chasers = sorted({unit[r] for r, s in game["roles"].items() if r not in ours and s["move"] == "chase"})
        add([p], [fighting, var("chase", "Exactly", 1)], [f'Order("{SYSTEM}", "{u}", "{arena}", "wing {i}", attack)' for u in chasers])
        for f in battles:
            mine = [fighting, f["when"]] + ([var("boss", "Exactly", 0)] if f["kind"] == "levels" else [])
            for k, (after, foes) in enumerate(f["waves"]):       # 뒤에 오는 떼. 적은 차례대로만 온다
                due = var("time", "At least", turns(after["seconds"])) if "seconds" in after else \
                    f'Bring("{SYSTEM}", "Any unit", "{arena}", At most, {after["left"]})'
                add([p], mine + [var("wave", "Exactly", len(f["waves"]) - k), due],
                    [f'Create Unit("{SYSTEM}", "{unit[r]}", {n}, "{s} {i}")' for r, n, s in muster(f, game, spots)[2][k]]
                    + [gather(u, i) for u in guards if u in {unit[r] for r, _n, _s in foes}] + [put("wave", "Subtract", 1), text("wave")])
            clock = f["win"].get("seconds") or f["limit"]
            for left in range(10, clock or 0, 10):
                add([p], mine + [var("time", "Exactly", turns(clock - left))], [text("left", seconds=left)])
            for k, trick in enumerate(f["boss"]["gimmicks"] if f["boss"] else ()):
                _gimmick(add, sound, i, f["n"], trick, unit[f["boss"]["role"]], ("clock", "clock2")[k], unit, wings, spots, mine, text)
        if rule["give_up"]:
            add([p], [f'Command("{ME}", "{GIVE_UP}", At least, 1)', fighting], clean + [text("give_up")])
        add([p], [at(FAILED)], [sweep])
        add([p], [at(WON)], [sweep])         # 버티기나 정한 적만 잡는 단계에서는 적이 남아 있다
    if rule["give_up"]:
        add(people, [f'Command("{ME}", "{GIVE_UP}", At least, 1)'], [f'Remove Unit("{ME}", "{GIVE_UP}")'])

    # --- 승패 ---
    add(people, [at(WON)], ([] if keep else clean) + [f'Set Score("{q}", Add, 1, Custom)' for q in whose()] + sound("good"))
    add(people, [at(WON), var("boss", "Exactly", 0)], [text("won")])
    if bosses:
        add(people, [at(WON), var("boss", "At least", 1)], [text("won_boss")])
    for f in battles:
        reward([at(WON), f["when"]] + ([var("boss", "Exactly", 0)] if f["kind"] == "levels" else []), f["reward"], keep_on=not f["once"])
    add(people, [at(FAILED)], clean + [put("owned", "Set To", 0)] + [f'Set Resources("{q}", Subtract, 1, gas)' for q in whose()]
        + [text("lost")] + sound("stop"))
    add(people, [at(CHAMPION)], [f'Set Switch("Switch {SW_DONE}", set)'], keep=False)
    playing = [f'Switch("Switch {SW_DONE}", set)', var("phase", "At most", CHAMPION - 1)]
    if rule["finish"] == "first":            # 누가 먼저 깼다. 게임이 나머지를 패배로 치기 전에 알려 준다
        add(people, playing, [text("beaten")], keep=False)
    if rule["finish"] == "all":
        add(people, [at(WAIT - 1), f'Switch("Switch {SW_MULTI}", set)'], [text("waiting")], keep=False)
    ended = f'Switch("Switch {SW_END}", set)'
    add(people, [ended, var("phase", "At least", CHAMPION), var("phase", "At most", WAIT)], ["Victory()"], keep=False)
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
    add(people, [fighting], [put(k, "Add", 1) for k in ("clock", "clock2", "time")])
    jump(people, [at(0), f'Elapsed Time(At least, {rule["intro"]})'], READY)
    alive = [var("phase", "At least", READY), var("phase", "At most", FAILED_END)]
    done = f'Score("{ME}", Custom, At least, {game["goal"] + 1})'
    if team:                                 # 함께 쓰는 단계와 목숨은 남의 싸움으로도 바뀐다
        jump(people, alive + [done], CHAMPION, [text("champion")])
        jump(people, alive + [f'Accumulate("{ME}", Exactly, 0, gas)'], OUT)
    for p in people:
        rivals = [q for q in people if q != p]
        if rivals and rule["finish"] == "first" and rule["last_one"] == "win":
            jump([p], alive + [f'Switch("Switch {SW_MULTI}", set)', f'Switch("Switch {SW_DONE}", not set)']
                 + [f'Command("{q}", "{NEST}", Exactly, 0)' for q in rivals], CHAMPION, [text("survivor")])
        for f in battles:
            mine = [fighting, f["when"]] + ([var("boss", "Exactly", 0)] if f["kind"] == "levels" else [])
            win, inside = f["win"], f'"arena {p[-1]}"'
            if win["kind"] == "survive":
                jump([p], mine + [var("time", "At least", turns(win["seconds"]))], WON)
                continue
            left = unit[win["role"]] if win["kind"] == "target" else "Any unit"
            # 마지막 적과 함께 쓰러진 것은 깬 것으로 친다.
            jump([p], mine + [var("wave", "Exactly", 0), f'Bring("{SYSTEM}", "{left}", {inside}, Exactly, 0)'], WON)
            if f["limit"]:
                jump([p], mine + [var("time", "At least", turns(f["limit"]))], FAILED, [text("late")])
    jump(people, [fighting] + gone, FAILED)
    if not fixed_order:
        if rule["order"] == "no_repeat":     # 바로 앞과 같은 번호면 다시 뽑는다. 보스만 나오는 때는 그대로 둔다
            for n in range(1, len(levels) + 1):
                jump(people, [at(DRAW), var("level", "Exactly", n), var("last", "Exactly", n)], DRAW)
        if rule["order"] == "once":          # 이미 나온 번호다. 다 나왔으면 0 이나 보스가 걸릴 때까지 돈다
            jump(people, [at(DRAW), var("level", "At least", 1), var("level", "At most", len(levels)), var("last", "Exactly", 0)], DRAW)
        jump(people, [reveal, var("level", "Exactly", 0)], GIFT)
        for n in range(1, len(levels) + 1) if rule["order"] == "no_repeat" else ():
            add(people, [reveal, var("level", "Exactly", n)], [put("last", "Set To", n)])
    jump(people, [at(GIFT_END)], READY)
    if not team:
        jump(people, [at(WON_END), done], CHAMPION, [text("champion")])
        jump(people, [at(FAILED_END), f'Accumulate("{ME}", Exactly, 0, gas)'], OUT)
    jump(people, [at(WON_END)], READY)
    jump(people, [at(FAILED_END)], READY)
    for low, high in ((READY, now["FIGHT"] - 1), (GIFT, WAIT - 1), (OUT, DONE - 1)):
        add(people, [jumped, var("phase", "At least", low), var("phase", "At most", high)], [put("phase", "Add", 1)])
    add(people, ["Always()"], [f'Set Switch("Switch {SW_JUMP}", clear)'])

    # --- 컴퓨터가 하는 일: 언제 끝낼지 정하고 순위표를 바꾼다 ---
    me = [SYSTEM]
    for owner, names in ((ME, wings), (SYSTEM, [unit[r] for r in game["roles"] if r not in ours])):      # 탄은 늘 채워 준다
        add(people if owner == ME else me, ["Always()"],
            [f'Modify Unit Hanger Count("{owner}", "{u}", {HANGAR[unit_facts.AMMO[u]]}, 0, "Anywhere")' for u in sorted(set(names) & set(unit_facts.AMMO))])
    here = lambda p: f'Command("{p}", "{NEST}", At least, 1)'     # 나간 사람의 칸에는 옛 값이 남으므로 둥지가 있는지도 본다
    add(me, ["Always()"], [f'Set Switch("Switch {SW_BUSY}", clear)'])
    for p in people if rule["finish"] == "all" else ():
        add(me, [here(p), var("phase", "At most", WAIT - 1, p)], [f'Set Switch("Switch {SW_BUSY}", set)'])
    for p in people:                         # 싸우다 나간 사람의 싸움터에 남은 적을 치운다. 빈자리에는 처음부터 적이 안 나온다
        add(me, [f'Command("{p}", "{NEST}", Exactly, 0)', f'Bring("{SYSTEM}", "Any unit", "arena {p[-1]}", At least, 1)'],
            [f'Remove Unit At Location("{SYSTEM}", "Any unit", All, "arena {p[-1]}")'])
    for p in people:
        add(me, [here(p), var("phase", "Exactly", WAIT, p), f'Switch("Switch {SW_BUSY}", not set)'], [f'Set Switch("Switch {SW_END}", set)'])
    add(me, ["Always()"], ["Leaderboard Computer Players(disabled)"], keep=False)
    if rule["energy"] == "full":             # 적의 마나를 늘 채운다. 메딕의 치료가 끊기지 않는다
        add(me, ["Always()"], [f'Modify Unit Energy("{SYSTEM}", "Men", 100, 0, "Anywhere")'])
    if guards:                               # 평균 256 바퀴(21초쯤)에 한 번, 흩어진 적을 다시 가운데로 부른다
        six = [f'Switch("Switch {b}", set)' for b in range(1, 7)]
        add(me, ["Always()"], [f'Set Switch("Switch {b}", randomize)' for b in range(1, 7)])
        add(me, six, [f'Set Switch("Switch {b}", randomize)' for b in (1, 2)])
        calls = [gather(u, p[-1]) for p in people for u in guards]
        for k in range(0, len(calls), MAX_ACTIONS - 1):
            add(me, six, calls[k:k + MAX_ACTIONS - 1])
    board = rule["board"]
    if board:
        add(me, ["Always()"], [put("beat", "Add", 1, SYSTEM)])
        for k, what in enumerate(board):
            label = esc(say("board_" + what))
            add(me, [var("beat", "Exactly", k * BOARD + 1, SYSTEM)],
                [f'Leader Board Points("{label}", Custom)' if what == "stage" else
                 f'Leader Board Resources("{label}", {"gas" if what == "lives" else "ore"})'])
        add(me, [var("beat", "At least", len(board) * BOARD, SYSTEM)], [put("beat", "Set To", 0, SYSTEM)])
    hyper = trig(me, ["Always()"], ["Wait(0)"] * 63)
    return SEP.join(out + [hyper] * 3)


def lots(game: dict) -> list[tuple[int, int]]:
    """추첨에 들어가는 (번호, 비중)."""
    out = [(0, game["gift"]["weight"])] if game["gift"] else []
    out += [(n, x["weight"]) for n, x in enumerate(game["levels"], 1)]
    return out + ([(len(game["levels"]) + 1, game["boss_weight"])] if game["bosses"] else [])


def most_extra(game: dict) -> bool:
    """보상으로 편대가 느는 맵인가."""
    gifts = (game["gift"] or {}).get("rewards", [])
    return any(g["give"] == "squad" for g in gifts) or any("squad" in x.get("reward", {}) for x in [*game["levels"], *game["bosses"]])


def _eighths(weights) -> list[list[list[str]]]:
    """스위치 1~3 의 여덟 눈을 가중치대로 나눠, 항목마다 걸리는 조건들을 돌려준다."""
    out, face = [], 0
    for part in shares(weights, 8):
        out.append([[f'Switch("Switch {b + 1}", {"set" if v >> b & 1 else "not set"})' for b in range(3)]
                    for v in range(face, face + part)])
        face += part
    return out


def _gimmick(add, sound, i, n, trick, u, clock, unit, wings, spots, mine, text) -> None:
    """보스에 붙는 버릇. 둘까지 겹칠 수 있어 저마다 다른 시계(clock)를 쓴다."""
    p, arena, spot, kind = f"Player {i}", f"arena {i}", f"boss {n} {i}", trick["kind"]
    here = mine + [f'Bring("{SYSTEM}", "{u}", "{arena}", At least, 1)']
    follow = f'Move Location("{SYSTEM}", "{u}", "{arena}", "{spot}")'
    every = turns(trick["every"]) if "every" in trick else 0
    if kind == "touch":                      # 둘레에 들어온 편대는 바로 죽는다
        add([p], here, [follow] + [f'Kill Unit At Location("{ME}", "{w}", All, "{spot}")' for w in wings])
        return
    if kind == "summon":                     # 시간을 끌수록 부하가 는다
        role, count = trick["foe"]
        add([p], here + [var(clock, "At least", every), f'Bring("{SYSTEM}", "{unit[role]}", "{arena}", At most, {trick["max"] - 1})'],
            [follow, f'Create Unit("{SYSTEM}", "{unit[role]}", {count}, "{spot}")', text("summon")])
    elif kind == "pulse":                    # 체력이 주기마다 바뀐다. 낮을 때 몰아서 잡는다
        for k, percent in enumerate(trick["percents"]):
            add([p], here + [var(clock, "Exactly", k * every + 1)],
                [f'Modify Unit Hit Points("{SYSTEM}", "{u}", {percent}, 0, "{arena}")'] + sound("tick", 100))
        every *= len(trick["percents"])
    elif kind == "strike":                   # 편대가 있던 자리에 조금 뒤 폭격이 떨어진다
        fx = (trick.get("mark", MARK_FX), trick.get("blast", BLAST_FX))
        add([p], here + [var(clock, "Exactly", every - WARN)],
            [f'Create Unit("{SYSTEM}", "{fx[0]}", 2, "mark {i}")', f'Kill Unit("{SYSTEM}", "{fx[0]}")', text("strike")] + sound("tick", 300))
        for w in reversed(wings):
            add([p], here + [var(clock, "Exactly", every - WARN - 1), f'Bring("{ME}", "{w}", "{arena}", At least, 1)'],
                [f'Move Location("{ME}", "{w}", "{arena}", "mark {i}")'])
        add([p], here + [var(clock, "Exactly", every)],
            [f'Create Unit("{SYSTEM}", "{fx[1]}", 1, "mark {i}")', f'Kill Unit("{SYSTEM}", "{fx[1]}")']
            + [f'Kill Unit At Location("{ME}", "{w}", {trick["most"]}, "mark {i}")' for w in wings])
    elif kind == "blink":                    # 다른 자리로 순간이동한다
        add([p], here + [var(clock, "Exactly", every)], [f'Set Switch("Switch {b}", randomize)' for b in (4, 5, 6)])
        for face in range(8):
            bits = [f'Switch("Switch {b + 4}", {"set" if face >> b & 1 else "not set"})' for b in range(3)]
            add([p], here + [var(clock, "Exactly", every)] + bits,
                [f'Move Unit("{SYSTEM}", "{u}", All, "{arena}", "{spots[face % len(spots)]} {i}")'] + sound("tick", 100))
    elif kind == "shield":                   # 잠깐 안 맞는다
        add([p], here + [var(clock, "Exactly", every - turns(trick["seconds"]))],
            [f'Set Invincibility("{SYSTEM}", "{u}", "{arena}", enabled)', text("shield")] + sound("tick", 300))
        add([p], here + [var(clock, "Exactly", every)], [f'Set Invincibility("{SYSTEM}", "{u}", "{arena}", disabled)'])
    add([p], mine + [var(clock, "At least", every)], [put(clock, "Set To", 0)])


# --- 얹는 트리거 ---

def names(game: dict, say=None) -> dict:
    """얹는 트리거 글에서 쓰는 이름표."""
    out = {k: f'"{ME}", "{v}"' for k, v in COUNTERS.items()}
    out.update({k: str(v) for k, v in beats(game).items() if k != "SPIN"})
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
