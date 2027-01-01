# 차례 컨트롤 — 기본 골격

한 명씩 차례로 나가, 판마다 주어진 부대로 그 판의 할 일을 해낸다. 나머지는 지켜본다.
이 폴더에는 **차례와 판을 돌리는 장치, 재료, 최소 품질 검사**가 있다. 맵은 만들 때마다 설계 파일(JSON)로 새로 쓴다.

- **뼈대는 둘뿐이다.** ① 한 번에 한 명만 하고 모두가 본다 ② 부대는 판이 준다(모으거나 사지 않는다). 나머지는 모두 설계가 정한다.
- **재미있는 까닭**: 모두가 보는 앞에서 혼자 한다. 판마다 유닛이나 할 일이 바뀌어 "이걸 어떻게 깨지" 를 새로 풀고, 남이 하는 동안 답을 봐 둔다.
- `examples/` 는 보고 배우는 것이다. 글·자리·부대가 예시와 많이 같으면 거절한다. 사용자가 비슷하게 해 달라고 했을 때만 `bend.similar` 에 그 말을 적는다.

```bash
export SPLASH_CLI=… SC_INSTALL=…
python3 recipe.py --design 설계.json --terrain-only ground.scx   # 구도와 지형만 (몇 초)
python3 fight.py 설계.json --stage 3 --tune                      # 3판의 알맞은 유닛 수 찾기
python3 fight.py 설계.json                                       # 판마다의 난이도 표
python3 recipe.py --design 설계.json --check                     # 검사만
python3 recipe.py --design 설계.json out.scx --against 저번.json  # 검사하고 만들기. 앞서 만든 설계와도 견준다
python3 recipe.py --design 설계.json out.scx --keep-refused      # 거절돼도 지형을 볼 수 있게 out-거절됨.scx 를 남긴다
python3 test_recipe.py Rules                                     # 자체 검사. 묶음은 Turns Rules Requests Refuse Fight Map MapNew
```

| 파일 | 하는 일 |
|---|---|
| `plan.py` | 설계를 한 꼴로 편다. 안 적어서 들어간 값을 모아 알린다 |
| `engine.py` | 줄, 차례, 등장, 목표, 끝맺음 트리거 |
| `layout.py` | 로케이션, 지형(붓과 네모), 장식, 시야 |
| `quality.py` | 거절과 알림 |
| `fight.py` / `turns.py` | 판마다의 전투 어림 / 트리거 글을 그대로 읽어 끝까지 돌려 보는 모의 |
| `units.json` | 부대에 넣을 수 있는 유닛의 사실, 막은 유닛과 까닭 |
| `recipe.py` | 받아서 재고 조립한다 |

**거절과 알림은 다르다.** 거절은 못 노는 것(끝이 안 남, 막힘, 고른 난이도와 다름, 안 읽히는 글, 엔진이 못 하는 것)뿐이다.
`알림:` 은 취향이나 안 적어서 들어간 값이다. 읽고 그대로 둘지 정한다.

## 배운 맵

scmscx id `RkDVhy3z` 의 트리거 87개와 배치를 읽었다. **출발점이지 지킬 규칙이 아니다.** 사용자의 말이나 컨셉에 따라 바꾼다.

| 항목 | 배운 맵 | 바꾸는 칸 |
|---|---|---|
| 편 | 사람 1~6명이 한편, 컴퓨터 하나가 적 | `rules.win` 이 `most` 면 서로 겨룬다 |
| 차례 | 시민을 비콘에 먼저 올린 차례. 한 판 하면 맨 뒤로 | `rules.order` `wins` `tries` |
| 부대 | 판마다 다른 부대, 능력치는 기본값, 업그레이드 없음 | `stages[].mine` `stats` `levels` |
| 적 | 한곳에서 한꺼번에 나와 하던 사람을 쫓는다 | `stages[].foes` 의 `at` `after` `how` |
| 깨는 법 | 다 잡기 | `stages[].goal` `keep` |
| 못 깨면 | **모두 진다**(아래) | `rules.chances` `lives` `on_fail` |
| 끝 | 50판을 다 깨면 모두 승리 | `stages` `rules.win` |
| 싸우는 곳 | 벽 없는 네모 하나 | `arena` 나 `arenas` |
| 시간 | 제한 없음, 준비 시간 없음 | `seconds.fight` `ready` |

배운 맵에는 "실패했습니다" 라고 알리고 실패 수를 세는 트리거가 있어 다음 사람으로 넘어가는 맵처럼 보인다. 그러나 `Kill Unit` 으로 죽인 적은 그 바퀴에는
아직 수에 잡혀(OpenBW `kill_unit`) "적이 남았고 우리 편이 없으면 모두 패배" 가 같은 바퀴에 맞는다. 게임에서 확인한 것은 아니다.

