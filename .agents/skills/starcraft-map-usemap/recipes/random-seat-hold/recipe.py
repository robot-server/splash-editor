"""적을 보고 세트를 고르면 자리가 랜덤으로 정해지는 물량 막기 맵을 만든다.

    python3 recipe.py --design 설계.json out.scx [--cast 유닛=바꿀유닛 ...] [--add 더할것.json]
                      [--extra-triggers 더할것.txt] [--keep-rejected]
    python3 recipe.py --format        설계 파일의 칸 목록
    python3 recipe.py --list-units    쓸 수 있는 유닛
    python3 recipe.py --list-floors   타일셋마다 쓸 수 있는 바닥

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계하는 순서는 NOTES.md.
"""
import argparse
import itertools
import json
import os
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
SPOT = ("Protoss Arbiter Tribunal", "Protoss Robotics Support Bay", "Protoss Shield Battery", "Terran Nuclear Silo", "Terran Covert Ops", "Terran Physics Lab")
# 맵 전체 (Player 8)
PHASE, STAGE, WAVE, TICK, HOST, MODE, BUSY, LOST, DONE, MOVE, ORDER, ALERT, LEFT, POOL = (
    "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport", "Terran Refinery", "Terran Armory",
    "Terran Engineering Bay", "Terran Supply Depot", "Terran Bunker", "Terran Science Facility", "Protoss Forge",
    "Protoss Pylon", "Protoss Assimilator", "Protoss Stargate")
LOBBY, NEW, PREP, FIGHT, REST = 1, 2, 3, 4, 5
MORE = 9                      # SAW 의 값: 나간 사람의 몫을 받아 다시 알릴 때
MODES = {"easy": 1, "normal": 2, "hard": 3}
SEAT_SWITCHES, BOX_SWITCHES = (1, 2, 3), (4, 5, 6)
SET_BEACONS, HOST_BEACON = [194, 195, 196, 197, 198], 199
SIGNS = {"easy": 216, "normal": 217, "hard": 218, "go": 219}     # 방장 비콘 위에 세우는 푯말
CYCLES = 1000 / 84            # 하이퍼 트리거가 1초에 도는 수
ALIVE = 24                    # 사람이 있다고 보는 남은 주기
CASTERS = (34, 67)            # 마나를 가득 채워 만드는 유닛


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


