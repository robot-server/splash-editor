"""레시피 데이터를 읽고 역할을 유닛으로 바꾼다. 맵 만들기와 모의가 함께 쓴다."""
import json
import math
import os

HERE = os.path.dirname(os.path.realpath(__file__))
FRAMES = 1000 / 42                  # Fastest 1초의 프레임 수
FOES = ("swarm", "brute", "flyer", "boss")
NONE = 130                          # 무기 없음
LEVELS = 5


class RecipeError(Exception):
    pass


def load(name):
    with open(name if os.path.isabs(name) else os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


def amount(pair, level):
    """[0레벨 수, 레벨마다 더하는 수] → 그 레벨의 수."""
    return math.floor(pair[0] + pair[1] * level)


def scaled(role, count, heads, rules):
    """사람 수에 맞춘 마릿수. 역할마다 늘어나는 정도가 다르고, 표에 없으면(보스) 그대로다."""
    return round(count * (1 + rules["head_scale"].get(role, 0) * (heads - 1)))


class Cast:
    """역할 → 유닛. stats 는 설치본 units.dat 를 읽은 표다."""

    def __init__(self, stats, swaps=None):
        self.stats, table = stats, load("units.json")
        self.table, self.rows = table, {}
        for role, spec in table["roles"].items():
            word = (swaps or {}).get(role)
            row = self._find(role, spec, word) if word is not None else spec["choices"][0]
            self.rows[role] = {"id": row[0], "label": row[1], "speed": row[2], "share": row[3] if len(row) > 3 else 1}
        for role in swaps or {}:
            if role not in table["roles"]:
                raise RecipeError(f"모르는 역할입니다: {role} (고를 수 있는 역할: {', '.join(table['roles'])})")
        self._clash()

    def _find(self, role, spec, word):
        key = str(word).replace(" ", "").lower()
        for row in spec["choices"]:
            if key in (str(row[0]), row[1].replace(" ", "").lower(), self.stats[str(row[0])]["name"].replace(" ", "").lower()):
                return row
        if role in self.table["fixed"]:
            raise RecipeError(f"{role} 은 바꿀 수 없습니다: {self.table['fixed'][role]}.")
        for group in self.table["blocked"]:
            if any(key in (str(i), self.stats[str(i)]["name"].replace(" ", "").lower()) for i in group["ids"]):
                raise RecipeError(f"'{word}' 는 쓸 수 없습니다: {group['why']}.")
        some = ", ".join(f"{r[1]}({r[0]})" for r in spec["choices"])
        raise RecipeError(f"{role} 에는 '{word}' 를 넣을 수 없습니다. 고를 수 있는 유닛: {some}")

    def _clash(self):
        """능력치와 무기는 유닛 종류마다 하나라 두 역할이 나눠 쓸 수 없다."""
        seen, guns = {}, {}
        for role, row in self.rows.items():
            if seen.setdefault(row["id"], role) != role:
                raise RecipeError(f"{seen[row['id']]} 와 {role} 이 같은 유닛({row['label']})입니다.")
            for gun in self.weapons(role):
                if guns.setdefault(gun, role) != role:
                    raise RecipeError(f"{guns[gun]} 와 {role} 의 유닛이 같은 무기를 씁니다. 다른 유닛을 고르세요.")

    def fit(self, rounds):
        """유닛마다 정한 비율로 마릿수를 줄인 라운드 목록. 멀리서 쏘는 유닛은 같은 수면 막을 수 없다."""
        few = lambda group: {r: max(1, round(n * self.rows[r]["share"])) for r, n in group.items()}
        return [{k: few(v) if k in ("main", "side") else v for k, v in row.items()} for row in rounds]

    def id(self, role):
        return 30 if role == "gun_set" else self.rows[role]["id"]

    def name(self, role):
        return self.stats[str(self.id(role))]["name"]

    def body(self, role):
        """무기를 든 몸. 골리앗과 탱크는 포탑이 무기를 든다."""
        s = self.stats[str(self.id(role))]
        return self.stats[str(s["subunit1"])] if s["subunit1"] != 228 else s

    def weapons(self, role):
        b = self.body(role)
        return {b["ground_weapon"], b["air_weapon"]} - {NONE}

    def damage(self, role, rules):
        """한 번 때릴 때의 피해. 적은 8프레임 기준 세기를 공격 주기에 맞춰 옮긴다."""
        spec, b = rules["stats"][role.replace("_set", "")], self.body(role)
        if "damage" in spec:
            hits = max(1, b["ground_hits"] * b["ground_dmg_factor"])
            reach = 1 + max(0, b["ground_range"] - 32) / 160 if role != "flyer" else 1
            return max(1, round(spec["damage"] * b["ground_cooldown"] / 8 / hits / reach))
        return spec.get("hit")
