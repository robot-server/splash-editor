"""선택 항목 `options.teams`: 팀전. 설계에 적었을 때만 켜지고, 적지 않으면 맵이 바이트까지 예전과 같다.

같은 편은 동맹이다. 먼저 목표 킬을 채운 팀이나 상대 팀의 벙커를 모두 부순 팀이 이긴다. 사람이 안 들어온
자리는 같은 팀 컴퓨터가 벙커째 맡아서, 몇 명이 어느 팀에 들어가도 팀마다 집의 수가 같다.

팀 수, 인원, 수치, 글은 모두 설계에서 온다. 칸의 뜻과 켤 때는 NOTES.md 의 "선택 항목" 에 있다.
"""
from __future__ import annotations

import copy

from design import SLOTS, TEXT, Problems, board, table, uses, values

TEAM, ONE = "team", "one"        # 목표 킬을 팀이 합쳐서 채우나, 한 사람이 채우나
SIDES = 4                        # 게임의 세력은 넷까지다
CALL_BITS = (16, 17, 18, 19)     # 컴퓨터가 팀원의 뜻을 따를지, 팀원 집을 도울지
# 뼈대의 SLOTS 에 더 쓰는 값. 역시 이 맵에 나올 수 없는 건물이다
MORE = {
    "home": "Warp Gate",                    # 컴퓨터의 방: 0 부서짐, 1 주인이 있음
    # 사람 자리의 방은 비었거나 주인이 나갔을 수 있다. 게임은 그런 자리의 칸을 안 받으므로, 그 방을 맡을 컴퓨터의
    # 칸에 맡은 차례대로 적는다. home 의 2 는 빈자리를 컴퓨터가 맡았다는 뜻이다
    "home1": "Zerg Hatchery", "home2": "Zerg Lair", "home3": "Stasis Cell/Prison",
    "type1": "Zerg Nydus Canal", "type2": "Zerg Hydralisk Den", "type3": "Zerg Defiler Mound",
    "aim1": "Zerg Queen's Nest", "aim2": "Zerg Ultralisk Cavern", "aim3": "Zerg Spawning Pool",
    "load": "Psi Disrupter",                # 컴퓨터가 맡은 빈자리의 수
    "heed": "Power Generator",              # 이번에는 1 팀원의 비콘을 따른다, 2 공격받는 팀원 집을 돕는다, 3 둘 다
    "fresh": "Zerg Overmind",               # 팀 합계에 아직 안 넣은 킬 묶음
    "tally": "Zerg Overmind (With Shell)",  # 팀 합계 (킬 묶음의 수). 팀의 첫 컴퓨터 칸에 적는다
    "warn": "Zerg Cerebrate",               # 팀원 집 알림을 다시 띄울 때까지
    "idle": "Zerg Cerebrate Daggoth",       # 우리 팀이 다 부서지고 지난 바퀴
    "flip": "Protoss Temple",               # 순위표를 바꿀 때까지
    "how": "Xel'Naga Temple",               # 마지막 컴퓨터 칸(board): 1 킬로 이김, 2 마지막까지 남아서 이김
    "show": "Khaydarin Crystal Formation",  # 마지막 컴퓨터 칸(board): 이제 승패를 낸다
}
HUNT, STOP = 99, 99              # aim: 상대 방이 부서져 남은 곳을 고르는 중. act: 제 방이 부서져 영웅을 더 안 뽑음
FLIP = 10.0                      # 팀 합계와 한 사람 킬을 번갈아 보여 주는 간격 (초)

# 새로 생기는 글. (꼭 들어갈 값, 길이)
NEW = {
    "how": ((), 60), "side": (("name", "seats"), 40), "mate_out": (("player",), 60), "foe_out": (("player",), 60),
    "help": (("player",), 60), "lost_all": ((), 110), "board_team": (("goal",), 24),
}
# 뼈대의 글 가운데 팀전이면 뜻이 달라져 꼭 다시 써야 하는 것과, 그때 꼭 들어갈 값
AGAIN = {"description": ("goal",), "objectives": ("goal", "core", "every", "recipes", "teams", "how"), "intro": ("core", "mates"),
         "board": ("goal",), "out_me": ("core",), "won": ("goal",), "won_last": (), "lost": ("goal",)}

