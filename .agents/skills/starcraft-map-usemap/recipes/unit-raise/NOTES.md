# 키우기 (`unit-raise`)

**컨셉**: 유닛을 받아 늘리고 키워서, 이어진 땅의 적 건물을 부수며 끝까지 가는 협동 맵이다. 마린 키우기, 골라 키우기, 뽑아 키우기가 모두 여기서 나온다.
셋은 다른 놀이가 아니라 **시작 유닛을 어떻게 받느냐, 유닛을 어떻게 늘리느냐, 적이 어떻게 나오느냐**를 다르게 고른 것이다.

**플레이어가 계속 하는 고민**: 돈을 머릿수에 쓸까 힘에 쓸까 / 한 무리만 더 잡을까 돌아갈까 / 어디부터 칠까. 여기에 고른 조각이 고민을 더한다(합칠까, 살려 두고 벌까, 함정을 건드릴까).

이 폴더는 완성된 맵이 아니라 **골격**이다. 맵의 내용은 모두 설계 파일(JSON)에 있고, 맵마다 새로 짠다.

```bash
export SPLASH_CLI=<splash-cli> SC_INSTALL=<StarCraft 폴더>
```

```bash
python3 recipe.py --design 설계.json --land look.scx
```

```bash
python3 recipe.py --design 설계.json --check
```

```bash
python3 recipe.py --design 설계.json 새맵.scx
```

`--land` 는 땅만 그려 보는 것(10초), `--check` 는 끝까지 재는 것(1분 안팎)이다. 수치를 맞출 때는 `python3 war.py --design 설계.json --log` 로 어디서 몇 분 걸리는지 본다.

| 파일 | 하는 일 |
|---|---|
| `design.py` | 설계의 칸 표 하나. 형식 검사, 기본값, `--form`, 아래 표가 모두 여기서 나온다 |
| `plan.py` | 설계를 맵에 들어갈 것으로: 유닛 값, 필요한 건물, 이름, 로케이션 |
| `land.py` | 땅을 그리고 재고, 적과 건물의 자리를 저절로 정한다 |
| `triggers.py` | 조각마다 함수 하나. 설계에 적힌 조각만 부른다 |
| `rules.py` / `war.py` | 못 노는 설계를 거절한다 / 끝까지 굴려 보는 모의 |
| `bw.py` | 어느 건물이 무엇을 만들고 요구하는가 |

## 조각 고르기

위에서 아래로 정한다. 줄마다 하나를 고르거나 섞는다. **다 넣지 않는다.** 고민 두세 개가 또렷한 맵이 낫다.

| 정할 것 | 고를 수 있는 것 | 언제 어울리나 |
|---|---|---|
| 시작 `start.how` | `given` 정해 준다 | 한 유닛에 정이 드는 맵. "마린 키우기" |
| | `pick` 골라서 | 하는 사람마다 역할이 갈리는 맵 |
| | `draw` 뽑기권으로 | 판마다 달라지는 맵. 운을 즐기는 사람들 |
| 늘리기 `recruit` | `train` 건물에서 뽑는다. 몇 종류든 | 계획을 세우는 맛. 인구(`supply`)가 고민을 만든다 |
| | `draw` 뽑기권이나 돈으로 랜덤 | 다음 것이 궁금한 맛 |
| | `merge` 합친다. 정한 유닛끼리(`of`)나 같은 별 아무나(`stars`). `none` 을 넣으면 꽝이 있다 | 머릿수를 포기할지 고민하는 맛 |
| 영웅 `heroes` | `ore` 돈으로, `goal` 건물을 다 부수면 공짜로. 합쳐서는 `recruit.merge`, 뽑아서는 `draw.pool` 에 적는다 | 영웅에서 더 센 영웅으로도 이어진다. `hero_limit` 1 이면 누구를 영웅으로 할지 고민한다 |
| 적이 나오는 법 | `spawn.how: march` 본진으로 쳐들어온다 | 본진 옆에서 버티며 번다. 0원 시작에 맞는다 |
| | `spawn.how: inside` 우리가 방에 있을 때만 나온다 | "살려 두고 벌까, 부술까" 가 생긴다. 이것만 쓰면 첫 방을 본진 가까이 둔다 |
| | `rooms.laid` 처음부터 깔려 있다 | 한 무리씩 끊어 먹는 맛. 빈 땅이 줄어든다 |
| | `sites.burst` 부수면 쏟아진다, `traps` 매복, `raids` 정한 때 습격 | 긴장이 튀는 자리 |
| 길 `rooms` | 그냥 이으면 트여 있다. `lock` 부숴야 열린다. 같은 방에서 여럿이 `from` 이면 갈래 | 갈래는 어느 쪽부터 갈지 고민을 만든다. 두 쪽의 적이 달라야 한다 |
| 끝 `end.win` | `boss`, `sites` 정한 건물들, `wipe` 하나도 안 남기기 | |
| 회복 `heal` | `home` 본진에서 공짜, `healer` 뽑으면 부대 전체, `field` 밖에 선 사람이 점수를 받고 | 길이 멀면 밖의 회복이 있어야 지루하지 않다 |
| 함정 건물 | `sites` 에 `need: 0`, `pay: cleared` | 안 부숴도 이긴다. 아주 센 적이 나오고, **다 잡아야** 아주 큰돈을 준다. 실수로도 깨진다. 들어서면 알려 준다 |
| 능력 `units.skill` | `summon` 소환, `heal` 둘레 회복, `shield`, `energy` | 뽑은 유닛마다 이야기가 생긴다 |
| 선택 항목 `options` | `levels` 난이도 고르기, `gift` 돈 보내기, `crowd` 사람 수 환전 | `crowd` 와 `scale` 은 사람 수 보정이라 사용자가 분명히 바랄 때만 |

