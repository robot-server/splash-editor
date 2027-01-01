# 복권으로 뽑은 것으로 단계마다 싸우는 컨트롤

**이 레시피는 맵이 아니라 뼈대다.** 뼈대는 셋뿐이다: **복권을 비콘에 올려 긁는다. 이번 적과 다음 적을 미리 본다. 안 쓴 복권은 남는다.**
나머지는 모두 설계 파일(`.json`)이 정한다. 설계를 안 주면 맵을 만들지 않는다.

**계속 하는 고민**: 지금 나온 것으로 이번 적을 이길까, 한 장 더 긁을까. 더 긁으면 이번은 편하고 다음이 어렵다.

```bash
export SPLASH_CLI=.../splash-cli SC_INSTALL=.../StarCraft
python3 recipe.py  --design my.json --quick            # 값·글·지형 (몇 초). 빠진 칸과 틀린 칸을 모두 알려 준다
python3 land.py    --design my.json --show             # 지형 검사와 글자 지도. --map land.scx 는 지형만 담은 맵, --doodads 40 은 두대드 고르기
python3 balance.py --design my.json --fit              # 고른 난이도에 맞게 적의 수를 고쳐 설계에 적는다 (1분쯤)
python3 balance.py --design my.json --tune --stage 5   # 그 단계만 need 에 맞춘다
python3 balance.py --design my.json --full             # 단계마다 어떤 유닛이 좋은지. tip 을 쓸 때 본다
python3 balance.py --design my.json --seed 1           # 다른 판들로 다시 잰다
python3 recipe.py  --design my.json out.scx --against 먼저_만든.json   # 모두 재고, 통과하면 만든다 (1분쯤)
```

**거절**은 놀 수 없는 것뿐이다(길이 막힘, 자리가 안 맞음, 돈을 쓸 곳이 없음, 고른 난이도에 안 맞음, 한 판도 못 깸). 취향은 **알림**으로만 나온다.
일부러 그런 것이면 `bend` 에 까닭을 적어 끈다. 예시나 `--against` 로 준 설계와 단계 40%, 복권 칸 50%, 자리 60%, 글 20% 넘게 같으면 거절한다.
사용자가 비슷하게 해 달라고 했으면 `bend.similar` 에 그 말을 적는다.

| 파일 | 하는 일 |
|---|---|
| `design.py` | 설계를 읽고 검사하고 알림을 낸다. 로케이션의 자리 |
| `land.py` | 지형(붓, 네모 타일), 자리 검사, 밝히는 곳 |
| `fight.py` | 두 부대를 붙여 보는 어림 |
| `balance.py` | 한 판을 여러 번 셈해 난이도를 재고 적의 수를 맞춘다 |
| `rules.py` | 트리거 |
| `recipe.py` | 통과한 설계만 맵으로 내보낸다 |
| `play.py`, `test_recipe.py` | 저장한 맵의 트리거를 돌려 보는 도구와 자체 검사 |
| `data/units.json` | 쓸 수 있는 유닛과 그 유닛에 켜 둘 기술 |

## 배운 맵

scmscx `8fyhdGxT` 하나다. 트리거 154개, 로케이션, 배치, 능력치를 읽고 적었다. 글, 수치, 좌표, 소리는 가져오지 않았다. **기본값**은 이 맵을 따르고,
사용자가 다르게 말하면 설계 칸으로 바꾼다.

| 원본 | 이 뼈대 |
|---|---|
| 시민을 비콘에 올리면 유닛 하나가 싸움터에 나온다. 24칸에 꽝 6칸 | 한 칸에 여러 기, 미네랄, 복권, 보너스도 나오게 할 수 있다. 스위치로 뽑아 확률이 정확하다 |
| 단계가 바뀌면 내 유닛이 모두 사라진다 | `rules.keep`: 모두 사라짐, 모두 따라감, 고른 유닛만 따라감 |
| 임무 창에 이번 적 | 이번 적과 다음 적. 다음까지 알아야 아낄지 정할 수 있다 |
| 단계마다 복권 한 장, 10킬마다 보너스(모아서 바꿀수록 이득) | 장수, 교환비, 보너스가 있는지, 단계의 상, 복권 가게를 고른다 |
| 킬로 번 미네랄은 업그레이드와 프로브 건물에 쓴다 | 업그레이드, 복권 가게 가운데 고르거나 둘 다 뺀다. 프로브는 뺐다. 지을 수 있다는 것을 모르면 꽝이나 같다 |
| 적이 한곳에서 한꺼번에 나와 순찰한다 | 여러 곳, 나눠 오기, 어택땅·순찰·제자리 |
| 다 잡으면 통과, 30단계 | 다 잡기, 버티기, 대장 잡기. 1~60단계 |
| 싸움터 하나에서 함께 | 싸움터를 옮겨 가거나, 저마다 제 싸움터에서 싸운다 |
| 1번이 유닛을 옮기면 시작 | 있는 사람 가운데 맨 앞 번호가 옮긴다. 시계가 0이 되면 저절로 시작한다 |
| 1번이 다른 사람을 내보낼 수 있다 | 없다 |

