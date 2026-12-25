#!/usr/bin/env python3
"""random-draw-defense 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 돈다.

트리거 글을 그대로 읽어 돌리는 작은 해석기로 결제·추첨·조합·승패를 확인한다.
게임 엔진이 아니다. 유닛이 걷고 부딪치고 쏘는 것은 흉내 내지 않는다.
"""
import argparse
import collections
import copy
import json
import os
import random
import re
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import _build  # noqa: E402

READY = bool(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"))


def config(*argv):
    ap = argparse.ArgumentParser()
    _build.add_options(ap)
    return _build.load(ap.parse_args(list(argv)))


class World:
    """트리거를 플레이어 차례로, 위에서 아래로 돌린다. 앉은 사람만 돈다."""

    def __init__(self, cfg, seated=(1,), seed=0, extra=()):
        self.rng = random.Random(seed)
        self.units = collections.Counter()      # (주인, 유닛, 자리) → 수
        self.deaths, self.ore, self.score = collections.Counter(), collections.Counter(), {}
        self.kills = collections.Counter()
        self.switch, self.timer = {}, 0
        self.said, self.ended = collections.defaultdict(list), {}
        self.players = [f"Player {p}" for p in (*seated, 7, 8)]
        self.boss = cfg.roles["commander"]["unit"]
        self.trigs = []
        for i, t in enumerate([*_build.triggers(cfg), *extra]):
            head, conds, acts = re.fullmatch(
                r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*)\}", t, re.S).groups()
            self.trigs.append((i, re.findall(r'"([^"]+)"', head), self._calls(conds), self._calls(acts)))
        self.mine = {me: [t[2:] for t in self.trigs if me in t[1]] for me in self.players}
        for p in seated:
            self.units[f"Player {p}", self.boss, f"P{p} home"] = 1

    @staticmethod
    def _calls(text):
        out = []
        for name, args in re.findall(r"^\t([\w ]+)\((.*?)\);$", text, re.S | re.M):
            out.append((name, [a.strip().strip('"') for a in
                               re.findall(r'"[^"]*"|[^,]+', args) if a.strip()]))
        return out

    def count(self, who, unit, where):
        n = 0
        for (o, u, at), k in self.units.items():
            here = where in ("Anywhere", at) or (where.endswith("arena") and at.split()[0] == where.split()[0])
            if o == who and here and unit in ("Men", "Any unit", u):
                n += k
        return n

    @staticmethod
    def cmp(have, how, n):
        return {"At least": have >= int(n), "At most": have <= int(n), "Exactly": have == int(n)}[how]

    def cond(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        if name == "Always":
            return True
        if name == "Bring":
            return self.cmp(self.count(*a[:3]), *a[3:])
        if name == "Accumulate":
            return self.cmp(self.ore[a[0]], a[1], a[2])
        if name == "Deaths":
            return self.cmp(self.deaths[a[0], a[1]], a[2], a[3])
        if name == "Kill":
            return self.cmp(self.kills[a[0]], a[2], a[3])
        if name == "Countdown Timer":
            return self.cmp(self.timer, *a)
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        raise AssertionError(f"모르는 조건 {name}")

    def take(self, who, unit, where, limit=None):
        got = 0
        for key in list(self.units):
            o, u, at = key
            here = at == where or (where.endswith("arena") and at.split()[0] == where.split()[0])
            if o == who and here and unit in ("Men", "Any unit", u):
                n = self.units[key] if limit is None else min(self.units[key], limit - got)
                self.units[key] -= n; got += n
        return got

    def act(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        put = lambda old, how, n: {"Set To": int(n), "Add": old + int(n), "Subtract": max(0, old - int(n))}[how]
        if name == "Create Unit":
            self.units[a[0], a[1], a[3]] += int(a[2])
        elif name == "Move Unit":
            self.units[a[0], a[1], a[4]] += self.take(a[0], a[1], a[3])
        elif name == "Remove Unit At Location":
            self.take(a[0], a[1], a[3], None if a[2] == "All" else int(a[2]))
        elif name == "Set Resources":
            self.ore[a[0]] = put(self.ore[a[0]], a[1], a[2])
        elif name == "Set Deaths":
            self.deaths[a[0], a[1]] = put(self.deaths[a[0], a[1]], a[2], a[3])
        elif name == "Set Countdown Timer":
            self.timer = int(a[1])
        elif name == "Set Score":
            self.score[a[0]] = int(a[2])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name

    def cycle(self, n=1):
        for _ in range(n):
            for me in self.players:
                done = []
                for t in self.mine[me]:
                    if me in self.ended:
                        break
                    conds, acts = t
                    if all(self.cond(me, *c) for c in conds):
                        for c in acts:
                            self.act(me, *c)
                        if not any(c[0] == "Preserve Trigger" for c in acts):
                            done.append(t)
                if done:
                    self.mine[me] = [t for t in self.mine[me] if not any(t is x for x in done)]

    def run_round(self, kill=()):
        """카운트다운을 0 으로 두고 라운드 하나를 연다. kill 에 적은 사람의 길만 바로 비운다."""
        self.timer = 0
        for _ in range(300):
            self.cycle()
            for p in kill:
                self.kills[f"Player {p}"] += self.take("Player 7", "Men", f"P{p} arena")

    def step(self, p, pad, unit=None):
        """유닛 하나를 자리로 걸어 보낸다."""
        who, unit = f"Player {p}", unit or self.boss
        at = next(k for k, n in self.units.items() if n and k[0] == who and k[1] == unit)
        self.units[at] -= 1
        self.units[who, unit, f"P{p} {pad}"] += 1


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class RecipeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = config()

    def world(self, **kw):
        w = World(self.cfg, **kw)
        w.cycle()
        return w

    def test_draw_pays_once_and_hits_every_slot(self):
        w, seen = self.world(), collections.Counter()
        unit = {d["unit"]: r for r, d in self.cfg.roles["defenders"].items()}
        for _ in range(400):
            w.ore["Player 1"] = 25
            before = w.units.copy()
            w.step(1, "draw"); w.cycle(5)
            self.assertEqual(w.ore["Player 1"], 25 - self.cfg.rules["draw_cost"])
            new = [k[1] for k in w.units if k[1] in unit and w.units[k] > before[k]]
            self.assertEqual(len(new), 1)
            seen[unit[new[0]]] += 1
        self.assertEqual(set(seen), set(self.cfg.roles["draw_slots"]))
        for role, n in collections.Counter(self.cfg.roles["draw_slots"]).items():
            self.assertAlmostEqual(seen[role] / 400, n / 8, delta=.08)

    def test_draw_without_money_only_bounces(self):
        w = self.world()
        w.ore["Player 1"] = self.cfg.rules["draw_cost"] - 1
        w.step(1, "draw"); w.cycle(3)
        self.assertEqual(w.ore["Player 1"], self.cfg.rules["draw_cost"] - 1)
        self.assertEqual(w.count("Player 1", w.boss, "P1 home"), 1)
        self.assertEqual(w.count("Player 1", "Men", "Anywhere"), 1)

    def test_pick_and_sell(self):
        w = self.world()
        for i, role in enumerate(self.cfg.roles["direct_picks"]):
            d = self.cfg.roles["defenders"][role]
            w.ore["Player 1"] = 50
            w.step(1, f"pick{i}"); w.cycle(3)
            self.assertEqual(w.count("Player 1", d["unit"], "P1 out"), 1)
            w.step(1, "sell", d["unit"]); w.cycle(3)
            self.assertEqual(w.count("Player 1", d["unit"], "Anywhere"), 0)
            self.assertEqual(w.ore["Player 1"], 50 - self.cfg.rules["pick_cost"] + d["refund"])

    def test_every_merge_exact_only(self):
        unit = {r: d["unit"] for r, d in self.cfg.roles["defenders"].items()}
        for m in self.cfg.roles["merges"]:
            for extra in (0, 1):
                w = self.world()
                for k, n in m["needs"].items():
                    w.units["Player 1", unit[k], "P1 merge"] = n
                if extra:
                    w.units["Player 1", w.boss, "P1 home"] = 0
                    w.units["Player 1", w.boss, "P1 merge"] = 1
                w.cycle(2)
                self.assertEqual(w.count("Player 1", unit[m["result"]], "P1 out"), 1 - extra, m)
                self.assertEqual(w.count("Player 1", "Men", "P1 merge"), extra * (sum(m["needs"].values()) + 1))

    def test_win_only_after_last_round_is_cleared(self):
        w = self.world(seated=(1, 3))
        n = len(self.cfg.rules["rounds"])
        for i in range(1, n + 1):
            w.run_round(kill=(1, 3))
            self.assertEqual(w.deaths["Player 8", _build.V_ROUND], i)
            self.assertEqual(w.ended, {"Player 1": "Victory", "Player 3": "Victory"} if i == n else {})
        total = sum(r["count"] for r in self.cfg.rules["rounds"])
        self.assertEqual(w.kills["Player 1"], total)
        want = (self.cfg.rules["start_ore"] + self.cfg.rules["round_income"] * (n - 1)
                + sum(k["ore"] for k in self.cfg.rules["kill_rewards"] if k["kills"] <= total))
        self.assertEqual(w.ore["Player 1"], want)
        # 빈 자리에는 적이 나오지 않는다
        self.assertEqual(w.count("Player 7", "Men", "P2 arena"), 0)

    def test_pileup_loses_only_that_player(self):
        w = self.world(seated=(1, 2))
        for _ in range(4):
            w.run_round(kill=(2,))
        self.assertEqual(w.ended, {"Player 1": "Defeat"})
        self.assertEqual(w.count("Player 7", "Men", "P1 arena"), 0)

    def test_timeout_with_enemy_left_loses(self):
        w = self.world()
        n = len(self.cfg.rules["rounds"])
        for i in range(1, n + 1):
            w.run_round(kill=() if i == n else (1,))
        self.assertEqual(w.ended, {})
        w.timer = 0; w.cycle()
        self.assertEqual(w.ended, {"Player 1": "Defeat"})

    def test_bad_values_are_refused(self):
        for bad, word in (("t1a=Fenix (Zealot)", "사거리"), ("r3=Zerg Mutalisk", "나는"),
                          ("r3=Protoss Dark Templar", "숨어"), ("t1b=Terran Marine", "같은 유닛"),
                          ("zz=Terran Marine", "모르는 역할"), ("t1a=Protoss Reaver", "무기"),
                          ("t3a=Terran Siege Tank (Siege Mode)", "걸어"), ("t3a=Siege Tank Turret (Tank Mode)", "걸어"),
                          ("t2a=Protoss Scarab", "걸어")):
            with self.subTest(bad), self.assertRaisesRegex(_build.CliError, word):
                config("--unit", bad)


    def test_techs_follow_the_units(self):
        """유닛을 바꾸면 여는 기술과 스팀팩 안내도 따라 바뀐다."""
        none = ("--unit", "t1a=Hunter Killer (Hydralisk)", "--unit", "t3b=Fenix (Dragoon)")
        for argv, want in (((), {_build.STIM}), (none, set()),
                           (("--unit", "t2a=Sarah Kerrigan (Ghost)"), {_build.STIM, _build.LOCKDOWN}),
                           (("--unit", "t2a=Sarah Kerrigan (Ghost)", "--unit", "r1=Terran Medic", "--unit",
                             "r8=Zerg Drone"), {_build.STIM}),
                           ((*none, "--unit", "t2b=Zerg Lurker"), {_build.BURROW})):
            with self.subTest(argv):
                cfg = config(*argv)
                self.assertEqual(cfg.open_techs(), want)
                shown = "\n".join(_build.triggers(cfg))
                self.assertEqual("스팀팩" in shown, _build.STIM in want)
                if _build.STIM in want:
                    self.assertIn(cfg.stim_names(), shown)


def example(cfg, name):
    path = os.path.join(_build.HERE, "examples", name)
    return _build.load_extra(cfg, path + ".txt", path + ".json")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class ExtraTest(unittest.TestCase):
    """골격 위에 얹어도 기본 진행이 그대로인가."""

    def finish(self, cfg, extra=()):
        w = World(cfg, extra=extra)
        w.cycle()
        for i in range(1, len(cfg.rules["rounds"]) + 1):
            self.assertEqual(w.ended, {}, i)
            w.run_round(kill=(1,))
        self.assertEqual(w.ended, {"Player 1": "Victory"})
        return w

    def test_one_more_round_row(self):
        cfg = config()
        cfg.rules["rounds"].insert(9, {"id": "r11", "unit": "Zerg Drone", "count": 15, "hp": 1200})
        _build.check(cfg)
        base = self.finish(config())
        more = self.finish(cfg)
        self.assertEqual(more.kills["Player 1"], base.kills["Player 1"] + 15)
        self.assertEqual(more.ore["Player 1"], base.ore["Player 1"] + cfg.rules["round_income"])

    def test_bonus_boss_pays_once(self):
        cfg = config()
        base, more = self.finish(cfg), self.finish(cfg, example(cfg, "bonus-boss")[0])
        self.assertEqual(more.ore["Player 1"], base.ore["Player 1"] + 40)
        self.assertEqual(more.kills["Player 1"], base.kills["Player 1"] + 1)

    def test_tier2_shop(self):
        cfg = config()
        w = World(cfg, extra=example(cfg, "tier2-shop")[0])
        w.cycle()
        for ore, left, got in ((45, 5, 1), (39, 39, 1)):
            w.ore["Player 1"] = ore
            w.step(1, "shop2"); w.cycle(3)
            self.assertEqual((w.ore["Player 1"], w.count("Player 1", cfg.unit_of("t2c"), "P1 out")), (left, got))
        self.finish(cfg, example(cfg, "tier2-shop")[0])

    def test_clashing_extras_are_refused(self):
        cfg = config()
        with tempfile.TemporaryDirectory() as tmp:
            for body, word in (({"locations": [{"name": "P1 out", "box": [0, 0, 1, 1]}]}, "이미 있는"),
                               ({"unit_settings": [{"unit": cfg.unit_of("r1"), "hp": 5}]}, "이미 씁니다"),
                               ({"sprites": []}, "모르는 항목")):
                path = os.path.join(tmp, "x.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(body, f)
                with self.assertRaisesRegex(_build.CliError, word):
                    _build.load_extra(cfg, None, path)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class MapTest(unittest.TestCase):
    """맵을 실제로 만들어 다시 읽는다."""

    def make(self, tmp, cfg, extra=((), None)):
        out = os.path.join(tmp, "m.scx")
        cli = _build.build(cfg, out, extra)
        self.assertTrue(cli.roundtrip())
        chk = os.path.join(tmp, "m.chk")
        cli.run("chk", out, chk)
        with open(chk, "rb") as f:
            raw, pos, sections = f.read(), 0, {}
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            sections[tag.decode("latin1")] = raw[pos + 8:pos + 8 + size]
            pos += 8 + size
        text = cli.trigger_text()
        self.assertEqual(len(re.findall(r"^Trigger\(", text, re.M)), len(_build.triggers(cfg)) + len(extra[0]))
        self.assertLessEqual({"PUNI", "PUPx", "PTEx"}, set(sections))   # 옛 판본용 UPGR·PTEC 는 없어도 된다
        for tag, (off, total) in _build.LOCKED.items():
            if tag not in sections:
                continue
            want, n = bytearray(b"\0" * off + b"\1" * (total - off)), _build.TECHS.get(tag, 0)
            for t in cfg.open_techs() if n else ():
                for p in range(4):          # 사람 칸에서만 쓸 수 있고 연구가 끝나 있다
                    want[p * n + t] = want[12 * n + p * n + t] = 1
                    want[26 * n + p * n + t] = 0
            self.assertEqual(sections[tag], bytes(want), tag)
        return cli, sections, text

    @staticmethod
    def strings(sections):
        t = sections.get("STRx") or sections["STR "]
        f, w = ("I", 4) if "STRx" in sections else ("H", 2)
        n = struct.unpack_from("<" + f, t)[0]
        return {t[o:].split(b"\0")[0].decode("utf-8") for o in struct.unpack_from(f"<{n}{f}", t, w)}

    def test_every_korean_word_comes_from_theme(self):
        """테마의 모든 글에 표시를 붙이면, 표시 없는 한글이 맵에 하나도 없어야 한다."""
        def mark(x):
            if isinstance(x, str):
                return "§" + x if x else x
            return {k: mark(v) for k, v in x.items()} if isinstance(x, dict) else [mark(v) for v in x]
        cfg = config()
        cfg.theme = mark(cfg.theme)
        with tempfile.TemporaryDirectory() as tmp:
            _, sections, _ = self.make(tmp, cfg)
            lines = [ln for s in self.strings(sections) for ln in s.splitlines() if re.search("[가-힣]", ln)]
            self.assertGreater(len(lines), 60)
            self.assertEqual([ln for ln in lines if "§" not in ln], [])
            self.assertEqual([ln for ln in lines if "{" in ln], [])

    def test_swapped_map_leaves_nothing_behind(self):
        cfg0 = config()
        cfg = config("--unit", "t1c=Sarah Kerrigan (Ghost)", "--unit", "r3=Zerg Drone")
        cfg.theme = copy.deepcopy(cfg.theme)
        cfg.theme["title"] = "바꾼 제목"
        with tempfile.TemporaryDirectory() as tmp:
            cli, sections, text = self.make(tmp, cfg)
            for old in ("Terran Vulture", "Terran Firebat"):
                self.assertNotIn(f'"{old}"', text)
            everything = "\n".join(self.strings(sections))
            for old in (cfg0.name("t1c"), cfg0.name("r3"), cfg0.theme["title"]):
                self.assertNotIn(old, everything)
            for new in ("바꾼 제목", "영웅 고스트", "드론"):
                self.assertIn(new, everything)
            self.assertNotIn("Terran Vulture", cli.run("unit", "list", cli.path))
            unix = sections["UNIx"]
            for r, times in (("t1a", 3), ("t3b", 5)):       # 체력이 곧 스팀팩 횟수다
                u = cfg.stats[cfg.unit_of(r)]["id"]
                self.assertEqual(struct.unpack_from("<I", unix, 228 + u * 4)[0] / 256, 10 * (times + 1))
            for r in cfg.roles["defenders"]:
                w = cfg.weapon(r)
                self.assertEqual(struct.unpack_from("<H", unix, 3648 + w["weapon"] * 2)[0], w["damage"], r)
            drone = cfg.stats["Zerg Drone"]["id"]
            self.assertEqual(unix[drone], 0)          # 기본값 끔
            self.assertEqual(struct.unpack_from("<I", unix, 228 + drone * 4)[0] / 256, cfg.rules["rounds"][2]["hp"])

    def test_map_with_extras(self):
        cfg = config()
        a, b = example(cfg, "bonus-boss"), example(cfg, "tier2-shop")
        objects = {k: a[1][k] + b[1][k] for k in a[1]}
        with tempfile.TemporaryDirectory() as tmp:
            cli, _, text = self.make(tmp, cfg, (a[0] + b[0], objects))
            self.assertIn('"P4 shop2"', text)
            self.assertIn("P4 shop2", cli.run("location", "list", cli.path))

if __name__ == "__main__":
    unittest.main()