**"마린 키우기" 라고만 하면** 이렇게 한다(이 장르의 뿌리인 Marine Special Forces: SE 의 구조. scmscx `t5Bt6rDg`, `rYqssDgt`): 마린 한 기, 0원 시작. 마린은 비싸고 체력이 많고 공격은 약하다.
시작 구역에는 고쳐 주는 사람과 환전해 주는 사람만 서 있고 비콘은 없다. 뽑고 업글하는 건물은 벽 너머에 있다. 흩어진 목표를 다 부수면 마지막 방이 열리고 영웅을 공짜로 받는다.
후반에는 영웅이라야 버틴다. 땅은 한 덩어리로 트였고 언덕까지 올라가 싸운다. 사용자가 다르게 말하면 그 칸만 바꾼다.

## 새 맵을 설계하는 순서

1. **상황 한 문장과 고민**(`concept`, `dilemmas`). 누가 왜 밀고 들어가나.
2. **조각**을 위 표에서 고른다.
3. **땅**(`land`, `rooms`). 종이에 본진에서 끝까지 한 줄을 긋고 가지를 친다.
   - `isom`: 절벽과 언덕. 방은 `points` 로 적고 변을 **가로 두 칸에 세로 한 칸씩** 비스듬히 꺾는다. 언덕 방은 `high: 1` 과 `ramp`. 램프 둘레 9칸은 비운다.
     벽이 높은 땅이면 언덕 방은 그 높은 땅 전체로 퍼진다. 생산 구역도 높은 땅이면 둘 사이에 낮은 길이 지나가야 떨어진다.
     **위아래로 난 길은 `width` 14~16**, 옆으로 난 길은 10~11. 위아래 길은 절벽 그림이 폭을 먹어 좁아진다.
     못 걷는 얼룩(Ice 의 `Ice`, `Water`)은 `blots` 에 넣지 않는다. 길을 끊는다. 못은 `paint` 로 놓는다.
   - `rect`: 우주선, 기지, 도시. `corner` 60 이면 반듯한 네모다. 짝수 칸에 맞추고 이을 방은 가로나 세로 줄을 맞춘다. `trim` 으로 가장자리에 다른 바닥을 두르고 방마다 `floor` 를 달리한다.
   - 빈 벌판이 되지 않게 방 폭은 20칸 안, 떼(`laid`)와 장식 건물(`clutter`)로 채운다. 자리는 저절로 고르게 정해진다.
   - `lock` 을 거는 방은 앞 방에서 가장 빠른 유닛이 1.6초에 가는 만큼 띄운다. 벌처가 있으면 13타일이다. 모자라면 몇 타일이 필요한지 알려 준다.
4. **건물과 적**(`sites`, `foes`). 부수는 차례대로 적는다. 모의가 그 차례로 민다. 유닛 종류마다 체력과 이름이 하나뿐이니, 센 적은 다른 유닛(영웅 유닛)을 쓴다.
5. **수치**. 정답표는 없다. 아래를 보고 정하고 `war.py` 로 맞춘다.
6. **글과 이름**. 쉬운 말로 짧게. 맵마다 새로 쓴다. 값은 서 있는 사람의 이름 뒤에 저절로 붙으니 `names` 에 적지 않는다.
7. `--land` 로 그려 눈으로 본다 → `--check` → 만들기 → `scripts/check_map.py`, `check_buttons.py`.

