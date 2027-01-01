# 컨트롤 맵 만들기 — 기본 골격

한 명씩 돌아가며 게임 안에서 컨트롤 판을 만들고, **만든 사람까지 다 같이 똑같은 판을 깬다.** 이 두 가지가 뼈대다. 무엇을 해야 깨는지, 적이 어떻게 오는지,
못 깨면 무엇을 잃는지, 어떻게 끝나는지, 돈과 유닛, 지형은 모두 설계에서 고른다. 맵은 만들 때마다 새로 설계한다.

- **컨셉**과 **고민 두세 가지**를 설계 맨 위(`concept`, `choices`)에 적고, 넣는 것마다 거기에 비춰 본다.
- 늘 살아 있어야 하는 고민은 "나는 깨고 남은 못 깨는 판이 무엇일까" 다. 셈(`rules.score`)이 이 고민을 만든다.
- `examples/` 는 보고 배우는 것이다. 글, 경기장, 판, 명단과 값, 규칙, 공방 자리 가운데 많이 같은 것이 있으면 거절된다. 사용자가 비슷하게 해 달라고 했으면 그 말을 `bend.similar` 에 적는다.

```bash
export SPLASH_CLI=… SC_INSTALL=…
python3 recipe.py --design 설계.json --terrain-only ground.scx   # 구도와 지형만 (10초쯤)
python3 look.py ground.scx ground.png                            # 그림으로 본다. 확대는 --tiles X Y 너비 높이
python3 fight.py 설계.json --tune --board 3                      # 혼자 하는 판의 예산 찾기. --board 를 빼면 모두
python3 recipe.py --design 설계.json --check                     # 검사만 (1분쯤)
python3 recipe.py --design 설계.json out.scx                     # 검사하고 만들기. --keep-refused 면 거절돼도 지형을 남긴다
```

**거절**은 못 노는 것뿐이다(막힌 길, 못 깨는 판, 안 끝나는 규칙, 엔진 한계, 안 읽히는 글). 난이도의 기울기나 취향, 안 적어서 채운 칸은 `알림:` 으로만 나온다.

| 파일 | 하는 일 |
|---|---|
| `design.py` | 설계를 읽는다: 꼴, 안 적은 칸, 고른 기능에 필요한 글 |
| `rules.py` | 트리거: 공방, 판 차리기, 목표, 적의 행동, 셈, 차례, 끝맺음 |
| `ground.py` | 자리, 로케이션, 지형(isom·rect), 경기장 베끼기, 공방 건물과 진열대 |
| `quality.py` / `fight.py` | 검사 / 전투 어림. 혼자 하는 판을 잰다 |
| `play.py` | 트리거 글을 그대로 읽어 끝까지 돌려 보는 모의 |
| `look.py` | 큰 맵도 그림으로. 다른 레시피도 쓴다 |
| `units.json` | 유닛 53종(영웅 25종)의 사실과 권하는 값. 없는 유닛은 공용 표(`scripts/unit_facts.py`)에서 읽는다 |

## 원본에서 배운 것과 고를 수 있는 것

배운 맵은 scmscx id `d7sTpkBV`(트리거 296개, 배치 432개를 읽음). 원본은 아래 가운데 **굵은 것** 하나로 정해져 있다. 그대로 해도 되고 바꿔도 된다.

| 고르는 것 | 설계 칸 | 쓸 수 있는 것 |
|---|---|---|
| 목표 | `goals` | **kill** 다 잡기 / hold 시간까지 버티기 / reach 걸어서 적의 시작 자리까지 / raze 건물 부수기 |
| 적의 행동 | `orders` | **rush** 계속 달려듦 / guard 제자리 지킴 / pour 시계 5마다 종류마다 하나씩 / flank 앞뒤로 나뉘어 |
| 셈 | `rules.score` | **못 깨면 -1**, 아무도 못 깼을 때, 모두 깼을 때, 못 깬 사람 하나마다, 늦었을 때 |
| 끝 | `rules.win` | **lives** 목숨이 남은 마지막 한 명 / points 점수를 먼저 채운 사람. 둘 다 정한 차례를 다 돌면 1등 |
| 돈 | `rules.purse` | **null** 마음껏 / 합쳐서 얼마 / 우리 편과 적 따로 |
| 차례 | `turn` | **seat** 자리 차례 / random 섞되 다 한 번씩 돌 때까지 두 번 안 걸림 |
| 유닛 얻기 | `roster.*.from` | **건물에서 뽑기** / shelf 진열대 비콘에 올려 하나씩 사기 |
| 구경 | `watch` | **all** 남의 경기장도 보임 / own 자기 것만(세력의 시야 공유도 끈다) |
| 지형 | `way` | isom / rect. 자리마다 따로 |

