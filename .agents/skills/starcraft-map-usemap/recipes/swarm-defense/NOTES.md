# 개미떼 디펜스

**한 문장**: 고리 길을 도는 떼가 한도까지 쌓이기 전에, 저마다 기지를 짓고 병력을 뽑아 줄인다.

여기에는 뼈대, 트리거, 검사만 있다. **정해진 맵도, 정해진 흐름도 없다.** 적이 어디서 어떻게 나오는지, 무엇을 하면 이기는지, 얼마나 어려운지, 땅을 어떻게 그리는지는 설계 파일로 매번 정한다.

**바꾸지 않는 뼈대 셋**
1. 적은 우리를 때리지 않고 고리 길을 끝없이 돈다. 못 잡으면 쌓이고, 한도까지 쌓이면 다 같이 진다.
2. 내 병력은 무적이라 어디든 선다. 대신 길을 도는 큰 것이 지나가면 길 위의 유닛이 부서진다.
3. 상점에서 사는 것이 아니라 건물을 짓고 병력을 뽑는다.

적이 건물을 때리러 오는 놀이는 [horde-hold](../horde-hold/NOTES.md), 상점에서 사서 내 구역만 지키는 놀이는 [square-defense](../square-defense/NOTES.md) 다.

```bash
python3 recipe.py --design 설계.json out.scx
python3 recipe.py --design 설계.json --check               # 맵 없이 셈과 난이도만(5초쯤)
python3 recipe.py --design 설계.json --tune 새설계.json     # 고른 난이도에 맞게 적과 큰 것의 체력, 종족마다의 피해를 옮긴다(20초쯤)
python3 recipe.py --design 설계.json out.scx --draft       # 거절돼도 땅만 그린 out-NOT-PLAYABLE.scx 를 남긴다
```

`SPLASH_CLI`, `SC_INSTALL` 이 있어야 한다. 못 노는 설계는 까닭과 고칠 칸을 모아 거절하고, 취향은 `알림:` 으로 말해 주기만 한다. 알림은 하나씩 읽고 일부러 그런 것인지 판단한다.

## 맵마다 판단할 것

사용자의 말과 컨셉에서 먼저 정한다. 말이 없으면 앞서 만든 맵과 **다른 줄을** 고른다. 두세 줄만 바꿔도 다른 놀이가 된다.

| 정할 것 | 고를 수 있는 것 | 무엇을 보고 정하나 |
|---|---|---|
| 끝맺음 `win` | 정한 수 잡기 / 시간 버티기 / 큰 것을 모두 잡기 / 둘을 묶기(any, all) | 버티기는 끝이 언제인지 보여 긴장이 고르다. 큰 것 잡기는 떼와 큰 것 가운데 무엇을 쏠지 고민이 생긴다 |
| 나오는 곳 `mothers` `mouths` | 도는 큰 것 0~3개, 가만히 있는 구멍 0~8개 | 도는 것은 적이 길에 퍼지고, 구멍은 그 앞이 싸움터가 된다. 섞으면 나눠 맡을 까닭이 생긴다 |
| 나오는 방식 `lay` | 고르게 / 몰려나왔다 쉬기(`burst`) / 큰 것이 멈출 때만(`only`) / 종류를 랜덤으로(`unit` 목록) | 몰려나오면 한꺼번에 때리는 유닛이, 고르게 나오면 꾸준한 화력이 좋다 |
| 단계가 넘어가는 때 `start` | 잡은 수 / 시간 / 남은 적 | 잡은 수는 잘할수록 빨리 어려워진다. 시간은 누구나 같다. 남은 적은 다 치워야 넘어간다 |
| 단계의 흐름 | 계속 세지기 / 큰 파도와 쉬는 단계 / 처음부터 세게 / 종류가 바뀌며 비슷하게 | 쉬는 단계는 `lay` 를 비운다. 한 판이 길면 쉬는 곳이 필요하다 |
| 길 `roads` | 고리 하나~셋. 곧은 것, 비스듬한 것, 엇갈린 것 | 아래 "길" |
| 땅 `how` | isom 번지는 자연 / rect 네모난 도시와 기지 / mix 자연 위에 네모난 길 | 이름과 이야기에 어울리는 쪽 |
| 종족 `arms` | 셋을 열고 대기실에서 고르기 / 하나로 정하기 / 자리마다 정하기 | 하나면 고를 것이 줄지만 그 종족의 맛을 깊게 낸다 |
| 돈 `income` | 캐기 / 잡은 만큼(`bounty`) / 지난 만큼(`wage`) / 정한 때에 주고 빼앗기(`purse`) | 캐지 않으면(`mines` 를 뺀다) 일꾼과 건물 순서를 고민하지 않아 빨라진다 |
| 난이도와 길이 `difficulty` | 아주 쉬움~아주 어려움, 바라는 분 | 누구와 하는지. 사용자가 말한 시간 |

