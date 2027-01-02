# 밀리맵과 유즈맵이 공유하는 지형 도구

두 스킬의 `scripts/`에서 [terrain_common.py](../../tools/mapgen/terrain_common.py), [scmap.py](../../tools/mapgen/scmap.py), [bridges.py](../../tools/mapgen/bridges.py)를 불러 쓴다. 실제 구현은 `tools/mapgen/`에 있다. 레시피가 구역의 역할과 배치 순서를 정하고 공통 함수가 좌표 계산과 배치 검사를 맡는다.

## 입구를 만들고 검사하는 순서

1. 본진과 멀티의 건물·애드온·자원 자리를 먼저 정한다. [경사로](ramps.md)는 `scmap.slope_bank`로 벼랑 위아래를, [다리](bridges.md)는 `bridges.plan_bridge`로 두 제방과 물길을 계획한다. 다리의 `water_strokes`는 맵 경계까지 이어지므로 제방 밖의 자원 자리와 겹치는지도 확인한다.
2. 밀리맵의 지형은 ISOM 붓으로 그린다. `isom_strokes`는 입력 순서를 유지하고 `ordered_isom_strokes`는 위에서 아래, 왼쪽에서 오른쪽으로 정렬한다. 둘 다 격자 중심을 고른다. 맵 경계는 호출하는 쪽에서 제한한다. 네모 타일과 벽 그림을 직접 지정하는 유즈맵의 처리 순서는 레시피에서 정한다.
3. 장식을 배치할 때 `doodad_footprint`로 두대드가 차지할 칸을 구하고 예약한 칸을 제외한다. `terrain_common.doodad_fits`는 바닥 종류와 겹침을 살핀다. 설치본 배치 표는 `cli.doodad_fits`로 별도 검사한다. `decorate_and_flatten_all`은 장식을 하나라도 추가하면 기존 DD2까지 지형에 합치므로 경사로나 다리를 남겨야 하는 맵에서는 그보다 먼저 실행한다. 추가할 장식이 없으면 기존 DD2를 그대로 둔다.
4. 지형을 다 그린 뒤 [경사로](ramps.md#밀리-생성기의-기본-입구) 또는 `bridges.place_bridge`로 통로를 놓는다. DD2 배치 후보는 임시 맵에서 시험한다. 배치 표와 국소 보행 검사를 통과한 후보만 반영한다. 거절될 때 보존되는 범위는 해당 DD2를 놓기 직전의 맵이다.
5. 여러 길목을 검사할 때 `passage_routes`에 같은 좌표 단위의 보행 가능 칸, 시작점, 길목별 점유 칸, 목적지를 넘긴다. 모든 길목을 막았을 때 닿는 칸과 하나씩 열었을 때 목적지에 닿는지를 돌려준다. 우회로를 허용할지는 설계에 따라 판단한다.
6. `reach_map`은 타일 단위 시작점, 픽셀 단위 장애물 사각형, 미니타일 단위 몸집을 받는다. 결과는 도달한 미니타일 좌표별 거리다. 예를 들어 `body=4`는 한 변 32픽셀인 정사각형의 여유를 검사한다. 실제 유닛의 충돌 크기와 여러 유닛이 동시에 진입할 때의 정체는 게임에서 별도로 확인한다.

## 레시피 32개 조사 결과

[레시피 디렉터리](../../.agents/skills/starcraft-map-usemap/recipes)에서 도형 표현, 벽 타일 표, 칠하는 순서, 이동과 배치 검사, 개별 실행 시 모듈을 불러오는 경로를 비교했다.

| 레시피 | 공통화한 부분 또는 기존 구현을 둔 이유 |
|---|---|
| `arena-raise`, `random-magic` | 타원과 사각형, 도형 합치기, 무늬, ISOM 붓 순서, 벽 타일 선택 |
| `movie-show`, `quiz` | 도형 안쪽 거리, 바닥 타일 쌍, 벽 그림, 두대드 점유와 중심 좌표 |
| `hunt-rpg`, `village-rescue` | 건물 자리, 몸집별 이동, 근처 빈칸 탐색, 오브젝트 일괄 배치와 장식 |
| `unit-raise`, `control-and-hold` | 경사로 예약 칸, 이동 거리와 도달 영역, 길목별 통행 검사 |
| `lottery-control` | 장식 후보가 덮는 바닥과 두대드 중심 좌표 |
| `control-maker`, `coop-stage-control`, `evolve-raise`, `horde-hold`, `infection-tag`, `land-grab`, `role-coop`, `stack-control`, `temple-break`, `tournament-control`, `tower-build`, `turn-control`, `zombie-survival` | 같은 벽 타일 그룹 표를 공유한다. 방과 길을 구성하는 규칙은 유지한다. |
| `coop-escape`, `random-level-control`, `room-escape`, `taunt-teams` | 모듈을 단독으로 불러올 수 있게 지형 도구를 인자로 받는 방식을 유지한다. |
| `path-defense`, `random-seat-hold`, `stealth-rescue` | 벽의 받침 유무, 타일셋 키, 허용 변종 정보가 서로 다르다. |
| `bomb-dodge`, `random-blood`, `zombie-city` | 경기장 구획, 생성 구역, 장애물과 몸집 검사를 각 레시피의 규칙과 함께 유지한다. |

## 다시 확인하기

`SC_INSTALL`과 빌드한 `splash-cli`가 있는 환경에서 저장본까지 검사한다.

```sh
cd tools/mapgen
python3 -m unittest test_terrain_common test_slope_ramps test_bridges test_verify_split
MELEE_ENTRANCE_TEST=1 python3 -m unittest test_melee_entrances
```

레시피를 수정한 경우 해당 폴더의 `test_recipe.py`도 실행한다. 이전 설계와 비교할 때는 동일한 설계와 시드로 생성한 맵에서 CHK를 꺼내 비교한다. ISOM이 고른 타일 변종이 다를 때는 붓질의 순서·위치·종류·크기를 먼저 비교한다. 그다음 같은 지형을 입력해 유닛과 로케이션을 비롯한 나머지 CHK의 차이를 확인한다.