원본과 일부러 다르게 둔 것: 아무도 못 깨면 원본은 모두 -1 이라 목숨이 많은 사람이 못 깨는 판만 내면 이기고, 같이 0이 되면 안 끝났다. 그래서 `nobody`(만든 사람)와
`nobody_rest`(나머지)를 나눴고 목숨 방식에서 `nobody_rest` 는 음수를 안 받는다. 적은 경기장 밖으로 나가면 죽지 않고 시작 자리로 돌아온다(가장자리로 꾀어 잡는 꼼수를 막는다).

## 새 맵을 설계하는 순서

설계는 JSON 하나다. 좌표와 크기는 **타일**, 상자는 `[왼쪽, 위, 오른쪽, 아래]`, 시간은 **게임 시계의 숫자**(1이 실제 0.67초). 번호는 1부터 센다.

### 1. 컨셉

어떤 판을 서로 내게 할지 한 문장. 사용자의 말에서 **목표, 적의 행동, 끝맺음** 가운데 무엇이 이 맵을 다르게 만드는지 먼저 정한다. 배경만 바꾸면 같은 놀이다.

### 2. 목표와 적의 행동 (`goals`, `orders`)

- 목록으로 적거나(`["kill", "raze"]`) 묶음으로 적는다: `{"hold": {"time": 70}, "raze": {"unit": "Power Generator", "hp": 1400}}`. `time` 을 빼면 `rules.fight`.
- 둘 넘게 고르면 만드는 사람이 비콘으로 바꾼다. 처음 적은 것이 기본이다. 하나만 고르면 비콘이 없다.
- `raze.unit` 은 스스로 싸우지 않고 공방에 없는 건물: Infested Command Center, Power Generator, Protoss Temple, Psi Disrupter, Ion Cannon, Warp Gate.
  크립이나 파일런이 있어야 서는 건물(Zerg Cerebrate, Protoss Forge 등)은 안 선다.
- raze 를 쓰면 경기장마다 그 건물이 설 `nest` 두 자리가 있어야 한다. 앞의 것은 우리가 `a` 에서, 뒤의 것은 `b` 에서 시작할 때다. 적의 시작 자리 곁이되 비콘은 피한다.
  안 되는 자리면 검사가 되는 자리를 알려 준다. 처음에는 아무 값이나 적고 `--terrain-only` 로 물어봐도 된다.
- hold 와 guard 는 함께 못 낸다(아무도 안 온다). 게임에서는 `bad_mix` 로 막는다.
- flank 를 쓰면 경기장마다 `back` 두 자리가 있어야 한다. 앞의 것은 우리가 `a` 에서, 뒤의 것은 `b` 에서 시작할 때 뒤쪽이다. 시작 자리에서 8칸 넘게 떼어야 놀라지 않는다.

### 3. 셈, 돈, 시간 (`rules`, `turn`, `watch`)

```json
"rules": {"win": {"by": "points", "goal": 10, "turns": 16}, "score": {"clear": 1, "per_fail": 1, "nobody": -1, "late": -1},
          "purse": {"mine": 700, "foe": 900}, "cap": [12, 22], "make": 100, "ready": 8, "fight": 90, "rest": 5}
```

