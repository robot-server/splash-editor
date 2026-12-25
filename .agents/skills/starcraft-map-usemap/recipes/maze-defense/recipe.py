"""언덕 위에서 길을 쏘아 막고, 골짜기를 열어 적이 걷는 길을 늘려 가는 1~4인 디펜스를 만든다.

    python3 recipe.py out.scx [--gunner 히드라] [--boss 토라스크] [--theme 내글.json] [--rules 내수치.json]
                              [--extra 더할것.json] [--extra-triggers 더할트리거.txt]

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계와 수치는 NOTES.md.
"""
import argparse
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
from collections import deque

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import scmap     # noqa: E402
import terrain   # noqa: E402

SEATS = range(1, 5)
MASTER = "Player 8"                       # 웨이브 시계와 하이퍼 트리거. 4번 레인의 적도 맡는다
HUMANS = ", ".join(f'"Player {p}"' for p in SEATS)
LANES = ", ".join(f'"Player {p + 4}"' for p in SEATS)
FRAMES = 1000 / 42                        # Fastest 1초의 프레임 수
CYCLE = 2 / FRAMES                        # 하이퍼 트리거를 깔았을 때 트리거가 한 바퀴 도는 초
NODE = 2.5                                # 갈림목·모퉁이 로케이션의 반쪽 크기(타일)
CROWD = 10                                # 산 유닛이 나오는 자리에 이만큼 서 있으면 더 팔지 않는다
BIG = 3                                   # 길에서 비어 있어야 하는 반쪽 폭(미니타일). 울트라 몸은 반쪽이 19픽셀이라 여유가 있다

# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다.
# 사람 플레이어 칸
HERE_NOW = "Dark Swarm"                   # 자리에 사람이 있으면 1 이상
BUY_WAIT = "Disruption Web"               # 다시 살 수 있을 때까지 남은 바퀴 수
LOOP_VARS = ["Scanner Sweep", "Nuclear Missile", "Psi Emitter", "Khaydarin Crystal", "Uraj Crystal"]
# 적 플레이어(5~8) 칸
QUEUES = ["Khalis Crystal", "Overmind Cocoon", "Psi Disrupter"]   # 묶음마다 아직 안 나온 수
SPAWN_WAIT = ["Norad II (Crashed)", "Warp Gate", "Stasis Cell/Prison"]
CLEAR = "Zerg Flag Beacon"                # 마지막 웨이브까지 다 치웠으면 1
SWEEP = "Khadarin Crystal Formation (Unused)"
TURN = "Kakaru (Twilight)"                # 모퉁이에서 다음 명령을 내릴 때까지 남은 바퀴 수
# Player 8 칸
WAVE = "Cantina (Unused)"                 # 지금까지 시작한 웨이브 번호
LIVES = "Mining Platform (Unused)"        # 남은 라이프(모두 함께 쓴다)
LEAKED = "Ruins (Unused)"                 # 한 번이라도 새어 나갔으면 1

ROLES = {"gunner": "guns", "cannon": "guns", "swarm": "enemies", "walker": "enemies",
         "shield": "enemies", "boss": "enemies"}
TEMPLAR, STORM_WEAPON, STORM = 67, 84, 19
CIVILIAN, COCOON, SHOP_BEACON, GATE_BEACON = 15, 59, 196, 195
SIZE_FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}   # 폭발형, 진동형, 일반형 → 소형, 중형, 대형
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로")}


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


def cycles(seconds):
    return max(1, round(seconds / CYCLE))


def merge(base, mine, where):
    """base 에 mine 을 얹는다. 목록은 통째로 갈고 사전은 안쪽까지 얹는다."""
    for key, value in mine.items():
        if key.startswith("_"):
            continue
        if key not in base and where == "테마" and not isinstance(value, str):
            raise RecipeError(f"{where}에 없는 항목입니다: {key}")
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value, where + "." + key)
        elif key in base and isinstance(base[key], (dict, list)) and type(value) is not type(base[key]):
            raise RecipeError(f"{where} 항목의 꼴이 다릅니다: {key}")
        else:
            base[key] = value


