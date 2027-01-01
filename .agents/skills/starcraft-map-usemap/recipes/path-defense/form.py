"""설계 파일의 칸과 글. 표 하나에서 형식 검사, 기본값, --form 이 모두 나온다.

줄마다: 자리 | 이름 | 꼴 | 꼭(*) 이나 기본값(=값) | 뜻. 기본값이 들어간 칸은 만들 때 알려 준다.
꼴: 수, 정수, 글, 자리([x, y] 타일), 묶음({이름: 수}), 목록, 표, 아무거나. 길이의 단위는 타일, 시간은 모두 실제 초다.
"""
import copy
import json
import re

from common import RecipeError

TABLE = """
|concept|글|*|어떤 맵인지 한 문장. 맵에는 안 들어간다
|dilemmas|목록|*|플레이어가 계속 하는 고민 2~4가지. 맵에는 안 들어간다
|players|정수|=0|사람 수. 안 적으면 앉을 수 있는 가장 많은 수(7, 컴퓨터가 두 자리를 쓰면 6). 적게 적으려면 bend.players 에 까닭을 적는다
|target|표|*|난이도와 길이
|bend|표|={}|검사를 푸는 까닭(사용자가 한 말). copy 예시나 앞 맵과 비슷하게, road 짧은 길, still 길에 선 유닛을 아무것도 안 부수기, slow 강화나 기술이 1초 넘게 걸리기, yard 강화 건물을 유닛이 서는 터 안에 두기, players 빈자리를 남기기, levels 강화를 255단계보다 낮게 막거나 0단계보다 높게 시작하기
|map|표|*|맵 크기, 타일셋, 땅 그리기
|field|표|*|적의 길과 유닛이 서는 터
|hall|표|={}|비콘이 모인 상점. 기지를 지어 뽑기만 하는 맵은 뺀다
|runner|표|={}|돈을 내는 비콘을 밟고 제자리로 돌아오는 심부름꾼 {unit, name}. 미네랄로 사는 비콘이 있으면 적는다
|tokens|표|={}|비콘에 올려서 쓰는 유닛(코인, 시민, 교환권) {이름표: {unit, name}}
|units|표|*|싸우거나 재료가 되는 내 유닛 {이름표: 값}
|pads|목록|=[]|상점의 비콘. 사기, 뽑기, 복권, 바꾸기가 모두 이것이다
|merge|표|={}|합치기
|sell|표|={}|유닛 팔기
|patterns|목록|=[]|토큰을 여러 비콘에 그림대로 나눠 올리면 나오는 것
|guides|목록|=[]|올라가면 설명이 뜨는 비콘 [{at, text}]. 상점의 좌표
|gift|표|={}|유닛을 남에게 넘겨주는 방
|buttons|표|={}|비콘 대신 건물의 생산 버튼으로 합치고 팔기
|annex|목록|=[]|강화 건물과 버튼 건물만 모아 둘, 터와 상점에서 떨어진 땅. 사람마다 네모 하나 [[왼, 위, 오른, 아래], ...]. 맵의 좌표. 건물은 저절로 한 줄로 놓이고 자리가 모자라면 다음 줄로 간다
|upgrade|표|={}|공격 강화. 빼면 없다
|build|표|={}|기지를 지어 병력 뽑기. 빼면 없다
|ready|수|*|첫 라운드까지의 초. 난이도를 고르는 맵은 고른 뒤부터
|income|표|*|시작할 때와 도중에 받는 것
|foes|표|*|적 {이름표: 값}
|waves|목록|*|라운드
|mothers|목록|=[]|길을 돌며 적을 낳는 큰 것
|arena|표|={}|함께 부수는 보스 건물이 있는 곳
|lose|표|*|지는 법
|win|표|*|이기는 법
|modes|목록|=[]|시작할 때 고르는 난이도 2~4개. 비우면 바로 시작한다
|options|표|={}|선택 항목 {skip, host, board, follow, send, headcount}
|text|표|*|글
target|people|정수|=1|난이도를 맞출 사람 수. 길을 함께 쓰는 맵은 혼자에 맞추고 나머지는 적의 수(options.headcount)로 맞춘다. 저마다 자기 길인데 라이프를 함께 쓰면 자리의 절반쯤
target|level|글|*|easy, normal, hard, brutal
target|minutes|자리|*|[짧게, 길게] 바라는 한 판의 분
map|size|자리|*|64, 96, 128, 192, 256
map|tileset|글|*|Badlands, Space, Installation, Ashworld, Jungle, Desert, Ice, Twilight
map|base|글|*|처음에 온통 까는 지형. 못 걷는 것이 좋다
map|paint|목록|*|차례대로 칠할 것. 아래 map.paint[]
map|seed|정수|=1|바닥 그림과 장식을 뽑는 수
map|dress|수|=.04|장식이 덮을 몫 0~0.15
map|look|목록|=[]|처음부터 밝힐 곳 더하기: all 남의 터까지, arena 보스가 있는 곳
map.paint[]|how|글|=isom|isom 번지는 붓, flat 네모 타일, wall 건물 벽
map.paint[]|terrain|글|=null|지형 이름. flat 에서 "없음" 은 못 걷는 검은 칸. wall 에는 안 적는다
map.paint[]|on|글|=map|좌표의 바탕: map, field 터마다 똑같이, hall 상점마다, annex 건물 땅마다, arena, gift
map.paint[]|box|목록|=null|네모 [왼, 위, 오른, 아래]. 여러 개면 [[...], ...]
map.paint[]|oval|목록|=null|타원 [가운데 x, y, 반지름 가로, 세로]. 뒤에 모남을 더할 수 있다(2 타원, 4 이상 둥근 네모)
map.paint[]|line|목록|=null|꺾은선의 점들. width 와 함께
map.paint[]|poly|목록|=null|다각형의 점들
map.paint[]|road|수|=null|적의 길을 따라 이 너비로(on 은 field 로 본다)
map.paint[]|outside|수|=null|터와 상점과 보스 자리 바깥을 모두. 수는 둘레를 얼마나 남길지
map.paint[]|width|수|=null|line 의 너비
map.paint[]|closed|정수|=0|1 이면 line 의 끝과 처음을 잇는다
map.paint[]|wobble|수|=0|가장자리를 이만큼 흔든다(isom 에서만)
map.paint[]|down|수|=0|아래로 이만큼 민다. 절벽이 위로 번져 길이 좁아질 때
field|share|글|*|each 저마다 자기 터, all 모두 한 터
field|size|자리|*|터 하나의 가로(짝수), 세로
field|spots|목록|=null|each: 사람마다 {at: [x, y], flip: h·v·hv}. all 은 빼고 좌표를 맵에 맞춘다
field|roads|목록|*|적의 길
field|drop|목록|*|산 유닛이 나오는 곳. each 는 [x, y], all 은 사람마다 [[x, y], ...] 나 하나
field|yard|목록|=null|강화 건물을 터 안에 둘 때만 그 네모 [왼, 위, 오른, 아래]. all 은 사람마다 하나씩. 보통은 annex 를 쓴다. 컨셉에 꼭 필요하면 bend.yard 에 까닭을 적는다
field|open|정수|=0|유닛이 길로 걸어 나갈 수 있나. 0 땅이 끊겨 못 나간다, 1 나가서 싸운다(길을 쓸고 가는 산란체가 있어야 한다), 2 나가면 트리거가 터로 돌려보낸다
field.roads[]|points|목록|*|꺾이는 점 [[x, y], ...]. 고리면 도는 차례, 아니면 입구에서 출구까지
field.roads[]|loop|정수|*|1 닫힌 고리를 계속 돈다, 0 입구에서 출구로 간다(닿으면 라이프가 준다)
field.roads[]|width|수|=5|길의 너비. 명령을 내리는 자리의 크기가 된다
field.roads[]|doors|목록|=[0]|적이 나오는 점의 번호들. 출구는 안 된다
hall|size|자리|*|상점 하나의 가로, 세로
hall|spots|목록|*|{at: [x, y], flip, people: [번호...]}. people 을 빼면 모두 쓴다
hall|desk|목록|*|심부름꾼과 코인이 서는 네모 [왼, 위, 오른, 아래]. 쓰는 사람 수만큼 옆으로 나눈다
runner|unit|글|*|영문 유닛 이름. 일꾼과 나는 유닛은 안 된다
runner|name|글|*|맵에 보이는 이름
tokens{}|unit|글|*|영문 유닛 이름
tokens{}|name|글|*|맵에 보이는 이름
units{}|unit|글|*|영문 유닛 이름. 역할마다 달라야 한다
units{}|name|글|*|맵에 보이는 이름
units{}|power|수|=0|강화 전 초당 피해(작은·중간·큰 적의 평균). 0 이면 싸우지 않는 재료다
units{}|air|수|=null|하늘을 칠 때의 초당 피해. 안 적으면 땅과 같은 비율
units{}|spells|표|=null|직접 쓰는 기술 {기술 이름: 마나} 나 {기술 이름: {mana, damage}}. 처음부터 쓸 수 있다
units{}|zap|정수|=0|마인을 하나 심거나 다크스웜을 한 번 뿌릴 때마다 내 길의 적이 이만큼 사라진다(보스는 남는다)
units{}|posts|목록|=null|못 움직이는 포탑이 미리 서 있는 자리들 [[x, y], ...]. 터의 좌표. 하나 받을 때마다 하나가 켜져 내 것이 된다
units{}|until|정수|=null|이 라운드가 열리면 사라진다. 처음에만 도와주는 유닛
units{}|eud|표|=null|{range: 칸, cooldown: 프레임} 사거리와 공격 간격 바꾸기. EUD 를 쓴다
pads[]|id|글|*|이름표(영문)
pads[]|at|자리|*|가운데. 상점의 좌표
pads[]|name|글|*|무엇을 주는가. 값은 곁에 선 물건의 이름에 저절로 붙는다. 한 번 올리면 하나 사고 제자리로 돌아온다. 모자라면 모일 때까지 그대로 둔다
pads[]|pay|묶음|*|내는 것 하나: {"ore": 50} 이나 {"토큰 이름표": 2}. {"ore": 0} 은 거저
pads[]|later|표|=null|{from: 라운드, pay: {...}} 그 라운드부터 값이 이렇게 바뀐다. 처음에만 싸게 팔 때
pads[]|own|묶음|=null|이 유닛들을 가지고 있어야 나온다. 쓰지는 않는다. 다 모으면 마지막 유닛을 주는 수집
pads[]|trade|묶음|=null|값과 함께 터에서 거둬 가는 유닛. 낡은 것을 새것으로 바꿔 줄 때
pads[]|give|묶음|=null|받는 것. 아래 "주고받는 것"
pads[]|draw|목록|=null|give 대신 랜덤: [[칸 수, {받는 것} 이나 null, "big"], ...]. 칸의 합은 2·4·8·16·32·64. null 은 꽝, big 은 모두에게 알린다
pads[]|pity|표|=null|바랄 때만. 꽝이 이어지면 돌려주기 {blanks: 번, give: {...}}
pads[]|stock|정수|=null|한 사람이 살 수 있는 횟수
pads[]|waves|자리|=null|[부터, 까지] 이 라운드에만 판다. 끝나면 비콘과 견본이 사라진다
pads[]|beacon|글|=Terran Beacon|비콘 종류
pads[]|show|글|=null|곁에 세울 견본. 안 적으면 받는 유닛을 세우고, 없으면 안 세운다. none 은 안 세운다
merge|at|자리|=null|재료를 올리는 비콘. 터의 좌표. 버튼으로 하면 buttons.hold 를 쓴다
merge|wait|수|=1.2|올린 것이 이만큼 머물렀는데 맞는 식이 없으면 돌려보낸다
merge|rules|목록|*|조합식
merge.rules[]|needs|묶음|*|재료 {이름표: 수}. 딱 맞게 올려야 한다
merge.rules[]|give|묶음|=null|결과
merge.rules[]|draw|목록|=null|랜덤 결과. pads[].draw 와 같다
merge.rules[]|hidden|정수|=0|1 이면 임무 목표의 조합표에 안 나온다
sell|at|자리|=null|올리면 팔리는 비콘. 터의 좌표
sell|prices|표|*|{이름표: {받는 것}}
buttons|house|표|*|{unit, name} 버튼이 있는 생산 건물. annex 에 놓인다. 터 안에 두면 at(가운데 자리, 터의 좌표)도
buttons|hold|자리|*|유닛을 올려 두는 비콘. 여기 있는 것에 일을 한다
buttons|food|자리|=null|터 안에 둘 때 인구 건물을 겹쳐 놓을 자리
buttons|needs|아무거나|=null|버튼에 필요한 건물의 목록. 터 안에 두면 {영문 이름: [x, y]}
buttons|mix|표|=null|{unit, name} 합치기 버튼
buttons|sell|표|=null|{unit, name} 팔기 버튼
buttons|arena|표|=null|{unit, name} 보스에게 보내기 버튼
buttons|gift|표|=null|{unit, name} 선물 방에 보내기 버튼
patterns[]|name|글|*|이름. 맵에는 안 보인다
patterns[]|put|묶음|*|{비콘 이름표: 토큰 수}. 저마다 그 비콘의 값보다 적게. 꼭 이대로 서 있어야 한다
patterns[]|give|묶음|=null|받는 것
patterns[]|draw|목록|=null|give 대신 랜덤
patterns[]|picture|자리|=null|어디에 몇을 세우는지 작게 그려 둘 네모의 왼쪽 위. 상점의 좌표. 비콘의 자리를 3/10 으로 줄여 그린다
guides[]|at|자리|*|비콘의 자리
guides[]|text|글|*|올라가면 뜨는 글
gift|at|자리|*|방의 왼쪽 위
gift|size|자리|*|가로, 세로
gift|enter|자리|*|보낸 유닛이 나오는 곳. gift 의 좌표
gift|pads|목록|*|사람마다의 비콘 [[x, y], ...]. 남의 것을 밟으면 그 사람 유닛이 되고, 내 것을 밟으면 터로 돌아온다
gift|send|자리|=null|터에서 밟으면 선물 방으로 가는 비콘. 버튼으로 하면 뺀다
upgrade|ore|수|*|첫 단계의 미네랄
upgrade|step|수|*|단계마다 더 드는 미네랄
upgrade|percent|수|*|한 단계에 느는 피해(처음 피해의 %)
upgrade|levels|정수|=255|끝 단계. 255 가 기본이다. 낮추려면 bend.levels 에 까닭을 적는다
upgrade|start|정수|=0|시작 단계. 0 이 기본이다. 올리려면 bend.levels 에 까닭을 적는다
upgrade|seconds|수|=0|한 단계에 걸리는 초. 0 이면 누르자마자 끝난다. 1초를 넘기려면 bend.slow 에 까닭을 적는다
upgrade|lines|표|={}|건물마다 다르게 {영문 건물 이름: {ore, step, percent, levels}}
upgrade|keep|정수|=0|이만큼의 건물만 남는다. 먼저 가진 유닛의 건물이 남는다. 0 이면 모두
build|race|아무거나|*|terran, zerg, protoss, pick(대기실에서 저마다 고른다) 하나나 사람마다의 목록
build|bases|목록|*|사람마다 {at: 본건물 가운데, back: 자원이 있는 쪽 [x, y] 방향}
build|mines|표|={}|{patches, gas, ore} 캐는 맵일 때. 빼면 안 캔다
build|price|수|=1|건물 값에 곱할 수
build|seconds|수|=8|건물이 서는 초
build|train|수|=5|유닛 하나가 나오는 초
build|arms|표|*|뽑을 유닛 {units 의 이름표: {ore, gas}}. 게임에 뽑는 버튼이 있는 유닛이면 모두 된다. 영웅은 버튼이 없어 안 된다. 바뀌거나 합쳐져 나오는 것은 바탕이 되는 유닛도 적는다
build|techs|표|={}|직접 연구해 쓰는 기술 {기술 이름: {ore, gas, mana}}. 누르면 바로 끝난다. 연구하는 건물은 저절로 열린다. 게임에서 연구 없이 쓰는 것(Defensive Matrix, Dark Swarm, Parasite, Feedback, Healing, Scanner Sweep)은 mana 만 적으면 처음부터 쓴다
build|extra|표|={}|난이도를 잴 때 빼는 것 {영문 이름: {ore, gas, damage}}. 뽑거나 지을 수 있는 유닛과 건물이면 모두 된다: 마법 유닛, 수송선, 옵저버, 벙커와 포탑, 컴샛, 핵 격납고 따위. 합쳐져 나오는 것은 바탕이 되는 유닛도 적는다
income|start|묶음|*|시작할 때 저마다 받는 것
income|kills|목록|=[]|[{every: 마리, give: {...}, from: 마리, upto: 마리}] 저마다 잡은 수로 받는 것
income|packs|목록|=[]|[{foes: {적 이름표: 수}, give: {...}}] 저마다(길을 함께 쓰면 모두 더해) 그 적들을 그만큼씩 다 잡아야 받는 상. 한 번씩
income|tolls|목록|=[]|[{kills: 마리, ore, gas}] 저마다 이만큼 잡으면 돈을 빼앗긴다. 빼앗은 뒤에 알린다
income|seconds|목록|=[]|[{every: 초, give: {...}}] 시간마다
income|idle|표|=null|바랄 때만. {seconds, token} 그 토큰이 하나도 없이 이만큼 지나면 하나 준다
foes{}|unit|글|*|영문 유닛 이름. 적마다 달라야 한다
foes{}|name|글|*|맵에 보이는 이름
foes{}|hp|수|*|체력. 어림만 적고 --tune 으로 맞춘다
foes{}|armor|정수|=0|방어력. 한 발마다 이만큼 덜 맞는다
foes{}|leak|정수|=1|출구에 닿으면 깎이는 라이프
foes{}|again|정수|=0|1 이면 출구에 닿아도 입구로 돌아가 다시 온다
foes{}|prize|묶음|=null|잡으면 받는 것. 길이 저마다 따로면 그 사람이, 함께면 모두가
foes{}|boss|정수|=0|1 이면 보스. 나올 때와 잡았을 때 알린다
waves[]|seconds|수|*|이 라운드의 길이. 화면 시계가 여기서 줄어든다
waves[]|groups|목록|*|나올 무리 0~4개. 비우면 쉬는 라운드
waves[]|give|묶음|=null|열릴 때 저마다 받는 것
waves[]|next|아무거나|=clock|다음 라운드가 열리는 때. clock 시계가 0, clear 다 잡으면 바로, {"kills": 팀이 모두 잡은 수}, {"left": 남은 적}. 어느 것이든 시계가 0 이면 넘어간다
waves[]|press|수|=null|이 라운드가 얼마나 벅찬가 0~1. --tune 이 본다
waves[]|say|글|=null|열릴 때 덧붙일 글
waves[].groups[]|foe|아무거나|*|foes 의 이름표. 2개나 4개의 목록이면 그때그때 랜덤으로
waves[].groups[]|count|정수|=null|모두 몇 마리(문마다, 터마다). 길을 함께 쓰면 혼자일 때의 수. 안 적으면 라운드가 끝날 때까지
waves[].groups[]|gap|수|*|몇 초마다
waves[].groups[]|burst|정수|=1|한 번에 몇 마리
waves[].groups[]|room|정수|=null|나오는 자리에 적이 이만큼 이하일 때만 나온다. 1 이면 앞 적이 비키는 대로 이어서 나온다. gap 은 작게 적는다
waves[].groups[]|start|수|=0|라운드가 열리고 몇 초 뒤부터
waves[].groups[]|door|아무거나|=1|나오는 문의 번호(1부터), 번호 목록, all, 또는 mothers 의 id
waves[].groups[]|hp|수|=100|foes 의 체력에 대한 %
waves[].groups[]|must|아무거나|=null|보스에만. 시계가 0 이 될 때까지 못 잡으면 lose 진다, leave 사라진다, {"ore": 수} 돈을 뺏긴다
mothers[]|id|글|*|이름표
mothers[]|unit|글|*|영문 유닛 이름
mothers[]|name|글|*|이름
mothers[]|road|정수|=1|몇 번째 길을 도나
mothers[]|from|정수|=1|몇 번 점에서 시작하나
mothers[]|back|정수|=0|1 이면 적과 거꾸로 돈다
mothers[]|crush|수|=0|지나가며 둘레 이만큼(지름)의 내 유닛을 부순다. 0 이면 안 부순다
mothers[]|hp|수|=null|적으면 잡을 수 있다. 안 적으면 무적. 체력은 몇 명이든 같고, 사람이 많으면 떨어진 자리에 새것이 또 나온다
mothers[]|armor|정수|=0|방어력
mothers[]|prize|묶음|=null|잡으면 모두가 받는 것
arena|at|자리|*|왼쪽 위
arena|size|자리|*|가로, 세로
arena|boss|자리|*|보스 건물의 가운데. arena 의 좌표. 셋이 넘으면 왼쪽과 오른쪽 12칸에 하나씩 더 나온다(headcount 가 off 면 늘 셋)
arena|enter|자리|*|보낸 유닛이 나오는 곳
arena|exit|자리|*|밟으면 터로 돌아오는 비콘
arena|send|자리|=null|터에서 밟으면 보스에게 가는 비콘. 버튼으로 하면 뺀다
arena|bosses|목록|*|{unit, name, hp, armor, from, until: 라운드, fail: lose·leave·{ore}, prize, tricks: [{do: scatter 유닛 흩뜨리기·pull 보스 앞으로 끌어당기기·shield 잠시 무적·expel 터로 내쫓기, every: 초, for: 무적인 초}]}
lose|who|글|*|me 저마다, all 다 같이
lose|pile|정수|=null|이만큼 쌓이면 진다. 길을 함께 쓰면 혼자일 때의 수이고, 적과 같은 비율로 는다
lose|grace|수|=0|쌓인 채 이만큼 지나야 진다
lose|lives|정수|=null|출구에 닿은 적이 이만큼 깎으면 진다
lose|warn|목록|=[]|알릴 때. 쌓임이면 마리 수를 작은 것부터, 라이프면 남은 수를 큰 것부터
win|by|목록|*|하나라도 되면 이긴다: clear 마지막 라운드까지 다 잡기, time 마지막 시계까지 버티기, boss 마지막 보스, kills 정한 수, mothers 산란체 모두, last 마지막 한 사람
win|kills|정수|=null|kills: 잡을 수. 길을 함께 쓰면 혼자일 때의 수이고 적과 같은 비율로 는다. 길이 저마다 따로면 저마다, 함께면 모두 더해서
win|last|수|=40|마지막 라운드의 시계에 더할 초
modes[]|name|글|*|이름. 세 개면 가운데 것이, 둘이면 앞의 것이 아무도 안 골랐을 때의 난이도다
modes[]|at|자리|*|고르는 비콘. 상점의 좌표
modes[]|level|글|*|easy, normal, hard, brutal
modes[]|hp|수|=100|적 체력의 % (1~100. 가장 어려운 것을 100 으로)
modes[]|count|수|=100|적 수의 %
modes[]|pay|수|=100|라운드마다 받는 미네랄의 %
options|skip|표|=null|다음 라운드를 바로 부르는 비콘 {at, wait: 다시 부를 때까지의 초}. 상점의 좌표. 나올 적이 다 나온 뒤에만 된다
options|host|정수|=0|1 이면 난이도와 다음 라운드를 방장(1번)만 고른다
options|follow|정수|=0|1 이면 비콘에서 유닛을 얻을 때마다 화면이 그 유닛에게 간다
options|board|글|=null|점수판에 보일 것: kills 잡은 수, pile 쌓인 적, lives 라이프. 안 적으면 지는 법에 맞춘다
options|send|표|=null|돈 보내기 {ore, at: 사람마다의 비콘 [[x, y], ...]}. 상점의 좌표
options|headcount|아무거나|=null|인원 보정. 적의 수만 바뀐다. 길을 함께 쓰는 맵은 저절로 켜진다. {count: [혼자, 둘, ... 일 때 적 수의 %]}, 혼자가 100. --tune 이 정해 준다. 끄려면 "off": 1 을 함께 적는다(몇 명이든 가득 찬 수가 나온다)
"""

