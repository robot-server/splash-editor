# 설계 파일 형식

설계는 JSON 하나와 지형을 그리는 파이썬 파일 하나다. 무엇을 어떤 차례로 정할지는 [NOTES.md](NOTES.md) 에 있다.
거리는 타일, 시간은 초, 체력은 게임 화면의 수다. "뺌" 은 안 적어도 되는 칸이고 괄호 안은 안 적었을 때의 값이다.
한 묶음 안에 같은 칸을 두 번 적으면 거절한다.

| 칸 | 뜻과 단위 | 쓸 수 있는 값 | 뺌 |
|---|---|---|---|
| `concept` | 컨셉 한 문장. 맵에는 안 나온다 | 글 | |
| `seats` | 사람 자리 수 | 1~6 | |
| `map.width`, `map.height` | 맵 크기(타일) | 64, 96, 128, 192, 256(표준 크기만) | |
| `map.tileset` | 타일셋 번호 | 아래 표의 0~7 | |
| `map.base` | 바탕 지형 이름 | 아래 표의 지형 이름. 못 걷는 곳으로 둘 높은 땅이나 물 | |
| `map.terrain` | 지형 파일. 설계와 같은 폴더의 .py | `layers(w, h)` 붓, `tiles(w, h)` 타일, 둘 다 있으면 붓 위에 타일. 쓰는 법은 `land.py` 앞머리 | |
| `map.race`, `map.foe_race` | 사람과 적의 종족 | `terran` `zerg` `protoss` | 뺌(terran, zerg) |
| `map.sight` | 처음부터 밝힐 곳 | `hall` `rooms` `camp` `towers` `gates` 의 목록. `all` 은 `bend.sight` 에 까닭을 적어야 된다 | 뺌(문만 빼고) |
| `map.decor` | 장식의 양. 1 이 80칸에 하나 | 0~2 | 뺌(1) |
| `places.hall` | 라운드마다 마법사가 나오는 곳 | [x, y]. 둘레 6×4 가 걷는 땅 | draw auto 면 뺌 |
| `places.portal` | 밟으면 랜덤 방으로 가는 곳 | 상자 [가운데 x, y, 가로, 세로] | draw rooms 에서만 |
| `places.rooms[]` | 랜덤 방. draw rooms 면 2개 이상, pens 면 묶음 하나, auto 면 없음 | 아래 세 줄 | |
| `.enter` | 방에 들어와 서는 곳 | [x, y]. 둘레 3×3 | draw rooms 에서만 |
| `.pens[]` | 우리 | `name` 이름, `at` 밟는 상자, `squads` 나올 부대 id | |
| `.pens[].show` | 견본 유닛을 세울 자리. `at` 가운데에서 떨어진 거리 | [dx, dy] | 뺌([0, -3]) |
| `places.field` | 싸움터 전체. 뽑는 곳과 마법 건물은 덮지 않는다 | 상자 | |
| `places.camp` | 부대가 나오고 적이 쳐들어오는 진지 | 상자. 12×8 이 알맞다 | |
| `places.gates[]` | 적이 나오는 곳. 1개 이상 | 상자. 8×6 이 알맞다 | |
| `places.towers[]` | 마법 건물 자리. 사람 수만큼 | [왼쪽 위 x, y]. 가로 10, 세로 7칸이 지을 수 있는 땅 | |
| `places.core` | 지킬 건물의 가운데 | [x, y]. 진지 안 | lose core 에서만 |
| `places.goal` | 적이 닿으면 목숨이 깎이는 곳 | 상자 | lose lives 에서만 |
| `places.shop[]` | 상점 비콘. `rules.shop` 과 같은 차례 | [x, y]. 모이는 곳 안. 견본이 두 칸 위에 선다 | 상점이 있을 때만 |
| `mage` | 마법사 | `unit`, `name`, `hp`, `armor` | |
| `tower` | 마법 건물의 종류. 버튼과 단축키가 바뀐다 | `gateway` `robotics` | |
| `foes.<id>` | 적 한 종류. 유닛은 서로 달라야 한다 | 아래 두 줄 | |
| `.unit`, `.name`, `.class` | 유닛, 화면 이름, 갈래 | `class` 는 `small` `mid` `big` `boss` | |
| `.hp`, `.shields`, `.armor`, `.damage` | 능력치. `damage` 는 한 발의 피해 | 1 이상(실드와 방어는 0도 된다) | 뺌(게임 기본값) |
| `foes.<id>.reward`, `.lives` | 잡으면 모두가 받는 미네랄, 새면 깎이는 목숨 | 0 이상, 1 이상 | 뺌(0, 1) |
| `rounds[]` | 라운드. 3개 이상, 적은 순서대로. 아래 두 꼴 가운데 하나로 적는다 | | |
| 짧은 꼴 | `foes` 한 무리의 수(모두 합쳐서), `waves` 되풀이하는 횟수, `gate` 문 번호, `boss` 보스 id, `bosses` 보스 수, `boss_wave` 보스가 끼는 무리 | `{적 id: 수}`, 수 | `foes` 말고 뺌(1, 랜덤, 없음, 1, 1) |
| 긴 꼴 | `waves` 를 `[{"foes": {적 id: 수}, "gate": 문, "after": 초}]` 로 적는다. `after` 는 앞 무리가 나온 뒤 몇 초인지고 **0 이면 함께 나온다** | after 0~60 | `gate` 뺌(라운드마다 랜덤), `after` 뺌(`wave_gap`) |
| `.picks` | 이 라운드에 뽑는 부대 수 | 1~5. keep 이면 0 도 된다 | 뺌(`rules.picks`) |
| `squads.<id>` | 부대. 2가지 이상 | `name`, `units` 는 `{유닛: 수}`. 능력치는 여기 못 적는다 | |
| `.weight` | 나올 비중. 클수록 자주 나온다 | 1 이상 정수 | 뺌(1) |
| `spells[]` | 마법. 1가지 이상 | 아래 일곱 줄 | |
| `.id`, `.name`, `.tip` | 영문 소문자 id, 이름, 쓰임 한 줄 | `tip` 에 {last} {delay} {count} {mage} | |
| `.size` | 마법사를 가운데 둔 범위 | [가로, 세로] 타일 | |
| `.weight`, `.delay`, `.last` | 비중, 쓰고 나서 듣기까지 초, 이어지는 초 | `hold` `tick_kill` `summon` `guard` 는 `last` 2 이상 | 뺌(1, 0, 0) |
| `.kill`, `.tick_kill`, `.charm` | 없애는 수, 1초마다 없애는 수, 우리 편이 되는 수. **적 종류마다**의 수다. `kill` 에는 `boss` 도 되지만 열에 한 번보다 드물어야 한다 | `{small, mid, big: 수}` | 효과 하나는 있어야 한다 |
| `.hold`, `.send`, `.mend`, `.summon` | 묶기, 나온 곳으로 보내기, 체력 채우기(%), 소환 | true, true, 1~100, `{unit, name, count, hp, shields, armor, damage}` | 위와 같다 |
| `.weaken`, `.guard`, `.mint` | 남길 체력 %(이미 그보다 적으면 도로 찬다), 범위 안 우리 편 무적, 받는 미네랄 | `{small, mid, big, boss: 1~99}`, true, 1 이상 | 위와 같다 |
| `.price`, `.sound` | 고르는 마법의 값, 쓸 때 나는 소리 | 1 이상(pick choose 에서만), 스타에 있는 경로 | 소리는 뺌 |
| `.sign`, `.burst` | 마법을 보여 주는 유닛, 끝날 때 터지는지 | 나는 유닛(마법마다 다르게), true | 뺌(`summon` 이면 소환 유닛) |
| `rules.price` | 마법 하나 값(미네랄) | 1 이상 | |
| `rules.start_minerals`, `rules.round_minerals` | 시작할 때와 라운드마다 받는 미네랄 | 0 이상 | |
| `rules.free_spell` | 라운드마다 마법 하나를 주는지 | true, false | 뺌(false) |
| `rules.draw_time` | 뽑는 시간. **화면 시계에 보이는 숫자**이고 글의 `{draw_time}` 도 같은 숫자다. 1 이 실제 0.67초라 60 이면 40초쯤이다 | 30~120, 10의 배수 | |
| `rules.warn`, `.wave_gap`, `.rest`, `.press_time` | 부대를 뽑고 적이 오기까지, 나누어 오는 사이, 막은 뒤 쉬는 시간, 버튼이 눌리는 시간 | 실제 초 | |
| `rules.draw`, `.keep`, `.picks` | 부대를 얻는 법, 남길지, 한 번에 뽑는 수 | rooms pens auto, true false, 1~5 | 뺌(rooms, false, 1) |
| `rules.hand`, `.pick` | 드는 마법 수, 랜덤인지 고르는지 | 2 1, random choose | 뺌(2, random) |
| `rules.lose` | 지는 길. core 면 `rules.core` {unit, name, hp, heal}, lives 면 `rules.lives` | wipe core lives | 뺌(wipe) |
| `rules.end` | 끝나는 때. time 이면 `rules.minutes`(실제 분)와 `rules.loop`(마지막 다음에 돌아갈 라운드) | rounds time | 뺌(rounds) |
| `rules.per_kill` | 한 마리 잡은 사람이 받는 미네랄 | 0 이상 | 뺌(1) |
| `rules.shop[]` | 상점. `gives` 는 squad 부대 하나 더, spell 랜덤 마법, heal 회복(keep), life 목숨(lives) | {gives, price, name, show 견본 유닛} | 뺌(없음) |
| `rules.headcount` | 인원 보정. 사용자가 바랄 때만 | {base 기준 인원, foes 한 명마다 더할 비율} | 뺌(보정 없음) |
| `difficulty` | 난이도, 맞출 인원, 한 판의 분 | {level: easy normal hard brutal, players, minutes: [짧으면, 길면]} | |
| `sounds` | 소리 | boss fight clear win lose 에 스타에 있는 경로 | 뺌 |
| `bend` | 사용자가 말해서 푸는 검사와 그 말 | similar sight boss_kill | 뺌 |
| `units.<유닛>` | 부대에 나오는 유닛의 능력치 | `hp` `shields` `armor` `damage` | 뺌(게임 기본값) |
| `options.eud_slow` | 적의 공격을 느리게 하는 마법. **EUD 를 쓴다** | 칸은 NOTES 의 "선택 항목" | 뺌(꺼짐) |
| `texts` | 맵에 나오는 글 전부 | 칸은 [data/texts.json](data/texts.json) 과 NOTES 의 "글" | |