**수치는 무엇을 보고 정하나**
- 첫 적은 우리 유닛에게 서너 번은 맞아야 죽고, 우리는 그 적에게 수십 번은 버틴다. 튼튼하게 하려면 체력을, 비싸게 하려면 값을 올린다. 공격으로 세 보이게 하지 않는다.
- `march` 로 시작할 때 첫 건물이 보내는 적의 체력 합 ÷ 간격이 **시작 유닛의 초당 피해보다 조금 작아야** 한다(`party` 를 곱한 수로 본다). 크면 적이 쌓여 못 나간다.
- 한 유닛 값은 첫 구역에서 2~4분 벌어야 되는 만큼. 업글은 처음에 싸고 갈수록 비싸게.
- 뒤쪽 건물과 적의 방어는 그때 우리 한 방의 1/3쯤. 업글을 안 하면 안 부서지게 하는 것이 방어다.
- `inside` 만 있는 구역의 건물은 너무 쉽게 부서지지 않게 한다. 돈을 벌기 전에 부수면 다음 구역 앞에서 돈줄이 끊긴다.
- 적의 `hit` 은 무기에 적히는 값이다. 드라군과 히드라, 탱크(폭발형)는 작은 유닛에 절반, 벌처와 고스트, 파이어뱃(진동형)은 큰 것에 1/4만 들어간다.
- 난이도는 `difficulty.level` 로 고른다. 모의가 쉬움은 솜씨 0.6, 보통 0.8, 어려움 0.95, 아주 어려움 0.98 인 사람들이 깨는지, 어려운 쪽은 낮은 솜씨로는 못 깨는지 본다.

## 사용자가 이렇게 말하면

코드를 고치지 않고 설계만으로 된다. 앞의 여섯은 시험(`test_taste_is_free` 와 네 예시)이 실제로 돌려 본다.

| 말 | 고칠 칸 |
|---|---|
| "마린이랑 고스트랑 같이 뽑게" | `units` 에 더하고 `recruit.train.units` 에 적는다. 필요한 건물은 저절로 놓인다 |
| "영웅 없이" | `heroes` 를 비운다 |
| "싼 마린 떼로 쓸어버리게" | `units.*.price·hp` 를 낮추고 `supply` 를 올린다 |
| "보스 없이" | `end.win` 을 `sites` 나 `wipe` 로 |
| "우주 기지로 네모나게" | `land.style: rect`, `tileset: Space Platform`, `corner: 60` |
| "셋 중에 골라서 시작하고 뽑기로 늘리게" | `start.how: pick` 과 `recruit.draw` |
| "합치기는 꽝 없이" | `recruit.merge.rules[].give` 에서 `none` 을 뺀다 |
| "10분짜리로" | `sites` 를 3~4채, `difficulty.minutes: [7, 14]` |
| "아주 어렵게" | `difficulty.level: 아주 어려움`. 모의가 쉬우면 거절한다 |
| "문 없이 아무 데나 가게" | `rooms.lock` 을 비운다 |
| "영웅을 여러 명 데리고 다니게" | `hero_limit: 0` |
| "센 적이 지키는 보물" | `need: 0`, `pay: cleared`, 큰 `reward`, 센 `burst` |
| "두 쪽에서 쳐들어오게" | 다른 방의 `sites` 둘에 `spawn: march` |
| "한 번 죽어도 다시" | `start.revive: 1` |
| "사람 적으면 쉽게" | 기본은 안 한다. 분명히 바라면 `scale: 1` 이나 `options.crowd` |
| "지난번이랑 비슷하게" | `bend.same` 에 그 말을 적으면 닮음 검사를 푼다 |

## 설계 파일의 칸

`python3 recipe.py --form` 과 같다. "기본" 이 있는 칸은 비우면 그 값이 들어가고 만들 때 알려 준다. `_` 로 시작하는 칸은 메모다.