FORMAT = [
    ("options.teams", "칸?", 0, 0, "", "팀전"),
    ("options.teams.sides", "목록", 2, SIDES, "팀", "팀. 모든 자리가 한 팀에 꼭 한 번 들어간다"),
    ("options.teams.sides[]", "칸", 0, 0, "", "팀 하나"),
    ("options.teams.sides[].name", "글", 1, 12, "자", "로비와 화면에 보이는 팀 이름"),
    ("options.teams.sides[].seats", "목록", 2, 6, "명", "팀원의 자리 번호. `map.rooms` 의 차례이고 앞쪽이 사람이다. 컴퓨터가 하나는 있어야 한다"),
    ("options.teams.sides[].seats[]", "정수", 1, 8, "번", "자리"),
    ("options.teams.uneven", "글?", 5, 200, "자", "팀마다 인원이 두 명 넘게 다르면 꼭. 일부러 기울인 까닭. 이길 몫은 그대로 잰다"),
    ("options.teams.kills", "글", 3, 4, "", "`team` 이면 팀원의 킬을 더해서, `one` 이면 한 사람이 혼자 목표를 채운다"),
    ("options.teams.cover_goal", "참거짓?", 0, 0, "", "인원수 보정. `true` 면 `one` 에서 빈방을 맡은 컴퓨터는 맡은 수만큼 더 잡아야 이긴다. 빼면 몇 명이 하든 목표가 같다. 사용자가 바랄 때만 켠다"),
    ("options.teams.goal", "정수", 500, 60000, "킬", "이기는 킬. 팀전에서는 `rules.goal` 대신 쓴다"),
    ("options.teams.seconds", "수?", .8, 6, "초", "팀전에서 쓸 `rules.spawn.seconds`. 빈자리의 방에서도 늘 나오므로 뼈대보다 길게 잡는다"),
    ("options.teams.every", "정수?", 10, 500, "킬", "팀전에서 쓸 `rules.tickets.every`. `bonus_every` 도 같은 비율로 바뀐다"),
    ("options.teams.hp", "정수?", 2000, 200000, "체력", "팀전에서 쓸 `units.core.hp`"),
    ("options.teams.armor", "정수?", 0, 255, "방어", "팀전에서 쓸 `units.core.armor`. 낮추면 밀린 판이 빨리 끝나 유닛이 덜 쌓인다"),
    ("options.teams.rush", "정수", 4, 16, "/16", "컴퓨터가 갈 곳을 고를 때 상대 방으로 쳐들어갈 확률. 나머지는 가운데"),
    ("options.teams.follow", "정수", 0, 16, "/16", "컴퓨터가 갈 곳을 고를 때 같은 팀 사람이 비콘으로 고른 곳을 따라갈 확률"),
    ("options.teams.guard", "정수", 0, 16, "/16", "컴퓨터가 갈 곳을 고를 때 공격받는 팀원 집을 도우러 갈 확률. 따라갈 사람이 있으면 `follow` 가 먼저다"),
    ("options.teams.warn", "정수", 15, 180, "초", "팀원 집에 적이 들어왔다는 알림을 다시 띄우는 간격"),
    ("options.teams.text", "칸", 0, 0, "", "새로 생기는 글과, 뼈대의 글 대신 쓸 글"),
]
FORMAT += [(f"options.teams.text.{slot}", "글" + ("?" if slot == "board_team" else ""), 1, size, "자",
            "들어갈 값: " + " ".join(f"`{{{v}}}`" for v in must) if must else "") for slot, (must, size) in NEW.items()]
FORMAT += [(f"options.teams.text.{slot}", "글" + ("" if slot in AGAIN else "?"), 1, size, "자",
            "들어갈 값: " + " ".join(f"`{{{v}}}`" for v in AGAIN.get(slot, must)) if AGAIN.get(slot, must) else "")
           for slot, (when, must, size) in TEXT.items()
           if slot not in ("people", "computers", "alone", "out_other") and when not in ("stages", "priced", "minutes")]
FORMAT += [("options.teams.text.briefing", "목록", 3, 8, "개", "시작 전 안내"),
           ("options.teams.text.briefing[]", "글", 5, 90, "자", "한 문장이나 두 문장"),
           ("options.teams.text.tips", "목록?", 3, 12, "개", "빼면 뼈대의 도움말"),
           ("options.teams.text.tips[]", "글", 5, 90, "자", "한두 문장")]


def spec(design: dict) -> dict | None:
    return design.get("options", {}).get("teams")


def share(t: dict) -> int:
    """한 사람 몫의 목표 킬."""
    return t["goal"] // (min(len(s["seats"]) for s in t["sides"]) if t["kills"] == TEAM else 1)