예시 넷은 꼴을 보는 것이다. 베끼면 거절된다.

| 예시 | 땅 | 나오는 곳 | 넘어가는 때 | 끝맺음 | 종족 | 난이도 |
|---|---|---|---|---|---|---|
| `forest-ring` | 정글, 붓 | 도는 것 하나 | 잡은 수 | 2900마리 | 대기실에서 | 보통 |
| `station-horseshoe` | 우주, 붓 | 도는 것 하나 | 잡은 수 | 1800대 | 대기실에서 | 보통 |
| `market-rats` | 배드랜드, 네모와 벽 | 구멍 둘, 몰려나왔다 쉬기 | 시간, 쉬는 단계 | 큰 것 둘 잡기 | 테란만 | 어려움 |
| `bat-rings` | 황혼, 비스듬한 고리 둘이 엇갈림 | 도는 것 둘(서로 반대, 하나는 멈춰 쏟음) | 시간 | 12분 버티기 | 자리마다 저그·프로토스 | 쉬움 |

## 원본

scmscx `f2z892Gb` 의 트리거 66개, 로케이션 20개, 유닛 설정을 읽었다. 네 사람이 종족을 골라 캐고 짓고, 셔틀 모습의 무적인 것이 네모 고리를 돌며 그 자리에 적을 낳고 닿은 `Men` 을 부순다.
시계 400이 도는 동안은 조금, 끝나면 확 늘고, 팀이 75·200·350·500…마리를 잡을 때마다 새 종류가 섞인다. 2000마리를 잡으면 이기고 650마리가 쌓이면 진다. 한 사람이 정한 수를 잡을 때마다 돈을 말없이 빼앗는다.
첫 예시가 이 흐름에 가깝다. 다른 맵이 이것을 따라야 할 까닭은 없다.

원본과 다르게 둔 것: 길에는 건물을 못 짓게 한다(무적인 건물로 길을 막을 수 있어서). 빼앗기 전에 때와 값을 알린다. 적과 우리 편이 같은 종류의 유닛을 쓰지 않는다(능력치와 이름이 종류마다 하나뿐이다).

## 새 맵을 설계하는 순서

1. 위 표에서 고르고 `concept` 한 문장과 `worries`(플레이어가 계속 할 고민) 2~5개를 적는다. 고민할 것이 안 나오면 고른 것을 바꾼다.
2. **길**을 종이에 그린다. 아래 "길".
3. 기지, 못과 언덕, 벽을 놓고 `--draft` 로 그려 본다.
4. 적과 큰 것, 단계를 적는다. 한 단계에 무엇이 새로 생기는지 한마디로 말할 수 있어야 한다.
5. 종족마다 유닛을 3~6가지 고른다. 값과 피해는 서로의 비율만 생각해서 적는다.
6. `--check` 를 보고 단계의 길이와 쌓이는 양을 맞춘 뒤 `--tune` 을 한 번 돌린다. 한 종족 안의 유닛끼리는 손으로 맞춘다.
7. 글을 쓴다. 숫자를 바꾸면 글도 바꾼다.
8. 맵을 만들고 렌더를 본 뒤 공통 검사를 돌린다.

    ```bash
    python3 ../../../../../tools/mapgen/preview.py out.scx look.png --install "$SC_INSTALL"
    python3 ../../scripts/check_map.py out.scx
    python3 ../../scripts/check_buttons.py -v out.scx
    ```

## 길

고리의 꺾이는 점을 도는 차례대로 적는다. 시계 방향이든 반대든, 곧든 비스듬하든 된다. 레시피가 적을 걸려 보고 길을 잃으면 거절한다.