| 칸 | 뜻 | 무엇을 보고 정하나 |
|---|---|---|
| `win` | `{"by": "lives", "start", "turns"}` 나 `{"by": "points", "goal", "turns"}` | 떨어지는 긴장이면 목숨, 끝까지 다 같이 하려면 점수. 바라는 길이는 검사가 분으로 알려 준다 |
| `score.clear` / `fail` | 깬 사람 / 남은 깼는데 못 깬 사람 | |
| `score.nobody` / `nobody_rest` | 아무도 못 깼을 때 만든 사람 / 나머지 | 못 깨는 판을 내는 것이 손해여야 한다 |
| `score.all_clear` | 모두 깼을 때 만든 사람 | 쉬운 판을 내는 것도 손해로 만들려면 음수 |
| `score.per_fail` | 만든 사람이 깼을 때 못 깬 사람 하나마다 | 점수 내기에서 어려운 판을 내게 하는 힘 |
| `purse` | null, `{"total"}`, `{"mine", "foe"}` | 고르는 맛을 크게 하려면 정한다. 명단의 값이 뜻을 갖는다 |
| `cap` | 한쪽 수. 하나로 적거나 `[우리, 적]` | 사람 수만큼 복사된다. 적은 수 대 떼면 크게 벌린다 |
| `make` | 만드는 시간 | 나머지가 기다리는 시간이다. 진열대는 하나 살 때마다 제자리에서 다시 걸어간다(8칸이면 시계 4쯤). 모자라 보이면 알려 준다. 저그는 첫 라바까지 14초쯤 |
| `ready`, `fight`, `rest` | 준비, 싸움, 결과 보기 | `fight` 는 부대가 만나 끝나는 시간의 두세 배 |

안 적은 `score` 는 0 이고 알림에 나온다.

**인원 보정은 없다.** 저마다 자기 경기장에서 똑같은 판을 따로 풀고, 적은 지금 있는 사람의 경기장에만 나온다. 혼자 하는 판(`solo`)도 마찬가지다.
함께 싸우는 판이 없어서 적의 수를 사람 수에 맞춰 늘릴 것이 없다.

### 4. 명단 (`roster`, `units`)

`"유닛 이름": 값` 이거나 `{"price", "side", "from", "name", "hp", "shields", "armor", "damage"}`. 2~24종.

- `side`: both, mine(우리 편만), foe(적만). 안 적으면 컴퓨터가 쓸 수 있는 것은 both.
- `from`: 안 적으면 원래 건물. `"shelf"` 면 진열대에서 산다. **영웅은 늘 진열대다.** 견본 옆 미네랄의 남은 양이 값이다.
  한 번 올리면 하나만 사지고 시민은 제자리로 돌아간다. 돈이 모자라면 글 없이 그대로 서 있고, 돈이 모이면 바로 사진다.
- 모두 진열대면 `hall.shop` 과 `supply` 가 필요 없고, 진열대가 없으면 `hall.shelf` 를 안 적는다.
- `hp` 따위를 적은 것만 바뀐다. 피해는 무기마다 하나라, 같은 무기를 쓰는 유닛끼리 다르게 적으면 거절된다. 속업, 사업, 기술은 처음부터 끝나 있다.
- 메딕, 러커, 디파일러, 하이템플러는 컴퓨터가 잘 못 써서 안 적으면 mine 이다. `side` 를 적으면 적으로도 넣는다. 러커는 히드라도 명단에 있어야 한다. 컴퓨터는 사람의 시야를 받아 숨은 유닛도 쏜다.
- **움직이는 유닛이면 무엇이든 된다.** `units.json` 은 추천과 권하는 값이다. 거기 없는 유닛(아비터, 아콘, 디바우러, 베슬, 퀸, 일꾼 …)은 값만 적으면 빠르기, 몸집, 무기, 기술을
  공용 표에서 읽어 진열대에 세우고 `알림:` 으로 알린다. 고치고 싶은 사실만 설계의 `units` 에 적는다: `"units": {"Protoss Arbiter": {"foe": false}}`. 닮은 것은 `{"like": "Terran Marine"}`.
- 숨는 유닛을 적으로 넣을 수 있는데 우리 편에 탐지 유닛이 없으면 알려 준다. 막지는 않는다.
- **못 쓰는 것**: 트리거로 못 만드는 유닛(Raszagal, Gerard DuGalle, Arcturus Mengsk, Aldaris …), 못 움직이는 것(건물, 시즈 모드). 마당에서 칸으로 보낼 수 없다.
  Yggdrasill 은 저그 건물에서 뽑는 맵에서만 안 된다(인구로 쓴다).
