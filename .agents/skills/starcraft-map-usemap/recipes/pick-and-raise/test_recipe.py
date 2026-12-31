#!/usr/bin/env python3
"""pick-and-raise 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다.

    python3 -m unittest test_recipe -v

예시 설계 두 개로 맵을 만들고, 저장한 맵에서 트리거를 다시 꺼내 작은 해석기로 돌린다. 고르기,
뽑은 유닛 내보내기, 점수를 돈으로 바꾸기, 영웅, 게이트, 승리와 패배가 이어지는지 본다. 전투는
흉내 내지 않는다(그것은 balance.py 가 한다). 적은 시험이 직접 쓰러뜨린다.
"""
import copy
import collections
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import balance
import bw
import optional
import quality
import recipe
from scmap import CliError

EXAMPLES = {n: os.path.join(HERE, "examples", n + ".json") for n in ("one-road", "two-fronts")}


class Game:
    """트리거 해석기. 한 `tick` 이 모든 플레이어의 트리거를 한 번씩 훑는다.

    게임처럼 빈자리, 나가거나 진 사람, 맵에 없는 자리, P9~P12 에 하는 일은 무시하고, 물으면 0 으로 답한다.
    무시한 `Set Deaths` 와 `Create Unit` 은 `lost` 에 남는다.
    """

    def __init__(self, text, places, units, stats, present, design):
        self.places, self.present, self.d = places, sorted(present), design
        self.left, self.lost = set(), []
        self.row = {r["name"]: r for r in stats.values()}
        self.men = {n for n, r in self.row.items() if r["staredit_group"] & 8}
        self.eggs = {stats[str(u)]["name"] for u in bw.EGGS}
        n = design["players"]["humans"]
        self.team, self.foes = design["text"]["forces"][0], list(design["players"]["enemies"])
        if optional.on(design, "trap"):
            self.foes.append(optional.keeper(design))      # 매복을 갖는 자리도 맵에 있는 컴퓨터다
        self.humans = list(range(1, n + 1))
        self.units = [dict(p=p, u=u, x=x, y=y) for p, u, x, y in units if p > n or p in present]
        self.deaths, self.res, self.score, self.sw = {}, {}, {}, set()
        self.jam = False                     # 켜면 사람 쪽 Create Unit 이 자리가 없어 실패한다
        self.said, self.over, self.time = {p: [] for p in range(1, 9)}, {}, 0.0
        self.rules = []
        for block in re.split(r"//-+//", text):
            m = re.search(r"Trigger\((.*?)\)\{\s*Conditions:(.*?)Actions:(.*)\}", block, re.S)
            if m:
                own = [int(n) for n in re.findall(r"Player (\d+)", m.group(1))]
                self.rules.append((own, self._calls(m.group(2)), self._calls(m.group(3)), set()))

    @staticmethod
    def _calls(body):
        out = []
        for line in body.splitlines():
            m = re.match(r"\s*([A-Za-z][\w ()]*?)\((.*)\);\s*$", line)
            if m:
                args = re.findall(r'"((?:[^"\\]|\\.)*)"|([^,\s][^,]*)', m.group(2))
                out.append((m.group(1).strip().lower(), [a or b.strip() for a, b in args]))
        return out

    def who(self, name, me):
        ps = [me] if name == "Current Player" else self.humans if name == self.team else [int(name.split()[-1])]
        return [p for p in ps if p in self.foes or (p in self.present and p not in self.left)]

    def leave(self, p):
        """도중에 나간다. 남은 유닛은 중립이 된다."""
        self.left.add(p)
        for u in self.units:
            if u["p"] == p:
                u["p"] = 12

    def inside(self, u, zone):
        l, t, r, b = self.places[zone]
        return l <= u["x"] <= r and t <= u["y"] <= b

    def count(self, p, unit, how, zone=None):
        """게임처럼 센다: At least 와 Exactly 는 다 만들어진 것만, At most 는 변태 중인 것도(Men 에 알도 든다)."""
        every = how.lower() == "at most"
        ps = p if isinstance(p, list) else [p]
        eggs = [u for u in self.units if every and unit in ("Men", "Any unit") and u["p"] in ps and u["u"] in self.eggs
                and (zone is None or self.inside(u, zone))]
        return sum(every or not u.get("raw") for u in self.find(p, unit, zone) if u not in eggs) + len(eggs)

    def find(self, p, unit="Any unit", zone=None):
        ps = p if isinstance(p, list) else [p]
        return [u for u in self.units if u["p"] in ps
                and (unit == "Any unit" or unit == u["u"] or (unit == "Men" and u["u"] in self.men))
                and (zone is None or self.inside(u, zone))]

    @staticmethod
    def cmp(have, how, n):
        n = int(n)
        return {"at least": have >= n, "at most": have <= n, "exactly": have == n}[how.lower()]

    def test(self, name, a, me):
        if name == "always":
            return True
        if name == "deaths":
            return self.cmp(sum(self.deaths.get((p, a[1]), 0) for p in self.who(a[0], me)), a[2], a[3])
        if name == "bring":
            return self.cmp(self.count(self.who(a[0], me), a[1], a[3], a[2]), a[3], a[4])
        if name == "command":
            return self.cmp(self.count(self.who(a[0], me), a[1], a[2]), a[2], a[3])
        if name == "accumulate":
            return self.cmp(sum(self.res.get((p, a[3]), 0) for p in self.who(a[0], me)), a[1], a[2])
        if name == "score":
            assert a[1] == "Kills"
            return self.cmp(sum(self.score.get(p, 0) for p in self.who(a[0], me)), a[2], a[3])
        if name == "switch":
            return (a[0] in self.sw) == (a[1].lower() == "set")
        if name == "elapsed time":
            return self.cmp(int(self.time / .672), a[0], a[1])
        raise AssertionError(f"모르는 조건 {name}")

    def change(self, box, key, how, n):
        n, old = int(n), box.get(key, 0)
        box[key] = {"set to": n, "add": old + n, "subtract": max(0, old - n)}[how.lower()]

    def act(self, name, a, me):
        mid = lambda z: ((self.places[z][0] + self.places[z][2]) // 2, (self.places[z][1] + self.places[z][3]) // 2)
        if name in ("set deaths", "create unit") and not self.who(a[0], me):
            self.lost.append((name, a))
        if name == "set deaths":
            for p in self.who(a[0], me):
                self.change(self.deaths, (p, a[1]), a[2], a[3])
        elif name == "set score":
            assert a[3] == "Kills"
            for p in self.who(a[0], me):
                self.change(self.score, p, a[1], a[2])
        elif name == "set resources":
            for kind in (("ore", "gas") if a[3] == "ore and gas" else (a[3],)):
                for p in self.who(a[0], me):
                    self.change(self.res, (p, kind), a[1], a[2])
        elif name == "order":
            x, y = mid(a[3])
            for u in self.find(self.who(a[0], me), a[1], a[2]):
                u.update(x=x, y=y)
        elif name == "set switch":
            assert a[1] == "set"
            self.sw.add(a[0])
        elif name == "create unit":
            x, y = mid(a[3])
            self.units += [dict(p=p, u=a[1], x=x, y=y) for p in self.who(a[0], me) for _ in range(int(a[2]))
                           if not (self.jam and p in self.humans)]   # 나올 자리가 없으면 아무것도 안 만든다
        elif name == "move unit":
            x, y = mid(a[4])
            for u in self.find(self.who(a[0], me), a[1], a[3]):
                u.update(x=x, y=y)
        elif name == "move location":
            (x, y), (l, t, r, b) = mid(a[2]), self.places[a[3]]
            found = self.find(self.who(a[0], me), a[1], a[2])
            x, y = (found[0]["x"], found[0]["y"]) if found else (x, y)
            self.places[a[3]] = (x - (r - l) // 2, y - (b - t) // 2, x + (r - l) // 2, y + (b - t) // 2)
        elif name in ("remove unit", "remove unit at location"):
            gone = self.find(self.who(a[0], me), a[1], *a[3:])[:int(a[2]) if len(a) > 2 and a[2].lower() != "all" else None]
            self.units = [u for u in self.units if not any(u is g for g in gone)]
        elif name == "display text message":
            self.said[me].append(a[-1])
        elif name in ("victory", "defeat"):
            self.over[me] = name
        elif name in ("modify unit hit points", "modify unit shield points"):
            assert a[3].lower() in ("0", "all"), "모두에게 듣는 것만 흉내 낸다"
            for u in self.find(self.who(a[0], me), a[1], a[4]):
                u["hp" if "hit" in name else "shield"] = int(a[2])
        elif name not in ("wait", "preserve trigger", "center view", "minimap ping", "play wav", "set mission objectives",
                          "set alliance status", "run ai script", "leader board points"):
            raise AssertionError(f"모르는 동작 {name}")

    def tick(self, n=1):
        for _ in range(n):
            self.time += .084
            for me in [*self.present, *self.foes]:
                if me in self.over or me in self.left:
                    continue
                for own, conds, acts, spent in self.rules:
                    if me in own and me not in spent and all(self.test(c, a, me) for c, a in conds):
                        for c, a in acts:
                            self.act(c, a, me)
                        if ("preserve trigger", []) not in acts:
                            spent.add(me)
            for p, how in self.over.items():         # 진 사람은 그 박자가 끝나면 나간 것이다
                if how == "defeat" and p not in self.left:
                    self.leave(p)

    def kill(self, units, by=None):
        for u in units:
            self.change(self.deaths, (u["p"], u["u"]), "add", 1)
            if by:
                self.change(self.score, by, "add", self.row[u["u"]]["destroy_score"])
        self.units = [u for u in self.units if not any(u is g for g in units)]


class Built:
    def __init__(self, design, check=False, **kw):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "map.scx")
        self.design = recipe.prepare(design, S, **kw)
        got = recipe.build(self.path, self.design, S, quiet=True, check=check)
        self.cli, self.board, self.items, self.boxes = got["cli"], got["board"], got["board"].items, got["zones"]
        # 되읽은 트리거는 이 유닛들만 유닛 표와 다른 이름으로 적는다.
        self.text = self.cli.trigger_text().replace("Edmund Duke (Siege Tank)", "Edmund Duke (Tank Mode)") \
            .replace("Norad II (Crashed Battlecruiser)", "Norad II (Crashed)") \
            .replace('"Cocoon"', '"Mutalisk Cocoon"').replace('"Zerg Lurker Egg"', '"Lurker Egg"')
        self.zones = {}
        for line in self.cli.run("location", "list", self.path).splitlines():
            m = re.match(r"\s*\d+\s+\((-?\d+), (-?\d+)\) - \((-?\d+), (-?\d+)\)\s+\S+\s+(.+)$", line)
            if m:
                self.zones[re.sub(r"^\(.*?\)\s*", "", m.group(5)).strip()] = tuple(map(int, m.groups()[:4]))
        self.names = recipe.zone_names(self.design)

    def unit(self, role):
        return S[str(balance.roles(self.design)[role]["unit"])]["name"]

    def game(self, present=(1,)):
        units = [(i[1], S[str(i[0])]["name"], i[2], i[3]) for i in self.items if i[0] != 214]
        return Game(self.text, dict(self.zones), units, S, list(present), self.design)

    def put(self, g, units, zone):
        l, t, r, b = g.places[self.names[zone]]
        for u in units:
            u.update(x=(l + r) // 2, y=(t + b) // 2)

    def pick(self, g, p, k):
        self.put(g, g.find(p, S[str(self.design["walker"])]["name"]), "pick:" + k)
        g.tick(2)

    def buy(self, g, p, k, n=1):
        """생산 건물에서 유닛이 나온 것처럼 건물 방에 놓는다."""
        g.units += [dict(p=p, u=self.unit(k), x=0, y=0) for _ in range(n)]
        self.put(g, g.units[-n:], "yard")
        g.tick(2)

    def chk(self):
        raw = os.path.join(self.dir.name, "x.chk")
        self.cli.run("chk", self.path, raw)
        with open(raw, "rb") as f:
            return {bytes(n): bytes(b) for n, b in recipe.chk_read(f.read())}

    def strings(self):
        box, out = self.chk(), []
        for key in (b"STRx", b"STR "):
            out += [t.decode("utf-8", "replace") for t in box.get(key, b"").split(b"\0")]
        return out


def load(name):
    return recipe.read_json(EXAMPLES[name])


def setUpModule():
    global S, MAPS
    S = recipe.load_stats()
    MAPS = {n: Built(p) for n, p in EXAMPLES.items()}


def tearDownModule():
    for m in MAPS.values():
        m.dir.cleanup()


def sweep(m, g, team, skip=()):
    """구역을 갈 수 있는 차례대로 깨고 끝까지 간다. 함정 건물은 안 건드린다."""
    done, trap = list(skip), m.unit("trap") if optional.on(m.design, "trap") else None
    while len(done) < len(m.design["zones"]):
        spot = balance.frontier(m.design, done)[0]
        g.kill([u for p in m.design["players"]["enemies"] for u in g.find(p, zone=m.names[spot]) if u["u"] != trap], team[0])
        g.tick(3)
        done.append(spot)
    g.kill([u for p in m.design["players"]["enemies"] for u in g.find(p)])
    g.tick(3)


class Flow(unittest.TestCase):
    """원본의 핵심이 저장한 맵에서 그대로 도는가."""

    def each(self):
        for n, m in MAPS.items():
            with self.subTest(n):
                yield m

    def test_pick_one_unit_and_start(self):
        for m in self.each():
            for k in m.design["places"]["picks"]:
                g = m.game()
                g.tick(30)
                self.assertEqual(g.res[1, "ore"], m.design["start"]["ore"])
                m.pick(g, 1, k)
                self.assertEqual(len(g.find(1, m.unit(k), m.names["home"])), m.design["roster"][k]["pick"])
                self.assertFalse(g.find(1, S[str(m.design["walker"])]["name"]))
                g.tick(100)
                self.assertEqual(g.over, {})

    def test_any_unit_can_be_made_and_walks_out(self):
        """처음 고른 것과 상관없이 섞어 뽑고, 뽑은 유닛은 본진에 나온다. 건물과 오버로드는 남는다."""
        for m in self.each():
            g = m.game()
            m.pick(g, 1, next(iter(m.design["places"]["picks"])))
            stay = len(g.find(1, zone=m.names["yard"]))
            for k in m.design["roster"]:
                have = len(g.find(1, m.unit(k), m.names["home"]))
                m.buy(g, 1, k)
                self.assertEqual(len(g.find(1, m.unit(k), m.names["home"])), have + 1, k)
            self.assertEqual(len(g.find(1, zone=m.names["yard"])), stay)

    def test_score_becomes_ore_only_at_home(self):
        for m in self.each():
            g, x = m.game(), m.design["exchange"]
            m.pick(g, 1, next(iter(m.design["places"]["picks"])))
            mine = g.find(1, "Men", m.names["home"])
            m.put(g, mine, "hall")
            g.score[1], before = x["score"] * 137 + 7, g.res[1, "ore"]
            g.tick(20)
            self.assertEqual(g.res[1, "ore"], before)
            m.put(g, mine, "home")
            g.tick(60)
            self.assertEqual(g.res[1, "ore"], before + x["ore"] * 137)
            self.assertEqual(g.score[1], 7)

    def test_hero_pad(self):
        """돈이 되면 그 유닛 하나가 영웅이 되고, 영웅은 한 번에 하나뿐이다."""
        for m in self.each():
            for k, h in m.design["heroes"].items():
                g, base = m.game(), h["from"]
                m.pick(g, 1, next(iter(m.design["places"]["picks"])))
                g.kill(g.find(1, "Men", m.names["home"]))
                m.buy(g, 1, base, 3)
                g.res[1, "ore"] = h["price"] - 1
                m.put(g, g.find(1, m.unit(base)), "hero")
                g.tick(40)
                self.assertFalse(g.find(1, m.unit("hero." + k)), "돈이 모자라면 안 된다")
                g.res[1, "ore"] = h["price"] * 3
                g.tick(200)
                self.assertEqual(len(g.find(1, m.unit("hero." + k))), 1, k)
                self.assertEqual(len(g.find(1, m.unit(base))), 2)
                self.assertEqual(g.res[1, "ore"], h["price"] * 2)

    def test_gate_sends_foes_until_broken(self):
        for m in self.each():
            z = m.design["zones"][0]
            g, f = m.game(), z["enemy"]
            m.pick(g, 1, next(iter(m.design["places"]["picks"])))
            g.tick(200)
            count = lambda: len(g.find(f))
            still = count()
            g.tick(300)
            self.assertEqual(count(), still, "아무도 없으면 적이 안 나온다")
            mine = g.find(1, "Men")
            m.put(g, mine, z["spot"])
            g.tick(round(z["every"] * recipe.BEATS * 2.2))
            self.assertEqual(count() - still, 2 * sum(z["wave"].values()))
            self.assertTrue(all(g.inside(u, m.names["home"]) for u in g.find(f)[-1:]), "나온 적은 본진으로 간다")
            gate = S[str(m.design["gates"][z["gate"]]["unit"])]["name"]
            g.score[1] = 0
            g.kill(g.find(f, gate, m.names[z["spot"]]))
            g.tick(2)
            self.assertEqual(g.score.get(1, 0), z["reward"])
            still = count()
            g.tick(400)
            self.assertEqual(count(), still, "게이트를 부수면 멈춘다")

    def test_waves_stop_at_the_limit(self):
        for m in self.each():
            z = m.design["zones"][0]
            g, f = m.game(), z["enemy"]
            m.pick(g, 1, next(iter(m.design["places"]["picks"])))
            m.put(g, g.find(1, "Men"), z["spot"])
            zone = m.names[z["spot"]]
            for _ in range(60):
                g.tick(round(z["every"] * recipe.BEATS) + 2)
                m.put(g, g.find(f, "Men", m.names["home"]), z["spot"])
            most = z["limit"] + sum(z["guards"].values()) + sum(z["wave"].values())
            self.assertLessEqual(len(g.find(f, "Men", zone)), most)

    def test_start_to_victory(self):
        for m in self.each():
            full = m.design["players"]["humans"]
            for team in ([1], [2, full], list(range(1, full + 1))):
                g = m.game(team)
                g.tick(130)
                for p, k in zip(team, [*m.design["places"]["picks"]] * 2):
                    m.pick(g, p, k)
                sweep(m, g, team)
                self.assertEqual(g.over, {p: "victory" for p in team})

    def test_bigger_team_meets_bigger_waves(self):
        for m in self.each():
            z, full = m.design["zones"][0], m.design["players"]["humans"]
            for n in range(1, full + 1):
                g = m.game(range(1, n + 1))
                m.pick(g, 1, next(iter(m.design["places"]["picks"])))
                g.tick(5)
                before = len(g.find(z["enemy"]))
                m.put(g, g.find(1, "Men"), z["spot"])
                g.tick(round(z["every"] * recipe.BEATS))
                self.assertEqual(len(g.find(z["enemy"])) - before, sum(balance.wave(m.design, z, n).values()), n)

    def test_any_seats_play_to_the_end(self):
        """혼자 아무 자리에나 앉아도, P1 이나 가운데가 비어도 고르기, 물결, 영웅, 승리와 패배가 된다."""
        for m in self.each():
            full, z = m.design["players"]["humans"], m.design["zones"][0]
            for team in ([1], [2], [3], [full], [2, 4], [1, full], list(range(2, full + 1))):
                with self.subTest(team=team):
                    g, picks = m.game(team), [*m.design["places"]["picks"]] * 2
                    g.tick(130)
                    for p, k in zip(team, picks):
                        m.pick(g, p, k)
                        self.assertEqual(len(g.find(p, m.unit(k), m.names["home"])), m.design["roster"][k]["pick"])
                    me, before = team[0], len(g.find(z["enemy"]))
                    m.put(g, g.find(me, "Men", m.names["home"]), z["spot"])
                    g.tick(round(z["every"] * recipe.BEATS))
                    self.assertEqual(len(g.find(z["enemy"])) - before, sum(balance.wave(m.design, z, len(team)).values()))
                    k, h = next(iter(m.design["heroes"].items()))
                    m.buy(g, me, h["from"])
                    g.res[me, "ore"] = h["price"]
                    m.put(g, g.find(me, m.unit(h["from"]))[:1], "hero")
                    g.tick(60)
                    self.assertEqual(len(g.find(me, m.unit("hero." + k))), 1)
                    sweep(m, g, team)
                    self.assertEqual(g.over, {p: "victory" for p in team})
                    self.assertEqual(g.lost, [], "게임이 무시하는 자리에 적는 값이 없다")
                    g = m.game(team)
                    g.tick(130)
                    g.kill([u for p in team for u in g.find(p, "Men") if u["u"] == S[str(m.design["walker"])]["name"]])
                    g.tick(120)
                    self.assertEqual(g.over, {p: "defeat" for p in team})

    def test_leaving_does_not_break_the_rest(self):
        """도중에 나가면 물결이 남은 사람 수에 맞게 줄고, 남은 사람은 끝까지 하거나 진다."""
        for m in self.each():
            z, full = m.design["zones"][0], m.design["players"]["humans"]
            keys = [*m.design["places"]["picks"]] * 2
            for gone, stay in (([1], [2]), ([2], [1, 3]), ([1, 2], [full])):
                for picked in (True, False):
                    with self.subTest(gone=gone, stay=stay, picked=picked):
                        g = m.game([*gone, *stay])
                        g.tick(130)
                        for p, k in zip([*(gone if picked else []), *stay], keys):
                            m.pick(g, p, k)
                        m.put(g, g.find(stay[0], "Men", m.names["home"]), z["spot"])
                        g.tick(round(z["every"] * recipe.BEATS))
                        for p in gone:
                            g.leave(p)
                        g.tick(2)
                        before = len(g.find(z["enemy"]))
                        g.tick(round(z["every"] * recipe.BEATS))
                        self.assertEqual(len(g.find(z["enemy"])) - before, sum(balance.wave(m.design, z, len(stay)).values()))
                        g.res[stay[0], "ore"] = 5000
                        m.put(g, g.find(stay[0], "Men", m.names[z["spot"]]), f"trade:{gone[0]}")
                        g.tick(60)
                        self.assertEqual(g.res[stay[0], "ore"], 5000, "나간 사람에게 돈이 새지 않는다")
                        self.assertEqual(g.over, {})
                        if picked:
                            sweep(m, g, stay)
                        else:
                            g.kill([u for p in stay for u in g.find(p, "Men", m.names["all"]) if u["y"] and u["u"] in
                                    {S[str(v)]["name"] for v in recipe.living(m.design)}])
                            g.tick(120)
                        self.assertEqual(g.over, {p: "victory" if picked else "defeat" for p in stay})
                        self.assertEqual(g.lost, [])

    def test_the_game_ignores_empty_seats(self):
        """해석기가 빈자리, 나간 사람, P12 를 게임처럼 무시하는지 본다."""
        m = MAPS["one-road"]
        g = m.game([2, 3])
        g.leave(3)
        for who in ("Player 1", "Player 3", "Player 6", "Player 12"):
            g.act("set deaths", [who, "Scantid (Desert)", "Set To", "5"], 7)
            g.act("create unit", [who, "Terran Marine", "2", m.names["home"]], 7)
            self.assertTrue(g.test("deaths", [who, "Scantid (Desert)", "Exactly", "0"], 7))
            self.assertTrue(g.test("command", [who, "Any unit", "Exactly", "0"], 7))
        self.assertEqual((len(g.lost), g.find([1, 3, 6, 12], "Terran Marine")), (8, []))

    def test_defeat_only_when_every_unit_is_gone(self):
        for m in self.each():
            g = m.game([1, 3])
            keys = list(m.design["places"]["picks"])
            m.pick(g, 1, keys[0])
            g.tick(200)
            self.assertEqual(g.over, {}, "아직 안 고른 사람이 있으면 지지 않는다")
            m.pick(g, 3, keys[1])
            g.kill(g.find(1, "Men", m.names["home"]))
            g.tick(200)
            self.assertEqual(g.over, {}, "한 사람이 남아 있으면 지지 않는다")
            g.kill(g.find(3, "Men", m.names["home"]))
            g.tick(40)
            self.assertEqual(g.over, {}, "바로 끝내지 않고 잠깐 기다린다")
            g.tick(60)
            self.assertEqual(g.over, {1: "defeat", 3: "defeat"})

    def test_changing_units_are_alive(self):
        """남은 유닛이 모두 알이나 고치여도 지지 않는다. 뽑는 유닛을 바꿔도 같다."""
        swapped = Built(EXAMPLES["one-road"], units=["guard=Zerg Devourer=디바우러"])
        with swapped.dir:
            for m in (MAPS["one-road"], swapped):
                for egg in bw.EGGS:
                    g = m.game()
                    m.pick(g, 1, "muta")
                    g.tick(130)
                    for u in g.find(1, "Men", m.names["home"]):
                        u.update(u=S[str(egg)]["name"], raw=True)
                    g.tick(400)
                    self.assertEqual(g.over, {}, egg)
                    for u in g.units:
                        if u.pop("raw", None):
                            u["u"] = m.unit("guard")
                    g.tick(200)
                    self.assertEqual(g.over, {}, "깨어난 뒤에도 산 것이다")
                    g.kill(g.find(1, m.unit("guard")))
                    g.tick(120)
                    self.assertEqual(g.over, {1: "defeat"})

    def test_hero_pad_starts_over_after_changing(self):
        """비콘 위에서 변태하면 깨어난 뒤에 다시 기다린다. 안내 없이 돈이 나가면 안 된다."""
        d = load("one-road")
        d["heroes"]["guard"]["from"] = "guard"
        m = Built(d)
        self.addCleanup(m.dir.cleanup)
        g = m.game()
        m.pick(g, 1, "muta")
        mine = g.find(1, m.unit("muta"))
        g.res[1, "ore"] = 0
        m.put(g, mine, "hero")
        g.tick(60)
        for u in mine:
            u.update(u=S["59"]["name"], raw=True)
        g.res[1, "ore"] = 9999
        g.tick(60)
        for u in mine:
            u.update(u=m.unit("guard"), raw=False)
        g.tick(recipe.BEATS)
        self.assertEqual(g.res[1, "ore"], 9999)
        g.tick(2 * recipe.BEATS)
        self.assertEqual(len(g.find(1, m.unit("hero.guard"))), 1)

    def test_beacons_are_seen_from_the_start(self):
        """검게 가려진 맵에서도 고르는 비콘과 본진 비콘이 어느 자리에서나 처음부터 보인다."""
        for m in self.each():
            pads = [m.names[z] for z in m.names if z.startswith(("pick:", "trade:")) or z in ("hero", "exit")]
            for p in range(1, m.design["players"]["humans"] + 1):
                eyes = [(i[2], i[3]) for i in m.items if i[0] == recipe.REVEALER and i[1] == p]
                for z in pads:
                    l, t, r, b = m.zones[z]
                    far = min(math.dist(e, ((l + r) / 2, (t + b) / 2)) for e in eyes) / 32
                    self.assertLessEqual(far, S[str(recipe.REVEALER)]["sight"], (p, z))
            self.assertFalse(S[str(recipe.REVEALER)]["staredit_group"] & 8, "유닛(Men)으로 세면 안 된다")

    def test_sending_ore(self):
        for m in self.each():
            g, give = m.game([1, 2]), m.design["rules"]["trade"]
            for p in (1, 2):
                m.pick(g, p, next(iter(m.design["places"]["picks"])))
            g.res[1, "ore"], g.res[2, "ore"] = give * 2 + 10, 0
            m.put(g, g.find(1, "Men", m.names["home"]), "trade:2")
            g.tick(300)
            self.assertEqual((g.res[1, "ore"], g.res[2, "ore"]), (10, give * 2))
            g.res[1, "ore"] = give * 5
            m.put(g, g.find(1, "Men", m.names["home"]), "trade:3")
            g.tick(100)
            self.assertEqual(g.res[1, "ore"], give * 5, "없는 사람에게는 안 보낸다")


class Saved(unittest.TestCase):
    def test_roundtrip_and_verify(self):
        tool = os.path.join(recipe._repo_root(), "tools", "mapgen", "verify_map.py")
        for n, m in MAPS.items():
            with self.subTest(n):
                self.assertTrue(m.cli.roundtrip())
                got = subprocess.run([sys.executable, tool, m.path], capture_output=True, text=True)
                self.assertEqual(got.returncode, 0, got.stdout[-1500:])

    def test_numbers_and_buttons_are_in_the_map(self):
        for n, m in MAPS.items():
            box = m.chk()
            u16 = lambda b, at: int.from_bytes(b[at:at + 2], "little")
            ux = box[b"UNIx"]
            for role, s in balance.roles(m.design).items():
                with self.subTest(n, role=role):
                    u = s["unit"]
                    self.assertEqual(ux[u], 0)
                    self.assertEqual(int.from_bytes(ux[228 + u * 4:232 + u * 4], "little"), s["hp"] * 256)
                    self.assertEqual((u16(ux, 1140 + u * 2), ux[1596 + u]), (s["shields"], s["armor"]))
                    self.assertEqual(u16(ux, 2280 + u * 2), s.get("price", 0))
                    for air in (False, True):
                        g = balance.gun(S, u, air)
                        if g and s["damage"]:
                            self.assertEqual(u16(ux, 3648 + g["id"] * 2), balance.damage(S, s, air)[0])
            open_ = recipe.openings(m.design, S)
            self.assertEqual({u for u in range(228) if box[b"PUNI"][2736 + u]}, open_["units"])
            self.assertEqual({i for i in range(61) if box[b"PUPx"][1464 + i]}, set(open_["fight"]) | open_["extra"])
            tech = box[b"PTEx"]
            self.assertEqual({t for t in range(44) if tech[1056 + t]}, open_["learn"] | open_["free"])
            self.assertEqual({t for t in range(44) if tech[1100 + t]}, open_["free"])

    def test_given_names_show_in_the_game(self):
        """기본값이 켜진 유닛은 게임이 이름까지 건너뛴다. 이름을 적은 유닛은 모두 꺼져 있고 능력치가 있어야 한다."""
        for n, m in MAPS.items():
            box = m.chk()
            ux = box[b"UNIx"]
            num = lambda at, size=2: int.from_bytes(ux[at:at + size], "little")
            named = {u for u in range(228) if num(228 * 14 + u * 2)}
            plain = {m.design["walker"], *m.design["markers"].values()}
            self.assertLessEqual(plain | {s["unit"] for s in balance.roles(m.design).values()}, named)
            self.assertEqual({u for u in named if ux[u]}, set(), n)
            for u in plain:
                r = S[str(u)]
                self.assertEqual([num(228 + u * 4, 4), num(1140 + u * 2), ux[1596 + u], *(num(1824 + 456 * i + u * 2) for i in range(3))],
                                 [r["hp"] * 256, r["shields"], r["armor"], r["build_time"], r["minerals"], r["gas"]], r["name"])
                for g, d in ((r["ground_weapon"], r["ground_damage"]), (r["air_weapon"], r["air_damage"])):
                    if g < 130:
                        self.assertEqual(num(3648 + g * 2), d, r["name"])

    def test_heroes_keep_their_own_skills(self):
        """영웅이 원래 쓰는 기술은 연구된 채로 열려 있다. 영웅을 바꿔도 따라온다."""
        d = recipe.prepare(load("one-road"), S, units=[
            "hero.hydra=Infested Kerrigan (Infested Terran)=케리건", "hero.ling=Infested Duran=감염된 듀란"])
        got = recipe.openings(d, S)
        want = {t for t, us in bw.TECH_FREE.items() if {51, 104} & set(us)}
        self.assertLessEqual({1, 10, 16, 17, 19}, want)
        self.assertLessEqual(want, got["free"])
        self.assertIn(52, got["extra"], "토라스크는 울트라 방어 업을 받는다")
        self.assertIn(17, bw.openings({120, 113}, {2}, {19}, S, lambda u: set())["extra"], "레이너 벌처는 속업을 받는다")
        self.assertIn(3, bw.openings({113}, {3}, {19}, S, lambda u: set())["free"], "레이너 벌처는 마인을 쓴다")

    def test_same_design_makes_the_same_map(self):
        """CLI 는 타일 변형을 매번 다르게 뽑는다. 레시피가 씨앗으로 다시 정해야 한다."""
        again = Built(EXAMPLES["one-road"])
        with again.dir:
            self.assertEqual(MAPS["one-road"].chk(), again.chk())

    def test_no_eud(self):
        for m in MAPS.values():
            self.assertNotRegex(m.text, r"(?i)\bcustom\(|memory\(")

    def test_two_examples_do_not_overlap(self):
        a, b = MAPS.values()
        self.assertFalse({i[:4] for i in a.items} & {i[:4] for i in b.items})
        self.assertFalse(set(a.zones.values()) & set(b.zones.values()) - {(0, 0, 0, 0)})
        han = lambda m: {t for t in m.strings() if len(re.findall("[가-힣]", t)) > 6}
        self.assertEqual(han(a) & han(b), set())


class Words(unittest.TestCase):
    def test_all_words_come_from_the_design(self):
        """설계의 모든 글에 표시를 붙이면, 맵에 표시 없는 한글이 하나도 없어야 한다."""
        def mark(v):
            if isinstance(v, dict):
                return {k: mark(x) for k, x in v.items()}
            return [mark(x) for x in v] if isinstance(v, list) else "※" + v
        d = load("one-road")
        d["text"] = mark(d["text"])
        d["text"]["forces"] = ["※가", "※나"]
        m = Built(d, units=["marine=Terran Ghost=※고스트"])
        with m.dir:
            self.assertEqual([t for t in m.strings() if re.search("[가-힣]", t) and "※" not in t], [])
            self.assertNotIn('"Terran Marine"', m.text)
            self.assertNotIn(0, [i[0] for i in m.items])
            g = m.game()
            g.tick(130)
            m.pick(g, 1, "ling")
            sweep(m, g, [1])
            self.assertEqual(g.over, {1: "victory"})

    def test_goal_has_color_in_the_game_only(self):
        """임무 목표는 제목, 승리, 패배가 색으로 갈리고 브리핑에는 색이 없다. 색이 없는 설계는 거절한다."""
        for n, m in MAPS.items():
            raw = os.path.join(m.dir.name, "x.brf")
            goal = re.findall(r'Set Mission Objectives\("(.*?)"\);', m.text)
            self.assertTrue(goal and all({"\\x03", "\\x07", "\\x06"} <= set(re.findall(r"\\x0\d", t)) for t in goal), n)
            m.cli.run("briefing", "show", m.path, raw, "--install", os.environ["SC_INSTALL"])
            with open(raw, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), r"\\x0[3-7]")
        for why, change in (("이기는 조건을 초록", lambda t: t.update(objectives=t["objectives"].replace("<7>", ""))),
                            ("지는 조건을 빨강", lambda t: t.update(objectives=t["objectives"].replace("<6>", "<2>"))),
                            ("<2> <3> <4> <6> <7> 뿐", lambda t: t["messages"].update(sweep=["<11>끝까지 가세요"]))):
            d = load("one-road")
            change(d["text"])
            self.assertRegex("\n".join(quality.design_faults(recipe.prepare(d, S), S)), why)

    def test_josa(self):
        self.assertEqual(recipe.fill("{a|을} {b|을} {a|은}", a="검객단", b="질풍대"), "검객단을 질풍대를 검객단은")


class Refused(unittest.TestCase):
    """망친 설계는 까닭과 함께 거절한다."""

    def bad(self, why, change, name="one-road", play=False):
        d = load(name)
        change(d)
        with self.assertRaisesRegex(CliError, why):
            d = recipe.prepare(d, S)
            faults = quality.design_faults(d, S) or (quality.play_faults(d, S) if play else [])
            if faults:
                raise CliError("\n".join(faults))

    def test_no_design_no_map(self):
        with tempfile.TemporaryDirectory() as box:
            out = os.path.join(box, "a.scx")
            got = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), out], capture_output=True, text=True)
            self.assertEqual(got.returncode, 2)
            self.assertIn("설계 파일이 필요합니다", got.stderr)
            self.assertEqual(os.listdir(box), [])

    def test_missing_parts_of_the_game(self):
        self.bad("빠진 칸", lambda d: d.pop("heroes"))
        self.bad("게이트가 있어야", lambda d: d["zones"][0].update(gate="없음"))
        self.bad("wave 가 비었", lambda d: d["zones"][3].update(wave={}))
        self.bad("구역이 3곳", lambda d: d.update(zones=d["zones"][:3]))
        self.bad("고를 유닛이 2가지", lambda d: [d["roster"][k].pop("pick") for k in ("ling", "hydra")])
        self.bad("dilemmas", lambda d: d.update(dilemmas=[]))
        self.bad("종족이 우리와 같", lambda d: d["players"].update(enemy_races=["zerg", "terran"]))

    def test_broken_ground(self):
        roads = lambda d: d["terrain"]["roads"]
        self.bad("가는 길이 없습니다", lambda d: roads(d).pop(4))
        self.bad("막힌 방이어야", lambda d: roads(d).append({"between": ["yard", "home"], "half": 3.5, "points": [[16, 13], [16, 43]]}))
        self.bad("6.5타일은 떼어야", lambda d: d["terrain"]["clearings"]["camp6"].update(y=59, r=14))
        self.bad("half 는", lambda d: roads(d)[0].update(half=1))
        self.bad("맵 밖", lambda d: d["terrain"]["clearings"]["fort"].update(x=118))
        self.bad("빽빽", lambda d: d["terrain"]["clearings"]["fort"].update(r=7))

    def test_units_that_do_not_work(self):
        self.bad("뽑을 수 없습니다", lambda d: d.update(yard=[y for y in d["yard"] if "Den" not in y["unit"]]))
        self.bad("같은 유닛", lambda d: d["enemies"]["bat"].update(unit="Terran Marine"))
        self.bad("하늘을 못 때립니다", lambda d: d["zones"][0].update(wave={"bat": 3}))
        self.bad("공격업이 소용없", lambda d: d["roster"]["ling"].update(bonus=0))
        self.bad("늘 안 보여서", lambda d: d["roster"].update(dark={"unit": "Protoss Dark Templar", "hp": 100, "armor": 1,
                                                               "damage": 40, "bonus": 3, "price": 500}), "two-fronts")
        self.bad("떠다닙니다", lambda d: d["yard"].append({"unit": "Terran Barracks", "dx": 40, "dy": 0}))
        self.bad("파일런에서 멀어", lambda d: d.update(yard=[y for y in d["yard"] if y["unit"] != "Protoss Pylon" or y["dx"] == 0]),
                 "two-fronts")
        self.bad("인구가 모자", lambda d: d["yard"].pop())

    def test_bad_words(self):
        self.bad("text.messages.farm 가 없", lambda d: d["text"]["messages"].pop("farm"))
        self.bad("빈 글", lambda d: d["text"]["messages"].update(sweep=[" "]))
        self.bad("못 쓰는 값", lambda d: d["text"]["messages"].update(sweep=["{boss} 남음"]))
        self.bad("조사를 둘 다", lambda d: d["text"]["messages"].update(sweep=["게이트을(를) 부쉈습니다"]))
        self.bad("너무 깁니다", lambda d: d["text"]["messages"].update(sweep=["아주 길게 쓴 글입니다 " * 9]))

    def test_copying_an_example(self):
        self.bad("예시 one-road.json 와 같습니다", lambda d: d.update(concept="이름만 바꾼 설계"))

    def test_too_easy_too_hard(self):
        def easy(d):
            for s in d["enemies"].values():
                s["hp"], s["damage"] = 20, 1
            for g in d["gates"].values():
                g["hp"] = 200

        def hard(d):
            for s in d["enemies"].values():
                s["hp"], s["damage"] = min(9999, s["hp"] * 6), s.get("damage", 0) * 6
        self.bad("분이면 깹니다", easy, play=True)
        self.bad("에서 막힙니다", hard, play=True)

    def test_useless_unit(self):
        self.bad("roster.guard 는", lambda d: d["roster"]["guard"].update(price=9000, damage=20), play=True)

    def test_refusal_leaves_the_old_map_alone(self):
        with tempfile.TemporaryDirectory() as box:
            path = os.path.join(box, "map.scx")
            with open(path, "wb") as f:
                f.write(b"old")
            d = load("one-road")
            d["zones"] = d["zones"][:3]
            with self.assertRaisesRegex(CliError, "기준에 못 미쳐"):
                recipe.build(path, recipe.prepare(d, S), S, quiet=True)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"old")
            self.assertEqual(os.listdir(box), ["map.scx"])

    def test_extra_mistakes_are_named(self):
        for extra, why in (({"wrong": 1}, "쓸 수 없는 칸"), ({"design": {"zones": [{"enemy": 7}]}}, "spot 가 있어야"),
                           ({"triggers": ['Trigger("Player 1"){{{zone:nowhere}}}']}, "모르는 말"),
                           ({"triggers": ["아무 글"]}, "꼴로 적어")):
            with self.subTest(why), self.assertRaisesRegex(CliError, why):
                d = recipe.prepare(load("one-road"), S, extras=[extra])
                d["_raw"] = {k: S[str(s["unit"])]["name"] for k, s in d["roster"].items()}
                recipe.extra_triggers(d, S)


