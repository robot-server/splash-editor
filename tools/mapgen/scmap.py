#!/usr/bin/env python3
"""splash-cli 를 파이썬에서 두드리는 얇은 껍데기.

맵을 만드는 스크립트들이 함께 쓴다. CLI 출력은 사람이 읽는 한국어라
갈라 읽는 자리를 여기 한 곳에 모아 둔다 — 출력 꼴이 바뀌면 여기만 고친다.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable

# --- 유닛 번호 (자주 쓰는 것만) ---
START_LOCATION = 214
MINERAL_1, MINERAL_2, MINERAL_3 = 176, 177, 178
MINERALS = (MINERAL_1, MINERAL_2, MINERAL_3)
VESPENE_GEYSER = 188

# 자원량 기본값 — 공식 리그 맵 56개에서 미네랄 1500 이 54개, 가스 5000 이
# 53개였다. 다른 값을 쓸 까닭이 없으면 이것을 쓴다.
MINERAL_AMOUNT = 1500
GAS_AMOUNT = 5000

TILE = 32  # 타일 한 칸의 픽셀

# Fastest에서 Countdown Timer와 Elapsed Time의 1단위는 실제 약 0.672초다.
GAME_TIME_UNIT = 0.672


def game_ticks(seconds: int) -> int:
    """Fastest 실제 초를 Countdown Timer·Elapsed Time 값으로 바꾼다.

    화면에 나오는 카운트다운 숫자와 프로필의 초를 같게 둘 때는 부르지 않는다.
    그 숫자는 이미 게임 시간이다. 안내한 실제 시간과 맞출 때만 쓴다.
    """
    if seconds <= 0:
        return 0
    return max(1, round(seconds / GAME_TIME_UNIT))

# **놓으면 게임이 튕기는 유닛.** 리마스터에서 베타 시절 더미 유닛 대부분은
# 튕기지 않게 고쳐졌지만 아래는 여전히 튕긴다 (스타 에디터 아카데미 실측).
CRASHING_UNITS = {
    "Allan Turret", "Duke Turret type 1", "Duke Turret type 2",
    "Goliath Turret", "Tank Turret type 1", "Tank Turret type 2",
    "Terran Tank Turret", "Terran Goliath Turret",
}


class CliError(RuntimeError):
    pass


def find_cli() -> str:
    """splash-cli 를 찾는다. 환경변수 > 빌드 폴더 > PATH 차례."""
    env = os.environ.get("SPLASH_CLI")
    if env:
        if not os.path.exists(env):
            raise CliError(f"SPLASH_CLI 가 가리키는 파일이 없습니다: {env}")
        return env

    here = os.path.dirname(os.path.realpath(__file__))
    # 스크립트 위치에서 저장소 뿌리까지 올라가며 빌드 결과물을 찾는다.
    probe = here
    for _ in range(8):
        for build in ("build", "build-cli"):
            candidate = os.path.join(probe, build, "src", "cli", "splash-cli")
            if os.path.exists(candidate):
                return candidate
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent

    found = shutil.which("splash-cli")
    if found:
        return found
    raise CliError(
        "splash-cli 를 찾지 못했습니다. 먼저 빌드하세요:\n"
        "  cmake -S . -B build-cli -G Ninja -DSPLASH_BUILD_GUI=OFF -DSPLASH_BUILD_TESTS=OFF\n"
        "  cmake --build build-cli\n"
        "또는 SPLASH_CLI 에 경로를 지정하세요.")


def find_install() -> str:
    """StarCraft 설치 폴더. 지형·트리거 작업에 반드시 필요하다."""
    env = os.environ.get("SC_INSTALL")
    if env:
        return env
    raise CliError(
        "StarCraft 설치 폴더가 필요합니다. SC_INSTALL 에 지정하세요.\n"
        "  예: export SC_INSTALL=/path/to/StarCraft\n"
        "제대로 잡혔는지는 `splash-cli assets <경로>` 로 봅니다.")


class Cli:
    """한 맵을 붙들고 명령을 잇달아 보내는 손잡이."""

    def __init__(self, path: str, install: str | None = None, quiet: bool = True):
        self.path = path
        self.cli = find_cli()
        self._install = install
        self.quiet = quiet

    @property
    def install(self) -> str:
        if self._install is None:
            self._install = find_install()
        return self._install

    def run(self, *args: str, timeout: int = 300) -> str:
        """맵을 건드리지 않는 명령. 표준출력을 돌려준다."""
        proc = subprocess.run([self.cli, *args], capture_output=True, timeout=timeout)
        out = proc.stdout.decode("utf-8", "replace")
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise CliError(f"{' '.join(args[:3])} 실패: {err or out.strip()}")
        return out

    def edit(self, *args: str, timeout: int = 300) -> str:
        """맵을 고치는 명령. 언제나 --in-place 로 제자리에 쓴다.

        --in-place 는 옆에 먼저 쓰고 바꿔치기하므로, 쓰다 멈춰도 원본이
        남는다.
        """
        if args and args[0] == "terrain":
            self._tile_grid = None
        return self.run(*args, "--in-place", timeout=timeout)

    # --- 읽기 ---

    def info(self) -> dict:
        out = self.run("info", self.path)
        fields = {}
        for line in out.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                fields[key.strip()] = value.strip()

        def number(key, default=0):
            m = re.search(r"-?\d+", fields.get(key, ""))
            return int(m.group()) if m else default

        size = re.search(r"(\d+)\s*x\s*(\d+)", fields.get("크기", ""))
        tileset = re.search(r"(.+?)\s*\((\d+)\)", fields.get("타일셋", ""))
        return {
            "name": fields.get("이름", ""),
            "width": int(size.group(1)) if size else 0,
            "height": int(size.group(2)) if size else 0,
            "tileset": tileset.group(1) if tileset else "",
            "tileset_id": int(tileset.group(2)) if tileset else -1,
            "version": fields.get("버전", ""),
            "units": number("유닛"),
            "locations": number("로케이션"),
            "triggers": number("트리거"),
            "strings": number("문자열"),
            "protected": fields.get("보호", "아니오") != "아니오",
        }

    _UNIT_RE = re.compile(
        r"^\s*(\d+)\s+(-?\d+),\s*(-?\d+)\s+P\s*(\d+)\s+(.+?)\s+\((\d+)\)"
        r"(?:\s+자원\s+(\d+))?"
        r"(?:\s+\[[^\]]*\])*\s*$")  # [무적]·[애드온 3] 같은 표시가 뒤에 붙는다

    def units(self) -> list[dict]:
        out = self.run("unit", "list", self.path, "--limit", "100000")
        units = []
        for line in out.splitlines():
            m = self._UNIT_RE.match(line)
            if m:
                units.append({
                    "index": int(m.group(1)),
                    "x": int(m.group(2)), "y": int(m.group(3)),
                    "owner": int(m.group(4)),
                    "type_name": m.group(5).strip(),
                    "type": int(m.group(6)),
                    "resource": int(m.group(7)) if m.group(7) else None,
                })
        return units

    def tiles(self, x: int = 0, y: int = 0, w: int | None = None, h: int | None = None):
        """지형 타일을 2차원 표로. 기본은 맵 전체."""
        if w is None or h is None:
            info = self.info()
            w, h = w or info["width"], h or info["height"]
        out = self.run("terrain", "show", self.path, str(x), str(y), str(w), str(h))
        rows = {}
        for line in out.splitlines():
            m = re.match(r"^\s*(\d+)\s*\|\s*(.*)$", line)
            if m:
                rows[int(m.group(1))] = [int(t, 16) for t in m.group(2).split()]

        return [rows[k] for k in sorted(rows)]

    def doodad_catalogue(self) -> list[dict]:
        """이 맵 타일셋의 두대드 목록. (번호, 가로, 세로, 갈래)"""
        out = self.run("doodad", "list", self.path, "--catalogue",
                       "--install", self.install)
        items = []
        for line in out.splitlines():
            m = re.match(r"^\s*(\d+)\s+(\d+)x\s*(\d+)\s+(.+?)\s*$", line)
            if m:
                items.append({"id": int(m.group(1)), "w": int(m.group(2)),
                              "h": int(m.group(3)), "kind": m.group(4).strip()})
        return items

    def doodads(self) -> list[dict]:
        """이 맵에 **놓여 있는** 두대드. 목록 차례가 곧 `doodad remove` 번호다."""
        out = self.run("doodad", "list", self.path, "--install", self.install)
        items = []
        for line in out.splitlines():
            m = re.match(r"^\s*(\d+)\s+\((\d+), *(\d+)\)\s+타일 "
                         r"\((\d+), *(\d+)\)\s+두대드 (\d+)", line)
            if m:
                items.append({"index": int(m.group(1)),
                              "x": int(m.group(4)), "y": int(m.group(5)),
                              "id": int(m.group(6))})
        return items

    def doodad_fits(self, doodad_id: int, center_x: int, center_y: int) -> bool:
        """현재 MTXM 에 doodad 를 놓을 자리가 타일셋 허용 표와 맞는지 본다."""
        out = self.run("doodad", "fits", self.path, str(doodad_id),
                       str(center_x), str(center_y), "--install", self.install)
        return "배치 가능: 예" in out

    def terrain_types(self) -> dict[str, int]:
        """이 맵 타일셋의 ISOM 지형 이름 → 브러시 번호."""
        out = self.run("terrain", "types", self.path, "--install", self.install)
        types = {}
        for line in out.splitlines():
            m = re.match(r"^\s*(\d+)\s+(.+?)\s+\(index \d+\)\s*$", line)
            if m:
                types[m.group(2).strip()] = int(m.group(1))
        return types

    # --- 고치기 ---

    def isom(self, tile_x: int, tile_y: int, terrain: int, brush: int | None = None):
        """ISOM 붓질 한 번. 좌표는 타일, 안에서 픽셀로 바꾼다.

        ISOM 은 마름모 격자 위에서 움직인다 — 가로는 타일 두 칸이 한 칸이라
        가로 좌표는 짝수로 주는 편이 어긋나지 않는다.
        """
        args = ["terrain", "isom", self.path,
                str(tile_x * TILE), str(tile_y * TILE), str(terrain)]
        if brush is not None:
            args.append(str(brush))
        args += ["--install", self.install]
        self.edit(*args)

    def isom_batch(self, strokes):
        """ISOM 붓질을 한꺼번에 놓는다.

        `strokes` 는 `(타일x, 타일y, 지형)` 또는 `(타일x, 타일y, 지형,
        브러시)` 목록이다. 면을 채울 때는 **브러시 1** 을 명시하는 편이
        낫다 — 큰 브러시는 경계를 예측하기 어렵게 넓힌다.

        붓질마다 명령을 부르면 맵을 열고 저장하는 값이 붓질 값보다 훨씬
        크다 — 천 번 칠하는 데 몇 분이 걸린다. 한 번에 보낸다.
        """
        strokes = list(strokes)
        if not strokes:
            return 0
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                         encoding="utf-8") as f:
            for st in strokes:
                tx, ty, terrain = st[0], st[1], st[2]
                brush = st[3] if len(st) > 3 else None
                line = f"{tx * TILE} {ty * TILE} {terrain}"
                if brush is not None:
                    line += f" {brush}"
                f.write(line + "\n")
            tmp = f.name
        try:
            self.edit("terrain", "isom-batch", self.path, tmp,
                      "--install", self.install, timeout=900)
        finally:
            os.unlink(tmp)
        return len(strokes)

    def paste_tiles(self, tile_x: int, tile_y: int, rows: list[list[int]]):
        """타일 표를 그대로 찍는다 (.tiles 를 만들어 paste)."""
        with tempfile.NamedTemporaryFile("w", suffix=".tiles", delete=False,
                                         encoding="utf-8") as f:
            f.write("splash-tiles 1\n")
            f.write(f"{len(rows[0])} {len(rows)}\n")
            for row in rows:
                f.write(" ".join(f"{v:x}" for v in row) + "\n")
            tmp = f.name
        try:
            self.edit("terrain", "paste", self.path, str(tile_x), str(tile_y), tmp)
        finally:
            os.unlink(tmp)

    def place(self, unit: int | str, tile_x: int, tile_y: int, owner: int = 1,
              sub_x: int = 0, sub_y: int = 0, *, check: bool = True):
        """유닛을 놓는다. 좌표는 타일, sub_* 로 픽셀 단위 미세 조정.

        **맵 밖에 놓으면 게임이 튕긴다.** 생성기가 좌표를 한 칸 잘못
        잡는 일은 흔한데 그 대가가 튕김이다. 여기서 막는다.

        놓으면 튕기는 유닛도 막는다 (포탑 더미 유닛 등).
        지상 유닛·크리쳐는 걸을 수 있는 칸, 건물은 지을 수 있는 칸만 받는다.
        건물은 겹쳐도 된다. 유닛은 최초 칸이 불법이면 가까운 합법 칸으로 옮긴다.
        """
        if isinstance(unit, str) and unit in CRASHING_UNITS:
            raise CliError(f"'{unit}' 은 배치하면 게임이 튕깁니다. "
                           f"놓지 않습니다.")
        info = self.info()
        w, h = info["width"], info["height"]
        if check and isinstance(unit, str):
            spot = self.nearest_legal(unit, tile_x, tile_y, w, h)
            self._role_table()
            if spot is None and self._roles.get(unit) == "building":
                # 유즈맵 건물은 통로 타일 위에 놓인다. 자원은 여기서 바닥을 덮지 않는다.
                self.stamp_footprint(unit, tile_x, tile_y)
                spot = self.nearest_legal(unit, tile_x, tile_y, w, h)
            if spot is None:
                raise CliError(f"{unit} 을 ({tile_x},{tile_y}) 근처에 "
                               f"합법 지형으로 놓지 못했습니다.")
            tile_x, tile_y = spot
        if not (0 <= tile_x < w and 0 <= tile_y < h):
            raise CliError(f"맵 밖에 유닛을 놓으려 했습니다: "
                           f"({tile_x},{tile_y}) — 맵은 {w}x{h} 입니다. "
                           f"그대로 두면 게임이 튕깁니다.")
        self.edit("unit", "place", self.path, str(unit),
                  str(tile_x * TILE + sub_x), str(tile_y * TILE + sub_y),
                  "--owner", str(owner))

    def _role_table(self) -> dict:
        if getattr(self, "_roles", None) is None:
            raw = json.loads(self.run("unit-stats", self.install, "--json"))
            roles = {}
            feet = {}
            for row in raw.values():
                name = row.get("name") or ""
                group = int(row.get("staredit_group") or 0)
                if name.startswith("Mineral Field") or "Vespene" in name:
                    role = "resource"
                elif group & 0x10:
                    role = "building"
                elif row.get("flyer"):
                    role = "air"
                else:
                    role = "ground"
                roles[name] = role
                feet[name] = unit_footprint(
                    name, role, int(row.get("place_w") or 0),
                    int(row.get("place_h") or 0))
            self._roles = roles
            self._feet = feet
        return self._roles

    def _prop_at(self, tx: int, ty: int):
        if getattr(self, "_tile_props", None) is None:
            info = self.info()
            self._tile_props = tileset_tiles(self, info["tileset_id"])
        grid = getattr(self, "_tile_grid", None)
        if grid is None:
            info = self.info()
            grid = self.tiles(0, 0, info["width"], info["height"])
            self._tile_grid = grid
        if not grid or not (0 <= ty < len(grid) and 0 <= tx < len(grid[0])):
            return None
        return self._tile_props.get(grid[ty][tx])

    def nearest_legal(self, unit: str, tile_x: int, tile_y: int,
                      width: int, height: int):
        """역할에 맞는 가장 가까운 칸. 없으면 None.

        건물·자원은 발자국 전체가 같은 높이에서 걷고 지을 수 있어야 한다.
        지상 유닛·크리쳐·비콘은 발자국이 걸을 수 있으면 된다. 스타팅은
        한 칸만 보고, 불법이면 옮기지 않는다.
        """
        self._role_table()
        role = self._roles.get(unit, "ground")
        fw, fh = self._feet.get(unit, (1, 1))
        if unit == "Start Location":
            role, fw, fh = "ground", 1, 1

        def ok(tx: int, ty: int) -> bool:
            if role == "air":
                return 0 <= tx < width and 0 <= ty < height
            elev = None
            for xx, yy in footprint_cells(tx, ty, fw, fh):
                if not (0 <= xx < width and 0 <= yy < height):
                    return False
                p = self._prop_at(xx, yy)
                if p is None or not p[1]:
                    return False
                if role in ("building", "resource") and not p[2]:
                    return False
                if role in ("building", "resource"):
                    if elev is None:
                        elev = p[0]
                    elif p[0] != elev:
                        return False
            return True

        if ok(tile_x, tile_y):
            return tile_x, tile_y
        if unit == "Start Location":
            return None
        for rad in range(1, 9):
            for dy in range(-rad, rad + 1):
                for dx in range(-rad, rad + 1):
                    if max(abs(dx), abs(dy)) != rad:
                        continue
                    tx, ty = tile_x + dx, tile_y + dy
                    if ok(tx, ty):
                        return tx, ty
        return None

    def stamp_footprint(self, unit: str, tile_x: int, tile_y: int) -> None:
        """그 칸의 발자국을 같은 높이의 건설 바닥으로 덮는다."""
        self._role_table()
        role = self._roles.get(unit, "ground")
        if role == "air" or unit == "Start Location":
            return
        fw, fh = self._feet.get(unit, (1, 1))
        cells = footprint_cells(tile_x, tile_y, fw, fh)
        info = self.info()
        width, height = info["width"], info["height"]
        cells = [(x, y) for x, y in cells if 0 <= x < width and 0 <= y < height]
        if not cells:
            return
        if getattr(self, "_tile_props", None) is None:
            self._tile_props = tileset_tiles(self, info["tileset_id"])
        center = self._prop_at(tile_x, tile_y)
        elev = center[0] if center else 0
        floor = solid_floor(self._tile_props, elev) or solid_floor(self._tile_props, 0)
        if floor is None:
            return
        if getattr(self, "_tile_grid", None) is None:
            self._tile_grid = self.tiles(0, 0, width, height)
        x0 = min(x for x, _y in cells)
        y0 = min(y for _x, y in cells)
        x1 = max(x for x, _y in cells)
        y1 = max(y for _x, y in cells)
        wanted = set(cells)
        rows = []
        for y in range(y0, y1 + 1):
            row = []
            for x in range(x0, x1 + 1):
                row.append(floor if (x, y) in wanted else self._tile_grid[y][x])
            rows.append(row)
        self.paste_tiles(x0, y0, rows)
        self._tile_grid = None

    def set_resource(self, index: int, amount: int):
        self.edit("unit", "set", self.path, str(index), "--resource", str(amount))

    def set_map_name(self, name: str, description: str | None = None,
                     encoding: str | None = None):
        args = ["map", "name", self.path, name]
        if encoding:
            args.append(f"--encoding={encoding}")
        self.edit(*args)
        if description is not None:
            self.edit("map", "description", self.path, description)

    def apply_briefing(self, text: str):
        """브리핑을 컴파일해 넣는다. 트리거와 마찬가지로 통째로 간다."""
        import tempfile
        tf = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                         encoding="utf-8")
        try:
            tf.write(text); tf.close()
            out = self.path + ".brf.tmp"
            self.run("briefing", "apply", self.path, tf.name,
                     "--install", self.install, "-o", out)
            os.replace(out, self.path)
        finally:
            os.unlink(tf.name)

    def apply_triggers(self, text: str):
        """SCMDraft 꼴 트리거 텍스트를 컴파일해 넣는다.

        `trigger apply` 는 --in-place 를 받지 않고 -o 만 받는다. 옆에 쓰고
        바꿔치기한다 — 쓰다 멈춰도 원본이 남는다.
        """
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                         encoding="utf-8") as f:
            f.write(text)
            tmp = f.name
        out = self.path + ".trig.tmp"
        try:
            self.run("trigger", "apply", self.path, tmp,
                     "--install", self.install, "-o", out)
            os.replace(out, self.path)
        finally:
            os.unlink(tmp)
            if os.path.exists(out):
                os.unlink(out)

    def append_triggers(self, text: str):
        """있는 트리거 **뒤에** 더한다.

        `trigger apply` 는 텍스트 전체로 갈아 끼운다. 내용을 얹을 때마다
        전체를 다시 쓰면 앞서 쓴 것을 날리기 쉽다 — 실제로 날려 봤다.
        여기서는 지금 든 것을 뽑아 뒤에 붙인 뒤 넣는다.
        """
        current = self.trigger_text().rstrip()
        sep = "\n\n//-----------------------------------------------------------------//\n\n"
        self.apply_triggers((current + sep if current else "") + text)

    def trigger_text(self) -> str:
        """트리거를 텍스트로 뽑는다. 표준출력은 길면 잘리므로 파일로 받는다."""
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            tmp = f.name
        try:
            self.run("trigger", "show", self.path, tmp, "--install", self.install)
            with open(tmp, encoding="utf-8", errors="replace") as f:
                return f.read()
        finally:
            os.unlink(tmp)

    def roundtrip(self) -> bool:
        """열고 다시 저장했을 때 CHK 바이트가 그대로인지."""
        out = self.run("roundtrip", self.path)
        return ("CHK 바이트 일치 : 예" in out
                or "CHK bytes match: yes" in out
                or "같습니다" in out or "동일" in out)

    def render(self, out_path: str, units: bool = True, locations: bool = False):
        args = ["render", self.path, self.install, out_path]
        if units:
            args.append("--units")
        if locations:
            args.append("--locations")
        self.run(*args, timeout=600)


def new_map(path: str, width: int, height: int, tileset: int,
            terrain: str | None = None, melee: bool = True,
            install: str | None = None) -> Cli:
    """빈 맵을 만들고 손잡이를 돌려준다.

    **--install 과 --terrain 을 반드시 준다.** 주지 않으면 타일이 0 으로
    남아 ISOM 브러시가 아무것도 놓지 못한다 — 빈 칸 위에는 절벽을 이을
    수 없기 때문이다.
    """
    cli_path = find_cli()
    install = install or find_install()
    args = [cli_path, "new", path, str(width), str(height), str(tileset)]
    if melee:
        args.append("--melee")
    args += ["--install", install]
    if terrain:
        args += ["--terrain", terrain]
    proc = subprocess.run(args, capture_output=True)
    if proc.returncode != 0:
        raise CliError("새 맵 실패: " +
                       proc.stderr.decode("utf-8", "replace").strip())
    return Cli(path, install)


# --- 대칭 ---

def rotate(x: float, y: float, quarter_turns: int, width: int, height: int):
    """타일 좌표를 맵 한가운데를 축으로 90도씩 돌린다 (정사각형 맵 기준)."""
    for _ in range(quarter_turns % 4):
        x, y = (height - 1 - y), x
    return x, y


def mirror(x: float, y: float, axis: str, width: int, height: int):
    """좌우/상하/180도 뒤집기."""
    if axis == "horizontal":
        return width - 1 - x, y
    if axis == "vertical":
        return x, height - 1 - y
    if axis == "rot180":
        return width - 1 - x, height - 1 - y
    raise ValueError(f"모르는 대칭: {axis}")


def symmetric_points(x: float, y: float, symmetry: str, count: int,
                     width: int, height: int):
    """한 자리에 대응하는 대칭 자리들을 모두 돌려준다 (자기 자신 포함)."""
    if symmetry == "rot90":
        return [rotate(x, y, k, width, height) for k in range(4)]
    if symmetry == "rot180":
        return [(x, y), mirror(x, y, "rot180", width, height)]
    if symmetry == "horizontal":
        return [(x, y), mirror(x, y, "horizontal", width, height)]
    if symmetry == "vertical":
        return [(x, y), mirror(x, y, "vertical", width, height)]
    if symmetry == "radial":
        # 가운데를 축으로 count 개를 고르게 돌린다 (3인용·6인용).
        cx, cy = (width - 1) / 2.0, (height - 1) / 2.0
        out = []
        for k in range(count):
            a = 2 * math.pi * k / count
            dx, dy = x - cx, y - cy
            out.append((cx + dx * math.cos(a) - dy * math.sin(a),
                        cy + dx * math.sin(a) + dy * math.cos(a)))
        return out

    raise ValueError(f"모르는 대칭: {symmetry}")


# --- 램프 ---
#
# **램프는 생타일이 아니라 두대드다.** 이걸 몰라서 세 번 틀렸다.
#
#   1. 손으로 적은 표에 "기준 타일값 0x4a70" 처럼 적어 두었는데, 그
#      값은 사실 **두대드 번호**였다.
#   2. 한 세트에서 **행 오프셋만 바꿔** 네 방향에 붙였다. 방향마다
#      아예 다른 두대드를 써야 한다.
#   3. "Space·Desert·Ice·Twilight 는 램프가 없다" 고 적었다. 실은
#      그 넷이 가장 많다 (Desert 166개, Space 136개).
#
# 표는 `data/ramps.json` — `measure_ramps.py` 가 타일셋의 램프 깃발 위치와
# 시험 지형의 미니타일 연결을 관찰해 후보를 만든다. 이 측정은
# `DoodadPlacibility` 배치 허용 여부나 게임 엔진 동작까지 검증하지 않는다.
# CLI `doodad place` 도 배치 가능 표를 검사하지 않으므로, 표의 `walks` 는
# 후보 지형에서 국소 경로가 이어졌다는 의미로만 쓴다.


def _ramp_table() -> dict:
    """`data/ramps.json` — 타일셋마다 램프 두대드와 그 방향."""
    global _RAMP_TABLE
    try:
        return _RAMP_TABLE
    except NameError:
        pass
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                        "data", "ramps.json")
    try:
        with open(os.path.normpath(path), encoding="utf-8") as f:
            _RAMP_TABLE = json.load(f).get("ramps", {})
    except OSError:
        _RAMP_TABLE = {}
    return _RAMP_TABLE


TILESET_NAMES = ("badlands", "space", "installation", "ashworld",
                 "jungle", "desert", "ice", "twilight")


def ramp_candidates(tileset_id: int, direction="down") -> list[dict]:
    """그 타일셋·방향에서 쓸 **램프 두대드** 목록. 실측 표에서 읽는다.

    direction 은 "down"/"up"/"left"/"right" — **내려가는 쪽**이다. 옛
    코드를 위해 참/거짓도 받는다 (참이면 down).

    돌려주는 것은 `{"id", "w", "h", "kind", "dir", "ramp_tiles"}` 목록.
    램프 칸이 많은 것부터 준다 — 넓은 램프가 막힐 일이 적다.
    """
    if isinstance(direction, bool):
        direction = "down" if direction else "up"
    name = TILESET_NAMES[tileset_id & 7]
    rows = [r for r in (_ramp_table().get(name) or [])
            if r.get("dir") == direction]
    # **걸어서 통하는 것을 먼저** 준다. 표에 `walks` 가 없던 시절에
    # 만든 데이터도 있으므로 없으면 뒤로 민다.
    rows.sort(key=lambda r: (not r.get("walks"), -r.get("ramp_tiles", 0)))
    return rows


def place_ramp(cli: Cli, tile_x: int, tile_y: int, doodad_id: int,
               width: int, height: int):
    """램프를 놓는다. **(tile_x, tile_y) 는 램프의 가운데**다.

    `doodad place` 가 가운데 기준이므로 `place_doodad` 를 거친다.
    """
    place_doodad(cli, doodad_id, tile_x, tile_y, width, height)


def default_ramp(tileset_id: int):
    """옛 이름. (두대드번호, 가로, 세로) 또는 None."""
    entries = ramp_candidates(tileset_id, "down")
    if not entries:
        return None
    e = entries[0]
    return e["id"], e["w"], e["h"]



# --- 자원 ---
#
# 자원 포켓 좌표 오프셋. 각 배치에서 기지 건물 footprint, 애드온 면,
# 미네랄 접근 및 본진 출구를 검사해야 한다. 이 배열만으로 유효성을 보장하지 않는다.
MAIN_MINERAL_OFFSETS = [
    (-224, -48), (-224, 16), (-224, 80),
    (-192, -80), (-192, -16), (-192, 48), (-192, 112), (-192, 144),
    (-160, 176),
]
MAIN_GAS_OFFSET = (0, -160)
# 변 확장 언덕은 본진 줄(세로 8타일)을 못 담는다. 칸이 겹치지 않게
# 간격을 유지한 채 앵커 가운데로 모은다.
COMPACT_MINERAL_OFFSETS = [
    (-48, -96), (48, -96),
    (-48, -32), (48, -32),
    (-48, 32), (48, 32),
    (0, 96),
]
COMPACT_GAS_OFFSET = (0, 160)

# 본진 고원은 건물 footprint와 주변 자원 동선을 포함하도록 계획한다.
MAIN_PLATEAU_HALF_W = 17
MAIN_PLATEAU_HALF_H = 17

# --- 기지 자리 최소·목표 반경 ---
#
# **최소(하한)**: 커맨드센터/넥서스/해처리 4×3 과 테란 애드온 2×2 이
# 겹치지 않고 들어가는 가장 작은 바운딩 상자다. `townhall_rects(0, 0)`
# 이 실제로 내는 칸으로 잰다(가로 6, 세로 3). 이 밑으로 반경을 주면
# 애드온이 원천적으로 들어갈 수 없으니 무조건 실패다. 이 값은 "설계
# 목표"가 아니라 "이 밑이면 안 되는 바닥"이다.
#
# **목표(설계 반경)**: 자원 9덩이+가스 접근과 일꾼 동선까지 감안한
# 실제로 넉넉한 반경이다. 감으로 정하지 않고 공식 밀리맵 6장
# (2인 Challenger·Volcanis, 3인 Three Kingdoms, 4인 Alpha Draconis·
# Ruins of the Ancients·Blood Bath) 에서 시작 지점부터 그 본진 자원
# 클러스터의 가장 먼 자원까지 실측한 반경이 7.2~10.2 타일(평균 8.3)
# 이었다. 목표 반경은 이 실측 최대값(10.2)에 여유를 더해 11로 잡는다
# — 최소(3)보다 뚜렷하게 크고, 실측 상한보다도 여유가 있다.
MIN_BASE_RADIUS = 3
TARGET_BASE_RADIUS = 11


def base_pad_cells(tile_x: int, tile_y: int, minerals: int, gas: int,
                   out_x: int, out_y: int, pack: float = 1.0,
                   compact: bool = False) -> set[tuple[int, int]]:
    """자원 9덩이·가스와 기지 4×3+애드온 2×2 가 차지할 칸 전부.

    **지형을 한 칸도 보지 않는다.** `layout_resources`의 순수 좌표
    계산만 쓰고, 기지+애드온은 자원이 뻗어나가는 `out_x`/`out_y`
    반대쪽(자원과 겹치지 않는 쪽)에 앵커를 대략 중앙에 두고 고정
    오프셋으로 붙인다. Plan 단계에서 앵커를 확정한 직후, 지형을
    그리기 전에 "이 칸들은 반드시 건설 가능해야 한다"를 계산하는 데
    쓴다 — 지형을 그린 뒤 자리를 찾는 `resource_anchor` 나선 탐색을
    대신한다.
    """
    mins, gases = layout_resources(tile_x, tile_y, minerals, gas,
                                   out_x, out_y, pack, compact)
    cells = {c for group in mins + gases for c in group}
    hx = tile_x - 2 if out_x < 0 else tile_x - 1
    hy = tile_y - 1
    hall, addon = townhall_rects(hx, hy)
    cells.update(hall)
    cells.update(addon)
    return cells


def min_base_pad() -> tuple[int, int]:
    """기지 4×3 + 애드온 2×2 가 겹치지 않는 최소 바운딩 상자 (가로, 세로)."""
    _hall, top = townhall_rects(0, 0)
    xs = [x for x, _y in top]
    ys = [y for _x, y in top]
    return max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


def base_site_radius(prop_at, cx: int, cy: int, elev: int,
                     blocked: set | None = None, cap: int = 14) -> int:
    """anchor 중심에서 같은 높이의 건설 가능 칸이 사방으로 몇 칸 이어지는지.

    한 고리가 통째로 막히면 거기서 멈춘다(테두리 일부만 막히는 것은
    절벽 진입부 같은 정상 경계라 계속 본다). Plan 단계 최소/목표 반경과
    같은 잣대로, 완성된 지형에서 실제로 확보된 여유를 재는 데 쓴다.
    """
    blocked = blocked or set()
    for r in range(cap):
        ring = [(cx + dx, cy + dy)
                for dy in range(-r - 1, r + 2) for dx in range(-r - 1, r + 2)
                if max(abs(dx), abs(dy)) == r + 1]
        ring = [c for c in ring if c not in blocked]
        if not ring:
            continue
        bad = [c for c in ring
               if (p := prop_at(*c)) is None or p[0] != elev
               or not p[1] or not p[2]]
        if len(bad) == len(ring):
            return r
    return cap

# 램프 방향은 고정하지 않고 후보별 배치와 보행 연결을 검증한다.
MAIN_RAMP_DISTANCE = 18

# 본진은 언덕형과 좁은 길목형을 목적에 맞춰 선택한다.


def _cell_prop(grid, tiles, tx: int, ty: int):
    """칸의 (높이, 걷기, 짓기). 맵 밖이거나 표에 없으면 None."""
    if grid is None or not (0 <= ty < len(grid) and 0 <= tx < len(grid[0])):
        return None
    return tiles.get(grid[ty][tx])


def _foot_cells(px: int, py: int, w: int, h: int):
    tx, ty = px // TILE, py // TILE
    cells = []
    for yy in range(ty - h // 2, ty + (h + 1) // 2):
        for xx in range(tx - w // 2, tx + (w + 1) // 2):
            cells.append((xx, yy))
    return cells


def layout_resources(tile_x: int, tile_y: int, minerals: int, gas: int,
                     out_x: int, out_y: int, pack: float = 1.0,
                     compact: bool = False):
    """자원 발자국 칸. 미네랄은 2×1, 가스는 4×2.

    compact 면 변 확장용으로 앵커 근처에 모은다. 칸은 겹치지 않는다.
    """
    def turn(dx, dy):
        return int(dx * pack) * (1 if out_x < 0 else -1), int(dy * pack) * (1 if out_y < 0 else -1)

    mineral_offsets = COMPACT_MINERAL_OFFSETS if compact else MAIN_MINERAL_OFFSETS
    gas_offset = COMPACT_GAS_OFFSET if compact else MAIN_GAS_OFFSET
    mins, gases = [], []
    for i in range(minerals):
        dx, dy = turn(*mineral_offsets[i % len(mineral_offsets)])
        mins.append(_foot_cells(tile_x * TILE + dx, tile_y * TILE + dy, 2, 1))
    for i in range(gas):
        dx, dy = turn(*gas_offset)
        gases.append(_foot_cells(tile_x * TILE + dx,
                                 tile_y * TILE + dy + i * 96, 4, 2))
    return mins, gases


def _pad_ok(grid, tiles, cells, elev) -> bool:
    """칸이 모두 지도 안이고, 걷고 지을 수 있으며 높이가 elev 와 같은지."""
    for tx, ty in cells:
        p = _cell_prop(grid, tiles, tx, ty)
        if p is None or p[0] != elev or not p[1] or not p[2]:
            return False
    return True


def footprint_remedy(tx: int, ty: int, fw: int, fh: int, prop_at,
                     width: int, height: int, terrain_id: int, *,
                     build: bool = True, radius: int = 8,
                     blocked: set | None = None,
                     prefer: int | None = None) -> dict:
    """불법 발자국을 옮기거나 isometric 붓질로 고친다.

    한 종류 타일로 발자국 직사각형을 덮는 결과는 만들지 않는다.
    근처에 합법 칸이 있으면 그 좌표로 옮기고, 없으면 발자국을
    isometric 붓 1로 다시 칠할 좌표를 돌려준다.
    """
    blocked = blocked or set()
    if prefer is None:
        here = prop_at(tx, ty)
        prefer = here[0] if here is not None else None

    def legal(ox: int, oy: int) -> bool:
        elev = None
        for x, y in footprint_cells(ox, oy, fw, fh):
            if (x, y) in blocked or not (0 <= x < width and 0 <= y < height):
                return False
            prop = prop_at(x, y)
            if prop is None or not prop[1] or (build and not prop[2]):
                return False
            if build and prefer is not None and prop[0] != prefer:
                return False
            if build:
                if elev is None:
                    elev = prop[0]
                elif prop[0] != elev:
                    return False
        return True

    if legal(tx, ty):
        return {"action": "keep", "at": (tx, ty)}
    for rad in range(1, radius + 1):
        for dy in range(-rad, rad + 1):
            for dx in range(-rad, rad + 1):
                if max(abs(dx), abs(dy)) != rad:
                    continue
                if legal(tx + dx, ty + dy):
                    return {"action": "move", "at": (tx + dx, ty + dy)}
    strokes = []
    seen = set()
    for x, y in footprint_cells(tx, ty, fw, fh):
        if not (0 <= x < width and 0 <= y < height):
            continue
        stroke = (x - x % 2, y, terrain_id, 1)
        if stroke not in seen:
            seen.add(stroke)
            strokes.append(stroke)
    return {"action": "isom", "at": (tx, ty), "strokes": strokes}


def footprint_cells(tx: int, ty: int, w: int, h: int) -> list[tuple[int, int]]:
    """중심 타일 기준 발자국. 가로·세로는 타일 수."""
    cells = []
    for yy in range(ty - h // 2, ty + (h + 1) // 2):
        for xx in range(tx - w // 2, tx + (w + 1) // 2):
            cells.append((xx, yy))
    return cells


def unit_footprint(name: str, role: str, place_w: int = 0,
                   place_h: int = 0) -> tuple[int, int]:
    """units.dat 배치 상자. 공중은 칸을 가리지 않는다."""
    if role == "air":
        return (1, 1)
    if role == "resource":
        return (4, 2) if "Vespene" in name else (2, 1)
    if place_w >= 1 and place_h >= 1:
        return (place_w, place_h)
    return (1, 1)


def townhall_rects(origin_x: int, origin_y: int) -> tuple[list, list]:
    """4×3 기지와 오른쪽 2×2 애드온. 위쪽 정렬과 아래쪽 정렬."""
    hall = [(origin_x + dx, origin_y + dy)
            for dy in range(3) for dx in range(4)]
    top = [(origin_x + 4 + dx, origin_y + dy)
           for dy in range(2) for dx in range(2)]
    bot = [(origin_x + 4 + dx, origin_y + 1 + dy)
           for dy in range(2) for dx in range(2)]
    return hall + top, hall + bot


def find_townhall(prop_at, blocked, cx: int, cy: int,
                  resource_cells, elev) -> list | None:
    """군집 중심 근처에서 자원과 같은 높이의 기지·애드온 칸."""
    for oy in range(-8, 9):
        for ox in range(-8, 9):
            origin_x, origin_y = cx + ox, cy + oy
            hx, hy = origin_x + 1.5, origin_y + 1.0
            if any(math.hypot(tx - hx, ty - hy) > 8 for tx, ty in resource_cells):
                continue
            for rect in townhall_rects(origin_x, origin_y):
                if any(cell in blocked for cell in rect):
                    continue
                good = True
                for x, y in rect:
                    prop = prop_at(x, y)
                    if prop is None or prop[0] != elev or not prop[1] or not prop[2]:
                        good = False
                        break
                if good:
                    return rect
    return None


def townhall_pad(grid, tiles, anchor_x: int, anchor_y: int,
                 resource_cells, width: int, height: int):
    """커맨드·넥서스·해처리 4×3 과 테란 애드온 2×2.

    셋 다 4×3 이고, 애드온은 그 오른쪽에 붙는다. 일꾼이 붙으려면 자원·
    기지·애드온이 **같은 높이**여야 한다. 건물 칸에서 자원까지 8타일 안.
    """
    if grid is None:
        return anchor_x, anchor_y

    def prop_at(tx, ty):
        return _cell_prop(grid, tiles, tx, ty)

    elev = None
    for tx, ty in resource_cells:
        prop = prop_at(tx, ty)
        if prop is None or not prop[1] or not prop[2]:
            return None
        if elev is None:
            elev = prop[0]
        elif prop[0] != elev:
            return None
    blocked = set(resource_cells)

    def bounded(tx, ty):
        prop = prop_at(tx, ty) if 0 <= tx < width and 0 <= ty < height else None
        return prop

    rect = find_townhall(bounded, blocked, anchor_x, anchor_y, resource_cells, elev)
    if rect is None:
        return None
    return min(x for x, _y in rect), min(y for _x, y in rect)


def ray_gap_cells(origin: tuple[int, int], target: tuple[int, int],
                  inner: int = 8, outer: int = 11, half_width: float = 1.05,
                  extra: int = 4) -> list[tuple[int, int]]:
    """자원 자리에서 다음 자원 자리로 향하는 고리 틈.

    틈은 그 방향의 띠만 남긴다. 길찾기가 절벽을 돌아 고리 옆을 길게
    여는 일을 막는다. extra 만큼 고리 밖까지 이어 바로 앞 절벽을 넘는다.
    """
    ox, oy = origin
    vx, vy = target[0] - ox, target[1] - oy
    length = math.hypot(vx, vy) or 1.0
    ux, uy = vx / length, vy / length
    px, py = -uy, ux
    reach = outer + extra
    cells = []
    for y in range(oy - reach, oy + reach + 1):
        for x in range(ox - reach, ox + reach + 1):
            dx, dy = x - ox, y - oy
            dist = max(abs(dx), abs(dy))
            if dist < inner or dist > reach:
                continue
            along = dx * ux + dy * uy
            across = abs(dx * px + dy * py)
            if along > 0 and across <= half_width:
                cells.append((x, y))
    return cells


def segment_corridor(ax: int, ay: int, bx: int, by: int,
                     half: int = 1) -> list[tuple[int, int]]:
    """두 점을 잇는 띠. half 1 이면 폭이 약 3칸이다."""
    steps = max(abs(bx - ax), abs(by - ay), 1)
    vx, vy = bx - ax, by - ay
    length = math.hypot(vx, vy) or 1.0
    px, py = -vy / length, vx / length
    cells = []
    seen = set()
    for i in range(steps + 1):
        x = ax + (bx - ax) * i / steps
        y = ay + (by - ay) * i / steps
        for k in range(-half, half + 1):
            cx = int(round(x + px * k))
            cy = int(round(y + py * k))
            if (cx, cy) in seen:
                continue
            seen.add((cx, cy))
            cells.append((cx, cy))
    return cells


def reopen_cells(pre_walk, changed, path) -> list[tuple[int, int]]:
    """고리로 막힌 원래 길을 한 칸 여유만 다시 연다."""
    if not pre_walk or not pre_walk[0]:
        return []
    height, width = len(pre_walk), len(pre_walk[0])
    out = []
    seen = set()
    for x, y in path:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                nx, ny = x + dx, y + dy
                if not (0 <= ny < height and 0 <= nx < width):
                    continue
                if not pre_walk[ny][nx] or (nx, ny) not in changed:
                    continue
                if (nx, ny) in seen:
                    continue
                seen.add((nx, ny))
                out.append((nx, ny))
    return out


def ring_wall_cells(width: int, height: int, sites, door, protected,
                    inner: int = 8, outer: int = 11) -> list[tuple[int, int]]:
    """자원 자리 고리에서 입구와 이미 놓인 발자국을 뺀 칸."""
    door = door or set()
    protected = protected or set()
    cells = []
    for sx, sy in sites:
        y0 = max(1, sy - outer)
        y1 = min(height - 1, sy + outer + 1)
        x0 = max(1, sx - outer)
        x1 = min(width - 1, sx + outer + 1)
        for y in range(y0, y1):
            for x in range(x0, x1):
                dist = max(abs(x - sx), abs(y - sy))
                if dist < inner or dist > outer:
                    continue
                if (x, y) in door or (x, y) in protected:
                    continue
                cells.append((x, y))
    return cells


def solid_floor(props: dict, elev: int = 0) -> int | None:
    """같은 높이에서 걷고 지을 수 있는 타일 중 가장 흔한 무리의 기본 칸."""
    def collect(full_mask: bool) -> dict[int, list[int]]:
        groups: dict[int, list[int]] = {}
        for tid, prop in props.items():
            if not prop or len(prop) < 5:
                continue
            if prop[0] != elev or not prop[1] or not prop[2] or prop[3]:
                continue
            if full_mask and prop[4] != 0xFFFF:
                continue
            groups.setdefault(tid >> 4, []).append(tid)
        return groups

    groups = collect(True) or collect(False)
    if not groups:
        return None
    best = max(groups, key=lambda group: (len(groups[group]), -group))
    return min(groups[best])


def solid_blocker(props: dict) -> int | None:
    """걷기 마스크가 0인 타일 중, 같은 무리로 가장 많이 깔린 것."""
    groups: dict[int, list[int]] = {}
    for tid, prop in props.items():
        if not prop or len(prop) < 5:
            continue
        if prop[1] or prop[2] or prop[3] or prop[4]:
            continue
        groups.setdefault(tid >> 4, []).append(tid)
    if not groups:
        return None
    best = max(groups, key=lambda group: (len(groups[group]), -group))
    return min(groups[best])


def _walk_mask(props: dict, tile_id: int) -> int:
    prop = props.get(tile_id)
    if not prop or len(prop) < 5:
        return 0
    return prop[4] & 0xFFFF


def halo_open_grid(grid, props: dict, floor: int, limit: float = 64.0,
                   passes: int = 12, protect=None):
    """길 옆 벽만 바닥으로 연 격자와, 연 칸 수.

    걷기 판정은 미니타일 마스크다. 걷기 비트만 보면 마스크가 비어 있는
    칸을 이미 열린 칸으로 넘겨, 못 걷는 비율이 줄지 않는다. 맵 전체를
    바닥으로 되돌리지 않고, 한계에 닿으면 먼 벽은 그대로 둔다.
    `protect` 칸은 경기장 벽처럼 열지 않는다.
    """
    if not grid or not grid[0]:
        return grid, 0
    protect = protect or set()
    height, width = len(grid), len(grid[0])
    out = [row[:] for row in grid]
    opened = 0
    for _ in range(passes):
        if blocked_mini_pct(out, props) <= limit:
            break
        nxt = [row[:] for row in out]
        changed = 0
        for y in range(1, height - 1):
            for x in range(1, width - 1):
                if (x, y) in protect or _walk_mask(props, out[y][x]) == 0xFFFF:
                    continue
                if any(_walk_mask(props, out[y + dy][x + dx])
                       for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                    nxt[y][x] = floor
                    changed += 1
        if not changed:
            break
        out = nxt
        opened += changed
    return out, opened


def blocked_mini_pct(grid, props: dict) -> float:
    """미니타일 기준 못 걷는 비율. 표에 없는 타일은 못 걷는 칸으로 센다."""
    if not grid or not grid[0]:
        return 0.0
    blocked = 0
    total = len(grid) * len(grid[0]) * 16
    for row in grid:
        for tid in row:
            prop = props.get(tid)
            mask = prop[4] if prop and len(prop) > 4 else 0
            blocked += 16 - bin(mask & 0xFFFF).count("1")
    return 100.0 * blocked / max(1, total)


def place_base(cli: Cli, tile_x: int, tile_y: int, owner: int,
               minerals: int = 9, gas: int = 1,
               out_x: int = -1, out_y: int = -1,
               facing: int = 0, width: int = 128, height: int = 128,
               mineral_amount: int = MINERAL_AMOUNT,
               gas_amount: int = GAS_AMOUNT,
               start_location: bool = True,
               tileset_id: int | None = None, check_terrain: bool = True,
               pack: float = 1.0, compact: bool = False):
    """스타팅 한 곳을 통째로 놓는다 — 스타팅 표시 + 미네랄 + 가스.

    facing 은 90도 단위 회전 수다. 대칭으로 놓은 스타팅마다 같은 모양을
    돌려 쓰기 위한 것이다.

    **지형을 보고 놓는다.** 앞서 자리만 계산해 그냥 박았다 — 자원이
    절벽·물 위에 얹혀도 모르고 지나갔다. 자원은 **건물을 지을 수 있는
    평지**에 있어야 일꾼이 붙는다. `tileset_id` 를 주면 놓기 전에
    확인하고, 안 되는 자리는 건너뛰며 무엇을 건너뛰었는지 돌려준다.

    돌려주는 것은 `(놓은 것 목록, 건너뛴 것 목록)` 이다.
    """
    tiles = tileset_tiles(cli, tileset_id) if (check_terrain and
                                               tileset_id is not None) else None
    grid = None
    if tiles is not None:
        grid = cli.tiles(0, 0, width, height)

    def buildable(px_x: int, px_y: int, w: int, h: int) -> bool:
        """자원이 놓일 칸이 다 **짓기 가능**한가.

        미네랄은 1x1, 베스핀은 4x2 를 차지한다. 그 칸이 물·절벽이면
        일꾼이 못 붙는다.
        """
        if grid is None:
            return True
        tx, ty = px_x // TILE, px_y // TILE
        elev = None
        for yy in range(ty - h // 2, ty + (h + 1) // 2):
            for xx in range(tx - w // 2, tx + (w + 1) // 2):
                if not (0 <= yy < len(grid) and 0 <= xx < len(grid[0])):
                    return False
                p = tiles.get(grid[yy][xx])
                if p is None or not p[1] or not p[2]:
                    return False
                if elev is None:
                    elev = p[0]
                elif p[0] != elev:
                    return False
        return True
    if start_location:
        cli.place(START_LOCATION, tile_x, tile_y, owner)

    res_mins, res_gas = layout_resources(tile_x, tile_y, minerals, gas,
                                         out_x, out_y, pack, compact)
    flat = [c for group in res_mins + res_gas for c in group]
    if tiles is not None and townhall_pad(
            grid, tiles, tile_x, tile_y, flat, width, height) is None:
        # 높이가 섞였거나 4×3 기지를 같은 높이에 못 짓는다.
        # 자원만 두면 채집을 못 하므로 하나도 놓지 않는다.
        skipped = [("layout", tile_x, tile_y)]
        return [], skipped

    def turn(dx, dy):
        """자원을 본진 **바깥쪽**으로 보낸다.

        돌리지 않고 뒤집기만 한다. 90도로 돌리면 자원이 램프 쪽으로
        가서 입구를 막는다 — 실제로 베스핀이 램프 위에 얹힌 적이 있다.
        """
        return dx * (1 if out_x < 0 else -1), dy * (1 if out_y < 0 else -1)

    placed, skipped = [], []
    kinds = (MINERAL_1, MINERAL_2, MINERAL_3)
    for i in range(minerals):
        src = COMPACT_MINERAL_OFFSETS if compact else MAIN_MINERAL_OFFSETS
        dx, dy = src[i % len(src)]
        dx, dy = turn(int(dx * pack), int(dy * pack))
        px, py = tile_x * TILE + dx, tile_y * TILE + dy
        if not buildable(px, py, 2, 1):
            skipped.append(("mineral", px // TILE, py // TILE))
            continue
        cli.edit("unit", "place", cli.path, str(kinds[i % 3]),
                 str(px), str(py), "--owner", "12")
        placed.append(("mineral", dx, dy))
    for i in range(gas):
        gx, gy = COMPACT_GAS_OFFSET if compact else MAIN_GAS_OFFSET
        dx, dy = turn(int(gx * pack), int(gy * pack))
        px, py = tile_x * TILE + dx, tile_y * TILE + dy + i * 96
        if not buildable(px, py, 4, 2):
            skipped.append(("gas", px // TILE, py // TILE))
            continue
        cli.edit("unit", "place", cli.path, str(VESPENE_GEYSER),
                 str(px), str(py), "--owner", "12")
        placed.append(("gas", dx, dy))

    return placed, skipped


def setup_melee_players(cli: Cli, players: int):
    """밀리맵 플레이어 슬롯을 스타팅 수에 맞춘다.

    **스타팅보다 슬롯이 많으면 안 된다.** 대기실에서 자리를 받았는데
    스타팅이 없는 사람이 생긴다. 공식 리그 맵은 예외 없이 쓰는 만큼만
    열어 두고 나머지를 "사용 안 함" 으로 막는다 (투혼 4인용: P1~4 열림
    + 선택 가능, P5~8 사용 안 함).
    """
    for p in range(1, 9):
        if p <= players:
            cli.edit("player", "set", cli.path, str(p),
                     "--race", "userselect", "--slot", "open", "--force", "1")
        else:
            cli.edit("player", "set", cli.path, str(p),
                     "--race", "inactive", "--slot", "inactive")
    # 공식 맵은 세력 1 에 "시작 위치 섞기" 를 켜 둔다.
    cli.edit("force", "set", cli.path, "1", "--name", "Players",
             "--randomize-start", "on")


def setup_usemap_players(cli: Cli, humans: int, computers: list[int],
                         race: str, computer_race: str):
    """유즈맵 플레이어 슬롯을 정한다.

    **종족을 반드시 못 박는다.** "선택 가능"(userselect) 으로 두면 그
    슬롯이 밀리처럼 취급되어, 스타팅 포인트에서 **본진 + 일꾼 네 기**가
    나온다. 유즈맵에서는 치명적이다 — 건물 짓는 사이에 게임이 끝난다.
    실제로 그렇게 만들어 플레이해 보고 지적받았다.

    실측 유즈맵 329장의 사람 슬롯 종족:
        테란 72%, 저그 14%, 프로토스 11%, 선택 가능 **1%**

    유즈맵에서 트리거가 적으로 쓰는 플레이어는 **컴퓨터**여야 한다.
    "열림" 으로 두면 사람이 앉을 수 있는 빈 자리가 되고, 아무도 앉지
    않으면 그 플레이어의 유닛이 아예 생기지 않는다.
    """
    for p in range(1, 9):
        if p <= humans:
            cli.edit("player", "set", cli.path, str(p),
                     "--race", race, "--slot", "open", "--force", "1")
        elif p in computers:
            cli.edit("player", "set", cli.path, str(p),
                     "--race", computer_race, "--slot", "computer", "--force", "2")
        else:
            cli.edit("player", "set", cli.path, str(p),
                     "--race", "inactive", "--slot", "inactive")
    # **세력 깃발(Allied·Shared Vision·Enable Allied Victory)은 켜도
    # 적용되지 않는다.** 스타 에디터 아카데미 [기초4] 유즈맵의 필수 요소:
    #
    #   "그 외 Allied, Shared Vision, Enable Allied Victory는 체크하든
    #    말든 적용 안되니 무시해도 됩니다. … 같은 세력에 넣었다고 자동으로
    #    서로 동맹이 되고 다른 세력이라고 자동으로 적이 되고 이런건 없습니다."
    #
    # 기본 상태는 이렇다: 컴퓨터끼리는 동맹, 사람↔컴퓨터는 적, **사람끼리도
    # 적**이다. 협동으로 만들려면 트리거에서 `Set Alliance Status` 로
    # 직접 묶어야 한다 (`part_ally_humans`).
    #
    # ⚠ 다만 **이것을 직접 확인하지는 못했다.** 카페 한 편이 출처이고
    # 게임을 돌려 보지 못했다. 실측 맵은 오히려 그 깃발을 대부분 켜 둔다
    # (docs/chk/anatomy.md). 그래서 깃발은 켜 두되 **믿지 않고 트리거로
    # 한 번 더 묶는다** — 깃발이 먹으면 중복일 뿐이고 안 먹으면 트리거가
    # 살린다.
    #
    # **시작 위치 섞기는 끈다.** 켜 두면 플레이어가 스타팅에 무작위로
    # 배정되어, P1 을 가리키는 트리거가 엉뚱한 자리를 본다. 자리마다
    # 트리거가 다른 유즈맵(디펜스 경기장 등)은 그대로 망가진다.
    for f, name in ((1, "Players"), (2, "Enemy")):
        cli.edit("force", "set", cli.path, str(f), "--name", name,
                 "--allied-victory", "on", "--shared-vision", "on",
                 "--randomize-start", "off")


def reveal_scope(genre: str) -> str:
    """지금 봐야 하는 정보와, 보면 장르가 깨지는 정보를 나눈다.

    board 는 판 전체가 동시에 판단 재료다.
    start 는 다음 구역을 미리 보면 장르가 죽는다. 지금 있는 구역만 밝힌다.
    """
    if genre in {"quiz", "control", "wave_defense", "micro_trial",
                 "square_defense", "loadout"}:
        return "board"
    if genre in {"rpg", "zombie", "room_escape", "chase", "hide_seek"}:
        return "start"
    return "start"


def apply_reveal(cli: Cli, genre: str, humans: int, start=None, zones=None):
    """장르 시야 규칙대로 리빌러를 깐다.

    start 는 전원이 공유하는 (x, y, w, h).
    zones 는 (플레이어, 사각형) 목록이다. 사람마다 시작 구역이 다를 때 쓴다.
    """
    scope = reveal_scope(genre)
    if scope == "board":
        reveal_for_all(cli, humans)
        return
    if zones:
        for owner, rect in zones:
            reveal_rect(cli, 1, *rect, owners=[owner])
    elif start:
        reveal_rect(cli, humans, *start)


def reveal_for_all(cli: Cli, humans: int, spacing: int = 16):
    """사람 플레이어 **모두**에게 맵 전체 시야를 연다.

    퀴즈처럼 전체를 봐야 하는 맵에만 쓴다. 숨바꼭질처럼 안개가
    규칙인 맵에는 쓰지 않는다.
    """
    for p in range(1, humans + 1):
        cli.edit("scenario", "revealers", cli.path,
                 "--owner", str(p), "--spacing", str(spacing))


def reveal_rect(cli: Cli, humans: int, x: int, y: int, w: int, h: int,
                spacing: int = 14, owners=None):
    """사람 슬롯의 시야를 사각형 안에만 연다."""
    who = owners if owners is not None else range(1, humans + 1)
    for p in who:
        yy = y + spacing // 2
        while yy < y + h:
            xx = x + spacing // 2
            while xx < x + w:
                cli.place("Map Revealer", min(xx, x + w - 1), min(yy, y + h - 1),
                          owner=p, check=False)
                xx += spacing
            yy += spacing


def set_all_resources(cli: Cli, mineral_amount: int = MINERAL_AMOUNT,
                      gas_amount: int = GAS_AMOUNT) -> int:
    """맵에 놓인 자원의 남은 양을 한꺼번에 맞춘다.

    자원을 다 놓은 **뒤에 한 번만** 부른다. 놓을 때마다 부르면 맵을 통째로
    다시 읽게 되어 느리다.
    """
    changed = 0
    for unit in cli.units():
        if unit["type"] in MINERALS and unit["resource"] != mineral_amount:
            cli.set_resource(unit["index"], mineral_amount)
            changed += 1
        elif unit["type"] == VESPENE_GEYSER and unit["resource"] != gas_amount:
            cli.set_resource(unit["index"], gas_amount)
            changed += 1
    return changed


def price_mineral_spot(tile_x: int, tile_y: int, legal, taken: set,
                      radius: int = 12):
    """가격 미네랄 칸. 이미 쓰인 칸은 피하고, 합법 칸만 고른다."""
    for rad in range(0, radius + 1):
        for dy in range(-rad, rad + 1):
            for dx in range(-rad, rad + 1):
                if max(abs(dx), abs(dy)) != rad:
                    continue
                cell = (tile_x + dx, tile_y + dy)
                if cell in taken or not legal(cell):
                    continue
                return cell
    return None


def place_price_mineral(cli: Cli, tile_x: int, tile_y: int, cost: int) -> bool:
    """비콘 옆에 가격만큼의 미네랄을 놓는다. 자리가 없으면 False.

    이미 있는 가격 미네랄과 같은 칸을 다시 쓰지 않는다. 지을 칸이
    반경 안에 없으면 그 발자국만 건설 바닥으로 맞춘 뒤 놓는다.
    """
    info = cli.info()
    width, height = info["width"], info["height"]
    taken = {(unit["x"] // TILE, unit["y"] // TILE) for unit in cli.units()}
    spot = price_mineral_spot(
        tile_x, tile_y,
        lambda cell: cli.nearest_legal(
            "Mineral Field (Type 1)", cell[0], cell[1], width, height) == cell,
        taken)
    if spot is None:
        cli.stamp_footprint("Mineral Field (Type 1)", tile_x, tile_y)
        if cli.nearest_legal("Mineral Field (Type 1)", tile_x, tile_y, width, height) == (tile_x, tile_y):
            spot = (tile_x, tile_y)
    if spot is None:
        return False
    tx, ty = spot
    cli.place("Mineral Field (Type 1)", tx, ty, owner=12, check=True)
    px, py = tx * TILE, ty * TILE
    for unit in cli.units():
        if "Mineral Field" in unit["type_name"] and abs(unit["x"] - px) <= 16 and abs(unit["y"] - py) <= 16:
            cli.set_resource(unit["index"], int(cost))
            return True
    return False


_PRICE_TAIL = re.compile(r"(?:\s*[·•]\s*)?(?:\d+\s*광물|미네랄\s*\d+)\s*$")
_CREATE_TYPE = re.compile(
    r'Create Unit(?: with Properties)?\(\s*"[^"]+"\s*,\s*"([^"]+)"')


def shop_caption(description: str) -> str:
    """상점 표시 이름. 가격 숫자는 빼서 미네랄 자원량만 가격이 되게 한다."""
    return _PRICE_TAIL.sub("", description).strip()


_CREATE_COUNT = re.compile(
    r'Create Unit(?: with Properties)?\(\s*"[^"]+"\s*,\s*"[^"]+"\s*,\s*(\d+)')


def shop_preview_type(actions, fallback: str | None = None) -> str | None:
    """구매가 만드는 유닛. 만드는 유닛이 없으면 fallback (행동 설명용 건물)."""
    for action in actions or []:
        match = _CREATE_TYPE.search(action)
        if match:
            return match.group(1)
    return fallback


def shop_preview_count(actions) -> int:
    """직접 뽑는 수. 행동이라면 설명 건물 하나다."""
    for action in actions or []:
        if not _CREATE_TYPE.search(action):
            continue
        match = _CREATE_COUNT.search(action)
        if match:
            return max(1, int(match.group(1)))
    return 1


def place_beacon_shop(cli: "Cli", beacon: str, actions, fallback: str,
                      tile_x: int, tile_y: int, cost: int,
                      beacon_owner: int = 12) -> str:
    """비콘, 그 구매 미리보기, 그 가격 미네랄만 한 덩어리로 놓는다.

    미리보기는 비콘 오른쪽에 두고, 미네랄은 비콘 아래에 둔다.
    옆 상점과 칸이 겹치지 않게 호출부가 8칸 이상 떼어 놓는다.
    """
    kind = shop_preview_type(actions, fallback)
    count = shop_preview_count(actions)
    cli.place(beacon, tile_x, tile_y, owner=beacon_owner)
    for index in range(count):
        cli.place(kind, tile_x + 2 + (index % 3), tile_y + (index // 3), owner=12)
    place_price_mineral(cli, tile_x, tile_y + 2, cost)
    return kind


def place_shop_show(cli: "Cli", actions, fallback: str, tile_x: int, tile_y: int,
                    owner: int = 12) -> str:
    """비콘 옆에 구매 결과를 보여 준다. 뽑기면 그 대수, 행동이면 건물 하나."""
    kind = shop_preview_type(actions, fallback)
    count = shop_preview_count(actions)
    for index in range(count):
        cli.place(kind, tile_x + (index % 4), tile_y - (index // 4), owner=owner)
    return kind


def merge_display_names(profile_names: dict | None, shop_names: dict) -> dict:
    """프로필 문구를 우선하고, 표시 이름에서 가격 꼬리만 뺀다."""
    merged = {unit: shop_caption(name) for unit, name in shop_names.items()}
    for unit, name in (profile_names or {}).items():
        merged[unit] = shop_caption(name)
    return merged


_CREATE_RE = re.compile(
    r'Create Unit(?: with Properties)?\(\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*(\d+)\s*,\s*"([^"]+)"'
)


def assert_create_targets(cli: Cli) -> None:
    """트리거가 유닛을 만드는 로케이션 중심에 그 유닛이 설 땅이 있는지."""
    text = cli.trigger_text()
    raw = cli.run("location", "list", cli.path)
    locs = {}
    for line in raw.splitlines():
        m = re.match(
            r"\s*(\d+)\s+\((-?\d+),\s*(-?\d+)\)\s*-\s*\((-?\d+),\s*(-?\d+)\)\s+\([^)]*\)\s+(.*)$",
            line)
        if m:
            locs[m.group(6).strip()] = tuple(int(m.group(i)) for i in range(1, 6))
    bad = []
    info = cli.info()
    width, height = info["width"], info["height"]
    for owner, unit, _count, loc in _CREATE_RE.findall(text):
        box = locs.get(loc)
        if box is None:
            bad.append(f"{unit}@{loc} 로케이션 없음")
            continue
        index, left, top, right, bottom = box
        tx = ((left + right) // 2) // TILE
        ty = ((top + bottom) // 2) // TILE
        spot = cli.nearest_legal(unit, tx, ty, width, height)
        if spot is None:
            bad.append(f"{unit}@{loc} 중심 ({tx},{ty})")
            continue
        dx, dy = spot[0] - tx, spot[1] - ty
        if dx or dy:
            cli.edit("location", "move", cli.path, str(index),
                     str(dx), str(dy), "--tiles")
    if bad:
        raise CliError("트리거 생성 위치가 지형 검사를 통과하지 못했습니다: "
                       + ", ".join(bad[:4]))


if __name__ == "__main__":
    # 손으로 확인할 때 쓴다.
    print("splash-cli :", find_cli())
    try:
        print("설치 폴더  :", find_install())
    except CliError as e:
        print("설치 폴더  : (없음)", e)
    if len(sys.argv) > 1:
        c = Cli(sys.argv[1])
        for key, value in c.info().items():
            print(f"  {key:12} {value}")


# --- 높이로 지형 읽기 ---
#
# 타일 값만으로는 그 자리가 고지대인지 알 수 없다. 타일 그룹(값/16)마다
# 높이·걷기가 정해져 있고, `splash-cli tileset-groups` 가 그 표를 낸다.
# 절벽 줄을 "타일 값이 크게 바뀌는 곳" 으로 추측했다가 램프가 고지대
# 한가운데 파묻힌 적이 있다. 반드시 높이로 판정한다.

_GROUP_CACHE: dict[int, dict[int, tuple]] = {}


def terrain_groups(cli: Cli, tileset_id: int) -> dict[int, tuple]:
    """타일 그룹 → (높이, 걷기, 모두걷기, 짓기, 램프)."""
    key = tileset_id & 7
    if key in _GROUP_CACHE:
        return _GROUP_CACHE[key]
    out = cli.run("tileset-groups", cli.install, str(key))
    table = {}
    for line in out.splitlines():
        if line.startswith("#"):
            continue
        f = line.split()
        if len(f) == 7:
            table[int(f[0])] = (int(f[1]), int(f[2]), int(f[3]),
                                int(f[4]), int(f[5]), int(f[6], 16))
        elif len(f) == 6:      # 걷기비트가 없던 옛 형식
            table[int(f[0])] = tuple(int(v) for v in f[1:]) + (0xFFFF,)
    _GROUP_CACHE[key] = table
    return table


class Terrain:
    """맵 한 구역의 타일과 그 높이를 함께 들고 있는 것."""

    def __init__(self, cli: Cli, x: int, y: int, w: int, h: int, tileset_id: int):
        self.x, self.y, self.w, self.h = x, y, w, h
        self.tiles = cli.tiles(x, y, w, h)
        self.groups = terrain_groups(cli, tileset_id)

    def _prop(self, tx: int, ty: int, index: int, default=0):
        ix, iy = tx - self.x, ty - self.y
        if not (0 <= ix < self.w and 0 <= iy < self.h):
            return default
        return self.groups.get(self.tiles[iy][ix] >> 4, (0, 0, 0, 0, 0))[index]

    def elevation(self, tx: int, ty: int) -> int:
        return self._prop(tx, ty, 0)

    def walkable(self, tx: int, ty: int) -> int:
        return self._prop(tx, ty, 1)


def find_elevation_edge(cli: Cli, tileset_id: int, tx: int, y_from: int, y_to: int,
                        vertical: bool = True):
    """높은 땅이 끝나고 낮은 땅이 되는 첫 줄(또는 칸)을 찾는다.

    (tx, y_from) 에서 y_to 쪽으로 훑는다. vertical=False 면 tx 가 세로
    좌표이고 y_from~y_to 가 가로 범위다.
    """
    lo, hi = (y_from, y_to) if y_from <= y_to else (y_to, y_from)
    if vertical:
        t = Terrain(cli, tx, lo, 1, hi - lo + 1, tileset_id)
        seq = range(y_from, y_to + (1 if y_to >= y_from else -1),
                    1 if y_to >= y_from else -1)
        prev = None
        for ty in seq:
            e = t.elevation(tx, ty)
            if prev is not None and prev >= 1 and e == 0:
                return ty
            prev = e
        return None
    t = Terrain(cli, lo, tx, hi - lo + 1, 1, tileset_id)
    seq = range(y_from, y_to + (1 if y_to >= y_from else -1),
                1 if y_to >= y_from else -1)
    prev = None
    for cx in seq:
        e = t.elevation(cx, tx)
        if prev is not None and prev >= 1 and e == 0:
            return cx
        prev = e
    return None


def place_ramp_checked(cli: Cli, tileset_id: int, edge: int, fixed: int,
                       high_point, low_point, direction: str = "down",
                       candidates=None, shifts=range(-7, 8), avoid=None):
    """램프 두대드를 놓고 **실제로 걸어서 통하는지** 확인한다. 안 되면 뺀다.

    direction 은 **내려가는 쪽**이다. down/up 이면 `edge` 는 고지대가
    끝나는 **줄**이고 `fixed` 는 가로 자리, left/right 면 `edge` 가
    **칸**이고 `fixed` 가 세로 자리다.

    "눈으로 보니 이어졌다" 는 검증이 아니다. 게임은 **미니타일** 단위로
    길을 찾으므로 그 격자에서 high_point → low_point 를 따라가 본다.
    멀쩡해 보이는 램프가 실제로는 막혀 있던 적이 있다.
    """
    horizontal = direction in ("left", "right")
    if candidates is None:
        candidates = ramp_candidates(tileset_id, direction)
    if not candidates:
        return None

    info = cli.info()
    mw, mh = info["width"], info["height"]
    hx, hy = high_point
    lx, ly = low_point
    rx0 = max(0, min(hx, lx) - 12)
    ry0 = max(0, min(hy, ly) - 12)
    rw = min(abs(hx - lx) + 26, mw - rx0)
    rh = min(abs(hy - ly) + 26, mh - ry0)

    seen = set()
    for shift in shifts:
        for e in candidates:
            did, w, h = e["id"], e["w"], e["h"]
            pos = edge + shift
            x, y = (pos, fixed) if horizontal else (fixed, pos)
            if x < 0 or y < 0 or x + w > mw or y + h > mh:
                continue
            if (x, y, did) in seen:
                continue
            seen.add((x, y, did))
            if avoid and any((x + i, y + j) in avoid
                             for i in range(w) for j in range(h)):
                continue

            try:
                # **여기서 `doodad_fits`(DoodadPlacibility 표)를 게이트로
                # 쓰지 않는다.** 이 표는 정확한 타일 그룹 번호까지 요구하는
                # 엄격한 표인데, 이 후보 목록(`ramps.json`)을 만든
                # `measure_ramps.py`는 애초에 이 표를 검증하지 않았다
                # (걷기 연결만 봤다 — 스크립트 자체 docstring에 그렇게
                # 적혀 있다). 실제로 이 게이트를 넣었더니 대각선 시작지
                # 4곳 모두에서 후보 전부가 "배치 불가"로 걸려 램프가
                # 하나도 안 붙었다. 아래 미니타일 길찾기가 진짜 판정
                # 기준이다 — 놓아 보고 실제로 통하는지만 본다.
                before = cli.tiles(x, y, w, h)
                n_before = len(cli.doodads())
                place_doodad(cli, did, x, y, w, h)
            except CliError as e:
                if os.environ.get("RAMP_DEBUG"):
                    print(f"    [ramp-dbg] place err did={did} x={x} y={y}: {e}")
                continue

            grid = walk_grid(cli, tileset_id, rx0, ry0, rw, rh)
            a_ = nearest_walkable(grid, (hx - rx0) * 4 + 2, (hy - ry0) * 4 + 2)
            b_ = nearest_walkable(grid, (lx - rx0) * 4 + 2, (ly - ry0) * 4 + 2)
            if a_ and b_ and walk_reachable(grid, a_, b_):
                return did, x, y
            if os.environ.get("RAMP_DEBUG"):
                print(f"    [ramp-dbg] no-reach did={did} x={x} y={y} a={a_} b={b_}")

            _undo_doodad(cli, x, y, before, n_before)

    return None


def _undo_doodad(cli: Cli, x: int, y: int, before, n_before: int) -> None:
    """방금 놓은 두대드를 없던 일로 한다. 항목과 타일을 함께 되돌린다.

    두대드만 빼면 지형이 남고, 타일만 되돌리면 DD2 에 유령이 남는다.
    """
    n_after = len(cli.doodads())
    if n_after > n_before:
        cli.edit("doodad", "remove", cli.path, str(n_after - 1),
                 "--install", cli.install)
    cli.paste_tiles(x, y, before)


# --- 비스듬한 벼랑과 램프 ---
#
# 곧은 벼랑에 네모난 램프 판을 끼우면 걸어서는 통해도 이음매가 끊겨
# 보인다. 원본 맵은 **가로 2칸에 세로 1칸**으로 비스듬한 벼랑에 6x6
# 램프를 물린다. ISOM 마름모가 그 기울기라 벼랑도 곧게 나온다.
#
# 순서는 이렇다. `slope_bank` 가 준 칸대로 낮은 땅과 높은 땅을 칠하고,
# 지형을 다 그린 **뒤에** `place_slope_ramp` 를 부른다.
#
# `place_ramp_checked` 와 하는 일이 다르다. 그쪽은 이미 있는 벼랑에
# 걸어서 통하는 램프를 억지로라도 붙이고 배치 표는 보지 않는다. 이쪽은
# 배치 표까지 맞는 자리에만 놓으므로 이음매가 남지 않는다.

# 내려가는 쪽 → (벼랑 기울기, 낮은 땅이 있는 세로 방향)
SLOPE_WAYS = {"left": (1, 1), "right": (-1, 1),
              "up_left": (-1, -1), "up_right": (1, -1)}

_SLOPE_RAMPS: dict | None = None


def slope_side(way: str, tile_x: int, tile_y: int, x: float, y: float) -> float:
    """(tile_x, tile_y) 를 지나는 비스듬한 벼랑에서 (x, y) 가 얼마나 낮은 쪽인가.

    양수면 낮은 땅, 0 이나 음수면 높은 땅이고 크기는 세로로 잰 칸 수다.
    """
    if way not in SLOPE_WAYS:
        raise ValueError(f"모르는 램프 방향: {way} (쓸 수 있는 것: {', '.join(SLOPE_WAYS)})")
    slope, down = SLOPE_WAYS[way]
    return down * ((y - tile_y) - slope * (x - tile_x) / 2)


def slope_bank(way: str, tile_x: int, tile_y: int, half: int = 9,
               depth: int = 8) -> tuple[set, set]:
    """램프 둘레를 비스듬한 벼랑으로 깎을 칸. **(낮은 땅, 높은 땅)** 을 준다.

    (tile_x, tile_y) 는 벼랑이 지나는 자리, way 는 내려가는 쪽이다
    ("left"·"right" 는 아래로, "up_left"·"up_right" 는 위로 내려간다).
    가로세로 half 칸 안에서 벼랑과 depth 칸 안쪽인 곳만 준다. 그 안에는
    **다른 바닥 무늬를 섞지 않는다** — 배치 표가 타일 그룹까지 따지므로
    무늬가 8칸 안에 있으면 맞는 자리가 없어진다.

    맵 밖 칸도 섞여 나온다. 칠하기 전에 맵 크기로 거른다.
    """
    low, high = set(), set()
    for y in range(tile_y - half, tile_y + half + 1):
        for x in range(tile_x - half, tile_x + half + 1):
            side = slope_side(way, tile_x, tile_y, x, y)
            if abs(side) < depth:
                (low if side > 0 else high).add((x, y))
    return low, high


def slope_ramps(tileset_id: int, way: str) -> list[dict]:
    """비스듬한 벼랑에 맞물리는 램프. `data/slope-ramps.json` 의 실측 표다.

    `{"id", "w", "h", "way", "offset", "high", "low"}` 목록이고, high·low
    는 벼랑 위아래에 있어야 하는 지형 이름이다.
    """
    global _SLOPE_RAMPS
    if way not in SLOPE_WAYS:
        raise ValueError(f"모르는 램프 방향: {way} (쓸 수 있는 것: {', '.join(SLOPE_WAYS)})")
    if _SLOPE_RAMPS is None:
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                            "data", "slope-ramps.json")
        with open(path, encoding="utf-8") as f:
            _SLOPE_RAMPS = json.load(f)["ramps"]
    return [e for e in _SLOPE_RAMPS[TILESET_NAMES[tileset_id & 7]]
            if e["way"] == way]


def slope_ramp_spots(entry: dict, tile_x: int, tile_y: int,
                     reach: int = 8) -> list[tuple[int, int]]:
    """그 램프가 놓일 수 있는 왼위 좌표. 부른 자리에 가까운 것부터 준다.

    벼랑은 ISOM 마름모를 따라 **세로 두 칸 간격**으로만 선다. 그래서
    램프도 가로가 짝수이고 세로가 그 간격에 맞는 칸에만 놓인다. 붓이
    번져 벼랑이 조금 밀려도 찾도록 위아래로 여섯 칸까지 본다.
    """
    slope, off = SLOPE_WAYS[entry["way"]][0], entry["offset"]
    left, out = tile_x - entry["w"] // 2, []
    for x in range(left - reach, left + reach + 1):
        if x % 2:
            continue
        for y in range(tile_y - reach - 12, tile_y + reach + 13):
            if (2 * y - slope * x - off) % 4:
                continue
            miss = abs(2 * (y - tile_y) - slope * (x - tile_x) - off) / 2
            if miss <= 6:
                out.append((miss / 2 + abs(x - left) / 2, x, y))
    return [(x, y) for _cost, x, y in sorted(out)]


def place_slope_ramp(cli: Cli, tile_x: int, tile_y: int, way: str,
                     tileset_id: int | None = None, ids=None,
                     reach: int = 8, avoid=None) -> dict | None:
    """(tile_x, tile_y) 를 지나는 비스듬한 벼랑에 램프를 놓는다.

    배치 표(`doodad_fits`)가 맞고 **위아래가 걸어서 이어지는** 자리에만
    놓는다. 놓았으면 `{"id", "x", "y", "w", "h"}` 를, 자리가 없으면 맵을
    그대로 두고 None 을 준다. ids 로 쓸 램프 번호를 좁힐 수 있고, avoid
    칸에는 걸치지 않는다.
    """
    info = cli.info()
    if tileset_id is None:
        tileset_id = info["tileset_id"]
    mw, mh = info["width"], info["height"]
    entries = [e for e in slope_ramps(tileset_id, way)
               if ids is None or e["id"] in ids]

    # 위아래 지형이 둘 다 둘레에 있는 램프만 남긴다. 배치 표를 묻는 데
    # 한 번에 수백 ms 가 드니 될 리 없는 것은 묻지 않는다.
    x0, y0 = max(0, tile_x - 12), max(0, tile_y - 12)
    x1, y1 = min(mw, tile_x + 13), min(mh, tile_y + 13)
    if x0 >= x1 or y0 >= y1:
        return None
    names = group_terrain_name(tileset_id)
    near = {names.get(v >> 4) for row in cli.tiles(x0, y0, x1 - x0, y1 - y0)
            for v in row}
    entries = [e for e in entries if e["high"] in near and e["low"] in near]

    refused = set()
    spots = [(n, e, x, y) for e in entries
             for n, (x, y) in enumerate(slope_ramp_spots(e, tile_x, tile_y, reach))]
    for _n, e, x, y in sorted(spots, key=lambda s: s[0]):
        w, h = e["w"], e["h"]
        if x < 0 or y < 0 or x + w > mw or y + h > mh:
            continue
        if avoid and any((x + i, y + j) in avoid
                         for i in range(w) for j in range(h)):
            continue
        # 그림만 다른 쌍둥이 램프(정글 12·278)는 배치 조건이 같다. 한쪽이
        # 안 맞은 자리는 다시 묻지 않는다.
        same = (e["high"], e["low"], e["offset"], w, h, x, y)
        if same in refused:
            continue
        if not cli.doodad_fits(e["id"], *doodad_anchor(x, y, w, h)):
            refused.add(same)
            continue
        if try_place_doodad(
            cli, e["id"], x, y, w, h,
            lambda candidate: _slope_ramp_walks(candidate, tileset_id, way, x, y, w, h, mw, mh),
        ):
            return {"id": e["id"], "x": x, "y": y, "w": w, "h": h}
    return None


def _slope_ramp_walks(cli: Cli, tileset_id: int, way: str, x: int, y: int,
                      w: int, h: int, mw: int, mh: int) -> bool:
    """램프 위쪽 땅에서 아래쪽 땅까지 램프 둘레만 밟고 갈 수 있는가."""
    x0, y0 = max(0, x - 8), max(0, y - 8)
    grid = walk_grid(cli, tileset_id, x0, y0,
                     min(mw, x + w + 8) - x0, min(mh, y + h + 8) - y0)
    dx = -1 if way.endswith("left") else 1
    dy = SLOPE_WAYS[way][1]
    ends = []
    for s in (-1, 1):
        # 반지름을 두 칸으로 묶는다. 넓히면 벼랑 건너편 땅을 집어 와
        # 막힌 램프도 통하는 것으로 나온다.
        ends.append(nearest_walkable(
            grid, round((x + w / 2 + s * dx * (w / 2 + 3) - x0) * 4),
            round((y + h / 2 + s * dy * (h / 2 + 3) - y0) * 4), radius=9))
    return bool(ends[0] and ends[1] and walk_reachable(grid, *ends))


# --- 미니타일 단위 길찾기 ---
#
# 게임은 타일이 아니라 **미니타일**(타일당 4x4) 단위로 길을 찾는다.
# "이 타일에 걸을 수 있는 칸이 하나라도 있는가" 로는 연결성을 판정할 수
# 없다 — 그 잣대로 램프가 이어졌다고 잘못 판단한 적이 있다.

def walk_grid(cli: Cli, tileset_id: int, x: int, y: int, w: int, h: int):
    """구역을 미니타일 격자(4배 해상도)의 걷기 여부로 편다.

    **타일마다** 걷기 비트를 본다. 그룹 단위로 보면 안 된다 — 그룹
    하나에 변종이 열여섯인데 램프는 변종마다 걷기 비트가 다르다.
    그룹 비트를 쓰면 램프가 통째로 막힌 것으로 잡혀, 멀쩡한 맵이
    "스타팅이 갇혔다" 고 나온다 (실제로 그렇게 틀렸었다).
    """
    t = Terrain(cli, x, y, w, h, tileset_id)
    per_tile = tileset_tiles(cli, tileset_id)
    grid = [[0] * (w * 4) for _ in range(h * 4)]
    for ty in range(h):
        row = t.tiles[ty]
        for tx in range(w):
            v = row[tx]
            p = per_tile.get(v)
            if p is None:
                # **표에 없는 타일은 깨진 타일이다.** 화면에 검게 나오고
                # 게임도 제대로 다루지 못한다. 그룹 비트로 물러서면
                # 무효한 램프가 "길찾기 통과" 로 나온다 — 실제로 그랬다.
                continue
            mask = p[4]
            if not mask:
                continue
            base = ty * 4
            for my in range(4):
                g = grid[base + my]
                for mx in range(4):
                    if mask & (1 << (my * 4 + mx)):
                        g[tx * 4 + mx] = 1
    return grid


def walk_reachable(grid, start, goal) -> bool:
    """미니타일 격자에서 start 에서 goal 까지 걸어갈 수 있는지 (4방향)."""
    from collections import deque
    H, W = len(grid), len(grid[0])
    sx, sy = start
    gx, gy = goal
    if not (0 <= sx < W and 0 <= sy < H and grid[sy][sx]):
        return False
    if not (0 <= gx < W and 0 <= gy < H and grid[gy][gx]):
        return False
    seen = [[False] * W for _ in range(H)]
    q = deque([(sx, sy)])
    seen[sy][sx] = True
    while q:
        cx, cy = q.popleft()
        if (cx, cy) == (gx, gy):
            return True
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < W and 0 <= ny < H and not seen[ny][nx] and grid[ny][nx]:
                seen[ny][nx] = True
                q.append((nx, ny))
    return False


def nearest_walkable(grid, mx: int, my: int, radius: int = 24):
    """(mx, my) 근처에서 걸을 수 있는 미니타일을 찾는다."""
    H, W = len(grid), len(grid[0])
    for r in range(radius):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if max(abs(dx), abs(dy)) != r:
                    continue
                nx, ny = mx + dx, my + dy
                if 0 <= nx < W and 0 <= ny < H and grid[ny][nx]:
                    return (nx, ny)
    return None


# --- 불규칙한 덩이 ---
#
# 같은 직사각형을 일정 간격으로 찍으면 한눈에 "기계가 만들었다" 가 보인다.
# 실제 맵의 지형은 가장자리가 들쭉날쭉하고 크기도 제각각이다. 무작위
# 걸음으로 덩이를 키워 모양을 흐트러뜨린다.

def organic_blob(rng, area: int, elongate: float = 1.0):
    """가운데에서 무작위로 번져 나가는 덩이. (dx, dy) 오프셋 집합.

    area 는 대략의 칸 수, elongate 가 1 보다 크면 가로로 길어진다.
    ISOM 은 가로 두 칸이 한 걸음이라 dx 는 짝수만 쓴다.
    """
    cells = {(0, 0)}
    frontier = [(0, 0)]
    while len(cells) < area and frontier:
        cx, cy = rng.choice(frontier)
        # 가로로 늘이고 싶으면 가로 이웃을 더 자주 고른다
        steps = [(2, 0), (-2, 0)] * max(1, int(round(elongate * 2))) + [(0, 1), (0, -1)]
        dx, dy = rng.choice(steps)
        cell = (cx + dx, cy + dy)
        if cell in cells:
            continue
        cells.add(cell)
        frontier.append(cell)
        if len(frontier) > area:
            frontier.pop(0)
    # 가장자리를 한 번 더 흐트러뜨린다 — 튀어나온 칸을 몇 개 지운다
    edge = [c for c in cells
            if sum(((c[0] + dx, c[1] + dy) in cells)
                   for dx, dy in ((2, 0), (-2, 0), (0, 1), (0, -1))) <= 2]
    for c in edge:
        if len(cells) > area * 0.6 and rng.random() < 0.45:
            cells.discard(c)
    return cells


def rotate_offset(dx: float, dy: float, quarter_turns: int):
    """덩이 모양을 90도 단위로 돌린다 (대칭 자리에 같은 모양을 놓으려고)."""
    for _ in range(quarter_turns % 4):
        dx, dy = -dy, dx
    return dx, dy


# --- 타일 변종 흩기 ---
#
# ISOM 솔버는 같은 지형을 늘 같은 변종으로 채운다. 그 결과 맵 전체가
# 한 패턴으로 깔려, 여덟 칸 떨어진 자리에도 같은 타일이 되풀이된다.
# 공식 맵을 재어 보면 여덟 칸 주기 반복이 1~2% 인데 그렇게 만든 맵은
# 6% 를 넘는다 — 눈에 바둑판처럼 보이는 까닭이다.
#
# 같은 그룹 안에서 **높이·걷기·짓기가 똑같은** 변종끼리만 바꿔치기하면
# 그림만 달라지고 게임 동작은 그대로다.

_TILE_CACHE: dict[int, dict[int, tuple]] = {}


def tileset_tiles(cli: Cli, tileset_id: int) -> dict[int, tuple]:
    """타일 번호 → (높이, 걷기, 짓기, 램프, 걷기비트)."""
    key = tileset_id & 7
    if key in _TILE_CACHE:
        return _TILE_CACHE[key]
    out = cli.run("tileset-tiles", cli.install, str(key), timeout=600)
    table = {}
    for line in out.splitlines():
        if line.startswith("#"):
            continue
        f = line.split()
        if len(f) == 6:
            table[int(f[0])] = (int(f[1]), int(f[2]), int(f[3]),
                                int(f[4]), int(f[5], 16))
    _TILE_CACHE[key] = table
    return table


def _pair_variants(tiles: dict, left: int, right: int) -> list[int]:
    """짝을 이룬 두 그룹에서 함께 쓸 수 있는 변종 번호. 둘 다 0번 그림과 걷기가 같은 것만 센다."""
    base = tiles.get(left << 4), tiles.get(right << 4)
    return [v for v in range(16)
            if tiles.get(left << 4 | v) is not None and tiles.get(right << 4 | v) is not None
            and (tiles[left << 4 | v], tiles[right << 4 | v]) == base]


def scatter_tile_variants(cli: Cli, tileset_id: int, rng, chance: float = 0.6,
                          region=None) -> int:
    """평평한 바닥의 그림을 흩는다. 게임 동작은 그대로 두고 되풀이만 깬다.

    바닥 그림은 **가로 두 칸이 한 짝**이고 변종 번호가 같아야 이어진다. 한 칸씩
    따로 바꾸면 반쪽씩 어긋나 조각난 바닥이 된다(레시피 맵 열 장에서 짝의
    51~83% 가 그랬다). 그래서 짝을 함께 바꾼다. 절벽과 경계는 위아래로도 이어져야
    하고 두대드는 그림이 통째로 하나라, 둘 다 건드리지 않는다.

    chance 는 바꿔 볼 짝의 비율이다. 바꾼 칸 수를 돌려준다.
    """
    info = cli.info()
    x0, y0, w, h = region or (0, 0, info["width"], info["height"])
    grid = cli.tiles(x0, y0, w, h)
    tiles, flat = tileset_tiles(cli, tileset_id), group_terrain_name(tileset_id)
    changed, pools = 0, {}
    for row in grid:
        for x in range(x0 % 2, w - 1, 2):
            a, b = row[x], row[x + 1]
            left, right = a >> 4, b >> 4
            if left % 2 or right != left + 1 or left not in flat or right not in flat:
                continue
            if a & 15 != b & 15 or rng.random() > chance:
                continue
            if left not in pools:
                pools[left] = _pair_variants(tiles, left, right)
            if a & 15 not in pools[left] or len(pools[left]) < 2:
                continue
            v = rng.choice(pools[left])
            if v != a & 15:
                row[x], row[x + 1] = left << 4 | v, right << 4 | v
                changed += 2
    if changed:
        cli.paste_tiles(x0, y0, grid)
    return changed


def settle_tile_variants(cli: Cli, tileset_id: int, seed) -> None:
    """지형을 칠한 뒤 그림의 변종 번호를 씨앗으로 다시 정한다. 두대드를 놓기 전에 부른다.

    CLI 는 새 맵과 지형 칠하기에서 변종을 매번 다르게 뽑는다. 절벽 변종은 걸을 수
    있는 칸까지 달라서, 그대로 두면 같은 설계가 어느 날은 통과하고 어느 날은
    길이 끊긴다. 절벽은 위아래 타일이 같은 번호로 이어져야 그림이 맞으므로,
    두 칸 너비의 세로 줄 하나가 번호 순서 하나를 함께 쓴다. 평평한 바닥은 두 칸
    한 짝이 같은 번호를 쓴다.
    """
    info = cli.info()
    w, h = info["width"], info["height"]
    tiles, flat = tileset_tiles(cli, tileset_id), group_terrain_name(tileset_id)
    have: dict[int, list[int]] = {}
    walk: dict[int, int] = {}
    for tile, fact in tiles.items():
        have.setdefault(tile >> 4, []).append(tile & 15)
        walk[tile] = bin(fact[4]).count("1")
    grid = cli.tiles(0, 0, w, h)
    ground = lambda g: g in flat or g >= 1024
    for x in range(0, w, 2):
        cols = [v for v in (x, x + 1) if v < w]
        runs, run = [], []
        for y in range(h + 1):
            if y < h and not all(ground(grid[y][v] >> 4) for v in cols):
                run.append(y)
            elif run:
                runs.append(run)
                run = []
        for run in runs:
            groups = [grid[y][v] >> 4 for y in run for v in cols if not ground(grid[y][v] >> 4)]
            rng = random.Random(f"{seed}:{x}:{run[0]}")
            # 걸을 수 있는 칸이 많은 변종은 절벽에 턱을 만들어 유닛이 샌다. 가장 적은 것부터 쓴다.
            order = sorted(rng.sample(range(16), 16), key=lambda i: sum(walk.get(g << 4 | i, 9) for g in groups))
            for y in run:
                gs = [grid[y][v] >> 4 for v in cols]
                both = [i for i in order if all(i in have.get(g, ()) for g in gs)]
                for v, g in zip(cols, gs):
                    if not ground(g) and g in have:
                        grid[y][v] = g << 4 | (both[0] if both else next(i for i in order if i in have[g]))
        for y in range(h):
            gs = [grid[y][v] >> 4 for v in cols]
            if not all(g in flat and g in have for g in gs):
                continue
            rng = random.Random(f"{seed}:{x}:{y}")
            pool = [i for i in have[gs[0]] if all(i in have[g] for g in gs)] or [0]
            plain = [i for i in pool if i < 8] or pool     # 8번부터는 드문 무늬다
            i = rng.choice(plain if rng.random() < .93 else pool)
            for v, g in zip(cols, gs):
                grid[y][v] = g << 4 | i
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


# ------------------------------------------------------------ 지형 팔레트
#
# **왜 있는가.** 만든 맵 여섯 장을 실제 인기 유즈맵과 나란히 그려 보고
# 알았다. 트리거가 아니라 **바닥**이 달랐다. 실측 인기 유즈맵 86장:
#
#     1% 넘게 쓰는 타일 그룹   중앙 10개 (사분위 6~12)
#     검은 칸(그룹 0)          중앙 0.0% (사분위 0.0~0.0)
#     비콘이 둘레와 다른 지형 위에 놓인 비율   624개 중 94%
#
# 내가 만든 여섯 장은 전부 **그룹 1개 · 검은 칸 55~89% · 발판 0%** 였다.
# 한 가지 바닥을 깔고 벽 자리를 검게 뚫는 식이었다. 그러면 게임에서
# 맵에 구멍이 난 것처럼 보이고, 어디가 길이고 어디가 발판인지 읽히지
# 않는다. 실제 맵은 **지형을 맵 전체에 깔고** 못 걷는 지형(물·용암)으로
# 막으며, 방·통로·발판을 서로 다른 그룹으로 나눈다.
#
# 여기서 그 네 가지 몫을 타일셋마다 실측 분포에서 고른다.

PALETTE_ROLES = ("floor", "path", "rim", "pad", "wall")

_COLOR_CACHE: dict | None = None
_TS_NAMES = {0: "badlands", 1: "space", 2: "installation", 3: "ashworld",
             4: "jungle", 5: "desert", 6: "ice", 7: "twilight"}


def _tile_colors(tileset_id: int) -> dict[int, tuple[int, int, int]]:
    """타일 그룹 → 렌더러로 잰 평균 RGB. `measure_tile_colors.py` 가 만든다."""
    global _COLOR_CACHE
    if _COLOR_CACHE is None:
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                            "data", "tile-colors.json")
        try:
            with open(os.path.normpath(path), encoding="utf-8") as f:
                raw = json.load(f)["colors"]
        except Exception:
            raw = {}
        _COLOR_CACHE = {n: {int(k): tuple(v) for k, v in d.items()}
                        for n, d in raw.items()}
    return _COLOR_CACHE.get(_TS_NAMES.get(tileset_id & 7, ""), {})


def _color_dist(a, b) -> float:
    """두 색이 얼마나 다른가. 하나라도 모르면 '아주 멀다' 로 친다."""
    if not a or not b:
        return 999.0
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def middle_group_tile(pool: list[int]) -> int:
    """그룹 16칸 중 가운데 변종.

    0번과 15번은 경계 무늬라 사각형으로 깔면 면이 금이 가 보인다.
    """
    return min(pool, key=lambda tile: (abs((tile & 15) - 7), (tile & 15) in (0, 15), tile))


class Palette:
    """방·통로·발판·벽에 쓸 지형 한 벌.

    - `floor` 방 바닥, `path` 통로, `pad` 비콘·시작 발판 — 셋 다 걷을 수
      있고 **고도가 같다.** (낮은 데서 높은 데를 치면 46.9% 빗나간다.)
    - `wall` 은 걸을 수 없는 그룹이다. **검은 칸(그룹 0)이 아니다.**

    타일셋의 이동·건설·고도 속성을 먼저 걸러내고, 살아남은 그룹의
    렌더 색 대비로 역할을 나눈다. 맵 표본에서의 사용 빈도는 선택 기준이 아니다.
    """

    def __init__(self, cli: "Cli", tileset_id: int, rng,
                 kind: str = "usemap", elevation: int | None = None):
        self.rng = rng
        self.tileset_id = tileset_id & 7
        tiles = tileset_tiles(cli, self.tileset_id)
        order = sorted({t >> 4 for t in tiles})

        # **물·용암 그룹은 타일이 여섯 개뿐이다.** 앞서 "변종 여덟 개
        # 이상" 을 걸었더니 벽으로 쓸 그룹이 하나도 안 잡혀 검은 칸으로
        # 물러섰다. 걷는 바닥은 결이 필요하니 넷 이상, 벽은 하나면 된다.
        # **"걷는다" 를 느슨하게 보면 안 된다.**
        #
        # `tileset_tiles` 의 걷기 칸은 "미니타일 하나라도 걸으면 참" 이다.
        # Jungle 의 그룹 37 은 그 칸이 1 인데 걷기 비트가 `0x8000` —
        # **열여섯 칸 중 한 칸만** 걷는다. 그것을 통로로 깔았더니 길이
        # 통째로 막혀 못 걷는 칸이 89% 가 됐다. 그림으로는 멀쩡해 보였다.
        #
        # 그래서 걷는 몫은 **`모두걷기`(마스크 0xFFFF)** 인 그룹만 쓴다.
        grp_tbl = terrain_groups(cli, tileset_id)

        def fully_walkable(g) -> bool:
            row = grp_tbl.get(g)
            if not row:
                return False
            # (높이, 걷기, 모두걷기, 짓기, 램프, 걷기비트)
            return bool(row[2]) or (len(row) > 5 and row[5] == 0xFFFF)

        def variants(g, want_walk, least):
            if want_walk and not fully_walkable(g):
                return []
            out = [t for t in range(g * 16, g * 16 + 16)
                   if t in tiles and bool(tiles[t][1]) == want_walk]
            return out if len(out) >= least else []

        # 걷는 그룹을 고도별로 모은다
        by_lvl: dict[int, list[tuple[int, list[int]]]] = {}
        blocked: list[tuple[int, list[int]]] = []
        for g in order:
            # 그룹 0 은 검은 칸. 그룹 1 은 어느 타일셋에서나 같은 갈회색
            # 이 나오는 빈 자리용이다 — 바닥으로 쓰면 안 된다.
            # 1024 부터는 두대드 밑그림이라 통짜로 깔면 깨져 보인다.
            if g <= 1 or g >= 1024:
                continue
            w = variants(g, True, 4)
            if w:
                by_lvl.setdefault(tiles[w[0]][0], []).append((g, w))
                continue
            b = variants(g, False, 1)
            if b:
                blocked.append((g, b))
        if not by_lvl:
            raise CliError(f"타일셋 {self.tileset_id} 에서 걸을 수 있는 "
                           f"그룹을 찾지 못했습니다.")
        if elevation is None or elevation not in by_lvl:
            elevation = min(by_lvl)
        self.elevation = elevation
        walkable = by_lvl[elevation]

        # 몫을 나눈다. **겹치면 안 된다** — 겹치면 눈으로 구분이 안 된다.
        # 몫 하나에 그룹 하나다. 여럿 담아 칸마다 뽑으면 소금후추처럼
        # 얼룩진다 (그렇게 만들어 보고 지웠다). 실제 맵은 구획마다 한
        # 그룹을 쭉 깔고, 구획이 바뀔 때 그룹이 바뀐다.
        #
        # **많이 쓰는 순서대로 넷을 집으면 안 된다.** Ice 의 그룹 2 와 3 은
        # 둘 다 눈밭이라 화면에서 한 덩어리로 보인다. 렌더러로 잰 색
        # (`data/tile-colors.json`) 을 보고 **서로 먼 색**을 고른다.
        order4 = [g for g, _ in walkable]
        col = _tile_colors(self.tileset_id)
        head = sorted(order4, key=lambda g: (col.get(g, (90, 90, 90)), g))
        # **바닥은 벽보다 밝아야 한다.** 가장 많이 쓴 그룹을 그냥 바닥으로
        # 삼으니 Badlands 에서 (28,27,28) 짜리 거의 검은 지형이 뽑혔다.
        # 지형은 제대로 깔렸는데 그림은 여전히 구멍처럼 보였다. 실제
        # 인기 맵은 방 바닥이 둘레보다 밝다 — 그래야 방으로 읽힌다.
        lum = lambda g: sum(col.get(g, (90, 90, 90))) / 3.0

        # **벽을 먼저 고른다.** 걷는 네 몫은 벽보다 밝아야 한다 — 통로가
        # 벽보다 어두우면 길이 구멍처럼 보인다 (Badlands 에서 통로 밝기
        # 27, 벽 44 가 나와 실제로 그렇게 그려졌다). 벽을 나중에 고르면
        # 그 검사를 할 수가 없다.
        blocked_head = [g for g, _ in blocked[:8]]
        top_walk = max((lum(g) for g in head[:8]), default=90.0)
        dark = [g for g in blocked_head if lum(g) < top_walk - 8]
        self.wall = (dark or blocked_head)[:1]
        wall_lum = lum(self.wall[0]) if self.wall else 0.0

        # 걷는 몫 후보: 벽보다 밝은 것. 넷이 안 되면 밝은 순으로 채운다.
        bright = [g for g in head if lum(g) > wall_lum + 6]
        if len(bright) < 4:
            bright = sorted(head, key=lum, reverse=True)[:max(4, len(bright))]
        # 색이 같은 그룹은 하나만 남겨 역할 간 시각적 구별을 보장한다.
        seen_col, uniq = set(), []
        for g in bright:
            c = col.get(g)
            key = tuple(v // 12 for v in c) if c else ("?", g)
            if key in seen_col:
                continue
            seen_col.add(key)
            uniq.append(g)
        # 넷이 안 남으면 **묶은 것을 풀어서** 채운다. 색이 좀 가까운 것이
        # 같은 그룹을 두 몫에 넣는 것보다 낫다 (그렇게 해서 테두리와
        # 바닥이 같은 그룹으로 나온 판이 있었다).
        for extra in (bright, sorted(head, key=lum, reverse=True)):
            for g in extra:
                if len(uniq) >= 4:
                    break
                if g not in uniq:
                    uniq.append(g)
        bright = uniq

        # **넷을 한꺼번에 고른다.** 하나씩 탐욕적으로 집으면 앞의 몫만
        # 대비가 좋고 뒤로 갈수록 남은 것끼리 비슷해진다 — 섬과 통로가
        # 똑같은 눈밭으로 나왔다. 후보가 열두 개를 넘지 않으니 네 개
        # 조합을 다 훑어 **가장 가까운 두 색의 거리가 가장 큰** 조합을
        # 쓴다 (495가지, 셈이 가볍다).
        pool = bright[:12]
        best_set, best_gap = None, -1.0
        if len(pool) >= 4:
            for combo in itertools.combinations(pool, 4):
                gap = min(_color_dist(col.get(x), col.get(y))
                          for x, y in itertools.combinations(combo, 2))
                if gap > best_gap:
                    best_gap, best_set = gap, combo
        if best_set is None:
            best_set = tuple((pool * 4)[:4]) if pool else (1, 1, 1, 1)
            best_gap = 0.0

        # 몫을 나눈다. 바닥은 가장 밝은 것 — 방이 둘레보다 밝아야 방으로
        # 읽힌다. 나머지 셋은 **맞닿는 짝**을 보고 배치한다. 화면에서
        # 서로 붙는 짝은 셋뿐이다:
        #
        #     바닥–발판 (발판은 바닥 위에 놓인다)
        #     바닥–테두리 (테두리가 방을 두른다)
        #     통로–테두리 (통로가 방 테두리와 만난다)
        #
        # "바닥과 먼 순서" 로 그냥 꽂으면 남은 둘이 통로와 테두리가 되어
        # 서로 똑같은 색이 될 수 있다 (Jungle 그룹 14·15 는 잰 색이 같다).
        # 여섯 가지 배치를 다 보고 맞닿는 짝의 최솟값이 큰 쪽을 쓴다.
        rest = list(best_set)
        floor_g = max(rest, key=lum)
        rest.remove(floor_g)
        d = lambda x, y: _color_dist(col.get(x), col.get(y))
        best_asg, best_score = None, -1.0
        for pad_g, path_g, rim_g in itertools.permutations(rest):
            score = min(d(floor_g, pad_g), d(floor_g, rim_g), d(path_g, rim_g))
            if score > best_score:
                best_score, best_asg = score, (pad_g, path_g, rim_g)
        chosen = [floor_g] + list(best_asg)
        best_gap = min(best_gap, best_score) if best_gap >= 0 else best_score
        self.floor, self.pad, self.path, self.rim = ([g] for g in chosen[:4])
        self.color_gap = best_score
        self.void_wall = not self.wall      # 물러설 곳이 없으면 검은 칸
        # **걷는 변종을 못 걷는 변종으로 덮지 않는다.**
        #
        # 한 그룹이 걷는 변종과 못 걷는 변종을 함께 가질 수 있다. 앞서
        # `update(blocked)` 로 통째로 덮어써서, 걷는 몫으로 뽑힌 그룹이
        # 못 걷는 타일로 칠해졌다 — 웨이브 디펜스의 길 전체가 막혀
        # 못 걷는 칸이 89% 가 됐다 (그림으로는 멀쩡해 보였다).
        self._pool = {g: v for g, v in walkable}
        for g, v in blocked:
            self._pool.setdefault(g, v)

    # -- 쓰는 쪽 ---------------------------------------------------------
    def groups(self, role: str) -> list[int]:
        return getattr(self, role)

    def tile(self, role: str) -> int:
        """사각형에 깔 가운데 변종. 그룹의 끄트머리는 쓰지 않는다."""
        gs = self.groups(role)
        if not gs:
            return 0
        return middle_group_tile(self._pool[gs[0]])

    def fill(self, cli: "Cli", role: str, x: int, y: int, w: int, h: int):
        """네모 한 칸을 그 몫으로 칠한다.

        **한 구획은 한 그룹이다.** 칸마다 그룹을 다시 뽑으면 눈밭·풀밭·
        흙바닥이 뒤섞인 소금후추 무늬가 된다 — 실제로 그렇게 그려 보고
        걷어냈다. 사각형은 그 그룹의 가운데 변종 하나로만 채운다.
        """
        if w <= 0 or h <= 0:
            return
        gs = self.groups(role)
        if not gs and role == "wall":
            cli.edit("terrain", "fill", cli.path, str(x), str(y),
                     str(w), str(h), "0")
            return
        tile = self.tile(role)
        rows = [[tile for _ in range(w)] for _ in range(h)]
        cli.paste_tiles(x, y, rows)

    def describe(self) -> str:
        return (f"바닥 {self.floor[0]} · 통로 {self.path[0]} · "
                f"테두리 {self.rim[0]} · 발판 {self.pad[0]} · "
                f"벽 {self.wall[0] if self.wall else '검은 칸(물러섬)'} "
                f"(고도 {self.elevation}, 색 차 {self.color_gap:.0f})")


def cover_map(cli: "Cli", pal: Palette, width: int, height: int,
              margin: int = 0):
    """안 쓰는 칸은 못 걷는 지형으로 둔다.

    맵 전체를 걷는 바닥으로 깔면 경기장 밖도 돌아다닌다. 필요한 방과
    통로는 이 다음에 바닥으로 뚫는다. 못 걷는 칸이 66%를 넘으면 게임이
    튕기므로, 뚫고 난 뒤의 비율을 검증으로 확인한다. `margin` 은 가장자리를
    다시 벽으로 고정할 때 쓴다.
    """
    pal.fill(cli, "wall", 0, 0, width, height)
    if margin > 0:
        pal.fill(cli, "wall", 0, 0, width, margin)
        pal.fill(cli, "wall", 0, height - margin, width, margin)
        pal.fill(cli, "wall", 0, margin, margin, height - 2 * margin)
        pal.fill(cli, "wall", width - margin, margin, margin,
                 height - 2 * margin)


def room(cli: "Cli", pal: Palette, x: int, y: int, w: int, h: int,
         rim: int = 1, role: str = "floor", wall: bool = False):
    """방 하나를 판다 — 바닥을 깔고 **테두리를 다른 지형으로** 두른다.

    테두리가 있어야 방이 방으로 읽힌다. 실제 인기 디펜스 맵은 예외 없이
    방마다 테두리를 둘렀다.

    `wall=True` 면 테두리를 **못 걷는 지형**으로 두른다 — 방을 실제로
    가둘 때 쓴다. 기본은 걸을 수 있는 `rim` 이라 **66% 한계에 여유를
    남긴다**.
    """
    pal.fill(cli, role, x, y, w, h)
    if rim > 0 and w > 2 * rim and h > 2 * rim:
        pal.fill(cli, "rim", x, y, w, rim)
        pal.fill(cli, "rim", x, y + h - rim, w, rim)
        pal.fill(cli, "rim", x, y + rim, rim, h - 2 * rim)
        pal.fill(cli, "rim", x + w - rim, y + rim, rim, h - 2 * rim)


def pad(cli: "Cli", pal: Palette, tile_x: int, tile_y: int,
        w: int = 3, h: int = 3):
    """비콘·시작 자리 밑에 **발판**을 깐다.

    발판이 없으면 "여기 서라" 가 화면에서 안 보인다.
    """
    pal.fill(cli, "pad", tile_x - w // 2, tile_y - h // 2, w, h)

# ---------------------------------------------------------------------------
# 지형을 놓는 두 가지 길 — **ISOM 이냐 사각형이냐는 장르가 정한다**
#
# 내가 "밀리=ISOM, 유즈맵=사각형" 으로 못 박아 두고 있었다. 틀렸다.
#
#   밀리맵은 ISOM 만 쓰는 것이 맞다. 절벽이 이어져야 하고 길찾기가
#   지형을 그대로 읽기 때문이다.
#
#   유즈맵은 **컨셉과 장르가 정한다.**
#     - OX 퀴즈처럼 지형이 주인공이 아닌 것 → 사각형. O 칸과 X 칸이
#       또렷하게 갈려야 하지 자연스러울 까닭이 없다.
#     - RPG 처럼 돌아다니는 것이 재미인 것 → ISOM. 사각형이면 심심하다.
#       진짜 같은 지형이 있어야 걸어다닐 맛이 난다.
#
# 지형 방식은 설계 의도와 연결성에 맞춰 호출부에서 명시한다.
# ---------------------------------------------------------------------------

def terrain_mode(genre: str, default: str = "rect") -> str:
    """Return the caller's terrain choice; genre labels do not select terrain."""
    if default not in {"isom", "rect"}:
        raise ValueError("terrain mode must be 'isom' or 'rect'")
    return default