## 새 맵을 설계하는 순서

### 1. 컨셉과 고민 (`concept` `choices`)

어떤 상황에서 무엇을 시키는지 한 문장, 계속 하게 될 고민 두세 가지. 차례를 기다리는 사람에게도 볼 까닭이 있어야 한다.
방향의 예(섞거나 새로 짠다): 적은 수로 많은 적을 잡는 솜씨 시험 / 큰 부대 굴리기 / 방마다 다른 임무 / 유닛 하나로 끝까지 / 친구끼리 점수 내기 / 웃긴 압승 판과 죽음의 판을 번갈아.

### 2. 규칙과 난이도 (`rules` `difficulty`)

| 칸 | 고를 수 있는 것 | 어떤 맛인가 |
|---|---|---|
| `order` | `beacon` 먼저 올라간 차례, `seat` 자리 번호, `random` 섞기 | 비콘은 시작이 경주가 된다. 나머지는 대기실이 필요 없다 |
| `wins` | 몇 번 이기면 넘기나. 0 은 질 때까지 | 크면 잘하는 사람이 오래 하고 남은 사람은 오래 기다린다 |
| `tries` | 한 사람이 같은 판을 몇 번 해 보고 넘기나. 0 은 깰 때까지 | 2 이상이면 스스로 고쳐 볼 틈이 있다 |
| `chances` / `lives` | 모두가 함께 쓰는 기회 / 저마다의 목숨. 하나만 | 함께 쓰면 내 실패가 모두의 손해다. 저마다면 못하는 사람이 먼저 구경꾼이 된다 |
| `on_fail` | `again` 같은 판을 다시, `skip` 다음 판으로 | `again` 은 이어받기, `skip` 은 막히지 않고 흐른다 |
| `bonus` | 몇 판을 잇달아 깨면 기회 하나를 돌려주나 | 앞사람이 잘한 것이 뒷사람에게 남는다 |
| `win` | `together` 끝까지 가면 모두, `most` 가장 많이 깬 사람 | `most` 는 `skip` 과 어울린다. 같으면 함께 이긴다 |

`difficulty` 는 `쉬움` `보통` `어려움` `아주 어려움` 이나 `[첫 판, 마지막 판]` 이다. 숫자는 **필요한 손놀림**(절반을 깨는 데 드는 솜씨)이다. 0 은 어택땅만,
1 은 반 초마다 모든 유닛에 빈틈없이 손이 가는 것. 레시피는 고른 난이도에 맞는지만 본다. 처음 만든 맵이 "쉬운 건 너무 쉽고 어려운 건 너무 어렵다" 는
말을 들어서, 판마다 이 값을 재고 첫 판에서 마지막 판까지 고르게 오르게 한다. 일부러 벗어나는 판은 `role` 로 적는다.

사람 수에 따라 바뀌는 것은 없다. 부대도 적도 기회도 몇 명이 하든 같다.

### 3. 구도 (`people` `map` `arena` `lobby` `line`)

싸우는 곳이 가장 크고, 줄 서는 칸이 함께 보이면 된다. 경기장 하나를 모든 판이 쓰거나(`arena`), 여럿을 두고 판마다 고른다(`arenas`, `stages[].arena`).
구도가 싸움을 바꾼다: 마주 보기(거리), 가운데 서서 사방 막기(어디부터 끊나), 긴 복도(뚫고 가기), 기둥이 있는 방(끼고 돌기), 방 여럿(할 일이 바뀐다).

정할 때 볼 것:
- 두 자리 사이가 멀면 준비할 틈이 길고 기다림도 길다. 느린 적은 10칸을 걷는 데 3초쯤 걸린다. 10칸보다 가까우면 거절한다.
- 경기장 네모 밖 2칸은 비운다. 나는 유닛이 더 나가면 죽는다. 차례 칸은 `pad_size` 보다 가로 5칸, 세로 2.5칸 넓은 자리를 차지한다.
- 부대가 나오는 자리는 그 부대가 다 설 만큼 비운다(가장 큰 부대의 몸 넓이로 잰다).
- 대기실은 비콘을 가운데 두고 사람을 같은 거리에 세운다.

처음에는 첫 판의 경기장, 차례 칸, 비콘만 밝다. 다른 경기장은 처음 쓸 때 밝아지고, 나머지 땅은 검게 남는다.

### 4. 땅 (`map.tileset` `terrain` `look` `decor`)

**까는 법을 먼저 고른다.** `terrain.rect` 에 적은 지형만 타일을 네모로 바로 깐다. `true` 면 모두, 안 적으면 모두 에디터 붓(isom)이다. 섞어도 된다.

