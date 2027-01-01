"""트리거. 값과 자리와 글은 모두 설계에서 받는다.

한 바퀴에서 사람(P1~P7)의 트리거가 먼저, 진행을 맡은 P8 의 트리거가 나중에 돈다. 단계를 여는 OPEN 은 꼭 한 바퀴만
머물러, 그 바퀴에 사람마다 복권을 받고 싸움터가 치워진다. P8 이 박자를 바꾸면 사람은 다음 바퀴에 그것을 본다.
"""
from __future__ import annotations

import math

import balance
import design as plan
import fight
import scmap

ME, BOSS = "Current Player", f"Player {plan.SYSTEM}"
WAIT, OPEN, PREP, START, FIGHT, NEXT, RETRY, WON, LOST = range(9)
TICK = 2                                        # 트리거 한 바퀴에 화면 시계의 숫자가 줄어드는 만큼
# 죽음 수를 변수로 쓴다. 모두가 함께 보는 값은 P8 의 칸에만 둔다. 게임은 P9~P12 와 비어 있는 자리의 죽음 수를 바꾸지 않아서,
# 거기에 두면 컴파일은 되지만 값이 늘 0 이다. 유닛은 맵에 안 나오는 건물로 골랐다.
SHARED = {"phase": "Protoss Temple", "stage": "Xel'Naga Temple", "size": "Zerg Overmind", "crew": "Zerg Overmind (With Shell)",
          "host": "Psi Disrupter", "alive": "Ion Cannon", "quiet": "Khaydarin Crystal Formation", "wave": "Zerg Cerebrate",
          "call": "Zerg Cerebrate Daggoth", "clock": "Warp Gate", "lives": "Power Generator", "again": "Overmind Cocoon",
          "news": "Zerg Extractor"}
# 사람마다의 값. 그 사람의 트리거만 자기 칸에 적으니 빈자리나 나간 사람의 칸을 건드리지 않는다. 역시 맵에 안 나오는 것이다.
MINE = {"roll": "Uraj Crystal", "blanks": "Khalis Crystal", "seen": "Young Chrysalis", "ok": "Stasis Cell/Prison", "idle": "Infested Command Center",
        "out": "Terran Refinery", "life": "Protoss Assimilator"}
OUTSIDE = "out {}"


def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = [*actions, *(["Preserve Trigger()"] if keep else [])]
    if len(conditions) > 16 or len(body) > 63:
        raise scmap.CliError(f"트리거 하나에 다 안 들어갑니다 (조건 {len(conditions)}, 동작 {len(body)}). 한 번에 나오는 적의 종류나 자리를 줄이세요")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def cell(name: str) -> str:
    return f'"{ME}", "{MINE[name]}"' if name in MINE else f'"{BOSS}", "{SHARED[name]}"'


def var(name, how, n) -> str:
    return f"Deaths({cell(name)}, {how}, {n})"


def put(name, how, n) -> str:
    return f"Set Deaths({cell(name)}, {how}, {n})"


def at(phase) -> str:
    return var("phase", "Exactly", phase)


def go(phase) -> str:
    return put("phase", "Set To", phase)


def show(text: str) -> str:
    return f'Display Text Message(Always Display, "{esc(text)}")'


def ping(where: str) -> str:
    return f'Minimap Ping("{where}")'