비슷한 레시피와 다른 점: `path-defense` 의 복권은 뽑은 유닛으로 길목을 지키고 컨트롤이 거의 없다. `stack-control` 은 부대를 **사서** 쌓는다. 여기는 무엇이 나올지 모르고,
아끼는 것은 복권이다. `coop-stage-control` 은 늘 같은 유닛이다.

## 새 맵을 설계하는 순서

### 1. 컨셉, 고민, 난이도

상황 한 문장과 고민 두세 가지를 쓴다. 그다음 `difficulty` 를 정한다. `people` 은 **몇 명이 할 때 그 난이도인가**다. 몇 명이 하든 적도 받는 것도 같으니,
사람이 적으면 그만큼 어렵고 많으면 쉽다. `level` 은 쉬움(75% 넘게 깬다)·보통(50~80%)·어려움(25~55%)·아주 어려움(5~30%)·지옥(8% 아래)이고, `win` 으로 비율을 직접 적어도 된다.
사람 수에 따라 달라지게 해 달라고 할 때만 `headcount` 를 켠다.

함께 싸우는 맵은 사람이 하나 늘 때마다 받는 복권이 통째로 는다. 그래서 혼자 10~20% 깨는 맵은 둘이면 거의 다 깨고, 셋에게 빠듯한 맵은 혼자서는 아주 잘해도 못
깬다(모의가 알려 준다). 누가 할 맵인지 먼저 정한다. 혼자 해 볼 사람이 있으면 `people: 1` 에 낮은 `win` 으로, 여럿이 땀나게 할 맵이면 `people` 을 그 수로 둔다.
사람이 늘어도 난이도가 그대로인 맵은 `fight: each` 다.

### 2. 규칙 (`rules`)

어떤 놀이로 느껴질지가 여기서 갈린다. 컨셉에 맞는 것을 고른다.

| 고르는 것 | 이렇게 된다 |
|---|---|
| `fight: together` | 한 싸움터에서 함께 막는다. `places.arenas` 를 여러 곳 두고 `stages[].arena` 로 옮겨 다닐 수 있다 |
| `fight: each` | 저마다 제 싸움터에서 똑같은 적과 싸운다. 다 잃으면 그 단계를 쉬고 목숨이 준다 |
| `win: last` (each 일 때) | 마지막까지 남은 사람이 이긴다. 빼면 한 사람이라도 끝까지 가면 함께 이긴다 |
| `keep: none` | 단계마다 유닛이 사라진다. 아낄 것은 복권뿐이다 |
| `keep: all` | 살아남은 것이 따라간다. 덜 잃는 것이 실력이 된다. **부대가 눈덩이처럼 불어나니** 처음 복권과 돈을 줄이고 `need` 를 뒤로 갈수록 가파르게 둔다 |
| `keep: ["유닛"]` | 고른 유닛(영웅 하나 등)만 따라간다 |
| `lives` | 함께 싸우면 전멸한 단계를 다시 한다. 처음 받은 장수만큼 채워 준다 |

### 3. 복권 (`pool`, `blank`)

`weight` 와 `blank` 를 더해 16, 32, 64 가운데 하나로 맞춘다. 한 줄은 `{"unit", "weight", "count"}` 이거나 `{"gives": "ore|ticket|token", "amount", "weight"}` 다.
`say` 와 `sound` 를 적으면 그것이 나올 때만 그 글과 소리가 나온다(대박에 쓴다).

- **무엇을 고민하게 하고 싶은가**로 정한다. 흩어진 조합은 "이번 적에 무엇이 맞나"가, 대박 한둘과 싼 것 여럿은 "대박이 나왔을 때 얼마나 아끼나"가 고민이 된다.
- 약한 유닛은 `count` 로 여럿 주면 한 장의 값이 고르게 되고, 혼자 주면 꽝에 가까워진다.
- 공중 적을 넣을 거면 하늘을 때리는 것이 넉넉해야 한다. 땅만 싸우는 맵이면 상관없다. 나는 유닛은 땅만 때리는 적에게 거저 이긴다.
- 꽝이 많을수록 두근거리고 운에 끌려다닌다. 0이어도 된다.
- 다크 템플러, 러커, 고스트, 레이스는 숨어도 적이 보고 쏜다(적이 사람의 시야를 함께 본다). `tip` 에 "숨어서 잡으라"고 적지 않는다.