def isom_fill(cli: Cli, terrain: int, x: int, y: int, w: int, h: int,
              brush: int | None = None):
    """네모를 **ISOM 붓질로** 채운다 — 가장자리가 저절로 이어진다.

    `terrain fill` 과 달리 타일 값을 직접 쓰지 않는다. 브러시가 한 번에
    한 타일 남짓을 덮으므로 가로는 두 칸, 세로는 한 칸 간격으로 찍는다.
    그래야 마름모 격자에 맞아 어긋나지 않는다.
    """
    strokes = []
    for ty in range(y, y + h):
        for tx in range(x - (x % 2), x + w, 2):
            if x <= tx < x + w:
                strokes.append((tx, ty, terrain)
                               if brush is None else (tx, ty, terrain, brush))
    if strokes:
        cli.isom_batch(strokes)


def isom_blob(cli: Cli, terrain: int, rng, center_x: int, center_y: int,
              area: int, elongate: float = 1.0, bounds=None,
              brush: int | None = None) -> set:
    """덩이 하나를 ISOM 으로 놓는다. 실제로 찍은 타일 자리를 돌려준다.

    `organic_blob` 이 만든 모양을 그대로 붓질로 옮긴다. 네모가 아니므로
    RPG·좀비처럼 "돌아다니는" 맵의 지형이 된다.
    """
    cells = organic_blob(rng, area, elongate)
    strokes, done = [], set()
    for dx, dy in sorted(cells):
        tx, ty = center_x + dx, center_y + dy
        if bounds is not None:
            bx, by, bw, bh = bounds
            if not (bx <= tx < bx + bw and by <= ty < by + bh):
                continue
        done.add((tx, ty))
        strokes.append((tx, ty, terrain)
                       if brush is None else (tx, ty, terrain, brush))
    if strokes:
        cli.isom_batch(strokes)
    return done