- 한 바퀴가 길면(400타일) 적이 흩어지고 도우러 가기 좋다. 짧으면(200) 떼가 자주 지나가 바쁘다.
- 움푹 들어간 고리는 안쪽 빈터가 명당이 된다. 두 고리를 엇갈리면 엇갈린 곳이 명당이 되고, 8자처럼 보인다. 고리마다 떼가 따로 돌며 서로 옮겨 가지 않는다.
- 너비 8이면 가장 짧은 토막이 14타일, 이웃하지 않은 토막끼리 가운데에서 12타일 넘게 떨어져야 한다. 90도보다 뾰족하게 꺾으면 적이 맴돈다.
- 비스듬한 토막은 로케이션을 많이 쓴다(길이 ÷ 너비). 모두 240개까지다.
- 길 지형은 걷지만 건물은 못 짓는 것이어야 한다. 짓는 지형을 쓰고 싶으면 그 길을 도는 것에 `buildings: true` 를 적어 건물도 부수게 한다. 적이 모두 날면 못 위로 지나가도 된다.

## 땅

`palette` 에 자리마다 지형 이름을 적는다. 이름은 틀리면 쓸 수 있는 것을 모두 알려 준다. 걷기와 짓기는 그린 뒤에 잰다.

| 자리 | 있어야 하는 성질 |
|---|---|
| `floor` 바닥, `yard` 기지 | 걷고 짓는다. 자원과 본건물이 선다 |
| `road` 길 | 걷고, 못 짓는다 |
| `field` 풀밭 | 걷는다. 길을 또렷하게 두르거나 빈 바닥을 나눈다 |
| `block` 못, `hill` 언덕 | 못 걷는다. 안 쓰면 뺀다. 언덕은 붓(isom, mix)에서만 벼랑이 생긴다 |

길로 쓸 만한 지형을 재 둔 것이다. **붓**은 붓으로 그려도 기지에서 걸어 올라갈 수 있는 것, **네모**는 rect 나 mix 에서만 되는 것이다(붓으로 그리면 가장자리가 벼랑이 된다).

| 타일셋 | 붓 | 네모 |
|---|---|---|
| badlands | Rocky Ground(바닥과 비슷해 흐림) | Structure |
| platform | Solar Array | Rusty Pit |
| ashworld | Shale, Broken Rock | |
| jungle | Ruins, Rocky Ground(흐림) | Temple |
| desert | Crags, Rocky Ground(흐림) | Compound |
| ice | Rocky Snow(흐림) | Ice, Outpost |
| twilight | Crevices(흐림) | Basilica |

installation 은 지을 수 있는 땅이 거의 없어 기지를 못 앉힌다. rect 와 mix 의 `block` 에는 검은 칸 `없음` 도 된다.
`features` 는 꺾은선(`line` + `width`)이나 네모(`box`)로 적는다. 뒤에 적은 것이 위에 깔린다. 못과 언덕은 길가와 기지 둘레를 저절로 비켜 간다. `벽` 은 rect 와 mix 에서 badlands, jungle, desert, ice, twilight 에만 되고 왼쪽 끝과 너비가 짝수여야 한다. 골목, 건물, 방 칸막이로 쓴다.
풀밭은 넓게 겹쳐 깔아도 길을 비켜 간다. 좁은 틈에 깔면 조각나 보인다.

## 설계 파일

JSON 하나. 자리는 타일, 시간은 Fastest 의 실제 초다. "빼도 됨" 이 없으면 꼭 적는다. 빼서 채운 칸은 `--check` 가 보여 준다.

