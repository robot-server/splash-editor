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
import alike  # noqa: E402
import balance  # noqa: E402
import core  # noqa: E402
import design  # noqa: E402
import items  # noqa: E402
import land  # noqa: E402
from design import CliError, scmap  # noqa: E402

READY = bool(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"))
MAPS = "--maps" in sys.argv
EXAMPLES = [os.path.join(HERE, "examples", f"{f}.json") for f in ("desert-hill", "ruins-cross", "station-deck", "crescent-isle")]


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


KIT = os.path.join(HERE, "examples", "options", "desert-hill-items.json")


def packed(change=None, deadline=False):
    """첫 예시에 들고 있다가 쓰는 물건을 켠다. change 는 options.items 를 고친다."""
    def on(d):
        d["options"] = {**design.read(KIT)["options"], **(design.read(DEADLINE)["options"] if deadline else {})}
        if change:
            change(d["options"]["items"])
    return load(on)


def hurried(change=None):
    """첫 예시에 기한 있는 보스를 켠다. change 는 options.boss_deadline 을 고친다."""
    def on(d):
        d["options"] = design.read(DEADLINE)["options"]
        if change:
            change(d["options"]["boss_deadline"])
    return load(on)


class World:
    """플레이어 차례로, 위에서 아래로 트리거를 돌린다. 앉은 사람과 컴퓨터만 돈다.
    게임처럼 빈자리, 끝난 사람, 나간 사람, P9~P12 를 가리키는 액션은 무시한다(OpenBW 의 trigger_players_pred).
    그런 칸의 데스 값을 읽으면 0 이다. stale 이면 마지막 값이 그대로 읽힌다. 둘 다 견뎌야 한다."""

    def __init__(self, des, seated=(1,), seed=0, stale=False):
        self.stale, self.gone, self.ignored = stale, set(), collections.Counter()
        self.des, self.rng, self.seated, self.V = des, random.Random(seed), seated, core.slots(des)
        self.units = collections.Counter()
        for c, s in enumerate(des.land["shops"], 1):
            for p in s["people"]:
                self.units[f"Player {p}", des.crew["runner"], f"S{c}-home"] = 1
                if "broker" in des.crew:
                    self.units[f"Player {p}", des.crew["broker"], f"S{c}-desk"] = 1
                for b in [*des.buildings(), *des.around(des.buildings())]:
                    self.units[f"Player {p}", b, "yard"] = 1
        self.deaths, self.ore, self.kills = collections.Counter(), collections.Counter(), collections.Counter()
        self.switch, self.timer, self.elapsed, self.changed = {}, 0, 0, []
        self.said, self.ended, self.spent = collections.defaultdict(list), {}, set()
        self.players = [f"Player {p}" for p in (*seated, 8)]
        self.trigs = []
        for i, t in enumerate(core.triggers(des)):
            head, conds, acts = re.fullmatch(r"\s*Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*)\}\s*", t, re.S).groups()
            acts = self.calls(acts)
            if acts[0][0] != "Wait":
                self.trigs.append((i, re.findall(r'"([^"]+)"', head), self.calls(conds), acts))
        self.mine = {me: [(i, c, a) for i, who, c, a in self.trigs if me in who] for me in self.players}

    @staticmethod
    def calls(text):
        return [(name, [a.strip().strip('"') for a in re.findall(r'\s*"[^"]*"|[^,]+', args) if a.strip()])
                for name, args in re.findall(r"^\t([\w ]+)\((.*?)\);$", text, re.S | re.M)]

    def count(self, who, unit, where=None):
        return sum(n for (o, u, at), n in self.units.items() if o == who and unit in ("Any unit", u) and self.inside(where, at))

    @staticmethod
    def inside(where, at):
        return where in (None, "Anywhere", at) or (re.search(r"-(zone|item\d)$", where) is not None and at.startswith(where[:2]) and "way" in at)

    def here(self, who):
        """트리거가 가리킬 수 있는 플레이어인지."""
        return who in self.players and who not in self.ended and who not in self.gone

    def leave(self, p):
        """도중에 나간다. 트리거가 멈추고 유닛은 중립이 된다."""
        self.gone.add(f"Player {p}")
        self.neutral(f"Player {p}")

    def neutral(self, who):
        for k in [k for k in self.units if k[0] == who]:
            self.units["Player 12", k[1], k[2]] += self.units.pop(k)

    def cond(self, me, name, a):
        a = [me if x == "Current Player" else x for x in a]
        if name in ("Bring", "Command", "Accumulate", "Deaths", "Kill") and not self.here(a[0]) and not (name == "Deaths" and self.stale):
            how, n = (a[1], a[2]) if name == "Accumulate" else a[-2:]
            return {"At least": 0 >= int(n), "At most": 0 <= int(n), "Exactly": int(n) == 0}[how]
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
        if name in ("Create Unit", "Move Unit", "Remove Unit", "Remove Unit At Location", "Set Resources", "Set Deaths", "Kill Unit At Location",
                    "Modify Unit Hit Points", "Modify Unit Energy") and not self.here(a[0]):
            self.ignored[name, a[0]] += 1
            return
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
        elif name == "Kill Unit At Location":            # 킬은 아무에게도 안 간다
            self.take(a[0], a[1], a[3], int(a[2]))
        elif name in ("Modify Unit Hit Points", "Modify Unit Energy"):
            self.changed.append((a[0], a[1], int(a[2]), a[4]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
            self.neutral(me)

    def cycle(self, n=1):
        for _ in range(n):
            for me in self.players:
                for i, conds, acts in self.mine[me]:
                    if (i, me) in self.spent or not self.here(me):
                        continue
                    if all(self.cond(me, *c) for c in conds):
                        for c in acts:
                            self.act(me, *c)
                        if acts[-1][0] != "Preserve Trigger":
                            self.spent.add((i, me))
            if "Victory" in self.ended.values():           # 이긴 사람이 있으면 바퀴가 끝날 때 아직 승패가 없는 사람은 모두 진다(OpenBW 의 process_triggers)
                for who in [x for x in self.players[:-1] if self.here(x)]:
                    self.ended[who] = "Defeat"
                    self.neutral(who)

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

    def test_lines_are_up_to_the_design(self):
        """먼저 가진 계열부터 rules.upgrade.lines 개까지 강화 건물이 남는다. 1 이면 처음 산 것만, 모두면 하나도 안 없어진다."""
        for which in range(len(EXAMPLES)):
            for keep in range(1, len(load(which=which).buildings()) + 1):
                des = load(lambda d: d["text"].update(line="◆<w>{building}<d>만 <y>남았습니다."), which, sets=[f"rules.upgrade.lines={keep}"])
                all_, roles = des.buildings(), list(des.shop)
                for order in (roles, roles[::-1]):
                    w, picked = World(des), []
                    w.cycle(2)
                    for role in order:
                        w.said.clear(); w.ore["Player 1"] = 1000
                        w.go("shop", roles.index(role) + 1); w.cycle(2)
                        if des.building(role) not in picked and len(picked) < keep:
                            picked.append(des.building(role))
                        full = len(picked) == keep
                        stay = [*picked, *des.around(picked)] if full else [*all_, *des.around(all_)]
                        self.assertEqual({b for b in [*all_, *des.around(all_)] if w.count("Player 1", b)}, set(stay), (keep, role))      # 요구 건물도 함께 남거나 없어진다
                    told = [s for t in core.triggers(des) for s in re.findall(r'"(◆[^"]*)"', t)]
                    self.assertEqual(bool(told), keep < len(all_))

    def test_trades(self):
        for des in self.all:
            lucky = set()
            for i, t in enumerate(des.trade, 1):
                for seed in range(24):
                    w = World(des, seed=seed); w.cycle(2)
                    w.take("Player 1", des.crew[t["ticket"]])         # 시작할 때 받은 것은 치우고 본다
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
                    base, extra = (t["ore"], t.get("bonus", 0)) if "ore" in t else (t["count"], t.get("bonus", 1))
                    self.assertIn(got, (base, base + extra))
                    lucky.add(got > base)
            self.assertEqual(lucky, {False, True} if any(map(des.luck, des.trade)) else set())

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
            for t in des.tickets:
                self.assertEqual(w.count("Player 1", des.crew[t]), sum(ts.count(t) for _, ts in gifts) + des.rules.get("start_tickets", {}).get(t, 0))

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
            self.assertEqual(came, sum(des.total(n) + len(des.round(n)["bosses"]) for n in range(1, last + 1)))
            alone = World(des); alone.cycle(1)                       # 혼자, 아무것도 안 함
            alone.seconds(des.rules["prep_seconds"] + sum(des.round(n)["seconds"] for n in range(1, 6)))
            self.assertEqual(alone.ended.get("Player 1"), "Defeat")
            late = World(des); late.cycle(1)
            late.deaths["Player 8", late.V["round"]] = last
            late.elapsed, late.timer = 99, 0
            late.units["Player 8", des.foes[(des.round(last)["bosses"] or list(des.foes))[0]]["unit"], "1-way0"] = 1
            late.cycle(3)
            self.assertEqual(late.ended.get("Player 1"), "Defeat" if des.rules["end"] in ("clear", "boss") else "Victory")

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

    def test_colours_mark_what_matters(self):
        """값이 든 글은 문장을 통째로 칠하지 않고, 한 글의 색은 세 가지까지다(라운드 글은 적 이름과 보스가 겹쳐 넷까지). 브리핑에는 색이 없다."""
        for des in (*self.all, hurried(), packed()):
            for t in core.triggers(des):
                for s in re.findall(r'Always Display, "([^"]*)"', t):
                    self.assertLessEqual(set(re.findall(r"[\x01-\x1f]", s)), set("\x02\x03\x04\x06\x07"), s)
                    self.assertTrue(re.search(r"[\x03\x06\x07]", s), s)
                    self.assertLessEqual(len(set(re.findall(r"[\x03\x04\x06\x07]", s))), 3, s)
                    whole = re.fullmatch(r"[\x03\x06][^\x02-\x07]*", s)
                    self.assertFalse(whole and re.search(r"\d", s), s)
            for line in des.texts["briefing"]:
                self.assertNotRegex(des.plain(line, **des.common()), r"[\x01-\x1f]")
        self.assertEqual(self.all[0].text("<w>{a}<d>을(를) <w>2<d>은(는)", a="보스 아칸"), "\x04보스 아칸\x02을 \x042\x02는", "태그 뒤에서도 조사를 맞게 고른다")

    def test_prices_are_seen_before_buying(self):
        """사기 전에 값을 안다. 견본을 눌렀을 때의 이름, 시작할 때와 설계가 정한 라운드의 글, 임무 목표에 모두 있고 실제로 빠지는 돈과 같다."""
        for des in (*self.all, load(sets=["shop.marine.price=70"])):
            w = World(des); w.cycle(2)
            start = " ".join(w.said["Player 1"])
            for i, (role, d) in enumerate(des.shop.items(), 1):
                price = f"{des.cost(d)}원"
                self.assertIn(price, des.tag(role))
                self.assertTrue(price.startswith(str(d["price"])))
                self.assertIn(str(des.cost(d)), start)
                self.assertRegex(re.sub("[\x02-\x07]", "", core.goals(des)), rf"{des.name(role)}:? {d['price']}원")
                w.ore["Player 1"] = 500; w.go("shop", i)
                self.assertEqual(500 - w.ore["Player 1"], d["price"])
                self.assertIn(f"-{d['price']}원", w.said["Player 1"][-2] + w.said["Player 1"][-1])
            for v in des.vendor:
                self.assertIn(f"{v['price']}원", des.tag(v["ticket"]))
                self.assertIn(str(v["price"]), start)
            for t in des.trade:
                if "hero" in t:
                    self.assertIn(des.name(t["ticket"]), des.tag(t["hero"]), "영웅은 어느 교환권이 드는지 이름에 나온다")
                self.assertIn(des.name(t["hero"]) if "hero" in t else f"{t['ore']}원", core.goals(des))
            for n in range(1, len(des.rounds) + 1):
                w.said.clear()
                w.deaths["Player 8", w.V["round"]] = n; w.deaths["Player 1", w.V["seen"]] = n - 1
                w.cycle()
                self.assertEqual(des.price_list() in w.said["Player 1"], n in des.rules.get("price_rounds", []), n)

    def test_no_raw_particles(self):
        for des in self.all:
            text = "\n".join(core.triggers(des))
            self.assertNotRegex(text, r"을\(를\)|이\(가\)|은\(는\)|\(으\)로|와\(과\)|[{}]\w+[}]")

    def test_buttons(self):
        """여는 업그레이드는 파는 유닛이 쓰는 것뿐이고, 유닛을 바꾸면 따라 바뀐다."""
        self.assertEqual(self.all[0].upgrades(), [7, 8, 11])
        self.assertEqual(self.all[1].upgrades(), [8, 11, 13])
        self.assertEqual(self.all[2].upgrades(), [8, 9, 12, 13])
        des = load(lambda d: (d["foes"]["g10"].update(unit="Tassadar (Templar)"), d["land"]["arena"]["yard"].extend([[54, 40]] * 3)), units=["ghost=Protoss Dragoon"])
        self.assertIn(13, des.upgrades())
        self.assertIn("Protoss Forge", des.buildings())

    def test_one_more_round_and_item(self):
        """목록에 하나 더하면 코드를 고치지 않아도 들어간다."""
        old, new = load(which=1), load(grow, 1)
        self.assertEqual(len(new.rounds), len(old.rounds) + 1)
        self.assertIn("Terran Engineering Bay", new.buildings())
        w = World(new); w.cycle(2); w.go("shop", len(new.shop)); w.cycle(2)
        self.assertEqual(w.count("Player 1", "Sarah Kerrigan (Ghost)", "1-in"), 1)
        self.assertEqual([b for b in new.buildings() if w.count("Player 1", b)], new.buildings(), "새 계열의 건물도 함께 남는다")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Seats(unittest.TestCase):
    """빈자리, 진 사람, 나간 사람. 나간 사람 칸을 0 으로 읽는 경우와 옛 값으로 읽는 경우를 모두 본다."""

    @classmethod
    def setUpClass(cls):
        cls.all = [load(), load(which=1), packed(deadline=True)]

    def worlds(self, seated):
        for des in self.all:
            for stale in (False, True):
                w = World(des, seated, stale=stale)
                w.seconds(des.rules["prep_seconds"] + 12)
                yield w

    def test_any_seat_alone(self):
        """혼자 어느 자리에 앉아도 시작하고, 그 자리에만 적이 나오고, 사고, 지고, 이긴다."""
        for p in (1, 3, 4):
            for w in self.worlds((p,)):
                me = f"Player {p}"
                self.assertEqual([q for q in range(1, w.des.people + 1) if w.foes(q)], [p])
                w.ore[me] = 1000; w.go("shop", 1, p)
                self.assertEqual(w.count(me, next(iter(w.des.guns.values()))["unit"]), 1)
                last = len(w.des.rounds)
                w.clear(p)
                w.deaths["Player 8", w.V["round"]], w.deaths[me, w.V["seen"]], w.timer = last - 1, last - 1, 0
                w.cycle(3)
                while w.deaths["Player 8", w.V["left"]] and not w.ended:
                    w.seconds(4); w.clear(p)
                w.cycle(3)
                self.assertEqual(w.ended, {me: "Victory"})

    def test_leaver(self):
        """한 사람이 나가면 그 구역에는 더 안 나오고 남은 적도 치운다. 남은 사람은 그대로 이어 간다."""
        for first in (1, 2):
            other = 3 - first
            for w in self.worlds((1, 2)):
                self.assertTrue(w.foes(1) and w.foes(2))
                w.leave(first)
                w.seconds(3)
                self.assertEqual(w.foes(first), 0, w.stale)
                w.clear(other); w.seconds(4)
                self.assertEqual(w.foes(first), 0, w.stale)
                self.assertGreater(w.foes(other), 0)
                self.assertEqual(w.ended, {})
                w.seconds(120)
                self.assertEqual(w.foes(first), 0)
                self.assertEqual(w.ended, {f"Player {other}": "Defeat"}, "가만히 두면 남은 사람도 쌓여서 진다")

    def finale(self, w, seated):
        """마지막 라운드의 적이 다 나온 때로 옮긴다. 사람마다 적이 30마리씩 남아 있다."""
        last = len(w.des.rounds)
        for p in seated:
            w.clear(p); w.deaths[f"Player {p}", w.V["seen"]] = last - 1
        w.deaths["Player 8", w.V["round"]], w.timer = last - 1, 0
        w.cycle(3)
        w.deaths["Player 8", w.V["left"]] = w.deaths["Player 8", w.V["gap"]] = 0
        for p in seated:
            w.clear(p); w.units["Player 8", w.des.foes["g5"]["unit"], f"{p}-way1"] = 30
        w.said.clear(); w.cycle(2)

    def test_first_to_finish_waits(self):
        """먼저 비운 사람은 남은 사람이 다 비울 때까지 기다렸다가 같은 바퀴에 함께 이긴다."""
        for w in self.worlds((1, 2, 4)):
            self.finale(w, (1, 2, 4))
            for p in (2, 4):
                w.clear(p); w.seconds(4)
                self.assertEqual(w.ended, {}, "아직 치우는 사람이 있다")
            waits = [s for s in w.said["Player 2"] if s == w.des.say("wait")]
            self.assertEqual((len(waits), w.des.say("wait") in w.said["Player 1"]), (1, False), "기다리라는 글은 한 번만 뜬다")
            w.units["Player 8", w.des.foes["g5"]["unit"], "2-way1"] = 999      # 비운 뒤에는 무엇이 들어와도 다시 지지 않는다
            w.cycle(2)
            self.assertEqual((w.ended, w.foes(2)), ({}, 0))
            w.clear(1); w.cycle(3)
            self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in (1, 2, 4)})

    def test_waiting_ends_when_the_rest_lose_or_leave(self):
        """기다리는 동안 남은 사람이 시간이 다 돼 지거나, 쌓여서 지거나, 나가면 기다리던 사람이 이긴다."""
        for how in ("시간", "쌓임", "나감"):
            for w in self.worlds((1, 3)):
                self.finale(w, (1, 3))
                w.clear(3); w.seconds(2)
                self.assertEqual(w.ended, {}, how)
                if how == "시간":
                    w.timer = 0
                elif how == "쌓임":
                    w.units["Player 8", w.des.foes["g5"]["unit"], "1-way1"] = w.des.rules["stack_limit"]
                else:
                    w.leave(1)
                w.seconds(3)
                self.assertEqual(w.ended, {"Player 3": "Victory"} | ({} if how == "나감" else {"Player 1": "Defeat"}), (how, w.stale))

    def test_waiting_one_may_leave(self):
        """기다리던 사람이 나가도 남은 사람은 이어서 하고 이긴다."""
        for w in self.worlds((1, 2)):
            self.finale(w, (1, 2))
            w.clear(1); w.seconds(2); w.leave(1); w.seconds(2)
            self.assertEqual(w.ended, {})
            w.clear(2); w.cycle(3)
            self.assertEqual(w.ended, {"Player 2": "Victory"})
            self.assertNotIn(w.des.say("wait"), w.said["Player 2"], "혼자 남으면 기다리라는 글이 안 뜬다")

    def test_loser_gets_nothing_more(self):
        """진 사람 구역에는 더 안 나온다."""
        for w in self.worlds((2, 4)):
            w.units["Player 8", w.des.foes["g5"]["unit"], "2-way1"] = w.des.rules["stack_limit"]
            w.cycle(3)
            self.assertEqual(w.ended, {"Player 2": "Defeat"})
            for _ in range(20):
                w.seconds(1); w.clear(4)
                self.assertEqual(w.foes(2), 0, w.stale)

    def test_nothing_written_where_the_game_ignores(self):
        """빈자리와 P9~P12 에 값을 적거나 유닛을 만들지 않는다."""
        for w in self.worlds((3,)):
            w.seconds(20)
            self.assertFalse([k for k in w.ignored if k[0] in ("Set Deaths", "Create Unit", "Set Resources")])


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
        self.assertEqual(len(on) - len(plain), due * people + due * (1 + warn * people))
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
        no(lambda o: o["bosses"]["boss1"].update(seconds=20), "덜 나온 채")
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
                self.assertLessEqual(v[0], balance.BANDS["normal"][3], k)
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
    d["rules"]["upgrade"]["lines"] = 4                     # 케리건의 엔지니어링 베이까지 모두 남긴다
    d["text"]["prices"].append("케리건 <w>{ghost}")
    d["rounds"].insert(5, {"foes": {"extra": 1, "extra_air": 1}})
    d["shop"].append({"id": "ghost", "unit": "Sarah Kerrigan (Ghost)", "price": 90, "dps": 75})
    d["land"]["shop"]["pads"]["shop"].append([32, 24.5])
    d["land"]["arena"]["yard"].append([60, 57.5])


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Refuse(unittest.TestCase):
    """최소 품질에 못 미치는 설계는 까닭을 말하고 거절한다."""

    def no(self, change, word, which=0):
        with self.assertRaises(CliError) as e:
            load(change, which)
        self.assertIn(word, str(e.exception))

    def test_core_of_the_game(self):
        self.no(lambda d: d.pop("concept"), "concept")
        self.no(lambda d: d["rules"].pop("difficulty"), "rules.difficulty")
        self.no(lambda d: d["rules"].update(end="?"), "clear, survive, boss, last_one")
        self.no(lambda d: (d["rules"].update(kills=[{"every": 50, "ore": 20}]), d["vendor"].pop()), "받을 길")
        self.no(lambda d: d["rounds"][2]["foes"].update(g3={"count": 1, "from": [7]}), "from")
        self.no(lambda d: d["land"]["arena"].update(yard=d["land"]["arena"]["yard"][:3]), "마당에 5채")
        self.no(lambda d: d["rules"].update(stack_limit=400), "1250")

    def test_texts(self):
        self.no(lambda d: d["text"].update(won=""), "비어")
        self.no(lambda d: d["text"].update(poor="돈이 없습니다"), "{price}")
        self.no(lambda d: d["text"].update(goal=["{limt}마리"]), "못 씁니다")

    def test_units(self):
        self.no(lambda d: d["shop"][0].update(unit="Terran Medic"), "")
        self.no(lambda d: d["shop"][0].update(unit="Protoss Carrier"), "무기가 없습니다")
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
            load(lambda d: (d["shop"][0].update(unit="Terran Medic"), d["rounds"][3].update(seconds=5), d["text"].update(won="")))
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

    def test_colours(self):
        """임무 목표에 색이 없거나 모르는 태그를 쓰면 거절한다."""
        self.assertTrue(any("이기는 조건(초록)" in s for s in load(lambda d: d["text"].update(goal=["{limit}마리 쌓이면 집니다."])).notes), "취향이라 알려 주기만 한다")
        self.no(lambda d: d["text"].update(won="<b>승리!"), "모르는 색 태그")

    def test_hidden_price(self):
        self.no(lambda d: d["text"].update(prices="마린 {marine}"), "{goliath}")
        self.no(lambda d: d["rules"]["upgrade"].pop("lines"), "rules.upgrade.lines")
        self.no(lambda d: d["rules"]["upgrade"].update(lines=9), "1~3")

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
        des = load(lambda d: d["shop"][3].update(price=2000))
        balance.judge(des, *balance.measure(des, 2))
        self.assertTrue(any("한 번도 고르지 않은" in s and "tank" in s for s in des.notes), "모의의 의견이라 알려 주기만 한다")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Items(unittest.TestCase):
    """선택 항목: 들고 있다가 쓰는 물건."""
    ONE, TWO = "Player 1", "Player 2"

    @classmethod
    def setUpClass(cls):
        cls.des, cls.plain = packed(), load()
        cls.o = cls.des.items
        cls.box, cls.carrier = cls.o["token"]["unit"], cls.o["carrier"]["unit"]
        cls.caster = next(k["caster"]["unit"] for k in cls.o["kinds"] if "caster" in k)

    def start(self, des=None, boxes=0, foes=0, seated=(1, 2)):
        w = World(des or self.des, seated); w.cycle(2)
        w.units[self.ONE, self.box, "S1-bag"] = boxes
        if foes:
            w.units["Player 8", self.des.foes["g5"]["unit"], "1-way6"] = foes
        w.said.clear()
        return w

    def use(self, w, name, who="Player 1", n=1):
        """상자를 그 물건의 비콘에 올린다."""
        i = [k["effect"] for k in self.o["kinds"]].index(name) + 1
        w.take(who, self.box, "S1-bag", n)
        w.units[who, self.box, f"S1-use{i}"] += n
        w.cycle()
        return " ".join(w.said.pop(who, []))

    def test_off_is_the_same(self):
        empty = load(lambda d: d.update(options={}))
        self.assertEqual(core.triggers(empty), core.triggers(self.plain))
        self.assertEqual(land.places(empty), land.places(self.plain))
        self.assertEqual((empty.foes, empty.texts, empty.weapons()), (self.plain.foes, self.plain.texts, self.plain.weapons()))
        on, off = core.slots(self.des), core.slots(self.plain)
        self.assertEqual({k: on[k] for k in off}, off, "뼈대가 쓰는 칸과 사용자 몫의 칸은 그대로다")
        self.assertEqual(len({on[k] for k in ("state", "seen", "line", "warn", "user1", "user2", "rest", "cast")}), 8)

    def test_carriers_bring_boxes(self):
        """상자 든 적은 적은 라운드마다 사람마다 하나 나오고, 잡은 사람만 상자를 받는다."""
        w, rounds = self.start(), {r["round"]: r["percent"] for r in self.o["carrier"]["rounds"]}
        for n in range(1, 7):
            w.deaths["Player 8", w.V["round"]], w.timer, w.elapsed = n - 1, 0, 9
            for p in (self.ONE, self.TWO):
                w.deaths[p, w.V["seen"]] = n - 1
            w.changed.clear(); w.said.clear()
            w.cycle(3)
            self.assertEqual(w.count("Player 8", self.carrier, "1-zone"), 1 if n in rounds else 0, n)
            self.assertEqual(self.des.name(design.BOX) in " ".join(w.said[self.ONE]), n in rounds)
            if n in rounds:
                self.assertIn(("Player 8", self.carrier, rounds[n]), [c[:3] for c in w.changed])
            had = w.count(self.ONE, self.box)
            w.clear(1); w.cycle(3)
            self.assertEqual(w.count(self.ONE, self.box) - had, 1 if n in rounds else 0)
            self.assertEqual(w.count(self.TWO, self.box), 0, "남의 몫은 안 온다")
            w.clear(2); w.cycle(2)
            self.assertEqual(w.count(self.TWO, self.box), 1 if n in rounds else 0, "잡으면 자기 몫이 온다")
            w.units[self.TWO, self.box, "S1-bag"] = 0

    def test_buy(self):
        w, price, top = self.start(), self.o["buy"]["price"], self.o["max"]
        def go(ore):
            w.ore[self.ONE] = ore
            w.take(self.ONE, self.des.crew["runner"], None, 1)
            w.units[self.ONE, self.des.crew["runner"], "S1-buy"] += 1
            w.cycle(3)
            self.assertEqual(w.count(self.ONE, self.des.crew["runner"], "S1-home"), 1, "늘 제자리로 돌아온다")
        go(price - 1)
        self.assertEqual((w.ore[self.ONE], w.count(self.ONE, self.box)), (price - 1, 0))
        for i in range(1, top + 1):
            go(price)
            self.assertEqual((w.ore[self.ONE], w.count(self.ONE, self.box)), (0, i), "한 번에 하나씩만 산다")
        go(price)
        self.assertEqual((w.ore[self.ONE], w.count(self.ONE, self.box)), (price, top), "가득 차면 돈을 안 받는다")

    def test_use_and_rest(self):
        w = self.start(boxes=3, foes=40)
        spot = next(f"1-way{k['at']}" for k in self.o["kinds"] if k["effect"] == "gather")
        self.use(w, "gather")
        self.assertEqual((w.count("Player 8", "Any unit", spot), w.count(self.ONE, self.box)), (40, 2))
        said = self.use(w, "clear")
        self.assertIn(str(self.o["rest"]), said)
        self.assertEqual((w.foes(1), w.count(self.ONE, self.box, "S1-bag")), (40, 2), "쉬는 동안은 상자를 돌려준다")
        w.seconds(self.o["rest"] + 1)
        w.clear(1); w.units["Player 8", self.des.foes["g5"]["unit"], "1-way6"] = 40
        self.use(w, "clear")
        self.assertEqual((w.foes(1), w.count(self.ONE, self.box)), (40 - next(k["count"] for k in self.o["kinds"] if k["effect"] == "clear"), 1))

    def test_nothing_there(self):
        """적이 없으면 상자를 안 쓴다."""
        for name in ("gather", "weaken", "clear"):
            w = self.start(boxes=1)
            self.assertTrue(self.use(w, name))
            self.assertEqual((w.count(self.ONE, self.box, "S1-bag"), w.deaths[self.ONE, w.V["rest"]]), (1, 0), name)

    def test_boss_and_carrier_are_spared(self):
        """체력 깎기와 없애기는 보스와 상자 든 적에게 안 듣고, 킬도 안 준다."""
        spared = {self.des.foes[r["boss"]]["unit"] for r in self.des.rounds if "boss" in r} | {self.carrier}
        for name in ("weaken", "clear"):
            w = self.start(boxes=1, foes=20)
            for u in spared:
                w.units["Player 8", u, "1-way6"] = 1
            before = w.kills.copy(); w.changed.clear()
            self.use(w, name)
            self.assertTrue(all(w.count("Player 8", u) == 1 for u in spared), name)
            self.assertFalse(spared & {c[1] for c in w.changed}, name)
            self.assertEqual(w.kills, before)
            if name == "weaken":
                self.assertEqual({c[1] for c in w.changed}, {f["unit"] for f in self.des.foes.values()} - spared)
                self.assertTrue(all(c[2] == 0 and c[3].startswith("1-") for c in w.changed), "내 구역에만 듣는다")

    def test_storm_unit_comes_and_goes(self):
        w, k = self.start(boxes=2), next(k for k in self.o["kinds"] if k["effect"] == "storm")
        self.use(w, "storm")
        self.assertEqual(w.count(self.ONE, self.caster, "1-in"), k["caster"]["count"])
        self.assertIn((self.ONE, self.caster, 100, "1-in"), w.changed, "에너지를 채운다")
        w.seconds(k["caster"]["seconds"] - 2)
        self.assertEqual(w.count(self.ONE, self.caster), k["caster"]["count"])
        w.seconds(3)
        self.assertEqual(w.count(self.ONE, self.caster), 0)
        self.assertIn("돌아", " ".join(w.said[self.ONE]))

    def test_cleaned_up(self):
        """진 사람의 상자와 부른 유닛을 치운다. 남은 사람 것은 그대로고, 중립(P12)에는 손대지 않는다. 게임이 무시할 수 있다."""
        w = self.start(boxes=2, foes=self.des.rules["stack_limit"])
        w.units[self.ONE, self.caster, "1-in"] = w.units[self.TWO, self.caster, "2-in"] = 3
        w.units[self.TWO, self.box, "S1-bag"] = 1
        w.cycle(3)
        self.assertEqual(w.ended, {self.ONE: "Defeat"})
        for who, n in ((self.ONE, (0, 0)), ("Player 12", (0, 0)), (self.TWO, (1, 3))):
            self.assertEqual((w.count(who, self.box), w.count(who, self.caster)), n, who)
        texts = "\n".join(items.triggers(self.des, core.slots(self.des)))
        self.assertNotIn("Player 12", texts)

    def test_needs_more_boxes(self):
        des = packed(lambda o: next(k for k in o["kinds"] if k["effect"] == "clear").update(need=2))
        w = self.start(des, boxes=1, foes=20)
        self.assertIn("2", self.use(w, "clear"))
        self.assertEqual((w.foes(1), w.count(self.ONE, self.box, "S1-bag")), (20, 1))
        w.units[self.ONE, self.box, "S1-bag"] = 2
        self.use(w, "clear", n=2)
        self.assertEqual((w.foes(1), w.count(self.ONE, self.box)), (0, 0))

    def test_texts_come_from_options(self):
        def mark(o):
            o["text"] = {k: "◆" + v for k, v in o["text"].items()}
            for k in o["kinds"]:
                k.update(name="◆" + k["name"], what="◆" + k["what"], used="◆" + k["used"])
        have = {s for t in core.triggers(self.plain) for s in re.findall(r'"([^"]*)"', t)}
        have.add(self.des.say("poor", price=self.o["buy"]["price"]))         # 돈이 모자랄 때의 글은 뼈대의 것을 쓴다
        for s in {s for t in core.triggers(packed(mark)) for s in re.findall(r'"([^"]*)"', t) if re.search("[가-힣]", s)} - have:
            self.assertIn("◆", s)
            self.assertNotRegex(s, r"을\(를\)|이\(가\)|은\(는\)|[{}]")

    def test_with_deadline(self):
        """기한 있는 보스와 함께 켜도 두 항목의 트리거가 모두 그대로 들어 있고 칸이 안 겹친다."""
        both, one, two = (core.triggers(d) for d in (packed(deadline=True), hurried(), self.des))
        base = set(core.triggers(self.plain))
        lost = [t for t in {*one, *two} - base - set(both) if "Set Mission Objectives" not in t]
        self.assertTrue(all("Display Text Message" in t or "Remove Unit" in t or "Set Countdown Timer" in t for t in lost), "라운드 글과 청소만 하나로 합쳐진다")
        self.assertGreater(len(both), max(len(one), len(two)))

    def test_on_the_other_example(self):
        """자리와 유닛, 물건 수가 다른 설계에도 코드를 고치지 않고 얹힌다. 상자 든 적 없이 사기만 해도 된다."""
        def on(d):
            o = design.read(KIT)["options"]["items"]
            o.pop("carrier")
            kinds = {k["effect"]: k for k in o["kinds"]}
            o.update(bag=[32, 47], max=2, rest=20, token={"unit": "Infested Kerrigan (Infested Terran)", "name": "유물"}, buy={"pad": [44, 38.5], "price": 90})
            o["kinds"] = [{**kinds["weaken"], "pad": [20, 48], "at": 3, "radius": 20}, {**kinds["clear"], "pad": [44, 48], "at": 9, "radius": 20}]
            d["options"] = {"items": o}
        des = load(on, 1)
        w = World(des, (5,)); w.cycle(2)
        box, foe = des.items["token"]["unit"], des.foes["g5"]["unit"]
        w.units["Player 5", box, "S1-use2"], w.units["Player 8", foe, "5-way6"] = 1, 40
        w.cycle()
        self.assertEqual((w.foes(5), w.count("Player 5", box)), (10, 0))
        self.assertNotIn(19, _build.items.techs(des), "스톰이 없으면 기술도 안 연다")

    def test_refused(self):
        kind = lambda o, e: next(k for k in o["kinds"] if k["effect"] == e)
        def no(change, *words):
            with self.assertRaises(CliError) as e:
                packed(change)
            for word in words:
                self.assertIn(word, str(e.exception))
        no(lambda o: (o.pop("buy"), o.pop("carrier")), "얻을 길이 없습니다")
        no(lambda o: o["buy"].pop("price"), "buy.price")
        no(lambda o: o["carrier"].pop("hp"), "carrier.hp")
        no(lambda o: o["signs"].pop("buy"), "signs.buy")
        no(lambda o: o.update(time_stop=30), "모르는 칸")
        no(lambda o: o.update(rest=1, max=9), "options.items.rest", "options.items.max")
        no(lambda o: o.update(kinds=o["kinds"][:1]), "2~4가지")
        no(lambda o: kind(o, "clear").update(effect="freeze"), "시계 멈추기")
        no(lambda o: kind(o, "clear").pop("count"), "wipe.count")
        no(lambda o: kind(o, "gather").update(radius=5), "쓰지 않는 칸")
        no(lambda o: kind(o, "gather").update(at=99), "길 위라야")
        no(lambda o: kind(o, "clear").update(need=5), "영영 못")
        no(lambda o: kind(o, "storm")["caster"].update(unit="Terran Goliath"), "스톰을 쓰는 유닛")
        no(lambda o: kind(o, "storm")["caster"].pop("seconds"), "caster.seconds")
        no(lambda o: o["token"].update(unit="Zerg Zergling"), "같은 유닛")
        no(lambda o: o["token"].update(unit="Ursadon (Ice World Critter)"), "크리터")
        no(lambda o: o["token"].update(unit="Hyperion (Battlecruiser)"), "사거리")
        no(lambda o: o["carrier"].update(unit="Protoss Observer"), "options.items.carrier")
        no(lambda o: o["carrier"]["rounds"].append({"round": 99, "percent": 100}), "carrier.rounds")
        no(lambda o: kind(o, "clear").update(sign="Terran Armory"), "같은 유닛")
        no(lambda o: kind(o, "clear").update(pad=[14, 36]), "겹칩니다")
        no(lambda o: kind(o, "clear").update(pad=[20, 34.5]), "덮습니다")
        no(lambda o: o["text"].pop("rest"), "text.rest")
        no(lambda o: o["text"].update(line="{price}"), "못 씁니다")

    def test_measured(self):
        """안 써도 깰 수 있고, 물건만 사서는 못 이기고, 때맞춰 쓰면 나아진다. 힘없는 물건은 거절한다."""
        tab, got = balance.measure(self.des, 12)
        self.assertEqual(balance.judge(self.des, tab, got), [])
        none, wise, now = balance.helped(got)
        self.assertGreaterEqual(wise, none + balance.HELP)
        self.assertGreater(wise, now, "언제 쓰는지가 차이를 만든다")
        self.assertLessEqual(got["물건만 삼"][0], balance.BANDS["normal"][3])
        def feeble(o):
            for k in o["kinds"]:
                k.update({"weaken": {"radius": 3}, "clear": {"count": 1}, "storm": {"damage": 40}}.get(k["effect"], {}))
        weak = packed(feeble)
        said = "\n".join(balance.judge_items(weak, balance.Table(weak), {**got, **{k: got["물건 안 씀" + k[8:]] for k in got if k.startswith("물건 때맞춰 씀")}}))
        for k in ("때맞춰 써도", "kinds.thin", "kinds.wipe", "kinds.storm"):
            self.assertIn(k, said)
        rich = {**got, "대충 하며 물건 씀": (.9, [])}
        self.assertIn("대충 하는 사람도", "\n".join(balance.judge_items(self.des, tab, rich)))


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Said(unittest.TestCase):
    """사용자가 할 법한 말. 코드를 고치지 않고 설계만으로 된다. NOTES.md 의 표와 같은 차례다."""

    def bare(self, d):
        """보스와 그 보스만의 적을 뺀다."""
        for r in d["rounds"]:
            for k in ("boss", "boss_ore", "boss_when"):
                r.pop(k, None)
        used = {f for r in d["rounds"] for f in r["foes"]}
        d["foes"] = {k: f for k, f in d["foes"].items() if k in used}

    def at(self, des, n, seated=(1,)):
        """n 라운드가 막 열린 판."""
        w = World(des, seated); w.cycle(2); w.elapsed = 9
        w.deaths["Player 8", w.V["round"]], w.timer = n - 1, 0
        for p in seated:
            w.deaths[f"Player {p}", w.V["seen"]] = n - 1
        w.said.clear(); w.cycle(2)
        return w

    def test_no_boss_just_hold(self):
        """보스 없이, 끝까지 버티기만 하면 이기게."""
        des = load(lambda d: (self.bare(d), d["rules"].update(end="survive")))
        self.assertTrue(any("보스가 한 번도" in s for s in des.notes))
        w = self.at(des, len(des.rounds)); w.seconds(3)
        self.assertGreater(w.foes(1), 0)
        w.timer = 0; w.cycle(3)
        self.assertEqual(w.ended, {"Player 1": "Victory"}, "적이 남아도 이긴다")

    def test_two_gates_different_foes(self):
        """두 군데서 서로 다른 적이 오게."""
        des = load(lambda d: d["rounds"][2].update(foes={"g3": {"count": 2, "from": [0]}, "a3": {"count": 1, "from": [5]}}))
        w = self.at(des, 3)
        self.assertEqual((w.count("Player 8", des.foes["g3"]["unit"], "1-way0"), w.count("Player 8", des.foes["g3"]["unit"], "1-way5"),
                          w.count("Player 8", des.foes["a3"]["unit"], "1-way0"), w.count("Player 8", des.foes["a3"]["unit"], "1-way5")), (2, 0, 0, 1))

    def test_ten_minutes(self):
        """10분짜리로 짧게."""
        def cut(d):
            d["rounds"] = d["rounds"][:6]
            used = {f for r in d["rounds"] for f in (*r["foes"], *design.listed(r))}
            d["foes"] = {k: f for k, f in d["foes"].items() if k in used}
        des = load(cut)
        self.assertEqual(len(des.rounds), 6)
        self.assertIn('"Player 8", "Terran', "".join(core.triggers(des)))

    def test_no_tickets(self):
        """교환권은 빼고 유닛이랑 강화만."""
        def plain(d):
            for k in ("small", "big", "broker"):
                d["crew"].pop(k)
            for k in ("trade", "vendor", "heroes"):
                d.pop(k)
            d["rules"]["kills"] = [k for k in d["rules"]["kills"] if "ticket" not in k]
            d["text"]["prices"] = d["text"]["prices"][:-1]
        des = load(plain)
        self.assertEqual((des.tickets, set(des.beacons)), ([], {"shop"}))
        self.assertFalse([k for k in land.places(des) if "wait" in k or "trade" in k or "desk" in k])
        w = World(des); w.cycle(2); w.ore["Player 1"] = 1000; w.go("shop", 1)
        self.assertEqual(w.count("Player 1", des.shop["marine"]["unit"]), 1)

    def test_rush_at_the_end_with_two_bosses(self):
        """라운드 끝에 몰려나오게, 보스 두 마리 같이."""
        des = load(lambda d: d["rounds"][3].update(delay=30, spawn_seconds=10, gap=.4, seconds=60, boss=["boss1", "boss1"], boss_ore=[100, 250], boss_when="end"))
        boss, w = des.foes["boss1"]["unit"], self.at(des, 4)
        w.seconds(27)
        self.assertEqual(w.foes(1), 0)
        w.seconds(8)
        self.assertGreater(w.foes(1), 30)
        self.assertEqual(w.count("Player 8", boss), 0)
        w.seconds(8)
        self.assertEqual(w.count("Player 8", boss, "1-zone"), 2)
        had = w.ore["Player 1"]
        for k, prize in ((1, 100), (2, 350)):
            w.kills["Player 1", boss] = k; w.cycle(2)
            self.assertEqual(w.ore["Player 1"] - had, prize, "잡을 때마다 제 몫이 온다")

    def test_upgrades_get_dearer(self):
        """강화할수록 비싸지게, 메카닉은 더 비싸게."""
        des = load(lambda d: d["rules"]["upgrade"].update(step=5, by={"Terran Armory": {"ore": 120, "step": 12}}))
        me = balance.Player(balance.Table(des), random.Random(1))
        self.assertEqual([me.toll("Terran Armory"), me.toll("Zerg Evolution Chamber")], [120, 80])
        me.level["Terran Armory"] = 3
        self.assertEqual(me.toll("Terran Armory"), 156)

    def test_sell_battlecruisers(self):
        """배틀크루저를 팔게. 길 위에 띄울 수 있고, 남의 구역에 가면 제 언덕으로 돌아온다."""
        des = load(which=2)
        bc = des.shop["cruiser"]["unit"]
        w = World(des, (1, 2)); w.cycle(2)
        w.units["Player 1", bc, "2-way1"] = 2; w.units["Player 1", bc, "1-way1"] = 1
        w.cycle(2)
        self.assertEqual((w.count("Player 1", bc, "1-in"), w.count("Player 1", bc, "1-way1"), w.count("Player 1", bc, "2-zone")), (2, 1, 0))

    def test_no_luck_but_a_gift_at_the_start(self):
        """덤은 없애고, 처음에 교환권 한 장과 마린 두 기를 주게."""
        des = load(lambda d: d["rules"].update(luck_switches=0, start_tickets={"small": 1}, start_units={"marine": 2}))
        w = World(des); w.cycle(3)
        self.assertEqual((w.count("Player 1", des.crew["small"]), w.count("Player 1", des.shop["marine"]["unit"], "1-in")), (1, 2))
        self.assertFalse([t for t in core.triggers(des) if 'Switch("Switch' in t])

    def test_tell_the_next_wave_with_a_sound(self):
        """다음 적을 미리 보여 주고, 보스가 나올 때 소리가 나게."""
        def on(d):
            d["text"]["next"] = "<y>다음<d> {wave}"
            d["sounds"] = {"boss": "sound\\Misc\\Transmission.wav"}
        des = load(on)
        self.assertIn(des.say("next", n=4, wave=des.wave(4)), self.at(des, 3).said["Player 1"])
        with_sound = [t for t in core.triggers(des) if "Play WAV" in t]
        self.assertEqual(len(with_sound), sum(bool(design.listed(r)) for r in des.rounds))

    def test_from_easy_to_brutal(self):
        """초보도 편하게, 아주 어렵게. 모의는 고른 난이도에 맞는지만 본다."""
        def made(level, k):
            des = load(lambda d: (d["rules"].update(difficulty=level), [f.update(hp=max(1, round(f["hp"] * k))) for f in d["foes"].values()]))
            return balance.judge(des, *balance.measure(des, 12))
        self.assertEqual(made("easy", .35), [])
        self.assertEqual(made("brutal", 1.4), [])
        self.assertTrue(any("easy" in s or "대충" in s for s in made("easy", 1)))
        self.assertTrue(any("brutal" in s for s in made("brutal", 1)))

    def test_last_one_standing(self):
        """마지막까지 남은 한 사람이 이기게. 혼자면 끝까지 버티면 이긴다."""
        des = load(which=3)
        for stale in (False, True):
            w = World(des, (1, 2, 3), stale=stale); w.seconds(3)
            w.leave(1); w.seconds(3)
            self.assertEqual(w.ended, {})
            w.units["Player 8", des.foes["m2"]["unit"], "3-way1"] = des.rules["stack_limit"]
            w.cycle(4)
            self.assertEqual(w.ended, {"Player 3": "Defeat", "Player 2": "Victory"})
            alone = World(des, (2,), stale=stale); alone.seconds(20)
            self.assertEqual(alone.ended, {}, "혼자라고 시작하자마자 이기지 않는다")
        w = self.at(des, len(des.rounds), (1, 3))
        w.timer = 0; w.cycle(3)
        self.assertEqual(w.ended, {"Player 1": "Victory", "Player 3": "Victory"}, "다 버티면 함께 이긴다")

    def test_final_boss_ends_it(self):
        """마지막 보스 둘을 다 잡으면 졸개가 남아도 이긴다. 못 잡으면 진다."""
        des = load(which=2)
        last, names = len(des.rounds), [des.foes[b]["unit"] for b in des.round(len(des.rounds))["bosses"]]
        w = self.at(des, last)
        for _ in range(8):
            w.seconds((des.round(last)["spawn_seconds"] + 3) / 8)
            if w.deaths["Player 8", w.V["left"]]:
                w.clear(1)
        self.assertEqual([w.count("Player 8", b, "1-zone") for b in names], [1, 1])
        w.take("Player 8", names[0]); w.seconds(2)
        self.assertEqual(w.ended, {})
        w.take("Player 8", names[1]); w.seconds(2)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_not_another_copy(self):
        """예시에서 글과 숫자만 바꾼 설계는 거절하고, 사용자가 비슷하게 해 달라고 하면 푼다."""
        texts = lambda d: [d["text"].update({k: "새 글 " + v for k, v in d["text"].items() if isinstance(v, str) and k != "line"}), [s.update(price=s["price"] + 5) for s in d["shop"]]]
        for i, path in enumerate(EXAMPLES):
            self.assertEqual(list(alike.copied(load(which=i), path)), [], "예시끼리는 다르다")
        near = load(texts)
        self.assertIn("길 모양", " ".join(alike.copied(near)))
        turned = load(lambda d: d["land"]["arena"].update(way=[[50 - x, y] for x, y in d["land"]["arena"]["way"][::-1]]))
        self.assertIn("길 모양", " ".join(alike.copied(turned)), "뒤집어도 같은 길로 본다")
        asked = load(lambda d: (texts(d), d.update(bend={"similar": "사막 맵이랑 똑같은데 글만 바꿔 줘"})))
        self.assertEqual(list(alike.copied(asked)), [])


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
        """생산은 막혔고, 이름에 값이 저장됐고, 저장한 맵의 수치가 설계와 하나라도 다르면 잡아낸다."""
        cli, _ = self.make(load())
        for role, d in load().shop.items():
            self.assertIn(load().tag(role), cli.run("unitdef", "get", cli.path, d["unit"]))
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

    def test_items_map(self):
        """물건과 기한 있는 보스를 함께 켠 맵이 만들어지고, 저장한 수치가 options 와 다르면 잡아낸다."""
        des = packed(deadline=True)
        cli, _ = self.make(des)
        self.assertEqual(_build.compare(des, cli, core.triggers(des)), [])
        for change, word in ((lambda o: o["buy"].update(price=121), "트리거"), (lambda o: o["carrier"].update(hp=41000), "options.items.carrier.hp"),
                             (lambda o: o["kinds"][3].update(damage=9999), "damage"), (lambda o: o["carrier"]["rounds"][0].update(percent=7), "트리거")):
            other = packed(change, deadline=True)
            self.assertIn(word, "\n".join(_build.compare(other, cli, core.triggers(other))))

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