def isom_landscape(cli: Cli, tileset_id: int, rng, width: int, height: int,
                   keep_clear=(), walls: int = 12, rises: int = 18,
                   patches: int = 22, area: int = 70, margin: int = 3) -> dict:
    """**돌아다니는 맵의 지형**을 ISOM 으로 짓는다.

    사각형 방식(`cover_map` 으로 다 덮고 `room` 으로 뚫기)과 뒤집힌
    순서다. 여기서는 **바닥이 먼저**고, 그 위에 지형 덩이를 키운다.
    그래야 길이 네모나지 않고 실제 지형처럼 보인다.

    탐험 지형이 콘텐츠가 되도록 연결된 ISOM 덩이를 놓는다 — docs/usemap/terrain.md.

    덩이를 **세 갈래로** 놓는다. 한 갈래만 쓰면 노는 자리가 텅 비고,
    지형을 세 종류만 쓰면 바닥이 한 가지 색으로 남는다 — 둘 다 겪었다.

    | 갈래 | 지형 | 걷는가 | 어디에 |
    | --- | --- | --- | --- |
    | `patches` | 낮고 걷는 지형 여럿 (흙·진흙·수풀·돌) | 걷는다 | 아무 데나 |
    | `rises` | 높고 걷는 지형 여럿 | 걷는다 | **노는 자리 안까지** |
    | `walls` | 물·용암 | **못 걷는다** | `keep_clear` 를 피해서만 |

    걸을 수 있는 지형은 길을 막지 않으므로 마을·구역 위에 얹어도 된다.
    그래야 노는 자리에도 지형이 생긴다.

    `keep_clear` 는 못 걷는 지형이 들어가면 안 되는 네모들
    `(x, y, w, h)`.
    """
    ids = isom_terrain_ids(cli, tileset_id)
    if not ids["low"]:
        raise CliError("이 타일셋에서 낮고 걷는 지형을 못 찾았습니다")
    base = ids["low"][0]

    # 1) 바닥부터. 덩이는 이 위에 얹는다.
    isom_fill(cli, base, 0, 0, width, height)

    def clear_of(tx, ty, pad=2):
        for (kx, ky, kw, kh) in keep_clear:
            if (kx - pad <= tx < kx + kw + pad
                    and ky - pad <= ty < ky + kh + pad):
                return False
        return True

    def grow(choices, count, avoid_clear: bool, blob_area: int):
        placed, tries = [], 0
        if not choices:
            return placed
        while len(placed) < count and tries < count * 40:
            tries += 1
            cx = rng.randrange(margin, max(margin + 1, width - margin))
            cy = rng.randrange(margin, max(margin + 1, height - margin))
            cx -= cx % 2                # ISOM 은 가로 두 칸이 한 걸음
            shape = organic_blob(rng, rng.randrange(blob_area // 2,
                                                    blob_area + 1),
                                 elongate=rng.uniform(0.6, 1.6))
            cells = [(cx + dx, cy + dy) for dx, dy in sorted(shape)]
            if any(not (margin <= x < width - margin
                        and margin <= y < height - margin)
                   for x, y in cells):
                continue
            if avoid_clear and any(not clear_of(x, y, 2) for x, y in cells):
                continue
            terrain = rng.choice(choices)
            cli.isom_batch([(x, y, terrain) for x, y in cells])
            placed.append((cx, cy, terrain))
        return placed

    out = dict(ids)
    out["base"] = base
    # 낮은 땅부터 여러 종류로 얼룩지게 — 바닥이 한 색으로 남지 않게.
    out["patches"] = grow(ids["low"][1:] or ids["low"], patches, False, area)
    # 걸을 수 있는 높은 땅. 노는 자리 위에도 얹는다.
    out["rises"] = grow(ids["high"], rises, False, area)
    # 못 걷는 물은 나중에, 비워 둘 자리를 피해서.
    out["walls"] = grow(ids["blocked"], walls, True, area)
    return out