| 칸 | 뜻 | 쓸 수 있는 값 |
|---|---|---|
| `concept`, `worries` | 한 문장, 고민 목록. 맵에는 안 들어간다 | 글, 2~5개 |
| `difficulty.skill` | 필요한 솜씨. 0 처음 하는 사람, 1 아주 잘하는 사람 | 아주 쉬움 쉬움 보통 어려움 `아주 어려움`, 또는 [낮게, 높게] |
| `difficulty.people` `.minutes` | 몇 명에 맞추나, 바라는 [짧게, 길게] 분 | 자리 수까지, 1~120 |
| `headcount` | **빼 둔다.** 사용자가 사람 수에 따라 달라지게 해 달라고 할 때만 `lay` `goal` `limit` 에 1명부터 곱할 수를 적는다 | 자리 수만큼의 목록 |
| `land.size` `tileset` `how` `palette` | 위 "땅" | 64 96 128 192 256 |
| `land.seed` `dress` `reveal` | 난수 번호, 장식 수, 처음에 길을 밝힐지. 빼도 됨 | `{"what": "road"\|"none", "seconds": 13}` |
| `land.roads[]` | `width`, `corners` | 1~3개. 길과 자리를 더해 7까지 |
| `land.bases[]` | `at` 본건물, `open` 길이 있는 쪽(자원은 반대쪽), `race` 종족을 정할 때, `mines` 이 자리만 다르게 | 1~6개 |
| `land.mines` | `patches`, `gas`, `shape`(말굽 뒷줄 ㄴ자) 또는 `spots` [[옆, 뒤]…], `ore`. 통째로 빼면 안 캔다 | 1~20, 0~2 |
| `land.features[]` | `kind` 못 언덕 풀밭 벽, `line`+`width` 또는 `box` [x, y, 너비, 높이] | |
| `mothers[]` | `id` 글과 lay 에서 부를 이름, `unit`, `label`, `road` 몇 번째 길, `from` 몇 번 점에서, `way` 앞·뒤, `crush` 부수는 칸(빼면 안 부순다), `buildings` | 0~3개 |
| - `hp` `armor` `gone` `prize` | 적으면 잡을 수 있다. 잡았을 때의 글과 돈. 안 적으면 무적 | 1~9999 |
| - `stops` | `go` 초 가고 `rest` 초 멈춘다 | |
| `mouths[]` | `id`, `at`(길 위의 점) | 0~8개 |
| `foes.<영문 이름>` | `label`, `hp`, `armor` | |
| `clock` | 화면 시계가 보여 줄 것: 다음 단계, 버틸 시간, 지는 시간, 없음 | stage survive lose none |
| `stages[].start` | 둘째부터. 하나만: `kills` 팀이 잡은 수, `seconds` 앞 단계가 시작되고 지난 초, `left` 남은 적 | |
| `stages[].lay[]` | `unit` 하나 또는 랜덤으로 나올 2개·4개 목록, `count`, `every` 몇 바퀴마다(한 바퀴 1.3초), `at` 나오는 곳, `burst` {`on`, `off`} 초, `only`: `stopped` | 단계마다 0~5줄 |
| `stages[].say` `.sound` | 시작할 때의 글과 소리 | 스타에 있는 경로 |
| `win` | `kills`, `survive` 초, `mothers`: true. 둘 이상이면 `need`: any 또는 all | |
| `lose` | `limit`, `seconds`(이때까지 못 이기면 짐. 빼도 됨) | |
| `income.purse[]` | 한 사람이 `kills` 를 잡았을 때 `ore` `gas` 를 주거나(양수) 빼앗는다(음수). `say`, `warning`, `warn` 몇 마리 앞서 | |
| `income.bounty` `.wage` | 한 사람이 `every` 마리 잡을 때마다, `every` 초마다 | |
| `start` | 처음 돈 `ore` `gas` | |
| `works` | `price` 건물 값에 곱할 수, `prices` 건물마다 다르게 [미네랄, 가스], `seconds` `unit_seconds` 나오는 초, `worker` `supply` `hatchery` 값 | |
| `upgrades` | `levels`, `ore`, `gas`, `more`, `seconds`, `lines` 번호마다 다르게. 통째로 빼면 없다 | 1~255단계 |
| `arms.<종족>.<영문 이름>` | `minerals` `gas` `damage` [한 대, 업그레이드마다]. `air` 하늘 무기가 다른 것만, `siege` 시즈 탱크만, `name` | 적은 종족만 열린다 |
| `text`, `sounds` | 아래 "글". `sounds` 는 start victory defeat | |
| `bend` | 거절을 풀 때 까닭으로 사용자의 말을 적는다: `similar` 예시와 닮게, `steal` 말없이 빼앗기, `still` 길에 선 유닛을 아무것도 안 부수기 | 스스로 풀지 않는다 |

러커·가디언·디바우러의 값은 **바꿀 때 더 드는 값**, 아콘은 **하이 템플러 한 기 값**이다. 건물과 요구 건물, 업그레이드 버튼은 `arms` 에서 저절로 정해진다. 공격 업그레이드는 0단계에서 시작한다.
종족을 정한 자리에는 본건물과 일꾼 넷을 놓는다. 세 종족을 다 열고 `race` 를 빼면 대기실에서 고르고, 본건물과 일꾼은 게임이 저절로 준다.

### 유닛

사거리·빠르기는 맵으로 못 바꾼다. 그 밖은 설계가 정한다. 능력치와 이름은 종류마다 하나뿐이라, 산란하는 것·적·우리 편은 서로 다른 종류여야 한다.

