"""고리 길을 도는 떼가 쌓이기 전에, 저마다 기지를 지어 잡는 협동 맵을 설계 파일로 만든다.

    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check              # 맵 없이 셈과 난이도만 잰다
    python3 recipe.py --design 설계.json --tune 새설계.json    # 적의 체력을 난이도에 맞춰 새 설계로 적는다

무엇을 정하는지는 NOTES.md 에 있다. SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다.
"""
import argparse
import contextlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, *[os.pardir] * 2, "scripts")]
import scmap     # noqa: E402
import kit       # noqa: E402
import land      # noqa: E402

FOE, QUEEN = "Player 8", "Player 7"
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다. 모두 Player 8 칸이다. 빈자리와 나간 사람 칸의 Set Deaths 는 게임이 무시한다
SEATS = ["Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon", "Flag"]     # Player 8: 자리마다 하나. 사람이 있으면 1 이상
HEADS = "Nuclear Missile"        # Player 8: 지금 있는 사람 수
FIRST = "Scanner Sweep"          # Player 8: 시작할 때 있던 사람 수
STAGE = "Dark Swarm"             # Player 8: 지금 단계(0 부터)
END = "Disruption Web"           # Player 8: 1 승리, 2 패배
ALARM = "Terran Marker"          # Player 8: 이번에 알릴 경고 번호
REST = "Terran Civilian"         # Player 8: 다음 경고까지 쉬는 바퀴 수
BEATS = ["Khaydarin Crystal", "Uraj Crystal", "Khalis Crystal", "Psi Emitter", "Data Disc"]    # Player 8: 산란 박자
VARIABLES = {*SEATS, HEADS, FIRST, STAGE, END, ALARM, REST, *BEATS}
GUARD = kit.CAP - 90             # 맵의 유닛이 이만큼 차면 산란을 멈춘다
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로"), "와": ("과", "와")}
PARTICLES.update({pair[0]: pair for pair in list(PARTICLES.values()) if len(pair[0]) == 1})      # ${이름이} 로 적어도 된다

NEED = object()
RANGES = {      # 숫자 칸: 가장 작은 값, 가장 큰 값, 빼면 쓰는 값(NEED 면 꼭 적는다)
    "clock": (60, 400, NEED), "start.ore": (0, 5000, NEED), "start.gas": (0, 5000, 0),
    "queen.from": (0, 31, 0), "foe.hp": (1, 9999, NEED), "foe.armor": (0, 100, 0), "lay.count": (1, 20, NEED), "lay.every": (1, 30, NEED),
    "arm.minerals": (0, 5000, NEED), "arm.gas": (0, 5000, NEED), "purse.kills": (5, 5000, NEED), "purse.warn": (3, 40, 10),
    "works.price": (.1, 2, NEED), "works.seconds": (1, 20, NEED), "works.unit_seconds": (1, 20, NEED), "works.worker": (10, 200, NEED), "works.supply": (0, 200, NEED), "works.hatchery": (40, 400, NEED),
    "upgrades.levels": (0, 3, NEED), "upgrades.ore": (0, 2000, NEED), "upgrades.gas": (0, 2000, NEED), "upgrades.more": (0, 2000, NEED), "upgrades.seconds": (1, 60, NEED),
    "mines.patches": (8, 20, NEED), "mines.gas": (1, 2, NEED), "mines.ore": (5000, 60000, 50000), "road.width": (6, 10, NEED), "dress": (0, 200, 60),
}
KEYS = {
    "": {"concept", "worries", "land", "queen", "foes", "stages", "clock", "goal", "limit", "purse", "start", "arms", "works", "upgrades", "text"},
    "land": {"size", "tileset", "seed", "road", "bases", "mines", "features", "dress"}, "land.road": {"ground", "width", "corners"},
    "land.mines": {"patches", "gas", "shape", "ore"}, "queen": {"unit", "label", "from", "crush"}, "works": {"price", "seconds", "unit_seconds", "worker", "supply", "hatchery"},
    "upgrades": {"levels", "ore", "gas", "more", "seconds"}, "start": {"ore", "gas"},
    "text": {"title", "description", "forces", "briefing", "objectives", "start", "rule", "tips", "alarms", "progress", "victory", "defeat", "board"},
}
OPTIONAL = {"purse", "seed", "dress", "ore", "gas", "from", "tips", "label"}


class RecipeError(Exception):
    pass


def once(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise RecipeError(f"설계에 '{key}' 를 두 번 적었습니다. 유닛 능력치는 종류마다 하나뿐이라 마지막 값만 남습니다. 하나만 적으세요.")
        out[key] = value
    return out


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=once)
    except json.JSONDecodeError as e:
        raise RecipeError(f"{os.path.basename(path)} 의 {e.lineno}번째 줄 {e.colno}번째 글자 근처 문법이 틀렸습니다.") from None


def install():
    if not os.environ.get("SC_INSTALL"):
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return os.environ["SC_INSTALL"]


def unit_table():
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