def dress(design: dict) -> dict:
    """팀전의 글과 수치를 뼈대의 자리에 넣은 설계. 꺼져 있으면 받은 것을 그대로 돌려준다. 두 번 불러도 같다."""
    t = spec(design)
    if not t:
        return design
    design = copy.deepcopy(design)
    rules, units = design["rules"], design["units"]
    design["text"].update({k: v for k, v in t["text"].items() if k not in NEW})
    units["core"].update({k: t[k] for k in ("hp", "armor") if k in t})
    rules["spawn"]["seconds"] = t.get("seconds", rules["spawn"]["seconds"])
    old, new = rules["tickets"]["every"], t.get("every", rules["tickets"]["every"])
    rules["tickets"]["every"] = new
    if "bonus_every" in rules["tickets"]:
        rules["tickets"]["bonus_every"] = round(rules["tickets"]["bonus_every"] * new / old)
    old, rules["goal"] = rules["goal"], share(t)        # 뼈대의 검사와 특별 영웅은 한 사람 몫을 기준으로 본다
    for s in units["specials"]:
        s["kills"] = round(s["kills"] * rules["goal"] / old)
    return design


def fill(design: dict) -> dict:
    """팀전에서 어느 글에나 쓸 수 있는 값."""
    t = spec(design)
    if not t:
        return {}
    try:
        lines = [t["text"]["side"].format(name=s["name"], seats=", ".join(map(str, s["seats"]))) for s in t["sides"]]
    except (KeyError, ValueError, IndexError):      # 틀린 자리표는 check 가 알린다
        lines = []
    return {"goal": t["goal"], "teams": "\n".join(lines), "how": t["text"]["how"]}


def check(design: dict) -> Problems:
    """형식을 지난 설계의 팀전 칸이 말이 되는지 본다."""
    p, t = Problems("팀전"), spec(design)
    if not t:
        return p
    humans, seats = design["players"]["humans"], (design["players"]["humans"] + design["players"]["computers"])
    every, sizes = design["rules"]["tickets"]["every"], [len(s["seats"]) for s in t["sides"]]
    at, on = "options.teams.", uses(design)
    lacks = [why for ok, why in ((on["random"], "rules.spawn.kind 가 random"), (on["core"], "units.core"), (on["draw"], "rules.draw"),
                                 (on["goal"], "rules.goal"), (not on["minutes"], "rules.minutes 는 빼기"), (not on["priced"], "영웅의 price 는 빼기"),
                                 ("phases" not in design["rules"]["spawn"], "rules.spawn.phases 는 빼기"), (on["aims"], "rules.drive 는 빼거나 beacon"), (on["bots"], "players.computers 1 이상")) if not ok]
    if not p.need(not lacks, "options.teams", f"팀전은 랜덤 유닛과 벙커가 있는 판에서만 켤 수 있습니다. 필요한 것: {', '.join(lacks)}"):
        return p
    row = table().get(design["units"]["core"]["unit"])
    if row and not p.need(row["staredit_avail"] & 2 and not row["flags"] & 0x20000, "units.core.unit", "팀전은 빈자리의 건물을 트리거로 세우는데 이 건물은 그렇게 못 세웁니다. "
                          "크립이 필요 없는 건물로 바꾸세요"):
        return p
    seen: dict[int, int] = {}
    for i, side in enumerate(t["sides"], 1):
        for n in side["seats"]:
            here = f"{at}sides[{i}].seats"
            p.need(n <= seats, here, f"{n}번 자리가 없습니다. 자리는 1~{seats}번입니다")
            p.need(n not in seen, here, f"{n}번 자리가 {seen.get(n)}번째 팀에도 있습니다")
            seen.setdefault(n, i)
        p.need(any(humans < n <= seats for n in side["seats"]), f"{at}sides[{i}].seats", f"컴퓨터가 없습니다. 사람이 안 들어온 자리를 "
               f"맡을 컴퓨터({humans + 1}~{seats}번)를 하나는 넣으세요")
    lost = [str(n) for n in range(1, seats + 1) if n not in seen]
    p.need(not lost, at + "sides", f"{', '.join(lost)}번 자리가 어느 팀에도 없습니다")
    p.need(max(sizes) - min(sizes) <= 1 or "uneven" in t, at + "sides", f"팀마다 인원이 {', '.join(map(str, sizes))}명입니다. 차이를 한 명까지로 맞추거나, "
           "일부러 기울인 것이면 uneven 에 까닭을 적으세요")
    names = [s["name"] for s in t["sides"]]
    p.need(len(set(names)) == len(names), at + "sides", "팀 이름이 같습니다")
    every = t.get("every", every)
    if p.need(t["kills"] in (TEAM, ONE), at + "kills", f"{TEAM}(팀이 합쳐서)이나 {ONE}(한 사람이 혼자)만 됩니다 (지금 {t['kills']})"):
        size = t["goal"] // share(t)
        p.need(t["goal"] % (every * size) == 0 and 20 <= share(t) / every <= 80, at + "goal", f"한 사람 몫({share(t)})이 시민을 받는 "
               f"간격({every}킬)의 20~80배로 나누어떨어져야 합니다 (지금 {share(t) / every:.1f}배)")
        p.need((t["kills"] == TEAM) == ("board_team" in t["text"]), at + "text.board_team",
               "kills 가 team 일 때 꼭 적고, one 이면 뺍니다")
    rooms = 1 + max(len(Teams(design).covers(n)) for n in range(humans + 1, seats + 1)) if not p else 0
    p.need(rooms <= len(design["units"]["squads"]), "units.squads", f"컴퓨터 하나가 방 {rooms}곳을 맡는데 방마다 다른 유닛을 줄 수 없습니다. "
           "기본 유닛을 늘리거나 컴퓨터를 팀마다 고르게 두세요")
    return p


