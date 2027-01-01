"""예시 설계 race.json 을 그린 파일. python3 examples/race.py 로 다시 쓴다.

우주 기지 복도를 저마다 따로 달리는 경주다. 바닥과 방을 모두 네모로 깔았고, 경비가 돌아다니고, 줄이 쓸고 지나간다.
보고 배우는 것이니 새 맵은 빈 파일에서 그린다.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from sketch import Sketch  # noqa: E402

PAD = (10, 6)
s = Sketch(96, 64, "space", scenery={"a": "Platform", "b": "Solar Array"})
s.start(3, 5, PAD)

# 첫 줄: 미리 떠 있는 유닛을 보고 피하는 법, 쓸고 지나가는 줄, 가로지르는 경비.
s.go("right", "불이 뜨면 비켜", ["2  1  2  1 ", "11122112211"], ["mine 1 756", "mine 2 756"], PAD, warn=504)
s.go("right", "레이저는 구석에서", ["  .   .  ", "123456789", "    .    "], ["beam 1>8 84", "beam 9 1260"], PAD)
s.go("right", "경비 셋이 가로지른다", ["............"] * 3, [], PAD,
     movers=[("guard", [(2, 0), (2, 2)]), ("guard", [(5, 2), (5, 0)]), ("guard", [(9, 0), (9, 2)])])
s.go("down", "내려가며 셋 세기", ["  3    ", "1123312", "     2 "], ["mine 1 504", "mine 2 504", "mine 3 504"], PAD)

# 둘째 줄: 갈림길과 경비.
s.go("left", "거꾸로 오는 레이저", ["   .   . ", "123456789", " .   .   "], ["beam 9>2 84", "beam 1 1008"], PAD)
s.go("left", "경비가 도는 복도", [".......", ".     .", ".     .", "......."], [], PAD,
     movers=[("guard", [(0, 0), (6, 0), (6, 3), (0, 3), (0, 0)]), ("guard", [(6, 3), (0, 3), (0, 0), (6, 0), (6, 3)])])
s.go("left", "위는 바쁘고 아래는 길다", ["1212121212", "3        3", "3343334333"], ["mine 1 504", "mine 23 504", "mine 14 504", "mine 2 504"], PAD)
s.go("down", "경비 뒤에 붙어 가기", ["  .   .  ", ".........", "    .    "], [], PAD, movers=[("guard", [(0, 1), (8, 1)])])

# 셋째 줄: 두 가지를 함께.
s.go("right", "경비와 레이저", ["  .  .  .", "123456789"], ["beam 1>8 84", "beam 9 1512"], PAD, movers=[("scout", [(2, 0), (2, 1)])])
s.go("right", "불 사이로 지그재그", ["11  33  11", " 2  4 2 4 ", " 22334411 "], ["mine 1 504", "mine 2 504", "mine 3 504", "mine 4 504"], PAD, warn=252)
s.go("down", "마지막 문 셋", ["..1..2..3.", "..1..2..3."], ["beam 3 504", "beam 2 504", "beam 1 504"], PAD)

# 끝 줄: 짧고 빠르다. 끝 방이 도착점이다.
s.go("left", "숨 돌릴 틈 없이", ["  2    3  ", "1112233311", "   1    2 "], ["mine 1 420", "mine 2 420", "mine 3 420"], PAD)
s.go("left", "끝 방 앞 경비 둘", [".........."] * 2, [], (14, 9), movers=[("scout", [(2, 0), (2, 1)]), ("guard", [(8, 0), (0, 0)])])

s.room("a", 26, 13, 34, 2)
s.room("a", 78, 14, 16, 15)
s.room("b", 82, 18, 8, 7)
s.room("b", 2, 14, 6, 26)
s.room("a", 22, 24, 46, 3)
s.room("a", 62, 32, 32, 28)
s.room("b", 68, 37, 20, 16)
s.room("a", 20, 38, 24, 3)
s.room("a", 4, 56, 52, 5)

if __name__ == "__main__":
    s.save(str(HERE / "race.json"),
           concept="여섯이 같은 복도를 저마다 달린다. 죽으면 마지막 비콘부터라, 서두르면 오히려 늦는다.",
           dilemmas=["지금 뛰어들까, 한 바퀴 더 볼까. 보는 동안 남은 앞서간다.",
                     "앞사람 뒤에 붙을까, 혼자 갈까. 앞사람이 죽는 것을 보면 순서를 공짜로 배운다."],
           void="Space", floor=[{"from": "A", "pad": "Plating", "bomb": "Rusty Pit"}, {"from": "E", "pad": "High Plating", "bomb": "Elevated Catwalk"},
                                {"from": "I", "pad": "High Plating", "bomb": "Rusty Pit"}],
           units={"runner": "Zerg Zergling", "mine": "Terran Firebat", "beam": "Zerg Broodling", "guard": "Protoss Zealot", "scout": "Terran Marine",
                  "warn": "Zerg Scourge", "beacon": "Terran Beacon", "goal": "Protoss Beacon"},
           players=6, party=4, level="normal", rules={"win": "first", "back": "beacon"}, lives="endless",
           beacons={"D": 1, "G": 1, "J": 1, "L": 1}, board="stage",
           sounds={"checkpoint": "sound\\Misc\\Button.wav", "arrive": "sound\\Misc\\TRescue.wav"},
           text={
               "title": "복도 경주",
               "description": "먼저 끝 방에 닿는 한 사람만 이깁니다.\n죽으면 마지막 비콘부터 다시 달립니다.",
               "force_players": "선수", "force_bombs": "기지",
               "welcome": "\x03{title} 출발!\n\x02밝은 바닥은 안전하고 \x06어두운 복도\x02만 위험합니다.\n\x02죽어도 \x07계속 다시\x02 나옵니다.",
               "objectives": "\x03끝 방까지 먼저 달리세요\n\x07이기는 법: \x02가장 먼저 도착\n\x06지는 법: \x02다른 사람이 먼저 도착\n\x02가스 숫자가 \x04지금 복도\x02입니다.",
               "stage": "\x03복도 {n}\x02 \x04{name}",
               "checkpoint": "\x07비콘을 밟았습니다.\x02 이제 죽어도 여기서 나옵니다.",
               "respawn": "\x06죽었습니다!\x02 마지막 비콘에서 다시 갑니다.",
               "first": "\x03누가 끝 방에 닿았습니다!\x02 경주가 끝났습니다.",
               "win": "\x071등!\x02 가장 먼저 도착했습니다.", "lose": "\x06늦었습니다.\x02 다음에는 먼저 가세요.",
               "board": "지금 복도",
               "briefing": ["여섯이 저마다 따로 달리는 경주입니다.",
                            "작은 유닛이 떠 있는 칸은 곧 터집니다.",
                            "돌아다니는 경비에 닿아도 죽습니다.",
                            "먼저 끝 방에 닿는 사람이 이깁니다."]})
