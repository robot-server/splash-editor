"""타일을 네모로 바로 까는 땅(ground.rect). 반듯한 방, 좁은 골목, 얇은 벽을 그릴 때 쓴다. 붓으로 그린 땅(areas)과 섞어도 된다.

벽은 건물 지형의 앞면 두 타일을 번갈아 놓은 것이고 왼쪽 타일은 짝수 칸, 오른쪽 타일은 홀수 칸에 온다(zombie-survival/rooms.py 와 같은 방법)."""
from __future__ import annotations

import random

# 타일셋마다 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 그 아래 받침 왼쪽, 받침 오른쪽). 없는 타일셋은 벽 없이 바깥 지형이 바로 붙는다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def cells(rects):
    return {(x + i, y + j) for x, y, w, h in rects for i in range(w) for j in range(h)}


class Tiles:
    def __init__(self, scmap, cli, ground, seed):
        self.c, self.g, self.ts, self.seed = cli, ground, ground["tileset"], seed
        self.name = {v: k for k, v in cli.terrain_types().items()}            # 지형 번호 → 이름
        self.table, self.flat = scmap.tileset_tiles(cli, self.ts), {}
        for group, name in sorted(scmap.group_terrain_name(self.ts).items()):
            self.flat.setdefault(name, []).append(group)
        self.pair = lambda g: scmap._pair_variants(self.table, g[0], g[1])
        solid = lambda g, v: self.table.get(g << 4 | v) and not self.table[g << 4 | v][4]      # 조금도 못 걷는 그림만
        self.wall = WALLS.get(self.ts)
        self.looks = [v for v in range(16) if solid(self.wall[0], v) and solid(self.wall[1], v) and self.table.get(self.wall[2] << 4 | v) and self.table.get(self.wall[3] << 4 | v)][:4] if self.wall else []

    def floor(self, terrain, x, y):
        """평평한 바닥 한 칸. 가로 두 칸이 한 짝이라 같은 번호를 쓴다."""
        name = self.name.get(terrain)
        if len(self.flat.get(name, ())) < 2:
            raise ValueError(f"지형 {terrain}({name}) 은 네모로 깔 평평한 그림이 없습니다. 쓸 수 있는 번호: {', '.join(f'{k} {v}' for k, v in sorted(self.name.items()) if len(self.flat.get(v, ())) > 1)}")
        rng, pool = random.Random(f"{self.seed}:{x // 2}:{y}:{name}"), self.pair(self.flat[name])
        plain = [v for v in pool if v < 5] or pool                            # 뒤 번호는 얼룩이 있는 무늬다
        return self.flat[name][x % 2] << 4 | rng.choice(plain if rng.random() < .95 else pool)

    def paint(self, grid, w, h, brushed):
        """grid 를 고친다. brushed 는 붓으로 그린 땅의 칸이고, 맞닿은 곳은 벽 없이 트인다."""
        mine, look = cells(self.g.get("rect", [])), {}
        put = lambda x, y, t: grid[y].__setitem__(x, t) if 0 <= x < w and 0 <= y < h else None
        face = lambda x, low: self.wall[(2 if low else 0) + x % 2] << 4 | look.setdefault(x // 8, random.Random(f"{self.seed}:벽{x // 8}").choice(self.looks))
        ring = {(x + i, y + j) for x, y in mine for i in (-1, 0, 1) for j in (-1, 0, 1)} - mine - brushed if self.wall else set()
        for x, y in ring:
            if (x, y + 1) not in ring | mine | brushed and ((x, y - 1) in mine or (x - 1, y - 1) in mine or (x + 1, y - 1) in mine):
                put(x, y + 1, face(x, True))
        for x, y in ring:
            put(x, y, face(x, False))
        for x, y in mine:
            put(x, y, self.floor(self.g["floor"], x, y))
        return mine

    def fill(self, grid, rect, terrain, mine):
        """네모로 깐 땅 위의 무늬."""
        for x, y in cells([rect]) & mine:
            grid[y][x] = self.floor(terrain, x, y)
