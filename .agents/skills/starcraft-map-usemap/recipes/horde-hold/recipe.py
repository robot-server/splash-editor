"""네 사람이 산길을 하나씩 맡아 큰 무리를 막는 맵을 만든다.

    python3 recipe.py out.scx [--unit 히드라] [--leader 울트라] [--hordes 200] [--theme 내글.json]

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계와 수치는 NOTES.md.
"""
import argparse
import json
import os
import random
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import scmap     # noqa: E402
import terrain   # noqa: E402
import waves     # noqa: E402

SEATS = range(1, 5)
FOE = "Player 8"
HUMANS = ", ".join(f'"Player {p}"' for p in SEATS)
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다
HERE_NOW = "Dark Swarm"        # 플레이어별: 자리에 사람이 있으면 1 이상
QUEUE = "Disruption Web"       # 플레이어별: 굴에서 나올 부대 수
WAVE = "Dark Swarm"            # Player 8: 지금까지 나온 웨이브 번호
LIGHT = "Disruption Web"       # Player 8: 성소의 빛
DONE = "Scanner Sweep"         # Player 8: 다 막았으면 1
HEADS = "Nuclear Missile"      # Player 8: 시작한 사람 수
RESCUED = "Terran Civilian"    # Player 8: 성소가 적을 쓸어 냈으면 1
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로")}
HORDE_RANGE = (20, 1000)


class RecipeError(Exception):
    pass


