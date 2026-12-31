"""설계 파일을 받아 미로 디펜스 맵을 만든다. 여기에는 놀이의 뼈대만 있고, 맵마다 달라지는 것은 모두 설계에 있다.

    python3 recipe.py                                     무엇을 정해야 하는지 보여 준다
    python3 recipe.py --design 내설계/design.json out.scx  최소 품질을 확인하고 맵을 만든다
        [--options 조각.json] [--swap 이름=유닛]... [--extra 더할것.json] [--extra-triggers 더할트리거.txt] [--check] [--preview] [--list-units]
    python3 recipe.py --format                            설계 파일의 칸을 모두 보여 준다

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다. 설계하는 순서는 NOTES.md 에 있다.
"""
import argparse
import copy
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
import form      # noqa: E402
from form import TILESETS     # noqa: E402

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402

FRAMES = 1000 / 42            # Fastest 1초의 프레임 수
CYCLE = 2 / FRAMES            # 하이퍼 트리거를 깔았을 때 트리거가 한 바퀴 도는 초
MASTER = "Player 8"           # 난이도 시계와 하이퍼 트리거. 네 번째 레인의 적도 맡는다
PACE = {"step": 2.5, "foe": (20, 240)}     # 가장 긴 단계 / 가장 짧은 단계, 한 종류의 적이 나오는 시간(초)
COOLDOWN, MAX_RANGE, SEEK_RANGE = 0x656FB8, 0x657470, 0x662DB8     # EUD 자리: 무기의 공격 간격(1바이트)과 사거리(4바이트, 픽셀), 유닛이 적을 찾는 거리(1바이트, 타일)
DEATHS_TABLE = 0x58A364       # EPD 0 의 주소
CROWD = 12                    # 나온 자리에 이만큼 서 있으면 더 내주지 않는다. 설 자리가 없으면 값만 빠지기 때문이다
SPOILED = "못쓰는맵"            # 거절된 설계를 눈으로 보려고 남기는 맵의 이름 앞에 붙인다

# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다.
# 사람 칸에는 그 사람이 스스로 쓰는 값만 둔다. 아무도 없거나 나간 자리와 9~12번 칸에 하는 Set Deaths 는 게임이 무시한다.
HERE_NOW = "Dark Swarm"                   # 적: 이 레인에 사람이 있으면 1 이상. 사람이 늘 채우고 적이 깎는다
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
SPARE_SIGNS = [221, 222, 223, 224, 225, 226, 227]     # 같은 것을 파는 발판이 또 있을 때. 이름은 유닛 종류마다 하나라 물건이 같으면 값이 섞인다
PAD, START_PAD = 195, 196
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로"), "와": ("과", "와")}

# 글에 {노랑} 처럼 적는 색과 게임 안의 코드. 쓰는 기준은 recipes/README.md 의 '글 > 색' 이다
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "빨강": 6, "초록": 7}
TAG = re.compile(r"(?<!\$)\{(" + "|".join(COLORS) + r")\}")
PLAIN = ("title", "description", "forces", "briefing")       # 색을 안 쓰는 글. 화면마다 같은 코드가 다른 색으로 나온다
LOUD = ("begin", "step", "last", "leak", "low", "poor", "victory", "defeat")      # 색만 봐도 무슨 일인지 갈려야 하는 글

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
NAMES = {"coin": "코인으로 쓰는 유닛. ${kills} 킬마다 하나 나온다는 것도 적는다", "starter": "시작 발판에 올리는 유닛", "start_pad": "시작 발판", "pad": "사는 발판",
         "unit": "파는 유닛의 이름표. ${unit} ${coins}", "minerals": "미네랄 발판의 물건. ${amount} ${coins}", "lives": "라이프 발판의 물건. ${amount} ${coins}",
         "energy": "마나 발판의 물건. ${coins}", "draws": "뽑기 물건의 이름 목록(뽑기 발판 차례대로). ${coins}, 꽝이 있으면 ${blank}(꽝이 나올 확률 %)"}
PRICED = {"coin": ("kills",), "unit": ("unit", "coins"), "minerals": ("amount", "coins"), "lives": ("amount", "coins"), "energy": ("coins",), "draws": ("coins",)}


class RecipeError(Exception):
    """설계를 받을 수 없는 까닭. groups 는 {종류: [까닭]} 이다."""

    def __init__(self, message="", groups=None):
        self.groups = {k: v for k, v in (groups or {}).items() if v}
        if self.groups:
            count = sum(map(len, self.groups.values()))
            message = f"설계를 고쳐야 합니다({count}군데)." + "".join(
                f"\n\n[{kind}]\n- " + "\n- ".join(dict.fromkeys(rows)) for kind, rows in self.groups.items())
        super().__init__(message)


def load(path, wrong=None):
    """JSON 을 읽는다. 두 번 적은 칸은 wrong 에 모으고, wrong 이 없으면 바로 거절한다."""
    try:
        out, twice = form.read(path)
    except OSError as e:
        raise RecipeError(f"파일을 열 수 없습니다: {e.filename}")
    except ValueError as e:
        raise RecipeError(str(e))
    rows = [f"{os.path.basename(path)}: '{key}' 칸을 같은 묶음에 두 번 적었습니다. 하나만 남기세요. 그대로 두면 앞의 값은 버려집니다" for key in twice]
    if rows and wrong is None:
        raise RecipeError(groups={"형식": rows})
    if wrong is not None:
        wrong += rows
    return out


def optioned(path, piece):
    """설계에 선택 항목 조각을 얹는다. 조각은 {"options": {...}} 이고, 설계의 options 대신 쓴다."""
    if not piece:
        return path
    more = load(piece)
    if not isinstance(more, dict) or {k for k in more if not k.startswith("_")} != {"options"}:
        raise RecipeError(f"{os.path.basename(piece)}: 맨 위에는 options 칸 하나만 적습니다")
    out = load(path)
    if isinstance(out, dict):
        out["options"] = more["options"]
    return out


def epd(address):
    """주소가 담긴 4바이트 칸의 EPD 와, 그 칸 안에서 몇 비트 밀어야 하는지."""
    return (address - DEATHS_TABLE) // 4, address % 4 * 8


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


def bare(text):
    """색 표시를 뺀 글. 길이를 재거나 색을 안 쓰는 화면에 넣을 때 쓴다."""
    return re.sub(r"[\x01-\x09\x0b-\x1f]", "", TAG.sub("", text))


def escape(text):
    """색 코드를 트리거 글에 적는 꼴로."""
    return re.sub(r"[\x01-\x09\x0b-\x1f]", lambda m: f"\\x{ord(m[0]):02X}", text)


def real(clock):
    """화면 시계의 숫자가 실제로 걸리는 초. Countdown Timer 는 Fastest 에서 실제 초보다 빨리 준다."""
    return clock * scmap.GAME_TIME_UNIT


