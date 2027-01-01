"""버려진 기지의 발전소: 네모난 복도 셋이 발전기 방으로 모인다. 벽과 바닥을 모두 타일로 깐다."""
from land import VOID, rect


def tiles(w, h):
    plant = rect(34, 52, 28, 22)                                              # 발전기 방
    west = rect(4, 4, 14, 10) | rect(8, 14, 8, 24) | rect(16, 30, 20, 8) | rect(38, 30, 8, 22) | rect(34, 30, 6, 8)     # 북서 격납고에서 오는 복도
    east = rect(76, 6, 16, 12) | rect(80, 18, 8, 28) | rect(62, 60, 26, 8) | rect(80, 46, 8, 16) | rect(68, 26, 12, 10)  # 북동 창고. 옆방 하나가 붙어 있다
    south = rect(4, 66, 14, 10) | rect(4, 46, 8, 20) | rect(12, 46, 16, 8) | rect(22, 54, 6, 8) | rect(26, 60, 8, 8)      # 서쪽 뒷문
    shops = [rect(4, 84, 88, 10)]                                              # 비상 장치 여섯 대가 한 줄로 선 조종실
    posts = [rect(x, y, 2, 2) for x, y in ((38, 56), (56, 56), (38, 68), (56, 68))]        # 발전기 방의 기둥
    floor = [("Dirt", west), ("Mud", south), ("Asphalt", east), ("Asphalt", plant - set().union(*posts))] + [("Asphalt", s) for s in shops]       # 복도마다 바닥이 달라 어디인지 안다
    floor += [("Rocky Ground", rect(6, 6, 10, 6) | rect(78, 9, 10, 6) | rect(6, 68, 10, 6) | rect(70, 28, 8, 6)), ("Grass", rect(20, 32, 12, 4) | rect(8, 50, 4, 12)),
              ("Dirt", rect(66, 62, 14, 4) | rect(82, 20, 4, 20) | rect(42, 54, 12, 7))]
    return {"floor": floor, "wall": True, "rest": VOID}
