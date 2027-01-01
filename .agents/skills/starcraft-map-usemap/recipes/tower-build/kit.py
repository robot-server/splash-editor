"""게임이 정해 둔 사실: 일꾼, 지을 수 있는 건물, 포탑과 유닛, 길을 걷는 적, 지형. 맵마다 정하는 값은 여기에 없다.

사거리, 공격 간격, 피해 종류는 설치본의 units.dat 에서 읽는다. 걷는 빠르기만 표에 없어 알려진 값을 적었다(모의에만 쓴다).
"""
import functools
import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [p for p in (HERE, os.path.join(HERE, "..", "..", "scripts")) if p not in sys.path]
import scmap     # noqa: E402
import unit_facts     # noqa: E402

FPS = 1000 / 42                    # Fastest 1초의 프레임 수
CYCLE = 2 / FPS                    # 하이퍼 트리거를 깔았을 때 트리거가 한 바퀴 도는 초
CLOCK = scmap.GAME_TIME_UNIT       # 화면 시계의 1 이 실제로 걸리는 초
TILESETS = ["Badlands", "Space", "Installation", "Ashworld", "Jungle", "Desert", "Ice", "Twilight"]
SIZES = (64, 96, 128, 192, 256)

# 종족: (일꾼, 종족 이름)
RACES = {"저그": (41, "zerg"), "테란": (7, "terran"), "프로토스": (64, "protoss")}

# 일꾼이 지을 수 있는 건물. 애드온과 가스 건물은 아무 데나 못 지어서 뺐다. need 는 미리 가지고 있어야 버튼이 열리는 건물. 콜로니와 디팟에 정말 필요한지는 확인하지 못해, 원본 맵들이 사람마다 놓아 둔 것을 따랐다
BUILDS = {
    "크립 콜로니": {"id": 143, "race": "저그", "need": [142]},
    "포토 캐논": {"id": 162, "race": "프로토스", "need": [166]},
    "실드 배터리": {"id": 172, "race": "프로토스", "need": [160]},
    "미사일 터렛": {"id": 124, "race": "테란", "need": [122]},
    "벙커": {"id": 125, "race": "테란", "need": [111]},
    "서플라이 디팟": {"id": 109, "race": "테란", "need": [111]},
    "아카데미": {"id": 112, "race": "테란", "need": [111]},
    "커맨드 센터": {"id": 106, "race": "테란", "need": []}, "배럭": {"id": 111, "race": "테란", "need": [106]}, "엔지니어링 베이": {"id": 122, "race": "테란", "need": [106]},
    "팩토리": {"id": 113, "race": "테란", "need": [111]}, "아머리": {"id": 123, "race": "테란", "need": [113]}, "스타포트": {"id": 114, "race": "테란", "need": [113]}, "사이언스 퍼실리티": {"id": 116, "race": "테란", "need": [114]},
    "해처리": {"id": 131, "race": "저그", "need": []}, "스포닝 풀": {"id": 142, "race": "저그", "need": [131]}, "에볼루션 챔버": {"id": 139, "race": "저그", "need": [131]}, "히드라 덴": {"id": 135, "race": "저그", "need": [142]},
    "스파이어": {"id": 141, "race": "저그", "need": [132]}, "퀸즈 네스트": {"id": 138, "race": "저그", "need": [132]}, "울트라 덴": {"id": 140, "race": "저그", "need": [133]}, "디파일러 마운드": {"id": 136, "race": "저그", "need": [133]},
    "넥서스": {"id": 154, "race": "프로토스", "need": []}, "파일런": {"id": 156, "race": "프로토스", "need": []}, "게이트웨이": {"id": 160, "race": "프로토스", "need": [154]}, "포지": {"id": 166, "race": "프로토스", "need": [154]},
    "사이버네틱스 코어": {"id": 164, "race": "프로토스", "need": [160]}, "스타게이트": {"id": 167, "race": "프로토스", "need": [164]}, "로보틱스": {"id": 155, "race": "프로토스", "need": [164]}, "시타델": {"id": 163, "race": "프로토스", "need": [164]},
    "템플러 아카이브": {"id": 165, "race": "프로토스", "need": [163]}, "옵저버토리": {"id": 159, "race": "프로토스", "need": [155]}, "로보틱스 서포트": {"id": 171, "race": "프로토스", "need": [155]}, "플릿 비콘": {"id": 169, "race": "프로토스", "need": [167]}, "아비터 트리뷰널": {"id": 170, "race": "프로토스", "need": [165, 167]},
}
COLONY, PYLON, BUNKER, TAG = 143, 156, 125, 176       # TAG 는 값을 보여 주는 미네랄 덩이(2x1)
GROW = {146: 142, 144: 139}        # 콜로니에서 키우는 것 → 그 버튼에 필요한 건물
FIXED = {146: "저그", 144: "저그", 162: "프로토스", 124: "테란"}      # 못 움직이는 포탑 건물과 종족. 트리거로 만들 때도 크립이나 힘이 있어야 선다
SIEGE = 30                         # 시즈 모드 기술을 막아 두면 제자리에서 못 움직인다. 영웅 듀크는 기술 없이 풀 수 있어 안 된다

