"""예시 설계 squad.json 을 그린 파일. python3 examples/squad.py 로 다시 쓴다.

절반은 살아서 와야 문이 열리고, 앞쪽은 총도 없는 메딕으로 숨어 가다가 가운데에서 저글링으로 바뀌어 마지막에 보스를 잡는다.
보고 배우는 것이니 새 맵은 빈 파일에서 그린다.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from sketch import Sketch  # noqa: E402

s = Sketch(96, 96, "jungle", scenery={"a": "Dirt", "b": "Jungle", "c": "Raised Jungle"})
s.start(10, 82, (8, 6))

# 메딕으로 숨어 간다. 느리니 박자도 느리다. 큰 방은 줄이 쓸고 지나간다.
s.go("right", "덤불에 숨으며", ["2   1   2", "112211221"], ["vine 1 1008", "vine 2 1008"], (8, 6))
s.go("right", "둘씩 짝지어 건너기", ["112211 ", "2    1 ", "2    22", "112  1 ", "  2211 "],
     ["vine 1 1008", "vine 2 1008"], (8, 6))
s.go("right", "순찰 두 마리", [".  .  .  ", ".........", "  .  .  ."], [], (9, 6), movers=[("tiger", [(0, 1), (8, 1)])])
s.go("right", "밀려오는 물", ["  .   .   ", "1234567899", "    .   . "], ["water 1>8 168", "water 9 1512"], (9, 7))
s.go("up", "세 번 접힌 길", ["112  33", "  2  2 ", "  3  2 ", "  3311 "], ["vine 1 924", "vine 2 924", "vine 3 924"], (12, 7), warn=504)

# 여기부터 저글링. 빨라진 만큼 바빠진다.
s.go("left", "달라진 발로 달리기", ["  3    1 ", "221133221", "   2   3 "], ["rock 1 504", "rock 2 504", "rock 3 504"], (8, 6))
s.go("left", "호랑이 우리", ["......", ".    .", ".    .", "......"], [], (9, 7),
     movers=[("tiger", [(0, 0), (5, 0), (5, 3), (0, 3), (0, 0)]), ("tiger", [(5, 3), (0, 3), (0, 0), (5, 0), (5, 3)])])
s.go("up", "물과 돌", ["   2   1 ", "123456789", "  1    2 "], ["water 1>8 84", "water 9 1512"], (8, 6))
s.go("left", "한 걸음에 한 번", ["1212 ", "   1 ", " 212 ", " 1   ", " 2121"], ["rock 1 420", "rock 2 420"], (12, 7))
s.go("up", "사원의 주인", ["  231  ", "  1@2  ", "3123123", "  3    "], ["rock 1 840", "rock 2 840", "rock 3 840"], (14, 8))

s.land("a", 8, 58, 26, 12)
s.land("b", 6, 60, 14, 8)
s.land("a", 80, 34, 30, 18)
s.land("b", 82, 32, 20, 12)
s.land("c", 86, 30, 10, 5)
s.land("a", 48, 6, 60, 9)
s.land("b", 62, 3, 22, 5)
s.land("a", 5, 30, 14, 14)
s.land("b", 2, 28, 7, 8)
s.land("a", 48, 95, 40, 3)

if __name__ == "__main__":
    s.save(str(HERE / "squad.json"),
           concept="정글을 지나 사원까지 가야 하는데, 절반이 살아서 오지 않으면 문이 안 열린다.",
           dilemmas=["먼저 닿은 사람은 기다릴 수밖에 없다. 서두르다 죽으면 모두가 진다.",
                     "목숨이 남은 사람을 먼저 보낼까, 아껴 둘까.",
                     "보스를 한 대 더 때릴까, 그만 맞고 빠질까."],
           void="Water", floor=[{"from": "A", "pad": "High Dirt", "bomb": "Raised Jungle"}, {"from": "F", "pad": "Temple", "bomb": "Jungle"}],
           units={"runner": "Terran Medic", "vine": "Zerg Drone", "water": "Zerg Broodling", "rock": "Terran Firebat", "tiger": "Zerg Hydralisk",
                  "warn": "Zerg Mutalisk", "beacon": "Zerg Beacon", "goal": "Protoss Beacon"},
           players=6, party=4, level="normal", rules={"advance": "half", "short": "lose"}, lives=[8, 2, 2, 1, 1, 1],
           beacons={"D": 1, "F": {"bodies": 1, "runner": "Zerg Zergling"}, "H": 1, "J": 2},
           board="deaths", sounds={"checkpoint": "sound\\Misc\\PRescue.wav", "out": "sound\\Misc\\Buzz.wav"},
           options={"boss": {"unit": "Fenix (Zealot)", "hp": 700, "text": {
               "name": "사원지기", "appear": "\x06{name} 등장!\x02 잡아야 문이 열립니다.\n\x02터진 자리로 들어가 \x03함께 때리세요.\x06 보스도 때립니다.",
               "blocked": "\x06{name}\x02 때문에 문이 안 열립니다.", "down": "\x07{name} 쓰러짐!\x02 폭탄이 곧 꺼집니다. \x03절반이\x02 올라가세요.",
               "briefing": "마지막에 보스가 있습니다. 보스도 때리니 나눠 맞으며 함께 치세요."}}},
           text={
               "title": "정글 분대",
               "description": "넷이면 둘, 여섯이면 셋이 살아서 와야 합니다.\n사원의 보스를 잡으면 이깁니다.",
               "force_players": "분대", "force_bombs": "정글",
               "welcome": "\x03{title}\n\x02밝은 흙은 안전하고 \x06풀숲 길\x02은 정해진 순서로 터집니다.\n\x03절반\x02이 살아서 와야 다음 길이 열립니다.",
               "objectives": "\x03절반이 살아서 사원까지\n\x07승리: \x02보스를 잡고 절반이 올라간다\n\x06패배: \x02살아 있는 사람이 절반보다 적어진다\n\x02미네랄은 \x04남은 목숨\x02, 가스는 \x04지금 길",
               "lives": "여분 목숨 \x04{lives}개\x02로 시작합니다. 비콘에서 다시 찹니다.",
               "stage": "\x03{n}번 길\x02 / \x04{name}",
               "checkpoint": "\x07모두 되살아났습니다.\x02 한 사람에 \x04{bodies}마리",
               "swap": "\x03이제 저글링입니다.\x02 빨라졌으니 유닛을 다시 고르세요.",
               "wait": "\x07닿았습니다!\x02 절반이 올 때까지 기다리세요.",
               "respawn": "\x06목숨을 하나 썼습니다.\x02 길 앞에서 다시 갑니다.",
               "out": "\x06목숨이 없습니다.\x02 다음 비콘까지 구경합니다.",
               "win": "\x07사원을 되찾았습니다!\x02 승리!", "lose": "\x06살아남은 사람이 모자랍니다.\x02 패배",
               "board": "죽은 횟수",
               "briefing": ["정글을 지나 사원까지 갑니다.",
                            "한 명만 와서는 안 됩니다. 절반이 살아서 와야 합니다.",
                            "처음에는 메딕이고, 가운데 비콘에서 저글링으로 바뀝니다."]})