def load(name):
    with open(name if os.path.isabs(name) else os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def particle(word, pair):
    code = ord(word[-1]) - 0xAC00 if word else -1
    final = code % 28 if 0 <= code < 11172 else 0
    return pair[0] if final and not (pair[0] == "으로" and final == 8) else pair[1]


def install():
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return path


def unit_table():
    """설치본 units.dat·weapons.dat 를 읽는다."""
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"],
                         capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


class Plan:
    """옵션과 데이터로 맵 내용을 정한다. 게임 파일은 stats 로만 받는다."""

    def __init__(self, stats, unit="저글링", leader=None, hordes=None, theme=None):
        self.stats, self.rules, self.layout = stats, load("rules.json"), load("layout.json")
        self.roster = load("units.json")
        self.hordes = self.rules["hordes"] if hordes is None else hordes
        if not HORDE_RANGE[0] <= self.hordes <= HORDE_RANGE[1]:
            raise RecipeError(f"부대 수는 {HORDE_RANGE[0]}~{HORDE_RANGE[1]} 이어야 합니다.")
        row = self.find(unit)
        boss = self.find(leader) if leader else self.by_id(row["leader"])
        self.unit, self.leader = row.get("twin", row["id"]), boss.get("twin", boss["id"])
        if self.weapon(self.unit) == self.weapon(self.leader):
            raise RecipeError(f"{row['label']}와 {boss['label']}는 무기가 같아 피해를 따로 정할 수 없습니다.")
        self.theme = load("theme.json")
        if theme:
            self._override(load(os.path.abspath(theme)))
        self.labels = {k: self.theme["labels"][k] or v
                       for k, v in (("unit", row["label"]), ("leader", boss["label"]))}
        self.sizes = waves.wave_sizes(self.hordes, self.rules)
        power = row.get("power", 1)
        self.rules["horde"]["dps"] *= power
        self.rules["horde"]["hp"] *= 1 + (power - 1) / 3
        self.horde_stats = waves.enemy_stats(stats, self.unit, self.rules["horde"])
        self.leader_stats = waves.enemy_stats(stats, self.leader, self.rules["leader"])

    # --- 고르기 ---

    def by_id(self, number):
        return next(r for r in self.roster["enemies"] if r["id"] == number)

    def find(self, word):
        """번호, 영문 이름, 한국어 이름(앞부분만 적어도 된다)으로 유닛을 찾는다."""
        key = str(word).strip().lower().replace(" ", "")
        rows = [(r, [str(r["id"]), r["label"], self.name(r["id"]), self.name(r["id"]).split(" ", 1)[-1]])
                for r in self.roster["enemies"]]
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            hit = [r for r, names in rows if any(test(n.lower().replace(" ", "")) for n in names)]
            if hit:
                return hit[0]
        for group in self.roster["blocked"]:
            names = group["names"] + [str(i) for i in group["ids"]] + [self.name(i) for i in group["ids"]]
            names += [self.name(i).split(" ", 1)[-1] for i in group["ids"]]
            if any(n.lower().replace(" ", "").startswith(key) for n in names):
                raise RecipeError(f"'{word}' 은(는) 쓸 수 없습니다: {group['why']}.")
        raise RecipeError(f"'{word}' 을(를) 모르겠습니다. --list-units 로 고를 수 있는 유닛을 보세요.")

    def name(self, number):
        return self.stats[str(number)]["name"]

    def weapon(self, number):
        return waves.weapon_of(self.stats, number)[0]

    def _override(self, mine):
        for key, value in mine.items():
            if key not in self.theme:
                raise RecipeError(f"테마에 없는 항목입니다: {key}")
            if type(value) is not type(self.theme[key]):
                raise RecipeError(f"테마 항목의 꼴이 다릅니다: {key}")
            if isinstance(value, dict):
                self.theme[key].update(value)
            else:
                self.theme[key] = value
        if len(self.theme["forces"]) != 2 or len(set(self.theme["forces"])) != 2:
            raise RecipeError("forces 는 서로 다른 이름 두 개여야 합니다.")

    # --- 글 ---

    def say(self, key, **extra):
        text = self.theme[key] if key in self.theme else key
        values = {**self.labels, "hordes": self.hordes, **extra}
        if key != "leader_name":
            values["leader_name"] = self.say("leader_name")

        def fill(m):
            word = m[1]
            if word in values:
                return str(values[word])
            if word[:-1] in values and word[-1] in PARTICLES:
                base = str(values[word[:-1]])
                return base + particle(base, PARTICLES[word[-1]])
            raise RecipeError(f"모르는 자리표시입니다: ${{{word}}}")
        text = re.sub(r"\$\{([^}]+)\}", fill, text)
        if '"' in text:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + text[:30])
        return text

    def line(self, key, **extra):
        """트리거에 넣을 글. 줄바꿈과 색은 이스케이프로 적는다."""
        return self.say(key, **extra).replace("\n", "\\r\\n")

    # --- 자리 ---

    def spot(self, point, seat):
        return terrain.mirror(point, seat - 1)

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인). 건물은 칸에 맞춘다."""
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        out = []
        for seat in SEATS:
            for name, x, y in self.layout["buildings"]:
                w, h = self.stats[str(ids[name])]["place_w"], self.stats[str(ids[name])]["place_h"]
                cx, cy = self.spot((x + w / 2, y + h / 2), seat)
                out.append((ids[name], round(cx * 32), round(cy * 32), seat))
            for name, places in self.layout["troops"].items():
                for x, y in places:
                    cx, cy = self.spot((x + .5, y + .5), seat)
                    out.append((ids[name], round(cx * 32), round(cy * 32), seat))
            for x, y in self.layout["revealers"]:
                cx, cy = self.spot((x, y), seat)
                out.append((101, round(cx * 32), round(cy * 32), seat))
            cx, cy = self.spot(self.layout["view"], seat)
            out.append((214, round(cx * 32), round(cy * 32), seat))
        x, y = terrain.CORE
        out.append((175, x * 32 - 16, y * 32, 12))
        out.append((214, x * 32, 6 * 32, 8))
        return out

    def locations(self):
        """로케이션 이름 → 픽셀 상자."""
        def box(point, half):
            x, y = point
            return tuple(round(v * 32) for v in (x - half, y - half, x + half, y + half))
        out = {"core": tuple(v * 32 for v in (terrain.CORE[0] - 5, terrain.CORE[1] - 4,
                                              terrain.CORE[0] + 5, terrain.CORE[1] + 4))}
        half = terrain.SIZE // 2 * 32
        for seat in SEATS:
            out[f"nest{seat}"] = box(self.spot(terrain.NEST, seat), 4)
            out[f"upper{seat}"] = box(self.spot(self.layout["upper"], seat), 4)
            out[f"lower{seat}"] = box(self.spot(self.layout["lower"], seat), 4)
            out[f"view{seat}"] = box(self.spot(self.layout["view"], seat), 1)
            x, y = (seat - 1 & 1) * half, (seat - 1 >> 1) * half
            out[f"lane{seat}"] = (x, y, x + half, y + half)
        return out

    # --- 트리거 ---

    def triggers(self):
        r, unit, leader = self.rules, self.name(self.unit), self.name(self.leader)
        out = []

        def add(owner, conditions, actions, keep=False):
            owner = owner if owner.startswith('"') else f'"{owner}"'
            rows = list(actions) + (["Preserve Trigger()"] if keep else [])
            if len(conditions) > 16 or len(rows) > 64:
                raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
            out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                       + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

        def show(key, **extra):
            return f'Display Text Message(Always Display, "{self.line(key, **extra)}")'

        def wave_is(how, number):
            return f'Deaths("{FOE}", "{WAVE}", {how}, {number})'

        # 사람: 자리 표시와 시작
        add(HUMANS, ["Always()"], [f'Set Deaths("Current Player", "{HERE_NOW}", Set To, 4)'], keep=True)
        for p in SEATS:
            others = [q for q in SEATS if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("{FOE}", Enemy)']
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + [f'Center View("view{p}")',
                   f'Set Resources("Current Player", Set To, {r["start_minerals"]}, ore)',
                   f'Set Deaths("{FOE}", "{LIGHT}", Add, {r["light"]})',
                   f'Set Deaths("{FOE}", "{HEADS}", Add, 1)']
                + [f'Set Score("Player {q}", Add, {r["light"]}, Custom)' for q in SEATS]
                + [f'Set Mission Objectives("{self.line("objectives")}")',
                   'Leaderboard Computer Players(disabled)',
                   f'Leader Board Points("{self.line("board")}", Custom)', show("start")])
        # 사람: 끝
        add(HUMANS, ["Elapsed Time(At least, 5)", f'Deaths("{FOE}", "{LIGHT}", At most, 0)'],
            [show("defeat"), "Defeat()"])
        add(HUMANS, [f'Deaths("{FOE}", "{DONE}", At least, 1)'], [show("victory"), "Victory()"])
        # 사람: 잡은 만큼 받는 광물. 큰 단위부터 바꿔 한 번에 127마리까지 처리한다
        score = self.stats[str(self.unit)]["destroy_score"]
        for bit in range(6, -1, -1):
            n = 1 << bit
            add(HUMANS, [f'Score("Current Player", Kills, At least, {score * n})'],
                [f'Set Score("Current Player", Subtract, {score * n}, Kills)',
                 f'Set Resources("Current Player", Add, {r["bounty"] * n}, ore)'], keep=True)
        # 사람: 안내
        add(HUMANS, ["Elapsed Time(At least, 20)"], [show("tower")])
        count, sent = len(self.sizes), 0
        lower = self.lower_from()
        for i, size in enumerate(self.sizes, 1):
            text = []
            if i == count:
                text.append(show("last"))
            elif waves.is_crest(i, count, r):
                text += [show("crest"), show("progress", sent=sent + size, left=self.hordes - sent - size)]
            if i == lower:
                text.append(show("lower"))
            if i == 3:
                text.append(show("upgrade"))
            if text:
                add(HUMANS, [wave_is("Exactly", i)], text)
            sent += size
        add(HUMANS, [f'Deaths("{FOE}", "{RESCUED}", At least, 1)'],
            [show("rescue", rescue=r["rescue_grant"]), 'Minimap Ping("core")',
             f'Set Resources("Current Player", Add, {r["rescue_grant"]}, ore)'])

        # 컴퓨터: 첫 무리까지 기다리는 시간
        add(FOE, ["Always()"], [f'Set Countdown Timer(Set To, {scmap.game_ticks(r["first_wait"])})',
                                *(f'Set Alliance Status("Player {p}", Enemy)' for p in SEATS)])
        # 컴퓨터: 웨이브. 네 산길에 똑같이 보내고 빈 산길은 바로 아래에서 치운다
        for i, size in enumerate(self.sizes, 1):
            crest = waves.is_crest(i, count, r)
            acts = [f'Set Deaths("{FOE}", "{WAVE}", Set To, {i})',
                    f'Set Countdown Timer(Set To, {scmap.game_ticks(r["crest_wait" if crest else "wave_wait"])})']
            for p in SEATS:
                acts.append(f'Set Deaths("Player {p}", "{QUEUE}", Add, {size})')
                if i > 1:
                    acts.append(f'Set Resources("Player {p}", Add, {r["wave_grant"]}, ore)')
                    acts.append(f'Order("{FOE}", "Men", "nest{p}", "core", attack)')
                if crest:
                    acts.append(f'Create Unit("{FOE}", "{leader}", {self.leaders(i)}, "nest{p}")')
            add(FOE, ["Elapsed Time(At least, 3)", "Countdown Timer(At most, 0)", wave_is("Exactly", i - 1)], acts)
        # 컴퓨터: 사람이 없는 산길을 비운다. 도중에 나간 자리도 같다
        for p in SEATS:
            add(FOE, ["Elapsed Time(At least, 3)", f'Deaths("Player {p}", "{HERE_NOW}", Exactly, 0)'],
                [f'Set Deaths("Player {p}", "{QUEUE}", Set To, 0)', f'Remove Unit("Player {p}", "Any unit")',
                 f'Remove Unit At Location("{FOE}", "Any unit", All, "lane{p}")'], keep=True)
            add(FOE, [f'Deaths("Player {p}", "{HERE_NOW}", At least, 1)'],
                [f'Set Deaths("Player {p}", "{HERE_NOW}", Subtract, 1)'], keep=True)
        # 컴퓨터: 굴에서 한 부대씩 나온다. 두 길은 번갈아 고른다
        add(FOE, ["Always()"], ['Set Switch("Switch 1", toggle)'], keep=True)
        for p in SEATS:
            ready = [f'Deaths("Player {p}", "{QUEUE}", At least, 1)',
                     f'Bring("{FOE}", "Men", "nest{p}", At most, {r["nest_room"]})',
                     f'Command("{FOE}", "Men", At most, {r["enemy_limit"]})']
            ways = [("upper", ['Switch("Switch 1", set)']),
                    ("upper", ['Switch("Switch 1", not set)', wave_is("At most", lower - 1)]),
                    ("lower", ['Switch("Switch 1", not set)', wave_is("At least", lower)])]
            # 앞 트리거가 줄인 대기열을 뒤 트리거가 또 줄이지 않도록 조건이 서로 겹치지 않는다
            for way, when in ways:
                add(FOE, ready + when,
                    [f'Create Unit("{FOE}", "{unit}", {waves.HORDE_SIZE}, "nest{p}")',
                     f'Set Deaths("Player {p}", "{QUEUE}", Subtract, 1)',
                     f'Order("{FOE}", "Men", "nest{p}", "{way}{p}", attack)'], keep=True)
            for way in ("upper", "lower"):
                add(FOE, [f'Bring("{FOE}", "Men", "{way}{p}", At least, 1)'],
                    [f'Order("{FOE}", "Men", "{way}{p}", "core", attack)'], keep=True)
        # 컴퓨터: 성소에 닿은 적은 빛을 깎고 사라진다
        for kind, n, cost in ((leader, 1, r["leader_light"]), (unit, 20, 20), (unit, 5, 5), (unit, 1, 1)):
            add(FOE, [f'Bring("{FOE}", "{kind}", "core", At least, {n})'],
                [f'Kill Unit At Location("{FOE}", "{kind}", {n}, "core")',
                 f'Set Deaths("{FOE}", "{LIGHT}", Subtract, {cost})']
                + [f'Set Score("Player {p}", Subtract, {cost}, Custom)' for p in SEATS], keep=True)
        # 컴퓨터: 빛이 많이 줄면 딱 한 번 적을 모두 쓸어 낸다. 기준은 시작한 사람 수에 맞춘다
        for n in SEATS:
            add(FOE, ["Elapsed Time(At least, 5)", f'Deaths("{FOE}", "{HEADS}", Exactly, {n})',
                      f'Deaths("{FOE}", "{LIGHT}", At most, {round(n * r["light"] * r["rescue_at"])})',
                      f'Deaths("{FOE}", "{LIGHT}", At least, 1)'],
                [f'Kill Unit("{FOE}", "Men")', f'Set Deaths("{FOE}", "{RESCUED}", Set To, 1)'])
        # 컴퓨터: 마무리. 길에서 멈춘 적이 남아 끝나지 않는 일을 막는다
        add(FOE, [wave_is("Exactly", count), "Countdown Timer(At most, 0)"],
            [f'Order("{FOE}", "Men", "Anywhere", "core", attack)',
             f"Set Countdown Timer(Set To, {scmap.game_ticks(20)})"], keep=True)
        add(FOE, [wave_is("Exactly", count), f'Command("{FOE}", "Men", At most, 0)']
            + [f'Deaths("Player {p}", "{QUEUE}", Exactly, 0)' for p in SEATS],
            [f'Set Deaths("{FOE}", "{DONE}", Set To, 1)'])
        return scmap.TRIGGER_SEP.join(out)

    def lower_from(self):
        """아랫길로도 오기 시작하는 웨이브."""
        return max(2, round(len(self.sizes) * self.rules["lower_path_from"]))

    def leaders(self, number):
        return 1 + number // 10

    def briefing(self):
        lines = [self.line(text) for text in self.theme["briefing"]]
        return scmap.briefing_text(lines, self.line("objectives"), 7000,
                                   [(self.name(self.unit), 0)])

    # --- 표 ---

    def names(self):
        """맵에 보이는 유닛 이름."""
        out = dict(self.theme["names"])
        out[self.name(self.unit)] = self.labels["unit"]
        out[self.name(self.leader)] = self.say("leader_name")
        return out

    def definitions(self):
        """유닛 번호 → 능력치와 무기 값."""
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        out = {}
        for name, d in self.rules["defence"].items():
            out[ids[name]] = {"weapons": {}, **d}
            if "damage" in d:
                s = self.stats[str(ids[name])]
                guns = {s["ground_weapon"], s["air_weapon"]} - {130}
                out[ids[name]]["weapons"] = {g: (d["damage"], d["bonus"]) for g in guns}
        for number, d in ((self.unit, self.horde_stats), (self.leader, self.leader_stats)):
            s = self.stats[str(number)]
            parts = [number] + ([s["subunit1"]] if s["subunit1"] != 228 else [])
            guns = {self.stats[str(i)][k] for i in parts for k in ("ground_weapon", "air_weapon")} - {130}
            for i in parts:
                out[i] = {"hp": d["hp"], "shields": 0, "armor": 0, "minerals": 0, "seconds": 1,
                          "weapons": {g: (d["damage"], 0) for g in guns}}
        return out


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 생산 목록, 업그레이드를 채운다. 나머지 섹션은 건드리지 않는다."""
    table = dict((name, body) for name, body in sections)
    unix, frames = table["UNIx"], waves.FRAMES
    hp_at, sh_at, ar_at, time_at, ore_at, gas_at = 228, 228 * 5, 228 * 7, 228 * 8, 228 * 10, 228 * 12
    gun_at, bonus_at = 228 * 16, 228 * 16 + 260
    for number, d in plan.definitions().items():
        unix[number] = 0
        struct.pack_into("<I", unix, hp_at + number * 4, d["hp"] * 256)
        struct.pack_into("<H", unix, sh_at + number * 2, d["shields"])
        unix[ar_at + number] = d["armor"]
        struct.pack_into("<H", unix, time_at + number * 2, round(d["seconds"] * frames))
        struct.pack_into("<H", unix, ore_at + number * 2, d["minerals"])
        struct.pack_into("<H", unix, gas_at + number * 2, 0)
        for gun, (damage, bonus) in d["weapons"].items():
            struct.pack_into("<H", unix, gun_at + gun * 2, damage)
            struct.pack_into("<H", unix, bonus_at + gun * 2, bonus)
    ids = {s["name"]: int(i) for i, s in plan.stats.items()}
    kit = {ids[name] for name in plan.rules["defence"]}
    puni = table["PUNI"]
    puni[228 * 12:228 * 13] = bytes(int(i in kit) for i in range(228))
    puni[228 * 13:] = b"\1" * (228 * 12)
    upgx, pupx, chosen = table["UPGx"], table["PUPx"], plan.rules["upgrades"]
    for i in range(61):
        d = chosen.get(str(i))
        pupx[61 * 24 + i], pupx[61 * 25 + i] = int(d is not None), 0
        if d:
            upgx[i] = 0
            for column, value in enumerate((d["minerals"], 0, 0, 0, round(d["seconds"] * frames), 0)):
                struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * (owner == 12),
                    3 if unit in (101, 214) else 7, owner - 1, 100, 100, 100, 0, 0, 0,
                    16 * (owner == 12), 0)      # 16 은 무적. 성소만 켠다
        for n, (unit, x, y, owner) in enumerate(plan.units()))