- **산란하는 것**(픽셀/프레임): 아주 느림 Zerg Overlord .8, Protoss Reaver·Warbringer (Reaver) 1.8 / 느림 Zerg Guardian·Kukulza (Guardian)·Terran Battlecruiser·Norad II (Battlecruiser)·Hyperion (Battlecruiser) 2.5, Protoss Carrier·Gantrithor (Carrier) 3.3, Hunter Killer (Hydralisk) 3.7, Infested Kerrigan (Infested Terran) 4.0 / 보통 Protoss Shuttle 4.4, Alan Schezar (Goliath) 4.6, Terran Science Vessel·Magellan (Science Vessel)·Protoss Scout·Mojo (Scout)·Artanis (Scout)·Zerg Devourer·Protoss Archon·Tassadar/Zeratul (Archon)·Fenix (Dragoon) 5.0, Zerg Ultralisk·Torrasque (Ultralisk) 5.1, Terran Dropship 5.5 / 빠름 Zerg Queen·Matriarch (Queen)·Kukulza (Mutalisk) 6.7. 걷는 것도 된다. 떼와 빠르기가 같으면 붙어 다닌다.
- **적, 걷는 것**: Zerg Zergling, Devouring One (Zergling), Infested Terran, Zerg Defiler, Unclean One (Defiler), Hunter Killer (Hydralisk), Infested Kerrigan (Infested Terran), Terran Ghost, Terran Medic, Jim Raynor (Marine), Gui Montag (Firebat), Jim Raynor (Vulture), Alan Schezar (Goliath), Fenix (Zealot), Fenix (Dragoon), Tassadar/Zeratul (Archon), Protoss High Templar.
- **적, 나는 것**: Zerg Scourge, Zerg Queen, Matriarch (Queen), Kukulza (Mutalisk), Kukulza (Guardian), Tom Kazansky (Wraith), Raszagal (Corsair), Mojo (Scout), Artanis (Scout), Protoss Shuttle, Terran Dropship, Terran Science Vessel. 우리 편이 안 쓰는 Marine, Firebat, Vulture, Goliath, Wraith, Valkyrie, Battlecruiser, Hydralisk, Mutalisk, Guardian, Devourer, Ultralisk, Zealot, Dragoon, Archon, Scout, Corsair, Carrier 도 된다.
- 적으로 못 쓰는 것: 숨는 것(다크 템플러, 옵저버, 러커, 아비터), 너무 느리거나 막히는 것(시즈 탱크, 리버, 오버로드), 크리터(혼자 돌아다닌다), 일꾼과 스스로 죽는 것.

우리 편. 사거리는 땅/하늘(타일, 업그레이드가 된 값). **뭉침**은 한꺼번에 때리는 것, **길**은 길 위에 서야 때리는 것이다.

| 테란 | 저그 | 프로토스 |
|---|---|---|
| Terran Marine 5/5 | Zerg Zergling 1/- 길 | Protoss Zealot 1/- 길 |
| Terran Firebat 1/- 뭉침 길 | Zerg Hydralisk 5/5 | Protoss Dragoon 6/6 |
| Terran Ghost 7/7 | Zerg Lurker 6/- 뭉침 | Protoss Dark Templar 1/- 길 |
| Terran Vulture 5/- | Zerg Mutalisk 3/3 뭉침 길 | Protoss Archon 2/2 뭉침 길 |
| Terran Goliath 6/8 | Zerg Guardian 8/- | Protoss Reaver 8/- 뭉침 |
| Terran Siege Tank (Tank Mode) 12/- 뭉침 | Zerg Devourer -/6 뭉침 | Protoss Scout 4/4 |
| Terran Wraith 5/5 | Zerg Ultralisk 1/- 길 | Protoss Corsair -/5 뭉침 |
| Terran Valkyrie -/6 뭉침 | Zerg Sunken Colony 7/- 건물 | Protoss Carrier 8/8 |
| Terran Battlecruiser 6/6 | Zerg Spore Colony -/7 건물 | Protoss Photon Cannon 7/7 건물 |
| Terran Missile Turret -/7 건물 | | Protoss High Templar 스톰 |
| Terran Science Vessel 이레디에이트 | | |