| | 붓 (isom) | 네모 (rect) |
|---|---|---|
| 모양 | 절벽과 물가가 저절로 이어지고 비스듬하다. 둘레로 2~5칸 번진다 | 그린 모양 그대로. 번지지 않는다. 둥근 모양은 계단이 진다 |
| 어울리는 곳 | 섬, 숲, 협곡 | 기지, 방, 복도, 바닥 무늬 |
| 벽 | 못 걷는 지형 | `void`(검은 칸), `building`(건물 벽. 타일셋 0, 4~7), 못 걷는 지형 |
| 차례 칸 | y 는 정수, x 는 y 가 짝수면 4의 배수, 홀수면 4의 배수 + 2 로 당겨진다 | 적은 자리 그대로 |

지형마다의 성질(타일셋 4, 5, 7 과 네모로 깐 1 은 맵까지 만들어 봤다. 나머지는 `tournament-control` 에서 걷기만 쟀다):

| 타일셋 | 못 걷는 바탕 | 바닥 | 무늬(걸을 수 있음) | 장애물(붓으로) | 붓 `pad_size` |
|---|---|---|---|---|---|
| 0 Badlands | Water | Dirt | Mud, Asphalt, Grass | High Dirt, Structure, Water | [4, 2] |
| 1 Space | Space | Platform | Plating, Dark Platform, Solar Array, Rusty Pit | High Platform, Low Platform, Space | [4, 2] |
| 2 Installation | Bottomless Pit | Substructure | Substructure Plating, Substructure Panels | Floor, Plating, Bottomless Pit | [1, 1] |
| 3 Ashworld | Magma | Dirt | Shale, Broken Rock, Lava | High Dirt, Magma | [1, 1] |
| 4 Jungle | Water | Dirt | Mud, Jungle, Rocky Ground, Ruins | High Dirt, Temple, Water | [4, 2] |
| 5 Desert | Tar | Dirt | Dried Mud, Sand Dunes, Rocky Ground, Crags | High Dirt, Compound, Tar | [4, 2] |
| 6 Ice | Water | Ice | Snow, Moguls | High Snow, Water | [1, 1], 칸 사이 12칸 |
| 7 Twilight | Water | Dirt | Mud, Crushed Rock, Flagstones | High Dirt, Sunken Ground, Basilica, Water | [4, 2] |

- 모양: `oval` `round`(모서리만 둥근 네모) `octagon` `hourglass`(가운데가 좁음) `leaf`(가운데가 넓음) `cross`(귀퉁이 없음) `box`.
- 네모로 깔 때는 높이가 같은 바닥끼리 쓴다. 낮은 데서 높은 데를 쏘면 절반쯤 빗나간다. Space 의 `High`, Desert 의 `High Dirt` 는 높다.
- **부술 건물을 세울 자리는 지을 수 있는 바닥이어야 한다.** Dirt, Mud, Platform, Plating 은 된다. Solar Array, Rusty Pit, Rocky Ground, Crags, Ruins, Installation 의 바닥은 안 된다. 검사가 거절한다.
- 장애물이 많으면 적이 걸려 늦게 온다. 전투 어림은 장애물을 모른다.
- 빈 곳에는 `terrain.shapes` 로 섬을 그리고 `decor` 로 꾸민다. 먼저 적은 것이 아래다. 장식은 한 지형만 깔린 곳에 놓인다.

`--terrain-only` 로 깔고 **렌더를 눈으로 본다**: 싸우는 곳이 가장 눈에 띄나 / 줄이 줄로 보이나 / 앞서 만든 맵과 윤곽이 다른가 / 빈 구석이 크지 않나.

### 5. 판 (`stages`)

```json
{"title": "창고 부수기", "tip": "창고만 부수면 됩니다.", "arena": "발전실", "mine": {"Protoss Dragoon": 4},
 "foes": [{"units": {"Terran Supply Depot": 1}, "at": "안쪽"},
          {"units": {"Zerg Hydralisk": 6}, "at": ["왼문", "오른문"], "how": "hold"},
          {"units": {"Protoss Zealot": 3}, "at": "안쪽", "after": {"left": 4}}],
 "goal": {"kind": "target", "unit": "Terran Supply Depot"}}
```

- `foes` 는 `{유닛: 수}` 로 짧게 적으면 첫 자리에서 한꺼번에 나와 쫓아온다. 무리 목록으로 적으면 자리(`at`, 여럿이면 자리마다 그 수만큼), 때(`after`:
  싸움이 시작되고 시계 숫자로 `seconds` 뒤, 또는 건물 빼고 `left` 마리 남았을 때), 움직임(`how`: `attack` 쫓아오기, `hold` 자리 지키기)을 정한다. 무리는 적은 차례로만 온다.