def isom_terrain_ids(cli: Cli, tileset_id: int | None = None) -> dict:
    """이 타일셋의 지형 종류를 **걷는가 · 고도** 로 갈라 놓는다.

    이름 문자열이 아니라 지형 그룹의 실제 고도·이동 속성으로 고른다.

    여기서는 두 가지 실측을 겹쳐 본다.

    - `data/terrain-types.json` — 지형 종류마다 **어느 타일 그룹**이
      나오고 **고도**가 얼마인지. `measure_terrain_types.py` 가 실제로
      칠해 보고 잰 것이다.
    - `terrain_groups()` — 그 타일 그룹을 **걸을 수 있는지**.

    돌려주는 것::

        {"names": {이름: 번호},
         "low":     [낮고 걷는 지형 번호들],
         "high":    [높고 걷는 지형 번호들],
         "blocked": [못 걷는 지형 번호들],
         "by_level": {고도: [번호들]}}
    """
    types = cli.terrain_types()
    out = {"names": types, "low": [], "high": [], "blocked": [],
           "by_level": {}}
    if tileset_id is None:
        return _isom_ids_by_name(types, out)

    table = terrain_types_table(tileset_id)
    if not table:
        return _isom_ids_by_name(types, out)
    groups = terrain_groups(cli, tileset_id)

    for name, num in types.items():
        info = table.get(name)
        if not info:
            continue
        gs = info.get("groups") or []
        if isinstance(gs, str):
            gs = json.loads(gs)
        lv = info.get("levels") or {}
        if isinstance(lv, str):
            lv = json.loads(lv.replace("'", '"'))
        level = int(max(lv, key=lambda k: lv[k])) if lv else 0
        # 그 지형이 내는 타일 그룹 가운데 걸을 수 있는 것이 반을 넘으면
        # 걷는 지형으로 본다. 가장자리 그룹은 못 걷는 것이 섞인다.
        walk = [groups.get(g, (0, 0))[1] for g in gs if g in groups]
        walkable = bool(walk) and sum(1 for w in walk if w) * 2 >= len(walk)
        out["by_level"].setdefault(level, []).append(num)
        if not walkable:
            out["blocked"].append(num)
        elif level >= 1:
            out["high"].append(num)
        else:
            out["low"].append(num)
    if not out["low"] and not out["high"]:
        return _isom_ids_by_name(types, out)
    return out


