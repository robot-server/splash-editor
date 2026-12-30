#!/usr/bin/env python3
"""square-defense 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 돈다.

    python3 test_recipe.py            # 땅을 칠하지 않는 검사 (1분 안쪽)
    python3 test_recipe.py --maps     # 맵까지 만들어 본다 (몇 분)

트리거 글을 그대로 읽어 돌리는 작은 해석기로 결제·보상·탈락·승리를 확인한다. 게임 엔진이 아니다.
유닛이 걷고 쏘는 것은 흉내 내지 않는다.
"""
import collections
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import _build  # noqa: E402
import balance  # noqa: E402
import core  # noqa: E402
import design  # noqa: E402
import land  # noqa: E402
from design import CliError, scmap  # noqa: E402

READY = bool(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"))
MAPS = "--maps" in sys.argv
EXAMPLES = [os.path.join(HERE, "examples", f) for f in sorted(os.listdir(os.path.join(HERE, "examples"))) if f.endswith(".json")]


def load(change=None, which=0, units=(), sets=()):
    """예시 설계를 메모리에서 고쳐 읽는다."""
    data = design.read(EXAMPLES[which])
    if change:
        change(data)
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        return design.load(f.name, units, sets)


DEADLINE = os.path.join(HERE, "examples", "options", "desert-hill-deadline.json")      # 첫 예시에 얹는 선택 항목


def hurried(change=None):
    """첫 예시에 기한 있는 보스를 켠다. change 는 options.boss_deadline 을 고친다."""
    def on(d):
        d["options"] = design.read(DEADLINE)["options"]
        if change:
            change(d["options"]["boss_deadline"])
    return load(on)


class World:
    """플레이어 차례로, 위에서 아래로 트리거를 돌린다. 앉은 사람과 컴퓨터만 돈다."""

    def __init__(self, des, seated=(1,), seed=0):
        self.des, self.rng, self.seated, self.V = des, random.Random(seed), seated, core.slots(des)
        self.units = collections.Counter()
        for c, s in enumerate(des.land["shops"], 1):
            for p in s["people"]:
                self.units[f"Player {p}", des.crew["runner"], f"S{c}-home"] = 1
                self.units[f"Player {p}", des.crew["broker"], f"S{c}-desk"] = 1
                for b in des.buildings():
                    self.units[f"Player {p}", b, "yard"] = 1
        self.deaths, self.ore, self.kills = collections.Counter(), collections.Counter(), collections.Counter()
        self.switch, self.timer, self.elapsed = {}, 0, 0
        self.said, self.ended, self.spent = collections.defaultdict(list), {}, set()
        self.players = [f"Player {p}" for p in (*seated, 8)]
        self.trigs = []
        for i, t in enumerate(core.triggers(des)):
            head, conds, acts = re.fullmatch(r"\s*Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*)\}\s*", t, re.S).groups()
            acts = self.calls(acts)
            if acts[0][0] != "Wait":
                self.trigs.append((i, re.findall(r'"([^"]+)"', head), self.calls(conds), acts))

    @staticmethod
    def calls(text):
        return [(name, [a.strip().strip('"') for a in re.findall(r'\s*"[^"]*"|[^,]+', args) if a.strip()])
                for name, args in re.findall(r"^\t([\w ]+)\((.*?)\);$", text, re.S | re.M)]

    def count(self, who, unit, where=None):
        return sum(n for (o, u, at), n in self.units.items() if o == who and unit in ("Any unit", u) and self.inside(where, at))

    @staticmethod
    def inside(where, at):
        return where in (None, "Anywhere", at) or (where.endswith("-zone") and at.startswith(where[:2]) and "way" in at)

    def cond(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        if name == "Always":
            return True
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        have = {"Bring": lambda: self.count(*a[:3]), "Command": lambda: self.count(*a[:2]), "Accumulate": lambda: self.ore[a[0]],
                "Deaths": lambda: self.deaths[a[0], a[1]], "Kill": lambda: self.kills[a[0], a[1]],
                "Countdown Timer": lambda: self.timer, "Elapsed Time": lambda: self.elapsed}[name]()
        how, n = (a[1], a[2]) if name == "Accumulate" else a[-2:]
        return {"At least": have >= int(n), "At most": have <= int(n), "Exactly": have == int(n)}[how]

    def take(self, who, unit, where=None, limit=None):
        got = 0
        for key in list(self.units):
            if key[0] == who and unit in ("Any unit", key[1]) and self.inside(where, key[2]):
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
        elif name == "Remove Unit":
            self.take(a[0], a[1])
        elif name == "Remove Unit At Location":
            self.take(a[0], a[1], a[3], None if a[2] == "All" else int(a[2]))
        elif name == "Set Resources":
            self.ore[a[0]] = put(self.ore[a[0]], a[1], a[2])
        elif name == "Set Deaths":
            self.deaths[a[0], a[1]] = put(self.deaths[a[0], a[1]], a[2], a[3])
        elif name == "Set Countdown Timer":
            self.timer = int(a[1])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Display Text Message":
            self.said[me].append(a[-1])
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name

    def cycle(self, n=1):
        for _ in range(n):
            for me in self.players:
                for i, owners, conds, acts in self.trigs:
                    if me in self.ended or me not in owners or (i, me) in self.spent:
                        continue
                    if all(self.cond(me, *c) for c in conds):
                        for c in acts:
                            self.act(me, *c)
                        if acts[-1][0] != "Preserve Trigger":
                            self.spent.add((i, me))

    def seconds(self, s):
        for _ in range(round(s / design.PASS)):
            self.elapsed += design.PASS
            self.timer = max(0, self.timer - design.PASS / design.TIMER)
            self.cycle()

    def go(self, kind, i, p=1):
        """사는 유닛을 i번째 비콘에 올린다."""
        c = next(c for c, s in enumerate(self.des.land["shops"], 1) if p in s["people"])
        role = {"shop": "runner", "vendor": "broker"}.get(kind) or self.des.trade[i - 1]["ticket"]
        unit = self.des.crew[role]
        self.take(f"Player {p}", unit, None, 1)
        self.units[f"Player {p}", unit, f"S{c}-{kind}{i}"] += 1
        self.cycle()

    def foes(self, p=1):
        return self.count("Player 8", "Any unit", f"{p}-zone")

    def clear(self, p=1):
        for key in list(self.units):
            if key[0] == "Player 8" and key[2].startswith(f"{p}-"):
                self.kills[f"Player {p}", key[1]] += self.units[key]
                self.kills[f"Player {p}", "Men"] += self.units[key]
                self.units[key] = 0


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.all = [load(which=i) for i in range(len(EXAMPLES))]

    def test_buy_and_poor(self):
        for des in self.all:
            for i, (role, d) in enumerate(des.shop.items(), 1):
                w = World(des); w.cycle(2)
                before = w.ore["Player 1"]
                w.go("shop", i)
                self.assertEqual(w.ore["Player 1"], before - d["price"], role)
                self.assertEqual(w.count("Player 1", d["unit"], "1-in"), 1, role)
                w.ore["Player 1"] = d["price"] - 1
                w.go("shop", i)
                self.assertEqual(w.ore["Player 1"], d["price"] - 1)
                self.assertEqual(w.count("Player 1", d["unit"]), 1, "돈이 모자라면 안 사진다")
                self.assertEqual(w.count("Player 1", des.crew["runner"]), 1, "사는 유닛은 늘 돌아온다")

    def test_first_unit_picks_building(self):
        for des in self.all:
            for i, role in enumerate(des.shop, 1):
                w = World(des); w.cycle(2); w.go("shop", i); w.cycle(2)
                left = [b for b in des.buildings() if w.count("Player 1", b)]
                self.assertEqual(left, [des.building(role)], role)

    def test_trades(self):
        for des in self.all:
            lucky = set()
            for i, t in enumerate(des.trade, 1):
                for seed in range(24):
                    w = World(des, seed=seed); w.cycle(2)
                    need, before = t.get("need", 1), w.ore["Player 1"]
                    unit = des.crew[t["ticket"]]
                    if need > 1:                               # 모자라면 그대로 둔다
                        w.units["Player 1", unit, f"S1-trade{i}"] = need - 1
                        w.cycle()
                        self.assertEqual(w.count("Player 1", unit), need - 1)
                        self.assertEqual(w.ore["Player 1"], before)
                        w.take("Player 1", unit)
                    w.units["Player 1", unit, f"S1-trade{i}"] = need
                    w.cycle()
                    self.assertEqual(w.count("Player 1", unit), 0)
                    got = w.ore["Player 1"] - before if "ore" in t else w.count("Player 1", des.heroes[t["hero"]]["unit"])
                    base, extra = (t["ore"], t["bonus"]) if "ore" in t else (t["count"], t.get("bonus", 1))
                    self.assertIn(got, (base, base + extra))
                    lucky.add(got > base)
            self.assertEqual(lucky, {False, True})

    def test_vendor(self):
        des = self.all[0]
        for i, v in enumerate(des.vendor, 1):
            w = World(des); w.cycle(2)
            w.ore["Player 1"] = v["price"]
            w.go("vendor", i)
            self.assertEqual((w.ore["Player 1"], w.count("Player 1", des.crew[v["ticket"]])), (0, 1))

    def test_kill_rewards(self):
        for des in self.all:
            w = World(des); w.cycle(2)
            before = w.ore["Player 1"]
            w.kills["Player 1", "Men"] = 10 ** 6
            w.cycle(2)
            gifts = des.rewards().values()
            self.assertEqual(w.ore["Player 1"] - before, sum(g for g, _ in gifts))
            for t in ("small", "big"):
                self.assertEqual(w.count("Player 1", des.crew[t]), sum(ts.count(t) for _, ts in gifts))

    def test_whole_game(self):
        """잡으면 끝까지 가서 이기고, 안 잡으면 쌓여서 지고, 마지막에 남기면 진다."""
        for des in self.all:
            last = len(des.rounds)
            w = World(des, seated=(1, 2)); w.cycle(1)
            w.seconds(des.rules["prep_seconds"] + 1)
            came = 0
            for n in range(1, last + 1):
                self.assertEqual(w.deaths["Player 8", w.V["round"]], n)
                while w.deaths["Player 8", w.V["round"]] == n and not w.ended:    # 다 쌓이기 전에 나눠 잡는다
                    w.seconds(7)
                    came += w.foes(1)
                    w.clear(1); w.clear(2)
            w.cycle(3)
            self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Victory"})
            self.assertEqual(came, sum(des.total(n) + ("boss" in des.round(n)) for n in range(1, last + 1)))
            alone = World(des); alone.cycle(1)                       # 혼자, 아무것도 안 함
            alone.seconds(des.rules["prep_seconds"] + sum(des.round(n)["seconds"] for n in range(1, 5)))
            self.assertEqual(alone.ended.get("Player 1"), "Defeat")
            late = World(des); late.cycle(1)
            late.deaths["Player 8", late.V["round"]] = last
            late.elapsed, late.timer = 99, 0
            late.units["Player 8", "Zerg Zergling", "1-way0"] = 1
            late.cycle(3)
            self.assertEqual(late.ended.get("Player 1"), "Defeat")

    def test_one_falls_other_plays_on(self):
        des = self.all[0]
        w = World(des, seated=(1, 2)); w.cycle(1); w.seconds(4)
        w.units["Player 8", "Zerg Zergling", "1-way0"] = des.rules["stack_limit"]
        w.cycle(3)
        self.assertEqual(w.ended, {"Player 1": "Defeat"})
        self.assertEqual(w.foes(1), 0)
        w.seconds(des.rules["prep_seconds"] + 5)
        self.assertEqual(w.foes(1), 0, "진 사람 자리에는 더 안 나온다")
        self.assertGreater(w.foes(2), 0)

    def test_every_text_comes_from_design(self):
        """모든 글에 표시를 붙이면 맵 안의 한글 글에 표시가 빠진 것이 없어야 한다."""
        def mark(v):
            return {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else "◆" + v
        for i in range(len(EXAMPLES)):
            des = load(lambda d: d.update(text=mark(d["text"])), i)
            for s in re.findall(r'"([^"]*)"', "\n".join(core.triggers(des))):
                if re.search("[가-힣]", s):
                    for line in s.split("\\r\\n"):
                        self.assertIn("◆", line, s)

    def test_no_raw_particles(self):
        for des in self.all:
            text = "\n".join(core.triggers(des))
            self.assertNotRegex(text, r"을\(를\)|이\(가\)|은\(는\)|\(으\)로|와\(과\)|[{}]\w+[}]")

    def test_buttons(self):
        """여는 업그레이드는 파는 유닛이 쓰는 것뿐이고, 유닛을 바꾸면 따라 바뀐다."""
        self.assertEqual(self.all[0].upgrades(), [7, 8, 11])
        self.assertEqual(self.all[1].upgrades(), [8, 11, 13])
        des = load(lambda d: d["foes"]["g10"].update(unit="Tassadar (Templar)"), units=["ghost=Protoss Dragoon"])
        self.assertIn(13, des.upgrades())
        self.assertIn("Protoss Forge", des.buildings())

    def test_one_more_round_and_item(self):
        """목록에 하나 더하면 코드를 고치지 않아도 들어간다."""
        old, new = load(which=1), load(grow, 1)
        self.assertEqual(len(new.rounds), len(old.rounds) + 1)
        self.assertIn("Terran Engineering Bay", new.buildings())
        w = World(new); w.cycle(2); w.go("shop", len(new.shop)); w.cycle(2)
        self.assertEqual(w.count("Player 1", "Sarah Kerrigan (Ghost)", "1-in"), 1)
        self.assertEqual([b for b in new.buildings() if w.count("Player 1", b)], ["Terran Engineering Bay"])


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Deadline(unittest.TestCase):
    """선택 항목: 기한 있는 보스."""

    @classmethod
    def setUpClass(cls):
        cls.des, cls.plain = hurried(), load()

    def start(self, n, seated=(1, 2)):
        """n 라운드가 막 열린 판."""
        w = World(self.des, seated); w.cycle(1); w.seconds(4)
        w.deaths["Player 8", w.V["round"]], w.timer = n - 1, 0
        for p in seated:
            w.deaths[f"Player {p}", w.V["seen"]] = n - 1
        w.said.clear(); w.cycle(2)
        self.assertEqual(w.deaths["Player 8", w.V["round"]], n)
        return w

    def sweep(self, w, p, boss=True):
        """p 의 구역에서 적을 치운다. boss=False 면 보스만 남긴다."""
        keep = {k: n for k, n in w.units.items() if not boss and k[1] == self.boss and k[2].startswith(f"{p}-")}
        for k in keep:
            w.units[k] = 0
        w.clear(p)
        w.units.update(keep)

    def play_out(self, w, n, leave=()):
        """n 라운드를 끝까지. leave 에 적은 사람은 보스를 남긴다."""
        self.boss = self.des.foes[self.des.due()[n]]["unit"]
        while w.deaths["Player 8", w.V["round"]] == n and w.elapsed < 9999:
            w.seconds(5)
            for p in (1, 2):
                self.sweep(w, p, p not in leave)
        w.cycle(3)

    def test_off_is_the_same(self):
        """options 가 없거나 비어 있으면 트리거도 적도 그대로다. 켠 맵은 거기에 더한 것뿐이다."""
        empty = load(lambda d: d.update(options={}))
        plain, on = core.triggers(self.plain), core.triggers(self.des)
        self.assertEqual(core.triggers(empty), plain)
        self.assertEqual((empty.foes, empty.rounds), (self.plain.foes, self.plain.rounds))
        state = core.slots(self.plain)["state"]
        late = [f'"Player {p}", "{state}", {how}, {core.LATE})' for p in range(1, self.plain.people + 1) for how in ("Exactly", "Set To")]
        self.assertFalse([t for t in plain if any(x in t for x in late)], "끄면 상태 5 를 쓰지 않는다")
        people, due, warn = self.des.people, len(self.des.due()), len(self.des.deadline["warn_at"])
        self.assertEqual(len(on) - len(plain), due * people + due * (1 + warn * people) + people)
        self.assertEqual(core.slots(self.des), core.slots(self.plain), "새 죽음 수 칸을 쓰지 않는다")
        self.assertEqual(self.des.data["foes"], self.plain.data["foes"], "설계에 적힌 값은 고치지 않는다")

    def test_only_the_late_one_falls(self):
        """시간 안에 못 잡은 사람만 떨어지고, 잡은 사람은 이어 간다."""
        for n, b in self.des.due().items():
            w = self.start(n)
            self.play_out(w, n, leave=(1,))
            self.assertEqual(w.ended, {"Player 1": "Defeat"}, n)
            self.assertIn(self.des.name(b), w.said["Player 1"][-1])
            self.assertEqual(w.deaths["Player 8", w.V["round"]], n + 1, "라운드 시계는 그대로 흐른다")
            w.seconds(6)
            self.assertEqual(w.foes(1), 0, "진 사람 구역은 비운다")
            self.assertGreater(w.foes(2), 0)

    def test_killed_in_time(self):
        for n in self.des.due():
            w = self.start(n, (1,))
            self.play_out(w, n)
            self.assertEqual(w.ended, {}, "혼자서도 잡으면 이어 간다")
            self.assertGreaterEqual(w.kills["Player 1", self.boss], 1)
            before = " ".join(w.said["Player 1"])
            self.assertNotIn("아직 살아", before, "보스가 죽었으면 재촉하지 않는다")

    def test_other_bosses_still_pile_up(self):
        """기한을 안 준 보스는 못 잡아도 쌓일 뿐이다."""
        self.des, keep = hurried(lambda o: o["bosses"].pop("boss2")), self.des
        try:
            n = next(i for i, r in enumerate(self.des.rounds, 1) if r.get("boss") == "boss2")
            self.assertNotIn(n, self.des.due())
            w = self.start(n)
            self.boss = self.des.foes["boss2"]["unit"]
            while w.deaths["Player 8", w.V["round"]] == n:
                w.seconds(5); self.sweep(w, 1, False); self.sweep(w, 2)
            w.cycle(3)
            self.assertEqual(w.ended, {})
        finally:
            self.des = keep

    def test_warned_with_the_clock_on_screen(self):
        """앞 라운드, 보스 라운드, 남은 시간을 알리고 글의 수가 화면 시계와 같다."""
        face = lambda v: f"{v // 60}:{v % 60:02}"
        w = World(self.des); w.cycle(2)
        self.assertIn(self.des.due_rounds(), " ".join(w.said["Player 1"]))
        self.assertIn(self.des.due_rounds(), core.goals(self.des))
        for n, b in self.des.due().items():
            before = self.start(n - 1, (1,))
            text = [s for s in before.said["Player 1"] if face(self.des.clock(n)) in s]
            self.assertTrue(text and self.des.name(b) in text[0], "한 라운드 앞서 보스 이름과 시간을 알린다")
            w = self.start(n, (1,))
            self.assertAlmostEqual(w.timer, self.des.clock(n), delta=1)
            self.assertTrue(any(face(self.des.clock(n)) in s for s in w.said["Player 1"]))
            self.assertIn(f"Set Countdown Timer(Set To, {self.des.clock(n)})", "\n".join(core.triggers(self.des)))
            w.said.clear()
            seen = []
            self.boss = self.des.foes[b]["unit"]
            while w.timer > 1:
                w.seconds(1); self.sweep(w, 1, False)
                for s in w.said.pop("Player 1", []):
                    if "살아" in s:
                        seen.append(s)
                        left = min(self.des.deadline["warn_at"], key=lambda v: abs(v - w.timer))
                        self.assertIn(face(left), s); self.assertAlmostEqual(w.timer, left, delta=2)
            self.assertEqual(len(seen), len(self.des.deadline["warn_at"]), "한 번씩만 알린다")

    def test_judge_before_the_clock_moves_on(self):
        text = core.triggers(self.des)
        judge = [i for i, t in enumerate(text) if f"Set To, {core.LATE})" in t and "Bring(" in t]
        move = [i for i, t in enumerate(text) if "Set Countdown Timer" in t and "Countdown Timer(At most, 0)" in t]
        self.assertEqual(len(judge), len(self.des.due()) * self.des.people)
        self.assertLess(max(judge), min(move))

    def test_texts_come_from_options(self):
        def mark(o):
            o["text"] = {k: "◆" + v for k, v in o["text"].items()}
        have = {s for t in core.triggers(self.plain) for s in re.findall(r'"([^"]*)"', t)}
        for s in {s for t in core.triggers(hurried(mark)) for s in re.findall(r'"([^"]*)"', t)} - have:
            self.assertIn("◆", s)
            self.assertNotRegex(s, r"을\(를\)|이\(가\)|[{}]")

    def test_refused(self):
        def no(change, word):
            with self.assertRaises(CliError) as e:
                hurried(change)
            self.assertIn(word, str(e.exception))
        no(lambda o: o["bosses"].clear(), "하나는")
        no(lambda o: o["bosses"].update(boss9={}), "bosses.boss9")
        no(lambda o: o["bosses"].update(g3={}), "bosses.g3")
        no(lambda o: o["bosses"].update(boss5={}), "마지막 라운드")
        no(lambda o: o["bosses"]["boss1"].update(time=30), "모르는 칸")
        no(lambda o: o["bosses"]["boss1"].update(hp="많이"), "정수")
        no(lambda o: o["bosses"]["boss1"].update(hp=0), "체력")
        no(lambda o: o["bosses"]["boss1"].update(seconds=20), "쉬는 시간")
        no(lambda o: o["bosses"]["boss1"].update(seconds=200), "40~130초")
        no(lambda o: o.update(warn_at=[10, 60]), "큰 것부터")
        no(lambda o: o.update(warn_at=[600]), "작은 수")
        no(lambda o: o.pop("warn_at"), "warn_at")
        no(lambda o: o["text"].pop("lost"), "text.lost")
        no(lambda o: o["text"].update(next="보스가 옵니다"), "{boss}")
        no(lambda o: o["text"].update(left="{hp} 남음 {clock}"), "못 씁니다")
        no(lambda o: o["text"].update(more="글"), "모르는 칸")
        no(lambda o: o["text"].pop("start"), "text.start")
        for wrong, word in (({"options": {"boss_dedline": {}}}, "모르는 칸"), ({"options": []}, "options")):
            with self.assertRaises(CliError) as e:
                load(lambda d: d.update(wrong))
            self.assertIn(word, str(e.exception))
        with self.assertRaises(CliError) as e:
            design.load(EXAMPLES[0], options=EXAMPLES[0])
        self.assertIn("options 칸 하나만", str(e.exception))
        with self.assertRaises(CliError) as e:
            design.load(EXAMPLES[0], sets=["foes.boss1.hp=9000"], options=DEADLINE)
        self.assertIn("options.boss_deadline.bosses.boss1.hp", str(e.exception))

    def test_measured(self):
        """켠 예시는 기준을 넘고, 물량만 보거나 보스만 보면 못 이긴다. 기한이 뜻 없거나 못 지키면 거절한다."""
        tab, got = balance.measure(self.des, 12)
        self.assertEqual(balance.judge(self.des, tab, got), [])
        for k, v in got.items():
            if k.startswith(("물량만", "보스만")):
                self.assertLessEqual(v[0], balance.BLIND, k)
        for n, (come, slain) in balance.fights(self.des, got).items():
            self.assertGreaterEqual(len(slain) / come, 1 - balance.MISS)
            self.assertLess(max(p for _, p in slain), self.des.rules["stack_limit"])
        def scale(k):
            return hurried(lambda o: [b.update(hp=round(b["hp"] * k)) for b in o["bosses"].values()])
        said = lambda des: "\n".join(balance.judge(des, *balance.measure(des, 6)))
        self.assertIn("물량만 봄", said(scale(.2)))
        self.assertIn("기한이나 쌓임", said(scale(6)))

    def test_idle_guns_still_win(self):
        """찍은 유닛이 어림보다 두 배 놀아도 깰 만해야 한다. 그렇지 않은 체력은 거절한다."""
        def slow(des):
            tab, last = balance.Table(des), len(des.rounds)
            out = {}
            for name, style in balance.styles(des).items():
                if name.startswith("찍은"):
                    rows = [balance.play(tab, 1000 + s, **style) for s in range(balance.ONESIDED)]
                    out[name] = sum(r[0] == last for r in rows) / len(rows)
            return max(out.values()) >= balance.SLACK[0] and min(out.values()) >= balance.SLACK[1]
        self.assertTrue(slow(self.des))
        hard = {"boss1": 3800, "boss2": 17000, "boss3": 77000, "boss4": 180000}      # 30% 만 논다고 볼 때만 통과하는 체력
        self.assertFalse(slow(hurried(lambda o: o.update(bosses={b: {"hp": hp} for b, hp in hard.items()}))))


def grow(d):
    """둘째 예시에 라운드 하나와 상점 품목 하나를 더한다."""
    d["foes"] |= {"extra": {"unit": "Infested Duran", "hp": 260}, "extra_air": {"unit": "Artanis (Scout)", "hp": 260}}
    d["text"]["names"] |= {"extra": "듀란", "extra_air": "정예 스카웃 편대", "ghost": "케리건"}
    d["rounds"].insert(5, {"foes": {"extra": 1, "extra_air": 1}})
    d["shop"].append({"id": "ghost", "unit": "Sarah Kerrigan (Ghost)", "price": 90, "dps": 75})
    d["land"]["shop"]["pads"]["shop"].append([32, 24.5])
    d["land"]["arena"]["yard"].append([59.5, 51])


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Refuse(unittest.TestCase):
    """최소 품질에 못 미치는 설계는 까닭을 말하고 거절한다."""

    def no(self, change, word, which=0):
        with self.assertRaises(CliError) as e:
            load(change, which)
        self.assertIn(word, str(e.exception))

    def test_core_of_the_game(self):
        self.no(lambda d: d.pop("concept"), "concept")
        self.no(lambda d: d["rounds"][3]["foes"].pop("a4"), "지상 적과 나는 적")
        self.no(lambda d: d.update(rounds=d["rounds"][:8]), "라운드")
        self.no(lambda d: d["rules"].update(kills=[{"every": 50, "ore": 20}]), "교환권")
        self.no(lambda d: d["rules"].update(stack_limit=400), "1250")

    def test_texts(self):
        self.no(lambda d: d["text"].update(won=""), "비어")
        self.no(lambda d: d["text"].update(poor="돈이 없습니다"), "{price}")
        self.no(lambda d: d["text"].update(goal=["{limt}마리"]), "못 씁니다")

    def test_units(self):
        self.no(lambda d: d["shop"][0].update(unit="Terran Medic"), "")
        self.no(lambda d: d["shop"][0].update(unit="Terran Wraith"), "나는 유닛")
        self.no(lambda d: d["foes"]["g1"].update(unit="Protoss Observer"), "")

    def test_silent_loss(self):
        """적은 값이 말없이 버려지거나 덮이는 자리가 없다."""
        self.no(lambda d: d["rounds"][4].update(hp=9999), "모르는 칸")
        self.no(lambda d: d["rounds"][4]["foes"].update(g5={"count": 1, "hp": 9}), "rounds[5번째].foes.g5")
        self.no(lambda d: d["foes"]["g2"].update(unit=d["foes"]["g1"]["unit"], hp=1500), "같은 유닛")
        self.no(lambda d: d["shop"].append({**d["shop"][0], "price": 10}), "같은 이름")
        self.no(lambda d: d["foes"].update(marine={"unit": "Zerg Drone", "hp": 5}), "같은 이름")
        self.no(lambda d: d["rules"].pop("stack_limit"), "rules.stack_limit")
        with open(EXAMPLES[0], encoding="utf-8") as f:
            text = f.read().replace('"foes": {', '"foes": {"g1": {"unit": "Zerg Zergling", "hp": 1500},', 1)
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            with self.assertRaises(CliError) as e:
                design.load(f.name)
        self.assertIn("두 번", str(e.exception))

    def test_all_groups_shown(self):
        """잘못이 여러 묶음에 있으면 한 번에 다 알린다."""
        with self.assertRaises(CliError) as e:
            load(lambda d: (d["shop"][0].update(unit="Terran Wraith"), d["rounds"][3]["foes"].pop("a4"), d["text"].update(won="")))
        for group in ("[shop]", "[rounds]", "[text]"):
            self.assertIn(group, str(e.exception))

    def test_format_table(self):
        """NOTES.md 의 형식 표와 글 칸 표가 코드와 같다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for key, shape, must, what in design.FORMAT:
            self.assertIn(f"| `{key}` | {shape} | {must} | {what} |", notes)
        for key in design.TEXTS:
            self.assertRegex(notes, rf"`{key}`|`ticket\*`|`lucky_\*`")

    def judged(self, change, which=0, runs=4):
        des = load(change, which)
        return "\n".join(balance.judge(des, *balance.measure(des, runs)))

    def test_too_easy_and_too_hard(self):
        def scale(k):
            def change(d):
                for f in d["foes"].values():
                    f["hp"] = max(1, round(f["hp"] * k))
            return change
        self.assertIn("되풀이해도", self.judged(scale(.03)))
        self.assertIn("깹니다", self.judged(scale(6)))

    def test_useless_item(self):
        self.assertIn("한 번도 고르지 않는", self.judged(lambda d: d["shop"][3].update(price=2000), runs=2))


@unittest.skipUnless(READY and MAPS, "--maps 를 붙이면 맵까지 만들어 본다")
class Maps(unittest.TestCase):
    def make(self, des, *extra, runs=0, keep=False):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = os.path.join(self.tmp.name, "m.scx")
        des.land["dress"]["area"] = 0                          # 장식은 느리고 규칙과 상관없다
        return _build.build(des, path, *extra, runs=runs, quiet=True, keep=keep), path

    def chk(self, cli):
        path = cli.path + ".chk"
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            return f.read()

    def test_broken_land(self):
        """길을 물로 끊으면 거절하고 파일을 남기지 않는다."""
        des = load()
        des.land["arena"]["paint"][0][1] = [r for r in des.land["arena"]["paint"][0][1][:1]]
        des.land["arena"]["paint"][3][1] = [[5, 5, 43, 5]]
        with self.assertRaises(CliError) as e:
            self.make(des)
        self.assertIn("길이", str(e.exception))
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_keep_rejected(self):
        """거절돼도 원하면 땅을 볼 맵을 남기되, 이름에 불합격이라고 적는다."""
        des = load()
        des.land["arena"]["way"][0][0] = 60
        with self.assertRaises(CliError):
            self.make(des, keep=True)
        self.assertEqual(os.listdir(self.tmp.name), ["m-불합격.scx"])

    def test_nobody_can_train(self):
        """생산은 막혔고, 저장한 맵의 수치가 설계와 하나라도 다르면 잡아낸다."""
        cli, _ = self.make(load())
        for change, word in ((lambda d: d["foes"]["g7"].update(hp=941), "foes.g7.hp"), (lambda d: d["foes"]["g7"].update(armor=9), "foes.g7.armor"),
                             (lambda d: d["shop"][0].update(dps=50), "shop.marine.dps"), (lambda d: d["shop"][2].update(air_dps=70), "air_dps"),
                             (lambda d: d["rules"]["upgrade"].update(ore=81), "upgrade.ore"), (lambda d: d["rules"]["upgrade"].update(levels=99), "levels"),
                             (lambda d: d["rules"].update(stim_uses=9), "stim_uses"), (lambda d: d["shop"][1].update(price=81), "트리거"),
                             (lambda d: d["rounds"][6].update(ore=61), "트리거")):
            other = load(change)
            self.assertIn(word, "\n".join(_build.compare(other, cli, core.triggers(other))))
        raw = self.chk(cli)
        at = raw.index(b"PUNI")
        self.assertFalse(any(raw[at + 8:at + 8 + 5700]))

    def test_deadline_map(self):
        """기한 있는 보스를 켠 맵이 만들어지고, 저장한 체력과 시계가 options 의 값이다."""
        des = hurried()
        cli, _ = self.make(des)
        self.assertEqual(_build.compare(des, cli, core.triggers(des)), [])
        other = hurried(lambda o: o["bosses"]["boss3"].update(hp=77001))
        self.assertIn("foes.boss3.hp", "\n".join(_build.compare(other, cli, core.triggers(other))))
        other = hurried(lambda o: o["bosses"]["boss3"].update(seconds=90))
        self.assertIn("트리거", "\n".join(_build.compare(other, cli, core.triggers(other))))

    def test_grown_map_and_extra_triggers(self):
        """라운드와 품목을 하나씩 더한 맵, 추가 트리거와 로케이션을 얹은 맵이 만들어지고 원래 트리거는 그대로다."""
        self.make(load(grow, 1))
        des = load(which=1)
        with tempfile.TemporaryDirectory() as tmp:
            more, box = os.path.join(tmp, "a.txt"), os.path.join(tmp, "a.json")
            with open(more, "w", encoding="utf-8") as f:
                f.write('Trigger("Player 1","Player 2","Player 3","Player 4","Player 5"){\nConditions:\n'
                        '\tDeaths("Player 8", "@round", At least, 5);\n\tBring("Current Player", "@runner", "secret", At least, 1);\nActions:\n'
                        '\tSet Resources("Current Player", Add, 100, ore);\n\tDisplay Text Message(Always Display, "숨은 돈 100원!");\n}\n')
            with open(box, "w", encoding="utf-8") as f:
                json.dump({"locations": [{"name": "secret", "box": [78, 110, 80, 112]}]}, f)
            cli, path = self.make(des, [more], [box])
            self.assertTrue(cli.roundtrip())
            out = path + ".txt"
            subprocess.run([os.environ["SPLASH_CLI"], "trigger", "show", path, out, "--install", os.environ["SC_INSTALL"]], check=True, capture_output=True)
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.read().count("\nTrigger(") + 1, len(core.triggers(des)) + 1)


if __name__ == "__main__":
    unittest.main(argv=[a for a in sys.argv if a != "--maps"])