- 저글링과 스커지 값은 **두 마리** 값이다. 진열대에서도 한 번에 두 마리가 나온다.

### 5. 구도 (`people`, `map`, `grounds`, `hall`)

경기장은 `grounds` 마다 사람 수만큼 필요하다. 맵 1~4가지.

**사람은 7명이 기본이다.** 컴퓨터는 P8 하나뿐이다. `people` 을 안 적으면 7명이고, 적게 하려면 까닭(사용자가 바람, 컨셉에 꼭 필요)을 `people_why` 에 적어야 한다.
경기장은 크게 하지 말고 수만 늘린다. 자리가 모자라면 `map.size` 를 키운다.

| 칸 | 뜻 | 지킬 것 |
|---|---|---|
| `grounds[].name`, `size` | 게임에서 보이는 이름, 상자 크기 | 짝수. 걸을 땅 200칸 이상. 벌처나 공중이 돌아다니면 크게, 버티기면 작게 |
| `grounds[].at` | 사람마다 상자의 왼쪽 위. 첫째만 그리고 나머지는 베낀다 | 짝수, 서로와 공방에서 4칸 이상 |
| `grounds[].a`, `b`, `back`, `nest` | 두 편의 시작 자리, 뒤쪽 자리 둘, 부술 건물의 자리 둘. 상자 왼쪽 위에서 잰다 | `a` 와 `b` 는 14칸 이상, 끝에서 4칸 이상, 둘레 8x8칸이 정원의 1.3배만큼 비어 있게 |
| `hall.box` | 공방 전체 | 처음부터 보이는 자리다. 나머지는 가 보기 전에는 검다 |
| `hall.shop`, `supply` | 건물 상자(왼쪽 위부터 저절로 채운다), 인구 건물 | 12종이면 40x8 |
| `hall.shelf` | 진열대. 한 칸이 6x5, 줄은 상자 높이에 고르게 벌린다 | `console` 과 한 섬으로 그려진다. 두 줄이면 높이를 20쯤 주고 `console` 을 두 줄 사이에 둔다. 여러 번 사는 싼 유닛을 `roster` 차례로 가까운 칸에 |
| `hall.yard` | 마당. 왼쪽 끝이 우리 편 칸, 오른쪽 끝이 적 칸 | `pad_width`(안 적으면 5) 둘을 빼고 8칸 이상 |
| `hall.pen_mine`, `pen_foe` | 넣은 유닛의 견본이 서는 자리 | 정원의 1.2배 이상 |
| `hall.console`, `buttons`, `seats`, `give_up` | 내 차례에 시민이 서는 점, 비콘, 평소 자리, 포기 비콘 | 비콘끼리 4칸 이상. `console` 에서 어느 비콘으로 곧장 가도 다른 비콘을 안 밟게(밟으면 그것이 되고 돌아온다) |
| `hall.mine_floor`, `foe_floor` | 마당 두 칸의 바닥 | 서로 달라 보이게 |
| `hall.looks.<자리>` | `shop yard pen_mine pen_foe supply desk seats` 의 `{"way", "shape", "floor", "marks", "wall"}` | 안 적으면 네모에 `hall.floor` |
| `hall.picker` | 비콘에 올려 고르는 유닛. 안 적으면 `Terran Civilian` | 걸어 다니고 명단에 없는 유닛. 크리터(혼자 돌아다님)와 나는 유닛(경기장까지 감)은 안 된다. 이름은 `text.labels.civilian`, 글의 '시민' 도 함께 바꾼다 |
| `hall.signs` | 비콘과 이름표로 세울 유닛 | 안 적으면 `recipe.SIGNS`. 시작 자리(`start_spot`)는 비콘만 |

`buttons` 는 `start mine foe` 가 꼭 있고, 맵·목표·행동이 둘 넘으면 `ground goal order` 가 있어야 한다. `flip`(자리 바꾸기)과 `give_up` 은 빼도 된다.

### 6. 지형 (`terrain`, `looks`, `decor`)

`terrain.way` 가 기본이고 경기장이나 공방 자리마다 `way` 로 바꾼다. **컨셉에 맞는 쪽을 고른다.** 섬, 숲, 절벽이면 isom, 건물 안, 기지, 방이면 rect.