- `goal`: `kill` 다 잡기(안 적으면), `target` 정한 유닛이나 건물만 없애기, `survive` 시계 숫자 `seconds` 동안 하나라도 살아남기, `reach` 경기장의 `goal` 자리에 `need` 마리
  닿기(`unit` 으로 정할 수 있다). `keep` 에 유닛을 적으면 그 유닛이 다 죽는 순간 못 깬 것이다. 호위는 `reach` + `keep`.
- `role`: `보통`, `쉬는 판`(마음껏 쉬워도 된다), `고비`(훨씬 어려워도 된다). 일부러 튀는 판에만 적는다.
- `stats` 와 `levels` 는 **맵 전체에 하나**다. 보스를 만들려면 다른 판에 안 나오는 유닛에 체력을 준다. 피해는 무기에 적히므로 같은 무기를 쓰는 유닛까지 바뀐다.

**무엇을 보고 짝을 정하나.** 유닛 짝을 외워 쓰지 말고, 이 판이 무엇을 시키는지부터 정한다.

| 시키는 것 | 이런 차이가 있어야 한다 |
|---|---|
| 물러나며 쏘기 | 내가 더 멀리 쏘고, 적보다 느리지 않다. 적은 붙어야 때린다 |
| 뭉치기와 펼치기 | 넓게 터지는 공격이 있거나, 적이 한꺼번에 둘러쌀 수 있다 |
| 점사와 빼기 | 양쪽 사거리가 비슷하고 몇 대로 죽는다. 수가 6~12기면 손이 가장 잘 먹힌다 |
| 마법 아끼기 | 마나가 한두 번뿐이고, 못 쓰면 진다. 적이 뭉치는 때가 있다 |
| 차례 정하기 | 두 곳 이상에서 오거나 뒤에 더 온다. 먼저 끊을 것을 고르게 된다 |
| 안 싸우기 | 버티기, 닿기, 정한 것만 부수기. 다 잡으려 들면 오히려 진다 |

피해는 (피해 - 방어력) x 형태와 크기의 배율이다. 폭발형은 작은 유닛에 절반, 진동형은 큰 유닛에 4분의 1. 실드에는 배율이 없다.
한두 기 차이로 0% 와 100% 가 갈리는 짝이 많다. 수는 `--tune` 으로 잰다. 손놀림을 바꿔도 깨는 비율이 그대로인 짝(붙으면 끝인 유닛끼리, 자폭 유닛)은 운이나 수로만
갈리니 `쉬는 판` 에 어울린다.

흐름은 컨셉에서 뽑는다. 예: 익히고 비트는 것을 되풀이 / 큰 판 다음 작은 판 / 할 일이 매번 바뀜 / 같은 부대로 적만 바뀜(`bend.repeat`). 앞 두 판은 첫 사람이 바로
지지 않게 둔다.

쓸 수 있는 유닛(설계에는 영어 이름을 적는다)은 `units.json` 의 `fighters` 에 있다: `Terran Marine` `Terran Firebat` `Terran Medic` `Terran Ghost` `Terran Vulture`
`Terran Goliath` `Terran Siege Tank (Tank Mode)` `Terran Wraith` `Terran Valkyrie` `Terran Battlecruiser` `Infested Terran` `Zerg Zergling` `Zerg Hydralisk` `Zerg Lurker`
`Zerg Ultralisk` `Zerg Mutalisk` `Zerg Devourer` `Zerg Scourge` `Zerg Defiler` `Zerg Overlord` `Protoss Zealot` `Protoss Dragoon` `Protoss High Templar` `Protoss Archon`
`Protoss Dark Templar` `Protoss Reaver` `Protoss Scout` `Protoss Corsair` `Protoss Observer`. 영웅처럼 없는 것은 설계의 `units.fighters` 에 사실을 한 줄 적으면 된다.

- 컴퓨터는 마법, 러커, 메딕을 못 쓴다. `foes` 에 넣으면 거절한다. 숨는 유닛이 있으면 반대쪽에 옵저버나 오버로드를 넣는다.
- 부술 건물은 아무 건물이나 된다. 다만 포토(파일런이 있어야 쏜다), 성큰·스포어(크립)와 레시피가 변수로 쓰는 28가지(`engine.HOST_VARS`)는 거절한다.
- 벌처의 마인은 막혀 있다. 모의가 못 재고, 깔아 두면 어려운 판이 갑자기 쉬워진다. 열려면 `units.fighters` 의 `Terran Vulture` 에 `"tech": [3]` 을 적는다.

