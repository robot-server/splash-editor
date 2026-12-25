"""설계 파일을 받아 미로 디펜스 맵을 만든다. 여기에는 놀이의 뼈대만 있고, 맵마다 달라지는 것은 모두 설계에 있다.

    python3 recipe.py                                     무엇을 정해야 하는지 보여 준다
    python3 recipe.py --design 내설계/design.json out.scx  최소 품질을 확인하고 맵을 만든다
        [--swap 이름=유닛]... [--extra 더할것.json] [--extra-triggers 더할트리거.txt] [--check] [--list-units]

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계하는 순서는 NOTES.md 에 있다.
"""
import argparse
import importlib.util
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
import scmap     # noqa: E402
import field     # noqa: E402

FRAMES = 1000 / 42            # Fastest 1초의 프레임 수
CYCLE = 2 / FRAMES            # 하이퍼 트리거를 깔았을 때 트리거가 한 바퀴 도는 초
MASTER = "Player 8"           # 난이도 시계와 하이퍼 트리거. 네 번째 레인의 적도 맡는다
CROWD = 12                    # 나온 자리에 이만큼 서 있으면 더 내주지 않는다. 설 자리가 없으면 값만 빠지기 때문이다
TILESETS = ["Badlands", "Space", "Installation", "Ashworld", "Jungle", "Desert", "Ice", "Twilight"]

# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다.
HERE_NOW = "Dark Swarm"                   # 사람: 자리에 사람이 있으면 1 이상
QUIET = "Disruption Web"                  # 사람: 안내 글을 다시 띄울 때까지 남은 바퀴 수
DRAW = "Scanner Sweep"                    # 사람: 지금 뽑는 뽑기의 번호
LANE_WAIT = "Norad II (Crashed)"          # 적: 다음 적이 나올 때까지 남은 바퀴 수
SWEEP = "Warp Gate"                       # 적: 이동 명령을 다시 내릴 때까지 남은 바퀴 수
CLEAR = "Zerg Flag Beacon"                # 적: 마지막 단계까지 끝나고 레인이 비었으면 1
STEP = "Cantina (Unused)"                 # Player 8: 지금 몇 단계인가. 0 은 준비 시간
LIVES = "Mining Platform (Unused)"        # Player 8: 남은 라이프
LEAKED = "Ruins (Unused)"                 # Player 8: 한 번이라도 놓쳤으면 1
GO = "Khadarin Crystal Formation (Unused)"   # Player 8: 누가 시작 발판을 밟았으면 1
STOCK = "Overmind Cocoon"                 # Player 8: 더 살 수 있는 라이프

# 공격 업그레이드 번호 → (연구하는 건물, 가로 타일, 세로 타일). 파일런이 있어야 도는 건물은 옆에 하나 세운다
LABS = {7: (122, 4, 3), 8: (123, 3, 2), 11: (139, 3, 2), 13: (166, 3, 2)}
PYLON, START, REVEALER = 156, 214, 101
STORM, STORM_WEAPON = 19, 84
SIZE_FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}   # 폭발형, 진동형, 일반형 → 소형, 중형, 대형
SIGNS = {"minerals": 220, "lives": 36, "energy": 129}          # 발판 뒤에 세우는 물건
DRAW_SIGNS = [218, 217, 216, 219]
PAD, START_PAD = 195, 196
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로"), "와": ("과", "와")}

# 설계가 적어야 하는 글: 언제 보이는지, 한 줄에 들어가는 글자 수, 줄 수
TEXT = {
    "title": ("맵 제목", 24, 1),
    "description": ("방을 고를 때 보이는 소개", 32, 4),
    "forces": ("대기실의 두 편 이름 [사람, 적]", 12, 1),
    "briefing": ("시작 전에 한 장씩 넘어가는 설명. 3~6장", 40, 4),
    "objectives": ("미션 목표 창. 이기는 법, 지는 법, 발판과 유닛 설명", 48, 16),
    "board": ("오른쪽 위 순위판 제목", 12, 1),
    "start": ("게임이 열리자마자. 코인을 어디에 쓰는지, 어떻게 시작하는지", 44, 3),
    "tip_place": ("준비 시간 중간. 산 유닛을 어디에 세우는지", 44, 3),
    "tip_upgrade": ("두 번째 단계에 들어설 때. 업그레이드하는 법", 44, 3),
    "begin": ("적이 나오기 시작할 때", 44, 2),
    "step": ("단계가 바뀔 때마다. ${step} ${steps} ${foe} ${hp} 를 쓸 수 있다", 44, 2),
    "last": ("마지막 단계에 들어설 때", 44, 2),
    "leak": ("처음 놓쳤을 때", 44, 2),
    "low": ("라이프가 ${left} 남았을 때", 44, 2),
    "poor": ("발판에 올린 코인이 모자랄 때. ${coins} 는 필요한 수", 44, 2),
    "crowded": ("산 유닛을 옮기지 않아 더 내줄 수 없을 때", 44, 2),
    "lives": ("라이프를 샀거나 뽑았을 때. ${amount}", 44, 2),
    "sold_out": ("라이프를 다 팔았을 때", 44, 2),
    "minerals": ("코인을 미네랄로 바꿨거나 뽑았을 때. ${amount}", 44, 2),
    "energy": ("마나를 채웠을 때", 44, 2),
    "won": ("뽑기에서 유닛이 나왔을 때. ${unit} ${amount}", 44, 2),
    "blank": ("뽑기에서 꽝이 나왔을 때", 44, 2),
    "victory": ("이겼을 때", 44, 2),
    "defeat": ("졌을 때. ${step} 단계까지 갔는지 알려 준다", 44, 2),
}
NAMES = {"coin": "코인으로 쓰는 유닛", "starter": "시작 발판에 올리는 유닛", "start_pad": "시작 발판", "pad": "사는 발판",
         "unit": "파는 유닛의 이름표. ${unit} ${coins}", "minerals": "미네랄 발판의 물건", "lives": "라이프 발판의 물건",
         "energy": "마나 발판의 물건", "draws": "뽑기 물건의 이름 목록(뽑기 발판 차례대로)"}


class RecipeError(Exception):
    pass


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError as e:
        raise RecipeError(f"파일을 열 수 없습니다: {e.filename}")
    except ValueError as e:
        raise RecipeError(f"{path}: JSON 이 아닙니다. {e}")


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


