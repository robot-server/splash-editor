"""설계 파일을 읽고, 놀이가 성립하지 않는 설계를 이유와 함께 거절한다."""
import copy
import importlib.util
import json
import math
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
CLASSES = ("small", "mid", "big", "boss")       # 마법이 적을 가리는 갈래
SIZES = (64, 96, 128, 192, 256)                # 표준 맵 크기
SECONDS = re.compile(r"(\d+(?:\.\d+)?)\s*초")    # 글에 적힌 초
COOLDOWN = 209685            # weapons.dat 공격 간격 표의 EPD. 무기마다 한 바이트라 네 무기가 한 칸에 들어 있다
SLOW_KEYS = {"id", "name", "tip", "weight", "last", "times", "sign", "instead", "on", "off", "notice"}
# rules 에서 고르는 칸과 고를 수 있는 값. 첫 값은 안 적었을 때 들어가고, 그렇게 채운 칸은 만들 때 알려 준다
CHOICES = {"draw": ("rooms", "pens", "auto"), "keep": (False, True), "hand": (2, 1), "pick": ("random", "choose"),
           "lose": ("wipe", "core", "lives"), "end": ("rounds", "time"), "free_spell": (False, True)}
AMOUNTS = {"picks": 1, "per_kill": 1, "round_minerals": 0}
LEVELS = {"easy": (.7, 1), "normal": (.35, .95), "hard": (.1, .7), "brutal": (0, .4)}       # 난이도마다 생각하고 놀 때 이기는 비율
BEND = {"similar": "예시와 비슷하게", "sight": "처음부터 맵 전체가 보이게", "boss_kill": "보스도 자주 한 번에 없애게"}
EFFECTS = ("kill", "tick_kill", "hold", "send", "mend", "summon", "charm", "weaken", "guard", "mint")
LASTING = ("hold", "tick_kill", "summon", "guard")
SHOP = {"squad": "이번에 부대를 하나 더", "spell": "랜덤 마법 하나", "heal": "내 부대 체력 채우기", "life": "목숨 하나"}
SIGHTS = ("hall", "rooms", "camp", "towers", "gates")
CORE = 6                                       # 지킬 건물의 주인(컴퓨터)
COLORS = ("02", "03", "04", "06", "07")        # 게임 안 글에 쓰는 색: 기본, 노랑, 흰색, 빨강, 초록
LOBBY = ("title", "description", "forces", "briefing", "kills")     # 색이 다르게 나오거나 안 나오는 화면의 글
BEACON, PEN_BEACON = "Zerg Beacon", "Terran Beacon"
TOWER_AT = [("tower", 0, 2), ("Protoss Pylon", 5, 2), (1, 7, 2), (2, 1, 5)]     # 마법 건물 한 채(가로 10, 세로 7칸)의 배치
STEPS = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정할 것(차례대로):
  1. concept   플레이어가 처한 상황 한 문장과 고민 두세 가지
  2. map       크기, 타일셋, 바탕 지형, 지형을 그리는 파이썬 파일
  3. places    모이는 곳과 포탈, 랜덤 방과 우리, 진지, 적이 나오는 곳, 마법 건물
  4. foes      적의 종류와 수치          5. rounds  라운드마다 나오는 적(한 무리씩, 한꺼번에, 여러 곳에서)
  6. squads    우리에서 나오는 랜덤 부대   7. spells  마법과 수치
  8. rules     뽑는 법, 드는 마법, 지는 길, 끝나는 때, 상점, 값과 시간
  9. difficulty 난이도와 맞출 인원, 한 판의 분   10. texts   맵에 나오는 글 전부
