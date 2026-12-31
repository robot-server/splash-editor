"""약한 유닛 몇 기로 시작해 적 건물을 하나씩 부수며 밀고 나가는 맵의 기본 골격. 1~5인용.

    python3 recipe.py --design 내설계.json out.scx [--unit 드라군] [--options 조각.json] [--extra 더얹을것.json] [--extra-triggers 내트리거.txt]
    python3 recipe.py --design 내설계.json --check      맵을 만들지 않고 설계만 잰다

규칙과 트리거와 검사는 여기에 있고, 맵의 내용(방, 길, 적, 수치, 글)은 모두 설계 파일에서 온다.
설계를 어떻게 짜는지는 NOTES.md 에 있다. SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(설치 폴더)이 필요하다.
"""
import argparse
import copy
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
import form      # noqa: E402
import scmap     # noqa: E402
import terrain   # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402

FOE, NEUTRAL = 8, 12
AID = 100                         # 밖에 서 있는 메딕이 한 번 고쳐 줄 때마다 받는 점수
CYCLE = 1.26                      # 하이퍼 트리거 없이 트리거가 한 바퀴 도는 초
FRAMES = 1000 / 42                # 1초의 프레임 수(Fastest)
DISTINCT = 2                      # 둘째 병종은 하는 일이 이만큼은 달라야 한다
START_LEVEL, TOP_LEVEL = 0, 255   # 0단계에서 시작한다. 2·3단계가 요구하는 건물은 kit 에 넣어 마당에 놓는다
MULTIPLY = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}   # 공격 형태 → 소·중·대형
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로")}
DING = r"sound\\Misc\\PRescue.wav"                     # 스타에 원래 있는 소리
# 죽음 수를 변수로 쓴다. 게임은 빈 자리와 나간 사람 자리의 Set Deaths 를 조용히 무시한다. 그래서 모두가 보는 값은 늘 있는 적(Player 8) 칸에만 두고,
# 사람 칸에는 자기만 쓰는 IDLE 하나를 둔다
COLOR = re.compile(r"\\x([0-9A-Fa-f]{2})|([\x01-\x08\x0b-\x1f])")      # 글 속의 색: 이스케이프로 적은 것과 코드 그대로인 것
IDLE = "Disruption Web"                                # 사람 칸: 부대도 돈도 없이 지난 바퀴 수
ALIVE, DONE = "Scanner Sweep", "Cantina (Unused)"      # 버티는 사람이 있으면 1 이상 / 보스를 잡으면 1
# 자리마다 하나, 건물마다 하나, 보스에 하나를 여기서 앞에서부터 나눠 준다(Plan.hold). 죽음 수가 저절로 오르지 않는 것들이고, 맵에 놓은 것은 건너뛴다
# "Unused Zerg Building 2"(153)는 splash-cli 가 145로 읽어 다른 변수와 겹치므로 넣지 않는다
SPARE = ("Dark Swarm", "Cave-in (Unused)", "Ruins (Unused)", "Cave (Unused)", "Repair Bay (Unused)", "Mining Platform (Unused)",
         "Khadarin Crystal Formation (Unused)", "Starbase (Unused)", "Mercenary Gunship (Unused)", "Cargo Ship (Unused)",
         "Independent Command Center (Unused)", "Independent Starport (Unused)", "Independent Jump Gate (Unused)", "Floor Hatch (Unused)",
         "Unused Zerg Building 1", "Unused Protoss Building 1", "Unused Protoss Building 2",
         "Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door", "Floor Missile Trap", "Floor Gun Trap",
         "Left Wall Missile Trap", "Left Wall Flame Trap", "Right Wall Missile Trap", "Right Wall Flame Trap", "Zerg Marker", "Terran Marker",
         "Protoss Marker", "Young Chrysalis", "Psi Emitter", "Data Disc", "Khaydarin Crystal", "Mineral Cluster Type 1", "Mineral Cluster Type 2",
         "Protoss Vespene Gas Orb Type 1", "Protoss Vespene Gas Orb Type 2", "Zerg Vespene Gas Sac Type 1", "Zerg Vespene Gas Sac Type 2",
         "Terran Vespene Gas Tank Type 1", "Terran Vespene Gas Tank Type 2")
SPOTS = {"producer": (0, 0), "forge": (5, 0), "kit": ((0, 4), (6, 4), (6, 2)), "supply": (3, 4)}          # 마당(10×7) 안 건물 자리
PACKED = {"producer": (0, 0), "forge": (4, 0), "kit": ((7, 0), (0, 4), (6, 4)), "supply": (7, 2)}         # 큰 건물이 넷이면 이렇게 놓는다
PADS = {"exchange": "Terran Beacon", "elite": "Protoss Beacon", "heal": "Terran Flag Beacon"}
KEEPERS = {"exchange": "Terran Ghost", "heal": "Terran Medic"}      # 구역을 나눈 설계는 비콘 대신 사람이 서 있다
COURIER, MAILBOX, WARP = "Terran Civilian", "Zerg Beacon", "Warp Gate"
COMMANDER = "Alexei Stukov (Ghost)"           # 영웅 단계(options.ranks)를 켜면 시작 구역에 한 명 더 서 있다
KIN = ("id", "elite", "apex")                 # 싸우는 우리 유닛
NEEDS = ("concept", "players", "size", "land", "rooms", "home", "hero", "healer", "elite", "upgrade", "start_ore", "exchange",
         "foes", "nests", "final", "boss", "names", "texts")
OPTIONAL = {"unit": "마린", "posts": [], "raids": [], "traps": [], "hordes": [], "clutter": [], "aid": [], "base": None, "mail": None, "warp": None, "party": 3, "scale": 0, "special": {"price": 0, "seconds": 20},
            "difficulty": {}, "options": {}}
ASK = """설계 파일이 없어 맵을 만들지 않았습니다. 레시피는 골격이고 맵의 내용은 그때마다 새로 짭니다.
NOTES.md 의 "새 맵을 설계하는 순서"를 따라 아래를 정해 JSON 으로 적고 --design 으로 주세요.
  1. concept          어떤 상황인가 한 문장, players 몇 명까지
  2. size, land       맵 크기, 타일셋, 벽과 바닥, 무늬
  3. rooms, home      본진에서 마지막 방까지 방과 길, 막아 둘 길(lock), 본진 안 자리
  4. nests, foes      부술 건물(8채 이상)과 거기서 쏟아질 적, 처음부터 적을 보내는 건물
  5. posts·traps·raids 지키는 적, 숨어 있는 적, 본진에 갑자기 나타나는 적
  6. final, boss      마지막 건물과 최종 보스
  7. hero·healer·elite·upgrade·exchange  키우는 유닛의 값과 점수를 돈으로 바꾸는 비율
  8. names, texts     이름과 안내문
examples/ 의 설계는 꼴을 보는 예시입니다. 베껴서 조금 고치지 말고 새로 짜세요."""


class RecipeError(Exception):
    pass


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise RecipeError(f"{path} 파일을 읽지 못했습니다: {e}")


def roster():
    return load(os.path.join(HERE, "data", "units.json"))


def particle(word, pair):
    last = word[-1] if word else ""
    final = "013678".find(last) >= 0 if last.isdigit() else 0
    if not last.isdigit():
        code = ord(last) - 0xAC00 if last else -1
        final = code % 28 if 0 <= code < 11172 else 0
    rieul = last in "178" if last.isdigit() else final == 8
    return pair[0] if final and not (pair[0] == "으로" and rieul) else pair[1]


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


def merge(design, extra):
    """설계에 더 얹는다. 목록에는 뒤에 붙이고, 나머지는 덮어쓴다."""
    out = copy.deepcopy(design)
    for key, value in extra.items():
        if isinstance(value, list) and isinstance(out.get(key), list):
            out[key] += value
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        else:
            out[key] = value
    return out


def with_options(design, piece):
    """설계의 options 를 조각 파일의 것으로 바꾼다. 조각에는 options 와 메모(_ 로 시작)만 있어야 한다."""
    design = load(design)
    if piece:
        part = load(piece)
        odd = [k for k in part if k != "options" and not k.startswith("_")]
        if odd or "options" not in part:
            raise RecipeError(f"{piece} 에는 options 만 적으세요." + (f" 모르는 칸: {', '.join(odd)}" if odd else ""))
        design["options"] = part["options"]
    return design


