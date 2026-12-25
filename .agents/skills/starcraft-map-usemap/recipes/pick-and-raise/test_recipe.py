#!/usr/bin/env python3
"""pick-and-raise 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다.

    python3 -m unittest test_recipe -v

저장한 맵에서 트리거를 다시 꺼내 작은 해석기로 돌린다. 시작, 고르기, 모집,
보상, 승리, 패배가 사람 1~4명에서 끝까지 이어지는지 본다. 전투는 흉내 내지
않는다(그것은 balance.py 가 한다). 적은 시험이 직접 쓰러뜨린다.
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
import recipe
from scmap import CliError

ALL = ("base", "veteran", "hero")


class Game:
    """트리거 해석기. 한 `tick` 이 모든 플레이어의 트리거를 한 번씩 훑는다."""

    def __init__(self, text, places, units, men, present):
        self.places, self.men, self.present = places, men, present
        self.units = [dict(p=p, u=u, x=x, y=y) for p, u, x, y in units
                      if p > 4 or p in present]
        self.deaths, self.res, self.sw = {}, {}, set()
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
        return me if name == "Current Player" else int(name.split()[-1])

    def inside(self, u, zone):
        l, t, r, b = self.places[zone]
        return l <= u["x"] <= r and t <= u["y"] <= b

    def find(self, p, unit, zone=None):
        return [u for u in self.units if u["p"] == p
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
            return self.cmp(self.deaths.get((self.who(a[0], me), a[1]), 0), a[2], a[3])
        if name == "bring":
            return self.cmp(len(self.find(self.who(a[0], me), a[1], a[2])), a[3], a[4])
        if name == "command":
            return self.cmp(len(self.find(self.who(a[0], me), a[1])), a[2], a[3])
        if name == "accumulate":
            return self.cmp(self.res.get((self.who(a[0], me), a[3]), 0), a[1], a[2])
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
            self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
        elif name == "set resources":
            for kind in (("ore", "gas") if a[3] == "ore and gas" else (a[3],)):
                self.change(self.res, (self.who(a[0], me), kind), a[1], a[2])
        elif name == "set switch":
            self.sw.add(a[0])
        elif name == "create unit":
            x, y = mid(a[3])
            p = self.who(a[0], me)
            self.units += [dict(p=p, u=a[1], x=x, y=y) for _ in range(int(a[2]))]
        elif name == "move unit":
            x, y = mid(a[4])
            for u in self.find(self.who(a[0], me), a[1], a[3]):
                u.update(x=x, y=y)
        elif name == "move location":
            u = self.find(self.who(a[0], me), a[1], a[2])[0]
            l, t, r, b = self.places[a[3]]
            w, h = (r - l) // 2, (b - t) // 2
            self.places[a[3]] = (u["x"] - w, u["y"] - h, u["x"] + w, u["y"] + h)
        elif name == "remove unit":
            gone = self.find(self.who(a[0], me), a[1])
            self.units = [u for u in self.units if not any(u is g for g in gone)]
        elif name == "display text message":
            self.said[me].append(a[-1])
        elif name in ("victory", "defeat"):
            self.over[me] = name
        elif name not in ("wait", "preserve trigger", "center view", "minimap ping", "play wav", "set mission objectives",
                          "set alliance status", "run ai script", "leader board kills", "order",
                          "modify unit hit points", "modify unit shield points"):
            raise AssertionError(f"모르는 동작 {name}")

    def tick(self, n=1):
        for _ in range(n):
            self.time += .084
            for me in [*self.present, 5]:
                if me in self.over:
                    continue
                for own, conds, acts, spent in self.rules:
                    if me in own and me not in spent and all(self.test(c, a, me) for c, a in conds):
                        for c, a in acts:
                            self.act(c, a, me)
                        if ("preserve trigger", []) not in acts:
                            spent.add(me)

    def kill(self, units):
        for u in units:
            self.change(self.deaths, (u["p"], u["u"]), "add", 1)
        self.units = [u for u in self.units if not any(u is g for g in units)]


class Built:
    def __init__(self, theme=None, units=(), **kw):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "map.scx")
        path = None
        if theme:
            path = os.path.join(self.dir.name, "theme.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(theme, f, ensure_ascii=False)
        self.design, self.theme = recipe.prepare(path, units, **kw)
        got = recipe.build(self.path, self.design, self.theme, quiet=True)
        self.cli, self.stats, self.items = got["cli"], got["stats"], got["board"].items
        self.text = self.cli.trigger_text()
        self.zones = {}
        for line in self.cli.run("location", "list", self.path).splitlines():
            m = re.match(r"\s*\d+\s+\((-?\d+), (-?\d+)\) - \((-?\d+), (-?\d+)\)\s+\S+\s+(.+)$", line)
            if m:
                self.zones[re.sub(r"^\(.*?\)\s*", "", m.group(5)).strip()] = tuple(map(int, m.groups()[:4]))
        self.names = recipe.zone_names(self.design, self.theme)

    def unit(self, role):
        return self.stats[str(recipe.role_table(self.design)[role]["unit"])]["name"]

    def game(self, present):
        men = {row["name"] for row in self.stats.values() if row["staredit_group"] & 8}
        units = [(o, self.stats[str(u)]["name"], x, y) for u, o, x, y, _ in self.items if u != 214]
        return Game(self.text, dict(self.zones), units, men, present)

    def stand(self, g, p, zone):
        l, t, r, b = g.places[self.names[zone]]
        for u in g.find(p, self.design["messenger"]):
            u.update(x=(l + r) // 2, y=(t + b) // 2)

    def pick(self, g, p, k):
        self.stand(g, p, "pick:" + k)
        g.tick(self.design["rules"]["choose_beats"] + 2)


def setUpModule():
    global M
    M = Built()


def tearDownModule():
    M.dir.cleanup()


class Flow(unittest.TestCase):
    def test_every_lineage_goes_start_to_victory_alone(self):
        for k, line in M.design["lineages"].items():
            with self.subTest(k):
                g = M.game([1])
                g.tick(30)
                M.pick(g, 1, k)
                base = M.unit(k + ".base")
                self.assertEqual(len(g.find(1, base, M.names["base"])), line["start"])
                self.assertTrue(g.find(1, M.design["messenger"], M.names["shop"]))
                self.assertEqual(g.res[1, "ore"], line["ore"])
                M.stand(g, 1, "shop:base")
                g.tick(400)
                pack, price = line["tiers"]["base"].get("pack", 1), line["tiers"]["base"]["price"]
                room = M.design["rules"]["rally_room"]
                bought = len(g.find(1, base)) - line["start"]
                self.assertEqual(g.res[1, "ore"], line["ore"] - bought // pack * price)
                self.assertTrue(g.res[1, "ore"] < price or len(g.find(1, base)) >= room)
                for no, c in enumerate(M.design["camps"], 1):
                    before = dict(g.res)
                    foes = g.find(5, "Any unit", M.names[c["spot"]])
                    self.assertEqual(len(foes), 1 + sum(c["garrison"].values()))
                    M.stand(g, 1, "door")
                    g.tick()
                    g.kill(foes)
                    g.tick(40)
                    earned = sum(n * M.design["enemies"][r]["bounty"] for r, n in c["garrison"].items())
                    self.assertEqual(g.res[1, "ore"] - before[1, "ore"], earned + c["reward"])
                    self.assertEqual(1 in g.over, no == len(M.design["camps"]))
                    if c["spot"] != "fort":
                        self.assertEqual(g.res.get((1, "gas"), 0), no)
                self.assertEqual(g.over[1], "victory")

    def test_every_tier_can_be_bought_by_every_lineage(self):
        """어떤 부대를 골라도 세 단계를 모두 늘릴 수 있고, 산 병력은 집결지에 나온다."""
        for k, line in M.design["lineages"].items():
            g = M.game([1])
            g.tick(5)
            M.pick(g, 1, k)
            g.kill(g.find(5, "Any unit", M.names["camp1"]))
            g.tick(150)                       # 집결지가 첫 진영으로 옮겨 간다
            for t in ALL:
                s = line["tiers"][t]
                have = len(g.find(1, M.unit(f"{k}.{t}")))
                g.res[1, "ore"], g.res[1, "gas"] = s["price"], s.get("medals", 0)
                M.stand(g, 1, "shop:" + t)
                g.tick(60)
                self.assertEqual(len(g.find(1, M.unit(f"{k}.{t}"))) - have, s.get("pack", 1), (k, t))
                self.assertEqual((g.res[1, "ore"], g.res[1, "gas"]), (0, 0))
                self.assertTrue(g.find(1, M.unit(f"{k}.{t}"), M.names["camp1"]))
                M.stand(g, 1, "door")
                g.tick(2)

    def test_cap_and_medals_are_enforced(self):
        g = M.game([1])
        M.pick(g, 1, "fang")
        s = M.design["lineages"]["fang"]["tiers"]["hero"]
        g.res[1, "ore"], g.res[1, "gas"] = 99999, 0
        M.stand(g, 1, "shop:hero")
        g.tick(60)
        self.assertEqual(g.find(1, M.unit("fang.hero")), [])
        g.res[1, "gas"] = 50
        g.tick(400)
        self.assertEqual(len(g.find(1, M.unit("fang.hero"))), s["cap"])

    def test_leaving_the_pad_early_does_not_choose(self):
        g = M.game([1])
        for k in ("foot", "blade", "beast"):
            M.stand(g, 1, "pick:" + k)
            g.tick(20)
            for u in g.find(1, M.design["messenger"]):
                u.update(x=20 * 32, y=15 * 32)
            g.tick(3)
        self.assertFalse(g.find(1, "Men", M.names["base"]))
        said = [t for t in g.said[1] if M.theme["lineages"]["foot"]["pitch"] in t]
        self.assertEqual(len(said), 1, "설명은 발판에 오를 때 한 번만 나온다")

    def test_hopping_between_pads_starts_the_count_over(self):
        """땅을 밟지 않고 옆 발판으로 넘어가도 앞 발판의 시간이 이어지지 않는다."""
        g = M.game([1])
        for k in ("foot", "blade", "beast", "foot", "fang", "rider"):
            M.stand(g, 1, "pick:" + k)
            g.tick(M.design["rules"]["choose_beats"] - 3)
        self.assertFalse(g.find(1, "Men", M.names["base"]))
        g.tick(6)
        self.assertTrue(g.find(1, M.unit("rider.base"), M.names["base"]))
        g.res[1, "ore"] = 5000
        for _ in range(6):
            for t in ("base", "veteran"):
                M.stand(g, 1, "shop:" + t)
                g.tick(8)
        self.assertEqual(g.res[1, "ore"], 5000)

    def test_team_sizes(self):
        """빈 자리가 어디든 시작부터 승리까지 가고, 적과 벌이는 인원수를 따른다."""
        for team in ([1, 2], [3], [2, 4], [1, 3, 4], [1, 2, 3, 4]):
            with self.subTest(team):
                g, n = M.game(team), len(team)
                g.tick(80)
                for p, k in zip(team, M.design["lineages"]):
                    M.pick(g, p, k)
                for c in M.design["camps"]:
                    want = balance.garrison(M.design, c, n)
                    foes = g.find(5, "Any unit", M.names[c["spot"]])
                    self.assertEqual(len(foes), 1 + sum(want.values()), c["spot"])
                    before = dict(g.res)
                    g.kill(foes)
                    g.tick(90)
                    pay = c["reward"] + sum(v * balance.bounty(M.design, r, n) for r, v in want.items())
                    self.assertEqual({g.res[p, "ore"] - before[p, "ore"] for p in team}, {pay})
                self.assertEqual(g.over, {p: "victory" for p in team})

    def test_defeat_only_when_everyone_is_out(self):
        g = M.game([1, 3])
        g.tick(80)
        M.pick(g, 1, "foot")
        M.pick(g, 3, "blade")
        g.res[1, "ore"] = 0
        g.kill(g.find(1, M.unit("foot.base")))
        g.tick(200)
        self.assertEqual(g.over, {}, "한 사람이 남아 있으면 지지 않는다")
        g.kill(g.find(3, M.unit("blade.base")))
        g.tick(200)
        self.assertEqual(g.over, {}, "다시 뽑을 돈이 있으면 지지 않는다")
        g.res[3, "ore"] = 5
        g.tick(200)
        self.assertEqual(g.over, {1: "defeat", 3: "defeat"})


class Saved(unittest.TestCase):
    def test_roundtrip_and_verify(self):
        self.assertTrue(M.cli.roundtrip())
        tool = os.path.join(recipe._repo_root(), "tools", "mapgen", "verify_map.py")
        got = subprocess.run([sys.executable, tool, M.path], capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stdout[-1500:])

    def test_numbers_are_in_the_map(self):
        raw = os.path.join(M.dir.name, "x.chk")
        M.cli.run("chk", M.path, raw)
        with open(raw, "rb") as f:
            box = {bytes(n): b for n, b in recipe.chk_read(f.read())}
        ux = box[b"UNIx"]
        for role, s in recipe.role_table(M.design).items():
            u, gun = s["unit"], balance.facts(M.stats, s["unit"])["weapon"]
            self.assertEqual(ux[u], 0, role)
            self.assertEqual(int.from_bytes(ux[228 + u * 4:232 + u * 4], "little"), s["hp"] * 256)
            self.assertEqual(int.from_bytes(ux[1140 + u * 2:1142 + u * 2], "little"), s["shields"])
            at = 3648 + gun * 2
            self.assertEqual(int.from_bytes(ux[at:at + 2], "little"), s["damage"], role)
        self.assertFalse(any(box[b"PTEx"]), "기술은 모두 막는다")

    def test_same_seed_makes_the_same_map(self):
        """CLI 는 타일 변형을 매번 다르게 뽑는다. 레시피가 씨앗으로 다시 정해야 한다."""
        again = Built()
        with again.dir:
            raws = []
            for m in (M, again):
                raw = os.path.join(m.dir.name, "same.chk")
                m.cli.run("chk", m.path, raw)
                with open(raw, "rb") as f:
                    raws.append(f.read())
        self.assertEqual(*raws)

    def test_no_eud(self):
        self.assertNotRegex(M.text, r"(?i)\bcustom\(|memory\(")


class Cast(unittest.TestCase):
    def fail_cast(self, role, unit, why):
        with self.assertRaisesRegex(CliError, why):
            recipe.cast_units(copy.deepcopy(recipe.load("design.json")), M.stats, {role: unit})

    def test_unusable_units_are_refused_with_a_reason(self):
        self.fail_cast("foot.base", "Terran Wraith", "날아")
        self.fail_cast("foot.base", "Terran Medic", "때리지")
        self.fail_cast("foot.base", "Protoss Dark Templar", "은폐")
        self.fail_cast("foot.base", "Zerg Lurker", "버로우")
        self.fail_cast("foot.base", "Protoss Reaver", "스캐럽")
        self.fail_cast("foot.base", "Terran Siege Tank (Siege Mode)", "모드")
        self.fail_cast("tower", "Terran Marine", "건물")
        self.fail_cast("tower", "Protoss Photon Cannon", "동력")
        self.fail_cast("foot.base", "Zerg Sunken Colony", "움직이는")
        self.fail_cast("foot.base", "Terran Firebat", "같은 유닛")
        self.fail_cast("nobody", "Terran Marine", "역할")

    def test_refusal_leaves_the_old_map_alone(self):
        with tempfile.TemporaryDirectory() as box:
            path = os.path.join(box, "map.scx")
            with open(path, "wb") as f:
                f.write(b"old")
            design, theme = recipe.prepare(units=["swarm=Zerg Broodling"])
            with self.assertRaisesRegex(CliError, "저절로 죽는다"):
                recipe.build(path, design, theme, quiet=True)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"old")
            self.assertEqual(os.listdir(box), ["map.scx"])

    def test_new_unit_keeps_the_damage_per_second(self):
        d = recipe.load("design.json")
        old = d["lineages"]["blade"]["tiers"]["base"]
        dps = lambda s: s["damage"] * (lambda f: f["hits"] / f["cooldown"])(balance.facts(M.stats, s["unit"]))
        want, hull = dps(old), old["hp"] + old["shields"]
        recipe.cast_units(d, M.stats, {"blade.base": "Terran SCV"})
        self.assertAlmostEqual(dps(old), want, delta=.06)
        self.assertEqual((old["hp"], old["shields"]), (hull, 0))

    def test_variant_leaves_no_old_unit_or_word(self):
        """유닛 둘과 글을 바꾼 맵에 옛 유닛과 옛 글이 하나도 남지 않는다."""
        def change(v, path=""):
            if isinstance(v, dict):
                return {k: change(x, f"{path}.{k}") for k, x in v.items() if k != "units"}
            if isinstance(v, list):
                return [change(x, f"{path}{i}") for i, x in enumerate(v)]
            return "새글" + path.replace("_", "") + "".join(re.findall(r"\{\w+(?:\|\S)?\}|<\d>", v))
        words = change(recipe.load("theme.json"))
        v = Built(words, ["foot.base=Terran SCV", "swarm=Zerg Drone"])
        with v.dir:
            game = v.game([1])
            game.tick(5)
            v.pick(game, 1, "foot")
            self.assertEqual(len(game.find(1, "Terran SCV")), v.design["lineages"]["foot"]["start"])
            raw = os.path.join(v.dir.name, "x.chk")
            v.cli.run("chk", v.path, raw)
            with open(raw, "rb") as f:
                body = f.read()
            old = set()

            def words_of(x):
                if isinstance(x, dict):
                    for y in x.values():
                        words_of(y)
                elif isinstance(x, list):
                    for y in x:
                        words_of(y)
                else:
                    old.update(w for w in re.split(r"[{}<>|\n.:!?]", x) if len(re.findall("[가-힣]", w)) >= 3)
            words_of(recipe.load("theme.json"))
            left = [w for w in old if w.strip().encode() in body]
            self.assertEqual(left, [])
            for gone in ("Terran Marine", "Devouring One (Zergling)"):
                self.assertNotIn(gone, v.text)
                self.assertNotIn(gone, [v.stats[str(i[0])]["name"] for i in v.items])
            self.assertTrue(v.cli.roundtrip())

    def test_unknown_theme_key_is_refused(self):
        with self.assertRaises(CliError):
            recipe.merge(recipe.load("theme.json"), {"titel": "x"})

    def test_josa(self):
        self.assertEqual(recipe.fill("{a|을} {b|을} {a|은}", a="검객단", b="질풍대"), "검객단을 질풍대를 검객단은")


if __name__ == "__main__":
    unittest.main()
