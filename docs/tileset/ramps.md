# [지형/배치 메커니즘]

## 램프 후보를 고저 경계에 연결

- 메커니즘 이름: 타일셋 램프 doodad의 고저 전이 배치
- 적용 이유/목적: 본진·확장·중앙 사이에 실제 보행 가능한 고저 통로를 만든다.
- 보통 램프는 고지와 저지 사이에 놓는 DD2 두대드다. ISOM 붓으로 벼랑과 착지부를 만들고, `data/slope-ramps.json`에서 타일셋·고저 지형·내려가는 방향과 맞는 후보를 고른다. `doodad place`에는 타일 중심 좌표를 넘긴다. 사각 두대드의 왼쪽 위를 `(x,y)`로 놓을 때 중심은 `(x + floor(w/2), y + floor(h/2))`이고, `scmap.place_doodad`가 이 변환을 한다. `scmap.place_slope_ramp`는 설치 데이터의 `DoodadPlacibility` 표에 맞는 자리를 골라 타일당 4×4 미니타일 격자에서 양쪽 끝의 연결을 검사한다. 입구 폭, 착지 공간, 본진·확장까지의 전체 이동 경로도 따로 살핀다.
- 잘된 예시 및 실패하는 나쁜 예시: 타일셋과 방향이 맞는 doodad가 평탄한 고지·저지에 각각 겹치고, 에디터 배치 검사와 미니타일 연결 검사를 통과하며, 양쪽 착지부까지 지상군이 통과하면 성공이다. 고지 타일을 직사각형으로 덮어 ramp라 부르거나, 다른 방향/타일셋의 doodad를 놓거나, 램프 깃발·국소 BFS만으로 에디터 배치와 전체 경로까지 성립했다고 판단하는 것은 실패다.

# [에디터 타일/배치 제약사항]