class Play(unittest.TestCase):
    def test_examples_pass_and_one_trick_loses(self):
        for n in EXAMPLES:
            with self.subTest(n):
                d = recipe.prepare(load(n), S)
                self.assertEqual(quality.design_faults(d, S) + quality.play_faults(d, S), [])


class Extra(unittest.TestCase):
    """골격 위에 더 얹기. 더한 것이 돌아가고, 원래 진행은 그대로여야 한다."""

    def test_examples_on_top(self):
        here = os.path.join(HERE, "examples", "extras")
        m = Built(EXAMPLES["one-road"], check=True, trigger_files=[os.path.join(here, "gate-gift.txt")], extras=[
            os.path.join(here, "side-camp.json"), os.path.join(here, "queen.json"),
            {"locations": {"보물 자리": {"at": "side", "size": [3, 3]}},
             "units": [{"unit": "Uraj Crystal", "at": "home", "dx": 4, "dy": -3}]}])
        with m.dir:
            self.assertIn("보물 자리", m.zones)
            g = m.game()
            g.tick(130)
            m.pick(g, 1, "muta")
            m.buy(g, 1, "queen")
            self.assertEqual(len(g.find(1, "Zerg Queen", m.names["home"])), 1)
            for spot in ("camp1", "camp2"):
                self.assertFalse(g.find(1, m.unit("hydra")))
                g.kill([u for p in (7, 8) for u in g.find(p, zone=m.names[spot])])
                g.tick(3)
            self.assertEqual(len(g.find(1, m.unit("hydra"))), 2)
            self.assertEqual(len(g.find(8, m.unit("tank"), m.names["home"])), 3)
            self.assertEqual(len(g.find(8, "Terran Vulture")), 5)
            sweep(m, g, [1], skip=("camp1", "camp2"))
            self.assertEqual(g.over, {1: "victory"})


