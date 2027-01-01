"""적을 보고 세트를 고르면 자리가 랜덤으로 정해지는, 길을 함께 막는 맵을 만든다.

    python3 recipe.py --design 설계.json out.scx [--cast 유닛=바꿀유닛 ...] [--add 더할것.json]
                      [--extra-triggers 더할것.txt] [--keep-rejected]
    python3 recipe.py --format        설계 파일의 칸 목록
    python3 recipe.py --list-units    쓸 수 있는 유닛
    python3 recipe.py --list-floors   타일셋마다 쓸 수 있는 바닥

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계하는 순서는 NOTES.md.
"""
import argparse
import json
import math
import os
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import plan as P     # noqa: E402
import scmap         # noqa: E402
import ground        # noqa: E402
from plan import RecipeError   # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402

PEOPLE = range(1, 7)
FOE, LIFE, NEUTRAL = "Player 8", "Player 7", "Player 12"
ME = '"Current Player"'
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 건물만 고른다.
# 게임은 빈 사람 칸과 나간 사람 칸(P9~P12 도)에 적는 것을 무시한다. 그래서 사람 칸에는 그 사람이 있을 때만 쓰는 값을 두고,
# 나간 뒤에도 봐야 하는 값과 자리의 값은 늘 있는 컴퓨터 칸에 둔다.
# 사람마다 (그 사람의 칸). QUOTA 는 share 를 바퀴마다 베껴 둔 것이다
SAW, PICK, DRAWN, QUOTA, CAPTAIN = "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den", "Zerg Defiler Mound", "Zerg Evolution Chamber"
# 사람마다 (컴퓨터 칸, 사람 번호 차례)
MAN = ("Protoss Cybernetics Core", "Protoss Templar Archives", "Protoss Citadel of Adun", "Protoss Observatory", "Protoss Fleet Beacon", "Protoss Robotics Facility")
# 자리마다 (컴퓨터 칸, 자리 번호 차례)
SPOT = ("Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Protoss Shield Battery", "Terran Comsat Station", "Terran Covert Ops", "Terran Physics Lab",
        "Terran Machine Shop", "Terran Control Tower", "Protoss Gateway", "Protoss Photon Cannon", "Zerg Lair", "Zerg Spawning Pool", "Protoss Temple", "Zerg Cerebrate")
# 맵 전체 (Player 8)
PHASE, STAGE, WAVE, TICK, HOST, MODE, BUSY, LOST, DONE, MOVE, ORDER, ALERT, HEADS, KIND = (      # HEADS 지금 있는 사람 수, KIND 이번에 내보낼 묶음의 번호
    "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Refinery", "Terran Armory",
    "Terran Engineering Bay", "Terran Missile Turret", "Terran Bunker", "Terran Science Facility", "Protoss Forge",
    "Protoss Pylon", "Protoss Assimilator", "Protoss Stargate")
LIVES, STALL, TURN = "Zerg Greater Spire", "Zerg Creep Colony", "Zerg Spore Colony"      # 지나가도 되는 남은 수, 다 내보낸 뒤 지난 주기, 중간 점에서 다시 보내는 박자
LOBBY, NEW, PREP, FIGHT, REST = 1, 2, 3, 4, 5
SEAT_SWITCHES, BOX_SWITCHES = (1, 2, 3, 8), (4, 5, 6)        # 상자는 여덟 가지까지
SET_BEACONS, HOST_BEACON = [194, 195, 196, 197, 198], 199
SIGNS, GO_SIGN = (216, 217, 218, 128), 219       # 난이도 비콘과 시작 비콘 위에 세우는 푯말
PRICE = 176                   # 값만큼 남은 미네랄
CYCLES = 1000 / 84            # 하이퍼 트리거가 1초에 도는 수
SIGHT = 10                    # 시야를 밝히는 유닛이 보는 타일
ALIVE = 24                    # 사람이 있다고 보는 남은 주기
RUN = "Zerg Queen's Nest"     # 사람마다 (그 사람 칸): 폭탄 길을 달리는 중인가
SILO, DEPOT, MISSILE = 108, 109, 14
LOADS = {83: 10, 81: 10, 72: 8, 82: 8}      # 속에 든 것을 늘 이만큼 채워 두는 유닛. 리버는 원본도 10 이다


def install():
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return path


def unit_table():
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


def isd(who, what, n):
    return f'Deaths("{who}", "{what}", Exactly, {n})'


def atl(who, what, n):
    return f'Deaths("{who}", "{what}", At least, {n})'


def atm(who, what, n):
    return f'Deaths("{who}", "{what}", At most, {n})'


def setd(who, what, n, how="Set To"):
    return f'Set Deaths("{who}", "{what}", {how}, {n})'


def here(p):
    """p 번 사람이 아직 있나: 그 사람의 트리거가 도는 동안 채워진다."""
    return LIFE, MAN[p - 1]


def share(p):
    """p 번 사람이 앞으로 더 골라야 하는 횟수."""
    return FOE, MAN[p - 1]


def owner(k):
    """k 번 자리의 주인 번호."""
    return LIFE, SPOT[k - 1]


def clock(seconds):
    return f"Set Countdown Timer(Set To, {scmap.game_ticks(seconds)})"


def runs(numbers):
    """이어진 번호끼리 묶는다: [1, 2, 4] → [(1, 2), (4, 4)]."""
    out = []
    for n in numbers:
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