- 지형 간 연결 규칙: 낮은 지형·높은 지형의 경계와 doodad의 방향/높이 단계가 맞아야 한다. SCMDraft `Height Transition`, `Pathfinder Regions`는 경사 위치와 보행 영역 단절을 찾는 진단 표시다. [오버레이 강좌](https://cafe.naver.com/edac/book5095361/76372).
- 유닛 길막/동선 보장 규칙: 실제 타일셋의 `walkable` 미니타일을 사용해 양쪽 평지에서 램프를 통과하는지 검사한다. 램프 양끝, 접근 초크, 착지 공간을 실제 게임에서도 확인한다. 코드의 국소 연결 검사를 전체 맵 통과 보장으로 간주하지 않는다.

`doodad fits`는 설치 데이터의 `DoodadPlacibility`와 현재 지형 타일 그룹을 비교한다. 직접 두대드를 배치할 때는 이를 `doodad place`보다 먼저 실행한다. [램프 후보 측정 코드](../../.agents/skills/starcraft-map-melee/scripts/measure_ramps.py), [배치·국소 경로 검사](../../tools/mapgen/scmap.py)

## 밀리 생성기의 기본 입구

1. `make_melee.py`의 기본값은 `--main-entry ramp`다. 네 방향에 공통으로 맞는 고지·저지 지형 쌍을 고르고, 본진에서 앞마당으로 향하는 방향에 벼랑과 착지부를 예약한다. 앞마당이 없을 때는 중앙 쪽을 향한다.
2. 벼랑과 접근로를 ISOM으로 칠한다. 자원·기지 예약 칸과 입구를 지형 편집 및 장식 배치에서 보호한다. 램프를 놓기 전에 본진에서 바깥쪽 착지부로 우회할 수 없는지 확인한다.
3. `scmap.place_slope_ramp`가 배치 표에 맞는 DD2 후보를 임시 맵에서 시험한다. 실패하면 생성이 실패한다.
4. 저장본을 다시 열어 필수 DD2 정렬을 확인한다. 본진에서 입구 바깥쪽 착지부까지, 그리고 스타팅과 확장 사이에 지상 경로가 있어야 한다. 검사를 통과할 수 없는 조합은 생성이 실패한다.

재현한 밀리 조합과 남은 확인 사항은 [백로그](../../BACKLOG.md#4인128x128rot90jungle-본진-램프-정렬과-연결)에서 확인할 수 있다.

# [비스듬한 벼랑과 램프]

곧은 벼랑에 네모난 램프 판을 끼우면 걸어서는 통해도 이음매가 끊겨 보인다. 원본 맵처럼 **가로 2칸에 세로 1칸**으로 비스듬한 벼랑을 깎고 6×6 램프를 물린다.

```python
low, high = scmap.slope_bank("left", 40, 32)     # 낮은 땅, 높은 땅으로 칠할 칸
# ... 그 칸대로 지형을 다 그린 뒤 ...
got = scmap.place_slope_ramp(cli, 40, 32, "left")  # {"id", "x", "y", "w", "h"} 또는 None
```

- 자리는 벼랑이 지나는 칸이고, 방향은 **내려가는 쪽**이다. `left`·`right`는 왼쪽 아래·오른쪽 아래, `up_left`·`up_right`는 왼쪽 위·오른쪽 위다.
- 램프 둘레 8칸 안에는 다른 바닥 무늬를 섞지 않는다. 배치 표가 타일 그룹까지 따지므로 맞는 자리가 없어진다.
- 벼랑은 ISOM 마름모를 따라 세로 두 칸 간격으로만 선다. 램프의 왼위 가로 좌표도 짝수여야 한다. 함수가 부른 자리에서 가까운 칸부터 찾는다.
- 자리가 없으면 맵을 그대로 두고 `None`을 준다.

## 타일셋별 실측

여덟 타일셋에서 높이가 다른 지형 쌍 271가지를 네 방향으로 깎아(시험 맵 1084장) `ramps.json`의 램프 후보를 모두 대 보았다. 아래는 6×6 램프(Installation만 4×5) 가운데 배치 표가 맞고, 놓기 전에는 막혔다가 놓은 뒤 미니타일 길찾기로 이어진 것이다. **여덟 타일셋 모두 된다.** Installation만 위로 내려가는 램프가 없다.

| 타일셋 | 높은 땅 → 낮은 땅 | left | right | up_left | up_right |
|---|---|---|---|---|---|
| Badlands | High Dirt → Dirt | 77·369 | 78·368 | 366 | 365 |
| Badlands | Structure → Asphalt | 337 | 336 | 334 | 333 |
| Space Platform | Elevated Catwalk → Platform | 263·270 | 262·269 | 267 | 266 |
| Space Platform | Platform → Low Platform | 302 | 301 | 299 | 298 |
| Space Platform | Platform → Rusty Pit | 334 | 333 | 331 | 330 |
| Space Platform | High Platform → Platform | 366 | 365 | 363 | 362 |
| Installation | Floor → Substructure | 71 | 72 | 없음 | 없음 |
| Ashworld | High Dirt → Dirt | 46·149 | 45·148 | 146 | 145 |
| Jungle | High Dirt → Dirt | 12·278 | 13·277 | 275 | 274 |
| Jungle | Temple → Jungle | 310 | 309 | 307 | 306 |
| Jungle | High Temple → High Jungle | 342 | 341 | 339 | 338 |
| Desert | Compound → Sand Dunes | 250 | 249 | 247 | 246 |
| Desert | High Compound → High Sand Dunes | 282 | 281 | 279 | 278 |
| Desert | Sandy Sunken Pit → Sand Dunes | 310 | 311 | 313 | 314 |
| Desert | High Sandy Sunken Pit → High Sand Dunes | 342 | 343 | 345 | 346 |
| Desert | High Dirt → Dirt | 378 | 377 | 375 | 374 |
| Ice | Outpost → Dirt | 242 | 241 | 239 | 238 |
| Ice | High Snow → Snow | 274 | 273 | 271 | 270 |
| Ice | High Outpost → High Dirt | 306 | 305 | 303 | 302 |
| Twilight | Basilica → Crushed Rock | 253 | 252 | 250 | 249 |
| Twilight | High Basilica → High Crushed Rock | 285 | 284 | 282 | 281 |
| Twilight | High Dirt → Dirt | 317 | 316 | 314 | 313 |

- **표에 없는 지형 쌍은 안 된다.** 예를 들어 Jungle의 High Jungle과 Dirt 사이에는 맞는 6×6 램프가 없다. 벼랑에는 High Dirt와 Dirt가 닿게 하고 다른 무늬는 8칸 밖에 둔다.
- 두 단을 한 번에 내려가는 벼랑(Space Platform의 Elevated Catwalk → Low Platform 등, 램프와 방향까지 나눠 세어 10개 조합)은 배치 표가 맞아도 걸어서 이어지지 않는다. 한 단씩 램프를 놓는다.
- Desert의 Sandy Sunken Pit은 이름과 그림은 구덩이인데 타일 고도 표시는 한 단 높다. 표의 방향은 고도 표시를 따르므로 눈에 보이는 오르내림과 반대다.
- 한 칸에 번호가 둘이면 그림만 다르고 놓이는 자리는 같다. 다만 Space Platform의 263·270과 262·269는 자리가 한 줄 어긋난다.
- 6×6이 아닌 램프(2×5, 4×5, 6×5 등)도 배치 표가 맞는 자리가 있었지만, 걸어서 이어지는지는 재지 않아 표에 넣지 않았다.
- 게임을 띄워 유닛을 걷게 해 본 것은 아니다. 미니타일 길찾기와 렌더로 본 결과다.

자료는 [slope-ramps.json](../../tools/mapgen/data/slope-ramps.json)이고, [test_slope_ramps.py](../../tools/mapgen/test_slope_ramps.py)가 표를 통째로 다시 잰다.