def _isom_ids_by_name(types: dict, out: dict) -> dict:
    """실측 표가 없을 때 쓰는 이름 짐작. 되도록 쓰지 않는다."""
    for name, num in types.items():
        low = name.lower()
        if "water" in low or "lava" in low or "magma" in low:
            out["blocked"].append(num)
        elif low.startswith("high") or "raised" in low:
            out["high"].append(num)
        else:
            out["low"].append(num)
    return out


# ---------------------------------------------------------------------------
# 업그레이드와 기술 — **유즈맵은 이걸 고친다**
#
# scmscx 유즈맵 479장을 CHK 로 훑어 보니 업그레이드를 중앙 7가지,
# 90% 지점은 61가지(전부) 고친다. 기술도 중앙 6, 90%가 44가지 전부다.
# 밀리맵은 둘 다 중앙 0 이다 — **유즈맵만의 버릇**이고 내 생성기는
# 하나도 안 고치고 있었다 (docs/chk/anatomy.md).
# ---------------------------------------------------------------------------

def setup_usemap_upgrades(cli: Cli, humans: int, *, free_levels: int = 0,
                          max_level: int | None = None,
                          mineral: int | None = None,
                          gas: int | None = None,
                          time: int | None = None,
                          which=range(0, 12)) -> int:
    """유즈맵답게 업그레이드 값을 정한다. 고친 가짓수를 돌려준다.

    유즈맵에서 업그레이드는 **파는 것**이다. 그대로 두면 밀리맵 비용과
    시간이 그대로라 유즈맵 흐름에 안 맞는다.

    - `free_levels` — 시작할 때 이미 되어 있는 단계
    - `max_level` — 올릴 수 있는 끝 (기본값은 그대로 둔다)
    - `mineral`·`gas`·`time` — 비용. 시간은 **노말 기준 초**다

    기본 `which` 는 공격력·방어력 열두 가지다 (종족별 지상·공중).
    """
    n = 0
    for up in which:
        args = ["upgrade", "set", cli.path, str(up), "--default-costs", "off"]
        if mineral is not None:
            args += ["--minerals", str(mineral), "--mineral-factor", "0"]
        if gas is not None:
            args += ["--gas", str(gas), "--gas-factor", "0"]
        if time is not None:
            args += ["--time", str(time), "--time-factor", "0"]
        if free_levels:
            args += ["--start-level", str(free_levels)]
        if max_level is not None:
            args += ["--max-level", str(max_level)]
        try:
            cli.edit(*args)
            n += 1
        except CliError:
            break
    return n