- 고스트, 다크 템플러, 저글링, 터렛은 표에만 있고 예시로 만들어 본 것은 고스트뿐이다. 저글링과 리버는 유닛 수를 많이 먹어 자리나 한도를 줄여야 한다.
- 마법은 모의에 안 센다. 넣으면 셈보다 쉬워진다.
- 피해는 방어를 뺀 뒤 형식과 크기의 배율을 곱한다. 히드라·드라군·탱크·성큰은 폭발형이라 작은 적에게 절반, 파이어뱃·벌처·고스트는 진동형이라 큰 적에게 4분의 1이다.
- 마인, 스팀, 핵, 방어 업그레이드(맞지 않는다), 벙커, 메딕은 없다.

### 수를 무엇을 보고 정하나

| 정할 것 | 보는 것 |
|---|---|
| 나오는 수 | 모두 합쳐 1초에 2마리면 드문드문, 4마리면 떼, 8마리면 쏟아진다. 구멍 한 곳은 한 바퀴에 12마리까지 |
| 한도 | 아무것도 안 잡을 때 몇 초 만에 차는가. 60초면 숨 막히고 150초면 넉넉하다 |
| 적의 체력 | 처음 나오는 적은 가장 센 유닛이 여섯 번 안에 잡아야 쓸어 담는 맛이 난다. 나머지는 그 몇 배인지만 정하고 `--tune` 에 맡긴다 |
| 방어 | 2~5면 약한 유닛이 확 덜 듣는다. 업그레이드와 비싼 유닛을 쓸 까닭이 된다 |
| 큰 것의 체력 | 9999까지라 모자라면 방어로 늘린다. `--check` 의 한 판 길이를 본다 |
| 돈 | 미네랄 덩이가 많을수록 부대가 빨리 커지고 적 체력이 따라 커진다. 체력이 몇백으로 뛰면 덩이를 줄이거나 나오는 수를 늘린다 |
| 첫 단계 | 일꾼을 늘리고 첫 부대를 갖출 틈이다. 저그는 라바 때문에 2분쯤 필요하고, `hatchery` 값이 낮으면 줄어든다 |

## 글

| 칸 | 언제, 무엇을 |
|---|---|
| `title`, `description` | 맵 찾기 화면. 어떤 놀이인지와 사람 수 |
| `forces` | 세력 이름 셋: 사람, 떼, 산란하는 것 |
| `briefing` | 시작 전 화면. 3~5문장 |
| `objectives` | F10 목표. `${goal}` `${limit}` `${minutes}`, 돈을 빼앗는 때마다 `${p1.kills}` `${p1.ore}` `${p1.gas}`(purse 의 차례) |
| `start`, `tips[]` | 시작하자마자, `at` 초에. 큰 것을 피하는 법, 어디가 명당인지 |
| `alarms[]` | 쌓인 수가 한도의 `at` 몫을 넘을 때. `rest` 초마다 되풀이. `${alive}` `${limit}` |
| `progress` | `every` 마리마다 또는 `at` 목록. `${kills}` `${left}`. 빼도 됨 |
| 단계의 `say` | 무엇이 나오고 무엇이 필요한지. 나는 적은 한 단계 앞에서 알린다 |
| `purse` 의 `warning`, `say` | `${ore}` `${gas}`. **빼앗기는 돈은 언제 얼마인지 미리 보여야 한다.** 경고에 값이, 임무 목표에 때와 값이 없으면 거절된다 |
| `victory`, `defeat`, `board` | 끝, 순위표 이름(저마다 잡은 수) |

- `${id}` 와 `${영문 유닛 이름}` 은 지은 이름으로 바뀐다. 받침에 따라 바뀌는 조사(이/가, 을/를, 은/는, 와/과, 로/으로)만 괄호 안에 붙인다: `${여왕이}`, `${gas를}`. `까지`, `도` 는 밖에 쓴다.
- 색은 `\u0003`(노랑: 제목, 할 일) `\u0004`(흰색: 이름, 숫자) `\u0006`(빨강: 위험, 빼앗김, 패배) `\u0007`(초록: 받음, 승리)로 켜고 `\u0002` 로 끈다. 임무 목표는 이기는 줄이 초록, 지는 줄이 빨강이어야 한다. 한 글에 두세 색까지. 제목, 설명, 세력, 브리핑에는 넣지 않는다.
- 사람끼리 하는 말로 짧게 쓴다. 좋은 글: "여왕벌이 가까이 오면 길 위의 유닛을 빼세요." 나쁜 글: "대지를 뒤덮는 군세가 당신의 방벽을 시험합니다."