- **rect**: 적은 네모 그대로 바닥 타일을 깐다. `"wall": true` 면 둘레에 벽이 서고, `marks` 의 `"type": "벽"` 으로 안벽을 세운다. 벽은 타일셋 0, 4, 5, 6, 7 에서만 된다.
  `terrain.base` 를 `"없음"` 으로 하면 바깥이 검은 칸이 된다(모두 rect 일 때). 벽과 상자는 두 칸 단위로 맞춰진다.
- **isom**: 붓이라 그린 것보다 둘레로 2~5칸 커진다. 물가에서 7칸 안쪽에 그린다. 섬끼리 따로 보이려면 세로 6칸, 가로 12칸쯤 뗀다. 바닥이 다른 섬끼리는 16칸.
- `look.shape`: `box round oval octagon hourglass leaf cross`. `marks`: `{"type", "at": [가운데에서 dx, dy], "size": [반너비, 반높이], "shape"}`. 넓은 무늬 → 장애물 차례.
- isom 무늬는 반너비 [5, 3] 은 돼야 보인다. 어떤 지형은 둘레에 다른 지형이 저절로 깔린다(Desert `Compound`).
- `terrain.order` 붓질 차례, `terrain.shapes` 구경거리 땅, `terrain.under` 땅마다 먼저 깔 지형, `decor` 장식을 흩을 네모 목록. 모두 빼도 된다.

| 타일셋 | 못 걷는 바탕 | 건물이 서는 바닥 | 걷는 무늬 | 장애물 |
|---|---|---|---|---|
| 0 Badlands | Water | Dirt | Mud, Asphalt, Grass | High Dirt, Structure |
| 1 Space | Space | Platform | Plating, Solar Array | High Platform, Rusty Pit(턱에 막힌다) |
| 3 Ashworld | Magma | Dirt | Shale, Broken Rock | High Dirt |
| 4 Jungle | Water | Dirt | Mud, Jungle, Rocky Ground | High Dirt, Temple |
| 5 Desert | Tar | Dirt | Dried Mud, Sand Dunes, Rocky Ground | High Dirt, Compound |
| 6 Ice | Water | Snow | Moguls, Ice | High Snow |
| 7 Twilight | Water | Dirt | Mud, Crushed Rock, Flagstones | High Dirt, Basilica |

경기장마다 싸우는 방법이 달라지게 한다. 깔고 나면 `look.py` 로 **눈으로 본다**: 경기장이 서로 달라 보이나, 공방이 읽히나, 휑한 곳은 없나.

### 7. 혼자 들어왔을 때 (`solo`)

`{"lives", "level", "order": "listed|random", "retry": true, "boards": [...]}`. 컴퓨터가 적을 정해 주고, 정해진 돈으로 우리 편을 골라 깬다. 판마다 `name foe purse ground` 와 `goal order flip`.
`retry` 가 false 면 못 깨도 다음 판으로 간다. **빼면** 혼자일 때 자기가 낸 판을 자기가 푸는 연습이 된다.

- `level`: easy, normal, hard, brutal. `--tune` 이 예산마다 "이기는 부대" 의 비율을 알려 준다. easy 45~95%, normal 25~60%, hard 10~35%, brutal 1~15%. 벗어나면 알려 주기만 한다. 못 깨는 판만 거절된다.
- 어림은 손을 아주 잘 쓰는 사람이 기준이고 길막과 장애물을 모른다. 도착(reach)과 부수기(raze)는 특히 거칠다.
- 한 유닛만 뽑아서 다 되지 않게 판마다 필요한 것을 바꾼다: 스플래시, 대공, 사거리, 발.

### 8. 글과 소리 (`text`, `sounds`)

맵마다 새로 쓴다. 게임에서 쓰는 말로 짧게, 한 줄 46자까지(`description`, `briefing`, `solo_board` 는 안 잰다). 고른 기능에 필요한 칸만 요구하고, 안 쓰는 글은 알려 준다.