### 6. 시간 (`seconds` `stages[].fight`)

모두 화면에 보이는 시계의 숫자다. 한 칸이 실제 0.67초쯤이다.

- `fight`: 제한 시간. 어림에서 걸린 시간의 3배보다 짧으면 거절한다. 제한은 숨어서 끄는 것을 막을 뿐이니 넉넉하게 둔다(처음에 60으로 뒀다가 너무 빡빡하다는 말을 들었다).
  빠르게 깨는 것이 재미인 판만 짧게 적는다. `null` 이면 제한이 없고, 하던 사람이 자리를 비우면 모두가 기다린다.
- `ready`: 부대가 많을수록 길게. 길면 모두가 그만큼 더 기다린다. `rest`: 결과 글을 읽을 만큼.

### 7. 글, 표시, 소리 (`theme` `marker` `sounds`)

모든 글은 여기서만 온다. 게임하는 사람 말투로, 지금 할 일만 짧게. 유닛 이름과 수를 채운 뒤 한 줄 45자까지. `briefing` 과 `colors` 는 목록이고, `objectives` 와
`messages` 에서 줄을 나누려면 `\n` 을 쓴다.
색은 `\u0002`(기본) `\u0003`(노랑: 할 일, 제목) `\u0004`(흰색: 이름, 숫자) `\u0006`(빨강: 실패, 패배) `\u0007`(초록: 성공, 승리). 한 글에 두세 가지까지, 낱말만 띄우고 `\u0002` 로
돌아온다. 임무 목표에 초록과 빨강이 없으면 거절한다. 제목·설명·브리핑에는 새로 넣지 않는다.
혼자 할 때도 나오므로 `win` `wiped` `timeout` `gone` 에는 "다음 사람" 이야기를 쓰지 않는다. 그 말은 `hand_over` 에 쓴다.

| 칸 | 언제, 누구에게 | 채워 넣는 값 |
|---|---|---|
| `title` `description` `forces.people` `forces.computer` | 방 목록과 대기실 | 공통 |
| `objectives` `briefing` `board` | 임무 목표, 시작 전, 순위표(깬 판 수) | 공통 |
| `colors` | 다른 사람을 부를 때. P1부터 빨강 파랑 청록 보라 주황 갈색 | |
| `marker` `beacon` `names` | 줄 서는 유닛, 비콘(대기실이 있으면), `{영어 이름: 부르는 이름}`. 하이템플러를 쓰면 `Protoss Archon` 도 | |
| `messages.welcome` `place` | 시작할 때 모두에게, 줄을 선 사람에게 | `{place}` |
| `messages.stage` `turn` `next` `go` | 판이 시작될 때 구경하는 사람, 하는 사람, 다음 사람. 적이 움직일 때 하는 사람 | `stage` `turn`: `{n}` `{title}` `{mine}` `{foe}` `{tip}` |
| `messages.win` `win_other` `wiped` `timeout` `lose_other` `hand_over` `gone` | 결과. `_other` 는 구경하던 사람, `hand_over` 는 넘길 때, `gone` 은 하던 사람이 나갔을 때 | `_other`: `{color}` |
| `messages.left` `last` | 못 깼을 때 남은 기회나 목숨, 마지막 하나 | `{left}` |
| `messages.out` `bonus` `wave` `keep_lost` | 목숨을 다 썼을 때, 기회를 돌려받을 때, 뒤 무리가 나올 때, 지킬 유닛을 잃었을 때. 그 규칙을 쓸 때만 있으면 된다 | |
| `messages.victory` `defeat` | 끝 | |

공통 값: `{total}` `{chances}` `{lives}` `{people}` `{line}` `{ready}` `{fight}`.

| 이렇게 쓰지 않는다 | 이렇게 쓴다 |
|---|---|
| 당신의 컨트롤 능력을 증명할 시간입니다 | 내 차례입니다! |
| 배정된 유닛을 운용하여 적을 섬멸하십시오 | 받은 유닛으로 적을 다 잡으세요 |
| {color}이(가) 실패했습니다 | {color} 실패 |

`marker` 는 걷고, 제자리에 서 있고, 멀리 쏘지 않는 유닛이다(시민, 저글링, 질럿, 파이어뱃 따위). 무적이다. 판에 나오는 유닛과 겹치면 안 된다. 크리터는 돌아다녀 거절한다.
소리는 스타에 원래 있는 경로만 된다: `sound\\Misc\\Transmission.wav` `TRescue.wav` `PRescue.wav` `Buzz.wav` `Button.wav` 따위.

## 설계 파일 형식