**유닛 능력치는 맵 전체에서 종류마다 하나뿐이다.** 라운드나 부대마다 같은 유닛의 체력을 다르게 할 수 없다. 뒤 라운드에서 더 센 적이
필요하면 다른 유닛으로 적을 하나 더 만들거나 수를 늘린다. 두 곳에서 다르게 적으면 거절하고, 저장한 맵도 다시 읽어 설계와 견준다.

추가 자리(`--extra-objects`): `{"locations": {"이름": [왼쪽, 위, 오른쪽, 아래]}, "units": [["유닛", x, y, 플레이어]]}`. 단위는 타일이다.

## 타일셋과 지형

설치본의 타일 자료에서 뽑았다. 높이가 다른 땅 사이에는 절벽이 생겨 길이 막힌다. 마법 건물은 "지을 수 있는 땅" 에만 놓는다.
장식은 `recipe.py` 가 알아서 놓고, 진지·문·방·건물 자리는 비운다.

| 타일셋 | 지을 수 있는 땅 | 걷기만 되는 땅 | 못 걷는 곳 |
|---|---|---|---|
| 0 배드랜드 | Dirt, High Dirt, Grass, High Grass, Asphalt, Mud | Rocky Ground, Structure | Water |
| 1 우주 플랫폼 | Platform, Plating, High Platform, High Plating, Low Platform, Dark Platform, Elevated Catwalk | Solar Array, Rusty Pit | Space |
| 2 인스톨레이션 | 없음(이 레시피에 못 쓴다) | Substructure, Substructure Plating, Floor, Roof, Plating, Substructure Panels | Bottomless Pit |
| 3 애시월드 | Dirt, High Dirt | Lava, High Lava, Shale, High Shale, Broken Rock | Magma |
| 4 정글 | Dirt, High Dirt, Jungle, Raised Jungle, High Jungle, High Raised Jungle, Mud | Rocky Ground, Ruins, Temple, High Ruins, High Temple | Water |
| 5 사막 | Dirt, High Dirt, Sand Dunes, Sandy Sunken Pit, High Sand Dunes, High Sandy Sunken Pit, Dried Mud | Rocky Ground, Crags, Compound, High Crags, High Compound | Tar |
| 6 얼음 | Snow, High Snow, Dirt, Grass, High Dirt, High Grass, Moguls | Ice, Rocky Snow, Outpost, High Outpost | Water, High Water |
| 7 황혼 | Dirt, High Dirt, Crushed Rock, Sunken Ground, Flagstones, High Crushed Rock, High Flagstones, High Sunken Ground, Mud | Crevices, Basilica, High Basilica | Water |