EXTRAS = os.path.join(HERE, "examples", "extras")
OPTIONS = {"one-road": os.path.join(EXTRAS, "merge-heal.json"), "two-fronts": os.path.join(EXTRAS, "merge-heal-protoss.json")}


class Options(unittest.TestCase):
    """선택 항목: 합체 영웅과 돈 내고 회복. 켠 맵 둘을 품질 검사까지 거쳐 만든다."""

    @classmethod
    def setUpClass(cls):
        cls.on = {n: Built(EXAMPLES[n], check=True, extras=[p]) for n, p in OPTIONS.items()}

    @classmethod
    def tearDownClass(cls):
        for m in cls.on.values():
            m.dir.cleanup()

    def each(self):
        for n, m in self.on.items():
            with self.subTest(n):
                g = m.game([1, 2])
                g.tick(130)
                for p in (1, 2):
                    m.pick(g, p, next(iter(m.design["places"]["picks"])))
                yield m, g

    def load(self, g, m, s, more=0, p=1):
        """재료를 합체 자리에 올린다. `more` 만큼 더 올린다."""
        for r, n in s["of"].items():
            new = [dict(p=p, u=m.unit(r), x=0, y=0) for _ in range(n + more)]
            g.units += new
            m.put(g, new, "merge")

    def test_empty_options_change_nothing(self):
        """빈 options 는 없는 것과 바이트까지 같고, 끈 맵에는 요소의 흔적이 없다."""
        for n in EXAMPLES:
            with self.subTest(n):
                m = Built({**load(n), "options": {}})
                with m.dir:
                    self.assertEqual(m.chk(), MAPS[n].chk())
        for n, m in self.on.items():
            heal, plain = m.design["options"]["heal"]["unit"], MAPS[n].design
            names = [m.names["merge"], *([S[str(heal)]["name"]] if heal != plain["walker"] else [])]
            self.assertTrue(all(x in m.text for x in names))
            self.assertFalse([x for x in names if x in MAPS[n].text])

    def test_turning_off_gives_the_plain_design(self):
        for m in self.on.values():
            off = optional.without(m.design)
            self.assertEqual((balance.merged(off), "options" in off, "merge" in off["markers"]), ({}, False, False))
            self.assertEqual(set(balance.styles(off)), set(balance.STYLES))

    def test_merge_takes_exactly_the_parts_and_the_price(self):
        for m, g in self.each():
            for k, s in m.design["options"]["merge"]["into"].items():
                self.load(g, m, s, more=1)
                g.res[1, "ore"] = s["price"] + 7
                g.tick(5 * recipe.BEATS)
                self.assertEqual(len(g.find(1, m.unit("merge." + k))), 1, k)
                self.assertEqual({r: len(g.find(1, m.unit(r), m.names["merge"])) for r in s["of"]}, dict.fromkeys(s["of"], 1))
                self.assertEqual(g.res[1, "ore"], 7)
                self.assertFalse(g.find(2, m.unit("merge." + k)))
                g.units = [u for u in g.units if not g.inside(u, m.names["merge"])]

    def test_merge_waits_for_parts_and_money(self):
        for m, g in self.each():
            for k, s in m.design["options"]["merge"]["into"].items():
                self.load(g, m, s)
                g.res[1, "ore"] = s["price"] - 1
                g.tick(100)
                self.assertFalse(g.find(1, m.unit("merge." + k)), "돈이 모자라면 안 된다")
                for r in s["of"]:
                    g.res[1, "ore"] = 0
                    gone = g.find(1, m.unit(r), m.names["merge"])[:1]
                    g.units = [u for u in g.units if u is not gone[0]]
                    g.res[1, "ore"] = 60000
                    g.tick(100)
                    self.assertFalse(g.find(1, m.unit("merge." + k)), f"{r} 가 모자라면 안 된다")
                    self.assertEqual(g.res[1, "ore"], 60000)
                    g.units += gone
                g.units = [u for u in g.units if not g.inside(u, m.names["merge"])]

    def test_merge_gives_time_to_step_off(self):
        for m, g in self.each():
            o = m.design["options"]["merge"]
            k, s = next(iter(o["into"].items()))
            g.res[1, "ore"] = 60000
            said = len(g.said[1])
            self.load(g, m, s)
            g.tick(round(o["seconds"] * recipe.BEATS) - 2)
            self.assertFalse(g.find(1, m.unit("merge." + k)))
            self.assertGreater(len(g.said[1]), said, "먼저 안내가 나온다")
            m.put(g, g.find(1, "Men", m.names["merge"]), "home")
            g.tick(100)
            self.assertFalse(g.find(1, m.unit("merge." + k)))

    def test_merge_limit_is_for_each_player(self):
        for m, g in self.each():
            k, s = next(iter(m.design["options"]["merge"]["into"].items()))
            most = s.get("limit", 1)
            for p in (1, 2):
                g.res[p, "ore"] = 60000
                for _ in range(most + 2):
                    self.load(g, m, s, p=p)
            g.tick(300)
            for p in (1, 2):
                self.assertEqual(len(g.find(p, m.unit("merge." + k))), most)
            g.kill(g.find(1, m.unit("merge." + k))[:1])
            g.tick(100)
            self.assertEqual(len(g.find(1, m.unit("merge." + k))), most, "죽으면 다시 만들 수 있다")

    def test_merge_keeps_the_parts_when_there_is_no_room(self):
        """본진이 붐벼 못 나오면 재료와 돈을 하나도 안 거두고, 자리가 나면 그때 합친다."""
        for m, g in self.each():
            o = m.design["options"]["merge"]
            for k, s in o["into"].items():
                for have in range(s.get("limit", 1)):
                    g.units = [u for u in g.units if not g.inside(u, m.names["merge"])]
                    g.tick(2)
                    self.load(g, m, s)
                    g.res[1, "ore"], g.jam, said = s["price"] + 5, True, len(g.said[1])
                    g.tick(200)
                    self.assertEqual(len(g.find(1, m.unit("merge." + k))), have)
                    self.assertEqual({r: len(g.find(1, m.unit(r), m.names["merge"])) for r in s["of"]}, s["of"])
                    self.assertEqual(g.res[1, "ore"], s["price"] + 5)
                    self.assertTrue(1 <= len(g.said[1]) - said <= 12, g.said[1][said:])
                    g.jam = False
                    g.tick(5 * recipe.BEATS)
                    self.assertEqual(len(g.find(1, m.unit("merge." + k))), have + 1, "자리가 나면 합친다")
                    self.assertFalse([r for r in s["of"] if g.find(1, m.unit(r), m.names["merge"])])
                    self.assertEqual(g.res[1, "ore"], 5)

    def test_merge_never_counts_as_defeat(self):
        """가진 유닛을 모두 바쳐도 지지 않고, 합체한 하나만 남아도 산 것이다."""
        for m, g in self.each():
            for k, s in m.design["options"]["merge"]["into"].items():
                g.kill([u for p in (1, 2) for u in g.find(p, "Men", m.names["home"])])
                self.load(g, m, s)
                g.res[1, "ore"] = s["price"]
                g.tick(300)
                self.assertEqual([u["u"] for u in g.find(1, "Men", m.names["home"])], [m.unit("merge." + k)])
                self.assertEqual(g.over, {})
            g.kill(g.find(1, "Men", m.names["home"]))
            g.tick(120)
            self.assertEqual(g.over, {1: "defeat", 2: "defeat"})

    def hurt(self, g):
        for p in (1, 2):
            for u in g.find(p, "Men"):
                u.update(hp=10, shield=10)

    def heal(self, m, g, p=1):
        g.units.append(dict(p=p, u=S[str(m.design["options"]["heal"]["unit"])]["name"], x=0, y=0))
        m.put(g, g.units[-1:], "yard")
        g.tick(2)

    def test_heal_reaches_my_army_anywhere(self):
        for m, g in self.each():
            far = m.design["zones"][0]["spot"]
            mine = g.find(1, "Men", m.names["home"])
            m.put(g, mine, far)
            m.put(g, g.find(2, "Men", m.names["home"]), far)
            self.hurt(g)
            g.tick(5)
            self.assertEqual({u["hp"] for u in mine}, {10}, "안 뽑으면 밖에서는 안 낫는다")
            self.heal(m, g)
            shield = any(s.get("shields") for s in balance.Model(m.design, S).mine.values())
            self.assertEqual({(u["hp"], u["shield"]) for u in mine}, {(100, 100 if shield else 10)})
            self.assertEqual({u["hp"] for u in g.find(2, "Men")}, {10}, "남의 부대는 그대로다")
            self.assertFalse(g.find(1, S[str(m.design["options"]["heal"]["unit"])]["name"]), "회복 유닛은 사라진다")
            self.assertTrue(all(g.inside(u, m.names[far]) for u in mine))

    def test_healer_does_not_turn_score_into_ore(self):
        """회복 유닛은 건물 방에 머문다. 본진에 돌아와야 돈이 되는 것은 그대로다."""
        for m, g in self.each():
            far = m.design["zones"][0]["spot"]
            m.put(g, g.find(1, "Men", m.names["home"]), far)
            g.score[1], before = 50000, g.res[1, "ore"]
            self.heal(m, g)
            self.heal(m, g)
            g.tick(50)
            self.assertEqual((g.score[1], g.res[1, "ore"]), (50000, before))

    def test_options_in_any_seat_and_after_leaving(self):
        """P1 이 비고 한 명이 나간 뒤에도 합체와 회복이 되고, 무시되는 자리에 적는 값이 없다."""
        for m in self.on.values():
            g = m.game([2, 3])
            g.tick(130)
            for p in (2, 3):
                m.pick(g, p, next(iter(m.design["places"]["picks"])))
            g.leave(2)
            k, s = next(iter(m.design["options"]["merge"]["into"].items()))
            self.load(g, m, s, p=3)
            g.res[3, "ore"] = s["price"]
            g.tick(5 * recipe.BEATS)
            self.assertEqual(len(g.find(3, m.unit("merge." + k))), 1)
            for u in g.find(3, "Men"):
                u.update(hp=10)
            m.put(g, g.find(3, m.unit("merge." + k)), m.design["zones"][0]["spot"])
            self.heal(m, g, 3)
            self.assertEqual({u["hp"] for u in g.find(3, m.unit("merge." + k))}, {100})
            self.assertEqual((g.lost, g.over), ([], {}))

    def test_heal_waits_between_uses(self):
        for m, g in self.each():
            o = m.design["options"]["heal"]
            name = S[str(o["unit"])]["name"]
            m.put(g, g.find(1, "Men", m.names["home"]), m.design["zones"][0]["spot"])
            mine = g.find(1, "Men", m.names[m.design["zones"][0]["spot"]])
            mine = [u for u in mine if u["p"] == 1]
            self.heal(m, g)
            self.hurt(g)
            said = len(g.said[1])
            self.heal(m, g)
            self.heal(m, g)
            g.tick(o["every"] * recipe.BEATS - 20)
            self.assertEqual({u["hp"] for u in mine}, {10}, "연달아 뽑아도 기다린다")
            self.assertEqual(len(g.find(1, name)), 2)
            self.assertEqual(len(g.said[1]) - said, 1, "기다리라는 말은 한 번만 한다")
            g.tick(30)
            self.assertEqual({u["hp"] for u in mine}, {100}, "때가 되면 알아서 낫는다")
            self.assertEqual(len(g.find(1, name)), 1, "하나만 쓴다")
            self.hurt(g)
            self.heal(m, g, 2)
            self.assertEqual({u["hp"] for u in g.find(2, "Men")}, {100}, "기다리는 시간은 사람마다 따로다")

    def test_healer_alone_is_not_alive(self):
        for m, g in self.each():
            self.heal(m, g)
            g.kill([u for p in (1, 2) for u in g.find(p, "Men")])
            self.heal(m, g)
            g.tick(120)
            self.assertEqual(g.over, {1: "defeat", 2: "defeat"})

    def test_bones_still_work(self):
        """켠 맵에서도 환전, 본진 회복, 영웅, 끝까지 깨기가 그대로다."""
        for m, g in self.each():
            x = m.design["exchange"]
            g.score[1], before = x["score"] * 9, g.res[1, "ore"]
            self.hurt(g)
            g.tick(20)
            self.assertEqual(g.res[1, "ore"], before + x["ore"] * 9)
            self.assertEqual({u["hp"] for u in g.find(1, "Men", m.names["home"])}, {100})
            k, h = next(iter(m.design["heroes"].items()))
            m.buy(g, 1, h["from"])
            g.res[1, "ore"] = h["price"]
            m.put(g, g.find(1, m.unit(h["from"]))[:1], "hero")
            g.tick(100)
            self.assertEqual(len(g.find(1, m.unit("hero." + k))), 1)
            sweep(m, g, [1, 2])
            self.assertEqual(g.over, {1: "victory", 2: "victory"})

    def test_saved_numbers_names_and_buttons(self):
        for n, m in self.on.items():
            with self.subTest(n):
                self.assertTrue(m.cli.roundtrip())
                box, o = m.chk(), m.design["options"]
                ux, num = box[b"UNIx"], lambda at, size=2: int.from_bytes(box[b"UNIx"][at:at + size], "little")
                u = o["heal"]["unit"]
                self.assertEqual([num(1824 + 456 * i + u * 2) for i in range(3)], [o["heal"]["time"] * 15, o["heal"]["price"], 0])
                self.assertEqual(num(228 + u * 4, 4), S[str(u)]["hp"] * 256)
                for v in (u, m.design["markers"]["merge"], *(s["unit"] for s in o["merge"]["into"].values())):
                    self.assertEqual(ux[v], 0)
                    self.assertTrue(num(228 * 14 + v * 2), "이름을 적었다")
                for s in o["merge"]["into"].values():
                    self.assertEqual((num(228 + s["unit"] * 4, 4), num(1140 + s["unit"] * 2)), (s["hp"] * 256, s["shields"]))
                can = {v for v in range(228) if box[b"PUNI"][2736 + v]}
                self.assertEqual(can, recipe.openings(MAPS[n].design, S)["units"] | {u}, "생산 단추는 회복 유닛 하나만 는다")
                self.assertNotRegex(m.text, r"(?i)\bcustom\(|memory\(")
                keys = recipe.counters(m.design, S)
                spare = keys.pop("spare")
                ours = [b for b in re.split(r"//-+//", m.text) if any(f'"{keys[k]}"' in b for k in ("fuse", "mend", "told"))]
                self.assertGreater(len(ours), 6)
                self.assertFalse([b for b in ours if "Wait(" in b], "Wait 로 시간을 재지 않는다")
                self.assertEqual(len({*keys.values(), *spare}), len(keys) + len(spare), "숫자 칸이 겹치지 않는다")

    def bad(self, why, change, name="one-road"):
        o = recipe.read_json(OPTIONS[name])
        change(o["design"]["options"])
        with self.assertRaisesRegex(CliError, why):
            faults = quality.design_faults(recipe.prepare(load(name), S, extras=[o]), S)
            if faults:
                raise CliError("\n".join(faults))

    def test_broken_shapes_are_refused(self):
        claw = lambda o: o["merge"]["into"]["claw"]
        for why, change in (
                ("없는 선택 항목", lambda o: o.update(fusion={})),
                ("빠진 칸이 있습니다: at", lambda o: o["merge"].pop("at")),
                ("모르는 칸이 있습니다: cost", lambda o: o["heal"].update(cost=3)),
                ("price 는 50~65535", lambda o: o["heal"].update(price=0)),
                ("every 는 10~180", lambda o: o["heal"].update(every=1)),
                ("time 는 1~30", lambda o: o["heal"].update(time="5")),
                ("seconds 는", lambda o: o["merge"].update(seconds=0)),
                ("1~6가지", lambda o: o["merge"].update(into={})),
                ("claw.limit", lambda o: claw(o).update(limit=0)),
                ("claw.hp", lambda o: claw(o).update(hp=12000)),
                ("claw.of 는", lambda o: claw(o).update(of={"ling": 1})),
                ("모르는 칸 speed", lambda o: claw(o).update(speed=3)),
                ("text.full 에 글", lambda o: o["merge"]["text"].pop("full")),
                ("text.ready 에 글", lambda o: o["heal"]["text"].pop("ready")),
                ("못 쓰는 값", lambda o: o["merge"]["text"].update(made="{boss} {unit}")),
                ("가 들어가야", lambda o: o["merge"]["text"].update(line="{parts} {unit}"))):
            with self.subTest(why):
                self.bad(why, change)

    def test_units_and_places_that_do_not_work_are_refused(self):
        claw = lambda o: o["merge"]["into"]["claw"]
        for why, change in (
                ("본진 빈터 밖", lambda o: o["merge"].update(at=[60, 60])),
                ("영웅 비콘", lambda o: o["merge"].update(at=recipe.read_json(EXAMPLES["one-road"])["places"]["hero"])),
                ("안 쓴 비콘", lambda o: o["merge"].update(marker=recipe.read_json(EXAMPLES["one-road"])["markers"]["hero"])),
                ("없는 재료", lambda o: claw(o).update(of={"dragon": 2})),
                ("한 명뿐", lambda o: claw(o).update(of={"hero.ling": 1, "hero.hydra": 1})),
                ("다 못 올라갑니다", lambda o: claw(o).update(of={"ultra": 12})),
                ("재료에 다 들어", lambda o: claw(o).update(of={"hero.hydra": 1, "muta": 2})),
                ("무기가 있는", lambda o: claw(o).update(damage=0)),
                ("트리거로 만들 수 없는", lambda o: claw(o).update(unit="Raszagal (Corsair)", name="라자갈")),
                ("이미 ling", lambda o: o["heal"].update(unit="Zerg Zergling")),
                ("못 씁니다", lambda o: o["heal"].update(unit="Zerg Scourge")),
                ("뽑을 수 없습니다", lambda o: o["heal"].update(unit="Protoss Probe"))):
            with self.subTest(why):
                self.bad(why, change)

    def test_values_that_spoil_the_game_are_refused(self):
        """모의로 재서 거절하는 것. 뼈대 검사에 먼저 걸리지 않게 요소의 검사만 부른다."""
        for why, change in (("너무 쌉니다", lambda o: o["heal"].update(price=50)),
                            ("너무 비쌉니다", lambda o: o["heal"].update(price=20000)),
                            ("초가 짧습니다", lambda o: o["heal"].update(every=10)),
                            ("claw 는 아무도 안 만듭니다", lambda o: o["merge"]["into"]["claw"].update(price=60000))):
            with self.subTest(why):
                o = recipe.read_json(OPTIONS["one-road"])
                change(o["design"]["options"])
                d = recipe.prepare(load("one-road"), S, extras=[o])
                self.assertRegex("\n".join(optional.play_faults(d, S, balance.survey(d, S, (1,), ("think",)))), why)