| 칸 | 꼴 | | 뜻 |
|---|---|---|---|
| `concept` | 글 | 꼭 | 어떤 상황인지 한 문장 |
| `dilemmas` | 목록 | 꼭 | 플레이어가 계속 하는 고민 2~4가지 |
| `players` | 정수 | 꼭 | 사람 수 1~6 |
| `party` | 정수 | 꼭 | 적의 수와 난이도를 맞춘 사람 수. 몇 명이 앉든 적은 이만큼 나온다 |
| `scale` | 정수 | 기본 0 | 1 이면 앉은 사람 수만큼 적이 는다. 사용자가 바랄 때만 켠다 |
| `size` | 자리 | 꼭 | [가로, 세로] 타일. 64·96·128·192·256 |
| `difficulty` | 표 | 꼭 | 난이도와 길이 |
| `bend` | 표 |  | 검사를 푸는 까닭(사용자가 한 말). 지금 풀 수 있는 것은 same(예시와 닮기) 하나다. 취향은 거절하지 않고 알려 주기만 한다 |
| `start` | 표 | 꼭 | 무엇으로 시작하나 |
| `recruit` | 표 | 꼭 | 유닛을 늘리는 방법. train, draw, merge 를 하나 넘게. 섞어도 된다 |
| `heroes` | 목록 |  | 영웅을 얻는 방법들. 비우면 영웅이 없다 |
| `hero_limit` | 정수 | 기본 0 | 한 사람이 가질 수 있는 영웅 수. 0 이면 제한 없음 |
| `supply` | 정수 | 기본 24 | 뽑을 수 있는 인구. 뽑기권과 합치기로 나온 유닛에는 걸리지 않는다 |
| `upgrade` | 표 | 꼭 | 공·방업 |
| `exchange` | 목록 | 꼭 | [[점수, 미네랄], …] 작은 점수부터 |
| `heal` | 표 | 꼭 | 회복 |
| `units` | 표 | 꼭 | 우리 유닛과 영웅 {이름표: 값} |
| `foes` | 표 | 꼭 | 적 {이름표: 값} |
| `land` | 표 | 꼭 | 땅 |
| `rooms` | 목록 | 꼭 | 방과 길. 첫 방은 home |
| `home` | 표 | 꼭 | 시작 구역의 자리 |
| `base` | 표 | 꼭 | 건물이 있는 구역. 시작 구역과 벽으로 떨어뜨린다 |
| `desk` | 표 |  | 난이도를 고르거나 돈을 보내는 따로 떨어진 작은 구역 |
| `sites` | 목록 | 꼭 | 부술 건물들. 모의는 적은 차례로 민다 |
| `traps` | 목록 |  | 밟으면 적이 나오는 자리 |
| `raids` | 목록 |  | 정한 때 본진에 나타나는 무리 |
| `warps` | 목록 |  | 지름길 |
| `feats` | 목록 |  | 몇 마리 잡으면 저마다 받는 것 |
| `end` | 표 | 꼭 | 끝맺음 |
| `options` | 표 |  | 선택 항목. levels, crowd, gift |
| `names` | 표 | 꼭 | 서 있는 사람과 장식 건물의 이름 |
| `texts` | 표 | 꼭 | 글 |
| `difficulty.level` | 글 | 꼭 | 쉬움, 보통, 어려움, 아주 어려움 |
| `difficulty.minutes` | 자리 | 꼭 | [짧게, 길게] 한 판의 분. 모의가 이 안인지 본다 |
| `start.how` | 글 | 꼭 | given 정해 주기, pick 골라서, draw 뽑기권으로 |
| `start.ore` | 수 | 꼭 | 시작 미네랄 |
| `start.give` | 무리 |  | given: {유닛: 수} |
| `start.picks` | 목록 |  | pick: [{"unit", "count"}] 고를 유닛 |
| `start.hall` | 표 |  | pick: 고르는 방 {"at", "r", "high"}. 견본 유닛이 한 줄로 서고, 심부름꾼을 앞에 세우면 고른 것이다 |
| `start.tickets` | 정수 | 기본 0 | draw: 뽑기권 수 |
| `start.revive` | 정수 | 기본 0 | 모두 잃고 돈도 없을 때 다시 일으켜 주는 횟수. 시작할 때처럼 다시 받거나, 고르거나, 뽑기권 한 장을 받는다 |
| `recruit.train` | 표 |  | 건물에서 뽑기 |
| `recruit.draw` | 표 |  | 뽑기권이나 돈으로 랜덤 뽑기 |
| `recruit.merge` | 표 |  | 유닛을 합치기 |
| `recruit.train.units` | 목록 | 꼭 | 건물에서 뽑는 유닛의 이름표들. 필요한 건물은 저절로 놓인다 |
| `recruit.draw.at` | 자리 | 꼭 | 뽑아 주는 사람 자리 |
| `recruit.draw.price` | 수 | 꼭 | 한 번 값. 0 이면 돈으로는 못 뽑고 뽑기권으로만 |
| `recruit.draw.pool` | 무리 | 꼭 | {유닛 이름표나 ticket, none: 몫}. none 은 꽝 |
| `recruit.merge.at` | 자리 | 꼭 | 합쳐 주는 사람 자리 |
| `recruit.merge.price` | 수 | 기본 0 | 한 번 합칠 때 드는 돈 |
| `recruit.merge.rules` | 목록 | 꼭 | [{"of": {유닛: 수} 이나 "stars": 별 과 "count": 수, "give": {유닛이나 ticket, none: 몫}}] |
| `heroes[].unit` | 글 | 꼭 | 영웅의 이름표 |
| `heroes[].by` | 글 | 꼭 | ore 돈으로, goal 건물을 다 부수면 공짜로 |
| `heroes[].from` | 글 | 꼭 | 바칠 유닛의 이름표. 영웅에서 더 센 영웅으로도 된다 |
| `heroes[].price` | 수 | 기본 0 | ore: 미네랄 |
| `heroes[].after` | 목록 |  | goal: 다 부숴야 하는 sites 의 id |
| `upgrade.first` | 수 | 꼭 | 공업 첫 단계 값 |
| `upgrade.step` | 수 | 꼭 | 단계마다 오르는 값 |
| `upgrade.max` | 정수 | 꼭 | 끝 단계 1~255 |
| `upgrade.seconds` | 수 | 기본 0 | 연구 초 |
| `upgrade.armor` | 자리 |  | [첫 단계 값, 오르는 값] 방업만 다르게 할 때 |
| `upgrade.extra` | 수 | 기본 200 | 사거리 업, 스팀팩 같은 한 번짜리 연구 값 |
| `heal.home` | 정수 | 꼭 | 1 이면 시작 구역의 고쳐 주는 사람 옆에서 바로 다 낫는다. 0 이면 안 낫는다(트리거로는 조금씩 채울 수 없다) |
| `heal.healer` | 표 |  | 건물에서 뽑으면 바로 사라지면서 어디에 있든 내 부대가 낫는 유닛 {"unit", "name", "price", "seconds"} |
| `heal.field` | 표 |  | 밖에 서서 점수를 받고 고쳐 주는 사람 {"score", "at": [[x, y], …]} |
| `heal.healer.unit` | 글 | 꼭 | 영문 유닛 이름. 뽑는 건물이 이미 있어야 한다 |
| `heal.healer.name` | 글 | 꼭 | 이름 |
| `heal.healer.price` | 수 | 꼭 | 값 |
| `heal.healer.seconds` | 수 | 꼭 | 뽑는 초 |
| `heal.field.score` | 수 | 꼭 | 한 번 받는 점수 |
| `heal.field.at` | 목록 | 꼭 | 자리들 |
| `units{}.unit` | 글 | 꼭 | 영문 유닛 이름 |
| `units{}.name` | 글 | 꼭 | 맵에 보이는 이름 |
| `units{}.hp` | 수 | 꼭 | 체력 |
| `units{}.shield` | 수 | 기본 0 | 보호막 |
| `units{}.armor` | 수 | 기본 0 | 시작 방어 |
| `units{}.hit` | 수 | 꼭 | 0단계의 한 방 피해 |
| `units{}.bonus` | 수 | 꼭 | 공업 한 단계에 느는 피해 |
| `units{}.price` | 수 |  | 건물에서 뽑는 값 |
| `units{}.seconds` | 수 | 기본 10 | 뽑는 초 |
| `units{}.stars` | 정수 | 기본 0 | 합치기의 별. 뽑혔을 때 글에도 쓴다 |
| `units{}.note` | 글 |  | 뽑혔을 때 나오는 한 줄 |
| `units{}.skill` | 표 |  | 저절로 도는 능력 {"type": summon·shield·heal·energy, "every": 초, "unit", "count", "cap"} |
| `foes{}.unit` | 글 | 꼭 | 영문 유닛 이름. 적마다 다른 유닛 |
| `foes{}.name` | 글 | 꼭 | 이름 |
| `foes{}.hp` | 수 | 꼭 | 체력 |
| `foes{}.shield` | 수 | 기본 0 | 보호막 |
| `foes{}.armor` | 수 | 꼭 | 방어 |
| `foes{}.hit` | 수 | 꼭 | 한 방 피해(무기에 적히는 값) |
| `land.tileset` | 글 | 꼭 | 타일셋 이름 |
| `land.style` | 글 | 꼭 | isom 절벽과 언덕, rect 반듯한 방 |
| `land.wall` | 글 | 꼭 | 벽이 되는 지형. rect 는 못 걷는 지형이나 "없음" |
| `land.floor` | 글 | 꼭 | 길과 방의 바닥 |
| `land.seed` | 정수 | 기본 1 | 물결과 얼룩을 바꾸는 번호 |
| `land.doodads` | 정수 | 기본 60 | 바위와 풀 수 |
| `land.blots` | 목록 |  | [[지형, 드문 정도 -1~1, 벼랑에서 떨어진 칸, 언덕이면 1], …] 바닥 얼룩 |
| `land.paint` | 목록 |  | [[지형, 모양], …] 정한 자리에 칠한다 |
| `land.trim` | 글 |  | rect: 방 가장자리에 두 칸 두르는 바닥 |
| `land.reveal` | 목록 |  | 처음부터 보이게 할 자리들. 시작 구역은 늘 보인다 |
| `rooms[].id` | 글 | 꼭 | 방 이름 |
| `rooms[].at` | 자리 |  | 가운데. r 과 함께 |
| `rooms[].r` | 자리 |  | [가로, 세로] 반지름 |
| `rooms[].corner` | 수 | 기본 2.6 | 모서리. 2 는 타원, 클수록 네모 |
| `rooms[].points` | 목록 |  | at·r 대신 꼭짓점 |
| `rooms[].from` | 글 |  | 이을 앞 방. 갈래는 같은 방을 여럿이 적는다 |
| `rooms[].via` | 목록 |  | 길이 지나갈 자리 |
| `rooms[].width` | 수 | 기본 8 | 길 폭 |
| `rooms[].high` | 정수 | 기본 0 | 1 이면 언덕 위. 벽이 되는 높은 땅을 그대로 쓴다 |
| `rooms[].ramp` | 표 |  | 언덕과 앞 방을 잇는 램프 {"at", "down": left·right} |
| `rooms[].floor` | 글 |  | 방 바닥 지형 |
| `rooms[].lock` | 목록 |  | 이 건물들을 다 부숴야 들어간다 |
| `rooms[].laid` | 목록 |  | 처음부터 깔려 있는 떼 [{"foes": 무리, "groups": 몇 무리}]. 자리는 고르게 저절로 정한다 |
| `rooms[].guards` | 무리 |  | 벼랑에 붙어 서 있는 적과 수. 성큰, 캐논 따위 |
| `rooms[].clutter` | 정수 | 기본 0 | 못 지나가게 깔린 적 건물 수. 종류는 names.clutter |
| `home.start` | 자리 | 꼭 | 유닛이 나오는 자리 |
| `home.heal` | 자리 | 꼭 | 고쳐 주는 사람 자리 |
| `home.exchange` | 자리 | 꼭 | 환전해 주는 사람 자리 |
| `home.hero` | 자리 |  | 돈으로 영웅을 만드는 사람 자리. heroes 에 ore 가 있으면 적는다 |
| `base.at` | 자리 | 꼭 | 가운데 |
| `base.r` | 자리 | 꼭 | [가로, 세로] 반지름 |
| `base.corner` | 수 | 기본 14 | 모서리 |
| `base.high` | 정수 | 기본 0 | 1 이면 언덕 위 |
| `desk.at` | 자리 | 꼭 | 가운데 |
| `desk.r` | 자리 | 꼭 | [가로, 세로] 반지름 |
| `desk.corner` | 수 | 기본 14 | 모서리 |
| `desk.high` | 정수 | 기본 0 | 1 이면 언덕 위 |
| `sites[].id` | 글 | 꼭 | 이름표 |
| `sites[].room` | 글 | 꼭 | 있는 방 |
| `sites[].unit` | 글 | 꼭 | 영문 건물 이름. 값이 다르면 종류도 달라야 한다 |
| `sites[].name` | 글 | 꼭 | 이름 |
| `sites[].at` | 자리 | 꼭 | 자리. 놓을 수 있는 가까운 곳으로 조금 옮겨진다 |
| `sites[].hp` | 수 | 꼭 | 체력 |
| `sites[].armor` | 수 | 꼭 | 방어 |
| `sites[].reward` | 표 |  | 부수면 모두가 받는 것 {"score", "ore", "tickets", "units": 무리} |
| `sites[].pay` | 글 | 기본 broken | broken 부수자마자, cleared 쏟아진 적을 다 잡은 뒤(함정 건물) |
| `sites[].need` | 정수 | 기본 1 | 0 이면 안 부숴도 되는 건물 |
| `sites[].spawn` | 목록 |  | 적을 내보내는 방식들. 여럿 섞어도 된다 |
| `sites[].burst` | 목록 |  | 부수면 차례로 쏟아지는 무리들. 한 명 몫 |
| `sites[].gap` | 수 | 기본 9 | 쏟아지는 무리 사이 초 |
| `sites[].spawn[].how` | 글 | 꼭 | march 본진으로 쳐들어온다, inside 우리가 방에 있을 때만 나온다 |
| `sites[].spawn[].foes` | 무리 | 꼭 | 한 번에 나오는 무리. 한 명 몫 |
| `sites[].spawn[].every` | 수 | 꼭 | 몇 초마다 |
| `sites[].spawn[].after` | 글 |  | 이 건물이 부서져야 시작 |
| `sites[].spawn[].first` | 수 | 기본 6 | 시작하고 몇 초 뒤부터 |
| `sites[].spawn[].limit` | 정수 | 기본 24 | inside: 그 방에 이만큼 있으면 쉰다 |
| `traps[].at` | 자리 | 꼭 | 자리 |
| `traps[].size` | 수 | 기본 3 | 한 변(타일) |
| `traps[].foes` | 무리 | 꼭 | 나오는 무리. 한 명 몫 |
| `raids[].seconds` | 수 | 꼭 | 시작하고 몇 초 뒤 |
| `raids[].at` | 자리 | 꼭 | 나타나는 자리 |
| `raids[].foes` | 무리 | 꼭 | 한 명 몫 |
| `raids[].say` | 글 |  | 미리 알리는 글 |
| `warps[].at` | 자리 | 꼭 | 들어가는 자리 |
| `warps[].to` | 자리 | 꼭 | 나오는 자리 |
| `warps[].name` | 글 | 꼭 | 이름 |
| `warps[].after` | 글 |  | 이 건물을 부수면 열린다 |
| `feats[].foe` | 글 | 꼭 | 적의 이름표 |
| `feats[].kills` | 정수 | 꼭 | 잡은 수 |
| `feats[].reward` | 표 | 꼭 | 받는 것 {"score", "ore", "tickets", "units"} |
| `end.win` | 글 | 꼭 | boss 보스를 잡으면, sites 건물을 다 부수면, wipe 적이 하나도 없으면 |
| `end.sites` | 목록 |  | sites: 부숴야 하는 건물들. 비우면 need 가 1 인 것 모두 |
| `end.boss` | 표 |  | boss: {"foe", "at", "count", "after": 건물 id, "spawn": {foes, every}} |
| `end.boss.foe` | 글 | 꼭 | 보스의 이름표 |
| `end.boss.at` | 자리 | 꼭 | 나오는 자리 |
| `end.boss.count` | 정수 | 기본 1 | 몇 기. 사람 수와 상관없다 |
| `end.boss.after` | 글 | 꼭 | 이 건물을 부수면 나온다 |
| `end.boss.spawn` | 표 |  | 살아 있는 동안 {"foes", "every"} |
| `options.levels` | 표 |  | 시작할 때 난이도 고르기. desk 가 있어야 한다 |
| `options.crowd` | 표 |  | 사람 수에 따라 달라지는 환전 비율. 사용자가 바랄 때만 |
| `options.gift` | 표 |  | 같은 편에게 돈 보내기. desk 가 있어야 한다 |
| `options.levels.rows` | 목록 | 꼭 | [{"name", "unit", "at", "percent", "laid"}] 이름, 서 있을 유닛, 자리, 환전 %, 더 까는 떼 % |
| `options.levels.usual` | 글 | 꼭 | 안 고르면 되는 난이도. percent 100, laid 0 |
| `options.levels.wait` | 수 | 꼭 | 기다리는 초 |
| `options.crowd.percent` | 목록 | 꼭 | [혼자, 둘, …] 환전 % |
| `options.gift.amount` | 수 | 꼭 | 한 번에 보내는 미네랄 |
| `options.gift.at` | 목록 | 꼭 | 사람마다 받는 자리 |
| `names.exchange` | 글 | 꼭 | 환전해 주는 사람 |
| `names.heal` | 글 | 꼭 | 고쳐 주는 사람 |
| `names.hero` | 글 |  | 영웅 만드는 사람 |
| `names.draw` | 글 |  | 뽑아 주는 사람 |
| `names.merge` | 글 |  | 합쳐 주는 사람 |
| `names.ticket` | 글 |  | 뽑기권 |
| `names.runner` | 글 |  | 심부름꾼(고르기, 난이도, 돈 보내기) |
| `names.clutter` | 표 |  | 못 지나가게 깔린 적 건물 {영문 이름: 이름} |
| `texts.title` | 글 | 꼭 | 방 목록의 제목 |
| `texts.description` | 글 | 꼭 | 방 목록의 설명 |
| `texts.briefing` | 글 | 꼭 | 시작 전 화면의 글들(목록) |
| `texts.objectives` | 글 | 꼭 | 임무 창 |
| `texts.forces` | 글 | 꼭 | [우리 편, 적 편] 이름 |
| `texts.board` | 글 | 꼭 | 점수판 |
| `texts.start` | 글 | 꼭 | 시작하자마자 |
| `texts.tips` | 글 | 꼭 | [{"seconds", "text"}] 때맞춰 한 번씩 |
| `texts.broken` | 글 | 꼭 | 건물을 부쉈을 때. ${site}, ${prize} |
| `texts.victory` | 글 | 꼭 | 이겼을 때 |
| `texts.defeat` | 글 | 꼭 | 모두 졌을 때 |
| `texts.arrived` | 글 | train 일 때 | 뽑은 유닛이 시작 구역으로 나올 때 |
| `texts.picked` | 글 | pick 일 때 | 시작 유닛을 골랐을 때. ${unit} |
| `texts.got` | 글 | luck 일 때 | 뽑거나 합쳐서 유닛이 나왔을 때. ${unit}, ${stars}, ${note} |
| `texts.ticket` | 글 | ticket 일 때 | 뽑기권이 나왔을 때 |
| `texts.blank` | 글 | none 일 때 | 꽝 |
| `texts.hero` | 글 | heroes 일 때 | 영웅을 만들었을 때. ${unit} |
| `texts.mixed` | 글 | mixed 일 때 | 두 종류가 같이 서 있어 안 될 때 |
| `texts.locked` | 글 | lock 일 때 | 막힌 길에 들어섰을 때. ${sites} 남은 건물 이름들 |
| `texts.ambush` | 글 | traps 일 때 | 숨은 적이 나왔을 때 |
| `texts.trap` | 글 | optional 일 때 | 함정 건물 방에 들어섰을 때. ${site}, ${prize} |
| `texts.cleared` | 글 | optional 일 때 | 함정 건물의 적을 다 잡았을 때. ${prize} |
| `texts.boss` | 글 | boss 일 때 | 보스가 나올 때. ${boss} |
| `texts.opened` | 글 | warps 일 때 | 지름길이 열렸을 때. ${warp} |
| `texts.choose` | 글 | levels 일 때 | 난이도를 고르라고. ${wait} |
| `texts.chosen` | 글 | levels 일 때 | 난이도가 정해졌을 때. ${level} |
| `texts.crowd` | 글 | crowd 일 때 | 사람 수 환전. ${count}, ${points}, ${ore} |
| `texts.sent` | 글 | gift 일 때 | 돈을 보냈을 때. ${to} |
| `texts.revive` | 글 | revive 일 때 | 쓰러졌다가 다시 시작할 때 |
| `texts.feat` | 글 | feats 일 때 | 정한 수만큼 잡았을 때. ${foe}, ${kills}, ${prize} |