# 글: 이름 | 언제 나오고 무엇을 알리나 | 있어야 하는 때(비우면 늘)
TEXTS = """
title|방 목록의 제목. 색을 안 넣는다|
description|방 목록의 설명. 색을 안 넣는다|
forces|[사람 편, 적 편] 이름|
briefing|시작 전 화면의 글 3~5장. 색을 안 넣는다|
objectives|임무 목표의 줄들. 할 일, 이기는 법, 지는 법. 조합표는 뒤에 저절로 붙는다|
board|점수판 제목|
start|시작하자마자 나오는 줄들|
tips|[{seconds, text}] 때맞춰 한 번씩|-
sign|비콘 옆 물건의 이름. ${name} ${price}|pads
ore|미네랄을 적는 꼴. ${n}|ore
token|토큰 값을 적는 꼴. ${name} ${n}|tokens
join|여러 개를 늘어놓을 때 사이에 넣는 말|
item|받는 것 하나를 적는 꼴. ${name} ${n}|
beacon|비콘의 이름|pads
merge_pad|합치는 비콘의 이름|merge_pad
sell_pad|파는 비콘의 이름|sell_pad
later|값이 바뀌는 비콘의 이름 뒤에 붙는 말. ${n} ${price}|later
since|나중에 여는 비콘의 이름 뒤에 붙는 말. ${n}|early
till|도중에 끝나는 비콘의 이름 뒤에 붙는 말. ${n}|closing
free|값이 없는 비콘의 값|free
early|아직 안 파는 비콘을 밟았을 때. ${n}|early
opened|도중에 새 비콘이 열릴 때. ${name}|early
closing|이번 라운드까지만 판다고 알릴 때. ${name}|closing
need_own|모아야 할 유닛이 모자랄 때. ${what}|own
need_trade|거둬 갈 유닛이 없을 때. ${what}|trade
guide_pad|설명이 뜨는 비콘의 이름|guide
skip|방장이 다음 라운드를 불렀을 때|skip
skip_wait|아직 못 부를 때|skip
skip_pad|다음 라운드를 부르는 비콘의 이름|skip
got|비콘에서 받았을 때. ${what}|pads
crowded|유닛이 나올 자리가 꽉 찼을 때|pads
sold_out|더 못 살 때|stock
blank|꽝|blank
big|큰 것이 나왔을 때 모두에게. ${what}|big
pity|꽝이 이어져 돌려받을 때. ${what}|pity
merged|합쳐졌을 때. ${what}|merge
not_merged|맞는 조합식이 없어 돌려보낼 때|merge
merge_rule|임무 목표의 조합표 한 줄. ${needs} ${result}|recipe
sold|팔았을 때. ${name} ${what}|sell
wave|라운드가 열릴 때. ${n} ${waves} ${foes} ${clock}|
last|마지막 라운드가 열릴 때. ${foes} ${clock}|
rest|쉬는 라운드가 열릴 때. ${n} ${clock}|rest
next|다음 라운드의 적. ${foes}|-
given|라운드마다 받는 것. ${what}|given
income|잡은 수나 시간으로 받았을 때. ${what}|-
pack|정한 적을 다 잡아 상을 받을 때. ${what}|packs
toll|돈을 빼앗겼을 때. ${what}|tolls
zap|마인이나 다크스웜으로 적을 없앴을 때. ${name} ${n}|zap
fade|도와주던 유닛이 사라질 때. ${name}|until
gift|유닛을 남에게 보냈을 때. ${to}|gift
gift_pad|사람마다의 선물 비콘의 이름|gift
scatter|보스가 유닛을 흩뜨릴 때|scatter
pull|보스가 유닛을 끌어당길 때|pull
shield|보스가 잠시 무적일 때|shield
expel|보스가 유닛을 내쫓을 때|expel
fewer|누가 나가 적과 잡을 수가 줄었을 때. ${people} ${kills} ${downs}|fewer
idle|토큰이 없어 하나 받을 때|idle
warn|쌓였을 때. ${count} ${limit}|pile
grace|한도를 넘었을 때. ${limit}|grace
leak|처음 놓쳤을 때|lives
low|라이프가 얼마 안 남았을 때. ${left}|lives
life|받는 것이 라이프일 때 적는 꼴. ${n}|give_lives
gas|받는 것이 가스일 때 적는 꼴. ${n}|give_gas
boss|보스가 나올 때. ${name}|boss
boss_dead|보스를 잡았을 때. ${name} ${what}|boss
boss_gone|시간 안에 못 잡았지만 안 질 때. ${name}|gone
keep|강화 건물이 정해졌을 때. ${name}|keep
choose|난이도를 고르라고. ${names}|modes
mode|난이도가 정해졌을 때. ${name}|modes
sent|돈을 보냈을 때. ${n} ${to}|send
received|돈을 받았을 때. ${n}|send
mother|산란체를 잡았을 때. ${name} ${what}|mother_dead
won|이겼을 때|
lost|졌을 때. 다음에 해 볼 것도|
late|시간 안에 못 끝내 졌을 때|late
sounds|{글 이름: 스타에 원래 있는 소리의 경로}. 그 글이 뜰 때 난다|-
"""
SHAPES = {
    "수": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "정수": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "글": lambda v: isinstance(v, str) and bool(v),
    "자리": lambda v: isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(a, (int, float)) for a in v),
    "묶음": lambda v: isinstance(v, dict) and all(isinstance(a, (int, float, list)) and not isinstance(a, bool) for a in v.values()),
    "목록": lambda v: isinstance(v, (list, tuple)),
    "표": lambda v: isinstance(v, dict),
    "아무거나": lambda v: True,
}
FIELDS = [line.split("|", 4) for line in TABLE.strip().split("\n")]
WORDS = [line.split("|") for line in TEXTS.strip().split("\n")]
QUIET = {"on", "wobble", "down", "closed", "how", "burst", "start", "hp", "leak", "armor", "door", "next", "power", "width", "doors", "beacon", "hidden", "boss", "again", "zap", "open"}   # 너무 잦아 알리지 않는 기본값