# 쏘는 것. 이름은 설계에 적는 말이고, 여기 없는 유닛은 영문 이름으로 적어도 된다
ARMS = {
    "성큰": 146, "스포어": 144, "포토 캐논": 162, "미사일 터렛": 124, "시즈 탱크": 30,
    "마린": 0, "고스트": 1, "벌처": 2, "골리앗": 3, "레이스": 8, "배틀크루저": 12, "파이어뱃": 32, "발키리": 58,
    "저글링": 37, "히드라": 38, "울트라": 39, "뮤탈": 43, "가디언": 44, "디바우러": 62,
    "질럿": 65, "드라군": 66, "아콘": 68, "스카우트": 70, "커세어": 60, "아비터": 71,
    "짐 레이너": 20, "짐 레이너 벌처": 19, "구이 몬태그": 10, "사라 케리건": 16, "알란 쉐자르": 17, "톰 카잔스키": 21,
    "사미르 듀란": 99, "스투코프": 100, "하이페리온": 28, "노라드": 29, "인페스티드 케리건": 51, "인페스티드 듀란": 104,
    "헌터 킬러": 53, "디바우링 원": 54, "토라스크": 48, "쿠쿨자 뮤탈": 55, "쿠쿨자 가디언": 56,
    "페닉스 질럿": 77, "페닉스 드라군": 78, "제라툴": 75, "테사다르 제라툴": 76, "모조": 80, "아르타니스": 88, "다니모스": 86,
}
# 길을 걷는 적: 이름 → (번호, 1프레임에 가는 픽셀, 길 가운데에서 양옆으로 비어 있어야 하는 미니타일)
FOES = {
    "저글링": (37, 5.49, 1), "디바우링 원": (54, 5.49, 1), "히드라": (38, 3.66, 2), "헌터 킬러": (53, 3.66, 2), "울트라": (39, 5.12, 3),
    "토라스크": (48, 5.12, 3), "드론": (41, 4.92, 2), "디파일러": (46, 4.0, 2), "마린": (0, 4.0, 1), "짐 레이너": (20, 4.0, 1), "파이어뱃": (32, 4.0, 2),
    "구이 몬태그": (10, 4.0, 2), "고스트": (1, 4.0, 1), "SCV": (7, 4.92, 2), "골리앗": (3, 4.57, 2), "알란 쉐자르": (17, 4.57, 2), "벌처": (2, 6.4, 2),
    "짐 레이너 벌처": (19, 6.4, 2), "프로브": (64, 4.92, 2), "질럿": (65, 4.0, 2), "페닉스 질럿": (77, 4.0, 2), "드라군": (66, 5.0, 2),
    "페닉스 드라군": (78, 5.0, 2), "아콘": (68, 4.92, 2), "테사다르 제라툴": (76, 4.92, 2), "하이 템플러": (67, 3.2, 2), "리버": (83, 1.78, 2), "워브링어": (81, 1.78, 2),
    "뮤탈": (43, 6.67, 0), "쿠쿨자 뮤탈": (55, 6.67, 0), "가디언": (44, 2.5, 0), "디바우러": (62, 5.0, 0), "퀸": (45, 6.67, 0), "레이스": (8, 6.67, 0),
    "톰 카잔스키": (21, 6.67, 0), "배틀크루저": (12, 2.5, 0), "노라드": (29, 2.5, 0), "하이페리온": (28, 2.5, 0), "드랍십": (11, 5.47, 0), "베슬": (9, 5.0, 0), "스카우트": (70, 5.0, 0),
    "커세어": (60, 6.67, 0), "셔틀": (69, 4.43, 0), "캐리어": (72, 3.33, 0),
}
# 위의 표들은 자주 쓰는 것의 우리말 이름과 재어 둔 값이다. 여기 없는 유닛도 영문 이름으로 쓴다. 속도와 몸은 unit_facts 에서 가져온다
MORE = {"럴커": 103, "러커": 103, "메딕": 34, "다크 템플러": 61, "인페스티드 테란": 50, "오버로드": 42, "다크 아콘": 63, "옵저버": 84, "하이 템플러": 67, "타사다르": 79, "스커지": 47,
        "탱크": 5, "듀크 탱크": 23, "캐리어": 72, "간트리서": 82, "리버": 83, "워브링어": 81, "브루들링": 40, "마젤란": 22, "라자갈": 98, "시민": 15,
        "커맨드 센터": 106, "넥서스": 154, "해처리": 131, "레어": 132, "하이브": 133, "젤나가 사원": 175, "프로토스 사원": 174, "사이 디스럽터": 190, "다고스": 152, "오버마인드": 148}