def need(row, keys, where):
    for key in keys:
        if key not in row:
            raise RecipeError(f"설계의 {where} 에 {key} 가 없습니다. 무엇을 적는지는 NOTES.md 의 '새 맵을 설계하는 순서'를 보세요.")


class Design:
    """설계 한 벌. 꼴이 맞는지 보고, 유닛 이름을 게임 번호로 바꾸고, 트리거와 배치를 짠다."""

    def __init__(self, stats, source, swap=None, extra_triggers="", extra=None):
        self.stats, self.home = stats, HERE
        if isinstance(source, str):
            self.home = os.path.dirname(os.path.abspath(source))
            source = load(source)
        need(source, ("text", "map", "lanes", "hall", "coin", "units", "upgrade", "economy", "stages", "plan"), "맨 위")
        if isinstance(source["text"], str):
            source = {**source, "text": load(os.path.join(self.home, source["text"]))}
        self.data, self.extra_triggers = source, extra_triggers
        self.extra = {"locations": {}, "units": []}
        for more in (source.get("extra", {}), extra or {}):
            self.extra["locations"].update(more.get("locations", {}))
            self.extra["units"] += more.get("units", [])
        self.roster = load(os.path.join(HERE, "data", "units.json"))
        m = source["map"]
        need(m, ("size", "tileset", "base", "draw"), "map")
        self.wide, self.high = m["size"]
        if m["tileset"] not in TILESETS:
            raise RecipeError(f"모르는 타일셋입니다: {m['tileset']}. {', '.join(TILESETS)} 가운데 하나를 적어 주세요.")
        self.tileset = TILESETS.index(m["tileset"])
        self.lanes, self.hall, self.pads = source["lanes"], source["hall"], source["hall"].get("pads", [])
        need(self.hall, ("coins", "start", "pads"), "hall")
        if not 1 <= len(self.lanes) <= 4:
            raise RecipeError("레인은 1~4개여야 합니다. 레인마다 적 플레이어를 하나씩 두어 잡은 수를 정확히 세기 때문입니다.")
        for i, lane in enumerate(self.lanes, 1):
            need(lane, ("spawn", "exit", "court", "yard"), f"lanes {i}번째")
        self.seats = range(1, len(self.lanes) + 1)
        self.eco, self.up, self.text = source["economy"], source["upgrade"], source["text"]
        need(self.eco, ("start_coins", "kills_per_coin", "minerals_per_coin", "lives", "ready"), "economy")
        need(self.up, ("minerals", "more", "start", "top"), "upgrade")
        self._cast(swap or {})
        self._steps()
        self._shape()

    # --- 유닛 ---

    def name(self, number):
        return self.stats[str(number)]["name"]

    def find(self, word, group):
        """번호, 영문 이름, 한국어 이름(앞부분만 적어도 된다)으로 유닛을 찾는다."""
        def plain(s):
            return str(s).strip().lower().replace(" ", "")
        key = plain(word)
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            for r in self.roster[group]:
                if any(test(plain(n)) for n in (r["id"], r["label"], self.name(r["id"]))):
                    return r
        for row in self.roster["blocked"]:
            if len(key) >= 2 and any(plain(n).startswith(key) for n in row["names"] + [self.name(i) for i in row["ids"]]):
                raise RecipeError(f"'{word}': 쓸 수 없습니다. {row['why']}.")
        what = {"guns": "터에서 쏠 수 있는 유닛", "foes": "길을 걷는 적", "casters": "스톰을 쓰는 유닛", "coins": "코인으로 쓸 유닛"}[group]
        raise RecipeError(f"'{word}': {what} 목록에 없습니다. --list-units 로 고를 수 있는 유닛을 보세요.")

    def parts(self, number):
        """몸과 포탑. 골리앗은 포탑이 무기를 가진다."""
        sub = self.stats[str(number)]["subunit1"]
        return [number] + ([sub] if sub != 228 else [])

    def weapons(self, number):
        return {self.stats[str(i)][k] for i in self.parts(number) for k in ("ground_weapon", "air_weapon")} - {130}

    def weapon(self, number):
        s = next(self.stats[str(i)] for i in self.parts(number) if self.stats[str(i)]["ground_weapon"] != 130)
        return {"cooldown": s["ground_cooldown"] / FRAMES, "type": s["ground_dmg_type"], "lab": s["ground_dmg_upgrade"],
                "splash": s["splash_medium"] / 32}

    def _cast(self, swap):
        """이름표(id) → 유닛. guns 는 쏘는 유닛, foes 는 적이다. swap 으로 바꾸면 힘이 비슷하게 값을 다시 푼다."""
        d, self.guns, self.foes = self.data, {}, {}
        known = set(d["units"]) | {s.get("id") for s in d["stages"]} | {"coin", "caster"}
        for key in swap:
            if key not in known:
                raise RecipeError(f"--swap: 설계에 없는 이름입니다: {key}. 쓸 수 있는 이름: {', '.join(sorted(known))}")
        for key, u in d["units"].items():
            need(u, ("unit", "coins", "damage", "plus"), f"units.{key}")
            row = self.find(swap.get(key, u["unit"]), "guns")
            gun = {**row, **self.weapon(row["id"]), "coins": u["coins"], "damage": u["damage"], "plus": u["plus"]}
            if gun["lab"] not in LABS:
                raise RecipeError(f"units.{key}: {row['label']} 의 공격 업그레이드 건물을 모릅니다.")
            self.guns[key] = gun
        for i, s in enumerate(d["stages"], 1):
            need(s, ("id", "foe", "hp", "armor", "steps", "seconds", "gap", "news"), f"stages {i}번째")
            row = self.find(swap.get(s["id"], s["foe"]), "foes")
            if s["id"] in self.foes:
                raise RecipeError(f"stages: 이름표가 겹칩니다: {s['id']}")
            self.foes[s["id"]] = {**row, "hp": s["hp"], "armor": s["armor"], "size": self.stats[str(row["id"])]["size"]}
        self._refit(swap)
        self.caster = None
        if "caster" in d:
            need(d["caster"], ("unit", "coins", "storm", "energy"), "caster")
            self.caster = {**d["caster"], **self.find(swap.get("caster", d["caster"]["unit"]), "casters")}
        self.coin = self.find(swap.get("coin", d["coin"]), "coins")
        used = {g["id"]: k for k, g in self.guns.items()}
        for key, row in [*self.foes.items(), ("coin", self.coin)] + ([("caster", self.caster)] if self.caster else []):
            if row["id"] in used:
                raise RecipeError(f"{row['label']}: {used[row['id']]} 와 {key} 에 함께 쓸 수 없습니다. 체력과 이름은 유닛 "
                                  "종류마다 하나뿐입니다. 한쪽을 다른 유닛으로 바꾸세요.")
            used[row["id"]] = key
        mine = {w: g["label"] for g in self.guns.values() for w in self.weapons(g["id"])}
        for f in self.foes.values():
            for w in self.weapons(f["id"]) & set(mine):
                raise RecipeError(f"{f['label']}: {mine[w]} 와 무기가 같아 함께 쓸 수 없습니다.")
        self.starter = next(r for r in self.roster["coins"] if r["id"] not in used)
        self.labs = [n for n in LABS if n in {g["lab"] for g in self.guns.values()}]

    def _refit(self, swap):
        """바꾼 유닛의 힘을 맞춘다: 유닛은 이 설계의 적들에게 주는 피해가, 적은 터 앞을 지나는 동안 버티는 정도가 같게."""
        d, before = self.data, {}
        for s in d["stages"]:
            row = self.find(s["foe"], "foes")
            before[s["id"]] = {**row, "size": self.stats[str(row["id"])]["size"]}

        def mean(kind, foes):
            return sum(SIZE_FACTOR[kind][f["size"] - 1] for f in foes.values()) / len(foes)
        kinds = [self.weapon(self.find(u["unit"], "guns")["id"])["type"] for u in d["units"].values()]
        for key, f in self.foes.items():
            if key in swap:
                was = before[key]
                gain = (sum(SIZE_FACTOR[k][f["size"] - 1] for k in kinds) / sum(SIZE_FACTOR[k][was["size"] - 1] for k in kinds))
                f["hp"] = max(1, round(f["hp"] * was["speed"] / f["speed"] * gain))
        for key, g in self.guns.items():
            if key in swap:
                was = self.find(d["units"][key]["unit"], "guns")
                old = self.weapon(was["id"])
                k = (g["cooldown"] / old["cooldown"] * mean(old["type"], before) / mean(g["type"], before)
                     * (was["range"] / g["range"]) ** .5 * (1 if bool(old["splash"]) == bool(g["splash"]) else .5 if g["splash"] else 2))
                g["damage"], g["plus"] = max(1, round(g["damage"] * k)), max(1, round(g["plus"] * k))

    def hit(self, gun, level, foe):
        """한 발이 이 적에게 주는 피해."""
        return max(.5, (gun["damage"] + gun["plus"] * level - foe["armor"]) * SIZE_FACTOR[gun["type"]][foe["size"] - 1])

    def _steps(self):
        """단계 목록: (적 이름표, 체력 %, 초, 나오는 간격)."""
        self.steps = []
        for s in self.data["stages"]:
            if not s["steps"] or any(not 1 <= hp <= 100 for hp in s["steps"]) or s["steps"] != sorted(s["steps"]):
                raise RecipeError(f"stages.{s['id']}: steps 는 1~100 사이의 체력(%)을 작은 것부터 적습니다.")
            self.steps += [(s["id"], hp, s["seconds"], s["gap"]) for hp in s["steps"]]
        self.slots = {hp: i for i, hp in enumerate(sorted({s[1] for s in self.steps}), 3)}   # 1, 2번은 산 유닛이 쓴다
        if len(self.slots) > 62:
            raise RecipeError("체력 단계는 62가지까지 쓸 수 있습니다.")

    # --- 원본의 핵심과 꼴 ---

    def _shape(self):
        """이 놀이의 뼈대가 빠졌거나 글이 비었으면 까닭을 모두 모아 알린다."""
        wrong, gives = [], [p.get("gives") for p in self.pads]
        for kind, why in (("unit", "코인으로 유닛을 사는 것"), ("minerals", "코인을 미네랄로 바꿔 업그레이드하는 것"),
                          ("lives", "코인으로 라이프를 사는 것"), ("draw", "코인을 걸고 뽑는 것")):
            if kind not in gives:
                wrong.append(f"hall.pads 에 {kind} 발판이 없습니다. {why}은 이 놀이의 핵심입니다")
        for i, p in enumerate(self.pads, 1):
            kind = p.get("gives")
            try:
                need(p, {"unit": ("at", "unit"), "minerals": ("at", "coins"), "lives": ("at", "coins", "amount", "stock"),
                         "energy": ("at", "coins"), "draw": ("at", "coins", "prizes")}[kind], f"hall.pads {i}번째")
            except KeyError:
                raise RecipeError(f"hall.pads {i}번째: gives 는 unit, minerals, lives, energy, draw 가운데 하나입니다.")
            if kind == "unit" and p["unit"] != "caster" and p["unit"] not in self.guns:
                raise RecipeError(f"hall.pads {i}번째: units 에 없는 이름표입니다: {p['unit']}")
            if (kind == "energy" or p.get("unit") == "caster") and not self.caster:
                raise RecipeError(f"hall.pads {i}번째: caster 가 설계에 없습니다.")
            if kind == "draw":
                if len(p["prizes"]) not in (2, 4, 8, 16):
                    raise RecipeError(f"hall.pads {i}번째: prizes 는 2, 4, 8, 16칸 가운데 하나여야 합니다. 한 칸의 확률이 모두 같습니다.")
                for prize in p["prizes"]:
                    if prize and (len(prize) != 2 or prize[0] not in {"minerals", "lives", *self.guns}):
                        raise RecipeError(f"hall.pads {i}번째: 상품은 [이름표, 수], [\"minerals\", 수], [\"lives\", 수], [](꽝) 로 적습니다: {prize}")
        if gives.count("draw") > len(DRAW_SIGNS):
            wrong.append(f"뽑기 발판은 {len(DRAW_SIGNS)}개까지입니다")
        sold = {p["unit"] for p in self.pads if p.get("gives") == "unit"}
        for key in set(self.guns) - sold:
            wrong.append(f"units.{key} 를 파는 발판이 없습니다")
        if self.caster and ("caster" not in sold or "energy" not in gives):
            wrong.append("caster 를 쓰려면 파는 발판과 마나를 채우는 발판(energy)이 모두 있어야 합니다")
        if len(self.labs) < 2:
            wrong.append("공격 업그레이드가 한 갈래뿐입니다. 어느 계열을 키울지 고르는 것이 이 놀이의 핵심이니 다른 계열의 유닛을 넣으세요")
        if len(self.data["stages"]) < 3 or len(self.steps) < 8:
            wrong.append("적은 3종류, 단계는 모두 8개가 넘어야 합니다. 같은 적이 점점 단단해지다가 다음 적으로 바뀌는 것이 긴장이 오르는 방식입니다")
        minutes = sum(s[2] for s in self.steps) / 60
        if not 6 <= minutes <= 16:
            wrong.append(f"단계가 모두 {minutes:.1f}분입니다. 원본은 약 9분이고 6~16분 안이어야 합니다. seconds 나 단계 수를 고치세요")
        if not 5 <= self.eco["kills_per_coin"] <= 30:
            wrong.append("kills_per_coin 은 5~30 이어야 합니다(원본 15). 너무 적으면 코인이 쏟아지고 너무 많으면 살 것이 없습니다")
        if self.up["start"] < 3:
            wrong.append("upgrade.start 는 3 이상이어야 합니다. 1·2단계에서 시작하면 다음 단계에 다른 건물이 필요해 버튼이 막힙니다")
        if not self.up["start"] + 10 <= self.up["top"] <= 255:
            wrong.append("upgrade.top 은 start 보다 10 이상 크고 255 이하여야 합니다. 업그레이드가 일찍 끝나면 코인을 쓸 곳이 없어집니다")
        if not 30 <= self.eco["ready"] <= 180:
            wrong.append("economy.ready(준비 시간)는 30~180초여야 합니다")
        need(self.data["plan"], ("guns", "upgrade"), "plan")
        for key in self.data["plan"]["guns"]:
            if key not in self.guns:
                raise RecipeError(f"plan.guns: units 에 없는 이름표입니다: {key}")
        wrong += self._letters()
        if wrong:
            raise RecipeError("설계를 고쳐야 합니다:\n- " + "\n- ".join(wrong))

    def _letters(self):
        wrong = []
        for key, (when, width, lines) in TEXT.items():
            value = self.text.get(key)
            if not value:
                wrong.append(f"text.{key} 가 비었습니다: {when}")
                continue
            for part in value if isinstance(value, list) else [value]:
                rows = part.split("\n")
                if not part.strip():
                    wrong.append(f"text.{key} 에 빈 글이 있습니다: {when}")
                if len(rows) > lines or any(len(re.sub(r"[\x01-\x1f]", "", r)) > width for r in rows):
                    wrong.append(f"text.{key} 가 너무 깁니다. {width}자씩 {lines}줄까지입니다")
        for s in self.data["stages"]:
            if not s["news"].strip() or len(s["news"]) > 80 or any(len(r) > 48 for r in s["news"].split("\n")):
                wrong.append(f"stages.{s['id']}.news 는 48자씩 2줄까지입니다. 새 적의 특징과 무엇으로 잡는지를 적습니다")
        names = self.text.get("names", {})
        for key, what in NAMES.items():
            if key == "energy" and not self.caster:
                continue
            if not names.get(key):
                wrong.append(f"text.names.{key} 가 비었습니다: {what}")
        if len(names.get("draws", [])) < sum(p["gives"] == "draw" for p in self.pads):
            wrong.append("text.names.draws 는 뽑기 발판 수만큼 적어야 합니다")
        if len(self.text.get("forces", [])) != 2 or len(set(self.text["forces"])) != 2:
            wrong.append("text.forces 는 서로 다른 이름 두 개여야 합니다")
        return wrong

    # --- 글 ---

    def price(self, pad):
        if pad["gives"] == "unit":
            return self.caster["coins"] if pad["unit"] == "caster" else self.guns[pad["unit"]]["coins"]
        return pad["coins"]

    def words(self):
        out = {k: g["label"] for k, g in {**self.guns, **self.foes}.items()}
        if self.caster:
            out["caster"] = self.caster["label"]
        out["coin"], out["starter"], out["coin_unit"] = self.coin["label"], self.starter["label"], self.name(self.coin["id"])
        return {**out, "steps": len(self.steps), "kills": self.eco["kills_per_coin"], "lives_each": self.eco["lives"],
                "upgrade_minerals": self.up["minerals"] + self.up["more"] * self.up["start"], "coin_minerals": self.eco["minerals_per_coin"],
                "ready": self.eco["ready"]}

    def fill(self, text, quotes=False, **more):
        """자리표시를 채운다. ${rifle를} 처럼 적으면 조사도 유닛 이름에 맞춘다."""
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
        n = self.text["names"]
        out = {self.coin["id"]: n["coin"], self.starter["id"]: n["starter"], START_PAD: n["start_pad"], PAD: n["pad"]}
        for key, g in self.guns.items():
            out[g["id"]] = self.fill(n["unit"], unit=g["label"], coins=g["coins"])
        if self.caster:
            out[self.caster["id"]] = self.fill(n["unit"], unit=self.caster["label"], coins=self.caster["coins"])
        for f in self.foes.values():
            out[f["id"]] = f["label"]
        draws = iter(zip(DRAW_SIGNS, n["draws"]))
        for p in self.pads:
            if p["gives"] == "draw":
                number, text = next(draws)
                out[number] = self.fill(text, coins=p["coins"])
            elif p["gives"] != "unit":
                out[SIGNS[p["gives"]]] = self.fill(n[p["gives"]], coins=p["coins"], amount=p.get("amount", self.eco["minerals_per_coin"] * p["coins"]))
        return {self.name(k): self.fill(v) for k, v in out.items()}

    # --- 자리 ---

    def around(self, point, half):
        x, y = point
        hx, hy = half if isinstance(half, tuple) else (half, half)
        return (max(0, round((x - hx) * 32)), max(0, round((y - hy) * 32)),
                min(self.wide * 32, round((x + hx) * 32)), min(self.high * 32, round((y + hy) * 32)))

    def locations(self):
        """로케이션 이름 → 픽셀 상자. 이름은 '자리 번호 쓰임' 이거나 뜰의 쓰임이다."""
        out = {"coins": self.around(self.hall["coins"], 2.5), "start": self.around(self.hall["start"], (1.5, 1))}
        for i, p in enumerate(self.pads, 1):
            out[f"pad{i}"] = self.around(p["at"], (1.5, 1))
        for i, lane in enumerate(self.lanes, 1):
            for key, half in (("spawn", 1), ("exit", 1.5), ("court", 2)):
                out[f"{i} {key}"] = self.around(lane[key], half)
        for name, (x0, y0, x1, y1) in self.extra["locations"].items():
            if name in out:
                raise RecipeError(f"이미 쓰는 로케이션 이름입니다: {name}")
            out[name] = tuple(round(v * 32) for v in (x0, y0, x1, y1))
        if len(out) > 254:
            raise RecipeError("로케이션이 254개를 넘었습니다.")
        return out

    def buildings(self):
        """업그레이드 건물: (번호, 왼쪽 위 타일 x, y, 가로, 세로). 자리마다 yard 에서 오른쪽으로 늘어놓는다."""
        for lane in self.lanes:
            x, y = lane["yard"]
            for lab in self.labs:
                number, wide, high = LABS[lab]
                yield number, x, y, wide, high
                x += wide + 1
                if lab == 13:
                    yield PYLON, x, y, 2, 2
                    x += 3

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인, 무적)."""
        out = []

        def put(number, x, y, owner, still=False):
            out.append((number, round(x * 32), round(y * 32), owner, still))
        cx, cy = self.hall["coins"]
        for p in self.seats:
            put(START, cx, cy, p)
            put(self.starter["id"], cx - 1.5 + p % 2 * 3, cy - 2.6 + (p - 1) // 2, p)
            for y in range(5, self.high, 12):          # 맵을 다 보여 준다. 서로의 레인을 보며 돕는 놀이다
                for x in range(5, self.wide, 12):
                    put(REVEALER, x, y, p)
        row = list(self.buildings())
        for i, (number, x, y, wide, high) in enumerate(row):
            put(number, x + wide / 2, y + high / 2, i // (len(row) // len(self.lanes)) + 1, True)
        draws = iter(DRAW_SIGNS)
        put(START_PAD, *self.hall["start"], 12, True)
        for p in self.pads:
            x, y = p["at"]
            dx, dy = p.get("sign", self.hall.get("sign", [0, -2]))
            put(PAD, x, y, 12, True)
            number = (next(draws) if p["gives"] == "draw" else SIGNS[p["gives"]] if p["gives"] != "unit"
                      else self.caster["id"] if p["unit"] == "caster" else self.guns[p["unit"]]["id"])
            put(number, x + dx, y + dy, 12, True)
        for p in self.seats:
            put(START, *self.lanes[p - 1]["spawn"], p + 4)
        if len(self.seats) < 4:
            put(START, *self.lanes[0]["spawn"], 8)
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        for unit, x, y, owner in self.extra["units"]:
            number = ids.get(unit, unit)
            if not isinstance(number, int):
                raise RecipeError(f"더할 유닛을 모르겠습니다: {unit}")
            put(number, x, y, owner, owner == 12)
        return out

    # --- 트리거 ---

    def triggers(self):
        out, eco, t, me = [], self.eco, self.text, "Current Player"
        humans = ", ".join(f'"Player {p}"' for p in self.seats)
        lanes = ", ".join(f'"Player {p + 4}"' for p in self.seats)
        coin, starter = self.name(self.coin["id"]), self.name(self.starter["id"])
        count = len(self.steps)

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

        def lives(how, n):
            return [put(MASTER, LIVES, how, n)] + [f'Set Score("Player {q}", {how}, {n}, Custom)' for q in self.seats]

        def bring(player, unit, place, how, n):
            return f'Bring("{player}", "{unit}", "{place}", {how}, {n})'
        started = "Elapsed Time(At least, 5)"

        # 사람: 시작
        add(humans, ["Always()"], [put(me, HERE_NOW, "Set To", 24)], keep=True)
        for p in self.seats:
            others = [q for q in self.seats if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("Player {q}", Enemy)' for q in range(5, 9)]
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + ['Center View("coins")', f'Create Unit("{me}", "{coin}", {eco["start_coins"]}, "coins")']
                + lives("Add", eco["lives"])
                + [f'Set Mission Objectives("{self.line(t["objectives"])}")', "Leaderboard Computer Players(disabled)",
                   f'Leader Board Points("{self.line(t["board"])}", Custom)', show(t["start"])])
        # 사람: 끝. 진 단계를 알려 준다
        for i in range(count + 2):
            add(humans, [started, have(MASTER, LIVES, "At most", 0), have(MASTER, STEP, "Exactly", i)],
                [show(t["defeat"], step=min(max(i, 1), count)), "Defeat()"])
        add(humans, [started, have(MASTER, STEP, "Exactly", count + 1), have(MASTER, LIVES, "At least", 1)]
            + [have(f"Player {q + 4}", CLEAR, "At least", 1) for q in self.seats], [show(t["victory"]), "Victory()"])
        # 사람: 시작 발판. 누구든 올리면 적이 나오고, 아무도 안 올리면 준비 시간이 끝날 때 나온다
        add(humans, [bring(me, starter, "start", "At least", 1)], [put(MASTER, GO, "Set To", 1)])
        add(humans, [have(MASTER, STEP, "At least", 1)], [f'Remove Unit("{me}", "{starter}")', show(t["begin"])])
        # 사람: 하나 잡으면 가스 1, 가스가 차면 코인 1. 레인마다 적의 주인이 달라 죽음 수가 곧 그 레인에서 잡은 수다
        for p in self.seats:
            for f in self.foes.values():
                for n in (8, 4, 2, 1):
                    add(f"Player {p}", [have(f"Player {p + 4}", self.name(f["id"]), "At least", n)],
                        [put(f"Player {p + 4}", self.name(f["id"]), "Subtract", n), f'Set Resources("{me}", Add, {n}, gas)'], keep=True)
        add(humans, [f'Accumulate("{me}", At least, {eco["kills_per_coin"]}, gas)', bring(me, coin, "coins", "At most", CROWD - 1)],
            [f'Set Resources("{me}", Subtract, {eco["kills_per_coin"]}, gas)', f'Create Unit("{me}", "{coin}", 1, "coins")'], keep=True)
        # 사람: 발판. 코인을 값만큼 올리면 코인이 사라지고 물건을 받는다
        add(humans, [have(me, QUIET, "At least", 1)], [put(me, QUIET, "Subtract", 1)], keep=True)
        hush = put(me, QUIET, "Set To", cycles(6))
        draws = 0
        for i, pad in enumerate(self.pads, 1):
            cost, spot, kind = self.price(pad), f"pad{i}", pad["gives"]
            on = bring(me, coin, spot, "At least", cost)
            pay = f'Remove Unit At Location("{me}", "{coin}", {cost}, "{spot}")'
            if cost > 1:
                add(humans, [bring(me, coin, spot, "At least", 1), bring(me, coin, spot, "At most", cost - 1), have(me, QUIET, "Exactly", 0)],
                    [show(t["poor"], coins=cost), hush], keep=True)
            if kind == "unit":
                row = self.caster if pad["unit"] == "caster" else self.guns[pad["unit"]]
                for p in self.seats:
                    room = f'"{p} court"'
                    add(f"Player {p}", [on, f'Bring("{me}", "Men", {room}, At least, {CROWD})', have(me, QUIET, "Exactly", 0)],
                        [show(t["crowded"]), hush], keep=True)
                    add(f"Player {p}", [on, f'Bring("{me}", "Men", {room}, At most, {CROWD - 1})'],
                        [pay, f'Create Unit with Properties("{me}", "{self.name(row["id"])}", 1, {room}, {1 + (row is self.caster)})'], keep=True)
            elif kind == "minerals":
                n = cost * eco["minerals_per_coin"]
                add(humans, [on, have(me, QUIET, "Exactly", 0)], [show(t["minerals"], amount=n), hush], keep=True)
                add(humans, [on], [pay, f'Set Resources("{me}", Add, {n}, ore)'], keep=True)
            elif kind == "lives":
                add(humans, [on, have(MASTER, STOCK, "At most", pad["amount"] - 1), have(me, QUIET, "Exactly", 0)],
                    [show(t["sold_out"]), hush], keep=True)
                add(humans, [on, have(MASTER, STOCK, "At least", pad["amount"])],
                    [pay, put(MASTER, STOCK, "Subtract", pad["amount"]), *lives("Add", pad["amount"]),
                     show(t["lives"], amount=pad["amount"])], keep=True)
            elif kind == "energy":
                add(humans, [on, f'Command("{me}", "{self.name(self.caster["id"])}", At least, 1)'],
                    [pay, f'Modify Unit Energy("{me}", "{self.name(self.caster["id"])}", 100, 0, "Anywhere")', show(t["energy"])], keep=True)
            else:
                draws += 1
                self._draw(add, show, put, have, bring, lives, humans, pad, draws, on, pay, t)
        # 사람: 안내
        add(humans, [f"Elapsed Time(At least, {max(8, eco['ready'] // 4)})"], [show(t["tip_place"])])
        add(humans, [have(MASTER, STEP, "At least", 2)], [show(t["tip_upgrade"])])
        met = set()
        for i, (key, hp, _seconds, _gap) in enumerate(self.steps, 1):
            text = [show(t["step"], step=i, foe=self.foes[key]["label"], hp=hp)]
            if key not in met:
                text.append(show(next(s["news"] for s in self.data["stages"] if s["id"] == key)))
                met.add(key)
            add(humans, [have(MASTER, STEP, "Exactly", i)], text + ([show(t["last"])] if i == count else []))
        add(humans, [have(MASTER, LEAKED, "At least", 1)], [show(t["leak"])])
        for left in (10, 5):
            add(humans, [started, have(MASTER, LIVES, "At most", left), have(MASTER, LIVES, "At least", 1)], [show(t["low"], left=left)])

        # 적: 동맹, 라이프 재고, 준비 시간
        stock = sum(p["stock"] for p in self.pads if p["gives"] == "lives")
        for q in {p + 4 for p in self.seats} | {8}:
            add(f"Player {q}", ["Always()"],
                [f'Set Alliance Status("Player {p}", Enemy)' for p in self.seats]
                + [f'Set Alliance Status("Player {o}", Ally)' for o in range(5, 9) if o != q]
                + ([f"Set Countdown Timer(Set To, {scmap.game_ticks(eco['ready'])})", put(MASTER, STOCK, "Set To", stock)] if q == 8 else []))
        # 적: 난이도 시계. 같은 적이 점점 단단해지다가 다음 적으로 바뀐다. 끊기지 않는다
        add(MASTER, [have(MASTER, STEP, "Exactly", 0), have(MASTER, GO, "At least", 1), "Elapsed Time(At least, 3)"],
            ["Set Countdown Timer(Set To, 0)"])
        for i in range(count + 1):
            seconds = self.steps[i][2] if i < count else 0
            add(MASTER, ["Elapsed Time(At least, 4)", "Countdown Timer(At most, 0)", have(MASTER, STEP, "Exactly", i)],
                [put(MASTER, STEP, "Set To", i + 1)] + ([f"Set Countdown Timer(Set To, {scmap.game_ticks(seconds)})"] if seconds else []))
        for p in self.seats:
            foe = f"Player {p + 4}"
            # 사람이 없는 레인은 비운다. 도중에 나간 자리도 같다
            add(foe, [f'Deaths("Player {p}", "{HERE_NOW}", At least, 1)'], [put(f"Player {p}", HERE_NOW, "Subtract", 1)], keep=True)
            add(foe, ["Elapsed Time(At least, 3)", have(f"Player {p}", HERE_NOW, "Exactly", 0)],
                [put(foe, LANE_WAIT, "Set To", 24), f'Remove Unit("{foe}", "Men")'], keep=True)
        add(lanes, [have(me, LANE_WAIT, "At least", 1)], [put(me, LANE_WAIT, "Subtract", 1)], keep=True)
        add(lanes, [have(me, SWEEP, "At least", 1)], [put(me, SWEEP, "Subtract", 1)], keep=True)
        for p in self.seats:
            foe = f"Player {p + 4}"
            for i, (key, hp, _seconds, gap) in enumerate(self.steps, 1):
                add(foe, [have(MASTER, STEP, "Exactly", i), have(foe, LANE_WAIT, "Exactly", 0)],
                    [f'Create Unit with Properties("{foe}", "{self.name(self.foes[key]["id"])}", 1, "{p} spawn", {self.slots[hp]})',
                     f'Order("{foe}", "Men", "{p} spawn", "{p} exit", move)', put(foe, LANE_WAIT, "Set To", cycles(gap))], keep=True)
            # 길은 게임이 스스로 찾는다. 엉켜서 멈춘 적이 있을 수 있어 2초마다 다시 보낸다
            add(foe, [have(foe, SWEEP, "Exactly", 0)],
                [f'Order("{foe}", "Men", "Anywhere", "{p} exit", move)', put(foe, SWEEP, "Set To", cycles(2))], keep=True)
            add(foe, [bring(foe, "Men", f"{p} exit", "At least", 1)],
                [f'Remove Unit At Location("{foe}", "Men", 1, "{p} exit")', *lives("Subtract", 1), put(MASTER, LEAKED, "Set To", 1)], keep=True)
        add(lanes, [have(MASTER, STEP, "Exactly", count + 1), f'Command("{me}", "Men", At most, 0)'], [put(me, CLEAR, "Set To", 1)])
        if self.extra_triggers.strip():
            out.append(self.fill(self.extra_triggers, quotes=True).strip().strip("/-").strip())
        out += scmap.hyper_triggers(MASTER)
        return scmap.TRIGGER_SEP.join(out)

    def _draw(self, add, show, put, have, bring, lives, humans, pad, number, on, pay, t):
        """뽑기: 코인을 걷고 스위치를 흩은 다음 바로 뒤 트리거들이 결과를 준다. 같은 바퀴 안에서 끝나 사람끼리 섞이지 않는다."""
        me, switches = "Current Player", int(math.log2(len(pad["prizes"])))
        # 유닛이 나올 자리가 차 있으면 받지 않는다
        for p in self.seats:
            free = f'Bring("{me}", "Men", "{p} court", At most, {CROWD - 1})'
            add(f"Player {p}", [on, free], [pay, put(me, DRAW, "Set To", number)]
                + [f'Set Switch("Switch {i}", randomize)' for i in range(1, switches + 1)], keep=True)
            add(f"Player {p}", [on, f'Bring("{me}", "Men", "{p} court", At least, {CROWD})', have(me, QUIET, "Exactly", 0)],
                [show(t["crowded"]), put(me, QUIET, "Set To", cycles(6))], keep=True)
        for bits, prize in enumerate(pad["prizes"]):
            mine = [have(me, DRAW, "Exactly", number)] + [f'Switch("Switch {i + 1}", {"set" if bits >> i & 1 else "not set"})' for i in range(switches)]
            done = put(me, DRAW, "Set To", 0)
            if not prize:
                add(humans, mine, [show(t["blank"]), done], keep=True)
            elif prize[0] == "minerals":
                add(humans, mine, [f'Set Resources("{me}", Add, {prize[1]}, ore)', show(t["minerals"], amount=prize[1]), done], keep=True)
            elif prize[0] == "lives":
                add(humans, mine, [*lives("Add", prize[1]), show(t["lives"], amount=prize[1]), done], keep=True)
            else:
                gun = self.guns[prize[0]]
                for p in self.seats:
                    add(f"Player {p}", mine, [f'Create Unit with Properties("{me}", "{self.name(gun["id"])}", {prize[1]}, "{p} court", 1)',
                                              show(t["won"], unit=gun["label"], amount=prize[1]), done], keep=True)

    def briefing(self):
        return scmap.briefing_text([self.line(x) for x in self.text["briefing"]], self.line(self.text["objectives"]),
                                   6500, [(self.name(next(iter(self.guns.values()))["id"]), 0)])

    # --- 표 ---

    def definitions(self):
        """유닛 번호 → 능력치와 무기 {무기: (피해, 한 단계마다)}."""
        out = {}
        for g in self.guns.values():
            for i in self.parts(g["id"]):
                out[i] = {"hp": 300, "armor": 0, "weapons": dict.fromkeys(self.weapons(g["id"]), (g["damage"], g["plus"]))}
        for f in self.foes.values():
            for i in self.parts(f["id"]):          # 적은 싸우지 않고 걷기만 한다. 사람 유닛은 무적이라 피해가 뜻이 없다
                out[i] = {"hp": f["hp"], "armor": f["armor"], "weapons": dict.fromkeys(self.weapons(f["id"]), (1, 0))}
        if self.caster:
            out[self.caster["id"]] = {"hp": 300, "armor": 0, "weapons": {STORM_WEAPON: (self.caster["storm"], 0),
                                                                         **dict.fromkeys(self.weapons(self.caster["id"]), (1, 0))}}
        for row in (self.coin, self.starter):
            out[row["id"]] = {"hp": 300, "armor": 0, "weapons": dict.fromkeys(self.weapons(row["id"]), (1, 0))}
        return out


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, d):
    """유닛 배치, 능력치, 업그레이드, 프리셋을 채운다. 버튼은 모두 막고 쓰는 것만 연다. 나머지 섹션은 건드리지 않는다."""
    table = dict((name, body) for name, body in sections)
    unix = table["UNIx"]
    for number, row in d.definitions().items():
        unix[number] = 0
        struct.pack_into("<I", unix, 228 + number * 4, row["hp"] * 256)
        struct.pack_into("<H", unix, 228 * 5 + number * 2, 0)
        unix[228 * 7 + number] = row["armor"]
        struct.pack_into("<H", unix, 228 * 8 + number * 2, round(FRAMES))
        struct.pack_into("<H", unix, 228 * 10 + number * 2, 0)
        struct.pack_into("<H", unix, 228 * 12 + number * 2, 0)
        for gun, (damage, plus) in row["weapons"].items():
            struct.pack_into("<H", unix, 228 * 16 + gun * 2, damage)
            struct.pack_into("<H", unix, 228 * 16 + 260 + gun * 2, plus)
    puni, pupx, upgx, ptex, tecx = (table[n] for n in ("PUNI", "PUPx", "UPGx", "PTEx", "TECx"))
    puni[228 * 12:228 * 13] = bytes(228)
    puni[228 * 13:] = b"\1" * (228 * 12)
    # 공격 업그레이드만 연다. 사거리 업그레이드는 다 된 채로 시작한다
    ready = {g["start_upgrade"] for g in d.guns.values() if "start_upgrade" in g}
    for i in range(61):
        pupx[61 * 24 + i] = d.up["top"] if i in d.labs else int(i in ready)
        pupx[61 * 25 + i] = d.up["start"] if i in d.labs else int(i in ready)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    for i in d.labs:
        upgx[i] = 0
        for k, value in enumerate((d.up["minerals"], d.up["more"], 0, 0, 0, 0)):      # 미네랄, 오르는 값, 가스, 오르는 값, 시간, 오르는 값
            struct.pack_into("<H", upgx, 62 + 122 * k + i * 2, value)
    for i in range(44):
        ptex[44 * 24 + i] = ptex[44 * 25 + i] = int(i == STORM and bool(d.caster))
    ptex[44 * 26:] = b"\1" * (44 * 12)
    if d.caster:
        tecx[STORM] = 0
        struct.pack_into("<H", tecx, 44 + 44 * 6 + STORM * 2, d.caster["energy"])
    # 프리셋 1: 무적, 2: 무적에 마나 가득, 3부터: 적의 체력(%)
    rows = {1: (16, 0, 100, 0, 16), 2: (16, 8, 100, 100, 16), **{slot: (0, 2, hp, 100, 0) for hp, slot in d.slots.items()}}
    for slot, (special, known, hp, energy, flags) in rows.items():
        struct.pack_into("<HHBBBBIHHI", table["UPRP"], (slot - 1) * 20, special, known, 0, hp, 100, energy, 0, 0, flags, 0)
        table["UPUS"][slot - 1] = 1
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16 * still,
                    3 if unit in (START, REVEALER) else 7, owner - 1, 100, 100, 100, 0, 0, 0, 16 * still, 0)
        for n, (unit, x, y, owner, still) in enumerate(d.units()))


# --- 만들기 ---

def artist(d):
    """설계의 지형 파일을 읽는다. draw(cli, design) 하나만 있으면 된다."""
    path = os.path.join(d.home, d.data["map"]["draw"])
    if not os.path.exists(path):
        raise RecipeError(f"지형 파일이 없습니다: {path}")
    spec = importlib.util.spec_from_file_location("design_map", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def draw(d, work):
    """땅을 그리고 잰다. 잰 것이 못 쓸 땅이면 까닭을 알리고 멈춘다."""
    os.environ["SPLASH_SEED"] = str(d.data["map"].get("seed", 1))       # 같은 설계는 늘 같은 땅이 되게 한다
    cli = scmap.new_map(work, d.wide, d.high, d.tileset, d.data["map"]["base"], melee=False, install=install())
    artist(d).draw(cli, d)
    cli._tile_grid = None
    land = field.Field(cli, d)
    if land.faults:
        raise RecipeError("지형을 고쳐야 합니다:\n- " + "\n- ".join(land.faults))
    keep = {c for part in (*land.courts, *land.roads) for c in part}
    spots = [d.hall["coins"], d.hall["start"]] + [p["at"] for p in d.pads]
    keep |= {(x, y) for x in range(round(min(a for a, _b in spots)) - 5, round(max(a for a, _b in spots)) + 6)
             for y in range(round(min(b for _a, b in spots)) - 5, round(max(b for _a, b in spots)) + 4)}
    for _n, x, y, wide, high in d.buildings():
        keep |= {(int(x) + a, int(y) + b) for a in range(-1, int(wide) + 1) for b in range(-1, int(high) + 1)}
    if field.scatter(cli, land, d.data["map"].get("doodads", 100), keep):
        land = field.Field(cli, d)
        if land.faults:
            raise RecipeError("두대드를 놓은 뒤 지형이 달라졌습니다:\n- " + "\n- ".join(land.faults))
    return cli, land


def build(d, out, check=True):
    """맵을 만든다. check 이면 최소 품질에 못 미치는 설계를 까닭과 함께 거절하고 맵을 남기지 않는다."""
    import balance
    work = os.path.abspath(out) + f".making{os.getpid()}.scx"
    chk = work + ".chk"
    try:
        cli, land = draw(d, work)
        report, wrong = balance.judge(d, land) if check else ({}, [])
        if wrong:
            raise RecipeError("최소 품질에 못 미칩니다:\n- " + "\n- ".join(wrong))
        cli.set_map_name(d.fill(d.text["title"]), d.fill(d.text["description"]))
        scmap.setup_usemap_players(cli, len(d.lanes), sorted({p + 4 for p in d.seats} | {8}), "terran", "zerg")
        for number, name in enumerate(d.text["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", d.fill(name), "--random-allies", "off")
        for name, (x0, y0, x1, y1) in d.locations().items():
            cli.edit("location", "add", work, str(x0), str(y0), str(x1), str(y1), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, install())
        for name, shown in d.names().items():
            cli.edit("unitdef", "set", work, name, "--name", shown)
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, d)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        cli.apply_triggers(d.triggers())
        cli.apply_briefing(d.briefing())
        os.replace(work, out)
        return land, report
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


ASK = """설계 파일(--design)이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다. 아래를 정해 설계를 적어 주세요.
NOTES.md 의 '새 맵을 설계하는 순서'에 고를 폭과 확인하는 법이 있습니다.

 1. 컨셉: 어디에서 무엇을 막는가, 제목, 말투
 2. 구도: 맵 크기, 타일셋, 레인 수(1~4), 레인·뜰·건물을 어디에 두는가
 3. 미로: 길이 터를 어떻게 감고 도는가, 터에서 길이 얼마나 닿는가
 4. 유닛: 어떤 계열을 팔고 저마다 무엇에 강한가 (공격 업그레이드 두 갈래 넘게)
 5. 적: 어떤 차례로 나오고 저마다 무엇에 약한가, 단계마다 얼마나 단단해지는가
 6. 뜰: 발판의 값, 라이프, 뽑기 상품
 7. 글: 제목, 브리핑, 목표, 안내"""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON")
    p.add_argument("--swap", action="append", default=[], metavar="이름=유닛", help="설계의 이름표에 다른 유닛을 넣는다. 힘은 비슷하게 맞춘다")
    p.add_argument("--extra", help="더할 로케이션과 유닛을 적은 JSON")
    p.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 최소 품질만 확인한다")
    p.add_argument("--list-units", action="store_true", help="고를 수 있는 유닛을 보여 준다")
    args = p.parse_args()
    if args.list_units:
        stats = unit_table()
        for group, what in (("guns", "사는 유닛 (units)"), ("casters", "스톰 유닛 (caster)"), ("foes", "적 (stages 의 foe)"), ("coins", "코인 (coin)")):
            print(what)
            for row in load(os.path.join(HERE, "data", "units.json"))[group]:
                print("", row["id"], row["label"], stats[str(row["id"])]["name"], sep="\t")
        return
    if not args.design:
        raise SystemExit(ASK)
    if not args.check and not (args.out or "").lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if any("=" not in s for s in args.swap):
        raise RecipeError("--swap 은 이름=유닛 으로 적어 주세요. 예: --swap rifle=히드라")
    more = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            more = f.read()
    d = Design(unit_table(), args.design, dict(s.split("=", 1) for s in args.swap), more,
               load(args.extra) if args.extra else None)
    if args.check:
        import balance
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            _cli, land = draw(d, os.path.join(folder, "t.scx"))
        report, wrong = balance.judge(d, land)
        print("\n".join(report["lines"]))
        if wrong:
            raise RecipeError("최소 품질에 못 미칩니다:\n- " + "\n- ".join(wrong))
        return
    _land, report = build(d, args.out)
    print("\n".join(report["lines"]))
    print("→", args.out)


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