def places(design, spot):
    """spot 에 맞는 실제 자리들 [(이름, 값)]."""
    out = [("", design)]
    for part in filter(None, spot.split(".")):
        key, step = part.rstrip("[]{}"), []
        for name, value in out:
            inner, here = value.get(key) if isinstance(value, dict) else None, f"{name}.{key}" if name else key
            if not inner:                                  # 비운 조각은 안 쓰는 것이라 그 안의 칸도 묻지 않는다
                continue
            if part.endswith("[]") and isinstance(inner, (list, tuple)):
                step += [(f"{here}[{i}]" + (f"({v['id']})" if isinstance(v, dict) and v.get("id") else ""), v) for i, v in enumerate(inner)]
            elif part.endswith("{}") and isinstance(inner, dict):
                step += [(f"{here}.{k}", v) for k, v in inner.items() if not k.startswith("_")]
            else:
                step.append((here, inner))
        out = step
    return out


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise RecipeError(f"{path} 를 읽지 못했습니다: {e}")


def load(path, pieces=()):
    """설계를 읽는다. 조각이 있으면 목록은 잇고 표는 덮는다."""
    def lay(a, b):
        for k, v in b.items():
            a[k] = lay(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else a[k] + v if isinstance(v, list) and isinstance(a.get(k), list) else v
        return a
    d = read(path) if isinstance(path, str) else copy.deepcopy(path)
    for p in pieces:
        d = lay(d, read(p) if isinstance(p, str) else copy.deepcopy(p))
    return d


def fill(d):
    """형식을 보고 빈칸에 기본값을 넣는다. (잘못들, 채운 칸들)"""
    bad, filled = [], []
    for spot in dict.fromkeys(f[0] for f in FIELDS):
        rows = {name: (shape, must, what) for s, name, shape, must, what in FIELDS if s == spot}
        for where, value in places(d, spot):
            if not isinstance(value, dict):
                bad.append(f"{where} 은 표 {{ }} 로 적습니다")
                continue
            for name, (shape, must, what) in rows.items():
                here = f"{where}.{name}" if where else name
                if value.get(name) is None:
                    if must == "*":
                        bad.append(f"{here} 이 없습니다({what})")
                        continue
                    try:
                        value[name] = json.loads(must[1:] if not must.startswith("=.") else "0" + must[1:])
                    except ValueError:
                        value[name] = must[1:]
                    if value[name] not in (None, 0, [], {}) and name not in QUIET:
                        filled.append(f"{here}={value[name]}")
                elif not SHAPES[shape](value[name]):
                    bad.append(f"{here} 은 {shape} 꼴입니다({what}). 지금 {str(value[name])[:40]}")
            bad += [f"{where or '설계'}.{k} 은 모르는 칸입니다(쓸 수 있는 칸: {', '.join(rows)})" for k in value if k not in rows and not k.startswith("_")]
    return bad, filled


def table():
    """--form 과 NOTES 에 나오는 줄들."""
    out = [f"`{spot + '.' if spot else ''}{name}` | {shape} | {'꼭' if must == '*' else '' if must in ('=null', '=[]', '={}') else '기본 ' + must[1:]} | {what}" for spot, name, shape, must, what in FIELDS]
    return out + [f"`text.{name}` | 글 | {'꼭' if not when else '' if when == '-' else when + ' 일 때'} | {what}" for name, what, when in WORDS]


# --- 글 ---

PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로"), "와": ("과", "와")}


def plain(text):
    return re.sub(r"[\x01-\x1f]", "", text)


def particle(word, kind):
    """낱말 끝소리에 맞는 조사."""
    pair, last = PARTICLES[kind], re.sub(r"[^0-9A-Za-z가-힣]", "", plain(word))[-1:]
    if last.isdigit():
        closed, rieul = last in "013678", last in "178"
    else:
        final = (ord(last) - 0xAC00) % 28 if last and 0 <= ord(last) - 0xAC00 < 11172 else 0
        closed, rieul = bool(final), final == 8
    return pair[0] if closed and not (pair[0] == "으로" and rieul) else pair[1]


def say(text, values):
    """${이름} 과 ${이름를} 을 채운다. 조사는 값의 받침을 따른다."""
    def put(m):
        word = m[1]
        if word in values:
            return str(values[word])
        if word[:-1] in values and word[-1] in PARTICLES:
            return str(values[word[:-1]]) + particle(str(values[word[:-1]]), word[-1])
        raise RecipeError(f"모르는 자리표시입니다: ${{{word}}} (이 글에서 쓸 수 있는 것: {', '.join(values)})")
    loose = re.search(r"\$\{([^}]+)\}([을를이가은는과와]|으로|로)(?=[\s.,!?]|$)", plain(text))
    if loose and loose[1] not in ("n",):
        raise RecipeError(f"조사는 괄호 안에 적어야 받침에 맞게 바뀝니다: ${{{loose[1]}}}{loose[2]} → ${{{loose[1]}{dict(zip('을를이가은는과와', '를를가가는는와와')).get(loose[2], '로')}}}")
    out = re.sub(r"\$\{([^}]+)\}", put, text)
    if '"' in out:
        raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + out[:40])
    if re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로", out):
        raise RecipeError("조사를 둘 다 적지 말고 ${이름를} 처럼 적으세요: " + out[:40])
    return out.replace("\n", "\\r\\n")
