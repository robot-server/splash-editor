"""설계의 맵 그림을 그리는 도구. 좌표를 세어 가며 글자를 찍지 않아도 되게 한다.

    s = Sketch(64, 64, "desert", scenery={"a": "Dirt", "b": "High Dirt"})
    s.start(6, 40, (6, 4))                                  # 출발점의 왼쪽 위와 크기
    s.go("right", "이름", ["1111  ", " 2 1  ", "   122"], ["rock 1 840", "rock 2 840"], (6, 4))      # 폭탄 길과 다음 안전지대
    s.go("up", "이름", ["1122"], ["rock 1 590", "rock 2 590"], (6, 5), slide=2)
    s.land("a", 40, 20, 12, 8)          # 길을 다 그린 뒤에. 길 가까이는 알아서 비운다
    s.save("내설계.json", concept=..., ...)

쓰는 법과 구도 본보기, 폭탄 길 짜는 법은 NOTES.md, 한 장을 통째로 그린 예는 examples/climb.py 에 있다.
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

# 지형을 못 걷는 지형 위에 칠했을 때 걸을 수 있는 기슭이 번지는 거리(가로, 세로 타일).
# 타일셋마다 모든 지형을 12x12 로 칠하고 다시 읽어 쟀다. 여기에 두 칸을 더 비운다.
SHORE = json.loads((Path(__file__).resolve().parent / "shore.json").read_text(encoding="utf-8"))


def beach(tileset: str, ground: str) -> tuple[int, int]:
    """이 지형을 길에서 띄워야 하는 거리(가로, 세로 타일)."""
    x, y = SHORE[tileset][ground]
    return x + 2, y + 2


def turn(rows: list[str], way: str) -> list[str]:
    """왼쪽에서 오른쪽으로 가는 그림을 way(right, left, up, down) 쪽으로 가는 그림으로 돌린다."""
    if way == "right":
        return rows
    if way == "left":
        return [row[::-1] for row in rows]
    down = ["".join(column) for column in zip(*rows)]
    return down if way == "down" else down[::-1]


class Sketch:
    def __init__(self, width: int, height: int, tileset: str, scenery: dict[str, str]):
        self.width, self.height, self.tileset, self.scenery = width, height, tileset, scenery
        self.at: dict[tuple[int, int], str] = {}
        self.stages: list[dict] = []
        self.bosses: list[dict] = []            # 폭탄 길 그림에 @ 를 그리면 그 스테이지와 칸
        self.square = ""                        # 네모로 깐 장식 지형의 글자

    def put(self, x: int, y: int, rows: list[str]) -> None:
        for j, row in enumerate(rows):
            for i, c in enumerate(row):
                spot = (x + i, y + j)
                if c == " ":
                    continue
                if spot in self.at or not (0 <= spot[0] < self.width and 0 <= spot[1] < self.height):
                    raise ValueError(f"{spot} 에 '{c}' 를 그릴 수 없습니다. 이미 '{self.at.get(spot, '맵 밖')}' 입니다")
                self.at[spot] = c

    def start(self, x: int, y: int, size: tuple[int, int]) -> None:
        """출발점."""
        self.last = (x, y, *size)
        self.pad("A", *self.last)

    def go(self, way: str, name: str, rows: list[str], steps: list[str], size: tuple[int, int],
           slide: int = 0, enter: int = 0, warn: int = 0, movers: list | None = None) -> None:
        """마지막 안전지대에서 way 쪽으로 폭탄 길을 잇고, 그 끝에 크기 size 의 안전지대를 놓는다.

        rows 는 왼쪽에서 오른쪽으로 가는 그림이다. 첫 열이 앞 안전지대에, 끝 열이 다음 안전지대에 닿는다. 가운데를 맞춰 붙이고, enter 는 폭탄 길을, slide 는
        다음 안전지대를 옆으로 민다(오른쪽이나 아래가 +). warn 은 터지기 몇 ms 앞에서 알릴지, movers 는 돌아다니는 장애물
        [("역할", [(열, 줄), …])] 이다. 열과 줄은 돌리기 전 rows 의 칸이고 0 부터 센다.
        """
        wide = len(rows[0]) - 1
        put = {"right": lambda c, r: (c, r), "left": lambda c, r: (wide - c, r), "down": lambda c, r: (r, c), "up": lambda c, r: (r, wide - c)}[way]
        rows = turn(rows, way)
        x, y, w, h = self.last
        long, tall = len(rows[0]), len(rows)
        if way in ("left", "right"):
            at = (x + w if way == "right" else x - long, y + (h - tall) // 2 + enter)
            to = (at[0] + long if way == "right" else at[0] - size[0], at[1] + (tall - size[1]) // 2 + slide)
        else:
            at = (x + (w - long) // 2 + enter, y + h if way == "down" else y - tall)
            to = (at[0] + (long - size[0]) // 2 + slide, at[1] + tall if way == "down" else at[1] - size[1])
        extra = {"warn": warn} if warn else {}
        if movers:
            extra["movers"] = [{"unit": role, "path": [[at[0] + a, at[1] + b] for a, b in (put(*p) for p in path)]} for role, path in movers]
        self.stage(name, *at, rows, steps, **extra)
        self.last = (*to, *size)
        self.pad(chr(ord("A") + len(self.stages)), *self.last)

    def pad(self, letter: str, x: int, y: int, w: int, h: int) -> None:
        """안전지대."""
        self.put(x, y, [letter * w] * h)

    def stage(self, name: str, x: int, y: int, rows: list[str], steps: list[str], **extra) -> None:
        """폭탄 구간. (x, y) 는 그림의 왼쪽 위다. 갈림길 사이는 빈칸으로 둔다. @ 는 보스가 설 칸이다(선택 항목 boss)."""
        for j, row in enumerate(rows):
            if "@" in row:
                self.bosses.append({"stage": len(self.stages) + 1, "at": [x + row.index("@"), y + j]})
        rows = [row.replace("@", " ") for row in rows]
        self.put(x, y, rows)
        self.stages.append({"name": name, "steps": steps, **extra})

    def land(self, letter: str, cx: float, cy: float, rx: float, ry: float, rough: float = .25) -> None:
        """울퉁불퉁한 장식 땅. 다른 장식 땅 위에 겹쳐 그리면 덮는다. 길을 다 그린 뒤에 부른다."""
        rng = random.Random(f"{letter}{cx}{cy}{rx}{ry}")
        waves = [(k, rng.uniform(0, math.tau), rng.uniform(.4, 1) / k) for k in (2, 3, 5, 7)]
        far_x, far_y = beach(self.tileset, self.scenery[letter])
        near = {(x + a, y + b) for (x, y), c in self.at.items() if not c.islower()
                for a in range(-far_x, far_x + 1) for b in range(-far_y, far_y + 1)}
        for y in range(self.height):
            for x in range(self.width):
                turned = math.atan2((y - cy) / ry, (x - cx) / rx)
                edge = 1 + rough * sum(size * math.sin(k * turned + shift) for k, shift, size in waves)
                if math.hypot((x - cx) / rx, (y - cy) / ry) < edge and (x, y) not in near:
                    self.at[x, y] = letter

    def room(self, letter: str, x: int, y: int, w: int, h: int) -> None:
        """네모로 까는 장식 땅. 기슭이 없어 길에서 한 칸만 띄우면 된다. 길에 닿는 칸은 비우고, 다른 장식 땅 위에 겹치면 덮는다."""
        near = {(a + i, b + j) for (a, b), c in self.at.items() if not c.islower() for i in (-1, 0, 1) for j in (-1, 0, 1)}
        self.square += "" if letter in self.square else letter
        for spot in ((a, b) for a in range(x, x + w) for b in range(y, y + h)):
            if spot not in near and 0 <= spot[0] < self.width and 0 <= spot[1] < self.height:
                self.at[spot] = letter

    def rows(self) -> list[str]:
        return ["".join(self.at.get((x, y), " ") for x in range(self.width)) for y in range(self.height)]

    def save(self, path: str, **rest) -> None:
        """그림과 스테이지에 나머지 항목(concept, units, text …)을 붙여 설계 파일로 쓴다."""
        if self.bosses:
            given = rest.get("options", {}).get("boss")
            given = given if isinstance(given, list) else [given] if given else []
            if len(given) != len(self.bosses):
                raise ValueError(f"그림에 @ 를 {len(self.bosses)}개 그렸으면 options 의 boss 에 나머지(unit, hp, text)를 그만큼 적으세요")
            made = [{**spot, **one} for spot, one in zip(self.bosses, given)]
            rest["options"] = {**rest["options"], "boss": made if len(made) > 1 else made[0]}
        if self.square:
            rest["rect"] = self.square
        design = {**rest, "tileset": self.tileset, "scenery": self.scenery, "map": self.rows(), "stages": self.stages}
        Path(path).write_text(json.dumps(design, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
