"""설계 파일의 형식과, 맵을 짓지 않고도 잴 수 있는 조건.

    python3 design.py            # NOTES.md 에 넣는 형식 표를 낸다

문제는 하나에서 멈추지 않고 모두 모아 (종류, 설계의 칸, 까닭) 으로 돌려준다.
"""
from __future__ import annotations

import copy
import difflib
import json
import math

LABS = {0: "Terran Engineering Bay", 7: "Terran Engineering Bay",      # 업그레이드마다 연구하는 건물
        1: "Terran Armory", 2: "Terran Armory", 8: "Terran Armory", 9: "Terran Armory",
        3: "Zerg Evolution Chamber", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber",
        4: "Zerg Spire", 12: "Zerg Spire", 5: "Protoss Forge", 13: "Protoss Forge",
        6: "Protoss Cybernetics Core", 14: "Protoss Cybernetics Core"}
POWERED = ("Protoss Forge", "Protoss Cybernetics Core")     # 파일런이 있어야 돌아간다
FIRST_LEVEL = 3              # 2·3단계의 요구 건물에 걸리지 않게 3단계에서 시작한다

# 연구하지 않아도 쓰는 기술 {유닛: 기술}. "사용 불가" 로 막으면 이 유닛도 못 쓴다.
# OpenBW 의 unit_can_use_tech 에서 옮겼고 게임에서 확인하지는 않았다.
OWN_TECH = {10: [0], 20: [0], 19: [3], 23: [5], 25: [5], 9: [6, 7], 22: [2, 6, 7], 28: [8], 29: [8],
            102: [8], 34: [34], 103: [11], 52: [11, 14, 15, 16], 53: [11], 54: [11], 45: [12, 13, 17, 18],
            49: [12, 13, 17, 18], 46: [14, 15, 16], 51: [16, 17, 19], 104: [16], 79: [19, 20],
            87: [19, 20], 86: [21, 22], 98: [25]}
MINES, VULTURE = 3, 2
SIEGED = {5: 30, 23: 25}     # 시즈 모드로 바꾸면 다른 유닛 번호가 된다. 능력치와 이름을 따로 넣어 줘야 한다
SIEGE_TIMES = 2              # 시즈 모드의 피해는 탱크 모드의 몇 배인가 (게임 기본값 30 -> 70 에 가깝다)

# 일꾼이 지을 수 있는 것과 먼저 있어야 하는 건물, 지을 수 있는 일꾼
BUILDS = {"Protoss Pylon": (None, "Protoss Probe"),
          "Protoss Photon Cannon": ("Protoss Forge", "Protoss Probe"),
          "Terran Missile Turret": ("Terran Engineering Bay", "Terran SCV")}
WORKERS = ("Protoss Probe", "Terran SCV", "Zerg Drone")
DEPOT = "Protoss Nexus"      # 커맨드 센터는 떠올라 버리고 해처리는 크립과 라바가 생긴다. 어느 일꾼이든 넥서스를 쓴다
# 플레이어마다 하나씩 쓰는 값. 이 맵에 나올 수 없는 건물의 죽음 수에 적는다.
SLOTS = {
    "on": "Terran Machine Shop", "bye": "Terran Comsat Station", "act": "Terran Nuclear Silo",
    "type": "Terran Control Tower", "clock": "Terran Covert Ops", "steps": "Terran Physics Lab",
    "roll": "Terran Science Facility", "tier": "Terran Academy", "owed": "Terran Starport",
    "aim": "Terran Factory", "think": "Terran Barracks", "won": "Terran Refinery",
    "end": "Terran Command Center",
    "over": "Terran Supply Depot",            # 판 전체의 값이라 마지막 컴퓨터의 칸(board)에만 적는다
}
# 벙커 대신 지킬 수 있는 건물. 테란의 다른 건물은 날아오르거나 위의 숫자 칸이고, 저그 건물은 체력이 저절로 차거나
# 라바와 크립을 만든다
CORES = ("Terran Bunker", "Protoss Pylon", "Protoss Gateway", "Protoss Robotics Facility", "Protoss Observatory",
         "Protoss Citadel of Adun", "Protoss Templar Archives", "Protoss Stargate", "Protoss Fleet Beacon",
         "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay")
HUES = "\x02\x03\x04\x06\x07"        # 글에 쓰는 색: 기본, 노랑, 흰색, 빨강, 초록
CRASHING = ("Zerg Lurker", "Infested Terran", "Zerg Scourge")
SIZES = (64, 96, 128, 192, 256)

def board(design: dict) -> str:
    """판 전체의 값을 적는 자리. 마지막 컴퓨터다. 게임은 P9~P12 의 Set Deaths 를 무시하고 읽으면 늘 0 이라 거기에는 못 적는다."""
    return f"Player {sum(design['players'].values())}"


