"""이 유닛을 그 자리에 쓸 수 있는지. 이름 목록으로 막지 않고 설치본의 사실(scripts/unit_facts.py)로 가른다.

- 거절: 게임이 막는 것과, 그 자리에서 놀이가 안 되는 것. 까닭을 돌려준다.
- 챙기기: 탄, 숨은 적의 탐지는 recipe.py 가 저절로 챙긴다. 여기서는 챙겼다고 알린다.
- 알림: 모의가 잘 못 재거나 게임에서 볼 것. 만들어 준다.

data/units.json 에 그 자리로 적힌 유닛은 재 본 추천이라 알림 없이 쓴다.
"""
BUILDING, WORKER, ADDON, POWERUP, GAS, PSI, CREEP, HARD = 1, 1 << 3, 1 << 1, 1 << 11, 1 << 13, 1 << 19, 1 << 17, 1 << 29
MINE, LURKER, BROODLING, START = 13, 103, 40, 214
WORDS = {"us": "막는 쪽", "foe": "적", "picker": "고르는 유닛", "core": "라이프 건물", "wall": "바리케이드", "mark": "자리판의 표시", "bomb": "터지는 유닛", "runner": "달리는 유닛"}


def facts():
    import unit_facts                                    # recipe 가 scripts 폴더를 길에 넣은 뒤에 부른다
    return unit_facts


class Roles:
    def __init__(self, stats):
        self.stats = stats

    def row(self, unit):
        return self.stats[str(unit)]

    def has(self, unit, flag):
        return bool(self.row(unit)["flags"] & flag)

    def name(self, unit):
        return self.row(unit)["name"]

    def pace(self, unit):
        """픽셀/프레임. 못 움직이면 0."""
        return facts().pace(self.name(unit)) or 0

    def critter(self, unit):
        return "Critter" in self.name(unit)

    def armed(self, unit):
        """땅 위의 건물을 때리는가. 컴퓨터의 러커는 스스로 묻지 않을 수 있어 세지 않는다."""
        return bool(facts().gun(self.name(unit))) and unit != LURKER

    def dark(self, unit):
        """파일런이 없으면 켜지지 않는 건물."""
        return self.has(unit, BUILDING) and self.has(unit, PSI)

    def refuse(self, role, unit, leaks=False, shop=False):
        """못 쓰는 까닭들. 비어 있으면 쓸 수 있다."""
        fixed = role in ("core", "wall")
        out = list(facts().limits(self.name(unit), "placed" if fixed else "create"))
        if out:
            return out
        flyer, pace, building = self.row(unit)["flyer"], self.pace(unit), self.has(unit, BUILDING)
        if role in ("us", "foe", "picker", "runner") and building:
            out.append("건물이라 트리거가 자리로 옮기지 못합니다" + (". 세트에서 건물을 짓게 하려면 options.build 를 쓰세요" if role == "us" else ""))
        elif role in ("us", "foe", "picker", "runner") and not pace:
            out.append("스스로 걷지 못합니다" + (". 탱크는 펴지 않은 것을 적으면 플레이어가 펼 수 있습니다" if "Siege Mode" in self.name(unit) else ""))
        if role == "picker":
            if flyer:
                out.append("날아서 다른 방의 비콘까지 갑니다. 걷는 유닛으로 하세요")
            if self.critter(unit):
                out.append("저 혼자 돌아다녀 엉뚱한 비콘을 밟습니다")
            if unit == BROODLING:
                out.append("75초쯤 지나면 저절로 죽어 고를 수 없게 됩니다")
            if shop and self.has(unit, WORKER):
                out.append("일꾼은 값을 보여 주는 미네랄을 캡니다")
        if fixed:
            if unit == MINE:
                out.append("땅에 묻혀 있다가 터집니다")
            if unit == START:
                out.append("시작 자리입니다")
            elif self.has(unit, POWERUP):
                out.append("주워 갈 수 있는 물건입니다")
            elif self.has(unit, HARD) and not (role == "core" and leaks):
                out.append("부서지지 않습니다." + (" 질 수 없는 맵이 됩니다" if role == "core" else " 길을 영영 막습니다"))
            if flyer:
                out.append("공중에 떠 있어 " + ("땅의 적이 못 때립니다" if role == "core" else "길을 못 막습니다"))
            if pace:
                out.append("스스로 움직입니다. " + ("지킬 곳을 벗어나면 진 것으로 셉니다" if role == "core" else "길을 비켜 줍니다"))
        return out

    def notes(self, role, unit):
        """쓸 수는 있지만 알아 둘 것."""
        out, ground = [], facts().gun(self.name(unit))
        rough = facts().rough(self.name(unit))
        if role in ("us", "foe"):
            if rough:
                out.append(f"{rough}. 모의가 힘을 잘 못 잽니다")
            elif not ground and not facts().gun(self.name(unit), "air"):
                out.append("때리는 무기가 없습니다")
            if self.critter(unit) and role == "us":
                out.append("자리 안에서 저 혼자 돌아다닙니다")
            if unit == BROODLING:
                out.append("75초쯤 지나면 저절로 죽습니다")
        if role == "foe":
            if self.row(unit)["permanent_cloak"]:
                out.append("늘 숨어 있어서, 사람들이 적의 시야를 나눠 받아 보고 쏘게 했습니다")
            if unit == LURKER:
                out.append("컴퓨터의 러커가 스스로 땅에 묻는지 보세요. 안 묻으면 때리지 못합니다")
        if role in ("us", "picker") and self.has(unit, WORKER):
            out.append("일꾼이라 건물 짓기 버튼이 보입니다. 눌러도 지을 것은 없습니다")
        if role in ("core", "wall"):
            if self.dark(unit):
                out.append("파일런이 없어 꺼져 있습니다. 쏘는 건물이어도 안 쏩니다")
            if role == "wall" and self.has(unit, BUILDING):
                out.append("건물이라 알보다 넓게 막습니다. 모의는 알만 한 것으로 칩니다")
            if role == "core" and self.has(unit, CREEP):
                out.append("크립 없이 놓입니다. 게임에서 서 있는지 보세요")
        if role == "mark" and unit != MINE and self.pace(unit):
            out.append("움직이는 유닛이라 플레이어가 옮길 수 있습니다. 표시일 뿐이라 자리는 안 바뀝니다")
        return out