class Prices(unittest.TestCase):
    """돈을 쓰는 자리마다 값이 그 자리에서 보인다."""

    def every(self):
        """예시 둘과 합체를 켠 둘"""
        yield from ((n, m) for n, m in MAPS.items())
        for n, p in OPTIONS.items():
            m = Built(EXAMPLES[n], extras=[p])
            with m.dir:
                yield n + "+merge", m

    def fields(self, m):
        """저장된 맵에 놓인 미네랄 (x, y, 남은 양, 주인)"""
        u = m.chk()[b"UNIT"]
        rows = [struct.unpack_from("<IHHHHHHBBBBI", u, o) for o in range(0, len(u), 36)]
        return [(r[1], r[2], r[11], r[7] + 1) for r in rows if r[3] in recipe.FIELDS]

    def test_every_price_is_next_to_its_beacon(self):
        for n, m in self.every():
            with self.subTest(n):
                d, ores = m.design, self.fields(m)
                sold = recipe.shops(d)
                self.assertEqual(sorted(o[2] for o in ores), sorted(p for g in sold.values() for *_, p in g))
                self.assertEqual({o[3] for o in ores}, {recipe.NEUTRAL}, "주인이 없어야 한다")
                self.assertEqual({p for *_, p in sold["hero"]}, {h["price"] for h in d["heroes"].values()})
                for p in range(1, d["players"]["humans"] + 1):
                    self.assertEqual([x[2] for x in sold[f"trade:{p}"]], [d["rules"]["trade"]])
                for key, goods in sold.items():
                    l, t, r, b = m.boxes[key]
                    near = [o for o in ores if l - 192 <= o[0] <= r + 192 and t - 192 <= o[1] <= b + 192]
                    self.assertLessEqual({p for *_, p in goods}, {o[2] for o in near}, key)

    def test_each_sample_stands_over_its_own_price(self):
        """견본 바로 아래 미네랄이 그 유닛의 값이고, 바치는 유닛도 곁에 선다."""
        for n, m in self.every():
            with self.subTest(n):
                still = [i for i in m.items if i[1] == recipe.NEUTRAL and i[0] not in recipe.FIELDS]
                for key, goods in recipe.shops(m.design).items():
                    for unit, parts, price in goods:
                        if unit is None:
                            continue
                        # 합체에 바치는 영웅은 견본이 둘이라, 제 값 위에 선 것이 하나 있으면 된다.
                        mine = [i for i in still if i[0] == unit]
                        self.assertTrue(all(i[4] for i in mine), "견본은 무적이다")
                        over = [i[2:4] for i in mine if any(
                            o[2] == price and 0 < o[1] - i[3] < 64 and abs(o[0] - i[2]) < 32 for o in self.fields(m))]
                        self.assertEqual(len(over), 1, S[str(unit)]["name"])
                        for u, c in collections.Counter(parts).items():
                            self.assertEqual(sum(i[0] == u and math.dist(i[2:4], over[0]) < 192 and 0 < over[0][0] - i[2]
                                                 and abs(over[0][1] - i[3]) < 64 for i in still), c)

    def test_prices_follow_the_design(self):
        d = load("one-road")
        d["heroes"]["ling"]["price"], d["rules"]["trade"], d["exchange"] = 1111, 777, {"score": 300, "ore": 40}
        m = Built(d)
        with m.dir:
            got = [o[2] for o in self.fields(m)]
            self.assertEqual((got.count(1111), got.count(777), got.count(1000)), (1, d["players"]["humans"], 0))
            self.assertRegex(m.text, r'Leader Board Points\("[^"]*300[^"]*40')

    def test_hidden_prices_and_blocked_home_are_found(self):
        m = MAPS["one-road"]
        self.assertEqual(recipe.hidden_prices(m.items, m.boxes, m.design), [])
        less = [i for i in m.items if not (i[0] in recipe.FIELDS and i[6] == 2400)]
        self.assertRegex("".join(recipe.hidden_prices(less, m.boxes, m.design)), "영웅 비콘: 2400")
        self.assertEqual(recipe.cut_off(m.board, m.boxes, m.design), [])
        l, t, r, b = m.boxes["hero"]
        keep = list(m.board.used)
        m.board.used += [((l + r) / 2 + dx, (t + b) / 2 + dy, w, h) for dx, dy, w, h in
                         ((0, -80, 100, 16), (0, 80, 100, 16), (-100, 0, 16, 100), (100, 0, 16, 100))]
        try:
            self.assertIn("영웅 비콘", recipe.cut_off(m.board, m.boxes, m.design))
        finally:
            m.board.used[:] = keep

    def test_no_room_no_map(self):
        o = recipe.read_json(OPTIONS["two-fronts"])
        o["design"]["options"]["merge"]["at"] = [96, 48]
        with self.assertRaisesRegex(CliError, "값을 보여 줄 자리"):
            Built(EXAMPLES["two-fronts"], extras=[o])
        d = load("one-road")
        d["text"]["leaderboard"] = "점수"
        self.assertRegex("\n".join(quality.design_faults(recipe.prepare(d, S), S)), "얼마가 되는지")


