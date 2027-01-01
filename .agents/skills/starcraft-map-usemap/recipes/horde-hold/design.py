"""설계 파일을 읽고 거른다. 놀 수 없는 것은 거절하고, 취향은 알려 주기만 한다. 칸의 뜻은 NOTES.md 의 '설계 파일 형식' 에 있다."""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen"), os.path.join(HERE, os.pardir, os.pardir, "scripts")]
import scmap     # noqa: E402
import land      # noqa: E402
import waves     # noqa: E402
import roster    # noqa: E402

LEVELS = ("쉬움", "보통", "어려움", "아주 어려움")
UNIT_LIMIT = 1500              # 게임이 한꺼번에 담는 유닛 1700 에서 건물과 우리 편 몫을 뺀 수
PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로"), "와": ("과", "와")}
PARTICLES.update({pair[0][0]: pair for pair in list(PARTICLES.values()) if len(pair[0]) == 1})       # ${적을} 로 적어도 받침에 맞춘다
MOST = 7                       # 여덟 자리에서 적이 쓰는 하나(P8)를 뺀 사람 자리
NEED = {"concept", "worries", "difficulty", "hordes", "foes", "stages", "money", "kit", "upgrades", "techs", "sides", "seats", "land", "text"}
# 안 적으면 이렇게 논다. 지금 있는 사람의 줄에서만 오는 것은 사용자가 정한 것이고, 나머지는 배운 맵의 방식이다
USUAL = {"empty_lanes": "비움", "win": {"how": "다 막기"}, "breach": {"how": "몰림"}, "out": {"when": "다 잃으면"}, "see_foes": True}
MAYBE = {"party", "sounds", "bend", "_설명", *USUAL}
# 거절하는 검사 가운데 사용자가 말했을 때 풀 수 있는 것. 놀 수 있는지를 재는 것은 여기에 없다
BEND = {"balance": "한 유닛만 뽑아도 이기거나 안 뽑는 쪽이 나은 유닛이 있어도 된다", "length": "한 판이 7~35분을 벗어나도 된다(2~120분)",
        "open": "탁 트인 땅", "similar": "예시나 앞서 만든 설계와 비슷해도 된다", "idle": "가만히 있어도 오래 버틴다",
        "lab": "연구만 하는 건물을 기지나 떼가 지나는 길에 섞는다. 부수러 오는 것이 놀이일 때만",
        "seats": "사람 자리를 7개보다 적게 한다. 사용자가 바라거나 컨셉에 꼭 필요할 때만",
        "levels": "공격·방어·실드의 최대 단계를 낮추거나, 0이 아닌 단계에서 시작하거나, 값을 가파르게 올린다. 사용자가 바랄 때만",
        "research": "업그레이드나 연구가 1초 넘게 걸린다. 기다리는 것이 컨셉일 때만"}
ADDABLE = {"stages", "text", "kit", "foes", "locations", "units", "triggers"}
TEXTS = {"title": str, "description": str, "forces": list, "names": dict, "board": str, "briefing": list,
         "objectives": str, "start": str, "tips": list, "progress": str, "breach": str, "out": str, "victory": str, "defeat": str}
SOUNDS = {"start", "breach", "out", "victory", "defeat"}
# 숫자 칸: (가장 작은 값, 가장 큰 값, 빼도 되는가)
DEFENCE = {"hp": (1, 60000), "shields": (0, 30000, 1), "armor": (0, 100, 1)}
PRICE = {"minerals": (0, 60000), "seconds": (1, 2500)}
GUN = {"damage": (1, 60000), "bonus": (0, 60000)}
MONEY = {"start": (0, 100000), "per_kill": (0, 1000), "first_wait": (0, 600), "per_wave": (0, 60000, 1)}
STAGE = {"waves": (1, 60), "next_when": (0, 1.5, 1), "every": (5, 900, 1), "once_per": (1, 7, 1), "rest": (0, 300, 1), "bonus": (0, 60000, 1)}
FOE = {"hp": (1, 60000), "dps": (.1, 60000), "armor": (0, 100, 1)}
UPGRADE = {"levels": (1, 255, 1), "start": (0, 255, 1), "minerals": (0, 60000), "more": (0, 250, 1), "seconds": (.1, 2500, 1)}
RESEARCH = {"minerals": (0, 60000), "seconds": (.1, 2500, 1)}
AT_ONCE = .5                   # 업그레이드와 연구는 누르면 바로 끝난다. 안 적으면 이 초를 넣는다
WHOLE = {"hp", "shields", "armor", "minerals", "damage", "bonus", "waves", "levels", "once_per", "more", "start", "per_kill", "per_wave"}
LAND = {"size", "tileset", "how", "bases", "gates", "features"}
COLORS = {"\x02": "\\u0002(기본)", "\x03": "\\u0003(노랑)", "\x04": "\\u0004(흰색)", "\x06": "\\u0006(빨강)", "\x07": "\\u0007(초록)"}
NO_COLOR = {"title", "description", "forces", "names", "board", "briefing"}       # 화면마다 색이 달라 넣지 않는다
MUST_COLOR = {"objectives": "\x03\x07\x06", "victory": "\x07", "breach": "\x06", "out": "\x06", "defeat": "\x06"}
EXAMPLES = os.path.join(HERE, "examples")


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


def owned(side):
    """기지 한 가지에 처음부터 있는 건물 모두. lab 은 따로 떼어 모아 둔 연구 건물이다."""
    return side["buildings"] + side.get("lab", [])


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
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return json.loads(out.stdout)