class Maker:
    """설계 하나를 트리거와 배치로 바꾼다."""

    def __init__(self, design, extra=()):
        self.d, self.extra = design, []
        self.men = range(1, design.n + 1)
        self.all = ", ".join(f'"Player {p}"' for p in self.men)
        for name in extra:
            with open(name, encoding="utf-8") as f:
                self.extra.append(f.read().strip())

    # --- 트리거 ---

    def add(self, owner, conditions, actions, keep=True):
        owner = owner if owner.startswith('"') else f'"{owner}"'
        rows = list(actions) + (["Preserve Trigger()"] if keep else [])
        if len(conditions) > 16 or len(rows) > 64:
            raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
        self.out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                        + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

    def show(self, text, /, **extra):
        return f'Display Text Message(Always Display, "{self.d.line(text, **extra)}")'

    def create(self, set_id):
        out = []
        for key, n in self.d.group(set_id).items():
            caster = self.d.units[key]["id"] in CASTERS
            out.append(f'Create Unit{" with Properties" if caster else ""}({ME}, "{self.d.name(key)}", {n}, "camp"{", 1" if caster else ""})')
        return out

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
        if self.d.build:
            self.d.build.triggers(self)
        self.fight_side()
        self.system()
        return scmap.TRIGGER_SEP.join(self.out + self.d.extra_triggers + self.extra + scmap.hyper_triggers(FOE))

    def arrive(self):
        add, show, d = self.add, self.show, self.d
        for p in self.men:
            add(f"Player {p}", ["Always()"], [setd(*here(p), ALIVE)])
            for q in range(d.n + 1):
                add(f"Player {p}", [isd(*share(p), q)], [setd("Current Player", QUOTA, q)])
        for p in self.men:
            others = [q for q in self.men if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("{LIFE}", Allied Victory)', f'Set Alliance Status("{FOE}", Enemy)']
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + ["Leaderboard Computer Players(disabled)", f'Leader Board Kills("{d.line("kills")}", "Any unit")',
                   f'Set Mission Objectives("{d.line("objectives")}")', 'Center View("host")', show("start")], keep=False)
        add(self.all, [isd(FOE, LOST, 1)], [show("defeat"), "Defeat()"], keep=False)
        add(self.all, [isd(FOE, DONE, 1)], [show("victory"), "Victory()"], keep=False)

    def host(self):
        """방장: 난이도와 시작 신호. 방장은 남아 있는 가장 앞 번호다.

        방장 유닛은 고르는 유닛과 같은 종류다. 섞이지 않게 만들었는지는 죽음 수로 세고, 거둘 때는 고르는 방 안의 것만 거둔다.
        """
        add, show, man = self.add, self.show, self.d.name("picker")
        on = lambda place: f'Bring({ME}, "{man}", "{place}", At least, 1)'
        back = lambda place: f'Move Unit({ME}, "{man}", All, "{place}", "host")'
        for p in self.men:
            add(f"Player {p}", [isd(FOE, HOST, p), isd("Current Player", CAPTAIN, 0)],
                [f'Create Unit({ME}, "{man}", 1, "host")', setd("Current Player", CAPTAIN, 1), show("host"), 'Center View("host")'])
            add(f"Player {p}", [isd("Current Player", CAPTAIN, 1), f'Bring({ME}, "{man}", "Anywhere", Exactly, 0)'], [setd("Current Player", CAPTAIN, 0)])
        for name, mode in MODES.items():
            add(self.all, [isd(FOE, PHASE, LOBBY), isd(FOE, MODE, 0), on(name)], [setd(FOE, MODE, mode), back(name)])
            add(self.all, [isd(FOE, MODE, mode)], [show(name)], keep=False)
        add(self.all, [isd(FOE, PHASE, PREP), on("go"), atl(FOE, BUSY, 1)], [show("not_ready"), back("go")])
        add(self.all, [isd(FOE, PHASE, PREP), on("go"), isd(FOE, BUSY, 0)], [setd(FOE, PHASE, FIGHT), back("go")])
        add(self.all, [on("go")], [back("go")])

    def choose(self):
        """적을 보고 세트를 고른다. 사람이 자리보다 적으면 여러 번 고른다."""
        add, show, d, man = self.add, self.show, self.d, self.d.name("picker")
        # 지난 단계의 부대를 거둔다
        add(self.all, [isd(FOE, PHASE, NEW)], (d.build.reset() if d.build else []) + [f'Remove Unit({ME}, "{u}")' for u in self.troops()]
            + [f'Remove Unit At Location({ME}, "{man}", All, "room{h}")' for h in range(1, len(d.halls) + 1)]
            + [setd("Current Player", v, 0) for v in (SAW, PICK, DRAWN)])
        fresh = [isd(FOE, PHASE, PREP), isd("Current Player", SAW, 0)]
        for i, st in enumerate(d.stages, 1):
            says = [show("last" if i == len(d.stages) else "stage", stage=i, foes=d.foe_text(st))]
            says += [show(st["tip"])] if st.get("tip") else []
            if i > 1 and st["hall"] != d.stages[i - 2]["hall"]:
                says.append(show("new_hall"))
            add(self.all, fresh + [isd(FOE, STAGE, i)], says)
        for h, hall in enumerate(d.halls, 1):
            turns = [i for i, st in enumerate(d.stages, 1) if st["hall"] == h]
            now = [atl(FOE, STAGE, turns[0]), atm(FOE, STAGE, turns[-1])]
            rows = [show("box_line" if "random" in d.sets[s] else "set_line", n=j, note=d.say(d.sets[s]["note"]), set=d.set_text(s))
                    for j, s in enumerate(hall["sets"], 1)]
            add(self.all, fresh + now, rows + [f'Create Unit({ME}, "{man}", 1, "hall{h}")', f'Center View("hall{h}")'])
            for j, sid in enumerate(hall["sets"], 1):
                here = f"pick{h}_{j}"
                on, back = f'Bring({ME}, "{man}", "{here}", At least, 1)', f'Move Unit({ME}, "{man}", All, "{here}", "hall{h}")'
                go = [isd(FOE, PHASE, PREP), isd("Current Player", PICK, 0), atl("Current Player", QUOTA, 1), on]
                took = [setd("Current Player", PICK, 1), setd("Current Player", DRAWN, 0), back]
                ends = d.outcomes(sid)
                if len(ends) == 1:
                    add(self.all, go, self.create(sid) + took)
                else:
                    bits = BOX_SWITCHES[:len(ends).bit_length() - 1]
                    add(self.all, go, [f'Set Switch("Switch {b}", randomize)' for b in bits])
                    for n, end in enumerate(ends):
                        add(self.all, go + [f'Switch("Switch {b}", {"set" if n >> k & 1 else "not set"})' for k, b in enumerate(bits)],
                            self.create(end) + took + [show("box", set=d.set_text(end))])
                add(self.all, [on, isd("Current Player", QUOTA, 0), isd("Current Player", PICK, 0)], [show("no_more"), back])
            # 싸움이 시작됐는데 아직 안 고른 몫은 첫 세트가 나간다
            add(self.all, now + [isd(FOE, PHASE, FIGHT), isd("Current Player", PICK, 0), atl("Current Player", QUOTA, 1)],
                self.create(hall["sets"][0]) + [setd("Current Player", PICK, 1), setd("Current Player", DRAWN, 0), show("auto")])
        for q in self.men:
            add(self.all, fresh + [isd("Current Player", QUOTA, q)], [show("choose", left=q)])
        add(self.all, fresh, [setd("Current Player", SAW, 1)])
        # 고르는 동안 나간 사람의 몫을 받았으면 몇 번 더 고르는지 다시 알린다
        for q in self.men:
            add(self.all, [isd("Current Player", SAW, MORE), isd("Current Player", QUOTA, q)], [show("choose", left=q)])
        add(self.all, [isd("Current Player", SAW, MORE)], [setd("Current Player", SAW, 1)])

    def draw(self):
        """자리 뽑기. 스위치로 번호를 내고, 없는 번호나 찬 자리면 다음 주기에 다시 뽑는다."""
        add, show, d = self.add, self.show, self.d
        bits = SEAT_SWITCHES[:max(1, (d.n - 1).bit_length())]
        wait = isd("Current Player", PICK, 1)
        add(self.all, [wait], [f'Set Switch("Switch {b}", randomize)' for b in bits])
        for k in self.men:
            roll = [f'Switch("Switch {b}", {"set" if (k - 1) >> i & 1 else "not set"})' for i, b in enumerate(bits)]
            for p in self.men:
                add(f"Player {p}", [wait, isd(*owner(k), 0)] + roll,
                    [setd(*owner(k), p), setd("Current Player", DRAWN, k), setd("Current Player", PICK, 2)] + [setd(*x, 1, "Subtract") for x in (("Current Player", QUOTA), share(p))])
        for k, seat in enumerate(d.seats, 1):
            word = dict(seat=d.say(seat["name"]), note=d.say(seat["note"]))
            got = [isd("Current Player", PICK, 2), isd("Current Player", DRAWN, k)]
            come = [f'Move Unit({ME}, "Men", All, "camp", "seat{k}")', f'Create Unit({ME}, "{d.stats[str(P.MINE)]["name"]}", 1, "board{k}")',
                    f'Minimap Ping("seat{k}")', setd("Current Player", PICK, 0)]
            for q in range(1, d.n):
                add(self.all, got + [isd("Current Player", QUOTA, q)], come + [show("seat", left=q, **word)])
            add(self.all, got, come + [show("seat_last", **word), f'Center View("seat{k}")'])
            # 대기실에 늦게 나온 유닛도 따라 보낸다
            add(self.all, [isd("Current Player", PICK, 0), isd("Current Player", DRAWN, k), f'Bring({ME}, "Men", "camp", At least, 1)'],
                [f'Move Unit({ME}, "Men", All, "camp", "seat{k}")'])
            # 자리를 벗어나면 되돌린다. Any unit 으로 적으면 시야를 밝히는 유닛까지 끌려간다
            for p in self.men:
                add(f"Player {p}", [isd(*owner(k), p)],
                    [f'Move Unit({ME}, "Men", All, "{side}{k}", "seat{k}")' for side in ("front", "back")])

    def fight_side(self):
        """싸움 동안 사람에게 보이는 것."""
        add, show, d = self.add, self.show, self.d
        add(self.all, [isd(FOE, PHASE, PREP), isd("Current Player", SAW, 1), isd(FOE, BUSY, 0)], [show("ready"), setd("Current Player", SAW, 2)])
        now = [isd(FOE, PHASE, FIGHT), atm("Current Player", SAW, 2)]
        for k, seat in enumerate(d.seats, 1):
            for p in self.men:
                add(self.all, now + [isd(*owner(k), p)], [show("lineup", seat=d.say(seat["name"]), player=d.theme["players"][p - 1])])
        add(self.all, now, [show("fight"), setd("Current Player", SAW, 3)])
        close = [isd(FOE, PHASE, FIGHT), f'Bring("{FOE}", "Any unit", "core", At least, 1)', isd(FOE, ALERT, 0)]
        add(self.all, close, [show("leak"), 'Minimap Ping("core")'])
        add(FOE, close, [setd(FOE, ALERT, round(20 * CYCLES))])
        add(FOE, [atl(FOE, ALERT, 1)], [setd(FOE, ALERT, 1, "Subtract")])
        for i in range(1, len(d.stages)):
            add(self.all, [isd(FOE, PHASE, REST), isd(FOE, STAGE, i), atm("Current Player", SAW, 3)], [show("clear", stage=i), setd("Current Player", SAW, 4)])

    def system(self):
        add, d, r = self.add, self.d, self.d.rules
        core, wall = d.name("core"), d.name("wall")
        gone = lambda p: ["Elapsed Time(At least, 3)", isd(*here(p), 0)]
        add(FOE, ["Always()"], [f'Set Alliance Status("Player {p}", Enemy)' for p in self.men] + [f'Set Alliance Status("{LIFE}", Enemy)', setd(FOE, PHASE, LOBBY), clock(r["lobby"] + 4)], keep=False)
        add(LIFE, ["Always()"], [f'Set Alliance Status("Player {p}", Allied Victory)' for p in self.men] + [f'Set Alliance Status("{FOE}", Enemy)'], keep=False)
        for p in self.men:
            add(FOE, [atl(*here(p), 1)], [setd(*here(p), 1, "Subtract")])
        # 나간 사람의 유닛은 그 순간 중립이 된다. 싸우지도 않으면서 자리를 차지하므로 바로 치운다
        rows = self.clear_left()
        for i in range(0, len(rows), 60):
            add(FOE, ["Always()"], rows[i:i + 60])
        # 나간 사람의 몫은 방장에게 넘긴다
        for p in self.men:
            add(FOE, gone(p) + [isd(FOE, HOST, p)], [setd(FOE, HOST, 0)])
            for n in range(d.n, 0, -1):
                add(FOE, gone(p) + [isd(*share(p), n)], [setd(*share(p), 0), setd(FOE, POOL, n, "Add")])
            for k in self.men:
                add(FOE, gone(p) + [isd(*owner(k), p)], [setd(*owner(k), 0), setd(FOE, POOL, 1, "Add")])
        for p in self.men:
            add(FOE, [isd(FOE, HOST, 0), atl(*here(p), 1)], [setd(FOE, HOST, p)])
        for p in self.men:
            add(FOE, [isd(FOE, HOST, p), isd(FOE, POOL, 1), isd(FOE, PHASE, PREP), atl(f"Player {p}", SAW, 1)], [setd(f"Player {p}", SAW, MORE)])
            add(FOE, [isd(FOE, HOST, p), atl(FOE, POOL, 1)], [setd(*share(p), 1, "Add"), setd(FOE, POOL, 1, "Subtract")])
        # 난이도
        add(FOE, [isd(FOE, PHASE, LOBBY), isd(FOE, MODE, 0), "Elapsed Time(At least, 5)", "Countdown Timer(At most, 0)"], [setd(FOE, MODE, MODES["normal"])])
        lobby = [isd(FOE, PHASE, LOBBY)]
        for i, w in enumerate(d.place["walls"], 1):
            add(FOE, lobby + [atl(FOE, MODE, 2 if w["keep"] == "easy" else 3)], [f'Remove Unit At Location("{LIFE}", "{wall}", All, "wall{i}")'], keep=False)
        for mode, life in ((2, r["normal_life"]), (3, r["hard_life"])):
            add(FOE, lobby + [isd(FOE, MODE, mode)], [f'Modify Unit Hit Points("{LIFE}", "{core}", {life}, 0, "core")'], keep=False)
        add(FOE, lobby + [atl(FOE, MODE, 1)], [f'Remove Unit At Location("{NEUTRAL}", "Any unit", All, "{m}")' for m in MODES] + [setd(FOE, PHASE, NEW)], keep=False)
        # 새 단계: 자리 수만큼의 몫을 있는 사람에게 돌아가며 나눈다
        new = isd(FOE, PHASE, NEW)
        add(FOE, [new], [setd(FOE, STAGE, 1, "Add"), setd(FOE, WAVE, 1), setd(FOE, TICK, 0), setd(FOE, LEFT, d.n), setd(FOE, POOL, 0), setd(FOE, ORDER, 0), clock(r["prep"])]
            + [setd(*v(k), 0) for k in self.men for v in (owner, share)])
        add(FOE, [new, isd(FOE, STAGE, 1)], [clock(r["prep_first"])])
        for _turn, p in itertools.product(self.men, self.men):
            add(FOE, [new, atl(FOE, LEFT, 1), atl(*here(p), 1)], [setd(*share(p), 1, "Add"), setd(FOE, LEFT, 1, "Subtract")])
        add(FOE, [new], [setd(FOE, PHASE, PREP)])
        add(FOE, ["Always()"], [setd(FOE, BUSY, 0)])
        for p in self.men:
            for what in (share(p), (f"Player {p}", PICK)):
                add(FOE, [atl(*what, 1), atl(*here(p), 1)], [setd(FOE, BUSY, 1)])
        add(FOE, [isd(FOE, PHASE, PREP), "Countdown Timer(At most, 0)"], [setd(FOE, PHASE, FIGHT)])
        # 적: 묶음을 차례로 내보낸다
        fight = isd(FOE, PHASE, FIGHT)
        add(FOE, [atl(FOE, TICK, 1)], [setd(FOE, TICK, 1, "Subtract")])
        for i, st in enumerate(d.stages, 1):
            w = 0
            for key, size, times in st["waves"]:
                for _ in range(times):
                    w += 1
                    add(FOE, [fight, isd(FOE, STAGE, i), isd(FOE, WAVE, w), isd(FOE, TICK, 0)],
                        [f'Create Unit("{FOE}", "{d.name(key)}", {size}, "gate")', setd(FOE, WAVE, 1, "Add"), setd(FOE, TICK, round(st["gap"] * CYCLES)), setd(FOE, MOVE, 1), clock(0)])
            clear = [fight, isd(FOE, STAGE, i), isd(FOE, WAVE, w + 1), isd(FOE, TICK, 0), f'Command("{FOE}", "Men", At most, 0)', isd(FOE, LOST, 0)]
            add(FOE, clear, [setd(FOE, DONE, 1), setd(FOE, PHASE, 0)] if i == len(d.stages) else [setd(FOE, PHASE, REST), clock(r["rest"])])
        add(FOE, [fight, atl(FOE, MOVE, 1)], [f'Order("{FOE}", "Any unit", "gate", "core", attack)', setd(FOE, MOVE, 0)])
        # 멈춘 적이 없게 가끔 다시 보낸다
        add(FOE, [fight], [setd(FOE, ORDER, 1, "Add")])
        add(FOE, [fight, atl(FOE, ORDER, round(8 * CYCLES))], [f'Order("{FOE}", "Any unit", "Anywhere", "core", attack)', setd(FOE, ORDER, 0)])
        add(FOE, ["Elapsed Time(At least, 3)", isd(FOE, DONE, 0), f'Bring("{LIFE}", "{core}", "core", At most, 0)'], [setd(FOE, LOST, 1), setd(FOE, PHASE, 0)], keep=False)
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
        p, watch = d.place, []
        total = sum(r[1] for r in P.along(p["lane"]))
        watch += [d.lane_point(total * i / max(1, round(total / 12)))[0] for i in range(max(1, round(total / 12)) + 1)]
        watch += [p["host"]["start"], p["board"][0], p["board"][-1], ground.middle(p["camp"])] + [h[k][i] for h in d.halls for k in ("beacons", "shows") for i in (0, -1)]
        for q in self.men:
            put(214, *p["host"]["start"], q)
            for x, y in watch:
                put(101, x, y, q)
        put(214, *p["core"], 7)
        put(214, *ground.middle(p["gate"]), 8)
        core = d.units["core"]["id"]
        size = d.stats[str(core)]
        put(core, int(p["core"][0]) + (.5 if size["place_w"] % 2 else 0), int(p["core"][1]) + (.5 if size["place_h"] % 2 else 0), 7)
        for w in p["walls"]:
            for at in w["at"]:
                put(d.units["wall"]["id"], *at, 7)
        for name, unit in SIGNS.items():
            put(HOST_BEACON, *p["host"][name], 12)
            put(unit, p["host"][name][0], p["host"][name][1] - 1, 12)
        for hall in d.halls:
            for j in range(len(hall["sets"])):
                put(SET_BEACONS[j], *hall["beacons"][j], 12)
        for rows in d.samples():
            for row in rows:
                put(*row, 12)
        out += [(u, round(x * 32), round(y * 32), o) for u, x, y, o in d.extra_units]
        return out

    def names(self):
        """맵에 보이는 유닛 이름."""
        d, name = self.d, lambda i: self.d.stats[str(i)]["name"]
        out = {d.name(k): d.label(k) for k in d.units}
        out.update({name(P.SIEGE[u["id"]]): d.label(k) for k, u in d.units.items() if u["id"] in P.SIEGE})
        out[name(P.MINE)] = d.say("name_mark")
        out.update({name(u): d.say("name_set", n=j) for j, u in enumerate(SET_BEACONS[:max(len(h["sets"]) for h in d.halls)], 1)})
        out.update({name(u): d.say("name_" + k) for k, u in SIGNS.items()})
        out[name(HOST_BEACON)] = d.say("name_host")
        return out

    def definitions(self):
        """유닛 번호 → (체력, 실드, 방어, 무기, 피해)."""
        out = {}
        for spec in self.d.units.values():
            gun = self.d.body(spec["id"])["ground_weapon"]
            row = (spec["hp"], spec.get("shields", 0), spec["armor"])
            out[spec["id"]] = row + (gun, spec.get("hit"))
            if spec["id"] in P.SIEGE:
                big = P.SIEGE[spec["id"]]
                out[big] = row + (self.d.body(big)["ground_weapon"], siege_hit(spec["hit"]))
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
    mine = {k for s in design.sets.values() for k in s.get("units", {})}
    return sorted({t for k in mine for t in design.row(design.units[k]["id"]).get("tech", [])})