### 4. 단계 (`stages`)

한 단계는 `foes` 하나이거나 `waves`(나눠 오는 묶음)다. 수는 어림으로 적고 `need` 를 고민한다. `need` 는 **모두 합쳐 몇 장이면 비기나**이고 `--fit` 과 `--tune` 이
여기에 맞춰 수를 고친다(적은 수의 네 배까지).

| 칸 | 고르는 것 |
|---|---|
| `from` | 나오는 자리 하나나 목록. 목록이면 나눠 나온다 |
| `order` | `attack`(곧장 온다), `patrol`(오가다 가까운 것을 문다), `hold`(제자리에서 지킨다. 우리가 가야 한다) |
| `waves[].after` | 시계 숫자. 앞의 적을 다 잡으면 더 일찍 온다. `"clear"` 면 다 잡아야만 온다 |
| `aim` | 없으면 다 잡기. `{"hold": 150}` 은 버티기, `{"leader": 유닛}` 은 그것만 잡으면 끝. `say` 가 임무 창에 붙는다 |
| `arena` | 싸울 곳. 안 적으면 앞 단계와 같다 |
| `tickets`, `reward` | 이 단계에 더 받는 장수, 깨면 받는 것(`ticket` `ore` `token`) |

- 단계마다 성격이 달라야 미리 보는 뜻이 있다. 종류, 오는 곳, 오는 때, 목표 가운데 하나씩 바꾼다.
- `keep: none` 이면 `need` 를 **톱니처럼** 둔다. 쉬운 단계에서 남긴 복권을 어려운 단계에 쓰는 것이 이 놀이다.
- `need` 의 합은 받는 복권(처음 + 단계마다 + 보너스 + 가게) x `difficulty.people` 보다 조금 작게 시작하면 `--fit` 이 몇 번 만에 맞춘다.
- **적을 늘릴수록 받는 것도 느는지 본다.** 킬 보너스나 킬 돈이 잦으면 적을 아무리 늘려도 안 어려워진다. `--fit` 이 계속 100% 라고 하면 이것이다. `kills` 를 올린다.
- 센 것 하나와 약한 것을 한 단계에 섞으면 맞추기가 센 것에 끌려가 약한 것이 한두 마리로 준다. 대장으로 쓸 거면 `aim.leader` 로 두거나 `stats` 로 체력을 올린다.
- 서로 못 때리는 짝(나는 유닛과 울트라)은 싸움이 늘어진다. 하늘을 때리는 적을 조금 섞는다.

### 5. 복권과 돈

`tickets` 만 꼭 있어야 한다. `bonus`, `pay`, `shop`, `upgrades` 는 컨셉에 필요할 때만 넣고 나머지는 칸을 뺀다.

- 받는 때를 정한다: 고르게 나눠 주면 단계마다 고민이 되고, 처음에 몰아 주면 길게 아끼는 고민이 된다. 어려운 단계 앞에 `stages[].tickets` 로 더 줄 수도 있다.
- `bonus.trades` 는 모을수록 이득이어야 모을지 말지가 고민이 된다.
- `shop` 은 미네랄로 복권을 사는 비콘이다. 값은 비콘 이름과 옆의 미네랄 양에 나온다. 사는 유닛(`units.buyer`)이 따로 나온다.
- 업그레이드는 끝까지 남는다. **나오는 테란·프로토스 유닛의 공업과 방업은 한 칸짜리라도 모두 연다.** 레이스가 나오는데 공중 공업만 안 되면 고장으로 보인다.
  일부만 팔라는 말을 들었으면 `bend.upgrades` 에 적는다. `lines` 로 번호마다 값과 끝 단계를 다르게 한다.
- 번호: 7·0 보병 공업·방업, 8·1 차량, 9·2 테란 공중, 13·5 프로토스 지상, 14·6 프로토스 공중, 16 마린 사업, 33 드라군 사업, 34 질럿 발업. 뒤의 셋은 팔지 않으면 처음부터 끝나 있다.
  저그 것은 해처리에서 라바가 나와 못 넣는다. 저그가 나오면 업그레이드가 없다고 `briefing` 에 적는다.