class Plan:
    """설계 하나. 어긋난 칸은 한꺼번에 모아 알린다."""

    def __init__(self, stats, design, extra=()):
        self.stats, self.ids = stats, {s["name"]: int(i) for i, s in stats.items()}
        self.design = d = json.loads(json.dumps(design))
        self.extra, self.bad, self._arms = list(extra), [], {}
        d.pop("_설명", None)
        self.shape()
        self.stop()
        self.stages, self.people = d["stages"], len(d["land"]["bases"])
        self.land = land.Land(d["land"])
        self.ring, self.road_width = self.land.ring, self.land.ring.width
        self.lap, self.mines = self.ring.lap, (d["land"]["mines"]["patches"], d["land"]["mines"]["gas"])
        self.queen_step = kit.QUEENS[d["queen"]["unit"]] * 31 / 32
        self.posts = [self.ring.nearest(b)[1] for b, _s in self.land.bases]
        self.rules()
        self.stop()
        self.foes = {}
        import balance
        self.foes = {n: balance.Foe(self, n) for n in d["foes"]}

    def stop(self):
        if self.bad:
            raise RecipeError("설계를 고쳐야 합니다.\n- " + "\n- ".join(dict.fromkeys(self.bad)))

    def stat(self, name):
        return self.stats[str(self.ids[name])]

    def arm(self, race, name):
        import balance
        if (race, name) not in self._arms:
            self._arms[race, name] = balance.Arm(self, race, name)
        return self._arms[race, name]

    # --- 꼴 ---

    def number(self, where, row, key, kind):
        low, high, default = RANGES[kind]
        value = row.get(key, default)
        if value is NEED:
            self.bad.append(f"{where}.{key}: 빠졌습니다({low}~{high})")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            self.bad.append(f"{where}.{key}: {low}~{high} 사이의 수를 적습니다. 지금 {value}")
        elif kind not in ("works.price", "road.width") and value != int(value):
            self.bad.append(f"{where}.{key}: 정수로 적습니다. 지금 {value}")
        else:
            row[key] = value

    def fields(self, where, row):
        if not isinstance(row, dict):
            self.bad.append(f"{where or '설계'}: 중괄호로 묶은 칸들이어야 합니다")
            return False
        want, name = KEYS[where], where or "설계"
        lack, odd = want - set(row) - OPTIONAL, set(row) - want
        self.bad += [f"{name}: '{k}' 칸이 빠졌습니다" for k in sorted(lack)] + [f"{name}: '{k}' 는 모르는 칸입니다" for k in sorted(odd)]
        return not lack

    def pairs(self, where, value):
        if not (isinstance(value, list) and len(value) == 2 and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
                and 1 <= value[0] <= 5000 and 0 <= value[1] <= 1000):
            self.bad.append(f"{where}: [한 대 피해, 업그레이드마다 느는 피해] 두 정수를 적습니다")

    def shape(self):
        d, bad = self.design, self.bad
        if not self.fields("", d):
            return
        ok = [self.fields(k, d[k]) for k in ("land", "queen", "works", "upgrades", "start", "text")]
        if not all(ok):
            return
        g = d["land"]
        if not (self.fields("land.road", g["road"]) and self.fields("land.mines", g["mines"])):
            return
        if not isinstance(d["concept"], str) or not 2 <= len(d["worries"]) <= 4:
            bad.append("concept 는 한 문장, worries 는 플레이어가 계속 할 고민 2~4개입니다")
        # 땅
        if g["tileset"] not in kit.GROUNDS:
            bad.append("land.tileset: " + ", ".join(kit.GROUNDS) + " 가운데 하나입니다")
        elif g["road"]["ground"] not in kit.GROUNDS[g["tileset"]][2]:
            bad.append("land.road.ground: 이 타일셋에서는 " + ", ".join(kit.GROUNDS[g["tileset"]][2]) + " 가운데 하나입니다(걷지만 건물은 못 짓는 땅)")
        if len(g["size"]) != 2 or any(n not in land.SIZES for n in g["size"]):
            bad.append(f"land.size: {land.SIZES} 가운데 두 수입니다")
        self.number("land.road", g["road"], "width", "road.width")
        self.number("land", g, "dress", "dress")
        for k in ("patches", "gas", "ore"):
            self.number("land.mines", g["mines"], k, "mines." + k)
        if g["mines"]["shape"] not in land.SHAPES:
            bad.append("land.mines.shape: " + ", ".join(land.SHAPES) + " 가운데 하나입니다")
        point = lambda p: isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)
        if not all(map(point, g["road"]["corners"])):
            bad.append("land.road.corners: [x, y] 의 목록입니다")
        if not 1 <= len(g["bases"]) <= 4 or any(set(b) != {"at", "open"} or not point(b["at"]) or b["open"] not in land.SIDES for b in g["bases"]):
            bad.append("land.bases: 자리마다 {at: [x, y], open: 길이 있는 쪽(아래 위 왼쪽 오른쪽)} 을 1~4개 적습니다")
        for f in g["features"]:
            if set(f) != {"kind", "line", "width"} or f["kind"] not in land.KINDS or not all(map(point, f["line"])):
                bad.append("land.features: {kind: 못|언덕|풀밭, line: 꺾은선의 점들, width: 너비} 입니다")
        if bad:
            return
        # 산란하는 것과 적
        q, people = d["queen"], len(g["bases"])
        if q["unit"] not in kit.QUEENS:
            bad.append("queen.unit: " + ", ".join(kit.QUEENS) + " 가운데 하나입니다")
        self.number("queen", q, "from", "queen.from")
        if not (point(q["crush"]) and all(3 <= v <= 12 for v in q["crush"])):
            bad.append("queen.crush: 밟아 부수는 칸의 [가로, 세로] 타일(3~12)입니다")
        for name, f in d["foes"].items():
            if name not in kit.FOES:
                bad.append(f"foes: {name} 은 적으로 못 씁니다. NOTES.md 의 '적' 표에서 고르세요")
                continue
            if set(f) - {"label", "hp", "armor"} or not f.get("label"):
                bad.append(f"foes.{name}: label, hp, armor(빼면 0) 를 적습니다")
            self.number(f"foes.{name}", f, "hp", "foe.hp")
            self.number(f"foes.{name}", f, "armor", "foe.armor")
        used = set()
        for i, s in enumerate(d["stages"]):
            if set(s) - {"from", "lay", "say"} or not s.get("lay") or not s.get("say") or len(s["lay"]) > len(BEATS):
                bad.append(f"stages[{i}]: from(둘째 단계 뒤부터), lay(1~{len(BEATS)}개), say 를 적습니다")
                continue
            for lay in s["lay"]:
                if set(lay) != {"unit", "count", "every"} or lay["unit"] not in d["foes"]:
                    bad.append(f"stages[{i}].lay: {{unit: foes 에 적은 이름, count: 한 사람 몫, every: 몇 바퀴마다}} 입니다")
                    continue
                used.add(lay["unit"])
                self.number(f"stages[{i}].lay", lay, "count", "lay.count")
                self.number(f"stages[{i}].lay", lay, "every", "lay.every")
        bad += [f"foes.{n}: 어느 단계에서도 안 나옵니다" for n in d["foes"] if n not in used]
        # 우리 편
        if set(d["arms"]) != set(kit.RACES):
            bad.append("arms: terran, zerg, protoss 를 모두 적습니다. 종족은 대기실에서 저마다 고릅니다")
            return
        for race, rows in d["arms"].items():
            if not 3 <= len(rows) <= 8:
                bad.append(f"arms.{race}: 싸우는 유닛을 3~8가지 적습니다")
            for name, a in rows.items():
                where = f"arms.{race}.{name}"
                if kit.ARMS.get(name, {}).get("race") != race:
                    bad.append(f"{where}: {kit.RACE_KO[race]} 유닛 표에 없습니다")
                    continue
                if set(a) - {"minerals", "gas", "damage", "air", "siege", "name"}:
                    bad.append(f"{where}: 모르는 칸 {sorted(set(a) - {'minerals', 'gas', 'damage', 'air', 'siege', 'name'})}")
                self.number(where, a, "minerals", "arm.minerals")
                self.number(where, a, "gas", "arm.gas")
                for k in ("damage", "air", "siege"):
                    if k in a:
                        self.pairs(f"{where}.{k}", a[k])
                if "damage" not in a:
                    bad.append(f"{where}: damage 가 빠졌습니다")
                if ("siege" in a) != ("Tank" in name):
                    bad.append(f"{where}: siege 는 시즈 탱크에만, 꼭 적습니다")
                if "air" in a and self.guns(name)[0] == self.guns(name)[1]:
                    bad.append(f"{where}: 땅과 하늘을 같은 무기로 때려 air 를 따로 못 줍니다")
                base = kit.ARMS[name].get("base")
                if base and base not in rows:
                    bad.append(f"{where}: {base} 에서 바뀌는 유닛이라 그것도 적어야 합니다")
        for k in KEYS["works"]:
            self.number("works", d["works"], k, "works." + k)
        for k in KEYS["upgrades"]:
            self.number("upgrades", d["upgrades"], k, "upgrades." + k)
        for k in ("ore", "gas"):
            self.number("start", d["start"], k, "start." + k)
        self.number("설계", d, "clock", "clock")
        for k in ("goal", "limit"):
            if not (isinstance(d[k], list) and len(d[k]) == people and all(isinstance(n, int) and n > 0 for n in d[k]) and d[k] == sorted(d[k])):
                bad.append(f"{k}: 1명일 때부터 {people}명일 때까지 차례로, 줄지 않는 정수 {people}개를 적습니다")
        for i, r in enumerate(d.setdefault("purse", [])):
            if set(r) - {"kills", "ore", "gas", "warn", "say", "warning"} or not r.get("say") or not (r.get("ore") or r.get("gas")):
                bad.append(f"purse[{i}]: kills, ore·gas(빼앗으면 음수), say, 빼앗을 때는 warning 과 warn(몇 마리 앞서 알릴지) 을 적습니다")
                continue
            self.number(f"purse[{i}]", r, "kills", "purse.kills")
            self.number(f"purse[{i}]", r, "warn", "purse.warn")
            if min(r.get("ore", 0), r.get("gas", 0)) < 0 and not r.get("warning"):
                bad.append(f"purse[{i}]: 돈을 빼앗기 전에 알리는 warning 이 없습니다. 모르고 당하면 억울하기만 합니다")
        t = d["text"]
        t.setdefault("tips", [])
        if len(t["forces"]) != 3 or not 2 <= len(t["alarms"]) <= 4 or any(set(a) != {"at", "say"} for a in t["alarms"]):
            bad.append("text.forces 는 이름 셋(사람, 떼, 산란하는 것), alarms 는 {at: 한도의 몫(0~1), say} 2~4개입니다")

    # --- 놀이가 되는가 ---

    def guns(self, name):
        """(땅 무기, 하늘 무기)가 달린 유닛 번호와 무기 번호."""
        a = kit.ARMS.get(name, {})
        i = a.get("gun", self.ids[name])
        s = self.stats[str(i)]
        if s["subunit1"] != 228:
            s = self.stats[str(s["subunit1"])]
        return s["ground_weapon"], s["air_weapon"]

    def rate(self, stage, air=None):
        """한 사람 몫으로 1초에 나오는 (마리, 체력)."""
        n = hp = 0
        for lay in stage["lay"]:
            if air is None or self.stat(lay["unit"])["flyer"] == air:
                each = lay["count"] / (lay["every"] * kit.CYCLE)
                n, hp = n + each, hp + each * self.design["foes"][lay["unit"]]["hp"]
        return n, hp

    def need(self, stage):
        """지금과 다음 단계에서 나올 땅·하늘 적의 체력. 사람은 다음 단계를 미리 알린 글을 보고 대비한다."""
        rows = self.stages[stage:stage + 2]
        return tuple(sum(self.rate(s, air)[1] for s in rows) for air in (False, True))

    def crowd(self):
        """한 사람이 가장 많이 둘 수 있는 유닛 수(종족마다). 인구 200 과 안에 든 유닛, 건물까지 센다."""
        out = {}
        for race, rows in self.design["arms"].items():
            most = max(200 * (1 + kit.ARMS[n].get("kids", 0)) / (self.stat(n)["supply"] / 2) for n in rows if not kit.ARMS[n].get("still"))
            still = kit.STILLS * any(kit.ARMS[n].get("still") for n in rows)
            out[race] = round(max(200, most) + 25 + kit.HOUSES + still + (36 if race == "zerg" else 0))
        return out

    def rules(self):
        d, bad, people = self.design, self.bad, self.people
        bad += self.ring.faults(self.land.width, self.land.height)
        if bad:
            return
        corners = len(self.ring.corners)
        if d["queen"]["from"] >= corners:
            bad.append(f"queen.from: 꺾이는 점은 0~{corners - 1} 입니다")
        # 산란하는 것이 지나간 자리에 빈틈이 없고, 길을 거의 다 덮는다
        if min(d["queen"]["crush"]) < self.queen_step:
            bad.append(f"queen.crush: 한 바퀴마다 {self.queen_step:.1f}타일씩 가므로 그보다 작으면 건너뛰는 자리가 생깁니다. 두 수 모두 {self.queen_step:.1f} 넘게 적으세요")
        if min(d["queen"]["crush"]) < self.road_width - 3 or max(d["queen"]["crush"]) > self.road_width + 1:
            bad.append(f"queen.crush: 길 폭이 {self.road_width}타일이니 {self.road_width - 3}~{self.road_width + 1} 로 적습니다. 좁으면 길에 서 있어도 안 죽고, 넓으면 길가의 유닛까지 죽습니다")
        round_trip = self.lap / self.queen_step * kit.CYCLE
        if not 45 <= round_trip <= 170:
            bad.append(f"{d['queen']['label']} 이 한 바퀴 도는 데 {round_trip:.0f}초입니다. 45~170초가 되게 길이나 queen.unit 을 바꾸세요")
        for n in d["foes"]:
            if abs(kit.FOES[n] - kit.QUEENS[d["queen"]["unit"]]) < .4:
                bad.append(f"foes.{n}: {d['queen']['label']} 과 빠르기가 거의 같아({kit.FOES[n]}, {kit.QUEENS[d['queen']['unit']]}) 늘 붙어 다닙니다. "
                           "길 위에 서는 유닛은 때릴 틈이 없습니다. 빠르기가 0.4 넘게 다른 유닛으로 바꾸세요")
        # 떼는 뽑을 수 있는 유닛과 달라야 한다. 능력치와 이름이 종류마다 하나뿐이다
        ours = {n for rows in d["arms"].values() for n in rows} | set(kit.WORKER.values()) | set(kit.SUPPLY.values())
        ours |= {kit.ARMS[n][k] for n in list(ours) if n in kit.ARMS for k in ("from_two",) if k in kit.ARMS[n]}
        for n in list(d["foes"]) + [d["queen"]["unit"]]:
            if n in ours:
                bad.append(f"{n}: 플레이어가 뽑는 유닛이기도 합니다. 능력치와 이름은 종류마다 하나뿐이니 다른 유닛을 고르세요")
        if d["queen"]["unit"] in d["foes"]:
            bad.append("queen.unit 과 foes 가 같은 유닛입니다")
        # 단계
        starts = [s.get("from", 0) for s in self.stages]
        if not 4 <= len(self.stages) <= 9:
            bad.append("stages 는 4~9단계입니다. 첫 단계는 시계가 있는 동안, 둘째는 시계가 끝난 직후입니다")
        elif starts[1] != 0 and "from" in d["stages"][1]:
            bad.append("stages[1].from: 둘째 단계는 시계가 끝나면 시작하므로 적지 않습니다")
        elif any(not .02 <= b - a for a, b in zip(starts[1:], starts[2:])) or starts[-1] > .9:
            bad.append("stages[].from: 셋째 단계부터 목표 킬의 몫(0~0.9)을 커지는 차례로 적습니다")
        if bad:
            return
        rates = [self.rate(s) for s in self.stages]
        if rates[1][0] < rates[0][0] * 1.5:
            bad.append(f"stages[1]: 시계가 끝나면 확 늘어야 합니다. 1초에 {rates[0][0]:.2f} → {rates[1][0]:.2f}마리인데 1.5배 넘게 늘리세요")
        if rates[-1][1] < rates[1][1] * 2:
            bad.append(f"stages: 끝 단계가 순합니다. 1초에 나오는 체력이 둘째 단계 {rates[1][1]:.0f}, 끝 단계 {rates[-1][1]:.0f} 입니다. 두 배 넘게 올리세요")
        for i, (a, b) in enumerate(zip(rates[1:], rates[2:]), 2):
            if b[1] < a[1] * .75:
                bad.append(f"stages[{i}]: 앞 단계보다 많이 순합니다({a[1]:.0f} → {b[1]:.0f}). 세기는 hp × count ÷ every 를 더한 것입니다. 0.8배 아래로 내리지 마세요")
        air = [self.rate(s, True)[1] / r[1] for s, r in zip(self.stages, rates)]
        if not any(x >= .25 for x in air[2:]):
            bad.append("stages: 나는 적이 4분의 1을 넘는 단계가 셋째부터 하나는 있어야 합니다. 없으면 땅만 때리는 유닛 하나로 끝까지 갑니다")
        if any(x > .7 for x in air):
            bad.append("stages: 나는 적이 7할을 넘는 단계가 있습니다. 땅을 때리는 유닛이 놀게 됩니다")
        if air[0] or air[1]:
            bad.append("stages[0], stages[1]: 처음 두 단계에는 나는 적을 넣지 않습니다. 대공을 갖추기 전입니다")
        if len({tuple(sorted(x["unit"] for x in s["lay"])) for s in self.stages}) < 3 or len(d["foes"]) < 4:
            bad.append("foes 는 4가지 넘게, 단계마다 섞이는 종류를 3번 넘게 바꾸세요. 같은 것만 나오면 부대를 바꿀 일이 없습니다")
        # 떼로 보이면서 한도 안
        for n in range(people):
            if d["limit"][n] < 120 + 30 * n:
                bad.append(f"limit[{n}]: {d['limit'][n]}마리는 떼로 안 보입니다. {120 + 30 * n} 넘게 적으세요")
            if d["goal"][n] < 3 * d["limit"][n]:
                bad.append(f"goal[{n}]: 한도의 3배는 돼야 쌓이고 줄어드는 고비가 여러 번 옵니다({3 * d['limit'][n]} 넘게)")
        big = max(self.crowd().values())
        burst = max(sum(x["count"] for x in s["lay"]) for s in self.stages) * people
        fixed = people * sum(self.mines) + 1 + kit.SLACK
        for n in range(1, people + 1):
            total = d["limit"][n - 1] + big * n + burst + fixed
            if total > kit.CAP:
                bad.append(f"limit[{n - 1}]: {n}명이 부대를 다 채우면 맵의 유닛이 {total}개가 되어 게임 한도 {kit.CAP}을 넘습니다. "
                           f"{d['limit'][n - 1] - (total - kit.CAP)} 아래로 내리거나, 인구에 견줘 수가 많은 유닛(한 사람 {big}개)을 빼세요")
        area = self.lap * self.road_width
        if max(d["limit"]) * 2.2 > area:
            bad.append(f"land.road: 길 넓이가 {area:.0f}칸인데 한도가 {max(d['limit'])}마리입니다. 한 마리에 2.2칸은 있어야 막히지 않고 돕니다")
        # 자리마다 조건이 같다
        gaps = [self.ring.nearest(b)[0] - self.road_width / 2 for b, _s in self.land.bases]
        if not all(9 <= g <= 24 for g in gaps) or max(gaps) - min(gaps) > 6:
            bad.append(f"land.bases: 본건물에서 길가까지 {[round(g, 1) for g in gaps]}타일입니다. 9~24 안에서 서로 6타일 안으로 맞추세요")
        for i, (b, side) in enumerate(self.land.bases):
            q = self.ring.nearest(b)[2]
            if (q[0] - b[0]) * side[0] + (q[1] - b[1]) * side[1] <= 0:
                bad.append(f"land.bases[{i}].open: 가장 가까운 길이 그쪽이 아닙니다. 미네랄이 길을 막게 됩니다")
        order = sorted(self.posts)
        if people > 1 and min((b - a) % self.lap for a, b in zip(order, order[1:] + order[:1])) < self.lap / people * .4:
            bad.append("land.bases: 두 기지가 길의 같은 토막에 몰려 있습니다. 길을 따라 고르게 나누세요")
        # 종족마다 땅과 하늘을 다 잡고, 뭉친 것을 잡을 유닛이 있다
        for race, rows in d["arms"].items():
            look = [kit.ARMS[n] for n in rows]
            if sum(1 for a in look if a["reach"][0] and not a.get("still")) < 2 or not any(a["reach"][1] and not a.get("still") for a in look):
                bad.append(f"arms.{race}: 땅을 때리는 유닛 둘과 하늘을 때리는 유닛 하나는 있어야 합니다(건물 말고)")
            if not any(a.get("area") and a["reach"][0] for a in look):
                bad.append(f"arms.{race}: 뭉친 땅 적을 한꺼번에 때리는 유닛이 없습니다. 떼를 잡는 맛이 거기서 나옵니다")
            if not any(a.get("road") for a in look):
                bad.append(f"arms.{race}: 길 위에 서야 하는 유닛이 없습니다. {d['queen']['label']} 을 피해 비키는 재미가 사라집니다")
        kills = [r["kills"] for r in d["purse"]]
        if kills != sorted(set(kills)) or any(k > min(g / (i + 1) for i, g in enumerate(d["goal"])) for k in kills):
            bad.append("purse: kills 를 커지는 차례로, 한 사람 몫의 목표 킬 안에서 적습니다")
        if not any(min(r.get("ore", 0), r.get("gas", 0)) < 0 for r in d["purse"]):
            bad.append("purse: 돈을 빼앗는 때가 하나는 있어야 합니다. 원본의 핵심입니다")
        for label in [f["label"] for f in d["foes"].values()] + [d["queen"]["label"]]:
            if len(label) > 14:
                bad.append(f"이름 '{label}' 이 깁니다. 14자 안으로 적으세요")
        self.tokens()
        self.colors()

    # --- 글 ---

    def line(self, text, **more):
        """${칸} 을 채운다. 받침에 따라 조사를 고른다: ${queen가}, ${Zerg Zergling를}."""
        words = {"queen": self.design["queen"]["label"], **{n: f["label"] for n, f in self.design["foes"].items()}, **{k: str(v) for k, v in more.items()}}

        def put(m):
            key, tail = m[1], ""
            if key not in words and key[-1:] in PARTICLES and key[:-1] in words:
                key, tail = key[:-1], key[-1]
            if key not in words:
                raise RecipeError(f"글의 ${{{m[1]}}} 는 모르는 칸입니다. 쓸 수 있는 것: {', '.join(words)}")
            word = words[key]
            if tail:
                code = ord(word[-1]) - 0xAC00
                digit = {"0": 21, "1": 8, "3": 16, "6": 1, "7": 8, "8": 8}.get(word[-1], 0)
                last = code % 28 if 0 <= code < 11172 else digit
                tail = PARTICLES[tail][0 if last and not (tail in "으로" and last == 8) else 1]
            return word + tail
        return re.sub(r"\$\{([^}]*)\}", put, text).replace("\\", "").replace('"', "'").replace("\n", "\\r\\n")

    def tokens(self):
        t, d = self.design["text"], self.design
        for text, more in [(t[k], ()) for k in ("title", "description", "start", "victory", "defeat", "board")] + [(x, ()) for x in t["briefing"] + t["forces"]] \
                + [(t[k], ("people", "goal", "limit")) for k in ("objectives", "rule")] + [(t["progress"], ("left",))] + [(x["say"], ()) for x in t["tips"] + d["stages"]] \
                + [(x["say"], ("alive", "limit")) for x in t["alarms"]] + [(r.get(k, ""), ("ore", "gas")) for r in d["purse"] for k in ("say", "warning")]:
            try:
                done = self.line(text, **dict.fromkeys(more, 0))
                if re.search(r"[을이은]\([를가는]\)|\([으이]\)", done):
                    self.bad.append(f"text: '{done[:20]}…' 에 을(를) 같은 표기가 있습니다. ${{이름를}} 처럼 적으면 알아서 고릅니다")
            except RecipeError as e:
                self.bad.append(str(e))

    def colors(self):
        """임무 목표와 알리는 글은 색으로 갈린다. 대기실, 브리핑, 제목에는 색을 넣지 않는다."""
        t, bad, hue = self.design["text"], self.bad, lambda s: {ord(c) for c in s if ord(c) < 32} - {10}
        said = {f"text.{k}": t[k] for k in ("start", "rule", "progress", "victory", "defeat")}
        said |= {f"stages[{i}].say": s["say"] for i, s in enumerate(self.stages)} | {f"text.{k}[{i}].say": x["say"] for k in ("tips", "alarms") for i, x in enumerate(t[k])}
        said |= {f"purse[{i}].{k}": r[k] for i, r in enumerate(self.design["purse"]) for k in ("say", "warning") if r.get(k)}
        for where, s in {**said, "text.objectives": t["objectives"]}.items():
            if hue(s) - {2, 3, 4, 6, 7}:
                bad.append(f"{where}: 색은 \\u0002 \\u0003 \\u0004 \\u0006 \\u0007 만 씁니다")
        if not {3, 6, 7} <= hue(t["objectives"]):
            bad.append("text.objectives: 색이 모자랍니다. 제목은 \\u0003(노랑), 이기는 조건은 \\u0007(초록), 지는 조건은 \\u0006(빨강), 숫자는 \\u0004(흰색)로 켜고 \\u0002 로 끕니다")
        plain = [k for k, s in said.items() if not hue(s) & {3, 6, 7} and len(hue(s)) < 2]
        if len(plain) * 4 > len(said):
            bad.append(f"색으로 띄운 낱말이 없는 글이 {len(said)}개 가운데 {len(plain)}개입니다: {', '.join(plain[:8])}. 이름, 숫자, 할 일 하나는 색을 넣으세요")
        for where, s in [("text.title", t["title"]), ("text.description", t["description"])] + [("text.briefing", x) for x in t["briefing"]] + [("text.forces", x) for x in t["forces"]]:
            if hue(s):
                bad.append(f"{where}: 여기에는 색을 넣지 않습니다. 게임 안과 색이 다르게 나옵니다")

    # --- 자리 ---

    def locations(self):
        limit = (self.land.width * 32, self.land.height * 32)
        px = lambda b: tuple(max(0, min(limit[i % 2], round(v * 32))) for i, v in enumerate(b))
        out, n = {}, len(self.ring.corners)
        for i in range(n):
            out[f"corner{i}"] = px(self.ring.corner_box(i))
            out[f"way{i}"] = px(self.ring.strip(i))
        out["turn"] = px(self.ring.last_turn())
        (x, y), (w, h) = self.ring.corners[self.design["queen"]["from"]], self.design["queen"]["crush"]
        out["nest"] = px((x - w / 2, y - h / 2, x + w / 2, y + h / 2))
        return out

    # --- 트리거 ---

    def triggers(self):
        d, t, out = self.design, self.design["text"], []
        seats, n_corners = range(1, self.people + 1), len(self.ring.corners)
        humans, everyone = ", ".join(f'"Player {p}"' for p in seats), "All players"
        us = self.line(t["forces"][0])

        def add(owner, conds, acts, keep=False):
            rows = list(acts) + (["Preserve Trigger()"] if keep else [])
            if len(conds) > 16 or len(rows) > 64:
                raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
            owner = owner if owner.startswith('"') else f'"{owner}"'
            out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conds) + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")
        show = lambda text, **more: f'Display Text Message(Always Display, "{self.line(text, **more)}")'
        var = lambda name, how, value: f'Deaths("{FOE}", "{name}", {how}, {value})'
        put = lambda name, how, value: f'Set Deaths("{FOE}", "{name}", {how}, {value})'
        killed = lambda how, value: f'Kill("{us}", "Men", {how}, {value})'

        # 겹치는 곳에서는 앞 토막의 명령이 이기게 뒤 토막부터 내린다
        turns = [(f"way{i}", f"corner{(i + 1) % n_corners}") for i in reversed(range(n_corners))] + [("turn", "corner0")]

        # 사람
        for p in seats:            # 살아 있다는 표시를 떼의 칸에 남긴다. 나가면 더는 못 남기고, 떼가 네 바퀴 만에 다 지운다
            add(f"Player {p}", ["Always()"], [put(SEATS[p - 1], "Set To", 4), 'Set Invincibility("Current Player", "Any unit", "Anywhere", enabled)'], keep=True)
        for p in seats:
            others = [q for q in seats if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others] + [f'Set Alliance Status("{FOE}", Enemy)']
                + [f'Run AI Script("+Vi{q - 1}")' for q in others + [7, 8]]
                + [f'Set Resources("Current Player", Set To, {d["start"]["ore"]}, ore)', f'Set Resources("Current Player", Set To, {d["start"]["gas"]}, gas)',
                   'Leaderboard Computer Players(disabled)', f'Leader Board Kills("{self.line(t["board"])}", "Men")', show(t["start"])])
        kids = [(n, kit.ARMS[n]["kids"]) for rows in d["arms"].values() for n in rows if "kids" in kit.ARMS[n]]
        if kids:
            add(humans, ["Always()"], [f'Modify Unit Hanger Count("Current Player", "{n}", {k}, 0, "Anywhere")' for n, k in kids], keep=True)
        for n in seats:
            facts = {"people": n, "goal": d["goal"][n - 1], "limit": d["limit"][n - 1]}
            add(humans, [var(FIRST, "Exactly", n)], [f'Set Mission Objectives("{self.line(t["objectives"], **facts)}")'])
            add(humans, [var(FIRST, "Exactly", n), "Elapsed Time(At least, 12)"], [show(t["rule"], **facts)])
        for tip in t["tips"]:
            add(humans, [f'Elapsed Time(At least, {round(tip["at"] / kit.CLOCK)})'], [show(tip["say"])])
        for i, s in enumerate(self.stages):
            add(humans, [var(STAGE, "Exactly", i), f"Elapsed Time(At least, {24 if i == 0 else 1})"], [show(s["say"])])
        for r in d["purse"]:
            sums = {k: abs(r.get(k, 0)) for k in ("ore", "gas")}
            if r.get("warning"):
                add(humans, [f'Kill("Current Player", "Men", At least, {max(1, r["kills"] - r["warn"])})'], [show(r["warning"], **sums)])
            add(humans, [f'Kill("Current Player", "Men", At least, {r["kills"]})'],
                [f'Set Resources("Current Player", {"Add" if r[k] > 0 else "Subtract"}, {abs(r[k])}, {k})' for k in ("ore", "gas") if r.get(k)] + [show(r["say"], **sums)])
        for part in (.25, .5, .75):
            for n in seats:
                goal = d["goal"][n - 1]
                add(humans, [var(HEADS, "Exactly", n), killed("At least", round(goal * part)), killed("At most", round(goal * (part + .1)))],
                    [show(t["progress"], left=goal - round(goal * part))])
        for j, a in enumerate(t["alarms"], 1):
            for n in seats:
                add(humans, [var(ALARM, "Exactly", j), var(FIRST, "Exactly", n)],
                    [show(a["say"], alive=round(d["limit"][n - 1] * a["at"]), limit=d["limit"][n - 1])], keep=True)
        add(humans, [var(END, "Exactly", 1)], [show(t["victory"]), "Victory()"])
        add(humans, [var(END, "Exactly", 2)], [show(t["defeat"]), "Defeat()"])

        # 산란하는 것: 길을 따라 돈다
        add(QUEEN, ["Always()"], [f'Run AI Script("+Vi{p - 1}")' for p in seats])
        add(QUEEN, ["Always()"], [f'Order("{QUEEN}", "{d["queen"]["unit"]}", "{a}", "{b}", move)' for a, b in turns], keep=True)

        # 길을 밝히던 리빌러를 치운다. 한 번 본 땅은 계속 보이고, 맵의 유닛 수를 아낀다
        add(QUEEN, ["Elapsed Time(At least, 20)"], [f'Remove Unit("{QUEEN}", "Map Revealer")'])

        # 떼: 사람 수를 세고, 산란 자리를 옮기고, 거기 서 있는 유닛을 부순다
        add(FOE, ["Always()"], [f'Set Alliance Status("Player {p}", Enemy)' for p in seats] + [f'Run AI Script("+Vi{p - 1}")' for p in seats]
            + [f'Set Countdown Timer(Set To, {round(d["clock"] / kit.CLOCK)})'])
        add(FOE, ["Always()"], [put(HEADS, "Set To", 0), put(ALARM, "Set To", 0), put(REST, "Subtract", 1)]
            + [put(b, "Add", 1) for b in BEATS[:max(len(s["lay"]) for s in self.stages)]], keep=True)
        for p in seats:
            add(FOE, [var(SEATS[p - 1], "At least", 1)], [put(HEADS, "Add", 1), put(SEATS[p - 1], "Subtract", 1)], keep=True)
        for n in seats:
            add(FOE, [var(FIRST, "Exactly", 0), var(HEADS, "Exactly", n)], [put(FIRST, "Set To", n)])
        for p in seats:             # 도중에 나간 사람의 유닛은 치운다. 남겨 두면 주인 없는 부대가 길을 막는다
            add(FOE, ["Elapsed Time(At least, 15)", var(SEATS[p - 1], "Exactly", 0)], [f'Remove Unit("Player {p}", "Any unit")'], keep=True)
        add(FOE, ["Always()"], ['Remove Unit("Player 12", "Men")', 'Remove Unit("Player 12", "Buildings")'], keep=True)
        add(FOE, ["Always()"], [f'Move Location("{QUEEN}", "{d["queen"]["unit"]}", "Anywhere", "nest")', f'Kill Unit At Location("{us}", "Men", All, "nest")'], keep=True)
        # 단계: 둘째는 시계가 끝나면, 셋째부터는 잡은 수로
        add(FOE, [var(STAGE, "Exactly", 0), "Elapsed Time(At least, 10)", "Countdown Timer(At most, 0)"], [put(STAGE, "Set To", 1)])
        for i, s in enumerate(self.stages[2:], 2):
            for n in seats:
                add(FOE, [var(STAGE, "Exactly", i - 1), var(HEADS, "Exactly", n), killed("At least", round(s["from"] * d["goal"][n - 1]))], [put(STAGE, "Set To", i)])
        # 산란: 박자가 차면 있는 사람 수만큼 낳는다. 맵의 유닛이 거의 차면 쉰다
        for i, s in enumerate(self.stages):
            for beat, lay in zip(BEATS, s["lay"]):
                for n in seats:
                    add(FOE, [var(STAGE, "Exactly", i), var(beat, "At least", lay["every"]), var(HEADS, "Exactly", n), var(END, "Exactly", 0),
                              f'Command("{everyone}", "Any unit", At most, {GUARD})'],
                        [f'Create Unit("{FOE}", "{lay["unit"]}", {lay["count"] * n}, "nest")', put(beat, "Set To", 0)], keep=True)
        add(FOE, ["Always()"], [f'Order("{FOE}", "Men", "{a}", "{b}", move)' for a, b in turns], keep=True)
        # 경고와 승패
        for j in range(len(t["alarms"]), 0, -1):
            for n in seats:
                add(FOE, [var(FIRST, "Exactly", n), var(REST, "Exactly", 0), f'Command("{FOE}", "Men", At least, {round(d["limit"][n - 1] * t["alarms"][j - 1]["at"])})'],
                    [put(ALARM, "Set To", j), put(REST, "Set To", 14)], keep=True)
        for n in seats:
            add(FOE, [var(HEADS, "Exactly", n), var(END, "Exactly", 0), killed("At least", d["goal"][n - 1])], [put(END, "Set To", 1)])
        for n in seats:
            add(FOE, [var(FIRST, "Exactly", n), var(END, "Exactly", 0), f'Command("{FOE}", "Men", At least, {d["limit"][n - 1]})'], [put(END, "Set To", 2)])
        return scmap.TRIGGER_SEP.join(out + self.extra)

    def briefing(self):
        n, t = self.people, self.design["text"]
        facts = {"people": n, "goal": self.design["goal"][-1], "limit": self.design["limit"][-1]}
        return scmap.briefing_text([self.line(x) for x in t["briefing"]], self.line(t["objectives"], **facts), 7000, [(next(iter(self.design["foes"])), 0)])

    # --- 표 ---

    def price(self, name):
        """건물·일꾼·보급의 (미네랄, 가스)."""
        w = self.design["works"]
        if name in kit.SUPPLY.values():
            return w["supply"], 0
        if name in kit.WORKER.values():
            return w["worker"], 0
        if name == "Zerg Hatchery":
            return w["hatchery"], 0
        s, five = self.stat(name), lambda v: round(v * w["price"] / 5) * 5
        return five(s["minerals"]), five(s["gas"])

    def works_of(self, race):
        """그 종족에게 여는 건물. 유닛과 업그레이드에 필요한 것만 연다."""
        rows, u = self.design["arms"][race], self.design["upgrades"]
        want = {b for n in rows for b in kit.ARMS[n]["need"]} | {n for n in rows if kit.ARMS[n].get("still")}
        for up in self.ups(race):
            _n, place, two, three = kit.UPGRADES[up]
            want |= {b for b, at in ((place, 1), (two, 2), (three, 3)) if b and u["levels"] >= at}
        out = kit.closure(want) | {kit.SUPPLY[race]}
        if any(a["gas"] for a in rows.values()) or u["gas"]:
            out.add(kit.GAS[race])
        return out | {"Zerg Hatchery"} if race == "zerg" else out

    def ups(self, race):
        return sorted({kit.ARM_UP[n] for n in self.design["arms"][race] if n in kit.ARM_UP}) if self.design["upgrades"]["levels"] else []

    def open_units(self):
        out = set()
        for race in kit.RACES:
            out |= self.works_of(race) | {kit.WORKER[race]} | set(self.design["arms"][race])
        return out | {kit.ARMS[n]["from_two"] for n in out if "from_two" in kit.ARMS.get(n, {})}

    def definitions(self):
        """유닛 번호 → 체력, 방패, 방어력, 값, 초, 무기 {번호: (피해, 오름)}."""
        out, w = {}, self.design["works"]

        def row(i, **k):
            s = self.stats[str(i)]
            out[i] = {"hp": s["hp"], "shields": s["shields"], "armor": s["armor"], "minerals": s["minerals"], "gas": s["gas"], "seconds": 1, "guns": {}, **k}
        for name in self.open_units():
            if name not in kit.ARMS or kit.ARMS[name].get("still") and name in kit.AFTER:
                ore, gas = self.price(name)
                row(self.ids[name], minerals=ore, gas=gas, seconds=w["unit_seconds"] if name in list(kit.WORKER.values()) + ["Zerg Overlord"] else w["seconds"])
        for rows in self.design["arms"].values():
            for name, a in rows.items():
                k, s = kit.ARMS[name], self.stat(name)
                cost = dict(minerals=a["minerals"], gas=a["gas"], seconds=w["seconds"] if k.get("still") else w["unit_seconds"])
                ground, air = self.guns(name)
                guns = {g: tuple(v) for g, v in ((air, a.get("air", a["damage"])), (ground, a["damage"])) if g != 130}
                row(self.ids[name], **cost, guns=guns)
                if "from_two" in k:
                    row(self.ids[k["from_two"]], **cost)
                if "siege" in a:
                    row(kit.SIEGE, **cost, guns={27: tuple(a["siege"])})
                for child in {s["subunit1"], k.get("gun", 228)} - {228}:
                    row(child, minerals=0, gas=0, guns=guns)
        for name, f in self.design["foes"].items():
            row(self.ids[name], hp=f["hp"], shields=0, armor=f["armor"])
        row(self.ids[self.design["queen"]["unit"]], hp=9999, shields=0, armor=100)
        return out

    def names(self):
        out = {n: a["name"] for rows in self.design["arms"].values() for n, a in rows.items() if a.get("name")}
        out.update({n: f["label"] for n, f in self.design["foes"].items()})
        out[self.design["queen"]["unit"]] = self.design["queen"]["label"]
        return out

    def units(self):
        """(번호, 픽셀 x, y, 주인 1~12, 자원, 무적)."""
        g, rows = self.land, []
        corner = g.ring.corners[self.design["queen"]["from"]]
        for p, ((x, y), _s) in enumerate(g.bases, 1):
            rows.append((214, round(int(x) * 32), round(int(y) * 32 + 16), p, 0, False))
        for p in (7, 8):
            rows.append((214, round(corner[0] * 32) + (p - 7) * 32, round(corner[1] * 32), p, 0, False))
        for ores, wells in g.mines():
            rows += [(176 + i % 3, round(x * 32), round(y * 32), 12, self.design["land"]["mines"]["ore"], False) for i, (x, y) in enumerate(ores)]
            rows += [(188, round(int(x) * 32), round(int(y) * 32), 12, self.design["land"]["mines"]["ore"], False) for x, y in wells]
        rows += [(self.ids["Map Revealer"], round(x * 32), round(y * 32), 7, 0, True) for x, y in g.ring.lamps()]
        rows.append((self.ids[self.design["queen"]["unit"]], round(corner[0] * 32), round(corner[1] * 32), 7, 0, True))
        return rows


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 생산 목록, 업그레이드, 기술. 나머지 섹션은 건드리지 않는다."""
    table, d = dict((n, b) for n, b in sections), plan.design
    unix = table["UNIx"]
    for i, v in plan.definitions().items():
        unix[i] = 0
        struct.pack_into("<I", unix, 228 + i * 4, v["hp"] * 256)
        unix[228 * 7 + i] = min(255, v["armor"])
        for column, n in ((5, v["shields"]), (8, round(v["seconds"] * kit.FRAMES)), (10, v["minerals"]), (12, v["gas"])):
            struct.pack_into("<H", unix, 228 * column + i * 2, n)
        for gun, (one, more) in v["guns"].items():
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, one)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, more)
    ours = {plan.ids[n] for n in plan.open_units()}
    puni = table["PUNI"]
    puni[228 * 12:228 * 13] = bytes(int(i in ours) for i in range(228))
    puni[228 * 13:] = b"\1" * (228 * 12)
    u, upgx, pupx = d["upgrades"], table["UPGx"], table["PUPx"]
    shown = {i for race in kit.RACES for i in plan.ups(race)}
    ready = {i for rows in d["arms"].values() for n in rows for i in kit.READY.get(n, [])}
    for i in range(61):
        pupx[61 * 24 + i], pupx[61 * 25 + i] = (u["levels"], 0) if i in shown else (1, 1) if i in ready else (0, 0)
        if i in shown:
            upgx[i] = 0
            for column, value in enumerate((u["ore"], u["more"], u["gas"], u["more"], round(u["seconds"] * kit.FRAMES), 0)):
                struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    techs = {i for rows in d["arms"].values() for n in rows for i in kit.TECHS.get(n, [])}
    ptex = table["PTEx"]
    for column in range(26):
        ptex[44 * column:44 * (column + 1)] = bytes(int(i in techs) for i in range(44))
    ptex[44 * 26:] = b"\1" * (44 * 12)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, i, 0, 16 if safe else 0, 7 | 16 * bool(ore), owner - 1, 100, 100, 100, ore, 0, 16 if safe else 0, 0, 0)
        for n, (i, x, y, owner, ore, safe) in enumerate(plan.units()))


def compare(plan, path):
    """저장한 맵을 다시 읽어 설계의 칸과 견준다. 넣을 때 쓴 표가 아니라 설계에서 곧바로 셈한다."""
    from compare_maps import load as chk
    import check_buttons
    s, d, wrong = chk(path), plan.design, []
    unix, word = s["UNIx"], lambda b, at: struct.unpack_from("<H", b, at)[0]

    def same(where, want, got):
        if want != got:
            wrong.append(f"{where}: 설계 {want}, 맵 {got}")
    for name, f in d["foes"].items():
        i = plan.ids[name]
        same(f"foes.{name}", (0, f["hp"], 0, f["armor"]), (unix[i], struct.unpack_from("<I", unix, 228 + i * 4)[0] / 256, word(unix, 228 * 5 + i * 2), unix[228 * 7 + i]))
    for race, rows in d["arms"].items():
        for name, a in rows.items():
            i, gun = plan.ids[name], next(g for g in plan.guns(name) if g != 130)
            same(f"arms.{race}.{name}", (0, a["minerals"], a["gas"]), (unix[i], word(unix, 228 * 10 + i * 2), word(unix, 228 * 12 + i * 2)))
            same(f"arms.{race}.{name}.damage", a["damage"], [word(unix, 228 * 16 + gun * 2), word(unix, 228 * 16 + 260 + gun * 2)])
            if "siege" in a:
                same(f"arms.{race}.{name}.siege", a["siege"], [word(unix, 228 * 16 + 54), word(unix, 228 * 16 + 260 + 54)])
    # 종족을 대기실에서 고르므로 맵에는 본건물이 없다. 종족마다 본건물과 일꾼을 가졌다고 치고 못 쓰는 버튼을 찾는다
    for race in kit.RACES:
        fake = dict(s)
        fake["UNIT"] = b"".join(struct.pack("<IHHHHHHBBBBIHHII", 1, 0, 0, plan.ids[n], 0, 0, 7, p, 100, 100, 100, 0, 0, 0, 0, 0)
                                for p in range(plan.people) for n in (kit.HALL[race], kit.WORKER[race], kit.SUPPLY[race]))
        have = check_buttons.reach(fake)
        useless = sorted({f"{b} {kind} {i} {why}" for (b, kind, i, why), _p in have[1].items() if why})
        if useless:
            wrong.append(f"{kit.RACE_KO[race]}에게 못 쓰는 버튼이 있습니다: {', '.join(useless[:6])}")
        made = {k[2] for k in have[1] if k[1] == "생산"}
        lost = [n for n in d["arms"][race] if plan.ids[n] not in made and "base" not in kit.ARMS[n] and "from_two" not in kit.ARMS[n]]
        if lost:
            wrong.append(f"{kit.RACE_KO[race]}이 만들 길이 없는 유닛: {', '.join(lost)}")
    if wrong:
        raise RecipeError("저장한 맵이 설계와 다릅니다. 맵을 남기지 않습니다.\n- " + "\n- ".join(wrong))


@contextlib.contextmanager
def fixed_tiles(seed):
    old = os.environ.get("SPLASH_SEED")
    os.environ["SPLASH_SEED"] = str(seed)
    try:
        yield
    finally:
        os.environ.pop("SPLASH_SEED")
        if old is not None:
            os.environ["SPLASH_SEED"] = old


def shape_land(plan, work, strict=True):
    ground = plan.land
    cli = scmap.new_map(work, ground.width, ground.height, ground.tileset, ground.palette[1], melee=False, install=install())
    try:
        ground.draw(cli)
        taken = set()
        for ores, wells in ground.mines():
            taken |= {(int(x) + i, int(y) + j) for x, y in ores + wells for i in range(-3, 4) for j in range(-2, 3)}
        rows = land.dress(cli, ground, taken, ground.spec.get("dress", 60))
        if rows:
            with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
                f.write(f"splash-objects 1\n{ground.width} {ground.height}\n" + "\n".join(rows) + "\n")
                f.flush()
                cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli._tile_grid = None
        plan.measured = land.survey(cli, ground)
    except land.LandError as e:
        if strict:
            raise RecipeError(f"- {e}") from None
    return cli


def build(plan, out):
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        with fixed_tiles(plan.land.seed):
            cli = shape_land(plan, work)
        t = plan.design["text"]
        cli.set_map_name(plan.line(t["title"]), plan.line(t["description"]))
        scmap.setup_usemap_players(cli, plan.people, [7, 8], "terran", "zerg")
        for p in range(1, plan.people + 1):          # 종족은 대기실에서 고른다. 그러면 본건물과 일꾼 넷이 저절로 나온다
            cli.edit("player", "set", work, str(p), "--race", "userselect")
        cli.edit("player", "set", work, "7", "--force", "3")
        for number, name in enumerate(t["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", plan.line(name), "--random-allies", "off")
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
        compare(plan, work)
        os.replace(work, out)
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON. 맵마다 새로 쓴다")
    p.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일(여러 번 가능)")
    p.add_argument("--draft", action="store_true", help="거절돼도 땅만 그린 맵을 <이름>-NOT-PLAYABLE.scx 로 남긴다")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 셈과 난이도만 잰다")
    p.add_argument("--tune", metavar="새설계.json", help="적의 체력과 종족마다의 피해를 난이도에 맞게 옮긴 새 설계를 적는다")
    args = p.parse_args()
    if not args.design:
        raise RecipeError("설계가 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.\n정할 것: 컨셉과 고민, 길과 기지, 적과 단계, 산란하는 것, 세 종족의 유닛과 값, 목표와 한도, 글.\n"
                          "NOTES.md 의 '새 맵을 설계하는 순서' 대로 JSON 을 쓴 뒤 --design 으로 주세요. examples/ 는 베끼지 말고 꼴만 봅니다.")
    if not args.check and not args.tune and not (args.out or "").lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    extra = []
    for name in args.extra_triggers:
        with open(name, encoding="utf-8") as f:
            extra.append(f.read().strip())
    import balance
    design, stats = load(args.design), unit_table()
    plan = Plan(stats, design, extra)
    if args.draft and args.out:
        path = os.path.splitext(os.path.abspath(args.out))[0] + "-NOT-PLAYABLE.scx"
        with fixed_tiles(plan.land.seed):
            shape_land(plan, path, strict=False)
        print(f"땅만 그린 맵: {path}")
    same = copied(plan, design)
    if same:
        raise RecipeError("예시 설계를 그대로 쓴 칸이 있습니다: " + ", ".join(same) + ". 컨셉에 맞게 새로 쓰세요.")
    if args.tune:
        times, force = balance.tune(plan)
        with open(args.tune, "w", encoding="utf-8") as f:
            json.dump(plan.design, f, ensure_ascii=False, indent=1)
        print(f"적의 체력 {times:.2f}배, 우리 편 피해 " + ", ".join(f"{kit.RACE_KO[r]} {v:.2f}배" for r, v in force.items()) + f" → {args.tune}")
        plan = Plan(stats, plan.design, extra)
    faults, report = balance.judge(plan)
    print(report)
    if faults:
        raise RecipeError("난이도를 고쳐야 합니다.\n- " + "\n- ".join(faults))
    if args.check or not args.out:
        return
    build(plan, args.out)
    print(f"땅: 아무것도 없는 가장 큰 바닥 {plan.measured['empty']}타일, 길 한 바퀴 {plan.lap:.0f}타일 → {args.out}")


def copied(plan, raw):
    """예시와 똑같은 길, 글, 단계, 유닛 값. 예시를 그대로 다시 만드는 것은 된다."""
    out, d, root = [], plan.design, os.path.join(HERE, "examples")
    flat = lambda e: [(x["unit"], x["count"], x["every"]) for s in e["stages"] for x in s["lay"]]
    words = lambda e: {v for v in json.dumps(e["text"], ensure_ascii=False).split('"') if len(v) > 12}
    for name in sorted(os.listdir(root)):
        if not name.endswith(".json"):
            continue
        e = load(os.path.join(root, name))
        if e == raw:
            return []
        c, (w, h) = e["land"]["road"]["corners"], e["land"]["size"]
        turns = [lambda x, y: (x, y), lambda x, y: (w - x, y), lambda x, y: (x, h - y), lambda x, y: (w - x, h - y), lambda x, y: (y, x)]
        if sorted(plan.ring.corners) in [sorted(f(x, y) for x, y in c) for f in turns]:
            out.append(f"land.road.corners({name})")
        if sum(x == y for x, y in zip(flat(e), flat(d))) * 2 > len(flat(d)):
            out.append(f"stages({name})")
        if len(words(e) & words(d)) > 2:
            out.append(f"text({name})")
        out += [f"arms.{r}({name})" for r, rows in e["arms"].items() if rows == raw["arms"][r]]
    return out


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError, land.LandError) as e:
        sys.exit(f"오류: {e}")