## 거절하는 것과 알려 주는 것

**거절**: 칸이 틀림 / 이기거나 지는 길이 안 남 / 적이 길을 잃음, 길이나 기지가 막힘, 건물로 길을 막을 수 있음 / 나는 적(걷는 적)을 때릴 유닛이 없음 / 맵의 유닛이 1700개를 넘을 수 있음 / 못 쓰는 버튼, 막힌 기술 / 텅 빈 바닥 24x24 / 설계가 고른 난이도와 길이에서 벗어남 / 겨우 이기는 사람이 열두 기만 뽑고 손 놓아도 이김 / 말없이 돈을 빼앗음 / 예시와 닮음.
**알림만**: 흐름이 평평함, 나는 적이 없음, 종족 사이의 힘, 안 뽑을 유닛, 한 가지만 뽑아도 됨, 단계가 짧거나 긺, 혼자서는 못 깸, 길과 바닥의 색이 비슷함 등.

난이도는 `difficulty.people` 명으로만 잰다. **적의 수, 체력, 돈은 몇 명이 하든 같다.** 사람이 적으면 그만큼 어렵고, 혼자라면 못 깰 수도 있다. 시작과 진행은 어느 자리에 몇 명이 앉아도 된다.

**거절되면**
- 어렵거나 쉽다 → 메시지에 몇 번째 단계 몇 초에 지는지 나온다. 앞에서 지면 첫 단계를 늘리거나 `count` 를 줄이고, 뒤에서 지면 `--tune`.
- 한 종족만 어긋난다 → 그 종족의 값이나 피해를 옮긴다. `--check` 의 "같은 돈으로 잡는 몫" 에서 혼자 튀는 유닛부터 본다. 저그가 앞에서 지면 `works.hatchery` 를 내린다.
- 손 놓아도 이긴다 → 뒤 단계의 `count` 를 1.3~1.6배로 올리고 다시 `--tune`.
- 길이가 안 맞는다 → `win` 이나 단계의 `start` 를 옮긴다.
- 유닛 한도 → `적 한도 + 자리 × (인구 200을 가장 잔 유닛으로 채운 수 + 보급 25 + 건물 16 + 방어 건물 30 + 저그 라바 36) + 자원 + 60`. 자리나 한도를 줄인다. 넘지 않아도 1610개가 되면 산란이 저절로 쉰다.

모의가 어림한 것: 일꾼 하나가 1초에 미네랄 1.05, 가스 1.5를 캔다. 솜씨 0은 1분에 8번, 1은 88번 손을 쓴다. 한 사람은 길마다 한 곳만 지킨다. 떼는 한 칸에 1.3마리까지 뭉친다. 길 위의 근접 유닛이 쫓으며 때리는 길이는 5~14타일로 **어림한 값**이다(`kit.py` 의 `chase`). 게임에서 다르면 이 값부터 고친다.

## 이런 말을 들으면

코드를 고치지 않고 설계만으로 되는지 하나씩 돌려 봤다. 앞의 열 가지는 첫 예시나 셋째 예시를 바꿔 `--tune` 을 돌리고 난이도 검사까지 통과시켰다. 나머지는 트리거를 돌려 그렇게 되는지 봤다(`test_recipe.py` 의 `Asks`).

| 사용자의 말 | 고칠 칸 |
|---|---|
| 아주 어렵게 / 처음 하는 친구랑 할 거라 아주 쉽게 | `difficulty.skill` 뒤 `--tune` |
| 10분만 버티면 이기게 | `win.survive`, 단계의 `start.seconds`, `difficulty.minutes` |
| 우주 기지로 네모나게 | `tileset: platform`, `how: rect`, `palette`, `features` 의 `box` |
| 테란만 | `arms` 에 테란만 |
| 돈 뺏는 건 빼 줘 | `income.purse` 비우기, 임무 목표의 글 |
| 두 군데서 오게 | `mouths` 더하고 `lay[].at` |
| 여왕을 둘로, 둘 다 잡으면 이기게 | `mothers` 둘에 `hp` `gone`, `win.mothers` |
| 보스 없이 구멍에서만 | `mothers` 비우기, `mouths`, `bend.still` |
| 업글을 20단계까지 | `upgrades.levels`, `more` 를 작게 |
| 한 종류만 오다가 섞이게, 랜덤으로 | `lay[].unit` 목록 |
| 가끔 멈춰서 쏟아내게 | `mothers[].stops`, `lay[].only` |
| 중간에 쉬게 / 다 잡아야 다음으로 | `lay: []` 단계, `start.left` |
| 캐지 말고 잡으면 돈이 들어오게 | `mines` 빼기, `income.bounty` |
| 12분 안에 못 끝내면 지게, 단계 바뀔 때 사이렌 | `lose.seconds`, `stages[].sound` |
| 사람이 적으면 적도 적게 | `headcount` |
| 저번 거랑 비슷하게 | `bend.similar` |