- `locked` 로 처음부터 끝나 있는 기술과 속업을 막는다: `{"techs": [3], "upgrades": [17]}` 은 마인과 벌처 속업이 없다. 번호는 `data/units.json` 의 `tech`, `up` 이다.
- 건물은 레시피가 고르고 파일런을 가운데에 세운다. 1~8채다. `land.py` 가 몇 채인지 알려 준다. 마당은 그 사람의 건물이 저절로 밝힌다.

### 6. 싸움터와 복권방 (`map`, `places`)

**붓**(`map.paint`)은 절벽과 물가가 있는 자연 지형, **네모 타일**(`map.tiles`)은 기지, 정거장, 방에 어울린다. 섞어도 된다(타일이 붓 위에 덮인다).

- 붓: `ellipse`(`at`, `r`, `power`) `ring`(`at`, `r`, `width`) `line`(`points`, `width`) `poly`(`points`). `wobble` 로 테두리를 흔들고 `order` 의 뒤쪽 지형이 제 모양을 지킨다.
- 타일: `{"floor": [{"terrain", "box": [x, y, 너비, 높이]}], "wall": 둘레에 벽을 두를지, "rest": 남는 칸}`. 왼쪽 끝과 너비는 짝수. 뒤에 적은 바닥이 위로 온다.
  벽은 badlands, jungle, desert, ice, twilight 에서 된다. space 는 `rest` 를 `Space` 로 두면 우주에 뜬 바닥이 된다. 기둥은 못 걷는 칸을 네모로 뚫는다.
- 구도는 매번 새로 짠다: 골짜기 하나, 방을 옮겨 가기, 나란한 줄 여럿, 가운데서 사방을 막기, 굽은 길. 적 자리는 `start` 에서 12칸 넘게 뗀다.
- 넓은 벌판이 되지 않게 한다. 방 하나는 한 화면 반쯤이 알맞고, 바닥을 두세 가지로 나누고 모서리를 깎는다. 싸움터 안의 물건은 `shows` 로 놓는다(중립, 무적).
- 복권방은 싸움터 안에 둬도 된다(알림이 나온다). 복권과 비콘에 올리는 유닛은 무적이라 안 죽는다. 떨어뜨려 두면 싸우다 긁기가 손이 더 간다.
- **`home` 과 `scratch` 는 가로 16칸, 세로 8칸 안에 둔다.** 시작할 때 화면이 그 가운데를 비춘다. 다른 비콘은 `home` 에서 5칸 넘게, `go` 는 `ready` 옆에 둔다.
- 보너스 비콘과 가게 비콘 위쪽 3칸은 견본과 미네랄이 설 자리로 비운다.
- 안 가 본 곳은 검다. 복권방과 첫 싸움터만 밝고, 다른 싸움터는 갈 때 밝아진다.

지형 이름. 같은 높이의 바닥끼리는 걸어서 이어지고, 낮은 바닥과 높은 바닥 사이는 절벽이라 못 지나간다.

| 타일셋 | 건물 됨: 낮은 / 높은 | 걷지만 건물 안 됨 | 못 걸음 |
|---|---|---|---|
| badlands | Dirt, Mud, Grass, Asphalt / High Dirt, High Grass | Rocky Ground, Structure(높음) | Water |
| space | Low Platform / Platform, Dark Platform, Plating, High Platform, High Plating, Elevated Catwalk | Rusty Pit, Solar Array | Space |
| ash | Dirt / High Dirt | Lava, Shale, Broken Rock, High Lava, High Shale | Magma |
| jungle | Dirt, Mud, Jungle / High Dirt, High Jungle / Raised Jungle(높은 바닥과도 절벽으로 갈린다) | Rocky Ground, Ruins, Temple, High Ruins, High Temple | Water |
| desert | Dirt, Dried Mud, Sand Dunes / Sandy Sunken Pit, High Dirt, High Sand Dunes, High Sandy Sunken Pit | Rocky Ground, Crags, Compound, High Crags, High Compound | Tar |
| ice | Snow, Moguls, Dirt, Grass / High Snow, High Dirt, High Grass | Ice, Rocky Snow, Outpost(높음), High Outpost | Water, High Water |
| twilight | Dirt, Mud, Crushed Rock, Flagstones, Sunken Ground / High Dirt, High Crushed Rock, High Flagstones | Crevices, Basilica(높음), High Basilica | Water |

installation 은 업그레이드 건물을 지을 바닥이 없다. ice 의 `Ice` 는 붓으로 그리면 둘레가 막혀 연못이 된다. 타일로 깔 때는 높이가 달라도 절벽 없이 붙는다.

### 7. 글과 소리

