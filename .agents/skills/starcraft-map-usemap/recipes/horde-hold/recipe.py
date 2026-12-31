"""한 줄로 늘어선 기지에서 떼로 오는 적을 버티는 맵을, 설계 파일을 받아 만든다.

    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check          # 맵을 만들지 않고 난이도만 잰다

설계에는 컨셉, 구도와 지형, 기지 배치, 단계, 수치, 글이 모두 들어간다. 무엇을 정해야 하는지는 NOTES.md 에 있다.
SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 필요하다.
"""
import argparse
import collections
import contextlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import scmap     # noqa: E402
import balance   # noqa: E402
import land      # noqa: E402
import waves     # noqa: E402

FOE = "Player 8"
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 유닛만 고른다
# 모두 Player 8 의 칸이다. 게임은 비었거나 나간 사람 자리와 P9~P12 의 값을 바꾸지 않는다. 그런 자리에 두면 나간 줄에서
# 적이 끝없이 나온다. 그래서 자리마다 다른 유닛 번호를 쓴다
HERE_NOW = ["Cave (Unused)", "Cave-in (Unused)", "Cantina (Unused)", "Mining Platform (Unused)", "Independent Command Center (Unused)",
            "Independent Starport (Unused)", "Independent Jump Gate (Unused)"]      # 자리에 사람이 있으면 1 이상
QUEUE = ["Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door", "Left Wall Missile Trap",
         "Left Wall Flame Trap", "Right Wall Missile Trap"]                         # 그 줄에서 나올 부대 수
WAVE = "Dark Swarm"            # Player 8: 지금까지 나온 무리 번호
GO = "Disruption Web"          # Player 8: 다음 무리를 불러도 되면 1
HEADS = "Nuclear Missile"      # Player 8: 지금 남아 있는 사람 수
ALERT = "Scanner Sweep"        # Player 8: 뚫렸다고 알린 뒤 쉬는 주기
SHAKE = "Terran Civilian"      # Player 8: 멈춘 적을 다시 보내기까지 남은 주기
CORE = ["Terran SCV", "Terran Command Center", "Terran Barracks", "Terran Factory", "Terran Bunker"]
NEEDED = ["Terran Command Center", "Terran Barracks", "Terran Factory", "Terran Bunker", "Terran Supply Depot"]
ADDABLE = {"stages", "text", "kit", "locations", "units", "triggers"}
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로"), "와": ("과", "와")}
HORDE_RANGE = (30, 1000)
UNIT_LIMIT = 1500              # 게임이 한꺼번에 담는 유닛 1700 에서 건물과 우리 편 몫을 뺀 수
TEXTS = {"title": str, "description": str, "forces": list, "names": dict, "board": str, "briefing": list,
         "objectives": str, "start": str, "tips": list, "progress": str, "breach": str, "out": str,
         "victory": str, "defeat": str}
COLORS = {"\x02": "\\u0002(기본)", "\x03": "\\u0003(노랑)", "\x04": "\\u0004(흰색)", "\x06": "\\u0006(빨강)", "\x07": "\\u0007(초록)"}
NO_COLOR = {"title", "description", "forces", "names", "board", "briefing"}       # 화면마다 색이 달라 넣지 않는다
MUST_COLOR = {"objectives": "\x03\x07\x06", "victory": "\x07", "breach": "\x06", "out": "\x06", "defeat": "\x06"}
FIELDS = {"concept", "worries", "difficulty", "foe", "hordes", "stages", "money", "kit", "upgrades", "base",
          "land", "text"}


# 설계의 숫자 칸: (가장 작은 값, 가장 큰 값, 빼면 쓰는 값. None 이면 꼭 적는다)
DEFENCE = {"hp": (1, 60000, None), "armor": (0, 100, 0)}
PRICE = {"minerals": (0, 60000, None), "seconds": (1, 2500, None)}
GUN = {"damage": (1, 60000, None), "bonus": (0, 60000, None)}
MONEY = {"start": (0, 100000, None), "per_kill": (0, 1000, None), "first_wait": (0, 300, None)}
STAGE = {"waves": (1, 20, None), "next_when": (0, 1.5, None), "boss": (0, 60, 0), "escort": (0, 60, 0)}
FOE_ROLE = {"hp": (1, 60000, None), "dps": (.1, 60000, None), "armor": (0, 100, 0)}
UPGRADE = {"levels": (1, 3, None), "minerals": (0, 60000, None), "more": (0, 60000, None), "seconds": (1, 2500, None)}
LAND = {"size", "tileset", "front", "seed", "bases", "nests", "features", "dress"}
WHOLE = {"hp", "armor", "minerals", "damage", "bonus", "waves", "boss", "escort", "levels", "more", "start", "per_kill"}


class RecipeError(Exception):
    pass


def once(pairs):
    """같은 이름을 두 번 적으면 JSON 은 마지막 값만 남긴다. 조용히 바뀌지 않게 거절한다."""
    out = {}
    for key, value in pairs:
        if key in out:
            raise RecipeError(f"설계에 '{key}' 를 두 번 적었습니다. 유닛의 능력치는 맵에 종류마다 하나뿐이라 마지막 값만 남습니다. 하나만 적으세요.")
        out[key] = value
    return out