좌표와 크기는 타일이고 소수도 된다. 상자는 `[왼쪽, 위, 오른쪽, 아래]`. 모르는 칸, 빠진 칸, 두 번 적은 칸은 거절한다. "빼면" 이 빈 칸은 꼭 적는다. 빼서 들어간 규칙은 `알림:` 으로 나온다.

| 칸 | 값 | 빼면 |
|---|---|---|
| `concept` / `choices` | 글 / 글 2개 이상. 맵에는 안 들어간다 | |
| `people` | 1~6 | |
| `difficulty` | 이름이나 `[첫 판, 마지막 판]`(0~1) | 보통 |
| `rules.order` `wins` `tries` `on_fail` `win` | 위의 표 | `beacon` 1 1 `again` `together` |
| `rules.chances` `lives` `bonus` | 1~60, 하나는 있어야 한다(`skip` 이면서 `most` 면 없어도 된다) | 없음 |
| `levels.mine` / `foes` | `{speed: true, weapon: 0~, armor: 0~}` 속도·사거리, 공업, 방업 | 사람만 `speed` |
| `stats.<유닛>` | `hp` `shields` `armor` `damage` `bonus`(공업마다 오르는 값) | 원래 값 |
| `map.size` / `tileset` | 64, 96, 128, 192, 256 두 개 / 0~7 | |
| `terrain.base` `path` `pad` | 바탕 / 대기실 바닥 / 차례 칸 바닥. 지형 이름이나 `void` `building` | |
| `terrain.rect` | 네모로 깔 지형 이름 목록이나 `true` | 모두 붓 |
| `terrain.pad_size` / `order` / `under` | 차례 칸의 [너비, 높이] / 붓질 차례 / 바탕 위에 바로 못 놓는 지형 밑에 깔 것 | [1, 1] / 나온 차례 / 없음 |
| `terrain.shapes[]` `links[]` `decor` | 구경거리 땅 `{type, outline, box}` / 길 `[x1, y1, x2, y2, …, 두께]` / 장식 상자들 | 없음 |
| `arena` 나 `arenas.<이름>` | `box`, `mine` `[x, y]`, `foe` `[x, y]` 나 `{이름: [x, y]}` 8개까지, `goal` `[x, y]`, `goal_size` `[너비, 높이]` | `goal_size` 는 [5, 5] |
| `….look` | `shape`, `floor`, `rim` `rim_width`(가장자리), `marks[]` `{type, at: 가운데에서 [dx, dy], size: [반너비, 반높이], shape, pair}` | `shape` 는 `oval`. `pair` 가 `true` 면 두 자리를 가르는 줄 건너편에 하나 더 |
| `lobby` | `box` `beacon` `spots`(사람 수만큼) `shape` `floor` `marks` `beacon_unit`(`Terran Beacon` `Zerg Beacon` `Protoss Beacon`) | `order` 가 `beacon` 일 때만 쓴다 |
| `line` / `marker` | 차례 칸 `[x, y]` 를 사람 수만큼, 첫째가 하는 사람 / 유닛 이름 | |
| `stages[]` | 2~60개. `title` `tip` `mine` `foes` + `goal` `keep` `arena` `fight` `role` | 위 5절 |
| `seconds` | `line`(5~120, 대기실이 있을 때) `ready`(2~60) `fight`(8~900 이나 `null`) `rest`(2~60) `ending`(3~30) | |
| `sounds` | `stage` `win` `lose` `victory` `defeat` | 소리 없음 |
| `theme` | 7절 | |
| `bend.*` | `similar` `repeat` `field` `length` `wait` `steps` `floor` 에 **사용자가 한 말**을 적는다. 그 알림이 멎고, `similar` 는 닮은 설계도 받는다. 스스로 적지 않는다 | |
| `units.fighters.<유닛>` | 모의와 검사가 볼 사실: `tech` `upgrade` `speed` `foe_speed` `reach` `body` `energy` `support` `stealth` `detector` `flyer` `cpu` `once` `hangar` `becomes`. 뜻은 `units.json` 맨 위 | `units.json` 그대로 |

## 거절과 알림