컨셉에 맞춰 전부 새로 쓴다. 색은 `\u0002`(기본) `\u0003`(노랑: 할 일, 비콘) `\u0004`(흰색: 이름, 숫자) `\u0006`(빨강: 위험, 짐) `\u0007`(초록: 얻음, 이김)만 된다.
핵심 낱말만 칠하고 `\u0002` 로 돌아온다. 제목과 브리핑에는 색을 새로 넣지 않는다.

| 나쁜 글 | 좋은 글 |
|---|---|
| 운명이 당신의 동료를 정합니다 | 복권을 왼쪽 비콘에 올리면 유닛이 하나 나옵니다 |
| 공중 위협에 대비하십시오 | 나는 적입니다. 히드라와 고스트를 모으세요 |
| 패배했습니다 | 유닛도 복권도 없습니다. 쉬운 단계에서 복권을 더 아껴 보세요 |

`first` 에는 **나온 유닛이 복권이라는 것과 어느 비콘에 올리는지**를, `tip` 에는 그 적에게 무엇이 좋은지를 적는다. `--full` 의 괄호 안 수는 적 전체의 몇 몫을
혼자 맡는지다. 1이면 혼자 비기고 4는 적이 못 때린다는 뜻이다. `sounds` 는 스타에 원래 있는 소리의 경로다. 안 적으면 뽑기, 꽝, 단계 소리만 기본으로 난다.

### 8. 재고 고치기

`--quick` → `--fit` → `balance.py --full` 로 `tip` 고치기 → 만들기 차례다. 난이도는 `people` 명이 잘할 때의 비율로 재고, 고른 폭에 안 들면 거절한다. 아래는 알림으로만 나온다.

| 알림 | 볼 곳 |
|---|---|
| 받는 대로 다 긁어도 비슷하게 깬다 | 쉬운 단계와 어려운 단계를 더 벌린다 |
| 적을 안 보고 긁어도 비슷하게 깬다 | 유닛마다 잘 잡는 적이 갈리게 한다 |
| 어택땅만 해도 비슷하게 깬다 | 느린 적, 제자리를 지키는 적, 손으로 이득 보는 유닛을 늘린다 |
| 한 단계에서 많이 진다 | 그 단계의 `need`. 마지막 고비로 일부러 둔 것이면 그대로 둔다 |

다른 판들로 재면 5~10%p 흔들린다. 폭의 끝에 걸리면 `--seed 1` 로 다시 재서 어느 쪽이든 드는 설계로 고친다. **어림**은 두 부대를 빈 땅에 놓고 붙인 것이다. 길막,
장애물, 언덕, 시야는 없고 마법은 거칠다. 게임을 돌린 결과가 아니다.

만들면서 겪은 것:

| 모습 | 까닭과 고친 법 |
|---|---|
| 시작해도 복권이 안 나왔다 | 사람 수를 P10 의 죽음 수에 세었다. 게임은 P9~P12 와 빈자리를 바꾸지 않는다. 공용 값을 모두 P8 로 옮기고, 시험 도구도 게임처럼 무시하게 했다 |
| 어떻게 뽑는지 모른다 | 긁는 비콘이 화면 밖이었고 뽑는 법은 브리핑에만 있었다. 한 화면에 넣고 `first`, `goal` 을 더했다 |
| 레이스가 나오는데 공업이 안 된다 | 드문 유닛의 업그레이드를 뺐었다. 나오는 것은 모두 연다 |
| 소리가 안 났다 | 설치본에 없는 경로였다. 시험이 모든 소리를 설치본에서 찾는다 |
| 마지막 상대가 떨어졌는데 다음 단계로 넘어갔다 | 이긴 것을 단계를 넘기기 전에 본다 |
| 가디언 30마리가 됐다 | 거저 이기는 유닛 때문에 `need` 가 안 맞아 계속 늘었다. 네 배까지만 늘리고 알려 준다 |

### 9. 눈으로 볼 것

예시와 나란히 놓았을 때 윤곽이 다른가. 어디서 싸우고 어디서 긁는지 읽히는가. 긁는 비콘이 가장 눈에 띄는가. 바닥이 조각나거나 휑한 곳은 없는가. 글을 소리 내어 읽어 어색하지 않은가.

## 설계 파일 형식