class Plan:
    """설계와 옵션으로 맵 내용을 정한다. 게임 파일은 stats 로만 받는다."""

    def __init__(self, stats, design, unit=None, extra=None, extra_triggers=None, loose=False):
        self.stats, self.roster = stats, roster()
        self.ids = {s["name"]: int(i) for i, s in stats.items()}
        design = load(design) if isinstance(design, str) else design
        extra = load(extra) if isinstance(extra, str) else dict(extra or {})
        self.extra = {k: extra.pop(k, d) for k, d in (("locations", {}), ("units", []), ("triggers", []))}
        self.extra_names = extra.pop("unit_names", {})
        if extra_triggers:
            with open(extra_triggers, encoding="utf-8") as f:
                self.extra["triggers"] = self.extra["triggers"] + [f.read().strip()]
        d = merge({**OPTIONAL, **design}, extra)
        missing = [k for k in NEEDS if k not in d]
        unknown = [k for k in d if k not in (*NEEDS, *OPTIONAL) and not k.startswith("_")]
        if missing or unknown:
            raise RecipeError("설계에 " + ", ".join([f"{k} 항목이 없습니다" for k in missing] + [f"모르는 항목 {k} 가 있습니다" for k in unknown]))
        bad = form.wrong(d)
        if bad:
            raise RecipeError(f"설계에 고칠 칸이 {len(bad)}개 있습니다. 칸의 뜻은 --form 으로 봅니다.\n  " + "\n  ".join(bad[:12]))
        self.d = d
        self.seats = range(1, d["players"] + 1)
        self.scale, self.party = bool(d["scale"]), min(d["party"], d["players"])          # party 는 적의 수를 맞춘 사람 수
        self.size, self.rooms = d["size"], {r["id"]: r for r in d["rooms"]}
        if d["land"]["tileset"] not in terrain.TILESETS:
            raise RecipeError(f"타일셋은 {', '.join(terrain.TILESETS)} 가운데서 고르세요.")
        self.tileset = terrain.TILESETS.index(d["land"]["tileset"])
        self.home = d["home"]
        self.hero = self.scaled(self.find(unit or d["unit"]))
        self.switched = bool(unit) and self.find(unit)["id"] != self.find(d["unit"])["id"]
        self.second = self.pair(d["options"]["second"]) if d["options"].get("second") else None
        self.ranks, self.crowd, self.levels, self.gift = (d["options"].get(k) for k in ("ranks", "crowd", "levels", "gift"))
        if self.ranks:
            top = self.roster["apex"].get(str(self.hero["id"]))
            if not top:
                raise RecipeError(f"{self.hero['label']} 은 공·방업을 함께 받는 더 센 영웅이 없어 영웅 단계(options.ranks)를 켤 수 없습니다.")
            self.hero["apex"], self.hero["apex_label"] = top[0], top[1] if self.switched else self.ranks.get("name", top[1])
        self.squads = [self.hero] + ([self.second] if self.second else [])
        self.sheds = self.depots()
        for u in self.squads:
            u["cap"] = self.room(u)
        self.taken, self.moved = set(), {}          # 유닛을 바꾸느라 새로 쓴 적 / 건물 → 바뀐 건물
        self.foes = {k: self.foe(k, dict(v)) for k, v in d["foes"].items()}
        self.nests = [self.nest(dict(n)) for n in d["nests"]]
        self.order = {n["id"]: i for i, n in enumerate(self.nests)}
        self.boss = d["boss"]
        names = {k: v for k, v in d["names"].items() if not (self.switched and k in ("hero", "elite", "healer"))}
        self.names_ = {"hero": self.hero["label"], "elite": self.hero["elite_label"], "healer": self.hero["healer_label"], **names}
        if self.second:
            self.names_.update({"second": self.second["label"], "second_elite": self.second["elite_label"], "second_role": self.second["role"]})
        if self.ranks:
            self.names_.update(apex=self.hero["apex_label"], rank_pad=self.ranks["keeper"])
        import rules
        self.refused = ""
        try:
            rules.structure(self)
        except RecipeError as e:
            if not loose:
                raise
            self.refused = str(e)

    # --- 유닛 ---

    def find(self, word):
        """번호, 영문 이름, 한국어 이름(앞부분만 적어도 된다)으로 키울 유닛을 찾는다."""
        key = str(word).strip().lower().replace(" ", "")

        def names(number, label):
            full = self.name(number)
            return [n.lower().replace(" ", "") for n in (str(number), label, full, full.split(" ", 1)[-1])]
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            for row in self.roster["heroes"]:
                if any(test(n) for n in names(row["id"], row["label"])):
                    return row
        for group in self.roster["blocked"]:
            known = [n.lower().replace(" ", "") for n in group["names"]] + [n for i in group["ids"] for n in names(i, "-")]
            if key and any(n.startswith(key) for n in known):
                raise RecipeError(f"'{word}' 유닛은 키울 수 없습니다. {group['why']}.")
        raise RecipeError(f"'{word}' 유닛을 모르겠습니다. --list-units 로 고를 수 있는 유닛을 보세요.")

    def name(self, number):
        return self.stats[str(number)]["name"]

    def number(self, unit):
        if unit not in self.ids:
            raise RecipeError(f"없는 유닛입니다: {unit} (영문 이름을 그대로 적으세요)")
        return self.ids[unit]

    def parts(self, number):
        s = self.stats[str(number)]
        return [s] + ([self.stats[str(s["subunit1"])]] if s["subunit1"] != 228 else [])

    def guns(self, number):
        """유닛이 쓰는 무기 번호."""
        return {p[k + "_weapon"] for p in self.parts(number) for k in ("ground", "air")} - {130}

    def gun(self, number):
        """땅을 때리는 무기가 든 줄. 없으면 None."""
        return next((p for p in self.parts(number) if p["ground_weapon"] < 130), None)

    def times(self, attacker, victim):
        return MULTIPLY.get(self.gun(attacker)["ground_dmg_type"], (1, 1, 1))[self.stats[str(victim)]["size"] - 1]

    def traits(self, number):
        """하는 일을 가르는 것들. 둘째 병종이 키우는 유닛과 겹치는지 본다."""
        gun, s = self.gun(number), self.stats[str(number)]
        rows = self.roster["heroes"] + self.roster["seconds"]
        return {"싸우는 거리": "붙어서" if gun["ground_range"] < 64 else "멀리서", "한꺼번에 맞는 수": "여럿" if gun["splash_outer"] else "하나",
                "공격 형태": {1: "폭발형", 2: "진동형"}.get(gun["ground_dmg_type"], "일반형"),
                "공중": "침" if any(p["air_weapon"] < 130 for p in self.parts(number)) else "못 침",
                "속도": next(r["speed"] for r in rows if r["id"] == number), "이름": s["name"]}

    def differs(self, a, b):
        """두 유닛이 하는 일에서 다른 것들의 이름."""
        one, two = self.traits(a), self.traits(b)
        out = [k for k in ("싸우는 거리", "한꺼번에 맞는 수", "공격 형태", "공중") if one[k] != two[k]]
        fast, slow = max(one["속도"], two["속도"]), min(one["속도"], two["속도"])
        return out + (["속도"] if fast >= 1.3 * slow else [])

    def pair(self, want):
        """둘째 병종. 키우는 유닛과 같은 건물에서 나오고 하는 일이 달라야 한다. --unit 으로 부대를 바꾸면 짝도 함께 바뀐다."""
        rows, h = self.roster["heroes"] + self.roster["seconds"], self.hero
        key = str(want["unit"]).strip().lower().replace(" ", "")

        def called(row, test):
            full = self.name(row["id"])
            return any(test(n.lower().replace(" ", "")) for n in (str(row["id"]), row["label"], full, full.split(" ", 1)[-1]))
        mate = next(r for r in rows if r["id"] == self.roster["partner"][str(h["id"])])
        row = next((r for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)) for r in rows if called(r, test)), None)
        if not row:
            self.find(want["unit"])          # 못 쓰는 유닛이면 여기서 까닭을 말한다
        moved = row is None or row["id"] == h["id"] or row["producer"] != h["producer"]
        if self.switched and moved:
            row = mate
        hint = f"{h['label']} 와 함께 쓸 수 있는 것은 {mate['label']} 입니다."
        if row["id"] == h["id"]:
            raise RecipeError(f"options.second.unit 이 키우는 유닛({h['label']})과 같습니다. {hint}")
        if row["producer"] != h["producer"]:
            raise RecipeError(f"options.second.unit 의 {row['label']} 은 {h['label']} 과 다른 건물에서 나와 함께 뽑을 수 없습니다. {hint}")
        apart = self.differs(h["id"], row["id"])
        if len(apart) < DISTINCT:
            raise RecipeError(f"options.second.unit 의 {row['label']} 은 {h['label']}·{h['elite_label']} 과 하는 일이 겹칩니다. 다른 점이 {len(apart)}가지뿐입니다"
                              f"({', '.join(apart) or '없음'}). 싸우는 거리·한꺼번에 맞는 수·공격 형태·공중·속도 가운데 {DISTINCT}가지는 달라야 고를 까닭이 있습니다. {hint}")
        s = self.scaled(row, {**want, "start": 1, "cap": self.d["hero"]["cap"]})
        need = self.roster["needs"].get(str(row["id"]))
        if need and need not in (h["producer"], h["forge"], *h["kit"]):
            h["kit"] = h["kit"] + [need]
        s["kit"], s["healer"] = h["kit"], h["healer"]
        s["upgrades"] = [i for i in s["upgrades"] if self.roster["upgrade_at"].get(str(i), h["kit"][0]) in h["kit"]]
        s["elite_values"], s["role"] = want["elite"], self.roster["roles"][str(row["id"])]
        if not (self.switched and moved):        # 바뀐 짝에는 설계의 이름과 글이 맞지 않는다
            s["role"] = want.get("role", s["role"])
            s["label"], s["elite_label"] = want.get("name", s["label"]), want["elite"].get("name", s["elite_label"])
        if s["elite_label"] == h["elite_label"]:          # 질럿과 드라군의 영웅은 둘 다 피닉스다
            s["elite_label"] = f"{s['label']} {s['elite_label']}"
        return s

    def scaled(self, row, d=None):
        """마린 기준으로 적힌 값을 고른 유닛에 맞춘다. 돈 1에 사는 체력과 초당 피해가 같게 한다."""
        d, h, size = d or self.d["hero"], dict(row), row["size"]
        speed = self.gun(row["id"])["ground_cooldown"] / self.gun(0)["ground_cooldown"]
        sizes = [self.times(row["id"], self.number(f["unit"])) for f in self.d["foes"].values()]
        hit = size * speed / row.get("hits", 1) / (sum(sizes) / len(sizes))
        # 붙어서 싸우는 유닛은 한꺼번에 다 때리지 못하는 대신 체력이 많다
        h.update(hp=round(d["hp"] * size * row["tough"]), hit=max(1, round(d["hit"] * hit)), bonus=max(1, round(d["bonus"] * hit)),
                 price=round(d["price"] * size * row.get("batch", 1)), seconds=d["seconds"] * size * row.get("batch", 1),
                 start=max(1, round(d["start"] / size)), cap=round(d["cap"] / size), base_armor=d.get("armor", 0))
        return h

    def unlike(self, a, b):
        """두 적이 얼마나 다른가. 점수 비율, 붙어 싸우는지, 여럿을 때리는지를 본다."""
        one, two = (self.stats[str(self.number(u))]["destroy_score"] for u in (a, b))
        x, y = (self.gun(self.number(u)) for u in (a, b))
        return abs(math.log(one / two)) + .7 * ((x["ground_range"] < 64) != (y["ground_range"] < 64)) + .7 * ((x["splash_outer"] > 0) != (y["splash_outer"] > 0))

    def foe(self, key, foe):
        """적 하나. 키우는 유닛과 같은 유닛이거나 같은 무기를 쓰면 다른 종족 유닛으로 바꾼다."""
        ours = {u[k] for u in self.squads for k in (*KIN, "healer") if k in u}
        guns = {g for u in self.squads for k in KIN if k in u for g in self.guns(u[k])}

        def clash(unit):
            return self.number(unit) in ours or self.guns(self.number(unit)) & guns
        if clash(foe["unit"]):
            # 짝이 있으면 짝으로, 짝을 이미 쓰고 있으면 남는 유닛으로. 능력치와 무기가 다른 적과 섞이지 않는 것만 고른다
            others = {f["unit"] for k, f in self.d["foes"].items() if k != key} | self.taken
            busy = {g for u in others for g in self.guns(self.number(u))}
            pairs = [p for p in (self.roster["swap"].get(foe["unit"]), *self.roster["spare_foes"]) if p]
            if self.second and foe["unit"] not in {self.name(self.hero[k]) for k in ("id", "elite")}:
                # 둘째 병종 때문에 바꾸는 적은 점수와 싸우는 거리가 가장 비슷한 것으로 바꾼다. 점수가 돈이라 많이 다르면 난이도가 달라진다
                pairs = sorted([*pairs, *self.roster["second_foes"]], key=lambda p: self.unlike(p[0], foe["unit"]))
            found = next((p for p in pairs if not clash(p[0]) and p[0] not in others and not self.guns(self.number(p[0])) & busy), None)
            if not found:
                raise RecipeError(f"적 {foe['name']}(foes.{key}) 을 {self.hero['label']} 과 함께 쓸 수 없고 바꿀 유닛도 남지 않았습니다. foes.{key}.unit 을 다른 종족 유닛으로 바꾸세요.")
            if self.second and foe["unit"] not in {self.name(self.hero[k]) for k in ("id", "elite")}:
                # 점수가 늘거나 준 만큼 단단하고 아프게 한다
                worth = math.sqrt(self.stats[str(self.number(found[0]))]["destroy_score"] / self.stats[str(self.number(foe["unit"]))]["destroy_score"])
                foe.update(hp=round(foe["hp"] * worth), hit=foe["hit"] * worth)
            foe.update(unit=found[0], name=found[1])
            self.taken.add(found[0])
        foe["id"] = n = self.number(foe["unit"])
        if not self.gun(n):
            raise RecipeError(f"땅을 공격하지 못하는 적입니다: {foe['name']}")
        blind = next((u for u in self.squads if not any(p["air_weapon"] < 130 for p in self.parts(u["id"]))), None)
        if self.stats[str(n)]["flyer"] and blind:
            raise RecipeError(f"{blind['label']} 유닛은 공중을 못 때리는데 {foe['name']} 이 날아옵니다. 그 적을 지상 유닛으로 바꾸세요.")
        # 마린이 맞을 때를 기준으로 적힌 피해를, 고른 유닛이 맞아도 같게 바꾼다
        foe["hits"] = max(1, self.stats[str(n)]["ground_hits"])
        foe["raw"] = max(1, round(foe["hit"] / self.times(n, self.hero["id"]) / foe["hits"]))
        foe["score"] = self.stats[str(n)]["destroy_score"]
        return foe

    def nest(self, nest):
        ours = {self.hero["producer"], self.hero["forge"], *self.hero["kit"], self.roster["supply"][self.hero["race"]]}
        nest["label"] = self.d["names"].get(nest["unit"], "")
        nest.setdefault("bursts", [])
        if nest["unit"] in ours:
            if nest["unit"] not in self.moved:          # 같은 건물은 같은 것으로 바뀐다. 이미 쓰는 건물과는 겹치지 않게 고른다
                others = {n["unit"] for n in self.d["nests"]} | {f["unit"] for f in self.foes.values()} | {p[0] for p in self.moved.values()} | ours
                pairs = [p for p in (self.roster["swap"].get(nest["unit"]), *self.roster["spare_nests"]) if p and p[0] not in others]
                if not pairs:
                    raise RecipeError(f"건물 {nest['id']} 의 {nest['unit']} 은 {self.hero['label']} 쪽 건물과 겹치고 바꿀 건물도 남지 않았습니다. nests 의 unit 을 바꾸세요.")
                self.moved[nest["unit"]] = pairs[0]
            nest["unit"], nest["label"] = self.moved[nest["unit"]]
        self.number(nest["unit"])
        return nest

    def pads(self):
        """본진에 놓는 비콘. 구역을 나눈 설계는 비콘 없이 고스트가 환전하고 메딕이 고쳐 준다. 영웅을 그냥 주는 설계에는 영웅 비콘이 없다."""
        if self.d["base"]:
            return KEEPERS if self.d["elite"].get("after") else {**KEEPERS, "elite": PADS["elite"]}
        return {k: v for k, v in PADS.items() if k != "elite" or not self.d["elite"].get("after")}

    def pairs(self):
        """뽑는 병종마다 (병종, 그 영웅의 값)."""
        return [(self.hero, self.d["elite"])] + ([(self.second, self.second["elite_values"])] if self.second else [])

    def definitions(self):
        """유닛 번호 → 체력·방어·값·무기 {번호: (피해, 강화 한 번에 느는 피해)}. 피해는 0단계의 값이다."""
        healer, out = self.d["healer"], {}
        for h, e in self.pairs():
            def gun(times):
                bonus = max(1, round(h["bonus"] * times))
                return max(1, round(h["hit"] * times) - bonus * START_LEVEL), bonus
            ratio = self.gun(h["elite"])["ground_cooldown"] / self.gun(h["id"])["ground_cooldown"]
            out[h["id"]] = {"hp": h["hp"], "armor": h["base_armor"], "minerals": h["price"], "seconds": h["seconds"],
                            "weapons": {g: gun(1) for g in self.guns(h["id"])}}
            out[h["elite"]] = {"hp": round(h["hp"] * e["hp"]), "armor": e.get("armor", 0), "minerals": 0, "seconds": 1,
                               "weapons": {g: gun(e["hit"] * ratio) for g in self.guns(h["elite"])}}
        if self.ranks:                           # 공격 형태가 다르면 그만큼 피해를 맞춘다. 표에 적은 배수가 적들에게 고루 들어가게 한다
            h, r, n = self.hero, self.ranks, self.hero["apex"]
            sizes = [self.times(n, f["id"]) / self.times(h["id"], f["id"]) for f in self.foes.values()]
            times = r["hit"] * self.gun(n)["ground_cooldown"] / self.gun(h["id"])["ground_cooldown"] / (sum(sizes) / len(sizes))
            out[n] = {"hp": round(h["hp"] * r["hp"]), "armor": r.get("armor", 0), "minerals": 0, "seconds": 1,
                      "weapons": {g: (max(1, round(h["hit"] * times)), max(1, round(h["bonus"] * times))) for g in self.guns(n)}}
        out[self.hero["healer"]] = {"hp": 60, "armor": 0, "minerals": healer["price"], "seconds": healer["seconds"], "weapons": {}}
        for f in self.foes.values():
            out[f["id"]] = {"hp": f["hp"], "armor": f["armor"], "minerals": 0, "seconds": 1, "shield": 0,
                            "weapons": {g: (f["raw"], 0) for g in self.guns(f["id"])}}
        out[self.foes[self.boss["foe"]]["id"]]["shield"] = self.boss.get("shield", 0)
        for n in self.nests:
            out[self.number(n["unit"])] = {"hp": n["hp"], "armor": n["armor"], "minerals": 0, "seconds": 1, "weapons": {}}
        return out

    def depots(self):
        """인구 건물 수. 부대가 설계의 cap 까지 차도 치료 유닛 한 기는 뽑을 수 있게 한다."""
        need = max(u["cap"] * self.stats[str(u["id"])]["supply"] for u in self.squads) + self.stats[str(self.hero["healer"])]["supply"]
        return math.ceil(need / self.stats[str(self.ids[self.roster["supply"][self.hero["race"]]])]["supply_provided"])

    def room(self, u):
        """치료 유닛 한 기 자리를 남기고 이 유닛만 뽑을 때 게임에서 뽑히는 수. 인구 건물이 8씩 늘려 주어 설계의 cap 보다 많을 때가 있다."""
        s = lambda number, what: self.stats[str(number)][what]
        given = self.sheds * s(self.ids[self.roster["supply"][self.hero["race"]]], "supply_provided") + s(self.ids[self.hero["producer"]], "supply_provided")
        return (given - s(self.hero["healer"], "supply")) // s(u["id"], "supply")

    # --- 글 ---

    def inside(self, nest):
        total = {}
        for group in nest["bursts"]:
            for k, n in group.items():
                total[k] = total.get(k, 0) + n
        return ", ".join(f"{self.foes[k]['name']} {n}" for k, n in sorted(total.items(), key=lambda i: -i[1]))

    def values(self):
        first, last = self.nests[0], self.nests[self.order[self.d["final"]]]
        points, ore = self.d["exchange"][0]
        return {**{k: v for k, v in self.names_.items() if k.isidentifier()}, "start": self.hero["start"], "price": self.hero["price"],
                "healer_price": self.d["healer"]["price"], "elite_price": self.d["elite"]["price"], "points": points, "ore": ore, "aid": AID,
                "first": first["label"], "final": last["label"], "boss": self.foes[self.boss["foe"]]["name"], "nests": len(self.nests),
                "mail_amount": (self.d["mail"] or {}).get("amount", 0), "players": self.d["players"],
                **({"rank_first": self.ranks.get("first", 0), "rank_price": self.ranks["price"]} if self.ranks else {}),
                **({"wait": self.levels["wait"]} if self.levels else {}),
                **({"gift_amount": self.gift["amount"], "courier": self.d["options"].get("courier")} if self.gift else {}),
                **({"second_price": self.second["price"], "second_elite_price": self.second["elite_values"]["price"]} if self.second else {})}

    def say(self, key, **extra):
        text, values = self.d["texts"].get(key, key), {**self.values(), **extra}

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
        """트리거에 넣을 글. 줄바꿈은 이스케이프로 적는다."""
        return self.say(key, **extra).replace("\n", "\\r\\n")

    def price_of(self, key):
        """그 자리에서 드는 값. 서 있는 유닛이나 비콘의 이름 뒤에 붙어, 눌러 보면 바로 보인다. 숫자는 모두 설계에서 읽는다."""
        if key == "exchange":
            (points, ore), rates = self.d["exchange"][0], self.crowd["percent"] if self.crowd else [100]
            return f"{points}점에 {'최대 ' if self.crowd else ''}{round(ore * rates[0] / 100)}원"
        if key == "elite":
            if self.second:
                return f"{self.names_['hero']} {self.d['elite']['price']}원, {self.names_['second']} {self.second['elite_values']['price']}원"
            return f"{self.d['elite']['price']}원"
        return f"본진 공짜, 밖 {AID}점" if self.d["aid"] else "공짜"

    def names(self):
        """맵에 보이는 유닛 이름."""
        h, n, out = self.hero, self.names_, {}
        for unit, key in ((h["id"], "hero"), (h["elite"], "elite"), (h["healer"], "healer")):
            out[self.name(unit)] = n[key]
        if self.second:
            out[self.name(self.second["id"])], out[self.name(self.second["elite"])] = n["second"], n["second_elite"]
        for foe in self.foes.values():
            out[foe["unit"]] = foe["name"]
        for nest in self.nests:
            out[nest["unit"]] = nest["label"]
        for key, unit in self.pads().items():
            out[unit] = f"{n[key + '_pad']} ({self.price_of(key)})"
        if self.d["warp"]:
            out[WARP] = n["warp"]
        if self.d["mail"]:
            out[MAILBOX], out[COURIER] = f"{n['mailbox']} ({self.d['mail']['amount']}원)", n["courier"]
        if self.ranks:
            cost = "·".join(str(self.ranks[k]) for k in ("first", "price") if self.ranks.get(k))          # 값은 서 있는 사람의 이름에 보인다
            out[self.name(h["apex"])], out[COMMANDER] = n["apex"], f"{n['rank_pad']} ({cost}원)"
        if self.levels or self.gift:
            out[COURIER] = self.d["options"].get("courier") + (f" ({self.gift['amount']}원 보내기)" if self.gift else "")
        if self.levels:
            out.update({r["unit"]: r["name"] for r in self.levels["rows"]})
        return {**out, **self.extra_names}

    # --- 자리 ---

    def mailboxes(self):
        (x, y), n = self.d["mail"]["at"], self.d["players"]
        return {p: (round(x + (p - (n + 1) / 2) * 4), y - 3) for p in self.seats}

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인, 무적). 건물은 칸에 맞춘다."""
        out, h = [], self.hero

        def put(name, x, y, owner, safe=False, middle=False):
            n = self.number(name)
            w, t = self.stats[str(n)]["place_w"], self.stats[str(n)]["place_h"]
            if w * t > 1:
                x, y = (round(x - w / 2), round(y - t / 2)) if middle else (x, y)
                out.append((n, x * 32 + w * 16, y * 32 + t * 16, owner, safe))
            else:
                out.append((n, round(x * 32), round(y * 32), owner, safe))
        # 구역을 나눈 설계는 가 보기 전에는 어디에 무엇이 있는지 보여 주지 않는다
        eyes = [self.home["heal"]] if self.d["base"] else [n["at"] for n in self.nests] + [self.boss["at"], self.home["heal"]]
        spots = PACKED if len(h["kit"]) > 2 and h["race"] == "terran" else SPOTS
        for seat, (x, y) in zip(self.seats, self.home["yards"]):
            put(h["producer"], x + spots["producer"][0], y + spots["producer"][1], seat, True)
            put(h["forge"], x + spots["forge"][0], y + spots["forge"][1], seat, True)
            for name, (a, b) in zip(h["kit"], spots["kit"]):
                put(name, x + a, y + b, seat, True)
            for _ in range(self.sheds):
                put(self.roster["supply"][h["race"]], x + spots["supply"][0], y + spots["supply"][1], seat, True)
            hx, hy = self.home["start"]
            for i in range(h["start"]):
                out.append((h["id"], round((hx + (i - (h["start"] - 1) / 2) * 1.3) * 32),
                            round((hy + (seat - (len(self.seats) + 1) / 2) * 1.3) * 32), seat, False))
            out.append((214, round((x + 5) * 32), round((y + 3.5) * 32), seat, False))
            out += [(101, round(a * 32) + seat * 4, round(b * 32), seat, False) for a, b in eyes]
        for key, unit in self.pads().items():
            put(unit, *self.home[key], NEUTRAL, True, True)
        if self.ranks:
            put(COMMANDER, *self.ranks["at"], NEUTRAL, True, True)
        if self.levels:                          # 난이도는 심부름꾼을 그 앞에 세워 고른다
            for r in self.levels["rows"]:
                put(r["unit"], *r["at"], NEUTRAL, True, True)
            for seat in self.seats:
                put(COURIER, self.levels["start"][0] + (seat - (len(self.seats) + 1) / 2) * 1.2, self.levels["start"][1], seat, True, True)
        if self.gift:                            # 돈은 심부름꾼을 받을 사람 마당에 보내서 준다
            for seat, (x, y) in zip(self.seats, self.home["yards"]):
                put(COURIER, x + 5, y - 1, seat, True, True)
        for at in self.d["aid"]:
            put(KEEPERS["heal"], *at, NEUTRAL, True, True)
        for n in self.nests:
            put(n["unit"], *n["at"], FOE, False, True)
        for key, x, y in self.d["posts"]:
            put(self.foes[key]["unit"], x, y, FOE, False, True)
            if self.foes[key]["unit"] == "Protoss Photon Cannon":
                out.append((156, *self.pylon(x, y, out), FOE, False))
        for unit, x, y in self.d["clutter"]:
            put(unit, x, y, FOE, False, True)
        out.append((214, round(self.boss["at"][0] * 32), round(self.boss["at"][1] * 32) + 96, FOE, False))
        if self.d["warp"]:
            put(WARP, *self.d["warp"]["at"], NEUTRAL, True, True)
        if self.d["mail"]:
            for p, at in self.mailboxes().items():
                put(MAILBOX, *at, p, True, True)
                put(COURIER, at[0], self.d["mail"]["at"][1] + 1.5, p, True, True)
        for name, x, y, owner in self.extra["units"]:
            put(name, x, y, owner, owner == NEUTRAL, True)
        return out

    def pylon(self, x, y, taken):
        """포토캐논 바로 옆 빈자리."""
        busy = [(a / 32, b / 32, self.stats[str(n)]["place_w"], self.stats[str(n)]["place_h"]) for n, a, b, *_ in taken if n not in (101, 214)]
        spots = [(round(x) + a, round(y) + b) for a in range(-4, 5) for b in range(-4, 5)]
        free = [s for s in spots if all(abs(s[0] - c) >= w / 2 + 1 or abs(s[1] - e) >= t / 2 + 1 for c, e, w, t in busy)]
        if not free:
            raise RecipeError(f"포토캐논 옆에 파일런을 놓을 자리가 없습니다: {x}, {y}")
        best = min(free, key=lambda s: math.dist(s, (x, y)))
        return best[0] * 32, best[1] * 32

    def lock(self, room):
        """막아 둔 길의 (상자, 밀려나는 자리). 유닛이 트리거 한 바퀴 동안 지나치지 못할 만큼 길게 잡는다."""
        if room.get("ramp"):                     # 램프는 비스듬하고 둘레가 벼랑이라 램프 자리만 덮으면 된다
            (x, y), dx = room["ramp"]["at"], -1 if room["ramp"]["down"] == "left" else 1
            return (x - dx * 2, y - 2, 9, 8), (x + dx * 7, y + 5)          # 아래쪽 길을 지나는 부대는 밀려나지 않게 위쪽으로 치우친다
        line = terrain.walk_line(next(r[2] for r in terrain.roads(self.d["rooms"]) if r[1] == room["id"]))
        out = [i for i, p in enumerate(line) if all(terrain.depth(self.rooms[k], *p) < -.5 for k in (room["from"], room["id"]))]
        need = math.ceil(max(u["speed"] for u in self.squads) * CYCLE * 1.25)
        if not out or (out[-1] - out[0]) * .25 < need:
            raise RecipeError(f"{room['id']} 앞 길이 짧아 막을 수 없습니다. 두 방 사이를 {need + 2}타일 넘게 띄우세요.")
        center, wide = line[(out[0] + out[-1]) // 2], room.get("width", 6)
        # 물가나 벼랑 밑에는 폭보다 두세 칸 넓게 걸을 수 있는 테두리가 생긴다. 길을 가로지르는 쪽은 그만큼 넓힌다
        across = max(need, wide + 9)
        dx, dy = (abs(line[out[-1]][k] - line[out[0]][k]) for k in (0, 1))
        a, b = (need, across) if dx > 2 * dy else (across, need) if dy > 2 * dx else (across, across)
        half = (a * dx + b * dy) / (dx + dy) / 2
        back = line[max(0, (out[0] + out[-1]) // 2 - round((half + 3.5) * 4))]
        return (*center, a, b), back

    def locations(self):
        """로케이션 이름 → 픽셀 상자."""
        w, h = self.size

        def box(x, y, a, b):
            return tuple(max(0, min(m * 32, round(v * 32))) for v, m in ((x - a / 2, w), (y - b / 2, h), (x + a / 2, w), (y + b / 2, h)))
        x0, y0, x1, y1 = terrain.box(self.rooms["home"])
        out = {"home": tuple(round(v * 32) for v in (max(x0, 0), max(y0, 0), min(x1, w), min(y1, h))),
               "heal": box(*self.home["heal"], 9, 6), "exchange": box(*self.home["exchange"], 3, 2.4),
               **({"elite": box(*self.home["elite"], 3, 2.4)} if "elite" in self.pads() else {}),
               "arrive": box(*self.home["start"], 5, 4), "boss": box(*self.boss["at"], 8, 8)}
        for seat, (x, y) in zip(self.seats, self.home["yards"]):
            out[f"yard{seat}"] = box(x + 5, y + 3.5, 10, 7)
        for n in self.nests:
            out[f"nest-{n['id']}"] = box(*n["at"], 6, 6)
            out[f"burst-{n['id']}"] = box(*n["at"], 14, 14)
        for r in self.d["rooms"]:
            if r.get("lock"):
                area, back = self.lock(r)
                out[f"lock-{r['id']}"], out[f"back-{r['id']}"] = box(*area), box(*back, 4, 4)
        for i, (x, y) in enumerate(self.home.get("raid_spots", [])):
            out[f"raid{i + 1}"] = box(x, y, 3, 3)
        for i, t in enumerate(self.d["traps"]):
            out[f"trap{i + 1}"] = box(*t["at"], t.get("size", 6), t.get("size", 6))
        for i, horde in enumerate(self.d["hordes"], 1):
            out[f"horde{i}"] = box(*horde["at"], 2, 2)
        for i, at in enumerate(self.d["aid"], 1):
            out[f"aid{i}"] = box(*at, 5, 4)
        if self.d["base"]:
            (x, y), (a, b) = self.d["base"]["at"], self.d["base"]["r"]
            out["base"] = box(x, y, a * 2, b * 2)
        if self.ranks:
            out["rank"] = box(*self.ranks["at"], 3, 2.4)
        if self.levels:
            spots = [self.levels["start"], *(r["at"] for r in self.levels["rows"])]
            xs, ys = zip(*spots)
            wide = len(self.seats) * .6 + 1
            out["levels"] = tuple(round(v * 32) for v in (max(0, min(*xs, spots[0][0] - wide) - 1.5), max(0, min(ys) - 1.5), min(w, max(*xs, spots[0][0] + wide) + 1.5), min(h, max(ys) + 1.5)))
            out.update({f"level{i}": box(*r["at"], 2.6, 2.6) for i, r in enumerate(self.levels["rows"], 1)})
        if self.d["warp"]:
            out["warp"], out["warp-out"] = box(*self.d["warp"]["at"], 4, 3.4), box(*self.d["warp"]["to"], 6, 6)
        if self.d["mail"]:
            for p, at in self.mailboxes().items():
                out[f"mail{p}"] = box(*at, 3, 2.4)
            out["mailroom"] = box(self.d["mail"]["at"][0], self.d["mail"]["at"][1] + 1.5, 4, 2)
        for name, (a, b, c, e) in self.extra["locations"].items():
            out[name] = (a * 32, b * 32, c * 32, e * 32)
        return out

    # --- 트리거 ---

    def switch(self, nest):
        return f"Switch {self.order[nest] + 1}"

    @property
    def limit(self):
        """적이 이만큼 살아 있으면 건물이 적을 더 보내지 않는다. 깔린 떼가 많으면 그만큼 높여야 처음부터 막히지 않는다."""
        return self.d.get("foe_limit") or max(700, min(1300, self.crowded() + 400))

    def crowded(self):
        """깔린 떼가 가장 많을 때의 수. 모두 앉고 가장 어려운 난이도일 때다."""
        times = self.d["players"] if self.scale else self.party
        most = max((r.get("hordes", 0) for r in self.levels["rows"]), default=0) if self.levels else 0
        return round(sum(n - n // 2 + n // 2 * times for h in self.d["hordes"] for n in h["foes"].values()) * (1 + most / 100))

    def laid(self, n):
        """설계에 n 기로 적은 떼가 실제로 깔리는 수."""
        return n - n // 2 + n // 2 * self.party

    def hold(self):
        """{자리 번호, 건물 id, "boss": 죽음 수를 변수로 쓰는 유닛}. 모두 적(Player 8) 칸이다. 더 얹은 것이 쓰는 유닛은 피한다."""
        placed = {self.name(n) for n, *_ in self.units()} | {f["unit"] for f in self.foes.values()}
        free = [u for u in SPARE if u not in placed and not any(f'"{u}"' in text for text in self.extra["triggers"])]
        keys = [*self.seats, *(n["id"] for n in self.nests), "boss"] + ["#" + k for k in ("crowd", "levels", "gift") if self.d["options"].get(k)]
        if len(free) < len(keys):
            raise RecipeError(f"변수로 쓸 유닛이 {len(keys) - len(free)}개 모자랍니다. nests 를 줄이거나, 더 얹은 것에서 쓰는 특수 유닛(문, 함정, 이름에 Unused 가 붙은 것)을 줄이세요.")
        return dict(zip(keys, free))

    def state(self):
        """더 얹는 사람이 볼 표."""
        rows = [f"{n['id']}\t{n['label']}\t{self.switch(n['id'])}\tnest-{n['id']} burst-{n['id']}" for n in self.nests]
        free = f"\n빈 스위치: {len(self.nests) + 1}~256\n로케이션: " + ", ".join(self.locations())
        held = "\n죽음 수를 변수로 쓰는 유닛: " + ", ".join([IDLE, ALIVE, DONE, *self.hold().values()])
        return "이름\t건물\t부수면 켜지는 스위치\t로케이션\n" + "\n".join(rows) + free + held

    def burst_tick(self, nest, b):
        return 1 + round(b * nest.get("gap", 9) / CYCLE)

    def objectives(self):
        """임무 창 글. 켠 선택 항목의 설명을 맨 아래에 붙인다."""
        more = [self.line(o["texts"]["guide"]) for o in (self.second and self.d["options"]["second"], self.ranks, self.crowd, self.levels, self.gift) if o and o["texts"].get("guide")]
        return "\\r\\n".join([self.line("objectives"), *more])

    def rates(self):
        """[(걸 조건 {변수: 값}, 백분율)]. 사람 수와 난이도에 따라 환전 비율이 달라진다. 둘 다 끄면 한 줄이다."""
        rows = [({}, 100)]
        if self.levels:
            rows = [({**when, "#levels": i}, rate * r["percent"] / 100) for when, rate in rows for i, r in enumerate(self.levels["rows"], 1)]
        if self.crowd:
            rows = [({**when, "#crowd": i}, rate * p / 100) for when, rate in rows for i, p in enumerate(self.crowd["percent"], 1)]
        return rows

    def second_texts(self):
        return self.d["options"]["second"]["texts"]

    def triggers(self):
        d, h, out, held = self.d, self.hero, [], self.hold()
        healer = self.name(h["healer"])
        boss = self.foes[self.boss["foe"]]["unit"]
        foe, me, last = f'"Player {FOE}"', '"Current Player"', self.nests[self.order[d["final"]]]
        humans = ", ".join(f'"Player {p}"' for p in self.seats)

        def add(owner, conditions, actions, keep=False):
            rows = list(actions) + (["Preserve Trigger()"] if keep else [])
            if len(conditions) > 16 or len(rows) > 64:
                raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
            out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                       + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

        def show(key, **extra):
            return f'Display Text Message(Always Display, "{self.line(key, **extra)}")'

        def var(unit, how, n, who=foe):
            return f'Deaths({who}, "{unit}", {how}, {n})'

        def put(unit, how, n, who=foe):
            return f'Set Deaths({who}, "{unit}", {how}, {n})'

        def here(p):
            return var(held[p], "At least", 1)

        # 적은 몇 명이 앉든 같은 수가 나온다. scale 을 켠 설계만 앉은 사람마다 한 몫씩 더 나온다
        shares = [(1, [here(p)]) for p in self.seats] if self.scale else [(self.party, [])]

        def many(group, times):
            return {k: n * times for k, n in group.items()}

        def spawn(group, place):
            return [f'Create Unit({foe}, "{self.foes[k]["unit"]}", {n}, "{place}")' for k, n in group.items()]

        def march(place):
            return f'Order({foe}, "Men", "{place}", "heal", patrol)'

        def broken(nest, yes=True):
            return f'Switch("{self.switch(nest)}", {"set" if yes else "not set"})'

        # 사람: 자리 확인과 시작
        for p in self.seats:
            add(f'"Player {p}"', ["Always()"], [put(held[p], "Set To", 4)], keep=True)
            friends = [q for q in self.seats if q != p]
            add(f'"Player {p}"', ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in friends]
                + [f"Set Alliance Status({foe}, Enemy)"] + [f'Run AI Script("+Vi{q - 1}")' for q in friends]
                + ['Center View("arrive")', f'Set Resources({me}, Set To, {d["start_ore"]}, ore)',
                   f'Set Mission Objectives("{self.objectives()}")', "Leaderboard Computer Players(disabled)",
                   f'Leader Board Points("{self.line("board")}", Kills)', show("start")])
        for tip in d["texts"].get("tips", []) + ([self.second_texts()["tip"]] if self.second else []):
            add(humans, [f"Elapsed Time(At least, {scmap.game_ticks(tip['seconds'])})"], [show(tip["text"])])
        # 사람: 회복 자리에 서 있으면 다 낫는다. 치료 유닛을 뽑으면 어디에 있든 부대 전체가 낫는다
        mend = [f'Modify Unit Hit Points({me}, "Men", 100, 0, "%s")', f'Modify Unit Shield Points({me}, "Men", 100, 0, "%s")']
        add(humans, [f'Bring({me}, "Men", "heal", At least, 1)'], [m % "heal" for m in mend], keep=True)
        born = "base" if d["base"] else "home"
        add(humans, [f'Bring({me}, "{healer}", "{born}", At least, 1)'], [f'Remove Unit({me}, "{healer}")'] + [m % "Anywhere" for m in mend], keep=True)
        # 사람: 밖에 서 있는 메딕은 점수를 받고 고쳐 준다
        for i in range(1, len(d["aid"]) + 1):
            add(humans, [f'Bring({me}, "Men", "aid{i}", At least, 1)', f"Score({me}, Kills, At least, {AID})"],
                [f"Set Score({me}, Subtract, {AID}, Kills)"] + [m % f"aid{i}" for m in mend], keep=True)
        # 사람: 따로 떨어진 구역에서 뽑은 유닛은 시작 자리로 나온다
        if d["base"]:
            for name in (self.name(u["id"]) for u in self.squads):
                add(humans, [f'Bring({me}, "{name}", "base", At least, 1)'],
                    [f'Move Unit({me}, "{name}", All, "base", "arrive")', show("arrived"), f'Play WAV("{DING}", 0)'], keep=True)
        # 사람: 잡은 점수를 환전 비콘에서 미네랄로 바꾼다
        for points, ore in d["exchange"]:
            for when, rate in self.rates():
                add(humans, [f"Score({me}, Kills, At least, {points})", f'Bring({me}, "Men", "exchange", At least, 1)'] + [var(held[k], "Exactly", n) for k, n in when.items()],
                    [f"Set Score({me}, Subtract, {points}, Kills)", f"Set Resources({me}, Add, {max(1, round(ore * rate / 100))}, ore)"], keep=True)
        self.choices(add, show, var, put, here, held, humans, me, foe)
        # 사람: 키우는 유닛 한 기와 돈을 영웅으로
        # 둘째 병종이 있으면 같은 비콘에서 올라간 병종의 영웅이 된다. 섞여 올라가면 누구를 바꿀지 몰라 아무도 바꾸지 않는다
        def on_pad(u, how, n):
            return f'Bring({me}, "{self.name(u["id"])}", "elite", {how}, {n})'
        if d["elite"].get("after"):          # 정한 건물을 다 부수면 환전 비콘에서 그냥 바뀐다
            add(humans, [f'Bring({me}, "{self.name(h["id"])}", "exchange", At least, 1)'] + [broken(k) for k in d["elite"]["after"]],
                [f'Remove Unit At Location({me}, "{self.name(h["id"])}", 1, "exchange")', f'Create Unit({me}, "{self.name(h["elite"])}", 1, "arrive")',
                 show("elite_made"), f'Play WAV("{DING}", 0)'], keep=True)
        for u, e in [] if d["elite"].get("after") else self.pairs():
            price, made = e["price"], "elite_made" if u is h else self.second_texts()["made"]
            alone = [on_pad(o, "At most", 0) for o in self.squads if o is not u]
            add(humans, [on_pad(u, "At least", 1), *alone, f"Accumulate({me}, At least, {price}, ore)"],
                [f'Remove Unit At Location({me}, "{self.name(u["id"])}", 1, "elite")', f"Set Resources({me}, Subtract, {price}, ore)",
                 f'Create Unit({me}, "{self.name(u["elite"])}", 1, "arrive")', show(made), f'Play WAV("{DING}", 0)'], keep=True)
        if self.second:
            low = min(e["price"] for _u, e in self.pairs())
            add(humans, [on_pad(u, "At least", 1) for u in self.squads] + [f"Accumulate({me}, At least, {low}, ore)"], [show(self.second_texts()["both"])], keep=True)
        # 사람: 돈 보내기. 심부름꾼을 받을 사람 비콘에 올린다
        if d["mail"]:
            amount = d["mail"]["amount"]
            home = f'Move Unit({me}, "{COURIER}", All, "mail%d", "mailroom")'
            for p in self.seats:
                for q in self.seats:
                    at = f'Bring({me}, "{COURIER}", "mail{q}", At least, 1)'
                    if q != p:
                        add(f'"Player {p}"', [at, f"Accumulate({me}, At least, {amount}, ore)", here(q)],
                            [home % q, f"Set Resources({me}, Subtract, {amount}, ore)", f'Set Resources("Player {q}", Add, {amount}, ore)',
                             show("mailed")], keep=True)
                    add(f'"Player {p}"', [at], [home % q], keep=True)
        # 사람: 막아 둔 길과 지름길
        for r in d["rooms"]:
            for nest in r.get("lock", []):
                at = f'Bring({me}, "Men", "lock-{r["id"]}", At least, 1)'
                add(humans, [broken(nest, False), at], [f'Move Unit({me}, "Men", All, "lock-{r["id"]}", "back-{r["id"]}")',
                                                        show("locked", nest=self.nests[self.order[nest]]["label"])], keep=True)
        if d["warp"]:
            opened = broken(d["warp"]["after"])
            add(humans, [opened, f'Bring({me}, "Men", "warp", At least, 1)'],
                [f'Move Unit({me}, "Men", All, "warp", "warp-out")', 'Center View("warp-out")'], keep=True)
            add(humans, [opened], [show("warp_open"), 'Minimap Ping("warp")'])
        # 사람: 건물을 부순 보상과 안내
        for n in self.nests:
            final = n is last
            add(humans, [broken(n["id"])],
                [f"Set Score({me}, Add, {n['score']}, Kills)", f'Minimap Ping("nest-{n["id"]}")', f'Play WAV("{DING}", 0)',
                 show("broken_final" if final else "brain" if n["id"] in d["elite"].get("after", []) and d["texts"].get("brain") else "broken", nest=n["label"], score=n["score"], inside=self.inside(n))])
        # 사람: 부대도 없고 뽑을 돈도 없는 채로 생산 한 번이 끝날 만큼 지나면 쓰러진 것이다. 모두 쓰러지면 진다
        wait = math.ceil((max(u["seconds"] for u in self.squads) + 12) / CYCLE)
        ours = [self.name(u[k]) for u in self.squads for k in KIN if k in u]
        for alive in (*(f'Command({me}, "{name}", At least, 1)' for name in ours), f"Accumulate({me}, At least, {min(u['price'] for u in self.squads)}, ore)"):
            add(humans, [alive], [put(IDLE, "Set To", 0, me)], keep=True)
        add(humans, [var(IDLE, "At most", wait, me)], [put(ALIVE, "Set To", 4), put(IDLE, "Add", 1, me)], keep=True)
        if d["mail"]:
            add(humans, [var(IDLE, "Exactly", wait, me)], [show("wiped")], keep=True)
        add(humans, ["Elapsed Time(At least, 20)", var(ALIVE, "Exactly", 0)], [show("defeat"), "Defeat()"])
        add(humans, [var(DONE, "At least", 1)], [show("victory"), "Victory()"])

        # 적: 시작
        add(foe, ["Always()"], [f'Set Alliance Status("Player {p}", Enemy)' for p in self.seats] + [put(ALIVE, "Set To", 8)])
        # 적: 건물이 부서지면 스위치를 켜고 시계를 돌린다. 시계 하나를 부서지기 전에는 다음에 보낼 때까지, 부서진 뒤에는 쏟아지는 차례를 세는 데 쓴다
        for n in self.nests:
            add(foe, ["Elapsed Time(At least, 5)", f'Bring({foe}, "{n["unit"]}", "nest-{n["id"]}", At most, 0)'],
                [f'Set Switch("{self.switch(n["id"])}", set)', put(held[n["id"]], "Set To", 1)])
        # 적: 살아 있는 건물이 때맞춰 적을 보낸다. 마지막 줄은 보스다
        room = f'Command({foe}, "Men", At most, {self.limit})'
        streams = [(held[n["id"]], n["stream"], f"nest-{n['id']}", [broken(n["id"], False)]) for n in self.nests if n.get("stream")]
        if self.boss.get("stream"):
            streams.append((held["boss"], self.boss["stream"], "boss", [f'Command({foe}, "{boss}", At least, 1)']))
        for clock, s, place, alive in streams:
            when = alive + ([broken(s["after"])] if s.get("after") else [])
            if s.get("first"):
                when.append(f"Elapsed Time(At least, {scmap.game_ticks(s['first'])})")
            for times, seated in shares:
                add(foe, when + [var(clock, "Exactly", 0), *seated, room], spawn(many(s["foes"], times), place) + [march(place)], keep=True)
            add(foe, when + [var(clock, "Exactly", 0)], [put(clock, "Set To", max(1, round(s["every"] / CYCLE)))], keep=True)
            add(foe, alive + [var(clock, "At least", 1)], [put(clock, "Subtract", 1)], keep=True)
        # 적: 부서진 자리에서 몇 번에 나눠 쏟아진다
        for n in self.nests:
            clock, end, fell = held[n["id"]], self.burst_tick(n, len(n["bursts"])), broken(n["id"])
            for b, group in enumerate(n["bursts"]):
                for times, seated in shares:
                    add(foe, [fell, var(clock, "Exactly", self.burst_tick(n, b)), *seated],
                        spawn(many(group, times), f"nest-{n['id']}") + [march(f"burst-{n['id']}")])
            if n is last:
                add(foe, [fell, var(clock, "Exactly", end)], [f'Create Unit({foe}, "{boss}", {self.boss.get("count", 1)}, "boss")'])
                add(foe, [fell, var(clock, "At least", end + 2), f'Command({foe}, "{boss}", At most, 0)'], [put(DONE, "Set To", 1)])
            add(foe, [fell, var(clock, "At least", 1), var(clock, "At most", end + 1)], [put(clock, "Add", 1)], keep=True)
        if self.boss.get("shield"):
            add(foe, [f'Bring({foe}, "{boss}", "boss", At least, 1)'], [f'Modify Unit Shield Points({foe}, "{boss}", 100, 0, "boss")'], keep=True)
        # 적: 정해진 때 본진에 나타나는 무리와, 처음 발을 디디면 나오는 무리
        spots = len(self.home.get("raid_spots", []))
        for raid in d["raids"]:
            for p in self.seats if self.scale else range(1, self.party + 1):          # 한 몫씩 다른 자리에 나타난다
                place = f"raid{(p - 1) % spots + 1}"
                add(foe, [f"Elapsed Time(At least, {scmap.game_ticks(raid['seconds'])})"] + ([here(p)] if self.scale else []), spawn(raid["foes"], place) + [march(place)])
        # 적: 처음부터 깔려 있는 떼. scale 을 켜면 반은 늘 있고 반은 앉은 사람마다 는다
        layers = [(lambda n: n - n // 2, [])] + [(lambda n: n // 2, [here(p)]) for p in self.seats] if self.scale else [(self.laid, [])]
        for part, when in layers:
            crowd = [line for i, horde in enumerate(d["hordes"], 1) for line in spawn({k: part(n) for k, n in horde["foes"].items() if part(n)}, f"horde{i}")]
            for at in range(0, len(crowd), 60):
                add(foe, ["Elapsed Time(At least, 3)"] + when, crowd[at:at + 60])
        for i, row in enumerate(self.levels["rows"] if self.levels else [], 1):          # 어려운 난이도는 떼를 더 깐다. 고르게 건너뛰며 고른다
            share = row.get("hordes", 0)
            picked = [(k, horde) for k, horde in enumerate(d["hordes"], 1) if k * share // 100 > (k - 1) * share // 100]
            for part, when in layers:
                crowd = [line for k, horde in picked for line in spawn({f: part(n) for f, n in horde["foes"].items() if part(n)}, f"horde{k}")]
                for at in range(0, len(crowd), 60):
                    add(foe, [var(held["#levels"], "Exactly", i)] + when, crowd[at:at + 60])
        if d["texts"].get("ambush"):
            for i in range(1, len(d["traps"]) + 1):
                add(humans, [f'Bring("Force 1", "Men", "trap{i}", At least, 1)'], [show("ambush"), f'Minimap Ping("trap{i}")'])
        for i, trap in enumerate(d["traps"], 1):
            for times, seated in shares:
                add(foe, [f'Bring("Force 1", "Men", "trap{i}", At least, 1)', *seated], spawn(many(trap["foes"], times), f"trap{i}") + [march(f"trap{i}")])
        for p in self.seats:
            add(foe, [here(p)], [put(held[p], "Subtract", 1)], keep=True)
            # 처음부터 빈 자리의 부대와 건물은 치운다. 나중에 나간 사람의 것은 그대로 둔다
            add(foe, ["Elapsed Time(At least, 12)", "Elapsed Time(At most, 40)", var(held[p], "Exactly", 0)],
                [f'Remove Unit("Player {p}", "Any unit")'])
        add(foe, [var(ALIVE, "At least", 1)], [put(ALIVE, "Subtract", 1)], keep=True)
        return scmap.TRIGGER_SEP.join(out + self.extra["triggers"])

    def choices(self, add, show, var, put, here, held, humans, me, foe):
        """켠 선택 항목의 트리거."""
        d, h = self.d, self.hero
        ding = f'Play WAV("{DING}", 0)'
        if self.ranks:                           # 둘이 함께 서 있으면 누구를 바꿀지 몰라 아무도 바꾸지 않는다
            r = self.ranks
            low, mid, top = (self.name(h[k]) for k in KIN)
            on = lambda unit, how, n: f'Bring({me}, "{unit}", "rank", {how}, {n})'
            steps = ([(low, mid, r["first"], "elite_made")] if r.get("first") else []) + [(mid, top, r["price"], r["texts"]["made"])]
            for old, new, price, text in steps:
                other = mid if old == low else low
                add(humans, [on(old, "At least", 1), on(other, "At most", 0), f"Accumulate({me}, At least, {price}, ore)"],
                    [f'Remove Unit At Location({me}, "{old}", 1, "rank")', f"Set Resources({me}, Subtract, {price}, ore)", f'Create Unit({me}, "{new}", 1, "arrive")', show(text), ding], keep=True)
            if r.get("first"):
                add(humans, [on(low, "At least", 1), on(mid, "At least", 1), f"Accumulate({me}, At least, {min(r['first'], r['price'])}, ore)"], [show(r["texts"]["both"])], keep=True)
            if self.stats[str(h["apex"])]["cloakable"]:          # 숨을 수 있는 영웅은 적이 못 보면 죽지 않는다. 적이 사람의 시야를 받으면 숨어도 보고 쏜다
                add(foe, ["Always()"], [f'Run AI Script("+Vi{p - 1}")' for p in self.seats])
        if self.crowd:
            for p in self.seats:                 # 시작할 때 앉은 사람을 한 번만 센다. 나중에 나가도 비율은 그대로다
                add(foe, ["Elapsed Time(At least, 8)", here(p)], [put(held["#crowd"], "Add", 1)])
            points, ore = d["exchange"][0]
            for when, rate in self.rates():
                add(humans, ["Elapsed Time(At least, 12)"] + [var(held[k], "Exactly", n) for k, n in when.items()],
                    [show(self.crowd["texts"]["now"], count=when["#crowd"], ore=max(1, round(ore * rate / 100)))])
        if self.levels:
            level, rows = held["#levels"], self.levels["rows"]
            add(humans, ["Always()"], [show(self.levels["texts"]["ask"]), 'Center View("levels")', 'Minimap Ping("levels")'])
            for i in range(1, len(rows) + 1):
                add(humans, [var(level, "Exactly", 0), f'Bring({me}, "{COURIER}", "level{i}", At least, 1)'], [put(level, "Set To", i)])
            usual = next(i for i, r in enumerate(rows, 1) if r["name"] == self.levels["usual"])
            add(foe, [var(level, "Exactly", 0), f"Elapsed Time(At least, {scmap.game_ticks(self.levels['wait'])})"], [put(level, "Set To", usual)])
            for i, r in enumerate(rows, 1):
                add(humans, [var(level, "Exactly", i)], [show(self.levels["texts"]["set"], level=r["name"]), 'Center View("arrive")',
                                                          f'Remove Unit At Location({me}, "{COURIER}", All, "levels")'])
        if self.gift:                            # 남의 마당을 지나가기만 해도 보내지지 않게, 다섯 바퀴를 서 있어야 보낸다
            amount, wait = self.gift["amount"], held["#gift"]
            for p in self.seats:
                there = {q: f'Bring({me}, "{COURIER}", "yard{q}", At least, 1)' for q in self.seats if q != p}
                mine, back = f'"Player {p}"', [f'Move Unit({me}, "{COURIER}", All, "yard%d", "yard{p}")', put(wait, "Set To", 0, me)]
                add(mine, [c.replace("At least, 1", "At most, 0") for c in there.values()], [put(wait, "Set To", 0, me)], keep=True)
                for q, at in there.items():
                    ready, home = [at, var(wait, "At least", 5, me)], [back[0] % q, back[1]]
                    add(mine, [at], [put(wait, "Add", 1, me)], keep=True)
                    add(mine, [*ready, here(q), f"Accumulate({me}, At least, {amount}, ore)"],
                        [*home, f"Set Resources({me}, Subtract, {amount}, ore)", f'Set Resources("Player {q}", Add, {amount}, ore)', show(self.gift["texts"]["sent"], to=q), ding], keep=True)
                    add(mine, ready, [*home, show(self.gift["texts"]["poor"])], keep=True)

    def briefing(self):
        # 브리핑 화면에는 색을 넣지 않는다
        return scmap.briefing_text([self.line(t) for t in self.d["texts"]["briefing"]], COLOR.sub("", self.objectives()), 7000,
                                   [(self.name(self.hero["id"]), 0)])


# --- CHK ---

def read_sections(blob):
    out, at = [], 0
    while at + 8 <= len(blob):
        name, size = blob[at:at + 4], struct.unpack_from("<i", blob, at + 4)[0]
        out.append([name.decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def fill_tables(sections, plan):
    """유닛 배치, 능력치, 생산 목록, 업그레이드, 기술을 채운다. 나머지 섹션은 건드리지 않는다."""
    table, d, h = {name: body for name, body in sections}, plan.d, plan.hero
    unix = table["UNIx"]
    hp, sh, ar, time, ore, gas = (228 * k for k in (1, 5, 7, 8, 10, 12))
    gun, more = 228 * 16, 228 * 16 + 260
    for n, u in plan.definitions().items():
        for part in [n] + ([plan.stats[str(n)]["subunit1"]] if plan.stats[str(n)]["subunit1"] != 228 else []):
            unix[part] = 0
            struct.pack_into("<I", unix, hp + part * 4, u["hp"] * 256)
            struct.pack_into("<H", unix, sh + part * 2, u.get("shield", 0))
            unix[ar + part] = u["armor"]
            struct.pack_into("<H", unix, time + part * 2, max(1, round(u["seconds"] * FRAMES)))
            struct.pack_into("<H", unix, ore + part * 2, u["minerals"])
            struct.pack_into("<H", unix, gas + part * 2, 0)
        for g, (damage, bonus) in u["weapons"].items():
            struct.pack_into("<H", unix, gun + g * 2, damage)
            struct.pack_into("<H", unix, more + g * 2, bonus)
    # 생산: 키우는 유닛과 치료 유닛만 만든다. 컴퓨터와 중립은 트리거가 막히지 않게 모두 열어 둔다
    puni, seats = table["PUNI"], len(plan.seats)
    for p in range(12):
        allow = {u[k] for u in plan.squads for k in (*KIN, "healer") if k in u} if p < seats else range(228)
        puni[p * 228:p * 228 + 228] = bytes(int(i in allow) for i in range(228))
    puni[228 * 12:228 * 13] = bytes(228)
    puni[228 * 13:] = bytes(228 * 12)
    # 공·방업: 0단계에서 시작해 255단계까지 오르고, 오를수록 비싸진다
    u, sp = d["upgrade"], d["special"]
    first = u["first"] - u["step"] * START_LEVEL
    drill = [s[k] for s in plan.squads for k in ("weapon", "armor")]
    costs = {i: (first, u["step"], u.get("seconds", 0)) for i in drill}
    costs.update({i: (sp["price"], 0, sp["seconds"]) for s in plan.squads for i in s["upgrades"]})
    upgx, pupx = table["UPGx"], table["PUPx"]
    pupx[:] = bytes(61 * 26) + bytes(61 * 12)
    for i, (base, step, seconds) in costs.items():
        upgx[i] = 0
        for column, value in enumerate((base, step, 0, 0, round(seconds * FRAMES), 0)):
            struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
        endless = i in drill
        for p in range(seats):
            pupx[p * 61 + i], pupx[732 + p * 61 + i] = (TOP_LEVEL, START_LEVEL) if endless else (1, 0)
    tecx, ptex = table["TECx"], table["PTEx"]
    ptex[:] = bytes(len(ptex))
    for i in dict.fromkeys(i for s in plan.squads for i in s["techs"]):
        tecx[i] = 0
        for column, value in enumerate((sp["price"], 0, round(sp["seconds"] * FRAMES), 0)):
            struct.pack_into("<H", tecx, 44 + column * 88 + i * 2, value)
        for p in range(seats):
            ptex[p * 44 + i] = 1
    for i in dict.fromkeys(i for s in plan.squads for i in s["free"]):
        for p in range(seats):
            ptex[p * 44 + i] = ptex[528 + p * 44 + i] = 1
    fill_units(table, plan)


def fill_units(table, plan):
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 16, 3 if unit in (101, 214) else 7,
                    owner - 1, 100, 100, 100, 0, 0, 16 * safe, 0, 0)
        for n, (unit, x, y, owner, safe) in enumerate(plan.units()))


# --- 지형 ---

def dress(cli, plan):
    """벽 위와 길가에 바위와 풀을 놓고 로케이션을 만든다. 길에는 걸을 수 있는 것만 놓는다."""
    land, (w, h) = plan.d["land"], plan.size
    rng, want = random.Random(land.get("seed", 1) + 11), land.get("doodads", w * h // 90)
    kinds, walk = scmap.group_terrain_name(plan.tileset), scmap.doodad_walk_table(plan.tileset)
    grid, pool = cli.tiles(0, 0, w, h), {}
    tiles = scmap.tileset_tiles(cli, plan.tileset)
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 30:
            pool.setdefault((d["kind"], bool(walk.get(d["id"], {}).get("walk"))), []).append(d)
    used = {(x // 32 + a, y // 32 + b) for unit, x, y, *_ in plan.units() if unit != 101 for a in range(-3, 4) for b in range(-3, 4)}
    used |= getattr(plan, "ramp_cells", set())
    # 적이 나오는 자리에는 걸리는 것이 없어야 한다. 좁으면 한 마리도 안 나온다
    births = [h["at"] for h in plan.d["hordes"]] + [t["at"] for t in plan.d["traps"]] + [plan.boss["at"], *plan.home.get("raid_spots", [])]
    used |= {(int(x) + a, int(y) + b) for x, y in births for a in (-2, -1, 0, 1) for b in (-2, -1, 0, 1)}          # 바로 둘레에는 아무것도 놓지 않는다
    births = {(int(x) + a, int(y) + b) for x, y in births for a in range(-3, 4) for b in range(-3, 4)}
    lines = [r[2] for r in terrain.roads(plan.d["rooms"])]

    def beside(x, y):
        """길 한가운데와 싸움터를 비켜난 바닥인가."""
        return min(terrain.near((x, y), line) for line in lines) > 2.6 and all(terrain.depth(r, x, y) < 2.5 for r in plan.d["rooms"])
    rows = []
    # 두대드는 밑이 모두 같은 지형이어야 놓인다. 얼룩이 많으면 경계 타일이 맵의 반을 넘어 자리가 드물다.
    # 아무 데나 찔러 보면 있는 자리도 놓치므로 모든 칸을 한 번씩 섞어서 본다
    spots = [(x, y) for x in range(1, w - 1) for y in range(1, h - 1)]
    rng.shuffle(spots)
    for x, y in spots:
        if len(rows) >= want:
            break
        kind, solid = kinds.get(grid[y][x] >> 4), not tiles[grid[y][x]][1]
        choice = pool.get((kind, True), []) + (pool.get((kind, False), []) if solid or kind != land["floor"] and kind == land["wall"] else [])
        if not choice or not solid and kind != land["wall"] and not beside(x + 1, y + 1):
            continue
        for d in rng.sample(choice, min(4, len(choice))):
            cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
            blocks = not walk.get(d["id"], {}).get("walk")
            if not cells & used and not (blocks and cells & births) and all(b < h and a < w and kinds.get(grid[b][a] >> 4) == kind for a, b in cells):
                break
        else:
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    count = len(rows)
    # 로케이션도 같은 묶음에 실어 한 번에 넣는다. 하나씩 넣으면 그때마다 맵을 열고 저장한다
    rows += [f"location {a} {b} {c} {e} 0 {name}" for name, (a, b, c, e) in plan.locations().items()]
    with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
        f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None
    return count


def reread(plan, path):
    """만든 맵을 다시 읽어 설계에 적은 값과 견준다. 다른 것을 글로 돌려준다.

    능력치는 유닛 종류마다 한 칸뿐이라, 표에 적는 쪽이 아니라 건물과 적 하나하나에서 거꾸로 찾아본다.
    """
    cli, chk = scmap.Cli(path, install()), path + ".read.chk"
    cli.run("chk", path, chk)
    with open(chk, "rb") as f:
        table = {name: bytes(body) for name, body in read_sections(f.read())}
    os.unlink(chk)
    unix, out = table["UNIx"], []

    def same(who, what, want, kind, at):
        got = struct.unpack_from(kind, unix, at)[0] // (256 if what == "hp" else 1)
        if got != want:
            out.append(f"{who} 의 {what} 이 설계는 {want}, 맵은 {got}")

    def body(who, n, hp, armor, shield=None):
        if unix[n]:
            out.append(f"{who} 가 게임 기본값을 쓴다")
        same(who, "hp", hp, "<I", 228 + n * 4)
        same(who, "armor", armor, "<B", 228 * 7 + n)
        if shield is not None:
            same(who, "shield", shield, "<H", 228 * 5 + n * 2)
    for n in plan.nests:
        body(f"건물 {n['id']}", plan.number(n["unit"]), n["hp"], n["armor"])
    for key, f in plan.foes.items():
        body(f"적 {key}", f["id"], f["hp"], f["armor"], plan.boss.get("shield", 0) if key == plan.boss["foe"] else 0)
        for g in plan.guns(f["id"]):
            same(f"적 {key}", "hit", f["raw"], "<H", 228 * 16 + g * 2)
    same("치료 유닛", "price", plan.d["healer"]["price"], "<H", 228 * 10 + plan.hero["healer"] * 2)
    for (h, e), who, chief in zip(plan.pairs(), ("키우는 유닛", "둘째 병종"), ("영웅", "둘째 병종의 영웅")):
        body(who, h["id"], h["hp"], h["base_armor"])
        body(chief, h["elite"], round(h["hp"] * e["hp"]), e.get("armor", 0))
        same(who, "price", h["price"], "<H", 228 * 10 + h["id"] * 2)
        slow = plan.gun(h["elite"])["ground_cooldown"] / plan.gun(h["id"])["ground_cooldown"]
        for name, n, times in ((who, h["id"], 1), (chief, h["elite"], e["hit"] * slow)):
            for g in plan.guns(n):
                hit, more = (struct.unpack_from("<H", unix, 228 * 16 + shift + g * 2)[0] for shift in (0, 260))
                if abs(hit + more * START_LEVEL - h["hit"] * times) > 1:
                    out.append(f"{name} 의 시작 피해가 설계는 {h['hit'] * times:.0f}, 맵은 {hit + more * START_LEVEL}")
        if any(table["PUNI"][p * 228 + h["id"]] != 1 for p in range(len(plan.seats))):
            out.append(f"{who} 을 뽑을 수 없다")
    levels = {table["PUPx"][(p * 61 + i) + shift] for p in range(len(plan.seats)) for u in plan.squads for i in (u["weapon"], u["armor"]) for shift in (0, 732)}
    if levels != {TOP_LEVEL, START_LEVEL}:
        out.append(f"공·방업 단계가 {sorted(levels)}")
    # 스위치를 보는 조건(11, 20바이트씩 16칸)과 켜는 동작(13, 32바이트씩 64칸)을 모아, 적은 차례대로 번호를 견준다.
    # 옛 splash-cli 는 "Switch 8" 을 80번으로 읽을 때가 있다. 뒤에 붙인 사람의 트리거는 이름을 마음대로 쓰므로 보지 않는다
    text, tail, trig = plan.triggers(), scmap.TRIGGER_SEP.join(plan.extra["triggers"]), table["TRIG"]
    text = text[:len(text) - len(tail)]
    ends = range(0, 2400 * len(re.findall(r"^Trigger\(", text, re.M)), 2400)
    for what, got, name in (("보는", [trig[at + 16] + 1 for t in ends for at in range(t, t + 320, 20) if trig[at + 15] == 11], r"(?<!Set )Switch"),
                            ("켜는", [struct.unpack_from("<I", trig, at + 20)[0] + 1 for t in ends for at in range(t + 320, t + 2368, 32) if trig[at + 26] == 13], "Set Switch")):
        want = [int(n) for n in re.findall(name + r'\("Switch (\d+)"', text)]
        if got != want:
            out.append(f"스위치를 {what} 번호가 {sum(a != b for a, b in zip(got, want)) + abs(len(got) - len(want))}곳 다르다(splash-cli 를 새로 빌드하세요)")
    # 죽음 수를 바꾸는 동작(45)이 게임이 무시하는 자리를 가리키지 않는지, 골격의 변수가 적은 유닛 그대로 들어갔는지 본다. 자리는 0부터, 13이 Current Player 다
    alive = {FOE - 1, 13, *(p - 1 for p in plan.seats)}
    sets = [(t, struct.unpack_from("<I", trig, at + 16)[0], struct.unpack_from("<H", trig, at + 24)[0])
            for t in range(0, len(trig) - 2399, 2400) for at in range(t + 320, t + 2368, 32) if trig[at + 26] == 45]
    lost = sum(who < 12 and who not in alive for _t, who, _u in sets)
    if lost:
        out.append(f"맵에 없는 자리의 죽음 수를 바꾸는 동작이 {lost}개 있다(게임이 무시한다. Player {FOE} 칸을 쓰세요)")
    want = [(FOE - 1 if who == f"Player {FOE}" else 13, plan.number(unit)) for who, unit in re.findall(r'Set Deaths\("([^"]+)", "([^"]+)"', text)]
    if [(who, unit) for t, who, unit in sets if t in ends] != want:
        out.append("변수로 쓰는 유닛이나 자리가 적은 것과 다르다")
    placed = [struct.unpack_from("<IHHH", table["UNIT"], i)[1:] for i in range(0, len(table["UNIT"]), 36)]
    if sorted(placed) != sorted((x, y, n) for n, x, y, *_ in plan.units()):
        out.append("놓인 유닛이 다르다")
    return out


def terrains(name):
    """지형마다 빈 맵을 하나씩 채워 보고 잰다."""
    if name not in terrain.TILESETS:
        raise RecipeError(f"타일셋은 {', '.join(terrain.TILESETS)} 가운데서 고르세요.")
    number, out = terrain.TILESETS.index(name), ["지형\t걷기\t짓기\t두대드 종류"]
    with tempfile.TemporaryDirectory() as temp:
        def blank(ground):
            return scmap.new_map(os.path.join(temp, "blank.scx"), 64, 64, number, ground, melee=False, install=install())
        cli = blank(next(iter(dict.fromkeys(scmap.group_terrain_name(number).values()))))
        kinds, tiles = list(cli.terrain_types()), scmap.tileset_tiles(cli, number)
        doodads = [d["kind"] for d in cli.doodad_catalogue() if d["w"] * d["h"] <= 30]
        for kind in kinds:
            cells = [tiles[t] for row in blank(kind).tiles(20, 20, 20, 20) for t in row]
            walk, dig = (sum(bool(c[i]) for c in cells) / len(cells) for i in (1, 2))
            out.append("\t".join((kind, *("예" if v > .98 else "아니오" if v < .02 else f"{v:.0%}만" for v in (walk, dig)), str(doodads.count(kind)))))
    return out


def sketch(plan, out):
    """재지 않고 지형과 유닛만 놓은 맵을 남긴다. 거절된 설계를 눈으로 볼 때 쓴다. 걸린 것들을 글로 돌려준다."""
    import rules
    work, found = os.path.abspath(out) + ".making.scx", [plan.refused] if plan.refused else []
    try:
        cli = scmap.new_map(work, *plan.size, plan.tileset, plan.d["land"]["wall"], melee=False, install=install())
        try:
            terrain.draw(cli, plan.d)
        except ValueError as e:
            raise RecipeError(str(e))
        scmap.scatter_tile_variants(cli, plan.tileset, random.Random(5), .5)
        try:
            slope(cli, plan)
        except RecipeError as e:
            found.append(str(e))
        doodads = 0
        for step in (lambda: rules.ground(cli, plan), lambda: rules.walks(cli, plan, doodads)):
            try:
                step()
            except (RecipeError, KeyError) as e:
                found.append(str(e))
            doodads = doodads or dress(cli, plan)
        chk = work + ".chk"
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_units({name: body for name, body in sections}, plan)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        os.unlink(chk)
        os.replace(work, out)
        return found, doodads
    finally:
        for path in (work, work + ".chk"):
            if os.path.exists(path):
                os.unlink(path)


def slope(cli, plan):
    try:
        plan.ramp_cells = terrain.ramps(cli, plan.d)
    except ValueError as e:
        raise RecipeError(str(e))


def make_land(plan, path):
    """지형과 로케이션만 있는 맵을 만들고 잰 값을 돌려준다."""
    import rules
    cli = scmap.new_map(path, *plan.size, plan.tileset, plan.d["land"]["wall"], melee=False, install=install())
    try:
        terrain.draw(cli, plan.d)
    except ValueError as e:
        raise RecipeError(str(e))
    scmap.scatter_tile_variants(cli, plan.tileset, random.Random(5), .5)
    slope(cli, plan)
    rules.ground(cli, plan)
    doodads = dress(cli, plan)
    return rules.walks(cli, plan, doodads)


# --- 만들기 ---

def furnish(plan, path):
    """지형 맵에 사람, 글, 유닛, 능력치, 트리거를 넣는다."""
    cli, chk, texts = scmap.Cli(path, install()), path + ".chk", plan.d["texts"]
    foe_race = "zerg" if "Zerg" in plan.nests[0]["unit"] else "protoss" if "Protoss" in plan.nests[0]["unit"] else "terran"
    try:
        cli.set_map_name(plan.say("title"), plan.say("description"))
        scmap.setup_usemap_players(cli, len(plan.seats), [FOE], plan.hero["race"], foe_race)
        for number, name in enumerate(texts["forces"] + [" ", " "], 1):
            cli.edit("force", "set", path, str(number), "--name", name, "--random-allies", "off")
        cli.edit("unitdef", "sync-weapons", path, install())
        for name, shown in plan.names().items():
            cli.edit("unitdef", "set", path, name, "--name", shown)
        cli.run("chk", path, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, plan)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(path)
        cli.run("roundtrip", chk, path)
        cli.apply_triggers(plan.triggers())
        cli.apply_briefing(plan.briefing())
        fix_names.apply(path)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
    finally:
        if os.path.exists(chk):
            os.unlink(chk)


def build(plan, out, gate=True):
    """설계를 재고 맵을 만든다. 모두 통과한 뒤에만 out 자리에 놓는다."""
    import balance
    work = os.path.abspath(out) + ".making.scx"
    try:
        found = make_land(plan, work)
        if gate:
            found["games"] = balance.gate(plan, found["far"])
        furnish(plan, work)
        wrong = reread(plan, work)
        if wrong:
            raise RecipeError("만든 맵을 다시 읽으니 설계와 다릅니다. 골격의 잘못입니다: " + "; ".join(wrong[:6]))
        os.replace(work, out)
        return found
    finally:
        if os.path.exists(work):
            os.unlink(work)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", nargs="?", help="만들 .scx 경로")
    p.add_argument("--design", help="설계 JSON. 맵의 내용이 모두 들어 있다")
    p.add_argument("--unit", help="키우는 유닛을 바꾼다 (기본은 설계에 적힌 유닛)")
    p.add_argument("--options", help="선택 항목(options)만 담은 JSON 조각. 설계의 options 대신 쓴다")
    p.add_argument("--extra", help="설계 목록에 더할 것과 locations, units, unit_names, triggers 를 적은 JSON")
    p.add_argument("--extra-triggers", help="맨 뒤에 붙일 트리거 글 파일")
    p.add_argument("--land", action="store_true", help="재지 않고 지형과 유닛만 놓은 맵을 out 에 남긴다. 거절된 설계를 눈으로 볼 때 쓴다")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 설계만 잰다")
    p.add_argument("--list-units", action="store_true", help="고를 수 있는 유닛을 보여 준다")
    p.add_argument("--show-state", action="store_true", help="쓰고 있는 스위치와 로케이션을 보여 준다")
    p.add_argument("--form", action="store_true", help="설계 파일의 칸을 모두 보여 준다")
    p.add_argument("--list-terrain", metavar="타일셋", help="그 타일셋의 지형 이름과, 걸을 수 있는지, 지을 수 있는지, 두대드 수를 보여 준다")
    args = p.parse_args()
    if args.form:
        print("\n".join(form.table()))
        return
    if args.list_terrain:
        print("\n".join(terrains(args.list_terrain)))
        return
    if args.list_units:
        units = roster()
        label = {r["id"]: r["label"] for r in units["heroes"] + units["seconds"]}
        for row in units["heroes"]:
            print(row["id"], row["label"], "영웅: " + row["elite_label"], "치료: " + row["healer_label"], "둘째 병종: " + label[units["partner"][str(row["id"])]], sep="\t")
        return
    if not args.design:
        raise RecipeError(ASK)
    plan = Plan(unit_table(), with_options(args.design, args.options), args.unit, args.extra, args.extra_triggers, loose=args.land)
    if args.show_state:
        print(plan.state())
        return
    if not args.check and (not args.out or not args.out.lower().endswith(".scx")):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if args.land:
        found, doodads = sketch(plan, args.out)
        print(f"지형과 유닛만 놓았습니다(놀 수 없는 맵): {args.out}\n바위와 풀 {doodads}개")
        print("\n".join("고칠 것: " + f for f in found) or "지형에서 걸리는 것은 없습니다. 난이도는 아직 재지 않았습니다.")
        return
    with tempfile.TemporaryDirectory() as temp:
        found = build(plan, os.path.join(temp, "check.scx") if args.check else args.out)
    print(f"{plan.names_['hero']}{' + ' + plan.names_['second'] if plan.second else ''} 키우기, 건물 {len(plan.nests)}채, 방 {len(plan.rooms)}곳" + ("" if args.check else f" → {args.out}"))
    asked = plan.d["land"].get("doodads")
    print(f"바위와 풀 {found['doodads']}개" + (f" (적은 것은 {asked}개, 더 놓을 자리가 없음)" if asked and asked > found["doodads"] else ""))
    print("본진에서 건물까지(타일):", ", ".join(f"{n['id']} {found['far'][n['id']]:.0f}" for n in plan.nests))
    for row in found["games"]:
        print(row)


if __name__ == "__main__":
    sys.modules["recipe"] = sys.modules["__main__"]
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