TRAPS = {"one-road": os.path.join(EXTRAS, "trap.json"), "two-fronts": os.path.join(EXTRAS, "trap-protoss.json")}


class Traps(unittest.TestCase):
    """선택 항목: 함정 건물. 켠 맵 둘을 품질 검사까지 거쳐 만든다."""

    @classmethod
    def setUpClass(cls):
        cls.on = {n: Built(EXAMPLES[n], check=True, extras=[p]) for n, p in TRAPS.items()}

    @classmethod
    def tearDownClass(cls):
        for m in cls.on.values():
            m.dir.cleanup()

    def start(self, m, team=(1, 2)):
        g = m.game(team)
        g.tick(130)
        for p, k in zip(team, [*m.design["places"]["picks"]] * 2):
            m.pick(g, p, k)
        return g

    def each(self):
        """맵과 함정 건물마다"""
        for n, m in self.on.items():
            for spot, t in optional.on(m.design, "trap")["zones"].items():
                with self.subTest(n, spot=spot):
                    yield m, next(z for z in m.design["zones"] if z["spot"] == spot), t

    def box(self, m, g, spot):
        owner = next(z["enemy"] for z in m.design["zones"] if z["spot"] == spot)
        return g.find(owner, m.unit("trap"), m.names[spot])

    def ambush(self, m, g):
        """지금 살아 있는 매복"""
        return g.find(optional.keeper(m.design), "Men")

    def born(self, m, g):
        return dict(collections.Counter(u["u"] for u in self.ambush(m, g)))

    def due(self, m, spot, n):
        return {m.unit(r): c for r, c in balance.ambush(m.design, spot, n).items()}

    def crack(self, m, g, spot):
        got = self.box(m, g, spot)
        self.assertEqual(len(got), 1)
        g.kill(got)

    def test_ambush_jumps_in_and_pays_when_it_is_dead(self):
        """깨면 매복이 달려들고, 하나라도 남아 있으면 한 푼도 안 주고, 다 잡으면 모두에게 한 번 준다."""
        for m, z, t in self.each():
            for team in ([1], [3], [1, 2], list(range(1, m.design["players"]["humans"] + 1))):
                g, spot = self.start(m, team), z["spot"]
                l, top, r, b = g.places[m.names[spot]]
                for u in g.find(team[0], "Men", m.names["home"]):
                    u.update(x=l + 40, y=(top + b) // 2)
                ore, said = {p: g.res[p, "ore"] for p in team}, {p: len(g.said[p]) for p in team}
                got = lambda: {p: g.res[p, "ore"] - ore[p] for p in team}
                self.crack(m, g, spot)
                g.tick(1)
                self.assertEqual(self.born(m, g), self.due(m, spot, len(team)))
                self.assertEqual({(u["x"], u["y"]) for u in self.ambush(m, g)}, {(l + 40, (top + b) // 2)}, "우리 유닛에게 달려든다")
                g.tick(30)
                self.assertEqual(got(), dict.fromkeys(team, 0), "깨기만 해서는 안 준다")
                self.assertTrue(all(len(g.said[p]) > said[p] for p in team), "깨지면 모두에게 알린다")
                g.kill(self.ambush(m, g)[1:])
                g.tick(30)
                self.assertEqual(got(), dict.fromkeys(team, 0), "하나 남았다")
                g.kill(self.ambush(m, g))
                g.tick(30)
                self.assertEqual(got(), dict.fromkeys(team, t["ore"]), "모두에게 한 번만 준다")
                self.assertEqual((g.lost, g.over), ([], {}))

    def test_two_open_at_once(self):
        """둘을 함께 열어도 매복을 다 잡으면 둘 다 준다."""
        for n, m in self.on.items():
            with self.subTest(n):
                zones = optional.on(m.design, "trap")["zones"]
                (a, x), (b, y) = [*zones.items()][:2]
                g = self.start(m, [2])
                ore = g.res[2, "ore"]
                self.crack(m, g, a)
                self.crack(m, g, b)
                g.tick(5)
                self.assertEqual(g.res[2, "ore"], ore)
                g.kill(self.ambush(m, g))
                g.tick(5)
                self.assertEqual(g.res[2, "ore"] - ore, x["ore"] + y["ore"])

    def test_it_is_told_before(self):
        """깨기 전에, 구역에 들어선 사람에게 돈과 나올 적을 알려 준다."""
        for m, z, t in self.each():
            g = self.start(m)
            said = len(g.said[1]), len(g.said[2])
            m.put(g, g.find(1, "Men", m.names["home"]), z["spot"])
            g.tick(30)
            new = " ".join(g.said[1][said[0]:])
            self.assertIn(str(t["ore"]), new)
            for r in t["ambush"]:
                self.assertIn(m.design["text"]["units"][m.unit(r)], new)
            self.assertEqual(new.count(str(t["ore"])), 1, "한 번만 말한다")
            self.assertEqual(len(g.said[2]), said[1], "안 간 사람에게는 안 뜬다")

    def test_gate_first_takes_it_away(self):
        for m, z, t in self.each():
            g, f = self.start(m), z["enemy"]
            gate = S[str(m.design["gates"][z["gate"]]["unit"])]["name"]
            away = lambda: m.put(g, g.find(1, "Men", m.names["home"]), "hall")     # 본진 밖이라야 게이트 보상이 돈으로 안 바뀐다
            away()
            ore = g.res[1, "ore"]
            g.kill(g.find(f, gate, m.names[z["spot"]]))
            g.tick(30)
            self.assertEqual(self.box(m, g, z["spot"]), [], "게이트와 함께 사라진다")
            self.assertEqual((g.res[1, "ore"], self.ambush(m, g)), (ore, []))
            # 한 박자에 함께 부서지면 깬 것으로 친다
            g = self.start(m)
            away()
            ore = g.res[1, "ore"]
            g.kill(g.find(f, gate, m.names[z["spot"]]) + self.box(m, g, z["spot"]))
            g.tick(3)
            self.assertEqual(self.born(m, g), self.due(m, z["spot"], 2))
            g.kill(self.ambush(m, g))
            g.tick(3)
            self.assertEqual(g.res[1, "ore"] - ore, t["ore"])

    def test_waves_go_on_beside_the_ambush(self):
        """매복이 구역에 서 있어도 게이트의 물결은 원래 상한까지 나온다."""
        for m, z, t in self.each():
            g, f, spot = self.start(m, [1]), z["enemy"], z["spot"]
            m.put(g, g.find(1, "Men", m.names["home"]), spot)
            self.crack(m, g, spot)
            g.tick(2)
            for _ in range(60):
                g.tick(round(z["every"] * recipe.BEATS) + 2)
                m.put(g, g.find(f, "Men", m.names["home"]), spot)
            there, base = len(g.find(f, "Men", m.names[spot])), z["limit"] + sum(z["guards"].values())
            self.assertTrue(self.ambush(m, g))
            self.assertGreater(there, base - sum(z["wave"].values()))
            self.assertLessEqual(there, base + sum(z["wave"].values()))

    def test_win_without_touching_it(self):
        for n, m in self.on.items():
            full = m.design["players"]["humans"]
            for team in ([1], [3], [2, full]):
                with self.subTest(n, team=team):
                    g = self.start(m, team)
                    sweep(m, g, team)
                    self.assertEqual(g.over, {p: "victory" for p in team})
                    spots = [z["spot"] for z in m.design["zones"]]
                    traps = {spots.index(k) + 1 for k in optional.on(m.design, "trap")["zones"]}
                    self.assertFalse({f"Switch{optional.OPENED + i}" for i in traps} & g.sw, "매복은 안 나왔다")
                    self.assertLessEqual({f"Switch{optional.GONE + i}" for i in traps}, g.sw)
                    self.assertEqual(g.lost, [])

    def test_leaving_makes_the_ambush_smaller(self):
        for m, z, t in self.each():
            g = self.start(m, [1, 3])
            g.leave(1)
            g.tick(2)
            ore = g.res[3, "ore"]
            self.crack(m, g, z["spot"])
            g.tick(3)
            self.assertEqual(self.born(m, g), self.due(m, z["spot"], 1))
            g.kill(self.ambush(m, g))
            g.tick(3)
            self.assertEqual((g.res[3, "ore"] - ore, g.lost), (t["ore"], []))
            sweep(m, g, [3])
            self.assertEqual(g.over, {3: "victory"})

    def test_it_can_be_hit_by_accident(self):
        """여느 적 건물이다. 그 구역 적의 것이고 무적도 동맹도 아니라, 옆에서 싸우다 저절로 때릴 수 있다."""
        for n, m in self.on.items():
            with self.subTest(n):
                d, box, p = m.design, m.chk(), optional.keeper(m.design)
                people = {*range(1, d["players"]["humans"] + 1)}
                foes = {p, *d["players"]["enemies"]}
                traps = [i for i in m.items if i[0] == optional.on(d, "trap")["unit"]]
                self.assertEqual(sorted(i[1] for i in traps),
                                 sorted(z["enemy"] for z in d["zones"] if z["spot"] in optional.on(d, "trap")["zones"]))
                self.assertFalse(any(i[4] for i in traps), "무적이면 안 깨진다")
                self.assertNotIn(p, people | {*d["players"]["enemies"]})
                self.assertEqual((box[b"OWNR"][p - 1], box[b"FORC"][p - 1]), (5, 1))
                for block in re.split(r"//-+//", m.text):
                    who = {int(x) for x in re.findall(r"Player (\d+)", block.split("{")[0])}
                    for q, how in re.findall(r'Set Alliance Status\("Player (\d+)", ([^)]*)\)', block):
                        if how != "Enemy":
                            self.assertTrue(who | {int(q)} <= people or who | {int(q)} <= foes, "사람과 적은 동맹이 아니다")

    def test_saved_map_has_room_names_and_numbers(self):
        for n, m in self.on.items():
            with self.subTest(n):
                self.assertTrue(m.cli.roundtrip())
                self.assertEqual(recipe.spawn_spots.find(m.path), [], "매복이 벽에 걸리지 않는다")
                o, ux = optional.on(m.design, "trap"), m.chk()[b"UNIx"]
                num = lambda at, size=2: int.from_bytes(ux[at:at + size], "little")
                u = o["unit"]
                self.assertEqual((ux[u], num(228 + u * 4, 4), ux[1596 + u]), (0, o["hp"] * 256, o["armor"]))
                self.assertTrue(num(228 * 14 + u * 2))
                self.assertIn(o["name"], m.strings())
                self.assertEqual(recipe.openings(m.design, S), recipe.openings(MAPS[n].design, S), "단추는 그대로다")
                self.assertNotIn(f'"Player {optional.keeper(m.design)}"', MAPS[n].text, "끈 맵에는 흔적이 없다")

    def test_together_with_the_other_options(self):
        for n in EXAMPLES:
            with self.subTest(n):
                m = Built(EXAMPLES[n], extras=[OPTIONS[n], TRAPS[n]])
                with m.dir:
                    self.assertEqual(set(m.design["options"]), {"merge", "heal", "trap"})
                    keys = recipe.counters(m.design, S)
                    spare = keys.pop("spare")
                    self.assertEqual(len({*keys.values(), *spare}), len(keys) + len(spare))
                    g = self.start(m, [2])
                    spot, t = next(iter(m.design["options"]["trap"]["zones"].items()))
                    g.res[2, "ore"] = 0
                    self.crack(m, g, spot)
                    g.tick(3)
                    g.kill(self.ambush(m, g))
                    g.tick(3)
                    self.assertEqual(g.res[2, "ore"], t["ore"])
                    k, s = next(iter(m.design["options"]["merge"]["into"].items()))
                    for r, c in s["of"].items():
                        g.units += [dict(p=2, u=m.unit(r), x=0, y=0) for _ in range(c)]
                        m.put(g, g.units[-c:], "merge")
                    g.res[2, "ore"] = s["price"]
                    g.tick(5 * recipe.BEATS)
                    self.assertEqual(len(g.find(2, m.unit("merge." + k))), 1)
                    healer = S[str(m.design["options"]["heal"]["unit"])]["name"]
                    g.units.append(dict(p=2, u=healer, x=0, y=0))
                    m.put(g, g.units[-1:], "yard")
                    g.tick(3)
                    self.assertFalse(g.find(2, healer))
                    sweep(m, g, [2])
                    self.assertEqual((g.over, g.lost), ({2: "victory"}, []))

    def faults(self, change, play=False):
        o = recipe.read_json(TRAPS["one-road"])
        change(o["design"]["options"]["trap"])
        try:
            d = recipe.prepare(load("one-road"), S, extras=[o])
        except CliError as e:
            return str(e)
        return "\n".join(optional._dare_faults(d, S, None) if play else quality.design_faults(d, S))

    def test_broken_traps_are_refused(self):
        first = lambda o: next(iter(o["zones"].values()))
        for why, change in (
                ("빠진 칸이 있습니다: zones", lambda o: o.pop("zones")),
                ("모르는 칸이 있습니다: price", lambda o: o.update(price=3)),
                ("trap.hp 는", lambda o: o.update(hp=0)),
                ("1~5곳", lambda o: o.update(zones={})),
                ("100~65535", lambda o: first(o).update(ore=5)),
                ("2~30기", lambda o: first(o).update(ambush={"goon": 1})),
                ("가 들어가야", lambda o: o["text"].update(near=["잡으면 {ore}"])),
                ("text.won", lambda o: o["text"].pop("won")),
                ("ore 가 짭니다", lambda o: first(o).update(ore=1600)),
                ("없는 구역", lambda o: o["zones"].update(moon=first(o))),
                ("마지막 구역", lambda o: o["zones"].update(fort=first(o))),
                ("없는 적", lambda o: first(o).update(ambush={"dragon": 3})),
                ("cannon|Photon Cannon 는 못", lambda o: first(o).update(ambush={"cannon": 3})),
                ("하늘을 때리는 적이 없", lambda o: first(o).update(ambush={"zealot": 5})),
                ("나올 땅이 모자", lambda o: first(o).update(ambush={"goliath": 24})),
                ("부술 수 있는 건물", lambda o: o.update(unit="Zerg Zergling")),
                ("다른 데서도", lambda o: o.update(unit="Terran Barracks")),
                ("같은 유닛", lambda o: o.update(unit="Ion Cannon"))):
            with self.subTest(why):
                self.assertRegex(self.faults(change), why)

    def test_one_answer_is_refused(self):
        """바로 깨도 괜찮은 함정, 아무도 안 깨는 함정은 고를 것이 없어 거절한다."""
        def each(o, **kw):
            for z in o["zones"].values():
                z.update({k: v(z[k]) for k, v in kw.items()})
        self.assertRegex(self.faults(lambda o: each(o, ambush=lambda a: dict.fromkeys(a, 1)), True), "위험이 모자라")
        self.assertRegex(self.faults(lambda o: each(o, ambush=lambda a: {"tassadar": 15, "hyperion": 9}), True), "안 깨는 것보다 못")
        self.assertEqual(self.faults(lambda o: None, True), "")


if __name__ == "__main__":
    unittest.main()