글에는 `${이름}` 으로 값을 넣는다. `units`, `foes`, `sites` 의 이름표와 `names` 의 칸, `points`, `ore`, `boss`, `healer`, `healer_price`, `field_score`, `draw_price`, `merge_price`, `유닛_price` 를 쓸 수 있다.
조사는 `${boss를}` 처럼 안에 적으면 받침에 맞게 바뀐다. 색은 `\\x02` 기본, `03` 노랑(할 일), `04` 흰색(이름, 숫자), `06` 빨강(경고, 패배), `07` 초록(획득, 승리)이다.

## 거절하는 것과 알려 주기만 하는 것

- **거절**: 길이 끊김, 새는 벽, 막는 건물이 안쪽에 있음, 시작하자마자 잡을 적이 없음, 같은 유닛에 다른 값, 하늘 적을 못 때림, 고른 난이도에서 못 깨거나 길이가 벗어남, 혼자서는 아주 잘해도 깰 길이 없음,
  유닛이 벽에 낌, 게임 한도, 예시를 베낌, 글과 이름이 빔.
- **알림**: 영웅이나 업글 없이도 이김, 적이 나오는 방식이 하나뿐, 방이 넓음, 고르는 유닛마다 걸리는 시간이 다름, 한 곳에서 오래 걸림, 기본값이 들어간 칸.