## 쓸 수 있는 유닛

체력(+실드), 방어, 피해와 사거리(타일)는 게임 기본값이다. 적, 부대, 소환, 마법사에 쓴다. 적과 부대에 같은 유닛을 함께 쓸 수 없다.
하늘을 나는 유닛은 적으로만 쓴다: `Zerg Mutalisk` `Zerg Guardian` `Terran Wraith` `Protoss Scout` `Terran Battlecruiser` 와 그 영웅.
`gateway` 면 질럿과 드라군이 버튼이라 부대나 적에 못 쓴다. 표에 없는 유닛을 쓰려면 `data/units.json` 의 `speeds` 에 속도를 적는다.

| 이름 | 적는 법 | 체력 | 방어 | 피해, 사거리 | 크기 |
|---|---|---|---|---|---|
| 마린 | `Terran Marine` | 40 | 0 | 6, 4.0 | 소형 |
| 파이어뱃 | `Terran Firebat` | 50 | 1 | 8×3, 1.0 | 소형 |
| 메딕 | `Terran Medic` | 60 | 1 | 공격 못 함 | 소형 |
| 고스트 | `Terran Ghost` | 45 | 0 | 10, 7.0 | 소형 |
| 벌처 | `Terran Vulture` | 80 | 0 | 20, 5.0 | 중형 |
| 골리앗 | `Terran Goliath` | 125 | 1 | 12, 6.0 | 대형 |
| 탱크 | `Terran Siege Tank (Tank Mode)` | 150 | 1 | 30, 7.0 | 대형 |
| 시민 | `Terran Civilian` | 40 | 0 | 공격 못 함 | 소형 |
| 저글링 | `Zerg Zergling` | 35 | 0 | 5, 0.5 | 소형 |
| 히드라 | `Zerg Hydralisk` | 80 | 0 | 10, 4.0 | 중형 |
| 울트라 | `Zerg Ultralisk` | 400 | 1 | 20, 0.8 | 대형 |
| 질럿 | `Protoss Zealot` | 100+60 | 1 | 8×2, 0.5 | 소형 |
| 드라군 | `Protoss Dragoon` | 100+80 | 1 | 20, 4.0 | 대형 |
| 아칸 | `Protoss Archon` | 10+350 | 0 | 30, 2.0 | 대형 |
| 구이 몬탁 | `Gui Montag (Firebat)` | 160 | 3 | 16×3, 1.0 | 소형 |
| 알란 셰자르 | `Alan Schezar (Goliath)` | 300 | 3 | 24, 5.0 | 대형 |
| 짐 레이너 | `Jim Raynor (Marine)` | 200 | 3 | 18, 5.0 | 소형 |
| 레이너 벌처 | `Jim Raynor (Vulture)` | 300 | 3 | 30, 5.0 | 중형 |
| 듀크 탱크 | `Edmund Duke (Tank Mode)` | 400 | 3 | 70, 7.0 | 대형 |
| 토라스크 | `Torrasque (Ultralisk)` | 800 | 4 | 50, 0.8 | 대형 |
| 감염된 케리건 | `Infested Kerrigan (Infested Terran)` | 400 | 2 | 50, 0.5 | 소형 |
| 헌터 킬러 | `Hunter Killer (Hydralisk)` | 160 | 2 | 20, 5.0 | 중형 |
| 디바우링 원 | `Devouring One (Zergling)` | 120 | 3 | 10, 0.5 | 소형 |
| 피닉스 질럿 | `Fenix (Zealot)` | 240+240 | 2 | 20×2, 0.5 | 소형 |
| 피닉스 드라군 | `Fenix (Dragoon)` | 240+240 | 3 | 45, 4.0 | 대형 |
| 큰 아칸 | `Tassadar/Zeratul (Archon)` | 100+800 | 3 | 60, 2.0 | 대형 |
| 감염된 듀란 | `Infested Duran` | 300 | 3 | 25, 6.0 | 소형 |
| 케리건 | `Sarah Kerrigan (Ghost)` | 250 | 3 | 30, 6.0 | 소형 |
| 듀란 | `Samir Duran (Ghost)` | 200 | 2 | 25, 6.0 | 소형 |
| 태사다르 | `Tassadar (Templar)` | 80+300 | 2 | 20, 3.0 | 소형 |