def setup_usemap_tech(cli: Cli, *, available=(), researched=(),
                      mineral: int | None = None, gas: int | None = None,
                      time: int | None = None, energy: int | None = None,
                      which=()) -> int:
    """기술(스킬) 값을 정한다. 고친 가짓수를 돌려준다.

    `available` · `researched` 는 플레이어 목록이거나 "all"/"none" 이다.
    **일부 기술은 에너지 설정이 안 먹는다** — 시즈 모드, 커맨드 센터
    감염 등 (카페 [기초6]).
    """
    n = 0
    for t in which:
        args = ["tech", "set", cli.path, str(t), "--default-costs", "off"]
        if mineral is not None:
            args += ["--minerals", str(mineral)]
        if gas is not None:
            args += ["--gas", str(gas)]
        if time is not None:
            args += ["--time", str(time)]
        if energy is not None:
            args += ["--energy", str(energy)]
        if available or researched:
            # TECS keeps per-player masks behind its uses-default bits. Writing
            # the masks alone leaves the game on default availability.
            args += ["--uses-default", "none"]
        if available:
            args += ["--available",
                     available if isinstance(available, str)
                     else ",".join(str(p) for p in available)]
        if researched:
            args += ["--researched",
                     researched if isinstance(researched, str)
                     else ",".join(str(p) for p in researched)]
        try:
            cli.edit(*args)
            n += 1
        except CliError:
            break
    return n


def hyper_trigger(owner: str, waits: int = 63) -> str:
    """하이퍼(터보) 트리거 한 벌 — **유즈맵에 거의 필수다.**

    기본 트리거는 한 바퀴에 Fastest 기준 약 1.26초(30프레임)가 걸린다.
    그대로 두면 비콘을 밟아도 한 박자 늦고, 접촉 판정이 스쳐 지나가고,
    유닛이 뚝뚝 끊겨 죽는다.

    **반드시 `Wait` 를 달리 쓰지 않는 플레이어에게 건다.** 보통 시스템
    컴퓨터(P8)다. 한 플레이어는 동시에 웨이트 트리거를 하나만 쓸 수
    있어서, 사람 플레이어에게 걸면 그 사람의 다른 트리거가 전부
    먹통이 된다. `"All players"` 에 거는 것은 그래서 틀렸다.

    실행부 상한이 64개라 `Wait` 는 63개가 최대다. 보통 **세 벌**을
    깐다 — `hyper_triggers()` 를 쓴다.
    """
    body = "\n".join("\tWait(0);" for _ in range(waits))
    return (f'Trigger("{owner}"){{\n'
            f'Conditions:\n\tAlways();\n\n'
            f'Actions:\n{body}\n\tPreserve Trigger();\n}}')


def hyper_triggers(owner: str, copies: int = 3) -> list[str]:
    """하이퍼 트리거 세 벌. 한 벌로는 매 프레임에 못 미친다."""
    return [hyper_trigger(owner) for _ in range(copies)]


def kill_bounty(player: str, amount: int, per_score: int = 50,
                resource: str = "ore") -> str:
    """잡은 만큼만 돈을 주는 관용구 — **킬 스코어를 깎는다.**

    `Kill(..., At least, 1)` 은 "지금까지 몇 기 죽였나" 라 한 번 참이
    되면 계속 참이다. `Preserve` 와 함께 쓰면 매 주기 돈이 들어온다.

    죽은 수를 소비하는 방법은 누가 잡았는지 못 가린다. **킬 스코어**는
    플레이어별로 쌓이므로 그걸 깎으면 잡은 사람에게만 준다.

    기본 킬 점수는 미네랄x2 + 가스x4 다. **영웅은 그 두 배**다.

        저글링 50 · 마린 100 · 질럿 200 · 히드라 350 · 골리앗 400
        드라군 500 · 시즈탱크 700 · 울트라 1300 · 아콘 1400 · 배틀 2400
        짐 레이너(마린) 200 · 토라스크(울트라) 2600

    `per_score` 를 잡몹 한 마리 값으로 두면 한 마리에 `amount` 만큼
    준다. 센 유닛은 그만큼 여러 번 나눠 들어온다.
    """
    return (f'Trigger("{player}"){{\n'
            f'Conditions:\n\tScore("{player}", Kills, At least, {per_score});\n\n'
            f'Actions:\n'
            f'\tSet Score("{player}", Subtract, {per_score}, Kills);\n'
            f'\tSet Resources("{player}", Add, {amount}, {resource});\n'
            f'\tPreserve Trigger();\n}}')


TRIGGER_SEP = "\n\n//-----------------------------------------------------------------//\n\n"




def stamp_glyph(cli: Cli, pal: "Palette", glyph: str, x: int, y: int,
                w: int, h: int, role: str = "pad", thick: int = 2):
    """방 바닥에 **지형으로** 글자를 그린다 (O · X · 화살표 등).

    앞서 O 와 X 를 파일런으로 늘어놓았다. 보이긴 했지만 **유닛이라
    길을 막아** 발판 안에서 걸어다니지를 못했다 — 열두 초 안에 옮겨야
    하는 놀이에서 치명적이다. 글자는 밟고 지나갈 수 있어야 한다.

    지형으로 그리면 막지 않고, 발판 지형과 색이 멀어 글자로 읽힌다
    (`Palette` 가 맞닿는 짝의 색 차를 18 이상으로 고른다).
    """
    cx, cy = x + w / 2.0, y + h / 2.0
    rx, ry = (w - 4) / 2.0, (h - 4) / 2.0
    cells: set[tuple[int, int]] = set()

    def put(px: float, py: float):
        for dy in range(thick):
            for dx in range(thick):
                tx, ty = int(round(px)) + dx, int(round(py)) + dy
                if x + 1 <= tx < x + w - 1 and y + 1 <= ty < y + h - 1:
                    cells.add((tx, ty))

    if glyph.upper() == "O":
        n = int(4 * (rx + ry))
        for k in range(n):
            a = 2 * math.pi * k / n
            put(cx + rx * math.cos(a) - thick / 2,
                cy + ry * math.sin(a) - thick / 2)
    elif glyph.upper() == "X":
        n = int(2 * max(rx, ry)) * 2
        for k in range(n + 1):
            t = -1.0 + 2.0 * k / n
            put(cx + rx * t - thick / 2, cy + ry * t - thick / 2)
            put(cx + rx * t - thick / 2, cy - ry * t - thick / 2)
    else:
        raise CliError(f"모르는 글자입니다: {glyph!r}")

    # 한 칸씩 찍지 않고 줄 단위로 모아 찍는다 — 호출 수를 줄인다
    by_row: dict[int, list[int]] = {}
    for (tx, ty) in cells:
        by_row.setdefault(ty, []).append(tx)
    n_tiles = 0
    for ty, xs in sorted(by_row.items()):
        xs.sort()
        run = [xs[0]]
        for tx in xs[1:] + [None]:
            if tx is not None and tx == run[-1] + 1:
                run.append(tx)
                continue
            pal.fill(cli, role, run[0], ty, len(run), 1)
            n_tiles += len(run)
            if tx is None:
                break
            run = [tx]
    return n_tiles



_TERRAIN_TYPES: dict | None = None


def terrain_types_table(tileset_id: int) -> dict:
    """지형 종류 이름 → {번호, 타일 그룹, 고도}. `measure_terrain_types.py` 산."""
    global _TERRAIN_TYPES
    if _TERRAIN_TYPES is None:
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                            "data", "terrain-types.json")
        try:
            with open(os.path.normpath(path), encoding="utf-8") as f:
                _TERRAIN_TYPES = json.load(f)["types"]
        except Exception:
            _TERRAIN_TYPES = {}
    return _TERRAIN_TYPES.get(_TS_NAMES.get(tileset_id & 7, ""), {})


def group_terrain_name(tileset_id: int) -> dict[int, str]:
    """타일 그룹 → 지형 종류 이름. 두대드 갈래와 짝지을 때 쓴다."""
    out = {}
    for name, v in terrain_types_table(tileset_id).items():
        for g in v.get("groups", []):
            out.setdefault(int(g), name)
    return out

# ------------------------------------------------------------ 두대드 꾸미기
#
# **왜 있는가.** 만든 유즈맵을 실제 인기 맵과 나란히 그려 보니, 실제
# 맵의 방은 테두리에 바위·잔해가 둘려 있어 "방" 으로 읽혔다. 내 방은
# 맨바닥이었다. 앞서 실측 표에 "유즈맵 두대드 0개" 라고 적어 두었는데
# **그건 DD2 섹션만 센 것**이었다. 에디터에서 놓은 두대드는 저장할 때
# 지형(MTXM)으로 눌러 담기므로 DD2 가 비어 있어도 타일에는 남는다.
#
# 다시 세어 보니 (내려받기 상위 유즈맵 76장, 두대드 타일 = 그룹 1024 이상):
#
#     두대드 타일을 쓴 맵            70/76 = **92%**
#     두대드 칸 수                   중앙 **868칸** (사분위 398~3640)
#     걷기 경계 두 칸 안에 놓인 것  중앙 **89%** (아무 칸이나면 54%)
#
# 두대드는 **경계에 몰려 있다.** 방 테두리를 꾸미는 것이 맞다.
#
# **두대드는 길을 막을 수 있다.** 바위를 방 가운데 놓으면 동선이 끊긴다.
# 그래서 놓은 뒤 미니타일 길찾기로 **연결이 그대로인지 확인하고**, 깨지면
# 되돌려 성기게 다시 놓는다. 눈으로 좋아 보이려고 맵을 망가뜨리지 않는다.

DECOR_SKIP_KINDS = ("Bridges", "Cliff", "Water", "Coastal")


# 두대드는 **가운데를 기준으로** 놓인다. `doodad place x y` 의 (x, y) 는
# 왼위가 아니라 한가운데다 — 6x6 두대드를 (20,20) 에 놓으면 (17,17)~(22,22)
# 를 덮는다. 실제로 찍어 보고 확인했다.
#
# 앞서 이걸 왼위로 알고 썼다. 모든 두대드가 제 크기의 절반만큼 밀려 놓여
# 방 테두리를 뚫거나 벽 위에 얹혔다.

def doodad_anchor(tile_x: int, tile_y: int, w: int, h: int) -> tuple[int, int]:
    """왼위 좌표 → `doodad place` 에 넘길 가운데 좌표."""
    return tile_x + w // 2, tile_y + h // 2


def doodad_topleft(center_x: int, center_y: int, w: int, h: int) -> tuple[int, int]:
    """가운데 좌표 → 실제로 덮는 왼위 좌표."""
    return center_x - w // 2, center_y - h // 2


def place_doodad(cli: Cli, doodad_id: int, tile_x: int, tile_y: int,
                 w: int, h: int, owner: int | None = None):
    """**왼위 좌표로** 두대드를 놓는다. 가운데 변환을 여기서 한다."""
    cx, cy = doodad_anchor(tile_x, tile_y, w, h)
    args = ["doodad", "place", cli.path, str(doodad_id), str(cx), str(cy)]
    if owner is not None:
        args += ["--owner", str(owner)]
    args += ["--install", cli.install]
    cli.edit(*args)


def try_place_doodad(cli: Cli, doodad_id: int, tile_x: int, tile_y: int,
                     w: int, h: int, accept: Callable[[Cli], bool]) -> bool:
    """별도 맵에서 DD2를 놓고 검사를 통과한 저장본만 반영한다."""
    path = os.path.realpath(cli.path)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(path)) as directory:
        candidate_path = os.path.join(directory, os.path.basename(path))
        shutil.copy2(path, candidate_path)
        candidate = Cli(candidate_path, cli.install, cli.quiet)
        place_doodad(candidate, doodad_id, tile_x, tile_y, w, h)
        if not accept(candidate):
            return False
        os.replace(candidate_path, path)
    cli._tile_grid = None
    return True


_DOODAD_WALK: dict | None = None


def doodad_walk_table(tileset_id: int) -> dict[int, dict]:
    """두대드 번호 → 크기·갈래·**걷기를 막는가**.

    `measure_doodads.py` 가 만든 `data/doodad-walk.json` 을 읽는다.
    타일셋마다 두대드 240~320종 중 걷기를 안 막는 것이 160~235종이다
    (Badlands 246종 중 188종). 막는 것을 걸러 쓰면 놓고 나서 길찾기로
    되돌릴 일이 없다 — 그렇게 하던 판은 밀도를 못 올려 실측의 15분의 1
    (48칸 대 중앙 868칸) 에서 멈췄고 맵 하나에 1분이 넘게 걸렸다.
    """
    global _DOODAD_WALK
    if _DOODAD_WALK is None:
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                            "data", "doodad-walk.json")
        try:
            with open(os.path.normpath(path), encoding="utf-8") as f:
                raw = json.load(f)["doodads"]
        except Exception:
            raw = {}
        _DOODAD_WALK = {n: {int(k): v for k, v in d.items()}
                        for n, d in raw.items()}
    return _DOODAD_WALK.get(_TS_NAMES.get(tileset_id & 7, ""), {})


def _components(grid, points: list[tuple[int, int]]) -> list[int]:
    """점마다 '어느 덩이에 속하나' 를 매긴다. 못 걷는 자리는 -1."""
    from collections import deque
    H, W = len(grid), len(grid[0])
    lab = [[0] * W for _ in range(H)]
    cur = 0
    starts = []
    for (px, py) in points:
        s = nearest_walkable(grid, px, py, radius=24)
        starts.append(s)
    out = []
    seen_lab: dict[tuple[int, int], int] = {}
    for s in starts:
        if s is None:
            out.append(-1)
            continue
        if lab[s[1]][s[0]]:
            out.append(lab[s[1]][s[0]])
            continue
        cur += 1
        q = deque([s])
        lab[s[1]][s[0]] = cur
        while q:
            x, y = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if (0 <= ny < H and 0 <= nx < W and grid[ny][nx]
                        and not lab[ny][nx]):
                    lab[ny][nx] = cur
                    q.append((nx, ny))
        out.append(cur)
    # 같은 덩이인지만 중요하다 — 번호를 정규화한다
    norm, m = [], {}
    for v in out:
        if v < 0:
            norm.append(-1)
            continue
        norm.append(m.setdefault(v, len(m)))
    return norm