class Rules:
    def __init__(self, d: dict, presets: dict[str, int], outs: int, lights: list[list[str]] = ()):
        """presets 는 유닛 → Create Unit with Properties 번호, lights 는 싸움터마다의 리빌러 자리 이름."""
        self.d, self.presets, self.outs, self.lights = d, presets, outs, lights
        self.people = [f"Player {i}" for i in range(1, d["players"] + 1)]
        self.each = d["rules"]["fight"] == "each"
        self.out: list[str] = []

    # --- 짧은 이름 ---
    def say(self, key: str, **kw) -> str:
        return show(plan.fill(self.d, self.d["text"][key], **kw))

    def play(self, key: str, own: str | None = None) -> list[str]:
        path = own if own is not None else (self.d.get("sounds") or {}).get(key, plan.SOUNDS[key])
        return [f'Play WAV("{esc(path)}", 0)'] if path else []

    def add(self, owners, conditions, actions, keep=True) -> None:
        self.out.append(trig(owners, conditions, actions, keep))

    def spawn(self, who: str, unit: str, n: int, where: str) -> str:
        if unit in self.presets and (who == ME or isinstance(fight.facts()[unit].get("foe"), str)):   # 적은 마법을 쓰는 것만 마나를 채워 준다
            return f'Create Unit with Properties("{who}", "{unit}", {n}, "{where}", {self.presets[unit]})'
        return f'Create Unit("{who}", "{unit}", {n}, "{where}")'

    def fronts(self, s: int | None = None) -> list[tuple[list[str], int, list[str]]]:
        """(이 싸움터의 사람들, 싸움터 번호, 그 단계라는 조건). 함께 싸우면 단계마다, 저마다 싸우면 사람마다 싸움터가 다르다."""
        if self.each:
            return [([p], i, []) for i, p in enumerate(self.people, 1)]
        if s is not None:
            return [(self.people, plan.arena_of(self.d, s) + 1, [])]
        where: dict[int, list[int]] = {}
        for i in range(len(self.d["stages"])):
            where.setdefault(plan.arena_of(self.d, i) + 1, []).append(i + 1)
        out = []
        for k, rows in where.items():           # 잇달아 같은 곳에서 싸우는 단계는 한 묶음이다
            spans = []
            for n in rows:
                if spans and spans[-1][1] == n - 1:
                    spans[-1][1] = n
                else:
                    spans.append([n, n])
            out += [(self.people, k, [] if len(where) == 1 else [var("stage", "At least", a), var("stage", "At most", b)]) for a, b in spans]
        return out

    def stage_is(self, s: int) -> str:
        return var("stage", "Exactly", s + 1)

    # --- 사람 쪽 ---
    def begin(self) -> None:
        d = self.d
        for i, p in enumerate(self.people):
            mates = [q for q in self.people if q != p]
            self.add([p], ["Always()"],
                     [f'Set Alliance Status("{q}", {"Ally" if d["rules"].get("win") == "last" else "Allied Victory"})' for q in mates]
                     + [f'Run AI Script("+Vi{q}")' for q in range(d["players"]) if q != i]
                     + [f'Set Resources("{ME}", Set To, {(d.get("pay") or {}).get("start", 0)}, ore)', put("life", "Set To", d["rules"]["lives"]), 'Center View("look")']
                     + ([self.spawn(ME, d["units"]["buyer"], 1, "home")] if d.get("shop") else []) + [self.say("intro")], keep=False)
        # 적이 사람의 시야를 함께 보면 숨은 유닛도 보고 쏜다. 시야를 받는 쪽이 켠다.
        self.add([BOSS], ["Always()"], [f'Run AI Script("+Vi{q}")' for q in range(d["players"])] + [put("lives", "Set To", d["rules"]["lives"])], keep=False)
        title = esc(plan.fill(d, d["text"]["board"]))
        board = f'Leader Board Control("{title}", "{d["units"]["ticket"]}")' if d.get("board") == "tickets" else f'Leader Board Kills("{title}", "Any unit")'
        self.add(self.people, ["Always()"], [put("crew", "Add", 1), board, "Leaderboard Computer Players(disabled)"])
        # 방장은 지금 있는 사람 가운데 번호가 가장 앞인 사람이다. 나가면 다음 사람이 맡는다.
        starter = d["units"]["starter"]
        for i, p in enumerate(self.people, 1):
            self.add([p], [var("host", "Exactly", 0)], [put("host", "Set To", i)])
            self.add([p], [var("host", "Exactly", i), at(PREP), f'Command("{ME}", "{starter}", Exactly, 0)'], [self.spawn(ME, starter, 1, "ready"), self.say("call")])
            self.add([p], [var("host", "Exactly", i), at(PREP), f'Bring("{ME}", "{starter}", "go", At least, 1)'], [go(START)])

    def open_stage(self) -> None:
        d, people, r = self.d, self.people, self.d["rules"]
        inside = [var("out", "Exactly", 0)] if self.each else []
        # 싸우던 유닛은 종류마다 지운다. "Any unit" 이나 "Men" 으로 치우면 리빌러나 복권까지 사라진다.
        gone = [u for u in plan.men(d) if r["keep"] == "none" or r["keep"] != "all" and u not in r["keep"]]
        if any("Vulture" in p["unit"] for p in plan.fighters(d)):
            gone.append("Vulture Spider Mine")
        for b in plan.made(d):                  # 지은 건물도 단계가 바뀌면 사라진다. 마당의 파일런은 남겨야 해서 파일런은 싸움터에서만 치운다
            if b == plan.PYLON:
                self.add(people, [at(OPEN)], [f'Remove Unit At Location("{ME}", "{plan.PYLON}", All, "arena {k}")' for k in range(1, len(d["places"]["arenas"]) + 1)])
            else:
                gone.insert(0 if b == "Terran Bunker" else len(gone), b)        # 벙커를 먼저 치워야 안에 탄 유닛까지 사라진다
        for i in range(0, len(gone), 40):
            self.add(people, [at(OPEN)], [f'Remove Unit("{ME}", "{u}")' for u in gone[i:i + 40]])
        self.add(people, [at(OPEN)], [f'Remove Unit("{ME}", "{d["units"]["starter"]}")', put("idle", "Set To", 0)])
        self.add(people, [at(OPEN), var("out", "Exactly", 1)], [put("out", "Set To", 0)])
        for s, stage in enumerate(d["stages"]):
            if n := balance.handout(d, s):
                self.add(people, [at(OPEN), self.stage_is(s), *inside], [self.spawn(ME, d["units"]["ticket"], n, "home")])
            k, before = plan.arena_of(d, s) + 1, plan.arena_of(d, s - 1) + 1 if s else None
            if not self.each and k != before:   # 싸움터를 옮긴다
                if s:
                    self.add(people, [at(OPEN), self.stage_is(s)], [self.say("moved"), f'Center View("start {k}")', ping(f"start {k}")])
                    if k not in {plan.arena_of(d, i) + 1 for i in range(s)}:
                        self.add(people, [at(OPEN), self.stage_is(s)], [self.spawn(ME, "Map Revealer", 1, x) for x in self.lights[k - 1]], keep=False)
                if s and r["keep"] != "none":
                    self.add(people, [at(OPEN), self.stage_is(s)], [f'Move Unit("{ME}", "{u}", All, "arena {before}", "start {k}")' for u in self.kept()])
            for low, high, text in self.merge(lambda n: plan.fill(d, stage["tip"], **plan.headed(d, s, n))):
                self.add(people, [at(OPEN), self.stage_is(s), *self.sized(low, high)], [show(text)])
            for low, high, text in self.merge(lambda n: self.board(s, n)):
                self.add(people, [var("news", "Exactly", 1), self.stage_is(s), *self.sized(low, high)],       # 준비하다 사람이 나가도 줄어든 수로 다시 알린다
                         [f'Set Mission Objectives("{esc(text + chr(10) + chr(10) + plan.fill(d, d["text"]["goal"]))}")', show(text), *self.play("stage", stage.get("sound"))])
        if r.get("heal"):
            for u in self.kept():
                self.add(people, [at(OPEN), f'Command("{ME}", "{u}", At least, 1)'], [f'Modify Unit Hit Points("{ME}", "{u}", 100, All, "Anywhere")']
                         + ([f'Modify Unit Shield Points("{ME}", "{u}", 100, All, "Anywhere")'] if fight.dat()[u]["shields"] else []))
        # 첫 복권이 나올 때 어디로 가는지 알려 준다. 안 알려 주면 무엇이 복권인지도 모른다.
        self.add(people, [at(OPEN), var("stage", "Exactly", 1)], [self.say("first"), ping("scratch")])
        for who, k, when in self.fronts():
            for j in range(1, len(d["places"]["arenas"][k - 1]["foes"]) + 1):
                self.add(who, [at(PREP), *when, f'Bring("{ME}", "Men", "gate {k}-{j}", At least, 1)'],
                         [f'Move Unit("{ME}", "Men", All, "gate {k}-{j}", "start {k}")', self.say("half")])

    def kept(self) -> list[str]:
        keep = self.d["rules"]["keep"]
        return [] if keep == "none" else plan.men(self.d) if keep == "all" else keep

    def merge(self, value) -> list[tuple[int, int, object]]:
        """사람 수마다의 값. 같은 값은 하나로 묶는다. 인원 보정이 없으면 늘 하나다."""
        out = []
        for n in range(1, self.d["players"] + 1):
            got = value(n)
            if out and out[-1][2] == got:
                out[-1] = out[-1][0], n, got
            else:
                out.append((n, n, got))
        return out

    def sized(self, low: int, high: int) -> list[str]:
        return [] if (low, high) == (1, self.d["players"]) else [var("size", "At least", low), var("size", "At most", high)]

    def board(self, s: int, n: int) -> str:
        """그 단계에 임무 창에 적을 글."""
        d = self.d
        after = plan.listing(d, plan.foes_of(d, s + 1, n)) if s + 1 < len(d["stages"]) else plan.fill(d, d["text"]["last"])
        aim = d["stages"][s].get("aim")
        return plan.fill(d, d["text"]["stage"], n=s + 1, foes=plan.listing(d, plan.foes_of(d, s, n)), next=after) + ("\n" + plan.fill(d, aim["say"], **plan.headed(d, s, n)) if aim else "")

    def scratch(self) -> None:
        """한 바퀴에 한 장. 스위치로 칸을 뽑고 그 칸의 것을 준다."""
        d, people, ticket = self.d, self.people, self.d["units"]["ticket"]
        bits = int(math.log2(plan.slots(d)))
        self.add(people, [var("phase", "At least", PREP), var("phase", "At most", FIGHT), var("out", "Exactly", 0), f'Bring("{ME}", "{ticket}", "scratch", At least, 1)'],
                 [f'Remove Unit At Location("{ME}", "{ticket}", 1, "scratch")', put("roll", "Set To", 1)] + [f'Set Switch("Switch{b}", randomize)' for b in range(1, bits + 1)])
        for b in range(bits):
            self.add(people, [var("roll", "At least", 1), f'Switch("Switch{b + 1}", set)'], [put("roll", "Add", 1 << b)])
        low = 1
        for p in d["pool"]:
            hit, low = [var("roll", "At least", low), var("roll", "At most", low + p["weight"] - 1)], low + p["weight"]
            name, own = plan.label(d, p), p.get("say")
            text = show(plan.fill(d, own, name=name)) if own else self.say("prize" if "gives" in p else "won_unit", name=name)
            done = [put("roll", "Set To", 0), put("blanks", "Set To", 0), text, *self.play("unit", p.get("sound"))]
            if "gives" in p:
                self.add(people, hit, [self.gift(p["gives"], p["amount"]), *done])
                continue
            for who, k, when in self.fronts():
                self.add(who, [*hit, *when], [self.spawn(ME, p["unit"], p.get("count", 1), f"start {k}"), ping(f"start {k}"), *done])
        if d["blank"]:
            self.add(people, [var("roll", "At least", low)], [put("roll", "Set To", 0), put("blanks", "Add", 1), self.say("blank"), *self.play("blank")])
        if n := d["tickets"].get("pity"):
            self.add(people, [var("blanks", "At least", n)], [put("blanks", "Set To", 0), self.gift("ticket", 1), self.say("pity")])

    def gift(self, kind: str, n: int) -> str:
        if kind == "ore":
            return f'Set Resources("{ME}", Add, {n}, ore)'
        return self.spawn(ME, self.d["units"][kind], n, "home")

    def rewards(self) -> None:
        d, people, u = self.d, self.people, self.d["units"]
        most = sum(sum(plan.foes_of(d, s, d["players"]).values()) for s in range(len(d["stages"])))
        for key, gifts in (("pay", d.get("pay")), ("bonus", d.get("bonus"))):
            for n in range(gifts["kills"], most + 1, gifts["kills"]) if gifts else ():
                give = [self.gift("ore", gifts["ore"]), self.say("pay")] if key == "pay" else [self.gift("token", 1), ping("home"), self.say("bonus"), *self.play("gift")]
                self.add(people, [f'Kill("{ME}", "Any unit", At least, {n})'], give, keep=False)
        for i, (cost, gain) in enumerate(plan.trades(d), 1):
            self.add(people, [f'Bring("{ME}", "{u["token"]}", "trade {i}", At least, {cost})'],
                     [f'Remove Unit At Location("{ME}", "{u["token"]}", {cost}, "trade {i}")', self.gift("ticket", gain), self.say("trade", cost=cost, gain=gain)])
        if shop := d.get("shop"):
            there = f'Bring("{ME}", "{u["buyer"]}", "shop", At least, 1)'
            # 돈이 모자라면 아무 말 없이 그대로 둔다. 값은 비콘 옆 미네랄에 보이고, 돈이 모이면 바로 사진다.
            self.add(people, [there, f'Accumulate("{ME}", At least, {shop["ore"]}, ore)'],
                     [f'Set Resources("{ME}", Subtract, {shop["ore"]}, ore)', self.gift("ticket", shop["tickets"]), self.say("buy", cost=shop["ore"], gain=shop["tickets"]),
                      f'Move Unit("{ME}", "{u["buyer"]}", All, "shop", "home")'])      # 한 번 올리면 한 번만 산다
        for s, stage in enumerate(d["stages"][:-1]):    # 깬 단계의 상. 마지막 단계의 상은 쓸 데가 없다
            if got := stage.get("reward"):
                told = ", ".join(f"{plan.GIVES[k] if k == 'ore' else plan.fill(d, d['text']['names'][k])} {n}" + ("장" if k == "ticket" else "개" if k == "token" else "") for k, n in got.items())
                self.add(people, [at(NEXT), self.stage_is(s), var("out", "Exactly", 0)], [*(self.gift(k, n) for k, n in got.items()), self.say("reward", gift=told), *self.play("gift")])
        # 확률표는 올라선 순간 한 번만 보여 준다.
        for unit in [u["ticket"], *([u["token"]] if "token" in u else []), *([u["buyer"]] if "buyer" in u else [])]:
            self.add(people, [f'Bring("{ME}", "{unit}", "odds", At least, 1)', var("seen", "Exactly", 0)],
                     [show(plan.fill(d, d["text"]["odds_head"]) + "\n" + "\n".join(plan.odds(d))), put("seen", "Set To", 1)])
        self.add(people, [f'Bring("{ME}", "Men", "odds", Exactly, 0)'], [put("seen", "Set To", 0)])

    def upkeep(self) -> None:
        d, people, f, u = self.d, self.people, fight.facts(), self.d["units"]
        for x in set(u.values()):
            if fight.dat()[x]["spellcaster"]:
                self.add(people, [f'Command("{ME}", "{x}", At least, 1)'], [f'Modify Unit Energy("{ME}", "{x}", 0, 0, "Anywhere")'])
        for x in dict.fromkeys(p["unit"] for p in plan.fighters(d)):
            if n := f[x].get("hangar"):
                self.add(people, [f'Command("{ME}", "{x}", At least, 1)'], [f'Modify Unit Hangar Count("{ME}", "{x}", {n}, 0, "Anywhere")'])
        for i in range(1, self.outs + 1):
            self.add(people, [f'Bring("{ME}", "Men", "{OUTSIDE.format(i)}", At least, 1)'],
                     [f'Kill Unit At Location("{ME}", "Men", All, "{OUTSIDE.format(i)}")', self.say("out")])
        if set(plan.NESTS) & set(plan.buildings(d)):        # 해처리와 하이브가 낳는 라바. 뽑을 것이 없으니 치운다
            self.add(people, [f'Command("{ME}", "Zerg Larva", At least, 1)'], [f'Remove Unit("{ME}", "Zerg Larva")'])
        for b in plan.buildings(d):
            if b in plan.LIFTS:                 # 띄워서 싸움터를 가리지 못하게 한다
                for i, p in enumerate(self.people, 1):
                    for k in range(1, len(d["places"]["arenas"]) + 1):
                        self.add([p], [f'Bring("{ME}", "{b}", "arena {k}", At least, 1)'], [f'Move Unit("{ME}", "{b}", All, "arena {k}", "yard {i}")'])
        # 아직 할 것이 남았는지. 유닛과 복권만 센다. 지은 포토 캐논만 남으면 진다.
        own = {x for p in plan.fighters(d) for x in (p["unit"], *f[p["unit"]].get("forms", ()))}      # 뺏은 적은 빼고 본다
        odd = [x for x in plan.men(d) if x in own and any(not fight.touch(x, y) for s in range(len(d["stages"])) for y in plan.foes_of(d, s))]
        self.stalled(odd)
        left = [f'Command("{ME}", "{x}", At least, 1)' for x in [*(m for m in plan.men(d) if m not in odd), u["ticket"]]]
        if d.get("bonus"):
            left.append(f'Command("{ME}", "{u["token"]}", At least, {min(c for c, _ in plan.trades(d))})')
        if d.get("shop"):
            left.append(f'Accumulate("{ME}", At least, {d["shop"]["ore"]}, ore)')
        for has in left:
            self.add(people, [has], [put("ok", "Set To", 1)])
        if self.each:
            self.fall()
            self.add(people, [var("out", "At most", 1)], [put("alive", "Add", 1)])
        else:
            self.add(people, [var("ok", "At least", 1)], [put("alive", "Add", 1)])
        self.add(people, ["Always()"], [put("ok", "Set To", 0)])
        for n in range(1, d["rules"]["lives"]) if not self.each else ():
            self.add(people, [at(RETRY), var("lives", "Exactly", n)], [*self.comeback(), self.say("life", lives=n)])
        if d["rules"].get("win") == "last":     # 떨어진 사람은 진다. 이기는 사람에게는 한 바퀴에 함께 준다
            self.add(people, [at(WON), var("out", "Exactly", 2)], [self.say("lost"), *self.play("lost"), "Defeat()"], keep=False)
            self.add(people, [at(WON), var("out", "At most", 1)], [self.say("won"), *self.play("won"), "Victory()"], keep=False)
        else:
            self.add(people, [at(WON)], [self.say("won"), *self.play("won"), "Victory()"], keep=False)
        self.add(people, [at(LOST)], [self.say("lost"), *self.play("lost"), "Defeat()"], keep=False)

    def stalled(self, units: list[str]) -> None:
        """적과 서로 못 때리는 유닛(땅만 때리는 적 앞의 발키리 등)은 그런 적만 남으면 안 센다. 세면 이기지도 지지도 않고 멈춘다."""
        d = self.d
        for x in units:
            have = f'Command("{ME}", "{x}", At least, 1)'
            self.add(self.people, [have, var("phase", "At most", START)], [put("ok", "Set To", 1)])
            for s in range(len(d["stages"])):
                here, last = [have, at(FIGHT), self.stage_is(s)], len(plan.waves(d, s))
                self.add(self.people, [*here, var("wave", "At most", last - 1)], [put("ok", "Set To", 1)])       # 아직 덜 나왔다
                for y in plan.foes_of(d, s):
                    if fight.touch(x, y):
                        for who, k, _ in self.fronts(s):
                            self.add(who, [*here, f'Bring("{BOSS}", "{y}", "arena {k}", At least, 1)'], [put("ok", "Set To", 1)])

    def comeback(self) -> list[str]:
        n = balance.comeback(self.d)
        return [self.gift("ticket", n)] if n else []

    def patience(self) -> int:
        """다 잃었다고 보기까지 기다리는 바퀴. 아콘으로 합치는 동안은 유닛이 안 세어진다."""
        return 14 if any(p["unit"] == "Protoss High Templar" for p in plan.fighters(self.d)) else 3

    def fall(self) -> None:
        """저마다 싸울 때 한 사람이 다 잃은 것. 그 사람 싸움터의 적을 치우고, 목숨이 남았으면 다음 단계에 돌아온다."""
        here = [var("phase", "At least", PREP), var("phase", "At most", FIGHT), var("out", "Exactly", 0)]
        self.add(self.people, [var("ok", "At least", 1)], [put("idle", "Set To", 0)])
        self.add(self.people, [*here, var("ok", "Exactly", 0)], [put("idle", "Add", 1)])
        for i, p in enumerate(self.people, 1):
            gone = [*here, var("idle", "At least", self.patience())]
            wipe = [f'Remove Unit At Location("{BOSS}", "Men", All, "arena {i}")', put("idle", "Set To", 0), put("life", "Subtract", 1)]
            last = len(self.d["stages"])        # 마지막 단계에는 돌아올 다음 단계가 없다
            for n in range(2, self.d["rules"]["lives"] + 1) if last > 1 else ():
                self.add([p], [*gone, var("life", "Exactly", n), var("stage", "At most", last - 1)], [*wipe, put("out", "Set To", 1), *self.comeback(), self.say("life", lives=n - 1)])
            self.add([p], gone, [*wipe, put("out", "Set To", 2), self.say("gone")])

    # --- 적 ---
    def enter(self, wave: dict, front) -> tuple[list, list, list, list]:
        """한 묶음이 나오는 (트리거 주인, 조건, 만들기, 명령). 저마다 싸우면 그 사람의 트리거가 자기 싸움터에 만든다."""
        who, k, _ = front
        owners, spots = who if self.each else [BOSS], list(self.d["places"]["arenas"][k - 1]["foes"])
        make, move, turn = [], [], 0
        for u, n in wave["foes"].items():
            share = [n // len(wave["from"]) + (i < n % len(wave["from"])) for i in range(len(wave["from"]))]
            share = share[-turn % len(share):] + share[:-turn % len(share)]        # 하나씩 남는 것이 늘 첫 자리로 몰리지 않게
            turn += 1
            for name, m in zip(wave["from"], share):
                foe = f"foe {k}-{spots.index(name) + 1}"
                if m:
                    make.append(self.spawn(BOSS, u, m, foe))
                if m and wave["order"] != "hold" and fight.facts()[u]["speed"][0]:
                    move.append(f'Order("{BOSS}", "{u}", "{foe}", "start {k}", {wave["order"]})')
        live = [var("out", "Exactly", 0)] if self.each else []
        return owners, live, make, move

    def foes(self) -> None:
        d = self.d
        for s in range(len(d["stages"])):
            for low, high, group in plan.variants(d, s):
                for j, w in enumerate(group, 1):
                    for front in self.fronts(s):
                        owners, live, make, move = self.enter(w, front)
                        here = [at(FIGHT), self.stage_is(s), *self.sized(low, high), *live]
                        self.add(owners, [*here, var("call", "Exactly", j), var("clock", "At least", 1)], [*make, *move])
                        if move:                # 막 나온 유닛이 명령을 못 받는 일이 있어 다음 바퀴에 한 번 더 시킨다
                            self.add(owners, [*here, var("again", "Exactly", j)], move)
                        if j == 1:
                            continue
                        spots = list(d["places"]["arenas"][front[1] - 1]["foes"])
                        text = show(plan.fill(d, w["say"], foes=plan.listing(d, w["foes"]))) if "say" in w else self.say("wave", foes=plan.listing(d, w["foes"]))
                        self.add(front[0], [*here[:2], *self.sized(low, high), var("call", "Exactly", j)],
                                 [text, *(ping(f"foe {front[1]}-{spots.index(x) + 1}") for x in w["from"]), *self.play("wave", w.get("sound"))])
        for who, k, when in self.fronts():
            self.add(who, [at(FIGHT), var("call", "Exactly", 1), *when], [self.say("fight"), ping(f"foe {k}-1")])

    def aims(self) -> None:
        """잡으면 끝나는 적(leader)이 죽으면 그 싸움터의 나머지를 치운다. 그러면 다 잡은 것과 같아진다."""
        d = self.d
        for s, stage in enumerate(d["stages"]):
            chief = (stage.get("aim") or {}).get("leader")
            if not chief:
                continue
            last = max(j for j, w in enumerate(plan.waves(d, s), 1) if chief in w["foes"])
            for who, k, _ in self.fronts(s):
                self.add(who if self.each else [BOSS], [at(FIGHT), self.stage_is(s), var("wave", "At least", last), var("call", "Exactly", 0), f'Bring("{BOSS}", "{chief}", "arena {k}", Exactly, 0)'],
                         [f'Remove Unit At Location("{BOSS}", "Men", All, "arena {k}")'] + ([] if self.each else [put("wave", "Set To", len(plan.waves(d, s)))]))

    # --- 진행 쪽 ---
    def drive(self) -> None:
        d, me = self.d, [BOSS]
        arenas = range(1, len(d["places"]["arenas"]) + 1)
        wipe = [f'Remove Unit At Location("{BOSS}", "Men", All, "arena {k}")' for k in arenas]
        self.add(me, [var("news", "At least", 1)], [put("news", "Set To", 0)])
        # 인원 보정은 적이 나올 때 남아 있는 사람을 센다. 떨어져서 구경하는 사람도 세고, 나간 사람은 뺀다. 저마다 싸우면 쓰지 않는다.
        for n in range(1, d["players"]) if not self.each else ():
            left = [var("crew", "Exactly", n), var("size", "At least", n + 1)]
            self.add(me, [at(PREP), *left], [put("size", "Set To", n), put("news", "Set To", 1)])
            self.add(me, [var("phase", "At least", START), var("phase", "At most", FIGHT), *left], [put("size", "Set To", n)])
        # 앞의 것을 받아 넘기는 트리거가 먼저, 새 박자를 만드는 트리거가 나중이다. 그래야 사람이 박자마다 한 바퀴씩 본다.
        self.add(me, [at(OPEN)], [go(PREP), *([f'Set Countdown Timer(Set To, {d["prep"]})'] if d.get("prep") else []), put("quiet", "Set To", 0)]
                 + [f'Remove Unit At Location("Player 12", "Men", All, "arena {k}")' for k in arenas if self.apart(k)] + [f'Remove Unit("Player 12", "{d["units"]["starter"]}")'])
        for n in range(1, d["players"] + 1):
            self.add(me, [at(NEXT), var("crew", "Exactly", n)], [put("size", "Set To", n), put("stage", "Add", 1), go(OPEN), put("news", "Set To", 1)])
        self.add(me, [at(RETRY)], [*wipe, go(OPEN), put("news", "Set To", 1)])
        if d.get("prep"):                       # 안 적으면 방장이 시작 유닛을 올릴 때까지 기다린다
            self.add(me, [at(PREP), "Countdown Timer(At most, 0)"], [go(START)])
        for s, stage in enumerate(d["stages"]):
            if hold := (stage.get("aim") or {}).get("hold"):
                self.add(me, [at(START), self.stage_is(s)], [go(FIGHT), f"Set Countdown Timer(Set To, {hold})", put("call", "Set To", 1), put("wave", "Set To", 0), put("clock", "Set To", 0)])
        self.add(me, [at(START)], [go(FIGHT), "Set Countdown Timer(Set To, 0)", put("call", "Set To", 1), put("wave", "Set To", 0), put("clock", "Set To", 0)])
        self.each or self.foes()
        most = max(len(plan.waves(d, s)) for s in range(len(d["stages"])))
        self.add(me, [var("again", "At least", 1)], [put("again", "Set To", 0)])
        for j in range(1, most + 1):            # call 은 사람이 한 바퀴 본 뒤에 거둔다. START 에서 막 넘어온 바퀴에는 clock 이 0 이라 적도 아직 안 나온다
            self.add(me, [at(FIGHT), var("call", "Exactly", j), var("clock", "At least", 1)], [put("wave", "Set To", j), put("again", "Set To", j), put("call", "Set To", 0)])
        self.add(me, [at(FIGHT)], [put("clock", "Add", TICK)])
        for x in dict.fromkeys(u for s in range(len(d["stages"])) for u in plan.foes_of(d, s)):
            if n := fight.facts()[x].get("hangar"):
                self.add(me, [f'Command("{BOSS}", "{x}", At least, 1)'], [f'Modify Unit Hangar Count("{BOSS}", "{x}", {n}, 0, "Anywhere")'])
        if d["rules"].get("win") == "last":     # 둘 넘게 시작해 하나만 남으면 끝난다. 단계를 넘기기 전에 본다
            self.add(me, [var("phase", "At least", PREP), var("phase", "At most", FIGHT), var("size", "At least", 2), var("alive", "Exactly", 1)], [*wipe, go(WON)])
        self.each or self.aims()
        for s, stage in enumerate(d["stages"]):
            group, last = plan.waves(d, s), s == len(d["stages"]) - 1
            here = [at(FIGHT), self.stage_is(s), var("call", "Exactly", 0)]
            dead = [f'Command("{BOSS}", "{u}", Exactly, 0)' for u in plan.foes_of(d, s)] + ([var("alive", "At least", 1)] if self.each else [])
            for j, w in enumerate(group[1:], 2):    # 때가 되거나 앞의 적을 다 잡으면 다음 묶음이 온다
                if w["after"] != "clear":
                    self.add(me, [*here, var("wave", "Exactly", j - 1), var("clock", "At least", w["after"])], [put("call", "Set To", j)])
                self.add(me, [*here, var("wave", "Exactly", j - 1), *dead], [put("call", "Set To", j)])
            done = [go(WON if last else NEXT), "Set Countdown Timer(Set To, 0)"]
            self.add(me, [*here, var("wave", "Exactly", len(group)), *dead], done)
            if (stage.get("aim") or {}).get("hold"):
                self.add(me, [*here, var("wave", "At least", 1), "Countdown Timer(At most, 0)"], [*wipe, *done])
        # 단계를 깨면서 함께 죽은 것은 위에서 이미 통과로 넘어갔다.
        self.add(me, [var("alive", "At least", 1)], [put("quiet", "Set To", 0)])
        busy = [var("phase", "At least", PREP), var("phase", "At most", FIGHT)]
        self.add(me, [*busy, var("alive", "Exactly", 0)], [put("quiet", "Add", 1)])
        lose = [*busy, var("quiet", "At least", 2 if self.each else self.patience())]
        if not self.each and d["rules"]["lives"] > 1:
            self.add(me, [*lose, var("lives", "At least", 2)], [put("lives", "Subtract", 1), put("quiet", "Set To", 0), go(RETRY)])
        self.add(me, [*lose, *([] if self.each else [var("lives", "At most", 1)])], [go(LOST)])
        if self.each:                           # 나간 사람의 싸움터에 남은 적을 치운다. 리빌러가 없으면 그 자리에 사람이 없다
            for i, p in enumerate(self.people, 1):
                self.add(me, [f'Bring("{p}", "Map Revealer", "arena {i}", Exactly, 0)', f'Bring("{BOSS}", "Men", "arena {i}", At least, 1)'], [wipe[i - 1]])
        self.add(me, ["Elapsed Time(At least, 3)"], [go(NEXT)], keep=False)
        self.add(me, ["Always()"], [put(k, "Set To", 0) for k in ("crew", "host", "alive")])

    def apart(self, k: int) -> bool:
        """이 싸움터에 중립 유닛을 세워 두지 않았나. 복권방이 싸움터 안이면 견본까지 지워진다."""
        return not self.d.get("_joined")

    def text(self) -> str:
        self.begin()
        self.open_stage()
        self.scratch()
        self.rewards()
        if self.each:
            self.foes()
            self.aims()
        self.upkeep()
        self.drive()
        return scmap.TRIGGER_SEP.join(self.out)


def briefing(d: dict) -> str:
    who = 'Briefing("All players"){\n'
    goal = esc(plan.fill(d, d["text"]["description"]))
    body = [f'\tShow Portrait("{d["units"]["ticket"]}", 0);\n']
    for line in d["text"]["briefing"]:
        line = plan.fill(d, line)
        ms = 3000 + 90 * len(line)              # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])
