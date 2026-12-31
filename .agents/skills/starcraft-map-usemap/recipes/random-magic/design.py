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
COLORS = ("02", "03", "04", "06", "07")        # 게임 안 글에 쓰는 색: 기본, 노랑, 흰색, 빨강, 초록
LOBBY = ("title", "description", "forces", "briefing", "kills")     # 색이 다르게 나오거나 안 나오는 화면의 글
BEACON, PEN_BEACON = "Zerg Beacon", "Terran Beacon"
TOWER_AT = [("tower", 0, 2), ("Protoss Pylon", 5, 2), (1, 7, 2), (2, 1, 5)]     # 마법 건물 한 채(가로 10, 세로 7칸)의 배치
STEPS = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정할 것(차례대로):
  1. concept   플레이어가 처한 상황 한 문장과 고민 두세 가지
  2. map       크기, 타일셋, 바탕 지형, 지형을 그리는 파이썬 파일
  3. places    모이는 곳과 포탈, 랜덤 방과 우리, 진지, 적이 나오는 곳, 마법 건물
  4. foes      적의 종류와 수치          5. rounds  라운드마다 나오는 적
  6. squads    우리에서 나오는 랜덤 부대   7. spells  마법과 수치
  8. rules     시간, 마법 값, 혼자일 때   9. texts   맵에 나오는 글 전부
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
                            "texts") if k not in d]
        if lack:
            raise RecipeError("설계에 빠진 항목이 있습니다: " + ", ".join(lack) + "\n\n" + STEPS)
        self.map, self.places, self.mage, self.rules, self.texts = (d[k] for k in ("map", "places", "mage", "rules", "texts"))
        self.foes, self.rounds, self.squads, self.spells = d["foes"], d["rounds"], d["squads"], list(d["spells"])
        self.width, self.height, self.seats = self.map["width"], self.map["height"], range(1, d["seats"] + 1)
        self.unit_stats = d["units"]
        self.tower = KNOW["towers"].get(d["tower"])
        if not self.tower:
            raise RecipeError(f"tower 는 {', '.join(KNOW['towers'])} 가운데 하나입니다.")
        self.buttons = dict(zip(("buy", "cast", "swap"), self.tower["buttons"]))
        self.extra = {"locations": {}, "units": [], **(extra or {})}
        self.extra_triggers = extra_triggers
        self.slow = self._take_options({**d.get("options", {}), **(options or {})})
        for role, word in (roles or {}).items():
            self.swap_unit(role, word)
        self.pens = [(r, k, pen) for r, room in enumerate(self.places["rooms"], 1) for k, pen in enumerate(room["pens"], 1)]
        self._check()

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

    def helpers(self):
        """우리 편으로 나오지만 땅에 있는 적을 못 때리는 유닛(메딕). 마법사는 따로 다룬다."""
        return [u for u in self.fighters() if self.ground_gun(u) is None]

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
        n = len(self.seats)
        if self.width not in SIZES or self.height not in SIZES:
            self._bad(f"map 의 크기 {self.width}×{self.height} 는 표준이 아닙니다. 가로와 세로는 {', '.join(map(str, SIZES))} 가운데서 고르세요. "
                      "다른 크기는 여는 판본과 에디터가 갈립니다.")
        if not 1 <= n <= 6:
            self._bad("seats 는 1~6 입니다. 7번과 8번 자리는 컴퓨터가 씁니다.")
        clock = self.rules["draw_time"]
        if not isinstance(clock, int) or clock % 10 or not 30 <= clock <= 120:
            self._bad(f"rules.draw_time 이 {clock} 입니다. 화면 시계에 보이는 숫자이니 30~120 사이의 10의 배수로 적으세요. 1 이 실제 0.67초라 60 이면 40초쯤입니다.")
        if len(self.rounds) < 15:
            self._bad(f"라운드가 {len(self.rounds)}개뿐입니다. 부대를 뽑고 막는 재미가 쌓이고 원본과 비슷한 길이가 되려면 15개 이상 넣으세요.")
        for i, row in enumerate(self.rounds, 1):
            wrong = [f for f in list(row["foes"]) + ([row["boss"]] if row.get("boss") else []) if f not in self.foes]
            if wrong:
                self._bad(f"{i}라운드에 foes 에 없는 적이 있습니다: {', '.join(wrong)}")
            if not any(row["foes"].values()) and not row.get("boss"):
                self._bad(f"{i}라운드에 적이 없습니다. 그대로면 아무 일도 없이 지나갑니다.")
        for f, row in self.foes.items():
            if row.get("class") not in CLASSES:
                self._bad(f"적 {f} 의 class 는 {', '.join(CLASSES)} 가운데 하나입니다.")
        if len(self.squads) < 9:
            self._bad(f"부대가 {len(self.squads)}가지뿐이라 뽑는 두근거림이 없습니다. 9가지 이상 넣으세요.")
        if len(self.places["rooms"]) < 2 or any(len(r["pens"]) < 2 for r in self.places["rooms"]):
            self._bad("랜덤 방은 2개 이상, 방마다 우리는 2개 이상이어야 고르는 맛이 있습니다.")
        for _r, _k, pen in self.pens:
            wrong = [s for s in pen["squads"] if s not in self.squads]
            if wrong or len(pen["squads"]) < 2:
                self._bad(f"우리 '{pen['name']}' 에는 squads 에 있는 부대를 2가지 이상 적어야 합니다. {', '.join(wrong)}")
        unused = set(self.squads) - {s for _r, _k, pen in self.pens for s in pen["squads"]}
        if unused:
            self._bad(f"어느 우리에서도 나오지 않는 부대입니다: {', '.join(sorted(unused))}")
        if len(self.spells) < 4:
            self._bad("마법은 4가지 이상이어야 무엇이 나올지 두근거립니다.")
        acts = ("kill", "tick_kill", "hold", "send", "mend", "summon", "charm")
        plain_spells = [s for s in self.spells if s is not self.slow]      # EUD 마법이 없어도 갈래가 모자라지 않아야 한다
        ids = [s["id"] for s in self.spells]
        for s in self.spells:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", s["id"]) or ids.count(s["id"]) > 1:
                self._bad(f"마법 id 는 겹치지 않는 영문 소문자로 적습니다: {s['id']}")
            if s is not self.slow and not any(s.get(a) for a in acts):
                self._bad(f"마법 {s['id']} 에 효과가 없습니다. {', '.join(acts)} 가운데 하나는 있어야 합니다.")
            if (s.get("hold") or s.get("tick_kill") or s.get("summon")) and s.get("last", 0) < 2:
                self._bad(f"마법 {s['id']} 는 이어지는 효과라 last 가 2초 이상이어야 합니다.")
            for a in ("kill", "tick_kill", "charm"):
                if set(s.get(a, {})) - set(CLASSES[:3]):
                    self._bad(f"마법 {s['id']} 의 {a} 는 small, mid, big 만 됩니다. 보스를 한 번에 없애면 라운드가 싱거워집니다.")
        if len({next(a for a in acts if s.get(a)) for s in plain_spells}) < 4:
            self._bad("마법의 쓰임이 비슷비슷합니다. 서로 다른 효과를 4가지 이상 섞으세요.")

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
            if self.stats[str(self.ids[unit])]["flyer"]:
                self._bad(f"{where} 에 {unit} 을 쓸 수 없습니다. {blocked['Terran Wraith'][1]}.")
            if unit not in KNOW["speeds"]:
                self._bad(f"{where}: {unit} 의 속도를 data/units.json 의 speeds 에 적어야 모의를 돌릴 수 있습니다.")
            if kind == "foe" and self.ground_gun(unit) is None:
                self._bad(f"{where}: {unit} 은 공격을 못 해서 라운드가 끝나지 않습니다.")
        # 트리거가 종류로 가리키는 유닛은 다른 곳에 쓰지 않는다
        for unit, why in [(self.mage["unit"], "마법사")] + [(s["summon"]["unit"], "소환 " + s["id"]) for s in self.spells if "summon" in s] \
                + [(b[0], "마법 버튼") for b in self.buttons.values()] + [(s["sign"], "마법 표시 " + s["id"]) for s in self.spells if "sign" in s]:
            if unit in only:
                self._bad(f"{unit} 을 {only[unit]} 와(과) {why} 가 함께 쓰고 있습니다. 한쪽을 바꾸세요.")
            only[unit] = why
        for unit, _kind, where in kinds:
            if unit in only and not where.startswith("spells."):
                self._bad(f"{unit} 은 {only[unit]} 로 쓰는 유닛이라 {where} 에 넣으면 트리거가 헷갈립니다. 다른 유닛으로 바꾸세요.")
        units = [r["unit"] for r in self.foes.values()]
        both = set(units) & {u for s in self.squads.values() for u in s["units"]}
        if both:
            self._bad(f"{', '.join(sorted(both))} 이 적과 부대에 함께 나옵니다. 이름과 수치가 하나뿐이라 구분할 수 없으니 한쪽을 바꾸세요.")
        if len(set(units)) != len(units):
            self._bad("같은 유닛을 두 적에 쓰고 있습니다. 유닛 능력치는 종류마다 하나라 수치를 따로 정할 수 없습니다.")
        strange = [u for u in self.unit_stats if u not in self.ids and not u.startswith("_")]
        if strange:
            self._bad(f"units 에 모르는 유닛이 있습니다: {', '.join(strange)}")
        idle = [u for u in self.unit_stats if u in self.ids and u not in self.fighters() and u != self.mage["unit"]]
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
        for r in [self.mage, *self.foes.values(), *(s["summon"] for s in self.spells if "summon" in s)]:
            row = {k: r[k] for k in ("hp", "shields", "armor", "damage") if k in r}
            if row and out.setdefault(r["unit"], row) != row:
                raise RecipeError(f"{r['unit']} 의 능력치를 두 곳에서 다르게 적었습니다(foes, units, mage, spells.summon 을 보세요). 맵에는 종류마다 한 값만 들어가니 같게 하거나 유닛을 바꾸세요.")
        return out

    # --- 글 ---

    def values(self):
        return {"rounds": len(self.rounds), "price": self.rules["price"], "seats": len(self.seats), "draw_time": self.rules["draw_time"],
                "mage": self.mage["name"], **{k + "_key": b[1] for k, b in self.buttons.items()}}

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
            text = self.texts.get(key, "")
            if not text.strip():
                self._bad(f"texts.{key} 가 비었습니다. 이 글은 '{rule['when']}' 나옵니다.")
            lack = [m for m in rule.get("must", []) if "{" + m + "}" not in text]
            if lack:
                self._bad(f"texts.{key} 에 {', '.join('{' + m + '}' for m in lack)} 를 넣어 주세요. 이 글은 '{rule['when']}' 나옵니다.")
            if len(re.sub(r"\\x..|\\n|\{\w+\}", "", text)) > rule["max"]:
                self._bad(f"texts.{key} 가 깁니다. {rule['max']}자 안으로 줄여 주세요.")
        names = [self.texts.get(k, "") for k in ("buy_name", "cast_name", "swap_name", "tower_name")] + [self.mage.get("name", "")] \
            + [r.get("name", "") for r in [*self.foes.values(), *self.squads.values(), *(p for _r, _k, p in self.pens)]] \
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
        p = self.places
        lack = [k for k in ("hall", "portal", "rooms", "field", "camp", "gates", "towers") if not p.get(k)]
        if lack:
            self._bad("places 에 빠진 자리가 있습니다: " + ", ".join(lack))
        if len(p["towers"]) != len(self.seats):
            self._bad(f"마법 건물 자리(towers)는 사람 수와 같은 {len(self.seats)}개여야 합니다.")
        fx0, fy0, fx1, fy1 = self.box(p["field"])
        for name, (x0, y0, x1, y1) in self.locations().items():
            if not (0 <= x0 < x1 <= self.width * 32 and 0 <= y0 < y1 <= self.height * 32):
                self._bad(f"{name} 자리가 맵 밖으로 나갑니다.")
            inside = x0 < fx1 and x1 > fx0 and y0 < fy1 and y1 > fy0
            should = name in ("field", "camp", "spawn") or name.startswith("gate") or name[:-1] in [s["id"] for s in self.spells]
            if name not in self.extra["locations"] and inside != should:
                self._bad(f"{name} 자리는 싸움터(field) {'안' if should else '밖'}에 있어야 합니다. "
                                  "싸움터와 뽑는 곳이 겹치면 라운드가 바뀔 때 잘못 지워집니다.")

    def locations(self):
        """로케이션 이름 → 픽셀 상자."""
        p = self.places
        out = {"field": self.box(p["field"]), "camp": self.box(p["camp"]), "hall": self.box([*p["hall"], 6, 4]), "portal": self.box(p["portal"]),
               "spawn": self.box(p["gates"][0])}
        for n, gate in enumerate(p["gates"], 1):
            out[f"gate{n}"] = self.box(gate)
        for r, room in enumerate(p["rooms"], 1):
            out[f"room{r}"] = self.box([*room["enter"], 3, 3])
        for r, k, pen in self.pens:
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
                name = self.tower["unit"] if what == "tower" else self.tower["buttons"][what][2] if isinstance(what, int) else what
                s = self.stats[str(self.ids[name])]
                put(name, left + dx + s["place_w"] / 2, top + dy + s["place_h"] / 2, seat, True)
            put("Start Location", p["hall"][0] - 3 + seat, p["hall"][1] + 2, seat)
            wide, high = math.ceil(self.width / 15), math.ceil(self.height / 15)       # 맵 크기에 맞춰 고르게 편다
            for n in range(wide * high):
                put("Map Revealer", (n % wide + .5) * self.width / wide, (n // wide + .5) * self.height / high, seat)
        put(BEACON, p["portal"][0], p["portal"][1], 7, True)
        for x, y, _w, _h in p["gates"]:
            put(BEACON, x, y, 7, True)
        for _r, _k, pen in self.pens:             # 우리마다 나올 수 있는 부대를 한 마리씩 세워 둔다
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

    # --- 힘 ---

    def details(self, kind):
        """모의와 힘 계산에 쓰는 능력치."""
        d, s = self.numbers().get(kind, {}), self.stats[str(self.ids[kind])]
        gun = next((self.stats[str(i)] for i in self.parts(kind) if self.stats[str(i)]["ground_weapon"] != 130), None)
        speed = KNOW["speeds"].get(kind, 0) * 23.81 / 32
        return {"hp": d.get("hp", s["hp"]), "shield": d.get("shields", s["shields"]), "armor": d.get("armor", s["armor"]), "size": s["size"],
                "shot": d.get("damage", gun["ground_damage"]) * max(1, gun["ground_hits"]) * KNOW["splash"].get(kind, 1) if gun else 0,
                "type": gun["ground_dmg_type"] if gun else 3, "rate": 23.81 / gun["ground_cooldown"] if gun else 0,
                "reach": max(1.2, gun["ground_range"] / 32 + .6) if gun else 0, "speed": speed, "men": s["staredit_group"] & 8}

    def power(self, units):
        """부대의 힘. 버티는 힘과 때리는 힘의 곱의 제곱근이다."""
        body = shot = 0
        for unit, n in units.items():
            d = self.details(unit)
            body += n * (d["hp"] + d["shield"]) * (1 + d["armor"] / 8)
            shot += n * d["shot"] * d["rate"] * (1 + d["reach"] / 10)
        return math.sqrt(body * shot)

    def terrain(self):
        """설계의 지형 파일을 불러온다."""
        path = os.path.join(self.folder, self.map["terrain"])
        spec = importlib.util.spec_from_file_location("design_terrain", path)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except OSError as e:
            raise RecipeError(f"지형 파일을 읽지 못했습니다: {e}") from None
        return module.layers(self.width, self.height)
