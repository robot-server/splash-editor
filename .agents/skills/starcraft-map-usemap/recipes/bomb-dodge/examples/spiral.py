"""예시 설계 spiral.json 을 그린 파일. python3 examples/spiral.py 로 다시 쓴다.

바깥을 한 바퀴 돌아 가운데로 들어가는 길이다. 보고 배우는 것이니 새 맵은 빈 파일에서 그린다.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from sketch import Sketch  # noqa: E402

s = Sketch(64, 64, "desert", scenery={"a": "Dirt", "b": "High Dirt", "c": "Sand Dunes"})
s.start(5, 9, (6, 4))

# 위쪽: 주머니에 숨는 법과 줄을 따라 걷는 법.
s.go("right", "주머니로 숨기", ["2 2 2", "11111"], ["wall 1 670", "spark 2 670"], (6, 4))
s.go("right", "두 칸씩 건너기", ["1122112"], ["spark 1 670", "spark 2 670"], (6, 4))
s.go("right", "오르락내리락", ["1 121", "212 2"], ["wall 1 590", "wall 2 590"], (6, 4))
s.go("right", "한 바퀴 도는 불", ["1112", "4  2", "4333"], ["spark 1 330", "spark 2 330", "spark 3 330", "spark 4 330"], (8, 4))

# 오른쪽: 돌아가는 길.
s.go("down", "갈고리", ["112", "  2", "332", "3  "], ["wall 1 336", "wall 2 336", "wall 3 336"], (6, 4))
s.go("down", "엇갈린 주머니", ["2  3 ", "11111", "  2 3"],
     ["last 1 670", "spark 23 670", "last 1 670", "spark 2 670"], (6, 4))
s.go("down", "파도 따라가기", ["1234123"], ["spark 1 420", "spark 2 420", "spark 3 420", "spark 4 420"], (6, 4))
s.go("down", "가운데서 쉬기", ["111.222"], ["wall 1 590", "wall 2 590"], (6, 4))
s.go("down", "두 갈래", ["11222", "1   2", "22111"], ["wall 1 670", "wall 2 670"], (6, 4))
s.go("left", "양쪽 주머니", [" 2 2 ", "13131", " 2 2 "], ["last 1 590", "last 3 590", "spark 2 590"], (6, 4))

# 아래쪽: 여기부터 두 마리. 쉬는 틈이 짧아진다.
s.go("left", "계단", ["12   ", " 121 ", "   2 ", "   12"], ["wall 1 500", "wall 2 500"], (6, 4))
s.go("left", "깃발", ["122", "1 2", "133", "1  "], ["last 1 420", "last 2 420", "last 3 420"], (6, 4))
s.go("left", "막다른 주머니", ["  2  ", "  2  ", "11111"], ["spark 1 590", "last 2 590"], (6, 4))
s.go("up", "거꾸로 오는 파도", ["4321432"], ["spark 1 420", "spark 2 420", "spark 3 420", "spark 4 420"], (6, 4))
s.go("up", "사다리", ["1 1", "232", "1 1"], ["wall 1 500", "last 2 500", "last 3 500"], (6, 4))
s.go("up", "크게 한 번", ["2  2", "1111"], ["wall 1 670", "spark 2 670", "wall 1 1340"], (6, 4))

# 안쪽: 배운 것을 모아 빠르게.
s.go("right", "번갈아 닫는 문", ["1 2 1", "33333"], ["spark 13 590", "last 2 590", "last 3 590", "spark 12 590"], (6, 4))
s.go("right", "차례로 터지는 주머니", ["2 3 4", "11111"],
     ["last 1 590", "spark 2 590", "last 1 590", "spark 3 590", "last 1 590", "spark 4 590"], (8, 7))

s.land("a", 30, 43, 11, 7)
s.land("b", 30, 43, 5, 3)
s.land("a", 30, 18, 16, 3)
s.land("a", 26, 2, 26, 3)
s.land("a", 62, 34, 4, 22)
s.land("a", 34, 62, 28, 4)
s.land("c", 60, 62, 6, 5)
s.land("a", 1, 45, 3, 14)

s.save(str(HERE / "spiral.json"),
       concept="폭탄은 쉬지 않고 터지는데, 모두 죽기 전에 다음 비콘까지는 가야 한다.",
       dilemmas=["지금 들어갈까, 순서를 한 번 더 볼까. 덜 보고 가면 그대로 죽는다.",
                 "한 번에 뚫을까, 주머니에서 한 번 쉴까.",
                 "내가 먼저 갈까, 남을 먼저 보낼까. 먼저 간 사람이 닿으면 폭탄이 꺼지지만, 죽으면 비콘까지 구경이다."],
       void="Tar",
       floor={"pad": "Sand Dunes", "bomb": "Dried Mud"},
       units={"runner": "Zerg Zergling", "spark": "Zerg Scourge", "wall": "Terran Firebat",
              "last": "Protoss Zealot", "beacon": "Terran Beacon", "goal": "Zerg Beacon"},
       players=6, lives=[4, 2, 1, 0, 0, 0], beacons={"E": 1, "I": 1, "M": 2, "P": 2},
       text={
           "title": "폭탄피하기",
           "description": "폭탄을 피해 가운데까지 가세요.\n한 명만 도착해도 다 같이 이깁니다.",
           "force_players": "플레이어", "force_bombs": "폭탄", "runner_name": "",
           "welcome": "{title}\n어두운 길에서만 폭탄이 터집니다. 모래 바닥은 안전합니다.\n"
                      "비콘에 닿으면 죽은 사람도 모두 되살아납니다.",
           "objectives": "폭탄을 피해 가운데까지 가세요.\n비콘에 닿으면 죽은 사람도 모두 되살아납니다.\n"
                         "미네랄 = 남은 목숨, 가스 = 지금 스테이지",
           "lives": "사람이 적어서 목숨을 {lives}개 더 받았습니다.",
           "stage": "{n}스테이지: {name}",
           "checkpoint": "비콘 도착! 모두 {bodies}마리로 다시 시작합니다.",
           "respawn": "목숨 1개를 썼습니다. 다시 가세요!",
           "out": "죽었습니다. 누가 비콘에 닿으면 되살아납니다.",
           "win": "도착! 모두 이겼습니다!", "lose": "모두 죽었습니다. 졌습니다.",
           "briefing": ["폭탄을 피해 가운데까지 가세요.",
                        "폭탄은 늘 같은 순서로 터집니다. 보고 외운 다음 건너세요.",
                        "죽으면 누가 다음 비콘에 닿을 때까지 기다립니다.",
                        "모두 죽으면 집니다. 한 명만 도착해도 다 같이 이깁니다."]})