| 쓸 수 없는 유닛 | 어디에 | 까닭 |
|---|---|---|
| `Zerg Mutalisk`, `Zerg Guardian`, `Terran Wraith`, `Protoss Scout`, `Terran Battlecruiser`, `Protoss Carrier`, `Protoss Corsair` | 우리 편으로만 안 됨 | 우리 편이 하늘을 날면 땅만 때리는 적이 못 잡아 라운드가 끝나지 않습니다 |
| `Zerg Lurker`, `Terran Siege Tank (Siege Mode)` | 모두 안 됨 | 버로우나 시즈를 해야 싸우는데 트리거로 시킬 수 없습니다 |
| `Protoss Reaver`, `Warbringer (Reaver)` | 모두 안 됨 | 트리거로 만들면 스캐럽이 없어 공격하지 못합니다 |
| `Zerg Broodling`, `Infested Terran`, `Zerg Scourge` | 모두 안 됨 | 스스로 죽는 유닛입니다 |
| `Protoss Dark Templar`, `Zeratul (Dark Templar)`, `Protoss Observer` | 모두 안 됨 | 안 보이는 유닛이라 디텍터가 없는 쪽이 이길 길이 없습니다 |
| `Terran Vulture` | 적으로만 안 됨 | 컴퓨터가 마인을 쓰면 사람 쪽에 디텍터가 없어 막을 길이 없습니다 |

마법 표시(`sign`)로는 싸움에 안 나오는 나는 유닛이 좋다: `Protoss Carrier` `Protoss Arbiter` `Terran Dropship` `Terran Valkyrie`
`Terran Science Vessel` `Zerg Queen` `Raszagal (Corsair)` `Artanis (Scout)` `Danimoth (Arbiter)` `Kukulza (Mutalisk)` `Yggdrasill (Overlord)`.
