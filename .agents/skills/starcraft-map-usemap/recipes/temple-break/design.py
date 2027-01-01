"""설계 파일의 형식과, 맵을 짓지 않고도 알 수 있는 잘못.

    python3 design.py            # 형식 표를 낸다 (NOTES.md 의 "설계 칸" 과 같다)

잘못은 하나에서 멈추지 않고 모두 모아 (칸, 까닭) 으로 돌려준다.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402
import unit_facts  # noqa: E402

FPS = 23.81                        # Fastest 의 1초
BEAT = .5                          # 박자 하나의 초. 모든 시간은 박자로 센다
CYCLE = 2 / FPS                    # 하이퍼 트리거가 있을 때 트리거 한 바퀴의 초
HUES = "\x02\x03\x04\x06\x07"

# 사람이 손으로 기술을 써야 싸우는 유닛. 컴퓨터는 트리거로 기술을 못 쓰니 이것이 든 부대를 안 고른다
BY_HAND = {"Protoss High Templar", "Protoss Dark Archon", "Zerg Defiler", "Zerg Queen", "Zerg Lurker", "Terran Science Vessel",
           "Protoss Reaver", "Infested Terran", "Terran Ghost", "Protoss Arbiter"}
CASTS = {"Protoss High Templar", "Tassadar (Templar)", "Protoss Reaver", "Warbringer (Reaver)", "Protoss Carrier", "Gantrithor (Carrier)"}     # 무기는 없지만 싸울 수 있다
WALKER_FIX = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}
CRITTERS = {"Rhynadon (Badlands Critter)", "Bengalaas (Jungle Critter)", "Scantid (Desert Critter)", "Kakaru (Twilight Critter)", "Ragnasaur (Ashworld Critter)", "Ursadon (Ice World Critter)"}
GAS_LABELS = (222, 223, 224, 225, 226, 227)          # 값표로 세우는 가스통. 값마다 하나씩 이름을 붙인다
BEACONS = ("Zerg Beacon", "Terran Beacon", "Protoss Beacon", "Zerg Flag Beacon", "Terran Flag Beacon", "Protoss Flag Beacon")

# 칸, 꼴, 꼭 있어야 하는가, 뜻. [] 는 목록의 한 줄, * 는 스스로 짓는 이름
FORMAT = [
    ("concept", "글", 1, "컨셉 한 문장. 맵에는 안 나온다"),
    ("dilemmas", "글들", 1, "플레이어가 계속 하는 고민 2~3개"),
    ("title", "글", 1, "맵 이름"),
    ("about", "글", 1, "맵 설명"),
    ("land.size", "수 2개", 1, "맵의 가로, 세로 타일. 64·96·128·192·256"),
    ("land.tileset", "수", 1, "타일셋 0~7"),
    ("land.base", "글", 1, "맨 처음 온통 까는 지형"),
    ("land.field", "수 4개", 1, "싸움터를 감싸는 네모 [왼쪽, 위, 폭, 높이]"),
    ("land.turn", "글", 1, "다른 팀 자리를 만드는 법. x 좌우 뒤집기, y 위아래 뒤집기, half 반 바퀴, cross 네 귀퉁이(4팀), quarter 반의 반 바퀴(4팀, 정사각 싸움터)"),
    ("land.paint", "목록", 1, "지형을 칠하는 차례. 뒤에 적은 것이 덮는다"),
    ("land.paint[].shape", "글", 1, "box, ellipse, diamond, path, ring, wall"),
    ("land.paint[].terrain", "글", 0, "지형 이름이나 없음(검은 칸). wall 이면 안 적는다"),
    ("land.paint[].tile", "참거짓", 1, "참이면 타일을 네모로 깔고(rect), 거짓이면 이어지는 지형으로 깐다(isom)"),
    ("land.paint[].each", "참거짓", 1, "참이면 팀마다 한 번씩 돌려 칠한다. 1팀 자리로 적는다"),
    ("land.paint[].at", "수 2개", 0, "가운데"),
    ("land.paint[].size", "수 2개", 0, "box 는 폭과 높이, ellipse·diamond·ring 은 반지름 둘"),
    ("land.paint[].points", "목록", 0, "path 가 지나는 점"),
    ("land.paint[].width", "수", 0, "path, ring 의 폭"),
    ("land.paint[].rough", "수", 0, "가장자리를 구불구불하게 하는 정도 0~3"),
    ("land.doodads", "수", 1, "싸움터에 흩을 장식의 수 0~80. 하나에 0.3초쯤 걸리니 다듬는 동안은 0 으로 둔다. 네모로 깐 바닥에는 안 놓는다"),
    ("land.seed", "수", 1, "그림과 장식을 뽑는 씨앗"),
    ("land.place.core", "수 2개", 1, "1팀의 마지막 건물"),
    ("land.place.home", "수 2개", 1, "1팀의 부대가 나오는 곳. 둘레 5칸이 비어야 한다. 마지막 건물 뒤 구석에 두면 치러 온 쪽이 건물에 닿아 판이 잘 끝난다"),
    ("land.place.scrap", "수 2개", 1, "들어간 내 부대가 죽는 비콘. 지나다니는 길을 피한다"),
    ("land.place.altar", "수 2개", 0, "유닛을 합치는 비콘. merges 가 있으면 꼭"),
    ("land.place.fronts.*", "목록", 0, "먼저 부술 건물의 자리들. 이름은 break.fronts 와 같다"),
    ("land.lanes", "목록", 1, "컴퓨터가 지나갈 갈림길의 가운데 점들 1~4개. 온 맵이 함께 쓴다"),
    ("land.lobby", "목록", 1, "고르는 방과 업그레이드 마당이 들어갈 네모들 [왼쪽, 위, 폭, 높이]. 방은 여기에 차례로 들어간다"),
    ("land.lobby_base", "글", 1, "방 바깥의 지형. 못 걷는 지형이나 없음"),
    ("land.room_floor", "글들", 1, "방 바닥. 여러 개면 방의 단계마다 돌아가며 쓴다"),
    ("land.room_shape", "글", 1, "rows 위아래 두 줄, line 한 줄, ring 네 벽을 두른다"),
    ("teams", "목록", 1, "팀 2~4개"),
    ("teams[].name", "글", 1, "팀 이름. 실제 구단 이름은 안 쓴다"),
    ("teams[].humans", "수", 1, "사람 자리"),
    ("teams[].computers", "수", 1, "컴퓨터 자리. 0 이면 사람만 논다(원본 4대4). 팀마다 같은 수. 1 이상이면 그 컴퓨터가 건물 주인이 된다. 사람까지 모두 더해 8 이하"),
    ("fill", "글", 1, "none 컴퓨터는 안 싸운다(원본. 컴퓨터가 없으면 꼭 이것). empty 컴퓨터가 빈자리 몫만 싸운다. always 빈자리가 없어도 컴퓨터마다 한 자리 몫을 싸운다"),
    ("break.core", "칸", 1, "마지막 건물"),
    ("break.core.unit", "유닛", 1, "건물"),
    ("break.core.hp", "수", 1, "체력"),
    ("break.core.shields", "수", 1, "실드"),
    ("break.core.armor", "수", 1, "방어력"),
    ("break.fronts.*", "칸", 0, "먼저 부술 건물 무리. 없으면 바로 마지막 건물을 친다. 여러 무리를 섞어도 된다"),
    ("break.fronts.*.unit", "유닛", 1, "건물. 성큰처럼 쏘는 건물이면 문지기가 된다"),
    ("break.fronts.*.hp", "수", 1, "체력"),
    ("break.fronts.*.shields", "수", 1, "실드"),
    ("break.fronts.*.armor", "수", 1, "방어력"),
    ("break.fronts.*.damage", "수", 0, "쏘는 건물의 피해"),
    ("break.fronts.*.outpost", "참거짓", 1, "참이면 자리마다 하나씩인 전진기지다. 살아 있으면 그 자리 부대가 거기서 나온다"),
    ("break.fronts.*.points", "수", 1, "부순 쪽이 받는 점수"),
    ("break.fronts.*.points_to", "글", 1, "team 적 팀 모두, there 그 자리에 부대가 있던 사람만"),
    ("break.need", "수", 0, "앞 건물을 몇 채 부수면 마지막 건물을 칠 수 있나. fronts 가 있으면 꼭"),
    ("squads.*", "칸", 1, "비콘 하나에서 나오는 부대"),
    ("squads.*.name", "글", 1, "부대 이름"),
    ("squads.*.units", "이름표", 0, "{유닛: 수}. any 와 둘 가운데 하나"),
    ("squads.*.any", "목록", 0, "랜덤. [[몫, {유닛: 수}], ...]. 몫을 더하면 8"),
    ("squads.*.show", "유닛", 0, "any 를 적으면 꼭. 랜덤 비콘 옆에 세울 견본. 클릭하면 부대 이름이 뜬다"),
    ("squads.*.gas", "수", 1, "드는 가스. 0 이면 공짜"),
    ("squads.*.computer", "참거짓", 0, "컴퓨터가 싸우는 맵이면 꼭. 컴퓨터도 고르는가. 기술을 손으로 써야 하는 부대는 거짓"),
    ("rooms.*", "글들", 1, "방 하나에 놓을 squads 의 이름들 3~14개"),
    ("styles", "목록", 1, "처음에 고르는 것(경기 방식, 종족). 하나뿐이면 고르는 때가 없다"),
    ("styles[].name", "글", 1, "이름. 실제 선수 이름은 안 쓴다"),
    ("styles[].note", "글", 1, "어떻게 싸우는지"),
    ("styles[].show", "유닛", 1, "고르는 비콘 옆에 세울 견본. 클릭하면 방식 이름이 뜨므로 이 맵의 다른 데에 안 나오는 유닛"),
    ("styles[].rooms", "글들", 1, "단계마다 쓰는 방. 방식마다 같은 수"),
    ("styles[].help", "글", 0, "이 방식이 쓰는 지원 방(helps 의 이름). 가스가 있는 맵이면 꼭"),
    ("helps.*", "목록", 0, "지원 방. 지원병 하나가 늘 서 있고, 비콘에 올리면 싸우는 중에도 가스를 내고 유닛이 더 나온다. 가스가 있는 원본에 모두 있다"),
    ("helps.*[].name", "글", 1, "이름"),
    ("helps.*[].note", "글", 1, "무엇에 쓰는 유닛인지. 첫 부대가 나갈 때 뜨는 목록에 나온다"),
    ("helps.*[].units", "이름표", 1, "{유닛: 수}"),
    ("helps.*[].gas", "수", 1, "드는 가스"),
    ("start.count", "수", 1, "처음에 한 번에 고르는 수(물량)"),
    ("start.max", "수", 1, "물량의 끝 1~12"),
    ("start.respawn", "수", 0, "부대가 다 죽고 다시 짜기까지 초. 안 적으면 원본처럼 바로 다시 짠다"),
    ("late.minutes", "수", 0, "원본에 없는 선택 항목. 이때부터 후반이라 다시 짜는 데 시간이 걸린다. 안 적으면 늘 바로 다시 짠다"),
    ("late.respawn", "수", 0, "후반에 부대가 다 죽고 다시 짜기까지 초. 길수록 이긴 쪽이 건물을 칠 틈이 는다"),
    ("gas.start", "수", 0, "처음 가스. gas 칸을 안 적으면 가스가 없는 맵이다"),
    ("gas.seconds", "수", 0, "가스가 들어오는 간격 초"),
    ("gas.steps", "목록", 0, "[들어오는 양, 최대] 의 차례. gas 를 고를 때마다 다음 줄이 된다"),
    ("halls.*", "칸", 1, "점수로 받은 표를 올려 하나를 고르는 방"),
    ("halls.*.name", "글", 1, "이름"),
    ("halls.*.pads", "목록", 1, "고를 것 2~14개"),
    ("halls.*.pads[].name", "글", 1, "이름"),
    ("halls.*.pads[].note", "글", 0, "고르면 무엇이 좋아지나. 유닛을 받는 것이 아니면 꼭. 고르기 전에 뜨는 목록에 나온다"),
    ("halls.*.pads[].show", "유닛", 0, "비콘 옆 견본. 유닛을 받는 비콘은 그 유닛이 서므로 안 적는다. 나머지는 꼭. 클릭하면 name 이 뜨므로 이 맵의 다른 데에 안 나오는 유닛"),
    ("halls.*.pads[].gives", "이름표", 1, "count 물량, room 다음 방, gas 가스 단계, ore 업그레이드 돈, heal 우리 마지막 건물 체력을 이 퍼센트로, units {유닛: 수}"),
    ("levels", "목록", 1, "점수를 모을 때마다 받는 것의 차례"),
    ("levels[].points", "수", 1, "이만큼 모으면 오른다. 쓴 점수는 빠진다"),
    ("levels[].times", "수", 1, "이 줄을 몇 번 되풀이하나"),
    ("levels[].halls", "글들", 1, "표를 하나씩 받을 halls 의 이름들"),
    ("levels[].gives", "이름표", 0, "고르지 않고 바로 받는 것"),
    ("merges", "목록", 0, "같은 유닛을 altar 비콘에 모으면 바뀐다"),
    ("merges[].from", "유닛", 1, "재료"),
    ("merges[].count", "수", 1, "몇 기"),
    ("merges[].to", "유닛", 1, "바뀌는 것"),
    ("bounty", "목록", 0, "잡으면 점수를 주는 중립 동물. 동물마다 한 사람이 한 번씩 받는다"),
    ("bounty[].unit", "유닛", 1, "동물"),
    ("bounty[].at", "수 2개", 1, "자리"),
    ("bounty[].points", "수", 1, "점수"),
    ("upgrade.levels", "수", 0, "공격·방어·실드를 몇 단계까지 올리나. 안 적으면 원본처럼 255. 0 이면 업그레이드가 없다. 1~254 로 낮추려면 why 를 적는다"),
    ("upgrade.start", "수", 0, "몇 단계에서 시작하나. 안 적으면 0. 높이려면 why 를 적는다. 요구 건물은 저절로 놓이니 그것은 까닭이 안 된다"),
    ("upgrade.why", "글", 0, "최대를 낮추거나 시작을 높인 까닭. 사용자가 한 말이나, 그래야 놀이가 되는 이유"),
    ("upgrade.ore", "수", 1, "첫 단계 값"),
    ("upgrade.step", "수", 1, "단계마다 더 드는 값. 원본은 첫 값 100 에 50 씩"),
    ("crew.drafter", "유닛", 1, "부대를 고르는 유닛(시민)"),
    ("crew.token", "유닛", 1, "점수로 받는 표. 마지막 두 유닛은 달라야 한다"),
    ("crew.helper", "유닛", 0, "지원 방에 늘 서 있는 지원병. 죽지 않는다. helps 가 있으면 꼭"),
    ("crew.eye", "유닛", 0, "다크 템플러처럼 숨는 견본이 보이게 방에 띄워 두는 디텍터. 안 적으면 옵저버. 숨는 견본이 없으면 안 나온다"),
    ("crew.pads.squad", "유닛", 1, "부대 비콘"),
    ("crew.pads.hall", "유닛", 1, "그 밖의 고르는 비콘"),
    ("crew.pads.scrap", "유닛", 1, "부대를 버리는 비콘"),
    ("crew.pads.altar", "유닛", 0, "합치는 비콘"),
    ("computer.level", "글", 2, "쉬움, 보통, 어려움, 아주 어려움. 모의가 이 말에 맞는지 본다"),
    ("computer.smart", "수", 2, "상대 조합을 보고 고르는 몫 0~1"),
    ("computer.delay", "수", 2, "다 죽고 다시 짜기까지 더 쉬는 초"),
    ("computer.gather", "수", 2, "나온 부대가 모이는 초"),
    ("computer.think", "수", 2, "명령을 다시 내리는 간격 초 3~12"),
    ("computer.defend", "수", 2, "우리 건물 둘레에 적이 이만큼 오면 막으러 간다. 맡은 자리 수만큼 곱한다"),
    ("computer.retreat", "목록", 2, "[남은 내 부대, 앞의 적] 이면 한 번 물러난다. 맡은 자리가 여럿이면 자리 수만큼 곱한다. 비우면 안 물러난다"),
    ("computer.hold", "수", 2, "물러나 지키는 초"),
    ("computer.regroup", "수", 2, "컴퓨터 하나가 두 자리 넘게 맡을 때, 자리마다 이만큼 이하로 남으면 다시 짠다 0~8. 0 이면 모두 죽어야 한다"),
    ("computer.extra", "수", 2, "한 번에 더 고르는 수. 아주 어렵게 할 때만"),
    ("computer.scout", "유닛", 0, "부대마다 따라다니는 디텍터. 숨는 부대가 있으면 꼭"),
    ("team_units", "목록", 0, "팀마다 더 세울 것. 1팀 자리로 적는다"),
    ("team_units[].unit", "유닛", 1, "건물. 숨은 유닛을 봐야 하면 터렛"),
    ("team_units[].at", "수 2개", 1, "자리"),
    ("team_units[].invincible", "참거짓", 1, "무적인가"),
    ("stats.*", "칸", 0, "능력치를 바꿀 유닛. hp, shields, armor, damage 가운데 바꿀 것만"),
    ("names.*", "글", 1, "맵에 나오는 모든 유닛과 건물의 한국어 이름"),
    ("text.goal", "글", 1, "임무 목표. {core} {need} {fronts} 를 쓸 수 있다"),
    ("text.briefing", "글들", 1, "브리핑"),
    ("text.start", "글", 1, "처음 글. {team} 을 쓸 수 있다"),
    ("text.pick_style", "글", 0, "방식을 고르라는 글. styles 가 둘 이상이면 꼭"),
    ("text.styled", "글", 0, "방식을 골랐을 때. {name} {note}"),
    ("text.draft", "글", 1, "부대를 짜라는 글. {count}"),
    ("text.late", "글", 0, "후반이 될 때. {seconds}"),
    ("text.go", "글", 1, "부대가 나왔을 때. {name}"),
    ("text.help", "글", 0, "첫 부대가 나갈 때 지원 방을 알려 주는 글. 바로 아래에 부를 것의 목록이 붙는다"),
    ("text.alone", "글", 0, "컴퓨터가 없는 맵에서 상대 팀에 아무도 없을 때. {team}"),
    ("text.level", "글", 1, "점수가 차서 표를 받을 때. {hall}"),
    ("text.left", "글", 1, "표가 남았는데 부대를 짤 때. {hall}. 바로 아래에 고를 것의 목록이 붙는다"),
    ("text.ore", "글", 0, "업그레이드 돈을 받을 때. 바로 아래에 공방마다 어느 유닛이 세지는지 붙는다"),
    ("text.room", "글", 0, "새 방이 열릴 때"),
    ("text.got", "글", 1, "표로 골랐을 때. {name}"),
    ("text.full", "글", 1, "더 못 올릴 때. {name}"),
    ("text.scrapped", "글", 1, "부대를 버렸을 때"),
    ("text.front", "글", 0, "앞 건물이 부서질 때. {team} {name}"),
    ("text.points", "글", 0, "점수를 받을 때. {points}"),
    ("text.unlocked", "글", 0, "마지막 건물을 칠 수 있게 될 때. {team} {core}"),
    ("text.merged", "글", 0, "합쳤을 때. {name}"),
    ("text.bounty", "글", 0, "동물을 잡았을 때. {name} {points}"),
    ("text.seat", "글", 2, "사람이 나가 컴퓨터가 맡을 때. {seat}"),
    ("text.out", "글", 1, "한 팀이 졌을 때. {team}"),
    ("text.win", "글", 1, "이겼을 때"),
    ("text.lose", "글", 1, "졌을 때"),
    ("text.board", "글", 1, "순위표 제목. 레벨이 보인다"),
    ("text.tips", "글들", 1, "도중에 한 번씩 뜨는 도움말. 없으면 []"),
    ("allow", "이름표", 0, "사용자가 일부러 바란 것 {검사 이름: 까닭}. alike 예시와 닮음, level 난이도, squads 부대 균형, length 판 길이"),
    ("humans_scale", "참거짓", 0, "켜면 혼자일 때 처음 물량이 하나 는다. 사용자가 바랄 때만"),
    ("minutes", "수 2개", 1, "바라는 한 판 길이 분 [짧으면, 길면]"),
]
GIVES = ("count", "room", "gas", "ore", "heal", "units")
WORKERS = ("Terran SCV", "Zerg Drone", "Protoss Probe")          # 원본은 일꾼만 남아도 전멸로 친다
NOBODY = {"extra": 0, "smart": 0, "delay": 0, "regroup": 0, "scout": None, "retreat": []}       # 컴퓨터가 안 싸우는 맵
LEVELS = {"쉬움": (.6, 1.0), "보통": (.35, .8), "어려움": (.15, .6), "아주 어려움": (.0, .4)}       # 사람 팀이 이기는 몫의 폭


class Bad(list):
    """(칸, 까닭) 을 모은다."""

    def need(self, ok, at, why):
        if not ok:
            self.append((at, why))
        return bool(ok)

    def tell(self):
        return "\n".join(f"  - {at}: {why}" for at, why in self)


class Refused(ValueError):
    def __init__(self, bad):
        self.bad = bad
        super().__init__(f"고칠 것 {len(bad)}가지\n{bad.tell()}")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


_STATS = None


def stats():
    """유닛 이름 → 게임의 능력치. 번호는 id 에 넣는다."""
    global _STATS
    if _STATS is None:
        out = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
        _STATS = {}
        for n, row in json.loads(out.stdout).items():
            row["id"] = int(n)
            _STATS.setdefault(row["name"], row)
        _STATS["_by_id"] = {v["id"]: v for v in _STATS.values()}
    return _STATS


def gun(name, air=False, siege=False):
    """(피해, 업그레이드분, 몇 번, 간격, 사거리, 꼴, 무기 번호, 안쪽·가운데·바깥 폭발, 업그레이드) 또는 None. 포탑이 따로인 유닛은 포탑의 것이다."""
    s = stats()
    if siege:
        name = WALKER_FIX.get(name, name)
    row, side = s[name], "air" if air else "ground"
    for r in (row, s["_by_id"].get(row["subunit1"])):
        if r and r[side + "_weapon"] < 130 and r[side + "_hits"]:
            cool = r.get(side + "_cooldown") or r["ground_cooldown"] or 22
            return (r[side + "_damage"], r[side + "_bonus"], r[side + "_hits"] * r[side + "_dmg_factor"], cool, r[side + "_range"], r[side + "_dmg_type"], r[side + "_weapon"],
                    (r["splash_inner"], r["splash_medium"], r["splash_outer"]), r[side + "_dmg_upgrade"])
    return None


def fights(name):
    return bool(gun(name) or gun(name, True) or name in CASTS)


def hits_ground(name):
    return bool(gun(name) or name in CASTS)


def foe(d):
    """컴퓨터 칸. 컴퓨터가 안 싸우는 맵이면 빈 값."""
    return d["computer"] if battles(d) else NOBODY


def battles(d):
    """컴퓨터가 싸우는 맵인가."""
    return d.get("fill") != "none"


def eye(d):
    """숨는 견본을 비추는 디텍터."""
    return d["crew"].get("eye", "Protoss Observer")


def respawn(d):
    return d["start"].get("respawn", 0)


def mixes(squad):
    """부대 하나에서 나올 수 있는 [(몫, {유닛: 수})]."""
    return [(w, u) for w, u in squad["any"]] if "any" in squad else [(8, squad["units"])]


# ------------------------------------------------------------------ 자리

class Seats:
    """팀마다 사람 자리와 컴퓨터 자리. 사람이 앞 번호, 컴퓨터가 뒤 번호를 쓴다."""

    def __init__(self, d):
        self.people, self.bots, self.team = [], [], {}
        n = 0
        for t, one in enumerate(d["teams"]):
            for _ in range(one["humans"]):
                n += 1
                self.people.append(n)
                self.team[n] = t
        for t, one in enumerate(d["teams"]):
            for _ in range(one["computers"]):
                n += 1
                self.bots.append(n)
                self.team[n] = t
        self.count = n
        self.owner = [min((b for b in self.bots if self.team[b] == t), default=12) for t in range(len(d["teams"]))]      # 건물 주인. 컴퓨터가 없으면 중립에 두고 트리거가 살아 있는 팀원에게 준다
        self.cover = {b: [p for p in self.people if self.team[p] == self.team[b]][[x for x in self.bots if self.team[x] == self.team[b]].index(b)::sum(self.team[x] == self.team[b] for x in self.bots)]
                      for b in self.bots}                                                # 컴퓨터가 대신할 수 있는 사람 자리

    def of(self, t, kind=None):
        return [p for p in (self.people if kind == "people" else self.bots if kind == "bots" else self.people + self.bots) if self.team[p] == t]


def used_units(d, helps=True):
    """싸움터에 나올 수 있는 유닛 → 어디서 나오나."""
    out = {}
    for k, s in d["squads"].items():
        for _, units in mixes(s):
            for u in units:
                out.setdefault(u, f"squads.{k}")
    for h, hall in d["halls"].items():
        for i, pad in enumerate(hall["pads"]):
            for u in pad["gives"].get("units", {}):
                out.setdefault(u, f"halls.{h}.pads[{i}]")
    for i, lv in enumerate(d["levels"]):
        for u in (lv.get("gives") or {}).get("units", {}):
            out.setdefault(u, f"levels[{i}]")
    for i, m in enumerate(d.get("merges") or []):
        out.setdefault(m["to"], f"merges[{i}]")
    for h, rows in (d.get("helps") or {}).items() if helps else ():
        for i, one in enumerate(rows):
            for u in one["units"]:
                out.setdefault(u, f"helps.{h}[{i}]")
    return out


def named_units(d):
    """이름을 지어야 하는 유닛 → 쓰인 칸."""
    out = dict(used_units(d))
    for u in list(out):
        if u in WALKER_FIX:
            out[WALKER_FIX[u]] = out[u]
        if u in ("Terran Vulture", "Jim Raynor (Vulture)"):
            out["Spider Mine"] = out[u]
        if "Carrier" in u:
            out["Protoss Interceptor"] = out[u]
    out[d["break"]["core"]["unit"]] = "break.core"
    for k, f in (d["break"].get("fronts") or {}).items():
        out[f["unit"]] = f"break.fronts.{k}"
    out.update({d["crew"][k]: f"crew.{k}" for k in ("drafter", "token", "helper", "eye") if d["crew"].get(k)})
    out.update({u: f"crew.pads.{k}" for k, u in d["crew"]["pads"].items()})
    for i, b in enumerate(d.get("bounty") or []):
        out.setdefault(b["unit"], f"bounty[{i}]")
    for i, b in enumerate(d.get("team_units") or []):
        out.setdefault(b["unit"], f"team_units[{i}]")
    if foe(d).get("scout"):
        out.setdefault(d["computer"]["scout"], "computer.scout")
    for u in labs(d):
        out.setdefault(u, "upgrade")
    return out


def signs(d):
    """견본만 봐서는 무엇인지 모르는 비콘에 세울 유닛 [(칸, 유닛, 이름)]. 그 유닛의 이름을 고를 것의 이름으로 바꿔, 클릭하면 뜨게 한다."""
    out = [(f"styles[{i}].show", x["show"], x["name"]) for i, x in enumerate(d["styles"])] if len(d["styles"]) > 1 else []
    for h, hall in d["halls"].items():
        out += [(f"halls.{h}.pads[{i}].show", p.get("show"), p["name"]) for i, p in enumerate(hall["pads"]) if "units" not in p["gives"]]
    return out + [(f"squads.{k}.show", q.get("show"), q["name"]) for k, q in d["squads"].items() if "any" in q]


# --------------------------------------------------------------- 업그레이드

LABS = {0: "Terran Engineering Bay", 7: "Terran Engineering Bay", 1: "Terran Armory", 2: "Terran Armory", 8: "Terran Armory", 9: "Terran Armory",
        3: "Zerg Evolution Chamber", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber", 4: "Zerg Spire", 12: "Zerg Spire",
        5: "Protoss Forge", 13: "Protoss Forge", 15: "Protoss Forge", 6: "Protoss Cybernetics Core", 14: "Protoss Cybernetics Core"}
NEEDS = {**{n: "Terran Science Facility" for n in (0, 1, 2, 7, 8, 9)}, **{n: "Zerg Hive" for n in (3, 4, 10, 11, 12)}, 5: "Protoss Templar Archives", 13: "Protoss Templar Archives",
         6: "Protoss Fleet Beacon", 14: "Protoss Fleet Beacon", 15: "Protoss Cybernetics Core"}                 # 2단계부터 있어야 하는 건물 (OpenBW unit_can_upgrade)
YARD = (("Protoss Forge", "Protoss Cybernetics Core", "Protoss Pylon", "Protoss Templar Archives", "Protoss Fleet Beacon"),
        ("Terran Engineering Bay", "Terran Armory", "Terran Science Facility"), ("Zerg Evolution Chamber", "Zerg Spire", "Zerg Hive"))       # 종족마다 이 차례로 늘어놓는다
POWERED = ("Protoss Forge", "Protoss Cybernetics Core", "Protoss Templar Archives", "Protoss Fleet Beacon", "Protoss Photon Cannon")


def ups(d):
    """업그레이드 칸. 안 적은 단계는 원본처럼 0 에서 255 까지다."""
    return {"levels": 255, "start": 0, **d["upgrade"]}


def upgrades(d):
    """이 맵의 유닛이 받는 공격·방어·실드 업그레이드 번호들."""
    if not ups(d)["levels"]:
        return []
    s, out = stats(), set()
    for u in used_units(d, False):
        if u == foe(d).get("scout"):
            continue
        row = s[u]
        if row["armor_upgrade"] in LABS and fights(u):
            out.add(row["armor_upgrade"])
        if row["shields"] and fights(u):
            out.add(15)
        for g in (gun(u), gun(u, True)):
            if g and g[1] and g[8] in LABS:
                out.add(g[8])
    return sorted(out)


def labs(d):
    """사람마다 받는 건물을 종족끼리 묶어 놓을 차례대로. 하는 건물과, 2단계부터 있어야 하는 건물이다."""
    want = {b for n in upgrades(d) for b in (LABS[n], *([NEEDS[n]] if ups(d)["levels"] > 1 else []))}
    if want & set(POWERED):
        want.add("Protoss Pylon")
    return [b for race in YARD for b in race if b in want]


def lab_users(d):
    """업그레이드 건물 → 거기서 세지는 유닛들. 돈을 받을 때 알려 준다."""
    s, out = stats(), {u: [] for u in labs(d) if u in LABS.values()}
    for u in used_units(d, False):
        for n in {s[u]["armor_upgrade"], *(g[8] for g in (gun(u), gun(u, True)) if g)}:
            if LABS.get(n) in out and u not in out[LABS[n]]:
                out[LABS[n]].append(u)
    return {u: who for u, who in out.items() if who}


# ------------------------------------------------------------------- 검사

def shape(d):
    """칸이 다 있는지, 모르는 칸이 없는지, 꼴이 맞는지."""
    bad, seen, play = Bad(), set(), battles(d)
    KIND = {"글": lambda v: isinstance(v, str) and v.strip(), "유닛": lambda v: isinstance(v, str) and v, "글들": lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v),
            "수": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool), "수 2개": lambda v: isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v),
            "수 4개": lambda v: isinstance(v, list) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v), "참거짓": lambda v: isinstance(v, bool),
            "목록": lambda v: isinstance(v, list), "칸": lambda v: isinstance(v, dict), "이름표": lambda v: isinstance(v, dict)}

    def visit(parts, node, at, row):
        name, rest = parts[0], parts[1:]
        many = name.endswith("[]")
        key = name[:-2] if many else name
        if not isinstance(node, dict):
            return
        keys = list(node) if key == "*" else [key]
        for k in keys:
            here = f"{at}.{k}" if at else k
            if k not in node:
                if not rest and (row[2] == 1 or row[2] and play):
                    bad.need(False, here, f"정해야 합니다. {row[3]}")
                elif rest and not many and row[2] and parts[0] != "*" and (len(rest) == 1) and rest[0] != "*" and here in MUST:
                    bad.need(False, here, "이 칸이 없습니다")
                continue
            v = node[k]
            if many:
                if isinstance(v, list):
                    for i, one in enumerate(v):
                        visit(rest, one, f"{here}[{i}]", row)
            elif rest:
                visit(rest, v, here, row)
            else:
                seen.add(here)
                bad.need(KIND[row[1]](v), here, f"{row[1]} 이어야 합니다. {row[3]}")

    MUST = {"land", "break", "start", "crew", "text", "upgrade"} | ({"computer"} if play else set())
    for row in FORMAT:
        visit(row[0].split("."), d, "", row)
    for k in MUST:
        bad.need(isinstance(d.get(k), dict), k, "이 칸이 없습니다")
    known = {re.sub(r"\[\]", "", r[0]) for r in FORMAT}
    known |= {k.rsplit(".", i)[0] for k in known for i in range(1, k.count(".") + 1)}

    def stray(node, at, path):
        if isinstance(node, dict):
            for k, v in node.items():
                p = f"{path}.{k}" if path else k
                hit = p if p in known else (f"{path}.*" if path else "*") if (f"{path}.*" if path else "*") in known else None
                if hit is None:
                    if path not in FREE:
                        bad.need(False, f"{at}.{k}" if at else k, "모르는 칸입니다")
                    continue
                stray(v, f"{at}.{k}" if at else k, hit)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                stray(v, f"{at}[{i}]", path)
    FREE = {"squads.*.units", "halls.*.pads.gives", "halls.*.pads.gives.units", "levels.gives", "levels.gives.units", "allow", "stats.*", "squads.*.any", "helps.*.units"}
    stray(d, "", "")
    return bad


def check(d):
    """맵을 짓지 않고 알 수 있는 잘못."""
    bad = shape(d)
    if bad:
        return bad
    s, seats = stats(), Seats(d)
    known = lambda u, at: bad.need(u in s and not u.startswith("_"), at, f"모르는 유닛 {u}. `splash-cli unit-stats` 의 이름을 씁니다")
    n = len(d["teams"])
    bad.need(2 <= n <= 4, "teams", "팀은 2~4개입니다")
    bad.need(d["land"]["turn"] in (("cross", "quarter") if n > 2 else ("x", "y", "half")), "land.turn", "팀이 둘이면 x, y, half, 셋이나 넷이면 cross, quarter 가운데 고릅니다")
    bad.need(seats.count <= 8, "teams", f"사람과 컴퓨터를 더하면 {seats.count}자리입니다. 8 을 넘을 수 없습니다")
    for t, one in enumerate(d["teams"]):
        bad.need(one["humans"] + one["computers"] >= 1, f"teams[{t}]", "자리가 없습니다")
        for b in seats.of(t, "bots"):
            bad.need(len(seats.cover[b]) <= 4, f"teams[{t}]", "컴퓨터 하나가 네 자리까지만 대신합니다")
    bad.need(len({t["humans"] for t in d["teams"]}) == 1 and len({t["computers"] for t in d["teams"]}) == 1, "teams", "팀마다 자리 수가 같아야 합니다")
    bad.need(seats.people, "teams", "사람 자리가 하나는 있어야 합니다")
    bad.need(d["fill"] in ("none", "empty", "always"), "fill", "none, empty, always 가운데 하나")
    fight = battles(d)
    bad.need(seats.bots or not fight, "teams[0].computers", "컴퓨터가 싸우려면 팀마다 1 이상이어야 합니다. 사람만 놀면 fill 을 none 으로 적습니다")
    bad.need(fight or "computer" not in d, "computer", "컴퓨터가 안 싸우는 맵(fill none)이라 쓰이지 않습니다. 빼세요")
    bad.need(fight or not d.get("humans_scale"), "humans_scale", "컴퓨터가 안 싸우는 맵에는 쓸 수 없습니다")
    # 유닛
    used = used_units(d)
    ok = True
    for u, at in used.items():
        ok &= known(u, at)
        bad.need(u not in CRITTERS, at, "크리터는 저 혼자 돌아다닙니다")
        bad.need(u in s and not s[u]["flags"] & 1, at, f"{u} 는 건물입니다")
    for k, sq in d["squads"].items():
        at = f"squads.{k}"
        bad.need(("units" in sq) != ("any" in sq), at, "units 와 any 가운데 하나만 적습니다")
        bad.need(not fight or "computer" in sq, at + ".computer", "컴퓨터도 고르는 부대인지 적으세요")
        if "any" in sq:
            bad.need(sum(w for w, _ in sq["any"]) == 8, at + ".any", "몫을 더하면 8이어야 합니다")
        for _, units in mixes(sq):
            if all(u in s for u in units):
                bad.need(any(fights(u) for u in units), at, "싸울 수 있는 유닛이 하나도 없습니다. 나오자마자 치워집니다")
                bad.need(all(1 <= c <= 24 for c in units.values()), at, "한 종류에 1~24기")
                if fight and sq.get("computer"):
                    hand = [u for u in units if u in BY_HAND]
                    bad.need(not hand, at + ".computer", f"{', '.join(hand)} 는 손으로 기술을 써야 싸웁니다. 거짓으로 둡니다")
                    bad.need(any(hits_ground(u) for u in units), at + ".computer", "땅을 못 치는 부대라 컴퓨터가 건물을 못 부숩니다. 거짓으로 둡니다")
        bad.need(sq["gas"] == 0 or d.get("gas"), at + ".gas", "가스가 드는데 gas 칸이 없습니다")
    for k in ("drafter", "token", *(["helper"] if d["crew"].get("helper") else [])):
        u = d["crew"][k]
        if known(u, f"crew.{k}"):
            bad.need(u not in CRITTERS, f"crew.{k}", "크리터는 저 혼자 돌아다니며 비콘을 밟습니다. 시민이나 일꾼을 씁니다")
            bad.need(u not in used, f"crew.{k}", "부대에 나오는 유닛과 겹칩니다")
            bad.need(not s[u]["flags"] & 1, f"crew.{k}", "움직이는 유닛이어야 합니다")
    bad.need(d["crew"]["drafter"] != d["crew"]["token"], "crew.token", "drafter 와 달라야 섞이지 않습니다")
    helps = d.get("helps") or {}
    bad.need(not d.get("gas") or helps or "helps" in (d.get("allow") or {}), "helps", "가스가 있는 원본에는 싸우는 중에 가스로 지원 유닛을 부르는 방이 있습니다. 방식마다 지원 방을 적으세요")
    if helps:
        bad.need(d.get("gas"), "helps", "가스로 부르는 것이라 gas 칸이 있어야 합니다")
        bad.need(d["crew"].get("helper"), "crew.helper", "지원 방에 서 있을 유닛을 적으세요")
        bad.need(d["crew"].get("helper") not in (d["crew"]["drafter"], d["crew"]["token"]), "crew.helper", "drafter, token 과 달라야 섞이지 않습니다")
        bad.need({x.get("help") for x in d["styles"]} == set(helps), "styles", "방식마다 help 를 적고, helps 의 방은 모두 쓰여야 합니다")
        for h, rows in helps.items():
            bad.need(1 <= len(rows) <= 6, f"helps.{h}", "부를 것은 1~6개")
            for i, one in enumerate(rows):
                bad.need(one["gas"] > 0 and one["units"] and all(1 <= c <= 12 for c in one["units"].values()), f"helps.{h}[{i}]", "가스는 0 보다 크고, 한 종류에 1~12기")
    u = eye(d)
    if known(u, "crew.eye"):
        bad.need(s[u]["detector"] and s[u]["flyer"] and not s[u]["flags"] & 1, "crew.eye", "날아다니는 디텍터여야 합니다 (옵저버, 오버로드, 사이언스 베슬)")
    # 게임이 막는 유닛. 나머지는 무엇이든 된다
    born = {**used, **{d["crew"][k]: f"crew.{k}" for k in ("drafter", "token", "helper") if d["crew"].get(k)}, **({foe(d)["scout"]: "computer.scout"} if foe(d).get("scout") else {})}
    put = {u: "crew.eye", **{x["show"]: f"styles[{i}].show" for i, x in enumerate(d["styles"])}, **{u: at for at, u, _ in signs(d) if u}, d["break"]["core"]["unit"]: "break.core.unit",
           **{f["unit"]: f"break.fronts.{k}.unit" for k, f in (d["break"].get("fronts") or {}).items()},
           **{b["unit"]: f"{k}[{i}].unit" for k in ("bounty", "team_units") for i, b in enumerate(d.get(k) or [])}}
    for how, rows in (("create", born), ("placed", put)):
        for u, at in rows.items():
            for why in unit_facts.limits(u, how) if u in s else ():
                bad.need(False, at, f"{u}: {why}")
    for k, u in d["crew"]["pads"].items():
        bad.need(u in BEACONS, f"crew.pads.{k}", f"비콘이어야 합니다: {', '.join(BEACONS)}")
    # 방과 방식
    for k, rows in d["rooms"].items():
        bad.need(3 <= len(rows) <= 14, f"rooms.{k}", "부대는 3~14개")
        for q in rows:
            bad.need(q in d["squads"], f"rooms.{k}", f"squads 에 {q} 가 없습니다")
        got = [d["squads"][q] for q in rows if q in d["squads"]]
        bad.need(any(q["gas"] == 0 for q in got), f"rooms.{k}", "가스 없이 고를 부대가 하나는 있어야 막히지 않습니다")
        bad.need(any(hits_ground(u) for q in got for _, m in mixes(q) for u in m if u in s), f"rooms.{k}", "건물을 칠 부대가 없습니다")
    bad.need(len(d["styles"]) >= 1, "styles", "하나는 있어야 합니다")
    bad.need(len({len(x["rooms"]) for x in d["styles"]}) == 1, "styles", "방식마다 방의 단계 수가 같아야 합니다")
    for i, x in enumerate(d["styles"]):
        bad.need(x["rooms"], f"styles[{i}].rooms", "방이 하나는 있어야 합니다")
        for r in x["rooms"]:
            bad.need(r in d["rooms"], f"styles[{i}].rooms", f"rooms 에 {r} 이 없습니다")
    lost = set(d["rooms"]) - {r for x in d["styles"] for r in x["rooms"]}
    bad.need(not lost, "rooms", f"아무 방식도 안 쓰는 방: {', '.join(sorted(lost))}")
    idle = set(d["squads"]) - {q for rows in d["rooms"].values() for q in rows}
    bad.need(not idle, "squads", f"아무 방에도 없는 부대: {', '.join(sorted(idle))}")
    if bad:
        return bad
    tiers = len(d["styles"][0]["rooms"])
    for t in range(tiers) if fight else ():
        pool = {q for x in d["styles"] for q in d["rooms"][x["rooms"][t]] if d["squads"][q]["computer"]}
        bad.need(len(pool) >= 2, "rooms", f"{t + 1}단계 방에 컴퓨터가 고를 부대가 둘은 있어야 합니다 (지금 {len(pool)})")
        bad.need(any(d["squads"][q]["gas"] == 0 for q in pool), "rooms", f"{t + 1}단계에 컴퓨터가 가스 없이 고를 부대가 없습니다")
    # 크기와 물량
    st = d["start"]
    bad.need(1 <= st["count"] <= st["max"] <= 12, "start", "1 <= count <= max <= 12")
    bad.need(0 <= respawn(d) <= 30, "start.respawn", "0~30초. 안 적으면 0")
    late = d.get("late")
    if late and bad.need("minutes" in late and "respawn" in late, "late", "minutes 와 respawn 을 함께 적습니다"):
        bad.need(respawn(d) < late["respawn"] <= 45, "late.respawn", "start.respawn 보다 길고 45초 이하")
        bad.need(late["minutes"] >= 3, "late.minutes", "3분 이상")
    most = max(sum(m.values()) for q in d["squads"].values() for _, m in mixes(q))
    # 넥뿌의 물량 배수를 크게 하면 여기서 걸린다. 맵에 놓인 것까지 더해 1700 을 넘으면 게임이 유닛을 못 만든다
    whole = most * (st["max"] + foe(d)["extra"]) * (max(len(seats.people), n) + (len(seats.bots) if d["fill"] == "always" else 0))
    bad.need(whole <= 1000, "start.max", f"가장 큰 부대 {most}기를 모두가 끝 물량으로 뽑으면 {whole:.0f}기입니다. 1000 을 넘으면 유닛 한도 1700 에 걸릴 수 있습니다")
    # 점수와 받는 것
    def gives(at, g, hall):
        for k, v in (g or {}).items():
            if not bad.need(k in GIVES, f"{at}.{k}", f"모르는 것입니다. {', '.join(GIVES)}"):
                continue
            if k == "units":
                bad.need(isinstance(v, dict) and v, f"{at}.units", "{유닛: 수}")
            else:
                bad.need(isinstance(v, (int, float)) and v > 0, f"{at}.{k}", "0 보다 큰 수")
            if k == "room":
                bad.need(tiers > 1, f"{at}.room", "방이 한 단계뿐이라 열 것이 없습니다")
            if k == "gas":
                bad.need(d.get("gas") and len(d["gas"]["steps"]) > 1, f"{at}.gas", "gas.steps 가 둘 이상이어야 합니다")
            if k == "ore":
                bad.need(ups(d)["levels"] > 0, f"{at}.ore", "업그레이드가 없어 돈을 쓸 데가 없습니다")
            if k == "count":
                bad.need(st["max"] > st["count"], f"{at}.count", "물량이 처음부터 끝입니다")
            if k == "heal":
                bad.need(v <= 100, f"{at}.heal", "퍼센트입니다")
    for h, hall in d["halls"].items():
        bad.need(2 <= len(hall["pads"]) <= 14, f"halls.{h}.pads", "고를 것은 2~14개")
        for i, pad in enumerate(hall["pads"]):
            gives(f"halls.{h}.pads[{i}].gives", pad["gives"], h)
            bad.need(pad["gives"], f"halls.{h}.pads[{i}].gives", "받는 것이 없습니다")
            bad.need("units" in pad["gives"] or pad.get("note"), f"halls.{h}.pads[{i}].note", "고르면 무엇이 좋아지는지 적으세요. 안 적으면 고르기 전에 알 길이 없습니다")
    bad.need(d["levels"], "levels", "점수로 크는 줄이 하나는 있어야 합니다")
    for i, lv in enumerate(d["levels"]):
        gives(f"levels[{i}].gives", lv.get("gives"), None)
        bad.need(lv["halls"] or lv.get("gives"), f"levels[{i}]", "받는 것이 없습니다")
        bad.need(lv["points"] >= 100 and lv["times"] >= 1, f"levels[{i}]", "points 100 이상, times 1 이상")
        for h in lv["halls"]:
            bad.need(h in d["halls"], f"levels[{i}].halls", f"halls 에 {h} 가 없습니다")
    lost = set(d["halls"]) - {h for lv in d["levels"] for h in lv["halls"]}
    bad.need(not lost, "halls", f"아무 레벨도 표를 안 주는 방: {', '.join(sorted(lost))}")
    every = [p["gives"] for h in d["halls"].values() for p in h["pads"]] + [lv.get("gives") or {} for lv in d["levels"]]
    bad.need(tiers == 1 or any("room" in g for g in every), "levels", "다음 단계 방을 여는 것(room)이 없어 뒤의 방을 아무도 못 봅니다")
    bad.need(not ups(d)["levels"] or any("ore" in g for g in every), "upgrade", "업그레이드가 있는데 돈(ore)을 받는 길이 없습니다")
    up = ups(d)
    bad.need(0 <= up["start"] < max(1, up["levels"]) <= 255, "upgrade.levels", "0 <= start < levels <= 255")
    bad.need(up["levels"] in (0, 255) or up.get("why"), "upgrade.levels", f"{up['levels']}단계까지로 막은 까닭을 upgrade.why 에 적으세요. 사용자가 바랐거나 낮게 막아야 놀이가 될 때만 낮춥니다. 없으면 이 칸을 빼서 255 까지 엽니다")
    bad.need(up["start"] == 0 or up.get("why"), "upgrade.start", f"{up['start']}단계에서 시작하는 까닭을 upgrade.why 에 적으세요. 요구 건물은 저절로 놓이니 까닭이 안 됩니다")
    bad.need(up["ore"] + up["step"] * up["levels"] <= 65535, "upgrade.step", "끝 단계의 값이 65535 를 넘어 게임에 못 적습니다")
    if d.get("gas"):
        for k in ("start", "seconds", "steps"):
            bad.need(k in d["gas"], f"gas.{k}", "정해야 합니다")
        cap = d["gas"]["steps"][0][1]
        for k, q in d["squads"].items():
            bad.need(q["gas"] <= d["gas"]["steps"][-1][1], f"squads.{k}.gas", "가스를 끝까지 올려도 살 수 없습니다")
        for h, rows in helps.items():
            for i, one in enumerate(rows):
                bad.need(one["gas"] <= cap, f"helps.{h}[{i}].gas", f"처음 가스 최대({cap})로 못 부릅니다")
        bad.need(len({q["gas"] for q in [*d["squads"].values(), *(x for r in helps.values() for x in r)] if q["gas"]}) <= len(GAS_LABELS), "squads", f"가스 값은 {len(GAS_LABELS)}가지까지만 값표를 세울 수 있습니다")
        bad.need(cap > 0, "gas.steps", "최대가 0 보다 커야 합니다")
    # 부술 것
    fronts = d["break"].get("fronts") or {}
    place = d["land"]["place"]
    bad.need(set(fronts) == set(place.get("fronts") or {}), "land.place.fronts", f"break.fronts 와 이름이 같아야 합니다: {', '.join(fronts) or '없음'}")
    total = 0
    for k, f in {**{f"fronts.{k}": f for k, f in fronts.items()}, "core": d["break"]["core"]}.items():
        if known(f["unit"], f"break.{k}.unit"):
            bad.need(s[f["unit"]]["flags"] & 1 and f["unit"] not in BEACONS, f"break.{k}.unit", "건물이어야 합니다")
            bad.need(not ("Terran" in f["unit"] and f["unit"].split()[-1] in ("Center", "Barracks", "Factory", "Starport", "Bay", "Facility")), f"break.{k}.unit",
                     "떠오르는 테란 건물은 체력이 적으면 저절로 불타 없어집니다. 다른 건물을 고르세요")
        bad.need(100 <= f["hp"] <= 60000, f"break.{k}.hp", "100~60000")
    for k, f in fronts.items():
        spots = (place.get("fronts") or {}).get(k, [])
        total += len(spots)
        bad.need(spots, f"land.place.fronts.{k}", "자리가 없습니다")
        bad.need(f["points_to"] in ("team", "there"), f"break.fronts.{k}.points_to", "team 이나 there")
        bad.need(f["unit"] != d["break"]["core"]["unit"], f"break.fronts.{k}.unit", "마지막 건물과 다른 건물이어야 이름과 체력을 따로 줍니다")
        if f["outpost"]:
            bad.need(len(spots) == max(1, d["teams"][0]["humans"]), f"land.place.fronts.{k}", f"전진기지는 사람 자리마다 하나({d['teams'][0]['humans']}곳)입니다")
    bad.need(sum(f["outpost"] for f in fronts.values()) <= 1, "break.fronts", "전진기지 무리는 하나만 됩니다")
    if fronts:
        bad.need(1 <= d["break"].get("need", 0) <= total, "break.need", f"1~{total}")
    # 더하는 것
    if d.get("merges"):
        bad.need("altar" in place, "land.place.altar", "합치는 자리를 적으세요")
        bad.need("altar" in d["crew"]["pads"], "crew.pads.altar", "합치는 비콘을 적으세요")
        for i, m in enumerate(d["merges"]):
            bad.need(m["from"] in used, f"merges[{i}].from", "부대에 나오지 않는 유닛입니다")
            bad.need(m["count"] >= 2, f"merges[{i}].count", "2 이상")
    for i, b in enumerate(d.get("bounty") or []):
        known(b["unit"], f"bounty[{i}].unit")
    bad.need(len({b["unit"] for b in d.get("bounty") or []}) == len(d.get("bounty") or []), "bounty", "동물마다 종류가 달라야 누가 잡았는지 압니다")
    for i, b in enumerate(d.get("team_units") or []):
        if known(b["unit"], f"team_units[{i}].unit"):
            bad.need(s[b["unit"]]["flags"] & 1 and b["unit"] not in BEACONS, f"team_units[{i}].unit", "건물만 세웁니다. 움직이는 유닛은 부대로 세어져 치워지거나 끌려갑니다. 디텍터가 필요하면 터렛을 세우세요")
    # 컴퓨터
    c = foe(d)
    bad.need(not fight or c["level"] in LEVELS, "computer.level", f"{', '.join(LEVELS)} 가운데 하나")
    for k, lo, hi in () if not fight else (("smart", 0, 1), ("delay", 0, 60), ("gather", 2, 40), ("think", 3, 12), ("defend", 1, 40), ("hold", 3, 60), ("extra", 0, 4), ("regroup", 0, 8)):
        bad.need(lo <= c[k] <= hi, f"computer.{k}", f"{lo}~{hi}")
    if known(c["scout"], "computer.scout") if c.get("scout") else False:
        bad.need(s[c["scout"]]["detector"] and not s[c["scout"]]["flags"] & 1, "computer.scout", "움직이는 디텍터여야 합니다 (옵저버, 오버로드, 사이언스 베슬)")
    hidden = [u for u in used if u in s and (s[u]["permanent_cloak"] and not s[u]["detector"] or "Lurker" in u or "Dark Templar" in u or "Zeratul" in u)]
    if hidden:
        bad.need(c.get("scout") or not fight, "computer.scout", f"{', '.join(hidden)} 은 숨습니다. 컴퓨터에게 디텍터를 붙이지 않으면 그것만 고르면 이깁니다")
        for x in d["styles"]:
            for r in x["rooms"]:
                eyes = [u for q in d["rooms"][r] for _, m in mixes(d["squads"][q]) for u in m] + [u for one in helps.get(x.get("help"), []) for u in one["units"]]
                if not any(s[u]["detector"] for u in eyes) and not any(s[b["unit"]]["detector"] for b in d.get("team_units") or [] if b["unit"] in s):
                    bad.need(False, f"rooms.{r}", f"{', '.join(hidden)} 을 볼 디텍터가 든 부대가 없습니다. 하나 넣거나 team_units 에 터렛을 세우세요")
    # 이름과 글
    for u, at in named_units(d).items():
        bad.need(u in d["names"], f"names.{u}", f"{at} 에서 씁니다. 한국어 이름을 지으세요")
    taken, called = named_units(d), {}
    for at, u, name in signs(d):
        if bad.need(u, at, "견본으로 세울 유닛을 적으세요. 클릭하면 이름이 뜹니다") and known(u, at):
            bad.need(u not in CRITTERS and not s[u]["flags"] & 1, at, "크리터나 건물은 견본으로 세우지 않습니다")
            bad.need(u not in taken, at, f"{u} 는 {taken.get(u)} 에도 나옵니다. 그러면 클릭했을 때 '{name}' 이 아니라 원래 이름이 떠서 무엇을 고르는지 모릅니다. 안 쓰는 영웅 유닛으로 바꾸세요")
            bad.need(called.setdefault(u, name) == name, at, f"같은 견본이 '{called[u]}' 이기도 합니다. 이름이 다르면 견본도 달라야 합니다")
    for u in d.get("stats") or {}:
        known(u, f"stats.{u}")
        bad.need(set(d["stats"][u]) <= {"hp", "shields", "armor", "damage"}, f"stats.{u}", "hp, shields, armor, damage 만 바꿀 수 있습니다")
    t = d["text"]
    need = [(len(d["styles"]) > 1, ("pick_style", "styled")), (bool(helps), ("help",)), (not seats.bots, ("alone",)), (bool(d.get("late")), ("late",)), (any("room" in g for g in every), ("room",)), (any("ore" in g for g in every), ("ore",)),
            (bool(fronts), ("front", "points", "unlocked")), (bool(d.get("merges")), ("merged",)), (bool(d.get("bounty")), ("bounty",))]
    for on, keys in need:
        for k in keys:
            bad.need(not on or t.get(k), f"text.{k}", "이 설계에서는 꼭 있어야 합니다")
    FILL = {"goal": "core need fronts", "start": "team", "styled": "name note", "draft": "count", "late": "seconds", "go": "name", "level": "hall", "left": "hall", "got": "name", "full": "name", "front": "team name",
            "points": "points", "unlocked": "team core", "merged": "name", "bounty": "name points", "seat": "seat", "out": "team", "alone": "team"}
    for k, v in t.items():
        for line in v if isinstance(v, list) else [v]:
            lost = set(re.findall(r"\{(\w+)\}", line)) - set(FILL.get(k, "").split())
            bad.need(not lost, f"text.{k}", f"모르는 자리표 {', '.join(sorted(lost))}. 쓸 수 있는 것: {FILL.get(k) or '없음'}")
            odd = {c for c in line if ord(c) < 32 and c not in HUES + "\n\r\x13"}
            bad.need(not odd, f"text.{k}", f"확인 안 된 색 코드 {[hex(ord(c)) for c in odd]}")
            bad.need("을(를)" not in line and "이(가)" not in line and "은(는)" not in line, f"text.{k}", "조사를 둘 다 적지 않습니다")
    lo, hi = d["minutes"]
    bad.need(3 <= lo < hi <= 90, "minutes", "3~90 분 사이에서 짧은 쪽, 긴 쪽")
    return bad


def table():
    rows = ["| 칸 | 꼴 | 꼭 | 뜻 |", "| --- | --- | --- | --- |"]
    return "\n".join(rows + [f"| `{k}` | {kind} | {('-', '꼭', '싸우면')[must]} | {why} |" for k, kind, must, why in FORMAT])


if __name__ == "__main__":
    print(table())
