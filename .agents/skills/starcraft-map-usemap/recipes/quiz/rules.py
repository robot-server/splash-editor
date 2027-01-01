"""한 판의 흐름을 트리거 글로 옮긴다. 글, 문제, 수치는 모두 설계에서 온다.

차례를 넘김(NEXT) → 안 나온 문제를 랜덤으로 뽑음(DRAW) → 모여서 알림을 읽음(READY) → 문제가 뜨고 답이 되는 땅으로 걸어감(ASK)
→ 서 있는 땅을 봄(JUDGE) → 답과 풀이, 벌과 상(REVEAL) → 다음 차례. 끝나면 점수를 견주고(CALC) 승패를 준다(FINISH).

한 바퀴(약 0.084초)는 사람 → P8 차례로 돈다. 단계는 P8 의 맨 뒤에서만 바뀌므로 사람들이 모든 단계를 꼭 한 바퀴씩 본다.
기다림은 Wait 가 아니라 바퀴를 세어 한다. Wait 는 한 사람의 다른 트리거까지 붙잡는다.
"""
from __future__ import annotations

import collections
import math
import re

import bank
from bank import ticks

SYSTEM, TEAM, ME, NOBODY = "Player 8", "Force 1", "Current Player", "Player 12"
SEP = "\n\n//-----------------------------------------------------------------//\n\n"
INTRO, NEXT, DRAW, READY, ASK, JUDGE, REVEAL, CALC, FINISH = range(9)
QUIZ, VOTE, BREAK = range(3)
LUCK = 99                                    # 답을 아직 안 정한 찍기 문제
AGAIN = 4                                    # 문제를 몇 초마다 다시 띄우나. 화면의 글은 시간이 지나면 사라진다
DICE = [f"Switch{i}" for i in range(249, 257)]          # 랜덤에 쓰는 스위치. 앞쪽은 문제마다 하나씩, 이미 나왔는지를 적는다
MOST_Q = 240

SHARED = ("phase fresh go slot q kind pool bd lastbd ans pt lv left hold wait tell here alive playn right last undo cleared clears misses worth revive safe topic solo crowd top sides over tries "
          "rv rvok rvon reached").split()
OWN = "out lives ok pick first bet streak play won rc gd".split()


def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(body) > 64 or len(conditions) > 16:
        raise ValueError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개입니다. 16개, 64개까지입니다. show 의 할 일을 시간을 나눠 적으세요")
    who = ",".join(f'"{o}"' for o in owners)
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions or ["Always()"])
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def scale(v, n: int) -> list[int]:
    """사람 수마다 쓸 값. 정수면 늘 같다. 설계가 일부러 [혼자, 모두] 로 적었을 때만 사이를 고르게 채운다."""
    low, high = v if isinstance(v, list) else (v, v)
    return [round(low + (high - low) * i / max(1, n - 1)) for i in range(n)]