def fill_tables(sections, maker):
    """배치, 능력치, 생산·업그레이드·기술, 유닛 프리셋을 채운다. 나머지 섹션은 건드리지 않는다."""
    table = {name: body for name, body in sections}
    unix = table["UNIx"]
    for unit, (hp, shields, armor, gun, hit) in maker.definitions().items():
        unix[unit] = 0
        struct.pack_into("<I", unix, 228 + unit * 4, hp * 256)
        struct.pack_into("<H", unix, 228 * 5 + unit * 2, shields)
        unix[228 * 7 + unit] = armor
        struct.pack_into("<H", unix, 228 * 8 + unit * 2, 24)             # 뽑는 건물이 없어 쓰이지 않는 값
        struct.pack_into("<HH", unix, 228 * 10 + unit * 2, 0, 0)
        struct.pack_into("<H", unix, 228 * 12 + unit * 2, 0)
        if hit is not None and gun != P.NONE:
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, hit)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, 0)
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
    pupx = table["PUPx"]
    pupx[:61 * 26], pupx[61 * 26:] = bytes(61 * 26), b"\1" * (61 * 12)
    ptex, ready = table["PTEx"], techs(maker.d)
    one = bytes(int(i in ready) for i in range(44))
    ptex[:44 * 12], ptex[44 * 12:44 * 24] = one * 12, one * 12
    ptex[44 * 24:44 * 25], ptex[44 * 25:44 * 26], ptex[44 * 26:] = one, one, b"\1" * (44 * 12)
    # 프리셋 1: 마나를 가득 채운다
    table["UPRP"][:20] = struct.pack("<HHBBBBIHHI", 0, 8, 0, 100, 100, 100, 0, 0, 0, 0)
    table["UPUS"][0] = 1
    fixed = {101, 214}
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * (owner == 12), 3 if unit in fixed else 7,
                    owner - 1, 100, 100, 100, 0, 0, 16 * (owner == 12), 0, 0)      # 16 은 무적. 견본과 비콘
        for n, (unit, x, y, owner) in enumerate(maker.units()))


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
        gun = want[3]
        got = (struct.unpack_from("<I", unix, 228 + unit * 4)[0] / 256, struct.unpack_from("<H", unix, 228 * 5 + unit * 2)[0], unix[228 * 7 + unit])
        hit = struct.unpack_from("<H", unix, 228 * 16 + gun * 2)[0] if gun != P.NONE else None
        if got != want[:3] or hit != want[4] or unix[unit]:
            faults.add("저장한 맵", f"units.{ids.get(unit, unit)}", f"설계 {want[:3] + want[4:]} 와 맵 {got + (hit,)} 가 다릅니다")
    units = [struct.unpack_from("<HHH", s["UNIT"], o + 4) + (s["UNIT"][o + 16] + 1,) for o in range(0, len(s["UNIT"]), 36)]
    if sorted((u, x, y, p) for x, y, u, p in units) != sorted(maker.units()):
        faults.add("저장한 맵", "배치", "놓으려던 유닛과 맵의 유닛이 다릅니다")
    boxes = [struct.unpack_from("<IIII", s["MRGN"], o) for o in range(0, len(s["MRGN"]) - 19, 20)]
    for name, b in maker.d.locations().items():
        if tuple(round(v * 32) for v in b) not in boxes:
            faults.add("저장한 맵", f"로케이션 {name}", "맵에 없거나 자리가 다릅니다")
    if len(s["TRIG"]) // 2400 != len(maker.out) + len(maker.d.extra_triggers) + sum(t.count("Trigger(") - t.count("Preserve Trigger(") for t in maker.extra) + 3:
        faults.add("저장한 맵", "트리거", f"만든 수와 맵의 수가 다릅니다 (맵 {len(s['TRIG']) // 2400}개)")


