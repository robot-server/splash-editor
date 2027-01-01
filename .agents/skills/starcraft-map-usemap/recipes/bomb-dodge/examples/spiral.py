"""예시 설계 spiral.json 을 그린 파일. python3 examples/spiral.py 로 다시 쓴다.

바깥을 한 바퀴 돌아 가운데로 들어가는 길이다. 보고 배우는 것이니 새 맵은 빈 파일에서 그린다.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from sketch import Sketch  # noqa: E402

s = Sketch(64, 64, "desert", scenery={"a": "Dirt", "b": "High Dirt", "c": "Sand Dunes"})
s.start(3, 6, (6, 4))

# 위쪽: 주머니에 숨는 법과 줄을 따라 걷는 법.
s.go("right", "두 칸 가고 멈추기", [" 1    ", "221122", "1   1 "],
     ["wall 1 670", "spark 2 670"], (6, 4))
s.go("right", "한 칸씩 박자 맞추기", ["12121", " 1 1 "],
     ["wall 1 590", "wall 2 590"], (6, 4))
s.go("right", "불 뒤를 따라가기", ["    3", "12312", "    1"],
     ["spark 1 420", "spark 2 420", "spark 3 420"], (6, 4))
s.go("right", "돌아갈까 곧장 갈까", ["221122", " 1  2 ", " 1221 "],
     ["spark 1 590", "wall 2 590"], (8, 4))

# 오른쪽: 돌아가는 길.
s.go("down", "꺾인 데서 멈추기", ["11 ", " 2 ", " 2 ", " 11"],
     ["wall 1 590", "wall 2 590"], (6, 4))
s.go("down", "옆으로 도는 샛길", ["221    ", "1 2    ", "1122112"],
     ["last 1 590", "spark 2 590"], (6, 4))
s.go("down", "거꾸로 오는 불", ["    2 ", "332211", "1     "],
     ["spark 1 590", "spark 2 590", "spark 1 590", "spark 3 590"], (6, 4))
s.go("down", "옆 굴은 막혔다", ["  1  ", "12312", " 3   ", " 1   ", "22   "],
     ["spark 1 420", "wall 2 420", "spark 3 420"], (6, 4))
s.go("down", "깊은 주머니 하나", ["    2 ", "    2 ", "    1 ", "112211", "    2 "],
     ["wall 1 504", "spark 2 504"], (6, 4))
s.go("left", "계단에서 한 박자", ["112  ", "  21 ", "  1  ", " 2122"],
     ["wall 1 504", "wall 2 504"], (6, 4))

# 아래쪽: 여기부터 두 마리. 쉬는 틈이 짧아진다.
s.go("left", "모퉁이에 숨기", ["  23", "  1 ", "123 ", " 1  "],
     ["last 1 504", "spark 2 504", "last 1 504", "spark 3 504"], (6, 4))
s.go("left", "짧게 두 번 꺾기", ["112 ", "  2 ", " 211", "  2 "],
     ["spark 1 504", "spark 2 504"], (6, 4))
s.go("left", "막다른 골목", ["  1  ", " 12  ", "  1 1", "21212"],
     ["spark 1 504", "last 2 504"], (6, 4))
s.go("up", "불이 도는 네모", ["  1  ", "223  ", "1 2  ", "11223", "2    "],
     ["spark 1 336", "spark 2 336", "spark 1 336", "spark 3 336"], (6, 4))
s.go("up", "긴 옆길은 함정", ["    1", "21212", "  1  ", "  2  ", " 11  "],
     ["wall 1 504", "last 2 504"], (6, 4))
s.go("up", "좁은 디딤돌", ["2    ", "1122 ", " 2 3 ", "   31"],
     ["last 1 420", "spark 2 420", "last 1 420", "spark 3 420"], (6, 4))

# 안쪽: 배운 것을 모아 빠르게.
s.go("right", "톱니 언덕", ["  112 ", "2 2 2 ", "112 11", "  1   "],
     ["last 1 504", "spark 2 504"], (6, 4))
s.go("right", "마지막 계단", ["   312", "2  2  ", "1231  ", "2     "],
     ["spark 1 336", "last 2 336", "spark 3 336"], (8, 7))

s.land("a", 28, 40, 11, 7)
s.land("b", 28, 40, 5, 3)
s.land("a", 28, 15, 16, 3)
s.land("a", 62, 30, 6, 24)
s.land("a", 32, 61, 30, 6)
s.land("c", 58, 61, 8, 5)

s.save(str(HERE / "spiral.json"),
       concept="폭탄은 쉬지 않고 터지는데, 모두 죽기 전에 다음 비콘까지는 가야 한다.",
       dilemmas=["지금 들어갈까, 순서를 한 번 더 볼까. 덜 보고 가면 그대로 죽는다.",
                 "한 번에 뚫을까, 주머니에서 한 번 쉴까.",
                 "내가 먼저 갈까, 남을 먼저 보낼까. 먼저 간 사람이 닿으면 폭탄이 꺼지지만, 죽으면 비콘까지 구경이다."],
       void="Tar",
       floor={"pad": "Sand Dunes", "bomb": "Dried Mud"},
       units={"runner": "Zerg Zergling", "spark": "Zerg Scourge", "wall": "Terran Firebat",
              "last": "Protoss Zealot", "beacon": "Terran Beacon", "goal": "Zerg Beacon"},
       players=6, lives=[4, 2, 1, 0, 0, 0], level="normal", party=4, rules={"win": "together", "advance": "one"},
       beacons={"E": 1, "I": 1, "M": 2, "P": 2},
       text={
           "title": "폭탄피하기",
           "description": "폭탄을 피해 가운데까지 가세요.\n한 명만 도착해도 다 같이 이깁니다.",
           "force_players": "플레이어", "force_bombs": "폭탄", "runner_name": "",
           "welcome": "\x03{title}\n\x02어두운 길에서만 \x06폭탄\x02이 터집니다. \x07모래 바닥\x02은 안전합니다.\n"
                      "\x02비콘에 닿으면 죽은 사람도 모두 되살아납니다.",
           "objectives": "\x03폭탄을 피해 가운데까지 가세요\n\x07승리: \x02한 명만 도착해도 다 같이 이깁니다.\n"
                         "\x06패배: \x02모두 죽으면 집니다.\n\x02비콘에 닿으면 죽은 사람도 되살아납니다.\n"
                         "\x04미네랄\x02 = 남은 목숨, \x04가스\x02 = 지금 스테이지",
           "lives": "사람이 적어서 \x07목숨 {lives}개\x02를 더 받았습니다.",
           "stage": "\x03{n}스테이지\x02: \x04{name}",
           "checkpoint": "\x07비콘 도착!\x02 모두 \x04{bodies}마리\x02로 다시 시작합니다.",
           "respawn": "\x06목숨 1개\x02를 썼습니다. 다시 가세요!",
           "out": "\x06죽었습니다.\x02 누가 \x03비콘\x02에 닿으면 되살아납니다.",
           "win": "\x07도착!\x02 모두 이겼습니다!", "lose": "\x06모두 죽었습니다.\x02 졌습니다.",
           "briefing": ["폭탄을 피해 가운데까지 가세요.",
                        "폭탄은 늘 같은 순서로 터집니다. 보고 외운 다음 건너세요.",
                        "죽으면 누가 다음 비콘에 닿을 때까지 기다립니다.",
                        "모두 죽으면 집니다. 한 명만 도착해도 다 같이 이깁니다."]})