# 공격 업그레이드 → (이름, 건물, 가로, 세로)
LABS = {7: ("보병", 122, 4, 3), 8: ("차량", 123, 3, 2), 9: ("함선", 123, 3, 2), 10: ("저그 근접", 139, 3, 2), 11: ("저그 원거리", 139, 3, 2),
        12: ("저그 공중", 141, 2, 2), 13: ("토스 지상", 166, 3, 2), 14: ("토스 공중", 164, 3, 2)}
# 2단계부터 있어야 하는 건물. 사람마다 강화 건물 옆에 놓는다. 저그는 3단계에 하이브가 있어야 해서 처음부터 하이브다
REQUIRED = {7: 116, 8: 116, 9: 116, 10: 133, 11: 133, 12: 133, 13: 165, 14: 169}
POWERED = (166, 164, 165, 169)     # 파일런 힘이 있어야 도는 강화 건물과 요구 건물
SIZE_FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1), 0: (1, 1, 1)}     # 폭발형, 진동형, 일반형, 무시형 → 소, 중, 대

# 설계의 말 → 진열품으로 세울 유닛 번호. ARMS 의 이름도 쓸 수 있다
SIGNS = {"미네랄": 220, "가스": 222, "수정": 219, "디스크": 218, "사이 이미터": 217, "번데기": 216, "깃발": 215,
         "드론": 41, "SCV": 7, "프로브": 64, "시민": 15, "메딕": 34, "베슬": 9, "오버로드": 42, "세레브레이트": 151, "발전기": 200}
HEARTS = {"세레브레이트": 151, "수정": 219, "번데기": 216, "발전기": 200}      # 목숨 대신 세워 두는 것. 하나 놓칠 때마다 하나씩 터진다
CLERKS = {"시민": 15, "메딕": 34, "저글링": 37, "마린": 0, "질럿": 65, "하이 템플러": 67, "SCV": 7, "프로브": 64, "드론": 41}

# 죽음 수를 변수로 쓰는 칸. 컴퓨터(Player 8)는 적과 크립 콜로니만 가지므로 건물 이름은 모두 비어 있다
CELLS = [106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 120, 122, 123, 125, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140,
         141, 142, 149, 154, 155, 157, 159, 160, 163, 164, 165, 166, 167, 169, 170, 171, 172, 189, 190, 200, 201]

PSI = 0x80000                      # units.dat baseProperty 의 "파일런 필요"
VOID = "없음"                      # 검은 칸. 못 걷는다
# 두 타일을 번갈아 놓는 얇은 벽: (앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽) 타일 묶음. zombie-survival/rooms.py 와 같은 표다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
WALL = "벽"


def tag_spot(room, pad):
    """비콘 옆 값 미네랄의 가운데(타일). 2x1 덩이라 가로는 정수, 세로는 반 칸이다."""
    return round(pad[0] + room["price"][0]), int(pad[1] + room["price"][1]) + .5


class RecipeError(Exception):
    """설계를 받을 수 없는 까닭. groups 는 {종류: [까닭]} 이다."""

    def __init__(self, message="", groups=None):
        self.groups = {k: list(dict.fromkeys(v)) for k, v in (groups or {}).items() if v}
        if self.groups:
            message = f"설계를 고쳐야 합니다({sum(map(len, self.groups.values()))}군데)." + "".join(
                f"\n\n[{kind}]\n- " + "\n- ".join(rows) for kind, rows in self.groups.items())
        super().__init__(message)