# --- 지형 ---

def dress(cli, plan, seed=11, want=90):
    """산마루와 길가에 나무와 바위를 놓는다. 길에는 걸을 수 있는 것만 놓는다."""
    rng = random.Random(seed)
    kinds, walk = scmap.group_terrain_name(terrain.TILESET), scmap.doodad_walk_table(terrain.TILESET)
    grid = cli.tiles(0, 0, terrain.SIZE, terrain.SIZE)
    pool = {}
    for d in cli.doodad_catalogue():
        if d["kind"] in ("High Jungle", "High Dirt", "Dirt", "Jungle") and d["w"] * d["h"] <= 30:
            if d["kind"].startswith("High") or walk.get(d["id"], {}).get("walk"):
                pool.setdefault(d["kind"], []).append(d)
    used = {(x // 32 + dx, y // 32 + dy) for _u, x, y, _o in plan.units()
            for dx in range(-3, 4) for dy in range(-3, 4)}
    rows = []
    for _ in range(want * 40):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, terrain.SIZE - 7), rng.randrange(1, terrain.SIZE - 7)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool or kind in ("Dirt", "Jungle") and rng.random() > .25:
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & used or any(kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{terrain.SIZE} {terrain.SIZE}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None
    return len(rows)


def lane_lengths(cli, plan):
    """굴에서 성소까지 걸어가는 길이(타일)를 산길·갈래마다 잰다. 막혔으면 오류."""
    from collections import deque
    grid = scmap.walk_grid(cli, terrain.TILESET, 0, 0, terrain.SIZE, terrain.SIZE)
    size = terrain.SIZE * 4

    def flood(start):
        far, todo = {start: 0}, deque([start])
        while todo:
            x, y = todo.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                near = (x + dx, y + dy)
                if 0 <= near[0] < size and 0 <= near[1] < size and grid[near[1]][near[0]] and near not in far:
                    far[near] = far[x, y] + 1
                    todo.append(near)
        return far
    out = {}
    for seat in SEATS:
        points = [tuple(int(v * 4) + 1 for v in plan.spot(p, seat))
                  for p in (terrain.NEST, plan.layout["upper"], plan.layout["lower"])]
        core = tuple(v * 4 for v in terrain.CORE)
        nest, up, low = (flood(p) for p in points)
        try:
            out[seat] = tuple(round((nest[p] + way[core]) / 4, 1) for p, way in ((points[1], up), (points[2], low)))
        except KeyError:
            raise RecipeError(f"{seat}번 산길이 성소까지 이어지지 않습니다.") from None
    return out


def ground_faults(cli, plan):
    """건물 밑은 지을 수 있고 유닛 밑은 걸을 수 있는지, 건물끼리 겹치지 않는지 본다."""
    tiles = scmap.tileset_tiles(cli, terrain.TILESET)
    grid, taken, out = cli.tiles(0, 0, terrain.SIZE, terrain.SIZE), {}, []
    for unit, x, y, owner in plan.units():
        s = plan.stats[str(unit)]
        if unit in (101, 214):
            continue
        w, h = s["place_w"], s["place_h"]
        building = s["speed"] == 0
        left, top = (x - w * 16) // 32, (y - h * 16) // 32
        for a in range(left, left + w):
            for b in range(top, top + h):
                level, can_walk, can_build = tiles[grid[b][a]][:3]
                if not can_walk or building and not can_build:
                    out.append(f"{s['name']} ({a},{b}) P{owner}")
                if building and taken.setdefault((a, b), (unit, x, y)) != (unit, x, y):
                    out.append(f"겹침 {s['name']} ({a},{b}) P{owner}")
    return out


# --- 만들기 ---

def build(plan, out):
    """맵을 만들고 산길 길이를 돌려준다."""
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        cli = scmap.new_map(work, terrain.SIZE, terrain.SIZE, terrain.TILESET, "High Dirt",
                            melee=False, install=install())
        terrain.draw(cli)
        scmap.scatter_tile_variants(cli, terrain.TILESET, random.Random(5), .5)
        dress(cli, plan)
        lengths = lane_lengths(cli, plan)
        faults = ground_faults(cli, plan)
        if faults:
            raise RecipeError("놓을 수 없는 자리가 있습니다: " + ", ".join(faults[:6]))
        cli.set_map_name(plan.say("title"), plan.say("description"))
        scmap.setup_usemap_players(cli, len(SEATS), [8], "protoss", race_of(plan.unit))
        for number, name in enumerate(plan.theme["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", name, "--random-allies", "off")
        for name, (x0, y0, x1, y1) in plan.locations().items():
            cli.edit("location", "add", work, str(x0), str(y0), str(x1), str(y1), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, install())
        for name, shown in plan.names().items():
            cli.edit("unitdef", "set", work, name, "--name", shown)
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, plan)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        cli.apply_triggers(plan.triggers())
        cli.apply_briefing(plan.briefing())
        os.replace(work, out)
        return lengths
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def race_of(unit):
    return "zerg" if 35 <= unit < 60 else "protoss" if 60 <= unit < 89 else "terran"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--unit", default="저글링", help="몰려오는 적 (기본 저글링)")
    p.add_argument("--leader", help="고비에 나오는 우두머리 (기본은 적마다 정해진 짝)")
    p.add_argument("--hordes", type=int, help="산길 하나에 오는 부대 수, 20~1000 (기본 100)")
    p.add_argument("--theme", help="바꿀 글만 적은 JSON")
    p.add_argument("--list-units", action="store_true", help="고를 수 있는 적을 보여 준다")
    args = p.parse_args()
    stats = unit_table()
    if args.list_units:
        for row in load("units.json")["enemies"]:
            print(row["id"], row["label"], stats[str(row["id"])]["name"], sep="\t")
        return
    if not args.out or not args.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    plan = Plan(stats, args.unit, args.leader, args.hordes, args.theme)
    lengths = build(plan, args.out)
    minutes = waves.length(plan.sizes, plan.rules) / 60
    print(f"{plan.labels['unit']} {plan.hordes}부대, 웨이브 {len(plan.sizes)}번, 약 {minutes:.0f}분 → {args.out}")
    print("산길 길이(타일):", ", ".join(f"{s}번 {a:.0f}/{b:.0f}" for s, (a, b) in lengths.items()))


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