class Plan:
    """옵션과 데이터로 맵 내용을 정한다. 게임 파일은 stats 로만 받는다."""

    def __init__(self, stats, units=None, theme=None, rules=None, extra=None, extra_triggers=None):
        self.stats = stats
        self.rules, self.layout, self.roster, self.theme = (load(n + ".json") for n in
                                                            ("rules", "layout", "units", "theme"))
        for target, mine, where in ((self.rules, rules, "수치"), (self.theme, theme, "테마")):
            if mine:
                merge(target, load(os.path.abspath(mine)) if isinstance(mine, str) else mine, where)
        self.extra = (load(os.path.abspath(extra)) if isinstance(extra, str) else extra) or {}
        self.extra_triggers = extra_triggers or ""
        self.layout["hill"] = [(x, int(y)) for y, spans in self.layout["hill_rows"].items()
                               for a, b in spans for x in range(a, b + 1)]
        self.waves = self.rules["waves"]
        self.loops = {lp["id"]: lp for lp in self.layout["loops"]}
        self._cast(units or {})
        self._check()

    # --- 역할과 유닛 ---

    def name(self, number):
        return self.stats[str(number)]["name"]

    def find(self, word, group, role=None):
        """번호, 영문 이름, 한국어 이름(앞부분만 적어도 된다)으로 유닛을 찾는다."""
        key = str(word).strip().lower().replace(" ", "")

        def keys(r):
            full = self.name(r["id"])
            return [n.lower().replace(" ", "") for n in (str(r["id"]), r["label"], full, full.split(" ", 1)[-1])]
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            hit = [r for r in self.roster[group] if any(test(n) for n in keys(r))]
            if hit:
                if role and hit[0].get("role", role) != role:
                    raise RecipeError(f"'{word}': {role} 역할에는 쓸 수 없습니다. {self.roster['role_why'][role]}.")
                return hit[0]
        for row in self.roster["blocked"]:
            names = row["names"] + [str(i) for i in row["ids"]] + [self.name(i) for i in row["ids"]]
            if len(key) >= 2 and any(n.lower().replace(" ", "").startswith(key) for n in names):
                raise RecipeError(f"'{word}': 쓸 수 없습니다. {row['why']}.")
        what = "언덕에서 길까지 쏠 수 있는 유닛" if group == "guns" else "길을 걷는 적"
        raise RecipeError(f"'{word}': {what} 목록에 없습니다. --list-units 로 고를 수 있는 유닛을 보세요.")

    def _cast(self, chosen):
        """역할마다 유닛을 정하고, 바꾼 만큼 피해와 체력을 맞춘다."""
        self.cast, self.enemies, self.guns = {}, {}, {}
        for role, group in ROLES.items():
            base = self.rules["roles" if group == "guns" else "enemies"][role]
            row = self.find(chosen.get(role) or base["unit"], group, role)
            self.cast[role] = {"id": row["id"], "label": self.theme["labels"].get(role) or row["label"], "row": row}
        self.cast["caster"] = {"id": TEMPLAR, "row": {},
                               "label": self.theme["labels"].get("caster") or self.rules["roles"]["caster"]["unit"]}
        for role in self.rules["enemies"]:             # 사용자가 더한 적 종류
            if role not in self.cast:
                row = self.find(chosen.get(role) or self.rules["enemies"][role]["unit"], "enemies")
                self.cast[role] = {"id": row["id"], "label": self.theme["labels"].get(role) or row["label"], "row": row}
        self._level()

    def _level(self):
        """유닛을 바꿔도 역할이 남게 피해·방어력·체력을 다시 맞춘다. 기본 유닛이면 rules.json 값 그대로다.

        gunner 는 많은 적에게 세고 shield 에게 약해야 하고, cannon 은 shield 를 뚫어야 한다. 피해 종류(폭발형 등)와
        몸 크기가 바뀌면 이것이 뒤집히므로 gunner 피해 → shield 방어력 → cannon 피해 → 적 체력 차례로 푼다.
        """
        r, size, foes = self.rules, {}, {}
        for role, base in r["enemies"].items():
            usual = self.find(base["unit"], "enemies")
            size[role] = [self.stats[str(i)]["size"] for i in (usual["id"], self.cast[role]["id"])]
            foes[role] = {**base, "speed": self.cast[role]["row"]["speed"], "size": size[role][1]}
            foes[role]["slow"] = usual["speed"] / foes[role]["speed"]
        old, new = {}, {}
        for role in ("gunner", "cannon"):
            usual, row = self.find(r["roles"][role]["unit"], "guns"), self.cast[role]["row"]
            old[role] = {**self.weapon(usual["id"]), "range": usual["range"], "damage": r["roles"][role]["damage"]}
            new[role] = {**r["roles"][role], **self.weapon(row["id"]), "range": row["range"]}

        def rate(gun, armor, big):
            """적 하나가 지나가는 동안 주는 피해의 크기. 사거리가 길면 더 오래 쏜다."""
            return max(.5, (gun["damage"] - armor) * SIZE_FACTOR[gun["type"]][big - 1]) / gun["cooldown"] * gun["range"] ** 1.5

        def solve(role, foe, armor):
            """바꾼 유닛이 이 적에게 전과 같은 피해를 주려면 한 방이 얼마여야 하는가."""
            gun, want = new[role], rate(old[role], r["enemies"][foe]["armor"], size[foe][0])
            hit = want * gun["cooldown"] / gun["range"] ** 1.5 / SIZE_FACTOR[gun["type"]][size[foe][1] - 1]
            return max(1, round(hit + armor))
        new["gunner"]["damage"] = solve("gunner", "swarm", foes["swarm"]["armor"])
        if self.cast["gunner"]["row"] is not self.find(r["roles"]["gunner"]["unit"], "guns"):
            foes["shield"]["armor"] = round(foes["shield"]["armor"] * new["gunner"]["damage"] / old["gunner"]["damage"])
        new["cannon"]["damage"] = solve("cannon", "shield", foes["shield"]["armor"])
        for role, e in foes.items():
            gain = [rate(new[g], e["armor"], size[role][1]) / rate(old[g], r["enemies"][role]["armor"], size[role][0])
                    for g in new]
            e["hp"] = max(1, round(e["hp"] * r["hp_rate"] / 100 * e.pop("slow") * sum(gain) / len(gain)))
        self.guns, self.enemies = new, foes

    def parts(self, number):
        """몸과 포탑. 골리앗은 포탑이 무기를 가진다."""
        sub = self.stats[str(number)]["subunit1"]
        return [number] + ([sub] if sub != 228 else [])

    def weapons(self, number):
        return {self.stats[str(i)][k] for i in self.parts(number)
                for k in ("ground_weapon", "air_weapon")} - {130}

    def weapon(self, number):
        s = next(self.stats[str(i)] for i in self.parts(number) if self.stats[str(i)]["ground_weapon"] != 130)
        return {"weapon": s["ground_weapon"], "cooldown": s["ground_cooldown"] / FRAMES, "type": s["ground_dmg_type"]}

    def gun(self, role):
        return self.guns[role]

    def _check(self):
        ids = {}
        for role, c in self.cast.items():
            other = ids.setdefault(c["id"], role)
            if other != role:
                raise RecipeError(f"{c['label']}: 두 역할({other}, {role})에 같은 유닛을 쓸 수 없습니다. "
                                  "체력과 이름은 유닛 종류마다 하나뿐이니 다른 역할의 유닛도 함께 바꿔 주세요.")
        ours = {w: r for r in ("gunner", "cannon") for w in self.weapons(self.cast[r]["id"])}
        for role in self.enemies:
            if self.weapons(self.cast[role]["id"]) & set(ours):
                raise RecipeError(f"{self.cast[role]['label']}: 막는 쪽과 무기가 같아 함께 쓸 수 없습니다.")
        for i, row in enumerate(self.waves, 1):
            if not 1 <= len(row["groups"]) <= len(QUEUES):
                raise RecipeError(f"{i}웨이브: 적 묶음은 1~{len(QUEUES)}개여야 합니다.")
            for kind, count, hp, gap in row["groups"]:
                if kind not in self.enemies:
                    raise RecipeError(f"{i}웨이브: 모르는 적입니다: {kind}")
                if not (1 <= hp <= 100 and count >= 1):
                    raise RecipeError(f"{i}웨이브: 체력은 1~100(%), 마리 수는 1 이상이어야 합니다.")
                if count * gap > row["wait"] and i < len(self.waves):
                    raise RecipeError(f"{i}웨이브: 다음 웨이브 전에 다 나오지 못합니다.")
        if len({hp for w in self.waves for _k, _n, hp, _g in w["groups"]}) > 64:
            raise RecipeError("웨이브의 체력 단계는 64가지까지 쓸 수 있습니다.")
        if len(self.loops) > len(LOOP_VARS) or len(self.rules["shop"]) > len(self.layout["shops"]):
            raise RecipeError("골짜기나 상점이 자리보다 많습니다.")
        if len(self.theme["forces"]) != 2 or len(set(self.theme["forces"])) != 2:
            raise RecipeError("forces 는 서로 다른 이름 두 개여야 합니다.")

    # --- 글 ---

    def words(self):
        out = {role: c["label"] for role, c in self.cast.items()}
        return {**out, "waves": len(self.waves), "loop_cost": self.rules["loop_cost"], "lives_each": self.rules["lives"]}

    def fill(self, text, quotes=False, **more):
        values = {**self.words(), **more}

        def swap(m):
            word = m[1]
            if word in values:
                return str(values[word])
            if word[:-1] in values and word[-1] in PARTICLES:
                base = str(values[word[:-1]])
                return base + particle(base, PARTICLES[word[-1]])
            raise RecipeError(f"모르는 자리표시입니다: ${{{word}}}")
        text = re.sub(r"\$\{([^}]+)\}", swap, text)
        if '"' in text and not quotes:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + text[:30])
        return text

    def line(self, text, **more):
        """트리거에 넣을 글. 줄바꿈은 이스케이프로 적는다."""
        return self.fill(text, **more).replace("\n", "\\r\\n")

    def names(self):
        """맵에 보이는 유닛 이름. 파는 유닛에는 값도 붙인다."""
        out = {name: self.fill(text) for name, text in self.theme["names"].items()}
        for role, c in self.cast.items():
            if role in self.rules["roles"]:
                out[self.name(c["id"])] = self.fill(self.theme["for_sale"], unit=c["label"],
                                                    cost=self.rules["roles"][role]["cost"])
            else:
                out[self.name(c["id"])] = c["label"]
        return out

    # --- 길 ---

    def nodes(self):
        """길의 모퉁이와 갈림목: (이름, 타일 좌표, 로케이션 반쪽 크기). 걷는 차례대로."""
        out = []
        last = len(self.layout["route"]) - 1
        for i, stop in enumerate(self.layout["route"]):
            if isinstance(stop, str):
                lp = self.loops[stop]
                for tag, point in zip("abcd", (lp["cut"][0], *lp["way"], lp["cut"][1])):
                    out.append((f"{stop}.{tag}", tuple(point), NODE))
            else:
                out.append(("spawn" if i == 0 else "exit" if i == last else f"turn{i}", tuple(stop), NODE))
        return out

    def onward(self, name, opened):
        """이 자리에서 다음에 갈 자리. 골짜기 어귀(a)는 닫혀 있으면 건너편 어귀(d)로 곧장 간다."""
        if not hasattr(self, "_after"):
            names = [n for n, _p, _z in self.nodes()]
            self._after = dict(zip(names, names[1:]))
        if name.endswith(".a") and name[:-2] not in opened:
            return name[:-1] + "d"
        return self._after[name]

    def legs(self):
        """자리 사이의 곧은 토막 (앞, 뒤). 닫힌 어귀와 열린 골짜기를 모두 담는다."""
        out = []
        for name, _p, _z in self.nodes():
            if name != "exit":
                for opened in ((), tuple(self.loops)):
                    pair = (name, self.onward(name, opened))
                    if pair not in out:
                        out.append(pair)
        return out

    # --- 자리 ---

    def box(self, points, half, seat):
        """레인 안 점들을 감싸는 로케이션 상자(픽셀). 맵 밖으로 나가면 자른다."""
        spots = [terrain.place(p, seat) for p in points]
        xs, ys = [x for x, _y in spots], [y for _x, y in spots]
        hx, hy = half if isinstance(half, tuple) else (half, half)
        return (max(0, round((min(xs) - hx) * 32)), max(0, round((min(ys) - hy) * 32)),
                min(terrain.WIDTH * 32, round((max(xs) + hx) * 32)), min(terrain.HEIGHT * 32, round((max(ys) + hy) * 32)))

    def shops(self):
        return list(zip(self.rules["shop"], self.layout["shops"]))

    def locations(self):
        """로케이션 이름 → 픽셀 상자. 이름은 '자리 번호 쓰임' 꼴이다."""
        out = {}
        for p in SEATS:
            at = {name: point for name, point, _z in self.nodes()}
            for name, point, zone in self.nodes():
                out[f"{p} {name}"] = self.box([point], zone, p)
            for a, b in self.legs():
                (ax, ay), (bx, by) = at[a], at[b]
                # 모퉁이 상자와 겹치지 않게 양 끝을 줄인다
                trim = NODE + .25
                if ay == by:
                    s = 1 if bx > ax else -1
                    ends, half = [(ax + s * trim, ay), (bx - s * trim, by)], (0, 3)
                else:
                    s = 1 if by > ay else -1
                    ends, half = [(ax, ay + s * trim), (bx, by - s * trim)], (3, 0)
                out[f"{p} {a}>{b}"] = self.box(ends, half, p)
            for i, lp in enumerate(self.layout["loops"], 1):
                out[f"{p} sign{i}"] = self.box([lp["sign"]], (1.5, 1), p)
                x = lp["cut"][0][0] - 6
                out[f"{p} gate{i}"] = self.box([(x, lp["way"][0][1]), (x, lp["way"][1][1])], 1.5, p)
            for i, (_item, spot) in enumerate(self.shops(), 1):
                out[f"{p} shop{i}"] = self.box([spot], (1.5, 1), p)
            out[f"{p} arrive"] = self.box([self.layout["arrive"]], 2, p)
            out[f"{p} home"] = self.box([self.layout["home"]], 2, p)
        for name, (x0, y0, x1, y1) in self.extra.get("locations", {}).items():
            if name in out:
                raise RecipeError(f"이미 쓰는 로케이션 이름입니다: {name}")
            out[name] = tuple(round(v * 32) for v in (x0, y0, x1, y1))
        if len(out) > 254:
            raise RecipeError("로케이션이 254개를 넘었습니다.")
        return out

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인, 무적)."""
        out = []

        def put(unit, point, seat, owner, still=False):
            x, y = terrain.place(point, seat)
            out.append((unit, round(x * 32), round(y * 32), owner, still))
        for p in SEATS:
            hx, hy = self.layout["home"]
            put(214, (hx, hy), p, p)
            put(CIVILIAN, (hx, hy), p, p)
            for x, y in self.layout["revealers"]:
                put(101, (x, y), p, p)
            for item, (x, y) in self.shops():
                put(SHOP_BEACON, (x, y), p, 12, True)
                if item["gives"] in self.cast:
                    put(self.cast[item["gives"]]["id"], (x - 2.5, y), p, 12, True)
            for lp in self.layout["loops"]:
                put(GATE_BEACON, lp["sign"], p, 12, True)
                for _x, y in lp["way"]:
                    put(COCOON, (lp["cut"][0][0] - 6, y), p, 12, True)
        for p in SEATS:
            put(214, (24, 32), p, p + 4)       # 적의 스타팅. 화면을 옮길 일이 없어 자리는 뜻이 없다
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        for row in self.extra.get("units", []):
            unit, x, y, owner = row[:4]
            number = ids.get(unit, unit)
            if not isinstance(number, int):
                raise RecipeError(f"더할 유닛을 모르겠습니다: {unit}")
            out.append((number, round(x * 32), round(y * 32), owner, owner == 12))
        return out

    # --- 트리거 ---

    def presets(self):
        """웨이브마다 다른 체력(%) → 유닛 프리셋 번호(1부터)."""
        levels = sorted({hp for w in self.waves for _k, _n, hp, _g in w["groups"]})
        return {hp: i for i, hp in enumerate(levels, 1)}

    def triggers(self):
        r, out = self.rules, []

        def add(owner, conditions, actions, keep=False):
            owner = owner if owner.startswith('"') else f'"{owner}"'
            rows = list(actions) + (["Preserve Trigger()"] if keep else [])
            if len(conditions) > 16 or len(rows) > 64:
                raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
            out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                       + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

        def show(text, **more):
            return f'Display Text Message(Always Display, "{self.line(text, **more)}")'

        def have(player, var, how, n):
            return f'Deaths("{player}", "{var}", {how}, {n})'

        def put(player, var, how, n):
            return f'Set Deaths("{player}", "{var}", {how}, {n})'
        t, me, count = self.theme, "Current Player", len(self.waves)
        started = "Elapsed Time(At least, 5)"

        # 사람: 시작
        add(HUMANS, ["Always()"], [put(me, HERE_NOW, "Set To", 24)], keep=True)
        for p in SEATS:
            others = [q for q in SEATS if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("Player {q + 4}", Enemy)' for q in SEATS]
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + [f'Center View("{p} home")',
                   f'Set Resources("{me}", Set To, {r["start_minerals"]}, ore)',
                   put(MASTER, LIVES, "Add", r["lives"])]
                + [f'Set Score("Player {q}", Add, {r["lives"]}, Custom)' for q in SEATS]
                + [f'Set Mission Objectives("{self.line(t["objectives"])}")',
                   "Leaderboard Computer Players(disabled)",
                   f'Leader Board Points("{self.line(t["board"])}", Custom)', show(t["start"])])
        # 사람: 끝. 진 웨이브를 알려 준다
        for i in range(count + 1):
            add(HUMANS, [started, have(MASTER, LIVES, "At most", 0), have(MASTER, WAVE, "Exactly", i)],
                [show(t["defeat"], wave=i), "Defeat()"])
        add(HUMANS, [started, have(MASTER, WAVE, "Exactly", count), have(MASTER, LIVES, "At least", 1)]
            + [have(f"Player {q + 4}", CLEAR, "At least", 1) for q in SEATS],
            [show(t["victory"]), "Victory()"])
        # 사람: 잡은 만큼 받는 미네랄. 한 레인의 적은 한 플레이어 것이라 죽음 수가 곧 그 레인에서 잡은 수다
        for p in SEATS:
            for role, e in self.enemies.items():
                kind = self.name(self.cast[role]["id"])
                for n in (8, 4, 2, 1):
                    add(f"Player {p}", [have(f"Player {p + 4}", kind, "At least", n)],
                        [put(f"Player {p + 4}", kind, "Subtract", n),
                         f'Set Resources("{me}", Add, {e["bounty"] * n}, ore)'], keep=True)
        # 사람: 상점과 골짜기
        add(HUMANS, [have(me, BUY_WAIT, "At least", 1)], [put(me, BUY_WAIT, "Subtract", 1)], keep=True)
        worker = self.name(CIVILIAN)
        for p in SEATS:
            for i, (item, _spot) in enumerate(self.shops(), 1):
                on = [f'Bring("{me}", "{worker}", "{p} shop{i}", At least, 1)', have(me, BUY_WAIT, "Exactly", 0)]
                if item["gives"] == "life":
                    cost, gets = item["cost"], [put(MASTER, LIVES, "Add", item.get("amount", 1)),
                                                show(t["life_bought"])]
                    gets += [f'Set Score("Player {q}", Add, {item.get("amount", 1)}, Custom)' for q in SEATS]
                elif item["gives"] in r["roles"]:
                    cost = r["roles"][item["gives"]]["cost"]
                    # 산 유닛을 옮기지 않으면 새 유닛이 설 자리가 없어 돈만 빠질 수 있다
                    add(f"Player {p}", on + [f'Bring("{me}", "Men", "{p} arrive", At least, {CROWD})'],
                        [show(t["crowded"]), put(me, BUY_WAIT, "Set To", cycles(3))], keep=True)
                    kind = self.name(self.cast[item["gives"]]["id"])
                    gets = [f'Create Unit("{me}", "{kind}", {item.get("amount", 1)}, "{p} arrive")']
                else:
                    raise RecipeError(f"상점이 줄 수 없는 것입니다: {item['gives']}")
                # 모자란 쪽을 먼저 본다. 뒤에 두면 사고 난 바로 뒤에 모자란다는 글이 뜬다
                add(f"Player {p}", on + [f'Accumulate("{me}", At most, {cost - 1}, ore)'],
                    [show(t["poor"], cost=cost), put(me, BUY_WAIT, "Set To", cycles(3))], keep=True)
                add(f"Player {p}", on + [f'Accumulate("{me}", At least, {cost}, ore)'],
                    [f'Set Resources("{me}", Subtract, {cost}, ore)', *gets,
                     put(me, BUY_WAIT, "Set To", cycles(r["buy_gap"]))], keep=True)
            for i, lp in enumerate(self.layout["loops"], 1):
                cost = lp.get("cost", r["loop_cost"])
                on = [f'Bring("{me}", "{worker}", "{p} sign{i}", At least, 1)',
                      have(me, LOOP_VARS[i - 1], "Exactly", 0), have(me, BUY_WAIT, "Exactly", 0)]
                add(f"Player {p}", on + [f'Accumulate("{me}", At most, {cost - 1}, ore)'],
                    [show(t["poor"], cost=cost), put(me, BUY_WAIT, "Set To", cycles(3))], keep=True)
                cut = f'{p} {lp["id"]}.a>{lp["id"]}.d'
                add(f"Player {p}", on + [f'Accumulate("{me}", At least, {cost}, ore)'],
                    [f'Set Resources("{me}", Subtract, {cost}, ore)', put(me, LOOP_VARS[i - 1], "Set To", 1),
                     f'Remove Unit At Location("Player 12", "{self.name(GATE_BEACON)}", All, "{p} sign{i}")',
                     f'Move Unit("Player 12", "{self.name(COCOON)}", All, "{p} gate{i}", "{cut}")',
                     f'Minimap Ping("{cut}")', show(t["opened"])])
        # 사람: 안내
        add(HUMANS, ["Elapsed Time(At least, 25)"], [show(t["tip_place"])])
        add(HUMANS, [have(MASTER, WAVE, "At least", 2)], [show(t["tip_road"])])
        met = set()
        for i, row in enumerate(self.waves, 1):
            text = [show(t["wave"] + ("\n" + t["grant"] if i > 1 and r["wave_grant"] else ""), wave=i,
                         grant=r["wave_grant"])] + ([show(t["last"])] if i == count else [])
            for kind, *_rest in row["groups"]:
                if kind not in met and kind in t["news"]:
                    text.append(show(t["news"][kind], enemy=self.cast[kind]["label"], lives=self.enemies[kind]["lives"]))
                met.add(kind)
            add(HUMANS, [have(MASTER, WAVE, "Exactly", i)], text)
        add(HUMANS, [have(MASTER, LEAKED, "At least", 1)], [show(t["leak"])])
        for left in (10, 5):
            add(HUMANS, [started, have(MASTER, LIVES, "At most", left), have(MASTER, LIVES, "At least", 1)],
                [show(t["low"], left=left)])

        # 적: 동맹과 첫 웨이브까지 기다리는 시간
        for p in SEATS:
            add(f"Player {p + 4}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Enemy)' for q in SEATS]
                + [f'Set Alliance Status("Player {q + 4}", Ally)' for q in SEATS if q != p]
                + ([f"Set Countdown Timer(Set To, {scmap.game_ticks(r['first_wait'])})"] if p == 4 else []))
        # 적: 웨이브 시계. 네 레인에 똑같이 보내고 빈 레인은 아래에서 치운다
        for i, row in enumerate(self.waves, 1):
            acts = [put(MASTER, WAVE, "Set To", i), f"Set Countdown Timer(Set To, {scmap.game_ticks(row['wait'])})"]
            for p in SEATS:
                if i > 1 and r["wave_grant"]:
                    acts.append(f'Set Resources("Player {p}", Add, {r["wave_grant"]}, ore)')
                for g, (_kind, n, _hp, _gap) in enumerate(row["groups"]):
                    acts.append(put(f"Player {p + 4}", QUEUES[g], "Set To", n))
            add(MASTER, ["Elapsed Time(At least, 3)", "Countdown Timer(At most, 0)", have(MASTER, WAVE, "Exactly", i - 1)],
                acts)
        # 적: 사람이 없는 레인을 비운다. 도중에 나간 자리도 같다
        for p in SEATS:
            foe = f"Player {p + 4}"
            add(foe, [f'Deaths("Player {p}", "{HERE_NOW}", At least, 1)'],
                [put(f"Player {p}", HERE_NOW, "Subtract", 1)], keep=True)
            add(foe, ["Elapsed Time(At least, 3)", have(f"Player {p}", HERE_NOW, "Exactly", 0)],
                [put(foe, q, "Set To", 0) for q in QUEUES] + [f'Remove Unit("{foe}", "Men")'], keep=True)
        # 적: 한 마리씩 내보낸다. 체력은 프리셋으로 정한다
        slot = self.presets()
        for var in SPAWN_WAIT:
            add(LANES, [have(me, var, "At least", 1)], [put(me, var, "Subtract", 1)], keep=True)
        for i, row in enumerate(self.waves, 1):
            for g, (kind, _n, hp, gap) in enumerate(row["groups"]):
                for p in SEATS:
                    add(f"Player {p + 4}",
                        [have(MASTER, WAVE, "Exactly", i), have(me, QUEUES[g], "At least", 1),
                         have(me, SPAWN_WAIT[g], "Exactly", 0)],
                        [f'Create Unit with Properties("{me}", "{self.name(self.cast[kind]["id"])}", 1, '
                         f'"{p} spawn", {slot[hp]})',
                         put(me, QUEUES[g], "Subtract", 1), put(me, SPAWN_WAIT[g], "Set To", cycles(gap))], keep=True)
        add(LANES, [have(MASTER, WAVE, "Exactly", count), f'Command("{me}", "Men", At most, 0)']
            + [have(me, q, "Exactly", 0) for q in QUEUES], [put(me, CLEAR, "Set To", 1)])
        # 적: 길 걷기. 토막 위에서 멈춘 적을 몇 초마다 다시 걷게 하고, 모퉁이에서는 바로 다음 자리로 보낸다.
        # 모퉁이가 뒤에 있어야 두 로케이션에 걸친 적이 다음 자리로 간다
        add(LANES, [have(me, SWEEP, "At least", 1)], [put(me, SWEEP, "Subtract", 1)], keep=True)
        for p in SEATS:
            foe = f"Player {p + 4}"

            def go(place, to):
                return f'Order("{foe}", "Men", "{p} {place}", "{p} {to}", move)'
            # 매 바퀴 새로 명령하면 걸음이 끊길 수 있어 0.4초마다 한다. 가장 빠른 적도 모퉁이 상자를 지나는 데 1초쯤 걸린다.
            # 토막 명령을 내린 바퀴에는 모퉁이 명령도 꼭 뒤따르게 한다. 안 그러면 모퉁이에 걸친 적이 되돌아간다
            add(foe, [have(foe, TURN, "At least", 1)], [put(foe, TURN, "Subtract", 1)], keep=True)
            add(foe, [have(foe, SWEEP, "Exactly", 0)],
                [go(f"{a}>{b}", b) for a, b in self.legs()]
                + [put(foe, SWEEP, "Set To", cycles(4)), put(foe, TURN, "Set To", 0)], keep=True)
            ready = have(foe, TURN, "Exactly", 0)
            add(foe, [ready], [go(name, self.onward(name, ())) for name, _p, _z in self.nodes()
                               if name != "exit" and not name.endswith(".a")], keep=True)
            for i, lp in enumerate(self.layout["loops"], 1):
                gate = lp["id"] + ".a"
                for n, opened in ((0, ()), (1, (lp["id"],))):
                    add(foe, [ready, have(f"Player {p}", LOOP_VARS[i - 1], "Exactly", n)],
                        [go(gate, self.onward(gate, opened))], keep=True)
            add(foe, [ready], [put(foe, TURN, "Set To", cycles(.4))], keep=True)
            # 출구에 닿은 적은 라이프를 깎고 사라진다
            for role, e in self.enemies.items():
                kind = self.name(self.cast[role]["id"])
                add(foe, [f'Bring("{foe}", "{kind}", "{p} exit", At least, 1)'],
                    [f'Remove Unit At Location("{foe}", "{kind}", 1, "{p} exit")',
                     put(MASTER, LIVES, "Subtract", e["lives"]), put(MASTER, LEAKED, "Set To", 1)]
                    + [f'Set Score("Player {q}", Subtract, {e["lives"]}, Custom)' for q in SEATS], keep=True)
        if self.extra_triggers.strip():
            out.append(self.fill(self.extra_triggers, quotes=True).strip().strip("/-").strip())
        out += scmap.hyper_triggers(MASTER)
        return scmap.TRIGGER_SEP.join(out)

    def briefing(self):
        return scmap.briefing_text([self.line(x) for x in self.theme["briefing"]], self.line(self.theme["objectives"]),
                                   6500, [(self.name(self.cast["gunner"]["id"]), 0)])

    # --- 표 ---

    def definitions(self):
        """유닛 번호 → 능력치와 무기 값."""
        out = {}
        for role in ("gunner", "cannon"):
            number, g = self.cast[role]["id"], self.guns[role]
            for i in self.parts(number):
                out[i] = {"hp": 300, "armor": 0, "minerals": g["cost"], "weapons": {w: g["damage"] for w in self.weapons(number)}}
        storm = self.rules["roles"]["caster"]
        out[TEMPLAR] = {"hp": 300, "armor": 0, "minerals": storm["cost"], "weapons": {STORM_WEAPON: storm["damage"]}}
        for role, e in self.enemies.items():
            number = self.cast[role]["id"]
            for i in self.parts(number):       # 적은 싸우지 않고 걷기만 한다. 피해는 1로 둔다
                out[i] = {"hp": e["hp"], "armor": e["armor"], "minerals": 0, "weapons": {w: 1 for w in self.weapons(number)}}
        out[CIVILIAN] = {"hp": 300, "armor": 0, "minerals": 0, "weapons": {}}
        return out

    def start_upgrades(self):
        return {self.cast[r]["row"]["start_upgrade"] for r in ("gunner", "cannon") if "start_upgrade" in self.cast[r]["row"]}


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 프리셋을 채우고 쓰지 않는 버튼을 모두 막는다. 나머지 섹션은 건드리지 않는다."""
    table = dict((name, body) for name, body in sections)
    unix = table["UNIx"]
    for number, d in plan.definitions().items():
        unix[number] = 0
        struct.pack_into("<I", unix, 228 + number * 4, d["hp"] * 256)
        struct.pack_into("<H", unix, 228 * 5 + number * 2, 0)
        unix[228 * 7 + number] = d["armor"]
        struct.pack_into("<H", unix, 228 * 8 + number * 2, round(FRAMES))
        struct.pack_into("<H", unix, 228 * 10 + number * 2, d["minerals"])
        struct.pack_into("<H", unix, 228 * 12 + number * 2, 0)
        for gun, damage in d["weapons"].items():
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, damage)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, 0)
    # 생산·업그레이드·기술은 모두 막고, 시작할 때 올려 둘 사거리 업그레이드와 스톰만 켠다
    puni, pupx, ptex, tecx = table["PUNI"], table["PUPx"], table["PTEx"], table["TECx"]
    puni[228 * 12:228 * 13] = bytes(228)
    puni[228 * 13:] = b"\1" * (228 * 12)
    ready = plan.start_upgrades()
    for i in range(61):
        pupx[61 * 24 + i] = pupx[61 * 25 + i] = int(i in ready)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    casts = "caster" in {item["gives"] for item in plan.rules["shop"]}
    for i in range(44):
        ptex[44 * 24 + i] = ptex[44 * 25 + i] = int(i == STORM and casts)
    ptex[44 * 26:] = b"\1" * (44 * 12)
    tecx[STORM] = 0
    struct.pack_into("<H", tecx, 44 + 44 * 6 + STORM * 2, plan.rules["roles"]["caster"]["energy"])
    # 프리셋: 체력(%)만 정한다
    for hp, slot in plan.presets().items():
        struct.pack_into("<HHBBBBIHHI", table["UPRP"], (slot - 1) * 20, 0, 2, 0, hp, 100, 100, 0, 0, 0, 0)
        table["UPUS"][slot - 1] = 1
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * still,
                    3 if unit in (101, 214) else 7, owner - 1, 100, 100, 100, 0, 0, 0, 16 * still, 0)
        for n, (unit, x, y, owner, still) in enumerate(plan.units()))