class Say:
    """설계에서 글을 꺼내 자리표를 채운다."""

    def __init__(self, d):
        self.d = d
        w = d["rules"]["win"]
        self.base = {"total": sum(not s.get("revive") for s in bank.asks(d)), "goal": w.get("goal", ""), "misses": w.get("misses", ""), "alone": w.get("alone", ""), "reach": w.get("reach", "")}

    def __call__(self, key, **table):
        return self.fill(self.d["text"][key], {**self.base, **table}, f"text.{key}")

    def fill(self, text, table, where):
        def one(m):
            if m[1] not in table:
                raise ValueError(f"{where}: 모르는 자리표 {{{m[1]}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
            return str(table[m[1]])
        return re.sub(r"\{([^{}\s]+)\}", one, text)

    def land(self, board, i):
        return next(x["name"] for x in self.d["boards"][board]["lands"] if x["id"] == i)

    def question(self, q):
        rows = [self("pick", land=self.land(q["board"], x["id"]), text=q["picks"][x["id"]]) for x in self.d["boards"][q["board"]]["lands"]] if "picks" in q else []
        return self("question", ask=q["ask"], picks="\n".join(rows)).rstrip("\n")

    def reveal(self, q, answer=None):
        a = answer or q["answer"]
        if a == "?":
            a = self.d["boards"][q["board"]]["lands"][0]["id"]
        name = self.land(q["board"], a)
        return self("reveal", answer=re.sub("[\2-\7]", "", self("pick", land=name, text=q["picks"][a])).strip() if "picks" in q else name, why=q["why"]).rstrip("\n")

    @staticmethod
    def pad(text, rows):
        """늘 같은 줄 수로 채운다. 그래야 다시 띄워도 같은 자리에 나오고 옛글이 밀려 올라가 사라진다."""
        return text + "\n" * max(0, rows - 1 - text.count("\n"))


def cells(d, stats) -> dict[str, str]:
    """값 이름 → 그 값을 적어 둘 유닛의 죽은 수. 이 맵에 안 나오는 건물부터 쓰고, 모자라면 게임이 만들 수 없는 유닛을 쓴다."""
    used = set(bank.cast(d))
    # splash-cli 가 "Unused Zerg Building 2" 를 1 로 저장한다. 두 값이 한 칸이 되어 문제가 영영 안 떴다(2027-01-01)
    used |= {"Unused Zerg Building 1", "Unused Zerg Building 2", "Zerg Hatchery", "Zerg Lair", "Zerg Hive", "Terran Nuclear Silo", "Start Location"}
    rows = sorted(stats.items(), key=lambda x: x[1]["id"])
    free = [n for n, r in rows if n not in used and 106 <= r["id"] <= 175 and r["staredit_avail"] & 2]
    free += [n for n, r in rows if n not in used and r["id"] >= 119 and not r["staredit_avail"] & 2]
    wide, teams = max(len(b["lands"]) for b in d["boards"].values()), len(d["rules"].get("teams", []))
    want = SHARED + [f"{k}{i}" for i in range(1, wide + 1) for k in ("v", "run")] + [f"{k}{t}" for t in range(1, teams + 1) for k in ("th", "tp", "tr", "tw", "tv")]
    if len(free) < len(want):
        raise ValueError("값을 적어 둘 유닛이 모자랍니다. 맵에 나오는 건물 종류를 줄이세요")
    return {**dict(zip(want, free)), **dict(zip(OWN, free))}


class Rules:
    def __init__(self, d, say, stats, reach):
        self.d, self.say, self.stats, self.reach = d, say, stats, reach
        self.r, self.w, self.by, self.n = d["rules"], d["rules"]["win"], d["rules"]["win"]["by"], d["players"]
        self.people, self.runner = [f"Player {i}" for i in range(1, self.n + 1)], d["runner"]
        self.cell, self.human, self.system = cells(d, stats), [], []
        self.board = {k: i for i, k in enumerate(d["boards"], 1)}
        self.life = "lives" in self.r
        self.teams = [[f"Player {p}" for p in t["people"]] for t in self.r["teams"]] if self.by == "team" else []
        self.each = self.r.get("team_count", "each") == "each"
        self.rival = self.r.get("rival")
        self.last = len(d["course"])
        self.wide = max(len(b["lands"]) for b in d["boards"].values())
        # 카드: 문제와, 투표나 쉬는 차례. 번호가 q 값이다
        self.cards = [{**q, "kind": QUIZ} for q in d["questions"]] + [{**s, "kind": VOTE if "vote" in s else BREAK, "id": f"#{i}"} for i, s in enumerate(d["course"], 1) if "vote" in s or "break" in s]
        self.num = {c["id"]: i for i, c in enumerate(self.cards, 1)}
        if len(d["questions"]) > MOST_Q:
            raise ValueError(f"questions: {len(d['questions'])}개입니다. {MOST_Q}개까지입니다")

    # --- 짧은 말 ---
    def var(self, name, how, n, who=None):
        return f'Deaths("{who or (ME if name in OWN else SYSTEM)}", "{self.cell[name]}", {how}, {n})'

    def put(self, name, how, n, who=None):
        return f'Set Deaths("{who or (ME if name in OWN else SYSTEM)}", "{self.cell[name]}", {how}, {n})'

    def eq(self, name, n):
        return self.var(name, "Exactly", n)

    def ge(self, name, n):
        return self.var(name, "At least", n)

    def le(self, name, n):
        return self.var(name, "At most", n)

    def to(self, name, n):
        return self.put(name, "Set To", n)

    def up(self, name, n=1):
        return self.put(name, "Add", n)

    def folk(self, conds, acts, who=None, **kw):
        self.human.append(trig(who or self.people, conds, acts, **kw))

    def sys(self, conds, acts, **kw):
        self.system.append(trig([SYSTEM], conds, acts, **kw))

    def show(self, text):
        return f'Display Text Message(Always Display, "{esc(text)}")'

    def wav(self, key):
        return [self.play(self.d["sounds"][key])] if key in self.d["sounds"] else []

    @staticmethod
    def play(path):
        return f'Play WAV("{esc(path)}", 0)'

    @staticmethod
    def spot(board, copy, key):
        return f"{board}{copy} {key}"

    def copies(self, board):
        """(주인들, 몇 번째 자리). 다 같이 쓰는 무대는 하나, 따로 쓰는 무대는 사람마다 하나."""
        return [(self.people, 1)] if len(self.d["boards"][board]["at"]) == 1 else [([p], i) for i, p in enumerate(self.people, 1)]

    def view(self, board, copy):
        return self.spot(board, copy, "view" if "view" in self.d["boards"][board] else "start")

    def places(self, board):
        return range(1, len(self.d["boards"][board]["at"]) + 1)

    def bring(self, where, unit=None, who=ME, how="At least", n=1):
        return f'Bring("{who}", "{unit or self.runner}", "{where}", {how}, {n})'

    def none(self):
        return self.bring("Anywhere", how="At most", n=0)

    def fell(self):
        return f'Kill Unit At Location("{ME}", "{self.runner}", All, "Anywhere")'

    def hud(self, what, how, n):
        return [f'Set Resources("{ME}", {how}, {n}, {k})' for k in ("ore", "gas") if self.d["hud"][k] == what]

    @staticmethod
    def face(j, bits):
        return [f'Switch("{DICE[i]}", {"set" if j >> i & 1 else "not set"})' for i in range(bits)]

    def groups(self):
        """점수를 함께 올리는 사람들. 팀이 아니면 저마다."""
        return [(t, m) for t, m in enumerate(self.teams, 1)] if self.teams else [(0, self.people)]

    def score(self, mates, how, n):
        return [f'Set Score("{p}", {how}, {n}, Custom)' for p in (mates if self.teams else [ME])]

    def lose_score(self, conds, mates, n, acts=()):
        """점수를 깎는다. 모자라면 0 에서 멈춘다."""
        if n:
            self.folk(conds + [f'Score("{ME}", Custom, At most, {n - 1})'], self.score(mates, "Set To", 0), who=mates)
            self.folk(conds + [f'Score("{ME}", Custom, At least, {n})'], self.score(mates, "Subtract", n), who=mates)

    def gain_life(self, n):
        return [self.up("lives", n)] + self.hud("lives", "Add", n)

    def limit(self, q):
        return ticks(bank.limit(self.d, self.stats, self.reach, q, self.say))

    # --- 전체 ---
    def build(self, extra=""):
        d, start = self.d, self.d["start"]["board"]
        for who, k in self.copies(start):
            for p in who:                    # 처음 한 번
                self.human.append(trig([p], [], [f'Set Alliance Status("{q}", Ally)' for q in [*self.people, SYSTEM] if q != p]
                                       + [f'Set Mission Objectives("{esc(self.say("objectives"))}")', self.show(self.say("intro")), f'Center View("{self.view(start, k)}")'], keep=False))
        board = d["hud"]["board"]
        self.sys([], [f'Set Alliance Status("{p}", Ally)' for p in self.people] + [self.to("wait", ticks(d["start"]["seconds"])), self.to("bd", self.board[start]), self.to("fresh", 1), self.to("worth", 1),
                 f'Leader Board Points("{esc(self.say("board"))}", Custom)' if board == "points" else f'Leader Board Resources("{esc(self.say("board"))}", {board})',
                 f'Leaderboard Computer Players({"enabled" if self.rival and self.rival["when"] == "always" else "disabled"})'], keep=False)
        self.folk([], [self.up("here"), f'Set Invincibility("{ME}", "{self.runner}", "Anywhere", enabled)'])
        self.folk([self.eq("out", 0)], [self.up("alive")])
        self.intro()
        self.next()
        self.draw()
        self.ready()
        self.ask()
        self.judge()
        self.reveal()
        self.calc()
        self.finish()
        if extra.strip():
            self.system.append(fill(extra, self).strip())
        self.turn()
        hyper = trig([SYSTEM], [], ["Wait(0)"] * 63)
        return SEP.join(self.human + self.system + [hyper] * 3) + "\n"

    def intro(self):
        at, start = [self.eq("phase", INTRO)], self.d["start"]["board"]
        for who, k in self.copies(start):
            self.folk(at + [self.none()], [f'Create Unit("{ME}", "{self.runner}", 1, "{self.spot(start, k, "start")}")'], who=who)
        for t, mates in self.groups():
            if t:
                self.folk(at + [self.eq("wait", 3)], [self.to(f"th{t}", 1)], who=mates)
        if self.life:
            for v in sorted(set(scale(self.r["lives"], self.n))):
                ks = [k for k, x in enumerate(scale(self.r["lives"], self.n), 1) if x == v]
                self.folk(at + [self.eq("wait", 1), self.ge("crowd", ks[0]), self.le("crowd", ks[-1])], [self.to("lives", v)] + self.hud("lives", "Set To", v))
        for k in range(1, self.n + 1):
            self.sys(at + [self.eq("wait", 3), self.eq("here", k)], [self.to("crowd", k)] + ([self.to("solo", 1)] if k == 1 else []))
        if self.teams:
            for t, _ in self.groups():
                self.sys(at + [self.eq("wait", 3), self.eq(f"th{t}", 1)], [self.up("sides")])
            self.sys(at + [self.eq("wait", 3), self.eq("sides", 1)], [self.to("solo", 1)])
        if self.rival:
            on = [self.to("rvon", 1), "Leaderboard Computer Players(enabled)", f'Create Unit("{SYSTEM}", "{self.rival["unit"]}", 1, "{self.spot(start, 1, "start")}")']
            self.sys(at + [self.eq("wait", 2)] + ([self.eq("solo", 1)] if self.rival["when"] == "alone" else []), on)
        self.sys(at + [self.eq("wait", 0), self.eq("fresh", 0)], [self.to("go", NEXT), self.to("slot", 1)])

    def next(self):
        at, d = [self.eq("phase", NEXT)], self.d
        self.folk(at, [self.to(v, 0) for v in ("ok", "pick", "first", "bet", "play", "won")])
        for i in self.board.values():
            self.sys(at + [self.eq("bd", i)], [self.to("lastbd", i)])
        self.sys(at, [self.to(v, 0) for v in ("q", "ans", "revive", "safe", "kind", "right", "playn", "last", "undo", "cleared", "tries", "top", "sides", "rv", "rvok")] + [self.to("worth", 1)]
                 + [self.to(f"v{i}", 0) for i in range(1, self.wide + 1)] + [self.to(f"{k}{t}", 0) for t, _ in self.groups() if t for k in ("tp", "tr", "tw", "tv")])
        self.clean(at)
        self.pool = {}
        rows = list(enumerate(d["course"], 1))
        if "overtime" in self.w:
            rows += [(self.last + i, {"draw": self.w["overtime"]["draw"]}) for i in range(1, self.w["overtime"]["max"] + 1)]
        for i, s in rows:
            here = at + [self.eq("slot", i)]
            if s.get("revive"):              # 아무도 안 떨어졌으면 건너뛴다
                for k in range(1, self.n + 1):
                    self.sys(here + [self.eq("here", k), self.eq("alive", k), self.eq("go", 0)], [self.up("slot"), self.to("go", NEXT)])
            acts = [self.to("go", DRAW)] + [self.to(k, int(s[k])) for k in ("worth", "revive", "safe") if s.get(k)]
            if "draw" in s and s["draw"] == "vote":
                for t, g in enumerate(self.topics(), 1):
                    self.sys(here + [self.eq("topic", t), self.eq("go", 0)], acts + [self.to("pool", self.pool.setdefault((g,), len(self.pool) + 1))])
            elif "draw" in s:
                self.sys(here + [self.eq("go", 0)], acts + [self.to("pool", self.pool.setdefault(bank.drawn(d, s)[0], len(self.pool) + 1))])
            else:
                c = self.cards[self.num[s.get("ask", f"#{i}")] - 1]
                self.sys(here + [self.eq("go", 0)], acts + self.deal(c) + ([self.to("topic", 0)] if "vote" in s else []))

    def topics(self):
        return sorted({p for s in self.d["course"] if "vote" in s for p in s["vote"].values()})

    def clean(self, at):
        """앞 문제에서 보여 준 유닛을 치운다."""
        shown = sorted({a[k]["unit"] for c in self.cards for a in c.get("show", []) for k in bank.SHOWS if k in a})
        for i in range(0, len(shown), 60):
            self.sys(at, [f'Remove Unit("{SYSTEM}", "{u}")' for u in shown[i:i + 60]])

    def deal(self, c):
        """카드 한 장을 내놓는다."""
        out = [self.to("q", self.num[c["id"]]), self.to("bd", self.board[c["board"]]), self.to("kind", c["kind"])]
        if c["kind"] != QUIZ:
            return out + [self.to("left", ticks(c["seconds"])), self.to("hold", ticks(3 if c["kind"] == VOTE else 1))]
        ids = bank.lands(self.d, c["board"])
        return out + [self.to("left", self.limit(c)), self.to("hold", ticks(bank.hold(self.d, c, self.say))), self.to("lv", c["level"]),
                      self.to("pt", c.get("points", self.r.get("points", {}).get("right", 1))), self.to("ans", LUCK if c["answer"] == "?" else ids.index(c["answer"]) + 1)]

    def draw(self):
        at, stock = [self.eq("phase", DRAW), self.eq("q", 0)], bank.pools(self.d)
        for group, num in self.pool.items():
            cards = [self.cards[self.num[q["id"]] - 1] for p in group for q in stock[p]]
            bits = max(1, math.ceil(math.log2(len(cards)))) if len(cards) > 1 else 0
            for lazy in (False, True):       # 오래 헛뽑으면 남은 것 가운데 앞의 것을 쓴다. 멈추지 않게 한다
                for j, q in enumerate(cards):
                    s = f"Switch{self.num[q['id']]}"
                    calm = []                # 같은 땅이 답인 문제가 정한 만큼 이어졌으면 다른 답을 먼저 찾는다
                    if self.r["same"] and q["answer"] != "?" and not lazy:
                        calm = [self.le(f"run{bank.lands(self.d, q['board']).index(q['answer']) + 1}", self.r["same"] - 1)]
                    self.sys(at + [self.eq("pool", num), f'Switch("{s}", not set)'] + ([self.ge("tries", 25)] if lazy else self.face(j, bits)) + calm, [f'Set Switch("{s}", set)'] + self.deal(q))
        self.sys([self.eq("phase", DRAW), self.ge("q", 1)], [self.to("go", READY), self.to("wait", ticks(self.d["pace"]["ready"]))])
        self.sys([self.eq("phase", DRAW)], [self.up("tries")])

    def ready(self):
        d, at = self.d, [self.eq("phase", READY)]
        new = at + [self.eq("fresh", 1)]
        self.folk(new + [self.eq("out", 0)], [self.to("play", 1)])
        if self.life:
            self.folk(new + [self.eq("out", 1), self.ge("revive", 1)], [self.to("play", 1)])
        for name, b in self.board.items():
            for who, k in self.copies(name):
                spot = self.spot(name, k, "start")
                call = [f'Move Unit("{ME}", "{self.runner}", All, "Anywhere", "{spot}")']
                view = [f'Center View("{self.view(name, k)}")']
                when = [[]] if self.r["gather"] == "each" else [[self.le("lastbd", b - 1)], [self.ge("lastbd", b + 1)]]
                for more in when:
                    self.folk(new + [self.eq("bd", b), self.eq("play", 1)] + more, call, who=who)
                    self.folk(new + [self.eq("bd", b)] + more, view, who=who)
                if self.life and self.r["gather"] == "stay":
                    self.folk(new + [self.eq("bd", b), self.eq("play", 1), self.eq("out", 1)], call, who=who)
                self.folk(at + [self.eq("bd", b), self.eq("play", 1), self.none()], [f'Create Unit("{ME}", "{self.runner}", 1, "{spot}")'], who=who)
        number, total = 0, self.say.base["total"]            # 패자부활전은 건너뛸 수 있어 번호에 안 넣는다
        for i, s in enumerate(d["course"], 1):
            quiz = ("draw" in s or "ask" in s) and not s.get("revive")
            number += quiz
            text = s.get("title") or (self.say("ready", number=number, worth=s.get("worth", 1)) if quiz else None)
            self.folk(new + [self.eq("slot", i)], ([self.show(text)] if text else []) + self.wav("ready") + self.hud("left", "Set To", total - number + quiz) or [self.to("ok", 0)])
        if "overtime" in self.w:
            self.folk(new + [self.ge("slot", self.last + 1)], [self.show(self.say("overtime"))] + self.wav("ready"))
        if any(q["answer"] == "?" for q in d["questions"]):
            for name, b in self.board.items():
                n = len(d["boards"][name]["lands"])
                bits = math.ceil(math.log2(n))
                for j in range(n):
                    self.sys(at + [self.ge("wait", 5), self.eq("ans", LUCK), self.eq("bd", b)] + self.face(j, bits), [self.to("ans", j + 1)])
            self.sys(at + [self.le("wait", 4), self.eq("ans", LUCK)], [self.to("ans", 1)])
        if self.rival:
            on = at + [self.eq("rvon", 1), self.eq("kind", QUIZ)]
            unit = self.rival["unit"]
            for name, b in self.board.items():
                for more in [[]] if self.r["gather"] == "each" else [[self.le("lastbd", b - 1)], [self.ge("lastbd", b + 1)]]:
                    self.sys(new + [self.eq("rvon", 1), self.eq("bd", b)] + more, [f'Move Unit("{SYSTEM}", "{unit}", All, "Anywhere", "{self.spot(name, 1, "start")}")'])
            for lv in sorted({q["level"] for q in d["questions"]}):
                for j in range(round(self.rival["odds"].get(str(lv), 0) * 8)):
                    self.sys(on + [self.eq("wait", 3), self.eq("lv", lv)] + self.face(j, 3), [self.to("rvok", 1)])
            for i in range(1, self.wide + 1):
                self.sys(on + [self.eq("wait", 2), self.eq("rvok", 1), self.eq("ans", i)], [self.to("rv", i)])
            for name, b in self.board.items():
                n = len(d["boards"][name]["lands"])
                for i in range(1, n + 1):
                    for coin in range(2 if n > 2 else 1):
                        self.sys(on + [self.eq("wait", 2), self.eq("rvok", 0), self.eq("bd", b), self.eq("ans", i)] + (self.face(coin, 1) if n > 2 else []), [self.to("rv", (i + coin) % n + 1)])
        self.sys(at + [self.eq("wait", 0), self.eq("fresh", 0)], [self.to("go", ASK), self.to("tell", 0)])

    def ask(self):
        d, at = self.d, [self.eq("phase", ASK)]
        for c in self.cards:
            text = Say.pad(self.say.question(c) if c["kind"] == QUIZ else self.say.fill(c["text"], self.say.base, "course.text"), bank.LINES)
            self.folk(at + [self.eq("tell", 0), self.eq("q", self.num[c["id"]])], [self.show(text)])
            self.acts(c)
        if self.wav("ask"):
            self.folk(at + [self.eq("fresh", 1)], self.wav("ask"))
        for s in (3, 2, 1) if self.wav("tick") else ():
            self.folk(at + [self.eq("left", ticks(s))], self.wav("tick"))
        if "early" in self.r:
            self.stood(at + [self.eq("left", ticks(self.r["early"]["left"])), self.eq("kind", QUIZ)], "first")
        spans = {self.limit(c) if c["kind"] == QUIZ else ticks(c["seconds"]) for c in self.cards}
        for t in sorted(spans):              # 화면 시계는 16프레임에 1 씩 준다
            self.sys(at + [self.eq("fresh", 1), self.eq("left", t)], [f"Set Countdown Timer(Set To, {max(1, round(t / 8))})"])
        if self.rival:
            for name, b in self.board.items():
                for i, land in enumerate(bank.lands(d, name), 1):
                    self.sys(at + [self.eq("left", ticks(self.rival["early"])), self.eq("rvon", 1), self.eq("rv", i), self.eq("bd", b)],
                             [f'Order("{SYSTEM}", "{self.rival["unit"]}", "Anywhere", "{self.spot(name, 1, land)}", move)'])
        self.sys(at, [self.put("left", "Subtract", 1)])
        self.sys(at + [self.eq("tell", 0)], [self.to("tell", ticks(AGAIN) + 1)])
        self.sys(at, [self.put("tell", "Subtract", 1)])
        self.sys(at + [self.eq("left", 0)], [self.to("go", JUDGE)])

    def acts(self, c):
        """문제와 함께 보여 줄 것. 같은 때에 할 일은 한 트리거에 묶는다."""
        limit = self.limit(c) if c["kind"] == QUIZ else ticks(c["seconds"])
        by_time = collections.OrderedDict()
        for a in sorted(c.get("show", []), key=lambda a: a["at"]):
            left = limit - (0 if not a["at"] else ticks(a["at"]))
            if left < 1:
                raise ValueError(f"{c['id']}.show: {a['at']}초에 할 일이 푸는 시간 {limit / bank.TPS:.0f}초 밖입니다")
            by_time.setdefault(left, []).append(a)
        for left, rows in by_time.items():
            on = [self.eq("phase", ASK), self.eq("q", self.num[c["id"]]), self.eq("left", left)]
            sys, folk = [], []
            for a in rows:
                k = next(k for k in a if k != "at")
                v = a[k]
                if k == "say":
                    folk.append(self.show(v))
                elif k == "sound":
                    folk.append(self.play(v))
                elif k in ("boom", "gift"):
                    self.hit(c, on, k, v)
                    if v.get("burst"):
                        for p in self.places(c["board"]):
                            spot = self.spot(c["board"], p, v["in"])
                            sys += [f'Create Unit("{SYSTEM}", "{v["burst"]}", {v.get("n", 1)}, "{spot}")', f'Kill Unit At Location("{SYSTEM}", "{v["burst"]}", All, "{spot}")']
                else:
                    for p in self.places(c["board"]):
                        spot = lambda key: self.spot(c["board"], p, v[key]) if key in v else "Anywhere"
                        u, n = v["unit"], v.get("n", "All")
                        sys += {"make": lambda: [f'Create Unit("{SYSTEM}", "{u}", {n}, "{spot("in")}")', f'Set Invincibility("{SYSTEM}", "{u}", "{spot("in")}", enabled)'],
                                "order": lambda: [f'Order("{SYSTEM}", "{u}", "{spot("from")}", "{spot("to")}", {v["how"]})'],
                                "move": lambda: [f'Move Unit("{SYSTEM}", "{u}", All, "{spot("from")}", "{spot("to")}")'],
                                "remove": lambda: [f'Remove Unit At Location("{SYSTEM}", "{u}", {n}, "{spot("in")}")'],
                                "kill": lambda: [f'Kill Unit At Location("{SYSTEM}", "{u}", {n}, "{spot("in")}")']}[k]()
            for who, out in ((self.folk, folk), (self.sys, sys)):
                for i in range(0, len(out), 62):
                    who(on, out[i:i + 62])

    def hit(self, c, on, k, v):
        """쉬는 시간에 그 자리에 선 사람을 떨어뜨리거나 무엇을 준다."""
        for t, mates in self.groups():
            for who, p in self.copies(c["board"]):
                who = [x for x in who if x in mates]
                if not who:
                    continue
                here = on + [self.eq("play", 1), self.eq("out", 0), self.bring(self.spot(c["board"], p, v["in"]))]
                if k == "gift":
                    self.folk(here, (self.score(mates, "Add", v["points"]) if v.get("points") else []) + (self.gain_life(v["lives"]) if v.get("lives") else []) + ([self.show(v["text"])] if "text" in v else []), who=who)
                    continue
                if self.life:
                    self.folk(here + [self.le("lives", 1)], [self.to("out", 1), self.to("lives", 0)] + self.hud("lives", "Set To", 0) + [self.show(self.say("out")), self.fell()] + self.wav("out"), who=who)
                    self.folk(here + [self.ge("lives", 2)], [self.put("lives", "Subtract", 1)] + self.hud("lives", "Subtract", 1) + [self.show(self.say("hit")), self.fell()] + self.wav("wrong"), who=who)
                else:
                    n = self.r.get("points", {}).get("wrong", 0)
                    if n:
                        self.folk(here + [f'Score("{ME}", Custom, At most, {n - 1})'], self.score(mates, "Set To", 0) + [self.show(self.say("hit")), self.fell()] + self.wav("wrong"), who=who)
                    self.folk(here + ([f'Score("{ME}", Custom, At least, {n})'] if n else []), (self.score(mates, "Subtract", n) if n else []) + [self.show(self.say("hit")), self.fell()] + self.wav("wrong"), who=who)

    def stood(self, on, name, inner=False):
        """어느 땅에 서 있는지를 적는다. 땅 사이가 떨어져 있어 두 곳에 걸칠 수 없다."""
        for board, b in self.board.items():
            for who, k in self.copies(board):
                for i, land in enumerate(self.d["boards"][board]["lands"], 1):
                    self.folk(on + [self.eq("bd", b), self.eq("play", 1), self.bring(self.spot(board, k, land["id"] + (" inner" if inner else "")))], [self.to(name, 1 if inner else i)], who=who)

    def judge(self):
        at, w = [self.eq("phase", JUDGE)], self.w
        quiz = at + [self.eq("kind", QUIZ), self.eq("play", 1)]
        self.stood(at, "pick")
        if "bet" in self.r:
            self.stood(at + [self.eq("kind", QUIZ)], "bet", inner=True)
        for i in range(1, self.wide + 1):
            self.folk(quiz + [self.eq("pick", i), self.eq("ans", i)], [self.to("ok", 1)])
            if any("vote" in s for s in self.d["course"]):
                self.folk(at + [self.eq("kind", VOTE), self.eq("pick", i)], [self.up(f"v{i}")])
        self.folk(quiz, [self.up("playn")])
        self.folk(quiz + [self.eq("ok", 1)], [self.up("right")])
        for t, mates in self.groups():
            if t:
                self.folk(quiz, [self.up(f"tp{t}")], who=mates)
                self.folk(quiz + [self.eq("ok", 1)], [self.up(f"tr{t}")], who=mates)
        if w.get("wipe") == "undo":
            for bet in (0, 1) if "bet" in self.r else (None,):
                self.folk(quiz + [self.eq("ok", 0), self.eq("out", 0), self.eq("safe", 0), self.le("lives", 1 + (self.r["bet"].get("lives", 0) if bet else 0))] + ([self.eq("bet", bet)] if bet is not None else []), [self.up("last")])
            for k in range(2, self.n + 1):
                self.sys(at + [self.eq("last", k), self.eq("alive", k)], [self.to("undo", 1)])
        need = lambda v, k: {"half": math.ceil(k / 2), "most": k // 2 + 1, "all": k, "any": 1, "each": 1}[v] if isinstance(v, str) else min(k, v)
        if self.by == "clear":
            for k in range(1, self.n + 1):
                self.sys(at + [self.eq("kind", QUIZ), self.eq("cleared", 0), self.eq("playn", k), self.ge("right", need(w["need"], k))], [self.to("cleared", 1), self.up("clears")])
            self.sys(at + [self.eq("kind", QUIZ), self.eq("cleared", 0), self.ge("playn", 1)], [self.up("misses")])
        if self.teams and not self.each:
            for t, mates in self.groups():
                for k in range(1, len(mates) + 1):
                    self.sys(at + [self.eq(f"tp{t}", k), self.ge(f"tr{t}", need(self.r["team_count"], k))], [self.to(f"tw{t}", 1)])
        for i, s in enumerate(self.d["course"], 1):
            if "vote" in s:                  # 가장 많이 선 땅. 같으면 앞의 땅
                ids = [x for x in bank.lands(self.d, s["board"])]
                for k in range(self.n, 0, -1):
                    for j, land in enumerate(ids, 1):
                        if land in s["vote"]:
                            self.sys(at + [self.eq("slot", i), self.eq("topic", 0), self.ge(f"v{j}", k)], [self.to("topic", self.topics().index(s["vote"][land]) + 1)])
                first = next(iter(s["vote"].values()))
                self.sys(at + [self.eq("slot", i), self.eq("topic", 0)], [self.to("topic", self.topics().index(first) + 1)])
        self.sys(at, [self.to("go", REVEAL)])

    def reveal(self):
        d, r, at = self.d, self.r, [self.eq("phase", REVEAL)]
        new = at + [self.eq("fresh", 1)]
        for c in self.cards:
            on = new + [self.eq("q", self.num[c["id"]])]
            if c["kind"] == QUIZ and c["answer"] == "?":
                for i, land in enumerate(bank.lands(d, c["board"]), 1):
                    self.folk(on + [self.eq("ans", i)], [self.show(Say.pad(self.say.reveal(c, land), 9))])
            elif c["kind"] == QUIZ:
                self.folk(on, [self.show(Say.pad(self.say.reveal(c), 9))])
            elif c["kind"] == VOTE:
                for land, p in c["vote"].items():
                    self.folk(on + [self.eq("topic", self.topics().index(p) + 1)], [self.show(self.say("voted", land=self.say.land(c["board"], land), pick=p))])
        if self.r["same"]:
            for i in range(1, self.wide + 1):
                self.sys(new + [self.eq("kind", QUIZ), self.eq("ans", i)], [self.up(f"run{i}")] + [self.to(f"run{j}", 0) for j in range(1, self.wide + 1) if j != i])
        quiz = new + [self.eq("kind", QUIZ), self.eq("play", 1)]
        for t, mates in self.groups():
            self.won(quiz + [self.eq("ok", 1)], t, mates)
            self.lost(quiz + [self.eq("ok", 0)], t, mates)
        if self.by == "clear":
            for v, key, how in ((1, "pass", ["Add"]), (0, "fail", [])):
                self.folk(new + [self.eq("kind", QUIZ), self.eq("cleared", v)], [self.show(self.say(key))] + [f'Set Score("{ME}", {h}, 1, Custom)' for h in how])
        if "burst" in d["look"]:
            u, n = d["look"]["burst"], d["look"].get("burst_n", 1)
            for name, b in self.board.items():
                ids = bank.lands(d, name)
                for i in range(1, len(ids) + 1):
                    spots = [self.spot(name, p, x) for p in self.places(name) for j, x in enumerate(ids, 1) if j != i]
                    acts = [a for s in spots for a in (f'Create Unit("{SYSTEM}", "{u}", {n}, "{s}")', f'Kill Unit At Location("{SYSTEM}", "{u}", All, "{s}")')]
                    for z in range(0, len(acts), 62):
                        self.sys(new + [self.eq("kind", QUIZ), self.eq("bd", b), self.eq("ans", i)], acts[z:z + 62])
        if self.rival:
            for p, m in self.prices():       # 사람이 몇이든 한 사람 몫만 받는다
                for i in range(1, self.wide + 1):
                    self.sys(new + [self.eq("kind", QUIZ), self.eq("rvon", 1), self.eq("rv", i), self.eq("ans", i), self.eq("pt", p), self.eq("worth", m)], [f'Set Score("{SYSTEM}", Add, {p * m}, Custom)'])
        self.sys(at + [self.eq("fresh", 0)], [self.put("hold", "Subtract", 1)])
        done, end = at + [self.eq("hold", 0), self.eq("fresh", 0), self.eq("go", 0)], [self.to("go", CALC if self.by in ("score", "team") else FINISH), self.to("wait", 3 if self.by in ("score", "team") else ticks(8))]
        if self.life:
            self.sys(done + [self.eq("alive", 0)], end)
            if self.w.get("last_one"):
                self.sys(done + [self.eq("alive", 1), self.eq("solo", 0)], end)
        if self.w.get("reach"):
            full = lambda who: f'Score("{who}", Custom, At least, {self.w["reach"]})'
            self.folk(at + [full(ME)], [self.to("reached", 1)])
            if self.rival:
                self.sys(at + [self.eq("rvon", 1), full(SYSTEM)], [self.to("reached", 1)])
            self.sys(done + [self.eq("reached", 1)], end)
        if self.by == "clear":
            self.sys(done + [self.ge("clears", self.w["goal"])], end)
            self.sys(done + [self.ge("misses", self.w["misses"] + 1)], end)
        self.sys(done + [self.ge("slot", self.last)], end)
        self.sys(done, [self.to("go", NEXT), self.up("slot")])

    def prices(self):
        """(한 문제의 점수, 몇 배) 로 나올 수 있는 짝."""
        base = self.r.get("points", {}).get("right", 1)
        return sorted({(q.get("points", base), s.get("worth", 1)) for q in self.d["questions"] for s in [*bank.asks(self.d), {}]})

    def won(self, ok, t, mates):
        r = self.r
        self.folk(ok, [self.up("rc")] + self.hud("right", "Add", 1) + self.wav("right"), who=mates)
        if "points" in r and (self.each or not t):
            for p, m in self.prices():
                self.folk(ok + [self.eq("pt", p), self.eq("worth", m)], self.score(mates, "Add", p * m) + [self.show(self.say("right", points=p * m))], who=mates)
        elif "points" in r:                  # 팀 점수를 한 번만 주는 판
            for p, m in self.prices():
                self.folk(ok[:3] + [self.eq(f"tw{t}", 1), self.eq("pt", p), self.eq("worth", m)], [f'Set Score("{ME}", Add, {p * m}, Custom)', self.show(self.say("right", points=p * m))], who=mates)
        else:
            self.folk(ok, ([f'Set Score("{ME}", Add, 1, Custom)'] if self.by == "alive" else []) + [self.show(self.say("right", points=1))], who=mates)
        if self.life:
            for n in sorted({s["revive"] for s in self.d["course"] if s.get("revive")}):
                self.folk(ok + [self.eq("out", 1), self.eq("revive", n)], [self.to("out", 0), self.to("lives", n)] + self.hud("lives", "Set To", n) + [self.show(self.say("back"))] + self.wav("back"), who=mates)
        if "early" in r:
            for i in range(1, self.wide + 1):
                self.folk(ok + [self.eq("first", i), self.eq("pick", i)], self.score(mates, "Add", r["early"]["points"]) + [self.show(self.say("early", points=r["early"]["points"]))], who=mates)
        if "bet" in r:
            b = r["bet"]
            self.folk(ok + [self.eq("bet", 1)], (self.score(mates, "Add", b["right"]) if b.get("right") else []) + (self.gain_life(b["gain"]) if b.get("gain") else [])
                      + [self.show(self.say("bet_right", points=b.get("right", 0), lives=b.get("gain", 0)))], who=mates)
        if "streak" in r:
            s = r["streak"]
            self.folk(ok, [self.up("streak")] + self.hud("streak", "Add", 1), who=mates)
            self.folk(ok + [self.ge("streak", s["every"])], [self.to("streak", 0)] + self.hud("streak", "Set To", 0) + (self.score(mates, "Add", s["points"]) if s.get("points") else [])
                      + (self.gain_life(s["lives"]) if s.get("lives") else []) + [self.show(self.say("streak", every=s["every"], points=s.get("points", 0), lives=s.get("lives", 0)))], who=mates)

    def lost(self, no, t, mates):
        r, w = self.r, self.w
        cost, bet = r.get("points", {}).get("wrong", 0), r.get("bet")
        if "streak" in r:
            self.folk(no, [self.to("streak", 0)] + self.hud("streak", "Set To", 0), who=mates)
        free = [self.show(self.say("safe"))] + self.wav("wrong") if "safe" in self.d["text"] else []
        if self.life and any(s.get("revive") for s in self.d["course"]):
            self.folk(no + [self.eq("out", 1)], free + [self.fell()], who=mates)
        if any(s.get("safe") for s in self.d["course"]):
            self.folk(no + [self.eq("safe", 1), self.eq("out", 0)], free, who=mates)
        base = no + [self.eq("safe", 0), self.eq("out", 0)]
        if w.get("wipe") == "undo":
            self.folk(base + [self.eq("undo", 1)], [self.show(self.say("undo"))] + self.wav("wrong"), who=mates)
            base = base + [self.eq("undo", 0)]
        if r["fall"] == "kill":
            self.folk(base, [self.fell()], who=mates)
        mult = sorted({s.get("worth", 1) for s in self.d["course"]}) if cost else [1]
        for m in mult:
            self.lose_score(base + ([self.eq("worth", m)] if len(mult) > 1 else []) + ([self.eq(f"tw{t}", 0)] if t and not self.each else []), mates, cost * m)
        if bet:
            self.lose_score(base + [self.eq("bet", 1)], mates, bet.get("wrong", 0))
            self.folk(base + [self.eq("bet", 1)], [self.show(self.say("bet_wrong", points=bet.get("wrong", 0), lives=bet.get("lives", 0)))], who=mates)
        if not self.life:
            for m in mult:
                self.folk(base + ([self.eq("worth", m)] if len(mult) > 1 else []), [self.show(self.say("wrong", points=cost * m))] + self.wav("wrong"), who=mates)
            return
        for on, n in [([self.eq("bet", 0)], 1), ([self.eq("bet", 1)], 1 + bet.get("lives", 0))] if bet else [([], 1)]:
            self.folk(base + on + [self.le("lives", n)], [self.to("out", 1), self.to("lives", 0)] + self.hud("lives", "Set To", 0) + [self.show(self.say("out")), self.fell()] + self.wav("out"), who=mates)
            self.folk(base + on + [self.ge("lives", n + 1)], [self.put("lives", "Subtract", n)] + self.hud("lives", "Subtract", n) + [self.show(self.say("wrong", points=cost))] + self.wav("wrong"), who=mates)

    def calc(self):
        """가장 높은 점수를 찾고, 그 점수인 사람을 이긴 사람으로 적는다. 0점은 이기지 못한다."""
        if self.by not in ("score", "team"):
            return
        at = [self.eq("phase", CALC)]
        self.clean(at + [self.eq("fresh", 1)])
        same, versus = at + [self.eq("wait", 1)], [self.eq("solo", 0)]
        rows = lambda who, k: [f'Score("{who}", Custom, At least, {k})', self.le("top", k - 1)]
        most = bank.most(self.d)
        for k in range(1, most + 1):
            self.folk(at + [self.eq("fresh", 1)] + rows(ME, k), [self.to("top", k)])
            if self.rival:
                self.sys(at + [self.eq("fresh", 1), self.eq("rvon", 1)] + rows(SYSTEM, k), [self.to("top", k)])
        wins = [versus, [self.eq("solo", 1), self.eq("rvon", 1)]] if self.rival else [versus]
        for k in range(1, most + 1):
            for on in wins:
                self.folk(same + on + [f'Score("{ME}", Custom, Exactly, {k})', self.eq("top", k)], [self.to("won", 1)])
        if "alone" in self.w:
            self.folk(same + [self.eq("solo", 1), self.eq("rvon", 0), f'Score("{ME}", Custom, At least, {self.w["alone"]})'], [self.to("won", 1)])
        for t, mates in self.groups():
            self.folk(same + [self.eq("won", 1)], [self.to(f"tv{t}", 1) if t else self.up("sides")], who=mates)
            if t:
                self.sys(same + [self.eq(f"tv{t}", 1)], [self.up("sides")])
        done = at + [self.eq("wait", 0), self.eq("fresh", 0), self.eq("go", 0)]
        if "overtime" in self.w:
            more = done + [self.ge("sides", 2), self.le("over", self.w["overtime"]["max"] - 1)]
            self.sys(more + [self.le("slot", self.last)], [self.to("slot", self.last + 1), self.up("over"), self.to("go", NEXT)])
            self.sys(more + [self.ge("slot", self.last + 1)], [self.up("slot"), self.up("over"), self.to("go", NEXT)])
        self.sys(done, [self.to("go", FINISH), self.to("wait", ticks(8))])

    def finish(self):
        """이긴 사람 모두에게 한 바퀴에 Victory 를 준다. 한 사람이라도 먼저 이기면 나머지는 모두 진 것이 된다."""
        at = [self.eq("phase", FINISH)]
        new = at + [self.eq("fresh", 1)]
        if self.by == "alive":
            self.folk(new + [self.eq("out", 0)], [self.to("won", 1)])
        if self.by == "clear":
            self.folk(new + [self.ge("clears", self.w["goal"]), self.ge("alive", 1)], [self.to("won", 1)])
        for v, key in ((1, "win"), (0, "lose")):
            self.folk(new + [self.eq("won", v)], [self.show(self.say(key))] + self.wav(key))
        for g in sorted(self.d["grades"], key=lambda g: -g["right"]):
            self.folk(new + [self.eq("gd", 0)] + ([self.ge("rc", g["right"])] if g["right"] else []), [self.show(g["text"]), self.to("gd", 1)])
        self.folk(at + [self.eq("wait", 1), self.eq("won", 1)], ["Victory()"], keep=False)
        self.folk(at + [self.eq("wait", 1), self.eq("won", 0)], ["Defeat()"], keep=False)

    def turn(self):
        """단계를 넘기고, 바퀴마다 세는 값을 비우고, 다음 바퀴에 쓸 주사위를 굴린다."""
        if "stands" in self.d:
            self.folk([self.eq("out", 1), self.eq("play", 0), self.none()], [f'Create Unit("{ME}", "{self.runner}", 1, "stands")'])
        self.sys([self.bring("Anywhere", who=NOBODY)], [f'Remove Unit("{NOBODY}", "{self.runner}")'])       # 나간 사람의 유닛
        self.sys([self.ge("wait", 1)], [self.put("wait", "Subtract", 1)])
        self.sys([], [self.to("fresh", 0), self.to("here", 0), self.to("alive", 0)])
        for p in range(1, FINISH + 1):
            self.sys([self.eq("go", p)], [self.to("phase", p), self.to("go", 0), self.to("fresh", 1)])
        self.sys([], [f'Set Switch("{s}", randomize)' for s in DICE])


def names(R: Rules) -> dict:
    """얹는 트리거에서 {{이름}} 으로 쓰는 것."""
    out = {k: f'"{SYSTEM}", "{R.cell[k]}"' for k in SHARED}
    out.update({f"my.{k}": f'"{ME}", "{R.cell[k]}"' for k in OWN})
    out.update({f"phase.{k}": str(v) for k, v in zip("intro next draw ready ask judge reveal calc finish".split(), range(9))})
    out.update(runner=f'"{R.runner}"', people=",".join(f'"{p}"' for p in R.people), system=f'"{SYSTEM}"')
    out.update({f"question.{c}": str(n) for c, n in R.num.items()})
    return out


def fill(extra: str, R: Rules) -> str:
    table = names(R)

    def one(m):
        if m[1] not in table:
            raise ValueError(f"얹는 트리거에 모르는 이름이 있습니다: {{{{{m[1]}}}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
        return table[m[1]]
    text = re.sub(r"\{\{([^{}]+)\}\}", one, extra)
    for lost in re.finditer(r'(Set Deaths|Create Unit(?: with Properties)?)\(\s*"?(Player \d+)', text):
        if lost[2] != SYSTEM:
            raise ValueError(f"얹는 트리거의 {lost[1]} 가 {lost[2]} 에게 겁니다. 빈 자리와 P9~P12 는 게임이 무시합니다. {SYSTEM} 이나 {ME} 로 하세요")
    return text
