"""Jungle의 Water 제방을 ISOM으로 만들고 Bridge DD2로 양쪽을 잇는다."""

from dataclasses import dataclass

import scmap

JUNGLE = 4
BANK_MARGIN = 3


@dataclass(frozen=True)
class BridgePlan:
    center: tuple[int, int]
    direction: tuple[int, int]
    wide: bool

    @property
    def _shore_sign(self) -> int:
        return self.direction[0] * self.direction[1]

    @property
    def doodad_id(self) -> int:
        if self.wide:
            return 269 if self._shore_sign == 1 else 268
        return 270 if self._shore_sign == 1 else 271

    @property
    def size(self) -> tuple[int, int]:
        return (14, 10) if self.wide else (10, 8)

    @property
    def origin(self) -> tuple[int, int]:
        return scmap.doodad_topleft(*self.center, *self.size)

    @property
    def ends(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """진행 방향을 따라 가까운 쪽과 먼 쪽의 Dirt 접근점."""
        x, y = self.center
        dx, dy = self.direction
        w, h = self.size
        vx, vy = dx * (w // 2 + 2), dy * (h // 2 + 2)
        return (x - vx, y - vy), (x + vx, y + vy)

    @property
    def _bounds(self) -> tuple[int, int, int, int]:
        x, y = self.origin
        w, h = self.size
        return (x - BANK_MARGIN, y - BANK_MARGIN,
                w + 2 * BANK_MARGIN, h + 2 * BANK_MARGIN)

    @property
    def protected(self) -> set[tuple[int, int]]:
        """두대드 바닥과 양쪽 착지 지형을 남겨 둘 타일."""
        x, y, w, h = self._bounds
        return {(tx, ty) for ty in range(y, y + h) for tx in range(x, x + w)}

    def fits_map(self, width: int, height: int) -> bool:
        x, y, w, h = self._bounds
        return x >= 0 and y >= 0 and x + w <= width and y + h <= height

    @property
    def _water_row(self) -> int:
        x, y = self.center
        return y + self._shore_sign * (x // 2) - (self._shore_sign == -1)

    @property
    def _water_span(self) -> int:
        return 2 if self.wide else 0

    def water_strokes(self, width: int, height: int, water: int) -> list[tuple[int, int, int, int]]:
        """물길을 맵 경계까지 긋는 Water 붓질."""
        sign, row, span = self._shore_sign, self._water_row, self._water_span
        return [(x, y, water, 1)
                for x in range(0, width, 2)
                for offset in range(-span, span + 1, 2)
                if 0 <= (y := row - sign * (x // 2) + offset) < height]

    def bank_strokes(self, width: int, height: int, dirt: int) -> list[tuple[int, int, int, int]]:
        """물길 양쪽에서 다리와 맞물릴 제방을 Dirt로 정리하는 붓질."""
        bx, by, bw, bh = self._bounds
        sign, row, span = self._shore_sign, self._water_row, self._water_span
        return [(x, y, dirt, 1)
                for y in range(max(0, by), min(height, by + bh))
                for x in range(max(0, bx), min(width, bx + bw))
                if x % 2 == 0 and (x // 2 + y) % 2 == 0
                and abs(y + sign * (x // 2) - row) > span]

    def strokes(self, width: int, height: int, water: int, dirt: int) -> list[tuple[int, int, int, int]]:
        """제방부터 칠하고 그 사이에 물길을 그린다."""
        return self.bank_strokes(width, height, dirt) + self.water_strokes(width, height, water)


def plan_bridge(x: int, y: int, dx: int, dy: int, *, wide: bool = False) -> BridgePlan:
    """대강의 중심을 두대드가 실제로 붙을 수 있는 가장 가까운 타일에 맞춘다."""
    if dx not in (-1, 1) or dy not in (-1, 1):
        raise ValueError("Bridge 진행 방향에는 가로와 세로 부호(-1 또는 1)가 모두 필요합니다")
    dx, dy = int(dx), int(dy)
    sign = dx * dy
    # 두대드 왼쪽은 ISOM 타일 쌍의 왼쪽과 맞아야 한다. Water 위 두대드의
    # 중심은 기울기에 따라 한 쪽은 물길 좌표 위, 다른 쪽은 한 줄 옆에 온다.
    has_shore_parity = (y + sign * (x // 2)) % 2 == (sign == -1)
    if x % 2 == 0:
        x += 1 if has_shore_parity else -1
    elif not has_shore_parity:
        y -= 1
    return BridgePlan((x, y), (dx, dy), wide)


def place_bridge(cli: scmap.Cli, plan: BridgePlan) -> bool:
    """양쪽 제방이 다리 안에서 새로 이어질 때만 DD2를 저장한다."""
    info = cli.info()
    if info["tileset_id"] != JUNGLE or not plan.fits_map(info["width"], info["height"]):
        return False
    if not cli.doodad_fits(plan.doodad_id, *plan.center):
        return False

    x0, y0, w, h = plan._bounds
    before = scmap.walk_grid(cli, JUNGLE, x0, y0, w, h)
    first, second = (scmap.nearest_walkable(before, (x - x0) * 4 + 2, (y - y0) * 4 + 2, radius=6)
                     for x, y in plan.ends)
    if first is None or second is None or scmap.walk_reachable(before, first, second):
        return False

    def banks_connect(candidate: scmap.Cli) -> bool:
        after = scmap.walk_grid(candidate, JUNGLE, x0, y0, w, h)
        return scmap.walk_reachable(after, first, second)

    return scmap.try_place_doodad(cli, plan.doodad_id, *plan.origin, *plan.size, banks_connect)