# --- 지형 ---

def dress(cli, plan, seed=4, want=110):
    """아무도 못 가는 바위섬과 가장자리에 나무와 바위를 놓는다. 길과 유닛이 서는 언덕은 비워 둔다."""
    rng = random.Random(seed)
    kinds = scmap.group_terrain_name(terrain.TILESET)
    grid = cli.tiles(0, 0, terrain.WIDTH, terrain.HEIGHT)
    pool = {}
    for d in cli.doodad_catalogue():
        if d["kind"].startswith("High") and d["w"] * d["h"] <= 16:
            pool.setdefault(d["kind"], []).append(d)
    keep = set()
    for seat in SEATS:
        for x, y in plan.layout["hill"]:
            if 3 <= y or x > 14:
                a, b = terrain.place((x + .5, y + .5), seat)
                keep.add((int(a), int(b)))
    used, rows = set(keep), []
    for _ in range(want * 60):
        if len(rows) >= want:
            break
        x, y = rng.randrange(0, terrain.WIDTH - 4), rng.randrange(0, terrain.HEIGHT - 4)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool:
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & used or any(b >= terrain.HEIGHT or a >= terrain.WIDTH or kinds.get(grid[b][a] >> 4) != kind
                               for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= cells
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{terrain.WIDTH} {terrain.HEIGHT}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None
    return len(rows)


def flood(grid, start, width=1):
    """미니타일 격자에서 몸 반지름 width 만큼 비어 있는 곳만 밟고 갈 수 있는 자리."""
    high, wide = len(grid), len(grid[0])
    free = {}

    def ok(x, y):
        if (x, y) not in free:
            free[x, y] = (width <= x < wide - width and width <= y < high - width
                          and all(grid[b][a] for a in range(x - width, x + width + 1)
                                  for b in range(y - width, y + width + 1)))
        return free[x, y]
    seen, todo = {start}, deque([start])
    if not ok(*start):
        return set()
    while todo:
        x, y = todo.popleft()
        for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if near not in seen and ok(*near):
                seen.add(near)
                todo.append(near)
    return seen


def survey(cli, plan):
    """길과 언덕을 실제 타일로 잰다. 자리마다 (언덕 칸, 걱정거리)를 돌려준다."""
    grid = scmap.walk_grid(cli, terrain.TILESET, 0, 0, terrain.WIDTH, terrain.HEIGHT)
    hills, faults = {}, []

    def mini(point, seat):
        x, y = terrain.place(point, seat)
        return (int(x * 4) - (seat in (2, 4)), int(y * 4))
    def near(at, reached):
        """자리에서 1타일 안에 닿으면 된다. 갈림목 로케이션은 5x5타일이라 몸이 걸친다."""
        return any((at[0] + i, at[1] + j) in reached for i in range(-4, 5) for j in range(-4, 5))
    for seat in SEATS:
        road = flood(grid, mini(plan.nodes()[0][1], seat), BIG)
        hill = flood(grid, mini(plan.layout["home"], seat))
        anyone = flood(grid, mini(plan.nodes()[0][1], seat), 0)
        climb = flood(grid, mini(plan.layout["home"], seat), 0)
        if anyone & climb:
            faults.append(f"{seat}번 자리: 길과 언덕이 걸어서 이어집니다")
        faults += [f"{seat}번 자리: 큰 적이 {name} 에 닿지 못합니다" for name, point, _z in plan.nodes()
                   if not near(mini(point, seat), road)]
        for what, points in (("상점", [s for _i, s in plan.shops()]), ("골짜기 비콘", [lp["sign"] for lp in plan.layout["loops"]]),
                             ("도착 자리", [plan.layout["arrive"]])):
            faults += [f"{seat}번 자리: {what} {point} 에 걸어갈 수 없습니다" for point in points if mini(point, seat) not in hill]
        spots = {(x // 4, y // 4) for x, y in hill}
        hills[seat] = {(terrain.WIDTH - 1 - x if seat in (2, 4) else x, y - terrain.LANE[1] * (seat > 2)) for x, y in spots}
    for a in SEATS:
        road = flood(grid, mini(plan.nodes()[0][1], a), 0)
        faults += [f"{a}번 길과 {b}번 길이 이어집니다" for b in SEATS if b > a and mini(plan.nodes()[0][1], b) in road]
        hill = flood(grid, mini(plan.layout["home"], a), 0)
        faults += [f"{a}번 언덕과 {b}번 언덕이 이어집니다" for b in SEATS if b > a and mini(plan.layout["home"], b) in hill]
    return hills, faults


# --- 만들기 ---

def build(plan, out):
    """맵을 만들고 자리마다 유닛이 설 수 있는 언덕 칸을 돌려준다."""
    work = os.path.abspath(out) + f".making{os.getpid()}.scx"
    chk = work + ".chk"
    try:
        cli = scmap.new_map(work, terrain.WIDTH, terrain.HEIGHT, terrain.TILESET, "High Snow",
                            melee=False, install=install())
        terrain.draw(cli, plan.layout)
        scmap.scatter_tile_variants(cli, terrain.TILESET, random.Random(5), .5)
        dress(cli, plan)
        hills, faults = survey(cli, plan)
        if faults:
            raise RecipeError("지형이 맞지 않습니다: " + "; ".join(faults[:6]))
        cli.set_map_name(plan.fill(plan.theme["title"]), plan.fill(plan.theme["description"]))
        scmap.setup_usemap_players(cli, len(SEATS), [5, 6, 7, 8], "terran", "zerg")
        for number, name in enumerate(plan.theme["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", plan.fill(name), "--random-allies", "off")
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
        return hills
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    for role in ROLES:
        p.add_argument("--" + role, help=f"{role} 역할의 유닛")
    p.add_argument("--theme", help="바꿀 글만 적은 JSON")
    p.add_argument("--rules", help="바꿀 수치만 적은 JSON (waves, shop 은 목록 전체)")
    p.add_argument("--extra", help="더할 로케이션과 유닛을 적은 JSON")
    p.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    p.add_argument("--list-units", action="store_true", help="역할마다 고를 수 있는 유닛을 보여 준다")
    args = p.parse_args()
    stats = unit_table()
    if args.list_units:
        for group, rows in load("units.json").items():
            if group in ("guns", "enemies"):
                print("막는 유닛 (gunner, cannon)" if group == "guns" else "적 (swarm, walker, shield, boss)")
                for row in rows:
                    print("", row["id"], row["label"], stats[str(row["id"])]["name"], sep="\t")
        return
    if not args.out or not args.out.lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    more = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            more = f.read()
    plan = Plan(stats, {r: getattr(args, r) for r in ROLES}, args.theme, args.rules, args.extra, more)
    build(plan, args.out)
    minutes = (plan.rules["first_wait"] + sum(w["wait"] for w in plan.waves)) / 60
    print(f"웨이브 {len(plan.waves)}번, 약 {minutes:.0f}분 → {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