# --- 형식 --------------------------------------------------------------------
# (칸, 꼴, 가장 작은 값, 가장 큰 값, 단위, 뜻). 칸의 [] 는 목록의 한 줄, * 는 마음대로 짓는 이름이다.
# 꼴 끝의 ? 는 빼도 되는 칸이다. 글과 목록은 값 대신 길이를 잰다.
FORMAT = [
    ("options", "칸?", 0, 0, "", "켤 선택 항목. 빼면 뼈대 그대로다. 칸은 \"선택 항목\" 절의 표에 있다"),
    ("concept", "글", 10, 200, "자", "플레이어가 처한 상황 한 문장. 맵에는 안 나온다"),
    ("dilemmas", "목록", 2, 4, "개", "계속 하게 되는 고민"),
    ("dilemmas[]", "글", 10, 300, "자", "무엇을 두고 고르며 결과가 언제 돌아오는지"),
    ("players", "칸", 0, 0, "", "자리. 둘을 더하면 방의 수(5~8)다"),
    ("players.humans", "정수", 1, 6, "명", "사람 자리. `rooms` 의 앞쪽을 쓴다"),
    ("players.computers", "정수", 2, 7, "명", "컴퓨터. `rooms` 의 뒤쪽을 쓴다"),
    ("map", "칸", 0, 0, "", "구도와 지형. 좌표는 모두 타일이고 왼쪽 위가 0, 0 이다"),
    ("map.size", "수 2개", 64, 256, "타일", "[폭, 높이]. 64, 96, 128, 192, 256 만 된다"),
    ("map.tileset", "정수", 0, 7, "번호", "타일셋. 2 는 쓸 수 없다"),
    ("map.base", "글", 1, 40, "", "못 걷는 바탕 지형 이름"),
    ("map.floor", "글", 1, 40, "", "비콘 자리와 업그레이드 마당의 바닥. 건물이 되는 지형"),
    ("map.layers", "목록", 1, 8, "개", "까는 차례. 첫 지형이 모든 땅에 먼저 깔린다"),
    ("map.layers[]", "글", 1, 40, "", "지형 이름"),
    ("map.field", "수 4개", 0, 256, "타일", "싸움터를 감싸는 네모 [왼쪽, 위, 폭, 높이]"),
    ("map.center", "수 3개", 0, 256, "타일", "가운데 [x, y, 크기]. 특별 영웅이 나오는 곳"),
    ("map.rooms", "목록", 5, 8, "개", "방마다 벙커 자리"),
    ("map.rooms[]", "수 2개", 0, 256, "타일", "[x, y]"),
    ("map.booths", "칸", 0, 0, "", "비콘 자리의 가운데"),
    ("map.booths.attack", "수 2개", 0, 256, "타일", "공격할 곳을 고르는 비콘들. 20x19칸을 쓴다"),
    ("map.booths.hero", "수 2개", 0, 256, "타일", "시민이 나오고 영웅을 뽑는 곳. 15x8칸"),
    ("map.booths.shop", "수 2개", 0, 256, "타일", "리셋과 시민 사기. 17x8칸"),
    ("map.yard", "수 4개", 0, 256, "타일", "업그레이드 마당 [왼쪽, 위, 폭, 높이]. 건물 하나에 5x4칸"),
    ("map.ground", "목록", 1, 80, "개", "지형을 그리는 차례. 뒤에 적은 것이 앞의 것을 덮는다"),
    ("map.ground[]", "칸", 0, 0, "", "도형 하나"),
    ("map.ground[].shape", "글", 1, 10, "", "`ellipse`, `box`, `path`, `ring` 가운데 하나"),
    ("map.ground[].terrain", "글/null", 1, 40, "", "지형 이름. `null` 이면 도려내 바탕을 드러낸다"),
    ("map.ground[].each", "글?", 4, 4, "", "`room` 이면 방마다 한 번씩, 방에서 가운데로 가는 방향에 맞춰 그린다"),
    ("map.ground[].at", "수 2개?", -99, 256, "타일", "가운데 (`path` 가 아닐 때)"),
    ("map.ground[].size", "수 2개?", .5, 256, "타일", "`ellipse`, `ring` 은 [가로, 세로] 반지름, `box` 는 [폭, 높이]"),
    ("map.ground[].points", "목록?", 2, 20, "개", "`path` 가 지나는 점"),
    ("map.ground[].points[]", "수 2개", -99, 256, "타일", "[x, y]. `each` 면 [방 0 ~ 가운데 1, 옆으로 벗어난 칸]"),
    ("map.ground[].width", "수?", 1, 60, "타일", "`path`, `ring` 의 폭"),
    ("map.ground[].rough", "수?", 0, 3, "타일", "가장자리를 구불구불하게 하는 정도. 빼면 0"),
    ("rules", "칸", 0, 0, "", "규칙의 숫자. 칸을 더하거나 뺄 수 없다"),
    ("rules.goal", "정수", 500, 20000, "킬", "먼저 채우면 이기는 킬. `tickets.every` 의 20~80배"),
    ("rules.spawn", "칸", 0, 0, "", "기본 유닛"),
    ("rules.spawn.seconds", "수", .8, 5, "초", "하나씩 끝없이 나오는 간격 (게임 속도 Fastest)"),
    ("rules.tickets", "칸", 0, 0, "", "킬로 받는 시민"),
    ("rules.tickets.every", "정수", 10, 500, "킬", "시민 하나를 받는 간격"),
    ("rules.tickets.bonus_every", "정수", 20, 5000, "킬", "더 받는 간격. `every` 의 배수"),
    ("rules.tickets.bonus", "정수", 0, 5, "명", "그때 더 받는 수"),
    ("rules.buy", "칸", 0, 0, "", "시민 사기"),
    ("rules.buy.price", "정수", 50, 5000, "미네랄", "시민 하나의 값"),
    ("rules.draw", "칸", 0, 0, "", "영웅 뽑기"),
    ("rules.draw.weights", "목록", 2, 4, "개", "등급마다 확률. 1등급부터, 합이 16"),
    ("rules.draw.weights[]", "정수", 1, 15, "/16", "16분의 몇"),
    ("rules.upgrade", "칸", 0, 0, "", "공격·방어 업그레이드. 3단계에서 시작한다"),
    ("rules.upgrade.levels", "정수", 1, 50, "단계", "더 올릴 수 있는 단계"),
    ("rules.upgrade.ore", "정수", 10, 2000, "미네랄", "첫 단계의 값. `step` 의 3배 이상"),
    ("rules.upgrade.step", "정수", 0, 500, "미네랄", "단계마다 오르는 값"),
    ("rules.computer", "칸", 0, 0, "", "컴퓨터"),
    ("rules.computer.think", "정수", 10, 180, "초", "갈 곳을 다시 고르는 간격"),
    ("units", "칸", 0, 0, "", "명단. 유닛 이름은 `splash-cli unit types` 의 영어 이름"),
    ("units.portrait", "글", 1, 40, "", "브리핑 얼굴로 쓸 영웅의 역할 이름"),
    ("units.squads", "이름표", 3, 12, "종", "기본 유닛. 역할 이름은 마음대로 짓는다"),
    ("units.squads.*", "칸", 0, 0, "", "기본 유닛 하나"),
    ("units.squads.*.unit", "글", 1, 60, "", "유닛"),
    ("units.squads.*.name", "글?", 1, 20, "자", "화면에 보일 이름. 빼면 `text.unit_names` 에서 찾는다"),
    ("units.squads.*.hp", "정수", 30, 1000, "체력", "`simulate.py --balance` 가 고른 값을 찾아 준다"),
    ("units.squads.*.armor", "정수", 0, 20, "방어", "3단계 업그레이드로 여기에 3 이 더해진다"),
    ("units.squads.*.damage", "정수", 1, 200, "피해", "한 번 때리는 피해. 여기에 `bonus` x 3 이 더해진다"),
    ("units.squads.*.bonus", "정수?", 0, 20, "피해", "업그레이드 한 단계에 오르는 피해. 빼면 1"),
    ("units.heroes", "이름표", 8, 32, "명", "영웅. 역할 이름은 마음대로 짓는다"),
    ("units.heroes.*", "칸", 0, 0, "", "영웅 하나"),
    ("units.heroes.*.tier", "정수", 1, 4, "등급", "1 이 흔하다. `weights` 의 순서와 같다"),
    ("units.heroes.*.draw", "참거짓?", 0, 0, "", "`false` 면 뽑기에 안 나오고 조합이나 특별 영웅으로만 얻는다"),
    ("units.heroes.*.unit", "글", 1, 60, "", "유닛"),
    ("units.heroes.*.name", "글?", 1, 20, "자", "화면에 보일 이름"),
    ("units.heroes.*.note", "글", 2, 60, "자", "무엇을 잘하는지. 뽑을 때 보인다"),
    ("units.heroes.*.energy", "참거짓?", 0, 0, "", "`true` 면 에너지를 계속 채운다"),
    ("units.heroes.*.hp", "정수", 100, 30000, "체력", ""),
    ("units.heroes.*.armor", "정수", 0, 60, "방어", ""),
    ("units.heroes.*.damage", "정수", 1, 3000, "피해", "탱크는 시즈 모드에서 두 배가 된다"),
    ("units.heroes.*.bonus", "정수?", 0, 200, "피해", "업그레이드 한 단계에 오르는 피해. 빼면 1"),
    ("units.merges", "목록", 1, 12, "개", "조합식"),
    ("units.merges[]", "칸", 0, 0, "", "조합 하나"),
    ("units.merges[].from", "이름표", 1, 4, "종", "재료 영웅의 역할과 수"),
    ("units.merges[].from.*", "정수", 1, 4, "명", "필요한 수"),
    ("units.merges[].to", "글", 1, 40, "", "나오는 영웅의 역할"),
    ("units.specials", "목록", 0, 6, "개", "킬이 차면 가운데에 나오는 영웅"),
    ("units.specials[]", "칸", 0, 0, "", "특별 영웅 하나"),
    ("units.specials[].kills", "정수", 10, 20000, "킬", "나오는 때. `goal` 보다 작다"),
    ("units.specials[].hero", "글", 1, 40, "", "영웅의 역할"),
    ("units.core", "칸", 0, 0, "", "지키는 건물. 부서지면 탈락"),
    ("units.core.unit", "글", 1, 60, "", "스스로 못 쏘는 건물"),
    ("units.core.name", "글?", 1, 20, "자", "이름"),
    ("units.core.hp", "정수", 2000, 200000, "체력", ""),
    ("units.core.armor", "정수", 0, 255, "방어", "기본 유닛의 피해보다 높이면 영웅이 있어야 부서진다"),
    ("units.chooser", "칸", 0, 0, "", "비콘에 올리는 유닛"),
    ("units.chooser.unit", "글", 1, 60, "", "공격하지 않는 유닛"),
    ("units.chooser.name", "글?", 1, 20, "자", "이름"),
    ("units.depot", "칸", 0, 0, "", "방에 놓는 넥서스와 미네랄 (사람 자리만)"),
    ("units.depot.patches", "정수", 2, 8, "덩이", "미네랄 덩이의 수"),
    ("units.depot.ore", "정수", 500, 50000, "미네랄", "한 덩이의 양"),
    ("units.build", "목록", 0, 3, "개", "일꾼이 지을 수 있는 건물"),
    ("units.build[]", "칸", 0, 0, "", "건물 하나"),
    ("units.build[].unit", "글", 1, 60, "", "`Protoss Pylon`, `Protoss Photon Cannon`, `Terran Missile Turret`"),
    ("units.build[].name", "글", 1, 20, "자", "이름"),
    ("units.build[].ore", "정수", 10, 5000, "미네랄", "값"),
    ("units.build[].hp", "정수", 50, 30000, "체력", ""),
    ("units.build[].armor", "정수", 0, 60, "방어", ""),
    ("units.build[].damage", "정수?", 1, 3000, "피해", "쏘는 건물만"),
    ("units.build[].bonus", "정수?", 0, 200, "피해", "빼면 1. 0 을 권한다"),
    ("text", "칸", 0, 0, "", "화면에 보이는 모든 글. 칸마다의 뜻은 글 표를 본다"),
    ("text.ranks", "목록", 2, 4, "개", "등급 이름. 낮은 것부터"),
    ("text.ranks[]", "글", 1, 10, "자", "등급 이름"),
    ("text.briefing", "목록", 3, 8, "개", "시작 전 안내"),
    ("text.briefing[]", "글", 5, 90, "자", "한 문장이나 두 문장"),
    ("text.tips", "목록", 3, 12, "개", "45초마다 하나씩 나오는 도움말"),
    ("text.tips[]", "글", 5, 90, "자", "한두 문장"),
    ("text.building_names", "이름표", 1, 20, "개", "넥서스와 업그레이드 건물의 이름. 무엇을 올리는지 적는다"),
    ("text.building_names.*", "글", 1, 30, "자", "그 건물의 이름"),
    ("text.unit_names", "이름표", 0, 60, "개", "`--unit` 으로 바꿀 때 쓸 이름"),
    ("text.unit_names.*", "글", 1, 20, "자", "그 유닛을 부르는 이름"),
]
# 글 칸과 꼭 들어가야 하는 값, 길이
TEXT = {
    "title": ((), 40), "description": (("goal",), 120), "people": ((), 12), "computers": ((), 12),
    "board": (("goal",), 24), "objectives": (("goal", "core", "every", "recipes"), 400),
    "recipe": (("parts", "to"), 40), "part": (("name", "count"), 30),
    "intro": (("core",), 110), "new_squad": (("name",), 60), "ticket": (("kills",), 80),
    "drawn": (("rank", "name", "note"), 60), "special": (("name",), 80), "merged": (("name",), 60),
    "no_money": (("price",), 80), "bought": ((), 60), "out_me": (("core",), 110), "out_other": (("player",), 60),
    "won": (("goal",), 60), "won_last": ((), 60), "lost": (("goal",), 110),
    "pad_attack": ((), 30), "pad_center": ((), 30), "pad_draw": ((), 30), "pad_reset": ((), 30),
    "pad_buy": (("price",), 40),
}
FORMAT += [(f"text.{slot}", "글", 1, size, "자", "들어갈 값: " + " ".join(f"`{{{v}}}`" for v in must) if must else "")
           for slot, (must, size) in TEXT.items()]


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다. problems 는 (종류, 설계의 칸, 까닭) 의 목록이다."""

    def __init__(self, problems):
        self.problems = [("입력", "", problems)] if isinstance(problems, str) else list(problems)
        super().__init__(self.report())

    def report(self) -> str:
        out = [f"고칠 것 {len(self.problems)}개"]
        for kind in dict.fromkeys(k for k, *_ in self.problems):
            out.append(f"[{kind}]")
            out += [f"  - {path + ': ' if path else ''}{why}" for k, path, why in self.problems if k == kind]
        return "\n".join(out)


class Problems(list):
    """문제를 모은다. need 는 조건이 맞았는지를 돌려주어 뒤의 검사를 건너뛸지 정하게 한다."""

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind

    def need(self, ok, path: str, why: str) -> bool:
        if not ok and (self.kind, path, why) not in self:
            self.append((self.kind, path, why))
        return bool(ok)


def fail(path: str, why: str):
    raise Refused([("입력", path, why)])


def load_json(path: str) -> dict:
    """JSON 을 읽는다. 같은 칸이 두 번 있으면 마지막 값만 남는 것을 막는다."""
    def once(pairs):
        keys = [k for k, _ in pairs]
        twice = sorted({k for k in keys if keys.count(k) > 1})
        if twice:
            raise Refused([("형식", ", ".join(twice), f"{path} 에 같은 칸이 한 묶음 안에 두 번 있습니다 "
                            f"(함께 있는 칸: {', '.join(dict.fromkeys(keys))}). 하나만 남기세요")])
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f, object_pairs_hook=once)
        except json.JSONDecodeError as e:
            raise Refused([("형식", f"{path} {e.lineno}번째 줄", f"JSON 이 아닙니다: {e.msg}")]) from None


def with_options(design: dict, path: str | None) -> dict:
    """설계에 선택 항목만 담은 파일을 얹는다."""
    if not path:
        return design
    more = load_json(path)
    if not isinstance(more, dict) or set(more) != {"options"}:
        fail(path, "options 칸 하나만 있어야 합니다")
    return {**design, **more}


def check_format(design) -> Problems:
    """칸의 이름, 꼴, 폭을 잰다. 모르는 칸은 말없이 버리지 않는다."""
    import grades
    import teams
    p = Problems("형식")
    table = {row[0]: row for row in [*FORMAT, *teams.FORMAT, *grades.FORMAT]}
    children: dict[str, dict[str, str]] = {}
    for path in table:
        if not path.endswith("[]"):
            head, _, tail = path.rpartition(".")
            children.setdefault(head, {})[tail] = path

    def number(v, whole=False):
        return isinstance(v, int if whole else (int, float)) and not isinstance(v, bool)

    def walk(value, spec, shown):
        _, kind, low, high, unit, _ = table[spec]
        kind = kind.rstrip("?")
        span = f"{low}~{high}{unit}"
        if kind == "글/null":
            if value is None:
                return
            kind = "글"
        if kind == "글":
            if p.need(isinstance(value, str) and value.strip(), shown, "비어 있지 않은 글이어야 합니다"):
                p.need(low <= len(value) <= high, shown, f"길이가 {len(value)}자입니다 ({span})")
        elif kind in ("정수", "수"):
            if p.need(number(value, kind == "정수"), shown, f"{kind}여야 합니다 (지금 {value!r})"):
                p.need(low <= value <= high, shown, f"{value} 는 폭을 벗어납니다 ({span})")
        elif kind == "참거짓":
            p.need(isinstance(value, bool), shown, "true 나 false 여야 합니다")
        elif kind.startswith("수 "):
            n = int(kind[2])
            if p.need(isinstance(value, list) and len(value) == n and all(map(number, value)), shown,
                      f"숫자 {n}개여야 합니다 (지금 {value!r})"):
                p.need(all(low <= v <= high for v in value), shown, f"{value} 는 폭을 벗어납니다 ({span})")
        elif kind == "목록":
            if p.need(isinstance(value, list), shown, "목록이어야 합니다"):
                p.need(low <= len(value) <= high, shown, f"{len(value)}개입니다 ({span})")
                for i, one in enumerate(value, 1):
                    walk(one, spec + "[]", f"{shown}[{i}]")
        elif p.need(isinstance(value, dict), shown, "{ } 로 묶은 칸이어야 합니다"):
            if kind == "이름표":
                p.need(low <= len(value) <= high, shown, f"{len(value)}개입니다 ({span})")
                for key, one in value.items():
                    walk(one, spec + ".*", f"{shown}.{key}")
            else:
                fields(value, spec, shown)

    def fields(value, spec, shown):
        want = children[spec]
        dot = shown + "." if shown else ""
        for key in value:
            if key not in want:
                near = difflib.get_close_matches(key, want, 1)
                p.need(False, dot + key, "모르는 칸입니다. " + (f"{near[0]} 을 잘못 적은 것인가요? " if near else "")
                       + "쓸 수 있는 칸: " + ", ".join(want))
        for key, path in want.items():
            if key in value:
                walk(value[key], path, dot + key)
            else:
                p.need(table[path][1].endswith("?"), dot + key, f"꼭 있어야 하는 칸입니다. {table[path][5]}")

    if p.need(isinstance(design, dict), "", "설계는 { } 로 묶은 JSON 이어야 합니다"):
        fields(design, "", "")
    return p


# --- 명단 ---------------------------------------------------------------------

def fighters(units: dict) -> dict:
    return {**units["squads"], **units["heroes"]}


def named(units: dict) -> dict:
    """이름과 능력치를 새로 붙이는 유닛 모두."""
    return {**fighters(units), "core": units["core"], "chooser": units["chooser"]}


def place_of(units: dict, role: str) -> str:
    """역할이 설계의 어느 칸인지."""
    return next((f"units.{g}.{role}" for g in ("squads", "heroes") if role in units[g]), f"units.{role}")


def drawable(units: dict, tier: int) -> list[str]:
    return [r for r, h in units["heroes"].items() if h["tier"] == tier and h.get("draw", True)]


def guns_of(stats: dict, uid: int) -> tuple[int | None, int | None]:
    """지상 무기와 공중 무기 번호. 탱크와 골리앗은 포탑 쪽에 달려 있다."""
    out = []
    for key in ("ground_weapon", "air_weapon"):
        found = None
        for n in (uid, stats[str(uid)]["subunit1"]):
            if found is None and str(n) in stats and stats[str(n)][key] < 130:
                found = stats[str(n)][key]
        out.append(found)
    return out[0], out[1]


def why_not(stats: dict, uid: int, part: str) -> str | None:
    """이 유닛을 이 자리(squads, heroes, core, chooser)에 못 쓰는 까닭."""
    import scmap
    row, (gun, _) = stats[str(uid)], guns_of(stats, uid)
    name, building = row["name"], bool(row["staredit_group"] & 0x10)
    if name in scmap.CRASHING_UNITS or row["invincible"]:
        return "더미 유닛입니다"
    if part == "core":
        if name not in CORES:
            return f"날아오르거나 공격하거나 레시피가 숫자를 세는 데 쓰는 건물일 수 있습니다. 쓸 수 있는 것: {', '.join(CORES)}"
        return None
    if building or row["speed"] == 0 or name.endswith("(Siege Mode)"):
        return "움직이지 못합니다"
    if part == "chooser":
        return "비콘에 올리는 유닛은 공격하지 않는 유닛이어야 합니다" if gun is not None else None
    if row["permanent_cloak"] or row["cloakable"] or "Dark Templar" in name:
        return "숨을 수 있는데 이 맵에는 탐지 수단이 없습니다"
    if name in CRASHING:
        return "명령 없이 나가 싸우지 못하거나 한 번 공격하면 사라집니다"
    if name in ("Zerg Broodling", "Protoss Scarab", "Protoss Interceptor", "Spider Mine"):
        return "잠깐 있다 사라지거나 혼자 움직이지 못합니다"
    if gun is None:
        return "지상을 때리는 무기가 없습니다"
    if row["flyer"] and part == "squads":
        return "기본 유닛은 지상 유닛이어야 합니다. 공중은 영웅만 됩니다"
    return None


def resolve(units: dict, stats: dict, p: Problems) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 적는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids, guns = {}, {}
    can_hit_air = 0
    for role, spec in named(units).items():
        name, at = spec["unit"], place_of(units, role)
        part = at.split(".")[1]
        if name not in by_name:
            near = difflib.get_close_matches(name, by_name, 3)
            p.need(False, at + ".unit", f"모르는 유닛입니다: {name}." + (f" 비슷한 이름: {', '.join(near)}" if near else ""))
            continue
        uid, (gun, flak) = by_name[name], guns_of(stats, by_name[name])
        why = why_not(stats, uid, part)
        p.need(not why, at + ".unit", f"{name} 은 쓸 수 없습니다. {why}")
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            p.need(False, at + ".unit", f"{place_of(units, other)} 와 같은 유닛({name})입니다. 이름과 능력치가 "
                   "종류마다 하나라 나눌 수 없습니다")
        elif part in ("squads", "heroes"):
            for g in {gun, flak} - {None}:
                p.need(g not in guns, at + ".unit", f"{guns.get(g)} 와 같은 무기를 씁니다. 피해가 무기마다 하나라 "
                       "따로 정할 수 없습니다")
                guns.setdefault(g, at)
            can_hit_air += part == "squads" and flak is not None
        ids[role] = uid
    if p:
        return ids
    flyers = [r for r in units["heroes"] if stats[str(ids[r])]["flyer"]]
    p.need(not flyers or 2 * can_hit_air >= len(units["squads"]), "units.squads",
           f"공중 영웅({', '.join(flyers)})이 있으면 기본 유닛의 절반은 공중을 때릴 수 있어야 합니다 "
           f"(지금 {len(units['squads'])}종 가운데 {can_hit_air}종)")
    p.need(not (MINES in open_techs(units, ids) and VULTURE in ids.values()), "units",
           "레이너 벌처가 마인을 쓰려면 마인을 열어야 하는데, 그러면 계속 나오는 기본 벌처도 마인을 세 개씩 깔아 "
           "맵이 마인으로 찹니다. 둘 중 하나를 다른 유닛으로 바꾸세요")
    return ids


def open_techs(units: dict, ids: dict) -> list[int]:
    """명단의 유닛이 원래 쓰는 기술. 이것만 열고, 회색으로 뜨지 않게 연구된 것으로 둔다."""
    return sorted({t for r in fighters(units) for t in OWN_TECH.get(ids[r], [])})


def upgrades(units: dict, stats: dict, ids: dict) -> dict[int, list[str]]:
    """명단의 유닛이 받는 공격·방어 업그레이드와 받는 역할."""
    out: dict[int, list[str]] = {}
    for role, spec in fighters(units).items():
        gun, flak = guns_of(stats, ids[role])
        body = stats[str(ids[role])]
        turret = stats.get(str(body["subunit1"]), body)
        found = {body["armor_upgrade"]}
        if spec.get("bonus", 1):
            for key, g in (("ground_dmg_upgrade", gun), ("air_dmg_upgrade", flak)):
                if g is not None:
                    found.add(body[key] if body[key] in LABS else turret[key])
        for up in found & set(LABS):
            out.setdefault(up, []).append(role)
    return dict(sorted(out.items()))


def bodies(units: dict, ids: dict) -> list[tuple[str, int, dict]]:
    """싸우는 유닛마다 (역할, 번호, 능력치). 시즈 모드는 따로 한 줄로 넣는다."""
    out = []
    for role, spec in fighters(units).items():
        out.append((role, ids[role], spec))
        if ids[role] in SIEGED:
            out.append((role, SIEGED[ids[role]], {**spec, "damage": spec["damage"] * SIEGE_TIMES,
                                                  "bonus": spec.get("bonus", 1) * SIEGE_TIMES}))
    return out


def yard_items(design: dict, stats: dict, ids: dict) -> list[str]:
    """사람마다 받는 업그레이드 건물. 전기가 필요한 건물은 파일런 바로 옆에 오게 줄을 세운다."""
    labs = list(dict.fromkeys(LABS[u] for u in upgrades(design["units"], stats, ids)))
    powered = [n for n in labs if n in POWERED]
    if powered:
        powered.insert(1, "Protoss Pylon")
    return powered + [n for n in labs if n not in POWERED]


# --- 조건 ---------------------------------------------------------------------

def booth_boxes(design: dict) -> dict[str, list[float]]:
    size = {"attack": (20, 19), "hero": (15, 8), "shop": (17, 8)}
    return {name: [x - size[name][0] / 2, y - size[name][1] / 2, *size[name]]
            for name, (x, y) in design["map"]["booths"].items()}


def check_layout(design: dict) -> Problems:
    p, plan = Problems("구도"), design["map"]
    seats = sum(design["players"].values())
    w, h = plan["size"]
    p.need(w in SIZES and h in SIZES, "map.size", f"{w}x{h} 는 게임의 표준 크기가 아닙니다. 폭과 높이는 "
           f"{', '.join(map(str, SIZES))} 가운데서 고르세요")
    p.need(plan["tileset"] != 2, "map.tileset", "installation 에는 건물을 지을 바닥이 없습니다")
    p.need(5 <= seats <= 8, "players", f"사람과 컴퓨터를 더하면 5~8이어야 난투가 됩니다 (지금 {seats})")
    p.need(len(plan["rooms"]) == seats, "map.rooms", f"방은 사람 + 컴퓨터만큼 {seats}개여야 합니다 "
           f"(지금 {len(plan['rooms'])}개)")
    fx, fy, fw, fh = plan["field"]
    p.need(fx + fw <= w and fy + fh <= h, "map.field", f"맵({w}x{h}) 밖으로 나갑니다")
    cx, cy, _ = plan["center"]
    for i, (x, y) in enumerate(plan["rooms"], 1):
        at = f"map.rooms[{i}]"
        p.need(fx + 6 <= x <= fx + fw - 6 and fy + 6 <= y <= fy + fh - 6, at, "map.field 의 가장자리에서 6칸 안쪽이어야 합니다")
        for j, (a, b) in enumerate(plan["rooms"][:i - 1], 1):
            d = math.hypot(a - x, b - y)
            p.need(d >= 18, at, f"{j}번 방과 {d:.0f}칸 떨어졌습니다. 18칸 이상 띄우세요")
        d = math.hypot(x - cx, y - cy)
        p.need(d >= 18, at, f"map.center 와 {d:.0f}칸 떨어졌습니다. 18칸 이상 띄우세요")
    boxes = {**{f"map.booths.{n}": b for n, b in booth_boxes(design).items()}, "map.yard": plan["yard"]}
    done = []
    for at, (x, y, bw, bh) in boxes.items():
        p.need(0 <= x and 0 <= y and x + bw <= w and y + bh <= h, at,
               f"왼쪽 {x:g}, 위 {y:g} 에서 {bw}x{bh}칸을 쓰므로 맵({w}x{h}) 밖으로 나갑니다")
        p.need(x >= fx + fw or x + bw <= fx or y >= fy + fh or y + bh <= fy, at, "map.field 와 겹칩니다")
        for other, (a, b, aw, ah) in done:
            p.need(x >= a + aw + 10 or a >= x + bw + 10 or y >= b + ah + 6 or b >= y + bh + 6, at,
                   f"{other} 와 붙어 있습니다. 지형 경계가 번지므로 옆으로 10칸이나 위아래로 6칸 띄우세요")
        done.append((at, (x, y, bw, bh)))
    for i, op in enumerate(plan["ground"], 1):
        at, shape = f"map.ground[{i}]", op["shape"]
        want = {"path": {"points", "width"}, "ring": {"at", "size", "width"}, "box": {"at", "size"},
                "ellipse": {"at", "size"}}
        if p.need(shape in want, at + ".shape", f"모르는 모양입니다: {shape} ({', '.join(want)})"):
            have = set(op) - {"shape", "terrain", "each", "rough"}
            p.need(have == want[shape], at, f"{shape} 는 {', '.join(sorted(want[shape]))} 를 씁니다 "
                   f"(지금 {', '.join(sorted(have)) or '없음'})")
        p.need(op.get("each", "room") == "room", at + ".each", 'each 는 "room" 만 됩니다')
        if op["terrain"]:
            p.need(op["terrain"] in plan["layers"], at + ".terrain", f"{op['terrain']} 가 map.layers 에 없습니다")
    p.need(plan["floor"] in plan["layers"], "map.floor", f"{plan['floor']} 가 map.layers 에 없습니다")
    return p


def check_rules(design: dict) -> Problems:
    p, rules, units = Problems("규칙과 조합"), design["rules"], design["units"]
    heroes, weights = units["heroes"], rules["draw"]["weights"]
    goal, every = rules["goal"], rules["tickets"]["every"]
    p.need(goal % every == 0 and 20 <= goal // every <= 80, "rules.goal",
           f"rules.tickets.every({every})의 20~80배여야 합니다 (지금 {goal / every:.1f}배). 이만큼 영웅을 뽑습니다")
    p.need(rules["tickets"]["bonus_every"] % every == 0, "rules.tickets.bonus_every", f"every({every})의 배수여야 합니다")
    up = rules["upgrade"]
    p.need(up["ore"] >= FIRST_LEVEL * up["step"], "rules.upgrade.ore",
           f"step({up['step']})의 {FIRST_LEVEL}배 이상이어야 합니다. 3단계에서 시작해 그만큼 이미 오른 값을 내기 때문입니다")
    p.need(sum(weights) == 16, "rules.draw.weights", f"합이 16 이어야 합니다 (지금 {sum(weights)})")
    for tier in range(1, 5):
        pool = drawable(units, tier)
        p.need(len(pool) <= 8, "units.heroes", f"{tier}등급에서 뽑을 영웅은 8명까지입니다 (지금 {len(pool)}명)")
        p.need(bool(pool) == (tier <= len(weights)), "units.heroes",
               f"rules.draw.weights 는 {len(weights)}등급까지인데 {tier}등급에서 뽑을 영웅이 {len(pool)}명입니다")
    pool = [r for r, h in heroes.items() if h.get("draw", True)]
    p.need(len(pool) >= 8, "units.heroes", f"뽑을 영웅이 8명은 되어야 뽑는 재미가 있습니다 (지금 {len(pool)}명)")
    p.need(units["portrait"] in heroes, "units.portrait", f"명단에 없는 영웅입니다: {units['portrait']}")

    def power(role):
        return heroes[role]["hp"] * heroes[role]["damage"]
    for i, m in enumerate(units["merges"], 1):
        at = f"units.merges[{i}]"
        lost = [r for r in [*m["from"], m["to"]] if r not in heroes]
        if p.need(not lost, at, f"명단에 없는 영웅입니다: {', '.join(lost)}"):
            p.need(sum(m["from"].values()) >= 2, at + ".from", "재료가 둘 이상이어야 합니다")
            p.need(m["to"] not in m["from"], at + ".to", "결과가 재료에도 들어 있습니다")
            p.need(power(m["to"]) > max(map(power, m["from"])), at + ".to",
                   f"{m['to']} 이 재료보다 약합니다 (체력 x 피해). hp 나 damage 를 올리세요")
    for i, s in enumerate(units["specials"], 1):
        at = f"units.specials[{i}]"
        p.need(s["hero"] in heroes, at + ".hero", f"명단에 없는 영웅입니다: {s['hero']}")
        p.need(s["kills"] < goal, at + ".kills", f"rules.goal({goal})보다 늦어서 볼 수 없습니다")
    reach = {*pool, *(m["to"] for m in units["merges"]), *(s["hero"] for s in units["specials"])}
    for role in heroes:
        p.need(role in reach, f"units.heroes.{role}", "draw 가 false 인데 조합이나 특별 영웅으로도 안 나옵니다")
    # 미네랄: 일꾼 영웅이 나와야 캐고, 캐야 업그레이드를 누를 수 있다
    workers = [r for r in pool if heroes[r]["unit"] in WORKERS]
    miss = 1 - sum(weights[heroes[r]["tier"] - 1] / 16 / len(drawable(units, heroes[r]["tier"]))
                   for r in workers if heroes[r]["tier"] <= len(weights))
    odds = 1 - miss ** (goal // every // 2)
    p.need(odds >= .8, "units.heroes", f"판의 절반까지 일꾼을 뽑을 확률이 {odds:.0%} 입니다 (80% 이상). 일꾼이 없으면 "
           f"미네랄이 없어 업그레이드를 못 합니다. {', '.join(WORKERS)} 가운데 하나를 1등급에 두세요")
    have = [b["unit"] for b in units["build"]]
    for i, b in enumerate(units["build"], 1):
        at = f"units.build[{i}].unit"
        p.need(b["unit"] != units["core"]["unit"], at, "units.core 와 같은 건물입니다. 하나 더 지으면 부서져도 탈락하지 않습니다")
        if p.need(b["unit"] in BUILDS, at, f"일꾼이 지을 수 있는 것은 {', '.join(BUILDS)} 입니다"):
            p.need(have.count(b["unit"]) == 1, at, f"{b['unit']} 이 두 번 있습니다. 능력치는 종류마다 하나입니다")
            worker = BUILDS[b["unit"]][1]
            p.need(worker in {heroes[r]["unit"] for r in workers}, at, f"지을 {worker} 가 뽑을 영웅에 없습니다")
            p.need(("damage" in b) == (b["unit"] != "Protoss Pylon"), at[:-5],
                   "쏘는 건물에만 damage 를 적습니다")
    p.need("Protoss Photon Cannon" not in have or "Protoss Pylon" in have, "units.build",
           "캐논을 지으려면 Protoss Pylon 도 넣어야 합니다")
    return p


def check_roster(design: dict, stats: dict) -> tuple[dict[str, int], Problems]:
    p, units, plan = Problems("유닛"), design["units"], design["map"]
    ids = resolve(units, stats, p)
    if p:
        return ids, p
    labs = {LABS[u] for u in upgrades(units, stats, ids)}
    for i, b in enumerate(units["build"], 1):
        lab = BUILDS.get(b["unit"], (None,))[0]
        p.need(lab is None or lab in labs, f"units.build[{i}].unit", f"먼저 {lab} 이 있어야 하는데, 이 건물에서 "
               "업그레이드하는 유닛이 명단에 없어 마당에 안 나옵니다")
    cols, items = int(plan["yard"][2] // 5), len(yard_items(design, stats, ids))
    if p.need(cols >= 3, "map.yard", "폭이 15칸 이상이어야 합니다"):
        tall = design["players"]["humans"] * math.ceil(items / cols) * 4
        p.need(tall <= plan["yard"][3], "map.yard", f"이 명단은 업그레이드 건물이 한 사람에 {items}개라 폭 "
               f"{plan['yard'][2]} 이면 높이가 {tall}칸은 되어야 합니다")
    return ids, p


def check_text(design: dict) -> Problems:
    p, text, units = Problems("글"), design["text"], design["units"]
    import teams
    common = {*values(design)}
    extra = {"recipe": {"parts", "to"}, "part": {"name", "count"}, "new_squad": {"name"}, "ticket": {"kills", "count"},
             "drawn": {"rank", "name", "note"}, "special": {"name", "kills"}, "merged": {"name"}, "out_other": {"player"}}
    import string
    lines = [(f"text.{slot}", text[slot], must, extra.get(slot, set())) for slot, (must, _) in TEXT.items()]
    lines += [(f"text.{part}[{i}]", line, (), set()) for part in ("briefing", "tips")
              for i, line in enumerate(text[part], 1)]
    import grades
    lines = teams.text_rows(design, lines) + grades.text_rows(design)
    for at, line, must, more in lines:
        try:
            used = {name for _, name, *_ in string.Formatter().parse(line) if name is not None}
        except ValueError:
            p.need(False, at, "중괄호 { } 의 짝이 맞지 않습니다")
            continue
        for v in must:
            p.need(v in used, at, f"{{{v}}} 를 넣어 꼭 알려야 합니다")
        for v in used - common - more:
            p.need(False, at, f"{{{v}}} 는 이 칸에서 쓸 수 없습니다. 쓸 수 있는 값: {', '.join(sorted(common | more))}")
        if at.rpartition(".")[2] != "title":
            odd = sorted({f"\\u{ord(c):04x}" for c in line if c < " " and c not in "\n" + HUES})
            p.need(not odd, at, f"안 쓰는 색 {', '.join(odd)} 이 있습니다. 02 기본, 03 노랑, 04 흰색, 06 빨강, 07 초록만 씁니다")
        if at in ("text.objectives", "options.teams.text.objectives"):
            p.need(all(c in line for c in "\x03\x06\x07"), at, "색이 모자랍니다. 제목은 \\u0003(노랑), 이기는 조건은 "
                   "\\u0007(초록), 지는 조건은 \\u0006(빨강)으로 칠하고 \\u0002 로 돌아오세요")
    tiers = max(h["tier"] for h in units["heroes"].values())
    p.need(len(text["ranks"]) >= tiers, "text.ranks", f"{tiers}등급까지 이름을 적으세요")
    names = show_names(design)
    names.update({f"build {b['unit']}": b["name"] for b in units["build"]})
    for name in {n for n in names.values() if list(names.values()).count(n) > 1}:
        p.need(False, "units", f"이름 '{name}' 을 둘 이상이 씁니다")

    def hunt(node, at):
        if isinstance(node, str):
            for bad in ("을(를)", "이(가)", "은(는)", "와(과)", "으로(로)"):
                p.need(bad not in node, at, f"{bad} 를 쓰지 않습니다. 조사가 필요 없게 고쳐 쓰세요")
        elif isinstance(node, (dict, list)):
            for k, v in node.items() if isinstance(node, dict) else enumerate(node, 1):
                hunt(v, f"{at}.{k}" if isinstance(node, dict) else f"{at}[{k}]")
    hunt({k: v for k, v in text.items() if k not in teams.again(design)}, "text")
    hunt(units, "units")
    hunt(design.get("options", {}), "options")
    return p


def dress(design: dict) -> dict:
    """켠 선택 항목의 글과 수치를 뼈대의 자리에 넣은 설계. 다 꺼져 있으면 받은 것을 그대로 돌려준다. 두 번 불러도 같다."""
    import grades
    import teams
    return design if (grades.spec(design) or {}).get("dressed") else grades.dress(teams.dress(design))


def check(design: dict, stats: dict) -> tuple[dict[str, int], list]:
    """맵을 짓지 않고 잴 수 있는 것 모두. 형식이 틀리면 거기서 멈춘다."""
    p = check_format(design)
    if p:
        raise Refused(p)
    import grades
    import teams
    team = teams.check(design)
    design = dress(design)                  # 켠 선택 항목의 글과 수치를 넣은 채로 본다
    ids, roster = check_roster(design, stats)
    grade = grades.check(design, stats, ids)
    text = check_text(design)
    if len(ids) == len(named(design["units"])):
        built = {b["unit"] for b in design["units"]["build"]}
        for unit in dict.fromkeys((DEPOT, *yard_items(design, stats, ids))):
            text.need(unit in built or unit in design["text"]["building_names"], f"text.building_names.{unit}",
                      "맵에 놓이는 건물입니다. 이름을 지어 무엇을 하는 건물인지 알리세요")
    return ids, [*check_layout(design), *([] if team else check_rules(design)), *roster, *text, *team, *grade]


# --- 설계에서 뽑는 값 -----------------------------------------------------------

def show_names(design: dict) -> dict[str, str]:
    """역할마다 화면에 보일 이름. --unit 으로 바꾼 역할은 unit_names 에서 찾는다."""
    table = design["text"]["unit_names"]
    return {role: spec.get("name") or table.get(spec["unit"], spec["unit"].split(" (")[0])
            for role, spec in named(design["units"]).items()}


def values(design: dict) -> dict:
    """모든 글에서 쓸 수 있는 자리표."""
    import grades
    import teams
    text, rules, names = design["text"], design["rules"], show_names(design)
    out = {"goal": rules["goal"], "every": rules["tickets"]["every"], "price": rules["buy"]["price"],
           "bonus": rules["tickets"]["bonus_every"], "core": names["core"], "chooser": names["chooser"]}
    try:
        out["recipes"] = "\n".join(text["recipe"].format(
            parts=" + ".join(text["part"].format(name=names[r], count=n) for r, n in m["from"].items()),
            to=names[m["to"]]) for m in design["units"]["merges"])
    except (KeyError, ValueError, IndexError):       # 틀린 자리표는 check_text 가 알린다
        out["recipes"] = ""
    return {**out, **teams.fill(design), **grades.fill(design)}


def apply_units(design: dict, pairs: list[str]) -> dict:
    """--unit 역할=유닛. 체력과 피해는 그 역할의 값을 이어받고 이름은 unit_names 에서 찾는다."""
    wrong = check_format(design) if pairs else []
    if wrong:
        raise Refused(wrong)
    design = copy.deepcopy(design)
    units = design["units"]
    for pair in pairs:
        role, sep, name = pair.partition("=")
        spot = next((units[g][role] for g in ("squads", "heroes") if role in units[g]),
                    units[role] if role in ("core", "chooser") else None)
        if not sep or spot is None:
            fail(f"--unit {pair}", "역할=유닛 꼴이어야 합니다. 역할: " + ", ".join(named(units)))
        spot["unit"] = name.strip()
        spot.pop("name", None)
    return design


def format_table(rows=None) -> str:
    """NOTES.md 에 넣는 형식 표. rows 를 안 주면 뼈대의 표다."""
    out = ["| 칸 | 꼴 | 폭 | 빼도 되나 | 뜻 |", "|---|---|---|---|---|"]
    for path, kind, low, high, unit, note in FORMAT if rows is None else rows:
        span = "" if low == high == 0 else f"{low}~{high} {unit}".strip()
        out.append(f"| `{path}` | {kind.rstrip('?')} | {span} | {'예' if kind.endswith('?') else ''} | {note} |")
    return "\n".join(out)


if __name__ == "__main__":
    import grades
    import teams
    print(format_table(), format_table(teams.FORMAT), format_table(grades.FORMAT), sep="\n\n")