## 더 얹을 때

- 설계의 목록에 더하는 것은 조각 파일로: `--piece 조각.json`. 목록은 뒤에 이어지고 표는 덮인다.
- 규칙을 더하는 것은 트리거 글로: `--triggers 파일.txt`. `--state` 가 쓰고 있는 스위치, 로케이션, 변수 유닛을 보여 준다. 모두가 보는 변수는 `Player 8` 칸에 둔다.

## 옛 레시피 셋과의 관계

| 옛 것 | 여기서는 | 옮기지 않은 것 |
|---|---|---|
| `marine-raise` | `examples/mine-town.json` 의 꼴 | `--unit` 으로 병종을 한꺼번에 바꾸기(설계의 `units` 를 새로 적는다), 둘째 병종의 쓸모를 병종마다 따져 거절하기 |
| `pick-and-raise` | `examples/space-station.json` 의 꼴 | 수치를 저절로 맞추는 `tune.py`, 공중 유닛용 생산 건물 자리 고르기(건물은 저절로 놓인다) |
| `lottery-raise` | `examples/snow-mountain.json` 의 꼴 | EUD 로 모습을 바꾸는 캐릭터, 버튼으로 쓰는 스킬, 뽑을 때 겹침 막기, 순간이동 도박. 별 합계로 합치기는 "같은 별 몇 기" 로 바뀌었다 |