def times(text):
    """글에 적힌 시간을 모두 초로. '1분 30초' 는 90."""
    return [int(m[1] or 0) * 60 + int(m[2] or 0) for m in re.finditer(r"(?:(\d+)\s*분(?!의)\s*)?(?:(\d+)\s*초(?!보))?", text) if m[1] or m[2]]


def cycles(seconds):
    return max(1, round(seconds / CYCLE))


class Design:
    """설계 한 벌. 꼴이 맞는지 보고, 유닛 이름을 게임 번호로 바꾸고, 트리거와 배치를 짠다."""

    def __init__(self, stats, source, swap=None, extra_triggers="", extra=None, strict=True, home=None):
        """strict 가 거짓이면 놀이의 뼈대나 글이 모자라도 땅까지는 그릴 수 있게 problems 에 모아 두기만 한다. home 은 글과 지형 파일이 있는 폴더다."""
        self.stats, self.home = stats, home or HERE
        wrong = []
        if isinstance(source, str):
            self.home = os.path.dirname(os.path.abspath(source))
            source = load(source, wrong)
        rows = form.check(source)
        if isinstance(source, dict) and isinstance(source.get("text"), str):
            source = {**source, "text": load(os.path.join(self.home, source["text"]), wrong)}
        if isinstance(source, dict) and "text" in source:
            if isinstance(source["text"], dict):
                for path, known, words in (("text", TEXT, source["text"]), ("text.names", NAMES, source["text"].get("names", {}))):
                    rows += [(f"{path}.{key}", f"모르는 칸이라 쓰이지 않습니다.{form.near(key, known)}") for key in words
                             if key not in known and key != "names" and not key.startswith("_")]
                roles = source.get("options")
                roles = roles.get("eud_roles") if isinstance(roles, dict) else None
                rows += [(f"options.eud_roles.text.{key}", f"모르는 칸이라 쓰이지 않습니다.{form.near(key, TEXT)}")
                         for key in (roles.get("text") if isinstance(roles, dict) and isinstance(roles.get("text"), dict) else {}) if key not in TEXT]
            else:
                rows.append(("text", "{칸: 글} 이거나 그것을 담은 파일 이름이어야 합니다"))
        wrong += [f"{at}: {why}" for at, why in rows]
        if wrong:
            raise RecipeError(groups={"형식": wrong})
        self.data, self.extra_triggers = source, extra_triggers
        self.extra = {"locations": {}, "units": []}
        for more in (source.get("extra", {}), extra or {}):
            self.extra["locations"].update(more.get("locations", {}))
            self.extra["units"] += more.get("units", [])
        self.roster = load(os.path.join(HERE, "data", "units.json"))
        m = source["map"]
        self.wide, self.high = m["size"]
        self.tileset = TILESETS.index(m["tileset"])
        self.lanes, self.hall, self.pads = source["lanes"], source["hall"], source["hall"]["pads"]
        self.seats = range(1, len(self.lanes) + 1)
        self.eco, self.up, self.text = source["economy"], source["upgrade"], source["text"]
        self.problems = {"유닛": self._cast(swap or {})}
        if self.problems["유닛"]:
            raise RecipeError(groups=self.problems)
        self.plain, self.roles = copy.deepcopy((self.guns, self.foes)), source.get("options", {}).get("eud_roles")
        if self.roles:
            self.problems = {"선택 항목": self._roles(swap or {})}
            if self.problems["선택 항목"]:
                raise RecipeError(groups=self.problems)
        self.problems = {"뼈대": self._steps() + self._shape(), "글": self._letters()}
        if strict and any(self.problems.values()):
            raise RecipeError(groups=self.problems)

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
        """이름표(id) → 유닛. guns 는 쏘는 유닛, foes 는 적이다. swap 으로 바꾸면 힘이 비슷하게 값을 다시 푼다. 까닭들을 돌려준다."""
        d, wrong, cells, self.guns, self.foes, self.caster = self.data, [], {}, {}, {}, None
        known = set(d["units"]) | {s["id"] for s in d["stages"]} | {"coin", "caster"}
        for key in swap:
            if key not in known:
                wrong.append(f"--swap: 설계에 없는 이름입니다: {key}. 쓸 수 있는 이름: {', '.join(sorted(known))}")

        def pick(at, key, word, group):
            try:
                cells[at] = self.find(swap.get(key, word), group)
                return cells[at]
            except RecipeError as e:
                wrong.append(f"{'--swap ' + key if key in swap else at}: {e}")
        for key, u in d["units"].items():
            if key in ("coin", "caster", "minerals", "lives"):
                wrong.append(f"units.{key}: 레시피가 쓰는 이름입니다. 다른 이름표를 지으세요")
            row = pick(f"units.{key}.unit", key, u["unit"], "guns")
            if row:
                self.guns[key] = {**row, **self.weapon(row["id"]), "coins": u["coins"], "damage": u["damage"], "plus": u["plus"]}
                if self.guns[key]["lab"] not in LABS:
                    wrong.append(f"units.{key}.unit: {row['label']} 의 공격 업그레이드 건물을 모릅니다")
        names = set()
        for i, s in enumerate(d["stages"], 1):
            row = pick(f"stages[{i}].foe", s["id"], s["foe"], "foes")
            if s["id"] in names or s["id"] in d["units"] or s["id"] in ("coin", "caster"):
                wrong.append(f"stages[{i}].id: 이미 쓴 이름표입니다: {s['id']}. 다른 이름을 적으세요. 같은 적을 더 단단하게 하려면 줄을 "
                             "나누지 말고 steps 에 숫자를 더하세요")
            elif row:
                self.foes[s["id"]] = {**row, "hp": s["hp"], "armor": s["armor"], "size": self.stats[str(row["id"])]["size"]}
            names.add(s["id"])
        if "caster" in d:
            row = pick("caster.unit", "caster", d["caster"]["unit"], "casters")
            self.caster = {**d["caster"], **row} if row else None
        self.coin = pick("coin", "coin", d["coin"], "coins")
        used, armed = {}, {}
        for at, row in cells.items():
            first = used.setdefault(row["id"], at)
            if first != at:
                more = ". 같은 적을 더 단단하게 하려면 한 줄에 두고 steps 에 숫자를 더하세요" if first[:6] == at[:6] == "stages" else ""
                wrong.append(f"{at}: '{row['label']}' 유닛은 {first} 에서 이미 씁니다. 함께 쓸 수 없습니다. 체력·방어력·이름은 유닛 종류마다 "
                             f"하나뿐이라 마지막 값만 남습니다. 한쪽을 다른 유닛으로 바꾸세요{more}")
                continue
            for w in self.weapons(row["id"]):
                other = armed.setdefault(w, at)
                if other != at and "units" in (at[:5], other[:5]):
                    wrong.append(f"{at}: '{row['label']}' 유닛은 {other} 의 '{cells[other]['label']}' 유닛과 무기가 같아 함께 쓸 수 없습니다. 피해는 "
                                 "무기마다 하나뿐입니다. 한쪽을 다른 유닛으로 바꾸세요")
        if wrong:
            return wrong
        self._refit(swap)
        self.starter = next(r for r in self.roster["coins"] if r["id"] not in used and not self.weapons(r["id"]) & set(armed))
        self.labs = [n for n in LABS if n in {g["lab"] for g in self.guns.values()}]
        return wrong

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
                # 자주 쏘는 유닛은 한 발을 줄이는 대신 값을 올린다. 한 발이 약해지면 방어력을 못 뚫어 역할이 사라진다
                coins = min(12, max(g["coins"], round(g["coins"] / k)))
                k *= coins / g["coins"]
                self.pads = [{**p, "prizes": [[key, max(1, round(z[1] * g["coins"] / coins))] if z and z[0] == key else z for z in p["prizes"]]}
                             if p["gives"] == "draw" else p for p in self.pads]
                g["coins"], g["damage"], g["plus"] = coins, max(1, round(g["damage"] * k)), max(1, round(g["plus"] * k))

    def _roles(self, swap):
        """선택 항목 eud_roles: 공격 간격과 사거리를 바꾼다. 게임의 표는 무기마다 하나라 그 무기를 드는 모두가 함께 바뀐다. 까닭들을 돌려준다."""
        wrong, at, rows, text = [], "options.eud_roles", self.roles["units"], self.roles["text"]
        if len(rows) < 2:
            wrong.append(f"{at}.units: 두 유닛 넘게 적으세요. 하나만 바꾸면 역할이 갈리지 않고 그 유닛만 세지거나 약해집니다")
        for key, new in rows.items():
            here, gun = f"{at}.units.{key}", self.guns.get(key)
            if not gun:
                wrong.append(f"{here}: units 에 없는 이름표입니다.{form.near(key, self.guns)}")
                continue
            if key in swap:
                wrong.append(f"{here}: --swap 으로 바꾼 유닛입니다. 여기 적은 피해와 간격은 바꾸기 전 유닛에 맞춘 값입니다. 설계의 units.{key}.unit 을 고친 다음 "
                             "balance.py --options --tune 으로 다시 맞추세요")
            body = next(self.stats[str(i)] for i in self.parts(gun["id"]) if self.stats[str(i)]["ground_weapon"] != 130)
            own = gun["range"] - body["ground_range"] // 32          # 업그레이드로 늘거나 타고난 몫. 게임이 표의 값에 더한다
            if new["cooldown"] < body["ground_cooldown"]:
                wrong.append(f"{here}.cooldown: {gun['label']} 의 원래 간격은 {body['ground_cooldown']} 입니다. 그보다 짧게는 못 합니다. 쏘는 동작이 끝나야 다음을 쏘므로 "
                             "적은 만큼 빨라진다는 보장이 없습니다")
            if new["range"] <= own:
                wrong.append(f"{here}.range: {gun['label']} 는 사거리에 {own} 이 저절로 더해집니다. {own + 1} 이상이어야 합니다")
            gun.update(range=new["range"], cooldown=new["cooldown"] / FRAMES, frames=new["cooldown"], own=own, arm=body["ground_weapon"],
                       damage=new.get("damage", gun["damage"]), plus=new.get("plus", gun["plus"]))
        for key, new in self.roles.get("stages", {}).items():
            if key not in self.foes:
                wrong.append(f"{at}.stages.{key}: stages 에 없는 이름표입니다.{form.near(key, self.foes)}")
            elif key in swap:
                wrong.append(f"{at}.stages.{key}: --swap 으로 바꾼 적입니다. 여기 적은 체력은 바꾸기 전 적에 맞춘 값입니다. 설계를 고친 다음 balance.py --options --tune 으로 다시 맞추세요")
            else:
                self.foes[key].update({k: v for k, v in new.items() if k in ("hp", "armor")})
        if wrong:
            return wrong
        mine = [self.guns[k] for k in rows]
        fast, slow = (f([g["cooldown"] for g in mine]) for f in (min, max))
        near, far = (f([g["range"] for g in mine]) for f in (min, max))
        if slow < 2 * fast or far < near + 3:
            wrong.append(f"{at}.units: 역할이 갈리지 않습니다. 가장 느린 간격이 가장 짧은 간격의 2배, 가장 먼 사거리가 가장 짧은 사거리보다 3타일은 넘어야 합니다. "
                         f"지금은 {slow / fast:.1f}배, {far - near}타일입니다")
        for i, a in enumerate(rows):
            for b in list(rows)[i + 1:]:
                x, y = self.guns[a], self.guns[b]
                if abs(x["range"] - y["range"]) < 2 and max(x["cooldown"], y["cooldown"]) < 1.5 * min(x["cooldown"], y["cooldown"]):
                    wrong.append(f"{at}.units.{b}: {a} 와 간격도 사거리도 비슷합니다. 간격을 1.5배 넘게 벌리거나 사거리를 2타일 넘게 벌리세요")
        # 같은 무기를 드는 다른 유닛이 있으면 그 유닛도 함께 바뀐다
        ids = {s["name"]: int(i) for i, s in self.stats.items()}
        others = [(k, g["id"]) for k, g in self.guns.items()] + [(k, f["id"]) for k, f in self.foes.items()]
        others += [("caster", self.caster["id"])] if self.caster else []
        others += [("coin", self.coin["id"]), ("시작 발판의 유닛", self.starter["id"])]
        others += [(f"extra.units 의 {u[0]}", ids.get(u[0], u[0])) for u in self.extra["units"] if u and str(ids.get(u[0], u[0])) in self.stats]
        for key in rows:
            for name, number in others:
                if name != key and self.guns[key]["arm"] in self.weapons(number):
                    wrong.append(f"{at}.units.{key}: {name} 도 같은 무기를 들어 함께 바뀝니다. 한쪽을 다른 유닛으로 바꾸세요")
        for key, why in (("description", "방을 고를 때 보이는 소개"), ("objectives", "바꾼 유닛이 어떻게 쏘는지 알려 주는 목표 글")):
            if not isinstance(text.get(key), str) or not text[key].strip():
                wrong.append(f"{at}.text.{key}: 빠졌습니다. {why}입니다")
        if not wrong:
            if "EUD" not in text["description"]:
                wrong.append(f"{at}.text.description: 맵 소개에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다")
            for key in rows:
                if not re.search(r"\$\{" + re.escape(key) + r"[를가는로와]?\}", text["objectives"]):
                    wrong.append(f"{at}.text.objectives: ${{{key}}} 가 없습니다. 원래와 다르게 쏘는 유닛이니 가까이 쏘는지 멀리 쏘는지 알려 주세요")
        self.text = {**self.text, **text}
        return wrong

    def memory(self):
        """eud_roles 가 바꾸는 자리: [(EPD, 값, 마스크)]. 1바이트 자리는 옆 유닛의 값을 건드리지 않게 그 바이트만 바꾼다.

        적을 찾는 거리는 게임이 열릴 때 사거리에서 한 번 셈해 두므로 사거리를 바꾸면 함께 적어야 한다.
        골리앗은 몸이 적을 찾고 포탑이 쏘므로 둘 다 적는다.
        """
        out = []
        for key in self.roles["units"] if self.roles else ():
            g = self.guns[key]
            cells = [(COOLDOWN + g["arm"], g["frames"], 0xFF), (MAX_RANGE + g["arm"] * 4, (g["range"] - g["own"]) * 32, 0xFFFFFFFF)]
            cells += [(SEEK_RANGE + i, g["range"] - g["own"], 0xFF) for i in self.parts(g["id"])]
            for address, value, mask in cells:
                at, shift = epd(address)
                out.append((at, value << shift, mask << shift))
        return out

    def notice(self):
        """만들 때 화면에 알리는 말. EUD 를 안 쓰면 비어 있다."""
        if not self.roles:
            return ""
        return f"이 맵은 EUD 를 씁니다(eud_roles). 시작할 때 {len(self.memory())}자리를 한 번 바꿉니다: " + ", ".join(
            f"{self.guns[k]['label']} 간격 {self.guns[k]['frames']}프레임 사거리 {self.guns[k]['range']}" for k in self.roles["units"])

    def baked(self):
        """바꾼 유닛과 다시 푼 값을 설계에 옮겨 적은 것. balance.py --tune 이 여기서 시작한다."""
        d = copy.deepcopy(self.data)
        guns, foes = self.plain
        for key, g in guns.items():
            d["units"][key].update(unit=g["label"], coins=g["coins"], damage=g["damage"], plus=g["plus"])
        for s in d["stages"]:
            s.update(foe=foes[s["id"]]["label"], hp=foes[s["id"]]["hp"])
        if self.roles:            # 켰을 때의 값은 선택 항목 안에만 적는다. 껐을 때의 값은 건드리지 않는다
            mine = d["options"]["eud_roles"]
            for key, row in mine["units"].items():
                row.update(damage=self.guns[key]["damage"], plus=self.guns[key]["plus"])
            mine["stages"] = {key: {"hp": f["hp"], "armor": f["armor"]} for key, f in self.foes.items()}
        d["coin"], d["hall"]["pads"] = self.coin["label"], copy.deepcopy(self.pads)
        if self.caster:
            d["caster"]["unit"] = self.caster["label"]
        return d

    def hit(self, gun, level, foe):
        """한 발이 이 적에게 주는 피해."""
        return max(.5, (gun["damage"] + gun["plus"] * level - foe["armor"]) * SIZE_FACTOR[gun["type"]][foe["size"] - 1])

    def _steps(self):
        """단계 목록: (적 이름표, 체력 %, 초, 나오는 간격). 까닭들을 돌려준다."""
        self.steps, wrong = [], []
        for i, s in enumerate(self.data["stages"], 1):
            if any(not isinstance(hp, int) or not 1 <= hp <= 100 for hp in s["steps"]) or s["steps"] != sorted(s["steps"]):
                wrong.append(f"stages[{i}].steps: 1~100 사이의 체력(%)을 작은 것부터 적어야 합니다. 지금: {s['steps']}")
            self.steps += [(s["id"], hp, real(s["clock"]), s["gap"]) for hp in s["steps"]]
        self.slots = {hp: i for i, hp in enumerate(sorted({s[1] for s in self.steps}), 3)}   # 1, 2번은 산 유닛이 쓴다
        if len(self.slots) > 62:
            wrong.append("stages[].steps: 서로 다른 체력(%)은 62가지까지 쓸 수 있습니다")
        return wrong

    # --- 원본의 핵심과 꼴 ---

    def _shape(self):
        """이 놀이의 뼈대에서 벗어난 까닭들."""
        wrong, gives = [], [p["gives"] for p in self.pads]
        for kind, why in (("unit", "코인으로 유닛을 사는 것"), ("minerals", "코인을 미네랄로 바꿔 업그레이드하는 것"),
                          ("lives", "코인으로 라이프를 사는 것"), ("draw", "코인을 걸고 뽑는 것")):
            if kind not in gives:
                wrong.append(f"hall.pads: gives 가 {kind} 인 발판이 없습니다. {why}은 이 놀이의 핵심입니다")
        for i, p in enumerate(self.pads, 1):
            kind = p["gives"]
            if kind == "unit" and p["unit"] != "caster" and p["unit"] not in self.guns:
                wrong.append(f"hall.pads[{i}].unit: units 에 없는 이름표입니다: {p['unit']}.{form.near(p['unit'], self.guns)}")
            if (kind == "energy" or p.get("unit") == "caster") and not self.caster:
                wrong.append(f"hall.pads[{i}]: caster 가 설계에 없습니다. caster 를 적거나 이 발판을 빼세요")
            if kind == "draw":
                if len(p["prizes"]) not in (2, 4, 8, 16):
                    wrong.append(f"hall.pads[{i}].prizes: 2, 4, 8, 16칸 가운데 하나여야 합니다. 지금 {len(p['prizes'])}칸. 한 칸의 확률이 모두 같습니다")
                for prize in p["prizes"]:
                    if prize and (not isinstance(prize, list) or len(prize) != 2 or prize[0] not in {"minerals", "lives", *self.guns}
                                  or not isinstance(prize[1], int) or prize[1] < 1):
                        wrong.append(f"hall.pads[{i}].prizes: 상품은 [이름표, 수], [\"minerals\", 수], [\"lives\", 수], [](꽝) 로 적습니다. 지금: {prize}")
                    elif prize and prize[0] in self.guns and prize[1] > CROWD:
                        wrong.append(f"hall.pads[{i}].prizes: 유닛은 한 번에 {CROWD}기까지만 줄 수 있습니다. 지금: {prize}")
        if gives.count("draw") > len(DRAW_SIGNS):
            wrong.append(f"hall.pads: 뽑기 발판은 {len(DRAW_SIGNS)}개까지입니다")
        plain = {(p["gives"], p.get("coins"), p.get("amount")) for p in self.pads if p["gives"] in SIGNS}
        if len(plain) - len({w[0] for w in plain}) > len(SPARE_SIGNS):
            wrong.append(f"hall.pads: 미네랄·라이프·마나 발판이 너무 많아 값을 보여 줄 견본이 모자랍니다. 종류마다 하나를 빼고 {len(SPARE_SIGNS)}개까지 더 놓을 수 있습니다")
        sold = {p["unit"] for p in self.pads if p["gives"] == "unit"}
        for key in self.guns:
            if key not in sold:
                wrong.append(f"units.{key}: 파는 발판이 hall.pads 에 없습니다. 발판을 더하거나 이 유닛을 빼세요")
        if self.caster and ("caster" not in sold or "energy" not in gives):
            wrong.append("caster: 파는 발판(unit: caster)과 마나를 채우는 발판(gives: energy)이 hall.pads 에 모두 있어야 합니다")
        if len(self.labs) < 2:
            wrong.append("units: 공격 업그레이드가 한 갈래뿐입니다. 어느 계열을 키울지 고르는 것이 이 놀이의 핵심이니 다른 계열의 유닛을 넣으세요")
        if len(self.data["stages"]) < 3 or len(self.steps) < 8:
            wrong.append(f"stages: 적은 3종류, 단계(steps 의 숫자)는 모두 8개가 넘어야 합니다. 지금 {len(self.data['stages'])}종류 {len(self.steps)}단계. "
                         "같은 적이 점점 단단해지다가 다음 적으로 바뀌는 것이 긴장이 오르는 방식입니다")
        minutes = sum(s[2] for s in self.steps) / 60
        if not 6 <= minutes <= 16:
            wrong.append(f"stages[].clock: 단계가 실제로 모두 {minutes:.1f}분 걸립니다. 원본은 약 9분이고 6~16분 안이어야 합니다. clock 이나 단계 수를 고치세요")
        wrong += self._pace()
        if self.up["top"] < self.up["start"] + 10:
            wrong.append("upgrade.top: start 보다 10 이상 커야 합니다. 업그레이드가 일찍 끝나면 코인을 쓸 곳이 없어집니다")
        for key in self.data["plan"]["guns"]:
            if key not in self.guns:
                wrong.append(f"plan.guns.{key}: units 에 없는 이름표입니다.{form.near(key, self.guns)}")
        if not self.data["plan"]["guns"]:
            wrong.append("plan.guns: 비었습니다. 어떤 유닛을 섞는 것이 뜻한 방법인지 적으세요")
        return wrong

    def _pace(self):
        """단계 사이의 시간. 한 적만 오래 붙들고 다른 적은 휙 지나가면 긴장이 오르내리지 않는다."""
        wrong = []
        rows = [(i, real(s["clock"]) * len(s["steps"]), s) for i, s in enumerate(self.data["stages"], 1)]
        long, short = max(r[2]["clock"] for r in rows), min(r[2]["clock"] for r in rows)
        if long > PACE["step"] * short:
            wrong.append(f"stages[].clock: 시계가 {short} 에서 시작하는 단계와 {long} 에서 시작하는 단계가 있습니다. 가장 긴 단계가 가장 짧은 단계의 {PACE['step']}배를 넘지 않게 하세요")
        for i, total, s in rows:
            if not PACE["foe"][0] <= total <= PACE["foe"][1]:
                wrong.append(f"stages[{i}]: {s['id']} 가 실제로 모두 {total:.0f}초 나옵니다(clock x 0.672 x steps 의 개수). {PACE['foe'][0]}~{PACE['foe'][1]}초여야 합니다. "
                             + ("무엇으로 잡는지 알아보기도 전에 지나가니 늘리세요" if total < PACE["foe"][0] else "같은 적만 오래 나와 지루하니 줄이거나 적을 하나 더 넣으세요"))
        return wrong

    def _letters(self):
        wrong, mine = [], self.roles["text"] if self.roles else {}
        for key, (when, width, lines) in TEXT.items():
            value, at = self.text.get(key), f"options.eud_roles.text.{key}" if key in mine else f"text.{key}"
            if not value:
                wrong.append(f"{at} 가 비었습니다: {when}")
                continue
            for part in value if isinstance(value, list) else [value]:
                rows = bare(part).split("\n")
                if not part.strip():
                    wrong.append(f"{at} 에 빈 글이 있습니다: {when}")
                if len(rows) > lines or any(len(r) > width for r in rows):
                    wrong.append(f"{at} 가 너무 깁니다. {width}자씩 {lines}줄까지입니다")
        for s in self.data["stages"]:
            news = bare(s["news"])
            if not news.strip() or len(news) > 80 or any(len(r) > 48 for r in news.split("\n")):
                wrong.append(f"stages.{s['id']}.news 는 48자씩 2줄까지입니다. 새 적의 특징과 무엇으로 잡는지를 적습니다")
        wrong += self._paint(mine)
        # 화면에 시계가 떠 있으니 글의 시간도 시계의 숫자여야 한다. 직접 적은 숫자는 설계를 고치면 어긋난다
        for at, part in [(f"text.{k}", x) for k in TEXT for x in (self.text.get(k) if isinstance(self.text.get(k), list) else [self.text.get(k) or ""])] \
                + [(f"stages.{s['id']}.news", s["news"]) for s in self.data["stages"]]:
            for m in re.finditer(r"(\d+|\$\{[^}]*\})\s*(?:초(?!보)|분(?!의))", part):
                if not re.fullmatch(r"\$\{ready\}\s*초", m[0]):
                    wrong.append(f"{at}: '{m[0]}' 처럼 시간을 직접 적지 않습니다. 화면 시계와 어긋납니다. 준비 시간은 ${{ready}}초 로 적고, 다른 시간은 빼거나 단계로 적으세요")
        names = self.text.get("names", {})
        for key, what in NAMES.items():
            if key == "energy" and not self.caster:
                continue
            if not names.get(key):
                wrong.append(f"text.names.{key} 가 비었습니다: {what}")
        # 값은 사기 전에 그 자리에서 보여야 한다. 견본 이름이 곧 값표다
        blanks = [100 * p["prizes"].count([]) for p in self.pads if p["gives"] == "draw"]
        for key, must in PRICED.items():
            value = names.get(key) or []
            for i, part in enumerate(value if isinstance(value, list) else [value]):
                need = must + (("blank",) if key == "draws" and i < len(blanks) and blanks[i] else ())
                gone = [w for w in need if f"${{{w}}}" not in part]
                if gone:
                    wrong.append(f"text.names.{key}: 사기 전에 값이 보이도록 {', '.join(f'${{{w}}}' for w in gone)} 를 이름에 넣으세요. 숫자를 직접 적지 않습니다")
        if len(names.get("draws", [])) < sum(p["gives"] == "draw" for p in self.pads):
            wrong.append("text.names.draws 는 뽑기 발판 수만큼 적어야 합니다")
        if len(self.text.get("forces", [])) != 2 or len(set(self.text["forces"])) != 2:
            wrong.append("text.forces 는 서로 다른 이름 두 개여야 합니다")
        return wrong

    def _paint(self, mine):
        """색이 기준대로인지. 색이 하나도 없으면 이기는 법도 급한 알림도 보통 글에 묻힌다."""
        wrong, rows = [], []
        for key in TEXT:
            value, at = self.text.get(key) or "", f"options.eud_roles.text.{key}" if key in mine else f"text.{key}"
            rows += [(key, at, part) for part in (value if isinstance(value, list) else [value])]
        rows += [("news", f"stages.{s['id']}.news", s["news"]) for s in self.data["stages"]]
        for key, value in self.text.get("names", {}).items():
            rows += [("names", f"text.names.{key}", part) for part in (value if isinstance(value, list) else [value])]
        for key, at, part in rows:
            tags = re.findall(r"(?<!\$)\{([^}]*)\}", part)
            strange = [t for t in tags if t not in COLORS]
            if strange or re.search(r"[\x01-\x09\x0b-\x1f]", part):
                wrong.append(f"{at}: 모르는 색입니다{': ' + ', '.join(strange) if strange else ''}. {{{'}, {'.join(COLORS)}}} 로 적으세요")
            used = {t for t in tags if t in COLORS} - {"기본"}
            if key in PLAIN and tags:
                wrong.append(f"{at}: 여기에는 색을 쓰지 않습니다. 이 화면에서는 같은 코드가 다른 색으로 나옵니다")
            if key == "objectives" and not {"노랑", "초록", "빨강"} <= used:
                wrong.append(f"{at}: 임무 목표에 색이 모자랍니다. 제목은 {{노랑}}, 이기는 조건은 {{초록}}, 지는 조건은 {{빨강}} 으로 띄우고 {{기본}} 으로 돌아오세요")
            if key in LOUD and part and not used:
                wrong.append(f"{at}: 알리는 글인데 색이 없습니다. 중요한 말에 {{노랑}}(알림), {{빨강}}(경고, 실패), {{초록}}(성공) 가운데 하나를 쓰세요")
            if key != "objectives" and len(used) > 3:
                wrong.append(f"{at}: 색을 {len(used)}가지 썼습니다. 한 글에 세 가지까지만 쓰세요")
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
                "ready": self.eco["ready_clock"]}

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
        text = TAG.sub(lambda m: chr(COLORS[m[1]]), text)
        text = re.sub(r"\$\{([^}]+)\}", swap, text)
        if '"' in text and not quotes:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + text[:30])
        return text

    def line(self, text, **more):
        """트리거에 넣을 글. 줄바꿈은 이스케이프로 적는다."""
        return escape(self.fill(text, **more)).replace("\n", "\\r\\n")

    def signs(self):
        """발판마다 뒤에 세울 견본의 유닛 번호. 견본의 이름이 값표라 파는 것이나 값이 다르면 번호도 달라야 한다."""
        out, draws, spare, mine = [], iter(DRAW_SIGNS), iter(SPARE_SIGNS), {}
        for p in self.pads:
            kind, what = p["gives"], (p["gives"], p.get("coins"), p.get("amount"))
            if kind == "unit":
                out.append(self.caster["id"] if p["unit"] == "caster" else self.guns[p["unit"]]["id"])
            elif kind == "draw":
                out.append(next(draws))
            else:
                if what not in mine:
                    mine[what] = SIGNS[kind] if SIGNS[kind] not in mine.values() else next(spare, None)
                out.append(mine[what])
        return out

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
        draws = iter(n["draws"])
        for number, p in zip(self.signs(), self.pads):
            if p["gives"] == "draw":
                out[number] = self.fill(next(draws), coins=p["coins"], blank=round(100 * p["prizes"].count([]) / len(p["prizes"])))
            elif p["gives"] != "unit":
                out[number] = self.fill(n[p["gives"]], coins=p["coins"], amount=p.get("amount", self.eco["minerals_per_coin"] * p["coins"]))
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
        put(START_PAD, *self.hall["start"], 12, True)
        for number, p in zip(self.signs(), self.pads):
            x, y = p["at"]
            dx, dy = p.get("sign", self.hall.get("sign", [0, -2]))
            put(PAD, x, y, 12, True)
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
        for p in self.seats:
            add(f"Player {p}", ["Always()"], [put(f"Player {p + 4}", HERE_NOW, "Set To", 24)], keep=True)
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
        add(humans, [f"Elapsed Time(At least, {max(8, eco['ready_clock'] // 4)})"], [show(t["tip_place"])])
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
                + ([f"Set Countdown Timer(Set To, {eco['ready_clock']})", put(MASTER, STOCK, "Set To", stock)] if q == 8 else []))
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
            add(foe, [have(foe, HERE_NOW, "At least", 1)], [put(foe, HERE_NOW, "Subtract", 1)], keep=True)
            add(foe, ["Elapsed Time(At least, 3)", have(foe, HERE_NOW, "Exactly", 0)],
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
            out.append(re.sub(r"[\x02-\x07]", lambda m: escape(m[0]), self.fill(self.extra_triggers, quotes=True)).strip().strip("/-").strip())
        if self.roles:
            add(MASTER, ["Always()"], [f"Set Memory Masked({at}, Set To, {value}, {mask})" for at, value, mask in self.memory()])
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
        return scmap.briefing_text([self.line(x) for x in self.text["briefing"]], self.line(bare(self.text["objectives"])),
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
    """땅을 그리고 잰다. (cli, 땅)을 돌려준다. 못 쓸 까닭은 땅의 faults 에 있다."""
    os.environ["SPLASH_SEED"] = str(d.data["map"].get("seed", 1))       # 같은 설계는 늘 같은 땅이 되게 한다
    kinds = scmap.terrain_types_table(d.tileset)
    base = d.data["map"]["base"]
    if kinds and base not in kinds:
        raise RecipeError(groups={"지형": [f"map.base: {d.data['map']['tileset']} 에 없는 바닥입니다: {base}. {', '.join(sorted(kinds))} 가운데 하나를 적으세요"]})
    cli = scmap.new_map(work, d.wide, d.high, d.tileset, base, melee=False, install=install())
    artist(d).draw(cli, d)
    cli._tile_grid = None
    land = field.Field(cli, d)
    if land.faults:
        return cli, land
    keep = {c for part in (*land.courts, *land.roads) for c in part}
    spots = [d.hall["coins"], d.hall["start"]] + [p["at"] for p in d.pads]
    keep |= {(x, y) for x in range(round(min(a for a, _b in spots)) - 5, round(max(a for a, _b in spots)) + 6)
             for y in range(round(min(b for _a, b in spots)) - 5, round(max(b for _a, b in spots)) + 4)}
    for _n, x, y, wide, high in d.buildings():
        keep |= {(int(x) + a, int(y) + b) for a in range(-1, int(wide) + 1) for b in range(-1, int(high) + 1)}
    if field.scatter(cli, land, d.data["map"].get("doodads", 100), keep):
        land = field.Field(cli, d)
        land.faults = ["map.doodads: 나무와 바위를 놓은 뒤 달라졌습니다. " + w for w in land.faults]
    return cli, land


def eud_cells(trig):
    """트리거가 메모리를 바꾸는 자리: [(EPD, 값, 마스크)]. 죽음 수 동작인데 플레이어 칸이 0~26 밖이면 메모리를 가리킨다."""
    out = []
    for t in range(0, len(trig) - 2399, 2400):
        for a in range(t + 320, t + 320 + 64 * 32, 32):
            at, value = struct.unpack_from("<II", trig, a + 16)
            if trig[a + 26] == 45 and at > 26:
                out.append((at, value, struct.unpack_from("<I", trig, a)[0] if trig[a + 30:a + 32] == b"SC" else 0xFFFFFFFF))
    return out


def shown(sections):
    """저장된 맵에서 유닛 종류마다 보이는 이름. 기본값을 쓰는 종류는 뺀다."""
    table = {name: bytes(body) for name, body in sections}
    wide, body = (4, table["STRx"]) if "STRx" in table else (2, table["STR "])
    out = {}
    for number in range(228):
        at = int.from_bytes(table["UNIx"][228 * 14 + number * 2:][:2], "little")
        if at and not table["UNIx"][number]:
            start = int.from_bytes(body[at * wide:][:wide], "little")
            out[number] = body[start:body.index(b"\0", start)].decode("utf-8", "replace")
    return out


def hidden(d, sections):
    """값이 안 보이는 발판. 견본의 이름에 드는 코인 수와 받는 양이 그대로 있어야 한다."""
    names, wrong = shown(sections), []
    for i, (number, p) in enumerate(zip(d.signs(), d.pads), 1):
        told = [int(n) for n in re.findall(r"\d+", bare(names.get(number, "")))]
        want = [d.price(p)] + ([p["amount"]] if p["gives"] == "lives" else [p["coins"] * d.eco["minerals_per_coin"]] if p["gives"] == "minerals" else [])
        if any(want.count(n) > told.count(n) for n in want):
            wrong.append(f"hall.pads[{i}]: 값이 안 보입니다. 견본 이름 '{bare(names.get(number, ''))}' 에 {', '.join(map(str, want))} 이 있어야 합니다")
    return wrong


def compare(d, sections):
    """저장된 맵을 설계와 견준다. 설계의 칸마다 맵에서 다시 읽은 값이 다르면 말로 돌려준다."""
    table, wrong = dict((name, bytes(body)) for name, body in sections), hidden(d, sections)

    def word(name, at, size=2):
        return int.from_bytes(table[name][at:at + size], "little")

    def same(at, want, got):
        if want != got:
            wrong.append(f"{at}: 설계는 {want} 인데 저장된 맵에는 {got} 입니다")
    arms = 228 * 16
    for key, g in d.guns.items():
        for w in d.weapons(g["id"]):
            same(f"units.{key}.damage", g["damage"], word("UNIx", arms + w * 2))
            same(f"units.{key}.plus", g["plus"], word("UNIx", arms + 260 + w * 2))
        for i in d.parts(g["id"]):
            same(f"units.{key} 의 사용자 설정", 0, table["UNIx"][i])
    for i, s in enumerate(d.data["stages"], 1):
        f = d.foes[s["id"]]
        same(f"stages[{i}].hp", f["hp"], word("UNIx", 228 + f["id"] * 4, 4) / 256)
        same(f"stages[{i}].armor", f["armor"], table["UNIx"][228 * 7 + f["id"]])
        same(f"stages[{i}] 의 사용자 설정", 0, table["UNIx"][f["id"]])
        for hp in s["steps"]:
            same(f"stages[{i}].steps {hp}%", hp, table["UPRP"][(d.slots[hp] - 1) * 20 + 5])
    if d.caster:
        same("caster.storm", d.caster["storm"], word("UNIx", arms + STORM_WEAPON * 2))
        same("caster.energy", d.caster["energy"], word("TECx", 44 + 44 * 6 + STORM * 2))
    for lab in d.labs:
        same("upgrade.minerals", d.up["minerals"], word("UPGx", 62 + lab * 2))
        same("upgrade.more", d.up["more"], word("UPGx", 62 + 122 + lab * 2))
        same("upgrade.top", d.up["top"], table["PUPx"][61 * 24 + lab])
        same("upgrade.start", d.up["start"], table["PUPx"][61 * 25 + lab])
    # EUD: 끄면 한 자리도 없고, 켜면 적기로 한 자리에 적기로 한 값만 있다. 더 붙인 트리거가 쓰는 것은 겹치지만 않으면 된다
    memory, want = eud_cells(table["TRIG"]), d.memory()
    if d.extra_triggers.strip():
        memory = [m for m in memory if m in want or any(m[0] == w[0] and m[2] & w[2] for w in want)]
    same("options.eud_roles 의 메모리 자리", sorted(want), sorted(memory))
    row = [struct.unpack_from("<4xHHH", table["UNIT"], at) + (table["UNIT"][at + 16] + 1,) for at in range(0, len(table["UNIT"]), 36)]
    same("배치", sorted((x, y, n, owner) for n, x, y, owner, _s in d.units()), sorted(row))
    boxes = {struct.unpack_from("<4I", table["MRGN"], at) for at in range(0, len(table["MRGN"]) - 19, 20)}
    for name, box in d.locations().items():
        if tuple(box) not in boxes:
            wrong.append(f"로케이션 {name}: 설계의 자리 {box} 가 저장된 맵에 없습니다")
    # 화면 시계: 설계에 적은 숫자에서만 시작하고, 글에 적힌 시간도 그 숫자다
    clocks = {struct.unpack_from("<I", table["TRIG"], t + 320 + a * 32 + 12)[0] for t in range(0, len(table["TRIG"]) - 2399, 2400)
              for a in range(64) if table["TRIG"][t + 320 + a * 32 + 26] == 14} - {0}
    same("economy.ready_clock·stages[].clock", sorted({s["clock"] for s in d.data["stages"]} | {d.eco["ready_clock"]}), sorted(clocks))
    for text in (table.get("STRx") or table["STR "]).split(b"\0"):
        text = text.decode("utf-8", "ignore")
        for told in times(text):
            if told != d.eco["ready_clock"]:
                wrong.append(f"economy.ready_clock: 화면 시계는 {d.eco['ready_clock']} 에서 시작하는데 글에는 {told}초로 적혀 있습니다: {text.strip()[:40]}")
    return wrong


def saved(cli, path):
    """저장된 맵의 섹션을 다시 읽는다."""
    chk = path + ".saved.chk"
    try:
        cli.run("chk", path, chk)
        with open(chk, "rb") as f:
            return read_sections(f.read())
    finally:
        if os.path.exists(chk):
            os.unlink(chk)


def place(d, cli, work):
    """땅만 있는 맵에 자리, 이름, 능력치, 배치를 넣는다."""
    chk = work + ".chk"
    try:
        scmap.setup_usemap_players(cli, len(d.lanes), sorted({p + 4 for p in d.seats} | {8}), "terran", "zerg")
        for name, (x0, y0, x1, y1) in d.locations().items():
            cli.edit("location", "add", work, str(x0), str(y0), str(x1), str(y1), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, install())
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            sections = read_sections(f.read())
        fill_tables(sections, d)
        with open(chk, "wb") as f:
            for name, body in sections:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
    finally:
        if os.path.exists(chk):
            os.unlink(chk)


def preview(d, out):
    """거절된 설계의 땅과 배치만 담은 맵을 남긴다. 트리거가 없어 놀 수 없고, 파일 이름과 제목에 못 쓰는 맵이라고 적는다."""
    folder, name = os.path.split(os.path.abspath(out))
    path = os.path.join(folder, f"{SPOILED}-{name}")
    work = path + f".making{os.getpid()}.scx"
    try:
        cli, _land = draw(d, work)
        cli.set_map_name(SPOILED, "검사를 통과하지 못한 설계입니다. 지형을 눈으로 보는 데만 쓰세요.")
        place(d, cli, work)
        os.replace(work, path)
        return path
    finally:
        if os.path.exists(work):
            os.unlink(work)


def build(d, out, check=True):
    """맵을 만든다. check 이면 최소 품질에 못 미치는 설계를 까닭과 함께 거절하고 맵을 남기지 않는다."""
    import balance
    work = os.path.abspath(out) + f".making{os.getpid()}.scx"
    try:
        cli, land = draw(d, work)
        report, wrong = balance.judge(d, land) if check else ({}, {"지형": land.faults})
        if any(wrong.values()):
            raise RecipeError(groups=wrong)
        cli.set_map_name(d.fill(d.text["title"]), d.fill(d.text["description"]))
        place(d, cli, work)
        for number, name in enumerate(d.text["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", d.fill(name), "--random-allies", "off")
        for name, shown in d.names().items():
            cli.edit("unitdef", "set", work, name, "--name", shown)
        cli.apply_triggers(d.triggers())
        cli.apply_briefing(d.briefing())
        fix_names.apply(work)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        wrong = compare(d, saved(cli, work))
        if wrong:
            raise RecipeError(groups={"저장된 맵": wrong})
        os.replace(work, out)
        return land, report
    finally:
        if os.path.exists(work):
            os.unlink(work)


def letters():
    """글 칸의 표. --format 과 NOTES.md 가 함께 쓴다."""
    rows = ["| 칸 | 길이 | 언제 보이고 무엇을 알리나 |", "|---|---|---|"]
    rows += [f"| `{key}` | {width}자 x {lines}줄 | {when} |" for key, (when, width, lines) in TEXT.items()]
    rows += [f"| `names.{key}` | 짧게 | {what} |" for key, what in NAMES.items()]
    return "\n".join(rows)


ASK = """설계 파일(--design)이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다. 아래를 정해 설계를 적어 주세요.
NOTES.md 의 '새 맵을 설계하는 순서'에 고를 폭과 확인하는 법이, --format 에 설계 파일의 모든 칸이 있습니다.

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
    p.add_argument("--options", metavar="조각.json", help="선택 항목. 설계의 options 대신 이 파일의 것을 쓴다. options 칸 하나만 담는다")
    p.add_argument("--swap", action="append", default=[], metavar="이름=유닛", help="설계의 이름표에 다른 유닛을 넣는다. 힘은 비슷하게 맞춘다")
    p.add_argument("--extra", help="더할 로케이션과 유닛을 적은 JSON")
    p.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 최소 품질만 확인한다")
    p.add_argument("--preview", action="store_true", help=f"거절돼도 땅과 배치를 볼 수 있게 '{SPOILED}-' 을 앞에 붙인 맵을 남긴다")
    p.add_argument("--format", action="store_true", help="설계 파일의 칸을 모두 보여 준다")
    p.add_argument("--list-units", action="store_true", help="고를 수 있는 유닛을 보여 준다")
    args = p.parse_args()
    if args.format:
        print(form.table(), "글 (text)", letters(), sep="\n\n")
        return
    if args.list_units:
        stats = unit_table()
        for group, what in (("guns", "사는 유닛 (units)"), ("casters", "스톰 유닛 (caster)"), ("foes", "적 (stages 의 foe)"), ("coins", "코인 (coin)")):
            print(what)
            for row in load(os.path.join(HERE, "data", "units.json"))[group]:
                print("", row["id"], row["label"], stats[str(row["id"])]["name"], sep="\t")
        return
    if not args.design:
        raise SystemExit(ASK)
    if (args.preview or not args.check) and not (args.out or "").lower().endswith(".scx"):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    if any("=" not in s for s in args.swap):
        raise RecipeError("--swap 은 이름=유닛 으로 적어 주세요. 예: --swap rifle=히드라")
    more = ""
    if args.extra_triggers:
        with open(args.extra_triggers, encoding="utf-8") as f:
            more = f.read()
    d = Design(unit_table(), optioned(args.design, args.options), dict(s.split("=", 1) for s in args.swap), more,
               load(args.extra) if args.extra else None, strict=False, home=os.path.dirname(os.path.abspath(args.design)))
    if d.notice():
        print(d.notice())
    wrong = dict(d.problems)
    try:
        if args.check or any(wrong.values()):
            # 뼈대와 글이 모자라도 땅과 난이도까지 한꺼번에 본다. 하나를 고칠 때마다 다음 까닭이 나오면 끝이 안 보인다
            report, more_wrong = inspect(d)
            print("\n".join(report["lines"]))
            wrong.update(more_wrong)
            if any(wrong.values()):
                raise RecipeError(groups=wrong)
        if not args.check:
            _land, report = build(d, args.out)
            print("\n".join(report["lines"]))
            print("→", args.out)
    except RecipeError:
        if args.preview:
            print("거절된 설계의 땅과 배치만 남겼습니다. 배포하지 마세요 →", preview(d, args.out))
        raise


def inspect(d):
    """맵을 남기지 않고 땅과 난이도를 잰다. (보고, {종류: [까닭]})"""
    import balance
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        _cli, land = draw(d, os.path.join(folder, "t.scx"))
        if any(d.problems.values()):
            try:
                return balance.judge(d, land)
            except (RecipeError, KeyError, StopIteration, ZeroDivisionError, ValueError):
                return {"lines": []}, {"지형": land.faults, "난이도": ["아직 재지 못했습니다. 위의 것을 먼저 고치세요"]}
        return balance.judge(d, land)


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