| 거절하는 것 | 기준 | 까닭 |
|---|---|---|
| 이기고 지는 것 | 질 길이 있고, 어느 판에서도 끝없이 막히지 않는다 | |
| 고른 난이도 | `보통` 은 바라는 손놀림 ±0.2, `쉬는 판` 은 그보다 쉽게, `고비` 는 그보다 어렵게 | 한 판만 튀면 맥이 빠지거나 거기서 끝난다 |
| 못 깨는 판 | 빈틈없는 손으로 보통 30%, 고비 12% 도 안 되는 것 | |
| 끝까지 | 이 맵을 할 사람(난이도마다의 손놀림)이 10% 도 못 가는 것 | |
| 제한 시간 | 어림에서 걸린 시간의 3배보다 짧은 것 | 사람은 모의보다 느리고 조심스럽다 |
| 차례 | 1명부터 최대 인원, 아무 자리, 도중에 나감, 줄 안 섬, 다 실패에서 안 끝나는 것 | 트리거 글을 그대로 돌린다 |
| 땅 | 자리로 못 걸어감, 다른 곳과 이어짐, 부대가 다 못 섬, 건물을 못 짓는 바닥 | |
| 예시와 같은 것 | 글 20%, 자리 30%, 부대 20%, 유닛 짝 40% 넘게 | 베낀 설계 막기 |

알려 주기만 하는 것: 같은 짝의 되풀이, 넓거나 먼 경기장, 판 수와 길이, 오래 기다림, 잇단 판의 난이도 차, 넓은데 한 가지인 바닥, 너무 쉽게 끝까지 가는 규칙.

전투 어림(`fight.py`)은 장애물과 탐지를 모르고 마법은 거칠다. 몸은 겹치지 못하고, 메딕은 손을 안 써도 치료한다. 닿기 판에서는 손이 가는 유닛이 멈추지 않고 달리고, 모시는 유닛은
부대 뒤에 숨는다고 친다. 숫자는 판끼리 견주는 데 쓴다. 손놀림 0.6 이 실제로 어느 만큼 하는 사람인지는 모른다.

## 이렇게 말하면

모두 코드를 안 고치고 설계만으로 된다. `test_recipe.py` 의 `Requests` 가 이 열 가지를 끝까지 돌려 본다.

| 말 | 바꾸는 칸 |
|---|---|
| 마지막 판은 양쪽에서 나눠 나오게, 체력 3000 보스로 | `arena.foe` 를 이름으로 둘, `foes` 를 무리로, `stats.<보스>.hp` |
| 중간에 1분 버티기, 저 건물만 부수면 깨는 판도 | `goal: survive` / `goal: target` |
| 다섯 판짜리로 짧게, 1번 자리부터 바로 | `stages` 5개, `rules.order: seat`, `lobby` 빼기 |
| 이기면 계속 하고 지면 넘기게, 세 판 연속이면 기회 하나 | `rules.wins: 0`, `rules.bonus: 3` |
| 사람마다 목숨 3개, 아주 어렵게 | `rules.lives: 3`, `difficulty` |
| 처음부터 끝까지 벌처만, 적만 바뀌게 | `stages[].mine`, `bend.repeat` |
| 우주 기지로 네모나게 | `map.tileset: 1`, `terrain.rect: true`, `base: void`, `shape: box` |
| 시간 제한 없애 줘, 중간에 다 쓸어버리는 보너스 판 | `seconds.fight: null`, `role: 쉬는 판` |
| 협동 말고 누가 많이 깨나, 30초 안에 깨는 판도 | `rules.on_fail: skip` + `win: most`, 그 판의 `fight` |
| 적도 발업 저글링, 우리는 3/3업, 줄은 질럿이 | `levels`, `marker` |

## 비슷한 레시피와 무엇이 다른가

| | 이 레시피 | [tournament-control](../tournament-control/NOTES.md) | [vulture-control](../vulture-control/NOTES.md) |
|---|---|---|---|
| 싸우는 사람 | 한 번에 **한 명** | 경기마다 둘씩 한꺼번에 | 모두 한꺼번에 |
| 상대 | 컴퓨터. 협동이거나 점수 내기 | 다른 사람 | 컴퓨터 |
| 부대 | 판이 준다 | 대회가 준다 | 내 유닛 한두 기를 끝까지 |
| 세지는 것 | 없다 | 없다 | 상점과 강화 |

## 더 얹을 때

`--extra 파일.json` 은 `{"locations": [{"name", "box"}], "units": [{"unit", "x", "y", "owner"}]}`(타일), `--extra-triggers 파일` 은 SCMDraft 글 꼴이고 골격의 트리거 뒤에 붙는다.

- **쓰는 것**: 사람 칸의 죽음 수 넷(`engine.MINE_VARS`), P7 의 죽음 수 28가지(`engine.HOST_VARS`), Countdown Timer, 사용자 점수(Custom), `random` 일 때 스위치 1~3.
- **비어 있는 것**: 스위치 4~256, `HOST_VARS` 와 `MINE_VARS` 에 없는 건물의 죽음 수, 미네랄과 가스.
- **때를 알아내는 조건**: 단계는 `engine.var("st", engine.WON)` 처럼 얻는다. `DEAL`(부대가 나옴) `WON` `LOST` `GONE` 은 한 바퀴만 참이라 그대로 걸면 한 번 돈다. 몇 번째 판인지는 `stage`,
  남은 기회는 `left`, 지금 하는 사람은 `pos` 가 1인 사람이다. P7 에 달면 그 판의 번호가 아직 안 바뀐 때 돈다.