class Maker:
    """설계 하나를 트리거와 배치로 바꾼다."""

    def __init__(self, design, extra=()):
        self.d, self.extra = design, []
        self.people, self.seats = range(1, design.people + 1), range(1, design.n + 1)
        self.all = ", ".join(f'"Player {p}"' for p in self.people)
        self.timer = design.rules.get("start", "host") == "timer"
        self.turns = range(1, design.picks + 1)                    # 한 사람에게 남을 수 있는 횟수
        for name in extra:
            with open(name, encoding="utf-8") as f:
                self.extra.append(f.read().strip())

    # --- 트리거 ---

    def add(self, owner, conditions, actions, keep=True):
        owner = owner if owner.startswith('"') else f'"{owner}"'
        rows = list(actions) + (["Preserve Trigger()"] if keep else [])
        if len(conditions) > 16 or sum(a.count(");\n\t") + 1 for a in rows) > 64:
            raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
        self.out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                        + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def show(self, text, /, **extra):
        """글을 띄운다. 설계의 sounds 에 같은 이름이 있으면 소리도 함께 낸다."""
        path = self.d.data.get("sounds", {}).get(text)
        return f'Display Text Message(Always Display, "{self.d.line(text, **extra)}")' + (f';\n\tPlay WAV("{scmap.wav_trigger_literal(path)}", 0)' if path else "")

    def create(self, group):
        out = []
        for key, n in group.items():
            out.append(f'Create Unit({ME}, "{self.d.name(key)}", {n}, "camp")')
        return out

    @staticmethod
    def refill(place):
        """거기 있는 자기 유닛의 마나를 가득 채운다. 대기실을 거칠 때마다 차는 것은 원본과 같다."""
        return f'Modify Unit Energy({ME}, "Men", 100, 0, "{place}")'

    def troops(self):
        """단계가 끝나면 거두는 유닛 이름."""
        return [self.d.stats[str(i)]["name"] for i in self.d.troops()]

    def clear_left(self):
        """나간 사람이 남긴 유닛을 치우는 액션. 건물, 부대, 고르는 유닛 차례다. 견본과 겹치는 종류는 견본 둘레를 뺀 곳에서만 치운다."""
        alone, shared, free = self.d.left_behind()
        return [f'Remove Unit At Location("{NEUTRAL}", "{self.d.stats[str(u)]["name"]}", All, "{place}")'
                for units, places in ((alone, ["Anywhere"]), (shared, [f"free{i}" for i in range(1, len(free) + 1)])) for u in units for place in places]

    def triggers(self):
        self.out = []
        self.arrive()
        self.host()
        self.choose()
        self.draw()
        for job in (self.d.build, self.d.shop, self.d.dodge):
            if job:
                job.triggers(self)
        self.fight_side()
        self.system()
        return self.spare_names(scmap.TRIGGER_SEP.join(self.out + self.d.extra_triggers + self.extra + scmap.hyper_triggers(FOE)))

    def spare_names(self, text):
        """죽음 수를 변수로 쓰는 건물이 그 칸의 주인에게 진짜로 있으면, 그것이 부서질 때 변수가 바뀐다. 그런 이름만 안 쓰는 건물로 바꾼다."""
        d, name = self.d, lambda i: self.d.stats[str(i)]["name"]
        built = {d.name(k) for k in d.build.added} if d.build else set()
        own = {"Player 7": {d.name("core"), d.name("wall")} | ({name(d.dodge.o["bomb"])} if d.dodge else set()),
               "Current Player|Player [1-6]": built | ({name(SILO), name(DEPOT)} if d.silos else set())}
        taken = set(re.findall(r'Deaths\("[^"]+", "([^"]+)"', text)) | set().union(*own.values())
        free = (row["name"] for i, row in d.stats.items() if 106 < int(i) < 174 and "Unused" not in row["name"] and row["name"] not in taken)
        for who, real in own.items():
            used = dict.fromkeys(re.findall(rf'Deaths\("(?:{who})", "([^"]+)"', text))
            for old in [n for n in used if n in real]:
                text = re.sub(rf'(Deaths\("(?:{who})", )"{re.escape(old)}"', lambda m, new=next(free): f'{m[1]}"{new}"', text)
        return text

    def arrive(self):
        add, show, d = self.add, self.show, self.d
        for p in self.people:
            add(f"Player {p}", ["Always()"], [setd(*here(p), ALIVE)])
            for q in range(d.n + 1):
                add(f"Player {p}", [isd(*share(p), q)], [setd("Current Player", QUOTA, q)])
        board = [f'Leader Board Points("{d.line("lives")}", Custom)', f'Set Score({ME}, Set To, {self.lives(d.usual)}, Custom)'] if d.leaks else [f'Leader Board Kills("{d.line("kills")}", "Any unit")']
        for p in self.people:
            others = [q for q in self.people if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("{LIFE}", Allied Victory)', f'Set Alliance Status("{FOE}", Enemy)']
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + ([f'Set Resources({ME}, Set To, {d.shop.o["start"]}, ore)'] if d.shop else [])
                + ["Leaderboard Computer Players(disabled)"] + board
                + [f'Set Mission Objectives("{d.line("objectives")}")', 'Center View("host")', show("start")] + ([show("nuke")] if d.silos else []), keep=False)
        loads = {u["id"]: LOADS[u["id"]] for k, u in d.units.items() if u["id"] in LOADS and u["id"] in d.troops()}
        if loads:                                        # 스캐럽과 인터셉터는 사지 않고 늘 채워 준다
            add(self.all, ["Always()"], [f'Modify Unit Hanger Count({ME}, "{d.stats[str(u)]["name"]}", {n}, 0, "Anywhere")' for u, n in loads.items()])
        # 이기는 것은 모두에게 한 바퀴에 준다. 한 사람이라도 먼저 이기면 나머지는 진 것이 된다
        add(self.all, [isd(FOE, LOST, 1)], [show("defeat"), "Defeat()"], keep=False)
        add(self.all, [isd(FOE, DONE, 1)], [show("victory"), "Victory()"], keep=False)

    def lives(self, mode):
        """이 난이도에서 지나가도 되는 수."""
        return max(1, round(self.d.leaks * self.d.modes[mode - 1]["life"] / 100))

    def host(self):
        """방장: 난이도(둘 이상일 때)와 시작 신호. 방장은 남아 있는 가장 앞 번호다.

        방장 유닛은 고르는 유닛과 같은 종류다. 섞이지 않게 만들었는지는 죽음 수로 세고, 거둘 때는 고르는 방 안의 것만 거둔다.
        """
        add, show, man = self.add, self.show, self.d.name("picker")
        on = lambda place: f'Bring({ME}, "{man}", "{place}", At least, 1)'
        back = lambda place: f'Move Unit({ME}, "{man}", All, "{place}", "host")'
        for p in self.people:
            add(f"Player {p}", [isd(FOE, HOST, p), isd("Current Player", CAPTAIN, 0)],
                [f'Create Unit({ME}, "{man}", 1, "host")', setd("Current Player", CAPTAIN, 1), show("host"), 'Center View("host")'])
            add(f"Player {p}", [isd("Current Player", CAPTAIN, 1), f'Bring({ME}, "{man}", "Anywhere", Exactly, 0)'], [setd("Current Player", CAPTAIN, 0)])
        for i, mode in enumerate(self.d.modes, 1):
            score = [f'Set Score({ME}, Set To, {self.lives(i)}, Custom)'] if self.d.leaks else []
            if len(self.d.modes) > 1:
                add(self.all, [isd(FOE, PHASE, LOBBY), isd(FOE, MODE, 0), on(f"mode{i}")], [setd(FOE, MODE, i), back(f"mode{i}")])
            add(self.all, [isd(FOE, MODE, i)], [show(mode["say"], life=mode["life"])] + score, keep=False)
        # 원본은 방장이 밟으면 누가 덜 골랐어도 시작한다
        if self.timer:
            add(self.all, [isd(FOE, PHASE, PREP), on("go"), atl(FOE, BUSY, 1)], [show("not_ready"), back("go")])
        add(self.all, [isd(FOE, PHASE, PREP), on("go")] + ([isd(FOE, BUSY, 0)] if self.timer else []), [setd(FOE, PHASE, FIGHT), back("go")])
        add(self.all, [on("go")], [back("go")])

    def choose(self):
        """적을 보고 세트를 고른다."""
        add, show, d, man = self.add, self.show, self.d, self.d.name("picker")
        # 지난 단계의 부대를 거둔다
        add(self.all, [isd(FOE, PHASE, NEW)], (d.build.reset() if d.build else []) + [f'Remove Unit({ME}, "{u}")' for u in self.troops()]
            + [f'Remove Unit At Location({ME}, "{man}", All, "room{h}")' for h in range(1, len(d.halls) + 1)]
            + [setd("Current Player", v, 0) for v in (SAW, PICK, DRAWN)])
        fresh = [isd(FOE, PHASE, PREP), isd("Current Player", SAW, 0)]
        for i, st in enumerate(d.stages, 1):
            says = [show(st["tip"])] if st.get("tip") else []
            says += [show("dodge_door")] if d.dodge and i == d.dodge.o["from"] else []
            says += [show("hold", seconds=scmap.game_ticks(st["hold"]))] if "hold" in st else []
            if i > 1 and st["hall"] != d.stages[i - 2]["hall"]:
                says.append(show("new_hall"))
            for when, more in self.by_more(st):
                add(self.all, fresh + [isd(FOE, STAGE, i)] + when, [show("last" if i == len(d.stages) else "stage", stage=i, foes=d.foe_text(st, more))])
            if says:
                add(self.all, fresh + [isd(FOE, STAGE, i)], says)
        for h, hall in enumerate(d.halls, 1):
            turns = [i for i, st in enumerate(d.stages, 1) if st["hall"] == h]
            # 방을 번갈아 쓰기도 하므로 이어진 단계끼리 묶는다
            spans = [[atl(FOE, STAGE, a), atm(FOE, STAGE, b)] for a, b in runs(turns)]
            rows = [show("box_line" if "random" in d.sets[s] else "set_line", n=j, note=d.say(d.sets[s]["note"]), set=d.set_text(s))
                    for j, s in enumerate(hall["sets"], 1)]
            for now in spans:
                add(self.all, fresh + now, rows + [f'Create Unit({ME}, "{man}", 1, "hall{h}")', f'Center View("hall{h}")'])
            for j, sid in enumerate(hall["sets"], 1):
                here = f"pick{h}_{j}"
                on, back = f'Bring({ME}, "{man}", "{here}", At least, 1)', f'Move Unit({ME}, "{man}", All, "{here}", "hall{h}")'
                go = [isd(FOE, PHASE, PREP), isd("Current Player", PICK, 0), atl("Current Player", QUOTA, 1), on]
                took = [setd("Current Player", PICK, 1), setd("Current Player", DRAWN, 0), back]
                ends = d.outcomes(sid)
                if len(ends) == 1:
                    add(self.all, go, self.create(d.group(sid)) + took)
                else:                                    # 나온 번호가 없는 번호면 비콘에 선 채로 다음 주기에 다시 뽑힌다
                    bits = BOX_SWITCHES[:(len(ends) - 1).bit_length()]
                    add(self.all, go, [f'Set Switch("Switch {b}", randomize)' for b in bits])
                    for n, end in enumerate(ends):
                        if end.startswith(P.ROOMS):      # 다른 방으로 보내 거기서 다시 고르게 한다
                            add(self.all, go + [f'Switch("Switch {b}", {"set" if n >> k & 1 else "not set"})' for k, b in enumerate(bits)],
                                [f'Move Unit({ME}, "{man}", All, "{here}", "hall{end[1:]}")', f'Center View("hall{end[1:]}")', show("moved")])
                            continue
                        add(self.all, go + [f'Switch("Switch {b}", {"set" if n >> k & 1 else "not set"})' for k, b in enumerate(bits)],
                            self.create(d.group(end)) + took + [show("box_none") if end == P.NOTHING else show("box", set=d.set_text(end))])
                add(self.all, [on, isd("Current Player", QUOTA, 0), isd("Current Player", PICK, 0)], [show("no_more"), back])
            # 싸움이 시작됐는데 아직 안 고른 몫: 원본은 그 단계에 부대가 없고, timer 면 첫 세트가 나간다
            for now in spans if self.timer else ():
                add(self.all, now + [isd(FOE, PHASE, FIGHT), isd("Current Player", PICK, 0), atl("Current Player", QUOTA, 1)],
                    self.create(d.group(hall["sets"][0])) + [setd("Current Player", PICK, 1), setd("Current Player", DRAWN, 0), show("auto")])
        for p in self.people if not self.timer else ():
            add(f"Player {p}", [isd(FOE, PHASE, FIGHT), isd("Current Player", PICK, 0), atl("Current Player", QUOTA, 1)], [setd("Current Player", QUOTA, 0), setd(*share(p), 0), show("missed")])
        for q in self.turns:
            add(self.all, fresh + [isd("Current Player", QUOTA, q)], [show("choose", left=q)])
        add(self.all, fresh, [setd("Current Player", SAW, 1)])

    def by_more(self, st):
        """적의 수가 갈리는 난이도와 사람 수마다 (조건, 배수). 모두 같으면 조건이 없다."""
        d, out = self.d, []
        modes = [m.get("more", 1) for m in d.modes]
        alike = all(d.beats(st, a * k) == d.beats(st, modes[0] * k) for a in modes for k in d.crowd or [1])
        for more in modes[:1] if alike else dict.fromkeys(modes):
            for lo, hi in [(1, len(modes))] if alike else runs([i for i, m in enumerate(modes, 1) if m == more]):       # 배수가 같은 난이도는 묶는다
                mine = [] if alike else [isd(FOE, MODE, lo)] if lo == hi else [atl(FOE, MODE, lo), atm(FOE, MODE, hi)]
                out += self.by_heads(st, more, mine)
        return out

    def by_heads(self, st, more, mine):
        d, rows = self.d, []                             # rows: [몇 명부터, 몇 명까지, 배수]
        for c, k in enumerate(d.crowd or [1], 1):
            if rows and d.beats(st, more * k) == d.beats(st, rows[-1][2]):
                rows[-1][1] = c
            else:
                rows.append([c, c, more * k])
        last = len(d.crowd or [1])
        return [(mine + ([isd(FOE, HEADS, a)] if 1 < a == b < last else ([atl(FOE, HEADS, a)] if a > 1 else []) + ([atm(FOE, HEADS, b)] if b < last else [])), k) for a, b, k in rows]

    def draw(self):
        """자리 뽑기. 스위치로 번호를 내고, 없는 번호나 찬 자리면 다음 주기에 다시 뽑는다."""
        add, show, d = self.add, self.show, self.d
        bits = SEAT_SWITCHES[:max(1, (d.n - 1).bit_length())]
        wait = isd("Current Player", PICK, 1)
        add(self.all, [wait], [f'Set Switch("Switch {b}", randomize)' for b in bits])
        for k in self.seats:
            roll = [f'Switch("Switch {b}", {"set" if (k - 1) >> i & 1 else "not set"})' for i, b in enumerate(bits)]
            for p in self.people:
                add(f"Player {p}", [wait, isd(*owner(k), 0)] + roll,
                    [setd(*owner(k), p), setd("Current Player", DRAWN, k), setd("Current Player", PICK, 2)] + [setd(*x, 1, "Subtract") for x in (("Current Player", QUOTA), share(p))])
        for k, seat in enumerate(d.seats, 1):
            word = dict(seat=d.say(seat["name"]), note=d.say(seat["note"]))
            got = [isd("Current Player", PICK, 2), isd("Current Player", DRAWN, k)]
            come = [self.refill("camp"), f'Move Unit({ME}, "Men", All, "camp", "seat{k}")', f'Create Unit({ME}, "{d.stats[str(d.mark)]["name"]}", 1, "board{k}")',
                    f'Minimap Ping("seat{k}")', setd("Current Player", PICK, 0)]
            for q in self.turns[:-1]:
                add(self.all, got + [isd("Current Player", QUOTA, q)], come + [show("seat", left=q, **word)])
            add(self.all, got, come + [show("seat_last", **word), f'Center View("seat{k}")'])
            # 대기실에 늦게 나온 유닛도 따라 보낸다
            add(self.all, [isd("Current Player", PICK, 0), isd("Current Player", DRAWN, k), f'Bring({ME}, "Men", "camp", At least, 1)'],
                [self.refill("camp"), f'Move Unit({ME}, "Men", All, "camp", "seat{k}")'])
            # 자리를 벗어나면 되돌린다. 원본은 대기실을 거쳐 마나가 차서 돌아오므로 여기서도 채운다. Any unit 으로 적으면 시야를 밝히는 유닛까지 끌려간다
            for p in self.people:
                add(f"Player {p}", [isd(*owner(k), p)],
                    [x for side in ("front", "back") for x in ([self.refill(f"{side}{k}")] if d.rules.get("refill", True) else []) + [f'Move Unit({ME}, "Men", All, "{side}{k}", "seat{k}")']])
        # 상을 들고 늦게 왔는데 빈 자리가 없으면 이미 가진 자리로 간다
        for k in self.seats if d.dodge else ():
            for p in self.people:
                add(f"Player {p}", [wait, isd(*owner(k), p)] + [atl(*owner(j), 1) for j in self.seats], [setd("Current Player", PICK, 0), setd("Current Player", DRAWN, k)] + [setd(*x, 1, "Subtract") for x in (("Current Player", QUOTA), share(p))])

    def fight_side(self):
        """싸움 동안 사람에게 보이는 것."""
        add, show, d = self.add, self.show, self.d
        add(self.all, [isd(FOE, PHASE, PREP), isd("Current Player", SAW, 1), isd(FOE, BUSY, 0)], [show("ready"), setd("Current Player", SAW, 2)])
        now = [isd(FOE, PHASE, FIGHT), atm("Current Player", SAW, 2)]
        for k, seat in enumerate(d.seats, 1):
            for p in self.people:
                add(self.all, now + [isd(*owner(k), p)], [show("lineup", seat=d.say(seat["name"]), player=d.theme["players"][p - 1])])
        add(self.all, now, [show("fight"), setd("Current Player", SAW, 3)])
        for c in range(1, len(d.cores) + 1):
            close = [isd(FOE, PHASE, FIGHT), f'Bring("{FOE}", "Men", "core{c}", At least, 1)', isd(FOE, ALERT, 0)]
            add(self.all, close, [show("leak"), f'Minimap Ping("core{c}")'])
            if d.lose == "all":
                add(self.all, ["Elapsed Time(At least, 3)", self.fallen(c)], [show("core_down"), f'Minimap Ping("core{c}")'], keep=False)
        for c in range(1, len(d.cores) + 1):
            add(FOE, [isd(FOE, PHASE, FIGHT), isd(FOE, ALERT, 0), f'Bring("{FOE}", "Men", "core{c}", At least, 1)'], [setd(FOE, ALERT, round(20 * CYCLES))])
        add(FOE, [atl(FOE, ALERT, 1)], [setd(FOE, ALERT, 1, "Subtract")])
        for i in range(1, len(d.stages)):
            add(self.all, [isd(FOE, PHASE, REST), isd(FOE, STAGE, i), atm("Current Player", SAW, 3)],
                [show("clear", stage=i), setd("Current Player", SAW, 4)] + ([f'Set Resources({ME}, Add, {d.shop.o["pay"]}, ore)'] if d.shop else []))

    def fallen(self, c):
        return f'Bring("{LIFE}", "{self.d.name("core")}", "core{c}", At most, 0)'

    def system(self):
        add, d, r = self.add, self.d, self.d.rules
        core = d.name("core")
        gone = lambda p: ["Elapsed Time(At least, 3)", isd(*here(p), 0)]
        many = len(d.modes) > 1
        add(FOE, ["Always()"], [f'Set Alliance Status("Player {p}", Enemy)' for p in self.people] + [f'Set Alliance Status("{LIFE}", Enemy)', setd(FOE, PHASE, LOBBY)]
            + ([clock(r["lobby"] + 4)] if many else [setd(FOE, MODE, 1)])
            # 원본은 길에 세운 옵저버로 버로우와 다크 템플러를 본다. 시야를 나눠 받으면 같은 일을 하고, 적의 전멸을 세는 데 섞이지 않는다
            + ([] if r.get("blind") else [f'Run AI Script("+Vi{p - 1}")' for p in self.people]), keep=False)
        add(LIFE, ["Always()"], [f'Set Alliance Status("Player {p}", Allied Victory)' for p in self.people] + [f'Set Alliance Status("{FOE}", Enemy)'], keep=False)
        foes = {d.units[w[0]]["id"] for st in d.stages for w in st["waves"]}
        loads = [f'Modify Unit Hanger Count("{FOE}", "{d.stats[str(i)]["name"]}", {n}, 0, "Anywhere")' for i, n in LOADS.items() if i in foes]
        if loads:                                        # 적의 리버와 캐리어도 탄을 채워야 때린다
            add(FOE, ["Always()"], loads)
        if d.hidden():                                   # 늘 숨어 있는 적은 그 주인의 시야를 나눠 받으면 보인다
            add(f'{self.all}, "{LIFE}"', ["Always()"], ['Run AI Script("+Vi7")'], keep=False)
        for p in self.people:
            add(FOE, [atl(*here(p), 1)], [setd(*here(p), 1, "Subtract")])
        if d.crowd:                                      # 적이 나올 때마다 지금 남아 있는 사람 수를 본다
            add(FOE, ["Always()"], [setd(FOE, HEADS, 0)])
            for p in self.people:
                add(FOE, [atl(*here(p), 1)], [setd(FOE, HEADS, 1, "Add")])
        # 나간 사람의 유닛은 그 순간 중립이 된다. 싸우지도 않으면서 자리를 차지하므로 바로 치운다
        rows = self.clear_left()
        for i in range(0, len(rows), 60):
            add(FOE, ["Always()"], rows[i:i + 60])
        # 나간 사람의 자리는 빈다
        for p in self.people:
            add(FOE, gone(p) + [isd(FOE, HOST, p)], [setd(FOE, HOST, 0)])
            for n in reversed(self.turns):
                add(FOE, gone(p) + [isd(*share(p), n)], [setd(*share(p), 0)])
            for k in self.seats:
                add(FOE, gone(p) + [isd(*owner(k), p)], [setd(*owner(k), 0)])
        for p in self.people:
            add(FOE, [isd(FOE, HOST, 0), atl(*here(p), 1)], [setd(FOE, HOST, p)])
        # 난이도
        lobby = [isd(FOE, PHASE, LOBBY)]
        if many:
            add(FOE, lobby + [isd(FOE, MODE, 0), "Elapsed Time(At least, 5)", "Countdown Timer(At most, 0)"], [setd(FOE, MODE, d.usual)])
        for i, mode in enumerate(d.modes, 1):
            does = [f'Remove Unit At Location("{LIFE}", "{d.name("wall")}", All, "wall{w}")' for w in range(1, len(d.place["walls"]) + 1) if w not in mode["walls"]]
            if d.leaks:
                does.append(setd(FOE, LIVES, self.lives(i)))
            elif mode["life"] < 100:
                does += [f'Modify Unit Hit Points("{LIFE}", "{core}", {mode["life"]}, 0, "core{c}")' for c in range(1, len(d.cores) + 1)]
            if does:
                add(FOE, lobby + [isd(FOE, MODE, i)], does, keep=False)
        signs = [f'Remove Unit At Location("{NEUTRAL}", "Any unit", All, "mode{i}")' for i in range(1, len(d.modes) + 1)] if many else []
        add(FOE, lobby + ["Elapsed Time(At least, 3)", atl(FOE, MODE, 1)], signs + [setd(FOE, PHASE, NEW)], keep=False)
        # 새 단계: 저마다 정한 횟수만큼 고른다
        new = isd(FOE, PHASE, NEW)
        add(FOE, [new], [setd(FOE, STAGE, 1, "Add"), setd(FOE, WAVE, 0), setd(FOE, TICK, 0), setd(FOE, STALL, 0), setd(FOE, ORDER, 0), clock(r.get("prep", 0))]
            + [setd(*owner(k), 0) for k in self.seats] + [setd(*share(p), 0) for p in self.people])
        if self.timer:
            add(FOE, [new, isd(FOE, STAGE, 1)], [clock(r["prep_first"])])
        for p in self.people:
            add(FOE, [new, atl(*here(p), 1)], [setd(*share(p), d.picks)])
        add(FOE, [new], [setd(FOE, PHASE, PREP)])
        add(FOE, ["Always()"], [setd(FOE, BUSY, 0)])
        for p in self.people:
            for what in (share(p), (f"Player {p}", PICK)):
                add(FOE, [atl(*what, 1), atl(*here(p), 1)], [setd(FOE, BUSY, 1)])
        if self.timer:
            add(FOE, [isd(FOE, PHASE, PREP), "Countdown Timer(At most, 0)"], [setd(FOE, PHASE, FIGHT)])
        # 적: 묶음을 차례로 내보낸다. 버티는 단계는 시계가 다 갈 때까지 되풀이한다
        fight, men = isd(FOE, PHASE, FIGHT), f'Command("{FOE}", "Men", At most, 0)'
        add(FOE, [atl(FOE, TICK, 1)], [setd(FOE, TICK, 1, "Subtract")])
        kind = 0
        for i, st in enumerate(d.stages, 1):
            now, count = [fight, isd(FOE, STAGE, i)], len(d.beats(st))
            over = [setd(FOE, DONE, 1), setd(FOE, PHASE, 0)] if i == len(d.stages) else [setd(FOE, PHASE, REST), clock(r["rest"])]
            if "hold" in st:
                add(FOE, now + [atl(FOE, WAVE, 1), "Countdown Timer(At most, 0)", isd(FOE, LOST, 0)], [f'Remove Unit("{FOE}", "Men")'] + over)
                add(FOE, now + [isd(FOE, WAVE, count + 1)], [setd(FOE, WAVE, 1)])
            else:
                add(FOE, now + [isd(FOE, WAVE, count + 1), isd(FOE, TICK, 0), men, isd(FOE, LOST, 0)], over)
                if r.get("give_up"):
                    add(FOE, now + [isd(FOE, WAVE, count + 1)], [setd(FOE, STALL, 1, "Add")])
            add(FOE, now + [isd(FOE, WAVE, 0)], [setd(FOE, WAVE, 1), clock(st.get("hold", 0))])
            # 똑같은 묶음이 여러 번 나오므로 묶음마다 번호를 매기고, 난이도와 사람 수에 따른 마릿수는 번호마다 한 번만 적는다
            wide, same = [(when, d.beats(st, m)) for when, m in self.by_more(st)], {}
            for w, beat in enumerate(d.beats(st)):
                same.setdefault(tuple(beat), []).append(w)
            for ws in same.values():
                kind += 1
                for a, b in runs(ws):
                    add(FOE, now + [isd(FOE, TICK, 0)] + ([isd(FOE, WAVE, a + 1)] if a == b else [atl(FOE, WAVE, a + 1), atm(FOE, WAVE, b + 1)]), [setd(FOE, KIND, kind)])
                for when, beats in wide:
                    add(FOE, [isd(FOE, KIND, kind)] + when, [f'Create Unit("{FOE}", "{d.name(key)}", {size}, "gate{lane}")' for key, size, lane in beats[ws[0]]])
            add(FOE, now + [atl(FOE, KIND, 1)], [setd(FOE, KIND, 0), setd(FOE, WAVE, 1, "Add"), setd(FOE, TICK, round(st["gap"] * CYCLES)), setd(FOE, MOVE, 1)])
        order = lambda place, goal: f'Order("{FOE}", "Any unit", "{place}", "{goal}", attack)'
        goals = {j: [n for n, _at in d.goals(j)] for j in range(1, len(d.lanes) + 1)}
        add(FOE, [fight, atl(FOE, MOVE, 1)], [order(f"gate{j}", g[0]) for j, g in goals.items()] + [setd(FOE, MOVE, 0)])
        turns = list(dict.fromkeys(order(a, b) for g in goals.values() for a, b in zip(g, g[1:])))
        if turns:                                        # 중간 점에 닿은 적을 다음 점으로 보낸다. 너무 자주 시키면 때리지 못한다
            add(FOE, [fight], [setd(FOE, TURN, 1, "Add")])
            add(FOE, [fight, atl(FOE, TURN, round(CYCLES))], turns + [setd(FOE, TURN, 0)])
        # 멈춘 적을 가끔 다시 보낸다. 원본은 방장이 비콘을 밟으면 다시 보낸다(#124)
        add(FOE, [fight], [setd(FOE, ORDER, 1, "Add")])
        again = [order(n, goal) for n, _box, goal in d.legs()] or [order("Anywhere", "core1")]
        add(FOE, [fight, atl(FOE, ORDER, round(8 * CYCLES))], again + [setd(FOE, ORDER, 0)])
        if r.get("give_up"):                             # 원본에 없는 것: 오래 남은 적을 치우고 넘어간다
            add(FOE, [fight, atl(FOE, STALL, round(r["give_up"] * CYCLES))], [f'Remove Unit("{FOE}", "Men")', setd(FOE, STALL, 0)])
        # 지는 길
        early, end = ["Elapsed Time(At least, 3)", isd(FOE, DONE, 0)], [setd(FOE, LOST, 1), setd(FOE, PHASE, 0)]
        cores = range(1, len(d.cores) + 1)
        if d.leaks:
            for c in cores:
                for n in (10, 1):
                    add(FOE, [f'Bring("{FOE}", "Men", "core{c}", At least, {n})'], [f'Remove Unit At Location("{FOE}", "Men", {n}, "core{c}")', setd(FOE, LIVES, n, "Subtract")]
                        + [f'Set Score("Player {p}", Subtract, {n}, Custom)' for p in self.people])
            add(FOE, early + [atl(FOE, STAGE, 1), isd(FOE, LIVES, 0)], end, keep=False)
        elif d.lose == "all":
            add(FOE, early + [self.fallen(c) for c in cores], end, keep=False)
            for c in cores:                              # 부서진 곳으로 온 적은 그대로 지나간 것으로 친다. 안 치우면 단계가 안 끝난다
                add(FOE, [fight, self.fallen(c)], [f'Remove Unit At Location("{FOE}", "Men", All, "core{c}")'])
        else:
            for c in cores:
                add(FOE, early + [self.fallen(c)], end, keep=False)
        add(FOE, [isd(FOE, PHASE, REST), "Countdown Timer(At most, 0)"], [setd(FOE, PHASE, NEW)])

    def briefing(self):
        t, d = self.d.theme, self.d
        top = max(d.units, key=lambda k: sum(d.foes(st).get(k, 0) for st in d.stages))
        return scmap.briefing_text([d.line(x) for x in t["briefing"]], P.plain(d.line("objectives")), 7000, [(d.name(top), 0)])

    # --- 배치와 표 ---

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인)."""
        d, out = self.d, []

        def put(unit, x, y, owner):
            out.append((unit, round(x * 32), round(y * 32), owner))
        p = d.place
        for q in self.people:
            put(214, *p["host"]["start"], q)
            for x, y in self.eyes():
                put(101, x, y, q)
        put(214, *d.cores[0], 7)
        put(214, *ground.middle(d.lanes[0]["gate"]), 8)
        # 라이프 건물. 지나가는 수를 세는 맵에서는 아무도 안 때리는 표지일 뿐이라 중립으로 둔다
        core, owner_ = d.units["core"]["id"], 12 if d.leaks else 7
        size = d.stats[str(core)]
        for x, y in d.cores:
            put(core, int(x) + (.5 if size["place_w"] % 2 else 0), int(y) + (.5 if size["place_h"] % 2 else 0), owner_)
        for w in p["walls"]:
            for at in w["at"]:
                put(d.units["wall"]["id"], *at, 7)
        for q, (x, y) in enumerate(d.silos, 1):          # 서플라이는 겹쳐 쌓아도 된다
            put(SILO, x, y, q)
            for _n in range(d.depots()):
                put(DEPOT, x + .5, y + 2, q)
        for _hall, x, y in d.dodge.o["doors"] if d.dodge else ():
            put(HOST_BEACON, x, y, 12)
        signs = [(at, unit) for at, unit in zip(p["host"].get("modes", []) if len(d.modes) > 1 else [], SIGNS)] + [(p["host"]["go"], GO_SIGN)]
        for (x, y), unit in signs:
            put(HOST_BEACON, x, y, 12)
            put(unit, x, y - 1, 12)
        for it in d.shop.items if d.shop else ():
            put(HOST_BEACON, *it["beacon"], 12)
            put(PRICE, *it["tag"], 12)
        for hall in d.halls:
            for j in range(len(hall["sets"])):
                put(SET_BEACONS[j % len(SET_BEACONS)], *hall["beacons"][j], 12)
        for rows in d.samples():
            for row in rows:
                put(*row, 12)
        out += [(u, round(x * 32), round(y * 32), o) for u, x, y, o in d.extra_units]
        return out

    def eyes(self):
        """처음부터 밝혀 둘 자리. 고르는 방, 방장 자리, 자리판, 대기실, 지킬 곳은 늘 보이고, 나머지는 rules.sight 가 정한다."""
        d, p, out = self.d, self.d.place, []
        if d.rules["sight"] == "all":
            step = lambda n: [SIGHT * .7 + i * (n - SIGHT * 1.4) / max(1, math.ceil((n - SIGHT * 1.4) / (SIGHT * 1.35))) for i in range(math.ceil((n - SIGHT * 1.4) / (SIGHT * 1.35)) + 1)]
            return [(x, y) for y in step(d.h) for x in step(d.w)]
        if d.rules["sight"] == "lane":
            for j, row in enumerate(d.lanes, 1):
                total = sum(x[1] for x in P.along(row["line"]))
                n = max(1, round(total / 12))
                out += [d.lane_point(total * i / n, j)[0] for i in range(n + 1)]
        elif d.rules["sight"] == "seats":
            out += [tuple(s["at"]) for s in d.seats]
        out += [tuple(at) for at in d.cores] + [tuple(p["host"]["start"]), *(tuple(at) for at in p["host"].get("modes", []) + [p["host"]["go"]]), tuple(p["board"][0]), tuple(p["board"][-1]), ground.middle(p["camp"])]
        for hall in d.halls:
            out += [tuple(b) for b in hall["beacons"]] + [tuple(hall["shows"][i]) for i in (0, -1)] + [tuple(at) for job in (d.shop, d.dodge) if job for at in job.spots(hall)]
        if d.dodge:                                      # 달리기 전에 길을 보고 차례를 읽을 수 있어야 한다
            x0, y0, x1, y1 = d.dodge.box()
            out += [(x0 + (i + .5) * (x1 - x0) / nx, y0 + (j + .5) * (y1 - y0) / ny) for nx in [math.ceil((x1 - x0) / 13)] for ny in [math.ceil((y1 - y0) / 13)] for i in range(nx) for j in range(ny)]
        kept = []                                       # 바로 옆 것은 뺀다
        for at in out:
            if all(math.dist(at, x) > 4 for x in kept):
                kept.append(at)
        return kept

    def names(self):
        """맵에 보이는 유닛 이름."""
        d, name = self.d, lambda i: self.d.stats[str(i)]["name"]
        out = {d.name(k): d.label(k) for k in d.units}
        out.update({name(P.SIEGE[u["id"]]): d.label(k) for k, u in d.units.items() if u["id"] in P.SIEGE})
        out[name(d.mark)] = d.say("name_mark")
        most = max(len(h["sets"]) for h in d.halls)      # 비콘 종류가 다섯뿐이라 여섯째부터는 이름을 함께 쓴다
        out.update({name(u): d.say("name_set", n="·".join(str(n) for n in range(j, most + 1, len(SET_BEACONS)))) for j, u in enumerate(SET_BEACONS[:most], 1)})
        out.update({name(u): m["name"] for m, u in zip(d.modes if len(d.modes) > 1 else [], SIGNS)})
        out[name(GO_SIGN)] = d.say("name_go")
        out[name(HOST_BEACON)] = d.say("name_host")
        return out

    def definitions(self):
        """유닛 번호 → (체력, 실드, 방어, {무기: 피해})."""
        out = {}
        for spec in self.d.units.values():
            body, row = self.d.body(spec["id"]), (spec["hp"], spec.get("shields", 0), spec["armor"])
            hits = {g: h for g, h in ((body["ground_weapon"], spec.get("hit")), (body["air_weapon"], spec.get("hit_air"))) if g != P.NONE and h is not None}
            out[spec["id"]] = row + (hits,)
            if spec["id"] in P.SIEGE:
                big = P.SIEGE[spec["id"]]
                out[big] = row + ({self.d.body(big)["ground_weapon"]: spec.get("siege", siege_hit(spec["hit"]))},)
        return out


def siege_hit(hit):
    """시즈 모드의 피해. 원래 비율(30 대 70)을 따른다."""
    return round(hit * 7 / 3)


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def techs(design):
    """맵에 나오는 유닛이 쓰는 기술만."""
    mine = {k for s in design.sets.values() for k in s.get("units", {})} | (design.shop.sold() if design.shop else set())
    return sorted({t for k in mine for t in design.row(design.units[k]["id"]).get("tech", [])})


def fill_tables(sections, maker):
    """배치, 능력치, 생산·업그레이드·기술, 유닛 프리셋을 채운다. 나머지 섹션은 건드리지 않는다."""
    table = {name: body for name, body in sections}
    unix = table["UNIx"]
    for unit, (hp, shields, armor, hits) in maker.definitions().items():
        unix[unit] = 0
        struct.pack_into("<I", unix, 228 + unit * 4, hp * 256)
        struct.pack_into("<H", unix, 228 * 5 + unit * 2, shields)
        unix[228 * 7 + unit] = armor
        struct.pack_into("<H", unix, 228 * 8 + unit * 2, 24)             # 뽑는 건물이 없어 쓰이지 않는 값
        struct.pack_into("<HH", unix, 228 * 10 + unit * 2, 0, 0)
        struct.pack_into("<H", unix, 228 * 12 + unit * 2, 0)
        for gun, hit in hits.items():
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, hit)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, 0)
    if maker.d.silos:                                                    # 핵은 공짜고 정한 시간에 나온다
        unix[MISSILE] = 0
        struct.pack_into("<I", unix, 228 + MISSILE * 4, 100 * 256)
        struct.pack_into("<H", unix, 228 * 8 + MISSILE * 2, min(65535, round(maker.d.nuke_seconds * P.FRAMES)))
        struct.pack_into("<HH", unix, 228 * 10 + MISSILE * 2, 0, 0)
        struct.pack_into("<H", unix, 228 * 12 + MISSILE * 2, 0)
    job = maker.d.build
    if job:                                                              # 짓는 값과 시간. 수리비도 값에서 나온다
        for key in {"work", job.made}:
            unit = maker.d.units[key]["id"]
            struct.pack_into("<H", unix, 228 * 8 + unit * 2, round(job.o["work"]["seconds"] * P.FRAMES))
            struct.pack_into("<H", unix, 228 * 10 + unit * 2, job.price)
    # 생산·업그레이드는 모두 막는다. 트리거가 만드는 유닛은 여기에 막히지 않는다(NOTES.md)
    puni = table["PUNI"]
    puni[:228 * 13], puni[228 * 13:] = bytes(228 * 13), b"\1" * (228 * 12)
    if job:                                                              # 일꾼에게 남기는 건물 버튼은 하나뿐이다
        made = maker.d.units[job.made]["id"]
        for who in range(13):
            puni[who * 228 + made] = 1
    if maker.d.silos:
        for who in range(13):
            puni[who * 228 + MISSILE] = 1
    pupx = table["PUPx"]
    pupx[:61 * 26], pupx[61 * 26:] = bytes(61 * 26), b"\1" * (61 * 12)
    ptex, ready = table["PTEx"], techs(maker.d)
    one = bytes(int(i in ready) for i in range(44))
    ptex[:44 * 12], ptex[44 * 12:44 * 24] = one * 12, one * 12
    ptex[44 * 24:44 * 25], ptex[44 * 25:44 * 26], ptex[44 * 26:] = one, one, b"\1" * (44 * 12)
    fixed, price = {101, 214}, [it["price"] for it in maker.d.shop.items] if maker.d.shop else []
    hard = lambda unit, owner: owner == 12 or owner < 7 and unit in (SILO, DEPOT)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * hard(unit, owner), 3 if unit in fixed else 7 | 16 * (unit == PRICE),
                    owner - 1, 100, 100, 100, price.pop(0) if unit == PRICE else 0, 0, 16 * hard(unit, owner), 0, 0)      # 16 은 무적. 견본과 비콘, 핵 사일로
        for n, (unit, x, y, owner) in enumerate(maker.units()))


def coverage(eyes, w, h):
    """이 점들(픽셀)에서 SIGHT 타일까지 밝힐 때 보이는 땅의 비율."""
    lit = {(x, y) for ex, ey in eyes for y in range(max(0, int(ey / 32 - SIGHT)), min(h, int(ey / 32 + SIGHT) + 1)) for x in range(max(0, int(ex / 32 - SIGHT)), min(w, int(ex / 32 + SIGHT) + 1))
           if math.hypot(x + .5 - ex / 32, y + .5 - ey / 32) <= SIGHT}
    return len(lit) / (w * h)


def first_sight(s, stats):
    """저장된 맵에서 1번 사람이 시작하자마자 보는 땅의 비율. 가리개(MASK), 자기 유닛, 시야를 함께 쓰는 세력(FORC 의 8)의 유닛을 모두 센다."""
    w, h = struct.unpack_from("<HH", s["DIM "])
    if any(not v & 1 for v in s["MASK"]):
        return 1.0
    force = s["FORC"]
    share = {p for p in range(8) if p == 0 or force[p] == force[0] and force[16 + force[0]] & 8}
    return coverage([struct.unpack_from("<HH", s["UNIT"], o + 4) for o in range(0, len(s["UNIT"]), 36) if s["UNIT"][o + 16] in share and struct.unpack_from("<H", s["UNIT"], o + 8)[0] != 214], w, h)


def read_back(path, maker, faults):
    """저장한 맵을 다시 읽어 능력치, 배치, 로케이션 수가 설계와 같은지 견준다."""
    chk = path + ".check.chk"
    try:
        subprocess.run([scmap.find_cli(), "chk", path, chk], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        with open(chk, "rb") as f:
            s = dict(read_sections(f.read()))
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
    unix = s["UNIx"]
    ids = {u["id"]: k for k, u in maker.d.units.items()}
    for unit, want in maker.definitions().items():
        got = (struct.unpack_from("<I", unix, 228 + unit * 4)[0] / 256, struct.unpack_from("<H", unix, 228 * 5 + unit * 2)[0], unix[228 * 7 + unit], {g: struct.unpack_from("<H", unix, 228 * 16 + g * 2)[0] for g in want[3]})
        if got != want or unix[unit]:
            faults.add("저장한 맵", f"units.{ids.get(unit, unit)}", f"설계 {want} 와 맵 {got} 가 다릅니다")
    units = [struct.unpack_from("<HHH", s["UNIT"], o + 4) + (s["UNIT"][o + 16] + 1,) for o in range(0, len(s["UNIT"]), 36)]
    if sorted((u, x, y, p) for x, y, u, p in units) != sorted(maker.units()):
        faults.add("저장한 맵", "배치", "놓으려던 유닛과 맵의 유닛이 다릅니다")
    boxes = [struct.unpack_from("<IIII", s["MRGN"], o) for o in range(0, len(s["MRGN"]) - 19, 20)]
    for name, b in maker.d.locations().items():
        if tuple(round(v * 32) for v in b) not in boxes:
            faults.add("저장한 맵", f"로케이션 {name}", "맵에 없거나 자리가 다릅니다")
    seen = first_sight(s, maker.d.stats)
    want = coverage([(x * 32, y * 32) for x, y in maker.eyes() + maker.d.silos], maker.d.w, maker.d.h)
    if abs(seen - want) > .02:
        faults.add("저장한 맵", "rules.sight", f"처음 보이는 땅이 맵의 {seen * 100:.0f}% 인데 설계대로면 {want * 100:.0f}% 여야 합니다. 세력의 시야 공유나 미리 놓은 유닛을 보세요")
    if len(s["TRIG"]) // 2400 != len(maker.out) + len(maker.d.extra_triggers) + sum(t.count("Trigger(") - t.count("Preserve Trigger(") for t in maker.extra) + 3:
        faults.add("저장한 맵", "트리거", f"만든 수와 맵의 수가 다릅니다 (맵 {len(s['TRIG']) // 2400}개)")


def build(design, out, extra=(), judge=True, keep=False):
    """맵을 만들고 모든 검사를 거친다. 하나라도 어긋나면 맵을 남기지 않는다."""
    import balance
    work, faults = os.path.abspath(out) + ".making.scx", P.Faults(design.faults.bend)
    faults.rows, faults.notes = design.faults.rows[:], design.faults.notes[:]
    chk, report = work + ".chk", {}
    try:
        cli, trims = ground.build(design, work, install())
        grid = ground.check(cli, design, trims, faults)
        maker = Maker(design, extra)
        texts = maker.triggers(), maker.briefing()
        if not faults and judge:
            report = balance.judge(design, grid, faults)
        if faults and not keep:
            faults.stop()
        cli.set_map_name(design.say("title"), design.say("description"))
        scmap.setup_usemap_players(cli, design.people, [7, 8], "terran", "zerg")
        cli.edit("player", "set", work, "7", "--race", "terran", "--slot", "computer", "--force", "2")
        cli.edit("player", "set", work, "8", "--race", "zerg", "--slot", "computer", "--force", "3")
        for n, name in enumerate(("force_us", "force_life", "force_foe"), 1):
            cli.edit("force", "set", work, str(n), "--name", design.say(name), "--random-allies", "on" if n == 1 else "off", "--allied-victory", "on" if n == 1 else "off",
                     "--shared-vision", "on" if n == 1 else "off", "--randomize-start", "off")
        for name, box in design.locations().items():
            cli.edit("location", "add", work, *(str(round(v * 32)) for v in box), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, install())
        for name, shown in maker.names().items():
            cli.edit("unitdef", "set", work, name, "--name", shown)
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, maker)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        cli.apply_triggers(texts[0])
        cli.apply_briefing(texts[1])
        fix_names.apply(work)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        read_back(work, maker, faults)
        if faults:
            if keep:
                bad = os.path.splitext(out)[0] + "-쓰면안됨.scx"
                os.replace(work, bad)
                print(f"지형을 볼 수 있게 남겼습니다. 놀이에 쓰지 마세요: {bad}", file=sys.stderr)
            faults.stop()
        os.replace(work, out)
        return {**report, "triggers": len(maker.out), "doodads": trims, "notes": faults.told(), "seen": coverage([(x * 32, y * 32) for x, y in maker.eyes() + design.silos], design.w, design.h)}
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


# --- 명령줄 ---

def format_table():
    out = ["| 칸 | 꼴 | 폭 | 빼도 되나 | 뜻 |", "|---|---|---|---|---|"]
    for name, kind, lo, hi, optional, text in P.FORMAT["rows"]:
        size = "" if lo is None else f"{lo}~{hi}" + ("자" if kind == "글" else "개" if kind.endswith("들") else "")
        out.append(f"| `{name}` | {kind} | {size} | {'예' if optional else '아니요'} | {text} |")
    out += ["", "| theme 의 칸 | 언제 나오고 무엇을 알리나 |", "|---|---|"] + [f"| `{k}` | {v} |" for k, v in {**P.FORMAT["theme"], **P.FORMAT["theme_when"]}.items()]
    return "\n".join(out)


def unit_list(stats):
    words = {"us": "막는 쪽", "foe": "적", "picker": "고르는 유닛, 방장", "wall": "바리케이드", "core": "라이프 건물"}
    out = ["| 번호 | 이름 | 쓸 곳 | 원래 체력/실드/방어/피해 | 사거리 | 공격 주기(프레임) |", "|---|---|---|---|---|---|"]
    for i, row in P.CATALOG["units"].items():
        s = stats[i]
        b = stats[str(s["subunit1"])] if s["subunit1"] != 228 else s
        gun = b["ground_weapon"] != P.NONE
        hits = max(1, b["ground_hits"] * b["ground_dmg_factor"])
        out.append(f"| {i} | {row['name']} | {', '.join(words[x] for x in row['side'])} | {s['hp']}/{s['shields']}/{s['armor']}/" + (f"{b['ground_damage']}{f'x{hits}' if hits > 1 else ''}" if gun else "-")
                   + f" | {b['ground_range'] / 32:.0f} | {b['ground_cooldown'] if gun else '-'} |" if row["side"] != ["picker"] else f"| {i} | {row['name']} | {words['picker']} | {s['hp']}/0/0/- | - | - |")
    out += ["", "여기 없는 유닛도 번호나 영문 이름으로 쓸 수 있다. 정말 못 쓰는 것:"] + [f"- {who}: {why}." for who, why in P.CATALOG["never"]]
    return "\n".join(out)


def floor_list():
    out = ["| 타일셋 | 걷는 낮은 땅 | 걷는 높은 땅 | 못 걷는 땅(막을 때) | 걸어도 건물은 못 짓는 땅 |", "|---|---|---|---|---|"]
    for t in P.TILESETS:
        low = min(v[2] for v in P.FLOORS[t].values() if v[0])
        cut = lambda test: ", ".join(n for n, v in P.FLOORS[t].items() if test(v)) or "-"
        out.append(f"| {t} | {cut(lambda v: v[0] and v[2] == low)} | {cut(lambda v: v[0] and v[2] > low)} | {cut(lambda v: not v[0])} | {cut(lambda v: v[0] and not v[1])} |")
    return "\n".join(out)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON")
    p.add_argument("--cast", action="append", default=[], metavar="유닛=바꿀유닛", help="설계의 유닛을 다른 유닛으로 바꾼다 (여러 번 가능)")
    p.add_argument("--add", action="append", default=[], help="단계·세트·유닛·로케이션·트리거·글을 더 얹는 JSON (여러 번 가능)")
    p.add_argument("--extra-triggers", action="append", default=[], help="레시피 트리거 뒤에 붙일 트리거 글 파일 (여러 번 가능)")
    p.add_argument("--keep-rejected", action="store_true", help="거절돼도 지형을 볼 수 있게 '-쓰면안됨' 맵을 남긴다")
    p.add_argument("--format", action="store_true", help="설계 파일의 칸 목록")
    p.add_argument("--list-units", action="store_true", help="쓸 수 있는 유닛")
    p.add_argument("--list-floors", action="store_true", help="타일셋마다 쓸 수 있는 바닥")
    a = p.parse_args()
    if a.format:
        return print(format_table())
    if a.list_floors:
        return print(floor_list())
    if a.list_units:
        return print(unit_list(unit_table()))
    if not a.design:
        raise RecipeError("설계가 없습니다. 이 레시피는 골격이라 정해진 맵이 없습니다.\nNOTES.md 의 '새 맵을 설계하는 순서' 를 따라 아래를 정해 설계 파일로 적고 --design 으로 주세요.\n"
                          "  1. concept: 컨셉 한 문장\n  2. rules: 몇 명이 몇 번 고르나, 어떻게 지나, 난이도 목록\n  3. map: 크기, 타일셋, 지형 파일(붓이나 네모 타일)\n"
                          "  4. places: 길과 지킬 곳, 자리, 바리케이드, 방장 자리\n  5. units, sets, halls: 유닛 능력치, 고를 세트, 고르는 방\n"
                          "  6. stages: 단계마다 적과 나오는 방식, 정답 세트\n  7. theme, sounds: 글과 소리\n칸 목록은 --format 으로 봅니다.")
    if not a.out or not a.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if any("=" not in c for c in a.cast):
        raise RecipeError("--cast 는 유닛=바꿀유닛 꼴로 적어 주세요. 예: --cast ling=히드라")
    design = P.Design(a.design, unit_table(), dict(c.split("=", 1) for c in a.cast), a.add)
    report = build(design, a.out, a.extra_triggers, keep=a.keep_rejected)
    print(report.pop("table", ""))
    if report["notes"]:
        print("알려 둘 것(거절하지 않음)\n" + report["notes"])
    print(f"사람 {design.people}명, 자리 {design.n}개, 길 {len(design.lanes)}개, 처음 보이는 땅 {report['seen'] * 100:.0f}%, {len(design.stages)}단계, 트리거 {report['triggers']}개, 장식 {report['doodads']}개 → {a.out}")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