| 칸 | 뜻 | 빼도 |
|---|---|---|
| `concept`, `dilemmas` | 컨셉 한 문장, 고민 두 가지 이상. 맵에는 안 나온다 | 아니오 |
| `players`, `skill` | 사람 수 1~6, 난이도를 맞출 손놀림(`서툶` `보통` `잘함`) | `skill` 만 |
| `difficulty` | `people` 과 `level` 이나 `win` | 아니오 |
| `rules` | `fight`, `keep`, `lives`, 고르면 `win`, `heal`(따라가는 유닛을 회복) | 아니오 |
| `map` | `size`(64·96·128·192·256), `tileset`, `ground`(바탕), `paint` 나 `tiles`, 고르면 `wobble` `order` `doodads` | 아니오 |
| `places.arenas[]` | `name`, `start`(내 유닛), `foes` {자리 이름: [x, y]} 1~4곳. 싸움터는 6곳까지 | 아니오 |
| `places` 나머지 | `home` `ready` `scratch` `go` `odds`, 쓰는 규칙에 따라 `trades` `shop` `yards`(사람마다 왼쪽 위) `yard_columns`, 고르면 `shows` [유닛, x, y] | 아니오 |
| `units` | `ticket` `starter`, `bonus` 가 있으면 `token`, `shop` 이 있으면 `buyer`. 서로 다르고 싸움에 안 나오는 걷는 유닛. 크리터와 일꾼은 안 된다 | 아니오 |
| `tickets` | `start`, `each`, 고르면 `pity`(꽝이 몇 번 이어지면 한 장) | 아니오 |
| `pool[]`, `blank` | 3절 | 아니오 |
| `bonus` | `kills`, `trades` [[보너스, 복권], …] 1~3개(가게가 있으면 2개까지) | 예 |
| `pay`, `shop` | `kills` `ore` `start` / `ore` `tickets` | 예 |
| `upgrades`, `locked` | `ids` `cost` `step` `max`, 고르면 `lines` {"번호": {…}} / `techs` `upgrades` | 예 |
| `prep` | 저절로 시작할 때까지 화면 시계의 숫자 | 아니오 |
| `stages[]` | `tip`, `foes` 나 `waves`, 4절의 칸, `need`, `sound` | 아니오 |
| `stats` | {유닛: `hp` `shields` `armor` `damage` `bonus` `air_damage` `air_bonus`}. 적과 내 것이 함께 바뀐다. 기본은 원래 값이다. 이름만 보고 셀지 아는 것도 재미다 | 예 |
| `sounds` | `unit` `blank` `stage` `wave` `gift` `won` `lost`. 빈 글이면 끈다 | 예 |
| `board` | 순위판: `kills` 나 `tickets`(남은 복권) | 예 |
| `headcount` | `start` `each`(사람 수마다의 목록), `foes`(적도 늘리기). 사용자가 바랄 때만 | 예 |
| `minutes` | 깨는 데 걸리는 분 [낮은, 높은]. 적으면 그 안인지 본다 | 예 |
| `bend` | 알림이나 규칙을 끄는 까닭: `similar` `upgrades` `mix` `pool` `economy` `habits` | 예 |

`text` 의 칸. 필요한 것만 묻는다. 어디서나 `{stages}` `{players}` `{prep}` `{slots}` `{lives}` 를 쓰고, 그 규칙이 있으면 `{kills}` `{pay_kills}` `{ore}` `{pity}` `{blank_part}`
`{shop_cost}` `{shop_gain}` 도 된다. 숫자 뒤의 조사는 레시피가 소리에 맞춘다. 시간은 숫자로 적지 않는다(화면 시계는 실제 초보다 빠르다).

| 칸 | 언제 | 자리표 |
|---|---|---|
| `title` `description` `forces` `briefing` | 방 목록, 대기실, 시작 전 | |
| `intro` `first` | 시작하자마자, 첫 복권이 나올 때 | |
| `stage` `last` `goal` | 단계를 열 때와 임무 창 | `{n}` `{foes}` `{next}` |
| `won_unit` `prize` `blank` `pity` | 긁은 결과(유닛, 유닛 아닌 것, 꽝, 돌려받기) | `{name}` |
| `bonus` `trade` `pay` `buy` `short` | 보너스와 돈 | `{cost}` `{gain}` |
| `call` `fight` `wave` `half` `out` | 시작 유닛이 나올 때, 적이 나올 때, 더 올 때, 미리 적 쪽에 갔을 때, 밖에서 죽었을 때 | `wave` 에 `{foes}` |
| `reward` `moved` `life` `gone` | 단계의 상, 싸움터를 옮길 때, 목숨을 잃을 때, 탈락할 때 | `{gift}`, `{lives}` |
| `odds_head` `odds_blank` `board` `won` `lost` | 확률표, 순위판 제목, 끝날 때 | `{part}` |
| `names.*` `unit_names` | 비콘과 유닛을 눌렀을 때의 이름. `trade`, `shop` 에는 값(`{cost}`)이 있어야 한다 | `{cost}` `{gain}` |

### 쓸 수 있는 유닛