## 고르고 막은 것

- 고스트와 듀란의 클로킹, 버로우는 닫았다. 적이 못 보면 안 죽는다. 숨을 수 있는 유닛이 있으면 적이 사람의 시야를 받게도 해 둔다.
- 시즈 탱크는 우리 쪽에서 못 뽑는다(머신샵이 붙어 있어야 한다). 적으로는 `Terran Siege Tank (Tank Mode)` 를 쓴다.
- 포토 캐논 곁에는 파일런이 저절로 놓인다. 부수면 캐논이 멈춘다.
- 뽑기권과 합치기로 나온 유닛도 인구를 차지한다. `train` 과 섞을 때 `supply` 를 넉넉히 준다.
- 회복은 다 차거나 안 차거나다. 트리거로는 조금씩 채울 수 없다.
- 종족이 다른 유닛을 섞으면 업그레이드 건물이 종족마다 필요해 `base` 가 넓어야 한다. 좁으면 몇 칸이 드는지 알려 준다.

## 확인한 것과 못 한 것

- 시험: 네 예시를 트리거 해석기로 끝까지 돌렸다(한 명, 둘, 모두, 도중에 나감). 조각마다 하는 일, 거절, 저장한 맵을 다시 읽어 견주기, 글이 모두 설계에서 나오는지까지 본다.
- 모의(5판씩, 정한 인원, 보통 난이도): 표는 `--check` 가 만들 때마다 새로 낸다.
- **못 한 것**: 게임에서 해 보지 않았다. 셋이 넘는 합치기에서 유닛이 사라지고 나오는 느낌, 견본 앞에 세워 고르는 것이 한눈에 알아보이는지, 떨어져 놓은 코버트 옵스로도 고스트가 뽑히는지는 게임에서 봐야 한다.
- 모의는 능력(`skill`)과 지름길, 습격 경고를 셈하지 않는다.