def decorate_rim(cli: Cli, tileset_id: int, rooms, rng,
                 keep_clear=(), band: int = 3, density: float = 0.55,
                 max_area: int = 12, tries: int = 4,
                 want_tiles: int | None = 400, inset: int = 2) -> int:
    """방 테두리 안쪽 띠에 작은 두대드를 흩는다.

    `rooms` 는 방 네모 `(x, y, w, h)` 목록, `keep_clear` 는 건드리면 안 되는
    네모 목록(유닛 무리·비콘 발판·상점 자리)이다.

    놓은 뒤 **연결이 그대로인지 확인한다.** 방마다 가운데와 네 변 가운데를
    "이어져 있어야 하는 점" 으로 잡고, 놓기 전과 같은 덩이에 있는지 본다.
    깨지면 되돌리고 밀도를 반으로 줄여 다시 한다.

    `want_tiles` 는 채우고 싶은 두대드 **칸** 수다 (실측 중앙 868칸,
    사분위 398~3640). 처음에 density 0.18·band 2 로 했더니 60칸이 나와
    실측의 15분의 1 이었다 — 눈으로도 티가 안 났다. 자리가 모자라면
    밀도를 올려 가며 채운다.

    돌려주는 것은 실제로 놓인 두대드 개수다.
    """
    import shutil

    # **걷기를 막는 두대드는 아예 쓰지 않는다.** 표가 없으면 옛 방식으로
    # 물러서지만, 그때는 밀도를 못 올린다.
    safe = doodad_walk_table(tileset_id)
    cat = [d for d in cli.doodad_catalogue()
           if d["w"] * d["h"] <= max_area
           and not any(k in d["kind"] for k in DECOR_SKIP_KINDS)
           and (not safe or (safe.get(d["id"], {}).get("walk")
                             and safe[d["id"]].get("tiles", 0) > 0))]
    if not cat or not rooms:
        return 0

    # **두대드 갈래는 지형 종류 이름과 같다.** High Dirt 바닥에는 갈래가
    # "High Dirt" 인 두대드를 놓아야 한다. Dirt 두대드를 올리면 안 어울린다 —
    # 실제로 그렇게 만들어 지적받았다. 갈래별로 나눠 두고, 놓을 자리
    # 밑의 타일 그룹이 무슨 지형인지 보고 고른다.
    by_kind: dict[str, list[dict]] = {}
    for d in cat:
        by_kind.setdefault(d["kind"], []).append(d)
    gname = group_terrain_name(tileset_id)
    tile_rows = cli.tiles(0, 0, cli.info()["width"], cli.info()["height"])

    def kind_here(tx: int, ty: int) -> str | None:
        if not (0 <= ty < len(tile_rows) and 0 <= tx < len(tile_rows[0])):
            return None
        return gname.get(tile_rows[ty][tx] >> 4)
    if safe:
        tries = 1          # 막는 것을 걸렀으니 되돌릴 일이 없다

    W, H = cli.info()["width"], cli.info()["height"]
    probes: list[tuple[int, int]] = []
    for (x, y, w, h) in rooms:
        probes += [((x + w // 2) * 4 + 2, (y + h // 2) * 4 + 2),
                   ((x + 2) * 4 + 2, (y + h // 2) * 4 + 2),
                   ((x + w - 3) * 4 + 2, (y + h // 2) * 4 + 2),
                   ((x + w // 2) * 4 + 2, (y + 2) * 4 + 2),
                   ((x + w // 2) * 4 + 2, (y + h - 3) * 4 + 2)]
    before = _components(walk_grid(cli, tileset_id, 0, 0, W, H), probes)

    def blocked(px, py, dw, dh):
        for (cx, cy, cw, ch) in keep_clear:
            if not (px + dw <= cx or cx + cw <= px
                    or py + dh <= cy or cy + ch <= py):
                return True
        return False

    backup = cli.path + ".predecor"
    shutil.copy(cli.path, backup)
    placed = 0
    try:
        for attempt in range(tries):
            spots = []
            for (x, y, w, h) in rooms:
                # **테두리 바로 위에 놓으면 벽을 뚫는다.** 두대드는 밑에
                # 무엇이 있든 제 타일을 써 버리므로, 방 테두리에 걸치면
                # 못 걷던 벽 칸이 걷는 두대드 바닥으로 바뀌어 **방에 구멍이
                # 난다.** 실제로 그렇게 해서 연결 검사가 떨어졌고 두대드가
                # 하나도 안 놓였다. `inset` 만큼 안으로 물린다.
                x0, y0 = x + inset, y + inset
                x1, y1 = x + w - inset, y + h - inset
                edge = []
                for ty in range(y0, y1):
                    for tx in range(x0, x1):
                        near = (tx - x0 < band or x1 - 1 - tx < band
                                or ty - y0 < band or y1 - 1 - ty < band)
                        if near:
                            edge.append((tx, ty))
                rng.shuffle(edge)
                want = int(len(edge) * density)
                for (tx, ty) in edge[:want]:
                    pool = by_kind.get(kind_here(tx, ty) or "") or []
                    if not pool:
                        continue          # 그 지형에 맞는 두대드가 없으면 안 놓는다
                    d = rng.choice(pool)
                    if tx + d["w"] > x1 or ty + d["h"] > y1:
                        continue
                    if blocked(tx, ty, d["w"], d["h"]):
                        continue
                    spots.append((d["id"], tx, ty, d["w"], d["h"]))
            rng.shuffle(spots)
            # **두대드끼리 겹치면 안 된다.** 겹쳐 놓으면 앞의 두대드 타일이
            # 반만 덮여 조각이 남고, 그 조각이 못 걷는 타일이라 길이
            # 막힌다. 낱개로는 다 안전한 두대드인데 117개를 섞어 놓으니
            # 연결 검사가 떨어졌다 — 자리 순서대로 놓았을 때는 우연히
            # 안 겹쳐 통과했고, 섞고 나서야 드러났다.
            taken: list[tuple[int, int, int, int]] = []

            def overlaps(px, py, dw, dh):
                for (ax, ay, aw, ah) in taken:
                    if not (px + dw <= ax or ax + aw <= px
                            or py + dh <= ay or ay + ah <= py):
                        return True
                return False

            area = 0
            for (did, tx, ty, dw, dh) in spots:
                if want_tiles and area >= want_tiles:
                    break
                if overlaps(tx, ty, dw, dh):
                    continue
                try:
                    # **가운데 기준으로 바꿔 넘긴다** — (tx, ty) 는 왼위다
                    place_doodad(cli, did, tx, ty, dw, dh)
                    placed += 1
                    area += dw * dh
                    taken.append((tx, ty, dw, dh))
                except CliError:
                    pass
            # **DD2 항목을 지우고 지형만 남긴다.** 실제 맵의 두대드는
            # 저장할 때 지형으로 눌러 담겨 DD2 가 비어 있다 (실측 DD2
            # 중앙 0~18개, 타일은 868칸). 항목을 남겨 두면 나중에
            # `doodad check` 가 자리 어긋남을 잡거나 에디터가 두대드를
            # 통째로 옮겨 지형을 되돌릴 수 있다.
            if placed:
                try:
                    cli.edit("doodad", "to-terrain", cli.path,
                             "--install", cli.install)
                except CliError:
                    pass
            after = _components(walk_grid(cli, tileset_id, 0, 0, W, H), probes)
            if after == before:
                return placed
            # 길이 끊겼다 — 되돌리고 성기게
            shutil.copy(backup, cli.path)
            placed = 0
            density /= 2.0
        return 0
    finally:
        if os.path.exists(backup):
            os.remove(backup)

# ------------------------------------------------- 맵에서 나눠 쓰는 것들
#
# **왜 있는가.** 죽음 수 칸·스위치 번호·카운트다운·순위표는 맵 하나에
# 하나씩뿐인 자원이다. 부품마다 제 마음대로 고르면 두 부품이 같은 칸을
# 써서 서로의 값을 망가뜨린다. 실제로 그렇게 될 자리가 여러 곳 있었다.
#
# 게다가 죽음 수 칸으로 아무 유닛이나 쓰면 안 된다. **게임이 저절로
# 만드는 유닛**을 칸으로 쓰면 그게 죽을 때마다 값이 틀어진다. 캐리어가
# 있는 맵에서 `Protoss Interceptor` 를 카운터로 쓰던 것이 그 예다 —
# 인터셉터는 캐리어가 계속 만들고 계속 죽는다.
#
# 아래 표는 "이 칸을 쓰면 안 되는 조건" 이다. 맵이 쓰는 유닛을 알려
# 주면 걸리는 칸을 건너뛴다.

COUNTER_SLOTS = [
    # (죽음 수 칸으로 쓸 유닛, 이것을 만들어 내는 것들)
    ("Dark Swarm",          ("Zerg Defiler", "Zerg Defiler Mound")),
    ("Disruption Web",      ("Protoss Corsair",)),
    ("Scanner Sweep",       ("Terran Comsat Station", "Terran Command Center")),
    ("Protoss Scarab",      ("Protoss Reaver", "Protoss Robotics Support Bay")),
    ("Protoss Interceptor", ("Protoss Carrier", "Gantrithor", "Protoss Stargate")),
    ("Spider Mine",         ("Terran Vulture", "Jim Raynor (Vulture)",
                             "Terran Machine Shop")),
    ("Nuclear Missile",     ("Terran Ghost", "Sarah Kerrigan",
                             "Terran Nuclear Silo")),
    ("Mutalisk Cocoon",     ("Zerg Mutalisk", "Kukulza (Mutalisk)",
                             "Zerg Greater Spire")),
    ("Zerg Lurker Egg",     ("Zerg Hydralisk", "Hunter Killer",
                             "Zerg Hydralisk Den")),
    ("Zerg Egg",            ("Zerg Larva", "Zerg Hatchery", "Zerg Lair",
                             "Zerg Hive")),
]


def units_in_play(cli: Cli, trigger_text: str = "") -> set[str]:
    """맵에 실제로 나타날 유닛 이름. 배치된 것 + 트리거가 만드는 것."""
    names = set()
    try:
        for u in cli.units():
            n = u.get("type_name")
            if n:
                names.add(n)
    except Exception:
        pass
    for m in re.finditer(r'Create Unit(?:\s*with\s*Properties)?\('
                         r'\s*"[^"]*"\s*,\s*"([^"]+)"', trigger_text):
        names.add(m.group(1))
    for m in re.finditer(r'Give Units to Player\([^,]*,[^,]*,\s*"([^"]+)"',
                         trigger_text):
        names.add(m.group(1))
    return names


class MapResources:
    """맵 하나에서 나눠 쓰는 것을 한 곳에서 준다.

        res = scmap.MapResources(in_play={"Terran Marine", "Zerg Sunken Colony"})
        life  = res.counter("목숨")          # 'Dark Swarm'
        wave  = res.counter("웨이브")        # 'Disruption Web'
        sw    = res.switch("문 열림")        # 1
        res.claim_countdown("Player 8")     # 맵에 하나뿐 — 두 번 부르면 raise
        res.claim_leaderboard("Custom")     # 순위표도 하나뿐

    같은 이름으로 다시 부르면 **같은 것**을 준다. 부품이 서로를 몰라도
    이름만 맞추면 한 칸을 함께 쓸 수 있다.
    """

    def __init__(self, in_play: "set[str] | None" = None):
        self.in_play = set(in_play or ())
        self._counters: dict[str, str] = {}
        self._switches: dict[str, int] = {}
        self._countdown: str | None = None
        self._leaderboard: str | None = None

    # -- 죽음 수 칸 ------------------------------------------------------
    def counter(self, purpose: str) -> str:
        if purpose in self._counters:
            return self._counters[purpose]
        taken = set(self._counters.values())
        for name, makers in COUNTER_SLOTS:
            if name in taken:
                continue
            if any(mk in self.in_play for mk in makers):
                continue          # 이 맵에서는 저절로 생긴다 — 값이 틀어진다
            if name in self.in_play:
                continue          # 맵에 직접 놓여 있다
            self._counters[purpose] = name
            return name
        raise CliError(
            f"죽음 수 칸이 모자랍니다 ('{purpose}'). 이미 {len(taken)}개를 "
            f"쓰고 있고, 남은 칸은 이 맵이 쓰는 유닛과 겹칩니다. 쓰는 유닛을 "
            f"줄이거나 스위치(Switch)로 바꾸세요.")

    def why_not(self, name: str) -> str | None:
        """그 칸을 왜 못 쓰는지 — 검사기가 사람에게 말해 줄 때 쓴다."""
        for slot, makers in COUNTER_SLOTS:
            if slot != name:
                continue
            bad = [mk for mk in makers if mk in self.in_play]
            if bad:
                return f"{bad[0]} 이 이 맵에 있어 {name} 이 저절로 생기고 죽는다"
        if name in self.in_play:
            return f"{name} 이 맵에 직접 놓여 있다"
        return None

    # -- 스위치 ----------------------------------------------------------
    def switch(self, purpose: str) -> int:
        """스위치는 **이름을 못 쓴다** — 1~255 번호뿐이다."""
        if purpose in self._switches:
            return self._switches[purpose]
        n = len(self._switches) + 1
        if n > 255:
            raise CliError("스위치는 255개까지입니다.")
        self._switches[purpose] = n
        return n

    # -- 하나뿐인 것 -----------------------------------------------------
    def claim_countdown(self, owner: str) -> None:
        """카운트다운 타이머는 **맵 전체에 하나**다.

        두 부품이 각자 `Set Countdown Timer` 를 걸면 서로 시간을 덮어
        쓴다. 먼저 잡은 쪽만 쓰게 한다.
        """
        if self._countdown is not None and self._countdown != owner:
            raise CliError(
                f"카운트다운 타이머는 맵에 하나뿐입니다. 이미 "
                f"'{self._countdown}' 가 쓰고 있어 '{owner}' 는 못 씁니다.")
        self._countdown = owner

    def claim_leaderboard(self, kind: str) -> None:
        """순위표도 하나다. 종류를 바꿔 걸면 앞의 것이 사라진다."""
        if self._leaderboard is not None and self._leaderboard != kind:
            raise CliError(
                f"순위표는 하나뿐입니다. 이미 '{self._leaderboard}' 로 걸려 "
                f"있어 '{kind}' 로 또 걸면 앞의 것이 사라집니다.")
        self._leaderboard = kind

    def describe(self) -> str:
        out = [f"죽음 수 칸 {len(self._counters)}개: " +
               ", ".join(f"{k}={v}" for k, v in self._counters.items())]
        if self._switches:
            out.append(f"스위치 {len(self._switches)}개: " +
                       ", ".join(f"{k}=Switch {v}"
                                 for k, v in self._switches.items()))
        if self._countdown:
            out.append(f"카운트다운: {self._countdown}")
        if self._leaderboard:
            out.append(f"순위표: {self._leaderboard}")
        return " · ".join(out)

# 있는지 표시하는 데 쓰는 유닛. 스펠이라 맵에 놓을 수 없고 실제로 죽는
# 일도 없어, 죽음 수가 순수한 변수가 된다.
PRESENCE_UNIT = "Disruption Web"


def absent_player_cleanup(humans: int, system_owner: str,
                          min_players: int = 1, grace: int = 3,
                          count_slot: str = "Disruption Web") -> list[str]:
    """**들어오지 않은 자리를 치우고, 인원이 모자라면 끝낸다.**

    유즈맵은 슬롯이 다 차지 않는 게 보통이다. 6인 맵에 넷이 들어오면
    빈 두 자리의 유닛이 필드에 남는다. 적이 그걸 때리러 가고, 전멸
    판정이 영영 참이 되지 않아 게임이 멈춘다.

    `Always()` 를 건 `"All players"` 트리거는 **실제로 들어온 사람에게만**
    돈다. 그걸로 표시를 찍고, 몇 초 뒤 표시가 없는 자리를 치운다.

    **인원은 세어야 한다.** 앞서 `min_players=3` 일 때 "P3 이 있는가" 만
    보았는데, P1·P2·P4 셋이 들어와도 지고 P3 혼자 들어오면 통과했다.
    들어온 사람마다 시스템 칸을 하나씩 올려 그 합을 본다.

    `count_slot` 은 **그 맵에 절대 나타나지 않는 유닛**이어야 한다.
    앞서 기본값이 `Protoss Interceptor` 였는데, 캐리어가 있는 맵에서는
    인터셉터가 끊임없이 생기고 죽어 인원수가 엉망이 된다. 어느 칸이
    안전한지는 맵이 쓰는 유닛에 따라 다르니 `MapResources.counter()`
    로 받아 쓰는 것이 옳다 — 기본값은 코르세어 없는 맵을 가정한다.
    """
    out = ['Trigger("All players"){\nConditions:\n\tAlways();\n'
           '\tDeaths("Current Player", "%s", Exactly, 0);\n\n'
           'Actions:\n'
           '\tSet Deaths("Current Player", "%s", Set To, 1);\n'
           '\tSet Deaths("%s", "%s", Add, 1);\n'
           '\tPreserve Trigger();\n}'
           % (PRESENCE_UNIT, PRESENCE_UNIT, system_owner, count_slot)]
    for p in range(1, humans + 1):
        out.append('Trigger("%s"){\nConditions:\n'
                   '\tElapsed Time(At least, %d);\n'
                   '\tDeaths("Player %d", "%s", Exactly, 0);\n\n'
                   'Actions:\n'
                   '\tRemove Unit("Player %d", "Any unit");\n'
                   '\tPreserve Trigger();\n}'
                   % (system_owner, grace, p, PRESENCE_UNIT, p))
    if min_players > 1:
        who = ",".join('"Player %d"' % p for p in range(1, humans + 1))
        out.append('Trigger(%s){\nConditions:\n'
                   '\tElapsed Time(At least, %d);\n'
                   '\tDeaths("%s", "%s", At most, %d);\n\n'
                   'Actions:\n'
                   '\tDisplay Text Message(Always Display, '
                   '"\\x06사람이 모자랍니다.\\x02 %d명 이상 필요합니다.");\n'
                   '\tDefeat();\n}'
                   % (who, grace + 2, system_owner, count_slot,
                      min_players - 1, min_players))
    return out



def briefing_text(lines: list[str], objectives: str | None = None,
                  hold_ms: int = 6000,
                  portraits: list[tuple[str, int]] | None = None) -> str:
    """미션 브리핑(MBRF) 을 글로 짠다.

    유즈맵을 열면 게임 전에 뜨는 화면이다. **실측 772장 중 457장(59%)이
    쓴다.** 안 쓰면 플레이어가 아무 설명 없이 맵에 던져진다.

    브리핑에는 **조건이 없다.** 플레이어와 동작만 있고, 스위치 개념도
    없다. 적힌 차례대로 흐른다.

    실측에서 쓰는 동작 (457장 기준):
        Mission Objectives  83%   화면 왼쪽에 목표를 적는다
        Text Message        78%   가운데에 글을 띄운다 (글, 밀리초)
        Wait                65%   다음 줄까지 기다린다
        Show Portrait       55%   말하는 얼굴을 띄운다 (유닛, 슬롯)
        Play WAV            24%

    `portraits`는 (유닛, 슬롯) 쌍의 목록이다. 슬롯은 0~3, 화면에 동시에
    세울 수 있는 자리 번호다 — 내레이터 하나만 세우면 `[(unit, 0)]`,
    맞은편에 위협 대상까지 세우려면 반대쪽 슬롯을 더한다.
    """
    out = []
    if objectives:
        out.append('Briefing("All players"){\n'
                   f'\tMission Objectives("{objectives}");\n}}')
    for i, line in enumerate(lines):
        body = ""
        if i == 0 and portraits:
            for unit, slot in portraits:
                body += f'\tShow Portrait("{unit}", {slot});\n'
        body += f'\tText Message("{line}", {hold_ms});\n'
        body += f'\tWait({hold_ms});\n'
        out.append('Briefing("All players"){\n' + body + '}')
    return TRIGGER_SEP.join(out)


# ===================================================================
# 부품 — 유즈맵 트리거 조각
#
# 장르마다 생성기를 따로 쓰면 결과물이 늘 똑같고, 새 장르를 만들 때마다
# 품질 바닥(하이퍼·종족·비콘 밀어내기·빈 슬롯)을 다시 챙겨야 한다.
# 그래서 **바닥은 여기 부품에 넣고, 조립은 그때그때 한다.**
#
# 부품은 트리거 글 조각(list[str])을 돌려준다. 이어 붙여서
# `TRIGGER_SEP.join(...)` 으로 만들고 `cli.apply_triggers()` 에 넘긴다.
# ===================================================================


def part_ally_humans(humans: list[str]) -> list[str]:
    """**사람끼리 동맹을 트리거로 묶는다.**

    세력(Forces) 의 Allied·Shared Vision·Enable Allied Victory 깃발이
    먹는지는 **확인하지 못했다** — 카페 [기초4] 는 안 먹는다고 적고,
    실측 맵은 대부분 켜 둔다. 어느 쪽이든 **트리거로 묶으면 확실하다.**
    협동 유즈맵이면 이것을 넣는다.

    맵 시작에 한 번만 돌면 된다 — `Preserve` 를 붙이지 않는다.
    """
    out = []
    for h in humans:
        others = [o for o in humans if o != h]
        if not others:
            continue
        # Set Alliance Status는 플레이어 인자를 하나만 받는다 — 여러 명을
        # 쉼표로 묶어 넘기면 컴파일이 깨진다(사람 3명 이상에서 재현).
        actions = "".join(
            f'\tSet Alliance Status("{o}", Allied Victory);\n' for o in others)
        out.append(f'Trigger("{h}"){{\nConditions:\n\tAlways();\n\n'
                   f'Actions:\n{actions}}}')
    return out

def part_intro(humans: list[str], lines: list[str], ore: int = 0, gas: int = 0,
               objectives: str | None = None, timer: int | None = None,
               counters: dict[str, int] | None = None) -> list[str]:
    """맨 처음 한 번 — 자원·카운터를 놓고 안내를 띄운다.

    **안내는 사람이 실행하는 트리거에 둔다.** `Display Text Message` 는
    그 트리거를 실행하는 플레이어에게만 보인다.
    """
    who = ",".join(f'"{h}"' for h in humans)
    acts = []
    if ore:
        acts.append(f'\tSet Resources("Current Player", Set To, {ore}, ore);')
    if gas:
        acts.append(f'\tSet Resources("Current Player", Set To, {gas}, gas);')
    for unit, val in (counters or {}).items():
        acts.append(f'\tSet Deaths("Current Player", "{unit}", Set To, {val});')
    for l in lines:
        acts.append(f'\tDisplay Text Message(Always Display, "{l}");')
    if objectives:
        acts.append(f'\tSet Mission Objectives("{objectives}");')
    if timer:
        acts.append(f'\tSet Countdown Timer(Set To, {timer});')
    return [f'Trigger({who}){{\nConditions:\n\tAlways();\n\n'
            f'Actions:\n' + "\n".join(acts) + '\n}']


def part_leaderboard(label: str, kind: str = "Custom") -> list[str]:
    """순위표. 실측에서 디펜스 92%, 땅따먹기 100% 가 쓴다.

    kind: Custom · Kills · Kills and razings · Control · Resources
    """
    if kind == "Kills":
        return [f'Trigger("All players"){{\nConditions:\n\tAlways();\n\n'
                f'Actions:\n\tLeader Board Kills("{label}", "Any unit");\n'
                f'\tPreserve Trigger();\n}}']
    return [f'Trigger("All players"){{\nConditions:\n\tAlways();\n\n'
            f'Actions:\n\tLeader Board Points("{label}", {kind});\n'
            f'\tPreserve Trigger();\n}}']


def part_token_shop(player: str, loc: str, token: str, effect: list[str],
                    label: str, consume: str = "remove",
                    count: int = 1) -> list[str]:
    """**물건을 갖다 주고 받는 상점** — 실측 유즈맵의 주된 상점 꼴이다.

    인기 유즈맵 134장에서 `Bring` 조건이 달린 트리거 24,125개를 세어
    보니, 값을 치르는 방식은 이랬다:

        데려온 것을 치운다   25%      조건에서 돈을 본다(Accumulate) 13%
        데려온 것을 밀어낸다 21%      자원을 깎는다(Set Resources)    7%
        데려온 것을 죽인다   16%      점수를 깎는다                   2%
                                      주인을 바꾼다                   5%

    주는 것은 유닛 45% · 죽음 수 칸(상태) 14% · 돈 9% · 스위치 8% ·
    능력치 3% 다.

    즉 **돈으로 사는 상점은 소수파**고, 표준은 "유닛을 자리로 데려가면
    그 유닛이 사라지고 다른 것이 나온다" 는 교환이다. `part_beacon_shop`
    하나만 두었던 것은 실측의 7~13%만 덮는 것이었다.

    치운다는 것이 곧 **잠금**이다. 물건이 사라지니 조건이 다시 참이 되지
    않는다 — 돈 상점처럼 따로 밀어낼 필요가 없다. 실측에서도 `Preserve`
    가 붙은 것(80%) 중 **56%가 밀어내기·치우기로 잠근다.** 스위치로
    잠그는 것은 1%, 자원 소비로 잠그는 것은 0% 다. (21%는 눈에 보이는
    잠금이 없다 — 인기 맵도 그렇다는 뜻이니, 잠금이 없다는 지적은
    보상 트리거에만 세게 걸고 나머지는 참고로만 본다.)

    `consume` 은 "remove"(치운다) · "kill"(죽인다) · "give"(주인을 바꾼다)
    중 하나다. 죽이면 상대에게 킬 점수가 들어가므로, 점수를 쓰는 맵에서는
    "remove" 를 쓴다.
    """
    if consume == "remove":
        take = f'\tRemove Unit At Location("{player}", "{token}", {count}, "{loc}");'
    elif consume == "kill":
        take = f'\tKill Unit At Location("{player}", "{token}", {count}, "{loc}");'
    elif consume == "give":
        take = f'\tGive Units to Player("{player}", "Player 8", "{token}", {count}, "{loc}");'
    else:
        raise CliError(f"consume 은 remove·kill·give 중 하나입니다: {consume!r}")
    acts = [take] + list(effect)
    acts.append(f'\tDisplay Text Message(Always Display, "{label}");')
    acts.append('\tPlay WAV("sound\\\\Misc\\\\Button.wav", 0);')
    acts.append('\tPreserve Trigger();')
    return [f'Trigger("{player}"){{\nConditions:\n'
            f'\tBring("{player}", "{token}", "{loc}", At least, {count});\n\n'
            f'Actions:\n' + "\n".join(acts) + '\n}']


def part_beacon_shop(player: str, beacon_loc: str, cost: int, effect: list[str],
                     label: str, push_to: str, resource: str = "ore") -> list[str]:
    """**돈으로 사는** 비콘 상점 한 자리.

    실측에서는 소수파다 — `Bring` 조건이 달린 트리거 24,125개 중 돈을
    보는 것이 13%, 자원을 깎는 것이 7% 였다. 표준은 물건 교환이다
    (`part_token_shop`). 값을 미네랄로 매기고 싶을 때만 이걸 쓴다.

    **산 뒤에 비콘 밖으로 밀어낸다.** 안 밀어내면 하이퍼 트리거와 맞물려
    서 있는 동안 매 프레임 사들여 돈이 순식간에 증발한다.
    """
    acts = [f'\tSet Resources("{player}", Subtract, {cost}, {resource});']
    acts += effect
    acts.append(f'\tMove Unit("{player}", "Men", All, "{beacon_loc}", "{push_to}");')
    acts.append(f'\tDisplay Text Message(Always Display, "{label} \\x02-{cost}");')
    acts.append('\tPlay WAV("sound\\\\Misc\\\\Button.wav", 0);')
    acts.append('\tPreserve Trigger();')
    return [f'Trigger("{player}"){{\nConditions:\n'
            f'\tBring("{player}", "Men", "{beacon_loc}", At least, 1);\n'
            f'\tAccumulate("{player}", At least, {cost}, {resource});\n\n'
            f'Actions:\n' + "\n".join(acts) + '\n}']


def part_patrol_path(owner: str, stops: list[str], mode: str) -> list[str]:
    """스폰한 무리를 길을 따라 보낸다. **mode 를 반드시 골라 준다.**

    실측 최빈값은 patrol(4341회, move 1159, attack 918) 이지만 그것을
    기본값으로 두지 않는다. 최빈값을 기본으로 삼는 것은 "수치에 맞추기"
    이고, 그렇게 만든 맵이 여러 번 망했다. 놀이가 정한다:

        attack  — 길을 따라가며 마주치는 것을 친다 (디펜스 웨이브)
        patrol  — 두 자리를 오간다 (순찰하는 몬스터)
        move    — 도착하면 **멈춰 선다** (자리를 잡아야 하는 경우)
    """
    if mode not in ("attack", "patrol", "move"):
        raise CliError(f"mode 는 attack·patrol·move 중 하나입니다: {mode}")
    acts = [f'\tOrder("{owner}", "Any unit", "{a}", "{b}", {mode});'
            for a, b in zip(stops, stops[1:])]
    acts.append('\tPreserve Trigger();')
    return [f'Trigger("{owner}"){{\nConditions:\n\tAlways();\n\n'
            f'Actions:\n' + "\n".join(acts) + '\n}']


def part_lives(player: str, counter: str, start: int, lose_when: str,
               where: str, leaker: str, msg: str, defeat_msg: str) -> list[str]:
    """목숨 — 조건이 참이면 하나 깎고, 0 이 되면 진다.

    `leaker` 는 **새어 나간 유닛의 주인**이다. 앞서 이 자리에 로케이션
    이름을 넣어 `Remove Unit At Location("Exit", ...)` 같은 트리거가
    나갔다. 컴파일은 통과하고 게임에서는 아무 일도 안 일어난다.

    **한 기씩 지운다.** 통째로 지우면 다섯이 새어도 목숨이 하나만 준다.

    `start` 로 초기값도 여기서 찍는다 — 호출자가 따로 기억하지 않게.
    새는 안내와 패배 문구는 호출자가 그 맵의 프로필에서 넘긴다.
    """
    if not msg or not defeat_msg:
        raise CliError("part_lives 의 누수·패배 문구는 비울 수 없습니다")
    return [
        'Trigger("%s"){\nConditions:\n\tAlways();\n'
        '\tDeaths("%s", "%s", Exactly, 0);\n\n'
        'Actions:\n'
        '\tSet Deaths("%s", "%s", Set To, %d);\n'
        '\tSet Score("%s", Set To, %d, Custom);\n}'
        % (player, player, counter, player, counter, start, player, start),

        'Trigger("%s"){\nConditions:\n\t%s\n\n'
        'Actions:\n'
        '\tRemove Unit At Location("%s", "Any unit", 1, "%s");\n'
        '\tSet Deaths("%s", "%s", Subtract, 1);\n'
        '\tSet Score("%s", Subtract, 1, Custom);\n'
        '\tDisplay Text Message(Always Display, "%s");\n'
        '\tMinimap Ping("%s");\n'
        '\tPreserve Trigger();\n}'
        % (player, lose_when, leaker, where, player, counter, player, msg, where),

        'Trigger("%s"){\nConditions:\n'
        '\tDeaths("%s", "%s", Exactly, 0);\n\n'
        'Actions:\n'
        '\tDisplay Text Message(Always Display, "%s");\n'
        '\tDefeat();\n}'
        % (player, player, counter, defeat_msg)]


def part_respawn(player: str, unit: str, where: str, message: str,
                 count: int, cooldown_counter: str,
                 guard: str | None = None) -> list[str]:
    """병력이 다 죽으면 다시 준다 — 구경만 하다 지지 않게.

    **잠금이 반드시 있어야 한다.** 조건(`Men At most 0`)은 새 유닛이
    실제로 잡히기 전까지 계속 참이라, 하이퍼 트리거와 맞물리면 한 번에
    수십 기가 쏟아진다. 죽음 수를 잠금으로 써서 한 번만 주고, 병력이
    생기면 잠금을 푼다.

    `Command(..., "Men", At most, 0)` 을 쓴다: 생산 중인 유닛까지 세므로
    헛발동이 없다. 부활 안내는 그 맵 프로필의 문장만 쓴다.
    """
    if not message:
        raise CliError("part_respawn 문구는 프로필에서 넘겨야 합니다")
    cond = [f'\tCommand("{player}", "Men", At most, 0);',
            f'\tDeaths("{player}", "{cooldown_counter}", Exactly, 0);']
    if guard:
        cond.append(f'\t{guard}')
    return [
        f'Trigger("{player}"){{\nConditions:\n' + "\n".join(cond) + '\n\n'
        f'Actions:\n'
        f'\tSet Deaths("{player}", "{cooldown_counter}", Set To, 1);\n'
        f'\tCreate Unit("{player}", "{unit}", {count}, "{where}");\n'
        f'\tDisplay Text Message(Always Display, "{message}");\n'
        f'\tCenter View("{where}");\n'
        f'\tPreserve Trigger();\n}}',
        # 병력이 생기면 잠금을 푼다
        f'Trigger("{player}"){{\nConditions:\n'
        f'\tCommand("{player}", "Men", At least, 1);\n'
        f'\tDeaths("{player}", "{cooldown_counter}", At least, 1);\n\n'
        f'Actions:\n'
        f'\tSet Deaths("{player}", "{cooldown_counter}", Set To, 0);\n'
        f'\tPreserve Trigger();\n}}']


def part_heal_zone(player: str, where: str, cost: int = 0,
                   push_to: str | None = None) -> list[str]:
    # 값을 받으면 밀어내기가 **필수**다. 안 밀어내면 비콘 위에 서 있는
    # 동안 매 프레임 결제된다 — part_beacon_shop 이 막는 바로 그 버그다.
    """회복 구역. 값을 0 으로 두면 공짜(마을), 주면 돈을 받는다.

    **퍼센트가 먼저다.** `(플레이어, 유닛, 퍼센트, 개수, 로케이션)` 이고
    개수 0 이 "전부" 다. 차례를 바꿔 쓰면 회복이 아니라 깎는 동작이 된다.
    """
    if cost and not push_to:
        raise CliError("값을 받는 회복 구역에는 push_to 가 있어야 합니다. "
                       "안 밀어내면 서 있는 동안 매 프레임 결제됩니다.")
    if cost and push_to == where:
        raise CliError("값을 받는 회복 구역의 push_to 는 회복 칸과 달라야 합니다. "
                       "같은 칸으로 밀면 조건이 계속 참입니다.")
    cond = [f'\tBring("{player}", "Men", "{where}", At least, 1);']
    acts = []
    if cost:
        cond.append(f'\tAccumulate("{player}", At least, {cost}, ore);')
        acts.append(f'\tSet Resources("{player}", Subtract, {cost}, ore);')
    acts += [f'\tModify Unit Hit Points("{player}", "Men", 100, 0, "{where}");',
             f'\tModify Unit Energy("{player}", "Men", 100, 0, "{where}");',
             f'\tModify Unit Shield Points("{player}", "Men", 100, 0, "{where}");']
    if push_to:
        acts.append(f'\tMove Unit("{player}", "Men", All, "{where}", "{push_to}");')
    acts.append('\tPreserve Trigger();')
    return [f'Trigger("{player}"){{\nConditions:\n' + "\n".join(cond) + '\n\n'
            f'Actions:\n' + "\n".join(acts) + '\n}']


def part_wave_clock(owner: str, counter: str, waves: int, seconds: int) -> list[str]:
    """웨이브 번호를 올리는 시계. 컴퓨터가 돌린다."""
    return [f'Trigger("{owner}"){{\nConditions:\n'
            f'\tCountdown Timer(At most, 0);\n'
            f'\tDeaths("{owner}", "{counter}", At most, {waves});\n\n'
            f'Actions:\n'
            f'\tSet Deaths("{owner}", "{counter}", Add, 1);\n'
            f'\tSet Countdown Timer(Set To, {seconds});\n'
            f'\tPreserve Trigger();\n}}']


def wav_trigger_literal(path: str) -> str:
    """트리거 원문에 넣는 WAV 경로. 구분자는 역슬래시 두 겹이다.

    한 겹이면 저장할 때 이스케이프가 먹혀 `soundMiscButton.wav` 처럼
    폴더가 붙는다. 이미 두 겹이거나 슬래시로 구분된 경로도 같은 꼴로 맞춘다.
    """
    parts = [part for part in re.split(r"[\\/]+", path) if part]
    if not parts:
        raise CliError("WAV 경로가 비어 있습니다")
    return "\\\\".join(parts)


def part_announce_once(humans: list[str], when: str, seen_counter: str,
                       step: int, lines: list[str],
                       wav: str | None = None) -> list[str]:
    """사람마다 **한 번만** 띄우는 안내.

    조건이 한동안 계속 참인 트리거에 `Preserve` 를 붙이면 매 프레임
    도배된다. 잠금은 스위치가 아니라 **플레이어별 죽음 수**로 건다 —
    스위치는 맵 전체에 하나뿐이라 첫 사람만 걸린다.
    """
    who = ",".join(f'"{h}"' for h in humans)
    acts = [f'\tSet Deaths("Current Player", "{seen_counter}", Set To, {step});']
    acts += [f'\tDisplay Text Message(Always Display, "{l}");' for l in lines]
    if wav:
        acts.append(f'\tPlay WAV("{wav_trigger_literal(wav)}", 0);')
    acts.append('\tPreserve Trigger();')
    return [f'Trigger({who}){{\nConditions:\n\t{when}\n'
            f'\tDeaths("Current Player", "{seen_counter}", At most, {step - 1});\n\n'
            f'Actions:\n' + "\n".join(acts) + '\n}']


def part_win(players: list[str], conds: list[str], msg: str) -> list[str]:
    """승리. **`Preserve Trigger` 를 붙이지 않는다** — 붙이면 매 틱 재발동한다.

    승리 문구는 호출자가 그 맵 프로필에서 넘긴다.
    """
    if not msg:
        raise CliError("part_win 문구는 프로필에서 넘겨야 합니다")
    who = ",".join(f'"{p}"' for p in players)
    return [f'Trigger({who}){{\nConditions:\n' +
            "\n".join(f'\t{c}' for c in conds) + '\n\n'
            f'Actions:\n'
            f'\tDisplay Text Message(Always Display, "{msg}");\n'
            f'\tVictory();\n}}']


def floor_triggers(humans: int, system_owner: str,
                   min_players: int = 1) -> list[str]:
    """바닥 중 **트리거로 되는 부분** — 하이퍼 세 벌 + 빈 자리 정리."""
    return hyper_triggers(system_owner) + \
        absent_player_cleanup(humans, system_owner, min_players)


def usemap_floor(cli: Cli, humans: int, system_owner: str,
                 computers: "list[int] | None" = None,
                 min_players: int = 1, *, race: str) -> list[str]:
    """**품질 바닥.** 어떤 유즈맵이든 이것부터 깔고 시작한다.

    바닥은 트리거만이 아니다. 앞서 이 함수가 트리거만 돌려주는 바람에
    "바닥을 깔았다" 고 하면서 종족이 '선택 가능' 으로 남고 시야도 안
    열린 맵이 나왔다. 이름이 바닥이면 바닥을 다 해야 한다:

      - 사람 슬롯 종족을 못 박고(선택 가능이면 배치 유닛이 무시된다),
        트리거가 쓰는 적을 컴퓨터로, 시작 위치 섞기를 끈다
      - 사람 **모두**에게 Map Revealer 를 깐다
      - 하이퍼 트리거 세 벌 (컴퓨터 소유)
      - 들어오지 않은 자리 정리와 인원 판정

    `computers` 는 트리거가 적·시스템으로 쓰는 플레이어 번호다. 주지
    않으면 `system_owner` 하나만 컴퓨터로 만든다.
    """
    if computers is None:
        m = re.search(r"(\d+)", system_owner)
        computers = [int(m.group(1))] if m else []
    setup_usemap_players(cli, humans, computers, race=race, computer_race=race)
    reveal_for_all(cli, humans)
    return floor_triggers(humans, system_owner, min_players)


def part_infection(humans: list[str], zombie: str, mark: str,
                   zombie_unit: str, spawn_at: str,
                   infected_message: str, spawn_count: int, lock: str) -> list[str]:
    """감염 — 병력을 다 잃은 사람이 좀비 편으로 넘어간다.

    실측 좀비 맵 35장 중 91% 가 `Set Alliance Status` 를 쓴다. 관용구는
    **죽음 수로 표시를 찍고, 그 표시를 보고 편을 바꾸는 것**이다.
    한 트리거에서 다 하려 들면 편이 바뀐 뒤에도 조건이 참이라 되풀이된다.
    """
    out = []
    who = ",".join(f'"{h}"' for h in humans)
    # 1) 병력을 다 잃으면 표시를 찍는다 (사람이 실행)
    out.append(
        f'Trigger({who}){{\nConditions:\n'
        f'\tCommand("Current Player", "Men", At most, 0);\n'
        f'\tDeaths("Current Player", "{mark}", Exactly, 0);\n\n'
        f'Actions:\n'
        f'\tSet Deaths("Current Player", "{mark}", Set To, 1);\n'
        f'\tDisplay Text Message(Always Display, '
        f'"{infected_message}");\n'
        f'\tPlay WAV("sound\\\\Zerg\\\\Advisor\\\\ZAdUpd00.wav", 0);\n'
        f'\tPreserve Trigger();\n}}')
    # 2) 표시가 찍힌 사람을 좀비 편으로 (좀비가 실행)
    for h in humans:
        out.append(
            f'Trigger("{zombie}"){{\nConditions:\n'
            f'\tDeaths("{h}", "{mark}", At least, 1);\n\n'
            f'Actions:\n'
            f'\tSet Alliance Status("{h}", Ally);\n'
            f'\tPreserve Trigger();\n}}')
    # 3) 감염자와 생존자를 **서로** 적으로 돌린다. 한쪽만 바꾸면 안 된다 —
    #    setup_usemap_players 가 사람 전원을 동맹으로 묶어 두므로,
    #    감염자가 좀비와도 생존자와도 동맹인 상태로 남는다.
    for h in humans:
        others = "".join('\tSet Alliance Status("%s", Enemy);\n' % o
                         for o in humans if o != h)
        out.append('Trigger("%s"){\nConditions:\n'
                   '\tDeaths("%s", "%s", At least, 1);\n\n'
                   'Actions:\n%s'
                   '\tSet Alliance Status("%s", Ally);\n'
                   '\tPreserve Trigger();\n}'
                   % (h, h, mark, others, zombie))
        out.append('Trigger(%s){\nConditions:\n'
                   '\tDeaths("%s", "%s", At least, 1);\n'
                   '\tDeaths("Current Player", "%s", Exactly, 0);\n\n'
                   'Actions:\n'
                   '\tSet Alliance Status("%s", Enemy);\n'
                   '\tPreserve Trigger();\n}'
                   % (",".join('"%s"' % o for o in humans if o != h),
                      h, mark, mark, h))

    # 4) 좀비가 된 사람에게 좀비 유닛을 준다.
    # 잠금을 먼저 걸고, 병력이 잡힌 뒤에만 푼다. 안 그러면 하이퍼 트리거가
    # 새 유닛을 세기 전에 같은 죽음을 여러 번 생성한다.
    out.append(
        f'Trigger({who}){{\nConditions:\n'
        f'\tDeaths("Current Player", "{mark}", At least, 1);\n'
        f'\tCommand("Current Player", "Men", At most, 0);\n'
        f'\tDeaths("Current Player", "{lock}", Exactly, 0);\n\n'
        f'Actions:\n'
        f'\tSet Deaths("Current Player", "{lock}", Set To, 1);\n'
        f'\tSet Alliance Status("{zombie}", Ally);\n'
        f'\tCreate Unit("Current Player", "{zombie_unit}", {spawn_count}, "{spawn_at}");\n'
        f'\tCenter View("{spawn_at}");\n'
        f'\tPreserve Trigger();\n}}')
    out.append(
        f'Trigger({who}){{\nConditions:\n'
        f'\tCommand("Current Player", "Men", At least, 1);\n'
        f'\tDeaths("Current Player", "{lock}", At least, 1);\n\n'
        f'Actions:\n'
        f'\tSet Deaths("Current Player", "{lock}", Set To, 0);\n'
        f'\tPreserve Trigger();\n}}')
    return out


def part_survive_timer(humans: list[str], seconds: int, msg: str) -> list[str]:
    """정해진 시간을 버티면 이긴다. 생존 문구는 호출자가 프로필에서 넘긴다."""
    if not msg:
        raise CliError("part_survive_timer 문구는 프로필에서 넘겨야 합니다")
    who = ",".join(f'"{h}"' for h in humans)
    return [f'Trigger({who}){{\nConditions:\n'
            f'\tElapsed Time(At least, {seconds});\n'
            f'\tCommand("Current Player", "Men", At least, 1);\n\n'
            f'Actions:\n'
            f'\tDisplay Text Message(Always Display, "{msg}");\n'
            f'\tVictory();\n}}']