`data/units.json` 에 있는 것만 된다. 이 표는 갈래만 적는다.

| 어디에 | 유닛 |
|---|---|
| 복권과 적 | Terran Marine, Firebat, Ghost, Vulture, Goliath, Siege Tank (Tank Mode), Wraith, Battlecruiser / Zerg Zergling, Hydralisk, Ultralisk, Mutalisk, Guardian / Protoss Zealot, Dragoon, Archon, Reaver, Scout, Carrier / Jim Raynor (Marine), Jim Raynor (Vulture), Gui Montag (Firebat), Alan Schezar (Goliath), Hunter Killer (Hydralisk), Devouring One (Zergling), Torrasque (Ultralisk), Kukulza (Mutalisk), Fenix (Zealot), Fenix (Dragoon), Mojo (Scout) |
| 복권만 | Terran Medic, Zerg Lurker, Zerg Defiler, Infested Terran, Protoss High Templar, Protoss Dark Templar, Protoss Dark Archon |
| 적만 | Terran Siege Tank (Siege Mode), Zerg Broodling, Infested Kerrigan (Infested Terran) |

못 쓰는 것과 까닭: 커세어·발키리·디바우러·스커지는 땅을 못 때리고, 퀸·아비터·베슬·옵저버·수송선은 혼자 못 싸운다. 일꾼은 쓸모없는 건물 버튼이 뜬다.
숨는 유닛과 버로우하는 러커는 적으로 두면 사람이 못 볼 때가 있어 복권에만 넣는다. 자폭 테란은 순찰하다 스스로 붙는지 몰라 적으로 안 쓴다.
리버와 캐리어의 스캐럽·인터셉터는 트리거가 채워 준다.

## 진행 (뼈대)

`Player 8` 이 박자를 센다. 한 바퀴는 약 1.3초다. 사람의 트리거가 먼저, P8 이 나중에 돌아서 사람은 박자마다 한 바퀴씩 본다.

1. `OPEN`: 따라가지 않는 유닛을 치우고, 복권을 주고, 임무 창을 바꾼다. 싸움터가 바뀌면 화면과 유닛을 옮기고 그곳을 밝힌다.
2. `PREP`: 긁으며 준비한다. 적이 나올 자리 둘레 16칸에는 못 들어간다. 방장이 시작 유닛을 올리거나 시계가 0이 되면 넘어간다.
3. `FIGHT`: 묶음 번호(`call`)가 나오면 그 바퀴에 적이 나온다. 마지막 묶음까지 나오고 적이 종류마다 0이면 통과다. 버티기는 시계가 0이면 나머지를 치우고 통과, 대장은 죽으면 나머지를 치운다.
4. `NEXT`: 상을 주고 다음 단계를 연다. `RETRY`: 전멸했는데 목숨이 남으면 같은 단계를 다시 연다. `WON`, `LOST`.

- 저마다 싸우면 사람마다 자기 싸움터에 적을 만든다. 빈자리에는 안 나오고, 싸우다 나간 사람의 싸움터는 P8 이 치운다.
- 나간 사람의 유닛은 중립이 되고 단계가 열릴 때 P12 의 유닛을 지우는 동작으로 치운다. 게임이 P12 를 건너뛰어 안 지워져도 서 있을 뿐이다.
- 하이 템플러가 복권에 있으면 아콘으로 합치는 동안 유닛이 안 세어져서, 지는 판정을 18초쯤 늦춘다.
- 쓰지 않는 업그레이드·기술·생산은 모두 막는다.

## 이런 말을 들으면

아래는 모두 코드를 안 고치고 설계만으로 된다. `test_recipe.py Asked` 가 트리거까지 돌려 본다.

| 사용자의 말 | 고치는 칸 |
|---|---|
| 공중은 빼고 저글링 떼만 점점 많이 | `stages[].foes`, `bend.mix` |
| 점심시간에 할 다섯 단계짜리 | `stages`, `minutes` |
| 업그레이드도 보너스도 꽝도 없이 복권만 | `upgrades` `bonus` `pay` 를 빼고 `blank: 0` |
| 공업만 싸게 팔고 발업은 돈 주고 사게 | `upgrades.ids` `lines`, `bend.upgrades` |
| 마인은 못 쓰게 | `locked.techs` |
| 살아남은 유닛은 데려가고 목숨은 셋 | `rules.keep` `lives` |
| 미네랄로 복권을 사고, 복권에서 돈도 나오게 | `shop`, `pool[].gives` |
| 두 군데서 오게, 보스는 나중에, 이 단계는 지키고만 있게, 마지막은 버티기 | `from`, `waves[].after`, `order: hold`, `aim.hold` |
| 사람마다 따로 싸우고 마지막까지 남은 사람이 이기게 | `rules.fight: each`, `win: last` |
| 친구들이랑 가볍게 / 백 명 중 한 명만 깨게 | `difficulty.level: 쉬움 / 지옥` |
| 우주 기지로 네모나게, 방을 옮겨 다니게 | `map.tiles`, `places.arenas`, `stages[].arena` |
| 마린 공격력을 두 배로, 대박이 나오면 팡파르 | `stats`, `pool[].say` `sound` |