고를 수 있는 폭과 꼭 지킬 조건은 NOTES.md 의 "새 맵을 설계하는 순서" 에, 칸마다 적는 법은 FORMAT.md 에 있습니다. examples/ 는 보고 배우는 것이지 고쳐 쓰는 틀이 아닙니다."""


class RecipeError(Exception):
    pass


def plain(text):
    """색 코드를 뺀 글. \\x02 35초 처럼 색 코드가 숫자에 붙어 있어도 숫자만 남는다."""
    return re.sub(r"\\+x[0-9a-fA-F]{2}|\\+n|[\x00-\x1f]", " ", text)


def once(pairs):
    """같은 칸을 두 번 적으면 JSON 은 말없이 마지막 값만 남긴다. 그런 설계는 거절한다."""
    names = [k for k, _v in pairs]
    twice = sorted({k for k in names if names.count(k) > 1})
    if twice:
        raise ValueError(f"한 묶음 안에 같은 칸을 두 번 적었습니다: {', '.join(twice)}. 하나만 남기세요")
    return dict(pairs)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=once)
    except (OSError, ValueError) as e:
        raise RecipeError(f"{path} 를 읽지 못했습니다: {e}") from None


KNOW, TEXTS = read_json(os.path.join(HERE, "data", "units.json")), read_json(os.path.join(HERE, "data", "texts.json"))


class Design:
    """설계 하나. 파일(또는 dict)과 설치본 유닛표를 받는다."""

    def __init__(self, source, stats, roles=None, extra=None, extra_triggers="", folder=None, options=None):
        self.data = d = read_json(source) if isinstance(source, str) else copy.deepcopy(source)
        self.folder = folder or (os.path.dirname(os.path.realpath(source)) if isinstance(source, str) else HERE)
        self.stats = stats
        self.ids = {s["name"]: int(i) for i, s in stats.items()}
        lack = [k for k in ("concept", "map", "seats", "places", "mage", "tower", "foes", "rounds", "squads", "spells", "rules", "units",
                            "difficulty", "texts") if k not in d]
        if lack:
            raise RecipeError("설계에 빠진 항목이 있습니다: " + ", ".join(lack) + "\n\n" + STEPS)
        self.map, self.places, self.mage, self.rules, self.texts = (d[k] for k in ("map", "places", "mage", "rules", "texts"))
        self.foes, self.rounds, self.squads, self.spells = d["foes"], d["rounds"], d["squads"], list(d["spells"])
        self.width, self.height, self.seats = self.map["width"], self.map["height"], range(1, d["seats"] + 1)
        self.unit_stats, self.difficulty, self.bend = d["units"], d["difficulty"], d.get("bend", {})
        self.filled = [f"rules.{k}={v}" for k, v in [*((k, v[0]) for k, v in CHOICES.items()), *AMOUNTS.items()] if k not in self.rules]
        self.rules = {**{k: v[0] for k, v in CHOICES.items()}, **AMOUNTS, **self.rules}
        self._check_choices()
        self.tower = KNOW["towers"].get(d["tower"])
        if not self.tower:
            raise RecipeError(f"tower 는 {', '.join(KNOW['towers'])} 가운데 하나입니다.")
        self.extra = {"locations": {}, "units": [], **(extra or {})}
        self.extra_triggers = extra_triggers
        self.slow = self._take_options({**d.get("options", {}), **(options or {})})
        for role, word in (roles or {}).items():
            self.swap_unit(role, word)
        names = [f"pick{n}" for n in range(1, len(self.spells) + 1)] if self.choose else ("buy", "cast", "swap") if self.rules["hand"] == 2 else ("buy",)
        self.buttons = dict(zip(names, self.tower["buttons"]))
        rooms = [{"pens": [{"name": "", "squads": list(self.squads)}]}] if self.auto else self.places.get("rooms", [])
        self.pens = [(r, k, pen) for r, room in enumerate(rooms, 1) for k, pen in enumerate(room["pens"], 1)]
        self.plan = [self.waves(row) for row in self.rounds]
        self._check()

    # --- 규칙에서 고른 것 ---

    def _check_choices(self):
        """뒤의 검사가 이 값들을 보고 갈리므로 가장 먼저 본다."""
        r, bad = self.rules, []
        for key, some in CHOICES.items():
            if not any(r[key] is v or r[key] == v and type(r[key]) is type(v) for v in some):
                bad.append(f"rules.{key} 는 {', '.join(map(str, some))} 가운데 하나입니다: {r[key]}")
        for key in set(self.bend) - set(BEND):
            bad.append(f"bend.{key} 는 없습니다. 풀 수 있는 것: {', '.join(f'{k}({v})' for k, v in BEND.items())}. 끝까지 갈 수 있는지 보는 검사는 못 풉니다")
        need = ["start_minerals", "warn", "wave_gap", "rest", "press_time"] + ([] if r["pick"] == "choose" else ["price"]) + ([] if r["draw"] == "auto" else ["draw_time"])
        if [k for k in need if k not in r]:
            bad.append(f"rules 에 {', '.join(k for k in need if k not in r)} 를 적으세요. 칸의 뜻은 FORMAT.md 에 있습니다")
        d = self.difficulty
        if d.get("level") not in LEVELS or d.get("players") not in self.seats or not (isinstance(d.get("minutes"), list) and len(d["minutes"]) == 2):
            bad.append(f"difficulty 에 level({', '.join(LEVELS)}), players(맞출 인원, 1~{len(self.seats)}), minutes([짧으면, 길면] 분)를 적으세요")
        if r["lose"] == "core" and not {"unit", "name", "hp"} <= set(r.get("core", {})):
            bad.append("rules.lose 가 core 면 rules.core 에 unit, name, hp 를, places.core 에 자리를 적으세요")
        if r["lose"] == "core" and len(self.seats) > 5:
            bad.append("지킬 건물은 6번 자리의 컴퓨터가 가집니다. rules.lose 가 core 면 seats 는 5까지입니다")
        if r["lose"] == "lives" and not (isinstance(r.get("lives"), int) and 1 <= r["lives"] <= 30):
            bad.append("rules.lose 가 lives 면 rules.lives(1~30)와 places.goal(적이 닿으면 목숨이 깎이는 상자)을 적으세요")
        if r["end"] == "time" and not (isinstance(r.get("minutes"), (int, float)) and r["minutes"] >= 2 and 1 <= r.get("loop", 0) <= len(self.rounds)):
            bad.append("rules.end 가 time 이면 rules.minutes(버틸 실제 분)와 rules.loop(마지막 라운드 다음에 돌아갈 라운드 번호)를 적으세요")
        if r["pick"] == "choose" and r["free_spell"] or r["hand"] == 1 and r["free_spell"]:
            bad.append("free_spell 은 마법을 모아 두는 맵(hand 2, pick random)에서만 됩니다. 대신 round_minerals 를 올리세요")
        if r.get("shop") and r["draw"] == "auto":
            bad.append("rules.draw 가 auto 면 마법사가 진지에서 바로 시작해 상점에 들를 수 없습니다. draw 를 pens 나 rooms 로 하거나 shop 을 빼세요")
        if bad:
            raise RecipeError("설계를 고쳐야 합니다.\n[규칙]\n" + "\n".join("  - " + b for b in bad))

    @property
    def auto(self):
        return self.rules["draw"] == "auto"

    @property
    def choose(self):
        return self.rules["pick"] == "choose"

    @property
    def home(self):
        """라운드마다 마법사가 나오는 로케이션."""
        return "camp" if self.auto else "hall"

    @property
    def aim(self):
        """적이 가는 로케이션."""
        return "goal" if self.rules["lose"] == "lives" else "camp"

    @property
    def flags(self):
        """글 칸이 필요한지 가르는 낱말."""
        r = self.rules
        return {r["draw"], r["pick"], *(["helpers"] if self.helpers() else []), f"hand{1 if self.choose else r['hand']}", r["lose"], r["end"], *(["shop"] if r.get("shop") else []),
                *(["boss"] if any(self.foes[f].get("class") == "boss" for row in self.rounds for f in self.roster(row) if f in self.foes) else [])}

    def waves(self, row):
        """라운드 한 줄 → 차례대로 나오는 무리. after 는 앞 무리가 나온 뒤 몇 초인지고 0 이면 함께 나온다. gate 0 은 랜덤이다."""
        gap = self.rules.get("wave_gap", 10)
        if isinstance(row.get("waves"), list):
            return [{"foes": {f: n for f, n in w["foes"].items() if n}, "gate": w.get("gate", 0), "after": w.get("after", gap)} for w in row["waves"]]
        out = [{"foes": {f: n for f, n in row.get("foes", {}).items() if n}, "gate": row.get("gate", 0), "after": gap} for _ in range(row.get("waves", 1))]
        if row.get("boss"):
            out[row.get("boss_wave", 1) - 1]["foes"][row["boss"]] = row.get("bosses", 1)
        return out

    def roster(self, row):
        """그 라운드에 나오는 적 전부 {적 id: 수}."""
        out = {}
        for w in self.waves(row):
            for f, n in w["foes"].items():
                out[f] = out.get(f, 0) + n
        return out

    def cost(self, button):
        """마법 버튼 하나의 값(미네랄)."""
        return self.spells[int(button[4:]) - 1]["price"] if self.choose else self.rules["price"] if button == "buy" else 0

    def picks(self, row):
        return row.get("picks", self.rules["picks"])

    def amount(self, n, heads):
        """그 인원일 때 나오는 수. rules.headcount 를 켰을 때만 인원에 따라 달라진다."""
        h = self.rules.get("headcount")
        return max(1, round(n * max(.2, 1 + h["foes"] * (heads - h["base"])))) if h else n

    # --- 선택 항목 ---

    def _take_options(self, options):
        """켠 선택 항목을 마법 목록에 넣는다. 적지 않으면 아무것도 달라지지 않는다."""
        if any("slow" in s for s in self.spells):
            raise RecipeError("spells 에는 slow 를 적을 수 없습니다. 적의 공격을 느리게 하는 마법은 EUD 를 쓰므로 options.eud_slow 에 적으세요.")
        strange = set(options) - {"eud_slow"}
        if strange:
            raise RecipeError(f"options 에 모르는 항목이 있습니다: {', '.join(sorted(strange))}. 있는 것: eud_slow")
        if "eud_slow" not in options:
            return None
        if self.choose or self.rules["hand"] != 2:
            raise RecipeError("options.eud_slow 는 랜덤 마법을 모아 두는 맵(rules.hand 2, pick random)에서만 됩니다.")
        o, bad = options["eud_slow"], []
        if not isinstance(o, dict):
            raise RecipeError("options.eud_slow 는 { } 로 적습니다. 끄려면 칸을 통째로 지우세요.")
        lack = [k for k in ("id", "name", "tip", "last", "times", "sign", "on", "off", "notice") if k not in o]
        if lack:
            bad.append(f"빠진 칸이 있습니다: {', '.join(lack)}")
        if set(o) - SLOW_KEYS:
            bad.append(f"모르는 칸이 있습니다: {', '.join(sorted(set(o) - SLOW_KEYS))}")
        for key, low, high in (("last", 3, 30), ("times", 1.2, 4), ("weight", 1, 64)):
            v = o.get(key, low)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high or key == "weight" and v != int(v):
                bad.append(f"{key} 는 {low}~{high} 사이의 수입니다: {v}")
        for key in ("id", "name", "tip", "sign", "on", "off", "notice"):
            if key in o and not (isinstance(o[key], str) and o[key].strip()):
                bad.append(f"{key} 가 비었거나 글이 아닙니다")
        if "sign" in o and (o["sign"] not in self.ids or not self.stats[str(self.ids[o["sign"]])]["flyer"]):
            bad.append(f"sign 은 하늘을 나는 유닛이어야 합니다: {o['sign']}")
        if "EUD" not in str(o.get("notice", "EUD")):
            bad.append("notice 에 EUD 를 쓰는 맵이라고 적으세요. 방 설명 끝에 붙습니다")
        for key in ("tip", "on", "off"):
            if SECONDS.search(plain(str(o.get(key, "")))):
                bad.append(f"{key} 에 초를 숫자로 적지 말고 {{last}}초 로 적으세요. last 를 고칠 때 어긋납니다")
        ids = [s["id"] for s in self.spells]
        if "instead" in o and o["instead"] not in ids:
            bad.append(f"instead 는 spells 에 있는 마법 id 입니다: {o['instead']}. 있는 것: {', '.join(ids)}")
        if bad:
            raise RecipeError("options.eud_slow 를 고쳐야 합니다.\n" + "\n".join("  - " + b for b in bad))
        # 효과는 맵 전체에 걸리므로 size 는 마법 표시를 세우고 치우는 자리로만 쓴다
        spell = {**{k: o[k] for k in ("id", "name", "tip", "last", "sign")}, "weight": o.get("weight", 1), "size": [4, 4], "slow": o["times"],
                 "on": o["on"], "off": o["off"], "notice": o["notice"]}
        if "instead" in o:
            self.spells[ids.index(o["instead"])] = spell
        else:
            self.spells.append(spell)
        return spell

    def ground_gun(self, unit):
        """땅을 때리는 무기 번호. 포탑이 따로 있으면 포탑 것이다. 없으면 None."""
        return next((self.stats[str(i)]["ground_weapon"] for i in self.parts(unit) if self.stats[str(i)]["ground_weapon"] != 130), None)

    def air_gun(self, unit):
        """하늘을 때리는 무기 번호. 없으면 None."""
        return next((self.stats[str(i)]["air_weapon"] for i in self.parts(unit) if self.stats[str(i)]["air_weapon"] != 130), None)

    def helpers(self):
        """우리 편으로 나오지만 땅에 있는 적을 못 때리는 유닛(메딕). 마법사는 따로 다룬다."""
        return [u for u in self.fighters() if u in self.ids and self.ground_gun(u) is None]

    def shooters(self):
        """우리 편이 가질 수 있는 유닛 가운데 때릴 수 있는 것. 소환한 것과 데려온 적도 친다."""
        units = [*self.fighters(), self.mage["unit"], *(u for u, _x, _y, owner in self.extra["units"] if owner in self.seats and u in self.ids)]
        units += [u.replace("Tank Mode", "Siege Mode") for u in units if "Tank Mode" in u]
        return [u for u in dict.fromkeys(units) if self.ground_gun(u) is not None]

    def slow_guns(self):
        """느리게 할 무기 번호 → (원래 공격 간격, 느려진 간격). 단위는 프레임이다."""
        out = {}
        for r in self.foes.values() if self.slow else ():
            for i in self.parts(r["unit"]):
                s = self.stats[str(i)]
                if s["ground_weapon"] != 130:
                    out[s["ground_weapon"]] = (s["ground_cooldown"], round(s["ground_cooldown"] * self.slow["slow"]))
        return out

    def _check_slow(self):
        """공격 간격 표는 무기마다 하나라 같은 무기를 쓰는 우리 편도 함께 느려진다. 그런 설계는 거절한다."""
        guns = self.slow_guns()
        for f, r in self.foes.items():
            now, late = guns.get(self.ground_gun(r["unit"]), (0, 0))
            if not 5 <= now < late <= 250:
                self._bad(f"options.eud_slow.times: foes.{f} 의 공격 간격이 {now} 에서 {late} 프레임이 됩니다. 게임은 5~250 만 받으니 times 를 고치거나 유닛을 바꾸세요.")
        ours = [(u, f"squads.{i}.units") for i, s in self.squads.items() for u in s["units"]] \
            + [(s["summon"]["unit"], f"spells.{s['id']}.summon.unit") for s in self.spells if "summon" in s] + [(self.mage["unit"], "mage.unit")]             + [(u, "--extra-objects") for u, _x, _y, owner in self.extra["units"] if owner in self.seats and u in self.ids]
        # 시즈를 하거나 마인을 깔면 다른 무기를 쓴다
        ours += [(u.replace("Tank Mode", "Siege Mode"), w) for u, w in ours if "Tank Mode" in u] + [(self.stats["13"]["name"], w) for u, w in ours if "Vulture" in u]
        for unit, where in ours:
            same = [r["unit"] for r in self.foes.values() if self.guns(unit) & self.guns(r["unit"]) & set(guns)]
            if same:
                self._bad(f"options.eud_slow: {where} 의 {unit} 은 적 {same[0]} 와(과) 무기가 같아서 함께 느려집니다. 한쪽 유닛을 바꾸세요.")
        for s in self.spells:
            if s.get("charm"):
                self._bad(f"options.eud_slow: 마법 {s['id']} 로 데려온 적도 같은 무기를 써서 함께 느려집니다. instead 에 {s['id']} 를 적어 바꿔 넣거나 그 마법을 빼세요.")

    def description(self):
        """방 설명. EUD 를 쓰면 그렇다고 끝에 적는다."""
        return self.fill(self.texts["description"]) + (" " + self.fill(self.slow["notice"]) if self.slow else "")

    # --- 유닛 바꾸기 ---

    def roles(self):
        """바꿀 수 있는 역할 → (적는 곳, 갈래)."""
        out = {"mage": (self.mage, "mage")}
        out |= {f: (row, "foe") for f, row in self.foes.items()}
        out |= {s["id"]: (s["summon"], "ours") for s in self.spells if "summon" in s}
        return out

    def swap_unit(self, role, word):
        """영문 이름, 한국어 이름, 그 앞부분으로 역할의 유닛을 바꾼다. 이름은 새 유닛 것으로 바뀐다."""
        if role not in self.roles():
            raise RecipeError(f"'{role}' 역할은 없습니다. 바꿀 수 있는 역할: {', '.join(self.roles())}")
        key = word.lower().replace(" ", "")
        names = [u for u in self.ids if key in (u.lower().replace(" ", ""), u.split(" ", 1)[-1].lower().replace(" ", ""),
                                                KNOW["labels"].get(u, "").replace(" ", ""))]
        names = names or [u for u, label in KNOW["labels"].items() if len(key) >= 2 and label.replace(" ", "").startswith(key)]
        if not names:
            raise RecipeError(f"모르는 유닛입니다: {word}")
        row, _kind = self.roles()[role]
        row["unit"] = names[0]
        if "name" in row and names[0] in KNOW["labels"]:
            row["name"] = KNOW["labels"][names[0]]

    # --- 검사: 맞지 않으면 까닭과 고칠 방향을 알려 준다 ---

    def _bad(self, why):
        self.wrong.append(why)

    def _check(self):
        """네 갈래를 모두 보고 어긋난 것을 한꺼번에 알려 준다. 하나가 다른 것을 가리지 않게 한다."""
        said = []
        for title, look in (("목록", self._check_lists), ("유닛", self._check_units), ("글", self._check_texts), ("자리", self._check_places)):
            self.wrong = []
            try:
                look()
            except RecipeError as e:
                self._bad(str(e))
            except (KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
                if not self.wrong and not said:         # 앞에서 잡은 잘못 때문에 멈춘 것이면 그것부터 고치면 된다
                    self._bad(f"빠졌거나 꼴이 다른 칸이 있습니다: {type(e).__name__} {e}. FORMAT.md 의 표와 견주어 보세요.")
            if self.wrong:
                said.append(f"[{title}]\n" + "\n".join("  - " + w for w in dict.fromkeys(self.wrong)))
        if said:
            raise RecipeError("설계를 고쳐야 합니다.\n" + "\n".join(said))

    def _check_lists(self):
        n, r = len(self.seats), self.rules
        if self.width not in SIZES or self.height not in SIZES:
            self._bad(f"map 의 크기 {self.width}×{self.height} 는 표준이 아닙니다. 가로와 세로는 {', '.join(map(str, SIZES))} 가운데서 고르세요. "
                      "다른 크기는 여는 판본과 에디터가 갈립니다.")
        if not 1 <= n <= 6:
            self._bad("seats 는 1~6 입니다. 7번과 8번 자리는 컴퓨터가 씁니다.")
        clock = r.get("draw_time", 0)
        if not self.auto and (not isinstance(clock, int) or clock % 10 or not 20 <= clock <= 120):
            self._bad(f"rules.draw_time 이 {clock} 입니다. 화면 시계에 보이는 숫자이니 20~120 사이의 10의 배수로 적으세요. 1 이 실제 0.67초라 60 이면 40초쯤입니다.")
        if len(self.rounds) < 3:
            self._bad(f"라운드가 {len(self.rounds)}개뿐입니다. 부대를 뽑고 막는 일이 되풀이되려면 3개는 있어야 합니다.")
        gates = len(self.places.get("gates", []))
        for i, (row, waves) in enumerate(zip(self.rounds, self.plan), 1):
            wrong = [f for w in waves for f in w["foes"] if f not in self.foes]
            if wrong:
                self._bad(f"rounds {i}번째 줄에 foes 에 없는 적이 있습니다: {', '.join(wrong)}")
            if not waves or not all(w["foes"] for w in waves):
                self._bad(f"rounds {i}번째 줄에 적이 없는 무리가 있습니다. 그대로면 아무 일도 없이 지나갑니다.")
            if any(not isinstance(w["gate"], int) or not 0 <= w["gate"] <= gates for w in waves):
                self._bad(f"rounds {i}번째 줄의 gate 는 1~{gates} 이고, 안 적으면 랜덤입니다. 두 곳에서 함께 오게 하려면 waves 를 목록으로 적고 after 를 0 으로 두세요.")
            if any(not 0 <= w["after"] <= 60 for w in waves):
                self._bad(f"rounds {i}번째 줄의 after 는 0~60초입니다.")
            if not 0 <= self.picks(row) <= 5 or not self.picks(row) and not r["keep"]:
                self._bad(f"rounds {i}번째 줄의 picks 는 1~5 입니다. 부대를 남기는 맵(rules.keep)에서만 0 으로 쉬어 갈 수 있습니다.")
        if self.rounds and not self.picks(self.rounds[0]):
            self._bad("첫 라운드에는 부대를 뽑아야 합니다(picks 1 이상).")
        for f, row in self.foes.items():
            if row.get("class") not in CLASSES:
                self._bad(f"적 {f} 의 class 는 {', '.join(CLASSES)} 가운데 하나입니다.")
        if len(self.squads) < 2:
            self._bad("부대가 둘은 있어야 무엇이 나올지 두근거립니다.")
        if not self.auto:
            rooms = self.places.get("rooms", [])
            if r["draw"] == "rooms" and len(rooms) < 2:
                self._bad("rules.draw 가 rooms 면 랜덤 방이 둘은 있어야 합니다. 방 없이 우리만 고르게 하려면 draw 를 pens 로, 바로 나오게 하려면 auto 로 하세요.")
            if r["draw"] == "pens" and len(rooms) != 1:
                self._bad("rules.draw 가 pens 면 places.rooms 에 묶음 하나만 두고 그 pens 를 모이는 곳(hall)에서 걸어갈 자리에 놓으세요.")
            for _r, _k, pen in self.pens:
                wrong = [s for s in pen["squads"] if s not in self.squads]
                if wrong or not pen["squads"]:
                    self._bad(f"우리 '{pen['name']}' 에는 squads 에 있는 부대를 적어야 합니다. {', '.join(wrong)}")
            unused = set(self.squads) - {s for _r, _k, pen in self.pens for s in pen["squads"]}
            if unused:
                self._bad(f"어느 우리에서도 나오지 않는 부대입니다: {', '.join(sorted(unused))}")
            if len(self.pens) < 2 and all(len(pen["squads"]) < 2 for _r, _k, pen in self.pens):
                self._bad("고를 것도 랜덤도 없습니다. 우리를 둘 넘게 두거나 한 우리에 부대를 둘 넘게 넣으세요.")
        plain_spells = [s for s in self.spells if s is not self.slow]
        if not plain_spells:
            self._bad("spells 에 마법이 하나는 있어야 합니다.")
        if self.choose:
            most = len(self.tower["buttons"])
            if not 1 <= len(self.spells) <= most or any(not isinstance(s.get("price"), int) for s in self.spells):
                self._bad(f"rules.pick 이 choose 면 마법은 버튼 수만큼({most}개까지)이고 마법마다 price 를 적습니다.")
        ids, whole = [s["id"] for s in self.spells], sum(s.get("weight", 1) for s in self.spells)
        for s in self.spells:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", s["id"]) or ids.count(s["id"]) > 1:
                self._bad(f"마법 id 는 겹치지 않는 영문 소문자로 적습니다: {s['id']}")
            if s is not self.slow and not any(s.get(a) for a in EFFECTS):
                self._bad(f"마법 {s['id']} 에 효과가 없습니다. {', '.join(EFFECTS)} 가운데 하나는 있어야 합니다.")
            if any(s.get(a) for a in LASTING) and s.get("last", 0) < 2:
                self._bad(f"마법 {s['id']} 는 이어지는 효과라 last 가 2초 이상이어야 합니다.")
            for a in ("kill", "tick_kill", "charm", "weaken"):
                if set(s.get(a, {})) - set(CLASSES if a in ("kill", "weaken") else CLASSES[:3]):
                    self._bad(f"마법 {s['id']} 의 {a} 에 쓸 수 없는 갈래가 있습니다. 보스는 kill 과 weaken 에만 적을 수 있습니다.")
            if s.get("kill", {}).get("boss") and (self.choose or s.get("weight", 1) * 10 > whole) and "boss_kill" not in self.bend:
                self._bad(f"마법 {s['id']} 가 보스를 한 번에 없애면서 자주 나옵니다. 열 번에 한 번보다 드물게 weight 를 낮추세요. 사용자가 바라면 bend.boss_kill 에 까닭을 적으세요.")
        for n, item in enumerate(r.get("shop", []), 1):
            if item.get("gives") not in SHOP or not isinstance(item.get("price"), int) or not item.get("name") or item.get("show") not in self.ids:
                self._bad(f"rules.shop {n}번째에 gives({', '.join(SHOP)}), price, name, show(견본 유닛)를 적으세요.")
            if item.get("gives") == "life" and r["lose"] != "lives" or item.get("gives") == "heal" and not r["keep"] or item.get("gives") == "spell" and (self.choose or r["hand"] == 1):
                self._bad(f"rules.shop {n}번째 {item['gives']} 는 이 맵에서 쓸모가 없습니다(life 는 lose lives, heal 은 keep, spell 은 hand 2 에서만).")
        if len(r.get("shop", [])) != len(self.places.get("shop", [])):
            self._bad("places.shop 에 rules.shop 과 같은 수의 자리 [x, y] 를 적으세요.")
        h = r.get("headcount")
        if h is not None and (not isinstance(h, dict) or set(h) != {"base", "foes"}):
            self._bad("rules.headcount 는 {\"base\": 기준 인원, \"foes\": 한 명마다 더할 비율} 입니다. 사용자가 인원 보정을 바랄 때만 적으세요.")

    def notes(self):
        """거절하지 않고 알려 주기만 하는 것. 컨셉에 맞아 일부러 그랬으면 그대로 두면 된다."""
        out, r = [], self.rules
        if self.filled:
            out.append("안 적어서 채운 칸: " + ", ".join(self.filled) + ". 컨셉에 맞는지 보세요.")
        plain_units = [u for u in self.fighters() if u not in self.numbers()]
        if plain_units:
            out.append(f"능력치를 안 적어 스타 기본값인 유닛 {len(plain_units)}가지: " + ", ".join(KNOW["labels"].get(u, u) for u in plain_units))
        rows = [tuple(sorted(self.roster(row))) for row in self.rounds]
        if len(set(rows)) * 2 < len(rows):
            out.append("같은 적 조합이 되풀이되는 라운드가 절반을 넘습니다. 일부러가 아니면 무리의 차례, 나오는 곳, 보스로 갈라 보세요.")
        if len(self.squads) < 9 or len({next(a for a in (*EFFECTS, "slow") if s.get(a)) for s in self.spells}) < 3:
            out.append(f"부대 {len(self.squads)}가지, 마법 {len(self.spells)}가지입니다. 뽑는 맛으로 가는 맵이면 늘리고, 단출한 맵이면 그대로 두세요.")
        if r["lose"] == "wipe" and self.ground_gun(self.mage["unit"]) is not None:
            out.append(f"마법사 {self.mage['name']} 이 공격을 할 수 있습니다. 전멸해야 지는 맵에서 혼자 숨으면 라운드가 안 끝날 수 있으니, 공격 못 하는 유닛으로 하거나 core, lives 로 지게 하세요.")
        if r.get("headcount"):
            out.append("rules.headcount 를 켰습니다. 인원에 따라 적의 수가 달라집니다.")
        return out

    def fighters(self):
        """싸우는 유닛 이름. 능력치를 정해야 하는 것들이다."""
        out = [r["unit"] for r in self.foes.values()] + [s["summon"]["unit"] for s in self.spells if "summon" in s]
        return list(dict.fromkeys(out + [u for s in self.squads.values() for u in s["units"]]))

    def parts(self, unit):
        """몸통과 포탑의 유닛 번호."""
        n = self.ids[unit]
        sub = self.stats[str(n)]["subunit1"]
        return [n] + ([sub] if sub != 228 else [])

    def guns(self, unit):
        return {self.stats[str(i)][k] for i in self.parts(unit) for k in ("ground_weapon", "air_weapon")} - {130}

    def _check_units(self):
        only, blocked = {}, {}
        for b in KNOW["blocked"]:
            for name in b["names"]:
                blocked[name] = (b.get("roles", ["foe", "ours", "mage"]), b["why"])
        kinds = [(r["unit"], "foe", f"foes.{f}.unit") for f, r in self.foes.items()] \
            + [(u, "ours", f"squads.{i}.units") for i, s in self.squads.items() for u in s["units"]] \
            + [(s["summon"]["unit"], "ours", f"spells.{s['id']}.summon.unit") for s in self.spells if "summon" in s]
        for unit, kind, where in kinds + [(self.mage["unit"], "mage", "mage.unit")]:
            if unit not in self.ids:
                self._bad(f"{where}: 모르는 유닛입니다: {unit}. FORMAT.md 의 유닛 표에서 고르세요.")
                continue
            if unit in blocked and kind in blocked[unit][0]:
                self._bad(f"{where} 에 {unit} 을 쓸 수 없습니다. {blocked[unit][1]}.")
            if self.stats[str(self.ids[unit])]["flyer"] and kind != "foe":
                self._bad(f"{where} 에 {unit} 을 쓸 수 없습니다. 우리 편이 하늘을 날면 땅만 때리는 적이 못 잡아 라운드가 끝나지 않습니다.")
            if unit not in KNOW["speeds"]:
                self._bad(f"{where}: {unit} 의 속도를 data/units.json 의 speeds 에 적어야 모의를 돌릴 수 있습니다.")
            if kind == "foe" and self.ground_gun(unit) is None:
                self._bad(f"{where}: {unit} 은 공격을 못 해서 라운드가 끝나지 않습니다.")
        # 트리거가 종류로 가리키는 유닛은 다른 곳에 쓰지 않는다
        for unit, why in [(self.mage["unit"], "마법사")] + [(s["summon"]["unit"], "소환 " + s["id"]) for s in self.spells if "summon" in s] \
                + [(b[0], "마법 버튼") for b in self.buttons.values()] + [(x.get("show"), "상점 견본") for x in self.rules.get("shop", [])] + [(s["sign"], "마법 표시 " + s["id"]) for s in self.spells if "sign" in s]:
            if unit in only:
                self._bad(f"{unit} 을 {only[unit]} 와(과) {why} 가 함께 쓰고 있습니다. 한쪽을 바꾸세요.")
            only[unit] = why
        for unit, _kind, where in kinds:
            if unit in only and not where.startswith("spells."):
                self._bad(f"{unit} 은 {only[unit]} 로 쓰는 유닛이라 {where} 에 넣으면 트리거가 헷갈립니다. 다른 유닛으로 바꾸세요.")
        self._check_air()
        core = self.rules["core"]["unit"] if self.rules["lose"] == "core" else None
        if core and (core not in self.ids or self.stats[str(self.ids[core])]["staredit_group"] & 8 or core in only or core == self.tower["unit"]):
            self._bad(f"rules.core.unit 은 다른 데 안 쓰는 건물이어야 합니다: {core}")
        units = [r["unit"] for r in self.foes.values()]
        both = set(units) & {u for s in self.squads.values() for u in s["units"]}
        if both:
            self._bad(f"{', '.join(sorted(both))} 이 적과 부대에 함께 나옵니다. 이름과 수치가 하나뿐이라 구분할 수 없으니 한쪽을 바꾸세요.")
        if len(set(units)) != len(units):
            self._bad("같은 유닛을 두 적에 쓰고 있습니다. 유닛 능력치는 종류마다 하나라 수치를 따로 정할 수 없습니다.")
        strange = [u for u in self.unit_stats if u not in self.ids and not u.startswith("_")]
        if strange:
            self._bad(f"units 에 모르는 유닛이 있습니다: {', '.join(strange)}")
        idle = [u for u in self.unit_stats if u in self.ids and not u.startswith("_") and u not in self.fighters() and u != self.mage["unit"]]
        if idle:
            self._bad(f"units 에 능력치를 적었지만 맵에 나오지 않는 유닛입니다: {', '.join(idle)}. 지우거나 부대에 넣으세요.")
        if self.slow:
            self._check_slow()
        damage = {}
        numbers = self.numbers()
        for unit in dict.fromkeys([*self.fighters(), self.mage["unit"]]):       # 수치를 안 적은 유닛은 게임 기본값으로 견준다
            row = numbers.get(unit, {})
            for gun in self.guns(unit):
                if damage.setdefault(gun, (unit, row.get("damage")))[1] != row.get("damage"):
                    self._bad(f"{damage[gun][0]} 와(과) {unit} 는 무기가 같아서 한 값만 맵에 남습니다. 둘의 damage 를 같게 하거나 유닛을 바꾸세요.")

    def numbers(self):
        """유닛 이름 → 설계가 정한 능력치. 적지 않은 유닛은 게임 기본값이다."""
        out = {u: dict(r) for u, r in self.unit_stats.items() if not u.startswith("_")}
        for r in [self.mage, *([self.rules["core"]] if self.rules["lose"] == "core" else []), *self.foes.values(), *(s["summon"] for s in self.spells if "summon" in s)]:
            row = {k: r[k] for k in ("hp", "shields", "armor", "damage") if k in r}
            if row and out.setdefault(r["unit"], row) != row:
                raise RecipeError(f"{r['unit']} 의 능력치를 두 곳에서 다르게 적었습니다(foes, units, mage, spells.summon 을 보세요). 맵에는 종류마다 한 값만 들어가니 같게 하거나 유닛을 바꾸세요.")
        return out

    # --- 글 ---

    def values(self):
        r = self.rules
        out = {"rounds": len(self.rounds), "seats": len(self.seats), "mage": self.mage["name"], "per_kill": r["per_kill"],
               **{k: r[k] for k in ("price", "draw_time", "lives", "minutes") if k in r}, **{k + "_key": b[1] for k, b in self.buttons.items()}}
        if self.choose:
            out["spells"] = ", ".join(f"{s['name']} {b[1]} {s['price']}원" for s, b in zip(self.spells, self.buttons.values()))
        if r["lose"] == "core":
            out["core"] = r["core"]["name"]
        return out

    def _check_air(self):
        """하늘을 나는 적이 나오는 라운드에는 어느 우리를 골라도 하늘을 때리는 부대가 절반 넘게 나와야 한다."""
        fly = {f for f, r in self.foes.items() if r["unit"] in self.ids and self.stats[str(self.ids[r["unit"]])]["flyer"]}
        if not any(fly & set(self.roster(row)) for row in self.rounds):
            return
        up = lambda s: any(self.air_gun(u) is not None for u in self.squads[s]["units"])
        for _r, _k, pen in self.pens:
            some = [(self.squads[s].get("weight", 1), up(s)) for s in pen["squads"]]
            if sum(w for w, yes in some if yes) * 2 < sum(w for w, _yes in some):
                self._bad(f"하늘을 나는 적({', '.join(sorted(fly))})이 나오는데 우리 '{pen['name'] or '랜덤 부대'}' 에서는 하늘을 때리는 부대가 절반이 안 나옵니다. "
                          "마린, 고스트, 골리앗, 히드라, 드라군, 아칸이 든 부대를 넣으세요.")

    def fill(self, text, **extra):
        values = {**self.values(), **extra}

        def one(m):
            if m[1] not in values:
                raise RecipeError(f"모르는 자리표시입니다: {{{m[1]}}} (쓸 수 있는 것: {', '.join(values)})")
            return str(values[m[1]])
        out = re.sub(r"\{(\w+)\}", one, text)
        if '"' in out:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + out[:30])
        return out

    def tip(self, spell):
        """마법 설명 한 줄. 이어지는 시간은 화면 시계가 없으니 실제 초로 적는다."""
        return self.fill(spell["tip"], last=spell.get("last", 0), delay=spell.get("delay", 0), count=spell.get("summon", {}).get("count", 0),
                         **({"times": f"{spell['slow']:g}"} if "slow" in spell else {}))

    def slow_says(self, key):
        """느려질 때(on)와 풀릴 때(off) 모두에게 나오는 글."""
        return self.fill(self.slow[key], last=self.slow["last"], times=f"{self.slow['slow']:g}")

    def _check_texts(self):
        for key, rule in TEXTS.items():
            if key.startswith("_"):
                continue
            if not self.flags & set(rule.get("if", self.flags)):
                continue
            text = self.texts.get(key, "")
            if not text.strip():
                self._bad(f"texts.{key} 가 비었습니다. 이 글은 '{rule['when']}' 나옵니다.")
            must = rule.get("must", [])
            if key == "objectives":
                must = [f"{k}_key" for k in self.buttons if not self.choose] + (["spells"] if self.choose else ["price"]) \
                    + {"rounds": ["rounds"], "time": ["minutes"]}[self.rules["end"]] + {"wipe": [], "core": ["core"], "lives": ["lives"]}[self.rules["lose"]]
            lack = [m for m in must if "{" + m + "}" not in text]
            if lack:
                self._bad(f"texts.{key} 에 {', '.join('{' + m + '}' for m in lack)} 를 넣어 주세요. 이 글은 '{rule['when']}' 나옵니다.")
            if len(re.sub(r"\\x..|\\n|\{\w+\}", "", text)) > rule["max"]:
                self._bad(f"texts.{key} 가 깁니다. {rule['max']}자 안으로 줄여 주세요.")
        names = [self.texts.get(k, "") for k in ("tower_name", *(f"{b}_name" for b in self.buttons if not self.choose))] + [self.mage.get("name", "")] \
            + [r.get("name", "") for r in [*self.foes.values(), *self.squads.values(), *(p for _r, _k, p in self.pens if not self.auto)]] \
            + [s.get(k, "") for s in self.spells for k in ("name", "tip")] + [s["summon"].get("name", "") for s in self.spells if "summon" in s]
        if not all(n.strip() for n in names) or len(self.texts.get("forces", [])) != 3 or not self.texts.get("briefing"):
            self._bad("이름이나 설명이 빈 항목이 있습니다. 적, 부대, 우리, 마법, 버튼, 마법 건물의 이름과 briefing, forces(3개)를 모두 적어 주세요.")
        shown = {f"texts.{k}": t for k, t in self.texts.items() if k not in LOBBY and isinstance(t, str)}
        shown |= {f"spells.{s['id']}.tip": s.get("tip", "") for s in self.spells}
        shown |= {f"options.eud_slow.{k}": self.slow[k] for k in ("on", "off")} if self.slow else {}
        for where, text in shown.items():
            odd = [c for c in re.findall(r"\\x([0-9a-fA-F]{2})", text) if c not in COLORS]
            if odd:
                self._bad(f"{where} 에 정한 색이 아닌 \\x{odd[0]} 이 있습니다. 노랑 03, 흰색 04, 빨강 06, 초록 07, 기본 02 만 쓰세요.")
        lack = [n for n, c in (("제목이나 항목은 노랑(\\x03)", "03"), ("이기는 조건은 초록(\\x07)", "07"), ("지는 조건은 빨강(\\x06)", "06"),
                               ("숫자와 이름은 흰색(\\x04)", "04")) if "\\x" + c not in self.texts.get("objectives", "")]
        if lack:
            self._bad(f"texts.objectives 에 색이 모자랍니다: {', '.join(lack)} 으로 띄우고 \\x02 로 돌아오세요.")
        for key, text in self.texts.items():          # 시계 숫자를 손으로 적으면 draw_time 을 고칠 때 어긋난다
            typed = SECONDS.findall(plain(json.dumps(text, ensure_ascii=False)))
            if typed:
                self._bad(f"texts.{key} 에 시간을 숫자로 적었습니다({typed[0]}초). 화면 시계와 어긋나지 않게 {{draw_time}}초 로 적으세요.")
        if self.slow:
            names += [self.slow[k] for k in ("on", "off", "notice")]
            if len(plain(self.description())) > TEXTS["description"]["max"]:
                self._bad(f"방 설명 끝에 options.eud_slow.notice 를 붙이면 {TEXTS['description']['max']}자를 넘습니다. 둘 중 하나를 줄이세요.")
            for key in ("on", "off"):
                if len(plain(self.slow_says(key))) > 60:
                    self._bad(f"options.eud_slow.{key} 가 깁니다. 60자 안으로 줄여 주세요.")
        whole = json.dumps([self.texts, names], ensure_ascii=False)
        bad = re.findall(r".{0,8}(?:을\(를\)|이\(가\)|은\(는\)|와\(과\)|\(으\)로).{0,4}", whole)
        if bad:
            self._bad(f"조사를 둘 다 적은 글이 있습니다: {bad[0]}. 받침에 맞춰 하나만 쓰거나 조사가 필요 없게 고치세요.")

    # --- 자리 ---

    @staticmethod
    def box(at):
        """[가운데 x, y, 가로, 세로] 타일 → 픽셀 상자."""
        x, y, w, h = at
        return tuple(round(v * 32) for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2))

    def _check_places(self):
        p, r = self.places, self.rules
        need = ["field", "camp", "gates", "towers"] + {"rooms": ["hall", "portal", "rooms"], "pens": ["hall", "rooms"], "auto": []}[r["draw"]] \
            + {"wipe": [], "core": ["core"], "lives": ["goal"]}[r["lose"]]
        lack = [k for k in need if not p.get(k)]
        if lack:
            self._bad("places 에 빠진 자리가 있습니다: " + ", ".join(lack))
        if len(p["towers"]) != len(self.seats):
            self._bad(f"마법 건물 자리(towers)는 사람 수와 같은 {len(self.seats)}개여야 합니다.")
        sight = self.map.get("sight")
        if sight == "all" and "sight" not in self.bend:
            self._bad("map.sight 를 all 로 두면 처음부터 다 보입니다. 꼭 그래야 하는 놀이면 bend.sight 에 까닭을 적으세요.")
        if sight != "all" and set(sight or []) - set(SIGHTS):
            self._bad(f"map.sight 는 {', '.join(SIGHTS)} 가운데 처음부터 밝힐 곳의 목록이거나 all 입니다.")
        fx0, fy0, fx1, fy1 = self.box(p["field"])
        for name, (x0, y0, x1, y1) in self.locations().items():
            if not (0 <= x0 < x1 <= self.width * 32 and 0 <= y0 < y1 <= self.height * 32):
                self._bad(f"{name} 자리가 맵 밖으로 나갑니다.")
            inside = x0 < fx1 and x1 > fx0 and y0 < fy1 and y1 > fy0
            should = name in ("field", "camp", "spawn", "goal") or name.startswith("gate") or name[:-1] in [s["id"] for s in self.spells]
            if name not in self.extra["locations"] and inside != should:
                self._bad(f"{name} 자리는 싸움터(field) {'안' if should else '밖'}에 있어야 합니다. "
                                  "싸움터와 뽑는 곳이 겹치면 라운드가 바뀔 때 잘못 지워집니다.")

    def locations(self):
        """로케이션 이름 → 픽셀 상자."""
        p = self.places
        out = {"field": self.box(p["field"]), "camp": self.box(p["camp"]), "spawn": self.box(p["gates"][0])}
        if not self.auto:
            out["hall"] = self.box([*p["hall"], 6, 4])
        if self.rules["draw"] == "rooms":
            out["portal"] = self.box(p["portal"])
            for r, room in enumerate(p["rooms"], 1):
                out[f"room{r}"] = self.box([*room["enter"], 3, 3])
        if self.aim == "goal":
            out["goal"] = self.box(p["goal"])
        for n, (x, y) in enumerate(p.get("shop", []), 1):
            out[f"shop{n}"] = self.box([x, y, 3, 2])
        for n, gate in enumerate(p["gates"], 1):
            out[f"gate{n}"] = self.box(gate)
        for r, k, pen in self.pens if not self.auto else ():
            out[f"pen{r}{k}"] = self.box(pen["at"])
        for seat, (x, y) in zip(self.seats, p["towers"]):
            out[f"now{seat}"], out[f"next{seat}"] = self.box([x + 2, y + 1, 4, 2]), self.box([x + 8, y + 1, 4, 2])
            for s in self.spells:
                out[f"{s['id']}{seat}"] = self.box([*p["camp"][:2], *s["size"]])
        for name, (x0, y0, x1, y1) in self.extra["locations"].items():
            if name in out:
                raise RecipeError(f"이미 쓰는 로케이션 이름입니다: {name}")
            out[name] = tuple(round(v * 32) for v in (x0, y0, x1, y1))
        if len(out) > 254:
            raise RecipeError(f"로케이션이 {len(out)}개로 너무 많습니다(254개까지). 마법이나 우리 수를 줄이세요.")
        return out

    def units(self):
        """미리 놓는 유닛: (번호, 픽셀 x, y, 주인, 무적)."""
        out, p = [], self.places

        def put(name, x, y, owner, safe=False):
            out.append((self.ids[name], round(x * 32), round(y * 32), owner, safe))
        for seat, (left, top) in zip(self.seats, p["towers"]):
            for what, dx, dy in TOWER_AT:
                if isinstance(what, int) and what >= len(self.buttons):          # 안 쓰는 버튼을 여는 건물은 놓지 않는다
                    continue
                name = self.tower["unit"] if what == "tower" else self.tower["buttons"][what][2] if isinstance(what, int) else what
                s = self.stats[str(self.ids[name])]
                put(name, left + dx + s["place_w"] / 2, top + dy + s["place_h"] / 2, seat, True)
            x, y = p["camp"][:2] if self.auto else p["hall"]
            put("Start Location", x - 3 + seat, y + 2, seat)
            for x, y in self.lamps(left, top):
                put("Map Revealer", x, y, seat)
        if self.rules["draw"] == "rooms":
            put(BEACON, p["portal"][0], p["portal"][1], 7, True)
        for (x, y), item in zip(p.get("shop", []), self.rules.get("shop", [])):      # 견본의 이름에 값이 보인다
            put(PEN_BEACON, x, y, 7, True)
            put(item["show"], x, y - 2, 7, True)
        if self.rules["lose"] == "core":
            put(self.rules["core"]["unit"], *p["core"], CORE)
            put("Start Location", *p["core"], CORE)
        for x, y, _w, _h in p["gates"]:
            put(BEACON, x, y, 7, True)
        for _r, _k, pen in self.pens if not self.auto else ():             # 우리마다 나올 수 있는 부대를 한 마리씩 세워 둔다
            dx, dy = pen.get("show", [0, -3])
            put(PEN_BEACON, pen["at"][0], pen["at"][1], 7, True)
            for n, s in enumerate(pen["squads"]):
                put(max(self.squads[s]["units"], key=lambda u: self.power({u: 1})), pen["at"][0] + dx + (n - (len(pen["squads"]) - 1) / 2) * 1.4,
                    pen["at"][1] + dy, 7, True)
        for n, owner in enumerate((7, 8)):
            put("Start Location", p["gates"][0][0] + n, p["gates"][0][1], owner)
        for name, x, y, owner in self.extra["units"]:
            if name not in self.ids:
                raise RecipeError(f"모르는 유닛입니다: {name}")
            put(name, x, y, owner)
        return out

    def lamps(self, left, top):
        """처음부터 밝힐 자리. 안 가 본 곳은 검게 가려져 있고, 고르는 곳과 지킬 곳만 보인다. 리빌러 하나가 10타일을 밝힌다."""
        p, want = self.places, self.map.get("sight") or ["hall", "rooms", "camp", "towers"]
        if want == "all":
            boxes = [[self.width / 2, self.height / 2, self.width, self.height]]
        else:
            boxes = [[left + 5, top + 3.5, 10, 7]] if "towers" in want else []
            if "camp" in want:
                boxes += [p["camp"]] + ([p["goal"]] if self.aim == "goal" else [])
            if "gates" in want:
                boxes += p["gates"]
            if not self.auto:
                boxes += [[*p["hall"], 6, 4]] if "hall" in want else []
                for room in p["rooms"] if "rooms" in want else ():
                    spots = [pen["at"][:2] for pen in room["pens"]] + ([room["enter"]] if "enter" in room else [])
                    x0, y0, x1, y1 = min(s[0] for s in spots), min(s[1] for s in spots) - 3, max(s[0] for s in spots), max(s[1] for s in spots)
                    boxes.append([(x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0])
        out = []
        for x, y, w, h in boxes:
            nx, ny = max(1, math.ceil(w / 15)), max(1, math.ceil(h / 15))
            out += [(x - w / 2 + (i + .5) * w / nx, y - h / 2 + (j + .5) * h / ny) for i in range(nx) for j in range(ny)]
        return out

    # --- 힘 ---

    def details(self, kind):
        """모의와 힘 계산에 쓰는 능력치."""
        d, s = self.numbers().get(kind, {}), self.stats[str(self.ids[kind])]
        gun = next((self.stats[str(i)] for i in self.parts(kind) if self.stats[str(i)]["ground_weapon"] != 130), None)
        up = next((self.stats[str(i)] for i in self.parts(kind) if self.stats[str(i)]["air_weapon"] != 130), None)
        speed = KNOW["speeds"].get(kind, 0) * 23.81 / 32
        return {"hp": d.get("hp", s["hp"]), "shield": d.get("shields", s["shields"]), "armor": d.get("armor", s["armor"]), "size": s["size"],
                "shot": d.get("damage", gun["ground_damage"]) * max(1, gun["ground_hits"]) * KNOW["splash"].get(kind, 1) if gun else 0,
                "type": gun["ground_dmg_type"] if gun else 3, "rate": 23.81 / gun["ground_cooldown"] if gun else 0,
                "reach": max(1.2, gun["ground_range"] / 32 + .6) if gun else 0, "speed": speed, "men": s["staredit_group"] & 8,
                "fly": s["flyer"], "up_shot": d.get("damage", up["air_damage"]) * max(1, up["air_hits"]) if up else 0, "up_type": up["air_dmg_type"] if up else 3,
                "up_reach": max(1.2, up["air_range"] / 32 + .6) if up else 0}

    def power(self, units):
        """부대의 힘. 버티는 힘과 때리는 힘의 곱의 제곱근이다."""
        body = shot = 0
        for unit, n in units.items():
            d = self.details(unit)
            body += n * (d["hp"] + d["shield"]) * (1 + d["armor"] / 8)
            shot += n * d["shot"] * d["rate"] * (1 + d["reach"] / 10)
        return math.sqrt(body * shot)

    def terrain(self):
        """설계의 지형 파일이 그리는 붓 지형 [(지형 이름, 칸)]. tiles 만 쓰는 맵이면 빈 목록이다."""
        module = self._land_file()
        return module.layers(self.width, self.height) if hasattr(module, "layers") else []

    def tiles(self):
        """설계의 지형 파일이 네모로 까는 타일 {"floor": [(지형 이름, 칸)], "rooms": [[x, y, 너비, 높이]]}. 없으면 None."""
        module = self._land_file()
        return module.tiles(self.width, self.height) if hasattr(module, "tiles") else None

    def _land_file(self):
        path = os.path.join(self.folder, self.map["terrain"])
        spec = importlib.util.spec_from_file_location("design_terrain", path)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except OSError as e:
            raise RecipeError(f"지형 파일을 읽지 못했습니다: {e}") from None
        if not hasattr(module, "layers") and not hasattr(module, "tiles"):
            raise RecipeError(f"{path} 에 layers(w, h) 나 tiles(w, h) 가 있어야 합니다. 둘 다 적으면 붓 지형 위에 타일을 덮습니다.")
        return module