def again(design: dict) -> set[str]:
    """뼈대의 글 가운데 팀전이 갈아 끼운 칸."""
    return set((spec(design) or {}).get("text", ())) - set(NEW)


def text_rows(design: dict, rows: list) -> list[tuple[str, str, tuple, set]]:
    """글 검사가 볼 줄: (칸, 글, 꼭 들어갈 값, 이 칸에서만 쓸 수 있는 값). 갈아 끼운 글은 팀전 칸의 이름으로 알린다."""
    t = spec(design)
    if not t:
        return rows
    out = []
    for at, line, must, own in rows:
        slot = at[5:].split("[")[0]
        if slot in t["text"]:
            at, must = "options.teams." + at, AGAIN.get(slot, must)
        out.append((at, line, must, own | ({"mates", "team"} if slot == "intro" else set())))
    own = {"side": {"name", "seats"}, "mate_out": {"player"}, "foe_out": {"player"}, "help": {"player"}}
    return out + [(f"options.teams.text.{k}", t["text"][k], must, own.get(k, set())) for k, (must, _) in NEW.items() if k in t["text"]]


class Teams:
    """자리와 팀의 관계. 자리는 1번부터 센다."""

    def __init__(self, design: dict):
        t = spec(design)
        self.spec, self.text = t, t["text"]
        self.humans, self.seats = design["players"]["humans"], (design["players"]["humans"] + design["players"]["computers"])
        self.sides = [sorted(s["seats"]) for s in t["sides"]]
        self.whole = board(design)          # 판 전체의 값을 적는 자리
        self.names = [s["name"] for s in t["sides"]]
        self.side = {n: i for i, side in enumerate(self.sides, 1) for n in side}      # 팀 번호는 1번부터
        self.goal, self.every = t["goal"], design["rules"]["tickets"]["every"]
        self.sum = t["kills"] == TEAM
        self.scaled = t.get("cover_goal", False) and not self.sum       # 빈방을 맡은 컴퓨터의 목표를 늘리나 (인원수 보정, 기본은 끔)
        # 사람이 안 들어온 자리를 맡을 컴퓨터. 같은 팀 컴퓨터가 차례로 나눠 맡는다
        self.stand: dict[int, int] = {}
        for side in self.sides:
            bots = [n for n in side if n > self.humans]
            self.stand.update({n: bots[i % len(bots)] for i, n in enumerate(m for m in side if m <= self.humans)})

    def mates(self, n: int) -> list[int]:
        return [m for m in self.sides[self.side[n] - 1] if m != n]

    def foes(self, n: int) -> list[int]:
        return [m for m in range(1, self.seats + 1) if self.side[m] != self.side[n]]

    def pick(self, foes: list[int], value: int, i: int) -> int:
        """컴퓨터가 뽑은 값(0~15)으로 갈 곳을 정한다. 맡은 자리마다(i) 값을 밀어 서로 다른 곳으로 간다. 0 은 가운데."""
        value = (value + 5 * i) % 16
        return foes[value % len(foes)] if value < self.spec["rush"] else 0

    def who(self, n: int) -> dict:
        """자리마다 다른 값: 우리 팀 이름과 팀원 번호."""
        return {"team": self.names[self.side[n] - 1], "mates": ", ".join(map(str, self.mates(n)))}

    def covers(self, bot: int) -> list[int]:
        return [n for n, b in self.stand.items() if b == bot]

    def flag(self, n: int) -> int:
        """공격 비콘의 주인. 팀의 첫 컴퓨터로 맞춰 같은 팀이면 비콘 색이 같다."""
        return min(m for m in self.sides[self.side[n] - 1] if m > self.humans)

    def spot(self, name: str, room: int) -> tuple[str, str]:
        """방 하나의 값(home, type, aim)을 적는 (이름, 자리). 늘 뛰고 있는 컴퓨터의 칸만 쓴다."""
        bot = self.stand.get(room)
        return (f"{name}{self.covers(bot).index(room) + 1}", seat(bot)) if bot else (name, seat(room))

    def var(self, name: str, how: str, n: int, room: int) -> str:
        name, who = self.spot(name, room)
        return var(name, how, n, who)

    def put(self, name: str, how: str, n: int, room: int) -> str:
        name, who = self.spot(name, room)
        return put(name, how, n, who)

    def top(self) -> int:
        """한 자리가 채울 수 있는 가장 많은 킬. 여기까지 시민을 준다."""
        return self.goal if not self.scaled else self.goal * (1 + max(len(self.covers(n)) for n in range(1, self.seats + 1)))


