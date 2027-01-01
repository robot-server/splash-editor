"""여러 파일이 함께 쓰는 것: 공용 도구 불러오기, 설치본 읽기, 게임의 수."""
import functools
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, *[".."] * 5))
sys.path[:0] = [os.path.join(ROOT, "tools", "mapgen"), HERE]
sys.path.append(os.path.join(HERE, "..", "..", "scripts"))
import scmap     # noqa: E402
import unit_facts     # noqa: E402

FOE, SIDE, NEUTRAL = 8, 7, 12     # 적, 함정에서 나온 적(다 잡았는지 따로 센다), 서 있는 사람들
CYCLE = 1.26                      # 하이퍼 트리거 없이 트리거가 한 바퀴 도는 초
FRAMES = 1000 / 42                # 1초의 프레임 수(Fastest)
MULTIPLY = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1), 0: (1, 1, 1)}   # 공격 형태 → 소·중·대형
TILESETS = ("Badlands", "Space Platform", "Installation", "Ashworld", "Jungle", "Desert", "Ice", "Twilight")
# 초에 가는 타일. 표에 없으면 공용 표(unit_facts.pace)에서 읽는다
SPEED = {2: 6.6, 3: 3.4, 19: 6.6, 17: 3.4, 32: 3, 37: 4.1, 38: 2.7, 53: 3.4, 54: 4.9, 39: 3.8, 43: 5, 47: 3.7, 65: 3, 77: 4.5, 66: 3.8, 78: 3.8, 67: 2.4, 68: 3.7, 70: 3.7, 72: 1.9, 8: 5, 11: 5, 12: 1.9, 49: 5, 51: 3, 75: 3.7, 61: 3.7, 76: 3, 48: 3}


class RecipeError(Exception):
    pass


def install():
    path = os.environ.get("SC_INSTALL")
    if not path:
        raise RecipeError("SC_INSTALL 에 StarCraft 설치 폴더를 적어 주세요.")
    return path


@functools.lru_cache(1)
def unit_table():
    """설치본 units.dat·weapons.dat. {번호: 줄}"""
    out = subprocess.run([scmap.find_cli(), "unit-stats", install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if out.returncode:
        raise RecipeError("설치본을 읽지 못했습니다: " + out.stderr.decode("utf-8", "replace").strip())
    return {int(k): v for k, v in json.loads(out.stdout).items()}