- **건드리면 깨지는 것**: Countdown Timer, 위 죽음 수, `Wait`, 경기장 안에 사람이나 P7 의 유닛 놓기(판이 끝날 때 지워진다).
- 빈자리, 나간 사람, P9~P12 칸의 `Set Deaths` 는 게임이 무시한다. 판 전체의 값은 P7 에 둔다.

예. 3판을 깨면 기회를 하나 돌려준다. 테스트에 있다.

```
Trigger("Player 7"){
Conditions:
	Deaths("Player 7", "Terran Comsat Station", Exactly, 7);
	Deaths("Player 7", "Terran Nuclear Silo", Exactly, 3);

Actions:
	Set Deaths("Player 7", "Terran Control Tower", Add, 1);
	Preserve Trigger();
}
```

## 일부러 이렇게 둔 것

- 하이퍼 트리거와 `Wait` 를 안 쓴다. 트리거는 1.3초쯤마다 돈다. 한 번에 한 명만 싸우고 시계가 하나라 이것으로 충분하다.
- 차례는 줄 번호와 칸의 표시로 돈다. 사람마다 바퀴마다 P7 에 있는 자기 칸에 표시를 남기고, 표시가 3바퀴(4초쯤) 끊기면 빈 칸으로 본다. 싸우는 동안에는 맨 앞 칸을 채우지
  않아, 표시가 끊기면 하던 사람이 나간 것이다. 그 판은 기회를 안 깎고 다음 사람이 처음부터 한다.
- 나간 사람의 유닛은 중립(P12)이 된다. `Remove Unit("Player 12", …)` 로 지우는 곳이 둘 있다(남은 유닛, 비콘). OpenBW 는 이것을 무시한다. 안 지워져도 차례와 승패는 그대로 돈다.
- 막은 기술: 레이스·고스트 클로킹, 다크아콘 합체, 메딕의 리스토어와 플레어, 커세어의 웹, 벌처의 마인. 쓰려면 설계의 `units` 에서 `tech` 를 늘린다.
- 이름을 지은 유닛은 비콘까지 "기본값 사용" 을 끄고 능력치와 피해를 함께 적는다.
- 자리를 비운 사람은 거르지 않는다. 시간이 다 되면 못 깬 것이다.
- 선택 항목(`options`)과 `eud_` 항목은 없다.

## 확인한 것과 못 한 것

전투는 어림, 차례는 트리거 글을 돌린 모의다.

| | `river-court` | `frost-relay` | `station-rooms` | `four-sides` |
|---|---|---|---|---|
| 사람, 땅 | 6, 정글 붓 | 4, 황혼 붓 | 4, 우주 네모, 방 셋 | 5, 사막 붓, 사방 |
| 규칙 | 비콘, 기회 4 | 비콘, 기회 3 | 섞기, 이기면 두 판, 목숨 2 | 자리 차례, 못 깨도 넘어감, 많이 깬 사람 승리 |
| 판 | 14, 다 잡기 | 13, 다 잡기 | 10, 부수기·버티기·호위·보스 | 15, 네 방향과 뒤 무리, 고비 둘 |
| 필요한 손놀림 | 0.23 → 0.48 | 0.20 → 0.52 | 0.26 → 0.60 | 0.20 → 0.58 |
| 끝까지 / 꽉 찼을 때 기다림 | 8분 / 159초 | 8분 / 106초 | 7분 / 90초쯤 | 11분 / 183초 |

`units.json` 의 유닛을 모두 넣고 능력치와 업그레이드를 바꾼 맵, 붓과 네모와 건물 벽을 섞은 맵도 만들어 보았다.

**아직 못 한 것** (게임에서 열어 보지 않았다)
- 부술 건물이 트리거로 정말 서는지(못 서면 그 판이 바로 깨진다), 자리를 지키는 적이 가까이 갈 때까지 가만히 있는지, 뒤 무리가 때맞춰 오는지.
- 두 번째 경기장이 처음 쓸 때 밝아지는지, 보스의 체력과 피해가 적은 대로인지.
- 하던 사람이 나갔을 때 4초쯤 뒤 넘어가는지, 그 사람의 부대와 시민이 지워지는지.
- 실제 난이도가 어림과 얼마나 다른지. 락다운, 리버, 스톰, 호위 판이 가장 의심스럽다.
