#!/usr/bin/env python3
"""설계의 균형을 숫자로 가늠하는 모의 대전. recipe.py 가 맵을 내보내기 전에 부른다.

    python3 simulate.py --design my-design.json                # 검사에 쓰는 것 전부
    python3 simulate.py --design my-design.json --games 60 --plans "때를 봄,늘 가운데"

게임 엔진이 아니다. 방과 가운데를 점으로 보고, 같은 점에 있는 적끼리 싸운다. 피해 유형·덩치·
연사·방어는 실제 규칙대로 셈하지만 길찾기, 사람의 손놀림, 기술, 업그레이드, 미네랄은 넣지 않았다.
절대값보다 값을 바꿨을 때 어느 쪽으로 움직이는지를 보는 데 쓴다.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import multiprocessing
import os
import random
import statistics

import grades
import teams
from design import LEVELS, RIVALS, dress, forms, minds, priced, top_kills, sight, uses
import unit_facts             # design 이 scripts 를 찾는 길을 넣은 뒤에 읽는다

STEP = 2.0                    # 한 번에 셈하는 초
FRAMES = 23.81                # Fastest 의 1초
GAMES = 100                   # 혼자 하는 판 수. 이만큼이면 승률이 5% 안팎으로 흔들린다
FARTHER = .02                 # 사거리 한 칸이 늘 때 더 쏘는 몫 (어림값. 게임에서 재지 않았다)
FRONT = 40                    # 한 곳에서 한 편이 한꺼번에 싸우는 수. 뒤에 쌓인 유닛은 앞이 비어야 싸운다 (어림값)
FRONT_AIR = 90                # 공중 유닛은 겹쳐서 날아 앞줄이 훨씬 넓다 (어림값)
WORKERS = 4                   # 팀전의 모의를 나눠 돌리는 프로세스 수
LIMIT = 100 * 60              # 이 시간이 지나도 안 끝나면 안 끝나는 판으로 본다
LAUNCHED = 4                  # 캐리어가 띄우는 인터셉터의 수 (맵이 채우는 만큼)
FACTOR = {0: (1, 1, 1, 1), 1: (0, .5, .75, 1.0), 2: (0, 1.0, .5, .25), 3: (0, 1, 1, 1), 4: (0, 1, 1, 1)}
# 공중만 때리는 무기의 쿨다운 {번호: 프레임}. 커세어와 발키리. unit-stats 가 공중 쿨다운을 안 내서 널리 알려진 값을 적었다
AIR_ONLY = {100: 8, 103: 64}
# 걷는 유닛의 속도(프레임당 픽셀, 속업이 끝난 값). 표에 없으면 4 로 어림한다
SPEED = {"Zergling": 8.0, "Hydralisk": 5.5, "Dragoon": 5.0, "Ultralisk": 7.0, "Zealot": 6.0, "Goliath": 4.6}

# 한 사람이 되풀이하는 방법. go 는 기본 유닛과 영웅을 어디로 보낼지 정한다.
PLANS = {
    "늘 가운데": dict(go="center"),
    "늘 옆집": dict(go="neighbor"),
    "늘 본진": dict(go="home"),
    "컴퓨터처럼 아무 데나": dict(go="random"),
    "때를 봄": dict(go="judge"),
    "때를 보며 방도 털기": dict(go="judge", raid=True),
    "때를 보고 유닛도 바꿈": dict(go="judge", reset=True),
    "때를 보지만 영웅은 아낌": dict(go="judge", keep=True),
}
DULL = ("늘 가운데", "늘 옆집", "늘 본진")
# 영웅을 골라 사는 판에서 무엇을 사는지. 나머지 움직임은 '때를 봄' 과 같다
BUYS = {"싼 영웅만": "cheap", "비싼 영웅만": "dear"}
# 팀전(options.teams)에서 사람 하나가 되풀이하는 방법. 상대 방만 옆집으로 친다
TEAM_PLANS = {
    "팀과 맞춤": dict(go="ally"),
    "팀을 안 봄": dict(go="judge"),
    "늘 가운데": dict(go="center"),
    "늘 옆집": dict(go="neighbor"),
    "늘 본진": dict(go="home"),
    "늘 팀원 집": dict(go="mate"),
}
TEAM_DULL = ("늘 가운데", "늘 옆집", "늘 본진", "늘 팀원 집")


class Kind:
    """역할 하나의 능력치."""

    def __init__(self, role, spec, row, turret, level, grade=None):
        gun = row if row["ground_weapon"] < 130 else turret
        flak = row if row["air_weapon"] < 130 else turret
        self.role, self.hp = role, float(spec["hp"])
        self.armor = spec["armor"] + level
        self.damage = spec.get("damage", 0) + level * spec.get("bonus", 1)
        self.type, self.size = gun["ground_dmg_type"], row["size"]
        self.rate = gun["ground_hits"] * FRAMES / max(1, gun["ground_cooldown"])
        self.melee = gun["ground_range"] < 60
        self.splash = 2 if gun.get("splash_outer", 0) > 0 else 0
        self.flyer, self.antiair = row["flyer"], flak["air_weapon"] < 130
        self.once = spec["unit"] in unit_facts.DIES        # 한 번 때리면 죽는다
        mine = gun["ground_weapon"] < 130
        if not mine and flak["air_weapon"] not in AIR_ONLY:                     # 탄을 쏘거나 무기가 없는 유닛. 공용 표에서 찾는다
            arms = {k: unit_facts.gun(spec["unit"], k) for k in ("ground", "air")}
            first, mine = arms["ground"] or arms["air"], bool(arms["ground"])
            self.antiair, self.melee, self.rate = bool(arms["air"]), False, 0.0
            if first:
                crew = LAUNCHED if first["owner"] == "Protoss Interceptor" else 1
                self.rate, self.type, self.splash = crew * first["hits"] * FRAMES / first["cooldown"], first["type"], 2 if first["splash"] else 0
        if gun["ground_weapon"] >= 130 and flak["air_weapon"] in AIR_ONLY:      # 공중만 때리는 유닛
            self.rate, self.type = flak["air_hits"] * FRAMES / AIR_ONLY[flak["air_weapon"]], flak["air_dmg_type"]
            self.melee, self.splash = False, 2
        self.busy = .6 if self.melee else .85          # 다가가거나 표적을 바꾸느라 못 때리는 시간
        self.grade = grade                             # 선택 항목 eud_grades 가 이 영웅에게 정한 값
        if grade:
            self.rate = gun["ground_hits"] * FRAMES / grades.interval(max(1, gun["ground_cooldown"]), grade)
            if gun["ground_range"] >= grades.GUN:      # 멀리서 쏘면 다가가느라 쉬는 시간이 준다 (어림값)
                self.busy = min(.95, max(.6, self.busy + FARTHER * grade["range"]))
        self.antiground = mine
        if self.once:
            self.rate = self.busy = 1.0                # versus 가 한 방의 피해가 된다
        # 움직임 표가 1 인 유닛은 걸음 그림이 속도를 정해서 표에 값이 없다
        pace = row["speed"] / 256 if row["speed"] > 1 else next((v for k, v in SPEED.items() if k in spec["unit"]), None) or unit_facts.pace(spec["unit"]) or 4
        self.speed = pace * FRAMES / 32
        self.hero = "tier" in spec
        self.tier = spec.get("tier", 0)

    def versus(self, other) -> float:
        """이 상대를 때릴 때의 초당 피해."""
        if not (self.antiair if other.flyer else self.antiground):
            return 0.0
        hit = max(.5, (self.damage - other.armor) * FACTOR[self.type][other.size])
        if self.grade:                      # 센 한 방은 약한 상대에게 남아서 버려진다
            hit = min(hit, other.hp / math.ceil(other.hp / hit))
        return self.rate * self.busy * hit


def stays(plan, kind, team, aim) -> bool:
    """따라 보내지 않는 영웅인지. keep 은 늘 제 방에 두는 영웅으로 True(모두)나 등급의 묶음이고, hold 는 남의 방을 칠 때만 있던 곳에 남기는 등급이다."""
    keep = plan.get("keep") or (plan.get("hold", ()) if aim not in (0, team) else ())
    return kind.hero and bool(keep) and (keep is True or kind.tier in keep)


class Unit:
    __slots__ = ("team", "kind", "hp", "node", "to", "eta", "goal")

    def __init__(self, team, kind, node, goal):
        self.team, self.kind, self.node, self.goal = team, kind, node, goal
        self.hp, self.to, self.eta = kind.hp, None, 0.0


class World:
    """판마다 바뀌지 않는 것."""

    def __init__(self, design, stats, walks):
        design = dress(design)
        units, self.rules = design["units"], design["rules"]
        self.on, level = uses(design), design["rules"].get("upgrade", {}).get("start", 0)
        by_name = {row["name"]: row for row in stats.values()}
        self.kinds = {}
        for part in ("squads", "heroes"):
            for role, spec in units[part].items():
                row = by_name[spec["unit"]]
                self.kinds[role] = Kind(role, spec, row, stats.get(str(row["subunit1"]), row), level,
                                        grades.of(design, spec["tier"]) if "tier" in spec else None)
        self.squads = [self.kinds[r] for r in units["squads"]]
        # 나오는 꼴: 계열마다 [(여기까지의 킬, 유닛, 수, 간격)]. 단계가 없으면 한 줄짜리 계열이다
        self.forms: dict[str, list] = {}
        for f in forms(design):
            self.forms.setdefault(f["line"], []).append((f["kills"], self.kinds[f["squad"]], f["count"], f["seconds"]))
        self.seated = design["rules"]["spawn"].get("lines") == "seat"
        self.phases = [(0, 1), *((p["after"] * 60, p["times"]) for p in self.rules["spawn"].get("phases", ()))]
        self.pools = [[self.kinds[r] for r, h in units["heroes"].items() if h.get("tier") == t and h.get("draw", True)]
                      for t in range(1, len(self.rules["draw"]["weights"]) + 1)] if self.on["draw"] else []
        self.menu = [(units["heroes"][r]["price"], self.kinds[r]) for r in priced(design)]
        self.minds = minds(design) or [{"think": 30, "rush": 10, "guard": 0}]        # 컴퓨터가 없으면 "컴퓨터처럼" 만 이 값을 쓴다
        self.merges = [(m["from"], self.kinds[m["to"]]) for m in units["merges"]]
        self.specials = sorted(((s["kills"], self.kinds[s["hero"]], s["at"]) for s in units["specials"]), key=lambda s: s[0])
        self.core = units.get("core", {"hp": math.inf, "armor": 0})
        spots = [design["map"]["center"][:2], *design["map"]["rooms"]]
        self.air = {(a, b): math.hypot(p[0] - q[0], p[1] - q[1]) for a, p in enumerate(spots) for b, q in enumerate(spots)}
        self.walks = walks
        # 한 유닛을 끌면 부대가 그 유닛보다 먼저 닿지 못한다. 나는 유닛은 곧장 가고 걷는 유닛은 길로 간다
        ahead = by_name[units["leader"]["unit"]] if self.on["leader"] else None
        self.lead = (ahead["speed"] / 256 if ahead["speed"] > 1 else unit_facts.pace(ahead["name"]) or 4) * FRAMES / 32 if ahead else math.inf
        self.route = walks if ahead and not ahead["flyer"] else self.air
        self.humans = design["players"]["humans"]
        self.computers = design["players"]["computers"]
        self.teams = teams.of(design)                  # 팀전이 꺼져 있으면 None
        self.top = self.teams.top() if self.teams else top_kills(design)         # 킬 보상을 받는 가장 많은 킬. 팀전은 한 사람 몫을 넘어도 준다
        # 게임은 1700기까지만 받는다. 시야를 밝히는 유닛과 건물, 영웅 자리를 뺀 만큼 기본 유닛이 쌓일 수 있다
        w, h = design["map"]["size"]
        self.room = 1700 - ((w // 18) * (h // 18) if sight(design) == "all" else 9) * self.humans - 150
        self.vs = {(a, b): a.versus(b) for a in self.kinds.values() for b in self.kinds.values()}
        # 벙커는 큰 건물이다. 방어를 뺀 피해가 그대로 들어간다
        self.siege = {k: k.rate * k.busy * max(.5, (k.damage - self.core["armor"]) * FACTOR[k.type][3])
                      for k in self.kinds.values()}


    def direct(self, a, b) -> bool:
        """가운데를 거치지 않고 가는 편이 확실히 빠른지."""
        return not a or not b or self.walks[a, b] < .85 * (self.walks[a, 0] + self.walks[0, b])

    def beat(self, line: str, kills: int, now: float) -> tuple:
        """이 계열이 지금 내보내는 (유닛, 수, 간격)."""
        kind, count, seconds = [f[1:] for f in self.forms[line] if kills >= f[0]][-1]
        return kind, count, seconds * [times for after, times in self.phases if now >= after][-1]


class Game:
    """nodes: 0 은 가운데, k 는 k번 방. teams 는 뛰는 자리 번호, plans 는 자리마다의 방법.

    side 는 {자리: 편}, boss 는 {자리: 그 자리를 맡은 컴퓨터}. 안 주면 저마다 적이고 저마다 제 자리만 맡는다.
    맡은 자리도 따로 싸우지만, 킬과 영웅은 맡은 컴퓨터에게 모인다.
    """

    def __init__(self, world, seed, teams, plans=None, force=None, heroes=True, side=None, boss=None):
        self.w, self.rng = world, random.Random(seed)
        self.side, self.boss = side or {t: t for t in teams}, boss or {t: t for t in teams}
        self.teams, self.heroes = list(teams), heroes
        self.on = {t: True for t in teams}
        self.plan = {t: {"go": "random", **(plans or {}).get(t, {})} for t in teams}
        names = list(world.forms)
        self.line = {t: (force or {}).get(t) or (names[(t - 1) % len(names)] if world.seated else self.rng.choice(names)) for t in teams}
        self.mind = {t: world.minds[(t - world.humans - 1) % len(world.minds)] for t in teams}
        self.want = {t: None for t in teams}
        self.owed = {t: 0 for t in teams}
        self.core = {t: float(world.core["hp"]) for t in teams}
        self.kills = {t: 0 for t in teams}
        self.steps, self.made = {t: 0 for t in teams}, {t: 0 for t in teams}
        self.special = {t: 0 for t in teams}
        self.when = {t: [0.0] for t in teams}      # 시민을 받은 때
        self.clock = {t: 0.0 for t in teams}
        self.think = {t: self.rng.uniform(0, self.mind[t]["think"]) for t in teams}
        self.aim = {t: 0 for t in teams}
        self.luck = {t: [] for t in teams}
        self.units, self.now, self.half, self.outs, self.peak = [], 0.0, None, [], 0
        self.reset_at = {t: 0.0 for t in teams}

    def spawn(self, team, kind, node=None):
        plan = self.plan[team]
        goal = team if stays(plan, kind, team, self.aim[team]) else self.aim[team]
        self.units.append(Unit(team, kind, team if node is None else node, goal))

    def hire(self, t) -> bool:
        """시민으로 영웅을 뽑거나 산다. 살 것을 먼저 정하고 그만큼 모은다. 못 사면 False."""
        w, rng = self.w, self.rng
        if w.menu:
            how = self.plan[t].get("buy")
            if self.want[t] is None:
                k = rng.randrange(len(w.menu) + bool(w.pools)) if how is None else None
                cost = {"cheap": min, "dear": max}.get(how)
                same = [m for m in w.menu if cost and m[0] == cost(p for p, _ in w.menu)]
                self.want[t] = rng.choice(same) if same else w.menu[k] if k < len(w.menu) else (1, None)
            price, kind = self.want[t]
            if self.owed[t] < price:
                return False
            self.want[t] = None
            if kind:
                self.owed[t] -= price
                self.spawn(t, kind)
                return True
        if not w.pools:
            return False
        self.owed[t] -= 1
        tier = rng.choices(range(len(w.pools)), w.rules["draw"]["weights"])[0]
        self.luck[t].append(tier)
        self.spawn(t, rng.choice(w.pools[tier]))
        return True

    def foes(self, team, units) -> int:
        """units 가운데 team 의 적이 몇인지."""
        return sum(self.side[u.team] != self.side[team] for u in units)

    @staticmethod
    def front(units):
        seen, out = {}, []
        for u in units:
            key = u.team, u.kind.flyer
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= (FRONT_AIR if u.kind.flyer else FRONT):
                out.append(u)
        return out

    def choose(self, team, here):
        """갈 곳을 다시 고른다."""
        if self.w.teams and self.side[team] != team:
            return self.choose_team(team, here)
        plan, alive = self.plan[team], [t for t in self.teams if self.on[t] and t != team]
        go = plan["go"]
        if go == "center" or not alive:
            return 0
        if go == "home":
            return team
        if go == "neighbor":
            order = sorted(alive, key=lambda t: (t - team) % 100)
            return order[0]
        if go == "random":
            value, foes = self.rng.randrange(16), [k for k in range(1, self.w.humans + self.w.computers + 1) if k != team]
            k = foes[value % len(foes)] if value < self.mind[team]["rush"] else 0
            return k if self.on.get(k) else alive[0] if len(alive) == 1 and self.w.on["core"] else 0      # 둘만 남으면 쳐들어간다
        # judge: 내 방이 위험하면 돌아오고, 이길 만하면 약한 집을 치고, 아니면 가운데서 싸운다
        def force(units, node=None, mine=False):
            return sum(u.hp * u.kind.damage * u.kind.rate for u in units
                       if (node is None or u.node == node) and (u.team == team) == mine)
        ours = force(self.units, mine=True)
        if force(here.get(team, ())) > .1 * ours + 1:
            return team
        siege = sum(self.w.siege[u.kind] for u in self.units if u.team == team)
        targets, easy, weak = [], [], []
        for t in alive:
            guard = sum(u.hp * u.kind.damage * u.kind.rate for u in here.get(t, ()) if u.team != team)
            if ours > 2.0 * guard and siege * 60 > self.core[t]:
                targets.append((self.core[t], t))
            weak.append((guard, t))
            if ours > 2.0 * guard:
                easy.append((self.w.walks[team, t], t))
        if targets:
            return min(targets)[1]
        if plan.get("raid") and easy:           # 부수지 못해도 만만한 방에서 갓 나온 유닛을 잡아 킬을 번다
            return min(easy)[1]
        middle = force(here.get(0, ()))
        if self.w.on["rivals"]:                 # 저마다 적이라 가운데의 모두가 나만 치지는 않는다. 가장 센 한 편과 견준다. 안 그러면 여덟이 모두 집에만 있는다
            middle = max((force([u for u in here.get(0, ()) if u.team == t]) for t in alive), default=0)
        if not middle and min(weak)[0] < ours and any(u.team == team for u in here.get(0, ())):
            return min(weak)[1]                 # 가운데에 싸울 사람이 없으면 기다리지 않고 가장 빈 방으로 간다. 안 그러면 여럿이 눈치만 본다
        return 0 if ours > middle else team

    def choose_team(self, team, here):
        """팀전에서 갈 곳. crew 는 맵의 컴퓨터(teams.think)와 같이 고른다."""
        w, plan, go, side = self.w, self.w.teams, self.plan[team]["go"], self.side
        live = [r for r in self.teams if self.on[r]]
        theirs = [r for r in live if side[r] != side[team]]
        mates = [r for r in live if side[r] == side[team] and r != team]
        if go == "center":
            return 0
        if go == "home":
            return team
        if go == "neighbor":
            return min(theirs, key=lambda r: w.walks[team, r], default=0)
        if go == "mate":
            return min(mates, key=lambda r: w.walks[team, r], default=team)
        if go == "crew":                        # 맡은 자리들의 갈 곳까지 {자리: 갈 곳} 으로 한꺼번에 정한다
            foes, value, call = plan.foes(team), self.rng.randrange(16), self.rng.randrange(16)
            out = {}
            for i, t in enumerate(t for t in self.teams if self.boss[t] == team):
                aim = plan.pick(foes, value, i)
                # 부서진 상대 방이 있으면 가운데서 기다리지 않고 남은 방으로 몰려간다
                out[t] = aim if aim in theirs else theirs[0] if theirs and len(theirs) < len(foes) else 0
            if call >= 16 - plan.spec["guard"]:
                out[team] = next((r for r in mates[::-1] if self.foes(team, here.get(r, ())) >= max(1, self.mind[team]["guard"])), out[team])
            if call < plan.spec["follow"]:
                for t in self.teams:
                    if self.plan[t]["go"] != "crew" and side[t] == side[team] and self.on[t] and self.aim[t] in (0, *live):
                        out = dict.fromkeys(out, self.aim[t])
            return out

        def force(units):
            return sum(u.hp * u.kind.damage * u.kind.rate for u in units)
        ours, my = [u for u in self.units if u.team == team], side[team]
        bad = {r: force(u for u in here.get(r, ()) if side[u.team] != my) for r in (0, *live)}
        if go == "ally":                # 팀이 모두 가운데에 모여 싸우다가, 팀의 힘이 앞서면 가장 빈 방부터 친다. 처음에는 두 배를 기다린다
            team_force, their_force = (force(u for u in self.units if (side[u.team] == my) == same) for same in (True, False))
            ahead = team_force > max(1, 2.2 - self.now / 900) * their_force
            return min(theirs, key=lambda r: (bad[r], self.core[r])) if theirs and ahead else 0
        # judge: 뼈대의 '때를 봄' 과 같다. 제 힘과 제 방만 본다
        if bad.get(team, 0) > .1 * force(ours) + 1:
            return team
        siege = sum(w.siege[u.kind] for u in ours)
        targets = [(self.core[r], r) for r in theirs if force(ours) > 2.0 * bad[r] and siege * 60 > self.core[r]]
        if targets:
            return min(targets)[1]
        return 0 if force(ours) > bad[0] else team

    def step(self):
        w, rng = self.w, self.rng
        self.now += STEP
        here: dict[int, list] = {}
        for u in self.units:
            if u.to is not None:
                u.eta -= STEP
                if u.eta <= 0:
                    u.node, u.to = u.to, None
            if u.to is None:
                here.setdefault(u.node, []).append(u)
        # 나오고, 뽑고, 갈 곳을 고른다
        self.peak = max(self.peak, len(self.units))
        own: dict[int, dict] = {t: {} for t in self.teams}
        for u in self.units:
            if u.kind.hero:
                own[u.team][u.kind.role] = own[u.team].get(u.kind.role, 0) + 1
        tickets = w.rules.get("tickets", {"every": math.inf})
        for t in self.teams:
            if not self.on[t]:
                continue
            self.clock[t] += STEP
            while True:
                kind, count, seconds = w.beat(self.line[t], self.kills[t], self.now)
                if self.clock[t] < seconds:
                    break
                self.clock[t] -= seconds
                for _ in range(count):
                    if len(self.units) < w.room:
                        self.spawn(t, kind)
            while self.heroes and self.kills[t] >= (self.steps[t] + 1) * tickets["every"] <= w.top:
                self.steps[t] += 1
                self.when[t].append(self.now)
                self.owed[t] += 1 + (self.mind[t].get("tickets", 0) if t > w.humans else 0)
                if "bonus_every" in tickets and self.steps[t] * tickets["every"] % tickets["bonus_every"] == 0:
                    self.owed[t] += tickets["bonus"]
            while self.owed[t] and self.hire(t):
                pass
            while self.heroes and self.special[t] < len(w.specials) and self.kills[t] >= w.specials[self.special[t]][0]:
                self.spawn(t, w.specials[self.special[t]][1], 0 if w.specials[self.special[t]][2] == "center" else None)
                self.special[t] += 1
            for need, to in w.merges:
                if all(own[t].get(r, 0) >= n for r, n in need.items()):
                    for r, n in need.items():
                        own[t][r] -= n
                        for u in [u for u in self.units if u.team == t and u.kind.role == r][:n]:
                            u.hp = 0
                    self.made[t] += 1
                    self.spawn(t, to)
            self.think[t] += STEP
            bot = self.plan[t]["go"] in ("random", "crew")
            if bot and self.mind[t]["guard"] and self.aim[t] != t and self.foes(t, here.get(t, ())) >= self.mind[t]["guard"]:
                self.aim[t] = t
                for u in self.units:
                    if u.team == t:
                        u.goal = t
            if self.plan[t]["go"] == "crew":
                continue                        # 갈 곳은 아래에서 맡은 컴퓨터가 한꺼번에 정한다
            if self.think[t] >= (self.mind[t]["think"] if bot else 10):
                self.think[t] = 0.0
                self.aim[t] = self.choose(t, here)
                for u in self.units:
                    if u.team == t and not (stays(self.plan[t], u.kind, t, self.aim[t]) and self.aim[t] != t):
                        u.goal = self.aim[t]
                if self.plan[t].get("reset") and self.now - self.reset_at[t] > 60:
                    self.maybe_reset(t)
        for t in self.teams:
            if self.plan[t]["go"] == "crew" and self.boss[t] == t and any(self.on[r] for r in self.teams if self.boss[r] == t):
                self.think[t] += STEP
                if self.think[t] >= w.rules["computer"]["think"]:
                    self.think[t] = 0.0
                    new = self.choose_team(t, here)
                    self.aim.update(new)
                    for u in self.units:
                        u.goal = new.get(u.team, u.goal)
        # 싸운다
        for node, units in here.items():
            sides: dict[int, list] = {}
            for u in units:
                if u.hp > 0:
                    sides.setdefault(self.side[u.team], []).append(u)
            host = self.side[node] if self.on.get(node) else None
            if len(sides) < 2 and (host is None or not sides or host in sides):
                continue
            # 아무리 쌓여도 한꺼번에 싸우는 것은 앞줄뿐이다
            if self.w.teams:                    # 앞줄은 한 사람에 FRONT 기다. 팀이어도 저마다 다른 쪽에서 온다
                sides = {s: self.front(us) for s, us in sides.items()}
            else:
                sides = {t: self.front(us) for t, us in sides.items()}
            pools = {t: [u for s, us in sides.items() if s != t for u in us] for t in sides}
            for t, us in sides.items():
                foes = pools[t]
                # 상대가 적으면 남는 손이 벙커를 때린다
                spare = us if not foes else us[3 * len(foes):]
                if host is not None and host != t and spare and self.on[node]:
                    self.core[node] -= sum(w.siege[u.kind] * (1 if u.kind.once else STEP) for u in spare)
                    for u in spare:
                        if u.kind.once and w.siege[u.kind]:
                            u.hp = 0
                    if self.core[node] <= 0:
                        self.fall(node)
                for u in us:
                    if not foes:
                        break
                    left = STEP
                    if u.kind.once:                 # 부딪혀 죽는다. 둘레도 함께 다친다
                        hurt = [v for v in (foes[int(rng.random() * len(foes))] for _ in range(3)) if v.hp > 0 and w.vs[u.kind, v.kind]]
                        for v in dict.fromkeys(hurt):
                            v.hp -= w.vs[u.kind, v.kind]
                            if v.hp <= 0:
                                v.hp = 0
                                self.kills[self.boss[u.team]] += 1
                        if hurt:
                            u.hp = 0
                        continue
                    for _ in range(4):              # 남는 시간은 다음 표적에 쓴다
                        v = foes[int(rng.random() * len(foes))]
                        rate = w.vs[u.kind, v.kind]
                        if v.hp <= 0 or not rate:
                            continue
                        use = min(left, v.hp / rate)
                        v.hp -= use * rate
                        left -= use
                        if v.hp <= .01:
                            v.hp = 0
                            self.kills[self.boss[u.team]] += 1
                        for _ in range(u.kind.splash):
                            x = foes[int(rng.random() * len(foes))]
                            if x.hp > 0 and x is not v:
                                x.hp -= .5 * use * w.vs[u.kind, x.kind]
                                if x.hp <= 0:
                                    x.hp = 0
                                    self.kills[self.boss[u.team]] += 1
                        if left <= .05:
                            break
        self.units = [u for u in self.units if u.hp > 0 and self.on[u.team]]
        # 적이 없으면 갈 길을 간다
        busy = {}
        for u in self.units:
            if u.to is None:
                busy.setdefault(u.node, set()).add(self.side[u.team])
        if w.teams and any(self.side[t] != t for t in self.teams):
            self.walk_teams()
            return
        for u in self.units:
            leaves = len(busy.get(u.node, ())) < 2 or self.plan[u.team]["go"] in ("judge", "ally")   # 사람은 싸우다가도 뺀다
            if u.to is None and u.node != u.goal and leaves:
                u.to = u.goal if u.kind.flyer or w.direct(u.node, u.goal) else 0
                u.eta = (w.air if u.kind.flyer else w.walks)[u.node, u.to] / u.kind.speed
                if u.team <= w.humans:
                    u.eta = max(u.eta, w.route[u.node, u.to] / w.lead)
        if self.half is None and max(self.kills.values()) * 2 >= w.rules.get("goal", math.inf) or self.half is None and self.now * 2 >= w.rules.get("minutes", math.inf) * 60 * .672:
            self.half = dict(self.kills)

    def walk_teams(self):
        """팀전의 걸음. 뼈대의 모의와 달리 적이 몇 안 되면 싸우다가도 떠난다. 한 팀이 몰려와 있으면 갓 나온 유닛 하나에
        수십 기가 붙들리는데, 맵의 부대는 공격 명령을 받고 떠난다."""
        crowd: dict[int, dict] = {}
        for u in self.units:
            if u.to is None:
                here = crowd.setdefault(u.node, {})
                here[self.side[u.team]] = here.get(self.side[u.team], 0) + 1
        for u in self.units:
            if u.to is None and u.node != u.goal:
                here = crowd[u.node]
                foes = sum(here.values()) - here[self.side[u.team]]
                if self.plan[u.team]["go"] in ("judge", "ally") or foes * 4 <= here[self.side[u.team]]:
                    u.to = u.goal if self.w.direct(u.node, u.goal) else 0
                    u.eta = self.w.walks[u.node, u.to] / u.kind.speed

    def maybe_reset(self, t):
        """지금 나와 있는 적에게 잘 듣는 유닛이 따로 있으면 바꾼다."""
        foes = [u.kind for u in self.units if u.team != t and not u.kind.hero]
        if not foes or not self.w.on["random"]:
            return
        score = lambda k: statistics.fmean(self.w.vs[k, f] / f.hp - self.w.vs[f, k] / k.hp for f in foes)
        table = sorted(self.w.squads, key=score)
        if table.index(self.w.kinds[self.line[t]]) < len(table) / 3:
            for u in self.units:
                if u.team == t and not u.kind.hero:
                    u.hp = 0
            self.line[t] = self.rng.choice(self.w.squads).role
            self.reset_at[t] = self.now

    def fall(self, team):
        self.on[team] = False
        self.outs.append((team, self.now))
        for u in self.units:
            if u.team == team:
                u.hp = 0

    def champion(self):
        """팀전에서 이긴 팀. 아직이면 None."""
        t, side = self.w.teams, self.side
        left = {side[r] for r in self.teams if self.on[r]}
        if len(left) == 1:
            return left.pop()
        if t.sum:
            score = {s: sum(k for p, k in self.kills.items() if side[p] == s) for s in left}
        else:                                   # 보정을 켰으면 빈자리까지 맡은 컴퓨터는 그 수만큼 더 잡아야 한다
            load = lambda p: max(1, list(self.boss.values()).count(p)) if t.scaled else 1
            score = {s: max(k / load(p) for p, k in self.kills.items() if side[p] == s) for s in left}
        best = max(score, key=score.get)
        return best if score[best] >= t.goal else None

    def run_teams(self, limit=LIMIT):
        while self.now < limit:
            self.step()
            won = self.champion()
            if won:
                return won
        return None

    def run(self):
        goal, bell = self.w.rules.get("goal", math.inf), self.w.rules.get("minutes", math.inf) * 60 * .672      # 시계의 1분은 실제 40초쯤
        while self.now < LIMIT:
            self.step()
            alive = [t for t in self.teams if self.on[t]]
            top = max(alive, key=lambda t: self.kills[t]) if alive else None
            if len(alive) <= 1 or self.kills[top] >= goal or self.now >= bell:
                return top
        return None


def play(world, plan, games, solo=True, seed=0, force=None, people=1):
    """자리를 돌아가며 한 사람(people 이면 그만큼)이 plan 대로 하고 나머지는 컴퓨터처럼 한다. 이긴 몫은 그 첫 사람의 것이다."""
    seats = world.humans + world.computers
    wins, minutes, outs, stuck, results = 0, [], 0, 0, []
    for g in range(games):
        me = g % world.humans + 1
        crew = [(me - 1 + i) % world.humans + 1 for i in range(people)]
        teams = [*crew, *range(world.humans + 1, seats + 1)] if solo else list(range(1, seats + 1))
        game = Game(world, seed + g, teams, dict.fromkeys(crew, plan), {me: force} if force else None)
        winner = game.run()
        wins += winner == me
        stuck += winner is None
        outs += not game.on[me]
        minutes.append(game.now / 60)
        results.append((game, winner, me))
    return wins / games, minutes, outs / games, stuck, results


def play_team(world, plans, seed, limit=LIMIT):
    """팀전 한 판. limit 초가 지나면 이긴 팀이 없다. plans 는 {사람 자리: 방법}. 나머지 사람 자리는 비었고 같은 팀 컴퓨터가 맡는다. (판, 이긴 팀) 을 돌려준다."""
    t = world.teams
    here = range(t.seats, 0, -1)            # 컴퓨터를 앞에 두면 맡은 자리가 그 뒤에 온다
    # 팀 번호는 자리 번호와 헷갈리지 않게 음수로 준다
    side, boss = {n: -t.side[n] for n in here}, {n: n if n in plans else t.stand.get(n, n) for n in here}
    game = Game(world, seed, here, {n: plans.get(n, {"go": "crew"}) for n in here}, side=side, boss=boss)
    won = game.run_teams(limit)
    game.units, game.w = [], None           # 다른 프로세스에서 돌려받을 때 가볍게
    return game, won and -won


def play_teams(world, jobs):
    """[(plans, seed, limit)] 를 모두 돌린다. 판마다 seed 가 정해져 있어 나눠 돌려도 결과가 같다."""
    return spread(world, play_team, jobs)


def spread(world, play_one, jobs):
    """play_one(world, *job) 을 여러 프로세스에 나눠 돌린다. 결과의 차례는 jobs 와 같다."""
    if "fork" not in multiprocessing.get_all_start_methods() or len(jobs) < 6:
        return [play_one(world, *job) for job in jobs]
    global WORLD
    WORLD = world
    with multiprocessing.get_context("fork").Pool(min(WORKERS, max(1, (os.cpu_count() or 2) // 2))) as pool:
        return pool.map(_play_one, [(play_one, job) for job in jobs], chunksize=2)


def _play_one(work):
    return work[0](WORLD, *work[1])


def play_won(world, plan, seed) -> bool:
    """play 의 seed 번째 판을 이겼는지."""
    me = seed % world.humans + 1
    return Game(world, seed, [me, *range(world.humans + 1, world.humans + world.computers + 1)], {me: plan}).run() == me


def play_rivals(world, plan, rest, people, seed):
    """사람끼리 한 판. 자리를 섞어 people 명을 앉히고, 첫 사람만 plan 대로, 나머지는 rest 대로 한다. (판, 이긴 자리, 첫 사람) 을 돌려준다."""
    crew = random.Random(seed * 7919 + people).sample(range(1, world.humans + 1), people)
    game = Game(world, seed, crew, {t: plan if t == crew[0] else rest for t in crew})
    won = game.run()
    game.units, game.w = [], None           # 다른 프로세스에서 돌려받을 때 가볍게
    return game, won, crew[0]


def duel(world, a, b, seconds=300) -> float:
    """기본 유닛끼리 영웅 없이 가운데에서 붙을 때 a 쪽이 번 킬의 몫. 0.5 면 비긴다."""
    kills = [0, 0]
    for seed in range(12):                  # 여섯 판이면 킬의 몫이 5%포인트까지 흔들렸다
        game = Game(world, seed, (1, 2), {1: {"go": "center"}, 2: {"go": "center"}}, {1: a.role, 2: b.role}, heroes=False)
        while game.now < seconds and len(game.outs) == 0:
            game.step()
        kills[0] += game.kills[1]
        kills[1] += game.kills[2]
    return kills[0] / max(1, sum(kills))


def matchups(world) -> dict[str, dict[str, float]]:
    """기본 유닛의 상성표. 구도와 상관없이 같은 값이 나오게 40칸 거리에서 붙인다."""
    world = copy.copy(world)
    world.seated, world.phases = False, [(0, 1)]
    if not world.on["random"]:              # 단계가 있으면 유닛 하나하나를 한 번에 하나씩 나오는 것으로 견준다
        world.forms = {k.role: [(0, k, 1, world.rules["spawn"]["seconds"])] for k in world.squads}
    world.air = {(a, b): 40 * (2 if a and b else 1) for a in range(3) for b in range(3)}
    world.walks = {(a, b): 40 * (2 if a and b else 1) for a in range(3) for b in range(3) if a != b}
    table = {k.role: {} for k in world.squads}
    for i, a in enumerate(world.squads):
        for b in world.squads[:i]:
            share = duel(world, a, b)
            table[a.role][b.role], table[b.role][a.role] = share, 1 - share
    return table


def balance(design, stats, walks, rounds=30) -> dict[str, tuple[int, int, float]]:
    """기본 유닛의 체력을 고쳐 서로 비슷해지는 값을 찾는다. {역할: (체력, 피해, 킬의 몫)}

    피해는 정수라 1 만 달라도 크게 흔들리므로, 처음 몇 번만 피해도 고치고 그 뒤로는 체력만 고친다.
    """
    design = copy.deepcopy(design)
    squads, best, worst = design["units"]["squads"], {}, 1.0
    for n in range(rounds):
        table = matchups(World(design, stats, walks))
        mean = {r: statistics.fmean(row.values()) for r, row in table.items()}
        off = max(abs(v - .5) for v in mean.values())
        if off < worst:
            worst, best = off, {r: (squads[r]["hp"], squads[r]["damage"], v) for r, v in mean.items()}
        for role, v in mean.items():
            f = 1 - (v - .5) * .6 * .93 ** n
            squads[role]["hp"] = round(squads[role]["hp"] * f)
            if n < 6:
                squads[role]["damage"] = max(4, round(squads[role]["damage"] * f))
    return best


def pace(results, wrong, lines) -> None:
    """단계 사이: 첫 영웅까지, 그리고 다음 영웅까지 가장 오래 기다린 시간. results 는 (판, 이긴 쪽, 내 자리)."""
    waits = [[b - a for a, b in zip(g.when[me], g.when[me][1:])] for g, _, me in results if len(g.when[me]) > 3]
    if waits:
        first, gap = (statistics.median(f(w) for w in waits) / 60 for f in (lambda w: w[0], lambda w: max(w[1:])))
        lines.append(f"  첫 영웅까지 {first:.1f}분, 다음 영웅까지 가장 오래 기다린 시간 {gap:.1f}분 (중앙)")
        if not .3 <= first <= 5:
            wrong("rules.tickets.every", f"첫 영웅까지 {first:.1f}분입니다 (0.3~5분). every 를 {'올리' if first < .3 else '낮추'}세요")
        if gap > 7:
            wrong("rules.tickets.every", f"영웅 하나를 {gap:.1f}분이나 기다리는 때가 있습니다 (7분 이하). every 를 낮추거나 "
                  "spawn.seconds 를 줄이세요")


def might(world, kind, rate) -> float:
    """1초에 rate 기씩 나오는 유닛의 힘. 명단의 모든 유닛과 붙었을 때의 평균이고, 두 배면 같은 때에 나온 병력 둘을 이긴다."""
    odds = [math.log(kind.hp * max(.01, world.vs[kind, z]) / (z.hp * max(.01, world.vs[z, kind]))) for z in world.squads]
    return rate * math.exp(statistics.fmean(odds) / 2)


def lines_fair(world, design, results, wrong, lines) -> None:
    """단계가 오를수록 세지는지, 계열끼리 힘이 비슷한지."""
    for name, steps in world.forms.items():
        force = [might(world, kind, count / seconds) for _, kind, count, seconds in steps]
        lines.append(f"  {design['units']['lines'][name]['name']} 단계마다의 힘 (첫 단계가 1): " + ", ".join(f"{f / force[0]:.1f}" for f in force))
        for i, (a, b) in enumerate(zip(force, force[1:]), 2):
            if b < 1.05 * a:
                wrong(f"units.lines.{name}.steps[{i}]", f"{i}단계의 힘이 앞 단계의 {b / a:.1f}배입니다. 진화했는데 안 세지면 킬을 모을 까닭이 없습니다. 능력치나 count 를 올리세요")
            if b > 2.5 * a:
                lines.append(f"    {i}단계가 앞 단계의 {b / a:.1f}배입니다. 먼저 넘어간 사람을 따라잡기 어렵습니다")
    if len(world.forms) > 1:
        won, had = {n: 0 for n in world.forms}, {n: 0 for n in world.forms}
        for g, w, _ in results:
            for t in g.teams:
                had[g.line[t]] += 1
            if w:
                won[g.line[w]] += 1
        rate = {n: won[n] / max(1, had[n]) for n in won}
        lines.append("  계열마다 이긴 몫: " + ", ".join(f"{n} {v:.0%}" for n, v in rate.items()))
        if design["rules"]["fair"] == "even" and max(rate.values()) > 2.5 * max(.02, statistics.fmean(rate.values())):
            best = max(rate, key=rate.get)
            wrong(f"units.lines.{best}", f"이 계열이 {rate[best]:.0%} 이겨 다른 계열보다 훨씬 셉니다. 능력치나 문턱을 맞추거나 rules.fair 를 wild 로 적으세요")


def squads_fair(world, design, wrong, lines) -> None:
    """기본 유닛끼리 힘이 비슷하고 서로 이기고 지는지. fair 가 wild 면 고르기는 안 보고, 공짜로 바꿀 수 있을 때 계속 바꾸는 것이 정답인지만 본다."""
    table = matchups(world)
    mean = {r: statistics.fmean(row.values()) for r, row in table.items()}
    lines.append("기본 유닛끼리 1대1 (킬의 몫, 0.50 이 비김): " + ", ".join(f"{r} {v:.2f}" for r, v in mean.items()))
    if design["rules"].get("fair") == "wild":
        reset = design["rules"].get("reset")
        if reset and not reset["price"] and max(mean.values()) > .7:
            wrong("rules.reset.price", f"가장 센 유닛이 킬의 {max(mean.values()):.0%} 를 가져가는데 바꾸기가 공짜라, 그것이 나올 때까지 바꾸면 됩니다. 값을 받거나 바꾸기를 빼세요")
        return
    if not matters(world):
        return
    for role, v in mean.items():
        spec, at = design["units"]["squads"][role], f"units.squads.{role}"
        if not .35 <= v <= .65:
            wrong(at, f"다른 기본 유닛과 붙으면 킬의 {v:.0%} 를 가져가 너무 {'셉' if v > .5 else '약합'}니다 (35~65%). "
                  f"hp {spec['hp']} 나 damage {spec['damage']} 를 {'낮추' if v > .5 else '올리'}세요. "
                  "simulate.py --balance 가 고른 값을 찾아 줍니다")
        elif min(table[role].values()) > .5 or max(table[role].values()) < .5:
            wrong(at, f"{'지는' if v > .5 else '이기는'} 상대가 하나도 없어 상성이 없습니다. 피해 유형이나 덩치가 다른 유닛을 섞으세요")


def matters(world) -> bool:
    return len(world.squads) > 2                # 둘이면 상성표가 한 칸이라 고르기를 따질 것이 없다


def grade_ways(world, design, go) -> dict[str, dict]:
    """선택 항목 eud_grades: 영웅을 등급으로 나눠 쓰는 방법. 한 등급만 데리고 다니거나(나머지는 늘 제 방), 남의 방을 칠 때 한 등급을 남긴다."""
    if not grades.spec(design):
        return {}
    tiers = sorted({k.tier for k in world.kinds.values() if k.hero})
    rank = lambda t: design["text"]["ranks"][t - 1]
    return {**{f"{rank(t)}만 보냄": dict(go=go, keep=tuple(x for x in tiers if x != t)) for t in tiers},
            **{f"칠 때 {rank(t)} 남김": dict(go=go, hold=(t,)) for t in tiers}}


def judge_grades(world, design, wins, plain, wrong, lines) -> None:
    """등급을 나눠 쓰는 것이 고민이 되는지. wins 는 {방법: 판마다 이겼는지}, plain 은 영웅을 다 같이 보냈을 때."""
    at, ranks = "options.eud_grades.grades", design["text"]["ranks"]
    power = [grades.power(world, t) for t in range(1, len(world.pools) + 1)]
    lines.append("등급마다 영웅 하나의 초당 피해 (기본 유닛에게 / 벙커에): "
                 + ", ".join(f"{r} {a:.0f}/{b:.0f}" for r, (a, b) in zip(ranks, power)))
    for t, (low, high) in enumerate(zip(power, power[1:]), 1):
        if high[0] <= low[0] and high[1] <= low[1]:
            wrong(f"{at}[{t + 1}]", f"{ranks[t]} 영웅이 {ranks[t - 1]} 영웅보다 기본 유닛에게도 벙커에도 약합니다. damage 를 올리거나 interval 을 낮추세요")
    count, best = min(map(len, wins.values())), 0.0
    base = statistics.fmean(plain[:count])          # 같은 판끼리 견준다
    lines.append(f"  영웅을 다 같이 보내면 {base:.0%} (같은 {count}판)")
    for name, row in wins.items():
        rate = statistics.fmean(row[:count])
        best = max(best, 0 if name.endswith("보냄") else rate)
        lines.append(f"  '{name}': {rate:.0%}")
        if name.endswith("보냄") and rate > base + .1:
            wrong(at, f"'{name}' 을 되풀이하면 {rate:.0%} 이깁니다 (다 같이 보내면 {base:.0%}). 그 등급 하나로 다 됩니다. 그 등급의 damage 나 range 를 낮추세요")
    if best < base - .05:
        wrong(at, f"등급을 나눠 써도 가장 나은 것이 {best:.0%} 라 늘 다 같이 보내면 됩니다 ({base:.0%}). 등급마다 하는 일이 갈리게 interval 과 damage 를 더 벌리세요")


def judge(design, stats, walks, games=GAMES) -> dict:
    """맵을 내보내도 되는지 잰다. why 는 (종류, 설계의 칸, 까닭), lines 는 알려 줄 숫자다."""
    world, why, lines = World(design, stats, walks), [], []
    wrong = lambda at, line: why.append(("모의", at, line))
    if world.teams:
        judge_teams(world, design, wrong, lines, max(10, games * 6 // 10))
        return {"why": why, "lines": lines}
    if design["play"]["level"] == RIVALS:
        judge_rivals(world, design, wrong, lines, games)
        return {"why": why, "lines": lines}
    on, aim, level = world.on, design["play"], LEVELS[design["play"]["level"]]
    low, high = aim["minutes"]
    long = "rules.goal" if on["goal"] else "rules.minutes" if on["minutes"] else "units.core"
    wise, minutes, outs, stuck, results = play(world, PLANS["때를 봄"], games)
    how = "때를 봄"
    if on["minutes"] or not on["core"]:         # 킬만 겨루는 판이면 부수지 못할 방도 털 만하다. 나은 쪽을 잘하는 사람으로 본다
        other = play(world, PLANS["때를 보며 방도 털기"], games)
        if other[0] > wise:
            how, (wise, minutes, outs, stuck, results) = "때를 보며 방도 털기", other
    best, n = PLANS[how], aim["people"]
    lines.append(f"혼자 (컴퓨터 {world.computers}): 때를 보며 싸우면 {wise:.0%} 이김, 탈락 {outs:.0%}, 한 판 중앙 {statistics.median(minutes):.0f}분"
                 + (" (방도 턺)" if "raid" in best else "") + (". 기준이 아니라 참고다" if n > 1 else ""))
    if not wise:
        wrong("rules.computer", f"혼자 들어오면 {games}판 가운데 한 판도 못 이깁니다. 어려워도 되지만 아주 잘하는 사람이 이길 길은 있어야 합니다")
    crowd = (wise, minutes, outs, stuck, results) if n == 1 else play(world, best, games, people=n)
    mid, stuck = statistics.median(crowd[1]), stuck + (crowd[3] if n > 1 else 0)
    ours = sum(w is not None and w <= world.humans for _, w, _ in crowd[4]) / n
    theirs = sum(w is not None and w > world.humans for _, w, _ in crowd[4]) / world.computers
    odds = ours / theirs if theirs else math.inf
    lines.append(f"설계가 정한 {n}명이 모두 잘하면: 사람이 {ours * n / games:.0%} 이김, {f'사람 하나가 컴퓨터 하나보다 {odds:.1f}배 자주 이김' if theirs else '컴퓨터는 한 번도 못 이김'}, 한 판 중앙 {mid:.0f}분")
    if stuck:
        wrong(long, f"{stuck}판이 {LIMIT // 60}분이 지나도 안 끝납니다. 목표를 낮추거나 units.core 를 약하게 하거나 rules.minutes 를 두세요")
    if not low <= mid <= high:
        wrong(long, f"{n}명이 하는 한 판이 {mid:.0f}분입니다 (play.minutes 는 {low:g}~{high:g}분). "
              + ("목표나 지키는 건물의 체력을 올리세요" if mid < low else "목표를 낮추거나 spawn.seconds 를 줄이세요"))
    if not level[0] <= odds <= level[1]:
        wrong("rules.computer", f"{n}명이 잘하면 사람 하나가 컴퓨터 하나보다 {odds:.1f}배 자주 이깁니다. '{aim['level']}' 은 {level[0]:g}~{level[1]:g}배입니다. "
              + ("computer.rush 를 낮추세요" if odds < level[0] else "computer.rush 나 guard 를 올리거나 think 를 줄이세요") + ". play.level 을 바꿔도 됩니다")
    if on["tickets"]:
        pace(results, wrong, lines)
    few = max(10, games * 3 // 10)
    lead = [max(g.half, key=g.half.get) == w for g, w, _ in results if g.half]
    if lead:
        lines.append(f"  절반이 지났을 때 1등이 그대로 이긴 판 {statistics.fmean(lead):.0%} (클수록 앞선 사람이 계속 앞선다)")
    cure = {"늘 가운데": ("units.heroes", "영웅의 damage 를 낮추거나 units.core.hp 를 낮춰 빈집이 위험하게 하세요"),
            "늘 옆집": ("map.ground", "가운데를 안 거치는 옆길을 막거나 컴퓨터를 하나 늘리고, units.core.hp 를 올리세요"),
            "늘 본진": ("units.core", "지키기만 해도 이깁니다. hp 나 armor 를 낮추세요")}
    for name in DULL:
        rate, *_ = play(world, PLANS[name], games if name == DULL[0] else few)
        lines.append(f"  '{name}' 만 되풀이: {rate:.0%}")
        if rate > .85 * wise + (.04 if name == DULL[0] else .1):
            why_ = f"'{name}' 만 되풀이해도 {rate:.0%} 이깁니다 (때를 보면 {wise:.0%})"
            if on["core"]:
                wrong(cure[name][0], f"{why_}. 그 방법에 대가가 없습니다. " + cure[name][1])
            else:                           # 지킬 것이 없는 판은 어디로 갈지가 아니라 무엇을 살지, 누구를 칠지가 고민이다
                lines.append(f"    {why_}. 지킬 것이 없는 판이라 막지는 않는다")
    for name, buy in BUYS.items() if world.menu else ():
        rate, *_ = play(world, {**best, "buy": buy}, games * 6 // 10)
        lines.append(f"  '{name}' 삼: {rate:.0%} (섞어 사면 {wise:.0%})")
        if rate > wise + .2:
            wrong("units.heroes", f"'{name}' 사면 {rate:.0%} 이겨 고를 것이 없습니다 (섞어 사면 {wise:.0%}). 그 영웅을 약하게 하거나 다른 값의 영웅을 세게 하세요")
    ways = grade_ways(world, design, "judge")
    if ways:
        some = max(10, games * 6 // 10)
        flat = iter(spread(world, play_won, [(plan, g) for plan in ways.values() for g in range(some)]))
        rows = {name: [next(flat) for _ in range(some)] for name in ways}
        judge_grades(world, design, rows, [w == me for _, w, me in results], wrong, lines)
    _, minutes, _, stuck, results = play(world, {"go": "random"}, few, solo=False, seed=500)
    judge_full(world, design, results, minutes, stuck, wrong, lines)
    return {"why": why, "lines": lines}


def judge_rivals(world, design, wrong, lines, games) -> None:
    """컴퓨터가 없는 판. 견줄 컴퓨터가 없으므로 모두 잘할 때의 길이와, 한 가지만 되풀이하는 사람이 제 몫(1/사람 수)보다 자주 이기는지를 본다."""
    on, aim, n = world.on, design["play"], design["play"]["people"]
    low, high = aim["minutes"]
    long = "rules.goal" if on["goal"] else "rules.minutes" if on["minutes"] else "units.core"
    some, few, fair = max(10, games * 6 // 10), max(10, games * 3 // 10), 1 / n
    best = PLANS["때를 봄"]
    run = lambda plan, people, count, seed=0: spread(world, play_rivals, [(plan, best, people, seed + g) for g in range(count)])
    rate = lambda got: statistics.fmean(w == me for _, w, me in got)
    if on["minutes"] or not on["core"]:         # 킬만 겨루는 판이면 부수지 못할 방도 털 만하다
        raid = PLANS["때를 보며 방도 털기"]
        if rate(run(raid, n, some)) > fair:
            best = raid
    crowd = run(best, n, games)
    minutes, stuck = [g.now / 60 for g, *_ in crowd], sum(w is None for _, w, _ in crowd)
    mid = statistics.median(minutes)
    lines.append(f"사람 {n}명이 모두 잘하면: 한 판 중앙 {mid:.0f}분, 탈락 평균 {statistics.fmean(len(g.outs) for g, *_ in crowd):.1f}명. 한 사람의 몫은 {fair:.0%}")
    if not low <= mid <= high:
        wrong(long, f"{n}명이 하는 한 판이 {mid:.0f}분입니다 (play.minutes 는 {low:g}~{high:g}분). "
              + ("목표나 지키는 건물의 체력을 올리세요" if mid < low else "목표를 낮추거나 spawn.seconds 를 줄이세요"))
    pair = run(best, 2, few, 300) if n > 2 else crowd
    stuck += sum(w is None for _, w, _ in pair) if n > 2 else 0
    lines.append(f"  두 명만 하면: 한 판 중앙 {statistics.median(g.now for g, *_ in pair) / 60:.0f}분, 가장 긴 판 {max(g.now for g, *_ in pair) / 60:.0f}분")
    if stuck:
        wrong(long, f"{stuck}판이 {LIMIT // 60}분이 지나도 안 끝납니다. 목표를 낮추거나 units.core 를 약하게 하거나 rules.minutes 를 두세요")
    if on["tickets"]:
        pace(crowd, wrong, lines)
    lead = [max(g.half, key=g.half.get) == w for g, w, _ in crowd if g.half]
    if lead:
        lines.append(f"  절반이 지났을 때 1등이 그대로 이긴 판 {statistics.fmean(lead):.0%} (클수록 앞선 사람이 계속 앞선다)")
    for name in DULL:                       # 남은 모두 때를 보며 한다
        got = rate(run(PLANS[name], n, games if name == DULL[0] else few))
        lines.append(f"  한 사람이 '{name}' 만 되풀이: {got:.0%}")
        if got > fair + (.1 if name == DULL[0] else .15):
            if on["core"]:
                wrong("units.core", f"'{name}' 만 되풀이해도 {got:.0%} 이깁니다 (제 몫은 {fair:.0%}). 지키는 건물이나 영웅의 수치를 고쳐 대가가 생기게 하세요")
            else:
                lines.append("    지킬 것이 없는 판이라 막지는 않는다")
    for name, buy in BUYS.items() if world.menu else ():
        got = rate(run({**best, "buy": buy}, n, some))
        lines.append(f"  한 사람이 '{name}' 삼: {got:.0%}")
        if got > fair + .2:
            wrong("units.heroes", f"'{name}' 사면 {got:.0%} 이겨 고를 것이 없습니다 (제 몫은 {fair:.0%}). 그 영웅을 약하게 하거나 다른 값의 영웅을 세게 하세요")
    ways = grade_ways(world, design, "judge")
    if ways:
        judge_grades(world, design, {name: [w == me for _, w, me in run(plan, n, some)] for name, plan in ways.items()},
                     [w == me for _, w, me in crowd], wrong, lines)
    full = crowd if n == world.humans else run(best, world.humans, few, 500)
    judge_full(world, design, full, [g.now / 60 for g, *_ in full], sum(w is None for _, w, _ in full), wrong, lines)


def judge_full(world, design, results, minutes, stuck, wrong, lines) -> None:
    """자리가 다 찼을 때. results 는 (판, 이긴 자리, 첫 사람)."""
    on, (low, high) = world.on, design["play"]["minutes"]
    long = "rules.goal" if on["goal"] else "rules.minutes" if on["minutes"] else "units.core"
    fell = statistics.fmean(len(g.outs) for g, *_ in results)
    mid = statistics.median(minutes)
    lines.append(f"다 찼을 때 ({world.humans + world.computers}자리): 한 판 중앙 {mid:.0f}분, 탈락 평균 {fell:.1f}명, 조합 한 사람 "
                 f"평균 {statistics.fmean(v for g, *_ in results for v in g.made.values()):.1f}번")
    lines.append(f"  유닛이 가장 많을 때 {statistics.median(g.peak for g, *_ in results):.0f}기, 가장 심한 판 "
                 f"{max(g.peak for g, *_ in results)}기 (게임이 받아 주는 것은 {world.room}기까지)")
    if on["stages"]:
        last = {name: len(steps) for name, steps in world.forms.items()}
        stage = lambda g, t: sum(g.kills[t] >= f[0] for f in world.forms[g.line[t]])
        lines.append("  끝났을 때의 단계 (사람마다 평균 / 마지막): " + ", ".join(
            f"{name} {statistics.fmean([stage(g, t) for g, *_ in results for t in g.teams if g.line[t] == name] or [0]):.1f}/{n}" for name, n in last.items()))
        won = [stage(g, w) >= last[g.line[w]] for g, w, _ in results if w]
        if won and statistics.fmean(won) < .4:
            wrong("units.lines", f"이긴 사람도 {statistics.fmean(won):.0%} 만 마지막 단계를 써 봅니다 (40% 이상). 문턱을 낮추거나 목표를 올리세요")
        lines_fair(world, design, results, wrong, lines)
    if statistics.median(g.peak for g, *_ in results) >= world.room:
        wrong("rules.spawn.seconds", "유닛이 너무 쌓여 게임 한도 1700기에 닿습니다. 그러면 영웅과 시민도 안 나옵니다. "
              "seconds 를 올리거나 가운데로 가는 길을 짧게 해 더 자주 싸우게 하세요")
    if stuck or not .5 * low <= mid <= 1.6 * high:
        wrong(long, f"자리가 다 차면 한 판이 {mid:.0f}분이고 {stuck}판은 안 끝납니다 ({.5 * low:.0f}~{1.6 * high:.0f}분, 0판)")
    if on["core"] and not fell:
        wrong("units.core", "지키는 건물이 한 번도 부서지지 않아 지킬 까닭이 없습니다. hp 나 armor 를 낮추세요")
    if on["random"]:
        squads_fair(world, design, wrong, lines)


def judge_teams(world, design, wrong, lines, games) -> None:
    """팀전이 놀이가 되는지. 기준은 뼈대의 judge 와 같고, 혼자 이길 몫만 팀 수에 맞춘다."""
    t, people = world.teams, range(1, world.humans + 1)
    sides, few = len(t.sides), max(10, games // 2)
    at = "options.teams."
    crowds = [[n for n in side if n in people] for side in t.sides]
    # 한 가지만 되풀이해 한 시간이 지나도록 못 끝낸 판은 못 이긴 것으로 친다
    jobs = {name: [({g % world.humans + 1: plan}, g, 3600 if name in TEAM_DULL else LIMIT)
                   for g in range(few if name in TEAM_DULL else games)] for name, plan in TEAM_PLANS.items()}
    ways = grade_ways(world, design, "ally")
    jobs.update({name: [({g % world.humans + 1: plan}, g, 3600) for g in range(few)] for name, plan in ways.items()})
    jobs["빈 판"] = [({}, 900 + g) for g in range(games)]
    for s, crowd in enumerate(crowds, 1):       # 사람이 한 팀에만 몰려 들어온 판
        if len(crowd) > 1:
            jobs[s] = [(dict.fromkeys(crowd, TEAM_PLANS["팀과 맞춤"]), 300 + g) for g in range(few)]
    jobs["다 사람"] = [(dict.fromkeys(range(1, t.seats + 1), TEAM_PLANS["팀과 맞춤"]), 600 + g) for g in range(few)]
    flat = play_teams(world, [job for some in jobs.values() for job in some])
    done, k = {}, 0
    for name, some in jobs.items():
        done[name], k = flat[k:k + len(some)], k + len(some)
    seat = lambda g: g % world.humans + 1
    wins = {name: [won == t.side[seat(g)] for g, (_, won) in enumerate(done[name])] for name in (*TEAM_PLANS, *ways)}
    rate = {name: statistics.fmean(row) for name, row in wins.items()}
    results = [(game, won, seat(g)) for g, (game, won) in enumerate(done["팀과 맞춤"])]
    wise, mid = rate["팀과 맞춤"], statistics.median(g.now for g, *_ in results) / 60
    outs = [(g.now - next(when for r, when in g.outs if r == me)) / 60 for g, _, me in results if not g.on[me]]
    lines.append(f"팀전 {sides}팀, 사람 혼자: 팀과 맞춰 싸우면 {wise:.0%} 이김, 먼저 탈락 {len(outs) / games:.0%}, 한 판 중앙 {mid:.0f}분")
    if outs:
        lines.append(f"  탈락한 뒤 판이 끝날 때까지 중앙 {statistics.median(outs):.1f}분, 가장 긴 판 {max(outs):.0f}분")
    stuck = sum(won is None for name, some in done.items() if name not in (*TEAM_DULL, *ways) for _, won in some)
    if stuck:
        wrong(at + "goal", f"{len(flat)}판 중 {stuck}판이 {LIMIT // 60}분이 지나도 안 끝납니다. goal 이나 hp 를 낮추세요")
    low, high = design["play"]["minutes"]
    if not low <= mid <= high:
        wrong(at + "goal", f"한 판이 {mid:.0f}분입니다 (play.minutes 는 {low:g}~{high:g}분). "
              + ("goal 이나 hp 를 올리세요" if mid < low else "goal 이나 hp 를 낮추거나 rush 를 올리세요"))
    if not wise:                        # 난이도를 혼자 이길 몫으로 정하지 않는다. 팀끼리 기울지 않는지는 아래에서 본다
        wrong(at + "sides", "혼자 들어온 사람은 한 판도 못 이깁니다. 어려워도 되지만 이길 길은 있어야 합니다. follow 를 올려 컴퓨터가 사람을 더 따르게 하세요")
    pace(results, wrong, lines)
    alone = rate["팀을 안 봄"]
    better, worse = (sum(a > b for a, b in zip(wins[x], wins[y])) for x, y in (("팀과 맞춤", "팀을 안 봄"), ("팀을 안 봄", "팀과 맞춤")))
    lines.append(f"  '팀을 안 봄' {alone:.0%}. 같은 판을 팀과 맞춰서 뒤집은 판 {better}, 오히려 진 판 {worse}")
    if not alone or not better:
        wrong(at + "sides", "팀을 안 보면 한 판도 못 이깁니다" if not alone else "팀과 맞춰서 뒤집은 판이 하나도 없어 팀전을 넣은 뜻이 없습니다")
    for name in TEAM_DULL:
        slow = sum(won is None for _, won in done[name])
        lines.append(f"  '{name}' 만 되풀이: {rate[name]:.0%}" + (f" ({few}판 중 {slow}판은 한 시간이 지나도 안 끝남)" if slow else ""))
        if rate[name] > .85 * wise + (.04 if name == TEAM_DULL[0] else .1):
            wrong(at + "sides", f"'{name}' 만 되풀이해도 {rate[name]:.0%} 이깁니다 (팀과 맞추면 {wise:.0%}). 그 방법에 대가가 없습니다. "
                  "follow 를 올려 컴퓨터가 대신 끝내 주지 않게 하거나, hp 나 armor 를 낮추세요")
    if ways:
        judge_grades(world, design, {name: wins[name] for name in ways}, wins["팀과 맞춤"], wrong, lines)
    empty = done["빈 판"]
    share = [sum(won == s for _, won in empty) / games for s in range(1, sides + 1)]
    last = sum(len({g.side[r] for r in g.on if g.on[r]}) == 1 for g, _ in empty)
    lines.append(f"컴퓨터끼리: 팀마다 {', '.join(f'{v:.0%}' for v in share)} 이김, 중앙 {statistics.median(g.now for g, _ in empty) / 60:.0f}분, "
                 f"킬로 끝난 판 {1 - last / games:.0%}, 부서진 벙커 평균 {statistics.fmean(len(g.outs) for g, _ in empty):.1f}개")
    if "uneven" not in t.spec and (not .5 / sides <= min(share) or not max(share) <= 1.5 / sides):
        wrong(at + "sides", f"사람이 없어도 팀마다 이기는 몫이 {', '.join(f'{v:.0%}' for v in share)} 로 기웁니다 "
              f"({.5 / sides:.0%}~{1.5 / sides:.0%}). 팀마다 방이 모인 꼴과 가운데까지 거리가 같게 자리를 나누세요")
    for s, crowd in enumerate(crowds, 1):
        if s in done:
            won = statistics.fmean(w == s for _, w in done[s])
            if not .2 <= won <= .95:            # 판이 적어 우연히 넘을 수 있다. 세 배를 더 돌려 다시 잰다
                done[s] = done[s] + play_teams(world, [(dict.fromkeys(crowd, TEAM_PLANS["팀과 맞춤"]), 300 + few + g) for g in range(3 * few)])
                won = statistics.fmean(w == s for _, w in done[s])
            lines.append(f"  사람 {len(crowd)}명이 모두 {t.names[s - 1]}: {won:.0%} 이김, 중앙 {statistics.median(g.now for g, _ in done[s]) / 60:.0f}분")
            if not .2 <= won <= .95:
                wrong(at + "sides", f"사람이 모두 {t.names[s - 1]} 에 들어가면 {won:.0%} 이깁니다 (20~95%). 승패가 이미 정해져 있습니다")
    full = statistics.median(g.now for g, _ in done["다 사람"]) / 60
    lines.append(f"자리가 다 사람이고 모두 팀과 맞출 때: 중앙 {full:.0f}분")
    if not .5 * low <= full <= 1.6 * high:
        wrong(at + "goal", f"자리가 다 차면 한 판이 {full:.0f}분입니다 ({.5 * low:.0f}~{1.6 * high:.0f}분)")
    peaks = [g.peak for g, _ in empty]
    lines.append(f"  유닛이 가장 많을 때 {statistics.median(peaks):.0f}기, 가장 심한 판 {max(peaks)}기 (게임이 받아 주는 것은 {world.room}기까지)")
    if statistics.median(peaks) >= world.room:
        wrong(at + "seconds", "유닛이 너무 쌓여 게임 한도 1700기에 닿습니다. 그러면 영웅과 시민도 안 나옵니다. seconds 를 올리거나, "
              "hp 나 armor 를 낮춰 밀린 판이 빨리 끝나게 하세요")
    if not sum(len(g.outs) for g, _ in empty):
        wrong(at + "hp", "벙커가 한 번도 부서지지 않아 지킬 까닭이 없습니다. hp 나 armor 를 낮추세요")
    squads_fair(world, design, wrong, lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--design", required=True)
    ap.add_argument("--options", help="선택 항목만 담은 파일")
    ap.add_argument("--games", type=int, default=GAMES)
    ap.add_argument("--plans", help="쉼표로 나눈 방법. 주면 이 방법들의 승률만 낸다: " + ", ".join(PLANS)
                    + ". 팀전이면 " + ", ".join(TEAM_PLANS))
    ap.add_argument("--balance", action="store_true", help="기본 유닛끼리 힘이 비슷해지는 체력과 피해를 찾아 알려 준다")
    args = ap.parse_args()
    import recipe
    design, stats = recipe.with_options(recipe.load_json(args.design), args.options), recipe.unit_stats()
    _, wrong = recipe.check(design, stats)
    if wrong:
        print(recipe.Refused(wrong), end="\n\n")
        if any(kind in ("구도", "유닛", "규칙과 조합") for kind, *_ in wrong):
            raise SystemExit("위의 것을 고친 뒤 다시 돌리세요")
    walks = recipe.sketch(design, stats).walks()
    if math.inf in walks.values():
        raise SystemExit("ground 의 그림에서 방과 가운데가 이어져 있지 않습니다")
    if args.balance:
        for role, (hp, damage, share) in balance(design, stats, walks).items():
            print(f'units.squads.{role}: "hp": {hp}, "damage": {damage}   (킬의 몫 {share:.2f})')
        return
    if not args.plans:
        got = judge(design, stats, walks, args.games)
        print("\n".join(got["lines"]))
        print(recipe.Refused(got["why"]) if got["why"] else "모의 검사를 모두 지났습니다")
        return
    world = World(design, stats, walks)
    for name in args.plans.split(",") if world.teams else ():
        done = play_teams(world, [({g % world.humans + 1: TEAM_PLANS[name.strip()]}, g) for g in range(args.games)])
        rate = statistics.fmean(won == world.teams.side[g % world.humans + 1] for g, (_, won) in enumerate(done))
        print(f"{rate:4.0%}  {name}  중앙 {statistics.median(g.now for g, _ in done) / 60:.0f}분  안 끝남 {sum(won is None for _, won in done)}", flush=True)
    for name in args.plans.split(",") if design["play"]["level"] == RIVALS else ():
        n = design["play"]["people"]
        done = spread(world, play_rivals, [(PLANS[name.strip()], PLANS["때를 봄"], n, g) for g in range(args.games)])
        print(f"{statistics.fmean(w == me for _, w, me in done):4.0%}  {name}  (제 몫 {1 / n:.0%})  중앙 {statistics.median(g.now for g, *_ in done) / 60:.0f}분  "
              f"안 끝남 {sum(w is None for _, w, _ in done)}", flush=True)
    for name in args.plans.split(",") if not world.teams and design["play"]["level"] != RIVALS else ():
        rate, minutes, outs, stuck, results = play(world, PLANS[name.strip()], args.games)
        luck = statistics.fmean(sum(g.luck[me]) / max(1, len(g.luck[me])) for g, _, me in results)
        half = [(g, w) for g, w, _ in results if g.half]
        lead = sum(max(g.half, key=g.half.get) == w for g, w in half)
        print(f"{rate:4.0%}  {name}  탈락 {outs:.0%}  중앙 {statistics.median(minutes):.0f}분  "
              f"뽑기 {luck:.2f}  절반 때 1등이 그대로 이김 {lead}/{len(half)}  안 끝남 {stuck}", flush=True)


if __name__ == "__main__":
    main()