**안 되는 것**: 적이 건물을 때리는 것(뼈대가 바뀐다. horde-hold 를 권한다), 적이 갈림길에서 나뉘는 것, 길 하나가 스스로 엇갈리는 8자(고리 둘을 엇갈려 비슷하게 만든다), 세 종족 가운데 둘만 대기실에서 고르게 하는 것(자리마다 정한다).

## 더 얹을 때

- 설계의 목록에 한 줄 더하는 것으로 안 되면 `--extra-triggers 파일.txt` 로 맨 뒤에 붙인다. `trigger show` 가 내는 글과 같은 꼴이다.
- 이미 쓰는 것. 사람 Player 1~6(Force 1), 산란하는 것 Player 7, 떼는 길마다 Player 8, 6, 5(Force 2). 로케이션: `road0 0…`(꺾이는 점), `road0 go0…`(이동 명령), `nest0…`(산란하는 것을 따라다닌다), `mouth0…`. 스위치 1, 2(랜덤을 쓸 때).
- 변수는 모두 Player 8 의 죽음 수다. 이름은 `flow.py` 맨 위에 있다. 새 변수도 Player 8 칸에, 거기 없는 유닛으로 둔다. 빈자리, 나간 사람, P9~P12 칸의 `Set Deaths` 는 게임이 무시한다.
- 하이퍼 트리거를 넣지 않는다. 박자와 밟힘이 한 바퀴 1.3초를 바탕으로 셈돼 있다.

```
Trigger("Player 1","Player 2","Player 3"){
Conditions:
	Elapsed Time(At least, 893);

Actions:
	Set Resources("Current Player", Add, 500, ore);
	Display Text Message(Always Display, "\x07미네랄 500을 받았습니다.");
}
```

`Elapsed Time` 은 실제 초 ÷ 0.672 다. 위는 10분이다.

EUD 를 쓰는 선택 항목은 없다. 손맛이 유닛 수와 한꺼번에 때리는 유닛에서 나와 EUD 로 메울 것이 없었다.

## 확인한 것과 못 한 것

확인했다.
- 만든 트리거 글을 그대로 읽어 돌렸다. 예시 넷 모두 어느 자리에 몇 명이 앉아도 시작하고 끝나며, 아무것도 안 하면 진다. 이길 때는 모두 같은 바퀴에 이긴다. 도중에 나가도 이어진다. 곧은 길, 비스듬한 길, 거꾸로 도는 것, 엇갈린 두 고리에서 모든 점을 차례로 돈다.
- 예시 넷이 `check_map.py` 와 `check_buttons.py` 를 통과한다. 종족을 대기실에서 고르는 맵은 공통 검사가 버튼을 못 보므로, 레시피가 종족마다 본건물과 일꾼을 가졌다고 치고 따로 본다.

못 했다. 게임에서 돌려 보지 못했다. 꼭 볼 것:
1. 떼 300마리 넘게 돌 때 꺾이는 곳과 두 고리가 엇갈린 곳에서 막히지 않는가, 느려지지 않는가, 총알이 안 나가는 일이 없는가.
2. 구멍에서 한꺼번에 쏟아질 때 자리가 모자라 덜 나오지 않는가.
3. 러커가 땅에 들어가고 하이 템플러 둘이 아콘으로 합쳐지는가.
4. 잡을 수 있는 큰 것이 정한 만큼 버티는가, 잡으면 산란이 멈추는가.
5. 시작하자마자 길이 미니맵에 보이고 13초 뒤에도 지형이 남는가.
6. 나간 사람의 유닛. 지우는 트리거가 Player 12 를 가리켜(원본에도 있다) 안 들을 수 있다. 안 들으면 자리에 남을 뿐 진행은 된다.
7. 난이도. 길 위의 근접 유닛이 모의만큼 잡는가.