- 어디서나 쓰는 값: `{lives} {goal} {max_turns} {make} {fight} {ready} {cap} {foe_cap} {boards} {solo_lives} {purse_mine} {purse_foe} {purse_total}` 과 `{score_clear}` 같은 셈의 크기.
- `{color}` `{name}` `{foe}` 바로 뒤에 조사를 붙이지 않는다("보라이" 가 된다).
- 색은 [README](../README.md#글) 의 표. `objectives` 는 제목 노랑, 지는 조건 빨강, 이기는 조건 초록이 있어야 한다. 줄마다 첫머리에 색을 다시 적는다.
- 브리핑이나 목표에 꼭 알릴 것: 왼쪽은 우리 편, 오른쪽은 적 / 만든 사람도 한다 / 아무도 못 깼을 때와 모두 깼을 때 / 공중 유닛도 밖으로 나가면 죽는다.
- `text.goals`, `text.orders` 는 고른 목표와 행동을 부르는 말이고 `{task}` `{act}` 로 들어간다.
- `sounds`: `your_turn ready clear fail win lose tie` 에 스타에 있는 소리 경로(`sound\\Misc\\Buzz.wav`). 적은 것만 난다.

| `messages` 칸 | 언제 |
|---|---|
| `your_turn` / `their_turn` {color} | 차례가 시작될 때 |
| `ready` {task} {act} | 판이 차려졌을 때 |
| `full` {room} / `over` {budget} / `not_ready` / `bad_mix` | 정원 / 예산 / 한쪽이 빔 / 버티기에 안 움직이는 적 |
| `not_foe` / `not_mine` | 우리 편 전용 / 적 전용 유닛 |
| `cleared_mine` / `cleared_foe` / `cleared_all` | 비우기. 돈이 정해진 판은 양쪽을 다 비우고 돈을 돌려준다 |
| `ground` {name} / `goal` {task} / `order` {act} / `flip0` / `flip1` | 비콘으로 바꿨을 때 |
| `late` / `late_other` {color} | 시간 안에 못 만듦 |
| `clear` / `wiped` / `time_up` / `gave_up` | 싸움의 결과 |
| `kept` / `lost` / `own_trap` / `nobody` / `trapped` {n} / `too_easy` | 셈: 깼음 / 남은 깼는데 못 깸 / 내 판을 아무도 못 깸 / 남의 판을 아무도 못 깸 / 못 깬 사람 n명 / 모두 깸 |
| `out` | 목숨이 0이 됐을 때 |
| `win` / `lose` / `tie` | 끝 |
| `alone` / `solo_rule` `solo_board` `foe_fixed` `late_solo` `solo_clear` `solo_fail` `solo_win` `solo_lose` | `solo` 가 없을 때 / 있을 때 |

## 사용자가 이렇게 말하면

모두 코드를 안 고치고 설계만 바꿔 규칙 검사와 진행 모의를 통과했다(`test_recipe.py` 의 `Wishes`, `Units`).

| 말 | 바꾸는 칸 |
|---|---|
| 혼자 모드는 빼 줘 | `solo` 를 뺀다 |
| 버티기 판으로 | `goals: {"hold": {"time": 120}}` |
| 점수로 겨루고 모두 깨면 만든 사람이 손해 | `win.by: points`, `score.all_clear: -1` |
| 만드는 사람도 정해진 돈으로 | `rules.purse` |
| 영웅도 적으로 넣게 | `roster` 에 영웅, `hall.shelf` |
| 우리는 다섯, 적은 스물넷 | `cap: [5, 24]` |
| 적이 가만히 지키게 | `orders: ["guard"]` |
| 혼자 할 때 랜덤으로, 아주 어렵게 | `solo.order: random`, `retry: false`, `level: brutal` |
| 둘이서 짧게, 차례는 랜덤, 남의 판은 안 보이게 | `people: 2` 와 `people_why`, `make`, `fight`, `turn: random`, `watch: own` |
| 저글링 체력을 두 배로 | `roster.Zerg Zergling: {"hp": 70}` |
| 아비터랑 디바우러도 쓰게, 고르는 건 드론으로 | `roster` 에 그 유닛과 값, `hall.picker` |

안 되는 것: 팀끼리 겨루기, 모두 한편으로 협동하기, 한 경기장에서 사람끼리 싸우기. 뼈대가 "저마다 똑같은 판" 이라서다. 사람끼리 싸우는 것은 [tournament-control](../tournament-control/NOTES.md) 이 맞다.

## 더 얹을 때

- `--extra 자리.json`(`{"locations": [{"name", "box"}], "units": [{"unit", "x", "y", "owner"}]}`)과 `--extra-triggers 글.txt`. EUD 는 사용자가 바랄 때 그 말을 `bend.eud` 에 적어야 받는다.
- 이미 쓰는 것: P8 의 건물·장식 죽음 수(`rules.slots(설계)`), 사용자 점수, Countdown Timer, 미네랄, 랜덤이면 Switch1~3.
- `Unused Zerg Building 2`(153)는 쓰지 않는다. CLI 가 145번으로 적어 `Unused Zerg Building 1` 과 섞인다. 저장본의 유닛 번호가 트리거 글과 다르면 맵을 내보내지 않는다(`recipe.swapped`).
- **트리거로 건물을 세울 때의 조건**(OpenBW `can_place_building`. 게임에서 확인한 것은 아니다). 주인이 안 가 본 검은 땅에는 안 선다. 그래서 저장할 때 P8 의 가리개만 걷는다(`fog all 8 off`).
  P8 은 사람의 시야를 받아 경기장을 늘 보고 있으므로, 땅 유닛이나 비콘이 걸친 칸, 못 짓는 땅, 크립 없는 땅의 저그 건물도 안 선다. 모의(`play.stands`)가 같은 조건으로 본다.
- **값은 P8 칸에만 적는다.** P9~P12, 빈자리, 나간 사람의 칸에 `Set Deaths` 를 하면 게임이 말없이 무시한다. P9~P12 에는 유닛도 직접 못 만든다.
- **공방과 견본은 중립 P12 것이다.** 그래서 P7 도 사람이 쓴다. P12 에는 넘겨주고 넘겨받기만 믿는다. 만들기, 지우기, 죽이기는 OpenBW 가 무시하고 옮기기도 믿을 근거가 없어 P8 을 거친다:
  P8 로 만들어 넘기고(`rules.sample`), P8 로 넘겨받아 지운다(`rules.sweep`). 근거: 받아 둔 맵 67장이 P12 건물을 트리거로 넘긴다(1530번). P12 해처리는 라바를 안 만든다(OpenBW).
- 지금 상태는 P8 의 `Starbase (Unused)` 죽음 수다. 번호는 `rules.STATES` 의 차례(3 MAKE, 8 FIGHT …). `Wait` 를 P8 트리거에 넣지 않는다.

## 선택 항목

`options` 는 없다. 고를 것은 모두 위의 설계 칸이다. EUD 가 있어야 되는 것은 찾지 못했다. 같은 계열의 다른 판(scmscx `BDhRfcfR`, `s3VH2TfV`, `ycgHx6kR`, `jYgR8Tgj`)은 공개 정보만 보았다.

## 확인한 것과 못 한 것

- 확인함: 설계마다 트리거 글을 돌린 모의 10가지(혼자, 빈자리, 만들다·싸우다 나감, 모두 깸, 아무도 못 깸)에서 끝까지 가고 점수가 따로 센 것과 같다. 목표와 행동을 돌아가며 쓴다.
  저장한 맵을 다시 읽어 값, 능력치, 피해, 버튼이 같다. `check_map.py`, `check_buttons.py`, 렌더.
- **게임에서 확인 못 함**:
  - 도착 판정. 시작 자리 로케이션이 땅만 보게 했다(높이 값 56). 걸어서 닿아야 깨지고 공중은 안 된다.
  - 부술 건물(raze)이 트리거로 제대로 서는지, 영웅 견본과 진열대가 생각대로 보이는지.
  - 넘겨받은 건물에서 유닛이 바로 뽑히는지, 애드온이 붙은 채로 넘어오는지, 라바가 나오는 빠르기. 방식은 배운 맵과 같다.
  - P12 에 맡긴 공방이 차례마다 사람에게 넘어갔다 돌아오는 것. 만들다 나간 사람의 공방도 같은 길로 돌아온다.
  - 난이도. 전투 어림은 길막과 장애물을 모른다.
- 알려진 아쉬움: 다크템플러 견본은 숨은 채로 서 있어 안 보인다.