def build(design, out, extra=(), judge=True, keep=False):
    """맵을 만들고 모든 검사를 거친다. 하나라도 어긋나면 맵을 남기지 않는다."""
    import balance
    work, faults = os.path.abspath(out) + ".making.scx", P.Faults()
    faults.rows += design.faults.rows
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
        scmap.setup_usemap_players(cli, design.n, [7, 8], "terran", "zerg")
        cli.edit("player", "set", work, "7", "--race", "terran", "--slot", "computer", "--force", "2")
        cli.edit("player", "set", work, "8", "--race", "zerg", "--slot", "computer", "--force", "3")
        for n, name in enumerate(("force_us", "force_life", "force_foe"), 1):
            cli.edit("force", "set", work, str(n), "--name", design.say(name), "--random-allies", "off", "--randomize-start", "off")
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
        return {**report, "triggers": len(maker.out), "doodads": trims}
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
    out += ["", "| theme 의 칸 | 언제 나오고 무엇을 알리나 |", "|---|---|"] + [f"| `{k}` | {v} |" for k, v in P.FORMAT["theme"].items()]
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
    out += ["", "쓰지 않는 유닛과 까닭:"] + [f"- {', '.join(stats[str(i)]['name'] for i in g['ids'])}: {g['why']}." for g in P.CATALOG["blocked"]]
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
                          "  1. concept: 컨셉 한 문장\n  2. map: 크기, 타일셋, 지형 파일\n  3. places: 길, 자리 3~6개, 라이프, 바리케이드, 방장 자리\n"
                          "  4. units, sets, halls: 유닛 능력치, 고를 세트, 고르는 방\n  5. stages: 단계마다 적과 정답 세트\n  6. rules, theme: 시간과 글\n칸 목록은 --format 으로 봅니다.")
    if not a.out or not a.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if any("=" not in c for c in a.cast):
        raise RecipeError("--cast 는 유닛=바꿀유닛 꼴로 적어 주세요. 예: --cast ling=히드라")
    design = P.Design(a.design, unit_table(), dict(c.split("=", 1) for c in a.cast), a.add)
    report = build(design, a.out, a.extra_triggers, keep=a.keep_rejected)
    print(report.pop("table", ""))
    print(f"{design.n}자리, {len(design.stages)}단계, 트리거 {report['triggers']}개, 장식 {report['doodads']}개 → {a.out}")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
