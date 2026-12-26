#!/usr/bin/env python3
"""pick-and-raise 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다.

    python3 -m unittest test_recipe -v

예시 설계 두 개로 맵을 만들고, 저장한 맵에서 트리거를 다시 꺼내 작은 해석기로 돌린다. 고르기,
뽑은 유닛 내보내기, 점수를 돈으로 바꾸기, 영웅, 게이트, 승리와 패배가 이어지는지 본다. 전투는
흉내 내지 않는다(그것은 balance.py 가 한다). 적은 시험이 직접 쓰러뜨린다.
"""
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import balance
import bw
import quality
import recipe
from scmap import CliError

EXAMPLES = {n: os.path.join(HERE, "examples", n + ".json") for n in ("one-road", "two-fronts")}


class Game:
    """트리거 해석기. 한 `tick` 이 모든 플레이어의 트리거를 한 번씩 훑는다."""

    def __init__(self, text, places, units, stats, present, design):
        self.places, self.present, self.d = places, present, design
        self.row = {r["name"]: r for r in stats.values()}
        self.men = {n for n, r in self.row.items() if r["staredit_group"] & 8}
        self.eggs = {stats[str(u)]["name"] for u in bw.EGGS}
        n = design["players"]["humans"]
        self.team, self.foes = design["text"]["forces"][0], design["players"]["enemies"]
        self.humans = list(range(1, n + 1))
        self.units = [dict(p=p, u=u, x=x, y=y) for p, u, x, y in units if p > n or p in present]
        self.deaths, self.res, self.score, self.sw = {}, {}, {}, set()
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
        return [me] if name == "Current Player" else self.humans if name == self.team else [int(name.split()[-1])]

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
            return self.cmp(self.deaths.get((self.who(a[0], me)[0], a[1]), 0), a[2], a[3])
        if name == "bring":
            return self.cmp(self.count(self.who(a[0], me), a[1], a[3], a[2]), a[3], a[4])
        if name == "command":
            return self.cmp(self.count(self.who(a[0], me), a[1], a[2]), a[2], a[3])
        if name == "accumulate":
            return self.cmp(self.res.get((self.who(a[0], me)[0], a[3]), 0), a[1], a[2])
        if name == "score":
            assert a[1] == "Kills"
            return self.cmp(self.score.get(self.who(a[0], me)[0], 0), a[2], a[3])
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
        if name == "set deaths":
            self.change(self.deaths, (self.who(a[0], me)[0], a[1]), a[2], a[3])
        elif name == "set score":
            assert a[3] == "Kills"
            self.change(self.score, self.who(a[0], me)[0], a[1], a[2])
        elif name == "set resources":
            for kind in (("ore", "gas") if a[3] == "ore and gas" else (a[3],)):
                self.change(self.res, (self.who(a[0], me)[0], kind), a[1], a[2])
        elif name == "order":
            x, y = mid(a[3])
            for u in self.find(self.who(a[0], me), a[1], a[2]):
                u.update(x=x, y=y)
        elif name == "set switch":
            assert a[1] == "set"
            self.sw.add(a[0])
        elif name == "create unit":
            x, y = mid(a[3])
            self.units += [dict(p=self.who(a[0], me)[0], u=a[1], x=x, y=y) for _ in range(int(a[2]))]
        elif name == "move unit":
            x, y = mid(a[4])
            for u in self.find(self.who(a[0], me), a[1], a[3]):
                u.update(x=x, y=y)
        elif name in ("remove unit", "remove unit at location"):
            gone = self.find(self.who(a[0], me), a[1], *a[3:])[:int(a[2]) if len(a) > 2 else None]
            self.units = [u for u in self.units if not any(u is g for g in gone)]
        elif name == "display text message":
            self.said[me].append(a[-1])
        elif name in ("victory", "defeat"):
            self.over[me] = name
        elif name not in ("wait", "preserve trigger", "center view", "minimap ping", "play wav", "set mission objectives",
                          "set alliance status", "run ai script", "leader board points",
                          "modify unit hit points", "modify unit shield points"):
            raise AssertionError(f"모르는 동작 {name}")

    def tick(self, n=1):
        for _ in range(n):
            self.time += .084
            for me in [*self.present, *self.foes]:
                if me in self.over:
                    continue
                for own, conds, acts, spent in self.rules:
                    if me in own and me not in spent and all(self.test(c, a, me) for c, a in conds):
                        for c, a in acts:
                            self.act(c, a, me)
                        if ("preserve trigger", []) not in acts:
                            spent.add(me)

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
        self.cli, self.items = got["cli"], got["board"].items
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
    """구역을 갈 수 있는 차례대로 깨고 끝까지 간다."""
    done = list(skip)
    while len(done) < len(m.design["zones"]):
        spot = balance.frontier(m.design, done)[0]
        g.kill([u for p in m.design["players"]["enemies"] for u in g.find(p, zone=m.names[spot])], team[0])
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


if __name__ == "__main__":
    unittest.main()