def load(name):
    path = name if os.path.isabs(name) else os.path.join(HERE, "data", name)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=once)
    except json.JSONDecodeError as e:
        raise RecipeError(f"{os.path.basename(path)} 를 읽지 못했습니다: {e.lineno}번째 줄 {e.colno}번째 글자 근처의 문법을 보세요.") from None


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
    """설계 하나를 읽어 맵 내용을 정한다. 게임 파일은 stats 로만 받는다."""

    def __init__(self, stats, design, unit=None, boss=None, escort=None, hordes=None, level=None, add=(), extra=()):
        self.stats, self.roster, self.rules = stats, load("units.json"), load("kit.json")
        self.ids = {s["name"]: int(i) for i, s in stats.items()}
        self.more_units, self.more_places, self.more_triggers = [], {}, []
        d = json.loads(json.dumps(design))            # 받은 설계는 건드리지 않는다
        lack, odd = FIELDS - set(d), set(d) - FIELDS - {"_설명"}
        if lack or odd:
            raise RecipeError("설계의 항목이 맞지 않습니다." + (f" 빠진 것: {', '.join(sorted(lack))}." if lack else "")
                              + (f" 모르는 것: {', '.join(sorted(odd))}." if odd else "") + " NOTES.md 의 설계 순서를 보세요.")
        self.design = d
        for name in add:
            self._add(load(os.path.abspath(name)))
        for name in extra:
            with open(name, encoding="utf-8") as f:
                self.more_triggers.append(f.read().strip())
        self._format()
        self.kit, self.upgrades, self.text = d["kit"], d["upgrades"], d["text"]
        self.level = level or d["difficulty"]
        self.hordes = d["hordes"] if hordes is None else hordes
        if not isinstance(self.hordes, int) or not HORDE_RANGE[0] <= self.hordes <= HORDE_RANGE[1]:
            raise RecipeError(f"hordes(부대 수)는 {HORDE_RANGE[0]}~{HORDE_RANGE[1]} 이어야 합니다.")
        self.stages = d["stages"]
        if self.level not in balance.TARGET:
            raise RecipeError("difficulty 는 " + ", ".join(balance.TARGET) + " 가운데 하나입니다.")
        self.roles, self.land = {}, None
        self._all(self._texts, self._stages, self._land, lambda: self._foes(unit, boss, escort))
        self.seats = range(1, self.land.seats + 1)
        self.sites = self.measured = None
        self._all(self._kit, self._check)
        self.set_strength(1.0)

    def _all(self, *steps):
        """서로 상관없는 검사를 모두 돌려, 한 문제가 다른 문제를 가리지 않게 한꺼번에 알린다."""
        faults = []
        for step in steps:
            try:
                step()
            except RecipeError as e:
                faults.append(str(e))
        if len(faults) > 1:
            raise RecipeError("고칠 곳이 여럿입니다.\n- " + "\n- ".join(faults))
        if faults:
            raise RecipeError(faults[0])

    def _format(self):
        """칸의 이름과 숫자의 폭을 본다. 어느 칸인지 모두 모아 알린다."""
        d, faults = self.design, []

        def numbers(where, row, spec, others=()):
            if not isinstance(row, dict):
                faults.append(f"{where}: 이름과 값의 묶음이어야 합니다")
                return
            faults.extend(f"{where}.{k}: 모르는 칸입니다" for k in row if k not in spec and k not in others)
            for key, (low, high, usual) in spec.items():
                value = row.get(key, usual)
                if value is None:
                    faults.append(f"{where}.{key}: 빠졌습니다({low}~{high})")
                elif isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high \
                        or key in WHOLE and value != int(value):
                    faults.append(f"{where}.{key}: {low}~{high} 의 {'정수' if key in WHOLE else '수'}여야 합니다(지금 {value})")
        for role, row in d["foe"].items():
            if role not in ("main", "boss", "escort"):
                faults.append(f"foe.{role}: 모르는 역할입니다(main, boss, escort)")
            numbers(f"foe.{role}", row, FOE_ROLE, ("unit", "label"))
        for i, row in enumerate(d["stages"], 1):
            numbers(f"stages 의 {i}번째", row, STAGE, ("size", "say"))
            size = row.get("size")
            if not isinstance(size, list) or len(size) != 2 or not all(isinstance(v, (int, float)) and v > 0 for v in size):
                faults.append(f"stages 의 {i}번째.size: [첫 무리, 마지막 무리] 의 크기 비율 두 개여야 합니다")
        numbers("money", d["money"], MONEY)
        tank = "Terran Siege Tank (Tank Mode)"
        for name, row in d["kit"].items():
            fights = name in self.rules["fighters"]
            made = fights or name in self.rules["support"] or name in ("Terran SCV", "Terran Bunker", "Terran Machine Shop")
            numbers(f"kit.{name}", row, {**DEFENCE, **(PRICE if made else {}), **(GUN if fights else {})}, ("siege",) if name == tank else ())
            siege = row.get("siege", [1, 0]) if name != tank else row.get("siege")
            if not isinstance(siege, list) or len(siege) != 2 or not all(isinstance(v, int) and 0 <= v <= 60000 for v in siege):
                faults.append(f"kit.{name}.siege: [시즈모드 피해, 업그레이드당 늘어나는 피해] 두 정수여야 합니다")
        for key, row in d["upgrades"].items():
            numbers(f"upgrades.{key}", row, UPGRADE)
        faults += [f"base.{k}: 모르는 칸입니다" for k in d["base"] if k not in ("buildings", "start")]
        faults += [f"base.{k}: 빠졌습니다" for k in ("buildings", "start") if k not in d["base"]]
        faults += [f"base.start.{n}: kit 에 없는 유닛이거나 0~30 의 정수가 아닙니다" for n, count in d["base"].get("start", {}).items()
                   if n not in d["kit"] or not isinstance(count, int) or not 0 <= count <= 30]
        for i, row in enumerate(d["base"].get("buildings", []), 1):
            if not isinstance(row, list) or len(row) != 3 or row[0] not in self.ids or not all(isinstance(v, (int, float)) for v in row[1:]):
                faults.append(f"base.buildings 의 {i}번째: [건물 영문 이름, 옆, 앞] 이어야 합니다(지금 {row})")
        faults += [f"land.{k}: 모르는 칸입니다" for k in d["land"] if k not in LAND]
        faults += [f"land.{k}: 빠졌습니다" for k in LAND - {"seed", "dress"} if k not in d["land"]]
        if faults:
            raise RecipeError("설계의 칸을 고치세요. 칸의 뜻은 NOTES.md 의 '설계 파일 형식' 에 있습니다.\n- " + "\n- ".join(faults))

    def _land(self):
        try:
            self.land = land.Land(self.design["land"])
        except land.LandError as e:
            raise RecipeError("land: " + str(e)) from None
        except (KeyError, TypeError, ValueError) as e:
            raise RecipeError(f"land 의 꼴이 다릅니다({type(e).__name__}: {e}). bases·nests 는 [x, y] 의 목록, features 는 kind·line·width 입니다.") from None

    def _foes(self, unit, boss, escort):
        d = self.design
        for role, word in (("main", unit), ("boss", boss), ("escort", escort)):
            spec = d["foe"].get(role)
            if spec is None:
                if role != "escort":
                    raise RecipeError(f"foe.{role} 가 없습니다.")
                if any(s.get("escort") for s in d["stages"]):
                    raise RecipeError("단계에 escort 가 있는데 foe.escort 가 없습니다.")
                continue
            row = self.find(word or spec["unit"])
            label = spec.get("label") if not word else None
            self.roles[role] = {**spec, "id": row.get("twin", row["id"]), "label": label or row["label"], "speed": row["speed"]}
        if self.stats[str(self.roles["main"]["id"])]["flyer"]:
            raise RecipeError(f"떼(main)는 걸어오는 유닛이어야 합니다. {self.roles['main']['label']}처럼 나는 유닛은 boss 나 escort 로 쓰세요. "
                              "떼가 모두 날면 땅만 쏘는 유닛과 벙커 앞 싸움이 쓸모없어집니다.")

    def set_strength(self, value):
        """적의 세기. balance.tune 이 난이도에 맞는 값을 찾아 넣는다."""
        self.strength = value
        for role in self.roles.values():
            role.update(waves.enemy_stats(self.stats, role["id"], {**self._role_base(role)}, value))

    def _role_base(self, role):
        name = next(k for k, v in self.roles.items() if v is role)
        spec = self.design["foe"][name]
        return {"hp": spec["hp"], "dps": spec["dps"], "armor": spec.get("armor", 0)}

    # --- 설계 검사 ---

    def _add(self, more):
        """설계 위에 더 얹는다. 단계는 뒤에 붙고, 나머지는 더해진다."""
        if set(more) - ADDABLE - {"_설명"}:
            raise RecipeError("더할 수 없는 항목입니다: " + ", ".join(sorted(set(more) - ADDABLE)))
        for row in more.get("stages", []):
            row = dict(row)
            at = row.pop("at", None)       # 몇 번째 단계 앞에 끼울지. 없으면 맨 뒤
            self.design["stages"].insert(len(self.design["stages"]) if at is None else at - 1, row)
        self.design["kit"].update(more.get("kit", {}))
        for key, value in more.get("text", {}).items():
            old = self.design["text"].get(key)
            self.design["text"][key] = {**old, **value} if isinstance(value, dict) else old + value if isinstance(value, list) else value
        self.more_places.update(more.get("locations", {}))
        self.more_units += more.get("units", [])
        self.more_triggers += more.get("triggers", [])

    def _texts(self):
        t = self.text
        for key, kind in TEXTS.items():
            if not isinstance(t.get(key), kind) or not t[key] and key != "names":
                raise RecipeError(f"글이 비었거나 꼴이 다릅니다: text.{key}. 언제 나오는 글인지는 NOTES.md 의 글 표에 있습니다.")
        if set(t) - set(TEXTS):
            raise RecipeError("모르는 글입니다: " + ", ".join(sorted(set(t) - set(TEXTS))))
        if len(t["forces"]) != 2 or len(set(t["forces"])) != 2:
            raise RecipeError("text.forces 는 서로 다른 이름 두 개여야 합니다.")
        for s in self.design["stages"]:
            if not s.get("say"):
                raise RecipeError("단계마다 say(그 단계가 시작될 때 알릴 글)가 있어야 합니다.")

        def walk(v):
            if isinstance(v, str):
                yield v
            elif isinstance(v, (list, dict)):
                for x in v.values() if isinstance(v, dict) else v:
                    yield from walk(x)
        self._colors()
        for text in [*walk(t), *(s["say"] for s in self.design["stages"])]:
            bad = re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로|\$\{(unit|boss|escort)\}[\x02-\x07]?(이|가|을|를|은|는|와|과|으로|로)(?![가-힣])", text)
            if bad or not text.strip():
                raise RecipeError(f"글을 고치세요: '{text[:30]}'. 조사는 괄호 안에 ${{unit를}} 처럼 적으면 받침에 맞게 나옵니다.")

    def _colors(self):
        """중요한 말이 색으로 갈리는지 본다. 색의 뜻은 NOTES.md 의 '글' 표에 있다."""
        t, faults = self.text, []
        told = {k: t[k] for k in ("start", "progress", "breach", "out", "victory", "defeat")}
        told.update({f"tips 의 {i}번째": tip["say"] for i, tip in enumerate(t["tips"], 1)})
        stages = {f"stages 의 {i}번째.say": s["say"] for i, s in enumerate(self.design["stages"], 1)}
        for where, text in {**told, **stages, "objectives": t["objectives"]}.items():
            odd = sorted({f"\\u{ord(c):04x}" for c in text if c < " " and c not in COLORS and c != "\n"})
            if odd:
                faults.append(f"{where}: {', '.join(odd)} 은 쓰지 않습니다. {' '.join(COLORS.values())} 만 씁니다")
            lack = [COLORS[c] for c in MUST_COLOR.get(where, "") if c not in text]
            if lack:
                faults.append(f"{where}: {', '.join(lack)} 이 없습니다")
        for (where, text), s in zip(stages.items(), self.design["stages"]):
            if "${boss" in text and s.get("boss") and "\x06" not in text:
                faults.append(f"{where}: 대장이 나오는 글에 {COLORS[chr(6)]} 이 없습니다")
        for key in sorted(NO_COLOR):
            if re.search(r"\\u00[01]", json.dumps(t[key])):
                faults.append(f"{key}: 이 화면에서는 색이 다르게 나오므로 색 코드를 넣지 않습니다")
        both = [*told.values(), *stages.values()]
        lit = sum(any(c in x for c in "\x03\x06\x07") for x in both)
        if lit * 2 < len(both):
            faults.append(f"알리는 글 {len(both)}개 가운데 색으로 띄운 것이 {lit}개뿐입니다. 절반은 넘기세요")
        if faults:
            raise RecipeError("글자 색을 고치세요(text 와 stages 의 say).\n  - " + "\n  - ".join(faults))

    def _stages(self):
        if not 3 <= len(self.stages) <= 10:
            raise RecipeError("단계는 3~10개로 나눕니다. 처음, 중간, 고비, 끝이 달라야 합니다.")
        for i, s in enumerate(self.stages, 1):
            if not 1 <= s["waves"] <= 20 or not 0 <= s["next_when"] <= 1.5:
                raise RecipeError(f"{i}번째 단계: waves 는 1~20, next_when 은 0~1.5 입니다.")
        if not any(s.get("boss") for s in self.stages[len(self.stages) // 2:]):
            raise RecipeError("후반 단계에 boss 가 없습니다. 끝까지 같은 적만 오면 뽑을 것을 바꿀 까닭이 없습니다.")
        try:
            self.waves = waves.wave_list(self.stages, self.hordes)
        except ValueError as e:
            raise RecipeError(str(e)) from None
        if not 12 <= len(self.waves) <= 60:
            raise RecipeError(f"무리는 모두 12~60번이어야 합니다(지금 {len(self.waves)}번).")
        first, last = self.waves[0]["size"], max(w["size"] for w in self.waves)
        if last < first * 4:
            raise RecipeError(f"가장 큰 무리({last}부대)가 첫 무리({first}부대)의 4배는 돼야 물량이 느는 것이 보입니다.")
        self.caps = waves.caps(self.stages, self.waves)

    def _kit(self):
        """우리 편이 뽑고 짓고 올릴 것. 조건을 채울 길이 없거나 쓸데없는 것은 받지 않는다."""
        have = {n for n, _s, _a in self.design["base"]["buildings"]}
        for name in NEEDED:
            if name not in have:
                raise RecipeError(f"base.buildings 에 {name} 가 없습니다. 이 놀이의 뼈대입니다.")
        odd = [n for n in have if self.stats[str(self.ids[n])]["speed"] == 1 or n not in self.kit]
        if odd:
            raise RecipeError("건물의 체력을 kit 에 적어 주세요: " + ", ".join(sorted(odd)))
        self.fighters = [n for n in self.rules["fighters"] if n in self.kit]
        self.support = [n for n in self.rules["support"] if n in self.kit]
        extra = set(self.kit) - have - set(self.fighters) - set(self.support) - {"Terran SCV", "Terran Bunker", "Terran Machine Shop"}
        if extra or "Terran SCV" not in self.kit:
            raise RecipeError("kit 에 쓸 수 없는 것이 있거나 Terran SCV 가 없습니다: " + ", ".join(sorted(extra)))
        if len(self.fighters) < 3:
            raise RecipeError("뽑을 싸움 유닛은 셋 이상이어야 고민이 생깁니다: " + ", ".join(self.rules["fighters"]))
        open_ = have | {"Terran Machine Shop"} & set(self.kit)
        makers = {**self.rules["fighters"], **self.rules["support"]}
        for name in self.fighters + self.support:
            f = makers[name]
            lack = [b for b in [f["maker"], *f["needs"]] if b not in open_]
            if lack:
                raise RecipeError(f"{f['label']}을 뽑으려면 {', '.join(lack)} 가 있어야 합니다.".replace("Terran ", ""))
        if "Terran Machine Shop" in self.kit and "Terran Siege Tank (Tank Mode)" not in self.fighters \
                and not {"17", "54"} & set(self.upgrades):
            raise RecipeError("Machine Shop 은 시즈탱크나 그 업그레이드를 쓸 때만 엽니다. 지어도 쓸 데가 없습니다.")
        air = any(self.stats[str(r["id"])]["flyer"] for r in self.roles.values())
        for key, u in list(self.upgrades.items()):
            rule = self.rules["upgrades"].get(key)
            if not rule:
                raise RecipeError(f"쓸 수 없는 업그레이드입니다: {key}. 고를 수 있는 것: " + ", ".join(
                    f"{k}({v['label']})" for k, v in self.rules["upgrades"].items()))
            if rule.get("air") and not air:        # 적을 바꾸면 쓸모가 사라지므로 함께 닫는다
                del self.upgrades[key]
                continue
            if not set(rule["for"]) & set(self.fighters):
                raise RecipeError(f"{rule['label']} 업그레이드를 쓰는 유닛이 없습니다.")
            if not {rule["at"], *rule.get("needs", [])} <= open_:
                raise RecipeError(f"{rule['label']} 업그레이드를 할 건물이 없습니다: {rule['at']}")
            most = rule["most"] if "Terran Science Facility" in have else 1
            if not 1 <= u["levels"] <= most:
                raise RecipeError(f"{rule['label']} 업그레이드는 {most}단계까지입니다. 2단계부터는 Terran Science Facility 가 있어야 합니다.")
        # 기술은 처음부터 쓸 수 있다. 쓸 유닛이 있고 쓸모가 있을 때만 연다
        self.techs = {int(k) for k, t in self.rules["techs"].items()
                      if set(t["for"]) & set(self.fighters + self.support) and set(t["needs"]) <= open_}
        used = {makers[n]["maker"] for n in self.fighters + self.support} | set(NEEDED)
        used |= {b for n in self.fighters + self.support for b in makers[n]["needs"]}
        used |= {self.rules["upgrades"][k]["at"] for k in self.upgrades}
        if any(u["levels"] > 1 for u in self.upgrades.values()):
            used.add("Terran Science Facility")
        self.idle = sorted(have - used)            # 버틸 몸집일 뿐 누를 것이 없는 건물
        depots = sum(n == "Terran Supply Depot" for n, _s, _a in self.design["base"]["buildings"])
        self.supply = 10 + 8 * depots
        if self.supply < 80:
            raise RecipeError(f"인구가 {self.supply} 뿐입니다. 서플라이를 짓는 버튼은 없으므로 9채 넘게 놓아 80 위로 맞추세요.")

    def _check(self):
        """함께 쓸 수 없는 것을 맵을 만들기 전에 거른다."""
        self.set_strength(1.0)
        self.definitions()
        big = max(w["size"] * waves.HORDE_SIZE + w["boss"] + w["escort"] for w in self.waves)
        if (big + max(self.caps)) * self.land.seats > UNIT_LIMIT:
            raise RecipeError(f"{self.land.seats}명이 다 하면 적이 한꺼번에 {(big + max(self.caps)) * self.land.seats}마리까지 "
                              f"쌓입니다(한계 {UNIT_LIMIT}). 부대 수나 next_when 을 줄이거나 무리를 더 잘게 나누세요.")
        clash = set(self.more_places) & set(self.place_names())
        if clash:
            raise RecipeError("이미 쓰는 로케이션 이름입니다: " + ", ".join(sorted(clash)))

    def copied(self):
        """다른 예시 설계의 글을 그대로 쓴 칸. 예시는 보고 배우는 것이지 기본값이 아니다."""
        out = []
        folder = os.path.join(HERE, "examples")
        for name in sorted(os.listdir(folder)):
            if not name.startswith("design-"):
                continue
            other = load(os.path.join(folder, name))
            if other["concept"] == self.design["concept"]:
                continue                       # 예시 자신을 만드는 중이다
            theirs = {json.dumps(v, ensure_ascii=False) for v in other["text"].values()} | {s["say"] for s in other["stages"]}
            out += [k for k, v in self.text.items() if v and json.dumps(v, ensure_ascii=False) in theirs]
            out += ["say" for s in self.stages if s["say"] in theirs]
            if other["land"]["features"] == self.design["land"]["features"] or other["land"]["bases"] == self.design["land"]["bases"]:
                out.append("land")
        return out

    # --- 고르기 ---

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

    # --- 글 ---

    def say(self, text, **extra):
        """글의 자리표시를 채운다."""
        values = {"unit": self.roles["main"]["label"], "boss": self.roles["boss"]["label"], "hordes": self.hordes,
                  "total": self.hordes * waves.HORDE_SIZE, "seats": self.land.seats if hasattr(self, "land") else "",
                  "waves": len(self.waves), **extra}
        if "escort" in self.roles:
            values["escort"] = self.roles["escort"]["label"]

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

    def line(self, text, **extra):
        """트리거에 넣을 글. 줄바꿈과 색은 이스케이프로 적는다."""
        return re.sub(r"[\x02-\x07]", lambda m: f"\\x{ord(m[0]):02X}", self.say(text, **extra).replace("\n", "\\r\\n"))

    # --- 배치 ---

    def buildings(self):
        return [tuple(b) for b in self.design["base"]["buildings"]]

    def troops(self):
        return [name for name, n in self.design["base"]["start"].items() for _ in range(n)]

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인). 자리를 찾은 뒤에 부른다."""
        out = []

        def put(number, point, owner):
            out.append((number, round(point[0] * 32), round(point[1] * 32), owner))
        for seat in self.seats:
            mine = self.sites[seat]
            for name, x, y in mine["buildings"] + mine["troops"]:
                put(self.ids[name], (x, y), seat)
            put(214, self.view(seat), seat)
        put(214, self.land.nests[len(self.land.nests) // 2], 8)
        for name, x, y, owner in self.more_units:
            if name not in self.ids:
                raise RecipeError(f"더할 유닛의 이름을 모르겠습니다: {name}")
            put(self.ids[name], (x, y), owner)
        return out

    def view(self, seat):
        """처음에 화면이 보는 곳: 기지 바로 앞."""
        return self.land.at(seat, 0, max(a for _n, _s, a in self.buildings()) + 1)

    def place_names(self):
        """레시피가 쓰는 로케이션 이름."""
        return ["hunt"] + [f"{name}{seat}" for seat in self.seats for name in ("nest", "end", "lane", "view")]

    def locations(self):
        """로케이션 이름 → 픽셀 상자. 더한 로케이션은 타일로 적는다."""
        ground = self.land
        limit = ground.width, ground.height

        def box(x0, y0, x1, y1):
            xs, ys = sorted((x0, x1)), sorted((y0, y1))
            return tuple(round(min(limit[i % 2], max(0, v)) * 32) for i, v in enumerate((xs[0], ys[0], xs[1], ys[1])))
        out = {"hunt": box(0, 0, 8, 8)}
        sides = [ground.side(b) for b in ground.bases]
        cuts = [0] + [(a + b) / 2 for a, b in zip(sides, sides[1:])] + [limit[0] if ground.front[1] else limit[1]]
        back = min(a for _n, _s, a in self.buildings())
        for seat in self.seats:
            x, y = ground.nests[seat - 1]
            out[f"nest{seat}"] = box(x - 4.4, y - 4.4, x + 4.4, y + 4.4)
            a, b = ground.at(seat, -5, back - 2), ground.at(seat, 5, back + 5)
            out[f"end{seat}"] = box(*a, *b)
            a, b = cuts[seat - 1], cuts[seat]
            out[f"lane{seat}"] = box(a, 0, b, limit[1]) if ground.front[1] else box(0, a, limit[0], b)
            x, y = self.view(seat)
            out[f"view{seat}"] = box(x - 1, y - 1, x + 1, y + 1)
        out.update({k: tuple(round(v * 32) for v in where) for k, where in self.more_places.items()})
        return out

    # --- 트리거 ---

    def triggers(self):
        seats, count, out = self.seats, len(self.waves), []
        humans = ", ".join(f'"Player {p}"' for p in seats)
        main = self.name(self.roles["main"]["id"])

        def add(owner, conditions, actions, keep=False):
            owner = owner if owner.startswith('"') else f'"{owner}"'
            rows = list(actions) + (["Preserve Trigger()"] if keep else [])
            if len(conditions) > 16 or len(rows) > 64:
                raise RecipeError("트리거 한 개에 들어갈 수 있는 줄을 넘었습니다.")
            out.append(f"Trigger({owner}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
                       + "\nActions:\n" + "".join(f"\t{a};\n" for a in rows) + "}")

        def show(text, **extra):
            return f'Display Text Message(Always Display, "{self.line(text, **extra)}")'

        def wave_is(how, number):
            return f'Deaths("{FOE}", "{WAVE}", {how}, {number})'

        # 사람: 자리 표시와 시작
        for p in seats:
            add(f"Player {p}", ["Always()"], [f'Set Deaths("{FOE}", "{HERE_NOW[p - 1]}", Set To, 4)'], keep=True)
        for p in seats:
            others = [q for q in seats if q != p]
            add(f"Player {p}", ["Always()"],
                [f'Set Alliance Status("Player {q}", Allied Victory)' for q in others]
                + [f'Set Alliance Status("{FOE}", Enemy)']
                + [f'Run AI Script("+Vi{q - 1}")' for q in others]
                + [f'Center View("view{p}")',
                   f'Set Resources("Current Player", Set To, {self.design["money"]["start"]}, ore)',
                   f'Set Mission Objectives("{self.line(self.text["objectives"])}")',
                   'Leaderboard Computer Players(disabled)',
                   f'Leader Board Kills("{self.line(self.text["board"])}", "Men")', show(self.text["start"])])
        # 사람: 끝
        add(humans, ["Elapsed Time(At least, 5)"]
            + [f'Command("Player {p}", "Buildings", At most, 0)' for p in seats], [show(self.text["defeat"]), "Defeat()"])
        add(humans, [wave_is("Exactly", count), f'Command("{FOE}", "Men", At most, 0)']
            + [f'Deaths("{FOE}", "{QUEUE[p - 1]}", Exactly, 0)' for p in seats], [show(self.text["victory"]), "Victory()"])
        # 사람: 잡은 만큼 받는 미네랄. 큰 단위부터 바꿔 한 번에 127마리까지 처리한다
        score = self.stats[str(self.roles["main"]["id"])]["destroy_score"]
        for bit in range(6, -1, -1):
            n = 1 << bit
            add(humans, [f'Score("Current Player", Kills, At least, {score * n})'],
                [f'Set Score("Current Player", Subtract, {score * n}, Kills)',
                 f'Set Resources("Current Player", Add, {self.design["money"]["per_kill"] * n}, ore)'], keep=True)
        # 사람: 일꾼과 생산 건물, 벙커를 다 잃으면 탈락한다. 남은 것을 치워야 모두 졌는지 알 수 있다
        for p in seats:
            add(f"Player {p}", ["Elapsed Time(At least, 5)"]
                + [f'Command("Player {p}", "{name}", At most, 0)' for name in CORE],
                [show(self.text["out"]), f'Kill Unit("Player {p}", "Any unit")', f'Kill Unit("Player {p}", "Buildings")'])
        # 사람: 안내
        for tip in self.text["tips"]:
            add(humans, [f'Elapsed Time(At least, {scmap.game_ticks(tip["at"])})'], [show(tip["say"])])
        done = 0
        for i, w in enumerate(self.waves, 1):
            if w["first"]:
                add(humans, [wave_is("Exactly", i)], [show(self.stages[w["stage"]]["say"], left=self.hordes - done, done=done)])
            elif i % 3 == 0:
                add(humans, [wave_is("Exactly", i)], [show(self.text["progress"], done=done, left=self.hordes - done)])
            done += w["size"]
        add(humans, [f'Deaths("{FOE}", "{ALERT}", At least, 11)'], [show(self.text["breach"]), 'Minimap Ping("hunt")'], keep=True)

        # 컴퓨터: 사람 수를 세고 빈 자리를 치운다. 도중에 나간 자리도 같다
        add(FOE, ["Always()"], [f'Set Alliance Status("Player {p}", Enemy)' for p in seats])
        add(FOE, ["Always()"], [f'Set Deaths("{FOE}", "{HEADS}", Set To, 0)'], keep=True)
        for p in seats:
            add(FOE, [f'Deaths("{FOE}", "{HERE_NOW[p - 1]}", At least, 1)'],
                [f'Set Deaths("{FOE}", "{HEADS}", Add, 1)', f'Set Deaths("{FOE}", "{HERE_NOW[p - 1]}", Subtract, 1)'], keep=True)
        # 컴퓨터: 남은 적이 정해진 수 아래로 줄면 다음 무리를 부른다. 기준은 남아 있는 사람 수에 맞춘다
        first = 0
        for s, cap in enumerate(self.caps):        # 지금 나와 있는 무리의 단계를 따른다. 새 단계의 기준은 새 단계 무리가 나온 뒤부터다
            last = max(first, 1) + sum(w["stage"] == s for w in self.waves) - 1
            for n in seats:
                add(FOE, [f'Elapsed Time(At least, {scmap.game_ticks(self.design["money"]["first_wait"])})',
                          wave_is("At least", first), wave_is("At most", min(last, count - 1)),
                          f'Deaths("{FOE}", "{HEADS}", Exactly, {n})', f'Command("{FOE}", "Men", At most, {cap * n})']
                    + [f'Deaths("{FOE}", "{QUEUE[p - 1]}", Exactly, 0)' for p in seats],
                    [f'Set Deaths("{FOE}", "{GO}", Set To, 1)'], keep=True)
            first = last + 1
        for i, w in enumerate(self.waves, 1):
            acts = [f'Set Deaths("{FOE}", "{WAVE}", Set To, {i})', f'Set Deaths("{FOE}", "{GO}", Set To, 0)']
            for p in seats:
                acts.append(f'Set Deaths("{FOE}", "{QUEUE[p - 1]}", Add, {w["size"]})')
                for role in ("boss", "escort"):
                    if w[role]:
                        acts.append(f'Create Unit("{FOE}", "{self.name(self.roles[role]["id"])}", {w[role]}, "nest{p}")')
            add(FOE, [f'Deaths("{FOE}", "{GO}", Exactly, 1)', wave_is("Exactly", i - 1)], acts)
        for p in seats:
            add(FOE, ["Elapsed Time(At least, 3)", f'Deaths("{FOE}", "{HERE_NOW[p - 1]}", Exactly, 0)'],
                [f'Set Deaths("{FOE}", "{QUEUE[p - 1]}", Set To, 0)', f'Remove Unit("Player {p}", "Any unit")',
                 f'Remove Unit At Location("{FOE}", "Any unit", All, "nest{p}")'], keep=True)
        # 컴퓨터: 줄마다 부대가 나와 기지로 걸어간다. 밀린 부대가 많으면 한꺼번에 더 나온다
        for p in seats:
            for n in (3, 1):
                add(FOE, [f'Deaths("{FOE}", "{QUEUE[p - 1]}", At least, {n})', f'Bring("{FOE}", "Men", "nest{p}", At most, 40)',
                          f'Command("{FOE}", "Men", At most, {UNIT_LIMIT - 36})'],
                    [f'Create Unit("{FOE}", "{main}", {waves.HORDE_SIZE * n}, "nest{p}")',
                     f'Set Deaths("{FOE}", "{QUEUE[p - 1]}", Subtract, {n})'], keep=True)
            add(FOE, [f'Bring("{FOE}", "Men", "nest{p}", At least, 1)'],
                [f'Order("{FOE}", "Men", "nest{p}", "end{p}", attack)'], keep=True)
        # 컴퓨터: 하나라도 기지 뒤까지 들어오면 떼 전체가 남은 건물로 몰린다
        add(FOE, [f'Deaths("{FOE}", "{ALERT}", At least, 1)'], [f'Set Deaths("{FOE}", "{ALERT}", Subtract, 1)'], keep=True)
        for p in seats:
            add(FOE, [f'Bring("{FOE}", "Men", "end{p}", At least, 1)', f'Deaths("{FOE}", "{ALERT}", Exactly, 0)'],
                [f'Set Deaths("{FOE}", "{ALERT}", Set To, 12)'], keep=True)
        for p in seats:                # 살아 있는 기지 가운데 하나. 뚫린 기지에 건물이 남았으면 그곳이 먼저다
            add(FOE, [f'Deaths("{FOE}", "{ALERT}", Exactly, 12)', f'Command("Player {p}", "Buildings", At least, 1)'],
                [f'Move Location("Player {p}", "Buildings", "Anywhere", "hunt")'], keep=True)
        for p in seats:
            add(FOE, [f'Deaths("{FOE}", "{ALERT}", Exactly, 12)', f'Bring("{FOE}", "Men", "end{p}", At least, 1)',
                      f'Bring("Player {p}", "Buildings", "lane{p}", At least, 1)'],
                [f'Move Location("Player {p}", "Buildings", "Anywhere", "hunt")'], keep=True)
        add(FOE, [f'Deaths("{FOE}", "{ALERT}", Exactly, 12)'], [f'Order("{FOE}", "Men", "Anywhere", "hunt", attack)'], keep=True)
        # 컴퓨터: 가끔 모두 다시 보낸다. 길에서 멈춘 적 때문에 다음 무리가 안 오는 일을 막는다
        add(FOE, [f'Deaths("{FOE}", "{SHAKE}", At least, 1)'], [f'Set Deaths("{FOE}", "{SHAKE}", Subtract, 1)'], keep=True)
        add(FOE, [f'Deaths("{FOE}", "{SHAKE}", Exactly, 0)', f'Deaths("{FOE}", "{ALERT}", Exactly, 0)'],
            [f'Order("{FOE}", "Men", "lane{p}", "end{p}", attack)' for p in seats]
            + [f'Set Deaths("{FOE}", "{SHAKE}", Set To, 24)'], keep=True)
        return scmap.TRIGGER_SEP.join(out + self.more_triggers)

    def briefing(self):
        goal = re.sub(r"[\x02-\x07]", "", self.text["objectives"])       # 브리핑 화면은 색이 다르다
        return scmap.briefing_text([self.line(t) for t in self.text["briefing"]], self.line(goal), 7000,
                                   [(self.name(self.roles["main"]["id"]), 0)])

    # --- 표 ---

    def names(self):
        """맵에 보이는 유닛 이름."""
        out = {k: self.say(v) for k, v in self.text["names"].items()}
        out.update({self.name(r["id"]): r["label"] for r in self.roles.values()})
        return out

    def guns(self, number):
        """유닛과 포탑이 쓰는 무기 번호."""
        s = self.stats[str(number)]
        parts = [number] + ([s["subunit1"]] if s["subunit1"] != 228 else [])
        return parts, {self.stats[str(i)][k] for i in parts for k in ("ground_weapon", "air_weapon")} - {130}

    def definitions(self):
        """유닛 번호 → 능력치와 무기 값."""
        out, owner = {}, {}

        def put(who, number, row, weapons):
            """유닛(포탑)과 무기의 값은 맵 전체에서 종류마다 하나뿐이다. 둘이 함께 쓰면 나중 값만 남으므로 거절한다."""
            parts, guns = self.guns(number)
            for kind, i in [("유닛", i) for i in parts] + [("무기", g) for g in guns]:
                if owner.setdefault((kind, i), who) != who:
                    raise RecipeError(f"{owner[kind, i]} 와 {who} 가 같은 {kind}({i}번)을 써서 능력치를 따로 줄 수 없습니다. "
                                      "둘 가운데 하나를 다른 유닛으로 바꾸세요.")
            for i in parts:
                out[i] = {"shields": 0, "minerals": 0, "seconds": 1, "armor": 0, **row,
                          "weapons": dict.fromkeys(guns, weapons) if weapons else {}}
        for name, d in self.kit.items():
            put(f"kit.{name}", self.ids[name], d, (d["damage"], d["bonus"]) if "damage" in d else None)
            if "siege" in d:            # 시즈모드는 따로 된 유닛이라 같은 체력을 주고 포만 바꾼다
                put(f"kit.{name}.siege", 30, d, tuple(d["siege"]))
        for name, r in self.roles.items():
            put(f"foe.{name}({r['label']})", r["id"], {"hp": r["hp"], "armor": r["armor"]}, (r["damage"], 0))
        return out

    def open_units(self):
        """생산 버튼을 열 유닛과 건물. 나머지는 모두 막는다."""
        return set(self.fighters + self.support) | {"Terran SCV", "Terran Bunker"} | {"Terran Machine Shop"} & set(self.kit)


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
    kit = {plan.ids[name] for name in plan.open_units()}
    puni = table["PUNI"]
    puni[228 * 12:228 * 13] = bytes(int(i in kit) for i in range(228))
    puni[228 * 13:] = b"\1" * (228 * 12)
    upgx, pupx = table["UPGx"], table["PUPx"]
    for i in range(61):
        d = plan.upgrades.get(str(i))
        pupx[61 * 24 + i], pupx[61 * 25 + i] = d["levels"] if d else 0, 0
        if d:
            upgx[i] = 0
            for column, value in enumerate((d["minerals"], d["more"], 0, 0, round(d["seconds"] * frames), 0)):
                struct.pack_into("<H", upgx, 62 + column * 122 + i * 2, value)
    pupx[61 * 26:] = b"\1" * (61 * 12)
    # 여는 기술은 처음부터 연구돼 있으므로 연구 버튼은 뜨지 않는다. 나머지는 모두 막는다
    ptex = table["PTEx"]
    for column in range(26):
        ptex[44 * column:44 * (column + 1)] = bytes(int(i in plan.techs) for i in range(44))
    ptex[44 * 26:] = b"\1" * (44 * 12)
    table["UNIT"][:] = b"".join(
        struct.pack("<IHHHHHHBBBBIHHII", n + 1, x, y, unit, 0, 0, 3 if unit == 214 else 7, owner - 1, 100, 100, 100,
                    0, 0, 0, 0, 0)
        for n, (unit, x, y, owner) in enumerate(plan.units()))


def compare(plan, path):
    """저장한 맵을 다시 읽어 설계의 수치와 견준다. 다르면 거절한다.

    넣을 때 쓴 표가 아니라 설계의 칸에서 곧바로 기댓값을 셈한다. 그래야 넣는 쪽의 실수도 드러난다.
    """
    with tempfile.TemporaryDirectory() as folder:
        chk = os.path.join(folder, "back.chk")
        subprocess.run([scmap.find_cli(), "chk", path, chk], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        with open(chk, "rb") as f:
            table = dict((name, bytes(body)) for name, body in read_sections(f.read()))
    unix, upgx, wrong = table["UNIx"], table["UPGx"], []

    def same(where, want, got):
        if want != got:
            wrong.append(f"{where}: 설계 {want}, 맵 {got}")

    def word(body, at):
        return struct.unpack_from("<H", body, at)[0]

    def unit(where, number, row, damage=None):
        same(where + " 기본값 쓰기", 0, unix[number])
        same(where + ".hp", row["hp"], struct.unpack_from("<I", unix, 228 + number * 4)[0] / 256)
        same(where + ".armor", row.get("armor", 0), unix[228 * 7 + number])
        same(where + ".minerals", row.get("minerals", 0), word(unix, 228 * 10 + number * 2))
        same(where + ".seconds", round(row.get("seconds", 1) * waves.FRAMES), word(unix, 228 * 8 + number * 2))
        for gun in plan.guns(number)[1] if damage else ():
            same(f"{where}.damage(무기 {gun})", tuple(damage), (word(unix, 228 * 16 + gun * 2), word(unix, 228 * 16 + 260 + gun * 2)))
    d = plan.design
    for name, row in d["kit"].items():
        unit(f"kit.{name}", plan.ids[name], row, (row["damage"], row["bonus"]) if "damage" in row else None)
        if "siege" in row:
            unit(f"kit.{name}.siege", 30, row, row["siege"])
    for name, role in plan.roles.items():
        unit(f"foe.{name}", role["id"], waves.enemy_stats(plan.stats, role["id"], plan._role_base(role), plan.strength),
             (role["damage"], 0))
    for i in range(61):
        row = d["upgrades"].get(str(i))
        same(f"upgrades.{i}.levels", row["levels"] if row else 0, table["PUPx"][61 * 24 + i])
        if row:
            got = [word(upgx, 62 + column * 122 + i * 2) for column in (0, 1, 4)]
            same(f"upgrades.{i} 값과 시간", [row["minerals"], row["more"], round(row["seconds"] * waves.FRAMES)], got)
    same("열린 생산", sorted(plan.ids[n] for n in plan.open_units()), [i for i in range(228) if table["PUNI"][228 * 12 + i]])
    same("열린 기술", sorted(plan.techs), [i for i in range(44) if table["PTEx"][44 * 24 + i]])
    want = collections.Counter()
    for seat in plan.seats:
        want.update((plan.ids[n], seat) for n, _s, _a in d["base"]["buildings"])
        want.update({(plan.ids[n], seat): count for n, count in d["base"]["start"].items() if count})
        want[214, seat] += 1
    want[214, 8] += 1
    want.update((plan.ids[n], owner) for n, _x, _y, owner in plan.more_units)
    body = table["UNIT"]
    got = collections.Counter((word(body, at + 8), body[at + 16] + 1) for at in range(0, len(body), 36))
    same("놓은 유닛", sorted(want.items()), sorted(got.items()))
    if wrong:
        raise RecipeError("저장한 맵이 설계와 다릅니다. 맵을 남기지 않습니다.\n- " + "\n- ".join(wrong))


# --- 만들기 ---

@contextlib.contextmanager
def fixed_tiles(seed):
    """ISOM 붓이 고르는 바닥 그림도 설계를 따르게 한다. 그래야 같은 설계가 같은 맵이 된다."""
    old = os.environ.get("SPLASH_SEED")
    os.environ["SPLASH_SEED"] = str(seed)
    try:
        yield
    finally:
        os.environ.pop("SPLASH_SEED")
        if old is not None:
            os.environ["SPLASH_SEED"] = old


def shape_land(plan, work):
    """땅을 그리고 기지를 앉히고 꾸민 뒤 잰다. 안 맞으면 까닭을 적어 거절한다."""
    ground = plan.land
    sizes = {s["name"]: (s["place_w"], s["place_h"]) for s in plan.stats.values()}
    cli = scmap.new_map(work, ground.width, ground.height, ground.tileset, ground.palette[1], melee=False, install=install())
    try:
        ground.draw(cli, land.template_box(plan.buildings(), sizes))
        plan.sites = land.settle(cli, ground, sizes, plan.buildings(), plan.troops())
        taken = {(int(x) + i, int(y) + j) for mine in plan.sites.values() for _n, x, y in mine["buildings"] + mine["troops"]
                 for i in range(-3, 6) for j in range(-3, 4)}
        rows = land.dress(cli, ground, taken, plan.design["land"].get("dress", 90))
        if rows:
            with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
                f.write(f"splash-objects 1\n{ground.width} {ground.height}\n" + "\n".join(rows) + "\n")
                f.flush()
                cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli._tile_grid = None
        plan.measured = land.inspect(cli, ground, plan.sites, sizes)
    except land.LandError as e:
        raise RecipeError(str(e)) from None
    return cli


def sketch(plan, out):
    """거절된 설계의 땅만 그려 눈으로 볼 수 있게 남긴다. 하는 맵이 아니므로 이름에 적는다. (경로, 땅의 문제)"""
    path, fault = os.path.splitext(os.path.abspath(out))[0] + "-NOT-PLAYABLE.scx", None
    work = path + ".making.scx"
    try:
        with fixed_tiles(plan.land.seed):
            shape_land(plan, work)
    except RecipeError as e:
        fault = str(e)
    try:
        shutil.move(work, path)
    finally:
        if os.path.exists(work):
            os.unlink(work)
    return path, fault


def build(plan, out):
    """맵을 만든다. 자리와 잰 값은 plan.sites, plan.measured 에 남는다."""
    work = os.path.abspath(out) + ".making.scx"
    chk = work + ".chk"
    try:
        with fixed_tiles(plan.land.seed):
            cli = shape_land(plan, work)
        cli.set_map_name(plan.say(plan.text["title"]), plan.say(plan.text["description"]))
        main = plan.roles["main"]["id"]
        race = "zerg" if 35 <= main < 60 else "protoss" if 60 <= main < 89 else "terran"
        scmap.setup_usemap_players(cli, len(plan.seats), [8], "terran", race)
        for number, name in enumerate(plan.text["forces"], 1):
            cli.edit("force", "set", work, str(number), "--name", plan.say(name), "--random-allies", "off")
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
    p.add_argument("--unit", help="설계의 적(main)만 바꿔 본다")
    p.add_argument("--boss", help="설계의 대장만 바꿔 본다")
    p.add_argument("--escort", help="설계의 호위만 바꿔 본다")
    p.add_argument("--hordes", type=int, help="한 줄에 오는 부대 수만 바꿔 본다")
    p.add_argument("--level", help="난이도만 바꿔 본다: " + ", ".join(balance.TARGET))
    p.add_argument("--add", action="append", default=[], help="단계·글·유닛·로케이션·트리거를 더 얹는 JSON (여러 번 가능)")
    p.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일 (여러 번 가능)")
    p.add_argument("--draft", action="store_true", help="거절돼도 땅만 그린 맵을 <이름>-NOT-PLAYABLE.scx 로 남긴다")
    p.add_argument("--check", action="store_true", help="맵을 만들지 않고 설계와 난이도만 잰다")
    p.add_argument("--tune", metavar="새설계.json", help="우리 유닛과 업그레이드의 값을 난이도에 맞게 옮겨 새 설계로 적는다")
    p.add_argument("--list-units", action="store_true", help="고를 수 있는 적을 보여 준다")
    args = p.parse_args()
    if args.list_units:
        stats = unit_table()
        for row in load("units.json")["enemies"]:
            print(row["id"], row["label"], stats[str(row["id"])]["name"], sep="\t")
        return
    if not args.design:
        raise RecipeError("설계가 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.\n"
                          "먼저 정할 것: 컨셉과 고민, 적과 대장, 단계(처음·중간·고비·끝), 구도와 지형, 기지 배치, 돈과 값, 글.\n"
                          "NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 JSON 을 쓴 뒤 --design 으로 주세요. examples/ 는 베끼지 말고 보고 배웁니다.")
    if not args.check and not args.tune and (not args.out or not args.out.lower().endswith(".scx")):
        raise RecipeError("만들 맵의 경로를 .scx 로 적어 주세요.")
    plan = Plan(unit_table(), load(os.path.abspath(args.design)), args.unit, args.boss, args.escort, args.hordes,
                args.level, args.add, args.extra_triggers)
    same = plan.copied()
    if same:
        raise RecipeError("예시 설계를 그대로 쓴 칸이 있습니다: " + ", ".join(sorted(set(same))) + ". 컨셉에 맞게 새로 쓰세요.")
    try:
        if args.tune:
            for key, (old, new) in balance.tune(plan).items():
                label = plan.rules["upgrades"].get(key) or plan.rules["fighters"][key]
                print(f"값을 옮김: {label['label']} {old} → {new}")
            foe = plan.design["foe"]
            for role, word in (("main", args.unit), ("boss", args.boss), ("escort", args.escort)):
                if word:
                    foe[role]["unit"] = plan.roles[role]["label"]
                    foe[role].pop("label", None)
            plan.design["hordes"], plan.design["difficulty"] = plan.hordes, plan.level
            with open(args.tune, "w", encoding="utf-8") as f:
                json.dump(plan.design, f, ensure_ascii=False, indent=1)
        report = balance.judge(plan)
    except balance.TooWeak as e:
        text = str(e)
        if args.out and args.draft:          # 난이도 문제가 땅의 문제를 가리지 않게 함께 알린다
            path, fault = sketch(plan, args.out)
            text += (f"\n땅도 고치세요: {fault}" if fault else "\n땅은 괜찮습니다.") + f"\n땅만 그린 맵: {path}"
        raise RecipeError(text) from None
    print(report["text"])
    if args.check or not args.out:
        return
    try:
        build(plan, args.out)
    except RecipeError as e:
        raise RecipeError(f"{e}\n땅만 그린 맵: {sketch(plan, args.out)[0]}" if args.draft else str(e)) from None
    m = plan.measured
    print(f"땅: 적이 걸어오는 거리 {m['lengths']}타일, 바닥이 아닌 땅 {m['decor']:.0%}, 가장 큰 빈 네모 {m['empty']}타일")
    if plan.idle:
        print("몸집으로만 쓰는 건물: " + ", ".join(plan.idle))
    print(f"{plan.roles['main']['label']} {plan.hordes}부대, 무리 {len(plan.waves)}번 → {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (RecipeError, scmap.CliError) as e:
        sys.exit(f"오류: {e}")