def of(design: dict) -> Teams | None:
    return Teams(design) if spec(design) else None


# --- 트리거 --------------------------------------------------------------------
# kit 은 recipe.triggers 안의 도구다: add, say, bring, create, order, var, put, bits, shuffle, cycles 와 자리 목록

ME = "Current Player"
SLOT = {**SLOTS, **MORE}


def var(name: str, how: str, n: int, who: str = ME) -> str:
    return f'Deaths("{who}", "{SLOT[name]}", {how}, {n})'


def put(name: str, how: str, n: int, who: str = ME) -> str:
    return f'Set Deaths("{who}", "{SLOT[name]}", {how}, {n})'


def seat(n: int) -> str:
    return f"Player {n}"


def bonds(t: Teams, n: int) -> list[str]:
    return [f'Set Alliance Status("{seat(m)}", {"Allied Victory" if t.side[m] == t.side[n] else "Enemy"})'
            for m in range(1, t.seats + 1) if m != n]


def start(t: Teams, kit) -> None:
    """동맹을 맺고, 사람이 안 들어온 방을 컴퓨터가 맡는다."""
    for n in range(1, t.seats + 1):
        kit.add([seat(n)], ["Always()"], bonds(t, n) + [put("on", "Set To", 1), t.put("home", "Set To", 1, n)], keep=False)
        # 사람은 메뉴에서 동맹을 바꿀 수 있어 계속 되돌린다
        kit.add([seat(n)], [kit.pulse], bonds(t, n))
    for bot in range(t.humans + 1, t.seats + 1):
        for i, n in enumerate(t.covers(bot), 1):
            # 들어온 사람은 첫 바퀴에 on 을 켠다. 벙커가 있는지는 5 부터 보므로 그 전에 세운다
            kit.add([seat(bot)], ["Elapsed Time(At least, 2)", "Elapsed Time(At most, 4)", var("on", "Exactly", 0, seat(n))],
                    [kit.create(kit.core, 1, f"base {n}"), t.put("home", "Set To", 2, n), put("load", "Add", 1)], keep=False)
            # 맡은 방마다 다른 유닛이 나온다. 그래야 방마다 따로 움직일 수 있다
            for k in range(len(kit.squads)):
                j = (k + i) % len(kit.squads)
                kit.add([seat(bot)], [kit.playing, var("type", "Exactly", k + 1), t.var("home", "Exactly", 2, n),
                                      t.var("type", "Exactly", 0, n)],
                        [t.put("type", "Set To", j + 1, n), kit.create(kit.squads[j], 1, f"pen {n}"),
                         f'Set Invincibility("{ME}", "{kit.squads[j]}", "pen {n}", enable)'], keep=False)


def spawn(t: Teams, kit) -> None:
    """방의 벙커가 서 있는 동안 기본 유닛이 나온다. 컴퓨터는 맡은 방에서도 나온다."""
    for n in range(1, t.seats + 1):
        for room, state in ((n, 1), *((r, 2) for r in t.covers(n))):
            for k, unit in enumerate(kit.squads, 1):
                kit.add([seat(n)], [kit.playing, kit.pulse, var("type", "Exactly", k) if room == n else t.var("type", "Exactly", k, room), t.var("home", "Exactly", state, room)],
                        [kit.create(unit, kit.counts[k - 1], f"base {room}")])