## 선택 항목

없다. 같은 계열로 보이는 맵(`kt9qTRTb`, `BpD2Bprq`)은 이름만 확인했고 내려받아 읽지 않았다. EUD 로 더할 것도 없다.

## 더 얹을 때

위의 칸으로 안 되는 것은 트리거로 얹는다. 난이도 셈은 얹은 것을 모른다.

```bash
python3 recipe.py --design my.json out.scx --extra-triggers examples/extras/gift.txt \
    --extra-location "bell=40,20,4,3" --extra-unit "Zerg Beacon@42,21,12"
```

`examples/extras/gift.txt` 는 여섯째 단계가 열릴 때 모두에게 복권 2장을 더 준다. 트리거 글은 SCMDraft 꼴이고 레시피 트리거 뒤에 붙는다.

| 자리표 | 뜻 |
|---|---|
| `{{people}}`, `{{system}}` | 사람 모두, 진행을 맡은 컴퓨터(따옴표까지 들어 있다) |
| `{{phase}}` `{{stage}}` `{{wave}}` `{{lives}}` | 죽음 수 칸(`"Player 8", "…"` 꼴). `Deaths({{phase}}, Exactly, {{OPEN}})` 처럼 쓴다 |
| `{{OPEN}}` `{{PREP}}` `{{FIGHT}}` `{{NEXT}}` `{{WON}}` `{{LOST}}` | 박자 값 |
| `{{ticket}}` `{{token}}` `{{starter}}` `{{buyer}}` `{{last_stage}}` | 유닛 이름, 마지막 단계 번호. 복권을 만들 때는 `Create Unit with Properties(…, 1)` 로 만들어야 무적이다 |
| `{{free1}}`… | 비어 있는 죽음 수 칸의 유닛 이름. **P9~P12 의 죽음 수는 게임에서 바뀌지 않아** 거기에 적으면 거절된다. 판 전체의 값은 `{{system}}` 의 칸에 둔다 |

이미 쓰는 것: 스위치 1~6, 프리셋 1번부터, 카운트다운 타이머, 순위판, 로케이션 `home` `ready` `look` `scratch` `go` `odds` `trade n` `shop` `yard n` `out n` 과 싸움터마다 `arena k` `start k`
`foe k-j` `gate k-j` `light k-i`. 단계의 적이 아닌 적(`Player 8`)을 만들면 다 안 잡아도 단계가 넘어간다.

## 확인한 것과 못 한 것

확인한 것:

- 예시 넷: 골짜기에서 단계마다 새로 뽑기(ice), 목숨 둘에 버티기와 보스(twilight), 방 셋을 옮겨 가며 유닛을 데려가는 네모난 정거장(space), 네 줄에서 저마다 싸워 마지막까지 남기(jungle).
- 저장한 맵의 트리거를 돌렸다. 혼자(1~4번 어느 자리든), 띄엄띄엄, 방장과 다른 사람이 도중에 나갈 때, 아무도 시작하지 않을 때, 전멸, 목숨이 남은 전멸, 복권만 남았을 때.
  P9~P12, 빈자리, 나간 사람에게 하는 동작은 안 먹힌다고 보고 돌렸다.
- 저장본의 바이트에서 능력치, 무기 피해, 업그레이드, 기술, 만드는 적의 수를 설계와 견준다. 다르면 맵을 내보내지 않는다. 부르는 소리가 모두 설치본에 있다.

못 한 것 (**스타크래프트에서 돌려 보지 못했다**):

- 싸움의 난이도, 마법과 시즈 모드의 실제 쓸모. 어림으로만 쟀다.
- 유닛을 뺏어(마인드 컨트롤) 마지막 적이 없어졌을 때 바로 통과하는지. 제자리를 지키라고 한 적(`hold`)이 명령 없이 가만히 서 있는지.
- 적이 나올 자리에 유닛이 많이 겹쳐 있을 때 80마리가 다 나오는지. 컴퓨터의 시즈 모드 탱크가 만들어진 채 그대로 쏘는지(원본에는 그렇게 되어 있다).