@functools.lru_cache(maxsize=1)
def stats():
    """설치본의 유닛 표. 번호 → 사실."""
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    out = subprocess.run([scmap.find_cli(), "unit-stats", path, "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return {int(k): v for k, v in json.loads(out.stdout).items()}


def name(number):
    return stats()[number]["name"]


def parts(number):
    """몸과 포탑. 골리앗과 탱크는 포탑이 무기를 가진다."""
    sub = stats()[number]["subunit1"]
    return [number] + ([sub] if sub != 228 else [])


def guns(number):
    """이 유닛의 무기: {"땅": 사실, "하늘": 사실}. 못 쏘는 쪽은 없다."""
    out = {}
    for side, key in (("땅", "ground"), ("하늘", "air")):
        for i in parts(number):
            s = stats()[i]
            if s[key + "_weapon"] != 130:
                out[side] = {"weapon": s[key + "_weapon"], "range": s[key + "_range"] / 32, "every": s.get(key + "_cooldown", s["ground_cooldown"]) / FPS,
                             "hits": max(1, s[key + "_hits"]), "type": s[key + "_dmg_type"], "lab": s[key + "_dmg_upgrade"]}
                break
    # 표의 간격 칸은 땅 무기 것뿐이라, 하늘만 쏘는 건물은 알려진 값을 쓴다
    if "하늘" in out and not out["하늘"]["every"]:
        out["하늘"]["every"] = 15 / FPS
    if number == SIEGE and "땅" in out:
        out["땅"].update(least=2, splash=1.2)
    if number == 68 and "땅" in out:
        out["땅"]["splash"] = .8
    return out


def arm_guns(number):
    """포탑으로 쓸 때의 무기. 캐리어와 리버는 탄에 든 무기를 쓴다."""
    out, who = guns(number), name(number)
    if who in unit_facts.AMMO:
        for side, kind in (("땅", "ground"), ("하늘", "air")):
            g = unit_facts.gun(who, kind)
            if g:
                many = 8 if g["owner"] == "Protoss Interceptor" else 1
                out[side] = {"weapon": g["weapon"], "range": g["range"] / 32, "every": g["cooldown"] / many / FPS, "hits": g["hits"], "type": g["type"],
                             "lab": unit_facts.table()[g["owner"]][f"{kind}_dmg_upgrade"], **({"splash": 1.2} if many == 1 else {})}
    return out


def blocked(number, what, by="create"):
    """게임이 이 유닛을 막는 까닭. 없으면 그냥 지나간다."""
    why = unit_facts.limits(name(number), by)
    if why:
        raise RecipeError(f"{name(number)} 은 {what}으로 못 씁니다. {'. '.join(why)}")


def walker(number):
    """길을 오는 적의 (번호, 1프레임에 가는 픽셀, 양옆으로 비어 있어야 하는 미니타일). 재어 둔 값이 있으면 그것을 쓴다."""
    row = next((v for v in FOES.values() if v[0] == number), None)
    if row:
        return row
    blocked(number, "적")
    who, s = name(number), stats()[number]
    pace = unit_facts.pace(who)
    if not pace:
        raise RecipeError(f"{who} 은 제 발로 못 움직입니다. 걷거나 나는 유닛으로 바꾸세요")
    if number == 40:
        raise RecipeError(f"{who} 은 잠시 뒤 저절로 죽어서 안 막아도 이깁니다. 다른 유닛으로 바꾸세요")
    if not s["staredit_group"] & 8:
        raise RecipeError(f"{who} 은 트리거의 'Men' 에 안 들어 길로 보낼 수 없습니다. 다른 유닛으로 바꾸세요")
    left, up, right, down = s["body"]
    return number, pace, 0 if s["flyer"] else max(1, math.ceil(max(left + right + 1, up + down + 1) / 16 - .3))


def errand(word, what):
    """비콘에 올릴 유닛의 번호. 스스로 걷고, 시키지 않으면 가만히 있어야 한다."""
    number = find(word, CLERKS, what)
    if number in CLERKS.values():
        return number
    blocked(number, what)
    who = name(number)
    if not unit_facts.pace(who):
        raise RecipeError(f"{who} 은 못 움직여서 비콘에 올릴 수 없습니다")
    if "Critter" in who:
        raise RecipeError(f"{who} 은 저 혼자 돌아다니며 비콘을 밟아 못 씁니다")
    if number == 40:
        raise RecipeError(f"{who} 은 잠시 뒤 저절로 죽습니다")
    return number


def build(word):
    """짓는 건물: BUILDS 의 줄. 우리말 이름이나 영문 이름."""
    if word in BUILDS:
        return BUILDS[word]
    number = find(word, {}, "짓는 건물")
    row = next((b for b in BUILDS.values() if b["id"] == number), None)
    if not row:
        raise RecipeError(f"{name(number)} 은 일꾼이 빈 땅에 지을 수 있는 건물이 아닙니다. 되는 것: {', '.join(BUILDS)}")
    return row


def find(word, table, what, never=None):
    """설계의 말(우리말 이름이나 영문 이름)로 번호를 찾는다."""
    key = str(word).strip()
    if key in table:
        got = table[key]
        return got[0] if isinstance(got, tuple) else got
    for no, why in (never or {}).items():
        if key == no or isinstance(no, int) and key.lower() == name(no).lower():
            raise RecipeError(f"'{word}' 은 쓸 수 없습니다. {why}")
    for number, s in stats().items():
        if number < 228 and s["name"].lower() == key.lower():
            return number
    for names in (ARMS, FOES, SIGNS, MORE):
        if key in names:
            got = names[key]
            return got[0] if isinstance(got, tuple) else got
    raise RecipeError(f"'{word}' 을 {what} 이름으로 찾지 못했습니다. 영문 이름으로 적거나 scripts/unit_facts.py 로 이름을 보세요")