def count(t: Teams, kit) -> None:
    """팀이 합쳐서 셀 때, 킬 묶음을 팀 합계에 넣는다. 나간 팀원의 킬도 남는다."""
    for side in t.sides:
        who = [seat(n) for n in side]
        kit.add(who, [var("fresh", "At least", 1)],
                [put("fresh", "Subtract", 1), put("tally", "Add", 1, seat(t.flag(side[0])))]
                + [f'Set Score("{w}", Add, {t.every}, Custom)' for w in who])


def think(t: Teams, kit) -> None:
    """컴퓨터는 이따금 갈 곳을 다시 고른다. 팀원의 비콘을 따르거나, 공격받는 팀원 집을 돕거나, 상대 방을 친다.

    맡은 방도 한 사람처럼 따로 움직인다. 방의 유닛과 갈 곳은 spot 이 정한 칸(type, aim)에 적고, 영웅은 제 방과 함께 간다.
    """
    bots = range(t.humans + 1, t.seats + 1)
    alarm = lambda room: [t.var("home", "At least", 1, room), kit.bring("Men", f"room {room}", "At least", kit.alarm, "Foes")]
    to = lambda room: f"room {room}" if room else "center"
    now = [kit.playing, var("think", "At least", kit.every)]
    kit.add([seat(n) for n in bots], [kit.playing], [put("think", "Add", 1)])
    for n in bots:
        me, foes, rooms = [seat(n)], t.foes(n), [n, *t.covers(n)]
        aim = lambda room, spots=rooms: [t.put("aim", "Set To", room, r) for r in spots]
        kit.add(me, now, kit.shuffle(kit.aim_bits) + kit.shuffle(CALL_BITS) + aim(0) + [put("heed", "Set To", 0)])
        for value in range(16):
            heed = (value < t.spec["follow"]) + 2 * (value >= 16 - t.spec["guard"])
            if heed:
                kit.add(me, now + kit.bits(CALL_BITS, value), [put("heed", "Set To", heed)])
        for i, r in enumerate(rooms):
            here = lambda how, k, r=r: t.var("aim", how, k, r)
            for value in range(16):
                room = t.pick(foes, value, i)
                if room:
                    kit.add(me, now + kit.bits(kit.aim_bits, value) + [t.var("home", "At least", 1, room)], aim(room, [r]))
            # 부서진 상대 방이 있으면 가운데서 기다리지 않고 남은 방으로 몰려간다. 안 그러면 양쪽이 끝없이 쌓는다
            for room in foes:
                kit.add(me, now + [here("Exactly", 0), t.var("home", "Exactly", 0, room)], aim(HUNT, [r]))
            for room in reversed(foes):
                kit.add(me, now + [here("Exactly", HUNT), t.var("home", "At least", 1, room)], aim(room, [r]))
            kit.add(me, now + [here("Exactly", HUNT)], aim(0, [r]))
        for room in reversed(t.mates(n)):
            kit.add(me, now + [var("heed", "At least", 2)] + alarm(room), aim(room, [n]))
        kit.add(me, now + [var("heed", "Exactly", 3)], [put("heed", "Set To", 1)])      # 따라갈 사람이 있으면 그쪽이 먼저다
        for mate in reversed([m for m in t.mates(n) if m <= t.humans]):
            for room in range(t.seats + 1):
                kit.add(me, now + [var("heed", "Exactly", 1), kit.bring(kit.chooser, f"aim {room}", "At least", 1, seat(mate))]
                        + ([t.var("home", "At least", 1, room)] if room else []), aim(room))
        # 명령한다. 나온 유닛은 벙커 옆에서 다음 명령을 기다리지 않고 바로 떠난다
        for r in rooms:
            for room in range(t.seats + 1):
                gone = t.var("aim", "Exactly", room, r)
                for k, unit in enumerate(kit.squads, 1):
                    kit.add(me, now + [gone, t.var("type", "Exactly", k, r)], [kit.order(unit, "field", to(room))])
                if r == n:
                    kit.add(me, now + [gone], [kit.order(u, "field", to(room)) for u in kit.heroes])
                if r != room:
                    kit.add(me, [kit.playing, kit.pulse, gone], [kit.order("Men", f"base {r}", to(room))])
            for k, unit in enumerate(kit.squads, 1):        # 제 방에 적이 들어오면 돌아와 막는다
                kit.add(me, [kit.playing, kit.pulse, t.var("type", "Exactly", k, r)] + alarm(r),
                        aim(r, [r]) + [kit.order(u, "field", to(r)) for u in (unit, *(kit.heroes if r == n else ()))])
        kit.add(me, now, [put("think", "Set To", 0)])
    people = [seat(n) for n in range(1, t.humans + 1)]
    for n in range(1, t.humans + 1):                    # 사람에게는 알려 준다. 갈지는 스스로 고른다
        for room in t.mates(n):
            kit.add([seat(n)], [kit.playing, var("warn", "Exactly", 0)] + alarm(room),
                    [kit.say(t.text["help"], player=room), f'Minimap Ping("room {room}")',
                     put("warn", "Set To", kit.cycles(t.spec["warn"]))])
    kit.add(people, [var("warn", "At least", 1)], [put("warn", "Subtract", 1)])