class Plan:
    """설계 하나를 읽어 맵 내용을 정한다. 게임 파일은 stats 로만 받는다."""

    def __init__(self, stats, design, swap=None, hordes=None, level=None, add=(), extra=()):
        self.stats, self.roster, self.rules = stats, load("units.json"), load("kit.json")
        self.ids = {s["name"]: int(i) for i, s in stats.items()}
        self.more_units, self.more_places, self.more_triggers = [], {}, []
        self.quiet, self.notes = [], []                       # 안 적어서 넣은 값, 알려 줄 것
        d = self.design = json.loads(json.dumps(design))      # 받은 설계는 건드리지 않는다
        lack, odd = NEED - set(d), set(d) - NEED - MAYBE
        if lack or odd:
            raise RecipeError("설계의 항목이 맞지 않습니다." + (f" 정해야 할 것: {', '.join(sorted(lack))}." if lack else "")
                              + (f" 모르는 것: {', '.join(sorted(odd))}." if odd else "") + " 뜻은 NOTES.md 의 '설계 파일 형식' 에 있습니다.")
        for key, usual in USUAL.items():
            if key not in d:
                d[key] = json.loads(json.dumps(usual))
                self.quiet.append(f"{key}: {json.dumps(usual, ensure_ascii=False)}" + (" (인원 보정 켜짐: 지금 있는 사람의 줄에서만 나온다)" if key == "empty_lanes" else " (배운 맵의 방식)"))
        if "party" not in d:
            d["party"] = max(1, round(len(d["land"].get("bases", [])) * .6))       # 자리의 절반에서 3분의 2쯤
            self.quiet.append(f"party: {d['party']}")
        for name in add:
            self._add(load(os.path.abspath(name)))
        for name in extra:
            with open(name, encoding="utf-8") as f:
                self.more_triggers.append(f.read().strip())
        for name, unit in (swap or {}).items():
            if name not in d["foes"]:
                raise RecipeError(f"foes 에 '{name}' 이 없습니다: {', '.join(d['foes'])}")
            d["foes"][name].update(unit=unit, label=self.find(unit)["label"])
        if hordes is not None:
            d["hordes"] = hordes
        d["difficulty"] = level or d["difficulty"]
        self.bend = d.get("bend", {})
        self._all(self._format)
        self.kit, self.upgrades, self.text, self.stages = d["kit"], d["upgrades"], d["text"], d["stages"]
        self.level, self.hordes, self.party, self.shared = d["difficulty"], d["hordes"], d["party"], d["empty_lanes"] == "나옴"
        self.foes, self.land, self.sites, self.measured, self.best = {}, None, None, None, {}
        self._all(self._land, self._foes)
        self.seats, self.lanes = range(1, self.land.seats + 1), range(1, self.land.lanes + 1)       # 줄 = 자리 + 주인 없는 줄
        if len(self.lanes) > len(self.seats) and not self.shared:
            raise RecipeError("land.spare(주인 없는 줄)는 empty_lanes 가 나옴일 때만 씁니다.")
        self._all(self._stages, self._sides, self._texts)
        self._all(self._check)
        self.set_strength(1.0)

    def _all(self, *steps):
        """서로 상관없는 검사를 모두 돌려, 한 문제가 다른 문제를 가리지 않게 한꺼번에 알린다."""
        faults = []
        for step in steps:
            try:
                step()
            except RecipeError as e:
                faults.append(str(e))
        if faults:
            raise RecipeError(faults[0] if len(faults) == 1 else "고칠 곳이 여럿입니다.\n- " + "\n- ".join(faults))

    def set_strength(self, value):
        """적의 세기. balance 가 난이도에 맞는 값을 찾아 넣는다."""
        self.strength = value
        for foe in self.foes.values():
            foe.update(waves.enemy_stats(self.stats, foe["id"], foe["spec"], value))

    def side(self, seat):
        return self.design["sides"][self.design["seats"][seat - 1]]

    def label(self, name):
        """유닛의 한국어 이름."""
        for part in ("fighters", "support"):
            if name in self.rules[part]:
                return self.rules[part][name]["label"]
        return self.text["names"].get(name, name.split(" ", 1)[-1])

    # --- 형식 ---

    def _add(self, more):
        """설계 위에 더 얹는다. 단계는 뒤에 붙고, 나머지는 더해진다."""
        if set(more) - ADDABLE - {"_설명"}:
            raise RecipeError("더할 수 없는 항목입니다: " + ", ".join(sorted(set(more) - ADDABLE)))
        for row in more.get("stages", []):
            row = dict(row)
            at = row.pop("at", None)       # 몇 번째 단계 앞에 끼울지. 없으면 맨 뒤
            self.design["stages"].insert(len(self.design["stages"]) if at is None else at - 1, row)
        self.design["kit"].update(more.get("kit", {}))
        self.design["foes"].update(more.get("foes", {}))
        for key, value in more.get("text", {}).items():
            old = self.design["text"].get(key)
            self.design["text"][key] = {**old, **value} if isinstance(value, dict) else old + value if isinstance(value, list) else value
        self.more_places.update(more.get("locations", {}))
        self.more_units += more.get("units", [])
        self.more_triggers += more.get("triggers", [])

    def _format(self):
        """칸의 이름과 숫자의 폭을 본다. 어느 칸인지 모두 모아 알린다."""
        d, faults, say = self.design, [], lambda t: faults.append(t)

        def numbers(where, row, spec, others=()):
            if not isinstance(row, dict):
                return say(f"{where}: 이름과 값의 묶음이어야 합니다")
            faults.extend(f"{where}.{k}: 모르는 칸입니다" for k in row if k not in spec and k not in others)
            for key, (low, high, *free) in spec.items():
                value = row.get(key)
                if key not in row:
                    if not free:
                        say(f"{where}.{key}: 빠졌습니다({low}~{high})")
                elif isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high \
                        or key in WHOLE and value != int(value):
                    say(f"{where}.{key}: {low}~{high} 의 {'정수' if key in WHOLE else '수'}여야 합니다(지금 {value})")

        def counts(where, row, names, high=200):
            if not isinstance(row, dict) or any(k not in names or not isinstance(v, int) or not 0 < v <= high for k, v in row.items()):
                say(f"{where}: {{이름: 수}} 꼴이고 이름은 {', '.join(sorted(names)[:8])} 가운데서, 수는 1~{high} 입니다(지금 {row})")

        def one_of(where, value, names):
            if value not in names:
                say(f"{where}: {', '.join(names)} 가운데 하나입니다(지금 {value})")
        one_of("difficulty", d["difficulty"], LEVELS)
        one_of("empty_lanes", d["empty_lanes"], ("비움", "나옴"))
        one_of("see_foes", d["see_foes"], (True, False))
        if set(self.bend) - set(BEND) or not all(isinstance(v, str) and len(v) > 3 for v in self.bend.values()):
            say(f"bend: 풀 수 있는 것은 {', '.join(BEND)} 이고 사용자가 한 말을 까닭으로 적습니다. 다른 기준은 놀 수 있는지를 재는 것이라 못 풉니다")
        if not isinstance(d["hordes"], int) or not 5 <= d["hordes"] <= 3000:
            say("hordes: 한 자리에 오는 부대 수, 5~3000 의 정수입니다")
        faults += roster.welcome(self)
        for name, row in d["foes"].items():
            harmless = isinstance(row, dict) and "unit" in row and roster.unarmed(self, row["unit"])
            numbers(f"foes.{name}", row, {**FOE, "dps": (.1, 60000, 1)} if harmless else FOE, ("unit", "label", "fixed"))
            if "unit" not in row:
                say(f"foes.{name}.unit: 빠졌습니다")
        gates = d["land"].get("gates", {})
        for i, row in enumerate(d["stages"], 1):
            at = f"stages 의 {i}번째"
            numbers(at, row, STAGE, ("size", "say", "horde", "with", "end_with", "once", "from", "sound"))
            size = row.get("size")
            if not isinstance(size, list) or len(size) != 2 or not all(isinstance(v, (int, float)) and v > 0 for v in size):
                say(f"{at}.size: [첫 무리, 마지막 무리] 의 크기 비율 두 개여야 합니다")
            counts(f"{at}.horde(한 부대에 든 적)", row.get("horde") or 0, d["foes"], 24)
            for key in ("with", "end_with", "once"):
                counts(f"{at}.{key}", row.get(key, {}), d["foes"], 100)
            if "next_when" not in row and "every" not in row:
                say(f"{at}: 다음 무리가 언제 오나요? next_when(남은 적의 비율)이나 every(초), 또는 둘 다 적습니다")
            if "rest" in row and "next_when" not in row:
                say(f"{at}.rest: 적이 줄어든 뒤 쉬는 초라서 next_when 이 있어야 합니다")
            if any(g not in gates for g in row.get("from", [])) or row.get("from") == []:
                say(f"{at}.from: land.gates 의 이름({', '.join(gates)})을 적습니다")
            if not row.get("say"):
                say(f"{at}.say: 단계가 시작될 때 알릴 글이 없습니다")
        numbers("money", d["money"], MONEY, ("every", "by"))
        if "every" in d["money"]:
            numbers("money.every", d["money"]["every"], {"seconds": (3, 600), "minerals": (1, 60000)})
        self._ends(d, say, one_of, numbers)
        fighters, known = self.rules["fighters"], {**self.rules["fighters"], **self.rules["support"]}
        for name, row in d["kit"].items():
            if name not in known and name not in self.rules["buildings"]:
                if not any(f.startswith(f"{name}: ") for f in faults):
                    say(f"kit.{name}: 모르는 유닛이나 건물입니다. 영문 이름을 씁니다(python3 recipe.py --list-units)")
                continue
            rule = known.get(name, {})
            made = name in known and rule["at"] and not rule.get("merge") or any(name in s.get("builds", []) for s in d["sides"].values())
            armed = name in fighters or self.stats[str(self.ids[name])]["ground_weapon"] != 130 and name in self.rules["buildings"]
            price = PRICE if name not in known or any(name in s.get("trains", []) for s in d["sides"].values()) else {k: (*v, 1) for k, v in PRICE.items()}
            tank = name == "Terran Siege Tank (Tank Mode)"
            numbers(f"kit.{name}", row, {**DEFENCE, **(price if made else {}), **(GUN if armed else {})}, ("siege",) if tank else ())
            siege = row.get("siege") if tank else [1, 0]
            if not isinstance(siege, list) or len(siege) != 2 or not all(isinstance(v, int) and 0 <= v <= 60000 for v in siege):
                say(f"kit.{name}.siege: [시즈모드 피해, 업그레이드당 늘어나는 피해] 두 정수여야 합니다")
        for key, row in d["upgrades"].items():
            one_of("upgrades 의 번호", key, self.rules["upgrades"])
            numbers(f"upgrades.{key}", row, UPGRADE)
            most = self.rules["upgrades"].get(key, {"most": 1})["most"]
            if isinstance(row, dict):
                row.setdefault("more", 0)
                if row.setdefault("levels", most) < most and "levels" not in self.bend:
                    say(f"upgrades.{key}.levels: 공격·방어·실드는 {most}단계까지 엽니다. 이 칸을 빼세요. 너무 세지면 뒤쪽 단계의 적을 더 세게 합니다. 사용자가 막아 달라면 bend.levels 에 그 말을 적으세요")
                if row.setdefault("start", 0) and "levels" not in self.bend:
                    say(f"upgrades.{key}.start: 업그레이드는 0단계에서 시작합니다. 이 칸을 빼세요. 사용자가 바라면 bend.levels 에 그 말을 적으세요")
                if isinstance(row["start"], int) and isinstance(row["levels"], int) and row["start"] > row["levels"]:
                    say(f"upgrades.{key}.start: 최대 단계({row['levels']})보다 높습니다")
                if all(isinstance(row.get(k), int) for k in ("minerals", "more", "levels")) and row["minerals"] + row["more"] * row["levels"] > 65535:
                    say(f"upgrades.{key}: 마지막 단계의 값이 65535 를 넘어 되돌아갑니다. minerals 나 more 를 줄이세요")
        for key, row in d["techs"].items():
            one_of("techs 의 번호", key, self.rules["techs"])
            if row != "처음부터":
                numbers(f"techs.{key}", row, RESEARCH)
        for part in ("upgrades", "techs"):
            for key, row in d[part].items():
                if isinstance(row, dict) and isinstance(row.setdefault("seconds", AT_ONCE), (int, float)) and row["seconds"] > 1 and "research" not in self.bend:
                    say(f"{part}.{key}.seconds: 업그레이드와 연구는 바로 끝나게 합니다. 이 칸을 빼세요. 기다리는 것이 컨셉에 필요하면 bend.research 에 까닭을 적습니다")
        for name, s in d["sides"].items():
            lack = {"race", "buildings", "start", "trains", "builds"} - set(s)
            if lack or set(s) - {"race", "buildings", "start", "trains", "builds", "mine", "back", "lab"}:
                say(f"sides.{name}: 칸은 race, buildings, start, trains, builds 와 lab, mine, back(셋은 빼도 됨)입니다" + (f". 빠진 것: {', '.join(sorted(lack))}" if lack else ""))
                continue
            one_of(f"sides.{name}.race", s["race"], ("테란", "프로토스", "저그"))
            if set(s["start"]) <= set(known) or not any(f.startswith(f"{n}: ") for n in s["start"] for f in faults):      # 못 쓰는 유닛은 위에서 까닭을 알렸다
                counts(f"sides.{name}.start", s["start"], known, 40)
            counts(f"sides.{name}.back(탈락한 뒤 다음 단계에 돌려받는 것)", s.get("back", {}), d["kit"], 12)
            for part, i, row in [(part, i, row) for part in ("buildings", "lab") for i, row in enumerate(s.get(part, []), 1)]:
                if not isinstance(row, list) or len(row) != 3 or row[0] not in self.rules["buildings"] or not all(isinstance(v, (int, float)) for v in row[1:]):
                    say(f"sides.{name}.{part} 의 {i}번째: [건물 영문 이름, 옆, 앞] 이어야 합니다(지금 {row})")
            if "mine" in s and set(s["mine"]) != {"fields", "amount"}:
                say(f"sides.{name}.mine: fields([[옆, 앞], ...])와 amount(덩이마다 든 미네랄)를 적습니다")
        faults += [f"land.{k}: 빠졌습니다" for k in LAND if k not in d["land"]]
        faults += [f"land.{k}: 모르는 칸입니다" for k in d["land"] if k not in LAND | {"seed", "dress", "palette", "reveal", "spare"}]
        seats = len(d["land"].get("bases", []))
        if len(d["seats"]) != seats or any(s not in d["sides"] for s in d["seats"]):
            say(f"seats: 자리마다 sides 의 이름을 {seats}개 적습니다(land.bases 와 같은 차례)")
        if seats < MOST and "seats" not in self.bend:
            say(f"land.bases: 사람 자리가 {seats}개입니다. 컴퓨터는 적 하나뿐이니 {MOST}개까지 됩니다. 빈 자리를 남기지 말고 {MOST}개로 늘리세요(모자라면 맵을 키웁니다). 사용자가 적은 인원을 바라면 bend.seats 에 그 말을 적으세요")
        if not isinstance(d["party"], int) or not 1 <= d["party"] <= seats:
            say(f"party: 난이도를 몇 명에 맞출지, 1~{seats} 입니다")
        for key, path in {**d.get("sounds", {}), **{f"{i}단계": s["sound"] for i, s in enumerate(d["stages"], 1) if "sound" in s}}.items():
            if key not in SOUNDS and "단계" not in key or not isinstance(path, str) or not re.fullmatch(r"[\w/ ]+\.wav", path):
                say(f"sounds.{key}: 칸은 {', '.join(sorted(SOUNDS))} 이고 값은 스타에 든 소리의 경로입니다(sound/Misc/TRescue.wav 처럼)")
        if faults:
            raise RecipeError("설계의 칸을 고치세요. 칸의 뜻은 NOTES.md 의 '설계 파일 형식' 에 있습니다.\n- " + "\n- ".join(faults))

    def _ends(self, d, say, one_of, numbers):
        """이기는 법, 뚫렸을 때, 탈락의 칸."""
        win, breach, out = d["win"], d["breach"], d["out"]
        one_of("win.how", win.get("how"), ("다 막기", "버티기", "대장 잡기"))
        if win.get("how") == "버티기":
            numbers("win", win, {"minutes": (2, 120)}, ("how",))
        if win.get("how") == "대장 잡기" and win.get("foe") not in d["foes"]:
            say("win.foe: 잡으면 이기는 적의 이름(foes)을 적습니다")
        one_of("breach.how", breach.get("how"), ("몰림", "그대로", "목숨"))
        if breach.get("how") == "목숨":
            numbers("breach", breach, {"lives": (1, 2000)}, ("how",))
        one_of("out.when", out.get("when"), ("다 잃으면", "본진"))

    # --- 내용 ---

    def _land(self):
        try:
            self.land = land.Land(self.design["land"])
        except land.LandError as e:
            raise RecipeError("land: " + str(e)) from None
        except (KeyError, TypeError, ValueError) as e:
            raise RecipeError(f"land 의 꼴이 다릅니다({type(e).__name__}: {e}). bases 는 {{at: [x, y], front}} 의 목록, "
                              "gates 는 {쪽 이름: [[x, y], ...]}, features 는 kind 와 box 나 line·width 입니다.") from None
        self.quiet += self.land.quiet
        self.notes += self.land.notes

    def _foes(self):
        mine = {self.ids[n] for n in self.design["kit"] if n in self.ids}
        for name, spec in self.design["foes"].items():
            row = self.find(spec["unit"])
            number = roster.twin(self, row["id"], mine)
            if number in [f["id"] for f in self.foes.values()]:
                raise RecipeError(f"foes.{name}: 다른 적과 같은 유닛입니다. 능력치는 유닛 종류마다 하나뿐이니 다른 유닛을 고르세요.")
            self.foes[name] = {"spec": spec, "id": number, "label": spec.get("label") or name,
                               "speed": row["speed"], "hidden": row.get("hidden", False), "air": bool(self.stats[str(number)]["flyer"]), "bites": row.get("bites", True),
                               "score": max(1, self.stats[str(number)]["destroy_score"])}
            self.notes += [f"foes.{name}({row['label']}): {t}" for t in row.get("told", ())]
        by = self.design["money"].get("by")
        if by is None:
            by = min(self.foes, key=lambda n: self.foes[n]["score"])
            self.quiet.append(f"money.by: {by}")
        if by not in self.foes:
            raise RecipeError("money.by: per_kill 을 받는 기준이 되는 적의 이름(foes)입니다. 다른 적은 파괴 점수에 비례해 줍니다.")
        self.base_score = self.foes[by]["score"]

    def pay(self, name):
        return self.design["money"]["per_kill"] * self.foes[name]["score"] / self.base_score

    def _stages(self):
        gates = list(self.land.gates)
        try:
            self.waves = waves.wave_list(self.stages, self.hordes, gates)
        except ValueError as e:
            raise RecipeError(str(e)) from None
        self.caps = waves.caps(self.stages, self.waves)
        if len(self.waves) > 120:
            raise RecipeError(f"무리가 모두 {len(self.waves)}번입니다. 트리거가 너무 많아지니 120번까지로 줄이세요.")
        used = {k for s in self.stages for key in ("horde", "with", "end_with", "once") for k in s.get(key, {})}
        idle = set(self.foes) - used
        if idle:
            raise RecipeError(f"foes 의 {', '.join(sorted(idle))} 이(가) 어느 단계에도 안 나옵니다.".replace("이(가) ", ""))
        roster.threat(self)
        win = self.design["win"]
        self.lone = {k for s in self.stages for k in s.get("once", {})}          # 모두에게 하나뿐인 적
        both = self.lone & {k for s in self.stages for key in ("horde", "with", "end_with") for k in s.get(key, {})}
        if both:
            raise RecipeError(f"{', '.join(sorted(both))} 은 once 에도 있고 horde·with·end_with 에도 있습니다. 빈 줄을 치울 때 둘을 가를 수 없으니 다른 유닛으로 나누세요.")
        if any("once_per" in s and not s.get("once") for s in self.stages):
            raise RecipeError("stages 의 once_per 는 once 가 있는 단계에만 적습니다(사람 몇 명마다 하나인지).")
        if win["how"] == "대장 잡기" and win["foe"] not in {**self.waves[-1]["extra"], **self.waves[-1]["once"]}:
            raise RecipeError("win.foe 는 마지막 단계의 end_with 나 once 에 있어야 합니다. 그래야 마지막에 나온 대장을 잡고 이깁니다.")
        for g in set(gates) - {g for w in self.waves for g in w["split"]}:
            self.notes.append(f"land.gates 의 {g} 에서는 아무것도 안 나옵니다.")
        for i, s in enumerate(self.stages, 1):
            if "from" not in s and len(gates) > 1:
                self.quiet.append(f"stages 의 {i}번째.from: {gates[0]}")
        sizes = [w["size"] for w in self.waves]
        if max(sizes) < sizes[0] * 2:
            self.notes.append(f"무리의 크기가 거의 안 늘어납니다({sizes[0]} → {max(sizes)}부대).")
        shapes = {json.dumps([s["horde"], sorted({**s.get('with', {}), **s.get('end_with', {}), **s.get('once', {})}), s.get("from")], sort_keys=True) for s in self.stages}
        if len(shapes) == 1 and len(self.stages) > 1:
            self.notes.append("모든 단계에서 같은 적이 같은 데서 나옵니다. 일부러 그런 것이 아니면 구성이나 방향을 바꿔 보세요.")

    def _sides(self):
        """쪽마다 뽑고 짓고 올릴 것. 조건을 채울 길이 없거나 쓸데없는 버튼은 받지 않는다."""
        faults, rules, kit = [], self.rules, self.kit
        known = {**rules["fighters"], **rules["support"]}
        self.loadout = {}
        shown = set(self.design["seats"])
        for name, s in self.design["sides"].items():
            if name not in shown:
                faults.append(f"sides.{name}: seats 에 안 쓰였습니다")
                continue
            at, have, reach = f"sides.{name}", {b[0] for b in owned(s)}, roster.reach({b[0] for b in owned(s)} | set(s["builds"]))
            out = self.loadout[name] = {"fighters": [n for n in s["trains"] if n in rules["fighters"]], "trains": list(s["trains"])}
            for n in [*s["trains"], *s["builds"], *have]:
                row = known.get(n) or rules["buildings"].get(n)
                if not row or row["race"] != s["race"]:
                    faults.append(f"{at}: {n} 은 {s['race']} 의 것이 아니거나 모르는 이름입니다")
                elif n not in kit:
                    faults.append(f"{at}: kit 에 {n} 의 값이 없습니다")
            if faults:
                continue
            mixed = [b[0] for b in s["buildings"] if rules["buildings"][b[0]]["job"] == "기술"]
            if mixed and "lab" not in self.bend:
                faults.append(f"{at}.buildings: {', '.join(mixed)} 은 연구만 하는 건물입니다. 노는 곳과 섞이지 않게 {at}.lab 으로 옮겨 가장자리에 한 줄로 모으세요")
            odd = [b[0] for b in s.get("lab", []) if rules["buildings"][b[0]]["job"] not in ("기술", "인구")]
            if odd:
                faults.append(f"{at}.lab: {', '.join(odd)} 은 기지에 두는 건물입니다. buildings 로 옮기세요")
            worker = {"테란": "Terran SCV", "프로토스": "Protoss Probe", "저그": "Zerg Drone"}[s["race"]]
            shop = {n for n in s["builds"] if rules["buildings"][n]["job"] == "부속"}
            for n in s["trains"]:
                need = known[n]["needs"]
                if not known[n]["at"]:
                    faults.append(f"{at}.trains: {self.label(n)} 은 건물에서 못 뽑습니다. 게임이 막는 것입니다. {at}.start 에 적으면 처음에 놓아 줍니다")
                    continue
                for base in known[n].get("from", ()):
                    if base not in {**s["start"], **dict.fromkeys(s["trains"])}:
                        faults.append(f"{at}: {self.label(n)} 은 {known[base]['label']} 이 변하거나 합쳐져 나옵니다. {base} 를 trains 에 함께 적으세요")
                if not set(known[n]["at"]) & reach or set(need) - reach:
                    lack = [" 나 ".join(known[n]["at"])] if not set(known[n]["at"]) & reach else []
                    faults.append(f"{at}: {self.label(n)} 을 뽑으려면 {', '.join(lack + sorted(set(need) - reach))} 가 buildings 나 builds 에 있어야 합니다")
            for n in s["builds"]:
                lack = [b for b in rules["buildings"][n]["needs"] if b not in reach]
                if lack:
                    faults.append(f"{at}: {n} 을 지으려면 {', '.join(lack)} 가 있어야 합니다")
            if set(s["builds"]) - shop and worker not in {**s["start"], **dict.fromkeys(s["trains"])}:
                faults.append(f"{at}: 지을 일꾼({worker})이 start 나 trains 에 없습니다")
            if worker in s["trains"] and not set(s["builds"]) - shop and "mine" not in s and s["race"] != "테란":
                faults.append(f"{at}: {worker} 는 지을 것도 캘 것도 없어 뽑아도 쓸 데가 없습니다")
            for b in shop:
                if not {n for n in s["trains"] if b in known[n]["needs"]} and not any(self.rules["upgrades"][k]["at"] == b for k in self.upgrades) \
                        and not any(self.rules["techs"][k]["at"] == b for k in self.design["techs"]):
                    faults.append(f"{at}: {b.split(' ', 1)[1]} 을 달아도 쓸 데가 없습니다")
            if "Zerg Creep Colony" in s["builds"] and not {"Zerg Sunken Colony", "Zerg Spore Colony"} & set(s["builds"]):
                faults.append(f"{at}: Creep Colony 는 Sunken 이나 Spore 로 바꿀 수 있을 때만 엽니다")
            if {"Zerg Sunken Colony", "Zerg Spore Colony"} & set(s["builds"]) and "Zerg Creep Colony" not in reach:
                faults.append(f"{at}: Sunken 이나 Spore 는 Zerg Creep Colony 를 바꿔 만듭니다. builds 에 함께 적으세요")
            mine = [n for n in [*s["trains"], *s["start"]] if n in known]
            out["upgrades"] = {k: {**u, "levels": min(u["levels"], rules["upgrades"][k]["most"])} for k, u in self.upgrades.items()
                               if set(rules["upgrades"][k]["for"]) & set(mine) and rules["upgrades"][k]["at"] in reach
                               and not (rules["upgrades"][k]["kind"] == "하늘" and not any(f["air"] for f in self.foes.values()))}
            for k, u in out["upgrades"].items():
                deep = rules["upgrades"][k].get("deep")
                if u["levels"] > 1 and deep and deep not in reach \
                        or u["levels"] > 2 and s["race"] == "저그" and "Zerg Hive" not in reach:
                    faults.append(f"{at}: {rules['upgrades'][k]['label']} 2단계부터는 {deep}(저그 3단계는 Hive)가 있어야 합니다")
            out["techs"] = {k: t for k, t in self.design["techs"].items() if set(rules["techs"][k]["for"]) & set(mine)
                            and (t == "처음부터" or rules["techs"][k]["at"] in reach)}
            out["born"] = roster.born(self, name, mine, out["techs"], reach)
            cheap = min((kit[n]["minerals"] for n in out["fighters"] if "minerals" in kit[n]), default=0)
            for k, u in out["upgrades"].items():
                if rules["upgrades"][k]["most"] > 1 and cheap and u["more"] > cheap and "levels" not in self.bend:
                    faults.append(f"{at}: upgrades.{k}.more 가 {u['more']} 입니다. 한 단계마다 오르는 값은 가장 싼 병력 하나의 값({cheap})까지입니다. "
                                  "값을 가파르게 올려 못 사게 하지 말고, 너무 세지면 뒤쪽 stages 의 적을 더 세게 하세요")
            guards = [n for n in reach if rules["buildings"][n]["job"] == "방어"]
            out["guards"], out["worker"] = guards, worker
            supply = sum(self.stats[str(self.ids[n])]["supply_provided"] for n in [*[b[0] for b in owned(s)], *[u for u, c in s["start"].items() for _ in range(c)]]) / 2
            out["supply"] = min(200, supply)
            for air in (False, True):
                foes = [f["label"] for f in self.foes.values() if f["air"] == air]
                able = [n for n in [*out["fighters"], *s["start"], *guards] if n == "Terran Bunker" and "Terran Marine" in mine
                        or waves.weapon_of(self.stats, self.ids[n], air)[0] != 130]
                if foes and not able:
                    faults.append(f"{at}: {', '.join(foes)} 을 때릴 수 있는 것이 없습니다({'하늘' if air else '땅'}). trains 나 builds 에 더하세요")
            hidden = [f["label"] for f in self.foes.values() if f["hidden"]]
            if hidden and not any(self.stats[str(self.ids[n])]["detector"] for n in {*reach, *s["trains"], *s["start"]}):
                faults.append(f"{at}: 숨는 적({', '.join(hidden)})을 찾아낼 것이 없습니다. {', '.join(roster.EYES)} 가운데 하나를 더하세요")
            roster.tell(self, at, mine)
            if not out["fighters"] and not guards and not s["start"]:
                faults.append(f"{at}: 싸울 것이 하나도 없습니다")
            elif len(out["fighters"]) == 1:
                self.notes.append(f"{at}: 뽑을 싸움 유닛이 하나뿐이라 무엇을 뽑을지 고민이 없습니다.")
            cheap = min((kit[n]["minerals"] for n in s["trains"] if "minerals" in kit[n]), default=0)
            if self.design["money"]["start"] < cheap and not s["start"] and not guards:
                faults.append(f"{at}: 처음 돈으로 아무것도 못 뽑고 처음 병력도 없어 시작할 수 없습니다")
        used_up = {k for o in self.loadout.values() for k in o.get("upgrades", {})}
        for k in set(self.upgrades) - used_up:
            if self.rules["upgrades"][k]["kind"] != "하늘":        # 나는 적이 없으면 말없이 닫아도 된다
                faults.append(f"upgrades.{k}({self.rules['upgrades'][k]['label']}): 쓰는 유닛이나 하는 건물({self.rules['upgrades'][k]['at']})이 없습니다")
        for k in set(self.design["techs"]) - {k for o in self.loadout.values() for k in o.get("techs", {})}:
            faults.append(f"techs.{k}({self.rules['techs'][k]['label']}): 쓰는 유닛이나 연구할 건물이 없습니다")
        named = {n for s in self.design["sides"].values() for n in [*s["trains"], *s["builds"], *s["start"], *s.get("back", {}), *[b[0] for b in owned(s)]]}
        if set(kit) - named:
            faults.append(f"kit 에만 있고 아무도 안 쓰는 것: {', '.join(sorted(set(kit) - named))}")
        if faults:
            raise RecipeError("\n- ".join(faults))

    def _texts(self):
        t, faults = self.text, []
        for key, kind in TEXTS.items():
            if not isinstance(t.get(key), kind) or not t[key] and key not in ("names", "tips"):
                faults.append(f"text.{key}: 글이 비었거나 꼴이 다릅니다. 언제 나오는 글인지는 NOTES.md 의 글 표에 있습니다")
        if set(t) - set(TEXTS) - {"progress_every"}:
            faults.append("text 의 모르는 칸: " + ", ".join(sorted(set(t) - set(TEXTS))))
        if faults:
            raise RecipeError("\n- ".join(faults))
        self.every = t.get("progress_every", 3)
        if "progress_every" not in t:
            self.quiet.append("text.progress_every: 3")
        if len(t["forces"]) != 2 or len(set(t["forces"])) != 2:
            faults.append("text.forces 는 서로 다른 이름 두 개여야 합니다")

        def walk(v):
            if isinstance(v, str):
                yield v
            elif isinstance(v, (list, dict)):
                for x in v.values() if isinstance(v, dict) else v:
                    yield from walk(x)
        labels = "|".join(map(re.escape, self.foes))
        for text in [*walk({k: v for k, v in t.items()}), *(s["say"] for s in self.stages)]:
            if re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로|\$\{(" + labels + r")\}[\x02-\x07]?(이|가|을|를|은|는|와|과|으로|로)(?![가-힣])", text) or not text.strip():
                faults.append(f"글을 고치세요: '{text[:30]}'. 조사는 괄호 안에 ${{이름를}} 처럼 적으면 받침에 맞게 나옵니다")
        try:
            for text in [*walk({k: v for k, v in t.items()}), *(s["say"] for s in self.stages)]:
                self.say(text, done=0, left=0)
        except RecipeError as e:
            faults.append(str(e))
        faults += self._colors()
        if faults:
            raise RecipeError("글을 고치세요.\n  - " + "\n  - ".join(faults))

    def _colors(self):
        """중요한 말이 색으로 갈리는지 본다. 색의 뜻은 NOTES.md 의 '글' 표에 있다."""
        t, faults = self.text, []
        told = {k: t[k] for k in ("start", "progress", "breach", "out", "victory", "defeat")}
        told.update({f"tips 의 {i}번째": tip["say"] for i, tip in enumerate(t["tips"], 1)})
        told.update({f"stages 의 {i}번째.say": s["say"] for i, s in enumerate(self.stages, 1)})
        for where, text in {**told, "objectives": t["objectives"]}.items():
            odd = sorted({f"\\u{ord(c):04x}" for c in text if c < " " and c not in COLORS and c != "\n"})
            if odd:
                faults.append(f"{where}: {', '.join(odd)} 은 쓰지 않습니다. {' '.join(COLORS.values())} 만 씁니다")
            lack = [COLORS[c] for c in MUST_COLOR.get(where, "") if c not in text]
            if lack:
                faults.append(f"{where}: {', '.join(lack)} 이 없습니다")
        for key in sorted(NO_COLOR):
            if re.search(r"\\u00[01]", json.dumps(t[key])):
                faults.append(f"{key}: 이 화면에서는 색이 다르게 나오므로 색 코드를 넣지 않습니다")
        lit = sum(any(c in x for c in "\x03\x06\x07") for x in told.values())
        if lit * 2 < len(told):
            faults.append(f"알리는 글 {len(told)}개 가운데 색으로 띄운 것이 {lit}개뿐입니다. 절반은 넘기세요")
        return faults

    def _check(self):
        """함께 쓸 수 없는 것을 맵을 만들기 전에 거른다."""
        self.set_strength(1.0)
        self.definitions()
        most = 0
        for w, s in ((w, self.stages[w["stage"]]) for w in self.waves):
            left = self.caps[w["stage"]]
            here = w["size"] * sum(s["horde"].values()) + sum(w["extra"].values())
            here += sum(n * waves.HANGAR.get(self.name(self.foes[k]["id"]), 0) for part, k_n in ((w["size"], s["horde"]), (1, w["extra"])) for k, n in ((k, part * n) for k, n in k_n.items()))      # 캐리어의 인터셉터도 센다
            most = max(most, (here + (here if left is None else left)) * len(self.lanes) + sum(w["once"].values()) * -(-len(self.seats) // s.get("once_per", 99)))
        if most > UNIT_LIMIT:
            raise RecipeError(f"줄마다 다 나오면 적이 한꺼번에 {most}마리까지 쌓입니다(한계 {UNIT_LIMIT}). stages 의 horde·size·next_when 이나 hordes 를 "
                              "줄이거나 waves 를 늘려 무리를 더 잘게 나누세요.")
        clash = set(self.more_places) & {k for k in self.more_places if re.fullmatch(r"(nest|end|view|lane)\w*|hunt", k)}
        if clash:
            raise RecipeError("이미 쓰는 로케이션 이름입니다: " + ", ".join(sorted(clash)))
        for name, points in self.design["land"].get("reveal", {}).items():
            if not isinstance(points, list) or not all(isinstance(p, list) and len(p) == 2 for p in points):
                raise RecipeError(f"land.reveal.{name}: 처음부터 밝힐 자리 [[x, y], ...] 를 적습니다.")

    # --- 닮음 ---

    def likeness(self, others=()):
        """예시나 앞서 만든 설계와 닮은 것. [(이름, 닮은 갈래들)]. 예시는 보고 배우는 것이지 기본값이 아니다."""
        def spots(d):
            w, h = d["land"]["size"]
            rows = [b["at"] for b in d["land"]["bases"]] + [p for g in d["land"]["gates"].values() for p in g]
            return [sorted((round(x / w, 2), round(y / h, 2)) for x, y in ((abs(fx * w - x), abs(fy * h - y)) for x, y in rows)) for fx in (0, 1) for fy in (0, 1)]

        def close(a, b):
            return len(a) == len(b) and all(abs(x - u) < .06 and abs(y - v) < .06 for (x, y), (u, v) in zip(a, b))
        out, mine = [], self.design
        paths = [os.path.join(EXAMPLES, n) for n in sorted(os.listdir(EXAMPLES)) if n.startswith("design-")] + [os.path.abspath(p) for p in others]
        for path in paths:
            d = load(path)
            if d["concept"] == mine["concept"]:
                continue                       # 그 설계 자신을 만드는 중이다
            same = []
            texts = {json.dumps(v, ensure_ascii=False) for v in d["text"].values() if v} | {json.dumps(s["say"], ensure_ascii=False) for s in d["stages"]}
            copied = [k for k, v in mine["text"].items() if k != "progress_every" and v and json.dumps(v, ensure_ascii=False) in texts]
            copied += ["say" for s in mine["stages"] if json.dumps(s["say"], ensure_ascii=False) in texts]
            if copied:
                same.append("글(" + ", ".join(sorted(set(copied))) + ")")
            if any(close(spots(mine)[0], s) for s in spots(d)):
                same.append("구도")
            if {f["unit"] for f in d["foes"].values()} == {f["unit"] for f in mine["foes"].values()}:
                same.append("적의 구성")
            if [(s["waves"], s["size"], s["horde"]) for s in d["stages"]] == [(s["waves"], s["size"], s["horde"]) for s in mine["stages"]]:
                same.append("단계")
            pairs = [(d["kit"][n], mine["kit"][n]) for n in set(d["kit"]) & set(mine["kit"]) if n in self.rules["fighters"]]
            if len(pairs) > 1 and sum(a == b for a, b in pairs) * 2 > len(pairs):
                same.append("유닛의 값")
            if any(a["buildings"] == b["buildings"] for a in d["sides"].values() for b in mine["sides"].values()):
                same.append("기지 배치")
            if same:
                out.append((os.path.basename(path), same))
        return out

    # --- 고르기 ---

    def find(self, word):
        """번호, 영문 이름, 한국어 이름(앞부분만 적어도 된다)으로 유닛을 찾는다."""
        key = str(word).strip().lower().replace(" ", "")
        names = self.roster["names"]
        rows = [(r, [str(r["id"]), r["label"], *names.get(str(r["id"]), ()), self.name(r["id"]), self.name(r["id"]).split(" ", 1)[-1]]) for r in self.roster["enemies"]]
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            hit = [r for r, names in rows if any(test(n.lower().replace(" ", "")) for n in names)]
            if hit:
                return hit[0]
        listed = {r["id"] for r, _n in rows}
        rest = [(int(i), [i, *names.get(i, ()), s["name"], s["name"].split(" ", 1)[-1]]) for i, s in self.stats.items() if int(i) not in listed]
        for test in (lambda n: n == key, lambda n: len(key) >= 2 and n.startswith(key)):
            hit = [i for i, called in rest if any(test(n.lower().replace(" ", "")) for n in called)]
            if hit:
                why = roster.cannot(self.name(hit[0]), "create")
                if why:
                    raise RecipeError(f"'{word}' 은 적으로 쓸 수 없습니다: {why}.")
                return roster.enemy(self, hit[0])
        raise RecipeError(f"'{word}' 을 모르겠습니다. --list-units 로 고를 수 있는 유닛을 보세요.")

    def name(self, number):
        return self.stats[str(number)]["name"]

    # --- 글 ---

    def say(self, text, **extra):
        """글의 자리표시를 채운다. 적은 foes 의 이름으로 부른다."""
        win, breach = self.design["win"], self.design["breach"]
        values = {**{n: f["label"] for n, f in self.foes.items()}, "hordes": self.hordes, "seats": self.land.seats, "waves": len(self.waves),
                  "minutes": win.get("minutes", ""), "lives": breach.get("lives", ""), "levels": max((u["levels"] for u in self.upgrades.values()), default=0), **extra}

        def fill(m):
            word = m[1]
            if word in values:
                return str(values[word])
            if word[:-1] in values and word[-1] in PARTICLES:
                base = str(values[word[:-1]])
                return base + particle(base, PARTICLES[word[-1]])
            raise RecipeError(f"모르는 자리표시입니다: ${{{word}}}. 쓸 수 있는 것: {', '.join(values)}")
        text = re.sub(r"\$\{([^}]+)\}", fill, text)
        if '"' in text:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + text[:30])
        return text

    def line(self, text, **extra):
        """트리거에 넣을 글. 줄바꿈과 색은 이스케이프로 적는다."""
        return re.sub(r"[\x02-\x07]", lambda m: f"\\x{ord(m[0]):02X}", self.say(text, **extra).replace("\n", "\\r\\n"))

    def names(self):
        """맵에 보이는 유닛 이름."""
        out = {k: self.say(v) for k, v in self.text["names"].items()}
        out.update({self.name(f["id"]): f["label"] for f in self.foes.values()})
        return out

    # --- 배치 ---

    def units(self):
        """미리 놓는 유닛: (번호, 가운데 픽셀 x, y, 주인, 남은 자원). 자리를 찾은 뒤에 부른다."""
        out, self.links, taken = [], [], set()

        def put(number, point, owner, amount=0):
            out.append((number, round(point[0] * 32), round(point[1] * 32), owner, amount))
        for seat in self.seats:
            mine = self.sites[seat]
            for name, x, y in mine["buildings"] + mine["troops"]:
                put(self.ids[name], (x, y), seat)
                if name in land.PARENT:          # 본체에 붙은 것으로 적어야 연구하고 뽑을 수 있다
                    home = next(i for i, u in enumerate(out) if u[0] == self.ids[land.PARENT[name]] and u[3] == seat and i not in taken)
                    taken.add(home)
                    self.links.append((home, len(out) - 1))
            for x, y in mine["mine"]:
                put(self.ids["Mineral Field (Type 1)"], (x, y), 12, self.side(seat)["mine"]["amount"])
            put(214, self.view(seat), seat)
        put(214, self.land.points()[len(self.land.points()) // 2], 8)
        for points in self.design["land"].get("reveal", {}).values():
            for x, y in points:
                for seat in self.seats:
                    put(self.ids["Map Revealer"], (x, y), seat)
        for name, x, y, owner in self.more_units:
            if name not in self.ids:
                raise RecipeError(f"더할 유닛의 이름을 모르겠습니다: {name}")
            put(self.ids[name], (x, y), owner)
        return out

    def view(self, seat):
        """처음에 화면이 보는 곳: 기지 바로 앞."""
        return self.land.at(seat, 0, max(a for _n, _s, a in self.side(seat)["buildings"]) + 1)

    def locations(self):
        """로케이션 이름 → 픽셀 상자. 더한 로케이션은 타일로 적는다."""
        ground, limit = self.land, (self.land.width, self.land.height)

        def box(*points):
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            return tuple(round(min(limit[i % 2], max(0, v)) * 32) for i, v in enumerate((min(xs), min(ys), max(xs), max(ys))))

        def around(p, r):
            return (p[0] - r, p[1] - r), (p[0] + r, p[1] + r)
        out = {"hunt": box((0, 0), (8, 8))}
        for g, points in enumerate(ground.gates.values()):
            for seat, p in enumerate(points, 1):
                out[f"nest{g}{seat}"] = box(*around(p, 4.4))
        for lane, p in enumerate(ground.spare, len(self.seats) + 1):
            out[f"end{lane}"] = box(*around(p, 5))
            out[f"lane{lane}"] = box(*around(p, 6), *[c for points in ground.gates.values() for c in around(points[lane - 1], 4)])
        for seat in self.seats:
            back = min(a for _n, _s, a in self.side(seat)["buildings"])
            end = ground.at(seat, -5, back - 2), ground.at(seat, 5, back + 5)
            out[f"end{seat}"] = box(*end)
            out[f"lane{seat}"] = box(*end, *ground.box_corners(seat, self.side(seat)["buildings"]), *[c for points in ground.gates.values() for c in around(points[seat - 1], 4)])
            out[f"view{seat}"] = box(*around(self.view(seat), 1))
        out.update({k: tuple(round(v * 32) for v in where) for k, where in self.more_places.items()})
        return out

    # --- 능력치 ---

    def guns(self, number):
        """유닛과 포탑, 담고 있는 탄이 쓰는 무기 번호."""
        s = self.stats[str(number)]
        parts = [number] + ([s["subunit1"]] if s["subunit1"] != 228 else [])
        return parts, {self.stats[str(i)][k] for i in [*parts, *self.ammo(number)] for k in ("ground_weapon", "air_weapon")} - {130}

    def ammo(self, number):
        """그 유닛이 담아 쏘는 탄(인터셉터, 스캐럽)의 번호."""
        name = self.name(number)
        return [self.ids[waves.facts().AMMO[name]]] if name in waves.HANGAR else []

    def definitions(self):
        """유닛 번호 → 능력치와 무기 값."""
        out, owner = {}, {}

        def put(who, number, row, weapons):
            """유닛(포탑)과 무기의 값은 맵 전체에서 종류마다 하나뿐이다. 둘이 함께 쓰면 나중 값만 남으므로 거절한다."""
            parts, guns = self.guns(number)
            for kind, i in [("유닛", i) for i in parts] + [("무기", g) for g in guns]:
                if owner.setdefault((kind, i), who) != who:
                    raise RecipeError(f"{owner[kind, i]} 와 {who} 가 같은 {kind}({i}번)을 써서 능력치를 따로 줄 수 없습니다. 둘 가운데 하나를 다른 유닛으로 바꾸세요.")
            for i in parts:
                out[i] = {"shields": 0, "minerals": 0, "seconds": 1, "armor": 0, **row, "weapons": dict.fromkeys(guns, weapons) if weapons else {}}
            for i in self.ammo(number):          # 탄은 게임의 값 그대로 두고 피해만 바꾼다
                s = self.stats[str(i)]
                out[i] = {"hp": s["hp"], "shields": s["shields"], "armor": s["armor"], "minerals": s["minerals"], "seconds": s["build_time"] / waves.FRAMES, "weapons": out[number]["weapons"]}
        for name, d in self.kit.items():
            put(f"kit.{name}", self.ids[name], d, (d["damage"], d["bonus"]) if "damage" in d else None)
            if "siege" in d:            # 시즈모드는 따로 된 유닛이라 같은 체력을 주고 포만 바꾼다
                put(f"kit.{name}.siege", 30, d, tuple(d["siege"]))
        for name, f in self.foes.items():
            put(f"foes.{name}({f['label']})", f["id"], {"hp": f["hp"], "armor": f["armor"]}, (f["damage"], 0))
        return out

    def opened(self, seat):
        """그 자리에 생산 버튼을 열 유닛과 건물."""
        s = self.side(seat)
        return set(s["trains"]) | set(s["builds"]) | self.shells(seat)

    def shells(self, seat):
        """그 자리의 탄. 만드는 것을 막아 두면 트리거로도 안 채워진다."""
        s = self.side(seat)
        return {self.name(i) for n in {*s["trains"], *s["start"]} for i in self.ammo(self.ids[n])}