def finish(t: Teams, kit) -> None:
    """탈락, 승패, 순위표. 어느 자리가 먼저 떨어져도 끝나게 모두가 저마다 본다."""
    everyone, ready = [seat(n) for n in range(1, t.seats + 1)], "Elapsed Time(At least, 5)"
    people = everyone[:t.humans]
    # 컴퓨터는 맡은 벙커가 남아 있으면 계속 싸운다. 부서진 방의 유닛만 사라지고, 제 방이면 영웅도 사라지고 더 안 뽑는다
    for bot in range(t.humans + 1, t.seats + 1):
        for room in (bot, *t.covers(bot)):
            for k, unit in enumerate(kit.squads, 1):
                kit.add([seat(bot)], [ready, t.var("home", "Exactly", 0, room), t.var("type", "Exactly", k, room)],
                        [t.put("type", "Set To", 0, room), f'Kill Unit("{ME}", "{unit}")']
                        + ([put("act", "Set To", STOP)] + [f'Kill Unit("{ME}", "{u}")' for u in kit.heroes] if room == bot else []),
                        keep=False)
    gone = lambda rooms: ["Elapsed Time(At least, 10)"] + [f'Command("{seat(n)}", "{kit.core}", At most, 0)' for n in rooms]
    for n in range(1, t.seats + 1):
        # 방이 부서졌는지
        for state, owner in ((1, n), (2, t.stand.get(n))):
            if owner:
                kit.add(everyone, [ready, t.var("home", "Exactly", state, n), kit.bring(kit.core, f"base {n}", "At most", 0, seat(owner))],
                        [t.put("home", "Set To", 0, n)], keep=False)
        for slot, group in (("mate_out", t.mates(n)), ("foe_out", t.foes(n))):
            told = [seat(m) for m in group if m <= t.humans]
            if told:
                kit.add(told, [ready, t.var("home", "Exactly", 0, n)],
                        [kit.say(t.text[slot], player=n), f'Minimap Ping("room {n}")'], keep=False)
        # 가진 벙커가 하나도 없으면 탈락한다. 나간 사람도 같은 조건에 걸린다. 탈락한 사람은 시민 하나를 다시 받아,
        # 팀이 끝날 때까지 비콘으로 컴퓨터 팀원에게 갈 곳을 알릴 수 있다
        call = [f'Create Unit("{seat(n)}", "{kit.chooser}", 1, "attack home")',
                f'Set Invincibility("{seat(n)}", "{kit.chooser}", "attack home", enable)'] if n <= t.humans else []
        kit.add(everyone, [ready, var("on", "Exactly", 1, seat(n)), f'Command("{seat(n)}", "{kit.core}", At most, 0)'],
                [put("on", "Set To", 0, seat(n)), put("bye", "Set To", 1, seat(n)),
                 f'Kill Unit("{seat(n)}", "Men")', f'Kill Unit("{seat(n)}", "Buildings")'] + call, keep=False)
    kit.add(people, [var("bye", "At least", 1)], [kit.say(kit.text["out_me"])], keep=False)
    # 순위표
    kills = f'Leader Board Kills("{kit.esc(kit.text["board"].format(**kit.fixed))}", "Any unit")'
    if t.sum:
        kit.add(everyone, ["Always()"], [f'Leader Board Points("{kit.esc(t.text["board_team"].format(**kit.fixed))}", Custom)',
                                        "Leaderboard Computer Players(enable)"], keep=False)
        kit.add(everyone, ["Always()"], [put("flip", "Add", 1)])
        kit.add(everyone, [var("flip", "Exactly", kit.cycles(FLIP))], [kills])
        kit.add(everyone, [var("flip", "At least", 2 * kit.cycles(FLIP))],
                [put("flip", "Set To", 0), f'Leader Board Points("{kit.esc(t.text["board_team"].format(**kit.fixed))}", Custom)'])
    else:
        kit.add(everyone, ["Always()"], [kills, "Leaderboard Computer Players(enable)"], keep=False)
    # 이긴 팀을 정한다
    going = var("over", "Exactly", 0, t.whole)
    for s, side in enumerate(t.sides, 1):
        won = lambda how: [put("over", "Set To", s, t.whole), put("how", "Set To", how, t.whole)]
        if t.sum:
            kit.add(everyone, [going, var("tally", "At least", t.goal // t.every, seat(t.flag(side[0])))], won(1), keep=False)
        for n in side if not t.sum else ():
            for load in range(len(t.covers(n)) + 1) if t.scaled else (0,):
                kit.add([seat(n)], [going, kit.playing] + ([var("load", "Exactly", load)] if t.scaled else []) + [
                                    f'Kill("{ME}", "Any unit", At least, {t.goal * (load + 1)})'], won(1), keep=False)
        kit.add(everyone, [going] + gone(n for n in range(1, t.seats + 1) if n not in side), won(2), keep=False)
    # 팀이 셋 이상이면 우리 팀만 먼저 다 부서질 수 있다. 읽을 틈을 주고 내보낸다
    for n in range(1, t.humans + 1):
        s, me = t.side[n], [seat(n)]
        kit.add(me, gone(t.sides[s - 1]), [kit.say(t.text["lost_all"])], keep=False)
        kit.add(me, [going] + gone(t.sides[s - 1]), [put("idle", "Add", 1)])
        kit.add(me, [going, var("idle", "At least", kit.cycles(kit.leaving))], ["Defeat()"], keep=False)
        kit.add(me, [var("over", "At least", 1, t.whole)], [put("end", "Add", 1)])
        others = [o for o in range(1, len(t.sides) + 1) if o != s]
        told = var("end", "At least", 2)
        for how, slot in ((1, "won"), (2, "won_last")):
            kit.add(me, [var("over", "Exactly", s, t.whole), var("how", "Exactly", how, t.whole), told], [kit.say(kit.text[slot])], keep=False)
        for o in others:
            kit.add(me, [var("over", "Exactly", o, t.whole), var("how", "Exactly", 1, t.whole), told], [kit.say(kit.text["lost"])], keep=False)
        # 한 사람이 이기는 바퀴에 아직 이기지 않은 사람은 모두 진다. 그래서 팀원이 같은 바퀴에 이겨야 한다. 앞자리일수록
        # 먼저 신호를 올리게 두 바퀴씩 띄우면, 신호를 올린 사람보다 앞에서 도는 사람이 없어 모두가 같은 바퀴에 본다
        kit.add(me, [var("end", "At least", kit.cycles(kit.ending) + 2 * (n - 1))], [put("show", "Set To", 1, t.whole)], keep=False)
        kit.add(me, [var("show", "Exactly", 1, t.whole), var("over", "Exactly", s, t.whole)], ["Victory()"], keep=False)
        for o in others:
            kit.add(me, [var("show", "Exactly", 1, t.whole), var("over", "Exactly", o, t.whole)], ["Defeat()"], keep=False)


# --- 세력 --------------------------------------------------------------------

def set_forces(cli, t: Teams) -> None:
    """팀마다 세력 하나. 처음부터 동맹이라 트리거가 돌기 전에도 서로 안 때린다."""
    for s, side in enumerate(t.sides, 1):
        for n in side:
            cli.edit("player", "set", cli.path, str(n), "--force", str(s))
        cli.edit("force", "set", cli.path, str(s), "--name", t.names[s - 1], "--random-allies", "on",
                 "--allied-victory", "on", "--shared-vision", "on", "--randomize-start", "off")


def check_forces(raw: bytes, at: int, t: Teams) -> Problems:
    """저장한 맵의 세력이 설계와 같은지. FORC: 플레이어마다 세력 8칸, 이름 u16 4개, 깃발 4칸."""
    p = Problems("저장한 맵")
    for n, s in t.side.items():
        p.need(raw[at + n - 1] == s - 1, "FORC", f"{n}번 자리가 {s}번째 팀이어야 하는데 세력 {raw[at + n - 1] + 1} 입니다")
    for s in range(1, len(t.sides) + 1):
        p.need(raw[at + 15 + s] & 0b1111 == 0b1110, "FORC", f"세력 {s} 이 동맹, 동맹 승리, 시야 공유가 아닙니다")
    return p
